"""M35 — reusable connection geometry reconstruction engine.

A connection geometry model records what the admitted design detail actually
establishes:

    * the connected members and component interfaces;
    * cleats, plates, brackets and stiffeners associated with the connection;
    * bolt, anchor and hole patterns, with their own coordinate systems;
    * weld call-outs and their exact source addresses;
    * detail references and their revision;
    * every explicitly established geometric relationship.

It does NOT infer a complete connection from a nearby detail reference, visual
proximity, member schedule adjacency or a fastener designation.  In particular:

    * an M16 bolt is a nominal size, not a hole diameter;
    * the four M16 items on SS-PT-0014 are chemical anchors, and their grade is
      CONFLICTED because the original detail prints no anchor grade;
    * the two M16 8.8/S bolts belong to the separate web cleat SS-PT-0013;
    * an absent weld call-out is NOT a no-weld instruction.

No connection produced by this engine is fabrication-ready.
"""
from __future__ import annotations

import dataclasses
from typing import Any, Iterable, Mapping, Sequence

from app.cad_engine.component_geometry_engine import (
    COMPLETE as COMPONENT_COMPLETE,
    ComponentContext,
    ComponentGeometry,
    NOT_RECONSTRUCTABLE as COMPONENT_NOT_RECONSTRUCTABLE,
    PARTIAL as COMPONENT_PARTIAL,
    build_component_geometry,
)
from app.cad_engine.field_evidence_status import (
    CONFLICTED,
    DECIDED_STATUSES,
    DERIVED,
    ENGINEERING_APPROVAL_REQUIRED,
    FACT,
    INFERENCE,
    NOT_ESTABLISHED,
    STATUSES,
    UNRESOLVED,
    translate_component_status,
)
from app.cad_engine.geometry_evidence import (
    GeometryField,
    GeometryRefused,
    GeometrySource,
    conflicted_field,
    derived_field,
    engineering_approval_required_field,
    fact_field,
    inference_field,
    not_established_field,
    unresolved_field,
)

__all__ = [
    "FastenerGroup",
    "WeldCallout",
    "ConnectionInterface",
    "ConnectionGeometry",
    "build_connection_geometry",
    "build_all_connection_geometries",
    "connection_geometry_summary",
    "BOLT",
    "CHEMICAL_ANCHOR",
    "UNKNOWN_FASTENER",
    "COMPLETE",
    "PARTIAL",
    "NOT_RECONSTRUCTABLE",
]

BOLT = "BOLT"
CHEMICAL_ANCHOR = "CHEMICAL_ANCHOR"
UNKNOWN_FASTENER = "UNKNOWN_FASTENER"

COMPLETE = "GEOMETRICALLY_COMPLETE"
PARTIAL = "PARTIALLY_RECONSTRUCTABLE"
NOT_RECONSTRUCTABLE = "NOT_RECONSTRUCTABLE"
_GEOMETRY_STATUSES = (COMPLETE, PARTIAL, NOT_RECONSTRUCTABLE)


@dataclasses.dataclass(frozen=True)
class FastenerGroup:
    group_id: str
    connection_id: str
    fastener_kind: str
    nominal_size: GeometryField
    quantity: GeometryField
    grade: GeometryField
    hole_diameter: GeometryField
    hole_centres: tuple[GeometryField, ...]
    part_ids: tuple[str, ...]
    scope: str

    @property
    def fields(self) -> tuple[GeometryField, ...]:
        return (
            self.nominal_size, self.quantity, self.grade, self.hole_diameter,
            *self.hole_centres)

    @property
    def positions_established(self) -> bool:
        return bool(self.hole_centres) and all(
            field.established for field in self.hole_centres)

    @property
    def complete(self) -> bool:
        return (
            self.nominal_size.established
            and self.quantity.established
            and self.grade.established
            and self.hole_diameter.established
            and self.positions_established)

    def as_dict(self) -> dict[str, Any]:
        return {
            "group_id": self.group_id,
            "connection_id": self.connection_id,
            "fastener_kind": self.fastener_kind,
            "scope": self.scope,
            "part_ids": list(self.part_ids),
            "complete": self.complete,
            "positions_established": self.positions_established,
            "nominal_size": self.nominal_size.value,
            "nominal_size_status": self.nominal_size.status,
            "quantity": self.quantity.value,
            "quantity_status": self.quantity.status,
            "grade": self.grade.value,
            "grade_status": self.grade.status,
            "grade_admitted": self.grade.established,
            "hole_diameter": self.hole_diameter.value,
            "hole_diameter_status": self.hole_diameter.status,
            "position_count": len(self.hole_centres),
            "nominal_size_field": self.nominal_size.as_dict(),
            "quantity_field": self.quantity.as_dict(),
            "grade_field": self.grade.as_dict(),
            "hole_diameter_field": self.hole_diameter.as_dict(),
            "hole_centres": [item.as_dict() for item in self.hole_centres],
        }


