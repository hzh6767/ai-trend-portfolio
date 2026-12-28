#!/usr/bin/env python3
"""Compare retained publisher candidates with positions annotated on fixed source pages."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from wide_web_search.exchange import load  # noqa: E402


def evaluate(doc, labels):
    pages = {log["ref"]: log for log in doc.audit.get("headlines", [])}
    if not isinstance(labels, dict) or not labels:
        raise ValueError("label at least one list page such as H1 or R2/H1")
    eligible, excluded, retained, saved = set(), set(), set(), set()
    anchors, omitted = 0, 0
    for ref, annotation in labels.items():
        page = pages.get(ref)
        if not page or not page.get("sha256") or page["status"] == "error":
            raise ValueError(f"unknown or unread list page {ref}")
        if not isinstance(annotation, dict) or set(annotation) != {
            "url", "sha256", "anchors", "eligible", "excluded",
        }:
            raise ValueError("each page needs url, sha256, anchors, eligible and excluded")
        if page["url"] != annotation["url"] or page["sha256"] != annotation["sha256"]:
            raise ValueError(f"page URL or snapshot digest changed for {ref}")
        size = annotation["anchors"]
        if type(size) is not int or size != page["anchors"]:
            raise ValueError(f"anchor count changed for {ref}")
        anchors += size
        omitted += page["remaining"]
        for field, target in (("eligible", eligible), ("excluded", excluded)):
            ranks = annotation[field]
            if not isinstance(ranks, list) or any(type(n) is not int or not 1 <= n <= size for n in ranks):
                raise ValueError(f"invalid link position for {ref}")
            if len(set(ranks)) != len(ranks):
                raise ValueError(f"repeated link position for {ref}")
            target.update((ref, n) for n in ranks)
        if not annotation["eligible"] and not annotation["excluded"]:
            raise ValueError(f"no labels for {ref}")
        for item in page["items"]:
            position = (ref, item["rank"])
            saved.add(position)
            if item.get("hit_id"):
                retained.add(position)
    if eligible & excluded:
        raise ValueError("conflicting labels at a link position")

    def addresses(series):
        return [f"{ref}#{n}" for ref, n in sorted(series)]

    true, false = eligible & retained, excluded & retained
    return {
        "pages": len(labels), "anchors": anchors, "eligible": len(eligible), "excluded": len(excluded),
        "unlabeled": anchors - len(eligible) - len(excluded), "omitted_matches": omitted,
        "recovered": len(true), "missed": addresses(eligible - retained),
        "no_saved_label": addresses(eligible - saved),
        "label_only": addresses((eligible & saved) - retained),
        "false_positives": addresses(false),
        "unlabeled_candidates": len(retained - eligible - excluded),
        "recall": len(true) / len(eligible) if eligible else None,
        "precision": len(true) / (len(true) + len(false)) if true or false else None,
        "boundary": (
            "Scores cover annotated link positions on the supplied page snapshots only. "
            "Repeated destinations count at each position. Web recall is unknown."
        ),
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
        stats = evaluate(doc, json.loads(args.labels.read_text(encoding="utf-8-sig")))
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as error:
        parser.error(str(error))
    if args.json:
        print(json.dumps(stats, ensure_ascii=False, indent=2))
        return
    print(f"Recovered {stats['recovered']}/{stats['eligible']} eligible positions · "
          f"Excluded {stats['excluded']} · Unlabeled {stats['unlabeled']}")
    print(f"No saved label {stats['no_saved_label']} · Label only {stats['label_only']}")
    print(f"False positives {stats['false_positives']} · Unlabeled candidates {stats['unlabeled_candidates']}")
    print(stats["boundary"])


if __name__ == "__main__":
    main()
