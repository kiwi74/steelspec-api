"""M36 — verified design feature binding models.

A verified binding is the bridge between an original-page observation and an M35 component or
connection model.  It records the observation ids and vector ids that support each feature and
never admits a value that is merely nearby.

The binding objects can be applied to the frozen M35 models with
``apply_component_binding`` / ``apply_connection_binding``.  The result is a new model whose
``verification_status`` is ``PAGE_VERIFIED``; fields not established by the verified evidence
keep their existing ``NOT_ESTABLISHED`` / ``CONFLICTED`` status.
"""
from __future__ import annotations

import dataclasses
from typing import Any, Iterable, Mapping, Sequence

from app.cad_engine.component_geometry_engine import (
    ComponentGeometry,
    HoleFeature,
    PlateOutline,
)
from app.cad_engine.connection_geometry_engine import (
    ConnectionGeometry,
    FastenerGroup,
    WeldCallout,
)
from app.cad_engine.field_evidence_status import (
    CONFLICTED,
    DECIDED_STATUSES,
    DERIVED,
    FACT,
    INFERENCE,
    NOT_ESTABLISHED,
    UNRESOLVED,
    validate_status,
)
from app.cad_engine.geometry_evidence import (
    GeometryField,
    GeometryRefused,
    GeometrySource,
    conflicted_field,
    derived_field,
    fact_field,
    inference_field,
    not_established_field,
    unresolved_field,
)

__all__ = [
    "VerifiedFeature",
    "VerifiedFastenerGroup",
    "VerifiedWeld",
    "VerifiedComponentBinding",
    "VerifiedConnectionBinding",
    "DetailBindingResult",
    "apply_component_binding",
    "apply_connection_binding",
    "binding_summary",
]

PAGE_VERIFIED = "PAGE_VERIFIED"
PARTIALLY_VERIFIED = "PARTIALLY_VERIFIED"
NOT_PAGE_VERIFIED = "NOT_PAGE_VERIFIED"


@dataclasses.dataclass(frozen=True)
class VerifiedFeature:
    entity_type: str
    entity_id: str
    field: str
    value: Any
    status: str
    unit: str | None = None
    calculation: str | None = None
    reason: str | None = None
    conflict_id: str | None = None
    recorded_value: Any = None
    observation_refs: tuple[str, ...] = ()
    vector_refs: tuple[str, ...] = ()
    method: str | None = None
    limitation: str | None = None

    def __post_init__(self) -> None:
        validate_status(self.status)
        if self.status in DECIDED_STATUSES and self.value is None:
            raise GeometryRefused(
                "VERIFIED_FEATURE_WITHOUT_VALUE",
                f"{self.entity_id}.{self.field} is {self.status} with no value")
        if self.status == DERIVED and not self.calculation:
            raise GeometryRefused(
                "VERIFIED_DERIVATION_MISSING",
                f"{self.entity_id}.{self.field} is DERIVED without a calculation")
        if self.status == CONFLICTED and not self.conflict_id:
            raise GeometryRefused(
                "VERIFIED_CONFLICT_WITHOUT_ID",
                f"{self.entity_id}.{self.field} is CONFLICTED without an id")
        if self.status in (UNRESOLVED, NOT_ESTABLISHED) and not self.reason:
            raise GeometryRefused(
                "VERIFIED_NON_DECISION_WITHOUT_REASON",
                f"{self.entity_id}.{self.field} must state why it is unresolved")

    @property
    def established(self) -> bool:
        return self.status in DECIDED_STATUSES and self.value is not None

    def to_geometry_field(self, source: GeometrySource) -> GeometryField:
        if self.status == FACT:
            return fact_field(
                self.entity_type, self.entity_id, self.field, self.value,
                source=source, unit=self.unit, calculation=self.calculation,
                evidence_status="M36_PAGE_VERIFIED")
        if self.status == DERIVED:
            return derived_field(
                self.entity_type, self.entity_id, self.field, self.value,
                source=source, calculation=str(self.calculation), unit=self.unit,
                evidence_status="M36_PAGE_VERIFIED")
        if self.status == INFERENCE:
            return inference_field(
                self.entity_type, self.entity_id, self.field, self.value,
                reason=str(self.reason), source=source, unit=self.unit)
        if self.status == UNRESOLVED:
            return unresolved_field(
                self.entity_type, self.entity_id, self.field, self.value,
                reason=str(self.reason), source=source, unit=self.unit,
                evidence_status="M36_PAGE_VERIFIED")
        if self.status == NOT_ESTABLISHED:
            return not_established_field(
                self.entity_type, self.entity_id, self.field,
                reason=str(self.reason), unit=self.unit)
        if self.status == CONFLICTED:
            return conflicted_field(
                self.entity_type, self.entity_id, self.field,
                conflict_id=str(self.conflict_id), reason=str(self.reason),
                recorded_value=(
                    self.recorded_value
                    if self.recorded_value is not None else self.value),
                source=source, unit=self.unit,
                evidence_status="M36_PAGE_VERIFIED")
        raise GeometryRefused(
            "VERIFIED_FEATURE_STATUS_UNSUPPORTED", str(self.status))

    def as_dict(self) -> dict[str, Any]:
        return {
            "entity_type": self.entity_type,
            "entity_id": self.entity_id,
            "field": self.field,
            "value": (
                list(self.value) if isinstance(self.value, tuple)
                else self.value),
            "unit": self.unit,
            "status": self.status,
            "established": self.established,
            "calculation": self.calculation,
            "reason": self.reason,
            "conflict_id": self.conflict_id,
            "recorded_value": self.recorded_value,
            "observation_refs": list(self.observation_refs),
            "vector_refs": list(self.vector_refs),
            "method": self.method,
            "limitation": self.limitation,
        }


