"""Extend verified search reports without attributing an old hit to a new request.

Reconstruct the successful provider pages in a private, temporary checkpoint.
The normal planner can then use their suggestions, cursors and evidence while
spending its budget on open work. Only fresh requests enter the next batch.
"""

from __future__ import annotations

import math
import tempfile
import time
from collections import Counter, defaultdict
from dataclasses import fields, replace
from pathlib import Path

from .analysis import Research, analyze
from .batches import original_key
from .catalog import settings
from .combine import combine_documents
from .endpoints import target_language
from .engine import search, service
from .exchange import load
from .integrity import CORE, MANIFEST
from .model import CURSOR_SOURCES, Entity, Item, Question, Task, Window, short_id, unique
from .storage import Checkpoints, read_json
from .transport import fetch

SUCCESS = ("ok", "empty")
ITEM_FIELDS = tuple(field.name for field in fields(Item))


def _read(folders):
    """Use the first input's active scope, never a union of unrelated provider lists."""
    if isinstance(folders, (str, Path)):
        folders = [folders]
    if not folders:
        raise ValueError("supply at least one verified search report")
    inputs = []
    for folder in folders:
        path = Path(folder)
        doc = load(path, require_manifest=True)
        files = read_json(path / MANIFEST)["files"]
        inputs.append((doc, {name: files[name] for name in CORE}))
    first, files = inputs[0]
    audit = first.audit
    scope = audit["settings"]
    if audit.get("batches"):
        # A later offline combine keeps the batches but does not copy the
        # top-level update summary. Only inherit updates of the first study.
        studies = [b for b in audit["batches"] if b["kind"] == "search"]
        first_study = studies[0]
        scope = first_study["settings"]
        for batch in studies[1:]:
            if batch.get("history_root") == first_study["snapshot"]:
                scope = batch["settings"]
    scope = audit.get("history", {}).get("settings", scope)
    if len(inputs) == 1:
        return first, files, scope
    return combine_documents(inputs), None, scope


def _settings(scope, aliases=(), details=(), sources=None, pages=None, budget=None):
    options = dict(scope)
    for key, values in (("aliases", aliases), ("details", details)):
        if values is None:
            continue
        if not isinstance(values, (tuple, list)) or not all(isinstance(v, str) for v in values):
            raise ValueError(f"{key} must be a list of strings")
        options[key] = unique([*scope.get(key, []), *values])
    for key, value in (("sources", sources), ("pages", pages), ("budget", budget)):
        if value is not None:
            options[key] = value
    return settings(**options)


def _task(row):
    """Generate checkpoint names locally. A saved job key is never used as a file path."""
    question = Question(row["text"], row["lang"], row["angle"], row["origin"])
    entity = Entity(**row["entity"]) if row.get("entity") else None
    window = Window(**row["window"]) if row.get("window") else None
    task = Task(row["source"], question, row["page"], row["size"], entity, window=window)
    if task.key != original_key(row, "key"):
        raise ValueError("invalid provider task identity in search history")
    return task


def _restore(base, cfg, cache, refresh):
    """Keep the latest compatible chain of pages and all unexpired service pauses."""
    pauses = {}
    chains = defaultdict(dict)
    groups = {service(s) for s in cfg.sources}
    original = {
        b["id"]: b["settings"] for b in base.audit.get("batches", []) if b["kind"] == "search"
    }
    now = time.time()
    for row in base.audit["jobs"]:
        source = row["source"]
        group = service(source)
        if group not in groups:
            continue
        until = max(row.get("next_request", 0), row.get("not_before", 0))
        if not math.isfinite(until):
            raise ValueError("invalid provider pause in search history")
        if until > now:
            prior, reason = pauses.get(group, (0, ""))
            if row.get("stop") and row.get("not_before", 0) > now:
                reason = row["reason"]
            pauses[group] = max(prior, until), reason
        if (
            refresh
            or row["status"] not in SUCCESS
            or source not in cfg.sources
            or row["size"] != cfg.page_size
            or not 1 <= row["page"] <= cfg.pages
            or row["lang"] not in cfg.languages
        ):
            continue
        saved = original.get(row.get("batch"), base.audit["settings"])
        # These APIs also send a target language for translation.
        if (
            source in ("wikipedia", "wikidata")
            and not row.get("entity")
            and target_language(row["lang"], saved["languages"])
            != target_language(row["lang"], cfg.languages)
        ):
            continue
        task = _task(row)
        chain = chains[replace(task, page=1).key]
        if task.page > 1:
            previous = chain.get(task.page - 1)
            if not previous or not previous[1].get("more"):
                continue
            if source in CURSOR_SOURCES and (
                previous[1].get("cursor") != row.get("requested_cursor")
            ):
                continue
        # A refresh can change result order even if the numerical offset
        # stays the same. Never attach stale later pages to a new first page.
        for page in list(chain):
            if page >= task.page:
                del chain[page]
        chain[task.page] = (task, row)

    for group, (until, reason) in pauses.items():
        cache.pause(group, until, reason)
    selected = {row["key"]: (task, row) for c in chains.values() for task, row in c.values()}
    items = defaultdict(list)
    for hit in base.hits:
        if hit["task"] in selected:
            items[hit["task"]].append({k: hit[k] for k in ITEM_FIELDS if k in hit})
    for key, (task, row) in selected.items():
        if len(items[key]) != row["count"]:
            raise ValueError("inconsistent provider hit count in search history")
        data = {k: v for k, v in row.items() if k not in ("batch", "count")}
        cache.save({**data, "key": task.key, "items": items[key]})


