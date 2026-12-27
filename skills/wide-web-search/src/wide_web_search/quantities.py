"""Match numbers without silently changing the sign, scale or recorded precision.

These helpers operate on NFKC text. They never convert units or guess whether
a lone separator before exactly three digits means grouping or a decimal.
"""

from __future__ import annotations

import re

LATIN = r"0-9a-z\u00c0-\u02af"
# Deliberately small. A unit with a different spelling needs a separate search.
# Include the longer alternatives first so 'km/h' survives as a complete token.
UNITS = (
    r"(?:km/h|m/s|km2|m2|mm|cm|km|mg|kg|ml|mph|hz|°[cf]|"
    r"[gml]|[%‰]|平方公里|平方米|千米|公里|厘米|毫米|毫克|千克|公斤|毫升|摄氏度|摄氏|克|米|吨)"
)
# A punctuation grouping character is unambiguous when the other one
# separates a fractional part. A literal space cannot bridge two table cells.
BODY = (
    r"(?:[0-9]{1,3}(?:,[0-9]{3}){1,4}\.[0-9]{1,8}"
    r"|[0-9]{1,3}(?:\.[0-9]{3}){1,4},[0-9]{1,8}"
    r"|[0-9]{1,3}(?:[ '’][0-9]{3}){1,4}(?:[.,][0-9]{1,8})?"
    r"|[0-9]{1,15}(?:[.,][0-9]{1,8})?)"
)
SIGNED = r"(?:[+−-] ?)?"
NUMBER = re.compile(rf"({SIGNED})({BODY})(?: ?({UNITS}))?", re.IGNORECASE)


def _body_variants(raw: str) -> set[str]:
    simple = re.sub("[ '’]", "", raw)
    if "," in simple and "." in simple:
        decimal = max(simple.rfind("."), simple.rfind(","))
        integer = re.sub("[.,]", "", simple[:decimal])
        fraction = simple[decimal + 1 :]
    elif "." in simple or "," in simple:
        integer, fraction = re.split("[.,]", simple)
        if len(fraction) == 3 and len(integer) <= 3:
            return {raw}
    else:
        integer, fraction = simple, ""

    first = len(integer) % 3 or 3
    chunks = [integer[:first]] + [integer[n : n + 3] for n in range(first, len(integer), 3)]
    spellings = {"", " ", "'", "’"}
    variants = set()
    # Grouping with a comma or full stop alone can change an integer's value.
    # Accept punctuation groups only alongside an explicit decimal part.
    if not fraction:
        return {sep.join(chunks) for sep in spellings}
    for decimal in (".", ","):
        for sep in spellings | ({","} if decimal == "." else {"."}):
            variants.add(sep.join(chunks) + decimal + fraction)
    return variants


def amount_pattern(value: str) -> re.Pattern | None:
    match = NUMBER.fullmatch(value)
    if not match:
        return None
    sign, raw, unit = match.groups()
    before = rf"(?<![{LATIN}])(?<![0-9][.,'’])"
    if not sign:
        before += r"(?<![+−-])(?<![+−-] )"
    prefix = r"\+ ?" if sign.startswith("+") else r"[−-] ?" if sign else ""
    choices = sorted(_body_variants(raw) | {raw}, key=lambda item: (-len(item), item))
    # Avoid the suffix of '1 234 567.89' but keep successive years searchable.
    pieces = []
    for item in choices:
        starts_group = re.match(r"[0-9]{3}(?:[., '’]|$)", item)
        guard = r"(?<![0-9] )" if starts_group and not sign else ""
        pieces.append(guard + re.escape(item))
    literal = "(?:" + "|".join(pieces) + ")"
    tail = r"(?![.,][0-9])(?![ '’][0-9]{3}(?![0-9]))"
    if unit:
        tail += " ?" + re.escape(unit)
        if unit not in ("%", "‰"):
            tail += rf"(?![{LATIN}])"
        if unit in ("m", "km", "g", "mg", "kg", "ml", "l"):
            tail += r"(?!/)"
    else:
        tail += rf"(?! ?[%‰])(?:(?![{LATIN}])|(?={UNITS}(?![{LATIN}])))"
    return re.compile(before + prefix + literal + tail)
