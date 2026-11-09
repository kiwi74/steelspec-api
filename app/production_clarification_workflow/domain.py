"""M1.0 — production clarification domain vocabulary and internal records.

The H10 vocabulary in ``app.visual_clarification.domain`` is reused directly. Two additive
values are introduced here:

* ``EXTERNAL_RESPONDENT_UNVERIFIED`` — the authority of any bearer-link response. It is
  never automatically ``ENGINEER_CONFIRMATION`` and never formal approval.
* ``FABRICATOR_REVIEWED`` — a clarification status for a fabricator sufficiency review.

The H10 local JSON store, evidence pack and web app are deliberately not used.
"""
from __future__ import annotations

import dataclasses
import datetime as _datetime
import re
import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from app.visual_clarification.domain import (
    APPROVAL_AUTHORITY,
    APPROVAL_NOT_AN_APPROVAL,
    AUTHORITY_AI_AWAITING_REVIEW,
    AUTHORITY_AI_EXTRACTED,
    AUTHORITY_CONFLICTED,
    AUTHORITY_DERIVED,
    AUTHORITY_DESIGNER_CLARIFICATION,
    AUTHORITY_ENGINEER_APPROVAL,
    AUTHORITY_ENGINEER_CONFIRMATION,
    AUTHORITY_FABRICATOR_INTERPRETATION,
    AUTHORITY_FABRICATOR_PREFERENCE,
    AUTHORITY_MISSING,
    AUTHORITY_REFERRAL,
    AUTHORITY_SOURCE_SUPPORTED,
    AUTHORITY_STATES,
    AUTHORITY_SUPERSEDED,
    CATEGORIES,
    CATEGORY_1,
    CATEGORY_2,
    CATEGORY_3,
    CATEGORY_4,
    FABRICATION_AUTHORITY_NONE,
    IDENTITY_LOCAL_OWNER,
    IDENTITY_UNVERIFIED_LINK,
    REFERRAL_RESPONSE_KINDS,
    RESPONSE_KINDS,
    RESPONSE_NEED_FURTHER_INFORMATION,
    RESPONSE_NOT_SURE,
    ROLES,
    ROLE_DESIGNER,
    ROLE_ENGINEER,
    ROLE_FABRICATOR,
    ROLE_PROJECT_OWNER,
    STATUS_ACCEPTED,
    STATUS_CLOSED,
    STATUS_DRAFT,
    STATUS_READY_TO_SEND,
    STATUS_REJECTED,
    STATUS_RESPONSE_RECEIVED,
    STATUS_REVIEW_REQUIRED,
    STATUS_ROUTED_TO_ENGINEER,
    STATUS_SENT,
    STATUS_SUPERSEDED,
    STATUS_VIEWED,
    STATUSES,
    DecisionRecord,
    ResponseOption,
)

# ---------------------------------------------------------------------------
# Additive production vocabulary
# ---------------------------------------------------------------------------
AUTHORITY_EXTERNAL_RESPONDENT_UNVERIFIED = "EXTERNAL_RESPONDENT_UNVERIFIED"
STATUS_FABRICATOR_REVIEWED = "FABRICATOR_REVIEWED"

PRODUCTION_AUTHORITY_STATES = tuple(AUTHORITY_STATES) + (
    AUTHORITY_EXTERNAL_RESPONDENT_UNVERIFIED,
)

#: Decision authority states. Formal approval is deliberately absent: no clarification
#: response may record `FORMAL_ENGINEER_APPROVAL`.
DECISION_AUTHORITY_STATES = tuple(
    state for state in PRODUCTION_AUTHORITY_STATES
    if state != AUTHORITY_ENGINEER_APPROVAL
)

PRODUCTION_STATUSES = tuple(STATUSES) + (STATUS_FABRICATOR_REVIEWED,)

