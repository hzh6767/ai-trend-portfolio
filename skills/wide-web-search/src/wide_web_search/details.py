"""Trace specific details in retrieved text. A lexical occurrence is never verification."""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass

from .calendar_dates import Day, calendar_day, occurrences
from .model import Settings, clean, language, term_key, unique
from .quantities import BODY, SIGNED, UNITS, amount_pattern

# Explicit details always come first. Automatic discovery uses only the public topic.
MARKED = re.compile(
    r'"([^"]{1,120})"|“([^”]{1,120})”|「([^」]{1,120})」|《([^》]{1,120})》'
    r"|(?<![a-zA-Z0-9])([A-Za-z]{1,12}[-_][0-9]{1,12}[a-zA-Z]?"
    r"|[0-9]{4}[-/][0-9]{1,2}(?:[-/][0-9]{1,2})?"
    rf"|{SIGNED}{BODY}(?: ?(?i:{UNITS}))?)(?![a-zA-Z0-9])"
)
WESTERN = r"0-9a-z\u00c0-\u02af"


CODE_DASHES = "-‐‑‒–−"


def code_spelling(text: str) -> str:
    """Unify typographic hyphens strictly inside letter-number identifiers."""
    return re.sub(rf"(?<=[a-zA-Z])[{CODE_DASHES}](?=[0-9])", "-", text)


@dataclass(frozen=True)
class Target:
    text: str
    origin: str
    query: str
    lang: str


def phrase(value: str) -> re.Pattern | Day:
    """Match a phrase without accepting 'art' in 'article' or 2024 in 12024."""
    key = term_key(value)
    code = re.fullmatch(r"([a-z]{1,12})-([0-9]{1,12}[a-z]?)", code_spelling(key))
    if code:
        boundary = CODE_DASHES + WESTERN + "_"
        return re.compile(
            rf"(?<![{boundary}]){code[1]}[{CODE_DASHES}]{code[2]}(?![{boundary}]|[.,][0-9])"
        )
    day = calendar_day(key)
    if day:
        return day
    amount = amount_pattern(key)
    if amount:
        return amount
    before = rf"(?<![{WESTERN}])" if re.match(rf"[{WESTERN}]", key) else ""
    after = rf"(?![{WESTERN}])" if re.search(rf"[{WESTERN}]$", key) else ""
    if key and key[0].isdigit():
        before += r"(?<![0-9][.,])"
    if key and key[-1].isdigit():
        after += r"(?![.][0-9])"
    return re.compile(before + re.escape(key) + after)


def marked(topic: str):
    """Prefer a whole date or quoted phrase to any numbers inside it."""
    value = code_spelling(unicodedata.normalize("NFKC", topic))
    spans = [(m.start(), m.end(), m.group(), "date") for _, m in occurrences(value)]
    for match in MARKED.finditer(value):
        text = clean(next(part for part in match.groups() if part))
        if match[5]:
            if len(text) == 1 and text.isdigit():
                continue
            if any(match.start() < end and match.end() > start for start, end, _, _ in spans):
                continue
            origin = "identifier"
        else:
            spans = [s for s in spans if s[0] < match.start() or s[1] > match.end()]
            origin = "quoted"
        spans.append((match.start(), match.end(), text, origin))
    rest = value
    for start, end, _, _ in sorted(spans, reverse=True):
        rest = rest[:start] + " " + rest[end:]
    core = clean(rest).strip(" ，、：:;；,.-–/()（）")
    return core, [(text, origin) for _, _, text, origin in sorted(spans)]


def related_subject(cfg: Settings, detail: str):
    lang = cfg.languages[0]
    # Switch scripts only if the user supplied a corresponding alias.
    if re.search(r"[\u3040-\u30ff\u3400-\u9fff]", detail):
        goal = language(detail)
    elif lang in ("zh", "ja") and re.search("[a-zA-Z]", detail):
        goal = "en"
    else:
        goal = lang
    if goal in cfg.languages and goal != lang:
        for text in cfg.aliases:
            if language(text) == goal:
                return text, goal
    return cfg.topic, lang


def targets(cfg: Settings) -> tuple[list[Target], int]:
    """Make a small checklist. Keep the core subject in every follow-up query."""
    values = {}
    for detail in cfg.details:
        key = term_key(detail)
        subject, lang = related_subject(cfg, detail)
        text = subject if phrase(detail).search(term_key(subject)) else f"{subject} {detail}"
        values[key] = Target(detail, "user", text, lang)
    if not cfg.expand:
        return list(values.values()), 0
    core, inferred_values = marked(cfg.topic)
    skipped = 0
    inferred = 0
    for text, origin in inferred_values:
        key = term_key(text)
        if not key or key == term_key(cfg.topic) or key in values:
            continue
        if inferred >= 6:
            skipped += 1
            continue
        query = f"{core} {text}" if core and len(core) >= 2 else cfg.topic
        values[key] = Target(text, origin, query, cfg.languages[0])
        inferred += 1
    return list(values.values()), skipped


