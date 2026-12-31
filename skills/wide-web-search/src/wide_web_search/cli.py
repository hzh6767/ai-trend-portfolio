"""Command line entry point. Machine output goes only to stdout."""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import __version__, semantic
from .analysis import analyze
from .batches import CONTRIBUTIONS, selection
from .catalog import settings, source_list
from .demo import (
    calendar_demo,
    demo,
    discovery_demo,
    exploration_demo,
    feed_demo,
    headline_demo,
    pdf_demo,
    sitemap_demo,
    update_demo,
)
from .engine import search
from .exchange import compare, load, merge
from .feed_index import ITEM_FILTERS, item_page
from .focus import FOCUS, SENSES
from .headline_index import FILTERS as HEADLINE_FILTERS
from .headline_index import PUBLISHER_GROUPS
from .headline_index import item_page as headline_page
from .headline_parser import MAX_MATCHES
from .integrity import verify
from .leads import KINDS, STATES, lead_page
from .mentions import OCR_FILTERS, SCOPES, mentions
from .model import MODES, PUBLICATION
from .pdf_index import STATES as PDF_STATES
from .pdf_index import items_page as pdf_page
from .planner import preview
from .render import export
from .sitemap_index import FILTERS as SITEMAP_FILTERS
from .sitemap_index import item_page as sitemap_page
from .storage import encoded, fresh, read_json
from .summary import page, summary
from .timeline import window_page
from .windows import DATE_WINDOWS


class UsageError(ValueError):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise UsageError(message)


def csv_values(raw):
    return [name.strip() for name in raw.split(",")]


def output_options(cmd):
    cmd.add_argument("--out", type=Path, help="New or empty output directory")
    cmd.add_argument(
        "--top", type=int, default=12, help="Preview 1–100 URLs. Files retain every result"
    )
    cmd.add_argument(
        "--strict", action="store_true", help="Exit 4 when any diagnostic gap is reported"
    )


