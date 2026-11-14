from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings


class Base(DeclarativeBase):
    pass


_settings = get_settings()
engine = create_engine(_settings.database_url, pool_pre_ping=True, pool_size=10, max_overflow=10)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """FastAPI dependency."""
    with SessionLocal() as session:
        yield session


@contextmanager
def session_scope() -> Iterator[Session]:
    """Commit-or-rollback scope for scripts and background work."""
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


# Things `create_all` cannot express: the extension, a generated full-text column
# and the ANN / GIN indexes that make hybrid retrieval fast.
_POST_DDL = [
    """
    ALTER TABLE jobs ADD COLUMN IF NOT EXISTS tsv tsvector GENERATED ALWAYS AS (
        setweight(to_tsvector('english', coalesce(title, '')), 'A') ||
        setweight(to_tsvector('english', coalesce(company, '')), 'B') ||
        setweight(to_tsvector('english', coalesce(skills_text, '')), 'B') ||
        setweight(to_tsvector('english', coalesce(location, '')), 'C') ||
        setweight(to_tsvector('english', left(coalesce(body, ''), 20000)), 'D')
    ) STORED
    """,
    "CREATE INDEX IF NOT EXISTS ix_jobs_tsv ON jobs USING gin (tsv)",
    "CREATE INDEX IF NOT EXISTS ix_jobs_title_tsv ON jobs USING gin (to_tsvector('english', title))",
    "CREATE INDEX IF NOT EXISTS ix_jobs_skills ON jobs USING gin (skills jsonb_path_ops)",
    "CREATE INDEX IF NOT EXISTS ix_chunks_embedding ON job_chunks USING hnsw (embedding vector_cosine_ops)",
    "CREATE INDEX IF NOT EXISTS ix_jobs_embedding ON jobs USING hnsw (embedding vector_cosine_ops)",
]


def init_db() -> None:
    from . import models  # noqa: F401  (register mappers)

    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        for ddl in _POST_DDL:
            conn.execute(text(ddl))
