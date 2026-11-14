"""Per-job AI services: fit report, cover letter, interview prep.

Each has an LLM implementation grounded in (résumé, posting) and a deterministic
fallback so the feature still returns something honest without a key.
"""

from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import select
from sqlalchemy.orm import Session

from .llm import LLM, LLMUnavailable
from .models import FitReportRow, Job, Resume
from .prompts import COVER_LETTER, FIT_REPORT, INTERVIEW_PREP, wrap_untrusted
from .resume.matching import match_job
from .schemas import FitReport, Gap, InterviewPrep, InterviewQuestion, Strength


def _context(resume: Resume, job: Job) -> str:
    posting = (
        f"Title: {job.title}\nCompany: {job.company}\nLocation: {job.location} ({job.workplace})\n"
        f"Seniority: {job.seniority}\nSkills: {', '.join(job.skills or [])}\n\n{job.description[:9000]}"
    )
    return f"{wrap_untrusted('posting', posting)}\n\n{wrap_untrusted('resume', resume.text[:14000])}"


# ------------------------------------------------------------------ fit report
def fit_report(db: Session, llm: LLM, resume: Resume, job: Job, *, refresh: bool = False) -> tuple[FitReport, str, bool]:
    """Returns (report, model, cached). Cached per (résumé, job): a new upload invalidates it."""
    row = db.scalar(select(FitReportRow).where(FitReportRow.resume_id == resume.id, FitReportRow.job_id == job.id))
    if row is not None and not refresh and (row.model != "rules" or not llm.enabled):
        return FitReport.model_validate(row.report), row.model, True

    try:
        report = llm.parse(FitReport, kind="fit_report", instructions=FIT_REPORT, user=_context(resume, job), fast=False)
        report.score = max(0, min(100, report.score))
        model = llm.settings.chat_model
    except LLMUnavailable:
        report, model = _rule_fit(resume, job), "rules"

    if row is None:
        db.add(FitReportRow(resume_id=resume.id, job_id=job.id, report=report.model_dump(), model=model))
    else:
        row.report, row.model = report.model_dump(), model
    db.commit()
    return report, model, False


def _rule_fit(resume: Resume, job: Job) -> FitReport:
    match = match_job(resume, job)
    score = match.score if match else 50
    matched = match.matched_skills if match else []
    missing = match.missing_skills if match else []
    verdict = "strong" if score >= 80 else "good" if score >= 62 else "stretch" if score >= 42 else "weak"
    facts = job.facts or {}
    gaps = [
        Gap(
            requirement=skill,
            severity="significant" if i < 3 else "minor",
            mitigation=f"Not found on your résumé. If you have used {skill}, name it explicitly; "
            "otherwise be ready to explain the closest tool you know.",
        )
        for i, skill in enumerate(missing[:6])
    ]
    if facts.get("german_required") and "german" not in {s.lower() for s in (resume.profile or {}).get("skills", [])}:
        gaps.insert(
            0,
            Gap(
                requirement="German language",
                severity="blocker",
                mitigation="The posting appears to require German. Confirm the working language before applying.",
            ),
        )
    return FitReport(
        score=score,
        verdict=verdict,
        summary=(
            f"Rule-based estimate (no OpenAI key configured): your résumé covers {len(matched)} of "
            f"{len(matched) + len(missing)} skills this posting lists."
        ),
        strengths=[Strength(point=f"Experience with {s}", evidence=f"{s} appears on your résumé.") for s in matched[:6]],
        gaps=gaps,
        keywords_to_add=missing[:6],
        talking_points=[f"Lead with your {s} work." for s in matched[:3]],
    )


# ---------------------------------------------------------------- cover letter
def cover_letter(llm: LLM, resume: Resume, job: Job, *, tone: str = "") -> Iterator[str]:
    user = _context(resume, job)
    if tone:
        user += f"\n\nRequested tone: {tone[:80]}"
    emitted = False
    try:
        for delta in llm.stream_text(kind="cover_letter", instructions=COVER_LETTER, user=user):
            emitted = True
            yield delta
    except LLMUnavailable:
        if emitted:  # failed mid-letter: surface it rather than splice a template on
            raise
        yield from _chunks(_rule_letter(resume, job))


def _rule_letter(resume: Resume, job: Job) -> str:
    profile = resume.profile or {}
    match = match_job(resume, job)
    matched = ", ".join((match.matched_skills if match else [])[:5]) or "the core requirements"
    name = profile.get("full_name") or "[Your name]"
    return (
        f"Dear {job.company or 'Hiring'} team,\n\n"
        f"I am applying for the {job.title} role. My background lines up with what you are looking "
        f"for, particularly {matched}.\n\n"
        f"{profile.get('summary') or 'My résumé is attached with details of my recent work.'}\n\n"
        "I would welcome the chance to talk through how I could contribute.\n\n"
        f"Best regards,\n{name}\n\n"
        "— Template draft: add an OpenAI key to generate a letter grounded in your résumé and this posting."
    )


# -------------------------------------------------------------- interview prep
def interview_prep(llm: LLM, resume: Resume, job: Job) -> tuple[InterviewPrep, str]:
    try:
        prep = llm.parse(
            InterviewPrep, kind="interview_prep", instructions=INTERVIEW_PREP, user=_context(resume, job), fast=False
        )
        return prep, llm.settings.chat_model
    except LLMUnavailable:
        return _rule_prep(resume, job), "rules"


def _rule_prep(resume: Resume, job: Job) -> InterviewPrep:
    match = match_job(resume, job)
    matched = (match.matched_skills if match else [])[:3]
    missing = (match.missing_skills if match else [])[:2]
    questions = [
        InterviewQuestion(
            question=f"Walk me through a project where you used {skill} in production.",
            category="technical",
            why_asked=f"{skill} is listed in the posting; they want depth, not familiarity.",
            your_angle=f"Pick your strongest {skill} project: the problem, your decisions, the measurable result.",
        )
        for skill in matched
    ] + [
        InterviewQuestion(
            question=f"This role uses {skill}. How would you get productive with it?",
            category="technical",
            why_asked=f"{skill} is required and not on your résumé.",
            your_angle="Be direct about the gap, then map it to the closest tool you know and how fast you ramped up before.",
        )
        for skill in missing
    ]
    questions += [
        InterviewQuestion(
            question=f"Why {job.company or 'this company'}, and why this role now?",
            category="company",
            why_asked="Tests motivation and whether you understood the posting.",
            your_angle="Tie one specific responsibility from the posting to something you have already done.",
        ),
        InterviewQuestion(
            question="Tell me about a time you disagreed with a technical decision.",
            category="behavioural",
            why_asked="Signals how you collaborate under tension.",
            your_angle="Situation, what you proposed, how it was resolved, what you would do differently.",
        ),
    ]
    return InterviewPrep(questions=questions)


def _chunks(text: str, size: int = 24) -> Iterator[str]:
    for start in range(0, len(text), size):
        yield text[start : start + size]
