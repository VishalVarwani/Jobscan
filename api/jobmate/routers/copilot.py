from collections.abc import Iterator

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from ..copilot.agent import run_turn
from ..db import SessionLocal
from ..llm import get_llm
from ..models import Resume, User
from ..schemas import ChatRequest
from ..security import limit_ai, optional_user
from .jobs import sse

router = APIRouter(prefix="/api/copilot", tags=["copilot"])


@router.post("/chat", dependencies=[Depends(limit_ai)])
def chat(body: ChatRequest, user: User | None = Depends(optional_user)) -> StreamingResponse:
    """One copilot turn, streamed as server-sent events (see copilot/agent.py for the event types)."""
    user_id = user.id if user else None

    def events() -> Iterator[dict]:
        with SessionLocal() as db:
            me = db.get(User, user_id) if user_id else None
            resume = db.scalar(select(Resume).where(Resume.user_id == user_id)) if user_id else None
            yield from run_turn(db, get_llm(), body.messages, me, resume)

    return sse(events())
