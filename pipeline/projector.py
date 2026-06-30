"""Config-driven projection: reads a CanonicalCandidate + ProjectionConfig
and produces the requested output JSON shape. This is the layer that makes
"runtime config reshapes the output, no code changes" true -- it never
branches on which fields were requested; it just walks paths generically.
"""

from __future__ import annotations

import re
from typing import Any

import phonenumbers

from pydantic import BaseModel

from .models import CanonicalCandidate, FieldSpec, ProjectionConfig
from .normalize import _load_taxonomy


def _to_jsonable(value: Any) -> Any:
    """Pydantic submodels (Location, Links, SkillEntry, ...) resolved off the
    canonical record need to become plain dicts before they land in the
    output JSON -- the projector deals in JSON-shaped values only."""
    if isinstance(value, BaseModel):
        return value.model_dump()
    if isinstance(value, list):
        return [_to_jsonable(v) for v in value]
    return value

_PATH_TOKEN_RE = re.compile(r"([^.\[\]]+)|\[(\d*)\]")


class ProjectionError(Exception):
    """Raised when on_missing="error" and a requested path can't be resolved."""

    def __init__(self, path: str):
        self.path = path
        super().__init__(f"Required path '{path}' could not be resolved on the candidate record")


def _tokenize(path: str) -> list[str | int | None]:
    """Turn "experience[0].company" or "skills[].name" into
    ["experience", 0, "company"] or ["skills", None, "name"], where None
    means "map over every item in this list"."""
    tokens: list[str | int | None] = []
    for name, index in _PATH_TOKEN_RE.findall(path):
        if name:
            tokens.append(name)
        elif index == "":
            tokens.append(None)  # bare [] -> map over list
        else:
            tokens.append(int(index))
    return tokens


def _get(obj: Any, tokens: list[str | int | None]) -> Any:
    """Resolve a tokenized path against a pydantic model / dict / list,
    returning a sentinel-free value or raising KeyError/IndexError/
    AttributeError, which the caller translates per on_missing."""
    if not tokens:
        return obj

    head, rest = tokens[0], tokens[1:]

    if head is None:
        # Map over a list, resolving the remaining path on each item.
        if obj is None:
            raise KeyError("expected list, got None")
        return [_get(item, rest) for item in obj]

    if isinstance(head, int):
        return _get(obj[head], rest)

    # head is a field name
    if hasattr(obj, head):
        return _get(getattr(obj, head), rest)
    if isinstance(obj, dict):
        return _get(obj[head], rest)
    raise AttributeError(head)


def _apply_normalize(value: Any, kind: str | None) -> Any:
    if value is None or kind is None:
        return value

    if kind == "lowercase":
        return value.lower() if isinstance(value, str) else value

    if kind == "E164":
        if isinstance(value, str) and value.startswith("+"):
            return value  # already E.164 from normalize.py
        try:
            parsed = phonenumbers.parse(str(value), "IN") if str(value)[0:1] != "+" else phonenumbers.parse(str(value))
            return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)
        except phonenumbers.NumberParseException:
            return None

    if kind == "canonical":
        alias_map, _ = _load_taxonomy()
        if isinstance(value, list):
            return [alias_map.get(str(v).lower(), v) for v in value]
        return alias_map.get(str(value).lower(), value)

    if kind == "iso3166":
        return str(value).upper() if value else value

    return value


def _set_nested(target: dict, dotted_path: str, value: Any) -> None:
    parts = dotted_path.split(".")
    node = target
    for p in parts[:-1]:
        node = node.setdefault(p, {})
    node[parts[-1]] = value


def project(candidate: CanonicalCandidate, config: ProjectionConfig) -> dict:
    """Build the output dict for one candidate per the active config. Raises
    ProjectionError only when on_missing="error" and a path is unresolved;
    otherwise resolves missing paths to null or omits them entirely."""
    output: dict[str, Any] = {}

    for spec in config.fields:
        tokens = _tokenize(spec.source_path)
        try:
            value = _get(candidate, tokens)
        except (KeyError, IndexError, AttributeError, TypeError):
            value = _MISSING

        if value is _MISSING or value is None:
            if config.on_missing == "error":
                raise ProjectionError(spec.source_path)
            if config.on_missing == "omit":
                continue
            _set_nested(output, spec.path, None)
            continue

        value = _to_jsonable(value)

        if isinstance(value, list) and spec.normalize:
            value = [_apply_normalize(v, spec.normalize) for v in value]
        else:
            value = _apply_normalize(value, spec.normalize)

        _set_nested(output, spec.path, value)

    # overall_confidence and provenance are governed by their own toggles,
    # not the fields list, per the brief's example config. Every other
    # output key -- including candidate_id, sources_processed, warnings --
    # only appears if explicitly requested in config.fields, so a config
    # that lists a 4-field subset produces exactly those 4 fields (plus
    # whichever of these two toggles are on), never silently more.
    if config.include_confidence:
        output["overall_confidence"] = candidate.overall_confidence
    if config.include_provenance:
        output["provenance"] = [p.model_dump() for p in candidate.provenance]

    return output


class _Missing:
    def __repr__(self) -> str:
        return "<MISSING>"


_MISSING = _Missing()
