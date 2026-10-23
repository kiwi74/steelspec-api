"""J63E6 — the store for declared project coordinate frames and their invalidation.

Three operations:

    frames_for_project(project_id)          READ  (history, newest first)
    current_frame_rows_for_project(project_id)  READ  (the one in force, or none)
    record_project_coordinate_frame(...)    WRITE (one row)
    record_project_coordinate_frame_invalidation(...)  WRITE (one row)

SINGLE-CURRENT-FRAME IS A DATABASE GUARANTEE. The frame table carries a partial unique index
on `(project_id) WHERE current`, so two concurrent declarations for one project cannot both
be current: the database refuses the second, and this module maps that refusal. The invalidation
insert flips the flag through an AFTER INSERT trigger in the SAME transaction, so a frame can
never be retired without a recorded invalidation and never invalidated twice.
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

__all__ = [
    "FRAME_TABLE",
    "FRAME_INVALIDATION_TABLE",
    "FRAME_REFUSED_ALREADY_CURRENT",
    "FRAME_REFUSED_UNKNOWN_DOCUMENT",
    "FRAME_REFUSED_DUPLICATE_REVISION",
    "FRAME_INVALIDATION_REFUSED_NOT_CURRENT",
    "FRAME_INVALIDATION_REFUSED_DUPLICATE",
    "ProjectCoordinateFrameRefused",
    "frames_for_project",
    "current_frame_rows_for_project",
    "record_project_coordinate_frame",
    "record_project_coordinate_frame_invalidation",
]

FRAME_TABLE = "project_coordinate_frames"
FRAME_INVALIDATION_TABLE = "project_coordinate_frame_invalidations"

FRAME_REFUSED_ALREADY_CURRENT = "FRAME_REFUSED_ALREADY_CURRENT"
FRAME_REFUSED_DUPLICATE_REVISION = "FRAME_REFUSED_DUPLICATE_REVISION"
FRAME_REFUSED_UNKNOWN_DOCUMENT = "FRAME_REFUSED_UNKNOWN_DOCUMENT"
FRAME_INVALIDATION_REFUSED_NOT_CURRENT = "FRAME_INVALIDATION_REFUSED_NOT_CURRENT"
FRAME_INVALIDATION_REFUSED_DUPLICATE = "FRAME_INVALIDATION_REFUSED_DUPLICATE"

_UNIQUE_VIOLATION = "23505"
_FOREIGN_KEY_VIOLATION = "23503"
_CHECK_VIOLATION = "23514"
_RAISED = "P0001"
_UNKNOWN_TABLE_CODE = "PGRST205"


class ProjectCoordinateFrameRefused(ValueError):
    """A write the database refused, named by the database's own reason."""

    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code
        self.detail = detail


def _client(client):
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
    """Whether the client's refusal says the frame store is not present at all.

    Deliberately narrow: only the "not in the schema cache" refusal counts, so a store that is
    there and failed for any other reason is never reported as one that has no frames."""
    if getattr(error, "code", None) == _UNKNOWN_TABLE_CODE:
        return True
    described = str(error)
    return _UNKNOWN_TABLE_CODE in described or "schema cache" in described.lower()


def frames_for_project(project_id: str, *, client=None) -> tuple[Mapping[str, Any], ...]:
    """Every frame this project has declared, newest revision first."""
    project = _text(project_id, "project_id")
    try:
        response = (
            _client(client).table(FRAME_TABLE).select("*")
            .eq("project_id", project).order("frame_revision", desc=True).execute()
        )
    except Exception as error:  # noqa: BLE001 — the store's ABSENCE is a state, not a crash
        if not _store_is_absent(error):
            raise
        return ()
    return _rows(response)


def current_frame_rows_for_project(project_id: str, *, client=None) -> tuple[Mapping[str, Any], ...]:
    """The ONE frame in force for this project, as a row set (empty when none), or () when the
    store is absent. The caller decides what a multi-row answer means; `current_frame` refuses
    to guess."""
    project = _text(project_id, "project_id")
    try:
        response = (
            _client(client).table(FRAME_TABLE).select("*")
            .eq("project_id", project).eq("current", True).execute()
        )
    except Exception as error:  # noqa: BLE001 — the store's ABSENCE is a state, not a crash
        if not _store_is_absent(error):
            raise
        return ()
    return _rows(response)


