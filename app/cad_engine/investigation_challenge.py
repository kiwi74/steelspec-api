"""G1.6.4 Slice 1 — additive investigation challenge records and policy.

This module is purely additive.  It preserves the G1.6.1 ``Challenge``
contract and adds the actor, request, record, policy and transition records
needed to decide whether a challenge is legitimate.

A challenge is a *request for investigation or correction*, never a finding
change.  It cannot alter a finding's evidence status, supersede a finding, or
select a winner.  The transaction in ``investigation_decision_transaction``
records challenges in the ledger and the model event history; it never touches
``ProjectModel.findings``.

The policy is deliberately strict:

* EVIDENCE requires admitted evidence that the target finding did not examine,
  and a stated relevance;
* CALCULATION requires a counter-calculation with inputs or an identifiable
  calculation defect;
* APPLICABILITY requires an explicit source/scope basis, not a section match,
  proximity or repeated appearance;
* IDENTITY requires explicit identity evidence, not a section match, proximity
  or repeated appearance;
* AUTHORITY requires a legitimate human authority basis (engineer/designer);
* STALE requires an actual revision gap;
* a bare engine disagreement is not a challenge;
* duplicate, cyclic, unknown and superseded-target challenges are refused;
* challenge depth and attempt counts respect the existing investigation budget.

No I/O, database, network, CAD, fabrication or approval path exists here.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.a006_source_registry import (
    DEFAULT_SOURCE_REGISTRY,
    SourceRegistry,
)
from app.cad_engine.evidence_promotion import (
    AUTHORITY_DESIGNER_CLARIFICATION,
    AUTHORITY_ENGINEER_APPROVAL,
    AUTHORITY_ENGINEER_CONFIRMATION,
)
from app.cad_engine.investigation_contracts import (
    AUTHORITY_CLASSES,
    CHALLENGE_APPLICABILITY,
    CHALLENGE_AUTHORITY,
    CHALLENGE_BASES,
    CHALLENGE_CALCULATION,
    CHALLENGE_ESCALATED,
    CHALLENGE_EVIDENCE,
    CHALLENGE_IDENTITY,
    CHALLENGE_OPEN,
    CHALLENGE_REJECTED,
    CHALLENGE_STALE,
    CHALLENGE_STATUSES,
    CHALLENGE_UPHELD,
    Challenge,
    EvidenceAddress,
    InvestigationBudget,
    InvestigationRefused,
    canonical_json,
    identity,
)
from app.cad_engine.project_structural_model import ProjectModel

__all__ = [
    "ACTOR_ENGINE",
    "ACTOR_HUMAN",
    "ACTOR_TYPES",
    "HUMAN_ROLES",
    "HUMAN_IDENTITY_STATUSES",
    "HUMAN_CHALLENGE_AUTHORITY_BASES",
    "CHALLENGE_WITHDRAWN",
    "CHALLENGE_SUPERSEDED",
    "CHALLENGE_RECORD_STATUSES",
    "CHALLENGE_ACCEPTED",
    "CHALLENGE_TRANSITION_STATUSES",
    "ChallengeActor",
    "ChallengeRequest",
    "ChallengeDecision",
    "ChallengeRecord",
    "ChallengeTransition",
    "ChallengePolicy",
    "build_challenge_record",
    "evaluate_challenge",
]

ACTOR_ENGINE = "ENGINE"
ACTOR_HUMAN = "HUMAN"
ACTOR_TYPES = (ACTOR_ENGINE, ACTOR_HUMAN)

HUMAN_ROLES = ("FABRICATOR", "ENGINEER", "DESIGNER", "PROJECT_OWNER")
HUMAN_IDENTITY_STATUSES = (
    "AUTHENTICATED_WORKSPACE_MEMBER",
    "LOCAL_OWNER",
    "UNVERIFIED_EXTERNAL_RESPONDENT",
    "NOT_RECORDED",
)

#: A human authority challenge is about an engineering/design finding.  A
#: fabricator authority cannot challenge the authority of a design finding, and
#: a bare project-owner identity is not engineering authority.
HUMAN_CHALLENGE_AUTHORITY_BASES = frozenset({
    AUTHORITY_ENGINEER_CONFIRMATION,
    AUTHORITY_DESIGNER_CLARIFICATION,
    AUTHORITY_ENGINEER_APPROVAL,
})

CHALLENGE_WITHDRAWN = "WITHDRAWN"
CHALLENGE_SUPERSEDED = "SUPERSEDED"
CHALLENGE_RECORD_STATUSES = tuple(dict.fromkeys((
    *CHALLENGE_STATUSES, CHALLENGE_WITHDRAWN, CHALLENGE_SUPERSEDED)))
CHALLENGE_TRANSITION_STATUSES = CHALLENGE_RECORD_STATUSES

CHALLENGE_ACCEPTED = "CHALLENGE_ACCEPTED"

_ALLOWED_TRANSITIONS: Mapping[str, frozenset[str]] = {
    CHALLENGE_OPEN: frozenset({
        CHALLENGE_UPHELD, CHALLENGE_REJECTED, CHALLENGE_ESCALATED,
        CHALLENGE_WITHDRAWN, CHALLENGE_SUPERSEDED}),
    CHALLENGE_UPHELD: frozenset({CHALLENGE_SUPERSEDED}),
    CHALLENGE_REJECTED: frozenset({CHALLENGE_SUPERSEDED}),
    CHALLENGE_ESCALATED: frozenset({
        CHALLENGE_UPHELD, CHALLENGE_REJECTED, CHALLENGE_WITHDRAWN,
        CHALLENGE_SUPERSEDED}),
    CHALLENGE_WITHDRAWN: frozenset({CHALLENGE_SUPERSEDED}),
    CHALLENGE_SUPERSEDED: frozenset(),
}

_OBSERVATION_TOKENS = (
    "section match", "section-only", "section only", "proximity",
    "graphical proximity", "repeated appearance", "repetition",
    "repeatedly appears",
)
_SOURCE_SCOPE_TOKENS = (
    "source", "detail", "sheet", "drawing", "drawing number", "page",
    "callout", "scope", "schedule", "annotation", "label", "printed",
)
_IDENTITY_EXPLICIT_TOKENS = (
    "printed", "mark", "label", "callout", "detail", "drawing", "page",
    "annotation", "schedule", "source",
)


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _contains_any(value: str, tokens: Sequence[str]) -> bool:
    lower = value.casefold()
    return any(token in lower for token in tokens)


@dataclasses.dataclass(frozen=True)
class ChallengeActor:
    """Who is challenging: an engine or an authorised human actor."""

    actor_type: str
    engine_id: str | None = None
    engine_version: str | None = None
    human_identity: str | None = None
    human_role: str | None = None
    identity_status: str | None = None
    authority_basis: str | None = None

    def __post_init__(self) -> None:
        if self.actor_type not in ACTOR_TYPES:
            raise InvestigationRefused(
                "CHALLENGE_ACTOR_INVALID",
                f"actor_type must be one of {list(ACTOR_TYPES)}.")
        if self.actor_type == ACTOR_ENGINE:
            if not _text(self.engine_id) or not _text(self.engine_version):
                raise InvestigationRefused(
                    "CHALLENGE_ENGINE_INCOMPLETE",
                    "an engine actor needs engine_id and engine_version.")
        else:
            if not _text(self.human_identity):
                raise InvestigationRefused(
                    "CHALLENGE_HUMAN_IDENTITY_REQUIRED",
                    "a human actor needs an identity.")
            if self.human_role not in HUMAN_ROLES:
                raise InvestigationRefused(
                    "CHALLENGE_HUMAN_ROLE_INVALID",
                    f"human_role must be one of {list(HUMAN_ROLES)}.")
            if self.identity_status not in HUMAN_IDENTITY_STATUSES:
                raise InvestigationRefused(
                    "CHALLENGE_IDENTITY_STATUS_INVALID",
                    f"identity_status must be one of "
                    f"{list(HUMAN_IDENTITY_STATUSES)}.")
            if self.authority_basis is not None and (
                    self.authority_basis not in AUTHORITY_CLASSES):
                raise InvestigationRefused(
                    "CHALLENGE_AUTHORITY_BASIS_INVALID",
                    f"unknown authority basis {self.authority_basis!r}.")

    @property
    def fingerprint(self) -> str:
        if self.actor_type == ACTOR_ENGINE:
            return f"ENGINE:{self.engine_id}:{self.engine_version}"
        return ":".join((
            "HUMAN", str(self.human_role), str(self.human_identity),
            str(self.identity_status), str(self.authority_basis or "")))

    @property
    def label(self) -> str:
        if self.actor_type == ACTOR_ENGINE:
            return str(self.engine_id)
        return str(self.human_identity)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "actor_type": self.actor_type,
            "engine_id": self.engine_id,
            "engine_version": self.engine_version,
            "human_identity": self.human_identity,
            "human_role": self.human_role,
            "identity_status": self.identity_status,
            "authority_basis": self.authority_basis,
            "fingerprint": self.fingerprint,
        }


@dataclasses.dataclass(frozen=True)
class ChallengeRequest:
    """One proposed challenge.  It is not a record and has no effect by itself."""

    project_id: str
    project_revision: int
    target_finding_id: str
    basis: str
    statement: str
    actor: ChallengeActor
    target_entity_id: str | None = None
    target_field: str | None = None
    evidence: tuple[EvidenceAddress, ...] = ()
    evidence_relevance: str | None = None
    calculation: str | None = None
    calculation_inputs: tuple[Any, ...] = ()
    calculation_defect: str | None = None
    applicability_basis: str | None = None
    identity_basis: str | None = None
    identity_evidence: tuple[EvidenceAddress, ...] = ()
    authority_reference: str | None = None
    challenger_value: Any = None
    requested_reinvestigation: bool = True
    parent_challenge_id: str | None = None
    supersedes_challenge_id: str | None = None
    challenge_id: str = ""

    def __post_init__(self) -> None:
        for name in ("evidence", "calculation_inputs", "identity_evidence"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        for name in ("project_id", "target_finding_id", "statement"):
            if not _text(getattr(self, name)):
                raise InvestigationRefused(
                    "CHALLENGE_REQUEST_INCOMPLETE", f"{name} is required.")
        if not isinstance(self.actor, ChallengeActor):
            raise InvestigationRefused(
                "CHALLENGE_ACTOR_INVALID",
                "actor must be a ChallengeActor.")
        if self.basis not in CHALLENGE_BASES:
            raise InvestigationRefused(
                "CHALLENGE_BASIS_INVALID",
                f"unknown challenge basis {self.basis!r}.")
        if not isinstance(self.project_revision, int) or isinstance(
                self.project_revision, bool) or self.project_revision < 0:
            raise InvestigationRefused(
                "CHALLENGE_REVISION_INVALID",
                "project_revision must be a non-negative integer.")
        for name in (
                "target_entity_id", "target_field", "parent_challenge_id",
                "supersedes_challenge_id"):
            value = getattr(self, name)
            if value is not None and not _text(value):
                raise InvestigationRefused(
                    "CHALLENGE_REQUEST_INCOMPLETE",
                    f"{name} must be non-empty when supplied.")
        if not isinstance(self.requested_reinvestigation, bool):
            raise InvestigationRefused(
                "CHALLENGE_REQUEST_INVALID",
                "requested_reinvestigation must be a bool.")
        for address in (*self.evidence, *self.identity_evidence):
            if not isinstance(address, EvidenceAddress):
                raise InvestigationRefused(
                    "CHALLENGE_EVIDENCE_INVALID",
                    "every challenge evidence item must be an EvidenceAddress.")
        if not self.challenge_id:
            object.__setattr__(self, "challenge_id", identity(
                "CH",
                self.project_id,
                self.target_finding_id,
                self.target_entity_id or "",
                self.target_field or "",
                self.basis,
                self.actor.fingerprint,
                self.project_revision,
                self.statement,
                tuple(item.address_id for item in self.evidence),
                tuple(item.address_id for item in self.identity_evidence),
                self.calculation or "",
                self.calculation_defect or "",
                self.applicability_basis or "",
                self.identity_basis or "",
                self.authority_reference or "",
                self.parent_challenge_id or "",
                self.supersedes_challenge_id or "",
                canonical_json(self.challenger_value),
            ))

    @property
    def dedupe_key(self) -> tuple[str, ...]:
        """The deterministic work identity used to refuse repeated challenges.

        The project revision and the human-readable statement are deliberately
        excluded: a repeated challenge at a new revision, or with reworded
        prose but the same basis and evidence, is still the same work.
        """
        return (
            self.project_id,
            self.target_finding_id,
            self.basis,
            self.actor.fingerprint,
            ",".join(sorted(item.address_id for item in self.evidence)),
            ",".join(sorted(item.address_id for item in self.identity_evidence)),
            self.calculation or "",
            self.calculation_defect or "",
            self.applicability_basis or "",
            self.identity_basis or "",
            self.authority_reference or "",
            canonical_json(self.challenger_value),
        )

    def as_mapping(self) -> dict[str, Any]:
        return {
            "challenge_id": self.challenge_id,
            "project_id": self.project_id,
            "project_revision": self.project_revision,
            "target_finding_id": self.target_finding_id,
            "target_entity_id": self.target_entity_id,
            "target_field": self.target_field,
            "basis": self.basis,
            "statement": self.statement,
            "actor": self.actor.as_mapping(),
            "evidence": [item.as_mapping() for item in self.evidence],
            "evidence_relevance": self.evidence_relevance,
            "calculation": self.calculation,
            "calculation_inputs": list(self.calculation_inputs),
            "calculation_defect": self.calculation_defect,
            "applicability_basis": self.applicability_basis,
            "identity_basis": self.identity_basis,
            "identity_evidence": [
                item.as_mapping() for item in self.identity_evidence],
            "authority_reference": self.authority_reference,
            "challenger_value": self.challenger_value,
            "requested_reinvestigation": self.requested_reinvestigation,
            "parent_challenge_id": self.parent_challenge_id,
            "supersedes_challenge_id": self.supersedes_challenge_id,
            "dedupe_key": list(self.dedupe_key),
        }


@dataclasses.dataclass(frozen=True)
class ChallengeDecision:
    """The policy's deterministic verdict on one challenge request."""

    accepted: bool
    code: str
    statement: str
    challenge_id: str
    depth: int
    dedupe_key: tuple[str, ...]
    target_entity_id: str | None = None
    target_field: str | None = None
    target_revision: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.accepted, bool):
            raise InvestigationRefused(
                "CHALLENGE_DECISION_INVALID", "accepted must be a bool.")
        if not _text(self.code) or not _text(self.statement):
            raise InvestigationRefused(
                "CHALLENGE_DECISION_INVALID", "code and statement are required.")
        if not _text(self.challenge_id):
            raise InvestigationRefused(
                "CHALLENGE_DECISION_INVALID", "challenge_id is required.")
        if not isinstance(self.depth, int) or isinstance(self.depth, bool) \
                or self.depth < 0:
            raise InvestigationRefused(
                "CHALLENGE_DECISION_INVALID",
                "depth must be a non-negative integer.")
        object.__setattr__(self, "dedupe_key", tuple(self.dedupe_key))
        if self.target_revision is not None and (
                not isinstance(self.target_revision, int)
                or isinstance(self.target_revision, bool)
                or self.target_revision < 0):
            raise InvestigationRefused(
                "CHALLENGE_DECISION_INVALID",
                "target_revision must be a non-negative integer or None.")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "accepted": self.accepted,
            "code": self.code,
            "statement": self.statement,
            "challenge_id": self.challenge_id,
            "depth": self.depth,
            "dedupe_key": list(self.dedupe_key),
            "target_entity_id": self.target_entity_id,
            "target_field": self.target_field,
            "target_revision": self.target_revision,
        }


