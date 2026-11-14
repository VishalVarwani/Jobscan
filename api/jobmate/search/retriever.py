"""Hybrid retrieval over the job index.

Four ranked lists are produced inside Postgres and fused with RRF:

  semantic  nearest *passages* (job_chunks, HNSW cosine): finds the posting whose
            requirements section says the thing you asked for
  profile   nearest *whole postings* (jobs.embedding): finds the right kind of role
  keyword   weighted full-text (tsvector: title > company/skills > location > body):
            exact titles, tools and acronyms that embeddings blur
  title     the same full-text query against the title alone: a posting literally
            called what you asked for gets its own vote

Filters are applied inside every list (not after), so a filtered search still returns
a full page. An optional LLM reranker reorders the head of the fused list.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import lru_cache

from sqlalchemy import and_, func, literal_column, or_, select, text
from sqlalchemy.orm import Session, defer

from ..config import get_settings
from ..llm import LLMUnavailable, get_llm
from ..llm.offline import MODEL_NAME as OFFLINE_MODEL
from ..models import Application, Job, JobChunk, Resume
from ..prompts import RERANK, wrap_untrusted
from ..resume.matching import match_job
from ..schemas import JobCard, ParsedQuery, RerankResult, SearchFilters, Signals
from .fusion import reciprocal_rank_fusion

CHUNK_CANDIDATES = 240
LIST_DEPTH = 80
RERANK_DEPTH = 12
WEIGHTS = {"semantic": 1.0, "profile": 0.7, "keyword": 1.0, "title": 0.6}
# The fallback embedder is feature hashing, i.e. lexical: its vector lists add little
# independent evidence over full-text, so fusion leans on full-text when it is active.
# (Chosen on the golden set with `jobmate eval`; re-tune there if you change embedders.)
OFFLINE_WEIGHTS = {"semantic": 0.5, "profile": 0.7, "keyword": 1.5, "title": 0.5}
TSV = literal_column("jobs.tsv")
TITLE_TSV = func.to_tsvector("english", Job.title)


@dataclass
class Retrieved:
    cards: list[JobCard]
    total: int
    retrieval: str
    timings: dict[str, int] = field(default_factory=dict)


# ----------------------------------------------------------------------- filters
def visible() -> list:
    """Postings a user may see: active, and not the synthetic fixtures unless enabled."""
    conds = [Job.is_active.is_(True)]
    if not get_settings().show_sample_jobs:
        conds.append(Job.source != "sample")
    return conds


def filter_conditions(f: SearchFilters) -> list:
    # Naming a source explicitly (the eval harness asks for "sample") overrides the default.
    conds = [Job.is_active.is_(True)] if f.sources else visible()
    if f.workplace:
        conds.append(Job.workplace.in_(f.workplace))
    if f.seniority:
        conds.append(Job.seniority.in_(f.seniority))
    if f.employment_type:
        conds.append(Job.employment_type.in_(f.employment_type))
    if f.sources:
        conds.append(Job.source.in_(f.sources))
    if f.country:
        anywhere = and_(
            Job.workplace == "remote",
            or_(Job.location.ilike("%worldwide%"), Job.location.ilike("%anywhere%")),
        )
        conds.append(or_(Job.country == f.country.upper(), anywhere))
    if f.location:
        conds.append(Job.location.ilike(f"%{_like(f.location)}%"))
    if f.english_only:
        conds.append(Job.lang == "en")
        conds.append(func.coalesce(Job.facts["german_required"].as_boolean(), False).is_(False))
    if f.max_age_days:
        conds.append(Job.posted_at >= datetime.now(UTC) - timedelta(days=f.max_age_days))
    if f.has_salary:
        conds.append(Job.salary_min.is_not(None))
    for skill in f.skills[:8]:
        conds.append(Job.skills.contains([skill]))
    return conds


def _like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")


# --------------------------------------------------------------------- embedding
@lru_cache(maxsize=1024)
def _query_vector(query: str, model: str) -> tuple[float, ...]:
    return tuple(get_llm().embed_one(query))


def query_vector(query: str) -> list[float]:
    return list(_query_vector(query.strip()[:1000], get_llm().embedding_model))


# ----------------------------------------------------------------- ranked lists
def _tune_ann(db: Session) -> None:
    db.execute(text("SET LOCAL hnsw.ef_search = 160"))
    if _iterative_scan_supported(db):
        # pgvector ≥ 0.8: keep scanning the graph until enough rows survive the filters
        db.execute(text("SET LOCAL hnsw.iterative_scan = 'relaxed_order'"))


_ITERATIVE: bool | None = None


def _iterative_scan_supported(db: Session) -> bool:
    global _ITERATIVE
    if _ITERATIVE is None:
        version = db.execute(text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")).scalar()
        try:
            major, minor = (int(p) for p in str(version).split(".")[:2])
            _ITERATIVE = (major, minor) >= (0, 8)
        except ValueError:
            _ITERATIVE = False
    return _ITERATIVE


def semantic_list(db: Session, qvec: list[float], conds: list, model: str) -> tuple[list[str], dict[str, str]]:
    """Nearest passages, collapsed to jobs. Also returns each job's best passage as evidence."""
    distance = JobChunk.embedding.cosine_distance(qvec)
    rows = db.execute(
        select(JobChunk.job_id, JobChunk.heading, JobChunk.text, distance.label("distance"))
        .join(Job, Job.id == JobChunk.job_id)
        .where(JobChunk.embedding_model == model, *conds)
        .order_by(distance)
        .limit(CHUNK_CANDIDATES)
    ).all()
    # Iterative HNSW scans return rows in *relaxed* order: sort exactly before ranking.
    rows.sort(key=lambda row: row.distance)
    ids: list[str] = []
    evidence: dict[str, str] = {}
    for job_id, heading, body, _distance in rows:
        if job_id not in evidence:
            ids.append(job_id)
            evidence[job_id] = _snippet(heading, body)
    return ids[:LIST_DEPTH], evidence


