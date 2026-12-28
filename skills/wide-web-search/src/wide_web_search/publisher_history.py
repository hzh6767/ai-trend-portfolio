"""Validate local passage references and summarize all recorded publisher passes."""

from __future__ import annotations

from collections import defaultdict

from .details import phrase
from .link_reads import read_key
from .model import term_key


def pdf_checks(checks, receipts, hits):
    """Keep one shortcut per term and physical page, across all OCR readings."""
    if not receipts:
        return
    matched = defaultdict(set)
    references = defaultdict(dict)
    for row in receipts:
        for term, pages in row.get("matches", {}).items():
            matched[term_key(term)].update((row["sha256"], page) for page in pages)
    for hit in hits:
        pdf = hit["pdf"]
        page = (pdf["sha256"], hit["page"])
        for term in pdf["terms"]:
            key = term_key(term)
            if page not in matched[key]:
                raise ValueError("PDF passage without a corresponding publisher match")
            # Prefer a text layer over OCR if both cover the same term.
            older = references[key].get(page)
            if older and (not older.get("ocr") or pdf.get("ocr")):
                continue
            references[key][page] = {
                "result_id": hit["result_id"], "hit_id": hit["id"], "page": hit["page"],
                **({"ocr": True} if pdf.get("ocr") else {}),
            }
    for check in checks:
        key = term_key(check["term"])
        check["pdf"] = {
            "matched_pages": len(matched[key]), "quoted_pages": len(references[key]),
            "excerpts": list(references[key].values()),
        }


def _pdf_pages(doc, check, scope):
    pdf = check["pdf"]
    pages = set()
    for ref in pdf["excerpts"]:
        index = ref["hit_id"]
        if type(index) is not int or not 1 <= index <= len(doc.hits):
            raise ValueError("missing publisher PDF passage")
        hit = doc.hits[index - 1]
        detail = hit.get("pdf", {})
        if (
            hit["kind"] != "pdf_excerpt" or detail.get("method") != "publisher"
            or hit["result_id"] != ref["result_id"] or hit["page"] != ref["page"]
            or bool(detail.get("ocr")) != ref.get("ocr", False)
            or (scope and hit["batch"] not in scope)
            or term_key(check["term"]) not in {term_key(t) for t in detail["terms"]}
        ):
            raise ValueError("inconsistent publisher PDF passage")
        pages.add((detail["sha256"], hit["page"]))
    if not len(pages) == len(pdf["excerpts"]) == pdf["quoted_pages"] <= pdf["matched_pages"]:
        raise ValueError("invalid publisher PDF page counts")
    return pages


def _check_passages(doc):
    """A passage shortcut must still identify that term in its own saved page."""
    available = {b["id"] for b in doc.audit.get("batches", [])}
    for visit in doc.audit.get("explorations", []):
        scope = set(visit.get("batches", []))
        if not scope.issubset(available) or bool(scope) != bool(available):
            raise ValueError("invalid publisher pass origin")
        if [r["term"] for r in visit["term_checks"]] != visit["terms"]:
            raise ValueError("invalid publisher pass terms")
        for row in visit["term_checks"]:
            references = row["excerpts"]
            if len({item["result_id"] for item in references}) != len(references) or (
                len(references) != row["with_excerpt"]
                or row["with_excerpt"] + row["outside_excerpts"] != row["in_text"]
                or row["targeted"] + row["unopened"] != row["leads"]
            ):
                raise ValueError("invalid publisher pass counts")
            pattern = phrase(row["term"])
            for item in references:
                index = item["hit_id"]
                if type(index) is not int or not 1 <= index <= len(doc.hits):
                    raise ValueError("missing publisher passage")
                hit = doc.hits[index - 1]
                if (
                    hit["result_id"] != item["result_id"] or hit["kind"] != "page_excerpt"
                    or (scope and hit["batch"] not in scope)
                    or not pattern.search(term_key(hit["quote"]))
                ):
                    raise ValueError("inconsistent publisher passage")


def refresh(doc):
    """Count a request path once per term even if several passes kept it."""
    log = doc.audit.get("explorations")
    if not log:
        doc.audit.pop("exploration_coverage", None)
        return
    _check_passages(doc)
    totals = {}
    pages = defaultdict(set)
    all_pages = set()
    pdf_pages = defaultdict(set)
    for number, visit in enumerate(log, 1):
        for check in visit["term_checks"]:
            key = term_key(check["term"])
            term = totals.setdefault(key, {
                "term": check["term"], "passes": 0, "lead_passes": 0,
                "text_passes": 0, "excerpt_passes": [], "quoted_pages": 0,
            })
            term["passes"] += 1
            term["lead_passes"] += int(bool(check["leads"]))
            term["text_passes"] += int(bool(check["in_text"]))
            if "pdf" in check:
                seen = _pdf_pages(doc, check, set(visit.get("batches", [])))
                pdf = term.setdefault("pdf", {"quoted_pages": 0, "excerpt_passes": []})
                if seen:
                    pdf_pages[key].update(seen)
                    pdf["quoted_pages"] = len(pdf_pages[key])
                    pdf["excerpt_passes"].append(number)
                    pdf.setdefault("first_excerpt", {"pass": number, **check["pdf"]["excerpts"][0]})
            if not check["excerpts"]:
                continue
            term["excerpt_passes"].append(number)
            for ref in check["excerpts"]:
                path = read_key(doc.hits[ref["hit_id"] - 1]["url"])
                if not path:
                    raise ValueError("invalid publisher passage URL")
                pages[key].add(path)
                all_pages.add(path)
            term["quoted_pages"] = len(pages[key])
            term.setdefault("first_excerpt", {"pass": number, **check["excerpts"][0]})
    doc.audit["exploration_coverage"] = {
        "passes": len(log), "terms": list(totals.values()),
        "with_excerpts": len(pages), "without_excerpts": len(totals) - len(pages),
        "quoted_pages": len(all_pages),
    }
    if any("pdf" in term for term in totals.values()):
        quoted = len(pages.keys() | pdf_pages.keys())
        doc.audit["exploration_coverage"].update(
            quoted_pdf_pages=len(set().union(*pdf_pages.values())),
            with_any_excerpt=quoted, without_any_excerpt=len(totals) - quoted,
        )
