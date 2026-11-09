"""M7 — DESIGN-TO-FABRICATION PACKAGE ENGINE (DESIGN-SOURCE ONLY).

WHAT THIS IS
============
The first integrated, project-level package engine built on the M1-M6B1 evidence
foundation. It composes one unified fabrication model from admitted DESIGN evidence:

    M1 source registry            -> admitted design documents and source identity
    M1 member register            -> every design mark, including unresolved marks
    M2 assembly reconstruction    -> printed members, relationships and connections
    M4 component inventory        -> printed plate/cleat records and the existing A/B/C/D gates
    M5 member geometry evidence   -> field-level FACT/DERIVED/UNRESOLVED geometry
    M6B evidence reconciliation   -> recovered evidence retained beside its original (optional)

From that model it assigns INDEPENDENT SteelSpec identities, emits package structure,
fabrication schedules, a drawing plan, an unresolved-information register and package
completeness/consistency/readiness gates. Ready outputs are rendered through the EXISTING
drawing paths; blocked outputs stay blocked and say why.

IT DOES NOT
===========
  * read a PDF, a model, a database, Storage or any secret;
  * open or use ASSY, FAB, ISO, fabrication schedules or any completed fabrication package;
  * accept A006 or any fabricator-assigned mark as generation input;
  * invent a dimension, quantity, grade, hole, weld, connection geometry or approval;
  * overwrite an admitted value with recovered, inferred or caller-supplied evidence;
  * claim engineering approval, independent verification or fabrication readiness.

PARTIAL GENERATION
==================
A missing member length, grade, hole pattern or assembly placement does NOT stop the
project. The package is built, every resolvable schedule line and review drawing is
emitted, and every unresolved item is recorded against the object it blocks. The package
status is always a DESIGN/PARTIAL status and `fabrication_ready` is always False.
"""
from __future__ import annotations

import csv
import dataclasses
import datetime
import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import reportlab.rl_config as _rl_config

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
    GENERATION_AUTHORITY_DESIGN_SOURCE,
    SOURCE_ROLE_DESIGN_ARCHITECTURAL,
    SOURCE_ROLE_DESIGN_STRUCTURAL,
    SourceRegistry,
)
from app.cad_engine.a006_steel_schedule_readiness import (
    SECTION_STEEL,
    classify_steel_section,
)
from app.cad_engine.assembly import PlacedMember
from app.cad_engine.assembly_schedule import (
    ASSEMBLY_SCHEDULE_COMPLETE,
    ASSEMBLY_SCHEDULE_CONFLICTED,
    ASSEMBLY_SCHEDULE_EMPTY,
    AssemblySchedule,
    AssemblyScheduleRow,
)
from app.cad_engine.assembly_membership import (
    ASSEMBLY_MEMBERSHIP_EXPLICIT,
    MEMBERSHIP_EXPLICIT_STATEMENT,
)
from app.cad_engine.component_evidence import (
    APPROVAL_NOT_APPROVED,
    ComponentEvidence,
    ComponentEvidenceRefused,
    write_review_artifact,
)
from app.cad_engine.design_component_inventory import (
    DesignComponentInventory,
    design_component_inventory_for_project,
)
from app.cad_engine.errors import GeometryValidationError
from app.cad_engine.interface import generate_geometry
from app.cad_engine.member_geometry_evidence import (
    CLASS_DERIVED,
    CLASS_FACT,
    CLASS_INFERENCE,
    CLASS_NOT_ESTABLISHED,
    CLASS_UNRESOLVED,
    FIELD_DETAIL_REFERENCE,
    FIELD_END,
    FIELD_GRID_REFERENCE,
    FIELD_LENGTH,
    FIELD_LEVEL,
    FIELD_MEMBER_TYPE,
    FIELD_ORIENTATION,
    FIELD_QUANTITY,
    FIELD_REVISION_APPLICABILITY,
    FIELD_SECTION,
    FIELD_START,
    MemberGeometryEvidence,
    MemberGeometryEvidenceSet,
    member_geometry_evidence_for_project,
)
from app.cad_engine.field_conflict_overlay import apply_conflicts_to_parts
from app.cad_engine.placement import MemberPlacement, place_member_geometry
from app.cad_engine.real_member_adapter import real_member_to_validated_member
from app.drawing_generator.assembly_schedule_sheet import build_assembly_schedule_pdf
from app.drawing_generator.errors import DrawingValidationError
from app.drawing_generator.interface import (
    generate_placed_member_fabrication_drawing_pdf,
)

__all__ = [
    "PACKAGE_SCHEMA",
    "PACKAGE_ENGINE_VERSION",
    "PACKAGE_STATE_EMPTY",
    "PACKAGE_STATE_PARTIAL",
    "PACKAGE_STATES",
    "FABRICATION_STATUS_NOT_READY",
    "APPROVAL_STATUS_NOT_APPROVED",
    "RELEASE_STATUS_NOT_RELEASED",
    "EVIDENCE_ADMITTED",
    "EVIDENCE_UNRESOLVED",
    "OUTPUT_GENERATED",
    "OUTPUT_BLOCKED",
    "OUTPUT_STATUSES",
    "DRAWING_MEMBER_PART",
    "DRAWING_COMPONENT_REVIEW",
    "DRAWING_COMPONENT_CANDIDATE",
    "DRAWING_CONNECTION_REVIEW",
    "DRAWING_ASSEMBLY",
    "DRAWING_ASSEMBLY_SCHEDULE",
    "DRAWING_KINDS",
    "DRAWING_STATUS_FABRICATION_POSSIBLE",
    "DRAWING_STATUS_REVIEW_POSSIBLE",
    "DRAWING_STATUS_BLOCKED_MISSING_EVIDENCE",
    "DRAWING_STATUS_BLOCKED_UNRESOLVED_DECISION",
    "DRAWING_PLANNING_STATUSES",
    "MEMBER_STATUS_AGREED",
    "MEMBER_STATUS_UNRESOLVED",
    "CONNECTION_STATUS_ASSERTED",
    "CONNECTION_STATUS_UNRESOLVED",
    "PART_STATUS_REVIEW_ELIGIBLE",
    "PART_STATUS_BLOCKED",
    "PART_STATUS_FABRICATION_READY",
    "PART_CANDIDATE_STATUS",
    "SUPERSEDED_CANDIDATE_STATUS",
    "ADDITIONAL_EVIDENCE_STATUS",
    "RECOVERY_STATUS_ATTACHED",
    "RECOVERY_STATUS_SEPARATED",
    "RECOVERY_STATUS_GROUPED_UNRESOLVED",
    "RECOVERY_STATUS_CANDIDATE",
    "RECOVERY_STATUS_ADDITIONAL_EVIDENCE",
    "RECOVERY_STATUS_UNMATCHED",
    "RECOVERY_STATUS_NOT_PROMOTED",
    "COMPONENT_SEPARATION_SEPARATED",
    "COMPONENT_SEPARATION_PHYSICAL_COUNT_UNRESOLVED",
    "SEVERITY_CRITICAL",
    "SEVERITY_BLOCKING",
    "SEVERITY_INFORMATIONAL",
    "SEVERITIES",
    "PKG_REFUSED_PROHIBITED_INPUT",
    "PKG_REFUSED_NON_DESIGN_SOURCE",
    "PKG_REFUSED_SUPPLEMENTAL_EVIDENCE",
    "PKG_REFUSED_OVERWRITE",
    "PACKAGE_REFUSALS",
    "PackageRefused",
    "SupplementalFieldEvidence",
    "PackageIdentity",
    "PackageMember",
    "PackageConnection",
    "PackagePart",
    "PackageAssembly",
    "UnresolvedRecord",
    "PackageGate",
    "DrawingPlanItem",
    "PackageArtifact",
    "RecoveryLink",
    "PartRecovery",
    "AdditionalComponentCandidate",
    "AdditionalEvidenceRecord",
    "ComponentSeparation",
    "SourceRecord",
    "DesignFabricationPackage",
    "drawing_status_for_member",
    "drawing_status_for_part",
    "drawing_status_for_connection",
    "build_design_fabrication_package",
    "generate_design_fabrication_package",
]

PACKAGE_SCHEMA = "steelspec-design-fabrication-package-1"
PACKAGE_ENGINE_VERSION = "2.0.0"

PACKAGE_STATE_EMPTY = "EMPTY_DESIGN_PACKAGE"
PACKAGE_STATE_PARTIAL = "PARTIAL_DESIGN_PACKAGE"
PACKAGE_STATES = (PACKAGE_STATE_EMPTY, PACKAGE_STATE_PARTIAL)

FABRICATION_STATUS_NOT_READY = "NOT_FABRICATION_READY"
APPROVAL_STATUS_NOT_APPROVED = "NOT_APPROVED"
RELEASE_STATUS_NOT_RELEASED = "NOT_RELEASED"

EVIDENCE_ADMITTED = "ADMITTED_DESIGN_EVIDENCE"
EVIDENCE_UNRESOLVED = "UNRESOLVED_DESIGN_EVIDENCE"

OUTPUT_GENERATED = "GENERATED"
OUTPUT_BLOCKED = "BLOCKED"
OUTPUT_STATUSES = (OUTPUT_GENERATED, OUTPUT_BLOCKED)

DRAWING_MEMBER_PART = "MEMBER_PART_DRAWING"
DRAWING_COMPONENT_REVIEW = "COMPONENT_REVIEW_DRAWING"
DRAWING_COMPONENT_CANDIDATE = "COMPONENT_CANDIDATE_REVIEW_DRAWING"
DRAWING_CONNECTION_REVIEW = "CONNECTION_REVIEW_DRAWING"
DRAWING_ASSEMBLY = "ASSEMBLY_DRAWING"
DRAWING_ASSEMBLY_SCHEDULE = "ASSEMBLY_SCHEDULE_SHEET"
DRAWING_KINDS = (
    DRAWING_MEMBER_PART,
    DRAWING_COMPONENT_REVIEW,
    DRAWING_COMPONENT_CANDIDATE,
    DRAWING_CONNECTION_REVIEW,
    DRAWING_ASSEMBLY,
    DRAWING_ASSEMBLY_SCHEDULE,
)

#: The four planning outcomes the package distinguishes for every drawing subject.
DRAWING_STATUS_FABRICATION_POSSIBLE = "FABRICATION_DRAWING_POSSIBLE"
DRAWING_STATUS_REVIEW_POSSIBLE = "REVIEW_DRAWING_POSSIBLE"
DRAWING_STATUS_BLOCKED_MISSING_EVIDENCE = "DRAWING_BLOCKED_MISSING_EVIDENCE"
DRAWING_STATUS_BLOCKED_UNRESOLVED_DECISION = (
    "DRAWING_BLOCKED_UNRESOLVED_ENGINEERING_DECISION")
DRAWING_PLANNING_STATUSES = (
    DRAWING_STATUS_FABRICATION_POSSIBLE,
    DRAWING_STATUS_REVIEW_POSSIBLE,
    DRAWING_STATUS_BLOCKED_MISSING_EVIDENCE,
    DRAWING_STATUS_BLOCKED_UNRESOLVED_DECISION,
)

#: Explicit package status for each admitted model object.
MEMBER_STATUS_AGREED = "MEMBER_ADMITTED_AGREED_EVIDENCE"
MEMBER_STATUS_UNRESOLVED = "MEMBER_UNRESOLVED_CANDIDATE"
CONNECTION_STATUS_ASSERTED = "CONNECTION_PRINTED_APPLICABILITY_ASSERTED"
CONNECTION_STATUS_UNRESOLVED = "CONNECTION_PRINTED_APPLICABILITY_UNRESOLVED"
PART_STATUS_REVIEW_ELIGIBLE = "PART_ADMITTED_REVIEW_ELIGIBLE"
PART_STATUS_BLOCKED = "PART_ADMITTED_BLOCKED_MISSING_EVIDENCE"
PART_STATUS_FABRICATION_READY = "PART_ADMITTED_FABRICATION_READY"
PART_CANDIDATE_STATUS = "STEELSPEC_PART_CANDIDATE_NOT_A_FABRICATED_PART"
#: M18 — an additional-component recovery that is already represented by an admitted part.
#: It is preserved in the recovery links but is not an active candidate and is never
#: counted as a duplicate part or drawing.
SUPERSEDED_CANDIDATE_STATUS = "SUPERSEDED_BY_ADMITTED_PART"
ADDITIONAL_EVIDENCE_STATUS = "DESIGN_EVIDENCE_ONLY_NOT_A_COMPONENT"

RECOVERY_STATUS_ATTACHED = "PACKAGE_RECOVERY_ATTACHED_TO_PART"
RECOVERY_STATUS_SEPARATED = "PACKAGE_RECOVERY_SEPARATED_COMPONENT_IDENTITY"
RECOVERY_STATUS_GROUPED_UNRESOLVED = "PACKAGE_RECOVERY_GROUPED_PHYSICAL_COUNT_UNRESOLVED"
RECOVERY_STATUS_CANDIDATE = "PACKAGE_RECOVERY_ADDITIONAL_COMPONENT_CANDIDATE"
RECOVERY_STATUS_ADDITIONAL_EVIDENCE = "PACKAGE_RECOVERY_ADDITIONAL_EVIDENCE"
RECOVERY_STATUS_UNMATCHED = "PACKAGE_RECOVERY_UNMATCHED_ORIGINAL_COMPONENT"
RECOVERY_STATUS_NOT_PROMOTED = "PACKAGE_RECOVERY_RETAINED_NOT_PROMOTED"

COMPONENT_SEPARATION_SEPARATED = "COMPONENT_IDENTITIES_SEPARATED"
COMPONENT_SEPARATION_PHYSICAL_COUNT_UNRESOLVED = "COMPONENT_PHYSICAL_COUNT_UNRESOLVED"

SEVERITY_CRITICAL = "CRITICAL"
SEVERITY_BLOCKING = "BLOCKING"
SEVERITY_INFORMATIONAL = "INFORMATIONAL"
SEVERITIES = (SEVERITY_CRITICAL, SEVERITY_BLOCKING, SEVERITY_INFORMATIONAL)

PKG_REFUSED_PROHIBITED_INPUT = "PKG_REFUSED_PROHIBITED_INPUT"
PKG_REFUSED_NON_DESIGN_SOURCE = "PKG_REFUSED_NON_DESIGN_SOURCE"
PKG_REFUSED_SUPPLEMENTAL_EVIDENCE = "PKG_REFUSED_SUPPLEMENTAL_EVIDENCE"
PKG_REFUSED_OVERWRITE = "PKG_REFUSED_OVERWRITE"
PACKAGE_REFUSALS = (
    PKG_REFUSED_PROHIBITED_INPUT,
    PKG_REFUSED_NON_DESIGN_SOURCE,
    PKG_REFUSED_SUPPLEMENTAL_EVIDENCE,
    PKG_REFUSED_OVERWRITE,
)

#: A SteelSpec package reference: an independent SteelSpec namespace, never a fabricator
#: assembly number. The default is intentionally not A006.
DEFAULT_PACKAGE_REFERENCE = "STEELSPEC-PROJECT"
_SAFE_REFERENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_PROHIBITED_REFERENCE = re.compile(
    r"(?:^|[^A-Z0-9])(A0*6|ASSY|FAB|FABS|ISO)(?:[^A-Z0-9]|$)", re.IGNORECASE)

#: Fields a caller may supply as supplemental, cited design evidence. No other field can be
#: supplied, and no value is ever allowed to replace an admitted fact.
SUPPLEMENTAL_FIELD_GRADE = "grade"
SUPPLEMENTAL_FIELDS = frozenset({
    FIELD_LENGTH, FIELD_QUANTITY, FIELD_START, FIELD_END,
    FIELD_GRID_REFERENCE, FIELD_LEVEL, FIELD_ORIENTATION,
    SUPPLEMENTAL_FIELD_GRADE,
})

#: What a single-part drawing needs before it may be attempted. A grade is required: a
#: fabrication review sheet never prints an unknown material as if it were decided.
_MEMBER_DRAWING_FIELDS = (FIELD_SECTION, FIELD_LENGTH, FIELD_QUANTITY,
                          SUPPLEMENTAL_FIELD_GRADE)

#: Missing part fields that make the package fabrication-incomplete. These are the existing
#: component gate's own field names, preserved.
_CRITICAL_PART_FIELDS = frozenset({
    "hole_count", "hole_diameter_mm", "hole_centres_mm", "material_grade",
    "quantity", "weld_evidence", "approval_evidence", "fabrication_mark",
})

_STEEL_CLASSIFICATIONS = frozenset({CLASS_FACT, CLASS_DERIVED})

#: The reconstruction's historical A006-prefixed unresolved codes describe the DESIGN
#: evidence, not an A006 input. They are re-stated in the package's own vocabulary so the
#: package never presents A006 as a generation input.
_PACKAGE_UNRESOLVED_CODES = {
    "A006_MEMBERSHIP_NOT_ASSERTED": "ASSEMBLY_MEMBERSHIP_NOT_ASSERTED",
    "A006_MEMBER_EVIDENCE_CONFLICTED": "MEMBER_EVIDENCE_CONFLICTED",
    "A006_MEMBER_EVIDENCE_NOT_AGREED": "MEMBER_EVIDENCE_NOT_AGREED",
    "A006_MEMBER_CITATION_INCOMPLETE": "MEMBER_CITATION_INCOMPLETE",
    "A006_MEMBER_RELATIONSHIP_UNSUPPORTED": "MEMBER_RELATIONSHIP_UNSUPPORTED",
    "A006_LENGTHS_NOT_STATED": "MEMBER_LENGTHS_NOT_STATED",
    "A006_QUANTITIES_NOT_STATED": "MEMBER_QUANTITIES_NOT_STATED",
    "A006_GRID_LOCATIONS_NOT_STATED": "MEMBER_GRID_LOCATIONS_NOT_STATED",
    "A006_CONNECTIONS_NOT_ASSOCIATED": "CONNECTIONS_NOT_ASSOCIATED",
    "A006_CONNECTION_GEOMETRY_NOT_DERIVED": "CONNECTION_GEOMETRY_NOT_DERIVED",
    "A006_POSITIONS_NOT_DERIVED": "MEMBER_POSITIONS_NOT_DERIVED",
    "A006_REVISION_APPLICABILITY_UNRESOLVED": "REVISION_APPLICABILITY_UNRESOLVED",
    "A006_FROZEN_SCHEDULE_EMPTY": "FROZEN_SCHEDULE_EMPTY",
}


class PackageRefused(ValueError):
    def __init__(self, code: str, statement: str) -> None:
        super().__init__(f"{code}: {statement}")
        self.code = code
        self.statement = statement


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _positive_number(value: Any) -> float | int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if value > 0 else None


