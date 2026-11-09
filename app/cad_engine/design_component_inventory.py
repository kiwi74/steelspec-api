"""DESIGN-SOURCE COMPONENT INVENTORY — the missing evidence intake for plate/cleat parts.

WHY THIS EXISTS
===============
The design-source pipeline (M1/M2/M3) can list admitted design members, relationships and
printed connection details. The existing component-evidence gate
(`app.cad_engine.component_evidence`) can assess ONE plate/cleat and decide whether a review
drawing or a fabrication-ready drawing may be generated. Nothing connected the two.

This module is that connection and nothing else. It turns each printed PLATE record on an
admitted DESIGN_STRUCTURAL detail into a `ComponentEvidence` record, admits the record
against the A006 source registry, and runs the existing A/B/C/D gates. It does not build a
second component model, a second source gate or a second drawing path.

WHAT IT REFUSES TO DO
=====================
  * it never reads a PDF, a model or a prohibited document;
  * it never treats an architectural sheet as a structural component source (the component
    gate admits DESIGN_STRUCTURAL only);
  * it never invents a plate dimension, hole count, hole diameter, bolt grade, material
    grade, quantity, weld, approval or fabrication mark;
  * it never promotes a scope-limited capture into explicitly supported fabrication evidence;
  * it never emits a fabrication-ready claim. A component that has not passed Gate D is
    listed with its exact missing evidence, and the package status stays BLOCKED.

FACT / INFERENCE / UNRESOLVED
=============================
Every field carries the component gate's own classification:
  EXPLICITLY_SUPPORTED / SUPPORTED_WITH_SCOPE_LIMITATION / AMBIGUOUS_OR_CONFLICTED /
  NOT_STATED / REQUIRES_ENGINEER_CONFIRMATION.
A scope-limited field states its interpretation or limitation. A missing field carries no
value. The inventory reports the gate verdicts verbatim rather than summarising them away.
"""
from __future__ import annotations

import dataclasses
import re
from collections.abc import Mapping
from typing import Any

from app.cad_engine.a006_assembly_reconstruction import (
    A006AssemblyReconstruction,
    ConnectionEvidence,
    reconstruct_a006_assembly_for_project,
)
from app.cad_engine.a006_design_schedule_enrichment import (
    DesignMemberScheduleEnrichment,
)
from app.cad_engine.a006_member_location_evidence import MemberLocationEvidence
from app.cad_engine.a006_source_registry import (
    DEFAULT_SOURCE_REGISTRY,
    SOURCE_ROLE_DESIGN_STRUCTURAL,
    SourceRegistry,
)
from app.cad_engine.component_evidence import (
    APPROVAL_NOT_APPROVED,
    CLASS_NOT_STATED,
    CLASS_SUPPORTED_WITH_SCOPE_LIMITATION,
    COMPONENT_EVIDENCE_SCHEMA,
    COMPONENT_EVIDENCE_VERSION,
    ComponentEvidence,
    ComponentEvidenceRefused,
    ComponentIdentity,
    ComponentSource,
    EvidenceValue,
    FieldSource,
    admit_operational_record,
    assess_fabrication_ready,
    assess_geometry,
    assess_review_drawing,
    record_fingerprint,
    validate_evidence,
)
from app.cad_engine.source_address import SourceAddress

__all__ = [
    "INVENTORY_SCHEMA",
    "PACKAGE_STATUS_BLOCKED",
    "PACKAGE_STATUSES",
    "COMPONENT_REFUSED_SOURCE_NOT_STRUCTURAL",
    "COMPONENT_REFUSED_SOURCE_ADDRESS_INCOMPLETE",
    "COMPONENT_REFUSED_PLATE_NOT_A_COMPONENT",
    "COMPONENT_REFUSED_ADMISSION",
    "InventoryComponent",
    "RefusedComponent",
    "DesignComponentInventory",
    "design_component_inventory_for_project",
]

INVENTORY_SCHEMA = "steelspec-design-component-inventory-1"

PACKAGE_STATUS_BLOCKED = "BLOCKED"
PACKAGE_STATUSES = (PACKAGE_STATUS_BLOCKED,)

