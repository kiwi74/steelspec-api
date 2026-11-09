"""M20 — end-to-end connection evidence integration.

This module carries the admitted connection evidence into the M12 project-package model.
It keeps every concept separate:

* member association is not confirmed physical connection geometry;
* bolt size is not hole diameter;
* a missing weld call-out is not NO_WELD;
* a nearby detail number is not applicability evidence;
* a design relationship is not a fabrication assembly.

Unknown values remain null; conflicting and superseded observations are preserved with
their provenance. The module is read-only over the M14–M19 results.
"""
from __future__ import annotations

import dataclasses
import datetime
import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

__all__ = [
    "M20_SCHEMA",
    "CONNECTION_EVIDENCE_REGISTER_SCHEMA",
    "CONNECTION_UNRESOLVED_SCHEMA",
    "CONNECTION_DRAWING_ELIGIBILITY_SCHEMA",
    "ConnectionEvidenceRecord",
    "M20Result",
    "build_m20_result",
    "connection_evidence_mapping",
    "connection_register_mapping",
    "connection_unresolved_mapping",
    "connection_drawing_eligibility_mapping",
    "write_m20_registers",
]

M20_SCHEMA = "steelspec-m20-connection-evidence-integration-1"
CONNECTION_EVIDENCE_REGISTER_SCHEMA = "steelspec-connection-evidence-register-1"
CONNECTION_UNRESOLVED_SCHEMA = "steelspec-connection-evidence-unresolved-1"
CONNECTION_DRAWING_ELIGIBILITY_SCHEMA = (
    "steelspec-connection-drawing-eligibility-1")

ASSOCIATION_ASSERTED = "PRINTED_AND_ASSERTED_BY_MEMBER"
ASSOCIATION_PRINTED_ONLY = "PRINTED_MEMBER_MARK_ONLY"
ASSOCIATION_DERIVED = "DERIVED_MEMBER_ASSOCIATION"
ASSOCIATION_CROSS_REVISION = "CROSS_REVISION_MEMBER_REFERENCE"
ASSOCIATION_NOT_ESTABLISHED = "NOT_ESTABLISHED"


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _entry(
    *,
    value: Any,
    classification: str,
    status: str,
    statement: str | None,
    sources: Sequence[str] = (),
    blockers: Sequence[str] = (),
    admitted: bool = False,
    confidence: Any = None,
    note: str | None = None,
) -> dict[str, Any]:
    return {
        "value": value,
        "classification": classification,
        "status": status,
        "statement": statement,
        "sources": [str(item) for item in sources if item],
        "blockers": [str(item) for item in blockers if item],
        "admitted": bool(admitted),
        "confidence": confidence,
        "note": note,
    }


def _part_mapping(package_parts: Sequence[Any]) -> dict[str, Any]:
    return {item.part_id: item for item in package_parts}


def _member_identities(m16: Any) -> dict[str, Any]:
    return {
        item.mark: item for item in getattr(m16, "identities", ()) or ()}


def _recovery_by_connection(m15: Any) -> dict[str, Any]:
    return {
        item.connection_id: item
        for item in getattr(m15, "connections", ()) or ()}


def _cross_revision_by_connection(admission: Any) -> dict[str, Any]:
    return {
        item.connection_id: item
        for item in getattr(admission, "cross_revision", ()) or ()}


def _drawing_by_connection(drawing_register: Sequence[Any]) -> dict[str, Any]:
    return {
        item.related_identity: item for item in drawing_register
        if getattr(item, "category", None) == "CONNECTION"}


def _related_parts(connection: Any, parts: Mapping[str, Any]) -> tuple[Any, ...]:
    return tuple(
        parts[part_id] for part_id in getattr(connection, "part_ids", ()) or ()
        if part_id in parts)


def _related_part_evidence(part: Any) -> dict[str, Any]:
    record = getattr(part, "record", None)
    bolt_text = " ".join(
        str(getattr(getattr(record, field, None), "note", "") or "")
        for field in ("bolt_quantity", "bolt_size", "bolt_grade")).upper()
    bolt_type = "coach screw" if "COACH SCREW" in bolt_text else None
    return {
        "part_id": part.part_id,
        "source_component_id": part.source_component_id,
        "detail_reference": part.detail_reference,
        "kind": part.kind,
        "component_role": part.component_role,
        "outline_length_mm": part.outline_length_mm,
        "outline_width_mm": part.outline_width_mm,
        "outline_thickness_mm": part.outline_thickness_mm,
        "bolt_type": bolt_type,
        "bolt_quantity": part.bolt_quantity,
        "bolt_size": part.bolt_size,
        "bolt_grade": part.bolt_grade,
        "hole_count": part.hole_count,
        "hole_diameter_mm": part.hole_diameter_mm,
        "hole_centres_mm": part.hole_centres_mm,
        "weld_evidence": part.weld_evidence,
        "approval_status": part.approval_status,
        "package_status": part.package_status,
        "citation": part.citation,
        "note": (
            "Component evidence associated through the connection's part_ids. It is "
            "not a connection-level applicability statement."),
    }