@dataclasses.dataclass(frozen=True)
class WeldCallout:
    weld_id: str
    connection_id: str
    weld_type: GeometryField
    weld_size: GeometryField
    weld_extent: GeometryField
    association: str
    part_id: str | None = None

    @property
    def fields(self) -> tuple[GeometryField, ...]:
        return (self.weld_type, self.weld_size, self.weld_extent)

    @property
    def complete(self) -> bool:
        return all(field.established for field in self.fields)

    def as_dict(self) -> dict[str, Any]:
        return {
            "weld_id": self.weld_id,
            "connection_id": self.connection_id,
            "association": self.association,
            "part_id": self.part_id,
            "complete": self.complete,
            "weld_type": self.weld_type.as_dict(),
            "weld_size": self.weld_size.as_dict(),
            "weld_extent": self.weld_extent.as_dict(),
        }


@dataclasses.dataclass(frozen=True)
class ConnectionInterface:
    interface_id: str
    connection_id: str
    member_side: GeometryField
    component_side: GeometryField
    face: GeometryField
    orientation: GeometryField

    @property
    def fields(self) -> tuple[GeometryField, ...]:
        return (
            self.member_side, self.component_side, self.face, self.orientation)

    @property
    def established(self) -> bool:
        return all(field.established for field in self.fields)

    def as_dict(self) -> dict[str, Any]:
        return {
            "interface_id": self.interface_id,
            "connection_id": self.connection_id,
            "established": self.established,
            "member_side": self.member_side.as_dict(),
            "component_side": self.component_side.as_dict(),
            "face": self.face.as_dict(),
            "orientation": self.orientation.as_dict(),
        }


