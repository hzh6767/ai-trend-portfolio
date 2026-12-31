"""Two-pass search with bounded parallelism and per-service pacing."""

from __future__ import annotations

import time
from collections import Counter, defaultdict, deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import asdict, dataclass, replace
from heapq import heapify, heappop, heappush
from pathlib import Path

from . import adaptive, routing
from .catalog import SOURCES, configured
from .details import missing_queries
from .endpoints import request_for
from .leads import LEAD_ANGLES, alternatives, automatic_limit, discover, primary_form
from .model import CURSOR_SOURCES, Question, Settings, Task, unique, utc
from .parsers import parse
from .planner import angles, expansion, opening_size, seeds, tasks, translation_context, websites
from .storage import Checkpoints
from .transport import FetchError, fetch


@dataclass
class Run:
    settings: Settings
    terms: list[Question]
    followups: list[Question]
    rows: list[dict]
    started: str
    finished: str
    attempts: int


SHARED_SERVICES = {
    "brave-news": "brave", "wiki-links": "wikipedia", "wiki-citations": "wikipedia",
    # Pace the additional Wikimedia projects together across phases and resumes.
    **dict.fromkeys(("wiktionary", "wikiquote", "wikibooks", "wikisource"), "wiki-projects"),
}


def service(name: str) -> str:
    return SHARED_SERVICES.get(name, name)


def _attempt(task: Task, cfg: Settings, fetcher, timeout: float):
    start = time.monotonic()
    try:
        raw = fetcher(request_for(task, cfg.languages), timeout)
        batch = parse(task, raw)
        if task.metadata_only and batch.items:
            batch.warnings.append("datacite_descriptions_omitted")
        row = dict(status="ok" if batch.items else "empty", reason="", **asdict(batch))
    except FetchError as exc:
        row = {
            "status": "error",
            "reason": exc.reason,
            "stop": exc.stop,
            "retryable": exc.retryable or (
                task.source == "datacite" and not task.metadata_only
                and exc.reason == "response_too_large"
            ),
            "backoff": exc.delay,
            "items": [],
        }
    row.update(fetched_at=utc(), elapsed_ms=int(1000 * (time.monotonic() - start)))
    return row


