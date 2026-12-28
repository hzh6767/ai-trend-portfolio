"""Bounded publisher label previews and distinct-URL priority across link sources."""

from __future__ import annotations

import heapq
from collections import Counter
from itertools import combinations

from .model import clean, short_id, term_key
from .offsets import TextOffsets
from .reader import excerpt

MAX_LABEL_PREVIEWS = 4
# At most C(14,7) = 3432 combinations. Larger collections use a bounded reserve.
EXACT_CANDIDATES = 14


def match_labels(fields, patterns):
    """Keep one link position even when its labels match different terms."""
    matched, shown, previews = {}, set(), []
    for field, raw in fields:
        # Callers already bound the input bytes. A feed-sized cap here
        # would hide the tail of a longer label from a sitemap.
        label = clean(raw, len(raw))
        if not label:
            continue
        folded = term_key(label)
        matches = {t: m for t, p in patterns.items() if t not in shown and (m := p.search(folded))}
        matched.update(matches)
        offsets = None
        for term, match in sorted(matches.items(), key=lambda pair: pair[1].start()):
            if len(previews) >= MAX_LABEL_PREVIEWS:
                break
            if term in shown:
                continue
            position, text = 0, label
            if len(label) > 500:
                if offsets is None:
                    offsets = TextOffsets(label, folded)
                start = offsets.visible(match.start())
                length = offsets.visible(match.end()) - start
                position, text = excerpt(label, start, length)
            preview = term_key(text)
            terms = [t for t in matches if t not in shown and patterns[t].search(preview)]
            shown.update(terms)
            previews.append({
                "title": text, "field": field, "terms": terms,
                "start": position, "length": len(label),
            })
        if len(shown) == len(patterns):
            break
    if previews:
        primary = previews[0]
        return {
            **primary, "matched": list(matched),
            "not_shown": [term for term in matched if term not in shown],
            **({"other_labels": previews[1:]} if len(previews) > 1 else {}),
        }


class MatchBuffer:
    """Keep one position per distinct eligible URL ahead of repeats and marginal links."""

    def __init__(self, limit):
        self.limit = limit
        self.status_counts = Counter()
        self.candidates = set()
        self.rows = []
        self.matches = 0
        self.matched = Counter()
        self.eligible = Counter()
        self.first, self.richest = {}, {}
        self.small = []

    def add(self, row):
        status = row["status"]
        self.status_counts[status] += 1
        self.matches += 1
        self.matched.update(row["matched"])
        if status == "candidate":
            key = short_id(row["url"], 16)
            priority = 2 if key in self.candidates else 3
            self.candidates.add(key)
            self.eligible.update(row["matched"])
            if self.limit < EXACT_CANDIDATES:
                count = self.status_counts["candidate"]
                if count <= EXACT_CANDIDATES:
                    self.small.append(row)
                elif count == EXACT_CANDIDATES + 1:
                    self.small.clear()
            for term in row["matched"]:
                if priority == 3:
                    self.first.setdefault(term, row)
                former = self.richest.get(term)
                if former is None or len(row["matched"]) > len(former["matched"]):
                    self.richest[term] = row
        else:
            priority = 1 if status == "off_host" else 0
        entry = (priority, -row["rank"], row)
        if len(self.rows) < self.limit:
            heapq.heappush(self.rows, entry)
        elif entry > self.rows[0]:
            heapq.heapreplace(self.rows, entry)

    def _balanced(self):
        """Favor more matched terms at the same distinct-URL count under a tight cap."""
        rows = [entry[-1] for entry in self.rows]
        covered = {t for r in rows if r["status"] == "candidate" for t in r["matched"]}
        if len(covered) == len(self.eligible):
            return rows

        if self.small:
            # Coverage can be partial only when there are more candidates than slots.
            best = len(covered)
            distinct = min(len(self.candidates), self.limit)
            for group in combinations(self.small, self.limit):
                if len({r["url"] for r in group}) != distinct:
                    continue
                terms = {t for r in group for t in r["matched"]}
                if covered <= terms and len(terms) > best:
                    rows, best = list(group), len(terms)
                    if best == len(self.eligible):
                        break
            return rows

        # Keep the same URL budget. Each term contributes at most two fallback
        # positions, so this greedy pass is independent of the input length.
        pool = {r["rank"]: r for r in (*self.first.values(), *self.richest.values())}
        missing = set(self.eligible)
        distinct = min(len(self.candidates), self.limit)
        selected, urls = {}, set()
        while missing and len(selected) < self.limit:
            spare = self.limit - distinct > len(selected) - len(urls)
            choices = (
                (len(gain), len(covered.intersection(gain)), -rank, r)
                for rank, r in pool.items() if spare or r["url"] not in urls
                if (gain := missing.intersection(r["matched"]))
            )
            extra, _, _, row = max(choices, default=(0, 0, 0, None))
            if not extra:
                break
            selected[row["rank"]] = row
            urls.add(row["url"])
            missing.difference_update(row["matched"])
        # Fill remaining slots in the original precedence order, first
        # ensuring no distinct destination was displaced by a duplicate.
        ordered = sorted(self.rows, reverse=True)
        for _, _, row in ordered:
            if len(urls) >= distinct:
                break
            if row["status"] == "candidate" and row["url"] not in urls:
                selected[row["rank"]] = row
                urls.add(row["url"])
        for _, _, row in ordered:
            if len(selected) >= self.limit:
                break
            selected.setdefault(row["rank"], row)
        improved = {t for r in selected.values() if r["status"] == "candidate" for t in r["matched"]}
        # Avoid trading away any previously represented term for a different one.
        return list(selected.values()) if covered < improved else rows

    def result(self):
        items = sorted(self._balanced(), key=lambda row: row["rank"])
        omitted = self.status_counts - Counter(row["status"] for row in items)
        return {
            "max_matches": self.limit, "omitted_matches": dict(omitted),
            "candidate_urls": len(self.candidates),
            "matched_positions": dict(self.matched), "candidate_positions": dict(self.eligible),
            "matches": self.matches, "remaining": self.matches - len(items), "items": items,
        }
