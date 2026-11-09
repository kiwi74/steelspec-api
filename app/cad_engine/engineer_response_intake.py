"""M40 — engineer response intake and controlled re-admission.

Builds on M39's response vocabulary and admission gate.  It does not create a competing
admission system and it does not edit the M39 response register.

Key rules:

* A response must map explicitly to an existing decision and to fields that the decision
  actually affects.  Similar terminology is not a mapping.
* A supporting document is verified against the admitted source/instruction registry before any
  response can be admitted.
* An informal, unsigned or unverified response never becomes evidence.
* A signed response is not automatically correct or applicable.  A claimed value that contradicts
  existing FACT/DERIVED evidence becomes a recorded conflict, not a silent replacement.
* Admission is not decision resolution, feature re-verification, engineering approval or
  fabrication readiness.  Those remain separate statuses.
* An admitted or partially admitted response creates a mandatory M37/M38 re-verification plan.
* No release gate can be changed by M40.
"""
from __future__ import annotations

import dataclasses
import datetime
import hashlib
import re
from typing import Any, Iterable, Mapping, Sequence

from app.cad_engine.engineering_clarification import (
    ADMITTED,
    ALLOWED_OUTCOMES,
    CONFIRMED_EXISTING_DESIGN,
    NOT_ADMITTED_INCOMPLETE,
    NOT_ADMITTED_INFORMAL,
    NOT_ADMITTED_UNVERIFIED,
    PARTIALLY_ADMITTED,
    PARTIALLY_RESOLVED,
    REJECTED,
    REJECTED_ADMISSION,
    REQUIRES_FURTHER_CLARIFICATION,
    RESOLVED_BY_APPROVED_DESIGN_REVISION,
    RESOLVED_BY_SIGNED_ENGINEERING_INSTRUCTION,
    SUPERSEDED,
    SUPERSEDED_ADMISSION,
    EngineerResponse,
    evaluate_admission,
    validate_response,
)

__all__ = [
    "ResponseDocument",
    "FieldMapping",
    "DecisionMapping",
    "ResponseSubmission",
    "MappingResult",
    "IntakeResult",
    "ReverificationPlan",
    "register_document",
    "submit_response",
    "critical_operational_register",
    "build_reverification_plan",
    "critical_dashboard",
    "audit_register",
    "intake_specification",
    "SYNTHETIC_FIXTURE_TAG",
]

SYNTHETIC_FIXTURE_TAG = "SYNTHETIC_TEST_FIXTURE"

DOCUMENT_TYPES = frozenset({
    "ADMITTED_DESIGN_SOURCE",
    "APPROVED_DESIGN_REVISION",
    "SIGNED_ENGINEERING_INSTRUCTION",
})

_RECOGNISED_ROLES = frozenset({
    "STRUCTURAL ENGINEER",
    "CHARTERED STRUCTURAL ENGINEER",
    "REGISTERED STRUCTURAL ENGINEER",
    "ENGINEER OF RECORD",
    "PROJECT STRUCTURAL ENGINEER",
})

DECISION_STATUSES = (
    "AWAITING_RESPONSE",
    "NOT_ADMITTED_INFORMAL_COMMENT",
    "NOT_ADMITTED_UNVERIFIED_DOCUMENT",
    "NOT_ADMITTED_INCOMPLETE",
    "REJECTED",
    "SUPERSEDED",
    "ADMITTED_AWAITING_REVERIFICATION",
    "PARTIALLY_ADMITTED_AWAITING_REVERIFICATION",
    "ADMITTED_CONFLICT_REQUIRES_RECONCILIATION",
    "REVERIFIED_RESOLVED",
    "REVERIFIED_STILL_OPEN",
)


@dataclasses.dataclass(frozen=True)
class ResponseDocument:
    document_id: str
    file_name: str
    revision: str
    sha256: str
    document_type: str
    admitted_source_id: str | None
    verified: bool = False
    verification_method: str | None = None
    verification_timestamp: str | None = None
    provenance: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class FieldMapping:
    entity_type: str
    entity_id: str
    field: str
    claimed_value: Any = None

    def key(self) -> tuple[str, str, str]:
        return (self.entity_type, self.entity_id, self.field)

    def as_dict(self) -> dict[str, Any]:
        return {
            "entity_type": self.entity_type,
            "entity_id": self.entity_id,
            "field": self.field,
            "claimed_value": self.claimed_value,
        }


