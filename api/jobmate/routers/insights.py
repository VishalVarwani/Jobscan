"""Market analytics over the indexed corpus, plus the user's skill gap against it."""

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..ingest.connectors import REGISTRY
from ..llm import get_llm
from ..models import IngestRun, Job, LLMCall, Resume
from ..search.retriever import visible
from ..security import require_resume

router = APIRouter(prefix="/api", tags=["insights"])

_LANGS = ("English", "German", "French", "Spanish")


def _counts(db: Session, column, limit: int = 12) -> list[dict]:
    rows = db.execute(
        select(column, func.count()).where(*visible()).group_by(column).order_by(func.count().desc()).limit(limit)
    ).all()
    return [{"name": name or "unknown", "count": count} for name, count in rows]


def _top_skills(db: Session, where: str = "", params: dict | None = None, limit: int = 20) -> list[dict]:
    rows = db.execute(
        text(
            "SELECT skill, count(*) AS n FROM jobs, jsonb_array_elements_text(skills) AS skill "
            f"WHERE is_active AND (:sample OR source <> 'sample') {where} "
            "GROUP BY skill ORDER BY n DESC LIMIT :limit"
        ),
        {"limit": limit + len(_LANGS), "sample": get_settings().show_sample_jobs, **(params or {})},
    ).all()
    return [{"name": s, "count": n} for s, n in rows if s not in _LANGS][:limit]


@router.get("/meta")
def meta(db: Session = Depends(get_db)) -> dict:
    """What the frontend needs to describe the system honestly: mode, models, corpus size."""
    settings, llm = get_settings(), get_llm()
    last = db.scalar(select(func.max(IngestRun.finished_at)))
    return {
        "ai_enabled": llm.enabled,
        "chat_model": settings.chat_model if llm.enabled else None,
        "fast_model": settings.fast_model if llm.enabled else None,
        "embedding_model": llm.embedding_model,
        "jobs": db.scalar(select(func.count()).select_from(Job).where(*visible())) or 0,
        "companies": db.scalar(select(func.count(func.distinct(Job.company))).where(*visible())) or 0,
        "sources": [
            {"name": row["name"], "count": row["count"], "attribution": REGISTRY[row["name"]].attribution}
            for row in _counts(db, Job.source)
            if row["name"] in REGISTRY
        ],
        "last_ingest": last,
    }


@router.get("/insights/market")
def market(db: Session = Depends(get_db)) -> dict:
    since = datetime.now(UTC) - timedelta(days=30)
    per_day = db.execute(
        select(func.date_trunc("day", Job.posted_at).label("day"), func.count())
        .where(Job.posted_at >= since, *visible())
        .group_by("day")
        .order_by("day")
    ).all()
    salary = db.execute(
        text(
            "SELECT seniority, salary_currency, count(*) AS n, "
            "percentile_cont(0.5) WITHIN GROUP (ORDER BY (salary_min + salary_max) / 2) AS median "
            "FROM jobs WHERE is_active AND source <> 'sample' AND salary_min IS NOT NULL AND salary_max IS NOT NULL "
            "AND salary_currency IS NOT NULL GROUP BY seniority, salary_currency HAVING count(*) >= 3 "
            "ORDER BY n DESC LIMIT 12"
        )
    ).all()
    usage = db.execute(
        select(
            LLMCall.kind,
            LLMCall.model,
            func.count(),
            func.sum(LLMCall.input_tokens),
            func.sum(LLMCall.output_tokens),
            func.percentile_cont(0.5).within_group(LLMCall.latency_ms),
        )
        .where(LLMCall.created_at >= since)
        .group_by(LLMCall.kind, LLMCall.model)
        .order_by(func.count().desc())
    ).all()
    return {
        "skills": _top_skills(db),
        "workplace": _counts(db, Job.workplace),
        "seniority": _counts(db, Job.seniority),
        "employment_type": _counts(db, Job.employment_type),
        "language": _counts(db, Job.lang),
        "sources": _counts(db, Job.source),
        "countries": _counts(db, Job.country, limit=10),
        "companies": _counts(db, Job.company, limit=10),
        "postings_per_day": [{"day": day.date().isoformat(), "count": n} for day, n in per_day if day],
        "salary": [
            {"seniority": s, "currency": c, "count": n, "median": round(float(m))} for s, c, n, m in salary
        ],
        "llm_usage": [
            {
                "kind": kind,
                "model": model,
                "calls": calls,
                "input_tokens": int(tin or 0),
                "output_tokens": int(tout or 0),
                "p50_ms": round(float(p50 or 0)),
            }
            for kind, model, calls, tin, tout, p50 in usage
        ],
    }


@router.get("/insights/skill-gap")
def skill_gap(resume: Resume = Depends(require_resume), db: Session = Depends(get_db)) -> dict:
    """Skills in demand among the roles closest to this résumé, split into have / missing."""
    nearest = db.scalars(
        select(Job.id)
        .where(Job.embedding_model == resume.embedding_model, *visible())
        .order_by(Job.embedding.cosine_distance(resume.embedding))
        .limit(150)
    ).all()
    if not nearest:
        return {"sample": 0, "have": [], "missing": []}
    demand = _top_skills(db, "AND id = ANY(:ids)", {"ids": list(nearest)}, limit=40)
    mine = {s.lower() for s in (resume.profile or {}).get("skills", [])}
    total = len(nearest)
    rows = [{**d, "share": round(d["count"] / total, 3)} for d in demand]
    return {
        "sample": total,
        "have": [r for r in rows if r["name"].lower() in mine][:12],
        "missing": [r for r in rows if r["name"].lower() not in mine][:12],
    }
