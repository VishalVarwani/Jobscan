"""Connectors for free public job APIs and ATS job-board feeds."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from importlib import resources

from .base import Connector, RawJob, log, parse_dt


class Arbeitnow(Connector):
    """https://www.arbeitnow.com/api/job-board-api (Germany-centric, English + German)."""

    name = "arbeitnow"
    attribution = "Arbeitnow"

    def fetch(self, limit: int) -> Iterator[RawJob]:
        url = "https://www.arbeitnow.com/api/job-board-api"
        seen = 0
        with self.client() as http:
            page = 1
            while seen < limit and page <= 10:
                payload = http.get(url, params={"page": page}).raise_for_status().json()
                rows = payload.get("data") or []
                if not rows:
                    return
                for row in rows:
                    if seen >= limit:
                        return
                    seen += 1
                    yield RawJob(
                        source=self.name,
                        external_id=row["slug"],
                        url=row["url"],
                        title=row.get("title", ""),
                        company=row.get("company_name", ""),
                        description_html=row.get("description", ""),
                        location=row.get("location", ""),
                        country="DE",
                        remote=bool(row.get("remote")),
                        employment_types=row.get("job_types") or [],
                        tags=row.get("tags") or [],
                        posted_at=parse_dt(row.get("created_at")),
                    )
                if not (payload.get("links") or {}).get("next"):
                    return
                page += 1


class Remotive(Connector):
    """https://remotive.com/api/remote-jobs (remote roles; link back to the source URL)."""

    name = "remotive"
    attribution = "Remotive"

    def fetch(self, limit: int) -> Iterator[RawJob]:
        with self.client() as http:
            payload = (
                http.get("https://remotive.com/api/remote-jobs", params={"limit": limit})
                .raise_for_status()
                .json()
            )
        for row in (payload.get("jobs") or [])[:limit]:
            yield RawJob(
                source=self.name,
                external_id=str(row["id"]),
                url=row["url"],
                title=row.get("title", ""),
                company=(row.get("company_name") or "").strip(),
                description_html=row.get("description", ""),
                location=row.get("candidate_required_location") or "Remote",
                remote=True,
                employment_types=[row.get("job_type") or ""],
                tags=(row.get("tags") or []) + [row.get("category") or ""],
                company_logo=row.get("company_logo") or None,
                posted_at=parse_dt(row.get("publication_date")),
                salary_text=row.get("salary") or None,
            )


class Jobicy(Connector):
    """https://jobicy.com/api/v2/remote-jobs (remote roles with structured salary)."""

    name = "jobicy"
    attribution = "Jobicy"

    def fetch(self, limit: int) -> Iterator[RawJob]:
        with self.client() as http:
            payload = (
                http.get("https://jobicy.com/api/v2/remote-jobs", params={"count": min(limit, 50)})
                .raise_for_status()
                .json()
            )
        for row in (payload.get("jobs") or [])[:limit]:
            types = row.get("jobType") or []
            industry = row.get("jobIndustry") or []
            yield RawJob(
                source=self.name,
                external_id=str(row["id"]),
                url=row["url"],
                title=row.get("jobTitle", ""),
                company=row.get("companyName", ""),
                description_html=row.get("jobDescription") or row.get("jobExcerpt") or "",
                location=row.get("jobGeo") or "Remote",
                remote=True,
                employment_types=types if isinstance(types, list) else [str(types)],
                tags=industry if isinstance(industry, list) else [str(industry)],
                company_logo=row.get("companyLogo") or None,
                posted_at=parse_dt(row.get("pubDate")),
                salary_min=_num(row.get("salaryMin")) if row.get("salaryPeriod") == "yearly" else None,
                salary_max=_num(row.get("salaryMax")) if row.get("salaryPeriod") == "yearly" else None,
                salary_currency=row.get("salaryCurrency") or None,
                level=row.get("jobLevel") or None,
            )


