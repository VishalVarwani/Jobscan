import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import __version__
from .config import DEV_JWT_SECRET, get_settings
from .db import init_db
from .routers import admin, auth, copilot, insights, jobs, resume, tracker

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("jobmate")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    init_db()
    if settings.environment == "production" and settings.jwt_secret == DEV_JWT_SECRET:
        raise RuntimeError("Set JWT_SECRET before running in production.")
    log.info(
        "JobMate API %s ready (AI: %s, embeddings: %s)",
        __version__,
        "OpenAI" if settings.ai_enabled else "offline fallback",
        settings.active_embedding_model,
    )
    yield


app = FastAPI(
    title="JobMate API",
    version=__version__,
    description="Hybrid-search RAG over live job postings, résumé intelligence and an agentic copilot.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Content-Type", "X-Admin-Token"],
)

for module in (auth, jobs, resume, tracker, copilot, insights, admin):
    app.include_router(module.router)


@app.get("/api/health", tags=["meta"])
def health() -> dict:
    return {"status": "ok", "version": __version__}
