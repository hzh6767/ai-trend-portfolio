#!/usr/bin/env python3
"""Score labeled article positions and child index links separately, offline."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from wide_web_search.exchange import load  # noqa: E402
from wide_web_search.model import term_key  # noqa: E402


def _positions(value, size):
    if not isinstance(value, list) or any(type(i) is not int or not 1 <= i <= size for i in value):
        raise ValueError("invalid sitemap position")
    if len(set(value)) != len(value):
        raise ValueError("duplicate position")
    return set(value)


def _terms(value, size):
    if not isinstance(value, dict):
        raise ValueError("articles must map position numbers to expected terms")
    expected = {}
    for rank, terms in value.items():
        if not re.fullmatch(r"[1-9][0-9]{0,4}", rank) or int(rank) > size:
            raise ValueError("invalid article position")
        if not isinstance(terms, list) or any(not isinstance(t, str) or not term_key(t) for t in terms):
            raise ValueError("use a list of expected term strings for each position")
        if len(set(map(term_key, terms))) != len(terms):
            raise ValueError("duplicate term at a position")
        expected[int(rank)] = terms
    return expected


def _score(samples):
    entries = sum(log["entries"] for log, _ in samples)
    wanted, rejected, chosen, stored = set(), set(), set(), set()
    missing_terms = []
    term_count = 0
    for log, label in samples:
        ref, size = log["ref"], log["entries"]
        index = log["format"] == "sitemapindex"
        terms = {} if index else _terms(label["articles"], size)
        positive = _positions(label["children"], size) if index else set(terms)
        negative = _positions(label["excluded"], size)
        if not (positive or negative) or positive & negative:
            raise ValueError(f"empty or conflicting labels at {ref}")
        wanted.update((ref, i) for i in positive)
        rejected.update((ref, i) for i in negative)
        items = log["children"] if index else log["items"]
        found = {}
        for item in items:
            pair = ref, item["rank"]
            stored.add(pair)
            if item.get("hit_id") or item["status"] == "child":
                chosen.add(pair)
                found[item["rank"]] = set(map(term_key, item.get("matched", [])))
        for rank, words in terms.items():
            term_count += len(words)
            for word in words:
                if term_key(word) not in found.get(rank, set()):
                    missing_terms.append({"position": f"{ref}#{rank}", "term": word})

    def addresses(pairs):
        return [f"{ref}#{rank}" for ref, rank in sorted(pairs)]

    true, false = wanted & chosen, rejected & chosen
    return {
        "files": len(samples), "entries": entries,
        "eligible": len(wanted), "excluded": len(rejected),
        "unlabeled": entries - len(wanted) - len(rejected),
        "recovered": len(true), "missed": addresses(wanted - chosen),
        "no_saved_position": addresses(wanted - stored),
        "excluded_after_retention": addresses((wanted & stored) - chosen),
        "false_positives": addresses(false),
        "unlabeled_candidates": len(chosen - wanted - rejected),
        "recall": len(true) / len(wanted) if wanted else None,
        "precision": len(true) / (len(true) + len(false)) if true or false else None,
        "expected_terms": term_count, "missing_terms": missing_terms,
        "term_recall": (term_count - len(missing_terms)) / term_count if term_count else None,
    }


def evaluate(doc, labels):
    files = {log["ref"]: log for log in doc.audit.get("sitemaps", [])}
    if not isinstance(labels, dict) or not labels:
        raise ValueError("label at least one sitemap such as M1 or R2/M1")
    groups = {"articles": [], "children": []}
    for ref, label in labels.items():
        log = files.get(ref)
        if not log or log["status"] == "error":
            raise ValueError(f"unknown or unread sitemap {ref}")
        kind = "children" if log["format"] == "sitemapindex" else "articles"
        if (
            not isinstance(label, dict) or set(label) != {"url", "sha256", "entries", kind, "excluded"}
            or type(label["entries"]) is not int
            or any(log[k] != label[k] for k in ("url", "sha256", "entries"))
        ):
            raise ValueError(f"check the URL, file digest, entry count and {kind} labels for {ref}")
        groups[kind].append((log, label))
    return {
        **{key: _score(samples) for key, samples in groups.items()},
        "unscored_files": sorted(files.keys() - labels.keys()),
        "boundary": (
            "Scores describe annotated positions in these files only. A child link counts even "
            "when offline. Article leads do not establish article content or overall web recall."
        ),
    }


def unique_keys(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError(f"repeated label key {name}")
        result[name] = value
    return result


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
    for kind in ("articles", "children"):
        group = stats[kind]
        if group["files"]:
            print(f"{kind} · recovered {group['recovered']}/{group['eligible']} eligible positions · "
                  f"{group['excluded']} exclusions · {group['unlabeled']} unlabeled")
            print("Missed", group["missed"], "· false positives", group["false_positives"])
            if group["expected_terms"]:
                print("Missing terms", group["missing_terms"])
    print("Unscored files", stats["unscored_files"])
    print(stats["boundary"])


if __name__ == "__main__":
    main()
