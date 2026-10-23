"""J63G2 (Stage 3D) — the store for plate-hole SOURCE EVIDENCE.

Two reads and one write, and nothing else:

    plate_hole_source_evidence_for_project(project_id, ...)   READ
    read_plate_hole_source_evidence(project_id, ...)          READ (with state)
    record_plate_hole_source_evidence(...)                    WRITE (one row)

THE WRITE IS ONE INSERT. There is no RPC and no transaction spanning rows, because an observation
IS one row: the table's own constraints are what make it safe. The foreign keys to `projects(id)` and
`project_documents(id)` refuse a project or a document that does not exist; the unique key refuses a
second observation at the same location AND revision; the CHECK constraints refuse a non-positive
page or dimension, a malformed chain, a chain that does not close on the plate's own dimension, a bad
competing dimension, an unrecognised issue status, a partial content hash and an empty provenance;
and the append-only trigger refuses any update or delete. A CORRECTION is a NEW row at a HIGHER
`evidence_revision` — never an update — and the higher revision governs.

APPLICATION VALIDATION IS APPLIED HERE TOO, AND IS NOT A SUBSTITUTE FOR THE DATABASE.
`record_plate_hole_source_evidence` runs `app.cad_engine.plate_hole_source_evidence.
validate_source_evidence` so that no caller can store something the record refuses; the database
states the same invariants again in constraints, and it has the last word.

NO OWNERSHIP COLUMN, NO SECOND AUTHORIZATION PATH. An observation belongs to a project; which
reviewer may read or write it is decided by the request's own authorization BEFORE this module is
called, and whether a cited document is the project's OWN is checked by the caller's evidence read
against `project_documents`, never by this module — a foreign key proves a document EXISTS, never
that it belongs to this project. `recorded_by` here is the authenticated identity the caller passes
in, never a value read from a request body.

THE READ SERVICE IS PURE AND LIVES ELSEWHERE. This module returns rows; `bind_source_evidence` in the
record module validates them, selects the ONE observation that governs by highest revision, and
refuses — never guesses — on an unavailable store, a missing observation, a plate the project does
not have, a malformed row or an ambiguous history.
"""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.plate_hole_source_evidence import (
    ISSUE_UNKNOWN,
    PlateHoleSourceEvidenceRead,
    validate_source_evidence,
)

__all__ = [
    "EVIDENCE_TABLE",
    "PLATE_HOLE_SOURCE_REFUSED_UNKNOWN_DOCUMENT",
    "PLATE_HOLE_SOURCE_REFUSED_DUPLICATE",
    "PLATE_HOLE_SOURCE_REFUSED_UNREPRESENTABLE",
    "PLATE_HOLE_SOURCE_REFUSED_APPEND_ONLY",
    "PLATE_HOLE_SOURCE_REFUSED_STORE_UNAVAILABLE",
    "PlateHoleSourceEvidenceRefused",
    "plate_hole_source_evidence_for_project",
    "read_plate_hole_source_evidence",
    "record_plate_hole_source_evidence",
]

EVIDENCE_TABLE = "plate_hole_source_evidence"

PLATE_HOLE_SOURCE_REFUSED_UNKNOWN_DOCUMENT = "PLATE_HOLE_SOURCE_REFUSED_UNKNOWN_DOCUMENT"
PLATE_HOLE_SOURCE_REFUSED_DUPLICATE = "PLATE_HOLE_SOURCE_REFUSED_DUPLICATE"
PLATE_HOLE_SOURCE_REFUSED_UNREPRESENTABLE = "PLATE_HOLE_SOURCE_REFUSED_UNREPRESENTABLE"
PLATE_HOLE_SOURCE_REFUSED_APPEND_ONLY = "PLATE_HOLE_SOURCE_REFUSED_APPEND_ONLY"
#: The store is not there at all — the migration has not been applied to this deployment.
#: Deliberately distinct from an empty history and from every other refusal.
PLATE_HOLE_SOURCE_REFUSED_STORE_UNAVAILABLE = "PLATE_HOLE_SOURCE_REFUSED_STORE_UNAVAILABLE"

_FOREIGN_KEY_VIOLATION = "23503"
_UNIQUE_VIOLATION = "23505"
_CHECK_VIOLATION = "23514"
_RAISED = "P0001"
_UNKNOWN_TABLE_CODE = "PGRST205"


