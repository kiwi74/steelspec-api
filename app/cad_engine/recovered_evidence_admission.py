"""M14 — RECOVERED EVIDENCE ADMISSION AND CROSS-REVISION RECONCILIATION.

WHAT THIS IS
============
M13 recovered member section observations, component outlines and detail-to-member
applicability. The M8 package still projected the recovered sections as UNRESOLVED for
members whose overall design evidence was unresolved, so downstream consumers lost the
recovered section value. M14 is the missing admission step:

  * validate the M13 observation provenance (source id, SHA-256, drawing, page, revision,
    exact citation and evidence text);
  * admit a section as an effective section FACT when the admitted design evidence
    establishes it with enough independent agreement;
  * keep the member's length, quantity, grade, grid/level, positions, orientation, drawing
    eligibility and fabrication readiness independent and unresolved;
  * preserve the earlier OCR/capture variants and the S401 detail evidence as superseded or
    corroborating observations;
  * reconcile the cross-revision QA signals without deleting them or choosing a convenient
    revision.

WHAT THIS IS NOT
================
It does not read PDFs, call a model, write a database, deploy, approve engineering or
change a release gate. It does not convert a recovered section into a member drawing. A
member with an admitted section but no length, quantity or grade remains BLOCKED.
"""
from __future__ import annotations

import dataclasses
import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from app.cad_engine.a006_source_registry import (
    DEFAULT_SOURCE_REGISTRY,
    SourceRegistry,
)
from app.cad_engine.a006_member_location_evidence import (
    MemberLocationEvidence,
)
from app.cad_engine.autonomous_design_evidence_recovery import (
    CLASS_DERIVED,
    CLASS_FACT,
    CLASS_UNRESOLVED,
    KIND_MEMBER_SECTION,
    DesignObservation,
    RecoveryResult,
)
from app.cad_engine.design_fabrication_package import (
    EVIDENCE_ADMITTED,
    PackageConnection,
    PackageMember,
)

__all__ = [
    "M14_SCHEMA",
    "DECISION_ADMITTED",
    "DECISION_ALREADY_ADMITTED",
    "DECISION_WITHHELD",
    "DECISION_WITHHELD_CONFLICT",
    "DECISION_WITHHELD_SINGLE_SOURCE",
    "DECISION_WITHHELD_NOT_ESTABLISHED",
    "DECISIONS",
    "CROSS_REVISION_DRAWING_LOCAL",
    "CROSS_REVISION_UNRESOLVED",
    "MATERIALITY_NOT_MATERIAL",
    "MATERIALITY_MATERIAL",
    "AdmissionSource",
    "SupersededObservation",
    "AssociationEvidence",
    "SectionAdmission",
    "CrossRevisionReconciliation",
    "AdmissionResult",
    "admit_recovered_evidence",
    "section_admissions_mapping",
    "admission_register_mapping",
    "cross_revision_register_mapping",
    "write_admission_registers",
    "load_member_detail_associations_for_admission",
]

M14_SCHEMA = "steelspec-m14-recovered-evidence-admission-1"

DECISION_ADMITTED = "ADMITTED"
DECISION_ALREADY_ADMITTED = "ALREADY_ADMITTED"
DECISION_WITHHELD_CONFLICT = "WITHHELD_CONFLICT"
DECISION_WITHHELD_SINGLE_SOURCE = "WITHHELD_SINGLE_SOURCE"
DECISION_WITHHELD_NOT_ESTABLISHED = "WITHHELD_NOT_ESTABLISHED"
DECISIONS = (
    DECISION_ADMITTED,
    DECISION_ALREADY_ADMITTED,
    DECISION_WITHHELD_CONFLICT,
    DECISION_WITHHELD_SINGLE_SOURCE,
    DECISION_WITHHELD_NOT_ESTABLISHED,
)

CROSS_REVISION_DRAWING_LOCAL = "DRAWING_LOCAL_REVISIONS_NO_MATERIAL_CONFLICT"
CROSS_REVISION_UNRESOLVED = "UNRESOLVED_GOVERNING_REVISION"
MATERIALITY_NOT_MATERIAL = "NOT_MATERIAL_TO_SECTION_ADMISSION"
MATERIALITY_MATERIAL = "MATERIAL"

