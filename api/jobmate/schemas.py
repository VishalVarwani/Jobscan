"""Request / response models shared by routers, the copilot tools and the frontend."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field

Workplace = Literal["remote", "hybrid", "onsite"]
Seniority = Literal["intern", "junior", "mid", "senior", "lead"]
Employment = Literal["full_time", "part_time", "contract", "internship", "working_student"]
Stage = Literal["saved", "applied", "interview", "offer", "rejected"]
STAGES: tuple[str, ...] = ("saved", "applied", "interview", "offer", "rejected")


# ----------------------------------------------------------------------- search
class ParsedQuery(BaseModel):
    """What the query-understanding model extracts from free text (also a strict JSON schema)."""

    semantic_query: str = Field(description="Clean restatement of the wanted role, with close synonyms.")
    keywords: list[str] = Field(description="2-6 literal terms good postings should contain.")
    skills: list[str] = Field(description="Tools/technologies explicitly mentioned by the user.")
    location: str | None = Field(description="City or region the user named, else null.")
    country: str | None = Field(description="ISO-3166 alpha-2 country code, else null.")
    workplace: Workplace | None
    seniority: Seniority | None
    employment_type: Employment | None
    english_only: bool | None = Field(description="True if the user wants roles that do not need German.")
    max_age_days: int | None


class SearchFilters(BaseModel):
    """Explicit filters from the UI. Anything set here overrides the parsed query."""

    workplace: list[Workplace] = []
    seniority: list[Seniority] = []
    employment_type: list[Employment] = []
    sources: list[str] = []
    skills: list[str] = []
    country: str | None = None
    location: str | None = None
    english_only: bool | None = None
    max_age_days: int | None = None
    has_salary: bool | None = None


class SearchRequest(BaseModel):
    query: str = Field(default="", max_length=400)
    filters: SearchFilters = SearchFilters()
    limit: int = Field(default=20, ge=1, le=50)
    offset: int = Field(default=0, ge=0, le=500)
    sort: Literal["relevance", "match", "recent"] = "relevance"
    rerank: bool = False
    understand: bool = True  # set false to skip query understanding (filters only)
    # Inferred filters the user dismissed (e.g. ["location"]): do not re-apply them.
    ignore_inferred: list[str] = Field(default=[], max_length=10)


class Signals(BaseModel):
    """Why a result ranked where it did: shown in the UI's 'ranking' popover."""

    semantic_rank: int | None = None
    profile_rank: int | None = None
    keyword_rank: int | None = None
    title_rank: int | None = None
    fused_score: float = 0.0
    reranked: bool = False


class MatchInfo(BaseModel):
    score: int
    similarity: float
    matched_skills: list[str] = []
    missing_skills: list[str] = []


class JobCard(BaseModel):
    id: str
    title: str
    company: str
    company_logo: str | None = None
    location: str
    country: str | None = None
    workplace: str
    employment_type: str
    seniority: str
    lang: str
    salary_min: float | None = None
    salary_max: float | None = None
    salary_currency: str | None = None
    skills: list[str] = []
    summary: str = ""
    source: str
    url: str
    posted_at: datetime | None = None
    german_required: bool = False
    visa_sponsorship: str = "unknown"
    evidence: str | None = None
    reason: str | None = None
    match: MatchInfo | None = None
    signals: Signals | None = None
    stage: str | None = None  # the user's tracker stage for this job, if any
    other_locations: list[str] = []  # same role, other cities/boards (collapsed duplicates)


class JobDetail(JobCard):
    description: str = ""
    tags: list[str] = []
    facts: dict = {}
    enriched_by: str = "rules"
    similar: list[JobCard] = []


class SearchResponse(BaseModel):
    query: str
    parsed: ParsedQuery | None
    applied_filters: SearchFilters
    understood_by: str  # model name or "rules"
    retrieval: str  # "hybrid" | "browse"
    relaxed: bool = False  # inferred filters matched nothing, so they were dropped
    embedding_model: str
    total: int
    took_ms: int
    results: list[JobCard]


# ------------------------------------------------------------------------- auth
class SignupRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    name: str = Field(default="", max_length=120)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class UserOut(BaseModel):
    id: str
    email: str
    name: str
    has_resume: bool = False


# ----------------------------------------------------------------------- résumé
class Role(BaseModel):
    title: str
    company: str
    period: str | None = Field(description="e.g. '2022 – present'")
    highlights: list[str] = Field(description="Up to 3 concrete achievements.")


class Education(BaseModel):
    degree: str
    school: str
    year: str | None


class CandidateProfile(BaseModel):
    full_name: str | None
    headline: str = Field(description="One line, e.g. 'Data Engineer · 4 yrs · Spark, Airflow, AWS'.")
    summary: str
    years_experience: float | None
    skills: list[str]
    roles: list[Role]
    education: list[Education]
    languages: list[str] = Field(description="Human languages with level if stated.")
    suggested_queries: list[str]


class ResumeOut(BaseModel):
    id: str
    filename: str
    profile: CandidateProfile
    profiled_by: str
    created_at: datetime
    chars: int


# -------------------------------------------------------------------- AI output
class Strength(BaseModel):
    point: str
    evidence: str = Field(description="The résumé fact that supports it.")


class Gap(BaseModel):
    requirement: str
    severity: Literal["blocker", "significant", "minor"]
    mitigation: str


class FitReport(BaseModel):
    score: int = Field(description="0-100")  # range enforced in code: keeps the JSON schema strict-mode safe
    verdict: Literal["strong", "good", "stretch", "weak"]
    summary: str
    strengths: list[Strength]
    gaps: list[Gap]
    keywords_to_add: list[str]
    talking_points: list[str]


class FitOut(BaseModel):
    report: FitReport
    model: str
    cached: bool


class InterviewQuestion(BaseModel):
    question: str
    category: Literal["technical", "behavioural", "role", "company"]
    why_asked: str
    your_angle: str


class InterviewPrep(BaseModel):
    questions: list[InterviewQuestion]


class RerankItem(BaseModel):
    id: str
    reason: str


class RerankResult(BaseModel):
    ranking: list[RerankItem]


# ---------------------------------------------------------------------- tracker
class ApplicationUpsert(BaseModel):
    stage: Stage = "saved"
    notes: str | None = Field(default=None, max_length=4000)


class ApplicationOut(BaseModel):
    id: str
    stage: str
    notes: str
    created_at: datetime
    updated_at: datetime
    job: JobCard


# ---------------------------------------------------------------------- copilot
class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=8000)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=30)
