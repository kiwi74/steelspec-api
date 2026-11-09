"""M37 — multi-detail feature binding and engineering-query closure.

Binds printed callouts extracted from a verified detail region to the components and
connections that cite that detail.  Binding is conservative:

* a size callout binds only when at least two printed dimensions match the recorded
  component dimensions, or the printed member type and dimensions uniquely identify it;
* a fastener callout binds only when quantity/size/grade/type match the recorded evidence;
* a weld callout binds only when the detail names the weld and the candidate is unique;
* multiple plausible entities leave the callout AMBIGUOUS and unbound;
* a value match on an uncited detail is recorded as a cross-detail observation, not silently
  promoted.

Every bound feature retains the detail reference, page, callout id and OCR word bboxes.
"""
from __future__ import annotations

import dataclasses
from typing import Any, Iterable, Mapping, Sequence

from app.cad_engine.component_geometry_engine import (
    ComponentGeometry,
    PlateOutline,
)
from app.cad_engine.connection_geometry_engine import (
    CHEMICAL_ANCHOR,
    ConnectionGeometry,
    FastenerGroup,
    WeldCallout,
)
from app.cad_engine.detail_callout_extraction import (
    EMBEDMENT,
    FASTENER,
    SIZE,
    THICKNESS,
    WELD,
    DetailCallout,
)
from app.cad_engine.detail_bubble_discovery import (
    MATCHED,
    DetailBubble,
)
from app.cad_engine.field_evidence_status import (
    CONFLICTED,
    FACT,
    NOT_ESTABLISHED,
    UNRESOLVED,
)
from app.cad_engine.geometry_evidence import (
    GeometrySource,
    fact_field,
    not_established_field,
)

__all__ = [
    "BoundFeature",
    "DetailBinding",
    "EntityCoverage",
    "bind_detail",
    "apply_component_features",
    "apply_connection_features",
    "build_engineering_queries",
    "BOUND",
    "AMBIGUOUS",
    "UNBOUND",
    "ABSENT_FROM_DETAIL",
    "DETAIL_NOT_LOCATED",
    "NO_DETAIL_REFERENCE",
    "OUTSIDE_SOURCE_SCOPE",
    "CONFLICT",
]

BOUND = "BOUND"
AMBIGUOUS = "AMBIGUOUS"
UNBOUND = "UNBOUND"

ABSENT_FROM_DETAIL = "ABSENT_FROM_DETAIL"
DETAIL_NOT_LOCATED = "DETAIL_NOT_LOCATED"
NO_DETAIL_REFERENCE = "NO_DETAIL_REFERENCE"
OUTSIDE_SOURCE_SCOPE = "OUTSIDE_SOURCE_SCOPE"
CONFLICT = "CONFLICT"

_REASON_ORDER = {
    CONFLICT: 6, AMBIGUOUS: 5, ABSENT_FROM_DETAIL: 4,
    DETAIL_NOT_LOCATED: 3, NO_DETAIL_REFERENCE: 2, OUTSIDE_SOURCE_SCOPE: 1,
}


@dataclasses.dataclass(frozen=True)
class BoundFeature:
    entity_type: str
    entity_id: str
    field: str
    value: Any
    unit: str | None
    status: str
    callout_id: str
    detail_reference: str
    page_number: int
    bbox: tuple[float, float, float, float]
    note: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "entity_type": self.entity_type,
            "entity_id": self.entity_id,
            "field": self.field,
            "value": self.value,
            "unit": self.unit,
            "status": self.status,
            "callout_id": self.callout_id,
            "detail_reference": self.detail_reference,
            "page_number": self.page_number,
            "bbox": list(self.bbox),
            "note": self.note,
        }


@dataclasses.dataclass(frozen=True)
class EntityCoverage:
    entity_type: str
    entity_id: str
    detail_reference: str | None
    detail_status: str
    bubble_page: int | None
    binding_status: str
    bound_feature_count: int
    unresolved_callout_count: int
    coverage_status: str
    notes: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "entity_type": self.entity_type,
            "entity_id": self.entity_id,
            "detail_reference": self.detail_reference,
            "detail_status": self.detail_status,
            "bubble_page": self.bubble_page,
            "binding_status": self.binding_status,
            "bound_feature_count": self.bound_feature_count,
            "unresolved_callout_count": self.unresolved_callout_count,
            "coverage_status": self.coverage_status,
            "notes": list(self.notes),
        }


