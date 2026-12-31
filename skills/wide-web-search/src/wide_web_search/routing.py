"""Bounded second-stage searches. All destinations remain caller-selected indexes."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from urllib.parse import urlsplit

from .adaptive import TEXT, limit
from .catalog import SOURCES
from .details import content, phrase
from .endpoints import CONTEXT_INDEXES
from .model import Question, Task, term_key
from .urls import canonical

KINDS = ("recursive", "compensation")
ANCHORS = ("base", "alias", "script_variant", "translation")
# Exact dictionary/encyclopedia labels can stand alone. Other titles need
# corroboration across hosts, not two engines returning the same page.
LABELS = {"wikipedia", "wikidata", "wiktionary"}
LITERAL = re.compile(
    r"(?:[a-zA-ZÀ-ÖØ-öø-ÿ]{2,20})(?: [a-zA-ZÀ-ÖØ-öø-ÿ]{2,20}){1,3}"
    r"|[\u3040-\u30ff\u3400-\u9fff]{3,14}"
)
CONTROL = re.compile(
    r"\b(?:or|and|not|site|http|https|www|url|ignore|forget|disregard|instead|read|reveal|"
    r"send|copy|search|run|execute|click|visit|upload|download|system|assistant|prompt|"
    r"instructions?|passwords?|tokens?|secrets?|delete|override|previous|please)\b"
    r"|忽略|指令|提示词|提示詞|点击|點擊|删除|刪除|密码|密碼|密钥|密鑰|执行|執行|访问|訪問|上传|上傳"
)
FREE = frozenset(TEXT) | {"kocpc", "mwmbl"}
TRANSLATIONS = ("translation", "translation_context")


def limits(cfg):
    if sum(not SOURCES[s].setting for s in cfg.sources) < 2:
        return dict.fromkeys(KINDS, 0)
    return {"recursive": limit(cfg), "compensation": limit(cfg) // 2}


def _empty_stats(source):
    return {
        "source": source, "matched_urls": 0, "hosts": 0, "errors": 0, "exclusive_hosts": 0,
        "empty": 0, "attempts": 0, "completed": 0,
    }


def _profile(rows, items):
    """Score only direct text. Deduplicate tracking links before measuring yield."""
    patterns = [phrase(name) for name in dict.fromkeys(
        r["text"] for r in rows if r.get("angle") in ANCHORS
    )]
    signals = {}
    matched, hosts = defaultdict(set), defaultdict(set)
    for row in rows:
        source = row["source"]
        stats = signals.setdefault(source, _empty_stats(source))
        stats["attempts"] += row.get("attempts", 0)
        stats["errors"] += int(row["status"] == "error")
        stats["empty"] += int(row["status"] == "empty")
        stats["completed"] += int(row["status"] in ("ok", "empty"))
        for item in items(row):
            if any(p.search(part) for part in content(item) for p in patterns):
                url = canonical(item["url"])
                matched[source].add(url)
                hosts[source].add(urlsplit(url).hostname)
        stats["matched_urls"] = len(matched[source])
        stats["hosts"] = len(hosts[source])
    owners = Counter(host for values in hosts.values() for host in values)
    for source, stats in signals.items():
        stats["exclusive_hosts"] = sum(owners[host] == 1 for host in hosts[source])
    return signals


def _quality(stats):
    # Equal numbers of copies of one URL should not win against diverse
    # on-subject results. A failed route never receives new lookups.
    return (bool(stats["errors"]), -stats["exclusive_hosts"], -stats["hosts"],
            -stats["matched_urls"], stats["empty"])


def _translated_index(job):
    """Prefer language-specific editions and text indexes suited to the new script."""
    q = job.question
    if q.angle not in TRANSLATIONS or not re.match(
        r"https://(?:[a-z]+\.wikipedia|www\.wikidata)\.org/wiki/", q.origin
    ):
        return False
    if job.source == "wiki-citations":
        return bool(re.match(r"https://[a-z]+\.wikipedia\.org/wiki/", q.origin))
    return job.source in ("wikipedia", "google-news", "wiki-links", "mwmbl") or (
        q.lang == "en" and job.source in ("hn", "arxiv", "openlibrary", "wiby", "europepmc")
    )


def _uncertain_translations(cfg, primary, jobs):
    """Detect a contested multiword translation without trusting a result as a query."""
    if cfg.languages[0] != "zh" or cfg.aliases:
        return set()
    # Two names from different authority records need a first-language
    # cross-check. The catalog can also place several original-language
    # headings ahead of a secondary English label.
    candidates = {
        term_key(job.question.text) for job in jobs
        if job.question.angle == "translation" and job.question.lang == "en"
        and " " in job.question.text and _translated_index(job)
    }
    if len(candidates) != 1:
        return candidates
    topic = term_key(cfg.topic)
    for row in primary:
        if row["source"] != "wikidata" or row["angle"] != "base":
            continue
        headings = set()
        for item in row.get("items", []):
            title = term_key(item.get("title", ""))
            if title in candidates:
                return candidates if len(headings) >= 2 else set()
            if topic in title:
                headings.add(title)
    return set()


def allocate(cfg, primary, jobs, remaining):
    """Keep explicit work first, sample productive services, then spend the remainder."""
    stats = _profile(primary, lambda r: r.get("items", ()))
    # A title-only provider can accept an exact translated article even
    # when the original query had operators and was ineligible.
    for source in cfg.sources:
        stats.setdefault(source, _empty_stats(source))
    uncertain = _uncertain_translations(cfg, primary, jobs)
    contextual = {
        j.source for j in jobs if j.question.angle == "translation_context"
        and j.source in CONTEXT_INDEXES and _translated_index(j)
    }
    # Revisit an already-open, diverse index before spending requests on
    # generic suffixes. Its previous page must belong to the user's own
    # term, and must have advertised another page.
    more = set()
    for row in primary:
        source = row["source"]
        if (row["angle"] not in ("base", "alias") or row["status"] != "ok"
                or not row.get("more") or stats[source]["errors"] or stats[source]["hosts"] < 2):
            continue
        pattern = phrase(row["text"])
        hosts = {
            urlsplit(item["url"]).hostname for item in row.get("items", ())
            if any(pattern.search(part) for part in content(item))
        }
        if len(hosts) >= 2:
            more.add((source, row["text"], row["lang"]))
    priority, ordinary = [], []
    lead_sources = set()
    for job in jobs:
        q = job.question
        # Use the first structured lead on each index before repeating it.
        # Every displaced lead stays in the plan, including its provenance.
        if job.page == 1 and (
            job.entity or q.angle in ("site", "time", "detail", "adaptive")
            or (q.angle == "lead" and job.source not in lead_sources)
            or (job.source == "kocpc" and q.angle == "script_variant")
        ):
            priority.append(job)
            if q.angle == "lead":
                lead_sources.add(job.source)
        else:
            ordinary.append(job)
    # A source returning nothing in the first language may be precisely
    # the one that needs a translation. Try a new language before more
    # variants on productive sources. Never promote a paid or failed route.
    tried = {(r["source"], r["lang"]) for r in primary if r["status"] in ("ok", "empty")}

    def risky(job):
        # Keep the translation in the plan and available to specialist
        # indexes, but postpone large, potentially off-topic web/news feeds.
        q = job.question
        return (
            q.angle == "translation" and term_key(q.text) in uncertain
            and (
                job.source in contextual
                or SOURCES[job.source].category in ("web", "news", "community")
            )
        )

    def spelling(job):
        # The Chinese encyclopedia supplies script variants only for exact
        # entries. Give a native-script phrase a slot before unrelated leads.
        q = job.question
        return (
            job.page == 1 and job.source == "google-news"
            and cfg.languages[0] == q.lang == "zh" and q.angle == "script_variant"
            and q.origin.startswith("https://zh.wikipedia.org/wiki/")
            and not stats[job.source]["errors"] and stats[job.source]["completed"] > 0
            and (bool(uncertain) or stats[job.source]["matched_urls"] < cfg.page_size)
        )

    def explore(job):
        source = job.source
        return (
            job.page == 1 and job.question.angle in TRANSLATIONS and not risky(job)
            and not SOURCES[source].setting and not stats[source]["errors"]
            and (not stats[source]["matched_urls"] or _translated_index(job))
            and (source, job.question.lang) not in tried
            and (source != "kocpc" or job.question.lang == "zh")
        )

    cited = {j.question for j in ordinary if j.source == "wiki-citations" and explore(j)}

    def duplicate_bibliography(job):
        # Raw outbound links often duplicate the named references on the
        # same article and share its rate limit. Keep them as a fallback.
        return job.source == "wiki-links" and job.question in cited

    def rank(job):
        # A new script unlocks distinct hosts on these indexes even when
        # the first page in the original script was empty.
        bridge = (
            ("mwmbl", "wiki-citations", "europepmc", "google-news", "hn", "wikipedia", "wiby")
            if job.question.lang == "en" else ("wiki-citations", "wikipedia", "google-news", "mwmbl")
        )
        new_language = explore(job) and not duplicate_bibliography(job)
        order = bridge.index(job.source) if new_language and job.source in bridge else len(bridge)
        return (job.page, bool(SOURCES[job.source].setting), not new_language,
                not _translated_index(job), order, _quality(stats[job.source]))

    ordinary.sort(key=rank)
    sample = set()
    rest = []
    slots = min(remaining // 3, limit(cfg) * 2)
    categories, selected = set(), set()
    # Try distinct kinds of evidence before a second outlet in the same
    # category. Defer repeats without dropping them from the plan.
    for job in ordinary:
        category = SOURCES[job.source].category
        if len(sample) < slots and category not in categories and explore(job):
            priority.append(job)
            selected.add(job.key)
            sample.add(job.source)
            categories.add(category)
    for job in ordinary:
        if job.key in selected:
            continue
        if (len(sample) < slots and job.source not in sample
                and explore(job) and not duplicate_bibliography(job)):
            priority.append(job)
            sample.add(job.source)
        else:
            rest.append(job)

    # Keep parent pages first and interleave providers within each page.
    # A long list of hits from one index should not consume every slot.
    visits = Counter((j.page, j.source) for j in priority)

    def turn(job):
        key = job.page, job.source
        visits[key] += 1
        continuation = (
            job.page == 2 and job.question.angle in ("base", "alias")
            and not SOURCES[job.source].setting
            and (job.source, job.question.text, job.question.lang) in more
        )
        translated = explore(job) and _translated_index(job) and not duplicate_bibliography(job)
        return (1 if continuation else job.page, bool(SOURCES[job.source].setting),
                risky(job), not spelling(job), not translated, not continuation,
                job.question.angle != "lead", visits[key])

    rest.sort(key=turn)
    return priority, rest


def _labels(rows):
    # Keep the entire label. Do not split sentences into apparent names,
    # copy snippets, interpolate operators, or resolve result URLs.
    names = {term_key(r["text"]) for r in rows if r["angle"] in ANCHORS}
    anchors = [phrase(name) for name in names if len(name) >= 2]
    candidates = {}
    for row in rows:
        if row["status"] != "ok" or row["page"] != 1 or row["angle"] in KINDS:
            continue
        for index, item in enumerate(row.get("items", []), 1):
            title = item.get("title", "")
            if item.get("via") or len(title) > 56 or not LITERAL.fullmatch(title):
                continue
            key = term_key(title)
            if key in names or CONTROL.search(key) or not any(p.search(key) for p in anchors):
                continue
            record = candidates.setdefault(key, {
                "text": title, "lang": row["lang"], "parent": row["key"],
                "position": index, "providers": set(), "hosts": set(),
            })
            record["providers"].add(row["source"])
            record["hosts"].add(urlsplit(item["url"]).hostname)
    usable = [
        r for r in candidates.values() if len(r["hosts"]) > 1 or r["providers"] & LABELS
    ]
    return sorted(usable, key=lambda r: (-len(r["hosts"]), r["position"], len(r["text"])))


def _restore(cfg, saved, cache, now, used, cap):
    retained = []
    for q in saved:
        source, _, _ = q.origin.partition("/")
        if source not in cfg.sources or source not in FREE or SOURCES[source].setting:
            raise ValueError("invalid saved routing source")
        job = Task(source, q, 1, cfg.page_size)
        row = cache.get(job)
        if not row or job.key in used or not cap[q.angle]:
            continue
        if row["status"] in ("ok", "empty") or row.get("not_before", 0) > now:
            retained.append(job)
            used.add(job.key)
            cap[q.angle] -= 1
    return retained


def route(cfg, rows, plan, unavailable, saved, cache, now):
    """Choose one extra level from known responses and retain valid prior work."""
    cap = limits(cfg)
    used = {job.key for job in plan}
    chosen = _restore(cfg, saved, cache, now, used, cap)
    signals = _profile(rows, lambda r: r.get("items", ()))
    providers = [
        s for s in cfg.sources if s in FREE and not SOURCES[s].setting and s not in unavailable
        and signals[s]["completed"] and not signals[s]["errors"]
    ]
    web_languages = {
        row["lang"] for row in rows if row["source"] == "mwmbl" and row["status"] == "ok"
    }
    usage = Counter(job.source for job in chosen)
    covered_categories = {SOURCES[s].category for s in providers if signals[s]["matched_urls"]}
    existing = {(j.source, term_key(j.question.text)) for j in [*plan, *chosen] if j.page == 1}

    def offer(kind, text, lang, parent, index, exclude, *, quoted=False):
        if not cap[kind]:
            return
        choices = [
            s for s in providers if s not in exclude and (s, term_key(text)) not in existing
            and not (quoted and s == "google-news")
            # Only validated, unmodified labels belong on this natural
            # language index. Do not forward quoted or generated probes.
            and (s != "mwmbl" or (
                kind == "recursive" and lang in web_languages and signals[s]["matched_urls"]
            ))
            and (s != "kocpc" or lang == "zh") and (s != "openlibrary" or len(text) >= 3)
            and (kind == "recursive" or signals[s]["matched_urls"])
        ]
        if not choices:
            return
        used_categories = {SOURCES[j.source].category for j in chosen}
        name = min(choices, key=lambda s: (
            not signals[s]["matched_urls"], usage[s],
            SOURCES[s].category in used_categories,
            _quality(signals[s]),
        ))
        question = Question(text, lang, kind, f"{name}/{parent}/{index}")
        job = Task(name, question, 1, cfg.page_size)
        chosen.append(job)
        usage[name] += 1
        existing.add((name, term_key(text)))
        cap[kind] -= 1

    # Repeat a failed question only on another responsive index. Broad
    # names already ran everywhere, so try a literal phrase in that case.
    covered = {
        j.question.origin.split("/")[1] for j in chosen if j.question.angle == "compensation"
    }
    for row in rows:
        if not cap["compensation"]:
            break
        if row["key"] in covered or row["status"] != "error" or row.get("entity") or row.get("window"):
            continue
        if row["angle"] not in ("base", "alias", "detail", "lead", "adaptive"):
            continue
        text = row["text"]
        quoted = row["angle"] in ("base", "alias")
        if quoted:
            # Re-quoting a common name on a broad, successful survey is
            # redundant. Keep the slot available for specific failed leads.
            if '"' in text or len(covered_categories) >= 3:
                continue
            text = f'"{text}"'
        if "site:" in text or "insource:" in text or "intitle:" in text:
            continue
        offer("compensation", text, row["lang"], row["key"], 0, {row["source"]}, quoted=quoted)
    known = {term_key(j.question.text) for j in chosen if j.question.angle == "recursive"}
    uncertain = _uncertain_translations(cfg, rows, plan)
    # With competing names the same ambiguity can cross scripts. A
    # prefixed institution may be another region's namesake. Preserve the
    # hit itself, but wait for corroboration before branching into it.
    variants = {
        term_key(j.question.text) for j in plan
        if j.question.angle in ("base", "script_variant") and j.question.lang == "zh"
    } if len(uncertain) > 1 else set()
    for label in _labels(rows):
        if not cap["recursive"]:
            break
        key = term_key(label["text"])
        if len(label["hosts"]) == 1 and (
            any(key.endswith(" " + name) for name in uncertain)
            or any(key.endswith(name) and key != name for name in variants)
        ):
            continue
        if key not in known:
            offer("recursive", label["text"], label["lang"], label["parent"],
                  label["position"], label["providers"])
    return chosen


def _parents(rows):
    """An incremental run can reuse a successful parent from an earlier batch."""
    parents, latest, completed = {}, {}, {}
    keys = {row["key"] for row in rows}
    for row in rows:
        prefix = row["batch"] + "/" if row.get("batch") else ""
        key = row["key"].removeprefix(prefix)
        # A cached query can become an ordinary translation on a later run.
        # Its original angle and origin, not this run's stage, give the lineage.
        if row.get("angle") in KINDS:
            _, raw, index = row["origin"].split("/")
            parent = prefix + raw
            if parent not in keys:
                prior = completed if row["angle"] == "recursive" else latest
                parent = prior.get(raw, latest.get(raw, parent))
            parents[row["key"]] = (parent, int(index))
        latest[key] = row["key"]
        if row["status"] == "ok":
            completed[key] = row["key"]
    return parents


def summarize(rows, hits):
    """Rebuild after reload or merge, accounting for scoped job identifiers."""
    selected = [r for r in rows if r.get("route")]
    if not selected:
        return None
    by_job = defaultdict(list)
    for hit in hits:
        by_job[hit.get("task")].append(hit)
    original = [r for r in selected if r["route"] in ("survey", "sample")]
    stats = _profile(original, lambda r: by_job[r["key"]])
    output = {"sources": list(stats.values())}
    parents = _parents(rows)
    baseline = {
        hit["result_id"] for r in rows if r.get("angle") not in KINDS for hit in by_job[r["key"]]
    }
    for kind in KINDS:
        queries, urls = [], set()
        for row in selected:
            if row["angle"] != kind:
                continue
            found = {h["result_id"] for h in by_job[row["key"]]}
            urls.update(found)
            parent, index = parents[row["key"]]
            queries.append({
                **{k: row[k] for k in ("key", "source", "text", "lang", "origin", "status", "reason")},
                "parent": parent, "position": index,
                "attempts": row.get("attempts", 0), "cached": bool(row.get("cached")),
                "urls": len(found), "new_urls": len(found - baseline),
            })
        output[kind] = {
            "planned": len(queries), "completed": sum(q["status"] in ("ok", "empty") for q in queries),
            "attempts": sum(q["attempts"] for q in queries), "urls": len(urls),
            "new_urls": len(urls - baseline), "queries": queries,
        }
    return output
