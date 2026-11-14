"""End-to-end API tests against Postgres + pgvector, on the offline embedder."""

import json
import uuid

import pytest
from sqlalchemy import select

from jobmate.db import session_scope
from jobmate.ingest.normalize import job_id
from jobmate.models import Job, JobChunk, User

pytestmark = pytest.mark.db

SAMPLE = {"sources": ["sample"]}
RAG_JOB = job_id("sample", "s04")
RESUME = b"""Asha Verma
Data Engineer
Berlin, Germany

Data engineer with 4 years of experience building batch and streaming pipelines on AWS.

Experience
Data Engineer, Lumen Mobility, Berlin (2022 - present)
- Built Spark pipelines on Databricks orchestrated with Apache Airflow
- Introduced dbt models and data quality tests in Snowflake
- Operated Kafka consumers in Python on Kubernetes with Terraform

Skills: Python, SQL, Spark, Airflow, dbt, Snowflake, Kafka, AWS, Docker, Kubernetes, Terraform
"""


def search(client, query, **filters):
    response = client.post("/api/search", json={"query": query, "filters": SAMPLE | filters})
    assert response.status_code == 200, response.text
    return response.json()


def signup(client) -> str:
    email = f"test-{uuid.uuid4().hex[:10]}@example.com"
    response = client.post("/api/auth/signup", json={"email": email, "password": "correct-horse-battery", "name": "T"})
    assert response.status_code == 201, response.text
    return email


def events(response) -> list[dict]:
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


# ------------------------------------------------------------------ pipeline
def test_ingest_is_idempotent_and_everything_is_embedded(indexed_db):
    from jobmate.ingest.pipeline import run_ingest

    again = run_ingest(["sample"])["sources"][0]
    assert again["inserted"] == 0 and again["updated"] == 0 and again["unchanged"] == again["fetched"] == 32
    with session_scope() as db:
        jobs = list(db.scalars(select(Job).where(Job.source == "sample")))
        assert len(jobs) == 32 and all(j.embedding is not None and j.embedding_model == "local-hash-v1" for j in jobs)
        chunks = list(db.scalars(select(JobChunk).join(Job).where(Job.source == "sample")))
        assert {c.job_id for c in chunks} == {j.id for j in jobs}  # every posting has passages
        assert all(c.embedding is not None for c in chunks)


# -------------------------------------------------------------------- search
def test_hybrid_search_finds_the_right_job_and_explains_itself(client):
    body = search(client, "build RAG pipelines with LLMs")
    top = body["results"][0]
    assert top["id"] in {RAG_JOB, job_id("sample", "s26")}
    assert body["retrieval"] == "hybrid" and body["embedding_model"] == "local-hash-v1"
    assert top["signals"]["semantic_rank"] and top["signals"]["keyword_rank"]
    assert top["evidence"]  # the passage that matched


def test_query_understanding_becomes_filters(client):
    body = search(client, "remote data engineer")
    assert body["applied_filters"]["workplace"] == ["remote"] and body["understood_by"] == "rules"
    assert body["results"] and all(job["workplace"] == "remote" for job in body["results"])


def test_english_only_excludes_german_postings(client):
    everything = search(client, "data analyst power bi")
    assert any(job["german_required"] for job in everything["results"])
    english = search(client, "data analyst power bi", english_only=True)
    assert english["results"] and not any(job["german_required"] or job["lang"] == "de" for job in english["results"])


def test_inferred_filters_relax_instead_of_returning_nothing(client):
    body = search(client, "data engineer in Tokyo")  # nothing in the corpus is in Tokyo
    assert body["relaxed"] is True and body["applied_filters"]["location"] is None
    assert body["results"] and "Data Engineer" in body["results"][0]["title"]


def test_dismissed_inferred_filter_is_not_reapplied(client):
    response = client.post(
        "/api/search", json={"query": "remote data engineer", "filters": SAMPLE, "ignore_inferred": ["workplace"]}
    )
    assert response.json()["applied_filters"]["workplace"] == []


def test_browse_mode_and_sample_jobs_hidden_by_default(client):
    browse = client.post("/api/search", json={"query": "", "filters": SAMPLE | {"seniority": ["lead"]}}).json()
    assert browse["retrieval"] == "browse" and browse["total"] >= 1
    assert all(job["seniority"] == "lead" for job in browse["results"])
    default = client.post("/api/search", json={"query": "data engineer"}).json()
    assert not any(job["source"] == "sample" for job in default["results"])


def test_job_detail_and_similar(client):
    detail = client.get(f"/api/jobs/{RAG_JOB}").json()
    assert detail["title"].startswith("Machine Learning Engineer") and "RAG" in detail["skills"]
    assert detail["facts"]["visa_sponsorship"] == "yes" and "## Requirements" in detail["description"]
    assert client.get("/api/jobs/nope").status_code == 404