@dataclasses.dataclass(frozen=True)
class ConnectionGeometry:
    connection_id: str
    connection_type: GeometryField
    detail_reference: GeometryField
    source: GeometrySource
    part_ids: tuple[str, ...]
    interfaces: tuple[ConnectionInterface, ...]
    fastener_groups: tuple[FastenerGroup, ...]
    welds: tuple[WeldCallout, ...]
    plate_geometries: tuple[ComponentGeometry, ...]
    member_association: GeometryField
    verification_status: str = "NOT_PAGE_VERIFIED"
    verification_refs: tuple[str, ...] = ()
    verification_notes: tuple[str, ...] = ()

    @property
    def geometry_fields(self) -> tuple[GeometryField, ...]:
        values: list[GeometryField] = []
        for interface in self.interfaces:
            values.extend(interface.fields)
        for group in self.fastener_groups:
            values.extend(group.fields)
        for weld in self.welds:
            values.extend(weld.fields)
        values.append(self.member_association)
        return tuple(values)

    @property
    def all_fields(self) -> tuple[GeometryField, ...]:
        return (
            self.connection_type, self.detail_reference,
            *self.geometry_fields)

    @property
    def established_fields(self) -> tuple[GeometryField, ...]:
        return tuple(
            field for field in self.all_fields if field.established)

    @property
    def missing_fields(self) -> tuple[GeometryField, ...]:
        return tuple(
            field for field in self.all_fields
            if field.status in (UNRESOLVED, NOT_ESTABLISHED))

    @property
    def conflicted_fields(self) -> tuple[GeometryField, ...]:
        return tuple(
            field for field in self.all_fields if field.status == CONFLICTED)

    @property
    def interfaces_established(self) -> bool:
        return bool(self.interfaces) and all(
            interface.established for interface in self.interfaces)

    @property
    def fasteners_complete(self) -> bool:
        if not self.fastener_groups:
            return False
        return all(group.complete for group in self.fastener_groups)

    @property
    def welds_determined(self) -> bool:
        printed = [
            weld for weld in self.welds
            if weld.association == "CONNECTION_PRINTED"]
        if not printed:
            return False
        return all(weld.complete for weld in printed)

    @property
    def plates_complete(self) -> bool:
        return bool(self.plate_geometries) and all(
            plate.outline_complete for plate in self.plate_geometries)

    @property
    def geometry_status(self) -> str:
        if (
                self.interfaces_established
                and self.fasteners_complete
                and self.welds_determined
                and self.plates_complete
                and not self.conflicted_fields
                and not any(
                    field.is_missing for field in self.geometry_fields)):
            return COMPLETE
        if any(field.established for field in self.geometry_fields):
            return PARTIAL
        return NOT_RECONSTRUCTABLE

    @property
    def fabrication_ready(self) -> bool:
        return False

    def as_dict(self) -> dict[str, Any]:
        return {
            "connection_id": self.connection_id,
            "geometry_status": self.geometry_status,
            "fabrication_ready": False,
            "engineering_approved": False,
            "part_ids": list(self.part_ids),
            "connection_type": self.connection_type.as_dict(),
            "detail_reference": self.detail_reference.as_dict(),
            "source": self.source.as_dict(),
            "interfaces": [item.as_dict() for item in self.interfaces],
            "fastener_groups": [
                item.as_dict() for item in self.fastener_groups],
            "welds": [item.as_dict() for item in self.welds],
            "plate_geometries": [
                {
                    "component_id": item.component_id,
                    "geometry_status": item.geometry_status,
                    "outline_complete": item.outline_complete,
                }
                for item in self.plate_geometries],
            "member_association": self.member_association.as_dict(),
            "established_fields": [
                field.field for field in self.established_fields],
            "missing_fields": [
                field.field for field in self.missing_fields],
            "conflicted_fields": [
                field.field for field in self.conflicted_fields],
            "verification_status": self.verification_status,
            "verification_refs": list(self.verification_refs),
            "verification_notes": list(self.verification_notes),
            "fields": [field.as_dict() for field in self.all_fields],
        }

    def as_schedule_row(self) -> dict[str, Any]:
        complete_groups = sum(
            1 for group in self.fastener_groups if group.complete)
        return {
            "connection_id": self.connection_id,
            "geometry_status": self.geometry_status,
            "connection_type": self.connection_type.value,
            "detail_reference": self.detail_reference.value,
            "part_ids": list(self.part_ids),
            "interface_count": len(self.interfaces),
            "interfaces_established": self.interfaces_established,
            "fastener_group_count": len(self.fastener_groups),
            "fastener_group_complete_count": complete_groups,
            "fastener_groups": [
                {
                    "group_id": group.group_id,
                    "fastener_kind": group.fastener_kind,
                    "nominal_size": group.nominal_size.value,
                    "quantity": group.quantity.value,
                    "grade": group.grade.value,
                    "grade_status": group.grade.status,
                    "grade_admitted": group.grade.established,
                    "hole_diameter_status": group.hole_diameter.status,
                    "position_count": len(group.hole_centres),
                    "positions_established": group.positions_established,
                    "complete": group.complete,
                }
                for group in self.fastener_groups],
            "weld_callout_count": len(self.welds),
            "weld_callouts": [
                {
                    "weld_id": weld.weld_id,
                    "association": weld.association,
                    "part_id": weld.part_id,
                    "type": weld.weld_type.value,
                    "size_mm": weld.weld_size.value,
                    "extent": weld.weld_extent.value,
                    "complete": weld.complete,
                }
                for weld in self.welds],
            "welds_determined": self.welds_determined,
            "plate_geometry_complete": self.plates_complete,
            "established_field_count": len(self.established_fields),
            "missing_field_count": len(self.missing_fields),
            "conflicted_field_count": len(self.conflicted_fields),
            "missing_fields": [
                field.field for field in self.missing_fields],
            "conflicted_fields": [
                field.field for field in self.conflicted_fields],
            "fabrication_ready": False,
            "engineering_approved": False,
            "verification_status": self.verification_status,
            "verification_refs": list(self.verification_refs),
        }


# ======================================================================================
# Adapters
# ======================================================================================
def _connection_source(
    row: Mapping[str, Any], *, source_files: Mapping[str, str],
    source_roles: Mapping[str, str],
) -> GeometrySource:
    source_id = str(row.get("source_id") or "a006-design-structural-38958")
    return GeometrySource(
        source_id=source_id,
        file_name=source_files.get(source_id, source_id),
        role=source_roles.get(source_id, "DESIGN_STRUCTURAL"),
        drawing_number=(
            row.get("drawing_number_source") or row.get("drawing_number")),
        revision=row.get("revision_source"),
        page_number=row.get("page_number"),
        detail_reference=row.get("detail_reference"),
        annotation_reference=row.get("connection_id"),
        scope_limitation=(
            "connection-detail evidence only; no fabrication assembly or member "
            "applicability is implied."),
    )


