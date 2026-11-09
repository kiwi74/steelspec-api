"""M64 — WELDED SHS-TO-PFC TEE.

SOURCE EVIDENCE
===============
The real Sarsfield GA capture names two "SHS to PFC" connections (marks 023/041 and
043). The capture supplies no weld size, side, run, placement or section identities;
those remain explicit reviewed inputs. These tests use synthetic reviewed decisions
only and never create a Sarsfield decision.

WHAT THIS PROVES
================
The new topology builds actual SHS and PFC section solids and one reviewed fillet
weld, validates the weld against the placed members, generates a drawing from the
actual geometry, and verifies the drawing's text and projected vector points.
Missing/contradictory/incompatible inputs are refused; no END_PLATE fallback exists.
"""
from __future__ import annotations

import dataclasses

import pytest

from app.cad_engine.assembly import PlacedMember
from app.cad_engine.automation_pipeline import PIPELINE_STAGE_CONNECTION_TYPE
from app.cad_engine.connection_review_package import (
    ConnectionReviewSupplement,
    ai_connection_to_extraction,
    create_review_package,
)
from app.cad_engine.drawing_dispatch import OUTPUT_STATUS_GENERATED
from app.cad_engine.errors import GeometryValidationError
from app.cad_engine.exception_resolution import (
    ANSWER_WELDED_JOINT_VALUE,
    _validate_payload,
)
from app.cad_engine.interface import generate_geometry
from app.cad_engine.placement import MemberPlacement, place_member_geometry
from app.cad_engine.project_connection_review import (
    ConnectionCandidate,
    ProjectConnectionReviewCollection,
)
from app.cad_engine.project_extraction_intake import (
    INTAKE_SCOPE_STATEMENT,
    ProjectExtractionIntake,
)
from app.cad_engine.project_workflow import (
    resolve_project_connection,
    start_project_workflow,
)
from app.cad_engine.exception_resolution import HumanResolution, TASK_PROVIDE_WELDED_JOINT
from app.cad_engine.production_welded_dispatch import dispatch_supported_welded_connection
from app.cad_engine.drawing_output_verification import VERIFICATION_STATUS_VERIFIED
from app.cad_engine.real_member_adapter import real_member_to_validated_member
from app.cad_engine.reviewed_connection_specification import (
    CONNECTION_TYPE_WELDED,
    REVIEW_STATUS_APPROVED,
    ReviewedConnectionSpecification,
)
from app.cad_engine.welded_shs_pfc import (
    JOINT_SHS_PFC_TEE,
    SIZE_BASIS_LEG,
    SIZE_BASIS_THROAT,
    WELD_TYPE_FILLET,
    WELDED_SHS_PFC_DECISION_VERIFIED,
    WELDED_SHS_PFC_GEOMETRY_VERSION,
    WeldedShsPfcSpecification,
    build_welded_shs_pfc_connection,
    dispatch_reviewed_welded_shs_pfc,
    welded_shs_pfc_specification_from_mapping,
)
from app.drawing_generator.welded_shs_pfc_drawing import (
    generate_welded_shs_pfc_drawing_pdf,
    verify_welded_shs_pfc_drawing,
)
from tests.test_real_member_adapter import FakeSectionMatcher

SHS_SECTION = {
    "name": "100x100x6SHS", "family": "SHS", "width": 100.0,
    "thickness": 6.0, "weight_per_metre": 17.0,
}
PFC_SECTION = {
    "name": "250PFC", "family": "PFC", "depth": 250.0, "flange_width": 90.0,
    "flange_thickness": 12.0, "web_thickness": 8.0, "weight_per_metre": 35.5,
}
MATCHER = FakeSectionMatcher({
    "100X100X6SHS": SHS_SECTION,
    "250PFC": PFC_SECTION,
    "310UB40": {
        "name": "310UB40", "family": "UB", "depth": 310.0, "flange_width": 165.0,
        "flange_thickness": 12.0, "web_thickness": 8.0, "weight_per_metre": 40.4,
    },
})