def profile_list(db: Session, qvec: list[float], conds: list, model: str) -> list[str]:
    distance = Job.embedding.cosine_distance(qvec)
    rows = db.execute(
        select(Job.id, distance.label("distance"))
        .where(Job.embedding_model == model, *conds)
        .order_by(distance)
        .limit(LIST_DEPTH)
    ).all()
    return [row.id for row in sorted(rows, key=lambda row: row.distance)]


def keyword_list(db: Session, terms: list[str], conds: list, *, vector=TSV) -> list[str]:
    """Full-text ranking: OR of the terms (each term's own words are ANDed), best cover first.

    Run once over the whole weighted document and once over the title alone: in job search
    a posting literally titled what you asked for deserves its own vote.
    """
    terms = [t.strip() for t in dict.fromkeys(terms) if t and t.strip()][:10]
    if not terms:
        return []
    tsquery = func.plainto_tsquery("english", terms[0])
    for term in terms[1:]:
        tsquery = tsquery.op("||")(func.plainto_tsquery("english", term))
    rank = func.ts_rank_cd(vector, tsquery, 32)
    return list(
        db.scalars(
            select(Job.id)
            .where(vector.op("@@")(tsquery), *conds)
            .order_by(rank.desc(), Job.posted_at.desc().nullslast())
            .limit(LIST_DEPTH)
        )
    )


def _snippet(heading: str, body: str, limit: int = 260) -> str:
    body = " ".join(body.replace("\n- ", " • ").split())
    if len(body) > limit:
        body = body[:limit].rsplit(" ", 1)[0] + "…"
    return f"{heading}: {body}" if heading else body


