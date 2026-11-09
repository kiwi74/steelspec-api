"""M1.56H5 — REAL SARSFIELD STAIR IDENTITY AND GEOMETRY RECONCILIATION TESTS.

The tests use the actual registered Sarsfield architectural A1/A3 PDFs and the registered
structural PDF.  No production database, Supabase, migration, catalogue, deployment, CAD,
drawing or fabrication output is touched.

What the tests prove:

  * the three source documents hash to the A006 registry (no re-typed hashes);
  * every architectural fact is exact text-layer evidence verified against the page's own
    text, and every structural reading stays AI_AWAITING_REVIEW;
  * the printed locations place detail 74 / ST2 at grid K / numeric grid 1-2 and
    B14(STRINGER) at numeric gridlines 5-6;
  * a matching STRINGER label or a matching section size is not identity;
  * missing grid evidence leaves identity unresolved;
  * the 100 mm open-riser gap, the 100 mm handrail upright spacing and the 280 mm going
    are different printed properties and are not conflated;
  * an AI reading cannot be promoted to human-confirmed, and no H5 component can grant
    fabrication authority;
  * the H1/H2/H3/H4/M1.56G protections are not weakened.
"""
from __future__ import annotations

import dataclasses
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://stair-identity.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "stair-identity-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.a006_source_registry import (  # noqa: E402
    A1_ARCHITECTURAL_SOURCE_ID,
    A3_ARCHITECTURAL_SOURCE_ID,
    DEFAULT_SOURCE_REGISTRY,
    STRUCTURAL_DESIGN_SOURCE_ID,
)
from app.cad_engine.architectural_coordination import (  # noqa: E402
    ARCHITECTURAL_COORDINATION_SCHEMA,
)
from app.cad_engine.component_evidence import (  # noqa: E402
    DISCIPLINE_ARCHITECTURAL,
    DISCIPLINE_STRUCTURAL,
    GATE_D_FABRICATION_REFUSED,
    OBSERVATION_KIND_TEXT,
    OBSERVATION_KIND_VISUAL,
    PAGE_VERIFICATION_AWAITING_REVIEW,
    PAGE_VERIFICATION_VERIFIED,
    PageObservationRefused,
    REVIEW_AI_AWAITING_REVIEW,
    REVIEW_HUMAN_CONFIRMED,
    REVIEW_NOT_REQUIRED,
    ReviewerConfirmation,
    admit_page_observation,
    assess_fabrication_ready,
    d32_evidence,
)
from app.cad_engine.stair_identity_reconciliation import (  # noqa: E402
    A1_PAGE_COUNT,
    A1_SOURCE_ID,
    A3_PAGE_COUNT,
    A3_SOURCE_ID,
    EXTERNAL_ST2_GEOMETRY,
    IDENTITY_DIFFERENT_BY_LOCATION_AND_TYPE,
    IDENTITY_LOCATION_CONSISTENT_CROSS_REFERENCE_ABSENT,
    IDENTITY_SAME_STAIR_CONFIRMED,
    IDENTITY_SECTION_MATCH_ONLY,
    IDENTITY_UNRESOLVED,
    INTERNAL_MAIN_ST1_GEOMETRY,
    INTERNAL_SECONDARY_ST1_GEOMETRY,
    MEMBER_B14_IDENTITY,
    OUTCOME_B_DIFFERENT_PHYSICAL_STAIRS,
    STAIR_RECONCILIATION_SCHEMA,
    STAIR_RECONCILIATION_VERSION,
    STRUCTURAL_SOURCE_ID,
    StairLocation,
    assess_detail74_vs_b14,
    assess_section_size_only,
    build_stair_identity_reconciliation_report,
    build_stair_locations,
    build_stair_observations,
    verify_stair_observations,
    write_stair_identity_reconciliation_report,
)
from app.cad_engine.structural_evidence_verification import (  # noqa: E402
    FACTS_BY_SHEET as H4_FACTS_BY_SHEET,
    H4_REFUSED_OBSERVATION_NOT_AI_AWAITING_REVIEW,
    SHEETS as H4_SHEETS,
    STRUCTURAL_VERIFICATION_SCHEMA,
    verify_structural_observations,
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
        A1_SOURCE_ID: _registered_bytes(_A1_NAME, A1_ARCHITECTURAL_SOURCE_ID),
        A3_SOURCE_ID: _registered_bytes(_A3_NAME, A3_ARCHITECTURAL_SOURCE_ID),
        STRUCTURAL_SOURCE_ID: _registered_bytes(
            _STRUCTURAL_NAME, STRUCTURAL_DESIGN_SOURCE_ID),
    }


