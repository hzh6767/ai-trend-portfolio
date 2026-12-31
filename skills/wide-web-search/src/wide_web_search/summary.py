"""Compact machine-readable pages for both CLI clients and MCP tools."""

from __future__ import annotations

from .analysis import Research
from .batches import provenance, selection
from .focus import FOCUS, SENSES
from .mentions import preview_evidence
from .model import term_key
from .sitemap_index import compact_checks
from .timeline import compact


def page(
    doc: Research, limit=10, offset=0, match="", detail="", *,
    batch="", change="", window="", publication="", window_only=False, window_change="",
    feed="", feed_change="", headline="", sitemap="", publisher_group="", focus="all", sense="", distinct=False,
) -> dict:
    if focus not in FOCUS or (sense and sense not in SENSES):
        raise ValueError("unknown focus or sense")
    accepts = selection(doc, batch=batch, change=change, window=window,
                        publication=publication, window_only=window_only, window_change=window_change,
                        feed=feed, feed_change=feed_change, headline=headline,
                        sitemap=sitemap, publisher_group=publisher_group)
    filtered = any((batch, change, window, publication, window_only, window_change,
                    feed, feed_change, headline, sitemap, publisher_group))
    needle = term_key(match)
    selected = term_key(detail)
    if selected and not any(term_key(d["text"]) == selected for d in doc.audit["details"]):
        raise ValueError("detail is not in the checklist for this run")

    def matching_hit(hit):
        if not accepts(hit):
            return False
        if selected and not any(
            term_key(key) == selected for key in hit.get("detail_evidence", {})
        ):
            return False
        return not needle or any(
            needle in term_key(hit.get(key, ""))
            for key in (
                "query", "title", "url", "snippet", "publisher",
                "source", "via", "quote", "locator",
            )
        )

    def matches(row):
        label = row.get("focus", {})
        if sense and sense != label.get("sense"):
            return False
        if focus == "recommended":
            if label.get("level") == "other" or label.get("lead_only"):
                return False
        elif focus in ("recovered", "lead_only"):
            if not label.get(focus):
                return False
        elif focus != "all" and focus != label.get("level"):
            return False
        if selected and not any(
            term_key(v) == selected
            for v in [*row.get("detail_matches", []), *row.get("date_review", {})]
        ):
            return False
        if not needle and not filtered:
            return True
        return any(matching_hit(doc.hits[index - 1]) for index in row["hits"])

    rows = [row for row in doc.results if matches(row)]
    if distinct:
        # Filter first so the only relevant copy is never lost.
        representatives = {}
        for row in rows:
            representatives.setdefault(row.get("same_content_as", row["id"]), row)
        rows = list(representatives.values())
    fields = (
        "id",
        "title",
        "url",
        "snippet",
        "sources",
        "published",
        "date_kind",
        "publisher",
        "time_match",
        "match_type",
        "kind",
        "via",
        "website_for",
        "same_title_as",
    )
    page_rows = []
    for row in rows[offset : offset + limit]:
        item = {key: row[key] for key in fields}
        item["observations"] = len(row["hits"])
        if row.get("pdf"):
            item.update(pdf=row["pdf"], page=row["page"])
        for key in ("focus", "metadata_only", "feed", "headline", "sitemap", "publisher_group",
                    "content_group", "same_content_as"):
            if row.get(key):
                item[key] = row[key]
        if "batches" in row:
            for key in ("collection_id", "batches", "updated_in", "variants"):
                item[key] = row[key]
        if filtered:
            matched = [doc.hits[i - 1] for i in row["hits"] if matching_hit(doc.hits[i - 1])]
            item["matching_observations"] = len(matched)
            # The highest-ranked representative may have come from a different batch.
            first = matched[0]
            item["matching_hit"] = {
                **provenance(first), "hit_id": first["id"],
                **({"via": first["via"]} if first.get("via") else {}),
                **{key: first.get(key, "") for key in (
                    "kind", "title", "url", "source", "snippet", "query", "quote", "locator",
                )},
            }
        if row.get("detail_matches"):
            item["detail_matches"] = row["detail_matches"]
        for key in ("detail_dates", "date_review"):
            if row.get(key):
                item[key] = row[key]
        if selected:
            evidence = preview_evidence(doc, row, selected, matching_hit)
            if evidence:
                item["evidence"] = evidence
        page_rows.append(item)
    return {
        "total": len(rows),
        "offset": offset,
        "results": page_rows,
        "next_offset": offset + limit if offset + limit < len(rows) else None,
    }


def diagnostics(a, *, full=False):
    fields = {k: a[k] for k in ("focus", "adaptive_search", "routing", "history") if k in a}
    if a.get("semantic"):
        fields["semantic"] = {k: v for k, v in a["semantic"].items() if k != "scores"}
    if a.get("corroboration"):
        fields["corroboration"] = {
            k: v for k, v in a["corroboration"].items() if full or k != "checks"
        }
    return fields


def summary(doc: Research, limit=10) -> dict:
    a = doc.audit
    return {
        "topic": a["settings"]["topic"],
        "finished": a["finished"],
        "counts": a["counts"],
        **diagnostics(a),
        **({"collection": a["collection"]} if a.get("collection") else {}),
        **({"date_search": compact(a["date_search"])} if a.get("date_search") else {}),
        "terms": a["terms"],
        "term_coverage": a["term_coverage"],
        "details": a["details"],
        "leads": {k: v for k, v in a["leads"].items() if k != "items"},
        "attempts": a["attempts"],
        **({
            "exploration": a["explorations"][-1], "exploration_count": len(a["explorations"]),
            "exploration_coverage": a["exploration_coverage"],
        } if a.get("explorations") else {}),
        "gaps": a["gaps"],
        "pending_web_queries": a["pending_web_queries"],
        "weak_web_queries": a["weak_web_queries"],
        **({"sitemap_checks": compact_checks(a["sitemap_checks"])} if a.get("sitemap_checks") else {}),
        **({"sitemap_coverage": a["sitemap_coverage"]} if a.get("sitemap_coverage") else {}),
        **({"sitemaps": [
            {k: v for k, v in log.items() if k not in ("items", "children")} for log in a["sitemaps"]
        ]} if a.get("sitemaps") else {}),
        **({"publisher_checks": a["publisher_checks"]} if a.get("publisher_checks") else {}),
        **({"publisher_coverage": a["publisher_coverage"]} if a.get("publisher_coverage") else {}),
        **({"headline_coverage": a["headline_coverage"]} if a.get("headline_coverage") else {}),
        **({"headlines": [
            {k: v for k, v in log.items() if k != "items"} for log in a["headlines"]
        ]} if a.get("headlines") else {}),
        **({"feed_coverage": a["feed_coverage"]} if a.get("feed_coverage") else {}),
        **({"feeds": [
            {k: v for k, v in log.items() if k != "items"} for log in a["feeds"]
        ]} if a.get("feeds") else {}),
        **({"pdf_coverage": {k: v for k, v in a["pdf_coverage"].items() if k != "items"}}
           if a.get("pdf_coverage") else {}),
        "reads": a.get("reads", []),
        "read_scope": a.get("read_scope", {}),
        "boundary": a["boundary"],
        "source_issues": {
            name: s["reasons"] for name, s in a["source_stats"].items() if s["reasons"]
        },
        **page(doc, limit),
    }
