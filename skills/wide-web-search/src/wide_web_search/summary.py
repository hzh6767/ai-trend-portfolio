"""Compact machine-readable pages for both CLI clients and MCP tools."""

from __future__ import annotations

from .analysis import Research


def page(doc: Research, limit=10, offset=0, match="") -> dict:
    needle = match.strip().casefold()

    def matches(row):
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
        "same_title_as",
    )
    page_rows = []
    for row in rows[offset : offset + limit]:
        item = {key: row[key] for key in fields}
        item["observations"] = len(row["hits"])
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
        "attempts": a["attempts"],
        "gaps": a["gaps"],
        "pending_web_queries": a["pending_web_queries"],
        "reads": a.get("reads", []),
        "read_scope": a.get("read_scope", {}),
        "boundary": a["boundary"],
        "source_issues": {
            name: s["reasons"] for name, s in a["source_stats"].items() if s["reasons"]
        },
        **page(doc, limit),
    }
