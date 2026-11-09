"""G1.6.3 — refreshable engine invocation tests."""
from __future__ import annotations

import dataclasses
from types import MappingProxyType

import pytest

from app.cad_engine.a006_source_registry import DEFAULT_SOURCE_REGISTRY
from app.cad_engine.engine_registry import EngineRegistry, EngineRegistryRefused
from app.cad_engine.evidence_promotion import (
    AUTHORITY_ENGINEER_APPROVAL,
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
    REQUEST_MISSING,
    REQUEST_REASONS,
    EngineCapability,
    EvidenceAddress,
    Finding,
    InvestigationRefused,
    InvestigationRequest,
)
from app.cad_engine.investigation_invocation import (
    ENGINE_FINDING_AUTHORITIES,
    BoundDriverPort,
    BoundOutputDriver,
    EngineDescriptor,
    EngineDriverRegistry,
    InvestigationEvidence,
)
from app.cad_engine.project_structural_model import ProjectEntity, ProjectModel

REGISTERED = DEFAULT_SOURCE_REGISTRY.by_id("a006-design-structural-38958")
assert REGISTERED is not None

_STATUSES = (
    FACT, DERIVED, INFERENCE, UNRESOLVED, NOT_ESTABLISHED,
    CONFLICTED, ENGINEERING_APPROVAL_REQUIRED)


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


def _capability(
    engine_id="A",
    *,
    fields=("section",),
    authority=AUTHORITY_SOURCE_SUPPORTED,
    pure=True,
    deterministic=True,
    entity_types=("MEMBER",),
):
    return EngineCapability(
        engine_id=engine_id,
        engine_version="1.0",
        entity_types=tuple(entity_types),
        fields=tuple(fields),
        request_kinds=REQUEST_REASONS,
        finding_kinds=_STATUSES,
        authority_class=authority,
        pure=pure,
        deterministic=deterministic)


def _model(*, revision=0):
    return ProjectModel(
        project_id="P1",
        revision=revision,
        entities=(ProjectEntity(entity_id="B17", entity_type="MEMBER"),))


def _request(*, field="section", revision=0):
    return InvestigationRequest(
        project_id="P1",
        entity_id="B17",
        field=field,
        question=f"What is {field}?",
        reason=REQUEST_MISSING,
        project_revision=revision)


def _finding(
    request,
    *,
    engine_id="A",
    engine_version="1.0",
    status=FACT,
    value="250x250x8 SHS",
    authority=AUTHORITY_SOURCE_SUPPORTED,
    evidence=None,
    **overrides,
):
    if evidence is None:
        evidence = () if status == NOT_ESTABLISHED else (_address(),)
    values = dict(
        project_id=request.project_id,
        entity_id=request.entity_id,
        field=request.field,
        status=status,
        authority_class=authority,
        engine_id=engine_id,
        engine_version=engine_version,
        project_revision=request.project_revision,
        value=value,
        request_id=request.request_id,
        evidence=evidence,
        statement="evidence-backed finding")
    values.update(overrides)
    return Finding(**values)


class FakeDriver:
    def __init__(self, descriptor, function):
        self.descriptor = descriptor
        self._function = function
        self.calls = []

    def investigate(self, request, model, evidence):
        self.calls.append((request.request_id, evidence.digest))
        return self._function(request, model, evidence)


class StaticProvider:
    def __init__(self, *, addresses=None, inputs=None, complete=False):
        self.addresses = tuple(addresses or (_address(),))
        self.inputs = inputs or {}
        self.complete = complete
        self.calls = []

    def evidence_for(self, requests, model):
        self.calls.append((tuple(item.request_id for item in requests),
                           model.revision))
        return InvestigationEvidence(
            project_revision=model.revision,
            addresses=self.addresses,
            engine_inputs=self.inputs,
            evidence_complete=self.complete)


# --------------------------------------------------------------------------------------
# Descriptor and evidence validation
# --------------------------------------------------------------------------------------
def test_descriptor_requires_engine_capability():
    with pytest.raises(InvestigationRefused) as exc:
        EngineDescriptor(capability=object())
    assert exc.value.code == "ENGINE_DESCRIPTOR_INVALID"