@pytest.fixture(scope="module")
def report(sources):
    return build_stair_identity_reconciliation_report(sources)


@pytest.fixture(scope="module")
def written(sources, tmp_path_factory):
    directory = tmp_path_factory.mktemp("m156h5-stair-identity-reconciliation")
    files = write_stair_identity_reconciliation_report(sources, directory)
    payload = json.loads(files["report"].read_text(encoding="utf-8"))
    return files, payload


def _observation(report, observation_id):
    return next(
        observation for observation in report.observations
        if observation.observation_id == observation_id)


def _assessment(report, reference_id):
    return next(
        assessment for assessment in report.identity_assessments
        if assessment.reference_id == reference_id)


def _location(
    stair_id: str,
    label: str,
    grid_numbers: tuple[int, ...],
    *,
    available: bool = True,
) -> StairLocation:
    return StairLocation(
        stair_id=stair_id,
        label=label,
        label_observation_id=f"{stair_id}-LABEL",
        grid_letter=None,
        grid_numbers=grid_numbers,
        between_grid_numbers=True if grid_numbers else None,
        outside_grid_letter=None,
        source_observation_ids=(f"{stair_id}-LABEL",),
        evidence=("adversarial location fixture",),
        location_evidence_available=available,
    )


# ======================================================================================
# 1. Real source identity
# ======================================================================================
def test_registered_sources_are_the_real_sarsfield_documents(sources):
    for source_id, page_count in (
            (A1_SOURCE_ID, A1_PAGE_COUNT),
            (A3_SOURCE_ID, A3_PAGE_COUNT),
            (STRUCTURAL_SOURCE_ID, 13)):
        registered = DEFAULT_SOURCE_REGISTRY.by_id(source_id)
        assert registered is not None
        assert source_document_sha256_of_bytes(sources[source_id]) == \
            registered.content_sha256
        assert registered.page_count == page_count


# ======================================================================================
# 2. Evidence status: text-layer exact; structural AI-awaiting-review
# ======================================================================================
def test_all_observations_verify_and_keep_their_evidence_status(report):
    architectural = [
        o for o in report.observations
        if o.discipline == DISCIPLINE_ARCHITECTURAL]
    structural = [
        o for o in report.observations
        if o.discipline == DISCIPLINE_STRUCTURAL]
    assert len(architectural) == 31
    assert len(structural) == 9
    assert len(report.observations) == 40
    assert all(
        o.observation_kind == OBSERVATION_KIND_TEXT
        and o.review_status == REVIEW_NOT_REQUIRED
        for o in architectural)
    assert all(
        o.observation_kind == OBSERVATION_KIND_VISUAL
        and o.review_status == REVIEW_AI_AWAITING_REVIEW
        and o.reviewer_confirmation is None
        for o in structural)
    for observation, verification in zip(
            report.observations, report.verifications):
        if observation.discipline == DISCIPLINE_ARCHITECTURAL:
            assert verification.status == PAGE_VERIFICATION_VERIFIED
            assert verification.operational_verified is True
        else:
            assert verification.status == PAGE_VERIFICATION_AWAITING_REVIEW
            assert verification.operational_verified is False


