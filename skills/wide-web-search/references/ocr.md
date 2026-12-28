# Check a scanned PDF and verify the numbers

[中文操作说明](../README.md#检索扫描件和图片里的更正) · [Run format](formats.md#pdf-文档)

## Try a four-page example locally

Use Python 3.10+, a current Poppler installation with `pdfinfo`, `pdftotext` and `pdftoppm`, Tesseract 5 and English language data. The program never installs models, sends page images to a service or executes instructions from a document. Use a protected environment for unfamiliar documents. Time and output bounds do not isolate the native converters.

~~~sh
tesseract --list-langs
python scripts/try_ocr.py --out research/scan
~~~

Open `research/scan/review.html`. It contains page previews, the original fictional PDF and short excerpts. Select page 2 and page 3 to compare 21.75 mm with the corrected value of 19.50 mm. The final page is intentionally blank. No script, server or network is needed to view this comparison.

The script also writes `observations.pdf`, `before`, `with-ocr` and `score.json`. The address under `example.org` in the run is a fictional citation label. The reference for this exercise is the generated local PDF. Compare the file's SHA-256 with the value printed below the comparison. A different font or OCR model may change your results.

### Inspect the output

~~~sh
python scripts/search.py pdf-items research/scan/with-ocr --has-ocr --json
python scripts/search.py pdf-items research/scan/with-ocr --needs-ocr --json
python scripts/search.py mentions research/scan/with-ocr "19.50 mm" --ocr only --json
python scripts/search.py mentions research/scan/with-ocr "19.50 mm" --ocr exclude --json
python scripts/search.py verify research/scan/with-ocr --json
~~~

Each test item is an expected term on a specific physical page. A term on the wrong page does not satisfy it. The fixture includes nine items. The score lists missed items and counts those retained in excerpts. The reference run found three items with text extraction and nine with the two layers. The empty fourth page remains flagged. This tests one synthetic document.

### Repeat the image check with the CLI

From the extracted Skill directory, choose a new output directory. Use the same PDF bytes, public URL label and terms when continuing.

~~~sh
python scripts/search.py pdfs research/scan/before --file research/scan/observations.pdf --url https://example.org/fictional/observations.pdf --term HF-27 --term "18.25 mm" --term HF-99 --term "21.75 mm" --term "East gate" --term "19.50 mm" --term Correction --term "Printed header" --ocr-all eng --out research/recheck
~~~

Use `--ocr LANG` when blank pages are the problem. It automatically returns to earlier pages that had no extractable text. Use `--ocr-all LANG` for scans behind text headers, labels in figures and partially searchable files. The text layer and image receive separate records. A new language order can change recognition. For example, `chi_sim+eng` gives the Simplified Chinese model priority. Use one to three installed models. Restrict the language set to the document when possible.

When reading a selected publisher, add `--pdf-files 1 --pdf-ocr-all eng` to `plan` and `explore`. The corresponding image-only fallback is `--pdf-ocr eng`. The plan command only validates syntax. It never calls the converters or downloads files. The CLI checks the executables and requested language data before contacting a publisher. A programmatic caller must likewise select trusted hosts. MCP accepts supplied page text only and does not run Poppler or Tesseract.

## What the evidence means

- Both OCR modes reduce the page interval to at most eight pages per file. Ordinary extraction can check up to 40 pages. Every publication request observes the same publisher rules. The local image and text passes reuse the downloaded bytes.
- The recognizer renders grayscale pages with a 1,600-pixel longer edge. It checks a second rendering at 2,200 pixels unless the first attempt failed. It never joins parts of the two readings into an invented quotation. A distinct second record lists terms with an increased count on that page. If a term has more occurrences, its counts and excerpts refer to that entire reading.
- `pdf.ocr` marks an excerpt obtained from an image. It carries the model names, rendering size, page text fingerprint and **page-wide** counts of OCR words and low-confidence words. A token score below 60 is a review hint. Scores are not factual probabilities. Word boundaries depend on script and layout.
- `ocr_number_pages` means different sequences of number-like text appeared on the page. A header, a footnote or column order may explain the difference. An unchanged number can still be wrong in both readings. Compare decimal marks, signs, unit symbols, identifiers and correction dates to the image.
- `ocr_only_urls` in the detail checklist marks URLs with matches found exclusively in OCR. Different renderings or repeated reads from one URL cannot corroborate one another. Use `mentions RUN TERM --ocr exclude` to inspect other matching observations, then check the source itself.
- Check `pdf-items RUN --needs-context --json` even after all pages have been read. Repeat `pdfs` with the same file and URL plus `--recover 8 --ocr LANG` for missing passages. The saved page fingerprint chooses the reading. Multiple versions on a page can take several passes. Continue from each new result until the context gaps are gone, no progress is possible or the request budget is reached.
- Empty and failed images stay in the log. The same model selection skips these pages on an automatic continuation. Use `--first-page N --pages 1` for a deliberate retry or another model selection for a new reading. Changed PDF bytes reset the document's progress. A changed transcription cannot silently fill an old gap.

## Reproduce the larger test

The optional developer benchmark uses ReportLab to draw only synthetic input pages. It is a separate dependency of the generator. The local search CLI and the small example above work without it.

The reference setup used Python 3.12, ReportLab 4.4.9, Tesseract 5.5 with `chi_sim+eng`, DejaVu Sans and Mono, Liberation Serif, and a local CJK fallback for STSong-Light. Use a TrueType directory containing `dejavu` and `liberation` or `liberation2`. You can select it with `--font-dir`. Each command can take several minutes.

~~~sh
python scripts/benchmark_scans.py --group 1 --out research/printed-a
python scripts/benchmark_scans.py --group 2 --out research/printed-b
~~~

The first set has 48 distinct pages and the second has 32. Each set is rendered twice, once with an image alone and once with a selectable header above the same image. Fonts, size and image resolution vary. Every page contains a fictional date, decimal amount, identifier and serial. Additional labels include words, place names, measurement units and corrections. The benchmark writes the chosen labels before recognition and retains each PDF, its page results, font fingerprints and the missed strings in the new directory. Each slice uses up to four pages.

| Set | Format | Expected term-page pairs | Found | Retained in excerpts |
| --- | --- | ---: | ---: | ---: |
| 1 | Image | 360 | 355 | 355 |
| 1 | Header and image | 360 | 355 | 355 |
| 2 | Image | 240 | 238 | 238 |
| 2 | Header and image | 240 | 237 | 237 |

Two different error checks matter. Each page received 34 predeclared nearby incorrect values, identifiers, units and serials. None of the 5,440 probes matched. A separate comparison of recognized numbers and codes against the source strings found **25 unsupported candidates**, including three repeated by both readings. One lost decimal changed `12.70` to `1270`. This second check counts distinct candidate strings per page and format. It does not cover all possible transcription errors.

These are synthetic retrieval and error checks on generated material. They do not establish accuracy on a real collection or coverage of the web. Handwriting, rotation, smaller type, complex charts, unusual scripts, missing language data, documents with copy restrictions and inaccessible sources remain potential gaps.
