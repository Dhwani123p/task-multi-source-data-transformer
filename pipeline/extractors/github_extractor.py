"""Unstructured source: GitHub public REST API. Fields come straight off
the API response (name, bio, repos -> languages), so extraction_method is
"direct" but source_type is "unstructured" per the brief's W_source weight
(GitHub profile data is self-reported/sparse, not recruiter-verified)."""

from __future__ import annotations

import logging

import requests

from ..models import Claim

logger = logging.getLogger(__name__)

API_BASE = "https://api.github.com"
REQUEST_TIMEOUT_SECONDS = 8


def extract(username: str, source_id: str) -> list[Claim]:
    """Fetch a GitHub profile + repo languages, return Claims. Never raises:
    network errors, 404s, and rate limits all log a warning and return []."""
    if not username:
        return []

    claims: list[Claim] = []

    try:
        profile_resp = requests.get(f"{API_BASE}/users/{username}", timeout=REQUEST_TIMEOUT_SECONDS)
        if profile_resp.status_code != 200:
            logger.warning(
                "github_extractor: profile fetch failed for %s (status %s)",
                username,
                profile_resp.status_code,
            )
            return []
        profile = profile_resp.json()
    except (requests.RequestException, ValueError) as exc:
        logger.warning("github_extractor: request error for %s: %s", username, exc)
        return []

    if profile.get("name"):
        claims.append(
            Claim(
                value=profile["name"],
                target_field="full_name",
                extraction_method="direct",
                source_id=source_id,
                source_type="unstructured",
                doc_position="explicit_field",
                raw_text_snippet=profile["name"][:120],
            )
        )
    if profile.get("bio"):
        claims.append(
            Claim(
                value=profile["bio"],
                target_field="headline",
                extraction_method="direct",
                source_id=source_id,
                source_type="unstructured",
                doc_position="explicit_field",
                raw_text_snippet=profile["bio"][:120],
            )
        )
    if profile.get("email"):
        claims.append(
            Claim(
                value=profile["email"],
                target_field="emails",
                extraction_method="direct",
                source_id=source_id,
                source_type="unstructured",
                doc_position="explicit_field",
                raw_text_snippet=profile["email"][:120],
            )
        )
    if profile.get("location"):
        claims.append(
            Claim(
                value=profile["location"],
                target_field="location.raw",
                extraction_method="heuristic",
                source_id=source_id,
                source_type="unstructured",
                doc_position="free_prose",
                raw_text_snippet=profile["location"][:120],
            )
        )
    claims.append(
        Claim(
            value=f"https://github.com/{username}",
            target_field="links.github",
            extraction_method="direct",
            source_id=source_id,
            source_type="unstructured",
            doc_position="explicit_field",
            raw_text_snippet=username,
        )
    )

    # Languages used across repos -> skill claims. Best-effort: repo list
    # failures degrade to "no skill claims from repos" rather than failing
    # the whole extractor, since profile data alone is still useful.
    try:
        repos_resp = requests.get(
            f"{API_BASE}/users/{username}/repos",
            params={"per_page": 100},
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        if repos_resp.status_code == 200:
            repos = repos_resp.json()
            languages = {r["language"] for r in repos if isinstance(r, dict) and r.get("language")}
            for lang in languages:
                claims.append(
                    Claim(
                        value=lang,
                        target_field="skills",
                        extraction_method="heuristic",
                        source_id=source_id,
                        source_type="unstructured",
                        doc_position="free_prose",
                        raw_text_snippet=f"repo language: {lang}",
                    )
                )
    except (requests.RequestException, ValueError) as exc:
        logger.warning("github_extractor: repo fetch failed for %s: %s", username, exc)

    return claims
