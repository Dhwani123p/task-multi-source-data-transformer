"""Assembles a CanonicalCandidate from one CandidateGroup's normalized
claims, using arbitration.py's resolution helpers field by field."""

from __future__ import annotations

from datetime import datetime, timezone

from .arbitration import (
    REQUIRED_NULL_PENALTY,
    compute_years_experience,
    resolve_multi,
    resolve_scalar,
    resolve_skills,
)
from .identity import CandidateGroup
from .models import (
    CanonicalCandidate,
    EducationEntry,
    ExperienceEntry,
    Links,
    Location,
    ProvenanceEntry,
)


def _structured_entries_from_claims(group: CandidateGroup, target_field: str) -> list[dict]:
    """ATS-style structured list claims (experience/education dicts) come in
    as one Claim per entry with the raw dict as value."""
    return [c.value for c in group.claims if c.target_field == target_field and isinstance(c.value, dict)]


def build_canonical_candidate(group: CandidateGroup, required_fields: set[str] | None = None) -> CanonicalCandidate:
    required_fields = required_fields or set()
    provenance: list[ProvenanceEntry] = []
    warnings = list(group.warnings)
    field_confidences: dict[str, float] = {}

    name_res = resolve_scalar("full_name", group.claims)
    full_name = str(name_res.value) if name_res else "Unknown"
    if name_res:
        field_confidences["full_name"] = name_res.confidence
        for src in name_res.sources:
            provenance.append(ProvenanceEntry(field="full_name", source=src, method=name_res.method, conflict=name_res.conflict))
    else:
        warnings.append("full_name could not be resolved from any source")

    emails = resolve_multi("emails", group.claims)
    for r in emails:
        for src in r.sources:
            provenance.append(ProvenanceEntry(field="emails", source=src, method=r.method))
    if emails:
        field_confidences["emails"] = max(r.confidence for r in emails)

    phones = resolve_multi("phones", group.claims)
    for r in phones:
        for src in r.sources:
            provenance.append(ProvenanceEntry(field="phones", source=src, method=r.method))
    if phones:
        field_confidences["phones"] = max(r.confidence for r in phones)

    headline_res = resolve_scalar("headline", group.claims)
    headline = str(headline_res.value) if headline_res else None
    if headline_res:
        field_confidences["headline"] = headline_res.confidence
        for src in headline_res.sources:
            provenance.append(ProvenanceEntry(field="headline", source=src, method=headline_res.method, conflict=headline_res.conflict))

    city_res = resolve_scalar("location.city", group.claims)
    region_res = resolve_scalar("location.region", group.claims)
    country_res = resolve_scalar("location.country", group.claims)
    location = Location(
        city=str(city_res.value) if city_res else None,
        region=str(region_res.value) if region_res else None,
        country=str(country_res.value) if country_res else None,
    )

    linkedin_res = resolve_scalar("links.linkedin", group.claims)
    github_res = resolve_scalar("links.github", group.claims)
    portfolio_res = resolve_scalar("links.portfolio", group.claims)
    links = Links(
        linkedin=str(linkedin_res.value) if linkedin_res else None,
        github=str(github_res.value) if github_res else None,
        portfolio=str(portfolio_res.value) if portfolio_res else None,
    )
    if github_res:
        for src in github_res.sources:
            provenance.append(ProvenanceEntry(field="links.github", source=src, method=github_res.method))

    skills = resolve_skills(group.claims)
    for s in skills:
        for src in s.sources:
            provenance.append(ProvenanceEntry(field="skills", source=src, method="direct"))
    if skills:
        field_confidences["skills"] = sum(s.confidence for s in skills) / len(skills)

    # Experience: structured dict-claims (from ATS JSON) map directly;
    # unstructured "summary_block" claims (from resume/notes) are kept as
    # single low-confidence entries with the company/title left null, since
    # splitting them out from free prose without NER is out of scope (see
    # README descope notes).
    experience: list[ExperienceEntry] = []
    for raw in _structured_entries_from_claims(group, "experience"):
        experience.append(
            ExperienceEntry(
                company=raw.get("company"),
                title=raw.get("title"),
                start=raw.get("start"),
                end=raw.get("end"),
                summary=raw.get("summary"),
                sources=["ats_json"],
                confidence=1.0,
            )
        )
    for c in group.claims:
        if c.target_field == "experience.summary_block" and c.value:
            experience.append(
                ExperienceEntry(
                    company=None,
                    title=None,
                    start=None,
                    end=None,
                    summary=str(c.value)[:500],
                    sources=[c.source_id],
                    confidence=0.5,
                )
            )

    education: list[EducationEntry] = []
    for raw in _structured_entries_from_claims(group, "education"):
        education.append(
            EducationEntry(
                institution=raw.get("institution"),
                degree=raw.get("degree"),
                field=raw.get("field"),
                end_year=raw.get("end_year"),
            )
        )

    years_experience = compute_years_experience(experience)

    # overall_confidence: weighted mean of populated top-level field
    # confidences, then a multiplicative penalty per required field (from
    # the active projection config, if any) that resolved to null/empty --
    # see REQUIRED_NULL_PENALTY docstring in arbitration.py for why
    # multiplicative rather than additive.
    if field_confidences:
        overall = sum(field_confidences.values()) / len(field_confidences)
    else:
        overall = 0.0

    resolved_field_names = {
        "full_name": bool(name_res),
        "emails": bool(emails),
        "phones": bool(phones),
        "headline": bool(headline_res),
        "skills": bool(skills),
    }
    for req in required_fields:
        if req in resolved_field_names and not resolved_field_names[req]:
            overall *= REQUIRED_NULL_PENALTY

    candidate_id = group.candidate_id
    sources_processed = sorted({c.source_id.split(":")[0] for c in group.claims})

    return CanonicalCandidate(
        candidate_id=candidate_id,
        full_name=full_name,
        emails=[r.value for r in emails],
        phones=[r.value for r in phones],
        location=location,
        links=links,
        headline=headline,
        years_experience=years_experience,
        skills=skills,
        experience=experience,
        education=education,
        provenance=provenance,
        overall_confidence=round(overall, 3),
        sources_processed=sources_processed,
        warnings=warnings,
        pipeline_run_timestamp=datetime.now(timezone.utc).isoformat(),
    )
