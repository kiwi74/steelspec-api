"""M35 — reusable component geometry reconstruction engine.

The engine turns admitted design evidence into a structured, source-linked
component geometry model.  It is deliberately general: SS-PT-0014 and SS-PT-0013
are the first proving cases, not special cases hard-coded into the engine.

WHAT THE ENGINE ESTABLISHES
===========================
    * plate outline length/width/thickness;
    * hole features and their printed hole-centre coordinates;
    * slot, cut-out, notch and cope status;
    * component orientation and grouping status;
    * an explicit missing-field and conflict register per component.

WHAT IT REFUSES
===============
    * a hole diameter inferred from an M16/M12 designation;
    * a steel grade, quantity or weld condition inferred from a nearby callout;
    * a missing dimension filled by a default, a grid or a later fabrication
      document;
    * treating the absence of a slot/weld callout as "no slot" / "no weld".

The model is a reconstruction of the admitted design evidence only.  No
component produced by this engine is fabrication-ready: every drawing rendered
from it carries NOT FOR FABRICATION, and the four release gates stay false.
"""
from __future__ import annotations

import dataclasses
from typing import Any, Iterable, Mapping, Sequence

from app.cad_engine.field_evidence_status import (
    CONFLICTED,
    DECIDED_STATUSES,
    DERIVED,
    ENGINEERING_APPROVAL_REQUIRED,
    FACT,
    INFERENCE,
    NOT_ESTABLISHED,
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
    not_established_field,
    unresolved_field,
)

__all__ = [
    "ComponentContext",
    "PlateOutline",
    "HoleFeature",
    "CutFeature",
    "ComponentGeometry",
    "build_component_geometry",
    "build_all_component_geometries",
    "component_geometry_summary",
    "COMPLETE",
    "PARTIAL",
    "NOT_RECONSTRUCTABLE",
]

COMPLETE = "GEOMETRICALLY_COMPLETE"
PARTIAL = "PARTIALLY_RECONSTRUCTABLE"
NOT_RECONSTRUCTABLE = "NOT_RECONSTRUCTABLE"

_GEOMETRY_STATUSES = (COMPLETE, PARTIAL, NOT_RECONSTRUCTABLE)


@dataclasses.dataclass(frozen=True)
class ComponentContext:
    """Evidence the component row itself does not carry.

    The context is supplied by the caller from an admitted evidence register.  It
    never contains a value that the engine should have derived; it only names the
    evidence class (for example, the M30B determination that the four M16 items
    on SS-PT-0014 are chemical anchors).
    """

    component_id: str
    fastener_kind: str = "NOT_ESTABLISHED"
    fastener_reference: str | None = None
    conflict_id: str | None = None
    conflict_reason: str | None = None
    priority: int = 100


@dataclasses.dataclass(frozen=True)
class PlateOutline:
    profile: str
    length: GeometryField
    width: GeometryField
    thickness: GeometryField

    @property
    def complete(self) -> bool:
        return (
            self.profile == "RECTANGLE"
            and self.length.established
            and self.width.established
            and self.thickness.established)

    @property
    def missing_fields(self) -> tuple[str, ...]:
        return tuple(
            field.field for field in (self.length, self.width, self.thickness)
            if not field.established)

    def corners_mm(self) -> tuple[tuple[float, float], ...] | None:
        """Corners only when both plan dimensions are established."""
        if not (self.length.established and self.width.established):
            return None
        length = float(self.length.value)
        width = float(self.width.value)
        return ((0.0, 0.0), (length, 0.0), (length, width), (0.0, width))

    def as_dict(self) -> dict[str, Any]:
        return {
            "profile": self.profile,
            "complete": self.complete,
            "length": self.length.as_dict(),
            "width": self.width.as_dict(),
            "thickness": self.thickness.as_dict(),
            "corners_mm": [list(item) for item in self.corners_mm() or ()],
        }