@dataclasses.dataclass(frozen=True)
class VerifiedFastenerGroup:
    group_id: str
    connection_id: str
    fastener_kind: str
    nominal_size: VerifiedFeature
    quantity: VerifiedFeature
    grade: VerifiedFeature
    hole_diameter: VerifiedFeature
    positions: tuple[tuple[float, float], ...]
    position_derivation: str | None
    part_ids: tuple[str, ...]
    scope: str
    extra_fields: tuple[VerifiedFeature, ...] = ()

    @property
    def complete(self) -> bool:
        return (
            self.nominal_size.established
            and self.quantity.established
            and self.grade.established
            and self.hole_diameter.established
            and bool(self.positions))

    def to_fastener_group(self, source: GeometrySource) -> FastenerGroup:
        hole_centres: list[GeometryField] = []
        for index, point in enumerate(self.positions, start=1):
            hole_centres.append(derived_field(
                "FASTENER_GROUP", self.group_id,
                f"hole_{index:03d}_centre_mm", point, source=source,
                unit="mm",
                calculation=self.position_derivation
                or "hole position bound to printed chain ticks",
                coordinates=point))
        return FastenerGroup(
            group_id=self.group_id,
            connection_id=self.connection_id,
            fastener_kind=self.fastener_kind,
            nominal_size=self.nominal_size.to_geometry_field(source),
            quantity=self.quantity.to_geometry_field(source),
            grade=self.grade.to_geometry_field(source),
            hole_diameter=self.hole_diameter.to_geometry_field(source),
            hole_centres=tuple(hole_centres),
            part_ids=self.part_ids,
            scope=self.scope)

    def as_dict(self) -> dict[str, Any]:
        return {
            "group_id": self.group_id,
            "connection_id": self.connection_id,
            "fastener_kind": self.fastener_kind,
            "complete": self.complete,
            "nominal_size": self.nominal_size.as_dict(),
            "quantity": self.quantity.as_dict(),
            "grade": self.grade.as_dict(),
            "hole_diameter": self.hole_diameter.as_dict(),
            "positions": [list(item) for item in self.positions],
            "position_derivation": self.position_derivation,
            "part_ids": list(self.part_ids),
            "scope": self.scope,
            "extra_fields": [item.as_dict() for item in self.extra_fields],
        }


