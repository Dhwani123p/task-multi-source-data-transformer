from pipeline.arbitration import compute_years_experience, resolve_scalar
from pipeline.models import Claim, ExperienceEntry


def _claim(value, target_field, source_id, source_type="structured", method="direct"):
    return Claim(
        value=value,
        target_field=target_field,
        extraction_method=method,
        source_id=source_id,
        source_type=source_type,
        doc_position="explicit_field",
    )


def test_overlapping_employment_intervals_union_not_sum():
    # Job A Jan-Dec 2025, Job B Jun 2025-May 2026 -> union = 17 months ~ 1.4 years,
    # not the naive sum of 12 + 12 = 24 months / 2.0 years.
    entries = [
        ExperienceEntry(company="A", title="X", start="2025-01", end="2025-12"),
        ExperienceEntry(company="B", title="Y", start="2025-06", end="2026-05"),
    ]
    assert compute_years_experience(entries) == 1.4


def test_disjoint_intervals_sum_normally():
    entries = [
        ExperienceEntry(company="A", title="X", start="2020-01", end="2020-12"),
        ExperienceEntry(company="B", title="Y", start="2022-01", end="2022-12"),
    ]
    assert compute_years_experience(entries) == 2.0


def test_no_valid_intervals_returns_none():
    entries = [ExperienceEntry(company="A", title="X", start=None, end=None)]
    assert compute_years_experience(entries) is None


def test_scalar_conflict_flagged_within_margin():
    # Two structured, direct, explicit-field claims -> equal base confidence
    # (1.0 each), disagreeing values -> within CONFLICT_MARGIN -> flagged.
    claims = [
        _claim("Asha Verma", "full_name", "csv:1"),
        _claim("Asha V. Verma", "full_name", "ats_json:1"),
    ]
    res = resolve_scalar("full_name", claims)
    assert res.conflict is True


def test_scalar_no_conflict_when_one_source_clearly_outranks():
    claims = [
        _claim("Asha Verma", "full_name", "csv:1", source_type="structured", method="direct"),
        _claim("Ash V", "full_name", "notes:1", source_type="unstructured", method="heuristic"),
    ]
    res = resolve_scalar("full_name", claims)
    assert res.conflict is False
    assert res.value == "Asha Verma"


def test_corroboration_boosts_confidence():
    claims = [
        _claim("Python", "full_name", "csv:1", source_type="unstructured", method="heuristic"),
    ]
    single = resolve_scalar("full_name", claims)

    corroborated_claims = claims + [
        _claim("Python", "full_name", "notes:1", source_type="unstructured", method="heuristic")
    ]
    corroborated = resolve_scalar("full_name", corroborated_claims)
    assert corroborated.confidence > single.confidence
