"""M1.56H4 — REAL STRUCTURAL EVIDENCE VERIFICATION FOR SARSFIELD COORDINATION.

The tests use the actual registered Sarsfield structural PDF and the existing A006
capture/register artifacts.  No production database, migration, catalogue, deployment or
drawing is touched.

The structural set is scanned: every H4 reading is a VISUAL AI_AWAITING_REVIEW
`PageObservation`.  The page and crop pixels are mechanically verified; the reading is not
human evidence and never grants fabrication authority.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://structural-verification.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "structural-verification-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.a006_source_registry import (  # noqa: E402
    A1_ARCHITECTURAL_SOURCE_ID,
    A3_ARCHITECTURAL_SOURCE_ID,
    DEFAULT_SOURCE_REGISTRY,
    STRUCTURAL_DESIGN_SOURCE_ID,
)
from app.cad_engine.architectural_coordination import (  # noqa: E402
    CROSS_STATUS_SECTION_PRESENT_WITH_CAPTURE_CONFLICT,
    build_architectural_coordination_report,
    load_structural_corrections,
)
from app.cad_engine.component_evidence import (  # noqa: E402
    AUTHORITY_UNVERIFIED,
    DISCIPLINE_STRUCTURAL,
    FIELD_FAMILIES,
    FIELD_FAMILY_AUTHORITY,
    FIELD_FAMILY_MEMBER_IDENTITY,
    FIELD_FAMILY_MEMBER_SECTION,
    FIELD_FAMILY_SHEET_IDENTITY,
    FIELD_FAMILY_STRUCTURAL_LEVEL,
    GATE_D_FABRICATION_REFUSED,
    INTENDED_USE_CROSS_DISCIPLINE_COORDINATION,
    OBSERVATION_KIND_VISUAL,
    PAGE_OBSERVATION_REFUSED_CROP_IMAGE_HASH_MISMATCH,
    PAGE_VERIFICATION_AWAITING_REVIEW,
    REVIEW_AI_AWAITING_REVIEW,
    REVIEW_HUMAN_CONFIRMED,
    VALUE_LEVEL_M,
    ReviewerConfirmation,
    TypedObservationValue,
    admit_page_observation,
    assess_fabrication_ready,
    assess_observation_authority,
    d32_evidence,
    field_authority_policy,
    require_operational_page_observation,
)
from app.cad_engine.structural_evidence_verification import (  # noqa: E402
    ARCHITECTURAL_LEVELS_INVESTIGATED,
    H4_OUTCOME_CAPTURE_CONFLICT_NARROWED,
    H4_OUTCOME_REMAINS_BLOCKED_NO_NUMERIC_COUNTERPART,
    H4_OUTCOME_REMAINS_PENDING_HUMAN_REVIEW,
    H4_REFUSED_SHEET_ADDRESS_MISMATCH,
    H4_REFUSED_SHEET_IDENTITY_NOT_IN_VISUAL_OBSERVATION,
    MEMBER_IDENTITY_ROLE_AND_SECTION_CONFLICT,
    MEMBER_IDENTITY_SECTION_MATCH_ONLY,
    SECTION_STATUS_PRINTED_SHEETS_DISAGREE,
    SECTION_STATUS_PRINTED_SUPPORTS_RECORDED_CORRECTION,
    SECTION_STATUS_RAW_AND_PRINTED_AGREE,
    STRUCTURAL_DOCUMENT_SHA256,
    STRUCTURAL_LEVELS_FOUND,
    STRUCTURAL_SOURCE_ID,
    STRUCTURAL_VERIFICATION_SCHEMA,
    MemberIdentityAssessment,
    SHEETS,
    build_level_search_summary,
    build_section_verification,
    build_structural_evidence_verification_report,
    verify_structural_observations,
    write_structural_evidence_verification_report,
)
from app.drawing_reading.source_document import (  # noqa: E402
    source_document_sha256_of_bytes,
)

SOURCE_ROOT_ENV = "STEELSPEC_SARSFIELD_SOURCE_DIR"
_A1_NAME = "CONSTRUCTION PLANS/SAR16_construction_A1sheets_160318.pdf"
_A3_NAME = "CONSTRUCTION PLANS/SAR16_construction_A3sheets_160318.pdf"
_STRUCTURAL_NAME = "38958_60 Sarsfield Structural drawings.pdf"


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
            pytest.skip(f"{path} does not hash to the registered {source_id}")
        return data
    pytest.skip(
        f"the real registered source {name!r} is not available locally; set "
        f"{SOURCE_ROOT_ENV} to the Sarsfield source directory")


@pytest.fixture(scope="module")
def sources() -> dict[str, bytes]:
    return {
        A1_ARCHITECTURAL_SOURCE_ID: _registered_bytes(
            _A1_NAME, A1_ARCHITECTURAL_SOURCE_ID),
        A3_ARCHITECTURAL_SOURCE_ID: _registered_bytes(
            _A3_NAME, A3_ARCHITECTURAL_SOURCE_ID),
        STRUCTURAL_DESIGN_SOURCE_ID: _registered_bytes(
            _STRUCTURAL_NAME, STRUCTURAL_DESIGN_SOURCE_ID),
    }


@pytest.fixture(scope="module")
def h3_report(sources):
    return build_architectural_coordination_report({
        A1_ARCHITECTURAL_SOURCE_ID: sources[A1_ARCHITECTURAL_SOURCE_ID],
        A3_ARCHITECTURAL_SOURCE_ID: sources[A3_ARCHITECTURAL_SOURCE_ID],
    })


@pytest.fixture(scope="module")
def report(sources, h3_report):
    return build_structural_evidence_verification_report(
        {STRUCTURAL_DESIGN_SOURCE_ID: sources[STRUCTURAL_DESIGN_SOURCE_ID]},
        architectural_observations=h3_report.observations,
        architectural_comparisons=h3_report.comparisons,
    )


@pytest.fixture(scope="module")
def written(sources, h3_report, tmp_path_factory):
    directory = tmp_path_factory.mktemp("m156h4-structural-verification")
    files = write_structural_evidence_verification_report(
        {STRUCTURAL_DESIGN_SOURCE_ID: sources[STRUCTURAL_DESIGN_SOURCE_ID]},
        directory,
        architectural_observations=h3_report.observations,
        architectural_comparisons=h3_report.comparisons,
    )
    payload = json.loads(files["report"].read_text(encoding="utf-8"))
    return files, payload


def _by_id(observations, observation_id):
    return next(o for o in observations if o.observation_id == observation_id)


def _verification_by_id(report, observation_id):
    return next(
        v for o, v in zip(report.observations, report.verifications)
        if o.observation_id == observation_id)


def _blocker_by_id(report, observation_id):
    return next(
        b for b in report.coordination_blockers
        if b.architectural_observation_id == observation_id)


# ======================================================================================
# 1. Real source identity and the printed sheet identities
# ======================================================================================
def test_registered_structural_source_matches_the_actual_pdf(sources):
    registered = DEFAULT_SOURCE_REGISTRY.by_id(STRUCTURAL_SOURCE_ID)
    assert registered is not None
    assert registered.role == "DESIGN_STRUCTURAL"
    assert registered.content_sha256 == STRUCTURAL_DOCUMENT_SHA256
    assert source_document_sha256_of_bytes(
        sources[STRUCTURAL_SOURCE_ID]) == registered.content_sha256
    assert registered.page_count == 13


def test_actual_sheet_identities_are_used(report):
    sheets = {sheet.drawing_number: sheet for sheet in SHEETS}
    assert (sheets["S101"].page_number, sheets["S101"].revision) == (4, "F")
    assert (sheets["S102"].page_number, sheets["S102"].revision) == (5, "F")
    assert (sheets["S103"].page_number, sheets["S103"].revision) == (6, "F")
    assert sheets["S101"].drawing_title == "MAIN LEVEL FLOOR & FOUNDATION PLAN"
    assert sheets["S102"].drawing_title == "UPPER LEVEL FLOOR & LOW ROOF PLAN"
    assert sheets["S103"].drawing_title == "HIGH ROOF PLAN"


def test_every_real_structural_reading_verifies_pixels_but_awaits_review(report):
    assert len(report.observations) == 12
    assert len(report.verifications) == 12
    for observation, verification in zip(report.observations, report.verifications):
        assert observation.discipline == DISCIPLINE_STRUCTURAL
        assert observation.observation_kind == OBSERVATION_KIND_VISUAL
        assert observation.review_status == REVIEW_AI_AWAITING_REVIEW
        assert observation.reviewer_confirmation is None
        assert observation.intended_use == INTENDED_USE_CROSS_DISCIPLINE_COORDINATION
        assert observation.source.role == "DESIGN_STRUCTURAL"
        assert observation.source.document_sha256 == STRUCTURAL_DOCUMENT_SHA256
        assert observation.page_image.render_spec.dpi == 150
        assert verification.status == PAGE_VERIFICATION_AWAITING_REVIEW
        assert verification.operational_verified is False
        assert verification.source_admitted is True
        assert verification.document_hash_matches is True
        assert verification.page_image_hash_matches is True
        assert verification.crop_image_hash_matches is True


def test_title_block_identity_is_a_printed_visual_fact(report):
    for drawing, page in (("S101", 4), ("S102", 5), ("S103", 6)):
        observation = _by_id(
            report.observations, f"{drawing}-P{page}-SHEET-IDENTITY")
        assert observation.field_family == FIELD_FAMILY_SHEET_IDENTITY
        assert drawing in observation.visual_observation
        assert observation.source.revision == "F"
        assert "REVISION F" in observation.visual_observation


# ======================================================================================
# 2. B6 — what the printed pages actually say
# ======================================================================================
def test_all_three_printed_schedules_read_b6_250pfc(report):
    values = {
        observation.source.drawing_number: observation.observed_value.value
        for observation in report.observations
        if observation.field_family == FIELD_FAMILY_MEMBER_SECTION
        and observation.field_name == "beam_b6_section"
    }
    assert values == {"S101": "250PFC", "S102": "250PFC", "S103": "250PFC"}
    section = report.sections["B6"]
    assert section.section == "250PFC"
    assert section.overall_status == SECTION_STATUS_PRINTED_SUPPORTS_RECORDED_CORRECTION
    assert section.human_confirmed is False
    assert section.fabrication_authority is False
    assert section.review_status == REVIEW_AI_AWAITING_REVIEW


def test_raw_200pfc_readings_and_the_recorded_correction_are_preserved(report):
    section = report.sections["B6"]
    by_sheet = {comparison.drawing_number: comparison
                for comparison in section.sheet_comparisons}
    assert by_sheet["S101"].raw_section == "250PFC"
    assert by_sheet["S102"].raw_section == "200PFC"
    assert by_sheet["S103"].raw_section == "200PFC"
    assert by_sheet["S102"].status == \
        "RAW_DISAGREES_CORRECTION_SUPPORTED_BY_PRINTED"
    assert by_sheet["S103"].status == \
        "RAW_DISAGREES_CORRECTION_SUPPORTED_BY_PRINTED"
    assert by_sheet["S102"].correction_previous == "200PFC"
    assert by_sheet["S102"].correction_corrected == "250PFC"


def test_incorrect_b6_section_reading_is_not_hidden(report):
    observations = list(report.observations)
    index = next(
        i for i, observation in enumerate(observations)
        if observation.observation_id == "S102-P5-B6-SECTION")
    mutated = dataclasses.replace(
        observations[index],
        admission=None,
        observed_value=TypedObservationValue("STRING", "200PFC", None),
    )
    observations[index] = admit_page_observation(mutated)
    section = build_section_verification(
        "B6", "250PFC", tuple(observations))
    assert section.overall_status == SECTION_STATUS_PRINTED_SHEETS_DISAGREE
    assert section.human_confirmed is False


def test_b5_prints_250ub31_on_all_three_sheets_and_still_awaits_review(report):
    values = {
        observation.source.drawing_number: observation.observed_value.value
        for observation in report.observations
        if observation.field_name == "beam_b5_section"
    }
    assert values == {"S101": "250UB31", "S102": "250UB31", "S103": "250UB31"}
    section = report.sections["B5"]
    assert section.overall_status == SECTION_STATUS_RAW_AND_PRINTED_AGREE
    assert section.human_confirmed is False


# ======================================================================================
# 3. Wrong page, revision, crop and source
# ======================================================================================
def test_wrong_page_is_refused(report, sources):
    observation = _by_id(report.observations, "S102-P5-B6-SECTION")
    changed = admit_page_observation(dataclasses.replace(
        observation,
        admission=None,
        source=dataclasses.replace(
            observation.source,
            field_source=dataclasses.replace(
                observation.source.field_source, page_number=6)),
    ))
    with pytest.raises(ValueError) as error:
        verify_structural_observations(
            (changed,), {STRUCTURAL_SOURCE_ID: sources[STRUCTURAL_SOURCE_ID]})
    assert H4_REFUSED_SHEET_ADDRESS_MISMATCH in str(error.value)


def test_wrong_revision_is_refused(report, sources):
    observation = _by_id(report.observations, "S102-P5-B6-SECTION")
    changed = admit_page_observation(dataclasses.replace(
        observation,
        admission=None,
        source=dataclasses.replace(
            observation.source,
            field_source=dataclasses.replace(
                observation.source.field_source, revision="Z")),
    ))
    with pytest.raises(ValueError) as error:
        verify_structural_observations(
            (changed,), {STRUCTURAL_SOURCE_ID: sources[STRUCTURAL_SOURCE_ID]})
    assert H4_REFUSED_SHEET_ADDRESS_MISMATCH in str(error.value)


def test_sheet_identity_must_name_its_printed_revision(report, sources):
    observation = _by_id(report.observations, "S102-P5-SHEET-IDENTITY")
    changed = admit_page_observation(dataclasses.replace(
        observation,
        admission=None,
        visual_observation="Title block prints DWG No. S102.",
    ))
    with pytest.raises(ValueError) as error:
        verify_structural_observations(
            (changed,), {STRUCTURAL_SOURCE_ID: sources[STRUCTURAL_SOURCE_ID]})
    assert H4_REFUSED_SHEET_IDENTITY_NOT_IN_VISUAL_OBSERVATION in str(error.value)


def test_incorrect_crop_hash_is_refused(report, sources):
    observation = _by_id(report.observations, "S102-P5-B6-SECTION")
    changed = admit_page_observation(dataclasses.replace(
        observation,
        admission=None,
        crop_image=dataclasses.replace(observation.crop_image, sha256="0" * 64),
    ))
    with pytest.raises(ValueError) as error:
        verify_structural_observations(
            (changed,), {STRUCTURAL_SOURCE_ID: sources[STRUCTURAL_SOURCE_ID]})
    assert PAGE_OBSERVATION_REFUSED_CROP_IMAGE_HASH_MISMATCH in str(error.value)


def test_wrong_source_bytes_are_refused(report, sources):
    observation = _by_id(report.observations, "S102-P5-B6-SECTION")
    with pytest.raises(ValueError):
        verify_structural_observations(
            (observation,),
            {STRUCTURAL_SOURCE_ID: sources[A1_ARCHITECTURAL_SOURCE_ID]})


def test_modified_structural_pdf_is_refused(report, sources):
    observation = _by_id(report.observations, "S102-P5-B6-SECTION")
    with pytest.raises(ValueError):
        verify_structural_observations(
            (observation,),
            {STRUCTURAL_SOURCE_ID: sources[STRUCTURAL_SOURCE_ID][:-100]})


# ======================================================================================
# 4. AI-pending evidence is never human confirmation
# ======================================================================================
def test_ai_pending_observation_is_never_operational(report, sources):
    observation = _by_id(report.observations, "S102-P5-B6-SECTION")
    verification = _verification_by_id(report, observation.observation_id)
    assert verification.operational_verified is False
    with pytest.raises(Exception):
        require_operational_page_observation(
            observation, sources[STRUCTURAL_SOURCE_ID])
    authority = assess_observation_authority(
        observation, verification=verification)
    assert authority.status == AUTHORITY_UNVERIFIED
    assert authority.fabrication_authority is False


def test_a_capture_correction_cannot_be_adapted_into_a_human_confirmation():
    correction = next(
        correction for correction in load_structural_corrections()
        if correction.mark == "B6" and correction.drawing_number == "S102")
    assert correction.classification == "CAPTURE_ERROR"
    with pytest.raises(ValueError):
        ReviewerConfirmation.from_review_record(
            correction.as_dict(),
            reviewer_role="REVIEWER",
            review_reference="test-reference")
    assert "reviewer" not in correction.as_dict()
    assert "recorded_at" not in correction.as_dict()


def test_correction_is_not_promoted_in_the_report(report):
    section = report.sections["B6"]
    assert section.human_confirmed is False
    assert section.review_status == REVIEW_AI_AWAITING_REVIEW
    assert all(
        observation.review_status != REVIEW_HUMAN_CONFIRMED
        for observation in report.observations)
    with pytest.raises(ValueError):
        dataclasses.replace(
            section, human_confirmed=True, review_status=REVIEW_AI_AWAITING_REVIEW)


def test_attaching_a_confirmation_to_an_ai_observation_is_refused(report):
    observation = _by_id(report.observations, "S102-P5-B6-SECTION")
    confirmation = ReviewerConfirmation(
        reviewer_identity="test-reviewer",
        reviewer_role="STRUCTURAL_ENGINEER",
        confirmed_at="2026-11-03T00:00:00+00:00",
        review_reference="test-reference",
    )
    with pytest.raises(Exception):
        admit_page_observation(dataclasses.replace(
            observation, admission=None, reviewer_confirmation=confirmation))


# ======================================================================================
# 5. Numeric levels — only a printed value is a level
# ======================================================================================
def test_only_the_printed_numeric_level_is_recorded(report):
    level_observations = [
        observation for observation in report.observations
        if observation.field_family == FIELD_FAMILY_STRUCTURAL_LEVEL
    ]
    assert len(level_observations) == 1
    only = level_observations[0]
    assert only.observation_id == "S101-P4-FFL-22.900"
    assert only.observed_value.value == 22.900
    assert only.observed_value.unit == "m"
    assert only.source.drawing_number == "S101"
    assert report.level_search.levels_found == STRUCTURAL_LEVELS_FOUND == (22.900,)
    for drawing in ("S102", "S103"):
        assert not any(
            observation.field_family == FIELD_FAMILY_STRUCTURAL_LEVEL
            and observation.source.drawing_number == drawing
            for observation in report.observations)


def test_a_drawing_title_cannot_be_recorded_as_a_numeric_level():
    with pytest.raises(ValueError):
        TypedObservationValue(
            VALUE_LEVEL_M, "UPPER LEVEL FLOOR & LOW ROOF PLAN", "m")
    search = build_level_search_summary()
    assert "UPPER LEVEL FLOOR & LOW ROOF PLAN" in search.titles_are_not_levels
    assert "HIGH ROOF PLAN" in search.titles_are_not_levels
    assert search.levels_found == (22.900,)
    assert search.requested_levels_not_found == (20.200, 20.560, 25.900)


def test_requested_architectural_levels_have_no_numeric_structural_counterpart(report):
    assert ARCHITECTURAL_LEVELS_INVESTIGATED == (20.200, 20.560, 25.900)
    for verification in report.level_verifications:
        assert verification.level_m in ARCHITECTURAL_LEVELS_INVESTIGATED
        assert verification.structural_counterparts == ()
        assert verification.status == "NO_NUMERIC_STRUCTURAL_COUNTERPART"
        assert verification.blocked is True
        assert verification.fabrication_authority is False
    unmatched = {level.level_m for level in report.unmatched_structural_levels}
    assert unmatched == {22.900}
    assert all(
        level.status == "NO_ARCHITECTURAL_COUNTERPART_IN_H3_SET"
        for level in report.unmatched_structural_levels)


# ======================================================================================
# 6. Matching section sizes are not member identity
# ======================================================================================
def test_matching_sections_do_not_establish_member_identity(report):
    assessments = {assessment.reference_id: assessment
                   for assessment in report.member_identities}
    assert set(assessments) == {
        "ARCH-250UB31-A3P8", "ARCH-250PFC-LINTEL-A3P8",
        "ARCH-250PFC-STRINGERS-A3P57"}
    assert all(
        assessment.identity_established is False
        for assessment in assessments.values())
    assert assessments["ARCH-250UB31-A3P8"].status == \
        MEMBER_IDENTITY_SECTION_MATCH_ONLY
    assert assessments["ARCH-250UB31-A3P8"].section_match_only is True
    assert assessments["ARCH-250PFC-LINTEL-A3P8"].status == \
        MEMBER_IDENTITY_SECTION_MATCH_ONLY
    assert "B5 = 250UB31" in assessments["ARCH-250UB31-A3P8"].\
        structural_section_candidates
    assert "B6 = 250PFC" in assessments["ARCH-250PFC-LINTEL-A3P8"].\
        structural_section_candidates


def test_section_match_only_cannot_be_claimed_as_identity():
    with pytest.raises(ValueError):
        MemberIdentityAssessment(
            reference_id="X",
            architectural_section="250UB31",
            architectural_observation_id="A3-P8-250UB31",
            architectural_citation="citation",
            architectural_context="context",
            structural_section_candidates=("B5 = 250UB31",),
            structural_role_candidates=(),
            identity_established=True,
            section_match_only=False,
            status=MEMBER_IDENTITY_SECTION_MATCH_ONLY,
            human_evidence_referenced=(),
            fabrication_authority=False,
            reasons=("test",),
        )


def test_stair_stringer_role_and_section_conflict_is_preserved(report):
    observation = _by_id(report.observations, "S101-P4-B14-STRINGER")
    assert observation.field_family == FIELD_FAMILY_MEMBER_IDENTITY
    assert observation.observed_value.value == "B14(STRINGER)"
    b14 = report.sections["B14"]
    assert b14.section == "150UB18"
    assert b14.overall_status == SECTION_STATUS_RAW_AND_PRINTED_AGREE
    assessment = next(
        assessment for assessment in report.member_identities
        if assessment.reference_id == "ARCH-250PFC-STRINGERS-A3P57")
    assert assessment.status == MEMBER_IDENTITY_ROLE_AND_SECTION_CONFLICT
    assert assessment.identity_established is False
    assert "150UB18" in " ".join(assessment.structural_role_candidates)
    assert set(assessment.human_evidence_referenced) == {"HC-08", "HC-09"}
    reasons = " ".join(assessment.reasons)
    assert "250PFC" in reasons and "150UB18" in reasons
    assert "unresolved" in reasons.lower()


# ======================================================================================
# 7. H3 blockers — narrowed versus remaining
# ======================================================================================
def test_h3_capture_conflict_is_narrowed_but_not_closed(report):
    for observation_id in ("A3-P8-250PFC-LINTEL", "A3-P57-250PFC-STRINGERS"):
        blocker = _blocker_by_id(report, observation_id)
        assert blocker.h3_status == \
            CROSS_STATUS_SECTION_PRESENT_WITH_CAPTURE_CONFLICT
        assert blocker.h4_outcome == H4_OUTCOME_CAPTURE_CONFLICT_NARROWED
        assert blocker.blocked is True
        assert blocker.fabrication_authority is False
        assert "AI_AWAITING_REVIEW" in blocker.remaining_blocker


def test_h3_25_900_level_remains_blocked(report):
    blocker = _blocker_by_id(report, "A3-P8-FFL-25.900")
    assert blocker.h4_outcome == H4_OUTCOME_REMAINS_BLOCKED_NO_NUMERIC_COUNTERPART
    assert blocker.blocked is True


def test_h3_250ub31_agreement_remains_pending_human_review(report):
    blocker = _blocker_by_id(report, "A3-P8-250UB31")
    assert blocker.h4_outcome == H4_OUTCOME_REMAINS_PENDING_HUMAN_REVIEW
    assert blocker.blocked is True


def test_every_h3_blocker_remains_blocked_and_coordination_only(report, h3_report):
    assert len(report.coordination_blockers) == len(h3_report.comparisons) == 17
    assert all(blocker.blocked is True for blocker in report.coordination_blockers)
    assert all(blocker.fabrication_authority is False
               for blocker in report.coordination_blockers)
    assert all(comparison.blocked is True for comparison in h3_report.comparisons)
    assert all(comparison.fabrication_authority is False
               for comparison in h3_report.comparisons)


def test_no_fabrication_authority_anywhere_in_the_report(report):
    assert all(
        observation.review_status == REVIEW_AI_AWAITING_REVIEW
        for observation in report.observations)
    assert all(
        section.fabrication_authority is False
        for section in report.sections.values())
    assert all(
        verification.fabrication_authority is False
        for verification in report.level_verifications)
    assert all(
        assessment.fabrication_authority is False
        for assessment in report.member_identities)
    assert all(
        blocker.fabrication_authority is False
        for blocker in report.coordination_blockers)


# ======================================================================================
# 8. Existing H1/H2/H3/M1.56G protections
# ======================================================================================
def test_existing_h1_h2_and_m156g_protections_remain(sources):
    from scripts.detail32_review import build_detail32_review_pack

    assert assess_fabrication_ready(d32_evidence()).status == GATE_D_FABRICATION_REFUSED
    pack = build_detail32_review_pack(sources[STRUCTURAL_DESIGN_SOURCE_ID])
    assert pack.status == "AWAITING_REVIEW"
    assert pack.human_confirmation is None


def test_existing_h3_report_is_unchanged(h3_report):
    assert len(h3_report.observations) == 17
    assert len(h3_report.comparisons) == 17
    assert all(comparison.blocked is True for comparison in h3_report.comparisons)
    pfc = [
        comparison for comparison in h3_report.comparisons
        if comparison.architectural_observation_id == "A3-P8-250PFC-LINTEL"]
    assert pfc[0].status == CROSS_STATUS_SECTION_PRESENT_WITH_CAPTURE_CONFLICT


def test_new_field_families_have_structural_authority_policy():
    assert set(FIELD_FAMILY_AUTHORITY) == set(FIELD_FAMILIES)
    for family in (FIELD_FAMILY_MEMBER_IDENTITY, FIELD_FAMILY_STRUCTURAL_LEVEL,
                   FIELD_FAMILY_SHEET_IDENTITY):
        policy = field_authority_policy(family)
        assert policy is not None
        assert policy.governing_discipline == DISCIPLINE_STRUCTURAL
        assert INTENDED_USE_CROSS_DISCIPLINE_COORDINATION in policy.permitted_uses


def test_real_printed_observations_explain_the_h3_capture_conflict(report, h3_report):
    # H3 preserved a raw 200PFC capture conflict; H4 preserves it and adds the printed
    # 250PFC reading.  Neither report is rewritten by the other.
    h3_comparison = next(
        comparison for comparison in h3_report.comparisons
        if comparison.architectural_observation_id == "A3-P8-250PFC-LINTEL")
    assert "200PFC" in " ".join(h3_comparison.reasons)
    assert report.sections["B6"].overall_status == \
        SECTION_STATUS_PRINTED_SUPPORTS_RECORDED_CORRECTION
    assert "200PFC" in " ".join(report.sections["B6"].reasons) or any(
        comparison.raw_section == "200PFC"
        for comparison in report.sections["B6"].sheet_comparisons)


# ======================================================================================
# 9. Report artifact
# ======================================================================================
def test_report_artifact_is_written_without_human_confirmation(written):
    files, payload = written
    assert payload["schema"] == STRUCTURAL_VERIFICATION_SCHEMA
    assert payload["human_confirmation"]["obtained"] is False
    assert payload["fabrication_authority"] is False
    assert len(payload["observations"]) == 12
    assert all(
        observation["review_status"] == REVIEW_AI_AWAITING_REVIEW
        for observation in payload["observations"])
    assert all(
        observation["authority"]["fabrication_authority"] is False
        for observation in payload["observations"])
    assert payload["section_verifications"]["B6"]["overall_status"] == \
        SECTION_STATUS_PRINTED_SUPPORTS_RECORDED_CORRECTION
    assert payload["section_verifications"]["B6"]["human_confirmed"] is False
    assert payload["level_search"]["levels_found"] == [22.900]
    assert payload["level_search"]["requested_levels_not_found"] == \
        [20.200, 20.560, 25.900]
    assert all(
        blocker["blocked"] is True for blocker in payload["coordination_blockers"])
    assert payload["blockers_remaining"] == [
        blocker["comparison_id"] for blocker in payload["coordination_blockers"]]
    assert files["report"].exists()
    for key, path in files.items():
        if key == "report":
            continue
        assert path.exists()
        assert hashlib.sha256(path.read_bytes()).hexdigest()


def test_report_json_never_claims_a_human_confirmed_structural_observation(written):
    _, payload = written
    assert all(
        observation["review_status"] != REVIEW_HUMAN_CONFIRMED
        for observation in payload["observations"])
    assert all(
        verification["human_confirmed"] is False
        for verification in payload["section_verifications"].values())
    assert "HUMAN_CONFIRMED" not in json.dumps(payload["observations"])
