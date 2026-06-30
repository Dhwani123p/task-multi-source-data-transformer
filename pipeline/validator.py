"""Validates a projected output dict against the active ProjectionConfig
(or the default schema), returning a structured list of errors rather than
raising -- so a validation failure degrades to a reported list, not a stack
trace, per the brief's "explainable, never an exception dump" constraint.
"""

from __future__ import annotations

from dataclasses import dataclass

from .models import FieldSpec, ProjectionConfig

_TYPE_CHECKS = {
    "string": lambda v: isinstance(v, str),
    "string[]": lambda v: isinstance(v, list) and all(isinstance(i, str) for i in v),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "object": lambda v: isinstance(v, dict),
    "object[]": lambda v: isinstance(v, list) and all(isinstance(i, dict) for i in v),
}


@dataclass
class ValidationError:
    path: str
    message: str


def _get_nested(output: dict, dotted_path: str):
    node = output
    for part in dotted_path.split("."):
        if not isinstance(node, dict) or part not in node:
            return None, False
        node = node[part]
    return node, True


def validate(output: dict, config: ProjectionConfig) -> list[ValidationError]:
    """Check the projected output's shape against the config that produced
    it. Type mismatches and missing required fields are reported; nulls on
    non-required fields are valid (that's the whole point of on_missing)."""
    errors: list[ValidationError] = []

    for spec in config.fields:
        value, present = _get_nested(output, spec.path)

        if not present or value is None:
            if spec.required:
                errors.append(ValidationError(path=spec.path, message="required field missing or null"))
            continue

        check = _TYPE_CHECKS.get(spec.type)
        if check and not check(value):
            errors.append(
                ValidationError(
                    path=spec.path,
                    message=f"expected type {spec.type}, got {type(value).__name__}",
                )
            )

    return errors
