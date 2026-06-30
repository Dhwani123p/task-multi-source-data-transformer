"""Unstructured source: resume PDF/DOCX prose. Uses regex on recognizable
section headers (Skills:, Experience:, Education:) plus a few cross-cutting
regexes (email, phone) over the whole document. No ML/NER -- deterministic
regex + the skills taxonomy only, per the brief.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

import pdfplumber
from docx import Document

from ..models import Claim

logger = logging.getLogger(__name__)

_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE_RE = re.compile(r"(\+?\d[\d\-.\s()]{7,}\d)")
_EMAIL_TRAILING_PUNCT = ".,;:!?)]'\""


def _clean_email(raw: str) -> str:
    """Strip sentence-ending punctuation a regex match can pick up when an
    email sits at the end of a sentence -- see notes_extractor._clean_email
    for why this matters for identity resolution."""
    return raw.rstrip(_EMAIL_TRAILING_PUNCT)


_SECTION_HEADERS = {
    "skills": re.compile(r"^\s*(skills|technical skills)\s*:?\s*$", re.IGNORECASE),
    "experience": re.compile(r"^\s*(experience|work experience|employment)\s*:?\s*$", re.IGNORECASE),
    "education": re.compile(r"^\s*(education)\s*:?\s*$", re.IGNORECASE),
}


def _read_pdf_text(path: Path) -> str:
    text_parts = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            extracted = page.extract_text()
            if extracted:
                text_parts.append(extracted)
    return "\n".join(text_parts)


def _read_docx_text(path: Path) -> str:
    doc = Document(path)
    return "\n".join(p.text for p in doc.paragraphs)


def _split_sections(lines: list[str]) -> dict[str, list[str]]:
    """Group lines under the most recent recognized section header. Lines
    before any header go under "header" (used for name/contact-block info)."""
    sections: dict[str, list[str]] = {"header": []}
    current = "header"
    for line in lines:
        matched = None
        for name, pattern in _SECTION_HEADERS.items():
            if pattern.match(line):
                matched = name
                break
        if matched:
            current = matched
            sections.setdefault(current, [])
            continue
        sections.setdefault(current, []).append(line)
    return sections


def extract(path: Path, source_id: str) -> list[Claim]:
    """Parse a resume PDF or DOCX into Claims. Never raises: unreadable/
    corrupt files, password-protected PDFs, and empty documents all log a
    warning and return []."""
    if not path or not Path(path).exists():
        logger.warning("resume_extractor: file not found: %s", path)
        return []

    suffix = Path(path).suffix.lower()
    try:
        if suffix == ".pdf":
            text = _read_pdf_text(path)
        elif suffix == ".docx":
            text = _read_docx_text(path)
        else:
            logger.warning("resume_extractor: unsupported extension %s", path)
            return []
    except Exception as exc:  # pdfplumber/docx raise varied, library-specific errors
        logger.warning("resume_extractor: failed to read %s: %s", path, exc)
        return []

    if not text.strip():
        logger.warning("resume_extractor: no extractable text in %s", path)
        return []

    lines = [l.strip() for l in text.splitlines() if l.strip()]
    sections = _split_sections(lines)
    claims: list[Claim] = []

    # Contact block (header section + whole doc as fallback): email/phone via
    # regex, doc_position="explicit_field" since these sit in a contact
    # block, not buried in prose.
    header_text = "\n".join(sections.get("header", lines[:8]))
    for email in {_clean_email(e) for e in _EMAIL_RE.findall(header_text)}:
        claims.append(
            Claim(
                value=email,
                target_field="emails",
                extraction_method="regex_section",
                source_id=source_id,
                source_type="unstructured",
                doc_position="explicit_field",
                raw_text_snippet=email,
            )
        )
    for phone in set(m.strip() for m in _PHONE_RE.findall(header_text)):
        if sum(c.isdigit() for c in phone) >= 7:  # filter out short numeric noise
            claims.append(
                Claim(
                    value=phone,
                    target_field="phones",
                    extraction_method="regex_section",
                    source_id=source_id,
                    source_type="unstructured",
                    doc_position="explicit_field",
                    raw_text_snippet=phone,
                )
            )

    # Full name: best-effort heuristic -- first non-empty line of the doc,
    # if it doesn't look like an email/phone/section header. Low-trust by
    # design (doc_position="free_prose"); arbitration will rarely let this
    # win against a structured source's full_name claim.
    if lines and not _EMAIL_RE.search(lines[0]) and not _PHONE_RE.search(lines[0]):
        claims.append(
            Claim(
                value=lines[0],
                target_field="full_name",
                extraction_method="heuristic",
                source_id=source_id,
                source_type="unstructured",
                doc_position="free_prose",
                raw_text_snippet=lines[0],
            )
        )

    # Skills section: split on commas/bullets/pipes into tokens.
    skills_text = " ".join(sections.get("skills", []))
    for token in re.split(r"[,|•·;/]", skills_text):
        token = token.strip()
        if token:
            claims.append(
                Claim(
                    value=token,
                    target_field="skills",
                    extraction_method="regex_section",
                    source_id=source_id,
                    source_type="unstructured",
                    doc_position="named_section",
                    raw_text_snippet=token,
                )
            )

    # Experience section: treated as free prose, one claim per line, parsed
    # downstream isn't attempted here -- structured date/company splitting
    # from arbitrary resume prose is unreliable without NER, which is out of
    # scope. We surface the raw lines as low-confidence summary claims.
    exp_lines = sections.get("experience", [])
    if exp_lines:
        claims.append(
            Claim(
                value="\n".join(exp_lines),
                target_field="experience.summary_block",
                extraction_method="heuristic",
                source_id=source_id,
                source_type="unstructured",
                doc_position="named_section",
                raw_text_snippet=exp_lines[0][:120],
            )
        )

    edu_lines = sections.get("education", [])
    if edu_lines:
        claims.append(
            Claim(
                value="\n".join(edu_lines),
                target_field="education.summary_block",
                extraction_method="heuristic",
                source_id=source_id,
                source_type="unstructured",
                doc_position="named_section",
                raw_text_snippet=edu_lines[0][:120],
            )
        )

    return claims