def _canonical_classification(value: Any) -> str:
    if isinstance(value, str) and value in STATUSES:
        return value
    return NOT_ESTABLISHED


def _weld_size_mm(value: Any) -> float | int | None:
    """Extract the printed weld size in millimetres without inventing one."""
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    match = __import__("re").search(r"(\d+(?:\.\d+)?)\s*mm", str(value))
    if not match:
        return None
    number = float(match.group(1))
    return int(number) if number.is_integer() else number


def _connection_field(
    connection_id: str, field: str, entry: Mapping[str, Any] | None,
    *, source: GeometrySource, unit: str | None = None,
    missing_reason: str,
) -> GeometryField:
    if not entry:
        return not_established_field(
            "CONNECTION", connection_id, field,
            reason=missing_reason, unit=unit)
    status = _canonical_classification(entry.get("classification"))
    statement = entry.get("statement") or entry.get("note") or missing_reason
    value = entry.get("value")
    admitted = bool(entry.get("admitted"))
    if value in (None, [], ()) and status != FACT:
        return not_established_field(
            "CONNECTION", connection_id, field, reason=str(statement), unit=unit)
    if status == CONFLICTED:
        raise GeometryRefused(
            "CONNECTION_CONFLICT_WITHOUT_ID",
            f"{connection_id}.{field} is conflicted but names no conflict")
    if status == FACT and admitted and value is not None:
        return fact_field(
            "CONNECTION", connection_id, field, value, source=source, unit=unit,
            evidence_status=entry.get("status"))
    if status == UNRESOLVED or (value is not None and not admitted):
        return unresolved_field(
            "CONNECTION", connection_id, field, value, source=source,
            reason=str(statement), unit=unit, evidence_status=entry.get("status"))
    if status == ENGINEERING_APPROVAL_REQUIRED:
        return engineering_approval_required_field(
            "CONNECTION", connection_id, field, reason=str(statement))
    return not_established_field(
        "CONNECTION", connection_id, field, reason=str(statement), unit=unit)


def _source_from_part_entry(
    entry: Mapping[str, Any], *, source_files: Mapping[str, str],
    source_roles: Mapping[str, str], annotation_reference: str,
) -> GeometrySource | None:
    source = (entry or {}).get("source") or {}
    source_id = str(source.get("source_id") or "").strip()
    if not source_id:
        return None
    return GeometrySource(
        source_id=source_id,
        file_name=source_files.get(source_id, source_id),
        role=source_roles.get(source_id, "DESIGN_STRUCTURAL"),
        drawing_number=source.get("drawing_number"),
        revision=source.get("revision"),
        page_number=source.get("page_number"),
        detail_reference=source.get("detail_reference"),
        annotation_reference=annotation_reference,
        document_sha256=source.get("document_sha256"),
        interpretation=source.get("interpretation"),
        scope_limitation=source.get("scope_limitation"),
    )