COMPONENT_REFUSED_SOURCE_NOT_STRUCTURAL = "DESIGN_COMPONENT_SOURCE_NOT_STRUCTURAL"
COMPONENT_REFUSED_SOURCE_ADDRESS_INCOMPLETE = (
    "DESIGN_COMPONENT_SOURCE_ADDRESS_INCOMPLETE")
COMPONENT_REFUSED_PLATE_NOT_A_COMPONENT = "DESIGN_COMPONENT_PLATE_NOT_A_COMPONENT"
COMPONENT_REFUSED_ADMISSION = "DESIGN_COMPONENT_ADMISSION_REFUSED"

_SAFE = re.compile(r"[^A-Za-z0-9._-]+")
_KIND_BY_TYPE = {
    "end plate": "END_PLATE",
    "base plate": "BASE_PLATE",
    "top plate": "PLATE",
    "cap plate": "PLATE",
    "ribbon plate": "PLATE",
    "cleat": "CLEAT",
    "web_cleat": "CLEAT",
    "web cleat": "CLEAT",
    "plate": "PLATE",
    "stiffener": "STIFFENER",
    "flat bar": "FLAT_BAR",
}


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _positive_number(value: Any) -> float | int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value <= 0:
        return None
    return value


def _positive_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return None
    return value


def _safe(value: str) -> str:
    cleaned = _SAFE.sub("-", value).strip("-")
    return cleaned or "UNSTATED"


def _kind_for(plate: Mapping[str, Any]) -> str:
    name = _text(plate.get("type"))
    if name is None:
        return "PLATE"
    return _KIND_BY_TYPE.get(name.strip().lower(), "OTHER")


def _field_source(
    *,
    citation,
    registered,
    field: str,
    detail_reference: str,
    interpretation: str | None = None,
    scope_limitation: str | None = None,
) -> FieldSource:
    return FieldSource(
        source_id=registered.source_id,
        document_sha256=registered.content_sha256,
        drawing_number=citation.drawing_number or "",
        page_number=citation.page_number,
        revision=citation.revision or "",
        field=field,
        detail_reference=detail_reference,
        interpretation=interpretation,
        scope_limitation=scope_limitation,
    )


def _value(
    value: Any,
    *,
    citation,
    registered,
    field: str,
    detail_reference: str,
    interpretation: str | None = None,
    scope_limitation: str | None = None,
) -> EvidenceValue:
    if value is None:
        return EvidenceValue(
            value=None, classification=CLASS_NOT_STATED,
            note=f"no printed {field} was captured for this plate.")
    return EvidenceValue(
        value=value,
        classification=CLASS_SUPPORTED_WITH_SCOPE_LIMITATION,
        source=_field_source(
            citation=citation,
            registered=registered,
            field=field,
            detail_reference=detail_reference,
            interpretation=interpretation,
            scope_limitation=scope_limitation,
        ),
        note=scope_limitation or interpretation,
    )


def _not_stated(note: str) -> EvidenceValue:
    return EvidenceValue(value=None, classification=CLASS_NOT_STATED, note=note)


def _single_bolt_group(connection: ConnectionEvidence) -> Mapping[str, Any] | None:
    groups = [item for item in connection.bolts if isinstance(item, Mapping)]
    return groups[0] if len(groups) == 1 else None


def _associated_members(connection: ConnectionEvidence) -> str | None:
    members = list(connection.connects_members) + list(connection.cited_by_marks)
    unique = sorted({member for member in members if _text(member)})
    return " / ".join(unique) if unique else None


