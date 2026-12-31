"""Build an auditable result set. Retrieval signals never certify a factual claim."""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from urllib.parse import urlsplit

from . import corroboration, routing, semantic, timeline
from .adaptive import summarize as summarize_adaptive
from .batches import reindex, research_context
from .catalog import SOURCES, settings
from .details import content, phrase, trace
from .engine import Run
from .feed_index import coverage as feed_coverage
from .feed_index import reconcile
from .focus import rerank
from .headline_index import coverage as headline_coverage
from .headline_index import publisher_coverage
from .leads import summarize as summarize_leads
from .model import VERSION, WIKI_OFFSETS, Settings, short_id, term_key, unique
from .pdf_index import coverage as pdf_coverage
from .publisher_history import refresh as refresh_publisher_history
from .sitemap_index import coverage as sitemap_coverage
from .urls import canonical, hostname

LINK_TYPES = ("outbound_link", "website_candidate")


@dataclass
class Research:
    audit: dict
    hits: list[dict]
    results: list[dict]


def period(published: str, kind: str, cfg: Settings) -> str:
    """Never replace an unknown publication date by a search or edit timestamp."""
    if not cfg.since and not cfg.until:
        return "any"
    if kind not in ("published", "first_published"):
        return "unknown"
    return timeline.position(published, cfg.since, cfg.until)


def observations(run: Run) -> list[dict]:
    hits = []
    retained = Counter()
    for row in run.rows:
        offset = (row["page"] - 1) * row["size"]
        if row["source"] == "searxng":
            # SearXNG sets its own page length. Count in plan order per query
            # so a short or oversized response cannot distort rank fusion.
            query = row["text"], row["lang"]
            offset = retained[query]
            retained[query] += len(row["items"])
        elif row["source"] in WIKI_OFFSETS and row.get("requested_cursor"):
            offset = int(row["requested_cursor"])
        for index, item in enumerate(row["items"], 1):
            if not canonical(item["url"]):
                raise ValueError("invalid URL in checkpoint")
            hits.append(
                {
                    **item,
                    "source": row["source"],
                    "category": SOURCES[row["source"]].category,
                    "query": row["text"],
                    "lang": row["lang"],
                    "angle": row["angle"],
                    "rank": offset + index,
                    "page": row["page"],
                    "task": row["key"],
                    "fetched_at": row["fetched_at"],
                    **({"metadata_only": True} if row.get("metadata_only") else {}),
                    "kind": (
                        "website_candidate"
                        if row.get("entity")
                        else "outbound_link"
                        if item.get("via")
                        else "search_result"
                    ),
                    **({"entity": row["entity"]} if row.get("entity") else {}),
                }
            )
    return hits


def title_key(text):
    s = re.sub(r"\W+", "", term_key(text))
    return s if len(s) >= 12 or (len(s) >= 6 and not s.isascii()) else ""


def relevance(hit: dict, terms: list[str]) -> float:
    title = term_key(hit["title"])
    text = title + " " + term_key(hit.get("snippet", ""))
    best = 0.0
    for value in terms:
        q = term_key(value)
        if q == title:
            return 1.0
        if q in title:
            best = max(best, 0.92)
        elif q in text:
            best = max(best, 0.68)
        words = re.findall(r"[\w]+", q)
        if words:
            best = max(
                best,
                0.55 * sum(word in title for word in words) / len(words),
                0.35 * sum(word in text for word in words) / len(words),
            )
    return best


def on_site(link: str, site: str) -> bool:
    host = urlsplit(link).hostname or ""
    return host == site or host.endswith("." + site)


