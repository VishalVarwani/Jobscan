"""Ingestion pipeline: fetch → normalise → upsert → chunk → embed (→ LLM-enrich).

Idempotent by construction: job ids are deterministic and a content hash decides whether
a posting needs re-chunking and re-embedding, so re-running costs (almost) nothing.
"""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass
from datetime import UTC, datetime

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from ..config import Settings, get_settings
from ..db import session_scope
from ..llm import LLM, LLMUnavailable, get_llm
from ..models import IngestRun, Job, JobChunk
from ..textutil import chunk_text, html_to_text
from .connectors import REGISTRY
from .enrich import enrich_pending
from .normalize import chunk_document, find_boilerplate, job_document, normalize

log = logging.getLogger("jobmate.ingest")


@dataclass
class SourceResult:
    source: str
    fetched: int = 0
    inserted: int = 0
    updated: int = 0
    unchanged: int = 0
    error: str | None = None


def upsert_job(db: Session, fields: dict) -> str:
    """Insert or update one job. Returns 'inserted' | 'updated' | 'unchanged'."""
    existing = db.get(Job, fields["id"])
    now = datetime.now(UTC)
    if existing is None:
        job = Job(**fields, fetched_at=now)
        db.add(job)
        _replace_chunks(db, job)
        return "inserted"
    existing.fetched_at = now
    existing.is_active = True
    if existing.content_hash == fields["content_hash"]:
        return "unchanged"
    # Content changed: rule-based fields replace everything (enriched_by goes back to
    # "rules", so the next enrichment pass picks the posting up again) and vectors reset.
    for key, value in fields.items():
        setattr(existing, key, value)
    existing.embedding = None
    existing.embedding_model = None
    _replace_chunks(db, existing)
    return "updated"


def _replace_chunks(db: Session, job: Job) -> None:
    db.execute(delete(JobChunk).where(JobChunk.job_id == job.id))
    for ordinal, chunk in enumerate(chunk_text(job.body or job.description)[:40]):
        db.add(JobChunk(job_id=job.id, ordinal=ordinal, heading=chunk.heading[:200], text=chunk.text))


def embed_pending(db: Session, llm: LLM, *, batch: int = 256) -> int:
    """Embed every job and chunk that has no vector from the active embedding model.

    Also the migration path between models: switch `EMBEDDING_MODEL` (or add an OpenAI
    key to an offline index) and run `jobmate embed` to re-embed everything in place.
    """
    model = llm.embedding_model
    total = 0
    while True:
        jobs = list(
            db.scalars(
                select(Job)
                .where(or_(Job.embedding_model.is_(None), Job.embedding_model != model))
                .limit(batch)
            )
        )
        if not jobs:
            break
        vectors = llm.embed([job_document(j) for j in jobs], kind="embed_jobs")
        for job, vector in zip(jobs, vectors, strict=True):
            job.embedding, job.embedding_model = vector, model
        db.commit()
        total += len(jobs)

    while True:
        rows = db.execute(
            select(JobChunk, Job)
            .join(Job, Job.id == JobChunk.job_id)
            .where(or_(JobChunk.embedding_model.is_(None), JobChunk.embedding_model != model))
            .limit(batch)
        ).all()
        if not rows:
            break
        vectors = llm.embed(
            [chunk_document(job, chunk.heading, chunk.text) for chunk, job in rows], kind="embed_chunks"
        )
        for (chunk, _job), vector in zip(rows, vectors, strict=True):
            chunk.embedding, chunk.embedding_model = vector, model
        db.commit()
        total += len(rows)
    return total


def ingest_source(name: str, *, limit: int, settings: Settings) -> SourceResult:
    result = SourceResult(source=name)
    connector_cls = REGISTRY.get(name)
    if connector_cls is None:
        result.error = f"unknown source '{name}'"
        return result

    with session_scope() as db:
        run = IngestRun(source=name)
        db.add(run)
        db.flush()
        run_id = run.id

    try:
        with session_scope() as db:
            # Materialise the batch first: boilerplate is detected per employer across it.
            batch = [
                (raw, html_to_text(raw.description_html))
                for raw in connector_cls(settings).fetch(limit)
                if raw.title and raw.url
            ]
            by_company: dict[str, list[str]] = {}
            for raw, description in batch:
                by_company.setdefault(raw.company.strip().lower(), []).append(description)
            boilerplate = {company: find_boilerplate(texts) for company, texts in by_company.items()}

            seen: set[str] = set()
            for raw, description in batch:
                fields = normalize(
                    raw, description=description, boilerplate=boilerplate[raw.company.strip().lower()]
                )
                if fields["id"] in seen or len(fields["description"]) < 40:
                    continue
                seen.add(fields["id"])
                result.fetched += 1
                outcome = upsert_job(db, fields)
                setattr(result, outcome, getattr(result, outcome) + 1)
                if result.fetched % 100 == 0:
                    db.flush()
    except Exception as exc:  # one bad source must not sink the run
        log.exception("ingest of %s failed", name)
        result.error = f"{type(exc).__name__}: {exc}"[:500]

    with session_scope() as db:
        run = db.get(IngestRun, run_id)
        if run is not None:
            run.finished_at = datetime.now(UTC)
            run.fetched, run.inserted = result.fetched, result.inserted
            run.updated, run.unchanged, run.error = result.updated, result.unchanged, result.error
    return result


def run_ingest(
    sources: list[str] | None = None,
    *,
    limit: int | None = None,
    enrich: bool | None = None,
) -> dict:
    settings = get_settings()
    llm = get_llm()
    sources = sources or settings.csv(settings.sources)
    limit = limit or settings.ingest_limit_per_source
    results = [ingest_source(name, limit=limit, settings=settings) for name in sources]

    # Enrich first: LLM-extracted skills and summaries feed the job-level embedding.
    enriched = 0
    if settings.llm_enrich_on_ingest if enrich is None else enrich:
        with session_scope() as db:
            enriched = enrich_pending(db, llm, limit=2000)

    embedded, embed_error = 0, None
    try:
        with session_scope() as db:
            embedded = embed_pending(db, llm)
    except LLMUnavailable as exc:
        embed_error = str(exc)
        log.error("embedding failed, run `jobmate embed` to retry: %s", exc)

    summary = {
        "sources": [asdict(r) for r in results],
        "embedded": embedded,
        "embedding_model": llm.embedding_model,
        "embed_error": embed_error,
        "llm_enriched": enriched,
    }
    log.info("ingest finished: %s", summary)
    return summary