def _component_record(
    connection: ConnectionEvidence,
    *,
    plate: Mapping[str, Any],
    index: int,
    registered,
) -> ComponentEvidence:
    citation = connection.citation
    detail = connection.detail_reference or "UNSTATED-DETAIL"
    component_id = (
        f"SS-{_safe(detail)}-P{citation.page_number}-{index:02d}")
    kind = _kind_for(plate)
    length = _positive_number(plate.get("depth_mm"))
    width = _positive_number(plate.get("width_mm"))
    thickness = _positive_number(plate.get("thickness_mm"))

    def field_source(field: str, **kwargs) -> FieldSource:
        return _field_source(
            citation=citation, registered=registered, field=field,
            detail_reference=detail, **kwargs)

    bolt = _single_bolt_group(connection)
    bolt_quantity = _positive_int(bolt.get("quantity")) if bolt else None
    bolt_size = _text(bolt.get("size")) if bolt else None
    bolt_grade = _text(bolt.get("grade")) if bolt else None
    scope = (
        "connection-level bolt group; the plate-specific bolt association is not "
        "separately printed")
    members = _associated_members(connection)

    address = SourceAddress(
        drawing_id=registered.source_id,
        page_number=citation.page_number,
        detail_reference=detail,
        document_sha256=registered.content_sha256,
        drawing_number=citation.drawing_number,
        revision=citation.revision,
    )
    return ComponentEvidence(
        schema=COMPONENT_EVIDENCE_SCHEMA,
        version=COMPONENT_EVIDENCE_VERSION,
        admission=None,
        identity=ComponentIdentity(
            component_id=component_id,
            description=_text(plate.get("type")) or "plate",
            kind=kind,
            source_fabrication_mark=_not_stated(
                "no source fabrication mark is printed on the design detail; this is a "
                "SteelSpec component identity, not a source mark."),
        ),
        source=ComponentSource(
            document_name=registered.file_name,
            document_sha256=registered.content_sha256,
            page_count=registered.page_count,
            address=address,
        ),
        outline_length_mm=(
            _value(
                length, citation=citation, registered=registered,
                field="outline_length_mm", detail_reference=detail,
                interpretation=(
                    "captured plate depth used as the outline length; the capture's axis "
                    "label is presentational and no value is changed."),
                scope_limitation="no separate printed 'length' label.")
            if length is not None else
            _not_stated("no printed plate length/depth was captured.")
        ),
        outline_width_mm=(
            _value(
                width, citation=citation, registered=registered,
                field="outline_width_mm", detail_reference=detail,
                interpretation="captured printed plate width.",
                scope_limitation="plate-specific width only; no section geometry.")
            if width is not None else
            _not_stated("no printed plate width was captured.")
        ),
        outline_thickness_mm=(
            _value(
                thickness, citation=citation, registered=registered,
                field="outline_thickness_mm", detail_reference=detail,
                interpretation="captured printed plate thickness.",
                scope_limitation="no separate material/thickness schedule check.")
            if thickness is not None else
            _not_stated("no printed plate thickness was captured.")
        ),
        hole_count=_not_stated(
            "a connection-level bolt count is not a plate hole count; no plate hole count "
            "is printed."),
        hole_diameter_mm=_not_stated(
            "a bolt designation is not a hole diameter; no hole diameter is printed."),
        hole_centres_mm=_not_stated(
            "no plate hole centre coordinates are printed on the design detail."),
        bolt_quantity=(
            _value(
                bolt_quantity, citation=citation, registered=registered,
                field="bolt_quantity", detail_reference=detail,
                scope_limitation=scope)
            if bolt_quantity is not None else
            _not_stated("no single stated bolt quantity was captured for this detail.")
        ),
        bolt_size=(
            _value(
                bolt_size, citation=citation, registered=registered,
                field="bolt_size", detail_reference=detail,
                scope_limitation=scope)
            if bolt_size is not None else
            _not_stated("no single stated bolt size was captured for this detail.")
        ),
        bolt_grade=(
            _value(
                bolt_grade, citation=citation, registered=registered,
                field="bolt_grade", detail_reference=detail,
                scope_limitation=scope)
            if bolt_grade is not None else
            _not_stated("no single stated bolt grade was captured for this detail.")
        ),
        associated_members=(
            _value(
                members, citation=citation, registered=registered,
                field="associated_members", detail_reference=detail,
                scope_limitation=(
                    "members named on the detail/plan; this does not establish A006 "
                    "membership or that every associated member uses this plate."))
            if members is not None else
            _not_stated("no member is named on the printed detail record.")
        ),
        material_grade=_not_stated(
            "no structural steel grade is printed on the design detail."),
        quantity=_not_stated(
            "a typical detail appearance is not a physical quantity; no quantity is "
            "printed."),
        weld_evidence=None,
        approval_status=APPROVAL_NOT_APPROVED,
        approval_evidence=None,
        component_mark_approval=None,
        notes=(
            "PRINTED COMPONENT RECORD — not a fabrication mark and not an occurrence count.",
            "The component source is the admitted DESIGN_STRUCTURAL document; no "
            "fabrication/comparison document contributed.",
            "Holes, weld evidence, material grade, quantity and approval remain unresolved "
            "unless the gate says otherwise.",
        ),
    )


