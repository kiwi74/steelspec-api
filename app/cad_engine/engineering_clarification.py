"""M39 — engineering clarification and controlled evidence admission.

Builds an engineer-facing question set from the M38 decisions, retains every affected component,
connection and field, attaches the original design evidence, and defines a controlled response
and admission workflow.

No response is admitted automatically.  An informal comment can never become FACT.  The admission
gate returns structured evidence only; it never edits the fabrication model directly and never
authorises a fabrication drawing.
"""
from __future__ import annotations

import dataclasses
import datetime
import re
from typing import Any, Iterable, Mapping, Sequence

__all__ = [
    "DecisionEvidence",
    "DecisionQuestion",
    "EngineerResponse",
    "AdmissionResult",
    "build_questions",
    "build_traceability",
    "build_special_issues",
    "build_response_register",
    "response_template",
    "admission_specification",
    "validate_response",
    "evaluate_admission",
    "readmission_plan",
    "build_dashboard",
    "RESOLVED_BY_APPROVED_DESIGN_REVISION",
    "RESOLVED_BY_SIGNED_ENGINEERING_INSTRUCTION",
    "CONFIRMED_EXISTING_DESIGN",
    "PARTIALLY_RESOLVED",
    "REQUIRES_FURTHER_CLARIFICATION",
    "REJECTED",
    "SUPERSEDED",
]

RESOLVED_BY_APPROVED_DESIGN_REVISION = "RESOLVED_BY_APPROVED_DESIGN_REVISION"
RESOLVED_BY_SIGNED_ENGINEERING_INSTRUCTION = (
    "RESOLVED_BY_SIGNED_ENGINEERING_INSTRUCTION")
CONFIRMED_EXISTING_DESIGN = "CONFIRMED_EXISTING_DESIGN"
PARTIALLY_RESOLVED = "PARTIALLY_RESOLVED"
REQUIRES_FURTHER_CLARIFICATION = "REQUIRES_FURTHER_CLARIFICATION"
REJECTED = "REJECTED"
SUPERSEDED = "SUPERSEDED"

ALLOWED_OUTCOMES = (
    RESOLVED_BY_APPROVED_DESIGN_REVISION,
    RESOLVED_BY_SIGNED_ENGINEERING_INSTRUCTION,
    CONFIRMED_EXISTING_DESIGN,
    PARTIALLY_RESOLVED,
    REQUIRES_FURTHER_CLARIFICATION,
    REJECTED,
    SUPERSEDED,
)

ADMITTED = "ADMITTED"
PARTIALLY_ADMITTED = "PARTIALLY_ADMITTED"
NOT_ADMITTED_INFORMAL = "NOT_ADMITTED_INFORMAL_COMMENT"
NOT_ADMITTED_UNVERIFIED = "NOT_ADMITTED_UNVERIFIED_DOCUMENT"
NOT_ADMITTED_INCOMPLETE = "NOT_ADMITTED_INCOMPLETE"
SUPERSEDED_ADMISSION = "SUPERSEDED"
REJECTED_ADMISSION = "REJECTED"

_ADMITTED_OUTCOMES = frozenset({
    RESOLVED_BY_APPROVED_DESIGN_REVISION,
    RESOLVED_BY_SIGNED_ENGINEERING_INSTRUCTION,
    CONFIRMED_EXISTING_DESIGN,
})
_APPROVAL_STATUSES = frozenset({"SIGNED", "APPROVED"})
_PROFESSIONAL_ROLES = frozenset({
    "STRUCTURAL ENGINEER", "CHARTERED STRUCTURAL ENGINEER",
    "REGISTERED STRUCTURAL ENGINEER", "ENGINEER OF RECORD",
    "PROJECT STRUCTURAL ENGINEER",
})


@dataclasses.dataclass(frozen=True)
class DecisionEvidence:
    evidence_type: str
    source_id: str
    file_name: str
    sha256: str | None
    page_number: int | None
    drawing_number: str | None
    revision: str | None
    detail_reference: str | None
    callout_text: str | None
    bbox: tuple[float, float, float, float] | None = None
    note: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "evidence_type": self.evidence_type,
            "source_id": self.source_id,
            "file_name": self.file_name,
            "sha256": self.sha256,
            "page_number": self.page_number,
            "drawing_number": self.drawing_number,
            "revision": self.revision,
            "detail_reference": self.detail_reference,
            "callout_text": self.callout_text,
            "bbox": list(self.bbox) if self.bbox else None,
            "note": self.note,
        }


