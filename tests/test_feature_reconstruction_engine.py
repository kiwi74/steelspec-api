"""G1.4 — generic feature reconstruction and trust-boundary tests."""
from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest

from app.cad_engine.feature_reconstruction import (
    APPROVAL_RECORD_VALIDATED,
    APPROVAL_SCOPES,
    FEATURE_SPEC_CONVENTIONAL,
    FEATURE_STATUS_PROVISIONAL,
    STATUSES,
    ApprovalAuthenticityEvidence,
    ApprovalAuthorityCompetence,
    ApprovalRecordValidation,
    EngineeringApproval,
    EngineeringApprovalEvidence,
    FeatureDerivation,
    FeatureField,
    FeatureReconstruction,
    FeatureReconstructionRefused,
    FeatureRegistry,
    FeatureSpec,
    IndependentValidationEvidence,
    ProvisionalFeatureReconstructor,
    ReconstructionCompleteness,
    ScopeAuthorisation,
    TrustAnchor,
    TrustedAttestationVerification,
    TrustedVerificationAttestation,
    UnavailableTrustVerifier,
    VerificationEvidenceValidation,
    assess_fabrication_permission,
    assess_reconstruction_completeness,
    canonical_approval_payload_digest,
    generic_feature_contract,
    stable_feature_id,
    validate_engineering_approval_record,
    validate_feature_reconstruction,
    validate_verification_evidence,
)
from app.cad_engine.field_evidence_status import (
    CONFLICTED,
    DERIVED,
    ENGINEERING_APPROVAL_REQUIRED,
    FACT,
    INFERENCE,
    NOT_ESTABLISHED,
    UNRESOLVED,
)
from app.cad_engine.geometry_evidence import (
    GeometryField,
    GeometryRefused,
    GeometrySource,
    conflicted_field,
    derived_field,
    fact_field,
    not_established_field,
)
from app.cad_engine.member_geometry_reconstruction import (
    ReconstructionRefused,
)
from app.cad_engine.sarsfield_feature_interpretations import (
    B17FeatureAdapter,
    ST2FeatureReconstructor,
    ST2_SECTION_EE_SPEC,
    default_sarsfield_design_sources,
    build_default_registry,
)

REPO = Path(__file__).resolve().parents[1]
GENERIC_SOURCE = REPO / "app" / "cad_engine" / "feature_reconstruction.py"
FEATURE_SOURCE = REPO / "app" / "cad_engine" / "sarsfield_feature_interpretations.py"

SID_S = "a006-design-structural-38958"
SID_A1 = "a006-design-architectural-a1-160318"
SID_A3 = "a006-design-architectural-a3-160318"


def _sources():
    return default_sarsfield_design_sources()


def _source(source_id: str = SID_S) -> GeometrySource:
    row = _sources()[source_id]
    return GeometrySource(
        source_id=source_id, file_name=row["file_name"], role=row["role"],
        drawing_number="S101", page_number=4, revision="F",
        document_sha256=row["sha256"])


def _complete_feature():
    spec = FeatureSpec(
        feature_type="TEST_FEATURE", label="Test feature",
        required_fields=("value",), critical_fields=("value",))
    field = FeatureField(
        geometry=fact_field(
            "TEST_FEATURE", "TEST", "value", 1, source=_source()))
    completeness = assess_reconstruction_completeness((field,), spec)
    return spec, (field,), completeness


def _synthetic_independent() -> IndependentValidationEvidence:
    return IndependentValidationEvidence(
        validated=True,
        validator_identity="TEST-VALIDATOR",
        validator_authority="Test Independent Reviewer",
        validator_authority_type="AUTHORISED_REVIEWER",
        method="Independent review",
        validation_reference="TEST-VALIDATION-001",
        supporting_document_reference="TEST-ONLY-validation.pdf",
        supporting_document_sha256="b" * 64,
        supporting_document_obtained=True,
        supporting_document_sha256_matched=True,
        validator_independent_of_approver=True,
        validator_independent_of_record_submitter=True,
        conflicts=())


def _synthetic_record(
    *, feature_id: str = "TEST-FEATURE",
    feature_type: str = "TEST_FEATURE",
    scope: tuple[str, ...] = ("STRUCTURAL_DESIGN",),
    authority_type: str = "CHARTERED_ENGINEER",
    document_sha256: str = "a" * 64,
    validator_identity: str = "TEST-VALIDATOR",
) -> EngineeringApprovalEvidence:
    return EngineeringApprovalEvidence(
        approval_id="TEST-APPROVAL-001",
        evidence_role="ENGINEERING_APPROVAL",
        approving_authority="Test Engineering Authority",
        authority_type=authority_type,
        approver_identity="TEST-APPROVER",
        record_submitter_identity="TEST-SUBMITTER",
        feature_id=feature_id,
        feature_type=feature_type,
        scope=scope,
        approval_statement="Synthetic approval for logical-gate tests only.",
        document_type="ENGINEERING_APPROVAL_LETTER",
        document_reference="TEST-ONLY-approval.pdf",
        document_sha256=document_sha256,
        issued_at="2026-11-08",
        independent_validation=IndependentValidationEvidence(
            **{
                **_synthetic_independent().__dict__,
                "validator_identity": validator_identity,
            }))


def _synthetic_authenticity(
    record: EngineeringApprovalEvidence,
    *,
    obtained: bool = True,
    calculated_from_document: bool = True,
    calculated: str | None = None,
) -> ApprovalAuthenticityEvidence:
    return ApprovalAuthenticityEvidence(
        approval_id=record.approval_id,
        document_reference=record.document_reference,
        document_obtained=obtained,
        calculated_from_obtained_document=calculated_from_document,
        declared_sha256=record.document_sha256,
        calculated_sha256=calculated or record.document_sha256,
        verification_method="SHA-256 over obtained document",
        verification_reference="TEST-VERIFICATION-001",
        verifier_identity="TEST-VERIFIER",
        verifier_authority="Test Verification Authority",
        synthetic_test_only=True)


def _synthetic_competence(
    record: EngineeringApprovalEvidence,
    *,
    scope: str = "STRUCTURAL_DESIGN",
    authority_type: str | None = None,
    verified: bool = True,
) -> ApprovalAuthorityCompetence:
    return ApprovalAuthorityCompetence(
        authority_identity=record.approving_authority,
        authority_type=authority_type or record.authority_type,
        approver_identity=record.approver_identity,
        scope_authorisations=(
            ScopeAuthorisation(
                scope=scope,
                authority_identity=record.approving_authority,
                authority_type=authority_type or record.authority_type,
                approver_identity=record.approver_identity,
                approver_authorised_representative=True,
                competent_for_scope=True,
                competence_evidence_reference="TEST-COMPETENCE-001",
                competence_evidence_sha256="c" * 64,
                competence_evidence_obtained=True,
                verification_reference="TEST-VERIFICATION-001",
                verified=verified),
        ))