@dataclasses.dataclass(frozen=True)
class VerifiedWeld:
    weld_id: str
    connection_id: str
    requirement: str
    weld_type: VerifiedFeature | None
    weld_size: VerifiedFeature | None
    weld_extent: VerifiedFeature | None
    weld_location: str | None
    association: str
    part_id: str | None = None
    reason: str | None = None

    def to_weld_callout(self, source: GeometrySource) -> WeldCallout | None:
        if self.weld_type is None or self.weld_size is None or self.weld_extent is None:
            return None
        return WeldCallout(
            weld_id=self.weld_id,
            connection_id=self.connection_id,
            weld_type=self.weld_type.to_geometry_field(source),
            weld_size=self.weld_size.to_geometry_field(source),
            weld_extent=self.weld_extent.to_geometry_field(source),
            association=self.association,
            part_id=self.part_id)

    def as_dict(self) -> dict[str, Any]:
        return {
            "weld_id": self.weld_id,
            "connection_id": self.connection_id,
            "requirement": self.requirement,
            "weld_type": self.weld_type.as_dict() if self.weld_type else None,
            "weld_size": self.weld_size.as_dict() if self.weld_size else None,
            "weld_extent": (
                self.weld_extent.as_dict() if self.weld_extent else None),
            "weld_location": self.weld_location,
            "association": self.association,
            "part_id": self.part_id,
            "reason": self.reason,
        }


@dataclasses.dataclass(frozen=True)
class VerifiedComponentBinding:
    component_id: str
    detail_reference: str
    source_sha256: str
    features: tuple[VerifiedFeature, ...]
    fastener_features: tuple[VerifiedFeature, ...]
    hole_centres_mm: tuple[tuple[float, float], ...]
    hole_centre_derivation: str | None
    status: str
    observation_refs: tuple[str, ...] = ()
    vector_refs: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    conflicts: tuple[dict[str, Any], ...] = ()
    unresolved: tuple[dict[str, Any], ...] = ()

    def feature(self, name: str) -> VerifiedFeature | None:
        for item in (*self.features, *self.fastener_features):
            if item.field == name:
                return item
        return None

    @property
    def established_features(self) -> tuple[VerifiedFeature, ...]:
        return tuple(
            item for item in (*self.features, *self.fastener_features)
            if item.established)

    def as_dict(self) -> dict[str, Any]:
        return {
            "component_id": self.component_id,
            "detail_reference": self.detail_reference,
            "source_sha256": self.source_sha256,
            "verification_status": self.status,
            "hole_centres_mm": [list(item) for item in self.hole_centres_mm],
            "hole_centre_derivation": self.hole_centre_derivation,
            "features": [item.as_dict() for item in self.features],
            "fastener_features": [
                item.as_dict() for item in self.fastener_features],
            "observation_refs": list(self.observation_refs),
            "vector_refs": list(self.vector_refs),
            "limitations": list(self.limitations),
            "conflicts": list(self.conflicts),
            "unresolved": list(self.unresolved),
        }


@dataclasses.dataclass(frozen=True)
class VerifiedConnectionBinding:
    connection_id: str
    detail_reference: str
    source_sha256: str
    features: tuple[VerifiedFeature, ...]
    fastener_groups: tuple[VerifiedFastenerGroup, ...]
    welds: tuple[VerifiedWeld, ...]
    status: str
    observation_refs: tuple[str, ...] = ()
    vector_refs: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    conflicts: tuple[dict[str, Any], ...] = ()
    unresolved: tuple[dict[str, Any], ...] = ()

    def feature(self, name: str) -> VerifiedFeature | None:
        for item in self.features:
            if item.field == name:
                return item
        return None

    def as_dict(self) -> dict[str, Any]:
        return {
            "connection_id": self.connection_id,
            "detail_reference": self.detail_reference,
            "source_sha256": self.source_sha256,
            "verification_status": self.status,
            "features": [item.as_dict() for item in self.features],
            "fastener_groups": [
                item.as_dict() for item in self.fastener_groups],
            "welds": [item.as_dict() for item in self.welds],
            "observation_refs": list(self.observation_refs),
            "vector_refs": list(self.vector_refs),
            "limitations": list(self.limitations),
            "conflicts": list(self.conflicts),
            "unresolved": list(self.unresolved),
        }