def _group(cfg: Settings, hits: list[dict], originals):
    """Assign stable URL keys and observation IDs before indexing provenance."""
    groups = defaultdict(list)
    for number, hit in enumerate(hits, 1):
        value = canonical(hit["url"])
        if not value:
            raise ValueError("invalid result link")
        hit["id"] = number
        hit["result_id"] = "W" + short_id(value, 16)
        # Older arXiv responses labelled the first submission as publication.
        if hit["source"] == "arxiv" and hit.get("date_kind", "published") == "published":
            hit["date_kind"] = "submitted"
        published, kind = hit.get("published", ""), hit.get("date_kind", "published")
        hit["time_match"] = period(published, kind, cfg)
        hit.pop("original_time_match", None)
        if originals and hit.get("batch") in originals:
            hit["original_time_match"] = period(published, kind, originals[hit["batch"]])
        groups[value].append(hit)
    return groups


def _rank(cfg, terms: list[str], groups, sites, multiple, previous):
    """Reciprocal rank fusion. Each source contributes at most once per URL."""
    results = []
    for link, records in groups.items():
        best_ranks = {}
        for hit in records:
            name, r = hit["source"], hit["rank"]
            best_ranks[name] = min(r, best_ranks.get(name, r))
        best = max(
            records,
            key=lambda h: (
                bool(h.get("quote")),
                not h.get("pdf", {}).get("ocr"),
                h["kind"] not in LINK_TYPES,
                h["time_match"] == "inside",
                h["source"] == "wiki-citations",
                relevance(h, terms),
                bool(h.get("snippet")),
                -h["rank"],
            ),
        )
        # The article bibliography and raw external links are two views
        # of one index. Preserve both observations but give them one vote.
        votes = best_ranks.copy()
        if "wiki-citations" in votes and "wiki-links" in votes:
            votes["wiki-citations"] = min(votes.pop("wiki-links"), votes["wiki-citations"])
        rrf = sum(1 / (60 + r) for r in votes.values())
        dates = unique(h["time_match"] for h in records)
        times = (
            "conflict"
            if "inside" in dates and "outside" in dates
            else next(t for t in ("any", "inside", "uncertain", "outside", "unknown") if t in dates)
        )
        weight = {
            "any": 1.0,
            "inside": 1.1,
            "conflict": 1.0,
            "unknown": 0.85,
            "uncertain": 0.9,
            "outside": 0.34,
        }[times]
        direct = [h for h in records if h["kind"] not in LINK_TYPES]
        match = max(relevance(h, terms) for h in direct or records)
        score = rrf * (0.40 + 0.60 * match) * weight
        if best["kind"] == "outbound_link":
            score *= 0.95
        candidates = [h for h in records if h["kind"] == "website_candidate"]
        if candidates:
            # The website property is a useful navigational signal across languages.
            # It does not imply a lexical match or independent verification.
            position = min(h["entity"]["position"] for h in candidates)
            score = max(score, rrf * weight * (0.98 / (1 + 0.08 * (position - 1))))
        host = hostname(link)
        if any(on_site(link, site) for site in sites):
            score *= 2.0
        results.append(
            {
                "id": best["result_id"],
                "url": link,
                "host": host,
                "title": best["title"],
                "snippet": best.get("snippet", ""),
                "published": best.get("published", ""),
                "date_kind": best.get("date_kind", "published"),
                "publisher": best.get("publisher", ""),
                "via": best.get("via", ""),
                "kind": best["kind"],
                **({"pdf": best["pdf"], "page": best["page"]} if best.get("pdf") else {}),
                **({"feed": best["feed"]} if best.get("feed") else {}),
                **({"headline": best["headline"]} if best.get("headline") else {}),
                **({"sitemap": best["sitemap"]} if best.get("sitemap") else {}),
                **({"metadata_only": True} if best.get("metadata_only") else {}),
                "website_for": unique(h["via"] for h in candidates),
                "time_match": times,
                "sources": sorted(best_ranks),
                "categories": sorted({h["category"] for h in records}),
                "queries": unique(h["query"] for h in records),
                "hits": [h["id"] for h in records],
                "rrf": round(rrf, 8),
                "score": round(score, 8),
                "matched": bool(match),
                "match_type": (
                    "link_only"
                    if best["kind"] in LINK_TYPES
                    else "title"
                    if match >= 0.92
                    else "excerpt"
                    if match >= 0.68
                    else "partial"
                    if match > 0
                    else "weak"
                ),
                "titles": unique(h["title"] for h in records),
                "same_title_as": "",
            }
        )
    # Diminish repeated hosts and repeated headlines. Every document remains available.
    focus = rerank(cfg, terms, results, multiple=multiple)
    vector = semantic.apply(cfg, terms, results, previous, focus, multiple=multiple)
    corroboration.clusters(results)
    results.sort(key=lambda x: (-x["display_score"], x["id"]))
    seen = Counter()
    repeats = Counter()
    for item in results:
        host = item["host"]
        key = title_key(item["title"])
        factor = math.sqrt(1 + 0.20 * seen[host] + (2 * repeats[key] if key else 0))
        item["display_score"] = round(item["display_score"] / factor, 8)
        repeats[key] += 1
        seen[host] += 1
    results.sort(key=lambda x: (-x["display_score"], x["id"]))
    first_titles = {}
    for number, item in enumerate(results, 1):
        item["position"] = number
        key = title_key(item["title"])
        if key:
            item["same_title_as"] = first_titles.get(key, "")
            first_titles.setdefault(key, item["id"])
    return results, focus, vector