@dataclasses.dataclass(frozen=True)
class DecisionQuestion:
    decision_id: str
    priority: str
    family: str
    status: str
    title: str
    question: str
    affected_components: tuple[str, ...]
    affected_connections: tuple[str, ...]
    affected_fields: tuple[str, ...]
    member_references: tuple[str, ...]
    detail_references: tuple[str, ...]
    evidence: tuple[DecisionEvidence, ...]
    established_values: tuple[dict[str, Any], ...]
    conflicts: tuple[dict[str, Any], ...]
    missing_information: tuple[str, ...]
    why_blocks_fabrication: str
    required_response: str
    source_references: tuple[str, ...]
    blocks_fabrication: bool = True

    def as_dict(self) -> dict[str, Any]:
        return {
            "decision_id": self.decision_id,
            "priority": self.priority,
            "family": self.family,
            "status": self.status,
            "title": self.title,
            "question": self.question,
            "affected_components": list(self.affected_components),
            "affected_connections": list(self.affected_connections),
            "affected_fields": list(self.affected_fields),
            "member_references": list(self.member_references),
            "detail_references": list(self.detail_references),
            "evidence": [item.as_dict() for item in self.evidence],
            "established_values": list(self.established_values),
            "conflicts": list(self.conflicts),
            "missing_information": list(self.missing_information),
            "why_blocks_fabrication": self.why_blocks_fabrication,
            "required_response": self.required_response,
            "source_references": list(self.source_references),
            "blocks_fabrication": True,
        }


_QUESTIONS = {
    "member_mark": (
        "State the member(s) and assembly(ies) to which this detail applies. "
        "The detail prints no member mark, and drawing-set proximity is not "
        "applicability evidence."),
    "weld": (
        "State the required weld type, size, extent and location for each "
        "affected component/connection. The detail's printed weld information "
        "is incomplete or ambiguous."),
    "bolt_grade": (
        "State the required fastener or anchor grade for each affected group. "
        "The grade is not printed, or the recorded value is conflicted."),
    "fastener": (
        "State the required fastener type, nominal size and quantity for each "
        "affected group."),
    "embedment": (
        "State the required anchor embedment, drill depth, installation system "
        "and any associated requirements."),
    "hole_diameter": (
        "State the required hole diameter for each affected fastener family. A "
        "nominal fastener size is not a hole diameter, and no diameter is "
        "printed."),
    "outline_dimension": (
        "State the missing plate/cleat outline dimension(s) for each affected "
        "component."),
    "hole_pattern": (
        "State the required hole pattern and hole positions for each affected "
        "component/connection."),
    "interface": (
        "State the interface face, bearing surface and orientation for each "
        "affected connection."),
    "orientation": (
        "State the required fabrication/erection orientation for each affected "
        "component."),
    "slot_cutout": (
        "State whether slots, cut-outs, notches or copes are required and give "
        "their dimensions for each affected component."),
    "steel_grade": (
        "State the required structural steel grade for the affected components."),
    "quantity": (
        "State the physical quantity required for each affected component."),
    "fabrication_mark": (
        "State the fabrication mark/identity to be used for each affected "
        "component."),
    "approval": (
        "Provide structured engineering approval for the affected components and "
        "connections, with signatory, role, date and scope."),
    "detail_association": (
        "Confirm the detail association. The entity cites one detail, while the "
        "matching printed callout appears on a different, uncited detail."),
    "dimension": (
        "State the missing dimension(s) for each affected component/connection."),
}


def _family_question(family: str) -> str:
    return _QUESTIONS.get(
        family,
        "Provide the missing design information or engineering decision.")


def _component_ids(affects: Iterable[Mapping[str, Any]]) -> tuple[str, ...]:
    return tuple(sorted({
        str(item.get("entity_id")) for item in affects
        if item.get("entity_type") == "PART"}))


def _connection_ids(affects: Iterable[Mapping[str, Any]]) -> tuple[str, ...]:
    return tuple(sorted({
        str(item.get("entity_id")) for item in affects
        if item.get("entity_type") == "CONNECTION"}))