@dataclasses.dataclass(frozen=True)
class ChallengeTransition:
    """One immutable challenge status transition."""

    challenge_id: str
    from_status: str
    to_status: str
    project_revision: int
    reason: str
    superseded_by_challenge_id: str | None = None
    escalation_id: str | None = None
    contradiction_case_id: str | None = None
    resolution_reference: str | None = None

    def __post_init__(self) -> None:
        for name in ("challenge_id", "from_status", "to_status", "reason"):
            if not _text(getattr(self, name)):
                raise InvestigationRefused(
                    "CHALLENGE_TRANSITION_INCOMPLETE",
                    f"{name} is required.")
        if not isinstance(self.project_revision, int) or isinstance(
                self.project_revision, bool) or self.project_revision < 0:
            raise InvestigationRefused(
                "CHALLENGE_TRANSITION_INVALID",
                "project_revision must be a non-negative integer.")
        if self.from_status not in CHALLENGE_RECORD_STATUSES \
                or self.to_status not in CHALLENGE_RECORD_STATUSES:
            raise InvestigationRefused(
                "CHALLENGE_TRANSITION_INVALID", "unknown challenge status.")
        if self.to_status not in _ALLOWED_TRANSITIONS.get(
                self.from_status, frozenset()):
            raise InvestigationRefused(
                "CHALLENGE_TRANSITION_REFUSED",
                f"{self.from_status} -> {self.to_status} is not an allowed "
                "challenge transition.")
        for name in (
                "superseded_by_challenge_id", "escalation_id",
                "contradiction_case_id", "resolution_reference"):
            value = getattr(self, name)
            if value is not None and not _text(value):
                raise InvestigationRefused(
                    "CHALLENGE_TRANSITION_INCOMPLETE",
                    f"{name} must be non-empty when supplied.")
        if self.to_status == CHALLENGE_UPHELD and not _text(
                self.resolution_reference):
            raise InvestigationRefused(
                "CHALLENGE_UPHELD_WITHOUT_RESOLUTION",
                "an upheld challenge needs its resolution reference.")
        if self.to_status == CHALLENGE_SUPERSEDED and not _text(
                self.superseded_by_challenge_id):
            raise InvestigationRefused(
                "CHALLENGE_SUPERSESSION_WITHOUT_TARGET",
                "a superseded challenge needs its superseding challenge id.")
        if self.to_status == CHALLENGE_ESCALATED and not (
                _text(self.escalation_id) or _text(self.contradiction_case_id)):
            raise InvestigationRefused(
                "CHALLENGE_ESCALATION_WITHOUT_REFERENCE",
                "an escalated challenge needs an escalation or case reference.")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "challenge_id": self.challenge_id,
            "from_status": self.from_status,
            "to_status": self.to_status,
            "project_revision": self.project_revision,
            "reason": self.reason,
            "superseded_by_challenge_id": self.superseded_by_challenge_id,
            "escalation_id": self.escalation_id,
            "contradiction_case_id": self.contradiction_case_id,
            "resolution_reference": self.resolution_reference,
        }


