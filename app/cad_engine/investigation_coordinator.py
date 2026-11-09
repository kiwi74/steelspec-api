"""G1.6.3 — deterministic investigation coordinator.

The coordinator is the only new state machine in G1.6.3.  It:

  * validates initial requests before any dispatch;
  * selects engines from static capabilities (never from a bound output);
  * binds all drivers to one immutable evidence snapshot per round;
  * dispatches in deterministic request/engine order and collects findings;
  * applies the whole round atomically through the G1.6.3 transaction;
  * re-investigates dependent fields only after a material field change;
  * tracks finding-level and driver-declared field dependencies;
  * rejects stale requests/findings/evidence, duplicate work, conflicting
    duplicate request ids and request/dependency cycles;
  * enforces the existing ``InvestigationBudget`` plus explicit dispatch,
    finding and event bounds;
  * detects no-progress rounds and returns deterministic stop reasons and
    per-field outcomes; and
  * keeps the input model and every input object unchanged.

It is pure and in-process: no I/O, database, network, environment, drawing, CAD,
fabrication, approval or persistence path exists here.  Challenge/contradiction/
escalation workflows (G1.6.4) and production evidence provision (G1.6.5) are
deliberately absent.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.a006_source_registry import (
    DEFAULT_SOURCE_REGISTRY,
    SourceRegistry,
)
from app.cad_engine.engine_registry import EngineRegistry
from app.cad_engine.field_evidence_status import (
    CONFLICTED,
    DECIDED_STATUSES,
    ENGINEERING_APPROVAL_REQUIRED,
    NOT_ESTABLISHED,
)
from app.cad_engine.investigation_contracts import (
    EVENT_BUDGET_EXHAUSTED,
    EVENT_EVIDENCE_EXHAUSTED,
    EVENT_OUTCOME,
    EVENT_REQUEST,
    EVENT_RESOLVED,
    INVESTIGATION_OUTCOMES,
    InvestigationBudget,
    InvestigationRefused,
    InvestigationRequest,
    Finding,
    REQUEST_CHALLENGE,
    REQUEST_CONFLICT,
    REQUEST_DEPENDENCY,
    REQUEST_HUMAN_DECISION,
    REQUEST_MISSING,
    REQUEST_NEW_EVIDENCE,
    canonical_json,
)
from app.cad_engine.investigation_invocation import (
    ENGINE_FINDING_AUTHORITIES,
    EngineDriverRegistry,
    InvestigationEngine,
    InvestigationEvidence,
)
from app.cad_engine.investigation_transaction import (
    RoundEvent,
    RoundResult,
    apply_investigation_round,
)
from app.cad_engine.project_structural_model import (
    EvidenceInventory,
    EvidenceInventoryEntry,
    ProjectField,
    ProjectModel,
)

__all__ = [
    "CoordinatorRefusal",
    "CoordinatorState",
    "DependencyIndex",
    "InvestigationRun",
    "InvestigationCoordinator",
    "SeenRequest",
    "STOP_REASONS",
]

STOP_REASONS = (
    "RESOLVED",
    "CONTRADICTED",
    "ESCALATED",
    "EVIDENCE_EXHAUSTED",
    "BUDGET_EXHAUSTED",
)

_SUPPORTED_REQUEST_REASONS = frozenset({
    REQUEST_MISSING,
    REQUEST_CONFLICT,
    REQUEST_DEPENDENCY,
    REQUEST_NEW_EVIDENCE,
})

_EXPECTED_ENGINE_REFUSAL_CODES = frozenset({
    "ADAPTER_FIELD_NOT_AVAILABLE",
    "STALE_EVIDENCE",
    "ENGINE_FIELD_NOT_SUPPORTED",
    "ENGINE_ENTITY_NOT_SUPPORTED",
    "ENGINE_REQUEST_KIND_NOT_SUPPORTED",
    "ENGINE_NOT_ALLOWED",
})

_SEEN_STATUSES = frozenset({"DISPATCHED", "DONE", "REFUSED", "SKIPPED"})

_OUTCOME_EVENT_KIND = {
    "RESOLVED": EVENT_RESOLVED,
    "CONTRADICTED": EVENT_OUTCOME,
    "ESCALATED": EVENT_OUTCOME,
    "EVIDENCE_EXHAUSTED": EVENT_EVIDENCE_EXHAUSTED,
    "BUDGET_EXHAUSTED": EVENT_BUDGET_EXHAUSTED,
}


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


def _material_signature(field: ProjectField | None) -> tuple[str, str, str | None]:
    if field is None:
        return ("ABSENT", "", None)
    return (field.status, canonical_json(field.value), field.unit)


def _get_field(
    model: ProjectModel, entity_id: str, field_name: str,
) -> ProjectField | None:
    try:
        return model.field(entity_id, field_name)
    except KeyError:
        return None


def _progress_signature(model: ProjectModel) -> tuple[Any, ...]:
    fields = tuple(sorted(
        (entity.entity_id, field.field, field.status,
         canonical_json(field.value), field.unit)
        for entity in model.entities for field in entity.fields))
    contradictions = tuple(sorted(
        (item.contradiction_id, item.status)
        for item in model.contradictions))
    escalations = tuple(sorted(
        (item.escalation_id, item.status)
        for item in model.escalations))
    inventory = tuple(sorted(
        (entry.address.address_id, entry.state)
        for entry in model.evidence_inventory.entries))
    return (
        fields,
        tuple(sorted(model.unresolved)),
        contradictions,
        escalations,
        inventory,
    )


@dataclasses.dataclass(frozen=True)
class CoordinatorRefusal:
    """One recorded refusal; never a new status or investigation outcome."""

    code: str
    statement: str
    request_id: str | None = None
    engine_id: str | None = None
    entity_id: str | None = None
    field: str | None = None

    def __post_init__(self) -> None:
        if not _text(self.code):
            raise InvestigationRefused(
                "REFUSAL_CODE_MISSING", "a refusal needs a code.")
        if not _text(self.statement):
            raise InvestigationRefused(
                "REFUSAL_STATEMENT_MISSING", "a refusal needs a statement.")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "statement": self.statement,
            "request_id": self.request_id,
            "engine_id": self.engine_id,
            "entity_id": self.entity_id,
            "field": self.field,
        }


@dataclasses.dataclass(frozen=True)
class SeenRequest:
    """One request's work-key ledger entry."""

    request_id: str
    work_key: tuple[Any, ...]
    status: str
    round: int
    finding_ids: tuple[str, ...] = ()
    refusal_code: str | None = None

    def __post_init__(self) -> None:
        if not _text(self.request_id):
            raise InvestigationRefused(
                "SEEN_REQUEST_INVALID", "request_id is required.")
        if self.status not in _SEEN_STATUSES:
            raise InvestigationRefused(
                "SEEN_REQUEST_STATUS_INVALID",
                f"unknown seen-request status {self.status!r}.")
        object.__setattr__(self, "work_key", tuple(self.work_key))
        object.__setattr__(self, "finding_ids", tuple(self.finding_ids))
        if not isinstance(self.round, int) or isinstance(self.round, bool) \
                or self.round < 0:
            raise InvestigationRefused(
                "SEEN_REQUEST_ROUND_INVALID",
                "round must be a non-negative integer.")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "work_key": _plain(self.work_key),
            "status": self.status,
            "round": self.round,
            "finding_ids": list(self.finding_ids),
            "refusal_code": self.refusal_code,
        }


