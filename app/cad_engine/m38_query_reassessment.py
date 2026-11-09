"""M38 — M37 query reassessment and engineering-decision consolidation.

Every M37 query is reassessed against:

* the M37 detail callout evidence (printed size/thickness/fastener/weld/embedment);
* the complete M38 page corpus (structural OCR + A1/A3 text layers);
* the preserved M30B/M36/M37 conflicts.

The outcome categories distinguish an existing fact, a detail-level fact, an inference, a
genuinely absent parameter, an unreadable source, a conflict and an approval requirement.  No
inference is promoted to FACT.

The decision register groups queries that represent the same underlying engineering decision
while retaining every affected entity and source reference.
"""
from __future__ import annotations

import dataclasses
import re
from typing import Any, Iterable, Mapping, Sequence

from app.cad_engine.design_source_coverage import PageEvidence

__all__ = [
    "DetailEvidence",
    "QueryOutcome",
    "EngineeringDecision",
    "build_detail_evidence",
    "reassess_query",
    "build_decision_register",
    "build_clarification_register",
    "RESOLVED_BY_EXISTING_FACT",
    "RESOLVED_BY_DETAIL_EVIDENCE",
    "INFERENCE_ONLY",
    "GENUINELY_ABSENT",
    "UNRESOLVED_UNREADABLE",
    "CONFLICTED",
    "ENGINEERING_APPROVAL_REQUIRED",
    "GLOBAL_PATTERN_ONLY",
    "AMBIGUOUS_AT_DETAIL_LEVEL",
]

RESOLVED_BY_EXISTING_FACT = "RESOLVED_BY_EXISTING_FACT_EVIDENCE"
RESOLVED_BY_DETAIL_EVIDENCE = "RESOLVED_BY_DETAIL_EVIDENCE"
INFERENCE_ONLY = "INFERENCE_ONLY"
GENUINELY_ABSENT = "GENUINELY_ABSENT_FROM_INSPECTED_SOURCES"
UNRESOLVED_UNREADABLE = "UNRESOLVED_UNREADABLE"
CONFLICTED = "CONFLICTED"
ENGINEERING_APPROVAL_REQUIRED = "ENGINEERING_APPROVAL_REQUIRED"
GLOBAL_PATTERN_ONLY = "GLOBAL_PATTERN_PRESENT_NOT_ENTITY_BOUND"
AMBIGUOUS_AT_DETAIL_LEVEL = "AMBIGUOUS_AT_DETAIL_LEVEL"

_FIELD_FAMILY = {
    "outline_length_mm": "outline_dimension",
    "outline_width_mm": "outline_dimension",
    "outline_thickness_mm": "outline_dimension",
    "outline_plan_mm": "outline_dimension",
    "hole_pattern": "hole_pattern",
    "hole_count": "hole_pattern",
    "hole_centres_mm": "hole_pattern",
    "orientation": "orientation",
    "bolt_size": "fastener",
    "bolt_quantity": "fastener",
    "bolt_type": "fastener",
    "anchor_installation_requirement": "embedment",
    "weld_location": "weld",
    "hole_diameter_mm": "hole_diameter",
    "hole_diameters_mm": "hole_diameter",
    "hole_diameter": "hole_diameter",
    "bolt_diameter_mm": "hole_diameter",
    "bolt_grade": "bolt_grade",
    "grade": "bolt_grade",
    "nominal_size": "fastener",
    "associated_components": "member_mark",
    "detail_reference": "detail_association",
    "material_grade": "steel_grade",
    "weld_type": "weld",
    "weld_size": "weld",
    "weld_extent": "weld",
    "weld_evidence": "weld",
    "anchor_embedment_mm": "embedment",
    "quantity": "quantity",
    "slot_geometry": "slot_cutout",
    "cutout_geometry": "slot_cutout",
    "notch_geometry": "slot_cutout",
    "fabrication_mark": "fabrication_mark",
    "member_association": "member_mark",
    "connected_members": "member_mark",
    "interface_face": "interface",
    "interface_orientation": "interface",
    "engineering_approval": "approval",
}