def _detail_refs(
    entity_ids: Sequence[str], coverage_rows: Mapping[str, Mapping[str, Any]],
) -> tuple[str, ...]:
    return tuple(sorted({
        str(coverage_rows[entity_id].get("detail_reference"))
        for entity_id in entity_ids
        if entity_id in coverage_rows
        and coverage_rows[entity_id].get("detail_reference")}))


def _source_for_detail(
    detail_reference: str | None,
    coverage_rows: Mapping[str, Mapping[str, Any]],
    source_register: Mapping[str, Any],
) -> dict[str, Any] | None:
    source = next(
        (item for item in source_register.get("sources") or ()
         if item.get("source_id") == "a006-design-structural-38958"), None)
    if source is None:
        return None
    page = None
    for row in coverage_rows.values():
        if row.get("detail_reference") == detail_reference and row.get("bubble_page"):
            page = int(row["bubble_page"])
            break
    return {
        "source_id": source["source_id"],
        "file_name": source["file_name"],
        "sha256": source["actual_sha256"],
        "page_number": page,
        "drawing_number": None,
        "revision": None,
        "detail_reference": detail_reference,
    }


def _callout_evidence(
    detail_reference: str,
    feature_register: Mapping[str, Any],
    source_register: Mapping[str, Any],
) -> tuple[DecisionEvidence, ...]:
    detail = next(
        (item for item in feature_register.get("details") or ()
         if item.get("detail_reference") == detail_reference), None)
    if detail is None:
        return ()
    bubble = detail.get("bubble") or {}
    page = bubble.get("page_number")
    source = next(
        (item for item in source_register.get("sources") or ()
         if item.get("source_id") == "a006-design-structural-38958"), None)
    output = []
    for callout in detail.get("callouts") or ():
        output.append(DecisionEvidence(
            evidence_type="PRINTED_CALLOUT",
            source_id="a006-design-structural-38958",
            file_name=(
                source["file_name"] if source else
                "38958_60 Sarsfield Structural drawings.pdf"),
            sha256=source.get("actual_sha256") if source else None,
            page_number=page,
            drawing_number=bubble.get("drawing_number"),
            revision=bubble.get("revision"),
            detail_reference=detail_reference,
            callout_text=str(callout.get("text") or ""),
            bbox=tuple(callout.get("bbox") or ()) or None,
            note=f"callout {callout.get('callout_id')} ({callout.get('kind')})"))
    return tuple(output)


def _query_evidence(
    affects: Sequence[Mapping[str, Any]],
    query_rows: Sequence[Mapping[str, Any]],
) -> tuple[DecisionEvidence, ...]:
    keys = {
        (str(item.get("entity_id")), str(item.get("field")))
        for item in affects}
    output = []
    for row in query_rows:
        key = (str(row.get("entity_id")), str(row.get("field")))
        if key not in keys:
            continue
        for page in row.get("evidence_pages") or ():
            output.append(DecisionEvidence(
                evidence_type="QUERY_EVIDENCE",
                source_id="",
                file_name=page,
                sha256=None,
                page_number=None,
                drawing_number=None,
                revision=None,
                detail_reference=row.get("detail_reference"),
                callout_text=None,
                note=row.get("note") or row.get("outcome")))
    return tuple(output)


def _established_values(
    affects: Sequence[Mapping[str, Any]],
    recorded: Mapping[str, Mapping[str, Any]],
) -> tuple[dict[str, Any], ...]:
    output = []
    for item in affects:
        entity_id = str(item.get("entity_id"))
        field = str(item.get("field"))
        value = recorded.get(entity_id, {}).get(field)
        if value is not None:
            output.append({
                "entity_id": entity_id,
                "field": field,
                "value": value,
                "status": "FACT_OR_DERIVED_FROM_ADMITTED_EVIDENCE",
            })
    return tuple(output)


def _conflicts(
    affects: Sequence[Mapping[str, Any]],
    query_rows: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, Any], ...]:
    keys = {
        (str(item.get("entity_id")), str(item.get("field")))
        for item in affects}
    output = []
    for row in query_rows:
        key = (str(row.get("entity_id")), str(row.get("field")))
        if key not in keys:
            continue
        if row.get("outcome") != "CONFLICTED" and not row.get("conflict_id"):
            continue
        output.append({
            "entity_id": row.get("entity_id"),
            "field": row.get("field"),
            "conflict_id": row.get("conflict_id"),
            "status": row.get("outcome"),
            "note": row.get("note"),
            "evidence_pages": row.get("evidence_pages"),
        })
    return tuple(output)


