"""Match across page text, keep exact physical positions, and ration short excerpts."""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict

from .calendar_dates import Day, occurrences
from .details import phrase
from .model import clean, term_key
from .offsets import TextOffsets
from .pdf_occurrences import CONTEXT, MAX_EXCERPTS, merged_intervals
from .reader import excerpt
from .transport import FetchError

MAX_PAGE_CHARS = 200_000
# Avoid combining adjacent numeric columns into a thousands-grouped amount.
COLUMNS = re.compile(r"\t+| {3,}|(?<=\d) *\n *(?=\d)")


def page_text(value):
    """Normalize line wrapping and whitespace without crossing page boundaries."""
    parts = (clean(item, MAX_PAGE_CHARS) for item in COLUMNS.split(value))
    return "\t".join(part for part in parts if part)


def _spans(pattern, text):
    if isinstance(pattern, Day):
        for day, match in occurrences(text):
            if pattern.relation(day) == "match":
                yield match.span()
    else:
        for match in pattern.finditer(text):
            yield match.span()


def _ordinals(pattern, text, windows, quotes, term):
    """Map each excerpt to its exact inclusive run of full-page match numbers."""
    ordered = sorted(windows)
    first = 0
    saved, surrounded = {}, {}
    for index, (a, b) in enumerate(_spans(pattern, text), 1):
        while first < len(ordered) and ordered[first][1] < b:
            first += 1
        if first == len(ordered):
            break
        for pos in range(first, len(ordered)):
            lo, hi, hit, inner_start, inner_end = ordered[pos]
            if lo > a:
                break
            if b <= hi:
                saved.setdefault(hit, [index, index])[1] = index
                if inner_start <= a and b <= inner_end:
                    surrounded.setdefault(hit, [index, index])[1] = index
    for hit, interval in saved.items():
        quotes[hit]["ordinals"][term] = interval
    for hit, interval in surrounded.items():
        quotes[hit]["context_ordinals"][term] = interval
    return merged_intervals(saved.values()), merged_intervals(surrounded.values())


