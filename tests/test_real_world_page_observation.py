"""M1.56H1 — SHARED PAGE-OBSERVATION FOUNDATION.

Adversarial proofs for the page-level evidence contract that now serves BOTH the
structural and architectural disciplines.

The REAL registered Sarsfield sources are used wherever they are available on this
machine:

  * the architectural A1 set (text layer) — a real finished-floor-level observation is
    verified against the page's own extracted text and deterministic page/crop renders;
  * the structural design set (scanned) — the real Detail 32/S102 cleat call-out is a
    visual observation whose page/crop pixels verify, but whose visual reading remains
    AWAITING_REVIEW and never gains fabrication authority without a human confirmation.

A synthetic record is used ONLY to exercise mechanics that cannot be claimed as real
human confirmation.  No synthetic fixture is reported as proof of real-world evidence
verification, and no reviewer identity or approval record is invented.

The existing M1.56G component contract is imported and re-checked: D32 remains
fabrication-refused.
"""
from __future__ import annotations

import dataclasses
import hashlib
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://page-observation.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "page-observation-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.a006_source_registry import (  # noqa: E402
    A1_ARCHITECTURAL_SOURCE_ID,
    DEFAULT_SOURCE_REGISTRY,
    SOURCE_ROLE_DESIGN_ARCHITECTURAL,
    SOURCE_ROLE_DESIGN_STRUCTURAL,
    STRUCTURAL_DESIGN_SOURCE_ID,
)
from app.cad_engine.component_evidence import (  # noqa: E402
    AUTHORITY_COORDINATION_ONLY,
    AUTHORITY_GRANTED,
    AUTHORITY_POLICY_REVIEW_REQUIRED,
    AUTHORITY_REFUSED,
    AUTHORITY_SCOPE_ARCHITECTURAL_COORDINATION,
    AUTHORITY_SCOPE_COORDINATION_ONLY,
    AUTHORITY_UNVERIFIED,
    CLASS_AMBIGUOUS_OR_CONFLICTED,
    CLASS_EXPLICITLY_SUPPORTED,
    CLASS_REQUIRES_ENGINEER_CONFIRMATION,
    COMPARISON_CONFLICTS,
    COMPARISON_NOT_COMPARED,
    COMPARISON_UNRESOLVED,
    CONFLICT_NONE,
    CONFLICT_PRESENT,
    CONFIRMATION_HUMAN_REVIEW,
    DISCIPLINE_ARCHITECTURAL,
    DISCIPLINE_STRUCTURAL,
    EXTRACTION_DIMENSION_DERIVED,
    EXTRACTION_RECORDED_SOURCE,
    EXTRACTION_TEXT_LAYER,
    EXTRACTION_VISION_MODEL,
    FIELD_FAMILIES,
    FIELD_FAMILY_AUTHORITY,
    FIELD_FAMILY_FINISHED_FLOOR_LEVEL,
    FIELD_FAMILY_STRUCTURAL_CONNECTION,
    GATE_A_VALID,
    GATE_D_FABRICATION_REFUSED,
    INTENDED_USE_ARCHITECTURAL_COORDINATION,
    INTENDED_USE_CROSS_DISCIPLINE_COORDINATION,
    INTENDED_USE_STRUCTURAL_DESIGN,
    INTENDED_USE_STRUCTURAL_FABRICATION,
    OBSERVATION_KIND_TEXT,
    OBSERVATION_KIND_VISUAL,
    PAGE_OBSERVATION_REFUSED_ADMISSION_INVALID,
    PAGE_OBSERVATION_REFUSED_AI_AWAITING_REVIEW,
    PAGE_OBSERVATION_REFUSED_CROP_IMAGE_HASH_MISMATCH,
    PAGE_OBSERVATION_REFUSED_DIMENSION_CHAIN,
    PAGE_OBSERVATION_REFUSED_DRAWING_NUMBER_NOT_ON_PAGE,
    PAGE_OBSERVATION_REFUSED_PAGE_IMAGE_HASH_MISMATCH,
    PAGE_OBSERVATION_REFUSED_RECORD_CHANGED,
    PAGE_OBSERVATION_REFUSED_RENDER_SPEC,
    PAGE_OBSERVATION_REFUSED_REVISION_NOT_ON_PAGE,
    PAGE_OBSERVATION_REFUSED_SOURCE_HASH_MISMATCH,
    PAGE_OBSERVATION_REFUSED_SYNTHETIC_NOT_OPERATIONAL,
    PAGE_OBSERVATION_REFUSED_TEXT_MISMATCH,
    PAGE_OBSERVATION_SCHEMA,
    PAGE_OBSERVATION_VERSION,
    PAGE_VERIFICATION_AWAITING_REVIEW,
    PAGE_VERIFICATION_REFUSED,
    PAGE_VERIFICATION_SYNTHETIC_VERIFIED,
    PAGE_VERIFICATION_UNRESOLVED,
    PAGE_VERIFICATION_VERIFIED,
    DimensionChain,
    DimensionLink,
    PageObservationRefused,
    PageObservationVerification,
    RenderSpec,
    ReviewerConfirmation,
    admit_page_observation,
    as_synthetic_page_observation,
    assess_observation_authority,
    assess_fabrication_ready,
    d32_evidence,
    field_authority_policy,
    observation_fingerprint,
    page_observation_dict,
    require_operational_fabrication_ready,
    require_operational_page_observation,
    sarsfield_architectural_a1_ffl_admitted,
    sarsfield_architectural_a1_ffl_observation,
    sarsfield_structural_d32_admitted,
    sarsfield_structural_d32_observation,
    validate_evidence,
    validate_page_observation,
    verify_page_observation,
)
from app.cad_engine.component_evidence import (  # noqa: E402
    ComponentEvidenceRefused,
)
from app.cad_engine.source_address import SourceAddress  # noqa: E402
from app.drawing_reading.source_document import (  # noqa: E402
    source_document_sha256_of_bytes,
)