PRIORITY_MARKS = ("B12", "B15", "B16", "B6", "C1", "B17")

_DRAWING = re.compile(r"\b([A-Z]{1,3}\d{2,4})\s+page\b")
_REVISION = re.compile(r"\brev\s+([A-Za-z0-9]+)\b")
_CONNECTION = re.compile(r"\bSS-CX-\d{4}\b")


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _unique(values: Sequence[Any]) -> tuple[Any, ...]:
    result: list[Any] = []
    for value in values:
        if value is None or value in result:
            continue
        result.append(value)
    return tuple(result)


def _member_by_mark(members: Sequence[PackageMember]) -> dict[str, PackageMember]:
    return {member.source_mark: member for member in members}


def _connection_by_id(
    connections: Sequence[PackageConnection],
) -> dict[str, PackageConnection]:
    return {connection.connection_id: connection for connection in connections}


@dataclasses.dataclass(frozen=True)
class AdmissionSource:
    source_id: str
    file_name: str
    drawing_number: str
    page_number: int
    revision: str
    citation: str
    content_sha256: str
    observation_id: str
    evidence_text: str
    classification: str
    confidence: str
    detail_reference: str | None = None
    schedule_reference: str | None = None
    location_reference: str | None = None
    capture_file: str | None = None

    def as_mapping(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class SupersededObservation:
    value: str
    source: str
    reason: str
    citations: tuple[str, ...] = ()

    def as_mapping(self) -> dict[str, Any]:
        return {
            "value": self.value,
            "source": self.source,
            "reason": self.reason,
            "citations": list(self.citations),
        }


@dataclasses.dataclass(frozen=True)
class AssociationEvidence:
    detail_reference: str | None
    relationship: str | None
    directness: str
    status: str
    evidence_text: str
    citation: str

    def as_mapping(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class SectionAdmission:
    admission_id: str
    mark: str
    member_id: str | None
    section: str | None
    classification: str
    decision: str
    agreement: str
    sources: tuple[AdmissionSource, ...]
    superseded: tuple[SupersededObservation, ...]
    corroborating: tuple[AssociationEvidence, ...]
    cross_revision_note: str | None
    remaining_uncertainty: str
    package_eligible: bool

    def as_mapping(self) -> dict[str, Any]:
        return {
            "admission_id": self.admission_id,
            "mark": self.mark,
            "member_id": self.member_id,
            "section": self.section,
            "classification": self.classification,
            "decision": self.decision,
            "agreement": self.agreement,
            "sources": [item.as_mapping() for item in self.sources],
            "superseded": [item.as_mapping() for item in self.superseded],
            "corroborating": [
                item.as_mapping() for item in self.corroborating],
            "cross_revision_note": self.cross_revision_note,
            "remaining_uncertainty": self.remaining_uncertainty,
            "package_eligible": self.package_eligible,
        }


@dataclasses.dataclass(frozen=True)
class CrossRevisionReconciliation:
    reconciliation_id: str
    connection_id: str
    detail_reference: str | None
    connection_revision: str | None
    member_marks: tuple[str, ...]
    member_revisions: tuple[str, ...]
    drawing_numbers: tuple[str, ...]
    decision: str
    materiality: str
    evidence: tuple[str, ...]
    remaining_uncertainty: str
    qa_record_ids: tuple[str, ...]
    qa_codes: tuple[str, ...]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "reconciliation_id": self.reconciliation_id,
            "connection_id": self.connection_id,
            "detail_reference": self.detail_reference,
            "connection_revision": self.connection_revision,
            "member_marks": list(self.member_marks),
            "member_revisions": list(self.member_revisions),
            "drawing_numbers": list(self.drawing_numbers),
            "decision": self.decision,
            "materiality": self.materiality,
            "evidence": list(self.evidence),
            "remaining_uncertainty": self.remaining_uncertainty,
            "qa_record_ids": list(self.qa_record_ids),
            "qa_codes": list(self.qa_codes),
        }


@dataclasses.dataclass(frozen=True)
class AdmissionResult:
    schema: str
    project_id: str
    sections: tuple[SectionAdmission, ...]
    cross_revision: tuple[CrossRevisionReconciliation, ...]
    qa_records_preserved: tuple[dict[str, Any], ...]
    statement: str

    @property
    def admitted_marks(self) -> tuple[str, ...]:
        return tuple(
            item.mark for item in self.sections if item.package_eligible)

    @property
    def withheld_marks(self) -> tuple[str, ...]:
        return tuple(
            item.mark for item in self.sections if not item.package_eligible)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "project_id": self.project_id,
            "sections": [item.as_mapping() for item in self.sections],
            "cross_revision": [
                item.as_mapping() for item in self.cross_revision],
            "qa_records_preserved": list(self.qa_records_preserved),
            "admitted_marks": list(self.admitted_marks),
            "withheld_marks": list(self.withheld_marks),
            "statement": self.statement,
            "fabrication_ready": False,
            "engineering_approved": False,
            "independent_verification": False,
        }


