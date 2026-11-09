"""CANONICAL SCHEDULE-CONTENT EVIDENCE — one machine-readable contract.

WHAT THIS IS
============
The pure, stdlib-only canonicalisation shared by the schedule renderer, the shop-drawing
package and the schedule-artifact verifier:

  * a canonical cell string, so the human table and the machine block cannot disagree
    about how a value is written;
  * the existing SOURCE-EVIDENCE fingerprint payload (document identity + scoped pages +
    ordered raw members), moved here so the verifier can recompute it without importing
    the production schedule boundary;
  * the content-evidence payload (source identity, ordered schedule rows, total, paired
    states and the project-wide disclosure) and its fingerprint;
  * the exact text block the scoped sheet appends, and a strict parser for it.

WHAT THIS IS NOT
================
No source bytes are read or hashed. A fingerprint here proves agreement about RECORDED
DATA; it never establishes source-PDF authenticity, engineering correctness or
fabrication readiness. No reportlab, pypdf, database or configuration import.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from typing import Any

__all__ = [
    "NOT_STATED",
    "SCHEDULE_CONTENT_SCHEMA",
    "SCHEDULE_CONTENT_START",
    "SCHEDULE_CONTENT_CONTINUED",
    "ScheduleContentBlockError",
    "schedule_cell",
    "canonical_json",
    "scope_evidence_payload",
    "scope_evidence_fingerprint",
    "content_fingerprint",
    "build_schedule_evidence",
    "project_wide_projection",
    "schedule_content_lines",
    "parse_schedule_content_block",
]

NOT_STATED = "NOT STATED"
SCHEDULE_CONTENT_SCHEMA = "steelspec-schedule-content-evidence-1"
SCHEDULE_EVIDENCE_SCHEMA = "steelspec-scope-evidence-snapshot-1"
SCHEDULE_CONTENT_START = "SCHEDULE-CONTENT v1"
SCHEDULE_CONTENT_CONTINUED = "SCHEDULE-CONTENT v1 CONTINUED"

_RAW_MEMBER_SCOPE_FIELDS = (
    "mark", "section", "length_mm", "quantity", "assembly_reference",
)
_ROW_FIELDS = ("index", "mark", "section", "approved_section", "length_mm", "quantity")
_SOURCE_FIELDS = (
    "document_id", "content_sha256", "drawing_id", "drawing_set_id",
    "drawing_number", "revision", "page_number", "page_numbers", "page_count",
    "evidence_fingerprint",
)
_FINGERPRINT = re.compile(r"[0-9a-f]{64}")


class ScheduleContentBlockError(ValueError):
    """A canonical schedule-content block that cannot be read as one exact contract."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


def _reject_non_json(value: Any):
    raise TypeError(
        "schedule evidence contains a non-JSON value of type "
        f"{type(value).__name__}; no digest is invented for it.")


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def schedule_cell(value: Any) -> str:
    """The ONE string form a schedule value takes in the table and the machine block."""
    if value is None:
        return NOT_STATED
    text = str(value).strip()
    return text or NOT_STATED


def canonical_json(value: Any) -> str:
    """The one canonical JSON rule used for every digest and block line."""
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
        allow_nan=False, default=_reject_non_json)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _document_value(document: Any, name: str) -> Any:
    if isinstance(document, Mapping):
        return document.get(name)
    return getattr(document, name, None)


def scope_evidence_payload(
    *,
    project_id: str,
    document: Any,
    pages: Sequence[Mapping[str, Any]],
    selected_drawing_id: str | None,
) -> dict[str, Any]:
    """The exact SOURCE-EVIDENCE payload the scope fingerprint hashes."""
    page_projection = []
    for page in pages:
        members = []
        for member in page.get("raw_members") or ():
            if not isinstance(member, Mapping):
                continue
            members.append({
                field: member.get(field) for field in _RAW_MEMBER_SCOPE_FIELDS
            })
        page_projection.append({
            "page_number": page.get("page_number"),
            "drawing_number": _text(page.get("drawing_number")),
            "revision": _text(page.get("revision")),
            "parse_failed": bool(page.get("parse_failed", False)),
            "raw_members": members,
        })
    return {
        "schema": SCHEDULE_EVIDENCE_SCHEMA,
        "project_id": project_id,
        "document": {
            "document_id": _document_value(document, "document_id"),
            "drawing_id": _document_value(document, "drawing_id"),
            "drawing_set_id": _document_value(document, "drawing_set_id"),
            "content_sha256": _document_value(document, "content_sha256"),
            "page_count": _document_value(document, "page_count"),
            # The document row's OWN revision label, kept separate from every page's
            # recorded reading. None is the absence it is; it is never defaulted.
            "document_revision_label": _document_value(
                document, "document_revision_label"),
            "selected_drawing_id": selected_drawing_id,
        },
        "page_numbers": [page.get("page_number") for page in pages],
        "pages": page_projection,
    }


