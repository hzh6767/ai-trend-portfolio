"""Attribute URLs and evidence to saved searches without conflating their tasks."""

from __future__ import annotations

from collections import Counter, defaultdict

from .catalog import settings
from .details import marked, targets
from .model import short_id, unique

CONTRIBUTIONS = ("new_url", "new_evidence", "repeat")
EVIDENCE_FIELDS = (
    "title", "snippet", "quote", "locator", "publisher", "published", "date_kind", "via",
)


def evidence(hit):
    """Changing a query, rank, timestamp of retrieval or provider alone adds no text."""
    return tuple(hit.get(field, "") for field in EVIDENCE_FIELDS)


def original_key(item, key):
    """Translate a batch-scoped job or task back to its original identifier."""
    raw = item[key]
    return raw.removeprefix(item["batch"] + "/") if item.get("batch") else raw


def scope(item, batch, key=None):
    row = dict(item)
    if key:
        row[key] = batch + "/" + original_key(item, key)
    if key == "task":
        row["original_hit"] = item["original_hit"] if item.get("batch") else item["id"]
        row["original_time_match"] = item.get("original_time_match", item["time_match"])
    row["batch"] = batch
    return row


def additional_batch(metadata, new_hits, new_reads, kind, timestamp):
    """Give later imports and explicitly requested page reads a distinct origin."""
    if not metadata.get("batches"):
        return
    batches = metadata["batches"]
    label = "R" + str(len(batches) + 1)
    key = short_id([batches[-1]["snapshot"], kind, timestamp, new_hits, new_reads], 64)
    metadata["batches"] = [
        *batches,
        {
            "id": label, "kind": kind, "topic": metadata["settings"]["topic"],
            "snapshot": key, "started": timestamp, "finished": timestamp,
            "attempts": 0, "original_hits": len(new_hits), "original_tasks": 0,
        },
    ]
    for number, hit in enumerate(new_hits, 1):
        hit.update(batch=label, original_hit=number, task=label + "/" + hit["task"])
    for record in new_reads:
        record["batch"] = label


def research_context(batches):
    """Recreate all input checklists, including lists longer than a single plan."""
    names, checklist, sites = [], [], []
    overflow = 0
    for batch in batches:
        if batch["kind"] != "search":
            continue
        cfg = settings(**batch["settings"])
        names.extend([cfg.topic, *cfg.aliases])
        sites.extend(cfg.sites)
        core = marked(cfg.topic)[0]
        if len(core) >= 2:
            names.append(core)
        details, omitted = targets(cfg)
        checklist.extend(details)
        overflow += omitted
    return unique(names), unique(checklist), overflow, unique(sites)


def snapshot(doc, fingerprint, files=None):
    a = doc.audit
    return {
        "id": "R1", "kind": "search", "topic": a["settings"]["topic"],
        "settings": a["settings"], "snapshot": fingerprint,
        "started": a["started"], "finished": a["finished"], "attempts": a["attempts"],
        "original_hits": len(doc.hits), "original_tasks": len(a["jobs"]),
        "original_gaps": a["gaps"], "demo": bool(a.get("demo")),
        "indexed_leads": [r["term"] for r in a["leads"]["items"]],
        **({"read_scope": a["read_scope"]} if "read_scope" in a else {}),
        **({"files": files} if files else {}),
    }


def reindex(batches, jobs, hits, results):
    """Keep every observation. Classify changes against strictly earlier inputs."""
    expected = ["R" + str(i + 1) for i in range(len(batches))]
    if [run["id"] for run in batches] != expected:
        raise ValueError("invalid batch order")
    # A local label (R2, #4) is ambiguous as soon as another collection is
    # opened. Identify the ordered snapshots without exposing search terms.
    collection_id = short_id([run["snapshot"] for run in batches], 64)
    tasks = Counter(job.get("batch") for job in jobs)
    labels = set(expected)
    if set(tasks).difference(labels):
        raise ValueError("unknown batch on job")
    members = defaultdict(list)
    by_url = defaultdict(set)
    for hit in hits:
        batch = hit.get("batch")
        if batch not in labels:
            raise ValueError("unknown batch on observation")
        hit["collection_id"] = collection_id
        hit.setdefault("original_time_match", hit["time_match"])
        members[batch].append(hit)
        by_url[hit["result_id"]].add(batch)
    seen, hosts = defaultdict(set), set()
    updated = defaultdict(list)
    rows = []
    locations = {result["id"]: result["host"] for result in results}
    for run in batches:
        label = run["id"]
        items = members[label]
        if (
            len(items) != run["original_hits"] or tasks[label] != run["original_tasks"]
            or any(h.get("original_hit") != i for i, h in enumerate(items, 1))
        ):
            raise ValueError("inconsistent observation or task lineage in " + label)
        variants = defaultdict(set)
        for hit in items:
            key = hit["result_id"]
            version = evidence(hit)
            hit["contribution"] = (
                "new_url" if key not in seen
                else "repeat" if version in seen[key] else "new_evidence"
            )
            variants[key].add(version)
        batch_hosts = {locations[key] for key in variants}
        novel = set(variants).difference(seen)
        changed = {
            key for key in variants.keys() & seen.keys() if variants[key].difference(seen[key])
        }
        for key in changed:
            updated[key].append(label)
        rows.append({
            "id": label, "kind": run["kind"], "topic": run["topic"],
            "hits": len(items), "urls": len(variants), "hosts": len(batch_hosts),
            "new_urls": len(novel), "new_hosts": len(batch_hosts - hosts),
            "updated_urls": len(changed),
            "exclusive_urls": sum(len(by_url[k]) == 1 for k in variants),
            "variants": sum(map(len, variants.values())),
            "new_variants": sum(len(v - seen.get(k, set())) for k, v in variants.items()),
        })
        for key, group in variants.items():
            seen[key].update(group)
        hosts.update(batch_hosts)
    for result in results:
        key = result["id"]
        result["collection_id"] = collection_id
        result["batches"] = [label for label in expected if label in by_url[key]]
        result["updated_in"] = updated[key]
        result["variants"] = len(seen[key])
    return {
        "id": collection_id, "runs": rows, "variants": sum(map(len, seen.values())),
        "evidence_fields": list(EVIDENCE_FIELDS),
        "shared_urls": sum(len(labels) > 1 for labels in by_url.values()),
        "updated_urls": len({key for key, group in updated.items() if group}),
        "note": (
            "Changes follow input order. Repeated text or URLs do not establish independence. "
            "Different evidence can be another snippet, a correction or a metadata change."
        ),
    }


def provenance(hit):
    if "batch" not in hit:
        return {}
    return {key: hit[key] for key in ("collection_id", "batch", "original_hit", "contribution")}


def selection(doc, *, batch="", change=""):
    """Every active filter applies to one observation, never to an entire URL."""
    labels = {b["id"] for b in doc.audit.get("batches", [])}
    if (batch or change) and not labels:
        raise ValueError("batch or change filters require a combined report")
    if batch and batch not in labels:
        raise ValueError("unknown batch. Choose one of " + ", ".join(sorted(labels)))
    if change and change not in CONTRIBUTIONS:
        raise ValueError("unknown change type")

    def accepts(hit):
        return (not batch or hit.get("batch") == batch) and (
            not change or hit.get("contribution") == change
        )

    return accepts
