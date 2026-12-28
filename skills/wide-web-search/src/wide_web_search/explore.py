"""Check a bounded list of publishers after search, or continue a saved report."""

from __future__ import annotations

from collections import Counter, OrderedDict, defaultdict
from copy import deepcopy
from dataclasses import dataclass, replace
from urllib.parse import urlsplit

from . import feeds, pdfs, sitemaps
from .analysis import Research
from .details import phrase
from .exchange import MAX_LINES, supplementary_count
from .feed_discovery import MAX_PER_SITE
from .model import clean, term_key, utc
from .page_selection import choose, content_queue, signals
from .pdf_ocr import MAX_OCR_PAGES, languages
from .publisher_history import pdf_checks, refresh
from .publisher_terms import keywords
from .reader import PublisherSession, collect_pages, page_queue, trusted_host
from .sitemap_queue import key, pending

MAX_ROUNDS = 8


@dataclass(frozen=True)
class PublisherPlan:
    """All publisher authority must come from the current caller."""

    hosts: tuple[str, ...]
    terms: tuple[str, ...] = ()
    map_files: int = 4
    read_pages: int = 6
    timeout: float = 10
    pdf_files: int = 0
    pdf_pages: int = pdfs.DEFAULT_PAGES
    pdf_ocr: str | None = None
    pdf_ocr_all: bool = False
    rounds: int = 1

    def __post_init__(self):
        if not isinstance(self.hosts, (list, tuple)) or not 1 <= len(self.hosts) <= 4:
            raise ValueError("choose 1–4 exact publisher hosts with --publisher")
        hosts = tuple(map(trusted_host, self.hosts))
        if len(hosts) != len(set(hosts)):
            raise ValueError("choose each publisher only once")
        if not isinstance(self.terms, (list, tuple)) or len(self.terms) > 48 or any(
            not isinstance(t, str) or not clean(t) or len(t) > 120 for t in self.terms
        ):
            raise ValueError("supply up to 48 publisher terms of 1–120 characters")
        if type(self.map_files) is not int or not 0 <= self.map_files <= sitemaps.MAX_FILES:
            raise ValueError(f"choose 0–{sitemaps.MAX_FILES} map files")
        if type(self.read_pages) is not int or not 0 <= self.read_pages <= 20:
            raise ValueError("choose 0–20 article pages")
        if type(self.pdf_files) is not int or not 0 <= self.pdf_files <= pdfs.MAX_FILES:
            raise ValueError(f"choose 0–{pdfs.MAX_FILES} PDF files")
        if type(self.pdf_pages) is not int or not 1 <= self.pdf_pages <= pdfs.MAX_PAGES:
            raise ValueError(f"choose 1–{pdfs.MAX_PAGES} pages per PDF")
        if type(self.pdf_ocr_all) is not bool or (self.pdf_ocr_all and not self.pdf_ocr):
            raise ValueError("choose a language for full-page OCR")
        if self.pdf_ocr is not None:
            languages(self.pdf_ocr)
            if not self.pdf_files:
                raise ValueError("--pdf-ocr requires --pdf-files")
            object.__setattr__(self, "pdf_pages", min(self.pdf_pages, MAX_OCR_PAGES))
        if type(self.rounds) is not int or not 1 <= self.rounds <= MAX_ROUNDS:
            raise ValueError(f"choose 1–{MAX_ROUNDS} publisher rounds")
        if type(self.timeout) not in (int, float) or not 1 <= self.timeout <= 30:
            raise ValueError("choose a 1–30 second publisher timeout")
        object.__setattr__(self, "hosts", hosts)
        object.__setattr__(self, "terms", tuple(clean(t) for t in self.terms))

    def preview(self):
        count = len(self.hosts)
        first = (2 + MAX_PER_SITE) * count + self.map_files + self.read_pages + self.pdf_files
        # Policy is shared. Allow for the homepage on every round in this
        # upper bound, even when the previous check makes it unnecessary.
        return {
            "hosts": list(self.hosts),
            "terms": list(self.terms),
            "map_files": self.map_files,
            "read_pages": self.read_pages,
            "pdf_files": self.pdf_files,
            "pdf_pages": self.pdf_pages,
            **({"pdf_ocr": self.pdf_ocr, "pdf_ocr_all": self.pdf_ocr_all} if self.pdf_ocr else {}),
            "timeout": self.timeout,
            "policy_files": count,
            "homepages": count,
            "feeds": MAX_PER_SITE * count,
            "request_bound": count + self.rounds * (first - count),
            **({"rounds": self.rounds, "first_round_bound": first,
                "max_intermediate_reports": self.rounds - 1} if self.rounds > 1 else {}),
        }


