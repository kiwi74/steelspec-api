"""G1.6.4 Slice 1 — immutable disagreement ledger.

The ledger wraps the existing ``ProjectModel`` and holds the Slice 1 records
that the project model does not have fields for:

* challenge records;
* contradiction cases;
* references to the model's escalations;
* the G1.6.4 audit event subset.

It is immutable.  Historical challenge/contradiction records are retained; a
status transition appends to the record's own history and replaces the record
in the ledger with the next immutable value (the history preserves the prior
statuses).  No human decision records exist in Slice 1.

This module does not modify ``ProjectModel`` or the G1.6.3 transaction.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.investigation_challenge import ChallengeRecord
from app.cad_engine.investigation_contradiction import ContradictionCase
from app.cad_engine.investigation_contracts import (
    EVENT_CHALLENGE,
    EVENT_CONTRADICTION,
    EVENT_ESCALATION,
    EVENT_REVISION,
    EVENT_SUPERSESSION,
    Escalation,
    InvestigationEvent,
    InvestigationRefused,
)
from app.cad_engine.project_structural_model import ProjectModel

__all__ = [
    "AUDIT_EVENT_KINDS",
    "EscalationReference",
    "InvestigationDecisionState",
]

AUDIT_EVENT_KINDS = frozenset({
    EVENT_CHALLENGE,
    EVENT_CONTRADICTION,
    EVENT_ESCALATION,
    EVENT_SUPERSESSION,
    EVENT_REVISION,
})


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


@dataclasses.dataclass(frozen=True)
class EscalationReference:
    """A stable reference to one escalation in the wrapped project model."""

    escalation_id: str
    status: str
    required_authority: str
    project_revision: int
    case_id: str | None = None
    challenge_id: str | None = None

    def __post_init__(self) -> None:
        for name in ("escalation_id", "status", "required_authority"):
            if not _text(getattr(self, name)):
                raise InvestigationRefused(
                    "ESCALATION_REFERENCE_INVALID",
                    f"{name} is required.")
        for name in ("case_id", "challenge_id"):
            value = getattr(self, name)
            if value is not None and not _text(value):
                raise InvestigationRefused(
                    "ESCALATION_REFERENCE_INVALID",
                    f"{name} must be non-empty when supplied.")
        if not isinstance(self.project_revision, int) or isinstance(
                self.project_revision, bool) or self.project_revision < 0:
            raise InvestigationRefused(
                "ESCALATION_REFERENCE_INVALID",
                "project_revision must be a non-negative integer.")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "escalation_id": self.escalation_id,
            "status": self.status,
            "required_authority": self.required_authority,
            "project_revision": self.project_revision,
            "case_id": self.case_id,
            "challenge_id": self.challenge_id,
        }


@dataclasses.dataclass(frozen=True)
class InvestigationDecisionState:
    """The immutable Slice 1 disagreement ledger at one project revision."""

    project_id: str
    model: ProjectModel
    challenges: tuple[ChallengeRecord, ...] = ()
    contradiction_cases: tuple[ContradictionCase, ...] = ()
    escalation_references: tuple[EscalationReference, ...] = ()
    audit_events: tuple[InvestigationEvent, ...] = ()

    def __post_init__(self) -> None:
        for name in (
                "challenges", "contradiction_cases",
                "escalation_references", "audit_events"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        if not _text(self.project_id):
            raise InvestigationRefused(
                "STATE_PROJECT_MISSING", "project_id is required.")
        if not isinstance(self.model, ProjectModel):
            raise InvestigationRefused(
                "STATE_MODEL_INVALID", "model must be a ProjectModel.")
        if self.model.project_id != self.project_id:
            raise InvestigationRefused(
                "STATE_PROJECT_MISMATCH",
                "the ledger project is not the model project.")
        if any(not isinstance(item, ChallengeRecord) for item in self.challenges):
            raise InvestigationRefused(
                "STATE_CHALLENGE_INVALID",
                "every challenge must be a ChallengeRecord.")
        if any(not isinstance(item, ContradictionCase)
               for item in self.contradiction_cases):
            raise InvestigationRefused(
                "STATE_CASE_INVALID",
                "every contradiction case must be a ContradictionCase.")
        if any(not isinstance(item, EscalationReference)
               for item in self.escalation_references):
            raise InvestigationRefused(
                "STATE_ESCALATION_REFERENCE_INVALID",
                "every escalation reference must be an EscalationReference.")
        if any(not isinstance(item, InvestigationEvent)
               for item in self.audit_events):
            raise InvestigationRefused(
                "STATE_AUDIT_EVENT_INVALID",
                "every audit event must be an InvestigationEvent.")
        self._validate_challenges()
        self._validate_cases()
        self._validate_escalation_references()
        self._validate_audit_events()
        object.__setattr__(
            self, "challenges",
            tuple(sorted(self.challenges, key=lambda item: item.challenge_id)))
        object.__setattr__(
            self, "contradiction_cases",
            tuple(sorted(
                self.contradiction_cases, key=lambda item: item.case_id)))
        object.__setattr__(
            self, "escalation_references",
            tuple(sorted(
                self.escalation_references,
                key=lambda item: item.escalation_id)))
        object.__setattr__(
            self, "audit_events",
            tuple(sorted(self.audit_events, key=lambda item: item.sequence)))

    @property
    def revision(self) -> int:
        return self.model.revision

    def challenge_by_id(self, challenge_id: str) -> ChallengeRecord | None:
        for item in self.challenges:
            if item.challenge_id == challenge_id:
                return item
        return None

    def case_by_id(self, case_id: str) -> ContradictionCase | None:
        for item in self.contradiction_cases:
            if item.case_id == case_id:
                return item
        return None

    def model_digest(self) -> str:
        return self.model.model_digest()

    def history_digest(self) -> str:
        return self.model.history_digest()

    def _validate_challenges(self) -> None:
        if len({item.challenge_id for item in self.challenges}) != len(
                self.challenges):
            raise InvestigationRefused(
                "STATE_CHALLENGE_DUPLICATE",
                "the ledger contains a duplicate challenge id.")
        finding_ids = {item.finding_id for item in self.model.findings}
        challenge_ids = {item.challenge_id for item in self.challenges}
        for item in self.challenges:
            if item.request.project_id != self.project_id:
                raise InvestigationRefused(
                    "STATE_CHALLENGE_PROJECT_MISMATCH",
                    "a challenge belongs to another project.")
            parent_id = item.request.parent_challenge_id
            if parent_id is None:
                if item.depth != 1:
                    raise InvestigationRefused(
                        "STATE_CHALLENGE_DEPTH_INVALID",
                        "a root challenge must have depth 1.")
            else:
                parent = next(
                    (candidate for candidate in self.challenges
                     if candidate.challenge_id == parent_id), None)
                if parent is None:
                    raise InvestigationRefused(
                        "STATE_CHALLENGE_PARENT_MISSING",
                        "a challenge parent is not in the ledger.")
                if item.depth != parent.depth + 1:
                    raise InvestigationRefused(
                        "STATE_CHALLENGE_DEPTH_INVALID",
                        "a challenge depth does not follow its parent.")
            if item.created_revision > self.model.revision \
                    or item.updated_revision > self.model.revision:
                raise InvestigationRefused(
                    "STATE_CHALLENGE_FUTURE_REVISION",
                    "a challenge revision is ahead of the model.")
            for transition in item.history:
                if transition.project_revision > self.model.revision:
                    raise InvestigationRefused(
                        "STATE_CHALLENGE_FUTURE_REVISION",
                        "a challenge transition is ahead of the model.")
            if item.target_entity_id is not None:
                target = next(
                    (finding for finding in self.model.findings
                     if finding.finding_id
                     == item.request.target_finding_id), None)
                if target is None:
                    raise InvestigationRefused(
                        "STATE_CHALLENGE_TARGET_MISSING",
                        "a challenge target finding is not in the model.")
                if target.entity_id != item.target_entity_id or (
                        target.field != item.target_field):
                    raise InvestigationRefused(
                        "STATE_CHALLENGE_TARGET_MISMATCH",
                        "a challenge target does not match its finding.")
                if item.target_revision is not None and (
                        item.target_revision != target.project_revision):
                    raise InvestigationRefused(
                        "STATE_CHALLENGE_TARGET_MISMATCH",
                        "a challenge target revision does not match its "
                        "finding.")
            if item.supersedes_challenge_id is not None and (
                    item.supersedes_challenge_id not in challenge_ids):
                raise InvestigationRefused(
                    "STATE_CHALLENGE_SUPERSESSION_BROKEN",
                    "a challenge names an unknown superseded challenge.")
            if item.superseded_by_challenge_id is not None and (
                    item.superseded_by_challenge_id not in challenge_ids):
                raise InvestigationRefused(
                    "STATE_CHALLENGE_SUPERSESSION_BROKEN",
                    "a challenge names an unknown superseding challenge.")
            if item.request.target_finding_id not in finding_ids and (
                    item.target_entity_id is not None):
                raise InvestigationRefused(
                    "STATE_CHALLENGE_TARGET_MISSING",
                    "a challenge target finding is not in the model.")

    def _validate_cases(self) -> None:
        if len({item.case_id for item in self.contradiction_cases}) != len(
                self.contradiction_cases):
            raise InvestigationRefused(
                "STATE_CASE_DUPLICATE",
                "the ledger contains a duplicate contradiction case id.")
        finding_ids = {item.finding_id for item in self.model.findings}
        challenge_ids = {item.challenge_id for item in self.challenges}
        case_ids = {item.case_id for item in self.contradiction_cases}
        escalation_ids = {item.escalation_id for item in self.model.escalations}
        for item in self.contradiction_cases:
            if item.project_id != self.project_id:
                raise InvestigationRefused(
                    "STATE_CASE_PROJECT_MISMATCH",
                    "a contradiction case belongs to another project.")
            if item.created_revision > self.model.revision \
                    or item.updated_revision > self.model.revision:
                raise InvestigationRefused(
                    "STATE_CASE_FUTURE_REVISION",
                    "a contradiction case revision is ahead of the model.")
            for transition in item.history:
                if transition.project_revision > self.model.revision:
                    raise InvestigationRefused(
                        "STATE_CASE_FUTURE_REVISION",
                        "a contradiction transition is ahead of the model.")
            for finding_id in item.original_finding_ids:
                if finding_id not in finding_ids:
                    raise InvestigationRefused(
                        "STATE_CASE_FINDING_MISSING",
                        "a case original finding is not in the model.")
            for finding_id in item.resolution_finding_ids:
                if finding_id not in finding_ids:
                    raise InvestigationRefused(
                        "STATE_CASE_FINDING_MISSING",
                        "a case resolution finding is not in the model.")
            for challenge_id in item.challenge_ids:
                if challenge_id not in challenge_ids:
                    raise InvestigationRefused(
                        "STATE_CASE_CHALLENGE_MISSING",
                        "a case names a challenge not in the ledger.")
            if item.escalation_id is not None and (
                    item.escalation_id not in escalation_ids):
                raise InvestigationRefused(
                    "STATE_CASE_ESCALATION_MISSING",
                    "a case names an escalation not in the model.")
            if item.supersedes_case_id is not None and (
                    item.supersedes_case_id not in case_ids):
                raise InvestigationRefused(
                    "STATE_CASE_SUPERSESSION_BROKEN",
                    "a case names an unknown superseded case.")
            if item.superseded_by_case_id is not None and (
                    item.superseded_by_case_id not in case_ids):
                raise InvestigationRefused(
                    "STATE_CASE_SUPERSESSION_BROKEN",
                    "a case names an unknown superseding case.")

    def _validate_escalation_references(self) -> None:
        if len({item.escalation_id for item in self.escalation_references}) != (
                len(self.escalation_references)):
            raise InvestigationRefused(
                "STATE_ESCALATION_REFERENCE_DUPLICATE",
                "the ledger contains a duplicate escalation reference.")
        escalations = {
            item.escalation_id: item for item in self.model.escalations}
        challenge_ids = {item.challenge_id for item in self.challenges}
        case_ids = {item.case_id for item in self.contradiction_cases}
        for reference in self.escalation_references:
            escalation = escalations.get(reference.escalation_id)
            if escalation is None:
                raise InvestigationRefused(
                    "STATE_ESCALATION_MISSING",
                    "an escalation reference names an unknown escalation.")
            if reference.status != escalation.status \
                    or reference.required_authority != escalation.required_authority:
                raise InvestigationRefused(
                    "STATE_ESCALATION_REFERENCE_MISMATCH",
                    "an escalation reference does not match its escalation.")
            if reference.project_revision > self.model.revision:
                raise InvestigationRefused(
                    "STATE_ESCALATION_REFERENCE_FUTURE_REVISION",
                    "an escalation reference revision is ahead of the model.")
            if reference.case_id is not None and (
                    reference.case_id not in case_ids):
                raise InvestigationRefused(
                    "STATE_ESCALATION_REFERENCE_MISMATCH",
                    "an escalation reference names an unknown case.")
            if reference.challenge_id is not None and (
                    reference.challenge_id not in challenge_ids):
                raise InvestigationRefused(
                    "STATE_ESCALATION_REFERENCE_MISMATCH",
                    "an escalation reference names an unknown challenge.")

    def _validate_audit_events(self) -> None:
        model_events = {item.event_id: item for item in self.model.events}
        if len({item.event_id for item in self.audit_events}) != len(
                self.audit_events):
            raise InvestigationRefused(
                "STATE_AUDIT_EVENT_DUPLICATE",
                "the ledger contains a duplicate audit event.")
        for event in self.audit_events:
            if event.event_id not in model_events:
                raise InvestigationRefused(
                    "STATE_AUDIT_EVENT_MISSING",
                    "an audit event is not in the model event history.")
            if model_events[event.event_id] != event:
                raise InvestigationRefused(
                    "STATE_AUDIT_EVENT_MISMATCH",
                    "an audit event differs from its model event.")
            if event.kind not in AUDIT_EVENT_KINDS:
                raise InvestigationRefused(
                    "STATE_AUDIT_EVENT_KIND_INVALID",
                    f"{event.kind!r} is not a G1.6.4 audit event kind.")
            if event.project_revision > self.model.revision:
                raise InvestigationRefused(
                    "STATE_AUDIT_EVENT_FUTURE_REVISION",
                    "an audit event revision is ahead of the model.")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": "steelspec-g1.6.4-decision-state-1",
            "project_id": self.project_id,
            "revision": self.model.revision,
            "model": self.model.as_mapping(),
            "model_digest": self.model.model_digest(),
            "history_digest": self.model.history_digest(),
            "challenges": [item.as_mapping() for item in self.challenges],
            "contradiction_cases": [
                item.as_mapping() for item in self.contradiction_cases],
            "escalation_references": [
                item.as_mapping() for item in self.escalation_references],
            "audit_events": [
                item.as_mapping() for item in self.audit_events],
        }

    @classmethod
    def from_model(cls, model: ProjectModel) -> "InvestigationDecisionState":
        """Start a ledger over a model with no challenge/case records yet."""
        if not isinstance(model, ProjectModel):
            raise InvestigationRefused(
                "MODEL_INVALID", "model must be a ProjectModel.")
        audit = tuple(
            item for item in model.events if item.kind in AUDIT_EVENT_KINDS)
        references = tuple(
            EscalationReference(
                escalation_id=item.escalation_id,
                status=item.status,
                required_authority=item.required_authority,
                project_revision=item.project_revision)
            for item in model.escalations)
        return cls(
            project_id=model.project_id,
            model=model,
            escalation_references=references,
            audit_events=audit)