def test_descriptor_rejects_non_engine_authority():
    with pytest.raises(InvestigationRefused) as exc:
        EngineDescriptor(capability=_capability(
            authority=AUTHORITY_ENGINEER_APPROVAL))
    assert exc.value.code == "ENGINE_AUTHORITY_FORBIDDEN"
    assert AUTHORITY_ENGINEER_APPROVAL not in ENGINE_FINDING_AUTHORITIES


def test_descriptor_rejects_non_pure_or_non_deterministic():
    with pytest.raises(InvestigationRefused) as exc:
        EngineDescriptor(capability=_capability(pure=False))
    assert exc.value.code == "ENGINE_NOT_PURE"
    with pytest.raises(InvestigationRefused) as exc:
        EngineDescriptor(capability=_capability(deterministic=False))
    assert exc.value.code == "ENGINE_NOT_DETERMINISTIC"


def test_descriptor_rejects_dependency_cycle():
    with pytest.raises(InvestigationRefused) as exc:
        EngineDescriptor(
            capability=_capability(fields=("a", "b")),
            dependencies={"a": ("b",), "b": ("a",)})
    assert exc.value.code == "DEPENDENCY_CYCLE"


def test_descriptor_rejects_string_dependency_values():
    with pytest.raises(InvestigationRefused) as exc:
        EngineDescriptor(
            capability=_capability(fields=("a", "b")),
            dependencies={"a": "b"})
    assert exc.value.code == "ENGINE_DESCRIPTOR_INVALID"


def test_evidence_digest_is_deterministic_and_immutable():
    first = InvestigationEvidence(
        project_revision=0,
        addresses=(_address(),),
        engine_inputs={"A": {"value": 1, "nested": {"x": [1, 2]}}},
        evidence_complete=True)
    second = InvestigationEvidence(
        project_revision=0,
        addresses=(_address(),),
        engine_inputs={"A": {"value": 1, "nested": {"x": [1, 2]}}},
        evidence_complete=True)
    assert first.digest == second.digest
    assert first.as_mapping() == second.as_mapping()
    assert first.as_mapping() == first.as_mapping()
    assert first.address_ids
    assert first.inputs_for("A")["value"] == 1
    with pytest.raises(TypeError):
        first.inputs_for("A")["value"] = 2
    with pytest.raises(TypeError):
        first.inputs_for("A")["nested"]["x"] = (3,)


def test_evidence_rejects_unadmitted_address():
    with pytest.raises(InvestigationRefused):
        InvestigationEvidence(
            project_revision=0,
            addresses=(_address(source_id="not-registered"),))


def test_evidence_rejects_invalid_revision_and_digest():
    with pytest.raises(InvestigationRefused) as exc:
        InvestigationEvidence(project_revision=-1)
    assert exc.value.code == "EVIDENCE_REVISION_INVALID"
    valid = InvestigationEvidence(project_revision=0, addresses=(_address(),))
    with pytest.raises(InvestigationRefused) as exc:
        InvestigationEvidence(
            project_revision=0,
            addresses=(_address(),),
            digest="0" * 64)
    assert exc.value.code == "EVIDENCE_DIGEST_MISMATCH"
    assert valid.digest


# --------------------------------------------------------------------------------------
# Driver registry and static capability selection
# --------------------------------------------------------------------------------------
def test_engine_registry_rejects_duplicate_ids():
    driver = FakeDriver(
        EngineDescriptor(capability=_capability("A")),
        lambda request, model, evidence: (_finding(request),))
    with pytest.raises(EngineRegistryRefused) as exc:
        EngineDriverRegistry((driver, driver))
    assert exc.value.code == "DUPLICATE_ENGINE_ID"


def test_capability_selection_is_static_before_invocation():
    driver = FakeDriver(
        EngineDescriptor(capability=_capability("A", fields=("section",))),
        lambda request, model, evidence: (_finding(request),))
    registry = EngineDriverRegistry((driver,))
    matching = registry.drivers_for(_request(), entity_type="MEMBER")
    assert [item.descriptor.engine_id for item in matching] == ["A"]
    assert driver.calls == []
    assert registry.drivers_for(
        _request(field="grade"), entity_type="MEMBER") == ()
    assert registry.drivers_for(
        _request(), entity_type="FEATURE") == ()


