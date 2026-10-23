"""J63J1 — the store for human-recorded plate joint decisions.

Two operations and nothing else:

    plate_joint_decisions_for_project(project_id, review_revision=...)   READ
    record_plate_joint_decision(...)                                     WRITE (one row)

THE WRITE IS ONE INSERT. There is no RPC and no transaction spanning rows, because a decision IS
one row: the table's own constraints are what make it safe. The foreign key to
`project_documents(id)` refuses a document that does not exist; the unique key refuses a second
decision for the same plate at the same revision; the CHECK constraints refuse a resolved
decision with no stated joint, an unresolved one that carries one, a document without a page, an
invalid offset, an empty rationale and a plate that names itself as its own carrier; and the
append-only trigger refuses any update or delete.

APPLICATION VALIDATION IS APPLIED HERE TOO, AND IS NOT A SUBSTITUTE FOR THE DATABASE.
`record_plate_joint_decision` runs the record's own `validate_joint_decision` so that no caller
can store something the record refuses; the database then states the same invariants again in
constraints, and it has the last word. Neither layer is trusted to be the only one.

NO OWNERSHIP COLUMN, NO SECOND AUTHORIZATION PATH. A decision belongs to a project; which
reviewer may write to that project is decided by the request's own authorization BEFORE this
module is called. `reviewer` here is the authenticated identity the caller passes in, never a
value read from a request body.
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from app.cad_engine.plate_joint import validate_joint_decision
from app.cad_engine.plate_joint_readiness import JointDecisionRead

__all__ = [
    "DECISION_TABLE",
    "PLATE_JOINT_REFUSED_UNKNOWN_DOCUMENT",
    "PLATE_JOINT_REFUSED_DUPLICATE",
    "PLATE_JOINT_REFUSED_APPEND_ONLY",
    "PLATE_JOINT_REFUSED_STORE_UNAVAILABLE",
    "PlateJointRefused",
    "plate_joint_decisions_for_project",
    "read_plate_joint_decisions",
    "record_plate_joint_decision",
]

DECISION_TABLE = "plate_joint_decisions"

PLATE_JOINT_REFUSED_UNKNOWN_DOCUMENT = "PLATE_JOINT_REFUSED_UNKNOWN_DOCUMENT"
PLATE_JOINT_REFUSED_DUPLICATE = "PLATE_JOINT_REFUSED_DUPLICATE"
PLATE_JOINT_REFUSED_APPEND_ONLY = "PLATE_JOINT_REFUSED_APPEND_ONLY"
#: The decision STORE is not there at all — the migration has not been applied to this
#: deployment. Deliberately distinct from an empty history and from every other refusal: nothing
#: was asked of the data, and nothing was recorded. The same state the READ reports.
PLATE_JOINT_REFUSED_STORE_UNAVAILABLE = "PLATE_JOINT_REFUSED_STORE_UNAVAILABLE"

_FOREIGN_KEY_VIOLATION = "23503"
_UNIQUE_VIOLATION = "23505"
_RAISED = "P0001"
#: The client's own code for "this table is not in the schema cache" — the store's refusal when
#: the migration has not been applied to this deployment.
_UNKNOWN_TABLE_CODE = "PGRST205"


def _store_is_absent(error: BaseException) -> bool:
    """Whether the client's refusal says the decision store is not present AT ALL.

    Deliberately narrow: only the "not in the schema cache" refusal counts, and everything else is
    re-raised. A store that is not there has NO decisions — the true statement, and the
    pre-migration behaviour — while a store that is there and failed for any other reason must
    never be reported as one that has none.
    """
    if getattr(error, "code", None) == _UNKNOWN_TABLE_CODE:
        return True
    described = str(error)
    return _UNKNOWN_TABLE_CODE in described or "schema cache" in described.lower()


class PlateJointRefused(ValueError):
    """A write the database refused, named by the database's own reason.

    A failure this module cannot name is re-raised unchanged rather than given a code.
    """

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


def _refusal_from(exc) -> PlateJointRefused | None:
    """The refusal a failed insert IS, from the database's own words, or None."""
    # THE STORE'S ABSENCE IS NAMED, NOT RE-RAISED. It is checked FIRST because it is a state of
    # the deployment, not a fact about the data: the same condition the READ reports as
    # UNAVAILABLE, mapped to the same named refusal, so a caller can tell "the store is not
    # there" from "the store is there and refused this record". The database's own text is not
    # carried out — only the named code and this statement.
    if _store_is_absent(exc):
        return PlateJointRefused(
            PLATE_JOINT_REFUSED_STORE_UNAVAILABLE,
            "the plate-joint decision store is not present in this deployment (its migration has "
            "not been applied), so nothing was recorded; this is NOT an empty decision history.",
        )
    fields = _error_fields(exc)
    code = fields.get("code")
    message = fields.get("message", "")
    details = fields.get("details", "")
    lowered = f"{message} {details}".lower()
    if code == _RAISED and message.startswith("PLATE_JOINT_REFUSED_"):
        return PlateJointRefused(message.split(":", 1)[0], message)
    if code == _UNIQUE_VIOLATION:
        return PlateJointRefused(
            PLATE_JOINT_REFUSED_DUPLICATE,
            "a joint decision for this plate at this revision is already recorded; a changed "
            f"decision is a new revision, never an overwrite ({message})",
        )
    if code == _FOREIGN_KEY_VIOLATION and "project_documents" in lowered:
        return PlateJointRefused(
            PLATE_JOINT_REFUSED_UNKNOWN_DOCUMENT,
            "the decision cites a source document that does not exist, so it was not recorded "
            f"({message})",
        )
    return None


