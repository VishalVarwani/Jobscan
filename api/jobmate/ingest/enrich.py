"""LLM enrichment: turn a free-text posting into structured, filterable facts."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..llm import LLM, LLMUnavailable
from ..models import Job
from ..prompts import ENRICH_JOB, wrap_untrusted
from ..skills import merge_skills

log = logging.getLogger("jobmate.enrich")


class JobFacts(BaseModel):
    summary: str = Field(description="Two plain sentences: what the role does and for whom. No hype.")
    seniority: Literal["intern", "junior", "mid", "senior", "lead"]
    workplace: Literal["remote", "hybrid", "onsite", "unknown"]
    employment_type: Literal["full_time", "part_time", "contract", "internship", "working_student", "unknown"]
    skills_required: list[str] = Field(description="Concrete must-have skills and tools, max 12.")
    skills_nice_to_have: list[str] = Field(description="Explicitly optional skills, max 8.")
    responsibilities: list[str] = Field(description="Up to 4 short bullet phrases.")
    years_experience_min: int | None
    languages_required: list[str] = Field(description="Human languages required, e.g. ['English', 'German'].")
    german_required: bool
    visa_sponsorship: Literal["yes", "no", "unknown"]
    salary_min: float | None = Field(description="Annual, only if stated in the posting.")
    salary_max: float | None
    salary_currency: str | None = Field(description="ISO 4217 code, only if stated.")


def enrich_job(llm: LLM, job: Job) -> JobFacts:
    posting = f"Title: {job.title}\nCompany: {job.company}\nLocation: {job.location}\n\n{(job.body or job.description)[:9000]}"
    return llm.parse(JobFacts, kind="enrich_job", instructions=ENRICH_JOB, user=wrap_untrusted("posting", posting))


def apply_facts(job: Job, facts: JobFacts, model: str) -> None:
    job.summary = facts.summary.strip() or job.summary
    job.seniority = facts.seniority
    if facts.workplace != "unknown":
        job.workplace = facts.workplace
    if facts.employment_type != "unknown":
        job.employment_type = facts.employment_type
    job.skills = merge_skills(facts.skills_required, facts.skills_nice_to_have, job.skills or [], limit=24)
    job.skills_text = " ".join(job.skills)
    if facts.salary_min and facts.salary_max and not job.salary_min:
        job.salary_min, job.salary_max = facts.salary_min, facts.salary_max
        job.salary_currency = (facts.salary_currency or "")[:3].upper() or None
    job.facts = {
        **(job.facts or {}),
        "must_have": merge_skills(facts.skills_required, limit=12),
        "nice_to_have": merge_skills(facts.skills_nice_to_have, limit=8),
        "responsibilities": facts.responsibilities[:4],
        "years_experience_min": facts.years_experience_min,
        "languages_required": facts.languages_required,
        "german_required": facts.german_required,
        "visa_sponsorship": facts.visa_sponsorship,
    }
    job.enriched_by = model
    job.embedding_model = None  # skills/summary changed: re-embed the job-level vector


def enrich_pending(db: Session, llm: LLM, *, limit: int = 200, workers: int = 6) -> int:
    """LLM-enrich postings still on rule-based facts. Safe to re-run; skips on failure."""
    if not llm.enabled:
        return 0
    jobs = list(
        db.scalars(
            select(Job).where(Job.enriched_by == "rules").order_by(Job.posted_at.desc().nullslast()).limit(limit)
        )
    )

    def work(job: Job) -> tuple[Job, JobFacts | None]:
        try:
            return job, enrich_job(llm, job)
        except LLMUnavailable as exc:
            log.warning("enrich failed for %s: %s", job.id, exc)
            return job, None

    done = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for job, facts in pool.map(work, jobs):
            if facts is not None:
                apply_facts(job, facts, llm.settings.fast_model)
                done += 1
    db.commit()
    return done