@dataclasses.dataclass(frozen=True)
class DependencyIndex:
    """Immutable field and finding dependency edges.

    ``field_edges`` are ``(entity_id, prerequisite_field, dependent_field)``.
    ``finding_edges`` are ``(input_finding_id, dependent_entity_id,
    dependent_field)``.
    """

    field_edges: tuple[tuple[str, str, str], ...] = ()
    finding_edges: tuple[tuple[str, str, str], ...] = ()

    def __post_init__(self) -> None:
        field_edges = tuple(sorted(set(tuple(item) for item in self.field_edges)))
        finding_edges = tuple(sorted(set(
            tuple(item) for item in self.finding_edges)))
        for edge in field_edges + finding_edges:
            if len(edge) != 3 or any(not _text(item) for item in edge):
                raise InvestigationRefused(
                    "DEPENDENCY_EDGE_INVALID",
                    "every dependency edge must be three non-empty strings.")
        for entity_id, prerequisite, dependent in field_edges:
            if prerequisite == dependent:
                raise InvestigationRefused(
                    "DEPENDENCY_CYCLE",
                    f"field {dependent!r} cannot depend on itself.")
        _validate_field_edges(field_edges)
        object.__setattr__(self, "field_edges", field_edges)
        object.__setattr__(self, "finding_edges", finding_edges)

    def dependents_of_field(
        self, entity_id: str, field_name: str,
    ) -> tuple[str, ...]:
        return tuple(sorted({
            dependent for entity, prerequisite, dependent in self.field_edges
            if entity == entity_id and prerequisite == field_name}))

    def dependents_of_finding(
        self, finding_id: str,
    ) -> tuple[tuple[str, str], ...]:
        return tuple(sorted({
            (entity_id, field_name)
            for input_id, entity_id, field_name in self.finding_edges
            if input_id == finding_id}))

    def as_mapping(self) -> dict[str, Any]:
        return {
            "field_edges": [list(item) for item in self.field_edges],
            "finding_edges": [list(item) for item in self.finding_edges],
        }

    @classmethod
    def from_drivers_and_model(
        cls,
        drivers: Sequence[InvestigationEngine],
        model: ProjectModel,
    ) -> "DependencyIndex":
        if not isinstance(model, ProjectModel):
            raise InvestigationRefused(
                "MODEL_INVALID", "model must be a ProjectModel.")
        field_edges: set[tuple[str, str, str]] = set()
        for driver in drivers:
            descriptor = getattr(driver, "descriptor", None)
            if descriptor is None:
                continue
            dependencies = getattr(descriptor, "dependencies", {})
            for field_name, prerequisites in dependencies.items():
                for entity_type in descriptor.capability.entity_types:
                    for entity in model.entities:
                        if entity.entity_type != entity_type:
                            continue
                        for prerequisite in prerequisites:
                            field_edges.add(
                                (entity.entity_id, prerequisite, field_name))

        finding_by_id = {
            item.finding_id: item for item in model.findings}
        finding_edges: set[tuple[str, str, str]] = set()
        for finding in model.findings:
            if finding.superseded_by is not None:
                continue
            for input_id in finding.input_finding_ids:
                finding_edges.add((input_id, finding.entity_id, finding.field))
                input_finding = finding_by_id.get(input_id)
                if input_finding is not None and (
                        input_finding.entity_id == finding.entity_id):
                    field_edges.add((
                        finding.entity_id,
                        input_finding.field,
                        finding.field))
        return cls(
            field_edges=tuple(field_edges),
            finding_edges=tuple(finding_edges))


def _validate_field_edges(
    field_edges: Sequence[tuple[str, str, str]],
) -> None:
    adjacency: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for entity_id, prerequisite, dependent in field_edges:
        adjacency.setdefault(
            (entity_id, prerequisite), []).append((entity_id, dependent))
    visiting: set[tuple[str, str]] = set()
    visited: set[tuple[str, str]] = set()

    def visit(node: tuple[str, str]) -> None:
        if node in visited:
            return
        if node in visiting:
            raise InvestigationRefused(
                "DEPENDENCY_CYCLE", f"field dependency cycle at {node!r}.")
        visiting.add(node)
        for dependent in adjacency.get(node, ()):
            visit(dependent)
        visiting.remove(node)
        visited.add(node)

    for node in sorted(adjacency):
        visit(node)


@dataclasses.dataclass(frozen=True)
class CoordinatorState:
    """The immutable final state of one coordinator run."""

    project_id: str
    model: ProjectModel
    pending: tuple[InvestigationRequest, ...] = ()
    seen: tuple[SeenRequest, ...] = ()
    attempts_by_field: tuple[tuple[str, str, int], ...] = ()
    requests_by_entity: tuple[tuple[str, int], ...] = ()
    requests_total: int = 0
    rounds: int = 0
    dispatches: int = 0
    no_progress_rounds: int = 0
    refusals: tuple[CoordinatorRefusal, ...] = ()
    dependency_index: DependencyIndex = dataclasses.field(
        default_factory=DependencyIndex)
    target_fields: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        if not _text(self.project_id):
            raise InvestigationRefused(
                "STATE_PROJECT_MISSING", "project_id is required.")
        if not isinstance(self.model, ProjectModel):
            raise InvestigationRefused(
                "STATE_MODEL_INVALID", "model must be a ProjectModel.")
        if self.model.project_id != self.project_id:
            raise InvestigationRefused(
                "STATE_PROJECT_MISMATCH",
                "the state project is not the model project.")
        if not isinstance(self.dependency_index, DependencyIndex):
            raise InvestigationRefused(
                "STATE_DEPENDENCY_INVALID",
                "dependency_index must be a DependencyIndex.")
        for name in (
                "requests_total", "rounds", "dispatches",
                "no_progress_rounds"):
            value = getattr(self, name)
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise InvestigationRefused(
                    "STATE_COUNT_INVALID",
                    f"{name} must be a non-negative integer.")
        object.__setattr__(self, "pending", tuple(sorted(
            self.pending, key=lambda item: (-item.priority, item.request_id))))
        object.__setattr__(self, "seen", tuple(sorted(
            self.seen, key=lambda item: item.request_id)))
        object.__setattr__(self, "attempts_by_field", tuple(sorted(
            tuple(item) for item in self.attempts_by_field)))
        object.__setattr__(self, "requests_by_entity", tuple(sorted(
            tuple(item) for item in self.requests_by_entity)))
        object.__setattr__(self, "refusals", tuple(sorted(
            self.refusals, key=lambda item: (
                item.code, item.request_id or "", item.engine_id or "",
                item.entity_id or "", item.field or "", item.statement))))
        object.__setattr__(self, "target_fields", tuple(sorted(
            tuple(item) for item in self.target_fields)))

    def as_mapping(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "model_revision": self.model.revision,
            "model_digest": self.model.model_digest(),
            "history_digest": self.model.history_digest(),
            "pending": [item.as_mapping() for item in self.pending],
            "seen": [item.as_mapping() for item in self.seen],
            "attempts_by_field": [
                {"entity_id": entity, "field": field, "attempts": count}
                for entity, field, count in self.attempts_by_field],
            "requests_by_entity": [
                {"entity_id": entity, "requests": count}
                for entity, count in self.requests_by_entity],
            "requests_total": self.requests_total,
            "rounds": self.rounds,
            "dispatches": self.dispatches,
            "no_progress_rounds": self.no_progress_rounds,
            "refusals": [item.as_mapping() for item in self.refusals],
            "dependency_index": self.dependency_index.as_mapping(),
            "target_fields": [
                {"entity_id": entity, "field": field}
                for entity, field in self.target_fields],
        }


