import hmac

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..ingest.pipeline import run_ingest
from ..models import IngestRun

router = APIRouter(prefix="/api/admin", tags=["admin"])


def require_admin(x_admin_token: str | None = Header(default=None)) -> None:
    expected = get_settings().admin_token
    if not expected:
        raise HTTPException(404, "Not found")  # admin API is off unless ADMIN_TOKEN is set
    if not x_admin_token or not hmac.compare_digest(x_admin_token, expected):
        raise HTTPException(403, "Invalid admin token.")


@router.post("/ingest", status_code=202, dependencies=[Depends(require_admin)])
def trigger_ingest(background: BackgroundTasks, sources: str | None = None, limit: int | None = None) -> dict:
    """Kick off an ingest run (for a scheduler such as a cron job or GitHub Action)."""
    background.add_task(run_ingest, sources.split(",") if sources else None, limit=limit)
    return {"status": "started"}


@router.get("/ingest-runs", dependencies=[Depends(require_admin)])
def ingest_runs(db: Session = Depends(get_db)) -> list[dict]:
    rows = db.scalars(select(IngestRun).order_by(IngestRun.id.desc()).limit(30))
    return [
        {
            "source": r.source,
            "started_at": r.started_at,
            "finished_at": r.finished_at,
            "fetched": r.fetched,
            "inserted": r.inserted,
            "updated": r.updated,
            "unchanged": r.unchanged,
            "error": r.error,
        }
        for r in rows
    ]