REVIEW_SUFFICIENT = "SUFFICIENT_FOR_FABRICATOR_PURPOSES"
REVIEW_INSUFFICIENT = "INSUFFICIENT"
REVIEW_NEED_FURTHER_INFORMATION = "NEED_FURTHER_INFORMATION"
REVIEW_OUTCOMES = (
    REVIEW_SUFFICIENT,
    REVIEW_INSUFFICIENT,
    REVIEW_NEED_FURTHER_INFORMATION,
)

OPEN_STATUSES = tuple(
    status for status in PRODUCTION_STATUSES
    if status not in (STATUS_CLOSED, STATUS_SUPERSEDED)
)

ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    STATUS_DRAFT: frozenset({STATUS_READY_TO_SEND, STATUS_SENT, STATUS_SUPERSEDED}),
    STATUS_READY_TO_SEND: frozenset({STATUS_SENT, STATUS_SUPERSEDED}),
    STATUS_SENT: frozenset({
        STATUS_VIEWED, STATUS_RESPONSE_RECEIVED, STATUS_ROUTED_TO_ENGINEER,
        STATUS_REVIEW_REQUIRED, STATUS_CLOSED, STATUS_SUPERSEDED,
    }),
    STATUS_VIEWED: frozenset({
        STATUS_RESPONSE_RECEIVED, STATUS_ROUTED_TO_ENGINEER,
        STATUS_REVIEW_REQUIRED, STATUS_CLOSED, STATUS_SUPERSEDED,
    }),
    STATUS_RESPONSE_RECEIVED: frozenset({
        STATUS_FABRICATOR_REVIEWED, STATUS_REVIEW_REQUIRED,
        STATUS_CLOSED, STATUS_SUPERSEDED,
    }),
    STATUS_ROUTED_TO_ENGINEER: frozenset({
        STATUS_SENT, STATUS_RESPONSE_RECEIVED, STATUS_REVIEW_REQUIRED,
        STATUS_CLOSED, STATUS_SUPERSEDED,
    }),
    STATUS_REVIEW_REQUIRED: frozenset({
        STATUS_FABRICATOR_REVIEWED, STATUS_RESPONSE_RECEIVED,
        STATUS_CLOSED, STATUS_SUPERSEDED,
    }),
    STATUS_FABRICATOR_REVIEWED: frozenset({STATUS_CLOSED, STATUS_SUPERSEDED}),
    STATUS_ACCEPTED: frozenset({STATUS_CLOSED, STATUS_SUPERSEDED}),
    STATUS_REJECTED: frozenset({STATUS_CLOSED, STATUS_SUPERSEDED}),
    STATUS_CLOSED: frozenset(),
    STATUS_SUPERSEDED: frozenset(),
}

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

