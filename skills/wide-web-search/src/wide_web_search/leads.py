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

from .batches import provenance
from .calendar_dates import calendar_day, occurrences
from .details import code_spelling, content_fields, marked, phrase, related_subject, targets
from .model import Question, Settings, language, term_key, unique
from .quantities import BODY, LATIN, NUMBER, SIGNED, UNITS, body_variants
from .urls import canonical, hostname

KINDS = ("identifier", "quantity", "date")
STATES = ("new", "pending", "partial", "checked")
LEAD_ANGLES = ("lead", "lead_variant")
EXCLUDED = {"wikidata", "wiki-links", "arxiv"}
MONTH_NAMES = {
    "en": ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"],
    "fr": ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"],
    "de": ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember"],
    "es": ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"],
}
MAX_LEADS = 2000
MAX_PER_HIT = 64
CODE = re.compile(
    r"(?<![0-9a-zA-Z_/@#-])([A-Z]{2,8}[-_][0-9]{1,6}[A-Z]?)(?![0-9a-zA-Z_/@#-]|[.,][0-9])"
)
AMOUNT = re.compile(
    rf"(?<![{LATIN}_/@#+−-])(?<![0-9][.,'’])({SIGNED})({BODY}) ?({UNITS})"
    rf"(?![{LATIN}_/@#])"
)
ADDRESS = re.compile(r"://|www\.|@|[a-z0-9]\.[a-z]{2,}/", re.IGNORECASE)


# In Chinese and Japanese a URL often touches both surrounding sentences.
# Split before NFKC turns ， or （ into ASCII punctuation allowed in a URL.
PROSE_BOUNDARIES = re.compile(r"([，。！？；、【】「」『』《》（）〈〉])")


def prose(text: str):
    """Keep surrounding prose while excluding compact URL and email fragments."""
    value = unicodedata.normalize("NFKC", text)
    if not ADDRESS.search(value):
        return value

    def remove(match):
        fragment = match[0]
        return " " if ADDRESS.search(fragment) else fragment

    return "".join(
        re.sub(r"\S+", remove, unicodedata.normalize("NFKC", part))
        for part in PROSE_BOUNDARIES.split(text)
    )


def tokens(text: str):
    """Extract codes, dates with a year and measurements of up to eight digits."""
    value = prose(text)
    if not re.search("[0-9]", value):
        return
    for match in CODE.finditer(code_spelling(value)):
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
    ocr_observations: int = 0

    def rank(self):
        return (
            -len(self.hosts), -len(self.sources), self.preference,
            -len(self.links), self.order, self.token,
        )


def collect(cfg: Settings, hits, *, annotate=False, names=(), checklist=None, keep=()):
    """Round-robin by type so a long chronology cannot hide a single measurement."""
    names = [cfg.topic, *cfg.aliases, *names]
    values = targets(cfg)[0] if checklist is None else checklist
    supplied = [*names, *(t.text for t in values)]
    skip = {term_key(token) for text in supplied for _, token in tokens(text)}
    skip.update(code_spelling(term_key(text)) for text in supplied)
    # A term from one study can be on another study's explicit checklist.
    # Retain its earlier follow-up record when rebuilding a combined report.
    skip.difference_update(term_key(text) for text in keep)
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
        for key in parts:
            visible = term_key(prose(hit[key]))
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
                image = bool(hit.get("pdf", {}).get("ocr"))
                preference = (image, key not in topical, {"quote": 0, "title": 1, "snippet": 2}[key])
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
                if hit.get("angle") in LEAD_ANGLES:
                    entry.responses.add((hit["task"], hit["result_id"]))
                entry.count += 1
                entry.ocr_observations += image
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