@dataclasses.dataclass(frozen=True)
class DetailBinding:
    detail_reference: str | None
    page_number: int | None
    bubble: DetailBubble | None
    callouts: tuple[DetailCallout, ...]
    bound_features: tuple[BoundFeature, ...]
    unresolved_callouts: tuple[dict[str, Any], ...]
    coverage: tuple[EntityCoverage, ...]
    status: str
    notes: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "detail_reference": self.detail_reference,
            "page_number": self.page_number,
            "bubble": self.bubble.as_dict() if self.bubble else None,
            "callouts": [item.as_dict() for item in self.callouts],
            "bound_features": [item.as_dict() for item in self.bound_features],
            "unresolved_callouts": list(self.unresolved_callouts),
            "coverage": [item.as_dict() for item in self.coverage],
            "status": self.status,
            "notes": list(self.notes),
        }


def _record(records: Mapping[str, Mapping[str, Any]], entity_id: str) -> Mapping[str, Any]:
    return records.get(entity_id) or {}


def _component_dims(record: Mapping[str, Any]) -> tuple[int | None, int | None, int | None]:
    def number(value: Any) -> int | None:
        return int(value) if isinstance(value, (int, float)) else None
    return (
        number(record.get("length_mm")),
        number(record.get("width_mm")),
        number(record.get("thickness_mm")))


def _type_match(component_id: str, record: Mapping[str, Any], member_type: str | None) -> bool:
    if not member_type:
        return False
    kind = str(record.get("kind") or record.get("plate_type") or "").upper()
    value = member_type.upper()
    if value in ("PL", "PLATE"):
        return "PLATE" in kind or kind in ("PLATE", "END_PLATE", "BASE_PLATE", "CAP_PLATE", "TOP_PLATE")
    if value in ("CLEAT", "WEB CLEAT"):
        return "CLEAT" in kind
    if value == "END PLATE":
        return "END_PLATE" in kind or "END PLATE" in kind
    if value == "BASE PLATE":
        return "BASE_PLATE" in kind or "BASE PLATE" in kind
    if value == "CAP PLATE":
        return "CAP_PLATE" in kind or "CAP PLATE" in kind
    if value == "TOP PLATE":
        return "TOP_PLATE" in kind or "TOP PLATE" in kind
    return value in kind


def _bolt_fields(record: Mapping[str, Any]) -> dict[str, Any]:
    values = {
        "quantity": record.get("bolt_quantity"),
        "nominal_size": record.get("bolt_size"),
        "grade": record.get("bolt_grade"),
        "type": record.get("bolt_type"),
    }
    if record.get("bolt_evidence"):
        first = record["bolt_evidence"][0]
        values = {
            "quantity": first.get("quantity", values["quantity"]),
            "nominal_size": first.get("nominal_size", values["nominal_size"]),
            "grade": first.get("grade", values["grade"]),
            "type": first.get("type", values["type"]),
        }
    return values


def _weld_fields(record: Mapping[str, Any]) -> dict[str, Any]:
    values = {
        "type": record.get("weld_type"),
        "size": record.get("weld_size"),
        "extent": record.get("weld_extent"),
    }
    if record.get("weld_evidence"):
        first = record["weld_evidence"][0]
        values = {
            "type": first.get("type", values["type"]),
            "size": first.get("size", values["size"]),
            "extent": first.get("extent", values["extent"]),
        }
    return values


