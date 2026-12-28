# Checking PDF evidence against independent labels

## Try the full exercise offline

Use Python 3.10 or later in the extracted skill. The fictional station logs contain initial readings, a later correction, a page without text and a third link without a checked file. This exercise does not use a network connection, Poppler or OCR.

~~~sh
python scripts/search.py demo --pdfs --out research/pdf-first
python scripts/search.py pdf-items research/pdf-first --needs-context --matched-term HF-27 --json
python scripts/evaluate_pdfs.py research/pdf-first --labels examples/pdf-labels.json --json
python scripts/search.py pdfs research/pdf-first --url https://example.org/daily.pdf --text examples/pdf-daily.txt --recover 8 --out research/pdf-next
python scripts/evaluate_pdfs.py research/pdf-next --labels examples/pdf-labels.json --json
python scripts/search.py verify research/pdf-next
~~~

The first score has 21 exact page and term counts, including three known negatives. Only 15 of 18 labeled contexts appear in the excerpts. The first missing positions are on physical pages 11, 12 and 13. After recovery, the 18 labeled contexts are present. The separate blank page and unopened calibration link still need review.

## Label your own material

1. Pick a set of documents independently of search results. Record the public URL, exact input SHA-256 and physical page count. When using `--text`, hash the submitted transcript including form feeds and any byte-order mark. Keep blank pages in their original positions.
2. Inspect the source pages. For each term and page, list the expected short literal contexts in reading order. Include nearby amounts, units, negation and qualifiers in the labels. An empty array marks a known negative. Omit unreviewed positions entirely.
3. Use one successful check reference per input edition, such as `P1` or `R2/P1`. Follow [the example](../examples/pdf-labels.json). The evaluator verifies the report manifest, checks the URL, digest and page count, then joins checks of that edition. It rejects ambiguous extractions for the same page and term. A second document at a different URL needs its own labels.
4. Keep a separate test set after tuning. Evaluate missed counts and clipped quotations independently. Terms with overlapping meanings are scored individually.

Each labeled page and term pair has an expected count. The evaluator lists unchecked, shortened and textless cases under `unresolved`. A missing text layer never confirms zero occurrences. Each positive context earns one point when an excerpt at the labeled physical page and occurrence number contains the literal context after compatibility normalization and case folding. Choose a unique context whenever possible. Overlapping or repeated excerpts cannot add extra points. The denominator includes all expected contexts, including ones on pages the run never reached. With no positives, `context_recall` is null.

| Output | What to review |
| --- | --- |
| `count_differences` | The indexed occurrence count differs from the label. Check spelling, reading order, the text layer and page selection. |
| `not_indexed` | The labeled ordinal exceeds the recorded count. Check the original PDF and page extraction. |
| `no_excerpt` | The ordinal was counted outside the retained excerpts. Try `--recover` with the same source. |
| `context_missing` | The occurrence has an excerpt, but it lacks the specified phrase. Open the linked page and inspect the full passage. |
| `unscored_checks` | Successful checks of inputs absent from the label file. |

## Reproduce the multilingual stress test

~~~sh
python scripts/benchmark_pdfs.py
python scripts/benchmark_pdfs.py --start 65000 --cases 256
~~~

The generator places known dates, units, names and codes among variable amounts of filler. Examples include `2025年7月3日`, `July 3, 2025`, `２.５０ ｍ`, `HF‑27`, `Straße`, decomposed accents and a typographic ligature. A marker identifies each position independently. Every pass checks up to 40 physical pages. The first keeps at most eight excerpts. Subsequent passes each keep up to 64 more and stop if no progress is possible.

| Python 3.12 run | Physical pages | Blank | Labeled contexts | First pass | Recovery passes | Final |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Seeds 0–119 | 1,058 | 198 | 17,569 | 1,363 | 285 | 17,569 |
| Seeds 65000–65255 | 2,196 | 395 | 35,481 | 2,888 | 576 | 35,481 |

The first range was used during development. The second was run after fixing loss of adjacent values at excerpt edges. Both ranges use the same generator. They test spelling, offsets, pagination and quote recovery on fabricated page text, with no requests or binary conversion. They give no estimate of public web coverage, OCR quality, relevance or factual accuracy.

In a separate local check using Poppler, 32 generated PDFs had 1,087 physical pages, including 281 blank pages. After 104 initial page slices and 41 recovery passes, excerpts retained the 6,924 expected measurement identifiers on the correct pages. File extraction can behave differently on scanned, multi-column or poorly encoded material.

## Public source example

On 28 December 2026 UTC, the [IPCC Sixth Assessment Report page](https://www.ipcc.ch/assessment-report/ar6/) yielded 49 eligible document links. One [factsheet](https://www.ipcc.ch/site/assets/uploads/2022/04/AR6_Factsheet_April_2022.pdf) was checked, starting with page 1 and continuing through page 8. Ten excerpts were retained. The other 48 leads had no checked pages in that run. This was a discovery and pagination check, with no independent labels for the complete site.

The factsheet input SHA-256 was `43112374a4194520b33b1b845d5173ad2a274aa5d19e9e9e3e01923f624d1812`. Public pages and files can change. No third-party pages or PDFs are shipped with the examples.
