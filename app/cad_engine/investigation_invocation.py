"""G1.6.3 — refreshable engine invocation and evidence snapshots.

This module is the additive invocation layer required by the G1.6.3 assessment.
It does not change the G1.6.1 contracts, the G1.6.2 registry, or the five bound
G1.6.2 adapters.  It gives a coordinator three things those modules deliberately
do not provide:

  * a static ``EngineDescriptor`` declared before any engine output exists;
  * an immutable, revision-bound ``InvestigationEvidence`` snapshot carrying a
    deterministic content digest; and
  * an ``InvestigationEngine`` driver protocol that receives that snapshot and
    invokes a pure engine afresh.

``EngineDriverRegistry`` validates descriptors and dependency graphs.  ``bind``
turns each driver into an ``EnginePort`` (``BoundDriverPort``) for exactly one
evidence snapshot, so the existing ``EngineRegistry`` can still perform
capability selection, single-port dispatch and finding validation unchanged.

The five G1.6.2 adapters remain translators.  A driver may reuse them to turn a
fresh engine output into findings, but a bound-output adapter is never a refresh
engine: ``BoundOutputDriver`` carries its bound revision and refuses evidence
from any other revision.

No approval, fabrication permission, challenge, escalation, persistence or I/O
is introduced here.
"""
from __future__ import annotations

import dataclasses
import hashlib
from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import Any, Protocol, runtime_checkable

from app.cad_engine.a006_source_registry import (
    DEFAULT_SOURCE_REGISTRY,
    SourceRegistry,
)
from app.cad_engine.engine_registry import EnginePort, EngineRegistryRefused
from app.cad_engine.evidence_promotion import (
    AUTHORITY_CONFLICTED,
    AUTHORITY_DERIVED,
    AUTHORITY_MISSING,
    AUTHORITY_REFERRAL,
    AUTHORITY_SOURCE_SUPPORTED,
)
from app.cad_engine.investigation_contracts import (
    AUTHORITY_VERIFICATION,
    ENTITY_TYPES,
    FIELD_STATUSES,
    EngineCapability,
    EvidenceAddress,
    Finding,
    InvestigationRefused,
    InvestigationRequest,
    canonical_json,
)
from app.cad_engine.project_structural_model import ProjectModel

__all__ = [
    "ENGINE_FINDING_AUTHORITIES",
    "EngineDescriptor",
    "InvestigationEvidence",
    "InvestigationEngine",
    "EvidenceProvider",
    "EngineDriverRegistry",
    "BoundDriverPort",
    "BoundOutputDriver",
]

