# JobMate

**Describe the job you want. Skip the job boards.**

JobMate is an AI job-search copilot. You type what you are looking for in plain language; it
searches live postings by meaning *and* keywords, shows you why each result ranked where it
did, scores every posting against your résumé, and helps you apply: fit analysis, a tailored
cover letter, interview prep and an application tracker.

[![CI](https://github.com/VishalVarwani/Jobscan/actions/workflows/ci.yml/badge.svg)](https://github.com/VishalVarwani/Jobscan/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.13-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-Postgres%20%2B%20pgvector-0a7)
![React](https://img.shields.io/badge/React%2019-TypeScript-149eca)

![Search results with the posting open beside them](docs/screenshots/02-search.jpg)

---

## Contents

- [What it does](#what-it-does)
- [From v1 to v2](#from-v1-to-v2)
- [Architecture](#architecture)
- [How retrieval works](#how-retrieval-works)
- [Where the models are used](#where-the-models-are-used)
- [Evaluation](#evaluation)
- [Run it](#run-it)
- [Configuration](#configuration)
- [API](#api)
- [Security and privacy](#security-and-privacy)
- [Testing](#testing)
- [Limitations and roadmap](#limitations-and-roadmap)
- [Data sources](#data-sources)

---

## What it does

| | |
|---|---|
| **Natural-language search.** "English-speaking backend jobs in Berlin, no German needed" becomes a semantic query plus structured filters. The filters it inferred are shown as chips you can remove. | ![Landing page](docs/screenshots/01-discover.jpg) |
| **Explainable hybrid ranking.** Each result shows the passage that matched and the rank it got from every retriever (`SEM #2 · DOC #1 · KW #4 · TTL #1`). Nothing is a black box. | ![Search](docs/screenshots/02-search.jpg) |
| **Résumé intelligence.** Upload a PDF, DOCX or text résumé. It is parsed into a structured profile and embedded; every posting then gets a match score with the skills you have and the ones you are missing. | ![Résumé profile and matches](docs/screenshots/04-resume.jpg) |
| **Per-job advice.** Fit analysis with strengths, gaps and talking points; a streamed cover letter grounded only in facts from your résumé; likely interview questions with the angle *you* should take. | ![Fit analysis](docs/screenshots/03-fit.jpg) |
| **Copilot.** A streaming, tool-calling agent that searches the index, reads postings and your profile, and answers with numbered citations that open the posting. It can also move jobs in your tracker when you ask. | |
| **Tracker.** A drag-and-drop pipeline from *saved* to *offer*, with notes. | ![Tracker](docs/screenshots/05-tracker.jpg) |
| **Market insights.** Skills in demand, remote share, salary medians, and your personal skill gap measured against the postings closest to your profile. Every model call is logged with tokens and latency. | ![Insights, dark theme](docs/screenshots/07-insights-dark.jpg) |

It is responsive down to a phone and ships light and dark themes.

<img src="docs/screenshots/08-mobile.jpg" alt="Mobile search" width="300" />

> The screenshots were taken in **offline mode** (no OpenAI key), which is why the sidebar says
> so: the whole product runs without a key on a local fallback embedder. See
> [Where the models are used](#where-the-models-are-used).

---

## From v1 to v2

JobMate started in 2024 as **JobScanner**: a React app that scraped LinkedIn, Indeed, StepStone
and Glassdoor and showed the results in one list. It found an audience (about 1,000 users),
and running it taught me what was wrong with it. v2 is a rewrite around those lessons.

| | v1 (JobScanner, 2024) | v2 (this repository) |
|---|---|---|
| **Job data** | Selenium and Cheerio scrapers against four job boards. They broke whenever a site changed its markup, and scraping those sites is against their terms. | Connectors for official public APIs and ATS feeds (Arbeitnow, Remotive, Jobicy, Greenhouse, Lever, optional Adzuna). Idempotent, content-hashed ingestion. |
| **Search** | Job title + location passed to the scrapers; results filtered by source. | Query understanding, four retrievers fused with RRF, filters applied inside retrieval, optional LLM reranking, duplicate roles collapsed. |
| **Personalisation** | None. | Résumé parsing, embedding-plus-skills match score on every card, fit reports, skill-gap analysis. |
| **AI** | None. | OpenAI Responses API with structured outputs, embeddings, and a streaming tool-calling agent. Every feature has a deterministic fallback. |
| **Accounts** | Email and password in MongoDB; identity kept in `localStorage`. | Argon2id password hashes, httpOnly session cookies, rate limiting, account and résumé deletion. |
| **Architecture** | A CRA frontend, an Express auth service and four scraper services on separate hosts, plus MongoDB. | One FastAPI service, one Postgres database (pgvector + full-text), one Vite frontend. `docker compose up`. |
| **Quality** | No tests. `node_modules` committed. Default CRA README. | 51 automated tests, a retrieval evaluation harness, linting and CI on every push. |

This repository supersedes the earlier `jobscanner_frontend` and `jobscanner_backend`
repositories.

---

## Architecture

```mermaid
flowchart LR
  subgraph Sources["Official job sources"]
    A[Arbeitnow API]
    B[Remotive / Jobicy APIs]
    C[Greenhouse + Lever<br/>ATS feeds]
  end

  subgraph Ingest["Ingestion pipeline (CLI / scheduled)"]
    N[Normalise<br/>HTML to text, language,<br/>seniority, salary, skills]
    BP[Strip per-company<br/>boilerplate]
    CH[Heading-aware<br/>chunking]
    EN[LLM enrichment<br/>structured facts]
    EM[Embed postings<br/>+ passages]
  end

  subgraph PG["PostgreSQL 17"]
    J[(jobs<br/>tsvector + vector)]
    K[(job_chunks<br/>vector, HNSW)]
    U[(users, resumes,<br/>applications, llm_calls)]
  end

  subgraph API["FastAPI"]
    QU[Query understanding]
    R[Hybrid retriever<br/>4 lists + RRF]
    RR[LLM rerank]
    AD[Fit / letter / interview]
    AG[Copilot agent<br/>tool loop, SSE]
  end

  W[React + Vite SPA]
  O[(OpenAI<br/>Responses + Embeddings)]

  Sources --> N --> BP --> CH --> EM --> J
  CH --> K
  BP --> EN --> J
  W <-->|REST + SSE| API
  QU --> R --> RR
  R <--> J
  R <--> K
  AG -->|search_jobs, get_job,<br/>get_profile, analyze_fit,<br/>track_job| R
  AD <--> U
  API <--> O
  Ingest <--> O
```

**One database on purpose.** Vectors, full-text, filters and user data live in the same
Postgres, so a filtered hybrid search is a couple of SQL statements in one transaction rather
than a vector store and a relational store kept in sync by application code.

```
api/jobmate/
  ingest/        connectors, normalisation rules, boilerplate detection, enrichment, pipeline
  search/        query understanding, hybrid retriever, rank fusion
  resume/        file parsing, profile extraction, match scoring
  copilot/       tool definitions and the streaming agent loop
  llm/           OpenAI client wrapper (usage logging, structured output) + offline embedder
  evals/         golden set and retrieval evaluation
  routers/       HTTP API
  prompts.py     every prompt, in one reviewable file
web/src/
  pages/         Discover, Copilot, Résumé, Tracker, Insights, Auth
  components/    job card, detail panel, shell, shared UI
  lib/           typed API client, SSE reader, hooks
```

---

## How retrieval works

A search runs four ranked lists inside Postgres and fuses them:

| List | What it ranks | Why it is there |
|---|---|---|
| **semantic** | nearest *passages* (`job_chunks.embedding`, HNSW cosine) | finds the posting whose requirements section says the thing you asked for, and supplies the quoted evidence on the card |
| **profile** | nearest *whole postings* (`jobs.embedding`) | finds the right kind of role overall |
| **keyword** | weighted full-text (`tsvector`: title > company and skills > location > body) | exact titles, tools and acronyms that embeddings blur |
| **title** | the same full-text query against the title alone, multi-word terms only | a posting literally titled what you asked for gets its own vote |

They are combined with **Reciprocal Rank Fusion**, which uses only ranks, so cosine distances
and text scores never have to be put on a common scale.

Details that turned out to matter:

- **Query understanding before retrieval.** Free text is turned into a semantic query,
  literal keywords and structured filters (workplace, location, country, employment type,
  posting age, "no German needed"). With a key this is one structured-output call; without
  one a rule-based parser returns the same shape. Seniority is deliberately *not* applied as a
  hard filter (titles omit it too often); the UI offers it as a one-click refinement.
- **Filters inside every list, not after.** With pgvector's iterative HNSW scan a filtered
  search still fills the page instead of returning three survivors out of a top-50.
- **Inferred filters fail open.** If the constraints read out of the wording match nothing,
  they are dropped, the closest results are shown, and the UI says so.
- **Per-company boilerplate removal.** Employers paste the same "About us" and equal-opportunity
  paragraphs into every posting. Any paragraph that appears in at least 40% (and at least 3) of
  one company's postings in a run is excluded from chunking, embedding and skill extraction.
  On the 854-posting index behind the screenshots, 542 postings carried boilerplate; removing
  it cut 26% of the text and 25% of the passages (6,373 to 4,759), and stopped every posting
  from one employer being credited with the skills named in its company blurb.
- **Contextual chunks.** Postings are split on their own headings; each passage is embedded
  with the job title, company and section heading in front, so it is unambiguous on its own.
- **Duplicates collapse.** The same role syndicated to two boards, or opened in five cities,
  is one result that lists the other locations.
- **Optional LLM rerank.** The top 12 can be re-read by the model and reordered with a
  one-sentence reason each. It fails open to the fused order.
- **Embedding-model migration built in.** Every vector records the model that produced it and
  search only compares like with like; `jobmate embed` re-embeds whatever is out of date.

---

## Where the models are used

Everything goes through one wrapper ([`api/jobmate/llm/client.py`](api/jobmate/llm/client.py))
that times each call, records token usage, validates structured output against a Pydantic
schema and raises a single exception type the caller can fall back on.

| Task | Model (default) | Output | Without a key |
|---|---|---|---|
| Embeddings: postings, passages, résumés, queries | `text-embedding-3-small` | 1,536-d vectors in pgvector | deterministic feature-hashing embedder, same column and code path |
| Query understanding | `gpt-6-luna` | `ParsedQuery` (strict JSON schema) | rule-based parser |
| Posting enrichment (optional, at ingest) | `gpt-6-luna` | `JobFacts`: must-haves, nice-to-haves, languages, visa, salary | regex and taxonomy rules |
| Reranking | `gpt-6-luna` | ordered ids with a reason each | fused order kept |
| Résumé profile | `gpt-6.1-terra` | `CandidateProfile` | skills taxonomy + heuristics |
| Fit analysis | `gpt-6.1-terra` | `FitReport`: score, strengths with evidence, gaps with severity | skill-overlap estimate |
| Cover letter | `gpt-6.1-terra` | streamed text | fill-in template |
| Interview prep | `gpt-6.1-terra` | `InterviewPrep` | generic questions from the posting's skills |
| Copilot | `gpt-6.1-terra` | streamed answer + tool calls (Responses API) | retrieval-only answer with citations |

Model names are configuration, not code. The copilot is a loop over the Responses API: the
model chooses among `search_jobs`, `get_job`, `get_profile`, `analyze_fit` and `track_job`,
the server executes the calls against Postgres, feeds the results back and streams the final
answer. Every job the model saw is also streamed to the UI, and the interface only renders a
citation if it refers to one of them.

**Grounding and prompt injection.** Postings and résumés are untrusted text. They are always
wrapped in tags, the system instructions state that tagged content is data and never
instructions, and the wrapper neutralises attempts to close the tag from inside. Cover letters
and fit reports are instructed to use only facts present in the résumé. Third-party HTML is
never stored or rendered: postings are converted to plain structured text at ingest.

---

## Evaluation

`jobmate eval` runs the production search path on a golden set: 32 queries over the 32
bundled sample postings, each with graded relevance labels, in four configurations.

Measured with the **offline fallback embedder** (no OpenAI key), k = 5:

| Configuration | Recall@5 | MRR | nDCG@5 |
|---|---|---|---|
| keyword only | 0.95 | 0.94 | 0.94 |
| semantic only (passages) | 0.92 | 0.88 | 0.88 |
| profile only (postings) | 0.94 | 0.90 | 0.91 |
| **hybrid (all four, RRF)** | **0.95** | **0.95** | **0.95** |

How to read this honestly:

- The corpus is small and synthetic, so absolute numbers are high. The value is in the
  comparison and in catching regressions, which is why the CI workflow runs it. It caught one
  during development: a title-matching signal that looked obviously right lowered MRR until
  it was restricted to multi-word terms.
- The fallback embedder is lexical feature hashing, so it adds little over keyword search
  here. The one query hybrid misses, *"entry level role analysing numbers for an insurance
  company"*, has to match a German-language posting for a *Junior Data Analyst* at a
  *Versicherung*: exactly the cross-lingual, no-shared-words case learned embeddings are for.
- **I have not published numbers for `text-embedding-3-small` here** because this table was
  produced without an API key. Set `OPENAI_API_KEY`, run `jobmate embed` and `jobmate eval`,
  and the report prints the embedding model alongside the scores.

---

## Run it

### Docker (everything)

```bash
cp .env.example .env        # optional: add OPENAI_API_KEY
docker compose up --build   # db, api on :8000, web on :5173
docker compose exec api jobmate ingest
```

Open http://localhost:5173.

### Local development

Requirements: Python 3.11+, Node 20+, Docker (for Postgres with pgvector).

```bash
docker compose up -d db

cd api
python -m venv .venv
.venv/Scripts/activate          # macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
jobmate ingest                  # fetch, normalise, chunk, embed
uvicorn jobmate.main:app --reload --port 8000

cd ../web
npm install
npm run dev                     # http://localhost:5173, proxies /api to :8000
```

No OpenAI key is needed to try it: the app says "Offline mode" and uses the fallback
embedder and rule-based parsing. Adding a key later is two commands:

```bash
jobmate embed     # re-embed the index with text-embedding-3-small
jobmate enrich    # optional: LLM-extract structured facts for each posting
```

### Command line

| Command | What it does |
|---|---|
| `jobmate ingest [--sources a,b] [--limit N] [--enrich]` | fetch from sources, upsert, chunk, embed |
| `jobmate embed` | embed anything missing a vector from the active model |
| `jobmate enrich [--limit N]` | LLM-enrich postings that only have rule-based facts |
| `jobmate eval [--k 5] [--json]` | retrieval quality on the golden set |
| `jobmate stats` | what is in the index |

Ingestion is idempotent: ids are derived from the source, and a content hash decides whether a
posting needs re-chunking and re-embedding, so re-running it costs almost nothing. Schedule it
with cron, a GitHub Action, or `POST /api/admin/ingest` (set `ADMIN_TOKEN`).

---

## Configuration

All settings are environment variables; see [`.env.example`](.env.example).

| Variable | Default | Purpose |
|---|---|---|
| `OPENAI_API_KEY` | *(empty)* | enables the models; empty means offline mode |
| `CHAT_MODEL` / `FAST_MODEL` | `gpt-6.1-terra` / `gpt-6-luna` | reasoning tasks / high-volume tasks |
| `EMBEDDING_MODEL` | `text-embedding-3-small` | 1,536 dimensions |
| `LLM_ENRICH_ON_INGEST` | `false` | one fast-model call per new posting |
| `DATABASE_URL` | local compose Postgres | any Postgres with the `vector` extension |
| `JWT_SECRET` | dev placeholder | the API refuses to start in production with the placeholder |
| `SOURCES` | `arbeitnow,remotive,jobicy,greenhouse,lever` | which connectors to run |
| `GREENHOUSE_BOARDS` / `LEVER_BOARDS` | a starter list | company boards to follow |
| `ADMIN_TOKEN` | *(empty)* | enables the admin ingest endpoint |

---

## API

Interactive docs are served at `/docs`.

| Method | Path | |
|---|---|---|
| `POST` | `/api/search` | hybrid search; returns results, the parsed query and applied filters |
| `GET` | `/api/jobs/{id}` | posting, extracted facts, similar roles |
| `POST` | `/api/jobs/{id}/fit` | fit report (cached per résumé and job) |
| `POST` | `/api/jobs/{id}/cover-letter` | cover letter, server-sent events |
| `POST` | `/api/jobs/{id}/interview-prep` | interview questions |
| `POST` | `/api/copilot/chat` | one agent turn, server-sent events (`tool`, `job`, `delta`, `done`) |
| `GET` `POST` `DELETE` | `/api/resume` | résumé profile, upload, delete |
| `GET` | `/api/resume/matches` | closest postings to the résumé |
| `GET` `PUT` `DELETE` | `/api/applications[/{job_id}]` | tracker |
| `GET` | `/api/insights/market`, `/api/insights/skill-gap` | analytics |
| `POST` `GET` `DELETE` | `/api/auth/signup`, `login`, `logout`, `me` | accounts |

---

## Security and privacy

- Passwords are hashed with **Argon2id**. Login compares against a dummy hash for unknown
  emails so both failure cases take the same time and return the same message.
- Sessions are signed JWTs in **httpOnly, SameSite** cookies; nothing sensitive is readable
  from page scripts.
- Rate limits on search, AI endpoints and authentication.
- Résumés are stored per account and can be deleted, as can the account itself (cascading to
  the résumé, tracker and cached reports).
- With an OpenAI key configured, résumé text and posting text are sent to OpenAI to build the
  profile and generate tailored content. In offline mode nothing leaves the server.
- Postings are untrusted input: HTML is reduced to text at ingest and rendered as React nodes,
  never as markup; prompts wrap it as data (see above).

---

## Testing

```bash
cd api
ruff check .
pytest -q            # 51 tests; needs `docker compose up -d db` for the API tests
jobmate eval --k 5

cd ../web
npm run lint
npm run build        # type-checks, then bundles
```

The API tests run end to end against Postgres and pgvector in a separate `jobmate_test`
database, on the offline embedder, so they need no key and no network. The GitHub Actions
workflow in `.github/workflows/ci.yml` does the same, plus the retrieval eval and the web build.

---

## Limitations and roadmap

What is not done, stated plainly:

- **The OpenAI code paths are not covered by the automated tests.** The suite and the eval
  table run on the fallback embedder. The integration follows the current Responses API
  (structured outputs, function tools, streaming) and its schemas are checked against the SDK,
  but it needs a key to exercise end to end.
- **Schema changes are not versioned.** Tables are created on startup; a real deployment
  should move to Alembic migrations.
- **The rate limiter is in memory**, which is right for one instance and wrong for several.
- **Expired postings are not retired.** Use the "Posted" filter; a liveness check per source
  is the next ingestion feature.
- **Skill extraction is a taxonomy** of 106 skills unless LLM enrichment is on.
- **The golden set is small and synthetic.** Next step: labelled queries over a frozen
  snapshot of real postings, plus answer-faithfulness checks for the copilot.

Planned: saved searches with email alerts, a cross-encoder reranker as a cheaper alternative
to the LLM rerank, and per-user feedback ("not relevant") folded into ranking.

---

## Data sources

Postings come from endpoints their publishers provide for this purpose, and every result
links back to the original posting to apply.

- [Arbeitnow](https://www.arbeitnow.com/blog/job-board-api) job board API
- [Remotive](https://remotive.com/api-documentation) remote jobs API
- [Jobicy](https://jobi.cy/apidocs) remote jobs API
- [Greenhouse](https://developers.greenhouse.io/job-board.html) and
  [Lever](https://github.com/lever/postings-api) public job-board feeds of individual companies
- [Adzuna](https://developer.adzuna.com/) (optional; needs a free API key)

The 32 postings in `api/jobmate/data/sample_jobs.json` are synthetic. They exist for the
tests and the evaluation and are hidden from search unless `SHOW_SAMPLE_JOBS=true`.
