"""Opt-in local recognition of scanned and mixed-content PDF pages."""

from __future__ import annotations

import hashlib
import re

from .model import clean
from .pdf_extract import MAX_PAGE_CHARS, Pages, _convert, _program, page_text
from .transport import FetchError

MAX_OCR_PAGES = 8
SCALES = (1600, 2200)
LOW_CONFIDENCE = 60
ENGINE = "tesseract"
_LANG = re.compile(r"[a-z]{3}(?:_[a-zA-Z0-9]{1,15}){0,2}")
_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff\U00020000-\U0002ffff]")


def languages(spec):
    """Only model names, never paths, flags or configuration files."""
    parts = spec.split("+") if isinstance(spec, str) and len(spec) <= 110 else []
    if (not 1 <= len(parts) <= 3 or len(set(parts)) != len(parts)
            or any(not _LANG.fullmatch(p) or p == "osd" for p in parts)):
        raise ValueError("choose 1–3 distinct OCR language codes, e.g. eng or chi_sim+eng")
    return parts


def require_ocr(spec):
    parts = languages(spec)
    try:
        _program("pdftoppm")
        raw = _convert(ENGINE, ["--list-langs"], b"", size=64 * 1024, timeout=5)
    except FetchError as exc:
        raise ValueError("OCR needs local pdftoppm and Tesseract with installed language data") from exc
    installed = set(raw.decode("utf-8", errors="replace").splitlines())
    missing = [name for name in parts if name not in installed]
    if missing:
        raise ValueError("missing local OCR language data for " + ", ".join(missing))


def _space(previous, row):
    """Keep visible column gaps. Do not insert spaces between adjacent Han glyphs."""
    if previous is None:
        return ""
    line, right, size, word = previous
    current, left, height, token = row
    if line != current:
        return "\n"
    # A monospace word gap can be wider than a lowercase letter is tall.
    # Be stricter between numbers, where a space could create a false amount.
    gap, em = left - right, max(size, height)
    if gap * 2 > 3 * em or (gap > em and word[-1].isdigit() and token[0].isdigit()):
        return "\t"
    if _CJK.fullmatch(word[-1]) and _CJK.fullmatch(token[0]):
        return ""
    return " "


def _words(raw):
    """Keep a count of uncertain tokens, including ones the engine might get wrong."""
    try:
        rows = raw.decode("utf-8-sig").splitlines()
        if not rows or not rows[0].startswith("level\tpage_num\tblock_num\t"):
            raise ValueError
        parts, previous = [], None
        total, weak = 0, 0
        for row in rows[1:]:
            if not row.startswith("5\t"):
                continue
            cells = row.split("\t", 11)
            if len(cells) != 12:
                raise ValueError
            confidence = float(cells[10])
            if not 0 <= confidence <= 100:
                raise ValueError
            word = clean(cells[11], MAX_PAGE_CHARS)
            if not word:
                continue
            left, width, height = int(cells[6]), int(cells[8]), int(cells[9])
            key = cells[1:5]
            parts.append(_space(previous, (key, left, height, word)))
            parts.append(word)
            previous = (key, left + width, height, word)
            total += 1
            weak += confidence < LOW_CONFIDENCE
        return "".join(parts), total, weak
    except ValueError as exc:
        raise FetchError("ocr_output_invalid") from exc


def _recognize(data, page, spec, edge):
    frame = _convert(
        "pdftoppm", ["-f", str(page), "-l", str(page), "-singlefile",
                     "-scale-to", str(edge), "-gray", "-"],
        data, size=edge * edge + 65536,
    )
    if not frame.startswith(b"P5"):
        raise FetchError("ocr_image_invalid")
    raw = _convert(
        ENGINE, ["stdin", "stdout", "-l", spec, "--psm", "6", "-c", "tessedit_create_tsv=1"],
        frame, size=2 * 1024 * 1024, timeout=20,
    )
    return _words(raw)