def test_bound_driver_port_rejects_stale_evidence():
    model = _model(revision=1)
    request = _request(revision=1)
    evidence = InvestigationEvidence(
        project_revision=0, addresses=(_address(),))
    driver = FakeDriver(
        EngineDescriptor(capability=_capability("A")),
        lambda req, mdl, ev: (_finding(req),))
    port = BoundDriverPort(driver, evidence)
    with pytest.raises(EngineRegistryRefused) as exc:
        port.investigate(request, model)
    assert exc.value.code == "STALE_EVIDENCE"
    assert driver.calls == []


def test_refresh_driver_recomputes_from_current_evidence():
    def function(request, model, evidence):
        return (_finding(
            request,
            value=str(evidence.inputs_for("A")["value"])),)

    driver = FakeDriver(
        EngineDescriptor(capability=_capability("A")),
        function)
    registry = EngineDriverRegistry((driver,))
    model = _model()
    request = _request()
    first = InvestigationEvidence(
        project_revision=0, addresses=(_address(),),
        engine_inputs={"A": {"value": 1}})
    second = InvestigationEvidence(
        project_revision=0, addresses=(_address(),),
        engine_inputs={"A": {"value": 2}})
    first_result = EngineRegistry(registry.bind(first)).investigate(
        "A", request, model)
    second_result = EngineRegistry(registry.bind(second)).investigate(
        "A", request, model)
    assert first_result[0].value == "1"
    assert second_result[0].value == "2"
    assert first_result[0].finding_id != second_result[0].finding_id


def test_driver_output_authority_is_enforced():
    driver = FakeDriver(
        EngineDescriptor(capability=_capability("A")),
        lambda request, model, evidence: (_finding(
            request,
            status=INFERENCE,
            authority=AUTHORITY_ENGINEER_APPROVAL),))
    registry = EngineDriverRegistry((driver,))
    evidence = InvestigationEvidence(
        project_revision=0, addresses=(_address(),))
    port = registry.bind(evidence)[0]
    with pytest.raises(EngineRegistryRefused) as exc:
        port.investigate(_request(), _model())
    assert exc.value.code == "FINDING_AUTHORITY_FORBIDDEN"


class FakeBoundPort:
    def __init__(self, capability, finding):
        self.capability = capability
        self.finding = finding
        self.calls = 0

    def investigate(self, request, model):
        self.calls += 1
        return (self.finding,)


def test_bound_output_driver_refuses_a_new_revision():
    model = _model()
    request = _request()
    bound = FakeBoundPort(
        _capability("BOUND"), _finding(request, engine_id="BOUND"))
    driver = BoundOutputDriver(bound, bound_revision=0)
    evidence_zero = InvestigationEvidence(
        project_revision=0, addresses=(_address(),))
    assert driver.investigate(request, model, evidence_zero) == (
        bound.finding,)
    evidence_one = InvestigationEvidence(
        project_revision=1, addresses=(_address(),))
    next_request = _request(revision=1)
    with pytest.raises(EngineRegistryRefused) as exc:
        driver.investigate(next_request, _model(revision=1), evidence_one)
    assert exc.value.code == "STALE_EVIDENCE"
    assert bound.calls == 1


def test_registry_with_bound_driver_ports_validates_findings():
    driver = FakeDriver(
        EngineDescriptor(capability=_capability("A")),
        lambda request, model, evidence: (_finding(request),))
    evidence = InvestigationEvidence(
        project_revision=0, addresses=(_address(),))
    registry = EngineRegistry(EngineDriverRegistry((driver,)).bind(evidence))
    assert registry.ports_for(_request(), entity_type="MEMBER")
    result = registry.investigate("A", _request(), _model())
    assert result[0].status == FACT
    assert result[0].engine_id == "A"


def test_evidence_inputs_for_unknown_engine_is_empty():
    evidence = InvestigationEvidence(
        project_revision=0, engine_inputs={"A": {"value": 1}})
    assert dict(evidence.inputs_for("MISSING")) == {}