def test_architectural_text_facts_are_exact_page_text(report):
    cases = {
        "A3-P57-RISERS": (181, "mm"),
        "A3-P57-TREADS": (305, "mm"),
        "A3-P57-GOING": (280, "mm"),
        "A3-P57-OPEN-RISER-GAP": (100, "mm"),
        "A3-P57-HANDRAIL-SPACING": (100, "mm"),
        "A3-P57-WIDTH": (1000, "mm"),
        "A3-P57-STRINGERS": ("250PFC", None),
        "A3-P57-GRID-K": ("K", None),
        "A3-P53-RISERS": (188, "mm"),
        "A3-P53-TREADS": (275, "mm"),
        "A3-P53-GOING": (250, "mm"),
        "A3-P56-RISERS": (180, "mm"),
        "A3-P56-TREADS": (280, "mm"),
        "A3-P56-GOING": (255, "mm"),
        "A3-P56-LEVEL-22.900": (22.900, "m"),
        "A3-P56-LEVEL-20.560": (20.560, "m"),
        "A1-P8-ST2": ("ST2 - EXTERIOR STAIR", None),
        "A1-P6-ST1-EAST": ("ST1 - TIMBER STAIR", None),
        "A1-P6-ST1-WEST": ("ST1 - TIMBER STAIR", None),
    }
    for observation_id, (value, unit) in cases.items():
        observed = _observation(report, observation_id).observed_value
        assert observed.value == value, observation_id
        assert observed.unit == unit, observation_id


# ======================================================================================
# 3. Printed locations
# ======================================================================================
def test_printed_locations_are_derived_from_grid_evidence(report):
    locations = build_stair_locations(report.observations)
    assert set(locations) == {"ST2", "B14", "ST1"}
    st2 = locations["ST2"]
    assert (st2.grid_letter, st2.grid_numbers) == ("K", (1, 2))
    assert st2.between_grid_numbers is True
    assert st2.outside_grid_letter is True
    assert st2.location_evidence_available is True
    b14 = locations["B14"]
    assert b14.grid_letter is None
    assert b14.grid_numbers == (5, 6)
    assert b14.between_grid_numbers is True
    assert b14.location_evidence_available is True
    st1 = locations["ST1"]
    assert st1.grid_numbers == (5, 6)
    assert st1.between_grid_numbers is True
    assert st1.location_evidence_available is True


# ======================================================================================
# 4. The physical identity conclusion
# ======================================================================================
def test_detail74_and_b14_are_different_physical_stairs(report):
    assessment = _assessment(report, "DETAIL-74-VS-B14")
    assert assessment.status == IDENTITY_DIFFERENT_BY_LOCATION_AND_TYPE
    assert assessment.same_physical_stair is False
    assert assessment.identity_established is False
    assert assessment.human_confirmed is False
    assert assessment.fabrication_authority is False
    reasons = " ".join(assessment.reasons).lower()
    assert "disjoint" in reasons
    assert "matching stringer word" in reasons
    assert "grid k" in reasons and "(5, 6)" in reasons


def test_b14_is_location_consistent_with_st1_but_not_identified(report):
    assessment = _assessment(report, "B14-VS-ST1")
    assert assessment.status == \
        IDENTITY_LOCATION_CONSISTENT_CROSS_REFERENCE_ABSENT
    assert assessment.same_physical_stair is None
    assert assessment.identity_established is False
    assert assessment.fabrication_authority is False
    assert "unresolved" in assessment.residual_uncertainty.lower()


# ======================================================================================
# 5. Adversarial identity tests
# ======================================================================================
def test_same_section_size_does_not_establish_member_identity():
    assessment = assess_section_size_only(
        section="250PFC",
        architectural_observation_id="A3-P57-STRINGERS",
        structural_observation_id="S101-P4-B6-SECTION",
        architectural_context="C-07.74 detail 74 exterior stair stringers",
        structural_context="S101 beam schedule B6",
    )
    assert assessment.status == IDENTITY_SECTION_MATCH_ONLY
    assert assessment.same_physical_stair is None
    assert assessment.identity_established is False
    assert "matching section size is not" in " ".join(
        assessment.reasons).lower()


def test_same_stringer_label_at_a_different_location_is_not_identity():
    first = _location("A", "B14(STRINGER)", (1, 2))
    second = _location("B", "B14(STRINGER)", (5, 6))
    assessment = assess_detail74_vs_b14(first, second)
    assert assessment.status == IDENTITY_DIFFERENT_BY_LOCATION_AND_TYPE
    assert assessment.same_physical_stair is False
    assert "matching stringer word" in " ".join(
        assessment.reasons).lower()


