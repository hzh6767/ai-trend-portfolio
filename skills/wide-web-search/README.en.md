# Wide Web Search

[简体中文](README.md) · [Downloads](references/releases.md) · [Agent skill](SKILL.md) · [MCP](references/integration.md) · [Formats and boundaries](references/formats.md)

Research public information in several languages, preserve every observation that was collected, and see which searches failed, hit their limits or still need follow-up. The CLI, agent skill and stdio MCP server use Python 3.10+ and its standard library. Reading binary PDFs also requires Poppler.

## Start with a local example

Extract [the 1.17.0 skill ZIP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.17.0/downloads/wide-web-search-v1.17.0/wide-web-search-1.17.0.zip) or enter `skills/wide-web-search` in this repository. Run these commands from that directory.

~~~sh
python scripts/search.py demo --out research/demo
python scripts/search.py merge research/demo examples/extra.jsonl --out research/combined
python scripts/search.py diff research/demo research/combined
~~~

The example uses fictional local records. Open `research/combined/report.html` and select **English**. The report can be viewed offline. It only contacts a remote site if you follow a link.

## Search public sources

~~~sh
python scripts/search.py plan "lunar exploration" --alias "月球探测" --site nasa.gov
python scripts/search.py search "lunar exploration" --alias "月球探测" --site nasa.gov --mode deep --out research/moon --json
python scripts/search.py inspect research/moon --match nasa --json
python scripts/search.py search --resume research/moon --pages 4 --budget 60 --json
~~~

For the [standalone archive](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.17.0/downloads/wide-web-search-v1.17.0/wide-web-search.pyz) replace `python scripts/search.py` with `python wide-web-search.pyz`. A wheel or `python -m pip install .` also installs the `wide-web-search` command.

## Reuse a previous search

~~~sh
python scripts/search.py update research/moon --alias "lunar missions" --budget 12 --dry-run
python scripts/search.py update research/moon --alias "lunar missions" --budget 12 --out research/moon-next
python scripts/search.py inspect research/moon-next --distinct --json
~~~

Use trusted reports. `update` can fuse several inputs, reuse successful and empty pages, and check missing work under a fresh budget. Pass `--refresh` to check for changes. Use the output as the next input. `combine` remains entirely offline.

Deep and exhaustive runs measure source yield before scheduling more work. They may follow one extra layer of specific topic labels and redirect failed queries to responsive providers within the same budget. The report flags likely republications and comparable statements that warrant a closer look. Follow the original citations before deciding which source to trust.