def _refusal_from(exc) -> ProjectCoordinateFrameRefused | None:
    """The refusal a failed write IS, from the database's own words, or None."""
    fields = _error_fields(exc)
    code = fields.get("code")
    message = fields.get("message", "")
    lowered = f"{message} {fields.get('details', '')}".lower()
    if code == _RAISED and (
            message.startswith("FRAME_REFUSED_")
            or message.startswith("FRAME_INVALIDATION_REFUSED_")):
        # The database named the refusal itself (append-only, not-current, …); carry it verbatim.
        return ProjectCoordinateFrameRefused(message.split(":", 1)[0], message)
    if code == _UNIQUE_VIOLATION:
        if "frame_revision" in lowered:
            return ProjectCoordinateFrameRefused(
                FRAME_REFUSED_DUPLICATE_REVISION,
                f"this frame revision is already recorded ({message})",
            )
        return ProjectCoordinateFrameRefused(
            FRAME_REFUSED_ALREADY_CURRENT,
            "this project already has a current coordinate frame; the frame in force must be "
            "invalidated before another can be declared, and no placement is reinterpreted "
            f"({message})",
        )
    if code == _FOREIGN_KEY_VIOLATION and "project_documents" in lowered:
        return ProjectCoordinateFrameRefused(
            FRAME_REFUSED_UNKNOWN_DOCUMENT,
            f"the declaration cites a source document that does not exist ({message})",
        )
    if code == _CHECK_VIOLATION:
        return ProjectCoordinateFrameRefused(
            "FRAME_REFUSED_UNREPRESENTABLE",
            f"this frame declaration does not fit the model's conventions ({message})",
        )
    return None


def record_project_coordinate_frame(
    project_id: str,
    *,
    frame_revision: int,
    name: str,
    origin_description: str,
    x_axis_description: str,
    y_axis_description: str,
    z_axis_description: str,
    rationale: str,
    declared_by: str,
    units: str,
    rotation_units: str,
    handedness: str,
    evidence_document_id: str | None = None,
    evidence_page: int | None = None,
    client=None,
) -> Mapping[str, Any]:
    """Declare ONE frame. The partial unique index makes it current or refuses it atomically."""
    row = {
        "project_id": _text(project_id, "project_id"),
        "frame_revision": frame_revision,
        "name": _text(name, "name"),
        "origin_description": _text(origin_description, "origin_description"),
        "x_axis_description": _text(x_axis_description, "x_axis_description"),
        "y_axis_description": _text(y_axis_description, "y_axis_description"),
        "z_axis_description": _text(z_axis_description, "z_axis_description"),
        "rationale": _text(rationale, "rationale"),
        "declared_by": _text(declared_by, "declared_by"),
        "units": _text(units, "units"),
        "rotation_units": _text(rotation_units, "rotation_units"),
        "handedness": _text(handedness, "handedness"),
        "evidence_document_id": evidence_document_id,
        "evidence_page": evidence_page,
    }
    try:
        response = _client(client).table(FRAME_TABLE).insert(row).execute()
    except Exception as error:  # noqa: BLE001 — re-raised unless it is a refusal we can name
        refused = _refusal_from(error)
        if refused is None:
            raise
        raise refused from error
    rows = _rows(response)
    if not rows:
        raise RuntimeError(
            "the frame insert returned no row; a write that reports neither a row nor a refusal "
            "is not one this module can describe."
        )
    return rows[0]


def record_project_coordinate_frame_invalidation(
    project_id: str,
    frame_id: str,
    *,
    rationale: str,
    invalidated_by: str,
    client=None,
) -> Mapping[str, Any]:
    """Invalidate ONE frame. The AFTER INSERT trigger retires it in the same transaction, and
    refuses if it is not current or has already been invalidated."""
    row = {
        "project_id": _text(project_id, "project_id"),
        "frame_id": _text(frame_id, "frame_id"),
        "rationale": _text(rationale, "rationale"),
        "invalidated_by": _text(invalidated_by, "invalidated_by"),
    }
    try:
        response = _client(client).table(FRAME_INVALIDATION_TABLE).insert(row).execute()
    except Exception as error:  # noqa: BLE001 — re-raised unless it is a refusal we can name
        refused = _refusal_from(error)
        if refused is None:
            raise
        raise refused from error
    rows = _rows(response)
    if not rows:
        raise RuntimeError(
            "the invalidation insert returned no row; a write that reports neither a row nor a "
            "refusal is not one this module can describe."
        )
    return rows[0]
