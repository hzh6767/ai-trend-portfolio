#!/usr/bin/env python3
"""Build and check a fictional four-page PDF locally, including a searchable page header."""

from __future__ import annotations

import argparse
import base64
import hashlib
import html
import json
import re
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from wide_web_search.demo import demo  # noqa: E402
from wide_web_search.pdf_extract import _convert  # noqa: E402
from wide_web_search.pdfs import check_converter, local_pages  # noqa: E402
from wide_web_search.render import export  # noqa: E402
from wide_web_search.transport import FetchError  # noqa: E402

URL = "https://example.org/fictional/observations.pdf"
EXPECTED = {
    1: ["HF-27", "18.25 mm"],
    2: ["HF-99", "21.75 mm", "East gate"],
    3: ["HF-99", "19.50 mm", "Correction", "Printed header"],
}


def _stream(data, attrs=b""):
    return b"<< " + attrs + b" /Length %d >>\nstream\n" % len(data) + data + b"\nendstream"


def _pdf(pages):
    """Each page has optional selectable lines and one optional grayscale image."""
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>"]
    ids = []
    for lines, picture in pages:
        resource = b"/Font << /F1 3 0 R >>"
        content = bytearray()
        if picture is not None:
            width, height, gray = picture
            attrs = (
                b"/Type /XObject /Subtype /Image /Width %d /Height %d " % (width, height)
                + b"/ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode"
            )
            objects.append(_stream(zlib.compress(gray), attrs))
            resource += b" /XObject << /Scan %d 0 R >>" % len(objects)
            content.extend(b"q 540 0 0 720 0 0 cm /Scan Do Q\n")
        for y, phrase in lines:
            content.extend(b"BT /F1 18 Tf 44 %d Td (%s) Tj ET\n" % (y, phrase.encode("ascii")))
        objects.append(_stream(content))
        objects.append(b"<< /Type /Page /Parent 2 0 R /Resources << " + resource
                       + b" >> /Contents %d 0 R >>" % len(objects))
        ids.append(b"%d 0 R" % len(objects))
    objects[1] = b"<< /Type /Pages /MediaBox [0 0 540 720] /Count %d /Kids [" % len(ids) + b" ".join(ids) + b"] >>"
    data, offsets = bytearray(b"%PDF-1.4\n"), []
    for index, content in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(b"%d 0 obj\n" % index + content + b"\nendobj\n")
    start = len(data)
    data.extend(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    for pos in offsets:
        data.extend(b"%010d 00000 n \n" % pos)
    data.extend(b"trailer\n<< /Root 1 0 R /Size %d >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects)+1, start))
    return bytes(data)


def _scan(lines):
    image = _convert("pdftoppm", ["-singlefile", "-gray", "-scale-to", "1800", "-"],
                     _pdf([(lines, None)]), size=4_000_000)
    head = re.match(rb"P5\s+(\d+) (\d+)\s+255\r?\n", image)
    if not head:
        raise ValueError("expected a grayscale PGM from pdftoppm")
    width, height = map(int, head.groups())
    gray = image[head.end():]
    if len(gray) != width * height:
        raise ValueError("unrecognized PGM dimensions")
    return width, height, gray


def sample():
    return _pdf([
        ([(615, "Fictional field notes"), (548, "Station HF-27"), (500, "First reading 18.25 mm")], None),
        ([], _scan([(610, "East gate"), (548, "Station HF-99"), (500, "Reading 21.75 mm")])),
        ([(682, "Printed header")], _scan([
            (615, "Correction"), (548, "Station HF-99"), (500, "Updated value 19.50 mm"),
        ])),
        ([], None),
    ])


def score(doc):
    expected = {(p, term) for p, terms in EXPECTED.items() for term in terms}
    matched = {(p, term) for r in doc.audit["pdf_reads"] for term, pages in r["matches"].items() for p in pages}
    quoted = {(h["page"], t) for h in doc.hits if h.get("pdf") for t in h["pdf"]["terms"]}
    item = doc.audit["pdf_coverage"]["items"][0]
    return {
        "expected": len(expected), "matched": len(expected & matched),
        "in_excerpts": len(expected & quoted), "missing": sorted(expected - matched),
        "pages_without_text": item.get("blank_examples", []),
        "check_numbers_on_pages": item.get("ocr_number_pages", []),
    }


def review(data, doc, result):
    """Pair real snippets with the corresponding original page. Self-contained, no scripts."""
    template = (ROOT / "examples/ocr-review.html").read_text(encoding="utf-8")
    titles = ("普通文字", "扫描图像", "带页眉的扫描件", "空白页")
    captions = (
        ("第一条观测", "常规文字层可以直接检索。第 1 页记录 HF-27 站的读数。"),
        ("留意东门的初次读数", "HF-99 站的记录在图片中。再看第 3 页，对照同一站点的更正。"),
        ("原始记录有更正", "页眉可以复制。正文是一张图片，HF-99 的更正值要在这里核对。"),
        ("保留真实页码", "这是一张特意留白的纸。没有文字的页面同样要记录，以免后面的页码错位。"),
    )
    controls, radio, rules, panels = [], [], [], []
    for page, title in enumerate(titles, 1):
        marker = f"s{page}"
        checked = " checked" if page == 3 else ""
        radio.append(f'<input class="sheet" type="radio" name="page" id="{marker}"{checked}>')
        controls.append(f'<label for="{marker}"><span>0{page}</span>{title}</label>')
        rules.append(
            f'#{marker}:checked ~ .panel.p{page}' + '{display:grid}'
            + f'#{marker}:checked ~ .options [for="{marker}"]'
            + '{color:white;background:var(--sea);border-color:var(--sea)}'
            + f'#{marker}:focus-visible ~ .options [for="{marker}"]' + '{outline:3px solid #bb6220;outline-offset:3px}'
        )
        png = _convert("pdftoppm", ["-f", str(page), "-l", str(page), "-singlefile",
                                  "-scale-to", "1250", "-png", "-"], data, size=2_000_000)
        if not png.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("expected PNG page output")
        image = base64.b64encode(png).decode("ascii")
        heading, note = captions[page-1]
        rows = [hit for hit in doc.hits if hit.get("pdf") and hit["page"] == page]
        panels.append(
            f'<section class="panel p{page}"><figure><figcaption>PDF 原页 · {title}<span>0{page} / 04</span></figcaption>'
            f'<img src="data:image/png;base64,{image}" width="938" height="1250" alt="第 {page} 页，{heading}">'
            '<details><summary>展开或收起整页</summary></details></figure>'
            f'<div class="notes"><h2>{heading}</h2><p>{note}</p>'
        )
        for machine, label in ((False, "普通提取"), (True, "OCR 摘录")):
            group = [hit for hit in rows if bool(hit["pdf"].get("ocr")) == machine]
            panels.append(f"<h3>{label}</h3>")
            if not group:
                panels.append("<p>本页没有保存这类摘录。</p>")
            for hit in group:
                css = "machine" if machine else "direct"
                panels.append(f'<blockquote class="{css}">{html.escape(hit["quote"])}</blockquote>')
        panels.append('<div class="tags">')
        for term in EXPECTED.get(page, []):
            hits = [r for r in rows if term in r["pdf"]["terms"]]
            native = any("ocr" not in r["pdf"] for r in hits)
            kind, prefix = ("", "原文") if native else ("new", "OCR 新增") if hits else ("miss", "缺少摘录")
            panels.append(f'<span class="{kind}">{prefix} · {html.escape(term)}</span>')
        panels.append("</div></div></section>")
    values = {
        "PDF": base64.b64encode(data).decode("ascii"), "DIGEST": result["sha256"],
        "RULES": "\n".join(rules), "CONTROLS": "".join(controls),
        "PANELS": "".join(panels), "RADIO": "".join(radio),
        "BEFORE": str(result["before"]["in_excerpts"]) + "/9",
        "AFTER": str(result["with_ocr"]["in_excerpts"]) + "/9",
    }
    return re.sub(r"@@([A-Z]+)@@", lambda m: values[m[1]], template)


def run(folder):
    check_converter("eng")
    data = sample()
    terms = list(dict.fromkeys(word for words in EXPECTED.values() for word in words))
    initial = local_pages(demo(), data, URL, terms=terms)
    before = score(initial)
    reviewed = local_pages(initial, data, URL, terms=terms, ocr="eng", ocr_all=True)
    result = {
        "example": "Fictional document. Compare the supplied observations.pdf with the excerpts.",
        "url_label": URL, "sha256": hashlib.sha256(data).hexdigest(),
        "before": before, "with_ocr": score(reviewed),
    }
    webpage = review(data, reviewed, result)
    folder.mkdir(parents=True, exist_ok=False)
    (folder / "review.html").write_text(webpage, encoding="utf-8")
    (folder / "observations.pdf").write_bytes(data)
    export(initial, folder / "before")
    export(reviewed, folder / "with-ocr")
    (folder / "score.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="A new output directory")
    args = parser.parse_args()
    try:
        if args.out.exists():
            parser.error("choose a new output directory")
        print(json.dumps(run(args.out), indent=2))
    except (FetchError, ValueError, OSError) as exc:
        parser.error(str(exc))