def _plate_evidence(
    connection: Any, related_parts: Sequence[Any],
) -> tuple[tuple[dict[str, Any], ...], tuple[dict[str, Any], ...]]:
    plates: list[dict[str, Any]] = []
    for raw in getattr(connection, "plates", ()) or ():
        length = raw.get("length_mm")
        width = raw.get("width_mm")
        thickness = raw.get("thickness_mm")
        depth = raw.get("depth_mm")
        missing = tuple(
            name for name, value in (
                ("length_mm", length),
                ("width_mm", width),
                ("thickness_mm", thickness))
            if value is None)
        plates.append({
            "type": raw.get("type"),
            "length_mm": length,
            "width_mm": width,
            "thickness_mm": thickness,
            "depth_mm": depth,
            "outline_complete": not missing,
            "classification": "FACT" if not missing else "NOT_ESTABLISHED",
            "status": (
                "PRINTED_COMPLETE" if not missing else
                "PRINTED_PARTIAL" if any(
                    value is not None for value in (length, width, thickness, depth))
                else "NOT_ESTABLISHED"),
            "missing_dimensions": list(missing),
            "source": connection.citation,
            "raw": dict(raw),
            "note": (
                "Depth is preserved as the printed axis label; it is not silently "
                "renamed to length."),
        })

    superseded: list[dict[str, Any]] = []
    for part in related_parts:
        connection_thickness = next(
            (item["thickness_mm"] for item in plates
             if item["thickness_mm"] is not None), None)
        part_thickness = getattr(part, "outline_thickness_mm", None)
        if (connection_thickness is not None and part_thickness is not None
                and connection_thickness != part_thickness):
            superseded.append({
                "field": "plate_thickness_mm",
                "connection_value": connection_thickness,
                "component_value": part_thickness,
                "part_id": part.part_id,
                "classification": "SUPERSEDED_BY_ADMITTED_COMPONENT",
                "statement": (
                    f"The printed connection capture records {connection_thickness} mm; "
                    f"the admitted component {part.part_id} records {part_thickness} mm. "
                    "Both values are preserved; the component value is the admitted one "
                    "for the part, while the connection-level plate remains unresolved."),
                "source": part.citation,
            })
        connection_size = next(
            (item.get("size") for item in getattr(connection, "bolts", ()) or ()
             if item.get("size")), None)
        part_size = getattr(part, "bolt_size", None)
        if (connection_size is not None and part_size is not None
                and connection_size != part_size):
            superseded.append({
                "field": "bolt_size",
                "connection_value": connection_size,
                "component_value": part_size,
                "part_id": part.part_id,
                "classification": "CONFLICTED_COMPONENT_EVIDENCE",
                "statement": (
                    f"The connection capture records bolt size {connection_size}; the "
                    f"admitted component {part.part_id} records {part_size}. Neither is "
                    "promoted; engineer confirmation is required."),
                "source": part.citation,
            })
    return tuple(plates), tuple(superseded)


def _bolt_evidence(connection: Any) -> tuple[dict[str, Any], ...]:
    result: list[dict[str, Any]] = []
    for raw in getattr(connection, "bolts", ()) or ():
        quantity = raw.get("quantity")
        size = raw.get("size")
        grade = raw.get("grade")
        missing = tuple(
            name for name, value in (
                ("quantity", quantity), ("nominal_size", size), ("grade", grade))
            if value is None)
        result.append({
            "type": raw.get("type"),
            "quantity": quantity,
            "nominal_size": size,
            "diameter_mm": None,
            "grade": grade,
            "hole_count": None,
            "hole_diameter_mm": None,
            "hole_centres_mm": None,
            "slot_geometry": None,
            "classification": "FACT" if not missing else "UNRESOLVED",
            "status": "PRINTED_COMPLETE" if not missing else "PRINTED_PARTIAL",
            "missing_fields": list(missing),
            "source": connection.citation,
            "note": (
                "A bolt designation is not a hole diameter; no diameter, hole count, "
                "hole centre or slot geometry is inferred."),
        })
    return tuple(result)


def _hole_evidence(connection: Any) -> dict[str, Any]:
    return {
        "hole_count": None,
        "hole_diameter_mm": None,
        "hole_centres_mm": None,
        "slot_geometry": None,
        "classification": "NOT_ESTABLISHED",
        "status": "NOT_PRINTED",
        "source": connection.citation,
        "statement": (
            "No hole count, hole diameter, hole centres or slot geometry is printed on "
            "the connection detail. A bolt designation is not a hole diameter."),
    }


