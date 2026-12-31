"""Requests are built from a fixed catalog. Only explicit opt-ins can use credentials."""

from __future__ import annotations

import json
import os
import re
from urllib.parse import urlencode

from .catalog import SOURCES, configured
from .model import CURSOR_SOURCES, WIKI_OFFSETS, RequestSpec, Task
from .transport import FetchError
from .urls import safe_url
from .windows import parameters

CONTEXT_INDEXES = frozenset({"google-news", "mwmbl", "europepmc", "openlibrary"})

REGIONS = {
    "en": ("en-US", "US", "en"),
    "zh": ("zh-CN", "CN", "zh-Hans"),
    "ja": ("ja", "JP", "ja"),
    "fr": ("fr", "FR", "fr"),
    "de": ("de", "DE", "de"),
    "es": ("es", "ES", "es"),
}


def target_language(lang: str, languages: tuple[str, ...]) -> str:
    return next((value for value in languages if value != lang), lang)


def title_label(q: str) -> bool:
    """An unadorned Han label, excluding natural questions."""
    return (
        bool(re.fullmatch(r"[\u3400-\u9fff]{2,12}", q))
        and not re.search(r"如何|为什么|為什麼|怎么|怎麼|什么|什麼|哪些|是否|多少|[吗嗎呢]$", q)
    )