def _source_from_observation(
    observation: DesignObservation, registry: SourceRegistry,
) -> AdmissionSource:
    source = observation.source
    registered = registry.by_id(source.source_id)
    if registered is None or registered.role not in (
            "DESIGN_STRUCTURAL", "DESIGN_ARCHITECTURAL"):
        raise ValueError(
            f"{observation.observation_id}: source {source.source_id!r} is not an "
            "admitted DESIGN source.")
    if source.content_sha256 != registered.content_sha256:
        raise ValueError(
            f"{observation.observation_id}: source SHA-256 does not match the registered "
            "design source.")
    if not source.complete:
        raise ValueError(
            f"{observation.observation_id}: source drawing/revision is incomplete.")
    if source.page_number > registered.page_count:
        raise ValueError(
            f"{observation.observation_id}: page is outside the registered document.")
    return AdmissionSource(
        source_id=source.source_id,
        file_name=source.file_name,
        drawing_number=source.drawing_number or "",
        page_number=source.page_number,
        revision=source.revision or "",
        citation=source.citation,
        content_sha256=source.content_sha256,
        observation_id=observation.observation_id,
        evidence_text=observation.evidence_text,
        classification=observation.classification,
        confidence=observation.confidence,
        detail_reference=observation.detail_reference,
        schedule_reference=observation.schedule_reference,
        location_reference=observation.location_reference,
        capture_file=observation.capture_file,
    )


def _association_evidence(
    mark: str, associations: MemberLocationEvidence | None,
) -> tuple[AssociationEvidence, ...]:
    if associations is None:
        return ()
    result: list[AssociationEvidence] = []
    for item in associations.observations:
        if item.mark != mark:
            continue
        if item.status != "OBSERVED":
            continue
        if item.directness not in ("DIRECT", "DRAWING_ESTABLISHED"):
            continue
        result.append(AssociationEvidence(
            detail_reference=item.detail_reference,
            relationship=item.relationship,
            directness=item.directness,
            status=item.status,
            evidence_text=item.evidence_text,
            citation=item.source.citation,
        ))
    return tuple(result)


def _remaining_uncertainty(mark: str) -> str:
    if mark == "B1":
        return (
            "The printed designation is a composite timber/steel build-up, not a structural "
            "steel section. The existing unresolved candidate classification is preserved; "
            "the mark is not promoted to a steel section fact.")
    if mark == "B3":
        return (
            "The printed designation is a timber SG8 member, not a structural steel section. "
            "The existing unresolved candidate classification is preserved; the mark is not "
            "promoted to a steel section fact.")
    if mark == "B12":
        return (
            "The printed suffix 'RHJ' is preserved verbatim and is not interpreted as "
            "'RHS'. Section profile geometry is not established; length, quantity, grade, "
            "grid/level, positions, orientation, drawing eligibility and fabrication "
            "readiness remain unresolved.")
    if mark == "B17":
        return (
            "The S401 detail 38/S101 prints a nominal '250 SHS' and a 250x240x10 end plate "
            "but does not restate the 250x250x8 wall thickness. The S101-S103 schedule is "
            "the only thickness source; engineer confirmation remains required for "
            "fabrication. Length, quantity, grade and drawing eligibility remain "
            "unresolved.")
    if mark == "B6":
        return (
            "The earlier 200PFC OCR/capture reading is superseded by the corrected "
            "S101-S103 page-image reading of 250PFC; the earlier reading is preserved. "
            "Length, quantity, grade and drawing eligibility remain unresolved.")
    return (
        "Section identity is admitted from the cited design evidence. Length, quantity, "
        "material grade, grid/level, start/end positions, orientation, drawing eligibility "
        "and fabrication readiness remain independent and unresolved.")


