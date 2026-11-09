"""M12 — END-TO-END PROJECT PACKAGE ASSEMBLY ENGINE.

WHAT THIS IS
============
A project-level orchestrator that composes the existing engines into one reproducible
deliverable:

    M8  DesignFabricationPackage
    M11 member geometry / spatial / relationship / assembly reconstruction
    M9  part/member/assembly drawing production
    M10 connection drawing production
        |
        v
    unified drawing register
    coordinated schedules
    bill of materials
    project QA + unresolved engineering register
    source/revision register
    package manifest + readiness summary
    organised output directory

It does not re-interpret evidence, create a second package model or duplicate identities.
It calls the existing builders and reuses their identities, QA and artifacts.

RELEASE GATES
=============
Package generation, design-evidence completeness, drawing consistency, review-package
availability, fabrication readiness, engineering approval, independent verification and
release authorization are separate statuses. The package can be generated and useful for
review while remaining NOT READY FOR FABRICATION.
"""
from __future__ import annotations

import csv
import dataclasses
import datetime
import hashlib
import io
import json
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from app.cad_engine.a006_design_schedule_enrichment import (
    DesignMemberScheduleEnrichment,
)
from app.cad_engine.a006_member_location_evidence import MemberLocationEvidence
from app.cad_engine.a006_source_registry import (
    DEFAULT_SOURCE_REGISTRY,
    SourceRegistry,
)
from app.cad_engine.design_fabrication_package import (
    DRAWING_STATUS_BLOCKED_MISSING_EVIDENCE,
    DRAWING_STATUS_BLOCKED_UNRESOLVED_DECISION,
    DRAWING_STATUS_FABRICATION_POSSIBLE,
    DRAWING_STATUS_REVIEW_POSSIBLE,
    OUTPUT_BLOCKED,
    OUTPUT_GENERATED,
    DesignFabricationPackage,
    build_design_fabrication_package,
)
from app.cad_engine.field_conflict_overlay import (
    build_field_conflict_register,
    build_field_status_register,
)
from app.cad_engine.field_evidence_status import (
    CONFLICTED,
    ENGINEERING_APPROVAL_REQUIRED,
    FACT,
    NOT_ESTABLISHED,
)
from app.cad_engine.drawing_production_engine import (
    DRAWING_CLASS_ASSEMBLY,
    DRAWING_CLASS_CONNECTION,
    DRAWING_CLASS_MEMBER,
    DRAWING_CLASS_PART,
    DRAWING_CLASS_PART_CANDIDATE,
    DrawingProductionResult,
    PlacementEvidence,
    generate_drawing_package,
)
from app.drawing_generator.member_review_sheet import (
    MemberReviewSheet,
    render_member_review_sheet,
)
from app.drawing_generator.part_review_sheet import (
    PartReviewSheet,
    render_part_review_sheet,
)
from app.drawing_generator.connection_review_sheet import (
    ConnectionReviewSheet,
    connection_review_blockers,
    render_connection_review_sheet,
)
from app.drawing_generator.assembly_review_sheet import (
    AssemblyReviewSheet,
    assembly_review_blockers,
    render_assembly_review_sheet,
)
from app.cad_engine.member_geometry_reconstruction import (
    ASSEMBLY_BLOCKED,
    ASSEMBLY_CANDIDATE,
    ASSEMBLY_NOT_ESTABLISHED,
    ASSEMBLY_READY_FOR_REVIEW,
    GeometryRecoveryResult,
    GeometryQA,
    ProjectSpatialModel,
    RelationshipAndAssemblyResult,
    apply_assembly_candidates,
    apply_member_reconstruction,
    build_project_spatial_model,
    reconstruct_relationships_and_assemblies,
    recover_member_geometry,
    write_reconstruction_report,
)

__all__ = [
    "PROJECT_PACKAGE_SCHEMA",
    "DRAWING_QA_BLOCKED",
    "DRAWING_QA_REVIEW",
    "DRAWING_QA_PASS",
    "BOM_ESTABLISHED",
    "BOM_DERIVED",
    "BOM_CANDIDATE",
    "BOM_UNRESOLVED",
    "BOM_EXCLUDED",
    "BOM_STATUSES",
    "DrawingRegisterEntry",
    "BOMRow",
    "ProjectQAIssue",
    "PackageReadiness",
    "ProjectPackageResult",
    "build_project_package",
]

PROJECT_PACKAGE_SCHEMA = "steelspec-project-package-1"

DRAWING_QA_BLOCKED = "BLOCKED"
DRAWING_QA_REVIEW = "REVIEW_WITH_ISSUES"
DRAWING_QA_PASS = "PASS"

BOM_ESTABLISHED = "ESTABLISHED"
BOM_DERIVED = "DERIVED"
BOM_CANDIDATE = "CANDIDATE"
BOM_UNRESOLVED = "UNRESOLVED"
BOM_EXCLUDED = "EXCLUDED"
BOM_STATUSES = (
    BOM_ESTABLISHED, BOM_DERIVED, BOM_CANDIDATE,
    BOM_UNRESOLVED, BOM_EXCLUDED)


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _json(value: Any) -> str:
    return json.dumps(value, indent=2, sort_keys=True) + "\n"


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_json(value), encoding="utf-8")


def _write_csv(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = sorted({key for row in rows for key in row})
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({
                key: (json.dumps(value, sort_keys=True)
                      if isinstance(value, (dict, list, tuple)) else value)
                for key, value in row.items()})


def _citation_revision(citation: str | None) -> str | None:
    if not citation:
        return None
    match = re.search(r"rev\s+([A-Za-z0-9]+)", citation)
    return match.group(1) if match else None


@dataclasses.dataclass(frozen=True)
class DrawingRegisterEntry:
    drawing_id: str
    drawing_number: str
    category: str
    title: str
    related_identity: str
    source_drawing: str | None
    source_detail: str | None
    source_revision: str | None
    status: str
    qa_status: str
    blockers: tuple[str, ...]
    output_filename: str | None
    manifest_reference: str
    relationship_ids: tuple[str, ...] = ()

    def as_mapping(self) -> dict[str, Any]:
        return {
            "drawing_id": self.drawing_id,
            "drawing_number": self.drawing_number,
            "category": self.category,
            "title": self.title,
            "related_identity": self.related_identity,
            "source_drawing": self.source_drawing,
            "source_detail": self.source_detail,
            "source_revision": self.source_revision,
            "status": self.status,
            "qa_status": self.qa_status,
            "blockers": list(self.blockers),
            "output_filename": self.output_filename,
            "manifest_reference": self.manifest_reference,
            "relationship_ids": list(self.relationship_ids),
        }


@dataclasses.dataclass(frozen=True)
class BOMRow:
    bom_id: str
    status: str
    steel_spec_id: str
    source_mark: str | None
    description: str
    section: str | None
    grade: str | None
    length_mm: Any
    quantity: Any
    unit: str | None
    source_citation: str | None
    reasons: tuple[str, ...]
    # M18 — plate-specific fields are kept independent. A part row carries length, width
    # and thickness separately; a member row leaves them null. Bolt, hole, weld and material
    # fields are separate too, so a known bolt size never stands in for a hole diameter.
    width_mm: Any = None
    thickness_mm: Any = None
    bolt_type: Any = None
    bolt_quantity: Any = None
    bolt_size: Any = None
    bolt_diameter_mm: Any = None
    bolt_grade: Any = None
    bolt_grade_status: Any = None
    bolt_grade_admitted: Any = None
    conflicted_fields: Any = None
    hole_count: Any = None
    hole_diameter_mm: Any = None
    hole_centres_mm: Any = None
    slot_geometry: Any = None
    weld_type: Any = None
    weld_size: Any = None
    weld_extent: Any = None
    material_grade: Any = None
    approval_status: Any = None
    # M19 — member evidence. Section-profile geometry stays separate from member
    # length/quantity/grade; spatial observations stay separate from fabrication fields.
    section_family: Any = None
    section_profile: Any = None
    section_profile_status: Any = None
    section_profile_complete: Any = None
    section_catalogue_reference: Any = None
    material_standard: Any = None
    occurrence_candidate_count: Any = None
    occurrence_confirmed_count: Any = None
    quantity_evidence_status: Any = None
    grid_observation: Any = None
    level_observation: Any = None
    graphical_direction: Any = None
    plan_location: Any = None
    member_relationships: Any = None
    design_grouping: Any = None
    connection_ids: Any = None
    relationship_ids: Any = None
    completeness_status: Any = None
    recovered_field_count: Any = None
    remaining_field_count: Any = None
    unresolved_member_fields: Any = None
    drawing_eligibility: Any = None
    field_evidence: Mapping[str, Any] = dataclasses.field(default_factory=dict)

    def as_mapping(self) -> dict[str, Any]:
        mapping = {
            "bom_id": self.bom_id,
            "status": self.status,
            "steel_spec_id": self.steel_spec_id,
            "source_mark": self.source_mark,
            "description": self.description,
            "section": self.section,
            "section_family": self.section_family,
            "section_profile": self.section_profile,
            "section_profile_status": self.section_profile_status,
            "section_profile_complete": self.section_profile_complete,
            "section_catalogue_reference": self.section_catalogue_reference,
            "grade": self.grade,
            "material_standard": self.material_standard,
            "material_grade": self.material_grade,
            "length_mm": self.length_mm,
            "width_mm": self.width_mm,
            "thickness_mm": self.thickness_mm,
            "quantity": self.quantity,
            "occurrence_candidate_count": self.occurrence_candidate_count,
            "occurrence_confirmed_count": self.occurrence_confirmed_count,
            "quantity_evidence_status": self.quantity_evidence_status,
            "grid_observation": self.grid_observation,
            "level_observation": self.level_observation,
            "graphical_direction": self.graphical_direction,
            "plan_location": self.plan_location,
            "member_relationships": self.member_relationships,
            "design_grouping": self.design_grouping,
            "connection_ids": self.connection_ids,
            "relationship_ids": self.relationship_ids,
            "completeness_status": self.completeness_status,
            "recovered_field_count": self.recovered_field_count,
            "remaining_field_count": self.remaining_field_count,
            "unresolved_member_fields": self.unresolved_member_fields,
            "drawing_eligibility": self.drawing_eligibility,
            "unit": self.unit,
            "bolt_type": self.bolt_type,
            "bolt_quantity": self.bolt_quantity,
            "bolt_size": self.bolt_size,
            "bolt_diameter_mm": self.bolt_diameter_mm,
            "bolt_grade": self.bolt_grade,
            "hole_count": self.hole_count,
            "hole_diameter_mm": self.hole_diameter_mm,
            "hole_centres_mm": self.hole_centres_mm,
            "slot_geometry": self.slot_geometry,
            "weld_type": self.weld_type,
            "weld_size": self.weld_size,
            "weld_extent": self.weld_extent,
            "approval_status": self.approval_status,
            "source_citation": self.source_citation,
            "field_evidence": dict(self.field_evidence),
            "reasons": list(self.reasons),
        }
        if self.conflicted_fields:
            mapping["bolt_grade_status"] = self.bolt_grade_status
            mapping["bolt_grade_admitted"] = self.bolt_grade_admitted
            mapping["conflicted_fields"] = self.conflicted_fields
        return mapping


@dataclasses.dataclass(frozen=True)
class ProjectQAIssue:
    issue_id: str
    code: str
    severity: str
    category: str
    affected_object: str | None
    statement: str
    required_resolution: str
    evidence_references: tuple[str, ...]
    impact: str
    source_engine: str
    classification: str = "UNRESOLVED"

    def as_mapping(self) -> dict[str, Any]:
        return {
            "issue_id": self.issue_id,
            "code": self.code,
            "severity": self.severity,
            "category": self.category,
            "affected_object": self.affected_object,
            "statement": self.statement,
            "required_resolution": self.required_resolution,
            "evidence_references": list(self.evidence_references),
            "impact": self.impact,
            "source_engine": self.source_engine,
            "classification": self.classification,
        }


@dataclasses.dataclass(frozen=True)
class PackageReadiness:
    package_generated: bool
    design_evidence_complete: bool
    drawing_consistency_passed: bool
    review_package_available: bool
    fabrication_ready: bool
    engineering_approved: bool
    independent_verification: bool
    release_authorized: bool
    status: str
    statement: str
    blockers: tuple[str, ...]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "package_generated": self.package_generated,
            "design_evidence_complete": self.design_evidence_complete,
            "drawing_consistency_passed": self.drawing_consistency_passed,
            "review_package_available": self.review_package_available,
            "fabrication_ready": self.fabrication_ready,
            "engineering_approved": self.engineering_approved,
            "independent_verification": self.independent_verification,
            "release_authorized": self.release_authorized,
            "status": self.status,
            "statement": self.statement,
            "blockers": list(self.blockers),
        }