def _positive_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return None
    return value


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _json_safe(value: Any) -> Any:
    """Plain JSON data for an evidence value; dataclasses expose their own as_dict."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    as_dict = getattr(value, "as_dict", None)
    if callable(as_dict):
        return as_dict()
    if isinstance(value, Mapping):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return str(value)


def _assert_not_prohibited(value: str, *, where: str) -> None:
    """Refuse A006 and any known fabricator/comparison identifier as input."""
    if _PROHIBITED_REFERENCE.search(value):
        raise PackageRefused(
            PKG_REFUSED_PROHIBITED_INPUT,
            f"{where} {value!r} is an A006/fabricator/comparison identifier; it is never "
            "an input to SteelSpec generation.")


def _assert_design_source(registered: Any, *, where: str) -> None:
    if registered is None or registered.role not in (
            SOURCE_ROLE_DESIGN_STRUCTURAL, SOURCE_ROLE_DESIGN_ARCHITECTURAL):
        role = getattr(registered, "role", None)
        raise PackageRefused(
            PKG_REFUSED_NON_DESIGN_SOURCE,
            f"{where} cites source {getattr(registered, 'source_id', None)!r} with role "
            f"{role!r}; only admitted DESIGN_STRUCTURAL / DESIGN_ARCHITECTURAL evidence "
            "may enter a design-only package.")


# ======================================================================================
# Supplemental design evidence
# ======================================================================================
@dataclasses.dataclass(frozen=True)
class SupplementalFieldEvidence:
    """One explicitly cited design value supplied for a field the capture layer lacks.

    This is an evidence intake, not an override. The engine applies it only when the field
    is currently NOT_ESTABLISHED, and never when an admitted value already exists. Only
    FACT and DERIVED are permitted: INFERENCE and UNRESOLVED are never promoted.
    """
    evidence_id: str
    mark: str
    field: str
    value: Any
    classification: str
    source_id: str
    drawing_number: str
    revision: str
    page_number: int
    citation: str
    statement: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "mark": self.mark,
            "field": self.field,
            "value": self.value,
            "classification": self.classification,
            "source_id": self.source_id,
            "drawing_number": self.drawing_number,
            "revision": self.revision,
            "page_number": self.page_number,
            "citation": self.citation,
            "statement": self.statement,
        }


def _validate_supplemental(
    item: SupplementalFieldEvidence, registry: SourceRegistry,
) -> SupplementalFieldEvidence:
    if not isinstance(item, SupplementalFieldEvidence):
        raise PackageRefused(
            PKG_REFUSED_SUPPLEMENTAL_EVIDENCE,
            "supplemental evidence must be a SupplementalFieldEvidence.")
    if not _text(item.mark) or not _text(item.evidence_id):
        raise PackageRefused(
            PKG_REFUSED_SUPPLEMENTAL_EVIDENCE,
            "supplemental evidence needs a mark and an evidence_id.")
    if item.field not in SUPPLEMENTAL_FIELDS:
        raise PackageRefused(
            PKG_REFUSED_SUPPLEMENTAL_EVIDENCE,
            f"field {item.field!r} may not be supplied as supplemental evidence; allowed "
            f"fields are {sorted(SUPPLEMENTAL_FIELDS)}.")
    if item.classification not in (CLASS_FACT, CLASS_DERIVED):
        raise PackageRefused(
            PKG_REFUSED_SUPPLEMENTAL_EVIDENCE,
            f"{item.evidence_id}: classification {item.classification!r} cannot support a "
            "design value; only FACT or DERIVED is accepted.")
    if item.value is None:
        raise PackageRefused(
            PKG_REFUSED_SUPPLEMENTAL_EVIDENCE,
            f"{item.evidence_id}: a supplemental value may not be null.")
    if item.field == FIELD_LENGTH and _positive_number(item.value) is None:
        raise PackageRefused(
            PKG_REFUSED_SUPPLEMENTAL_EVIDENCE,
            f"{item.evidence_id}: length must be a positive number.")
    if item.field == FIELD_QUANTITY and _positive_int(item.value) is None:
        raise PackageRefused(
            PKG_REFUSED_SUPPLEMENTAL_EVIDENCE,
            f"{item.evidence_id}: quantity must be a positive integer.")
    if item.field == SUPPLEMENTAL_FIELD_GRADE and not _text(item.value):
        raise PackageRefused(
            PKG_REFUSED_SUPPLEMENTAL_EVIDENCE,
            f"{item.evidence_id}: grade must be a non-empty string.")
    if (isinstance(item.page_number, bool) or not isinstance(item.page_number, int)
            or item.page_number < 1):
        raise PackageRefused(
            PKG_REFUSED_SUPPLEMENTAL_EVIDENCE,
            f"{item.evidence_id}: page_number must be a positive integer.")
    if not (_text(item.drawing_number) and _text(item.revision) and _text(item.citation)):
        raise PackageRefused(
            PKG_REFUSED_SUPPLEMENTAL_EVIDENCE,
            f"{item.evidence_id}: drawing_number, revision and citation are required.")
    registered = registry.by_id(item.source_id)
    _assert_design_source(registered, where=item.evidence_id)
    _assert_not_prohibited(item.statement, where=f"{item.evidence_id} statement")
    return item


# ======================================================================================
# Independent SteelSpec identities
# ======================================================================================
@dataclasses.dataclass(frozen=True)
class PackageIdentity:
    package_id: str
    project_id: str
    package_reference: str
    revision: str
    issue_date: str | None
    generation_authority: str
    source_documents: tuple[dict[str, Any], ...]
    scope_statement: str

    @property
    def independent_verification(self) -> bool:
        return False

    @property
    def engineering_approved(self) -> bool:
        return False

    @property
    def fabrication_ready(self) -> bool:
        return False

    def as_mapping(self) -> dict[str, Any]:
        return {
            "package_id": self.package_id,
            "project_id": self.project_id,
            "package_reference": self.package_reference,
            "revision": self.revision,
            "issue_date": self.issue_date,
            "generation_authority": self.generation_authority,
            "source_documents": [dict(item) for item in self.source_documents],
            "scope_statement": self.scope_statement,
            "independent_verification": self.independent_verification,
            "engineering_approved": self.engineering_approved,
            "fabrication_ready": self.fabrication_ready,
        }


def _source_documents(
    reconstruction: A006AssemblyReconstruction, registry: SourceRegistry,
) -> tuple[dict[str, Any], ...]:
    documents: list[dict[str, Any]] = []
    for source_id in sorted(set(reconstruction.admitted_source_ids)):
        registered = registry.by_id(source_id)
        if registered is None:
            raise PackageRefused(
                PKG_REFUSED_NON_DESIGN_SOURCE,
                f"admitted source id {source_id!r} is not in the source registry.")
        _assert_design_source(registered, where="package source identity")
        documents.append({
            "source_id": registered.source_id,
            "file_name": registered.file_name,
            "role": registered.role,
            "content_sha256": registered.content_sha256,
            "byte_size": registered.byte_size,
            "page_count": registered.page_count,
            "revision_label": registered.revision_label,
        })
    return tuple(documents)


def _package_identity(
    project_id: str,
    package_reference: str,
    revision: str,
    issue_date: datetime.date | None,
    documents: Sequence[Mapping[str, Any]],
) -> PackageIdentity:
    canonical = json.dumps(
        {
            "project_id": project_id,
            "package_reference": package_reference,
            "revision": revision,
            "sources": [
                {"source_id": item["source_id"],
                 "content_sha256": item["content_sha256"]}
                for item in documents
            ],
        },
        sort_keys=True, separators=(",", ":"),
    )
    digest = _sha256_text(canonical)[:16].upper()
    package_id = f"SS-PKG-{digest}"
    return PackageIdentity(
        package_id=package_id,
        project_id=project_id,
        package_reference=package_reference,
        revision=revision,
        issue_date=issue_date.isoformat() if issue_date is not None else None,
        generation_authority=GENERATION_AUTHORITY_DESIGN_SOURCE,
        source_documents=tuple(dict(item) for item in documents),
        scope_statement=(
            "DESIGN-SOURCE PARTIAL PACKAGE. It is composed only from admitted "
            "architectural/structural design evidence. It is not engineering-approved, "
            "independently verified or fabrication-ready."),
    )


# ======================================================================================
# Unified project model
# ======================================================================================
@dataclasses.dataclass(frozen=True)
class PackageMember:
    member_id: str
    source_mark: str
    section: str | None
    candidate_sections: tuple[str, ...]
    member_type: str | None
    grade: str | None
    length_mm: float | int | None
    quantity: int | None
    start: Any
    end: Any
    grid_reference: str | None
    level: Any
    orientation: Any
    detail_reference: str | None
    steel_state: str
    register_status: str
    evidence_status: str
    field_classifications: Mapping[str, str]
    citations: tuple[str, ...]
    source_ids: tuple[str, ...]
    supplemental_evidence_ids: tuple[str, ...]
    observation_count: int
    package_status: str
    missing_fields: tuple[str, ...]
    part_drawing_status: str
    assembly_ids: tuple[str, ...]
    #: M14 admission decision for a recovered section. It is separate from the member's
    #: overall evidence status: a section can be admitted while the member remains
    #: incomplete for fabrication.
    section_admission: Mapping[str, Any] | None = None
    #: M19 — admitted section-profile geometry. It is never written into length,
    #: quantity or grade, and an incomplete profile stays incomplete.
    section_profile: Mapping[str, Any] | None = None
    section_family: str | None = None
    section_profile_status: str | None = None
    section_profile_classification: str | None = None
    section_profile_complete: bool | None = None
    section_profile_basis: str | None = None
    section_catalogue_reference: str | None = None
    #: M19 — the steel design standard (for example NZS 3404) is separate from an
    #: established material grade. The grade remains null.
    material_standard: Mapping[str, Any] | None = None
    #: M19 — occurrence and spatial observations. They are evidence, never a physical
    #: quantity, a member-to-grid assignment or a fabrication orientation.
    occurrence_evidence: Mapping[str, Any] | None = None
    spatial_evidence: Mapping[str, Any] | None = None
    member_relationships: tuple[Mapping[str, Any], ...] = ()
    design_grouping: tuple[Mapping[str, Any], ...] = ()
    member_field_evidence: Mapping[str, Any] = dataclasses.field(
        default_factory=dict)
    evidence_confidence: Mapping[str, str] = dataclasses.field(default_factory=dict)
    drawing_eligibility: Mapping[str, Any] = dataclasses.field(default_factory=dict)
    unresolved_member_fields: tuple[str, ...] = ()

    @property
    def part_drawing_ready(self) -> bool:
        return self.part_drawing_status == OUTPUT_GENERATED

    def as_mapping(self) -> dict[str, Any]:
        return {
            "member_id": self.member_id,
            "source_mark": self.source_mark,
            "section": self.section,
            "candidate_sections": list(self.candidate_sections),
            "member_type": self.member_type,
            "grade": self.grade,
            "length_mm": self.length_mm,
            "quantity": self.quantity,
            "start": self.start,
            "end": self.end,
            "grid_reference": self.grid_reference,
            "level": self.level,
            "orientation": self.orientation,
            "detail_reference": self.detail_reference,
            "steel_state": self.steel_state,
            "register_status": self.register_status,
            "evidence_status": self.evidence_status,
            "field_classifications": dict(self.field_classifications),
            "citations": list(self.citations),
            "source_ids": list(self.source_ids),
            "supplemental_evidence_ids": list(self.supplemental_evidence_ids),
            "observation_count": self.observation_count,
            "package_status": self.package_status,
            "missing_fields": list(self.missing_fields),
            "part_drawing_status": self.part_drawing_status,
            "assembly_ids": list(self.assembly_ids),
            "section_admission": (
                dict(self.section_admission)
                if self.section_admission is not None else None),
            "section_profile": (
                dict(self.section_profile)
                if self.section_profile is not None else None),
            "section_family": self.section_family,
            "section_profile_status": self.section_profile_status,
            "section_profile_classification": self.section_profile_classification,
            "section_profile_complete": self.section_profile_complete,
            "section_profile_basis": self.section_profile_basis,
            "section_catalogue_reference": self.section_catalogue_reference,
            "material_standard": (
                dict(self.material_standard)
                if self.material_standard is not None else None),
            "occurrence_evidence": (
                dict(self.occurrence_evidence)
                if self.occurrence_evidence is not None else None),
            "spatial_evidence": (
                dict(self.spatial_evidence)
                if self.spatial_evidence is not None else None),
            "member_relationships": [
                dict(item) for item in self.member_relationships],
            "design_grouping": [
                dict(item) for item in self.design_grouping],
            "member_field_evidence": {
                key: dict(value)
                for key, value in self.member_field_evidence.items()},
            "evidence_confidence": dict(self.evidence_confidence),
            "drawing_eligibility": dict(self.drawing_eligibility),
            "unresolved_member_fields": list(self.unresolved_member_fields),
        }


@dataclasses.dataclass(frozen=True)
class PackageConnection:
    connection_id: str
    detail_reference: str | None
    connection_type: str | None
    connects_members: tuple[str, ...]
    cited_by_marks: tuple[str, ...]
    bolts: tuple[dict[str, Any], ...]
    plates: tuple[dict[str, Any], ...]
    welds: tuple[dict[str, Any], ...]
    source_id: str
    citation: str
    drawing_number: str | None
    revision: str | None
    page_number: int
    assembly_applicability: str
    evidence_classification: str
    package_status: str
    part_ids: tuple[str, ...]
    #: M20 — connection evidence. Each concept is separate: member association,
    #: plate geometry, bolt group, hole geometry and weld requirement. Missing values
    #: remain null and are never replaced by a zero or a nearby printed number.
    confidence: Any = None
    basis: str | None = None
    statement: str | None = None
    material_evidence: Any = None
    evidence_status: str | None = None
    member_association_evidence: Mapping[str, Any] | None = None
    plate_evidence: tuple[Mapping[str, Any], ...] = ()
    bolt_evidence: tuple[Mapping[str, Any], ...] = ()
    weld_evidence: tuple[Mapping[str, Any], ...] = ()
    hole_evidence: tuple[Mapping[str, Any], ...] = ()
    cross_revision_observations: tuple[Mapping[str, Any], ...] = ()
    cross_sheet_observations: tuple[Mapping[str, Any], ...] = ()
    connection_field_evidence: Mapping[str, Any] = dataclasses.field(
        default_factory=dict)
    unresolved_fields: tuple[str, ...] = ()
    drawing_eligibility: Mapping[str, Any] = dataclasses.field(default_factory=dict)
    connection_blockers: tuple[str, ...] = ()

    def as_mapping(self) -> dict[str, Any]:
        return {
            "connection_id": self.connection_id,
            "detail_reference": self.detail_reference,
            "connection_type": self.connection_type,
            "connects_members": list(self.connects_members),
            "cited_by_marks": list(self.cited_by_marks),
            "bolts": [dict(item) for item in self.bolts],
            "plates": [dict(item) for item in self.plates],
            "welds": [dict(item) for item in self.welds],
            "source_id": self.source_id,
            "citation": self.citation,
            "drawing_number": self.drawing_number,
            "revision": self.revision,
            "page_number": self.page_number,
            "assembly_applicability": self.assembly_applicability,
            "evidence_classification": self.evidence_classification,
            "package_status": self.package_status,
            "part_ids": list(self.part_ids),
            "confidence": self.confidence,
            "basis": self.basis,
            "statement": self.statement,
            "material_evidence": self.material_evidence,
            "evidence_status": self.evidence_status,
            "member_association_evidence": (
                dict(self.member_association_evidence)
                if self.member_association_evidence is not None else None),
            "plate_evidence": [dict(item) for item in self.plate_evidence],
            "bolt_evidence": [dict(item) for item in self.bolt_evidence],
            "weld_evidence": [dict(item) for item in self.weld_evidence],
            "hole_evidence": [dict(item) for item in self.hole_evidence],
            "cross_revision_observations": [
                dict(item) for item in self.cross_revision_observations],
            "cross_sheet_observations": [
                dict(item) for item in self.cross_sheet_observations],
            "connection_field_evidence": {
                key: dict(value)
                for key, value in self.connection_field_evidence.items()},
            "unresolved_fields": list(self.unresolved_fields),
            "drawing_eligibility": dict(self.drawing_eligibility),
            "connection_blockers": list(self.connection_blockers),
        }


@dataclasses.dataclass(frozen=True)
class PackagePart:
    part_id: str
    source_component_id: str
    detail_reference: str | None
    plate_type: str | None
    kind: str
    component_role: str
    package_status: str
    outline_length_mm: Any
    outline_width_mm: Any
    outline_thickness_mm: Any
    hole_count: Any
    hole_diameter_mm: Any
    hole_centres_mm: Any
    bolt_quantity: Any
    bolt_size: Any
    bolt_grade: Any
    material_grade: Any
    quantity: Any
    weld_evidence: Any
    approval_status: str
    gate_a: Mapping[str, Any]
    gate_b: Mapping[str, Any]
    gate_c: Mapping[str, Any]
    gate_d: Mapping[str, Any]
    missing_fields: tuple[str, ...]
    source_id: str
    citation: str
    connection_ids: tuple[str, ...]
    recovery_ids: tuple[str, ...]
    review_drawing_status: str
    #: M18 — per-field M17 evidence status, so a derived length is not flattened into
    #: the same status as a printed thickness.
    field_evidence_status: Mapping[str, str] = dataclasses.field(
        default_factory=dict)
    #: M18 — printed readings that remain unadmitted (for example the 35/S102 45 mm
    #: partial outline).  The admitted fields above stay null for these properties.
    unadmitted_evidence: Mapping[str, Mapping[str, Any]] = dataclasses.field(
        default_factory=dict)
    record: ComponentEvidence | None = dataclasses.field(
        default=None, repr=False, compare=False)
    #: M31 — canonical field status overrides for reviewed conflicts.  The recorded value
    #: (for example ``bolt_grade``) is never changed; only its admitted status is annotated.
    field_status: Mapping[str, str] = dataclasses.field(default_factory=dict)
    conflicted_fields: tuple[str, ...] = ()
    conflict_statements: Mapping[str, str] = dataclasses.field(default_factory=dict)
    conflict_ids: Mapping[str, str] = dataclasses.field(default_factory=dict)

    def as_mapping(self) -> dict[str, Any]:
        mapping = {
            "part_id": self.part_id,
            "source_component_id": self.source_component_id,
            "detail_reference": self.detail_reference,
            "plate_type": self.plate_type,
            "kind": self.kind,
            "component_role": self.component_role,
            "package_status": self.package_status,
            "outline_length_mm": self.outline_length_mm,
            "outline_width_mm": self.outline_width_mm,
            "outline_thickness_mm": self.outline_thickness_mm,
            "hole_count": self.hole_count,
            "hole_diameter_mm": self.hole_diameter_mm,
            "hole_centres_mm": self.hole_centres_mm,
            "bolt_quantity": self.bolt_quantity,
            "bolt_size": self.bolt_size,
            "bolt_grade": self.bolt_grade,
            "material_grade": self.material_grade,
            "quantity": self.quantity,
            "weld_evidence": self.weld_evidence,
            "approval_status": self.approval_status,
            "gate_a": dict(self.gate_a),
            "gate_b": dict(self.gate_b),
            "gate_c": dict(self.gate_c),
            "gate_d": dict(self.gate_d),
            "missing_fields": list(self.missing_fields),
            "source_id": self.source_id,
            "citation": self.citation,
            "connection_ids": list(self.connection_ids),
            "recovery_ids": list(self.recovery_ids),
            "review_drawing_status": self.review_drawing_status,
            "field_evidence_status": dict(self.field_evidence_status),
            "unadmitted_evidence": {
                key: dict(value)
                for key, value in self.unadmitted_evidence.items()},
        }
        if self.field_status:
            mapping["field_status"] = dict(self.field_status)
        if self.conflicted_fields:
            mapping["conflicted_fields"] = list(self.conflicted_fields)
        if self.conflict_statements:
            mapping["conflict_statements"] = dict(self.conflict_statements)
        if self.conflict_ids:
            mapping["conflict_ids"] = dict(self.conflict_ids)
        return mapping


@dataclasses.dataclass(frozen=True)
class PackageAssembly:
    assembly_id: str
    source_reference: str
    member_ids: tuple[str, ...]
    source_marks: tuple[str, ...]
    complete_member_count: int
    drawing_status: str
    drawing_blockers: tuple[str, ...]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "assembly_id": self.assembly_id,
            "source_reference": self.source_reference,
            "member_ids": list(self.member_ids),
            "source_marks": list(self.source_marks),
            "complete_member_count": self.complete_member_count,
            "drawing_status": self.drawing_status,
            "drawing_blockers": list(self.drawing_blockers),
        }


@dataclasses.dataclass(frozen=True)
class UnresolvedRecord:
    code: str
    severity: str
    category: str
    subject: str | None
    statement: str
    required_action: str
    affected_ids: tuple[str, ...] = ()
    classification: str = CLASS_UNRESOLVED
    sources: tuple[str, ...] = ()

    def as_mapping(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity,
            "category": self.category,
            "subject": self.subject,
            "statement": self.statement,
            "required_action": self.required_action,
            "affected_ids": list(self.affected_ids),
            "classification": self.classification,
            "sources": list(self.sources),
        }


@dataclasses.dataclass(frozen=True)
class PackageGate:
    name: str
    allowed: bool
    status: str
    statement: str
    findings: tuple[dict[str, Any], ...] = ()

    def as_mapping(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "allowed": self.allowed,
            "status": self.status,
            "statement": self.statement,
            "findings": [dict(item) for item in self.findings],
        }


@dataclasses.dataclass(frozen=True)
class DrawingPlanItem:
    drawing_id: str
    kind: str
    subject_id: str
    status: str
    path: str | None
    statement: str
    inputs: Mapping[str, Any]
    blockers: tuple[str, ...] = ()
    rendered: bool = False

    def as_mapping(self) -> dict[str, Any]:
        return {
            "drawing_id": self.drawing_id,
            "kind": self.kind,
            "subject_id": self.subject_id,
            "status": self.status,
            "path": self.path,
            "statement": self.statement,
            "inputs": dict(self.inputs),
            "blockers": list(self.blockers),
            "rendered": self.rendered,
        }


@dataclasses.dataclass(frozen=True)
class PackageArtifact:
    artifact_id: str
    kind: str
    subject_id: str | None
    path: str
    sha256: str
    byte_size: int
    statement: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "artifact_id": self.artifact_id,
            "kind": self.kind,
            "subject_id": self.subject_id,
            "path": self.path,
            "sha256": self.sha256,
            "byte_size": self.byte_size,
            "statement": self.statement,
        }


@dataclasses.dataclass(frozen=True)
class RecoveryLink:
    """A recovered-evidence record retained BESIDE its original, never promoted silently."""
    recovery_id: str
    subject: str
    subject_type: str
    confidence: str
    original_preserved: bool
    component_ids: tuple[str, ...]
    source_id: str
    citation: str
    applied: bool
    classification: str
    package_status: str
    targets: tuple[dict[str, Any], ...]
    field_recoveries: tuple[dict[str, Any], ...]
    original_record: Mapping[str, Any]
    recovered_evidence: Mapping[str, Any]
    notes: tuple[str, ...]
    statement: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "recovery_id": self.recovery_id,
            "subject": self.subject,
            "subject_type": self.subject_type,
            "confidence": self.confidence,
            "original_preserved": self.original_preserved,
            "component_ids": list(self.component_ids),
            "source_id": self.source_id,
            "citation": self.citation,
            "applied": self.applied,
            "classification": self.classification,
            "package_status": self.package_status,
            "targets": [dict(item) for item in self.targets],
            "field_recoveries": [dict(item) for item in self.field_recoveries],
            "original_record": dict(self.original_record),
            "recovered_evidence": dict(self.recovered_evidence),
            "notes": list(self.notes),
            "statement": self.statement,
        }


@dataclasses.dataclass(frozen=True)
class PartRecovery:
    """Recovered evidence for ONE part identity, kept separate from the M4 original."""
    part_recovery_id: str
    recovery_id: str
    part_id: str
    source_component_id: str
    component_role: str
    status: str
    field_recoveries: tuple[dict[str, Any], ...]
    m4_original_values: Mapping[str, Any]
    original_values: Mapping[str, Any]
    recovered_evidence: Mapping[str, Any]
    recovered_fasteners: tuple[dict[str, Any], ...]
    recovered_welds: tuple[dict[str, Any], ...]
    confidence: str
    classification: str
    source_id: str
    citation: str
    statement: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "part_recovery_id": self.part_recovery_id,
            "recovery_id": self.recovery_id,
            "part_id": self.part_id,
            "source_component_id": self.source_component_id,
            "component_role": self.component_role,
            "status": self.status,
            "field_recoveries": [dict(item) for item in self.field_recoveries],
            "m4_original_values": dict(self.m4_original_values),
            "original_values": dict(self.original_values),
            "recovered_evidence": dict(self.recovered_evidence),
            "recovered_fasteners": [
                dict(item) for item in self.recovered_fasteners],
            "recovered_welds": [dict(item) for item in self.recovered_welds],
            "confidence": self.confidence,
            "classification": self.classification,
            "source_id": self.source_id,
            "citation": self.citation,
            "statement": self.statement,
        }


@dataclasses.dataclass(frozen=True)
class AdditionalComponentCandidate:
    """An ADDITIONAL_COMPONENT recovery represented as a SteelSpec part candidate.

    It is NOT an admitted part, has no Gate A-D verdict and no fabrication status.
    """
    candidate_id: str
    recovery_id: str
    subject: str
    detail_reference: str | None
    component_role: str
    printed_dimensions: tuple[Any, ...]
    fasteners: tuple[dict[str, Any], ...]
    welds: tuple[dict[str, Any], ...]
    recovered_evidence: Mapping[str, Any]
    confidence: str
    classification: str
    source_id: str
    citation: str
    package_status: str
    missing_fields: tuple[str, ...]
    statement: str

    @property
    def fabrication_ready(self) -> bool:
        return False

    def as_mapping(self) -> dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "recovery_id": self.recovery_id,
            "subject": self.subject,
            "detail_reference": self.detail_reference,
            "component_role": self.component_role,
            "printed_dimensions": list(self.printed_dimensions),
            "fasteners": [dict(item) for item in self.fasteners],
            "welds": [dict(item) for item in self.welds],
            "recovered_evidence": dict(self.recovered_evidence),
            "confidence": self.confidence,
            "classification": self.classification,
            "source_id": self.source_id,
            "citation": self.citation,
            "package_status": self.package_status,
            "missing_fields": list(self.missing_fields),
            "fabrication_ready": self.fabrication_ready,
            "statement": self.statement,
        }


@dataclasses.dataclass(frozen=True)
class AdditionalEvidenceRecord:
    """An ADDITIONAL_EVIDENCE recovery; it is evidence, never an automatic part."""
    evidence_id: str
    recovery_id: str
    subject: str
    detail_reference: str | None
    related_part_ids: tuple[str, ...]
    related_member_marks: tuple[str, ...]
    field_recoveries: tuple[dict[str, Any], ...]
    recovered_evidence: Mapping[str, Any]
    confidence: str
    classification: str
    source_id: str
    citation: str
    package_status: str
    statement: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "recovery_id": self.recovery_id,
            "subject": self.subject,
            "detail_reference": self.detail_reference,
            "related_part_ids": list(self.related_part_ids),
            "related_member_marks": list(self.related_member_marks),
            "field_recoveries": [dict(item) for item in self.field_recoveries],
            "recovered_evidence": dict(self.recovered_evidence),
            "confidence": self.confidence,
            "classification": self.classification,
            "source_id": self.source_id,
            "citation": self.citation,
            "package_status": self.package_status,
            "statement": self.statement,
        }


@dataclasses.dataclass(frozen=True)
class ComponentSeparation:
    """Per-identity separation for a detail that printed more than one component."""
    separation_id: str
    detail_reference: str | None
    source_component_ids: tuple[str, ...]
    part_ids: tuple[str, ...]
    status: str
    component_roles: Mapping[str, str]
    fastener_relationships: tuple[dict[str, Any], ...]
    statement: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "separation_id": self.separation_id,
            "detail_reference": self.detail_reference,
            "source_component_ids": list(self.source_component_ids),
            "part_ids": list(self.part_ids),
            "status": self.status,
            "component_roles": dict(self.component_roles),
            "fastener_relationships": [
                dict(item) for item in self.fastener_relationships],
            "statement": self.statement,
        }


@dataclasses.dataclass(frozen=True)
class SourceRecord:
    """Every source record the package examined, included or excluded."""
    source_id: str | None
    file_name: str | None
    role: str | None
    content_sha256: str | None
    page_count: int | None
    revision_label: str | None
    document_id: str | None
    drawing_id: str | None
    included: bool
    exclusion_code: str | None
    exclusion_statement: str | None
    structural_component_authority: bool
    member_citation_count: int
    connection_citation_count: int
    part_citation_count: int

    def as_mapping(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "file_name": self.file_name,
            "role": self.role,
            "content_sha256": self.content_sha256,
            "page_count": self.page_count,
            "revision_label": self.revision_label,
            "document_id": self.document_id,
            "drawing_id": self.drawing_id,
            "included": self.included,
            "exclusion_code": self.exclusion_code,
            "exclusion_statement": self.exclusion_statement,
            "structural_component_authority": self.structural_component_authority,
            "member_citation_count": self.member_citation_count,
            "connection_citation_count": self.connection_citation_count,
            "part_citation_count": self.part_citation_count,
        }


@dataclasses.dataclass(frozen=True)
class DesignFabricationPackage:
    identity: PackageIdentity
    state: str
    members: tuple[PackageMember, ...]
    connections: tuple[PackageConnection, ...]
    parts: tuple[PackagePart, ...]
    assemblies: tuple[PackageAssembly, ...]
    excluded_members: tuple[dict[str, Any], ...]
    excluded_components: tuple[dict[str, Any], ...]
    unresolved: tuple[UnresolvedRecord, ...]
    gates: tuple[PackageGate, ...]
    schedules: Mapping[str, tuple[dict[str, Any], ...]]
    drawing_plan: tuple[DrawingPlanItem, ...]
    recovery_links: tuple[RecoveryLink, ...]
    part_recoveries: tuple[PartRecovery, ...]
    part_candidates: tuple[AdditionalComponentCandidate, ...]
    additional_evidence: tuple[AdditionalEvidenceRecord, ...]
    component_separations: tuple[ComponentSeparation, ...]
    source_records: tuple[SourceRecord, ...]
    supplemental_evidence: tuple[dict[str, Any], ...]
    artifacts: tuple[PackageArtifact, ...]
    fabrication_status: str = FABRICATION_STATUS_NOT_READY
    approval_status: str = APPROVAL_STATUS_NOT_APPROVED
    release_status: str = RELEASE_STATUS_NOT_RELEASED
    notes: tuple[str, ...] = ()

    @property
    def independent_verification(self) -> bool:
        return False

    @property
    def engineering_approved(self) -> bool:
        return False

    @property
    def fabrication_ready(self) -> bool:
        return False

    @property
    def member_count(self) -> int:
        return len(self.members)

    @property
    def part_count(self) -> int:
        return len(self.parts)

    @property
    def connection_count(self) -> int:
        return len(self.connections)

    @property
    def assembly_count(self) -> int:
        return len(self.assemblies)

    def gate(self, name: str) -> PackageGate:
        for item in self.gates:
            if item.name == name:
                return item
        raise KeyError(name)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": PACKAGE_SCHEMA,
            "engine_version": PACKAGE_ENGINE_VERSION,
            "identity": self.identity.as_mapping(),
            "state": self.state,
            "fabrication_status": self.fabrication_status,
            "approval_status": self.approval_status,
            "release_status": self.release_status,
            "independent_verification": self.independent_verification,
            "engineering_approved": self.engineering_approved,
            "fabrication_ready": self.fabrication_ready,
            "member_count": self.member_count,
            "connection_count": self.connection_count,
            "part_count": self.part_count,
            "assembly_count": self.assembly_count,
            "excluded_member_count": len(self.excluded_members),
            "excluded_component_count": len(self.excluded_components),
            "recovery_count": len(self.recovery_links),
            "part_recovery_count": len(self.part_recoveries),
            "part_candidate_count": len(self.part_candidates),
            "additional_evidence_count": len(self.additional_evidence),
            "component_separation_count": len(self.component_separations),
            "source_record_count": len(self.source_records),
            "included_source_count": sum(
                1 for item in self.source_records if item.included),
            "excluded_source_count": sum(
                1 for item in self.source_records if not item.included),
            "members": [item.as_mapping() for item in self.members],
            "connections": [item.as_mapping() for item in self.connections],
            "parts": [item.as_mapping() for item in self.parts],
            "assemblies": [item.as_mapping() for item in self.assemblies],
            "excluded_members": [dict(item) for item in self.excluded_members],
            "excluded_components": [
                dict(item) for item in self.excluded_components],
            "unresolved": [item.as_mapping() for item in self.unresolved],
            "gates": [item.as_mapping() for item in self.gates],
            "schedules": {
                name: [dict(row) for row in rows]
                for name, rows in self.schedules.items()
            },
            "drawing_plan": [item.as_mapping() for item in self.drawing_plan],
            "recovery_links": [item.as_mapping() for item in self.recovery_links],
            "part_recoveries": [item.as_mapping() for item in self.part_recoveries],
            "part_candidates": [item.as_mapping() for item in self.part_candidates],
            "additional_evidence": [
                item.as_mapping() for item in self.additional_evidence],
            "component_separations": [
                item.as_mapping() for item in self.component_separations],
            "source_records": [item.as_mapping() for item in self.source_records],
            "supplemental_evidence": [
                dict(item) for item in self.supplemental_evidence],
            "artifacts": [item.as_mapping() for item in self.artifacts],
            "notes": list(self.notes),
        }

    def to_json(self) -> str:
        return json.dumps(self.as_mapping(), indent=2, sort_keys=True) + "\n"


# ======================================================================================
# Build helpers
# ======================================================================================
def _field_value(member: MemberGeometryEvidence, name: str) -> tuple[Any, str, Any]:
    try:
        field = member.field(name)
    except KeyError:
        return None, CLASS_NOT_ESTABLISHED, None
    return field.value, field.classification, field


def _member_citations(
    member: MemberGeometryEvidence, reconstruction: A006AssemblyReconstruction,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    citations: list[str] = []
    source_ids: list[str] = []
    for item in reconstruction.member_evidence:
        if item.mark == member.mark:
            for citation in item.citations:
                if citation.citation not in citations:
                    citations.append(citation.citation)
                if citation.source_id not in source_ids:
                    source_ids.append(citation.source_id)
            break
    for geo in member.fields:
        for source in geo.sources:
            if source.citation not in citations:
                citations.append(source.citation)
            if source.source_id not in source_ids:
                source_ids.append(source.source_id)
    return tuple(citations), tuple(source_ids)


def _is_steel_candidate(
    member: MemberGeometryEvidence,
    excluded_by_mark: Mapping[str, Any],
) -> bool:
    """A steel member, or an unresolved mark whose captured sections are steel.

    The second case keeps conflict/single-source candidates in the model with an explicit
    UNRESOLVED status instead of silently dropping steel evidence. No section is chosen.
    """
    if member.steel_state == "STEEL":
        return True
    if member.steel_state != "UNRESOLVED":
        return False
    section_value, _, _ = _field_value(member, FIELD_SECTION)
    if classify_steel_section(section_value).state == SECTION_STEEL:
        return True
    excluded = excluded_by_mark.get(member.mark)
    return bool(
        excluded is not None
        and any(classify_steel_section(section).state == SECTION_STEEL
                for section in excluded.sections))


def _packaged_members(
    geometry: MemberGeometryEvidenceSet,
    reconstruction: A006AssemblyReconstruction,
    supplemental: Mapping[tuple[str, str], SupplementalFieldEvidence],
    section_admissions: Mapping[str, Mapping[str, Any]] | None = None,
    member_evidence: Mapping[str, Mapping[str, Any]] | None = None,
) -> tuple[PackageMember, ...]:
    admitted_marks = {item.mark for item in reconstruction.member_evidence}
    evidence_by_mark = {item.mark: item for item in reconstruction.member_evidence}
    excluded_by_mark = {item.mark: item for item in reconstruction.excluded_members}
    members: list[PackageMember] = []
    for member in geometry.members:
        if not _is_steel_candidate(member, excluded_by_mark):
            # Non-steel and unclassifiable design marks are not fabrication members. They
            # are reported separately (with the reason) and are never given part drawings.
            continue
        admitted = member.mark in admitted_marks
        member_id = f"SS-M-{len(members) + 1:04d}"
        section_admission = (section_admissions or {}).get(member.mark)
        admission_section: str | None = None
        if section_admission is not None and section_admission.get(
                "decision") in ("ADMITTED", "ALREADY_ADMITTED"):
            admission_section = _text(section_admission.get("section"))
        values: dict[str, Any] = {}
        classifications: dict[str, str] = {}
        supplemental_ids: list[str] = []
        for name in (
                FIELD_SECTION, FIELD_MEMBER_TYPE, FIELD_LENGTH, FIELD_QUANTITY,
                FIELD_START, FIELD_END, FIELD_GRID_REFERENCE, FIELD_LEVEL,
                FIELD_ORIENTATION, FIELD_DETAIL_REFERENCE,
                FIELD_REVISION_APPLICABILITY):
            value, classification, _ = _field_value(member, name)
            values[name] = value
            classifications[name] = classification

        # The reconstruction's AGREED captured reading is a printed design fact too. The
        # M5 field projection reads explicit geometry observations only; where it has no
        # value, use the reconstruction's agreed row value, but never override M5 and only
        # when the row has at least one complete drawing/revision citation.
        agreed = evidence_by_mark.get(member.mark)
        if agreed is not None and any(
                citation.complete for citation in agreed.citations):
            for name, attribute in (
                    (FIELD_LENGTH, "length_mm"),
                    (FIELD_QUANTITY, "quantity"),
                    (FIELD_GRID_REFERENCE, "grid_reference"),
                    (FIELD_DETAIL_REFERENCE, "detail_reference")):
                if values.get(name) is not None:
                    continue
                captured = getattr(agreed, attribute, None)
                if captured is None:
                    continue
                values[name] = captured
                classifications[name] = CLASS_FACT

        grade: str | None = None
        grade_classification = CLASS_NOT_ESTABLISHED
        extra_grade = supplemental.get((member.mark, SUPPLEMENTAL_FIELD_GRADE))
        if extra_grade is not None:
            grade = str(extra_grade.value)
            grade_classification = extra_grade.classification
            supplemental_ids.append(extra_grade.evidence_id)
        values[SUPPLEMENTAL_FIELD_GRADE] = grade
        classifications[SUPPLEMENTAL_FIELD_GRADE] = grade_classification

        # M14 — an accepted recovered section is an admitted section FACT independent of
        # the member's overall admission state. The member can have an established section
        # and still be blocked for length, quantity and grade.
        if admission_section is not None:
            values[FIELD_SECTION] = admission_section
            classifications[FIELD_SECTION] = _text(
                section_admission.get("classification")) or CLASS_FACT

        # An unresolved design mark is retained as a candidate, but none of its captured
        # values is promoted to a package fact. The values remain visible with an
        # UNRESOLVED class and cannot support a drawing. An explicitly admitted M14 section
        # is the one exception: its evidence is separately reconciled and cited.
        if not admitted:
            classifications = {
                name: (CLASS_UNRESOLVED
                       if classification in _STEEL_CLASSIFICATIONS
                       and not (
                           name == FIELD_SECTION
                           and admission_section is not None)
                       else classification)
                for name, classification in classifications.items()}

        for name in (
                FIELD_LENGTH, FIELD_QUANTITY, FIELD_START, FIELD_END,
                FIELD_GRID_REFERENCE, FIELD_LEVEL, FIELD_ORIENTATION):
            extra = supplemental.get((member.mark, name))
            if extra is None:
                continue
            if values[name] is not None:
                # Never replace an admitted value. The conflict is surfaced by the
                # consistency gate; the admitted value stays.
                continue
            values[name] = extra.value
            classifications[name] = extra.classification
            supplemental_ids.append(extra.evidence_id)

        missing = tuple(sorted(
            name for name in _MEMBER_DRAWING_FIELDS
            if values.get(name) is None
            or classifications.get(name) not in _STEEL_CLASSIFICATIONS))
        status = OUTPUT_BLOCKED if missing else OUTPUT_GENERATED
        citations, source_ids = _member_citations(member, reconstruction)
        if section_admission is not None:
            for source in section_admission.get("sources") or ():
                if not isinstance(source, Mapping):
                    continue
                citation = _text(source.get("citation"))
                source_id = _text(source.get("source_id"))
                if citation is not None and citation not in citations:
                    citations = citations + (citation,)
                if source_id is not None and source_id not in source_ids:
                    source_ids = source_ids + (source_id,)
        for extra in supplemental.values():
            if extra.mark != member.mark:
                continue
            if extra.citation not in citations:
                citations = citations + (extra.citation,)
            if extra.source_id not in source_ids:
                source_ids = source_ids + (extra.source_id,)
        # M19 — merge the M14–M16 member-evidence citations and attach the integrated
        # evidence. Nothing here promotes an observation into an admitted field.
        evidence = (member_evidence or {}).get(member.mark) or {}
        for citation in evidence.get("citations") or ():
            if isinstance(citation, str) and citation not in citations:
                citations = citations + (citation,)
        for source_id in evidence.get("source_ids") or ():
            if isinstance(source_id, str) and source_id not in source_ids:
                source_ids = source_ids + (source_id,)
        members.append(PackageMember(
            member_id=member_id,
            source_mark=member.mark,
            section=values.get(FIELD_SECTION),
            candidate_sections=(
                tuple(excluded_by_mark[member.mark].sections)
                if not admitted and member.mark in excluded_by_mark else ()),
            member_type=values.get(FIELD_MEMBER_TYPE),
            grade=values.get(SUPPLEMENTAL_FIELD_GRADE),
            length_mm=values.get(FIELD_LENGTH),
            quantity=values.get(FIELD_QUANTITY),
            start=values.get(FIELD_START),
            end=values.get(FIELD_END),
            grid_reference=values.get(FIELD_GRID_REFERENCE),
            level=values.get(FIELD_LEVEL),
            orientation=values.get(FIELD_ORIENTATION),
            detail_reference=values.get(FIELD_DETAIL_REFERENCE),
            steel_state=member.steel_state,
            register_status=member.register_status,
            evidence_status=(
                EVIDENCE_ADMITTED if member.mark in admitted_marks
                else EVIDENCE_UNRESOLVED),
            field_classifications=classifications,
            citations=citations,
            source_ids=source_ids,
            supplemental_evidence_ids=tuple(supplemental_ids),
            observation_count=len(citations),
            package_status=(
                MEMBER_STATUS_AGREED if admitted else MEMBER_STATUS_UNRESOLVED),
            missing_fields=missing,
            part_drawing_status=status,
            assembly_ids=(),
            section_admission=(
                dict(section_admission)
                if section_admission is not None else None),
            section_profile=(
                dict(evidence["section_profile"])
                if evidence.get("section_profile") is not None else None),
            section_family=evidence.get("section_family"),
            section_profile_status=evidence.get("section_profile_status"),
            section_profile_classification=evidence.get(
                "section_profile_classification"),
            section_profile_complete=evidence.get("section_profile_complete"),
            section_profile_basis=evidence.get("section_profile_basis"),
            section_catalogue_reference=evidence.get(
                "section_catalogue_reference"),
            material_standard=(
                dict(evidence["material_standard"])
                if evidence.get("material_standard") is not None else None),
            occurrence_evidence=(
                dict(evidence["occurrence_evidence"])
                if evidence.get("occurrence_evidence") is not None else None),
            spatial_evidence=(
                dict(evidence["spatial_evidence"])
                if evidence.get("spatial_evidence") is not None else None),
            member_relationships=tuple(
                dict(item) for item in evidence.get("member_relationships") or ()),
            design_grouping=tuple(
                dict(item) for item in evidence.get("design_grouping") or ()),
            member_field_evidence={
                key: dict(value)
                for key, value in (
                    evidence.get("member_field_evidence") or {}).items()},
            evidence_confidence=dict(evidence.get("evidence_confidence") or {}),
            drawing_eligibility=dict(evidence.get("drawing_eligibility") or {}),
            unresolved_member_fields=tuple(
                evidence.get("unresolved_member_fields") or ()),
        ))
    return tuple(members)


def _excluded_members(
    geometry: MemberGeometryEvidenceSet,
    excluded_by_mark: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], ...]:
    """Design marks that are not fabrication steel members, with the reason preserved."""
    excluded_evidence = excluded_by_mark or {}
    excluded: list[dict[str, Any]] = []
    for member in geometry.members:
        if _is_steel_candidate(member, excluded_evidence):
            continue
        if member.steel_state == "COMPOSITE":
            reason = (
                "composite member; the structural-steel scope is not established by the "
                "design evidence.")
        elif member.steel_state == "NON_STEEL":
            reason = "classified as a non-steel design element."
        else:
            reason = (
                "the design evidence does not establish a steel section or member type; "
                "the mark is not a fabrication member.")
        excluded.append({
            "source_mark": member.mark,
            "steel_state": member.steel_state,
            "register_status": member.register_status,
            "reason": reason,
        })
    return tuple(excluded)


def _packaged_connections(
    reconstruction: A006AssemblyReconstruction,
    connection_evidence: Mapping[str, Mapping[str, Any]] | None = None,
) -> tuple[PackageConnection, ...]:
    connections: list[PackageConnection] = []
    for index, item in enumerate(reconstruction.connections, start=1):
        connection_id = f"SS-CX-{index:04d}"
        evidence = (connection_evidence or {}).get(connection_id) or {}
        applicability = {
            "ASSERTED_BY_MEMBER": "ASSERTED_BY_MEMBER",
            "MEMBER_NOT_A006": "MEMBER_NOT_IN_PACKAGE_ASSEMBLY",
            "NOT_ESTABLISHED": "NOT_ESTABLISHED",
        }.get(getattr(item, "a006_applicability", None), "NOT_ESTABLISHED")
        connections.append(PackageConnection(
            connection_id=connection_id,
            detail_reference=item.detail_reference,
            connection_type=item.connection_type,
            connects_members=item.connects_members,
            cited_by_marks=item.cited_by_marks,
            bolts=tuple(dict(raw) for raw in item.bolts),
            plates=tuple(dict(raw) for raw in item.plates),
            welds=tuple(dict(raw) for raw in item.welds),
            source_id=item.citation.source_id,
            citation=item.citation.citation,
            drawing_number=item.citation.drawing_number,
            revision=item.citation.revision,
            page_number=item.citation.page_number,
            assembly_applicability=applicability,
            evidence_classification=(
                CLASS_FACT if applicability == "ASSERTED_BY_MEMBER" else CLASS_INFERENCE
                if applicability == "MEMBER_NOT_IN_PACKAGE_ASSEMBLY"
                else CLASS_NOT_ESTABLISHED),
            package_status=(
                CONNECTION_STATUS_ASSERTED
                if applicability == "ASSERTED_BY_MEMBER"
                else CONNECTION_STATUS_UNRESOLVED),
            part_ids=(),
            confidence=getattr(item, "confidence", None),
            basis=getattr(item, "basis", None),
            statement=getattr(item, "statement", None),
            material_evidence=getattr(item, "material", None),
            evidence_status=evidence.get("evidence_status"),
            member_association_evidence=(
                dict(evidence["member_association_evidence"])
                if evidence.get("member_association_evidence") is not None else None),
            plate_evidence=tuple(
                dict(value) for value in evidence.get("plate_evidence") or ()),
            bolt_evidence=tuple(
                dict(value) for value in evidence.get("bolt_evidence") or ()),
            weld_evidence=tuple(
                dict(value) for value in evidence.get("weld_evidence") or ()),
            hole_evidence=tuple(
                dict(value) for value in evidence.get("hole_evidence") or ()),
            cross_revision_observations=tuple(
                dict(value) for value in
                evidence.get("cross_revision_observations") or ()),
            cross_sheet_observations=tuple(
                dict(value) for value in
                evidence.get("cross_sheet_observations") or ()),
            connection_field_evidence={
                key: dict(value)
                for key, value in (
                    evidence.get("connection_field_evidence") or {}).items()},
            unresolved_fields=tuple(
                evidence.get("unresolved_fields") or ()),
            drawing_eligibility=dict(
                evidence.get("drawing_eligibility") or {}),
            connection_blockers=tuple(
                evidence.get("connection_blockers") or ()),
        ))
    return tuple(connections)


def _component_record(item: Any) -> ComponentEvidence | None:
    return getattr(item, "record", None)


def _component_value(record: ComponentEvidence | None, name: str) -> Any:
    if record is None:
        return None
    evidence = getattr(record, name, None)
    if evidence is None or not getattr(evidence, "stated", False):
        return None
    return _json_safe(evidence.value)


def _component_weld_value(record: ComponentEvidence | None) -> Any:
    """Project a sourced WeldEvidence into the part's weld_evidence display field.

    `WeldEvidence` is not an `EvidenceValue`, so the generic `_component_value` helper
    returns None for it. The projection is opt-in so the M12 baseline output is unchanged;
    M13 enables it to put the recovered weld requirement on the part review drawing.
    """
    if record is None or record.weld_evidence is None:
        return None
    weld = record.weld_evidence
    return {
        "status": weld.status,
        "requirement": weld.requirement,
        "verbatim": weld.requirement,
        "source": (
            weld.source.as_dict() if weld.source is not None else None),
    }


def _component_role_for_part(
    *, plate_type: str | None, kind: str,
) -> str:
    text = f"{plate_type or ''} {kind or ''}".upper()
    if "CLEAT" in text:
        return "WEB_CLEAT"
    if "END PLATE" in text or kind == "END_PLATE":
        return "END_PLATE"
    if "BASE" in text:
        return "BASE_PLATE"
    if "TOP" in text:
        return "TOP_PLATE"
    if "CAP" in text:
        return "CAP_PLATE"
    if "STIFFENER" in text:
        return "STIFFENER"
    return "PLATE"


def _part_package_status(gate_c: Mapping[str, Any], gate_d: Mapping[str, Any]) -> str:
    if gate_d.get("allowed"):
        return PART_STATUS_FABRICATION_READY
    if gate_c.get("allowed"):
        return PART_STATUS_REVIEW_ELIGIBLE
    return PART_STATUS_BLOCKED


def _packaged_parts(
    inventory: DesignComponentInventory,
    connections: Sequence[PackageConnection],
    recoveries: Sequence[Any],
    *,
    project_weld_evidence: bool = False,
) -> tuple[PackagePart, ...]:
    by_citation: dict[tuple[Any, ...], list[str]] = {}
    for item in connections:
        key = (item.source_id, item.detail_reference, item.page_number)
        by_citation.setdefault(key, []).append(item.connection_id)
    recovery_by_component: dict[str, list[str]] = {}
    for recovery in recoveries:
        for component_id in getattr(recovery, "component_ids", ()) or ():
            recovery_by_component.setdefault(component_id, []).append(
                recovery.recovery_id)
    parts: list[PackagePart] = []
    for index, item in enumerate(inventory.components, start=1):
        record = _component_record(item)
        key = (item.citation.source_id, item.detail_reference,
               item.citation.page_number)
        parts.append(PackagePart(
            part_id=f"SS-PT-{index:04d}",
            source_component_id=item.component_id,
            detail_reference=item.detail_reference,
            plate_type=item.plate_type,
            kind=item.kind,
            component_role=_component_role_for_part(
                plate_type=item.plate_type, kind=item.kind),
            package_status=_part_package_status(item.gate_c, item.gate_d),
            outline_length_mm=_component_value(record, "outline_length_mm"),
            outline_width_mm=_component_value(record, "outline_width_mm"),
            outline_thickness_mm=_component_value(record, "outline_thickness_mm"),
            hole_count=_component_value(record, "hole_count"),
            hole_diameter_mm=_component_value(record, "hole_diameter_mm"),
            hole_centres_mm=_component_value(record, "hole_centres_mm"),
            bolt_quantity=_component_value(record, "bolt_quantity"),
            bolt_size=_component_value(record, "bolt_size"),
            bolt_grade=_component_value(record, "bolt_grade"),
            material_grade=_component_value(record, "material_grade"),
            quantity=_component_value(record, "quantity"),
            weld_evidence=(
                _component_weld_value(record)
                if project_weld_evidence else
                _component_value(record, "weld_evidence")),
            approval_status=getattr(record, "approval_status",
                                    APPROVAL_NOT_APPROVED),
            gate_a=dict(item.gate_a),
            gate_b=dict(item.gate_b),
            gate_c=dict(item.gate_c),
            gate_d=dict(item.gate_d),
            missing_fields=item.missing_fields,
            source_id=item.citation.source_id,
            citation=item.citation.citation,
            connection_ids=tuple(by_citation.get(key, ())),
            recovery_ids=tuple(recovery_by_component.get(item.component_id, ())),
            review_drawing_status=(
                OUTPUT_GENERATED if item.gate_c.get("allowed") else OUTPUT_BLOCKED),
            field_evidence_status=dict(
                getattr(item, "evidence_status_by_field", {}) or {}),
            unadmitted_evidence={
                key: dict(value)
                for key, value in (
                    getattr(item, "unadmitted_evidence", {}) or {}).items()},
            record=record,
        ))
    # Link each connection to its parts, preserving the same key.
    return tuple(parts)


def _recovery_overall_classification(recovery: Any) -> str:
    classes = {
        field.classification
        for field in getattr(recovery, "field_observations", ())}
    if CLASS_UNRESOLVED in classes:
        return CLASS_UNRESOLVED
    if CLASS_NOT_ESTABLISHED in classes and CLASS_FACT not in classes:
        return CLASS_NOT_ESTABLISHED
    if CLASS_INFERENCE in classes and CLASS_FACT not in classes:
        return CLASS_INFERENCE
    return CLASS_FACT


def _recovery_source(recovery: Any) -> tuple[str, str]:
    source = getattr(recovery, "source", None)
    return (
        getattr(source, "source_id", "") or "",
        getattr(source, "citation", "") or "",
    )


def _detail_from_subject(subject: str | None) -> str | None:
    if not isinstance(subject, str):
        return None
    match = re.search(r"\b\d{1,4}/[A-Za-z]\d{2,4}\b", subject)
    return match.group(0) if match else subject.strip() or None


def _candidate_role(recovery: Any) -> str:
    recovered = getattr(recovery, "recovered_evidence", {}) or {}
    text = " ".join((
        str(getattr(recovery, "subject", "") or ""),
        str(recovered.get("printed_text") or ""),
    )).upper()
    if "WEB CLEAT" in text:
        return "WEB_CLEAT"
    if "CLEAT" in text:
        return "CLEAT"
    if "END PLATE" in text or "END PL" in text:
        return "END_PLATE"
    return "COMPONENT"


def _recovered_fasteners_for_part(
    recovery: Any, part: PackagePart, matched_parts: Sequence[PackagePart],
) -> tuple[dict[str, Any], ...]:
    recovered = getattr(recovery, "recovered_evidence", {}) or {}
    groups = tuple(
        dict(item) for item in (recovered.get("fasteners") or ())
        if isinstance(item, Mapping))
    if len(groups) <= 1:
        return groups
    # 41/S101 prints a web cleat bolt group and a separate plate chemical-anchor
    # group. The printed text keeps them distinct; split by the part's own role.
    role = part.component_role.upper()
    descriptions = [
        str(item.get("description") or "").upper() for item in groups]
    if "CHEMSET" in " ".join(descriptions) or "CHEMICAL" in " ".join(descriptions):
        if "CLEAT" in role:
            selected = tuple(
                group for group, text in zip(groups, descriptions)
                if "CHEMSET" not in text and "CHEMICAL" not in text)
            if selected:
                return selected
        else:
            selected = tuple(
                group for group, text in zip(groups, descriptions)
                if "CHEMSET" in text or "CHEMICAL" in text)
            if selected:
                return selected
    # Deterministic fallback: the first printed group belongs to the first identity
    # and the second to the second identity. It is stated as a printed-order split.
    index = next(
        (position for position, item in enumerate(matched_parts)
         if item.part_id == part.part_id), 0)
    if index < len(groups):
        return (groups[index],)
    return groups


def _recovered_welds(recovery: Any) -> tuple[dict[str, Any], ...]:
    recovered = getattr(recovery, "recovered_evidence", {}) or {}
    return tuple(
        dict(item) for item in (recovered.get("welds") or ())
        if isinstance(item, Mapping))


def _component_separation(
    *,
    separation_id: str,
    detail_reference: str | None,
    recovery_id: str,
    matched_parts: Sequence[PackagePart],
    status: str,
    part_recoveries: Sequence[PartRecovery],
) -> ComponentSeparation:
    roles = {
        part.part_id: part.component_role for part in matched_parts}
    relationships: list[dict[str, Any]] = []
    for part in matched_parts:
        part_recovery = next(
            (item for item in part_recoveries
             if item.part_id == part.part_id and item.recovery_id == recovery_id),
            None)
        relationships.append({
            "part_id": part.part_id,
            "source_component_id": part.source_component_id,
            "component_role": part.component_role,
            "fasteners": [
                dict(item) for item in (
                    part_recovery.recovered_fasteners if part_recovery else ())],
            "evidence_status": (
                part_recovery.status if part_recovery else "NO_PART_RECOVERY"),
        })
    if status == COMPONENT_SEPARATION_PHYSICAL_COUNT_UNRESOLVED:
        statement = (
            "The detail prints two 250x10 plate callouts. They are retained as two "
            "distinct SteelSpec component identities, but the physical plate count is "
            "UNRESOLVED; no count is chosen and no member association is invented.")
    else:
        statement = (
            "The detail prints two distinct physical components. Each has its own "
            "SteelSpec part identity and its own recovered fastener relationship; no "
            "fastener group is merged across the two parts.")
    return ComponentSeparation(
        separation_id=separation_id,
        detail_reference=detail_reference,
        source_component_ids=tuple(
            part.source_component_id for part in matched_parts),
        part_ids=tuple(part.part_id for part in matched_parts),
        status=status,
        component_roles=roles,
        fastener_relationships=tuple(relationships),
        statement=statement,
    )


def _recovery_model(
    recoveries: Sequence[Any],
    parts: Sequence[PackagePart],
    members: Sequence[PackageMember],
    *,
    superseded_candidate_recovery_ids: Sequence[str] = (),
) -> dict[str, Any]:
    """Represent every recovery in the package model, with per-identity links."""
    parts_by_component = {part.source_component_id: part for part in parts}
    parts_by_detail: dict[str, list[PackagePart]] = {}
    for part in parts:
        if part.detail_reference:
            parts_by_detail.setdefault(part.detail_reference, []).append(part)

    part_recoveries: list[PartRecovery] = []
    candidates: list[AdditionalComponentCandidate] = []
    additional: list[AdditionalEvidenceRecord] = []
    separations: list[ComponentSeparation] = []
    targets: dict[str, list[dict[str, Any]]] = {}
    statuses: dict[str, str] = {}
    unmatched: dict[str, tuple[str, ...]] = {}
    superseded_ids = frozenset(superseded_candidate_recovery_ids)
    candidate_number = 0

    for recovery in recoveries:
        recovery_id = recovery.recovery_id
        subject_type = recovery.subject_type
        source_id, citation = _recovery_source(recovery)
        confidence = recovery.confidence
        classification = _recovery_overall_classification(recovery)
        fields = tuple(
            field.as_mapping() for field in recovery.field_observations)
        recovered = dict(recovery.recovered_evidence or {})
        targets.setdefault(recovery_id, [])

        if subject_type == "EXISTING_COMPONENT":
            matched = tuple(
                parts_by_component[component_id]
                for component_id in recovery.component_ids
                if component_id in parts_by_component)
            missing = tuple(
                component_id for component_id in recovery.component_ids
                if component_id not in parts_by_component)
            if missing:
                unmatched[recovery_id] = missing
                for component_id in missing:
                    targets[recovery_id].append({
                        "target_type": "UNMATCHED_COMPONENT",
                        "target_id": component_id,
                        "source_component_id": component_id,
                        "relationship": RECOVERY_STATUS_UNMATCHED,
                    })
            if not matched:
                statuses[recovery_id] = RECOVERY_STATUS_UNMATCHED
                continue
            detail = _detail_from_subject(recovery.subject)
            status = RECOVERY_STATUS_ATTACHED
            if len(matched) > 1:
                status = (
                    RECOVERY_STATUS_GROUPED_UNRESOLVED
                    if (detail or "").upper() == "26/S101"
                    else RECOVERY_STATUS_SEPARATED)
            if confidence != "HIGH":
                status = RECOVERY_STATUS_NOT_PROMOTED
            statuses[recovery_id] = status
            for part in matched:
                fasteners = _recovered_fasteners_for_part(
                    recovery, part, matched)
                part_recoveries.append(PartRecovery(
                    part_recovery_id=(
                        f"SS-PR-{len(part_recoveries) + 1:04d}"),
                    recovery_id=recovery_id,
                    part_id=part.part_id,
                    source_component_id=part.source_component_id,
                    component_role=part.component_role,
                    status=status,
                    field_recoveries=fields,
                    m4_original_values={
                        "source_component_id": part.source_component_id,
                        "plate_type": part.plate_type,
                        "kind": part.kind,
                        "component_role": part.component_role,
                        "outline_length_mm": part.outline_length_mm,
                        "outline_width_mm": part.outline_width_mm,
                        "outline_thickness_mm": part.outline_thickness_mm,
                        "bolt_quantity": part.bolt_quantity,
                        "bolt_size": part.bolt_size,
                        "bolt_grade": part.bolt_grade,
                        "material_grade": part.material_grade,
                        "quantity": part.quantity,
                        "weld_evidence": part.weld_evidence,
                        "approval_status": part.approval_status,
                    },
                    original_values=dict(recovery.original_record or {}),
                    recovered_evidence=recovered,
                    recovered_fasteners=fasteners,
                    recovered_welds=_recovered_welds(recovery),
                    confidence=confidence,
                    classification=classification,
                    source_id=source_id,
                    citation=citation,
                    statement=(
                        "Recovered values are retained separately beside the M4 "
                        "original. They are not written into the admitted part fields."),
                ))
                targets[recovery_id].append({
                    "target_type": "PART",
                    "target_id": part.part_id,
                    "source_component_id": part.source_component_id,
                    "relationship": status,
                })
            if len(matched) > 1:
                separation_status = (
                    COMPONENT_SEPARATION_PHYSICAL_COUNT_UNRESOLVED
                    if (detail or "").upper() == "26/S101"
                    else COMPONENT_SEPARATION_SEPARATED)
                separations.append(_component_separation(
                    separation_id=f"SS-CS-{len(separations) + 1:04d}",
                    detail_reference=detail,
                    recovery_id=recovery_id,
                    matched_parts=matched,
                    status=separation_status,
                    part_recoveries=part_recoveries,
                ))
            continue

        if subject_type == "ADDITIONAL_COMPONENT":
            detail = _detail_from_subject(recovery.subject)
            dimensions = tuple(recovered.get("dimensions_as_printed") or ())
            fasteners = tuple(
                dict(item) for item in (recovered.get("fasteners") or ())
                if isinstance(item, Mapping))
            welds = _recovered_welds(recovery)
            candidate_number += 1
            is_superseded = recovery_id in superseded_ids
            candidate = AdditionalComponentCandidate(
                candidate_id=f"SS-PC-{candidate_number:04d}",
                recovery_id=recovery_id,
                subject=recovery.subject,
                detail_reference=detail,
                component_role=_candidate_role(recovery),
                printed_dimensions=dimensions,
                fasteners=fasteners,
                welds=welds,
                recovered_evidence=recovered,
                confidence=confidence,
                classification=classification,
                source_id=source_id,
                citation=citation,
                package_status=(
                    SUPERSEDED_CANDIDATE_STATUS if is_superseded
                    else PART_CANDIDATE_STATUS),
                missing_fields=(
                    "component_admission", "plate_outline_axis", "hole_count",
                    "hole_diameter_mm", "hole_centres_mm", "material_grade",
                    "quantity", "weld_evidence", "approval_evidence",
                    "fabrication_mark"),
                statement=(
                    "ADDITIONAL_COMPONENT recovery is already represented by an admitted "
                    "part; it is preserved as a superseded recovery and is not an active "
                    "candidate or a second part."
                    if is_superseded else
                    "ADDITIONAL_COMPONENT proposal represented as a SteelSpec part "
                    "candidate. It is not an admitted part, has no Gate A-D verdict "
                    "and is never fabrication-ready."),
            )
            if is_superseded:
                statuses[recovery_id] = SUPERSEDED_CANDIDATE_STATUS
                targets[recovery_id].append({
                    "target_type": "SUPERSEDED_PART_CANDIDATE",
                    "target_id": candidate.candidate_id,
                    "source_component_id": None,
                    "relationship": SUPERSEDED_CANDIDATE_STATUS,
                })
                continue
            candidates.append(candidate)
            statuses[recovery_id] = RECOVERY_STATUS_CANDIDATE
            targets[recovery_id].append({
                "target_type": "PART_CANDIDATE",
                "target_id": candidate.candidate_id,
                "source_component_id": None,
                "relationship": RECOVERY_STATUS_CANDIDATE,
            })
            continue

        # ADDITIONAL_EVIDENCE — retained as evidence, never an automatic part.
        detail = _detail_from_subject(recovery.subject)
        related_parts = tuple(parts_by_detail.get(detail or "", ()))
        printed_text = str(recovered.get("printed_text") or "")
        related_marks = tuple(sorted({
            member.source_mark
            for member in members
            if member.section and member.section in printed_text
        }))
        evidence_record = AdditionalEvidenceRecord(
            evidence_id=f"SS-AE-{len(additional) + 1:04d}",
            recovery_id=recovery_id,
            subject=recovery.subject,
            detail_reference=detail,
            related_part_ids=tuple(part.part_id for part in related_parts),
            related_member_marks=related_marks,
            field_recoveries=fields,
            recovered_evidence=recovered,
            confidence=confidence,
            classification=classification,
            source_id=source_id,
            citation=citation,
            package_status=ADDITIONAL_EVIDENCE_STATUS,
            statement=(
                "ADDITIONAL_EVIDENCE retained as design evidence. It is not promoted "
                "to a physical part; classifying it as a component remains an "
                "engineering decision."),
        )
        additional.append(evidence_record)
        statuses[recovery_id] = RECOVERY_STATUS_ADDITIONAL_EVIDENCE
        targets[recovery_id].append({
            "target_type": "ADDITIONAL_EVIDENCE",
            "target_id": evidence_record.evidence_id,
            "source_component_id": None,
            "relationship": RECOVERY_STATUS_ADDITIONAL_EVIDENCE,
        })
        for part in related_parts:
            targets[recovery_id].append({
                "target_type": "PART_EVIDENCE",
                "target_id": part.part_id,
                "source_component_id": part.source_component_id,
                "relationship": "EVIDENCE_FOR_PART",
            })
        for mark in related_marks:
            targets[recovery_id].append({
                "target_type": "MEMBER_EVIDENCE",
                "target_id": mark,
                "source_component_id": None,
                "relationship": "EVIDENCE_FOR_MEMBER",
            })
        if not related_parts and not related_marks:
            targets[recovery_id].append({
                "target_type": "EVIDENCE_ONLY",
                "target_id": evidence_record.evidence_id,
                "source_component_id": None,
                "relationship": "NO_PART_OR_MEMBER_TARGET",
            })

    return {
        "part_recoveries": tuple(part_recoveries),
        "part_candidates": tuple(candidates),
        "additional_evidence": tuple(additional),
        "component_separations": tuple(separations),
        "targets": {key: tuple(value) for key, value in targets.items()},
        "statuses": statuses,
        "unmatched": unmatched,
    }


def _assigned_assembly_ids(
    members: Sequence[PackageMember],
    reconstruction: A006AssemblyReconstruction,
) -> tuple[dict[str, tuple[str, ...]], tuple[PackageAssembly, ...],
           list[UnresolvedRecord]]:
    references_by_mark: dict[str, set[str]] = {}
    for item in reconstruction.member_evidence:
        for reference in item.assembly_references:
            if _text(reference):
                references_by_mark.setdefault(item.mark, set()).add(reference)
    unresolved: list[UnresolvedRecord] = []
    package_marks = {member.source_mark for member in members}
    references_by_mark = {
        mark: refs for mark, refs in references_by_mark.items()
        if mark in package_marks}
    references: list[str] = []
    for value in sorted({ref for refs in references_by_mark.values() for ref in refs}):
        if _PROHIBITED_REFERENCE.search(value):
            unresolved.append(UnresolvedRecord(
                code="PROHIBITED_ASSEMBLY_REFERENCE_IGNORED",
                severity=SEVERITY_CRITICAL,
                category="SOURCE",
                subject=value,
                statement=(
                    f"design evidence names {value!r}, an A006/fabricator/comparison "
                    "identifier. It is never used as a SteelSpec assembly."),
                required_action=(
                    "Confirm the design assembly grouping with the engineer; do not "
                    "substitute a fabricator assembly."),
                classification=CLASS_UNRESOLVED,
            ))
            continue
        references.append(value)

    by_mark = {member.source_mark: member.member_id for member in members}
    membership: dict[str, list[str]] = {}
    assemblies: list[PackageAssembly] = []
    for index, reference in enumerate(references, start=1):
        marks = tuple(sorted(
            mark for mark, refs in references_by_mark.items() if reference in refs))
        member_ids = tuple(by_mark[mark] for mark in marks if mark in by_mark)
        complete = sum(
            1 for member in members
            if member.source_mark in marks and member.part_drawing_status == OUTPUT_GENERATED)
        assembly_id = f"SS-ASM-{index:04d}"
        blockers = (
            "assembly placement/orientation is not established by design evidence; "
            "an assembly drawing cannot be generated.",
        )
        for mark in marks:
            membership.setdefault(mark, []).append(assembly_id)
        assemblies.append(PackageAssembly(
            assembly_id=assembly_id,
            source_reference=reference,
            member_ids=member_ids,
            source_marks=marks,
            complete_member_count=complete,
            drawing_status=OUTPUT_BLOCKED,
            drawing_blockers=blockers,
        ))
    return (
        {mark: tuple(ids) for mark, ids in membership.items()},
        tuple(assemblies),
        unresolved,
    )


def _assembly_schedules(
    assemblies: Sequence[PackageAssembly],
    members: Sequence[PackageMember],
) -> dict[str, AssemblySchedule]:
    by_id = {member.member_id: member for member in members}
    schedules: dict[str, AssemblySchedule] = {}
    for assembly in assemblies:
        rows: list[AssemblyScheduleRow] = []
        for member_id in assembly.member_ids:
            member = by_id.get(member_id)
            if member is None:
                continue
            rows.append(AssemblyScheduleRow(
                mark=member.source_mark,
                section=member.section,
                length_mm=member.length_mm,
                quantity=member.quantity,
                grade=member.grade or "NOT SPECIFIED",
                membership_state=ASSEMBLY_MEMBERSHIP_EXPLICIT,
                membership_reason=MEMBERSHIP_EXPLICIT_STATEMENT,
                stated_assemblies=(assembly.source_reference,),
                statements=member.citations,
                conflicts=(),
                unit_weight_kg_per_m=None,
                total_weight_kg=None,
            ))
        if not rows:
            state = ASSEMBLY_SCHEDULE_EMPTY
        elif all(row.trustworthy for row in rows):
            state = ASSEMBLY_SCHEDULE_COMPLETE
        else:
            state = ASSEMBLY_SCHEDULE_CONFLICTED
        schedules[assembly.assembly_id] = AssemblySchedule(
            assembly_reference=assembly.source_reference,
            rows=tuple(rows),
            state=state,
        )
    return schedules


def _schedules(
    members: Sequence[PackageMember],
    parts: Sequence[PackagePart],
    connections: Sequence[PackageConnection],
) -> dict[str, tuple[dict[str, Any], ...]]:
    member_rows = tuple({
        "member_id": member.member_id,
        "source_mark": member.source_mark,
        "section": member.section,
        "section_family": member.section_family,
        "section_profile": (
            dict(member.section_profile)
            if member.section_profile is not None else None),
        "section_profile_status": member.section_profile_status,
        "section_profile_classification": member.section_profile_classification,
        "section_profile_complete": member.section_profile_complete,
        "section_profile_basis": member.section_profile_basis,
        "section_catalogue_reference": member.section_catalogue_reference,
        "member_type": member.member_type,
        "grade": member.grade,
        "material_standard": (
            dict(member.material_standard)
            if member.material_standard is not None else None),
        "length_mm": member.length_mm,
        "quantity": member.quantity,
        "occurrence_evidence": (
            dict(member.occurrence_evidence)
            if member.occurrence_evidence is not None else None),
        "spatial_evidence": (
            dict(member.spatial_evidence)
            if member.spatial_evidence is not None else None),
        "member_relationships": [
            dict(item) for item in member.member_relationships],
        "design_grouping": [dict(item) for item in member.design_grouping],
        "member_field_evidence": {
            key: dict(value)
            for key, value in member.member_field_evidence.items()},
        "evidence_confidence": dict(member.evidence_confidence),
        "drawing_eligibility": dict(member.drawing_eligibility),
        "unresolved_member_fields": list(member.unresolved_member_fields),
        "grid_reference": member.grid_reference,
        "level": member.level,
        "orientation": member.orientation,
        "detail_reference": member.detail_reference,
        "steel_state": member.steel_state,
        "evidence_status": member.evidence_status,
        "part_drawing_status": member.part_drawing_status,
        "evidence_classes": dict(member.field_classifications),
        "citations": list(member.citations),
        "source_ids": list(member.source_ids),
        "section_admission": (
            dict(member.section_admission)
            if member.section_admission is not None else None),
    } for member in members)
    plate_rows = tuple({
        "part_id": part.part_id,
        "source_component_id": part.source_component_id,
        "detail_reference": part.detail_reference,
        "kind": part.kind,
        "plate_type": part.plate_type,
        "length_mm": part.outline_length_mm,
        "width_mm": part.outline_width_mm,
        "thickness_mm": part.outline_thickness_mm,
        "quantity": part.quantity,
        "material_grade": part.material_grade,
        "approval_status": part.approval_status,
        "gate_c_allowed": bool(part.gate_c.get("allowed")),
        "gate_d_allowed": bool(part.gate_d.get("allowed")),
        "missing_fields": list(part.missing_fields),
        "citation": part.citation,
    } for part in parts)
    bolt_rows: list[dict[str, Any]] = []
    weld_rows: list[dict[str, Any]] = []
    for connection in connections:
        if connection.bolts:
            bolt_rows.append({
                "connection_id": connection.connection_id,
                "detail_reference": connection.detail_reference,
                "bolts": [dict(item) for item in connection.bolts],
                "scope": "connection-level; plate-to-bolt association is not printed",
                "citation": connection.citation,
            })
        if connection.welds:
            weld_rows.append({
                "connection_id": connection.connection_id,
                "detail_reference": connection.detail_reference,
                "welds": [dict(item) for item in connection.welds],
                "citation": connection.citation,
            })
    material_rows: list[dict[str, Any]] = []
    for member in members:
        material_rows.append({
            "subject_id": member.member_id,
            "subject": member.source_mark,
            "kind": "MEMBER",
            "grade": member.grade or "NOT ESTABLISHED",
            "classification": member.field_classifications.get(
                SUPPLEMENTAL_FIELD_GRADE, CLASS_NOT_ESTABLISHED),
            "citation": "; ".join(member.citations) or None,
        })
    for part in parts:
        material_rows.append({
            "subject_id": part.part_id,
            "subject": part.source_component_id,
            "kind": "PART",
            "grade": part.material_grade or "NOT ESTABLISHED",
            "classification": (
                CLASS_FACT if part.material_grade is not None
                else CLASS_NOT_ESTABLISHED),
            "citation": part.citation,
        })
    return {
        "member_schedule": member_rows,
        "plate_schedule": plate_rows,
        "bolt_schedule": tuple(bolt_rows),
        "weld_schedule": tuple(weld_rows),
        "material_schedule": tuple(material_rows),
    }


def _member_value_for_field(member: PackageMember, field: str) -> Any:
    return {
        FIELD_SECTION: member.section,
        FIELD_MEMBER_TYPE: member.member_type,
        FIELD_LENGTH: member.length_mm,
        FIELD_QUANTITY: member.quantity,
        FIELD_START: member.start,
        FIELD_END: member.end,
        FIELD_GRID_REFERENCE: member.grid_reference,
        FIELD_LEVEL: member.level,
        FIELD_ORIENTATION: member.orientation,
        FIELD_DETAIL_REFERENCE: member.detail_reference,
        SUPPLEMENTAL_FIELD_GRADE: member.grade,
    }.get(field)


def _unresolved(
    reconstruction: A006AssemblyReconstruction,
    geometry: MemberGeometryEvidenceSet,
    parts: Sequence[PackagePart],
    assemblies: Sequence[PackageAssembly],
    members: Sequence[PackageMember],
    recoveries: Sequence[Any],
    part_recoveries: Sequence[PartRecovery],
    part_candidates: Sequence[AdditionalComponentCandidate],
    additional_evidence: Sequence[AdditionalEvidenceRecord],
    component_separations: Sequence[ComponentSeparation],
    source_records: Sequence[SourceRecord],
    unmatched: Mapping[str, Sequence[str]],
    supplemental: Sequence[SupplementalFieldEvidence],
) -> tuple[UnresolvedRecord, ...]:
    records: list[UnresolvedRecord] = []
    for item in reconstruction.unresolved:
        code = _PACKAGE_UNRESOLVED_CODES.get(item.code, item.code)
        severity = (
            SEVERITY_CRITICAL
            if code in {
                "ASSEMBLY_MEMBERSHIP_NOT_ASSERTED",
                "REVISION_APPLICABILITY_UNRESOLVED"}
            else SEVERITY_BLOCKING)
        records.append(UnresolvedRecord(
            code=code,
            severity=severity,
            category="SOURCE" if "SOURCE" in item.code or "REVISION" in item.code
            else "MEMBER",
            subject=None,
            statement=item.statement,
            required_action=(
                "Obtain the design information; do not derive it from scale, proximity "
                "or fabrication material."),
            affected_ids=tuple(item.marks),
            sources=tuple(item.sources),
        ))
    for blocker in geometry.blockers:
        records.append(UnresolvedRecord(
            code=blocker["code"],
            severity=SEVERITY_CRITICAL if "LENGTH" in blocker["code"]
            or "POSITION" in blocker["code"] else SEVERITY_BLOCKING,
            category="MEMBER_GEOMETRY",
            subject=None,
            statement=blocker["statement"],
            required_action=(
                "Provide an explicit design dimension, schedule value or complete "
                "member-assigned dimension chain."),
        ))
    for member in members:
        if member.part_drawing_status == OUTPUT_BLOCKED:
            records.append(UnresolvedRecord(
                code="MEMBER_PART_DRAWING_BLOCKED",
                severity=SEVERITY_BLOCKING,
                category="MEMBER_GEOMETRY",
                subject=member.source_mark,
                statement=(
                    f"{member.member_id} ({member.source_mark}) lacks "
                    f"{', '.join(member.missing_fields)}; no member part drawing is "
                    "generated."),
                required_action=(
                    "Supply the missing design values as cited design evidence."),
                affected_ids=(member.member_id,),
                classification=CLASS_NOT_ESTABLISHED,
                sources=member.citations,
            ))
    for part in parts:
        if part.gate_d.get("allowed"):
            continue
        critical = tuple(
            field for field in part.missing_fields if field in _CRITICAL_PART_FIELDS)
        records.append(UnresolvedRecord(
            code="PART_FABRICATION_EVIDENCE_INCOMPLETE",
            severity=SEVERITY_CRITICAL if critical else SEVERITY_BLOCKING,
            category="PART",
            subject=part.source_component_id,
            statement=(
                f"{part.part_id} ({part.source_component_id}) fails the existing Gate D; "
                f"missing: {', '.join(part.missing_fields) or 'see gate'}."),
            required_action=(
                "Supply hole data, material grade, quantity, weld/NO_WELD evidence, "
                "engineering approval and a SteelSpec fabrication mark."),
            affected_ids=(part.part_id,),
            classification=CLASS_UNRESOLVED,
            sources=(part.citation,),
        ))
        if part.review_drawing_status == OUTPUT_BLOCKED:
            records.append(UnresolvedRecord(
                code="PART_REVIEW_DRAWING_BLOCKED",
                severity=SEVERITY_BLOCKING,
                category="PART_GEOMETRY",
                subject=part.source_component_id,
                statement=(
                    f"{part.part_id} ({part.source_component_id}) has an incomplete "
                    "outline; a review drawing is refused."),
                required_action=(
                    "Obtain the missing printed outline dimension(s)."),
                affected_ids=(part.part_id,),
                classification=CLASS_NOT_ESTABLISHED,
                sources=(part.citation,),
            ))
    for assembly in assemblies:
        records.append(UnresolvedRecord(
            code="ASSEMBLY_PLACEMENT_NOT_ESTABLISHED",
            severity=SEVERITY_CRITICAL,
            category="ASSEMBLY",
            subject=assembly.source_reference,
            statement=(
                f"{assembly.assembly_id} groups {len(assembly.member_ids)} member(s) by an "
                "explicit design reference, but no member position/orientation is stated; "
                "no assembly drawing is generated."),
            required_action=(
                "Provide explicit member positions/orientations in a declared project "
                "coordinate frame."),
            affected_ids=(assembly.assembly_id,),
            classification=CLASS_NOT_ESTABLISHED,
        ))
    for recovery in recoveries:
        recovery_id = getattr(recovery, "recovery_id", None)
        if not getattr(recovery, "original_preserved", False):
            records.append(UnresolvedRecord(
                code="RECOVERY_ORIGINAL_NOT_PRESERVED",
                severity=SEVERITY_CRITICAL,
                category="SOURCE",
                subject=recovery_id,
                statement=(
                    "a recovered evidence record does not preserve its original; it is "
                    "not used."),
                required_action="Re-issue the recovery with its original retained.",
            ))
            continue
        subject_type = getattr(recovery, "subject_type", None)
        confidence = getattr(recovery, "confidence", None)
        severity = (
            SEVERITY_BLOCKING
            if subject_type == "ADDITIONAL_COMPONENT"
            else SEVERITY_INFORMATIONAL)
        records.append(UnresolvedRecord(
            code="RECOVERY_REPRESENTED_IN_PACKAGE",
            severity=severity,
            category="RECOVERY",
            subject=recovery_id,
            statement=(
                f"{recovery_id} ({subject_type}, confidence {confidence}) is represented "
                "in the package model with its original, recovered values, source "
                "citation and classification retained."),
            required_action=(
                "Retain the recovery record with the package; it never becomes a "
                "fabrication fact without the required evidence and approval."),
            affected_ids=(recovery_id,),
            classification=_recovery_overall_classification(recovery),
            sources=(
                getattr(getattr(recovery, "source", None), "citation", "") or "",),
        ))
        if (subject_type == "ADDITIONAL_COMPONENT"
                and recovery_id in {
                    candidate.recovery_id for candidate in part_candidates}):
            records.append(UnresolvedRecord(
                code="ADDITIONAL_COMPONENT_CANDIDATE_NOT_ADMITTED",
                severity=SEVERITY_BLOCKING,
                category="PART",
                subject=getattr(recovery, "subject", None),
                statement=(
                    f"{recovery_id} is represented as a SteelSpec part candidate. It is "
                    "not an admitted part and has no Gate A-D verdict."),
                required_action=(
                    "Confirm the physical component and provide its complete design "
                    "geometry, material, quantity and approval."),
                affected_ids=(recovery_id,),
                classification=CLASS_UNRESOLVED,
            ))
        if subject_type == "ADDITIONAL_EVIDENCE":
            records.append(UnresolvedRecord(
                code="ADDITIONAL_EVIDENCE_RETAINED_NOT_A_COMPONENT",
                severity=SEVERITY_INFORMATIONAL,
                category="EVIDENCE",
                subject=getattr(recovery, "subject", None),
                statement=(
                    f"{recovery_id} is retained as design evidence. It is not promoted "
                    "to a physical part; its component classification remains an "
                    "engineering decision."),
                required_action=(
                    "Decide whether the evidence describes a separate fabricable "
                    "component; do not infer a part from the evidence alone."),
                affected_ids=(recovery_id,),
                classification=CLASS_UNRESOLVED,
            ))
        if confidence in ("MEDIUM", "LOW", "UNRESOLVED"):
            records.append(UnresolvedRecord(
                code="RECOVERED_EVIDENCE_NOT_PROMOTED",
                severity=SEVERITY_BLOCKING,
                category="SOURCE",
                subject=getattr(recovery, "subject", None),
                statement=(
                    f"{recovery_id} carries {confidence} confidence; it is not promoted "
                    "to a package fact."),
                required_action="Obtain engineer/reviewer confirmation.",
                affected_ids=tuple(getattr(recovery, "component_ids", ()) or ()),
                classification=CLASS_UNRESOLVED,
            ))
    for recovery_id, component_ids in unmatched.items():
        records.append(UnresolvedRecord(
            code="UNMATCHED_RECOVERY_COMPONENT",
            severity=SEVERITY_BLOCKING,
            category="RECOVERY",
            subject=recovery_id,
            statement=(
                f"{recovery_id} names original component(s) {list(component_ids)} that "
                "are not present in the admitted M4 part inventory. The recovery is "
                "retained but cannot be attached to a part."),
            required_action=(
                "Confirm the original component identity before attaching the "
                "recovery."),
            affected_ids=(recovery_id, *component_ids),
            classification=CLASS_UNRESOLVED,
        ))
    for separation in component_separations:
        if separation.status == COMPONENT_SEPARATION_PHYSICAL_COUNT_UNRESOLVED:
            records.append(UnresolvedRecord(
                code="COMPONENT_PHYSICAL_COUNT_UNRESOLVED",
                severity=SEVERITY_BLOCKING,
                category="PART",
                subject=separation.detail_reference,
                statement=separation.statement,
                required_action=(
                    "Confirm whether the printed callouts are two physical plates and "
                    "provide their quantities; no count is chosen."),
                affected_ids=tuple(separation.part_ids),
                classification=CLASS_UNRESOLVED,
            ))
        else:
            records.append(UnresolvedRecord(
                code="COMPONENT_IDENTITIES_SEPARATED",
                severity=SEVERITY_INFORMATIONAL,
                category="PART",
                subject=separation.detail_reference,
                statement=separation.statement,
                required_action=(
                    "Retain the separate identities and their own fastener evidence."),
                affected_ids=tuple(separation.part_ids),
                classification=CLASS_FACT,
            ))
    for source in source_records:
        if source.included:
            continue
        records.append(UnresolvedRecord(
            code="SOURCE_RECORD_EXCLUDED",
            severity=SEVERITY_INFORMATIONAL,
            category="SOURCE",
            subject=source.source_id or source.document_id or "UNREGISTERED_SOURCE",
            statement=(
                f"source record excluded: {source.exclusion_code}; "
                f"{source.exclusion_statement}"),
            required_action=(
                "Retain the exclusion. An excluded source is never used for "
                "generation."),
            classification=CLASS_UNRESOLVED,
        ))
    included_revisions = {
        source.revision_label for source in source_records
        if source.included and source.revision_label}
    if len(included_revisions) > 1:
        records.append(UnresolvedRecord(
            code="REVISION_APPLICABILITY_UNRESOLVED",
            severity=SEVERITY_CRITICAL,
            category="SOURCE",
            subject=None,
            statement=(
                "the included design sources carry different issue/revision labels "
                f"{sorted(included_revisions)}. Which revision governs the package is "
                "not resolved, and no revision is preferred."),
            required_action=(
                "Confirm the governing revision/applicability with the engineer for "
                "each design source."),
            classification=CLASS_UNRESOLVED,
            sources=tuple(sorted(
                source.source_id or "" for source in source_records
                if source.included)),
        ))
    for item in supplemental:
        member = next(
            (candidate for candidate in members
             if candidate.source_mark == item.mark), None)
        if member is not None:
            current = _member_value_for_field(member, item.field)
            if current is not None and current != item.value:
                records.append(UnresolvedRecord(
                    code="SUPPLEMENTAL_VALUE_CONFLICTS_WITH_ADMITTED_VALUE",
                    severity=SEVERITY_CRITICAL,
                    category="MEMBER_GEOMETRY",
                    subject=item.mark,
                    statement=(
                        f"{item.evidence_id} states {item.field}={item.value!r}, but the "
                        f"admitted value is {current!r}. The admitted value is preserved; "
                        "the conflict is not resolved by replacement."),
                    required_action=(
                        "Resolve the conflict with the engineer; do not overwrite the "
                        "admitted value."),
                    affected_ids=(member.member_id,),
                    classification=CLASS_UNRESOLVED,
                    sources=(item.citation,),
                ))
                continue
        records.append(UnresolvedRecord(
            code="SUPPLEMENTAL_DESIGN_VALUE",
            severity=SEVERITY_INFORMATIONAL,
            category="MEMBER_GEOMETRY",
            subject=item.mark,
            statement=(
                f"{item.field}={item.value!r} was supplied as {item.classification} "
                f"evidence by {item.evidence_id}; it is cited, not inferred."),
            required_action="Retain the cited source with the package.",
            classification=item.classification,
            sources=(item.citation,),
        ))
    records.append(UnresolvedRecord(
        code="ENGINEERING_APPROVAL_ABSENT",
        severity=SEVERITY_CRITICAL,
        category="APPROVAL",
        subject=None,
        statement=(
            "no structured engineering approval exists for any member, connection or "
            "part; Gate D refuses every part and the package is not released."),
        required_action=(
            "Obtain the engineer's structured approval of the design and connection "
            "details; a source citation is not an approval."),
        classification="ENGINEERING_APPROVAL_REQUIRED",
    ))
    records.append(UnresolvedRecord(
        code="FABRICATION_MARK_ASSIGNMENT_PENDING",
        severity=SEVERITY_BLOCKING,
        category="IDENTITY",
        subject=None,
        statement=(
            "SteelSpec has assigned independent package/member/part identities, but no "
            "fabrication mark is approved. The identities are traceability labels, not "
            "fabrication marks."),
        required_action=(
            "Approve the SteelSpec mark structure and issue fabrication marks only after "
            "the engineering evidence is complete."),
        classification=CLASS_NOT_ESTABLISHED,
    ))
    # De-duplicate by (code, subject, statement) while preserving order.
    unique: list[UnresolvedRecord] = []
    seen: set[tuple[Any, ...]] = set()
    for record in records:
        key = (record.code, record.subject, record.statement)
        if key in seen:
            continue
        seen.add(key)
        unique.append(record)
    return tuple(unique)


def _gates(
    identity: PackageIdentity,
    members: Sequence[PackageMember],
    parts: Sequence[PackagePart],
    connections: Sequence[PackageConnection],
    assemblies: Sequence[PackageAssembly],
    unresolved: Sequence[UnresolvedRecord],
    registry: SourceRegistry,
    *,
    recoveries: Sequence[Any],
    recovery_links: Sequence[RecoveryLink],
    part_recoveries: Sequence[PartRecovery],
    part_candidates: Sequence[AdditionalComponentCandidate],
    additional_evidence: Sequence[AdditionalEvidenceRecord],
    component_separations: Sequence[ComponentSeparation],
    source_records: Sequence[SourceRecord],
) -> tuple[PackageGate, ...]:
    findings: list[dict[str, Any]] = []
    # Independent identity uniqueness and namespacing.
    ids: list[str] = [identity.package_id]
    ids.extend(member.member_id for member in members)
    ids.extend(part.part_id for part in parts)
    ids.extend(connection.connection_id for connection in connections)
    ids.extend(assembly.assembly_id for assembly in assemblies)
    duplicates = sorted({
        value for value in ids if ids.count(value) > 1})
    if duplicates:
        findings.append({
            "code": "DUPLICATE_STEELSPEC_IDENTITY",
            "statement": f"duplicate SteelSpec identities: {duplicates}",
        })
    unsafe = sorted({
        value for value in ids
        if not value.startswith("SS-")})
    if unsafe:
        findings.append({
            "code": "NON_STEELSPEC_IDENTITY",
            "statement": f"identities outside the SteelSpec namespace: {unsafe}",
        })
    # Every citation must be an admitted design source.
    cited = {source_id for member in members for source_id in member.source_ids}
    cited |= {connection.source_id for connection in connections}
    cited |= {part.source_id for part in parts}
    for source_id in sorted(cited):
        registered = registry.by_id(source_id)
        if registered is None or registered.role not in (
                SOURCE_ROLE_DESIGN_STRUCTURAL, SOURCE_ROLE_DESIGN_ARCHITECTURAL):
            findings.append({
                "code": "NON_DESIGN_SOURCE_CITED",
                "statement": (
                    f"source {source_id!r} is not an admitted design source and must not "
                    "contribute to the package."),
            })
    # A part must reach a printed connection.
    unlinked = [part.part_id for part in parts if not part.connection_ids]
    if unlinked:
        findings.append({
            "code": "PART_NOT_LINKED_TO_CONNECTION",
            "statement": f"parts with no printed connection link: {unlinked}",
        })
    # A package never uses a prohibited identifier.
    prohibited: list[str] = []
    for value in [identity.package_reference, identity.package_id,
                  *(assembly.source_reference for assembly in assemblies)]:
        if isinstance(value, str) and _PROHIBITED_REFERENCE.search(value):
            prohibited.append(value)
    if prohibited:
        findings.append({
            "code": "PROHIBITED_IDENTIFIER_PRESENT",
            "statement": f"prohibited identifiers present: {prohibited}",
        })
    # Every supplied recovery must be represented, and every representation must be
    # explicit. No recovery may silently disappear.
    supplied_recovery_ids = {recovery.recovery_id for recovery in recoveries}
    represented_recovery_ids = {link.recovery_id for link in recovery_links}
    missing_recoveries = sorted(supplied_recovery_ids - represented_recovery_ids)
    if missing_recoveries:
        findings.append({
            "code": "RECOVERY_NOT_REPRESENTED",
            "statement": f"recoveries absent from the package model: {missing_recoveries}",
        })
    statusless_recoveries = sorted(
        link.recovery_id for link in recovery_links
        if not link.package_status or not link.targets)
    if statusless_recoveries:
        findings.append({
            "code": "RECOVERY_WITHOUT_PACKAGE_STATUS_OR_TARGET",
            "statement": (
                "recoveries without an explicit package status/target: "
                f"{statusless_recoveries}"),
        })
    candidate_recovery_ids = {
        candidate.recovery_id for candidate in part_candidates}
    evidence_recovery_ids = {
        evidence.recovery_id for evidence in additional_evidence}
    expected_candidates = {
        recovery.recovery_id for recovery in recoveries
        if recovery.subject_type == "ADDITIONAL_COMPONENT"}
    expected_evidence = {
        recovery.recovery_id for recovery in recoveries
        if recovery.subject_type == "ADDITIONAL_EVIDENCE"}
    if candidate_recovery_ids != expected_candidates:
        findings.append({
            "code": "ADDITIONAL_COMPONENT_RECOVERY_NOT_REPRESENTED",
            "statement": (
                "additional-component recoveries not represented as candidates: "
                f"{sorted(expected_candidates - candidate_recovery_ids)}"),
        })
    if evidence_recovery_ids != expected_evidence:
        findings.append({
            "code": "ADDITIONAL_EVIDENCE_RECOVERY_NOT_REPRESENTED",
            "statement": (
                "additional-evidence recoveries not represented as evidence: "
                f"{sorted(expected_evidence - evidence_recovery_ids)}"),
        })
    # Additional evidence is never a physical part or a part candidate.
    candidate_ids = {candidate.candidate_id for candidate in part_candidates}
    part_ids = {part.part_id for part in parts}
    for item in part_recoveries:
        if item.part_id not in part_ids:
            findings.append({
                "code": "PART_RECOVERY_WITHOUT_PART_IDENTITY",
                "statement": (
                    f"{item.part_recovery_id} targets {item.part_id!r}, which is not an "
                    "admitted part identity."),
            })
        if not item.m4_original_values or not item.original_values:
            findings.append({
                "code": "PART_RECOVERY_ORIGINAL_VALUES_MISSING",
                "statement": (
                    f"{item.part_recovery_id} does not preserve both the M4 original and "
                    "the recovery's original record."),
            })
    for evidence in additional_evidence:
        if evidence.evidence_id in part_ids or evidence.evidence_id in candidate_ids:
            findings.append({
                "code": "ADDITIONAL_EVIDENCE_BECAME_A_PART",
                "statement": (
                    f"{evidence.evidence_id} is additional evidence but appears as a "
                    "part or part candidate."),
            })
    # Architectural sources never establish structural component authority.
    for record in source_records:
        if (record.included
                and record.role == SOURCE_ROLE_DESIGN_ARCHITECTURAL
                and record.part_citation_count > 0):
            findings.append({
                "code": "ARCHITECTURAL_COMPONENT_AUTHORITY_VIOLATION",
                "statement": (
                    f"architectural source {record.source_id!r} cites "
                    f"{record.part_citation_count} structural part(s)."),
            })
    # Every included source must be a design source; every excluded record must say why.
    included_sources = {
        record.source_id for record in source_records if record.included}
    missing_source_records = sorted(
        set(cited) - included_sources)
    if missing_source_records:
        findings.append({
            "code": "CITED_SOURCE_NOT_IN_SOURCE_RECORD",
            "statement": (
                "cited sources absent from the project source records: "
                f"{missing_source_records}"),
        })
    for record in source_records:
        if not record.included and not record.exclusion_code:
            findings.append({
                "code": "EXCLUDED_SOURCE_WITHOUT_REASON",
                "statement": (
                    f"excluded source {record.source_id or record.document_id!r} has "
                    "no exclusion reason."),
            })
    # Component separation must be explicit for a multi-identity detail.
    for separation in component_separations:
        if len(separation.part_ids) < 2:
            findings.append({
                "code": "COMPONENT_SEPARATION_INCOMPLETE",
                "statement": (
                    f"{separation.separation_id} declares fewer than two part "
                    "identities."),
            })
    consistency = PackageGate(
        name="consistency",
        allowed=not findings,
        status="PASS" if not findings else "BLOCKED",
        statement=(
            "SteelSpec identities are unique and namespaced, every citation is admitted "
            "design evidence, every part reaches a printed connection, and no A006/"
            "fabricator identifier is present."
            if not findings else
            "Consistency is refused until every finding is resolved."),
        findings=tuple(findings),
    )

    member_complete = all(member.part_drawing_status == OUTPUT_GENERATED
                          for member in members)
    part_review_complete = all(
        part.review_drawing_status == OUTPUT_GENERATED for part in parts)
    design_completeness_findings = tuple({
        "code": "MEMBER_DRAWING_INPUTS_INCOMPLETE",
        "statement": (
            f"{sum(1 for member in members if member.part_drawing_status != OUTPUT_GENERATED)}"
            " member(s) lack the section/length/quantity/grade a part drawing needs."),
    } for _ in (() if member_complete else (None,)))
    completeness = PackageGate(
        name="design_completeness",
        allowed=member_complete and part_review_complete and consistency.allowed,
        status="PASS" if (member_complete and part_review_complete
                          and consistency.allowed) else "BLOCKED",
        statement=(
            "Every member and review-eligible part has the evidence needed for its "
            "review output."
            if (member_complete and part_review_complete and consistency.allowed)
            else "The design package is partial; the missing inputs are listed."),
        findings=design_completeness_findings,
    )

    fab_findings: list[dict[str, Any]] = []
    if any(not part.gate_d.get("allowed") for part in parts):
        fab_findings.append({
            "code": "GATE_D_REFUSED",
            "statement": "at least one part fails the existing fabrication gate (Gate D).",
        })
    if any(assembly.drawing_status == OUTPUT_BLOCKED for assembly in assemblies):
        fab_findings.append({
            "code": "ASSEMBLY_DRAWING_BLOCKED",
            "statement": "no assembly drawing can be generated from current design evidence.",
        })
    fab_findings.append({
        "code": "ENGINEERING_APPROVAL_ABSENT",
        "statement": "no structured engineering approval is present.",
    })
    fabrication = PackageGate(
        name="fabrication_readiness",
        allowed=False,
        status="NOT_READY",
        statement=(
            "The package is a DESIGN/PARTIAL package. Fabrication readiness is refused "
            "until Gate D, assembly geometry and engineering approval are all present."),
        findings=tuple(fab_findings),
    )

    critical = sum(1 for item in unresolved if item.severity == SEVERITY_CRITICAL)
    blocking = sum(1 for item in unresolved if item.severity == SEVERITY_BLOCKING)
    register_gate = PackageGate(
        name="unresolved_register",
        allowed=critical == 0 and blocking == 0,
        status="PASS" if critical == 0 and blocking == 0 else "BLOCKED",
        statement=(
            f"{len(unresolved)} unresolved item(s): {critical} critical, {blocking} "
            "blocking, "
            f"{len(unresolved) - critical - blocking} informational."),
        findings=(),
    )
    return (consistency, completeness, fabrication, register_gate)


def drawing_status_for_member(member: PackageMember) -> str:
    if member.part_drawing_status == OUTPUT_GENERATED:
        return DRAWING_STATUS_REVIEW_POSSIBLE
    if member.evidence_status == EVIDENCE_UNRESOLVED:
        return DRAWING_STATUS_BLOCKED_UNRESOLVED_DECISION
    return DRAWING_STATUS_BLOCKED_MISSING_EVIDENCE


def drawing_status_for_part(part: PackagePart) -> str:
    if part.gate_d.get("allowed"):
        return DRAWING_STATUS_FABRICATION_POSSIBLE
    if part.gate_c.get("allowed"):
        return DRAWING_STATUS_REVIEW_POSSIBLE
    if (part.detail_reference or "").upper() == "26/S101":
        return DRAWING_STATUS_BLOCKED_UNRESOLVED_DECISION
    return DRAWING_STATUS_BLOCKED_MISSING_EVIDENCE


def drawing_status_for_connection(connection: PackageConnection) -> str:
    if not (connection.detail_reference and connection.drawing_number
            and connection.revision):
        return DRAWING_STATUS_BLOCKED_MISSING_EVIDENCE
    if connection.assembly_applicability == "ASSERTED_BY_MEMBER":
        return DRAWING_STATUS_REVIEW_POSSIBLE
    return DRAWING_STATUS_BLOCKED_UNRESOLVED_DECISION


def _drawing_plan(
    identity: PackageIdentity,
    members: Sequence[PackageMember],
    connections: Sequence[PackageConnection],
    parts: Sequence[PackagePart],
    candidates: Sequence[AdditionalComponentCandidate],
    assemblies: Sequence[PackageAssembly],
) -> tuple[DrawingPlanItem, ...]:
    items: list[DrawingPlanItem] = []
    for member in members:
        status = drawing_status_for_member(member)
        blockers = tuple(
            f"missing {field}" for field in member.missing_fields) or (
            ("unresolved design-member evidence",)
            if status == DRAWING_STATUS_BLOCKED_UNRESOLVED_DECISION else ())
        items.append(DrawingPlanItem(
            drawing_id=f"DWG-{member.member_id}",
            kind=DRAWING_MEMBER_PART,
            subject_id=member.member_id,
            status=status,
            path=None,
            statement=(
                "A member REVIEW sheet can be generated from the cited design "
                "evidence; it is not a fabrication drawing."
                if status == DRAWING_STATUS_REVIEW_POSSIBLE else
                "Member drawing is blocked by unresolved design-member evidence."
                if status == DRAWING_STATUS_BLOCKED_UNRESOLVED_DECISION else
                "Member drawing is blocked by missing design evidence."),
            inputs={
                "source_mark": member.source_mark,
                "section": member.section,
                "candidate_sections": list(member.candidate_sections),
                "length_mm": member.length_mm,
                "quantity": member.quantity,
                "grade": member.grade,
                "evidence_status": member.evidence_status,
                "field_classifications": dict(member.field_classifications),
                "section_admission": (
                    dict(member.section_admission)
                    if member.section_admission is not None else None),
                "citations": list(member.citations),
                "observation_count": member.observation_count,
            },
            blockers=blockers,
        ))
    for connection in connections:
        status = drawing_status_for_connection(connection)
        blockers = ()
        if status == DRAWING_STATUS_BLOCKED_UNRESOLVED_DECISION:
            blockers = (
                "connection-to-assembly applicability is unresolved; no connection "
                "drawing is issued on an inferred application.",)
        items.append(DrawingPlanItem(
            drawing_id=f"DWG-{connection.connection_id}",
            kind=DRAWING_CONNECTION_REVIEW,
            subject_id=connection.connection_id,
            status=status,
            path=None,
            statement=(
                "A connection REVIEW drawing input is available from the printed "
                "detail; this module does not render connection sheets."
                if status == DRAWING_STATUS_REVIEW_POSSIBLE else
                "Connection drawing is blocked by unresolved applicability."
                if status == DRAWING_STATUS_BLOCKED_UNRESOLVED_DECISION else
                "Connection drawing is blocked by missing source identity."),
            inputs={
                "detail_reference": connection.detail_reference,
                "source_id": connection.source_id,
                "drawing_number": connection.drawing_number,
                "revision": connection.revision,
                "page_number": connection.page_number,
                "assembly_applicability": connection.assembly_applicability,
                "package_status": connection.package_status,
                "part_ids": list(connection.part_ids),
            },
            blockers=blockers,
        ))
    for part in parts:
        status = drawing_status_for_part(part)
        blockers = tuple(
            f"missing {field}" for field in part.missing_fields)
        if status == DRAWING_STATUS_BLOCKED_UNRESOLVED_DECISION:
            blockers = blockers + (
                "the physical component count / separation is an unresolved "
                "engineering decision.",)
        items.append(DrawingPlanItem(
            drawing_id=f"DWG-{part.part_id}",
            kind=DRAWING_COMPONENT_REVIEW,
            subject_id=part.part_id,
            status=status,
            path=None,
            statement=(
                "The component passes the existing fabrication gate; a fabrication "
                "drawing is possible."
                if status == DRAWING_STATUS_FABRICATION_POSSIBLE else
                "Component review detail is rendered; it states NOT FOR FABRICATION."
                if status == DRAWING_STATUS_REVIEW_POSSIBLE else
                "Component drawing is blocked by an unresolved engineering decision."
                if status == DRAWING_STATUS_BLOCKED_UNRESOLVED_DECISION else
                "Component drawing is blocked by missing printed evidence."),
            inputs={
                "source_component_id": part.source_component_id,
                "detail_reference": part.detail_reference,
                "component_role": part.component_role,
                "package_status": part.package_status,
                "length_mm": part.outline_length_mm,
                "width_mm": part.outline_width_mm,
                "thickness_mm": part.outline_thickness_mm,
                "bolts": {
                    "quantity": part.bolt_quantity,
                    "size": part.bolt_size,
                    "grade": part.bolt_grade,
                },
                "holes": {
                    "count": part.hole_count,
                    "diameter_mm": part.hole_diameter_mm,
                    "centres_mm": part.hole_centres_mm,
                },
                "gate_c_allowed": bool(part.gate_c.get("allowed")),
                "gate_d_allowed": bool(part.gate_d.get("allowed")),
                "citation": part.citation,
                "recovery_ids": list(part.recovery_ids),
            },
            blockers=blockers,
        ))
    for candidate in candidates:
        items.append(DrawingPlanItem(
            drawing_id=f"DWG-{candidate.candidate_id}",
            kind=DRAWING_COMPONENT_CANDIDATE,
            subject_id=candidate.candidate_id,
            status=DRAWING_STATUS_BLOCKED_MISSING_EVIDENCE,
            path=None,
            statement=(
                "The additional component is a SteelSpec part candidate, not an "
                "admitted part; it cannot be drawn as a fabrication component."),
            inputs={
                "recovery_id": candidate.recovery_id,
                "subject": candidate.subject,
                "detail_reference": candidate.detail_reference,
                "component_role": candidate.component_role,
                "printed_dimensions": list(candidate.printed_dimensions),
                "fasteners": [dict(item) for item in candidate.fasteners],
                "welds": [dict(item) for item in candidate.welds],
                "package_status": candidate.package_status,
                "confidence": candidate.confidence,
            },
            blockers=tuple(
                f"missing {field}" for field in candidate.missing_fields),
        ))
    for assembly in assemblies:
        items.append(DrawingPlanItem(
            drawing_id=f"DWG-{assembly.assembly_id}",
            kind=DRAWING_ASSEMBLY,
            subject_id=assembly.assembly_id,
            status=DRAWING_STATUS_BLOCKED_MISSING_EVIDENCE,
            path=None,
            statement=(
                "Assembly drawing is blocked: explicit member placement/orientation is "
                "not stated by design evidence."),
            inputs={
                "source_reference": assembly.source_reference,
                "member_ids": list(assembly.member_ids),
                "source_marks": list(assembly.source_marks),
                "drawing_status": assembly.drawing_status,
            },
            blockers=assembly.drawing_blockers,
        ))
        items.append(DrawingPlanItem(
            drawing_id=f"DWG-{assembly.assembly_id}-SCHEDULE",
            kind=DRAWING_ASSEMBLY_SCHEDULE,
            subject_id=assembly.assembly_id,
            status=DRAWING_STATUS_REVIEW_POSSIBLE,
            path=None,
            statement=(
                "Assembly schedule sheet can be rendered as a PILOT REVIEW artifact; "
                "it is not an assembly drawing."),
            inputs={
                "source_reference": assembly.source_reference,
                "schedule_state": "COMPLETE_OR_CONFLICTED_SEE_SHEET",
            },
        ))
    return tuple(items)


def _recovery_links(
    recoveries: Sequence[Any],
    model: Mapping[str, Any],
) -> tuple[RecoveryLink, ...]:
    links: list[RecoveryLink] = []
    statuses = model["statuses"]
    targets = model["targets"]
    part_recoveries = model["part_recoveries"]
    for recovery in recoveries:
        source_id, citation = _recovery_source(recovery)
        recovery_targets = tuple(targets.get(recovery.recovery_id, ()))
        package_status = statuses.get(
            recovery.recovery_id, RECOVERY_STATUS_UNMATCHED)
        attached = package_status in (
            RECOVERY_STATUS_ATTACHED,
            RECOVERY_STATUS_SEPARATED,
            RECOVERY_STATUS_GROUPED_UNRESOLVED)
        linked_part_ids = tuple(
            item.part_id for item in part_recoveries
            if item.recovery_id == recovery.recovery_id)
        statement = (
            "Recovery retained as separate evidence; it never overwrites the original "
            "captured values.")
        if attached:
            statement += (
                " It is linked to the part identity/identities "
                f"{list(linked_part_ids)} for traceability only.")
        elif package_status == RECOVERY_STATUS_CANDIDATE:
            statement += " It is represented as a SteelSpec part candidate, not a part."
        elif package_status == RECOVERY_STATUS_ADDITIONAL_EVIDENCE:
            statement += " It remains design evidence and is not a physical part."
        elif package_status == RECOVERY_STATUS_UNMATCHED:
            statement += (
                " Its original component identity could not be matched to an admitted "
                "part; it is retained as an unmatched recovery.")
        else:
            statement += " It is retained but not promoted to a stated package value."
        links.append(RecoveryLink(
            recovery_id=recovery.recovery_id,
            subject=recovery.subject,
            subject_type=recovery.subject_type,
            confidence=recovery.confidence,
            original_preserved=bool(recovery.original_preserved),
            component_ids=tuple(recovery.component_ids),
            source_id=source_id,
            citation=citation,
            applied=attached and recovery.confidence == "HIGH",
            classification=_recovery_overall_classification(recovery),
            package_status=package_status,
            targets=recovery_targets,
            field_recoveries=tuple(
                field.as_mapping() for field in recovery.field_observations),
            original_record=dict(recovery.original_record or {}),
            recovered_evidence=dict(recovery.recovered_evidence or {}),
            notes=tuple(recovery.notes),
            statement=statement,
        ))
    return tuple(links)


def _source_records(
    reconstruction: A006AssemblyReconstruction,
    registry: SourceRegistry,
    members: Sequence[PackageMember],
    connections: Sequence[PackageConnection],
    parts: Sequence[PackagePart],
) -> tuple[SourceRecord, ...]:
    records: list[SourceRecord] = []
    for source_id in sorted(set(reconstruction.admitted_source_ids)):
        registered = registry.by_id(source_id)
        if registered is None:
            continue
        records.append(SourceRecord(
            source_id=registered.source_id,
            file_name=registered.file_name,
            role=registered.role,
            content_sha256=registered.content_sha256,
            page_count=registered.page_count,
            revision_label=registered.revision_label,
            document_id=None,
            drawing_id=None,
            included=True,
            exclusion_code=None,
            exclusion_statement=None,
            structural_component_authority=(
                registered.role == SOURCE_ROLE_DESIGN_STRUCTURAL),
            member_citation_count=sum(
                1 for member in members
                if registered.source_id in member.source_ids),
            connection_citation_count=sum(
                1 for connection in connections
                if connection.source_id == registered.source_id),
            part_citation_count=sum(
                1 for part in parts if part.source_id == registered.source_id),
        ))
    seen_excluded: set[tuple[Any, ...]] = set()
    for source in reconstruction.excluded_sources:
        key = (
            source.source_id, source.content_sha256, source.role,
            source.code, source.statement)
        if key in seen_excluded:
            continue
        seen_excluded.add(key)
        records.append(SourceRecord(
            source_id=source.source_id,
            file_name=None,
            role=source.role,
            content_sha256=source.content_sha256,
            page_count=source.page_count,
            revision_label=None,
            document_id=source.document_id,
            drawing_id=source.drawing_id,
            included=False,
            exclusion_code=source.code,
            exclusion_statement=source.statement,
            structural_component_authority=False,
            member_citation_count=0,
            connection_citation_count=0,
            part_citation_count=0,
        ))
    return tuple(records)


# ======================================================================================
# Public build
# ======================================================================================
def _validate_package_reference(package_reference: str) -> str:
    reference = _text(package_reference)
    if reference is None:
        raise ValueError("package_reference must be a non-empty str.")
    if not _SAFE_REFERENCE.match(reference):
        raise ValueError(
            "package_reference may contain only letters, digits, dot, underscore and "
            "hyphen.")
    _assert_not_prohibited(reference, where="package_reference")
    if not (reference.upper().startswith("SS-")
            or reference.upper().startswith("STEELSPEC")):
        raise PackageRefused(
            PKG_REFUSED_PROHIBITED_INPUT,
            "package_reference must be a SteelSpec namespace (SS-... or STEELSPEC...); "
            "a fabricator-assigned mark is never accepted.")
    return reference


def build_design_fabrication_package(
    project_id: str,
    *,
    package_reference: str = DEFAULT_PACKAGE_REFERENCE,
    revision: str = "A",
    issue_date: datetime.date | None = None,
    repository: Any = None,
    registry: SourceRegistry | None = None,
    generation: Any = None,
    enrichment: DesignMemberScheduleEnrichment | None = None,
    location_evidence: MemberLocationEvidence | None = None,
    reconstruction: A006AssemblyReconstruction | None = None,
    inventory: DesignComponentInventory | None = None,
    geometry_observations: Sequence[Any] = (),
    supplemental_evidence: Sequence[SupplementalFieldEvidence] = (),
    recoveries: Sequence[Any] = (),
    connection_applicability: Mapping[str, Sequence[str]] | None = None,
    section_admissions: Mapping[str, Mapping[str, Any]] | None = None,
    member_evidence: Mapping[str, Mapping[str, Any]] | None = None,
    connection_evidence: Mapping[str, Mapping[str, Any]] | None = None,
    superseded_candidate_recovery_ids: Sequence[str] = (),
    project_weld_evidence: bool = False,
    field_conflicts: Sequence[Any] = (),
) -> DesignFabricationPackage:
    """Build the unified, design-only fabrication model and its package structure.

    No file is written. `generate_design_fabrication_package` renders the ready outputs.
    Missing evidence never aborts the project; it becomes an unresolved record.
    """
    if not (isinstance(project_id, str) and project_id.strip()):
        raise ValueError("project_id must be a non-empty str.")
    reference = _validate_package_reference(package_reference)
    if not (isinstance(revision, str) and revision.strip()):
        raise ValueError("revision must be a non-empty str.")
    reg = registry if registry is not None else DEFAULT_SOURCE_REGISTRY
    if not isinstance(reg, SourceRegistry):
        raise TypeError("registry must be a SourceRegistry.")

    validated_supplemental = tuple(
        _validate_supplemental(item, reg) for item in supplemental_evidence)
    supplemental_map: dict[tuple[str, str], SupplementalFieldEvidence] = {}
    for item in validated_supplemental:
        supplemental_map[(item.mark, item.field)] = item

    evidence = reconstruction
    if evidence is None:
        evidence = reconstruct_a006_assembly_for_project(
            project_id,
            assembly_reference=reference,
            repository=repository,
            registry=reg,
            generation=generation,
            enrichment=enrichment,
            location_evidence=location_evidence,
        )
    geometry = member_geometry_evidence_for_project(
        project_id,
        assembly_reference=reference,
        repository=repository,
        registry=reg,
        generation=generation,
        enrichment=enrichment,
        location_evidence=location_evidence,
        reconstruction=evidence,
        geometry_observations=geometry_observations,
    )
    components = inventory
    if components is None:
        components = design_component_inventory_for_project(
            project_id,
            assembly_reference=reference,
            repository=repository,
            registry=reg,
            generation=generation,
            enrichment=enrichment,
            location_evidence=location_evidence,
            reconstruction=evidence,
        )

    documents = _source_documents(evidence, reg)
    identity = _package_identity(
        project_id, reference, revision.strip(),
        issue_date if issue_date is not None else datetime.date.today(), documents)
    members = _packaged_members(
        geometry, evidence, supplemental_map,
        section_admissions=section_admissions,
        member_evidence=member_evidence)
    excluded_members = _excluded_members(
        geometry, {item.mark: item for item in evidence.excluded_members})
    connections = _packaged_connections(
        evidence, connection_evidence=connection_evidence)
    if connection_applicability:
        # M13 accepted detail-to-member applicability. Only marks that are already package
        # members are applied; a printed mark that is not a member is never invented into
        # one, and a detail with no accepted applicability keeps its unresolved status.
        member_marks = {member.source_mark for member in members}
        accepted: dict[str, tuple[str, ...]] = {}
        for detail, marks in connection_applicability.items():
            values = tuple(
                mark for mark in marks
                if isinstance(mark, str) and mark in member_marks)
            if values:
                accepted[str(detail)] = values
        if accepted:
            connections = tuple(
                dataclasses.replace(
                    connection,
                    connects_members=(
                        accepted.get(str(connection.detail_reference), ())
                        or connection.connects_members),
                    assembly_applicability=(
                        "ASSERTED_BY_MEMBER"
                        if str(connection.detail_reference) in accepted
                        else connection.assembly_applicability),
                    evidence_classification=(
                        CLASS_FACT
                        if str(connection.detail_reference) in accepted
                        else connection.evidence_classification),
                    package_status=(
                        CONNECTION_STATUS_ASSERTED
                        if str(connection.detail_reference) in accepted
                        else connection.package_status),
                )
                for connection in connections)
    parts = _packaged_parts(
        components, connections, recoveries,
        project_weld_evidence=project_weld_evidence)
    # M31 — annotate reviewed conflicts without changing the recorded evidence value.
    parts = apply_conflicts_to_parts(parts, field_conflicts)
    part_ids_by_connection: dict[str, list[str]] = {}
    for part in parts:
        for connection_id in part.connection_ids:
            part_ids_by_connection.setdefault(connection_id, []).append(part.part_id)
    connections = tuple(dataclasses.replace(
        connection,
        part_ids=tuple(part_ids_by_connection.get(connection.connection_id, ())))
        for connection in connections)
    membership, assemblies, assembly_unresolved = _assigned_assembly_ids(
        members, evidence)
    members = tuple(dataclasses.replace(
        member, assembly_ids=membership.get(member.source_mark, ()))
        for member in members)

    recovery_model = _recovery_model(
        recoveries, parts, members,
        superseded_candidate_recovery_ids=superseded_candidate_recovery_ids)
    part_recoveries = recovery_model["part_recoveries"]
    part_candidates = recovery_model["part_candidates"]
    additional_evidence = recovery_model["additional_evidence"]
    component_separations = recovery_model["component_separations"]
    recovery_links = _recovery_links(recoveries, recovery_model)
    excluded_components = tuple(
        item.as_mapping() for item in components.refused_components)
    source_records = _source_records(
        evidence, reg, members, connections, parts)

    unresolved = _unresolved(
        evidence, geometry, parts, assemblies, members, recoveries,
        part_recoveries, part_candidates, additional_evidence,
        component_separations, source_records, recovery_model["unmatched"],
        validated_supplemental,
    ) + tuple(assembly_unresolved)
    schedules = _schedules(members, parts, connections)
    gates = _gates(
        identity, members, parts, connections, assemblies, unresolved, reg,
        recoveries=recoveries,
        recovery_links=recovery_links,
        part_recoveries=part_recoveries,
        part_candidates=part_candidates,
        additional_evidence=additional_evidence,
        component_separations=component_separations,
        source_records=source_records,
    )
    drawing_plan = _drawing_plan(
        identity, members, connections, parts, part_candidates, assemblies)
    state = (
        PACKAGE_STATE_PARTIAL
        if (members or parts or connections or assemblies or part_candidates)
        else PACKAGE_STATE_EMPTY)
    return DesignFabricationPackage(
        identity=identity,
        state=state,
        members=members,
        connections=connections,
        parts=parts,
        assemblies=assemblies,
        excluded_members=excluded_members,
        excluded_components=excluded_components,
        unresolved=unresolved,
        gates=gates,
        schedules=schedules,
        drawing_plan=drawing_plan,
        recovery_links=recovery_links,
        part_recoveries=part_recoveries,
        part_candidates=part_candidates,
        additional_evidence=additional_evidence,
        component_separations=component_separations,
        source_records=source_records,
        supplemental_evidence=tuple(
            item.as_mapping() for item in validated_supplemental),
        artifacts=(),
        notes=(
            "This is a DESIGN-SOURCE PARTIAL PACKAGE, not a fabrication package. It "
            "consumes only admitted architectural/structural design evidence.",
            "Every M6B recovery is represented in the model: existing components are "
            "linked per part identity, additional components are SteelSpec part "
            "candidates, and additional evidence remains evidence. Original and "
            "recovered values are kept separate.",
            "Independent SteelSpec identities (SS-PKG / SS-M / SS-CX / SS-PT / SS-ASM / "
            "SS-PC / SS-AE) are traceability labels. They are not fabricator marks and "
            "no fabrication mark is approved.",
            "Missing evidence is recorded in the unresolved register and blocks only the "
            "affected output, never the whole project.",
            "No A006, ASSY, FAB, ISO, fabrication schedule or completed fabrication "
            "package contributed to this model.",
        ),
    )


# ======================================================================================
# Rendering
# ======================================================================================
def _write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _write_csv(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    fieldnames = sorted({key for row in rows for key in row})
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({
                key: (json.dumps(value, sort_keys=True)
                      if isinstance(value, (dict, list, tuple)) else value)
                for key, value in row.items()
            })


def _artifact(
    path: Path, root: Path, *, artifact_id: str, kind: str,
    subject_id: str | None, statement: str,
) -> PackageArtifact:
    return PackageArtifact(
        artifact_id=artifact_id,
        kind=kind,
        subject_id=subject_id,
        path=str(path.relative_to(root)),
        sha256=_sha256_file(path),
        byte_size=path.stat().st_size,
        statement=statement,
    )


def _render_component_review(
    part: PackagePart, path: Path, *, date: datetime.date,
) -> None:
    if part.record is None:
        raise ComponentEvidenceRefused(
            "M7_COMPONENT_RECORD_ABSENT",
            "the admitted component record is not available for rendering.")
    previous = _rl_config.invariant
    _rl_config.invariant = 1
    try:
        write_review_artifact(part.record, path, date=date)
    finally:
        _rl_config.invariant = previous


def _render_member_review(
    member: PackageMember, path: Path, *, date: datetime.date,
) -> None:
    from app.engineering_data.section_catalogue import CatalogueMatcher

    row = {
        "mark": member.source_mark,
        "section_name": member.section,
        "length_mm": member.length_mm,
        "grade": member.grade,
        "quantity": member.quantity,
        "review_status": "extracted",
        "source_page": None,
        "source_drawing_id": None,
    }
    validated = real_member_to_validated_member(row, CatalogueMatcher())
    geometry = generate_geometry(validated)
    placement = MemberPlacement()
    placed = PlacedMember(
        mark=validated.mark,
        geometry=place_member_geometry(geometry, placement),
        placement=placement,
        validated_member=validated,
        quantity=member.quantity,
    )
    previous = _rl_config.invariant
    _rl_config.invariant = 1
    try:
        generate_placed_member_fabrication_drawing_pdf(
            placed, path,
            material=validated.material,
            revision="A",
            date=date,
            pilot_marking=(
                "REVIEW — NOT FOR FABRICATION — DESIGN EVIDENCE ONLY"),
        )
    finally:
        _rl_config.invariant = previous


def _render_assembly_schedule(
    schedule: AssemblySchedule, path: Path, *, package_reference: str,
) -> None:
    pdf_bytes = build_assembly_schedule_pdf(
        schedule,
        assembly_reference=schedule.assembly_reference,
        project_id=None,
        project_id_label=package_reference,
        status="PARTIAL — NOT FOR FABRICATION",
        source_references=tuple(sorted({
            statement for row in schedule.rows for statement in row.statements})),
        row_sources={row.mark: "; ".join(row.statements) for row in schedule.rows},
        blocked_items=(
            "ASSEMBLY GEOMETRY/PLACEMENT IS NOT ESTABLISHED — THIS IS NOT AN ASSEMBLY "
            "DRAWING",
        ),
        limitations=(
            "DESIGN-SOURCE PARTIAL PACKAGE — NO ENGINEERING APPROVAL, NO FABRICATION "
            "READINESS",
        ),
    )
    path.write_bytes(pdf_bytes)


def generate_design_fabrication_package(
    project_id: str,
    output_dir: str | Path,
    *,
    package_reference: str = DEFAULT_PACKAGE_REFERENCE,
    revision: str = "A",
    issue_date: datetime.date | None = None,
    repository: Any = None,
    registry: SourceRegistry | None = None,
    generation: Any = None,
    enrichment: DesignMemberScheduleEnrichment | None = None,
    location_evidence: MemberLocationEvidence | None = None,
    reconstruction: A006AssemblyReconstruction | None = None,
    inventory: DesignComponentInventory | None = None,
    geometry_observations: Sequence[Any] = (),
    supplemental_evidence: Sequence[SupplementalFieldEvidence] = (),
    recoveries: Sequence[Any] = (),
    connection_applicability: Mapping[str, Sequence[str]] | None = None,
    section_admissions: Mapping[str, Mapping[str, Any]] | None = None,
    superseded_candidate_recovery_ids: Sequence[str] = (),
    project_weld_evidence: bool = False,
    overwrite: bool = False,
) -> DesignFabricationPackage:
    """Build and render the partial design package into `output_dir`.

    Only evidence-supported outputs are rendered. A blocked drawing is recorded in the
    manifest/drawing plan and does not stop the other outputs. The function never writes
    outside `output_dir` and refuses to overwrite a prior package unless `overwrite=True`.
    """
    effective_date = issue_date or datetime.date.today()
    package = build_design_fabrication_package(
        project_id,
        package_reference=package_reference,
        revision=revision,
        issue_date=effective_date,
        repository=repository,
        registry=registry,
        generation=generation,
        enrichment=enrichment,
        location_evidence=location_evidence,
        reconstruction=reconstruction,
        inventory=inventory,
        geometry_observations=geometry_observations,
        supplemental_evidence=supplemental_evidence,
        recoveries=recoveries,
        connection_applicability=connection_applicability,
        section_admissions=section_admissions,
        superseded_candidate_recovery_ids=superseded_candidate_recovery_ids,
        project_weld_evidence=project_weld_evidence,
    )
    root = Path(output_dir)
    if root.exists() and not root.is_dir():
        raise NotADirectoryError(str(root))
    manifest_path = root / "manifest.json"
    if manifest_path.exists() and not overwrite:
        raise PackageRefused(
            PKG_REFUSED_OVERWRITE,
            f"{manifest_path} already exists; pass overwrite=True to replace the "
            "previous package.")
    root.mkdir(parents=True, exist_ok=True)
    schedules_dir = root / "schedules"
    drawings_dir = root / "drawings"
    schedules_dir.mkdir(exist_ok=True)
    drawings_dir.mkdir(exist_ok=True)

    date = effective_date
    artifacts: list[PackageArtifact] = []
    drawing_updates: dict[str, DrawingPlanItem] = {}

    # 1. Schedules (always emitted; missing values are printed as NOT ESTABLISHED).
    for name, rows in package.schedules.items():
        json_path = schedules_dir / f"{name}.json"
        csv_path = schedules_dir / f"{name}.csv"
        _write_json(json_path, list(rows))
        _write_csv(csv_path, rows)
        artifacts.append(_artifact(
            json_path, root, artifact_id=f"SCHEDULE-{name.upper()}",
            kind="SCHEDULE", subject_id=name,
            statement="Design-source schedule; missing values are explicit."))
        artifacts.append(_artifact(
            csv_path, root, artifact_id=f"SCHEDULE-{name.upper()}-CSV",
            kind="SCHEDULE", subject_id=name,
            statement="Design-source schedule (CSV); missing values are explicit."))

    # 2. Component review drawings (existing renderer, NOT FOR FABRICATION banner).
    for part in package.parts:
        plan = next(
            item for item in package.drawing_plan
            if item.subject_id == part.part_id
            and item.kind == DRAWING_COMPONENT_REVIEW)
        if part.review_drawing_status != OUTPUT_GENERATED:
            continue
        path = drawings_dir / f"{part.part_id}-review.pdf"
        try:
            _render_component_review(part, path, date=date)
        except (ComponentEvidenceRefused, GeometryValidationError,
                DrawingValidationError, ValueError) as error:
            drawing_updates[plan.drawing_id] = dataclasses.replace(
                plan, status=DRAWING_STATUS_BLOCKED_MISSING_EVIDENCE,
                path=None, rendered=False,
                statement="Component review rendering refused.",
                blockers=plan.blockers + (str(error),))
            continue
        drawing_updates[plan.drawing_id] = dataclasses.replace(
            plan, path=str(path.relative_to(root)), rendered=True,
            statement=(
                "Component review detail generated; it states NOT FOR FABRICATION."))
        artifacts.append(_artifact(
            path, root, artifact_id=f"DRAWING-{part.part_id}",
            kind=DRAWING_COMPONENT_REVIEW, subject_id=part.part_id,
            statement=(
                "Component review detail. NOT FOR FABRICATION — engineering "
                "information is incomplete.")))

    # 3. Member part drawings. The existing single-part renderer is used only when the
    #    section, length, quantity and grade are all explicitly evidenced.
    for member in package.members:
        plan = next(
            item for item in package.drawing_plan
            if item.subject_id == member.member_id
            and item.kind == DRAWING_MEMBER_PART)
        if member.part_drawing_status != OUTPUT_GENERATED:
            continue
        path = drawings_dir / f"{member.member_id}-review.pdf"
        try:
            _render_member_review(member, path, date=date)
        except (GeometryValidationError, DrawingValidationError, ValueError) as error:
            drawing_updates[plan.drawing_id] = dataclasses.replace(
                plan, status=DRAWING_STATUS_BLOCKED_MISSING_EVIDENCE,
                path=None, rendered=False,
                statement="Member review rendering refused.",
                blockers=plan.blockers + (str(error),))
            continue
        drawing_updates[plan.drawing_id] = dataclasses.replace(
            plan, status=DRAWING_STATUS_REVIEW_POSSIBLE,
            path=str(path.relative_to(root)), rendered=True,
            statement=(
                "Member REVIEW sheet generated from cited design evidence; it is not "
                "a fabrication drawing."))
        artifacts.append(_artifact(
            path, root, artifact_id=f"DRAWING-{member.member_id}",
            kind=DRAWING_MEMBER_PART, subject_id=member.member_id,
            statement=(
                "Member review sheet. REVIEW — NOT FOR FABRICATION — design evidence "
                "only.")))

    # 4. Assembly schedule sheets (explicit design assembly references only). Assembly
    #    geometry drawings remain blocked; an assembly schedule is not an assembly drawing.
    schedules = _assembly_schedules(package.assemblies, package.members)
    for assembly in package.assemblies:
        schedule = schedules[assembly.assembly_id]
        path = drawings_dir / f"{assembly.assembly_id}-assembly-schedule.pdf"
        try:
            _render_assembly_schedule(
                schedule, path, package_reference=package.identity.package_reference)
        except (DrawingValidationError, ValueError) as error:
            # The drawing plan already says GENERATED for the schedule; correct it.
            plan = next(
                item for item in package.drawing_plan
                if item.subject_id == assembly.assembly_id
                and item.kind == DRAWING_ASSEMBLY_SCHEDULE)
            drawing_updates[plan.drawing_id] = dataclasses.replace(
                plan, status=DRAWING_STATUS_BLOCKED_MISSING_EVIDENCE,
                path=None, rendered=False,
                statement="Assembly schedule rendering refused.",
                blockers=plan.blockers + (str(error),))
            continue
        plan = next(
            item for item in package.drawing_plan
            if item.subject_id == assembly.assembly_id
            and item.kind == DRAWING_ASSEMBLY_SCHEDULE)
        drawing_updates[plan.drawing_id] = dataclasses.replace(
            plan, path=str(path.relative_to(root)), rendered=True,
            statement=(
                "Assembly schedule sheet (PILOT REVIEW) generated; it is not an "
                "assembly drawing."))
        artifacts.append(_artifact(
            path, root, artifact_id=f"DRAWING-{assembly.assembly_id}-SCHEDULE",
            kind=DRAWING_ASSEMBLY_SCHEDULE, subject_id=assembly.assembly_id,
            statement=(
                "Assembly schedule sheet. PILOT REVIEW — NOT FOR CONSTRUCTION. "
                "Assembly geometry is not established.")))

    drawing_plan = tuple(
        drawing_updates.get(item.drawing_id, item)
        for item in package.drawing_plan)

    # 5. Unresolved register and package state.
    unresolved_path = root / "unresolved-register.json"
    _write_json(unresolved_path, {
        "schema": "steelspec-design-fabrication-unresolved-1",
        "package_id": package.identity.package_id,
        "records": [item.as_mapping() for item in package.unresolved],
        "counts": {
            severity: sum(
                1 for item in package.unresolved if item.severity == severity)
            for severity in SEVERITIES
        },
        "statement": (
            "Every missing or unresolved value is listed here. No value is filled. "
            "Critical and blocking items prevent fabrication readiness."),
    })
    artifacts.append(_artifact(
        unresolved_path, root, artifact_id="UNRESOLVED-REGISTER",
        kind="REGISTER", subject_id=None,
        statement="Structured unresolved-information register."))

    # 6. Manifest (includes hashes of every other artifact).
    manifest = {
        "schema": PACKAGE_SCHEMA,
        "engine_version": PACKAGE_ENGINE_VERSION,
        "package": package.as_mapping() | {
            "drawing_plan": [item.as_mapping() for item in drawing_plan],
            "artifacts": [item.as_mapping() for item in artifacts],
        },
        "manifest_artifact": {
            "path": "manifest.json",
            "sha256": None,
            "statement": "The manifest is the package root; its own hash is self-referential.",
        },
        "source_provenance": {
            "documents": package.identity.source_documents,
            "generation_authority": package.identity.generation_authority,
            "prohibited_sources_used": [],
            "a006_or_fabricator_identifiers_used": [],
        },
        "readiness": {
            "fabrication_ready": False,
            "engineering_approved": False,
            "independent_verification": False,
            "release_status": RELEASE_STATUS_NOT_RELEASED,
            "statement": (
                "This package is NOT fabrication-ready and NOT engineering-approved."),
        },
    }
    _write_json(manifest_path, manifest)

    return dataclasses.replace(
        package,
        drawing_plan=drawing_plan,
        artifacts=tuple(artifacts),
    )