SOURCE_ROOT_ENV = "STEELSPEC_SARSFIELD_SOURCE_DIR"
_STRUCTURAL_NAME = "38958_60 Sarsfield Structural drawings.pdf"
_A1_NAME = "CONSTRUCTION PLANS/SAR16_construction_A1sheets_160318.pdf"


def _candidate_roots() -> tuple[Path, ...]:
    roots: list[Path] = []
    env = os.environ.get(SOURCE_ROOT_ENV)
    if env:
        roots.append(Path(env).expanduser())
    roots.extend((
        Path("/Users/chad/Downloads/Blair docs/60 Sarsfield"),
        Path.home() / "Downloads" / "Blair docs" / "60 Sarsfield",
    ))
    return tuple(roots)


def _registered_bytes(name: str, source_id: str) -> bytes:
    registered = DEFAULT_SOURCE_REGISTRY.by_id(source_id)
    assert registered is not None
    for root in _candidate_roots():
        path = root / name
        if not path.exists():
            continue
        data = path.read_bytes()
        if source_document_sha256_of_bytes(data) != registered.content_sha256:
            pytest.skip(
                f"{path} does not hash to the registered identity of {source_id}")
        return data
    pytest.skip(
        f"the real registered source {name!r} is not available locally; set "
        f"{SOURCE_ROOT_ENV} to the directory containing the Sarsfield sources")


@pytest.fixture(scope="module")
def structural_pdf() -> bytes:
    return _registered_bytes(_STRUCTURAL_NAME, STRUCTURAL_DESIGN_SOURCE_ID)


@pytest.fixture(scope="module")
def a1_pdf() -> bytes:
    return _registered_bytes(_A1_NAME, A1_ARCHITECTURAL_SOURCE_ID)


@pytest.fixture(scope="module")
def a1_observation(a1_pdf):
    return sarsfield_architectural_a1_ffl_admitted(a1_pdf)


@pytest.fixture(scope="module")
def a1_verification(a1_observation, a1_pdf):
    return verify_page_observation(a1_observation, a1_pdf)


@pytest.fixture(scope="module")
def d32_observation(structural_pdf):
    return sarsfield_structural_d32_admitted(structural_pdf)


def _with_source(record, **changes):
    field_source = dataclasses.replace(record.source.field_source, **changes)
    source = dataclasses.replace(record.source, field_source=field_source)
    return dataclasses.replace(record, admission=None, source=source)


