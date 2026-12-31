"""Optional offline multilingual sentence embeddings and deterministic score replay.

Only an explicit host-side selection may load a model. Saved reports contain
scalar scores bound to the query and text, never local paths or executable data.
"""

from __future__ import annotations

import math
from contextlib import contextmanager
from contextvars import ContextVar
from hashlib import sha256
from pathlib import Path

from .model import short_id, unique

MODEL = "Xenova/paraphrase-multilingual-MiniLM-L12-v2"
REVISION = "2c4055b12046f11709e9df2c122e59ffbdc2f900"
FILES = {
    "model_quantized.onnx": "66fc00f5f29afcaff34092e1bdd20008ca3918265a82fb9695a551e510cc4ebc",
    "tokenizer.json": "b60b6b43406a48bf3638526314f3d232d97058bc93472ff2de930d43686fa441",
}
MAX_ROWS = 1000
_ACTIVE = ContextVar("wide_web_search_encoder", default=None)


def verified(directory, name):
    path = Path(directory) / name
    if not path.is_file() or path.stat().st_size > 128 * 1024 * 1024:
        raise ValueError(f"missing or oversized encoder file {name}")
    data = path.read_bytes()
    if sha256(data).hexdigest() != FILES[name]:
        raise ValueError(f"unexpected encoder checksum for {name} at revision {REVISION}")
    return data


class Encoder:
    """Mean pool the last hidden state, excluding padding, then L2 normalize."""

    def __init__(self, directory):
        tokenizer = verified(directory, "tokenizer.json")
        model = verified(directory, "model_quantized.onnx")
        try:
            import numpy as np
            import onnxruntime as runtime
            from tokenizers import Tokenizer
        except ImportError as exc:
            raise ValueError("install numpy, onnxruntime and tokenizers for --encoder") from exc
        self.np = np
        options = runtime.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        try:
            self.tokenizer = Tokenizer.from_str(tokenizer.decode("utf-8"))
            self.tokenizer.enable_truncation(max_length=96)
            self.tokenizer.enable_padding(pad_id=1, pad_token="<pad>")
            self.session = runtime.InferenceSession(
                model, sess_options=options, providers=["CPUExecutionProvider"]
            )
        except Exception as exc:
            raise ValueError("could not initialize the local sentence encoder") from exc

    def vectors(self, texts):
        np = self.np
        batch = self.tokenizer.encode_batch(texts)
        ids = np.array([row.ids for row in batch], dtype=np.int64)
        mask = np.array([row.attention_mask for row in batch], dtype=np.int64)
        feed = {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
        hidden = self.session.run(["last_hidden_state"], feed)[0]
        pooled = (hidden * mask[:, :, None]).sum(axis=1) / mask.sum(axis=1, keepdims=True)
        return pooled / np.maximum(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-12)

    def similarities(self, names, texts):
        try:
            queries = self.vectors(names)
            output = []
            for start in range(0, len(texts), 16):
                documents = self.vectors(texts[start : start + 16])
                output.extend((documents @ queries.T).max(axis=1).tolist())
            return output
        except Exception as exc:
            raise ValueError("local sentence encoding failed") from exc


@contextmanager
def activate(directory):
    """The CLI or MCP host selects weights. A tool caller cannot set this path."""
    token = _ACTIVE.set(Encoder(directory) if directory else None)
    try:
        yield
    finally:
        _ACTIVE.reset(token)


def _valid(score):
    return type(score) in (float, int) and -1 <= score <= 1


def apply(cfg, terms, results, previous, focus, *, multiple):
    """Rerank a bounded shortlist and rescue strong cross-language matches."""
    encoder = _ACTIVE.get()
    if multiple or not results or (not encoder and not previous):
        return None
    prior = {}
    if (
        isinstance(previous, dict)
        and previous.get("revision") == REVISION
        and isinstance(previous.get("scores"), dict)
    ):
        prior = previous["scores"]
    names = unique([cfg.topic, *terms])[:4]
    rows = sorted(results, key=lambda r: (-r["display_score"], r["id"]))[:MAX_ROWS]
    texts = [(r["title"][:220] + " " + r["snippet"][:340]).strip() for r in rows]
    keys = [short_id([names, text], 32) for text in texts]
    scores = {k: prior[k] for k in keys if _valid(prior.get(k))}
    if encoder:
        todo = {k: t for k, t in zip(keys, texts, strict=True) if k not in scores and t}
        if todo:
            # Batch similar lengths to keep padding and CPU use low.
            order = sorted(todo, key=lambda key: len(todo[key]))
            values = encoder.similarities(names, [todo[k] for k in order])
            for key, score in zip(order, values, strict=True):
                if not math.isfinite(score):
                    raise ValueError("invalid sentence score")
                scores[key] = round(max(-1.0, min(1.0, score)), 6)
    if not scores:
        return None
    rescued = 0
    scored = 0
    for row, key in zip(rows, keys, strict=True):
        if key not in scores:
            continue
        scored += 1
        score = scores[key]
        label = row["focus"]
        label["vector_similarity"] = score
        signals = label["signals"]
        # Preserve candidate navigation signals and explicit user qualifiers.
        # Never infer outright exclusion from an embedding alone.
        anchor = "subject" in signals or "entity_domain" in signals
        weight = 0.35 if anchor else 1.25
        row["display_score"] *= 1 + weight * (max(0.0, score) - 0.4)
        if (
            score >= 0.60
            and label["level"] == "other"
            and not label.get("lead_only")
            and not ({"different_context", "acronym"} & set(signals))
        ):
            label["level"] = "related"
            label["recovered"] = True
            signals.append("vector_context")
            row["display_score"] *= 0.90 / 0.32
            focus["levels"]["other"] -= 1
            focus["levels"]["related"] = focus["levels"].get("related", 0) + 1
            rescued += 1
    return {
        "model": MODEL,
        "revision": REVISION,
        "dimensions": 384,
        "scored": scored,
        "unscored": len(results) - scored,
        "rescued": rescued,
        "scores": scores,
    }
