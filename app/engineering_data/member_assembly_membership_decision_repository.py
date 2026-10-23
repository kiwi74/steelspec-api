"""STAGE 7L-U — the store for human-recorded ASSEMBLY MEMBERSHIP decisions.

Two operations and nothing else:

    member_assembly_membership_decisions_for_project(project_id, review_revision=...)   READ
    record_member_assembly_membership_decision(...)                                     WRITE (one row)

THE WRITE IS ONE INSERT. There is no RPC and no transaction spanning rows, because a decision IS
one row: the table's own constraints are what make it safe. The foreign key to
`project_documents(id)` refuses a document that does not exist; the CHECK that the approved
assembly is one the captures already state refuses a membership nobody recorded; the unique key
refuses a second decision for the same mark at the same revision; and the append-only trigger
refuses any update or delete. This module states none of those rules a second time — it inserts,
and lets the database have the last word. The array is sent as an ARRAY, never as JSON text.

NO OWNERSHIP COLUMN, NO SECOND AUTHORIZATION PATH. A decision belongs to a project; which reviewer
may write to that project is decided by the request's own authorization BEFORE this module is
called. `reviewer` here is the authenticated identity the caller passes in.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

__all__ = [
    "DECISION_TABLE",
    "MEMBER_ASSEMBLY_MEMBERSHIP_REFUSED_UNKNOWN_DOCUMENT",
    "MEMBER_ASSEMBLY_MEMBERSHIP_REFUSED_DUPLICATE",
    "MEMBER_ASSEMBLY_MEMBERSHIP_REFUSED_INVALID_RECORD",
    "MEMBER_ASSEMBLY_MEMBERSHIP_REFUSED_STORE_UNAVAILABLE",
    "MemberAssemblyMembershipRefused",
    "member_assembly_membership_decisions_for_project",
    "record_member_assembly_membership_decision",
]

DECISION_TABLE = "member_assembly_membership_decisions"

MEMBER_ASSEMBLY_MEMBERSHIP_REFUSED_UNKNOWN_DOCUMENT = (
    "MEMBER_ASSEMBLY_MEMBERSHIP_REFUSED_UNKNOWN_DOCUMENT")
MEMBER_ASSEMBLY_MEMBERSHIP_REFUSED_DUPLICATE = (
    "MEMBER_ASSEMBLY_MEMBERSHIP_REFUSED_DUPLICATE")
MEMBER_ASSEMBLY_MEMBERSHIP_REFUSED_INVALID_RECORD = (
    "MEMBER_ASSEMBLY_MEMBERSHIP_REFUSED_INVALID_RECORD")
#: The store is not there at all — the migration has not been applied to this deployment.
#: Deliberately distinct from an empty history and from every other refusal.
MEMBER_ASSEMBLY_MEMBERSHIP_REFUSED_STORE_UNAVAILABLE = (
    "MEMBER_ASSEMBLY_MEMBERSHIP_REFUSED_STORE_UNAVAILABLE")

_FOREIGN_KEY_VIOLATION = "23503"
_UNIQUE_VIOLATION = "23505"
_CHECK_VIOLATION = "23514"
_RAISED = "P0001"
_UNKNOWN_TABLE_CODE = "PGRST205"


class MemberAssemblyMembershipRefused(ValueError):
    """An assembly membership decision the store refused, with the database's reason as its code."""

    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code
        self.detail = detail


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string (got {value!r}).")
    return value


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


def _described(exc: BaseException) -> str:
    fields = [str(value) for name in ("code", "message", "details")
              if (value := getattr(exc, name, None))]
    return " ".join(fields) or str(exc)


def _store_is_absent(error: BaseException) -> bool:
    """Whether the client's refusal says the decision store is not present AT ALL."""
    if getattr(error, "code", None) == _UNKNOWN_TABLE_CODE:
        return True
    described = _described(error).lower()
    return _UNKNOWN_TABLE_CODE in described or "schema cache" in described


