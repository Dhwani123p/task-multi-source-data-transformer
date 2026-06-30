from pipeline.models import Claim
from pipeline.normalize import (
    normalize_date,
    normalize_phone,
    normalize_skill,
)


def _claim(value, target_field="phones"):
    return Claim(
        value=value,
        target_field=target_field,
        extraction_method="direct",
        source_id="test:1",
        source_type="structured",
        doc_position="explicit_field",
    )


def test_phone_valid_in_number_normalizes_to_e164():
    c = normalize_phone(_claim("+91 98765 43210"))
    assert c.value == "+919876543210"
    assert not c.normalization_failed


def test_phone_garbage_value_becomes_null():
    c = normalize_phone(_claim("not-a-phone"))
    assert c.value is None
    assert c.normalization_failed


def test_date_present_resolves_to_run_month():
    c = normalize_date(_claim("Present", target_field="experience.end"), run_month="2026-06")
    assert c.value == "2026-06"


def test_date_parses_month_year():
    c = normalize_date(_claim("June 2025", target_field="experience.start"))
    assert c.value == "2025-06"


def test_date_garbage_becomes_null():
    c = normalize_date(_claim("not a date", target_field="experience.start"))
    assert c.value is None
    assert c.normalization_failed


def test_skill_exact_match():
    c = normalize_skill(_claim("Python", target_field="skills"))
    assert c.value == "Python"


def test_skill_alias_match():
    c = normalize_skill(_claim("py", target_field="skills"))
    assert c.value == "Python"


def test_skill_typo_fuzzy_match():
    c = normalize_skill(_claim("Mircosoft Excel", target_field="skills"))
    assert c.value == "Excel"


def test_skill_unrelated_token_discarded():
    c = normalize_skill(_claim("underwater basket weaving", target_field="skills"))
    assert c.value is None
    assert c.normalization_failed