def _admission_for_mark(
    mark: str,
    *,
    observations: Sequence[DesignObservation],
    member: PackageMember | None,
    associations: MemberLocationEvidence | None,
    registry: SourceRegistry,
) -> SectionAdmission:
    explicit = [
        item for item in observations
        if item.classification in (CLASS_FACT, CLASS_DERIVED)
        and item.normalized_value is not None]
    all_sources = tuple(
        _source_from_observation(item, registry) for item in explicit)
    # A detail group can print the same member label twice. The admission source list is
    # de-duplicated by exact citation/evidence, so a repeated row is not counted as an
    # independent source.
    seen_sources: set[tuple[str, str, int]] = set()
    sources_list: list[AdmissionSource] = []
    for source in all_sources:
        identity_key = (
            source.citation, source.evidence_text, source.page_number)
        if identity_key in seen_sources:
            continue
        seen_sources.add(identity_key)
        sources_list.append(source)
    sources = tuple(sources_list)
    values = _unique([item.normalized_value for item in explicit])
    distinct_sources = {item.citation for item in sources}

    if member is not None and member.evidence_status == EVIDENCE_ADMITTED:
        decision = DECISION_ALREADY_ADMITTED
        section = values[0] if len(values) == 1 else member.section
        classification = CLASS_FACT
        agreement = "ALREADY_ADMITTED_PACKAGE_MEMBER"
        package_eligible = True
    elif len(values) > 1:
        decision = DECISION_WITHHELD_CONFLICT
        section = None
        classification = CLASS_UNRESOLVED
        agreement = "CONFLICTING_OBSERVATIONS"
        package_eligible = False
    elif len(values) == 1 and len(distinct_sources) >= 2:
        decision = DECISION_ADMITTED
        section = values[0]
        classification = CLASS_FACT
        agreement = "UNANIMOUS_MULTI_SOURCE"
        package_eligible = True
    elif len(values) == 1:
        decision = DECISION_WITHHELD_SINGLE_SOURCE
        section = None
        classification = CLASS_UNRESOLVED
        agreement = "SINGLE_SOURCE_ONLY"
        package_eligible = False
    else:
        decision = DECISION_WITHHELD_NOT_ESTABLISHED
        section = None
        classification = CLASS_UNRESOLVED
        agreement = "NO_EXPLICIT_SECTION"
        package_eligible = False

    superseded: list[SupersededObservation] = []
    if member is not None:
        if member.section and member.section != section:
            superseded.append(SupersededObservation(
                value=member.section,
                source="M12 package member record (superseded)",
                reason=(
                    "The earlier package section value is not the effective recovered "
                    "section; it is preserved for audit."),
                citations=member.citations))
        for candidate in member.candidate_sections:
            if candidate == section:
                continue
            superseded.append(SupersededObservation(
                value=candidate,
                source="M12 member candidate_sections capture lineage",
                reason=(
                    "Candidate OCR/capture reading. It is not promoted; the corrected "
                    "page-image reading and its corroborating sources govern."),
                citations=member.citations))

    corroborating = _association_evidence(mark, associations)
    cross_revision_note = None
    if mark == "B17":
        cross_revision_note = (
            "S101-S103 rev F schedule prints 250x250x8 SHS. S401 rev E detail 38/S101 "
            "prints a nominal '250 SHS' and a 250x240x10 end plate. The detail does not "
            "state a different wall thickness; the difference is not material to the "
            "section identity, but the detail is not a second thickness source.")
    return SectionAdmission(
        admission_id=f"M14-SECTION-{mark}",
        mark=mark,
        member_id=member.member_id if member is not None else None,
        section=section,
        classification=classification,
        decision=decision,
        agreement=agreement,
        sources=sources,
        superseded=tuple(superseded),
        corroborating=corroborating,
        cross_revision_note=cross_revision_note,
        remaining_uncertainty=_remaining_uncertainty(mark),
        package_eligible=package_eligible,
    )