def _synthetic_attestation(
    record: EngineeringApprovalEvidence, payload_digest: str,
) -> TrustedVerificationAttestation:
    return TrustedVerificationAttestation(
        attestation_id="TEST-ATTESTATION-001",
        approval_id=record.approval_id,
        feature_id=record.feature_id,
        feature_type=record.feature_type,
        scope=record.scope,
        verifier_authority="Test Verification Authority",
        trust_anchor_id="TEST-ANCHOR",
        signed_payload_digest=payload_digest,
        signature_algorithm="TEST-ONLY",
        signature="TEST-ONLY-SIGNATURE",
        issued_at="2026-11-08",
        synthetic_test_only=True)


class SyntheticTrustVerifier:
    """A test-only verifier; it proves the logical gate, not real authenticity."""

    def verify_attestation(
        self, attestation, *, payload_digest, feature_id, feature_type,
        required_scopes,
    ) -> TrustedAttestationVerification:
        ok = bool(
            attestation is not None
            and attestation.signed_payload_digest == payload_digest
            and attestation.feature_id == feature_id
            and attestation.feature_type == feature_type
            and set(required_scopes).issubset(set(attestation.scope)))
        return TrustedAttestationVerification(
            trusted_attestation_verified=ok,
            attestation_status=(
                "TRUSTED_VERIFICATION_ATTESTATION_VERIFIED"
                if ok else "NOT_VERIFIED"),
            attestation_id=attestation.attestation_id if attestation else None,
            approval_id=attestation.approval_id if attestation else None,
            feature_id=feature_id, feature_type=feature_type,
            scope=tuple(attestation.scope) if attestation else (),
            verifier_authority="Test Verification Authority",
            trust_anchor_id="TEST-ANCHOR",
            production_trust_anchor_used=False,
            signature_verified=True,
            payload_digest_matched=ok,
            trust_anchor_authorised_for_scope=True,
            verifier_authority_authorised=True,
            attestation_within_validity_window=True,
            attestation_not_revoked=True,
            synthetic_test_only=True,
            blocking_reasons=() if ok else ("SYNTHETIC_TEST_ONLY",),
            statement="Synthetic logical-gate verification only.")


class StrictSyntheticTrustVerifier:
    """Test-only verifier that exercises signature, validity, revocation and anchor scope."""

    def __init__(
        self, *, valid_signature: bool = True, valid_window: bool = True,
        revoked: bool = False, anchor_authorised: bool = True,
        authority_authorised: bool = True,
    ) -> None:
        self.anchor = TrustAnchor(
            anchor_id="TEST-ANCHOR",
            verifier_authority="Test Verification Authority",
            public_key="TEST-PUBLIC-KEY",
            authorised_scopes=(
                ("STRUCTURAL_DESIGN",) if anchor_authorised else ()),
            valid_from="2026-11-01",
            valid_to="2026-12-01",
            revoked=revoked,
            revocation_reference=("TEST-REVOKED" if revoked else None),
            synthetic_test_only=True)
        self.valid_signature = valid_signature
        self.valid_window = valid_window
        self.authority_authorised = authority_authorised

    def verify_attestation(
        self, attestation, *, payload_digest, feature_id, feature_type,
        required_scopes,
    ) -> TrustedAttestationVerification:
        if attestation is None:
            return _failed_verification(feature_id, feature_type)
        signature_ok = bool(
            self.valid_signature
            and attestation.signature == "TEST-ONLY-SIGNATURE"
            and attestation.signature_algorithm == "TEST-ONLY")
        window_ok = bool(
            self.valid_window
            and attestation.issued_at <= "2026-11-08"
            and (attestation.expires_at is None
                 or "2026-11-08" <= attestation.expires_at))
        not_revoked = bool(
            not self.anchor.revoked
            and attestation.revocation_reference is None)
        scope_ok = set(required_scopes).issubset(
            set(self.anchor.authorised_scopes))
        payload_ok = attestation.signed_payload_digest == payload_digest
        identity_ok = bool(
            attestation.feature_id == feature_id
            and attestation.feature_type == feature_type
            and set(required_scopes).issubset(set(attestation.scope)))
        verified = bool(
            signature_ok and window_ok and not_revoked and scope_ok
            and payload_ok and identity_ok and self.authority_authorised)
        reasons = []
        if not signature_ok:
            reasons.append("SIGNATURE_INVALID")
        if not window_ok:
            reasons.append("ATTESTATION_OUTSIDE_VALIDITY")
        if not not_revoked:
            reasons.append("ATTESTATION_REVOKED")
        if not scope_ok:
            reasons.append("TRUST_ANCHOR_NOT_AUTHORISED_FOR_SCOPE")
        if not payload_ok:
            reasons.append("PAYLOAD_DIGEST_MISMATCH")
        if not identity_ok:
            reasons.append("FEATURE_OR_SCOPE_MISMATCH")
        if not self.authority_authorised:
            reasons.append("VERIFIER_AUTHORITY_NOT_AUTHORISED")
        return TrustedAttestationVerification(
            trusted_attestation_verified=verified,
            attestation_status=(
                "TRUSTED_VERIFICATION_ATTESTATION_VERIFIED"
                if verified else "NOT_VERIFIED"),
            attestation_id=attestation.attestation_id,
            approval_id=attestation.approval_id,
            feature_id=feature_id, feature_type=feature_type,
            scope=tuple(attestation.scope),
            verifier_authority="Test Verification Authority",
            trust_anchor_id=self.anchor.anchor_id,
            production_trust_anchor_used=False,
            signature_verified=signature_ok,
            payload_digest_matched=payload_ok,
            trust_anchor_authorised_for_scope=scope_ok,
            verifier_authority_authorised=self.authority_authorised,
            attestation_within_validity_window=window_ok,
            attestation_not_revoked=not_revoked,
            synthetic_test_only=True,
            blocking_reasons=tuple(reasons),
            statement="Strict synthetic logical-gate verification only.")


def _failed_verification(feature_id, feature_type):
    return TrustedAttestationVerification(
        trusted_attestation_verified=False,
        attestation_status="NOT_VERIFIED",
        attestation_id=None, approval_id=None,
        feature_id=feature_id, feature_type=feature_type, scope=(),
        verifier_authority=None, trust_anchor_id=None,
        production_trust_anchor_used=False, signature_verified=False,
        payload_digest_matched=False,
        trust_anchor_authorised_for_scope=False,
        verifier_authority_authorised=False,
        attestation_within_validity_window=False,
        attestation_not_revoked=False, synthetic_test_only=True,
        blocking_reasons=("NO_ATTESTATION",),
        statement="No attestation supplied.")