def _refusal_from(exc: BaseException) -> MemberAssemblyMembershipRefused | None:
    """The refusal a failed insert IS, from the database's own words, or None.

    A failure this module cannot name is re-raised unchanged. The store's absence is checked
    FIRST: it is a state of the deployment, not a fact about the data.
    """
    if _store_is_absent(exc):
        return MemberAssemblyMembershipRefused(
            MEMBER_ASSEMBLY_MEMBERSHIP_REFUSED_STORE_UNAVAILABLE,
            "the assembly membership decision store is not present in this deployment (its "
            "migration has not been applied), so nothing was recorded.",
        )
    code = getattr(exc, "code", None)
    message = str(getattr(exc, "message", "") or "")
    described = f"{message} {getattr(exc, 'details', '') or ''}".lower()
    if code == _RAISED and message.startswith("MEMBER_ASSEMBLY_MEMBERSHIP_REFUSED_"):
        return MemberAssemblyMembershipRefused(message.split(":", 1)[0], message)
    if code == _UNIQUE_VIOLATION:
        return MemberAssemblyMembershipRefused(
            MEMBER_ASSEMBLY_MEMBERSHIP_REFUSED_DUPLICATE,
            "a decision for this member at this revision is already recorded; a changed decision "
            f"is a new revision, never an overwrite ({message})",
        )
    if code == _FOREIGN_KEY_VIOLATION and "project_documents" in described:
        return MemberAssemblyMembershipRefused(
            MEMBER_ASSEMBLY_MEMBERSHIP_REFUSED_UNKNOWN_DOCUMENT,
            "the decision cites a source document that does not exist, so it was not "
            f"recorded ({message})",
        )
    if code == _CHECK_VIOLATION:
        # The table's own rule refused it — the approved assembly is not one the captures state,
        # or an unresolved decision named one. NAMED rather than re-raised: it is a refusal about
        # the RECORD, not a fault.
        return MemberAssemblyMembershipRefused(
            MEMBER_ASSEMBLY_MEMBERSHIP_REFUSED_INVALID_RECORD,
            "the decision record does not satisfy the store's own rule, so it was not "
            f"recorded ({message})",
        )
    return None


def member_assembly_membership_decisions_for_project(
    project_id: str, *, review_revision: int | None = None, client=None
) -> tuple[Mapping[str, Any], ...]:
    """Every decision this project has recorded, newest revision first.

    A store that is not present reads as EMPTY, the same way every other absent store in this
    layer does — a read that cannot reach the table has no rows to report and invents none.
    """
    project = _text(project_id, "project_id")
    query = _client(client).table(DECISION_TABLE).select("*").eq("project_id", project)
    if review_revision is not None:
        query = query.eq("review_revision", review_revision)
    try:
        response = query.order("review_revision", desc=True).order("member_mark").execute()
    except Exception as error:  # noqa: BLE001 — the store's ABSENCE is a state, not a crash
        if not _store_is_absent(error):
            raise
        return ()
    return _rows(response)


def record_member_assembly_membership_decision(
    project_id: str,
    *,
    member_mark: str,
    captured_references: Sequence[str],
    decision_kind: str,
    rationale: str,
    review_revision: int,
    reviewer: str,
    approved_assembly_reference: str | None = None,
    evidence_document_id: str | None = None,
    evidence_page: int | None = None,
    client=None,
) -> Mapping[str, Any]:
    """Record ONE decision. The database refuses anything the record may not hold."""
    row = {
        "project_id": _text(project_id, "project_id"),
        "member_mark": _text(member_mark, "member_mark"),
        # Sent as an ARRAY, never as JSON text: the column is `text[]`, and a string would be
        # stored as one reference called `["A006","1"]`.
        "captured_references": [str(reference) for reference in captured_references],
        "approved_assembly_reference": approved_assembly_reference,
        "decision_kind": _text(decision_kind, "decision_kind"),
        "rationale": _text(rationale, "rationale"),
        "review_revision": review_revision,
        "reviewer": _text(reviewer, "reviewer"),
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
            "the decision insert returned no row; a write that reports neither a row nor a "
            "refusal is not one this module can describe."
        )
    return rows[0]
