"""Compact machine-readable pages for both CLI clients and MCP tools."""

from __future__ import annotations

from .analysis import Research
from .mentions import preview_evidence
from .model import term_key


def page(doc: Research, limit=10, offset=0, match="", detail="") -> dict:
    needle = term_key(match)
    selected = term_key(detail)
    if selected and not any(term_key(d["text"]) == selected for d in doc.audit["details"]):
        raise ValueError("detail is not in the checklist for this run")

    def matching_hit(hit):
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
        if selected and not any(
            term_key(v) == selected
            for v in [*row.get("detail_matches", []), *row.get("date_review", {})]
        ):
            return False
        if not needle:
            return True
        return any(matching_hit(doc.hits[index - 1]) for index in row["hits"])

    rows = [row for row in doc.results if matches(row)]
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
        if "batches" in row:
            for key in ("batches", "updated_in", "variants"):
                item[key] = row[key]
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


def summary(doc: Research, limit=10) -> dict:
    a = doc.audit
    return {
        "topic": a["settings"]["topic"],
        "finished": a["finished"],
        "counts": a["counts"],
        **({"collection": a["collection"]} if a.get("collection") else {}),
        "terms": a["terms"],
        "term_coverage": a["term_coverage"],
        "details": a["details"],
        "leads": {k: v for k, v in a["leads"].items() if k != "items"},
        "attempts": a["attempts"],
        "gaps": a["gaps"],
        "pending_web_queries": a["pending_web_queries"],
        "weak_web_queries": a["weak_web_queries"],
        "reads": a.get("reads", []),
        "read_scope": a.get("read_scope", {}),
        "boundary": a["boundary"],
        "source_issues": {
            name: s["reasons"] for name, s in a["source_stats"].items() if s["reasons"]
        },
        **page(doc, limit),
    }