@dataclasses.dataclass(frozen=True)
class DecisionMapping:
    decision_id: str
    fields: tuple[FieldMapping, ...]
    outcome: str
    resolves_decision: bool
    remaining_fields: tuple[FieldMapping, ...] = ()
    additional_clarification_required: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "decision_id": self.decision_id,
            "fields": [item.as_dict() for item in self.fields],
            "outcome": self.outcome,
            "resolves_decision": self.resolves_decision,
            "remaining_fields": [
                item.as_dict() for item in self.remaining_fields],
            "additional_clarification_required": (
                self.additional_clarification_required),
        }


@dataclasses.dataclass(frozen=True)
class ResponseSubmission:
    submission_id: str
    engineer_name: str
    professional_role: str
    response_date: str
    response_text: str
    supporting_document: ResponseDocument
    evidence_location: str
    approval_status: str
    mappings: tuple[DecisionMapping, ...]
    intake_timestamp: str
    provenance: str
    synthetic: bool = False

    @property
    def fingerprint(self) -> str:
        payload = "|".join((
            self.supporting_document.sha256,
            hashlib.sha256(self.response_text.encode("utf-8")).hexdigest(),
            ",".join(sorted(item.decision_id for item in self.mappings))))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def as_dict(self) -> dict[str, Any]:
        return {
            "submission_id": self.submission_id,
            "engineer_name": self.engineer_name,
            "professional_role": self.professional_role,
            "response_date": self.response_date,
            "response_text": self.response_text,
            "supporting_document": self.supporting_document.as_dict(),
            "evidence_location": self.evidence_location,
            "approval_status": self.approval_status,
            "mappings": [item.as_dict() for item in self.mappings],
            "intake_timestamp": self.intake_timestamp,
            "provenance": self.provenance,
            "synthetic": self.synthetic,
            "fingerprint": self.fingerprint,
        }


@dataclasses.dataclass(frozen=True)
class MappingResult:
    decision_id: str
    admission_status: str
    admitted: bool
    evidence_status: str | None
    decision_status: str
    conflicts: tuple[dict[str, Any], ...]
    remaining_fields: tuple[FieldMapping, ...]
    reverification_required: bool
    message: str
    reverified: bool = False
    fabrication_ready: bool = False
    engineering_approved: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "decision_id": self.decision_id,
            "admission_status": self.admission_status,
            "admitted": self.admitted,
            "evidence_status": self.evidence_status,
            "decision_status": self.decision_status,
            "conflicts": list(self.conflicts),
            "remaining_fields": [
                item.as_dict() for item in self.remaining_fields],
            "reverification_required": self.reverification_required,
            "reverified": self.reverified,
            "fabrication_ready": False,
            "engineering_approved": False,
            "message": self.message,
        }


@dataclasses.dataclass(frozen=True)
class ReverificationPlan:
    plan_id: str
    submission_id: str
    decisions: tuple[str, ...]
    affected_components: tuple[str, ...]
    affected_connections: tuple[str, ...]
    affected_fields: tuple[str, ...]
    m37_reconsider: tuple[dict[str, Any], ...]
    m38_reconsider: tuple[dict[str, Any], ...]
    conflicts_to_reconcile: tuple[dict[str, Any], ...]
    tests_to_rerun: tuple[str, ...]
    package_checks: tuple[str, ...]
    release_gates: dict[str, bool]
    status: str
    fabrication_ready: bool = False
    engineering_approved: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "plan_id": self.plan_id,
            "submission_id": self.submission_id,
            "decisions": list(self.decisions),
            "affected_components": list(self.affected_components),
            "affected_connections": list(self.affected_connections),
            "affected_fields": list(self.affected_fields),
            "m37_reconsider": list(self.m37_reconsider),
            "m38_reconsider": list(self.m38_reconsider),
            "conflicts_to_reconcile": list(self.conflicts_to_reconcile),
            "tests_to_rerun": list(self.tests_to_rerun),
            "package_checks": list(self.package_checks),
            "release_gates": dict(self.release_gates),
            "status": self.status,
            "fabrication_ready": False,
            "engineering_approved": False,
        }