def _readmit(record, **changes):
    return admit_page_observation(dataclasses.replace(record, admission=None, **changes))


def _synthetic_verified_stub() -> PageObservationVerification:
    """A policy-test stub only; it is never used to claim real verification."""
    return PageObservationVerification(
        status=PAGE_VERIFICATION_VERIFIED,
        operational_verified=True,
        source_admitted=True,
        document_hash_matches=True,
        page_image_hash_matches=True,
        crop_image_hash_matches=True,
        text_observation_matches=True,
        drawing_number_on_page=True,
        revision_on_page=True,
        reviewer_confirmation_valid=False,
        dimension_chain_valid=False,
        classification_stated=True,
    )


# ======================================================================================
# 1. Structural and architectural observations with valid source evidence
# ======================================================================================
def test_real_architectural_ffl_observation_verifies_against_the_admitted_pdf(
    a1_observation, a1_verification,
):
    assert a1_observation.discipline == DISCIPLINE_ARCHITECTURAL
    assert a1_observation.field_family == FIELD_FAMILY_FINISHED_FLOOR_LEVEL
    assert a1_observation.source.role == SOURCE_ROLE_DESIGN_ARCHITECTURAL
    assert a1_observation.source.source_id == A1_ARCHITECTURAL_SOURCE_ID
    assert a1_observation.source.document_sha256 == DEFAULT_SOURCE_REGISTRY.by_id(
        A1_ARCHITECTURAL_SOURCE_ID).content_sha256
    assert a1_observation.text_observation == "Upper FFL 25.900"
    assert a1_verification.status == PAGE_VERIFICATION_VERIFIED
    assert a1_verification.operational_verified is True
    assert a1_verification.source_admitted is True
    assert a1_verification.document_hash_matches is True
    assert a1_verification.page_image_hash_matches is True
    assert a1_verification.crop_image_hash_matches is True
    assert a1_verification.text_observation_matches is True
    assert a1_verification.drawing_number_on_page is True
    assert a1_verification.revision_on_page is True
    assert a1_verification.reasons == ()
    assert validate_page_observation(a1_observation).status == "PAGE_OBSERVATION_VALID"


def test_real_architectural_authority_is_architectural_coordination(
    a1_observation, a1_verification,
):
    authority = assess_observation_authority(
        a1_observation, verification=a1_verification)
    assert authority.status == AUTHORITY_GRANTED
    assert authority.allowed is True
    assert authority.authority_scope == AUTHORITY_SCOPE_ARCHITECTURAL_COORDINATION
    assert authority.fabrication_authority is False
    assert authority.overrides_other_discipline is False


def test_real_structural_d32_observation_has_valid_page_evidence_but_awaits_review(
    d32_observation, structural_pdf,
):
    verification = verify_page_observation(d32_observation, structural_pdf)
    assert d32_observation.discipline == DISCIPLINE_STRUCTURAL
    assert d32_observation.field_family == FIELD_FAMILY_STRUCTURAL_CONNECTION
    assert d32_observation.source.role == SOURCE_ROLE_DESIGN_STRUCTURAL
    assert verification.status == PAGE_VERIFICATION_AWAITING_REVIEW
    assert verification.operational_verified is False
    assert verification.document_hash_matches is True
    assert verification.page_image_hash_matches is True
    assert verification.crop_image_hash_matches is True
    assert verification.reviewer_confirmation_valid is False
    assert d32_observation.review_status == "REVIEW_REQUIRED"
    assert d32_observation.reviewer_confirmation is None
    # The visual reading never gains structural authority without that confirmation.
    assert assess_observation_authority(
        d32_observation, verification=verification).status == AUTHORITY_UNVERIFIED


