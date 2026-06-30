"""Unstructured source: recruiter notes (.txt), free text. Lowest-trust
extraction tier across the board -- no section structure to anchor on, so
everything is "heuristic"/"free_prose"."""

from __future__ import annotations

import logging
import re
from pathlib import Path

from ..models import Claim

logger = logging.getLogger(__name__)

_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE_RE = re.compile(r"(\+?\d[\d\-.\s()]{7,}\d)")
_EMAIL_TRAILING_PUNCT = ".,;:!?)]'\""


def _clean_email(raw: str) -> str:
    """Strip sentence-ending punctuation a regex match can pick up when an
    email sits at the end of a sentence (e.g. "...reach me at a@b.com.").
    Without this, "a@b.com" and "a@b.com." normalize to different strings
    and the same person gets split into two identity-resolution groups."""
    return raw.rstrip(_EMAIL_TRAILING_PUNCT)


def extract(path: Path, source_id: str) -> list[Claim]:
    """Parse a recruiter notes .txt file into Claims. Never raises: a
    missing or empty file logs a warning and returns []."""
    if not path or not Path(path).exists():
        logger.warning("notes_extractor: file not found: %s", path)
        return []

    try:
        text = Path(path).read_text(encoding="utf-8", errors="ignore")
    except OSError as exc:
        logger.warning("notes_extractor: failed to read %s: %s", path, exc)
        return []

    if not text.strip():
        logger.warning("notes_extractor: empty file %s", path)
        return []

    claims: list[Claim] = []

    for email in {_clean_email(e) for e in _EMAIL_RE.findall(text)}:
        claims.append(
            Claim(
                value=email,
                target_field="emails",
                extraction_method="regex_section",
                source_id=source_id,
                source_type="unstructured",
                doc_position="free_prose",
                raw_text_snippet=email,
            )
        )
    for phone in set(m.strip() for m in _PHONE_RE.findall(text)):
        if sum(c.isdigit() for c in phone) >= 7:
            claims.append(
                Claim(
                    value=phone,
                    target_field="phones",
                    extraction_method="regex_section",
                    source_id=source_id,
                    source_type="unstructured",
                    doc_position="free_prose",
                    raw_text_snippet=phone,
                )
            )

    # Whole-note text is kept as a low-confidence headline candidate only if
    # nothing else claims headline -- recruiter notes often contain a
    # one-line impression ("Strong backend candidate, 5 YOE") that's useful
    # context but should never outrank a real headline field.
    first_line = next((l.strip() for l in text.splitlines() if l.strip()), None)
    if first_line and not _EMAIL_RE.search(first_line) and not _PHONE_RE.search(first_line):
        claims.append(
            Claim(
                value=first_line,
                target_field="headline",
                extraction_method="heuristic",
                source_id=source_id,
                source_type="unstructured",
                doc_position="free_prose",
                raw_text_snippet=first_line[:120],
            )
        )

    return claims