@dataclasses.dataclass(frozen=True)
class IntakeResult:
    submission_id: str
    accepted: bool
    duplicate: bool
    errors: tuple[str, ...]
    mapping_results: tuple[MappingResult, ...]
    reverification_plan: ReverificationPlan | None
    synthetic: bool
    timestamp: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "submission_id": self.submission_id,
            "accepted": self.accepted,
            "duplicate": self.duplicate,
            "errors": list(self.errors),
            "mapping_results": [
                item.as_dict() for item in self.mapping_results],
            "reverification_plan": (
                self.reverification_plan.as_dict()
                if self.reverification_plan else None),
            "synthetic": self.synthetic,
            "timestamp": self.timestamp,
        }


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).replace(
        microsecond=0).isoformat()


def _valid_sha(value: Any) -> bool:
    return bool(re.fullmatch(r"[0-9a-fA-F]{64}", str(value or "")))


def _valid_date(value: Any) -> bool:
    try:
        datetime.date.fromisoformat(str(value))
        return True
    except ValueError:
        return False


def register_document(
    document: ResponseDocument,
    *,
    known_sources: Mapping[str, Mapping[str, Any]],
    known_documents: Mapping[str, Mapping[str, Any]] | None = None,
    timestamp: str | None = None,
) -> ResponseDocument:
    """Verify a supporting document against the admitted source/instruction registry.

    ``known_sources`` maps source_id -> {sha256, file_name, role, page_count}.
    ``known_documents`` maps a document key -> {file_name, revision, sha256,
    document_type, source_id} for approved revisions and signed instructions.
    """
    known_documents = dict(known_documents or {})
    stamp = timestamp or _now()
    if document.document_type not in DOCUMENT_TYPES:
        return dataclasses.replace(
            document, verified=False,
            verification_method="unsupported document type",
            verification_timestamp=stamp)
    if not _valid_sha(document.sha256):
        return dataclasses.replace(
            document, verified=False,
            verification_method="invalid SHA-256",
            verification_timestamp=stamp)
    if document.document_type == "ADMITTED_DESIGN_SOURCE":
        source = known_sources.get(str(document.admitted_source_id) or "")
        if source and str(source.get("sha256")) == document.sha256:
            return dataclasses.replace(
                document, verified=True,
                verification_method="admitted source SHA-256 match",
                verification_timestamp=stamp)
        return dataclasses.replace(
            document, verified=False,
            verification_method="source identity/SHA mismatch",
            verification_timestamp=stamp)
    for key, expected in known_documents.items():
        if (
                str(expected.get("file_name")) == document.file_name
                and str(expected.get("revision")) == document.revision
                and str(expected.get("sha256")) == document.sha256
                and str(expected.get("document_type")) == document.document_type):
            return dataclasses.replace(
                document, verified=True,
                verification_method=f"registered document {key}",
                verification_timestamp=stamp)
    return dataclasses.replace(
        document, verified=False,
        verification_method="document/revision/SHA is not registered",
        verification_timestamp=stamp)


def _decision_fields(decision: Mapping[str, Any]) -> set[tuple[str, str, str]]:
    return {
        (str(item.get("entity_type")), str(item.get("entity_id")),
         str(item.get("field")))
        for item in decision.get("affects") or ()}