class MismatchedResultVerifier(SyntheticTrustVerifier):
    """Return a trusted-looking result with selected fields deliberately wrong."""

    def __init__(self, **overrides) -> None:
        self.overrides = overrides

    def verify_attestation(
        self, attestation, *, payload_digest, feature_id, feature_type,
        required_scopes,
    ) -> TrustedAttestationVerification:
        result = super().verify_attestation(
            attestation, payload_digest=payload_digest, feature_id=feature_id,
            feature_type=feature_type, required_scopes=required_scopes)
        return dataclasses.replace(result, **self.overrides)


def _approval_state_for(record: EngineeringApprovalEvidence):
    record_validation = validate_engineering_approval_record(
        record, feature_id=record.feature_id,
        feature_type=record.feature_type, required_scopes=record.scope,
        design_sources=_sources())
    evidence_validation = validate_verification_evidence(
        _synthetic_authenticity(record),
        _synthetic_competence(record),
        record.independent_validation,
        record=record, record_validation=record_validation,
        feature_id=record.feature_id, feature_type=record.feature_type,
        required_scopes=record.scope, design_sources=_sources())
    payload = (
        evidence_validation.canonical_payload_digest
        or canonical_approval_payload_digest(
            record, evidence_validation, record_validation=record_validation,
            feature_id=record.feature_id,
            feature_type=record.feature_type, required_scopes=record.scope))
    attestation = _synthetic_attestation(record, payload)
    return record, record_validation, evidence_validation, payload, attestation


def _valid_approval_state():
    return _approval_state_for(_synthetic_record())


def _permission_for(
    *, record_validation, evidence_validation, attestation, payload_digest,
    verifier=None, feature_id="TEST-FEATURE", feature_type="TEST_FEATURE",
    required_scopes=("STRUCTURAL_DESIGN",), context="TEST",
):
    spec, fields, completeness = _complete_feature()
    return assess_fabrication_permission(
        feature_id=feature_id, feature_type=feature_type,
        completeness=completeness, record_validation=record_validation,
        evidence_validation=evidence_validation, attestation=attestation,
        payload_digest=payload_digest, required_scopes=required_scopes,
        trust_verifier=verifier or SyntheticTrustVerifier(), context=context)


# --------------------------------------------------------------------------------------
# Status and field discipline
# --------------------------------------------------------------------------------------
def test_seven_statuses_are_canonical():
    assert set(STATUSES) == {
        FACT, DERIVED, INFERENCE, UNRESOLVED, NOT_ESTABLISHED, CONFLICTED,
        ENGINEERING_APPROVAL_REQUIRED}


def test_fact_without_source_is_refused():
    with pytest.raises(GeometryRefused):
        GeometryField(
            entity_type="TEST", entity_id="TEST", field="value", value=1,
            status=FACT)


def test_derived_without_calculation_is_refused():
    with pytest.raises(GeometryRefused):
        GeometryField(
            entity_type="TEST", entity_id="TEST", field="value", value=1,
            status=DERIVED, source=_source())


def test_not_established_with_value_is_refused():
    with pytest.raises(GeometryRefused):
        GeometryField(
            entity_type="TEST", entity_id="TEST", field="value", value=1,
            status=NOT_ESTABLISHED, reason="not established")


def test_conflicted_without_id_is_refused():
    with pytest.raises(GeometryRefused):
        conflicted_field(
            "TEST", "TEST", "value", conflict_id="", reason="conflict",
            recorded_value=1)


def test_conflicted_field_records_value_but_is_not_admitted():
    field = FeatureField(geometry=conflicted_field(
        "TEST", "TEST", "value", conflict_id="C1", reason="conflict",
        recorded_value=1))
    assert field.value == 1
    assert field.status == CONFLICTED
    assert field.admitted is False


# --------------------------------------------------------------------------------------
# Source admission
# --------------------------------------------------------------------------------------
def test_source_admission_rejects_prohibited_and_non_design_roles():
    sources = _sources()
    with pytest.raises(ReconstructionRefused) as exc:
        from app.cad_engine.member_geometry_reconstruction import (
            admit_design_sources,
        )
        admit_design_sources({
            **sources,
            "fab": {"file_name": "ASSY.pdf", "role": "DESIGN_STRUCTURAL",
                    "sha256": "a" * 64},
        })
    assert exc.value.code == "PROHIBITED_SOURCE"

    with pytest.raises(ReconstructionRefused) as exc:
        from app.cad_engine.member_geometry_reconstruction import (
            admit_design_sources,
        )
        admit_design_sources({
            **sources,
            "bad": {"file_name": "other.pdf", "role": "FABRICATION",
                    "sha256": "b" * 64},
        })
    assert exc.value.code == "SOURCE_ROLE_NOT_ADMITTED"


def test_source_hash_mismatch_is_refused():
    from app.cad_engine.member_geometry_reconstruction import (
        validate_design_evidence_sources,
    )
    with pytest.raises(ReconstructionRefused) as exc:
        validate_design_evidence_sources(
            {"source_id": SID_S, "file_name": _sources()[SID_S]["file_name"],
             "role": _sources()[SID_S]["role"], "sha256": "b" * 64,
             "citation": f"{_sources()[SID_S]['file_name']} S101 page 4 rev F"},
            _sources())
    assert exc.value.code == "SOURCE_SHA_MISMATCH"


