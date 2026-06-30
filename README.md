# Multi-Source Candidate Data Transformer

docs/readme-accuracy-pass
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/)
[![pytest](https://img.shields.io/badge/tests-26%20passed-green.svg)](https://pytest.org/)
=======
Turns messy, multi-source candidate
data (recruiter CSV, ATS JSON, GitHub, resumes, recruiter notes) into one
canonical, provenance-tracked candidate profile, projectable into any
runtime-configured output shape.
 main

A deterministic pipeline for the Eightfold Engineering Intern assignment. It
ingests candidate data from multiple sources — a recruiter CSV export, an
ATS JSON blob, a GitHub profile, a resume (PDF/DOCX), and free-text
recruiter notes — normalizes and deduplicates it across sources, and merges
everything into one canonical, provenance-tracked candidate profile. A
runtime-supplied config reshapes that profile into any output schema
without touching pipeline code.

The internal canonical record is built once per candidate and never shaped
for a specific consumer; a separate projection layer reads the active
config and produces whatever output shape was requested.

---

## Pipeline stages

```
Detect -> Extract (Claims) -> Normalize -> Identity Resolution
  -> Arbitration (Merge + Confidence) -> Canonical Build
  -> Project (config-driven) -> Validate
```

| Stage | Module | What it does |
| :--- | :--- | :--- |
| Detect | `pipeline/detect.py` | Sniffs file content (magic bytes, header shape, JSON key shape) rather than trusting extensions. |
| Extract | `pipeline/extractors/*.py` | One adapter per source type; each emits immutable `Claim` objects and never raises. |
| Normalize | `pipeline/normalize.py` | Phones → E.164, dates → `YYYY-MM`, country → ISO-3166 alpha-2, skills → taxonomy match. |
| Identity Resolution | `pipeline/identity.py` | Groups claims into one candidate via union-find: exact email → exact phone → fuzzy name+company. |
| Arbitration | `pipeline/arbitration.py` | Merge policy, per-field confidence scoring, conflict flagging, interval-union for `years_experience`. |
| Canonical Build | `pipeline/canonical_builder.py` | Assembles the immutable `CanonicalCandidate` record. |
| Project | `pipeline/projector.py` | Generic path-walker that reshapes the canonical record per the active `ProjectionConfig`. |
| Validate | `pipeline/validator.py` | Checks the projected output's types/required fields against the config that produced it. |

---

## Project structure

```
.
├── README.md
├── requirements.txt
├── cli.py                          # CLI entry point
├── pipeline/
│   ├── detect.py
│   ├── models.py                   # Claim, CanonicalCandidate, ProjectionConfig (pydantic)
│   ├── normalize.py
│   ├── identity.py
│   ├── arbitration.py
│   ├── canonical_builder.py
│   ├── projector.py
│   ├── validator.py
│   ├── pipeline.py                 # orchestrates all stages end-to-end
│   └── extractors/
│       ├── csv_extractor.py
│       ├── ats_json_extractor.py
│       ├── github_extractor.py
│       ├── resume_extractor.py
│       └── notes_extractor.py
├── taxonomy/
│   └── skills_taxonomy.json        # ~75 seeded canonical skills + aliases
├── sample_data/
│   ├── recruiter_export.csv
│   ├── ats_export.json
│   ├── resume_sample.pdf
│   ├── recruiter_notes.txt
│   └── configs/
│       ├── default_config.json
│       └── custom_config.json
└── tests/
    ├── test_normalize.py
    ├── test_identity.py
    ├── test_arbitration.py
    ├── test_pipeline_e2e.py
    └── test_edge_cases.py
```

---

## Tech stack

| Library | Used for |
| :--- | :--- |
| `pydantic` (v2) | Canonical model + config validation |
| `phonenumbers` | E.164 phone normalization (Google's libphonenumber port) |
| `python-dateutil` | Flexible date parsing for resume/ATS date strings |
| `rapidfuzz` | Fuzzy skill-token and identity name+company matching |
| `requests` | GitHub public REST API calls |
| `pdfplumber` / `python-docx` | Resume text extraction (PDF / DOCX) |
| `click` | CLI |
| `pytest` | Test suite |

No ML/NER models — extraction is deterministic regex plus the skills
taxonomy lookup, per the assignment's constraints.

---

## Canonical candidate schema

`pipeline/models.py::CanonicalCandidate` — the internal record built once
per candidate, before any projection:

| Field | Type | Notes |
| :--- | :--- | :--- |
| `candidate_id` | `str` | `sha256(primary_email)`, or `sha256(full_name + earliest_source_id)` if no email — deterministic either way |
| `full_name` | `str` | Highest-confidence scalar claim |
| `emails` / `phones` | `list[str]` | Union + dedupe; phones in E.164 |
| `location` | `{city, region, country}` | `country` as ISO-3166 alpha-2 |
| `links` | `{linkedin, github, portfolio, other[]}` | |
| `headline` | `str \| None` | |
| `years_experience` | `float \| None` | Interval-union of experience date ranges (see below) |
| `skills` | `[{name, confidence, sources[]}]` | Canonical taxonomy names only |
| `experience` | `[{company, title, start, end, summary, sources[], confidence}]` | Dates as `YYYY-MM` |
| `education` | `[{institution, degree, field, end_year}]` | |
| `provenance` | `[{field, source, method, conflict}]` | Where every value came from, and whether sources disagreed |
| `overall_confidence` | `float` | Weighted mean of populated field confidences, penalized for missing required fields |
| `sources_processed` | `list[str]` | Which source types contributed |
| `warnings` | `list[str]` | e.g. `low_confidence_identity_match`, unresolved-field notices |

---

## Identity resolution & merge policy

**Candidate grouping**, in priority order:
1. Exact normalized-email match.
2. Exact normalized-phone match.
3. Fuzzy name + company match (`rapidfuzz.fuzz.ratio > 90`) — only attempted
   on sources with no email/phone claim at all, and tagged with a
   `low_confidence_identity_match` warning since it's the weakest signal.

Implemented as union-find over source IDs with an email/phone index built
in one pass, so grouping stays close to linear; only the small leftover
pool with no contact info goes through pairwise fuzzy comparison.

**Field merge**:
- Scalar fields (`full_name`, `headline`) — highest-confidence claim wins.
  If the top two values are within a 0.05 confidence margin, the winner is
  still used but the disagreement is recorded as a `conflict` in
  provenance rather than hidden.
- List fields (`emails`, `phones`, `skills`) — union + dedupe, normalized
  values that match across 2+ independent sources get a corroboration
  bonus.
- `years_experience` — every `[start, end]` range is converted to
  months-since-epoch, sorted, and merged via interval union before
  summing, so overlapping/concurrent jobs don't inflate the total.
  Worked example: Job A Jan–Dec 2025 + Job B Jun 2025–May 2026 unions to
  17 months (≈1.4 years), not the naive 24-month sum. Covered in
  `tests/test_arbitration.py`.

---

## Confidence scoring

```
confidence = W_source * W_method * W_position
```

| Weight | Values | Why |
| :--- | :--- | :--- |
| `W_source` | structured `1.0` / unstructured `0.7` | CSV/ATS rows are recruiter/system-verified; GitHub/resume/notes are self-reported or inferred |
| `W_method` | direct `1.0` / regex-on-section `0.85` / heuristic `0.7` | how directly the value was read off the source |
| `W_position` | explicit field `1.0` / named section `0.9` / free prose `0.65` | where in the document the value sat |

**Corroboration**: `final = min(1.0, base + 0.15 * (corroborating_sources - 1))`
— each additional independent source agreeing on the same normalized value
boosts confidence, capped at 1.0.

**`overall_confidence`**: weighted mean of all populated top-level field
confidences, multiplied by `0.9` for each `required` field (per the active
projection config) that resolved to null — compounding, so two missing
required fields is a stronger signal than one.

All weights/thresholds are named constants with inline rationale in
`pipeline/arbitration.py` and `pipeline/identity.py`
(`W_SOURCE`, `W_METHOD`, `W_POSITION`, `CONFLICT_MARGIN`,
`CORROBORATION_BONUS`, `NAME_COMPANY_FUZZY_THRESHOLD`, `SKILL_FUZZY_THRESHOLD`,
`REQUIRED_NULL_PENALTY`).

---

## Runtime-configurable projection

`pipeline/projector.py` walks a `ProjectionConfig` against the canonical
record — no pipeline code branches on which fields were requested:

```json
{
  "fields": [
    { "path": "full_name", "type": "string", "required": true },
    { "path": "primary_email", "from": "emails[0]", "type": "string", "required": true },
    { "path": "phone", "from": "phones[0]", "type": "string", "normalize": "E164" },
    { "path": "skills", "from": "skills[].name", "type": "string[]", "normalize": "canonical" }
  ],
  "include_confidence": true,
  "include_provenance": false,
  "on_missing": "null"
}
```

- `from` supports dotted/bracket paths, including bare `[]` to map over a
  list (`skills[].name`).
- `normalize` supports `E164`, `canonical` (skills), `iso3166`, `lowercase`.
- `on_missing`: `"null"` sets the field null, `"omit"` drops the key
  entirely, `"error"` raises a typed `ProjectionError` naming the path
  (caught at the CLI boundary, never a raw traceback).
- The projector only emits keys explicitly listed in `fields[]` (plus
  `overall_confidence`/`provenance` if their toggles are on) — a config
  requesting 4 fields produces exactly those 4 fields, never silently more.
- `pipeline/validator.py` then checks the projected output's types and
  required fields against that same config.

See `sample_data/configs/default_config.json` and `custom_config.json` for
two working examples.

---

## Setup

Run all commands from the repo root (the directory containing this README).

```bash
python -m venv venv
source venv/bin/activate          # venv\Scripts\activate on Windows
pip install -r requirements.txt
```

## Running the CLI

```bash
# Default schema, all sample sources
python cli.py \
  --csv sample_data/recruiter_export.csv \
  --ats-json sample_data/ats_export.json \
  --resume sample_data/resume_sample.pdf \
  --notes sample_data/recruiter_notes.txt \
  --config sample_data/configs/default_config.json

# Custom config: subset of fields, emails[0] renamed to primary_email,
# phone normalized to E.164, skills canonicalized, provenance off
python cli.py \
  --csv sample_data/recruiter_export.csv \
  --ats-json sample_data/ats_export.json \
  --resume sample_data/resume_sample.pdf \
  --config sample_data/configs/custom_config.json

# GitHub is supported too (hits the real public API)
python cli.py --csv sample_data/recruiter_export.csv --github-url https://github.com/octocat

# Write to a file instead of stdout
python cli.py --csv ... --resume ... --out out.json
```

`cli.py` adds its own directory to `sys.path` on startup, so it runs the
same way regardless of working directory. At least one **structured**
source (`--csv` or `--ats-json`) and one **unstructured** source
(`--github-url`, `--resume`, or `--notes`) must produce usable claims, or
the CLI exits with a clear error message — never a stack trace.

### Example output (custom config, run against the sample data)

```json
[
  {
    "full_name": "Asha Verma",
    "primary_email": "asha.verma@example.com",
    "phone": "+919876543210",
    "skills": ["Python", "Excel", "Docker", "PostgreSQL", "JavaScript", "AWS", "React"],
    "overall_confidence": 0.96
  }
]
```

## Running tests

```bash
python -m pytest tests -q
```

26 tests across 5 files:
- `test_normalize.py` — phone/date/skill edge cases (typos, aliases, "Present").
- `test_identity.py` — email/phone/fuzzy-name matching, deterministic candidate IDs.
- `test_arbitration.py` — conflict-margin flagging, interval-union math (incl. the worked example above).
- `test_pipeline_e2e.py` — full run against `sample_data/`, determinism across repeated runs.
- `test_edge_cases.py` — missing/empty/malformed sources, missing source-group, all degrading without a crash.

---

## Edge cases handled

- **Missing, empty, or malformed source file** (no header CSV, truncated JSON, unreadable PDF) — the extractor logs a warning and returns no claims; the run continues.
- **Two sources disagree on a scalar field within the confidence margin** — the higher-confidence value wins, but a `conflict: true` provenance entry records the disagreement rather than hiding it.
- **Overlapping/concurrent employment dates** — interval union prevents `years_experience` from double-counting concurrent jobs.
- **Skill typos/abbreviations** (`"py"`, `"JS"`, `"Mircosoft Excel"`) — resolved via the 3-tier taxonomy match (exact → alias → fuzzy `> 85`), or dropped if nothing matches closely enough — never invented.
- **A custom config's `from` path doesn't exist** on a given candidate — resolved per `on_missing` (`null`/`omit`/`error`), never an unhandled exception.
- **No source supplies an email** — identity falls back to phone, then fuzzy name+company, with the match tagged as lower-confidence.

---

## Performance characteristics

- Extraction & normalization: O(n) in the number of claims.
- Identity resolution: near-linear — a single email/phone index pass plus
  union-find merges; the only O(k²) step is pairwise fuzzy name+company
  comparison, and it's scoped to just the leftover sources with no
  email/phone claim at all, not the full candidate set.
- Projection: O(f) in the number of fields requested by the config.

---

## Assumptions & deliberate descopes

- **No live LinkedIn scraping.** LinkedIn's ToS prohibits unauthenticated
  scraping. This implementation doesn't include a LinkedIn extractor — the
  design would accept an already-exported LinkedIn profile JSON through
  the same ATS-JSON-style adapter pattern, but wiring that adapter was
  descoped under time pressure in favor of GitHub (a real, legitimate
  public API) and resumes.
- **No ML/NER.** All extraction is deterministic regex + the skills
  taxonomy. Resume experience/education sections are captured as
  low-confidence summary blocks rather than split into structured
  `company`/`title`/`start`/`end` fields, since reliable structured
  extraction from free-form resume prose needs NER.
- **Skills taxonomy is a closed, hand-seeded set** (~75 common tech
  skills), not an exhaustive external taxonomy API. Unmatched tokens are
  dropped, not guessed.
- **Country/region normalization** uses a small hand-seeded lookup table,
  not a full ISO-3166 dataset.
- **Single-process, in-memory pipeline** — no distributed batch queue or
  streaming I/O; identity resolution is the only piece explicitly built
  for scale (union-find + indexed lookup over O(n²) pairwise comparison).
- **Phone region inference** falls back `IN -> US` when no location hint
  is available; ambiguous national-format numbers from other regions are
  rejected to `null` rather than guessed.
