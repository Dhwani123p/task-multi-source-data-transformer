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


def test_email_at_end_of_sentence_does_not_split_identity(tmp_path):
    # A notes/resume email regex match can pick up the sentence's trailing
    # period (e.g. "...reach me at a@b.com."). If that period isn't
    # stripped, "a@b.com" and "a@b.com." normalize to different strings and
    # the same person gets split into two candidates instead of merged.
    csv_path = tmp_path / "recruiter.csv"
    csv_path.write_text(
        "name,email,phone\nRohan Mehta,rohan.mehta@testmail.com,+919988776655\n",
        encoding="utf-8",
    )
    notes_path = tmp_path / "notes.txt"
    notes_path.write_text(
        "Solid data engineer.\nReach Rohan at rohan.mehta@testmail.com.\n",
        encoding="utf-8",
    )

    results = run_pipeline(csv_path=str(csv_path), notes_path=str(notes_path))
    assert len(results) == 1
    assert results[0]["emails"] == ["rohan.mehta@testmail.com"]


def test_prose_with_commas_is_not_misdetected_as_csv(tmp_path):
    # Free-text notes routinely contain commas ("Strong candidate, 5 YOE.").
    # A naive "first line has a comma" CSV sniff would misclassify this file
    # and silently extract nothing useful from it.
    csv_path = tmp_path / "recruiter.csv"
    csv_path.write_text(
        "name,email,phone\nAsha Verma,asha@example.com,+919876543210\n",
        encoding="utf-8",
    )
    notes_path = tmp_path / "notes.txt"
    notes_path.write_text(
        "Strong candidate, very responsive, 5 years of experience.\n",
        encoding="utf-8",
    )

    results = run_pipeline(csv_path=str(csv_path), notes_path=str(notes_path))
    assert len(results) >= 1
