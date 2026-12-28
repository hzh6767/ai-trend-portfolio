"""Translate match positions back to the original spelling of long passages."""

from __future__ import annotations

import unicodedata
from bisect import bisect_right

BLOCK = 256


def _fold(text):
    return unicodedata.normalize("NFKC", text).casefold()


class TextOffsets:
    """Reuse short prefix boundaries. NFKC and case folding may expand and contract
    different parts of the same string even when both strings have equal lengths.
    """

    def __init__(self, text: str, normalized: str):
        self.text = text
        self.size = len(normalized)
        self.direct = text == normalized or (text.isascii() and len(text) == self.size)
        if self.direct:
            return
        original, folded = [0], [0]
        while original[-1] < len(text):
            start = original[-1]
            end = min(start + BLOCK, len(text))
            # Keep a base and its combining marks together in the common case.
            while end < len(text) and unicodedata.combining(text[end]):
                end += 1
            segment = _fold(text[start:end])
            if not normalized.startswith(segment, folded[-1]):
                break
            original.append(end)
            folded.append(folded[-1] + len(segment))
        if original[-1] != len(text) or folded[-1] != self.size:
            # Composition across a less common boundary (e.g. Hangul Jamo)
            # or leading space introduced by a compatibility character.
            full = _fold(text)
            original = [0, len(text)]
            folded = [len(full.lstrip()) - len(full), self.size]
        self.original, self.folded = original, folded

    def normalized(self, position: int) -> int:
        if self.direct:
            return position
        block = bisect_right(self.original, position) - 1
        prefix = self.text[self.original[block]:position]
        return max(0, min(self.size, self.folded[block] + len(_fold(prefix))))

    def visible(self, position: int) -> int:
        if self.direct:
            return position
        if position >= self.size:
            return len(self.text)
        block = bisect_right(self.folded, position) - 1
        start = low = self.original[block]
        high = self.original[block+1]
        target = position - self.folded[block]
        while low < high:
            mid = (low + high + 1) // 2
            if len(_fold(self.text[start:mid])) > target:
                high = mid - 1
            else:
                low = mid
        return low
