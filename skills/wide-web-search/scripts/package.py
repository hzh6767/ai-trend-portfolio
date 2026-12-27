"""Build deterministic skill and zipapp archives using only the standard library."""

from __future__ import annotations

import argparse
import hashlib
import io
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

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


def archive(entries: dict[str, bytes]) -> bytes:
    output = io.BytesIO()
    with ZipFile(output, "w") as stream:
        for name, content in sorted(entries.items()):
            info = ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            stream.writestr(info, content, compress_type=ZIP_DEFLATED, compresslevel=9)
    return output.getvalue()


def build(dest: Path):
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
                "scripts/evaluate_websites.py",
                "references/website-test.md",
                "references/formats.md",
                "references/integration.md",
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
    skill = {PREFIX + "/" + p.relative_to(ROOT).as_posix(): p.read_bytes() for p in bundle}
    app = {p.relative_to(ROOT / "src").as_posix(): p.read_bytes() for p in RUNTIME}
    app["__main__.py"] = b"from wide_web_search.cli import main\nraise SystemExit(main())\n"
    app["LICENSE"] = (ROOT / "LICENSE").read_bytes()
    for filename, data in (
        (f"{PREFIX}-{__version__}.zip", archive(skill)),
        (PREFIX + ".pyz", archive(app)),
    ):
        (dest / filename).write_bytes(data)
        print(hashlib.sha256(data).hexdigest(), filename)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    build(parser.parse_args().out)
