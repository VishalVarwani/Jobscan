"""Deterministic local embedder used when no OpenAI key is configured.

Feature hashing over unigrams, bigrams and canonical skills. It is nowhere near a
learned embedding, but it is real lexical-semantic signal: the whole product (ingest,
hybrid search, matching, evals, CI) runs end to end with zero external calls, and the
vectors live in the same pgvector column so the code path is identical.
"""

from __future__ import annotations

import hashlib
import math
import re

from ..skills import extract_skills

MODEL_NAME = "local-hash-v1"

_STOP = set(
    "a an the and or of to in for with on at by from as is are be we you our your this that it will "
    "have has can who what all not more their they us about into und der die das mit für wir sie ist "
    "ein eine von zu den dem im auf als auch bei oder m w d f".split()
)
_TOKEN = re.compile(r"[a-zäöüß][a-zäöüß0-9+#.]*")


def _tokens(text: str) -> list[str]:
    return [t.strip(".") for t in _TOKEN.findall(text.lower()) if t not in _STOP and len(t) > 1]


def _bucket(feature: str, dim: int) -> tuple[int, float]:
    digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
    value = int.from_bytes(digest, "little")
    return value % dim, 1.0 if (value >> 63) & 1 else -1.0


def embed_one(text: str, dim: int) -> list[float]:
    vec = [0.0] * dim
    tokens = _tokens(text[:20000])
    counts: dict[str, float] = {}
    for tok in tokens:
        counts[tok] = counts.get(tok, 0.0) + 1.0
    for a, b in zip(tokens, tokens[1:], strict=False):
        key = f"{a}_{b}"
        counts[key] = counts.get(key, 0.0) + 0.5
    # Skills are the strongest matching signal in this domain: up-weight them and
    # collapse aliases ("k8s" and "Kubernetes" hash to the same feature).
    for skill in extract_skills(text):
        key = f"skill::{skill.lower()}"
        counts[key] = counts.get(key, 0.0) + 6.0
    for feature, count in counts.items():
        index, sign = _bucket(feature, dim)
        vec[index] += sign * (1.0 + math.log(count))
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def embed_many(texts: list[str], dim: int) -> list[list[float]]:
    return [embed_one(t, dim) for t in texts]