# --------------------------------------------------------------------------------------
# Level 1 and level 2
# --------------------------------------------------------------------------------------
def test_level1_record_validation():
    record = _synthetic_record()
    result = validate_engineering_approval_record(
        record, feature_id=record.feature_id,
        feature_type=record.feature_type, required_scopes=record.scope,
        design_sources=_sources())
    assert result.record_validated is True
    assert result.record_status == APPROVAL_RECORD_VALIDATED

    missing = validate_engineering_approval_record(
        None, feature_id="TEST-FEATURE", feature_type="TEST_FEATURE",
        required_scopes=("STRUCTURAL_DESIGN",), design_sources=_sources())
    assert missing.record_validated is False

    mismatch = validate_engineering_approval_record(
        _synthetic_record(feature_id="OTHER"), feature_id="TEST-FEATURE",
        feature_type="TEST_FEATURE", required_scopes=("STRUCTURAL_DESIGN",),
        design_sources=_sources())
    assert mismatch.record_validated is False
    assert any("feature_id" in reason for reason in mismatch.blocking_reasons)

    missing_scope = validate_engineering_approval_record(
        _synthetic_record(scope=("DESIGN_COORDINATION",)),
        feature_id="TEST-FEATURE", feature_type="TEST_FEATURE",
        required_scopes=("STRUCTURAL_DESIGN",), design_sources=_sources())
    assert missing_scope.record_validated is False

    design_sha = validate_engineering_approval_record(
        _synthetic_record(
            document_sha256=_sources()[SID_S]["sha256"]),
        feature_id="TEST-FEATURE", feature_type="TEST_FEATURE",
        required_scopes=("STRUCTURAL_DESIGN",), design_sources=_sources())
    assert design_sha.record_validated is False

    fabricator = validate_engineering_approval_record(
        _synthetic_record(authority_type="FABRICATOR"),
        feature_id="TEST-FEATURE", feature_type="TEST_FEATURE",
        required_scopes=("STRUCTURAL_DESIGN",), design_sources=_sources())
    assert fabricator.record_validated is False

    same_validator = validate_engineering_approval_record(
        _synthetic_record(validator_identity="TEST-APPROVER"),
        feature_id="TEST-FEATURE", feature_type="TEST_FEATURE",
        required_scopes=("STRUCTURAL_DESIGN",), design_sources=_sources())
    assert same_validator.record_validated is False


def test_level2_verification_evidence_validation():
    record = _synthetic_record()
    record_validation = validate_engineering_approval_record(
        record, feature_id=record.feature_id,
        feature_type=record.feature_type, required_scopes=record.scope,
        design_sources=_sources())

    def check(auth, competence, independent):
        return validate_verification_evidence(
            auth, competence, independent, record=record,
            record_validation=record_validation, feature_id=record.feature_id,
            feature_type=record.feature_type, required_scopes=record.scope,
            design_sources=_sources())

    valid = check(
        _synthetic_authenticity(record),
        _synthetic_competence(record),
        record.independent_validation)
    assert valid.verification_evidence_validated is True
    assert valid.verification_status == "VERIFICATION_EVIDENCE_VALIDATED"

    not_obtained = check(
        _synthetic_authenticity(record, obtained=False),
        _synthetic_competence(record), record.independent_validation)
    assert not_obtained.verification_evidence_validated is False

    mismatch = check(
        _synthetic_authenticity(record, calculated="d" * 64),
        _synthetic_competence(record), record.independent_validation)
    assert mismatch.verification_evidence_validated is False

    design_sha = check(
        _synthetic_authenticity(
            record, calculated=_sources()[SID_S]["sha256"]),
        _synthetic_competence(record), record.independent_validation)
    assert design_sha.verification_evidence_validated is False

    no_scope = check(
        _synthetic_authenticity(record),
        _synthetic_competence(record, scope="DESIGN_COORDINATION"),
        record.independent_validation)
    assert no_scope.verification_evidence_validated is False

    # A building-consent authority is not automatically competent for structural
    # design, even when it supplies a scope record.
    bca_record = _synthetic_record(authority_type="BUILDING_CONSENT_AUTHORITY")
    bca_validation = validate_engineering_approval_record(
        bca_record, feature_id=bca_record.feature_id,
        feature_type=bca_record.feature_type, required_scopes=bca_record.scope,
        design_sources=_sources())
    bca = validate_verification_evidence(
        _synthetic_authenticity(bca_record),
        _synthetic_competence(
            bca_record, authority_type="BUILDING_CONSENT_AUTHORITY"),
        bca_record.independent_validation, record=bca_record,
        record_validation=bca_validation, feature_id=bca_record.feature_id,
        feature_type=bca_record.feature_type,
        required_scopes=bca_record.scope, design_sources=_sources())
    assert bca.verification_evidence_validated is False

    unsupported = check(
        _synthetic_authenticity(record), _synthetic_competence(record),
        IndependentValidationEvidence(
            **{
                **record.independent_validation.__dict__,
                "supporting_document_obtained": False,
            }))
    assert unsupported.verification_evidence_validated is False


def _level2_validation_for(record, record_validation, *, required_scopes):
    return validate_verification_evidence(
        _synthetic_authenticity(record),
        _synthetic_competence(record),
        record.independent_validation,
        record=record, record_validation=record_validation,
        feature_id=record.feature_id, feature_type=record.feature_type,
        required_scopes=required_scopes, design_sources=_sources())


def test_level2_rejects_record_validation_with_mismatched_scope():
    record = _synthetic_record()
    other = _synthetic_record(
        scope=("STRUCTURAL_DESIGN", "DESIGN_COORDINATION"))
    other_validation = validate_engineering_approval_record(
        other, feature_id=other.feature_id,
        feature_type=other.feature_type,
        required_scopes=("STRUCTURAL_DESIGN",), design_sources=_sources())
    assert other_validation.record_validated is True
    assert other_validation.approval_id == record.approval_id
    assert other_validation.feature_id == record.feature_id

    result = _level2_validation_for(
        record, other_validation, required_scopes=("STRUCTURAL_DESIGN",))

    assert result.verification_evidence_validated is False
    assert result.canonical_payload_digest == ""
    assert any(
        "does not describe" in reason for reason in result.blocking_reasons)


def test_level2_rejects_record_validation_from_a_level_one_invalid_record():
    good = _synthetic_record()
    good_validation = validate_engineering_approval_record(
        good, feature_id=good.feature_id, feature_type=good.feature_type,
        required_scopes=good.scope, design_sources=_sources())
    assert good_validation.record_validated is True

    bad = _synthetic_record(scope=("DESIGN_COORDINATION",))
    assert validate_engineering_approval_record(
        bad, feature_id=bad.feature_id, feature_type=bad.feature_type,
        required_scopes=("STRUCTURAL_DESIGN",),
        design_sources=_sources()).record_validated is False

    result = _level2_validation_for(
        bad, good_validation, required_scopes=("STRUCTURAL_DESIGN",))

    assert result.verification_evidence_validated is False
    assert any(
        "re-validation" in reason for reason in result.blocking_reasons)


def test_level2_rejects_record_validation_from_different_record_contents():
    good = _synthetic_record()
    good_validation = validate_engineering_approval_record(
        good, feature_id=good.feature_id, feature_type=good.feature_type,
        required_scopes=good.scope, design_sources=_sources())
    assert good_validation.record_validated is True

    # Same approval ID, feature and scope, but different record contents that
    # make this record fail level 1.
    different = dataclasses.replace(
        _synthetic_record(), evidence_role="SOMETHING_ELSE")
    assert validate_engineering_approval_record(
        different, feature_id=different.feature_id,
        feature_type=different.feature_type,
        required_scopes=different.scope,
        design_sources=_sources()).record_validated is False

    result = _level2_validation_for(
        different, good_validation, required_scopes=different.scope)

    assert result.verification_evidence_validated is False
    assert any(
        "re-validation" in reason for reason in result.blocking_reasons)