@dataclasses.dataclass(frozen=True)
class DetailBindingResult:
    detail: Any
    component_bindings: tuple[VerifiedComponentBinding, ...]
    connection_bindings: tuple[VerifiedConnectionBinding, ...]
    leaders: tuple[Any, ...]
    chains: tuple[Any, ...]
    hole_bindings: tuple[dict[str, Any], ...]
    hole_symbols: tuple[Any, ...]
    fastener_verification: tuple[dict[str, Any], ...]
    weld_verification: dict[str, Any]
    member_applicability: dict[str, Any]
    unresolved_candidates: tuple[dict[str, Any], ...]
    conflicts: tuple[dict[str, Any], ...]
    page_evidence: Any | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "detail": self.detail.as_dict() if self.detail else None,
            "component_bindings": [
                item.as_dict() for item in self.component_bindings],
            "connection_bindings": [
                item.as_dict() for item in self.connection_bindings],
            "leaders": [
                item.as_dict() if hasattr(item, "as_dict") else item
                for item in self.leaders],
            "chains": [
                item.as_dict() if hasattr(item, "as_dict") else item
                for item in self.chains],
            "hole_bindings": list(self.hole_bindings),
            "hole_symbols": [
                item.as_dict() if hasattr(item, "as_dict") else item
                for item in self.hole_symbols],
            "fastener_verification": list(self.fastener_verification),
            "weld_verification": dict(self.weld_verification),
            "member_applicability": dict(self.member_applicability),
            "unresolved_candidates": list(self.unresolved_candidates),
            "conflicts": list(self.conflicts),
            "page_evidence": (
                self.page_evidence.as_dict() if self.page_evidence else None),
        }


# ======================================================================================
# Application to the M35 models
# ======================================================================================
def _feature_map(
    features: Iterable[VerifiedFeature],
) -> dict[str, VerifiedFeature]:
    return {item.field: item for item in features}


def apply_component_binding(
    component: ComponentGeometry, binding: VerifiedComponentBinding,
    *, source: GeometrySource,
    source_for: Any | None = None,
) -> ComponentGeometry:
    """Return an M35 component with the verified features applied."""
    features = _feature_map(binding.features)

    def _source(feature: VerifiedFeature | None) -> GeometrySource:
        if source_for is not None and feature is not None:
            return source_for(feature)
        return source

    length = (
        features["outline_length_mm"].to_geometry_field(
            _source(features["outline_length_mm"]))
        if "outline_length_mm" in features else component.outline.length)
    width = (
        features["outline_width_mm"].to_geometry_field(
            _source(features["outline_width_mm"]))
        if "outline_width_mm" in features else component.outline.width)
    thickness = (
        features["outline_thickness_mm"].to_geometry_field(
            _source(features["outline_thickness_mm"]))
        if "outline_thickness_mm" in features else component.outline.thickness)
    hole_pattern = (
        features["hole_pattern"].to_geometry_field(
            _source(features["hole_pattern"]))
        if "hole_pattern" in features else component.hole_pattern)
    hole_count = (
        features["hole_count"].to_geometry_field(
            _source(features["hole_count"]))
        if "hole_count" in features else component.hole_count_field)
    coordinate_frame = (
        features["coordinate_frame"].to_geometry_field(
            _source(features["coordinate_frame"]))
        if "coordinate_frame" in features else component.coordinate_frame)

    holes: list[HoleFeature] = []
    for index, hole in enumerate(component.holes):
        if index >= len(binding.hole_centres_mm):
            holes.append(hole)
            continue
        centre_value = binding.hole_centres_mm[index]
        holes.append(dataclasses.replace(
            hole,
            centre=derived_field(
                "PART", hole.centre.entity_id, hole.centre.field, centre_value,
                source=_source(features.get("hole_pattern")), unit="mm",
                calculation=binding.hole_centre_derivation
                or "hole symbol bound to printed chain ticks",
                coordinates=centre_value,
                evidence_status="M36_PAGE_VERIFIED")))

    fastener_map = _feature_map(binding.fastener_features)
    fastener_fields = tuple(
        fastener_map[item.field].to_geometry_field(
            _source(fastener_map[item.field]))
        if item.field in fastener_map else item
        for item in component.fastener_fields)
    for name, feature in fastener_map.items():
        if not any(item.field == name for item in fastener_fields):
            fastener_fields = fastener_fields + (
                feature.to_geometry_field(_source(feature)),)

    return dataclasses.replace(
        component,
        outline=PlateOutline(
            profile=component.outline.profile,
            length=length, width=width, thickness=thickness),
        holes=tuple(holes),
        hole_pattern=hole_pattern,
        hole_count_field=hole_count,
        hole_diameters=(
            features["hole_diameters_mm"].to_geometry_field(
                _source(features["hole_diameters_mm"]))
            if "hole_diameters_mm" in features else component.hole_diameters),
        coordinate_frame=coordinate_frame,
        fastener_fields=fastener_fields,
        verification_status=binding.status,
        verification_refs=(
            tuple(binding.observation_refs) + tuple(binding.vector_refs)),
        verification_notes=tuple(binding.limitations))


