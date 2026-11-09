"""M1.56H10 — the visual clarification domain.

This module declares the vocabulary the rest of the milestone uses. It is
deliberately explicit about the difference between:

    what SteelSpec read or derived,
    what a fabricator confirmed as a physical interpretation,
    what a designer or engineer clarified,
    and what would be a formal engineering approval.

The last of those is DECLARED and never granted by this milestone. A response
can update the PRELIMINARY model; it cannot approve fabrication.

The lifecycle is the one the milestone brief names, plus
`ROUTED_TO_ENGINEER`, which records a referral without inventing a second
question for the same underlying issue.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

SCHEMA = "steelspec-visual-clarification-1"
VERSION = "1.0.0"

PROJECT_SARSFIELD = "sarsfield-60"

# ---------------------------------------------------------------------------
# Decision classification
# ---------------------------------------------------------------------------
CATEGORY_1 = "CATEGORY_1_STEELSPEC_CAN_RESOLVE"
CATEGORY_2 = "CATEGORY_2_FABRICATOR_CAN_ASSIST"
CATEGORY_3 = "CATEGORY_3_ENGINEER_OR_DESIGNER_CLARIFICATION"
CATEGORY_4 = "CATEGORY_4_UNRESOLVED"

CATEGORIES = (CATEGORY_1, CATEGORY_2, CATEGORY_3, CATEGORY_4)
CATEGORY_LABELS = {
    CATEGORY_1: "SteelSpec can resolve",
    CATEGORY_2: "Fabricator can assist",
    CATEGORY_3: "Engineer / designer clarification",
    CATEGORY_4: "Unresolved — escalate",
}

# ---------------------------------------------------------------------------
# Roles
# ---------------------------------------------------------------------------
ROLE_FABRICATOR = "FABRICATOR"
ROLE_ENGINEER = "ENGINEER"
ROLE_DESIGNER = "DESIGNER"
ROLE_PROJECT_OWNER = "PROJECT_OWNER"

ROLES = (ROLE_FABRICATOR, ROLE_ENGINEER, ROLE_DESIGNER, ROLE_PROJECT_OWNER)
ROLE_LABELS = {
    ROLE_FABRICATOR: "Fabricator",
    ROLE_ENGINEER: "Engineer",
    ROLE_DESIGNER: "Designer / architect",
    ROLE_PROJECT_OWNER: "Project owner",
}

# ---------------------------------------------------------------------------
# Clarification lifecycle
# ---------------------------------------------------------------------------
STATUS_DRAFT = "DRAFT"
STATUS_READY_TO_SEND = "READY_TO_SEND"
STATUS_SENT = "SENT"
STATUS_VIEWED = "VIEWED"
STATUS_RESPONSE_RECEIVED = "RESPONSE_RECEIVED"
STATUS_REVIEW_REQUIRED = "REVIEW_REQUIRED"
STATUS_ACCEPTED = "ACCEPTED"
STATUS_REJECTED = "REJECTED"
STATUS_SUPERSEDED = "SUPERSEDED"
STATUS_CLOSED = "CLOSED"
STATUS_ROUTED_TO_ENGINEER = "ROUTED_TO_ENGINEER"

STATUSES = (
    STATUS_DRAFT, STATUS_READY_TO_SEND, STATUS_SENT, STATUS_VIEWED,
    STATUS_RESPONSE_RECEIVED, STATUS_REVIEW_REQUIRED, STATUS_ACCEPTED,
    STATUS_REJECTED, STATUS_SUPERSEDED, STATUS_CLOSED, STATUS_ROUTED_TO_ENGINEER,
)
OPEN_STATUSES = (
    STATUS_DRAFT, STATUS_READY_TO_SEND, STATUS_SENT, STATUS_VIEWED,
    STATUS_RESPONSE_RECEIVED, STATUS_REVIEW_REQUIRED, STATUS_ROUTED_TO_ENGINEER,
)
TERMINAL_STATUSES = (
    STATUS_ACCEPTED, STATUS_REJECTED, STATUS_SUPERSEDED, STATUS_CLOSED,
)
STATUS_LABELS = {
    STATUS_DRAFT: "Draft",
    STATUS_READY_TO_SEND: "Ready to send",
    STATUS_SENT: "Sent",
    STATUS_VIEWED: "Viewed",
    STATUS_RESPONSE_RECEIVED: "Response received",
    STATUS_REVIEW_REQUIRED: "Review required",
    STATUS_ACCEPTED: "Accepted into preliminary model",
    STATUS_REJECTED: "Rejected",
    STATUS_SUPERSEDED: "Superseded by a source revision",
    STATUS_CLOSED: "Closed",
    STATUS_ROUTED_TO_ENGINEER: "Routed to engineer",
}

# ---------------------------------------------------------------------------
# Response kinds (the brief's vocabulary)
# ---------------------------------------------------------------------------
RESPONSE_CONFIRM = "CONFIRM"
RESPONSE_SELECT_ALTERNATIVE = "SELECT_ALTERNATIVE"
RESPONSE_PROVIDE_DIMENSION = "PROVIDE_DIMENSION"
RESPONSE_PROVIDE_DESIGN = "PROVIDE_DESIGN"
RESPONSE_ADD_COMMENT = "ADD_COMMENT"
RESPONSE_ANNOTATE_DRAWING = "ANNOTATE_DRAWING"
RESPONSE_UPLOAD_REVISED_DETAIL = "UPLOAD_REVISED_DETAIL"
RESPONSE_NEED_FURTHER_INFORMATION = "NEED_FURTHER_INFORMATION"
RESPONSE_REFER_TO_ENGINEER = "REFER_TO_ENGINEER"
RESPONSE_REJECT_INTERPRETATION = "REJECT_PROPOSED_INTERPRETATION"
RESPONSE_NOT_SURE = "NOT_SURE"

RESPONSE_KINDS = (
    RESPONSE_CONFIRM, RESPONSE_SELECT_ALTERNATIVE, RESPONSE_PROVIDE_DIMENSION,
    RESPONSE_PROVIDE_DESIGN,
    RESPONSE_ADD_COMMENT, RESPONSE_ANNOTATE_DRAWING,
    RESPONSE_UPLOAD_REVISED_DETAIL, RESPONSE_NEED_FURTHER_INFORMATION,
    RESPONSE_REFER_TO_ENGINEER, RESPONSE_REJECT_INTERPRETATION, RESPONSE_NOT_SURE,
)
REFERRAL_RESPONSE_KINDS = (
    RESPONSE_REFER_TO_ENGINEER, RESPONSE_NOT_SURE,
)

# ---------------------------------------------------------------------------
# Authority states — never collapsed into one another
# ---------------------------------------------------------------------------
AUTHORITY_SOURCE_SUPPORTED = "SOURCE_SUPPORTED"
AUTHORITY_AI_EXTRACTED = "AI_EXTRACTED_AWAITING_REVIEW"
AUTHORITY_AI_AWAITING_REVIEW = "AI_AWAITING_REVIEW"
AUTHORITY_DERIVED = "DERIVED_BY_STEELSPEC"
AUTHORITY_FABRICATOR_INTERPRETATION = "FABRICATOR_INTERPRETATION"
AUTHORITY_FABRICATOR_PREFERENCE = "FABRICATOR_MANUFACTURING_PREFERENCE"
AUTHORITY_DESIGNER_CLARIFICATION = "DESIGNER_CLARIFICATION"
AUTHORITY_ENGINEER_CONFIRMATION = "ENGINEER_CONFIRMATION"
AUTHORITY_ENGINEER_APPROVAL = "FORMAL_ENGINEER_APPROVAL"
AUTHORITY_MISSING = "MISSING"
AUTHORITY_CONFLICTED = "CONFLICTED"
AUTHORITY_SUPERSEDED = "SUPERSEDED_BY_REVISION"
AUTHORITY_REFERRAL = "REFERRAL_ONLY"

AUTHORITY_STATES = (
    AUTHORITY_SOURCE_SUPPORTED, AUTHORITY_AI_EXTRACTED,
    AUTHORITY_AI_AWAITING_REVIEW, AUTHORITY_DERIVED,
    AUTHORITY_FABRICATOR_INTERPRETATION, AUTHORITY_FABRICATOR_PREFERENCE,
    AUTHORITY_DESIGNER_CLARIFICATION, AUTHORITY_ENGINEER_CONFIRMATION,
    AUTHORITY_ENGINEER_APPROVAL, AUTHORITY_MISSING, AUTHORITY_CONFLICTED,
    AUTHORITY_SUPERSEDED, AUTHORITY_REFERRAL,
)
#: Only this state would be an approval. H10 has no operation that sets it.
APPROVAL_AUTHORITY = AUTHORITY_ENGINEER_APPROVAL

# ---------------------------------------------------------------------------
# Readiness / check states
# ---------------------------------------------------------------------------
READINESS_PRELIMINARY_REVIEW_ONLY = "PRELIMINARY_REVIEW_ONLY"
READINESS_AWAITING_FABRICATOR = "AWAITING_FABRICATOR_CONFIRMATION"
READINESS_AWAITING_ENGINEER = "AWAITING_ENGINEERING_CLARIFICATION"
READINESS_AWAITING_FORMAL_APPROVAL = "AWAITING_FORMAL_ENGINEER_APPROVAL"
READINESS_CONFLICTED = "CONFLICTED"
READINESS_BLOCKED = "BLOCKED_INCOMPLETE"
READINESS_APPROVED = "APPROVED_FOR_RELEASE"

READINESS_STATES = (
    READINESS_PRELIMINARY_REVIEW_ONLY, READINESS_AWAITING_FABRICATOR,
    READINESS_AWAITING_ENGINEER, READINESS_AWAITING_FORMAL_APPROVAL,
    READINESS_CONFLICTED, READINESS_BLOCKED, READINESS_APPROVED,
)
#: The only readiness state that would release fabrication. Never assigned.
RELEASED_READINESS = READINESS_APPROVED

CHECK_RESOLVED = "RESOLVED"
CHECK_PENDING = "PENDING"
CHECK_BLOCKED = "BLOCKED"
CHECK_NOT_APPLICABLE = "NOT_APPLICABLE"

APPROVAL_NOT_AN_APPROVAL = "NOT_AN_APPROVAL"
APPROVAL_NOT_REQUESTED = "NOT_REQUESTED"
FABRICATION_AUTHORITY_NONE = "NONE"
IDENTITY_UNVERIFIED_LINK = "UNVERIFIED_SHARE_LINK_HOLDER"
IDENTITY_LOCAL_OWNER = "LOCAL_PROJECT_OWNER"
IDENTITY_NOT_RECORDED = "NOT_RECORDED"

# ---------------------------------------------------------------------------
# Refusals
# ---------------------------------------------------------------------------
REFUSAL_CLARIFICATION_NOT_FOUND = "CLARIFICATION_NOT_FOUND"
REFUSAL_CLARIFICATION_CLOSED = "CLARIFICATION_CLOSED"
REFUSAL_CLARIFICATION_NOT_EDITABLE = "CLARIFICATION_NOT_EDITABLE"
REFUSAL_OPTION_NOT_FOUND = "OPTION_NOT_FOUND"
REFUSAL_ROLE_NOT_PERMITTED = "ROLE_NOT_PERMITTED"
REFUSAL_QUESTION_EMPTY = "QUESTION_EMPTY"
REFUSAL_RESPONSE_TEXT_REQUIRED = "RESPONSE_TEXT_REQUIRED"
REFUSAL_APPROVAL_NOT_PERMITTED = "APPROVAL_NOT_PERMITTED"
REFUSAL_SOURCE_REVISION_UNCHANGED = "SOURCE_REVISION_UNCHANGED"
REFUSAL_OWNER_CANNOT_ANSWER_ENGINEERING = "OWNER_CANNOT_ANSWER_ENGINEERING"
REFUSAL_SHARE_TOKEN_UNKNOWN = "SHARE_TOKEN_UNKNOWN"
REFUSAL_SHARE_TOKEN_REVOKED = "SHARE_TOKEN_REVOKED"
REFUSAL_SHARE_TOKEN_EXPIRED = "SHARE_TOKEN_EXPIRED"
REFUSAL_SHARE_TOKEN_CLOSED = "SHARE_TOKEN_CLOSED"
REFUSAL_SHARE_TOKEN_ROLE_MISMATCH = "SHARE_TOKEN_ROLE_MISMATCH"
REFUSAL_EVIDENCE_PACK_INVALID = "EVIDENCE_PACK_INVALID"
REFUSAL_EVIDENCE_NOT_IN_CLARIFICATION = "EVIDENCE_NOT_IN_CLARIFICATION"

REFUSALS = (
    REFUSAL_CLARIFICATION_NOT_FOUND, REFUSAL_CLARIFICATION_CLOSED,
    REFUSAL_CLARIFICATION_NOT_EDITABLE, REFUSAL_OPTION_NOT_FOUND,
    REFUSAL_ROLE_NOT_PERMITTED, REFUSAL_QUESTION_EMPTY,
    REFUSAL_RESPONSE_TEXT_REQUIRED,
    REFUSAL_APPROVAL_NOT_PERMITTED,
    REFUSAL_SOURCE_REVISION_UNCHANGED, REFUSAL_OWNER_CANNOT_ANSWER_ENGINEERING,
    REFUSAL_SHARE_TOKEN_UNKNOWN, REFUSAL_SHARE_TOKEN_REVOKED,
    REFUSAL_SHARE_TOKEN_EXPIRED, REFUSAL_SHARE_TOKEN_CLOSED,
    REFUSAL_SHARE_TOKEN_ROLE_MISMATCH, REFUSAL_EVIDENCE_PACK_INVALID,
    REFUSAL_EVIDENCE_NOT_IN_CLARIFICATION,
)


class ClarificationRefused(Exception):
    """A named refusal. It is a value, not a crash."""

    def __init__(self, code: str, message: str) -> None:
        if code not in REFUSALS:
            raise ValueError(f"unknown refusal code {code!r}")
        super().__init__(message)
        self.code = code
        self.message = message


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True, slots=True)
class EvidenceRef:
    evidence_id: str
    caption: str
    role: str
    observation_id: str
    field_name: str | None
    observed_value: str | None
    document_name: str
    source_id: str
    source_sha256: str
    drawing_number: str
    page_number: int
    revision: str
    view_reference: str | None
    location: str
    scope_limitation: str | None
    region: tuple[float, ...] | None
    pixel_rect: tuple[int, ...] | None
    crop_sha256: str
    crop_file: str
    authority: str | None
    evidence_classification: str | None
    provenance_report: str
    notes: tuple[str, ...]

    @property
    def source_address(self) -> str:
        return (f"{self.drawing_number} rev {self.revision}, page "
                f"{self.page_number} — {self.location}")

    def snapshot(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "caption": self.caption,
            "document_name": self.document_name,
            "source_id": self.source_id,
            "source_sha256": self.source_sha256,
            "drawing_number": self.drawing_number,
            "page_number": self.page_number,
            "revision": self.revision,
            "location": self.location,
            "region": list(self.region) if self.region else None,
            "crop_sha256": self.crop_sha256,
            "observation_id": self.observation_id,
        }


@dataclasses.dataclass(frozen=True, slots=True)
class ResponseOption:
    option_id: str
    label: str
    response_kind: str
    description: str
    authority_state: str
    applies_value: Mapping[str, Any] | None = None
    requires_engineer_referral: bool = False
    conflicts_with_evidence: tuple[str, ...] = ()
    is_not_sure: bool = False
    suggested: bool = False
    warning: str | None = None
    requires_free_text: bool = False
    refers_to_role: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "option_id": self.option_id,
            "label": self.label,
            "response_kind": self.response_kind,
            "description": self.description,
            "authority_state": self.authority_state,
            "applies_value": dict(self.applies_value) if self.applies_value else None,
            "requires_engineer_referral": self.requires_engineer_referral,
            "conflicts_with_evidence": list(self.conflicts_with_evidence),
            "is_not_sure": self.is_not_sure,
            "suggested": self.suggested,
            "warning": self.warning,
            "requires_free_text": self.requires_free_text,
            "refers_to_role": self.refers_to_role,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ResponseOption":
        return cls(
            option_id=str(data["option_id"]),
            label=str(data["label"]),
            response_kind=str(data["response_kind"]),
            description=str(data.get("description") or ""),
            authority_state=str(data.get("authority_state") or AUTHORITY_MISSING),
            applies_value=dict(data["applies_value"]) if data.get("applies_value") else None,
            requires_engineer_referral=bool(data.get("requires_engineer_referral")),
            conflicts_with_evidence=tuple(data.get("conflicts_with_evidence") or ()),
            is_not_sure=bool(data.get("is_not_sure")),
            suggested=bool(data.get("suggested")),
            warning=data.get("warning"),
            requires_free_text=bool(data.get("requires_free_text")),
            refers_to_role=data.get("refers_to_role"),
        )


@dataclasses.dataclass(frozen=True, slots=True)
class LifecycleEvent:
    at: str
    status: str
    actor_role: str
    actor_identity: str
    note: str

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "LifecycleEvent":
        return cls(
            at=str(data["at"]), status=str(data["status"]),
            actor_role=str(data.get("actor_role") or ""),
            actor_identity=str(data.get("actor_identity") or ""),
            note=str(data.get("note") or ""),
        )


@dataclasses.dataclass(frozen=True, slots=True)
class Clarification:
    clarification_id: str
    project_id: str
    subject_key: str
    component: str
    title: str
    question: str
    why: str
    category: str
    intended_role: str
    allowed_roles: tuple[str, ...]
    evidence_ids: tuple[str, ...]
    interpretation: str
    information_needed: str
    options: tuple[ResponseOption, ...]
    downstream_impact: str
    status: str
    source_id: str
    source_sha256: str
    revision: str
    created_at: str
    updated_at: str
    events: tuple[LifecycleEvent, ...] = ()
    decision_ids: tuple[str, ...] = ()
    token_ids: tuple[str, ...] = ()
    suggested_option_id: str | None = None
    response_deadline: str | None = None
    parent_clarification_id: str | None = None
    escalated_from_role: str | None = None
    conflict_status: str = "NONE"
    fabrication_impact: str = "NOT_RELEASED"

    def option(self, option_id: str) -> ResponseOption:
        for option in self.options:
            if option.option_id == option_id:
                return option
        raise ClarificationRefused(
            REFUSAL_OPTION_NOT_FOUND,
            f"{self.clarification_id} offers no option {option_id!r}.")

    def to_dict(self) -> dict[str, Any]:
        return {
            "clarification_id": self.clarification_id,
            "project_id": self.project_id,
            "subject_key": self.subject_key,
            "component": self.component,
            "title": self.title,
            "question": self.question,
            "why": self.why,
            "category": self.category,
            "intended_role": self.intended_role,
            "allowed_roles": list(self.allowed_roles),
            "evidence_ids": list(self.evidence_ids),
            "interpretation": self.interpretation,
            "information_needed": self.information_needed,
            "options": [option.to_dict() for option in self.options],
            "downstream_impact": self.downstream_impact,
            "status": self.status,
            "source_id": self.source_id,
            "source_sha256": self.source_sha256,
            "revision": self.revision,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "events": [event.to_dict() for event in self.events],
            "decision_ids": list(self.decision_ids),
            "token_ids": list(self.token_ids),
            "suggested_option_id": self.suggested_option_id,
            "response_deadline": self.response_deadline,
            "parent_clarification_id": self.parent_clarification_id,
            "escalated_from_role": self.escalated_from_role,
            "conflict_status": self.conflict_status,
            "fabrication_impact": self.fabrication_impact,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Clarification":
        return cls(
            clarification_id=str(data["clarification_id"]),
            project_id=str(data["project_id"]),
            subject_key=str(data["subject_key"]),
            component=str(data["component"]),
            title=str(data["title"]),
            question=str(data["question"]),
            why=str(data["why"]),
            category=str(data["category"]),
            intended_role=str(data["intended_role"]),
            allowed_roles=tuple(data.get("allowed_roles") or ()),
            evidence_ids=tuple(data.get("evidence_ids") or ()),
            interpretation=str(data.get("interpretation") or ""),
            information_needed=str(data.get("information_needed") or ""),
            options=tuple(ResponseOption.from_dict(item) for item in data.get("options") or ()),
            downstream_impact=str(data.get("downstream_impact") or ""),
            status=str(data["status"]),
            source_id=str(data.get("source_id") or ""),
            source_sha256=str(data.get("source_sha256") or ""),
            revision=str(data.get("revision") or ""),
            created_at=str(data["created_at"]),
            updated_at=str(data["updated_at"]),
            events=tuple(LifecycleEvent.from_dict(item) for item in data.get("events") or ()),
            decision_ids=tuple(data.get("decision_ids") or ()),
            token_ids=tuple(data.get("token_ids") or ()),
            suggested_option_id=data.get("suggested_option_id"),
            response_deadline=data.get("response_deadline"),
            parent_clarification_id=data.get("parent_clarification_id"),
            escalated_from_role=data.get("escalated_from_role"),
            conflict_status=str(data.get("conflict_status") or "NONE"),
            fabrication_impact=str(data.get("fabrication_impact") or "NOT_RELEASED"),
        )


@dataclasses.dataclass(frozen=True, slots=True)
class DecisionRecord:
    decision_id: str
    clarification_id: str
    project_id: str
    subject_key: str
    component: str
    chosen_option_id: str
    chosen_option_label: str
    response_kind: str
    free_text: str
    respondent_role: str
    respondent_identity: str
    identity_status: str
    decision_time: str
    source_id: str
    source_document: str
    source_sha256: str
    revision: str
    evidence_snapshot: tuple[Mapping[str, Any], ...]
    question: str
    options_offered: tuple[str, ...]
    authority_state: str
    review_status: str
    approval_status: str
    fabrication_authority: str
    model_before: Mapping[str, Any]
    model_after: Mapping[str, Any]
    downstream_components_affected: tuple[str, ...]
    invalidated_checks: tuple[str, ...]
    conflict_status: str
    notes: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        data = dataclasses.asdict(self)
        data["evidence_snapshot"] = [dict(item) for item in self.evidence_snapshot]
        data["options_offered"] = list(self.options_offered)
        data["downstream_components_affected"] = list(self.downstream_components_affected)
        data["invalidated_checks"] = list(self.invalidated_checks)
        data["notes"] = list(self.notes)
        data["model_before"] = dict(self.model_before)
        data["model_after"] = dict(self.model_after)
        return data

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "DecisionRecord":
        return cls(
            decision_id=str(data["decision_id"]),
            clarification_id=str(data["clarification_id"]),
            project_id=str(data["project_id"]),
            subject_key=str(data["subject_key"]),
            component=str(data["component"]),
            chosen_option_id=str(data["chosen_option_id"]),
            chosen_option_label=str(data["chosen_option_label"]),
            response_kind=str(data["response_kind"]),
            free_text=str(data.get("free_text") or ""),
            respondent_role=str(data["respondent_role"]),
            respondent_identity=str(data.get("respondent_identity") or ""),
            identity_status=str(data.get("identity_status") or IDENTITY_NOT_RECORDED),
            decision_time=str(data["decision_time"]),
            source_id=str(data.get("source_id") or ""),
            source_document=str(data.get("source_document") or ""),
            source_sha256=str(data.get("source_sha256") or ""),
            revision=str(data.get("revision") or ""),
            evidence_snapshot=tuple(data.get("evidence_snapshot") or ()),
            question=str(data.get("question") or ""),
            options_offered=tuple(data.get("options_offered") or ()),
            authority_state=str(data.get("authority_state") or AUTHORITY_MISSING),
            review_status=str(data.get("review_status") or STATUS_RESPONSE_RECEIVED),
            approval_status=str(data.get("approval_status") or APPROVAL_NOT_AN_APPROVAL),
            fabrication_authority=str(data.get("fabrication_authority") or FABRICATION_AUTHORITY_NONE),
            model_before=dict(data.get("model_before") or {}),
            model_after=dict(data.get("model_after") or {}),
            downstream_components_affected=tuple(data.get("downstream_components_affected") or ()),
            invalidated_checks=tuple(data.get("invalidated_checks") or ()),
            conflict_status=str(data.get("conflict_status") or "NONE"),
            notes=tuple(data.get("notes") or ()),
        )


@dataclasses.dataclass(frozen=True, slots=True)
class ModelFact:
    fact_id: str
    value: Any
    authority: str
    source_id: str
    source_sha256: str
    updated_by_decision: str | None = None
    previous_value: Any = None
    previous_authority: str | None = None
    state: str = "CURRENT"
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ModelFact":
        return cls(
            fact_id=str(data["fact_id"]),
            value=data.get("value"),
            authority=str(data.get("authority") or AUTHORITY_MISSING),
            source_id=str(data.get("source_id") or ""),
            source_sha256=str(data.get("source_sha256") or ""),
            updated_by_decision=data.get("updated_by_decision"),
            previous_value=data.get("previous_value"),
            previous_authority=data.get("previous_authority"),
            state=str(data.get("state") or "CURRENT"),
            detail=str(data.get("detail") or ""),
        )


@dataclasses.dataclass(frozen=True, slots=True)
class ComponentCheck:
    check_id: str
    label: str
    state: str
    detail: str
    depends_on: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "check_id": self.check_id, "label": self.label, "state": self.state,
            "detail": self.detail, "depends_on": list(self.depends_on),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ComponentCheck":
        return cls(
            check_id=str(data["check_id"]), label=str(data["label"]),
            state=str(data["state"]), detail=str(data.get("detail") or ""),
            depends_on=tuple(data.get("depends_on") or ()),
        )


@dataclasses.dataclass(frozen=True, slots=True)
class ComponentState:
    component_id: str
    mark: str
    label: str
    section: str | None
    section_authority: str
    facts: tuple[ModelFact, ...]
    checks: tuple[ComponentCheck, ...]
    readiness: str
    blockers: tuple[str, ...]
    conflicts: tuple[str, ...]
    fabrication_ready: bool = False
    review_only: bool = True

    def fact(self, fact_id: str) -> ModelFact | None:
        for fact in self.facts:
            if fact.fact_id == fact_id:
                return fact
        return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "component_id": self.component_id,
            "mark": self.mark,
            "label": self.label,
            "section": self.section,
            "section_authority": self.section_authority,
            "facts": [fact.to_dict() for fact in self.facts],
            "checks": [check.to_dict() for check in self.checks],
            "readiness": self.readiness,
            "blockers": list(self.blockers),
            "conflicts": list(self.conflicts),
            "fabrication_ready": self.fabrication_ready,
            "review_only": self.review_only,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ComponentState":
        return cls(
            component_id=str(data["component_id"]), mark=str(data["mark"]),
            label=str(data["label"]), section=data.get("section"),
            section_authority=str(data.get("section_authority") or AUTHORITY_MISSING),
            facts=tuple(ModelFact.from_dict(item) for item in data.get("facts") or ()),
            checks=tuple(ComponentCheck.from_dict(item) for item in data.get("checks") or ()),
            readiness=str(data.get("readiness") or READINESS_BLOCKED),
            blockers=tuple(data.get("blockers") or ()),
            conflicts=tuple(data.get("conflicts") or ()),
            fabrication_ready=False,
            review_only=bool(data.get("review_only", True)),
        )


@dataclasses.dataclass(frozen=True, slots=True)
class ResolvedItem:
    item_id: str
    component: str
    statement: str
    inputs: tuple[str, ...]
    method: str
    authority: str = AUTHORITY_DERIVED
    source_ids: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ResolvedItem":
        return cls(
            item_id=str(data["item_id"]), component=str(data["component"]),
            statement=str(data["statement"]), inputs=tuple(data.get("inputs") or ()),
            method=str(data["method"]),
            authority=str(data.get("authority") or AUTHORITY_DERIVED),
            source_ids=tuple(data.get("source_ids") or ()),
        )


@dataclasses.dataclass(frozen=True, slots=True)
class PreliminaryModel:
    project_id: str
    components: Mapping[str, ComponentState]
    resolved_items: tuple[ResolvedItem, ...]
    statement: str
    updated_at: str
    fabrication_release_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "components": {key: value.to_dict() for key, value in self.components.items()},
            "resolved_items": [item.to_dict() for item in self.resolved_items],
            "statement": self.statement,
            "updated_at": self.updated_at,
            "fabrication_release_count": self.fabrication_release_count,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "PreliminaryModel":
        return cls(
            project_id=str(data["project_id"]),
            components={key: ComponentState.from_dict(value)
                        for key, value in (data.get("components") or {}).items()},
            resolved_items=tuple(ResolvedItem.from_dict(item)
                                for item in data.get("resolved_items") or ()),
            statement=str(data.get("statement") or ""),
            updated_at=str(data.get("updated_at") or ""),
            fabrication_release_count=0,
        )


def authority_label(state: str) -> str:
    return {
        AUTHORITY_SOURCE_SUPPORTED: "Source-supported",
        AUTHORITY_AI_EXTRACTED: "AI-extracted — awaiting review",
        AUTHORITY_AI_AWAITING_REVIEW: "AI reading — awaiting human review",
        AUTHORITY_DERIVED: "Derived by SteelSpec",
        AUTHORITY_FABRICATOR_INTERPRETATION: "Fabricator interpretation",
        AUTHORITY_FABRICATOR_PREFERENCE: "Fabricator preference",
        AUTHORITY_DESIGNER_CLARIFICATION: "Designer clarification",
        AUTHORITY_ENGINEER_CONFIRMATION: "Engineer confirmation",
        AUTHORITY_ENGINEER_APPROVAL: "Formal engineer approval",
        AUTHORITY_MISSING: "Missing",
        AUTHORITY_CONFLICTED: "Conflicted",
        AUTHORITY_SUPERSEDED: "Superseded by revision",
        AUTHORITY_REFERRAL: "Referral only",
    }.get(state, state)


def readiness_label(state: str) -> str:
    return {
        READINESS_PRELIMINARY_REVIEW_ONLY: "Preliminary review only",
        READINESS_AWAITING_FABRICATOR: "Awaiting fabricator confirmation",
        READINESS_AWAITING_ENGINEER: "Awaiting engineering clarification",
        READINESS_AWAITING_FORMAL_APPROVAL: "Awaiting formal engineer approval",
        READINESS_CONFLICTED: "Conflicted",
        READINESS_BLOCKED: "Blocked — incomplete",
        READINESS_APPROVED: "Approved for release",
    }.get(state, state)


def response_kind_label(kind: str) -> str:
    return {
        RESPONSE_CONFIRM: "Confirm",
        RESPONSE_SELECT_ALTERNATIVE: "Select an alternative",
        RESPONSE_PROVIDE_DIMENSION: "Provide a dimension",
        RESPONSE_PROVIDE_DESIGN: "Provide a design basis",
        RESPONSE_ADD_COMMENT: "Add a comment",
        RESPONSE_ANNOTATE_DRAWING: "Annotate the drawing",
        RESPONSE_UPLOAD_REVISED_DETAIL: "Upload a revised detail",
        RESPONSE_NEED_FURTHER_INFORMATION: "Need further information",
        RESPONSE_REFER_TO_ENGINEER: "Refer to engineer",
        RESPONSE_REJECT_INTERPRETATION: "Reject the proposed interpretation",
        RESPONSE_NOT_SURE: "Not sure",
    }.get(kind, kind)


def evidence_snapshot(refs: Iterable[EvidenceRef]) -> tuple[dict[str, Any], ...]:
    return tuple(ref.snapshot() for ref in refs)


def unique(values: Sequence[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    ordered: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            ordered.append(value)
    return tuple(ordered)