# ---------------------------------------------------------------------------
# Refusals
# ---------------------------------------------------------------------------
CLARIFICATION_WORKFLOW_DISABLED = "CLARIFICATION_WORKFLOW_DISABLED"
CLARIFICATION_NOT_FOUND = "CLARIFICATION_NOT_FOUND"
CLARIFICATION_NOT_DRAFT = "CLARIFICATION_NOT_DRAFT"
CLARIFICATION_CLOSED = "CLARIFICATION_CLOSED"
ROLE_NOT_PERMITTED = "ROLE_NOT_PERMITTED"
OWNER_CANNOT_ANSWER_ENGINEERING = "OWNER_CANNOT_ANSWER_ENGINEERING"
OPTION_NOT_FOUND = "OPTION_NOT_FOUND"
RESPONSE_TEXT_REQUIRED = "RESPONSE_TEXT_REQUIRED"
RESPONDENT_NAME_REQUIRED = "RESPONDENT_NAME_REQUIRED"
RECIPIENT_NAME_REQUIRED = "RECIPIENT_NAME_REQUIRED"
RECIPIENT_EMAIL_REQUIRED = "RECIPIENT_EMAIL_REQUIRED"
SHARE_LINK_UNKNOWN = "SHARE_LINK_UNKNOWN"
SHARE_LINK_REVOKED = "SHARE_LINK_REVOKED"
SHARE_LINK_EXPIRED = "SHARE_LINK_EXPIRED"
SHARE_LINK_USED = "SHARE_LINK_USED"
SHARE_LINK_ROLE_MISMATCH = "SHARE_LINK_ROLE_MISMATCH"
RECEIPT_NOT_AVAILABLE = "RECEIPT_NOT_AVAILABLE"
REVIEW_OUTCOME_INVALID = "REVIEW_OUTCOME_INVALID"
REVIEW_NOT_AVAILABLE = "REVIEW_NOT_AVAILABLE"
EVIDENCE_INVALID = "EVIDENCE_INVALID"
EVIDENCE_IMMUTABLE_AFTER_SEND = "EVIDENCE_IMMUTABLE_AFTER_SEND"
EVIDENCE_AUTHORITY_REQUIRED = "EVIDENCE_AUTHORITY_REQUIRED"
EVIDENCE_DOCUMENT_NOT_FOUND = "EVIDENCE_DOCUMENT_NOT_FOUND"
EVIDENCE_DOCUMENT_PROJECT_MISMATCH = "EVIDENCE_DOCUMENT_PROJECT_MISMATCH"
EVIDENCE_SOURCE_SHA_MISSING = "EVIDENCE_SOURCE_SHA_MISSING"
EVIDENCE_SOURCE_SHA_MISMATCH = "EVIDENCE_SOURCE_SHA_MISMATCH"
EVIDENCE_DRAWING_NOT_FOUND = "EVIDENCE_DRAWING_NOT_FOUND"
EVIDENCE_DRAWING_PROJECT_MISMATCH = "EVIDENCE_DRAWING_PROJECT_MISMATCH"
EVIDENCE_DRAWING_DOCUMENT_MISMATCH = "EVIDENCE_DRAWING_DOCUMENT_MISMATCH"
EVIDENCE_PAGE_INVALID = "EVIDENCE_PAGE_INVALID"
EVIDENCE_PAGE_UNVERIFIED = "EVIDENCE_PAGE_UNVERIFIED"
EVIDENCE_DRAWING_IDENTITY_UNVERIFIED = "EVIDENCE_DRAWING_IDENTITY_UNVERIFIED"
EVIDENCE_REVISION_MISMATCH = "EVIDENCE_REVISION_MISMATCH"
EVIDENCE_CROP_SHA_MISMATCH = "EVIDENCE_CROP_SHA_MISMATCH"
EVIDENCE_SOURCE_UNREADABLE = "EVIDENCE_SOURCE_UNREADABLE"
EVIDENCE_RENDER_FAILED = "EVIDENCE_RENDER_FAILED"
CLARIFICATION_ALREADY_ANSWERED = "CLARIFICATION_ALREADY_ANSWERED"
VERSION_CONFLICT = "VERSION_CONFLICT"
STATUS_TRANSITION_REFUSED = "STATUS_TRANSITION_REFUSED"
APPROVAL_NOT_PERMITTED = "APPROVAL_NOT_PERMITTED"
INVALID_CATEGORY = "INVALID_CATEGORY"
INVALID_ROLE = "INVALID_ROLE"
INVALID_OPTION = "INVALID_OPTION"
INVALID_SOURCE_SHA = "INVALID_SOURCE_SHA"
INVALID_REGION = "INVALID_REGION"
MISSING_REQUIRED_FIELD = "MISSING_REQUIRED_FIELD"
ACTOR_NOT_PERMITTED = "ACTOR_NOT_PERMITTED"


