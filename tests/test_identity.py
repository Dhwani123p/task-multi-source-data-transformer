from pipeline.identity import group_claims
from pipeline.models import Claim


def _claim(value, target_field, source_id, source_type="structured"):
    return Claim(
        value=value,
        target_field=target_field,
        extraction_method="direct",
        source_id=source_id,
        source_type=source_type,
        doc_position="explicit_field",
    )


def test_email_match_groups_two_sources_into_one_candidate():
    claims_by_source = {
        "csv:1": [
            _claim("asha@example.com", "emails", "csv:1"),
            _claim("Asha Verma", "full_name", "csv:1"),
        ],
        "github:asha": [
            _claim("asha@example.com", "emails", "github:asha", "unstructured"),
        ],
    }
    groups = group_claims(claims_by_source)
    assert len(groups) == 1
    assert len(groups[0].claims) == 3


def test_phone_match_groups_sources_without_shared_email():
    claims_by_source = {
        "csv:1": [_claim("+919876543210", "phones", "csv:1")],
        "notes:1": [_claim("+919876543210", "phones", "notes:1", "unstructured")],
    }
    groups = group_claims(claims_by_source)
    assert len(groups) == 1


def test_no_shared_contact_info_creates_separate_candidates():
    claims_by_source = {
        "csv:1": [_claim("alice@example.com", "emails", "csv:1")],
        "csv:2": [_claim("bob@example.com", "emails", "csv:2")],
    }
    groups = group_claims(claims_by_source)
    assert len(groups) == 2


def test_fuzzy_name_company_match_tags_low_confidence_warning():
    claims_by_source = {
        "resume:1": [
            _claim("Asha Verma", "full_name", "resume:1", "unstructured"),
            _claim("initech labs", "experience.company", "resume:1", "unstructured"),
        ],
        "notes:1": [
            _claim("Asha Verma", "full_name", "notes:1", "unstructured"),
            _claim("initech labs", "experience.company", "notes:1", "unstructured"),
        ],
    }
    groups = group_claims(claims_by_source)
    assert len(groups) == 1
    assert any("low_confidence_identity_match" in w for w in groups[0].warnings)


def test_candidate_id_is_deterministic_for_same_inputs():
    claims_by_source = {
        "csv:1": [_claim("asha@example.com", "emails", "csv:1")],
    }
    groups_a = group_claims(claims_by_source)
    groups_b = group_claims(claims_by_source)
    assert groups_a[0].candidate_id == groups_b[0].candidate_id