@dataclasses.dataclass(frozen=True)
class ChallengeRecord:
    """The immutable ledger record of an accepted or refused challenge."""

    request: ChallengeRequest
    decision: ChallengeDecision
    status: str
    depth: int
    target_entity_id: str | None
    target_field: str | None
    target_revision: int | None
    refusal_code: str | None = None
    refusal_statement: str | None = None
    contradiction_case_id: str | None = None
    escalation_id: str | None = None
    resolution_reference: str | None = None
    supersedes_challenge_id: str | None = None
    superseded_by_challenge_id: str | None = None
    history: tuple[ChallengeTransition, ...] = ()
    created_revision: int = 0
    updated_revision: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(self, "history", tuple(self.history))
        if not isinstance(self.request, ChallengeRequest):
            raise InvestigationRefused(
                "CHALLENGE_RECORD_INVALID", "request must be a ChallengeRequest.")
        if not isinstance(self.decision, ChallengeDecision):
            raise InvestigationRefused(
                "CHALLENGE_RECORD_INVALID",
                "decision must be a ChallengeDecision.")
        if self.request.challenge_id != self.decision.challenge_id:
            raise InvestigationRefused(
                "CHALLENGE_RECORD_INVALID",
                "the request and decision challenge ids differ.")
        if self.status not in CHALLENGE_RECORD_STATUSES:
            raise InvestigationRefused(
                "CHALLENGE_RECORD_INVALID",
                f"unknown challenge status {self.status!r}.")
        if not isinstance(self.depth, int) or isinstance(self.depth, bool) \
                or self.depth < 0:
            raise InvestigationRefused(
                "CHALLENGE_RECORD_INVALID",
                "depth must be a non-negative integer.")
        if self.status == CHALLENGE_OPEN and self.depth < 1:
            raise InvestigationRefused(
                "CHALLENGE_RECORD_INVALID", "an open challenge needs depth >= 1.")
        if self.status == CHALLENGE_REJECTED:
            if not _text(self.refusal_code) or not _text(self.refusal_statement):
                raise InvestigationRefused(
                    "CHALLENGE_RECORD_INVALID",
                    "a rejected challenge needs its refusal code and statement.")
        if self.status == CHALLENGE_OPEN and (
                self.refusal_code is not None or self.refusal_statement is not None):
            raise InvestigationRefused(
                "CHALLENGE_RECORD_INVALID",
                "an open challenge cannot carry a refusal.")
        for name in ("created_revision", "updated_revision"):
            value = getattr(self, name)
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise InvestigationRefused(
                    "CHALLENGE_RECORD_INVALID",
                    f"{name} must be a non-negative integer.")
        if self.updated_revision < self.created_revision:
            raise InvestigationRefused(
                "CHALLENGE_RECORD_INVALID",
                "updated_revision cannot be before created_revision.")
        for name in (
                "target_entity_id", "target_field", "contradiction_case_id",
                "escalation_id", "resolution_reference",
                "supersedes_challenge_id", "superseded_by_challenge_id"):
            value = getattr(self, name)
            if value is not None and not _text(value):
                raise InvestigationRefused(
                    "CHALLENGE_RECORD_INVALID",
                    f"{name} must be non-empty when supplied.")
        if self.target_revision is not None and (
                not isinstance(self.target_revision, int)
                or isinstance(self.target_revision, bool)
                or self.target_revision < 0):
            raise InvestigationRefused(
                "CHALLENGE_RECORD_INVALID",
                "target_revision must be a non-negative integer or None.")
        if self.status == CHALLENGE_OPEN and self.target_entity_id is None:
            raise InvestigationRefused(
                "CHALLENGE_RECORD_INVALID",
                "an open challenge needs its target entity.")
        if self.supersedes_challenge_id == self.challenge_id:
            raise InvestigationRefused(
                "CHALLENGE_RECORD_INVALID", "a challenge cannot supersede itself.")
        if self.superseded_by_challenge_id == self.challenge_id:
            raise InvestigationRefused(
                "CHALLENGE_RECORD_INVALID",
                "a challenge cannot be superseded by itself.")
        if self.status == CHALLENGE_SUPERSEDED and not _text(
                self.superseded_by_challenge_id):
            raise InvestigationRefused(
                "CHALLENGE_RECORD_INVALID",
                "a superseded challenge needs its superseding challenge id.")
        if self.superseded_by_challenge_id is not None and (
                self.status != CHALLENGE_SUPERSEDED):
            raise InvestigationRefused(
                "CHALLENGE_RECORD_INVALID",
                "only a superseded challenge carries superseded_by_challenge_id.")
        self._validate_history()

    @property
    def challenge_id(self) -> str:
        return self.request.challenge_id

    @property
    def dedupe_key(self) -> tuple[str, ...]:
        return self.decision.dedupe_key

    def _validate_history(self) -> None:
        initial = CHALLENGE_OPEN if self.decision.accepted else CHALLENGE_REJECTED
        if not self.history:
            if self.status != initial:
                raise InvestigationRefused(
                    "CHALLENGE_HISTORY_INVALID",
                    "a challenge without history must carry its initial status.")
            return
        previous = initial
        for transition in self.history:
            if not isinstance(transition, ChallengeTransition):
                raise InvestigationRefused(
                    "CHALLENGE_HISTORY_INVALID",
                    "every history item must be a ChallengeTransition.")
            if transition.challenge_id != self.challenge_id:
                raise InvestigationRefused(
                    "CHALLENGE_HISTORY_INVALID",
                    "a history transition belongs to another challenge.")
            if transition.from_status != previous:
                raise InvestigationRefused(
                    "CHALLENGE_HISTORY_INVALID",
                    "challenge history statuses are not contiguous.")
            previous = transition.to_status
        if previous != self.status:
            raise InvestigationRefused(
                "CHALLENGE_HISTORY_INVALID",
                "the last challenge transition does not match the record status.")
        if self.history[-1].project_revision != self.updated_revision:
            raise InvestigationRefused(
                "CHALLENGE_HISTORY_INVALID",
                "the last transition revision is not updated_revision.")

    @property
    def core_challenge(self) -> Challenge | None:
        """The G1.6.1 contract view for engine-originated challenges.

        Human challenges and additive statuses outside the G1.6.1 vocabulary do
        not pretend to be the engine contract.  The G1.6.1 ``Challenge`` type is
        never modified.
        """
        if self.request.actor.actor_type != ACTOR_ENGINE:
            return None
        if self.status not in CHALLENGE_STATUSES:
            return None
        return Challenge(
            project_id=self.request.project_id,
            target_finding_id=self.request.target_finding_id,
            challenger_engine_id=str(self.request.actor.engine_id),
            challenger_engine_version=str(self.request.actor.engine_version),
            project_revision=self.request.project_revision,
            basis=self.request.basis,
            statement=self.request.statement,
            evidence=self.request.evidence,
            requested_reinvestigation=self.request.requested_reinvestigation,
            status=self.status,
            contradiction_id=None,
            challenge_id=self.challenge_id)

    def transition(self, transition: ChallengeTransition) -> "ChallengeRecord":
        if not isinstance(transition, ChallengeTransition):
            raise InvestigationRefused(
                "CHALLENGE_TRANSITION_INVALID",
                "transition must be a ChallengeTransition.")
        if transition.challenge_id != self.challenge_id:
            raise InvestigationRefused(
                "CHALLENGE_TRANSITION_INVALID",
                "the transition belongs to another challenge.")
        if transition.from_status != self.status:
            raise InvestigationRefused(
                "CHALLENGE_TRANSITION_MISMATCH",
                f"challenge is {self.status}, not {transition.from_status}.")
        return dataclasses.replace(
            self,
            status=transition.to_status,
            history=self.history + (transition,),
            updated_revision=transition.project_revision,
            refusal_code=(
                "CHALLENGE_REJECTED"
                if transition.to_status == CHALLENGE_REJECTED
                else self.refusal_code),
            refusal_statement=(
                transition.reason
                if transition.to_status == CHALLENGE_REJECTED
                else self.refusal_statement),
            contradiction_case_id=(
                transition.contradiction_case_id
                if transition.contradiction_case_id is not None
                else self.contradiction_case_id),
            escalation_id=(
                transition.escalation_id
                if transition.escalation_id is not None
                else self.escalation_id),
            resolution_reference=(
                transition.resolution_reference
                if transition.resolution_reference is not None
                else self.resolution_reference),
            superseded_by_challenge_id=(
                transition.superseded_by_challenge_id
                if transition.superseded_by_challenge_id is not None
                else self.superseded_by_challenge_id),
        )

    def as_mapping(self) -> dict[str, Any]:
        core = self.core_challenge
        return {
            "challenge_id": self.challenge_id,
            "request": self.request.as_mapping(),
            "decision": self.decision.as_mapping(),
            "status": self.status,
            "depth": self.depth,
            "target_entity_id": self.target_entity_id,
            "target_field": self.target_field,
            "target_revision": self.target_revision,
            "refusal_code": self.refusal_code,
            "refusal_statement": self.refusal_statement,
            "contradiction_case_id": self.contradiction_case_id,
            "escalation_id": self.escalation_id,
            "resolution_reference": self.resolution_reference,
            "supersedes_challenge_id": self.supersedes_challenge_id,
            "superseded_by_challenge_id": self.superseded_by_challenge_id,
            "history": [item.as_mapping() for item in self.history],
            "created_revision": self.created_revision,
            "updated_revision": self.updated_revision,
            "core_challenge": core.as_mapping() if core is not None else None,
        }