SHS_ROW = {
    "mark": "SHS-1", "section_name": "100x100x6SHS",
    "section_name_raw": "100x100x6SHS", "section_family": "SHS",
    "length_mm": 1000, "grade": "300PLUS", "quantity": 1,
    "review_status": "approved", "source_page": 1, "source_drawing_id": "SYNTH",
}
PFC_ROW = {
    "mark": "PFC-1", "section_name": "250PFC", "section_name_raw": "250PFC",
    "section_family": "PFC", "length_mm": 1000, "grade": "300PLUS", "quantity": 1,
    "review_status": "approved", "source_page": 1, "source_drawing_id": "SYNTH",
}
PROVENANCE = {
    name: "HUMAN_SUPPLEMENTED" for name in (
        "connection_type", "joint_type", "shs_member_mark", "pfc_member_mark",
        "weld_type", "weld_size", "size_basis", "fillet_angle",
        "weld_root_start", "weld_root_end",
        "shs_leg_direction", "pfc_leg_direction",
    )
}


def _placed(row, placement):
    validated = real_member_to_validated_member(row, MATCHER)
    geometry = generate_geometry(validated)
    return PlacedMember(
        mark=validated.mark, geometry=place_member_geometry(geometry, placement),
        placement=placement, validated_member=validated, quantity=1)


def _members():
    return _placed(SHS_ROW, MemberPlacement()), _placed(PFC_ROW, MemberPlacement(x=100.0))


def _mapping(**overrides):
    mapping = {
        "connection_type": "WELDED",
        "joint_type": JOINT_SHS_PFC_TEE,
        "shs_member_mark": "SHS-1",
        "pfc_member_mark": "PFC-1",
        "weld_type": WELD_TYPE_FILLET,
        "weld_size_mm": 6.0,
        "size_basis": SIZE_BASIS_LEG,
        "fillet_angle_deg": 45.0,
        "weld_root_start_mm": [100.0, 100.0, 0.0],
        "weld_root_end_mm": [100.0, 100.0, 1000.0],
        "shs_leg_direction": [-1.0, 0.0, 0.0],
        "pfc_leg_direction": [0.0, 1.0, 0.0],
        "provenance": dict(PROVENANCE),
    }
    mapping.update(overrides)
    return mapping


def _spec(**overrides):
    shs, pfc = _members()
    return build_welded_shs_pfc_connection(
        welded_shs_pfc_specification_from_mapping(
            _mapping(**overrides), review_status=REVIEW_STATUS_APPROVED),
        shs_member=shs, pfc_member=pfc,
    )


# ======================================================================================
# 1. Complete valid connection: actual sections, actual weld.
# ======================================================================================
def test_a_complete_shs_pfc_connection_builds_and_verifies():
    geometry = _spec()
    assert geometry.run_length_mm == 1000.0
    assert geometry.weld_leg_mm == 6.0
    assert geometry.weld_throat_mm == pytest.approx(6.0 / (2 ** 0.5))
    assert geometry.weld_volume_mm3 == pytest.approx(0.5 * 6.0 * 6.0 * 1000.0)
    assert geometry.shs_distance_mm == 0.0
    assert geometry.pfc_distance_mm == 0.0
    assert geometry.shs_member.geometry.section_family == "SHS"
    assert geometry.pfc_member.geometry.section_family == "PFC"
    assert geometry.weld_bbox_mm[4] <= 1e-6 and geometry.weld_bbox_mm[5] >= 1000.0 - 1e-6


def test_a_throat_basis_uses_the_reviewed_convention():
    geometry = _spec(size_basis=SIZE_BASIS_THROAT, weld_size_mm=5.0)
    assert geometry.weld_throat_mm == pytest.approx(5.0)
    assert geometry.weld_leg_mm == pytest.approx(5.0 * (2 ** 0.5))


# ======================================================================================
# 2. Drawing output and artifact verification.
# ======================================================================================
def test_the_drawing_is_generated_and_verified(tmp_path):
    geometry = _spec()
    path = generate_welded_shs_pfc_drawing_pdf(geometry, tmp_path / "shs-pfc.pdf")
    verification = verify_welded_shs_pfc_drawing(path, geometry)
    assert verification.verified is True, verification.failures
    assert any("weld vertices" in check for check in verification.checks)
    assert any("SHS outline" in check for check in verification.checks)
    assert path.read_bytes().startswith(b"%PDF-")


