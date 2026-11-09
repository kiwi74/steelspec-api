"""G1.6.3 — deterministic investigation coordinator tests."""
from __future__ import annotations

import dataclasses

import pytest

from app.cad_engine.a006_source_registry import DEFAULT_SOURCE_REGISTRY
from app.cad_engine.evidence_promotion import (
    AUTHORITY_CONFLICTED,
    AUTHORITY_ENGINEER_CONFIRMATION,
    AUTHORITY_MISSING,
    AUTHORITY_REFERRAL,
    AUTHORITY_SOURCE_SUPPORTED,
)
from app.cad_engine.field_evidence_status import (
    CONFLICTED,
    DERIVED,
    ENGINEERING_APPROVAL_REQUIRED,
    FACT,
    INFERENCE,
    NOT_ESTABLISHED,
    UNRESOLVED,
)
from app.cad_engine.investigation_contracts import (
    REQUEST_CHALLENGE,
    REQUEST_DEPENDENCY,
    REQUEST_MISSING,
    REQUEST_NEW_EVIDENCE,
    REQUEST_REASONS,
    EngineCapability,
    EvidenceAddress,
    Finding,
    InvestigationBudget,
    InvestigationRefused,
    InvestigationRequest,
)
from app.cad_engine.investigation_coordinator import (
    InvestigationCoordinator,
    InvestigationRun,
)
from app.cad_engine.investigation_invocation import (
    EngineDescriptor,
    InvestigationEvidence,
)
from app.cad_engine.project_structural_model import (
    EvidenceInventory,
    EvidenceInventoryEntry,
    ProjectEntity,
    ProjectModel,
    apply_finding,
)

REGISTERED = DEFAULT_SOURCE_REGISTRY.by_id("a006-design-structural-38958")
assert REGISTERED is not None

_STATUSES = (
    FACT, DERIVED, INFERENCE, UNRESOLVED, NOT_ESTABLISHED,
    CONFLICTED, ENGINEERING_APPROVAL_REQUIRED)
_AUTHORITY = {
    FACT: AUTHORITY_SOURCE_SUPPORTED,
    DERIVED: AUTHORITY_SOURCE_SUPPORTED,
    INFERENCE: AUTHORITY_SOURCE_SUPPORTED,
    UNRESOLVED: AUTHORITY_REFERRAL,
    NOT_ESTABLISHED: AUTHORITY_MISSING,
    CONFLICTED: AUTHORITY_CONFLICTED,
    ENGINEERING_APPROVAL_REQUIRED: AUTHORITY_REFERRAL,
}


def _address(**overrides):
    values = dict(
        source_id=REGISTERED.source_id,
        file_name=REGISTERED.file_name,
        role=REGISTERED.role,
        content_sha256=REGISTERED.content_sha256,
        drawing_number="S101",
        page_number=4,
        revision="F")
    values.update(overrides)
    return EvidenceAddress(**values)


def _model(*, revision=0, inventory=None, findings=(), events=()):
    return ProjectModel(
        project_id="P1",
        revision=revision,
        entities=(
            ProjectEntity(entity_id="B17", entity_type="MEMBER"),
            ProjectEntity(entity_id="ST2", entity_type="FEATURE"),
        ),
        evidence_inventory=inventory or EvidenceInventory(),
        findings=tuple(findings),
        events=tuple(events))


def _request(
    field="section",
    *,
    reason=REQUEST_MISSING,
    revision=0,
    priority=50,
    request_id="",
    parent=None,
    causation=(),
    allowed=(),
    entity_id="B17",
    question=None,
    budget=None,
):
    return InvestigationRequest(
        project_id="P1",
        entity_id=entity_id,
        field=field,
        question=question or f"What is {field}?",
        reason=reason,
        project_revision=revision,
        request_id=request_id,
        parent_request_id=parent,
        causation_ids=tuple(causation),
        priority=priority,
        allowed_engine_ids=tuple(allowed),
        budget=budget or InvestigationBudget())


