"""Read bounded page slices with Poppler, or use caller-supplied page-separated text."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import threading
from dataclasses import dataclass

from .model import clean
from .transport import FetchError

MAX_FILE_BYTES = 12 * 1024 * 1024
MAX_TEXT_BYTES = 6 * 1024 * 1024
MAX_PAGES = 40
MAX_LENGTH = 100_000
MAX_PAGE_CHARS = 200_000
# Avoid combining adjacent numeric columns into a thousands-grouped amount.
COLUMNS = re.compile(r"\t+| {3,}|(?<=\d) *\n *(?=\d)")


def page_text(value):
    """Normalize line wrapping and whitespace without crossing page boundaries."""
    parts = (clean(item, MAX_PAGE_CHARS) for item in COLUMNS.split(value))
    return "\t".join(part for part in parts if part)


@dataclass(frozen=True)
class Pages:
    total: int
    first: int
    text: tuple[str, ...]


def _unavailable(name):
    return "ocr_unavailable" if name == "tesseract" else "poppler_unavailable"


def _program(name):
    path = shutil.which(name)
    if not path:
        raise FetchError(_unavailable(name))
    return os.path.abspath(path)


def require_poppler():
    """Fail before a network read if the optional converters are not installed."""
    _program("pdfinfo")
    _program("pdftotext")


def _convert(name, options, data, *, size, timeout=15):
    """Pipe bytes to a fixed utility. No file names, shell, stderr or unbounded stdout."""
    binary = _program(name)
    # Some platform builds write font caches at a path relative to the
    # converter's working directory, even with all input and output on pipes.
    try:
        with tempfile.TemporaryDirectory(prefix="pdf-read-") as root:
            workdir = os.path.join(root, "run", "worker")
            os.makedirs(workdir)
            env = {**os.environ, "LC_ALL": "C", "OMP_THREAD_LIMIT": "1", "XDG_CACHE_HOME": root}
            if env.get("TESSDATA_PREFIX"):
                env["TESSDATA_PREFIX"] = os.path.abspath(env["TESSDATA_PREFIX"])
            return _pipe(binary, name, options, data, size, timeout, workdir, env)
    except OSError as exc:
        raise FetchError("pdf_converter_workspace") from exc


def _pipe(binary, name, options, data, size, timeout, workdir, env):
    try:
        child = subprocess.Popen(
            [binary, *options], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, cwd=workdir, env=env,
        )
    except OSError as exc:
        raise FetchError(_unavailable(name)) from exc

    def write():
        try:
            with child.stdin:
                child.stdin.write(data)
        except OSError:
            pass  # A converter can stop early on a damaged or encrypted input.

    expired = threading.Event()

    def terminate():
        expired.set()
        child.kill()

    writer = threading.Thread(target=write, daemon=True)
    timer = threading.Timer(timeout, terminate)
    try:
        try:
            timer.start()
            writer.start()
        except RuntimeError as exc:
            raise FetchError("pdf_converter_busy") from exc
        try:
            value = child.stdout.read(size + 1)
        except OSError as exc:
            raise FetchError("pdf_unreadable") from exc
        if len(value) > size:
            raise FetchError("pdf_text_limit")
        code = child.wait()
        if expired.is_set():
            raise FetchError("pdf_timeout")
        if code:
            if name == "tesseract":
                raise FetchError("ocr_failed")
            raise FetchError("pdf_copy_restricted" if code == 3 else "pdf_unreadable")
        return value
    finally:
        timer.cancel()
        if child.poll() is None:
            child.kill()
        child.wait()
        child.stdout.close()
        if writer.ident is not None:
            writer.join()
        else:
            child.stdin.close()
        if timer.ident is not None:
            timer.join()


def _split(data):
    if len(data) > MAX_TEXT_BYTES:
        raise FetchError("pdf_text_limit")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeError as exc:
        raise FetchError("pdf_text_encoding") from exc
    if "\x00" in text or text.startswith("%PDF-"):
        raise FetchError("pdf_text_encoding")
    # Each emitted form feed ends one physical page. Dropping all trailing
    # separators would silently lose blank pages at the end of the file.
    pages = text.replace("\r\n", "\n").replace("\r", "\n").split("\f")
    if len(pages) > 1 and pages[-1] in ("", "\n"):
        pages.pop()
    if len(pages) > MAX_LENGTH:
        raise FetchError("pdf_page_limit")
    return pages


def extract(data: bytes, first: int, limit: int, *, text=False) -> Pages:
    """Return physical page numbers, including empty or image-only pages."""
    if type(first) is not int or type(limit) is not int or first < 1 or not 1 <= limit <= MAX_PAGES:
        raise ValueError("invalid PDF page interval")
    if len(data) > MAX_FILE_BYTES:
        raise FetchError("pdf_file_limit")
    if text:
        all_pages = _split(data)
        total = len(all_pages)
    else:
        if not data.startswith(b"%PDF-"):
            raise FetchError("pdf_signature")
        info = _convert("pdfinfo", ["-"], data, size=64 * 1024)
        counts = re.findall(rb"(?m)^Pages:[ \t]*([0-9]{1,8})[ \t]*\r?$", info)
        if len(counts) != 1 or int(counts[0]) < 1:
            raise FetchError("pdf_page_count")
        total = int(counts[0])
        if total > MAX_LENGTH:
            raise FetchError("pdf_page_limit")
        if re.search(rb"(?im)^Encrypted:.*copy:no", info):
            raise FetchError("pdf_copy_restricted")
    if first > total:
        raise FetchError("pdf_page_out_of_range")
    last = min(total, first + limit - 1)
    if text:
        pages = all_pages[first - 1:last]
    else:
        raw = _convert(
            "pdftotext",
            ["-f", str(first), "-l", str(last), "-layout", "-enc", "UTF-8", "-eol", "unix", "-", "-"],
            data, size=MAX_TEXT_BYTES,
        )
        pages = _split(raw)
    if len(pages) != last - first + 1:
        raise FetchError("pdf_page_count")
    return Pages(total, first, tuple(pages))
