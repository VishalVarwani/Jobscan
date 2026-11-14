"""Tools the copilot can call. Each returns (JSON-able result for the model, job cards for the UI)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..advisor import fit_report
from ..llm import LLM
from ..models import Application, Job, Resume, User
from ..schemas import STAGES, JobCard, SearchFilters
from ..search import retriever
from ..search.understand import merge_filters, rule_parse


def _nullable(schema: dict) -> dict:
    out = dict(schema)
    out["type"] = [schema["type"], "null"]
    if "enum" in out:
        out["enum"] = [*out["enum"], None]
    return out


def _tool(name: str, description: str, properties: dict[str, dict]) -> dict:
    # Strict mode: every property is required; optional ones are nullable instead.
    return {
        "type": "function",
        "name": name,
        "description": description,
        "strict": True,
        "parameters": {
            "type": "object",
            "properties": properties,
            "required": list(properties),
            "additionalProperties": False,
        },
    }


TOOLS: list[dict] = [
    _tool(
        "search_jobs",
        "Hybrid semantic + keyword search over the live job index. Returns the best-matching postings "
        "with ids, key facts and (if the user has a résumé) a match score.",
        {
            "query": {"type": "string", "description": "The role wanted, in natural language, with key skills."},
            "location": _nullable({"type": "string", "description": "City or region filter."}),
            "country": _nullable({"type": "string", "description": "ISO-3166 alpha-2 code, e.g. DE."}),
            "workplace": _nullable({"type": "string", "enum": ["remote", "hybrid", "onsite"]}),
            "seniority": _nullable({"type": "string", "enum": ["intern", "junior", "mid", "senior", "lead"]}),
            "english_only": _nullable({"type": "boolean", "description": "Exclude roles requiring German."}),
            "max_age_days": _nullable({"type": "integer"}),
            "limit": _nullable({"type": "integer", "description": "1-8, default 6."}),
        },
    ),
    _tool(
        "get_job",
        "Full text and extracted facts for one posting.",
        {"job_id": {"type": "string", "description": "12-character job id."}},
    ),
    _tool("get_profile", "The user's parsed résumé: headline, skills, roles, education.", {}),
    _tool(
        "analyze_fit",
        "Detailed fit analysis of the user's résumé against one job: score, strengths, gaps, talking points.",
        {"job_id": {"type": "string"}},
    ),
    _tool(
        "track_job",
        "Add a job to the user's application tracker or move it to another stage. Only on explicit request.",
        {
            "job_id": {"type": "string"},
            "stage": {"type": "string", "enum": list(STAGES)},
        },
    ),
]


class ToolContext:
    def __init__(self, db: Session, llm: LLM, user: User | None, resume: Resume | None) -> None:
        self.db, self.llm, self.user, self.resume = db, llm, user, resume


def _brief(card: JobCard) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": card.id,
        "title": card.title,
        "company": card.company,
        "location": card.location,
        "workplace": card.workplace,
        "seniority": card.seniority,
        "skills": card.skills[:8],
        "summary": card.summary,
        "posted": card.posted_at.date().isoformat() if card.posted_at else None,
        "german_required": card.german_required,
    }
    if card.salary_min and card.salary_max:
        out["salary"] = f"{card.salary_min:,.0f}-{card.salary_max:,.0f} {card.salary_currency or ''}".strip()
    if card.match:
        out["match_score"] = card.match.score
        out["missing_skills"] = card.match.missing_skills[:5]
    if card.evidence:
        out["passage"] = card.evidence
    return out


def search_jobs(ctx: ToolContext, args: dict) -> tuple[dict, list[JobCard]]:
    query = str(args.get("query") or "").strip()
    parsed = rule_parse(query)
    explicit = SearchFilters(
        workplace=[args["workplace"]] if args.get("workplace") else [],
        seniority=[args["seniority"]] if args.get("seniority") else [],
        country=(args.get("country") or None),
        location=(args.get("location") or None),
        english_only=args.get("english_only"),
        max_age_days=args.get("max_age_days"),
    )
    # The model already separated filters from the query: trust its arguments, and take
    # only keyword/skill hints from the rule parser.
    parsed.workplace = parsed.seniority = parsed.employment_type = None
    parsed.location = parsed.country = parsed.english_only = parsed.max_age_days = None
    limit = max(1, min(int(args.get("limit") or 6), 8))
    found = retriever.search(
        ctx.db,
        query=query,
        parsed=parsed,
        filters=merge_filters(parsed, explicit),
        limit=limit,
        resume=ctx.resume,
        user_id=ctx.user.id if ctx.user else None,
    )
    result = {"total_candidates": found.total, "jobs": [_brief(c) for c in found.cards]}
    if not found.cards:
        result["note"] = "No postings matched. Try a broader query or fewer filters."
    return result, found.cards


def get_job(ctx: ToolContext, args: dict) -> tuple[dict, list[JobCard]]:
    job = ctx.db.get(Job, str(args.get("job_id") or "")[:12])
    if job is None:
        return {"error": "No job with that id."}, []
    card = retriever.to_card(job, resume=ctx.resume)
    result = _brief(card) | {
        "url": job.url,
        "employment_type": job.employment_type,
        "facts": job.facts,
        "description": job.description[:6000],
    }
    return result, [card]


def get_profile(ctx: ToolContext, args: dict) -> tuple[dict, list[JobCard]]:
    if ctx.resume is None:
        return {"error": "The user has not uploaded a résumé yet."}, []
    return {"profile": ctx.resume.profile}, []


def analyze_fit(ctx: ToolContext, args: dict) -> tuple[dict, list[JobCard]]:
    if ctx.resume is None:
        return {"error": "The user has not uploaded a résumé yet."}, []
    job = ctx.db.get(Job, str(args.get("job_id") or "")[:12])
    if job is None:
        return {"error": "No job with that id."}, []
    report, _model, _cached = fit_report(ctx.db, ctx.llm, ctx.resume, job)
    return {"job_id": job.id, "title": job.title, "fit": report.model_dump()}, [
        retriever.to_card(job, resume=ctx.resume)
    ]


def track_job(ctx: ToolContext, args: dict) -> tuple[dict, list[JobCard]]:
    if ctx.user is None:
        return {"error": "The user is not signed in."}, []
    job = ctx.db.get(Job, str(args.get("job_id") or "")[:12])
    stage = args.get("stage") or "saved"
    if job is None or stage not in STAGES:
        return {"error": "Unknown job id or stage."}, []
    row = ctx.db.scalar(
        select(Application).where(Application.user_id == ctx.user.id, Application.job_id == job.id)
    )
    if row is None:
        ctx.db.add(Application(user_id=ctx.user.id, job_id=job.id, stage=stage))
    else:
        row.stage = stage
    ctx.db.commit()
    return {"ok": True, "job_id": job.id, "stage": stage}, [retriever.to_card(job, resume=ctx.resume, stage=stage)]


HANDLERS = {
    "search_jobs": search_jobs,
    "get_job": get_job,
    "get_profile": get_profile,
    "analyze_fit": analyze_fit,
    "track_job": track_job,
}


def describe(name: str, args: dict, result: dict) -> str:
    """One-line, human-readable trace of a tool call for the UI."""
    if "error" in result:
        return result["error"]
    if name == "search_jobs":
        return f"{len(result.get('jobs', []))} of {result.get('total_candidates', 0)} candidates"
    if name == "get_job":
        return f"{result.get('title', '')} · {result.get('company', '')}"
    if name == "get_profile":
        return (result.get("profile") or {}).get("headline", "profile loaded")
    if name == "analyze_fit":
        return f"fit {result.get('fit', {}).get('score', '?')}/100"
    if name == "track_job":
        return f"moved to {result.get('stage')}"
    return "done"