@dataclasses.dataclass(frozen=True)
class ProjectPackageResult:
    package: DesignFabricationPackage
    reconstruction: GeometryRecoveryResult
    spatial: ProjectSpatialModel
    relationships: RelationshipAndAssemblyResult
    drawing_result: DrawingProductionResult
    drawing_register: tuple[DrawingRegisterEntry, ...]
    schedules: Mapping[str, tuple[dict[str, Any], ...]]
    bom: tuple[BOMRow, ...]
    qa: tuple[ProjectQAIssue, ...]
    source_register: tuple[dict[str, Any], ...]
    readiness: PackageReadiness
    artifacts: tuple[dict[str, Any], ...]
    manifest: Mapping[str, Any]
    output_dir: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": PROJECT_PACKAGE_SCHEMA,
            "package_id": self.package.identity.package_id,
            "project_id": self.package.identity.project_id,
            "drawing_register": [
                item.as_mapping() for item in self.drawing_register],
            "schedules": {name: list(rows)
                          for name, rows in self.schedules.items()},
            "bom": [item.as_mapping() for item in self.bom],
            "qa": [item.as_mapping() for item in self.qa],
            "source_register": [dict(item) for item in self.source_register],
            "readiness": self.readiness.as_mapping(),
            "artifacts": [dict(item) for item in self.artifacts],
            "manifest": dict(self.manifest),
            "output_dir": self.output_dir,
        }


# ======================================================================================
# Drawing register
# ======================================================================================
def _model_by_drawing_id(drawing_result: DrawingProductionResult) -> dict[str, Any]:
    models: dict[str, Any] = {}
    for model in (
            *drawing_result.part_models, *drawing_result.member_models,
            *drawing_result.assembly_models, *drawing_result.connection_models):
        models[model.drawing_id] = model
    return models


def _drawing_title_and_source(
    plan: Any,
    package: DesignFabricationPackage,
    models: Mapping[str, Any],
) -> tuple[str, str, str | None, str | None, str | None]:
    model = models.get(plan.drawing_id)
    if plan.drawing_class == DRAWING_CLASS_PART and model is not None:
        return (
            f"PART {model.source_component_id} — {model.detail_reference or 'DETAIL NOT STATED'}",
            model.part_id,
            model.detail_reference,
            model.citations[0] if model.citations else None,
            _citation_revision(model.citations[0] if model.citations else None),
        )
    if plan.drawing_class == DRAWING_CLASS_MEMBER and model is not None:
        return (
            f"MEMBER {model.source_mark} — {model.section or 'SECTION NOT ESTABLISHED'}",
            model.member_id,
            model.detail_reference,
            model.citations[0] if model.citations else None,
            _citation_revision(model.citations[0] if model.citations else None),
        )
    if plan.drawing_class == DRAWING_CLASS_CONNECTION and model is not None:
        return (
            f"CONNECTION {model.detail_reference or model.connection_id} — {model.category}",
            model.connection_id,
            model.detail_reference,
            model.source_drawing_number,
            model.source_revision,
        )
    if plan.drawing_class == DRAWING_CLASS_ASSEMBLY and model is not None:
        return (
            f"ASSEMBLY {model.source_reference}",
            model.assembly_id,
            model.source_reference,
            None,
            None,
        )
    if plan.drawing_class == DRAWING_CLASS_PART_CANDIDATE:
        candidate = next(
            (item for item in package.part_candidates
             if item.candidate_id == plan.subject_id), None)
        return (
            f"PART CANDIDATE {candidate.subject if candidate else plan.subject_id}",
            plan.subject_id,
            candidate.detail_reference if candidate else None,
            candidate.citation if candidate else None,
            _citation_revision(candidate.citation if candidate else None),
        )
    return (
        f"{plan.drawing_class} {plan.subject_id}",
        plan.subject_id, None, None, None)


def build_drawing_register(
    drawing_result: DrawingProductionResult,
    package: DesignFabricationPackage,
    node_relationships: Mapping[str, Sequence[str]] | None = None,
) -> tuple[DrawingRegisterEntry, ...]:
    models = _model_by_drawing_id(drawing_result)
    artifacts = {item.drawing_id: item for item in drawing_result.artifacts}
    qa_by_subject: dict[str, list[Any]] = {}
    for item in drawing_result.qa:
        if item.subject_id:
            qa_by_subject.setdefault(item.subject_id, []).append(item)
    entries: list[DrawingRegisterEntry] = []
    for plan in drawing_result.plan:
        title, identity, detail, source, revision = _drawing_title_and_source(
            plan, package, models)
        subject_qa = qa_by_subject.get(plan.subject_id, ())
        blocking = any(
            item.severity in ("CRITICAL", "BLOCKING") for item in subject_qa)
        if not plan.rendered:
            qa_status = DRAWING_QA_BLOCKED
        elif blocking:
            qa_status = DRAWING_QA_REVIEW
        else:
            qa_status = DRAWING_QA_PASS
        artifact = artifacts.get(plan.drawing_id)
        entries.append(DrawingRegisterEntry(
            drawing_id=plan.drawing_id,
            drawing_number=plan.drawing_number,
            category=plan.drawing_class,
            title=title,
            related_identity=identity,
            source_drawing=source,
            source_detail=detail,
            source_revision=revision,
            status=plan.status,
            qa_status=qa_status,
            blockers=tuple(plan.blockers),
            output_filename=artifact.path if artifact else None,
            manifest_reference=(
                f"drawing-manifest.json#/artifacts/{plan.drawing_id}"),
            relationship_ids=tuple(
                (node_relationships or {}).get(identity, ())),
        ))
    order = {
        DRAWING_CLASS_PART: 0, DRAWING_CLASS_MEMBER: 1,
        DRAWING_CLASS_ASSEMBLY: 2, DRAWING_CLASS_CONNECTION: 3,
        DRAWING_CLASS_PART_CANDIDATE: 4,
    }
    return tuple(sorted(
        entries, key=lambda item: (
            order.get(item.category, 9), item.drawing_number)))


# ======================================================================================
# Schedules
# ======================================================================================
def _schedule_drawing_number(
    register: Sequence[DrawingRegisterEntry], identity: str,
) -> str | None:
    return next(
        (item.drawing_number for item in register
         if item.related_identity == identity), None)


def build_member_review_sheets(
    package: DesignFabricationPackage,
    drawing_dir: str | Path,
    *,
    issue_date: Any,
    revision: str = "A",
) -> tuple[MemberReviewSheet, ...]:
    """Generate one A3 evidence review sheet for every steel candidate member."""
    root = Path(drawing_dir)
    review_dir = root / "member-review-sheets"
    review_dir.mkdir(parents=True, exist_ok=True)
    sheets: list[MemberReviewSheet] = []
    for member in package.members:
        digest = hashlib.sha256(
            f"{package.identity.package_id}|MEMBER_REVIEW|{member.member_id}|"
            f"{revision}".encode("utf-8")).hexdigest()[:8].upper()
        drawing_id = f"SS-DWG-MR-{digest}"
        path = review_dir / f"{drawing_id}-member-review.pdf"
        render_member_review_sheet(
            member, path, package=package, issue_date=issue_date,
            drawing_number=drawing_id)
        profile_status = (
            "COMPLETE" if member.section_profile_complete else
            "PARTIAL" if member.section_profile else "NOT_ESTABLISHED")
        sheets.append(MemberReviewSheet(
            drawing_id=drawing_id,
            drawing_number=drawing_id,
            member_id=member.member_id,
            source_mark=member.source_mark,
            path=str(path.relative_to(root)),
            sha256=_sha256_file(path),
            byte_size=path.stat().st_size,
            citations=tuple(member.citations),
            profile_status=profile_status,
            unresolved_fields=tuple(
                member.unresolved_member_fields
                or member.missing_fields or ()),
            fabrication_blockers=tuple(
                (member.drawing_eligibility or {}).get(
                    "fabrication_reasons") or ()),
        ))
    return tuple(sheets)


def build_part_review_sheets(
    package: DesignFabricationPackage,
    drawing_dir: str | Path,
    *,
    issue_date: Any,
    revision: str = "A",
) -> tuple[PartReviewSheet, ...]:
    """Generate one A3 evidence review sheet for every admitted part."""
    root = Path(drawing_dir)
    review_dir = root / "part-review-sheets"
    review_dir.mkdir(parents=True, exist_ok=True)
    sheets: list[PartReviewSheet] = []
    for part in package.parts:
        digest = hashlib.sha256(
            f"{package.identity.package_id}|PART_REVIEW|{part.part_id}|"
            f"{revision}".encode("utf-8")).hexdigest()[:8].upper()
        drawing_id = f"SS-DWG-PR-{digest}"
        path = review_dir / f"{drawing_id}-part-review.pdf"
        render_part_review_sheet(
            part, path, package=package, issue_date=issue_date,
            drawing_number=drawing_id)
        sheets.append(PartReviewSheet(
            drawing_id=drawing_id,
            drawing_number=drawing_id,
            part_id=part.part_id,
            source_component_id=part.source_component_id,
            path=str(path.relative_to(root)),
            sha256=_sha256_file(path),
            byte_size=path.stat().st_size,
            citations=tuple(
                dict.fromkeys(
                    [part.citation]
                    + [
                        connection.citation
                        for connection in package.connections
                        if part.part_id in (connection.part_ids or ())
                        and connection.citation])),
            geometry_status=(
                "COMPLETE" if all(value is not None for value in (
                    part.outline_length_mm, part.outline_width_mm,
                    part.outline_thickness_mm)) else
                "PARTIAL" if any(value is not None for value in (
                    part.outline_length_mm, part.outline_width_mm,
                    part.outline_thickness_mm)) else "NOT_ESTABLISHED"),
            unresolved_fields=tuple(part.missing_fields),
            fabrication_blockers=(
                tuple(part.missing_fields)
                + tuple(
                    f"conflicted {field}"
                    for field in getattr(part, "conflicted_fields", ()) or ())),
            conflicted_fields=tuple(
                getattr(part, "conflicted_fields", ()) or ()),
        ))
    return tuple(sheets)


def build_connection_review_sheets(
    package: DesignFabricationPackage,
    drawing_dir: str | Path,
    *,
    issue_date: Any,
    revision: str = "A",
    completeness: Mapping[str, Any] | None = None,
    relationships: Sequence[Mapping[str, Any]] = (),
) -> tuple[ConnectionReviewSheet, ...]:
    """Generate one A3 evidence review sheet for every admitted connection."""
    root = Path(drawing_dir)
    review_dir = root / "connection-review-sheets"
    review_dir.mkdir(parents=True, exist_ok=True)
    connections_completeness = (
        (completeness or {}).get("connections") or {})
    parts_by_id = {part.part_id: part for part in package.parts}
    relationship_index: dict[str, list[Mapping[str, Any]]] = {}
    for item in relationships:
        for key in ("source_node_id", "target_node_id"):
            identity = item.get(key)
            if isinstance(identity, str) and identity.startswith("SS-CX-"):
                bucket = relationship_index.setdefault(identity, [])
                if item not in bucket:
                    bucket.append(item)
    sheets: list[ConnectionReviewSheet] = []
    for connection in package.connections:
        digest = hashlib.sha256(
            f"{package.identity.package_id}|CONNECTION_REVIEW|"
            f"{connection.connection_id}|{revision}".encode("utf-8")
        ).hexdigest()[:8].upper()
        drawing_id = f"SS-DWG-CR-{digest}"
        path = review_dir / f"{drawing_id}-connection-review.pdf"
        completeness_cell = connections_completeness.get(
            connection.connection_id) or {}
        related = tuple(relationship_index.get(connection.connection_id, ()))
        render_connection_review_sheet(
            connection, path, package=package, issue_date=issue_date,
            drawing_number=drawing_id, completeness=completeness_cell,
            relationships=related)
        citations: list[str] = []
        if connection.citation:
            citations.append(connection.citation)
        for item in connection.cross_revision_observations or ():
            for citation in item.get("evidence") or ():
                if citation and citation not in citations:
                    citations.append(citation)
        for item in related:
            citation = item.get("source_citation")
            if citation and citation not in citations:
                citations.append(citation)
        association = connection.member_association_evidence or {}
        part_associations = []
        for part_id in connection.part_ids or ():
            part = parts_by_id.get(part_id)
            if part is None:
                part_associations.append({
                    "part_id": part_id,
                    "source_component_id": None,
                    "classification": "UNRESOLVED",
                    "provenance": None,
                    "note": "Part identity is not present in the admitted package.",
                })
                continue
            part_associations.append({
                "part_id": part.part_id,
                "source_component_id": part.source_component_id,
                "classification": "FACT",
                "basis": "ADMITTED_COMPONENT_EVIDENCE",
                "provenance": part.citation,
                "note": (
                    "Component association carried from the admitted part. It is "
                    "not connection applicability."),
            })
        sheets.append(ConnectionReviewSheet(
            drawing_id=drawing_id,
            drawing_number=drawing_id,
            connection_id=connection.connection_id,
            detail_reference=connection.detail_reference,
            path=str(path.relative_to(root)),
            sha256=_sha256_file(path),
            byte_size=path.stat().st_size,
            citations=tuple(citations),
            member_association_status=(
                association.get("status") or "NOT_ESTABLISHED"),
            member_classification=(
                association.get("classification") or "UNRESOLVED"),
            part_ids=tuple(connection.part_ids or ()),
            plate_geometry_status=(
                completeness_cell.get("plate_geometry_status")
                or "NO_PLATE_RECORD"),
            evidence_status=(
                connection.evidence_status or connection.package_status),
            unresolved_fields=tuple(
                connection.unresolved_fields
                or completeness_cell.get("remaining_fields") or ()),
            fabrication_blockers=tuple(
                connection_review_blockers(connection, completeness_cell)),
            extra={
                "source_drawing": connection.drawing_number,
                "source_revision": connection.revision,
                "source_page": connection.page_number,
                "part_associations": part_associations,
                "structural_relationship_ids": [
                    item.get("relationship_id") for item in related
                    if item.get("relationship_id")],
                "structural_relationships": [
                    {
                        "relationship_id": item.get("relationship_id"),
                        "relationship_type": item.get("relationship_type"),
                        "classification": item.get("classification"),
                        "source_node_id": item.get("source_node_id"),
                        "target_node_id": item.get("target_node_id"),
                        "source_reference": item.get("source_reference"),
                        "target_reference": item.get("target_reference"),
                        "source_citation": item.get("source_citation"),
                        "unresolved_conditions": list(
                            item.get("unresolved_conditions") or ()),
                    }
                    for item in related],
            },
        ))
    return tuple(sheets)


