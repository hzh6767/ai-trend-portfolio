"""Combine independently saved reports offline, retaining each original observation."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict
from pathlib import Path

from .analysis import Research, assemble
from .batches import scope, snapshot
from .catalog import settings
from .exchange import load
from .integrity import CORE, MANIFEST
from .model import VERSION, short_id, unique, utc
from .semantic import REVISION
from .storage import read_json


def _publisher_history(audit, labels, offset):
    """Preserve input-local counts and move passage links into the combined hit list."""
    for original in audit.get("explorations", []):
        visit = deepcopy(original)
        visit["imported"] = True
        visit["batches"] = [labels[old] for old in original.get("batches", labels)]
        for row in visit["term_checks"]:
            for reference in row["excerpts"] + row.get("pdf", {}).get("excerpts", []):
                reference["hit_id"] += offset
        yield visit


def combine_documents(inputs) -> Research:
    """Consume (Research, verified file measurements or None) pairs in input order."""
    batches, hits, jobs, reads, feeds = [], [], [], [], []
    known = set()
    terms, followups = {}, {}
    checks, headlines, map_checks, maps, visits = [], [], [], [], []
    pdf_reads = []
    vector_scores = {}
    input_count = 0
    for doc, files in inputs:
        input_count += 1
        audit = doc.audit
        # Score IDs bind both the exact query set and the representative text.
        # assemble() discards stale IDs and avoids single-query bias across topics.
        if (vector := audit.get("semantic")) and vector["revision"] == REVISION:
            vector_scores.update(vector["scores"])
        incoming = audit.get("batches")
        if not incoming:
            token = short_id(files or [doc.audit, doc.hits], 64)
            incoming = [snapshot(doc, token, files)]
        labels = {}
        for part in incoming:
            identity = part["snapshot"]
            if identity in known:
                raise ValueError(
                    f"input {input_count} repeats an existing snapshot. Supply each original only once"
                )
            known.add(identity)
            label = "R" + str(len(batches) + 1)
            labels[part["id"]] = label
            batches.append({**part, "id": label})

        def remap(row, field=None, index=labels):
            return scope(row, index[row.get("batch", "R1")], field)

        visits.extend(_publisher_history(audit, labels, len(hits)))
        hits.extend(remap(hit, "task") for hit in doc.hits)
        jobs.extend(remap(job, "key") for job in audit["jobs"])
        pdf_reads.extend(remap(row) for row in audit.get("pdf_reads", []))
        reads.extend(remap(read) for read in audit.get("reads", []))
        feeds.extend(remap(log) for log in audit.get("feeds", []))
        checks.extend(remap(check) for check in audit.get("publisher_checks", []))
        headlines.extend(remap(row) for row in audit.get("headlines", []))
        maps.extend(remap(row) for row in audit.get("sitemaps", []))
        map_checks.extend(remap(row) for row in audit.get("sitemap_checks", []))
        for group, index in (("terms", terms), ("followups", followups)):
            for item in audit[group]:
                index.setdefault((item["text"], item["lang"]), item)
    if input_count < 2:
        raise ValueError("combine needs at least two different saved searches")
    originals = [part["settings"] for part in batches if part["kind"] == "search"]
    if not originals:
        raise ValueError("missing original search settings")
    # The first study names this report. Keep all topics, languages and checklists.
    options = dict(originals[0])
    for key in ("sources", "languages"):
        options[key] = unique(name for cfg in originals for name in cfg[key])
    mixed_dates = len({(cfg["since"], cfg["until"]) for cfg in originals}) > 1
    if mixed_dates:
        options.update(since="", until="", date_windows="auto")
    cfg = settings(**options)
    metadata = {
        "version": VERSION, "settings": asdict(cfg), "batches": batches,
        "combined_at": utc(), "mixed_dates": mixed_dates,
        "started": min(r["started"] for r in batches),
        "finished": max(r["finished"] for r in batches),
        "attempts": sum(r["attempts"] for r in batches),
        "jobs": jobs, "terms": list(terms.values()), "followups": list(followups.values()),
        **({"reads": reads} if reads else {}),
        **({"pdf_reads": pdf_reads} if pdf_reads else {}),
        **({"explorations": visits} if visits else {}),
        **({"feeds": feeds} if feeds else {}),
        **({"publisher_checks": checks} if checks else {}),
        **({"headlines": headlines} if headlines else {}),
        **({"sitemaps": maps} if maps else {}),
        **({"sitemap_checks": map_checks} if map_checks else {}),
        **({"demo": True} if any(r.get("demo") for r in batches) else {}),
    }
    if vector_scores:
        metadata["semantic"] = {"revision": REVISION, "scores": vector_scores}
    return assemble(cfg, metadata, hits)


def combine(folders: list[Path]) -> Research:
    """Only the checked core files are used. Derived reports can be regenerated."""
    def verified():
        for folder in folders:
            doc = load(folder, require_manifest=True)
            raw = read_json(folder / MANIFEST)["files"]
            yield doc, {name: raw[name] for name in CORE}

    return combine_documents(verified())