def test_real_observations_preserve_the_whole_contract(a1_observation, a1_verification):
    payload = page_observation_dict(a1_observation, verification=a1_verification)
    for key in (
            "schema", "version", "observation_id", "discipline", "field_family",
            "intended_use", "field_name", "observed_value", "observation_kind",
            "extraction_method", "extraction_version", "source", "page_image",
            "crop_image", "evidence_classification", "review_status",
            "reviewer_confirmation", "comparison_status", "conflict_status",
            "text_observation", "visual_observation", "revision_text_observation",
            "comparison_reference",
            "dimension_chain", "notes", "admission", "evidence_scope",
            "field_authority_policy", "verification", "authority"):
        assert key in payload, key
    source = payload["source"]
    assert source["field_source"]["source_id"] == A1_ARCHITECTURAL_SOURCE_ID
    assert source["field_source"]["drawing_number"] == "AC-00.01"
    assert source["field_source"]["revision"] == "B"
    assert source["field_source"]["page_number"] == 2
    assert source["field_source"]["interpretation"]
    assert payload["page_image"]["sha256"]
    assert payload["crop_image"]["sha256"]
    assert payload["page_image"]["render_spec"]["renderer_version"]
    assert payload["field_authority_policy"]["governing_discipline"] == DISCIPLINE_ARCHITECTURAL


def test_observation_fingerprint_is_deterministic_and_changes_with_content(a1_observation):
    assert observation_fingerprint(a1_observation) == observation_fingerprint(a1_observation)
    changed = dataclasses.replace(a1_observation, observation_id="CHANGED")
    assert observation_fingerprint(changed) != observation_fingerprint(a1_observation)
    gate = validate_page_observation(changed)
    assert gate.allowed is False
    assert PAGE_OBSERVATION_REFUSED_RECORD_CHANGED in " ".join(gate.reasons)


# ======================================================================================
# 2. Bare source addresses, wrong bytes and wrong hashes
# ======================================================================================
def test_a_bare_field_source_is_not_a_verified_observation(a1_observation, a1_pdf):
    result = verify_page_observation(a1_observation.source.field_source, a1_pdf)
    assert result.status == PAGE_VERIFICATION_REFUSED
    assert result.operational_verified is False
    bare_address = SourceAddress(
        drawing_id=A1_ARCHITECTURAL_SOURCE_ID,
        page_number=2,
        detail_reference="AC-00.01",
        document_sha256=a1_observation.source.document_sha256,
        drawing_number="AC-00.01",
        revision="B",
    )
    result = verify_page_observation(bare_address, a1_pdf)
    assert result.status == PAGE_VERIFICATION_REFUSED


def test_unadmitted_observation_is_refused(a1_observation, a1_pdf):
    unadmitted = dataclasses.replace(a1_observation, admission=None)
    result = verify_page_observation(unadmitted, a1_pdf)
    assert result.status == PAGE_VERIFICATION_REFUSED
    assert "PAGE_OBSERVATION_REFUSED_SOURCE_NOT_ADMITTED" in " ".join(result.reasons)


def test_wrong_source_bytes_are_refused(a1_observation, structural_pdf):
    result = verify_page_observation(a1_observation, structural_pdf)
    assert result.status == PAGE_VERIFICATION_REFUSED
    assert PAGE_OBSERVATION_REFUSED_SOURCE_HASH_MISMATCH in " ".join(result.reasons)


def test_expected_source_hash_mismatch_is_refused(a1_observation, a1_pdf):
    result = verify_page_observation(
        a1_observation, a1_pdf, expected_source_sha256="0" * 64)
    assert result.status == PAGE_VERIFICATION_REFUSED
    assert PAGE_OBSERVATION_REFUSED_SOURCE_HASH_MISMATCH in " ".join(result.reasons)


def test_incorrect_source_hash_cannot_be_admitted(a1_observation):
    forged = _with_source(a1_observation, document_sha256="b" * 64)
    with pytest.raises(PageObservationRefused) as error:
        admit_page_observation(forged)
    assert "SOURCE" in error.value.code


def test_incorrect_page_image_hash_is_refused(a1_observation, a1_pdf):
    forged = _readmit(
        a1_observation,
        page_image=dataclasses.replace(a1_observation.page_image, sha256="0" * 64),
    )
    result = verify_page_observation(forged, a1_pdf)
    assert result.status == PAGE_VERIFICATION_REFUSED
    assert PAGE_OBSERVATION_REFUSED_PAGE_IMAGE_HASH_MISMATCH in " ".join(result.reasons)


