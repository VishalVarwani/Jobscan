"""RawJob → normalised job fields, using deterministic rules only.

Rules run on every posting, cost nothing and are unit-tested. The optional LLM pass in
`enrich.py` refines them; it never has to be right for the pipeline to work.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

from ..skills import extract_skills, merge_skills
from ..textutil import detect_language, first_sentences, html_to_text
from .connectors import RawJob

SENIORITIES = ("intern", "junior", "mid", "senior", "lead")
WORKPLACES = ("remote", "hybrid", "onsite", "unknown")
EMPLOYMENT_TYPES = ("full_time", "part_time", "contract", "internship", "working_student", "unknown")

_COUNTRY_HINTS: list[tuple[str, str]] = [
    (r"\b(germany|deutschland|berlin|munich|münchen|hamburg|frankfurt|cologne|köln|stuttgart|"
     r"düsseldorf|dusseldorf|leipzig|dresden|nuremberg|nürnberg|hannover|bremen|bonn|karlsruhe|"
     r"mannheim|dortmund|essen|münster|aachen|heidelberg|potsdam|darmstadt)\b", "DE"),
    (r"\b(india|bengaluru|bangalore|mumbai|hyderabad|pune|chennai|gurgaon|gurugram|noida|delhi)\b", "IN"),
    (r"\b(united kingdom|uk|england|london|manchester|edinburgh|cambridge|bristol)\b", "GB"),
    (r"\b(ireland|dublin|cork)\b", "IE"),
    (r"\b(netherlands|amsterdam|rotterdam|utrecht|eindhoven)\b", "NL"),
    (r"\b(france|paris|lyon)\b", "FR"),
    (r"\b(spain|madrid|barcelona)\b", "ES"),
    (r"\b(switzerland|zurich|zürich|geneva|basel)\b", "CH"),
    (r"\b(austria|vienna|wien)\b", "AT"),
    (r"\b(poland|warsaw|krakow|kraków)\b", "PL"),
    (r"\b(sweden|stockholm)\b", "SE"),
    (r"\b(canada|toronto|vancouver|montreal)\b", "CA"),
    (r"\b(singapore)\b", "SG"),
    (r"\b(australia|sydney|melbourne)\b", "AU"),
    (r"\b(japan|tokyo)\b", "JP"),
    (r"\b(usa|united states|u\.s\.|new york|san francisco|seattle|austin|boston|chicago|"
     r"los angeles|denver|atlanta|washington)\b|,\s?(ca|ny|wa|tx|ma|il|co|ga|dc|nc|va|fl)\b", "US"),
]


def job_id(source: str, external_id: str) -> str:
    return hashlib.sha1(f"{source}:{external_id}".encode()).hexdigest()[:12]


def _key(*parts: str) -> str:
    joined = "|".join(re.sub(r"[^a-z0-9äöüß]+", " ", p.lower()).strip() for p in parts)
    return hashlib.sha1(joined.encode()).hexdigest()


def dedupe_key(company: str, title: str) -> str:
    return _key(company, re.sub(r"\(.*?\)", "", title))


def guess_seniority(title: str, level: str | None = None) -> str:
    text = f"{title} {level or ''}".lower()
    if re.search(r"\b(intern|internship|praktik\w*|werkstudent\w*|working student|trainee|apprentice|azubi)\b", text):
        return "intern"
    if re.search(r"\b(lead|principal|staff|head of|director|vp|vice president|chief|leiter\w*)\b", text):
        return "lead"
    if re.search(r"\b(senior|sr\.?|expert|experienced)\b", text):
        return "senior"
    if re.search(r"\b(junior|jr\.?|entry[- ]level|graduate|associate|berufseinsteiger\w*)\b", text):
        return "junior"
    return "mid"


def guess_workplace(raw: RawJob, description: str) -> str:
    declared = (raw.workplace or "").lower()
    if declared in ("remote", "hybrid"):
        return declared
    if declared in ("on-site", "onsite"):
        return "onsite"
    surface = f"{raw.title} {raw.location}".lower()
    head = description[:3000].lower()
    if raw.remote or re.search(r"\b(remote|home ?office|work from home|anywhere|worldwide)\b", surface):
        return "hybrid" if re.search(r"\bhybrid\b", surface) else "remote"
    if re.search(r"\b(fully|100 ?%|full)[- ]remote\b|remote[- ]first", head):
        return "remote"
    if re.search(r"\bhybrid\w*\b", f"{surface} {head}"):
        return "hybrid"
    return "onsite" if raw.location else "unknown"


def guess_employment(raw: RawJob) -> str:
    text = " ".join([raw.title, *raw.employment_types]).lower().replace("_", " ").replace("-", " ")
    if re.search(r"werkstudent|working student", text):
        return "working_student"
    if re.search(r"\b(intern|internship|praktik\w*)\b", text):
        return "internship"
    if re.search(r"part ?time|teilzeit|minijob", text):
        return "part_time"
    if re.search(r"\b(contract|contractor|freelance\w*|temporary|befristet)\b", text):
        return "contract"
    return "full_time" if (raw.title or raw.employment_types) else "unknown"


def guess_country(raw: RawJob) -> str | None:
    if raw.country and len(raw.country) == 2:
        return raw.country.upper()
    location = raw.location.lower()
    for pattern, code in _COUNTRY_HINTS:
        if re.search(pattern, location):
            return code
    return None


_SALARY = re.compile(
    r"(?P<cur>[$€£]|usd|eur|gbp)\s?(?P<a>\d{1,3}(?:[.,]\d{3})+|\d{2,3}(?:[.,]\d)?)\s?(?P<ak>k)?"
    r"\s?(?:-|–|—|to|bis)\s?(?:[$€£]|usd|eur|gbp)?\s?(?P<b>\d{1,3}(?:[.,]\d{3})+|\d{2,3}(?:[.,]\d)?)\s?(?P<bk>k)?",
    re.IGNORECASE,
)
_CURRENCY = {"$": "USD", "€": "EUR", "£": "GBP", "usd": "USD", "eur": "EUR", "gbp": "GBP"}


def _amount(number: str, k: str | None) -> float:
    if k:
        return float(number.replace(",", ".")) * 1000
    return float(re.sub(r"[.,]", "", number))


def parse_salary(text: str) -> tuple[float, float, str] | None:
    """Find an annual salary range. Hourly or monthly figures are ignored by the bounds."""
    for match in _SALARY.finditer(text or ""):
        try:
            low = _amount(match["a"], match["ak"] or match["bk"])
            high = _amount(match["b"], match["bk"])
        except ValueError:
            continue
        if 15_000 <= low <= high <= 1_500_000:
            return low, high, _CURRENCY[match["cur"].lower()]
    return None


def rule_facts(description: str, lang: str) -> dict[str, Any]:
    lower = description.lower()
    if re.search(r"\b(no|not|unable to|cannot|can't|without)\b[^.\n]{0,40}\b(visa|sponsor\w*)", lower):
        visa = "no"
    elif re.search(r"visa sponsorship|sponsor (your )?(work )?visa|relocation (support|assistance|package)", lower):
        visa = "yes"
    else:
        visa = "unknown"
    german = lang == "de" or bool(
        re.search(
            r"(fluent|fluency|native|excellent|very good|proficien\w+|business[- ]level|c1|c2|"
            r"fließend\w*|verhandlungssicher\w*|sehr gute)[^.\n]{0,40}(german|deutsch)|"
            r"(german|deutsch)\w*[^.\n]{0,25}(required|is a must|mandatory|fluent|c1|c2|erforderlich)",
            lower,
        )
    )
    years = None
    match = re.search(r"(\d{1,2})\s?\+?\s?(?:-\s?\d{1,2}\s?)?(?:years?|yrs|jahre)[^.\n]{0,30}(experience|erfahrung)", lower)
    if match and 0 < int(match[1]) <= 20:
        years = int(match[1])
    return {"visa_sponsorship": visa, "german_required": german, "years_experience_min": years}


def _block_key(block: str) -> str:
    return re.sub(r"\W+", " ", block.lower()).strip()


def find_boilerplate(descriptions: list[str]) -> frozenset[str]:
    """Paragraphs one employer repeats across its postings ("About us", EEO statements, perks).

    Given every description from a single company in this run, a paragraph that shows up
    in at least 40% of them (and at least 3) is boilerplate. It says nothing about the
    role, yet it would otherwise be chunked and embedded once per posting, flood retrieval
    with identical passages and credit every job with the skills the company blurb names.
    """
    if len(descriptions) < 4:
        return frozenset()
    counts: dict[str, int] = {}
    for description in descriptions:
        blocks = {_block_key(b) for b in description.split("\n\n") if len(b) >= 60 and not b.startswith("## ")}
        for key in blocks:
            counts[key] = counts.get(key, 0) + 1
    threshold = max(3, -(-len(descriptions) * 2 // 5))
    return frozenset(key for key, n in counts.items() if n >= threshold)


def strip_boilerplate(description: str, boilerplate: frozenset[str]) -> str:
    """The role-specific part of a posting: boilerplate paragraphs and emptied headings removed."""
    if not boilerplate:
        return description
    kept: list[str] = []
    for block in description.split("\n\n"):
        if _block_key(block) in boilerplate:
            continue
        if block.startswith("## ") and kept and kept[-1].startswith("## "):
            kept[-1] = block  # the previous heading lost all its content
            continue
        kept.append(block)
    while kept and kept[-1].startswith("## "):
        kept.pop()
    body = "\n\n".join(kept).strip()
    return body if len(body) >= 200 else description  # never strip a posting down to nothing


def normalize(
    raw: RawJob, *, description: str | None = None, boilerplate: frozenset[str] = frozenset()
) -> dict[str, Any]:
    if description is None:
        description = html_to_text(raw.description_html)
    body = strip_boilerplate(description, boilerplate)
    lang = detect_language(body or raw.title)
    # Blank out the employer's own name: every Datadog posting says "Datadog", and that
    # is the company, not a required skill.
    skill_text = f"{raw.title}\n{body}"
    if len(raw.company.strip()) >= 3:
        skill_text = re.sub(re.escape(raw.company.strip()), " ", skill_text, flags=re.IGNORECASE)
    skills = merge_skills(extract_skills(skill_text), [], limit=24)
    salary = (raw.salary_min, raw.salary_max, raw.salary_currency)
    if not (raw.salary_min and raw.salary_max):
        found = parse_salary(raw.salary_text or "") or parse_salary(description)
        salary = found if found else (None, None, None)
    title = re.sub(r"\s+", " ", raw.title).strip()
    company = re.sub(r"\s+", " ", raw.company).strip()
    location = re.sub(r"\s+", " ", raw.location).strip()
    return {
        "id": job_id(raw.source, raw.external_id),
        "source": raw.source,
        "external_id": raw.external_id,
        "url": raw.url,
        "title": title,
        "company": company,
        "company_logo": raw.company_logo,
        "location": location,
        "country": guess_country(raw),
        "workplace": guess_workplace(raw, description),
        "employment_type": guess_employment(raw),
        "seniority": guess_seniority(title, raw.level),
        "lang": lang,
        "salary_min": salary[0],
        "salary_max": salary[1],
        "salary_currency": salary[2],
        "skills": skills,
        "skills_text": " ".join(skills),
        "tags": [t.strip() for t in raw.tags if t and t.strip()][:12],
        "summary": first_sentences(body),
        "description": description,
        "body": body,
        "facts": rule_facts(description, lang),
        "enriched_by": "rules",
        "posted_at": raw.posted_at,
        "content_hash": _key(title, company, location, description),
        # The same role syndicated to several boards, or opened in several cities, collapses
        # to one result at query time (the card lists the other locations).
        "dedupe_key": dedupe_key(company, title),
    }


def job_document(job: Any) -> str:
    """The text embedded as the job-level vector (used for matching and 'similar jobs')."""
    facets = ", ".join(x for x in (job.location, job.workplace, job.seniority, job.employment_type) if x)
    return (
        f"{job.title} at {job.company}\n{facets}\n"
        f"Skills: {', '.join(job.skills or [])}\n{job.summary}\n\n{(job.body or job.description or '')[:3500]}"
    )


def chunk_document(job: Any, heading: str, text: str) -> str:
    """Contextual chunk: each passage carries the job it belongs to, so it embeds unambiguously."""
    head = f"{job.title} at {job.company} ({job.location or job.workplace})"
    return f"{head}\n{heading + chr(10) if heading else ''}{text}"