def _finding(
    request,
    *,
    field=None,
    status=FACT,
    value="250x250x8 SHS",
    unit=None,
    engine_id="A",
    engine_version="1.0",
    authority=None,
    evidence=None,
    **overrides,
):
    field = field or request.field
    if authority is None:
        authority = _AUTHORITY[status]
    if evidence is None:
        evidence = () if status == NOT_ESTABLISHED else (_address(),)
    return Finding(
        project_id=request.project_id,
        entity_id=request.entity_id,
        field=field,
        status=status,
        authority_class=authority,
        engine_id=engine_id,
        engine_version=engine_version,
        project_revision=request.project_revision,
        value=value,
        unit=unit,
        request_id=request.request_id,
        evidence=evidence,
        statement=f"{engine_id} finding for {field}",
        **overrides)


def _capability(engine_id, fields):
    return EngineCapability(
        engine_id=engine_id,
        engine_version="1.0",
        entity_types=("MEMBER", "FEATURE"),
        fields=tuple(fields),
        request_kinds=REQUEST_REASONS,
        finding_kinds=_STATUSES,
        authority_class=AUTHORITY_SOURCE_SUPPORTED,
        pure=True,
        deterministic=True)


class FakeDriver:
    def __init__(self, engine_id, fields, function, dependencies=None):
        self.descriptor = EngineDescriptor(
            capability=_capability(engine_id, fields),
            dependencies=dependencies or {})
        self._function = function
        self.calls = []

    def investigate(self, request, model, evidence):
        self.calls.append((request, evidence.digest))
        return self._function(request, model, evidence)


class StaticProvider:
    def __init__(
        self,
        *,
        addresses=None,
        inputs=None,
        complete=False,
        tag="stable",
    ):
        self.addresses = tuple(addresses or (_address(),))
        self.inputs = inputs or {}
        self.complete = complete
        self.tag = tag
        self.calls = []

    def evidence_for(self, requests, model):
        self.calls.append((tuple(item.request_id for item in requests),
                           model.revision))
        return InvestigationEvidence(
            project_revision=model.revision,
            addresses=self.addresses,
            engine_inputs={"__tag__": {"value": self.tag}, **self.inputs},
            evidence_complete=self.complete)


def _run(driver, provider, model, requests, *, budget=None, **limits):
    coordinator = InvestigationCoordinator(
        (driver,), provider, budget=budget, **limits)
    return coordinator.run(model, requests)


def _fact_function(engine_id):
    def function(request, model, evidence):
        return (_finding(
            request, engine_id=engine_id,
            value=f"{request.field}-value"),)
    return function


# --------------------------------------------------------------------------------------
# Initial validation and queue order
# --------------------------------------------------------------------------------------
def test_deterministic_queue_order():
    driver = FakeDriver(
        "A", ("a", "b"), _fact_function("A"))
    run = _run(
        driver, StaticProvider(), _model(),
        [_request("a", priority=10), _request("b", priority=90)])
    assert [item[0].field for item in driver.calls] == ["b", "a"]
    assert run.stop_reason == "RESOLVED"
    assert run.outcomes == (
        ("B17", "a", "RESOLVED"),
        ("B17", "b", "RESOLVED"))


def test_duplicate_initial_request_is_skipped():
    driver = FakeDriver("A", ("section",), _fact_function("A"))
    request = _request()
    run = _run(driver, StaticProvider(), _model(), [request, request])
    assert run.requests_enqueued == 1
    assert len(driver.calls) == 1
    assert run.stop_reason == "RESOLVED"


def test_conflicting_duplicate_request_id_is_refused():
    first = _request(allowed=("A",), request_id="R1")
    second = _request(allowed=("B",), request_id="R1")
    driver = FakeDriver("A", ("section",), _fact_function("A"))
    with pytest.raises(InvestigationRefused) as exc:
        _run(driver, StaticProvider(), _model(), [first, second])
    assert exc.value.code == "REQUEST_ID_CONFLICT"