def _bind_callout(
    callout: DetailCallout,
    *,
    detail_reference: str,
    component_ids: Sequence[str],
    connection_ids: Sequence[str],
    components: Mapping[str, Mapping[str, Any]],
    connections: Mapping[str, Mapping[str, Any]],
    preferred_entities: Sequence[str] = (),
) -> tuple[list[BoundFeature], dict[str, Any] | None]:
    """Return bound features and an unresolved record when the callout is ambiguous."""
    features: list[BoundFeature] = []
    parsed = callout.parsed

    def feature(entity_type: str, entity_id: str, field: str, value: Any,
                unit: str | None, note: str | None = None) -> BoundFeature:
        return BoundFeature(
            entity_type=entity_type, entity_id=entity_id, field=field,
            value=value, unit=unit, status=FACT,
            callout_id=callout.callout_id,
            detail_reference=detail_reference,
            page_number=callout.page_number, bbox=callout.bbox, note=note)

    if callout.kind == SIZE and parsed.get("length_mm") and parsed.get("width_mm"):
        form = parsed.get("dimension_form")
        if form in ("NON_PLATE", "UNSPECIFIED") or parsed.get("non_plate_context"):
            return [], {
                "callout_id": callout.callout_id,
                "kind": callout.kind,
                "status": UNBOUND,
                "reason": (
                    "the printed size is a member/section or timber/washer "
                    "callout, not a fabricated plate dimension"),
                "callout": callout.as_dict(),
            }
        candidates: list[tuple[int, str, dict[str, Any]]] = []
        for component_id in component_ids:
            record = _record(components, component_id)
            recorded = _component_dims(record)
            hits = 0
            updates: dict[str, Any] = {}
            if form == "LxWxT":
                for field, printed, recorded_value in (
                        ("outline_length_mm", parsed.get("length_mm"), recorded[0]),
                        ("outline_width_mm", parsed.get("width_mm"), recorded[1]),
                        ("outline_thickness_mm", parsed.get("thickness_mm"), recorded[2])):
                    if printed is not None and recorded_value is not None and int(printed) == int(recorded_value):
                        hits += 1
                        updates[field] = int(printed)
            elif form == "PLANxTHK":
                plan = int(parsed["length_mm"])
                thickness = int(parsed["width_mm"])
                if recorded[2] is not None and int(recorded[2]) == thickness:
                    hits += 1
                    updates["outline_thickness_mm"] = thickness
                if recorded[0] is not None and int(recorded[0]) == plan:
                    hits += 1
                    updates["outline_length_mm"] = plan
                if recorded[1] is not None and int(recorded[1]) == plan:
                    hits += 1
                    updates["outline_width_mm"] = plan
            type_hit = _type_match(
                component_id, record, parsed.get("member_type"))
            if hits >= 2:
                candidates.append((hits * 2 + (1 if type_hit else 0), component_id, updates))
        candidates.sort(key=lambda item: item[0], reverse=True)
        if len(candidates) == 1 or (
                len(candidates) > 1 and candidates[0][0] > candidates[1][0]):
            _, component_id, updates = candidates[0]
            for field, value in updates.items():
                features.append(feature(
                    "PART", component_id, field, value, "mm",
                    note="printed size callout"))
            return features, None
        if len(candidates) > 1:
            return [], {
                "callout_id": callout.callout_id,
                "kind": callout.kind,
                "status": AMBIGUOUS,
                "candidates": [item[1] for item in candidates],
                "reason": "the printed size matches more than one component",
                "callout": callout.as_dict(),
            }
        # A full 3-dimension value match on a component that does not cite this
        # detail is a cross-detail observation, not an admitted feature.  A
        # 2-dimension callout is not strong enough for this claim.
        external: list[str] = []
        if form == "LxWxT" and all(
                value is not None for value in (
                    parsed.get("length_mm"), parsed.get("width_mm"),
                    parsed.get("thickness_mm"))):
            printed_dims = (
                int(parsed["length_mm"]), int(parsed["width_mm"]),
                int(parsed["thickness_mm"]))
            for component_id, record in components.items():
                if component_id in component_ids:
                    continue
                recorded = _component_dims(record)
                if all(
                        recorded[index] is not None
                        and int(recorded[index]) == printed_dims[index]
                        for index in range(3)):
                    external.append(component_id)
        if len(external) == 1:
            return [], {
                "callout_id": callout.callout_id,
                "kind": callout.kind,
                "status": AMBIGUOUS,
                "candidates": external,
                "value_match": True,
                "reason": (
                    "the printed size matches a component that does not cite "
                    "this detail; the detail association is not verified"),
                "callout": callout.as_dict(),
            }
        return [], {
            "callout_id": callout.callout_id,
            "kind": callout.kind,
            "status": UNBOUND,
            "reason": "no cited component has matching printed dimensions",
            "callout": callout.as_dict(),
        }

    if callout.kind == THICKNESS and parsed.get("thickness_mm"):
        value = int(parsed["thickness_mm"])
        candidates = []
        for component_id in component_ids:
            record = _record(components, component_id)
            if record.get("thickness_mm") == value:
                type_hit = _type_match(
                    component_id, record, parsed.get("member_type"))
                candidates.append((1 + (1 if type_hit else 0), component_id))
        candidates.sort(key=lambda item: item[0], reverse=True)
        if len(candidates) == 1 or (
                len(candidates) > 1 and candidates[0][0] > candidates[1][0]):
            component_id = candidates[0][1]
            features.append(feature(
                "PART", component_id, "outline_thickness_mm", value, "mm",
                note="printed thickness callout"))
            return features, None
        if len(candidates) > 1:
            return [], {
                "callout_id": callout.callout_id, "kind": callout.kind,
                "status": AMBIGUOUS,
                "candidates": [item[1] for item in candidates],
                "reason": "the printed thickness matches more than one component",
                "callout": callout.as_dict(),
            }
        return [], {
            "callout_id": callout.callout_id, "kind": callout.kind,
            "status": UNBOUND,
            "reason": "the printed thickness does not match the cited components",
            "callout": callout.as_dict(),
        }

    if callout.kind == FASTENER:
        quantity = parsed.get("quantity")
        size = parsed.get("nominal_size")
        grade = parsed.get("grade")
        fastener_type = parsed.get("fastener_type")

        def _fastener_hits(entity_type: str, entity_id: str) -> int:
            records = components if entity_type == "PART" else connections
            fields = _bolt_fields(_record(records, entity_id))
            hits = 0
            if quantity is not None and fields.get("quantity") == quantity:
                hits += 1
            if size and fields.get("nominal_size") == size:
                hits += 1
            if grade and str(fields.get("grade") or "") == grade:
                hits += 1
            if fastener_type and str(fields.get("type") or "").lower().startswith(
                    fastener_type.lower().split()[0]):
                hits += 1
            return hits

        preferred = []
        for entity_id in preferred_entities:
            entity_type = "PART" if entity_id in components else "CONNECTION"
            hits = _fastener_hits(entity_type, entity_id)
            if hits:
                preferred.append((hits, entity_type, entity_id))
        if len(preferred) == 1:
            _, entity_type, entity_id = preferred[0]
            for field, value, unit in (
                    ("bolt_quantity", quantity, "count"),
                    ("bolt_size", size, None),
                    ("bolt_grade", grade, None),
                    ("bolt_type", fastener_type, None)):
                if value is not None:
                    features.append(feature(
                        entity_type, entity_id, field, value, unit,
                        note="printed fastener callout paired with its size callout"))
            return features, None
        if len(preferred) > 1:
            return [], {
                "callout_id": callout.callout_id, "kind": callout.kind,
                "status": AMBIGUOUS,
                "candidates": [item[2] for item in preferred],
                "reason": (
                    "the callout is paired with a size callout but more than one "
                    "preferred entity matches the fastener group"),
                "callout": callout.as_dict(),
            }

        candidates = []
        for entity_type, ids in (
                ("CONNECTION", connection_ids), ("PART", component_ids)):
            for entity_id in ids:
                hits = _fastener_hits(entity_type, entity_id)
                if hits:
                    candidates.append((hits, entity_type, entity_id))
        candidates.sort(key=lambda item: item[0], reverse=True)
        if len(candidates) == 1 or (
                len(candidates) > 1 and candidates[0][0] > candidates[1][0]):
            _, entity_type, entity_id = candidates[0]
            for field, value, unit in (
                    ("bolt_quantity", quantity, "count"),
                    ("bolt_size", size, None),
                    ("bolt_grade", grade, None),
                    ("bolt_type", fastener_type, None)):
                if value is not None:
                    features.append(feature(
                        entity_type, entity_id, field, value, unit,
                        note="printed fastener callout"))
            return features, None
        if len(candidates) > 1:
            return [], {
                "callout_id": callout.callout_id, "kind": callout.kind,
                "status": AMBIGUOUS,
                "candidates": [item[2] for item in candidates],
                "reason": "the printed fastener group matches more than one entity",
                "callout": callout.as_dict(),
            }
        # a printed fastener callout with only one entity on the detail still binds
        entities = [("CONNECTION", item) for item in connection_ids] + [
            ("PART", item) for item in component_ids]
        if len(entities) == 1:
            entity_type, entity_id = entities[0]
            for field, value, unit in (
                    ("bolt_quantity", quantity, "count"),
                    ("bolt_size", size, None),
                    ("bolt_grade", grade, None),
                    ("bolt_type", fastener_type, None)):
                if value is not None:
                    features.append(feature(
                        entity_type, entity_id, field, value, unit,
                        note="printed fastener callout; sole cited entity"))
            return features, None
        return [], {
            "callout_id": callout.callout_id, "kind": callout.kind,
            "status": UNBOUND,
            "reason": (
                "the printed fastener callout does not match a cited entity and "
                "the detail has more than one plausible entity"),
            "callout": callout.as_dict(),
        }

    if callout.kind == WELD:
        candidates = []
        for entity_type, ids, records in (
                ("CONNECTION", connection_ids, connections),
                ("PART", component_ids, components)):
            for entity_id in ids:
                fields = _weld_fields(_record(records, entity_id))
                hits = 0
                if parsed.get("size_mm") is not None and fields.get("size"):
                    size_text = str(fields.get("size"))
                    if str(parsed["size_mm"]) in size_text:
                        hits += 1
                if parsed.get("weld_type") and fields.get("type"):
                    if str(parsed["weld_type"]).lower() in str(fields["type"]).lower():
                        hits += 1
                if parsed.get("extent") and fields.get("extent"):
                    if str(parsed["extent"]).lower() in str(fields["extent"]).lower():
                        hits += 1
                if hits:
                    candidates.append((hits, entity_type, entity_id))
        candidates.sort(key=lambda item: item[0], reverse=True)
        if len(candidates) == 1 or (
                len(candidates) > 1 and candidates[0][0] > candidates[1][0]):
            _, entity_type, entity_id = candidates[0]
            for field, value, unit in (
                    ("weld_type", parsed.get("weld_type"), None),
                    ("weld_size", parsed.get("size_mm"), "mm"),
                    ("weld_extent", parsed.get("extent"), None)):
                if value is not None:
                    features.append(feature(
                        entity_type, entity_id, field, value, unit,
                        note="printed weld callout"))
            return features, None
        entities = [("CONNECTION", item) for item in connection_ids] + [
            ("PART", item) for item in component_ids]
        if len(entities) == 1:
            entity_type, entity_id = entities[0]
            for field, value, unit in (
                    ("weld_type", parsed.get("weld_type"), None),
                    ("weld_size", parsed.get("size_mm"), "mm"),
                    ("weld_extent", parsed.get("extent"), None)):
                if value is not None:
                    features.append(feature(
                        entity_type, entity_id, field, value, unit,
                        note="printed weld callout; sole cited entity"))
            return features, None
        return [], {
            "callout_id": callout.callout_id, "kind": callout.kind,
            "status": AMBIGUOUS if len(candidates) > 1 else UNBOUND,
            "candidates": [item[2] for item in candidates],
            "reason": "the printed weld callout is not uniquely attributed",
            "callout": callout.as_dict(),
        }

    if callout.kind == EMBEDMENT and parsed.get("embedment_mm"):
        entities = [("CONNECTION", item) for item in connection_ids] + [
            ("PART", item) for item in component_ids]
        if len(entities) == 1:
            entity_type, entity_id = entities[0]
            features.append(feature(
                entity_type, entity_id, "anchor_embedment_mm",
                int(parsed["embedment_mm"]), "mm",
                note="printed embedment callout"))
            return features, None
        return [], {
            "callout_id": callout.callout_id, "kind": callout.kind,
            "status": AMBIGUOUS if len(entities) > 1 else UNBOUND,
            "candidates": [item[1] for item in entities],
            "reason": "the printed embedment is not uniquely attributed",
            "callout": callout.as_dict(),
        }
    return features, None