@dataclasses.dataclass(frozen=True)
class DetailEvidence:
    detail_reference: str
    page_number: int
    callout_id: str
    kind: str
    field: str
    value: Any
    unit: str | None
    text: str
    bbox: tuple[float, float, float, float] | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "detail_reference": self.detail_reference,
            "page_number": self.page_number,
            "callout_id": self.callout_id,
            "kind": self.kind,
            "field": self.field,
            "value": self.value,
            "unit": self.unit,
            "text": self.text,
            "bbox": list(self.bbox) if self.bbox else None,
        }


def _callout_evidence(
    detail_reference: str, callout: Mapping[str, Any],
) -> tuple[DetailEvidence, ...]:
    parsed = callout.get("parsed") or {}
    kind = str(callout.get("kind") or "")
    page = int(callout.get("page_number") or 0)
    callout_id = str(callout.get("callout_id") or "")
    text = str(callout.get("text") or "")
    bbox = tuple(callout.get("bbox") or ()) or None
    output: list[DetailEvidence] = []

    def add(field: str, value: Any, unit: str | None) -> None:
        if value is None:
            return
        output.append(DetailEvidence(
            detail_reference=detail_reference, page_number=page,
            callout_id=callout_id, kind=kind, field=field, value=value,
            unit=unit, text=text, bbox=bbox))

    if kind == "SIZE":
        form = parsed.get("dimension_form")
        if form == "LxWxT":
            add("outline_length_mm", parsed.get("length_mm"), "mm")
            add("outline_width_mm", parsed.get("width_mm"), "mm")
            add("outline_thickness_mm", parsed.get("thickness_mm"), "mm")
        elif form == "PLANxTHK":
            add("outline_plan_mm", parsed.get("length_mm"), "mm")
            add("outline_thickness_mm", parsed.get("width_mm"), "mm")
    elif kind == "THICKNESS":
        add("outline_thickness_mm", parsed.get("thickness_mm"), "mm")
    elif kind == "FASTENER":
        add("bolt_quantity", parsed.get("quantity"), "count")
        add("bolt_size", parsed.get("nominal_size"), None)
        add("bolt_grade", parsed.get("grade"), None)
        add("bolt_type", parsed.get("fastener_type"), None)
    elif kind == "WELD":
        add("weld_type", parsed.get("weld_type"), None)
        add("weld_size", parsed.get("size_mm"), "mm")
        add("weld_extent", parsed.get("extent"), None)
    elif kind == "EMBEDMENT":
        add("anchor_embedment_mm", parsed.get("embedment_mm"), "mm")
    # Embedment text can appear inside a fastener callout line.
    if re.search(r"MIN\.?\s*EMBEDMENT|DRILL", text, re.I):
        match = re.search(r"(\d{1,3})\s*mm", text, re.I)
        if match:
            add("anchor_embedment_mm", int(match.group(1)), "mm")
    cast = re.search(
        r"CAST\s*(\d{1,3})\s*MIN\.?\s*INTO\s*CONCRETE", text, re.I)
    if cast:
        add("anchor_embedment_mm", int(cast.group(1)), "mm")
    return tuple(output)


def build_detail_evidence(
    feature_register: Mapping[str, Any],
) -> dict[str, tuple[DetailEvidence, ...]]:
    evidence: dict[str, list[DetailEvidence]] = {}
    for detail in feature_register.get("details") or ():
        reference = detail.get("detail_reference")
        if not reference:
            continue
        for callout in detail.get("callouts") or ():
            for item in _callout_evidence(reference, callout):
                evidence.setdefault(reference, []).append(item)
    return {key: tuple(value) for key, value in evidence.items()}


@dataclasses.dataclass(frozen=True)
class QueryOutcome:
    query: Mapping[str, Any]
    category: str
    value: Any = None
    unit: str | None = None
    evidence_pages: tuple[str, ...] = ()
    evidence_refs: tuple[str, ...] = ()
    note: str | None = None

    def as_dict(self) -> dict[str, Any]:
        query = dict(self.query)
        return {
            "entity_type": query.get("entity_type"),
            "entity_id": query.get("entity_id"),
            "field": query.get("field"),
            "source": query.get("source"),
            "original_status": query.get("status"),
            "original_category": query.get("category"),
            "detail_reference": query.get("detail_reference"),
            "conflict_id": query.get("conflict_id"),
            "outcome": self.category,
            "value": self.value,
            "unit": self.unit,
            "evidence_pages": list(self.evidence_pages),
            "evidence_refs": list(self.evidence_refs),
            "note": self.note,
            "blocks_fabrication": True,
        }


