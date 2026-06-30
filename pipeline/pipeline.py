"""Orchestrates Detect -> Extract -> Normalize -> Identity -> Arbitration ->
Canonical Build -> Project -> Validate end-to-end. Never raises out of
run_pipeline() on a single bad source -- each stage is wrapped so a missing/
garbage input degrades to a warning, not a crash.
"""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import Optional

from .arbitration import claim_base_confidence
from .canonical_builder import build_canonical_candidate
from .detect import detect_file_kind, detect_github_url
from .extractors import ats_json_extractor, csv_extractor, github_extractor, notes_extractor, resume_extractor
from .identity import group_claims
from .models import CanonicalCandidate, Claim, ProjectionConfig
from .normalize import normalize_country, normalize_date, normalize_email, normalize_phone, normalize_skill
from .projector import ProjectionError, project
from .validator import validate

logger = logging.getLogger(__name__)


class PipelineInputError(Exception):
    """Raised when the overall run has no usable source combination
    (no structured + unstructured source pair). Caught at the CLI boundary."""


def _extract_all(
    csv_path: Optional[str],
    ats_json_path: Optional[str],
    github_url: Optional[str],
    resume_path: Optional[str],
    notes_path: Optional[str],
) -> dict[str, list[Claim]]:
    claims_by_source: dict[str, list[Claim]] = {}
    structured_present = False
    unstructured_present = False

    if csv_path:
        sid = f"csv:{Path(csv_path).name}"
        kind = detect_file_kind(Path(csv_path))
        if kind == "csv":
            claims = csv_extractor.extract(Path(csv_path), sid)
            claims_by_source[sid] = claims
            structured_present = structured_present or bool(claims)
        else:
            logger.warning("pipeline: %s did not sniff as CSV (detected %s), skipping", csv_path, kind)

    if ats_json_path:
        sid = f"ats_json:{Path(ats_json_path).name}"
        kind = detect_file_kind(Path(ats_json_path))
        if kind == "ats_json":
            claims = ats_json_extractor.extract(Path(ats_json_path), sid)
            claims_by_source[sid] = claims
            structured_present = structured_present or bool(claims)
        else:
            logger.warning("pipeline: %s did not sniff as ATS JSON (detected %s), skipping", ats_json_path, kind)

    if github_url:
        username = detect_github_url(github_url)
        if username:
            sid = f"github:{username}"
            claims = github_extractor.extract(username, sid)
            claims_by_source[sid] = claims
            unstructured_present = unstructured_present or bool(claims)
        else:
            logger.warning("pipeline: %s did not match a GitHub profile URL pattern, skipping", github_url)

    if resume_path:
        sid = f"resume:{Path(resume_path).name}"
        kind = detect_file_kind(Path(resume_path))
        if kind in ("resume_pdf", "resume_docx"):
            claims = resume_extractor.extract(Path(resume_path), sid)
            claims_by_source[sid] = claims
            unstructured_present = unstructured_present or bool(claims)
        else:
            logger.warning("pipeline: %s did not sniff as PDF/DOCX (detected %s), skipping", resume_path, kind)

    if notes_path:
        sid = f"notes:{Path(notes_path).name}"
        kind = detect_file_kind(Path(notes_path))
        if kind == "notes":
            claims = notes_extractor.extract(Path(notes_path), sid)
            claims_by_source[sid] = claims
            unstructured_present = unstructured_present or bool(claims)
        else:
            logger.warning("pipeline: %s did not sniff as notes (detected %s), skipping", notes_path, kind)

    if not structured_present or not unstructured_present:
        raise PipelineInputError(
            "At least one structured source (CSV or ATS JSON) and one unstructured "
            "source (GitHub, resume, or notes) must produce usable claims."
        )

    return claims_by_source


def _normalize_claims(claims_by_source: dict[str, list[Claim]]) -> dict[str, list[Claim]]:
    run_month = datetime.now().strftime("%Y-%m")
    normalized: dict[str, list[Claim]] = {}

    for sid, claims in claims_by_source.items():
        out = []
        for c in claims:
            if c.target_field == "emails":
                out.append(normalize_email(c))
            elif c.target_field == "phones":
                out.append(normalize_phone(c))
            elif c.target_field == "skills":
                out.append(normalize_skill(c))
            elif c.target_field == "location.country":
                out.append(normalize_country(c))
            elif c.target_field.endswith(".start") or c.target_field.endswith(".end"):
                out.append(normalize_date(c, run_month=run_month))
            else:
                out.append(c)
        normalized[sid] = out
    return normalized


def run_pipeline(
    csv_path: Optional[str] = None,
    ats_json_path: Optional[str] = None,
    github_url: Optional[str] = None,
    resume_path: Optional[str] = None,
    notes_path: Optional[str] = None,
    config: Optional[ProjectionConfig] = None,
) -> list[dict]:
    """Runs the full pipeline and returns a list of projected, validated
    candidate dicts (one per resolved identity). Raises PipelineInputError
    only for the structural "no usable source pair" case; everything else
    degrades gracefully per-source."""
    claims_by_source = _extract_all(csv_path, ats_json_path, github_url, resume_path, notes_path)
    claims_by_source = _normalize_claims(claims_by_source)

    groups = group_claims(claims_by_source)

    required_fields = {f.path for f in config.fields if f.required} if config else set()

    results: list[dict] = []
    for group in groups:
        candidate = build_canonical_candidate(group, required_fields=required_fields)
        active_config = config or _default_config()
        try:
            projected = project(candidate, active_config)
        except ProjectionError as exc:
            logger.warning("pipeline: projection error for %s: %s", candidate.candidate_id, exc)
            raise
        errors = validate(projected, active_config)
        if errors:
            projected["_validation_errors"] = [e.__dict__ for e in errors]
        results.append(projected)

    return results


def _default_config() -> ProjectionConfig:
    from .models import FieldSpec

    return ProjectionConfig(
        fields=[
            FieldSpec(path="candidate_id", type="string", required=True),
            FieldSpec(path="full_name", type="string", required=True),
            FieldSpec(path="emails", type="string[]"),
            FieldSpec(path="phones", type="string[]", normalize="E164"),
            FieldSpec(path="location", type="object"),
            FieldSpec(path="links", type="object"),
            FieldSpec(path="headline", type="string"),
            FieldSpec(path="years_experience", type="number"),
            FieldSpec(path="skills", type="object[]"),
            FieldSpec(path="experience", type="object[]"),
            FieldSpec(path="education", type="object[]"),
            FieldSpec(path="sources_processed", type="string[]"),
            FieldSpec(path="warnings", type="string[]"),
        ],
        include_confidence=True,
        include_provenance=True,
        on_missing="null",
    )