def _member_references(
    connection_ids: Sequence[str],
    connection_rows: Mapping[str, Mapping[str, Any]],
) -> tuple[str, ...]:
    marks = set()
    for connection_id in connection_ids:
        row = connection_rows.get(connection_id) or {}
        for mark in row.get("connects_members") or ():
            marks.add(str(mark))
    return tuple(sorted(marks))


def build_questions(
    *,
    decisions: Sequence[Mapping[str, Any]],
    query_rows: Sequence[Mapping[str, Any]],
    coverage_register: Mapping[str, Any],
    feature_register: Mapping[str, Any],
    source_register: Mapping[str, Any],
    cross_checks: Sequence[Mapping[str, Any]],
    connection_rows: Mapping[str, Mapping[str, Any]],
    recorded: Mapping[str, Mapping[str, Any]],
) -> tuple[DecisionQuestion, ...]:
    coverage_rows = {
        item["entity_id"]: item for item in coverage_register.get("entities") or ()}
    questions: list[DecisionQuestion] = []
    for decision in decisions:
        affects = list(decision.get("affects") or ())
        components = _component_ids(affects)
        connections = _connection_ids(affects)
        entity_ids = tuple(sorted(set(components) | set(connections)))
        details = list(_detail_refs(entity_ids, coverage_rows))
        if (
                decision.get("field_family") == "detail_association"
                and "29/S101" not in details):
            details.append("29/S101")
        details = tuple(sorted(details))
        evidence: list[DecisionEvidence] = []
        for detail in details:
            callout_evidence = _callout_evidence(
                detail, feature_register, source_register)
            evidence.extend(callout_evidence)
            if not callout_evidence:
                source_row = next(
                    (item for item in source_register.get("sources") or ()
                     if item.get("source_id") ==
                     "a006-design-structural-38958"), None)
                page = None
                for row in coverage_rows.values():
                    if row.get("detail_reference") == detail and row.get("bubble_page"):
                        page = int(row["bubble_page"])
                        break
                evidence.append(DecisionEvidence(
                    evidence_type="DETAIL_REFERENCE",
                    source_id="a006-design-structural-38958",
                    file_name=(
                        source_row["file_name"] if source_row else
                        "38958_60 Sarsfield Structural drawings.pdf"),
                    sha256=(
                        source_row.get("actual_sha256") if source_row else None),
                    page_number=page,
                    drawing_number=None, revision=None,
                    detail_reference=detail, callout_text=None,
                    note="cited detail; no bubble or callout was located"))
        evidence.extend(_query_evidence(affects, query_rows))
        source_row = next(
            (item for item in source_register.get("sources") or ()
             if item.get("source_id") == "a006-design-structural-38958"), None)
        if source_row is not None:
            for reference in decision.get("source_references") or ():
                page_match = re.search(r"page\s+(\d+)", str(reference))
                detail_match = re.search(
                    r"detail\s+(\d{1,3}[A-Z]?/[A-Z]?\d{3,4})",
                    str(reference))
                drawing_match = re.search(
                    r"\b(S\d{3})\b", str(reference))
                revision_match = re.search(
                    r"rev\s+([A-Z])\b", str(reference))
                evidence.append(DecisionEvidence(
                    evidence_type="SOURCE_REFERENCE",
                    source_id="a006-design-structural-38958",
                    file_name=source_row["file_name"],
                    sha256=source_row.get("actual_sha256"),
                    page_number=(
                        int(page_match.group(1)) if page_match else None),
                    drawing_number=(
                        drawing_match.group(1) if drawing_match else None),
                    revision=(
                        revision_match.group(1) if revision_match else None),
                    detail_reference=(
                        detail_match.group(1) if detail_match else None),
                    callout_text=None,
                    note=str(reference)))
        for check in cross_checks:
            check_entities = set()
            if check.get("entity_id"):
                check_entities.add(str(check["entity_id"]))
            check_entities.update(
                str(item) for item in check.get("entity_ids") or ())
            if check_entities & set(entity_ids):
                evidence.append(DecisionEvidence(
                    evidence_type="CROSS_DETAIL_CHECK",
                    source_id="",
                    file_name="M38 cross-detail check",
                    sha256=None,
                    page_number=None,
                    drawing_number=None,
                    revision=None,
                    detail_reference=None,
                    callout_text=check.get("statement"),
                    note=check.get("check_id")))
        question_text = _family_question(str(decision.get("field_family")))
        if decision.get("field_family") == "detail_association":
            question_text = (
                "Confirm the correct detail association. SS-PT-0003 cites "
                "detail 25/S101, which is not present. The printed "
                "250x90x10 PL + 2 - M20 8.8/S CHEMSET callout is on uncited "
                "detail 29/S101. State which detail governs.")
        questions.append(DecisionQuestion(
            decision_id=str(decision.get("decision_id")),
            priority=str(decision.get("priority")),
            family=str(decision.get("field_family")),
            status=str(decision.get("status")),
            title=str(decision.get("title")),
            question=question_text,
            affected_components=components,
            affected_connections=connections,
            affected_fields=tuple(sorted({
                str(item.get("field")) for item in affects})),
            member_references=_member_references(
                connections, connection_rows),
            detail_references=details,
            evidence=tuple(evidence),
            established_values=_established_values(affects, recorded),
            conflicts=_conflicts(affects, query_rows),
            missing_information=tuple(sorted({
                f"{item.get('entity_id')}.{item.get('field')}"
                for item in affects
                if item.get("status") in (
                    "NOT_ESTABLISHED", "UNRESOLVED", "CONFLICTED",
                    "ENGINEERING_APPROVAL_REQUIRED")})),
            why_blocks_fabrication=(
                "The missing or conflicted parameter is required for a "
                "manufacturable, approved fabrication drawing. The four release "
                "gates cannot be satisfied until it is resolved."),
            required_response=str(decision.get("required_decision")),
            source_references=tuple(
                str(item) for item in decision.get("source_references") or ()),
            blocks_fabrication=True))
    return tuple(questions)


