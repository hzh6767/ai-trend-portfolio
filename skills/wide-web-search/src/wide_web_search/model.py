"""Small, serializable values shared by planner, transport and reporting."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone

LANGUAGES = ("en", "zh", "ja", "fr", "de", "es")
MODES = ("quick", "deep", "exhaustive")
VERSION = 1


def utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def clean(value: object, size: int = 800) -> str:
    """Normalize display text. Never use the result as code or a request host."""
    if value is None:
        return ""
    text = str(value)[: size * 4]
    text = re.sub(
        r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069\ud800-\udfff]", "", text
    )
    return " ".join(text.split())[:size]


def unique(items):
    return list(dict.fromkeys(items))


def term_key(value: str) -> str:
    return unicodedata.normalize("NFKC", value).casefold().strip()


def language(text: str) -> str:
    if re.search(r"[\u3040-\u30ff]", text):
        return "ja"
    return "zh" if re.search(r"[\u3400-\u9fff]", text) else "en"


def check_date(value: str) -> str:
    if value:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError("dates must use YYYY-MM-DD")
        date.fromisoformat(value)
    return value


def short_id(value: object, n: int = 20) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()[:n]


@dataclass(frozen=True)
class Source:
    label: str
    category: str
    interval: float = 1
    pages: bool = True
    setting: str = ""
    note: str = ""


@dataclass(frozen=True)
class Settings:
    topic: str
    sources: tuple[str, ...]
    aliases: tuple[str, ...] = ()
    languages: tuple[str, ...] = ("en", "zh")
    sites: tuple[str, ...] = ()
    mode: str = "deep"
    page_size: int = 10
    pages: int = 2
    budget: int = 42
    timeout: float = 10
    deadline: float = 90
    retries: int = 1
    workers: int = 5
    since: str = ""
    until: str = ""
    expand: bool = True

    def identity(self) -> str:
        obj = asdict(self)
        for key in ("budget", "timeout", "deadline", "retries", "workers", "pages"):
            del obj[key]
        return short_id([VERSION, obj], 32)


@dataclass(frozen=True)
class Question:
    text: str
    lang: str
    angle: str
    origin: str = "user"


@dataclass(frozen=True)
class Task:
    source: str
    question: Question
    page: int
    size: int

    @property
    def key(self) -> str:
        return short_id([self.source, self.question.text, self.question.lang, self.page, self.size])

    def dump(self) -> dict:
        return {
            "key": self.key,
            "source": self.source,
            "page": self.page,
            "size": self.size,
            **asdict(self.question),
        }


@dataclass(frozen=True)
class Item:
    url: str
    title: str
    snippet: str = ""
    published: str = ""
    publisher: str = ""
    date_kind: str = "published"
    via: str = ""


@dataclass
class Batch:
    items: list[Item] = field(default_factory=list)
    more: bool = False
    # Aliases are suggestions with provenance, never unconditional instructions.
    suggestions: list[Question] = field(default_factory=list)
    dropped: int = 0
    warnings: list[str] = field(default_factory=list)
    backoff: float = 0


@dataclass(frozen=True)
class RequestSpec:
    url: str
    headers: dict[str, str] = field(default_factory=dict, repr=False)
    body: bytes | None = field(default=None, repr=False)