def apply_connection_binding(
    connection: ConnectionGeometry, binding: VerifiedConnectionBinding,
    *, source: GeometrySource,
    source_for: Any | None = None,
) -> ConnectionGeometry:
    """Return an M35 connection with the verified features applied."""
    features = _feature_map(binding.features)

    def _source(feature: VerifiedFeature | None) -> GeometrySource:
        if source_for is not None and feature is not None:
            return source_for(feature)
        return source

    connection_type = (
        features["connection_type"].to_geometry_field(
            _source(features["connection_type"]))
        if "connection_type" in features else connection.connection_type)
    detail_reference = (
        features["detail_reference"].to_geometry_field(
            _source(features["detail_reference"]))
        if "detail_reference" in features else connection.detail_reference)
    member_association = (
        features["member_association"].to_geometry_field(
            _source(features["member_association"]))
        if "member_association" in features else connection.member_association)
    groups = tuple(
        item.to_fastener_group(_source(item.grade))
        for item in binding.fastener_groups)
    welds = tuple(
        weld for weld in (
            item.to_weld_callout(
                _source(item.weld_type or item.weld_size or item.weld_extent))
            for item in binding.welds)
        if weld is not None)
    return dataclasses.replace(
        connection,
        connection_type=connection_type,
        detail_reference=detail_reference,
        member_association=member_association,
        fastener_groups=groups,
        welds=welds,
        verification_status=binding.status,
        verification_refs=(
            tuple(binding.observation_refs) + tuple(binding.vector_refs)),
        verification_notes=(
            tuple(binding.limitations)
            + tuple(
                item.get("statement", "")
                for item in binding.conflicts if item.get("statement"))))


def binding_summary(
    component_bindings: Sequence[VerifiedComponentBinding],
    connection_bindings: Sequence[VerifiedConnectionBinding],
) -> dict[str, Any]:
    return {
        "component_binding_count": len(component_bindings),
        "connection_binding_count": len(connection_bindings),
        "component_page_verified": sum(
            1 for item in component_bindings if item.status == PAGE_VERIFIED),
        "connection_page_verified": sum(
            1 for item in connection_bindings if item.status == PAGE_VERIFIED),
        "established_component_features": sum(
            len(item.established_features) for item in component_bindings),
        "conflict_count": sum(
            len(item.conflicts) for item in component_bindings)
        + sum(len(item.conflicts) for item in connection_bindings),
        "unresolved_candidate_count": sum(
            len(item.unresolved) for item in component_bindings)
        + sum(len(item.unresolved) for item in connection_bindings),
        "fabrication_ready": False,
        "statement": (
            "Page-verified design features only. Verification of a printed "
            "observation is not an engineering approval and does not make a "
            "drawing fabrication-ready."),
    }