def test_incorrect_crop_hash_is_refused(a1_observation, a1_pdf):
    forged = _readmit(
        a1_observation,
        crop_image=dataclasses.replace(a1_observation.crop_image, sha256="0" * 64),
    )
    result = verify_page_observation(forged, a1_pdf)
    assert result.status == PAGE_VERIFICATION_REFUSED
    assert PAGE_OBSERVATION_REFUSED_CROP_IMAGE_HASH_MISMATCH in " ".join(result.reasons)


def test_renderer_version_mismatch_fails_closed(a1_observation, a1_pdf):
    fake_spec = RenderSpec(
        renderer=a1_observation.page_image.render_spec.renderer,
        renderer_version="a-different-rasteriser-0",
        dpi=a1_observation.page_image.render_spec.dpi,
    )
    forged = _readmit(
        a1_observation,
        page_image=dataclasses.replace(a1_observation.page_image, render_spec=fake_spec),
        crop_image=dataclasses.replace(a1_observation.crop_image, render_spec=fake_spec),
    )
    result = verify_page_observation(forged, a1_pdf)
    assert result.status == PAGE_VERIFICATION_REFUSED
    assert PAGE_OBSERVATION_REFUSED_RENDER_SPEC in " ".join(result.reasons)


# ======================================================================================
# 3. Incorrect drawing, page and revision
# ======================================================================================
def test_incorrect_drawing_number_is_refused(a1_observation, a1_pdf):
    forged = _readmit(
        _with_source(a1_observation, drawing_number="AC-99.99"))
    result = verify_page_observation(forged, a1_pdf)
    assert result.status == PAGE_VERIFICATION_REFUSED
    assert PAGE_OBSERVATION_REFUSED_DRAWING_NUMBER_NOT_ON_PAGE in " ".join(
        result.reasons)


def test_incorrect_revision_is_refused(a1_observation):
    with pytest.raises(PageObservationRefused) as error:
        _readmit(_with_source(a1_observation, revision="Z"))
    assert PAGE_OBSERVATION_REFUSED_REVISION_NOT_ON_PAGE in str(error.value)


def test_incorrect_page_is_refused(a1_observation, a1_pdf):
    forged = _readmit(_with_source(a1_observation, page_number=3))
    result = verify_page_observation(forged, a1_pdf)
    assert result.status == PAGE_VERIFICATION_REFUSED
    assert PAGE_OBSERVATION_REFUSED_PAGE_IMAGE_HASH_MISMATCH in " ".join(result.reasons)


def test_post_admission_revision_edit_is_refused(a1_observation):
    changed = dataclasses.replace(
        a1_observation,
        source=dataclasses.replace(
            a1_observation.source,
            field_source=dataclasses.replace(
                a1_observation.source.field_source, revision="Z")))
    gate = validate_page_observation(changed)
    assert gate.allowed is False
    assert PAGE_OBSERVATION_REFUSED_RECORD_CHANGED in " ".join(gate.reasons)


# ======================================================================================
# 4. Forged observations and missing observations
# ======================================================================================
def test_forged_exact_text_is_refused(a1_observation, a1_pdf):
    forged = _readmit(
        a1_observation, text_observation="Upper FFL 99.999")
    result = verify_page_observation(forged, a1_pdf)
    assert result.status == PAGE_VERIFICATION_REFUSED
    assert PAGE_OBSERVATION_REFUSED_TEXT_MISMATCH in " ".join(result.reasons)


def test_observation_with_no_text_or_visual_reading_cannot_be_admitted(a1_observation):
    bare = dataclasses.replace(
        a1_observation, admission=None, text_observation=None)
    with pytest.raises(PageObservationRefused) as error:
        admit_page_observation(bare)
    assert PAGE_OBSERVATION_REFUSED_ADMISSION_INVALID == error.value.code
    assert "OBSERVATION_MISSING" in str(error.value)


def test_forged_visual_observation_never_verifies_without_human_confirmation(
    structural_pdf,
):
    base = sarsfield_structural_d32_observation(structural_pdf)
    forged = admit_page_observation(dataclasses.replace(
        base, visual_observation="A completely different fabricated call-out"))
    result = verify_page_observation(forged, structural_pdf)
    assert result.status == PAGE_VERIFICATION_AWAITING_REVIEW
    assert result.operational_verified is False


