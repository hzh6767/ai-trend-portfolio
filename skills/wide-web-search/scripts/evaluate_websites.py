"""Measure retrieval of known public domains. Reads saved runs unless --fetch is explicit."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from wide_web_search.analysis import analyze, assemble, on_site  # noqa: E402
from wide_web_search.catalog import SOURCES, settings  # noqa: E402
from wide_web_search.engine import search  # noqa: E402
from wide_web_search.exchange import load  # noqa: E402
from wide_web_search.render import export  # noqa: E402
from wide_web_search.urls import domain  # noqa: E402

PROVIDERS = ("wikipedia", "wiki-links", "wikidata", "wikinews", "hn", "wiby")


def position(doc, host):
    return next((r["position"] for r in doc.results if on_site(r["url"], host)), None)


def measure(doc, host):
    """Ablation on the same responses, keeping entity search and all other hits."""
    cfg = settings(**doc.audit["settings"])
    jobs = [j for j in doc.audit["jobs"] if j["angle"] != "website"]
    hits = [dict(h) for h in doc.hits if h["kind"] != "website_candidate"]
    control = assemble(cfg, {**doc.audit, "jobs": jobs}, hits)
    return {
        "topic": cfg.topic,
        "target": host,
        "without_sites": position(control, host),
        "with_sites": position(doc, host),
        "requests": doc.audit["attempts"],
        "errors": doc.audit["counts"]["errors"],
        "unresolved": doc.audit["counts"]["unresolved"],
    }


def totals(values):
    matched = [x for x in values if x]
    return {
        "found": len(matched),
        "in_top_5": sum(x <= 5 for x in matched),
        "in_top_10": sum(x <= 10 for x in matched),
        "mean_reciprocal_rank": round(sum(1 / x for x in matched) / len(values), 4),
    }


def evaluate(targets, folder, fetch=False):
    """Check saved data by topic. A new collection uses only keyless services."""
    if not isinstance(targets, list) or not 1 <= len(targets) <= 50:
        raise ValueError("Expected a list of 1 to 50 public targets")
    plan = []
    for index, (lang, topic, host) in enumerate(targets):
        if domain(host) != host:
            raise ValueError(f"Expected a normalized domain at row {index + 1}")
        cfg = settings(
            topic,
            mode="quick",
            sources=PROVIDERS,
            languages=[lang, "zh" if lang == "en" else "en"],
            pages=1,
            page_size=10,
            budget=9,
            timeout=13,
            retries=0,
            deadline=44,
        )
        plan.append((cfg, host, folder / str(index)))
    records = []
    pacing = {}
    original = {key: SOURCES[key] for key in PROVIDERS}
    try:
        for name, source in original.items():
            SOURCES[name] = replace(source, interval=max(source.interval, 4))
        for cfg, host, path in plan:
            if (path / "audit.json").is_file():
                doc = load(path)
                if settings(**doc.audit["settings"]).identity() != cfg.identity():
                    raise ValueError(f"Search settings do not match target in {path}")
            elif fetch:
                print(f"Collecting target {len(records) + 1} of {len(plan)}", file=sys.stderr)
                doc = analyze(search(cfg, folder=path, pacing=pacing))
                export(doc, path)
            else:
                raise ValueError(f"No saved search at {path}. Use --fetch for public requests.")
            records.append(measure(doc, host))
    finally:
        SOURCES.update(original)
    return {
        "topics": len(records),
        "without_sites": totals([r["without_sites"] for r in records]),
        "with_sites": totals([r["with_sites"] for r in records]),
        "records": records,
        "scope": "Only expected domain occurrence and first rank are measured. Neither relevance of every link nor total web recall can be inferred.",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--runs", type=Path, required=True, help="One numbered run directory per target"
    )
    parser.add_argument("--targets", type=Path, default=ROOT / "examples" / "website-targets.json")
    parser.add_argument(
        "--fetch",
        action="store_true",
        help="Send missing public topics to the six listed providers",
    )
    args = parser.parse_args()
    try:
        result = evaluate(
            json.loads(args.targets.read_text(encoding="utf-8")), args.runs, args.fetch
        )
    except (OSError, ValueError, TypeError, KeyError) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=True, indent=2))