def _source_stats(cfg, rows, hits):
    stats = {}
    source_jobs, source_hits = defaultdict(list), defaultdict(list)
    for row in rows:
        source_jobs[row["source"]].append(row)
    for hit in hits:
        source_hits[hit["source"]].append(hit)
    for source in unique([*cfg.sources, *source_hits]):
        jobs, records = source_jobs[source], source_hits[source]
        counts = Counter(x["status"] for x in jobs)
        reasons = Counter(x["reason"] for x in jobs if x.get("reason") and x["reason"] != "no_more")
        stats[source] = {
            "category": SOURCES[source].category if source in SOURCES else records[0]["category"],
            "planned": len(jobs),
            "ok": counts["ok"],
            "empty": counts["empty"],
            "errors": counts["error"],
            "skipped": counts["skipped"],
            "cached": sum(bool(x.get("cached")) for x in jobs),
            "hits": len(records),
            "urls": len({x["result_id"] for x in records}),
            "hosts": len({hostname(x["url"]) for x in records}),
            "reasons": dict(reasons),
        }
    return stats


def coverage_by_term(terms, rows, hits):
    """Separate actual searches for a name from its mere presence in a plan."""
    jobs = defaultdict(list)
    urls = defaultdict(set)
    for row in rows:
        if not row.get("entity") and not row.get("window"):
            jobs[(row["text"], row["lang"])].append(row)
    for hit in hits:
        if hit.get("task"):
            urls[hit["task"]].add(hit["result_id"])
    coverage = []
    for term in terms:
        checks = jobs[(term["text"], term["lang"])]
        completed = [j for j in checks if j["status"] in ("ok", "empty")]
        found = {key for j in completed for key in urls[j["key"]]}
        coverage.append({
            "text": term["text"],
            "lang": term["lang"],
            "planned": len(checks),
            "attempts": sum(j.get("attempts", 0) for j in checks),
            "completed": len(completed),
            "cached": sum(bool(j.get("cached")) for j in completed),
            "sources": sorted({j["source"] for j in completed}),
            "urls": len(found),
            "status": "results" if found else "empty" if completed else "unchecked",
        })
    return coverage