#: Authority classes an engine driver may declare or emit.  Human confirmation,
#: designer clarification, formal engineer approval and every fabricator class
#: are deliberately excluded: an engine does not approve its own output, does
#: not grant fabrication permission, and does not impersonate a human authority.
ENGINE_FINDING_AUTHORITIES = frozenset({
    AUTHORITY_SOURCE_SUPPORTED,
    AUTHORITY_DERIVED,
    AUTHORITY_VERIFICATION,
    AUTHORITY_MISSING,
    AUTHORITY_CONFLICTED,
    AUTHORITY_REFERRAL,
})


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _freeze(value: Any) -> Any:
    """Deep-freeze a mapping/list so an evidence snapshot cannot be mutated."""
    if isinstance(value, Mapping):
        return MappingProxyType({
            str(key): _freeze(item)
            for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    return value


def _plain(value: Any) -> Any:
    """Return a deterministic plain-data copy for serialization/digests."""
    if isinstance(value, Mapping):
        return {
            str(key): _plain(item)
            for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


def _digest(value: Any) -> str:
    return hashlib.sha256(
        canonical_json(_plain(value)).encode("utf-8")).hexdigest()


def _validate_dependency_graph(dependencies: Mapping[str, tuple[str, ...]]) -> None:
    """Refuse a cycle in one driver's field dependency declaration."""
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(field: str) -> None:
        if field in visited:
            return
        if field in visiting:
            raise InvestigationRefused(
                "DEPENDENCY_CYCLE",
                f"field dependency cycle at {field!r}.")
        visiting.add(field)
        for prerequisite in dependencies.get(field, ()):
            visit(prerequisite)
        visiting.remove(field)
        visited.add(field)

    for field in sorted(dependencies):
        visit(field)


@dataclasses.dataclass(frozen=True)
class EngineDescriptor:
    """Static declaration of one refreshable engine.

    ``capability`` is the existing G1.6.1 capability, declared before any engine
    output exists.  ``dependencies`` maps a field to the fields whose material
    change requires it to be investigated again; it is a declaration by the
    engine, never an inference by the coordinator.
    """

    capability: EngineCapability
    dependencies: Mapping[str, tuple[str, ...]] = dataclasses.field(
        default_factory=dict)
    evidence_requirements: tuple[str, ...] = ()
    description: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.capability, EngineCapability):
            raise InvestigationRefused(
                "ENGINE_DESCRIPTOR_INVALID",
                "capability must be an EngineCapability.")
        if self.capability.authority_class not in ENGINE_FINDING_AUTHORITIES:
            raise InvestigationRefused(
                "ENGINE_AUTHORITY_FORBIDDEN",
                f"engine authority {self.capability.authority_class!r} is not "
                "an engine-emittable authority class.")
        if not self.capability.pure:
            raise InvestigationRefused(
                "ENGINE_NOT_PURE", "an engine descriptor must declare pure=True.")
        if not self.capability.deterministic:
            raise InvestigationRefused(
                "ENGINE_NOT_DETERMINISTIC",
                "an engine descriptor must declare deterministic=True.")

        if isinstance(self.evidence_requirements, (str, bytes)):
            raise InvestigationRefused(
                "ENGINE_DESCRIPTOR_INVALID",
                "evidence_requirements must be a sequence, not a string.")
        object.__setattr__(
            self, "evidence_requirements",
            tuple(sorted(self.evidence_requirements)))
        for value in self.evidence_requirements:
            if not _text(value):
                raise InvestigationRefused(
                    "ENGINE_DESCRIPTOR_INVALID",
                    "evidence_requirements contains an empty value.")

        if not isinstance(self.dependencies, Mapping):
            raise InvestigationRefused(
                "ENGINE_DESCRIPTOR_INVALID",
                "dependencies must be a mapping.")
        frozen: dict[str, tuple[str, ...]] = {}
        for field, prerequisites in self.dependencies.items():
            if not _text(field):
                raise InvestigationRefused(
                    "ENGINE_DESCRIPTOR_INVALID",
                    "a dependency field name must be non-empty.")
            if isinstance(prerequisites, (str, bytes)):
                raise InvestigationRefused(
                    "ENGINE_DESCRIPTOR_INVALID",
                    "dependency prerequisites must be a sequence, not a string.")
            values = tuple(prerequisites)
            for value in values:
                if not _text(value):
                    raise InvestigationRefused(
                        "ENGINE_DESCRIPTOR_INVALID",
                        "a dependency prerequisite must be non-empty.")
            frozen[str(field)] = tuple(sorted(values))
        _validate_dependency_graph(frozen)
        object.__setattr__(self, "dependencies", MappingProxyType(frozen))

    @property
    def engine_id(self) -> str:
        return self.capability.engine_id

    @property
    def engine_version(self) -> str:
        return self.capability.engine_version

    def as_mapping(self) -> dict[str, Any]:
        return {
            "capability": self.capability.as_mapping(),
            "dependencies": {
                field: list(self.dependencies[field])
                for field in sorted(self.dependencies)},
            "evidence_requirements": list(self.evidence_requirements),
            "description": self.description,
        }


@dataclasses.dataclass(frozen=True)
class InvestigationEvidence:
    """One immutable admitted-evidence snapshot at one project revision.

    ``addresses`` are the admitted design-evidence addresses the snapshot
    covers.  ``engine_inputs`` is engine-specific admitted content (for example
    the G1.1 evidence mapping) keyed by engine ID.  ``evidence_complete`` lets
    the provider state that this snapshot is the complete admitted universe;
    without it, an empty or partly examined inventory cannot establish
    ``EVIDENCE_EXHAUSTED``.
    """

    project_revision: int
    addresses: tuple[EvidenceAddress, ...] = ()
    engine_inputs: Mapping[str, Mapping[str, Any]] = dataclasses.field(
        default_factory=dict)
    evidence_complete: bool = False
    digest: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.project_revision, int) or isinstance(
                self.project_revision, bool) or self.project_revision < 0:
            raise InvestigationRefused(
                "EVIDENCE_REVISION_INVALID",
                "project_revision must be a non-negative integer.")
        if not isinstance(self.evidence_complete, bool):
            raise InvestigationRefused(
                "EVIDENCE_COMPLETENESS_INVALID",
                "evidence_complete must be a bool.")

        ordered = tuple(sorted(self.addresses, key=lambda item: item.address_id))
        for address in ordered:
            if not isinstance(address, EvidenceAddress):
                raise InvestigationRefused(
                    "EVIDENCE_ADDRESS_INVALID",
                    "every evidence address must be an EvidenceAddress.")
            address.admit()
        if len({item.address_id for item in ordered}) != len(ordered):
            raise InvestigationRefused(
                "DUPLICATE_EVIDENCE_ADDRESS",
                "the evidence snapshot contains a duplicate address.")
        object.__setattr__(self, "addresses", ordered)

        if not isinstance(self.engine_inputs, Mapping):
            raise InvestigationRefused(
                "EVIDENCE_INPUTS_INVALID",
                "engine_inputs must be a mapping.")
        frozen_inputs: dict[str, Mapping[str, Any]] = {}
        for engine_id, inputs in self.engine_inputs.items():
            if not _text(engine_id):
                raise InvestigationRefused(
                    "EVIDENCE_INPUTS_INVALID",
                    "an engine input key must be a non-empty engine id.")
            if not isinstance(inputs, Mapping):
                raise InvestigationRefused(
                    "EVIDENCE_INPUTS_INVALID",
                    f"engine inputs for {engine_id!r} must be a mapping.")
            frozen_inputs[str(engine_id)] = _freeze(inputs)
        object.__setattr__(
            self, "engine_inputs", MappingProxyType(frozen_inputs))

        payload = {
            "project_revision": self.project_revision,
            "addresses": [item.as_mapping() for item in self.addresses],
            "engine_inputs": _plain(self.engine_inputs),
            "evidence_complete": self.evidence_complete,
        }
        computed = _digest(payload)
        if self.digest and self.digest != computed:
            raise InvestigationRefused(
                "EVIDENCE_DIGEST_MISMATCH",
                "the supplied evidence digest does not match the snapshot.")
        object.__setattr__(self, "digest", computed)

    def inputs_for(self, engine_id: str) -> Mapping[str, Any]:
        if not _text(engine_id):
            raise InvestigationRefused(
                "ENGINE_ID_INVALID", "engine_id must be a non-empty string.")
        return self.engine_inputs.get(engine_id, MappingProxyType({}))

    @property
    def address_ids(self) -> tuple[str, ...]:
        return tuple(item.address_id for item in self.addresses)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "project_revision": self.project_revision,
            "addresses": [item.as_mapping() for item in self.addresses],
            "engine_inputs": {
                engine_id: _plain(self.engine_inputs[engine_id])
                for engine_id in sorted(self.engine_inputs)},
            "evidence_complete": self.evidence_complete,
            "digest": self.digest,
        }


