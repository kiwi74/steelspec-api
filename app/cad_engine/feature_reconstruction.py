"""G1.4 — generic feature reconstruction and trust-boundary engine.

WHAT THIS IS
============
A small, feature-agnostic reconstruction layer over the existing SteelSpec evidence
primitives.  It provides:

  * a common FeatureField / FeatureSpec / FeatureReconstruction contract;
  * reuse of the canonical seven-status vocabulary in ``field_evidence_status``;
  * reuse of ``GeometryField`` / ``GeometrySource`` for value and provenance;
  * derivation records with an explicit fabrication-use role;
  * a registry for conventional, variant and provisional features;
  * a fail-closed, four-level approval and fabrication-permission model.

TRUST BOUNDARY
==============
A caller can construct any Python object, including approval records, verification
evidence, trust anchors and attestations, with every boolean set to True.  This module
never treats such an object as proof of a trusted verification.

The four levels are distinct:

  1. APPROVAL_RECORD_VALIDATED
       the typed approval record is structurally complete and internally consistent;
  2. VERIFICATION_EVIDENCE_VALIDATED
       the supplied authenticity, competence and independent-validation evidence is
       structurally complete and mutually consistent; it is still caller-asserted;
  3. TRUSTED_VERIFICATION_ATTESTATION_VERIFIED
       a TrustVerificationPort verifies a signed attestation against a pinned
       production trust anchor outside the caller's control;
  4. FABRICATION_PERMISSION_GRANTED
       reconstruction completeness AND levels 1-3 AND every production trust
       condition hold.

This module does not implement cryptographic key material, production keys, a
production trust anchor, a signature service or an external authority registry.
``UnavailableTrustVerifier`` is the only production verifier here and always returns
NOT_VERIFIED with ``NO_PRODUCTION_TRUST_ANCHOR_CONFIGURED``.

A caller who controls the Python process could supply a fake TrustVerificationPort to
the low-level gate.  That is outside the in-process trust model.  The real feature
reconstructors and runner never accept a verifier, anchor or attestation and always
use ``UnavailableTrustVerifier``; preventing process-level substitution requires a
future externally protected verification service and deployment isolation.

This module contains no feature-specific interpretation: no project, feature, mark,
sheet, section or section-size constants.  Feature modules supply evidence and
interpretation through the public contract only.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from typing import Any, Protocol, runtime_checkable

from app.cad_engine.field_evidence_status import (
    CONFLICTED,
    DECIDED_STATUSES,
    DERIVED,
    ENGINEERING_APPROVAL_REQUIRED,
    FACT,
    INFERENCE,
    NON_DECIDED_STATUSES,
    NOT_ESTABLISHED,
    STATUSES,
    UNRESOLVED,
    is_decided,
    resolve_status,
    validate_status,
)
from app.cad_engine.geometry_evidence import (
    GeometryField,
    GeometrySource,
    conflicted_field,
    derived_field,
    engineering_approval_required_field,
    fact_field,
    inference_field,
    not_established_field,
    unresolved_field,
)
from app.cad_engine.member_geometry_reconstruction import (
    ReconstructionRefused,
    admit_design_sources,
    design_evidence_source,
    validate_design_evidence_sources,
)

__all__ = [
    "FEATURE_RECONSTRUCTION_SCHEMA",
    "FEATURE_MILESTONE",
    "FEATURE_STATUS_PARTIAL",
    "FEATURE_STATUS_PROVISIONAL",
    "FEATURE_STATUS_BLOCKED",
    "FEATURE_SPEC_CONVENTIONAL",
    "FEATURE_SPEC_VARIATION",
    "FEATURE_SPEC_PROVISIONAL",
    "APPROVAL_RECORD_VALIDATED",
    "APPROVAL_RECORD_NOT_VALIDATED",
    "VERIFICATION_EVIDENCE_VALIDATED",
    "VERIFICATION_EVIDENCE_NOT_VALIDATED",
    "TRUSTED_VERIFICATION_ATTESTATION_VERIFIED",
    "TRUSTED_VERIFICATION_ATTESTATION_NOT_VERIFIED",
    "FABRICATION_PERMISSION_GRANTED",
    "FABRICATION_PERMISSION_NOT_GRANTED",
    "APPROVAL_EVIDENCE_ROLE",
    "APPROVAL_AUTHORITY_TYPES",
    "FORBIDDEN_APPROVAL_AUTHORITY_TYPES",
    "APPROVAL_DOCUMENT_TYPES",
    "APPROVAL_SCOPES",
    "SCOPE_AUTHORITY_TYPES",
    "FeatureReconstructionRefused",
    "DerivationInput",
    "FeatureDerivation",
    "FeatureField",
    "FeatureSpec",
    "ReconstructionCompleteness",
    "ApprovalRecordValidation",
    "EngineeringApprovalEvidence",
    "IndependentValidationEvidence",
    "ApprovalAuthenticityEvidence",
    "ScopeAuthorisation",
    "ApprovalAuthorityCompetence",
    "VerificationEvidenceValidation",
    "EngineeringApproval",
    "TrustedVerificationAttestation",
    "TrustAnchor",
    "TrustedAttestationVerification",
    "TrustVerificationPort",
    "UnavailableTrustVerifier",
    "FabricationPermission",
    "ApprovalState",
    "FeatureReconstruction",
    "FeatureReconstructor",
    "FeatureRegistry",
    "ProvisionalFeatureReconstructor",
    "PROVISIONAL_SPEC",
    "assess_reconstruction_completeness",
    "validate_engineering_approval_record",
    "validate_verification_evidence",
    "canonical_approval_payload_digest",
    "assess_fabrication_permission",
    "unapproved_approval_state",
    "stable_feature_id",
    "validate_feature_reconstruction",
    "generic_feature_contract",
    "admit_design_sources",
    "design_evidence_source",
    "validate_design_evidence_sources",
]

FEATURE_RECONSTRUCTION_SCHEMA = "steelspec-feature-reconstruction-1"
FEATURE_MILESTONE = "G1.4"
FEATURE_STATUS_PARTIAL = "PARTIAL_FEATURE_RECONSTRUCTION"
FEATURE_STATUS_PROVISIONAL = "PROVISIONAL_FEATURE"
FEATURE_STATUS_BLOCKED = "FEATURE_RECONSTRUCTION_BLOCKED"
FEATURE_SPEC_CONVENTIONAL = "CONVENTIONAL"
FEATURE_SPEC_VARIATION = "VARIATION"
FEATURE_SPEC_PROVISIONAL = "PROVISIONAL"

APPROVAL_RECORD_VALIDATED = "APPROVAL_RECORD_VALIDATED"
APPROVAL_RECORD_NOT_VALIDATED = "NOT_VALIDATED"
VERIFICATION_EVIDENCE_VALIDATED = "VERIFICATION_EVIDENCE_VALIDATED"
VERIFICATION_EVIDENCE_NOT_VALIDATED = "NOT_VALIDATED"
TRUSTED_VERIFICATION_ATTESTATION_VERIFIED = "TRUSTED_VERIFICATION_ATTESTATION_VERIFIED"
TRUSTED_VERIFICATION_ATTESTATION_NOT_VERIFIED = "NOT_VERIFIED"
FABRICATION_PERMISSION_GRANTED = "FABRICATION_PERMISSION_GRANTED"
FABRICATION_PERMISSION_NOT_GRANTED = "NOT_GRANTED"

APPROVAL_EVIDENCE_ROLE = "ENGINEERING_APPROVAL"
APPROVAL_AUTHORITY_TYPES = frozenset({
    "CHARTERED_ENGINEER",
    "ENGINEERING_FIRM",
    "AUTHORISED_REVIEWER",
    "BUILDING_CONSENT_AUTHORITY",
})
FORBIDDEN_APPROVAL_AUTHORITY_TYPES = frozenset({
    "FABRICATOR",
    "DRAFTSMAN",
    "SHOP",
    "CONTRACTOR",
    "SUPPLIER",
})
APPROVAL_DOCUMENT_TYPES = frozenset({
    "ENGINEERING_APPROVAL_LETTER",
    "REVIEW_CERTIFICATE",
    "DESIGN_CERTIFICATION",
    "FORMAL_APPROVAL_RECORD",
})
APPROVAL_SCOPES = frozenset({
    "STRUCTURAL_DESIGN",
    "CONNECTION_DESIGN",
    "DESIGN_COORDINATION",
    "FABRICATION_RELEASE",
})
#: Type alone is never competence.  These are the authority types that may hold the
#: corresponding scope *when* a verified, scope-specific authorisation is supplied.
SCOPE_AUTHORITY_TYPES = {
    "STRUCTURAL_DESIGN": frozenset({"CHARTERED_ENGINEER", "ENGINEERING_FIRM"}),
    "CONNECTION_DESIGN": frozenset({"CHARTERED_ENGINEER", "ENGINEERING_FIRM"}),
    "DESIGN_COORDINATION": frozenset({
        "CHARTERED_ENGINEER", "ENGINEERING_FIRM", "AUTHORISED_REVIEWER"}),
    "FABRICATION_RELEASE": frozenset({
        "CHARTERED_ENGINEER", "ENGINEERING_FIRM", "AUTHORISED_REVIEWER"}),
}

_PROHIBITED_APPROVAL_TOKENS = (
    "assy", "fab", "iso", "fabricat", "draughtsman",
    "a006-m30", "a006_m30", "a006/m30", "m30-production", "m30_production",
)
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class FeatureReconstructionRefused(ReconstructionRefused):
    """A feature-reconstruction or trust-boundary rule refused the operation."""


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _string_tuple(values: Sequence[Any] | None) -> tuple[str, ...]:
    return tuple(str(item) for item in values or () if str(item).strip())


def _sha(value: Any) -> str | None:
    text = _text(value)
    return text.lower() if text and _SHA256.match(text.lower()) else None


def _jsonable(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(item) for item in value]
    if dataclasses.is_dataclass(value):
        return _jsonable(dataclasses.asdict(value))
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _dataclass_digest(value: Any) -> str:
    """A deterministic digest of an evidence record, or empty when absent."""
    if value is None:
        return ""
    payload = (
        dataclasses.asdict(value) if dataclasses.is_dataclass(value)
        else dict(value) if isinstance(value, Mapping) else str(value))
    encoded = json.dumps(
        _jsonable(payload), sort_keys=True, separators=(",", ":"),
        default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _source_key(source: GeometrySource) -> tuple[str, str | None, int | None, str | None]:
    return (source.source_id, source.drawing_number, source.page_number,
            source.revision)


def _unique_sources(sources: Sequence[GeometrySource]) -> tuple[GeometrySource, ...]:
    found: dict[tuple, GeometrySource] = {}
    for source in sources:
        if not isinstance(source, GeometrySource):
            raise FeatureReconstructionRefused(
                "FEATURE_SOURCE_INVALID",
                "every source must be a GeometrySource.")
        found[_source_key(source)] = source
    return tuple(found[key] for key in sorted(
        found, key=lambda item: tuple("" if part is None else str(part)
                                      for part in item)))


# ======================================================================================
# Fields and derivations
# ======================================================================================
@dataclasses.dataclass(frozen=True)
class FeatureField:
    """One feature field over the canonical GeometryField status/provenance model."""

    geometry: GeometryField
    sources: tuple[GeometrySource, ...] = ()
    detail: str | None = None
    text: str | None = None
    calculation_inputs: tuple[Any, ...] = ()
    conflicts: tuple[str, ...] = ()
    unknown: tuple[str, ...] = ()
    annotations: Mapping[str, Any] = dataclasses.field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.geometry, GeometryField):
            raise FeatureReconstructionRefused(
                "FEATURE_FIELD_INVALID", "geometry must be a GeometryField.")
        for source in self.sources:
            if not isinstance(source, GeometrySource):
                raise FeatureReconstructionRefused(
                    "FEATURE_SOURCE_INVALID",
                    "every source must be a GeometrySource.")

    @property
    def field(self) -> str:
        return self.geometry.field

    @property
    def value(self) -> Any:
        return self.geometry.value

    @property
    def status(self) -> str:
        return self.geometry.status

    @property
    def unit(self) -> str | None:
        return self.geometry.unit

    @property
    def admitted(self) -> bool:
        return self.geometry.established

    @property
    def source(self) -> GeometrySource | None:
        return self.geometry.source

    @property
    def all_sources(self) -> tuple[GeometrySource, ...]:
        values = list(self.sources)
        if self.geometry.source is not None:
            values.insert(0, self.geometry.source)
        return _unique_sources(values)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "field": self.field,
            "value": _jsonable(self.value),
            "status": self.status,
            "admitted": self.admitted,
            "unit": self.unit,
            "statement": self.geometry.reason or "",
            "source": self.geometry.source.as_dict() if self.geometry.source else None,
            "sources": [source.as_dict() for source in self.all_sources],
            "detail": self.detail,
            "text": self.text,
            "calculation": self.geometry.calculation,
            "calculation_inputs": [_jsonable(item) for item in self.calculation_inputs],
            "conflicts": list(self.conflicts),
            "unknown": list(self.unknown),
            "annotations": _jsonable(dict(self.annotations)),
            "reason": self.geometry.reason,
            "conflict_id": self.geometry.conflict_id,
            "candidates": [_jsonable(item) for item in self.geometry.candidates],
        }


@dataclasses.dataclass(frozen=True)
class DerivationInput:
    name: str
    value: Any
    unit: str | None = None

    def __post_init__(self) -> None:
        if not _text(self.name):
            raise FeatureReconstructionRefused(
                "DERIVATION_INPUT_INVALID", "input name is required.")

    def as_mapping(self) -> dict[str, Any]:
        return {"name": self.name, "value": _jsonable(self.value), "unit": self.unit}


@dataclasses.dataclass(frozen=True)
class FeatureDerivation:
    derivation_id: str
    field: str
    formula: str
    inputs: tuple[DerivationInput, ...]
    result: Any
    unit: str | None
    role: str
    status: str
    sources: tuple[GeometrySource, ...]
    rounding: str | None = None
    fabrication_use: str = "PROHIBITED"
    conflicts: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for name in ("derivation_id", "field", "formula", "role"):
            if not _text(getattr(self, name)):
                raise FeatureReconstructionRefused(
                    "DERIVATION_INCOMPLETE", f"{name} is required.")
        validate_status(self.status)
        if self.fabrication_use not in ("PERMITTED_IF_DECIDED", "PROHIBITED"):
            raise FeatureReconstructionRefused(
                "DERIVATION_ROLE_INVALID",
                "fabrication_use must be PERMITTED_IF_DECIDED or PROHIBITED.")
        for source in self.sources:
            if not isinstance(source, GeometrySource):
                raise FeatureReconstructionRefused(
                    "DERIVATION_SOURCE_INVALID",
                    "derivation sources must be GeometrySource values.")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "derivation_id": self.derivation_id,
            "field": self.field,
            "formula": self.formula,
            "inputs": [item.as_mapping() for item in self.inputs],
            "result": _jsonable(self.result),
            "unit": self.unit,
            "rounding": self.rounding,
            "role": self.role,
            "status": self.status,
            "sources": [source.as_dict() for source in self.sources],
            "fabrication_use": self.fabrication_use,
            "conflicts": list(self.conflicts),
        }


# ======================================================================================
# Feature specification and completeness
# ======================================================================================
@dataclasses.dataclass(frozen=True)
class FeatureSpec:
    feature_type: str
    label: str
    required_fields: tuple[str, ...]
    critical_fields: tuple[str, ...]
    optional_fields: tuple[str, ...] = ()
    fabrication_fields: tuple[str, ...] = ()
    required_approval_scopes: tuple[str, ...] = ()
    variant: str = "BASE"
    status: str = FEATURE_SPEC_CONVENTIONAL
    interpretation_version: str = "1.0"

    def __post_init__(self) -> None:
        for name in ("feature_type", "label", "interpretation_version"):
            if not _text(getattr(self, name)):
                raise FeatureReconstructionRefused(
                    "FEATURE_SPEC_INCOMPLETE", f"{name} is required.")
        if self.status not in (
                FEATURE_SPEC_CONVENTIONAL, FEATURE_SPEC_VARIATION,
                FEATURE_SPEC_PROVISIONAL):
            raise FeatureReconstructionRefused(
                "FEATURE_SPEC_STATUS_INVALID",
                f"unknown feature spec status {self.status!r}.")
        for scope in self.required_approval_scopes:
            if scope not in APPROVAL_SCOPES:
                raise FeatureReconstructionRefused(
                    "FEATURE_SPEC_SCOPE_INVALID",
                    f"unknown approval scope {scope!r}.")
        for label, values in (
                ("required_fields", self.required_fields),
                ("critical_fields", self.critical_fields),
                ("optional_fields", self.optional_fields),
                ("fabrication_fields", self.fabrication_fields)):
            if len(set(values)) != len(values):
                raise FeatureReconstructionRefused(
                    "FEATURE_SPEC_DUPLICATE_FIELD",
                    f"{label} contains a duplicate name.")
        if not set(self.fabrication_fields).issubset(
                set(self.required_fields) | set(self.critical_fields)
                | set(self.optional_fields)):
            raise FeatureReconstructionRefused(
                "FEATURE_SPEC_FABRICATION_FIELD_UNDECLARED",
                "every fabrication field must also be declared.")


@dataclasses.dataclass(frozen=True)
class ReconstructionCompleteness:
    reconstruction_complete: bool
    blocking_fields: tuple[str, ...]
    blocking_statuses: tuple[str, ...]
    statement: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "reconstruction_complete": self.reconstruction_complete,
            "blocking_fields": list(self.blocking_fields),
            "blocking_statuses": list(self.blocking_statuses),
            "statement": self.statement,
        }


def assess_reconstruction_completeness(
    fields: Sequence[FeatureField], spec: FeatureSpec,
) -> ReconstructionCompleteness:
    """Assess reconstruction completeness only; never engineering approval."""
    by_name = {field.field: field for field in fields}
    blocking: list[str] = []
    blocking_statuses: list[str] = []
    for name in tuple(spec.required_fields) + tuple(spec.critical_fields):
        field = by_name.get(name)
        if field is None:
            blocking.append(f"{name}: missing")
            blocking_statuses.append(NOT_ESTABLISHED)
            continue
        if name in spec.required_fields and not field.admitted:
            blocking.append(f"{name}: required field is {field.status}")
            blocking_statuses.append(field.status)
        elif name in spec.critical_fields and not is_decided(field.status):
            blocking.append(f"{name}: critical field is {field.status}")
            blocking_statuses.append(field.status)
    for field in fields:
        if field.status == ENGINEERING_APPROVAL_REQUIRED:
            if field.field not in blocking:
                blocking.append(f"{field.field}: engineering approval required")
                blocking_statuses.append(field.status)
    complete = not blocking
    return ReconstructionCompleteness(
        reconstruction_complete=complete,
        blocking_fields=tuple(blocking),
        blocking_statuses=tuple(dict.fromkeys(blocking_statuses)),
        statement=(
            "Reconstruction is complete for the declared required and critical fields. "
            "Completeness is not engineering approval and is not fabrication permission."
            if complete else
            "Reconstruction is incomplete: " + "; ".join(blocking) + ". "
            "Incompleteness blocks fabrication permission."))


# ======================================================================================
# Approval record and verification evidence (levels 1 and 2)
# ======================================================================================
@dataclasses.dataclass(frozen=True)
class IndependentValidationEvidence:
    validated: bool
    validator_identity: str
    validator_authority: str
    validator_authority_type: str
    method: str
    validation_reference: str
    supporting_document_reference: str
    supporting_document_sha256: str
    supporting_document_obtained: bool
    supporting_document_sha256_matched: bool
    validator_independent_of_approver: bool
    validator_independent_of_record_submitter: bool
    validated_at: str | None = None
    conflicts: tuple[str, ...] = ()


@dataclasses.dataclass(frozen=True)
class EngineeringApprovalEvidence:
    approval_id: str
    evidence_role: str
    approving_authority: str
    authority_type: str
    approver_identity: str
    record_submitter_identity: str
    feature_id: str
    feature_type: str
    scope: tuple[str, ...]
    approval_statement: str
    document_type: str
    document_reference: str
    document_sha256: str
    issued_at: str | None
    independent_validation: IndependentValidationEvidence
    restrictions: tuple[str, ...] = ()


@dataclasses.dataclass(frozen=True)
class ApprovalAuthenticityEvidence:
    approval_id: str
    document_reference: str
    document_obtained: bool
    calculated_from_obtained_document: bool
    declared_sha256: str
    calculated_sha256: str
    verification_method: str
    verification_reference: str
    verifier_identity: str
    verifier_authority: str
    verified_at: str | None = None
    synthetic_test_only: bool = False


@dataclasses.dataclass(frozen=True)
class ScopeAuthorisation:
    scope: str
    authority_identity: str
    authority_type: str
    approver_identity: str
    approver_authorised_representative: bool
    competent_for_scope: bool
    competence_evidence_reference: str
    competence_evidence_sha256: str
    competence_evidence_obtained: bool
    verification_reference: str
    verified: bool


@dataclasses.dataclass(frozen=True)
class ApprovalAuthorityCompetence:
    authority_identity: str
    authority_type: str
    approver_identity: str
    scope_authorisations: tuple[ScopeAuthorisation, ...]
    statement: str = ""


@dataclasses.dataclass(frozen=True)
class ApprovalRecordValidation:
    record_validated: bool
    record_status: str
    approval_id: str | None
    feature_id: str | None
    feature_type: str | None
    scope: tuple[str, ...]
    blocking_reasons: tuple[str, ...]
    statement: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "record_validated": self.record_validated,
            "record_status": self.record_status,
            "approval_id": self.approval_id,
            "feature_id": self.feature_id,
            "feature_type": self.feature_type,
            "scope": list(self.scope),
            "blocking_reasons": list(self.blocking_reasons),
            "statement": self.statement,
        }


@dataclasses.dataclass(frozen=True)
class VerificationEvidenceValidation:
    verification_evidence_validated: bool
    verification_status: str
    authenticity_evidence_consistent: bool
    authority_competence_evidence_consistent: bool
    independent_validation_evidence_consistent: bool
    blocking_reasons: tuple[str, ...]
    statement: str
    authenticity_evidence_digest: str = ""
    authority_competence_evidence_digest: str = ""
    independent_validation_evidence_digest: str = ""
    canonical_payload_digest: str = ""

    def as_mapping(self) -> dict[str, Any]:
        return {
            "verification_evidence_validated": self.verification_evidence_validated,
            "verification_status": self.verification_status,
            "authenticity_evidence_consistent": (
                self.authenticity_evidence_consistent),
            "authority_competence_evidence_consistent": (
                self.authority_competence_evidence_consistent),
            "independent_validation_evidence_consistent": (
                self.independent_validation_evidence_consistent),
            "blocking_reasons": list(self.blocking_reasons),
            "statement": self.statement,
            "authenticity_evidence_digest": self.authenticity_evidence_digest,
            "authority_competence_evidence_digest": (
                self.authority_competence_evidence_digest),
            "independent_validation_evidence_digest": (
                self.independent_validation_evidence_digest),
            "canonical_payload_digest": self.canonical_payload_digest,
        }


def _design_sha_set(
    design_sources: Mapping[str, Mapping[str, Any]],
) -> set[str]:
    values: set[str] = set()
    for row in design_sources.values():
        for key in ("sha256", "expected_sha256", "actual_sha256"):
            value = _sha(row.get(key))
            if value:
                values.add(value)
    return values


def _design_file_names(
    design_sources: Mapping[str, Mapping[str, Any]],
) -> set[str]:
    return {
        str(row.get("file_name") or "").rsplit("/", 1)[-1].lower()
        for row in design_sources.values() if row.get("file_name")
    }


def _forbidden_text(value: Any) -> bool:
    blob = str(value or "").lower()
    return any(token in blob for token in _PROHIBITED_APPROVAL_TOKENS)


def validate_engineering_approval_record(
    evidence: EngineeringApprovalEvidence | None,
    *,
    feature_id: str,
    feature_type: str,
    required_scopes: Sequence[str],
    design_sources: Mapping[str, Mapping[str, Any]],
) -> ApprovalRecordValidation:
    """Level 1: structural/consistency validation only.  Not authenticity."""
    reasons: list[str] = []
    if evidence is None:
        return ApprovalRecordValidation(
            record_validated=False,
            record_status=APPROVAL_RECORD_NOT_VALIDATED,
            approval_id=None, feature_id=feature_id, feature_type=feature_type,
            scope=(), blocking_reasons=("no approval evidence supplied",),
            statement=(
                "No typed approval record exists. APPROVAL_RECORD_VALIDATED is "
                "false; this is not an authenticity finding."))
    if not isinstance(evidence, EngineeringApprovalEvidence):
        return ApprovalRecordValidation(
            record_validated=False,
            record_status=APPROVAL_RECORD_NOT_VALIDATED,
            approval_id=None, feature_id=feature_id, feature_type=feature_type,
            scope=(), blocking_reasons=(
                "approval evidence must be a typed EngineeringApprovalEvidence",),
            statement=(
                "The supplied value is not a typed approval record. Level 1 is false."))
    for name in (
            "approval_id", "evidence_role", "approving_authority",
            "authority_type", "approver_identity", "record_submitter_identity",
            "feature_id", "feature_type", "approval_statement",
            "document_type", "document_reference", "document_sha256"):
        if not _text(getattr(evidence, name)):
            reasons.append(f"{name} is missing")
    if evidence.evidence_role != APPROVAL_EVIDENCE_ROLE:
        reasons.append("evidence_role is not ENGINEERING_APPROVAL")
    if evidence.authority_type not in APPROVAL_AUTHORITY_TYPES:
        reasons.append("authority_type is not a recognised approval authority")
    if evidence.authority_type in FORBIDDEN_APPROVAL_AUTHORITY_TYPES:
        reasons.append("authority_type is fabrication-side")
    if evidence.document_type not in APPROVAL_DOCUMENT_TYPES:
        reasons.append("document_type is not a recognised approval document")
    if _text(evidence.document_sha256) and not _sha(evidence.document_sha256):
        reasons.append("document_sha256 is not a lowercase 64-character digest")
    if evidence.document_sha256.lower() in _design_sha_set(design_sources):
        reasons.append("document_sha256 is an admitted design-document SHA")
    base_name = str(evidence.document_reference or "").rsplit("/", 1)[-1].lower()
    if base_name in _design_file_names(design_sources):
        reasons.append("document_reference is an admitted design document")
    if _forbidden_text(evidence.approving_authority) \
            or _forbidden_text(evidence.document_reference):
        reasons.append("approval names a fabrication-side source or authority")
    if evidence.feature_id != feature_id:
        reasons.append("feature_id does not match the target feature")
    if evidence.feature_type != feature_type:
        reasons.append("feature_type does not match the target feature")
    scopes = tuple(evidence.scope or ())
    if not scopes:
        reasons.append("approval scope is empty")
    for scope in scopes:
        if scope not in APPROVAL_SCOPES:
            reasons.append(f"unknown approval scope {scope!r}")
    for scope in required_scopes:
        if scope not in scopes:
            reasons.append(f"required scope {scope!r} is not covered")
    validation = evidence.independent_validation
    if not isinstance(validation, IndependentValidationEvidence):
        reasons.append("independent validation evidence is not typed")
    else:
        if not _text(validation.validator_identity):
            reasons.append("validator identity is missing")
        if validation.validator_identity.casefold() == (
                evidence.approver_identity or "").casefold():
            reasons.append("declared validator is the approver")
        if validation.validator_identity.casefold() == (
                evidence.record_submitter_identity or "").casefold():
            reasons.append("declared validator is the record submitter")
    validated = not reasons
    return ApprovalRecordValidation(
        record_validated=validated,
        record_status=(
            APPROVAL_RECORD_VALIDATED if validated
            else APPROVAL_RECORD_NOT_VALIDATED),
        approval_id=evidence.approval_id or None,
        feature_id=evidence.feature_id or None,
        feature_type=evidence.feature_type or None,
        scope=scopes,
        blocking_reasons=tuple(reasons),
        statement=(
            "The typed approval record is structurally and internally consistent. "
            "This does not establish authenticity and does not grant permission."
            if validated else
            "The typed approval record failed structural validation: "
            + "; ".join(reasons) + "."))


def _scope_authorisation_ok(
    competence: ApprovalAuthorityCompetence,
    scope: str,
    evidence: EngineeringApprovalEvidence,
) -> bool:
    allowed_types = SCOPE_AUTHORITY_TYPES.get(scope, frozenset())
    for item in competence.scope_authorisations:
        if not isinstance(item, ScopeAuthorisation) or item.scope != scope:
            continue
        if item.authority_identity != evidence.approving_authority:
            continue
        if item.authority_type != evidence.authority_type:
            continue
        if item.authority_type not in allowed_types:
            continue
        if item.approver_identity != evidence.approver_identity:
            continue
        if not item.approver_authorised_representative:
            continue
        if not item.competent_for_scope or not item.verified:
            continue
        if not item.competence_evidence_obtained:
            continue
        if not _sha(item.competence_evidence_sha256):
            continue
        if not _text(item.competence_evidence_reference):
            continue
        if not _text(item.verification_reference):
            continue
        return True
    return False


def validate_verification_evidence(
    authenticity: ApprovalAuthenticityEvidence | None,
    competence: ApprovalAuthorityCompetence | None,
    independent_validation: IndependentValidationEvidence | None,
    *,
    record: EngineeringApprovalEvidence | None,
    record_validation: ApprovalRecordValidation,
    feature_id: str,
    feature_type: str,
    required_scopes: Sequence[str],
    design_sources: Mapping[str, Mapping[str, Any]],
) -> VerificationEvidenceValidation:
    """Level 2: consistency of caller-supplied verification evidence.  Not trust."""
    reasons: list[str] = []
    if record is None or not isinstance(record, EngineeringApprovalEvidence):
        reasons.append("no typed approval record")
    else:
        # Re-derive level 1 from the exact record supplied to level 2.  A
        # caller-supplied ApprovalRecordValidation must describe this record,
        # not merely some other record with the same approval/feature identity.
        expected_validation = validate_engineering_approval_record(
            record, feature_id=feature_id, feature_type=feature_type,
            required_scopes=required_scopes, design_sources=design_sources)
        if not expected_validation.record_validated:
            reasons.append(
                "level 1 re-validation of the supplied record failed: "
                + "; ".join(expected_validation.blocking_reasons))
        if (
            record_validation.approval_id != expected_validation.approval_id
            or record_validation.feature_id != expected_validation.feature_id
            or record_validation.feature_type
            != expected_validation.feature_type
            or set(record_validation.scope or ())
            != set(expected_validation.scope or ())
        ):
            reasons.append(
                "level 1 validation does not describe the supplied approval "
                "record")
    if not record_validation.record_validated:
        reasons.append("level 1 approval record validation is false")
    authenticity_ok = False
    if not isinstance(authenticity, ApprovalAuthenticityEvidence):
        reasons.append("authenticity evidence is not typed")
    else:
        authenticity_ok = True
        if record is not None:
            if authenticity.approval_id != record.approval_id:
                authenticity_ok = False
                reasons.append("authenticity approval_id does not match")
            if authenticity.document_reference != record.document_reference:
                authenticity_ok = False
                reasons.append("authenticity document reference does not match")
            if authenticity.declared_sha256.lower() != (
                    record.document_sha256 or "").lower():
                authenticity_ok = False
                reasons.append("authenticity declared SHA does not match the record")
        if not authenticity.document_obtained:
            authenticity_ok = False
            reasons.append("approval document was not obtained")
        if not authenticity.calculated_from_obtained_document:
            authenticity_ok = False
            reasons.append("SHA was not calculated from the obtained document")
        calculated = _sha(authenticity.calculated_sha256)
        declared = _sha(authenticity.declared_sha256)
        if calculated is None or declared is None:
            authenticity_ok = False
            reasons.append("authenticity SHA is not a valid digest")
        elif calculated != declared:
            authenticity_ok = False
            reasons.append("calculated SHA does not match the declared SHA")
        if calculated and calculated in _design_sha_set(design_sources):
            authenticity_ok = False
            reasons.append("calculated SHA is an admitted design-document SHA")
        if not _text(authenticity.verifier_identity) \
                or not _text(authenticity.verifier_authority):
            authenticity_ok = False
            reasons.append("verifier identity/authority is missing")
        if record is not None:
            if authenticity.verifier_identity.casefold() == (
                    record.approver_identity or "").casefold():
                authenticity_ok = False
                reasons.append("verifier is the approver")
            if authenticity.verifier_identity.casefold() == (
                    record.record_submitter_identity or "").casefold():
                authenticity_ok = False
                reasons.append("verifier is the record submitter")

    competence_ok = False
    if not isinstance(competence, ApprovalAuthorityCompetence):
        reasons.append("authority competence evidence is not typed")
    elif record is None:
        reasons.append("competence cannot be checked without a record")
    else:
        competence_ok = True
        if competence.authority_identity != record.approving_authority:
            competence_ok = False
            reasons.append("competence authority does not match the record")
        if competence.authority_type != record.authority_type:
            competence_ok = False
            reasons.append("competence authority type does not match the record")
        if competence.approver_identity != record.approver_identity:
            competence_ok = False
            reasons.append("competence approver does not match the record")
        for scope in required_scopes:
            if not _scope_authorisation_ok(competence, scope, record):
                competence_ok = False
                reasons.append(
                    f"no verified scope-specific competence for {scope!r}")

    independent_ok = False
    if not isinstance(independent_validation, IndependentValidationEvidence):
        reasons.append("independent validation evidence is not typed")
    else:
        independent_ok = True
        validation = independent_validation
        if not validation.validated:
            independent_ok = False
            reasons.append("independent validation is not validated")
        for name in ("validator_identity", "validator_authority",
                     "validator_authority_type", "method",
                     "validation_reference", "supporting_document_reference",
                     "supporting_document_sha256"):
            if not _text(getattr(validation, name)):
                independent_ok = False
                reasons.append(f"independent validation {name} is missing")
        if validation.validator_authority_type not in APPROVAL_AUTHORITY_TYPES:
            independent_ok = False
            reasons.append("validator authority type is not recognised")
        if not validation.supporting_document_obtained:
            independent_ok = False
            reasons.append("independent validation supporting document was not obtained")
        if not validation.supporting_document_sha256_matched:
            independent_ok = False
            reasons.append("independent validation supporting SHA was not matched")
        if not _sha(validation.supporting_document_sha256):
            independent_ok = False
            reasons.append("independent validation supporting SHA is invalid")
        if not validation.validator_independent_of_approver:
            independent_ok = False
            reasons.append("validator is not independent of the approver")
        if not validation.validator_independent_of_record_submitter:
            independent_ok = False
            reasons.append("validator is not independent of the record submitter")
        if validation.conflicts:
            independent_ok = False
            reasons.append("independent validation records unresolved conflicts")
        if record is not None:
            if validation.validator_identity.casefold() == (
                    record.approver_identity or "").casefold():
                independent_ok = False
                reasons.append("validator is the approver")
            if validation.validator_identity.casefold() == (
                    record.record_submitter_identity or "").casefold():
                independent_ok = False
                reasons.append("validator is the record submitter")

    validated = bool(
        record_validation.record_validated and authenticity_ok
        and competence_ok and independent_ok and not reasons)
    result = VerificationEvidenceValidation(
        verification_evidence_validated=validated,
        verification_status=(
            VERIFICATION_EVIDENCE_VALIDATED if validated
            else VERIFICATION_EVIDENCE_NOT_VALIDATED),
        authenticity_evidence_consistent=authenticity_ok,
        authority_competence_evidence_consistent=competence_ok,
        independent_validation_evidence_consistent=independent_ok,
        blocking_reasons=tuple(dict.fromkeys(reasons)),
        statement=(
            "The supplied verification evidence is internally consistent. "
            "It remains caller-asserted and is not trusted until a trusted "
            "verification attestation is verified."
            if validated else
            "Verification evidence is incomplete or inconsistent: "
            + "; ".join(dict.fromkeys(reasons)) + "."),
        authenticity_evidence_digest=(
            _dataclass_digest(authenticity)
            if isinstance(authenticity, ApprovalAuthenticityEvidence) else ""),
        authority_competence_evidence_digest=(
            _dataclass_digest(competence)
            if isinstance(competence, ApprovalAuthorityCompetence) else ""),
        independent_validation_evidence_digest=(
            _dataclass_digest(independent_validation)
            if isinstance(independent_validation, IndependentValidationEvidence)
            else ""),
    )
    if validated:
        result = dataclasses.replace(
            result,
            canonical_payload_digest=canonical_approval_payload_digest(
                record, result, record_validation=record_validation,
                feature_id=feature_id, feature_type=feature_type,
                required_scopes=required_scopes))
    return result


# ======================================================================================
# Trusted attestation (level 3) and the trust boundary
# ======================================================================================
@dataclasses.dataclass(frozen=True)
class TrustedVerificationAttestation:
    attestation_id: str
    approval_id: str
    feature_id: str
    feature_type: str
    scope: tuple[str, ...]
    verifier_authority: str
    trust_anchor_id: str
    signed_payload_digest: str
    signature_algorithm: str
    signature: str
    issued_at: str
    expires_at: str | None = None
    revocation_reference: str | None = None
    synthetic_test_only: bool = False


@dataclasses.dataclass(frozen=True)
class TrustAnchor:
    anchor_id: str
    verifier_authority: str
    public_key: str
    authorised_scopes: tuple[str, ...]
    valid_from: str
    valid_to: str | None = None
    revoked: bool = False
    revocation_reference: str | None = None
    synthetic_test_only: bool = False


@dataclasses.dataclass(frozen=True)
class TrustedAttestationVerification:
    trusted_attestation_verified: bool
    attestation_status: str
    attestation_id: str | None
    approval_id: str | None
    feature_id: str | None
    feature_type: str | None
    scope: tuple[str, ...]
    verifier_authority: str | None
    trust_anchor_id: str | None
    production_trust_anchor_used: bool
    signature_verified: bool
    payload_digest_matched: bool
    trust_anchor_authorised_for_scope: bool
    verifier_authority_authorised: bool
    attestation_within_validity_window: bool
    attestation_not_revoked: bool
    synthetic_test_only: bool
    blocking_reasons: tuple[str, ...]
    statement: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "trusted_attestation_verified": self.trusted_attestation_verified,
            "attestation_status": self.attestation_status,
            "attestation_id": self.attestation_id,
            "approval_id": self.approval_id,
            "feature_id": self.feature_id,
            "feature_type": self.feature_type,
            "scope": list(self.scope),
            "verifier_authority": self.verifier_authority,
            "trust_anchor_id": self.trust_anchor_id,
            "production_trust_anchor_used": self.production_trust_anchor_used,
            "signature_verified": self.signature_verified,
            "payload_digest_matched": self.payload_digest_matched,
            "trust_anchor_authorised_for_scope": (
                self.trust_anchor_authorised_for_scope),
            "verifier_authority_authorised": self.verifier_authority_authorised,
            "attestation_within_validity_window": (
                self.attestation_within_validity_window),
            "attestation_not_revoked": self.attestation_not_revoked,
            "synthetic_test_only": self.synthetic_test_only,
            "blocking_reasons": list(self.blocking_reasons),
            "statement": self.statement,
        }


@runtime_checkable
class TrustVerificationPort(Protocol):
    """The only path that may establish trusted verification."""

    def verify_attestation(
        self,
        attestation: TrustedVerificationAttestation | None,
        *,
        payload_digest: str,
        feature_id: str,
        feature_type: str,
        required_scopes: Sequence[str],
    ) -> TrustedAttestationVerification:
        ...


class UnavailableTrustVerifier:
    """The G1.4 production verifier: no trust anchor exists, so it always fails."""

    def verify_attestation(
        self,
        attestation: TrustedVerificationAttestation | None,
        *,
        payload_digest: str,
        feature_id: str,
        feature_type: str,
        required_scopes: Sequence[str],
    ) -> TrustedAttestationVerification:
        return TrustedAttestationVerification(
            trusted_attestation_verified=False,
            attestation_status=TRUSTED_VERIFICATION_ATTESTATION_NOT_VERIFIED,
            attestation_id=attestation.attestation_id if attestation else None,
            approval_id=attestation.approval_id if attestation else None,
            feature_id=attestation.feature_id if attestation else feature_id,
            feature_type=attestation.feature_type if attestation else feature_type,
            scope=tuple(attestation.scope) if attestation else (),
            verifier_authority=attestation.verifier_authority if attestation else None,
            trust_anchor_id=attestation.trust_anchor_id if attestation else None,
            production_trust_anchor_used=False,
            signature_verified=False,
            payload_digest_matched=False,
            trust_anchor_authorised_for_scope=False,
            verifier_authority_authorised=False,
            attestation_within_validity_window=False,
            attestation_not_revoked=False,
            synthetic_test_only=False,
            blocking_reasons=("NO_PRODUCTION_TRUST_ANCHOR_CONFIGURED",),
            statement=(
                "Production trust-anchor verification is not configured in G1.4. "
                "No trusted attestation can be established."))


def _verification_evidence_payload(
    validation: VerificationEvidenceValidation | None,
) -> dict[str, Any] | None:
    if validation is None:
        return None
    return {
        "verification_evidence_validated": (
            validation.verification_evidence_validated),
        "authenticity_evidence_consistent": (
            validation.authenticity_evidence_consistent),
        "authority_competence_evidence_consistent": (
            validation.authority_competence_evidence_consistent),
        "independent_validation_evidence_consistent": (
            validation.independent_validation_evidence_consistent),
        "authenticity_evidence_digest": (
            validation.authenticity_evidence_digest),
        "authority_competence_evidence_digest": (
            validation.authority_competence_evidence_digest),
        "independent_validation_evidence_digest": (
            validation.independent_validation_evidence_digest),
        "blocking_reasons": list(validation.blocking_reasons),
    }


def canonical_approval_payload_digest(
    record: EngineeringApprovalEvidence | None,
    evidence_validation: VerificationEvidenceValidation | None,
    *,
    record_validation: ApprovalRecordValidation | None,
    feature_id: str,
    feature_type: str,
    required_scopes: Sequence[str],
) -> str:
    """A deterministic digest binding the record, level 1 validation,
    verification evidence and feature."""
    payload = {
        "approval": {
            "approval_id": record.approval_id if record else None,
            "approving_authority": record.approving_authority if record else None,
            "authority_type": record.authority_type if record else None,
            "approver_identity": record.approver_identity if record else None,
            "record_submitter_identity": (
                record.record_submitter_identity if record else None),
            "feature_id": record.feature_id if record else None,
            "feature_type": record.feature_type if record else None,
            "scope": sorted(record.scope) if record else [],
            "document_type": record.document_type if record else None,
            "document_reference": record.document_reference if record else None,
            "document_sha256": record.document_sha256 if record else None,
            "independent_validator": (
                record.independent_validation.validator_identity
                if record and record.independent_validation else None),
        },
        "record_validation": (
            {
                "record_validated": record_validation.record_validated,
                "approval_id": record_validation.approval_id,
                "feature_id": record_validation.feature_id,
                "feature_type": record_validation.feature_type,
                "scope": sorted(record_validation.scope or ()),
            }
            if record_validation is not None else None),
        "verification_evidence": _verification_evidence_payload(
            evidence_validation),
        "feature_id": feature_id,
        "feature_type": feature_type,
        "required_scopes": sorted(required_scopes),
    }
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


# ======================================================================================
# Fabrication permission (level 4)
# ======================================================================================
@dataclasses.dataclass(frozen=True)
class FabricationPermission:
    fabrication_permission_granted: bool
    logical_gate_satisfied: bool
    permission_status: str
    context: str
    cad_permitted: bool
    fabrication_package_permitted: bool
    basis: tuple[str, ...]
    completeness_alone_insufficient: bool = True
    record_validation_alone_insufficient: bool = True
    verification_evidence_alone_insufficient: bool = True
    synthetic_test_only: bool = False
    statement: str = ""

    def as_mapping(self) -> dict[str, Any]:
        return {
            "fabrication_permission_granted": self.fabrication_permission_granted,
            "logical_gate_satisfied": self.logical_gate_satisfied,
            "permission_status": self.permission_status,
            "context": self.context,
            "cad_permitted": self.cad_permitted,
            "fabrication_package_permitted": self.fabrication_package_permitted,
            "basis": list(self.basis),
            "completeness_alone_insufficient": self.completeness_alone_insufficient,
            "record_validation_alone_insufficient": (
                self.record_validation_alone_insufficient),
            "verification_evidence_alone_insufficient": (
                self.verification_evidence_alone_insufficient),
            "synthetic_test_only": self.synthetic_test_only,
            "statement": self.statement,
        }


def assess_fabrication_permission(
    *,
    feature_id: str,
    feature_type: str,
    completeness: ReconstructionCompleteness,
    record_validation: ApprovalRecordValidation,
    evidence_validation: VerificationEvidenceValidation,
    attestation: TrustedVerificationAttestation | None,
    payload_digest: str,
    required_scopes: Sequence[str],
    trust_verifier: TrustVerificationPort,
    context: str = "PRODUCTION",
) -> FabricationPermission:
    """Level 4: the only function that may grant fabrication permission.

    It invokes the trusted verification port.  It never accepts a caller-supplied
    verification result as proof, and a boolean or completeness-only argument is
    refused.
    """
    if not isinstance(completeness, ReconstructionCompleteness):
        raise FeatureReconstructionRefused(
            "COMPLETENESS_INPUT_INVALID",
            "completeness must be a ReconstructionCompleteness; a boolean or "
            "completeness-only assertion cannot grant permission.")
    if not isinstance(record_validation, ApprovalRecordValidation):
        raise FeatureReconstructionRefused(
            "RECORD_VALIDATION_INPUT_INVALID",
            "record_validation must be an ApprovalRecordValidation.")
    if not isinstance(evidence_validation, VerificationEvidenceValidation):
        raise FeatureReconstructionRefused(
            "VERIFICATION_EVIDENCE_INPUT_INVALID",
            "evidence_validation must be a VerificationEvidenceValidation.")
    if not hasattr(trust_verifier, "verify_attestation"):
        raise FeatureReconstructionRefused(
            "TRUST_VERIFIER_UNAVAILABLE",
            "a TrustVerificationPort is required; no trusted verification can be "
            "inferred from caller data.")
    if context not in ("PRODUCTION", "TEST"):
        raise FeatureReconstructionRefused(
            "PERMISSION_CONTEXT_INVALID", "context must be PRODUCTION or TEST.")
    verification = trust_verifier.verify_attestation(
        attestation,
        payload_digest=payload_digest,
        feature_id=feature_id,
        feature_type=feature_type,
        required_scopes=required_scopes)
    if not isinstance(verification, TrustedAttestationVerification):
        raise FeatureReconstructionRefused(
            "TRUST_VERIFICATION_RESULT_INVALID",
            "the trust verifier must return a TrustedAttestationVerification.")

    checks = (
        ("reconstruction_complete", completeness.reconstruction_complete),
        ("record_validated", record_validation.record_validated),
        ("verification_evidence_validated",
         evidence_validation.verification_evidence_validated),
        ("attestation_present", attestation is not None),
        ("trusted_attestation_verified",
         verification.trusted_attestation_verified),
        ("feature_identity_match",
         attestation is not None
         and attestation.feature_id == feature_id
         and attestation.feature_type == feature_type),
        ("scope_match",
         attestation is not None
         and set(required_scopes).issubset(set(attestation.scope))),
    )
    production_checks = (
        ("production_trust_anchor_used", verification.production_trust_anchor_used),
        ("signature_verified", verification.signature_verified),
        ("payload_digest_matched", verification.payload_digest_matched),
        ("trust_anchor_authorised_for_scope",
         verification.trust_anchor_authorised_for_scope),
        ("verifier_authority_authorised",
         verification.verifier_authority_authorised),
        ("attestation_within_validity_window",
         verification.attestation_within_validity_window),
        ("attestation_not_revoked", verification.attestation_not_revoked),
        ("not_synthetic", not verification.synthetic_test_only),
        ("production_context", context == "PRODUCTION"),
    )
    binding_checks = (
        ("record_approval_matches_attestation",
         attestation is not None
         and record_validation.approval_id == attestation.approval_id),
        ("record_feature_matches",
         record_validation.feature_id == feature_id
         and record_validation.feature_type == feature_type),
        ("record_scope_covers_required",
         set(required_scopes).issubset(
             set(record_validation.scope or ()))),
        ("attestation_scope_within_record_scope",
         attestation is not None
         and set(attestation.scope).issubset(
             set(record_validation.scope or ()))),
        ("verification_approval_matches_attestation",
         attestation is not None
         and verification.approval_id == attestation.approval_id),
        ("verification_feature_matches",
         verification.feature_id == feature_id
         and verification.feature_type == feature_type),
        ("verification_scope_matches_attestation",
         attestation is not None
         and set(verification.scope) == set(attestation.scope)),
        ("payload_digest_bound_to_evidence",
         bool(payload_digest)
         and bool(evidence_validation.canonical_payload_digest)
         and payload_digest == evidence_validation.canonical_payload_digest),
        ("attestation_payload_matches",
         attestation is not None
         and attestation.signed_payload_digest == payload_digest),
    )
    logical_gate = all(value for _, value in checks + binding_checks)
    production_gate = logical_gate and all(value for _, value in production_checks)
    basis = tuple(
        f"{name}={'true' if value else 'false'}"
        for name, value in checks + binding_checks + production_checks)
    granted = bool(context == "PRODUCTION" and production_gate)
    if context == "TEST":
        statement = (
            "TEST context: the logical gate may be satisfied, but no production "
            "fabrication permission is granted.")
    elif granted:
        statement = (
            "Fabrication permission is granted only because reconstruction "
            "completeness, level 1, level 2 and a production trusted attestation "
            "all verified.")
    else:
        statement = (
            "Fabrication permission is NOT granted. Completeness alone, record "
            "validation alone and caller-constructed verification evidence are "
            "insufficient.")
    return FabricationPermission(
        fabrication_permission_granted=granted,
        logical_gate_satisfied=logical_gate,
        permission_status=(
            FABRICATION_PERMISSION_GRANTED if granted
            else FABRICATION_PERMISSION_NOT_GRANTED),
        context=context,
        cad_permitted=granted,
        fabrication_package_permitted=granted,
        basis=basis,
        synthetic_test_only=verification.synthetic_test_only,
        statement=statement)


@dataclasses.dataclass(frozen=True)
class EngineeringApproval:
    """The three approval levels together; it is not fabrication permission.

    ``engineering_approved`` is a derived summary only.  The permission gate uses the
    three explicit level results and never this property alone.
    """

    feature_id: str
    feature_type: str
    record_validation: ApprovalRecordValidation
    verification_evidence_validation: VerificationEvidenceValidation
    trusted_attestation_verification: TrustedAttestationVerification

    @property
    def record_validated(self) -> bool:
        return self.record_validation.record_validated

    @property
    def verification_evidence_validated(self) -> bool:
        return self.verification_evidence_validation.verification_evidence_validated

    @property
    def trusted_attestation_verified(self) -> bool:
        return self.trusted_attestation_verification.trusted_attestation_verified

    @property
    def engineering_approved(self) -> bool:
        """Derived summary only; never fabrication permission."""
        return bool(
            self.record_validated and self.verification_evidence_validated
            and self.trusted_attestation_verified)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "feature_id": self.feature_id,
            "feature_type": self.feature_type,
            "record_validated": self.record_validated,
            "verification_evidence_validated": (
                self.verification_evidence_validated),
            "trusted_attestation_verified": self.trusted_attestation_verified,
            "engineering_approved": self.engineering_approved,
            "derived_from": [
                "record_validated",
                "verification_evidence_validated",
                "trusted_attestation_verified",
            ],
            "is_fabrication_permission": False,
            "record_validation": self.record_validation.as_mapping(),
            "verification_evidence_validation": (
                self.verification_evidence_validation.as_mapping()),
            "trusted_attestation_verification": (
                self.trusted_attestation_verification.as_mapping()),
        }


@dataclasses.dataclass(frozen=True)
class ApprovalState:
    engineering_approval: EngineeringApproval
    approval_record_validation: ApprovalRecordValidation
    verification_evidence_validation: VerificationEvidenceValidation
    trusted_attestation_verification: TrustedAttestationVerification
    fabrication_permission: FabricationPermission

    def as_mapping(self) -> dict[str, Any]:
        return {
            "engineering_approval": self.engineering_approval.as_mapping(),
            "approval_record_validation": (
                self.approval_record_validation.as_mapping()),
            "verification_evidence_validation": (
                self.verification_evidence_validation.as_mapping()),
            "trusted_attestation_verification": (
                self.trusted_attestation_verification.as_mapping()),
            "fabrication_permission": self.fabrication_permission.as_mapping(),
        }


def unapproved_approval_state(
    *,
    feature_id: str,
    feature_type: str,
    required_scopes: Sequence[str],
    completeness: ReconstructionCompleteness,
    design_sources: Mapping[str, Mapping[str, Any]],
) -> ApprovalState:
    """The fail-closed state used by every real feature in this milestone."""
    record_validation = validate_engineering_approval_record(
        None, feature_id=feature_id, feature_type=feature_type,
        required_scopes=required_scopes, design_sources=design_sources)
    evidence_validation = validate_verification_evidence(
        None, None, None, record=None, record_validation=record_validation,
        feature_id=feature_id, feature_type=feature_type,
        required_scopes=required_scopes, design_sources=design_sources)
    verifier = UnavailableTrustVerifier()
    attestation_verification = verifier.verify_attestation(
        None, payload_digest="", feature_id=feature_id,
        feature_type=feature_type, required_scopes=required_scopes)
    permission = assess_fabrication_permission(
        feature_id=feature_id, feature_type=feature_type,
        completeness=completeness, record_validation=record_validation,
        evidence_validation=evidence_validation,
        attestation=None, payload_digest="",
        required_scopes=required_scopes, trust_verifier=verifier,
        context="PRODUCTION")
    return ApprovalState(
        engineering_approval=EngineeringApproval(
            feature_id=feature_id, feature_type=feature_type,
            record_validation=record_validation,
            verification_evidence_validation=evidence_validation,
            trusted_attestation_verification=attestation_verification),
        approval_record_validation=record_validation,
        verification_evidence_validation=evidence_validation,
        trusted_attestation_verification=attestation_verification,
        fabrication_permission=permission)


# ======================================================================================
# Feature reconstruction result
# ======================================================================================
@dataclasses.dataclass(frozen=True)
class FeatureReconstruction:
    schema: str
    milestone: str
    feature_id: str
    feature_type: str
    variant: str
    identity: str
    identity_status: str
    scope: Mapping[str, Any]
    overall_status: str
    fields: tuple[FeatureField, ...]
    derivations: tuple[FeatureDerivation, ...]
    unresolved_fields: tuple[str, ...]
    blockers: tuple[str, ...]
    sources: tuple[GeometrySource, ...]
    completeness: ReconstructionCompleteness
    approval_record_validation: ApprovalRecordValidation
    verification_evidence_validation: VerificationEvidenceValidation
    trusted_attestation_verification: TrustedAttestationVerification
    fabrication_permission: FabricationPermission
    capabilities: Mapping[str, Any]
    notes: tuple[str, ...]

    def field(self, name: str) -> FeatureField:
        for item in self.fields:
            if item.field == name:
                return item
        raise KeyError(name)

    @property
    def engineering_approval(self) -> EngineeringApproval:
        return EngineeringApproval(
            feature_id=self.feature_id, feature_type=self.feature_type,
            record_validation=self.approval_record_validation,
            verification_evidence_validation=(
                self.verification_evidence_validation),
            trusted_attestation_verification=(
                self.trusted_attestation_verification))

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "milestone": self.milestone,
            "feature_id": self.feature_id,
            "feature_type": self.feature_type,
            "variant": self.variant,
            "identity": self.identity,
            "identity_status": self.identity_status,
            "scope": _jsonable(dict(self.scope)),
            "overall_status": self.overall_status,
            "field_order": [item.field for item in self.fields],
            "fields": {item.field: item.as_mapping() for item in self.fields},
            "derivations": [item.as_mapping() for item in self.derivations],
            "unresolved_fields": list(self.unresolved_fields),
            "blockers": list(self.blockers),
            "sources": [source.as_dict() for source in self.sources],
            "completeness": self.completeness.as_mapping(),
            "engineering_approval": self.engineering_approval.as_mapping(),
            "approval_record_validation": (
                self.approval_record_validation.as_mapping()),
            "verification_evidence_validation": (
                self.verification_evidence_validation.as_mapping()),
            "trusted_attestation_verification": (
                self.trusted_attestation_verification.as_mapping()),
            "fabrication_permission": self.fabrication_permission.as_mapping(),
            "capabilities": _jsonable(dict(self.capabilities)),
            "notes": list(self.notes),
            "downstream_contract": {
                "reconstruction_complete_is_not_fabrication_permission": True,
                "record_validation_is_not_authenticity": True,
                "verification_evidence_is_not_trust": True,
                "trusted_attestation_requires_external_verification": True,
                "design_evidence_is_not_engineering_approval": True,
                "fabrication_requires": [
                    "reconstruction_complete",
                    "record_validated",
                    "verification_evidence_validated",
                    "trusted_attestation_verified",
                    "production_trust_anchor_used",
                    "scope_and_feature_match",
                    "scope_specific_authority_competence",
                    "supported_independent_validation",
                ],
            },
        }

    def csv_rows(self) -> list[dict[str, Any]]:
        columns = (
            "field", "value", "status", "admitted", "unit", "statement",
            "source_id", "file_name", "role", "sha256", "sheet", "page",
            "revision", "detail", "calculation", "conflicts", "unknown",
        )
        rows: list[dict[str, Any]] = []
        for item in self.fields:
            mapping = item.as_mapping()
            source = mapping.get("source") or {}
            rows.append({
                "field": mapping["field"],
                "value": _csv_value(mapping.get("value")),
                "status": mapping["status"],
                "admitted": mapping["admitted"],
                "unit": mapping.get("unit"),
                "statement": mapping.get("statement"),
                "source_id": source.get("source_id"),
                "file_name": source.get("file_name"),
                "role": source.get("role"),
                "sha256": source.get("document_sha256"),
                "sheet": source.get("drawing_number"),
                "page": source.get("page_number"),
                "revision": source.get("revision"),
                "detail": mapping.get("detail"),
                "calculation": mapping.get("calculation"),
                "conflicts": _csv_value(mapping.get("conflicts")),
                "unknown": _csv_value(mapping.get("unknown")),
            })
        return rows


def _csv_value(value: Any) -> Any:
    if isinstance(value, (list, tuple, dict)):
        return json.dumps(_jsonable(value), sort_keys=True, default=str)
    return value


def stable_feature_id(feature_type: str, payload: Mapping[str, Any]) -> str:
    """A deterministic feature identity; no timestamps, paths or run order."""
    encoded = json.dumps(
        {"feature_type": feature_type, "payload": _jsonable(dict(payload))},
        sort_keys=True, separators=(",", ":"), default=str)
    digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:16].upper()
    return f"{FEATURE_MILESTONE}-{feature_type}-{digest}"


def validate_feature_reconstruction(
    reconstruction: FeatureReconstruction, spec: FeatureSpec,
) -> None:
    """Enforce status, provenance, derivation and permission discipline."""
    names = {field.field for field in reconstruction.fields}
    for name in tuple(spec.required_fields) + tuple(spec.critical_fields):
        if name not in names:
            raise FeatureReconstructionRefused(
                "FEATURE_FIELD_MISSING",
                f"{name!r} is declared by the feature spec but absent.")
    by_name = {field.field: field for field in reconstruction.fields}
    derivations_by_field: dict[str, list[FeatureDerivation]] = {}
    for derivation in reconstruction.derivations:
        derivations_by_field.setdefault(derivation.field, []).append(derivation)
    for field in reconstruction.fields:
        if field.status in DECIDED_STATUSES:
            if field.source is None:
                raise FeatureReconstructionRefused(
                    "DECIDED_FIELD_WITHOUT_SOURCE",
                    f"{field.field}: a decided field requires an admitted source.")
            if field.status == DERIVED and not _text(field.geometry.calculation):
                raise FeatureReconstructionRefused(
                    "DERIVED_FIELD_WITHOUT_CALCULATION",
                    f"{field.field}: a DERIVED field requires a calculation.")
            if field.status == DERIVED:
                matches = [
                    item for item in derivations_by_field.get(field.field, ())
                    if item.result == field.value or (
                        _jsonable(item.result) == _jsonable(field.value))]
                if not matches:
                    raise FeatureReconstructionRefused(
                        "DERIVED_FIELD_WITHOUT_DERIVATION",
                        f"{field.field}: no matching derivation record.")
    for field_name in spec.fabrication_fields:
        field = by_name.get(field_name)
        if field is None:
            continue
        for derivation in derivations_by_field.get(field_name, ()):
            if derivation.role == "SLOPE_GEOMETRY_ONLY" and field.status in (
                    DECIDED_STATUSES):
                raise FeatureReconstructionRefused(
                    "SLOPE_GEOMETRY_IS_NOT_A_FABRICATION_DIMENSION",
                    f"{field_name}: slope geometry may not populate a fabrication "
                    "field.")
            if derivation.fabrication_use == "PROHIBITED" and field.status in (
                    DECIDED_STATUSES):
                raise FeatureReconstructionRefused(
                    "PROHIBITED_DERIVATION_IN_FABRICATION_FIELD",
                    f"{field_name}: a prohibited derivation may not populate a "
                    "fabrication field.")
    recomputed = assess_reconstruction_completeness(
        reconstruction.fields, spec)
    if recomputed.reconstruction_complete != (
            reconstruction.completeness.reconstruction_complete):
        raise FeatureReconstructionRefused(
            "COMPLETENESS_OVERRIDE_REFUSED",
            "reconstruction completeness must be computed from the fields, not "
            "supplied by the caller.")
    permission = reconstruction.fabrication_permission
    if permission.fabrication_permission_granted:
        if not recomputed.reconstruction_complete:
            raise FeatureReconstructionRefused(
                "PERMISSION_WITHOUT_COMPLETENESS",
                "fabrication permission cannot be granted to an incomplete "
                "reconstruction.")
        if not reconstruction.trusted_attestation_verification.trusted_attestation_verified:
            raise FeatureReconstructionRefused(
                "PERMISSION_WITHOUT_TRUSTED_ATTESTATION",
                "fabrication permission requires a verified trusted attestation.")
        if reconstruction.trusted_attestation_verification.synthetic_test_only:
            raise FeatureReconstructionRefused(
                "SYNTHETIC_ATTESTATION_CANNOT_GRANT_PERMISSION",
                "synthetic test attestation cannot grant fabrication permission.")


# ======================================================================================
# Reconstructor protocol and registry
# ======================================================================================
@runtime_checkable
class FeatureReconstructor(Protocol):
    spec: FeatureSpec

    def reconstruct(
        self,
        evidence: Mapping[str, Any] | Any | None = None,
        *,
        admitted_sources: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> FeatureReconstruction:
        ...


class FeatureRegistry:
    """Explicit composition of feature reconstructors; no built-in feature types."""

    def __init__(self) -> None:
        self._constructors: dict[tuple[str, str], FeatureReconstructor] = {}

    def register(self, reconstructor: FeatureReconstructor) -> None:
        if not isinstance(getattr(reconstructor, "spec", None), FeatureSpec):
            raise FeatureReconstructionRefused(
                "RECONSTRUCTOR_SPEC_INVALID",
                "a reconstructor must expose a FeatureSpec.")
        key = (reconstructor.spec.feature_type, reconstructor.spec.variant)
        if key in self._constructors:
            raise FeatureReconstructionRefused(
                "DUPLICATE_FEATURE_REGISTRATION",
                f"feature {key!r} is already registered.")
        self._constructors[key] = reconstructor

    def resolve(
        self, feature_type: str, variant: str | None = None,
    ) -> tuple[FeatureReconstructor | None, str | None]:
        requested = variant or "BASE"
        exact = self._constructors.get((feature_type, requested))
        if exact is not None:
            return exact, requested
        base = self._constructors.get((feature_type, "BASE"))
        if base is not None:
            return base, requested
        return None, requested

    def feature_types(self) -> tuple[tuple[str, str], ...]:
        return tuple(sorted(self._constructors))

    def reconstruct(
        self,
        feature_type: str,
        evidence: Mapping[str, Any] | Any | None = None,
        *,
        variant: str | None = None,
        admitted_sources: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> FeatureReconstruction:
        constructor, requested = self.resolve(feature_type, variant)
        if constructor is None:
            provisional = ProvisionalFeatureReconstructor()
            return provisional.reconstruct(
                evidence, admitted_sources=admitted_sources)
        result = constructor.reconstruct(
            evidence, admitted_sources=admitted_sources)
        if constructor.spec.variant != requested:
            return _mark_unregistered_variant(result, requested)
        return result


def _mark_unregistered_variant(
    result: FeatureReconstruction, requested_variant: str,
) -> FeatureReconstruction:
    field = FeatureField(
        geometry=not_established_field(
            result.feature_type, result.feature_id, "variant_status",
            reason=(
                f"variant {requested_variant!r} is not registered; the base "
                "interpretation is not silently extended to it.")),
        unknown=(
            "variant-specific interpretation is not established",
            "a registered variation is required before this variant is used",),
        annotations={"requested_variant": requested_variant,
                     "variant_registered": False},
    )
    fields = result.fields + (field,)
    blocking_fields = tuple(result.completeness.blocking_fields) + (
        "variant_status",)
    blocking_statuses = tuple(result.completeness.blocking_statuses) + (
        field.status,)
    completeness = ReconstructionCompleteness(
        reconstruction_complete=False,
        blocking_fields=blocking_fields,
        blocking_statuses=blocking_statuses,
        statement=(
            "The requested variant is not registered. Variant-specific "
            "interpretation remains NOT_ESTABLISHED; no permission follows."))
    permission = dataclasses.replace(
        result.fabrication_permission,
        fabrication_permission_granted=False,
        logical_gate_satisfied=False,
        permission_status=FABRICATION_PERMISSION_NOT_GRANTED,
        cad_permitted=False,
        fabrication_package_permitted=False,
        statement=(
            "The requested variant is not registered; fabrication permission is "
            "not granted."))
    return dataclasses.replace(
        result, variant=requested_variant, fields=fields,
        completeness=completeness, fabrication_permission=permission)


PROVISIONAL_SPEC = FeatureSpec(
    feature_type="UNCLASSIFIED",
    label="Provisional feature representation",
    required_fields=("identity",),
    critical_fields=(
        "identity", "section", "geometry", "connections", "quantity",
        "grade", "fabrication", "cut_length", "end_conditions",
        "orientation"),
    status=FEATURE_SPEC_PROVISIONAL,
    interpretation_version="1.0")


class ProvisionalFeatureReconstructor:
    """A safe container for an unfamiliar feature; not recognition or inference.

    The caller supplies any printed identity/section and its admitted source.  The
    reconstructor records only what was supplied, marks every other field
    NOT_ESTABLISHED and invents no geometry or engineering decision.
    """

    spec = PROVISIONAL_SPEC

    def reconstruct(
        self,
        evidence: Mapping[str, Any] | Any | None = None,
        *,
        admitted_sources: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> FeatureReconstruction:
        evidence = evidence if isinstance(evidence, Mapping) else {}
        admitted = (
            admit_design_sources(admitted_sources)
            if admitted_sources else {})
        if admitted:
            validate_design_evidence_sources(evidence, admitted)
        label = _text(evidence.get("mark")) or _text(evidence.get("label"))
        section = _text(evidence.get("section"))
        source = evidence.get("source")
        if isinstance(source, Mapping):
            source = _geometry_source_from_mapping(source)
        if source is not None and not isinstance(source, GeometrySource):
            raise FeatureReconstructionRefused(
                "PROVISIONAL_SOURCE_INVALID",
                "the supplied source must be a GeometrySource.")
        if source is not None and not admitted:
            raise FeatureReconstructionRefused(
                "PROVISIONAL_ADMITTED_SOURCES_REQUIRED",
                "an admitted design-source index is required before a printed "
                "value can be represented as FACT.")
        if source is not None:
            admitted_row = admitted.get(source.source_id)
            if admitted_row is None:
                raise FeatureReconstructionRefused(
                    "PROVISIONAL_SOURCE_NOT_ADMITTED",
                    f"source {source.source_id!r} is not in the admitted design "
                    "index.")
            expected_sha = str(
                admitted_row.get("sha256")
                or admitted_row.get("expected_sha256") or "").lower()
            if not source.document_sha256 or not _sha(source.document_sha256):
                raise FeatureReconstructionRefused(
                    "PROVISIONAL_SOURCE_SHA_REQUIRED",
                    "an admitted SHA-256 is required for a provisional FACT.")
            if expected_sha and source.document_sha256.lower() != expected_sha:
                raise FeatureReconstructionRefused(
                    "SOURCE_SHA_MISMATCH",
                    "the provisional source SHA does not match the admitted "
                    "design source.")
            if source.file_name and admitted_row.get("file_name") \
                    and source.file_name != admitted_row["file_name"]:
                raise FeatureReconstructionRefused(
                    "SOURCE_FILE_MISMATCH",
                    "the provisional source file does not match the admitted "
                    "design source.")
            if source.role and admitted_row.get("role") \
                    and source.role != admitted_row["role"]:
                raise FeatureReconstructionRefused(
                    "SOURCE_ROLE_MISMATCH",
                    "the provisional source role does not match the admitted "
                    "design source.")
        entity_id = label or "UNCLASSIFIED"
        fields: list[FeatureField] = []
        if label and source is not None:
            fields.append(FeatureField(
                geometry=fact_field(
                    "UNCLASSIFIED", entity_id, "identity", label, source=source),
                detail="printed label supplied by the caller",
                text=label,
                annotations={"supplied_by_caller": True}))
        else:
            fields.append(FeatureField(
                geometry=not_established_field(
                    "UNCLASSIFIED", entity_id, "identity",
                    reason=(
                        "no printed identity and admitted source were supplied; "
                        "the reconstructor does not guess.")),
                unknown=("printed identity", "admitted source")))
        if section and source is not None:
            fields.append(FeatureField(
                geometry=fact_field(
                    "UNCLASSIFIED", entity_id, "section", section,
                    source=source),
                text=section,
                annotations={"supplied_by_caller": True}))
        else:
            fields.append(FeatureField(
                geometry=not_established_field(
                    "UNCLASSIFIED", entity_id, "section",
                    reason=(
                        "no printed section and admitted source were supplied.")),
                unknown=("printed section",)))
        for name in PROVISIONAL_SPEC.critical_fields:
            if name in ("identity", "section"):
                continue
            fields.append(FeatureField(
                geometry=not_established_field(
                    "UNCLASSIFIED", entity_id, name,
                    reason=(
                        "no interpretation rule exists for this feature type; "
                        "no geometry is invented.")),
                unknown=(f"{name} interpretation",)))
        sources = _unique_sources([
            field.source for field in fields if field.source is not None])
        completeness = assess_reconstruction_completeness(fields, PROVISIONAL_SPEC)
        approval = unapproved_approval_state(
            feature_id=entity_id,
            feature_type="UNCLASSIFIED",
            required_scopes=(),
            completeness=completeness,
            design_sources=admitted or {})
        feature_id = stable_feature_id(
            "UNCLASSIFIED",
            {"label": label, "section": section,
             "sources": [source.as_dict() for source in sources]})
        result = FeatureReconstruction(
            schema=FEATURE_RECONSTRUCTION_SCHEMA,
            milestone=FEATURE_MILESTONE,
            feature_id=feature_id,
            feature_type="UNCLASSIFIED",
            variant="PROVISIONAL",
            identity=entity_id,
            identity_status=(
                FACT if label and source is not None else NOT_ESTABLISHED),
            scope={
                "representation": "PROVISIONAL_SAFE_CONTAINER",
                "requested_feature_type": evidence.get("feature_type"),
                "autonomous_interpretation": False,
            },
            overall_status=FEATURE_STATUS_PROVISIONAL,
            fields=tuple(fields),
            derivations=(),
            unresolved_fields=tuple(
                field.field for field in fields if not field.admitted),
            blockers=(
                "No interpretation rule exists for this feature type.",
                "Every unprinted or uninterpreted field remains NOT_ESTABLISHED.",
                "No geometry, connection, quantity, grade or fabrication "
                "dimension is invented.",
            ),
            sources=sources,
            completeness=completeness,
            approval_record_validation=approval.approval_record_validation,
            verification_evidence_validation=(
                approval.verification_evidence_validation),
            trusted_attestation_verification=(
                approval.trusted_attestation_verification),
            fabrication_permission=approval.fabrication_permission,
            capabilities={
                "safe_representation": True,
                "autonomous_feature_recognition": False,
                "automatic_evidence_extraction": False,
                "autonomous_interpretation": False,
                "geometry_invention": False,
                "real_world_authenticity_proven": False,
            },
            notes=(
                "Provisional representation only. It is not autonomous feature "
                "recognition, automatic evidence extraction or interpretation.",
                "No geometry or engineering decision is inferred.",
                "No engineering approval or fabrication permission is claimed.",
            ))
        validate_feature_reconstruction(result, PROVISIONAL_SPEC)
        return result


def _geometry_source_from_mapping(value: Mapping[str, Any]) -> GeometrySource:
    return GeometrySource(
        source_id=str(value.get("source_id") or ""),
        file_name=str(value.get("file_name") or ""),
        role=str(value.get("role") or ""),
        drawing_number=value.get("drawing_number") or value.get("sheet"),
        revision=value.get("revision"),
        page_number=value.get("page_number") or value.get("page"),
        detail_reference=value.get("detail_reference") or value.get("detail"),
        annotation_reference=value.get("annotation_reference"),
        bbox=value.get("bbox"),
        document_sha256=value.get("document_sha256") or value.get("sha256"),
        interpretation=value.get("interpretation") or value.get("citation"),
        scope_limitation=value.get("scope_limitation"))


def generic_feature_contract() -> Mapping[str, Any]:
    """Machine-readable description of the generic contract (no feature values)."""
    return {
        "schema": FEATURE_RECONSTRUCTION_SCHEMA,
        "milestone": FEATURE_MILESTONE,
        "statuses": list(STATUSES),
        "decided_statuses": sorted(DECIDED_STATUSES),
        "non_decided_statuses": sorted(NON_DECIDED_STATUSES),
        "approval_levels": [
            APPROVAL_RECORD_VALIDATED,
            VERIFICATION_EVIDENCE_VALIDATED,
            TRUSTED_VERIFICATION_ATTESTATION_VERIFIED,
            FABRICATION_PERMISSION_GRANTED,
        ],
        "approval_authority_types": sorted(APPROVAL_AUTHORITY_TYPES),
        "forbidden_approval_authority_types": sorted(
            FORBIDDEN_APPROVAL_AUTHORITY_TYPES),
        "approval_document_types": sorted(APPROVAL_DOCUMENT_TYPES),
        "approval_scopes": sorted(APPROVAL_SCOPES),
        "scope_authority_types": {
            scope: sorted(types) for scope, types in SCOPE_AUTHORITY_TYPES.items()},
        "trust_boundary": {
            "caller_constructed_records_are_trusted": False,
            "trusted_attestation_requires_external_verification": True,
            "production_trust_anchor_configured": False,
            "production_signature_verifier_implemented": False,
            "real_world_authenticity_proven": False,
        },
        "downstream_contract": {
            "reconstruction_complete_is_not_fabrication_permission": True,
            "record_validation_is_not_authenticity": True,
            "verification_evidence_is_not_trust": True,
        },
    }