@dataclasses.dataclass(frozen=True)
class HoleFeature:
    hole_id: str
    kind: str
    centre: GeometryField
    diameter: GeometryField
    pattern_id: str | None = None

    @property
    def positioned(self) -> bool:
        return self.centre.established

    @property
    def sized(self) -> bool:
        return self.diameter.established

    @property
    def complete(self) -> bool:
        return self.positioned and self.sized

    def as_dict(self) -> dict[str, Any]:
        return {
            "hole_id": self.hole_id,
            "kind": self.kind,
            "pattern_id": self.pattern_id,
            "positioned": self.positioned,
            "sized": self.sized,
            "complete": self.complete,
            "centre": self.centre.as_dict(),
            "diameter": self.diameter.as_dict(),
        }


@dataclasses.dataclass(frozen=True)
class CutFeature:
    feature_id: str
    feature_type: str
    geometry: GeometryField
    quantity: GeometryField | None = None

    @property
    def determined(self) -> bool:
        return self.geometry.established

    def as_dict(self) -> dict[str, Any]:
        return {
            "feature_id": self.feature_id,
            "feature_type": self.feature_type,
            "determined": self.determined,
            "geometry": self.geometry.as_dict(),
            "quantity": self.quantity.as_dict() if self.quantity else None,
        }