def plate_joint_decisions_for_project(
    project_id: str, *, review_revision: int | None = None, client=None
) -> tuple[Mapping[str, Any], ...]:
    """Every joint decision this project has recorded, newest revision first.

    `review_revision`, when given, narrows to that ONE revision's decisions. It never narrows what
    is authorised: the project is the caller's, decided before this read.
    """
    project = _text(project_id, "project_id")
    query = _client(client).table(DECISION_TABLE).select("*").eq("project_id", project)
    if review_revision is not None:
        query = query.eq("review_revision", review_revision)
    try:
        response = query.order("review_revision", desc=True).order("plate_mark").execute()
    except Exception as error:  # noqa: BLE001 — the store's ABSENCE is a state, not a crash
        if not _store_is_absent(error):
            raise
        return ()
    return _rows(response)


def read_plate_joint_decisions(
    project_id: str, *, plate_mark: str | None = None, client=None
) -> JointDecisionRead:
    """One read of this project's joint decisions, WITH whether the store answered at all.

    The distinction the readiness gate needs and `plate_joint_decisions_for_project` deliberately
    does not make: an ABSENT store — an unapplied migration — is reported as UNAVAILABLE, never as
    an empty history, so no caller can read "no decisions" out of a store nobody could open. A
    store that answered returns its rows; any OTHER failure is re-raised unchanged.
    """
    project = _text(project_id, "project_id")
    query = _client(client).table(DECISION_TABLE).select("*").eq("project_id", project)
    if plate_mark is not None:
        query = query.eq("plate_mark", _text(plate_mark, "plate_mark"))
    try:
        response = query.order("review_revision", desc=True).order("plate_mark").execute()
    except Exception as error:  # noqa: BLE001 — an absent store is a STATE here, not a crash
        if _store_is_absent(error):
            return JointDecisionRead.unavailable()
        raise
    return JointDecisionRead(decisions=_rows(response), store_read=True)


def record_plate_joint_decision(
    project_id: str,
    *,
    plate_mark: str,
    carrier_mark: str,
    decision_kind: str,
    rationale: str,
    review_revision: int,
    reviewer: str,
    joint_face_statement: str | None = None,
    datum_statement: str | None = None,
    datum_offset_mm: float | None = None,
    evidence_document_id: str | None = None,
    evidence_page: int | None = None,
    client=None,
) -> Mapping[str, Any]:
    """Record ONE decision. The record's own rules run first; the database has the last word."""
    # The application's rules, applied here so no caller can store what the record refuses. This
    # is NOT a substitute for the constraints — it is the same invariants stated before the write.
    validate_joint_decision(
        project_id=project_id, plate_mark=plate_mark, carrier_mark=carrier_mark,
        decision_kind=decision_kind, rationale=rationale, joint_face_statement=joint_face_statement,
        datum_statement=datum_statement, datum_offset_mm=datum_offset_mm,
        evidence_document_id=evidence_document_id, evidence_page=evidence_page,
    )
    row = {
        "project_id": _text(project_id, "project_id"),
        "plate_mark": _text(plate_mark, "plate_mark"),
        "carrier_mark": _text(carrier_mark, "carrier_mark"),
        "decision_kind": _text(decision_kind, "decision_kind"),
        "rationale": _text(rationale, "rationale"),
        "review_revision": review_revision,
        "reviewer": _text(reviewer, "reviewer"),
        "joint_face_statement": joint_face_statement,
        "datum_statement": datum_statement,
        "datum_offset_mm": datum_offset_mm,
        "evidence_document_id": evidence_document_id,
        "evidence_page": evidence_page,
    }
    try:
        response = _client(client).table(DECISION_TABLE).insert(row).execute()
    except Exception as error:  # noqa: BLE001 — re-raised unless it is a refusal we can name
        refused = _refusal_from(error)
        if refused is None:
            raise
        raise refused from error
    rows = _rows(response)
    if not rows:
        raise RuntimeError(
            "the joint decision insert returned no row; a write that reports neither a row nor a "
            "refusal is not one this module can describe."
        )
    return rows[0]