def _host(url):
    return urlsplit(url).hostname


def _outstanding(doc, hosts, terms, queue, plan):
    """Count unique paths once per host, never once for each fragment or label."""
    signature = tuple(map(term_key, terms))
    feeds_left = {
        url for row in doc.audit.get("publisher_checks", [])
        if tuple(map(term_key, row.get("terms", []))) == signature for url in row["pending"]
        if _host(row["url"]) in hosts and _host(row["url"]) == _host(url)
    }
    maps_left = [
        url for url, labels, _, _ in pending(doc.audit)
        if _host(url) in hosts and key(url, labels) == key(url, terms)
    ]
    return {
        "feeds_left": Counter(map(_host, feeds_left)),
        "maps_left": Counter(map(_host, maps_left)),
        "pages_left": Counter(map(_host, queue)),
        "pdfs_left": Counter(_host(item["url"]) for item in pdfs.queue(
            doc, hosts, terms, ocr=plan.pdf_ocr, ocr_all=plan.pdf_ocr_all,
        )[0]),
    }


def _term_checks(terms, signals, queue, reads, new_hits):
    """Separate targeting signals from text actually returned by publishers."""
    expected = Counter(key for signal in signals.values() for key in signal.terms)
    by_page = defaultdict(list)
    for hit in new_hits:
        by_page[hit["result_id"]].append((hit["id"], term_key(hit["quote"])))
    report = []
    for term in terms:
        key = term_key(term)
        targeted = sum(term in record["target_terms"] for record in reads)
        matched = [r for r in reads if term in r.get("matched_terms", [])]
        quoted = [r for r in matched if term not in r.get("unquoted_terms", [])]
        pattern = phrase(key)
        excerpts = []
        for row in quoted:
            # A later pass can add different passages to an existing URL.
            # Point at the exact saved observation using the same matcher as the reader.
            result = queue[row["url"]]["id"]
            index = next(i for i, text in by_page[result] if pattern.search(text))
            excerpts.append({"result_id": result, "hit_id": index})
        report.append({
            "term": term, "leads": expected[key], "targeted": targeted,
            "unopened": expected[key] - targeted, "in_text": len(matched),
            "with_excerpt": len(quoted), "outside_excerpts": len(matched) - len(quoted),
            "excerpts": excerpts,
        })
    return report


@dataclass
class _Articles:
    paths: dict
    leads: dict
    excluded: int
    capacity: int