def regional_token(kind, token, lang):
    """Use established calendar words and preserve every recorded decimal digit."""
    if kind == "identifier":
        return token
    if kind == "date":
        day = calendar_day(token)
        if not day or not day.year:
            return token
        y, m, d = day.year, day.month, day.day
        if lang in ("zh", "ja"):
            return f"{y:04d}年{m}月{d}日"
        name = MONTH_NAMES[lang][m - 1]
        if lang == "en":
            return f"{name} {d}, {y:04d}"
        if lang == "es":
            return f"{d} de {name} de {y:04d}"
        suffix = "." if lang == "de" else ""
        return f"{d}{suffix} {name} {y:04d}"

    match = NUMBER.fullmatch(token)
    if not match:
        return token
    sign, raw, unit = match.groups()
    if not unit:
        return token
    variants = body_variants(raw)
    chosen = raw.replace(".", ",") if lang in ("fr", "de", "es") else raw.replace(",", ".")
    # A single separator followed by three digits could indicate thousands.
    amount = chosen if chosen in variants else raw
    label = f"{sign}{amount} {unit}"
    return f'"{label}"' if sign else label


def alternatives(cfg, primary):
    """One second wording per lead. Keep the existing per-lead source budget."""
    channels = set(cfg.sources) - EXCLUDED
    if cfg.mode != "exhaustive" and len(channels) < 2:
        return list(primary)
    extra = []
    for question in primary:
        kind, token = question.origin.split("/", 1)
        subject, lang = cfg.topic, cfg.languages[0]
        if question.lang == lang:
            for alias in cfg.aliases:
                guessed = language(alias)
                if guessed != lang and guessed in cfg.languages:
                    subject, lang = alias, guessed
                    break
        text = subject + " " + regional_token(kind, token, lang)
        if text != question.text or lang != question.lang:
            extra.append(Question(text, lang, "lead_variant", question.origin))
    return [*primary, *extra]


def primary_form(cfg, question):
    if question.angle == "lead":
        return question
    return followup(cfg, *question.origin.split("/", 1))


def automatic_limit(cfg):
    if not cfg.expand or cfg.mode == "quick":
        return 0
    if not set(cfg.sources) - EXCLUDED:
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


def summarize(cfg, jobs, hits, *, names=(), checklist=None, batches=()):
    """Also index later pages and local additions. No new requests here."""
    keep = {term for b in batches for term in b.get("indexed_leads", [])}
    leads, limits = collect(
        cfg, hits, annotate=True, names=names, checklist=checklist, keep=keep,
    )
    by_request = {}
    for job in jobs:
        if job.get("angle") in LEAD_ANGLES:
            by_request.setdefault(job["origin"], []).append(job)
    baseline = {h["result_id"] for h in hits if h.get("angle") not in LEAD_ANGLES}
    responses = {}
    for hit in hits:
        if hit.get("angle") in LEAD_ANGLES:
            responses.setdefault(hit["task"], set()).add(hit["result_id"])
    items = []
    for lead in leads:
        query = followup(cfg, lead.kind, lead.token)
        rows = by_request.get(query.origin, [])
        spellings = unique(r["text"] for r in rows) or [query.text]
        task_ids = {r["key"] for r in rows}
        done = sum(j["status"] in ("ok", "empty") for j in rows)
        if not rows:
            status = "new"
        elif not done:
            status = "pending"
        else:
            status = "checked" if done == len(rows) else "partial"
        matches = {uid for task, uid in lead.responses if task in task_ids}
        returned = {uid for key in task_ids for uid in responses.get(key, ())}
        items.append({
            "kind": lead.kind, "term": lead.token, "query": spellings[0],
            "lang": rows[0]["lang"] if rows else query.lang,
            "origin": query.origin, "queries": spellings,
            "status": status, "urls": len(lead.links), "hosts": len(lead.hosts),
            "observations": lead.count, "example": lead.proof,
            **({"ocr_observations": lead.ocr_observations, "ocr_only": lead.count == lead.ocr_observations}
               if lead.ocr_observations else {}),
            "planned_tasks": len(rows), "completed_tasks": done,
            "returned_urls": len(returned),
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
                **example, **provenance(hit), "text": hit[key], "source": hit["source"], "url": hit["url"],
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