def test_a_printed_cross_reference_is_required_before_same_stair(report):
    assessment = assess_detail74_vs_b14(
        report.locations["ST2"], report.locations["B14"],
        printed_cross_reference="PRINTED-S-REF")
    assert assessment.status == IDENTITY_SAME_STAIR_CONFIRMED
    assert assessment.same_physical_stair is True
    assert assessment.identity_established is True
    assert assessment.human_confirmed is False
    assert assessment.fabrication_authority is False
    with pytest.raises(ValueError):
        dataclasses.replace(
            report.identity_assessments[0],
            same_physical_stair=True,
            printed_cross_reference=None)


def test_missing_grid_or_location_evidence_is_unresolved(report):
    missing = _location("MISSING", "NO LABEL", (), available=False)
    assessment = assess_detail74_vs_b14(missing, report.locations["B14"])
    assert assessment.status == IDENTITY_UNRESOLVED
    assert assessment.same_physical_stair is None
    empty_grids = _location("EMPTY", "B14(STRINGER)", ())
    assessment = assess_detail74_vs_b14(empty_grids, report.locations["B14"])
    assert assessment.status == IDENTITY_UNRESOLVED
    assert assessment.same_physical_stair is None


# ======================================================================================
# 6. Section reconciliation
# ======================================================================================
def test_section_reconciliation_preserves_both_printed_values(report):
    reconciliation = report.section_reconciliation
    assert reconciliation.outcome == OUTCOME_B_DIFFERENT_PHYSICAL_STAIRS
    assert reconciliation.same_member is False
    assert reconciliation.preserved_values == ("250PFC", "150UB18")
    assert reconciliation.external_stair_structural_mark_located is False
    assert reconciliation.fabrication_authority is False
    assert reconciliation.architectural_observation_id == "A3-P57-STRINGERS"
    assert reconciliation.structural_observation_id == "S101-P4-B14-SECTION"


# ======================================================================================
# 7. The 100 mm / 280 mm properties are not conflated
# ======================================================================================
def test_100mm_gap_100mm_spacing_and_280mm_going_are_distinct(report):
    gap = _observation(report, "A3-P57-OPEN-RISER-GAP")
    spacing = _observation(report, "A3-P57-HANDRAIL-SPACING")
    going = _observation(report, "A3-P57-GOING")
    assert gap.field_name == "open_riser_gap_max"
    assert gap.observed_value.value == 100
    assert "not the handrail upright spacing" in gap.interpretation
    assert spacing.field_name == "handrail_upright_max_spacing"
    assert spacing.observed_value.value == 100
    assert "distinct from the 100 max open-riser" in \
        spacing.source.scope_limitation.lower()
    assert going.field_name == "going"
    assert going.observed_value.value == 280
    geometry = EXTERNAL_ST2_GEOMETRY
    assert (geometry.going_mm, geometry.nosing_mm, geometry.tread_mm) == \
        (280, 25, 305)
    assert geometry.open_riser_gap_max_mm == 100
    assert geometry.handrail_upright_spacing_max_mm == 100
    assert INTERNAL_MAIN_ST1_GEOMETRY.going_mm == 255
    assert INTERNAL_MAIN_ST1_GEOMETRY.tread_mm == 280
    assert INTERNAL_SECONDARY_ST1_GEOMETRY.going_mm == 250
    assert INTERNAL_SECONDARY_ST1_GEOMETRY.tread_mm == 275
    with pytest.raises(ValueError):
        dataclasses.replace(EXTERNAL_ST2_GEOMETRY, going_mm=300)


def test_geometry_comparisons_do_not_infer_unprinted_member_geometry(report):
    comparisons = {
        comparison.reference_id: comparison
        for comparison in report.geometry_comparisons}
    assert set(comparisons) == {
        "EXTERNAL-ST2-VS-INTERNAL-MAIN-ST1",
        "EXTERNAL-ST2-VS-INTERNAL-SECONDARY-ST1",
        "EXTERNAL-ST2-VS-B14-MEMBER",
    }
    for reference_id in (
            "EXTERNAL-ST2-VS-INTERNAL-MAIN-ST1",
            "EXTERNAL-ST2-VS-INTERNAL-SECONDARY-ST1"):
        comparison = comparisons[reference_id]
        assert comparison.status == "STAIR_GEOMETRY_DIFFERS"
        assert "stair type" in " ".join(comparison.differences)
        assert comparison.fabrication_authority is False
    member = comparisons["EXTERNAL-ST2-VS-B14-MEMBER"]
    assert member.status == "MEMBER_GEOMETRY_NOT_PRINTED"
    assert member.internal_geometry is None
    assert member.differences == ()
    assert MEMBER_B14_IDENTITY["section"] == "150UB18"
    assert "not printed" in MEMBER_B14_IDENTITY["scope_limitation"].lower()