def build_traceability(
    questions: Sequence[DecisionQuestion],
) -> dict[str, Any]:
    by_entity: dict[str, list[dict[str, Any]]] = {}
    by_decision: dict[str, dict[str, Any]] = {}
    for question in questions:
        by_decision[question.decision_id] = {
            "components": list(question.affected_components),
            "connections": list(question.affected_connections),
            "fields": list(question.affected_fields),
        }
        for entity_id in (
                *question.affected_components, *question.affected_connections):
            by_entity.setdefault(entity_id, []).append({
                "decision_id": question.decision_id,
                "priority": question.priority,
                "family": question.family,
                "fields": list(question.affected_fields),
            })
    return {
        "schema": "steelspec-m39-decision-entity-traceability-1",
        "decision_count": len(questions),
        "entity_count": len(by_entity),
        "by_decision": by_decision,
        "by_entity": {key: value for key, value in sorted(by_entity.items())},
        "statement": (
            "Every decision retains every affected component, connection and "
            "field."),
    }


_SPECIAL_ISSUES = (
    ("SS-PT-0003", "detail_association",
     "Detail 25/S101 versus uncited detail 29/S101"),
    ("SS-PT-0014", "bolt_grade",
     "Unresolved chemical-anchor grade (M30B conflict)"),
    ("SS-PT-0013", "weld",
     "Unresolved weld requirement; preserve the M36 misattribution conflict"),
    ("SS-PT-0011", "weld",
     "Correctly attributed 6 mm fillet weld all round on 35/S102"),
    (None, "hole_diameter", "Hole diameters for all affected fastener families"),
    (None, "member_mark", "Member applicability and connected-member identification"),
    (None, "interface", "Interface faces and orientations"),
    (None, "steel_grade", "Steel material grades"),
    (None, "bolt_grade", "Fastener and anchor grades"),
    (None, "embedment", "Anchor installation and embedment requirements"),
    (None, "weld", "Weld types, sizes and extents"),
    (None, "quantity", "Physical quantities"),
    (None, "fabrication_mark", "Fabrication marks"),
    (None, "slot_cutout", "Cut-outs, slots and notch geometry"),
    (None, "approval", "Engineering approval requirements"),
    ("SS-CX-0025/SS-CX-0026", None,
     "Architectural references outside structural authority"),
)


