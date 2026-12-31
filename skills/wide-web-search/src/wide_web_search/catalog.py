"""Source metadata and validated search settings. No secret is persisted."""

from __future__ import annotations

import math
import os

from .model import LANGUAGES, MODES, Settings, Source, check_date, clean, language, term_key, unique
from .urls import domain, safe_url
from .windows import RULES, intervals

SOURCES = {
    "duckduckgo": Source(
        "DuckDuckGo HTML", "web", 3, False, note="Best effort. Stops on challenge pages."
    ),
    "wiby": Source("Wiby", "web", 2, False, note="Small independent web index. Coverage varies."),
    "wiki-links": Source(
        "Wikipedia outbound links",
        "references",
        1,
        note="Unverified leads from the top matching encyclopedia page.",
    ),
    "wiki-citations": Source(
        "Wikipedia named citations", "references", 1, False,
        note="Title or quoted text from a single article's bibliography. Targets are unverified.",
    ),
    "wikipedia": Source("Wikipedia", "reference", 1),
    "wikidata": Source(
        "Wikidata", "reference", 1, note="Aliases and candidate websites from Wikidata P856."
    ),
    "wikinews": Source(
        "Wikinews", "news", 1, note="Community news archive. Coverage varies by language."
    ),
    "bing-news": Source(
        "Bing News RSS",
        "news",
        4,
        False,
        note="Publisher links from public RSS. Availability varies by region.",
    ),
    "google-news": Source(
        "Google News RSS", "news", 3, False, note="Publisher links may be wrapped by Google."
    ),
    "crossref": Source("Crossref", "papers", 1),
    "arxiv": Source("arXiv", "papers", 3.2),
    "datacite": Source("DataCite", "data", 1),
    "openalex": Source(
        "OpenAlex", "papers", 1, note="The shared anonymous quota can be exhausted."
    ),
    "archive": Source("Internet Archive", "archives", 1),
    "openlibrary": Source("Open Library", "books", 1.2),
    "github": Source("GitHub public repositories", "code", 6.3),
    "hn": Source("Hacker News via Algolia", "community", 1),
    "stackoverflow": Source("Stack Overflow", "community", 1),
    "gdelt": Source("GDELT DOC", "news", 5.2, False, note="Recent news. Availability varies."),
    "mwmbl": Source(
        "Mwmbl", "web", 1.5, False, note="Independent web index. Returns one natural results page."
    ),
    "europepmc": Source(
        "Europe PMC", "papers", 1, False, note="First page of literal article title matches."
    ),
    "wiktionary": Source(
        "Wiktionary", "reference", note="Definitions, spellings, translations and usage examples."
    ),
    "wikiquote": Source(
        "Wikiquote", "reference", note="Community quotations. Check attribution in original sources."
    ),
    "kocpc": Source(
        "電腦王阿達",
        "news",
        2.5,
        note="Taiwan technology news. Article titles and dates only. Try Traditional Chinese.",
    ),
    "wikibooks": Source("Wikibooks", "books", note="Textbooks, how-to guides and recipes."),
    "wikisource": Source(
        "Wikisource", "archives", note="Transcriptions of historical, legal and literary texts."
    ),
    "bocha": Source("Bocha Web Search", "web", 1.2, setting="BOCHA_API_KEY"),
    "brave": Source("Brave Web Search", "web", 1.2, setting="BRAVE_SEARCH_API_KEY"),
    "brave-news": Source("Brave News", "news", 1.2, setting="BRAVE_SEARCH_API_KEY"),
    "tavily": Source("Tavily Search", "web", 1.2, False, "TAVILY_API_KEY"),
    "searxng": Source(
        "SearXNG",
        "web",
        1.5,
        setting="WWS_SEARXNG_URL",
        note="Trusted HTTPS instance with JSON enabled.",
    ),
}
QUICK = ("duckduckgo", "wikipedia", "wikinews", "crossref", "hn", "wiby", "wiki-links", "wikidata")
DEEP = QUICK + (
    "bing-news", "google-news", "arxiv", "archive", "github", "datacite", "openlibrary",
    "mwmbl", "europepmc", "wiki-citations",
)
PUBLIC = tuple(key for key, source in SOURCES.items() if not source.setting)
ZH_DEEP = ("wiktionary", "wikiquote", "kocpc")
ZH_DEFAULTS = {"deep": ZH_DEEP, "exhaustive": ZH_DEEP + ("wikibooks", "wikisource")}
DEFAULTS = {
    "quick": (QUICK, 1, 10, 30),
    "deep": (DEEP, 2, 42, 90),
    "exhaustive": (tuple(k for k in PUBLIC if k not in ZH_DEFAULTS["exhaustive"]), 3, 110, 210),
}


