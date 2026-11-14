from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session, defer

from ..config import get_settings
from ..db import get_db
from ..llm import LLMUnavailable, get_llm
from ..models import Job, Resume, User
from ..resume.parser import ResumeError, build_profile, extract_text, profile_document
from ..schemas import CandidateProfile, JobCard, ResumeOut
from ..search import retriever
from ..security import current_user, limit_ai, optional_resume, require_resume

router = APIRouter(prefix="/api/resume", tags=["resume"])


def _out(resume: Resume) -> ResumeOut:
    return ResumeOut(
        id=resume.id,
        filename=resume.filename,
        profile=CandidateProfile.model_validate(resume.profile),
        profiled_by=resume.profiled_by,
        created_at=resume.created_at,
        chars=len(resume.text),
    )


@router.get("", response_model=ResumeOut | None)
def get_resume(resume: Resume | None = Depends(optional_resume), _: User = Depends(current_user)):
    return _out(resume) if resume else None


@router.post("", response_model=ResumeOut, dependencies=[Depends(limit_ai)])
def upload_resume(
    file: UploadFile = File(...),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> ResumeOut:
    # Sync on purpose: parsing and the model calls block, so FastAPI runs this in its threadpool.
    settings = get_settings()
    data = file.file.read(settings.max_resume_bytes + 1)
    if len(data) > settings.max_resume_bytes:
        raise HTTPException(413, "That file is larger than 4 MB.")
    try:
        text = extract_text(file.filename or "resume", data)
    except ResumeError as exc:
        raise HTTPException(422, str(exc)) from exc

    llm = get_llm()
    profile, by = build_profile(llm, text)
    try:
        vector = llm.embed_one(profile_document(profile, text), kind="embed_resume")
    except LLMUnavailable as exc:
        raise HTTPException(503, "Could not embed the résumé right now. Please try again.") from exc

    # One résumé per user: a new upload replaces the old one (and its cached fit reports).
    existing = db.scalar(select(Resume).where(Resume.user_id == user.id))
    if existing is not None:
        db.delete(existing)
        db.flush()
    resume = Resume(
        user_id=user.id,
        filename=(file.filename or "resume")[:255],
        text=text,
        profile=profile.model_dump(),
        profiled_by=by,
        embedding=vector,
        embedding_model=llm.embedding_model,
    )
    db.add(resume)
    db.commit()
    return _out(resume)


@router.delete("", status_code=204)
def delete_resume(resume: Resume = Depends(require_resume), db: Session = Depends(get_db)) -> None:
    db.delete(resume)
    db.commit()


@router.get("/matches", response_model=list[JobCard])
def resume_matches(
    limit: int = 12,
    resume: Resume = Depends(require_resume),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> list[JobCard]:
    """Jobs nearest to the candidate vector, re-scored with skill coverage."""
    limit = max(1, min(limit, 30))
    distance = Job.embedding.cosine_distance(resume.embedding)
    jobs = list(
        db.scalars(
            select(Job)
            .options(defer(Job.description))
            .where(Job.embedding_model == resume.embedding_model, *retriever.visible())
            .order_by(distance)
            .limit(limit * 4)
        )
    )
    stages = retriever.stages_for(db, user.id, [j.id for j in jobs])
    seen: set[str] = set()
    cards: list[JobCard] = []
    for job in jobs:
        if job.dedupe_key in seen:
            continue
        seen.add(job.dedupe_key)
        cards.append(retriever.to_card(job, resume=resume, stage=stages.get(job.id)))
    cards.sort(key=lambda c: -(c.match.score if c.match else 0))
    return cards[:limit]