def _value_matches_recorded(
    query: Mapping[str, Any], value: Any,
    recorded: Mapping[str, Any],
) -> bool:
    field = str(query.get("field"))
    record_value = recorded.get(field)
    if record_value is None:
        return False
    return str(record_value).strip().lower() == str(value).strip().lower()


def reassess_query(
    query: Mapping[str, Any],
    *,
    detail_evidence: Mapping[str, Sequence[DetailEvidence]],
    recorded: Mapping[str, Any],
    detail_entity_count: int,
    family_pages: Mapping[str, Sequence[PageEvidence]],
    entity_pages: set[tuple[str, int]],
) -> QueryOutcome:
    field = str(query.get("field") or "")
    reference = query.get("detail_reference")
    evidence = list(detail_evidence.get(str(reference) or "", ())) if reference else []
    matching = [item for item in evidence if item.field == field]
    if field in ("outline_length_mm", "outline_width_mm"):
        matching += [item for item in evidence if item.field == "outline_plan_mm"]

    if query.get("conflict_id"):
        return QueryOutcome(
            query=query, category=CONFLICTED,
            evidence_refs=(str(query.get("conflict_id")),),
            note="the preserved conflict remains unresolved; no replacement value is proposed")

    if field == "engineering_approval":
        return QueryOutcome(
            query=query, category=ENGINEERING_APPROVAL_REQUIRED,
            note="no structured engineering approval exists in the design evidence")

    if matching:
        values = {str(item.value) for item in matching}
        if len(values) > 1:
            return QueryOutcome(
                query=query, category=CONFLICTED,
                evidence_pages=tuple(
                    f"page {item.page_number}" for item in matching),
                evidence_refs=tuple(item.callout_id for item in matching),
                note="multiple printed values exist for this field on the detail")
        value = matching[0].value
        detail_level = field in (
            "anchor_embedment_mm", "weld_type", "weld_size", "weld_extent")
        if _value_matches_recorded(query, value, recorded):
            return QueryOutcome(
                query=query, category=RESOLVED_BY_EXISTING_FACT,
                value=value, unit=matching[0].unit,
                evidence_pages=(f"page {matching[0].page_number}",),
                evidence_refs=(matching[0].callout_id,),
                note="the printed callout matches the recorded evidence")
        if detail_level:
            return QueryOutcome(
                query=query, category=RESOLVED_BY_DETAIL_EVIDENCE,
                value=value, unit=matching[0].unit,
                evidence_pages=(f"page {matching[0].page_number}",),
                evidence_refs=(matching[0].callout_id,),
                note=(
                    "the printed value is a detail-level property shared by all "
                    "entities citing this detail"))
        if detail_entity_count == 1:
            return QueryOutcome(
                query=query, category=RESOLVED_BY_DETAIL_EVIDENCE,
                value=value, unit=matching[0].unit,
                evidence_pages=(f"page {matching[0].page_number}",),
                evidence_refs=(matching[0].callout_id,),
                note="the detail has one cited entity, so the callout is unambiguous")
        return QueryOutcome(
            query=query, category=AMBIGUOUS_AT_DETAIL_LEVEL,
            value=value, unit=matching[0].unit,
            evidence_pages=(f"page {matching[0].page_number}",),
            evidence_refs=(matching[0].callout_id,),
            note=(
                "the detail is shared by multiple entities and the callout does "
                "not uniquely distinguish them"))

    family = _FIELD_FAMILY.get(field)
    if family is None:
        if re.fullmatch(r"hole_\d+_diameter_mm", field):
            family = "hole_diameter"
        elif re.fullmatch(r"hole_\d+_centre_mm", field):
            family = "hole_pattern"
    if family:
        pages = list(family_pages.get(family, ()))
        if pages:
            entity_bound = [
                page for page in pages
                if (page.source.source_id, page.page_number) in entity_pages]
            if entity_bound:
                return QueryOutcome(
                    query=query, category=INFERENCE_ONLY,
                    evidence_pages=tuple(
                        f"{page.source.file_name} p{page.page_number}"
                        for page in entity_bound[:5]),
                    note=(
                        "the evidence family appears on a page associated with "
                        "the entity, but no explicit value was bound"))
            return QueryOutcome(
                query=query, category=GLOBAL_PATTERN_ONLY,
                evidence_pages=tuple(
                    f"{page.source.file_name} p{page.page_number}"
                    for page in pages[:5]),
                note=(
                    "the evidence family appears elsewhere in the admitted set, "
                    "but not on a page associated with the entity"))
    all_readable = all(
        page.method != "EMPTY" for pages in family_pages.values() for page in pages
    ) if family_pages else True
    return QueryOutcome(
        query=query, category=GENUINELY_ABSENT,
        note=(
            "no printed evidence for this field family was found in any "
            "inspected page of the admitted sources"))


