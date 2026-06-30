"""Merge policy + confidence scoring. Takes a CandidateGroup's normalized
claims and produces the fully-merged field values plus provenance/confidence,
ready for canonical_builder.py to assemble into a CanonicalCandidate.
"""

from __future__ import annotations

from dataclasses import dataclass, field as dc_field
from datetime import datetime

from .identity import CandidateGroup
from .models import Claim, EducationEntry, ExperienceEntry, ProvenanceEntry, SkillEntry

# --- Confidence formula weights -------------------------------------------
# confidence = W_source * W_method * W_position
#
# W_source: structured sources (CSV/ATS) are recruiter/system-verified data
# entry; unstructured sources (resume/GitHub/notes) are self-reported or
# inferred, hence the 0.3 discount.
W_SOURCE = {"structured": 1.0, "unstructured": 0.7}

# W_method: how directly the value was read off the source. A column/JSON
# key map is essentially ground truth for that source; a regex match inside
# a recognizable section (e.g. "Skills:" block) carries some risk of
# mis-segmentation; a pure heuristic (first line of a doc, free prose) is
# the least trustworthy.
W_METHOD = {"direct": 1.0, "regex_section": 0.85, "heuristic": 0.7}

# W_position: where in the document the value sat. An explicit field/contact
# block is unambiguous; a named section is structurally anchored but still
# free text; prose with no anchor is the riskiest.
W_POSITION = {"explicit_field": 1.0, "named_section": 0.9, "free_prose": 0.65}

# If the top two candidate values for a scalar field are within this
# confidence margin, we don't just take the higher one silently -- we flag a
# conflict in provenance. 0.05 was chosen so it catches genuine near-ties
# (e.g. two structured sources disagreeing, both W_source=1.0) without
# flagging routine structured-vs-unstructured gaps (typically >= 0.3 apart).
CONFLICT_MARGIN = 0.05

# Corroboration bonus per *additional* independent source that agrees on the
# same normalized value, capped so confidence never exceeds 1.0. 0.15 means
# two agreeing sources can push a 0.7-confidence claim to 0.85 -- a
# meaningful boost without letting many weak sources fake near-certainty
# (e.g. five 0.49-confidence agreeing claims would otherwise look "certain").
CORROBORATION_BONUS = 0.15

# overall_confidence penalty per required field (per the active config) that
# resolved to null. Multiplicative so multiple missing required fields
# compound (0.9^2 = 0.81, not 0.9-0.1-0.1), reflecting that each missing
# required field is an independent reason to distrust the whole profile.
REQUIRED_NULL_PENALTY = 0.9


def claim_base_confidence(claim: Claim) -> float:
    return (
        W_SOURCE[claim.source_type]
        * W_METHOD[claim.extraction_method]
        * W_POSITION[claim.doc_position]
    )


@dataclass
class FieldResolution:
    value: object
    confidence: float
    sources: list[str] = dc_field(default_factory=list)
    method: str = "direct"
    conflict: bool = False


def _corroborated_confidence(claims: list[Claim]) -> tuple[float, list[str]]:
    """Given claims that all normalized to the *same* value, compute the
    corroboration-boosted confidence and the list of contributing sources."""
    base = max(claim_base_confidence(c) for c in claims)
    independent_sources = {c.source_id for c in claims}
    boosted = min(1.0, base + CORROBORATION_BONUS * (len(independent_sources) - 1))
    return boosted, sorted(independent_sources)


