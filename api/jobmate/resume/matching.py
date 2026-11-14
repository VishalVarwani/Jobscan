"""Résumé ↔ job match score: embedding similarity blended with skill coverage.

Deliberately cheap and transparent: it runs for every card in a result list, with no
model call. The LLM `FitReport` is the deep, on-demand second opinion.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from ..schemas import MatchInfo

# Cosine similarity → [0, 1] calibration per embedding space: (floor, ceiling).
_CALIBRATION = {"local-hash-v1": (0.02, 0.40)}
_DEFAULT_CALIBRATION = (0.18, 0.62)  # text-embedding-3-* résumé↔posting similarities
_HUMAN_LANGUAGES = {"german", "english", "french", "spanish"}


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    va, vb = np.asarray(a, dtype=np.float32), np.asarray(b, dtype=np.float32)
    denom = float(np.linalg.norm(va) * np.linalg.norm(vb))
    return float(va @ vb) / denom if denom else 0.0


def skill_overlap(resume_skills: list[str], job_skills: list[str]) -> tuple[list[str], list[str]]:
    have = {s.lower() for s in resume_skills}
    wanted = [s for s in job_skills if s.lower() not in _HUMAN_LANGUAGES]
    matched = [s for s in wanted if s.lower() in have]
    missing = [s for s in wanted if s.lower() not in have]
    return matched, missing


def match_job(resume, job) -> MatchInfo | None:
    if resume is None or resume.embedding is None or job.embedding is None:
        return None
    if resume.embedding_model != job.embedding_model:
        return None  # vectors from different models are not comparable
    similarity = cosine(resume.embedding, job.embedding)
    floor, ceiling = _CALIBRATION.get(resume.embedding_model, _DEFAULT_CALIBRATION)
    semantic = min(1.0, max(0.0, (similarity - floor) / (ceiling - floor)))

    must_have = (job.facts or {}).get("must_have") or job.skills or []
    matched, missing = skill_overlap((resume.profile or {}).get("skills") or [], must_have)
    if matched or missing:
        coverage = len(matched) / (len(matched) + len(missing))
        score = 0.55 * semantic + 0.45 * coverage
    else:
        score = semantic
    return MatchInfo(
        score=round(100 * score),
        similarity=round(similarity, 4),
        matched_skills=matched[:12],
        missing_skills=missing[:12],
    )