def _part_field(
    part_row: Mapping[str, Any], component_id: str, field: str,
    *, source_files: Mapping[str, str], source_roles: Mapping[str, str],
    unit: str | None = None, missing_reason: str,
) -> GeometryField:
    entry = (part_row.get("field_evidence") or {}).get(field)
    if not isinstance(entry, Mapping):
        return not_established_field(
            "PART", component_id, field, reason=missing_reason, unit=unit)
    source = _source_from_part_entry(
        entry, source_files=source_files, source_roles=source_roles,
        annotation_reference=field)
    raw_status = entry.get("status")
    status = translate_component_status(raw_status)
    note = entry.get("note")
    value = entry.get("value")
    admitted = bool(entry.get("admitted"))
    unknown_reason = (
        f"unknown evidence status {raw_status!r}; not admitted as design evidence"
        if raw_status else
        "missing evidence status; not admitted as design evidence")
    if note:
        unknown_reason = f"{note}; {unknown_reason}"
    if value in (None, [], ()) and status != FACT:
        reason = (
            unknown_reason
            if status is None and raw_status
            else str(note or missing_reason))
        return not_established_field(
            "PART", component_id, field, reason=reason, unit=unit)
    if status == CONFLICTED or entry.get("classification") == "CONFLICTED":
        conflict_id = entry.get("conflict_id")
        if not conflict_id:
            raise GeometryRefused(
                "CONFLICT_WITHOUT_ID",
                f"{component_id}.{field} is conflicted but names no conflict")
        return conflicted_field(
            "PART", component_id, field, conflict_id=str(conflict_id),
            reason=str(note or "competing admitted readings are not resolved"),
            recorded_value=value, source=source, unit=unit,
            evidence_status=raw_status)
    if status is None:
        # Unknown/unsupported evidence status: never fall through to FACT.
        return unresolved_field(
            "PART", component_id, field, value, source=source,
            reason=unknown_reason, unit=unit,
            evidence_status=raw_status)
    if status == ENGINEERING_APPROVAL_REQUIRED:
        return engineering_approval_required_field(
            "PART", component_id, field, value=value,
            reason=str(note or "engineering approval required"))
    if not admitted or status in (UNRESOLVED, NOT_ESTABLISHED):
        if value is None:
            return not_established_field(
                "PART", component_id, field,
                reason=str(note or missing_reason), unit=unit)
        return unresolved_field(
            "PART", component_id, field, value, source=source,
            reason=str(note or "observed but not admitted"), unit=unit,
            evidence_status=raw_status)
    if status == DERIVED:
        return derived_field(
            "PART", component_id, field, value, source=source,
            calculation=str(
                (entry.get("source") or {}).get("interpretation")
                or "derived in the admitted M34 component evidence matrix"),
            unit=unit, evidence_status=raw_status)
    if status == INFERENCE:
        return inference_field(
            "PART", component_id, field, value,
            reason=str(note or "observed context only; not admitted geometry"),
            source=source, unit=unit)
    if source is None:
        return not_established_field(
            "PART", component_id, field,
            reason="admitted capture has no traceable design source", unit=unit)
    return fact_field(
        "PART", component_id, field, value, source=source, unit=unit,
        evidence_status=raw_status)


def _bolt_group(
    row: Mapping[str, Any], index: int, *, source: GeometrySource,
) -> FastenerGroup:
    connection_id = str(row.get("connection_id"))
    entries = row.get("bolt_evidence") or []
    if not isinstance(entries, Sequence) or not entries:
        raise GeometryRefused(
            "BOLT_GROUP_EMPTY", f"{connection_id} has no bolt evidence")
    entry = entries[min(index, len(entries) - 1)]
    group_id = f"{connection_id}-BG-{index + 1:02d}"
    classification = _canonical_classification(entry.get("classification"))

    def _field(name: str, value: Any, unit: str | None = None) -> GeometryField:
        if value is None:
            return not_established_field(
                "FASTENER_GROUP", group_id, name, unit=unit,
                reason=(
                    f"{name} is not printed. A bolt designation is not a hole "
                    "diameter and no clearance or position is inferred."))
        if classification == FACT:
            return fact_field(
                "FASTENER_GROUP", group_id, name, value, source=source,
                unit=unit)
        if classification == UNRESOLVED:
            return unresolved_field(
                "FASTENER_GROUP", group_id, name, value, source=source,
                unit=unit,
                reason=str(entry.get("note") or "printed observation only"))
        return not_established_field(
            "FASTENER_GROUP", group_id, name, unit=unit,
            reason=str(entry.get("note") or "not admitted"))

    diameter = not_established_field(
        "FASTENER_GROUP", group_id, "hole_diameter_mm", unit="mm",
        reason=(
            "no hole diameter is printed. A bolt nominal size is not a hole "
            "diameter; no clearance is inferred."))
    centres_raw = entry.get("hole_centres_mm")
    centres: tuple[GeometryField, ...] = ()
    if isinstance(centres_raw, (list, tuple)) and centres_raw:
        centres = tuple(
            fact_field(
                "FASTENER_GROUP", group_id, f"hole_{i:03d}_centre_mm",
                (float(point[0]), float(point[1])), source=source, unit="mm",
                coordinates=(float(point[0]), float(point[1])))
            for i, point in enumerate(centres_raw, start=1))
    return FastenerGroup(
        group_id=group_id, connection_id=connection_id, fastener_kind=BOLT,
        nominal_size=_field("nominal_size", entry.get("nominal_size")),
        quantity=_field("quantity", entry.get("quantity"), "count"),
        grade=_field("grade", entry.get("grade")),
        hole_diameter=diameter, hole_centres=centres,
        part_ids=(),
        scope=(
            "connection-printed bolt group. Holes, positions and diameter are "
            "separate fields and are not inferred from the bolt designation."))


