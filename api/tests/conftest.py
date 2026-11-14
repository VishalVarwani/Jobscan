"""Test configuration.

The suite never calls OpenAI: the key is blanked before the app is imported, so everything
runs on the offline embedder. Tests marked `db` use a dedicated `jobmate_test` database on
the compose Postgres and are skipped when it is not reachable.
"""

import os

os.environ["OPENAI_API_KEY"] = ""
os.environ["SHOW_SAMPLE_JOBS"] = "false"
os.environ.setdefault(
    "TEST_DATABASE_URL", "postgresql+psycopg://jobmate:jobmate@localhost:5433/jobmate_test"
)
os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]

import pytest  # noqa: E402


def _ensure_database() -> str | None:
    """Create the test database if needed. Returns a skip reason on failure."""
    import psycopg
    from sqlalchemy.engine import make_url

    url = make_url(os.environ["DATABASE_URL"])
    try:
        with psycopg.connect(
            host=url.host, port=url.port, user=url.username, password=url.password,
            dbname="postgres", autocommit=True, connect_timeout=3,
        ) as conn:
            exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (url.database,)).fetchone()
            if not exists:
                conn.execute(f'CREATE DATABASE "{url.database}"')
    except Exception as exc:  # pragma: no cover - environment dependent
        return f"Postgres not reachable ({type(exc).__name__}); run `docker compose up -d db`"
    return None


@pytest.fixture(scope="session")
def indexed_db():
    """A migrated database with the sample corpus ingested and embedded."""
    reason = _ensure_database()
    if reason:
        pytest.skip(reason)
    from jobmate.db import init_db
    from jobmate.ingest.pipeline import run_ingest

    init_db()
    summary = run_ingest(["sample"])
    assert summary["sources"][0]["error"] is None
    return summary


@pytest.fixture()
def client(indexed_db):
    from fastapi.testclient import TestClient

    from jobmate.main import app
    from jobmate.security import limiter

    limiter._hits.clear()  # each test starts with a fresh rate-limit window
    with TestClient(app) as test_client:
        yield test_client