def build_special_issues(
    questions: Sequence[DecisionQuestion],
) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    for index, (entity, family, title) in enumerate(_SPECIAL_ISSUES, start=1):
        entity_tokens = [
            token for token in str(entity or "").split("/") if token]
        matches = []
        for question in questions:
            if family and question.family != family:
                continue
            if entity_tokens and not any(
                    token in question.affected_components
                    or token in question.affected_connections
                    for token in entity_tokens):
                continue
            matches.append(question)
        if matches:
            status = "COVERED"
            statement = (
                "This issue is explicitly covered by the listed decisions.")
            covered = True
        elif entity == "SS-PT-0011" and family == "weld":
            status = "ALREADY_VERIFIED"
            statement = (
                "The 6 mm fillet weld all round is printed on detail 35/S102 "
                "and bound to SS-PT-0011/SS-CX-0017. No clarification is "
                "required for SS-PT-0011. The M36 conflict for SS-PT-0013 "
                "remains preserved.")
            covered = True
        elif entity and "SS-CX-0025" in entity_tokens:
            status = "OUTSIDE_STRUCTURAL_AUTHORITY"
            statement = (
                "SS-CX-0025/0026 cite architectural sheets C-07.11/C-07.23. "
                "Those pages contain refer-engineer-detail notes but no "
                "structural member identity, connection geometry or approval. "
                "A structural clarification is required.")
            covered = True
        else:
            status = "NOT_COVERED"
            statement = (
                "No M38 decision explicitly covers this issue; it is raised "
                "here as an additional clarification.")
            covered = False
        issues.append({
            "issue_id": f"M39-SPECIAL-{index:02d}",
            "title": title,
            "entity": entity,
            "family": family,
            "decision_ids": [item.decision_id for item in matches],
            "affected_components": sorted({
                entity_id for item in matches
                for entity_id in item.affected_components}),
            "affected_connections": sorted({
                entity_id for item in matches
                for entity_id in item.affected_connections}),
            "covered": covered,
            "status": status,
            "statement": statement,
            "blocks_fabrication": status != "ALREADY_VERIFIED",
        })
    return issues


def response_template() -> dict[str, Any]:
    return {
        "schema": "steelspec-m39-engineer-response-template-1",
        "allowed_outcomes": list(ALLOWED_OUTCOMES),
        "required_fields": [
            "decision_id", "engineer_name", "professional_role",
            "response_date", "response_text", "supporting_document",
            "document_revision", "document_sha256", "evidence_location",
            "approval_status", "outcome", "resolves_decision",
            "additional_clarification_required",
        ],
        "approval_statuses": ["SIGNED", "APPROVED", "PENDING", "UNSIGNED"],
        "rule": (
            "A response is not admitted merely because it is written down. It "
            "must be signed/approved by the responsible structural engineer and "
            "supported by a verified design revision or signed instruction."),
    }


def admission_specification() -> dict[str, Any]:
    return {
        "schema": "steelspec-m39-controlled-admission-1",
        "admission_states": [
            ADMITTED, PARTIALLY_ADMITTED, NOT_ADMITTED_INFORMAL,
            NOT_ADMITTED_UNVERIFIED, NOT_ADMITTED_INCOMPLETE,
            SUPERSEDED_ADMISSION, REJECTED_ADMISSION,
        ],
        "allowed_outcomes": list(ALLOWED_OUTCOMES),
        "rules": [
            "The response must name an existing M39 decision.",
            "The engineer must have a recognised professional role.",
            "The response date must be an ISO date.",
            "The response text must be non-empty.",
            "The supporting document must have a filename, revision and "
            "SHA-256, and must be an admitted original design source, an "
            "approved design revision or a registered signed instruction.",
            "The approval/sign-off status must be SIGNED or APPROVED.",
            "An informal comment, unsigned note or unverified document is not "
            "admitted and never becomes FACT.",
            "A response that requires further clarification or is rejected does "
            "not change the evidence model.",
            "An admitted response produces EvidenceValue records only; it does "
            "not edit the fabrication package directly.",
            "Every admitted response requires a re-run of the M37/M38 "
            "verification before the package readiness can change.",
            "No response authorises a fabrication-ready drawing in M39.",
        ],
        "reverification_required": True,
        "fabrication_ready": False,
        "engineering_approved": False,
        "independent_verification": False,
        "release_authorized": False,
    }