# ======================================================================================
# 8. Wrong drawing, revision, source bytes and crop hash are refused
# ======================================================================================
def test_incorrect_drawing_number_is_refused(sources, report):
    observation = _observation(report, "A3-P57-GOING")
    changed = dataclasses.replace(
        observation,
        admission=None,
        source=dataclasses.replace(
            observation.source,
            field_source=dataclasses.replace(
                observation.source.field_source,
                drawing_number="C-07.99")))
    changed = admit_page_observation(changed)
    with pytest.raises(PageObservationRefused) as excinfo:
        verify_stair_observations((changed,), sources)
    assert excinfo.value.code == "H5_REFUSED_ARCHITECTURAL_TEXT_NOT_VERIFIED"
    assert "drawing" in excinfo.value.detail.lower()


def test_incorrect_revision_is_refused(sources, report):
    observation = _observation(report, "A3-P57-GOING")
    changed = dataclasses.replace(
        observation,
        admission=None,
        revision_text_observation="Z construction16/03/18",
        source=dataclasses.replace(
            observation.source,
            field_source=dataclasses.replace(
                observation.source.field_source,
                revision="Z")))
    changed = admit_page_observation(changed)
    with pytest.raises(PageObservationRefused) as excinfo:
        verify_stair_observations((changed,), sources)
    assert excinfo.value.code == "H5_REFUSED_ARCHITECTURAL_TEXT_NOT_VERIFIED"
    assert "revision" in excinfo.value.detail.lower()


def test_incorrect_source_bytes_are_refused(sources):
    corrupted = bytearray(sources[A1_SOURCE_ID])
    corrupted[-1] ^= 0xFF
    with pytest.raises(ValueError, match="hashes to"):
        build_stair_observations({
            **sources, A1_SOURCE_ID: bytes(corrupted)})


def test_changed_crop_hash_is_refused(sources, report):
    observation = _observation(report, "A3-P57-STRINGERS")
    changed = dataclasses.replace(
        observation,
        admission=None,
        crop_image=dataclasses.replace(
            observation.crop_image, sha256="0" * 64))
    changed = admit_page_observation(changed)
    with pytest.raises(PageObservationRefused) as excinfo:
        verify_stair_observations((changed,), sources)
    assert excinfo.value.code == "H5_REFUSED_ARCHITECTURAL_TEXT_NOT_VERIFIED"
    assert "crop" in excinfo.value.detail.lower()


# ======================================================================================
# 9. AI-pending evidence cannot be promoted; no fabrication authority
# ======================================================================================
def test_ai_pending_structural_reading_cannot_be_promoted(sources, report):
    observation = _observation(report, "S101-P4-B14-STRINGER")
    confirmation = ReviewerConfirmation(
        reviewer_identity="test-reviewer-not-a-real-human",
        reviewer_role="TEST_FIXTURE",
        confirmed_at="2026-11-04T00:00:00+13:00",
        review_reference="H5-TEST-ONLY",
        notes="test carrier; never accepted as a real human confirmation")
    changed = dataclasses.replace(
        observation,
        admission=None,
        review_status=REVIEW_HUMAN_CONFIRMED,
        reviewer_confirmation=confirmation)
    changed = admit_page_observation(changed)
    with pytest.raises(PageObservationRefused) as excinfo:
        verify_structural_observations((changed,), sources)
    assert excinfo.value.code == H4_REFUSED_OBSERVATION_NOT_AI_AWAITING_REVIEW
    assert report.human_confirmation_obtained is False
    assert all(
        observation.review_status == REVIEW_AI_AWAITING_REVIEW
        for observation in report.observations
        if observation.discipline == DISCIPLINE_STRUCTURAL)