@runtime_checkable
class InvestigationEngine(Protocol):
    """A pure engine driver that receives current admitted evidence."""

    descriptor: EngineDescriptor

    def investigate(
        self,
        request: InvestigationRequest,
        model: ProjectModel,
        evidence: InvestigationEvidence,
    ) -> tuple[Finding, ...]: ...


@runtime_checkable
class EvidenceProvider(Protocol):
    """Supplies one revision-bound evidence snapshot for a round."""

    def evidence_for(
        self,
        requests: Sequence[InvestigationRequest],
        model: ProjectModel,
    ) -> InvestigationEvidence: ...


@dataclasses.dataclass(frozen=True)
class EngineDriverRegistry:
    """An immutable, deterministic registry of refreshable drivers."""

    drivers: tuple[InvestigationEngine, ...] = ()

    def __post_init__(self) -> None:
        ordered = tuple(self.drivers)
        seen: set[str] = set()
        validated: list[InvestigationEngine] = []
        for driver in ordered:
            descriptor = getattr(driver, "descriptor", None)
            if not isinstance(descriptor, EngineDescriptor):
                raise EngineRegistryRefused(
                    "DRIVER_DESCRIPTOR_INVALID",
                    "every driver must expose an EngineDescriptor.")
            if not callable(getattr(driver, "investigate", None)):
                raise EngineRegistryRefused(
                    "DRIVER_INVESTIGATE_MISSING",
                    f"driver {descriptor.engine_id!r} has no investigate method.")
            if descriptor.engine_id in seen:
                raise EngineRegistryRefused(
                    "DUPLICATE_ENGINE_ID",
                    f"engine id {descriptor.engine_id!r} is registered twice.")
            seen.add(descriptor.engine_id)
            validated.append(driver)
        object.__setattr__(
            self, "drivers", tuple(sorted(
                validated, key=lambda item: item.descriptor.engine_id)))

    def by_id(self, engine_id: str) -> InvestigationEngine | None:
        if not _text(engine_id):
            raise EngineRegistryRefused(
                "ENGINE_ID_INVALID", "engine_id must be a non-empty string.")
        for driver in self.drivers:
            if driver.descriptor.engine_id == engine_id:
                return driver
        return None

    def drivers_for(
        self,
        request: InvestigationRequest,
        *,
        entity_type: str,
    ) -> tuple[InvestigationEngine, ...]:
        if not isinstance(request, InvestigationRequest):
            raise EngineRegistryRefused(
                "REQUEST_INVALID", "request must be an InvestigationRequest.")
        if entity_type not in ENTITY_TYPES:
            raise EngineRegistryRefused(
                "ENTITY_TYPE_INVALID",
                f"unknown entity type {entity_type!r}.")
        allowed = set(request.allowed_engine_ids)
        matching = [
            driver for driver in self.drivers
            if entity_type in driver.descriptor.capability.entity_types
            and request.field in driver.descriptor.capability.fields
            and request.reason in driver.descriptor.capability.request_kinds
            and (not allowed
                 or driver.descriptor.engine_id in allowed)
        ]
        return tuple(sorted(
            matching, key=lambda item: item.descriptor.engine_id))

    def bind(
        self, evidence: InvestigationEvidence,
    ) -> tuple[EnginePort, ...]:
        if not isinstance(evidence, InvestigationEvidence):
            raise EngineRegistryRefused(
                "EVIDENCE_INVALID",
                "evidence must be an InvestigationEvidence.")
        return tuple(
            BoundDriverPort(driver, evidence) for driver in self.drivers)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": "steelspec-g1.6.3-engine-driver-registry-1",
            "driver_count": len(self.drivers),
            "drivers": [
                {
                    "engine_id": driver.descriptor.engine_id,
                    **driver.descriptor.as_mapping(),
                }
                for driver in self.drivers
            ],
        }