def _validate_mapping(
    mapping: DecisionMapping, decision: Mapping[str, Any],
) -> list[str]:
    errors: list[str] = []
    if not mapping.fields:
        errors.append(f"{mapping.decision_id}: no fields mapped")
    allowed = _decision_fields(decision)
    for field in (*mapping.fields, *mapping.remaining_fields):
        if field.key() not in allowed:
            if field.entity_id not in {
                    item[1] for item in allowed}:
                errors.append(
                    f"{mapping.decision_id}: entity {field.entity_id} is not "
                    "affected by this decision")
            else:
                errors.append(
                    f"{mapping.decision_id}: field {field.field} is not "
                    f"affected for {field.entity_id}")
    if mapping.outcome not in ALLOWED_OUTCOMES:
        errors.append(f"{mapping.decision_id}: invalid outcome")
    if mapping.outcome in (
            RESOLVED_BY_APPROVED_DESIGN_REVISION,
            RESOLVED_BY_SIGNED_ENGINEERING_INSTRUCTION,
            CONFIRMED_EXISTING_DESIGN):
        if not mapping.resolves_decision:
            errors.append(
                f"{mapping.decision_id}: a resolved outcome must set "
                "resolves_decision")
        if mapping.remaining_fields:
            errors.append(
                f"{mapping.decision_id}: a resolved outcome cannot retain "
                "remaining fields")
    if mapping.outcome == PARTIALLY_RESOLVED:
        if mapping.resolves_decision:
            errors.append(
                f"{mapping.decision_id}: a partial outcome cannot resolve the "
                "whole decision")
        if not mapping.remaining_fields:
            errors.append(
                f"{mapping.decision_id}: a partial outcome must list the "
                "remaining fields")
    if mapping.outcome == REQUIRES_FURTHER_CLARIFICATION and \
            not mapping.additional_clarification_required:
        errors.append(
            f"{mapping.decision_id}: further clarification must be flagged")
    return errors


def _claimed_conflicts(
    mapping: DecisionMapping,
    recorded: Mapping[str, Mapping[str, Any]],
) -> tuple[dict[str, Any], ...]:
    conflicts: list[dict[str, Any]] = []
    for field in mapping.fields:
        if field.claimed_value is None:
            continue
        recorded_value = recorded.get(field.entity_id, {}).get(field.field)
        if recorded_value is None:
            continue
        if str(recorded_value).strip().lower() != str(
                field.claimed_value).strip().lower():
            conflicts.append({
                "conflict_id": (
                    "M40-RESPONSE-CONFLICT-"
                    + hashlib.sha256(
                        f"{mapping.decision_id}|{field.entity_id}|{field.field}"
                        .encode()).hexdigest()[:10].upper()),
                "decision_id": mapping.decision_id,
                "entity_type": field.entity_type,
                "entity_id": field.entity_id,
                "field": field.field,
                "claimed_value": field.claimed_value,
                "existing_value": recorded_value,
                "status": "CONFLICTED_REQUIRES_RECONCILIATION",
                "replacement_value_proposed": False,
                "statement": (
                    "The engineer's response claims a value that differs from "
                    "the existing admitted evidence. The original evidence is "
                    "preserved; explicit reconciliation is required."),
            })
    return tuple(conflicts)


