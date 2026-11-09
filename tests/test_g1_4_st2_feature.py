"""G1.4 — ST2 external stair feature reconstruction tests."""
from __future__ import annotations

import dataclasses
import inspect

import pytest

from app.cad_engine.feature_reconstruction import (
    FEATURE_STATUS_PARTIAL,
    DerivationInput,
    FeatureDerivation,
    FeatureField,
    FeatureReconstructionRefused,
    FeatureSpec,
    assess_reconstruction_completeness,
    validate_feature_reconstruction,
)
from app.cad_engine.field_evidence_status import (
    DERIVED,
    ENGINEERING_APPROVAL_REQUIRED,
    FACT,
    NOT_ESTABLISHED,
    UNRESOLVED,
)
from app.cad_engine.geometry_evidence import derived_field
from app.cad_engine.sarsfield_feature_interpretations import (
    ST2_CANONICAL_GEOMETRY,
    ST2_SECTION_EE_SPEC,
    ST2_SPEC,
    ST2FeatureReconstructor,
    default_sarsfield_design_sources,
)
from app.cad_engine.stair_identity_reconciliation import EXTERNAL_ST2_GEOMETRY

A1_SHA = "f932c9681af5247aab9ce710bbb7e5b5717c871662f808fb7ede4a19d14ef1e0"
A3_SHA = "ddc5619860165dbff77e6738f08813fe05b834a6eb498cb93ccb99a29e01d1e1"
STRUCT_SHA = "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7"


@pytest.fixture(scope="module")
def st2():
    return ST2FeatureReconstructor().reconstruct(
        admitted_sources=default_sarsfield_design_sources())


def test_st2_identity_and_detail_link(st2):
    identity = st2.field("design_identity")
    detail = st2.field("detail_reference")
    link = st2.field("st2_detail_74_link")
    assert identity.value == "ST2"
    assert identity.status == FACT
    assert identity.admitted is True
    assert detail.value == "C-07.74 detail 74"
    assert detail.status == FACT
    assert link.status == FACT
    assert "74" in link.value and "C-07.74" in link.value
    assert any(source.page_number == 21 and source.revision == "B"
               for source in link.all_sources)


def test_st2_exact_provenance(st2):
    identity = st2.field("design_identity")
    assert identity.source.source_id == "a006-design-architectural-a1-160318"
    assert identity.source.drawing_number == "C-04.06"
    assert identity.source.page_number == 21
    assert identity.source.revision == "B"
    assert identity.source.document_sha256 == A1_SHA

    detail = st2.field("detail_reference")
    assert detail.source.source_id == "a006-design-architectural-a3-160318"
    assert detail.source.drawing_number == "C-07.74"
    assert detail.source.page_number == 57
    assert detail.source.revision == "B"
    assert detail.source.document_sha256 == A3_SHA

    b6 = st2.field("b6_association")
    b6_sources = {source.source_id for source in b6.all_sources}
    assert "a006-design-structural-38958" in b6_sources
    assert all(source.document_sha256 == STRUCT_SHA
               for source in b6.all_sources)


def test_st2_section_and_per_flight_quantity(st2):
    section = st2.field("section")
    each_side = st2.field("stringers_each_side")
    per_flight = st2.field("stringers_per_drawn_flight")
    project = st2.field("stringer_project_quantity")
    assert section.value == "250PFC"
    assert section.status == FACT
    assert each_side.value == 2
    assert per_flight.value == 2
    assert per_flight.status == FACT
    assert project.status == UNRESOLVED
    assert project.value is None
    assert project.annotations["per_drawn_flight"] == 2


def test_st2_printed_geometry(st2):
    expected = {
        "riser_count": 15,
        "riser_height_mm": 181,
        "tread_count": 14,
        "tread_depth_mm": 305,
        "going_mm": 280,
        "nosing_mm": 25,
    }
    for name, value in expected.items():
        field = st2.field(name)
        assert field.value == value
        assert field.status == FACT
        assert field.source.drawing_number == "C-07.74"
        assert field.source.page_number == 57
        assert field.source.revision == "B"


def test_st2_derived_geometry(st2):
    assert st2.field("total_rise_mm").value == 2715.0
    assert st2.field("total_rise_mm").status == DERIVED
    assert "15 x 181 = 2,715 mm" == st2.field("total_rise_mm").geometry.calculation
    assert st2.field("horizontal_run_mm").value == 3920.0
    assert st2.field("horizontal_run_mm").status == DERIVED
    assert "14 x 280 = 3,920 mm" == (
        st2.field("horizontal_run_mm").geometry.calculation)
    assert st2.field("stair_slope_geometry_mm").value == 4768.4
    assert st2.field("stair_slope_geometry_mm").status == DERIVED
    assert st2.field("stair_pitch_deg").value == 34.71
    assert st2.field("stair_pitch_deg").status == DERIVED