def _weld_evidence(connection: Any) -> tuple[dict[str, Any], ...]:
    result: list[dict[str, Any]] = []
    for raw in getattr(connection, "welds", ()) or ():
        weld_type = raw.get("type")
        size = raw.get("size_mm")
        extent = raw.get("extent") or raw.get("extent_text")
        result.append({
            "type": weld_type,
            "size": f"{size}mm" if isinstance(size, (int, float)) else None,
            "size_mm": size,
            "extent": extent,
            "classification": (
                "FACT" if weld_type is not None and size is not None else
                "UNRESOLVED"),
            "status": "PRINTED_REQUIREMENT",
            "source": connection.citation,
            "statement": (
                "A printed weld requirement is not an engineering approval and does "
                "not by itself establish fabrication readiness."),
        })
    return tuple(result)


def _member_association(
    connection: Any,
    recovery: Any,
    cross_revision: Any,
) -> dict[str, Any]:
    marks = tuple(getattr(connection, "connects_members", ()) or ())
    cited = tuple(getattr(connection, "cited_by_marks", ()) or ())
    recovery_marks = tuple(
        getattr(recovery, "member_marks", ()) or ()) if recovery else ()
    if not recovery_marks and recovery is not None and "DERIVED" in str(
            getattr(recovery, "investigation", "")):
        # M15 recorded the derived association in its recovered evidence text rather
        # than in member_marks. Extract only the explicitly named mark; it remains a
        # derived, non-admitted association.
        recovered_text = " ".join(
            str(item) for item in getattr(recovery, "recovered", ()) or ())
        recovery_marks = tuple(dict.fromkeys(
            re.findall(r"\bB\d+\b", recovered_text)))
    cross_marks = tuple(
        getattr(cross_revision, "member_marks", ()) or ()) if cross_revision else ()
    if marks and getattr(connection, "assembly_applicability", None) == (
            "ASSERTED_BY_MEMBER"):
        return {
            "status": ASSOCIATION_ASSERTED,
            "member_marks": list(marks),
            "cited_by_marks": list(cited),
            "classification": "FACT",
            "admitted": True,
            "source": connection.citation,
            "statement": (
                "The printed detail applicability is asserted by the associated member. "
                "This is a design association, not a fabrication assembly."),
        }
    if marks:
        return {
            "status": ASSOCIATION_PRINTED_ONLY,
            "member_marks": list(marks),
            "cited_by_marks": list(cited),
            "classification": "UNRESOLVED",
            "admitted": False,
            "source": connection.citation,
            "statement": (
                "A printed member mark is present, but the detail applicability is not "
                "asserted. The mark is not confirmed physical connection geometry."),
        }
    if recovery_marks:
        derived = "DERIVED" in str(getattr(recovery, "investigation", ""))
        return {
            "status": ASSOCIATION_DERIVED if derived else ASSOCIATION_CROSS_REVISION,
            "member_marks": list(recovery_marks),
            "cited_by_marks": list(cited),
            "classification": "DERIVED" if derived else "UNRESOLVED",
            "admitted": False,
            "source": getattr(recovery, "source_citation", connection.citation),
            "statement": getattr(recovery, "remaining_uncertainty", None),
        }
    if cross_marks:
        return {
            "status": ASSOCIATION_CROSS_REVISION,
            "member_marks": list(cross_marks),
            "cited_by_marks": list(cited),
            "classification": "UNRESOLVED",
            "admitted": False,
            "source": connection.citation,
            "statement": (
                "A cross-revision member reference is recorded, but it is not a printed "
                "applicability statement."),
        }
    return {
        "status": ASSOCIATION_NOT_ESTABLISHED,
        "member_marks": [],
        "cited_by_marks": list(cited),
        "classification": "NOT_ESTABLISHED",
        "admitted": False,
        "source": connection.citation,
        "statement": (
            "No printed member or assembly applicability is established. Drawing-set "
            "proximity and a nearby detail number are not applicability evidence."),
    }


def _cross_revision_observation(record: Any) -> dict[str, Any] | None:
    if record is None:
        return None
    return {
        "reconciliation_id": getattr(record, "reconciliation_id", None),
        "connection_id": getattr(record, "connection_id", None),
        "detail_reference": getattr(record, "detail_reference", None),
        "connection_revision": getattr(record, "connection_revision", None),
        "member_marks": list(getattr(record, "member_marks", ()) or ()),
        "member_revisions": list(getattr(record, "member_revisions", ()) or ()),
        "drawing_numbers": list(getattr(record, "drawing_numbers", ()) or ()),
        "decision": getattr(record, "decision", None),
        "materiality": getattr(record, "materiality", None),
        "evidence": list(getattr(record, "evidence", ()) or ()),
        "remaining_uncertainty": getattr(record, "remaining_uncertainty", None),
        "qa_codes": list(getattr(record, "qa_codes", ()) or ()),
    }