def scope_evidence_fingerprint(
    *,
    project_id: str,
    document: Any,
    pages: Sequence[Mapping[str, Any]],
    selected_drawing_id: str | None,
) -> str:
    return _sha256(canonical_json(scope_evidence_payload(
        project_id=project_id, document=document, pages=pages,
        selected_drawing_id=selected_drawing_id)))


def _row_projection(index: int, row: Any) -> dict[str, Any]:
    return {
        "index": index,
        "mark": schedule_cell(getattr(row, "mark", None)),
        "section": schedule_cell(getattr(row, "section", None)),
        "approved_section": schedule_cell(getattr(row, "approved_section", None)),
        "length_mm": schedule_cell(getattr(row, "length_mm", None)),
        "quantity": schedule_cell(getattr(row, "quantity", None)),
    }


def _project_wide_projection(schedule: Any) -> dict[str, Any]:
    return {
        "schedule_state": schedule.state,
        "row_count": len(schedule.rows),
        "row_marks": [row.mark for row in schedule.rows],
        "spelling_variants": [list(group) for group in schedule.spelling_variants],
        "conflicts": [
            {
                "mark": row.mark,
                "quantity": row.quantity,
                "conflicts": list(row.conflicts),
                "unresolved_conflicts": list(row.unresolved_conflicts),
                "statements": list(row.statements),
                # A page naming the mark under ANOTHER assembly is the cause of a membership
                # conflict; the canonical scoped evidence cites it too, so the two
                # projections say the same thing.
                "contradicting_statements": list(
                    getattr(row, "contradicting_statements", ())),
            }
            for row in schedule.untrustworthy
        ],
    }


def build_schedule_evidence(
    source: Mapping[str, Any],
    scoped_schedule: Any,
    project_wide_schedule: Any,
) -> dict[str, Any]:
    """The CONTENT-EVIDENCE payload the manifest echoes and the PDF block prints."""
    rows = [
        _row_projection(index, row)
        for index, row in enumerate(scoped_schedule.rows, start=1)
    ]
    quantities = [
        row.quantity for row in scoped_schedule.rows
        if isinstance(row.quantity, int) and not isinstance(row.quantity, bool)
    ]
    payload = {
        "schema": SCHEDULE_CONTENT_SCHEMA,
        "source": {field: source.get(field) for field in _SOURCE_FIELDS},
        "rows": rows,
        "row_count": len(rows),
        "total_occurrences": sum(quantities),
        "scoped_schedule_state": scoped_schedule.state,
        "scoped_spelling_variants": [
            list(group) for group in scoped_schedule.spelling_variants],
        "decisions_applied": [],
        "project_wide": _project_wide_projection(project_wide_schedule),
    }
    payload["fingerprint"] = content_fingerprint(payload)
    return payload


def content_fingerprint(evidence: Mapping[str, Any]) -> str:
    """The content-evidence digest: every field except the digest itself."""
    body = {key: value for key, value in evidence.items() if key != "fingerprint"}
    return _sha256(canonical_json(body))


def project_wide_projection(schedule: Any) -> dict[str, Any]:
    """The project-wide disclosure projection, public for the verifier's expectation."""
    return _project_wide_projection(schedule)