class ChallengePolicy:
    """The deterministic legitimacy/depth/duplicate/budget gate."""

    def evaluate(
        self,
        request: ChallengeRequest,
        *,
        model: ProjectModel,
        existing_challenges: Sequence[ChallengeRecord] = (),
        budget: InvestigationBudget | None = None,
        source_registry: SourceRegistry | None = None,
    ) -> ChallengeDecision:
        if not isinstance(request, ChallengeRequest):
            raise InvestigationRefused(
                "CHALLENGE_REQUEST_INVALID",
                "request must be a ChallengeRequest.")
        if not isinstance(model, ProjectModel):
            raise InvestigationRefused(
                "MODEL_INVALID", "model must be a ProjectModel.")
        budget = budget if budget is not None else InvestigationBudget()
        if not isinstance(budget, InvestigationBudget):
            raise InvestigationRefused(
                "BUDGET_INVALID", "budget must be an InvestigationBudget.")
        registry = (
            source_registry if source_registry is not None
            else DEFAULT_SOURCE_REGISTRY)
        if not isinstance(registry, SourceRegistry):
            raise InvestigationRefused(
                "SOURCE_REGISTRY_INVALID",
                "source_registry must be a SourceRegistry.")
        existing = tuple(existing_challenges)
        for item in existing:
            if not isinstance(item, ChallengeRecord):
                raise InvestigationRefused(
                    "CHALLENGE_RECORD_INVALID",
                    "existing_challenges must contain ChallengeRecord values.")

        if request.project_id != model.project_id:
            return self._refuse(
                request, "CHALLENGE_PROJECT_MISMATCH",
                "the challenge project is not the model project.")
        if request.project_revision != model.revision:
            code = (
                "STALE_CHALLENGE"
                if request.project_revision < model.revision
                else "FUTURE_CHALLENGE")
            return self._refuse(
                request, code,
                f"challenge revision {request.project_revision} is not the "
                f"model revision {model.revision}.")

        target = next(
            (item for item in model.findings
             if item.finding_id == request.target_finding_id), None)
        if target is None:
            return self._refuse(
                request, "UNKNOWN_FINDING",
                f"no finding {request.target_finding_id!r} exists.")
        if target.project_id != model.project_id:
            return self._refuse(
                request, "CHALLENGE_PROJECT_MISMATCH",
                "the target finding belongs to another project.")
        if request.target_entity_id is not None and (
                request.target_entity_id != target.entity_id):
            return self._refuse(
                request, "TARGET_SCOPE_MISMATCH",
                "the challenge target entity is not the finding's entity.")
        if request.target_field is not None and (
                request.target_field != target.field):
            return self._refuse(
                request, "TARGET_SCOPE_MISMATCH",
                "the challenge target field is not the finding's field.")
        if target.superseded_by is not None:
            return self._refuse(
                request, "TARGET_SUPERSEDED",
                "the target finding is already superseded.")
        if request.basis == CHALLENGE_STALE and (
                target.project_revision >= model.revision):
            return self._refuse(
                request, "CHALLENGE_NOT_STALE",
                "the target finding is not from an older revision.")

        # A bare engine disagreement is not a challenge.
        if request.actor.actor_type == ACTOR_ENGINE and (
                request.challenger_value is not None):
            has_basis = any((
                request.evidence,
                request.identity_evidence,
                _text(request.calculation),
                _text(request.calculation_defect),
                _text(request.applicability_basis),
                _text(request.identity_basis),
                _text(request.authority_reference),
            ))
            if not has_basis:
                return self._refuse(
                    request, "DISAGREEMENT_IS_NOT_A_CHALLENGE",
                    "a different value without evidence, calculation, "
                    "applicability, identity or authority basis is not a "
                    "challenge.")

        if request.basis == CHALLENGE_EVIDENCE:
            failure = self._evaluate_evidence(
                request, target, registry)
            if failure is not None:
                return failure
        elif request.basis == CHALLENGE_CALCULATION:
            if not (
                    (_text(request.calculation) and request.calculation_inputs)
                    or _text(request.calculation_defect)):
                return self._refuse(
                    request, "CHALLENGE_CALCULATION_REQUIRED",
                    "a calculation challenge needs a counter-calculation with "
                    "inputs or an identifiable calculation defect.")
        elif request.basis == CHALLENGE_APPLICABILITY:
            if not self._applicability_basis_explicit(
                    request.applicability_basis):
                return self._refuse(
                    request, "CHALLENGE_APPLICABILITY_BASIS_REQUIRED",
                    "an applicability challenge needs an explicit source/scope "
                    "basis; a section match, proximity or repeated appearance "
                    "is not such a basis.")
        elif request.basis == CHALLENGE_IDENTITY:
            failure = self._evaluate_identity(request, registry)
            if failure is not None:
                return failure
        elif request.basis == CHALLENGE_AUTHORITY:
            failure = self._evaluate_authority(request)
            if failure is not None:
                return failure
        elif request.basis == CHALLENGE_STALE:
            pass  # the revision gap was checked above

        if any(item.dedupe_key == request.dedupe_key for item in existing):
            return self._refuse(
                request, "DUPLICATE_CHALLENGE",
                "the same challenge basis and evidence have already been "
                "recorded.")

        by_id = {item.challenge_id: item for item in existing}
        depth = 1
        if request.parent_challenge_id:
            parent = by_id.get(request.parent_challenge_id)
            if parent is None:
                return self._refuse(
                    request, "UNKNOWN_PARENT_CHALLENGE",
                    "the parent challenge does not exist.")
            if parent.status == CHALLENGE_SUPERSEDED:
                return self._refuse(
                    request, "PARENT_CHALLENGE_SUPERSEDED",
                    "the parent challenge was superseded.")
            visited: set[str] = set()
            current: ChallengeRecord | None = parent
            while current is not None:
                if current.challenge_id in visited:
                    return self._refuse(
                        request, "CHALLENGE_CYCLE",
                        "the challenge parent chain contains a cycle.")
                visited.add(current.challenge_id)
                if current.challenge_id == request.challenge_id:
                    return self._refuse(
                        request, "CHALLENGE_CYCLE",
                        "the challenge is its own ancestor.")
                parent_id = current.request.parent_challenge_id
                current = by_id.get(parent_id) if parent_id else None
            depth = parent.depth + 1
        if depth > budget.max_challenge_depth:
            return self._refuse(
                request, "CHALLENGE_DEPTH_EXCEEDED",
                f"challenge depth {depth} exceeds max_challenge_depth "
                f"{budget.max_challenge_depth}.")
        if len(existing) >= budget.max_total_requests:
            return self._refuse(
                request, "CHALLENGE_BUDGET_EXHAUSTED",
                "the total challenge budget is exhausted.")
        field_attempts = sum(
            1 for item in existing
            if item.request.project_id == request.project_id
            and item.target_entity_id == target.entity_id
            and item.target_field == target.field)
        if field_attempts >= budget.max_attempts_per_field:
            return self._refuse(
                request, "CHALLENGE_BUDGET_EXHAUSTED",
                f"the challenge budget for {target.entity_id}.{target.field} "
                "is exhausted.")

        return ChallengeDecision(
            accepted=True,
            code=CHALLENGE_ACCEPTED,
            statement=(
                f"{request.basis} challenge accepted for investigation."),
            challenge_id=request.challenge_id,
            depth=depth,
            dedupe_key=request.dedupe_key,
            target_entity_id=target.entity_id,
            target_field=target.field,
            target_revision=target.project_revision)

    def _refuse(
        self,
        request: ChallengeRequest,
        code: str,
        statement: str,
    ) -> ChallengeDecision:
        return ChallengeDecision(
            accepted=False,
            code=code,
            statement=statement,
            challenge_id=request.challenge_id,
            depth=0,
            dedupe_key=request.dedupe_key)

    @staticmethod
    def _admit(
        evidence: Sequence[EvidenceAddress],
        registry: SourceRegistry,
    ) -> EvidenceAddress | None:
        for address in evidence:
            try:
                address.admit(registry=registry)
            except InvestigationRefused:
                return address
        return None

    def _evaluate_evidence(
        self,
        request: ChallengeRequest,
        target: Any,
        registry: SourceRegistry,
    ) -> ChallengeDecision | None:
        if not request.evidence:
            return self._refuse(
                request, "CHALLENGE_EVIDENCE_REQUIRED",
                "an evidence challenge needs admitted evidence.")
        if not _text(request.evidence_relevance):
            return self._refuse(
                request, "CHALLENGE_EVIDENCE_RELEVANCE_REQUIRED",
                "an evidence challenge must state how the evidence bears on "
                "the target field.")
        target_address_ids = {item.address_id for item in target.evidence}
        new_addresses = tuple(
            item for item in request.evidence
            if item.address_id not in target_address_ids)
        if not new_addresses:
            return self._refuse(
                request, "CHALLENGE_EVIDENCE_ALREADY_EXAMINED",
                "the target finding already examined every supplied address.")
        if self._admit(new_addresses, registry) is not None:
            return self._refuse(
                request, "CHALLENGE_EVIDENCE_NOT_ADMITTED",
                "a challenge evidence address is not admitted by the design "
                "source registry.")
        return None

    def _evaluate_identity(
        self,
        request: ChallengeRequest,
        registry: SourceRegistry,
    ) -> ChallengeDecision | None:
        if not request.identity_evidence:
            return self._refuse(
                request, "CHALLENGE_IDENTITY_EVIDENCE_REQUIRED",
                "an identity challenge needs explicit identity evidence.")
        if not _text(request.identity_basis):
            return self._refuse(
                request, "CHALLENGE_IDENTITY_BASIS_REQUIRED",
                "an identity challenge must state its explicit identity basis.")
        if self._identity_basis_is_observation_only(request.identity_basis):
            return self._refuse(
                request, "IDENTITY_OBSERVATION_IS_NOT_EVIDENCE",
                "a section match, graphical proximity or repeated appearance "
                "is not explicit identity evidence.")
        if self._admit(request.identity_evidence, registry) is not None:
            return self._refuse(
                request, "CHALLENGE_EVIDENCE_NOT_ADMITTED",
                "an identity evidence address is not admitted.")
        return None

    def _evaluate_authority(
        self,
        request: ChallengeRequest,
    ) -> ChallengeDecision | None:
        if request.actor.actor_type != ACTOR_HUMAN:
            return self._refuse(
                request, "CHALLENGE_AUTHORITY_REQUIRES_HUMAN",
                "an authority challenge requires a human actor.")
        if request.actor.human_role not in ("ENGINEER", "DESIGNER"):
            return self._refuse(
                request, "CHALLENGE_AUTHORITY_INVALID",
                "only an engineer or designer may challenge finding authority.")
        if request.actor.authority_basis not in (
                HUMAN_CHALLENGE_AUTHORITY_BASES):
            return self._refuse(
                request, "CHALLENGE_AUTHORITY_INVALID",
                "the actor's authority basis is not a recognised human "
                "engineering/design authority.")
        expected_roles = {
            AUTHORITY_ENGINEER_APPROVAL: ("ENGINEER",),
            AUTHORITY_ENGINEER_CONFIRMATION: ("ENGINEER",),
            AUTHORITY_DESIGNER_CLARIFICATION: ("DESIGNER",),
        }
        if request.actor.human_role not in expected_roles.get(
                request.actor.authority_basis, ()):
            return self._refuse(
                request, "CHALLENGE_AUTHORITY_INVALID",
                "the actor's role does not match the claimed authority basis.")
        if not _text(request.authority_reference):
            return self._refuse(
                request, "CHALLENGE_AUTHORITY_REFERENCE_REQUIRED",
                "an authority challenge needs its authority reference.")
        return None

    @staticmethod
    def _applicability_basis_explicit(value: str | None) -> bool:
        text = _text(value)
        if text is None:
            return False
        if _contains_any(text, _SOURCE_SCOPE_TOKENS):
            return True
        return not _contains_any(text, _OBSERVATION_TOKENS)

    @staticmethod
    def _identity_basis_is_observation_only(value: str) -> bool:
        text = _text(value)
        if text is None:
            return True
        return (
            _contains_any(text, _OBSERVATION_TOKENS)
            and not _contains_any(text, _IDENTITY_EXPLICIT_TOKENS))