# ======================================================================================
# 5. AI awaiting review and human confirmation
# ======================================================================================
def test_ai_extraction_awaiting_review_never_becomes_human_confirmed(
    a1_pdf, a1_observation,
):
    ai = admit_page_observation(dataclasses.replace(
        a1_observation,
        admission=None,
        observation_kind=OBSERVATION_KIND_VISUAL,
        extraction_method=EXTRACTION_VISION_MODEL,
        extraction_version="test-vision-1",
        review_status="AI_AWAITING_REVIEW",
        text_observation=None,
        visual_observation="Upper FFL 25.900",
        evidence_classification=CLASS_EXPLICITLY_SUPPORTED,
    ))
    result = verify_page_observation(ai, a1_pdf)
    assert result.status == PAGE_VERIFICATION_AWAITING_REVIEW
    assert result.operational_verified is False
    assert result.reviewer_confirmation_valid is False
    assert PAGE_OBSERVATION_REFUSED_AI_AWAITING_REVIEW in " ".join(result.reasons)


def test_visual_human_confirmation_requires_identity_timestamp_and_reference(
    structural_pdf,
):
    base = sarsfield_structural_d32_observation(structural_pdf)
    with pytest.raises(PageObservationRefused) as error:
        admit_page_observation(dataclasses.replace(
            base, admission=None, review_status="HUMAN_CONFIRMED"))
    assert PAGE_OBSERVATION_REFUSED_ADMISSION_INVALID == error.value.code
    assert "REVIEWER_CONFIRMATION" in str(error.value)


def test_human_confirmed_visual_mechanics_are_synthetic_only(structural_pdf):
    base = sarsfield_structural_d32_observation(structural_pdf)
    confirmation = ReviewerConfirmation(
        reviewer_identity="TEST-REVIEWER-NOT-A-REAL-APPROVAL",
        reviewer_role="TEST FIXTURE — NOT A REAL APPROVAL",
        confirmed_at="2026-11-03T00:00:00+00:00",
        review_reference="TEST-REVIEW-ONLY",
        review_revision=1,
        confirmation_method=CONFIRMATION_HUMAN_REVIEW,
        notes="Synthetic mechanics test; this is not a real reviewer or approval.",
    )
    synthetic = as_synthetic_page_observation(
        dataclasses.replace(
            base, admission=None, review_status="HUMAN_CONFIRMED",
            reviewer_confirmation=confirmation),
        "SYNTHETIC-D32-HUMAN-CONFIRMATION",
    )
    result = verify_page_observation(synthetic, structural_pdf)
    assert result.status == PAGE_VERIFICATION_SYNTHETIC_VERIFIED
    assert result.operational_verified is False
    assert result.reviewer_confirmation_valid is True
    assert assess_observation_authority(
        synthetic, verification=result).status == AUTHORITY_UNVERIFIED


def test_dimension_derived_observation_requires_a_preserved_chain(structural_pdf):
    base = sarsfield_structural_d32_observation(structural_pdf)
    with pytest.raises(PageObservationRefused) as error:
        admit_page_observation(dataclasses.replace(
            base, admission=None,
            extraction_method=EXTRACTION_DIMENSION_DERIVED,
            dimension_chain=None))
    assert PAGE_OBSERVATION_REFUSED_DIMENSION_CHAIN in str(error.value)

    chain = DimensionChain(
        links=(DimensionLink(
            from_reference="Detail 32/S102 call-out",
            to_reference="cleat 150x80x6",
            operation="DIRECT",
            value_mm=150.0,
            source_observation_id="SARSFIELD-S401-DETAIL-32-S102-CLEAT-CALLOUT",
            notes="The call-out's own first dimension is preserved, not recomputed."),),
        scale_assumption=(
            "The dimension is read from the printed call-out; no drawing scale is applied."),
    )
    admitted = admit_page_observation(dataclasses.replace(
        base, admission=None,
        extraction_method=EXTRACTION_DIMENSION_DERIVED,
        dimension_chain=chain))
    result = verify_page_observation(admitted, structural_pdf)
    assert result.dimension_chain_valid is True
    assert result.status == PAGE_VERIFICATION_AWAITING_REVIEW
    assert result.operational_verified is False


