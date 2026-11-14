"""Query understanding: free text → semantic query + structured filters.

With an OpenAI key this is one structured-output call to the fast model. Without one (or
if the call fails) a rule-based parser produces the same `ParsedQuery` shape, so the
retriever never knows the difference.
"""

from __future__ import annotations

import re
from functools import lru_cache

from ..ingest.normalize import _COUNTRY_HINTS
from ..llm import LLMUnavailable, get_llm
from ..prompts import UNDERSTAND_QUERY
from ..schemas import ParsedQuery, SearchFilters
from ..skills import extract_skills

_CITIES = (
    "berlin|munich|münchen|hamburg|frankfurt|cologne|köln|stuttgart|düsseldorf|leipzig|dresden|"
    "london|dublin|amsterdam|paris|madrid|barcelona|zurich|zürich|vienna|wien|warsaw|stockholm|"
    "bangalore|bengaluru|mumbai|hyderabad|pune|chennai|delhi|new york|san francisco|seattle|"
    "austin|boston|toronto|singapore|sydney|tokyo"
)
_NOISE = set(
    "a an the in at for of and or to with on near around jobs job roles role positions position "
    "openings work working that which do dont don't not no need needs require requires required "
    "requiring me my i want looking find show without only speaking using who where are is any "
    "some company companies posted this last week month today recent recently new latest "
    "english german deutsch based someone somebody something keep our up out can could would should "
    "have has be been am was it its they them their there here how what when why from by as if "
    "so than then too very just also more most other into over under about like get got make "
    "help helps please hi hello thanks you your we us he she his her these those all both each "
    "few many much own same such will shall may might must doesn't isn't aren't won't can't "
    "which fit fits fitting suit suits best good great top resume résumé cv profile background "
    "apply applying tell give list compare recommend suggest should could".split()
)


_GENERIC_TITLE_WORDS = {
    "engineer", "engineering", "developer", "development", "manager", "specialist", "associate",
    "consultant", "expert", "professional", "entwickler", "software",
}  # fmt: skip


def rule_parse(query: str) -> ParsedQuery:
    q = query.strip()
    lower = q.lower()

    workplace = None
    if re.search(r"\b(remote|home ?office|work from home|wfh)\b", lower):
        workplace = "remote"
    elif re.search(r"\bhybrid\b", lower):
        workplace = "hybrid"
    elif re.search(r"\b(on-?site|in[- ]office|vor ort)\b", lower):
        workplace = "onsite"

    seniority = None
    for level, pattern in (
        ("intern", r"\b(intern|internship|praktikum|trainee)\b"),
        ("lead", r"\b(lead|principal|staff|head of|director)\b"),
        ("senior", r"\b(senior|sr)\b"),
        ("junior", r"\b(junior|jr|entry[- ]level|graduate|new grad)\b"),
        ("mid", r"\b(mid[- ]level|mid)\b"),
    ):
        if re.search(pattern, lower):
            seniority = level
            break

    employment = None
    for kind, pattern in (
        ("working_student", r"werkstudent|working student"),
        ("internship", r"\b(internship|praktikum)\b"),
        ("part_time", r"part[- ]?time|teilzeit"),
        ("contract", r"\b(contract|freelance|contractor)\b"),
        ("full_time", r"full[- ]?time|vollzeit"),
    ):
        if re.search(pattern, lower):
            employment = kind
            break

    english_only = (
        True
        if re.search(
            r"(no|without|don'?t (need|require|speak)|not? requir\w+)\s+(any\s+)?german|english[- ](only|speaking)|"
            r"in english\b|ohne deutsch",
            lower,
        )
        else None
    )

    max_age = None
    if re.search(r"\b(today|24 ?h|last day)\b", lower):
        max_age = 1
    elif re.search(r"\b(this week|last week|past week|recent(ly)?|new|latest)\b", lower):
        max_age = 7
    elif re.search(r"\b(this month|last month|past month)\b", lower):
        max_age = 30

    city = re.search(rf"\b({_CITIES})\b", lower)
    location = city.group(1).title() if city else None
    country = None
    for pattern, code in _COUNTRY_HINTS:
        if re.search(pattern, lower):
            country = code
            break

    skills = extract_skills(q)
    # The role phrase: what is left once filter words, places and levels are removed.
    stripped = re.sub(rf"\b({_CITIES})\b", " ", lower)
    stripped = re.sub(
        r"\b(remote|hybrid|on-?site|senior|sr|junior|jr|lead|principal|staff|intern|internship|"
        r"full[- ]?time|part[- ]?time|contract|freelance|werkstudent|working student|germany|"
        r"deutschland|india|usa|uk|europe|worldwide)\b",
        " ",
        stripped,
    )
    words = [
        w.strip(".-/")
        for w in re.findall(r"[a-zäöüß0-9+#./'’-]+", stripped)
        if w not in _NOISE and "'" not in w and "’" not in w and len(w.strip(".-/")) > 1
    ]
    # Split what is left into the role ("data engineer") and tools ("spark", "kafka"): tools
    # are matched through `skills`, so they must not blur the role phrase.
    role_words = [w for w in words if not extract_skills(w)]
    # Any term may match and more matches rank higher. A short phrase is probably a job
    # title, so it is also matched whole; words that appear in half of all titles
    # ("engineer") are only allowed to match as part of that phrase.
    phrase = [" ".join(role_words)] if 2 <= len(role_words) <= 4 else []
    singles = [w for w in role_words if w not in _GENERIC_TITLE_WORDS] or role_words
    keywords = list(dict.fromkeys([*phrase, *singles]))
    if english_only:
        skills = [s for s in skills if s != "German"]
    # Embed the role, not the filter words: "remote", "Berlin" and "no German" are applied as
    # filters, and leaving them in drags unrelated postings that merely mention them.
    semantic = " ".join(dict.fromkeys([*words, *(s.lower() for s in skills)])) if words else q
    return ParsedQuery(
        semantic_query=semantic,
        keywords=keywords[:6],
        skills=skills[:8],
        location=location,
        country=country,
        workplace=workplace,
        seniority=seniority,
        employment_type=employment,
        english_only=english_only,
        max_age_days=max_age,
    )