# --------------------------------------------------------------------------------------
# Levels 3 and 4
# --------------------------------------------------------------------------------------
def test_unavailable_trust_verifier_always_denies():
    result = UnavailableTrustVerifier().verify_attestation(
        None, payload_digest="", feature_id="TEST-FEATURE",
        feature_type="TEST_FEATURE", required_scopes=("STRUCTURAL_DESIGN",))
    assert result.trusted_attestation_verified is False
    assert result.attestation_status == "NOT_VERIFIED"
    assert "NO_PRODUCTION_TRUST_ANCHOR_CONFIGURED" in result.blocking_reasons


def test_engineering_approval_keeps_levels_separate():
    record, record_validation, evidence_validation, payload, attestation = (
        _valid_approval_state())
    verification = UnavailableTrustVerifier().verify_attestation(
        attestation, payload_digest=payload, feature_id=record.feature_id,
        feature_type=record.feature_type, required_scopes=record.scope)
    approval = EngineeringApproval(
        feature_id=record.feature_id, feature_type=record.feature_type,
        record_validation=record_validation,
        verification_evidence_validation=evidence_validation,
        trusted_attestation_verification=verification)
    assert approval.record_validated is True
    assert approval.verification_evidence_validated is True
    assert approval.trusted_attestation_verified is False
    assert approval.engineering_approved is False
    assert approval.as_mapping()["is_fabrication_permission"] is False


def test_level1_and_level2_do_not_grant_permission():
    spec, fields, completeness = _complete_feature()
    record, record_validation, evidence_validation, payload, attestation = (
        _valid_approval_state())
    assert record_validation.record_validated is True
    assert evidence_validation.verification_evidence_validated is True
    permission = assess_fabrication_permission(
        feature_id=record.feature_id, feature_type=record.feature_type,
        completeness=completeness, record_validation=record_validation,
        evidence_validation=evidence_validation, attestation=attestation,
        payload_digest=payload, required_scopes=record.scope,
        trust_verifier=UnavailableTrustVerifier(), context="PRODUCTION")
    assert permission.fabrication_permission_granted is False
    assert permission.cad_permitted is False
    assert permission.fabrication_package_permitted is False


def test_synthetic_test_only_satisfies_logical_gate_not_production_permission():
    spec, fields, completeness = _complete_feature()
    record, record_validation, evidence_validation, payload, attestation = (
        _valid_approval_state())
    test_permission = assess_fabrication_permission(
        feature_id=record.feature_id, feature_type=record.feature_type,
        completeness=completeness, record_validation=record_validation,
        evidence_validation=evidence_validation, attestation=attestation,
        payload_digest=payload, required_scopes=record.scope,
        trust_verifier=SyntheticTrustVerifier(), context="TEST")
    assert test_permission.logical_gate_satisfied is True
    assert test_permission.fabrication_permission_granted is False
    assert test_permission.cad_permitted is False
    assert test_permission.synthetic_test_only is True

    production = assess_fabrication_permission(
        feature_id=record.feature_id, feature_type=record.feature_type,
        completeness=completeness, record_validation=record_validation,
        evidence_validation=evidence_validation, attestation=attestation,
        payload_digest=payload, required_scopes=record.scope,
        trust_verifier=SyntheticTrustVerifier(), context="PRODUCTION")
    assert production.fabrication_permission_granted is False


def test_payload_digest_mismatch_denies_trust():
    spec, fields, completeness = _complete_feature()
    record, record_validation, evidence_validation, payload, attestation = (
        _valid_approval_state())
    permission = assess_fabrication_permission(
        feature_id=record.feature_id, feature_type=record.feature_type,
        completeness=completeness, record_validation=record_validation,
        evidence_validation=evidence_validation, attestation=attestation,
        payload_digest="0" * 64, required_scopes=record.scope,
        trust_verifier=SyntheticTrustVerifier(), context="TEST")
    assert permission.logical_gate_satisfied is False
    assert permission.fabrication_permission_granted is False


def test_strict_trust_port_checks_signature_validity_revocation_and_scope():
    spec, fields, completeness = _complete_feature()
    record, record_validation, evidence_validation, payload, attestation = (
        _valid_approval_state())

    def run(verifier, *, candidate=None, digest=None):
        return assess_fabrication_permission(
            feature_id=record.feature_id, feature_type=record.feature_type,
            completeness=completeness, record_validation=record_validation,
            evidence_validation=evidence_validation,
            attestation=candidate or attestation,
            payload_digest=digest or payload, required_scopes=record.scope,
            trust_verifier=verifier, context="TEST")

    assert run(StrictSyntheticTrustVerifier()).logical_gate_satisfied is True
    assert run(StrictSyntheticTrustVerifier(
        valid_signature=False)).logical_gate_satisfied is False
    assert run(StrictSyntheticTrustVerifier(
        valid_window=False)).logical_gate_satisfied is False
    assert run(StrictSyntheticTrustVerifier(
        revoked=True)).logical_gate_satisfied is False
    assert run(StrictSyntheticTrustVerifier(
        anchor_authorised=False)).logical_gate_satisfied is False
    assert run(StrictSyntheticTrustVerifier(
        authority_authorised=False)).logical_gate_satisfied is False
    assert run(
        StrictSyntheticTrustVerifier(),
        candidate=dataclasses.replace(attestation, signature="FORGED"),
    ).logical_gate_satisfied is False
    assert run(
        StrictSyntheticTrustVerifier(),
        digest="f" * 64,
    ).logical_gate_satisfied is False


def test_caller_attestation_is_inert_without_a_trust_verifier():
    spec, fields, completeness = _complete_feature()
    record, record_validation, evidence_validation, payload, attestation = (
        _valid_approval_state())
    permission = assess_fabrication_permission(
        feature_id=record.feature_id, feature_type=record.feature_type,
        completeness=completeness, record_validation=record_validation,
        evidence_validation=evidence_validation, attestation=attestation,
        payload_digest=payload, required_scopes=record.scope,
        trust_verifier=UnavailableTrustVerifier(), context="PRODUCTION")
    assert permission.fabrication_permission_granted is False
    assert permission.logical_gate_satisfied is False


def test_payload_digest_is_bound_to_the_assessed_evidence():
    record, record_validation, evidence_validation, payload, attestation = (
        _valid_approval_state())
    assert payload
    assert evidence_validation.canonical_payload_digest == payload
    assert evidence_validation.authenticity_evidence_digest
    assert evidence_validation.authority_competence_evidence_digest
    assert evidence_validation.independent_validation_evidence_digest
    assert attestation.signed_payload_digest == payload