def _store_is_absent(error: BaseException) -> bool:
    """Whether the client's refusal says the source-evidence store is not present AT ALL.

    Deliberately narrow: only the "not in the schema cache" refusal counts, and everything else is
    re-raised. A store that is not there has NO observations — the true statement, and the
    pre-migration behaviour — while a store that is there and failed for any other reason must never
    be reported as one that has none.
    """
    if getattr(error, "code", None) == _UNKNOWN_TABLE_CODE:
        return True
    described = str(error)
    return _UNKNOWN_TABLE_CODE in described or "schema cache" in described.lower()


class PlateHoleSourceEvidenceRefused(ValueError):
    """A write the database refused, named by the database's own reason."""

    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code
        self.detail = detail


def _client(client):
    """The store to call: the caller's, or the production one, imported on use."""
    if client is not None:
        return client
    from app.supabase_client import supabase

    return supabase


def _rows(response) -> tuple[Mapping[str, Any], ...]:
    data = getattr(response, "data", response)
    if isinstance(data, (list, tuple)):
        return tuple(row for row in data if isinstance(row, Mapping))
    if isinstance(data, Mapping):
        return (data,)
    return ()


def _text(value, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty str.")
    return value


def _error_fields(exc) -> dict[str, str]:
    fields: dict[str, str] = {}
    for name in ("code", "message", "details", "hint"):
        value = getattr(exc, name, None)
        if isinstance(value, str):
            fields[name] = value
    if "code" not in fields:
        try:
            parsed = json.loads(str(exc))
        except (TypeError, ValueError):
            parsed = None
        if isinstance(parsed, Mapping):
            for name in ("code", "message", "details", "hint"):
                value = parsed.get(name)
                if isinstance(value, str):
                    fields[name] = value
    return fields


def _refusal_from(exc) -> PlateHoleSourceEvidenceRefused | None:
    """The refusal a failed insert IS, from the database's own words, or None."""
    if _store_is_absent(exc):
        return PlateHoleSourceEvidenceRefused(
            PLATE_HOLE_SOURCE_REFUSED_STORE_UNAVAILABLE,
            "the plate hole source-evidence store is not present in this deployment (its migration "
            "has not been applied), so nothing was recorded; this is NOT an empty history.",
        )
    fields = _error_fields(exc)
    code = fields.get("code")
    message = fields.get("message", "")
    details = fields.get("details", "")
    lowered = f"{message} {details}".lower()
    if code == _RAISED and message.startswith("PLATE_HOLE_SOURCE_REFUSED_"):
        return PlateHoleSourceEvidenceRefused(message.split(":", 1)[0], message)
    if code == _UNIQUE_VIOLATION:
        return PlateHoleSourceEvidenceRefused(
            PLATE_HOLE_SOURCE_REFUSED_DUPLICATE,
            "an observation for this source location and revision is already recorded; a correction "
            f"is a NEW row at a HIGHER revision, never an overwrite ({message})",
        )
    if code == _FOREIGN_KEY_VIOLATION and "project_documents" in lowered:
        return PlateHoleSourceEvidenceRefused(
            PLATE_HOLE_SOURCE_REFUSED_UNKNOWN_DOCUMENT,
            "the observation cites a source document that does not exist, so it was not recorded "
            f"({message})",
        )
    if code == _CHECK_VIOLATION:
        return PlateHoleSourceEvidenceRefused(
            PLATE_HOLE_SOURCE_REFUSED_UNREPRESENTABLE,
            f"this source observation does not fit the record's own rules ({message})",
        )
    return None


def _query(project_id: str, *, plate_mark, chain_axis, document_id, page_number, client):
    query = _client(client).table(EVIDENCE_TABLE).select("*").eq("project_id", project_id)
    if plate_mark is not None:
        query = query.eq("plate_mark", _text(plate_mark, "plate_mark"))
    if chain_axis is not None:
        query = query.eq("chain_axis", _text(chain_axis, "chain_axis"))
    if document_id is not None:
        query = query.eq("document_id", _text(document_id, "document_id"))
    if page_number is not None:
        query = query.eq("page_number", page_number)
    return query.order("evidence_revision", desc=True)


def plate_hole_source_evidence_for_project(
    project_id: str, *, plate_mark: str | None = None, chain_axis: str | None = None,
    client=None,
) -> tuple[Mapping[str, Any], ...]:
    """Every observation this project has recorded, newest revision first.

    A store that is NOT PRESENT answers with NO rows (the pre-migration behaviour); any other
    failure is re-raised.
    """
    project = _text(project_id, "project_id")
    try:
        response = _query(project, plate_mark=plate_mark, chain_axis=chain_axis, document_id=None,
                          page_number=None, client=client).execute()
    except Exception as error:  # noqa: BLE001 — the store's ABSENCE is a state, not a crash
        if not _store_is_absent(error):
            raise
        return ()
    return _rows(response)


def read_plate_hole_source_evidence(
    project_id: str, *, plate_mark: str | None = None, chain_axis: str | None = None,
    document_id: str | None = None, page_number: int | None = None, client=None,
) -> PlateHoleSourceEvidenceRead:
    """One read of this project's source evidence, WITH whether the store answered at all.

    An ABSENT store — an unapplied migration — is reported as UNAVAILABLE, never as an empty
    history, so no caller can read "no evidence" out of a store nobody could open. A store that
    answered returns its rows; any OTHER failure is re-raised.
    """
    project = _text(project_id, "project_id")
    try:
        response = _query(project, plate_mark=plate_mark, chain_axis=chain_axis,
                          document_id=document_id, page_number=page_number, client=client).execute()
    except Exception as error:  # noqa: BLE001 — an absent store is a STATE here, not a crash
        if _store_is_absent(error):
            return PlateHoleSourceEvidenceRead.unavailable()
        raise
    return PlateHoleSourceEvidenceRead(evidence=_rows(response), store_read=True)


def record_plate_hole_source_evidence(
    project_id: str,
    *,
    plate_mark: str,
    document_id: str,
    page_number: int,
    chain_axis: str,
    plate_dimension_mm: float,
    chain_mm: Sequence[float],
    provenance: str,
    recorded_by: str,
    evidence_revision: int = 1,
    issue_status: str = ISSUE_UNKNOWN,
    competing_dimensions_mm: Sequence[float] = (),
    datum_end: str | None = None,
    drawing_number: str | None = None,
    revision_label: str | None = None,
    content_sha256: str | None = None,
    client=None,
) -> Mapping[str, Any]:
    """Record ONE source observation. The record's own rules run first; the database has the last word."""
    validate_source_evidence(
        project_id=project_id, plate_mark=plate_mark, document_id=document_id,
        page_number=page_number, chain_axis=chain_axis, plate_dimension_mm=plate_dimension_mm,
        chain_mm=chain_mm, provenance=provenance, evidence_revision=evidence_revision,
        issue_status=issue_status, competing_dimensions_mm=competing_dimensions_mm,
        datum_end=datum_end, drawing_number=drawing_number, revision_label=revision_label,
        content_sha256=content_sha256,
    )
    row = {
        "project_id": _text(project_id, "project_id"),
        "plate_mark": _text(plate_mark, "plate_mark"),
        "document_id": _text(document_id, "document_id"),
        "page_number": page_number,
        "evidence_revision": evidence_revision,
        "chain_axis": _text(chain_axis, "chain_axis"),
        "plate_dimension_mm": plate_dimension_mm,
        "chain_mm": list(chain_mm),
        "competing_dimensions_mm": list(competing_dimensions_mm or ()),
        "datum_end": datum_end,
        "issue_status": issue_status,
        "drawing_number": drawing_number,
        "revision_label": revision_label,
        "content_sha256": content_sha256,
        "provenance": _text(provenance, "provenance"),
        "recorded_by": _text(recorded_by, "recorded_by"),
    }
    try:
        response = _client(client).table(EVIDENCE_TABLE).insert(row).execute()
    except Exception as error:  # noqa: BLE001 — re-raised unless it is a refusal we can name
        refused = _refusal_from(error)
        if refused is None:
            raise
        raise refused from error
    rows = _rows(response)
    if not rows:
        raise RuntimeError(
            "the source-evidence insert returned no row; a write that reports neither a row nor a "
            "refusal is not one this module can describe."
        )
    return rows[0]
