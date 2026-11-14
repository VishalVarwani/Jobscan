from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_JWT_SECRET = "dev-only-secret-change-me-before-deploying"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    # --- storage -----------------------------------------------------------
    database_url: str = "postgresql+psycopg://jobmate:jobmate@localhost:5433/jobmate"

    # --- OpenAI ------------------------------------------------------------
    # Without a key the app runs in "offline" mode: a local hashing embedder and
    # rule-based extractors stand in for the models so everything stays usable.
    openai_api_key: str | None = None
    openai_base_url: str | None = None
    chat_model: str = "gpt-6.1-terra"  # copilot, cover letters, fit reports
    fast_model: str = "gpt-6-luna"  # query understanding, enrichment, reranking
    embedding_model: str = "text-embedding-3-small"
    embedding_dim: int = 1536
    reasoning_effort: str = "low"
    llm_enrich_on_ingest: bool = False  # LLM-enrich every posting at ingest time
    llm_timeout_s: float = 60.0

    # --- auth --------------------------------------------------------------
    jwt_secret: str = DEV_JWT_SECRET
    jwt_ttl_hours: int = 24 * 7
    cookie_secure: bool = False
    cookie_samesite: str = "lax"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    admin_token: str | None = None

    # --- ingestion ---------------------------------------------------------
    sources: str = "arbeitnow,remotive,jobicy,greenhouse,lever"
    greenhouse_boards: str = "stripe,datadog,gitlab,cloudflare,databricks,celonis,n26,hellofresh,contentful"
    lever_boards: str = "spotify,palantir,binance"
    adzuna_app_id: str | None = None
    adzuna_app_key: str | None = None
    adzuna_country: str = "de"
    ingest_limit_per_source: int = 300
    # The bundled synthetic postings back the tests and evals. They stay out of search
    # unless you ask for them (handy for a network-free demo).
    show_sample_jobs: bool = False
    http_user_agent: str = "JobMate/2.0 (job search copilot; contact via repository)"

    # --- limits ------------------------------------------------------------
    max_resume_bytes: int = 4 * 1024 * 1024
    rate_limit_search_per_min: int = 30
    rate_limit_ai_per_min: int = 12

    environment: str = Field(default="development")

    @property
    def ai_enabled(self) -> bool:
        return bool(self.openai_api_key)

    @property
    def active_embedding_model(self) -> str:
        return self.embedding_model if self.ai_enabled else "local-hash-v1"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    def csv(self, value: str) -> list[str]:
        return [v.strip() for v in value.split(",") if v.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