def _articles(doc, client, terms, limit):
    candidates = page_queue(doc, client.hosts, terms)
    queue = content_queue(doc, candidates, client.hosts)
    room = max(0, MAX_LINES - supplementary_count(doc.hits))
    return _Articles(
        queue, signals(doc, client.hosts, queue, terms),
        len(candidates) - len(queue), min(limit, room // 3),
    )


def preview_continuation(doc: Research, plan: PublisherPlan):
    """Plan only from stored observations. New publisher responses can change priorities."""
    hosts = plan.hosts
    terms, omitted = keywords(doc.audit, plan.terms)
    client = PublisherSession(doc.audit, hosts, plan.timeout)
    fresh, queued_feeds, lists = feeds.planned_inputs(doc, client, hosts, plan.terms)
    articles = _articles(doc, client, terms, plan.read_pages)
    pending_work = _outstanding(doc, hosts, terms, articles.paths, plan)
    known_maps = {key(row["url"], row["terms"]) for row in doc.audit.get("sitemap_checks", [])}
    overview = []
    for host in hosts:
        home = "https://" + host + "/"
        stopped = host in client.stopped
        overview.append({
            "host": host,
            "stopped": stopped,
            "check_homepage": not stopped and (host in fresh or home in lists),
            "check_map_locations": bool(plan.map_files) and not stopped
            and key(home + "robots.txt", terms) not in known_maps,
            "planned_feeds": [u for u in queued_feeds if _host(u) == host],
            **{name: counts[host] for name, counts in pending_work.items()},
        })
    pdf_files, pdf_stopped, pdf_errors = pdfs.queue(
        doc, hosts, terms, stopped=client.stopped, ocr=plan.pdf_ocr, ocr_all=plan.pdf_ocr_all,
    )
    sample = []
    for url, context in choose(doc, client, articles.leads, terms, articles.capacity):
        row = articles.paths[url]
        sample.append({"url": url, "result_id": row["id"], "title": row["title"], **context})
    return {
        "topic": doc.audit["settings"]["topic"], "publisher_plan": plan.preview(),
        "provider_requests": 0, "terms": terms, "omitted_terms": omitted,
        "by_host": overview, "article_preview": sample,
        "pdf_preview": pdf_files[:plan.pdf_files],
        "pdfs_deferred": len(pdf_stopped), "pdf_errors_held": len(pdf_errors),
        "pages_outside_preview": len(articles.paths) - len(sample),
        "discovery_paths_excluded": articles.excluded, "page_capacity": articles.capacity,
        "note": "Offline preview. New links, access rules and remaining space can change the next page choices.",
    }


def _next_step(plan, work, stopped, space):
    if stopped:
        return "stopped"
    if not any(work.values()):
        return "queue_empty"
    if space < 1:
        return "storage_limit"
    if work["feeds_left"] or (work["maps_left"] and plan.map_files):
        return "continue"
    if work["pages_left"] and plan.read_pages:
        return "continue" if space >= 3 else "storage_limit"
    if work.get("pdfs_left") and plan.pdf_files:
        required = pdfs.MAX_EXCERPTS * (1 + int(bool(plan.pdf_ocr)) + int(plan.pdf_ocr_all))
        return "continue" if space >= required else "storage_limit"
    return "stage_disabled"


def _report(before, doc, client, plan, terms, omitted, started, articles, previous_policy, previous_requests):
    hosts = plan.hosts
    scope = {}
    for name in ("feeds", "headlines", "sitemaps", "reads", "publisher_checks", "sitemap_checks", "pdf_reads"):
        scope[name] = doc.audit.get(name, [])[len(before.audit.get(name, [])):]
    attempted = {row["url"] for row in scope["reads"]}
    left = _outstanding(doc, hosts, terms, articles.paths.keys() - attempted, plan)
    failed_homes = {r["url"] for r in scope["publisher_checks"] if r["status"] == "error"}
    checked_locations = {key(r["url"], r["terms"]) for r in doc.audit.get("sitemap_checks", [])}
    space = max(0, MAX_LINES - supplementary_count(doc.hits))
    by_host = []
    for host in hosts:
        readings = [r for r in scope["reads"] if _host(r["url"]) == host]
        work = {name: values[host] for name, values in left.items()}
        stopped = host in client.stopped
        action = _next_step(plan, work, stopped, space)
        by_host.append({
            "host": host,
            "stopped": stopped,
            "policy_checked": host in client.policy_checks and host not in previous_policy,
            "content_requests": client.content_requests[host] - previous_requests[host],
            **{name: sum(_host(r["url"]) == host for r in items) for name, items in scope.items()},
            "pages_with_excerpts": sum(r["status"] == "read" for r in readings),
            "excerpts": sum(r["excerpts"] for r in readings),
            "pdf_reads": len({r["url"] for r in scope["pdf_reads"] if _host(r["url"]) == host}),
            "pdf_excerpts": sum(r["excerpts"] for r in scope["pdf_reads"] if _host(r["url"]) == host),
            "pdf_reused": len({r["url"] for r in scope["pdf_reads"] if _host(r["url"]) == host and r.get("reused")}),
            "errors": sum(
                _host(r["url"]) == host and r["status"] == "error"
                for name, items in scope.items() for r in items
                if name != "headlines" or r["input"] != "publisher" or r["url"] not in failed_homes
            ),
            **work,
            "map_locations_checked": key(f"https://{host}/robots.txt", terms) in checked_locations,
            "next_step": action,
            "can_continue": action in ("continue", "stage_disabled"),
        })
    previous = {row["id"] for row in before.results}
    article_end = len(doc.hits) - sum(row["excerpts"] for row in scope["pdf_reads"])
    first_excerpt = article_end - sum(row["excerpts"] for row in scope["reads"])
    checks = _term_checks(terms, articles.leads, articles.paths, scope["reads"], doc.hits[first_excerpt:article_end])
    pdf_checks(checks, scope["pdf_reads"], doc.hits[article_end:])
    return {
        "started": started, "finished": utc(), "plan": plan.preview(),
        "terms": terms, "omitted_terms": omitted, "by_host": by_host,
        **({"batches": [b["id"] for b in doc.audit["batches"]]} if doc.audit.get("batches") else {}),
        "term_checks": checks,
        "new_urls": sum(row["id"] not in previous for row in doc.results),
        "new_observations": len(doc.hits) - len(before.hits),
        "discovery_paths_excluded": articles.excluded,
        "page_capacity": articles.capacity,
        "space_left": space,
    }


def _reason(run, number, limit):
    states = {row["next_step"] for row in run["by_host"]}
    if "continue" not in states:
        # Keep the individual host states too. A stop on one host must
        # not hide work on a different explicitly authorized host.
        return next(s for s in ("stopped", "storage_limit", "stage_disabled", "queue_empty") if s in states)
    progressed = any(
        host[k] for host in run["by_host"]
        for k in ("publisher_checks", "feeds", "headlines", "sitemap_checks", "sitemaps", "reads", "pdf_reads")
    )
    if not progressed:
        return "no_progress"
    return "round_limit" if number >= limit else "continue"


def explore(doc: Research, plan: PublisherPlan, *, progress=None, session=PublisherSession,
            checkpoint=None) -> Research:
    """Advance only known queues, preserving host stops and inter-request pacing."""
    if plan.pdf_ocr:
        pdfs.check_converter(plan.pdf_ocr)
    if plan.rounds == 1:
        return _one(doc, plan, session(doc.audit, plan.hosts, plan.timeout), progress, None)

    client = session(doc.audit, plan.hosts, plan.timeout)
    one = replace(plan, rounds=1)
    bound = plan.preview()["request_bound"]
    cache = OrderedDict() if plan.pdf_files else None
    current = doc
    total = reused = 0
    for number in range(1, plan.rounds + 1):
        if progress:
            progress(f"round {number}/{plan.rounds}")
        current = _one(current, one, client, progress, cache)
        run = current.audit["explorations"][-1]
        requests = sum(r["content_requests"] + int(r["policy_checked"]) for r in run["by_host"])
        total += requests
        reused += sum(r.get("pdf_reused", 0) for r in run["by_host"])
        reason = _reason(run, number, plan.rounds)
        run["sequence"] = {
            "round": number, "limit": plan.rounds, "reason": reason,
            "round_requests": requests, "total_requests": total, "request_bound": bound,
            "new_urls": len(current.results) - len(doc.results),
            "new_observations": len(current.hits) - len(doc.hits),
            "pdf_reused": reused,
        }
        if reason != "continue":
            break
        if checkpoint:
            checkpoint(number, current)
    return current


def _one(doc, plan, client, progress, cache):
    previous_requests = client.content_requests.copy()
    previous_policy = set(client.policy_checks)
    started = utc()
    # Reindexing updates nested link and feed records as new passages arrive.
    doc = deepcopy(doc)
    hosts = plan.hosts
    terms, omitted = keywords(doc.audit, plan.terms)
    if progress:
        progress("feeds")
    with_feeds = feeds.visit_publishers(doc, client, hosts, plan.terms)
    if progress and plan.map_files:
        progress("sitemaps")
    mapped = sitemaps.visit_publishers(with_feeds, client, hosts, plan.terms, plan.map_files)
    if progress and plan.read_pages:
        progress("articles")
    articles = _articles(mapped, client, terms, plan.read_pages)
    order = choose(mapped, client, articles.leads, terms, articles.capacity)
    checked = collect_pages(
        mapped, client, terms, articles.paths, articles.capacity, {"selection": "explore"}, order=order,
    )
    if plan.pdf_files:
        if progress:
            progress("PDFs")
        checked = pdfs.visit_publishers(
            checked, client, plan.terms, plan.pdf_files, plan.pdf_pages,
            ocr=plan.pdf_ocr, ocr_all=plan.pdf_ocr_all, cache=cache,
        )
    run = _report(doc, checked, client, plan, terms, omitted, started, articles, previous_policy, previous_requests)
    checked.audit["explorations"] = [*doc.audit.get("explorations", []), run]
    refresh(checked)
    return checked