@dataclasses.dataclass(frozen=True)
class ComponentGeometry:
    component_id: str
    source_component_id: str | None
    description: str | None
    kind: str | None
    outline: PlateOutline
    holes: tuple[HoleFeature, ...]
    hole_pattern: GeometryField
    hole_count_field: GeometryField | None
    hole_diameters: GeometryField
    cuts: tuple[CutFeature, ...]
    orientation: GeometryField
    grouping: GeometryField
    coordinate_frame: GeometryField
    connection_ids: tuple[str, ...]
    context: ComponentContext
    fastener_fields: tuple[GeometryField, ...] = ()
    manufacturing_missing: tuple[str, ...] = ()
    evidence_missing: tuple[str, ...] = ()
    verification_status: str = "NOT_PAGE_VERIFIED"
    verification_refs: tuple[str, ...] = ()
    verification_notes: tuple[str, ...] = ()

    @property
    def fields(self) -> tuple[GeometryField, ...]:
        values: list[GeometryField] = [
            self.outline.length, self.outline.width, self.outline.thickness,
            self.hole_pattern, self.hole_diameters]
        if self.hole_count_field is not None:
            values.append(self.hole_count_field)
        for hole in self.holes:
            values.extend((hole.centre, hole.diameter))
        for cut in self.cuts:
            values.append(cut.geometry)
            if cut.quantity is not None:
                values.append(cut.quantity)
        values.extend((self.orientation, self.grouping, self.coordinate_frame))
        return tuple(values)

    @property
    def established_fields(self) -> tuple[GeometryField, ...]:
        return tuple(field for field in self.fields if field.established)

    @property
    def missing_fields(self) -> tuple[GeometryField, ...]:
        return tuple(
            field for field in self.fields
            if field.status in (UNRESOLVED, NOT_ESTABLISHED))

    @property
    def conflicted_fields(self) -> tuple[GeometryField, ...]:
        return tuple(
            field for field in self.fields if field.status == CONFLICTED)

    @property
    def inferred_fields(self) -> tuple[GeometryField, ...]:
        return tuple(
            field for field in self.fields if field.status == INFERENCE)

    @property
    def fastener_conflicted_fields(self) -> tuple[GeometryField, ...]:
        return tuple(
            field for field in self.fastener_fields
            if field.status == CONFLICTED)

    def fastener_field(self, name: str) -> GeometryField | None:
        for item in self.fastener_fields:
            if item.field == name:
                return item
        return None

    @property
    def outline_complete(self) -> bool:
        return self.outline.complete

    @property
    def hole_pattern_established(self) -> bool:
        return bool(self.holes) and self.hole_pattern.established

    @property
    def hole_diameters_established(self) -> bool:
        return bool(self.holes) and self.hole_diameters.established

    @property
    def cuts_determined(self) -> bool:
        return bool(self.cuts) and all(cut.determined for cut in self.cuts)

    @property
    def geometry_status(self) -> str:
        if (
                self.outline_complete
                and self.hole_pattern_established
                and self.hole_diameters_established
                and self.cuts_determined
                and not self.conflicted_fields
                and not self.missing_fields):
            return COMPLETE
        if self.established_fields:
            return PARTIAL
        return NOT_RECONSTRUCTABLE

    @property
    def fabrication_ready(self) -> bool:
        """A reconstructed design geometry is never a fabrication release."""
        return False

    def field(self, name: str) -> GeometryField | None:
        for item in self.fields:
            if item.field == name:
                return item
        return None

    def as_dict(self) -> dict[str, Any]:
        return {
            "component_id": self.component_id,
            "source_component_id": self.source_component_id,
            "description": self.description,
            "kind": self.kind,
            "geometry_status": self.geometry_status,
            "outline_complete": self.outline_complete,
            "hole_pattern_established": self.hole_pattern_established,
            "hole_diameters_established": self.hole_diameters_established,
            "cuts_determined": self.cuts_determined,
            "fabrication_ready": False,
            "engineering_approved": False,
            "connection_ids": list(self.connection_ids),
            "outline": self.outline.as_dict(),
            "holes": [hole.as_dict() for hole in self.holes],
            "hole_pattern": self.hole_pattern.as_dict(),
            "hole_count": (
                self.hole_count_field.as_dict()
                if self.hole_count_field is not None else None),
            "hole_diameters": self.hole_diameters.as_dict(),
            "cuts": [cut.as_dict() for cut in self.cuts],
            "orientation": self.orientation.as_dict(),
            "grouping": self.grouping.as_dict(),
            "coordinate_frame": self.coordinate_frame.as_dict(),
            "context": dataclasses.asdict(self.context),
            "established_fields": [
                field.field for field in self.established_fields],
            "missing_fields": [
                field.field for field in self.missing_fields],
            "conflicted_fields": [
                field.field for field in self.conflicted_fields],
            "fastener_fields": [
                field.as_dict() for field in self.fastener_fields],
            "fastener_conflicted_fields": [
                field.field for field in self.fastener_conflicted_fields],
            "inferred_fields": [
                field.field for field in self.inferred_fields],
            "manufacturing_missing": list(self.manufacturing_missing),
            "evidence_missing": list(self.evidence_missing),
            "verification_status": self.verification_status,
            "verification_refs": list(self.verification_refs),
            "verification_notes": list(self.verification_notes),
            "fields": [field.as_dict() for field in self.fields],
        }

    def as_schedule_row(self) -> dict[str, Any]:
        return {
            "component_id": self.component_id,
            "source_component_id": self.source_component_id,
            "kind": self.kind,
            "geometry_status": self.geometry_status,
            "outline_complete": self.outline_complete,
            "hole_pattern_established": self.hole_pattern_established,
            "hole_diameters_established": self.hole_diameters_established,
            "cuts_determined": self.cuts_determined,
            "length_mm": self.outline.length.value,
            "width_mm": self.outline.width.value,
            "thickness_mm": self.outline.thickness.value,
            "hole_count": (
                self.hole_count_field.value
                if self.hole_count_field is not None
                and self.hole_count_field.established else None),
            "hole_count_status": (
                self.hole_count_field.status
                if self.hole_count_field is not None else NOT_ESTABLISHED),
            "hole_centres_mm": [
                list(hole.centre.value) for hole in self.holes
                if hole.centre.established],
            "hole_pattern_status": self.hole_pattern.status,
            "hole_diameter_mm": (
                self.hole_diameters.value
                if self.hole_diameters.established else None),
            "hole_diameter_status": self.hole_diameters.status,
            "orientation_status": self.orientation.status,
            "coordinate_frame": self.coordinate_frame.value,
            "coordinate_frame_status": self.coordinate_frame.status,
            "quantity_status": self.grouping.status,
            "connection_ids": list(self.connection_ids),
            "established_field_count": len(self.established_fields),
            "missing_field_count": len(self.missing_fields),
            "conflicted_field_count": len(self.conflicted_fields),
            "missing_fields": [
                field.field for field in self.missing_fields],
            "conflicted_fields": [
                field.field for field in self.conflicted_fields],
            "fastener_fields": [
                field.as_dict() for field in self.fastener_fields],
            "fastener_grade": (
                self.fastener_field("bolt_grade").value
                if self.fastener_field("bolt_grade") is not None else None),
            "fastener_grade_status": (
                self.fastener_field("bolt_grade").status
                if self.fastener_field("bolt_grade") is not None else None),
            "fastener_grade_admitted": (
                self.fastener_field("bolt_grade").established
                if self.fastener_field("bolt_grade") is not None else None),
            "manufacturing_missing": list(self.manufacturing_missing),
            "fabrication_ready": False,
            "engineering_approved": False,
            "verification_status": self.verification_status,
            "verification_refs": list(self.verification_refs),
        }