def parser():
    p = Parser(
        prog="wide-web-search",
        description="Multi-source public research with a record of gaps and retrievable evidence.",
    )
    p.add_argument("--version", action="version", version=__version__)
    cmds = p.add_subparsers(dest="command", required=True)
    for operation, description in (
        ("sources", "Show catalog and configuration without making requests"),
        ("plan", "Plan search tasks offline"),
        ("search", "Search public sources and save evidence"),
        ("explore", "Search and check named publishers, or continue their unfinished work"),
        ("read", "Read public HTML on explicitly trusted result hosts and save short excerpts"),
        ("pdf-items", "Review PDF leads, page coverage and saved excerpts offline"),
        ("pdfs", "Check local PDFs or page text, or read PDFs on named publishers"),
        ("sitemap-items", "Review sitemap positions, article checks and unvisited files offline"),
        ("sitemaps", "Find article leads in public publisher sitemaps or local files"),
        ("headline-items", "Review saved publisher link labels and reading progress offline"),
        ("headlines", "Find unopened links on selected publisher pages or local HTML snapshots"),
        ("feed-items", "Inspect saved feed entries, including omissions and reasons offline"),
        ("feeds", "Check selected publisher feeds or local RSS, Atom and JSON Feed files"),
        ("merge", "Add native-search results or excerpts from JSONL offline"),
        ("update", "Reuse earlier search pages, fetch gaps and fuse evidence in a new folder"),
        ("combine", "Unify saved searches offline, retaining evidence from every run"),
        ("inspect", "Filter saved results or inspect the complete provenance for one ID offline"),
        ("windows", "Check date-filtered searches and returned metadata offline"),
        ("leads", "Inspect dates, measurements and identifiers in saved observations offline"),
        ("mentions", "Find a detail in saved observations, including new words or dates"),
        ("verify", "Verify the eight local report files against the export manifest"),
        ("rebuild", "Rebuild derived files from a saved search into a new folder offline"),
        ("diff", "Compare two runs offline"),
        ("demo", "Generate a small synthetic offline report"),
        ("mcp", "Serve read-only MCP tools over stdio"),
    ):
        cmd = cmds.add_parser(operation, help=description, description=description)
        if operation in ("search", "rebuild", "combine", "update", "mcp", "explore"):
            cmd.add_argument("--encoder", type=Path, help="Verified local multilingual MiniLM folder")
        if operation == "mcp":
            cmd.add_argument(
                "--allow-provider",
                action="append",
                default=[],
                help="Allow a configured optional provider by ID, only if a tool asks for it",
            )
            continue
        cmd.add_argument("--json", action="store_true", help="Print one JSON object")
        if operation in ("plan", "search", "explore"):
            cmd.add_argument("topic", nargs="?", help="A public topic or exact entity name")
            cmd.add_argument("--mode", choices=MODES, help="Default deep")
            cmd.add_argument(
                "--detail",
                dest="details",
                action="append",
                help="Search for and track a specific phrase or number, repeatable",
            )
            cmd.add_argument(
                "--alias",
                dest="aliases",
                action="append",
                help="Additional search term, repeatable",
            )
            cmd.add_argument(
                "--site", dest="sites", action="append", help="Prioritize a domain, repeatable"
            )
            cmd.add_argument(
                "--sources", type=csv_values, help="Explicit comma-separated provider IDs"
            )
            cmd.add_argument(
                "--languages",
                type=csv_values,
                help="Comma-separated languages, primary first (zh,en,ja,fr,de,es)",
            )
            cmd.add_argument(
                "--no-expand",
                dest="expand",
                action="store_false",
                default=None,
                help="Disable automatic aliases, angles, lead searches and directory lookups",
            )
            cmd.add_argument("--since", help="First day of interest, YYYY-MM-DD")
            cmd.add_argument("--until", help="Last day of interest, YYYY-MM-DD")
            cmd.add_argument(
                "--date-windows", choices=DATE_WINDOWS,
                help="Extra native date lookups for selected sources. Defaults to auto",
            )
            for key, kind, label in (
                ("budget", int, "Maximum search provider requests including retries (1–400)"),
                ("pages", int, "Maximum pages for each base term (1–8)"),
                (
                    "page-size",
                    int,
                    "Requested page size (1–20). Fixed-size feeds can return up to 100",
                ),
                ("retries", int, "Retries on temporary failures (0–2)"),
                ("workers", int, "Concurrent services (1–8)"),
                ("timeout", float, "Socket timeout in seconds (1–60)"),
                ("deadline", float, "Soft provider search time limit in seconds (1–1200)"),
            ):
                cmd.add_argument("--" + key, type=kind, help=label)
        if operation in ("plan", "explore"):
            cmd.add_argument(
                "--publisher", dest="publishers", action="append", default=[],
                required=operation == "explore",
                help="Choose 1–4 exact public HTTPS hostnames. Repeat for each publisher",
            )
            cmd.add_argument(
                "--term", dest="publisher_terms", action="append",
                help="Override publisher matching terms only. Repeat for each name or detail",
            )
            cmd.add_argument(
                "--publisher-rounds", type=int,
                help="Advance remaining publisher queues automatically, 1–8 rounds (default 1). "
                     "File and page limits apply per round. Use plan to see the total upper bound",
            )
            cmd.add_argument("--map-files", type=int, help="Sitemap files per round, 0–12 (default 4)")
            cmd.add_argument("--pdf-files", type=int, help="Opt in to 1–4 PDFs per round with Poppler (default 0)")
            recognition = cmd.add_mutually_exclusive_group()
            recognition.add_argument("--pdf-ocr", metavar="LANG", help="Use local Tesseract on pages with no text, up to 8 pages per PDF")
            recognition.add_argument("--pdf-ocr-all", metavar="LANG", help="Also recognize images on pages that have some text, up to 8 pages per PDF")
            cmd.add_argument("--pdf-pages", type=int, help="Physical pages per PDF, 1–40 (default 12)")
            cmd.add_argument("--read-pages", type=int, help="Articles per round, 0–20 (default 6)")
            cmd.add_argument(
                "--publisher-timeout", type=float,
                help="Publisher socket timeout in seconds, 1–30 (default 10)",
            )
            cmd.add_argument(
                "--from", dest="previous", type=Path,
                help="Use saved results. With plan, preview the publisher queue offline",
            )
        if operation == "search":
            cmd.add_argument(
                "--resume", type=Path, help="Continue an earlier run, retaining its settings"
            )
        if operation in ("search", "explore"):
            cmd.add_argument(
                "--verbose", action="store_true", help="Show per-task progress on stderr"
            )
        if operation in ("pdfs", "pdf-items"):
            cmd.add_argument("run", type=Path, help="Saved report with PDF links")
            cmd.add_argument("--publisher", dest="hosts", action="append", default=[],
                             help="Exact publisher host, repeatable. Only pdfs can make requests")
        if operation == "pdf-items":
            cmd.add_argument("--id", dest="document", default="", help="D… ID for the per-page audit")
            cmd.add_argument("--matched-term", default="", help="Only actual recorded page matches for this checked term")
            cmd.add_argument("--unquoted", action="store_true", help="Show gaps outside excerpts in the current edition")
            cmd.add_argument("--needs-ocr", action="store_true", help="Show PDFs with pages still missing text")
            cmd.add_argument("--has-ocr", action="store_true", help="Show PDFs with recognized text in this edition")
            cmd.add_argument("--needs-context", action="store_true", help="Include mentions near excerpt edges as gaps")
            cmd.add_argument("--status", choices=PDF_STATES, default="")
            cmd.add_argument("--top", type=int, default=20)
            cmd.add_argument("--offset", type=int, default=0)
        if operation == "pdfs":
            cmd.add_argument("--url", default="", help="Single original public HTTPS .pdf URL")
            recognition = cmd.add_mutually_exclusive_group()
            recognition.add_argument("--ocr", metavar="LANG", help="Use local Tesseract on pages with no text, e.g. chi_sim+eng, up to 8 pages per PDF")
            recognition.add_argument("--ocr-all", metavar="LANG", help="Check both the original text and the page image, up to 8 pages per PDF")
            group = cmd.add_mutually_exclusive_group()
            group.add_argument("--file", type=Path, help="Read a local PDF offline with Poppler")
            group.add_argument("--text", type=Path, help="Offline UTF-8 transcript with form-feed page breaks")
            cmd.add_argument("--term", dest="terms", action="append", default=[],
                             help="Override the saved search terms. Repeat for each name or detail")
            cmd.add_argument("--pages", type=int, default=12, help="1–40 physical pages per document")
            cmd.add_argument("--first-page", dest="first", type=int, help="Explicit page with --url, otherwise resume")
            cmd.add_argument("--recover", type=int, help="Keep up to 1–64 further excerpts for missing occurrences of a single --url")
            cmd.add_argument("--occurrence", type=int, help="Target the Nth occurrence of one --term on --first-page")
            cmd.add_argument("--limit", type=int, default=1, help="1–4 PDF files per run")
            cmd.add_argument("--timeout", type=float, default=10)
            output_options(cmd)
        if operation in ("headline-items", "sitemap-items", "read"):
            cmd.add_argument("--matched-term", default="",
                             help="Narrow to positions that matched this exact term in the selected list or map")
        if operation in ("inspect", "read", "sitemap-items"):
            cmd.add_argument("--sitemap", default="",
                             help="A file or exact saved position, e.g. M1, M1#3 or R2/M1#3")
        if operation == "sitemap-items":
            cmd.add_argument("run", type=Path)
            cmd.add_argument("--status", choices=SITEMAP_FILTERS, default="")
            cmd.add_argument("--queue", action="store_true",
                             help="Show unique unvisited online files, including deferred work")
            cmd.add_argument("--top", type=int, default=30)
            cmd.add_argument("--offset", type=int, default=0)
        if operation == "sitemaps":
            cmd.add_argument("run", type=Path, help="Saved search to supplement")
            cmd.add_argument("--host", dest="hosts", action="append", default=[],
                             help="Exact publisher host. Check its robots.txt for declared sitemap locations")
            cmd.add_argument("--url", dest="urls", action="append", default=[],
                             help="Exact public HTTPS sitemap or index. Repeatable")
            cmd.add_argument("--snapshot", dest="snapshots", action="append", nargs=2, default=[],
                             metavar=("SITEMAP_URL", "FILE"), help="Read saved XML, text or gzip offline")
            cmd.add_argument("--resume", dest="resume_maps", action="store_true",
                             help="Continue queued files on repeated --host values using the saved terms")
            cmd.add_argument("--term", dest="terms", action="append", default=[],
                             help="Override matching terms. Repeat for up to 48 names or details")
            cmd.add_argument("--max-files", type=int, default=4,
                             help="Files including indexes and children, 1–12 per invocation (default 4)")
            cmd.add_argument("--max-matches", type=int, default=MAX_MATCHES,
                             help="Retained matches per file (default 500, at most 20000 across the file budget)")
            cmd.add_argument("--timeout", type=float, default=10, help="Socket timeout in seconds (1–30)")
        if operation in ("inspect", "read", "headline-items"):
            cmd.add_argument("--headline", default="", help="A list or exact position, e.g. H1, H1#3 or R2/H1#3")
        if operation == "headline-items":
            cmd.add_argument("run", type=Path)
            cmd.add_argument("--status", choices=HEADLINE_FILTERS, default="")
            cmd.add_argument("--top", type=int, default=30)
            cmd.add_argument("--offset", type=int, default=0)
        if operation == "headlines":
            cmd.add_argument("run", type=Path, help="Saved search to supplement")
            cmd.add_argument("--url", dest="urls", action="append", default=[],
                             help="Exact trusted public HTTPS list page. Repeat for up to four pages")
            cmd.add_argument("--snapshot", dest="snapshots", action="append", nargs=2, default=[],
                             metavar=("PAGE_URL", "FILE"), help="Read saved HTML offline using its original URL")
            cmd.add_argument("--term", dest="terms", action="append", default=[],
                             help="Replace the default search names and details. Repeatable")
            cmd.add_argument("--max-matches", type=int, default=MAX_MATCHES,
                             help="Matched links to retain per page (default 500, at most 20000 across all pages)")
            cmd.add_argument("--timeout", type=float, default=10)
        if operation == "feed-items":
            cmd.add_argument("run", type=Path)
            cmd.add_argument("--feed", default="", help="Feed or exact entry, e.g. F1, F1#2 or R2/F1#3")
            cmd.add_argument("--status", choices=ITEM_FILTERS, default="")
            cmd.add_argument("--top", type=int, default=30)
            cmd.add_argument("--offset", type=int, default=0)
        if operation == "feeds":
            cmd.add_argument("run", type=Path, help="Saved search to supplement")
            cmd.add_argument("--headlines", action="store_true",
                             help="Also check matching links on each selected publisher homepage")
            cmd.add_argument(
                "--file", dest="files", type=Path, action="append", default=[],
                help="Saved publisher feed. Repeatable. Local files do not trigger requests",
            )
            cmd.add_argument(
                "--publisher", dest="publishers", action="append", default=[],
                help="Read a trusted public homepage and up to two advertised feeds on the exact "
                "same hostname, e.g. www.nasa.gov. Repeat for up to four publishers",
            )
            cmd.add_argument(
                "--url", dest="urls", action="append", default=[],
                help="Explicit public HTTPS feed on a trusted host. Repeatable",
            )
            cmd.add_argument(
                "--term", dest="terms", action="append", default=[],
                help="Replace the default names and details with these terms. Repeatable",
            )
            cmd.add_argument(
                "--all-entries", action="store_true",
                help="Also keep usable entries with no term match",
            )
            cmd.add_argument("--timeout", type=float, default=10)
        if operation == "read":
            cmd.add_argument("run", type=Path)
            cmd.add_argument(
                "--host",
                required=True,
                action="append",
                help="Exact publisher host, such as science.nasa.gov",
            )
            cmd.add_argument("--limit", type=int, default=5, help="Maximum eligible pages (1–20)")
            cmd.add_argument(
                "--term",
                action="append",
                default=[],
                help="Override passage matching terms, repeatable",
            )
            cmd.add_argument("--timeout", type=float, default=10)
        if operation == "demo":
            fixture = cmd.add_mutually_exclusive_group()
            fixture.add_argument("--pdfs", action="store_true",
                                 help="Review PDF page gaps, recovered mentions and a correction offline")
            fixture.add_argument("--publisher-rounds", type=int, metavar="N",
                                 help="Run up to N automatic publisher rounds on a fictional site, 1–8")
            fixture.add_argument("--explore", action="store_true",
                                 help="Try two publisher passes and follow exact excerpts offline")
            fixture.add_argument("--sitemaps", action="store_true",
                                 help="Compare offline publisher maps, headlines and feeds")
            fixture.add_argument(
                "--headlines", action="store_true",
                help="Compare offline publisher pages with feeds and the original search",
            )
            fixture.add_argument(
                "--feeds", action="store_true",
                help="Simulate publisher feeds, a correction and related links offline",
            )
            fixture.add_argument(
                "--calendar", action="store_true",
                help="Simulate monthly searches over a leap day and a date discrepancy",
            )
            fixture.add_argument(
                "--update", action="store_true",
                help="Simulate a second independent search with updated evidence",
            )
            fixture.add_argument(
                "--discovery", action="store_true",
                help="Simulate a first pass and two factual follow-ups offline",
            )
        if operation in ("verify", "rebuild"):
            cmd.add_argument("run", type=Path)
        if operation in ("search", "explore", "demo", "merge", "read", "feeds", "headlines", "sitemaps", "rebuild", "combine", "update"):
            output_options(cmd)
        if operation == "update":
            cmd.add_argument("runs", nargs="+", type=Path, help="Verified previous reports, oldest first")
            cmd.add_argument("--dry-run", action="store_true", help="Estimate without network or output files")
            cmd.add_argument("--refresh", action="store_true", help="Reissue successful lookups too")
            cmd.add_argument("--alias", dest="aliases", action="append", default=[])
            cmd.add_argument("--detail", dest="details", action="append", default=[])
            cmd.add_argument("--sources", type=csv_values)
            cmd.add_argument("--budget", type=int)
            cmd.add_argument("--pages", type=int)
            cmd.add_argument("--verbose", action="store_true")
        if operation == "combine":
            cmd.add_argument("runs", nargs="+", type=Path, help="Saved searches in comparison order")
        if operation == "merge":
            cmd.add_argument("run", type=Path)
            cmd.add_argument(
                "files",
                nargs="+",
                type=Path,
                help="JSON Lines files with url, title and optional metadata",
            )
        if operation == "windows":
            cmd.add_argument("run", type=Path)
            cmd.add_argument("--top", type=int, default=30)
            cmd.add_argument("--offset", type=int, default=0)
        if operation == "leads":
            cmd.add_argument("run", type=Path)
            cmd.add_argument("--kind", choices=("all", *KINDS), default="all")
            cmd.add_argument("--status", choices=("all", *STATES), default="all")
            cmd.add_argument("--top", type=int, default=10)
            cmd.add_argument("--offset", type=int, default=0)
        if operation in ("mentions", "inspect"):
            cmd.add_argument("--publisher-group", choices=PUBLISHER_GROUPS, default="",
                             help="Select URLs by discovery across feeds, headlines and sitemaps")
            cmd.add_argument("--feed", default="", help="Feed or exact entry, e.g. F1, F1#2 or R2/F1#3")
            cmd.add_argument("--feed-change", default="", choices=CONTRIBUTIONS,
                             help="Compare feed entries with all non-feed records in the report")
            cmd.add_argument("--window", default="", help="Native date window ID such as D1")
            cmd.add_argument("--window-only", action="store_true",
                             help="Only URLs found by native date searches and absent in other search jobs")
            cmd.add_argument("--window-change", default="", choices=CONTRIBUTIONS,
                             help="Date results compared with other search tasks in the report")
            cmd.add_argument("--publication", default="", choices=PUBLICATION,
                             help="Publication date relative to the original requested date range")
            cmd.add_argument("--batch", default="", help="Select a combined input such as R2")
            cmd.add_argument("--change", default="", choices=CONTRIBUTIONS,
                             help="New URL, additional evidence on an earlier URL or repeated evidence")
        if operation == "mentions":
            cmd.add_argument("run", type=Path)
            cmd.add_argument("term", help="A name, value, phrase or calendar date")
            cmd.add_argument("--also", action="append", default=[], help="Require another term in the same observation")
            cmd.add_argument("--scope", choices=SCOPES, default="all")
            cmd.add_argument("--ocr", choices=OCR_FILTERS, default="any", help="Show any, only OCR, or exclude OCR text")
            cmd.add_argument("--dates", choices=("all", "exact"), default="all")
            cmd.add_argument("--top", type=int, default=10)
            cmd.add_argument("--offset", type=int, default=0)
        if operation == "inspect":
            cmd.add_argument("run", type=Path)
            cmd.add_argument(
                "--match",
                default="",
                help="Filter across all recorded titles, URLs, publishers, snippets and queries",
            )
            cmd.add_argument(
                "--detail",
                default="",
                help="Only results mentioning a checklist detail in their content",
            )
            cmd.add_argument("--distinct", action="store_true", help="One matching URL per content group")
            cmd.add_argument("--focus", choices=FOCUS, default="all",
                             help="recommended hides weak matches and leads. lead_only shows uncertain evidence")
            cmd.add_argument("--sense", choices=SENSES, default="", help="Filter by inferred context")
            cmd.add_argument("--id", dest="result_id", help="Return all observations for one W… ID")
            cmd.add_argument("--top", type=int, default=12)
            cmd.add_argument("--offset", type=int, default=0)
        if operation == "diff":
            cmd.add_argument("old", type=Path)
            cmd.add_argument("new", type=Path)
    return p