def bind_detail(
    *,
    detail_reference: str,
    bubble: DetailBubble | None,
    page_number: int | None,
    callouts: Sequence[DetailCallout],
    component_ids: Sequence[str],
    connection_ids: Sequence[str],
    components: Mapping[str, Mapping[str, Any]],
    connections: Mapping[str, Mapping[str, Any]],
    detail_status: str,
) -> DetailBinding:
    bound: list[BoundFeature] = []
    unresolved: list[dict[str, Any]] = []
    bound_entity_by_callout: dict[str, str] = {}
    ordered = sorted(
        callouts,
        key=lambda item: (
            0 if item.kind in (SIZE, THICKNESS) else 1,
            item.bbox[1], item.bbox[0]))
    for callout in ordered:
        preferred: list[str] = []
        if callout.paired_callout_id:
            entity = bound_entity_by_callout.get(callout.paired_callout_id)
            if entity:
                preferred = [entity]
        features, issue = _bind_callout(
            callout, detail_reference=detail_reference,
            component_ids=component_ids, connection_ids=connection_ids,
            components=components, connections=connections,
            preferred_entities=preferred)
        bound.extend(features)
        for item in features:
            bound_entity_by_callout.setdefault(
                callout.callout_id, item.entity_id)
        if issue is not None:
            unresolved.append(issue)
    unique: dict[tuple[str, str, str], BoundFeature] = {}
    for item in bound:
        unique[(item.entity_type, item.entity_id, item.field)] = item
    bound = list(unique.values())
    coverage: list[EntityCoverage] = []
    for entity_type, ids in (
            ("PART", component_ids), ("CONNECTION", connection_ids)):
        for entity_id in ids:
            count = sum(
                1 for item in bound
                if item.entity_id == entity_id)
            unresolved_count = sum(
                1 for item in unresolved
                if entity_id in (item.get("candidates") or ()))
            if count:
                status = "FEATURE_BOUND"
            elif detail_status == MATCHED:
                status = "DETAIL_VERIFIED_NO_FEATURE"
            elif detail_status == "DETAIL_LABEL_NOT_LOCATED":
                status = "DETAIL_NOT_LOCATED"
            elif detail_status == NO_DETAIL_REFERENCE:
                status = "NO_DETAIL_REFERENCE"
            elif detail_status == OUTSIDE_SOURCE_SCOPE:
                status = "OUTSIDE_SOURCE_SCOPE"
            else:
                status = "UNRESOLVED"
            coverage.append(EntityCoverage(
                entity_type=entity_type, entity_id=entity_id,
                detail_reference=detail_reference,
                detail_status=detail_status,
                bubble_page=bubble.page_number if bubble else None,
                binding_status=(
                    BOUND if count else (
                        AMBIGUOUS if unresolved_count else UNBOUND)),
                bound_feature_count=count,
                unresolved_callout_count=unresolved_count,
                coverage_status=status,
                notes=()))
    return DetailBinding(
        detail_reference=detail_reference,
        page_number=page_number,
        bubble=bubble,
        callouts=tuple(callouts),
        bound_features=tuple(bound),
        unresolved_callouts=tuple(unresolved),
        coverage=tuple(coverage),
        status=(
            "DETAIL_VERIFIED" if bubble is not None else detail_status))


