"""M1.56H3 — REAL ARCHITECTURAL EXTRACTION AND CROSS-DISCIPLINE COORDINATION.

The tests use the actual A1 and A3 Sarsfield PDFs and the existing A006 structural
capture/register artifacts.  No production database, migration or drawing is touched.

The architectural observations are exact text-layer evidence (mechanically verified, not
AI and not human-confirmed).  The structural readings are AI CAPTURE_READING values awaiting
review.  Every cross-discipline comparison is coordination-only and blocked.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://arch-coordination.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "arch-coordination-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.a006_source_registry import (  # noqa: E402
    A1_ARCHITECTURAL_SOURCE_ID,
    A3_ARCHITECTURAL_SOURCE_ID,
    DEFAULT_SOURCE_REGISTRY,
    STRUCTURAL_DESIGN_SOURCE_ID,
)
from app.cad_engine.architectural_coordination import (  # noqa: E402
    A1_DOCUMENT_SHA256,
    A1_PAGE_COUNT,
    A1_SOURCE_ID,
    A3_DOCUMENT_SHA256,
    A3_PAGE_COUNT,
    A3_SOURCE_ID,
    ARCHITECTURAL_COORDINATION_SCHEMA,
    CROSS_STATUS_AGREES_PENDING_REVIEW,
    CROSS_STATUS_SECTION_PRESENT_WITH_CAPTURE_CONFLICT,
    CROSS_STATUS_CONFLICT,
    CROSS_STATUS_NO_COUNTERPART,
    CROSS_STATUS_UNRESOLVED,
    STRUCTURAL_SECTION_CAPTURE_CONFLICT_WITH_CORRECTION,
    STRUCTURAL_SECTION_CONSISTENT,
    ArchitecturalFact,
    CrossDisciplineComparison,
    SHEETS,
    StructuralReading,
    StructuralSectionEvidence,
    admit_architectural_observations,
    build_architectural_coordination_report,
    build_architectural_observations,
    build_cross_discipline_comparisons,
    load_structural_corrections,
    load_structural_readings,
    structural_section_evidence,
    verify_architectural_observations,
    write_architectural_coordination_report,
)
from app.cad_engine.component_evidence import (  # noqa: E402
    AUTHORITY_COORDINATION_ONLY,
    AUTHORITY_GRANTED,
    AUTHORITY_POLICY_REVIEW_REQUIRED,
    AUTHORITY_REFUSED,
    CLASS_EXPLICITLY_SUPPORTED,
    CLASS_SUPPORTED_WITH_SCOPE_LIMITATION,
    EXTRACTION_TEXT_LAYER,
    EXTRACTION_VISION_MODEL,
    FIELD_FAMILY_MEMBER_SECTION,
    GATE_D_FABRICATION_REFUSED,
    INTENDED_USE_STRUCTURAL_FABRICATION,
    OBSERVATION_KIND_VISUAL,
    PAGE_OBSERVATION_REFUSED_CROP_IMAGE_HASH_MISMATCH,
    PAGE_OBSERVATION_REFUSED_RECORD_CHANGED,
    PAGE_VERIFICATION_AWAITING_REVIEW,
    PAGE_VERIFICATION_REFUSED,
    REVIEW_AI_AWAITING_REVIEW,
    REVIEW_HUMAN_CONFIRMED,
    VALUE_LENGTH_MM,
    TypedObservationValue,
    admit_page_observation,
    assess_fabrication_ready,
    assess_observation_authority,
    d32_evidence,
    field_authority_policy,
    require_operational_page_observation,
    validate_page_observation,
    verify_page_observation,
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
        A1_SOURCE_ID: _registered_bytes(_A1_NAME, A1_SOURCE_ID),
        A3_SOURCE_ID: _registered_bytes(_A3_NAME, A3_SOURCE_ID),
        STRUCTURAL_DESIGN_SOURCE_ID: _registered_bytes(
            _STRUCTURAL_NAME, STRUCTURAL_DESIGN_SOURCE_ID),
    }


@pytest.fixture(scope="module")
def report(sources):
    return build_architectural_coordination_report(
        {A1_SOURCE_ID: sources[A1_SOURCE_ID],
         A3_SOURCE_ID: sources[A3_SOURCE_ID]})


def _page_text(data: bytes, page: int) -> str:
    from pypdf import PdfReader
    return " ".join((PdfReader(__import__("io").BytesIO(data)).pages[page - 1]
                     .extract_text() or "").split())


def _by_id(observations, observation_id):
    return next(o for o in observations if o.observation_id == observation_id)


def _verification_by_id(report, observation_id):
    return next(
        v for o, v in zip(report.observations, report.verifications)
        if o.observation_id == observation_id)


def _comparison_by_id(report, observation_id):
    return next(
        c for c in report.comparisons
        if c.architectural_observation_id == observation_id)


# ======================================================================================
# 1. Real source identity and actual sheet identities
# ======================================================================================
def test_registered_architectural_sources_match_the_actual_pdfs(sources):
    a1 = DEFAULT_SOURCE_REGISTRY.by_id(A1_SOURCE_ID)
    a3 = DEFAULT_SOURCE_REGISTRY.by_id(A3_SOURCE_ID)
    assert source_document_sha256_of_bytes(sources[A1_SOURCE_ID]) == a1.content_sha256
    assert source_document_sha256_of_bytes(sources[A3_SOURCE_ID]) == a3.content_sha256
    assert (a1.page_count, a3.page_count) == (A1_PAGE_COUNT, A3_PAGE_COUNT) == (25, 58)
    assert a1.content_sha256 == A1_DOCUMENT_SHA256
    assert a3.content_sha256 == A3_DOCUMENT_SHA256


def test_actual_sheet_identities_and_revisions_are_used(sources):
    sheets = {sheet.label: sheet for sheet in SHEETS}
    assert (sheets["a1_p8_ac_02_03"].drawing_number,
            sheets["a1_p8_ac_02_03"].revision,
            sheets["a1_p8_ac_02_03"].page_number) == ("AC-02.03", "C", 8)
    assert (sheets["a1_p10_ac_03_01"].drawing_number,
            sheets["a1_p10_ac_03_01"].revision,
            sheets["a1_p10_ac_03_01"].page_number) == ("AC-03.01", "B", 10)
    assert (sheets["a3_p8_c_07_04"].drawing_number,
            sheets["a3_p8_c_07_04"].revision,
            sheets["a3_p8_c_07_04"].page_number) == ("C-07.04", "B", 8)
    assert (sheets["a3_p57_c_07_74"].drawing_number,
            sheets["a3_p57_c_07_74"].revision,
            sheets["a3_p57_c_07_74"].page_number) == ("C-07.74", "B", 57)
    # The brief's leads omit the A prefix for A1; the printed title block is AC-.
    a1_p8 = _page_text(sources[A1_SOURCE_ID], 8)
    a1_p10 = _page_text(sources[A1_SOURCE_ID], 10)
    assert "Sheet : AC-02.03" in a1_p8
    assert "Sheet : AC-03.01" in a1_p10
    assert "Sheet : C-02.03" not in a1_p8
    assert "Sheet : C-03.01" not in a1_p10


# ======================================================================================
# 2. Real architectural observations verify
# ======================================================================================
def test_all_real_architectural_observations_verify(report):
    assert len(report.observations) == 17
    assert len(report.verifications) == 17
    for observation, verification in zip(report.observations, report.verifications):
        assert verification.status == "VERIFIED"
        assert verification.operational_verified is True
        assert verification.document_hash_matches is True
        assert verification.page_image_hash_matches is True
        assert verification.crop_image_hash_matches is True
        assert observation.discipline == "ARCHITECTURAL"
        assert observation.extraction_method == EXTRACTION_TEXT_LAYER
        assert observation.review_status == "NOT_REQUIRED"
        assert observation.source.role == "DESIGN_ARCHITECTURAL"
        assert observation.source.document_sha256 in (
            A1_DOCUMENT_SHA256, A3_DOCUMENT_SHA256)


def test_actual_architectural_facts_are_extracted(report):
    by_id = {o.observation_id: o for o in report.observations}
    expected = {
        "A1-P8-FFL-20.200": 20.200,
        "A1-P8-FFL-20.560": 20.560,
        "A1-P8-OPENING-5340": 5340,
        "A1-P10-FFL-ENTRY-20.560": 20.560,
        "A3-P8-FFL-25.900": 25.900,
        "A3-P57-SPACING": 100,
        "A3-P57-GOING": 280,
    }
    for observation_id, value in expected.items():
        assert by_id[observation_id].observed_value.value == value
    assert by_id["A1-P8-SE1"].observed_value.value == "SE1 - STEEL POST"
    assert by_id["A1-P8-W08"].observed_value.value == (
        "W08 - CONCRETE BLOCK WALL - CLAD OVER")
    assert by_id["A1-P10-B01"].observed_value.value == (
        "B01 - STEEL FLAT BAR BALUSTRADE")
    assert by_id["A1-P10-W14"].observed_value.value == "W14 - PANEL CLADDING"
    assert by_id["A3-P8-250UB31"].observed_value.value == "250UB31"
    assert by_id["A3-P8-250PFC-LINTEL"].observed_value.value == "250PFC"
    assert by_id["A3-P57-250PFC-STRINGERS"].observed_value.value == "250PFC"
    assert "60mm x 6mm" in by_id["A3-P57-HANDRAIL"].observed_value.value
    assert by_id["A3-P8-WEATHERBOARD"].observed_value.value == "190x18.5mm"


def test_opening_observation_preserves_its_scope_limitation(report):
    observation = _by_id(report.observations, "A1-P8-OPENING-5340")
    assert observation.evidence_classification == CLASS_SUPPORTED_WITH_SCOPE_LIMITATION
    assert observation.scope_limitation
    assert "5,340 opening" == observation.text_observation


# ======================================================================================
# 3. Wrong source, drawing, revision, page, crop and fingerprint
# ======================================================================================
def test_wrong_drawing_number_is_refused(report, sources):
    observation = _by_id(report.observations, "A1-P8-FFL-20.200")
    field_source = dataclasses.replace(
        observation.source.field_source, drawing_number="C-02.03")
    changed = dataclasses.replace(
        observation,
        admission=None,
        source=dataclasses.replace(observation.source, field_source=field_source),
    )
    changed = admit_page_observation(changed)
    # H1's substring check would pass; H3's exact-token check must refuse.
    with pytest.raises(ValueError) as error:
        verify_architectural_observations(
            (changed,), {A1_SOURCE_ID: sources[A1_SOURCE_ID]})
    assert "DRAWING_NUMBER_NOT_ON_PAGE" in str(error.value)


def test_wrong_revision_is_refused(report, sources):
    observation = _by_id(report.observations, "A1-P8-FFL-20.200")
    field_source = dataclasses.replace(
        observation.source.field_source, revision="Z")
    # The admission gate refuses a revision that is not established by the recorded
    # revision text, before any page/crop verification is attempted.
    with pytest.raises(ValueError):
        admit_page_observation(dataclasses.replace(
            observation,
            admission=None,
            source=dataclasses.replace(
                observation.source, field_source=field_source),
        ))


def test_wrong_page_is_refused(report, sources):
    observation = _by_id(report.observations, "A1-P8-FFL-20.200")
    field_source = dataclasses.replace(
        observation.source.field_source, page_number=9)
    changed = admit_page_observation(dataclasses.replace(
        observation,
        admission=None,
        source=dataclasses.replace(observation.source, field_source=field_source),
    ))
    with pytest.raises(ValueError):
        verify_architectural_observations(
            (changed,), {A1_SOURCE_ID: sources[A1_SOURCE_ID]})


def test_wrong_source_bytes_are_refused(report, sources):
    observation = _by_id(report.observations, "A1-P8-FFL-20.200")
    with pytest.raises(ValueError):
        verify_architectural_observations(
            (observation,), {A1_SOURCE_ID: sources[A3_SOURCE_ID]})


def test_modified_source_pdf_is_refused(report, sources):
    observation = _by_id(report.observations, "A1-P8-FFL-20.200")
    with pytest.raises(ValueError):
        verify_architectural_observations(
            (observation,), {A1_SOURCE_ID: sources[A1_SOURCE_ID][:-100]})


def test_incorrect_crop_hash_is_refused(report, sources):
    observation = _by_id(report.observations, "A1-P8-FFL-20.200")
    changed = admit_page_observation(dataclasses.replace(
        observation,
        admission=None,
        crop_image=dataclasses.replace(observation.crop_image, sha256="0" * 64),
    ))
    result = verify_page_observation(changed, sources[A1_SOURCE_ID])
    assert result.status == PAGE_VERIFICATION_REFUSED
    assert PAGE_OBSERVATION_REFUSED_CROP_IMAGE_HASH_MISMATCH in " ".join(result.reasons)


def test_changed_observation_fingerprint_is_refused(report):
    observation = _by_id(report.observations, "A1-P8-FFL-20.200")
    changed = dataclasses.replace(
        observation,
        observed_value=TypedObservationValue(VALUE_LENGTH_MM, 999, "mm"))
    gate = validate_page_observation(changed)
    assert gate.allowed is False
    assert PAGE_OBSERVATION_REFUSED_RECORD_CHANGED in " ".join(gate.reasons)


# ======================================================================================
# 4. AI pending versus human confirmation
# ======================================================================================
def test_ai_pending_observation_cannot_become_human_confirmed(report, sources):
    observation = _by_id(report.observations, "A1-P8-FFL-20.200")
    ai = admit_page_observation(dataclasses.replace(
        observation,
        admission=None,
        observation_kind=OBSERVATION_KIND_VISUAL,
        extraction_method=EXTRACTION_VISION_MODEL,
        extraction_version="test-vision-1",
        review_status=REVIEW_AI_AWAITING_REVIEW,
        text_observation=None,
        visual_observation="A vision reading of the lower-level FFL label.",
        evidence_classification=CLASS_EXPLICITLY_SUPPORTED,
    ))
    result = verify_page_observation(ai, sources[A1_SOURCE_ID])
    assert result.status == PAGE_VERIFICATION_AWAITING_REVIEW
    assert result.operational_verified is False
    assert result.reviewer_confirmation_valid is False
    with pytest.raises(Exception):
        require_operational_page_observation(ai, sources[A1_SOURCE_ID])


def test_structural_evidence_is_ai_pending(report):
    assert all(
        evidence.review_status == REVIEW_AI_AWAITING_REVIEW
        and evidence.fabrication_authority is False
        for evidence in report.structural_sections.values())
    assert report.structural_artifact_project_id == "proj-a006-design-m2"


# ======================================================================================
# 5. Real cross-discipline comparisons and conflicts
# ======================================================================================
def test_real_cross_discipline_comparisons_are_blocked_and_coordination_only(report):
    assert len(report.comparisons) == 17
    assert all(comparison.blocked is True for comparison in report.comparisons)
    assert all(comparison.fabrication_authority is False
               for comparison in report.comparisons)
    assert all(comparison.status in (
        CROSS_STATUS_AGREES_PENDING_REVIEW,
        CROSS_STATUS_SECTION_PRESENT_WITH_CAPTURE_CONFLICT,
        CROSS_STATUS_CONFLICT,
        CROSS_STATUS_UNRESOLVED,
        CROSS_STATUS_NO_COUNTERPART,
    ) for comparison in report.comparisons)


def test_real_250ub31_agreement_is_pending_structural_review(report):
    comparison = _comparison_by_id(report, "A3-P8-250UB31")
    assert comparison.status == CROSS_STATUS_AGREES_PENDING_REVIEW
    assert comparison.blocked is True
    assert comparison.fabrication_authority is False
    assert comparison.structural_value == "250UB31"


def test_real_250pfc_capture_conflict_is_preserved(report):
    for observation_id in ("A3-P8-250PFC-LINTEL", "A3-P57-250PFC-STRINGERS"):
        comparison = _comparison_by_id(report, observation_id)
        assert comparison.status == CROSS_STATUS_SECTION_PRESENT_WITH_CAPTURE_CONFLICT
        assert comparison.blocked is True
        assert comparison.fabrication_authority is False
        reasons = " ".join(comparison.reasons)
        assert "200PFC" in reasons
        assert "CAPTURE_ERROR" in reasons or "correction" in reasons.lower()
        # Both raw structural readings and the recorded correction are preserved.
        assert comparison.structural_evidence["readings"]
        assert comparison.structural_evidence["corrections"]


def test_real_ffl_25_900_has_no_numeric_structural_level(report):
    comparison = _comparison_by_id(report, "A3-P8-FFL-25.900")
    assert comparison.status == CROSS_STATUS_UNRESOLVED
    assert comparison.blocked is True
    assert comparison.structural_value is None
    assert "UPPER LEVEL FLOOR" in " ".join(comparison.reasons)


def test_real_architectural_fields_without_structural_counterpart_are_blocked(report):
    for observation_id in (
            "A1-P8-OPENING-5340", "A1-P8-SE1", "A1-P10-OPENING-ALIGNMENT",
            "A3-P57-SPACING", "A3-P57-GOING"):
        comparison = _comparison_by_id(report, observation_id)
        assert comparison.status == CROSS_STATUS_NO_COUNTERPART
        assert comparison.blocked is True
        assert comparison.fabrication_authority is False


def test_structural_and_architectural_disagreement_is_preserved(report):
    observations = report.observations
    verifications = report.verifications
    mutated = StructuralSectionEvidence(
        section="250UB30",
        marks=("B5",),
        readings=(StructuralReading(
            mark="B5", section="250UB30", drawing_number="S101",
            revision="F", page_number=4,
            citation="38958_60 Sarsfield Structural drawings.pdf S101 page 4 rev F"),),
        corrections=(),
        status=STRUCTURAL_SECTION_CONSISTENT,
    )
    sections = dict(report.structural_sections)
    sections["250UB31"] = mutated
    comparisons = build_cross_discipline_comparisons(
        observations, verifications, structural_sections=sections)
    comparison = next(
        c for c in comparisons
        if c.architectural_observation_id == "A3-P8-250UB31")
    assert comparison.status == CROSS_STATUS_CONFLICT
    assert comparison.architectural_value == "250UB31"
    assert comparison.structural_value == "250UB30"
    assert comparison.blocked is True
    assert comparison.fabrication_authority is False
    assert "both" in " ".join(comparison.reasons).lower()


def test_real_structural_section_evidence_preserves_capture_conflict():
    readings = load_structural_readings()
    corrections = load_structural_corrections()
    ub = structural_section_evidence(
        "250UB31", readings=readings, corrections=corrections)
    pfc = structural_section_evidence(
        "250PFC", readings=readings, corrections=corrections)
    assert ub.status == STRUCTURAL_SECTION_CONSISTENT
    assert all(reading.confidence is not None for reading in ub.readings)
    assert pfc.status == STRUCTURAL_SECTION_CAPTURE_CONFLICT_WITH_CORRECTION
    assert any(reading.section == "200PFC" for reading in pfc.readings)
    assert any(correction.corrected_reading == "250PFC"
               for correction in pfc.corrections)


# ======================================================================================
# 6. Authority — field-family-specific, never fabrication by coordination
# ======================================================================================
def test_field_family_authority_is_not_structural_always_wins(report):
    ffl = _by_id(report.observations, "A1-P8-FFL-20.200")
    ffl_verification = _verification_by_id(report, ffl.observation_id)
    authority = assess_observation_authority(ffl, verification=ffl_verification)
    assert authority.status == AUTHORITY_GRANTED
    assert authority.fabrication_authority is False

    member = _by_id(report.observations, "A3-P8-250UB31")
    member_verification = _verification_by_id(report, member.observation_id)
    coordination = assess_observation_authority(
        member, verification=member_verification)
    assert coordination.status == AUTHORITY_COORDINATION_ONLY
    assert coordination.fabrication_authority is False

    refused = assess_observation_authority(
        member, verification=member_verification,
        intended_use=INTENDED_USE_STRUCTURAL_FABRICATION)
    assert refused.status == AUTHORITY_REFUSED
    assert refused.fabrication_authority is False


def test_unknown_field_family_authority_fails_closed(report):
    assert field_authority_policy("UNKNOWN_FAMILY") is None
    observation = _by_id(report.observations, "A1-P8-FFL-20.200")
    verification = _verification_by_id(report, observation.observation_id)
    authority = assess_observation_authority(
        observation, verification=verification, intended_use="UNKNOWN_USE")
    assert authority.status == AUTHORITY_POLICY_REVIEW_REQUIRED
    assert authority.policy_review_required is True
    assert authority.allowed is False


def test_cross_discipline_evidence_cannot_independently_authorise_fabrication(report):
    comparison = report.comparisons[0]
    with pytest.raises(ValueError):
        dataclasses.replace(comparison, fabrication_authority=True)


# ======================================================================================
# 7. Report artifact
# ======================================================================================
def test_report_artifact_is_written_without_human_confirmation(report, tmp_path):
    files = write_architectural_coordination_report(
        {A1_SOURCE_ID: _registered_bytes(_A1_NAME, A1_SOURCE_ID),
         A3_SOURCE_ID: _registered_bytes(_A3_NAME, A3_SOURCE_ID)},
        tmp_path)
    payload = json.loads(files["report"].read_text(encoding="utf-8"))
    assert payload["schema"] == ARCHITECTURAL_COORDINATION_SCHEMA
    assert payload["requested_project_id"] == "7801b2e5-8991-4283-90cf-731fda82c57d"
    assert payload["structural_artifact_project_id"] == "proj-a006-design-m2"
    assert len(payload["observations"]) == 17
    assert len(payload["comparisons"]) == 17
    assert payload["blocked_comparisons"] == [
        comparison.comparison_id for comparison in report.comparisons]
    assert all(observation["authority"]["fabrication_authority"] is False
               for observation in payload["observations"])
    assert "HUMAN_CONFIRMED" not in json.dumps(payload)
    assert "human_confirmation" not in json.dumps(payload)
    for sheet in SHEETS:
        path = files[sheet.label]
        assert path.exists()
        assert hashlib.sha256(path.read_bytes()).hexdigest()
    assert files["report"].exists()


# ======================================================================================
# 8. Existing H1/H2/M1.56G protections
# ======================================================================================
def test_existing_h1_h2_and_m156g_protections_remain(sources):
    from scripts.detail32_review import build_detail32_review_pack

    structural = sources[STRUCTURAL_DESIGN_SOURCE_ID]
    assert assess_fabrication_ready(d32_evidence()).status == GATE_D_FABRICATION_REFUSED
    pack = build_detail32_review_pack(structural)
    assert pack.status == "AWAITING_REVIEW"
    assert pack.human_confirmation is None