@dataclasses.dataclass(frozen=True)
class InvestigationRun:
    """The deterministic result of one coordinator run."""

    schema: str = "steelspec-g1.6.3-investigation-run-1"
    project_id: str = ""
    model: ProjectModel | None = None
    stop_reason: str = ""
    outcomes: tuple[tuple[str, str, str], ...] = ()
    refusals: tuple[CoordinatorRefusal, ...] = ()
    rounds: int = 0
    dispatches: int = 0
    requests_enqueued: int = 0
    findings_received: int = 0
    findings_applied: int = 0
    events_recorded: int = 0
    state: CoordinatorState | None = None

    def __post_init__(self) -> None:
        if self.stop_reason and self.stop_reason not in STOP_REASONS:
            raise InvestigationRefused(
                "RUN_STOP_REASON_INVALID",
                f"unknown stop reason {self.stop_reason!r}.")
        outcomes = tuple(tuple(item) for item in self.outcomes)
        for entity_id, field_name, outcome in outcomes:
            if not _text(entity_id) or not _text(field_name):
                raise InvestigationRefused(
                    "RUN_OUTCOME_INVALID",
                    "an outcome needs an entity and field.")
            if outcome not in INVESTIGATION_OUTCOMES:
                raise InvestigationRefused(
                    "RUN_OUTCOME_INVALID",
                    f"unknown investigation outcome {outcome!r}.")
        object.__setattr__(self, "outcomes", tuple(sorted(outcomes)))
        object.__setattr__(self, "refusals", tuple(sorted(
            self.refusals, key=lambda item: (
                item.code, item.request_id or "", item.engine_id or "",
                item.entity_id or "", item.field or "", item.statement))))
        for name in (
                "rounds", "dispatches", "requests_enqueued",
                "findings_received", "findings_applied", "events_recorded"):
            value = getattr(self, name)
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise InvestigationRefused(
                    "RUN_COUNT_INVALID",
                    f"{name} must be a non-negative integer.")
        if self.model is not None and not isinstance(self.model, ProjectModel):
            raise InvestigationRefused(
                "RUN_MODEL_INVALID", "model must be a ProjectModel or None.")
        if self.state is not None and not isinstance(
                self.state, CoordinatorState):
            raise InvestigationRefused(
                "RUN_STATE_INVALID",
                "state must be a CoordinatorState or None.")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "project_id": self.project_id,
            "stop_reason": self.stop_reason,
            "outcomes": [
                {"entity_id": entity, "field": field, "outcome": outcome}
                for entity, field, outcome in self.outcomes],
            "refusals": [item.as_mapping() for item in self.refusals],
            "rounds": self.rounds,
            "dispatches": self.dispatches,
            "requests_enqueued": self.requests_enqueued,
            "findings_received": self.findings_received,
            "findings_applied": self.findings_applied,
            "events_recorded": self.events_recorded,
            "model": self.model.as_mapping() if self.model else None,
            "state": self.state.as_mapping() if self.state else None,
        }


@dataclasses.dataclass
class _Run:
    """Mutable internal run builder; never returned or exposed."""

    model: ProjectModel
    pending: dict[str, InvestigationRequest] = dataclasses.field(
        default_factory=dict)
    seen: dict[str, SeenRequest] = dataclasses.field(default_factory=dict)
    attempts: dict[tuple[str, str], int] = dataclasses.field(
        default_factory=dict)
    requests_by_entity: dict[str, int] = dataclasses.field(
        default_factory=dict)
    requests_total: int = 0
    rounds: int = 0
    dispatches: int = 0
    no_progress_rounds: int = 0
    refusals: list[CoordinatorRefusal] = dataclasses.field(default_factory=list)
    target_fields: set[tuple[str, str]] = dataclasses.field(default_factory=set)
    request_registry: dict[str, InvestigationRequest] = dataclasses.field(
        default_factory=dict)
    findings_received: int = 0
    findings_applied: int = 0
    events_recorded: int = 0
    last_evidence: InvestigationEvidence | None = None
    budget_stopped: bool = False
    stop_detail: str = ""
    no_capable_fields: set[tuple[str, str]] = dataclasses.field(
        default_factory=set)
    dispatched_fields: set[tuple[str, str]] = dataclasses.field(
        default_factory=set)