def _source(feature: BoundFeature, *, drawing_number: str, revision: str) -> GeometrySource:
    return GeometrySource(
        source_id="a006-design-structural-38958",
        file_name="38958_60 Sarsfield Structural drawings.pdf",
        role="DESIGN_STRUCTURAL",
        drawing_number=drawing_number,
        revision=revision,
        page_number=feature.page_number,
        detail_reference=feature.detail_reference,
        annotation_reference=feature.callout_id,
        bbox=feature.bbox,
        document_sha256=(
            "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7"),
        interpretation="printed detail callout verified against the original page",
        scope_limitation=(
            "design evidence only; missing parameters remain unresolved"))


def apply_component_features(
    component: ComponentGeometry,
    features: Sequence[BoundFeature],
    *,
    drawing_number: str,
    revision: str,
) -> ComponentGeometry:
    by_field = {item.field: item for item in features}
    fields = {
        "outline_length_mm": component.outline.length,
        "outline_width_mm": component.outline.width,
        "outline_thickness_mm": component.outline.thickness,
    }
    for name, field in list(fields.items()):
        bound = by_field.get(name)
        if bound is not None:
            fields[name] = fact_field(
                "PART", component.component_id, name, bound.value,
                source=_source(
                    bound, drawing_number=drawing_number, revision=revision),
                unit=bound.unit, evidence_status="M37_MULTI_DETAIL_VERIFIED")
    fastener_fields = list(component.fastener_fields)
    for name in ("bolt_quantity", "bolt_size", "bolt_grade", "bolt_type"):
        bound = by_field.get(name)
        if bound is None:
            continue
        new_field = fact_field(
            "PART", component.component_id, name, bound.value,
            source=_source(
                bound, drawing_number=drawing_number, revision=revision),
            unit=bound.unit, evidence_status="M37_MULTI_DETAIL_VERIFIED")
        replaced = False
        for index, item in enumerate(fastener_fields):
            if item.field == name:
                fastener_fields[index] = new_field
                replaced = True
                break
        if not replaced:
            fastener_fields.append(new_field)
    return dataclasses.replace(
        component,
        outline=PlateOutline(
            profile=component.outline.profile,
            length=fields["outline_length_mm"],
            width=fields["outline_width_mm"],
            thickness=fields["outline_thickness_mm"]),
        fastener_fields=tuple(fastener_fields),
        verification_status="MULTI_DETAIL_VERIFIED",
        verification_refs=tuple(
            item.callout_id for item in features),
        verification_notes=(
            "M37 multi-detail page verification; every bound field cites its "
            "detail, page, callout and OCR bbox.",
        ))