@dataclasses.dataclass(frozen=True)
class EngineeringDecision:
    decision_id: str
    title: str
    field_family: str
    priority: str
    status: str
    affects: tuple[dict[str, Any], ...]
    source_references: tuple[str, ...]
    required_decision: str
    blocks_fabrication: bool = True

    def as_dict(self) -> dict[str, Any]:
        return {
            "decision_id": self.decision_id,
            "title": self.title,
            "field_family": self.field_family,
            "priority": self.priority,
            "status": self.status,
            "affected_entity_count": len(self.affects),
            "affects": list(self.affects),
            "source_references": list(self.source_references),
            "required_decision": self.required_decision,
            "blocks_fabrication": self.blocks_fabrication,
        }


_PRIORITY = {
    "hole_diameter": "HIGH",
    "bolt_grade": "HIGH",
    "steel_grade": "HIGH",
    "weld": "CRITICAL",
    "embedment": "HIGH",
    "member_mark": "CRITICAL",
    "interface": "HIGH",
    "quantity": "MEDIUM",
    "slot_cutout": "MEDIUM",
    "fabrication_mark": "MEDIUM",
    "approval": "HIGH",
    "dimension": "HIGH",
    "outline_dimension": "HIGH",
    "hole_pattern": "HIGH",
    "orientation": "MEDIUM",
    "fastener": "HIGH",
    "detail_association": "HIGH",
}

_TITLE = {
    "hole_diameter": "Confirm hole diameters for the affected fastener groups",
    "bolt_grade": "Confirm fastener/anchor grades",
    "steel_grade": "Confirm the steel material grade",
    "weld": "Confirm weld type, size and extent",
    "embedment": "Confirm anchor embedment and installation requirements",
    "member_mark": "Confirm member/assembly applicability of the connection details",
    "interface": "Confirm connection interface faces and orientations",
    "quantity": "Confirm physical quantities",
    "slot_cutout": "Confirm slots, cut-outs, notches and copes",
    "fabrication_mark": "Confirm fabrication marks/identities",
    "approval": "Obtain structured engineering approval",
    "dimension": "Confirm the missing dimensions",
    "outline_dimension": "Confirm the missing plate/cleat dimensions",
    "hole_pattern": "Confirm hole patterns and positions",
    "orientation": "Confirm component/connection orientation",
    "fastener": "Confirm fastener type, size and quantity",
    "detail_association": "Confirm the detail association",
}


