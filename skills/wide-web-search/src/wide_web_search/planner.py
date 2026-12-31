"""Query planning: broad first pass, conservative entity expansion, then follow-up angles."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import replace
from datetime import date, timedelta

from . import adaptive, routing, windows
from .catalog import SOURCES
from .details import targets
from .endpoints import CONTEXT_INDEXES, title_label
from .leads import KINDS, LEAD_ANGLES, automatic_limit
from .model import Entity, Question, Settings, Task, language, term_key, unique
from .urls import hostname

# Search phrases, not machine translations of the input. A translated entity must
# come from an exact encyclopedia match or an explicit user alias.
ANGLES = {
    "en": (
        "official report",
        "latest news",
        "criticism limitations",
        "data evidence",
        "correction fact check",
        "history timeline",
    ),
    "zh": ("官方 公告", "最新 消息", "争议 局限", "数据 证据", "更正 辟谣", "历史 时间线"),
    "ja": ("公式 発表", "最新 ニュース", "批判 課題", "データ 証拠", "訂正 検証", "歴史 年表"),
    "fr": (
        "rapport officiel",
        "actualités",
        "critiques limites",
        "données preuves",
        "rectificatif vérification",
        "chronologie",
    ),
    "de": (
        "offizieller Bericht",
        "aktuelle Nachrichten",
        "Kritik Grenzen",
        "Daten Belege",
        "Korrektur Faktencheck",
        "Geschichte Chronologie",
    ),
    "es": (
        "informe oficial",
        "últimas noticias",
        "críticas limitaciones",
        "datos evidencia",
        "corrección verificación",
        "historia cronología",
    ),
}
LABELS = ("primary", "recent", "counterpoint", "data", "corrections", "history")


def seeds(cfg: Settings) -> list[Question]:
    terms = [Question(cfg.topic, cfg.languages[0], "base")]
    for term in cfg.aliases:
        guessed = language(term)
        lang = guessed if guessed in cfg.languages else cfg.languages[0]
        terms.append(Question(term, lang, "alias"))
    return terms


def expansion(cfg: Settings, initial: list[dict]) -> tuple[list[Question], str]:
    terms = seeds(cfg)
    if not cfg.expand or cfg.mode == "quick":
        return terms, ""
    seen = {term_key(q.text) for q in terms}
    for result in initial:
        for raw in result.get("suggestions", []):
            q = Question(**raw)
            if (
                q.lang in cfg.languages
                and term_key(q.text) not in seen
                and len(seen) < len(cfg.aliases) + 4
            ):
                seen.add(term_key(q.text))
                terms.append(q)
    hosts = Counter(
        hostname(row["url"])
        for result in initial
        if SOURCES[result["source"]].category == "web"
        for row in result.get("items", [])
    )
    top = hosts.most_common(1)
    dominant = top[0][0] if top and top[0][1] >= 3 else ""
    return terms, dominant


def translation_context(cfg: Settings, terms: list[Question], initial: list[dict]) -> list[Question]:
    """Qualify an ambiguous translation without treating the extra word as an alias."""
    if (
        not cfg.expand or cfg.mode == "quick" or cfg.aliases
        or cfg.languages[0] != "zh" or not title_label(cfg.topic)
        or not CONTEXT_INDEXES.intersection(cfg.sources)
    ):
        return []
    # Apply the allocator's ambiguity check before building the full plan.
    translations = [q for q in terms if q.angle == "translation" and q.lang == "en"]
    jobs = [Task("wikipedia", q, 1, cfg.page_size) for q in translations]
    uncertain = routing._uncertain_translations(cfg, initial, jobs)
    if not uncertain or {term_key(q.text) for q in translations} != uncertain:
        return []
    labels = {key.removeprefix("the ") for key in uncertain}
    if len(labels) != 1:
        return []  # Disagreement on the actual name is not just missing context.
    label = min(translations, key=lambda q: len(q.text)).text
    if not re.fullmatch(r"[A-Za-z]{2,20}(?: [A-Za-z]{2,20}){1,3}", label):
        return []
    primary = [r for r in initial if r.get("angle") == "base" and r["status"] == "ok"]
    catalog = next((r for r in primary if r["source"] == "wikidata"), None)
    if not catalog or routing.CONTROL.search(term_key(label)):
        return []
    # The original exact-match suggestion must identify this particular record.
    origins = {
        q["origin"] for q in catalog.get("suggestions", [])
        if q["angle"] == "translation" and q["lang"] == "en" and term_key(q["text"]) in uncertain
    }
    record = next((
        item for item in catalog["items"]
        if item["url"] in origins and term_key(item["title"]) in uncertain
    ), None)
    if not record or not re.fullmatch(
        r"https://www\.wikidata\.org/wiki/Q[1-9][0-9]{0,14}", record["url"]
    ):
        return []
    # Accept only a single word also seen in a bilingual heading or in an
    # independent exact-name entry containing the user's original script.
    words = re.compile(r"(?<![\w./@-])[A-Za-z]{5,20}(?![\w./@-])")
    spans = {cfg.topic[i:i + 3] for i in range(len(cfg.topic) - 2)}
    supported = set()
    for row in primary:
        if row["source"] not in ("crossref", "openlibrary", "mwmbl", "wiktionary", "wikipedia"):
            continue
        for item in row.get("items", []):
            host = hostname(item["url"])
            if host == "wikidata.org" or host.endswith(".wikidata.org"):
                continue
            title = item["title"]
            synopsis = item.get("snippet", "")
            if term_key(title).removeprefix("the ") in labels and cfg.topic in synopsis:
                supported.update(words.findall(synopsis.casefold()))
            elif len(title) <= 70 and any(span in title for span in spans):
                supported.update(words.findall(title.casefold()))
    supported.difference_update(term_key(label).split())
    supported -= {"article", "published", "which", "about", "other", "known", "first"}
    for word in words.findall(record.get("snippet", "")):
        key = word.lower()
        if key in supported and not routing.CONTROL.search(key):
            return [Question(f"{label} {word}", "en", "translation_context", record["url"])]
    return []


def websites(cfg: Settings, initial: list[dict], *, completed=None) -> list[Task]:
    """Look up a few candidate entities, including ambiguous names, within the same budget."""
    if not cfg.expand or "wikidata" not in cfg.sources:
        return []
    limit = {"quick": 2, "deep": 4, "exhaustive": 8}[cfg.mode]
    per_term = 3 if cfg.mode == "exhaustive" else 2
    jobs: dict[str, Task] = {}
    rows = [r for r in initial if r["source"] == "wikidata" and r.get("items")]
    # Round-robin across user terms. Never schedule a URL from a result as a request.
    for index in range(per_term):
        for row in rows:
            if index >= len(row["items"]):
                continue
            item = row["items"][index]
            match = re.fullmatch(
                r"https://www\.wikidata\.org/wiki/(Q[1-9][0-9]{0,14})", item["url"]
            )
            if not match:
                continue
            entity = Entity(match[1], item["title"], item.get("snippet", ""), index + 1)
            question = Question(row["text"], row["lang"], "website", entity.url)
            if entity.qid in jobs:
                continue
            job = Task("wikidata", question, 1, cfg.page_size, entity)
            # New names can move a previous hit below the live lookup cap on
            # resume. Keep its successful checkpoint without another request.
            if len(jobs) < limit or (completed and completed(job)):
                jobs[entity.qid] = job
    return list(jobs.values())


def angles(cfg: Settings, terms: list[Question], dominant="") -> list[Question]:
    questions = []

    def add(text, lang, angle):
        questions.append(Question(text, lang, angle, "planner"))

    primary = terms[0]
    for target in targets(cfg)[0]:
        if term_key(target.query) != term_key(cfg.topic):
            questions.append(Question(target.query, target.lang, "detail", target.origin))
    for site in cfg.sites:
        add(f"{cfg.topic} site:{site}", primary.lang, "site")
    if cfg.since or cfg.until:

        def adjust(day, delta):
            value = date.fromisoformat(day)
            try:
                return (value + timedelta(days=delta)).isoformat()
            except OverflowError:
                return day

        left = " after:" + adjust(cfg.since, -1) if cfg.since else ""
        right = " before:" + adjust(cfg.until, 1) if cfg.until else ""
        add(cfg.topic + left + right, primary.lang, "time")
    if not cfg.expand or cfg.mode == "quick":
        return questions
    for index, angle in enumerate(LABELS):
        if cfg.mode != "exhaustive" and index >= 3:
            break
        for lang in cfg.languages:
            term = next((q for q in terms if q.lang == lang), primary)
            add(term.text + " " + ANGLES[lang][index], lang, angle)
    if '"' not in cfg.topic:
        add('"' + cfg.topic + '"', primary.lang, "exact")
    add(cfg.topic + " filetype:pdf", primary.lang, "document")
    if dominant:
        add(f"{cfg.topic} -site:{dominant}", primary.lang, "diversify")
    if cfg.mode == "exhaustive":
        for q in terms[1:]:
            add(q.text + " filetype:pdf", q.lang, "document")
        if cfg.since and cfg.until:
            start, end = int(cfg.since[:4]), int(cfg.until[:4])
            for year in range(end, max(start - 1, end - 12), -1):
                add(f"{cfg.topic} {year}", primary.lang, "year")
    return unique(questions)


def detail_sources(cfg: Settings) -> list[str]:
    """Prefer a mix of text indexes for combined terms, always within the chosen sources."""
    order = ("web", "news", "reference", "papers", "community", "archives", "data", "books", "code")
    groups = {
        name: [
            key
            for key in cfg.sources
            if key not in ("wikidata", "wiki-links", "wiki-citations", "arxiv")
            and SOURCES[key].category == name
        ]
        for name in order
    }
    candidates = [names[0] for names in groups.values() if names]
    candidates += [source for names in groups.values() for source in names[1:]]
    limit = {"quick": 2, "deep": 4, "exhaustive": 8}[cfg.mode]
    return (candidates or list(cfg.sources))[:limit]


def tasks(cfg: Settings, terms: list[Question], extra: list[Question], priority=None) -> list[Task]:
    """Breadth before depth. Extra searches go to engines that support free text."""
    plan = {}

    def add(source, question, page=1):
        if source == "wiki-citations" and (
            question.angle not in ("base", "alias", "translation")
            or (question.angle == "translation" and not re.match(
                r"https://[a-z]+\.wikipedia\.org/wiki/", question.origin
            ))
            or not re.fullmatch(r"[\w][\w .’'()+-]*", question.text)
            or re.search(r"\b(?:AND|OR|NOT)\b|(?:^| )-", question.text)
        ):
            return
        task = Task(source, question, page, cfg.page_size)
        plan.setdefault(task.key, task)

    def base(questions):
        if not questions:
            return
        # Rotate both axes. The first requests cover distinct names and
        # providers wherever possible. Every pair still occurs exactly once.
        width, count = len(questions), len(cfg.sources)
        for start in range(min(width, count)):
            for shift in range(start, count, width):
                for index, term in enumerate(questions):
                    add(cfg.sources[(shift + index) % count], term)

    # Give uncovered details a chance before spending the remaining budget on
    # translated aliases. The user's base terms always remain first.
    focused = [q for q in extra if q.angle == "detail"]
    priority = priority if priority is not None else {q.text for q in focused}
    channels = detail_sources(cfg) if focused else []
    base([q for q in terms if q.angle in ("base", "alias")])
    for name in channels[:1]:
        for q in focused:
            if q.text in priority:
                add(name, q)
    dated = windows.jobs(cfg, terms) if any(q.angle == "time" for q in extra) else []
    if dated:
        # One pass over providers before repeated probes. Keep user-requested
        # sites visible even when the interval has dozens of calendar slices.
        for q in extra:
            if q.angle == "site":
                provider = next((s for s in cfg.sources
                                 if SOURCES[s].category == "web" and s not in ("wiby", "mwmbl")), None)
                if provider:
                    add(provider, q)
        first = set()
        for job in dated:
            if job.source not in first:
                plan.setdefault(job.key, job)
                first.add(job.source)
    for q in focused:
        if q.text in priority:
            for name in channels[1:]:
                add(name, q)
    # Only the bounded first pass can propose new leads. Keep the user's
    # requested sites and time window ahead of these automatic suggestions.
    leads = [q for q in extra if q.angle == "lead"]
    variants = {q.origin: q for q in extra if q.angle == "lead_variant"}
    lead_sources = detail_sources(cfg) if leads else []

    def channel(q, offset):
        # A late hit or a resumed run can change the priority order. Keep
        # both provider choices stable for every already-planned lead.
        kind = q.origin.partition("/")[0]
        index = KINDS.index(kind) if kind in KINDS else 0
        return lead_sources[(index + offset) % len(lead_sources)]

    probes = [q for q in extra if q.angle == "adaptive"]
    if leads or probes:
        for q in extra:
            if q.angle in ("site", "time"):
                eligible = [
                    s for s in cfg.sources
                    if (SOURCES[s].category == "web" and s not in ("wiby", "mwmbl"))
                    or (q.angle == "time" and SOURCES[s].category == "news" and s != "kocpc")
                ]
                if eligible:
                    add(eligible[0], q)
        for q in leads:
            add(channel(q, 0), q)

    # A title index in Taiwan can use an exact spelling variant much more
    # directly than a generic news suffix. This moves one existing lookup.
    if "kocpc" in cfg.sources:
        for q in terms:
            if q.angle == "script_variant" and q.lang == "zh":
                add("kocpc", q)
                break
    # These questions target one responsive index each. Leave explicit
    # details, site and date probes ahead of them and never fan them out.
    names = {(q.text, q.lang) for q in terms}
    for q in probes:
        if (q.text, q.lang) not in names:
            job = adaptive.task(cfg, q)
            plan.setdefault(job.key, job)
    for q in extra:
        if q.angle == "translation_context":
            for source in cfg.sources:
                if source in CONTEXT_INDEXES:
                    add(source, q)
    base([q for q in terms if q.angle not in ("base", "alias")])
    for job in dated:
        plan.setdefault(job.key, job)
    for q in extra:
        if q.angle in LEAD_ANGLES or q.angle in ("adaptive", "translation_context", *routing.KINDS):
            continue
        if q.angle == "detail":
            for name in channels:
                add(name, q)
            continue
        for name in cfg.sources:
            category = SOURCES[name].category
            if (
                (
                    category == "web" and name != "mwmbl"
                    and (name != "wiby" or q.angle in ("exact", "primary", "counterpoint"))
                )
                or (category == "news" and name != "kocpc"
                    and q.angle in ("recent", "time", "corrections", "year"))
                or (
                    category == "papers"
                    and q.angle == "counterpoint"
                    and cfg.mode == "exhaustive"
                    and name not in ("arxiv", "europepmc")
                )
            ):
                add(name, q)
    for q in leads:
        if q.origin in variants or len(lead_sources) > 1:
            add(channel(q, 1), variants.get(q.origin, q))
    for page in range(2, cfg.pages + 1):
        for job in dated:
            later = replace(job, page=page)
            plan.setdefault(later.key, later)
        for term in terms:
            for name in cfg.sources:
                if SOURCES[name].pages:
                    add(name, term, page)
    return list(plan.values())


def opening_size(cfg: Settings) -> int:
    """Leave room for distinct user priorities when aliases fill the budget."""
    count = len(targets(cfg)[0]) + len(cfg.sites) + int(bool(cfg.since or cfg.until))
    names, providers = len(seeds(cfg)), len(cfg.sources)
    keep = max(names, providers)
    total = names * providers
    reserve = min(count + automatic_limit(cfg), cfg.budget // 3, max(0, cfg.budget - keep))
    if not reserve:
        return total
    return min(total, cfg.budget - reserve)


def preview(cfg: Settings) -> dict:
    queries = seeds(cfg)
    followups = angles(cfg, queries)
    jobs = tasks(cfg, queries, followups)
    return {
        "topic": cfg.topic,
        "mode": cfg.mode,
        "sources": cfg.sources,
        "budget": cfg.budget,
        "languages": cfg.languages,
        "jobs_before_live_expansion": len(jobs),
        "opening_tasks": opening_size(cfg),
        "automatic_lead_limit": automatic_limit(cfg),
        "adaptive_task_limit": adaptive.limit(cfg),
        "routing_limits": routing.limits(cfg),
        "details": [
            dict(text=t.text, origin=t.origin, query=t.query, lang=t.lang) for t in targets(cfg)[0]
        ],
        "web_queries": unique(q.text for q in queries + followups),
        **windows.preview(cfg),
        "tasks": [task.dump() for task in jobs],
    }
