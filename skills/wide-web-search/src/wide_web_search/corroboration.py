"""Offline copy detection and bounded comparisons of comparable text, never a truth score."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import date
from heapq import nsmallest
from zlib import crc32

from .calendar_dates import occurrences
from .leads import AMOUNT, prose
from .model import term_key
from .quantities import body_variants

MAX_CHECKS = 40
MAX_ANCHORS = 30_000
MAX_FACTS = 12
_LINKS = ("outbound_link", "website_candidate")
_DIGITS = re.compile(r"[+−-]?\d+(?:[.,]\d+)*[%‰]?")
_NEGATIVE = re.compile(
    r"\b(?:not|no|never|false|denied|rejected|cancelled|canceled|without)\b|n['’]t\b"
    r"|否认|否認|取消|辟谣|闢謠|拒绝|拒絕|未|不|没有|沒有"
)
_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff]")
_SEPARATOR = re.compile(r"[\W_]+")
# Only explicit opposites in otherwise matching statements are compared.
_STANCE = re.compile(
    r"\b(?:not approved|approved|rejected|not confirmed|confirmed|denied)\b"
    r"|未批准|已批准|未确认|已确认|未確認|已確認|未通过|已通过|未通過|已通過"
)
_OPPOSITES = {
    "approved": ("approval", "positive"),
    "not approved": ("approval", "negative"),
    "rejected": ("approval", "negative"),
    "confirmed": ("confirmation", "positive"),
    "not confirmed": ("confirmation", "negative"),
    "denied": ("confirmation", "negative"),
}


def _compact(value):
    return _SEPARATOR.sub("", value)


def _long(text, minimum):
    return len(text) >= minimum or (len(text) * 2 >= minimum and _CJK.search(text) is not None)


def _direct(row):
    return not row.get("via") and row.get("kind") not in _LINKS


def _heading(row):
    title = row.get("title", "")
    if title.lower().startswith(("http://", "https://")):
        return ""
    return term_key(title)


def _grams(text, width):
    return {text[i : i + width] for i in range(len(text) - width + 1)}


def _keys(title, snippet):
    # Candidate keys only. Always compare the actual text, even after a hash collision.
    if _long(title, 16):
        yield ("title", title)
    if _long(snippet, 32):
        yield ("snippet", snippet)
        fingerprints = {crc32(s.encode()) for s in _grams(snippet[:512], 5)}
        for code in nsmallest(6, fingerprints):
            yield ("part", code)


def _dice(a, b):
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    left, right = _grams(a, 3), _grams(b, 3)
    return 2 * len(left & right) / max(1, len(left) + len(right))


def _signature(row):
    title, snippet = _heading(row), term_key(row.get("snippet", ""))
    text = title + " " + snippet
    return (
        _compact(title),
        _compact(snippet),
        (tuple(_DIGITS.findall(text)), tuple(m[3] for m in AMOUNT.finditer(text))),
        (tuple(_NEGATIVE.findall(text)), tuple(_STANCE.findall(text))),
    )


def _similarity(left, right):
    a, s, digits, negative = left
    b, t, other_digits, other_negative = right
    # Keep corrections and changed quantities visible, even with the same headline.
    if negative != other_negative or digits != other_digits:
        return None
    if not s and not t and a == b and _long(a, 36):
        return "headline", 1.0
    if not _long(s, 32) or not _long(t, 32):
        return None
    body = _dice(s, t)
    if body >= 0.94 and _long(s, 68) and _long(t, 68):
        return "snippet", body
    if body >= 0.78 and _long(a, 12) and _long(b, 12):
        headline = _dice(a, b)
        if headline >= 0.60:
            return "title_and_snippet", (headline + body) / 2
    return None


def clusters(results):
    """Annotate likely copies relative to the strongest direct match. Never drop a URL.

    A copy is never a bridge to another copy. Candidate buckets contain only the
    first two representatives, bounding work even for thousands of boilerplate pages.
    """
    index = defaultdict(list)
    leaders = {}
    groups = defaultdict(list)
    for row in results:
        prior = row.pop("content_group", None)
        row.pop("same_content_as", None)
        if prior:
            row["display_score"] = prior["prior_score"]
    for row in sorted(results, key=lambda x: (-x["display_score"], x["id"])):
        if not _direct(row):
            continue
        signature = _signature(row)
        keys = list(_keys(*signature[:2]))
        if not keys:
            continue
        candidates = dict.fromkeys(key for token in keys for key in index.get(token, ()))
        best = None
        for key in candidates:
            match = _similarity(signature, leaders[key][1])
            if match and (not best or match[1] > best[1]):
                best = (*match, key)
        if best:
            method, score, key = best
            groups[key].append((row, method, score))
        else:
            leaders[row["id"]] = (row, signature)
            for token in keys:
                if len(index[token]) < 2:
                    index[token].append(row["id"])
    for key, members in groups.items():
        for row, method, score in [(leaders[key][0], "representative", 1.0), *members]:
            row["content_group"] = {
                "representative": key,
                "size": len(members) + 1,
                "method": method,
                "similarity": round(score, 4),
                "prior_score": row["display_score"],
            }
            if row["id"] != key:
                row["same_content_as"] = key
                row["display_score"] *= 0.8


def _tokens(text):
    if re.search("[0-9]", text):
        for day, match in occurrences(text):
            if day.year:
                yield "event_date", "", day.label, match
        for match in AMOUNT.finditer(text):
            sign, number, unit = match.groups()
            if sum(c.isdigit() for c in number) <= 8:
                value = min(body_variants(number), key=lambda x: (len(x), "," in x, x))
                yield "quantity", unit, sign.strip().replace("−", "-") + value + unit, match
    for match in _STANCE.finditer(text):
        token = match[0]
        if token in _OPPOSITES:
            key, value = _OPPOSITES[token]
        else:
            key, value = token[1:], "negative" if token.startswith("未") else "positive"
        yield "wording", key, value, match


def _facts(hit):
    """Mask one value, keeping the nearby wording, units and remaining context."""
    heading = _heading(hit)
    published = hit.get("published")
    kind = hit.get("date_kind", "published")
    if (
        kind in ("published", "first_published")
        and published
        and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", published)
    ):
        try:
            value = date.fromisoformat(published).isoformat()
        except ValueError:
            pass
        else:
            # Different sites often post the same story on different days.
            yield ("publication_date", hit["result_id"], kind), "published", value
    if _long(_compact(heading), 24):
        yield ("headline", _compact(heading)), "title", ""
    for field in ("quote", "snippet", "title"):
        raw = heading if field == "title" else hit.get(field, "")
        if not raw or (field == "snippet" and hit.get("quote") == raw):
            continue
        for sentence in re.split(
            r"[。!?！？;；\n]+|(?<!\d)\.\s+|\.\s+(?!\d)", prose(raw).casefold()
        ):
            for label, unit, value, match in _tokens(sentence):
                left = _compact(sentence[max(0, match.start() - 70) : match.start()])
                right = _compact(sentence[match.end() : match.end() + 50])
                if not _long(left + right, 16):
                    if not (left or right) or not _long(_compact(heading), 16) or field == "title":
                        continue
                    left = _compact(heading) + ":" + left
                yield (label, unit, left, right), field, value


def _ref(hit, field, value):
    ref = {"result_id": hit["result_id"], "hit_id": hit["id"], "field": field}
    if value:
        ref["value"] = value
    if hit.get("pdf", {}).get("ocr"):
        ref["ocr"] = True
    return ref


def _compare(first, next_item, rows, label):
    a, field, value = first
    b, other_field, other_value = next_item
    left, right = rows[a["result_id"]], rows[b["result_id"]]
    if a["id"] == b["id"]:
        return None
    same_url = left["id"] == right["id"]
    same_group = left.get("same_content_as", left["id"]) == right.get(
        "same_content_as", right["id"]
    )
    same_publisher = a.get("publisher") and term_key(a["publisher"]) == term_key(
        b.get("publisher", "")
    )
    different = value != other_value
    if not different and (same_group or left["host"] == right["host"] or same_publisher):
        return None
    if not different and label != "headline" and term_key(a[field]) == term_key(b[other_field]):
        return None
    scope = (
        "same_url"
        if same_url
        else (
            "same_origin"
            if same_group or same_publisher or left["host"] == right["host"]
            else "cross_host"
        )
    )
    return {
        "kind": label,
        "scope": scope,
        "status": "different" if different else "compare" if label == "headline" else "same",
        "left": _ref(*first),
        "right": _ref(*next_item),
    }


def summarize(results, hits):
    """One example per comparable context. Differences have priority over matching values."""
    rows = {r["id"]: r for r in results}
    groups = defaultdict(set)
    copies = 0
    for row in results:
        if group := row.get("content_group"):
            groups[group["representative"]].add(row["host"])
            copies += int(bool(row.get("same_content_as")))
    anchors = {}
    checks = {}
    limited = 0
    for hit in hits:
        if not _direct(hit) or hit["result_id"] not in rows:
            continue
        for n, (key, field, value) in enumerate(_facts(hit)):
            if n == MAX_FACTS:
                limited += 1
                break
            if key not in anchors and len(anchors) >= MAX_ANCHORS:
                limited += 1
                break
            current = (hit, field, value)
            first = anchors.setdefault(key, current)
            if first is current:
                continue
            prior = checks.get(key)
            if prior and (prior["status"] == "different" or first[2] == value):
                continue
            check = _compare(first, current, rows, key[0])
            if check:
                checks[key] = check
    statuses = Counter(c["status"] for c in checks.values())
    priority = {"different": 0, "same": 1, "compare": 2}
    ordered = sorted(checks.values(), key=lambda c: priority[c["status"]])
    return {
        "groups": len(groups),
        "copies": copies,
        "distinct": len(results) - copies,
        "cross_host_groups": sum(len(hosts) > 1 for hosts in groups.values()),
        "cross_checks": sum(c["scope"] == "cross_host" for c in ordered),
        "conflicts": statuses["different"],
        "matching_values": statuses["same"],
        "comparisons": len(ordered),
        "checks": ordered[:MAX_CHECKS],
        "omitted": max(0, len(ordered) - MAX_CHECKS),
        "limited_hits": limited,
        "boundary": "Similar text can reflect republication. Different hosts are not necessarily independent. Compare original sources and scope; matches and differences do not decide truth.",
    }
