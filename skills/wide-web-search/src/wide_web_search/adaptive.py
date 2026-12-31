"""Route a few first-pass gaps to responsive, uncredentialed search indexes."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from urllib.parse import urlsplit

from .catalog import SOURCES
from .details import content, phrase
from .endpoints import title_label
from .model import Question, Task, unique

# All added words are fixed locally. Result text can reveal a gap, but it
# cannot supply an operator, address, provider name or new search subject.
WORDING = {
    "en": ("overview", "official website", "announcement", "independent review"),
    "zh": ("简介", "官方网站", "发布", "独立评测"),
    "ja": ("概要", "公式サイト", "発表", "評価"),
    "fr": ("présentation", "site officiel", "annonce", "analyse indépendante"),
    "de": ("Überblick", "offizielle Website", "Mitteilung", "unabhängige Bewertung"),
    "es": ("resumen", "sitio oficial", "anuncio", "evaluación independiente"),
}
WEB = ("duckduckgo", "wiby")
NEWS = ("google-news", "bing-news", "wikinews", "gdelt")
WIKI = ("wikipedia", "wikinews", "wiktionary", "wikibooks", "wikisource", "wikiquote")
TEXT = (*WEB, *NEWS, *WIKI, "archive", "hn", "crossref", "openalex", "datacite", "openlibrary")
OFFICIAL = re.compile(
    r"官网|官網|官方(?:网站|網站)|公式サイト|\bofficial\b|\bofficiel\b|\boffizielle\b|\boficial\b"
)


def limit(cfg):
    """Number of distinct follow-up tasks, inside the normal request budget."""
    return {"quick": 0, "deep": 2, "exhaustive": 4}[cfg.mode] if cfg.expand else 0


def _matches(parts, patterns, lang):
    # Check the visible text, not a provider's requested market. A script and
    # a topic match are only lexical signals, not a language classification.
    script = {"zh": r"[\u3400-\u9fff]", "ja": r"[\u3040-\u30ff\u3400-\u9fff]"}.get(
        lang, r"[a-z\u00c0-\u02af]"
    )
    return any(re.search(script, part) for part in parts) and any(
        pattern.search(part) for pattern in patterns for part in parts
    )


def propose(cfg, initial, unavailable):
    """Only first-page user searches may influence the second pass."""
    if not limit(cfg):
        return []
    answered = {r["source"] for r in initial if r["status"] in ("ok", "empty")}
    errors = {r["source"] for r in initial if r["status"] == "error"}
    ready = {
        s for s in cfg.sources if s in answered and s in TEXT
        and s not in errors and s not in unavailable and not SOURCES[s].setting
    }
    if not ready:
        return []

    lang = cfg.languages[0]
    overview, official, announcement, review = WORDING[lang]
    names = unique(row["text"] for row in initial if row["lang"] == lang)
    patterns = [phrase(name) for name in names]
    matched, hosts = set(), set()
    website = False
    for row in initial:
        for item in row.get("items", []):
            hosts.add(urlsplit(item["url"]).hostname or "")
            parts = content(item)
            if _matches(parts, patterns, lang):
                matched.add(row["source"])
                website |= any(OFFICIAL.search(part) for part in parts)

    chosen = []
    uses = Counter()
    existing = {(r["source"], r["text"]) for r in initial}

    def add(trigger, sources, wording):
        if len(chosen) >= limit(cfg):
            return
        options = [s for s in sources if s in ready and (s, wording(s)) not in existing]
        if not options:
            return
        source = min(options, key=lambda s: (s not in matched, uses[s]))
        text = wording(source)
        chosen.append(Question(text, lang, "adaptive", f"{trigger}/{source}"))
        uses[source] += 1
        existing.add((source, text))

    def missing(category):
        providers = {s for s in cfg.sources if SOURCES[s].category == category}
        return providers and not providers.intersection(matched)

    for site in cfg.sites:
        if not any(h == site or h.endswith("." + site) for h in hosts):
            # Normal site: requests already go to general web engines. Ask
            # another index for the site, or for citations of its domain.
            add("site_gap", ("google-news", "bing-news", "wikipedia", "wikinews"),
                lambda s, site=site: cfg.topic + (
                    f' insource:"{site}"' if s in WIKI else f" site:{site}"
                ))
            break
    # Recover a zero-result title query using the literal phrase in the
    # wider index. Never re-issue the same title request, retry an error
    # or interpolate untrusted snippets into a new operator.
    title_gap = lang == "zh" and "google-news" in ready and title_label(cfg.topic) and any(
        row["source"] == "google-news" and row.get("angle") == "base"
        and row["status"] == "empty" and row["text"] == cfg.topic
        for row in initial
    )
    if title_gap:
        add("title_gap", ("google-news",), lambda _: f'"{cfg.topic}"')
        return chosen
    if not matched:
        add("primary_language" if hosts else "empty_results", TEXT,
            lambda s: f'intitle:"{cfg.topic}"' if s in WIKI and '"' not in cfg.topic
            else f"{cfg.topic} {overview}")
    # Once several independent categories cover the subject, a generic
    # "independent review" rarely recovers the intent of a failed request.
    # Keep site and news gaps explicit and let routing handle actual failures.
    broad = len({SOURCES[s].category for s in matched}) >= 3
    if not website and ("wikidata" in cfg.sources or any(
        SOURCES[s].category == "web" for s in cfg.sources
    )):
        # A feed of wrapped headlines cannot provide a direct official URL.
        # A general encyclopedia or archive search for "official website"
        # usually duplicates its base page. Prefer direct publisher URLs
        # when the survey already covered multiple categories.
        candidates = (*WEB, "hn") if broad else (*WEB, *NEWS, "wikipedia", "hn", "archive")
        add("official_gap", [s for s in candidates if not broad or s in matched],
            lambda _: f"{cfg.topic} {official}")
    if missing("news"):
        add("news_gap", (*WEB, *NEWS, "wikipedia", "hn", "archive"),
            lambda _: f"{cfg.topic} {announcement}")
    if (errors or missing("web")) and not broad:
        add("source_error" if errors else "web_gap", TEXT, lambda _: f"{cfg.topic} {review}")
    return chosen


def task(cfg, query):
    """A saved suggestion is never authority to use an unselected or keyed source."""
    source = query.origin.partition("/")[2]
    if source not in cfg.sources or source not in TEXT or SOURCES[source].setting or not limit(cfg):
        raise ValueError("invalid adaptive search source")
    return Task(source, query, 1, cfg.page_size)


def retain(cfg, extra, current, cache, now):
    """Keep completed or cooling probes, dropping stale proposals after a resume."""
    previous = []
    for q in extra:
        if q.angle != "adaptive":
            continue
        row = cache.get(task(cfg, q))
        if row and (row["status"] in ("ok", "empty") or row.get("not_before", 0) > now):
            previous.append(q)
    return [q for q in extra if q.angle != "adaptive"] + unique([*previous, *current])[:limit(cfg)]


def summarize(rows, hits):
    """Recompute URL gains against all non-adaptive provider jobs, including on merge."""
    probes = [r for r in rows if r.get("angle") == "adaptive"]
    if not probes:
        return None
    baseline = {r["key"] for r in rows if r.get("angle") != "adaptive"}
    existing = {h["result_id"] for h in hits if h.get("task") in baseline}
    keys = {r["key"] for r in probes}
    by_job = defaultdict(set)
    for hit in hits:
        if hit.get("task") in keys:
            by_job[hit["task"]].add(hit["result_id"])
    urls = set().union(*by_job.values())
    queries = []
    for row in probes:
        found = by_job[row["key"]]
        queries.append({
            "key": row["key"], "source": row["source"], "text": row["text"], "lang": row["lang"],
            "trigger": row["origin"].partition("/")[0],
            "status": row["status"], "reason": row.get("reason", ""),
            "attempts": row.get("attempts", 0), "cached": bool(row.get("cached")),
            "urls": len(found), "new_urls": len(found - existing),
        })
    return {
        "planned": len(queries), "attempted": sum(q["attempts"] > 0 for q in queries),
        "attempts": sum(q["attempts"] for q in queries),
        "completed": sum(q["status"] in ("ok", "empty") for q in queries),
        "cached": sum(q["cached"] for q in queries),
        "urls": len(urls), "new_urls": len(urls - existing), "queries": queries,
    }
