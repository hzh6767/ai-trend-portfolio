"""Command line entry point. Machine output goes only to stdout."""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .analysis import analyze
from .batches import CONTRIBUTIONS, selection
from .catalog import settings, source_list
from .demo import calendar_demo, demo, discovery_demo, feed_demo, headline_demo, update_demo
from .engine import search
from .exchange import compare, load, merge
from .feed_index import ITEM_FILTERS, item_page
from .headline_index import FILTERS as HEADLINE_FILTERS
from .headline_index import PUBLISHER_GROUPS
from .headline_index import item_page as headline_page
from .headline_parser import MAX_MATCHES
from .integrity import verify
from .leads import KINDS, STATES, lead_page
from .mentions import SCOPES, mentions
from .model import MODES, PUBLICATION
from .planner import preview
from .render import export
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
        ("read", "Read public HTML on explicitly trusted result hosts and save short excerpts"),
        ("headline-items", "Review saved publisher link labels and reading progress offline"),
        ("headlines", "Find unopened links on selected publisher pages or local HTML snapshots"),
        ("feed-items", "Inspect saved feed entries, including omissions and reasons offline"),
        ("feeds", "Check selected publisher feeds or local RSS, Atom and JSON Feed files"),
        ("merge", "Add native-search results or excerpts from JSONL offline"),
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
        if operation == "mcp":
            cmd.add_argument(
                "--allow-provider",
                action="append",
                default=[],
                help="Allow a configured optional provider by ID, only if a tool asks for it",
            )
            continue
        cmd.add_argument("--json", action="store_true", help="Print one JSON object")
        if operation in ("plan", "search"):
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
                ("budget", int, "Maximum requests this invocation, including retries (1–400)"),
                ("pages", int, "Maximum pages for each base term (1–8)"),
                (
                    "page-size",
                    int,
                    "Requested page size (1–20). Fixed-size feeds can return up to 100",
                ),
                ("retries", int, "Retries on temporary failures (0–2)"),
                ("workers", int, "Concurrent services (1–8)"),
                ("timeout", float, "Socket timeout in seconds (1–60)"),
                ("deadline", float, "Soft wall time limit in seconds (1–1200)"),
            ):
                cmd.add_argument("--" + key, type=kind, help=label)
        if operation == "search":
            cmd.add_argument(
                "--resume", type=Path, help="Continue an earlier run, retaining its settings"
            )
            cmd.add_argument(
                "--verbose", action="store_true", help="Show per-task progress on stderr"
            )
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
        if operation in ("search", "demo", "merge", "read", "feeds", "headlines", "rebuild", "combine"):
            output_options(cmd)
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
                             help="Select URLs by discovery across feeds and publisher lists combined")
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
            cmd.add_argument("--id", dest="result_id", help="Return all observations for one W… ID")
            cmd.add_argument("--top", type=int, default=12)
            cmd.add_argument("--offset", type=int, default=0)
        if operation == "diff":
            cmd.add_argument("old", type=Path)
            cmd.add_argument("new", type=Path)
    return p


