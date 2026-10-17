"""J63E1 — the store for human-recorded member section identities.

Two operations and nothing else:

    member_section_decisions_for_project(project_id, review_revision=...)  READ
    record_member_section_decision(...)                                    WRITE (one row)

THE WRITE IS ONE INSERT. There is no RPC and no transaction spanning rows, because a decision
IS one row: the table's own constraints are what make it safe. The foreign key to
`steel_sections(name)` refuses a name the catalogue does not hold; the foreign key to
`project_documents(id)` refuses a document that does not exist; the unique key refuses a second
decision for the same member at the same revision; and the append-only trigger refuses any
update or delete. This module states none of those rules a second time — it inserts, and lets
the database have the last word.

NO OWNERSHIP COLUMN, NO SECOND AUTHORIZATION PATH. A decision belongs to a project; which
reviewer may write to that project is decided by the request's own authorization (the same one
every other production route uses) BEFORE this module is called. `reviewer` here is the
authenticated identity the caller passes in, never a value read from a request body.
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

__all__ = [
    "DECISION_TABLE",
    "MEMBER_DECISION_REFUSED_UNKNOWN_SECTION",
    "MEMBER_DECISION_REFUSED_UNKNOWN_DOCUMENT",
    "MEMBER_DECISION_REFUSED_DUPLICATE",
    "MEMBER_DECISION_REFUSED_APPEND_ONLY",
    "MEMBER_DECISION_REFUSED_STORE_UNAVAILABLE",
    "MemberDecisionRefused",
    "member_section_decisions_for_project",
    "record_member_section_decision",
]

DECISION_TABLE = "member_section_decisions"

MEMBER_DECISION_REFUSED_UNKNOWN_SECTION = "MEMBER_DECISION_REFUSED_UNKNOWN_SECTION"
MEMBER_DECISION_REFUSED_UNKNOWN_DOCUMENT = "MEMBER_DECISION_REFUSED_UNKNOWN_DOCUMENT"
MEMBER_DECISION_REFUSED_DUPLICATE = "MEMBER_DECISION_REFUSED_DUPLICATE"
MEMBER_DECISION_REFUSED_APPEND_ONLY = "MEMBER_DECISION_REFUSED_APPEND_ONLY"
#: The decision STORE is not there at all — the migration has not been applied to this
#: deployment. Deliberately distinct from an empty history and from every other refusal: nothing
#: was asked of the data, and nothing was recorded. The same state the READ reports.
MEMBER_DECISION_REFUSED_STORE_UNAVAILABLE = "MEMBER_DECISION_REFUSED_STORE_UNAVAILABLE"

_FOREIGN_KEY_VIOLATION = "23503"
_UNIQUE_VIOLATION = "23505"
_RAISED = "P0001"
#: The client's own code for "this table is not in the schema cache" — the store's refusal
#: when the migration has not been applied to this deployment.
_UNKNOWN_TABLE_CODE = "PGRST205"


def _store_is_absent(error: BaseException) -> bool:
    """Whether the client's refusal says the decision store is not present AT ALL.

    Deliberately narrow, exactly as the annotation-evidence surface's own check is: only the
    "not in the schema cache" refusal counts, and everything else is re-raised. A store that is
    not there has NO decisions — which is the true statement, and the pre-migration behaviour —
    while a store that is there and failed for any other reason must never be reported as one
    that has none.
    """
    if getattr(error, "code", None) == _UNKNOWN_TABLE_CODE:
        return True
    described = str(error)
    return _UNKNOWN_TABLE_CODE in described or "schema cache" in described.lower()


class MemberDecisionRefused(ValueError):
    """A write the database refused, named by the database's own reason.

    `code` is one of MEMBER_DECISION_REFUSED_*; `detail` is the database's message verbatim.
    A failure this module cannot name is re-raised unchanged rather than given a code.
    """

    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code
        self.detail = detail


def _client(client):
    """The store to call: the caller's, or the production one, imported on use.

    Importing the production client at module import would put a database connection behind
    every import of this module, including the ones that never read or write.
    """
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


def _refusal_from(exc) -> MemberDecisionRefused | None:
    """The refusal a failed insert IS, from the database's own words, or None.

    A failure this module cannot name is re-raised unchanged. Both foreign keys are named
    explicitly because the two causes are genuinely different facts — a catalogue section that
    does not exist is not a document that does not exist — and collapsing them would invent an
    explanation the database did not give.
    """
    # THE STORE'S ABSENCE IS NAMED, NOT RE-RAISED — the same condition the READ reports as an
    # empty read, mapped to a named refusal so a caller can tell "the store is not there" from
    # "the store is there and refused this record". Checked FIRST because it is a state of the
    # deployment, not a fact about the data. The database's own text is not carried out.
    if _store_is_absent(exc):
        return MemberDecisionRefused(
            MEMBER_DECISION_REFUSED_STORE_UNAVAILABLE,
            "the member section-identity decision store is not present in this deployment (its "
            "migration has not been applied), so nothing was recorded.",
        )
    fields = _error_fields(exc)
    code = fields.get("code")
    message = fields.get("message", "")
    details = fields.get("details", "")
    lowered = f"{message} {details}".lower()
    if code == _RAISED and message.startswith("MEMBER_DECISION_REFUSED_"):
        return MemberDecisionRefused(message.split(":", 1)[0], message)
    if code == _UNIQUE_VIOLATION:
        return MemberDecisionRefused(
            MEMBER_DECISION_REFUSED_DUPLICATE,
            "a decision for this member at this revision is already recorded; a changed "
            f"decision is a new revision, never an overwrite ({message})",
        )
    if code == _FOREIGN_KEY_VIOLATION:
        if "steel_sections" in lowered:
            return MemberDecisionRefused(
                MEMBER_DECISION_REFUSED_UNKNOWN_SECTION,
                "the recorded identity names a catalogue section that does not exist, so it "
                f"was not recorded ({message})",
            )
        if "project_documents" in lowered:
            return MemberDecisionRefused(
                MEMBER_DECISION_REFUSED_UNKNOWN_DOCUMENT,
                "the decision cites a source document that does not exist, so it was not "
                f"recorded ({message})",
            )
    return None


def member_section_decisions_for_project(
    project_id: str, *, review_revision: int | None = None, client=None
) -> tuple[Mapping[str, Any], ...]:
    """Every decision this project has recorded, newest revision first.

    `review_revision`, when given, narrows to that ONE revision's decisions — which is what a
    reconstruction asks for, because a decision is made against a revision. It never narrows
    what is authorised: the project is the caller's, decided before this read.
    """
    project = _text(project_id, "project_id")
    query = (
        _client(client)
        .table(DECISION_TABLE)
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


def record_member_section_decision(
    project_id: str,
    *,
    member_mark: str,
    drawing_token: str,
    decision_kind: str,
    rationale: str,
    review_revision: int,
    reviewer: str,
    resolved_section_name: str | None = None,
    evidence_document_id: str | None = None,
    evidence_page: int | None = None,
    client=None,
) -> Mapping[str, Any]:
    """Record ONE decision. The database refuses anything the record may not hold."""
    row = {
        "project_id": _text(project_id, "project_id"),
        "member_mark": _text(member_mark, "member_mark"),
        "drawing_token": _text(drawing_token, "drawing_token"),
        "decision_kind": _text(decision_kind, "decision_kind"),
        "rationale": _text(rationale, "rationale"),
        "review_revision": review_revision,
        "reviewer": _text(reviewer, "reviewer"),
        "resolved_section_name": resolved_section_name,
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