def search_options(args):
    keys = (
        "topic",
        "mode",
        "sources",
        "languages",
        "aliases",
        "details",
        "sites",
        "expand",
        "pages",
        "page_size",
        "budget",
        "timeout",
        "deadline",
        "workers",
        "retries",
        "since",
        "until",
        "date_windows",
    )
    return {k: getattr(args, k) for k in keys if getattr(args, k) is not None}


def search_settings(args):
    saved = {}
    if getattr(args, "resume", None):
        if args.out:
            raise UsageError("use either --resume or --out")
        saved = read_json(args.resume / "run.json")["settings"]
    supplied = search_options(args)
    if "topic" not in supplied and not saved:
        raise UsageError("supply a topic or --resume directory")
    return settings(**{**saved, **supplied})


def publisher_plan(args, audit=None):
    from .explore import PublisherPlan

    supplied = {
        key: value for key, value in (
            ("terms", args.publisher_terms), ("read_pages", args.read_pages),
            ("rounds", args.publisher_rounds),
            ("map_files", args.map_files), ("timeout", args.publisher_timeout),
            ("pdf_files", args.pdf_files), ("pdf_pages", args.pdf_pages),
            ("pdf_ocr", args.pdf_ocr if args.pdf_ocr_all is None else args.pdf_ocr_all),
            ("pdf_ocr_all", True if args.pdf_ocr_all is not None else None),
        ) if value is not None
    }
    if not args.publishers:
        if supplied:
            raise UsageError("publisher options require at least one --publisher")
        return None
    if audit and audit.get("explorations") and "terms" not in supplied:
        previous = audit["explorations"][-1]
        # An imported pass belongs to only one input. The collection may
        # cover many other subjects, names and details.
        if not previous.get("imported"):
            supplied["terms"] = previous["plan"]["terms"]
    return PublisherPlan(tuple(args.publishers), **supplied)