def test_a_drawing_that_does_not_match_the_geometry_fails(tmp_path):
    geometry = _spec()
    path = generate_welded_shs_pfc_drawing_pdf(geometry, tmp_path / "shs-pfc.pdf")
    other = _spec(weld_size_mm=8.0)
    verification = verify_welded_shs_pfc_drawing(path, other)
    assert verification.verified is False
    assert verification.failures


# ======================================================================================
# 3. Missing / contradictory / incompatible inputs are refused.
# ======================================================================================
@pytest.mark.parametrize("field", [
    "shs_member_mark", "pfc_member_mark", "weld_root_start_mm", "weld_root_end_mm",
    "shs_leg_direction", "pfc_leg_direction", "weld_size_mm", "size_basis",
])
def test_missing_reviewed_fields_are_refused(field):
    mapping = _mapping()
    del mapping[field]
    with pytest.raises(GeometryValidationError):
        welded_shs_pfc_specification_from_mapping(
            mapping, review_status=REVIEW_STATUS_APPROVED)


@pytest.mark.parametrize("field,value", [
    ("weld_root_start_mm", [100.0, 100.0]),
    ("shs_leg_direction", [-2.0, 0.0, 0.0]),
    ("shs_leg_direction", [-1.0, 1.0, 0.0]),
    ("pfc_leg_direction", [0.0, 0.0, 1.0]),
    ("weld_size_mm", 0.0),
    ("weld_size_mm", float("nan")),
    ("fillet_angle_deg", 60.0),
    ("size_basis", "MIDDLE"),
    ("joint_type", "T_JOINT_90"),
])
def test_invalid_reviewed_values_are_refused(field, value):
    # The mapping shape and the geometry validation are both part of the contract.
    with pytest.raises(GeometryValidationError):
        _spec(**{field: value})


def test_ai_extracted_provenance_is_refused():
    provenance = dict(PROVENANCE, weld_size="AI_EXTRACTED")
    with pytest.raises(GeometryValidationError, match="AI_EXTRACTED"):
        _spec(provenance=provenance)


def test_member_identity_and_section_family_are_refused():
    shs, pfc = _members()
    spec = welded_shs_pfc_specification_from_mapping(
        _mapping(pfc_member_mark="WRONG"), review_status=REVIEW_STATUS_APPROVED)
    with pytest.raises(GeometryValidationError):
        build_welded_shs_pfc_connection(spec, shs_member=shs, pfc_member=pfc)

    ub = _placed(
        {**SHS_ROW, "mark": "UB-1", "section_name": "310UB40",
         "section_name_raw": "310UB40", "section_family": "UB"},
        MemberPlacement(),
    )
    spec = welded_shs_pfc_specification_from_mapping(
        _mapping(shs_member_mark="UB-1"), review_status=REVIEW_STATUS_APPROVED)
    with pytest.raises(GeometryValidationError, match="not SHS"):
        build_welded_shs_pfc_connection(spec, shs_member=ub, pfc_member=pfc)


def test_a_root_off_the_members_is_refused():
    with pytest.raises(GeometryValidationError):
        _spec(weld_root_start_mm=[0.0, 0.0, 0.0], weld_root_end_mm=[0.0, 0.0, 1000.0])


def test_swapped_leg_directions_are_refused():
    with pytest.raises(GeometryValidationError):
        _spec(shs_leg_direction=[0.0, 1.0, 0.0], pfc_leg_direction=[-1.0, 0.0, 0.0])


