# Multi-Source Candidate Data Transformer

Eightfold Engineering Intern assignment. Turns messy, multi-source candidate
data (recruiter CSV, ATS JSON, GitHub, resumes, recruiter notes) into one
canonical, provenance-tracked candidate profile, projectable into any
runtime-configured output shape.

## Pipeline

```
Detect -> Extract (Claims) -> Normalize -> Identity Resolution
  -> Arbitration (Merge + Confidence) -> Canonical Build
  -> Project (config-driven) -> Validate
```

See `pipeline/` -- one module per stage. Each extractor only emits immutable
`Claim` objects; nothing upstream of arbitration merges values across
sources, so each stage is independently testable.

## Setup

Run all commands from the repo root (the directory containing this README).

```bash
python -m venv venv
source venv/bin/activate          # venv\Scripts\activate on Windows
pip install -r requirements.txt
```

(Dependencies: `pydantic`, `phonenumbers`, `python-dateutil`, `rapidfuzz`,
`requests`, `pdfplumber`, `python-docx`, `click`, `pytest`.)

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

# GitHub is supported too (hits the real public API):
python cli.py --csv sample_data/recruiter_export.csv --github-url https://github.com/octocat

# Write to a file instead of stdout
python cli.py --csv ... --resume ... --out out.json
```

`cli.py` adds its own directory to `sys.path` on startup, so it can be run
from any working directory: `python cli.py ...`, `python /path/to/cli.py ...`,
or `cd` into the repo and run it there -- all work the same.

At least one **structured** source (`--csv` or `--ats-json`) and one
**unstructured** source (`--github-url`, `--resume`, or `--notes`) must
produce usable claims, or the CLI exits with a clear error (not a
stack trace).

## Running tests

```bash
python -m pytest tests -q
```

26 tests covering normalization edge cases (phone/date/skill), identity
resolution (email/phone/fuzzy matching), arbitration (conflict margin,
interval-union math for `years_experience`), a full end-to-end run against
`sample_data/`, and explicit malformed/missing-source edge cases.

## Design decisions worth knowing for review

- **Confidence formula**: `confidence = W_source * W_method * W_position`,
  with a corroboration bonus when 2+ independent sources agree on the same
  normalized value. Weights and thresholds are documented inline in
  `arbitration.py` and `identity.py` (search for the constants
  `W_SOURCE`, `W_METHOD`, `W_POSITION`, `CONFLICT_MARGIN`,
  `CORROBORATION_BONUS`, `NAME_COMPANY_FUZZY_THRESHOLD`,
  `SKILL_FUZZY_THRESHOLD`).
- **Identity matching priority**: exact email -> exact phone -> fuzzy
  name+company (rapidfuzz ratio > 90, tagged with a
  `low_confidence_identity_match` warning). Implemented with a union-find
  over source IDs so merging stays close to linear; only the leftover pool
  with no email/phone at all goes through pairwise fuzzy comparison.
- **years_experience**: experience date ranges are converted to
  months-since-epoch and merged via interval union before summing, so
  overlapping/concurrent jobs don't inflate the total. Worked example: Job A
  Jan-Dec 2025 + Job B Jun 2025-May 2026 unions to 17 months (~1.4 years),
  not the naive 24-month sum. Covered by `test_arbitration.py`.
- **Canonical vs. projection separation**: `canonical_builder.py` always
  produces the full internal record; `projector.py` is a generic path-walker
  that reshapes it per the active `ProjectionConfig` (`fields[].path`/`from`/
  `type`/`normalize`/`required`, `include_confidence`, `include_provenance`,
  `on_missing`). The projector only emits keys explicitly listed in
  `fields[]` (plus `overall_confidence`/`provenance` if their toggles are
  on) -- a config requesting 4 fields produces exactly those 4 fields, never
  silently more. No pipeline code branches on which output shape was
  requested.

## Assumptions & deliberate descopes

- **No live LinkedIn scraping.** LinkedIn's ToS prohibits unauthenticated
  scraping; the brief allows treating LinkedIn as "profile fields available."
  This implementation does not include a LinkedIn extractor — the design
  would accept an already-exported LinkedIn profile JSON (e.g. from a
  data-export request) through the same ATS-JSON-style adapter pattern, but
  building/wiring that adapter was descoped under time pressure in favor of
  GitHub (which has a real, legitimate public API) and resumes.
- **No ML/NER.** All extraction is deterministic regex + the skills
  taxonomy (`taxonomy/skills_taxonomy.json`, ~75 seeded skills). Resume
  experience/education sections are captured as low-confidence summary
  blocks rather than split into structured `company`/`title`/`start`/`end`
  fields, since reliable structured extraction from free-form resume prose
  needs NER and was out of scope.
- **Skills taxonomy is a closed, hand-seeded set** (~75 common tech skills),
  not an exhaustive external taxonomy API. Unmatched tokens are dropped
  rather than guessed.
- **Country/region normalization** uses a small hand-seeded lookup table,
  not a full ISO-3166 dataset.
- **Single-process, in-memory pipeline** — no distributed batch queue.
  Identity resolution avoids O(n²) work via a union-find + indexed
  email/phone lookup, which is the only requirement called out for scale;
  true "thousands of candidates" throughput would also want streaming I/O
  and batched GitHub API calls, which weren't built.
- **Phone region inference** falls back IN -> US when no location hint is
  available, per the brief; this is a coarse heuristic and will reject
  ambiguous national-format numbers from other regions to null rather than
  guess.

## Output schema

See `pipeline/models.py::CanonicalCandidate` for the full internal schema,
and `sample_data/configs/default_config.json` / `custom_config.json` for
example projection configs.
