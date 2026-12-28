"""Compare publisher feeds with the same report's non-feed observations offline."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from wide_web_search.batches import evidence  # noqa: E402
from wide_web_search.exchange import load  # noqa: E402
from wide_web_search.urls import canonical  # noqa: E402


def measure(doc, labels=None):
    """Count distinct URLs, examined positions and labeled examples."""
    logs = doc.audit.get("feeds", [])
    if not logs and not doc.audit.get("publisher_checks"):
        raise ValueError("choose a report containing publisher checks or feeds")
    baseline = defaultdict(set)
    seen, changed, direct, excerpts = set(), set(), set(), set()
    entries, sources = {}, {}
    for h in doc.hits:
        if h["kind"] != "feed_entry":
            baseline[canonical(h["url"])].add(evidence(h))
    for log in logs:
        sources[log["ref"]] = log.get("sha256")
        for item in log["items"]:
            ref = f"{log['ref']}#{item['rank']}"
            entries[ref] = item
            for hid in item["hit_ids"]:
                h = doc.hits[hid - 1]
                url = canonical(h["url"])
                seen.add(url)
                if item["matched"]:
                    direct.add(url)
                    if h["snippet"]:
                        excerpts.add(url)
                if url in baseline and evidence(h) not in baseline[url]:
                    changed.add(url)
    if len(seen | baseline.keys()) != len(doc.results):
        raise ValueError("inconsistent URL totals")
    added = seen - baseline.keys()
    matched = {ref for ref, item in entries.items() if item["matched"]}
    kept = {ref for ref, item in entries.items() if item["hit_ids"]}
    expected = doc.audit.get("feed_coverage")
    totals = {
        "inputs": len(logs),
        "examined": len(entries),
        "term_matches": len(matched),
        "kept": len(kept),
        "unretained_matches": len(matched - kept),
        "urls": len(seen),
        "additional_urls": len(added),
        "updated_urls": len(changed),
    }
    if expected and any(expected[k] != v for k, v in totals.items()):
        raise ValueError("inconsistent feed totals")
    states = Counter(item["status"] for item in entries.values())
    observed = {
        **totals,
        "publisher_checks": dict(Counter(p["status"] for p in doc.audit.get("publisher_checks", []))),
        "feed_status": dict(Counter(log["status"] for log in logs)),
        "entry_status": dict(states),
        "baseline_urls": len(baseline),
        "combined_urls": len(doc.results),
        "additional_with_term_match": len(added & direct),
        "additional_with_term_match_and_snippet": len(added & excerpts),
        "additional_without_term_match": len(added - direct),
        "related_only": states["related_only"],
        "partial_text": sum(bool(item.get("partial_text")) for item in entries.values()),
        "unread_content": sum(bool(item.get("unread_content")) for item in entries.values()),
        "withheld_redirects": sum(bool(item.get("withheld")) for item in entries.values()),
        "unexamined": sum(log.get("remaining", 0) for log in logs),
        "more_pages": sum(bool(log.get("has_more")) for log in logs),
        "source_digests": sources,
        "boundary": (
            "Counts describe saved snapshots. A term match is not a verified fact. "
            "Label scores cover the labeled positions only and do not measure whole-web recall."
        ),
    }
    if labels is not None:
        observed["labels"] = score(labels, entries, sources, matched, kept)
    return observed


def score(labels, entries, sources, matched, kept):
    """Judge matching separately from retention. Unlabeled positions are never negatives."""
    if not isinstance(labels, dict) or set(labels) - {"relevant", "irrelevant", "sha256"}:
        raise ValueError("expected a label object with relevant, irrelevant and optional sha256")
    groups = []
    for key in ("relevant", "irrelevant"):
        values = labels.get(key, [])
        if not isinstance(values, list) or not all(isinstance(x, str) and x in entries for x in values):
            raise ValueError(f"{key} must list examined positions such as F1#1 or R2/F1#4")
        if len(set(values)) != len(values):
            raise ValueError("repeated position in labels")
        groups.append(set(values))
    yes, no = groups
    if not yes and not no:
        raise ValueError("supply at least one labeled entry")
    if yes & no:
        raise ValueError("a position has conflicting labels")
    if "sha256" in labels:
        pinned = labels["sha256"]
        if (not isinstance(pinned, dict) or any(
            not digest or sources.get(ref) != digest for ref, digest in pinned.items()
        ) or any(ref.split("#")[0] not in pinned for ref in yes | no)):
            raise ValueError("label digests must match every labeled feed")

    def counts(found):
        recovered = yes & found
        extra = no & found
        return {
            "recovered": len(recovered),
            "missed": sorted(yes - found),
            "false_positives": sorted(extra),
            "recall": len(recovered) / len(yes) if yes else None,
            "precision": len(recovered) / (len(recovered) + len(extra)) if recovered or extra else None,
        }

    return {
        "relevant": len(yes), "irrelevant": len(no), "unlabeled": len(entries) - len(yes | no),
        "digest_checked": "sha256" in labels,
        "term_match": counts(matched),
        "retained": counts(kept),
    }


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--labels", type=Path, help="Optional JSON relevance labels for feed positions")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        labels = json.loads(args.labels.read_text(encoding="utf-8-sig")) if args.labels else None
        if args.labels and labels is None:
            raise ValueError("empty label file")
        data = measure(load(args.report, require_manifest=True), labels)
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as error:
        parser.error(str(error))
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    print(f"Checked {data['examined']} · Matched {data['term_matches']} · Kept {data['kept']}")
    print(f"URLs {data['baseline_urls']} → {data['combined_urls']} · "
          f"Additional URLs {data['additional_urls']} · Changed records at {data['updated_urls']} known URLs")
    print(f"New URLs with direct matches {data['additional_with_term_match']} · "
          f"Kept matches with snippets on new URLs {data['additional_with_term_match_and_snippet']}")
    print(f"Unretained matches {data['unretained_matches']} · Related only {data['related_only']} · "
          f"Withheld redirects {data['withheld_redirects']} · Partial text {data['partial_text']}")
    if "labels" in data:
        scores = data["labels"]
        for field in ("term_match", "retained"):
            s = scores[field]
            print(f"{field} · recovered {s['recovered']}/{scores['relevant']} · "
                  f"missed {s['missed']} · false positives {s['false_positives']}")
    print(data["boundary"])


if __name__ == "__main__":
    main()
