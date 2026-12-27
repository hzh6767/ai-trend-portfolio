"""Inventory short factual leads and select bounded, topical follow-up searches.

Only structured tokens can become searches. Never follow a URL or copy a
sentence, web search operator or instruction from a result into a new request.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from itertools import zip_longest

from .calendar_dates import occurrences
from .details import content_fields, marked, phrase, related_subject, targets
from .model import Question, Settings, term_key, unique
from .quantities import BODY, LATIN, SIGNED, UNITS, body_variants
from .urls import canonical, hostname

KINDS = ("identifier", "quantity", "date")
STATES = ("new", "pending", "partial", "checked")
MAX_LEADS = 2000
MAX_PER_HIT = 64
CODE = re.compile(
    r"(?<![0-9a-zA-Z_/@#-])([A-Z]{2,8}[-_][0-9]{1,6}[A-Z]?)(?![0-9a-zA-Z_/@#-])"
)
AMOUNT = re.compile(
    rf"(?<![{LATIN}_/@#+−-])(?<![0-9][.,'’])({SIGNED})({BODY}) ?({UNITS})"
    rf"(?![{LATIN}_/@#])"
)
ADDRESS = re.compile(r"://|www\.|@|[a-z0-9]\.[a-z]{2,}/", re.IGNORECASE)


def prose(text: str):
    """Skip URL and email fragments even when they appear in the snippet."""
    value = unicodedata.normalize("NFKC", text)
    if not ADDRESS.search(value):
        return value
    return re.sub(r"\S+", lambda m: " " if ADDRESS.search(m[0]) else m[0], value)


def tokens(text: str):
    """Extract codes, dates with a year and measurements of up to eight digits."""
    value = prose(text)
    if not re.search("[0-9]", value):
        return
    for match in CODE.finditer(value):
        yield "identifier", match[1]
    folded = value.casefold()
    for day, _ in occurrences(folded):
        if day.year:
            yield "date", day.label
    for match in AMOUNT.finditer(folded):
        sign, body, unit = match.groups()
        if sum(c.isdigit() for c in body) > 8:
            continue
        variants = body_variants(body)
        compact = min(variants, key=lambda item: (len(item), "," in item, item))
        prefix = sign.strip().replace("−", "-")
        yield "quantity", prefix + compact + unit


@dataclass
class Lead:
    kind: str
    token: str
    order: int
    proof: dict
    preference: tuple
    hosts: set = field(default_factory=set)
    links: set = field(default_factory=set)
    sources: set = field(default_factory=set)
    responses: set = field(default_factory=set)
    count: int = 0

    def rank(self):
        return (
            -len(self.hosts), -len(self.sources), self.preference,
            -len(self.links), self.order, self.token,
        )


def collect(cfg: Settings, hits, *, annotate=False):
    """Round-robin by type so a long chronology cannot hide a single measurement."""
    names = [cfg.topic, *cfg.aliases]
    supplied = [*names, *(t.text for t in targets(cfg)[0])]
    skip = {term_key(token) for text in supplied for _, token in tokens(text)}
    skip.update(term_key(text) for text in supplied)
    core = marked(cfg.topic)[0]
    if len(core) >= 2:
        names.append(core)
    subjects = [phrase(n) for n in unique(names)]
    candidates = {}
    truncated = overflow = 0
    for number, hit in enumerate(hits, 1):
        if annotate:
            hit.pop("lead_evidence", None)
        parts = content_fields(hit)
        if not any(re.search("[0-9]", text) for text in parts.values()):
            continue
        topical = set()
        for key, value in parts.items():
            visible = prose(value)
            if any(pattern.search(visible) for pattern in subjects):
                topical.add(key)
        if not topical:
            continue
        link = canonical(hit["url"])
        if not link:
            continue
        host = hostname(link)
        seen = set()
        for key in ("quote", "title", "snippet"):
            if key not in parts:
                continue
            for kind, token in tokens(hit[key]):
                index = term_key(token)
                if index in skip or index in seen:
                    continue
                if len(seen) >= MAX_PER_HIT:
                    truncated += 1
                    break
                seen.add(index)
                if index not in candidates and len(candidates) >= MAX_LEADS:
                    overflow += 1
                    continue
                preference = (key not in topical, {"quote": 0, "title": 1, "snippet": 2}[key])
                proof = {"hit_id": hit.get("id", number), "field": key}
                if index not in candidates:
                    candidates[index] = Lead(kind, token, len(candidates), proof, preference)
                entry = candidates[index]
                if preference < entry.preference:
                    entry.preference, entry.proof = preference, proof
                if annotate:
                    hit.setdefault("lead_evidence", {})[entry.token] = key
                entry.links.add(link)
                entry.hosts.add(host)
                entry.sources.add(hit.get("source", ""))
                if hit.get("angle") == "lead":
                    entry.responses.add((hit["query"], hit["result_id"]))
                entry.count += 1
            else:
                continue
            break
    groups = [
        sorted((c for c in candidates.values() if c.kind == kind), key=Lead.rank)
        for kind in KINDS
    ]
    ranked = [lead for trio in zip_longest(*groups) for lead in trio if lead is not None]
    return ranked, {"truncated_observations": truncated, "omitted_occurrences": overflow}


def followup(cfg, kind, token):
    subject, lang = related_subject(cfg, token)
    return Question(f'{subject} "{token}"', lang, "lead", f"{kind}/{token}")


def automatic_limit(cfg):
    if not cfg.expand or cfg.mode == "quick":
        return 0
    if not set(cfg.sources) - {"wikidata", "wiki-links", "arxiv"}:
        return 0
    return 6 if cfg.mode == "exhaustive" else len(KINDS)


def discover(cfg, primary):
    """Only first-page user topics seed the network pass. Never recurse."""
    limit = automatic_limit(cfg)
    if not limit:
        return []
    hits = (
        {**item, "source": row["source"]}
        for row in primary
        if row["status"] == "ok" and row["angle"] in ("base", "alias") and row["page"] == 1
        for item in row.get("items", [])
    )
    leads, _ = collect(cfg, hits)
    return [followup(cfg, x.kind, x.token) for x in leads[:limit]]


def summarize(cfg, jobs, hits):
    """Also index later pages and local additions. No new requests here."""
    leads, limits = collect(cfg, hits, annotate=True)
    by_request = {}
    for job in jobs:
        if job.get("angle") == "lead":
            by_request.setdefault(job["text"], []).append(job)
    baseline = {h["result_id"] for h in hits if h.get("angle") != "lead"}
    responses = {}
    for hit in hits:
        if hit.get("angle") == "lead":
            responses.setdefault(hit["query"], set()).add(hit["result_id"])
    items = []
    for lead in leads:
        query = followup(cfg, lead.kind, lead.token)
        rows = by_request.get(query.text, [])
        done = sum(j["status"] in ("ok", "empty") for j in rows)
        if not rows:
            status = "new"
        elif not done:
            status = "pending"
        else:
            status = "checked" if done == len(rows) else "partial"
        matches = {uid for term, uid in lead.responses if term == query.text}
        items.append({
            "kind": lead.kind, "term": lead.token, "query": query.text, "lang": query.lang,
            "status": status, "urls": len(lead.links), "hosts": len(lead.hosts),
            "observations": lead.count, "example": lead.proof,
            "planned_tasks": len(rows), "completed_tasks": done,
            "returned_urls": len(responses.get(query.text, ())),
            "new_matching_urls": len(matches - baseline),
        })
    return {
        "total": len(items), "kinds": dict(Counter(x["kind"] for x in items)),
        "status": dict(Counter(x["status"] for x in items)),
        "automatic_limit": automatic_limit(cfg),
        "limits": limits, "items": items,
    }


def lead_page(doc, *, kind="all", status="all", limit=10, offset=0):
    if kind not in ("all", *KINDS) or status not in ("all", *STATES):
        raise ValueError("unknown lead type or follow-up status")
    if type(limit) is not int or not 1 <= limit <= 100 or type(offset) is not int or offset < 0:
        raise ValueError("use a nonnegative offset and a limit of 1–100")
    index = doc.audit["leads"]
    selected = [
        item for item in index["items"]
        if (kind == "all" or item["kind"] == kind)
        and (status == "all" or item["status"] == status)
    ]
    rows = []
    for item in selected[offset : offset + limit]:
        example = item["example"]
        hit = doc.hits[example["hit_id"] - 1]
        key = example["field"]
        rows.append({
            **item,
            "example": {
                **example, "text": hit[key], "source": hit["source"], "url": hit["url"],
                "result_id": hit["result_id"],
                **({"locator": hit.get("locator", "")} if key == "quote" else {}),
            },
        })
    return {
        "total": len(selected), "offset": offset,
        "next_offset": offset + limit if offset + limit < len(selected) else None,
        "limits": index["limits"], "leads": rows,
        "boundary": "Leads are observed text. A completed request can return unrelated results. Verify original passages.",
    }