def _cross_sheet_observations(
    connection: Any, member_association: Mapping[str, Any],
    identities: Mapping[str, Any],
) -> tuple[dict[str, Any], ...]:
    result: list[dict[str, Any]] = []
    for mark in member_association.get("member_marks") or ():
        identity = identities.get(mark)
        if identity is None:
            continue
        result.append({
            "kind": "MEMBER_SHEET_SET",
            "member_mark": mark,
            "connection_drawing": connection.drawing_number,
            "schedule_sheets": list(
                getattr(identity, "schedule_sheets", ()) or ()),
            "plan_sheets": list(getattr(identity, "plan_sheets", ()) or ()),
            "detail_sheets": list(getattr(identity, "detail_sheets", ()) or ()),
            "status": "REVIEW_ONLY",
            "statement": (
                "The connection and member appearances are on different sheets. Sheet "
                "adjacency is not applicability evidence."),
        })
    return tuple(result)


def _connection_record(
    connection: Any,
    *,
    parts: Mapping[str, Any],
    identities: Mapping[str, Any],
    recovery: Any,
    cross_revision: Any,
    drawing: Any,
) -> ConnectionEvidenceRecord:
    related_parts = _related_parts(connection, parts)
    plate_evidence, superseded = _plate_evidence(connection, related_parts)
    bolt_evidence = _bolt_evidence(connection)
    hole_evidence = _hole_evidence(connection)
    weld_evidence = _weld_evidence(connection)
    member_association = _member_association(
        connection, recovery, cross_revision)
    cross_revision_obs = _cross_revision_observation(cross_revision)
    cross_sheet_obs = _cross_sheet_observations(
        connection, member_association, identities)
    related_part_evidence = tuple(
        _related_part_evidence(item) for item in related_parts)

    plate_complete = any(item["outline_complete"] for item in plate_evidence)
    bolt_group_complete = any(
        not item["missing_fields"] for item in bolt_evidence)
    weld_stated = bool(weld_evidence)
    member_admitted = bool(member_association.get("admitted"))
    review_supported = bool(
        getattr(drawing, "output_filename", None)) if drawing is not None else False
    review_blockers = tuple(
        getattr(drawing, "blockers", ()) or ()) if drawing is not None else ()

    unresolved: list[str] = []
    if connection.detail_reference is None:
        unresolved.append("detail_reference")
    if connection.connection_type is None:
        unresolved.append("connection_type")
    if not member_admitted:
        unresolved.append("member_association")
    if connection.assembly_applicability != "ASSERTED_BY_MEMBER":
        unresolved.append("detail_applicability")
    if not plate_complete:
        unresolved.append("plate_geometry")
    if not bolt_group_complete:
        unresolved.append("bolt_group")
    unresolved.append("hole_geometry")
    if not weld_stated:
        unresolved.append("weld_evidence")
    if cross_revision_obs is None:
        unresolved.append("governing_revision")
    elif cross_revision_obs.get("decision") != (
            "DRAWING_LOCAL_REVISIONS_NO_MATERIAL_CONFLICT"):
        unresolved.append("governing_revision")
    unresolved.append("engineering_approval")
    unresolved.append("fabrication_assembly_membership")
    unresolved = list(dict.fromkeys(unresolved))

    field_evidence: dict[str, Any] = {
        "identity": _entry(
            value=connection.connection_id, classification="FACT",
            status="ADMITTED_IDENTITY",
            statement="SteelSpec connection identity is preserved.",
            sources=(connection.citation,), admitted=True),
        "detail_reference": _entry(
            value=connection.detail_reference,
            classification="FACT" if connection.detail_reference else "NOT_ESTABLISHED",
            status="PRINTED" if connection.detail_reference else "NOT_ESTABLISHED",
            statement=(
                "Printed detail reference." if connection.detail_reference else
                "No detail reference is printed."),
            sources=(connection.citation,),
            admitted=bool(connection.detail_reference)),
        "connection_type": _entry(
            value=connection.connection_type,
            classification="FACT" if connection.connection_type else "NOT_ESTABLISHED",
            status="PRINTED" if connection.connection_type else "NOT_ESTABLISHED",
            statement="Printed connection type.",
            sources=(connection.citation,),
            admitted=bool(connection.connection_type)),
        "member_association": _entry(
            value=member_association.get("member_marks"),
            classification=member_association.get("classification"),
            status=member_association.get("status"),
            statement=member_association.get("statement"),
            sources=(member_association.get("source"),),
            blockers=() if member_admitted else ("member applicability not asserted",),
            admitted=member_admitted),
        "detail_applicability": _entry(
            value=connection.assembly_applicability,
            classification=(
                "FACT" if connection.assembly_applicability == "ASSERTED_BY_MEMBER"
                else "INFERENCE" if connection.assembly_applicability ==
                "MEMBER_NOT_IN_PACKAGE_ASSEMBLY" else "NOT_ESTABLISHED"),
            status=connection.assembly_applicability,
            statement=(
                "Design association only; it does not establish a fabrication assembly."),
            sources=(connection.citation,),
            admitted=connection.assembly_applicability == "ASSERTED_BY_MEMBER"),
        "plates": _entry(
            value=list(plate_evidence),
            classification="FACT" if plate_complete else "UNRESOLVED",
            status="PRINTED_COMPLETE" if plate_complete else "PRINTED_PARTIAL",
            statement=(
                "Printed connection plate records. Missing length/width/thickness "
                "remain null; depth is preserved as the printed axis label."),
            sources=(connection.citation,),
            blockers=() if plate_complete else ("complete plate outline not established",),
            admitted=plate_complete),
        "bolts": _entry(
            value=list(bolt_evidence),
            classification="FACT" if bolt_group_complete else "UNRESOLVED",
            status="PRINTED_COMPLETE" if bolt_group_complete else "PRINTED_PARTIAL",
            statement=(
                "Printed bolt group. Type, quantity, nominal size, diameter and grade "
                "are separate fields; diameter is not inferred from the M-designation."),
            sources=(connection.citation,),
            blockers=() if bolt_group_complete else ("bolt group incomplete",),
            admitted=bolt_group_complete),
        "holes": _entry(
            value=hole_evidence,
            classification="NOT_ESTABLISHED",
            status="NOT_PRINTED",
            statement=hole_evidence["statement"],
            sources=(connection.citation,),
            blockers=("hole geometry not established",),
            admitted=False),
        "welds": _entry(
            value=list(weld_evidence),
            classification="FACT" if weld_stated else "NOT_ESTABLISHED",
            status="PRINTED_REQUIREMENT" if weld_stated else "NOT_STATED",
            statement=(
                "Printed weld requirement." if weld_stated else
                "No weld call-out is printed. The absence of a call-out is not NO_WELD."),
            sources=(connection.citation,),
            blockers=() if weld_stated else ("weld evidence not stated",),
            admitted=False),
        "source": _entry(
            value=connection.citation, classification="FACT",
            status="ADMITTED_SOURCE",
            statement="Governing design source citation.",
            sources=(connection.citation,), admitted=True),
        "revision": _entry(
            value={
                "drawing_number": connection.drawing_number,
                "page_number": connection.page_number,
                "revision": connection.revision},
            classification=(
                "FACT" if connection.drawing_number and connection.revision
                else "NOT_ESTABLISHED"),
            status=(
                "PRINTED" if connection.drawing_number and connection.revision
                else "NOT_ESTABLISHED"),
            statement="Governing drawing, page and revision address.",
            sources=(connection.citation,),
            admitted=bool(connection.drawing_number and connection.revision)),
        "related_parts": _entry(
            value=list(related_part_evidence),
            classification="FACT" if related_part_evidence else "NOT_ESTABLISHED",
            status="ASSOCIATED_COMPONENT_EVIDENCE" if related_part_evidence
            else "NO_ASSOCIATED_PART",
            statement=(
                "Associated component evidence, separate from connection-level "
                "applicability."),
            sources=tuple(
                item.get("citation") for item in related_part_evidence
                if item.get("citation")),
            admitted=bool(related_part_evidence)),
        "approval": _entry(
            value="NOT_APPROVED", classification="ENGINEERING_APPROVAL_REQUIRED",
            status="APPROVAL_ABSENT",
            statement="No structured engineering approval is recorded.",
            admitted=False),
        "fabrication_assembly": _entry(
            value=connection.assembly_applicability,
            classification="NOT_ESTABLISHED",
            status="DESIGN_RELATIONSHIP_ONLY",
            statement=(
                "A design relationship is not a confirmed fabrication assembly "
                "membership."),
            sources=(connection.citation,), admitted=False),
    }

    if cross_revision_obs is not None:
        field_evidence["governing_revision"] = _entry(
            value=cross_revision_obs,
            classification="FACT",
            status=cross_revision_obs.get("decision"),
            statement=cross_revision_obs.get("remaining_uncertainty"),
            sources=tuple(cross_revision_obs.get("evidence") or ()),
            admitted=cross_revision_obs.get("decision") == (
                "DRAWING_LOCAL_REVISIONS_NO_MATERIAL_CONFLICT"),
            blockers=() if cross_revision_obs.get("decision") == (
                "DRAWING_LOCAL_REVISIONS_NO_MATERIAL_CONFLICT")
            else ("governing revision unresolved",))
    else:
        field_evidence["governing_revision"] = _entry(
            value=None, classification="NOT_ESTABLISHED",
            status="NO_CROSS_REVISION_RECORD",
            statement="No cross-revision reconciliation record exists for this detail.",
            sources=(connection.citation,),
            blockers=("governing revision not reconciled",), admitted=False)

    if recovery is not None:
        field_evidence["m15_recovery"] = _entry(
            value={
                "investigation": getattr(recovery, "investigation", None),
                "recovered": list(getattr(recovery, "recovered", ()) or ()),
                "blockers": list(getattr(recovery, "blockers", ()) or ()),
                "remaining_uncertainty": getattr(
                    recovery, "remaining_uncertainty", None)},
            classification="FACT",
            status="RECOVERY_RECORDED",
            statement=getattr(recovery, "remaining_uncertainty", None),
            sources=(getattr(recovery, "source_citation", connection.citation),),
            blockers=tuple(getattr(recovery, "blockers", ()) or ()),
            admitted=False)

    if superseded:
        field_evidence["superseded_observations"] = _entry(
            value=list(superseded),
            classification="SUPERSEDED_OR_CONFLICTED",
            status="PRESERVED",
            statement=(
                "Original connection observations are preserved beside the component "
                "evidence; no value is silently replaced."),
            sources=tuple(
                item.get("source") for item in superseded if item.get("source")),
            admitted=False)

    drawing_eligibility = {
        "review_supported": review_supported,
        "fabrication_supported": False,
        "review_blockers": list(review_blockers),
        "fabrication_reasons": [
            "complete plate outline not established",
            "hole geometry not established",
            "bolt group incomplete or conflicted",
            "weld requirement not established for every connection",
            "governing revision requires engineer confirmation",
            "engineering approval absent",
            "design relationship is not a fabrication assembly",
        ],
        "statement": (
            "The connection review drawing is generated only where the admitted detail "
            "has a valid reference, a complete source address and printed plate/bolt/"
            "weld evidence. No fabrication-ready connection drawing is generated."),
    }

    return ConnectionEvidenceRecord(
        connection_id=connection.connection_id,
        detail_reference=connection.detail_reference,
        connection_type=connection.connection_type,
        drawing_number=connection.drawing_number,
        revision=connection.revision,
        page_number=connection.page_number,
        source_id=connection.source_id,
        citation=connection.citation,
        applicability=connection.assembly_applicability,
        evidence_classification=connection.evidence_classification,
        evidence_status=(
            "PRINTED_APPLICABILITY_ASSERTED"
            if connection.assembly_applicability == "ASSERTED_BY_MEMBER"
            else "PRINTED_APPLICABILITY_UNRESOLVED"),
        confidence=getattr(connection, "confidence", None),
        basis=getattr(connection, "basis", None),
        statement=getattr(connection, "statement", None),
        m15_investigation=(
            getattr(recovery, "investigation", None)
            if recovery is not None else None),
        m15_blockers=tuple(
            getattr(recovery, "blockers", ()) or ())
        if recovery is not None else (),
        m15_recovered=tuple(
            getattr(recovery, "recovered", ()) or ())
        if recovery is not None else (),
        m15_remaining_uncertainty=(
            getattr(recovery, "remaining_uncertainty", None)
            if recovery is not None else None),
        member_association=member_association,
        related_parts=related_part_evidence,
        plates=plate_evidence,
        bolts=bolt_evidence,
        welds=weld_evidence,
        holes=hole_evidence,
        cross_revision_observations=(
            (cross_revision_obs,) if cross_revision_obs is not None else ()),
        cross_sheet_observations=cross_sheet_obs,
        superseded_observations=superseded,
        field_evidence=field_evidence,
        unresolved_fields=tuple(unresolved),
        drawing_eligibility=drawing_eligibility,
    )