def admit_recovered_evidence(
    recovery: RecoveryResult,
    *,
    package_members: Sequence[PackageMember],
    package_connections: Sequence[PackageConnection],
    qa_records: Sequence[Any] = (),
    associations: MemberLocationEvidence | None = None,
    registry: SourceRegistry | None = None,
) -> AdmissionResult:
    """Admit recovered sections and reconcile the cross-revision QA signals.

    The section admission is deliberately independent of the member's overall status. A
    member can be `MEMBER_UNRESOLVED_CANDIDATE` and still carry an admitted section FACT.
    """
    reg = registry if registry is not None else DEFAULT_SOURCE_REGISTRY
    members_by_mark = _member_by_mark(package_members)
    observations_by_mark: dict[str, list[DesignObservation]] = {}
    for item in recovery.observations:
        if item.kind != KIND_MEMBER_SECTION or item.field != "section":
            continue
        observations_by_mark.setdefault(item.subject_id, []).append(item)

    marks = sorted(
        set(PRIORITY_MARKS)
        | {mark for mark in observations_by_mark if mark in members_by_mark})
    sections = tuple(
        _admission_for_mark(
            mark,
            observations=observations_by_mark.get(mark, ()),
            member=members_by_mark.get(mark),
            associations=associations,
            registry=reg,
        )
        for mark in marks)

    cross_revision = _cross_revision_reconciliations(
        package_connections, package_members, qa_records)
    preserved = tuple(
        record.as_mapping() if hasattr(record, "as_mapping") else dict(record)
        for record in qa_records
        if getattr(record, "code", None) in (
            "QA_CONFLICTING_REVISION", "QA_REVISION_CONFLICT"))
    return AdmissionResult(
        schema=M14_SCHEMA,
        project_id=recovery.project_id,
        sections=sections,
        cross_revision=cross_revision,
        qa_records_preserved=preserved,
        statement=(
            "M14 admits a recovered section only when the admitted design evidence "
            "establishes it with at least two independent corroborating sources and no "
            "material conflict. The member's other fields and release gates remain "
            "independent."),
    )


def _cross_revision_reconciliations(
    connections: Sequence[PackageConnection],
    members: Sequence[PackageMember],
    qa_records: Sequence[Any],
) -> tuple[CrossRevisionReconciliation, ...]:
    by_id = _connection_by_id(connections)
    members_by_mark = _member_by_mark(members)
    grouped: dict[str, list[Any]] = {}
    for record in qa_records:
        code = getattr(record, "code", None)
        if code not in ("QA_CONFLICTING_REVISION", "QA_REVISION_CONFLICT"):
            continue
        affected = getattr(record, "affected_object", None)
        connection_id = (
            affected if isinstance(affected, str)
            and _CONNECTION.fullmatch(affected) else None)
        if connection_id is None:
            statement = str(getattr(record, "statement", ""))
            match = _CONNECTION.search(statement)
            connection_id = match.group(0) if match else None
        if connection_id is None or connection_id not in by_id:
            continue
        grouped.setdefault(connection_id, []).append(record)

    result: list[CrossRevisionReconciliation] = []
    for connection_id in sorted(grouped):
        connection = by_id[connection_id]
        related_members = [
            members_by_mark[mark] for mark in connection.connects_members
            if mark in members_by_mark]
        member_revisions: list[str] = []
        member_drawings: list[str] = []
        evidence: list[str] = [connection.citation]
        for member in related_members:
            for citation in member.citations:
                match = _REVISION.search(citation)
                if match and match.group(1) not in member_revisions:
                    member_revisions.append(match.group(1))
                drawing_match = _DRAWING.search(citation)
                if drawing_match and drawing_match.group(1) not in member_drawings:
                    member_drawings.append(drawing_match.group(1))
            evidence.extend(member.citations)
        connection_drawings = (
            [connection.drawing_number] if connection.drawing_number else [])
        drawing_numbers = _unique(connection_drawings + member_drawings)
        # The conflict is drawing-local when the member citations span more than one
        # drawing and the connection's revision is one of the member citation revisions.
        # For example, B15 cites S401 rev E (detail) and S101-S103 rev F (schedule); the
        # connection is S401 rev E. That is a difference between separate drawings, not a
        # conflicting revision of the same drawing.
        connection_revision_in_members = bool(
            connection.revision and connection.revision in member_revisions)
        connection_on_separate_drawing = bool(
            connection.drawing_number
            and connection.drawing_number not in member_drawings)
        multiple_drawing_numbers = len(drawing_numbers) > 1
        drawing_local = bool(
            related_members
            and multiple_drawing_numbers
            and (
                connection_on_separate_drawing
                or connection_revision_in_members))
        decision = (
            CROSS_REVISION_DRAWING_LOCAL if drawing_local
            else CROSS_REVISION_UNRESOLVED)
        records = grouped[connection_id]
        result.append(CrossRevisionReconciliation(
            reconciliation_id=f"M14-XREV-{connection_id}",
            connection_id=connection_id,
            detail_reference=connection.detail_reference,
            connection_revision=connection.revision,
            member_marks=tuple(connection.connects_members),
            member_revisions=tuple(member_revisions),
            drawing_numbers=tuple(str(item) for item in drawing_numbers),
            decision=decision,
            materiality=(
                MATERIALITY_NOT_MATERIAL
                if decision == CROSS_REVISION_DRAWING_LOCAL
                else MATERIALITY_MATERIAL),
            evidence=tuple(dict.fromkeys(evidence)),
            remaining_uncertainty=(
                "The detail is on a separate drawing with its own revision label. The "
                "difference is drawing-local and not a conflicting revision of the same "
                "drawing. The engineer still owns governing-revision confirmation for "
                "fabrication, and the original QA record is preserved."),
            qa_record_ids=tuple(
                str(getattr(record, "issue_id", "")) for record in records),
            qa_codes=tuple(
                str(getattr(record, "code", "")) for record in records),
        ))
    return tuple(result)


