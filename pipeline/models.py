"""Pydantic models shared across the pipeline: Claim (pre-merge fact),
CanonicalCandidate (post-merge record), ProvenanceRecord, and ProjectionConfig
(the runtime-configurable output shape)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

SourceType = Literal["structured", "unstructured"]

# Method tiers feed directly into the confidence formula (see arbitration.py).
# "direct" = a named column/field map (CSV header, JSON key, API field).
# "regex_section" = pulled via regex from a recognizable section (e.g. "Skills:" block).
# "heuristic" = inferred from free prose with no structural anchor (lowest trust).
ExtractionMethod = Literal["direct", "regex_section", "heuristic"]

# Position tiers feed W_position in the confidence formula.
DocPosition = Literal["explicit_field", "named_section", "free_prose"]


class Claim(BaseModel):
    """An immutable, atomic fact extracted from one source about one field.

    Claims are the only thing extractors are allowed to produce. They are
    normalized in-place value-wise (normalize.py returns a new Claim) and then
    consumed by identity.py / arbitration.py. Nothing upstream of arbitration
    is allowed to merge values across sources -- that keeps each stage
    independently testable.
    """

    model_config = ConfigDict(frozen=True)

    value: Any
    target_field: str  # dotted canonical path, e.g. "emails", "experience.company"
    extraction_method: ExtractionMethod
    source_id: str  # e.g. "csv:recruiter_export.csv", "github:octocat"
    source_type: SourceType
    doc_position: DocPosition
    raw_text_snippet: Optional[str] = None
    normalization_failed: bool = False


class ProvenanceEntry(BaseModel):
    field: str
    source: str
    method: ExtractionMethod
    conflict: bool = False


class SkillEntry(BaseModel):
    name: str
    confidence: float
    sources: list[str] = Field(default_factory=list)


class ExperienceEntry(BaseModel):
    company: Optional[str] = None
    title: Optional[str] = None
    start: Optional[str] = None  # YYYY-MM
    end: Optional[str] = None  # YYYY-MM, "Present" resolved to run-month upstream
    summary: Optional[str] = None
    sources: list[str] = Field(default_factory=list)
    confidence: float = 0.0


class EducationEntry(BaseModel):
    institution: Optional[str] = None
    degree: Optional[str] = None
    field: Optional[str] = None
    end_year: Optional[int] = None


class Location(BaseModel):
    city: Optional[str] = None
    region: Optional[str] = None
    country: Optional[str] = None  # ISO-3166 alpha-2


class Links(BaseModel):
    linkedin: Optional[str] = None
    github: Optional[str] = None
    portfolio: Optional[str] = None
    other: list[str] = Field(default_factory=list)


class CanonicalCandidate(BaseModel):
    """The single internal source of truth for one candidate. Never shaped
    for an external consumer directly -- projector.py reads this and the
    active ProjectionConfig to build whatever output shape was requested."""

    model_config = ConfigDict(frozen=True)

    candidate_id: str
    full_name: str
    emails: list[str] = Field(default_factory=list)
    phones: list[str] = Field(default_factory=list)
    location: Location = Field(default_factory=Location)
    links: Links = Field(default_factory=Links)
    headline: Optional[str] = None
    years_experience: Optional[float] = None
    skills: list[SkillEntry] = Field(default_factory=list)
    experience: list[ExperienceEntry] = Field(default_factory=list)
    education: list[EducationEntry] = Field(default_factory=list)
    provenance: list[ProvenanceEntry] = Field(default_factory=list)
    overall_confidence: float = 0.0
    sources_processed: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    pipeline_run_timestamp: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


# ---------------------------------------------------------------------------
# Projection config (the "configurable output" requirement)
# ---------------------------------------------------------------------------

FieldType = Literal["string", "string[]", "number", "boolean", "object", "object[]"]
NormalizeKind = Literal["E164", "canonical", "iso3166", "lowercase"]
OnMissing = Literal["null", "omit", "error"]


class FieldSpec(BaseModel):
    path: str  # output key, supports dotted nesting e.g. "location.city"
    from_: Optional[str] = Field(default=None, alias="from")
    type: FieldType
    normalize: Optional[NormalizeKind] = None
    required: bool = False

    model_config = ConfigDict(populate_by_name=True)

    @property
    def source_path(self) -> str:
        return self.from_ if self.from_ is not None else self.path


class ProjectionConfig(BaseModel):
    fields: list[FieldSpec]
    include_confidence: bool = True
    include_provenance: bool = True
    on_missing: OnMissing = "null"