def _anchor_group_from_part(
    part_row: Mapping[str, Any], component: ComponentGeometry,
    *, source_files: Mapping[str, str], source_roles: Mapping[str, str],
) -> FastenerGroup | None:
    context = component.context
    if context.fastener_kind != CHEMICAL_ANCHOR:
        return None
    component_id = component.component_id
    group_id = f"{component_id}-ANCHORS"
    centres = tuple(hole.centre for hole in component.holes)
    if not centres:
        return None
    grade = _part_field(
        part_row, component_id, "bolt_grade",
        source_files=source_files, source_roles=source_roles,
        missing_reason=(
            "no chemical-anchor grade is printed on the admitted detail."))
    nominal_size = _part_field(
        part_row, component_id, "bolt_size",
        source_files=source_files, source_roles=source_roles,
        missing_reason="no anchor nominal size is printed.")
    quantity = _part_field(
        part_row, component_id, "bolt_quantity",
        source_files=source_files, source_roles=source_roles, unit="count",
        missing_reason="no anchor quantity is printed.")
    diameter = not_established_field(
        "FASTENER_GROUP", group_id, "hole_diameter_mm", unit="mm",
        reason=(
            "no anchor hole diameter is printed. M16 is a nominal anchor size, "
            "not a hole diameter; no clearance is inferred."))
    return FastenerGroup(
        group_id=group_id, connection_id=(
            component.connection_ids[0] if component.connection_ids else ""),
        fastener_kind=CHEMICAL_ANCHOR, nominal_size=nominal_size,
        quantity=quantity, grade=grade, hole_diameter=diameter,
        hole_centres=centres, part_ids=(component_id,),
        scope=(
            "component-associated chemical anchors. The M30B determination "
            "separates these four anchors from the two M16 8.8/S web-cleat "
            "bolts; the anchor grade is not printed and remains CONFLICTED if "
            "a recorded value exists."))


def _weld_callouts(
    row: Mapping[str, Any], *, source: GeometrySource,
    components: Sequence[ComponentGeometry],
    part_rows_by_id: Mapping[str, Mapping[str, Any]],
    source_files: Mapping[str, str], source_roles: Mapping[str, str],
) -> tuple[WeldCallout, ...]:
    connection_id = str(row.get("connection_id"))
    welds: list[WeldCallout] = []
    for index, entry in enumerate(row.get("weld_evidence") or [], start=1):
        classification = _canonical_classification(entry.get("classification"))
        weld_id = f"{connection_id}-W{index:02d}"

        def _field(name: str, value: Any, unit: str | None = None) -> GeometryField:
            if value is None:
                return not_established_field(
                    "WELD", weld_id, name, unit=unit,
                    reason=(
                        f"{name} is not printed. An absent weld field is not a "
                        "no-weld instruction."))
            if classification == FACT:
                return fact_field(
                    "WELD", weld_id, name, value, source=source, unit=unit)
            return unresolved_field(
                "WELD", weld_id, name, value, source=source, unit=unit,
                reason=str(
                    entry.get("statement") or "printed weld observation only"))

        welds.append(WeldCallout(
            weld_id=weld_id, connection_id=connection_id,
            weld_type=_field("weld_type", entry.get("type")),
            weld_size=_field("weld_size", entry.get("size_mm"), "mm"),
            weld_extent=_field("weld_extent", entry.get("extent")),
            association="CONNECTION_PRINTED"))
    # Component-associated weld evidence is reported separately.  It is real
    # admitted evidence, but it does not establish the connection interface.
    for component in components:
        part_row = part_rows_by_id.get(component.component_id) or {}
        entry = (part_row.get("field_evidence") or {}).get("weld_evidence")
        if not isinstance(entry, Mapping):
            continue
        weld_source = _source_from_part_entry(
            entry, source_files=source_files, source_roles=source_roles,
            annotation_reference="weld_evidence")
        if weld_source is None:
            continue
        weld_id = f"{component.component_id}-W-COMPONENT"
        type_value = part_row.get("weld_type")
        size_value = _weld_size_mm(part_row.get("weld_size"))
        extent_value = part_row.get("weld_extent")
        welds.append(WeldCallout(
            weld_id=weld_id, connection_id=connection_id,
            weld_type=(
                fact_field("WELD", weld_id, "weld_type", type_value,
                           source=weld_source)
                if type_value else
                not_established_field(
                    "WELD", weld_id, "weld_type",
                    reason="no weld type is printed")),
            weld_size=(
                fact_field("WELD", weld_id, "weld_size", size_value,
                           source=weld_source)
                if size_value else
                not_established_field(
                    "WELD", weld_id, "weld_size", unit="mm",
                    reason="no weld size is printed")),
            weld_extent=(
                fact_field("WELD", weld_id, "weld_extent", extent_value,
                           source=weld_source)
                if extent_value else
                not_established_field(
                    "WELD", weld_id, "weld_extent",
                    reason=(
                        "no weld extent is printed. A partial callout does not "
                        "establish 'all round' or a full-length weld."))),
            association="COMPONENT_ASSOCIATED",
            part_id=component.component_id))
    return tuple(welds)