# ------------------------------------------------------------------------ cards
def to_card(job: Job, *, resume: Resume | None = None, stage: str | None = None) -> JobCard:
    facts = job.facts or {}
    return JobCard(
        id=job.id,
        title=job.title,
        company=job.company,
        company_logo=job.company_logo,
        location=job.location,
        country=job.country,
        workplace=job.workplace,
        employment_type=job.employment_type,
        seniority=job.seniority,
        lang=job.lang,
        salary_min=job.salary_min,
        salary_max=job.salary_max,
        salary_currency=job.salary_currency,
        skills=(job.skills or [])[:14],
        summary=job.summary,
        source=job.source,
        url=job.url,
        posted_at=job.posted_at,
        german_required=bool(facts.get("german_required")),
        visa_sponsorship=facts.get("visa_sponsorship") or "unknown",
        match=match_job(resume, job),
        stage=stage,
    )


def stages_for(db: Session, user_id: str | None, job_ids: list[str]) -> dict[str, str]:
    if not user_id or not job_ids:
        return {}
    rows = db.execute(
        select(Application.job_id, Application.stage).where(
            Application.user_id == user_id, Application.job_id.in_(job_ids)
        )
    ).all()
    return dict(rows)


def load_jobs(db: Session, ids: list[str], *, with_description: bool = False) -> dict[str, Job]:
    if not ids:
        return {}
    stmt = select(Job).where(Job.id.in_(ids))
    if not with_description:
        stmt = stmt.options(defer(Job.description))
    return {job.id: job for job in db.scalars(stmt)}


# ----------------------------------------------------------------------- search
def search(
    db: Session,
    *,
    query: str,
    parsed: ParsedQuery | None,
    filters: SearchFilters,
    limit: int = 20,
    offset: int = 0,
    sort: str = "relevance",
    rerank: bool = False,
    resume: Resume | None = None,
    user_id: str | None = None,
    lists: tuple[str, ...] = ("semantic", "profile", "keyword", "title"),
) -> Retrieved:
    started = time.perf_counter()
    conds = filter_conditions(filters)
    timings: dict[str, int] = {}

    if not query.strip():
        return _browse(db, conds, limit, offset, sort, resume, user_id)

    llm = get_llm()
    model = llm.embedding_model
    semantic_query = parsed.semantic_query if parsed else query
    rankings: dict[str, list[str]] = {}
    evidence: dict[str, str] = {}

    if {"semantic", "profile"} & set(lists):
        qvec = query_vector(semantic_query)
        timings["embed"] = _ms(started)
        _tune_ann(db)
        if "semantic" in lists:
            rankings["semantic"], evidence = semantic_list(db, qvec, conds, model)
        if "profile" in lists:
            rankings["profile"] = profile_list(db, qvec, conds, model)
        timings["vector"] = _ms(started)
    if "keyword" in lists:
        terms = ([*parsed.keywords, *parsed.skills] if parsed else []) or [query]
        rankings["keyword"] = keyword_list(db, terms, conds)
        # Title vote: only multi-word terms ("data engineer"), which must all appear in the
        # title. Single words like "engineer" would hand a vote to half the index.
        phrases = [t for t in terms if len(t.split()) > 1]
        if "title" in lists and phrases:
            rankings["title"] = keyword_list(db, phrases, conds, vector=TITLE_TSV)
        timings["keyword"] = _ms(started)

    weights = OFFLINE_WEIGHTS if model == OFFLINE_MODEL else WEIGHTS
    fused = reciprocal_rank_fusion(rankings, weights=weights)
    jobs = load_jobs(db, [doc_id for doc_id, _, _ in fused])

    # Collapse the same role syndicated on several boards (keep the best-ranked copy).
    ranked: list[tuple[Job, float, dict[str, int]]] = []
    elsewhere: dict[str, list[str]] = {}
    for doc_id, score, ranks in fused:
        job = jobs.get(doc_id)
        if job is None:
            continue
        if job.dedupe_key in elsewhere:
            if job.location and job.location not in elsewhere[job.dedupe_key]:
                elsewhere[job.dedupe_key].append(job.location)
            continue
        elsewhere[job.dedupe_key] = []
        ranked.append((job, score, ranks))

    cards: list[JobCard] = []
    for job, score, ranks in ranked:
        card = to_card(job, resume=resume)
        card.other_locations = [loc for loc in elsewhere[job.dedupe_key] if loc != job.location][:4]
        card.evidence = evidence.get(job.id)
        card.signals = Signals(
            semantic_rank=ranks.get("semantic"),
            profile_rank=ranks.get("profile"),
            keyword_rank=ranks.get("keyword"),
            title_rank=ranks.get("title"),
            fused_score=round(score, 5),
        )
        cards.append(card)

    if sort == "match" and resume is not None:
        cards.sort(key=lambda c: -(c.match.score if c.match else -1))
    elif sort == "recent":
        cards.sort(key=lambda c: c.posted_at or datetime.min.replace(tzinfo=UTC), reverse=True)
    elif rerank and offset == 0:
        cards = llm_rerank(query, cards)
        timings["rerank"] = _ms(started)

    total = len(cards)
    page = cards[offset : offset + limit]
    stages = stages_for(db, user_id, [c.id for c in page])
    for card in page:
        card.stage = stages.get(card.id)
    timings["total"] = _ms(started)
    return Retrieved(cards=page, total=total, retrieval="hybrid", timings=timings)


