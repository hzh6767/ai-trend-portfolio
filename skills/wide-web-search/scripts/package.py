"""Build deterministic skill and zipapp archives using only the standard library."""

from __future__ import annotations

import argparse
import hashlib
import io
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from wide_web_search import __version__  # noqa: E402

PREFIX = "wide-web-search"
PACKAGE = ROOT / "src" / "wide_web_search"
RUNTIME = [
    *PACKAGE.glob("*.py"),
    *PACKAGE.glob("assets/*.html"),
    *PACKAGE.glob("assets/*.js"),
    *PACKAGE.glob("assets/*.css"),
]


def source(path: Path) -> bytes:
    # All package files are UTF-8 text. Normalize checkout line endings so
    # Windows and Unix builds contain the same code and the same CSP inputs.
    return path.read_text(encoding="utf-8").encode("utf-8")


def archive(entries: dict[str, bytes], *, stored=False) -> bytes:
    output = io.BytesIO()
    with ZipFile(output, "w") as stream:
        for name, content in sorted(entries.items()):
            info = ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            if stored:
                stream.writestr(info, content, compress_type=ZIP_STORED)
            else:
                stream.writestr(info, content, compress_type=ZIP_DEFLATED, compresslevel=9)
    return output.getvalue()


def build(dest: Path, *, stored=False):
    dest.mkdir(parents=True, exist_ok=True)
    bundle = [
        *RUNTIME,
        *(
            ROOT / name
            for name in (
                "SKILL.md",
                "agents/openai.yaml",
                "README.md",
                "README.en.md",
                "LICENSE",
                "pyproject.toml",
                "examples/extra.jsonl",
                "examples/website-targets.json",
                "examples/feed-labels.json",
                "examples/headline-labels.json",
                "examples/sitemap-labels.json",
                "examples/pdf-labels.json",
                "examples/pdf-daily.txt",
                "examples/ocr-review.html",
                "scripts/evaluate_pdfs.py",
                "scripts/benchmark_pdfs.py",
                "scripts/try_ocr.py",
                "scripts/benchmark_scans.py",
                "scripts/evaluate_sitemaps.py",
                "scripts/evaluate_headlines.py",
                "scripts/evaluate_feeds.py",
                "scripts/evaluate_websites.py",
                "scripts/evaluate_dates.py",
                "references/website-test.md",
                "references/date-evaluation.md",
                "references/feed-evaluation.md",
                "references/headline-evaluation.md",
                "references/sitemap-evaluation.md",
                "references/pdf-evaluation.md",
                "references/ocr.md",
                "references/formats.md",
                "references/integration.md",
                "references/releases.md",
                "scripts/search.py",
                "scripts/package.py",
                "scripts/check.py",
                "tests/__init__.py",
            )
        ),
        *ROOT.glob("tests/test_*.py"),
    ]
    if any(p.is_symlink() or not p.resolve().is_relative_to(ROOT) for p in bundle):
        raise ValueError("unexpected file in build inputs")
    skill = {PREFIX + "/" + p.relative_to(ROOT).as_posix(): source(p) for p in bundle}
    app = {p.relative_to(ROOT / "src").as_posix(): source(p) for p in RUNTIME}
    app["__main__.py"] = b"from wide_web_search.cli import main\nraise SystemExit(main())\n"
    app["LICENSE"] = source(ROOT / "LICENSE")
    sums = []
    for filename, data in (
        (f"{PREFIX}-{__version__}.zip", archive(skill, stored=stored)),
        (PREFIX + ".pyz", archive(app, stored=stored)),
    ):
        (dest / filename).write_bytes(data)
        line = hashlib.sha256(data).hexdigest() + "  " + filename
        sums.append(line)
        print(line)
    (dest / "SHA256SUMS.txt").write_bytes(("\n".join(sums) + "\n").encode("ascii"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    parser.add_argument(
        "--stored", action="store_true",
        help="Reproduce the published archives without platform-specific compression",
    )
    args = parser.parse_args()
    build(args.out, stored=args.stored)