def _interfaces(
    row: Mapping[str, Any], connection_id: str,
    *, source: GeometrySource, component_ids: Sequence[str],
) -> tuple[ConnectionInterface, ...]:
    member_marks = tuple(str(item) for item in (row.get("connects_members") or ()))
    if member_marks:
        member_side = fact_field(
            "CONNECTION", connection_id, "connected_members", member_marks,
            source=source)
    else:
        member_side = not_established_field(
            "CONNECTION", connection_id, "connected_members",
            reason=(
                "the connection detail does not print which member or assembly "
                "it applies to. Drawing-set proximity and a nearby detail "
                "number are not applicability evidence."))
    if component_ids:
        component_side = fact_field(
            "CONNECTION", connection_id, "associated_components",
            tuple(component_ids), source=source)
    else:
        component_side = not_established_field(
            "CONNECTION", connection_id, "associated_components",
            reason="no admitted component is associated with this connection.")
    interfaces: list[ConnectionInterface] = []
    targets = component_ids or (None,)
    for index, component_id in enumerate(targets, start=1):
        interface_id = (
            f"{connection_id}-IF-{index:02d}"
            if component_id is None else
            f"{connection_id}-IF-{component_id}")
        interfaces.append(ConnectionInterface(
            interface_id=interface_id, connection_id=connection_id,
            member_side=member_side,
            component_side=(
                component_side if component_id is None else
                fact_field(
                    "CONNECTION", connection_id, "associated_component",
                    component_id, source=source)),
            face=not_established_field(
                "CONNECTION", connection_id, "interface_face",
                reason=(
                    "no interface face, bearing surface or relative component "
                    "orientation is printed.")),
            orientation=not_established_field(
                "CONNECTION", connection_id, "interface_orientation",
                reason=(
                    "no connection orientation or coordinate frame is printed."))))
    return tuple(interfaces)