class Scheduler:
    def __init__(self, cfg, cache, fetcher, progress, pacing=None):
        self.cfg = cfg
        self.cache = cache
        self.fetcher = fetcher
        self.progress = progress
        self.rows = {}
        self.active = {}
        self.used = 0
        self.deadline = time.monotonic() + cfg.deadline
        self.available = pacing if pacing is not None else {}
        self.stopped = {}
        self.failures = Counter()
        self.attempts = Counter()
        self.previous = {}
        if self.cache:
            for group, entry in self.cache.pauses.items():
                remaining = entry["until"] - time.time()
                if remaining > 0:
                    self.available[group] = max(
                        self.available.get(group, 0), time.monotonic() + remaining
                    )
                    if entry["reason"]:
                        self.stopped[group] = entry["reason"]

    def finish(self, job, result, cached=False):
        row = {**job.dump(), **result, "cached": cached, "attempts": self.attempts[job.key]}
        if not cached and job.key in self.previous:
            row["previous_failure"] = self.previous[job.key]
        self.rows[job.key] = row
        if self.cache and not cached and row["status"] != "skipped":
            self.cache.save(row)
        if self.progress:
            self.progress(row)

    def unavailable(self):
        return {
            s for s in self.cfg.sources if service(s) in self.stopped
            or self.available.get(service(s), 0) >= self.deadline
        }

    def skip(self, job, reason):
        if job.key in self.previous and self.attempts[job.key]:
            prior = self.previous[job.key]
            self.finish(
                job,
                {
                    "status": "error",
                    "reason": prior["reason"],
                    "items": [],
                    "retry_cancelled": reason,
                    "fetched_at": prior["fetched_at"],
                },
            )
        else:
            self.finish(job, {"status": "skipped", "reason": reason, "items": []})

    def preload(self, jobs):
        pending = []
        for job in jobs:
            old = self.cache.get(job) if self.cache else None
            if old:
                group = service(job.source)
                cooldown = old.get("not_before", 0) - time.time()
                spacing = max(cooldown, old.get("next_request", 0) - time.time())
                if spacing > 0:
                    self.available[group] = max(
                        self.available.get(group, 0), time.monotonic() + spacing
                    )
                if old["status"] in ("ok", "empty") or cooldown > 0:
                    self.finish(job, old, True)
                    if old["status"] == "error" and old.get("stop"):
                        self.stopped[group] = old["reason"]
                    continue
                self.previous[job.key] = {
                    "reason": old.get("reason"),
                    "fetched_at": old.get("fetched_at"),
                }
                if job.source == "datacite" and old.get("metadata_only"):
                    job = replace(job, metadata_only=True)
            pending.append(job)
        return pending

    def blocker(self, job):
        if not configured(job.source):
            return "not_configured"
        if job.source == "openlibrary" and len(job.question.text) < 3:
            return "minimum_3_characters"
        if job.page > 1:
            prev = self.rows.get(replace(job, page=job.page - 1).key)
            if prev is None:
                return "wait"
            if prev.get("reason") == "no_more":
                return "no_more"
            if prev["status"] not in ("ok", "empty"):
                return "previous_unavailable"
            if not prev.get("more"):
                return "no_more"
            if job.source in CURSOR_SOURCES:
                cursor = prev.get("cursor")
                if not cursor:
                    return "missing_cursor"
                if any(
                    self.rows.get(replace(job, page=p).key, {}).get("requested_cursor") == cursor
                    for p in range(2, job.page)
                ):
                    return "repeated_cursor"
        # An exhausted result set stays exhausted even if a different
        # query later stops the service. Do not turn it into a coverage gap.
        group = service(job.source)
        if group in self.stopped:
            return "source_stopped/" + self.stopped[group]
        if self.used >= self.cfg.budget:
            return "budget"
        if time.monotonic() >= self.deadline:
            return "deadline"
        return ""

    def complete(self, job, response) -> bool:
        """Record a response and indicate whether its request needs a retry."""
        group = service(job.source)
        now = time.monotonic()
        delay = max(SOURCES[job.source].interval, response.get("backoff", 0))
        if response.get("retryable"):
            delay = max(delay, 2 ** (self.attempts[job.key] - 1))
        self.available[group] = now + delay
        if response.get("backoff") or response.get("stop"):
            response["not_before"] = time.time() + (response.get("backoff") or 300)
            if self.cache:
                self.cache.pause(
                    group,
                    response["not_before"],
                    response["reason"] if response.get("stop") else "",
                )
            self.available[group] = max(
                self.available[group], now + (response.get("backoff") or 300)
            )
        else:
            response["next_request"] = time.time() + delay
        if response["status"] == "error":
            if response.get("stop"):
                self.stopped[group] = response["reason"]
            elif (
                response.get("retryable")
                and self.attempts[job.key] <= self.cfg.retries
                and self.used < self.cfg.budget
                and now + delay < self.deadline
            ):
                self.previous[job.key] = {
                    "reason": response["reason"],
                    "fetched_at": response["fetched_at"],
                }
                return True
            self.failures[group] += 1
            if self.failures[group] >= 2:
                self.stopped[group] = "repeated_errors"
        else:
            self.failures[group] = 0
        self.finish(job, response)
        return False

    def phase(self, jobs: list[Task], pool, *, ahead=None, reserve=0):
        """Use spare workers in the last wave for already determined next-stage jobs.

        A slow lookahead must not become a new barrier. Its future stays in the
        same pool and occupies the same service when the next phase takes over.
        Replay keeps its serial phase boundaries to apply checkpoint pauses first.
        """
        if self.cfg.workers == 1 or (self.cache and self.cache.resume):
            ahead = None
        active = self.active
        inflight = {j.key for j in active.values()}
        jobs = [j for j in jobs if j.key not in self.rows and j.key not in inflight]
        borrowed = set()
        # Only one request per service can run at a time. Keep later jobs
        # behind their own service's head instead of recalculating every page
        # dependency on every wake-up. Original positions preserve global priority.
        queues = defaultdict(deque)
        routed = set()
        for position, job in enumerate(self.preload(jobs)):
            queues[service(job.source)].append((position, job))
            if job.question.angle in routing.KINDS:
                routed.add(job.key)
        retries = 0
        while queues or active:
            if not queues and active.keys() <= borrowed:
                return
            occupied = {service(job.source) for job in active.values()}
            ready = [(q[0][0], name) for name, q in queues.items() if name not in occupied]
            heapify(ready)
            wake = []
            while ready and len(active) < self.cfg.workers:
                _, group = heappop(ready)
                queue = queues[group]
                _, job = queue[0]
                # A carry-over request may still occupy a routed service. Keep
                # its reserved call until the route runs or becomes unavailable.
                if (
                    routed and (active or wake) and job.key not in routed
                    and not self.attempts[job.key]
                    and 0 < self.cfg.budget - self.used <= len(routed)
                ):
                    continue
                reason = self.blocker(job)
                # All earlier pages share this service and precede their
                # successors. An outstanding parent would occupy this group.
                if reason == "wait":
                    raise RuntimeError("invalid pagination order")
                now = time.monotonic()
                available = self.available.get(group, 0)
                if not reason:
                    if available >= self.deadline:
                        reason = "cooldown"
                    elif now >= self.deadline:
                        reason = "deadline"
                    elif available > now:
                        wake.append(available)
                        continue
                queue.popleft()
                routed.discard(job.key)
                if not queue:
                    del queues[group]
                if reason:
                    self.skip(job, reason)
                    if queue:
                        heappush(ready, (queue[0][0], group))
                    continue
                self.submit(job, pool, now)
            if ahead and active and len(active) < self.cfg.workers:
                # Protect every remaining retry, plus the maximum possible
                # number of routed jobs and their retries. Skip paid services.
                free = self.cfg.budget - self.used - self.cfg.retries * len(active)
                queued = sum(map(len, queues.values()))
                slots = free // (1 + self.cfg.retries) - reserve - queued
                if slots > 0:
                    busy = set(queues) | {service(j.source) for j in active.values()}
                    running = {j.key for j in active.values()}
                    for job in ahead():
                        if len(active) == self.cfg.workers or not slots:
                            break
                        group = service(job.source)
                        if job.key in self.rows or job.key in running:
                            continue
                        # Do not leapfrog a more important task when its group
                        # is busy. It may need its entire share of the budget.
                        slots -= 1
                        if group in busy or SOURCES[job.source].setting or self.blocker(job):
                            continue
                        busy.add(group)
                        now = time.monotonic()
                        available = self.available.get(group, 0)
                        if available > now:
                            if available < self.deadline:
                                wake.append(available)
                            continue
                        if now >= self.deadline:
                            break
                        borrowed.add(self.submit(job, pool, now))
            if active:
                wait_for = (
                    max(0, min(wake) - time.monotonic())
                    if wake and len(active) < self.cfg.workers
                    else None
                )
                done, _ = wait(active, timeout=wait_for, return_when=FIRST_COMPLETED)
                for future in done:
                    job = active.pop(future)
                    if self.complete(job, future.result()):
                        retries += 1
                        queues[service(job.source)].appendleft((-retries, job))
            elif wake:
                time.sleep(max(0, min(wake) - time.monotonic()))

    def submit(self, job, pool, now):
        self.used += 1
        self.attempts[job.key] += 1
        timeout = min(self.cfg.timeout, max(0.01, self.deadline - now))
        if job.page > 1 and job.source in CURSOR_SOURCES:
            previous = self.rows[replace(job, page=job.page - 1).key]
            job = replace(job, cursor=previous["cursor"])
        # Preserve the page and query on size-related retries, including
        # the first request after resuming an oversized checkpoint.
        if (
            job.source == "datacite"
            and self.previous.get(job.key, {}).get("reason") == "response_too_large"
        ):
            job = replace(job, metadata_only=True)
        future = pool.submit(_attempt, job, self.cfg, self.fetcher, timeout)
        self.active[future] = job
        return future