def build_assembly_review_sheets(
    package: DesignFabricationPackage,
    drawing_dir: str | Path,
    *,
    issue_date: Any,
    revision: str = "A",
    assembly_candidates: Sequence[Mapping[str, Any]] = (),
    structural_relationships: Sequence[Mapping[str, Any]] = (),
) -> tuple[AssemblyReviewSheet, ...]:
    """Generate one A3 review sheet per supported assembly candidate.

    A candidate is a design grouping under review. Nothing on the sheet establishes a
    fabrication assembly, member placement, orientation, length or quantity.
    """
    root = Path(drawing_dir)
    review_dir = root / "assembly-review-sheets"
    review_dir.mkdir(parents=True, exist_ok=True)
    members_by_id = {member.member_id: member for member in package.members}
    parts_by_id = {part.part_id: part for part in package.parts}
    sheets: list[AssemblyReviewSheet] = []
    for candidate in sorted(
            assembly_candidates,
            key=lambda item: str(item.get("candidate_id") or "")):
        candidate_id = str(candidate.get("candidate_id") or "")
        if not candidate_id:
            raise ValueError("assembly candidate has no candidate_id")
        member_ids = tuple(str(item) for item in candidate.get("member_ids") or ())
        member_marks = tuple(
            str(item) for item in candidate.get("member_marks") or ())
        members = [members_by_id[item] for item in member_ids
                   if item in members_by_id]
        mark_set = set(member_marks)
        connections = sorted(
            (connection for connection in package.connections
             if mark_set & set(connection.connects_members or ())),
            key=lambda item: item.connection_id)
        part_ids: list[str] = []
        for connection in connections:
            for part_id in connection.part_ids or ():
                if part_id not in part_ids:
                    part_ids.append(part_id)
        parts = [parts_by_id[item] for item in part_ids if item in parts_by_id]
        identity_set = set(member_ids)
        relationships = sorted(
            (item for item in structural_relationships
             if item.get("source_node_id") in identity_set
             or item.get("target_node_id") in identity_set),
            key=lambda item: str(item.get("relationship_id") or ""))

        digest = hashlib.sha256(
            f"{package.identity.package_id}|ASSEMBLY_REVIEW|"
            f"{candidate_id}|{revision}".encode("utf-8")).hexdigest()[:8].upper()
        drawing_id = f"SS-DWG-AR-{digest}"
        path = review_dir / f"{drawing_id}-assembly-review.pdf"
        render_assembly_review_sheet(
            candidate, path, package=package, members=members,
            connections=connections, parts=parts,
            relationships=relationships, issue_date=issue_date,
            drawing_number=drawing_id)

        citations: list[str] = []
        for value in (
                candidate.get("source_citation"),
                *[item.citation for item in connections if item.citation],
                *[item.get("source_citation") for item in relationships
                  if item.get("source_citation")],
                *[citation for member in members
                  for citation in (member.citations or ())]):
            if value and value not in citations:
                citations.append(str(value))

        unresolved: list[str] = []
        for item in candidate.get("blockers") or ():
            text = str(item)
            if text and text not in unresolved:
                unresolved.append(text)
        for member in members:
            for field in member.unresolved_member_fields or ():
                text = f"{member.source_mark}:{field}"
                if text not in unresolved:
                    unresolved.append(text)
        for connection in connections:
            for field in connection.unresolved_fields or ():
                text = f"{connection.connection_id}:{field}"
                if text not in unresolved:
                    unresolved.append(text)

        member_evidence = [{
            "member_id": member.member_id,
            "source_mark": member.source_mark,
            "section": member.section,
            "section_classification": (
                member.field_classifications or {}).get("section", "FACT"),
            "section_profile_status": member.section_profile_status,
            "section_profile_classification": (
                member.section_profile_classification),
            "section_profile_basis": member.section_profile_basis,
            "length_mm": member.length_mm,
            "quantity": member.quantity,
            "grade": member.grade,
            "placement_status": "NOT_ESTABLISHED",
            "orientation_status": "NOT_ESTABLISHED",
            "unresolved_fields": list(
                member.unresolved_member_fields or member.missing_fields or ()),
        } for member in members]
        connection_associations = [{
            "connection_id": connection.connection_id,
            "detail_reference": connection.detail_reference,
            "connection_type": connection.connection_type,
            "member_marks": [
                mark for mark in connection.connects_members
                if mark in mark_set],
            "association_status": (
                (connection.member_association_evidence or {}).get("status")
                or "NOT_ESTABLISHED"),
            "association_classification": (
                (connection.member_association_evidence or {}).get(
                    "classification") or "UNRESOLVED"),
            "fabrication_applicability": "UNRESOLVED",
        } for connection in connections]
        part_associations = [{
            "part_id": part.part_id,
            "source_component_id": part.source_component_id,
            "classification": "FACT",
            "basis": "ADMITTED_COMPONENT_EVIDENCE",
            "provenance": part.citation,
            "note": (
                "Component evidence reached through a connection association. It is "
                "not assembly membership."),
        } for part in parts]

        sheets.append(AssemblyReviewSheet(
            drawing_id=drawing_id,
            drawing_number=drawing_id,
            candidate_id=candidate_id,
            member_ids=member_ids,
            member_marks=member_marks,
            source_detail=candidate.get("source_detail"),
            source_citation=candidate.get("source_citation"),
            membership_classification=(
                candidate.get("membership_classification") or "UNRESOLVED"),
            geometry_status=(
                candidate.get("geometry_status") or "UNRESOLVED"),
            connection_applicability_status="UNRESOLVED",
            path=str(path.relative_to(root)),
            sha256=_sha256_file(path),
            byte_size=path.stat().st_size,
            citations=tuple(citations),
            unresolved_fields=tuple(unresolved),
            fabrication_blockers=tuple(assembly_review_blockers(candidate)),
            extra={
                "candidate_type": candidate.get("candidate_type"),
                "design_grouping_id": candidate.get("source_grouping_id"),
                "confirmed": False,
                "status": candidate.get("status"),
                "member_evidence": member_evidence,
                "relationships": [{
                    "relationship_id": item.get("relationship_id"),
                    "relationship_type": item.get("relationship_type"),
                    "source_node_id": item.get("source_node_id"),
                    "target_node_id": item.get("target_node_id"),
                    "source_reference": item.get("source_reference"),
                    "target_reference": item.get("target_reference"),
                    "classification": item.get("classification"),
                    "source_citation": item.get("source_citation"),
                    "statement": item.get("statement"),
                    "unresolved_conditions": list(
                        item.get("unresolved_conditions") or ()),
                } for item in relationships],
                "connection_associations": connection_associations,
                "part_associations": part_associations,
                "part_ids": [part.part_id for part in parts],
                "placement_status": "NOT_ESTABLISHED",
                "orientation_status": "NOT_ESTABLISHED",
                "physical_membership_status": "NOT_ESTABLISHED",
                "fabrication_assembly_confirmed": False,
            },
        ))
    return tuple(sheets)


def build_schedules(
    package: DesignFabricationPackage,
    register: Sequence[DrawingRegisterEntry],
    completeness: Mapping[str, Any] | None = None,
    member_review_sheets: Sequence[Any] = (),
    part_review_sheets: Sequence[Any] = (),
    connection_review_sheets: Sequence[Any] = (),
    assembly_review_sheets: Sequence[Any] = (),
    assembly_candidates: Sequence[Mapping[str, Any]] = (),
) -> dict[str, tuple[dict[str, Any], ...]]:
    schedules: dict[str, tuple[dict[str, Any], ...]] = {}
    parts_by_id = {part.part_id: part for part in package.parts}
    connection_completeness = (completeness or {}).get("connections") or {}
    member_review_by_id = {
        item.member_id: item for item in member_review_sheets}
    part_review_by_id = {
        item.part_id: item for item in part_review_sheets}
    connection_review_by_id = {
        item.connection_id: item for item in connection_review_sheets}
    for name, rows in package.schedules.items():
        enriched: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            identity = (
                item.get("member_id") or item.get("part_id")
                or item.get("connection_id"))
            if identity:
                item["drawing_number"] = _schedule_drawing_number(
                    register, str(identity))
            part = parts_by_id.get(str(item.get("part_id")))
            if part is not None:
                weld_type, weld_size, weld_extent = _weld_fields(part.weld_evidence)
                part_status = dict(getattr(part, "field_status", {}) or {})
                bolt_grade_status = part_status.get(
                    "bolt_grade",
                    FACT if part.bolt_grade is not None else NOT_ESTABLISHED)
                item.update({
                    "bolt_type": _bolt_type(part),
                    "bolt_quantity": part.bolt_quantity,
                    "bolt_size": part.bolt_size,
                    "bolt_diameter_mm": _bolt_diameter_mm(part),
                    "bolt_grade": part.bolt_grade,
                    "hole_count": part.hole_count,
                    "hole_diameter_mm": part.hole_diameter_mm,
                    "hole_centres_mm": part.hole_centres_mm,
                    "slot_geometry": None,
                    "weld_type": weld_type,
                    "weld_size": weld_size,
                    "weld_extent": weld_extent,
                    "field_evidence": _part_field_evidence(part),
                    "approval_status": part.approval_status,
                })
                if getattr(part, "conflicted_fields", ()):
                    item.update({
                        "bolt_grade_status": bolt_grade_status,
                        "bolt_grade_admitted": bolt_grade_status in (
                            FACT, "DERIVED"),
                        "conflicted_fields": list(part.conflicted_fields),
                        "field_status": part_status,
                    })
            member_review = member_review_by_id.get(str(item.get("member_id")))
            if member_review is not None:
                item["member_review_sheet_number"] = member_review.drawing_number
                item["member_review_sheet_path"] = (
                    f"drawing-production/{member_review.path}")
                item["member_review_sheet_sha256"] = member_review.sha256
            part_review = part_review_by_id.get(str(item.get("part_id")))
            if part_review is not None:
                item["part_review_sheet_number"] = part_review.drawing_number
                item["part_review_sheet_path"] = (
                    f"drawing-production/{part_review.path}")
                item["part_review_sheet_sha256"] = part_review.sha256
            enriched.append(item)
        schedules[name] = tuple(enriched)

    connection_rows_list: list[dict[str, Any]] = []
    for connection in package.connections:
        row = {
            "connection_id": connection.connection_id,
            "drawing_number": _schedule_drawing_number(
                register, connection.connection_id),
            "detail_reference": connection.detail_reference,
            "connection_type": connection.connection_type,
            "source_id": connection.source_id,
            "drawing_number_source": connection.drawing_number,
            "revision_source": connection.revision,
            "page_number": connection.page_number,
            "connects_members": list(connection.connects_members),
            "part_ids": list(connection.part_ids),
            "assembly_applicability": connection.assembly_applicability,
            "package_status": connection.package_status,
            "bolt_groups": [dict(item) for item in connection.bolts],
            "plate_records": [dict(item) for item in connection.plates],
            "weld_records": [dict(item) for item in connection.welds],
            "citation": connection.citation,
            "confidence": connection.confidence,
            "basis": connection.basis,
            "statement": connection.statement,
            "evidence_status": connection.evidence_status,
            "member_association_evidence": (
                dict(connection.member_association_evidence)
                if connection.member_association_evidence is not None else None),
            "plate_evidence": [dict(item) for item in connection.plate_evidence],
            "bolt_evidence": [dict(item) for item in connection.bolt_evidence],
            "weld_evidence": [dict(item) for item in connection.weld_evidence],
            "hole_evidence": [dict(item) for item in connection.hole_evidence],
            "cross_revision_observations": [
                dict(item) for item in connection.cross_revision_observations],
            "cross_sheet_observations": [
                dict(item) for item in connection.cross_sheet_observations],
            "connection_field_evidence": {
                key: dict(value)
                for key, value in connection.connection_field_evidence.items()},
            "unresolved_fields": list(connection.unresolved_fields),
            "drawing_eligibility": dict(connection.drawing_eligibility),
            "connection_blockers": list(connection.connection_blockers),
            "completeness": dict(
                connection_completeness.get(connection.connection_id) or {}),
        }
        review = connection_review_by_id.get(connection.connection_id)
        if review is not None:
            row["connection_review_sheet_number"] = review.drawing_number
            row["connection_review_sheet_path"] = (
                f"drawing-production/{review.path}")
            row["connection_review_sheet_sha256"] = review.sha256
        connection_rows_list.append(row)
    connection_rows = tuple(connection_rows_list)
    schedules["connection_schedule"] = connection_rows

    assembly_rows = tuple({
        "assembly_id": assembly.assembly_id,
        "drawing_number": _schedule_drawing_number(
            register, assembly.assembly_id),
        "source_reference": assembly.source_reference,
        "member_ids": list(assembly.member_ids),
        "source_marks": list(assembly.source_marks),
        "complete_member_count": assembly.complete_member_count,
        "drawing_status": assembly.drawing_status,
        "drawing_blockers": list(assembly.drawing_blockers),
    } for assembly in package.assemblies)
    schedules["assembly_schedule"] = assembly_rows

    assembly_review_by_id = {
        item.candidate_id: item for item in assembly_review_sheets}
    if assembly_review_sheets:
        assembly_candidate_rows: list[dict[str, Any]] = []
        for rows in assembly_candidates:
            candidate = dict(rows)
            review = assembly_review_by_id.get(str(candidate.get("candidate_id")))
            if review is not None:
                candidate["assembly_review_sheet_number"] = review.drawing_number
                candidate["assembly_review_sheet_path"] = (
                    f"drawing-production/{review.path}")
                candidate["assembly_review_sheet_sha256"] = review.sha256
            assembly_candidate_rows.append(candidate)
        schedules["assembly_candidate_schedule"] = tuple(assembly_candidate_rows)

    schedules["drawing_register"] = tuple(
        item.as_mapping() for item in register)
    return schedules


