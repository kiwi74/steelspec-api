"""G1.6.2 — immutable, deterministic in-process engine registry.

This is a registry, not a coordinator.  It matches an ``InvestigationRequest``
to a declared engine capability, dispatches exactly one port, and validates the
returned findings.  It does not queue, retry, challenge, loop, merge findings or
mutate the project model.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Sequence
from typing import Any, Protocol, runtime_checkable

from app.cad_engine.investigation_contracts import (
    ENTITY_TYPES,
    FIELD_STATUSES,
    FINDING_AUTHORITY_CLASSES,
    EngineCapability,
    Finding,
    InvestigationRefused,
    InvestigationRequest,
)
from app.cad_engine.project_structural_model import ProjectModel

__all__ = [
    "EngineRegistryRefused",
    "EnginePort",
    "EngineRegistry",
    "ENGINE_REGISTRY_SCHEMA",
]

ENGINE_REGISTRY_SCHEMA = "steelspec-g1.6-engine-registry-1"


class EngineRegistryRefused(InvestigationRefused):
    """Raised when a port or a returned finding violates the registry contract."""


@runtime_checkable
class EnginePort(Protocol):
    """A pure, deterministic adapter bound to one already-computed engine output."""

    capability: EngineCapability

    def investigate(
        self,
        request: InvestigationRequest,
        model: ProjectModel,
    ) -> tuple[Finding, ...]: ...


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


@dataclasses.dataclass(frozen=True)
class EngineRegistry:
    """An immutable registry of pure, deterministic engine ports."""

    ports: tuple[EnginePort, ...] = ()

    def __post_init__(self) -> None:
        ordered = tuple(self.ports)
        seen: set[str] = set()
        for port in ordered:
            capability = getattr(port, "capability", None)
            if not isinstance(capability, EngineCapability):
                raise EngineRegistryRefused(
                    "PORT_CAPABILITY_INVALID",
                    "every port must expose an EngineCapability.")
            if not callable(getattr(port, "investigate", None)):
                raise EngineRegistryRefused(
                    "PORT_INVESTIGATE_MISSING",
                    f"port {capability.engine_id!r} has no investigate method.")
            if capability.engine_id in seen:
                raise EngineRegistryRefused(
                    "DUPLICATE_ENGINE_ID",
                    f"engine id {capability.engine_id!r} is registered twice.")
            seen.add(capability.engine_id)
            if not capability.pure:
                raise EngineRegistryRefused(
                    "PORT_NOT_PURE",
                    f"port {capability.engine_id!r} must declare pure=True.")
            if not capability.deterministic:
                raise EngineRegistryRefused(
                    "PORT_NOT_DETERMINISTIC",
                    f"port {capability.engine_id!r} must declare "
                    "deterministic=True.")
        object.__setattr__(
            self, "ports", tuple(sorted(
                ordered, key=lambda item: item.capability.engine_id)))

    def by_id(self, engine_id: str) -> EnginePort | None:
        if not _text(engine_id):
            raise EngineRegistryRefused(
                "ENGINE_ID_INVALID", "engine_id must be a non-empty string.")
        for port in self.ports:
            if port.capability.engine_id == engine_id:
                return port
        return None

    def ports_for(
        self,
        request: InvestigationRequest,
        *,
        entity_type: str,
    ) -> tuple[EnginePort, ...]:
        if not isinstance(request, InvestigationRequest):
            raise EngineRegistryRefused(
                "REQUEST_INVALID", "request must be an InvestigationRequest.")
        if entity_type not in ENTITY_TYPES:
            raise EngineRegistryRefused(
                "ENTITY_TYPE_INVALID",
                f"unknown entity type {entity_type!r}.")
        allowed = set(request.allowed_engine_ids)
        matching = [
            port for port in self.ports
            if entity_type in port.capability.entity_types
            and request.field in port.capability.fields
            and request.reason in port.capability.request_kinds
            and (not allowed or port.capability.engine_id in allowed)
        ]
        return tuple(sorted(
            matching, key=lambda item: item.capability.engine_id))

    def investigate(
        self,
        engine_id: str,
        request: InvestigationRequest,
        model: ProjectModel,
    ) -> tuple[Finding, ...]:
        if not isinstance(request, InvestigationRequest):
            raise EngineRegistryRefused(
                "REQUEST_INVALID", "request must be an InvestigationRequest.")
        if not isinstance(model, ProjectModel):
            raise EngineRegistryRefused(
                "MODEL_INVALID", "model must be a ProjectModel.")
        if request.project_id != model.project_id:
            raise EngineRegistryRefused(
                "REQUEST_PROJECT_MISMATCH",
                "the request project is not the model project.")
        if request.project_revision != model.revision:
            raise EngineRegistryRefused(
                "STALE_REQUEST",
                f"request revision {request.project_revision} is not the model "
                f"revision {model.revision}.")
        port = self.by_id(engine_id)
        if port is None:
            raise EngineRegistryRefused(
                "ENGINE_NOT_REGISTERED",
                f"engine {engine_id!r} is not registered.")
        entity = next(
            (item for item in model.entities
             if item.entity_id == request.entity_id),
            None)
        if entity is None:
            raise EngineRegistryRefused(
                "UNKNOWN_ENTITY",
                f"the model has no entity {request.entity_id!r}.")
        capability = port.capability
        if entity.entity_type not in capability.entity_types:
            raise EngineRegistryRefused(
                "ENGINE_ENTITY_NOT_SUPPORTED",
                f"engine {engine_id!r} does not support entity type "
                f"{entity.entity_type!r}.")
        if request.field not in capability.fields:
            raise EngineRegistryRefused(
                "ENGINE_FIELD_NOT_SUPPORTED",
                f"engine {engine_id!r} does not support field "
                f"{request.field!r}.")
        if request.reason not in capability.request_kinds:
            raise EngineRegistryRefused(
                "ENGINE_REQUEST_KIND_NOT_SUPPORTED",
                f"engine {engine_id!r} does not support request kind "
                f"{request.reason!r}.")
        if request.allowed_engine_ids and (
                engine_id not in request.allowed_engine_ids):
            raise EngineRegistryRefused(
                "ENGINE_NOT_ALLOWED",
                f"engine {engine_id!r} is not in the request's allowed engines.")
        output = port.investigate(request, model)
        if not isinstance(output, (tuple, list)):
            raise EngineRegistryRefused(
                "PORT_OUTPUT_INVALID",
                f"engine {engine_id!r} must return a tuple/list of Finding.")
        findings: list[Finding] = []
        seen: set[str] = set()
        for finding in output:
            if not isinstance(finding, Finding):
                raise EngineRegistryRefused(
                    "FINDING_INVALID",
                    f"engine {engine_id!r} returned a non-Finding value.")
            self._validate_finding(
                finding, request=request, model=model,
                capability=capability)
            if finding.finding_id in seen:
                raise EngineRegistryRefused(
                    "DUPLICATE_FINDING_ID",
                    f"engine {engine_id!r} returned finding id "
                    f"{finding.finding_id!r} twice.")
            seen.add(finding.finding_id)
            findings.append(finding)
        return tuple(sorted(findings, key=lambda item: item.finding_id))

    @staticmethod
    def _validate_finding(
        finding: Finding,
        *,
        request: InvestigationRequest,
        model: ProjectModel,
        capability: EngineCapability,
    ) -> None:
        checks = (
            ("FINDING_PROJECT_MISMATCH",
             finding.project_id == request.project_id),
            ("FINDING_ENTITY_MISMATCH",
             finding.entity_id == request.entity_id),
            ("FINDING_FIELD_MISMATCH",
             finding.field == request.field),
            ("FINDING_REVISION_MISMATCH",
             finding.project_revision == model.revision),
            ("FINDING_REQUEST_MISMATCH",
             finding.request_id == request.request_id),
            ("FINDING_ENGINE_MISMATCH",
             finding.engine_id == capability.engine_id),
            ("FINDING_ENGINE_VERSION_MISMATCH",
             finding.engine_version == capability.engine_version),
            ("FINDING_STATUS_INVALID",
             finding.status in FIELD_STATUSES),
            ("FINDING_AUTHORITY_INVALID",
             finding.authority_class in FINDING_AUTHORITY_CLASSES),
        )
        for code, ok in checks:
            if not ok:
                raise EngineRegistryRefused(
                    code,
                    f"engine {capability.engine_id!r} returned a finding that "
                    "does not match the request or the declared engine.")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": ENGINE_REGISTRY_SCHEMA,
            "port_count": len(self.ports),
            "ports": [
                {
                    "engine_id": port.capability.engine_id,
                    "capability": port.capability.as_mapping(),
                }
                for port in self.ports
            ],
        }
