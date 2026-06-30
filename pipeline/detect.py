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

    # CSV: sniff via header row shape. A bare "first row has >=1 comma"
    # check is too weak -- ordinary prose sentences ("Strong candidate,
    # 5 years experience.") also split into multiple comma-separated
    # fields and would false-positive as CSV. Require: (a) at least two
    # rows, (b) the second row's column count matches the header's (real
    # CSV rows are rectangular; comma counts in prose vary line to line),
    # and (c) the header row itself looks like short field names, not
    # sentence fragments (no sentence punctuation, no long multi-word
    # fields).
    try:
        reader = csv.reader(io.StringIO(sample))
        rows = [r for r in reader if r]
    except csv.Error:
        rows = []

    if len(rows) >= 2 and len(rows[1]) == len(rows[0]) and _looks_like_csv_header(rows[0]):
        return "csv"

    if path.suffix.lower() == ".txt":
        return "notes"

    return "unknown"


def _looks_like_csv_header(row: list[str]) -> bool:
    """A real CSV header is a row of short field-name tokens (name, email,
    current_company, ...), not prose. Reject rows where any field reads
    like a sentence fragment -- this is what keeps free-text notes (which
    often contain commas) from being misdetected as CSV."""
    if len(row) < 2:
        return False
    for field in row:
        field = field.strip()
        if not field:
            return False
        if len(field.split()) > 2:
            return False
        if any(ch in field for ch in ".!?"):
            return False
    return True