def submit_response(
    submission: ResponseSubmission,
    *,
    decisions: Mapping[str, Mapping[str, Any]],
    known_sources: Mapping[str, Mapping[str, Any]],
    known_documents: Mapping[str, Mapping[str, Any]] | None = None,
    recorded_values: Mapping[str, Mapping[str, Any]] | None = None,
    existing_submissions: Sequence[ResponseSubmission] = (),
    existing_admitted_decisions: Sequence[str] = (),
    m37_features: Mapping[str, Any] | None = None,
    m38_queries: Sequence[Mapping[str, Any]] = (),
    m38_conflicts: Sequence[Mapping[str, Any]] = (),
) -> IntakeResult:
    """Validate and admit one response submission.

    This function is pure: it returns an intake result and never writes to the
    M39 or M40 registers.  A synthetic submission can never be written to the
    production register by this function.
    """
    stamp = _now()
    errors: list[str] = []
    if not submission.synthetic and not submission.submission_id:
        errors.append("submission_id is required")
    if not _valid_date(submission.response_date):
        errors.append("response_date is not an ISO date")
    if not submission.response_text.strip():
        errors.append("response_text is empty")
    if not submission.evidence_location.strip():
        errors.append("evidence_location is required")
    if str(submission.professional_role).upper() not in _RECOGNISED_ROLES:
        errors.append(
            "the professional role is not a recognised structural engineer "
            "role")
    if not submission.mappings:
        errors.append("the response has no decision mappings")
    document = submission.supporting_document
    if not document.verified:
        document = register_document(
            document, known_sources=known_sources,
            known_documents=known_documents, timestamp=stamp)
    if not document.verified:
        errors.append(
            "supporting document is not verified: "
            + str(document.verification_method))
    seen_decisions: set[str] = set()
    for mapping in submission.mappings:
        if mapping.decision_id in seen_decisions:
            errors.append(
                f"duplicate mapping for {mapping.decision_id}")
        seen_decisions.add(mapping.decision_id)
        decision = decisions.get(mapping.decision_id)
        if decision is None:
            errors.append(f"unknown decision {mapping.decision_id}")
            continue
        errors.extend(_validate_mapping(mapping, decision))

    # Duplicate submission detection is based on the decision set and the
    # document/text fingerprint.
    for existing in existing_submissions:
        if existing.fingerprint == submission.fingerprint:
            return IntakeResult(
                submission_id=submission.submission_id, accepted=False,
                duplicate=True,
                errors=("duplicate submission; retained history is unchanged",),
                mapping_results=(), reverification_plan=None,
                synthetic=submission.synthetic, timestamp=stamp)
    if errors:
        return IntakeResult(
            submission_id=submission.submission_id, accepted=False,
            duplicate=False, errors=tuple(errors), mapping_results=(),
            reverification_plan=None, synthetic=submission.synthetic,
            timestamp=stamp)

    recorded = dict(recorded_values or {})
    already_admitted = set(existing_admitted_decisions)
    mapping_results: list[MappingResult] = []
    admitted_any = False
    for mapping in submission.mappings:
        decision = decisions[mapping.decision_id]
        if mapping.decision_id in already_admitted:
            mapping_results.append(MappingResult(
                decision_id=mapping.decision_id,
                admission_status="ALREADY_ADMITTED", admitted=False,
                evidence_status=None, decision_status="ALREADY_ADMITTED",
                conflicts=(), remaining_fields=mapping.remaining_fields,
                reverification_required=False,
                message=(
                    "this decision already has an admitted response; a "
                    "superseding approved revision is required before another "
                    "admission can change it")))
            continue
        m39_response = EngineerResponse(
            decision_id=mapping.decision_id,
            engineer_name=submission.engineer_name,
            professional_role=submission.professional_role,
            response_date=submission.response_date,
            response_text=submission.response_text,
            supporting_document=document.file_name,
            document_revision=document.revision,
            document_sha256=document.sha256,
            evidence_location=submission.evidence_location,
            approval_status=submission.approval_status,
            outcome=mapping.outcome,
            resolves_decision=mapping.resolves_decision,
            additional_clarification_required=(
                mapping.additional_clarification_required),
            document_admitted=document.verified)
        valid, reason = validate_response(m39_response)
        if not valid:
            if str(submission.approval_status).upper() not in (
                    "SIGNED", "APPROVED"):
                admission_status = NOT_ADMITTED_INFORMAL
                decision_status = "NOT_ADMITTED_INFORMAL_COMMENT"
            elif not document.verified:
                admission_status = NOT_ADMITTED_UNVERIFIED
                decision_status = "NOT_ADMITTED_UNVERIFIED_DOCUMENT"
            else:
                admission_status = NOT_ADMITTED_INCOMPLETE
                decision_status = "NOT_ADMITTED_INCOMPLETE"
            mapping_results.append(MappingResult(
                decision_id=mapping.decision_id,
                admission_status=admission_status, admitted=False,
                evidence_status=None, decision_status=decision_status,
                conflicts=(), remaining_fields=mapping.fields,
                reverification_required=False, message=reason))
            continue
        admission = evaluate_admission(m39_response)
        conflicts = _claimed_conflicts(mapping, recorded)
        if admission.admitted or admission.admission_status == PARTIALLY_ADMITTED:
            admitted_any = True
            if conflicts:
                decision_status = "ADMITTED_CONFLICT_REQUIRES_RECONCILIATION"
            elif admission.admission_status == PARTIALLY_ADMITTED:
                decision_status = (
                    "PARTIALLY_ADMITTED_AWAITING_REVERIFICATION")
            else:
                decision_status = "ADMITTED_AWAITING_REVERIFICATION"
        elif admission.admission_status == REJECTED_ADMISSION:
            decision_status = "REJECTED"
        elif admission.admission_status == SUPERSEDED_ADMISSION:
            decision_status = "SUPERSEDED"
        elif admission.admission_status == NOT_ADMITTED_INFORMAL:
            decision_status = "NOT_ADMITTED_INFORMAL_COMMENT"
        elif admission.admission_status == NOT_ADMITTED_UNVERIFIED:
            decision_status = "NOT_ADMITTED_UNVERIFIED_DOCUMENT"
        else:
            decision_status = "NOT_ADMITTED_INCOMPLETE"
        mapping_results.append(MappingResult(
            decision_id=mapping.decision_id,
            admission_status=admission.admission_status,
            admitted=admission.admitted,
            evidence_status=admission.evidence_status,
            decision_status=decision_status,
            conflicts=conflicts,
            remaining_fields=(
                mapping.remaining_fields or (
                    () if mapping.resolves_decision else mapping.fields)),
            reverification_required=admission.reverification_required,
            message=admission.reason))

    plan = None
    if admitted_any:
        plan = build_reverification_plan(
            submission, tuple(mapping_results),
            decisions=decisions, m37_features=m37_features or {},
            m38_queries=m38_queries, m38_conflicts=m38_conflicts)
    return IntakeResult(
        submission_id=submission.submission_id, accepted=True,
        duplicate=False, errors=(), mapping_results=tuple(mapping_results),
        reverification_plan=plan, synthetic=submission.synthetic,
        timestamp=stamp)


