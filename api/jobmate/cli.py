"""`jobmate` command line: the operational side of the pipeline.

    jobmate ingest [--sources a,b] [--limit N] [--enrich]   fetch, normalise, embed
    jobmate embed                                           (re-)embed with the active model
    jobmate enrich [--limit N]                              LLM-enrich rule-only postings
    jobmate eval [--k 10]                                   retrieval quality on the golden set
    jobmate stats                                           what is in the index
"""

from __future__ import annotations

import argparse
import json
import logging
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="jobmate", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("ingest", help="fetch postings from the configured sources and index them")
    p.add_argument("--sources", help="comma-separated; default: SOURCES from the environment")
    p.add_argument("--limit", type=int, help="max postings per source")
    p.add_argument("--enrich", action="store_true", help="LLM-enrich new postings (needs OPENAI_API_KEY)")

    sub.add_parser("embed", help="embed anything missing a vector from the active embedding model")

    p = sub.add_parser("enrich", help="LLM-enrich postings that only have rule-based facts")
    p.add_argument("--limit", type=int, default=200)

    p = sub.add_parser("eval", help="run the retrieval evaluation")
    p.add_argument("--k", type=int, default=10)
    p.add_argument("--json", action="store_true")

    sub.add_parser("stats", help="print index statistics")

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    from .db import init_db, session_scope
    from .llm import get_llm

    init_db()

    if args.command == "ingest":
        from .ingest.pipeline import run_ingest

        summary = run_ingest(
            args.sources.split(",") if args.sources else None,
            limit=args.limit,
            enrich=True if args.enrich else None,
        )
        print(json.dumps(summary, indent=2, default=str))
        return 1 if summary["embed_error"] else 0

    if args.command == "embed":
        from .ingest.pipeline import embed_pending

        with session_scope() as db:
            print(f"embedded {embed_pending(db, get_llm())} items with {get_llm().embedding_model}")
        return 0

    if args.command == "enrich":
        from .ingest.enrich import enrich_pending
        from .ingest.pipeline import embed_pending

        llm = get_llm()
        if not llm.enabled:
            print("OPENAI_API_KEY is not set: nothing to do.", file=sys.stderr)
            return 1
        with session_scope() as db:
            print(f"enriched {enrich_pending(db, llm, limit=args.limit)} postings")
            print(f"re-embedded {embed_pending(db, llm)} items")
        return 0

    if args.command == "eval":
        from .evals.retrieval import format_report, run_eval

        report = run_eval(k=args.k)
        print(json.dumps(report, indent=2) if args.json else format_report(report))
        return 0

    if args.command == "stats":
        from sqlalchemy import func, select

        from .models import Job, JobChunk

        with session_scope() as db:
            jobs = db.scalar(select(func.count()).select_from(Job))
            chunks = db.scalar(select(func.count()).select_from(JobChunk))
            by_source = db.execute(select(Job.source, func.count()).group_by(Job.source)).all()
            by_model = db.execute(select(Job.embedding_model, func.count()).group_by(Job.embedding_model)).all()
        print(f"jobs: {jobs}   chunks: {chunks}")
        print("by source:", dict(by_source))
        print("by embedding model:", dict(by_model))
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
