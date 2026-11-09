"""G1.6.4 Slice 2 — immutable human-decision ledger.

The ledger wraps the existing Slice 1 ``InvestigationDecisionState`` and adds:

* decision request records with append-only lifecycle history;
* human decision records with append-only supersession links;
* decision audit events in the Slice 2 ledger.

The wrapped Slice 1 ledger is never modified.  The project model's findings,
fields, evidence inventory, contradictions and unresolved set are carried
through unchanged.  Decision audit events do not enter ``ProjectModel.events``;
they live only in this decision ledger.

This constructor is **structural**.  It validates identity, references,
ordering and supersession links, but it does not re-run ``DecisionPolicy``.
The documented authority/policy boundary is
``investigation_human_decision_transaction.apply_human_decision_round``; the
same Slice 1 limitation applies here: a directly constructed ledger of existing
records is not independently policy-verified.
"""
from __future__ import annotations

import dataclasses
from typing import Any

from app.cad_engine.human_decision import (
    LIFECYCLE_RECORDED,
    LIFECYCLE_SUPERSEDED,
    HumanDecision,
    DecisionRequestRecord,
)
from app.cad_engine.investigation_contracts import (
    EVENT_DECISION,
    EVENT_ESCALATION,
    EVENT_SUPERSESSION,
    InvestigationEvent,
    InvestigationRefused,
)
from app.cad_engine.investigation_decision_state import (
    InvestigationDecisionState,
)
from app.cad_engine.project_structural_model import ProjectModel

__all__ = [
    "DECISION_AUDIT_EVENT_KINDS",
    "InvestigationHumanDecisionState",
]

DECISION_AUDIT_EVENT_KINDS = frozenset({
    EVENT_DECISION,
    EVENT_ESCALATION,
    EVENT_SUPERSESSION,
})


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