class InvestigationCoordinator:
    """A deterministic, pure, in-process coordinator over refreshable drivers."""

    def __init__(
        self,
        drivers: Sequence[InvestigationEngine],
        evidence_provider: Any,
        *,
        budget: InvestigationBudget | None = None,
        source_registry: SourceRegistry | None = None,
        max_dispatches: int = 400,
        max_findings_per_dispatch: int = 10,
        max_events_per_round: int = 250,
        max_total_events: int = 2000,
    ) -> None:
        self.driver_registry = EngineDriverRegistry(tuple(drivers))
        if not callable(getattr(evidence_provider, "evidence_for", None)):
            raise InvestigationRefused(
                "EVIDENCE_PROVIDER_INVALID",
                "evidence_provider must expose evidence_for(requests, model).")
        self.evidence_provider = evidence_provider
        self.budget = budget if budget is not None else InvestigationBudget()
        if not isinstance(self.budget, InvestigationBudget):
            raise InvestigationRefused(
                "BUDGET_INVALID", "budget must be an InvestigationBudget.")
        self.source_registry = (
            source_registry if source_registry is not None
            else DEFAULT_SOURCE_REGISTRY)
        if not isinstance(self.source_registry, SourceRegistry):
            raise InvestigationRefused(
                "SOURCE_REGISTRY_INVALID",
                "source_registry must be a SourceRegistry.")
        for name, value in (
                ("max_dispatches", max_dispatches),
                ("max_findings_per_dispatch", max_findings_per_dispatch),
                ("max_events_per_round", max_events_per_round),
                ("max_total_events", max_total_events)):
            if not isinstance(value, int) or isinstance(value, bool) or value < 1:
                raise InvestigationRefused(
                    "COORDINATOR_LIMIT_INVALID",
                    f"{name} must be a positive integer.")
        self.max_dispatches = max_dispatches
        self.max_findings_per_dispatch = max_findings_per_dispatch
        self.max_events_per_round = max_events_per_round
        self.max_total_events = max_total_events

    # ---------------------------------------------------------------- public
    def run(
        self,
        model: ProjectModel,
        requests: Sequence[InvestigationRequest],
    ) -> InvestigationRun:
        unique = self._validate_initial(model, requests)
        DependencyIndex.from_drivers_and_model(
            self.driver_registry.drivers, model)
        run = _Run(model=model)
        for request in unique:
            if not self._accept_request(run, request, initial=True):
                raise InvestigationRefused(
                    "REQUEST_ACCEPTANCE_FAILED",
                    f"initial request {request.request_id!r} was not accepted.")
        while True:
            if not run.pending:
                if self._enqueue_new_evidence_requests(run):
                    continue
                break
            if run.rounds >= self.budget.max_rounds:
                self._record_budget_stop(run, "max_rounds")
                break
            if run.dispatches >= self.max_dispatches:
                self._record_budget_stop(run, "max_dispatches")
                break
            round_requests = self._take_pending(run)
            self._execute_round(run, round_requests)
            run.rounds += 1
            if run.budget_stopped:
                break
            if run.no_progress_rounds >= self.budget.no_progress_threshold:
                self._record_budget_stop(run, "no_progress")
                break
        outcomes = self._classify_outcomes(run)
        stop_reason = self._stop_reason(outcomes, run)
        self._record_outcome_events(run, outcomes)
        return self._build_run(run, stop_reason, outcomes)

    # -------------------------------------------------------------- validation
    def _validate_initial(
        self,
        model: ProjectModel,
        requests: Sequence[InvestigationRequest],
    ) -> tuple[InvestigationRequest, ...]:
        if not isinstance(model, ProjectModel):
            raise InvestigationRefused(
                "MODEL_INVALID", "model must be a ProjectModel.")
        if not isinstance(requests, Sequence) or isinstance(
                requests, (str, bytes)):
            raise InvestigationRefused(
                "REQUESTS_INVALID", "requests must be a sequence.")
        values = tuple(requests)
        if not values:
            raise InvestigationRefused(
                "NO_REQUESTS", "at least one investigation request is required.")
        unique: dict[str, InvestigationRequest] = {}
        for request in values:
            if not isinstance(request, InvestigationRequest):
                raise InvestigationRefused(
                    "REQUEST_INVALID",
                    "every request must be an InvestigationRequest.")
            if request.project_id != model.project_id:
                raise InvestigationRefused(
                    "PROJECT_MISMATCH",
                    "the request project is not the model project.")
            if request.project_revision != model.revision:
                raise InvestigationRefused(
                    "STALE_REQUEST",
                    f"request revision {request.project_revision} is not the "
                    f"model revision {model.revision}.")
            try:
                model.entity(request.entity_id)
            except KeyError as exc:
                raise InvestigationRefused(
                    "UNKNOWN_ENTITY",
                    f"request names unknown entity {request.entity_id!r}.") from exc
            if request.reason not in _SUPPORTED_REQUEST_REASONS:
                raise InvestigationRefused(
                    "UNSUPPORTED_REQUEST_REASON",
                    f"request reason {request.reason!r} is outside G1.6.3 "
                    "(challenge and human-decision workflows are G1.6.4).")
            previous = unique.get(request.request_id)
            if previous is not None:
                if previous != request:
                    raise InvestigationRefused(
                        "REQUEST_ID_CONFLICT",
                        f"request id {request.request_id!r} names two "
                        "different request definitions.")
                continue
            unique[request.request_id] = request

        for request in unique.values():
            visited: set[str] = set()
            current: InvestigationRequest | None = request
            while current is not None:
                if current.request_id in visited:
                    raise InvestigationRefused(
                        "REQUEST_CYCLE",
                        f"request ancestry cycle at {current.request_id!r}.")
                visited.add(current.request_id)
                parent_id = current.parent_request_id
                current = unique.get(parent_id) if parent_id else None

        if len(unique) > self.budget.max_total_requests:
            raise InvestigationRefused(
                "BUDGET_EXHAUSTED",
                f"{len(unique)} initial requests exceed max_total_requests "
                f"{self.budget.max_total_requests}.")
        counts: dict[str, int] = {}
        for request in unique.values():
            counts[request.entity_id] = counts.get(request.entity_id, 0) + 1
        for entity_id, count in sorted(counts.items()):
            if count > self.budget.max_requests_per_entity:
                raise InvestigationRefused(
                    "BUDGET_EXHAUSTED",
                    f"entity {entity_id!r} has {count} initial requests, "
                    f"exceeding max_requests_per_entity "
                    f"{self.budget.max_requests_per_entity}.")
        return tuple(sorted(
            unique.values(), key=lambda item: (-item.priority, item.request_id)))

    def _accept_request(
        self,
        run: _Run,
        request: InvestigationRequest,
        *,
        initial: bool,
    ) -> bool:
        existing = run.request_registry.get(request.request_id)
        if existing is not None:
            if existing == request:
                return False
            return self._refuse_request(
                run, request, "REQUEST_ID_CONFLICT",
                "the request id names a different request definition.",
                initial=initial)
        if not initial and self._would_cycle(run, request):
            return self._refuse_request(
                run, request, "REQUEST_CYCLE",
                "the request would repeat an ancestor's entity/field/reason.",
                initial=False)
        if run.requests_total >= self.budget.max_total_requests:
            return self._refuse_request(
                run, request, "BUDGET_EXHAUSTED",
                "max_total_requests reached.", initial=initial, budget=True)
        if run.requests_by_entity.get(request.entity_id, 0) >= (
                self.budget.max_requests_per_entity):
            return self._refuse_request(
                run, request, "BUDGET_EXHAUSTED",
                "max_requests_per_entity reached.", initial=initial,
                budget=True)
        run.pending[request.request_id] = request
        run.request_registry[request.request_id] = request
        run.target_fields.add((request.entity_id, request.field))
        run.requests_total += 1
        run.requests_by_entity[request.entity_id] = (
            run.requests_by_entity.get(request.entity_id, 0) + 1)
        return True

    def _refuse_request(
        self,
        run: _Run,
        request: InvestigationRequest,
        code: str,
        statement: str,
        *,
        initial: bool,
        budget: bool = False,
    ) -> bool:
        if initial:
            raise InvestigationRefused(code, statement)
        run.refusals.append(CoordinatorRefusal(
            code=code, statement=statement, request_id=request.request_id,
            entity_id=request.entity_id, field=request.field))
        if budget:
            run.budget_stopped = True
            run.stop_detail = code
        return False

    def _would_cycle(
        self, run: _Run, request: InvestigationRequest,
    ) -> bool:
        target = (request.entity_id, request.field, request.reason)
        visited: set[str] = set()
        parent_id = request.parent_request_id
        while parent_id:
            if parent_id in visited:
                return True
            visited.add(parent_id)
            parent = run.request_registry.get(parent_id)
            if parent is None:
                break
            if (parent.entity_id, parent.field, parent.reason) == target:
                return True
            parent_id = parent.parent_request_id
        return request.request_id in visited

    # ------------------------------------------------------------------ rounds
    def _take_pending(
        self, run: _Run,
    ) -> tuple[InvestigationRequest, ...]:
        ordered = tuple(sorted(
            run.pending.values(),
            key=lambda item: (-item.priority, item.request_id)))
        run.pending.clear()
        return ordered

    def _execute_round(
        self,
        run: _Run,
        requests: Sequence[InvestigationRequest],
    ) -> None:
        evidence = self.evidence_provider.evidence_for(tuple(requests), run.model)
        self._validate_evidence(evidence, run.model)
        run.last_evidence = evidence
        ports = self.driver_registry.bind(evidence)
        registry = EngineRegistry(ports)
        old_model = run.model
        collected: dict[str, Finding] = {}
        request_findings: dict[str, list[str]] = {}
        round_events: list[RoundEvent] = []

        for request in requests:
            key = (request.entity_id, request.field)
            if run.budget_stopped:
                self._refuse_round_request(
                    run, request, "BUDGET_EXHAUSTED",
                    "the coordinator budget stopped before this request.",
                    round_events, seen_status="REFUSED")
                continue
            entity = run.model.entity(request.entity_id)
            capable = registry.ports_for(
                request, entity_type=entity.entity_type)
            if not capable:
                attempts = run.attempts.get(key, 0)
                if attempts >= self.budget.max_attempts_per_field:
                    self._refuse_round_request(
                        run, request, "BUDGET_EXHAUSTED",
                        "max_attempts_per_field reached.", round_events,
                        seen_status="REFUSED")
                    run.budget_stopped = True
                    run.stop_detail = "max_attempts_per_field"
                    continue
                run.attempts[key] = attempts + 1
                run.no_capable_fields.add(key)
                run.refusals.append(CoordinatorRefusal(
                    code="NO_CAPABLE_ENGINE",
                    statement="no registered engine can answer this request.",
                    request_id=request.request_id,
                    entity_id=request.entity_id,
                    field=request.field))
                run.seen[request.request_id] = SeenRequest(
                    request_id=request.request_id,
                    work_key=(),
                    status="REFUSED",
                    round=run.rounds,
                    refusal_code="NO_CAPABLE_ENGINE")
                round_events.append(RoundEvent(
                    kind=EVENT_REQUEST, actor="COORD", payload={
                        "request_id": request.request_id,
                        "entity_id": request.entity_id,
                        "field": request.field,
                        "reason": request.reason,
                        "project_revision": run.model.revision,
                        "round": run.rounds,
                        "refused": True,
                        "code": "NO_CAPABLE_ENGINE",
                    }))
                continue

            work_key = self._work_key(run, request, evidence, capable)
            if self._work_key_seen(run, work_key, request.request_id):
                run.refusals.append(CoordinatorRefusal(
                    code="DUPLICATE_WORK",
                    statement=(
                        "the same field, reason and evidence snapshot have "
                        "already been dispatched."),
                    request_id=request.request_id,
                    entity_id=request.entity_id,
                    field=request.field))
                run.seen[request.request_id] = SeenRequest(
                    request_id=request.request_id,
                    work_key=work_key,
                    status="SKIPPED",
                    round=run.rounds,
                    refusal_code="DUPLICATE_WORK")
                round_events.append(RoundEvent(
                    kind=EVENT_REQUEST, actor="COORD", payload={
                        "request_id": request.request_id,
                        "entity_id": request.entity_id,
                        "field": request.field,
                        "reason": request.reason,
                        "project_revision": run.model.revision,
                        "round": run.rounds,
                        "refused": True,
                        "code": "DUPLICATE_WORK",
                    }))
                continue

            run.seen[request.request_id] = SeenRequest(
                request_id=request.request_id,
                work_key=work_key,
                status="DISPATCHED",
                round=run.rounds)
            round_events.append(RoundEvent(
                kind=EVENT_REQUEST, actor="COORD", payload={
                    "request_id": request.request_id,
                    "entity_id": request.entity_id,
                    "field": request.field,
                    "reason": request.reason,
                    "project_revision": run.model.revision,
                    "round": run.rounds,
                    "engine_ids": [
                        item.capability.engine_id for item in capable],
                }))

            for port in capable:
                if run.budget_stopped:
                    break
                attempts = run.attempts.get(key, 0)
                if attempts >= self.budget.max_attempts_per_field:
                    self._refuse_round_request(
                        run, request, "BUDGET_EXHAUSTED",
                        "max_attempts_per_field reached.", round_events)
                    run.budget_stopped = True
                    run.stop_detail = "max_attempts_per_field"
                    break
                if run.dispatches >= self.max_dispatches:
                    self._refuse_round_request(
                        run, request, "BUDGET_EXHAUSTED",
                        "max_dispatches reached.", round_events)
                    run.budget_stopped = True
                    run.stop_detail = "max_dispatches"
                    break
                try:
                    result = registry.investigate(
                        port.capability.engine_id, request, run.model)
                except InvestigationRefused as exc:
                    run.attempts[key] = attempts + 1
                    run.dispatches += 1
                    run.dispatched_fields.add(key)
                    if exc.code not in _EXPECTED_ENGINE_REFUSAL_CODES:
                        raise
                    run.refusals.append(CoordinatorRefusal(
                        code=exc.code,
                        statement=str(exc),
                        request_id=request.request_id,
                        engine_id=port.capability.engine_id,
                        entity_id=request.entity_id,
                        field=request.field))
                    round_events.append(RoundEvent(
                        kind=EVENT_REQUEST, actor="COORD", payload={
                            "request_id": request.request_id,
                            "engine_id": port.capability.engine_id,
                            "entity_id": request.entity_id,
                            "field": request.field,
                            "refused": True,
                            "code": exc.code,
                            "statement": str(exc),
                        }))
                    continue
                run.attempts[key] = attempts + 1
                run.dispatches += 1
                run.dispatched_fields.add(key)
                run.findings_received += len(result)
                if len(result) > self.max_findings_per_dispatch:
                    run.refusals.append(CoordinatorRefusal(
                        code="FINDING_LIMIT_EXCEEDED",
                        statement=(
                            f"engine {port.capability.engine_id!r} returned "
                            f"{len(result)} findings; the per-dispatch limit is "
                            f"{self.max_findings_per_dispatch}."),
                        request_id=request.request_id,
                        engine_id=port.capability.engine_id,
                        entity_id=request.entity_id,
                        field=request.field))
                    round_events.append(RoundEvent(
                        kind=EVENT_REQUEST, actor="COORD", payload={
                            "request_id": request.request_id,
                            "engine_id": port.capability.engine_id,
                            "refused": True,
                            "code": "FINDING_LIMIT_EXCEEDED",
                        }))
                    continue
                accepted = self._validate_dispatch_findings(
                    run, request, port.capability.engine_id, result,
                    collected, round_events)
                if accepted is None:
                    continue
                for finding in accepted:
                    collected[finding.finding_id] = finding
                    request_findings.setdefault(
                        request.request_id, []).append(finding.finding_id)

        # Update every dispatched request with the findings collected for it.
        for request in requests:
            entry = run.seen.get(request.request_id)
            if entry is not None and entry.status == "DISPATCHED":
                run.seen[request.request_id] = dataclasses.replace(
                    entry, status="DONE",
                    finding_ids=tuple(sorted(set(
                        request_findings.get(request.request_id, ())))))

        new_inventory = self._updated_inventory(run.model, collected)
        new_finding_count = len([
            item for item in collected.values()
            if item.finding_id not in {
                existing.finding_id for existing in run.model.findings}])
        prospective_events = new_finding_count + len(round_events)
        if (prospective_events > self.max_events_per_round
                or len(run.model.events) + prospective_events > self.max_total_events):
            run.refusals.append(CoordinatorRefusal(
                code="EVENT_LIMIT_EXCEEDED",
                statement=(
                    f"the round would add {prospective_events} events; the "
                    "round event bound was exceeded."),
                entity_id=requests[0].entity_id if requests else None))
            run.budget_stopped = True
            run.stop_detail = "event limit"
            return

        result: RoundResult = apply_investigation_round(
            run.model,
            findings=tuple(collected.values()),
            events=tuple(round_events),
            evidence_inventory=new_inventory)
        run.findings_applied += len(result.applied_finding_ids)
        run.events_recorded += len(result.new_events)
        run.model = result.model

        progress_changed = (
            _progress_signature(old_model) != _progress_signature(run.model))
        enqueued = self._enqueue_dependents(
            run, old_model, result, collected)
        if enqueued or progress_changed:
            run.no_progress_rounds = 0
        else:
            run.no_progress_rounds += 1

    def _refuse_round_request(
        self,
        run: _Run,
        request: InvestigationRequest,
        code: str,
        statement: str,
        round_events: list[RoundEvent],
        *,
        seen_status: str | None = None,
    ) -> None:
        run.refusals.append(CoordinatorRefusal(
            code=code, statement=statement,
            request_id=request.request_id,
            entity_id=request.entity_id, field=request.field))
        if seen_status is not None:
            run.seen[request.request_id] = SeenRequest(
                request_id=request.request_id,
                work_key=(),
                status=seen_status,
                round=run.rounds,
                refusal_code=code)
        round_events.append(RoundEvent(
            kind=EVENT_REQUEST, actor="COORD", payload={
                "request_id": request.request_id,
                "entity_id": request.entity_id,
                "field": request.field,
                "refused": True,
                "code": code,
                "statement": statement,
            }))

    # ------------------------------------------------------------- validation
    def _validate_evidence(
        self,
        evidence: InvestigationEvidence,
        model: ProjectModel,
    ) -> None:
        if not isinstance(evidence, InvestigationEvidence):
            raise InvestigationRefused(
                "EVIDENCE_INVALID",
                "the evidence provider must return InvestigationEvidence.")
        if evidence.project_revision != model.revision:
            raise InvestigationRefused(
                "STALE_EVIDENCE",
                f"evidence revision {evidence.project_revision} is not the "
                f"model revision {model.revision}.")
        for address in evidence.addresses:
            address.admit(registry=self.source_registry)

    def _validate_dispatch_findings(
        self,
        run: _Run,
        request: InvestigationRequest,
        engine_id: str,
        result: Sequence[Finding],
        collected: dict[str, Finding],
        round_events: list[RoundEvent],
    ) -> tuple[Finding, ...] | None:
        findings = tuple(result)
        result_ids = {item.finding_id for item in findings}
        known_ids = (
            {item.finding_id for item in run.model.findings}
            | set(collected) | result_ids)
        accepted: list[Finding] = []
        for finding in findings:
            if not isinstance(finding, Finding):
                raise InvestigationRefused(
                    "FINDING_INVALID",
                    f"engine {engine_id!r} returned a non-Finding.")
            if finding.authority_class not in ENGINE_FINDING_AUTHORITIES:
                self._record_dispatch_refusal(
                    run, request, engine_id, "FINDING_AUTHORITY_FORBIDDEN",
                    "the engine emitted a non-engine authority class.",
                    round_events)
                return None
            if finding.superseded_by is not None:
                self._record_dispatch_refusal(
                    run, request, engine_id, "SUPERSEDED_FINDING",
                    "the engine returned an already-superseded finding.",
                    round_events)
                return None
            for input_id in finding.input_finding_ids:
                if input_id not in known_ids:
                    self._record_dispatch_refusal(
                        run, request, engine_id, "UNKNOWN_INPUT_FINDING",
                        f"the finding names unknown input {input_id!r}.",
                        round_events)
                    return None
            for superseded_id in finding.supersedes:
                old = next(
                    (item for item in run.model.findings
                     if item.finding_id == superseded_id), None)
                if old is None:
                    self._record_dispatch_refusal(
                        run, request, engine_id, "UNKNOWN_SUPERSEDED_FINDING",
                        f"the finding supersedes unknown {superseded_id!r}.",
                        round_events)
                    return None
                if old.entity_id != finding.entity_id or (
                        old.field != finding.field):
                    self._record_dispatch_refusal(
                        run, request, engine_id, "SUPERSESSION_SCOPE_MISMATCH",
                        "a finding may supersede only the same entity/field.",
                        round_events)
                    return None
                if (old.engine_id != finding.engine_id
                        or old.engine_version != finding.engine_version):
                    self._record_dispatch_refusal(
                        run, request, engine_id,
                        "CROSS_ENGINE_SUPERSESSION_FORBIDDEN",
                        "a finding may supersede only a finding from the same "
                        "engine.", round_events)
                    return None
                if old.superseded_by is not None:
                    self._record_dispatch_refusal(
                        run, request, engine_id, "ALREADY_SUPERSEDED",
                        f"finding {superseded_id!r} is already superseded.",
                        round_events)
                    return None
                if superseded_id in result_ids or superseded_id in collected:
                    self._record_dispatch_refusal(
                        run, request, engine_id, "SAME_BATCH_SUPERSESSION",
                        "same-batch supersession is not supported.",
                        round_events)
                    return None
            for address in finding.evidence:
                address.admit()
                if run.model.evidence_inventory.entries:
                    entry = run.model.evidence_inventory.entry_for(address)
                    if entry is None:
                        self._record_dispatch_refusal(
                            run, request, engine_id,
                            "EVIDENCE_NOT_IN_INVENTORY",
                            f"evidence {address.address_id!r} is not in the "
                            "current inventory.", round_events)
                        return None
                    if entry.state == "NOT_PRESENT":
                        self._record_dispatch_refusal(
                            run, request, engine_id, "EVIDENCE_STATE_CONFLICT",
                            f"evidence {address.address_id!r} is NOT_PRESENT.",
                            round_events)
                        return None
            existing = next(
                (item for item in run.model.findings
                 if item.finding_id == finding.finding_id), None)
            if existing is not None:
                if existing != finding:
                    raise InvestigationRefused(
                        "DUPLICATE_FINDING_ID",
                        "a returned finding collides with an existing finding "
                        "of different content.")
                continue
            previous = collected.get(finding.finding_id)
            if previous is not None:
                if previous != finding:
                    raise InvestigationRefused(
                        "DUPLICATE_FINDING_ID",
                        "two engines returned different findings with one id.")
                continue
            accepted.append(finding)
        return tuple(sorted(accepted, key=lambda item: item.finding_id))

    def _record_dispatch_refusal(
        self,
        run: _Run,
        request: InvestigationRequest,
        engine_id: str,
        code: str,
        statement: str,
        round_events: list[RoundEvent],
    ) -> None:
        run.refusals.append(CoordinatorRefusal(
            code=code, statement=statement,
            request_id=request.request_id, engine_id=engine_id,
            entity_id=request.entity_id, field=request.field))
        round_events.append(RoundEvent(
            kind=EVENT_REQUEST, actor="COORD", payload={
                "request_id": request.request_id,
                "engine_id": engine_id,
                "entity_id": request.entity_id,
                "field": request.field,
                "refused": True,
                "code": code,
                "statement": statement,
            }))

    # ------------------------------------------------------------- inventory
    def _updated_inventory(
        self,
        model: ProjectModel,
        collected: Mapping[str, Finding],
    ) -> EvidenceInventory:
        inventory = model.evidence_inventory
        if not inventory.entries:
            return inventory
        entries = {
            item.address.address_id: item for item in inventory.entries}
        for finding in sorted(
                collected.values(), key=lambda item: item.finding_id):
            for address in finding.evidence:
                entry = entries.get(address.address_id)
                if entry is None or entry.state == "NOT_PRESENT":
                    continue
                engine_ids = set(
                    item for item in (entry.examined_by or "").split("; ")
                    if item)
                engine_ids.add(finding.engine_id)
                finding_ids = set(entry.finding_ids) | {finding.finding_id}
                entries[address.address_id] = EvidenceInventoryEntry(
                    address=entry.address,
                    state="EXAMINED",
                    examined_by="; ".join(sorted(engine_ids)),
                    finding_ids=tuple(sorted(finding_ids)),
                    note=entry.note)
        return EvidenceInventory(tuple(sorted(
            entries.values(), key=lambda item: item.address.address_id)))

    # ------------------------------------------------------------ dependency
    def _enqueue_dependents(
        self,
        run: _Run,
        old_model: ProjectModel,
        result: RoundResult,
        collected: Mapping[str, Finding],
    ) -> bool:
        index = DependencyIndex.from_drivers_and_model(
            self.driver_registry.drivers, run.model)
        field_sources: dict[tuple[str, str], set[str]] = {}
        finding_sources: dict[tuple[str, str], set[str]] = {}
        for entity_id, source_field in result.changed_fields:
            for dependent in index.dependents_of_field(
                    entity_id, source_field):
                field_sources.setdefault(
                    (entity_id, dependent), set()).add(source_field)
        for superseded_id in result.superseded_finding_ids:
            for entity_id, dependent in index.dependents_of_finding(
                    superseded_id):
                finding_sources.setdefault(
                    (entity_id, dependent), set()).add(superseded_id)

        enqueued = False
        for entity_id, field_name in sorted(
                set(field_sources) | set(finding_sources)):
            if run.budget_stopped:
                break
            parent: InvestigationRequest | None = None
            causation: set[str] = set()
            for source_field in sorted(
                    field_sources.get((entity_id, field_name), ())):
                candidate = self._parent_for_change(
                    run, old_model, result, collected,
                    entity_id, source_field)
                if parent is None and candidate is not None:
                    parent = candidate
                causation.update(self._causation_for_change(
                    old_model, result, collected, entity_id, source_field))
            for superseded_id in sorted(
                    finding_sources.get((entity_id, field_name), ())):
                candidate = self._parent_for_superseded(
                    run, old_model, superseded_id)
                if parent is None and candidate is not None:
                    parent = candidate
                causation.update(self._causation_for_superseded(
                    old_model, result, collected, superseded_id))
            question = (
                f"Re-investigate {field_name} after a dependency change "
                f"({', '.join(sorted(causation)) or 'material field change'}).")
            run.target_fields.add((entity_id, field_name))
            request = InvestigationRequest(
                project_id=run.model.project_id,
                entity_id=entity_id,
                field=field_name,
                question=question,
                reason=REQUEST_DEPENDENCY,
                project_revision=run.model.revision,
                parent_request_id=parent.request_id if parent else None,
                causation_ids=tuple(sorted(causation)),
                priority=parent.priority if parent else 50,
                budget=self.budget)
            if self._accept_request(run, request, initial=False):
                enqueued = True
        return enqueued

    def _parent_for_superseded(
        self,
        run: _Run,
        old_model: ProjectModel,
        superseded_id: str,
    ) -> InvestigationRequest | None:
        old = next(
            (item for item in old_model.findings
             if item.finding_id == superseded_id), None)
        if old is None:
            return None
        return run.request_registry.get(old.request_id)

    def _causation_for_superseded(
        self,
        old_model: ProjectModel,
        result: RoundResult,
        collected: Mapping[str, Finding],
        superseded_id: str,
    ) -> tuple[str, ...]:
        values = {superseded_id}
        for finding in collected.values():
            if superseded_id in finding.supersedes:
                values.add(finding.finding_id)
        return tuple(sorted(values))

    def _parent_for_change(
        self,
        run: _Run,
        old_model: ProjectModel,
        result: RoundResult,
        collected: Mapping[str, Finding],
        entity_id: str,
        field_name: str,
    ) -> InvestigationRequest | None:
        applied = sorted(
            (item for item in collected.values()
             if item.entity_id == entity_id and item.field == field_name),
            key=lambda item: item.finding_id)
        if applied:
            return run.request_registry.get(applied[0].request_id)
        for superseded_id in result.superseded_finding_ids:
            old = next(
                (item for item in old_model.findings
                 if item.finding_id == superseded_id
                 and item.entity_id == entity_id
                 and item.field == field_name), None)
            if old is not None:
                return run.request_registry.get(old.request_id)
        return None

    def _causation_for_change(
        self,
        old_model: ProjectModel,
        result: RoundResult,
        collected: Mapping[str, Finding],
        entity_id: str,
        field_name: str,
    ) -> tuple[str, ...]:
        values: set[str] = {
            item.finding_id for item in collected.values()
            if item.entity_id == entity_id and item.field == field_name}
        for superseded_id in result.superseded_finding_ids:
            old = next(
                (item for item in old_model.findings
                 if item.finding_id == superseded_id
                 and item.entity_id == entity_id
                 and item.field == field_name), None)
            if old is not None:
                values.add(superseded_id)
                for new in collected.values():
                    if superseded_id in new.supersedes:
                        values.add(new.finding_id)
        return tuple(sorted(values))

    # --------------------------------------------------------------- work key
    def _work_key(
        self,
        run: _Run,
        request: InvestigationRequest,
        evidence: InvestigationEvidence,
        capable: Sequence[Any],
    ) -> tuple[Any, ...]:
        field = _get_field(run.model, request.entity_id, request.field)
        return (
            request.entity_id,
            request.field,
            request.reason,
            tuple(request.required_evidence),
            tuple(sorted(request.causation_ids)),
            evidence.digest,
            _material_signature(field),
            tuple(sorted(
                item.capability.engine_id for item in capable)),
            tuple(sorted(
                (item.capability.engine_id, item.capability.engine_version)
                for item in capable)),
        )

    def _work_key_seen(
        self,
        run: _Run,
        work_key: tuple[Any, ...],
        request_id: str,
    ) -> bool:
        return any(
            item.request_id != request_id
            and item.status in ("DISPATCHED", "DONE", "REFUSED", "SKIPPED")
            and item.work_key == work_key
            for item in run.seen.values())

    # --------------------------------------------------------------- new work
    def _enqueue_new_evidence_requests(self, run: _Run) -> bool:
        if self._evidence_exhausted(run):
            return False
        digest = (
            run.last_evidence.digest if run.last_evidence is not None
            else "NO_EVIDENCE")
        enqueued = False
        for entity_id, field_name in sorted(run.target_fields):
            if run.budget_stopped:
                break
            field = _get_field(run.model, entity_id, field_name)
            if field is not None and field.status in DECIDED_STATUSES:
                continue
            if field is not None and field.status in (
                    CONFLICTED, ENGINEERING_APPROVAL_REQUIRED):
                continue
            parent = self._latest_request_for(run, entity_id, field_name)
            state = _material_signature(field)
            request = InvestigationRequest(
                project_id=run.model.project_id,
                entity_id=entity_id,
                field=field_name,
                question=(
                    f"Re-investigate {field_name} with admitted evidence "
                    f"snapshot {digest[:12]} and field state {state}."),
                reason=REQUEST_NEW_EVIDENCE,
                project_revision=run.model.revision,
                parent_request_id=parent.request_id if parent else None,
                causation_ids=self._active_finding_ids(
                    run.model, entity_id, field_name),
                priority=parent.priority if parent else 50,
                budget=self.budget)
            if self._accept_request(run, request, initial=False):
                enqueued = True
        return enqueued

    def _latest_request_for(
        self, run: _Run, entity_id: str, field_name: str,
    ) -> InvestigationRequest | None:
        matches = [
            item for item in run.request_registry.values()
            if item.entity_id == entity_id and item.field == field_name]
        if not matches:
            return None
        return sorted(
            matches,
            key=lambda item: (
                item.project_revision, item.request_id))[-1]

    def _active_finding_ids(
        self, model: ProjectModel, entity_id: str, field_name: str,
    ) -> tuple[str, ...]:
        return tuple(sorted(
            item.finding_id for item in model.findings
            if item.entity_id == entity_id
            and item.field == field_name
            and item.superseded_by is None))

    # ------------------------------------------------------------ termination
    def _classify_outcomes(
        self, run: _Run,
    ) -> tuple[tuple[str, str, str], ...]:
        outcomes: list[tuple[str, str, str]] = []
        for entity_id, field_name in sorted(run.target_fields):
            field = _get_field(run.model, entity_id, field_name)
            status = field.status if field is not None else NOT_ESTABLISHED
            key = (entity_id, field_name)
            if status in DECIDED_STATUSES:
                outcome = "RESOLVED"
            elif status == CONFLICTED:
                outcome = "CONTRADICTED"
            elif status == ENGINEERING_APPROVAL_REQUIRED:
                outcome = "ESCALATED"
            elif key in run.no_capable_fields and key not in run.dispatched_fields:
                outcome = "EVIDENCE_EXHAUSTED"
            elif self._evidence_exhausted(run) and not run.budget_stopped:
                outcome = "EVIDENCE_EXHAUSTED"
            else:
                outcome = "BUDGET_EXHAUSTED"
            outcomes.append((entity_id, field_name, outcome))
        return tuple(sorted(outcomes))

    def _stop_reason(
        self,
        outcomes: Sequence[tuple[str, str, str]],
        run: _Run,
    ) -> str:
        values = [item[2] for item in outcomes]
        if run.budget_stopped and "BUDGET_EXHAUSTED" in values:
            return "BUDGET_EXHAUSTED"
        if "CONTRADICTED" in values:
            return "CONTRADICTED"
        if "ESCALATED" in values:
            return "ESCALATED"
        if values and all(item == "RESOLVED" for item in values):
            return "RESOLVED"
        if "EVIDENCE_EXHAUSTED" in values and (
                "BUDGET_EXHAUSTED" not in values):
            return "EVIDENCE_EXHAUSTED"
        return "BUDGET_EXHAUSTED"

    def _evidence_exhausted(self, run: _Run) -> bool:
        if run.last_evidence is None:
            return False
        if run.last_evidence.evidence_complete:
            return True
        inventory = run.model.evidence_inventory
        return bool(inventory.entries) and inventory.is_exhausted

    def _record_outcome_events(
        self,
        run: _Run,
        outcomes: Sequence[tuple[str, str, str]],
    ) -> None:
        events: list[RoundEvent] = []
        for entity_id, field_name, outcome in sorted(outcomes):
            if outcome == "RESOLVED":
                reason = "the field is decided."
            elif outcome == "CONTRADICTED":
                reason = "conflicting findings remain; no winner is chosen."
            elif outcome == "ESCALATED":
                reason = "engineering approval is required."
            elif outcome == "EVIDENCE_EXHAUSTED":
                key = (entity_id, field_name)
                reason = (
                    "no capable engine and no admitted evidence path."
                    if key in run.no_capable_fields
                    and key not in run.dispatched_fields
                    else "no unexamined admitted evidence remains.")
            else:
                reason = (
                    f"budget stop: {run.stop_detail}"
                    if run.stop_detail else "budget reached.")
            events.append(RoundEvent(
                kind=_OUTCOME_EVENT_KIND[outcome],
                actor="COORD",
                payload={
                    "entity_id": entity_id,
                    "field": field_name,
                    "outcome": outcome,
                    "reason": reason,
                }))
        if not events:
            return
        result = apply_investigation_round(
            run.model, events=tuple(events))
        run.model = result.model
        run.events_recorded += len(result.new_events)

    # ---------------------------------------------------------------- results
    def _build_state(self, run: _Run) -> CoordinatorState:
        return CoordinatorState(
            project_id=run.model.project_id,
            model=run.model,
            pending=tuple(run.pending.values()),
            seen=tuple(run.seen.values()),
            attempts_by_field=tuple(
                (entity, field, count)
                for (entity, field), count in run.attempts.items()),
            requests_by_entity=tuple(run.requests_by_entity.items()),
            requests_total=run.requests_total,
            rounds=run.rounds,
            dispatches=run.dispatches,
            no_progress_rounds=run.no_progress_rounds,
            refusals=tuple(run.refusals),
            dependency_index=DependencyIndex.from_drivers_and_model(
                self.driver_registry.drivers, run.model),
            target_fields=tuple(run.target_fields))

    def _build_run(
        self,
        run: _Run,
        stop_reason: str,
        outcomes: tuple[tuple[str, str, str], ...],
    ) -> InvestigationRun:
        state = self._build_state(run)
        return InvestigationRun(
            project_id=run.model.project_id,
            model=run.model,
            stop_reason=stop_reason,
            outcomes=outcomes,
            refusals=tuple(run.refusals),
            rounds=run.rounds,
            dispatches=run.dispatches,
            requests_enqueued=run.requests_total,
            findings_received=run.findings_received,
            findings_applied=run.findings_applied,
            events_recorded=run.events_recorded,
            state=state)

    def _record_budget_stop(self, run: _Run, detail: str) -> None:
        run.budget_stopped = True
        run.stop_detail = detail
        code = "NO_PROGRESS" if detail == "no_progress" else "BUDGET_EXHAUSTED"
        run.refusals.append(CoordinatorRefusal(
            code=code,
            statement=f"the coordinator stopped: {detail}."))