def build_schedule_qa(
    package: DesignFabricationPackage,
    register: Sequence[DrawingRegisterEntry],
    schedules: Mapping[str, Sequence[Mapping[str, Any]]],
) -> tuple[ProjectQAIssue, ...]:
    issues: list[ProjectQAIssue] = []
    register_identities = {item.related_identity for item in register}
    register_numbers = [item.drawing_number for item in register]
    duplicates = sorted({
        value for value in register_numbers if register_numbers.count(value) > 1})
    for value in duplicates:
        issues.append(_issue(
            code="QA_DUPLICATE_DRAWING_IDENTITY", severity="CRITICAL",
            category="DRAWING", affected=value,
            statement=f"Duplicate drawing identity {value!r}.",
            resolution="Make every drawing identity unique.",
            references=(), impact="BLOCKS_DRAWING_CONSISTENCY",
            engine="M12"))

    def check_schedule(name: str, key: str) -> None:
        for row in schedules.get(name, ()):
            identity = row.get(key)
            if identity and str(identity) not in register_identities:
                issues.append(_issue(
                    code="QA_SCHEDULE_DRAWING_MISSING", severity="BLOCKING",
                    category="SCHEDULE", affected=str(identity),
                    statement=(
                        f"{name} row {identity!r} has no drawing register entry."),
                    resolution="Regenerate the drawing register for this subject.",
                    references=(name,), impact="BLOCKS_DRAWING_CONSISTENCY",
                    engine="M12"))

    check_schedule("member_schedule", "member_id")
    check_schedule("plate_schedule", "part_id")
    check_schedule("bolt_schedule", "connection_id")
    check_schedule("connection_schedule", "connection_id")
    check_schedule("assembly_schedule", "assembly_id")

    member_marks = {item.source_mark for item in package.members}
    part_ids = {item.part_id for item in package.parts}
    connection_ids = {item.connection_id for item in package.connections}
    for row in schedules.get("connection_schedule", ()):
        for member_mark in row.get("connects_members", ()):
            if member_mark not in member_marks:
                issues.append(_issue(
                    code="QA_BROKEN_MEMBER_REFERENCE", severity="CRITICAL",
                    category="CROSS_REFERENCE", affected=row.get("connection_id"),
                    statement=(
                        f"Connection {row.get('connection_id')!r} references "
                        f"unknown member {member_mark!r}."),
                    resolution="Restore the member identity or remove the reference.",
                    references=(str(row.get("drawing_number")),),
                    impact="BLOCKS_DRAWING_CONSISTENCY", engine="M12"))
    for part in package.parts:
        for connection_id in part.connection_ids:
            if connection_id not in connection_ids:
                issues.append(_issue(
                    code="QA_BROKEN_CONNECTION_REFERENCE", severity="CRITICAL",
                    category="CROSS_REFERENCE", affected=part.part_id,
                    statement=(
                        f"Part {part.part_id!r} references unknown connection "
                        f"{connection_id!r}."),
                    resolution="Restore the connection or remove the reference.",
                    references=(part.citation,),
                    impact="BLOCKS_DRAWING_CONSISTENCY", engine="M12"))
    for row in schedules.get("member_schedule", ()):
        if not row.get("citations"):
            issues.append(_issue(
                code="QA_SCHEDULE_SOURCE_MISSING", severity="BLOCKING",
                category="SCHEDULE", affected=row.get("member_id"),
                statement="Member schedule row has no source citation.",
                resolution="Provide the source citation.",
                references=(), impact="BLOCKS_TRACEABILITY", engine="M12"))
    return tuple(issues)


# ======================================================================================
# BOM
# ======================================================================================
def _weld_fields(weld: Any) -> tuple[Any, Any, Any]:
    """Split a printed weld requirement into type, size and extent.

    This is a display projection only: it does not create a weld where the detail printed
    none, and it preserves the original requirement in the part record.
    """
    if not isinstance(weld, Mapping):
        return None, None, None
    requirement = str(
        weld.get("requirement") or weld.get("verbatim") or "").strip()
    if not requirement:
        return None, None, None
    upper = requirement.upper()
    weld_type = (
        "plug weld" if "PLUG WELD" in upper else
        "fillet weld all round" if "FWAR" in upper else
        "fillet weld" if "FILLET" in upper else
        "weld")
    match = re.search(r"(\d+(?:\.\d+)?)\s*MM", upper)
    size = f"{match.group(1)}mm" if match else None
    if size is None:
        match = re.search(r"\bD(\d+)\b", upper)
        if match:
            size = f"{match.group(1)}mm"
    extent = (
        "all round" if "ALL ROUND" in upper or "FWAR" in upper else
        "along flange" if "ALONG" in upper else
        "to PFC" if "TO PFC" in upper else None)
    return weld_type, size, extent


_STATUS_TO_CLASSIFICATION = {
    "A_PRINTED_FACT": "FACT",
    "B_DERIVED": "DERIVED",
    "C_GRAPHICAL_OBSERVATION": "GRAPHICAL_OBSERVATION",
    "D_AMBIGUOUS_OBSERVATION": "AMBIGUOUS",
    "E_NOT_ESTABLISHED": "NOT_ESTABLISHED",
    "F_NOT_ADEQUATELY_EXAMINED": "NOT_ESTABLISHED",
}

#: Only an explicitly printed fastener type is carried.  A generic connection-level
#: bolt note is not a type, and an M-designation is never converted into a diameter.
_BOLT_TYPE_TERMS = (
    ("COACH SCREW", "coach screw"),
    ("ANCHOR BOLT", "anchor bolt"),
    ("CHEMSET", "chemset"),
    ("THREADED ROD", "threaded rod"),
)


def _bolt_evidence_text(part: PackagePart) -> str:
    record = part.record
    if record is None:
        return ""
    pieces: list[str] = []
    for field in ("bolt_quantity", "bolt_size", "bolt_grade"):
        evidence = getattr(record, field, None)
        if evidence is None:
            continue
        pieces.append(getattr(evidence, "note", None) or "")
        source = getattr(evidence, "source", None)
        if source is not None:
            pieces.append(getattr(source, "interpretation", None) or "")
    return " ".join(piece for piece in pieces if piece).upper()


def _bolt_type(part: PackagePart) -> str | None:
    text = _bolt_evidence_text(part)
    for term, label in _BOLT_TYPE_TERMS:
        if term in text:
            return label
    return None


def _bolt_diameter_mm(part: PackagePart) -> float | None:
    text = _bolt_evidence_text(part)
    match = re.search(
        r"(?:DIA(?:METER)?\s*(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)\s*MM\s*DIA)",
        text)
    if match is None:
        return None
    return float(match.group(1) or match.group(2))


def _part_field_evidence(part: PackagePart) -> dict[str, Any]:
    """Per-field value, classification and source for a part BOM row.

    Admitted values are projected from the component record.  Printed readings that
    were deliberately not admitted (for example a partial outline) are carried with
    ``admitted = False`` so they remain visible without standing in for a fact.
    """
    record = part.record
    result: dict[str, Any] = {}
    if record is not None:
        for field in (
                "outline_length_mm", "outline_width_mm", "outline_thickness_mm",
                "hole_count", "hole_diameter_mm", "hole_centres_mm",
                "bolt_quantity", "bolt_size", "bolt_grade",
                "material_grade", "quantity"):
            evidence = getattr(record, field, None)
            if evidence is None or not getattr(evidence, "stated", False):
                continue
            status = part.field_evidence_status.get(field)
            result[field] = {
                "value": evidence.value,
                "classification": evidence.classification,
                "status": status,
                "evidence_classification": _STATUS_TO_CLASSIFICATION.get(status),
                "admitted": True,
                "source": (
                    evidence.source.as_dict()
                    if getattr(evidence, "source", None) is not None else None),
                "note": getattr(evidence, "note", None),
            }
        if record.weld_evidence is not None:
            status = part.field_evidence_status.get("weld_evidence")
            result["weld_evidence"] = {
                "value": record.weld_evidence.requirement,
                "classification": "EXPLICITLY_SUPPORTED",
                "status": status,
                "evidence_classification": _STATUS_TO_CLASSIFICATION.get(status),
                "admitted": True,
                "weld_status": record.weld_evidence.status,
                "source": (
                    record.weld_evidence.source.as_dict()
                    if record.weld_evidence.source is not None else None),
            }
    for field, observation in part.unadmitted_evidence.items():
        if field in result and result[field].get("admitted"):
            continue
        result[field] = {
            "value": observation.get("value"),
            "classification": observation.get("classification"),
            "status": observation.get("status"),
            "evidence_classification": observation.get(
                "evidence_classification"),
            "admitted": False,
            "source": observation.get("source"),
            "note": observation.get("statement"),
            "blockers": list(observation.get("blockers") or ()),
        }
    # M31 — a reviewed conflict is exposed as CONFLICTED while the recorded capture is
    # retained under the raw_capture_* keys.  No admitted value is replaced.
    for field in getattr(part, "conflicted_fields", ()) or ():
        entry = dict(result.get(field) or {})
        value = getattr(part, field, None)
        if value is None:
            value = entry.get("value")
        raw_classification = entry.get("classification") or (
            FACT if value is not None else None)
        raw_status = entry.get("status")
        entry.update({
            "value": value,
            "classification": CONFLICTED,
            "evidence_classification": CONFLICTED,
            "status": getattr(part, "field_status", {}).get(field, CONFLICTED),
            "admitted": False,
            "conflict_id": getattr(part, "conflict_ids", {}).get(field),
            "note": getattr(part, "conflict_statements", {}).get(field),
            "raw_capture_classification": raw_classification,
            "raw_capture_status": raw_status,
        })
        result[field] = entry
    return result


def _member_spatial_value(member: Any, field: str) -> Any:
    """Read a spatial observation without promoting it into an admitted field."""
    spatial = getattr(member, "spatial_evidence", None) or {}
    cell = spatial.get(field)
    if isinstance(cell, Mapping) and "value" in cell:
        return cell["value"]
    evidence = getattr(member, "member_field_evidence", None) or {}
    entry = evidence.get(field)
    if isinstance(entry, Mapping):
        return entry.get("value")
    return None