def early_queries(cfg, initial, opening, scheduler):
    """Try one task per outstanding detail, site or date window before repeats."""
    if len(opening) == len(initial) or scheduler.used >= cfg.budget:
        return []
    questions = seeds(cfg)
    rows = [scheduler.rows[j.key] for j in opening]
    missing = missing_queries(cfg, rows)
    leads = alternatives(cfg, discover(cfg, rows))
    plan = tasks(cfg, questions, angles(cfg, questions) + leads, missing)
    by_angle = {"detail": {}, "site": {}, "time": {}, "lead": {}}
    for job in plan:
        q = job.question
        if q.angle == "lead_variant":
            q = primary_form(cfg, q)
        if q.angle not in by_angle or (q.angle == "detail" and q.text not in missing):
            continue
        if (
            scheduler.blocker(job)
            or scheduler.available.get(service(job.source), 0) >= scheduler.deadline
        ):
            continue
        # One shared time slot in the opening phase. The full plan still
        # contains all date intervals, aliases and free-text time hints.
        group = ("time", "") if q.angle == "time" else (q.text, q.lang)
        by_angle[q.angle].setdefault(group, []).append(job)
    # Alternate the user's requested angles. If an engine has already
    # stopped, keep other eligible providers in play without changing scope.
    leads = by_angle.pop("lead")
    groups = [list(options.values()) for options in by_angle.values()]
    limit = cfg.budget - len(opening)
    chosen = []
    used = Counter()
    for index in range(max(map(len, groups))):
        for group in groups:
            if index >= len(group):
                continue
            job = min(group[index], key=lambda t: used[service(t.source)])
            chosen.append(job)
            used[service(job.source)] += 1
            if len(chosen) == limit:
                return chosen
    # Exhaust user priorities before trying one request per extracted token.
    # Unused slots flow straight back to the remaining name/provider pairs.
    for options in leads.values():
        job = min(options, key=lambda t: used[service(t.source)])
        chosen.append(job)
        used[service(job.source)] += 1
        if len(chosen) == limit:
            break
    return chosen


