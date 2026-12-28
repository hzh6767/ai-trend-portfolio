"""Keep per-page term counts and plan focused PDF rechecks across receipts."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .model import term_key
from .publisher_terms import MAX_TERMS

CONTEXT = 24
MAX_EXCERPTS = 8
MAX_RECOVERY = 64


def merged_intervals(ranges):
    merged = []
    for start, stop in sorted(ranges):
        if merged and start <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], stop)
        else:
            merged.append([start, stop])
    return merged


def _covered(ranges, total):
    """Merge overlapping excerpt ranges without double-counting a repeated check."""
    merged = merged_intervals(ranges)
    count = sum(stop - start + 1 for start, stop in merged)
    if count == total:
        return count, None
    return count, merged[0][1] + 1 if merged and merged[0][0] == 1 else 1


def occurrence_coverage(logs, *, digest="", term="", intervals=False):
    """Combine the same term and input bytes, across rechecks and reordered term sets."""
    wanted = term_key(term)
    grouped = {}
    for log in logs:
        if log["status"] == "error" or (digest and log["sha256"] != digest):
            continue
        scan = log.get("ocr", {})
        images = {r["page"]: r for r in scan.get("pages", []) if r["status"] == "text"}
        for name, positions in log.get("occurrences", {}).items():
            key = term_key(name)
            if wanted and key != wanted:
                continue
            for row in positions:
                # Different converters can extract different text from the same bytes.
                group = log["sha256"], key, row["page"], row["text_sha256"]
                item = grouped.setdefault(group, {
                    "term": name, "sha256": log["sha256"], "page": row["page"],
                    "total": row["total"], "text_sha256": row["text_sha256"],
                    "ranges": [], "context_ranges": [], "refs": [],
                })
                if item["total"] != row["total"]:
                    raise ValueError("inconsistent PDF occurrence counts for the same extracted text")
                item["ranges"].extend(row["quoted"])
                item["context_ranges"].extend(row["with_context"])
                item["refs"].append(log["ref"])
                if row["page"] in images:
                    specs = item.setdefault("ocr_languages", [])
                    if scan["languages"] not in specs:
                        specs.append(scan["languages"])
                    scales = item.setdefault("ocr_scales", {}).setdefault(scan["languages"], [])
                    image = images[row["page"]]
                    if image["edge"] not in scales:
                        scales.append(image["edge"])
                    change = image.get("disagreement")
                    if change and item.get("ocr_disagreement") != "numbers":
                        item["ocr_disagreement"] = change
                elif intervals:
                    item["native"] = True
    for item in grouped.values():
        count, missing = _covered(item["ranges"], item["total"])
        inner, next_context = _covered(item["context_ranges"], item["total"])
        if not intervals:
            del item["ranges"], item["context_ranges"]
        item.update(quoted=count, missing=item["total"] - count, first_unquoted=missing,
                    with_context=inner, edge=count - inner, first_context_gap=next_context)
    return sorted(grouped.values(), key=lambda r: (r["page"], term_key(r["term"])))


def check_occurrences(log, quotes):
    if "occurrences" not in log:
        return
    if set(log["occurrences"]) != set(log["matches"]):
        raise ValueError("inconsistent PDF occurrence terms")
    evidence, contexts = {}, {}
    for hit in quotes:
        data = hit["pdf"]
        if set(data.get("ordinals", {})) != set(data["terms"]):
            raise ValueError("inconsistent PDF excerpt ordinal terms")
        if not set(data["context_ordinals"]).issubset(data["terms"]):
            raise ValueError("invalid PDF context terms")
        for name, interval in data["ordinals"].items():
            if (not isinstance(interval, list) or len(interval) != 2
                    or any(type(n) is not int for n in interval) or not 1 <= interval[0] <= interval[1]):
                raise ValueError("invalid PDF excerpt ordinals")
            evidence.setdefault((name, hit["page"]), []).append(interval)
            if name in data["context_ordinals"]:
                inner = data["context_ordinals"][name]
                if (not isinstance(inner, list) or len(inner) != 2
                        or any(type(n) is not int for n in inner)
                        or not interval[0] <= inner[0] <= inner[1] <= interval[1]):
                    raise ValueError("invalid PDF context ordinals")
                contexts.setdefault((name, hit["page"]), []).append(inner)
    missing = {}
    for term, rows in log["occurrences"].items():
        if [r["page"] for r in rows] != log["matches"][term]:
            raise ValueError("inconsistent PDF occurrence page")
        for row in rows:
            total = row["total"]
            if (type(total) is not int or total < 1
                    or not re.fullmatch("[0-9a-f]{64}", row["text_sha256"])):
                raise ValueError("invalid PDF occurrence count or page fingerprint")
            end = 0
            for a, b in row["quoted"]:
                if type(a) is not int or type(b) is not int or not end < a <= b <= total:
                    raise ValueError("invalid PDF quotation interval")
                end = b
            actual = evidence.pop((term, row["page"]), [])
            if merged_intervals(actual) != row["quoted"]:
                raise ValueError("inconsistent PDF ordinal references")
            if merged_intervals(contexts.pop((term, row["page"]), [])) != row["with_context"]:
                raise ValueError("inconsistent PDF context references")
            covered, _ = _covered(row["quoted"], total)
            if total > covered:
                missing[term] = missing.get(term, 0) + total - covered
    if evidence or missing != log["unquoted_occurrences"]:
        raise ValueError("inconsistent PDF omission count")


@dataclass(frozen=True)
class Recovery:
    digest: str
    first: int
    pages: int
    limit: int
    targets: dict
    terms: list
    omitted: int


def plan_recovery(history, terms, pages, limit, *, ocr=None):
    """Use only stored receipts to choose a single page interval before any download."""
    digest = next((row["sha256"] for row in reversed(history) if row["status"] != "error"), "")
    wanted = {term_key(name) for name in terms}
    remaining = [
        item for item in occurrence_coverage(history, digest=digest, intervals=True)
        if item["first_context_gap"] and (not wanted or term_key(item["term"]) in wanted)
    ]
    if not remaining:
        raise ValueError("no unquoted or edge-clipped PDF occurrences for this URL, edition and term selection")
    def layer(row):
        if row.get("native"):
            return 0
        scales = row.get("ocr_scales", {}).get(ocr, [])
        return scales[0] if scales else None

    # Keep each page on one reproducible layer per pass. The next invocation
    # will see the updated context ranges and can move to the next reading.
    eligible = [item for item in remaining if layer(item) is not None]
    if not eligible:
        raise ValueError("recover these OCR excerpts with --ocr " + remaining[0]["ocr_languages"][0])
    eligible.sort(key=lambda item: (item["page"], layer(item)))
    first = eligible[0]["page"]
    layers = {}
    names, targets, omitted = {}, {}, set()
    last = first
    for item in eligible:
        page = item["page"]
        if page >= first + pages:
            break
        if layers.setdefault(page, layer(item)) != layer(item):
            continue
        key = term_key(item["term"])
        if key not in names and len(names) == MAX_TERMS:
            omitted.add(key)
            continue
        names.setdefault(key, item["term"])
        if (page, key) in targets:
            raise ValueError("multiple extracted versions of this page. Select a page and occurrence explicitly")
        targets[page, key] = item
        last = page
    return Recovery(digest, first, last - first + 1, limit, targets, list(names.values()), len(omitted))