# ---------------------------------------------------------------------- auth
def test_auth_flow_and_password_storage(client):
    email = signup(client)
    assert client.get("/api/auth/me").json()["email"] == email
    with session_scope() as db:
        stored = db.scalar(select(User.password_hash).where(User.email == email))
    assert stored.startswith("$argon2id$") and "correct-horse" not in stored

    assert client.post("/api/auth/signup", json={"email": email, "password": "another-password"}).status_code == 409
    client.post("/api/auth/logout")
    assert client.get("/api/auth/me").json() is None
    assert client.post("/api/auth/login", json={"email": email, "password": "wrong-password"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": email, "password": "correct-horse-battery"}).status_code == 200
    assert client.delete("/api/auth/me").status_code == 204
    assert client.post("/api/auth/login", json={"email": email, "password": "correct-horse-battery"}).status_code == 401


def test_protected_routes_need_a_session(client):
    assert client.get("/api/applications").status_code == 401
    assert client.post(f"/api/jobs/{RAG_JOB}/fit").status_code == 401
    assert client.post("/api/resume", files={"file": ("cv.txt", RESUME, "text/plain")}).status_code == 401
    assert client.post("/api/admin/ingest").status_code == 404  # admin API is off without ADMIN_TOKEN


def test_login_is_rate_limited(client):
    statuses = [
        client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "x"}).status_code
        for _ in range(12)
    ]
    assert statuses[:10] == [401] * 10 and statuses[-1] == 429


# ------------------------------------------------------------ résumé + advice
def test_resume_matching_fit_letter_and_tracker(client):
    signup(client)
    assert client.post(f"/api/jobs/{RAG_JOB}/fit").status_code == 409  # no résumé yet
    assert client.post("/api/resume", files={"file": ("cv.exe", b"MZ", "application/octet-stream")}).status_code == 422

    uploaded = client.post("/api/resume", files={"file": ("cv.txt", RESUME, "text/plain")})
    assert uploaded.status_code == 200, uploaded.text
    profile = uploaded.json()["profile"]
    assert {"Python", "Apache Spark", "Apache Airflow", "dbt"} <= set(profile["skills"])

    # A data engineer's résumé should score data-engineering roles above sales roles.
    results = search(client, "data engineer")["results"]
    senior_de = next(job for job in results if job["id"] == job_id("sample", "s01"))
    assert senior_de["match"]["score"] >= 60 and "Apache Spark" in senior_de["match"]["matched_skills"]
    sales = client.get(f"/api/jobs/{job_id('sample', 's32')}").json()
    assert sales["match"]["score"] < senior_de["match"]["score"] - 20

    fit = client.post(f"/api/jobs/{job_id('sample', 's01')}/fit").json()
    assert fit["model"] == "rules" and fit["cached"] is False and 0 <= fit["report"]["score"] <= 100
    assert client.post(f"/api/jobs/{job_id('sample', 's01')}/fit").json()["cached"] is True
    german = client.post(f"/api/jobs/{job_id('sample', 's25')}/fit").json()["report"]
    assert german["gaps"][0]["severity"] == "blocker"  # German-only posting, résumé has no German

    letter = events(client.post(f"/api/jobs/{job_id('sample', 's01')}/cover-letter", json={}))
    assert letter[-1] == {"type": "done", "mode": "offline"}
    assert "Senior Data Engineer" in "".join(e.get("text", "") for e in letter)

    prep = client.post(f"/api/jobs/{job_id('sample', 's01')}/interview-prep").json()
    assert len(prep["prep"]["questions"]) >= 4

    tracked = client.put(f"/api/applications/{RAG_JOB}", json={"stage": "applied", "notes": "sent"})
    assert tracked.json()["stage"] == "applied"
    assert client.put(f"/api/applications/{RAG_JOB}", json={"stage": "hired"}).status_code == 422
    assert [a["job"]["id"] for a in client.get("/api/applications").json()] == [RAG_JOB]
    assert client.get(f"/api/jobs/{RAG_JOB}").json()["stage"] == "applied"
    assert client.delete(f"/api/applications/{RAG_JOB}").status_code == 204
    assert client.get("/api/applications").json() == []

    assert client.delete("/api/resume").status_code == 204
    assert client.get("/api/resume").json() is None
    client.delete("/api/auth/me")


# ------------------------------------------------------------------- copilot
def test_copilot_offline_turn_streams_grounded_citations(client):
    response = client.post("/api/copilot/chat", json={"messages": [{"role": "user", "content": "kubernetes terraform aws"}]})
    assert response.status_code == 200 and response.headers["content-type"].startswith("text/event-stream")
    stream = events(response)
    kinds = [event["type"] for event in stream]
    assert kinds[0] == "tool" and kinds[-1] == "done" and "delta" in kinds
    # Sample postings are hidden from the default index, so an empty test DB may cite nothing;
    # what must hold is that every citation in the text refers to a job the stream delivered.
    delivered = {event["job"]["id"] for event in stream if event["type"] == "job"}
    text = "".join(event.get("text", "") for event in stream)
    cited = {part.split("]")[0] for part in text.split("[job:")[1:]}
    assert cited <= delivered


def test_copilot_validates_input(client):
    assert client.post("/api/copilot/chat", json={"messages": []}).status_code == 422


# ------------------------------------------------------------------ insights
def test_meta_and_market_shape(client):
    meta = client.get("/api/meta").json()
    assert meta["ai_enabled"] is False and meta["embedding_model"] == "local-hash-v1"
    market = client.get("/api/insights/market").json()
    assert {"skills", "workplace", "seniority", "postings_per_day", "salary", "llm_usage"} <= set(market)