def test_attestation_for_a_different_approval_is_rejected():
    record, record_validation, evidence_validation, payload, attestation = (
        _valid_approval_state())
    bad_attestation = dataclasses.replace(
        attestation, approval_id="OTHER-APPROVAL")
    permission = _permission_for(
        record_validation=record_validation,
        evidence_validation=evidence_validation,
        attestation=bad_attestation, payload_digest=payload)
    assert permission.logical_gate_satisfied is False
    assert permission.fabrication_permission_granted is False


def test_record_validation_for_a_different_feature_is_rejected():
    record, record_validation, evidence_validation, payload, attestation = (
        _valid_approval_state())
    bad_validation = dataclasses.replace(
        record_validation, feature_id="OTHER-FEATURE",
        feature_type="OTHER_FEATURE")
    permission = _permission_for(
        record_validation=bad_validation,
        evidence_validation=evidence_validation,
        attestation=attestation, payload_digest=payload)
    assert permission.logical_gate_satisfied is False
    assert permission.fabrication_permission_granted is False


def test_trusted_result_with_mismatched_approval_id_is_rejected():
    record, record_validation, evidence_validation, payload, attestation = (
        _valid_approval_state())
    permission = _permission_for(
        record_validation=record_validation,
        evidence_validation=evidence_validation,
        attestation=attestation, payload_digest=payload,
        verifier=MismatchedResultVerifier(approval_id="OTHER-APPROVAL"))
    assert permission.logical_gate_satisfied is False
    assert permission.fabrication_permission_granted is False


def test_trusted_result_with_mismatched_feature_or_scope_is_rejected():
    record, record_validation, evidence_validation, payload, attestation = (
        _valid_approval_state())
    wrong_feature = _permission_for(
        record_validation=record_validation,
        evidence_validation=evidence_validation,
        attestation=attestation, payload_digest=payload,
        verifier=MismatchedResultVerifier(
            feature_id="OTHER-FEATURE", feature_type="OTHER_FEATURE"))
    assert wrong_feature.logical_gate_satisfied is False
    wrong_scope = _permission_for(
        record_validation=record_validation,
        evidence_validation=evidence_validation,
        attestation=attestation, payload_digest=payload,
        verifier=MismatchedResultVerifier(scope=("DESIGN_COORDINATION",)))
    assert wrong_scope.logical_gate_satisfied is False


def test_payload_digest_from_a_different_record_is_rejected():
    record, record_validation, evidence_validation, payload, attestation = (
        _valid_approval_state())
    other_record = dataclasses.replace(
        _synthetic_record(), approval_id="OTHER-APPROVAL",
        document_sha256="d" * 64)
    _, _, _, other_payload, other_attestation = _approval_state_for(
        other_record)
    assert other_payload != payload
    permission = _permission_for(
        record_validation=record_validation,
        evidence_validation=evidence_validation,
        attestation=other_attestation, payload_digest=other_payload)
    assert permission.logical_gate_satisfied is False
    assert permission.fabrication_permission_granted is False


def test_permission_gate_rejects_record_validation_scope_not_covering_required():
    record, record_validation, evidence_validation, payload, attestation = (
        _valid_approval_state())
    bad_validation = dataclasses.replace(
        record_validation, scope=("DESIGN_COORDINATION",))
    permission = _permission_for(
        record_validation=bad_validation,
        evidence_validation=evidence_validation,
        attestation=attestation, payload_digest=payload)
    assert permission.logical_gate_satisfied is False
    assert permission.fabrication_permission_granted is False
    assert "record_scope_covers_required=false" in permission.basis


def test_permission_gate_rejects_attestation_scope_exceeding_record_scope():
    record, record_validation, evidence_validation, payload, attestation = (
        _valid_approval_state())
    wider_attestation = dataclasses.replace(
        attestation, scope=("STRUCTURAL_DESIGN", "DESIGN_COORDINATION"))
    permission = _permission_for(
        record_validation=record_validation,
        evidence_validation=evidence_validation,
        attestation=wider_attestation, payload_digest=payload)
    assert permission.logical_gate_satisfied is False
    assert permission.fabrication_permission_granted is False
    assert "attestation_scope_within_record_scope=false" in permission.basis


def test_narrower_attestation_within_record_scope_is_allowed():
    record = _synthetic_record(
        scope=("STRUCTURAL_DESIGN", "DESIGN_COORDINATION"))
    record_validation = validate_engineering_approval_record(
        record, feature_id=record.feature_id,
        feature_type=record.feature_type,
        required_scopes=("STRUCTURAL_DESIGN",), design_sources=_sources())
    evidence_validation = validate_verification_evidence(
        _synthetic_authenticity(record), _synthetic_competence(record),
        record.independent_validation, record=record,
        record_validation=record_validation,
        feature_id=record.feature_id, feature_type=record.feature_type,
        required_scopes=("STRUCTURAL_DESIGN",), design_sources=_sources())
    assert evidence_validation.verification_evidence_validated is True
    payload = evidence_validation.canonical_payload_digest
    attestation = dataclasses.replace(
        _synthetic_attestation(record, payload), scope=("STRUCTURAL_DESIGN",))
    permission = _permission_for(
        record_validation=record_validation,
        evidence_validation=evidence_validation,
        attestation=attestation, payload_digest=payload)
    assert permission.logical_gate_satisfied is True
    assert permission.fabrication_permission_granted is False


def test_canonical_digest_changes_when_level1_validation_changes():
    record, record_validation, evidence_validation, payload, attestation = (
        _valid_approval_state())

    def digest(validation):
        return canonical_approval_payload_digest(
            record, evidence_validation, record_validation=validation,
            feature_id=record.feature_id, feature_type=record.feature_type,
            required_scopes=record.scope)

    assert digest(record_validation) == payload
    assert digest(dataclasses.replace(
        record_validation,
        scope=("STRUCTURAL_DESIGN", "DESIGN_COORDINATION"))) != payload
    assert digest(dataclasses.replace(
        record_validation, record_validated=False)) != payload


def test_attestation_signed_payload_mismatch_is_rejected():
    record, record_validation, evidence_validation, payload, attestation = (
        _valid_approval_state())
    bad_attestation = dataclasses.replace(
        attestation, signed_payload_digest="0" * 64)
    permission = _permission_for(
        record_validation=record_validation,
        evidence_validation=evidence_validation,
        attestation=bad_attestation, payload_digest=payload)
    assert permission.logical_gate_satisfied is False
    assert permission.fabrication_permission_granted is False