def build_connection_geometry(
    connection_row: Mapping[str, Any],
    *,
    components_by_id: Mapping[str, ComponentGeometry],
    part_rows_by_id: Mapping[str, Mapping[str, Any]],
    source_files: Mapping[str, str],
    source_roles: Mapping[str, str] | None = None,
) -> ConnectionGeometry:
    if not isinstance(connection_row, Mapping):
        raise GeometryRefused(
            "CONNECTION_ROW_INVALID", "connection_row must be a mapping")
    connection_id = str(connection_row.get("connection_id") or "")
    if not connection_id:
        raise GeometryRefused(
            "CONNECTION_ID_MISSING", "connection_row has no connection_id")
    roles = dict(source_roles or {})
    source = _connection_source(
        connection_row, source_files=source_files, source_roles=roles)
    field_evidence = connection_row.get("connection_field_evidence") or {}

    connection_type = _connection_field(
        connection_id, "connection_type",
        field_evidence.get("connection_type"), source=source,
        missing_reason="no connection type is printed.")
    detail_reference = _connection_field(
        connection_id, "detail_reference",
        field_evidence.get("detail_reference"), source=source,
        missing_reason="no detail reference is printed.")
    member_association = _connection_field(
        connection_id, "member_association",
        field_evidence.get("member_association"), source=source,
        missing_reason=(
            "no printed member or assembly applicability is established."))

    part_ids = tuple(
        str(item) for item in (connection_row.get("part_ids") or ()))
    components = tuple(
        components_by_id[part_id] for part_id in part_ids
        if part_id in components_by_id)

    groups: list[FastenerGroup] = []
    bolt_entries = connection_row.get("bolt_evidence") or ()
    for index in range(len(bolt_entries)):
        groups.append(_bolt_group(connection_row, index, source=source))
    seen_anchor_ids: set[str] = set()
    for component in components:
        anchor = _anchor_group_from_part(
            part_rows_by_id.get(component.component_id) or {}, component,
            source_files=source_files, source_roles=roles)
        if anchor is not None:
            anchor_key = anchor.part_ids[0] if anchor.part_ids else anchor.group_id
            if anchor_key not in seen_anchor_ids:
                seen_anchor_ids.add(anchor_key)
                groups.append(dataclasses.replace(
                    anchor, connection_id=connection_id))

    welds = _weld_callouts(
        connection_row, source=source, components=components,
        part_rows_by_id=part_rows_by_id, source_files=source_files,
        source_roles=roles)
    interfaces = _interfaces(
        connection_row, connection_id, source=source,
        component_ids=part_ids)

    return ConnectionGeometry(
        connection_id=connection_id,
        connection_type=connection_type,
        detail_reference=detail_reference,
        source=source,
        part_ids=part_ids,
        interfaces=interfaces,
        fastener_groups=tuple(groups),
        welds=welds,
        plate_geometries=components,
        member_association=member_association,
    )


def build_all_connection_geometries(
    connection_rows: Iterable[Mapping[str, Any]],
    *,
    components: Sequence[ComponentGeometry],
    part_rows_by_id: Mapping[str, Mapping[str, Any]],
    source_files: Mapping[str, str],
    source_roles: Mapping[str, str] | None = None,
    priority_ids: Sequence[str] = ("SS-CX-0024",),
) -> tuple[ConnectionGeometry, ...]:
    components_by_id = {
        component.component_id: component for component in components}
    rows = list(connection_rows)
    built: dict[str, ConnectionGeometry] = {}
    for row in rows:
        connection_id = str(row.get("connection_id") or "")
        if not connection_id:
            raise GeometryRefused(
                "CONNECTION_ID_MISSING", "connection_row has no connection_id")
        if connection_id in built:
            raise GeometryRefused(
                "DUPLICATE_CONNECTION", f"{connection_id} appears twice")
        built[connection_id] = build_connection_geometry(
            row, components_by_id=components_by_id,
            part_rows_by_id=part_rows_by_id, source_files=source_files,
            source_roles=source_roles)
    ordered: list[ConnectionGeometry] = []
    seen: set[str] = set()
    for connection_id in priority_ids:
        if connection_id in built:
            ordered.append(built[connection_id])
            seen.add(connection_id)
    for row in rows:
        connection_id = str(row.get("connection_id"))
        if connection_id not in seen:
            ordered.append(built[connection_id])
            seen.add(connection_id)
    return tuple(ordered)


def connection_geometry_summary(
    connections: Sequence[ConnectionGeometry],
) -> dict[str, Any]:
    status_counts = {status: 0 for status in _GEOMETRY_STATUSES}
    for connection in connections:
        status_counts[connection.geometry_status] += 1
    return {
        "connection_count": len(connections),
        "geometry_status_counts": status_counts,
        "interfaces_established_count": sum(
            1 for item in connections if item.interfaces_established),
        "fasteners_complete_count": sum(
            1 for item in connections if item.fasteners_complete),
        "welds_determined_count": sum(
            1 for item in connections if item.welds_determined),
        "plate_geometry_complete_count": sum(
            1 for item in connections if item.plates_complete),
        "fastener_group_count": sum(
            len(item.fastener_groups) for item in connections),
        "complete_fastener_group_count": sum(
            1 for item in connections for group in item.fastener_groups
            if group.complete),
        "weld_callout_count": sum(
            len(item.welds) for item in connections),
        "established_field_count": sum(
            len(item.established_fields) for item in connections),
        "missing_field_count": sum(
            len(item.missing_fields) for item in connections),
        "conflicted_field_count": sum(
            len(item.conflicted_fields) for item in connections),
        "fabrication_ready_count": 0,
        "statement": (
            "Reconstructed design connection geometry only. No connection is "
            "fabrication-ready, engineering-approved or independently verified."),
    }