def content_fields(hit: dict, scope="all") -> dict[str, str]:
    """Normalized searchable text, excluding metadata and unopened directory links."""
    if hit.get("via"):
        return {}
    parts = {}
    for field in ("quote", "snippet", "title"):
        value = hit.get(field)
        if not value or scope not in ("all", field):
            continue
        if field == "title" and value.lower().startswith(("http://", "https://")):
            continue
        if scope == "all" and field == "snippet" and value == hit.get("quote"):
            continue
        parts[field] = term_key(value)
    return parts


def content(hit: dict) -> list[str]:
    return list(content_fields(hit).values())


def locate(pattern, parts: dict[str, str]) -> list[dict]:
    """Map a detail to the fields that contain it, retaining date ambiguities."""
    found = []
    for field, value in parts.items():
        if isinstance(pattern, Day):
            dates = {}
            for day, _ in occurrences(value):
                relation = pattern.relation(day)
                if relation:
                    dates[day.label] = relation
            if dates:
                status = "match" if "match" in dates.values() else "date_review"
                found.append({"field": field, "status": status, "dates": dates})
        elif pattern.search(value):
            found.append({"field": field, "status": "match"})
    return found


def missing_queries(cfg: Settings, rows: list[dict]) -> set[str]:
    """Prioritize details without a single text occurrence in the first pass."""
    checklist, _ = targets(cfg)
    if not checklist:
        return set()
    texts = [part for row in rows for hit in row.get("items", []) for part in content(hit)]
    return {item.query for item in checklist if not any(map(phrase(item.text).search, texts))}


def trace(
    cfg: Settings, terms: list[dict], rows: list[dict], hits: list[dict], results: list[dict],
    *, checklist=None, names=(),
):
    for hit in hits:
        hit.pop("detail_evidence", None)
    checklist, skipped = targets(cfg) if checklist is None else (checklist, 0)
    if not checklist:
        return [], skipped
    for result in results:
        result["detail_matches"] = []
    variants = defaultdict(set)
    chosen = {}
    for target in checklist:
        key = term_key(target.text)
        variants[key].add(target.query)
        chosen.setdefault(key, target)
    labels = [q["text"] for q in terms] + list(names)
    core = marked(cfg.topic)[0]
    if cfg.expand and len(core) >= 2:
        labels.append(core)
    subjects = [phrase(q) for q in unique(labels)]
    observations = []
    for h in hits:
        parts = content_fields(h)
        if not parts:
            continue
        has_subject = any(pattern.search(value) for pattern in subjects for value in parts.values())
        observations.append((h, parts, has_subject))
    details = []
    for target in chosen.values():
        pattern = phrase(target.text)
        dates = defaultdict(set)
        review = defaultdict(set)
        mentions = defaultdict(set)
        ids, quoted, context, sources = set(), set(), set(), set()
        from_ocr, outside_ocr = set(), set()
        for hit, parts, has_subject in observations:
            value = hit["result_id"]
            fields = locate(pattern, parts)
            if not fields:
                continue
            hit.setdefault("detail_evidence", {})[target.text] = fields
            for field in fields:
                for label, relation in field.get("dates", {}).items():
                    dates[label].add(value)
                    mentions[value].add(label)
                    if relation != "match":
                        review[value].add(label)
            if not any(item["status"] == "match" for item in fields):
                continue
            ids.add(value)
            (from_ocr if hit.get("pdf", {}).get("ocr") else outside_ocr).add(value)
            sources.add(hit["source"])
            if has_subject:
                context.add(value)
            if any(item["field"] == "quote" and item["status"] == "match" for item in fields):
                quoted.add(value)
        sample, hosts = [], set()
        for result in results:
            if result["id"] in mentions:
                result.setdefault("detail_dates", {})[target.text] = sorted(mentions[result["id"]])
            if result["id"] in review:
                result.setdefault("date_review", {})[target.text] = sorted(review[result["id"]])
            if result["id"] in ids:
                result["detail_matches"].append(target.text)
                hosts.add(result["host"])
                if len(sample) < 5:
                    sample.append(result["id"])
        queries = variants[term_key(target.text)]
        jobs = [j for j in rows if j.get("text") in queries and not j.get("entity")]
        details.append(
            {
                "text": target.text,
                "origin": target.origin,
                "query": target.query,
                **({"queries": sorted(queries)} if len(queries) > 1 else {}),
                "lang": target.lang,
                **(
                    {
                        "dates": dict(sorted((key, len(group)) for key, group in dates.items())),
                        "review_urls": len(review),
                        "additional_urls": len(set(review) - ids),
                        "year_unspecified": pattern.year is None,
                    }
                    if isinstance(pattern, Day)
                    else {}
                ),
                "urls": len(ids),
                "hosts": len(hosts),
                "with_topic": len(context),
                "quoted_urls": len(quoted),
                **({"ocr_urls": len(from_ocr), "ocr_only_urls": len(from_ocr - outside_ocr)} if from_ocr else {}),
                "sources": sorted(sources),
                "sample_ids": sample,
                "completed_tasks": sum(j["status"] in ("ok", "empty") for j in jobs),
                "planned_tasks": len(jobs),
            }
        )
    return details, skipped
