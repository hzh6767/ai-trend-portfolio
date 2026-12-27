"""Conservative equivalence for explicitly written calendar days in six languages.

Never infer a year, swap ambiguous numeric month and day fields or infer an event date
from a publication date. These patterns operate on NFKC-normalized, case-folded text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

MONTHS = (
    "january jan janvier janv januar enero ene",
    "february feb février févr fevrier fevr februar febrero",
    "march mar mars märz maerz marzo",
    "april apr avril avr abril abr",
    "may mai mayo",
    "june jun juin juni junio",
    "july jul juillet juil juli julio",
    "august aug août aout agosto ago",
    "september sep sept septembre septiembre setiembre",
    "october oct octobre oktober okt octubre",
    "november nov novembre noviembre",
    "december dec décembre déc decembre dezember dez diciembre dic",
)
NAMES = {name: index for index, group in enumerate(MONTHS, 1) for name in group.split()}
MONTH = "(?:" + "|".join(sorted(NAMES, key=lambda x: (-len(x), x))) + r")\.?"
DAY = r"[0-9]{1,2}"
YEAR = r"[0-9]{4}"
ENDING = rf"(?:,?\s+(?:de\s+)?(?P<yr>{YEAR})(?![0-9]))?"
LATIN = r"0-9a-z\u00c0-\u02af"
DATE = re.compile(
    rf"(?<![0-9])(?P<iy>{YEAR})(?P<sep>[-/])(?P<im>{DAY})(?P=sep)(?P<id>{DAY})(?![0-9])"
    rf"|(?<![0-9])(?:(?P<cy>{YEAR})\s*年\s*)?(?P<cm>{DAY})\s*月\s*(?P<cd>{DAY})\s*[日号號]"
    rf"|(?<![{LATIN}])(?:(?P<dm>{DAY})\.?\s+(?:de\s+)?(?P<m1>{MONTH})"
    rf"|(?P<m2>{MONTH})\s+(?P<md>{DAY})(?:st|nd|rd|th)?)" + ENDING + rf"(?![{LATIN}])",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Day:
    year: int | None
    month: int
    day: int

    @property
    def label(self):
        return (f"{self.year:04d}" if self.year else "????") + f"-{self.month:02d}-{self.day:02d}"

    def relation(self, other: Day) -> str:
        if (self.month, self.day) != (other.month, other.day):
            return ""
        if not self.year or self.year == other.year:
            return "match"
        return "missing_year" if not other.year else "other_year"

    def search(self, value):
        return next(
            (match for found, match in occurrences(value) if self.relation(found) == "match"), None
        )


def parse(match) -> Day | None:
    g = match.groupdict()
    name = g["m1"] or g["m2"]
    month = NAMES[name.rstrip(".").casefold()] if name else int(g["im"] or g["cm"])
    day = int(g["id"] or g["cd"] or g["md"] or g["dm"])
    year = g["iy"] or g["cy"] or g["yr"]
    try:
        date(int(year) if year else 2000, month, day)
    except ValueError:
        return None
    return Day(int(year) if year else None, month, day)


def calendar_day(value: str) -> Day | None:
    match = DATE.fullmatch(value)
    return parse(match) if match else None


def occurrences(value: str):
    for match in DATE.finditer(value):
        found = parse(match)
        if found:
            yield found, match
