"""M57 — the append-only store for source-issue applicability/supersession decisions.

Two operations and nothing else:

    source_issue_decisions_for_project(...)  READ
    record_source_issue_decision(...)        WRITE (one row)

THE WRITE IS ONE INSERT. There is no RPC and no transaction spanning rows: a decision IS one
row, and the table's constraints are what make it safe. The unique key refuses a second
decision for the same drawing at the same revision; the append-only trigger refuses any update
or delete; the document foreign keys refuse an unknown document. This module states none of
those rules a second time.

NO OWNERSHIP COLUMN. A decision belongs to a project. Which reviewer may write it is decided
by the authenticated route's own project authorization BEFORE this module is called. `reviewer`
is the authenticated identity the caller supplies, never a request-body value.

A MISSING STORE IS AN EMPTY HISTORY FOR READS, and a named refusal for writes. The migration
is prepared but not applied; existing workflows must behave exactly as before until it is.
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from app.cad_engine.source_issue_decisions import (
    SOURCE_ISSUE_DECISION_INVALID,
    SourceIssueDecision,
    SourceIssueDecisionRefused,
)

__all__ = [
    "SOURCE_ISSUE_DECISION_TABLE",
    "SOURCE_ISSUE_DECISION_REFUSED_DUPLICATE",
    "SOURCE_ISSUE_DECISION_REFUSED_APPEND_ONLY",
    "SOURCE_ISSUE_DECISION_REFUSED_UNKNOWN_DOCUMENT",
    "SOURCE_ISSUE_DECISION_REFUSED_STORE_UNAVAILABLE",
    "source_issue_decisions_for_project",
    "record_source_issue_decision",
]

SOURCE_ISSUE_DECISION_TABLE = "source_issue_decisions"

SOURCE_ISSUE_DECISION_REFUSED_DUPLICATE = "SOURCE_ISSUE_DECISION_REFUSED_DUPLICATE"
SOURCE_ISSUE_DECISION_REFUSED_APPEND_ONLY = "SOURCE_ISSUE_DECISION_REFUSED_APPEND_ONLY"
SOURCE_ISSUE_DECISION_REFUSED_UNKNOWN_DOCUMENT = (
    "SOURCE_ISSUE_DECISION_REFUSED_UNKNOWN_DOCUMENT")
SOURCE_ISSUE_DECISION_REFUSED_STORE_UNAVAILABLE = (
    "SOURCE_ISSUE_DECISION_REFUSED_STORE_UNAVAILABLE")

_FOREIGN_KEY_VIOLATION = "23503"
_UNIQUE_VIOLATION = "23505"
_RAISED = "P0001"
_UNKNOWN_TABLE_CODE = "PGRST205"


def _store_is_absent(error: BaseException) -> bool:
    if getattr(error, "code", None) == _UNKNOWN_TABLE_CODE:
        return True
    described = str(error)
    return _UNKNOWN_TABLE_CODE in described or "schema cache" in described.lower()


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


def _refusal_from(exc) -> SourceIssueDecisionRefused | None:
    if _store_is_absent(exc):
        return SourceIssueDecisionRefused(
            SOURCE_ISSUE_DECISION_REFUSED_STORE_UNAVAILABLE,
            "the source-issue decision store is not present in this deployment (its "
            "migration has not been applied), so nothing was recorded.",
        )
    fields = _error_fields(exc)
    code = fields.get("code")
    message = fields.get("message", "")
    details = fields.get("details", "")
    lowered = f"{message} {details}".lower()
    if code == _RAISED and message.startswith("SOURCE_ISSUE_DECISION_REFUSED_"):
        return SourceIssueDecisionRefused(message.split(":", 1)[0], message)
    if code == _UNIQUE_VIOLATION:
        return SourceIssueDecisionRefused(
            SOURCE_ISSUE_DECISION_REFUSED_DUPLICATE,
            "a source-issue decision for this drawing at this revision is already recorded; "
            "a changed decision is a new revision, never an overwrite "
            f"({message})",
        )
    if code == _FOREIGN_KEY_VIOLATION:
        if "project_documents" in lowered:
            return SourceIssueDecisionRefused(
                SOURCE_ISSUE_DECISION_REFUSED_UNKNOWN_DOCUMENT,
                "the decision names a source document that does not exist, so it was not "
                f"recorded ({message})",
            )
    return None


def source_issue_decisions_for_project(
    project_id: str,
    *,
    review_revision: int | None = None,
    drawing_number: str | None = None,
    client=None,
) -> tuple[SourceIssueDecision, ...]:
    """Every decision this project has recorded, newest revision first.

    A missing store returns an empty tuple: the pre-migration state is "no decisions",
    which is exactly what existing coverage/register behaviour already reports.
    """
    if not isinstance(project_id, str) or not project_id.strip():
        raise ValueError("project_id must be a non-empty string.")
    query = (
        _client(client)
        .table(SOURCE_ISSUE_DECISION_TABLE)
        .select("*")
        .eq("project_id", project_id)
    )
    if review_revision is not None:
        query = query.eq("review_revision", review_revision)
    if drawing_number is not None:
        query = query.eq("drawing_number", drawing_number)
    try:
        response = query.order("review_revision", desc=True).execute()
    except Exception as error:  # noqa: BLE001 — the store's absence is a state, not a crash
        if not _store_is_absent(error):
            raise
        return ()
    return tuple(SourceIssueDecision.from_row(row) for row in _rows(response))


def record_source_issue_decision(
    project_id: str,
    decision: SourceIssueDecision,
    *,
    governing_document_id: str | None = None,
    superseded_document_id: str | None = None,
    client=None,
) -> SourceIssueDecision:
    """Record ONE decision. The database refuses anything the record may not hold."""
    if not isinstance(decision, SourceIssueDecision):
        raise TypeError("decision must be a SourceIssueDecision.")
    if decision.project_id is not None and decision.project_id != project_id:
        raise SourceIssueDecisionRefused(
            SOURCE_ISSUE_DECISION_INVALID,
            "the decision's project_id does not match the project it is being recorded "
            "against.",
        )
    row = decision.to_row()
    row["project_id"] = project_id
    row["governing_document_id"] = governing_document_id
    row["superseded_document_id"] = superseded_document_id
    try:
        response = _client(client).table(SOURCE_ISSUE_DECISION_TABLE).insert(row).execute()
    except Exception as error:  # noqa: BLE001 — re-raised unless it is a refusal we can name
        refused = _refusal_from(error)
        if refused is None:
            raise
        raise refused from error
    rows = _rows(response)
    if not rows:
        raise RuntimeError(
            "the source-issue decision insert returned no row; a write that reports neither "
            "a row nor a refusal is not one this module can describe."
        )
    return SourceIssueDecision.from_row(rows[0])