def _sample_spans(pattern, text, focus, *, excluded=(), limit=MAX_EXCERPTS):
    """Count all matches. Bound retained anchors even on pages of repeated text."""
    groups, first, last, count = {}, [], None, 0
    ranges = iter(sorted(excluded))
    skip = next(ranges, None)
    for count, (a, b) in enumerate(_spans(pattern, text), 1):
        while skip and skip[1] < count:
            skip = next(ranges, None)
        if skip and skip[0] <= count:
            continue
        if count == focus:
            groups[-1] = (a, b)
        if len(first) < limit and (not first or a - first[-1][0] > 200):
            first.append((a, b))
        # Keep candidates throughout the page and always include the final mention.
        groups.setdefault(a * 16 // len(text), (a, b))
        last = a, b
    if last:
        groups[16] = last
    if focus and -1 not in groups:
        raise ValueError(f"requested occurrence is absent, this page has {count} matches")
    if focus:
        return count, [groups[-1]]
    return count, list(dict.fromkeys([*first, *groups.values()]))


def inspect_pages(pages, terms, *, occurrence=None, recovery=None):
    """Record exact page and ordinal coverage even if the excerpt budget runs out."""
    if occurrence is not None and (
        type(occurrence) is not int or occurrence < 1 or len(terms) != 1 or len(pages.text) != 1
    ):
        raise ValueError("choose a single term, page and positive occurrence")
    limit = recovery.limit if recovery else MAX_EXCERPTS
    targets = dict(recovery.targets) if recovery else {}
    patterns = {term: phrase(term) for term in terms}
    matched, counts = defaultdict(list), defaultdict(list)
    blanks, shortened = [], []
    values, anchors = {}, {}
    for page, raw in enumerate(pages.text, pages.first):
        if len(raw) > MAX_PAGE_CHARS:
            shortened.append(page)
        text = page_text(raw[:MAX_PAGE_CHARS])
        if not text:
            blanks.append(page)
            if occurrence:
                raise ValueError("no extracted text on this page")
            continue
        folded = term_key(text)
        fingerprint = hashlib.sha256(text.encode("utf-8")).hexdigest()
        for term, pattern in patterns.items():
            previous = targets.pop((page, term_key(term)), None) if recovery else None
            if recovery and not previous:
                continue
            if previous and previous["text_sha256"] != fingerprint:
                raise FetchError("pdf_text_changed")
            total, spans = _sample_spans(
                pattern, folded, occurrence, limit=limit,
                excluded=previous["context_ranges"] if previous else (),
            )
            if previous and total != previous["total"]:
                raise FetchError("pdf_match_count_changed")
            if not total:
                continue
            matched[term].append(page)
            counts[term].append({"page": page, "total": total, "text_sha256": fingerprint})
            values[page] = text, folded
            for n, (lo, hi) in enumerate(spans):
                # Include a far-away final mention before near-duplicates in the middle.
                priority = 0 if n == 0 else 1 if n == len(spans)-1 else 2
                anchors[page, term, lo, hi] = priority

    if targets:
        raise FetchError("pdf_text_changed")
    # A header repeated on 40 pages must not consume all the slots before
    # we reach an identifier that occurs once in the final appendix.
    quotes, covered, quoted_pages = [], set(), set()
    windows, positions = defaultdict(list), {}
    while anchors and len(quotes) < limit:
        page, term, a, b = min(anchors, key=lambda pos: (
            pos[1] in covered, pos[0] in quoted_pages, len(matched[pos[1]]), anchors[pos], pos[0],
        ))
        del anchors[page, term, a, b]
        text, folded = values[page]
        if page not in positions:
            positions[page] = TextOffsets(text, folded)
        offsets = positions[page]
        at, end = offsets.visible(a), offsets.visible(b)
        start, passage = excerpt(text, at, end - at)
        normalized = term_key(passage)
        if not patterns[term].search(normalized):
            continue
        left, right = offsets.normalized(start), offsets.normalized(start + len(passage))
        if not left <= a < b <= right:
            continue
        # A match at the edge can lose a nearby figure or correction. Keep
        # tracking it until the excerpt also includes its local context.
        stop = start + len(passage)
        inner_start = offsets.normalized(start + CONTEXT) if start else 0
        inner_end = offsets.normalized(stop - CONTEXT) if stop < len(text) else len(folded)
        if recovery and not (inner_start <= a < b <= inner_end):
            continue
        actual = [name for name, pattern in patterns.items()
                  if page in matched.get(name, ()) and pattern.search(normalized)]
        for name in actual:
            windows[page, name].append((left, right, len(quotes), inner_start, inner_end))
        actual_set = set(actual)
        anchors = {
            pos: weight for pos, weight in anchors.items()
            if not (pos[0] == page and pos[1] in actual_set and inner_start <= pos[2] and pos[3] <= inner_end)
        }
        covered.update(actual)
        quoted_pages.add(page)
        quotes.append({"page": page, "offset": start, "text": passage, "terms": actual,
                       "ordinals": {}, "context_ordinals": {}})

    if recovery and not quotes:
        raise FetchError("pdf_no_new_excerpts")
    if occurrence and not quotes:
        raise ValueError("could not preserve that occurrence in a short contiguous quote")
    outside = {}
    for name, rows in counts.items():
        missing = 0
        for row in rows:
            page = row["page"]
            saved = windows[page, name]
            ranges, inner = _ordinals(patterns[name], values[page][1], saved, quotes, name) if saved else ([], [])
            row["quoted"], row["with_context"] = ranges, inner
            missing += row["total"] - sum(b-a+1 for a, b in ranges)
        if missing:
            outside[name] = missing
    # A clipped word can appear to match at an excerpt boundary. Retain
    # the term label only when the intact page also contained that match.
    covered.clear()
    for quote in quotes:
        quote["terms"] = [term for term in quote["terms"] if term in quote["ordinals"]]
        if not quote["terms"]:
            raise FetchError("pdf_excerpt_alignment")
        covered.update(quote["terms"])
    return {
        "pages": pages.total, "first_page": pages.first,
        "last_page": pages.first + len(pages.text) - 1,
        "blank_pages": blanks, "shortened_pages": shortened,
        "matches": dict(matched), "occurrences": dict(counts),
        "unquoted_occurrences": outside,
        "unquoted_terms": [t for t in terms if t in matched and t not in covered],
    }, sorted(quotes, key=lambda row: (row["page"], row["offset"]))
