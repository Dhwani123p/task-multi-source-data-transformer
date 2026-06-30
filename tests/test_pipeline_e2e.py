from pathlib import Path

from pipeline.pipeline import run_pipeline

SAMPLE_DIR = Path(__file__).resolve().parent.parent / "sample_data"


def test_pipeline_runs_end_to_end_on_sample_data():
    results = run_pipeline(
        csv_path=str(SAMPLE_DIR / "recruiter_export.csv"),
        resume_path=str(SAMPLE_DIR / "resume_sample.pdf"),
        notes_path=str(SAMPLE_DIR / "recruiter_notes.txt"),
        ats_json_path=str(SAMPLE_DIR / "ats_export.json"),
    )
    assert len(results) >= 1

    asha = next(r for r in results if r["full_name"] == "Asha Verma")
    assert "asha.verma@example.com" in asha["emails"]
    assert asha["overall_confidence"] > 0
    assert "Python" in [s["name"] for s in asha["skills"]]
    assert "provenance" in asha


def test_pipeline_is_deterministic_across_runs():
    kwargs = dict(
        csv_path=str(SAMPLE_DIR / "recruiter_export.csv"),
        resume_path=str(SAMPLE_DIR / "resume_sample.pdf"),
    )
    first = run_pipeline(**kwargs)
    second = run_pipeline(**kwargs)
    assert first == second
