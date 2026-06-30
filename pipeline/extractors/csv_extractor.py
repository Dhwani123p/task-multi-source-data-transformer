"""Structured source: recruiter CSV export. Direct column->field mapping,
so extraction_method is always "direct" and doc_position "explicit_field" --
the highest-trust tier, per the confidence formula in arbitration.py."""

from __future__ import annotations

import csv
import logging
from pathlib import Path

from ..models import Claim

logger = logging.getLogger(__name__)

# Our canonical field name -> accepted CSV header variants (lowercased).
_COLUMN_MAP = {
    "full_name": ["name", "full_name", "candidate_name"],
    "emails": ["email", "emails", "email_address"],
    "phones": ["phone", "phones", "phone_number"],
    "links.linkedin": ["current_company", "company"],  # placeholder, see below
}

_FIELD_ALIASES = {
    "name": "full_name",
    "full_name": "full_name",
    "candidate_name": "full_name",
    "email": "emails",
    "emails": "emails",
    "email_address": "emails",
    "phone": "phones",
    "phones": "phones",
    "phone_number": "phones",
    "current_company": "experience.company",
    "title": "experience.title",
    "job_title": "experience.title",
}


def extract(path: Path, source_id: str) -> list[Claim]:
    """Parse a recruiter CSV export into Claims. Never raises: a missing
    file, empty file, or header-less CSV logs a warning and returns []."""
    if not path or not Path(path).exists():
        logger.warning("csv_extractor: file not found: %s", path)
        return []

    try:
        text = Path(path).read_text(encoding="utf-8", errors="ignore")
        reader = csv.DictReader(text.splitlines())
        if not reader.fieldnames:
            logger.warning("csv_extractor: no header row in %s", path)
            return []

        header_map = {h.strip().lower(): h for h in reader.fieldnames}
        claims: list[Claim] = []

        for row_idx, row in enumerate(reader):
            for header_lower, canonical_field in _FIELD_ALIASES.items():
                actual_header = header_map.get(header_lower)
                if not actual_header:
                    continue
                value = (row.get(actual_header) or "").strip()
                if not value:
                    continue
                claims.append(
                    Claim(
                        value=value,
                        target_field=canonical_field,
                        extraction_method="direct",
                        source_id=f"{source_id}:row{row_idx}",
                        source_type="structured",
                        doc_position="explicit_field",
                        raw_text_snippet=value[:120],
                    )
                )
        return claims
    except (OSError, csv.Error) as exc:
        logger.warning("csv_extractor: failed to parse %s: %s", path, exc)
        return []
