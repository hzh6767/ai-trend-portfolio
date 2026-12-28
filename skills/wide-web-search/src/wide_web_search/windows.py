"""Date-bounded lookups that supplement the unfiltered search.

Services can round date bounds, search a different field or ignore a filter.
Record the requested field separately from the publication date on a result.
"""

from __future__ import annotations

import calendar
from collections import Counter, deque
from dataclasses import asdict, dataclass
from datetime import date, timedelta

from .model import Question, Settings, Task, Window, unique

INTERVALS = ("day", "week", "month", "quarter", "year")
DATE_WINDOWS = ("auto", "range", *INTERVALS, "off")
MAX_WINDOWS = 36


@dataclass(frozen=True)
class Rule:
    field: str
    date_kind: str
    precision: str = "day"
    both_required: bool = False


RULES = {
    "crossref": Rule("pub-date", "published"),
    "openalex": Rule("publication_date", "published"),
    "datacite": Rule("publicationYear", "published", "year"),
    "openlibrary": Rule("first_publish_year", "first_published", "year"),
    "arxiv": Rule("submittedDate", "submitted", both_required=True),
    "archive": Rule("date", "catalog_date"),
    "hn": Rule("created_at_i", "submitted"),
    "stackoverflow": Rule("creation_date", "asked"),
}


def _last(d: date, interval: str) -> date:
    """Inclusive calendar boundary, including for the last week in year 9999."""
    if interval == "day":
        return d
    if interval == "week":
        return date.fromordinal(min(date.max.toordinal(), d.toordinal() + 6 - d.weekday()))
    if interval == "month":
        month = d.month
    elif interval == "quarter":
        month = ((d.month + 2) // 3) * 3
    else:
        month = 12
    return date(d.year, month, calendar.monthrange(d.year, month)[1])


def _parts(since, until, interval, limit):
    current, last = date.fromisoformat(since), date.fromisoformat(until)
    parts = []
    while current <= last:
        if len(parts) >= limit:
            return None
        end = min(last, _last(current, interval))
        parts.append((current.isoformat(), end.isoformat()))
        if end == last:
            break
        current = end + timedelta(days=1)
    return parts


def intervals(since, until, option, mode, expand):
    """Cover the full range or reject the partition. Never discard older dates."""
    if option not in DATE_WINDOWS:
        raise ValueError("unknown date_windows option")
    if option in INTERVALS:
        if not (since and until):
            raise ValueError("calendar windows require both since and until")
        parts = _parts(since, until, option, MAX_WINDOWS)
        if parts is None:
            raise ValueError(
                f"more than {MAX_WINDOWS} date windows. Choose a wider interval or a shorter range"
            )
        return parts
    if option == "off" or not (since or until):
        return []
    whole = [(since, until)]
    if option == "range" or not since or not until or mode == "quick" or not expand:
        return whole
    maximum = 8 if mode == "exhaustive" else 4
    for interval in INTERVALS:
        parts = _parts(since, until, interval, maximum)
        if parts and len(parts) > 1:
            return whole + parts
    return whole


def _bounds(source: str, start: str, end: str) -> Window | None:
    rule = RULES.get(source)
    if not rule or (rule.both_required and not (start and end)):
        return None
    if rule.precision == "year":
        start, end = start[:4], end[:4]
    if source in ("hn", "stackoverflow"):
        if end and end < "1970-01-01":
            return None
        if start:
            start = max("1970-01-01", start)
    return Window(start, end, rule.field, rule.date_kind, rule.precision)


def schedule(cfg: Settings) -> dict[str, list[Window]]:
    parts = intervals(cfg.since, cfg.until, cfg.date_windows, cfg.mode, cfg.expand)
    schedule = {}
    for name in cfg.sources:
        # Avoid issuing a year-only catalog query once for every month.
        windows = unique(w for start, end in parts if (w := _bounds(name, start, end)))
        if windows:
            schedule[name] = windows
    return schedule


def preview(cfg: Settings) -> dict:
    if not (cfg.since or cfg.until):
        return {}
    plan = schedule(cfg)
    return {
        "date_windows": {
            "option": cfg.date_windows,
            "providers": {name: [asdict(w) for w in ranges] for name, ranges in plan.items()},
            "without_native_filter": [s for s in cfg.sources if s not in plan],
        }
    }


def _spread(windows):
    """Try both ends, then bisect the remaining gaps in calendar order."""
    if len(windows) <= 2:
        return list(windows)
    order = [windows[0], windows[-1]]
    gaps = deque([(0, len(windows) - 1)])
    while gaps:
        left, right = gaps.popleft()
        if right - left > 1:
            mid = (left + right) // 2
            order.append(windows[mid])
            gaps.extend([(left, mid), (mid, right)])
    return order


def _stagger(plan, whole_first):
    """Prefer intervals not yet assigned to other providers in this pass."""
    first = 1 if whole_first else 0
    order = {name: dates[:first] for name, dates in plan.items()}
    remaining = {name: _spread(dates[first:]) for name, dates in plan.items()}
    counts = Counter()

    def key(w):
        return w.precision, w.since, w.until

    while any(remaining.values()):
        for name, dates in remaining.items():
            if dates:
                chosen = min(dates, key=lambda w: counts[key(w)])
                order[name].append(chosen)
                dates.remove(chosen)
                counts[key(chosen)] += 1
    return order


def jobs(cfg: Settings, terms: list[Question]) -> list[Task]:
    """Try every window on a provider before repeating it for another name."""
    plan = _stagger(schedule(cfg), cfg.date_windows == "auto")
    if not plan:
        return []
    questions = [
        Question(t.text, t.lang, "time", "date_filter")
        for t in terms if t.angle in ("base", "alias")
    ]
    result = []
    for step in range(max(map(len, plan.values())) * len(questions)):
        for i, (source, windows) in enumerate(plan.items()):
            shift, index = divmod(step, len(windows))
            if shift < len(questions):
                q = questions[(i + index + shift) % len(questions)]
                result.append(Task(source, q, 1, cfg.page_size, window=windows[index]))
    return result


def _epoch(day):
    return (date.fromisoformat(day) - date(1970, 1, 1)).days * 86400


def parameters(source: str, query: str, window: Window | None) -> tuple[str, dict]:
    """Return the search expression and extra parameters for a fixed endpoint."""
    if not window:
        return query, {}
    start, end = window.since, window.until
    if source == "crossref":
        terms = [name + value for name, value in (
            ("from-pub-date:", start), ("until-pub-date:", end),
        ) if value]
        return query, {"filter": ",".join(terms)}
    if source == "openalex":
        terms = [name + value for name, value in (
            ("from_publication_date:", start), ("to_publication_date:", end),
        ) if value]
        return query, {"filter": ",".join(terms)}
    if source == "arxiv":
        lo, hi = start.replace("-", "") + "0000", end.replace("-", "") + "2359"
        return f"{query} AND submittedDate:[{lo} TO {hi}]", {}
    if source in ("datacite", "archive", "openlibrary"):
        field = RULES[source].field
        return f"({query}) AND {field}:[{start or '*'} TO {end or '*'}]", {}
    if source == "hn":
        tests = []
        if start:
            tests.append("created_at_i>=" + str(_epoch(start)))
        if end:
            tests.append("created_at_i<=" + str(_epoch(end) + 86399))
        return query, {"numericFilters": ",".join(tests)}
    if source == "stackoverflow":
        params = {}
        if start:
            params["fromdate"] = _epoch(start)
        if end:
            params["todate"] = _epoch(end) + 86399
        return query, params
    raise ValueError("no date filter on this source")