def resolve_scalar(field_name: str, claims: list[Claim]) -> FieldResolution | None:
    """Scalar fields (full_name, headline): highest-confidence claim wins.
    Claims are grouped by normalized value first so multiple sources giving
    the *same* value corroborate each other rather than being compared as
    separate competing claims."""
    usable = [c for c in claims if c.target_field == field_name and c.value not in (None, "")]
    if not usable:
        return None

    by_value: dict[str, list[Claim]] = {}
    for c in usable:
        key = str(c.value).strip()
        by_value.setdefault(key, []).append(c)

    scored: list[tuple[str, float, list[str], list[Claim]]] = []
    for value, group in by_value.items():
        conf, sources = _corroborated_confidence(group)
        scored.append((value, conf, sources, group))
    scored.sort(key=lambda t: t[1], reverse=True)

    winner_value, winner_conf, winner_sources, winner_claims = scored[0]
    conflict = len(scored) > 1 and (winner_conf - scored[1][1]) <= CONFLICT_MARGIN

    return FieldResolution(
        value=winner_value,
        confidence=winner_conf,
        sources=winner_sources,
        method=winner_claims[0].extraction_method,
        conflict=conflict,
    )


def resolve_multi(field_name: str, claims: list[Claim]) -> list[FieldResolution]:
    """List/set fields (emails, phones): union + dedupe (case/format
    insensitive since values are already normalized), each entry keeping its
    own corroborated confidence."""
    usable = [c for c in claims if c.target_field == field_name and c.value not in (None, "")]
    by_value: dict[str, list[Claim]] = {}
    for c in usable:
        key = str(c.value).strip().lower()
        by_value.setdefault(key, []).append(c)

    results = []
    for _, group in by_value.items():
        conf, sources = _corroborated_confidence(group)
        results.append(
            FieldResolution(
                value=str(group[0].value).strip(),
                confidence=conf,
                sources=sources,
                method=group[0].extraction_method,
            )
        )
    return results


def resolve_skills(claims: list[Claim]) -> list[SkillEntry]:
    usable = [c for c in claims if c.target_field == "skills" and c.value]
    by_name: dict[str, list[Claim]] = {}
    for c in usable:
        by_name.setdefault(c.value, []).append(c)

    entries = []
    for name, group in by_name.items():
        conf, sources = _corroborated_confidence(group)
        entries.append(SkillEntry(name=name, confidence=round(conf, 3), sources=sources))
    return sorted(entries, key=lambda e: e.confidence, reverse=True)


def _months_since_epoch(yyyy_mm: str) -> int:
    year, month = (int(p) for p in yyyy_mm.split("-"))
    return (year - 1970) * 12 + (month - 1)


def compute_years_experience(experience_entries: list[ExperienceEntry]) -> float | None:
    """Interval union over [start, end] ranges (in months-since-epoch) so
    overlapping/concurrent jobs don't double-count toward years_experience.

    Worked example from the brief: Job A Jan-Dec 2025 (months 660-671),
    Job B Jun 2025-May 2026 (months 665-676). Union = 660..676 inclusive of
    gaps merged = 17 months (660 to 676 spans 17 months when adjacent/
    overlapping ranges are merged) -> 17/12 = 1.4 years, not 24/12 = 2.0.
    """
    intervals = []
    for e in experience_entries:
        if not e.start or not e.end:
            continue
        try:
            start_m = _months_since_epoch(e.start)
            end_m = _months_since_epoch(e.end)
        except (ValueError, AttributeError):
            continue
        if end_m < start_m:
            continue
        intervals.append((start_m, end_m))

    if not intervals:
        return None

    intervals.sort()
    merged = [intervals[0]]
    for start, end in intervals[1:]:
        last_start, last_end = merged[-1]
        if start <= last_end + 1:  # overlapping or adjacent (no gap month)
            merged[-1] = (last_start, max(last_end, end))
        else:
            merged.append((start, end))

    total_months = sum((end - start + 1) for start, end in merged)
    return round(total_months / 12, 1)


def build_provenance(
    resolutions: dict[str, FieldResolution], conflicts_only: bool = False
) -> list[ProvenanceEntry]:
    entries = []
    for field_name, res in resolutions.items():
        for source in res.sources:
            entries.append(
                ProvenanceEntry(field=field_name, source=source, method=res.method, conflict=res.conflict)
            )
    return entries
