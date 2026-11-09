"""G1.6.2 — engine registry tests."""
from __future__ import annotations

import dataclasses
import json

import pytest

from app.cad_engine.a006_source_registry import DEFAULT_SOURCE_REGISTRY
from app.cad_engine.evidence_promotion import AUTHORITY_SOURCE_SUPPORTED
from app.cad_engine.engine_registry import (
    EngineRegistry,
    EngineRegistryRefused,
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
    REQUEST_CONFLICT,
    REQUEST_MISSING,
    REQUEST_REASONS,
    EngineCapability,
    EvidenceAddress,
    Finding,
    InvestigationRequest,
)
from app.cad_engine.project_structural_model import ProjectEntity, ProjectModel

REGISTERED = DEFAULT_SOURCE_REGISTRY.by_id("a006-design-structural-38958")
assert REGISTERED is not None


def _address():
    return EvidenceAddress(
        source_id=REGISTERED.source_id,
        file_name=REGISTERED.file_name,
        role=REGISTERED.role,
        content_sha256=REGISTERED.content_sha256,
        drawing_number="S101",
        page_number=4,
        revision="F")


def _capability(
    engine_id: str,
    *,
    fields=("section",),
    entity_types=("MEMBER",),
    request_kinds=REQUEST_REASONS,
    pure=True,
    deterministic=True,
    version="1.0",
):
    return EngineCapability(
        engine_id=engine_id,
        engine_version=version,
        entity_types=tuple(entity_types),
        fields=tuple(fields),
        request_kinds=tuple(request_kinds),
        finding_kinds=(
            FACT, DERIVED, INFERENCE, UNRESOLVED, NOT_ESTABLISHED,
            CONFLICTED, ENGINEERING_APPROVAL_REQUIRED),
        authority_class=AUTHORITY_SOURCE_SUPPORTED,
        pure=pure,
        deterministic=deterministic)


def _request(
    field="section",
    *,
    reason=REQUEST_MISSING,
    entity_id="B17",
    revision=0,
    allowed=(),
    project_id="P1",
):
    return InvestigationRequest(
        project_id=project_id,
        entity_id=entity_id,
        field=field,
        question="What is the field?",
        reason=reason,
        project_revision=revision,
        allowed_engine_ids=tuple(allowed))


def _model(*, entity_type="MEMBER", revision=0):
    return ProjectModel(
        project_id="P1",
        revision=revision,
        entities=(
            ProjectEntity(entity_id="B17", entity_type=entity_type),
        ))


def _finding(request, engine_id="A", version="1.0", **overrides):
    values = dict(
        project_id=request.project_id,
        entity_id=request.entity_id,
        field=request.field,
        status=FACT,
        authority_class=AUTHORITY_SOURCE_SUPPORTED,
        engine_id=engine_id,
        engine_version=version,
        project_revision=request.project_revision,
        value="250x250x8 SHS",
        request_id=request.request_id,
        evidence=(_address(),),
        statement="printed in the admitted design evidence",
    )
    values.update(overrides)
    return Finding(**values)


class FakePort:
    def __init__(self, capability, findings):
        self.capability = capability
        self._findings = tuple(findings)

    def investigate(self, request, model):
        return self._findings


# --------------------------------------------------------------------------------------
# Registry construction and lookup
# --------------------------------------------------------------------------------------
def test_registry_rejects_duplicate_engine_ids():
    capability = _capability("DUPLICATE")
    with pytest.raises(EngineRegistryRefused) as exc:
        EngineRegistry((
            FakePort(capability, ()),
            FakePort(capability, ()),
        ))
    assert exc.value.code == "DUPLICATE_ENGINE_ID"


def test_registry_requires_pure_and_deterministic_ports():
    with pytest.raises(EngineRegistryRefused) as exc:
        EngineRegistry((FakePort(_capability("A", pure=False), ()),))
    assert exc.value.code == "PORT_NOT_PURE"

    with pytest.raises(EngineRegistryRefused) as exc:
        EngineRegistry((FakePort(
            _capability("A", deterministic=False), ()),))
    assert exc.value.code == "PORT_NOT_DETERMINISTIC"


def test_registry_lookup_and_deterministic_ports_for():
    registry = EngineRegistry((
        FakePort(_capability("B"), ()),
        FakePort(_capability("A"), ()),
    ))
    assert registry.by_id("A").capability.engine_id == "A"
    assert registry.by_id("MISSING") is None

    request = _request()
    assert [
        port.capability.engine_id
        for port in registry.ports_for(request, entity_type="MEMBER")
    ] == ["A", "B"]
    assert registry.ports_for(
        _request(field="grade"), entity_type="MEMBER") == ()
    assert registry.ports_for(request, entity_type="FEATURE") == ()
    assert registry.ports_for(
        _request(allowed=("B",)), entity_type="FEATURE") == ()

    restricted = EngineRegistry((
        FakePort(_capability("A", request_kinds=(REQUEST_MISSING,)), ()),
    ))
    assert restricted.ports_for(
        _request(reason=REQUEST_CONFLICT), entity_type="MEMBER") == ()

    registry_with_conflict = EngineRegistry((
        FakePort(_capability("A", request_kinds=(REQUEST_CONFLICT,)), ()),
    ))
    assert registry_with_conflict.ports_for(
        _request(reason=REQUEST_MISSING), entity_type="MEMBER") == ()
    assert [
        port.capability.engine_id
        for port in registry_with_conflict.ports_for(
            _request(reason=REQUEST_CONFLICT), entity_type="MEMBER")
    ] == ["A"]