def test_no_component_can_grant_fabrication_authority(report):
    assert report.human_confirmation_obtained is False
    assert all(
        assessment.fabrication_authority is False
        for assessment in report.identity_assessments)
    assert report.section_reconciliation.fabrication_authority is False
    assert all(
        comparison.fabrication_authority is False
        for comparison in report.geometry_comparisons)
    payload = report.as_dict()
    assert payload["fabrication_authority"] is False
    assert payload["human_confirmation"]["obtained"] is False
    with pytest.raises(ValueError):
        dataclasses.replace(
            report.identity_assessments[0], fabrication_authority=True)
    with pytest.raises(ValueError):
        dataclasses.replace(
            report.section_reconciliation, fabrication_authority=True)
    with pytest.raises(ValueError):
        dataclasses.replace(
            report.identity_assessments[0], identity_established=True)


# ======================================================================================
# 10. Existing protections remain intact
# ======================================================================================
def test_existing_h1_h2_h3_h4_and_m156g_protections_remain(sources):
    from scripts.detail32_review import build_detail32_review_pack

    assert assess_fabrication_ready(d32_evidence()).status == \
        GATE_D_FABRICATION_REFUSED
    pack = build_detail32_review_pack(sources[STRUCTURAL_SOURCE_ID])
    assert pack.status == "AWAITING_REVIEW"
    assert pack.human_confirmation is None
    assert STRUCTURAL_VERIFICATION_SCHEMA == \
        "steelspec-structural-evidence-verification-1"
    assert ARCHITECTURAL_COORDINATION_SCHEMA == \
        "steelspec-architectural-coordination-1"
    assert len(H4_SHEETS) == 3
    assert H4_SHEETS[0].drawing_number == "S101"
    assert H4_SHEETS[0].revision == "F"
    assert {
        fact.observation_id
        for fact in H4_FACTS_BY_SHEET[H4_SHEETS[0].label]
    } >= {"S101-P4-B14-SECTION", "S101-P4-B14-STRINGER"}


# ======================================================================================
# 11. The written artifact
# ======================================================================================
def test_report_artifact_contains_the_real_evidence(written):
    files, payload = written
    assert payload["schema"] == STAIR_RECONCILIATION_SCHEMA
    assert payload["version"] == STAIR_RECONCILIATION_VERSION
    assert len(payload["observations"]) == 40
    assert len(payload["identity_assessments"]) == 3
    assert len(payload["geometry_comparisons"]) == 3
    assert len(payload["unresolved_facts"]) == 5
    assert payload["locations"]["ST2"]["grid_numbers"] == [1, 2]
    assert payload["locations"]["B14"]["grid_numbers"] == [5, 6]
    assert payload["section_reconciliation"]["outcome"] == \
        OUTCOME_B_DIFFERENT_PHYSICAL_STAIRS
    assert payload["section_reconciliation"]["preserved_values"] == \
        ["250PFC", "150UB18"]
    assert payload["geometry"]["member_b14"]["section"] == "150UB18"
    assert len(payload["artifacts"]) == 40
    assert len(files) == 41
    assert files["report"].name == \
        "stair_identity_reconciliation_report.json"
    for observation_id, name in payload["artifacts"].items():
        path = files[observation_id]
        assert path.name == name
        assert path.stat().st_size > 0
    for document in payload["source_documents"]:
        registered = DEFAULT_SOURCE_REGISTRY.by_id(document["source_id"])
        assert registered is not None
        assert document["document_sha256"] == registered.content_sha256


def test_report_artifact_never_claims_human_confirmation_or_authority(written):
    _, payload = written
    assert payload["human_confirmation"]["obtained"] is False
    assert payload["fabrication_authority"] is False
    for observation in payload["observations"]:
        assert observation["reviewer_confirmation"] is None
        assert observation["authority"]["fabrication_authority"] is False
        if observation["discipline"] == DISCIPLINE_STRUCTURAL:
            assert observation["review_status"] == REVIEW_AI_AWAITING_REVIEW
        else:
            assert observation["review_status"] == REVIEW_NOT_REQUIRED
    for assessment in payload["identity_assessments"]:
        assert assessment["human_confirmed"] is False
        assert assessment["fabrication_authority"] is False