def configured(name: str) -> bool:
    key = SOURCES[name].setting
    if not key:
        return True
    value = os.environ.get(key, "").strip()
    if name == "searxng":
        return safe_url(value).startswith("https://") and "?" not in value and "#" not in value
    return bool(value and value.isascii() and value.isprintable() and " " not in value)


def source_list() -> list[dict]:
    return [
        {
            "id": name,
            "label": entry.label,
            "category": entry.category,
            "setting": entry.setting,
            "configured": configured(name),
            "modes": [mode for mode, (names, *_) in DEFAULTS.items() if name in names],
            **(
                {"zh_first_modes": [m for m, names in ZH_DEFAULTS.items() if name in names]}
                if name in ZH_DEFAULTS["exhaustive"] else {}
            ),
            "pagination": entry.pages,
            **({"date_filter": {
                "field": RULES[name].field, "date_kind": RULES[name].date_kind,
                "precision": RULES[name].precision, "both_required": RULES[name].both_required,
            }} if name in RULES else {}),
            "note": entry.note,
        }
        for name, entry in SOURCES.items()
    ]


def settings(
    topic: str,
    *,
    mode="deep",
    sources=None,
    aliases=(),
    details=(),
    languages=None,
    sites=(),
    pages=None,
    page_size=10,
    budget=None,
    timeout=10,
    deadline=None,
    retries=1,
    workers=8,
    since="",
    until="",
    expand=True,
    date_windows="auto",
) -> Settings:
    if mode not in MODES:
        raise ValueError("mode must be quick, deep or exhaustive")
    defaults, npages, nbudget, seconds = DEFAULTS[mode]
    if not isinstance(topic, str) or not clean(topic) or len(topic) > 240:
        raise ValueError("topic must be 1–240 characters")
    topic = clean(topic)
    if languages is None:
        lang = language(topic)
        languages = (
            (lang,) if not expand or mode == "quick" else (lang, "zh" if lang == "en" else "en")
        )
    if sources is None:
        sources = defaults
        # A saved run includes its explicit source list. Only fresh searches
        # whose primary language is Chinese gain the additional indexes.
        if isinstance(languages, (list, tuple)) and languages and languages[0] == "zh":
            sources += ZH_DEFAULTS.get(mode, ())
    for values, label in (
        (sources, "sources"),
        (languages, "languages"),
        (aliases, "aliases"),
        (details, "details"),
        (sites, "sites"),
    ):
        if not isinstance(values, (list, tuple)) or not all(isinstance(x, str) for x in values):
            raise ValueError(f"{label} must be a list of strings")
    if not sources or set(sources).difference(SOURCES):
        raise ValueError("select known sources, see 'sources'")
    if not languages or set(languages).difference(LANGUAGES):
        raise ValueError("select one or more of " + ", ".join(LANGUAGES))
    if len(aliases) > 12 or any(not clean(x) or len(x) > 240 for x in aliases):
        raise ValueError("provide up to 12 nonempty aliases of at most 240 characters each")
    if len(details) > 12 or any(not clean(x) or len(x) > 120 for x in details):
        raise ValueError("provide up to 12 nonempty details of at most 120 characters each")
    if len(sites) > 12 or any(not domain(x) or ":" in x for x in sites):
        raise ValueError("provide up to 12 bare site names, such as nasa.gov")
    if not isinstance(expand, bool):
        raise ValueError("expand must be boolean")
    if not isinstance(since, str) or not isinstance(until, str):
        raise ValueError("dates must be strings")
    check_date(since)
    check_date(until)
    if since and until and since > until:
        raise ValueError("since cannot be later than until")
    intervals(since, until, date_windows, mode, expand)
    pages = npages if pages is None else pages
    budget = nbudget if budget is None else budget
    deadline = seconds if deadline is None else deadline
    for name, value, low, high in (
        ("page_size", page_size, 1, 20),
        ("pages", pages, 1, 8),
        ("budget", budget, 1, 400),
        ("timeout", timeout, 1, 60),
        ("deadline", deadline, 1, 1200),
        ("workers", workers, 1, 8),
        ("retries", retries, 0, 2),
    ):
        types = (int, float) if name in ("timeout", "deadline") else (int,)
        if type(value) not in types or not low <= value <= high or not math.isfinite(value):
            raise ValueError(f"{name} must be in {low}..{high}")
    names = unique(sources)
    seen, terms = {term_key(topic)}, []
    for alias in aliases:
        term = clean(alias)
        if term_key(term) not in seen:
            terms.append(term)
            seen.add(term_key(term))
    targets = {}
    for value in details:
        target = clean(value)
        targets.setdefault(term_key(target), target)
    return Settings(
        topic,
        tuple(names),
        tuple(terms),
        tuple(unique(languages)),
        tuple(unique(domain(x) for x in sites)),
        mode,
        page_size,
        pages,
        budget,
        timeout,
        deadline,
        retries,
        workers,
        since,
        until,
        expand,
        tuple(targets.values()),
        date_windows,
    )