def continuation(args):
    if not args.publishers or search_options(args):
        raise UsageError("--from needs --publisher and saved search settings. Omit provider options and the topic")
    base = load(args.previous, require_manifest=True)
    return base, publisher_plan(args, base.audit)


def explore_command(args, folder):
    from .explore import explore

    if args.pdf_files:
        from .pdfs import check_converter

        check_converter(args.pdf_ocr if args.pdf_ocr_all is None else args.pdf_ocr_all)
    if args.previous:
        base, plan = continuation(args)
        fresh(folder)
    else:
        plan = publisher_plan(args)
        cfg = search_settings(args)
        fresh(folder)
        # Keep the resumable provider run separate. Resuming it cannot
        # overwrite the publisher checks in the outer report.
        providers = folder / "providers"
        run = search(cfg, folder=providers, progress=progress if args.verbose else None)
        base = analyze(run)
        export(base, providers)

    def status(stage):
        print("Checking publishers · " + stage, file=sys.stderr, flush=True)

    def checkpoint(number, current):
        # Each completed pass remains independently usable if a later one
        # is interrupted. Never rewrite the input or a previous checkpoint.
        saved = folder / "rounds" / f"{number:02d}"
        fresh(saved)
        export(current, saved)
        if args.verbose:
            print(f"Saved publisher round {number} · {saved}", file=sys.stderr, flush=True)

    return explore(base, plan, progress=status if args.verbose else None, checkpoint=checkpoint)


def print_rounds(plan):
    if plan.get("rounds", 1) > 1:
        print(f"Up to {plan['rounds']} publisher rounds · file and page limits apply per round"
              f" · up to {plan['max_intermediate_reports']} intermediate reports")


def progress(row):
    window = row.get("window")
    bounds = (window["since"] or "*") + ".." + (window["until"] or "*") if window else ""
    print(
        row["source"],
        row["angle"] + ("/" + bounds if bounds else ""),
        "p" + str(row["page"]),
        row["status"],
        row.get("reason", ""),
        "cached" if row.get("cached") else "",
        file=sys.stderr,
        flush=True,
    )


def _print_label_counts(row):
    for count in row.get("term_counts", []):
        print(f"    {count['term']} · saved {count['retained']}/{count['matches']} matches · "
              f"indexed {count['indexed']}/{count['eligible']} eligible positions · "
              f"{count['quoted']} with this term in a page excerpt")


def _print_sitemaps(checks, files, coverage, *, terms=False):
    for check in checks:
        print(f"  {check['url']} · {check.get('reason', check['status'])} · "
              f"{check['retained']} eligible maps · {check['withheld']} withheld")
    for row in files:
        print(f"  {row['ref']} · {row['url']} · {row.get('reason', row['status'])} · "
              f"{row.get('examined', 0)} checked · {row.get('matches', 0)} matches · {row['urls']} URLs")
        if terms:
            _print_label_counts(row)
        if row.get("remaining") or row["unindexed_urls"]:
            print(f"    {row.get('remaining', 0)} omitted positions · {row['unindexed_urls']} unindexed URLs")
    if coverage:
        print(f"  Files to visit · {coverage['pending_maps']} pending · {coverage['deferred_maps']} deferred")
        print(f"  Article paths · {coverage['pending_pages']} pending · {coverage['deferred_pages']} deferred")
        print(coverage["boundary"])