@lru_cache(maxsize=512)
def _understand_cached(query: str, model: str) -> tuple[ParsedQuery, str]:
    llm = get_llm()
    try:
        parsed = llm.parse(ParsedQuery, kind="understand_query", instructions=UNDERSTAND_QUERY, user=query)
        if not parsed.semantic_query.strip():
            parsed.semantic_query = query
        return parsed, model
    except LLMUnavailable:
        return rule_parse(query), "rules"


def understand(query: str, *, use_llm: bool = True) -> tuple[ParsedQuery, str]:
    """Returns (parsed query, who parsed it: model name or 'rules')."""
    llm = get_llm()
    if use_llm and llm.enabled:
        parsed, by = _understand_cached(query.strip(), llm.settings.fast_model)
        return parsed.model_copy(deep=True), by
    return rule_parse(query), "rules"


_INFERABLE = {"workplace", "employment_type", "country", "location", "english_only", "max_age_days"}


def merge_filters(
    parsed: ParsedQuery | None, explicit: SearchFilters, ignore: list[str] | None = None
) -> SearchFilters:
    """UI filters win; parsed-query constraints fill whatever the user left unset.

    `ignore` names inferred filters the user dismissed, so they are not re-applied.
    """
    merged = explicit.model_copy(deep=True)
    if parsed is None:
        return merged
    dismissed = _INFERABLE & set(ignore or [])
    if dismissed:
        parsed = parsed.model_copy(update=dict.fromkeys(dismissed))
    if not merged.workplace and parsed.workplace:
        merged.workplace = [parsed.workplace]
    # Seniority stays a ranking signal, not a filter: titles omit it too often ("Data Engineer"
    # for a senior role) for a hard cut to be safe. The UI offers it as a one-click refinement.
    if not merged.employment_type and parsed.employment_type:
        merged.employment_type = [parsed.employment_type]
    if merged.country is None and parsed.country:
        merged.country = parsed.country.upper()[:2]
    if merged.location is None and parsed.location:
        merged.location = parsed.location
    if merged.english_only is None and parsed.english_only:
        merged.english_only = True
    if merged.max_age_days is None and parsed.max_age_days:
        merged.max_age_days = parsed.max_age_days
    return merged