def request_for(task: Task, languages: tuple[str, ...]) -> RequestSpec:
    name, question, page, n = task.source, task.question, task.page, task.size
    q, lang = question.text, question.lang
    # Only plain Chinese labels should be narrowed. In particular do not
    # re-interpret operators, quoted strings, natural questions or date windows.
    han_label = (
        lang == "zh" and not task.window
        and question.angle in {"base", "alias", "translation", "script_variant", "recursive"}
        and title_label(q)
    )
    offset = (page - 1) * n
    if not configured(name):
        raise FetchError("not_configured", stop=True)

    def get(url, headers=None, **params):
        return RequestSpec(url + "?" + urlencode(params), headers or {})

    if task.cursor and not (
        name in CURSOR_SOURCES
        and page > 1
        and isinstance(task.cursor, str)
        and task.cursor.isascii()
        and task.cursor.isdigit()
        and len(task.cursor) <= 20
    ):
        raise FetchError("invalid_cursor")
    if task.entity:
        if name != "wikidata" or page != 1:
            raise FetchError("invalid_entity_request")
        return get(
            "https://www.wikidata.org/w/api.php",
            action="wbgetclaims",
            entity=task.entity.qid,
            property="P856",
            format="json",
        )
    if name == "duckduckgo":
        return get("https://html.duckduckgo.com/html/", q=q)
    if name == "mwmbl":
        return get("https://api.mwmbl.org/search/", s=q)
    if name == "europepmc":
        # Only issue a literal title query. Do not let embedded quotes
        # introduce additional Europe PMC operators or fields.
        title = " ".join(q.replace('"', " ").replace("\\", " ").split())
        if not title:
            raise FetchError("missing_title_term")
        expression = f'TITLE:"{title}"'
        if question.angle == "translation_context":
            label, _, qualifier = title.rpartition(" ")
            expression = f'TITLE:"{label}" AND TITLE_ABS:"{qualifier}"'
        return get(
            "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
            query=expression, resultType="lite", format="json", pageSize=n,
        )
    if name == "wiby":
        return get("https://wiby.me/json/", q=q)
    if name == "wiki-citations":
        if page != 1 or any(c in q for c in "|#[]{}<>"):
            raise FetchError("invalid_article_title")
        return get(
            f"https://{lang}.wikipedia.org/w/api.php",
            action="query", prop="revisions", rvprop="ids|content", rvslots="main",
            titles=q, redirects=1, converttitles=1, format="json", formatversion=2,
        )
    if name == "wiki-links":
        if page > 1 and not task.cursor:
            raise FetchError("missing_cursor")
        return get(
            f"https://{lang}.wikipedia.org/w/api.php",
            action="query",
            generator="search",
            gsrsearch=q,
            gsrlimit=1,
            prop="extlinks",
            elprotocol="https",
            ellimit=n,
            **({"elcontinue": task.cursor, "continue": "||"} if task.cursor else {}),
            format="json",
            formatversion=2,
        )
    if name in WIKI_OFFSETS:
        endpoint = f"https://{lang}.{name}.org/w/api.php"
        if WIKI_OFFSETS[name] == "sroffset":
            # Multi-token segmentation can return a collection of unrelated
            # quotes or definitions mentioning just one part of the term.
            if han_label and len(q) >= 3 and name in ("wikiquote", "wiktionary", "wikinews"):
                q = f'"{q}"'
            return get(
                endpoint,
                action="query",
                list="search",
                srsearch=q,
                srlimit=n,
                sroffset=task.cursor or offset,
                format="json",
                formatversion=2,
            )
        return get(
            endpoint,
            action="query",
            generator="search",
            gsrsearch=q,
            gsrlimit=n,
            gsroffset=task.cursor or offset,
            prop="langlinks|extracts|info" if lang == "zh" else "langlinks|extracts",
            **({"inprop": "varianttitles"} if lang == "zh" else {}),
            exlimit=n,
            exintro=1,
            explaintext=1,
            exchars=500,
            lllang=target_language(lang, languages),
            format="json",
            formatversion=2,
        )
    if name == "wikidata":
        return get(
            "https://www.wikidata.org/w/api.php",
            action="wbsearchentities",
            search=q,
            language=lang,
            uselang=target_language(lang, languages),
            **({"continue": task.cursor or offset} if page > 1 else {}),
            limit=n,
            format="json",
        )
    if name == "kocpc":
        # One lookahead slot distinguishes a full final page from further
        # matches. The next offset advances by n, so no article is skipped.
        return get(
            "https://www.kocpc.com.tw/wp-json/wp/v2/posts",
            {"Accept": "application/json"},
            search=q,
            **({"search_columns[]": "post_title"} if han_label else {}),
            orderby="relevance",
            per_page=n + 1,
            offset=offset,
            _fields="link,title,date",
        )
    if name == "bing-news":
        market = {
            "zh": "zh-CN",
            "ja": "ja-JP",
            "en": "en-US",
            "fr": "fr-FR",
            "de": "de-DE",
            "es": "es-ES",
        }
        return get(
            "https://www.bing.com/news/search", q=q, format="rss", setlang=lang, mkt=market[lang]
        )
    if name == "google-news":
        # Keep a short multiword name together on the news index. Respect
        # explicit operators and leave long natural-language questions intact.
        if question.angle == "translation_context":
            # Keep the name together, but allow the qualifier anywhere in the story.
            label, _, qualifier = q.rpartition(" ")
            q = f'"{label}" {qualifier}'
        elif han_label:
            q = f'intitle:"{q}"'
        elif (
            question.angle in ("base", "alias", "translation")
            and re.fullmatch(r"[\w-]+(?: [\w-]+){1,4}", q)
            and not re.search(r"\b(?:AND|OR|NOT)\b|(?:^| )-", q)
        ):
            q = f'"{q}"'
        hl, region, code = REGIONS[lang]
        return get(
            "https://news.google.com/rss/search", q=q, hl=hl, gl=region, ceid=f"{region}:{code}"
        )
    if name == "arxiv":
        term = q.replace('"', " ").strip()
        q = f'all:"{term}"'
    q, date_params = parameters(name, q, task.window)
    if name == "crossref":
        return get(
            "https://api.crossref.org/works",
            rows=n,
            offset=offset,
            select="URL,title,published,DOI,publisher" + (",abstract" if han_label else ""),
            **{"query.title" if han_label else "query.bibliographic": q},
            **date_params,
        )
    if name == "arxiv":
        return get(
            "https://export.arxiv.org/api/query",
            search_query=q,
            start=offset,
            max_results=n,
        )
    if name == "datacite":
        fields = "titles,publicationYear,publisher"
        if not task.metadata_only:
            fields += ",descriptions"
        return get(
            "https://api.datacite.org/dois", query=q,
            **{"page[size]": n, "page[number]": page, "fields[dois]": fields},
        )
    if name == "openalex":
        return get(
            "https://api.openalex.org/works",
            search=q,
            per_page=n,
            page=page,
            select="title,doi,publication_date,id,primary_location",
            **date_params,
        )
    if name == "archive":
        # Full-text search also returns incidental mentions buried in hours of
        # transcripts. For ordinary names, request catalogued subjects or titles.
        # Keep window filters and explicit advanced expressions untouched.
        if (
            not task.window and question.angle in ("base", "alias", "translation", "script_variant")
            and re.fullmatch(r"[\w .'-]+", q) and not re.search(r"\b(?:AND|OR|NOT)\b", q)
        ):
            q = f'(title:"{q}" OR subject:"{q}")'
        fields = ["identifier", "title", "date", "creator"]
        if not task.window and question.angle in ("base", "alias", "translation", "script_variant"):
            fields += ["subject", "description"]
        return RequestSpec(
            "https://archive.org/advancedsearch.php?"
            + urlencode(
                {"q": q, "fl[]": fields, "rows": n, "page": page, "output": "json"}, doseq=True
            )
        )
    if name == "openlibrary":
        return get(
            "https://openlibrary.org/search.json",
            q=q,
            limit=n,
            page=page,
            fields="key,title,author_name,first_publish_year",
        )
    if name == "github":
        return get(
            "https://api.github.com/search/repositories",
            {"Accept": "application/vnd.github+json"},
            q=q + " is:public",
            per_page=n,
            page=page,
        )
    if name == "hn":
        return get(
            "https://hn.algolia.com/api/v1/search",
            query=q,
            tags="story",
            hitsPerPage=n,
            page=page - 1,
            **date_params,
        )
    if name == "stackoverflow":
        return get(
            "https://api.stackexchange.com/2.3/search/advanced",
            order="desc",
            sort="relevance",
            site="stackoverflow",
            q=q,
            pagesize=n,
            page=page,
            **date_params,
        )
    if name == "gdelt":
        return get(
            "https://api.gdeltproject.org/api/v2/doc/doc",
            query=q,
            mode="artlist",
            format="json",
            maxrecords=n,
        )
    setting = os.environ[SOURCES[name].setting].strip()
    if name in ("brave", "brave-news"):
        route = "web" if name == "brave" else "news"
        return get(
            f"https://api.search.brave.com/res/v1/{route}/search",
            {"Accept": "application/json", "X-Subscription-Token": setting},
            q=q,
            count=n,
            offset=page - 1,
            search_lang="zh-hans" if lang == "zh" else lang,
        )
    if name == "bocha":
        body = json.dumps({"query": q, "summary": True, "count": n, "page": page}).encode()
        return RequestSpec(
            "https://api.bochaai.com/v1/web-search",
            {"Authorization": "Bearer " + setting, "Content-Type": "application/json"},
            body,
        )
    if name == "tavily":
        body = json.dumps(
            {
                "query": q,
                "max_results": n,
                "search_depth": "basic",
                "include_answer": False,
                "include_raw_content": False,
            }
        ).encode()
        return RequestSpec(
            "https://api.tavily.com/search",
            {"Authorization": "Bearer " + setting, "Content-Type": "application/json"},
            body,
        )
    if name == "searxng":
        base = safe_url(setting).rstrip("/")
        return get(base + "/search", q=q, format="json", language=lang, pageno=page)
    raise ValueError("unknown source")