# ======================================================================================
# Evidence adapters
# ======================================================================================
def _source_from_evidence(
    entry: Mapping[str, Any] | None,
    *,
    source_files: Mapping[str, str],
    source_roles: Mapping[str, str],
    annotation_reference: str | None = None,
) -> GeometrySource | None:
    if not entry:
        return None
    source_id = str(entry.get("source_id") or "").strip()
    if not source_id:
        return None
    bbox = entry.get("bbox")
    return GeometrySource(
        source_id=source_id,
        file_name=source_files.get(source_id, source_id),
        role=source_roles.get(source_id, "DESIGN_STRUCTURAL"),
        drawing_number=entry.get("drawing_number"),
        revision=entry.get("revision"),
        page_number=entry.get("page_number"),
        detail_reference=entry.get("detail_reference"),
        annotation_reference=(
            annotation_reference
            or entry.get("annotation_reference")
            or entry.get("field")),
        bbox=tuple(bbox) if bbox else None,
        document_sha256=entry.get("document_sha256"),
        interpretation=entry.get("interpretation"),
        scope_limitation=entry.get("scope_limitation"),
    )


def _calculation_from(entry: Mapping[str, Any] | None) -> str | None:
    """Extract an explicit arithmetic derivation from the captured evidence."""
    if not entry:
        return None
    source = entry.get("source") or {}
    interpretation = source.get("interpretation") or entry.get("interpretation")
    if not interpretation:
        return None
    text = str(interpretation)
    if "=" in text or "chain" in text.lower() or "+" in text:
        return text
    return None


