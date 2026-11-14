from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, defer, joinedload

from ..db import get_db
from ..models import Application, Job, Resume, User
from ..schemas import ApplicationOut, ApplicationUpsert
from ..search.retriever import to_card
from ..security import current_user, optional_resume

router = APIRouter(prefix="/api/applications", tags=["tracker"])


def _out(app: Application, resume: Resume | None) -> ApplicationOut:
    return ApplicationOut(
        id=app.id,
        stage=app.stage,
        notes=app.notes,
        created_at=app.created_at,
        updated_at=app.updated_at,
        job=to_card(app.job, resume=resume, stage=app.stage),
    )


@router.get("", response_model=list[ApplicationOut])
def list_applications(
    user: User = Depends(current_user),
    resume: Resume | None = Depends(optional_resume),
    db: Session = Depends(get_db),
) -> list[ApplicationOut]:
    rows = db.scalars(
        select(Application)
        .options(joinedload(Application.job).options(defer(Job.description)))
        .where(Application.user_id == user.id)
        .order_by(Application.updated_at.desc())
    )
    return [_out(row, resume) for row in rows]


@router.put("/{job_id}", response_model=ApplicationOut)
def upsert_application(
    job_id: str,
    body: ApplicationUpsert,
    user: User = Depends(current_user),
    resume: Resume | None = Depends(optional_resume),
    db: Session = Depends(get_db),
) -> ApplicationOut:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(404, "That job is no longer in the index.")
    row = db.scalar(select(Application).where(Application.user_id == user.id, Application.job_id == job_id))
    if row is None:
        row = Application(user_id=user.id, job_id=job_id, stage=body.stage, notes=body.notes or "")
        db.add(row)
    else:
        row.stage = body.stage
        if body.notes is not None:
            row.notes = body.notes
    db.commit()
    db.refresh(row)
    return _out(row, resume)


@router.delete("/{job_id}", status_code=204)
def delete_application(job_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> None:
    row = db.scalar(select(Application).where(Application.user_id == user.id, Application.job_id == job_id))
    if row is not None:
        db.delete(row)
        db.commit()