def build_bom(
    package: DesignFabricationPackage,
    node_relationships: Mapping[str, Sequence[str]] | None = None,
    completeness: Mapping[str, Any] | None = None,
) -> tuple[BOMRow, ...]:
    rows: list[BOMRow] = []
    relationship_ids = node_relationships or {}
    completeness = completeness or {}
    member_completeness = completeness.get("members") or {}
    part_completeness = completeness.get("parts") or {}
    connection_ids_by_member: dict[str, list[str]] = {}
    for connection in package.connections:
        for mark in connection.connects_members:
            connection_ids_by_member.setdefault(mark, []).append(
                connection.connection_id)
    for member in package.members:
        field_values = member.field_classifications
        required = (
            member.section, member.length_mm, member.quantity, member.grade)
        complete = all(value is not None for value in required)
        derived = (
            field_values.get("length") == "DERIVED"
            or field_values.get("quantity") == "DERIVED")
        if complete and member.evidence_status == "ADMITTED_DESIGN_EVIDENCE":
            status = BOM_DERIVED if derived else BOM_ESTABLISHED
        else:
            status = BOM_UNRESOLVED
        reasons = tuple(
            label for label, value in (
                ("section missing", member.section),
                ("length missing", member.length_mm),
                ("quantity missing", member.quantity),
                ("grade missing", member.grade))
            if value is None)
        occurrence = member.occurrence_evidence or {}
        spatial = member.spatial_evidence or {}
        rows.append(BOMRow(
            bom_id=_bom_id("MEMBER", member.member_id),
            status=status,
            steel_spec_id=member.member_id,
            source_mark=member.source_mark,
            description=f"MEMBER {member.source_mark}",
            section=member.section,
            section_family=member.section_family,
            section_profile=(
                dict(member.section_profile)
                if member.section_profile is not None else None),
            section_profile_status=member.section_profile_status,
            section_profile_complete=member.section_profile_complete,
            section_catalogue_reference=member.section_catalogue_reference,
            grade=member.grade,
            material_standard=(
                dict(member.material_standard)
                if member.material_standard is not None else None),
            material_grade=None,
            length_mm=member.length_mm,
            width_mm=None,
            thickness_mm=None,
            quantity=member.quantity,
            occurrence_candidate_count=occurrence.get(
                "candidate_physical_occurrences"),
            occurrence_confirmed_count=occurrence.get(
                "confirmed_physical_occurrences"),
            quantity_evidence_status=occurrence.get("quantity_status"),
            grid_observation=_member_spatial_value(
                member, "grid"),
            level_observation=_member_spatial_value(
                member, "level"),
            graphical_direction=_member_spatial_value(
                member, "orientation"),
            plan_location=_member_spatial_value(
                member, "plan_location"),
            member_relationships=[
                dict(item) for item in member.member_relationships],
            design_grouping=[
                dict(item) for item in member.design_grouping],
            connection_ids=list(
                connection_ids_by_member.get(member.source_mark, ())),
            relationship_ids=list(
                relationship_ids.get(member.member_id, ())),
            completeness_status=(
                (member_completeness.get(member.member_id) or {}).get(
                    "completeness_status")),
            recovered_field_count=(
                (member_completeness.get(member.member_id) or {}).get(
                    "recovered_field_count")),
            remaining_field_count=(
                (member_completeness.get(member.member_id) or {}).get(
                    "remaining_field_count")),
            unresolved_member_fields=list(member.unresolved_member_fields),
            drawing_eligibility=(
                dict(member.drawing_eligibility)
                if member.drawing_eligibility else None),
            unit="each",
            source_citation=member.citations[0] if member.citations else None,
            field_evidence={
                key: dict(value)
                for key, value in member.member_field_evidence.items()},
            reasons=reasons,
        ))
    for part in package.parts:
        status = BOM_ESTABLISHED if part.gate_d.get("allowed") else BOM_UNRESOLVED
        reasons = tuple(
            f"missing {field}" for field in part.missing_fields
        ) + tuple(
            f"conflicted {field}"
            for field in getattr(part, "conflicted_fields", ()) or ())
        weld_type, weld_size, weld_extent = _weld_fields(part.weld_evidence)
        part_status = dict(getattr(part, "field_status", {}) or {})
        bolt_grade_status = part_status.get(
            "bolt_grade",
            FACT if part.bolt_grade is not None else NOT_ESTABLISHED)
        rows.append(BOMRow(
            bom_id=_bom_id("PART", part.part_id),
            status=status,
            steel_spec_id=part.part_id,
            source_mark=part.source_component_id,
            description=f"{part.component_role} {part.source_component_id}",
            section=None,
            grade=str(part.material_grade) if part.material_grade else None,
            length_mm=part.outline_length_mm,
            width_mm=part.outline_width_mm,
            thickness_mm=part.outline_thickness_mm,
            quantity=part.quantity,
            unit="each",
            bolt_type=_bolt_type(part),
            bolt_quantity=part.bolt_quantity,
            bolt_size=part.bolt_size,
            bolt_diameter_mm=_bolt_diameter_mm(part),
            bolt_grade=part.bolt_grade,
            bolt_grade_status=bolt_grade_status,
            bolt_grade_admitted=bolt_grade_status in (FACT, "DERIVED"),
            conflicted_fields=list(
                getattr(part, "conflicted_fields", ()) or ()),
            hole_count=part.hole_count,
            hole_diameter_mm=part.hole_diameter_mm,
            hole_centres_mm=part.hole_centres_mm,
            slot_geometry=None,
            weld_type=weld_type,
            weld_size=weld_size,
            weld_extent=weld_extent,
            material_grade=part.material_grade,
            approval_status=part.approval_status,
            connection_ids=list(part.connection_ids),
            relationship_ids=list(relationship_ids.get(part.part_id, ())),
            completeness_status=(
                (part_completeness.get(part.part_id) or {}).get(
                    "completeness_status")),
            recovered_field_count=(
                (part_completeness.get(part.part_id) or {}).get(
                    "recovered_field_count")),
            remaining_field_count=(
                (part_completeness.get(part.part_id) or {}).get(
                    "remaining_field_count")),
            source_citation=part.citation,
            field_evidence=_part_field_evidence(part),
            reasons=reasons,
        ))
    for candidate in package.part_candidates:
        rows.append(BOMRow(
            bom_id=_bom_id("CANDIDATE", candidate.candidate_id),
            status=BOM_CANDIDATE,
            steel_spec_id=candidate.candidate_id,
            source_mark=candidate.subject,
            description=f"CANDIDATE {candidate.subject}",
            section=None,
            grade=None,
            length_mm=None,
            quantity=None,
            unit="each",
            source_citation=candidate.citation,
            reasons=candidate.missing_fields,
        ))
    for excluded in package.excluded_members:
        rows.append(BOMRow(
            bom_id=_bom_id("EXCLUDED", str(excluded.get("source_mark"))),
            status=BOM_EXCLUDED,
            steel_spec_id=str(excluded.get("source_mark")),
            source_mark=excluded.get("source_mark"),
            description=f"EXCLUDED {excluded.get('source_mark')}",
            section=None, grade=None, length_mm=None, quantity=None,
            unit=None, source_citation=None,
            reasons=(str(excluded.get("reason")),),
        ))
    return tuple(rows)


def _bom_id(kind: str, identity: str) -> str:
    digest = hashlib.sha256(
        f"{kind}|{identity}".encode("utf-8")).hexdigest()[:10].upper()
    return f"SS-BOM-{kind[:1]}-{digest}"


def build_bom_qa(bom: Sequence[BOMRow]) -> tuple[ProjectQAIssue, ...]:
    issues: list[ProjectQAIssue] = []
    for row in bom:
        if row.status in (BOM_UNRESOLVED, BOM_CANDIDATE):
            issues.append(_issue(
                code="QA_BOM_ITEM_NOT_ESTABLISHED", severity="BLOCKING",
                category="BOM", affected=row.steel_spec_id,
                statement=(
                    f"{row.bom_id} ({row.description}) is {row.status}; it has no "
                    "confirmed physical quantity."),
                resolution=(
                    "Provide the missing design evidence before treating it as a "
                    "confirmed fabrication item."),
                references=(
                    (row.source_citation,) if row.source_citation else ()),
                impact="BLOCKS_FABRICATION_READINESS", engine="M12"))
        if row.status in (BOM_ESTABLISHED, BOM_DERIVED) and row.quantity is None:
            issues.append(_issue(
                code="QA_BOM_QUANTITY_MISSING", severity="CRITICAL",
                category="BOM", affected=row.steel_spec_id,
                statement=f"{row.bom_id} is established but has no quantity.",
                resolution="Provide the physical quantity.",
                references=((row.source_citation,) if row.source_citation else ()),
                impact="BLOCKS_FABRICATION_READINESS", engine="M12"))
    return tuple(issues)


# ======================================================================================
# Unified QA
# ======================================================================================
def _issue(
    *, code: str, severity: str, category: str, affected: str | None,
    statement: str, resolution: str, references: Sequence[Any],
    impact: str, engine: str, classification: str = "UNRESOLVED",
) -> ProjectQAIssue:
    clean_refs = tuple(sorted({
        str(item) for item in references if item}))
    digest = hashlib.sha256(
        f"{engine}|{code}|{affected}|{statement}|{clean_refs}".encode("utf-8")
    ).hexdigest()[:12].upper()
    return ProjectQAIssue(
        issue_id=f"SS-QA-{digest}",
        code=code, severity=severity, category=category,
        affected_object=affected, statement=statement,
        required_resolution=resolution, evidence_references=clean_refs,
        impact=impact, source_engine=engine, classification=classification)


def build_field_conflict_qa(
    package: DesignFabricationPackage,
    conflicts: Sequence[Any],
) -> tuple[ProjectQAIssue, ...]:
    """M31 — one fail-closed QA record per reviewed field conflict."""
    issues: list[ProjectQAIssue] = []
    for conflict in conflicts:
        issues.append(_issue(
            code="CONFLICTED_FIELD_NOT_RESOLVED",
            severity="CRITICAL",
            category="EVIDENCE_CONFLICT",
            affected=conflict.entity_id,
            statement=(
                f"{conflict.entity_id}.{conflict.field} is CONFLICTED. Recorded value "
                f"{conflict.recorded_value!r} is retained as historical capture but is "
                f"not admitted as a decided value. {conflict.original_design_evidence}"),
            resolution=conflict.required_resolution,
            references=conflict.citations,
            impact="BLOCKS_FABRICATION_READINESS",
            engine="M31",
            classification="CONFLICTED"))
    return tuple(issues)


def _impact_for_severity(severity: str) -> str:
    return (
        "BLOCKS_FABRICATION_READINESS"
        if severity in ("CRITICAL", "BLOCKING")
        else "INFORMATIONAL")


def aggregate_project_qa(
    package: DesignFabricationPackage,
    reconstruction: GeometryRecoveryResult,
    spatial: ProjectSpatialModel,
    relationships: RelationshipAndAssemblyResult,
    drawing_result: DrawingProductionResult,
    schedule_qa: Sequence[ProjectQAIssue],
    bom_qa: Sequence[ProjectQAIssue],
) -> tuple[ProjectQAIssue, ...]:
    issues: list[ProjectQAIssue] = []
    for item in package.unresolved:
        issues.append(_issue(
            code=item.code, severity=item.severity, category=item.category,
            affected=item.subject,
            statement=item.statement,
            resolution=item.required_action,
            references=item.sources,
            impact=_impact_for_severity(item.severity),
            engine="M8", classification=item.classification))
    for item in (
            *reconstruction.qa, *spatial.qa, *relationships.qa):
        issues.append(_issue(
            code=item.code, severity=item.severity, category="MEMBER_GEOMETRY",
            affected=item.member_id, statement=item.statement,
            resolution=item.required_action,
            references=((item.source_citation,) if item.source_citation else ()),
            impact=_impact_for_severity(item.severity),
            engine="M11", classification=item.classification))
    for item in drawing_result.qa:
        issues.append(_issue(
            code=item.code, severity=item.severity, category="DRAWING",
            affected=item.subject_id or item.drawing_id,
            statement=item.statement, resolution=item.required_action,
            references=(
                (item.source_citation,) if item.source_citation else ()),
            impact=_impact_for_severity(item.severity),
            engine="M9/M10", classification=item.classification))
    issues.extend(schedule_qa)
    issues.extend(bom_qa)
    # Deterministic order, all records retained.
    return tuple(sorted(issues, key=lambda item: (
        item.severity, item.code, item.affected_object or "", item.issue_id)))


