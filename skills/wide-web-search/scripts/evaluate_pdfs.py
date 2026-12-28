#!/usr/bin/env python3
"""Score labeled PDF page counts independently from saved, context-bearing quotations."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from wide_web_search.exchange import load  # noqa: E402
from wide_web_search.model import term_key  # noqa: E402
from wide_web_search.pdf_occurrences import occurrence_coverage  # noqa: E402


def unique_keys(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError(f"repeated label key {name}")
        result[name] = value
    return result


def _targets(terms, pages):
    if not isinstance(terms, dict) or not terms:
        raise ValueError("expected one or more labeled terms")
    names = set()
    for term, positions in terms.items():
        key = term_key(term)
        if not key or key in names or len(term) > 120:
            raise ValueError("invalid or duplicate labeled term")
        names.add(key)
        if not isinstance(positions, dict) or not positions:
            raise ValueError("terms must map physical pages to lists of expected contexts")
        for page, contexts in positions.items():
            if not re.fullmatch(r"[1-9][0-9]{0,5}", page) or int(page) > pages:
                raise ValueError("invalid physical page label")
            if not isinstance(contexts, list) or any(
                not isinstance(value, str) or not term_key(value) or len(value) > 300 for value in contexts
            ):
                raise ValueError("supply a list of literal contexts, each 1–300 characters")
            yield term, key, int(page), contexts


def _edition(doc, logs, ref, label):
    fields = {"url", "sha256", "pages", "terms"}
    if set(label) != fields or type(label["pages"]) is not int:
        raise ValueError("each label needs url, sha256, pages and terms")
    if ref not in logs or any(label[k] != logs[ref][k] for k in fields - {"terms"}):
        raise ValueError(f"unknown PDF check or different input at {ref}")
    selected = [
        row for row in logs.values()
        if row["url"] == label["url"] and row["sha256"] == label["sha256"]
    ]
    counts, evidence = {}, defaultdict(list)
    for row in occurrence_coverage(selected):
        pair = term_key(row["term"]), row["page"]
        if pair in counts:
            raise ValueError(f"ambiguous text extraction at {ref}, page {row['page']}")
        counts[pair] = row["total"]
    for log in selected:
        for index in log["hit_ids"]:
            hit = doc.hits[index-1]
            for name, (a, b) in hit["pdf"].get("ordinals", {}).items():
                key = term_key(name), hit["page"]
                evidence[key].append((a, b, term_key(hit["quote"]), index))
    return selected, counts, evidence


def _check(logs, key, page):
    # A targeted recovery does not search the intervening pages.
    statuses = set()
    for row in logs:
        if "recovery_limit" in row or "occurrences" not in row:
            continue
        if not row["first_page"] <= page <= row["last_page"] or key not in map(term_key, row["terms"]):
            continue
        if page in row["blank_pages"]:
            statuses.add("no_text")
        elif page in row["shortened_pages"]:
            statuses.add("shortened")
        else:
            statuses.add("checked")
    return next((x for x in ("checked", "shortened", "no_text") if x in statuses), "unchecked")


def evaluate(doc, labels):
    if not isinstance(labels, dict) or not labels:
        raise ValueError("supply at least one labeled PDF check")
    logs = {row["ref"]: row for row in doc.audit.get("pdf_reads", []) if row["status"] != "error"}
    used = set()
    mismatches, unknown, missing = [], [], []
    pairs = matched = expected = retained = negatives = 0
    for ref, label in labels.items():
        selected, counts, evidence = _edition(doc, logs, ref, label)
        if ref in used:
            raise ValueError("supply only one label per PDF input edition")
        used.update(log["ref"] for log in selected)
        for name, key, page, contexts in _targets(label["terms"], label["pages"]):
            pairs += 1
            expected += len(contexts)
            position = {"ref": ref, "term": name, "page": page}
            actual = counts.get((key, page), 0)
            status = _check(selected, key, page)
            if status != "checked":
                unknown.append({**position, "reason": status})
            elif actual == len(contexts):
                matched += 1
                negatives += not contexts
            else:
                mismatches.append({**position, "expected": len(contexts), "observed": actual})
            for ordinal, anchor in enumerate(contexts, 1):
                candidates = [
                    (text, hit) for a, b, text, hit in evidence[key, page] if a <= ordinal <= b
                ]
                if any(term_key(anchor) in text for text, _ in candidates):
                    retained += 1
                else:
                    reason = "context_missing" if candidates else "no_excerpt" if actual >= ordinal else "not_indexed"
                    missing.append({**position, "ordinal": ordinal, "reason": reason,
                                    "hit_ids": [hit for _, hit in candidates]})
    return {
        "editions": len(labels), "labeled_page_terms": pairs, "exact_counts": matched,
        "confirmed_zero_counts": negatives, "count_differences": mismatches, "unresolved": unknown,
        "expected_contexts": expected, "retained_contexts": retained,
        "context_recall": retained / expected if expected else None, "missing": missing,
        "unscored_checks": [ref for ref in logs if ref not in used],
        "boundary": "Only labeled term positions in the specified inputs are scored. No claim about the web.",
    }


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        doc = load(args.report, require_manifest=True)
        labels = json.loads(args.labels.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_keys)
        stats = evaluate(doc, labels)
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as error:
        parser.error(str(error))
    if args.json:
        print(json.dumps(stats, ensure_ascii=False, indent=2))
        return
    print(f"Exact counts · {stats['exact_counts']}/{stats['labeled_page_terms']} page and term pairs")
    print(f"Saved contexts · {stats['retained_contexts']}/{stats['expected_contexts']}")
    for key in ("count_differences", "unresolved", "missing", "unscored_checks"):
        if stats[key]:
            print(key, stats[key])
    print(stats["boundary"])


if __name__ == "__main__":
    main()
