"""Thin wrapper around the OpenAI Responses + Embeddings APIs.

Everything model-related goes through here so that:
  * every call is timed and its token usage recorded (`llm_calls` table),
  * structured outputs are validated against Pydantic schemas,
  * callers get one exception type (`LLMUnavailable`) to fall back on,
  * the app degrades to the offline embedder when no key is configured.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Iterator
from functools import lru_cache
from typing import Any, TypeVar

from pydantic import BaseModel

from ..config import Settings, get_settings
from . import offline

log = logging.getLogger("jobmate.llm")
T = TypeVar("T", bound=BaseModel)

EMBED_BATCH = 96
EMBED_MAX_CHARS = 24000  # ~6k tokens, safely under the 8,192-token embedding limit


class LLMUnavailable(RuntimeError):
    """No key configured, or the provider call failed. Callers fall back to rules."""


class LLM:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._client = None
        if settings.ai_enabled:
            from openai import OpenAI

            self._client = OpenAI(
                api_key=settings.openai_api_key,
                base_url=settings.openai_base_url,
                timeout=settings.llm_timeout_s,
                max_retries=2,
            )

    # ------------------------------------------------------------------ state
    @property
    def enabled(self) -> bool:
        return self._client is not None

    @property
    def embedding_model(self) -> str:
        return self.settings.active_embedding_model

    def _reasoning(self) -> dict[str, str] | None:
        effort = self.settings.reasoning_effort
        return {"effort": effort} if effort else None

    # ------------------------------------------------------------- embeddings
    def embed(self, texts: list[str], *, kind: str = "embed") -> list[list[float]]:
        if not texts:
            return []
        if not self.enabled:
            return offline.embed_many(texts, self.settings.embedding_dim)

        vectors: list[list[float]] = []
        for start in range(0, len(texts), EMBED_BATCH):
            batch = [(t or " ")[:EMBED_MAX_CHARS] for t in texts[start : start + EMBED_BATCH]]
            started = time.perf_counter()
            try:
                response = self._client.embeddings.create(  # type: ignore[union-attr]
                    model=self.settings.embedding_model,
                    input=batch,
                    dimensions=self.settings.embedding_dim,
                )
            except Exception as exc:
                self._record(kind, self.settings.embedding_model, started, ok=False)
                raise LLMUnavailable(f"embedding call failed: {exc}") from exc
            vectors.extend(item.embedding for item in sorted(response.data, key=lambda d: d.index))
            self._record(
                kind,
                self.settings.embedding_model,
                started,
                input_tokens=getattr(response.usage, "prompt_tokens", 0),
            )
        return vectors

    def embed_one(self, text: str, *, kind: str = "embed_query") -> list[float]:
        return self.embed([text], kind=kind)[0]

    # ------------------------------------------------------ structured output
    def parse(
        self,
        schema: type[T],
        *,
        kind: str,
        instructions: str,
        user: str,
        fast: bool = True,
    ) -> T:
        """One structured-output call: the model must return an instance of `schema`."""
        if not self.enabled:
            raise LLMUnavailable("no OpenAI key configured")
        model = self.settings.fast_model if fast else self.settings.chat_model
        started = time.perf_counter()
        try:
            response = self._client.responses.parse(  # type: ignore[union-attr]
                model=model,
                instructions=instructions,
                input=[{"role": "user", "content": user}],
                text_format=schema,
                **self._extra(),
            )
        except Exception as exc:
            self._record(kind, model, started, ok=False)
            raise LLMUnavailable(f"{kind} failed: {exc}") from exc
        self._record_usage(kind, model, started, response)
        parsed = response.output_parsed
        if parsed is None:  # refusal or truncated output
            raise LLMUnavailable(f"{kind}: model returned no parsable output")
        return parsed

    # ------------------------------------------------------------ plain text
    def stream_text(self, *, kind: str, instructions: str, user: str, fast: bool = False) -> Iterator[str]:
        if not self.enabled:
            raise LLMUnavailable("no OpenAI key configured")
        model = self.settings.fast_model if fast else self.settings.chat_model
        started = time.perf_counter()
        try:
            stream = self._client.responses.create(  # type: ignore[union-attr]
                model=model,
                instructions=instructions,
                input=[{"role": "user", "content": user}],
                stream=True,
                **self._extra(),
            )
            for event in stream:
                if event.type == "response.output_text.delta":
                    yield event.delta
                elif event.type == "response.completed":
                    self._record_usage(kind, model, started, event.response)
                elif event.type in ("response.failed", "error"):
                    raise RuntimeError(getattr(event, "message", "response failed"))
        except LLMUnavailable:
            raise
        except Exception as exc:
            self._record(kind, model, started, ok=False)
            raise LLMUnavailable(f"{kind} failed: {exc}") from exc

    # --------------------------------------------------------- agent plumbing
    def responses_stream(self, *, kind: str, **kwargs: Any):
        """Raw streaming Responses call for the tool-calling agent loop."""
        if not self.enabled:
            raise LLMUnavailable("no OpenAI key configured")
        kwargs.setdefault("model", self.settings.chat_model)
        try:
            return self._client.responses.create(stream=True, **self._extra(), **kwargs)  # type: ignore[union-attr]
        except Exception as exc:
            raise LLMUnavailable(f"{kind} failed: {exc}") from exc

    def record_response(self, kind: str, model: str, started: float, response: Any) -> None:
        self._record_usage(kind, model, started, response)

    # --------------------------------------------------------------- internal
    def _extra(self) -> dict[str, Any]:
        reasoning = self._reasoning()
        return {"reasoning": reasoning} if reasoning else {}

    def _record_usage(self, kind: str, model: str, started: float, response: Any) -> None:
        usage = getattr(response, "usage", None)
        self._record(
            kind,
            model,
            started,
            input_tokens=getattr(usage, "input_tokens", 0) or 0,
            output_tokens=getattr(usage, "output_tokens", 0) or 0,
        )

    def _record(
        self,
        kind: str,
        model: str,
        started: float,
        *,
        input_tokens: int = 0,
        output_tokens: int = 0,
        ok: bool = True,
    ) -> None:
        latency_ms = int((time.perf_counter() - started) * 1000)
        try:  # telemetry must never break a request
            from ..db import session_scope
            from ..models import LLMCall

            with session_scope() as db:
                db.add(
                    LLMCall(
                        kind=kind,
                        model=model,
                        input_tokens=input_tokens,
                        output_tokens=output_tokens,
                        latency_ms=latency_ms,
                        ok=ok,
                    )
                )
        except Exception:  # pragma: no cover
            log.debug("could not record llm call", exc_info=True)


@lru_cache
def get_llm() -> LLM:
    return LLM(get_settings())