def _offline(*_):
    raise AssertionError("offline history preview cannot contact providers")


def _run(base, cfg, refresh, preview_only, fetcher, progress):
    if not isinstance(refresh, bool):
        raise ValueError("refresh must be boolean")
    # Neither an original run folder nor its .checkpoint is needed or changed.
    with tempfile.TemporaryDirectory(prefix="wws-history-") as temp:
        folder = Path(temp)
        _restore(base, cfg, Checkpoints(folder, cfg, False), refresh)
        # The scheduler checks its budget before submitting any work. The
        # offline fetcher also fails closed if that invariant ever changes.
        plan = replace(cfg, budget=0) if preview_only else cfg
        run = search(plan, folder=folder, resume=True, fetcher=fetcher, progress=progress)
        return analyze(replace(run, settings=cfg))


def _summary(base, active, refresh, preview_only):
    cfg = active.audit["settings"]
    jobs = active.audit["jobs"]
    reused = [j for j in jobs if j.get("cached") and j["status"] in SUCCESS]
    pending = []
    for job in jobs:
        if job["status"] in SUCCESS or job.get("reason") == "no_more":
            continue
        fields = ("source", "text", "lang", "page", "angle", "window", "reason")
        item = {k: job[k] for k in fields if k in job}
        if preview_only and item["reason"] == "budget":
            item["reason"] = "planned"
        pending.append(item)
    return {
        "topic": cfg["topic"],
        "terms": [cfg["topic"], *cfg["aliases"]],
        "sources": list(cfg["sources"]),
        "details": list(cfg["details"]),
        "pages": cfg["pages"],
        "budget": cfg["budget"],
        "refresh": refresh,
        "preview": preview_only,
        "previous_batches": len(base.audit.get("batches", [])) or 1,
        "reused": len(reused),
        "reused_empty": sum(r["status"] == "empty" for r in reused),
        "attempts": active.audit["attempts"],
        "pending": len(pending),
        "pending_reasons": dict(Counter(x["reason"] for x in pending)),
        "pending_tasks": pending[:50],
        "capped": active.audit["counts"]["capped"],
        "batch": "",
        "new_hits": 0,
        "new_urls": 0,
        "updated_urls": 0,
        "settings": cfg,
        "note": (
            "Offline estimate. Live responses can change follow-ups and pagination."
            if preview_only
            else "Pending tasks and page limits refer to this update. Past failures remain in the audit."
        ),
    }


def _append(base, measurements, active, info):
    """Namespace fresh observations once, preserving ranks from their complete page chain."""
    jobs = [j for j in active.audit["jobs"] if j["attempts"]]
    if not jobs:
        return base
    keys = {j["key"] for j in jobs}
    added = (hit for hit in active.hits if hit["task"] in keys)
    hits = [{**h, "id": i} for i, h in enumerate(added, 1)]
    # Bind the batch to its parent even for identical refreshes in the same
    # second. Repeated evidence is retained and labelled by reindex().
    parent = base.audit.get("collection", {}).get("id") or short_id(measurements, 64)
    delta = Research({**active.audit, "jobs": jobs, "parent": parent}, hits, [])
    doc = combine_documents([(base, measurements), (delta, None)])
    batches = doc.audit["batches"]
    batches[-1].update(
        history_root=batches[0]["snapshot"], refresh=info["refresh"], reused=info["reused"]
    )
    last = doc.audit["collection"]["runs"][-1]
    info.update(
        batch=last["id"],
        new_hits=last["hits"],
        new_urls=last["new_urls"],
        updated_urls=last["updated_urls"],
    )
    return doc


def preview(folders, *, refresh=False, **options) -> dict:
    """Preview the next pass, including reusable pages and a sample of open tasks."""
    base, _, scope = _read(folders)
    cfg = _settings(scope, **options)
    active = _run(base, cfg, refresh, True, _offline, None)
    return _summary(base, active, refresh, True)


def update(folders, *, refresh=False, progress=None, fetcher=None, **options) -> Research:
    """Fuse verified reports and run one bounded pass. Export the result to a new folder."""
    base, files, scope = _read(folders)
    cfg = _settings(scope, **options)
    active = _run(base, cfg, refresh, False, fetch if fetcher is None else fetcher, progress)
    info = _summary(base, active, refresh, False)
    doc = _append(base, files, active, info)
    doc.audit["history"] = info
    return doc