@dataclasses.dataclass(frozen=True)
class InventoryComponent:
    component_id: str
    detail_reference: str | None
    plate_type: str | None
    kind: str
    citation: Any
    gate_a: dict[str, Any]
    gate_b: dict[str, Any]
    gate_c: dict[str, Any]
    gate_d: dict[str, Any]
    fingerprint: str
    evidence_scope: str
    missing_fields: tuple[str, ...]
    #: The admitted ComponentEvidence record, retained for the existing review-drawing
    #: renderer. It is not serialised by `as_mapping`; the gate verdicts above are the
    #: inventory's public projection. Additive and backward compatible.
    record: ComponentEvidence | None = dataclasses.field(
        default=None, repr=False, compare=False)
    #: M18 — the M17 evidence status for each admitted field (for example
    #: ``B_DERIVED`` for the 34/S102 145 mm length). Separate from the component
    #: evidence classification so both vocabularies survive into the package.
    evidence_status_by_field: Mapping[str, str] = dataclasses.field(
        default_factory=dict)
    #: M18 — printed readings for a field whose admitted value remains null. These
    #: are observations, never admitted values: for example the 35/S102 45 mm
    #: partial outline and the unprinted 12 mm thickness capture.
    unadmitted_evidence: Mapping[str, Mapping[str, Any]] = dataclasses.field(
        default_factory=dict)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "component_id": self.component_id,
            "detail_reference": self.detail_reference,
            "plate_type": self.plate_type,
            "kind": self.kind,
            "citation": self.citation.as_mapping(),
            "gate_a": self.gate_a,
            "gate_b": self.gate_b,
            "gate_c": self.gate_c,
            "gate_d": self.gate_d,
            "fingerprint": self.fingerprint,
            "evidence_scope": self.evidence_scope,
            "missing_fields": list(self.missing_fields),
            "evidence_status_by_field": dict(self.evidence_status_by_field),
            "unadmitted_evidence": {
                key: dict(value)
                for key, value in self.unadmitted_evidence.items()},
        }


@dataclasses.dataclass(frozen=True)
class RefusedComponent:
    detail_reference: str | None
    citation: Any
    plate_type: str | None
    code: str
    reasons: tuple[str, ...]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "detail_reference": self.detail_reference,
            "citation": self.citation.as_mapping(),
            "plate_type": self.plate_type,
            "code": self.code,
            "reasons": list(self.reasons),
        }


@dataclasses.dataclass(frozen=True)
class DesignComponentInventory:
    project_id: str
    assembly_reference: str
    membership_status: str
    components: tuple[InventoryComponent, ...]
    refused_components: tuple[RefusedComponent, ...]
    admitted_count: int
    review_allowed_count: int
    geometry_sufficient_count: int
    fabrication_ready_count: int
    package_status: str
    package_blockers: tuple[dict[str, Any], ...]
    admitted_source_ids: tuple[str, ...]
    generation_fingerprint: str | None
    notes: tuple[str, ...]

    @property
    def independent_verification(self) -> bool:
        return False

    @property
    def fabrication_ready(self) -> bool:
        return False

    @property
    def engineering_approved(self) -> bool:
        return False

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": INVENTORY_SCHEMA,
            "project_id": self.project_id,
            "assembly_reference": self.assembly_reference,
            "membership_status": self.membership_status,
            "package_status": self.package_status,
            "independent_verification": self.independent_verification,
            "fabrication_ready": self.fabrication_ready,
            "engineering_approved": self.engineering_approved,
            "component_count": len(self.components),
            "refused_component_count": len(self.refused_components),
            "admitted_count": self.admitted_count,
            "review_allowed_count": self.review_allowed_count,
            "geometry_sufficient_count": self.geometry_sufficient_count,
            "fabrication_ready_count": self.fabrication_ready_count,
            "components": [item.as_mapping() for item in self.components],
            "refused_components": [
                item.as_mapping() for item in self.refused_components],
            "package_blockers": list(self.package_blockers),
            "admitted_source_ids": list(self.admitted_source_ids),
            "generation_fingerprint": self.generation_fingerprint,
            "notes": list(self.notes),
        }