def _unresolved_engineering(issues: Sequence[ProjectQAIssue]) -> tuple[ProjectQAIssue, ...]:
    markers = (
        "APPROVAL", "APPLICABILITY", "DECISION", "CONFLICT", "REVISION",
        "UNRESOLVED", "MEMBERSHIP")
    return tuple(sorted(
        (item for item in issues
         if item.severity in ("CRITICAL", "BLOCKING")
         and any(marker in item.code.upper() for marker in markers)),
        key=lambda item: item.issue_id))


def build_connection_review_qa(
    package: DesignFabricationPackage,
    sheets: Sequence[Any],
) -> tuple[ProjectQAIssue, ...]:
    """M27 — informational record for the connection evidence review sheets."""
    if not sheets:
        return ()
    references = sorted({
        citation for item in sheets for citation in (item.citations or ())
        if citation})
    return (_issue(
        code="CONNECTION_REVIEW_SHEETS_GENERATED",
        severity="INFORMATIONAL",
        category="DRAWING",
        affected="CONNECTION_REVIEW",
        statement=(
            f"{len(sheets)} connection evidence review sheet(s) generated, one per "
            "admitted connection. Each sheet carries NOT FOR FABRICATION — ENGINEERING "
            "INFORMATION INCOMPLETE and lists its unresolved fields."),
        resolution=(
            "Use the sheets for evidence review only. They do not change connection "
            "fabrication eligibility or engineering approval."),
        references=tuple(references),
        impact="INFORMATIONAL",
        engine="M27",
        classification="FACT"),)


def build_assembly_review_qa(
    package: DesignFabricationPackage,
    sheets: Sequence[Any],
) -> tuple[ProjectQAIssue, ...]:
    """M28 — informational record for the assembly-candidate review sheets."""
    if not sheets:
        return ()
    references = sorted({
        citation for item in sheets for citation in (item.citations or ())
        if citation})
    return (_issue(
        code="ASSEMBLY_REVIEW_SHEETS_GENERATED",
        severity="INFORMATIONAL",
        category="DRAWING",
        affected="ASSEMBLY_CANDIDATE_REVIEW",
        statement=(
            f"{len(sheets)} assembly-candidate evidence review sheet(s) generated, one "
            "per supported design grouping. Each sheet states ASSEMBLY CANDIDATE — NOT A "
            "CONFIRMED FABRICATION ASSEMBLY and carries NOT FOR FABRICATION — ENGINEERING "
            "INFORMATION INCOMPLETE."),
        resolution=(
            "Use the sheets for assembly evidence review only. They do not confirm a "
            "fabrication assembly, member placement, orientation, length or quantity, and "
            "they do not change fabrication eligibility or engineering approval."),
        references=tuple(references),
        impact="INFORMATIONAL",
        engine="M28",
        classification="FACT"),)


def build_part_review_qa(
    package: DesignFabricationPackage,
    sheets: Sequence[Any],
) -> tuple[ProjectQAIssue, ...]:
    """M26 — informational record for the part evidence review sheets."""
    if not sheets:
        return ()
    references = sorted({
        citation for item in sheets for citation in (item.citations or ())
        if citation})
    return (_issue(
        code="PART_REVIEW_SHEETS_GENERATED",
        severity="INFORMATIONAL",
        category="DRAWING",
        affected="PART_REVIEW",
        statement=(
            f"{len(sheets)} part evidence review sheet(s) generated, one per admitted "
            "part. Each sheet carries NOT FOR FABRICATION — ENGINEERING INFORMATION "
            "INCOMPLETE and lists its unresolved fields."),
        resolution=(
            "Use the sheets for evidence review only. They do not change part "
            "fabrication eligibility or engineering approval."),
        references=tuple(references),
        impact="INFORMATIONAL",
        engine="M26",
        classification="FACT"),)


def build_member_review_qa(
    package: DesignFabricationPackage,
    sheets: Sequence[Any],
) -> tuple[ProjectQAIssue, ...]:
    """M25 — informational record for the member evidence review sheets."""
    if not sheets:
        return ()
    references = sorted({
        citation for item in sheets for citation in (item.citations or ())
        if citation})
    return (_issue(
        code="MEMBER_REVIEW_SHEETS_GENERATED",
        severity="INFORMATIONAL",
        category="DRAWING",
        affected="MEMBER_REVIEW",
        statement=(
            f"{len(sheets)} member evidence review sheet(s) generated, one per steel "
            "candidate member. Each sheet carries NOT FOR FABRICATION — ENGINEERING "
            "INFORMATION INCOMPLETE and lists its unresolved fields."),
        resolution=(
            "Use the sheets for evidence review only. They do not change member "
            "fabrication eligibility or engineering approval."),
        references=tuple(references),
        impact="INFORMATIONAL",
        engine="M25",
        classification="FACT"),)


def build_decision_qa(
    package: DesignFabricationPackage,
    evidence: Mapping[str, Any],
) -> tuple[ProjectQAIssue, ...]:
    """M23 — resolved, reclassified and remaining engineering-decision fields."""
    resolved = evidence.get("resolved_fields") or []
    reclassified = evidence.get("reclassified_to_c_fields") or []
    remaining = evidence.get("remaining_engineering_decisions") or []
    resolved_labels = ", ".join(
        f"{item.get('entity_id')}.{item.get('field')}"
        for item in resolved if isinstance(item, Mapping))
    sources = sorted({
        str(item.get("source"))
        for item in resolved if isinstance(item, Mapping) and item.get("source")})
    field_counts = Counter(
        str(item.get("field")) for item in remaining
        if isinstance(item, Mapping))
    issues = [
        _issue(
            code="DECISION_FIELD_RESOLVED",
            severity="INFORMATIONAL",
            category="COMPLETENESS",
            affected="M23",
            statement=(
                f"M23 resolved {len(resolved)} engineering-decision field(s) through "
                f"admitted component evidence: {resolved_labels or 'none'}."),
            resolution=(
                "Retain the derivation, source and no-promotion note in the "
                "decision-boundary register."),
            references=tuple(sources),
            impact="INFORMATIONAL",
            engine="M23",
            classification="DERIVED"),
        _issue(
            code="DECISION_FIELD_RECLASSIFIED",
            severity="INFORMATIONAL",
            category="COMPLETENESS",
            affected="M23",
            statement=(
                f"M23 reclassified {len(reclassified)} D field(s) as missing-source "
                "evidence rather than engineering decisions."),
            resolution=(
                "Retain the unresolved value and its source-search limitation; do not "
                "ask an engineer to decide a fact that is simply absent."),
            references=(),
            impact="INFORMATIONAL",
            engine="M23",
            classification="NOT_ESTABLISHED"),
    ]
    issues.append(_issue(
        code="ENGINEERING_DECISION_REQUIRED",
        severity="BLOCKING",
        category="ENGINEERING_DECISION",
        affected="M23",
        statement=(
            f"{len(remaining)} genuine engineering-decision field(s) remain: "
            f"{json.dumps(dict(sorted(field_counts.items())), sort_keys=True)}. "
            "These require engineering authority, not further automatic inference."),
        resolution=(
            "Obtain explicit engineering decisions for member grid/level/orientation "
            "assignment, connection applicability, bolt conflicts, assembly "
            "confirmation and approval."),
        references=(),
        impact="BLOCKS_FABRICATION_READINESS",
        engine="M23",
        classification="ENGINEERING_APPROVAL_REQUIRED"))
    return tuple(issues)


def build_completeness_qa(
    package: DesignFabricationPackage,
    evidence: Mapping[str, Any],
) -> tuple[ProjectQAIssue, ...]:
    """M22 — one recovered-evidence record and one remaining-gap record."""
    summary = evidence.get("summary") or {}
    newly = evidence.get("newly_recovered_fields") or []
    remaining = evidence.get("remaining_fields") or []
    categories = evidence.get("category_counts") or {}
    recovered_labels = ", ".join(
        f"{item.get('entity_id')}.{item.get('field')}"
        for item in newly[:16] if isinstance(item, Mapping))
    if len(newly) > 16:
        recovered_labels += f", … ({len(newly)} total)"
    sources = sorted({
        str(item.get("source"))
        for item in newly if isinstance(item, Mapping) and item.get("source")})
    issues = [_issue(
        code="EVIDENCE_CLOSURE_RECOVERED",
        severity="INFORMATIONAL",
        category="COMPLETENESS",
        affected="M22",
        statement=(
            f"Evidence closure recovered {len(newly)} field(s) from admitted design "
            f"evidence: {recovered_labels or 'none'}."),
        resolution=(
            "Retain the source and derivation method in the evidence-closure "
            "register; do not promote any other field."),
        references=tuple(sources),
        impact="INFORMATIONAL",
        engine="M22",
        classification="FACT")]
    issues.append(_issue(
        code="EVIDENCE_CLOSURE_UNRESOLVED",
        severity="BLOCKING",
        category="COMPLETENESS",
        affected="M22",
        statement=(
            f"{len(remaining)} whole-project field(s) remain unresolved. "
            f"Categories: {json.dumps(categories, sort_keys=True)}. "
            "Member lengths, quantities, grades, positions, orientations, hole "
            "geometry, assembly confirmation and engineering approval remain open "
            "where the admitted design evidence does not state them."),
        resolution=(
            "Provide explicit printed dimensions, quantities, material grades, "
            "member-to-grid assignments, hole geometry and engineering approval. "
            "Do not fill an unresolved field with zero, a default or an inferred "
            "value."),
        references=(),
        impact="BLOCKS_FABRICATION_READINESS",
        engine="M22",
        classification="UNRESOLVED"))
    return tuple(issues)


def build_structural_relationship_qa(
    package: DesignFabricationPackage,
    evidence: Mapping[str, Any],
) -> tuple[ProjectQAIssue, ...]:
    """M21 — unresolved structural relationships and assembly candidates."""
    issues: list[ProjectQAIssue] = []
    for relationship in evidence.get("unresolved_relationships") or ():
        if not isinstance(relationship, Mapping):
            continue
        relationship_id = str(relationship.get("relationship_id") or "")
        issues.append(_issue(
            code="STRUCTURAL_RELATIONSHIP_UNRESOLVED",
            severity="BLOCKING",
            category="STRUCTURAL_RELATIONSHIP",
            affected=relationship_id or None,
            statement=(
                f"{relationship_id} ({relationship.get('relationship_type')}) is "
                f"{relationship.get('classification')}; "
                f"{relationship.get('statement') or 'relationship evidence is unresolved.'}"),
            resolution=(
                "Provide the printed member/connection association and governing "
                "revision. Do not infer membership from drawing proximity."),
            references=(relationship.get("source_citation"),),
            impact="BLOCKS_FABRICATION_READINESS",
            engine="M21",
            classification=str(relationship.get("classification") or "UNRESOLVED")))
    for candidate in evidence.get("assembly_candidates") or ():
        if not isinstance(candidate, Mapping):
            continue
        candidate_id = str(candidate.get("candidate_id") or "")
        issues.append(_issue(
            code="ASSEMBLY_CANDIDATE_UNRESOLVED",
            severity="BLOCKING",
            category="ASSEMBLY",
            affected=candidate_id or None,
            statement=(
                f"{candidate_id} groups {', '.join(candidate.get('member_ids') or ())}; "
                f"membership is {candidate.get('membership_classification')}; "
                f"geometry is {candidate.get('geometry_status')}; blockers: "
                f"{'; '.join(candidate.get('blockers') or ()) or 'see assembly register'}."),
            resolution=(
                "Provide explicit member lengths, quantities, positions, orientations and "
                "engineering approval before a fabrication assembly is established."),
            references=(candidate.get("source_citation"),),
            impact="BLOCKS_FABRICATION_READINESS",
            engine="M21",
            classification="UNRESOLVED"))
    return tuple(issues)


def build_connection_evidence_qa(
    package: DesignFabricationPackage,
    connection_evidence: Mapping[str, Mapping[str, Any]],
) -> tuple[ProjectQAIssue, ...]:
    """M20 — one consolidated unresolved record per connection.

    The record names the association state, applicability and unresolved fields. Its
    code contains ``UNRESOLVED`` so it is carried into the unresolved-engineering
    register. A missing weld call-out is never reported as NO_WELD.
    """
    issues: list[ProjectQAIssue] = []
    for connection in package.connections:
        evidence = connection_evidence.get(connection.connection_id) or {}
        unresolved = tuple(
            str(item) for item in evidence.get("unresolved_fields") or ())
        if not unresolved:
            continue
        association = evidence.get("member_association_evidence") or {}
        statement = (
            f"{connection.connection_id} ({connection.detail_reference or 'NO DETAIL'}): "
            f"type {connection.connection_type or 'NOT ESTABLISHED'}; "
            f"member association "
            f"{association.get('status') or 'NOT_ESTABLISHED'}; "
            f"applicability {connection.assembly_applicability}; unresolved fields: "
            f"{', '.join(unresolved)}.")
        issues.append(_issue(
            code="CONNECTION_EVIDENCE_UNRESOLVED",
            severity="BLOCKING",
            category="CONNECTION",
            affected=connection.connection_id,
            statement=statement,
            resolution=(
                "Provide the printed detail applicability, complete plate outline, "
                "bolt group, hole geometry, weld requirement or NO_WELD evidence, "
                "governing revision and engineering approval. Do not infer a member "
                "association from drawing proximity, a nearby detail number or a "
                "bolt designation."),
            references=(connection.citation,),
            impact="BLOCKS_FABRICATION_READINESS",
            engine="M20",
            classification="UNRESOLVED"))
    return tuple(issues)