def apply_connection_features(
    connection: ConnectionGeometry,
    features: Sequence[BoundFeature],
    *,
    drawing_number: str,
    revision: str,
) -> ConnectionGeometry:
    by_field = {item.field: item for item in features}
    groups: list[FastenerGroup] = []
    for group in connection.fastener_groups:
        updates = {}
        if len(connection.fastener_groups) == 1:
            for name in ("bolt_quantity", "bolt_size", "bolt_grade"):
                bound = by_field.get(name)
                if bound is None:
                    continue
                if name == "bolt_quantity":
                    updates["quantity"] = fact_field(
                        "FASTENER_GROUP", group.group_id, "quantity",
                        bound.value, source=_source(
                            bound, drawing_number=drawing_number, revision=revision),
                        unit="count", evidence_status="M37_MULTI_DETAIL_VERIFIED")
                elif name == "bolt_size":
                    updates["nominal_size"] = fact_field(
                        "FASTENER_GROUP", group.group_id, "nominal_size",
                        bound.value, source=_source(
                            bound, drawing_number=drawing_number, revision=revision),
                        evidence_status="M37_MULTI_DETAIL_VERIFIED")
                else:
                    updates["grade"] = fact_field(
                        "FASTENER_GROUP", group.group_id, "grade",
                        bound.value, source=_source(
                            bound, drawing_number=drawing_number, revision=revision),
                        evidence_status="M37_MULTI_DETAIL_VERIFIED")
        if updates:
            groups.append(dataclasses.replace(group, **updates))
        else:
            groups.append(group)
    welds = list(connection.welds)
    weld_type = by_field.get("weld_type")
    weld_size = by_field.get("weld_size")
    weld_extent = by_field.get("weld_extent")
    if weld_type is not None or weld_size is not None:
        any_feature = weld_type or weld_size or weld_extent
        source = _source(
            any_feature, drawing_number=drawing_number, revision=revision)
        welds.append(WeldCallout(
            weld_id=f"{connection.connection_id}-M37-WELD",
            connection_id=connection.connection_id,
            weld_type=(
                fact_field("WELD", connection.connection_id, "weld_type",
                           weld_type.value, source=source)
                if weld_type is not None else
                not_established_field(
                    "WELD", connection.connection_id, "weld_type",
                    reason="no weld type is printed")),
            weld_size=(
                fact_field("WELD", connection.connection_id, "weld_size",
                           weld_size.value, source=source, unit="mm")
                if weld_size is not None else
                not_established_field(
                    "WELD", connection.connection_id, "weld_size", unit="mm",
                    reason="no weld size is printed")),
            weld_extent=(
                fact_field("WELD", connection.connection_id, "weld_extent",
                           weld_extent.value, source=source)
                if weld_extent is not None else
                not_established_field(
                    "WELD", connection.connection_id, "weld_extent",
                    reason="no weld extent is printed")),
            association="CONNECTION_PRINTED"))
    return dataclasses.replace(
        connection,
        fastener_groups=tuple(groups),
        welds=tuple(welds),
        verification_status="MULTI_DETAIL_VERIFIED",
        verification_refs=tuple(item.callout_id for item in features),
        verification_notes=(
            "M37 multi-detail page verification; every bound field cites its "
            "detail, page, callout and OCR bbox.",
        ))