def build_response_register(
    questions: Sequence[DecisionQuestion],
) -> list[dict[str, Any]]:
    return [{
        "decision_id": question.decision_id,
        "priority": question.priority,
        "family": question.family,
        "status": "AWAITING_RESPONSE",
        "response": None,
        "admission_status": "NOT_ADMITTED",
        "allowed_outcomes": list(ALLOWED_OUTCOMES),
        "requires_further_clarification": True,
        "blocks_fabrication": True,
    } for question in questions]


@dataclasses.dataclass(frozen=True)
class EngineerResponse:
    decision_id: str
    engineer_name: str
    professional_role: str
    response_date: str
    response_text: str
    supporting_document: str
    document_revision: str
    document_sha256: str
    evidence_location: str
    approval_status: str
    outcome: str
    resolves_decision: bool
    additional_clarification_required: bool = False
    document_admitted: bool = False

    def as_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class AdmissionResult:
    decision_id: str
    admission_status: str
    admitted: bool
    evidence_status: str | None
    reason: str
    reverification_required: bool
    fabrication_ready: bool = False

    def as_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


def _valid_iso_date(value: str) -> bool:
    try:
        datetime.date.fromisoformat(str(value))
        return True
    except ValueError:
        return False


def validate_response(
    response: EngineerResponse | Mapping[str, Any],
) -> tuple[bool, str]:
    data = response if isinstance(response, Mapping) else response.as_dict()
    required = (
        "decision_id", "engineer_name", "professional_role", "response_date",
        "response_text", "supporting_document", "document_revision",
        "document_sha256", "evidence_location", "approval_status", "outcome",
    )
    for field in required:
        if not str(data.get(field) or "").strip():
            return False, f"missing required field {field}"
    if str(data["professional_role"]).upper() not in _PROFESSIONAL_ROLES:
        return False, "the professional role is not a recognised structural engineer role"
    if not _valid_iso_date(str(data["response_date"])):
        return False, "response_date is not an ISO date"
    if str(data["outcome"]) not in ALLOWED_OUTCOMES:
        return False, "the outcome is not an allowed response outcome"
    if not re.fullmatch(r"[0-9a-fA-F]{64}", str(data["document_sha256"])):
        return False, "document_sha256 is not a SHA-256 hex digest"
    if not str(data["approval_status"]).upper() in _APPROVAL_STATUSES:
        return False, "the response is not signed or approved"
    if not bool(data.get("document_admitted", False)):
        return False, "the supporting document is not admitted"
    return True, "valid"


def evaluate_admission(
    response: EngineerResponse | Mapping[str, Any],
) -> AdmissionResult:
    data = response if isinstance(response, Mapping) else response.as_dict()
    decision_id = str(data.get("decision_id") or "")
    outcome = str(data.get("outcome") or "")
    if outcome == SUPERSEDED:
        return AdmissionResult(
            decision_id=decision_id, admission_status=SUPERSEDED_ADMISSION,
            admitted=False, evidence_status=None,
            reason="the decision was superseded by a later decision",
            reverification_required=False)
    if outcome == REJECTED:
        return AdmissionResult(
            decision_id=decision_id, admission_status=REJECTED_ADMISSION,
            admitted=False, evidence_status=None,
            reason="the engineer rejected the proposed resolution",
            reverification_required=False)
    if outcome in (REQUIRES_FURTHER_CLARIFICATION, PARTIALLY_RESOLVED):
        return AdmissionResult(
            decision_id=decision_id,
            admission_status=(
                PARTIALLY_ADMITTED if outcome == PARTIALLY_RESOLVED
                else NOT_ADMITTED_INFORMAL),
            admitted=False, evidence_status=None,
            reason=(
                "the response does not fully resolve the decision; further "
                "clarification is required"),
            reverification_required=True)
    if str(data.get("approval_status") or "").upper() not in _APPROVAL_STATUSES:
        return AdmissionResult(
            decision_id=decision_id, admission_status=NOT_ADMITTED_INFORMAL,
            admitted=False, evidence_status=None,
            reason=(
                "an informal or unsigned comment is not admitted and never "
                "becomes FACT"),
            reverification_required=False)
    if not bool(data.get("document_admitted", False)):
        return AdmissionResult(
            decision_id=decision_id, admission_status=NOT_ADMITTED_UNVERIFIED,
            admitted=False, evidence_status=None,
            reason=(
                "the supporting document identity/revision was not verified "
                "against the admitted source register"),
            reverification_required=False)
    if outcome not in _ADMITTED_OUTCOMES:
        return AdmissionResult(
            decision_id=decision_id, admission_status=NOT_ADMITTED_INCOMPLETE,
            admitted=False, evidence_status=None,
            reason="the outcome is not an admitted resolution outcome",
            reverification_required=False)
    return AdmissionResult(
        decision_id=decision_id, admission_status=ADMITTED, admitted=True,
        evidence_status=(
            "DERIVED" if outcome == RESOLVED_BY_APPROVED_DESIGN_REVISION
            else "FACT"),
        reason=(
            "the response is signed/approved and supported by a verified "
            "document; it produces evidence only and requires M37/M38 "
            "re-verification"),
        reverification_required=True)