def recognize(data, part, spec, *, targets=None, full=False, scales=None):
    """Produce a separate image view or fill missing text. Never modify the original."""
    languages(spec)
    if len(part.text) > MAX_OCR_PAGES:
        raise ValueError("OCR page limit exceeded")
    attempts = []
    text = list(part.text)
    for index, value in enumerate(part.text):
        page = part.first + index
        if targets is not None and page not in targets:
            continue
        if not full and page_text(value[:MAX_PAGE_CHARS]):
            continue
        text[index] = ""
        edge = (scales or {}).get(page, SCALES[0])
        if type(edge) is not int or edge not in SCALES:
            raise ValueError("unknown OCR image size")
        row = {"page": page, "edge": edge}
        attempts.append(row)
        try:
            decoded, words, weak = _recognize(data, page, spec, edge)
        except FetchError as exc:
            if exc.reason == "pdf_copy_restricted":
                raise
            row.update(status="error", reason=exc.reason)
            continue
        normalized = page_text(decoded[:MAX_PAGE_CHARS])
        if not normalized:
            row.update(status="empty")
            continue
        text[index] = decoded
        row.update(
            status="text", words=words, low_confidence=weak, characters=len(normalized),
            text_sha256=hashlib.sha256(normalized.encode("utf-8")).hexdigest(),
        )
    receipt = {"engine": ENGINE, "languages": spec, "pages": attempts, "full_page": full}
    return Pages(part.total, part.first, tuple(text)), receipt


def compare_images(data, first, receipt, key):
    """A second rendering can expose faint text or different digits. Never splice readings."""
    scanned = {r["page"]: r for r in receipt["pages"] if r["status"] != "error"}
    if not scanned:
        return None
    scales = dict.fromkeys(scanned, SCALES[1])
    second, extra = recognize(data, first, receipt["languages"], targets=scanned, full=True, scales=scales)
    extra["full_page"] = receipt["full_page"]
    extra["compared_to"] = key
    differs = False
    for alt in extra["pages"]:
        page = alt["page"]
        base = scanned[page]
        if alt["status"] == "error":
            differs = True
            continue
        if base.get("text_sha256") == alt.get("text_sha256"):
            continue
        differs = True
        index = page - first.first
        a, b = first.text[index], second.text[index]
        if base["status"] == "empty" or alt["status"] == "empty":
            change = "empty"
        else:
            numbers = r"[+−-]?\d+(?:[.,:/-]\d+)*[%‰]?"
            change = "numbers" if re.findall(numbers, a) != re.findall(numbers, b) else "text"
        base["disagreement"] = alt["disagreement"] = change
    receipt["crosschecked"] = sorted(scanned)
    return (second, extra) if differs else None


def replay_scales(recovery, spec):
    """Reproduce the correct image size when recovering omitted passages."""
    scales = {}
    native = set()
    for (page, _), item in recovery.targets.items():
        if item.get("native") or not item.get("ocr_languages"):
            native.add(page)
            continue
        models = item["ocr_scales"]
        if spec not in models:
            raise ValueError("recover these OCR excerpts with --ocr " + item["ocr_languages"][0])
        edge = models[spec][0]
        if scales.setdefault(page, edge) != edge:
            raise ValueError("different OCR readings on the same page. Recover one --term at a time")
    if native.intersection(scales):
        raise ValueError("text and OCR readings on the same page. Recover one --term at a time")
    return scales


def markers(receipt):
    """Each OCR quote carries its own visible warning and normalized page fingerprint."""
    return {
        row["page"]: {
            "engine": ENGINE, "languages": receipt["languages"], "full_page": receipt["full_page"],
            "text_sha256": row["text_sha256"], "words": row["words"],
            "low_confidence": row["low_confidence"], "edge": row["edge"],
            **({"disagreement": row["disagreement"]} if row.get("disagreement") else {}),
        }
        for row in receipt.get("pages", []) if row["status"] == "text"
    }