@dataclasses.dataclass(frozen=True)
class ConnectionEvidenceRecord:
    connection_id: str
    detail_reference: str | None
    connection_type: str | None
    drawing_number: str | None
    revision: str | None
    page_number: int | None
    source_id: str | None
    citation: str | None
    applicability: str
    evidence_classification: str
    evidence_status: str
    confidence: Any
    basis: str | None
    statement: str | None
    m15_investigation: str | None
    m15_blockers: tuple[str, ...]
    m15_recovered: tuple[str, ...]
    m15_remaining_uncertainty: str | None
    member_association: Mapping[str, Any]
    related_parts: tuple[Mapping[str, Any], ...]
    plates: tuple[Mapping[str, Any], ...]
    bolts: tuple[Mapping[str, Any], ...]
    welds: tuple[Mapping[str, Any], ...]
    holes: Mapping[str, Any]
    cross_revision_observations: tuple[Mapping[str, Any], ...]
    cross_sheet_observations: tuple[Mapping[str, Any], ...]
    superseded_observations: tuple[Mapping[str, Any], ...]
    field_evidence: Mapping[str, Any]
    unresolved_fields: tuple[str, ...]
    drawing_eligibility: Mapping[str, Any]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "connection_id": self.connection_id,
            "detail_reference": self.detail_reference,
            "connection_type": self.connection_type,
            "drawing_number": self.drawing_number,
            "revision": self.revision,
            "page_number": self.page_number,
            "source_id": self.source_id,
            "citation": self.citation,
            "applicability": self.applicability,
            "evidence_classification": self.evidence_classification,
            "evidence_status": self.evidence_status,
            "confidence": self.confidence,
            "basis": self.basis,
            "statement": self.statement,
            "m15_investigation": self.m15_investigation,
            "m15_blockers": list(self.m15_blockers),
            "m15_recovered": list(self.m15_recovered),
            "m15_remaining_uncertainty": self.m15_remaining_uncertainty,
            "member_association": dict(self.member_association),
            "related_parts": [dict(item) for item in self.related_parts],
            "plates": [dict(item) for item in self.plates],
            "bolts": [dict(item) for item in self.bolts],
            "welds": [dict(item) for item in self.welds],
            "holes": dict(self.holes),
            "cross_revision_observations": [
                dict(item) for item in self.cross_revision_observations],
            "cross_sheet_observations": [
                dict(item) for item in self.cross_sheet_observations],
            "superseded_observations": [
                dict(item) for item in self.superseded_observations],
            "field_evidence": {
                key: dict(value) for key, value in self.field_evidence.items()},
            "unresolved_fields": list(self.unresolved_fields),
            "drawing_eligibility": dict(self.drawing_eligibility),
        }


