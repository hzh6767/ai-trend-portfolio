#!/usr/bin/env python3
"""Optional printed-page benchmark. All text and page labels are fictional and generated locally."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
from decimal import Decimal
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from wide_web_search.model import term_key  # noqa: E402
from wide_web_search.pdf_extract import Pages, _convert, extract  # noqa: E402
from wide_web_search.pdf_ocr import compare_images, recognize  # noqa: E402
from wide_web_search.pdf_text import inspect_pages  # noqa: E402
from wide_web_search.pdfs import check_converter  # noqa: E402
from wide_web_search.transport import FetchError  # noqa: E402

MODELS = "chi_sim+eng"
SIZE = (600, 812)
FORMATS = ("scan", "header")
NUMBER = re.compile(r"(?<![a-z0-9])(?:\d+(?:[.,]\d+)+|\d{4,}|\d{2,}-\d+-\d+|[a-z]{1,8}-\d{3,})(?![a-z0-9])")


def example(index: int, group: int):
    """Declare the expected strings before the PDF renderer or either recognizer runs."""
    rng = random.Random(index + group * 123487)
    choose = rng.choice
    unit = "mm" if rng.randrange(3) else "m/s"
    value = f"{rng.randrange(10, 98)}.{rng.randrange(100):02d}"
    date = f"202{rng.randrange(1, 7)}-{rng.randrange(1, 13):02d}-{rng.randrange(1, 26):02d}"
    code = choose(["BM", "QX", "CR", "HF", "JB", "CN", "AX", "TQ"]) + "-" + str(rng.randrange(1000, 9999))
    site = choose(["东山公园", "白云大道", "三江码头", "金水路", "北苑小区", "和平广场", "梅花小径", "望海步道"])
    word = choose(["Correction", "Measurement", "Supplement", "Summary", "Appendix", "Record", "Check", "Inventory"])
    field = choose(["报告编号", "测量时间", "数据修正", "观测结果", "位置记录", "来源说明", "测量报告", "追加条目"])
    label = choose(["复查通过", "等待复查", "补充说明", "观测记录", "审批意见", "样本编号", "复查意见", "采样记录"])
    serial = str(rng.randrange(110000, 899999))
    expected = {"date": date, "number": value, "id": code, "plain": serial}
    if index % 4 == 0:
        expected.update(word=word, unit=value+" "+unit)
        lines = [
            f"Field note   {word}", f"Inventory code   {code}", f"Series dated   {date}",
            f"Result   {value} {unit}", f"Sample   {serial}", "Archival reference",
        ]
    elif index % 4 == 1:
        expected.update(site=site, detail=field, assertion=label, unit=value+" 毫米")
        lines = [
            f"地点    {site}", f"{field}    {date}", f"项目    {code}",
            f"修正值    {value} 毫米", f"{label}    {serial}", "机构    河畔观测站",
        ]
    else:
        expected.update(site=site, word=word, detail=field, unit=value+" "+unit)
        lines = [
            f"{site}  试验数据", f"{word}   {code}", f"{field}  结果",
            f"Value   {value} {unit}", f"Date   {date}", f"样本    {serial}",
        ]
    return {
        "index": index, "lines": lines, "expected": expected,
        "size": choose([10, 11, 12, 13, 14, 15, 16, 18, 21, 22]),
        "font": choose(["Body", "Body2", "Mono"]),
        "edge": choose([950, 1250, 1560, 1760, 2000, 2400, 2800]),
    }


def render_batch(examples, fonts):
    """Use ReportLab only to generate the test pages. No optional imports in the runtime."""
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen.canvas import Canvas

    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    for name, filename in fonts.items():
        pdfmetrics.registerFont(TTFont(name, str(filename)))
    buffers = {key: BytesIO() for key in FORMATS}
    docs = {key: Canvas(buf, pagesize=SIZE, invariant=True) for key, buf in buffers.items()}
    for item in examples:
        layer = BytesIO()
        page = Canvas(layer, pagesize=SIZE, invariant=True)
        for n, line in enumerate(item["lines"]):
            page.setFont(item["font"] if line.isascii() else "STSong-Light", item["size"])
            page.drawString(52, SIZE[1]-88-n*(item["size"]+24), line)
        page.showPage()
        page.save()
        image = _convert("pdftoppm", ["-png", "-singlefile", "-scale-to", str(item["edge"]), "-"],
                         layer.getvalue(), size=2_000_000)
        raster = ImageReader(BytesIO(image))
        for key, doc in docs.items():
            doc.drawImage(raster, 0, 0, *SIZE)
            if key == "header":
                doc.setFont("Body", 10)
                doc.drawString(41, SIZE[1]-27, f"Series notebook     |     Printed page {item['index'] + 1}")
            doc.showPage()
    for doc in docs.values():
        doc.save()
    return {key: buf.getvalue() for key, buf in buffers.items()}


def nearby(fields):
    """Check minute, predeclared changes to an amount, code, serial or unit."""
    value = Decimal(fields["number"])
    offsets = (-101, -100, -99, -10, -1, 1, 10, 99, 100, 101)
    close = [f"{value + Decimal(d)/100:.2f}" for d in offsets]
    unit = fields["unit"].split(" ", 1)[1]
    code, serial = fields["id"], int(fields["plain"])
    probes = close + [v + " " + unit for v in close]
    for distance in (1, -1, 10, -10, 100, -100):
        probes.extend([code[:3] + str(int(code[3:])+distance), str(serial+distance)])
    return [*probes, fields["number"]+" km", str(value * 100)]


def matches(text, terms):
    if not terms:
        return set()
    return set(inspect_pages(Pages(1, 1, (text,)), terms)[0]["matches"])


def numeric_errors(example, images):
    original = "\n".join(example["lines"])
    negative = set(nearby(example["expected"]))
    negative -= matches(original, sorted(negative))
    wrong = set.union(*(matches(t, sorted(negative)) for t in images))
    # Also examine mistakes we did not predict. An erroneous decimal may be
    # much farther from the true value than the predeclared alternatives.
    extra = {v for text in images for v in NUMBER.findall(term_key(text))}
    extra -= set(NUMBER.findall(term_key(original)))
    extra -= matches(original, sorted(extra))
    candidates = [matches(t, sorted(extra)) for t in images]
    return {
        "probes": len(negative), "probe_matches": sorted(wrong),
        "unsupported": sorted(set.union(*candidates)),
        "unsupported_in_both": sorted(set.intersection(*candidates)),
    }


def score_slice(data, examples, first):
    original = extract(data, first, len(examples))
    terms = sorted({t for item in examples for t in item["expected"].values()})
    part, scan = recognize(data, original, MODELS, full=True)
    other = compare_images(data, part, scan, "test")
    alternate, extra = other if other else (part, scan)
    if any(r["status"] == "error" for log in (scan, extra) for r in log["pages"]):
        raise ValueError("check local OCR tools, a page conversion failed")
    proof, quotes = inspect_pages(part, terms)
    supplement, more = inspect_pages(alternate, terms, baseline=proof["occurrences"])
    retained = {(q["page"], term) for q in quotes + more for term in q["terms"]}
    for offset, item in enumerate(examples):
        page = first + offset
        expected = set(item["expected"].values())
        found = {term for row in (proof, supplement) for term, pages in row["matches"].items() if page in pages}
        quoted = {term for number, term in retained if number == page}
        yield {
            "index": item["index"], "page": page, "expected": len(expected),
            "matched": len(expected & found), "quoted": len(expected & quoted),
            "missed": sorted(expected - found), "not_quoted": sorted(expected - quoted),
            **numeric_errors(item, [part.text[offset], alternate.text[offset]]),
        }


def run(out, group, count, font_dir):
    check_converter(MODELS)
    fonts = {
        "Body": font_dir/"dejavu/DejaVuSans.ttf",
        "Body2": font_dir/"liberation/LiberationSerif-Regular.ttf",
        "Mono": font_dir/"dejavu/DejaVuSansMono.ttf",
    }
    if not fonts["Body2"].exists():
        fonts["Body2"] = font_dir/"liberation2/LiberationSerif-Regular.ttf"
    if not all(f.is_file() for f in fonts.values()):
        raise ValueError("choose --font-dir with the DejaVu and Liberation TrueType families")
    out.mkdir(parents=True, exist_ok=False)
    labels = [example(i, group) for i in range(count)]
    (out/"labels.json").write_text(json.dumps(labels, ensure_ascii=False, indent=2), encoding="utf-8")
    report = {
        "group": group, "pages_per_format": count,
        "font_sha256": {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in fonts.items()},
    }
    for start in range(0, count, 8):
        batch = labels[start:start+8]
        for name, data in render_batch(batch, fonts).items():
            pdf = f"{name}-{start//8 + 1}.pdf"
            (out/pdf).write_bytes(data)
            rows = report.setdefault(name, {"pages": []})["pages"]
            for first in range(1, len(batch)+1, 4):
                for row in score_slice(data, batch[first-1:first+3], first):
                    rows.append({"file": pdf, **row})
        print(f"Checked {start+len(batch)} pages in each format", file=sys.stderr, flush=True)
    for name in FORMATS:
        rows = report[name]["pages"]
        totals = {key: sum(r[key] for r in rows) for key in ("expected", "matched", "quoted", "probes")}
        totals.update({key: sum(len(r[key]) for r in rows)
                       for key in ("probe_matches", "unsupported", "unsupported_in_both")})
        report[name]["totals"] = totals
    (out/"results.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return {key: report[key]["totals"] for key in FORMATS}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="New output directory for the synthetic PDFs and results")
    parser.add_argument("--group", type=int, default=1, choices=(1, 2))
    parser.add_argument("--pages", type=int, help="One to 48 pages per format, defaults to the published group size")
    parser.add_argument("--font-dir", type=Path, default=Path("/usr/share/fonts/truetype"))
    args = parser.parse_args()
    count = (48 if args.group == 1 else 32) if args.pages is None else args.pages
    if not 1 <= count <= 48 or args.out.exists():
        parser.error("choose a new directory and 1–48 pages")
    try:
        print(json.dumps(run(args.out, args.group, count, args.font_dir), indent=2))
    except (FetchError, ImportError, ValueError, OSError) as exc:
        parser.error(str(exc))