def search(
    cfg: Settings,
    *,
    folder: Path | None = None,
    resume=False,
    fetcher=fetch,
    progress=None,
    pacing=None,
) -> Run:
    """Search selected services. Only a supplied folder enables on-disk state."""
    if resume and folder is None:
        raise ValueError("resume requires an output folder")
    cache = Checkpoints(folder, cfg, resume) if folder is not None else None
    started = utc()
    scheduler = Scheduler(cfg, cache, fetcher, progress, pacing)
    initial = tasks(replace(cfg, pages=1), seeds(cfg), [])
    with ThreadPoolExecutor(max_workers=cfg.workers) as pool:
        opening = initial[:opening_size(cfg)]
        # Overlap high-latency metadata services with the fast first wave.
        # Keep the first choice, constrained plans and evidence order intact.
        dispatch = opening
        waves = (len(opening) + cfg.workers - 1) // cfg.workers
        if (
            not resume and not cfg.aliases and 3 <= cfg.workers < len(opening)
            and cfg.budget >= len(opening) * (cfg.retries + 1)
            and cfg.deadline >= waves * cfg.timeout
        ):
            slow = {"datacite", "crossref"}
            dispatch = [opening[0], *sorted(opening[1:], key=lambda j: j.source not in slow)]

        # Without aliases, a completed Wikidata query determines the entire
        # website directory independently of outstanding survey responses.
        def directory_jobs():
            ready = [scheduler.rows[j.key] for j in opening if j.key in scheduler.rows]
            return websites(cfg, ready)

        directory_ready = cfg.expand and not cfg.aliases and "wikidata" in cfg.sources
        scheduler.phase(dispatch, pool, ahead=directory_jobs if directory_ready else None)
        early = early_queries(cfg, initial, opening, scheduler)
        if early:
            scheduler.phase(early, pool)
        if len(opening) < len(initial):
            scheduler.phase(initial[len(opening):], pool)
        primary = [scheduler.rows[j.key] for j in initial]
        terms, dominant = expansion(cfg, primary)
        # New first-page hits can rerank the list. Every request already made
        # must remain in the final audit, even if its lead would fall below the cap.
        chosen = [
            primary_form(cfg, job.question) for job in early if job.question.angle in LEAD_ANGLES
        ]
        leads = unique([*chosen, *discover(cfg, primary)])[:automatic_limit(cfg)]
        extra = angles(cfg, terms, dominant) + alternatives(cfg, leads)
        extra.extend(translation_context(cfg, terms, primary))
        probes = adaptive.propose(cfg, primary, scheduler.unavailable())
        extra.extend(probes)
        if cache:
            cache.retain(terms, extra)
            if resume:
                extra = adaptive.retain(cfg, extra, probes, cache, time.time())
        saved = [q for q in extra if q.angle in routing.KINDS]
        extra = [q for q in extra if q.angle not in routing.KINDS]
        priority = missing_queries(cfg, primary)
        base_keys = {j.key for j in initial}
        later = [j for j in tasks(cfg, terms, extra, priority) if j.key not in base_keys]
        completed = cache.completed if cache and resume else None
        directory = websites(cfg, primary, completed=completed)
        pending = directory + [j for j in later if j.key not in scheduler.rows]
        routed = []
        if routing.limits(cfg)["recursive"]:
            # Count early directory calls in the same stage as before. Keep
            # their evidence in sample order even when they finished first.
            prepaid = sum(scheduler.attempts[j.key] for j in directory)
            remaining = cfg.budget - scheduler.used + prepaid
            sample, pending = routing.allocate(cfg, primary, pending, remaining)
            scheduler.phase(
                sample, pool, ahead=lambda: pending, reserve=sum(routing.limits(cfg).values())
            )
            # Use plan order, not completion order, as the tie-breaker for evidence.
            observed = [scheduler.rows[j.key] for j in [*initial, *early, *sample]]
            routed = routing.route(
                cfg, observed, initial + directory + later, scheduler.unavailable(),
                saved, cache, time.time(),
            )
            extra.extend(j.question for j in routed)
            if cache and routed:
                # Keep the original evidence if new first pages change the ranking.
                cache.retain(terms.copy(), extra.copy())
            for stage, jobs in (("survey", initial), ("sample", [*early, *sample])):
                for job in jobs:
                    scheduler.rows[job.key]["route"] = stage
        scheduler.phase([*routed, *pending], pool)
        if routing.limits(cfg)["recursive"]:
            for job in pending:
                scheduler.rows[job.key]["route"] = "remaining"
            for job in routed:
                scheduler.rows[job.key]["route"] = job.question.angle
        # Keep the report independent of which tasks ran early on this pass.
        plan = initial + directory + later + routed
        if {task.key for task in plan} != scheduler.rows.keys():
            raise RuntimeError("inconsistent search task inventory")
    return Run(
        cfg, terms, extra, [scheduler.rows[j.key] for j in plan], started, utc(), scheduler.used
    )
