"""Compare saved publisher links with the passages and terms actually checked."""

from __future__ import annotations

from collections import Counter, defaultdict
from urllib.parse import urlsplit

from .model import term_key
from .urls import allowed_path

READ_STATES = ("pending", "deferred", "read", "shared_page", "no_matching_text", "other_terms", "error")
TERM_CHECKS = ("quoted", "outside_quotes", "no_match", "unchecked")


def read_key(url):
    return allowed_path(url, {urlsplit(url).hostname})


def _checks(records):
    """Reconcile successful term checks across reads of the same request path."""
    searches = defaultdict(dict)
    for record in records:
        if record["status"] not in ("read", "no_matching_text"):
            continue
        outcomes = searches[read_key(record["url"])]
        found = {term_key(t) for t in record.get("matched_terms", [])}
        outside = {term_key(t) for t in record.get("unquoted_terms", [])}
        if record["status"] == "read" and "matched_terms" not in record:
            continue
        for term in record.get("terms", []):
            key = term_key(term)
            if key in found:
                if key not in outside:
                    outcomes[key] = "quoted"
                elif outcomes.get(key) != "quoted":
                    outcomes[key] = "outside_quotes"
            else:
                outcomes.setdefault(key, "no_match")
    return searches


def stopped_hosts(metadata):
    """Respect a publisher stop across supplements and continuations."""
    return {
        urlsplit(r["url"]).hostname
        for field in ("reads", "feeds", "publisher_checks", "headlines", "sitemaps", "sitemap_checks", "pdf_reads")
        for r in metadata.get(field, []) if r.get("host_stopped")
    }


class LinkReads:
    """Shared paths can have many fragments. Only the exact URL gets a direct excerpt."""

    def __init__(self, metadata, hits):
        self.excerpts = defaultdict(list)
        self.direct = defaultdict(list)
        for hit in hits:
            if hit["kind"] == "page_excerpt":
                self.excerpts[read_key(hit["url"])].append(hit)
                self.direct[hit["result_id"]].append(hit)
        self.blocked = stopped_hosts(metadata)
        self.reads = {read_key(r["url"]): r["status"] for r in metadata.get("reads", [])}
        self.searched = _checks(metadata.get("reads", []))
        self.reviewed, self.untested = set(), set()
        self.pending, self.deferred, self.shared = set(), set(), set()

    def annotate(self, row, rid, target):
        host = urlsplit(target).hostname
        if self.excerpts.get(target):
            if rid in self.direct:
                state, passages = "read", self.direct[rid]
                self.reviewed.add(rid)
            else:
                state = "shared_page"
                passages = self.direct[self.excerpts[target][0]["result_id"]]
                self.shared.add(rid)
            row.update(excerpt_count=len(passages), first_excerpt=passages[0]["id"])
            if state == "shared_page":
                row["excerpt_url"] = passages[0]["url"]
        else:
            state = self.reads.get(target, "deferred" if host in self.blocked else "pending")
            if state not in READ_STATES or state in ("read", "shared_page"):
                raise ValueError("inconsistent publisher reading status")
            if state == "pending":
                self.pending.add(target)
            elif state == "deferred":
                self.deferred.add(target)
        if target in self.searched:
            checks = {}
            for term in row["matched"]:
                outcome = self.searched[target].get(term_key(term), "unchecked")
                checks.setdefault(outcome, []).append(term)
            row["term_checks"] = checks
            if "unchecked" in checks:
                self.untested.add(target)
                if state == "no_matching_text" and len(checks) == 1:
                    state = "other_terms"
        return state

    def summary(self):
        return {
            "with_excerpts": len(self.reviewed), "with_shared_page": len(self.shared),
            "pages_with_unchecked_terms": len(self.untested),
            "pending_pages": len(self.pending), "deferred_pages": len(self.deferred),
        }

def match_term(logs, ref, value):
    """Resolve the spelling of a declared publisher term without substring matching."""
    if not value:
        return ""
    wanted = term_key(value)
    for log in logs:
        if not ref or ref == log["ref"]:
            for term in log["terms"]:
                if term_key(term) == wanted:
                    return term
    raise ValueError("unknown matched term. Choose an exact term used in these files")


def matches_term(row, term):
    return not term or any(term_key(t) == term_key(term) for t in row.get("matched", ()))


def position_counts(log):
    """Count occurrences before and after retention. Do not infer zeroes for capped legacy files."""
    if log["status"] == "error" or log.get("format") == "sitemapindex":
        return []
    terms = log["terms"]
    kept, indexed, accepted, quoted = (Counter() for _ in range(4))
    for row in log["items"]:
        words = row["matched"]
        if len(set(words)) != len(words):
            raise ValueError("duplicate term at a publisher position")
        kept.update(words)
        if row["status"] in ("candidate", "over_limit"):
            accepted.update(words)
        if row["status"] == "candidate":
            indexed.update(words)
            if row.get("read_status") == "read":
                quoted.update(row.get("term_checks", {}).get("quoted", []))
    total = log.get("matched_positions")
    eligible = log.get("candidate_positions")
    if total is None and eligible is None:
        if log.get("remaining"):
            return []
        total, eligible = kept, accepted
    if (
        not isinstance(total, dict) or not isinstance(eligible, dict)
        or (set(total) | set(eligible) | set(kept)) - set(terms)
    ):
        raise ValueError("inconsistent publisher terms")
    omitted = log.get("omitted_matches", {}).get("candidate", 0)
    rows = []
    for term in terms:
        count, candidates = total.get(term, 0), eligible.get(term, 0)
        if (
            type(count) is not int or type(candidates) is not int
            or not kept[term] <= count <= log["matches"]
            or not accepted[term] <= candidates <= count
            or not 0 <= candidates - accepted[term] <= omitted
            or not 0 <= count - candidates - kept[term] + accepted[term] <= log["remaining"] - omitted
        ):
            raise ValueError("inconsistent publisher position counts")
        rows.append({
            "term": term, "matches": count, "retained": kept[term],
            "eligible": candidates, "indexed": indexed[term],
            "unindexed": candidates - indexed[term], "quoted": quoted[term],
        })
    return rows