def build_member_evidence_qa(
    package: DesignFabricationPackage,
    member_evidence: Mapping[str, Mapping[str, Any]],
) -> tuple[ProjectQAIssue, ...]:
    """M19 — one consolidated unresolved record per incomplete member.

    The record names the section/profile state and the unresolved member fields, and
    states explicitly that occurrence/spatial observations are not quantities, grid
    assignments or fabrication orientations. Its code contains ``UNRESOLVED`` so it is
    carried into the unresolved-engineering register.
    """
    issues: list[ProjectQAIssue] = []
    for member in package.members:
        evidence = member_evidence.get(member.source_mark) or {}
        unresolved = tuple(
            str(item) for item in evidence.get("unresolved_member_fields") or ())
        if not unresolved and member.part_drawing_status == OUTPUT_GENERATED:
            continue
        profile_status = str(
            evidence.get("section_profile_status") or "NOT EXAMINED")
        statement = (
            f"{member.member_id} ({member.source_mark}): section "
            f"{member.section or 'NOT ESTABLISHED'}; section profile "
            f"{profile_status}; unresolved member fields: "
            f"{', '.join(unresolved) or 'see member evidence register'}. "
            "Occurrence and spatial observations are not a physical quantity, a "
            "member-to-grid assignment or a fabrication orientation.")
        issues.append(_issue(
            code="MEMBER_EVIDENCE_UNRESOLVED",
            severity="BLOCKING",
            category="MEMBER_GEOMETRY",
            affected=member.source_mark,
            statement=statement,
            resolution=(
                "Provide explicit design member length, quantity, material grade, "
                "member-to-grid assignment, start/end coordinates and fabrication "
                "orientation. Do not derive them from plan scale, repeated labels or "
                "graphical direction."),
            references=member.citations,
            impact="BLOCKS_FABRICATION_READINESS",
            engine="M19",
            classification="UNRESOLVED"))
    return tuple(issues)


# ======================================================================================
# Readiness and source register
# ======================================================================================
def build_readiness(
    package: DesignFabricationPackage,
    drawing_result: DrawingProductionResult,
    register: Sequence[DrawingRegisterEntry],
    issues: Sequence[ProjectQAIssue],
) -> PackageReadiness:
    design_complete = bool(
        package.members
        and all(item.part_drawing_status == OUTPUT_GENERATED
                for item in package.members)
        and all(item.gate_d.get("allowed") for item in package.parts)
        and all(item.assembly_applicability == "ASSERTED_BY_MEMBER"
                for item in package.connections))
    duplicate_numbers = [
        item.drawing_number for item in register]
    duplicates = {
        value for value in duplicate_numbers
        if duplicate_numbers.count(value) > 1}
    broken = [
        item for item in issues
        if item.code in (
            "QA_BROKEN_MEMBER_REFERENCE", "QA_BROKEN_CONNECTION_REFERENCE",
            "QA_SCHEDULE_DRAWING_MISSING", "QA_DUPLICATE_DRAWING_IDENTITY")]
    drawing_consistency = not duplicates and not broken
    rendered = bool(drawing_result.artifacts)
    review_available = rendered and drawing_consistency
    blockers: list[str] = []
    if not design_complete:
        blockers.append(
            "member geometry, component Gate D and connection applicability are "
            "not complete")
    if any(item.code == "ENGINEERING_APPROVAL_ABSENT" for item in issues):
        blockers.append("structured engineering approval is absent")
    conflicted = [
        f"{part.part_id}.{field}"
        for part in package.parts
        for field in getattr(part, "conflicted_fields", ()) or ()]
    if conflicted:
        blockers.append(
            f"{len(conflicted)} conflicted field(s) remain: "
            + ", ".join(conflicted))
    if any(item.severity == "CRITICAL" for item in issues):
        blockers.append("critical project QA issues remain")
    if not drawing_consistency:
        blockers.append("drawing register/cross-reference consistency failed")
    return PackageReadiness(
        package_generated=True,
        design_evidence_complete=design_complete,
        drawing_consistency_passed=drawing_consistency,
        review_package_available=review_available,
        fabrication_ready=False,
        engineering_approved=False,
        independent_verification=False,
        release_authorized=False,
        status=(
            "REVIEW_PACKAGE_GENERATED_NOT_READY_FOR_FABRICATION"
            if review_available else
            "PACKAGE_GENERATED_NOT_REVIEWABLE"),
        statement=(
            "The package is generated for review. It is not fabrication-ready, "
            "engineering-approved, independently verified or release-authorized."),
        blockers=tuple(blockers),
    )


def build_source_register(package: DesignFabricationPackage) -> tuple[dict[str, Any], ...]:
    return tuple(
        item.as_mapping() for item in package.source_records)