class BoundDriverPort:
    """Binds one driver to one evidence snapshot for the G1.6.2 registry."""

    def __init__(
        self,
        driver: InvestigationEngine,
        evidence: InvestigationEvidence,
    ) -> None:
        descriptor = getattr(driver, "descriptor", None)
        if not isinstance(descriptor, EngineDescriptor):
            raise EngineRegistryRefused(
                "DRIVER_DESCRIPTOR_INVALID",
                "driver must expose an EngineDescriptor.")
        if not callable(getattr(driver, "investigate", None)):
            raise EngineRegistryRefused(
                "DRIVER_INVESTIGATE_MISSING", "driver has no investigate method.")
        if not isinstance(evidence, InvestigationEvidence):
            raise EngineRegistryRefused(
                "EVIDENCE_INVALID",
                "evidence must be an InvestigationEvidence.")
        self.driver = driver
        self.evidence = evidence
        self.capability = descriptor.capability

    def investigate(
        self,
        request: InvestigationRequest,
        model: ProjectModel,
    ) -> tuple[Finding, ...]:
        if not isinstance(request, InvestigationRequest):
            raise EngineRegistryRefused(
                "REQUEST_INVALID", "request must be an InvestigationRequest.")
        if not isinstance(model, ProjectModel):
            raise EngineRegistryRefused(
                "MODEL_INVALID", "model must be a ProjectModel.")
        if self.evidence.project_revision != request.project_revision:
            raise EngineRegistryRefused(
                "STALE_EVIDENCE",
                f"evidence revision {self.evidence.project_revision} is not "
                f"the request revision {request.project_revision}.")
        if request.project_revision != model.revision:
            raise EngineRegistryRefused(
                "STALE_REQUEST",
                f"request revision {request.project_revision} is not the model "
                f"revision {model.revision}.")
        if request.project_id != model.project_id:
            raise EngineRegistryRefused(
                "REQUEST_PROJECT_MISMATCH",
                "the request project is not the model project.")
        if request.field not in self.capability.fields:
            raise EngineRegistryRefused(
                "ENGINE_FIELD_NOT_SUPPORTED",
                f"engine {self.capability.engine_id!r} does not support field "
                f"{request.field!r}.")
        output = self.driver.investigate(request, model, self.evidence)
        return self._validate_output(output, request, model)

    def _validate_output(
        self,
        output: Any,
        request: InvestigationRequest,
        model: ProjectModel,
    ) -> tuple[Finding, ...]:
        if not isinstance(output, (tuple, list)):
            raise EngineRegistryRefused(
                "PORT_OUTPUT_INVALID",
                f"engine {self.capability.engine_id!r} must return a tuple/list "
                "of Finding.")
        findings: list[Finding] = []
        seen: set[str] = set()
        for finding in output:
            if not isinstance(finding, Finding):
                raise EngineRegistryRefused(
                    "FINDING_INVALID",
                    f"engine {self.capability.engine_id!r} returned a non-Finding.")
            checks = (
                ("FINDING_PROJECT_MISMATCH",
                 finding.project_id == request.project_id),
                ("FINDING_ENTITY_MISMATCH",
                 finding.entity_id == request.entity_id),
                ("FINDING_FIELD_MISMATCH", finding.field == request.field),
                ("FINDING_REVISION_MISMATCH",
                 finding.project_revision == model.revision),
                ("FINDING_REQUEST_MISMATCH",
                 finding.request_id == request.request_id),
                ("FINDING_ENGINE_MISMATCH",
                 finding.engine_id == self.capability.engine_id),
                ("FINDING_ENGINE_VERSION_MISMATCH",
                 finding.engine_version == self.capability.engine_version),
                ("FINDING_STATUS_INVALID",
                 finding.status in FIELD_STATUSES),
                ("FINDING_AUTHORITY_FORBIDDEN",
                 finding.authority_class in ENGINE_FINDING_AUTHORITIES),
                ("FINDING_ALREADY_SUPERSEDED",
                 finding.superseded_by is None),
            )
            for code, ok in checks:
                if not ok:
                    raise EngineRegistryRefused(
                        code,
                        f"engine {self.capability.engine_id!r} returned a "
                        "finding that violates the invocation contract.")
            if finding.finding_id in seen:
                raise EngineRegistryRefused(
                    "DUPLICATE_FINDING_ID",
                    f"engine {self.capability.engine_id!r} returned finding id "
                    f"{finding.finding_id!r} twice.")
            seen.add(finding.finding_id)
            findings.append(finding)
        return tuple(sorted(findings, key=lambda item: item.finding_id))


