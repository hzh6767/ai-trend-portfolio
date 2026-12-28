"""Offline import of agent research and change detection between independent runs."""

from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path

from .analysis import Research, assemble
from .batches import additional_batch, evidence
from .catalog import settings
from .integrity import SCHEMA, check_core
from .model import VERSION, clean, language, short_id, utc
from .planner import seeds
from .storage import read_json
from .urls import canonical, safe_url
from .windows import jobs as date_jobs

MAX_LINES = 20000
MAX_LINE = 256 * 1024


def read_lines(path: Path, *, limit=MAX_LINES):
    with path.open("rb") as stream:
        number = 0
        while True:
            raw = stream.readline(MAX_LINE + 1)
            if not raw:
                return
            number += 1
            if number > limit or len(raw) > MAX_LINE:
                raise ValueError(f"{path.name}:{number} exceeds the import limit")
            if not raw.strip():
                continue
            try:
                row = json.loads(raw)
            except (ValueError, UnicodeError, RecursionError) as exc:
                raise ValueError(f"{path.name}:{number} is not a JSON object") from exc
            if not isinstance(row, dict):
                raise ValueError(f"{path.name}:{number} must be an object")
            yield number, row


def text_field(row, key, size, default=""):
    value = row.get(key, default)
    if not isinstance(value, str) or len(value) > size:
        raise ValueError(f"{key} must be text of at most {size} characters")
    return clean(value, size)


def external_hit(row: dict, topic: str, number: int) -> dict:
    url = safe_url(row.get("url", ""))
    source = text_field(row, "source", 48, "native")
    title = text_field(row, "title", 500)
    if not url or not title:
        raise ValueError("a public HTTP(S) url and title are required")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,48}", source):
        raise ValueError("source must be a short identifier")
    query = text_field(row, "query", 600, topic) or topic
    rank = row.get("rank", number)
    if type(rank) is not int or not 1 <= rank <= 1_000_000:
        raise ValueError("rank must be a positive integer")
    quote = text_field(row, "quote", 2000)
    locator = text_field(row, "locator", 360)
    if quote and not locator:
        raise ValueError("include a locator such as a section or page number with a quote")
    return {
        "url": url,
        "title": title,
        "snippet": text_field(row, "snippet", 1200),
        "publisher": text_field(row, "publisher", 200),
        "published": text_field(row, "published", 32),
        "date_kind": "published",
        "via": "",
        "query": query,
        "lang": language(query),
        "angle": "external",
        "source": "external/" + source,
        "category": "external",
        "rank": rank,
        "page": 1,
        "fetched_at": utc(),
        "task": "external/" + short_id([source, query]),
        "kind": "user_excerpt" if quote else "external_result",
        "quote": quote,
        "locator": locator,
    }


def supplementary_count(hits: list[dict]) -> int:
    return sum(h.get("category") in ("page", "document", "external", "feed", "headline", "sitemap") for h in hits)


def _check_windows(audit, cfg):
    """Bind saved provider fields to the specific task in the original plan."""
    originals = {b["id"]: b["settings"] for b in audit.get("batches", []) if b["kind"] == "search"}
    expected = {}
    for row in audit["jobs"]:
        if "window" not in row and row.get("origin") != "date_filter":
            continue
        label = row.get("batch", "")
        if label not in expected:
            if label not in originals and (label or originals):
                raise ValueError("unknown batch on date search")
            original = settings(**originals[label]) if label else cfg
            prefix = label + "/" if label else ""
            first = date_jobs(original, seeds(original))
            expected[label] = {
                prefix + job.key: job
                for page in range(1, original.pages + 1)
                for job in (replace(t, page=page) for t in first)
            }
        task = expected[label].get(row.get("key"))
        if task is None or any(row.get(k) != v for k, v in task.dump().items() if k != "key"):
            raise ValueError("invalid saved date search task")


def load(folder: Path, *, require_manifest=False) -> Research:
    checked = check_core(folder)
    if require_manifest and not checked:
        raise ValueError("this operation requires a report with a manifest. Check legacy data before rebuilding it")
    audit = read_json(folder / "audit.json")
    if not isinstance(audit, dict) or audit.get("version") != VERSION:
        raise ValueError("unsupported report version")
    if "manifest_version" in audit and (not checked or audit.pop("manifest_version") != SCHEMA):
        raise ValueError("incomplete report · missing or incompatible manifest.json")
    cfg = settings(**audit["settings"])
    _check_windows(audit, cfg)
    expected = audit["counts"]["hits"]
    if type(expected) is not int or expected < 0:
        raise ValueError("invalid saved hit count")
    # The external import cap does not apply to a search's own provider rows.
    # Read at most the number promised by the saved report, plus one to catch surplus.
    hits = [row for _, row in read_lines(folder / "hits.jsonl", limit=expected + 1)]
    if len(hits) != expected:
        raise ValueError("incomplete hits file")
    for h in hits:
        if not safe_url(h.get("url")) or (h.get("via") and not safe_url(h["via"])):
            raise ValueError("invalid hit link")
    return assemble(cfg, audit, hits)


def merge(folder: Path, files: list[Path]) -> Research:
    """All input is checked before creating a new output directory."""
    base = load(folder)
    cfg = settings(**base.audit["settings"])
    hits = list(base.hits)
    previous = supplementary_count(hits)
    total = 0
    for path in files:
        for n, row in read_lines(path):
            try:
                hit = external_hit(row, cfg.topic, n)
            except ValueError as exc:
                raise ValueError(f"{path.name}:{n} {exc}") from exc
            hits.append(hit)
            total += 1
            if previous + total > MAX_LINES:
                raise ValueError("too many supplementary records")
    if not total:
        raise ValueError("no external records to merge")
    audit = {**base.audit, "merged_at": utc()}
    additional_batch(audit, hits[len(base.hits):], [], "merge", audit["merged_at"])
    return assemble(cfg, audit, hits)


def compare(old: Research, new: Research) -> dict:
    def index(doc):
        return {x["url"]: x for x in doc.results}

    def fingerprints(doc):
        data = {}
        for h in doc.hits:
            key = canonical(h["url"])
            data.setdefault(key, set()).add(evidence(h))
        return data

    before, after = index(old), index(new)
    left, right = fingerprints(old), fingerprints(new)

    def brief(x):
        return {k: x[k] for k in ("id", "title", "url", "sources")}

    added = [brief(v) for u, v in after.items() if u not in before]
    missing = [brief(v) for u, v in before.items() if u not in after]
    changed = [brief(v) for u, v in after.items() if u in left and left[u] != right[u]]
    return {
        "old_topic": old.audit["settings"]["topic"],
        "new_topic": new.audit["settings"]["topic"],
        "added": added,
        "not_seen": missing,
        "changed_evidence": changed,
        "note": "A missing result may reflect ranking, coverage or a failed request. It does not establish removal.",
    }