def test_permission_gate_refuses_boolean_and_completeness_only():
    spec, fields, completeness = _complete_feature()
    record = _synthetic_record()
    record_validation = validate_engineering_approval_record(
        record, feature_id=record.feature_id,
        feature_type=record.feature_type, required_scopes=record.scope,
        design_sources=_sources())
    evidence_validation = validate_verification_evidence(
        _synthetic_authenticity(record), _synthetic_competence(record),
        record.independent_validation, record=record,
        record_validation=record_validation, feature_id=record.feature_id,
        feature_type=record.feature_type, required_scopes=record.scope,
        design_sources=_sources())
    with pytest.raises(FeatureReconstructionRefused) as exc:
        assess_fabrication_permission(
            feature_id="TEST-FEATURE", feature_type="TEST_FEATURE",
            completeness=True, record_validation=record_validation,
            evidence_validation=evidence_validation, attestation=None,
            payload_digest="", required_scopes=record.scope,
            trust_verifier=UnavailableTrustVerifier())
    assert exc.value.code == "COMPLETENESS_INPUT_INVALID"

    with pytest.raises(FeatureReconstructionRefused) as exc:
        assess_fabrication_permission(
            feature_id="TEST-FEATURE", feature_type="TEST_FEATURE",
            completeness=completeness, record_validation=True,
            evidence_validation=evidence_validation, attestation=None,
            payload_digest="", required_scopes=record.scope,
            trust_verifier=UnavailableTrustVerifier())
    assert exc.value.code == "RECORD_VALIDATION_INPUT_INVALID"

    with pytest.raises(FeatureReconstructionRefused) as exc:
        assess_fabrication_permission(
            feature_id="TEST-FEATURE", feature_type="TEST_FEATURE",
            completeness=completeness, record_validation=record_validation,
            evidence_validation=evidence_validation, attestation=None,
            payload_digest="", required_scopes=record.scope,
            trust_verifier=TrustedAttestationVerification(
                trusted_attestation_verified=True,
                attestation_status="TRUSTED_VERIFICATION_ATTESTATION_VERIFIED",
                attestation_id="X", approval_id="Y", feature_id="TEST-FEATURE",
                feature_type="TEST_FEATURE", scope=("STRUCTURAL_DESIGN",),
                verifier_authority=None, trust_anchor_id=None,
                production_trust_anchor_used=True, signature_verified=True,
                payload_digest_matched=True,
                trust_anchor_authorised_for_scope=True,
                verifier_authority_authorised=True,
                attestation_within_validity_window=True,
                attestation_not_revoked=True, synthetic_test_only=False,
                blocking_reasons=(), statement="forged result object"))
    assert exc.value.code == "TRUST_VERIFIER_UNAVAILABLE"


def test_no_ready_key_and_downstream_contract():
    result = ST2FeatureReconstructor().reconstruct(
        admitted_sources=_sources())
    mapping = result.as_mapping()
    assert "ready" not in mapping
    assert "reconstruction_complete" in mapping["completeness"]
    assert mapping["downstream_contract"][
        "reconstruction_complete_is_not_fabrication_permission"] is True
    assert mapping["downstream_contract"]["record_validation_is_not_authenticity"] is True
    assert mapping["downstream_contract"]["verification_evidence_is_not_trust"] is True
    assert mapping["fabrication_permission"]["fabrication_permission_granted"] is False


# --------------------------------------------------------------------------------------
# Registry, variants and provisional representation
# --------------------------------------------------------------------------------------
def test_registry_handles_base_variant_and_unregistered_variant():
    registry = FeatureRegistry()
    registry.register(ST2FeatureReconstructor())
    registry.register(ST2FeatureReconstructor(spec=ST2_SECTION_EE_SPEC))
    base = registry.reconstruct(
        "EXTERNAL_STAIR_ASSEMBLY", admitted_sources=_sources())
    variant = registry.reconstruct(
        "EXTERNAL_STAIR_ASSEMBLY", variant="SECTION_EE_INSTANCE",
        admitted_sources=_sources())
    assert base.variant == "BASE"
    assert variant.variant == "SECTION_EE_INSTANCE"
    unregistered = registry.reconstruct(
        "EXTERNAL_STAIR_ASSEMBLY", variant="NOT_REGISTERED",
        admitted_sources=_sources())
    assert unregistered.field("variant_status").status == NOT_ESTABLISHED
    assert unregistered.completeness.reconstruction_complete is False


def test_unknown_feature_type_goes_provisional():
    registry = FeatureRegistry()
    result = registry.reconstruct(
        "UNKNOWN_FEATURE_TYPE",
        {"mark": "B6", "section": "250PFC",
         "source": _source(), "feature_type": "BEAM"},
        admitted_sources=_sources())
    assert result.overall_status == FEATURE_STATUS_PROVISIONAL
    assert result.feature_type == "UNCLASSIFIED"
    assert result.field("identity").status == FACT
    assert result.field("section").status == FACT


def test_provisional_is_safe_representation_only():
    result = ProvisionalFeatureReconstructor().reconstruct(
        {"mark": "B6", "section": "250PFC", "source": _source(),
         "feature_type": "BEAM"},
        admitted_sources=_sources())
    assert result.overall_status == FEATURE_STATUS_PROVISIONAL
    assert result.capabilities["safe_representation"] is True
    assert result.capabilities["autonomous_feature_recognition"] is False
    assert result.capabilities["automatic_evidence_extraction"] is False
    assert result.capabilities["autonomous_interpretation"] is False
    assert result.capabilities["geometry_invention"] is False
    assert result.derivations == ()
    assert result.field("identity").value == "B6"
    assert result.field("section").value == "250PFC"
    for name in ("geometry", "connections", "quantity", "grade",
                 "fabrication", "cut_length", "end_conditions", "orientation"):
        field = result.field(name)
        assert field.status == NOT_ESTABLISHED
        assert field.value is None
        assert field.admitted is False
    assert result.completeness.reconstruction_complete is False
    assert result.fabrication_permission.fabrication_permission_granted is False


def test_provisional_requires_admitted_source_for_fact():
    with pytest.raises(FeatureReconstructionRefused) as exc:
        ProvisionalFeatureReconstructor().reconstruct(
            {"mark": "B6", "source": _source()})
    assert exc.value.code == "PROVISIONAL_ADMITTED_SOURCES_REQUIRED"


def test_provisional_rejects_unadmitted_source():
    fake = dataclasses.replace(
        _source(), source_id="fake-source",
        file_name="fake.pdf", document_sha256="a" * 64)
    with pytest.raises(FeatureReconstructionRefused) as exc:
        ProvisionalFeatureReconstructor().reconstruct(
            {"mark": "B6", "source": fake}, admitted_sources=_sources())
    assert exc.value.code == "PROVISIONAL_SOURCE_NOT_ADMITTED"