def test_stale_initial_request_is_refused():
    driver = FakeDriver("A", ("section",), _fact_function("A"))
    with pytest.raises(InvestigationRefused) as exc:
        _run(
            driver, StaticProvider(), _model(),
            [_request(revision=1)])
    assert exc.value.code == "STALE_REQUEST"


def test_unknown_entity_is_refused():
    driver = FakeDriver("A", ("section",), _fact_function("A"))
    with pytest.raises(InvestigationRefused) as exc:
        _run(
            driver, StaticProvider(), _model(),
            [_request(entity_id="NOPE")])
    assert exc.value.code == "UNKNOWN_ENTITY"


def test_unsupported_request_reason_is_refused():
    driver = FakeDriver("A", ("section",), _fact_function("A"))
    with pytest.raises(InvestigationRefused) as exc:
        _run(
            driver, StaticProvider(), _model(),
            [_request(reason=REQUEST_CHALLENGE)])
    assert exc.value.code == "UNSUPPORTED_REQUEST_REASON"


def test_initial_request_ancestry_cycle_is_refused():
    first = _request(request_id="R1", parent="R2")
    second = _request(request_id="R2", parent="R1")
    driver = FakeDriver("A", ("section",), _fact_function("A"))
    with pytest.raises(InvestigationRefused) as exc:
        _run(driver, StaticProvider(), _model(), [first, second])
    assert exc.value.code == "REQUEST_CYCLE"


# --------------------------------------------------------------------------------------
# Dispatch, multi-engine application and duplicate work
# --------------------------------------------------------------------------------------
def test_multi_engine_findings_apply_atomically():
    first = FakeDriver(
        "A", ("section",),
        lambda request, model, evidence: (_finding(
            request, engine_id="A", value="250x250x8 SHS"),))
    second = FakeDriver(
        "B", ("section",),
        lambda request, model, evidence: (_finding(
            request, engine_id="B", value="250x250x8 SHS"),))
    coordinator = InvestigationCoordinator(
        (second, first), StaticProvider())
    run = coordinator.run(_model(), [_request()])
    field = run.model.field("B17", "section")
    assert field.status == FACT
    assert len(field.fact_finding_ids) == 2
    assert run.dispatches == 2
    assert run.findings_applied == 2
    assert run.rounds == 1
    assert run.model.revision == 2
    assert run.stop_reason == "RESOLVED"


def test_engine_order_is_deterministic():
    order = []

    def function(engine_id):
        def inner(request, model, evidence):
            order.append(engine_id)
            return (_finding(request, engine_id=engine_id),)
        return inner

    coordinator = InvestigationCoordinator((
        FakeDriver("B", ("section",), function("B")),
        FakeDriver("A", ("section",), function("A")),
    ), StaticProvider())
    coordinator.run(_model(), [_request()])
    assert order == ["A", "B"]


def test_duplicate_work_is_skipped():
    driver = FakeDriver("A", ("section",), _fact_function("A"))
    first = _request(question="first question")
    second = _request(question="second question")
    run = _run(driver, StaticProvider(), _model(), [first, second])
    assert len(driver.calls) == 1
    assert run.dispatches == 1
    assert any(
        item.code == "DUPLICATE_WORK" for item in run.refusals)


def test_no_capable_engine_is_recorded():
    driver = FakeDriver("A", ("section",), _fact_function("A"))
    run = _run(driver, StaticProvider(), _model(), [_request("unknown")])
    assert run.stop_reason == "EVIDENCE_EXHAUSTED"
    assert run.outcomes == (("B17", "unknown", "EVIDENCE_EXHAUSTED"),)
    assert any(
        item.code == "NO_CAPABLE_ENGINE" for item in run.refusals)
    assert ("B17", "unknown", 1) in run.state.attempts_by_field


def test_no_capable_attempts_are_capped():
    driver = FakeDriver("A", ("section",), _fact_function("A"))
    budget = InvestigationBudget(
        max_attempts_per_field=1, no_progress_threshold=10)
    run = _run(
        driver, StaticProvider(), _model(),
        [_request("unknown", reason=REQUEST_MISSING),
         _request("unknown", reason=REQUEST_NEW_EVIDENCE)],
        budget=budget)
    assert run.state.attempts_by_field == (("B17", "unknown", 1),)
    assert any(
        item.code == "NO_CAPABLE_ENGINE" for item in run.refusals)
    assert any(
        item.code == "BUDGET_EXHAUSTED" for item in run.refusals)