class Greenhouse(Connector):
    """Greenhouse job-board API: one public feed per company that hosts its careers page there."""

    name = "greenhouse"
    attribution = "Greenhouse job boards"

    def fetch(self, limit: int) -> Iterator[RawJob]:
        boards = self.settings.csv(self.settings.greenhouse_boards)
        if not boards:
            return
        per_board = min(60, max(10, limit // len(boards)))  # keep one employer from dominating
        with self.client() as http:
            for board in boards:
                try:
                    payload = (
                        http.get(
                            f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs",
                            params={"content": "true"},
                        )
                        .raise_for_status()
                        .json()
                    )
                except Exception as exc:
                    log.warning("greenhouse board %s failed: %s", board, exc)
                    continue
                rows = sorted(
                    payload.get("jobs") or [], key=lambda r: r.get("first_published") or "", reverse=True
                )
                for row in rows[:per_board]:
                    departments = [d.get("name", "") for d in row.get("departments") or []]
                    yield RawJob(
                        source=self.name,
                        external_id=f"{board}:{row['id']}",
                        url=row["absolute_url"],
                        title=row.get("title", ""),
                        company=row.get("company_name") or board.title(),
                        description_html=row.get("content", ""),
                        location=(row.get("location") or {}).get("name", ""),
                        tags=departments,
                        posted_at=parse_dt(row.get("first_published") or row.get("updated_at")),
                    )


class Lever(Connector):
    """Lever postings API: public feed per company."""

    name = "lever"
    attribution = "Lever job boards"

    def fetch(self, limit: int) -> Iterator[RawJob]:
        boards = self.settings.csv(self.settings.lever_boards)
        if not boards:
            return
        per_board = min(60, max(10, limit // len(boards)))  # keep one employer from dominating
        with self.client() as http:
            for board in boards:
                try:
                    rows = (
                        http.get(
                            f"https://api.lever.co/v0/postings/{board}",
                            params={"mode": "json", "limit": per_board},
                        )
                        .raise_for_status()
                        .json()
                    )
                except Exception as exc:
                    log.warning("lever board %s failed: %s", board, exc)
                    continue
                for row in rows[:per_board]:
                    categories = row.get("categories") or {}
                    parts = [row.get("description") or ""]
                    for section in row.get("lists") or []:
                        parts.append(f"<h3>{section.get('text', '')}</h3><ul>{section.get('content', '')}</ul>")
                    parts.append(row.get("additional") or "")
                    yield RawJob(
                        source=self.name,
                        external_id=f"{board}:{row['id']}",
                        url=row.get("hostedUrl") or row.get("applyUrl") or "",
                        title=row.get("text", ""),
                        company=board.replace("-", " ").title(),
                        description_html="\n".join(parts),
                        location=categories.get("location") or "",
                        country=(row.get("country") or None),
                        workplace=row.get("workplaceType") or None,
                        employment_types=[categories.get("commitment") or ""],
                        tags=[categories.get("team") or "", categories.get("department") or ""],
                        posted_at=parse_dt(row.get("createdAt")),
                    )


class Adzuna(Connector):
    """Adzuna search API (optional; needs a free app id + key). Snippet-length descriptions."""

    name = "adzuna"
    attribution = "Adzuna"

    def fetch(self, limit: int) -> Iterator[RawJob]:
        s = self.settings
        if not (s.adzuna_app_id and s.adzuna_app_key):
            log.info("adzuna skipped: ADZUNA_APP_ID / ADZUNA_APP_KEY not set")
            return
        seen = 0
        with self.client() as http:
            for page in range(1, 6):
                if seen >= limit:
                    return
                payload = (
                    http.get(
                        f"https://api.adzuna.com/v1/api/jobs/{s.adzuna_country}/search/{page}",
                        params={
                            "app_id": s.adzuna_app_id,
                            "app_key": s.adzuna_app_key,
                            "results_per_page": 50,
                            "category": "it-jobs",
                            "content-type": "application/json",
                        },
                    )
                    .raise_for_status()
                    .json()
                )
                rows = payload.get("results") or []
                if not rows:
                    return
                for row in rows:
                    if seen >= limit:
                        return
                    seen += 1
                    yield RawJob(
                        source=self.name,
                        external_id=str(row["id"]),
                        url=row.get("redirect_url", ""),
                        title=row.get("title", ""),
                        company=(row.get("company") or {}).get("display_name", ""),
                        description_html=row.get("description", ""),
                        location=(row.get("location") or {}).get("display_name", ""),
                        country=s.adzuna_country.upper()[:2],
                        employment_types=[row.get("contract_time") or "", row.get("contract_type") or ""],
                        posted_at=parse_dt(row.get("created")),
                        salary_min=_num(row.get("salary_min")),
                        salary_max=_num(row.get("salary_max")),
                    )


class Sample(Connector):
    """Bundled synthetic postings: the fixture for tests, evals and key-less demos."""

    name = "sample"
    attribution = "Synthetic sample data"

    def fetch(self, limit: int) -> Iterator[RawJob]:
        raw = resources.files("jobmate.data").joinpath("sample_jobs.json").read_text(encoding="utf-8")
        now = datetime.now(UTC)
        for row in json.loads(raw)[:limit]:
            posted = now - timedelta(days=row["days_ago"]) if "days_ago" in row else parse_dt(row.get("posted_at"))
            yield RawJob(
                source=self.name,
                external_id=row["id"],
                url=row.get("url") or f"https://example.com/jobs/{row['id']}",
                title=row["title"],
                company=row["company"],
                description_html=row["description"],
                location=row.get("location", ""),
                country=row.get("country"),
                remote=row.get("remote"),
                employment_types=row.get("employment_types", []),
                tags=row.get("tags", []),
                posted_at=posted,
                salary_min=row.get("salary_min"),
                salary_max=row.get("salary_max"),
                salary_currency=row.get("salary_currency"),
            )


def _num(value) -> float | None:
    try:
        number = float(value)
        return number if number > 0 else None
    except (TypeError, ValueError):
        return None


REGISTRY: dict[str, type[Connector]] = {
    cls.name: cls for cls in (Arbeitnow, Remotive, Jobicy, Greenhouse, Lever, Adzuna, Sample)
}