# ======================================================================================
# 4. Review reconstruction / rerun consistency and no fallback.
# ======================================================================================
def test_the_mapping_round_trips_and_dispatch_is_deterministic(tmp_path):
    shs, pfc = _members()
    spec = ReviewedConnectionSpecification(
        connection_type=CONNECTION_TYPE_WELDED,
        connected_member_marks=["SHS-1", "PFC-1"],
        review_status=REVIEW_STATUS_APPROVED,
    )
    first = dispatch_reviewed_welded_shs_pfc(
        spec, _mapping(), shs_member=shs, pfc_member=pfc,
        reviewer="synthetic-m64", review_revision=1, evidence="synthetic evidence",
        drawing_path=tmp_path / "shs-pfc.pdf",
    )
    second = dispatch_reviewed_welded_shs_pfc(
        spec, _mapping(), shs_member=shs, pfc_member=pfc,
        reviewer="synthetic-m64", review_revision=1, evidence="synthetic evidence",
        drawing_path=tmp_path / "shs-pfc-2.pdf",
    )
    assert first.decision == second.decision == WELDED_SHS_PFC_DECISION_VERIFIED
    assert first.geometry.run_length_mm == second.geometry.run_length_mm
    assert first.geometry.weld_volume_mm3 == second.geometry.weld_volume_mm3
    assert first.generator_version == WELDED_SHS_PFC_GEOMETRY_VERSION
    assert first.drawing_verification.verified is True


def test_no_fallback_to_end_plate_or_the_plate_t_joint():
    shs, pfc = _members()
    bolted = ReviewedConnectionSpecification(
        connection_type="BOLTED",
        connected_member_marks=["SHS-1", "PFC-1"],
        review_status=REVIEW_STATUS_APPROVED,
    )
    with pytest.raises(GeometryValidationError, match="accepts only WELDED"):
        dispatch_reviewed_welded_shs_pfc(
            bolted, _mapping(), shs_member=shs, pfc_member=pfc)

    welded = ReviewedConnectionSpecification(
        connection_type=CONNECTION_TYPE_WELDED,
        connected_member_marks=["SHS-1", "PFC-1"],
        review_status=REVIEW_STATUS_APPROVED,
    )
    with pytest.raises(GeometryValidationError, match="no explicit SHS/PFC"):
        dispatch_reviewed_welded_shs_pfc(
            welded, None, shs_member=shs, pfc_member=pfc)
    with pytest.raises(GeometryValidationError, match="joint_type"):
        dispatch_reviewed_welded_shs_pfc(
            welded, _mapping(joint_type="T_JOINT_90"),
            shs_member=shs, pfc_member=pfc)


def test_the_review_answer_contract_accepts_the_shs_pfc_mapping():
    validated = _validate_payload(ANSWER_WELDED_JOINT_VALUE, _mapping())
    assert validated["joint_type"] == JOINT_SHS_PFC_TEE
    assert validated["shs_member_mark"] == "SHS-1"

    bad = _mapping(provenance=dict(PROVENANCE, weld_size="AI_EXTRACTED"))
    with pytest.raises(ValueError, match="AI_EXTRACTED"):
        _validate_payload(ANSWER_WELDED_JOINT_VALUE, bad)


def test_the_production_welded_dispatch_routes_the_shs_pfc_topology(tmp_path):
    shs, pfc = _members()
    extraction = ai_connection_to_extraction({
        "connects_members": ["SHS-1", "PFC-1"],
        "connection_type": "SHS to PFC",
        "bolts": [],
        "plates": [],
        "welds": [],
        "confidence": 60,
    })
    package = create_review_package(
        extraction,
        ConnectionReviewSupplement(
            connection_type=CONNECTION_TYPE_WELDED,
            connected_member_marks=["SHS-1", "PFC-1"],
            review_status=REVIEW_STATUS_APPROVED,
            welded_joint=_mapping(),
        ),
        known_member_marks=("SHS-1", "PFC-1"),
    )
    specification = ReviewedConnectionSpecification(
        connection_id="CONN-SHS-PFC-1",
        review_status=REVIEW_STATUS_APPROVED,
        connected_member_marks=["SHS-1", "PFC-1"],
        connection_type=CONNECTION_TYPE_WELDED,
        provenance={"welded_joint": "HUMAN_SUPPLEMENTED"},
    )
    result = dispatch_supported_welded_connection(
        package,
        package_id="RP-0001",
        specification=specification,
        reviewer="synthetic-m64",
        review_revision=1,
        evidence="synthetic reviewer evidence",
        output_dir=tmp_path,
        generic_failure_stage=PIPELINE_STAGE_CONNECTION_TYPE,
        member_rows={"SHS-1": SHS_ROW, "PFC-1": PFC_ROW},
        member_placements={"SHS-1": MemberPlacement(), "PFC-1": MemberPlacement(x=100.0)},
        section_matcher=MATCHER,
    )
    assert result.topology == JOINT_SHS_PFC_TEE
    assert result.dispatched is True
    assert result.verified is True
    assert result.dispatch_result.output_status == OUTPUT_STATUS_GENERATED
    assert result.verification_result.verification_status == VERIFICATION_STATUS_VERIFIED
    assert result.generated_files[0].exists()


