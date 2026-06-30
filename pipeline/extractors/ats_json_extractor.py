"""Structured source: ATS JSON blob, semi-structured with its own field
names that do NOT match ours. We map a fixed set of known ATS key variants
to canonical fields; unrecognized keys are ignored (not invented as new
fields)."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from ..models import Claim

logger = logging.getLogger(__name__)

# ATS key (lowercased, dotted for nesting) -> canonical target field.
_KEY_MAP = {
    "candidate_name": "full_name",
    "full_name": "full_name",
    "name": "full_name",
    "contact.email": "emails",
    "email_address": "emails",
    "contact.phone": "phones",
    "phone_number": "phones",
    "headline": "headline",
    "summary": "headline",
}


def _flatten(obj: Any, prefix: str = "") -> dict[str, Any]:
    flat: dict[str, Any] = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            key = f"{prefix}.{k}".lstrip(".") if prefix else k
            flat.update(_flatten(v, key))
    else:
        flat[prefix] = obj
    return flat


def extract(path: Path, source_id: str) -> list[Claim]:
    """Parse an ATS JSON export into Claims. Never raises: malformed/
    truncated JSON or a missing file logs a warning and returns []."""
    if not path or not Path(path).exists():
        logger.warning("ats_json_extractor: file not found: %s", path)
        return []

    try:
        raw_text = Path(path).read_text(encoding="utf-8", errors="ignore")
        if not raw_text.strip():
            logger.warning("ats_json_extractor: empty file %s", path)
            return []
        data = json.loads(raw_text)
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("ats_json_extractor: failed to parse %s: %s", path, exc)
        return []

    flat = _flatten(data)
    claims: list[Claim] = []

    for key, value in flat.items():
        canonical = _KEY_MAP.get(key.lower())
        if not canonical or value in (None, ""):
            continue
        claims.append(
            Claim(
                value=value,
                target_field=canonical,
                extraction_method="direct",
                source_id=source_id,
                source_type="structured",
                doc_position="explicit_field",
                raw_text_snippet=str(value)[:120],
            )
        )

    # Skills array is common in ATS exports and needs list handling separate
    # from the flat scalar map above.
    skills = data.get("skills") if isinstance(data, dict) else None
    if isinstance(skills, list):
        for skill in skills:
            if isinstance(skill, str) and skill.strip():
                claims.append(
                    Claim(
                        value=skill.strip(),
                        target_field="skills",
                        extraction_method="direct",
                        source_id=source_id,
                        source_type="structured",
                        doc_position="explicit_field",
                        raw_text_snippet=skill[:120],
                    )
                )

    experience = data.get("experience") if isinstance(data, dict) else None
    if isinstance(experience, list):
        for entry in experience:
            if isinstance(entry, dict):
                claims.append(
                    Claim(
                        value=entry,
                        target_field="experience",
                        extraction_method="direct",
                        source_id=source_id,
                        source_type="structured",
                        doc_position="explicit_field",
                        raw_text_snippet=str(entry)[:120],
                    )
                )

    education = data.get("education") if isinstance(data, dict) else None
    if isinstance(education, list):
        for entry in education:
            if isinstance(entry, dict):
                claims.append(
                    Claim(
                        value=entry,
                        target_field="education",
                        extraction_method="direct",
                        source_id=source_id,
                        source_type="structured",
                        doc_position="explicit_field",
                        raw_text_snippet=str(entry)[:120],
                    )
                )

    return claims