class BoundOutputDriver:
    """A translation-only driver over one already-bound G1.6.2 adapter.

    This is deliberately *not* a refresh engine.  It carries the revision at
    which its bound output was computed and refuses evidence from any other
    revision, making the G1.6.2 re-stamping hazard impossible to use silently.
    """

    def __init__(self, port: EnginePort, *, bound_revision: int) -> None:
        capability = getattr(port, "capability", None)
        if not isinstance(capability, EngineCapability):
            raise EngineRegistryRefused(
                "PORT_CAPABILITY_INVALID",
                "a bound output driver needs an EngineCapability.")
        if not callable(getattr(port, "investigate", None)):
            raise EngineRegistryRefused(
                "PORT_INVESTIGATE_MISSING",
                "a bound output driver needs an investigate method.")
        if not isinstance(bound_revision, int) or isinstance(
                bound_revision, bool) or bound_revision < 0:
            raise EngineRegistryRefused(
                "BOUND_REVISION_INVALID",
                "bound_revision must be a non-negative integer.")
        self.port = port
        self.bound_revision = bound_revision
        self.descriptor = EngineDescriptor(capability=capability)

    def investigate(
        self,
        request: InvestigationRequest,
        model: ProjectModel,
        evidence: InvestigationEvidence,
    ) -> tuple[Finding, ...]:
        if not isinstance(evidence, InvestigationEvidence):
            raise EngineRegistryRefused(
                "EVIDENCE_INVALID",
                "evidence must be an InvestigationEvidence.")
        if evidence.project_revision != self.bound_revision or (
                request.project_revision != self.bound_revision):
            raise EngineRegistryRefused(
                "STALE_EVIDENCE",
                f"the bound output was computed at revision "
                f"{self.bound_revision}; it cannot answer evidence or a request "
                f"at revision {evidence.project_revision}/"
                f"{request.project_revision}.")
        if request.project_revision != model.revision:
            raise EngineRegistryRefused(
                "STALE_REQUEST",
                f"request revision {request.project_revision} is not the model "
                f"revision {model.revision}.")
        return tuple(self.port.investigate(request, model))