def test_the_full_review_workflow_reconstructs_and_dispatches_the_topology(tmp_path):
    extraction = ai_connection_to_extraction({
        "connects_members": ["SHS-1", "PFC-1"],
        "connection_type": "SHS to PFC",
        "bolts": [],
        "plates": [],
        "welds": [],
        "confidence": 60,
    })
    package = create_review_package(
        extraction,
        ConnectionReviewSupplement(
            connection_type=CONNECTION_TYPE_WELDED,
            connected_member_marks=["SHS-1", "PFC-1"],
            review_status=REVIEW_STATUS_APPROVED,
        ),
        known_member_marks=("SHS-1", "PFC-1"),
    )
    collection = ProjectConnectionReviewCollection(
        candidates=(ConnectionCandidate(
            review_package_id="RP-0001", submission_index=0,
            source_identity=None, package=package),),
        known_member_marks=("SHS-1", "PFC-1"),
        project_id="PROJ-M64",
    )
    intake = ProjectExtractionIntake(
        collection=collection, pages_received=1, parse_failed_pages=(),
        unusable_connection_entries=(), drawing_set_page_count=1, pages_not_analysed=0,
        scope_statement=INTAKE_SCOPE_STATEMENT, analysed_page_numbers=(1,),
    )
    workflow = start_project_workflow(
        collection, intake=intake,
        member_rows={"SHS-1": SHS_ROW, "PFC-1": PFC_ROW},
        member_placements={
            "SHS-1": MemberPlacement(), "PFC-1": MemberPlacement(x=100.0)},
        section_matcher=MATCHER,
    )
    assert workflow.connections[0].decision == "REVIEW"
    task = next(
        task for task in workflow._exception_package.connection_tasks[0].tasks
        if task.task_type == TASK_PROVIDE_WELDED_JOINT
    )
    resolved = resolve_project_connection(
        workflow,
        package_id="RP-0001",
        resolutions=[HumanResolution(
            task.task_id, task.task_type, task.answer_type,
            _mapping(), "synthetic reviewer evidence")],
        output_dir=tmp_path,
        reviewer="synthetic-m64",
    )
    state = resolved.connections[0]
    record = resolved.connection_records[0]
    # The generic WELDED gate still holds the 7Z decision at REVIEW; the dedicated path
    # supplies the geometry/drawing proof and never falls back to END_PLATE.
    assert state.decision == "REVIEW"
    assert state.output_status == "GENERATED"
    assert state.verification_status == VERIFICATION_STATUS_VERIFIED
    assert record.welded_dispatch.topology == JOINT_SHS_PFC_TEE
    assert record.welded_dispatch.dispatched is True
    assert record.welded_dispatch.verified is True
    assert record.welded_dispatch.generated_files[0].exists()


def test_no_real_sarsfield_or_cl004_value_is_introduced():
    shs, pfc = _members()
    assert shs.geometry.section_name == "100x100x6SHS"   # SYNTHETIC
    assert pfc.geometry.section_name == "250PFC"         # SYNTHETIC
    assert _mapping()["shs_member_mark"] == "SHS-1"
    assert _mapping()["pfc_member_mark"] == "PFC-1"
    assert _mapping()["weld_size_mm"] == 6.0            # SYNTHETIC reviewed value