def _print_label(row):
    label = " · ".join(filter(None, [
        row["status"], row.get("map_status"), row.get("map_ref"), row.get("change"), row.get("read_status"),
    ]))
    ref = row.get("sitemap") or row["headline"]
    preview = " · " + row["field"] + " · " + row["title"] if row.get("title") else ""
    print(f"[{ref} #{row['rank']}] {label}{preview}")
    for name, field in (("News publication", "news_published"), ("Modified", "lastmod")):
        if row.get(field):
            zone = " (timezone unspecified)" if row.get(field + "_local") else ""
            print(f"  {name} · {row[field]}{zone}")
    for other in row.get("other_labels", []):
        print(f"  {other['field']} · {other['title']}")
    if row.get("not_shown"):
        print("  Outside saved labels · " + ", ".join(row["not_shown"]))
    if row["url"]:
        print("  " + row["url"])
    if row.get("result_id"):
        print("  " + row["result_id"])
    for status, words in row.get("term_checks", {}).items():
        print("  " + status + " · " + ", ".join(words))
    if row.get("excerpt_url"):
        print("  Saved passage on the same page under " + row["excerpt_url"])


def execute(args):
    command = args.command
    if command == "sources":
        data = source_list()
        if args.json:
            print(encoded({"sources": data}))
        else:
            for s in data:
                key = s["setting"]
                status = (
                    ("configured" if s["configured"] else "missing") + " " + key
                    if key
                    else "no key"
                )
                print(f"{s['id']:15} {s['category']:12} {status:32} {s['note']}")
        return 0
    if command == "mcp":
        from .mcp import serve

        return serve(args.allow_provider)
    if command == "plan" and args.previous:
        from .explore import preview_continuation

        plan = preview_continuation(*continuation(args))
        if args.json:
            print(encoded(plan))
        else:
            print(plan["note"])
            print(f"Provider requests · 0 · publisher request bound · {plan['publisher_plan']['request_bound']}")
            print_rounds(plan["publisher_plan"])
            for host in plan["by_host"]:
                state = "stopped" if host["stopped"] else "queued"
                print(f"{host['host']} · {state} · {host['feeds_left']} feeds · "
                      f"{host['maps_left']} maps · {host['pages_left']} articles · {host['pdfs_left']} PDFs")
                if host["check_homepage"]:
                    print("  Check homepage for new links")
                if host["check_map_locations"]:
                    print("  Check declared sitemap locations")
            for item in plan["article_preview"]:
                print(f"[{item['result_id']}] {item['title']} · " + ", ".join(item["target_terms"]))
                print("  " + item["url"])
            print(f"{plan['pages_outside_preview']} known articles outside this preview")
            for pdf in plan["pdf_preview"]:
                print(f"PDF · page {pdf['first_page']} · {pdf['url']}")
        return 0
    if command == "plan":
        plan = preview(search_settings(args))
        publishers = publisher_plan(args)
        if publishers:
            plan["publisher_plan"] = publishers.preview()
        if args.json:
            print(encoded(plan))
        else:
            print(
                f"{plan['jobs_before_live_expansion']} tasks before live expansion, request budget {plan['budget']}"
            )
            if publishers:
                bounds = publishers.preview()
                print_rounds(bounds)
                print(f"Additional publisher requests · at most {bounds['request_bound']} · "
                      + ", ".join(publishers.hosts))
            print("\n".join(plan["web_queries"]))
            if "date_windows" in plan:
                for source, windows in plan["date_windows"]["providers"].items():
                    parts = [f"{w['since'] or '*'}..{w['until'] or '*'}" for w in windows]
                    print(f"{source} · {windows[0]['field']} · {', '.join(parts)}")
                unfiltered = plan["date_windows"]["without_native_filter"]
                if unfiltered:
                    print("Without native filter · " + ", ".join(unfiltered))
        return 0
    if command == "pdf-items":
        from .reader import trusted_host

        data = pdf_page(
            load(args.run), document=args.document, hosts=[trusted_host(h) for h in args.hosts],
            matched_term=args.matched_term, unquoted=args.unquoted, needs_context=args.needs_context,
            needs_ocr=args.needs_ocr, has_ocr=args.has_ocr,
            status=args.status, limit=args.top, offset=args.offset,
        )
        if args.json:
            print(encoded(data))
            return 0
        print(f"{data['total']} PDF documents selected")
        for item in data["items"]:
            pages = f"{item['checked_pages']}/{item.get('pages', '?')}"
            print(f"  {item['id']} · {item['state']} · {pages} pages · {item['url']}")
            if item.get("blank_pages"):
                print(f"    No text on {item['blank_pages']} pages · first pages " + ", ".join(map(str, item["blank_examples"])))
            if item.get("ocr_attempts"):
                print(f"    OCR · {item['ocr_pages']} pages · {item['ocr_weak_pages']} with uncertain words"
                      f" · {item['ocr_failed']} failed attempts · verify against original pages")
            if item.get("ocr_number_pages"):
                print("    OCR numbers differ on pages " + ", ".join(map(str, item["ocr_number_pages"])))
            if item.get("next_context"):
                gap = item["next_context"]
                print(f"    {item['missing_occurrences']} uncovered · {item['edge_occurrences']} near edges"
                      f" · {gap['term']} · page {gap['page']}"
                      f" · #{gap['ordinal']} · use pdfs --recover N with the same source")
                if gap.get("ocr_languages"):
                    print("    OCR languages for this reading · " + " or ".join(gap["ocr_languages"]))
            for origin in item["origins"]:
                print(f"    {origin.get('ref') or origin['source']} · {origin['title']}")
            for check in item.get("term_pages", []):
                tail = f" · first missing #{check['first_unquoted']}" if check["missing"] else ""
                if check["edge"]:
                    tail += f" · {check['edge']} near edges"
                print(f"    {check['term']} · page {check['page']} · {check['quoted']}/{check['total']} in excerpts{tail}")
        for record in data.get("pdf_reads", []):
            print(f"  {record['ref']} · {record['method']} · {record.get('reason', record['status'])}")
            if "ocr" in record:
                scan = record["ocr"]
                for attempt in scan["pages"]:
                    print(f"    OCR {scan['languages']} · {attempt['edge']} px · page {attempt['page']} · {attempt.get('reason', attempt['status'])}"
                          f" · {attempt.get('low_confidence', 0)} uncertain words")
            for term, pages in record.get("matches", {}).items():
                print(f"    {term} · pages " + ", ".join(map(str, pages)))
        if data["next_offset"] is not None:
            print(f"Continue with --offset {data['next_offset']}")
        return 0
    if command == "sitemap-items":
        result = sitemap_page(
            load(args.run), args.sitemap, args.status, limit=args.top, offset=args.offset, queue=args.queue,
            matched_term=args.matched_term,
        )
        if args.json:
            print(encoded(result))
            return 0
        if args.queue:
            print(f"{result['total']} unvisited file and term combinations")
            for row in result["items"]:
                print(f"  {row['map_status']} · {row['url']} · " + ", ".join(row["terms"]))
                print(f"    From {row['via']}")
        else:
            _print_sitemaps(result["checks"], result["files"], result["coverage"], terms=True)
            print(f"{result['total']} saved positions selected")
            for row in result["items"]:
                _print_label(row)
        if result["next_offset"] is not None:
            print(f"Continue with --offset {result['next_offset']}")
        return 0
    if command == "headline-items":
        result = headline_page(
            load(args.run), args.headline, args.status, limit=args.top, offset=args.offset,
            matched_term=args.matched_term,
        )
        if args.json:
            print(encoded(result))
        else:
            for log in result["pages"]:
                print(f"{log['ref']} · {log['url']} · {log.get('reason', log['status'])} · "
                      f"{log.get('examined', 0)} labels checked")
                _print_label_counts(log)
                if log.get("remaining") or log["unindexed_urls"]:
                    print(f"  {log.get('remaining', 0)} omitted positions · {log['unindexed_urls']} unindexed "
                          f"candidate URLs on this page · limit {log['max_matches']}")
            print(f"{result['total']} matching links selected. Check the destination before citing.")
            for row in result["items"]:
                _print_label(row)
            if result["next_offset"] is not None:
                print(f"Continue with --offset {result['next_offset']}")
        return 0
    if command == "feed-items":
        result = item_page(
            load(args.run), args.feed, args.status, limit=args.top, offset=args.offset,
        )
        if args.json:
            print(encoded(result))
        else:
            for log in result["feeds"]:
                print(f"{log['ref']} · {log.get('label') or log['input']} · "
                      f"{log.get('reason', log['status'])} · {log.get('examined', 0)} checked")
            print(f"{result['total']} feed entries selected")
            for row in result["items"]:
                print(f"[{row['feed']} #{row['rank']}] {row['status']} · {row['title']}")
                if row.get("published"):
                    print(f"  {row['date_kind']} {row['published']}")
                if row.get("partial_text"):
                    print("  Only part of this entry was saved. Rescan the feed for new terms")
                if row.get("unread_content"):
                    print("  Content not read · " + row["unread_content"])
                if row["matched"] and not row["hit_ids"]:
                    print("  Matches without a result · " + " / ".join(row["matched"]))
                if row["url"]:
                    print("  " + row["url"])
                for lead in row.get("related", []):
                    print("  Related link · " + lead["text"])
                    if lead["url"]:
                        print("  " + lead["url"])
            if result["next_offset"] is not None:
                print(f"Continue with --offset {result['next_offset']}")
        return 0
    if command == "windows":
        result = window_page(load(args.run).audit, args.offset, args.top)
        if args.json:
            print(encoded(result))
        else:
            print(
                f"{result['total']} date windows · {result['additional_urls']} additional URLs · "
                f"{result['updated_urls']} known URLs with different records"
            )
            print(result["boundary"])
            for row in result["windows"]:
                label = row["batch"] + " · " if row.get("batch") else ""
                print(
                    f"[{row['id']}] {label}{row['source']} · {row['field']} · "
                    f"{row['since'] or '*'}..{row['until'] or '*'} · {row['status']} · "
                    f"{row['urls']} URLs · {row['unresolved']} unresolved · "
                    f"{row['capped']} capped"
                )
            if result["next_offset"] is not None:
                print(f"Continue with --offset {result['next_offset']}")
        return 0
    if command == "leads":
        result = lead_page(
            load(args.run), kind=args.kind, status=args.status, limit=args.top, offset=args.offset,
        )
        if args.json:
            print(encoded(result))
        else:
            print(f"{result['total']} matching leads")
            print(result["boundary"])
            for row in result["leads"]:
                example = row["example"]
                print(f"[{row['kind']} · {row['status']}] {row['term']} · {row['hosts']} hosts")
                if example.get("pdf", {}).get("ocr"):
                    print(f"  OCR · check the original page {example['page']}")
                print(f"  {example['field']} · {example['url']}\n  {example['text']}")
                for text in row["queries"]:
                    print(f"  Query · {text}")
            if any(result["limits"].values()):
                print("Index limits", result["limits"])
            if result["next_offset"] is not None:
                print(f"Continue with --offset {result['next_offset']}")
        return 0
    if command == "mentions":
        result = mentions(
            load(args.run), args.term, also=args.also, scope=args.scope, dates=args.dates, ocr=args.ocr,
            limit=args.top, offset=args.offset, batch=args.batch, change=args.change,
            window=args.window, publication=args.publication, window_only=args.window_only,
            window_change=args.window_change, feed=args.feed, feed_change=args.feed_change,
            publisher_group=args.publisher_group,
        )
        if args.json:
            print(encoded(result))
        else:
            print(
                f"{result['total']} observations · {result['matched_urls']} matching URLs · "
                f"{result['review_urls']} URLs with dates to review"
            )
            for row in result["observations"]:
                origin = f" · {row['batch']} #{row['original_hit']}" if row.get("batch") else ""
                print(f"[{row['result_id']} / {row['hit_id']}{origin}] {row['source']} · {row['url']}")
                if row.get("pdf", {}).get("ocr"):
                    print(f"  OCR · check the original page {row['page']}")
                for field in row["fields"]:
                    location = " · " + field["locator"] if field.get("locator") else ""
                    print(f"  {field['field']} · {field['status']}{location}\n  {field['text']}")
            if result["next_offset"] is not None:
                print(f"Continue with --offset {result['next_offset']}")
        return 0
    if command == "inspect":
        if not 1 <= args.top <= 100 or args.offset < 0:
            raise UsageError("use a nonnegative offset and --top in 1..100")
        doc = load(args.run)
        if args.result_id and (args.detail or args.match or args.sense or args.distinct or args.focus != "all"):
            raise UsageError("use either --id or the filtering options")
        if args.result_id:
            accepts = selection(
                doc, batch=args.batch, change=args.change,
                window=args.window, publication=args.publication, window_only=args.window_only,
                window_change=args.window_change, feed=args.feed, feed_change=args.feed_change,
                headline=args.headline, sitemap=args.sitemap, publisher_group=args.publisher_group,
            )
            found = [h for h in doc.hits if h["result_id"] == args.result_id]
            if not found:
                raise UsageError("unknown result ID")
            items = [h for h in found if accepts(h)]
            print(encoded({"observations": items}, pretty=not args.json))
        else:
            result = page(
                doc, args.top, args.offset, args.match, args.detail, focus=args.focus, sense=args.sense,
                distinct=args.distinct,
                batch=args.batch, change=args.change,
                window=args.window, publication=args.publication, window_only=args.window_only,
                window_change=args.window_change, feed=args.feed, feed_change=args.feed_change,
                headline=args.headline, sitemap=args.sitemap, publisher_group=args.publisher_group,
            )
            if args.json:
                print(encoded(result))
            else:
                print(f"{result['total']} matching URLs")
                for item in result["results"]:
                    print(f"[{item['id']}] {item['title']}\n  {item['url']}")
                    if item.get("matching_hit"):
                        h = item["matching_hit"]
                        address = f"{h['batch']} #{h['original_hit']}" if h.get("batch") else f"#{h['hit_id']}"
                        if h.get("feed"):
                            address += f" · {h['feed']['ref']} #{h['feed']['entry']}"
                        if h.get("headline"):
                            address += f" · {h['headline']['ref']} #{h['headline']['entry']}"
                        if h.get("sitemap"):
                            address += f" · {h['sitemap']['ref']} #{h['sitemap']['entry']}"
                        if h.get("window_id"):
                            address += " · " + h["window_id"]
                        print(f"  {address} · {h['source']} · {h['title']}")
                        if h.get("pdf", {}).get("ocr"):
                            print(f"  OCR · check the original page {h['page']}")
                        print("  " + (h["quote"] or h["snippet"] or h["url"]))
                    if item.get("evidence"):
                        e = item["evidence"]
                        if e.get("pdf", {}).get("ocr"):
                            print(f"  OCR · check the original page {e['page']}")
                        print(f"  {e['source']} · {e['field']} · {e['status']} · {e['text']}")
        return 0
    if command == "verify":
        result = verify(args.run)
        if args.json:
            print(encoded(result))
        else:
            print(result["status"])
            for name, state in result["files"].items():
                print(f"  {state} · {name}")
            print(result["note"])
        return 0 if result["ok"] else 5
    if command == "diff":
        compared = compare(load(args.old), load(args.new))
        if args.json:
            print(encoded(compared))
        else:
            print(compared["note"])
            for key in ("added", "not_seen", "changed_evidence"):
                print(key, len(compared[key]))
                for row in compared[key]:
                    print(" ", row["id"], row["url"])
        return 0
    if not 1 <= args.top <= 100:
        raise UsageError("--top must be 1–100")
    folder = (
        getattr(args, "resume", None)
        or args.out
        or Path("research") / datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    )
    if command == "explore":
        doc = explore_command(args, folder)
    elif command == "search":
        cfg = search_settings(args)
        run = search(
            cfg,
            folder=folder,
            resume=bool(args.resume),
            progress=progress if args.verbose else None,
        )
        doc = analyze(run)
    else:
        if command == "update":
            from . import history

            options = {k: getattr(args, k) for k in (
                "aliases", "details", "sources", "pages", "budget", "refresh"
            )}
            if args.dry_run:
                plan = history.preview(args.runs, **options)
                print(encoded(plan, pretty=not args.json))
                return 0
        if command in ("headlines", "sitemaps", "feeds", "read", "pdfs", "update") and folder.exists() and (
            not folder.is_dir() or any(folder.iterdir())
        ):
            raise UsageError("output directory is not empty")
        if command == "update":
            doc = history.update(args.runs, progress=progress if args.verbose else None, **options)
        elif command == "rebuild":
            doc = load(args.run)
        elif command == "combine":
            from .combine import combine

            doc = combine(args.runs)
        elif command == "pdfs":
            from .pdfs import check_pdfs

            doc = check_pdfs(
                load(args.run), file=args.file, text=args.text, hosts=args.hosts, url=args.url,
                terms=args.terms, pages=args.pages, first=args.first, limit=args.limit, timeout=args.timeout,
                occurrence=args.occurrence, recover=args.recover,
                ocr=args.ocr if args.ocr_all is None else args.ocr_all, ocr_all=args.ocr_all is not None,
            )
        elif command == "sitemaps":
            from .sitemaps import read_sitemaps

            doc = read_sitemaps(
                args.run, urls=args.urls, hosts=args.hosts, snapshots=args.snapshots, terms=args.terms,
                timeout=args.timeout, max_files=args.max_files, max_matches=args.max_matches,
                resume=args.resume_maps,
            )
        elif command == "headlines":
            from .headlines import read_headlines

            doc = read_headlines(
                args.run, urls=args.urls, snapshots=args.snapshots, max_matches=args.max_matches,
                terms=args.terms, timeout=args.timeout,
            )
        elif command == "feeds":
            from .feeds import read_feeds

            doc = read_feeds(
                args.run, files=args.files, urls=args.urls, publishers=args.publishers,
                terms=args.terms,
                keep_all=args.all_entries, timeout=args.timeout, headlines=args.headlines,
            )
        elif command == "read":
            from .reader import read_pages

            doc = read_pages(
                args.run, args.host, limit=args.limit, terms=args.term, timeout=args.timeout,
                headline=args.headline, sitemap=args.sitemap, matched_term=args.matched_term,
            )
        elif command == "demo":
            if args.pdfs:
                doc = pdf_demo()
            elif args.publisher_rounds is not None:
                doc = exploration_demo(args.publisher_rounds)
            elif args.explore:
                doc = exploration_demo()
            elif args.sitemaps:
                doc = sitemap_demo()
            elif args.headlines:
                doc = headline_demo()
            elif args.feeds:
                doc = feed_demo()
            elif args.calendar:
                doc = calendar_demo()
            elif args.discovery:
                doc = discovery_demo()
            else:
                doc = update_demo() if args.update else demo()
        else:
            doc = merge(args.run, args.files)
        fresh(folder)
    export(doc, folder)
    info = summary(doc, args.top)
    info["output"] = str(folder.resolve())
    info["demo"] = bool(doc.audit.get("demo"))
    if args.json:
        print(encoded(info))
    else:
        c = info["counts"]
        print(
            f"{info['topic']} · {c['urls']} URLs · {c['hosts']} hosts · {c['unresolved']} unresolved tasks"
        )
        if update := info.get("history"):
            print(f"Update · {update['reused']} reused · {update['attempts']} requests · "
                  f"{update['new_urls']} new URLs · {update['updated_urls']} updated")
        if vector := info.get("semantic"):
            print(f"MiniLM · {vector['scored']} scored · {vector['unscored']} unscored")
        if review := info.get("corroboration"):
            print(f"Content · {review['distinct']} distinct · {review['copies']} likely copies · "
                  f"{review['conflicts']} differences to check")
        if route := info.get("routing"):
            for key in ("recursive", "compensation"):
                part = route[key]
                print(f"{key} · {part['attempts']} requests · {part['new_urls']} new URLs")
        if focus := info.get("focus"):
            print(f"Focus · {focus['intent']} · {focus['levels']}")
        if adaptive := info.get("adaptive_search"):
            print(f"Adaptive · {adaptive['attempts']} requests · {adaptive['new_urls']} new URLs")
        if "collection" in info:
            for run in info["collection"]["runs"]:
                print(
                    f"  {run['id']} · {run['topic']} · {run['new_urls']} new URLs · "
                    f"{run['updated_urls']} URLs with additional evidence"
                )
        if "exploration" in info:
            visit = info["exploration"]
            if seq := visit.get("sequence"):
                print(f"Publisher rounds {seq['round']}/{seq['limit']} · {seq['reason']} · "
                      f"{seq['total_requests']}/{seq['request_bound']} requests · "
                      f"{seq['new_urls']} new URLs · {seq['new_observations']} new observations · "
                      f"{seq['pdf_reused']} PDF slices from memory")
            origin = ", ".join(visit.get("batches", []))
            label = f"Publisher pass ({origin})" if origin else "Publisher pass"
            print(f"{label} · {visit['new_urls']} new URLs · "
                  f"{visit['new_observations']} new observations")
            for row in visit["by_host"]:
                state = row.get("next_step", "stopped" if row["stopped"] else "remaining")
                print(f"  {row['host']} · {row['pages_with_excerpts']}/{row['reads']} pages with excerpts"
                      f" · {state} · {row['feeds_left']} feeds · {row['maps_left']} maps · "
                      f"{row['pages_left']} articles · {row.get('pdfs_left', 0)} PDFs")
            for check in visit.get("term_checks", []):
                print(f"  {check['term']} · {check['leads']} leads · {check['unopened']} unopened · "
                      f"{check['in_text']} page matches · {check['with_excerpt']} with excerpts")
                if pdf := check.get("pdf"):
                    print(f"    PDF · {pdf['matched_pages']} pages matched · {pdf['quoted_pages']} with excerpts")
        for publisher in info.get("publisher_checks", []):
            print(f"  {publisher['url']} · {publisher.get('reason', publisher['status'])} · "
                  f"{len(publisher['pending'])} pending feeds")
        if info.get("publisher_coverage"):
            stats = info["publisher_coverage"]
            print(f"Publisher additions · {stats['additional_urls']} URLs · "
                  f"{stats['feed_only']} feeds only · {stats['headline_only']} headlines only · "
                  f"{stats['both']} feeds and headlines only")
            if "sitemap_only" in stats:
                print(f"  {stats['sitemap_only']} sitemaps only · {stats['feed_sitemap']} feeds and sitemaps · "
                      f"{stats['headline_sitemap']} headlines and sitemaps · {stats['all_three']} all three")
            print(f"  {stats['additional_with_excerpt']} with excerpts · {stats['additional_with_summary']} summaries · "
                  f"{stats['additional_title_only']} titles only · {stats['additional_link_only']} links only")
        if "pdf_coverage" in info:
            pdfs = info["pdf_coverage"]
            print(f"PDF · {pdfs['documents']} files · {pdfs['excerpts']} excerpts · {pdfs['failed']} failed checks")
            if pdfs.get("ocr_attempts"):
                print(f"  OCR · {pdfs['ocr_recognized']}/{pdfs['ocr_attempts']} attempts returned text"
                      f" · {pdfs['ocr_excerpts']} machine-read excerpts · verify against the original")
            if pdfs.get("ocr_number_pages"):
                print(f"  Verify numbers · {pdfs['ocr_number_pages']} pages differ between OCR readings")
            if pdfs.get("missing_occurrences") or pdfs.get("edge_occurrences"):
                print(f"  {pdfs['missing_occurrences']} outside excerpts · {pdfs['edge_occurrences']} near edges"
                      " · inspect pdf-items RUN --needs-context")
        if "sitemap_coverage" in info:
            _print_sitemaps(info.get("sitemap_checks", []), info.get("sitemaps", []), info["sitemap_coverage"])
        for listing in info.get("headlines", []):
            print(f"  {listing['ref']} · {listing['url']} · {listing.get('reason', listing['status'])} · "
                  f"{listing.get('matches', 0)} matching links · {listing['urls']} candidate URLs")
        for feed in info.get("feeds", []):
            prefix = feed["batch"] + "/" if feed.get("batch") else ""
            print(
                f"  {prefix}{feed['id']} · {feed.get('label') or feed['input']} · "
                f"{feed.get('reason', feed['status'])} · {feed.get('examined', 0)} checked · "
                f"{feed.get('matched', 0)} matched · {feed.get('kept', 0)} kept"
            )
        for detail in info["details"]:
            print(
                f"  {detail['text']} · {detail['urls']} URLs · {detail['with_topic']} with topic · {detail['quoted_urls']} in excerpts"
            )
        for item in info["results"]:
            print(f"[{item['id']}] {item['title']}\n  {item['url']}")
        for gap in info["gaps"]:
            print("!", gap["detail"])
        print(info["boundary"])
        print(folder.resolve() / "report.html")
    if not doc.results:
        return 3
    if args.strict and info["gaps"]:
        return 4
    return 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        args = parser().parse_args(argv)
        with semantic.activate(getattr(args, "encoder", None)):
            return execute(args)
    except KeyboardInterrupt:
        if "explore" in argv[:1]:
            print("Interrupted. For publisher work use explore --from with the last verified "
                  "rounds/NN report and repeat the host names and limits. "
                  "Use search --resume only for the providers directory.", file=sys.stderr)
        else:
            print("Interrupted. Completed search pages can be reused with --resume.", file=sys.stderr)
        return 130
    except (
        ValueError,
        TypeError,
        OSError,
        KeyError,
        IndexError,
        AttributeError,
        RecursionError,
    ) as exc:
        message = (
            str(exc)
            if isinstance(exc, (ValueError, OSError))
            else "invalid or incompatible run data"
        )
        if "--json" in argv:
            print(encoded({"error": message}))
        else:
            print("Error:", message, file=sys.stderr)
        return 2