def test_reviewer_confirmation_reuses_existing_review_record_vocabulary():
    confirmation = ReviewerConfirmation.from_review_record(
        {"reviewer": "00000000-0000-0000-0000-000000000001",
         "recorded_at": "2026-11-03T09:30:00+00:00",
         "review_revision": 3},
        reviewer_role="PROJECT OWNER",
        review_reference="package-7AC-task-1",
    )
    assert confirmation.reviewer_identity.endswith("0001")
    assert confirmation.review_revision == 3
    with pytest.raises(ValueError):
        ReviewerConfirmation.from_review_record(
            {}, reviewer_role="PROJECT OWNER", review_reference="x")
    with pytest.raises(ValueError):
        ReviewerConfirmation(
            reviewer_identity="x", reviewer_role="y",
            confirmed_at="2026-11-03T00:00:00", review_reference="z")
    with pytest.raises(ValueError):
        ReviewerConfirmation(
            reviewer_identity="x", reviewer_role="y",
            confirmed_at="2026-11-03T00:00:00+00:00", review_reference="z",
            confirmation_method="AI")


# ======================================================================================
# 6. Authority policy — not "structural always wins"
# ======================================================================================
def test_authority_policy_covers_every_field_family():
    assert set(FIELD_FAMILY_AUTHORITY) == set(FIELD_FAMILIES)
    assert field_authority_policy("UNKNOWN") is None
    assert field_authority_policy(FIELD_FAMILY_FINISHED_FLOOR_LEVEL).governing_discipline \
        == DISCIPLINE_ARCHITECTURAL
    assert field_authority_policy(FIELD_FAMILY_STRUCTURAL_CONNECTION).governing_discipline \
        == DISCIPLINE_STRUCTURAL


def test_architectural_evidence_cannot_satisfy_structural_fabrication_authority(
    a1_observation, a1_verification,
):
    authority = assess_observation_authority(
        a1_observation, verification=a1_verification,
        intended_use=INTENDED_USE_STRUCTURAL_FABRICATION)
    assert authority.status == AUTHORITY_REFUSED
    assert authority.allowed is False
    assert authority.fabrication_authority is False
    assert authority.overrides_other_discipline is False


def test_architectural_evidence_cannot_satisfy_structural_design_authority(
    a1_observation, a1_verification,
):
    authority = assess_observation_authority(
        a1_observation, verification=a1_verification,
        intended_use=INTENDED_USE_STRUCTURAL_DESIGN)
    assert authority.status == AUTHORITY_REFUSED
    assert authority.fabrication_authority is False


def test_structural_evidence_cannot_silently_override_architectural_requirements(
    d32_observation,
):
    # A policy test with a verification stub; no real structural verification is claimed.
    authority = assess_observation_authority(
        d32_observation, verification=_synthetic_verified_stub(),
        intended_use=INTENDED_USE_ARCHITECTURAL_COORDINATION)
    assert authority.status == AUTHORITY_REFUSED
    assert authority.allowed is False
    assert authority.overrides_other_discipline is False


def test_cross_discipline_authority_is_coordination_only(d32_observation):
    authority = assess_observation_authority(
        d32_observation, verification=_synthetic_verified_stub(),
        intended_use=INTENDED_USE_CROSS_DISCIPLINE_COORDINATION)
    assert authority.status == AUTHORITY_COORDINATION_ONLY
    assert authority.authority_scope == AUTHORITY_SCOPE_COORDINATION_ONLY
    assert authority.allowed is True
    assert authority.fabrication_authority is False
    assert authority.overrides_other_discipline is False


def test_unknown_authority_use_fails_closed_for_policy_review(
    a1_observation, a1_verification,
):
    authority = assess_observation_authority(
        a1_observation, verification=a1_verification, intended_use="NOT_A_USE")
    assert authority.status == AUTHORITY_POLICY_REVIEW_REQUIRED
    assert authority.policy_review_required is True
    assert authority.allowed is False


