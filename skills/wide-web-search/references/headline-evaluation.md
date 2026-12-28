# Evaluating publisher links

## Reproduce the offline example

Run these commands from an extracted skill with Python 3.10 or newer. The example uses fictional publishers.

~~~sh
python scripts/search.py demo --headlines --out research/list-test
python scripts/evaluate_headlines.py research/list-test --labels examples/headline-labels.json --json
~~~

The two snapshots contain eleven link positions. Four positions link to three eligible destinations. One destination appears on both pages. All four positions should be recovered and none of the seven exclusions should appear as a candidate. Only one URL was absent from both the earlier search and the supplied feeds.

## Label a separate sample

1. Save a public page you have permission to use. Record the exact base URL and the SHA-256 digest of the file you will inspect.
2. Decide which kinds of links belong in the answer. Inspect the original HTML independently of the results. Count `<a href>` positions starting at one, including hidden and unlabeled ones. Record the total as `anchors`.
3. Run `headlines RUN --snapshot PAGE_URL FILE --term TERM --out NEW`. Check the snapshot's report reference, such as `H1` or `R2/H1`. Make a copy of [the example labels](../examples/headline-labels.json) and use the correct key for each annotated page.
4. Put desired destination positions in `eligible` and known exclusions in `excluded`. Use whole numbers. Leave ambiguous or unreviewed positions out of both lists. Check held-out pages separately when tuning rules.
5. Run `scripts/evaluate_headlines.py` as above on the new report. A page URL, digest or anchor count mismatch stops the evaluation. Review `missed`, `false_positives`, `unlabeled_candidates` and `omitted_matches`. Inspect any affected source before adjusting search terms.

`no_saved_label` includes eligible positions with no retained matching label. A hidden, unmatched, restricted or truncated position can cause this. `label_only` identifies a saved match that was excluded from indexed destinations. Recall divides recovered eligible positions by all labeled eligible positions. Precision divides those recovered by the sum of recovered and falsely included labeled positions. Undefined ratios are `null`.

## Six public pages inspected on 2026-12-28 UTC

This development check used static homepage snapshots. A second HTML parser counted all 2,064 original anchor positions. Its visible and hidden text matches were reviewed against the stored HTML. The snapshots and full articles are excluded from the distribution. Live pages can change.

| Page | Terms | Anchor positions | Checked labels | Matches retained | Indexed candidates |
| --- | --- | ---: | ---: | ---: | ---: |
| [Gov.cn](https://www.gov.cn/) | 消费, 就业, 养老 | 184 | 160 | 5 | 4 |
| [Xinhua](https://www.news.cn/) | 铁路, 航天, 人工智能, 气象 | 685 | 607 | 9 | 5 |
| [JAXA Japan](https://www.jaxa.jp/) | 衛星, 探査, ロケット | 280 | 278 | 20 | 1 |
| [NASA](https://www.nasa.gov/) | Moon, lunar | 284 | 80 | 4 | 2 |
| [JAXA Global](https://global.jaxa.jp/) | Moon, lunar | 198 | 171 | 3 | 1 |
| [Rust Blog](https://blog.rust-lang.org/) | Cargo | 433 | 433 | 13 | 13 |
| Total | | 2,064 | 1,729 | 54 | 26 |

Only 59 positions were annotated. These included five links in hidden menus and 54 saved matches. The other 2,005 positions are unscored. The same sample informed a rule change for desktop submenus. These figures are a regression check and cannot predict performance on other pages.

- **Page structure.** The tool retained all 26 annotated same-host candidate positions, corresponding to 24 distinct URLs. None of the 33 marked exclusions entered the result index.
- **Narrower subject relevance.** With two incidental uses excluded, the tool retained 24 of 24 desired positions and also retained two of 35 exclusions. One Chinese headline used 气象 in a figurative sense. A Rust post mentioned `cargo-clippy` while discussing Clippy. Precision on this labeled subset was 24/26, or 92.3%. A literal term match needs contextual review.

## One lunar research example

An earlier report had 710 distinct URLs. The [feed check](feed-evaluation.md) contributed two URLs. The NASA and JAXA homepage snapshots returned three same-host candidate URLs for `Moon`, `lunar` and `月面`. Two appeared in those feeds as well. The combined report therefore had 713 URLs. One additional NASA item would have been absent from the feed-only supplement.

An explicit reading of the three candidate pages saved eight passages. Each page had at least one selected term in a saved passage. This check measures saved text and URL overlap. It cannot establish the correctness of a statement or completeness of a web search.
