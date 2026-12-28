# Evaluating sitemap coverage

## Offline example

In the extracted skill, use Python 3.10 or later.

~~~sh
python scripts/search.py demo --sitemaps --out research/map-test
python scripts/evaluate_sitemaps.py research/map-test --labels examples/sitemap-labels.json --json
~~~

The example scores two fictional XML files. Six of ten article positions are eligible, and one of two child positions belongs to the publisher. Four article exclusions and one child exclusion should stay outside the candidates. The separate gzip text fixture `M3` is intentionally unscored. The report includes it in `unscored_files`.

## Prepare your own labels

1. Choose a representative set of snapshots and define the intended terms, date range, publishers and article rules before looking at results. Use separate development and held-out samples.
2. Inspect the original UTF-8 files. For each snapshot record its exact HTTPS URL, SHA-256 of its original bytes and number of entries. Use the report's file key, such as `M1` or `R2/M1`. A mismatch stops the evaluation. For gzip use the compressed bytes.
3. Count XML records or nonblank text lines from one. Follow [the label file](../examples/sitemap-labels.json). For article files, `articles` maps position numbers to expected search terms. Use an empty array to score only whether a position was indexed. For an index, `children` lists the desired child positions. In either case `excluded` lists known negatives. Leave ambiguous cases unlabeled.
4. Supply the snapshot to `sitemaps RUN --snapshot URL FILE --term TERM --out NEW`. Repeat `--term` for additional expressions. Run the evaluator on the new directory. If several snapshots are scored together, supply each one explicitly.

The evaluator reports article and child results separately. Each position counts once, including repeated destinations. A retained child can count without being visited. A retained article must have entered the result index to count. `no_saved_position` separates missing positions from `excluded_after_retention`. Use `missing_terms` to catch a missing keyword even when a different keyword recovered the same position. Recall is the fraction of labeled positives recovered. Precision is the fraction of labeled retrieved positions that were positive. Term recall counts expected position and term pairs. Undefined ratios are `null`. Unlabeled candidates and unscored files remain visible.

## File limits and the meaning of a miss

The CLI accepts 1–8 explicit inputs per call. A live `--host` checks robots declarations on that exact host. `--url` selects a public HTTPS file. A local `--snapshot` cannot initiate downloads. The file budget (default four, maximum twelve) counts indexes and child files. Use `sitemap-items RUN --queue` to review unvisited online files. Continue with `sitemaps RUN --host HOST --resume --out NEW`. The queue keeps the original terms, deduplicates by URL and term sequence, rotates hosts and observes stops. A failed file is recorded as an attempt.

The parser accepts UTF-8 XML, text and gzip, with 12 MiB limits before and after decompression, up to 50,000 entries, 500,000 XML elements and depth 24 per file. Each declaration list or index can retain up to 2,000 positions. Each regular sitemap saves up to 500 matches by default. The product of `--max-files` and `--max-matches` cannot exceed 20,000. Review `remaining`, `unindexed_urls` and `term_counts` before interpreting small or empty results. Original bytes, budgets, distinct URLs, repeated links and missing labels all affect a score.

## Public sample on 2026-12-28 UTC

The [NASA Science index](https://science.nasa.gov/wp-sitemap.xml) had 78 child positions at the time of inspection. The development sample covered six files. For each location, an independent check decoded the URL path once, lowercased it, split it into sequences of ASCII letters and digits, and tested contiguous whole tokens against these nine phrases.

`lunar eclipse` · `artemis` · `moon` · `eclipse` · `mars` · `space telescope` · `mars rover` · `lunar` · `perseverance`

| Index position | File suffix after `wp-sitemap-posts-` | URLs | Matching positions | Position and term pairs |
| ---: | --- | ---: | ---: | ---: |
| 1 | `post-1.xml` | 2,000 | 95 | 99 |
| 33 | `post-33.xml` | 492 | 39 | 41 |
| 34 | `page-1.xml` | 6 | 1 | 1 |
| 60 | `mission-1.xml` | 2,000 | 221 | 235 |
| 62 | `feature-1.xml` | 3 | 2 | 3 |
| 64 | `event-1.xml` | 6 | 0 | 0 |
| Total | Six files | 4,507 | 358 | 379 |

All 358 labeled positions and 379 expected pairs were recovered. The other 4,149 positions yielded no indexed matches. A separate check of `STS-109`, `Voyager-1` and `Voyager-2` found one, five and three positions respectively. The path matcher keeps internal dashes in identifiers, including a mission number surrounded by other hyphenated words. Ambiguous codes still need review.

This check measures a narrow lexical property of these specific files. It cannot score relevance, semantic matches, unseen links, the completeness of any publisher's index or the web. Live files can change. No original public snapshots or articles are bundled.

In a separate live run, a search for `Lunar eclipse` with `月食` as an alias yielded 57 URLs. Two planned Wikidata jobs exceeded the request budget. The index and first two article files added 12 URL paths matching `eclipse`, including two matching `lunar eclipse`. Both of those two pages contained the phrase in a saved excerpt. The other ten leads and 76 child files remained unchecked. A broad URL match alone cannot substantiate a claim.