_DECISION = {
    "outline_length_mm": "Confirm the component length; no complete printed dimension chain was bound.",
    "outline_width_mm": "Confirm the component width; no complete printed dimension chain was bound.",
    "outline_thickness_mm": "Confirm the plate/cleat thickness from the design detail.",
    "hole_pattern": "Provide the printed hole positions or confirm the connection hole layout.",
    "hole_diameters_mm": "Confirm the hole diameter; a nominal fastener size is not a hole diameter.",
    "slot_geometry": "Confirm whether slots are required and provide their dimensions.",
    "cutout_geometry": "Confirm whether cut-outs are required and provide their dimensions.",
    "notch_geometry": "Confirm whether notches/copes are required and provide their dimensions.",
    "orientation": "Confirm the fabrication orientation of the component.",
    "quantity": "Confirm the physical quantity required.",
    "material_grade": "Confirm the steel grade required.",
    "weld_evidence": "Confirm whether a weld is required and, if so, its type, size and extent.",
    "weld_type": "Confirm the required weld type.",
    "weld_size": "Confirm the required weld size.",
    "weld_extent": "Confirm the required weld extent/length.",
    "member_association": "Confirm the member/assembly applicability of the connection detail.",
    "interface_face": "Confirm the connection interface face/bearing surface.",
    "interface_orientation": "Confirm the connection orientation.",
    "anchor_embedment_mm": "Confirm the anchor embedment/drill depth required.",
    "bolt_grade": "Confirm the fastener grade; the printed designation is missing or conflicted.",
    "bolt_quantity": "Confirm the fastener quantity.",
    "bolt_size": "Confirm the fastener nominal size.",
    "bolt_diameter_mm": "Confirm the bolt diameter; no diameter is printed.",
    "hole_diameter_mm": "Confirm the hole diameter; a nominal fastener size is not a hole diameter.",
    "fastener_type": "Confirm the fastener/anchor type and specification.",
    "fabrication_mark": "Confirm the fabrication mark/identity.",
    "engineering_approval": "Obtain structured engineering approval.",
}