def test_st2_slope_is_not_cut_length(st2):
    cut = st2.field("stringer_cut_length")
    slope = st2.field("stair_slope_geometry_mm")
    assert cut.status == NOT_ESTABLISHED
    assert cut.value is None
    assert cut.admitted is False
    assert cut.annotations["fabrication_dimension"] is True
    assert cut.annotations["slope_geometry_used_as_cut_length"] is False
    assert slope.annotations["geometry_role"] == "STAIR_SLOPE_GEOMETRY_ONLY"
    assert slope.annotations["fabrication_cut_length"] is False
    derivation = next(
        item for item in st2.derivations
        if item.derivation_id == "ST2-D3-slope-geometry")
    assert derivation.field == "stair_slope_geometry_mm"
    assert derivation.role == "SLOPE_GEOMETRY_ONLY"
    assert derivation.fabrication_use == "PROHIBITED"
    values = {
        field.field: field.value for field in st2.fields
        if field.value is not None}
    assert values["stair_slope_geometry_mm"] == 4768.4
    assert st2.field("stringer_cut_length").value is None


def test_st2_csv_never_has_cut_length_from_slope(st2):
    rows = st2.csv_rows()
    cut = next(row for row in rows if row["field"] == "stringer_cut_length")
    assert cut["value"] is None
    for row in rows:
        if row["field"] != "stair_slope_geometry_mm":
            assert row["value"] != 4768.4


def test_st2_slope_injection_is_refused(st2):
    source = st2.field("stair_slope_geometry_mm").source
    bad_field = FeatureField(
        geometry=derived_field(
            "EXTERNAL_STAIR_ASSEMBLY", "ST2", "stringer_cut_length",
            4768.4, source=source,
            calculation="sqrt(2,715^2 + 3,920^2) = 4,768.4 mm",
            unit="mm"),
        calculation_inputs=(2715.0, 3920.0, 4768.4),
        annotations={"fabrication_dimension": True})
    bad_derivation = FeatureDerivation(
        derivation_id="BAD-SLOPE-AS-CUT",
        field="stringer_cut_length",
        formula="sqrt(2,715^2 + 3,920^2) = 4,768.4 mm",
        inputs=(
            DerivationInput("total_rise_mm", 2715.0, "mm"),
            DerivationInput("horizontal_run_mm", 3920.0, "mm")),
        result=4768.4, unit="mm", role="SLOPE_GEOMETRY_ONLY",
        status=DERIVED, sources=(source,), fabrication_use="PROHIBITED")
    fields = tuple(
        bad_field if field.field == "stringer_cut_length" else field
        for field in st2.fields)
    completeness = assess_reconstruction_completeness(fields, ST2_SPEC)
    bad = dataclasses.replace(
        st2, fields=fields, derivations=st2.derivations + (bad_derivation,),
        completeness=completeness)
    with pytest.raises(FeatureReconstructionRefused) as exc:
        validate_feature_reconstruction(bad, ST2_SPEC)
    assert exc.value.code == (
        "SLOPE_GEOMETRY_IS_NOT_A_FABRICATION_DIMENSION")


def test_st2_level_discrepancies(st2):
    assert st2.field("lower_level_mm").value == 20200.0
    assert st2.field("main_ffl_mm").value == 22900.0
    assert st2.field("deck_level_mm").value == 22880.0
    assert st2.field("ffl_to_lower_level_mm").value == 2700.0
    assert st2.field("deck_to_lower_level_mm").value == 2680.0
    assert st2.field("rise_ffl_discrepancy_mm").value == 15.0
    assert st2.field("rise_deck_discrepancy_mm").value == 35.0
    assert st2.field("rise_ffl_discrepancy_mm").conflicts
    assert st2.field("rise_deck_discrepancy_mm").conflicts
    assert st2.field("level_discrepancy_resolution").status == (
        ENGINEERING_APPROVAL_REQUIRED)
    assert st2.field("stair_top_interface").status == NOT_ESTABLISHED


def test_st2_section_ee_ambiguity(st2):
    ambiguity = st2.field("section_ee_st2_instance_ambiguity")
    assert ambiguity.status == UNRESOLVED
    assert ambiguity.admitted is False
    assert any(source.page_number == 20 and source.drawing_number == "C-04.05"
               for source in ambiguity.all_sources)
    assert "second ST2 instance" in str(ambiguity.value)
    assert st2.field("st2_instance_count").status == UNRESOLVED


