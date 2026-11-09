"""G1.6.4 Slice 1 — atomic challenge/contradiction/escalation transaction.

The G1.6.3 transaction applies findings and engine events.  The G1.6.1 model
stores contradictions and escalations but has no challenge/decision fields.
This module is the additive transaction that applies a complete Slice 1 batch
at exactly one new model revision:

* challenge records and challenge transitions;
* contradiction cases and contradiction transitions;
* escalations and escalation references;
* deterministic G1.6.4 audit events.

It never accepts or modifies a ``Finding``.  A challenge cannot change a
finding's evidence status, and a challenge/decision cannot supersede a
finding.  The model's findings, evidence inventory, contradictions and
unresolved set are carried through unchanged; only escalations and events are
updated.  The complete batch is validated before any new model or ledger is
constructed, so a failure leaves the input state untouched.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import Any

from app.cad_engine.a006_source_registry import (
    DEFAULT_SOURCE_REGISTRY,
    SourceRegistry,
)
from app.cad_engine.evidence_promotion import (
    AUTHORITY_ENGINEER_APPROVAL,
)
from app.cad_engine.field_evidence_status import DECIDED_STATUSES
from app.cad_engine.investigation_challenge import (
    CHALLENGE_ESCALATED,
    CHALLENGE_OPEN,
    CHALLENGE_REJECTED,
    CHALLENGE_SUPERSEDED,
    ChallengePolicy,
    ChallengeRecord,
    ChallengeTransition,
)
from app.cad_engine.investigation_contradiction import (
    CASE_ESCALATED,
    CASE_OPEN,
    CASE_RESOLVED_BY_EVIDENCE,
    CASE_SUPERSEDED,
    ContradictionCase,
    ContradictionTransition,
)
from app.cad_engine.investigation_contracts import (
    ESCALATION_DECIDED,
    ESCALATION_DESIGN_FACT,
    ESCALATION_ENGINEERING_APPROVAL,
    ESCALATION_FABRICATOR_DECISION,
    ESCALATION_SUPERSEDED,
    EVENT_CHALLENGE,
    EVENT_CONTRADICTION,
    EVENT_ESCALATION,
    EVENT_REVISION,
    EVENT_SUPERSESSION,
    FABRICATOR_AUTHORITY_CLASSES,
    Escalation,
    Finding,
    InvestigationBudget,
    InvestigationEvent,
    InvestigationRefused,
)
from app.cad_engine.investigation_decision_state import (
    AUDIT_EVENT_KINDS,
    EscalationReference,
    InvestigationDecisionState,
)
from app.cad_engine.project_structural_model import ProjectModel

__all__ = [
    "DecisionEvent",
    "DecisionTransactionResult",
    "apply_decision_round",
]

_CUSTOM_EVENT_KINDS = frozenset({
    EVENT_CHALLENGE,
    EVENT_CONTRADICTION,
    EVENT_ESCALATION,
    EVENT_SUPERSESSION,
    EVENT_REVISION,
})


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _plain(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {
            str(key): _plain(item)
            for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


def _freeze(value: Any) -> Any:
    if isinstance(value, Mapping):
        return MappingProxyType({
            str(key): _freeze(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    return value


@dataclasses.dataclass(frozen=True)
class DecisionEvent:
    """One additional G1.6.4 audit event for a decision round."""

    kind: str
    actor: str
    payload: Mapping[str, Any] = dataclasses.field(default_factory=dict)
    causation_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.kind not in _CUSTOM_EVENT_KINDS:
            raise InvestigationRefused(
                "DECISION_EVENT_KIND_INVALID",
                f"{self.kind!r} is not a Slice 1 decision event kind.")
        if not _text(self.actor):
            raise InvestigationRefused(
                "DECISION_EVENT_ACTOR_MISSING", "an event needs an actor.")
        if not isinstance(self.payload, Mapping):
            raise InvestigationRefused(
                "DECISION_EVENT_PAYLOAD_INVALID",
                "payload must be a mapping.")
        object.__setattr__(
            self, "causation_ids", tuple(self.causation_ids))
        for value in self.causation_ids:
            if not _text(value):
                raise InvestigationRefused(
                    "DECISION_EVENT_CAUSATION_INVALID",
                    "causation ids must be non-empty strings.")
        object.__setattr__(self, "payload", _freeze(self.payload))

    def as_mapping(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "actor": self.actor,
            "payload": _plain(self.payload),
            "causation_ids": list(self.causation_ids),
        }


@dataclasses.dataclass(frozen=True)
class DecisionTransactionResult:
    """The immutable result of one decision round transaction."""

    state: InvestigationDecisionState
    applied_challenge_ids: tuple[str, ...] = ()
    applied_case_ids: tuple[str, ...] = ()
    applied_escalation_ids: tuple[str, ...] = ()
    new_event_ids: tuple[str, ...] = ()
    revision_advanced: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.state, InvestigationDecisionState):
            raise InvestigationRefused(
                "DECISION_RESULT_INVALID",
                "state must be an InvestigationDecisionState.")
        for name in (
                "applied_challenge_ids", "applied_case_ids",
                "applied_escalation_ids", "new_event_ids"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        if not isinstance(self.revision_advanced, bool):
            raise InvestigationRefused(
                "DECISION_RESULT_INVALID",
                "revision_advanced must be a bool.")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "revision": self.state.model.revision,
            "revision_advanced": self.revision_advanced,
            "applied_challenge_ids": list(self.applied_challenge_ids),
            "applied_case_ids": list(self.applied_case_ids),
            "applied_escalation_ids": list(self.applied_escalation_ids),
            "new_event_ids": list(self.new_event_ids),
            "state": self.state.as_mapping(),
        }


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
        causation_ids=tuple(sorted(set(
            item for item in causation_ids if _text(item)))),
        payload=_plain(payload))


def _validate_resolution_findings(
    model: ProjectModel,
    case: ContradictionCase,
    resolution_finding_ids: Sequence[str],
) -> None:
    findings = {item.finding_id: item for item in model.findings}
    resolution = tuple(resolution_finding_ids)
    if not resolution:
        raise InvestigationRefused(
            "CASE_RESOLUTION_FINDINGS_REQUIRED",
            "an evidence resolution needs new finding ids.")
    if not any(item not in case.original_finding_ids for item in resolution):
        raise InvestigationRefused(
            "CASE_RESOLUTION_REQUIRES_NEW_FINDING",
            "an evidence resolution needs at least one new finding.")
    decided = False
    for finding_id in resolution:
        finding = findings.get(finding_id)
        if finding is None:
            raise InvestigationRefused(
                "CASE_RESOLUTION_FINDING_MISSING",
                f"resolution finding {finding_id!r} is not in the model.")
        if finding.superseded_by is not None:
            raise InvestigationRefused(
                "CASE_RESOLUTION_FINDING_SUPERSEDED",
                f"resolution finding {finding_id!r} is superseded.")
        for superseded_id in finding.supersedes:
            target = findings.get(superseded_id)
            if target is None:
                raise InvestigationRefused(
                    "CASE_RESOLUTION_SUPERSESSION_BROKEN",
                    f"resolution finding {finding_id!r} supersedes unknown "
                    f"{superseded_id!r}.")
            if (target.engine_id != finding.engine_id
                    or target.engine_version != finding.engine_version):
                raise InvestigationRefused(
                    "CROSS_ENGINE_SUPERSESSION_FORBIDDEN",
                    "a resolution finding may not supersede another engine's "
                    "finding.")
        if (finding.status in DECIDED_STATUSES
                and finding.value is not None and finding.evidence):
            decided = True
    if not decided:
        raise InvestigationRefused(
            "CASE_RESOLUTION_NOT_DECIDED",
            "an evidence resolution needs at least one decided, "
            "source-backed finding.")


def _validate_case_escalation(
    case: ContradictionCase,
    escalation: Escalation,
) -> None:
    if case.entity_id not in escalation.affected_entities:
        raise InvestigationRefused(
            "ESCALATION_SCOPE_MISMATCH",
            "the escalation does not name the case's entity.")
    if case.field not in escalation.affected_fields:
        raise InvestigationRefused(
            "ESCALATION_SCOPE_MISMATCH",
            "the escalation does not name the case's field.")
    if case.required_authority == AUTHORITY_ENGINEER_APPROVAL:
        expected = ESCALATION_ENGINEERING_APPROVAL
    elif case.required_authority in FABRICATOR_AUTHORITY_CLASSES:
        expected = ESCALATION_FABRICATOR_DECISION
    else:
        expected = ESCALATION_DESIGN_FACT
    if escalation.kind != expected:
        raise InvestigationRefused(
            "ESCALATION_KIND_MISMATCH",
            f"case authority {case.required_authority!r} needs a "
            f"{expected!r} escalation, not {escalation.kind!r}.")


def _escalation_references(
    escalations: Sequence[Escalation],
    cases: Sequence[ContradictionCase],
    challenges: Sequence[ChallengeRecord],
) -> tuple[EscalationReference, ...]:
    references: list[EscalationReference] = []
    for escalation in escalations:
        linked_cases = sorted(
            item.case_id for item in cases
            if item.escalation_id == escalation.escalation_id)
        case_id = linked_cases[0] if linked_cases else None
        challenge_id = None
        if case_id is not None:
            case = next(item for item in cases if item.case_id == case_id)
            if case.challenge_ids:
                challenge_id = sorted(case.challenge_ids)[0]
        if challenge_id is None:
            linked_challenges = sorted(
                item.challenge_id for item in challenges
                if item.escalation_id == escalation.escalation_id)
            if linked_challenges:
                challenge_id = linked_challenges[0]
        references.append(EscalationReference(
            escalation_id=escalation.escalation_id,
            status=escalation.status,
            required_authority=escalation.required_authority,
            project_revision=escalation.project_revision,
            case_id=case_id,
            challenge_id=challenge_id))
    return tuple(sorted(references, key=lambda item: item.escalation_id))


def apply_decision_round(
    state: InvestigationDecisionState,
    *,
    challenges: Sequence[ChallengeRecord] = (),
    challenge_transitions: Sequence[ChallengeTransition] = (),
    cases: Sequence[ContradictionCase] = (),
    case_transitions: Sequence[ContradictionTransition] = (),
    escalations: Sequence[Escalation] = (),
    events: Sequence[DecisionEvent] = (),
    budget: InvestigationBudget | None = None,
    source_registry: SourceRegistry | None = None,
) -> DecisionTransactionResult:
    """Validate and apply one complete Slice 1 decision round."""
    if not isinstance(state, InvestigationDecisionState):
        raise InvestigationRefused(
            "DECISION_STATE_INVALID",
            "state must be an InvestigationDecisionState.")
    effective_budget = (
        budget if budget is not None else InvestigationBudget())
    effective_registry = (
        source_registry if source_registry is not None
        else DEFAULT_SOURCE_REGISTRY)
    challenge_items = tuple(challenges)
    challenge_transition_items = tuple(challenge_transitions)
    case_items = tuple(cases)
    case_transition_items = tuple(case_transitions)
    escalation_items = tuple(escalations)
    event_items = tuple(events)

    challenges_by_id = {
        item.challenge_id: item for item in state.challenges}
    cases_by_id = {
        item.case_id: item for item in state.contradiction_cases}
    escalations_by_id = {
        item.escalation_id: item for item in state.model.escalations}
    model_findings = {
        item.finding_id: item for item in state.model.findings}
    model_contradictions = {
        item.contradiction_id: item for item in state.model.contradictions}
    generated: list[tuple[str, str, Mapping[str, Any], tuple[str, ...]]] = []
    applied_challenges: set[str] = set()
    applied_cases: set[str] = set()
    applied_escalations: set[str] = set()
    new_revision = state.model.revision + 1

    # -------------------------------------------------------------- challenges
    for record in challenge_items:
        if not isinstance(record, ChallengeRecord):
            raise InvestigationRefused(
                "DECISION_CHALLENGE_INVALID",
                "every challenge must be a ChallengeRecord.")
        if record.request.project_id != state.project_id:
            raise InvestigationRefused(
                "DECISION_PROJECT_MISMATCH",
                "a challenge belongs to another project.")
        if record.created_revision != state.model.revision:
            code = (
                "STALE_CHALLENGE"
                if record.created_revision < state.model.revision
                else "FUTURE_CHALLENGE")
            raise InvestigationRefused(
                code,
                f"challenge revision {record.created_revision} is not the "
                f"model revision {state.model.revision}.")
        existing = challenges_by_id.get(record.challenge_id)
        if existing is not None:
            if existing != record:
                raise InvestigationRefused(
                    "CHALLENGE_ID_CONFLICT",
                    "a different challenge already uses this id; use a "
                    "transition to change its status.")
            continue
        if record.status not in (CHALLENGE_OPEN, CHALLENGE_REJECTED):
            raise InvestigationRefused(
                "CHALLENGE_STATUS_INVALID",
                "a new challenge must be OPEN or REJECTED.")
        target = model_findings.get(record.request.target_finding_id)
        if record.status == CHALLENGE_OPEN and target is None:
            raise InvestigationRefused(
                "UNKNOWN_FINDING",
                "an accepted challenge names an unknown target finding.")
        if target is not None:
            if record.target_entity_id != target.entity_id \
                    or record.target_field != target.field:
                raise InvestigationRefused(
                    "TARGET_SCOPE_MISMATCH",
                    "the challenge target does not match the finding.")
            if record.status == CHALLENGE_OPEN and (
                    target.superseded_by is not None):
                raise InvestigationRefused(
                    "TARGET_SUPERSEDED",
                    "an accepted challenge cannot target a superseded finding.")
        if record.request.parent_challenge_id is not None:
            parent = challenges_by_id.get(
                record.request.parent_challenge_id)
            if parent is None:
                raise InvestigationRefused(
                    "UNKNOWN_PARENT_CHALLENGE",
                    "the parent challenge is not in the ledger.")
            if record.depth != parent.depth + 1:
                raise InvestigationRefused(
                    "CHALLENGE_DEPTH_INVALID",
                    "the challenge depth does not follow its parent.")
            if parent.status == CHALLENGE_SUPERSEDED:
                raise InvestigationRefused(
                    "PARENT_CHALLENGE_SUPERSEDED",
                    "the parent challenge is superseded.")
        elif record.depth != 1:
            raise InvestigationRefused(
                "CHALLENGE_DEPTH_INVALID",
                "a root challenge must have depth 1.")
        # A directly constructed record must match a fresh policy evaluation.
        # This closes the bypass where a forged accepted decision could enter
        # the ledger without evidence, calculation, applicability, identity or
        # authority checks, duplicate detection or challenge budgets.  The
        # existing challenges include any new records already accepted earlier
        # in this batch, so duplicate/depth/budget checks apply across the
        # batch as well.
        check = ChallengePolicy().evaluate(
            record.request,
            model=state.model,
            existing_challenges=tuple(challenges_by_id.values()),
            budget=effective_budget,
            source_registry=effective_registry)
        expected_status = (
            CHALLENGE_OPEN if check.accepted else CHALLENGE_REJECTED)
        if (
                record.request.project_revision != state.model.revision
                or record.decision != check
                or record.status != expected_status
                or record.depth != check.depth
                or record.target_entity_id != check.target_entity_id
                or record.target_field != check.target_field
                or record.target_revision != check.target_revision):
            raise InvestigationRefused(
                "CHALLENGE_NOT_POLICY_VERIFIED",
                "the challenge record does not match a fresh policy "
                "evaluation; a forged or stale challenge cannot enter the "
                "ledger.")
        if record.supersedes_challenge_id is not None:
            old = challenges_by_id.get(record.supersedes_challenge_id)
            if old is None:
                raise InvestigationRefused(
                    "UNKNOWN_SUPERSEDED_CHALLENGE",
                    "the challenge to supersede is not in the ledger.")
            if old.status == CHALLENGE_SUPERSEDED:
                raise InvestigationRefused(
                    "CHALLENGE_ALREADY_SUPERSEDED",
                    "the challenge to supersede is already superseded.")
            if old.target_entity_id != record.target_entity_id \
                    or old.target_field != record.target_field:
                raise InvestigationRefused(
                    "CHALLENGE_SUPERSESSION_SCOPE_MISMATCH",
                    "a superseding challenge must target the same entity/field.")
            supersession = ChallengeTransition(
                challenge_id=old.challenge_id,
                from_status=old.status,
                to_status=CHALLENGE_SUPERSEDED,
                project_revision=state.model.revision,
                reason=f"superseded by challenge {record.challenge_id}",
                superseded_by_challenge_id=record.challenge_id)
            old = old.transition(supersession)
            challenges_by_id[old.challenge_id] = old
            generated.append((
                EVENT_SUPERSESSION,
                "COORD",
                {
                    "challenge_id": old.challenge_id,
                    "superseded_by_challenge_id": record.challenge_id,
                    "from_status": supersession.from_status,
                    "to_status": supersession.to_status,
                },
                (old.challenge_id, record.challenge_id)))
        challenges_by_id[record.challenge_id] = record
        applied_challenges.add(record.challenge_id)
        generated.append((
            EVENT_CHALLENGE,
            record.request.actor.label,
            {
                "challenge_id": record.challenge_id,
                "target_finding_id": record.request.target_finding_id,
                "target_entity_id": record.target_entity_id,
                "target_field": record.target_field,
                "basis": record.request.basis,
                "status": record.status,
                "accepted": record.status != CHALLENGE_REJECTED,
                "refusal_code": record.refusal_code,
                "depth": record.depth,
                "project_revision": state.model.revision,
            },
            (record.challenge_id,)))

    # ------------------------------------------------------------------- cases
    for case in case_items:
        if not isinstance(case, ContradictionCase):
            raise InvestigationRefused(
                "DECISION_CASE_INVALID",
                "every case must be a ContradictionCase.")
        if case.project_id != state.project_id:
            raise InvestigationRefused(
                "DECISION_PROJECT_MISMATCH",
                "a case belongs to another project.")
        if case.created_revision != state.model.revision:
            code = (
                "STALE_CASE"
                if case.created_revision < state.model.revision
                else "FUTURE_CASE")
            raise InvestigationRefused(
                code,
                f"case revision {case.created_revision} is not the model "
                f"revision {state.model.revision}.")
        existing = cases_by_id.get(case.case_id)
        if existing is not None:
            if existing != case:
                raise InvestigationRefused(
                    "CASE_ID_CONFLICT",
                    "a different case already uses this id; use a transition "
                    "to change its status.")
            continue
        if case.status != CASE_OPEN:
            raise InvestigationRefused(
                "CASE_STATUS_INVALID",
                "a new contradiction case must be OPEN.")
        if case.contradiction_id not in model_contradictions:
            raise InvestigationRefused(
                "CONTRADICTION_NOT_CURRENT",
                "a new case must reference a current model contradiction.")
        for finding_id in case.original_finding_ids:
            if finding_id not in model_findings:
                raise InvestigationRefused(
                    "CASE_FINDING_MISSING",
                    f"case finding {finding_id!r} is not in the model.")
        if case.supersedes_case_id is not None:
            old = cases_by_id.get(case.supersedes_case_id)
            if old is None:
                raise InvestigationRefused(
                    "UNKNOWN_SUPERSEDED_CASE",
                    "the case to supersede is not in the ledger.")
            if old.status == CASE_SUPERSEDED:
                raise InvestigationRefused(
                    "CASE_ALREADY_SUPERSEDED",
                    "the case to supersede is already superseded.")
            if old.contradiction_id != case.contradiction_id \
                    or old.original_finding_ids != case.original_finding_ids:
                raise InvestigationRefused(
                    "CASE_SUPERSESSION_SCOPE_MISMATCH",
                    "a superseding case must preserve the same contradiction "
                    "and original findings.")
            supersession = ContradictionTransition(
                case_id=old.case_id,
                from_status=old.status,
                to_status=CASE_SUPERSEDED,
                project_revision=state.model.revision,
                reason=f"superseded by case {case.case_id}",
                superseded_by_case_id=case.case_id)
            old = old.transition(supersession)
            cases_by_id[old.case_id] = old
            generated.append((
                EVENT_SUPERSESSION,
                "COORD",
                {
                    "case_id": old.case_id,
                    "superseded_by_case_id": case.case_id,
                    "from_status": supersession.from_status,
                    "to_status": supersession.to_status,
                },
                (old.case_id, case.case_id)))
        cases_by_id[case.case_id] = case
        applied_cases.add(case.case_id)
        generated.append((
            EVENT_CONTRADICTION,
            "COORD",
            {
                "case_id": case.case_id,
                "contradiction_id": case.contradiction_id,
                "entity_id": case.entity_id,
                "field": case.field,
                "cause": case.cause,
                "status": case.status,
                "original_finding_ids": list(case.original_finding_ids),
                "resolution_finding_ids": list(case.resolution_finding_ids),
                "decision_reference": case.decision_reference,
                "escalation_id": case.escalation_id,
                "project_revision": state.model.revision,
            },
            (case.case_id, case.contradiction_id)))

    # ------------------------------------------------------------- escalations
    for escalation in escalation_items:
        if not isinstance(escalation, Escalation):
            raise InvestigationRefused(
                "DECISION_ESCALATION_INVALID",
                "every escalation must be an Escalation.")
        if escalation.project_id != state.project_id:
            raise InvestigationRefused(
                "DECISION_PROJECT_MISMATCH",
                "an escalation belongs to another project.")
        if escalation.project_revision != state.model.revision:
            code = (
                "STALE_ESCALATION"
                if escalation.project_revision < state.model.revision
                else "FUTURE_ESCALATION")
            raise InvestigationRefused(
                code,
                f"escalation revision {escalation.project_revision} is not "
                f"the model revision {state.model.revision}.")
        if escalation.status == ESCALATION_DECIDED and not _text(
                escalation.decision_reference):
            raise InvestigationRefused(
                "ESCALATION_DECISION_REFERENCE_REQUIRED",
                "a decided escalation needs its decision reference.")
        for contradiction_id in escalation.contradiction_ids:
            if contradiction_id not in model_contradictions:
                raise InvestigationRefused(
                    "ESCALATION_CONTRADICTION_MISSING",
                    f"escalation names unknown contradiction "
                    f"{contradiction_id!r}.")
        existing = escalations_by_id.get(escalation.escalation_id)
        if existing is not None:
            immutable = (
                existing.kind, existing.affected_entities,
                existing.affected_fields, existing.contradiction_ids,
                existing.required_authority, existing.project_revision)
            candidate = (
                escalation.kind, escalation.affected_entities,
                escalation.affected_fields, escalation.contradiction_ids,
                escalation.required_authority, escalation.project_revision)
            if immutable != candidate:
                raise InvestigationRefused(
                    "ESCALATION_ID_CONFLICT",
                    "an escalation id names different immutable content.")
            if existing == escalation:
                continue
        escalations_by_id[escalation.escalation_id] = escalation
        applied_escalations.add(escalation.escalation_id)
        generated.append((
            EVENT_SUPERSESSION if escalation.status == ESCALATION_SUPERSEDED
            else EVENT_ESCALATION,
            "COORD",
            {
                "escalation_id": escalation.escalation_id,
                "kind": escalation.kind,
                "status": escalation.status,
                "required_authority": escalation.required_authority,
                "contradiction_ids": list(escalation.contradiction_ids),
                "decision_reference": escalation.decision_reference,
                "project_revision": state.model.revision,
            },
            (escalation.escalation_id,)))

    # --------------------------------------------------- challenge transitions
    for transition in challenge_transition_items:
        if not isinstance(transition, ChallengeTransition):
            raise InvestigationRefused(
                "DECISION_CHALLENGE_TRANSITION_INVALID",
                "every challenge transition must be a ChallengeTransition.")
        if transition.project_revision != state.model.revision:
            code = (
                "STALE_CHALLENGE_TRANSITION"
                if transition.project_revision < state.model.revision
                else "FUTURE_CHALLENGE_TRANSITION")
            raise InvestigationRefused(
                code,
                "the challenge transition revision is not the model revision.")
        record = challenges_by_id.get(transition.challenge_id)
        if record is None:
            raise InvestigationRefused(
                "UNKNOWN_CHALLENGE",
                "the challenge transition names an unknown challenge.")
        if transition.from_status != record.status:
            raise InvestigationRefused(
                "CHALLENGE_TRANSITION_MISMATCH",
                f"challenge is {record.status}, not "
                f"{transition.from_status}.")
        if transition.to_status == CHALLENGE_SUPERSEDED:
            if transition.superseded_by_challenge_id not in challenges_by_id:
                raise InvestigationRefused(
                    "UNKNOWN_SUPERSEDING_CHALLENGE",
                    "the superseding challenge is not in the ledger.")
        if transition.to_status == CHALLENGE_ESCALATED:
            if transition.escalation_id is not None and (
                    transition.escalation_id not in escalations_by_id):
                raise InvestigationRefused(
                    "UNKNOWN_ESCALATION",
                    "the challenge escalation is not in the model.")
            if transition.contradiction_case_id is not None and (
                    transition.contradiction_case_id not in cases_by_id):
                raise InvestigationRefused(
                    "UNKNOWN_CASE",
                    "the challenge case is not in the ledger.")
        updated = record.transition(transition)
        challenges_by_id[updated.challenge_id] = updated
        applied_challenges.add(updated.challenge_id)
        generated.append((
            EVENT_SUPERSESSION
            if transition.to_status == CHALLENGE_SUPERSEDED
            else EVENT_CHALLENGE,
            updated.request.actor.label,
            {
                "challenge_id": updated.challenge_id,
                "from_status": transition.from_status,
                "to_status": transition.to_status,
                "reason": transition.reason,
                "resolution_reference": transition.resolution_reference,
                "escalation_id": transition.escalation_id,
                "contradiction_case_id": transition.contradiction_case_id,
                "superseded_by_challenge_id": (
                    transition.superseded_by_challenge_id),
                "project_revision": state.model.revision,
            },
            (updated.challenge_id,)))

    # ------------------------------------------------------ case transitions
    for transition in case_transition_items:
        if not isinstance(transition, ContradictionTransition):
            raise InvestigationRefused(
                "DECISION_CASE_TRANSITION_INVALID",
                "every case transition must be a ContradictionTransition.")
        if transition.project_revision != state.model.revision:
            code = (
                "STALE_CASE_TRANSITION"
                if transition.project_revision < state.model.revision
                else "FUTURE_CASE_TRANSITION")
            raise InvestigationRefused(
                code,
                "the case transition revision is not the model revision.")
        case = cases_by_id.get(transition.case_id)
        if case is None:
            raise InvestigationRefused(
                "UNKNOWN_CASE",
                "the case transition names an unknown case.")
        if transition.from_status != case.status:
            raise InvestigationRefused(
                "CASE_TRANSITION_MISMATCH",
                f"case is {case.status}, not {transition.from_status}.")
        if transition.to_status == CASE_RESOLVED_BY_EVIDENCE:
            _validate_resolution_findings(
                state.model, case, transition.resolution_finding_ids)
        if transition.to_status == CASE_ESCALATED:
            escalation = escalations_by_id.get(transition.escalation_id)
            if escalation is None:
                raise InvestigationRefused(
                    "UNKNOWN_ESCALATION",
                    "the case escalation is not in the model.")
            _validate_case_escalation(case, escalation)
        if transition.to_status == CASE_SUPERSEDED:
            superseding = cases_by_id.get(
                transition.superseded_by_case_id)
            if superseding is None:
                raise InvestigationRefused(
                    "UNKNOWN_SUPERSEDING_CASE",
                    "the superseding case is not in the ledger.")
            if superseding.contradiction_id != case.contradiction_id \
                    or superseding.original_finding_ids != (
                        case.original_finding_ids):
                raise InvestigationRefused(
                    "CASE_SUPERSESSION_SCOPE_MISMATCH",
                    "a superseding case must preserve the same contradiction "
                    "and original findings.")
        if transition.challenge_id is not None and (
                transition.challenge_id not in challenges_by_id):
            raise InvestigationRefused(
                "UNKNOWN_CHALLENGE",
                "the case transition names an unknown challenge.")
        updated = case.transition(transition)
        cases_by_id[updated.case_id] = updated
        applied_cases.add(updated.case_id)
        generated.append((
            EVENT_SUPERSESSION
            if transition.to_status == CASE_SUPERSEDED
            else EVENT_CONTRADICTION,
            "COORD",
            {
                "case_id": updated.case_id,
                "contradiction_id": updated.contradiction_id,
                "from_status": transition.from_status,
                "to_status": transition.to_status,
                "reason": transition.reason,
                "resolution_finding_ids": list(
                    transition.resolution_finding_ids),
                "decision_reference": transition.decision_reference,
                "escalation_id": transition.escalation_id,
                "superseded_by_case_id": transition.superseded_by_case_id,
                "challenge_id": transition.challenge_id,
                "project_revision": state.model.revision,
            },
            (updated.case_id, updated.contradiction_id)))

    # ------------------------------------------------------------ custom events
    for event in event_items:
        if not isinstance(event, DecisionEvent):
            raise InvestigationRefused(
                "DECISION_EVENT_INVALID",
                "every custom event must be a DecisionEvent.")
        generated.append((
            event.kind, event.actor, event.payload, event.causation_ids))

    if not generated:
        return DecisionTransactionResult(state=state, revision_advanced=False)

    new_events = tuple(
        _event(
            project_id=state.project_id,
            revision=new_revision,
            sequence=len(state.model.events) + index,
            kind=kind,
            actor=actor,
            payload=payload,
            causation_ids=causation_ids)
        for index, (kind, actor, payload, causation_ids) in enumerate(
            generated))
    new_escalations = tuple(sorted(
        escalations_by_id.values(),
        key=lambda item: item.escalation_id))
    new_model = ProjectModel(
        project_id=state.project_id,
        revision=new_revision,
        entities=state.model.entities,
        evidence_inventory=state.model.evidence_inventory,
        findings=state.model.findings,
        events=tuple(state.model.events) + new_events,
        contradictions=state.model.contradictions,
        escalations=new_escalations,
        unresolved=state.model.unresolved)
    new_challenges = tuple(sorted(
        challenges_by_id.values(), key=lambda item: item.challenge_id))
    new_cases = tuple(sorted(
        cases_by_id.values(), key=lambda item: item.case_id))
    references = _escalation_references(
        new_escalations, new_cases, new_challenges)
    audit_events = tuple(sorted(
        tuple(state.audit_events) + new_events,
        key=lambda item: item.sequence))
    new_state = InvestigationDecisionState(
        project_id=state.project_id,
        model=new_model,
        challenges=new_challenges,
        contradiction_cases=new_cases,
        escalation_references=references,
        audit_events=audit_events)
    return DecisionTransactionResult(
        state=new_state,
        applied_challenge_ids=tuple(sorted(applied_challenges)),
        applied_case_ids=tuple(sorted(applied_cases)),
        applied_escalation_ids=tuple(sorted(applied_escalations)),
        new_event_ids=tuple(item.event_id for item in new_events),
        revision_advanced=True)