def _field_from_entry(
    entity_type: str, entity_id: str, field: str,
    entry: Mapping[str, Any] | None,
    *,
    source_files: Mapping[str, str],
    source_roles: Mapping[str, str],
    unit: str | None = None,
    missing_reason: str,
) -> GeometryField:
    if not entry:
        return not_established_field(
            entity_type, entity_id, field, reason=missing_reason, unit=unit)

    source = _source_from_evidence(
        entry.get("source"), source_files=source_files,
        source_roles=source_roles, annotation_reference=field)
    raw_status = entry.get("status")
    status = translate_component_status(raw_status)
    classification = str(entry.get("classification") or "")
    note = entry.get("note")
    value = entry.get("value")
    admitted = bool(entry.get("admitted"))

    if status == CONFLICTED or classification == "CONFLICTED":
        conflict_id = entry.get("conflict_id")
        if not conflict_id:
            raise GeometryRefused(
                "CONFLICT_WITHOUT_ID",
                f"{entity_id}.{field} is conflicted but the capture names no conflict")
        return conflicted_field(
            entity_type, entity_id, field,
            conflict_id=str(conflict_id),
            reason=str(note or "competing admitted readings are not resolved"),
            recorded_value=value, source=source, unit=unit,
            evidence_status=raw_status)

    if status is None:
        # Unknown/unsupported/missing evidence status: never fall through to FACT.
        unknown_reason = (
            f"unknown evidence status {raw_status!r}; not admitted as design "
            "evidence"
            if raw_status else
            "missing evidence status; not admitted as design evidence")
        if note:
            unknown_reason = f"{note}; {unknown_reason}"
        if value is None:
            return not_established_field(
                entity_type, entity_id, field,
                reason=unknown_reason, unit=unit)
        return unresolved_field(
            entity_type, entity_id, field, value,
            reason=unknown_reason,
            source=source, unit=unit, evidence_status=raw_status)

    if status == ENGINEERING_APPROVAL_REQUIRED:
        return engineering_approval_required_field(
            entity_type, entity_id, field, value=value,
            reason=str(note or "engineering approval required"))

    if not admitted or status in (UNRESOLVED, NOT_ESTABLISHED):
        if value is None:
            return not_established_field(
                entity_type, entity_id, field,
                reason=str(note or missing_reason), unit=unit)
        return unresolved_field(
            entity_type, entity_id, field, value,
            reason=str(note or "observed but not admitted as design evidence"),
            source=source, unit=unit, evidence_status=raw_status)

    calculation = _calculation_from(entry)
    if status == DERIVED:
        return derived_field(
            entity_type, entity_id, field, value, source=source,
            calculation=calculation
            or "derived in the admitted M34 component evidence matrix",
            unit=unit, evidence_status=raw_status)
    if status == INFERENCE:
        return _inference(field, entity_type, entity_id, value, source, note)
    # Only a recognised FACT reaches here; unknown statuses were refused above.
    if source is None:
        return not_established_field(
            entity_type, entity_id, field,
            reason=(
                "the capture is admitted but carries no traceable design source, "
                "so the value is not admitted to geometry"),
            unit=unit)
    return fact_field(
        entity_type, entity_id, field, value, source=source, unit=unit,
        calculation=calculation, evidence_status=raw_status)


def _inference(
    field: str, entity_type: str, entity_id: str, value: Any,
    source: GeometrySource | None, note: Any,
) -> GeometryField:
    return GeometryField(
        entity_type=entity_type, entity_id=entity_id, field=field, value=value,
        status=INFERENCE, source=source,
        reason=str(note or "observed context only; not admitted geometry"))


def _point_field(
    entity_type: str, entity_id: str, field: str, point: Sequence[Any],
    *, source: GeometrySource, unit: str = "mm",
) -> GeometryField:
    if not isinstance(point, (list, tuple)) or len(point) != 2:
        raise GeometryRefused(
            "HOLE_CENTRE_INVALID",
            f"{entity_id}.{field} is not a two-number coordinate: {point!r}")
    x, y = point
    if not all(isinstance(item, (int, float)) for item in (x, y)):
        raise GeometryRefused(
            "HOLE_CENTRE_INVALID",
            f"{entity_id}.{field} is not numeric: {point!r}")
    return fact_field(
        entity_type, entity_id, field, (float(x), float(y)),
        source=source, unit=unit, coordinates=(float(x), float(y)))


def _hole_diameter_field(
    entity_type: str, entity_id: str, field: str,
    *, source: GeometrySource | None, kind: str,
) -> GeometryField:
    return not_established_field(
        entity_type, entity_id, field, unit="mm",
        reason=(
            "no hole diameter is printed. An M16/M12 bolt or anchor designation "
            "is a nominal fastener size, not a hole diameter; no clearance or "
            "hole diameter is inferred. "
            f"Fastener evidence class: {kind}."))