@dataclasses.dataclass(frozen=True)
class InvestigationHumanDecisionState:
    """The immutable human-decision ledger at one project revision."""

    ledger: InvestigationDecisionState
    decision_requests: tuple[DecisionRequestRecord, ...] = ()
    human_decisions: tuple[HumanDecision, ...] = ()
    decision_audit_events: tuple[InvestigationEvent, ...] = ()

    def __post_init__(self) -> None:
        for name in (
                "decision_requests", "human_decisions",
                "decision_audit_events"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        if not isinstance(self.ledger, InvestigationDecisionState):
            raise InvestigationRefused(
                "HUMAN_DECISION_LEDGER_INVALID",
                "ledger must be an InvestigationDecisionState.")
        if any(not isinstance(item, DecisionRequestRecord)
               for item in self.decision_requests):
            raise InvestigationRefused(
                "HUMAN_DECISION_REQUEST_INVALID",
                "every decision request must be a DecisionRequestRecord.")
        if any(not isinstance(item, HumanDecision)
               for item in self.human_decisions):
            raise InvestigationRefused(
                "HUMAN_DECISION_RECORD_INVALID",
                "every human decision must be a HumanDecision.")
        if any(not isinstance(item, InvestigationEvent)
               for item in self.decision_audit_events):
            raise InvestigationRefused(
                "HUMAN_DECISION_AUDIT_INVALID",
                "every decision audit event must be an InvestigationEvent.")
        self._validate_requests()
        self._validate_decisions()
        self._validate_audit_events()
        object.__setattr__(
            self, "decision_requests",
            tuple(sorted(
                self.decision_requests, key=lambda item: item.request_id)))
        object.__setattr__(
            self, "human_decisions",
            tuple(sorted(
                self.human_decisions, key=lambda item: item.decision_id)))
        object.__setattr__(
            self, "decision_audit_events",
            tuple(sorted(
                self.decision_audit_events,
                key=lambda item: (item.sequence, item.event_id))))

    @property
    def project_id(self) -> str:
        return self.ledger.project_id

    @property
    def model(self) -> ProjectModel:
        return self.ledger.model

    @property
    def revision(self) -> int:
        return self.ledger.model.revision

    def request_by_id(self, request_id: str) -> DecisionRequestRecord | None:
        for item in self.decision_requests:
            if item.request_id == request_id:
                return item
        return None

    def decision_by_id(self, decision_id: str) -> HumanDecision | None:
        for item in self.human_decisions:
            if item.decision_id == decision_id:
                return item
        return None

    def _validate_requests(self) -> None:
        if len({item.request_id for item in self.decision_requests}) != len(
                self.decision_requests):
            raise InvestigationRefused(
                "HUMAN_DECISION_REQUEST_DUPLICATE",
                "the ledger contains a duplicate decision request id.")
        for item in self.decision_requests:
            if item.request.project_id != self.project_id:
                raise InvestigationRefused(
                    "HUMAN_DECISION_REQUEST_PROJECT_MISMATCH",
                    "a decision request belongs to another project.")
            if item.created_revision > self.revision \
                    or item.updated_revision > self.revision:
                raise InvestigationRefused(
                    "HUMAN_DECISION_REQUEST_FUTURE_REVISION",
                    "a decision request revision is ahead of the model.")
            for transition in item.history:
                if transition.project_revision > self.revision:
                    raise InvestigationRefused(
                        "HUMAN_DECISION_REQUEST_FUTURE_REVISION",
                        "a decision request transition is ahead of the model.")
            if item.supersedes_request_id is not None and (
                    self.request_by_id(item.supersedes_request_id) is None):
                raise InvestigationRefused(
                    "HUMAN_DECISION_REQUEST_SUPERSESSION_BROKEN",
                    "a request names an unknown superseded request.")
            if item.superseded_by_request_id is not None and (
                    self.request_by_id(item.superseded_by_request_id) is None):
                raise InvestigationRefused(
                    "HUMAN_DECISION_REQUEST_SUPERSESSION_BROKEN",
                    "a request names an unknown superseding request.")

    def _validate_decisions(self) -> None:
        if len({item.decision_id for item in self.human_decisions}) != len(
                self.human_decisions):
            raise InvestigationRefused(
                "HUMAN_DECISION_RECORD_DUPLICATE",
                "the ledger contains a duplicate decision id.")
        findings = {item.finding_id for item in self.model.findings}
        challenges = {item.challenge_id for item in self.ledger.challenges}
        cases = {
            item.case_id for item in self.ledger.contradiction_cases}
        escalations = {
            item.escalation_id for item in self.model.escalations}
        decisions = {
            item.decision_id: item for item in self.human_decisions}
        for item in self.human_decisions:
            if item.project_id != self.project_id:
                raise InvestigationRefused(
                    "HUMAN_DECISION_PROJECT_MISMATCH",
                    "a decision belongs to another project.")
            if item.project_revision > self.revision:
                raise InvestigationRefused(
                    "HUMAN_DECISION_FUTURE_REVISION",
                    "a decision revision is ahead of the model.")
            request = self.request_by_id(item.request_id)
            if request is None:
                raise InvestigationRefused(
                    "HUMAN_DECISION_REQUEST_MISSING",
                    "a decision names a request not in the ledger.")
            if request.request.entity_id != item.entity_id or (
                    request.request.field != item.field):
                raise InvestigationRefused(
                    "HUMAN_DECISION_REQUEST_SCOPE_MISMATCH",
                    "a decision does not match its request entity/field.")
            if (request.request.category, request.request.owner,
                    request.request.required_authority) != (
                    item.category, item.owner, item.required_authority):
                raise InvestigationRefused(
                    "HUMAN_DECISION_REQUEST_TERMS_MISMATCH",
                    "a decision does not match its request category/owner/"
                    "required authority.")
            for finding_id in item.originating_finding_ids:
                if finding_id not in findings:
                    raise InvestigationRefused(
                        "HUMAN_DECISION_FINDING_MISSING",
                        "a decision names an unknown originating finding.")
            if item.challenge_id is not None and (
                    item.challenge_id not in challenges):
                raise InvestigationRefused(
                    "HUMAN_DECISION_CHALLENGE_MISSING",
                    "a decision names a challenge not in the ledger.")
            if item.contradiction_case_id is not None and (
                    item.contradiction_case_id not in cases):
                raise InvestigationRefused(
                    "HUMAN_DECISION_CASE_MISSING",
                    "a decision names a contradiction case not in the ledger.")
            if item.escalation_id is not None and (
                    item.escalation_id not in escalations):
                raise InvestigationRefused(
                    "HUMAN_DECISION_ESCALATION_MISSING",
                    "a decision names an escalation not in the model.")
            if item.supersedes_decision_id is not None:
                previous = decisions.get(item.supersedes_decision_id)
                if previous is None:
                    raise InvestigationRefused(
                        "HUMAN_DECISION_SUPERSESSION_BROKEN",
                        "a decision names an unknown superseded decision.")
                if previous.superseded_by_decision_id != item.decision_id:
                    raise InvestigationRefused(
                        "HUMAN_DECISION_SUPERSESSION_BROKEN",
                        "the superseded decision does not name the superseding "
                        "decision.")
            if item.superseded_by_decision_id is not None:
                following = decisions.get(item.superseded_by_decision_id)
                if following is None:
                    raise InvestigationRefused(
                        "HUMAN_DECISION_SUPERSESSION_BROKEN",
                        "a decision names an unknown superseding decision.")
                if following.supersedes_decision_id != item.decision_id:
                    raise InvestigationRefused(
                        "HUMAN_DECISION_SUPERSESSION_BROKEN",
                        "the superseding decision does not name this decision.")
        for request in self.decision_requests:
            if request.status == LIFECYCLE_RECORDED:
                decision = decisions.get(request.decision_id or "")
                if decision is None:
                    raise InvestigationRefused(
                        "HUMAN_DECISION_REQUEST_RESOLUTION_MISSING",
                        "a recorded request names no recorded decision.")
                if decision.request_id != request.request_id or (
                        decision.lifecycle_status != LIFECYCLE_RECORDED):
                    raise InvestigationRefused(
                        "HUMAN_DECISION_REQUEST_RESOLUTION_MISMATCH",
                        "a recorded request does not name its recorded "
                        "decision.")
            elif request.status == LIFECYCLE_SUPERSEDED:
                if request.decision_id is not None and (
                        request.decision_id not in decisions):
                    raise InvestigationRefused(
                        "HUMAN_DECISION_REQUEST_RESOLUTION_MISSING",
                        "a superseded request names an unknown decision.")

    def _validate_audit_events(self) -> None:
        if len({item.event_id for item in self.decision_audit_events}) != len(
                self.decision_audit_events):
            raise InvestigationRefused(
                "HUMAN_DECISION_AUDIT_DUPLICATE",
                "the ledger contains a duplicate decision audit event.")
        for event in self.decision_audit_events:
            if event.project_id != self.project_id:
                raise InvestigationRefused(
                    "HUMAN_DECISION_AUDIT_PROJECT_MISMATCH",
                    "a decision audit event belongs to another project.")
            if event.kind not in DECISION_AUDIT_EVENT_KINDS:
                raise InvestigationRefused(
                    "HUMAN_DECISION_AUDIT_KIND_INVALID",
                    f"{event.kind!r} is not a Slice 2 decision event kind.")
            if event.project_revision > self.revision:
                raise InvestigationRefused(
                    "HUMAN_DECISION_AUDIT_FUTURE_REVISION",
                    "a decision audit event revision is ahead of the model.")
            if event.sequence < 0:
                raise InvestigationRefused(
                    "HUMAN_DECISION_AUDIT_INVALID",
                    "an audit event sequence must be non-negative.")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": "steelspec-g1.6.4-human-decision-state-1",
            "project_id": self.project_id,
            "revision": self.revision,
            "ledger": self.ledger.as_mapping(),
            "decision_requests": [
                item.as_mapping() for item in self.decision_requests],
            "human_decisions": [
                item.as_mapping() for item in self.human_decisions],
            "decision_audit_events": [
                item.as_mapping() for item in self.decision_audit_events],
        }

    @classmethod
    def from_ledger(
        cls, ledger: InvestigationDecisionState,
    ) -> "InvestigationHumanDecisionState":
        """Start a human-decision ledger over an existing Slice 1 ledger."""
        if not isinstance(ledger, InvestigationDecisionState):
            raise InvestigationRefused(
                "HUMAN_DECISION_LEDGER_INVALID",
                "ledger must be an InvestigationDecisionState.")
        return cls(ledger=ledger)

    @classmethod
    def from_model(cls, model: ProjectModel) -> "InvestigationHumanDecisionState":
        """Start a human-decision ledger over a project model."""
        if not isinstance(model, ProjectModel):
            raise InvestigationRefused(
                "MODEL_INVALID", "model must be a ProjectModel.")
        return cls(ledger=InvestigationDecisionState.from_model(model))