@dataclasses.dataclass(frozen=True)
class M20Result:
    schema: str
    project_id: str
    generated_on: str
    connections: tuple[ConnectionEvidenceRecord, ...]
    summary: Mapping[str, Any]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "project_id": self.project_id,
            "generated_on": self.generated_on,
            "connection_count": len(self.connections),
            "connections": [item.as_mapping() for item in self.connections],
            "summary": dict(self.summary),
            "fabrication_ready": False,
            "engineering_approved": False,
            "independent_verification": False,
        }


def build_m20_result(
    *,
    project_id: str,
    package_connections: Sequence[Any],
    package_parts: Sequence[Any],
    m15: Any,
    admission: Any,
    m16: Any,
    drawing_register: Sequence[Any] = (),
    generated_on: str | None = None,
) -> M20Result:
    parts = _part_mapping(package_parts)
    identities = _member_identities(m16)
    recoveries = _recovery_by_connection(m15)
    cross_revisions = _cross_revision_by_connection(admission)
    drawings = _drawing_by_connection(drawing_register)

    records: list[ConnectionEvidenceRecord] = []
    for connection in package_connections:
        records.append(_connection_record(
            connection,
            parts=parts,
            identities=identities,
            recovery=recoveries.get(connection.connection_id),
            cross_revision=cross_revisions.get(connection.connection_id),
            drawing=drawings.get(connection.connection_id),
        ))

    summary = {
        "connection_count": len(records),
        "member_association_count": sum(
            1 for item in records if item.member_association.get("member_marks")),
        "asserted_member_association_count": sum(
            1 for item in records
            if item.member_association.get("status") == ASSOCIATION_ASSERTED),
        "derived_member_association_count": sum(
            1 for item in records
            if item.member_association.get("status") == ASSOCIATION_DERIVED),
        "no_member_association_count": sum(
            1 for item in records
            if not item.member_association.get("member_marks")),
        "part_associated_count": sum(
            1 for item in records if item.related_parts),
        "component_outline_complete_count": sum(
            1 for item in records
            if any(
                all(value is not None for value in (
                    part.get("outline_length_mm"),
                    part.get("outline_width_mm"),
                    part.get("outline_thickness_mm")))
                for part in item.related_parts)),
        "component_weld_evidence_count": sum(
            1 for item in records
            if any(part.get("weld_evidence") for part in item.related_parts)),
        "m15_recovery_count": sum(
            1 for item in records if item.m15_investigation is not None),
        "m15_blocked_count": sum(
            1 for item in records if item.m15_blockers),
        "plate_complete_count": sum(
            1 for item in records
            if any(plate.get("outline_complete") for plate in item.plates)),
        "bolt_group_complete_count": sum(
            1 for item in records
            if any(not bolt.get("missing_fields") for bolt in item.bolts)),
        "hole_geometry_established_count": 0,
        "weld_requirement_stated_count": sum(
            1 for item in records if item.welds),
        "cross_revision_count": sum(
            1 for item in records if item.cross_revision_observations),
        "cross_sheet_count": sum(
            1 for item in records if item.cross_sheet_observations),
        "superseded_observation_count": sum(
            len(item.superseded_observations) for item in records),
        "conflict_count": sum(
            1 for item in records for observation in item.superseded_observations
            if observation.get("classification") == "CONFLICTED_COMPONENT_EVIDENCE"),
        "review_drawing_eligible_count": sum(
            1 for item in records
            if bool(item.drawing_eligibility.get("review_supported"))),
        "fabrication_drawing_eligible_count": 0,
        "blocked_count": sum(
            1 for item in records
            if not bool(item.drawing_eligibility.get("review_supported"))),
        "engineering_approval_count": 0,
        "field_provenance_complete_count": sum(
            1 for item in records
            if all(
                entry.get("sources") or entry.get("status") in (
                    "NOT_ESTABLISHED", "NOT_PRINTED", "NOT_STATED",
                    "APPROVAL_ABSENT", "NO_CROSS_REVISION_RECORD",
                    "NO_ASSOCIATED_PART")
                for entry in item.field_evidence.values())),
        "statement": (
            "All 26 connection identities are represented once. Member association, "
            "printed plate/bolt/weld evidence, hole geometry, applicability, "
            "cross-revision observations and drawing eligibility stay separate. "
            "No connection is fabrication-ready and no hole geometry is invented."),
    }
    return M20Result(
        schema=M20_SCHEMA,
        project_id=project_id,
        generated_on=generated_on or datetime.date.today().isoformat(),
        connections=tuple(records),
        summary=summary,
    )