def _browse(db, conds, limit, offset, sort, resume, user_id) -> Retrieved:
    """No query text: newest postings that pass the filters."""
    total = db.scalar(select(func.count()).select_from(Job).where(*conds)) or 0
    jobs = list(
        db.scalars(
            select(Job)
            .options(defer(Job.description))
            .where(*conds)
            .order_by(Job.posted_at.desc().nullslast(), Job.id)
            .limit(limit)
            .offset(offset)
        )
    )
    stages = stages_for(db, user_id, [j.id for j in jobs])
    cards = [to_card(j, resume=resume, stage=stages.get(j.id)) for j in jobs]
    if sort == "match" and resume is not None:
        cards.sort(key=lambda c: -(c.match.score if c.match else -1))
    return Retrieved(cards=cards, total=total, retrieval="browse")


def llm_rerank(query: str, cards: list[JobCard]) -> list[JobCard]:
    """Listwise LLM rerank of the head of the list. Fails open to the fused order."""
    llm = get_llm()
    head, tail = cards[:RERANK_DEPTH], cards[RERANK_DEPTH:]
    if not llm.enabled or len(head) < 3:
        return cards
    listing = "\n\n".join(
        f"id: {c.id}\ntitle: {c.title}\ncompany: {c.company}\nlocation: {c.location} ({c.workplace})\n"
        f"seniority: {c.seniority}\nskills: {', '.join(c.skills[:10])}\nsummary: {c.summary}\n"
        f"passage: {c.evidence or ''}"
        for c in head
    )
    try:
        result = llm.parse(
            RerankResult,
            kind="rerank",
            instructions=RERANK,
            user=f"Search request: {query}\n\n{wrap_untrusted('jobs', listing)}",
        )
    except LLMUnavailable:
        return cards
    by_id = {c.id: c for c in head}
    ordered: list[JobCard] = []
    for item in result.ranking:
        card = by_id.pop(item.id, None)
        if card is not None:
            card.reason = item.reason.strip()[:300] or None
            if card.signals:
                card.signals.reranked = True
            ordered.append(card)
    return ordered + list(by_id.values()) + tail  # anything the model dropped keeps its place after


def similar_jobs(db: Session, job: Job, *, limit: int = 5, resume: Resume | None = None) -> list[JobCard]:
    if job.embedding is None:
        return []
    distance = Job.embedding.cosine_distance(job.embedding)
    rows = db.scalars(
        select(Job)
        .options(defer(Job.description))
        .where(
            Job.id != job.id,
            Job.dedupe_key != job.dedupe_key,
            Job.embedding_model == job.embedding_model,
            *visible(),
        )
        .order_by(distance)
        .limit(limit)
    )
    return [to_card(j, resume=resume) for j in rows]


def _ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)