# ======================================================================================
# Public builder
# ======================================================================================
def build_component_geometry(
    part_row: Mapping[str, Any],
    *,
    source_files: Mapping[str, str],
    source_roles: Mapping[str, str] | None = None,
    context: ComponentContext | None = None,
    connection_ids: Sequence[str] | None = None,
) -> ComponentGeometry:
    """Reconstruct one component from an admitted component-evidence row."""
    if not isinstance(part_row, Mapping):
        raise GeometryRefused("PART_ROW_INVALID", "part_row must be a mapping")
    component_id = str(part_row.get("part_id") or part_row.get("component_id") or "")
    if not component_id:
        raise GeometryRefused("PART_ID_MISSING", "part_row has no part_id")
    roles = dict(source_roles or {})
    ctx = context or ComponentContext(component_id=component_id)
    evidence = part_row.get("field_evidence") or {}
    if not isinstance(evidence, Mapping):
        raise GeometryRefused(
            "FIELD_EVIDENCE_INVALID",
            f"{component_id}.field_evidence must be a mapping")

    length = _field_from_entry(
        "PART", component_id, "outline_length_mm",
        evidence.get("outline_length_mm"),
        source_files=source_files, source_roles=roles, unit="mm",
        missing_reason=(
            "no admitted outline length. The printed dimension chain is "
            "incomplete, so the remaining dimension is not inferred."))
    width = _field_from_entry(
        "PART", component_id, "outline_width_mm",
        evidence.get("outline_width_mm"),
        source_files=source_files, source_roles=roles, unit="mm",
        missing_reason=(
            "no admitted outline width. The printed dimension chain is "
            "incomplete, so the remaining dimension is not inferred."))
    thickness = _field_from_entry(
        "PART", component_id, "outline_thickness_mm",
        evidence.get("outline_thickness_mm"),
        source_files=source_files, source_roles=roles, unit="mm",
        missing_reason=(
            "no admitted plate thickness is printed on the component detail."))

    holes: list[HoleFeature] = []
    centres_entry = evidence.get("hole_centres_mm")
    centres: Sequence[Any] = ()
    if isinstance(centres_entry, Mapping) and centres_entry.get("admitted"):
        raw = centres_entry.get("value")
        if isinstance(raw, (list, tuple)):
            centres = raw
    if centres:
        centre_source = _source_from_evidence(
            (centres_entry or {}).get("source"), source_files=source_files,
            source_roles=roles, annotation_reference="hole_centres_mm")
        if centre_source is None:
            raise GeometryRefused(
                "HOLE_CENTRES_WITHOUT_SOURCE",
                f"{component_id} has printed hole centres but no design source")
        for index, point in enumerate(centres, start=1):
            hole_id = f"H{index:03d}"
            centre = _point_field(
                "PART", f"{component_id}.{hole_id}",
                f"hole_{index:03d}_centre_mm", point, source=centre_source)
            diameter = _hole_diameter_field(
                "PART", f"{component_id}.{hole_id}",
                f"hole_{index:03d}_diameter_mm",
                source=None, kind=ctx.fastener_kind)
            holes.append(HoleFeature(
                hole_id=hole_id, kind=ctx.fastener_kind,
                centre=centre, diameter=diameter,
                pattern_id=f"{component_id}-PATTERN-01"))
        hole_pattern = derived_field(
            "PART", component_id, "hole_pattern",
            tuple((float(point[0]), float(point[1])) for point in centres),
            source=centre_source, unit="mm",
            calculation=(
                f"{len(centres)} printed hole-centre coordinates; positions "
                "retained exactly as admitted, not re-measured from a raster."))
        hole_count_field = derived_field(
            "PART", component_id, "hole_count", len(centres),
            source=centre_source, unit="count",
            calculation=f"{len(centres)} printed hole centres = {len(centres)} holes")
        if all(hole.sized for hole in holes):
            hole_diameters = derived_field(
                "PART", component_id, "hole_diameters_mm",
                tuple(hole.diameter.value for hole in holes),
                source=holes[0].diameter.source, unit="mm",
                calculation="all printed hole diameters retained")
        else:
            hole_diameters = not_established_field(
                "PART", component_id, "hole_diameters_mm", unit="mm",
                reason=(
                    f"{len(holes)} hole position(s) are printed but no hole "
                    "diameter is printed. An M16/M12 designation is not a hole "
                    "diameter and no clearance is inferred."))
    else:
        hole_pattern = not_established_field(
            "PART", component_id, "hole_pattern",
            reason=(
                "no printed hole-centre pattern is admitted. A bolt group on a "
                "connection detail is not a component hole pattern."))
        # A count without positions is still evidence; it is not a hole pattern.
        count_entry = evidence.get("hole_count")
        if isinstance(count_entry, Mapping):
            hole_count_field = _field_from_entry(
                "PART", component_id, "hole_count", count_entry,
                source_files=source_files, source_roles=roles, unit="count",
                missing_reason="no printed hole count.")
        else:
            hole_count_field = None
        hole_diameters = not_established_field(
            "PART", component_id, "hole_diameters_mm", unit="mm",
            reason=(
                "no hole count, centre or diameter is admitted. Absence of a "
                "hole callout is not a no-hole instruction."))

    cuts: list[CutFeature] = []
    for feature_field, feature_type in (
            ("slot_geometry", "SLOT"),
            ("cutout_geometry", "CUTOUT"),
            ("notch_geometry", "NOTCH")):
        entry = evidence.get(feature_field)
        if isinstance(entry, Mapping):
            geometry = _field_from_entry(
                "PART", component_id, feature_field, entry,
                source_files=source_files, source_roles=roles,
                missing_reason=(
                    f"no admitted {feature_type.lower()} geometry."))
        elif part_row.get(feature_field) is not None:
            raise GeometryRefused(
                "CUT_WITHOUT_PROVENANCE",
                f"{component_id}.{feature_field} has a value but no evidence entry")
        else:
            geometry = not_established_field(
                "PART", component_id, feature_field,
                reason=(
                    f"no {feature_type.lower()} geometry is printed on the "
                    "admitted detail. Absence of a callout is not a "
                    f"no-{feature_type.lower()} instruction."))
        cuts.append(CutFeature(
            feature_id=f"{component_id}-{feature_type}", feature_type=feature_type,
            geometry=geometry))

    orientation = not_established_field(
        "PART", component_id, "orientation",
        reason=(
            "no component orientation or coordinate frame is printed on the "
            "admitted detail; drawing-local coordinates are not a fabrication "
            "orientation."))
    frame_source = (
        length.source or width.source or thickness.source
        or (holes[0].centre.source if holes else None))
    if frame_source is not None:
        coordinate_frame = derived_field(
            "PART", component_id, "coordinate_frame", "DRAWING_LOCAL_MM",
            source=frame_source,
            calculation=(
                "printed outline dimensions and hole centres are retained in "
                "the detail's drawing-local millimetre frame; no global project "
                "frame, origin tying or fabrication orientation is printed or "
                "claimed."))
    else:
        coordinate_frame = not_established_field(
            "PART", component_id, "coordinate_frame",
            reason=(
                "no admitted plan geometry exists from which to establish even "
                "a drawing-local coordinate frame."))
    quantity_value = part_row.get("quantity")
    if quantity_value is None:
        grouping = not_established_field(
            "PART", component_id, "quantity", unit="count",
            reason=(
                "physical quantity is not established. Repeated schedule/detail "
                "appearances are not a quantity."))
    else:
        quantity_entry = evidence.get("quantity")
        if isinstance(quantity_entry, Mapping):
            grouping = _field_from_entry(
                "PART", component_id, "quantity", quantity_entry,
                source_files=source_files, source_roles=roles, unit="count",
                missing_reason="no admitted physical quantity.")
        else:
            raise GeometryRefused(
                "QUANTITY_WITHOUT_PROVENANCE",
                f"{component_id}.quantity has a value but no evidence entry")

    missing_manufacturing = tuple(
        str(item) for item in (part_row.get("missing_fields") or ()))
    evidence_missing = tuple(
        str(item) for item in (part_row.get("unresolved_fields") or ()))

    fastener_fields: list[GeometryField] = []
    for fastener_field in ("bolt_type", "bolt_size", "bolt_quantity", "bolt_grade"):
        entry = evidence.get(fastener_field)
        if not isinstance(entry, Mapping):
            continue
        fastener_fields.append(_field_from_entry(
            "PART", component_id, fastener_field, entry,
            source_files=source_files, source_roles=roles,
            unit="count" if fastener_field == "bolt_quantity" else None,
            missing_reason=(
                f"no admitted {fastener_field} evidence on the component detail.")))

    resolved_connection_ids = tuple(
        str(item) for item in (
            part_row.get("connection_ids") or connection_ids or ()))

    return ComponentGeometry(
        component_id=component_id,
        source_component_id=part_row.get("source_component_id"),
        description=part_row.get("description"),
        kind=part_row.get("kind") or part_row.get("plate_type"),
        outline=PlateOutline(
            profile="RECTANGLE", length=length, width=width,
            thickness=thickness),
        holes=tuple(holes),
        hole_pattern=hole_pattern,
        hole_count_field=hole_count_field,
        hole_diameters=hole_diameters,
        cuts=tuple(cuts),
        orientation=orientation,
        grouping=grouping,
        coordinate_frame=coordinate_frame,
        connection_ids=resolved_connection_ids,
        context=ctx,
        fastener_fields=tuple(fastener_fields),
        manufacturing_missing=missing_manufacturing,
        evidence_missing=evidence_missing,
    )


