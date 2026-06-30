"""CLI entry point.

Usage:
    python cli.py --csv path --ats-json path --github-url url --resume path \
        --notes path --config path --out path

Any subset of source flags may be supplied as long as at least one
structured and one unstructured source produce usable claims overall;
otherwise the run exits with a clear error message, not a stack trace.
"""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

# Allow `python cli.py ...` to work regardless of the caller's cwd, since
# "pipeline" is a plain top-level package living next to this file, not an
# installed package.
sys.path.insert(0, str(Path(__file__).resolve().parent))

import click

from pipeline.models import ProjectionConfig
from pipeline.pipeline import PipelineInputError, run_pipeline
from pipeline.projector import ProjectionError


@click.command()
@click.option("--csv", "csv_path", default=None, help="Path to recruiter CSV export.")
@click.option("--ats-json", "ats_json_path", default=None, help="Path to ATS JSON blob.")
@click.option("--github-url", default=None, help="GitHub profile URL, e.g. https://github.com/octocat")
@click.option("--resume", "resume_path", default=None, help="Path to resume PDF/DOCX.")
@click.option("--notes", "notes_path", default=None, help="Path to recruiter notes .txt.")
@click.option("--config", "config_path", default=None, help="Path to a projection config JSON. Default schema used if omitted.")
@click.option("--out", "out_path", default=None, help="Write output JSON here instead of stdout.")
@click.option("--verbose", is_flag=True, help="Show warning-level pipeline logs.")
def main(csv_path, ats_json_path, github_url, resume_path, notes_path, config_path, out_path, verbose):
    logging.basicConfig(level=logging.WARNING if verbose else logging.ERROR, format="%(levelname)s %(name)s: %(message)s")

    config = None
    if config_path:
        try:
            raw = json.loads(open(config_path, encoding="utf-8").read())
            config = ProjectionConfig.model_validate(raw)
        except (OSError, json.JSONDecodeError) as exc:
            click.echo(f"Error: could not read config {config_path}: {exc}", err=True)
            sys.exit(1)

    try:
        results = run_pipeline(
            csv_path=csv_path,
            ats_json_path=ats_json_path,
            github_url=github_url,
            resume_path=resume_path,
            notes_path=notes_path,
            config=config,
        )
    except PipelineInputError as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)
    except ProjectionError as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)

    output_json = json.dumps(results, indent=2, default=str)
    if out_path:
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(output_json)
        click.echo(f"Wrote {len(results)} candidate(s) to {out_path}")
    else:
        click.echo(output_json)


if __name__ == "__main__":
    main()