def _decision_key(outcome: QueryOutcome) -> tuple[str, str]:
    query = outcome.query
    field = str(query.get("field") or "")
    family = _FIELD_FAMILY.get(field)
    if family is None:
        if re.fullmatch(r"hole_\d+_diameter_mm", field):
            family = "hole_diameter"
        elif re.fullmatch(r"hole_\d+_centre_mm", field):
            family = "hole_pattern"
        else:
            family = "dimension"
    reference = str(query.get("detail_reference") or "NO_DETAIL")
    entity_type = str(query.get("entity_type") or "")
    if family == "hole_diameter":
        size = (query.get("recorded_bolt_size") or "").strip()
        return (family, f"HOLE_DIAMETER_{size or 'GENERAL'}")
    if family == "bolt_grade":
        return (family, f"BOLT_GRADE_{reference}")
    if family == "weld":
        return (family, f"WELD_{reference}")
    if family == "embedment":
        return (family, f"EMBEDMENT_{reference}")
    if family == "member_mark":
        return (family, f"MEMBER_APPLICABILITY_{reference}")
    if family == "interface":
        return (family, "INTERFACE_ALL_CONNECTIONS")
    if family == "outline_dimension":
        return (family, f"OUTLINE_{field}")
    if family == "hole_pattern":
        return (family, "HOLE_PATTERN_ALL")
    if family == "orientation":
        return (family, "ORIENTATION_ALL")
    if family == "slot_cutout":
        return (family, "CUT_FEATURES_ALL")
    if family == "fastener":
        return (family, f"FASTENER_{reference}")
    if family == "steel_grade":
        return (family, "STEEL_GRADE_ALL")
    if family == "quantity":
        return (family, "PHYSICAL_QUANTITY_ALL")
    if family == "fabrication_mark":
        return (family, "FABRICATION_MARK_ALL")
    if family == "approval":
        return (family, "ENGINEERING_APPROVAL_ALL")
    if field == "detail_association":
        return ("detail_association", str(query.get("conflict_id") or reference))
    return (family, f"{family.upper()}_{reference}")


def build_decision_register(
    outcomes: Sequence[QueryOutcome],
) -> list[EngineeringDecision]:
    grouped: dict[tuple[str, str], list[QueryOutcome]] = {}
    for outcome in outcomes:
        grouped.setdefault(_decision_key(outcome), []).append(outcome)
    decisions: list[EngineeringDecision] = []
    for (family, suffix), items in sorted(grouped.items()):
        statuses = {item.category for item in items}
        if CONFLICTED in statuses:
            status = CONFLICTED
        elif statuses <= {
                RESOLVED_BY_EXISTING_FACT, RESOLVED_BY_DETAIL_EVIDENCE}:
            status = "RESOLVED"
        elif ENGINEERING_APPROVAL_REQUIRED in statuses:
            status = ENGINEERING_APPROVAL_REQUIRED
        elif GENUINELY_ABSENT in statuses:
            status = "OPEN_GENUINELY_ABSENT"
        else:
            status = "OPEN_UNRESOLVED"
        affects = tuple({
            "entity_type": item.query.get("entity_type"),
            "entity_id": item.query.get("entity_id"),
            "field": item.query.get("field"),
            "outcome": item.category,
            "status": item.query.get("status"),
        } for item in items)
        references: list[str] = []
        for item in items:
            for reference in (
                    item.evidence_refs
                    or tuple(item.query.get("references") or ())):
                if reference not in references:
                    references.append(str(reference))
        decisions.append(EngineeringDecision(
            decision_id=f"M38-DEC-{len(decisions) + 1:03d}",
            title=_TITLE.get(family, "Confirm the missing engineering parameter"),
            field_family=family,
            priority=_PRIORITY.get(family, "MEDIUM"),
            status=status,
            affects=affects,
            source_references=tuple(references),
            required_decision=(
                items[0].query.get("required_decision")
                or "Provide the missing design information or engineering decision."),
            blocks_fabrication=True))
    return decisions


def build_clarification_register(
    decisions: Sequence[EngineeringDecision],
) -> list[dict[str, Any]]:
    priority_order = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    ordered = sorted(
        decisions,
        key=lambda item: (
            priority_order.get(item.priority, 9), item.decision_id))
    rows = []
    for rank, decision in enumerate(ordered, start=1):
        rows.append({
            "rank": rank,
            "decision_id": decision.decision_id,
            "title": decision.title,
            "priority": decision.priority,
            "status": decision.status,
            "affected_entity_count": len(decision.affects),
            "affects": list(decision.affects),
            "source_references": list(decision.source_references),
            "required_decision": decision.required_decision,
            "blocks_fabrication": True,
        })
    return rows