def readmission_plan(
    decisions: Sequence[Mapping[str, Any]],
    responses: Sequence[EngineerResponse | Mapping[str, Any]],
) -> dict[str, Any]:
    by_decision = {
        str(item.get("decision_id")): item for item in decisions}
    admitted = []
    unresolved = []
    rejected = []
    superseded = []
    for response in responses:
        data = response if isinstance(response, Mapping) else response.as_dict()
        decision_id = str(data.get("decision_id") or "")
        if decision_id not in by_decision:
            continue
        result = evaluate_admission(data)
        record = {
            "decision_id": decision_id,
            "admission": result.as_dict(),
            "response_outcome": data.get("outcome"),
            "supporting_document": data.get("supporting_document"),
            "document_revision": data.get("document_revision"),
            "document_sha256": data.get("document_sha256"),
        }
        if result.admitted:
            admitted.append(record)
        elif result.admission_status == REJECTED_ADMISSION:
            rejected.append(record)
        elif result.admission_status == SUPERSEDED_ADMISSION:
            superseded.append(record)
        else:
            unresolved.append(record)
    handled = {
        item["decision_id"] for item in
        (*admitted, *unresolved, *rejected, *superseded)}
    remaining = [
        decision_id for decision_id in by_decision
        if decision_id not in handled]
    return {
        "schema": "steelspec-m39-readmission-plan-1",
        "decision_count": len(decisions),
        "response_count": len(responses),
        "admitted_count": len(admitted),
        "unresolved_count": len(unresolved) + len(remaining),
        "rejected_count": len(rejected),
        "superseded_count": len(superseded),
        "admitted": admitted,
        "unresolved": unresolved,
        "rejected": rejected,
        "superseded": superseded,
        "remaining_decision_ids": remaining,
        "reverification_required": bool(admitted),
        "fabrication_ready": False,
        "statement": (
            "Admission produces evidence records only. The M37/M38 verification "
            "and all four release gates must be re-run before any readiness "
            "change."),
    }


def build_dashboard(
    questions: Sequence[DecisionQuestion],
    responses: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    response_by_decision = {
        str(item.get("decision_id")): item for item in responses or ()}
    rows = []
    for question in questions:
        response = response_by_decision.get(question.decision_id) or {}
        rows.append({
            "decision_id": question.decision_id,
            "priority": question.priority,
            "family": question.family,
            "status": question.status,
            "affected_components": list(question.affected_components),
            "affected_connections": list(question.affected_connections),
            "affected_field_count": len(question.affected_fields),
            "response_status": response.get("status", "AWAITING_RESPONSE"),
            "admission_status": response.get("admission_status", "NOT_ADMITTED"),
            "blocks_fabrication": True,
        })
    priority_counts = _counts(item.priority for item in questions)
    status_counts = _counts(item.status for item in questions)
    response_counts = _counts(
        item["response_status"] for item in rows)
    return {
        "schema": "steelspec-m39-outstanding-decision-dashboard-1",
        "decision_count": len(questions),
        "priority_counts": priority_counts,
        "status_counts": status_counts,
        "response_counts": response_counts,
        "rows": rows,
        "fabrication_ready": False,
        "statement": (
            "Outstanding decision dashboard. All decisions block fabrication "
            "readiness until formally resolved and re-verified."),
    }


def _counts(values: Iterable[Any]) -> dict[str, int]:
    output: dict[str, int] = {}
    for value in values:
        key = str(value)
        output[key] = output.get(key, 0) + 1
    return dict(sorted(output.items()))
