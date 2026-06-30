"""Identity resolution: group normalized claims from possibly-many sources
into per-candidate buckets, in a single pass over indexes (no O(n^2) pairwise
comparison except within the small fuzzy-fallback group, which only runs on
claims that didn't match by email/phone).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from rapidfuzz import fuzz

from .models import Claim

# Identity fuzzy-match threshold. Deliberately higher than the skill-fuzzy
# threshold (85) because misidentifying a *person* -- merging two different
# candidates into one record -- is a much worse failure than dropping a
# skill token. 90 was chosen so minor formatting differences ("Jon Smith" vs
# "Jonathan Smith") still tend to fail the match rather than risk a false
# merge; recall is sacrificed for precision here on purpose.
NAME_COMPANY_FUZZY_THRESHOLD = 90


@dataclass
class CandidateGroup:
    candidate_id: str
    claims: list[Claim] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _claim_value_str(claim: Claim) -> str | None:
    if claim.value is None:
        return None
    return str(claim.value).strip().lower() or None


def _full_name_and_company(claims: list[Claim]) -> tuple[str | None, str | None]:
    name = next((_claim_value_str(c) for c in claims if c.target_field == "full_name" and c.value), None)
    company = next(
        (
            _claim_value_str(c)
            for c in claims
            if c.target_field in ("experience.company", "current_company") and c.value
        ),
        None,
    )
    return name, company


def _make_candidate_id(name: str | None, email: str | None, earliest_source_id: str) -> str:
    """candidate_id = sha256(primary_email) if an email exists, else
    sha256(full_name + earliest_source_id). Deterministic either way -- no
    random UUIDs, so reruns on the same inputs produce the same ID."""
    if email:
        basis = email
    else:
        basis = f"{name or 'unknown'}|{earliest_source_id}"
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()


def group_claims(claims_by_source: dict[str, list[Claim]]) -> list[CandidateGroup]:
    """Group all claims across sources into candidate buckets.

    Priority order, per source-pair:
      (a) exact normalized-email match
      (b) exact normalized-phone match
      (c) fuzzy name+company match (rapidfuzz ratio > 90), tagged with a
          low_confidence_identity_match warning since it's the weakest signal.

    Implementation: build email-index and phone-index across all sources in
    one pass (O(n)); any two sources sharing an index key are merged into
    the same group. Sources that match nothing by (a)/(b) fall into a small
    leftover pool that's compared pairwise by fuzzy name+company -- this is
    the only O(k^2) step, but k is just the unmatched leftover count, not
    the full candidate set, so it stays reasonable at scale.
    """
    # Union-find over source_ids keeps merging cheap and avoids re-scanning
    # claims repeatedly as groups combine.
    parent: dict[str, str] = {sid: sid for sid in claims_by_source}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    email_index: dict[str, str] = {}  # normalized email -> source_id
    phone_index: dict[str, str] = {}  # normalized phone -> source_id

    for sid, claims in claims_by_source.items():
        for c in claims:
            if c.target_field == "emails" and c.value:
                key = _claim_value_str(c)
                if key:
                    if key in email_index:
                        union(sid, email_index[key])
                    else:
                        email_index[key] = sid
            elif c.target_field == "phones" and c.value:
                key = _claim_value_str(c)
                if key:
                    if key in phone_index:
                        union(sid, phone_index[key])
                    else:
                        phone_index[key] = sid

    # Fuzzy fallback only among sources that, after (a)/(b), still sit alone
    # in their own group with no email/phone claim at all.
    grouped_by_root: dict[str, list[str]] = {}
    for sid in claims_by_source:
        grouped_by_root.setdefault(find(sid), []).append(sid)

    no_contact_info = [
        sid
        for sid, members in grouped_by_root.items()
        if len(members) == 1
        and not any(c.target_field in ("emails", "phones") and c.value for c in claims_by_source[sid])
    ]

    fuzzy_warnings: dict[str, list[str]] = {}
    for i in range(len(no_contact_info)):
        for j in range(i + 1, len(no_contact_info)):
            sid_a, sid_b = no_contact_info[i], no_contact_info[j]
            if find(sid_a) == find(sid_b):
                continue
            name_a, company_a = _full_name_and_company(claims_by_source[sid_a])
            name_b, company_b = _full_name_and_company(claims_by_source[sid_b])
            if not name_a or not name_b:
                continue
            name_score = fuzz.ratio(name_a, name_b)
            company_match = bool(company_a and company_b and company_a == company_b)
            if name_score > NAME_COMPANY_FUZZY_THRESHOLD and (company_match or not (company_a or company_b)):
                union(sid_a, sid_b)
                root = find(sid_a)
                fuzzy_warnings.setdefault(root, []).append(
                    f"low_confidence_identity_match: {sid_a} <-> {sid_b} "
                    f"(name_score={name_score:.0f}, company_match={company_match})"
                )

    # Materialize final groups.
    final_groups: dict[str, list[str]] = {}
    for sid in claims_by_source:
        final_groups.setdefault(find(sid), []).append(sid)

    results: list[CandidateGroup] = []
    for root, members in final_groups.items():
        all_claims = [c for sid in sorted(members) for c in claims_by_source[sid]]
        name, _ = _full_name_and_company(all_claims)
        email = next((_claim_value_str(c) for c in all_claims if c.target_field == "emails" and c.value), None)
        earliest_source = sorted(members)[0]
        cid = _make_candidate_id(name, email, earliest_source)
        warnings = fuzzy_warnings.get(root, [])
        results.append(CandidateGroup(candidate_id=cid, claims=all_claims, warnings=warnings))

    return results