# --------------------------------------------------------------------------------------
# Budgets
# --------------------------------------------------------------------------------------
def test_budget_attempts_per_field():
    driver = FakeDriver("A", ("section",), _fact_function("A"))
    budget = InvestigationBudget(
        max_attempts_per_field=1, max_rounds=3,
        max_requests_per_entity=20, max_total_requests=200,
        no_progress_threshold=10)
    run = _run(
        driver, StaticProvider(), _model(),
        [_request(reason=REQUEST_MISSING),
         _request(reason=REQUEST_NEW_EVIDENCE)],
        budget=budget)
    assert len(driver.calls) == 1
    assert any(
        item.code == "BUDGET_EXHAUSTED" for item in run.refusals)
    assert run.stop_reason == "RESOLVED"


def test_budget_rounds_preserves_pending():
    driver = FakeDriver(
        "A", ("section", "grade"), _fact_function("A"),
        dependencies={"grade": ("section",)})
    budget = InvestigationBudget(
        max_rounds=1, no_progress_threshold=10)
    run = _run(
        driver, StaticProvider(), _model(), [_request()], budget=budget)
    assert run.rounds == 1
    assert run.stop_reason == "BUDGET_EXHAUSTED"
    assert run.outcomes == (
        ("B17", "grade", "BUDGET_EXHAUSTED"),
        ("B17", "section", "RESOLVED"))
    assert len(run.state.pending) == 1
    assert run.state.pending[0].field == "grade"


def test_budget_requests_per_entity():
    driver = FakeDriver(
        "A", ("section", "grade"), _fact_function("A"),
        dependencies={"grade": ("section",)})
    budget = InvestigationBudget(
        max_requests_per_entity=1, no_progress_threshold=10)
    run = _run(
        driver, StaticProvider(), _model(), [_request()], budget=budget)
    assert any(
        item.code == "BUDGET_EXHAUSTED" for item in run.refusals)
    assert run.stop_reason == "BUDGET_EXHAUSTED"


def test_budget_total_requests():
    driver = FakeDriver(
        "A", ("section", "grade"), _fact_function("A"),
        dependencies={"grade": ("section",)})
    budget = InvestigationBudget(
        max_total_requests=1, no_progress_threshold=10)
    run = _run(
        driver, StaticProvider(), _model(), [_request()], budget=budget)
    assert any(
        item.code == "BUDGET_EXHAUSTED" for item in run.refusals)
    assert run.stop_reason == "BUDGET_EXHAUSTED"


# --------------------------------------------------------------------------------------
# No-progress and evidence exhaustion
# --------------------------------------------------------------------------------------
def _not_established_function(request, model, evidence):
    return (_finding(
        request, status=NOT_ESTABLISHED, value=None, evidence=()),)


def test_no_progress_stops():
    driver = FakeDriver(
        "A", ("section",), _not_established_function)
    budget = InvestigationBudget(
        max_rounds=5, no_progress_threshold=1)
    run = _run(
        driver, StaticProvider(complete=False), _model(), [_request()],
        budget=budget)
    assert any(item.code == "NO_PROGRESS" for item in run.refusals)
    assert run.stop_reason == "BUDGET_EXHAUSTED"
    assert run.outcomes == (("B17", "section", "BUDGET_EXHAUSTED"),)


def test_evidence_exhausted_when_snapshot_complete():
    driver = FakeDriver(
        "A", ("section",), _not_established_function)
    run = _run(
        driver, StaticProvider(complete=True), _model(), [_request()])
    assert run.stop_reason == "EVIDENCE_EXHAUSTED"
    assert run.outcomes == (("B17", "section", "EVIDENCE_EXHAUSTED"),)