def search_settings(args):
    saved = {}
    if getattr(args, "resume", None):
        if args.out:
            raise UsageError("use either --resume or --out")
        saved = read_json(args.resume / "run.json")["settings"]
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
    supplied = {k: getattr(args, k) for k in keys if getattr(args, k) is not None}
    if "topic" not in supplied and not saved:
        raise UsageError("supply a topic or --resume directory")
    return settings(**{**saved, **supplied})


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
    if command == "plan":
        plan = preview(search_settings(args))
        if args.json:
            print(encoded(plan))
        else:
            print(
                f"{plan['jobs_before_live_expansion']} tasks before live expansion, request budget {plan['budget']}"
            )
            print("\n".join(plan["web_queries"]))
            if "date_windows" in plan:
                for source, windows in plan["date_windows"]["providers"].items():
                    parts = [f"{w['since'] or '*'}..{w['until'] or '*'}" for w in windows]
                    print(f"{source} · {windows[0]['field']} · {', '.join(parts)}")
                unfiltered = plan["date_windows"]["without_native_filter"]
                if unfiltered:
                    print("Without native filter · " + ", ".join(unfiltered))
        return 0
    if command == "headline-items":
        result = headline_page(
            load(args.run), args.headline, args.status, limit=args.top, offset=args.offset,
        )
        if args.json:
            print(encoded(result))
        else:
            for log in result["pages"]:
                print(f"{log['ref']} · {log['url']} · {log.get('reason', log['status'])} · "
                      f"{log.get('examined', 0)} labels checked")
                if log.get("remaining") or log["unindexed_urls"]:
                    print(f"  {log.get('remaining', 0)} omitted positions · {log['unindexed_urls']} unindexed "
                          f"candidate URLs on this page · limit {log['max_matches']}")
            print(f"{result['total']} matching links selected. Check the destination before citing.")
            for row in result["items"]:
                label = " · ".join(filter(None, [row["status"], row.get("change"), row.get("read_status")]))
                print(f"[{row['headline']} #{row['rank']}] {label} · {row['field']} · {row['title']}")
                for other in row.get("other_labels", []):
                    print(f"  {other['field']} · {other['title']}")
                if row["not_shown"]:
                    print("  Outside saved labels · " + ", ".join(row["not_shown"]))
                if row["url"]:
                    print("  " + row["url"])
                if row.get("result_id"):
                    print("  " + row["result_id"])
                for status, words in row.get("term_checks", {}).items():
                    print("  " + status + " · " + ", ".join(words))
                if row.get("excerpt_url"):
                    print("  Saved passage on the same page under " + row["excerpt_url"])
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
            load(args.run), args.term, also=args.also, scope=args.scope, dates=args.dates,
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
        if args.result_id and (args.detail or args.match):
            raise UsageError("use either --id or the filtering options")
        if args.result_id:
            accepts = selection(
                doc, batch=args.batch, change=args.change,
                window=args.window, publication=args.publication, window_only=args.window_only,
                window_change=args.window_change, feed=args.feed, feed_change=args.feed_change,
                headline=args.headline, publisher_group=args.publisher_group,
            )
            found = [h for h in doc.hits if h["result_id"] == args.result_id]
            if not found:
                raise UsageError("unknown result ID")
            items = [h for h in found if accepts(h)]
            print(encoded({"observations": items}, pretty=not args.json))
        else:
            result = page(
                doc, args.top, args.offset, args.match, args.detail,
                batch=args.batch, change=args.change,
                window=args.window, publication=args.publication, window_only=args.window_only,
                window_change=args.window_change, feed=args.feed, feed_change=args.feed_change,
                headline=args.headline, publisher_group=args.publisher_group,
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
                        if h.get("window_id"):
                            address += " · " + h["window_id"]
                        print(f"  {address} · {h['source']} · {h['title']}")
                        print("  " + (h["quote"] or h["snippet"] or h["url"]))
                    if item.get("evidence"):
                        e = item["evidence"]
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
    if command == "search":
        cfg = search_settings(args)
        run = search(
            cfg,
            folder=folder,
            resume=bool(args.resume),
            progress=progress if args.verbose else None,
        )
        doc = analyze(run)
    else:
        if command == "rebuild":
            doc = load(args.run)
        elif command == "combine":
            from .combine import combine

            doc = combine(args.runs)
        elif command == "headlines":
            from .headlines import read_headlines

            if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
                raise UsageError("output directory is not empty")
            doc = read_headlines(
                args.run, urls=args.urls, snapshots=args.snapshots, max_matches=args.max_matches,
                terms=args.terms, timeout=args.timeout,
            )
        elif command == "feeds":
            from .feeds import read_feeds

            if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
                raise UsageError("output directory is not empty")
            doc = read_feeds(
                args.run, files=args.files, urls=args.urls, publishers=args.publishers,
                terms=args.terms,
                keep_all=args.all_entries, timeout=args.timeout, headlines=args.headlines,
            )
        elif command == "read":
            from .reader import read_pages

            if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
                raise UsageError("output directory is not empty")
            doc = read_pages(
                args.run, args.host, limit=args.limit, terms=args.term, timeout=args.timeout,
                headline=args.headline,
            )
        elif command == "demo":
            if args.headlines:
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
        if "collection" in info:
            for run in info["collection"]["runs"]:
                print(
                    f"  {run['id']} · {run['topic']} · {run['new_urls']} new URLs · "
                    f"{run['updated_urls']} URLs with additional evidence"
                )
        for publisher in info.get("publisher_checks", []):
            print(f"  {publisher['url']} · {publisher.get('reason', publisher['status'])} · "
                  f"{len(publisher['pending'])} pending feeds")
        if info.get("publisher_coverage"):
            stats = info["publisher_coverage"]
            print(f"Publisher additions · {stats['additional_urls']} URLs · "
                  f"{stats['feed_only']} feeds only · {stats['headline_only']} headlines only · "
                  f"{stats['both']} found by both")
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
        return execute(parser().parse_args(argv))
    except KeyboardInterrupt:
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