def test_unverified_observation_never_gets_authority(a1_observation):
    assert assess_observation_authority(a1_observation).status == AUTHORITY_UNVERIFIED


# ======================================================================================
# 7. Conflicting observations remain unresolved
# ======================================================================================
def test_conflicting_observation_is_unresolved_and_unverified(a1_observation, a1_pdf):
    conflicting = _readmit(
        a1_observation,
        comparison_status=COMPARISON_CONFLICTS,
        conflict_status=CONFLICT_PRESENT,
        comparison_reference="conflict:A1-upper-ffl-vs-second-source",
        evidence_classification=CLASS_AMBIGUOUS_OR_CONFLICTED,
    )
    result = verify_page_observation(conflicting, a1_pdf)
    assert result.status == PAGE_VERIFICATION_UNRESOLVED
    assert result.operational_verified is False
    assert "PAGE_OBSERVATION_REFUSED_UNRESOLVED" in " ".join(result.reasons)
    assert assess_observation_authority(
        conflicting, verification=result).status == AUTHORITY_UNVERIFIED


def test_unresolved_comparison_is_not_verified(a1_observation, a1_pdf):
    unresolved = _readmit(
        a1_observation,
        comparison_status=COMPARISON_UNRESOLVED,
        conflict_status=CONFLICT_NONE,
        comparison_reference="comparison:unresolved",
    )
    result = verify_page_observation(unresolved, a1_pdf)
    assert result.status == PAGE_VERIFICATION_UNRESOLVED
    assert result.operational_verified is False


# ======================================================================================
# 8. Synthetic promotion attempts
# ======================================================================================
def test_synthetic_page_observation_is_never_operational(a1_pdf):
    base = sarsfield_architectural_a1_ffl_observation(a1_pdf)
    synthetic_source = dataclasses.replace(
        base.source,
        field_source=dataclasses.replace(
            base.source.field_source, source_id="synthetic-page-source"),
    )
    synthetic = as_synthetic_page_observation(
        dataclasses.replace(base, admission=None, source=synthetic_source),
        "SYNTHETIC-PAGE-001",
    )
    result = verify_page_observation(synthetic, a1_pdf)
    assert result.status == PAGE_VERIFICATION_SYNTHETIC_VERIFIED
    assert result.operational_verified is False
    with pytest.raises(PageObservationRefused) as error:
        require_operational_page_observation(synthetic, a1_pdf)
    assert error.value.code == PAGE_OBSERVATION_REFUSED_SYNTHETIC_NOT_OPERATIONAL


def test_synthetic_record_cannot_be_relabelled_or_readmitted_operationally(a1_pdf):
    base = sarsfield_architectural_a1_ffl_observation(a1_pdf)
    synthetic_source = dataclasses.replace(
        base.source,
        field_source=dataclasses.replace(
            base.source.field_source, source_id="synthetic-page-source"),
    )
    synthetic = as_synthetic_page_observation(
        dataclasses.replace(base, admission=None, source=synthetic_source),
        "SYNTHETIC-PAGE-002",
    )
    with pytest.raises(TypeError):
        dataclasses.replace(synthetic, evidence_scope="OPERATIONAL")
    with pytest.raises(PageObservationRefused) as error:
        admit_page_observation(dataclasses.replace(synthetic, admission=None))
    assert "SOURCE" in error.value.code


# ======================================================================================
# 9. Existing M1.56G gates and D32
# ======================================================================================
def test_d32_is_still_operationally_admitted_and_fabrication_refused():
    record = d32_evidence()
    assert validate_evidence(record).status == GATE_A_VALID
    fabrication = assess_fabrication_ready(record)
    assert fabrication.status == GATE_D_FABRICATION_REFUSED
    assert fabrication.allowed is False
    assert fabrication.operational is False
    with pytest.raises(ComponentEvidenceRefused):
        require_operational_fabrication_ready(record)


def test_page_observation_does_not_change_the_component_gates(structural_pdf):
    sarsfield_structural_d32_admitted(structural_pdf)
    record = d32_evidence()
    assert assess_fabrication_ready(record).status == GATE_D_FABRICATION_REFUSED