def test_provisional_rejects_source_sha_and_role_mismatch():
    bad_sha = dataclasses.replace(_source(), document_sha256="b" * 64)
    with pytest.raises(FeatureReconstructionRefused) as exc:
        ProvisionalFeatureReconstructor().reconstruct(
            {"mark": "B6", "source": bad_sha}, admitted_sources=_sources())
    assert exc.value.code == "SOURCE_SHA_MISMATCH"

    bad_role = dataclasses.replace(_source(), role="FABRICATION")
    with pytest.raises(FeatureReconstructionRefused) as exc:
        ProvisionalFeatureReconstructor().reconstruct(
            {"mark": "B6", "source": bad_role}, admitted_sources=_sources())
    assert exc.value.code == "SOURCE_ROLE_MISMATCH"


def test_provisional_without_identity_does_not_guess():
    result = ProvisionalFeatureReconstructor().reconstruct(
        {}, admitted_sources=_sources())
    assert result.field("identity").status == NOT_ESTABLISHED
    assert result.field("identity").value is None
    assert result.identity_status == NOT_ESTABLISHED


# --------------------------------------------------------------------------------------
# Generic-core enforcement
# --------------------------------------------------------------------------------------
def test_generic_core_contains_no_feature_specific_tokens():
    source = GENERIC_SOURCE.read_text()
    tokens = (
        "ST2", "B17", "B6", "Sarsfield", "250PFC", "4768.4", "2715",
        "3920", "C-07.74", "C-07.11", "38/S401", "SS-M-0011")
    for token in tokens:
        assert token not in source, f"generic core contains {token!r}"
    for forbidden_import in (
            "sarsfield_feature_interpretations",
            "stair_identity_reconciliation",
            "reconstruct_member_from_design_evidence"):
        assert forbidden_import not in source
    assert "class ST2" not in source
    assert "class B17" not in source


def test_generic_core_has_no_default_feature_registry():
    source = GENERIC_SOURCE.read_text()
    assert "build_default_registry" not in source
    assert "ST2FeatureReconstructor" not in source
    assert "B17FeatureAdapter" not in source


def test_feature_specific_classes_live_outside_generic_core():
    assert ST2FeatureReconstructor.__module__ == (
        "app.cad_engine.sarsfield_feature_interpretations")
    assert B17FeatureAdapter.__module__ == (
        "app.cad_engine.sarsfield_feature_interpretations")
    source = FEATURE_SOURCE.read_text()
    assert "@dataclasses.dataclass" not in source


def test_feature_module_contains_no_approval_or_attestation_construction():
    source = FEATURE_SOURCE.read_text()
    for token in (
            "EngineeringApprovalEvidence(",
            "ApprovalAuthenticityEvidence(",
            "ApprovalAuthorityCompetence(",
            "IndependentValidationEvidence(",
            "TrustAnchor(",
            "TrustedVerificationAttestation(",
            "SyntheticTrustVerifier",
            "TEST-APPROVAL",
            "TEST-ANCHOR",
            "TEST-VALIDATOR",
            "TEST-VERIFIER"):
        assert token not in source, f"feature module contains {token!r}"


def test_real_outputs_contain_no_synthetic_trust_material():
    st2 = ST2FeatureReconstructor().reconstruct(admitted_sources=_sources())
    provisional = ProvisionalFeatureReconstructor().reconstruct(
        {"mark": "B6", "section": "250PFC", "source": _source()},
        admitted_sources=_sources())
    for result in (st2, provisional):
        text = repr(result.as_mapping())
        assert "TEST-APPROVAL" not in text
        assert "TEST-ANCHOR" not in text
        assert "TEST-VALIDATOR" not in text
        assert result.trusted_attestation_verification.synthetic_test_only is False
        assert result.fabrication_permission.fabrication_permission_granted is False


def test_single_evidence_model_across_features():
    from app.cad_engine.member_geometry_reconstruction import (
        MemberReconstruction,
    )
    st2 = ST2FeatureReconstructor().reconstruct(admitted_sources=_sources())
    provisional = ProvisionalFeatureReconstructor().reconstruct(
        {"mark": "B6", "section": "250PFC", "source": _source()},
        admitted_sources=_sources())
    for result in (st2, provisional):
        assert isinstance(result, FeatureReconstruction)
        for field in result.fields:
            assert isinstance(field, FeatureField)
            assert isinstance(field.geometry, GeometryField)
            for source in field.all_sources:
                assert isinstance(source, GeometrySource)


def test_registry_can_handle_all_three_through_one_interface():
    registry = build_default_registry()
    st2 = registry.reconstruct(
        "EXTERNAL_STAIR_ASSEMBLY", admitted_sources=_sources())
    provisional = registry.reconstruct(
        "SOMETHING_NEW", {"mark": "B6", "section": "250PFC",
                          "source": _source()},
        admitted_sources=_sources())
    assert isinstance(st2, FeatureReconstruction)
    assert isinstance(provisional, FeatureReconstruction)
    assert st2.feature_type == "EXTERNAL_STAIR_ASSEMBLY"
    assert provisional.feature_type == "UNCLASSIFIED"


# --------------------------------------------------------------------------------------
# Determinism and contract
# --------------------------------------------------------------------------------------
def test_determinism_across_runs():
    first = ST2FeatureReconstructor().reconstruct(admitted_sources=_sources())
    second = ST2FeatureReconstructor().reconstruct(admitted_sources=_sources())
    assert first.feature_id == second.feature_id
    assert first.as_mapping() == second.as_mapping()

    provisional_a = ProvisionalFeatureReconstructor().reconstruct(
        {"mark": "B6", "section": "250PFC", "source": _source()},
        admitted_sources=_sources())
    provisional_b = ProvisionalFeatureReconstructor().reconstruct(
        {"mark": "B6", "section": "250PFC", "source": _source()},
        admitted_sources=_sources())
    assert provisional_a.feature_id == provisional_b.feature_id
    assert provisional_a.as_mapping() == provisional_b.as_mapping()


def test_generic_contract_declares_fail_closed_trust():
    contract = generic_feature_contract()
    assert contract["statuses"] == list(STATUSES)
    assert contract["trust_boundary"]["production_trust_anchor_configured"] is False
    assert contract["trust_boundary"]["real_world_authenticity_proven"] is False
    assert contract["downstream_contract"][
        "reconstruction_complete_is_not_fabrication_permission"] is True
    assert contract["approval_levels"] == [
        "APPROVAL_RECORD_VALIDATED",
        "VERIFICATION_EVIDENCE_VALIDATED",
        "TRUSTED_VERIFICATION_ATTESTATION_VERIFIED",
        "FABRICATION_PERMISSION_GRANTED",
    ]