def test_empty_inventory_without_complete_is_not_evidence_exhausted():
    driver = FakeDriver(
        "A", ("section",), _not_established_function)
    run = _run(
        driver, StaticProvider(complete=False), _model(), [_request()])
    assert run.stop_reason == "BUDGET_EXHAUSTED"
    assert run.outcomes == (("B17", "section", "BUDGET_EXHAUSTED"),)


def test_unexamined_inventory_is_not_evidence_exhausted():
    inventory = EvidenceInventory((
        EvidenceInventoryEntry(address=_address(), state="UNEXAMINED"),))
    driver = FakeDriver(
        "A", ("section",), _not_established_function)
    run = _run(
        driver, StaticProvider(complete=False),
        _model(inventory=inventory), [_request()])
    assert run.stop_reason == "BUDGET_EXHAUSTED"
    assert run.model.evidence_inventory.unexamined


# --------------------------------------------------------------------------------------
# Dependencies
# --------------------------------------------------------------------------------------
def test_dependency_invalidation_enqueues_once():
    driver = FakeDriver(
        "A", ("section", "grade"), _fact_function("A"),
        dependencies={"grade": ("section",)})
    request = _request()
    run = _run(driver, StaticProvider(), _model(), [request])
    assert len(driver.calls) == 2
    assert driver.calls[0][0].field == "section"
    assert driver.calls[1][0].field == "grade"
    assert driver.calls[1][0].reason == REQUEST_DEPENDENCY
    assert driver.calls[1][0].parent_request_id == request.request_id
    assert run.outcomes == (
        ("B17", "grade", "RESOLVED"),
        ("B17", "section", "RESOLVED"))
    assert run.rounds == 2


def test_no_dependency_without_material_change():
    prior_request = _request(revision=0)
    prior = _finding(
        prior_request, value="250x250x8 SHS", engine_id="PRIOR")
    base = apply_finding(_model(), prior)
    driver = FakeDriver(
        "A", ("section", "grade"),
        lambda request, model, evidence: (_finding(
            request, engine_id="A", value="250x250x8 SHS"),),
        dependencies={"grade": ("section",)})
    run = _run(
        driver, StaticProvider(), base, [_request(revision=1)])
    assert len(driver.calls) == 1
    assert driver.calls[0][0].field == "section"
    assert run.stop_reason == "RESOLVED"


def test_input_finding_dependency_invalidation():
    first_request = _request(revision=0)
    first = _finding(
        first_request, value="A", engine_id="A")
    model = apply_finding(_model(), first)
    dependent_request = _request("grade", revision=1)
    dependent = _finding(
        dependent_request, value="G", engine_id="PRIOR-GRADE",
        input_finding_ids=(first.finding_id,))
    model = apply_finding(model, dependent)

    def function(request, model, evidence):
        if request.field == "section":
            return (_finding(
                request, engine_id="A", value="A",
                supersedes=(first.finding_id,)),)
        return (_finding(
            request, field="grade", engine_id="A", value="G"),)

    driver = FakeDriver("A", ("section", "grade"), function)
    run = _run(
        driver, StaticProvider(), model,
        [_request("section", revision=2)])
    assert len(driver.calls) == 2
    assert driver.calls[1][0].field == "grade"
    assert driver.calls[1][0].reason == REQUEST_DEPENDENCY
    assert run.stop_reason == "RESOLVED"


# --------------------------------------------------------------------------------------
# Deterministic outcomes, stale findings, exceptions and limits
# --------------------------------------------------------------------------------------
def test_outcome_events_are_recorded():
    driver = FakeDriver("A", ("section",), _fact_function("A"))
    run = _run(driver, StaticProvider(), _model(), [_request()])
    assert run.model.outcome_for("B17", "section") == "RESOLVED"
    assert run.outcomes == (("B17", "section", "RESOLVED"),)


def test_stale_finding_from_driver_is_refused():
    driver = FakeDriver(
        "A", ("section",),
        lambda request, model, evidence: (_finding(
            dataclasses.replace(request, project_revision=0),
            engine_id="A"),))
    model = _model(revision=1)
    with pytest.raises(InvestigationRefused) as exc:
        _run(
            driver, StaticProvider(), model,
            [_request(revision=1)])
    assert exc.value.code == "FINDING_REVISION_MISMATCH"
    assert model.revision == 1