def test_st2_unresolved_structural_items(st2):
    assert st2.field("stringer_cut_length").status == NOT_ESTABLISHED
    assert st2.field("stringer_end_conditions").status == NOT_ESTABLISHED
    assert st2.field("structural_connections").status == (
        ENGINEERING_APPROVAL_REQUIRED)
    assert st2.field("engineer_structural_detail").status == (
        ENGINEERING_APPROVAL_REQUIRED)
    assert st2.field("grade").status == NOT_ESTABLISHED
    assert st2.field("fabrication_orientation").status == NOT_ESTABLISHED
    assert st2.field("fabrication_assembly").status == NOT_ESTABLISHED
    standard = st2.field("material_standard")
    assert standard.value == "NZS 3404"
    assert standard.status == FACT
    assert standard.annotations["is_material_grade"] is False


def test_st2_b6_not_associated(st2):
    b6 = st2.field("b6_association")
    assert b6.status == NOT_ESTABLISHED
    assert b6.value is None
    assert b6.annotations["b6_mark"] == "B6"
    assert b6.annotations["b6_section"] == "250PFC"
    assert b6.annotations["linked"] is False
    assert b6.annotations["section_match_only"] is True
    assert st2.field("section").value == "250PFC"
    assert not any(
        field.field in ("b6_mark", "b6_member", "b6_link")
        for field in st2.fields)


def test_st2_no_unsupported_promotion(st2):
    for field in st2.fields:
        if field.admitted:
            assert field.status in (FACT, DERIVED)
            assert field.source is not None
        else:
            assert field.status not in (FACT, DERIVED)
    assert st2.field("stringer_cut_length").admitted is False
    assert st2.field("b6_association").admitted is False
    assert st2.field("section_ee_st2_instance_ambiguity").admitted is False


def test_st2_approval_levels_are_false(st2):
    assert st2.approval_record_validation.record_validated is False
    assert st2.verification_evidence_validation.verification_evidence_validated is False
    assert st2.trusted_attestation_verification.trusted_attestation_verified is False
    permission = st2.fabrication_permission
    assert permission.fabrication_permission_granted is False
    assert permission.cad_permitted is False
    assert permission.fabrication_package_permitted is False
    assert permission.context == "PRODUCTION"
    assert st2.completeness.reconstruction_complete is False
    assert st2.overall_status == FEATURE_STATUS_PARTIAL


def test_st2_reconstructor_accepts_no_trust_inputs():
    signature = inspect.signature(ST2FeatureReconstructor.reconstruct)
    assert set(signature.parameters) == {"self", "evidence", "admitted_sources"}
    for name in ("trust_verifier", "attestation", "approval", "authenticity"):
        assert name not in signature.parameters


def test_st2_variant_is_registered_without_asserting_second_instance():
    base = ST2FeatureReconstructor().reconstruct(
        admitted_sources=default_sarsfield_design_sources())
    variant = ST2FeatureReconstructor(spec=ST2_SECTION_EE_SPEC).reconstruct(
        admitted_sources=default_sarsfield_design_sources())
    assert base.variant == "BASE"
    assert variant.variant == "SECTION_EE_INSTANCE"
    assert variant.field("section_ee_st2_instance_ambiguity").status == UNRESOLVED
    assert variant.fabrication_permission.fabrication_permission_granted is False


def test_st2_determinism():
    first = ST2FeatureReconstructor().reconstruct(
        admitted_sources=default_sarsfield_design_sources())
    second = ST2FeatureReconstructor().reconstruct(
        admitted_sources=default_sarsfield_design_sources())
    assert first.feature_id == second.feature_id
    assert first.as_mapping() == second.as_mapping()


def test_st2_cross_checks_existing_stair_geometry():
    assert ST2_CANONICAL_GEOMETRY["risers"] == EXTERNAL_ST2_GEOMETRY.risers
    assert ST2_CANONICAL_GEOMETRY["riser_mm"] == EXTERNAL_ST2_GEOMETRY.riser_mm
    assert ST2_CANONICAL_GEOMETRY["treads"] == EXTERNAL_ST2_GEOMETRY.treads
    assert ST2_CANONICAL_GEOMETRY["tread_mm"] == EXTERNAL_ST2_GEOMETRY.tread_mm
    assert ST2_CANONICAL_GEOMETRY["going_mm"] == EXTERNAL_ST2_GEOMETRY.going_mm
    assert ST2_CANONICAL_GEOMETRY["nosing_mm"] == EXTERNAL_ST2_GEOMETRY.nosing_mm
    assert ST2_CANONICAL_GEOMETRY["stringer_section"] == (
        EXTERNAL_ST2_GEOMETRY.stringer_section)
    assert ST2_CANONICAL_GEOMETRY["width_mm"] == EXTERNAL_ST2_GEOMETRY.width_mm


def test_st2_sources_are_only_the_three_design_documents(st2):
    source_ids = {source.source_id for source in st2.sources}
    assert source_ids == {
        "a006-design-structural-38958",
        "a006-design-architectural-a1-160318",
        "a006-design-architectural-a3-160318",
    }
    assert st2.trusted_attestation_verification.synthetic_test_only is False
    assert "TEST-APPROVAL" not in repr(st2.as_mapping())