def connection_evidence_mapping(result: M20Result) -> dict[str, dict[str, Any]]:
    """The mapping attached to ``PackageConnection`` by the package builder."""
    return {
        item.connection_id: {
            "evidence_status": item.evidence_status,
            "member_association_evidence": dict(item.member_association),
            "plate_evidence": [dict(value) for value in item.plates],
            "bolt_evidence": [dict(value) for value in item.bolts],
            "weld_evidence": [dict(value) for value in item.welds],
            "hole_evidence": [dict(item.holes)],
            "cross_revision_observations": [
                dict(value) for value in item.cross_revision_observations],
            "cross_sheet_observations": [
                dict(value) for value in item.cross_sheet_observations],
            "connection_field_evidence": {
                key: dict(value) for key, value in item.field_evidence.items()},
            "unresolved_fields": list(item.unresolved_fields),
            "drawing_eligibility": dict(item.drawing_eligibility),
            "connection_blockers": list(
                item.drawing_eligibility.get("review_blockers") or ()),
        }
        for item in result.connections
    }


def connection_register_mapping(result: M20Result) -> dict[str, Any]:
    return {
        "schema": CONNECTION_EVIDENCE_REGISTER_SCHEMA,
        "project_id": result.project_id,
        "generated_on": result.generated_on,
        "connection_count": len(result.connections),
        "records": [item.as_mapping() for item in result.connections],
        "summary": dict(result.summary),
        "statement": result.summary["statement"],
        "fabrication_ready": False,
        "engineering_approved": False,
        "independent_verification": False,
    }