def build_challenge_record(
    request: ChallengeRequest,
    decision: ChallengeDecision,
    *,
    contradiction_case_id: str | None = None,
) -> ChallengeRecord:
    """Build the immutable record for a policy decision."""
    if not isinstance(request, ChallengeRequest):
        raise InvestigationRefused(
            "CHALLENGE_REQUEST_INVALID",
            "request must be a ChallengeRequest.")
    if not isinstance(decision, ChallengeDecision):
        raise InvestigationRefused(
            "CHALLENGE_DECISION_INVALID",
            "decision must be a ChallengeDecision.")
    if decision.challenge_id != request.challenge_id:
        raise InvestigationRefused(
            "CHALLENGE_DECISION_INVALID",
            "the decision belongs to another challenge.")
    status = CHALLENGE_OPEN if decision.accepted else CHALLENGE_REJECTED
    return ChallengeRecord(
        request=request,
        decision=decision,
        status=status,
        depth=decision.depth,
        target_entity_id=decision.target_entity_id,
        target_field=decision.target_field,
        target_revision=decision.target_revision,
        refusal_code=None if decision.accepted else decision.code,
        refusal_statement=None if decision.accepted else decision.statement,
        contradiction_case_id=contradiction_case_id,
        supersedes_challenge_id=request.supersedes_challenge_id,
        created_revision=request.project_revision,
        updated_revision=request.project_revision)


def evaluate_challenge(
    request: ChallengeRequest,
    *,
    model: ProjectModel,
    existing_challenges: Sequence[ChallengeRecord] = (),
    budget: InvestigationBudget | None = None,
    source_registry: SourceRegistry | None = None,
) -> ChallengeDecision:
    """Convenience wrapper around the default ``ChallengePolicy``."""
    return ChallengePolicy().evaluate(
        request,
        model=model,
        existing_challenges=existing_challenges,
        budget=budget,
        source_registry=source_registry)
