"""Query planning: broad first pass, conservative entity expansion, then follow-up angles."""

from __future__ import annotations

from collections import Counter
from datetime import date, timedelta

from .catalog import SOURCES
from .model import Question, Settings, Task, language, term_key, unique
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


def angles(cfg: Settings, terms: list[Question], dominant="") -> list[Question]:
    questions = []

    def add(text, lang, angle):
        questions.append(Question(text, lang, angle, "planner"))

    primary = terms[0]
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


def tasks(cfg: Settings, terms: list[Question], extra: list[Question]) -> list[Task]:
    """Breadth before depth. Extra searches go to engines that support free text."""
    plan = {}

    def add(source, question, page=1):
        task = Task(source, question, page, cfg.page_size)
        plan.setdefault(task.key, task)

    for term in terms:
        for name in cfg.sources:
            add(name, term)
    for q in extra:
        for name in cfg.sources:
            category = SOURCES[name].category
            if (
                (
                    category == "web"
                    and (name != "wiby" or q.angle in ("exact", "primary", "counterpoint"))
                )
                or (category == "news" and q.angle in ("recent", "time", "corrections", "year"))
                or (
                    category == "papers"
                    and q.angle == "counterpoint"
                    and cfg.mode == "exhaustive"
                    and name != "arxiv"
                )
            ):
                add(name, q)
    for page in range(2, cfg.pages + 1):
        for term in terms:
            for name in cfg.sources:
                if SOURCES[name].pages:
                    add(name, term, page)
    return list(plan.values())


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
        "web_queries": unique(q.text for q in queries + followups),
        "tasks": [task.dump() for task in jobs],
    }
