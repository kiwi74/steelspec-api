"""J63E2 — the store for human-recorded member placements.

Two operations and nothing else:

    member_position_decisions_for_project(project_id, review_revision=...)  READ
    record_member_position_decision(...)                                    WRITE (one row)

THE WRITE IS ONE INSERT, and the table's own constraints are what make it safe: the foreign
key to `project_documents(id)` refuses a document that does not exist; the unique key refuses
a second decision for the same member at the same revision; and the append-only trigger
refuses any update or delete. This module states none of those rules a second time — it
inserts, and lets the database have the last word.

NO OWNERSHIP COLUMN, NO SECOND AUTHORIZATION PATH. `reviewer` here is the authenticated
identity the caller passes in, never a value read from a request body; which reviewer may
write to a project is decided by the request's own authorization before this module is called.
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

__all__ = [
    "POSITION_TABLE",
    "MEMBER_POSITION_REFUSED_UNKNOWN_DOCUMENT",
    "MEMBER_POSITION_REFUSED_DUPLICATE",
    "MEMBER_POSITION_REFUSED_APPEND_ONLY",
    "MemberPositionRefused",
    "member_position_decisions_for_project",
    "record_member_position_decision",
]

POSITION_TABLE = "member_position_decisions"

MEMBER_POSITION_REFUSED_UNKNOWN_DOCUMENT = "MEMBER_POSITION_REFUSED_UNKNOWN_DOCUMENT"
MEMBER_POSITION_REFUSED_DUPLICATE = "MEMBER_POSITION_REFUSED_DUPLICATE"
MEMBER_POSITION_REFUSED_APPEND_ONLY = "MEMBER_POSITION_REFUSED_APPEND_ONLY"

_UNIQUE_VIOLATION = "23505"
_FOREIGN_KEY_VIOLATION = "23503"
_CHECK_VIOLATION = "23514"
_RAISED = "P0001"
_UNKNOWN_TABLE_CODE = "PGRST205"


class MemberPositionRefused(ValueError):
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


def _store_is_absent(error: BaseException) -> bool:
    """Whether the client's refusal says the placement store is not present AT ALL.

    Deliberately narrow, exactly as the annotation-evidence surface's own check is: only the
    "not in the schema cache" refusal counts. A store that is not there has NO decisions —
    which is the true statement and the pre-migration behaviour — while a store that is there
    and failed for any other reason must never be reported as one that has none.
    """
    if getattr(error, "code", None) == _UNKNOWN_TABLE_CODE:
        return True
    described = str(error)
    return _UNKNOWN_TABLE_CODE in described or "schema cache" in described.lower()


def _refusal_from(exc) -> MemberPositionRefused | None:
    """The refusal a failed insert IS, from the database's own words, or None.

    A failure this module cannot name is re-raised unchanged: inventing a refusal for it would
    be inventing an explanation the database did not give.
    """
    fields = _error_fields(exc)
    code = fields.get("code")
    message = fields.get("message", "")
    lowered = f"{message} {fields.get('details', '')}".lower()
    if code == _RAISED and message.startswith("MEMBER_POSITION_REFUSED_"):
        return MemberPositionRefused(message.split(":", 1)[0], message)
    if code == _UNIQUE_VIOLATION:
        return MemberPositionRefused(
            MEMBER_POSITION_REFUSED_DUPLICATE,
            "a placement decision for this member at this revision is already recorded; a "
            f"changed decision is a new revision, never an overwrite ({message})",
        )
    if code == _FOREIGN_KEY_VIOLATION and "project_documents" in lowered:
        return MemberPositionRefused(
            MEMBER_POSITION_REFUSED_UNKNOWN_DOCUMENT,
            "the decision cites a source document that does not exist, so it was not "
            f"recorded ({message})",
        )
    if code == _CHECK_VIOLATION:
        return MemberPositionRefused(
            "MEMBER_POSITION_REFUSED_UNREPRESENTABLE",
            f"this placement decision does not fit the record's own rules ({message})",
        )
    return None


def member_position_decisions_for_project(
    project_id: str, *, review_revision: int | None = None, client=None
) -> tuple[Mapping[str, Any], ...]:
    """Every placement decision this project has recorded, newest revision first."""
    project = _text(project_id, "project_id")
    query = (
        _client(client)
        .table(POSITION_TABLE)
        .select("*")
        .eq("project_id", project)
    )
    if review_revision is not None:
        query = query.eq("review_revision", review_revision)
    try:
        response = query.order("review_revision", desc=True).order("member_mark").execute()
    except Exception as error:  # noqa: BLE001 — the store's ABSENCE is a state, not a crash
        if not _store_is_absent(error):
            raise
        return ()
    return _rows(response)


def record_member_position_decision(
    project_id: str,
    *,
    member_mark: str,
    decision_state: str,
    rationale: str,
    review_revision: int,
    reviewer: str,
    x_mm: float | None = None,
    y_mm: float | None = None,
    z_mm: float | None = None,
    rotation_x_deg: float | None = None,
    rotation_y_deg: float | None = None,
    rotation_z_deg: float | None = None,
    frame_id: str | None = None,
    evidence_document_id: str | None = None,
    evidence_page: int | None = None,
    client=None,
) -> Mapping[str, Any]:
    """Record ONE placement decision. The database refuses anything the record may not hold."""
    row = {
        "project_id": _text(project_id, "project_id"),
        "member_mark": _text(member_mark, "member_mark"),
        "decision_state": _text(decision_state, "decision_state"),
        "rationale": _text(rationale, "rationale"),
        "review_revision": review_revision,
        "reviewer": _text(reviewer, "reviewer"),
        "frame_id": frame_id,
        "evidence_document_id": evidence_document_id,
        "evidence_page": evidence_page,
        "x_mm": x_mm,
        "y_mm": y_mm,
        "z_mm": z_mm,
        "rotation_x_deg": rotation_x_deg,
        "rotation_y_deg": rotation_y_deg,
        "rotation_z_deg": rotation_z_deg,
    }
    try:
        response = _client(client).table(POSITION_TABLE).insert(row).execute()
    except Exception as error:  # noqa: BLE001 — re-raised unless it is a refusal we can name
        refused = _refusal_from(error)
        if refused is None:
            raise
        raise refused from error
    rows = _rows(response)
    if not rows:
        raise RuntimeError(
            "the placement insert returned no row; a write that reports neither a row nor a "
            "refusal is not one this module can describe."
        )
    return rows[0]