class _StaleProvider:
    def evidence_for(self, requests, model):
        return InvestigationEvidence(
            project_revision=max(model.revision - 1, 0))


def test_stale_evidence_provider_is_refused():
    driver = FakeDriver("A", ("section",), _fact_function("A"))
    coordinator = InvestigationCoordinator((driver,), _StaleProvider())
    with pytest.raises(InvestigationRefused) as exc:
        coordinator.run(_model(revision=1), [_request(revision=1)])
    assert exc.value.code == "STALE_EVIDENCE"
    assert driver.calls == []


def test_driver_authority_violation_is_refused():
    driver = FakeDriver(
        "A", ("section",),
        lambda request, model, evidence: (_finding(
            request, status=INFERENCE,
            authority=AUTHORITY_ENGINEER_CONFIRMATION),))
    with pytest.raises(InvestigationRefused) as exc:
        _run(driver, StaticProvider(), _model(), [_request()])
    assert exc.value.code == "FINDING_AUTHORITY_FORBIDDEN"


def test_unexpected_exception_propagates():
    driver = FakeDriver(
        "A", ("section",),
        lambda request, model, evidence: (_ for _ in ()).throw(
            RuntimeError("boom")))
    model = _model()
    with pytest.raises(RuntimeError):
        _run(driver, StaticProvider(), model, [_request()])
    assert model.revision == 0


def test_finding_limit_exceeded():
    driver = FakeDriver(
        "A", ("section",),
        lambda request, model, evidence: (
            _finding(request, engine_id="A", value="x"),
            _finding(request, engine_id="A", value="y")))
    run = _run(
        driver, StaticProvider(complete=True), _model(), [_request()],
        max_findings_per_dispatch=1)
    assert any(
        item.code == "FINDING_LIMIT_EXCEEDED" for item in run.refusals)
    assert run.stop_reason == "BUDGET_EXHAUSTED"


def test_event_limit_exceeded():
    driver = FakeDriver("A", ("section",), _fact_function("A"))
    run = _run(
        driver, StaticProvider(complete=True), _model(), [_request()],
        max_events_per_round=1)
    assert any(
        item.code == "EVENT_LIMIT_EXCEEDED" for item in run.refusals)
    assert run.stop_reason == "BUDGET_EXHAUSTED"


def test_total_event_limit_exceeded():
    driver = FakeDriver("A", ("section",), _fact_function("A"))
    run = _run(
        driver, StaticProvider(complete=True), _model(), [_request()],
        max_total_events=1)
    assert any(
        item.code == "EVENT_LIMIT_EXCEEDED" for item in run.refusals)
    assert run.stop_reason == "BUDGET_EXHAUSTED"


def test_max_dispatches_limit():
    driver = FakeDriver("A", ("section", "grade"), _fact_function("A"))
    coordinator = InvestigationCoordinator(
        (driver,), StaticProvider(), max_dispatches=1)
    run = coordinator.run(
        _model(),
        [_request("grade", priority=90), _request("section", priority=10)])
    assert run.dispatches == 1
    assert any(
        item.code == "BUDGET_EXHAUSTED" for item in run.refusals)
    assert run.stop_reason == "BUDGET_EXHAUSTED"
    assert run.outcomes == (
        ("B17", "grade", "RESOLVED"),
        ("B17", "section", "BUDGET_EXHAUSTED"))


def test_deterministic_repeated_runs_and_input_immutability():
    model = _model()
    before = model.as_mapping()

    def build():
        driver = FakeDriver("A", ("section",), _fact_function("A"))
        coordinator = InvestigationCoordinator(
            (driver,), StaticProvider())
        return coordinator.run(model, [_request()])

    first = build()
    second = build()
    assert isinstance(first, InvestigationRun)
    assert first.as_mapping() == second.as_mapping()
    assert model.as_mapping() == before
    assert model.revision == 0