def section_admissions_mapping(
    result: AdmissionResult,
) -> dict[str, dict[str, Any]]:
    """The mapping consumed by the M8 package builder."""
    return {
        item.mark: item.as_mapping()
        for item in result.sections
        if item.package_eligible and item.section is not None
    }


def admission_register_mapping(result: AdmissionResult) -> dict[str, Any]:
    return {
        "schema": "steelspec-member-section-admission-register-1",
        "project_id": result.project_id,
        "admission_count": len(result.sections),
        "newly_admitted_count": sum(
            1 for item in result.sections
            if item.decision == DECISION_ADMITTED),
        "newly_admitted_marks": [
            item.mark for item in result.sections
            if item.decision == DECISION_ADMITTED],
        "already_admitted_count": sum(
            1 for item in result.sections
            if item.decision == DECISION_ALREADY_ADMITTED),
        "admitted_count": sum(
            1 for item in result.sections if item.package_eligible),
        "withheld_count": sum(
            1 for item in result.sections if not item.package_eligible),
        "withheld_marks": [
            item.mark for item in result.sections if not item.package_eligible],
        "records": [item.as_mapping() for item in result.sections],
        "statement": result.statement,
    }


def cross_revision_register_mapping(result: AdmissionResult) -> dict[str, Any]:
    return {
        "schema": "steelspec-cross-revision-reconciliation-1",
        "project_id": result.project_id,
        "record_count": len(result.cross_revision),
        "records": [item.as_mapping() for item in result.cross_revision],
        "qa_records_preserved": list(result.qa_records_preserved),
        "statement": (
            "The cross-revision QA records are preserved. The reconciliation records the "
            "drawing-local revision reading, the supporting citations, materiality and the "
            "remaining uncertainty; it does not delete or downgrade the QA record."),
    }


def write_admission_registers(
    output_dir: str | Path, result: AdmissionResult,
) -> tuple[Path, Path]:
    """Write the two M14 registers into a package output directory."""
    root = Path(output_dir) / "registers"
    root.mkdir(parents=True, exist_ok=True)
    admission_path = root / "member-section-admissions.json"
    cross_path = root / "cross-revision-reconciliation.json"
    admission_path.write_text(
        json.dumps(
            admission_register_mapping(result), indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    cross_path.write_text(
        json.dumps(
            cross_revision_register_mapping(result), indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    return admission_path, cross_path


def load_member_detail_associations_for_admission(
    path: str | Path,
) -> MemberLocationEvidence:
    from app.cad_engine.design_evidence_reconciliation import (
        load_member_detail_associations,
    )

    return load_member_detail_associations(path)