def check_ocr(log, quotes):
    """Reject missing or inconsistent OCR labels when reloading or merging runs."""
    if "ocr" not in log:
        if any("ocr" in hit["pdf"] for hit in quotes):
            raise ValueError("OCR excerpt has no recognition record")
        return
    receipt = log["ocr"]
    if (not isinstance(receipt, dict) or receipt.get("engine") != ENGINE
            or not isinstance(receipt.get("pages"), list) or not receipt["pages"]
            or type(receipt.get("full_page")) is not bool
            or log["method"] == "local_text" or log["status"] == "error"
            or log["last_page"] - log["first_page"] >= MAX_OCR_PAGES):
        raise ValueError("invalid OCR record")
    languages(receipt.get("languages"))
    if (receipt["full_page"] and "recovery_limit" not in log and not receipt.get("compared_to")
            and len(receipt["pages"]) != log["last_page"] - log["first_page"] + 1):
        raise ValueError("incomplete full-page OCR record")
    previous = log["first_page"] - 1
    blank = set(log["blank_pages"])
    for row in receipt["pages"]:
        page = row.get("page") if isinstance(row, dict) else None
        if (type(page) is not int or not previous < page <= log["last_page"]
                or type(row.get("edge")) is not int or row["edge"] not in SCALES
                or ("disagreement" in row and row["disagreement"] not in ("text", "numbers", "empty"))):
            raise ValueError("invalid OCR page")
        previous = page
        if row.get("status") == "text":
            if (page in blank or type(row.get("words")) is not int or type(row.get("low_confidence")) is not int
                    or not 1 <= row["words"] <= 100_000 or not 0 <= row["low_confidence"] <= row["words"]
                    or type(row.get("characters")) is not int or not 1 <= row["characters"] <= MAX_PAGE_CHARS
                    or not isinstance(row.get("text_sha256"), str)
                    or not re.fullmatch("[0-9a-f]{64}", row["text_sha256"])):
                raise ValueError("invalid OCR evidence")
        elif (page not in blank or row.get("status") not in ("empty", "error")
              or ("reason" in row) != (row["status"] == "error")
              or not isinstance(row.get("reason", "-"), str) or not row.get("reason", "-")
              or set(row) - {"page", "status", "reason", "edge", "disagreement"}):
            raise ValueError("inconsistent blank OCR page")
    observed = markers(receipt)
    lengths = {r["page"]: r["characters"] for r in receipt["pages"] if r["status"] == "text"}
    for records in log.get("occurrences", {}).values():
        for record in records:
            marker = observed.get(record["page"])
            if marker and marker["text_sha256"] != record["text_sha256"]:
                raise ValueError("inconsistent OCR page fingerprint")
    for hit in quotes:
        page, pdf = hit["page"], hit["pdf"]
        if (("ocr" in pdf) != (page in observed) or pdf.get("ocr") != observed.get(page)
                or (page in lengths and pdf["offset"] + len(hit["quote"]) > lengths[page])):
            raise ValueError("inconsistent OCR excerpt")


def check_comparison(log, previous):
    """Additional observations must belong to the exact earlier file and physical pages."""
    scan = log.get("ocr", {})
    if "crosschecked" in scan:
        expected = [r["page"] for r in scan["pages"] if r["status"] != "error"]
        if (scan["crosschecked"] != expected or not all(type(p) is int for p in scan["crosschecked"])
                or any(r["edge"] != SCALES[0] for r in scan["pages"])):
            raise ValueError("invalid OCR comparison pages")
    if "compared_to" not in scan:
        return
    key = scan["compared_to"]
    if not isinstance(key, str) or not key:
        raise ValueError("invalid OCR comparison reference")
    earlier = previous.get((log.get("batch"), key))
    if not earlier or any(earlier.get(k) != log[k] for k in (
        "url", "method", "terms", "first_page", "last_page", "pages", "sha256",
    )):
        raise ValueError("unrelated OCR comparison")
    peer = earlier["ocr"]
    base = {r["page"]: r for r in peer["pages"]}
    if (scan["languages"] != peer["languages"] or scan["full_page"] != peer["full_page"]
            or [r["page"] for r in scan["pages"]] != peer.get("crosschecked")
            or "crosschecked" in scan or "recovery_limit" in log or "requested_occurrence" in log):
        raise ValueError("invalid OCR comparison")
    eligible = set()
    for row in scan["pages"]:
        page = row["page"]
        prior = base[page]
        if row["edge"] != SCALES[1] or row.get("disagreement") != prior.get("disagreement"):
            raise ValueError("inconsistent OCR comparison")
        if row["status"] == "error":
            continue
        changed = prior.get("text_sha256") != row.get("text_sha256")
        if changed != bool(row.get("disagreement")):
            raise ValueError("inconsistent OCR disagreement")
        if changed and row["status"] == "text":
            eligible.add(page)
    counts = {(r["page"], t): r["total"] for t, rows in earlier["occurrences"].items() for r in rows}
    for name, rows in log["occurrences"].items():
        if any(r["page"] not in eligible or r["total"] <= counts.get((r["page"], name), 0) for r in rows):
            raise ValueError("duplicate OCR comparison matches")