def schedule_content_lines(evidence: Mapping[str, Any]) -> list[str]:
    """The exact machine-readable appendix, in order."""
    states = {
        "scoped_schedule_state": evidence.get("scoped_schedule_state"),
        "project_wide_schedule_state": (
            (evidence.get("project_wide") or {}).get("schedule_state")),
    }
    total = {
        "row_count": evidence.get("row_count"),
        "total_occurrences": evidence.get("total_occurrences"),
    }
    lines = [
        SCHEDULE_CONTENT_START,
        "SOURCE " + canonical_json(evidence.get("source") or {}),
        "STATES " + canonical_json(states),
    ]
    lines.extend(
        "ROW " + canonical_json(row) for row in evidence.get("rows") or ())
    lines.append("TOTAL " + canonical_json(total))
    lines.append("FINGERPRINT " + str(evidence.get("fingerprint")))
    return lines


def _parse_json_line(line: str, prefix: str) -> Any:
    payload = line[len(prefix):].strip()
    try:
        return json.loads(payload)
    except (TypeError, ValueError) as error:
        raise ScheduleContentBlockError(
            "SCHEDULE_CONTENT_BLOCK_MALFORMED",
            f"the {prefix.strip()} line is not valid canonical JSON: {error}",
        ) from None


def parse_schedule_content_block(
    raw_page_texts: Sequence[str],
) -> dict[str, Any]:
    """Parse the one canonical block from RAW page text, or refuse.

    Raw text is essential: the prose checks normalise whitespace, which would destroy the
    block's line structure. Every deviation (missing/duplicate marker, wrong order, bad
    JSON, extra line, trailing content) is a named refusal.
    """
    collected: list[str] = []
    started = False
    finished = False
    for page_index, raw in enumerate(raw_page_texts):
        lines = [line.strip() for line in (raw or "").splitlines()]
        non_empty = [line for line in lines if line]
        if not started:
            starts = [line for line in non_empty if line == SCHEDULE_CONTENT_START]
            if not starts:
                continue
            if len(starts) > 1:
                raise ScheduleContentBlockError(
                    "SCHEDULE_CONTENT_BLOCK_DUPLICATE_START",
                    "the canonical block start marker appears more than once on a page.",
                )
            position = non_empty.index(SCHEDULE_CONTENT_START)
            collected.extend(non_empty[position + 1:])
            started = True
            finished = any(line.startswith("FINGERPRINT ")
                           for line in non_empty[position + 1:])
        else:
            if not non_empty:
                continue
            if SCHEDULE_CONTENT_START in non_empty:
                raise ScheduleContentBlockError(
                    "SCHEDULE_CONTENT_BLOCK_DUPLICATE_START",
                    "the canonical block start marker appears more than once.",
                )
            if SCHEDULE_CONTENT_CONTINUED not in non_empty:
                raise ScheduleContentBlockError(
                    "SCHEDULE_CONTENT_BLOCK_CONTINUATION",
                    f"page {page_index + 1} follows the block without a continuation "
                    "marker.",
                )
            if finished:
                raise ScheduleContentBlockError(
                    "SCHEDULE_CONTENT_BLOCK_TRAILING",
                    "content follows the canonical block's FINGERPRINT line.",
                )
            position = non_empty.index(SCHEDULE_CONTENT_CONTINUED)
            collected.extend(non_empty[position + 1:])
            finished = any(line.startswith("FINGERPRINT ")
                           for line in non_empty[position + 1:])
    if not started:
        raise ScheduleContentBlockError(
            "SCHEDULE_CONTENT_BLOCK_MISSING",
            "the scoped schedule sheet carries no canonical content block.",
        )

    sequence = [line for line in collected if line]
    if not sequence:
        raise ScheduleContentBlockError(
            "SCHEDULE_CONTENT_BLOCK_EMPTY", "the canonical block carries no lines.")

    position = 0
    if not sequence[position].startswith("SOURCE "):
        raise ScheduleContentBlockError(
            "SCHEDULE_CONTENT_BLOCK_ORDER", "the block must start with a SOURCE line.")
    source = _parse_json_line(sequence[position], "SOURCE ")
    position += 1
    if position >= len(sequence) or not sequence[position].startswith("STATES "):
        raise ScheduleContentBlockError(
            "SCHEDULE_CONTENT_BLOCK_ORDER", "the block must carry a STATES line.")
    states = _parse_json_line(sequence[position], "STATES ")
    position += 1

    rows: list[dict[str, Any]] = []
    while position < len(sequence) and sequence[position].startswith("ROW "):
        rows.append(_parse_json_line(sequence[position], "ROW "))
        position += 1

    if position >= len(sequence) or not sequence[position].startswith("TOTAL "):
        raise ScheduleContentBlockError(
            "SCHEDULE_CONTENT_BLOCK_ORDER", "the block must carry a TOTAL line.")
    total = _parse_json_line(sequence[position], "TOTAL ")
    position += 1
    if position >= len(sequence) or not sequence[position].startswith("FINGERPRINT "):
        raise ScheduleContentBlockError(
            "SCHEDULE_CONTENT_BLOCK_ORDER", "the block must end with a FINGERPRINT line.")
    fingerprint = sequence[position][len("FINGERPRINT "):].strip()
    position += 1
    if position != len(sequence):
        raise ScheduleContentBlockError(
            "SCHEDULE_CONTENT_BLOCK_TRAILING",
            "the canonical block carries content after its FINGERPRINT line.")

    if not isinstance(source, Mapping) or set(source) != set(_SOURCE_FIELDS):
        raise ScheduleContentBlockError(
            "SCHEDULE_CONTENT_BLOCK_SOURCE",
            "the SOURCE line does not carry exactly the source-identity fields.")
    if not _FINGERPRINT.fullmatch(str(source.get("evidence_fingerprint"))):
        raise ScheduleContentBlockError(
            "SCHEDULE_CONTENT_BLOCK_SOURCE",
            "the SOURCE line's evidence fingerprint is not lowercase 64-hex.")
    if not isinstance(states, Mapping) or set(states) != {
            "scoped_schedule_state", "project_wide_schedule_state"}:
        raise ScheduleContentBlockError(
            "SCHEDULE_CONTENT_BLOCK_STATES",
            "the STATES line does not carry exactly the scoped and project-wide states.")
    if not isinstance(total, Mapping) or set(total) != {
            "row_count", "total_occurrences"}:
        raise ScheduleContentBlockError(
            "SCHEDULE_CONTENT_BLOCK_TOTAL",
            "the TOTAL line does not carry exactly the row count and occurrence total.")
    if not _FINGERPRINT.fullmatch(fingerprint):
        raise ScheduleContentBlockError(
            "SCHEDULE_CONTENT_BLOCK_FINGERPRINT",
            "the FINGERPRINT line is not lowercase 64-hex.")

    parsed_rows = []
    for offset, row in enumerate(rows, start=1):
        if not isinstance(row, Mapping) or set(row) != set(_ROW_FIELDS):
            raise ScheduleContentBlockError(
                "SCHEDULE_CONTENT_BLOCK_ROW",
                f"ROW {offset} does not carry exactly the canonical row fields.")
        if row.get("index") != offset:
            raise ScheduleContentBlockError(
                "SCHEDULE_CONTENT_BLOCK_ROW_ORDER",
                f"ROW {offset} carries index {row.get('index')!r}; the block must be "
                "indexed 1..N in order.")
        for field in ("mark", "section", "approved_section", "length_mm", "quantity"):
            if not isinstance(row.get(field), str):
                raise ScheduleContentBlockError(
                    "SCHEDULE_CONTENT_BLOCK_ROW",
                    f"ROW {offset} field {field!r} is not a string.")
        parsed_rows.append(dict(row))

    if total.get("row_count") != len(parsed_rows):
        raise ScheduleContentBlockError(
            "SCHEDULE_CONTENT_BLOCK_TOTAL",
            "the TOTAL row count does not equal the ROW lines.")
    if not isinstance(total.get("total_occurrences"), int) or isinstance(
            total.get("total_occurrences"), bool):
        raise ScheduleContentBlockError(
            "SCHEDULE_CONTENT_BLOCK_TOTAL",
            "the TOTAL occurrence count is not an integer.")

    return {
        "source": dict(source),
        "states": dict(states),
        "rows": parsed_rows,
        "total": dict(total),
        "fingerprint": fingerprint,
    }
