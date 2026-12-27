"""Compact machine-readable pages for both CLI clients and MCP tools."""

from __future__ import annotations

from .analysis import Research
from .model import term_key


def page(doc: Research, limit=10, offset=0, match="", detail="") -> dict:
    needle = match.strip().casefold()
    selected = term_key(detail)
    if selected and not any(term_key(d["text"]) == selected for d in doc.audit["details"]):
        raise ValueError("detail is not in the checklist for this run")

    def matches(row):
        if selected and not any(
            term_key(v) == selected
            for v in [*row.get("detail_matches", []), *row.get("date_review", {})]
        ):
            return False
        if not needle:
            return True
        for index in row["hits"]:
            hit = doc.hits[index - 1]
            if any(
                needle in hit.get(k, "").casefold()
                for k in (
                    "query",
                    "title",
                    "url",
                    "snippet",
                    "publisher",
                    "source",
                    "via",
                    "quote",
                    "locator",
                )
            ):
                return True
        return False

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
        if row.get("detail_matches"):
            item["detail_matches"] = row["detail_matches"]
        for key in ("detail_dates", "date_review"):
            if row.get(key):
                item[key] = row[key]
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
        "terms": a["terms"],
        "term_coverage": a["term_coverage"],
        "details": a["details"],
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