def build_reverification_plan(
    submission: ResponseSubmission,
    mapping_results: Sequence[MappingResult],
    *,
    decisions: Mapping[str, Mapping[str, Any]],
    m37_features: Mapping[str, Any],
    m38_queries: Sequence[Mapping[str, Any]],
    m38_conflicts: Sequence[Mapping[str, Any]],
) -> ReverificationPlan:
    admitted = [
        item for item in mapping_results
        if item.admitted or item.admission_status == PARTIALLY_ADMITTED]
    decisions_ids = tuple(sorted({item.decision_id for item in admitted}))
    components: set[str] = set()
    connections: set[str] = set()
    fields: set[str] = set()
    field_keys: set[tuple[str, str, str]] = set()
    for mapping in submission.mappings:
        if mapping.decision_id not in decisions_ids:
            continue
        for field in (*mapping.fields, *mapping.remaining_fields):
            fields.add(field.field)
            field_keys.add(field.key())
            if field.entity_type == "PART":
                components.add(field.entity_id)
            else:
                connections.add(field.entity_id)
    detail_refs: set[str] = set()
    for decision_id in decisions_ids:
        for reference in decisions[decision_id].get("source_references") or ():
            match = re.search(
                r"detail\s+(\d{1,3}[A-Z]?/[A-Z]?\d{3,4})", str(reference))
            if match:
                detail_refs.add(match.group(1))
    m37_reconsider = []
    for detail in m37_features.get("details") or ():
        if detail.get("detail_reference") in detail_refs:
            m37_reconsider.append({
                "detail_reference": detail.get("detail_reference"),
                "page_number": (detail.get("bubble") or {}).get("page_number"),
                "callouts": [
                    callout.get("callout_id")
                    for callout in detail.get("callouts") or ()],
            })
    m38_reconsider = [
        dict(item) for item in m38_queries
        if (str(item.get("entity_id")), str(item.get("field"))) in {
            (field[1], field[2]) for field in field_keys}]
    conflicts = [
        dict(item) for item in m38_conflicts
        if str(item.get("entity_id")) in (components | connections)
        or str(item.get("field")) in fields]
    for result in admitted:
        conflicts.extend(dict(item) for item in result.conflicts)
    plan_id = "M40-RVP-" + hashlib.sha256(
        (submission.fingerprint + "|" + ",".join(decisions_ids)).encode()
    ).hexdigest()[:10].upper()
    return ReverificationPlan(
        plan_id=plan_id,
        submission_id=submission.submission_id,
        decisions=decisions_ids,
        affected_components=tuple(sorted(components)),
        affected_connections=tuple(sorted(connections)),
        affected_fields=tuple(sorted(fields)),
        m37_reconsider=tuple(m37_reconsider),
        m38_reconsider=tuple(m38_reconsider),
        conflicts_to_reconcile=tuple(conflicts),
        tests_to_rerun=(
            "tests/test_m37_multi_detail_engine.py",
            "tests/test_real_world_m37_multi_detail.py",
            "tests/test_m38_source_coverage_engine.py",
            "tests/test_real_world_m38_source_coverage.py",
            "tests/test_m39_engineering_clarification.py",
            "tests/test_real_world_m39_decision_closure.py",
            "tests/test_m40_response_intake.py",
            "tests/test_real_world_m40_response_intake.py",
        ),
        package_checks=(
            "package_coherence_audit",
            "M30-M39 preservation verification",
            "release-gate verification (all false)",
            "M37/M38 feature binding re-run",
            "M38 source coverage re-run",
        ),
        release_gates={
            "fabrication_ready": False,
            "engineering_approved": False,
            "independent_verification": False,
            "release_authorized": False,
        },
        status="REQUIRED",
        fabrication_ready=False,
        engineering_approved=False,
    )


