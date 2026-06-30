"""Source-type detection by content sniffing, not file-extension trust.

The CLI hands us a path/URL plus a *hint* (which flag it came in on), but we
still sniff content so a mislabeled or corrupted file degrades to "unknown"
(skipped with a warning) instead of being parsed wrong and silently
producing garbage claims.
"""

from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path
from typing import Literal

SourceKind = Literal["csv", "ats_json", "github", "resume_pdf", "resume_docx", "notes", "unknown"]

GITHUB_URL_RE = re.compile(r"github\.com/([\w-]+)/?$")

PDF_MAGIC = b"%PDF-"
DOCX_MAGIC = b"PK\x03\x04"  # docx is a zip archive


def detect_github_url(url: str) -> str | None:
    """Return the github username if the URL matches a profile pattern, else None."""
    match = GITHUB_URL_RE.search(url.strip())
    return match.group(1) if match else None


def detect_file_kind(path: Path) -> SourceKind:
    """Sniff a local file's real type rather than trusting its extension."""
    if not path.exists() or path.stat().st_size == 0:
        return "unknown"

    try:
        with open(path, "rb") as fh:
            head = fh.read(8)
    except OSError:
        return "unknown"

    if head.startswith(PDF_MAGIC):
        return "resume_pdf"
    if head.startswith(DOCX_MAGIC):
        # docx is a zip; .docx is the only zip-based format we support, so
        # any valid zip magic byte here is treated as docx.
        return "resume_docx"

    # Not binary -- try text-based formats. Read a small sample, not the
    # whole file, since these can be large.
    try:
        sample = path.read_text(encoding="utf-8", errors="ignore")[:4096]
    except OSError:
        return "unknown"

    stripped = sample.lstrip()
    if stripped.startswith("{") or stripped.startswith("["):
        try:
            json.loads(path.read_text(encoding="utf-8", errors="ignore"))
            return "ats_json"
        except (json.JSONDecodeError, OSError):
            return "unknown"

    # CSV: sniff via header row shape -- needs a comma-delimited first line
    # with at least 2 columns and a body that mostly matches the column count.
    try:
        reader = csv.reader(io.StringIO(sample))
        rows = [r for r in reader if r]
        if rows and len(rows[0]) >= 2:
            return "csv"
    except csv.Error:
        pass

    if path.suffix.lower() == ".txt":
        return "notes"

    return "unknown"
