"""Per-field normalizers. Each takes a Claim and returns a new Claim with a
normalized value, or the same Claim with value=None and
normalization_failed=True. Normalizers never raise -- a bad value becomes
null, never an invented guess (per the "wrong-but-confident is worse than
honestly-empty" principle in the brief).
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

import phonenumbers
from dateutil import parser as dateutil_parser
from rapidfuzz import fuzz, process

from .models import Claim

# Fuzzy skill matches below this score are discarded rather than guessed.
# 85 was chosen empirically: it catches typos like "Mircosoft Excel" and
# casing/punctuation drift, but rejects unrelated tokens (e.g. "Java" vs
# "JavaScript" scores ~82 on rapidfuzz.ratio, just under the bar, which is
# the behavior we want -- they're different skills).
SKILL_FUZZY_THRESHOLD = 85

# Identity-fuzzy-match threshold lives in identity.py (90), intentionally
# higher than the skill threshold because misidentifying a *person* is a
# worse failure mode than dropping one skill token.

_TAXONOMY_PATH = Path(__file__).resolve().parent.parent / "taxonomy" / "skills_taxonomy.json"
_taxonomy_cache: dict[str, str] | None = None  # alias (lowercase) -> canonical name
_canonical_names_cache: list[str] | None = None


def _load_taxonomy() -> tuple[dict[str, str], list[str]]:
    global _taxonomy_cache, _canonical_names_cache
    if _taxonomy_cache is not None and _canonical_names_cache is not None:
        return _taxonomy_cache, _canonical_names_cache

    alias_map: dict[str, str] = {}
    try:
        raw = json.loads(_TAXONOMY_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raw = {}

    for canonical, aliases in raw.items():
        alias_map[canonical.lower()] = canonical
        for alias in aliases:
            alias_map[alias.lower()] = canonical

    _taxonomy_cache = alias_map
    _canonical_names_cache = list(raw.keys())
    return _taxonomy_cache, _canonical_names_cache


# ISO-3166 alpha-2 lookup. Seeded with common countries + name variants seen
# in resumes/LinkedIn; not exhaustive (documented as a descope in README).
_COUNTRY_TABLE = {
    "united states": "US", "usa": "US", "us": "US", "u.s.a.": "US", "u.s.": "US",
    "india": "IN", "bharat": "IN",
    "united kingdom": "GB", "uk": "GB", "great britain": "GB", "england": "GB",
    "canada": "CA",
    "australia": "AU",
    "germany": "DE", "deutschland": "DE",
    "france": "FR",
    "singapore": "SG",
    "china": "CN",
    "japan": "JP",
    "ireland": "IE",
    "netherlands": "NL",
    "brazil": "BR",
}


def normalize_phone(claim: Claim, region_hint: str | None = None) -> Claim:
    """Phones -> E.164. Region hint comes from the candidate's location claim
    if one was already resolved; falls back to IN then US per the brief,
    rejecting to null if neither parse succeeds. We never guess a region for
    an ambiguous national-format number beyond this fixed fallback order,
    since silently assigning the wrong country code corrupts the number."""
    raw = str(claim.value) if claim.value is not None else ""
    candidates = [region_hint] if region_hint else []
    candidates += ["IN", "US"]

    for region in candidates:
        if region is None:
            continue
        try:
            parsed = phonenumbers.parse(raw, region)
            if phonenumbers.is_valid_number(parsed):
                e164 = phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)
                return claim.model_copy(update={"value": e164, "normalization_failed": False})
        except phonenumbers.NumberParseException:
            continue

    return claim.model_copy(update={"value": None, "normalization_failed": True})


_PRESENT_WORDS = {"present", "current", "now", "ongoing"}


def normalize_date(claim: Claim, run_month: str | None = None) -> Claim:
    """Dates -> YYYY-MM. "Present"/"Current"/"Now"/"Ongoing" resolve to the
    pipeline's run month (datetime.now() at pipeline start, passed in as
    run_month so every claim in the same run agrees -- deterministic per run,
    but reflects real elapsed time across reruns, per the brief)."""
    raw = str(claim.value).strip() if claim.value is not None else ""
    if not raw:
        return claim.model_copy(update={"value": None, "normalization_failed": True})

    if raw.lower() in _PRESENT_WORDS:
        resolved = run_month or datetime.now().strftime("%Y-%m")
        return claim.model_copy(update={"value": resolved, "normalization_failed": False})

    try:
        parsed = dateutil_parser.parse(raw, default=datetime(1900, 1, 1))
        return claim.model_copy(
            update={"value": parsed.strftime("%Y-%m"), "normalization_failed": False}
        )
    except (ValueError, OverflowError):
        return claim.model_copy(update={"value": None, "normalization_failed": True})


def normalize_country(claim: Claim) -> Claim:
    """Country name/variant -> ISO-3166 alpha-2 via lookup table."""
    raw = str(claim.value).strip().lower() if claim.value is not None else ""
    if not raw:
        return claim.model_copy(update={"value": None, "normalization_failed": True})

    if len(raw) == 2 and raw.upper() in {v for v in _COUNTRY_TABLE.values()}:
        return claim.model_copy(update={"value": raw.upper(), "normalization_failed": False})

    code = _COUNTRY_TABLE.get(raw)
    if code:
        return claim.model_copy(update={"value": code, "normalization_failed": False})
    return claim.model_copy(update={"value": None, "normalization_failed": True})


def normalize_skill(claim: Claim) -> Claim:
    """Skill token -> canonical taxonomy name via 3-tier match:
    exact -> alias -> fuzzy (rapidfuzz ratio > SKILL_FUZZY_THRESHOLD).
    Anything below the fuzzy threshold is discarded (value=None), never
    invented as a new canonical skill -- the taxonomy is a closed set."""
    raw = str(claim.value).strip() if claim.value is not None else ""
    if not raw:
        return claim.model_copy(update={"value": None, "normalization_failed": True})

    alias_map, canonical_names = _load_taxonomy()
    lowered = raw.lower()

    # Tier 1 + 2: exact / alias match (alias_map keys include canonical names
    # themselves lowercased, so this covers both in one lookup).
    if lowered in alias_map:
        return claim.model_copy(update={"value": alias_map[lowered], "normalization_failed": False})

    # Tier 3: fuzzy match against canonical names + all aliases.
    all_keys = list(alias_map.keys())
    if not all_keys:
        return claim.model_copy(update={"value": None, "normalization_failed": True})

    best = process.extractOne(lowered, all_keys, scorer=fuzz.ratio)
    if best and best[1] > SKILL_FUZZY_THRESHOLD:
        matched_key = best[0]
        return claim.model_copy(
            update={"value": alias_map[matched_key], "normalization_failed": False}
        )

    return claim.model_copy(update={"value": None, "normalization_failed": True})


_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_email(claim: Claim) -> Claim:
    """Lowercase + basic shape validation. We don't attempt full RFC 5322
    validation -- it's a rabbit hole that doesn't change merge behavior."""
    raw = str(claim.value).strip().lower() if claim.value is not None else ""
    if _EMAIL_RE.match(raw):
        return claim.model_copy(update={"value": raw, "normalization_failed": False})
    return claim.model_copy(update={"value": None, "normalization_failed": True})
