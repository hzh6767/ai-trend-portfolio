"""Atomic run files. Checkpoints never contain requests, headers or API keys."""

from __future__ import annotations

import json
import math
import os
import tempfile
from dataclasses import asdict
from pathlib import Path

from .model import LANGUAGES, VERSION, WIKI_OFFSETS, Question, Settings, Task, clean, unique, utc


def encoded(value, *, pretty=False):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2 if pretty else None)


def write_chunks(path: Path, chunks):
    """Replace the previous file only after the last chunk succeeds."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix="." + path.name + ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.writelines(chunks)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def write(path: Path, data: str):
    write_chunks(path, (data,))


def write_json(path: Path, value):
    write(path, encoded(value, pretty=True) + "\n")


def write_lines(path: Path, rows):
    write_chunks(path, (encoded(row) + "\n" for row in rows))


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def fresh(folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    if any(folder.iterdir()):
        raise ValueError(
            "output directory is not empty. Choose a new --out or use --resume for the same search"
        )


class Checkpoints:
    def __init__(self, folder: Path, cfg: Settings, resume: bool):
        self.root = folder / ".checkpoint"
        identity = cfg.identity()
        if resume:
            if not (folder / "run.json").is_file():
                raise ValueError("--resume needs an existing run.json")
            record = read_json(folder / "run.json")
            if record.get("identity") != identity:
                raise ValueError(
                    "incompatible run. Keep the topic, sources, page size, languages and expansion settings unchanged"
                )
            if cfg.pages < record["settings"]["pages"]:
                raise ValueError(
                    "--resume may increase --pages but cannot shrink the previous plan"
                )
            if cfg.pages > record["settings"]["pages"]:
                record["settings"]["pages"] = cfg.pages
                write_json(folder / "run.json", record)
        else:
            fresh(folder)
            record = {
                "version": VERSION,
                "identity": identity,
                "created": utc(),
                "settings": asdict(cfg),
            }
            write_json(folder / "run.json", record)
        self.root.mkdir(exist_ok=True)
        self.identity = identity
        self.resume = resume
        self.pause_path = self.root / "services.json"
        self.pauses = {}
        if resume and self.pause_path.is_file():
            saved = read_json(self.pause_path)
            if saved.get("identity") != identity or not isinstance(saved.get("pauses"), dict):
                raise ValueError("invalid service checkpoint")
            for entry in saved["pauses"].values():
                if (
                    not isinstance(entry, dict)
                    or type(entry.get("until")) not in (float, int)
                    or not math.isfinite(entry["until"])
                    or not isinstance(entry.get("reason"), str)
                ):
                    raise ValueError("invalid service checkpoint")
            self.pauses = saved["pauses"]

    def pause(self, group: str, until: float, stop_reason: str):
        """A later phase can limit a service used by an earlier phase on resume."""
        self.pauses[group] = {"until": until, "reason": stop_reason}
        write_json(self.pause_path, {"identity": self.identity, "pauses": self.pauses})

    def retain(self, terms: list[Question], followups: list[Question]):
        """Keep earlier search angles if a late source changes the next plan."""
        path = self.root / "expansion.json"
        if self.resume and path.exists():
            obj = read_json(path)
            if obj.get("identity") != self.identity:
                raise ValueError("invalid expansion checkpoint")
            for key, group in (("terms", terms), ("followups", followups)):
                prior = [Question(**row) for row in obj[key]]
                if any(
                    q.lang not in LANGUAGES or not q.text or clean(q.text, 600) != q.text
                    for q in prior
                ):
                    raise ValueError("invalid expansion checkpoint")
                group[:] = unique([*prior, *group])
        write_json(
            path,
            {
                "identity": self.identity,
                "terms": [asdict(x) for x in terms],
                "followups": [asdict(x) for x in followups],
            },
        )

    def get(self, job: Task) -> dict | None:
        path = self.root / (job.key + ".json")
        if not self.resume or not path.is_file():
            return None
        row = read_json(path)
        if (
            not isinstance(row, dict)
            or row.get("key") != job.key
            or row.get("source") != job.source
            or row.get("window") != (asdict(job.window) if job.window else None)
            or row.get("page") != job.page
            or row.get("size") != job.size
            or (not job.entity and (
                row.get("text") != job.question.text or row.get("lang") != job.question.lang
            ))
            or row.get("identity") != self.identity
            or row.get("status") not in ("ok", "empty", "error")
            or not isinstance(row.get("items"), list)
        ):
            raise ValueError("invalid checkpoint for " + job.key)
        # Through 1.12.0 a short SearXNG page was incorrectly marked as final.
        # Reuse the saved results and let the existing budget govern the next page.
        if job.source == "searxng" and row["status"] == "ok" and row["items"]:
            row["more"] = True
        # Older Wikipedia and Wikinews checkpoints remembered only that a
        # next page existed. Preserve their former offset and flag the estimate.
        if (
            job.source in WIKI_OFFSETS and row.get("more") and not row.get("cursor")
            and not {"invalid_continuation", "page_clipped"}.intersection(row.get("warnings", []))
        ):
            row["cursor"] = str(job.page * job.size)
            row.setdefault("warnings", []).append("estimated_offset")
        return row

    def completed(self, job: Task) -> bool:
        row = self.get(job)
        return bool(row and row["status"] in ("ok", "empty"))

    def save(self, row: dict):
        write_json(self.root / (row["key"] + ".json"), dict(row, identity=self.identity))