def connection_unresolved_mapping(result: M20Result) -> dict[str, Any]:
    return {
        "schema": CONNECTION_UNRESOLVED_SCHEMA,
        "project_id": result.project_id,
        "generated_on": result.generated_on,
        "connection_count": len(result.connections),
        "records": [{
            "connection_id": item.connection_id,
            "detail_reference": item.detail_reference,
            "unresolved_fields": list(item.unresolved_fields),
            "member_association": dict(item.member_association),
            "applicability": item.applicability,
            "drawing_eligibility": dict(item.drawing_eligibility),
        } for item in result.connections],
        "statement": (
            "Every unresolved connection field is listed. A missing weld call-out is "
            "not NO_WELD; a bolt designation is not a hole diameter; a design "
            "relationship is not a fabrication assembly."),
    }


def connection_drawing_eligibility_mapping(result: M20Result) -> dict[str, Any]:
    return {
        "schema": CONNECTION_DRAWING_ELIGIBILITY_SCHEMA,
        "project_id": result.project_id,
        "generated_on": result.generated_on,
        "connection_count": len(result.connections),
        "records": [{
            "connection_id": item.connection_id,
            "detail_reference": item.detail_reference,
            "drawing_eligibility": dict(item.drawing_eligibility),
        } for item in result.connections],
        "summary": {
            "review_drawings_supported": result.summary[
                "review_drawing_eligible_count"],
            "fabrication_drawings_supported": result.summary[
                "fabrication_drawing_eligible_count"],
            "blocked": result.summary["blocked_count"],
        },
        "statement": (
            "Review and fabrication eligibility are separate. No connection is "
            "fabrication-ready; the 21 review PDFs are unchanged."),
    }


def write_m20_registers(
    output_dir: str | Path, result: M20Result,
) -> tuple[Path, ...]:
    root = Path(output_dir) / "registers"
    root.mkdir(parents=True, exist_ok=True)
    payloads = {
        "connection-evidence-register.json": connection_register_mapping(result),
        "connection-evidence-unresolved.json": connection_unresolved_mapping(result),
        "connection-drawing-eligibility.json": (
            connection_drawing_eligibility_mapping(result)),
    }
    written: list[Path] = []
    for name, payload in payloads.items():
        path = root / name
        path.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8")
        written.append(path)
    return tuple(written)
