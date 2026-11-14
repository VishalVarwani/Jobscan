"""The copilot: a streaming tool-calling agent over the job index (agentic RAG).

One turn = a loop of Responses API calls. The model decides which tools to call (often
several searches with different phrasings), we execute them against Postgres, feed the
results back, and stream the final grounded answer token by token. Every job the model
saw is sent to the UI so `[job:ID]` citations resolve to real, clickable postings.

Yields plain dict events; the router serialises them as server-sent events:
  {"type": "tool", "id", "name", "args", "status": "running" | "done", "summary"?}
  {"type": "job", "job": JobCard}
  {"type": "delta", "text"}
  {"type": "done", "mode": model-name | "offline"}
  {"type": "error", "message"}
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Iterator

from sqlalchemy.orm import Session

from ..llm import LLM, LLMUnavailable
from ..models import Resume, User
from ..prompts import COPILOT, wrap_untrusted
from ..schemas import ChatMessage, SearchFilters
from ..search import retriever
from ..search.understand import merge_filters, rule_parse
from .tools import HANDLERS, TOOLS, ToolContext, describe

log = logging.getLogger("jobmate.copilot")
MAX_STEPS = 5
HISTORY = 16


def run_turn(
    db: Session, llm: LLM, messages: list[ChatMessage], user: User | None, resume: Resume | None
) -> Iterator[dict]:
    if not llm.enabled:
        yield from _offline_turn(db, messages, user, resume)
        return

    ctx = ToolContext(db, llm, user, resume)
    who = f"The user is signed in as {user.name or 'a registered user'}." if user else "The user is not signed in."
    has_resume = (
        "They have a résumé on file (use get_profile)." if resume else "They have NOT uploaded a résumé."
    )
    instructions = f"{COPILOT}\n\nSession: {who} {has_resume}"
    input_items: list[dict] = [{"role": m.role, "content": m.content} for m in messages[-HISTORY:]]
    previous_id: str | None = None
    model = llm.settings.chat_model

    try:
        for step in range(MAX_STEPS):
            started = time.perf_counter()
            kwargs: dict = {"instructions": instructions, "input": input_items, "tools": TOOLS}
            if previous_id:
                kwargs["previous_response_id"] = previous_id
            if step == MAX_STEPS - 1:
                kwargs["tool_choice"] = "none"  # out of budget: answer with what we have

            calls = []
            final = None
            for event in llm.responses_stream(kind="copilot", **kwargs):
                kind = event.type
                if kind == "response.output_text.delta":
                    yield {"type": "delta", "text": event.delta}
                elif kind == "response.output_item.done" and event.item.type == "function_call":
                    calls.append(event.item)
                elif kind == "response.completed":
                    final = event.response
                elif kind in ("response.failed", "response.incomplete", "error"):
                    raise LLMUnavailable(f"model stream ended with {kind}")
            if final is not None:
                llm.record_response("copilot", model, started, final)
            if not calls or final is None:
                break

            previous_id = final.id
            input_items = []
            for call in calls:
                try:
                    args = json.loads(call.arguments or "{}")
                except json.JSONDecodeError:
                    args = {}
                yield {"type": "tool", "id": call.call_id, "name": call.name, "args": args, "status": "running"}
                handler = HANDLERS.get(call.name)
                try:
                    result, cards = handler(ctx, args) if handler else ({"error": "unknown tool"}, [])
                except Exception:  # a broken tool should not kill the turn
                    log.exception("tool %s failed", call.name)
                    db.rollback()
                    result, cards = {"error": "The tool failed. Try a different approach."}, []
                for card in cards:
                    yield {"type": "job", "job": card.model_dump(mode="json")}
                yield {
                    "type": "tool",
                    "id": call.call_id,
                    "name": call.name,
                    "args": args,
                    "status": "done",
                    "summary": describe(call.name, args, result),
                }
                input_items.append(
                    {
                        "type": "function_call_output",
                        "call_id": call.call_id,
                        "output": wrap_untrusted("tool_result", json.dumps(result, ensure_ascii=False, default=str)),
                    }
                )
        yield {"type": "done", "mode": model}
    except LLMUnavailable as exc:
        log.warning("copilot turn failed: %s", exc)
        yield {"type": "error", "message": "The AI service is unavailable right now. Please try again."}


def _offline_turn(
    db: Session, messages: list[ChatMessage], user: User | None, resume: Resume | None
) -> Iterator[dict]:
    """No key configured: retrieval-only answer so the chat still demonstrates grounding."""
    question = next((m.content for m in reversed(messages) if m.role == "user"), "")
    parsed = rule_parse(question)
    args = {"query": question}
    yield {"type": "tool", "id": "offline-1", "name": "search_jobs", "args": args, "status": "running"}
    found = retriever.search(
        db,
        query=question,
        parsed=parsed,
        filters=merge_filters(parsed, SearchFilters()),
        limit=5,
        resume=resume,
        user_id=user.id if user else None,
    )
    for card in found.cards:
        yield {"type": "job", "job": card.model_dump(mode="json")}
    yield {
        "type": "tool",
        "id": "offline-1",
        "name": "search_jobs",
        "args": args,
        "status": "done",
        "summary": f"{len(found.cards)} of {found.total} candidates",
    }

    if found.cards:
        lines = ["**Offline mode** (no OpenAI key): here are the closest postings from hybrid search.\n"]
        for card in found.cards:
            match = f" · {card.match.score}% match" if card.match else ""
            lines.append(f"- **{card.title}** at {card.company}, {card.location or card.workplace}{match} [job:{card.id}]")
        lines.append("\nAdd `OPENAI_API_KEY` to get reasoning, comparisons and tailored advice on top of retrieval.")
    else:
        lines = ["**Offline mode** (no OpenAI key): nothing in the index matched that. Try a broader search."]
    text = "\n".join(lines)
    for start in range(0, len(text), 28):
        yield {"type": "delta", "text": text[start : start + 28]}
    yield {"type": "done", "mode": "offline"}