def build_all_component_geometries(
    part_rows: Iterable[Mapping[str, Any]],
    *,
    source_files: Mapping[str, str],
    source_roles: Mapping[str, str] | None = None,
    contexts: Mapping[str, ComponentContext] | None = None,
    connection_ids_by_part: Mapping[str, Sequence[str]] | None = None,
    priority_ids: Sequence[str] = ("SS-PT-0014", "SS-PT-0013"),
) -> tuple[ComponentGeometry, ...]:
    """Build every component, highest-value evidence first.

    Priority order is explicit rather than incidental: SS-PT-0014, then
    SS-PT-0013, then the remaining components in their admitted row order.
    """
    contexts = dict(contexts or {})
    rows = list(part_rows)
    built: dict[str, ComponentGeometry] = {}
    for row in rows:
        component_id = str(row.get("part_id") or "")
        if not component_id:
            raise GeometryRefused("PART_ID_MISSING", "part_row has no part_id")
        if component_id in built:
            raise GeometryRefused(
                "DUPLICATE_COMPONENT", f"{component_id} appears twice")
        built[component_id] = build_component_geometry(
            row, source_files=source_files, source_roles=source_roles,
            context=contexts.get(component_id),
            connection_ids=(connection_ids_by_part or {}).get(component_id))
    ordered: list[ComponentGeometry] = []
    seen: set[str] = set()
    for component_id in priority_ids:
        if component_id in built:
            ordered.append(built[component_id])
            seen.add(component_id)
    for row in rows:
        component_id = str(row.get("part_id"))
        if component_id not in seen:
            ordered.append(built[component_id])
            seen.add(component_id)
    return tuple(ordered)