# ======================================================================================
# Public orchestration
# ======================================================================================
def build_project_package(
    project_id: str,
    output_dir: str | Path,
    *,
    package_reference: str = "STEELSPEC-PROJECT",
    revision: str = "A",
    issue_date: datetime.date | None = None,
    repository: Any = None,
    registry: SourceRegistry | None = None,
    generation: Any = None,
    enrichment: DesignMemberScheduleEnrichment | None = None,
    location_evidence: MemberLocationEvidence | None = None,
    inventory: Any = None,
    geometry_observations: Sequence[Any] = (),
    recoveries: Sequence[Any] = (),
    connection_applicability: Mapping[str, Sequence[str]] | None = None,
    section_admissions: Mapping[str, Mapping[str, Any]] | None = None,
    member_evidence: Mapping[str, Mapping[str, Any]] | None = None,
    connection_evidence: Mapping[str, Mapping[str, Any]] | None = None,
    structural_relationship_evidence: Mapping[str, Any] | None = None,
    structural_relationships: Sequence[Mapping[str, Any]] = (),
    completeness_evidence: Mapping[str, Any] | None = None,
    decision_evidence: Mapping[str, Any] | None = None,
    member_review_sheets: bool = False,
    part_review_sheets: bool = False,
    connection_review_sheets: bool = False,
    assembly_review_sheets: bool = False,
    superseded_candidate_recovery_ids: Sequence[str] = (),
    project_weld_evidence: bool = False,
    placements: Sequence[PlacementEvidence] = (),
    field_conflicts: Sequence[Any] = (),
    overwrite: bool = False,
) -> ProjectPackageResult:
    """Build the complete reproducible project package from admitted design evidence."""
    if not (isinstance(project_id, str) and project_id.strip()):
        raise ValueError("project_id must be a non-empty str.")
    reg = registry if registry is not None else DEFAULT_SOURCE_REGISTRY
    if not isinstance(reg, SourceRegistry):
        raise TypeError("registry must be a SourceRegistry.")
    root = Path(output_dir)
    if root.exists() and not root.is_dir():
        raise NotADirectoryError(str(root))
    manifest_path = root / "package-manifest.json"
    if manifest_path.exists() and not overwrite:
        raise FileExistsError(
            f"{manifest_path} already exists; pass overwrite=True to replace it.")
    root.mkdir(parents=True, exist_ok=True)
    date = issue_date or datetime.date.today()

    package = build_design_fabrication_package(
        project_id,
        package_reference=package_reference,
        revision=revision,
        issue_date=date,
        repository=repository,
        registry=reg,
        generation=generation,
        enrichment=enrichment,
        location_evidence=location_evidence,
        inventory=inventory,
        geometry_observations=geometry_observations,
        recoveries=recoveries,
        connection_applicability=connection_applicability,
        section_admissions=section_admissions,
        member_evidence=member_evidence,
        connection_evidence=connection_evidence,
        superseded_candidate_recovery_ids=superseded_candidate_recovery_ids,
        project_weld_evidence=project_weld_evidence,
        field_conflicts=field_conflicts,
    )
    reconstruction = recover_member_geometry(package, registry=reg)
    spatial = build_project_spatial_model(
        reconstruction, geometry_observations=geometry_observations)
    relationships = reconstruct_relationships_and_assemblies(
        package, reconstruction,
        location_evidence=location_evidence, spatial_model=spatial)
    updated_package = apply_assembly_candidates(
        apply_member_reconstruction(package, reconstruction), relationships)

    reconstruction_dir = root / "reconstruction"
    reconstruction_manifest = write_reconstruction_report(
        reconstruction_dir, reconstruction, spatial, relationships)
    drawing_dir = root / "drawing-production"
    drawing_result = generate_drawing_package(
        updated_package, drawing_dir, issue_date=date, revision=revision,
        placements=placements, overwrite=overwrite)
    member_review_sheet_records = (
        build_member_review_sheets(
            updated_package, drawing_dir, issue_date=date, revision=revision)
        if member_review_sheets else ())
    part_review_sheet_records = (
        build_part_review_sheets(
            updated_package, drawing_dir, issue_date=date, revision=revision)
        if part_review_sheets else ())
    connection_review_sheet_records = (
        build_connection_review_sheets(
            updated_package, drawing_dir, issue_date=date, revision=revision,
            completeness=completeness_evidence or {},
            relationships=structural_relationships)
        if connection_review_sheets else ())
    assembly_candidates = list(
        (structural_relationship_evidence or {}).get("assembly_candidates") or ())
    assembly_review_sheet_records = (
        build_assembly_review_sheets(
            updated_package, drawing_dir, issue_date=date, revision=revision,
            assembly_candidates=assembly_candidates,
            structural_relationships=structural_relationships)
        if assembly_review_sheets else ())

    register = build_drawing_register(
        drawing_result, updated_package,
        node_relationships=(
            (structural_relationship_evidence or {}).get(
                "node_relationships") or {}))
    schedules = build_schedules(
        updated_package, register, completeness=completeness_evidence or {},
        member_review_sheets=member_review_sheet_records,
        part_review_sheets=part_review_sheet_records,
        connection_review_sheets=connection_review_sheet_records,
        assembly_review_sheets=assembly_review_sheet_records,
        assembly_candidates=assembly_candidates)
    schedule_qa = build_schedule_qa(updated_package, register, schedules)
    bom = build_bom(
        updated_package,
        node_relationships=(
            (structural_relationship_evidence or {}).get(
                "node_relationships") or {}),
        completeness=completeness_evidence or {})
    bom_qa = build_bom_qa(bom)
    qa = aggregate_project_qa(
        updated_package, reconstruction, spatial, relationships,
        drawing_result, schedule_qa, bom_qa)
    if member_evidence:
        qa = tuple(qa) + build_member_evidence_qa(
            updated_package, member_evidence)
    if connection_evidence:
        qa = tuple(qa) + build_connection_evidence_qa(
            updated_package, connection_evidence)
    if structural_relationship_evidence:
        qa = tuple(qa) + build_structural_relationship_qa(
            updated_package, structural_relationship_evidence)
    if completeness_evidence:
        qa = tuple(qa) + build_completeness_qa(
            updated_package, completeness_evidence)
    if decision_evidence:
        qa = tuple(qa) + build_decision_qa(
            updated_package, decision_evidence)
    qa = tuple(qa) + build_member_review_qa(
        updated_package, member_review_sheet_records)
    qa = tuple(qa) + build_part_review_qa(
        updated_package, part_review_sheet_records)
    qa = tuple(qa) + build_connection_review_qa(
        updated_package, connection_review_sheet_records)
    qa = tuple(qa) + build_assembly_review_qa(
        updated_package, assembly_review_sheet_records)
    if field_conflicts:
        qa = tuple(qa) + build_field_conflict_qa(
            updated_package, field_conflicts)
    readiness = build_readiness(
        updated_package, drawing_result, register, qa)
    source_register = build_source_register(updated_package)

    # Write schedules and registers.
    schedules_dir = root / "schedules"
    for name, rows in sorted(schedules.items()):
        _write_json(schedules_dir / f"{name}.json", list(rows))
        _write_csv(schedules_dir / f"{name}.csv", rows)
    registers_dir = root / "registers"
    _write_json(registers_dir / "drawing-register.json", {
        "schema": "steelspec-drawing-register-1",
        "package_id": updated_package.identity.package_id,
        "entries": [item.as_mapping() for item in register],
    })
    _write_csv(
        registers_dir / "drawing-register.csv",
        [item.as_mapping() for item in register])
    member_review_register_path = registers_dir / "member-review-register.json"
    if member_review_sheet_records:
        _write_json(member_review_register_path, {
            "schema": "steelspec-member-review-register-1",
            "package_id": updated_package.identity.package_id,
            "sheet_count": len(member_review_sheet_records),
            "statement": (
                "One A3 member evidence review sheet per steel candidate member. "
                "Every sheet is NOT FOR FABRICATION and does not change member "
                "fabrication eligibility."),
            "sheets": [
                dict(item.as_mapping(), package_path=(
                    f"drawing-production/{item.path}"),
                    not_for_fabrication=True)
                for item in member_review_sheet_records],
        })
    part_review_register_path = registers_dir / "part-review-register.json"
    if part_review_sheet_records:
        _write_json(part_review_register_path, {
            "schema": "steelspec-part-review-register-1",
            "package_id": updated_package.identity.package_id,
            "sheet_count": len(part_review_sheet_records),
            "statement": (
                "One A3 part evidence review sheet per admitted part. Every sheet is "
                "NOT FOR FABRICATION and does not change part fabrication eligibility."),
            "sheets": [
                dict(item.as_mapping(), package_path=(
                    f"drawing-production/{item.path}"),
                    not_for_fabrication=True)
                for item in part_review_sheet_records],
        })
    connection_review_register_path = (
        registers_dir / "connection-review-register.json")
    if connection_review_sheet_records:
        _write_json(connection_review_register_path, {
            "schema": "steelspec-connection-review-register-1",
            "package_id": updated_package.identity.package_id,
            "sheet_count": len(connection_review_sheet_records),
            "statement": (
                "One A3 connection evidence review sheet per admitted connection. "
                "Every sheet is NOT FOR FABRICATION and does not change connection "
                "fabrication eligibility."),
            "sheets": [
                dict(item.as_mapping(), package_path=(
                    f"drawing-production/{item.path}"),
                    not_for_fabrication=True)
                for item in connection_review_sheet_records],
        })
    assembly_review_register_path = (
        registers_dir / "assembly-review-register.json")
    if assembly_review_sheet_records:
        _write_json(assembly_review_register_path, {
            "schema": "steelspec-assembly-review-register-1",
            "package_id": updated_package.identity.package_id,
            "sheet_count": len(assembly_review_sheet_records),
            "confirmed_assembly_count": 0,
            "statement": (
                "One A3 assembly-candidate evidence review sheet per supported design "
                "grouping. Every sheet is an ASSEMBLY CANDIDATE — NOT A CONFIRMED "
                "FABRICATION ASSEMBLY and does not change fabrication eligibility or "
                "confirm member placement, orientation, length or quantity."),
            "sheets": [
                dict(item.as_mapping(), package_path=(
                    f"drawing-production/{item.path}"),
                    not_for_fabrication=True)
                for item in assembly_review_sheet_records],
        })
    _write_json(registers_dir / "project-qa-register.json", {
        "schema": "steelspec-project-qa-1",
        "package_id": updated_package.identity.package_id,
        "records": [item.as_mapping() for item in qa],
        "counts": {
            severity: sum(1 for item in qa if item.severity == severity)
            for severity in ("CRITICAL", "BLOCKING", "INFORMATIONAL")},
    })
    unresolved = _unresolved_engineering(qa)
    _write_json(registers_dir / "unresolved-engineering-register.json", {
        "schema": "steelspec-unresolved-engineering-1",
        "package_id": updated_package.identity.package_id,
        "records": [item.as_mapping() for item in unresolved],
        "count": len(unresolved),
    })
    _write_json(registers_dir / "source-revision-register.json", {
        "schema": "steelspec-source-revision-register-1",
        "package_id": updated_package.identity.package_id,
        "sources": [dict(item) for item in source_register],
    })
    field_status_payload = None
    field_conflict_payload = None
    if field_conflicts:
        field_status_payload = build_field_status_register(
            updated_package, field_conflicts, generated_on=date.isoformat())
        field_conflict_payload = build_field_conflict_register(
            updated_package.identity.package_id, field_conflicts,
            generated_on=date.isoformat())
        _write_json(
            registers_dir / "field-status-register.json",
            field_status_payload)
        _write_json(
            registers_dir / "field-conflict-register.json",
            field_conflict_payload)
    bom_dir = root / "bom"
    _write_json(bom_dir / "bill-of-materials.json", {
        "schema": "steelspec-project-bom-1",
        "package_id": updated_package.identity.package_id,
        "rows": [item.as_mapping() for item in bom],
        "counts": {
            status: sum(1 for item in bom if item.status == status)
            for status in BOM_STATUSES},
        "quantity_complete": bool([
            item for item in bom if item.status in (BOM_ESTABLISHED, BOM_DERIVED)])
        and all(item.quantity is not None for item in bom
                if item.status in (BOM_ESTABLISHED, BOM_DERIVED)),
        "statement": (
            "Missing quantities remain null; they are never converted to zero."),
    })
    _write_csv(bom_dir / "bill-of-materials.csv",
               [item.as_mapping() for item in bom])
    _write_json(root / "package-readiness.json", readiness.as_mapping())

    artifacts = _collect_artifacts(root, exclude={"package-manifest.json"})
    manifest = {
        "schema": PROJECT_PACKAGE_SCHEMA,
        "package_id": updated_package.identity.package_id,
        "project_id": updated_package.identity.project_id,
        "package_reference": updated_package.identity.package_reference,
        "revision": revision,
        "issue_date": date.isoformat(),
        "counts": {
            "steel_candidate_members": len(updated_package.members),
            "admitted_parts": len(updated_package.parts),
            "confirmed_bom_items": sum(
                1 for item in bom if item.status in (BOM_ESTABLISHED, BOM_DERIVED)),
            "candidate_bom_items": sum(
                1 for item in bom if item.status == BOM_CANDIDATE),
            "connections": len(updated_package.connections),
            "assemblies": len(updated_package.assemblies),
            "confirmed_fabrication_assemblies": len(updated_package.assemblies),
            "part_drawing_pdfs": drawing_result.rendered_part_count,
            "member_drawing_pdfs": drawing_result.rendered_member_count,
            "assembly_drawing_pdfs": drawing_result.rendered_assembly_count,
            "connection_drawing_pdfs": drawing_result.rendered_connection_count,
            "drawing_pdfs_total": len(drawing_result.artifacts),
            "drawing_register_entries": len(register),
            "blocked_drawing_entries": sum(
                1 for item in register if item.output_filename is None),
            "schedule_records": sum(len(rows) for rows in schedules.values()),
            "bom_rows": len(bom),
            "qa_issues": len(qa),
            "unresolved_engineering": len(unresolved),
        },
        "drawing_register": {
            "file": "registers/drawing-register.json",
            "sha256": _sha256_file(registers_dir / "drawing-register.json"),
            "by_category": {
                category: sum(1 for item in register if item.category == category)
                for category in (
                    DRAWING_CLASS_PART, DRAWING_CLASS_MEMBER,
                    DRAWING_CLASS_ASSEMBLY, DRAWING_CLASS_CONNECTION,
                    DRAWING_CLASS_PART_CANDIDATE)},
        },
        "schedules": {
            "files": sorted(
                [f"schedules/{name}.json" for name in schedules]
                + [f"schedules/{name}.csv" for name in schedules]),
            "record_counts": {
                name: len(rows) for name, rows in sorted(schedules.items())},
        },
        "bom": {
            "file": "bom/bill-of-materials.json",
            "sha256": _sha256_file(bom_dir / "bill-of-materials.json"),
            "counts": {
                status: sum(1 for item in bom if item.status == status)
                for status in BOM_STATUSES},
        },
        "qa": {
            "file": "registers/project-qa-register.json",
            "sha256": _sha256_file(registers_dir / "project-qa-register.json"),
            "counts": {
                severity: sum(1 for item in qa if item.severity == severity)
                for severity in ("CRITICAL", "BLOCKING", "INFORMATIONAL")},
        },
        "unresolved_engineering": {
            "file": "registers/unresolved-engineering-register.json",
            "sha256": _sha256_file(
                registers_dir / "unresolved-engineering-register.json"),
            "count": len(unresolved),
        },
        "source_register": {
            "file": "registers/source-revision-register.json",
            "sha256": _sha256_file(
                registers_dir / "source-revision-register.json"),
            "included": sum(1 for item in source_register if item["included"]),
            "excluded": sum(
                1 for item in source_register if not item["included"]),
        },
        "readiness": readiness.as_mapping(),
        "drawing_manifest_sha256": _sha256_file(
            drawing_dir / "drawing-manifest.json"),
        "reconstruction_manifest_sha256": _sha256_file(
            reconstruction_manifest),
        "artifacts": list(artifacts),
    }
    if member_review_sheet_records:
        manifest["counts"]["member_review_sheet_pdfs"] = (
            len(member_review_sheet_records))
        manifest["counts"]["member_review_register_entries"] = (
            len(member_review_sheet_records))
        manifest["member_review"] = {
            "register": "registers/member-review-register.json",
            "sha256": _sha256_file(member_review_register_path),
            "sheet_count": len(member_review_sheet_records),
            "statement": (
                "A3 member evidence review sheets. NOT FOR FABRICATION; not "
                "fabrication drawings; no engineering approval implied."),
        }
    if part_review_sheet_records:
        manifest["counts"]["part_review_sheet_pdfs"] = len(
            part_review_sheet_records)
        manifest["counts"]["part_review_register_entries"] = len(
            part_review_sheet_records)
        manifest["part_review"] = {
            "register": "registers/part-review-register.json",
            "sha256": _sha256_file(part_review_register_path),
            "sheet_count": len(part_review_sheet_records),
            "statement": (
                "A3 part evidence review sheets. NOT FOR FABRICATION; not "
                "fabrication drawings; no engineering approval implied."),
        }
    if connection_review_sheet_records:
        manifest["counts"]["connection_review_sheet_pdfs"] = len(
            connection_review_sheet_records)
        manifest["counts"]["connection_review_register_entries"] = len(
            connection_review_sheet_records)
        manifest["connection_review"] = {
            "register": "registers/connection-review-register.json",
            "sha256": _sha256_file(connection_review_register_path),
            "sheet_count": len(connection_review_sheet_records),
            "statement": (
                "A3 connection evidence review sheets. NOT FOR FABRICATION; not "
                "fabrication drawings; no engineering approval implied."),
        }
    if assembly_review_sheet_records:
        manifest["counts"]["assembly_review_sheet_pdfs"] = len(
            assembly_review_sheet_records)
        manifest["counts"]["assembly_review_register_entries"] = len(
            assembly_review_sheet_records)
        manifest["assembly_review"] = {
            "register": "registers/assembly-review-register.json",
            "sha256": _sha256_file(assembly_review_register_path),
            "sheet_count": len(assembly_review_sheet_records),
            "confirmed_assembly_count": 0,
            "statement": (
                "A3 assembly-candidate evidence review sheets. ASSEMBLY CANDIDATES — "
                "NOT CONFIRMED FABRICATION ASSEMBLIES; NOT FOR FABRICATION; not "
                "fabrication assembly drawings; no engineering approval implied."),
        }
    if field_conflicts and field_status_payload and field_conflict_payload:
        manifest["counts"]["conflicted_fields"] = field_conflict_payload["count"]
        manifest["counts"]["field_status_records"] = (
            field_status_payload["record_count"])
        manifest["m31_field_status"] = {
            "field_status_register": "registers/field-status-register.json",
            "field_status_register_sha256": _sha256_file(
                registers_dir / "field-status-register.json"),
            "field_conflict_register": "registers/field-conflict-register.json",
            "field_conflict_register_sha256": _sha256_file(
                registers_dir / "field-conflict-register.json"),
            "conflicted_fields": field_conflict_payload["count"],
            "field_status_records": field_status_payload["record_count"],
            "fabrication_ready": False,
            "engineering_approved": False,
            "independent_verification": False,
            "release_authorized": False,
            "statement": (
                "M31 field-level evidence status. A CONFLICTED field is exposed, not "
                "resolved; no replacement value is proposed and no release gate changed."),
        }
    _write_json(manifest_path, manifest)
    return ProjectPackageResult(
        package=updated_package,
        reconstruction=reconstruction,
        spatial=spatial,
        relationships=relationships,
        drawing_result=drawing_result,
        drawing_register=register,
        schedules=schedules,
        bom=bom,
        qa=qa,
        source_register=source_register,
        readiness=readiness,
        artifacts=artifacts,
        manifest=manifest,
        output_dir=str(root),
    )


def _collect_artifacts(
    root: Path, *, exclude: set[str] | None = None,
) -> tuple[dict[str, Any], ...]:
    excluded = exclude or set()
    rows: list[dict[str, Any]] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        relative = str(path.relative_to(root))
        if relative in excluded:
            continue
        rows.append({
            "path": relative,
            "sha256": _sha256_file(path),
            "byte_size": path.stat().st_size,
        })
    return tuple(rows)