def critical_operational_register(
    questions: Sequence[Any],
    intake_results: Sequence[IntakeResult] = (),
) -> dict[str, Any]:
    """Operational view of the 28 CRITICAL decisions."""
    critical = [item for item in questions if item.priority == "CRITICAL"]
    results_by_decision: dict[str, MappingResult] = {}
    for result in intake_results:
        for mapping in result.mapping_results:
            results_by_decision[mapping.decision_id] = mapping
    rows = []
    for question in critical:
        result = results_by_decision.get(question.decision_id)
        rows.append({
            "decision_id": question.decision_id,
            "question": question.question,
            "priority": question.priority,
            "affected_components": list(question.affected_components),
            "affected_connections": list(question.affected_connections),
            "affected_fields": list(question.affected_fields),
            "detail_references": list(question.detail_references),
            "source_references": list(question.source_references),
            "required_response": question.required_response,
            "response_received": bool(result),
            "admission_status": (
                result.admission_status if result else "NOT_ADMITTED"),
            "decision_status": (
                result.decision_status if result else "AWAITING_RESPONSE"),
            "reverification_status": (
                "REQUIRED" if result and result.reverification_required
                else "NOT_TRIGGERED"),
            "remaining_fields": (
                [item.as_dict() for item in result.remaining_fields]
                if result else [
                    {"field": field} for field in question.affected_fields]),
            "blocks_fabrication": True,
        })
    counts = {
        "critical_decisions": len(rows),
        "responses_received": sum(1 for row in rows if row["response_received"]),
        "responses_incomplete": sum(
            1 for row in rows
            if row["decision_status"] == "NOT_ADMITTED_INCOMPLETE"),
        "responses_rejected": sum(
            1 for row in rows if row["decision_status"] == "REJECTED"),
        "responses_admitted": sum(
            1 for row in rows if row["admission_status"] == ADMITTED),
        "decisions_partially_resolved": sum(
            1 for row in rows
            if row["decision_status"] == (
                "PARTIALLY_ADMITTED_AWAITING_REVERIFICATION")),
        "decisions_awaiting_reverification": sum(
            1 for row in rows
            if row["reverification_status"] == "REQUIRED"),
        "decisions_fully_reverified": sum(
            1 for row in rows
            if row["decision_status"] == "REVERIFIED_RESOLVED"),
        "decisions_still_blocking": sum(
            1 for row in rows if row["blocks_fabrication"]),
    }
    return {
        "schema": "steelspec-m40-critical-operational-register-1",
        "critical_decisions": rows,
        "counts": counts,
        "fabrication_ready": False,
        "engineering_approved": False,
        "statement": (
            "Every CRITICAL decision is shown with its response, admission, "
            "re-verification and blocking status. An unanswered question is "
            "never displayed as resolved."),
    }


