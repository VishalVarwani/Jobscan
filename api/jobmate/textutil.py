"""Plain-text helpers: HTML → structured text, language guess, chunking."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from html.parser import HTMLParser

_BLOCK = {"p", "div", "section", "article", "br", "tr", "table", "ul", "ol", "header", "footer"}
_HEADING = {"h1", "h2", "h3", "h4", "h5", "h6"}
_SKIP = {"script", "style", "noscript", "iframe", "svg", "form", "button"}


class _Extractor(HTMLParser):
    """Turns job-board HTML into lightweight markdown: `## heading`, `- bullet`, paragraphs.

    We never store or render third-party HTML: postings are untrusted input, and the
    structured text is what gets chunked, embedded and shown.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self._skip = 0
        self._heading = False
        self._bold_line = False

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in _SKIP:
            self._skip += 1
        elif tag in _HEADING:
            self.out.append("\n\n## ")
            self._heading = True
        elif tag == "li":
            self.out.append("\n- ")
        elif tag in _BLOCK:
            self.out.append("\n\n" if tag != "br" else "\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP:
            self._skip = max(0, self._skip - 1)
        elif tag in _HEADING:
            self.out.append("\n\n")
            self._heading = False
        elif tag in _BLOCK or tag == "li":
            self.out.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.out.append(data if not self._heading else data.replace("\n", " "))


def html_to_text(raw: str | None) -> str:
    if not raw:
        return ""
    # Some feeds (Greenhouse) double-escape their HTML.
    if "&lt;" in raw and "<" not in raw[:200]:
        raw = html.unescape(raw)
    if "<" not in raw:
        return normalize_ws(html.unescape(raw))
    parser = _Extractor()
    try:
        parser.feed(raw)
        parser.close()
    except Exception:
        return normalize_ws(re.sub(r"<[^>]+>", " ", raw))
    text = "".join(parser.out)
    # A paragraph that is only a short bold-looking line is almost always a section title.
    lines = []
    for line in text.split("\n"):
        stripped = line.strip()
        if (
            stripped
            and not stripped.startswith(("- ", "## "))
            and len(stripped) <= 60
            and stripped.endswith(":")
        ):
            stripped = "## " + stripped.rstrip(":")
        lines.append(stripped)
    return normalize_ws("\n".join(lines))


def normalize_ws(text: str) -> str:
    text = text.replace("\xa0", " ").replace("​", "")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r" ?\n ?", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"(##\s*){2,}", "## ", text)
    return text.strip()


_DE = set(
    "und der die das mit für wir sie ist nicht ein eine von zu den dem im auf als auch bei oder "
    "sowie deine dein unser unsere du ihr werden wird haben über uns dich aufgaben kenntnisse "
    "erfahrung bieten suchen zum zur bist".split()
)
_EN = set(
    "the and with for you our are will have this that your from we is of to in as be on or an "
    "experience team work about role skills what who".split()
)


def detect_language(text: str) -> str:
    """Cheap stop-word vote between German and English, the two languages in our sources."""
    words = re.findall(r"[a-zäöüß]+", text[:4000].lower())
    if not words:
        return "en"
    de = sum(w in _DE for w in words)
    en = sum(w in _EN for w in words)
    return "de" if de > en * 1.2 else "en"


@dataclass(frozen=True)
class Chunk:
    heading: str
    text: str


def chunk_text(text: str, *, target_words: int = 170, overlap_words: int = 30) -> list[Chunk]:
    """Heading-aware chunking.

    Job posts have strong section structure ("What you'll do", "Requirements", …), so we
    split on headings first and only window within a section when it is long. Every chunk
    keeps its heading, which makes retrieved evidence self-describing.
    """
    sections: list[tuple[str, list[str]]] = [("", [])]
    for line in text.split("\n"):
        if line.startswith("## "):
            sections.append((line[3:].strip(), []))
        elif line.strip():
            sections[-1][1].append(line.strip())

    chunks: list[Chunk] = []
    for heading, lines in sections:
        words = " \n ".join(lines).split(" ")
        words = [w for w in words if w]
        if len(words) < 8 and not heading:
            continue
        if len(words) <= target_words * 1.3:
            body = _join(words)
            if body:
                chunks.append(Chunk(heading, body))
            continue
        step = target_words - overlap_words
        for start in range(0, len(words), step):
            window = words[start : start + target_words]
            if len(window) < 25 and start > 0:
                break
            chunks.append(Chunk(heading, _join(window)))

    # Merge tiny neighbours so we do not embed three-word fragments.
    merged: list[Chunk] = []
    for chunk in chunks:
        if merged and len(chunk.text.split()) < 25 and len(merged[-1].text.split()) < target_words:
            prev = merged[-1]
            joiner = f"\n{chunk.heading}: " if chunk.heading else "\n"
            merged[-1] = Chunk(prev.heading, prev.text + joiner + chunk.text)
        else:
            merged.append(chunk)
    return merged


def _join(words: list[str]) -> str:
    return re.sub(r" ?\n ?", "\n", " ".join(words)).strip()


def first_sentences(text: str, max_chars: int = 280) -> str:
    """Fallback summary: the first real paragraph, trimmed at a sentence boundary."""
    for para in text.split("\n\n"):
        para = para.strip()
        if para.startswith("## ") or len(para) < 60:
            continue
        para = re.sub(r"\s+", " ", para.replace("\n- ", " • ").lstrip("- "))
        if len(para) <= max_chars:
            return para
        cut = para[:max_chars]
        end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
        return cut[: end + 1] if end > 80 else cut.rsplit(" ", 1)[0] + "…"
    return re.sub(r"\s+", " ", text[:max_chars]).strip()
