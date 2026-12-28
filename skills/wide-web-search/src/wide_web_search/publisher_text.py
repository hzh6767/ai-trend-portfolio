"""Decode publisher text with a fixed, explicit set of legacy encoding fallbacks."""

from __future__ import annotations

import re
from html.parser import HTMLParser

# Prefer UTF-8, including Unicode snapshots supplied by MCP. Only use a
# non-UTF-8 decoder when the source both needs it and declares it.
CHARSETS = {
    "gb2312": "gb18030", "gbk": "gb18030", "gb18030": "gb18030",
    "big5": "big5", "big5hkscs": "big5hkscs",
    "shiftjis": "cp932", "sjis": "cp932", "windows31j": "cp932", "cp932": "cp932",
    "eucjp": "euc_jp", "euckr": "euc_kr",
    "windows1252": "cp1252", "iso88591": "iso8859_1",
}
XML_ENCODING = re.compile(
    r"""^\s*<\?xml\s[^?>]*?\bencoding\s*=\s*['"]([A-Za-z0-9_.-]{1,32})['"]""", re.I,
)


class _Meta(HTMLParser):
    def __init__(self):
        super().__init__()
        self.value = ""

    def handle_starttag(self, tag, attrs):
        if tag != "meta" or self.value:
            return
        values = {k: v or "" for k, v in attrs}
        self.value = values.get("charset", "").strip()
        if not self.value and values.get("http-equiv", "").lower().strip() == "content-type":
            found = re.search(
                r"""(?:^|;)\s*charset\s*=\s*['"]?([a-zA-Z0-9_.-]{1,32})""",
                values.get("content", ""), re.I,
            )
            if found:
                self.value = found[1]


def decode(data: bytes, *, html=False, allow_replacements=False):
    """Return normalized text and the decoder name for the audit."""
    try:
        return data.decode("utf-8-sig"), "utf-8"
    except UnicodeDecodeError:
        pass
    head = data[:1024].decode("latin1")
    declared = ""
    if html:
        parser = _Meta()
        parser.feed(head)
        parser.close()
        declared = parser.value
    if not declared:
        match = XML_ENCODING.match(head)
        if match:
            declared = match[1]
    encoding = CHARSETS.get(declared.lower().replace("-", "").replace("_", ""))
    if encoding:
        return data.decode(encoding), encoding
    if allow_replacements and not declared:
        text = data.decode("utf-8-sig", errors="replace")
        if text.count("\ufffd") <= max(5, len(text) // 1000):
            return text, "utf-8-replaced"
    raise UnicodeError("unsupported publisher encoding")