def _blocker(code: str, statement: str, subject: str | None = None) -> dict[str, Any]:
    return {"code": code, "statement": statement, "subject": subject}


def design_component_inventory_for_project(
    project_id: str,
    *,
    assembly_reference: str = "A006",
    repository: Any = None,
    registry: SourceRegistry | None = None,
    generation: Any = None,
    enrichment: DesignMemberScheduleEnrichment | None = None,
    location_evidence: MemberLocationEvidence | None = None,
    reconstruction: A006AssemblyReconstruction | None = None,
) -> DesignComponentInventory:
    """Build the design-source plate/cleat inventory and run the existing component gates.

    A printed plate record enters only when its connection citation is an admitted
    DESIGN_STRUCTURAL design page and it names a detail, drawing and revision. Every entry
    is assessed independently; a refused entry states why. The package is BLOCKED unless
    every component passes Gate D — which this milestone does not claim.
    """
    if not (isinstance(project_id, str) and project_id.strip()):
        raise ValueError("project_id must be a non-empty str.")
    reg = registry if registry is not None else DEFAULT_SOURCE_REGISTRY
    evidence = reconstruction
    if evidence is None:
        evidence = reconstruct_a006_assembly_for_project(
            project_id,
            assembly_reference=assembly_reference,
            repository=repository,
            registry=reg,
            generation=generation,
            enrichment=enrichment,
            location_evidence=location_evidence,
        )

    components: list[InventoryComponent] = []
    refused: list[RefusedComponent] = []
    seen_ids: dict[str, int] = {}
    for connection in evidence.connections:
        citation = connection.citation
        registered = reg.by_id(citation.source_id)
        if registered is None or registered.role != SOURCE_ROLE_DESIGN_STRUCTURAL:
            refused.append(RefusedComponent(
                detail_reference=connection.detail_reference,
                citation=citation,
                plate_type=None,
                code=COMPONENT_REFUSED_SOURCE_NOT_STRUCTURAL,
                reasons=(
                    "the component gate admits DESIGN_STRUCTURAL only; this connection "
                    "citation is not an admitted structural design source.",
                ),
            ))
            continue
        if (citation.drawing_number is None or citation.revision is None
                or connection.detail_reference is None):
            refused.append(RefusedComponent(
                detail_reference=connection.detail_reference,
                citation=citation,
                plate_type=None,
                code=COMPONENT_REFUSED_SOURCE_ADDRESS_INCOMPLETE,
                reasons=(
                    "the printed component record has no complete source address "
                    "(detail reference, drawing number and revision are required).",
                ),
            ))
            continue
        if not connection.plates:
            refused.append(RefusedComponent(
                detail_reference=connection.detail_reference,
                citation=citation,
                plate_type=None,
                code=COMPONENT_REFUSED_PLATE_NOT_A_COMPONENT,
                reasons=("the connection record prints no plate/cleat component.",),
            ))
            continue
        for index, plate in enumerate(connection.plates, start=1):
            if not isinstance(plate, Mapping):
                continue
            base = _component_record(
                connection, plate=plate, index=index, registered=registered)
            # A repeated printed record is a distinct observation; the id stays stable
            # and an occurrence suffix prevents a silent overwrite.
            seen_ids[base.identity.component_id] = (
                seen_ids.get(base.identity.component_id, 0) + 1)
            occurrence = seen_ids[base.identity.component_id]
            record = base
            if occurrence > 1:
                record = dataclasses.replace(
                    base,
                    identity=dataclasses.replace(
                        base.identity,
                        component_id=(
                            f"{base.identity.component_id}-OCC{occurrence:02d}"),
                    ),
                )
            try:
                admitted = admit_operational_record(record)
            except ComponentEvidenceRefused as refused_error:
                refused.append(RefusedComponent(
                    detail_reference=connection.detail_reference,
                    citation=citation,
                    plate_type=_text(plate.get("type")),
                    code=COMPONENT_REFUSED_ADMISSION,
                    reasons=(str(refused_error),),
                ))
                continue
            gate_a = validate_evidence(admitted)
            gate_b = assess_geometry(admitted)
            gate_c = assess_review_drawing(admitted)
            gate_d = assess_fabrication_ready(admitted)
            missing_fields = tuple(sorted({
                item.field
                for gate in (gate_b, gate_c, gate_d)
                for item in gate.missing
            }))
            components.append(InventoryComponent(
                component_id=admitted.identity.component_id,
                detail_reference=connection.detail_reference,
                plate_type=_text(plate.get("type")),
                kind=admitted.identity.kind,
                citation=citation,
                gate_a=gate_a.as_dict(),
                gate_b=gate_b.as_dict(),
                gate_c=gate_c.as_dict(),
                gate_d=gate_d.as_dict(),
                fingerprint=record_fingerprint(admitted),
                evidence_scope=admitted.evidence_scope,
                missing_fields=missing_fields,
                record=admitted,
            ))

    admitted_count = sum(1 for item in components if item.gate_a["allowed"])
    review_allowed_count = sum(1 for item in components if item.gate_c["allowed"])
    geometry_sufficient_count = sum(
        1 for item in components if item.gate_b["allowed"])
    fabrication_ready_count = sum(
        1 for item in components if item.gate_d["allowed"])
    # A design-source component inventory is not a package. Even a hypothetical
    # all-components-Gate-D state would still require an established assembly, an assembly
    # drawing, a package manifest and engineering approval, none of which this module owns.
    # The status is therefore BLOCKED and is never a readiness claim.
    package_status = PACKAGE_STATUS_BLOCKED

    blockers: list[dict[str, Any]] = [
        _blocker(
            "A006_COMPONENT_MEMBERSHIP_NOT_ASSERTED",
            "the components are printed design records, not an established A006 assembly; "
            "no assembly drawing or package-level mark can be assigned.",
        ),
        _blocker(
            "A006_COMPONENT_ASSEMBLY_DRAWING_ABSENT",
            "no assembly drawing or assembly-level bill of materials exists for this "
            "design-source inventory.",
        ),
        _blocker(
            "A006_COMPONENT_MEMBER_GEOMETRY_ABSENT",
            "member lengths, positions and orientations are not stated by the admitted "
            "design evidence, so member part drawings cannot be generated.",
        ),
        _blocker(
            "A006_COMPONENT_ENGINEERING_APPROVAL_ABSENT",
            "no structured engineering approval or fabrication mark exists for any "
            "component; Gate D refuses fabrication-ready output.",
        ),
    ]
    for item in components:
        if not item.gate_c["allowed"]:
            blockers.append(_blocker(
                "A006_COMPONENT_REVIEW_DRAWING_REFUSED",
                "the component outline is incomplete; a review drawing is not generated.",
                item.component_id))
        if not item.gate_d["allowed"]:
            blockers.append(_blocker(
                "A006_COMPONENT_FABRICATION_REFUSED",
                "; ".join(item.gate_d["reasons"][:4])
                or "Gate D refused the component.",
                item.component_id))
    for item in refused:
        blockers.append(_blocker(item.code, "; ".join(item.reasons), None))

    return DesignComponentInventory(
        project_id=project_id,
        assembly_reference=assembly_reference,
        membership_status=evidence.membership_status,
        components=tuple(components),
        refused_components=tuple(refused),
        admitted_count=admitted_count,
        review_allowed_count=review_allowed_count,
        geometry_sufficient_count=geometry_sufficient_count,
        fabrication_ready_count=fabrication_ready_count,
        package_status=package_status,
        package_blockers=tuple(blockers),
        admitted_source_ids=evidence.admitted_source_ids,
        generation_fingerprint=evidence.generation_fingerprint,
        notes=(
            "This inventory is a design-evidence intake, not a fabrication package. Every "
            "component is assessed by the existing A/B/C/D gates and the verdicts are "
            "reported verbatim.",
            "A component with a review-allowed gate C is eligible for a REVIEW drawing only; "
            "it is never eligible for a fabrication-ready drawing without Gate D.",
            "The package status is BLOCKED and fabrication_ready is false; this module has "
            "no vocabulary for approval or readiness.",
        ),
    )