def assemble(cfg: Settings, metadata: dict, hits: list[dict]) -> Research:
    """Rebuild all metrics from hits, including after an offline merge."""
    rows = metadata["jobs"]
    terms = metadata["terms"]
    batches = metadata.get("batches", [])
    originals = {b["id"]: settings(**b["settings"]) for b in batches if b["kind"] == "search"}
    names, checklist, overflow, sites = research_context(originals.values()) if batches else (
        (), None, 0, cfg.sites,
    )
    groups = _group(cfg, hits, originals)
    feed_logs = metadata.get("feeds", [])
    feeds = feed_coverage(feed_logs, hits)
    headlines = headline_coverage(metadata, hits)
    sitemaps = sitemap_coverage(metadata, hits)
    pdfs = pdf_coverage(metadata, hits)
    multiple = len({term_key(c.topic) for c in originals.values()}) > 1
    results, focus, vector = _rank(
        cfg, [q["text"] for q in terms], groups, sites, multiple, metadata.get("semantic")
    )
    details, detail_overflow = trace(
        cfg, terms, rows, hits, results, checklist=checklist, names=names,
    )
    detail_overflow += overflow
    leads = summarize_leads(cfg, rows, hits, names=names, checklist=checklist, batches=batches)
    collection = reindex(batches, rows, hits, results) if batches else None
    stats = _source_stats(cfg, rows, hits)
    coverage = coverage_by_term(terms, rows, hits)
    hosts = Counter(r["host"] for r in results)
    categories = Counter(h["category"] for h in hits)
    statuses = Counter(x["status"] for x in rows)
    partial = [
        x
        for x in rows
        if x["status"] == "error" or (x["status"] == "skipped" and x["reason"] != "no_more")
    ]
    def page_key(row, offset=0):
        # A successful broad search cannot fill a gap in a particular interval.
        window = row.get("window") or {}
        return (
            row.get("batch"), row["source"], row["text"], row["lang"], row["page"] + offset,
            window.get("field"), window.get("since"), window.get("until"),
        )

    done = {page_key(x) for x in rows if x["status"] in ("ok", "empty")}
    limits = [
        x["key"] for x in rows
        if x.get("more") and (x.get("entity") or page_key(x, 1) not in done)
    ]
    date_search = timeline.coverage(rows, hits, set(limits))
    web_hits = [h for h in hits if h["category"] in ("web", "external")]
    web_requests = {h["query"] for h in web_hits}
    patterns = [phrase(q["text"]) for q in terms]
    on_topic = {
        h["query"] for h in web_hits if any(p.search(part) for part in content(h) for p in patterns)
    }
    planned = unique(q["text"] for q in terms + metadata["followups"])
    unserved = [q for q in planned if q not in web_requests]
    weak_web = [q for q in planned if q in web_requests and q not in on_topic]
    site_gaps = [
        site for site in sites if not any(on_site(result["url"], site) for result in results)
    ]
    warnings = Counter(w for row in rows for w in row.get("warnings", []))
    omitted = sum(x.get("omitted", 0) for x in rows)
    dropped = sum(x.get("dropped", 0) for x in rows)
    gaps = []

    def gap(code, detail):
        gaps.append({"code": code, "detail": detail})

    if date_search and date_search["returned_dates"].get("outside"):
        gap("window_mismatch", "Some returned dates fall outside the requested provider field range. Check date sources and boundaries.")
    if metadata.get("mixed_dates"):
        gap(
            "mixed_dates",
            "Input date ranges differ. Each observation retains its original date classification. "
            "No common date filter was applied.",
        )
    if batches and any(
        b.get("read_scope", {}).get("pending") or b.get("read_scope", {}).get("deferred")
        for b in batches
    ):
        gap(
            "input_unread_pages",
            "Some inputs had unread pages. Check the original reading scopes and later reads.",
        )
    unchecked = [item["text"] for item in coverage if item["status"] == "unchecked"]
    empty_terms = [item["text"] for item in coverage if item["status"] == "empty"]
    if unchecked:
        gap("terms_unchecked", "No completed search for these names · " + ", ".join(unchecked))
    if empty_terms:
        gap("terms_empty", "Completed searches returned no URLs for · " + ", ".join(empty_terms))
    missing = [x["text"] for x in details if not x["urls"]]
    isolated = [x["text"] for x in details if x["urls"] and not x["with_topic"]]
    if missing:
        gap("details_missing", "No matching title, snippet or passage for " + ", ".join(missing))
    if isolated:
        gap(
            "details_isolated",
            "No literal topic or alias in the same observation as " + ", ".join(isolated),
        )
    ambiguous = [
        d["text"]
        for d in details
        if d.get("review_urls") or (d.get("year_unspecified") and len(d["dates"]) > 1)
    ]
    if ambiguous:
        gap(
            "details_dates",
            "The same month and day occurs with other or unspecified years. Review date context for "
            + ", ".join(ambiguous),
        )
    if any(leads["limits"].values()):
        gap(
            "lead_limit",
            "The automatic lead index reached a limit. Check leads.limits and search the saved observations directly.",
        )
    if detail_overflow:
        gap(
            "detail_limit",
            f"{detail_overflow} further phrases exceeded automatic extraction limits. Add explicit details.",
        )
    if headlines:
        if headlines["errors"]:
            gap("headline_error", "Some publisher pages could not be checked. See headline-items for reasons.")
        if headlines["remaining"] or headlines["counts"].get("over_limit") or any(
            x["omitted_terms"] for x in metadata["headlines"]
        ):
            gap("headline_limit", "Terms or matching links exceeded a limit. See headline-items for per-page counts.")
        if headlines["outside_previews"]:
            gap("headline_previews", "Some terms matched outside the saved link labels. Inspect the original page.")
        if headlines["pages_with_unchecked_terms"]:
            gap("headline_terms", "Some pages were checked for different terms. Review unchecked label terms.")
        if headlines["pending_pages"] or headlines["deferred_pages"]:
            gap("headline_pending", "Some matched links have not been opened. A caption is only a lead.")
        if any(
            any(k not in ("candidate", "over_limit") and v for k, v in values.items())
            for log in metadata["headlines"] for values in (log["counts"], log.get("omitted_matches", {}))
        ):
            gap("headline_other", "Review matching navigation, off-site and ineligible links separately.")
    if sitemaps:
        if sitemaps["errors"]:
            gap("sitemap_error", "Some sitemap files or declarations failed. Check sitemap-items.")
        if sitemaps["empty"]:
            gap("sitemap_empty", "Some files contained no sitemap entries. Inspect their format and scope.")
        if sitemaps["no_declarations"]:
            gap("sitemap_none", "Some selected publishers did not declare a sitemap. This says nothing about available articles.")
        if sitemaps["pending_maps"] or sitemaps["deferred_maps"]:
            gap("sitemap_queue", "Advertised files remain. Resume only on the selected hosts after checking their limits.")
        if sitemaps["offline_children"]:
            gap("sitemap_offline", "Local sitemap indexes list child files. Supply any saved files separately.")
        if sitemaps["skipped"] or sitemaps["warnings"]:
            gap("sitemap_metadata", "Some entries lack a valid location or usable metadata. Check file diagnostics.")
        if sitemaps["remaining"] or sitemaps["omitted_children"] or sitemaps["counts"].get("over_limit") or any(
            r["omitted_terms"] for group in ("sitemaps", "sitemap_checks") for r in metadata.get(group, [])
        ):
            gap("sitemap_limit", "A file, label or term budget was reached. Check which positions were retained.")
        if sitemaps["outside_previews"]:
            gap("sitemap_previews", "Some matched terms are outside the retained label previews.")
        if sitemaps["pending_pages"] or sitemaps["deferred_pages"]:
            gap("sitemap_pending", "Some sitemap links have no page check yet. A URL or title cannot establish article content.")
        if sitemaps["pages_with_unchecked_terms"]:
            gap("sitemap_terms", "Some sitemap leads were checked for other terms. Inspect the unchecked list.")
        if sitemaps["withheld"] or any(
            status not in ("candidate", "over_limit") and count
            for log in metadata.get("sitemaps", []) for bucket in (
                log["counts"], log.get("omitted_matches", {}),
            ) for status, count in bucket.items()
        ) or any(k in sitemaps["child_counts"] for k in ("off_host", "query", "same_page", "http", "other_format")):
            gap("sitemap_other", "Some declared files or matched locations were outside the publisher or reading rules.")
    publishers = reconcile(metadata.get("publisher_checks", []), feed_logs)
    if any(r["status"] != "found" for r in publishers):
        gap("publisher_missing", "Some publisher homepages yielded no usable feed links.")
    if any(r["pending"] or r["omitted"] or r["excluded"] for r in publishers):
        gap("publisher_pending", "Some advertised links were ineligible or not selected. See publisher_checks.")
    if any(r.get("namespace_spaces") for r in feed_logs):
        gap("feed_recovered", "A feed needed spaces between root namespace declarations. Check the original before citing.")
    if any(r["status"] != "checked" for r in feed_logs):
        gap("feed_unavailable", "Some feeds were unreadable or empty. Check each feed's status.")
    if any(r.get("remaining") or r.get("has_more") or r.get("omitted_terms") or
           r.get("limited_snippets") or r.get("omitted_related") or
           r.get("counts", {}).get("over_limit") for r in feed_logs):
        gap("feed_limit", "Some feeds have more pages or exceeded entry, term or snippet limits.")
    if any(r.get("counts", {}).get("no_url") or r.get("counts", {}).get("no_text") or
           r.get("invalid_dates") for r in feed_logs):
        gap("feed_fields", "Some entries lack a usable address, readable text or a valid date.")
    if feeds and feeds["unretained_matches"]:
        gap("unretained_feed_matches", "Some entries matched but could not be saved. Check feed-items --status unretained.")
    if feeds and feeds["partial_entries"]:
        gap("feed_previews", "Some entries have partial text. Rescan the feed when checking new terms.")
    if feeds and feeds["unread_entries"]:
        gap("feed_content", "External or unsupported Atom content was not read. Review the publisher directly.")
    if any(r.get("related_entries") for r in feed_logs):
        gap("feed_related", "Some terms appear in related links. Review these separately from article text.")
    if any(r.get("withheld_entries") for r in feed_logs):
        gap("feed_withheld", "Some feed fields contained redirect code. Check the original publisher.")
    if any(r.get("counts", {}).get("no_match") for r in feed_logs):
        gap("feed_skipped", "Review feed entries without a term match or rerun with --all-entries.")
    if any(log.get("pdf_link_error") or log.get("pdf_links_omitted")
           for field in ("reads", "headlines") for log in metadata.get(field, [])):
        gap("pdf_links_limited", "PDF attachment discovery was incomplete. Check the original publisher page.")
    if pdfs:
        states = pdfs["states"]
        if any(states.get(s) for s in ("pending", "partial", "deferred", "error")):
            gap("pdf_unread", "Some PDF links have unchecked pages. Inspect pdf-items before continuing.")
        if any(r.get("blank_pages") or r.get("shortened_pages") for r in pdfs["items"]):
            gap("pdf_text", "Some PDF pages lack extracted text or exceed the text limit. Check the original pages.")
        if pdfs.get("ocr_recognized"):
            gap("pdf_ocr_review", "OCR can misread words, identifiers, dates and units. Verify against the original page image.")
        if pdfs.get("ocr_number_pages"):
            gap("pdf_ocr_numbers", "Two OCR readings disagree on numbers. Check the flagged physical pages before using a figure.")
        if pdfs.get("ocr_failed"):
            gap("pdf_ocr_failed", "Local OCR failed on some pages. Inspect the affected page numbers in pdf-items.")
        if any(r.get("missing_occurrences") for r in pdfs["items"]):
            gap("pdf_occurrences", "Some PDF mentions fall outside the retained excerpts. Check term_pages for missing ordinals.")
        if pdfs.get("edge_occurrences"):
            gap("pdf_edges", "Some PDF matches are near excerpt boundaries. Use pdf-items --needs-context to review them.")
        if any(r.get("unquoted_terms") for r in pdfs["items"]):
            gap("pdf_unquoted", "Some matched PDF terms are outside the retained excerpts.")
        if any(r.get("variant_pages") for r in pdfs["items"]):
            gap("pdf_variants", "Some pages yielded different text from the same PDF. Counts stay separate by text version.")
        if any(r["versions"] > 1 for r in pdfs["items"]):
            gap("pdf_versions", "PDF reads used different input bytes. Page coverage stays separate.")
    if metadata.get("reads") and any(item["status"] != "read" for item in metadata["reads"]):
        gap(
            "read_incomplete",
            "Some requested pages could not be read or yielded no readable passages. See reads in audit.json.",
        )
    if metadata.get("read_scope", {}).get("deferred"):
        gap(
            "deferred_pages",
            "Some hosts stopped further reading. Review access rules and cooldowns before a fresh run.",
        )
    limited = [
        r for r in metadata.get("reads", [])
        if r.get("unquoted_terms") or r.get("omitted_paragraphs")
    ]
    if limited:
        gap(
            "excerpt_limit",
            f"{len(limited)} page reads contain additional matching text. Check omitted paragraphs and unquoted terms in the reading log.",
        )
    if metadata.get("read_scope", {}).get("pending"):
        gap(
            "unread_pages",
            "More eligible pages remain on requested hosts. Run read again on this output to continue.",
        )
    if not hits:
        gap("no_hits", "No usable records. Do not infer that nothing exists.")
    if not categories["web"]:
        gap(
            "web_missing",
            "No general web engine supplied hits. Use a native web search tool for the queued queries.",
        )
    if not categories["news"]:
        gap(
            "news_missing",
            "No news source returned a record. Check dated news and primary announcements.",
        )
    if partial:
        gap(
            "incomplete_jobs",
            f"{len(partial)} tasks failed or were not reached. Review jobs and resume with additional budget.",
        )
    if limits:
        gap(
            "remaining_pages",
            f"{len(limits)} tasks reached a page or result limit. Some services expose no next page.",
        )
    if unserved:
        gap(
            "web_queries_pending",
            f"{len(unserved)} planned queries have no general web or imported hits.",
        )
    if weak_web:
        gap(
            "web_queries_weak",
            f"{len(weak_web)} web queries returned only indirect lexical matches. Check these results and try alternative wording.",
        )
    if site_gaps:
        gap("site_missing", "No direct URL for: " + ", ".join(site_gaps))
    if warnings["datacite_descriptions_omitted"]:
        gap(
            "metadata_only",
            "DataCite returned oversized descriptions. Some pages were retrieved without "
            "descriptions. Check the original entries or try a smaller page size in a new run.",
        )
    if dropped or warnings:
        gap(
            "source_warnings",
            f"{dropped} unusable records, {omitted} over built-in limits. Source warnings: "
            + str(dict(warnings)),
        )
    if len(cfg.languages) > 1 and len({q["lang"] for q in terms}) < len(cfg.languages):
        gap(
            "language_gap",
            "No matching name for at least one language. Supply explicit aliases or translated query terms.",
        )
    if results and hosts.most_common(1)[0][1] > len(results) * 0.5:
        gap(
            "host_concentration",
            "More than half of the URLs share a host. Check original publishers and syndicated copies.",
        )
    if (cfg.since or cfg.until) and any(x["time_match"] != "inside" for x in results):
        gap(
            "date_review",
            "Some publication dates are missing, imprecise, conflicting or outside the requested period. Leads were kept.",
        )
    counts = {
        "hits": len(hits),
        "metadata_only_hits": sum(bool(h.get("metadata_only")) for h in hits),
        "urls": len(results),
        "website_candidates": sum(bool(r["website_for"]) for r in results),
        "details": len(details),
        "leads": leads["total"],
        "leads_unplanned": leads["status"].get("new", 0),
        "leads_unfinished": sum(leads["status"].get(s, 0) for s in ("pending", "partial")),
        "terms_unchecked": len(unchecked),
        "terms_empty": len(empty_terms),
        "details_missing": len(missing),
        "details_isolated": len(isolated),
        "hosts": len(hosts),
        "merged": len(hits) - len(results),
        "same_headline": sum(bool(x["same_title_as"]) for x in results),
        "multi_source": sum(len(set(x["sources"]) - {"page", "pdf"}) > 1 for x in results),
        "excerpts": sum(bool(h.get("quote")) for h in hits),
        "sources_with_hits": sum(v["hits"] > 0 for v in stats.values()),
        "sources": len(stats),
        "tasks": len(rows),
        "ok": statuses["ok"],
        "empty": statuses["empty"],
        "errors": statuses["error"],
        "skipped": statuses["skipped"],
        "cached": sum(bool(x.get("cached")) for x in rows),
        "unresolved": len(partial),
        "capped": len(limits),
        "dropped": dropped,
        "omitted": omitted,
        "extra_retained": sum(x.get("extra", 0) for x in rows),
        "imported": sum(h["category"] == "external" for h in hits),
    }
    audit = {
        **metadata,
        **({"publisher_checks": publishers} if publishers else {}),
        **({"collection": collection} if collection else {}),
        **({"date_search": date_search} if date_search else {}),
        "counts": counts,
        "focus": focus,
        "corroboration": corroboration.summarize(results, hits),
        "details": details,
        "leads": leads,
        "term_coverage": coverage,
        "detail_overflow": detail_overflow,
        "source_stats": stats,
        "category_hits": dict(categories),
        "hosts": dict(hosts.most_common()),
        "time_matches": dict(Counter(x["time_match"] for x in results)),
        "match_types": dict(Counter(x["match_type"] for x in results)),
        "warnings": dict(warnings),
        "gaps": gaps,
        "pending_web_queries": unserved,
        "weak_web_queries": weak_web,
        "capped_jobs": limits,
        "unresolved_jobs": [x["key"] for x in partial],
        "boundary": "Counts describe this run. Total web recall is unknown. Search results, extracts and repeated URLs are leads, not proof.",
    }
    for key, value in (("semantic", vector), ("routing", routing.summarize(rows, hits))):
        if value:
            audit[key] = value
        else:
            audit.pop(key, None)
    adaptive = summarize_adaptive(rows, hits)
    if adaptive:
        audit["adaptive_search"] = adaptive
    else:
        audit.pop("adaptive_search", None)
    if pdfs:
        audit["pdf_coverage"] = pdfs
    else:
        audit.pop("pdf_coverage", None)
    if sitemaps:
        audit["sitemap_coverage"] = sitemaps
    else:
        audit.pop("sitemap_coverage", None)
    if feeds or headlines or sitemaps:
        audit["publisher_coverage"] = publisher_coverage(hits, results, maps=bool(sitemaps))
    else:
        audit.pop("publisher_coverage", None)
    if headlines:
        audit["headline_coverage"] = headlines
    else:
        audit.pop("headline_coverage", None)
    if feeds:
        audit["feed_coverage"] = feeds
    else:
        audit.pop("feed_coverage", None)
    if not date_search:
        audit.pop("date_search", None)
    doc = Research(audit, hits, results)
    refresh_publisher_history(doc)
    return doc


def analyze(run: Run) -> Research:
    summary = []
    for row in run.rows:
        data = {k: v for k, v in row.items() if k not in ("items", "identity")}
        summary.append({**data, "count": len(row["items"])})
    metadata = {
        "version": VERSION,
        "settings": asdict(run.settings),
        "started": run.started,
        "finished": run.finished,
        "attempts": run.attempts,
        "terms": [asdict(q) for q in run.terms],
        "followups": [asdict(q) for q in run.followups],
        "jobs": summary,
    }
    return assemble(run.settings, metadata, observations(run))