class ClarificationWorkflowRefused(Exception):
    """A named refusal from the internal clarification foundation."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------
def _text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ClarificationWorkflowRefused(
            MISSING_REQUIRED_FIELD, f"{field} must be a non-empty string.")
    return value.strip()


def validate_sha256(value: str | None, field: str, *, required: bool = True) -> str | None:
    if value is None or value == "":
        if required:
            raise ClarificationWorkflowRefused(
                INVALID_SOURCE_SHA, f"{field} is required for verified evidence.")
        return None
    if not isinstance(value, str) or not SHA256_RE.match(value):
        raise ClarificationWorkflowRefused(
            INVALID_SOURCE_SHA, f"{field} must be a lower-case SHA-256 hex digest.")
    return value


def validate_region(region: Sequence[float] | None) -> tuple[float, float, float, float] | None:
    if region is None:
        return None
    if isinstance(region, (str, bytes)) or not isinstance(region, Sequence) or len(region) != 4:
        raise ClarificationWorkflowRefused(
            INVALID_REGION, "region must be four normalised coordinates [x0, y0, x1, y1].")
    try:
        values = tuple(float(value) for value in region)
    except (TypeError, ValueError) as error:
        raise ClarificationWorkflowRefused(
            INVALID_REGION, "region coordinates must be numbers.") from error
    x0, y0, x1, y1 = values
    if not all(0.0 <= value <= 1.0 for value in values) or not (x0 < x1 and y0 < y1):
        raise ClarificationWorkflowRefused(
            INVALID_REGION,
            "region coordinates must lie in [0,1] with x0 < x1 and y0 < y1.")
    return (x0, y0, x1, y1)


def validate_options(options: Sequence[ResponseOption]) -> tuple[ResponseOption, ...]:
    if not options:
        raise ClarificationWorkflowRefused(INVALID_OPTION, "a clarification needs options.")
    seen: set[str] = set()
    for option in options:
        if not isinstance(option, ResponseOption):
            raise ClarificationWorkflowRefused(
                INVALID_OPTION, "every option must be a ResponseOption.")
        if option.option_id in seen:
            raise ClarificationWorkflowRefused(
                INVALID_OPTION, f"duplicate option id {option.option_id!r}.")
        seen.add(option.option_id)
        if option.response_kind not in RESPONSE_KINDS:
            raise ClarificationWorkflowRefused(
                INVALID_OPTION, f"unknown response kind {option.response_kind!r}.")
        if option.authority_state not in AUTHORITY_STATES:
            raise ClarificationWorkflowRefused(
                INVALID_OPTION, f"unknown option authority {option.authority_state!r}.")
        if option.authority_state == APPROVAL_AUTHORITY:
            raise ClarificationWorkflowRefused(
                APPROVAL_NOT_PERMITTED,
                "no clarification option may offer formal engineering approval.")
    return tuple(options)


def assert_transition(old: str, new: str) -> None:
    if old == new:
        return
    if new not in ALLOWED_TRANSITIONS.get(old, frozenset()):
        raise ClarificationWorkflowRefused(
            STATUS_TRANSITION_REFUSED,
            f"clarification status {old!r} cannot become {new!r}.")


def _iso(moment: _datetime.datetime) -> str:
    return moment.astimezone(_datetime.timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Internal records
# ---------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True, slots=True)
class ClarificationRecord:
    clarification_id: str
    project_id: str
    subject_key: str
    category: str
    component: str
    title: str
    question: str
    why: str
    interpretation: str
    information_needed: str
    downstream_impact: str
    intended_role: str
    allowed_roles: tuple[str, ...]
    options: tuple[ResponseOption, ...]
    status: str
    version: int
    source_id: str
    source_sha256: str | None
    revision: str
    created_by: str
    created_at: str
    updated_at: str
    current_decision_id: str | None = None
    current_review_id: str | None = None
    closed_at: str | None = None
    conflict_status: str = "NONE"
    fabrication_impact: str = "NOT_RELEASED"

    def to_dict(self) -> dict[str, Any]:
        return {
            "clarification_id": self.clarification_id,
            "project_id": self.project_id,
            "subject_key": self.subject_key,
            "category": self.category,
            "component": self.component,
            "title": self.title,
            "question": self.question,
            "why": self.why,
            "interpretation": self.interpretation,
            "information_needed": self.information_needed,
            "downstream_impact": self.downstream_impact,
            "intended_role": self.intended_role,
            "allowed_roles": list(self.allowed_roles),
            "options": [option.to_dict() for option in self.options],
            "status": self.status,
            "version": self.version,
            "source_id": self.source_id,
            "source_sha256": self.source_sha256,
            "revision": self.revision,
            "created_by": self.created_by,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "current_decision_id": self.current_decision_id,
            "current_review_id": self.current_review_id,
            "closed_at": self.closed_at,
            "conflict_status": self.conflict_status,
            "fabrication_impact": self.fabrication_impact,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ClarificationRecord":
        return cls(
            clarification_id=str(data["clarification_id"]),
            project_id=str(data["project_id"]),
            subject_key=str(data["subject_key"]),
            category=str(data["category"]),
            component=str(data["component"]),
            title=str(data["title"]),
            question=str(data["question"]),
            why=str(data["why"]),
            interpretation=str(data.get("interpretation") or ""),
            information_needed=str(data.get("information_needed") or ""),
            downstream_impact=str(data.get("downstream_impact") or ""),
            intended_role=str(data["intended_role"]),
            allowed_roles=tuple(data.get("allowed_roles") or ()),
            options=tuple(
                ResponseOption.from_dict(item) for item in data.get("options") or ()
            ),
            status=str(data["status"]),
            version=int(data["version"]),
            source_id=str(data.get("source_id") or ""),
            source_sha256=data.get("source_sha256"),
            revision=str(data.get("revision") or ""),
            created_by=str(data["created_by"]),
            created_at=str(data["created_at"]),
            updated_at=str(data["updated_at"]),
            current_decision_id=data.get("current_decision_id"),
            current_review_id=data.get("current_review_id"),
            closed_at=data.get("closed_at"),
            conflict_status=str(data.get("conflict_status") or "NONE"),
            fabrication_impact=str(data.get("fabrication_impact") or "NOT_RELEASED"),
        )

    def option(self, option_id: str) -> ResponseOption:
        for option in self.options:
            if option.option_id == option_id:
                return option
        raise ClarificationWorkflowRefused(
            OPTION_NOT_FOUND, f"no option {option_id!r} on this clarification.")


@dataclasses.dataclass(frozen=True, slots=True)
class ClarificationEvidence:
    evidence_id: str
    clarification_id: str
    caption: str
    role: str
    document_id: str
    source_sha256: str
    drawing_id: str | None
    drawing_number: str
    page_number: int
    revision: str
    view_reference: str | None
    region: tuple[float, float, float, float] | None
    crop_sha256: str
    provenance: str
    scope_limitation: str | None
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "clarification_id": self.clarification_id,
            "caption": self.caption,
            "role": self.role,
            "document_id": self.document_id,
            "source_sha256": self.source_sha256,
            "drawing_id": self.drawing_id,
            "drawing_number": self.drawing_number,
            "page_number": self.page_number,
            "revision": self.revision,
            "view_reference": self.view_reference,
            "region": list(self.region) if self.region else None,
            "crop_sha256": self.crop_sha256,
            "provenance": self.provenance,
            "scope_limitation": self.scope_limitation,
            "created_at": self.created_at,
        }

    def snapshot(self) -> dict[str, Any]:
        return {
            key: self.to_dict()[key] for key in (
                "evidence_id", "caption", "role", "document_id", "source_sha256",
                "drawing_id", "drawing_number", "page_number", "revision",
                "view_reference", "region", "crop_sha256", "provenance",
                "scope_limitation",
            )
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ClarificationEvidence":
        region = data.get("region")
        return cls(
            evidence_id=str(data["evidence_id"]),
            clarification_id=str(data["clarification_id"]),
            caption=str(data["caption"]),
            role=str(data["role"]),
            document_id=str(data["document_id"]),
            source_sha256=str(data["source_sha256"]),
            drawing_id=data.get("drawing_id"),
            drawing_number=str(data["drawing_number"]),
            page_number=int(data["page_number"]),
            revision=str(data["revision"]),
            view_reference=data.get("view_reference"),
            region=tuple(region) if region else None,
            crop_sha256=str(data["crop_sha256"]),
            provenance=str(data.get("provenance") or ""),
            scope_limitation=data.get("scope_limitation"),
            created_at=str(data["created_at"]),
        )


@dataclasses.dataclass(frozen=True, slots=True)
class ClarificationEvent:
    event_id: str
    clarification_id: str
    at: str
    status: str
    actor_role: str
    actor_identity: str
    note: str

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ClarificationEvent":
        return cls(
            event_id=str(data["event_id"] if "event_id" in data else data["id"]),
            clarification_id=str(data["clarification_id"]),
            at=str(data["at"]),
            status=str(data["status"]),
            actor_role=str(data["actor_role"]),
            actor_identity=str(data["actor_identity"]),
            note=str(data.get("note") or ""),
        )


@dataclasses.dataclass(frozen=True, slots=True)
class ClarificationReview:
    review_id: str
    clarification_id: str
    decision_id: str
    outcome: str
    note: str
    actor_role: str
    actor_identity: str
    reviewed_at: str

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ClarificationReview":
        return cls(
            review_id=str(data["review_id"] if "review_id" in data else data["id"]),
            clarification_id=str(data["clarification_id"]),
            decision_id=str(data["decision_id"]),
            outcome=str(data["outcome"]),
            note=str(data.get("note") or ""),
            actor_role=str(data["actor_role"]),
            actor_identity=str(data["actor_identity"]),
            reviewed_at=str(data["reviewed_at"]),
        )


@dataclasses.dataclass(frozen=True, slots=True)
class ShareLink:
    token_id: str
    clarification_id: str
    project_id: str
    role: str
    token_hash: str
    recipient_name: str
    recipient_email: str
    identity_status: str
    created_by: str
    created_at: str
    expires_at: str
    revoked_at: str | None = None
    used_at: str | None = None
    last_used_at: str | None = None
    response_decision_id: str | None = None

    def public_dict(self) -> dict[str, Any]:
        """Audit-safe view: the token hash is never returned to a client."""
        return {
            "token_id": self.token_id,
            "clarification_id": self.clarification_id,
            "role": self.role,
            "recipient_name": self.recipient_name,
            "recipient_email": self.recipient_email,
            "identity_status": self.identity_status,
            "created_by": self.created_by,
            "created_at": self.created_at,
            "expires_at": self.expires_at,
            "revoked_at": self.revoked_at,
            "used_at": self.used_at,
            "last_used_at": self.last_used_at,
            "response_decision_id": self.response_decision_id,
        }

    def to_dict(self) -> dict[str, Any]:
        """Persistence-only row. Never serialize this to a client or audit output."""
        data = self.public_dict()
        data["project_id"] = self.project_id
        data["token_hash"] = self.token_hash
        return data

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ShareLink":
        return cls(
            token_id=str(data["token_id"] if "token_id" in data else data["id"]),
            clarification_id=str(data["clarification_id"]),
            project_id=str(data["project_id"]),
            role=str(data["role"]),
            token_hash=str(data["token_hash"]),
            recipient_name=str(data["recipient_name"]),
            recipient_email=str(data["recipient_email"]),
            identity_status=str(data.get("identity_status") or IDENTITY_UNVERIFIED_LINK),
            created_by=str(data["created_by"]),
            created_at=str(data["created_at"]),
            expires_at=str(data["expires_at"]),
            revoked_at=data.get("revoked_at"),
            used_at=data.get("used_at"),
            last_used_at=data.get("last_used_at"),
            response_decision_id=data.get("response_decision_id"),
        )


@dataclasses.dataclass(frozen=True, slots=True)
class IssuedShareLink:
    """The one-time plaintext token, returned only at issuance."""

    token: str
    link: ShareLink


@dataclasses.dataclass(frozen=True, slots=True)
class ClarificationResponse:
    decision: DecisionRecord
    clarification: ClarificationRecord
    share_link: ShareLink | None = None
