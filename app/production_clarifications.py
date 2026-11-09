"""H11A — the READ-ONLY project clarifications dashboard.

WHAT THIS IS
============
One project-level read that states, from the evidence SteelSpec already holds, what
still needs clarification. It composes the EXISTING source inventory (M1.40) and
turns its own reported missing/blocking/confirmation information into dashboard
items. It is not a clarification store, a response workflow or an approval surface.

EVERY ITEM IS DERIVED, AND SAYS SO
=================================
An item's `record_state` is `DERIVED_READ_ONLY_NOT_PERSISTED`. The item's `why`
lines are the source inventory's own reported fields, issues and statements. No
question text is invented, no recipient role is invented, and no item claims a
human response, a resolution or an engineering decision.

AUTHORITY IS EXPLICITLY UNKNOWN
===============================
The existing review data records no intended respondent role. Every item therefore
states `authority.status = NOT_RECORDED`; this module does not promote a document
role, an AI state, a severity or a task type into "the engineer" or "the
fabricator".

READ-ONLY BY CONSTRUCTION
=========================
This module imports no writer, no storage client, no AI client and no CAD engine.
Its only input is `build_source_inventory`, itself a read-only composition. The
route that serves it authenticates and owner-authorises the project first.
"""
from __future__ import annotations

import datetime
import hashlib
from collections.abc import Mapping
from typing import Any

from app.production_review.source_inventory import (
    LINEAGE_AMBIGUOUS,
    LINEAGE_INCONSISTENT,
    SourceInventory,
    build_source_inventory,
)

__all__ = [
    "SCHEMA",
    "STATE_AWAITING_REVIEW",
    "STATE_BLOCKED",
    "STATE_CONFLICTED",
    "STATE_EVIDENCED",
    "ITEM_CONNECTION_CANDIDATE",
    "ITEM_DOCUMENT_SCOPE",
    "ITEM_SOURCE_CONFLICT",
    "ITEM_SOURCE_COVERAGE",
    "SOURCE_EXISTING_INVENTORY",
    "build_clarifications_dashboard",
]

SCHEMA = "steelspec-clarifications-dashboard-1"

STATE_AWAITING_REVIEW = "AWAITING_REVIEW"
STATE_BLOCKED = "BLOCKED"
STATE_CONFLICTED = "CONFLICTED"
STATE_EVIDENCED = "EVIDENCED"

ITEM_CONNECTION_CANDIDATE = "CONNECTION_CANDIDATE"
ITEM_DOCUMENT_SCOPE = "DOCUMENT_SCOPE"
ITEM_SOURCE_CONFLICT = "SOURCE_CONFLICT"
ITEM_SOURCE_COVERAGE = "SOURCE_COVERAGE"

SOURCE_EXISTING_INVENTORY = "EXISTING_SOURCE_INVENTORY"

STATE_LABELS = {
    STATE_AWAITING_REVIEW: "Awaiting review",
    STATE_BLOCKED: "Blocked — missing information",
    STATE_CONFLICTED: "Conflicted — source evidence disagrees",
    STATE_EVIDENCED: "Evidence present — no open review field",
}

AUTHORITY_NOT_RECORDED = {
    "status": "NOT_RECORDED",
    "role": None,
    "label": "Respondent not recorded",
    "note": (
        "The existing review data records no intended respondent role for this item. "
        "This read-only dashboard does not infer an engineer, fabricator or designer."
    ),
}

BOUNDARY = (
    "READ-ONLY: this dashboard composes existing evidence. It records no response, "
    "applies no decision and writes nothing.",
    "An item is DERIVED from the existing source inventory and is not a persisted "
    "clarification record.",
    "AI readings and review states are not human confirmation and not engineering "
    "approval.",
    "No item states an intended respondent role: the existing data does not record one.",
    "No fabrication release or engineering approval is created or implied.",
)