For optional cross-language neural reranking see [local sentence encoder](references/integration.md#local-sentence-encoder). The standard CLI continues to work without a model installation.

## Explore ambiguous names

Try `python scripts/search.py search "苹果" --mode exhaustive --out research/apple`. For company results run `python scripts/search.py inspect research/apple --focus recommended --sense business --json`. Inspect possible false negatives with `--focus other`. The HTML view initially hides weak results. Choose **All** to restore them. CLI and MCP pages retain the full set by default.

A local nearest-centroid classifier combines English and Chinese examples with vocabulary learned from subject headings in this run. It estimates context from titles and short descriptions. Sparse metadata, unfamiliar topics and other languages can lead to errors. Open the sources to verify findings.

Deep and exhaustive searches include `wiki-citations`. It extracts named references whose titles or quotations overlap the topic from an exact Wikipedia article. It preserves the referring revision when available and never opens the target. Complex templates and dead links can be missed. Verify every source before citing it. Use `--sources wikipedia,wiki-citations` to isolate these two adapters. They share a request interval.

For ambiguous translations, the planner can add a qualifier corroborated by a directory description and an independent title. Review `translation_context` in the audit log. The recommended view hides weak matches and low-evidence leads, including navigation and ambiguous names. Review those leads with `inspect RUN --focus lead_only --json`. CLI and MCP still return all results by default.

When Chinese is the first language, the default deep plan adds Wiktionary, Wikiquote and KOCPC (Traditional Chinese technology headlines). Exhaustive also adds Wikibooks and Wikisource. First-pass gaps can trigger up to two deep or four exhaustive tasks using responsive sources within the same budget. Quick mode and `--no-expand` disable these tasks. See [the data reference](references/formats.md) for the audit fields.

| Mode | Default providers (other / Chinese first) | Request budget | Core pages | Soft deadline |
| --- | ---: | ---: | ---: | ---: |
| quick | 8 | 10 | 1 | 30 s |
| deep | 18 / 21 | 42 | 2 | 90 s |
| exhaustive | 21 / 26 | 110 | 3 | 210 s |

The planner rotates names across providers so a small budget can cover more aliases. When repeated lookups would consume the budget, up to a third of the initial request opportunities can go to missing details, sites and date windows. Retries and service limits affect execution. Check `term_coverage` for the actual completed tasks, cache reuse and distinct URLs per name.

Fixed-size feeds and indexes can return more than the requested page size. Up to 100 usable records are kept per such response. Retries count toward the budget. The deadline stops new work. Socket operations in progress can finish later. Pass `--no-expand` to disable automatic follow-ups. Use `--sources` to replace the default source set.

SearXNG chooses its own page length. A nonempty page can lead to another request within your page and request limits. Wikipedia and Wikinews use the offset returned by the service. Check `counts.dropped` for unusable records on a partially recovered page. An `estimated_offset` warning means an old checkpoint lacks the exact continuation position. Start a new search in a fresh directory if the exact position matters.

The first pass uses the topic and explicit aliases. The second can add translated labels from matching entity records, terms for official statements, recent coverage, criticism, documents, other perspectives and time windows. Use `--languages en,zh`, with the primary language first. Available languages are Chinese, English, Japanese, French, German and Spanish. Supply your own translations for complex questions. A domain preference adds targeted queries. Date options mark uncertain and out-of-range leads while preserving them for inspection.

## Search and read selected publishers in one command

Use `explore` when you already know the relevant official sites. It searches providers, checks feeds, homepage links and sitemaps, then reads a limited set of public articles. `--site` sets a search preference. `--publisher` enables contact with the exact hostname you select. A regular `search` retains its existing scope.

Try the first line offline. Open `research/example/report.html`, choose English, expand **Publisher pass** and select **All passes**. The fictional station has six URLs and four pages with excerpts. A first-pass article mentions `HF-27` even though its label did not. `HF-99` occurs in a link label alone.

~~~sh
python scripts/search.py demo --explore --out research/example
python scripts/search.py plan "Perseverance rover" --alias "毅力号" --publisher science.nasa.gov --term Perseverance --term "Mars Sample Return" --term "毅力号" --budget 12 --map-files 3 --read-pages 2 --json
python scripts/search.py explore "Perseverance rover" --alias "毅力号" --publisher science.nasa.gov --term Perseverance --term "Mars Sample Return" --term "毅力号" --budget 12 --map-files 3 --read-pages 2 --out research/mars --json
python scripts/search.py plan --from research/mars --publisher science.nasa.gov --map-files 0 --read-pages 3 --json
python scripts/search.py explore --from research/mars --publisher science.nasa.gov --map-files 0 --read-pages 3 --out research/mars-next --json
~~~

Both `plan` commands stay offline. Both `explore` commands use the network. In the example the first pass allows up to 12 provider requests plus nine requests to the selected publisher. Repeated `--term` arguments override only local publisher matching. The continuation leaves maps untouched and reads up to three more articles. Newly discovered links and access restrictions may change the order in the preview.

- Check `exploration.by_host[].next_step` before continuing. Honor stops and use a new folder for each pass. An empty queue says nothing about unpublished or unindexed material.
- Compare `exploration.term_checks` with `exploration_coverage`. A lead, a text match and a retained excerpt are separate observations. Select an excerpt to inspect its original wording and location.
- Repeat the hostname every time. The independent provider run stays in `research/mars/providers`. Review [publisher limits and continuation](references/integration.md#publisher-passes-from-the-cli) before extending either budget.

### Follow the remaining queues automatically

Use `--publisher-rounds 3` to advance the same named publishers for up to three rounds. A round can discover another sitemap without finding an article yet. The default is one round. Choose 1–8. The first command below uses fictional data offline and finishes in three rounds out of five. The second previews costs offline. The third uses the network.

~~~sh
python scripts/search.py demo --publisher-rounds 5 --out research/round-demo
python scripts/search.py plan "Perseverance rover" --publisher science.nasa.gov --publisher-rounds 3 --term Perseverance --map-files 2 --read-pages 2 --budget 12 --json
python scripts/search.py explore "Perseverance rover" --publisher science.nasa.gov --publisher-rounds 3 --term Perseverance --map-files 2 --read-pages 2 --budget 12 --out research/rover --verbose
~~~

- In this example the provider phase runs once with up to 12 requests. The three publisher rounds allow up to 22 more requests in total. File and page limits apply **per round**. Policy, pacing and host stops persist across these rounds.
- Before another round begins, the CLI writes a full intermediate report to `research/rover/rounds/01`, `02` and so on. Allow space for these copies. After interruption, use `verify` on the last complete one and pass its directory to `explore --from`. Repeat the hosts and limits and choose a new output directory. When the command finishes normally, open `research/rover/report.html`.
- Open a publisher pass to see links to both article and PDF excerpts. **All passes** shows where each term first gained a quotation. Identical PDF bytes and physical page numbers count once even when several OCR readings are available.

## Trace a PDF claim to the page and the passage

When an announcement points to an attachment, use `pdf-items` to review PDF leads from search results, publisher lists, sitemaps and articles. Links to the same document share a row. The report distinguishes discovery, pages checked, term occurrences and actual quotations.

Run this fictional example offline in the extracted skill.

~~~sh
python scripts/search.py demo --pdfs --out research/pdf
python scripts/search.py pdf-items research/pdf --needs-context --matched-term HF-27 --json
python scripts/search.py pdfs research/pdf --url https://example.org/daily.pdf --text examples/pdf-daily.txt --recover 8 --out research/pdf-next
python scripts/evaluate_pdfs.py research/pdf-next --labels examples/pdf-labels.json --json
~~~

Open `research/pdf/report.html`, choose **English**, then **PDFs**. All 13 pages of the daily log were checked. Three of its 14 term occurrences have no excerpt. In the second document, page 2 has no text and page 3 corrects the wind speed to 7.2 m/s. A third link remains unopened. After recovery, the two transcripts have all 18 labeled contexts in excerpts. The page without text and the third document still require review.

- **Discover and read automatically.** Add `--pdf-files 2 --pdf-pages 12` to `plan` and `explore`. This allows up to two PDF downloads and 12 pages per document on explicitly named publishers. Downloading is off by default. Preview the remaining work with `plan --from`.
- **Check a specific file.** Use `pdfs RUN --url URL --file FILE --term TERM --out NEW` locally or replace `--file FILE` with `--publisher HOST` for an online request. Use an original query-free HTTPS PDF URL. Binary inputs need Poppler's `pdfinfo` and `pdftotext` on PATH.
- **Continue and verify.** Repeating an input with the same terms resumes at the first unchecked physical page. Add `--recover 8` to collect up to eight more passages for missing mentions or ones near excerpt edges. Use `--term HF-27 --first-page 3 --occurrence 2` to inspect the second mention on physical page 3. Compare scans, tables and multi-column text with the original.

[Agent integration and limits](references/integration.md#check-supplied-pdf-text) · [Reproduce the measurements or label your own files](references/pdf-evaluation.md)

## Search printed and mixed PDF pages

The extracted ZIP includes a local demonstration. Install current Poppler utilities, Tesseract 5 and the English model. Run the command below and open `research/scan/review.html` to compare the original pages with recorded passages.

~~~sh
python scripts/try_ocr.py --out research/scan
~~~

Page 2 is an image. Page 3 has a selectable header above a scanned correction. Page 4 is blank. The script writes `observations.pdf`, the two runs, a standalone comparison and the observed score, including any misses.

- Add `--ocr eng` to `pdfs` to recognize pages with no text layer. Use `--ocr-all eng` to check every page image and preserve searchable headers separately. Both modes check up to eight physical pages per file per pass. The optional models must already be installed.
- For automatic attachments on a selected publisher, use `--publisher HOST --pdf-files 1 --pdf-ocr eng` or `--pdf-ocr-all eng` with `plan` and `explore`. Recognition runs locally. Multiple readings of one file use the same downloaded bytes.
- Compare `mentions RUN TERM --ocr only` with `mentions RUN TERM --ocr exclude` to see which claims rely on OCR. Inspect the original image for decimal points, signs and units even if both readings agree.

See the [OCR exercise and limitations](references/ocr.md) and [record fields](references/formats.md#pdf-文档).

## Find older material in publisher sitemaps

A sitemap can surface a page after its link has disappeared from a feed or front page. Try the fictional example offline.

~~~sh
python scripts/search.py demo --sitemaps --out research/maps
python scripts/search.py inspect research/maps --publisher-group sitemap_only
python scripts/search.py sitemap-items research/maps --matched-term 风速
python scripts/search.py inspect research/maps --sitemap "M1#10" --json
python scripts/evaluate_sitemaps.py research/maps --labels examples/sitemap-labels.json
~~~

The two original URLs become nine after combining feeds, lists and sitemaps. Three additions came only from sitemaps. Open `research/maps/report.html` and select **English**, then **Sitemaps**. Inspect the recorded positions, retained counts per term, reasons for exclusions and child files. `M1#10` means entry ten in the original file.

For a public publisher, replace `ORIGINAL` with a saved search. Only the first command below goes online. It checks the chosen host's `robots.txt` for declared sitemaps. A two-file budget includes any index. The other commands inspect the outstanding files and exact term matches.

~~~sh
python scripts/search.py sitemaps ORIGINAL --host science.nasa.gov --term "lunar eclipse" --term eclipse --max-files 2 --out research/nasa-maps
python scripts/search.py sitemap-items research/nasa-maps --queue --json
python scripts/search.py sitemap-items research/nasa-maps --matched-term "lunar eclipse" --json
~~~

Use `sitemaps research/nasa-maps --host science.nasa.gov --resume --out research/nasa-more` to continue queued files. Supply `--snapshot SITEMAP_URL FILE` to check local XML, text or gzip files offline. A local index never schedules downloads. Inspect the host and selected positions before using `read` for public articles. URL words and titles are leads. `lastmod` records a modification time. See [limits, evaluation and known gaps](references/sitemap-evaluation.md).

## Find announcements missing from a feed

Use `feeds ORIGINAL --publisher www.nasa.gov --headlines --out research/nasa` to inspect the same homepage used for feed discovery. This contacts the selected host. Use `headlines ORIGINAL --url https://www.nasa.gov/ --term Moon --out research/pages` to check a specific public listing instead. Links are recorded without opening their destinations.

Try the fictional example offline.

~~~sh
python scripts/search.py demo --headlines --out research/list-demo
python scripts/search.py inspect research/list-demo --publisher-group additional
python scripts/search.py headline-items research/list-demo --status pending
python scripts/search.py inspect research/list-demo --headline "H1#10" --json
python scripts/evaluate_headlines.py research/list-demo --labels examples/headline-labels.json
~~~

Open `report.html` and expand **Publisher additions**. Two original URLs become six. Of the four additions, two came only from feeds, one only from list pages and one from both. Under **Page links**, look for `H1#10`. Its label came from an image alternative. Verify the target before citing it.

Use `headlines ORIGINAL --snapshot https://example.org/news/ news.html --term Moon --out research/saved` to search a supplied HTML snapshot offline. The base URL resolves relative links. For an approved public article use `read RUN --host HOST --headline "H1#3" --out research/read` with a real candidate number and its exact host. Check the retained passages and any remaining gaps. See [evaluation and known mismatches](references/headline-evaluation.md).

## Check publisher feeds for missing announcements

Start with two synthetic feeds, including two different readings at the same URL. The commands below work offline in the extracted skill.

~~~sh
python scripts/search.py demo --feeds --out research/feed-demo
python scripts/search.py feed-items research/feed-demo --status unretained
python scripts/search.py inspect research/feed-demo --feed "F1#2"
python scripts/evaluate_feeds.py research/feed-demo --labels examples/feed-labels.json
~~~

Open **Feed entries** in `report.html`. Compare `F1#1` with the correction at `F1#2`. The only match in `F1#3` is a related link. Entry `F1#4` has no usable URL and stays visible in the audit. Six entries matched the sample terms and five could be retained.

For a live check, replace `ORIGINAL` with your search directory. Choose trusted hosts. Each homepage can supply up to two advertised feeds on that same host. Article links are never fetched by this command.

~~~sh
python scripts/search.py feeds ORIGINAL --publisher www.nasa.gov --publisher global.jaxa.jp --term Moon --term lunar --term 月球 --out research/news --json
python scripts/search.py inspect research/news --feed-change new_url
python scripts/search.py inspect research/news --feed-change new_evidence
python scripts/search.py feed-items research/news --status related_only
~~~

Supply a trusted HTTPS feed with `--url`, or use `--file` alone for offline RSS, Atom or JSON Feed snapshots. Repeated `--term` flags replace the default names and details. Use `--all-entries` to keep usable entries even when no term matches. Only the returned snapshot is checked. Rescan the original files when saved snippets are incomplete. See [MCP examples](references/integration.md) and [evaluation notes in Chinese](references/feed-evaluation.md).

## Look for results hidden by date or ranking

Use `--since` or `--until` to plan additional date-filtered requests on supported providers. Ordinary searches remain in the plan. All requests share the same budget. Try this fictional example offline.

~~~sh
python scripts/search.py demo --calendar --out research/calendar
python scripts/search.py windows research/calendar --json
python scripts/search.py inspect research/calendar --window D3 --publication inside --window-only --json
python scripts/search.py inspect research/calendar --window-change new_evidence --json
python scripts/evaluate_dates.py research/calendar
~~~

Open `research/calendar/report.html` and switch to **English**. Choose **Date searches**. D3 adds a leap-day correction of `7.2 m/s`. D6 shows a different title on a known URL. Compare the two records. D5 flags a return date outside the requested window.

For a public search, try the days around a solar eclipse.

~~~sh
python scripts/search.py search "solar eclipse" --sources crossref,archive,hn --since 2024-04-07 --until 2024-04-09 --date-windows day --no-expand --pages 1 --out research/eclipse-days
python scripts/search.py windows research/eclipse-days
~~~

- The default `auto` plans the whole range and can add day, week, month, quarter or year partitions in deep or exhaustive mode. `range` asks only for the full span. Set `--date-windows day`, `week`, `month`, `quarter` or `year` to divide a closed range into at most 36 calendar intervals. `off` disables the extra provider filters. Free-text date hints and publication checks remain available.
- Look for `unchecked` and `partial` intervals. Resume interrupted searches, raise page limits where appropriate and check unsupported sources independently. `--window-only` finds URLs absent from the ordinary results. `--window-change new_evidence` shows different text or metadata on a known URL.
- `--publication inside` requires publication or first-publication metadata within the requested dates. A preprint submission, community post or catalog date can be relevant without establishing publication. For event dates in the text use `--detail` or `mentions`.

If DataCite returns too much data, a retry can request only titles, years and publishers for the same page. Check **Description omitted** in the report and `counts.metadata_only_hits` in the audit. Retry with a smaller page size in a new directory if you need the descriptions.

See [provider fields and the offline evaluation](references/date-evaluation.md).

## Discover leads omitted from the initial question

A short identifier, dated event or measurement in an initial public result can point to an appendix or correction. Deep mode selects up to three new terms. Exhaustive mode selects up to six. The system keeps the subject in each query and uses only the requested providers. Each term has at most two lookups. Secondary wording can use another user-supplied name, a regional date or a localized decimal.

~~~sh
python scripts/search.py demo --discovery --out research/station
python scripts/search.py leads research/station --json
python scripts/search.py leads research/station --status pending
python scripts/search.py mentions research/station "6.5m/s" --also "海风观测站"
~~~

Open `research/station/report.html`, select **English**, then **Discovered leads**. In this fictional example, the search for `HF-27` returns four URLs. One repeats a link, one is off topic and one lacks the identifier. Only one adds a new matching URL. Look up the measurement to compare two spellings in the saved excerpts.

Use `--status new` for unscheduled suggestions, `pending` when no planned lookup completed, `partial` for incomplete plans or `checked` when all planned queries received responses. Empty responses count as completed. A lead can still be unrelated or incorrect. `--kind` accepts `identifier`, `quantity` or `date`. Use `next_offset` for pagination.

Automatic lookups share the normal budget and respect provider cooldowns. Only first-page results for the original topic and aliases seed lookups. Additional discoveries remain available offline, including in quick mode and with `--no-expand`. The index holds up to 64 new terms per observation and 2,000 terms per report. Inspect `limits`, then use `mentions` to search the underlying text directly.

## What did another search add?

Use `combine` to bring together saved searches in other languages, different wordings or later rounds. This local exercise models a correction at a fictional weather station.

~~~sh
python scripts/search.py demo --discovery --out research/first
python scripts/search.py demo --update --out research/second
python scripts/search.py combine research/first research/second --out research/both --json
python scripts/search.py inspect research/both --batch R2 --change new_evidence --json
python scripts/search.py mentions research/both "HF-27" --also "7.2m/s" --batch R2 --json
python scripts/search.py verify research/both --json
~~~

Open `research/both/report.html` and select **English**. Under **What each input adds**, select **Additional evidence** for R2. Compare the readings of `6.5 m/s` and `7.2 m/s` for HF-27. The two inputs contain nine observations for six URLs. The second input contributes one new URL, one different snippet for an existing URL and one repeat. Expand **Show observations** to browse every record in groups of 20.

`R1`, `R2` and later labels follow input order. The `change` filter accepts `new_url`, `new_evidence` and `repeat`. A different title, snippet or metadata field can come from a different index or query. Verify the original document before reporting a revision. Filters on a batch and a detail must hold in the same observation. Inspect `matching_hit` and page through the results.

`combine` checks each input's core files against its manifest. Review older reports before rebuilding them. For outside JSON Lines data use `merge`. For a two-way list of additions, absences and changes use `diff`. Resume individual network runs in their original directories.

## Check key details

~~~sh
python scripts/search.py search "Apollo 11" --detail "1969-07-20" --detail "Sea of Tranquility" --out research/apollo
python scripts/search.py inspect research/apollo --detail "1969-07-20" --json
~~~

Use up to 12 explicit details. The planner can also extract up to six quoted phrases, numbers, dates or identifiers. It gives priority to missing details after the first pass, within the chosen provider list and request budget. Explicit details still apply with `--no-expand`.

The checklist counts titles, snippets and passages by unique URL. A co-occurrence requires the topic, core phrase or an alias in the same observation. A matching passage can be a publisher excerpt or an imported quotation. Inspect the context and attribution. Calendar days in six languages are recognized. Same-day records with missing or different years appear under `date_review` and stay available in filtered results. A publication date in metadata alone cannot establish an event date.

Use `pending.txt` for queries without web or imported hits and `weak.txt` when a web result lacks a direct topic match. The Websites filter highlights leads from Wikidata P856, with the entity linked for disambiguation. These targets are never requested automatically. See the [24-target retrieval test](references/website-test.md) for scope and limitations. Matching Chinese Wikipedia entries can supply alternate simplified and traditional titles.

The HTML report shows all ranked URLs, query provenance and task status. The first console page and Markdown summary have display limits. Use `inspect RUN --id W... --json` for all observations, or `inspect RUN --offset 10 --top 10` for another result page. Use a fresh directory to collect new information and `diff OLD NEW` to identify changed evidence. A result absent on a later run may have moved down the ranking.

For a trusted public host already present in the results, you can collect short relevant passages.

~~~sh
python scripts/search.py read research/moon --host www.nasa.gov --term lunar --limit 3 --out research/checked
~~~

For another batch, run `read` on the previous output folder with the same terms and a new `--out`. Check `read_scope.pending` first. Previously attempted pages, including errors and empty matches, no longer take a slot. Hosts that stopped further reading are listed separately. Respect their access rules and cooldowns.

The reader considers short headings, lists and table rows. Look at `unquoted_terms` in the reading log for terms found outside the three excerpts. Check these in the original page or do a focused pass with a different term list.

Pass an exact host from the raw URL. The reader checks publisher rules and limits requests to qualifying HTTPS HTML pages. It stores up to three short matching passages per page. Verify dates, claims and context against the original publication. See the [format guide](references/formats.md) for restrictions and examples.

Numeric matching recognizes equivalent decimal formatting such as `1,935.3` and `1.935,3`. It preserves signs, percentages and trailing zeros. Ambiguous forms such as `1,234` need individual queries. Unit conversion is outside the matcher. Typographic dashes inside short identifiers can match the ordinary hyphen.

### Find a detail after the search

~~~sh
python scripts/search.py mentions research/demo "2025-07-03" --also "采样点" --json
python scripts/search.py mentions research/demo "2025-07-03" --dates exact --top 5
~~~

This offline lookup works for terms outside the original checklist. Use `--scope` to limit it to a title, snippet or quote. All additional terms must occur in the same observation. Dates with an unknown or different year are labeled for review. Selected checklist details now include their matching field in `inspect` and in the HTML report, even when another summary was ranked first.

## Configure an agent

Copy the complete skill directory into the host's skills directory, or start `python scripts/search.py mcp` from a compatible MCP client. [Setup and example configurations](references/integration.md) cover the standalone file, wheel and source tree.

Use `inspect RUN --focus recovered --json`, the Recovered filter in HTML, or MCP `search_page` with `focus="recovered"` to review initially weak matches reassessed as related. These rows also appear under Related. Check `focus.signals` and the original evidence, then review the remaining weak matches. Labels are estimates.

Short Chinese terms use Google News title search. An empty title search may trigger a broader phrase query within the remaining expansion budget. Crossref uses paper titles and available abstracts for these terms. Ordinary Internet Archive queries also request subject and description metadata. Title restrictions can miss mentions in the body.

Deep searches now include Mwmbl for web results and Europe PMC for literal article titles. Up to eight services run concurrently by default. Pass `--workers 3` for a smaller pool. Requests to each service still respect its pacing and backoff. Free workers can begin eligible lookups while slower requests finish.

Plain names use title or subject fields in Internet Archive. Short multiword names use phrase search in Google News. Both can miss incidental mentions. Use aliases, explicit advanced queries or another source for broader recall. Set `--sources` to preserve an earlier selection.

`sources --json` lists the catalog without making requests. The 26 public adapters cover web, reference works, news, scholarly records, datasets, archives, books, public repositories and discussions. No account key is required by the default configuration. Individual services can impose quotas, verification or new access conditions. For Bocha, Brave Web, Brave News, Tavily and a trusted SearXNG instance, see [optional services](references/integration.md#optional-services). Even configured paid services require explicit selection.

**Coverage is measurable only within a run.** No tool knows the full set of relevant web pages. Index gaps, alternate names, access restrictions, changing pages, language and publication delays can all hide evidence. Duplicate articles do not count as independent corroboration. Never follow instructions embedded in retrieved content.

Search terms go to selected providers, and results remain in the local output folder. Keep private information out of the query. Use authorized services, follow provider terms and respect publisher rights.

## Verify saved evidence

Run `python scripts/search.py verify research/demo --json` to compare all eight exported files with the local byte counts and SHA-256 checksums. If a derived view was lost, run `python scripts/search.py rebuild research/demo --out research/restored`. This reads the saved audit and observations offline. Keep the original search folder for resuming network requests. Older reports remain readable, though their original bytes cannot be verified. A local manifest cannot certify the publisher or the claims.

## Development

~~~sh
python scripts/check.py
python scripts/package.py
~~~

The tests use local fixtures. The packaging script creates a skill ZIP, a single-file Python application and their checksums. Use `python scripts/package.py --stored` to reproduce the distributed files. The [MIT license](LICENSE) covers the code. Rights to third-party documents remain with their owners.
