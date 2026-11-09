"""G1.6.4 Slice 1 — additive contradiction cases and lifecycle.

This module wraps the existing G1.6.1 ``Contradiction`` in a richer, immutable
``ContradictionCase``.  It does not modify ``Contradiction``, the G1.6.1
project model or the G1.6.3 merge semantics.

The existing merge already preserves every conflicting finding, keeps FACT and
INFERENCE separate, and never selects a winner.  This module adds:

* a deterministic **cause** classification
  (design-source conflict, engine calculation defect, engine interpretation
  defect, identity/association defect, evidence gap, decision required);
* a deterministic **lifecycle**
  (open, challenge open, reinvestigation requested, resolved by evidence,
  resolved by decision, unresolved, escalated, superseded);
* links to challenge records, escalations and a decision reference;
* an immutable transition history.

No winner is ever selected by engine priority, majority agreement, confidence
scores or an arbitrary source ranking.  Original finding IDs and provenance are
preserved verbatim.  A decision-layer resolution is a status/reference only in
Slice 1; it does not rewrite or promote the original design findings.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.evidence_promotion import (
    AUTHORITY_ENGINEER_APPROVAL,
)
from app.cad_engine.field_evidence_status import (
    CONFLICTED,
    DECIDED_STATUSES,
    DERIVED,
    ENGINEERING_APPROVAL_REQUIRED,
    FACT,
    INFERENCE,
    NOT_ESTABLISHED,
    UNRESOLVED,
)
from app.cad_engine.investigation_contracts import (
    AUTHORITY_CLASSES,
    CHALLENGE_APPLICABILITY,
    CHALLENGE_AUTHORITY,
    CHALLENGE_BASES,
    CHALLENGE_CALCULATION,
    CHALLENGE_EVIDENCE,
    CHALLENGE_IDENTITY,
    CHALLENGE_STALE,
    CONTRADICTION_STATUSES,
    Contradiction,
    Finding,
    InvestigationRefused,
    canonical_json,
    identity,
)
from app.cad_engine.project_structural_model import ProjectModel

__all__ = [
    "DESIGN_SOURCE_CONFLICT",
    "ENGINE_CALCULATION_DEFECT",
    "ENGINE_INTERPRETATION_DEFECT",
    "IDENTITY_ASSOCIATION_DEFECT",
    "EVIDENCE_GAP",
    "DECISION_REQUIRED",
    "CONTRADICTION_CAUSES",
    "CASE_OPEN",
    "CASE_CHALLENGE_OPEN",
    "CASE_REINVESTIGATION_REQUESTED",
    "CASE_RESOLVED_BY_EVIDENCE",
    "CASE_RESOLVED_BY_DECISION",
    "CASE_UNRESOLVED",
    "CASE_ESCALATED",
    "CASE_SUPERSEDED",
    "CONTRADICTION_CASE_STATUSES",
    "ContradictionTransition",
    "ContradictionCase",
    "classify_contradiction",
    "contradiction_case_from_model",
]

DESIGN_SOURCE_CONFLICT = "DESIGN_SOURCE_CONFLICT"
ENGINE_CALCULATION_DEFECT = "ENGINE_CALCULATION_DEFECT"
ENGINE_INTERPRETATION_DEFECT = "ENGINE_INTERPRETATION_DEFECT"
IDENTITY_ASSOCIATION_DEFECT = "IDENTITY_ASSOCIATION_DEFECT"
EVIDENCE_GAP = "EVIDENCE_GAP"
DECISION_REQUIRED = "DECISION_REQUIRED"
CONTRADICTION_CAUSES = (
    DESIGN_SOURCE_CONFLICT,
    ENGINE_CALCULATION_DEFECT,
    ENGINE_INTERPRETATION_DEFECT,
    IDENTITY_ASSOCIATION_DEFECT,
    EVIDENCE_GAP,
    DECISION_REQUIRED,
)

CASE_OPEN = "OPEN"
CASE_CHALLENGE_OPEN = "CHALLENGE_OPEN"
CASE_REINVESTIGATION_REQUESTED = "REINVESTIGATION_REQUESTED"
CASE_RESOLVED_BY_EVIDENCE = "RESOLVED_BY_EVIDENCE"
CASE_RESOLVED_BY_DECISION = "RESOLVED_BY_DECISION"
CASE_UNRESOLVED = "UNRESOLVED"
CASE_ESCALATED = "ESCALATED"
CASE_SUPERSEDED = "SUPERSEDED"
CONTRADICTION_CASE_STATUSES = (
    CASE_OPEN,
    CASE_CHALLENGE_OPEN,
    CASE_REINVESTIGATION_REQUESTED,
    CASE_RESOLVED_BY_EVIDENCE,
    CASE_RESOLVED_BY_DECISION,
    CASE_UNRESOLVED,
    CASE_ESCALATED,
    CASE_SUPERSEDED,
)

_ALLOWED_TRANSITIONS: Mapping[str, frozenset[str]] = {
    CASE_OPEN: frozenset({
        CASE_CHALLENGE_OPEN, CASE_REINVESTIGATION_REQUESTED,
        CASE_RESOLVED_BY_EVIDENCE, CASE_RESOLVED_BY_DECISION,
        CASE_UNRESOLVED, CASE_ESCALATED, CASE_SUPERSEDED}),
    CASE_CHALLENGE_OPEN: frozenset({
        CASE_REINVESTIGATION_REQUESTED, CASE_RESOLVED_BY_EVIDENCE,
        CASE_RESOLVED_BY_DECISION, CASE_UNRESOLVED, CASE_ESCALATED,
        CASE_SUPERSEDED}),
    CASE_REINVESTIGATION_REQUESTED: frozenset({
        CASE_RESOLVED_BY_EVIDENCE, CASE_RESOLVED_BY_DECISION,
        CASE_UNRESOLVED, CASE_ESCALATED, CASE_SUPERSEDED}),
    CASE_UNRESOLVED: frozenset({
        CASE_CHALLENGE_OPEN, CASE_REINVESTIGATION_REQUESTED,
        CASE_RESOLVED_BY_EVIDENCE, CASE_RESOLVED_BY_DECISION,
        CASE_ESCALATED, CASE_SUPERSEDED}),
    CASE_ESCALATED: frozenset({
        CASE_RESOLVED_BY_EVIDENCE, CASE_RESOLVED_BY_DECISION,
        CASE_UNRESOLVED, CASE_SUPERSEDED}),
    CASE_RESOLVED_BY_EVIDENCE: frozenset({CASE_SUPERSEDED}),
    CASE_RESOLVED_BY_DECISION: frozenset({CASE_SUPERSEDED}),
    CASE_SUPERSEDED: frozenset(),
}

_IDENTITY_FIELDS = frozenset({
    "identity", "member_identity", "source_component_identity", "mark"})
_OBSERVATION_TOKENS = (
    "section match", "section-only", "section only", "proximity",
    "graphical proximity", "repeated appearance", "repetition",
    "repeatedly appears", "not identity",
)


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _contains_observation(text: str) -> bool:
    lower = text.casefold()
    return any(token in lower for token in _OBSERVATION_TOKENS)


def _finding_map(
    contradiction: Contradiction,
    findings: Sequence[Finding] | Mapping[str, Finding],
) -> tuple[Finding, ...]:
    if isinstance(findings, Mapping):
        values = tuple(
            findings[item] for item in contradiction.finding_ids
            if item in findings)
    else:
        values = tuple(findings)
    if any(not isinstance(item, Finding) for item in values):
        raise InvestigationRefused(
            "CONTRADICTION_FINDINGS_INVALID",
            "every finding must be a Finding.")
    by_id = {item.finding_id: item for item in values}
    missing = [
        item for item in contradiction.finding_ids if item not in by_id]
    if missing:
        raise InvestigationRefused(
            "CONTRADICTION_FINDINGS_MISSING",
            f"missing findings: {missing}.")
    if any(item.project_id != contradiction.project_id for item in values):
        raise InvestigationRefused(
            "CONTRADICTION_PROJECT_MISMATCH",
            "a finding belongs to another project.")
    return tuple(by_id[item] for item in contradiction.finding_ids)


@dataclasses.dataclass(frozen=True)
class ContradictionTransition:
    """One immutable contradiction-case status transition."""

    case_id: str
    from_status: str
    to_status: str
    project_revision: int
    reason: str
    resolution_finding_ids: tuple[str, ...] = ()
    decision_reference: str | None = None
    escalation_id: str | None = None
    superseded_by_case_id: str | None = None
    challenge_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "resolution_finding_ids",
            tuple(self.resolution_finding_ids))
        for name in ("case_id", "from_status", "to_status", "reason"):
            if not _text(getattr(self, name)):
                raise InvestigationRefused(
                    "CONTRADICTION_TRANSITION_INCOMPLETE",
                    f"{name} is required.")
        if not isinstance(self.project_revision, int) or isinstance(
                self.project_revision, bool) or self.project_revision < 0:
            raise InvestigationRefused(
                "CONTRADICTION_TRANSITION_INVALID",
                "project_revision must be a non-negative integer.")
        if self.from_status not in CONTRADICTION_CASE_STATUSES \
                or self.to_status not in CONTRADICTION_CASE_STATUSES:
            raise InvestigationRefused(
                "CONTRADICTION_TRANSITION_INVALID",
                "unknown contradiction-case status.")
        if self.to_status not in _ALLOWED_TRANSITIONS.get(
                self.from_status, frozenset()):
            raise InvestigationRefused(
                "CONTRADICTION_TRANSITION_REFUSED",
                f"{self.from_status} -> {self.to_status} is not an allowed "
                "contradiction-case transition.")
        for name in (
                "decision_reference", "escalation_id",
                "superseded_by_case_id", "challenge_id"):
            value = getattr(self, name)
            if value is not None and not _text(value):
                raise InvestigationRefused(
                    "CONTRADICTION_TRANSITION_INCOMPLETE",
                    f"{name} must be non-empty when supplied.")
        if len(set(self.resolution_finding_ids)) != len(
                self.resolution_finding_ids):
            raise InvestigationRefused(
                "CONTRADICTION_TRANSITION_INVALID",
                "resolution_finding_ids contains a duplicate.")
        if self.to_status == CASE_RESOLVED_BY_EVIDENCE:
            if not self.resolution_finding_ids:
                raise InvestigationRefused(
                    "CASE_RESOLUTION_FINDINGS_REQUIRED",
                    "an evidence resolution needs the new finding ids.")
            if self.decision_reference is not None:
                raise InvestigationRefused(
                    "CASE_RESOLUTION_INVALID",
                    "an evidence resolution cannot carry a decision reference.")
        if self.to_status == CASE_RESOLVED_BY_DECISION:
            if not _text(self.decision_reference):
                raise InvestigationRefused(
                    "CASE_DECISION_REFERENCE_REQUIRED",
                    "a decision resolution needs its decision reference.")
            if self.resolution_finding_ids:
                raise InvestigationRefused(
                    "CASE_DECISION_CHANGES_FINDINGS",
                    "a decision-layer resolution cannot rewrite findings.")
        if self.to_status == CASE_ESCALATED and not _text(self.escalation_id):
            raise InvestigationRefused(
                "CASE_ESCALATION_REQUIRED",
                "an escalated case needs its escalation id.")
        if self.to_status == CASE_SUPERSEDED and not _text(
                self.superseded_by_case_id):
            raise InvestigationRefused(
                "CASE_SUPERSESSION_REQUIRED",
                "a superseded case needs its superseding case id.")
        if self.to_status == CASE_CHALLENGE_OPEN and not _text(
                self.challenge_id):
            raise InvestigationRefused(
                "CASE_CHALLENGE_REFERENCE_REQUIRED",
                "a challenge-open case needs its challenge id.")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "from_status": self.from_status,
            "to_status": self.to_status,
            "project_revision": self.project_revision,
            "reason": self.reason,
            "resolution_finding_ids": list(self.resolution_finding_ids),
            "decision_reference": self.decision_reference,
            "escalation_id": self.escalation_id,
            "superseded_by_case_id": self.superseded_by_case_id,
            "challenge_id": self.challenge_id,
        }


@dataclasses.dataclass(frozen=True)
class ContradictionCase:
    """An additive contradiction case over an existing G1.6.1 Contradiction.

    ``contradiction`` is retained as the original snapshot, so the case remains
    auditable even if a later G1.6.3 round removes/replaces the model's current
    contradiction record for the field.
    """

    contradiction: Contradiction
    original_finding_ids: tuple[str, ...]
    cause: str
    status: str
    required_authority: str
    case_id: str = ""
    challenge_ids: tuple[str, ...] = ()
    escalation_id: str | None = None
    resolution_finding_ids: tuple[str, ...] = ()
    decision_reference: str | None = None
    supersedes_case_id: str | None = None
    superseded_by_case_id: str | None = None
    history: tuple[ContradictionTransition, ...] = ()
    created_revision: int = 0
    updated_revision: int = 0

    def __post_init__(self) -> None:
        for name in (
                "original_finding_ids", "challenge_ids",
                "resolution_finding_ids", "history"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        if not isinstance(self.contradiction, Contradiction):
            raise InvestigationRefused(
                "CONTRADICTION_CASE_INVALID",
                "contradiction must be a Contradiction.")
        if not _text(self.case_id):
            raise InvestigationRefused(
                "CONTRADICTION_CASE_INVALID", "case_id is required.")
        if not _text(self.contradiction.project_id):
            raise InvestigationRefused(
                "CONTRADICTION_CASE_INVALID",
                "the contradiction project is missing.")
        if self.cause not in CONTRADICTION_CAUSES:
            raise InvestigationRefused(
                "CONTRADICTION_CAUSE_INVALID",
                f"unknown contradiction cause {self.cause!r}.")
        if self.status not in CONTRADICTION_CASE_STATUSES:
            raise InvestigationRefused(
                "CONTRADICTION_CASE_INVALID",
                f"unknown contradiction-case status {self.status!r}.")
        if self.required_authority not in AUTHORITY_CLASSES:
            raise InvestigationRefused(
                "CONTRADICTION_AUTHORITY_INVALID",
                f"unknown required authority {self.required_authority!r}.")
        if len(self.original_finding_ids) < 2:
            raise InvestigationRefused(
                "CONTRADICTION_CASE_INVALID",
                "a contradiction case needs at least two original findings.")
        if len(set(self.original_finding_ids)) != len(
                self.original_finding_ids):
            raise InvestigationRefused(
                "CONTRADICTION_CASE_INVALID",
                "original_finding_ids contains a duplicate.")
        if self.original_finding_ids != self.contradiction.finding_ids:
            raise InvestigationRefused(
                "CONTRADICTION_FINDINGS_CHANGED",
                "the case must preserve the contradiction's original "
                "finding ids exactly.")
        if self.contradiction.project_id is None:
            raise InvestigationRefused(
                "CONTRADICTION_CASE_INVALID",
                "the contradiction project is missing.")
        for name in ("challenge_ids", "resolution_finding_ids"):
            values = getattr(self, name)
            if len(set(values)) != len(values):
                raise InvestigationRefused(
                    "CONTRADICTION_CASE_INVALID",
                    f"{name} contains a duplicate.")
        for name in (
                "escalation_id", "decision_reference",
                "supersedes_case_id", "superseded_by_case_id"):
            value = getattr(self, name)
            if value is not None and not _text(value):
                raise InvestigationRefused(
                    "CONTRADICTION_CASE_INVALID",
                    f"{name} must be non-empty when supplied.")
        for name in ("created_revision", "updated_revision"):
            value = getattr(self, name)
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise InvestigationRefused(
                    "CONTRADICTION_CASE_INVALID",
                    f"{name} must be a non-negative integer.")
        if self.updated_revision < self.created_revision:
            raise InvestigationRefused(
                "CONTRADICTION_CASE_INVALID",
                "updated_revision cannot be before created_revision.")
        if self.supersedes_case_id == self.case_id:
            raise InvestigationRefused(
                "CONTRADICTION_CASE_INVALID",
                "a case cannot supersede itself.")
        if self.superseded_by_case_id == self.case_id:
            raise InvestigationRefused(
                "CONTRADICTION_CASE_INVALID",
                "a case cannot be superseded by itself.")
        if self.status == CASE_SUPERSEDED and not _text(
                self.superseded_by_case_id):
            raise InvestigationRefused(
                "CONTRADICTION_CASE_INVALID",
                "a superseded case needs its superseding case id.")
        if self.superseded_by_case_id is not None and (
                self.status != CASE_SUPERSEDED):
            raise InvestigationRefused(
                "CONTRADICTION_CASE_INVALID",
                "only a superseded case carries superseded_by_case_id.")
        if self.status == CASE_CHALLENGE_OPEN and not self.challenge_ids:
            raise InvestigationRefused(
                "CONTRADICTION_CASE_INVALID",
                "a challenge-open case needs at least one challenge id.")
        if self.status == CASE_RESOLVED_BY_EVIDENCE:
            if not self.resolution_finding_ids:
                raise InvestigationRefused(
                    "CONTRADICTION_CASE_INVALID",
                    "an evidence-resolved case needs its new finding ids.")
            if not any(item not in self.original_finding_ids
                       for item in self.resolution_finding_ids):
                raise InvestigationRefused(
                    "CONTRADICTION_CASE_INVALID",
                    "an evidence resolution needs at least one new finding.")
            if self.decision_reference is not None:
                raise InvestigationRefused(
                    "CONTRADICTION_CASE_INVALID",
                    "an evidence-resolved case cannot carry a decision.")
        if self.status == CASE_RESOLVED_BY_DECISION:
            if not _text(self.decision_reference):
                raise InvestigationRefused(
                    "CONTRADICTION_CASE_INVALID",
                    "a decision-resolved case needs its decision reference.")
            if self.resolution_finding_ids:
                raise InvestigationRefused(
                    "CONTRADICTION_CASE_INVALID",
                    "a decision-resolved case cannot rewrite findings.")
        if self.status == CASE_ESCALATED and not _text(self.escalation_id):
            raise InvestigationRefused(
                "CONTRADICTION_CASE_INVALID",
                "an escalated case needs its escalation id.")
        self._validate_history()

    @property
    def contradiction_id(self) -> str:
        return self.contradiction.contradiction_id

    @property
    def project_id(self) -> str:
        return str(self.contradiction.project_id)

    @property
    def entity_id(self) -> str:
        return self.contradiction.entity_id

    @property
    def field(self) -> str:
        return self.contradiction.field

    def _validate_history(self) -> None:
        if not self.history:
            if self.status != CASE_OPEN:
                raise InvestigationRefused(
                    "CONTRADICTION_HISTORY_INVALID",
                    "a case without history must be OPEN.")
            if self.updated_revision != self.created_revision:
                raise InvestigationRefused(
                    "CONTRADICTION_HISTORY_INVALID",
                    "an untouched case must keep one revision.")
            return
        previous = CASE_OPEN
        for transition in self.history:
            if not isinstance(transition, ContradictionTransition):
                raise InvestigationRefused(
                    "CONTRADICTION_HISTORY_INVALID",
                    "every history item must be a ContradictionTransition.")
            if transition.case_id != self.case_id:
                raise InvestigationRefused(
                    "CONTRADICTION_HISTORY_INVALID",
                    "a history transition belongs to another case.")
            if transition.from_status != previous:
                raise InvestigationRefused(
                    "CONTRADICTION_HISTORY_INVALID",
                    "contradiction-case history statuses are not contiguous.")
            previous = transition.to_status
        if previous != self.status:
            raise InvestigationRefused(
                "CONTRADICTION_HISTORY_INVALID",
                "the last transition does not match the case status.")
        if self.history[-1].project_revision != self.updated_revision:
            raise InvestigationRefused(
                "CONTRADICTION_HISTORY_INVALID",
                "the last transition revision is not updated_revision.")
        for transition in self.history:
            if transition.challenge_id is not None and (
                    transition.challenge_id not in self.challenge_ids):
                raise InvestigationRefused(
                    "CONTRADICTION_HISTORY_INVALID",
                    "a transition challenge id is not in challenge_ids.")
        last = self.history[-1]
        if self.status == CASE_CHALLENGE_OPEN and (
                last.challenge_id is None):
            raise InvestigationRefused(
                "CONTRADICTION_HISTORY_INVALID",
                "the challenge-open transition needs its challenge id.")
        if self.status == CASE_RESOLVED_BY_EVIDENCE and (
                last.resolution_finding_ids != self.resolution_finding_ids):
            raise InvestigationRefused(
                "CONTRADICTION_HISTORY_INVALID",
                "the resolution findings do not match the last transition.")
        if self.status == CASE_RESOLVED_BY_DECISION and (
                last.decision_reference != self.decision_reference):
            raise InvestigationRefused(
                "CONTRADICTION_HISTORY_INVALID",
                "the decision reference does not match the last transition.")
        if self.status == CASE_ESCALATED and (
                last.escalation_id != self.escalation_id):
            raise InvestigationRefused(
                "CONTRADICTION_HISTORY_INVALID",
                "the escalation id does not match the last transition.")
        if self.status == CASE_SUPERSEDED and (
                last.superseded_by_case_id != self.superseded_by_case_id):
            raise InvestigationRefused(
                "CONTRADICTION_HISTORY_INVALID",
                "the superseding case id does not match the last transition.")

    def transition(
        self, transition: ContradictionTransition,
    ) -> "ContradictionCase":
        if not isinstance(transition, ContradictionTransition):
            raise InvestigationRefused(
                "CONTRADICTION_TRANSITION_INVALID",
                "transition must be a ContradictionTransition.")
        if transition.case_id != self.case_id:
            raise InvestigationRefused(
                "CONTRADICTION_TRANSITION_INVALID",
                "the transition belongs to another case.")
        if transition.from_status != self.status:
            raise InvestigationRefused(
                "CONTRADICTION_TRANSITION_MISMATCH",
                f"case is {self.status}, not {transition.from_status}.")
        challenge_ids = self.challenge_ids
        if transition.challenge_id is not None and (
                transition.challenge_id not in challenge_ids):
            challenge_ids = challenge_ids + (transition.challenge_id,)
        return dataclasses.replace(
            self,
            status=transition.to_status,
            history=self.history + (transition,),
            updated_revision=transition.project_revision,
            challenge_ids=challenge_ids,
            resolution_finding_ids=(
                transition.resolution_finding_ids
                if transition.to_status == CASE_RESOLVED_BY_EVIDENCE
                else self.resolution_finding_ids),
            decision_reference=(
                transition.decision_reference
                if transition.to_status == CASE_RESOLVED_BY_DECISION
                else self.decision_reference),
            escalation_id=(
                transition.escalation_id
                if transition.to_status == CASE_ESCALATED
                else self.escalation_id),
            superseded_by_case_id=(
                transition.superseded_by_case_id
                if transition.to_status == CASE_SUPERSEDED
                else self.superseded_by_case_id),
        )

    def as_mapping(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "contradiction": self.contradiction.as_mapping(),
            "contradiction_id": self.contradiction_id,
            "project_id": self.project_id,
            "entity_id": self.entity_id,
            "field": self.field,
            "original_finding_ids": list(self.original_finding_ids),
            "cause": self.cause,
            "status": self.status,
            "required_authority": self.required_authority,
            "challenge_ids": list(self.challenge_ids),
            "escalation_id": self.escalation_id,
            "resolution_finding_ids": list(self.resolution_finding_ids),
            "decision_reference": self.decision_reference,
            "supersedes_case_id": self.supersedes_case_id,
            "superseded_by_case_id": self.superseded_by_case_id,
            "history": [item.as_mapping() for item in self.history],
            "created_revision": self.created_revision,
            "updated_revision": self.updated_revision,
        }

    @classmethod
    def from_contradiction(
        cls,
        contradiction: Contradiction,
        *,
        model: ProjectModel,
        cause: str,
        require_current: bool = True,
    ) -> "ContradictionCase":
        if not isinstance(contradiction, Contradiction):
            raise InvestigationRefused(
                "CONTRADICTION_CASE_INVALID",
                "contradiction must be a Contradiction.")
        if not isinstance(model, ProjectModel):
            raise InvestigationRefused(
                "MODEL_INVALID", "model must be a ProjectModel.")
        if contradiction.project_id != model.project_id:
            raise InvestigationRefused(
                "CONTRADICTION_PROJECT_MISMATCH",
                "the contradiction belongs to another project.")
        if contradiction.status not in CONTRADICTION_STATUSES:
            raise InvestigationRefused(
                "CONTRADICTION_STATUS_INVALID",
                f"unknown contradiction status {contradiction.status!r}.")
        if cause not in CONTRADICTION_CAUSES:
            raise InvestigationRefused(
                "CONTRADICTION_CAUSE_INVALID",
                f"unknown contradiction cause {cause!r}.")
        if require_current:
            current = {
                item.contradiction_id for item in model.contradictions}
            if contradiction.contradiction_id not in current:
                raise InvestigationRefused(
                    "CONTRADICTION_NOT_CURRENT",
                    "a new case must reference a current model contradiction.")
        known = {item.finding_id for item in model.findings}
        missing = [
            item for item in contradiction.finding_ids if item not in known]
        if missing:
            raise InvestigationRefused(
                "CONTRADICTION_FINDINGS_MISSING",
                f"the contradiction names unknown findings: {missing}.")
        case_id = identity(
            "CC",
            contradiction.project_id,
            contradiction.entity_id,
            contradiction.field,
            contradiction.finding_ids,
            cause,
            contradiction.project_revision,
        )
        return cls(
            contradiction=contradiction,
            original_finding_ids=contradiction.finding_ids,
            cause=cause,
            status=CASE_OPEN,
            required_authority=contradiction.required_authority,
            case_id=case_id,
            created_revision=model.revision,
            updated_revision=model.revision)


def classify_contradiction(
    contradiction: Contradiction,
    findings: Sequence[Finding] | Mapping[str, Finding],
    *,
    challenge_basis: str | None = None,
) -> str:
    """Return a conservative, deterministic cause for one contradiction.

    The classifier never ranks engines, uses confidence or selects a winner.
    It inspects only the findings' statuses, evidence addresses, applicability
    and statements.  An explicit challenge basis can narrow the cause; it is
    validated against the existing challenge basis vocabulary.
    """
    if not isinstance(contradiction, Contradiction):
        raise InvestigationRefused(
            "CONTRADICTION_CASE_INVALID",
            "contradiction must be a Contradiction.")
    if challenge_basis is not None and challenge_basis not in CHALLENGE_BASES:
        raise InvestigationRefused(
            "CHALLENGE_BASIS_INVALID",
            f"unknown challenge basis {challenge_basis!r}.")
    values = _finding_map(contradiction, findings)
    if challenge_basis is not None:
        if challenge_basis == CHALLENGE_CALCULATION:
            return ENGINE_CALCULATION_DEFECT
        if challenge_basis == CHALLENGE_IDENTITY:
            return IDENTITY_ASSOCIATION_DEFECT
        if challenge_basis == CHALLENGE_APPLICABILITY:
            return ENGINE_INTERPRETATION_DEFECT
        if challenge_basis == CHALLENGE_AUTHORITY:
            return DECISION_REQUIRED
        if challenge_basis == CHALLENGE_STALE:
            return EVIDENCE_GAP
        if challenge_basis == CHALLENGE_EVIDENCE:
            return (
                DESIGN_SOURCE_CONFLICT
                if any(item.evidence for item in values)
                else EVIDENCE_GAP)

    if all(item.status in (NOT_ESTABLISHED, UNRESOLVED) for item in values):
        return EVIDENCE_GAP
    if contradiction.status == ENGINEERING_APPROVAL_REQUIRED or (
            contradiction.required_authority == AUTHORITY_ENGINEER_APPROVAL):
        return DECISION_REQUIRED

    if values and all(item.status == DERIVED for item in values):
        evidence_sets = {
            tuple(sorted(address.address_id for address in item.evidence))
            for item in values}
        value_set = {canonical_json(item.value) for item in values}
        if len(value_set) > 1 and len(evidence_sets) == 1:
            return ENGINE_CALCULATION_DEFECT

    identity_text = " ".join(
        f"{item.statement} {' '.join(item.conflicts)}" for item in values)
    if contradiction.field in _IDENTITY_FIELDS or _contains_observation(
            identity_text):
        if not all(
                item.status in DECIDED_STATUSES and item.evidence
                for item in values):
            return IDENTITY_ASSOCIATION_DEFECT

    if any(
            item.status in (INFERENCE, UNRESOLVED)
            or item.applicability in ("INFERRED", "UNRESOLVED")
            for item in values):
        return ENGINE_INTERPRETATION_DEFECT

    if any(item.evidence for item in values):
        return DESIGN_SOURCE_CONFLICT

    return DECISION_REQUIRED


def contradiction_case_from_model(
    model: ProjectModel,
    contradiction_id: str,
    *,
    cause: str | None = None,
    challenge_basis: str | None = None,
) -> ContradictionCase:
    """Build a case for one current model contradiction."""
    if not isinstance(model, ProjectModel):
        raise InvestigationRefused(
            "MODEL_INVALID", "model must be a ProjectModel.")
    contradiction = next(
        (item for item in model.contradictions
         if item.contradiction_id == contradiction_id), None)
    if contradiction is None:
        raise InvestigationRefused(
            "UNKNOWN_CONTRADICTION",
            f"no contradiction {contradiction_id!r} is current.")
    resolved_cause = (
        cause if cause is not None else classify_contradiction(
            contradiction, model.findings,
            challenge_basis=challenge_basis))
    return ContradictionCase.from_contradiction(
        contradiction, model=model, cause=resolved_cause)
