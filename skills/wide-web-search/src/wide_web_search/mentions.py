"""Find the precise observations behind a detail, including terms added after a run."""

from __future__ import annotations

from .analysis import Research
from .batches import provenance, selection
from .details import content_fields, locate, phrase
from .model import clean, term_key, unique

OCR_FILTERS = ("any", "only", "exclude")
SCOPES = ("all", "title", "snippet", "quote")
FIELD_ORDER = {"quote": 0, "snippet": 1, "title": 2}


def field_order(field):
    return (field["status"] != "match", FIELD_ORDER[field["field"]])


def describe(hit, field):
    return {
        **field,
        **provenance(hit),
        "text": hit[field["field"]],
        "hit_id": hit["id"],
        "title": hit["title"],
        "source": hit["source"],
        "url": hit["url"],
        **({"locator": hit.get("locator", "")} if field["field"] == "quote" or hit.get("feed") else {}),
    }


def preview_evidence(doc: Research, result: dict, detail: str, accepts):
    """A representative URL's best snippet may omit the detail being inspected."""
    candidates = []
    for index in result["hits"]:
        hit = doc.hits[index - 1]
        if not accepts(hit):
            continue
        for name, fields in hit.get("detail_evidence", {}).items():
            if term_key(name) == detail:
                candidates.extend((hit, field) for field in fields)
    if not candidates:
        return None
    hit, field = min(candidates, key=lambda pair: (
        field_order(pair[1]), bool(pair[0].get("pdf", {}).get("ocr")), pair[0]["id"],
    ))
    return describe(hit, field)


def _term(text):
    if not isinstance(text, str) or len(text) > 120 or not clean(text):
        raise ValueError("use a nonempty search term of at most 120 characters")
    return clean(text)


def mentions(
    doc: Research, term: str, *, also=(), scope="all", dates="all", limit=10, offset=0,
    batch="", change="", window="", publication="", window_only=False, window_change="",
    feed="", feed_change="", publisher_group="", ocr="any",
) -> dict:
    """One row per observation. Co-terms cannot come from other versions of a URL."""
    term = _term(term)
    if ocr not in OCR_FILTERS:
        raise ValueError("unknown OCR evidence filter")
    if not isinstance(also, (tuple, list)) or len(also) > 6:
        raise ValueError("provide up to six additional terms")
    if scope not in SCOPES or dates not in ("all", "exact"):
        raise ValueError("unsupported field or date selection")
    if type(limit) is not int or not 1 <= limit <= 100 or type(offset) is not int or offset < 0:
        raise ValueError("use a nonnegative offset and a limit of 1–100")
    accepts = selection(doc, batch=batch, change=change, window=window,
                        publication=publication, window_only=window_only, window_change=window_change,
                        feed=feed, feed_change=feed_change, publisher_group=publisher_group)
    pattern = phrase(term)
    required = {t: phrase(t) for t in unique(_term(item) for item in also)}
    positions = {row["id"]: row["position"] for row in doc.results}
    exact_urls, review_urls, quoted_urls = set(), set(), set()
    matches = []
    ocr_urls, other_urls = set(), set()
    for hit in doc.hits:
        image = bool(hit.get("pdf", {}).get("ocr"))
        if (ocr == "only" and not image) or (ocr == "exclude" and image) or not accepts(hit):
            continue
        parts = content_fields(hit, scope)
        fields = locate(pattern, parts)
        if dates == "exact":
            fields = [item for item in fields if item["status"] == "match"]
        if not fields:
            continue
        together = {
            name: [field for field, text in parts.items() if check.search(text)]
            for name, check in required.items()
        }
        if not all(together.values()):
            continue
        key = hit["result_id"]
        fields.sort(key=field_order)
        status = fields[0]["status"]
        if status == "match":
            exact_urls.add(key)
            (ocr_urls if image else other_urls).add(key)
        if fields[0]["field"] == "quote" and status == "match":
            quoted_urls.add(key)
        if any(
            item["status"] == "date_review"
            or any(relation != "match" for relation in item.get("dates", {}).values())
            for item in fields
        ):
            review_urls.add(key)
        order = (field_order(fields[0]), image, positions[key], hit["id"])
        matches.append((order, hit, fields, together))

    matches.sort(key=lambda row: row[0])
    rows = []
    for _, hit, fields, together in matches[offset : offset + limit]:
        rows.append({
            "hit_id": hit["id"],
            **provenance(hit),
            "result_id": hit["result_id"],
            "source": hit["source"],
            "kind": hit["kind"],
            "url": hit["url"],
            "title": hit["title"],
            "query": hit["query"],
            "fetched_at": hit["fetched_at"],
            "status": fields[0]["status"],
            "fields": [
                {
                    **field,
                    "text": hit[field["field"]],
                    **({"locator": hit.get("locator", "")} if field["field"] == "quote" or hit.get("feed") else {}),
                }
                for field in fields
            ],
            "also_in": together,
        })
    return {
        "term": term,
        **({"batch": batch} if batch else {}),
        **({"change": change} if change else {}),
        **({"publisher_group": publisher_group} if publisher_group else {}),
        **({"feed": feed} if feed else {}),
        **({"feed_change": feed_change} if feed_change else {}),
        **({"window": window} if window else {}),
        **({"publication": publication} if publication else {}),
        **({"window_only": True} if window_only else {}),
        **({"window_change": window_change} if window_change else {}),
        "scope": scope,
        **({"ocr": ocr} if ocr != "any" else {}),
        **({"ocr_urls": len(ocr_urls), "ocr_only_urls": len(ocr_urls - other_urls)} if ocr_urls else {}),
        "dates": dates,
        "also": list(required),
        "total": len(matches),
        "urls": len(exact_urls | review_urls),
        "matched_urls": len(exact_urls),
        "quoted_urls": len(quoted_urls),
        "review_urls": len(review_urls),
        "offset": offset,
        "next_offset": offset + limit if offset + limit < len(matches) else None,
        "observations": rows,
        "boundary": "Matches are text occurrences. Check context, dates and independence at the source.",
    }