def test_registry_as_mapping_is_deterministic_and_json_serializable():
    registry = EngineRegistry((
        FakePort(_capability("B"), ()),
        FakePort(_capability("A"), ()),
    ))
    mapping = registry.as_mapping()
    assert mapping["schema"] == "steelspec-g1.6-engine-registry-1"
    assert mapping["port_count"] == 2
    assert [
        item["engine_id"] for item in mapping["ports"]] == ["A", "B"]
    json.dumps(mapping, sort_keys=True)
    assert mapping == registry.as_mapping()


# --------------------------------------------------------------------------------------
# Dispatch and validation
# --------------------------------------------------------------------------------------
def test_investigate_returns_valid_findings_without_mutating_model():
    request = _request()
    model = _model()
    finding = _finding(request)
    registry = EngineRegistry((
        FakePort(_capability("A"), (finding,)),
    ))
    before = model.as_mapping()
    result = registry.investigate("A", request, model)
    assert result == (finding,)
    assert model.as_mapping() == before
    assert model == _model()
    assert registry.investigate("A", request, model) == result


def test_investigate_rejects_mismatched_findings():
    request = _request()
    model = _model()
    base = _finding(request)
    cases = (
        ("FINDING_PROJECT_MISMATCH", {"project_id": "P2"}),
        ("FINDING_ENTITY_MISMATCH", {"entity_id": "OTHER"}),
        ("FINDING_FIELD_MISMATCH", {"field": "grade"}),
        ("FINDING_REVISION_MISMATCH", {"project_revision": 1}),
        ("FINDING_REQUEST_MISMATCH", {"request_id": "OTHER"}),
        ("FINDING_ENGINE_MISMATCH", {"engine_id": "B"}),
        ("FINDING_ENGINE_VERSION_MISMATCH", {"engine_version": "9.0"}),
    )
    for code, overrides in cases:
        bad = dataclasses.replace(base, **overrides)
        registry = EngineRegistry((
            FakePort(_capability("A"), (bad,)),
        ))
        with pytest.raises(EngineRegistryRefused) as exc:
            registry.investigate("A", request, model)
        assert exc.value.code == code, (code, exc.value.code)

    duplicate_registry = EngineRegistry((
        FakePort(_capability("A"), (base, base)),
    ))
    with pytest.raises(EngineRegistryRefused) as exc:
        duplicate_registry.investigate("A", request, model)
    assert exc.value.code == "DUPLICATE_FINDING_ID"

    invalid_registry = EngineRegistry((
        FakePort(_capability("A"), (object(),)),
    ))
    with pytest.raises(EngineRegistryRefused) as exc:
        invalid_registry.investigate("A", request, model)
    assert exc.value.code == "FINDING_INVALID"


def test_investigate_rejects_unknown_engine_and_incapable_requests():
    request = _request()
    model = _model()
    registry = EngineRegistry((
        FakePort(_capability(
            "A", request_kinds=(REQUEST_MISSING,)), (_finding(request),)),
    ))
    with pytest.raises(EngineRegistryRefused) as exc:
        registry.investigate("MISSING", request, model)
    assert exc.value.code == "ENGINE_NOT_REGISTERED"

    with pytest.raises(EngineRegistryRefused) as exc:
        registry.investigate("A", _request(field="grade"), model)
    assert exc.value.code == "ENGINE_FIELD_NOT_SUPPORTED"

    with pytest.raises(EngineRegistryRefused) as exc:
        registry.investigate(
            "A", _request(reason=REQUEST_CONFLICT), model)
    assert exc.value.code == "ENGINE_REQUEST_KIND_NOT_SUPPORTED"

    feature_model = _model(entity_type="FEATURE")
    with pytest.raises(EngineRegistryRefused) as exc:
        registry.investigate("A", request, feature_model)
    assert exc.value.code == "ENGINE_ENTITY_NOT_SUPPORTED"

    with pytest.raises(EngineRegistryRefused) as exc:
        registry.investigate(
            "A", _request(allowed=("B",)), model)
    assert exc.value.code == "ENGINE_NOT_ALLOWED"

    with pytest.raises(EngineRegistryRefused) as exc:
        registry.investigate("A", _request(revision=1), model)
    assert exc.value.code == "STALE_REQUEST"

    with pytest.raises(EngineRegistryRefused) as exc:
        registry.investigate(
            "A", _request(project_id="P2"), model)
    assert exc.value.code == "REQUEST_PROJECT_MISMATCH"

    with pytest.raises(EngineRegistryRefused) as exc:
        registry.investigate("A", _request(entity_id="OTHER"), model)
    assert exc.value.code == "UNKNOWN_ENTITY"


def test_registry_rejects_malformed_ports():
    class NoCapability:
        def investigate(self, request, model):
            return ()

    class NoInvestigate:
        capability = _capability("A")

    with pytest.raises(EngineRegistryRefused) as exc:
        EngineRegistry((NoCapability(),))
    assert exc.value.code == "PORT_CAPABILITY_INVALID"

    with pytest.raises(EngineRegistryRefused) as exc:
        EngineRegistry((NoInvestigate(),))
    assert exc.value.code == "PORT_INVESTIGATE_MISSING"
