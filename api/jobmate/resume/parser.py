"""Résumé file → text → structured profile."""

from __future__ import annotations

import io
import re
from datetime import datetime

from ..llm import LLM, LLMUnavailable
from ..prompts import PROFILE_RESUME, wrap_untrusted
from ..schemas import CandidateProfile
from ..skills import extract_skills, merge_skills
from ..textutil import normalize_ws


class ResumeError(ValueError):
    pass


def extract_text(filename: str, data: bytes) -> str:
    name = filename.lower()
    try:
        if name.endswith(".pdf") or data[:5] == b"%PDF-":
            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted:
                raise ResumeError("This PDF is password-protected. Export an unlocked copy and try again.")
            text = "\n\n".join((page.extract_text() or "") for page in reader.pages[:12])
        elif name.endswith(".docx"):
            from docx import Document

            doc = Document(io.BytesIO(data))
            parts = [p.text for p in doc.paragraphs]
            for table in doc.tables:
                for row in table.rows:
                    parts.append(" | ".join(cell.text for cell in row.cells))
            text = "\n".join(parts)
        elif name.endswith((".txt", ".md")):
            text = data.decode("utf-8", errors="replace")
        else:
            raise ResumeError("Unsupported file type. Upload a PDF, DOCX, TXT or MD file.")
    except ResumeError:
        raise
    except Exception as exc:
        raise ResumeError(f"Could not read that file ({type(exc).__name__}).") from exc

    text = normalize_ws(text.replace("\x00", ""))
    if len(text) < 200:
        raise ResumeError(
            "Very little text could be extracted. If this is a scanned PDF, export a text-based one."
        )
    return text[:40000]


def rule_profile(text: str) -> CandidateProfile:
    """Key-less fallback: skills from the taxonomy, a headline from the first lines."""
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    skills = extract_skills(text, limit=30)
    first = lines[0] if lines else ""
    name = first if 1 < len(first.split()) <= 4 and not re.search(r"[@\d]", first) else None
    years = None
    spans = [int(y) for y in re.findall(r"\b(20[0-2]\d|19[89]\d)\b", text)]
    if spans and re.search(r"\b(present|current|now|today|heute|aktuell)\b", text, re.I):
        spans.append(datetime.now().year)
    if len(spans) >= 2:
        years = float(min(25, max(spans) - min(spans)))
    title = next(
        (
            ln
            for ln in lines[1:8]
            if re.search(r"engineer|developer|scientist|analyst|manager|designer|consultant|student", ln, re.I)
            and len(ln) < 80
        ),
        "",
    )
    top = ", ".join(skills[:4])
    headline = " · ".join(p for p in (title, f"{years:.0f} yrs" if years else "", top) if p) or "Candidate"
    role_hint = title or (f"{skills[0]} developer" if skills else "software engineer")
    return CandidateProfile(
        full_name=name,
        headline=headline[:140],
        # The first real sentence, not the contact block at the top.
        summary=next((ln for ln in lines[1:15] if len(ln) >= 60 and "@" not in ln and not ln.startswith("-")), "")[:400],
        years_experience=years,
        skills=skills,
        roles=[],
        education=[],
        languages=[s for s in skills if s in ("English", "German", "French", "Spanish")],
        suggested_queries=[
            f"{role_hint} {' '.join(skills[:2])}".strip(),
            f"remote {role_hint}".strip(),
            f"{' '.join(skills[:3])} roles in Germany".strip(),
        ],
    )


def build_profile(llm: LLM, text: str) -> tuple[CandidateProfile, str]:
    """Returns (profile, who built it)."""
    try:
        profile = llm.parse(
            CandidateProfile,
            kind="profile_resume",
            instructions=PROFILE_RESUME,
            user=wrap_untrusted("resume", text[:24000]),
            fast=False,
        )
        # Canonicalise so résumé skills and job skills compare like-for-like.
        profile.skills = merge_skills(profile.skills, extract_skills(text, limit=30), limit=36)
        return profile, llm.settings.chat_model
    except LLMUnavailable:
        return rule_profile(text), "rules"


def profile_document(profile: CandidateProfile, text: str) -> str:
    """Text embedded as the candidate vector: distilled profile first, raw résumé after."""
    roles = "; ".join(f"{r.title} at {r.company}" for r in profile.roles[:5])
    return (
        f"{profile.headline}\n{profile.summary}\nSkills: {', '.join(profile.skills)}\n"
        f"Experience: {roles}\n\n{text[:5000]}"
    )