FUTURE_WORKFLOW = {
    "available": False,
    "label": "Future clarification workflow — not implemented in H11A",
    "roadmap": [
        "One-click fabricator/engineer responses with an auditable decision record",
        "Secure external recipient links with expiry, revocation and verified roles",
        "Comments and drawing markups",
        "Revised-document and attachment ingestion with revision supersession",
        "Email composition and notification delivery",
    ],
}


def _iso_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _list(value: Any) -> list[Any]:
    return list(value) if isinstance(value, (list, tuple)) else []


def _field_rows(candidate: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The review's own field entries, WITHOUT carrying an AI value as a fact.

    `field`, `extraction_status`, `provenance` and `note` are the report's own
    statements. `ai_value` and `current_value` are deliberately omitted: this
    dashboard is about what is missing, not about presenting a reading as the value.
    """
    rows = []
    review = candidate.get("review") or {}
    for field in review.get("fields") or ():
        if not isinstance(field, Mapping):
            continue
        rows.append({
            "field": field.get("field"),
            "extraction_status": field.get("extraction_status"),
            "provenance": field.get("provenance"),
            "note": field.get("note"),
        })
    return rows


def _issue_rows(candidate: Mapping[str, Any], key: str) -> list[dict[str, Any]]:
    rows = []
    review = candidate.get("review") or {}
    for issue in review.get(key) or ():
        if not isinstance(issue, Mapping):
            continue
        rows.append({
            "code": issue.get("code"),
            "field": issue.get("field"),
            "message": issue.get("message"),
        })
    return rows


def _why_lines(candidate: Mapping[str, Any]) -> list[str]:
    review = candidate.get("review") or {}
    lines: list[str] = []
    missing = _list(review.get("missing_fields"))
    confirmation = _list(review.get("needs_confirmation"))
    supplementation = _list(review.get("needs_supplementation"))
    blocking = _list(review.get("blocking_fields"))
    if missing:
        lines.append(
            "The existing review reports these fields missing: "
            + ", ".join(str(field) for field in missing) + ".")
    if confirmation:
        lines.append(
            "The existing review reports these fields awaiting confirmation: "
            + ", ".join(str(field) for field in confirmation) + ".")
    if supplementation:
        lines.append(
            "The existing review reports these fields needing supplementation: "
            + ", ".join(str(field) for field in supplementation) + ".")
    if blocking:
        lines.append(
            "The existing review reports these blocking fields: "
            + ", ".join(str(field) for field in blocking) + ".")
    for issue in _issue_rows(candidate, "issues") + _issue_rows(candidate, "blocking_issues"):
        phrase = " · ".join(
            str(part) for part in (issue.get("code"), issue.get("field"), issue.get("message"))
            if part)
        if phrase:
            lines.append(phrase + ".")
    completeness = _text(review.get("completeness_error"))
    if completeness:
        lines.append(completeness + ("" if completeness.endswith(".") else "."))
    gaps = _list((candidate.get("extracted") or {}).get("source_gaps"))
    if gaps:
        lines.append(
            "The extraction reports these source gaps: "
            + ", ".join(str(gap) for gap in gaps) + ".")
    if not lines:
        state = _text(review.get("state")) or "NOT_RECORDED"
        lines.append(f"The existing review reports the state {state}.")
    return lines


def _item_state(candidate: Mapping[str, Any]) -> str:
    review = candidate.get("review") or {}
    if _list(review.get("possible_duplicate_of")):
        return STATE_CONFLICTED
    if _list(review.get("blocking_fields")) or review.get("state") == "BLOCKED":
        return STATE_BLOCKED
    if (
        _list(review.get("missing_fields"))
        or _list(review.get("needs_confirmation"))
        or _list(review.get("needs_supplementation"))
        or review.get("state") in ("REVIEW_REQUIRED", "AI_EXTRACTED")
    ):
        return STATE_AWAITING_REVIEW
    return STATE_EVIDENCED


def _item_id(project_id: str, document_id: str | None, package_id: str) -> str:
    digest = hashlib.sha256(
        f"{project_id}|{document_id or ''}|{package_id}".encode("utf-8")
    ).hexdigest()[:16]
    return f"RC-{digest}"


def _document_summary(document: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(document, Mapping):
        return None
    return {
        "document_id": document.get("document_id"),
        "file_name": document.get("file_name"),
        "source_format": document.get("source_format"),
        "byte_size": document.get("byte_size"),
        "page_count": document.get("page_count"),
        "content_sha256": document.get("content_sha256"),
        "role": document.get("role"),
        "revision": document.get("revision_label"),
        "supersedes_document_id": document.get("supersedes_document_id"),
    }


def _drawing_summary(drawing: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(drawing, Mapping):
        return None
    return {
        "drawing_id": drawing.get("drawing_id"),
        "drawing_set_id": drawing.get("drawing_set_id"),
        "document_id": drawing.get("document_id"),
        "file_name": drawing.get("file_name"),
        "page_count": drawing.get("page_count"),
    }


def _source_address(source: Mapping[str, Any]) -> str:
    parts = []
    if source.get("drawing_number"):
        parts.append(str(source["drawing_number"]))
    if source.get("revision"):
        parts.append(f"rev {source['revision']}")
    if source.get("page") is not None:
        parts.append(f"page {source['page']}")
    if source.get("detail_reference"):
        parts.append(f"detail {source['detail_reference']}")
    if source.get("grid_reference"):
        parts.append(f"grid {source['grid_reference']}")
    return " · ".join(parts) if parts else "Source address not recorded"


def _candidate_item(
        project_id: str, document: Mapping[str, Any] | None,
        drawing: Mapping[str, Any] | None, candidate: Mapping[str, Any],
        ) -> dict[str, Any] | None:
    review = candidate.get("review") or {}
    source = candidate.get("source") or {}
    if (
        review.get("state") == "READY_FOR_PIPELINE"
        and not _list(review.get("missing_fields"))
        and not _list(review.get("needs_confirmation"))
        and not _list(review.get("needs_supplementation"))
        and not _list(review.get("blocking_fields"))
        and not _list(review.get("possible_duplicate_of"))
    ):
        return None

    package_id = str(candidate.get("package_id") or "")
    state = _item_state(candidate)
    reference = (
        _text(source.get("detail_reference"))
        or _text(candidate.get("generic_connection_type"))
        or package_id
    )
    members = [str(mark) for mark in candidate.get("extracted", {}).get(
        "member_references", []) if mark]
    evidence = {
        "available": bool(
            (source.get("document_id") or document) and source.get("page") is not None),
        "document": _document_summary(document),
        "drawing": _drawing_summary(drawing),
        "page": source.get("page"),
        "drawing_number": source.get("drawing_number"),
        "drawing_title": source.get("drawing_title"),
        "revision": source.get("revision") or (document or {}).get("revision_label"),
        "detail_reference": source.get("detail_reference"),
        "grid_reference": source.get("grid_reference"),
        "source_address": _source_address(source),
        "capture": dict(source.get("capture") or {}),
    }
    return {
        "item_id": _item_id(project_id, source.get("document_id"), package_id),
        "kind": ITEM_CONNECTION_CANDIDATE,
        "state": state,
        "state_label": STATE_LABELS[state],
        "title": f"Connection candidate {reference}",
        "why": _why_lines(candidate),
        "affected": {
            "type": "CONNECTION",
            "package_id": package_id,
            "reference": reference,
            "members": members,
            "drawing": source.get("drawing_number"),
            "page": source.get("page"),
            "detail_reference": source.get("detail_reference"),
            "grid_reference": source.get("grid_reference"),
        },
        "evidence": evidence,
        "reported": {
            "review_state": review.get("state"),
            "missing_fields": _list(review.get("missing_fields")),
            "needs_confirmation": _list(review.get("needs_confirmation")),
            "needs_supplementation": _list(review.get("needs_supplementation")),
            "blocking_fields": _list(review.get("blocking_fields")),
            "issues": _issue_rows(candidate, "issues"),
            "blocking_issues": _issue_rows(candidate, "blocking_issues"),
            "completeness_error": review.get("completeness_error"),
            "source_gaps": _list((candidate.get("extracted") or {}).get("source_gaps")),
            "fields": _field_rows(candidate),
        },
        "authority": dict(AUTHORITY_NOT_RECORDED),
        "source": SOURCE_EXISTING_INVENTORY,
        "record_state": "DERIVED_READ_ONLY_NOT_PERSISTED",
        "actions": [],
        "engineering_approval": False,
        "fabrication_ready": False,
    }


def _document_scope_item(
        project_id: str, lineage: Mapping[str, Any], state: str,
        ) -> dict[str, Any]:
    document = lineage.get("document") or {}
    drawing = lineage.get("drawing") or {}
    document_id = lineage.get("document_id") or document.get("document_id")
    file_name = document.get("file_name") or drawing.get("file_name") or document_id or "Document"
    title_state = (
        "source lineage is ambiguous" if state == LINEAGE_AMBIGUOUS
        else "source lineage is inconsistent")
    return {
        "item_id": _item_id(project_id, document_id, f"scope:{state}"),
        "kind": ITEM_DOCUMENT_SCOPE,
        "state": STATE_BLOCKED,
        "state_label": STATE_LABELS[STATE_BLOCKED],
        "title": f"{file_name} — {title_state}",
        "why": [lineage.get("statement") or (
            "The existing inventory cannot choose which reading is this document's review lineage.")],
        "affected": {
            "type": "DOCUMENT",
            "document_id": document_id,
            "file_name": file_name,
            "drawing_ids": _list(lineage.get("ambiguous_drawing_ids")),
            "members": [],
            "drawing": None,
            "page": None,
            "detail_reference": None,
            "grid_reference": None,
        },
        "evidence": {
            "available": False,
            "document": _document_summary(document),
            "drawing": _drawing_summary(drawing),
            "page": None,
            "drawing_number": None,
            "drawing_title": None,
            "revision": document.get("revision_label"),
            "detail_reference": None,
            "grid_reference": None,
            "source_address": "Drawing scope not resolved",
            "capture": {},
        },
        "reported": {
            "review_state": state,
            "missing_fields": [],
            "needs_confirmation": [],
            "needs_supplementation": [],
            "blocking_fields": [],
            "issues": [],
            "blocking_issues": [],
            "completeness_error": None,
            "source_gaps": [],
            "fields": [],
        },
        "authority": dict(AUTHORITY_NOT_RECORDED),
        "source": SOURCE_EXISTING_INVENTORY,
        "record_state": "DERIVED_READ_ONLY_NOT_PERSISTED",
        "actions": [],
        "engineering_approval": False,
        "fabrication_ready": False,
    }


def _coverage_item(
        project_id: str, lineage: Mapping[str, Any],
        ) -> dict[str, Any] | None:
    coverage = lineage.get("coverage") or {}
    failed = _list(coverage.get("parse_failed_pages"))
    if not failed:
        return None
    document = lineage.get("document") or {}
    drawing = lineage.get("drawing") or {}
    document_id = lineage.get("document_id") or document.get("document_id")
    file_name = document.get("file_name") or drawing.get("file_name") or document_id or "Document"
    return {
        "item_id": _item_id(project_id, document_id, "coverage:parse-failed"),
        "kind": ITEM_SOURCE_COVERAGE,
        "state": STATE_AWAITING_REVIEW,
        "state_label": STATE_LABELS[STATE_AWAITING_REVIEW],
        "title": f"{file_name} — {len(failed)} page(s) did not parse",
        "why": [
            "The existing inventory records these pages as failed to parse: "
            + ", ".join(str(page) for page in failed) + ".",
            "A page that did not parse is not a page that held nothing; the existing "
            "review does not claim either.",
        ],
        "affected": {
            "type": "DOCUMENT",
            "document_id": document_id,
            "file_name": file_name,
            "drawing_ids": [],
            "members": [],
            "drawing": None,
            "page": None,
            "detail_reference": None,
            "grid_reference": None,
        },
        "evidence": {
            "available": False,
            "document": _document_summary(document),
            "drawing": _drawing_summary(drawing),
            "page": None,
            "drawing_number": None,
            "drawing_title": None,
            "revision": document.get("revision_label"),
            "detail_reference": None,
            "grid_reference": None,
            "source_address": "Source coverage",
            "capture": {},
        },
        "reported": {
            "review_state": "SOURCE_COVERAGE",
            "missing_fields": [],
            "needs_confirmation": [],
            "needs_supplementation": [],
            "blocking_fields": [],
            "issues": [],
            "blocking_issues": [],
            "completeness_error": None,
            "source_gaps": [],
            "fields": [],
        },
        "authority": dict(AUTHORITY_NOT_RECORDED),
        "source": SOURCE_EXISTING_INVENTORY,
        "record_state": "DERIVED_READ_ONLY_NOT_PERSISTED",
        "actions": [],
        "engineering_approval": False,
        "fabrication_ready": False,
    }


def _duplicate_item(
        project_id: str, lineage: Mapping[str, Any], pair: Mapping[str, Any],
        ) -> dict[str, Any]:
    document = lineage.get("document") or {}
    drawing = lineage.get("drawing") or {}
    document_id = lineage.get("document_id") or document.get("document_id")
    first = pair.get("first_package_id")
    second = pair.get("second_package_id")
    return {
        "item_id": _item_id(project_id, document_id, f"duplicate:{first}:{second}"),
        "kind": ITEM_SOURCE_CONFLICT,
        "state": STATE_CONFLICTED,
        "state_label": STATE_LABELS[STATE_CONFLICTED],
        "title": f"Possible duplicate connection candidates {first} and {second}",
        "why": [
            "The existing review reports these candidates as possible duplicates."
            + (" Signals: " + ", ".join(str(signal) for signal in pair.get("signals") or []) + "."
               if pair.get("signals") else ""),
            "This is a source-conflict signal. It does not establish that the candidates "
            "are the same connection.",
        ],
        "affected": {
            "type": "CONNECTION",
            "package_id": first,
            "reference": f"{first} / {second}",
            "members": [],
            "drawing": None,
            "page": None,
            "detail_reference": None,
            "grid_reference": None,
        },
        "evidence": {
            "available": False,
            "document": _document_summary(document),
            "drawing": _drawing_summary(drawing),
            "page": None,
            "drawing_number": None,
            "drawing_title": None,
            "revision": document.get("revision_label"),
            "detail_reference": None,
            "grid_reference": None,
            "source_address": "Possible duplicate pair",
            "capture": {},
        },
        "reported": {
            "review_state": "POSSIBLE_DUPLICATE",
            "missing_fields": [],
            "needs_confirmation": [],
            "needs_supplementation": [],
            "blocking_fields": [],
            "issues": [],
            "blocking_issues": [],
            "completeness_error": None,
            "source_gaps": [],
            "fields": [],
        },
        "authority": dict(AUTHORITY_NOT_RECORDED),
        "source": SOURCE_EXISTING_INVENTORY,
        "record_state": "DERIVED_READ_ONLY_NOT_PERSISTED",
        "actions": [],
        "engineering_approval": False,
        "fabrication_ready": False,
    }


def _document_row(lineage: Mapping[str, Any], *, unattributed: bool) -> dict[str, Any]:
    document = lineage.get("document") or {}
    drawing = lineage.get("drawing") or {}
    coverage = lineage.get("coverage") or {}
    return {
        "document_id": lineage.get("document_id") or document.get("document_id"),
        "file_name": document.get("file_name") or drawing.get("file_name"),
        "source_format": document.get("source_format"),
        "byte_size": document.get("byte_size"),
        "page_count": document.get("page_count"),
        "content_sha256": document.get("content_sha256"),
        "role": document.get("role"),
        "revision": document.get("revision_label"),
        "supersedes_document_id": document.get("supersedes_document_id"),
        "lineage_state": lineage.get("state"),
        "selected": bool(lineage.get("selected")),
        "unattributed": unattributed,
        "drawing": _drawing_summary(drawing),
        "coverage": {
            "pages_read": _list(coverage.get("pages_read")),
            "parse_failed_pages": _list(coverage.get("parse_failed_pages")),
            "pages_not_analysed": coverage.get("pages_not_analysed"),
        },
        "candidate_count": len(lineage.get("candidates") or ()),
        "possible_duplicate_count": len(lineage.get("possible_duplicates") or ()),
        "statement": lineage.get("statement"),
    }


def build_clarifications_dashboard(
        project_id: str,
        *,
        project_row: Mapping[str, Any] | None = None,
        repository: Any | None = None,
        captures: Any | None = None,
        ) -> dict[str, Any]:
    """The project's read-only clarification dashboard.

    It calls `build_source_inventory` exactly once. No item is persisted, no item
    is a response, and no item is an approval.

    `project_row` is the row the route already loaded and authorized. Only its
    identifying fields are copied; the row's storage/owner columns are not exposed.
    """
    inventory: SourceInventory = build_source_inventory(
        project_id, repository=repository, captures=captures)
    response = inventory.to_response()

    items: list[dict[str, Any]] = []
    documents: list[dict[str, Any]] = []

    for lineage in response.get("documents") or ():
        document = lineage.get("document")
        drawing = lineage.get("drawing")
        documents.append(_document_row(lineage, unattributed=False))
        state = lineage.get("state")
        if state in (LINEAGE_AMBIGUOUS, LINEAGE_INCONSISTENT):
            items.append(_document_scope_item(project_id, lineage, state))
        coverage = _coverage_item(project_id, lineage)
        if coverage is not None:
            items.append(coverage)
        for pair in lineage.get("possible_duplicates") or ():
            items.append(_duplicate_item(project_id, lineage, pair))
        for candidate in lineage.get("candidates") or ():
            item = _candidate_item(project_id, document, drawing, candidate)
            if item is not None:
                items.append(item)

    for lineage in response.get("unattributed") or ():
        documents.append(_document_row(lineage, unattributed=True))
        # An unattributed drawing has no document identity to cite. Its candidates
        # can still be stated against the drawing and page that produced them; the
        # evidence document is None and no document identity is invented.
        drawing = lineage.get("drawing")
        for candidate in lineage.get("candidates") or ():
            item = _candidate_item(project_id, None, drawing, candidate)
            if item is not None:
                items.append(item)

    def count(state: str) -> int:
        return sum(1 for item in items if item["state"] == state)

    summary = {
        "documents": len(documents),
        "documents_with_readings": sum(
            1 for document in documents if document["coverage"]["pages_read"]),
        "candidates": sum(document["candidate_count"] for document in documents),
        "items": len(items),
        "awaiting_review": count(STATE_AWAITING_REVIEW),
        "blocked": count(STATE_BLOCKED),
        "conflicted": count(STATE_CONFLICTED),
        "evidenced": count(STATE_EVIDENCED),
        "fabrication_ready": 0,
        "engineering_approval": False,
    }

    project = {}
    if isinstance(project_row, Mapping):
        project = {
            "project_id": project_row.get("id") or project_id,
            "name": project_row.get("name"),
            "engineer_reference": project_row.get("engineer_reference"),
            "client": project_row.get("client"),
            "status": project_row.get("status"),
            "source_format": project_row.get("source_format"),
        }
    else:
        project = {"project_id": project_id}

    statements = tuple(response.get("statements") or ()) + BOUNDARY
    return {
        "schema": SCHEMA,
        "project_id": project_id,
        "project": project,
        "read_only": True,
        "generated_at": _iso_now(),
        "source": SOURCE_EXISTING_INVENTORY,
        "summary": summary,
        "documents": documents,
        "items": items,
        "statements": list(statements),
        "future_workflow": dict(FUTURE_WORKFLOW),
        "engineering_approval": False,
        "fabrication_ready": False,
    }
