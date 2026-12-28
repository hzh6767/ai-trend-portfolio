#!/usr/bin/env python3
"""Exercise multi-page mention and context recovery on generated transcripts, offline."""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from wide_web_search.demo import demo  # noqa: E402
from wide_web_search.pdf_index import items_page  # noqa: E402
from wide_web_search.pdfs import local_pages  # noqa: E402

URL = "https://paper.test/bulletin.pdf"
SPELLINGS = {
    "HF-27": ("hf-27", "HF‑27", "ＨＦ－２７"),
    "2.50 m": ("2.50 m", "２.５０ ｍ", "2.50m"),
    "2025-07-03": ("2025年7月3日", "2025-07-03", "July 3, 2025"),
    "Düsseldorf": ("Düsseldorf", "DU\u0308SSELDORF", "DÜSSELDORF"),
    "测站": ("测站",),
    "strasse": ("Straße", "STRASSE", "strasse"),
    "office": ("oﬃce", "OFFICE", "Office"),
    "温度": ("温度",),
}
NOISE = ["テスト。", "𠮷", "粉", "ß", "é", "e\u0301", "ﬀ", "q", "x", "＊", "h", " ", "x "]


def generate(seed):
    rng = random.Random(seed)
    terms = rng.sample(list(SPELLINGS), rng.randint(1, len(SPELLINGS)))
    pages, labels, counts = [], {}, Counter()
    for page in range(1, rng.randint(3, 16)):
        parts = []
        if rng.random() > .18:
            for number in range(rng.randint(3, 37)):
                term = rng.choice(terms)
                # Draw the same variant index even for invariant names so
                # adding alternative spellings does not change page layouts.
                variants = SPELLINGS[term]
                spelling = variants[rng.randrange(3) % len(variants)]
                marker = f"[{spelling}] {page}~{number}"
                counts[page, term] += 1
                labels[page, term, counts[page, term]] = marker
                filler = " ".join(rng.choices(NOISE, k=rng.randint(0, 310)))
                parts.append(f" {marker} {filler} ")
        pages.append("".join(parts))
    return ("\f".join(pages)+"\f").encode(), terms, labels, len(pages), pages.count("")


def scores(doc, labels):
    found, contexts = set(), set()
    for hit in doc.hits:
        if hit.get("kind") != "pdf_excerpt":
            continue
        for term, (a, b) in hit["pdf"]["ordinals"].items():
            for index in range(a, b+1):
                key = hit["page"], term, index
                found.add(key)
                marker = labels.get(key)
                if marker and re.search(re.escape(marker)+r"(?![0-9])", hit["quote"]):
                    contexts.add(key)
    return len(found & labels.keys()), len(contexts), len(found - labels.keys())


def evaluate_case(seed):
    data, terms, labels, pages, blanks = generate(seed)
    doc = local_pages(demo(), data, URL, terms=terms, text=True, pages=40)
    first, initial, _ = scores(doc, labels)
    checks = 0
    previous = float("inf")
    while True:
        item = items_page(doc)["items"][0]
        remaining = item.get("missing_occurrences", 0) + item.get("edge_occurrences", 0)
        if not remaining or remaining >= previous:
            break
        previous = remaining
        doc = local_pages(doc, data, URL, text=True, recover=64, pages=40)
        checks += 1
    quoted, contexts, unexpected = scores(doc, labels)
    return {
        "cases": 1, "physical_pages": pages, "blank_pages": blanks, "expected": len(labels),
        "indexed": item.get("matched_occurrences", 0), "initial_mentions": first, "initial_contexts": initial,
        "recovery_passes": checks, "quoted": quoted, "contexts": contexts, "unexpected": unexpected,
        "open_gaps": remaining,
    }


def benchmark(start, cases):
    totals, failed = Counter(), []
    for seed in range(start, start+cases):
        sample = evaluate_case(seed)
        totals.update(sample)
        if (sample["indexed"] != sample["expected"] or sample["unexpected"] or sample["open_gaps"]
                or sample["contexts"] != sample["expected"]):
            failed.append(seed)
    return {**totals, "failed_seeds": failed}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument("--cases", type=int, default=120)
    args = parser.parse_args()
    if args.start < 0 or not 1 <= args.cases <= 1000:
        parser.error("use a non-negative start and 1–1000 cases")
    results = benchmark(args.start, args.cases)
    print(json.dumps(results, indent=2))
    if results["failed_seeds"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
