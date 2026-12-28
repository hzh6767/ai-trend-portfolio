"""Attribute URLs and evidence to saved searches without conflating their tasks."""

from __future__ import annotations

import re
from collections import Counter, defaultdict

from .details import marked, targets
from .headline_index import PUBLISHER_GROUPS
from .headline_index import select as select_headline
from .model import PUBLICATION, short_id, unique
from .sitemap_index import select as select_sitemap

CONTRIBUTIONS = ("new_url", "new_evidence", "repeat")
EVIDENCE_FIELDS = (
    "title", "snippet", "quote", "locator", "publisher", "published", "date_kind", "via",
)


def evidence(hit):
    """Changing a query, rank, timestamp of retrieval or provider alone adds no text."""
    # A feed's local F-number and entry position can change on every import.
    # Keep that address for citations without treating it as an article edit.
    return tuple(
        "" if field == "locator" and (hit.get("feed") or hit.get("headline") or hit.get("sitemap")) else hit.get(field, "")
        for field in EVIDENCE_FIELDS
    )


def contribution(previous, key, version):
    if key not in previous:
        return "new_url"
    return "repeat" if version in previous[key] else "new_evidence"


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


def research_context(originals):
    """Recreate all input checklists, including lists longer than a single plan."""
    names, checklist, sites = [], [], []
    overflow = 0
    for cfg in originals:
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
            hit["contribution"] = contribution(seen, key, version)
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
    fields = ("collection_id", "batch", "original_hit", "contribution",
              "window_id", "window", "window_match", "window_only", "original_time_match",
              "window_change", "comparison_hit_id", "different_fields", "metadata_only", "feed", "headline", "sitemap")
    result = {key: hit[key] for key in fields if key in hit}
    if hit.get("pdf"):
        result.update(pdf=hit["pdf"], page=hit["page"])
    when = hit.get("original_time_match", hit.get("time_match"))
    if hit.get("feed") or hit.get("window") or hit.get("sitemap") or when not in (None, "any"):
        for key in ("published", "date_kind", "time_match"):
            if key in hit:
                result[key] = hit[key]
    return result


def feed_selection(logs, address):
    """Accept a complete feed reference or its exact entry, e.g. R2/F1#10."""
    if not address:
        return "", None
    ref, marker, number = address.strip().upper().partition("#")
    ref = ref.rstrip()
    log = next((row for row in logs if row["ref"] == ref), None)
    if log is None:
        raise ValueError("unknown feed reference. See feed-items for the list")
    if not marker:
        return ref, None
    if not re.fullmatch(r"[1-9][0-9]{0,5}", number) or int(number) > len(log["items"]):
        raise ValueError("unknown feed entry. Use a checked position such as F1#2")
    return ref, int(number)


def selection(doc, *, batch="", change="", window="", publication="", window_only=False,
              window_change="", feed="", feed_change="", headline="", sitemap="", publisher_group=""):
    """Group URLs by publisher discovery, then apply all observation filters to the same hit."""
    labels = {b["id"] for b in doc.audit.get("batches", [])}
    if (batch or change) and not labels:
        raise ValueError("batch or change filters require a combined report")
    if batch and batch not in labels:
        raise ValueError("unknown batch. Choose one of " + ", ".join(sorted(labels)))
    if change and change not in CONTRIBUTIONS:
        raise ValueError("unknown change type")

    publisher_ids = None
    if publisher_group:
        if publisher_group not in PUBLISHER_GROUPS or not doc.audit.get("publisher_coverage"):
            raise ValueError("choose a publisher group in a report with feeds, headlines or sitemaps")
        wanted = PUBLISHER_GROUPS[1:-1] if publisher_group == "additional" else (publisher_group,)
        publisher_ids = {row["id"] for row in doc.results if row.get("publisher_group") in wanted}
    map_ref, location = select_sitemap(doc.audit.get("sitemaps", []), sitemap)
    listing, position = select_headline(doc.audit.get("headlines", []), headline)
    feed, entry = feed_selection(doc.audit.get("feeds", []), feed)
    if feed_change and (not doc.audit.get("feeds") or feed_change not in CONTRIBUTIONS):
        raise ValueError("choose a feed comparison type in a report containing feeds")
    if (window_only or window_change) and not doc.audit.get("date_search"):
        raise ValueError("window filters require a report with native date searches")
    if window_change and window_change not in CONTRIBUTIONS:
        raise ValueError("unknown date search change type")
    if window_only and window_change and window_change != "new_url":
        raise ValueError("window_only selects new_url. Choose one date search change type")
    if window and window not in {
        w["id"] for w in doc.audit.get("date_search", {}).get("windows", [])
    }:
        raise ValueError("unknown date window. Choose an ID in this report's window list")
    if publication:
        if publication not in PUBLICATION:
            raise ValueError("unknown publication date status")
        runs = [doc.audit["settings"], *(row.get("settings", {}) for row in doc.audit.get("batches", []))]
        if not any(cfg.get("since") or cfg.get("until") for cfg in runs):
            raise ValueError("publication filters require a search with dates")

    def accepts(hit):
        return (
            (not batch or hit.get("batch") == batch)
            and (not change or hit.get("contribution") == change)
            and (publisher_ids is None or hit["result_id"] in publisher_ids)
            and (not map_ref or hit.get("sitemap", {}).get("ref") == map_ref)
            and (not location or hit.get("sitemap", {}).get("entry") == location)
            and (not listing or hit.get("headline", {}).get("ref") == listing)
            and (not position or hit.get("headline", {}).get("entry") == position)
            and (not feed or hit.get("feed", {}).get("ref") == feed)
            and (not entry or hit.get("feed", {}).get("entry") == entry)
            and (not feed_change or hit.get("feed", {}).get("change") == feed_change)
            and (not window or hit.get("window_id") == window)
            and (not window_only or hit.get("window_only") is True)
            and (not window_change or hit.get("window_change") == window_change)
            and (not publication or hit.get("original_time_match", hit.get("time_match")) == publication)
        )

    return accepts
