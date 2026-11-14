import json
import time
from collections.abc import Iterator

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import advisor
from ..config import get_settings
from ..db import SessionLocal, get_db
from ..llm import LLMUnavailable, get_llm
from ..models import Job, Resume, User
from ..schemas import FitOut, InterviewPrep, JobDetail, SearchRequest, SearchResponse
from ..search import retriever
from ..search.understand import merge_filters, understand
from ..security import current_user, limit_ai, limit_search, optional_resume, optional_user, require_resume

router = APIRouter(prefix="/api", tags=["jobs"])


@router.post("/search", response_model=SearchResponse, dependencies=[Depends(limit_search)])
def search_jobs(
    body: SearchRequest,
    db: Session = Depends(get_db),
    user: User | None = Depends(optional_user),
    resume: Resume | None = Depends(optional_resume),
) -> SearchResponse:
    started = time.perf_counter()
    query = body.query.strip()
    parsed, by = (understand(query) if body.understand else (None, "none")) if query else (None, "none")
    filters = merge_filters(parsed, body.filters, body.ignore_inferred)
    relaxed = False

    def run(active):
        return retriever.search(
            db,
            query=query,
            parsed=parsed,
            filters=active,
            limit=body.limit,
            offset=body.offset,
            sort=body.sort,
            rerank=body.rerank,
            resume=resume,
            user_id=user.id if user else None,
        )

    try:
        found = run(filters)
        if found.total == 0 and filters != body.filters:
            # Filters we inferred from the text matched nothing: fall back to what the user
            # set explicitly rather than show an empty page, and say so.
            filters, relaxed = body.filters, True
            found = run(filters)
    except LLMUnavailable as exc:
        raise HTTPException(503, "Search is temporarily unavailable (embedding service).") from exc
    return SearchResponse(
        query=query,
        parsed=parsed,
        applied_filters=filters,
        understood_by=by,
        retrieval=found.retrieval,
        relaxed=relaxed,
        embedding_model=get_llm().embedding_model,
        total=found.total,
        took_ms=int((time.perf_counter() - started) * 1000),
        results=found.cards,
    )


def _job_or_404(db: Session, job_id: str) -> Job:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(404, "That job is no longer in the index.")
    return job


@router.get("/jobs/{job_id}", response_model=JobDetail)
def job_detail(
    job_id: str,
    db: Session = Depends(get_db),
    user: User | None = Depends(optional_user),
    resume: Resume | None = Depends(optional_resume),
) -> JobDetail:
    job = _job_or_404(db, job_id)
    stage = retriever.stages_for(db, user.id if user else None, [job.id]).get(job.id)
    card = retriever.to_card(job, resume=resume, stage=stage)
    return JobDetail(
        **card.model_dump(),
        description=job.description,
        tags=job.tags or [],
        facts=job.facts or {},
        enriched_by=job.enriched_by,
        similar=retriever.similar_jobs(db, job, resume=resume),
    )


@router.post("/jobs/{job_id}/fit", response_model=FitOut, dependencies=[Depends(limit_ai)])
def job_fit(
    job_id: str,
    refresh: bool = False,
    db: Session = Depends(get_db),
    resume: Resume = Depends(require_resume),
) -> FitOut:
    report, model, cached = advisor.fit_report(db, get_llm(), resume, _job_or_404(db, job_id), refresh=refresh)
    return FitOut(report=report, model=model, cached=cached)


class InterviewOut(BaseModel):
    prep: InterviewPrep
    model: str


@router.post("/jobs/{job_id}/interview-prep", response_model=InterviewOut, dependencies=[Depends(limit_ai)])
def job_interview_prep(
    job_id: str, db: Session = Depends(get_db), resume: Resume = Depends(require_resume)
) -> InterviewOut:
    prep, model = advisor.interview_prep(get_llm(), resume, _job_or_404(db, job_id))
    return InterviewOut(prep=prep, model=model)


class CoverLetterRequest(BaseModel):
    tone: str = Field(default="", max_length=80)


def sse(events: Iterator[dict]) -> StreamingResponse:
    def gen() -> Iterator[str]:
        for event in events:
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/jobs/{job_id}/cover-letter", dependencies=[Depends(limit_ai)])
def job_cover_letter(
    job_id: str,
    body: CoverLetterRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
    resume: Resume = Depends(require_resume),
) -> StreamingResponse:
    _job_or_404(db, job_id)
    resume_id = resume.id
    llm = get_llm()

    def events() -> Iterator[dict]:
        # The request-scoped session is gone by the time the stream runs: open our own.
        with SessionLocal() as stream_db:
            job = stream_db.get(Job, job_id)
            fresh = stream_db.get(Resume, resume_id)
            if job is None or fresh is None:
                yield {"type": "error", "message": "Job or résumé no longer available."}
                return
            try:
                for delta in advisor.cover_letter(llm, fresh, job, tone=body.tone):
                    yield {"type": "delta", "text": delta}
                yield {"type": "done", "mode": get_settings().chat_model if llm.enabled else "offline"}
            except LLMUnavailable:
                yield {"type": "error", "message": "The AI service stopped mid-letter. Please try again."}

    return sse(events())
