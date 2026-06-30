from pathlib import Path

import pytest

from pipeline.pipeline import PipelineInputError, run_pipeline

SAMPLE_DIR = Path(__file__).resolve().parent.parent / "sample_data"


def test_missing_structured_source_raises_clear_input_error(tmp_path):
    # Only an unstructured source supplied -> the brief requires at least
    # one from each group; this should fail with a typed, catchable error,
    # not a crash deep in the pipeline.
    with pytest.raises(PipelineInputError):
        run_pipeline(resume_path=str(SAMPLE_DIR / "resume_sample.pdf"))


def test_malformed_csv_degrades_gracefully(tmp_path):
    bad_csv = tmp_path / "broken.csv"
    bad_csv.write_text("", encoding="utf-8")  # empty file, no header

    # Structured source produces no usable claims, but ATS JSON (structured)
    # + resume (unstructured) still satisfy the group requirement, so the
    # run should complete rather than raise.
    results = run_pipeline(
        csv_path=str(bad_csv),
        ats_json_path=str(SAMPLE_DIR / "ats_export.json"),
        resume_path=str(SAMPLE_DIR / "resume_sample.pdf"),
    )
    assert isinstance(results, list)
    assert len(results) >= 1


def test_missing_file_path_does_not_crash(tmp_path):
    nonexistent = tmp_path / "does_not_exist.csv"
    with pytest.raises(PipelineInputError):
        # csv missing + only resume present -> still no structured source,
        # same typed error as the "no sources" case, not an OSError/crash.
        run_pipeline(csv_path=str(nonexistent), resume_path=str(SAMPLE_DIR / "resume_sample.pdf"))


def test_truncated_json_degrades_gracefully(tmp_path):
    bad_json = tmp_path / "truncated.json"
    bad_json.write_text('{"candidate_name": "Bro', encoding="utf-8")

    results = run_pipeline(
        ats_json_path=str(bad_json),
        csv_path=str(SAMPLE_DIR / "recruiter_export.csv"),
        resume_path=str(SAMPLE_DIR / "resume_sample.pdf"),
    )
    assert isinstance(results, list)
    assert len(results) >= 1
