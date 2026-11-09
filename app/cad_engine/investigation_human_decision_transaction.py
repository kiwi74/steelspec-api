"""G1.6.4 Slice 2 — atomic human-decision transaction.

This transaction validates a complete Slice 2 batch, re-runs ``DecisionPolicy``
for every new decision record, and applies only the decision-layer status
changes that an authoritative decision is entitled to make:

* an authoritative fabricator-owned decision can resolve a matching
  fabricator-owned challenge (``OPEN -> UPHELD`` with the decision reference);
* an authoritative fabricator-owned decision can decide a matching
  ``ESCALATION_FABRICATOR_DECISION`` escalation;
* no decision can resolve an engineering-approval requirement, a design
  contradiction or a design fact;
* no decision changes a ``Finding``, a ``ProjectField``, evidence promotion,
  merge or supersession semantics.

The complete batch is validated before any new ledger is constructed, so a late
failure leaves the input state untouched.  The transaction never creates an
``InvestigationRequest`` and never calls the G1.6.3 coordinator; it produces a
pure reinvestigation plan for later Slice 3 consumption.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.a006_source_registry import (
    DEFAULT_SOURCE_REGISTRY,
    SourceRegistry,
)
from app.cad_engine.evidence_promotion import MANUFACTURING_FIELDS
from app.cad_engine.human_decision import (
    AUTHORITY_AUTHORITATIVE,
    FABRICATOR_DECISION,
    LIFECYCLE_OPEN,
    LIFECYCLE_RECORDED,
    LIFECYCLE_REFERRED,
    LIFECYCLE_REJECTED,
    LIFECYCLE_SUPERSEDED,
    DecisionReinvestigationPlan,
    DecisionRequestRecord,
    DecisionRequestTransition,
    HumanDecision,
    ProjectRoleVerificationPort,
    build_decision_request_record,
    plan_reinvestigation,
    record_decision,
    validate_decision_request_references,
)
from app.cad_engine.investigation_challenge import (
    CHALLENGE_OPEN,
    CHALLENGE_UPHELD,
    ChallengeTransition,
)
from app.cad_engine.investigation_contradiction import (
    CASE_RESOLVED_BY_DECISION,
    ContradictionTransition,
)
from app.cad_engine.investigation_contracts import (
    ESCALATION_DECIDED,
    ESCALATION_FABRICATOR_DECISION,
    ESCALATION_OPEN,
    EVENT_DECISION,
    EVENT_SUPERSESSION,
    Escalation,
    InvestigationBudget,
    InvestigationEvent,
    InvestigationRefused,
)
from app.cad_engine.investigation_decision_state import (
    InvestigationDecisionState,
)
from app.cad_engine.investigation_decision_transaction import (
    apply_decision_round,
)
from app.cad_engine.investigation_human_decision_state import (
    InvestigationHumanDecisionState,
)

__all__ = [
    "HumanDecisionTransactionResult",
    "apply_human_decision_round",
]


def _plain(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {
            str(key): _plain(item)
            for key, item in sorted(
                value.items(), key=lambda pair: str(pair[0]))}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


def _event(
    *,
    project_id: str,
    revision: int,
    sequence: int,
    kind: str,
    actor: str,
    payload: Mapping[str, Any],
    causation_ids: Sequence[str] = (),
) -> InvestigationEvent:
    return InvestigationEvent(
        project_id=project_id,
        project_revision=revision,
        sequence=sequence,
        kind=kind,
        actor=actor,
        causation_ids=tuple(sorted(set(causation_ids))),
        payload=_plain(payload))


def _decision_equivalent(left: HumanDecision, right: HumanDecision) -> bool:
    """Compare two decisions, ignoring only the assigned audit event id."""
    return (
        dataclasses.replace(left, audit_event_id=None)
        == dataclasses.replace(right, audit_event_id=None))


def _advance_ledger(
    ledger: InvestigationDecisionState,
) -> InvestigationDecisionState:
    """Advance the revision by one without adding a project-model event."""
    new_model = dataclasses.replace(
        ledger.model, revision=ledger.model.revision + 1)
    return InvestigationDecisionState(
        project_id=ledger.project_id,
        model=new_model,
        challenges=ledger.challenges,
        contradiction_cases=ledger.contradiction_cases,
        escalation_references=ledger.escalation_references,
        audit_events=ledger.audit_events)


@dataclasses.dataclass(frozen=True)
class HumanDecisionTransactionResult:
    """The immutable result of one human-decision round."""

    state: InvestigationHumanDecisionState
    applied_request_ids: tuple[str, ...] = ()
    applied_decision_ids: tuple[str, ...] = ()
    applied_challenge_ids: tuple[str, ...] = ()
    applied_case_ids: tuple[str, ...] = ()
    applied_escalation_ids: tuple[str, ...] = ()
    new_event_ids: tuple[str, ...] = ()
    reinvestigation_plans: tuple[DecisionReinvestigationPlan, ...] = ()
    revision_advanced: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.state, InvestigationHumanDecisionState):
            raise InvestigationRefused(
                "HUMAN_DECISION_RESULT_INVALID",
                "state must be an InvestigationHumanDecisionState.")
        for name in (
                "applied_request_ids", "applied_decision_ids",
                "applied_challenge_ids", "applied_case_ids",
                "applied_escalation_ids", "new_event_ids",
                "reinvestigation_plans"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        if not isinstance(self.revision_advanced, bool):
            raise InvestigationRefused(
                "HUMAN_DECISION_RESULT_INVALID",
                "revision_advanced must be a bool.")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "revision": self.state.revision,
            "revision_advanced": self.revision_advanced,
            "applied_request_ids": list(self.applied_request_ids),
            "applied_decision_ids": list(self.applied_decision_ids),
            "applied_challenge_ids": list(self.applied_challenge_ids),
            "applied_case_ids": list(self.applied_case_ids),
            "applied_escalation_ids": list(self.applied_escalation_ids),
            "new_event_ids": list(self.new_event_ids),
            "reinvestigation_plans": [
                item.as_mapping() for item in self.reinvestigation_plans],
            "state": self.state.as_mapping(),
        }


def _check_request_record(
    record: DecisionRequestRecord,
    state: InvestigationHumanDecisionState,
) -> None:
    if not isinstance(record, DecisionRequestRecord):
        raise InvestigationRefused(
            "HUMAN_DECISION_REQUEST_INVALID",
            "every request must be a DecisionRequestRecord.")
    if record.request.project_id != state.project_id:
        raise InvestigationRefused(
            "HUMAN_DECISION_PROJECT_MISMATCH",
            "a decision request belongs to another project.")
    fresh = build_decision_request_record(record.request)
    if fresh != record:
        raise InvestigationRefused(
            "DECISION_REQUEST_NOT_POLICY_VERIFIED",
            "the request record does not match the existing ownership/"
            "lifecycle classification; a forged or stale request cannot enter "
            "the ledger.")
    validate_decision_request_references(
        record.request,
        model=state.ledger.model,
        ledger=state.ledger)


def _check_decision_reference(
    reference: str | None,
    decisions_by_id: Mapping[str, HumanDecision],
) -> HumanDecision | None:
    if reference is None:
        return None
    return decisions_by_id.get(reference)


def apply_human_decision_round(
    state: InvestigationHumanDecisionState,
    *,
    requests: Sequence[DecisionRequestRecord] = (),
    decisions: Sequence[HumanDecision] = (),
    request_transitions: Sequence[DecisionRequestTransition] = (),
    challenge_transitions: Sequence[ChallengeTransition] = (),
    case_transitions: Sequence[ContradictionTransition] = (),
    escalations: Sequence[Escalation] = (),
    role_verifier: ProjectRoleVerificationPort | None = None,
    source_registry: SourceRegistry | None = None,
    budget: InvestigationBudget | None = None,
) -> HumanDecisionTransactionResult:
    """Validate and apply one complete Slice 2 human-decision round."""
    if not isinstance(state, InvestigationHumanDecisionState):
        raise InvestigationRefused(
            "HUMAN_DECISION_STATE_INVALID",
            "state must be an InvestigationHumanDecisionState.")
    effective_registry = (
        source_registry if source_registry is not None
        else DEFAULT_SOURCE_REGISTRY)
    request_items = tuple(requests)
    decision_items = tuple(decisions)
    request_transition_items = tuple(request_transitions)
    challenge_transition_items = list(challenge_transitions)
    case_transition_items = list(case_transitions)
    escalation_items = list(escalations)
    model = state.ledger.model

    requests_by_id: dict[str, DecisionRequestRecord] = {
        item.request_id: item for item in state.decision_requests}
    decisions_by_id: dict[str, HumanDecision] = {
        item.decision_id: item for item in state.human_decisions}
    new_request_ids: set[str] = set()
    new_decision_ids: list[str] = []
    supersession_pairs: list[tuple[str, str]] = []

    # ---------------------------------------------------------------- requests
    for record in request_items:
        if not isinstance(record, DecisionRequestRecord):
            raise InvestigationRefused(
                "HUMAN_DECISION_REQUEST_INVALID",
                "every request must be a DecisionRequestRecord.")
        if record.request.project_id != state.project_id:
            raise InvestigationRefused(
                "HUMAN_DECISION_PROJECT_MISMATCH",
                "a decision request belongs to another project.")
        existing = requests_by_id.get(record.request_id)
        if existing is not None:
            if existing != record:
                raise InvestigationRefused(
                    "DECISION_REQUEST_ID_CONFLICT",
                    "a different request already uses this id.")
            continue
        _check_request_record(record, state)
        if record.created_revision != state.revision:
            code = (
                "STALE_DECISION_REQUEST"
                if record.created_revision < state.revision
                else "FUTURE_DECISION_REQUEST")
            raise InvestigationRefused(
                code,
                f"request revision {record.created_revision} is not the model "
                f"revision {state.revision}.")
        requests_by_id[record.request_id] = record
        new_request_ids.add(record.request_id)

    # ----------------------------------------------------- request transitions
    for transition in request_transition_items:
        if not isinstance(transition, DecisionRequestTransition):
            raise InvestigationRefused(
                "DECISION_REQUEST_TRANSITION_INVALID",
                "every request transition must be a "
                "DecisionRequestTransition.")
        if transition.project_revision != state.revision:
            raise InvestigationRefused(
                "STALE_DECISION_REQUEST_TRANSITION",
                "the request transition revision is not the model revision.")
        record = requests_by_id.get(transition.request_id)
        if record is None:
            raise InvestigationRefused(
                "UNKNOWN_DECISION_REQUEST",
                "the request transition names an unknown request.")
        if transition.from_status != record.status:
            raise InvestigationRefused(
                "DECISION_REQUEST_TRANSITION_MISMATCH",
                f"request is {record.status}, not {transition.from_status}.")
        updated = record.transition(transition)
        requests_by_id[updated.request_id] = updated

    # --------------------------------------------------------------- decisions
    for decision in decision_items:
        if not isinstance(decision, HumanDecision):
            raise InvestigationRefused(
                "HUMAN_DECISION_RECORD_INVALID",
                "every decision must be a HumanDecision.")
        existing = decisions_by_id.get(decision.decision_id)
        if existing is not None:
            if _decision_equivalent(existing, decision):
                continue
            raise InvestigationRefused(
                "HUMAN_DECISION_ID_CONFLICT",
                "a different decision already uses this id.")
        if decision.project_id != state.project_id:
            raise InvestigationRefused(
                "HUMAN_DECISION_PROJECT_MISMATCH",
                "a decision belongs to another project.")
        if decision.project_revision > state.revision:
            raise InvestigationRefused(
                "FUTURE_DECISION",
                "a decision revision is ahead of the model.")
        request = requests_by_id.get(decision.request_id)
        if request is None:
            raise InvestigationRefused(
                "UNKNOWN_DECISION_REQUEST",
                "a decision names a request not in the ledger.")
        rebuilt = record_decision(
            request.request,
            actor=decision.actor,
            response_kind=decision.response_kind,
            model=model,
            ledger=state.ledger,
            response_value=decision.response_value,
            rationale=decision.rationale,
            evidence_refs=decision.evidence_refs,
            source_provenance=decision.source_provenance,
            project_revision=decision.project_revision,
            existing_requests=tuple(requests_by_id.values()),
            existing_decisions=tuple(decisions_by_id.values()),
            decided_at=decision.decided_at,
            role_verifier=role_verifier,
            source_registry=effective_registry,
            formal_approval_reference=decision.formal_approval_reference,
            supersedes_decision_id=decision.supersedes_decision_id)
        if not _decision_equivalent(rebuilt, decision):
            raise InvestigationRefused(
                "DECISION_NOT_POLICY_VERIFIED",
                "the decision record does not match a fresh policy evaluation; "
                "a forged, stale or unauthorised decision cannot enter the "
                "ledger.")
        rebuilt = dataclasses.replace(rebuilt, audit_event_id=None)
        if decision.supersedes_decision_id is not None:
            previous = decisions_by_id.get(decision.supersedes_decision_id)
            if previous is None:
                raise InvestigationRefused(
                    "UNKNOWN_SUPERSEDED_DECISION",
                    "the decision to supersede is not in the ledger.")
            if previous.lifecycle_status != LIFECYCLE_RECORDED:
                raise InvestigationRefused(
                    "DECISION_SUPERSESSION_INVALID",
                    "only a recorded decision can be superseded.")
            if previous.entity_id != decision.entity_id \
                    or previous.field != decision.field:
                raise InvestigationRefused(
                    "DECISION_SUPERSESSION_SCOPE_MISMATCH",
                    "a superseding decision must target the same entity/field.")
            replaced = dataclasses.replace(
                previous,
                superseded_by_decision_id=rebuilt.decision_id)
            decisions_by_id[replaced.decision_id] = replaced
            previous_request = requests_by_id.get(previous.request_id)
            if previous_request is not None and (
                    previous_request.status != LIFECYCLE_SUPERSEDED):
                transition = DecisionRequestTransition(
                    request_id=previous_request.request_id,
                    from_status=previous_request.status,
                    to_status=LIFECYCLE_SUPERSEDED,
                    project_revision=state.revision,
                    reason=(
                        f"superseded by decision {rebuilt.decision_id}"),
                    superseded_by_request_id=decision.request_id)
                previous_request = previous_request.transition(transition)
                requests_by_id[previous_request.request_id] = previous_request
            supersession_pairs.append(
                (previous.decision_id, rebuilt.decision_id))
        decisions_by_id[rebuilt.decision_id] = rebuilt
        new_decision_ids.append(rebuilt.decision_id)

    # ------------------------------------------- request resolution transitions
    for decision_id in new_decision_ids:
        decision = decisions_by_id[decision_id]
        if decision.lifecycle_status not in (
                LIFECYCLE_RECORDED, LIFECYCLE_REFERRED):
            continue
        request = requests_by_id.get(decision.request_id)
        if request is None:
            raise InvestigationRefused(
                "UNKNOWN_DECISION_REQUEST",
                "a recorded decision names no request.")
        if request.status == decision.lifecycle_status:
            if request.decision_id not in (None, decision.decision_id):
                raise InvestigationRefused(
                    "DECISION_REQUEST_STATE_CONFLICT",
                    "the request already names a different decision.")
            if decision.lifecycle_status == LIFECYCLE_RECORDED and (
                    request.decision_id != decision.decision_id):
                transition = DecisionRequestTransition(
                    request_id=request.request_id,
                    from_status=request.status,
                    to_status=LIFECYCLE_RECORDED,
                    project_revision=state.revision,
                    reason=decision.evaluation_statement,
                    decision_id=decision.decision_id)
                request = request.transition(transition)
                requests_by_id[request.request_id] = request
            continue
        if request.status == LIFECYCLE_SUPERSEDED:
            raise InvestigationRefused(
                "DECISION_REQUEST_SUPERSEDED",
                "a superseded request cannot be resolved.")
        if request.status == LIFECYCLE_REJECTED:
            raise InvestigationRefused(
                "DECISION_REQUEST_REJECTED",
                "a rejected request cannot be resolved by this decision.")
        transition = DecisionRequestTransition(
            request_id=request.request_id,
            from_status=request.status,
            to_status=decision.lifecycle_status,
            project_revision=state.revision,
            reason=decision.evaluation_statement,
            decision_id=decision.decision_id)
        request = request.transition(transition)
        requests_by_id[request.request_id] = request

    # ------------------------------------- decision-driven Slice 1 resolutions
    supplied_challenges = {
        item.challenge_id: item for item in challenge_transition_items}
    supplied_cases = {
        item.case_id: item for item in case_transition_items}
    supplied_escalations = {
        item.escalation_id: item for item in escalation_items}
    generated_challenge_ids: list[str] = []
    generated_case_ids: list[str] = []
    generated_escalation_ids: list[str] = []

    for decision_id in new_decision_ids:
        decision = decisions_by_id[decision_id]
        if decision.challenge_id is not None:
            challenge = state.ledger.challenge_by_id(decision.challenge_id)
            if challenge is None:
                raise InvestigationRefused(
                    "UNKNOWN_CHALLENGE",
                    "a decision names a challenge not in the ledger.")
            if decision.authority_status == AUTHORITY_AUTHORITATIVE:
                if challenge.status != CHALLENGE_OPEN:
                    raise InvestigationRefused(
                        "DECISION_CHALLENGE_NOT_OPEN",
                        "an authoritative decision can resolve only an open "
                        "challenge.")
                if decision.field not in MANUFACTURING_FIELDS:
                    raise InvestigationRefused(
                        "DECISION_SCOPE_MISMATCH",
                        "an authoritative fabricator decision cannot resolve a "
                        "challenge on a non-manufacturing field.")
                if decision.challenge_id not in supplied_challenges:
                    transition = ChallengeTransition(
                        challenge_id=challenge.challenge_id,
                        from_status=CHALLENGE_OPEN,
                        to_status=CHALLENGE_UPHELD,
                        project_revision=state.revision,
                        reason=(
                            "resolved by authoritative fabricator decision "
                            f"{decision.decision_id}"),
                        resolution_reference=decision.decision_id)
                    challenge_transition_items.append(transition)
                    supplied_challenges[challenge.challenge_id] = transition
                    generated_challenge_ids.append(challenge.challenge_id)
            elif decision.challenge_id in supplied_challenges:
                raise InvestigationRefused(
                    "CHALLENGE_DECISION_NOT_AUTHORITATIVE",
                    "a non-authoritative decision cannot resolve a challenge.")
        if decision.escalation_id is not None:
            escalation = next(
                (item for item in model.escalations
                 if item.escalation_id == decision.escalation_id), None)
            if escalation is None:
                raise InvestigationRefused(
                    "UNKNOWN_ESCALATION",
                    "a decision names an escalation not in the model.")
            if decision.authority_status == AUTHORITY_AUTHORITATIVE:
                if escalation.kind != ESCALATION_FABRICATOR_DECISION:
                    raise InvestigationRefused(
                        "DECISION_ESCALATION_NOT_FABRICATOR",
                        "only a fabricator-decision escalation can be decided "
                        "by an authoritative fabricator decision.")
                if escalation.status != ESCALATION_OPEN:
                    raise InvestigationRefused(
                        "DECISION_ESCALATION_NOT_OPEN",
                        "only an open escalation can be decided.")
                if decision.entity_id not in escalation.affected_entities or (
                        decision.field not in escalation.affected_fields):
                    raise InvestigationRefused(
                        "ESCALATION_SCOPE_MISMATCH",
                        "the escalation does not name the decision entity/"
                        "field.")
                if decision.escalation_id not in supplied_escalations:
                    updated = dataclasses.replace(
                        escalation,
                        status=ESCALATION_DECIDED,
                        decision_reference=decision.decision_id)
                    escalation_items.append(updated)
                    supplied_escalations[escalation.escalation_id] = updated
                    generated_escalation_ids.append(escalation.escalation_id)
            elif decision.escalation_id in supplied_escalations:
                raise InvestigationRefused(
                    "ESCALATION_DECISION_NOT_AUTHORITATIVE",
                    "a non-authoritative decision cannot decide an escalation.")

    # -------------------------------------------------- explicit Slice 1 checks
    for transition in case_transition_items:
        if not isinstance(transition, ContradictionTransition):
            raise InvestigationRefused(
                "DECISION_CASE_TRANSITION_INVALID",
                "every case transition must be a ContradictionTransition.")
        if transition.to_status != CASE_RESOLVED_BY_DECISION:
            continue
        case = state.ledger.case_by_id(transition.case_id)
        if case is None:
            raise InvestigationRefused(
                "UNKNOWN_CASE",
                "the case transition names an unknown case.")
        decision = _check_decision_reference(
            transition.decision_reference, decisions_by_id)
        if decision is None:
            raise InvestigationRefused(
                "CASE_DECISION_MISSING",
                "a decision resolution needs a decision in the ledger.")
        if (not decision.authoritative
                or decision.required_authority != case.required_authority
                or decision.entity_id != case.entity_id
                or decision.field != case.field):
            raise InvestigationRefused(
                "CASE_DECISION_NOT_AUTHORITATIVE",
                "a decision cannot resolve a contradiction case unless its "
                "authority matches the case's required authority.")

    for transition in supplied_challenges.values():
        if not isinstance(transition, ChallengeTransition):
            raise InvestigationRefused(
                "DECISION_CHALLENGE_TRANSITION_INVALID",
                "every challenge transition must be a ChallengeTransition.")
        decision = _check_decision_reference(
            transition.resolution_reference, decisions_by_id)
        if decision is not None and not decision.authoritative:
            raise InvestigationRefused(
                "CHALLENGE_DECISION_NOT_AUTHORITATIVE",
                "a non-authoritative decision cannot resolve a challenge.")

    for escalation in supplied_escalations.values():
        if not isinstance(escalation, Escalation):
            raise InvestigationRefused(
                "DECISION_ESCALATION_INVALID",
                "every escalation must be an Escalation.")
        if escalation.status != ESCALATION_DECIDED:
            continue
        decision = _check_decision_reference(
            escalation.decision_reference, decisions_by_id)
        if decision is None:
            raise InvestigationRefused(
                "ESCALATION_DECISION_MISSING",
                "a decided escalation needs a decision in the ledger.")
        if (not decision.authoritative
                or decision.category != FABRICATOR_DECISION
                or escalation.kind != ESCALATION_FABRICATOR_DECISION):
            raise InvestigationRefused(
                "ESCALATION_DECISION_NOT_AUTHORITATIVE",
                "an escalation can be decided only by an authoritative "
                "fabricator decision on a fabricator-decision escalation.")

    # ------------------------------------------------------------ apply Slice 1
    if challenge_transition_items or case_transition_items or escalation_items:
        slice1 = apply_decision_round(
            state.ledger,
            challenge_transitions=tuple(challenge_transition_items),
            case_transitions=tuple(case_transition_items),
            escalations=tuple(escalation_items),
            budget=budget,
            source_registry=effective_registry)
        new_ledger = slice1.state
        slice1_challenges = slice1.applied_challenge_ids
        slice1_cases = slice1.applied_case_ids
        slice1_escalations = slice1.applied_escalation_ids
    elif new_request_ids or new_decision_ids or request_transition_items:
        new_ledger = _advance_ledger(state.ledger)
        slice1_challenges = ()
        slice1_cases = ()
        slice1_escalations = ()
    else:
        return HumanDecisionTransactionResult(state=state)

    # --------------------------------------------------------- decision events
    revision = new_ledger.model.revision
    base_sequence = len(new_ledger.model.events)
    events: list[InvestigationEvent] = []
    event_by_decision: dict[str, InvestigationEvent] = {}

    def add_event(
        kind: str,
        actor: str,
        payload: Mapping[str, Any],
        causation_ids: Sequence[str],
    ) -> InvestigationEvent:
        event = _event(
            project_id=state.project_id,
            revision=revision,
            sequence=base_sequence + len(events),
            kind=kind,
            actor=actor,
            payload=payload,
            causation_ids=causation_ids)
        events.append(event)
        return event

    for request_id in sorted(new_request_ids):
        record = requests_by_id[request_id]
        add_event(
            EVENT_DECISION,
            "COORD",
            {
                "event": "DECISION_REQUEST_RECORDED",
                "request_id": record.request_id,
                "entity_id": record.request.entity_id,
                "field": record.request.field,
                "category": record.request.category,
                "owner": record.request.owner,
                "status": record.status,
                "project_revision": revision,
            },
            (record.request_id,))
    for decision_id in new_decision_ids:
        decision = decisions_by_id[decision_id]
        event = add_event(
            EVENT_DECISION,
            decision.actor.identity,
            {
                "event": "HUMAN_DECISION_RECORDED",
                "decision_id": decision.decision_id,
                "request_id": decision.request_id,
                "entity_id": decision.entity_id,
                "field": decision.field,
                "category": decision.category,
                "owner": decision.owner,
                "authority_status": decision.authority_status,
                "lifecycle_status": decision.lifecycle_status,
                "response_kind": decision.response_kind,
                "approval_status": decision.approval_status,
                "fabrication_permission_granted": (
                    decision.fabrication_permission_granted),
                "refusal_code": decision.refusal_code,
                "project_revision": revision,
            },
            (decision.decision_id, decision.request_id))
        event_by_decision[decision.decision_id] = event
    for previous_id, superseding_id in supersession_pairs:
        add_event(
            EVENT_SUPERSESSION,
            "COORD",
            {
                "event": "DECISION_SUPERSEDED",
                "decision_id": previous_id,
                "superseded_by_decision_id": superseding_id,
                "project_revision": revision,
            },
            (previous_id, superseding_id))

    final_decisions = dict(decisions_by_id)
    for decision_id, event in event_by_decision.items():
        final_decisions[decision_id] = dataclasses.replace(
            final_decisions[decision_id], audit_event_id=event.event_id)

    new_state = InvestigationHumanDecisionState(
        ledger=new_ledger,
        decision_requests=tuple(requests_by_id.values()),
        human_decisions=tuple(final_decisions.values()),
        decision_audit_events=(
            tuple(state.decision_audit_events) + tuple(events)))

    plans = tuple(
        plan
        for plan in (
            plan_reinvestigation(final_decisions[decision_id])
            for decision_id in new_decision_ids)
        if plan is not None)
    return HumanDecisionTransactionResult(
        state=new_state,
        applied_request_ids=tuple(sorted(new_request_ids)),
        applied_decision_ids=tuple(sorted(new_decision_ids)),
        applied_challenge_ids=tuple(sorted(
            set(slice1_challenges) | set(generated_challenge_ids))),
        applied_case_ids=tuple(sorted(slice1_cases)),
        applied_escalation_ids=tuple(sorted(
            set(slice1_escalations) | set(generated_escalation_ids))),
        new_event_ids=tuple(item.event_id for item in events),
        reinvestigation_plans=plans,
        revision_advanced=new_ledger.revision > state.revision)