def critical_dashboard(
    operational_register: Mapping[str, Any],
) -> dict[str, Any]:
    rows = list(operational_register.get("critical_decisions") or ())
    counts = dict(operational_register.get("counts") or {})
    return {
        "schema": "steelspec-m40-outstanding-critical-dashboard-1",
        "counts": counts,
        "rows": [
            {
                "decision_id": row["decision_id"],
                "priority": row["priority"],
                "response_received": row["response_received"],
                "admission_status": row["admission_status"],
                "decision_status": row["decision_status"],
                "reverification_status": row["reverification_status"],
                "blocks_fabrication": True,
            } for row in rows],
        "fabrication_ready": False,
        "engineering_approved": False,
        "statement": (
            "Outstanding CRITICAL decision dashboard. Counts are derived from "
            "the records, not hardcoded."),
    }


def audit_register(
    critical_rows: Sequence[Mapping[str, Any]], *, generated_on: str,
) -> dict[str, Any]:
    events = [{
        "event_id": "M40-EVENT-000",
        "event_type": "M40_INTAKE_INITIALISED",
        "timestamp": generated_on,
        "decision_id": None,
        "statement": (
            "M40 response intake and controlled re-admission workflow "
            "initialised. No response has been received."),
        "provenance": "M39 clarification package",
    }]
    for index, row in enumerate(critical_rows, start=1):
        events.append({
            "event_id": f"M40-EVENT-{index:03d}",
            "event_type": "AWAITING_RESPONSE",
            "timestamp": generated_on,
            "decision_id": row["decision_id"],
            "statement": (
                "The CRITICAL decision is awaiting a formal engineer response."),
            "provenance": "M39 decision review register",
        })
    return {
        "schema": "steelspec-m40-audit-provenance-1",
        "event_count": len(events),
        "events": events,
        "append_only": True,
        "statement": (
            "Append-only audit history. Responses, admissions and "
            "re-verification plans are added as new events; historical evidence "
            "is never overwritten."),
    }


def intake_specification() -> dict[str, Any]:
    return {
        "schema": "steelspec-m40-controlled-intake-1",
        "operational_scope": "28 CRITICAL decisions; the 71-decision M39 model is preserved",
        "reused_m39_interfaces": [
            "m39-decision-review-register.json",
            "m39-engineer-response-register.json",
            "m39-engineer-response-template.json",
            "m39-controlled-admission-specification.json",
            "m39-readmission-plan.json",
            "m39-outstanding-decision-dashboard.json",
            "engineering_clarification.validate_response",
            "engineering_clarification.evaluate_admission",
        ],
        "rules": [
            "A response must map explicitly to an existing decision and to "
            "fields the decision actually affects.",
            "Similar terminology is not a mapping.",
            "The supporting document must be verified against the admitted "
            "source/instruction registry.",
            "A signed response is not automatically correct or applicable.",
            "An informal, unsigned or unverified response never becomes "
            "evidence.",
            "A claimed value that contradicts existing admitted evidence is "
            "recorded as a conflict; the original evidence is preserved.",
            "Partial resolution must list the remaining fields.",
            "A response addressing multiple decisions keeps separate mappings "
            "and outcomes.",
            "Duplicate submissions are detected and do not change history.",
            "Admission is not decision resolution, feature re-verification, "
            "engineering approval or fabrication readiness.",
            "Every admitted or partially admitted response creates a mandatory "
            "M37/M38 re-verification plan.",
            "No release gate can be changed by M40.",
            "Synthetic fixtures are tagged and are never written to the "
            "production response register.",
        ],
        "release_gates": {
            "fabrication_ready": False,
            "engineering_approved": False,
            "independent_verification": False,
            "release_authorized": False,
        },
        "fabrication_ready": False,
        "engineering_approved": False,
    }