def component_geometry_summary(
    components: Sequence[ComponentGeometry],
) -> dict[str, Any]:
    status_counts = {status: 0 for status in _GEOMETRY_STATUSES}
    for component in components:
        status_counts[component.geometry_status] += 1
    return {
        "component_count": len(components),
        "geometry_status_counts": status_counts,
        "outline_complete_count": sum(
            1 for item in components if item.outline_complete),
        "with_established_hole_pattern_count": sum(
            1 for item in components if item.hole_pattern_established),
        "with_established_hole_diameter_count": sum(
            1 for item in components if item.hole_diameters_established),
        "with_cuts_determined_count": sum(
            1 for item in components if item.cuts_determined),
        "with_orientation_count": sum(
            1 for item in components if item.orientation.established),
        "with_coordinate_frame_count": sum(
            1 for item in components if item.coordinate_frame.established),
        "with_quantity_count": sum(
            1 for item in components if item.grouping.established),
        "established_field_count": sum(
            len(item.established_fields) for item in components),
        "missing_field_count": sum(
            len(item.missing_fields) for item in components),
        "conflicted_field_count": sum(
            len(item.conflicted_fields) for item in components),
        "fastener_conflicted_field_count": sum(
            len(item.fastener_conflicted_fields) for item in components),
        "fabrication_ready_count": 0,
        "statement": (
            "Reconstructed design geometry only. No component is fabrication-"
            "ready, engineering-approved or independently verified."),
    }