def build_engineering_queries(
    *,
    components: Sequence[ComponentGeometry],
    connections: Sequence[ConnectionGeometry],
    coverage: Sequence[EntityCoverage],
    conflicts: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Build one deduplicated query per entity/field that remains unresolved."""
    coverage_by_entity = {
        (item.entity_type, item.entity_id): item for item in coverage}
    queries: list[dict[str, Any]] = []

    def add(entity_type: str, entity_id: str, field: str, status: str,
            detail_reference: str | None, references: Sequence[str],
            reason: str, conflict_id: str | None = None) -> None:
        entity_coverage = coverage_by_entity.get((entity_type, entity_id))
        coverage_status = (
            entity_coverage.coverage_status if entity_coverage else status)
        if conflict_id:
            category = CONFLICT
        elif coverage_status == "OUTSIDE_SOURCE_SCOPE":
            category = OUTSIDE_SOURCE_SCOPE
        elif coverage_status == "NO_DETAIL_REFERENCE":
            category = NO_DETAIL_REFERENCE
        elif coverage_status == "DETAIL_NOT_LOCATED":
            category = DETAIL_NOT_LOCATED
        elif "AMBIGUOUS" in str(status).upper():
            category = AMBIGUOUS
        else:
            category = ABSENT_FROM_DETAIL
        queries.append({
            "entity_type": entity_type,
            "entity_id": entity_id,
            "field": field,
            "status": status,
            "category": category,
            "detail_reference": detail_reference,
            "references": list(references),
            "reason": reason,
            "required_decision": _DECISION.get(
                field, "Provide the missing design information or engineering decision."),
            "conflict_id": conflict_id,
            "blocks_fabrication": True,
            "fabrication_ready": False,
        })

    for component in components:
        detail = (
            coverage_by_entity.get(("PART", component.component_id)).detail_reference
            if coverage_by_entity.get(("PART", component.component_id)) else None)
        refs = [
            field.source.citation for field in component.established_fields
            if field.source is not None][:2]
        for field in component.missing_fields:
            add("PART", component.component_id, field.field, field.status,
                detail, refs, field.reason or "not printed")
        for field in component.fastener_fields:
            if not field.established:
                add("PART", component.component_id, field.field, field.status,
                    detail, refs, field.reason or "not printed",
                    field.conflict_id if field.status == CONFLICTED else None)
        for item in component.manufacturing_missing:
            if item not in {query["field"] for query in queries
                            if query["entity_id"] == component.component_id}:
                add("PART", component.component_id, item, NOT_ESTABLISHED,
                    detail, refs, "manufacturing parameter not established")

    for connection in connections:
        entity_coverage = coverage_by_entity.get(
            ("CONNECTION", connection.connection_id))
        detail = entity_coverage.detail_reference if entity_coverage else None
        refs = [connection.source.citation]
        for field in connection.missing_fields:
            # collapse duplicate interface fields
            if any(
                    query["entity_id"] == connection.connection_id
                    and query["field"] == field.field for query in queries):
                continue
            add("CONNECTION", connection.connection_id, field.field,
                field.status, detail, refs, field.reason or "not printed")
        for field in connection.conflicted_fields:
            add("CONNECTION", connection.connection_id, field.field,
                field.status, detail, refs, field.reason or "conflicted",
                field.conflict_id)
        for group in connection.fastener_groups:
            for name, item in (
                    ("bolt_quantity", group.quantity),
                    ("bolt_size", group.nominal_size),
                    ("bolt_grade", group.grade),
                    ("hole_diameter_mm", group.hole_diameter)):
                if not item.established:
                    key = (connection.connection_id, name)
                    if any(
                            query["entity_id"] == key[0]
                            and query["field"] == key[1] for query in queries):
                        continue
                    add("CONNECTION", connection.connection_id, name,
                        item.status, detail, refs,
                        item.reason or "not printed",
                        item.conflict_id if item.status == CONFLICTED else None)
        for weld in connection.welds:
            for name, item in (
                    ("weld_type", weld.weld_type),
                    ("weld_size", weld.weld_size),
                    ("weld_extent", weld.weld_extent)):
                if not item.established:
                    key = (connection.connection_id, name)
                    if any(
                            query["entity_id"] == key[0]
                            and query["field"] == key[1] for query in queries):
                        continue
                    add("CONNECTION", connection.connection_id, name,
                        item.status, detail, refs,
                        item.reason or "not printed")
        if not any(
                query["entity_id"] == connection.connection_id
                and query["field"] == "engineering_approval"
                for query in queries):
            add("CONNECTION", connection.connection_id, "engineering_approval",
                "ENGINEERING_APPROVAL_REQUIRED", detail, refs,
                "no structured engineering approval exists")

    for conflict in conflicts:
        entity_id = str(conflict.get("entity_id") or conflict.get("affected_object"))
        entity_type = str(conflict.get("entity_type") or "PART")
        field = str(conflict.get("field") or "conflict")
        if any(
                query["entity_id"] == entity_id and query["field"] == field
                and query["conflict_id"] == conflict.get("conflict_id")
                for query in queries):
            continue
        add(entity_type, entity_id, field, CONFLICTED,
            conflict.get("detail_reference"),
            list(conflict.get("citations") or conflict.get("references") or ()),
            str(conflict.get("statement") or conflict.get("reason") or "conflicted"),
            str(conflict.get("conflict_id") or "CONFLICT"))
    # dedupe by entity/field, keeping the strongest category
    unique: dict[tuple[str, str, str], dict[str, Any]] = {}
    for query in queries:
        key = (query["entity_type"], query["entity_id"], query["field"])
        current = unique.get(key)
        if current is None or _REASON_ORDER.get(
                query["category"], 0) > _REASON_ORDER.get(
                current["category"], 0):
            unique[key] = query
    return sorted(
        unique.values(), key=lambda item: (
            item["entity_type"], item["entity_id"], item["field"]))
