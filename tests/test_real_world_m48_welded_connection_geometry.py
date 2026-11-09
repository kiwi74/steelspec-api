"""M48 — THE FIRST EXPLICIT WELDED-CONNECTION GEOMETRY PATH.

WHAT THIS PROVES
================
One deliberately narrow welded topology is implemented as a separate typed path from the
END_PLATE connection: two rectangular plates in a 90-degree T-joint, one continuous equal-leg
45-degree fillet weld on an explicitly named side, over an explicit run.

The tests cover:
  * a complete reviewed specification producing actual plate and weld solids;
  * explicit LEG vs THROAT interpretation;
  * missing weld side, mating face, placement, run extent, size basis and size blocking;
  * contradictory plate geometry, run extent, leg fit and rotations being refused;
  * provenance and review-status enforcement;
  * the captured descriptor being preserved but NEVER used to fill reviewed values;
  * the weld solid matching the reviewed inputs;
  * a drawing whose callout and vector geometry are verified against the solid, and whose
    missing/altered callout or geometry fails verification;
  * WELDED never falling back to END_PLATE, while BOLTED and BOLTED_AND_WELDED remain on
    their existing path.

This is synthetic data only. It creates no A006 decision and does not interpret A006's
captured 6 mm fillet descriptor as a complete weld definition.
"""
from __future__ import annotations

import dataclasses
import math
from pathlib import Path

import pytest

from app.cad_engine.errors import GeometryValidationError
from app.cad_engine.reviewed_connection_specification import (
    CONNECTION_TYPE_BOLTED,
    CONNECTION_TYPE_BOLTED_AND_WELDED,
    CONNECTION_TYPE_WELDED,
    PROVENANCE_AI_EXTRACTED,
    PROVENANCE_HUMAN_SUPPLEMENTED,
)
from app.cad_engine.welded_connection import (
    BASE_MATING_SURFACE_TOP,
    JOINT_T_JOINT_90,
    REQUIRED_WELDED_PROVENANCE_FIELDS,
    SIZE_BASIS_LEG,
    SIZE_BASIS_THROAT,
    SUPPORTED_FILLET_ANGLE_DEG,
    WELD_SIDE_WEB_NEGATIVE_Y,
    WELD_SIDE_WEB_POSITIVE_Y,
    WELD_TYPE_FILLET,
    WEB_MATING_SURFACE_BOTTOM,
    PlatePlacement,
    PlateSpecification,
    WeldedJointSpecification,
    build_welded_t_joint,
)
from app.drawing_generator.errors import DrawingValidationError
from app.drawing_generator.welded_connection_drawing import (
    _render_welded_drawing,
    build_welded_drawing_plan,
    generate_welded_connection_drawing_pdf,
    verify_welded_connection_drawing,
)
from tests.test_real_world_m47_connection_type_contract import _package, _run

BASE = PlateSpecification("BASE1", 200.0, 120.0, 12.0, PlatePlacement(0, 0, 0))
WEB = PlateSpecification("WEB1", 200.0, 10.0, 80.0, PlatePlacement(0, 0, 12))
CAPTURED = "6 mm fillet weld continuous (captured descriptor)"
CAPTURED_DOC = "SYN-DRAWING"
CAPTURED_PAGE = 1


def _prov(label=PROVENANCE_HUMAN_SUPPLEMENTED):
    return {name: label for name in REQUIRED_WELDED_PROVENANCE_FIELDS}


def _spec(**overrides):
    base = WeldedJointSpecification(
        joint_type=JOINT_T_JOINT_90,
        connection_type=CONNECTION_TYPE_WELDED,
        base_plate=BASE,
        web_plate=WEB,
        base_mating_surface=BASE_MATING_SURFACE_TOP,
        web_mating_surface=WEB_MATING_SURFACE_BOTTOM,
        weld_side=WELD_SIDE_WEB_POSITIVE_Y,
        weld_type=WELD_TYPE_FILLET,
        weld_size_mm=6.0,
        size_basis=SIZE_BASIS_LEG,
        fillet_angle_deg=SUPPORTED_FILLET_ANGLE_DEG,
        run_start_x_mm=-80.0,
        run_end_x_mm=80.0,
        review_status="approved",
        provenance=_prov(),
        captured_weld_descriptor=CAPTURED,
        captured_source_document_id=CAPTURED_DOC,
        captured_source_page=CAPTURED_PAGE,
    )
    return dataclasses.replace(base, **overrides) if overrides else base


def _plate(plate: PlateSpecification, **overrides) -> PlateSpecification:
    return dataclasses.replace(plate, **overrides)


def _placement(**overrides) -> PlatePlacement:
    return dataclasses.replace(PlatePlacement(0, 0, 0), **overrides)


# ======================================================================================
# 1. A COMPLETE VALID REVIEWED JOINT REACHES THE WELDED GEOMETRY PATH.
# ======================================================================================
def test_a_complete_valid_joint_builds_two_plates_and_a_fillet_weld():
    geometry = build_welded_t_joint(_spec())
    assert geometry.weld_leg_mm == pytest.approx(6.0)
    assert geometry.weld_throat_mm == pytest.approx(6.0 / math.sqrt(2.0))
    assert geometry.weld_run_length_mm == pytest.approx(160.0)
    assert geometry.weld_volume_mm3 == pytest.approx(0.5 * 6.0 * 6.0 * 160.0)
    assert geometry.weld_bounding_box_mm == pytest.approx((-80.0, 80.0, 5.0, 11.0, 12.0, 18.0))
    assert geometry.weld_cross_section_yz == ((5.0, 12.0), (5.0, 18.0), (11.0, 12.0))
    assert geometry.base_plate.val().isValid()
    assert geometry.web_plate.val().isValid()
    assert geometry.weld_solid.val().isValid()
    assert len(geometry.checks) == 10
    # The captured descriptor is preserved BESIDE the reviewed decision.
    assert geometry.specification.captured_weld_descriptor == CAPTURED
    assert geometry.specification.captured_source_document_id == CAPTURED_DOC
    assert geometry.specification.provenance["weld_size"] == PROVENANCE_HUMAN_SUPPLEMENTED


def test_a_throat_basis_is_interpreted_explicitly_not_inferred():
    geometry = build_welded_t_joint(_spec(
        weld_size_mm=6.0, size_basis=SIZE_BASIS_THROAT))
    assert geometry.weld_throat_mm == pytest.approx(6.0)
    assert geometry.weld_leg_mm == pytest.approx(6.0 * math.sqrt(2.0))
    assert geometry.weld_volume_mm3 == pytest.approx(
        0.5 * geometry.weld_leg_mm * geometry.weld_leg_mm * 160.0)
    assert geometry.weld_bounding_box_mm[3] == pytest.approx(5.0 + 6.0 * math.sqrt(2.0))


def test_the_negative_y_side_is_explicit_and_geometrically_mirrored():
    geometry = build_welded_t_joint(_spec(weld_side=WELD_SIDE_WEB_NEGATIVE_Y))
    assert geometry.weld_cross_section_yz == ((-5.0, 12.0), (-5.0, 18.0), (-11.0, 12.0))
    assert geometry.weld_bounding_box_mm == pytest.approx(
        (-80.0, 80.0, -11.0, -5.0, 12.0, 18.0))


# ======================================================================================
# 2. MISSING REVIEWED INPUTS BLOCK GENERATION.
# ======================================================================================
@pytest.mark.parametrize("field", [
    "weld_side", "base_mating_surface", "web_mating_surface",
    "run_start_x_mm", "run_end_x_mm", "size_basis", "weld_size_mm", "weld_type",
])
def test_missing_reviewed_input_blocks_generation(field):
    with pytest.raises(GeometryValidationError, match=field):
        build_welded_t_joint(_spec(**{field: None}))


def test_missing_placement_is_refused_rather_than_defaulted():
    web = _plate(WEB, placement=None)
    with pytest.raises(GeometryValidationError, match="placement must be a PlatePlacement"):
        build_welded_t_joint(_spec(web_plate=web))


def test_a_captured_descriptor_never_substitutes_for_reviewed_values():
    spec = _spec(weld_size_mm=None, weld_side=None, size_basis=None)
    with pytest.raises(GeometryValidationError) as refused:
        build_welded_t_joint(spec)
    message = str(refused.value)
    assert "captured descriptor" in message
    assert "NOT used to fill" in message
    assert "weld_size_mm" in message
    # The descriptor is still present on the input, and it was not used.
    assert spec.captured_weld_descriptor == CAPTURED


# ======================================================================================
# 3. CONTRADICTORY / INVALID GEOMETRY IS REJECTED.
# ======================================================================================
@pytest.mark.parametrize("overrides, needle", [
    (dict(web_plate=_plate(WEB, placement=PlatePlacement(0, 100, 12))), "not contained"),
    (dict(web_plate=_plate(WEB, placement=PlatePlacement(0, 0, 20))), "not coplanar"),
    (dict(run_start_x_mm=-200.0, run_end_x_mm=200.0), "not within the joint"),
    (dict(base_plate=_plate(BASE, width_y_mm=12.0)), "overhangs"),
    (dict(web_plate=_plate(WEB, placement=PlatePlacement(0, 0, 12, rotation_z_deg=90))),
     "not supported"),
    (dict(base_plate=_plate(BASE, length_x_mm=0.0)), "positive"),
    (dict(run_start_x_mm=80.0, run_end_x_mm=-80.0), "must be greater"),
])
def test_contradictory_or_invalid_geometry_is_refused(overrides, needle):
    with pytest.raises(GeometryValidationError, match=needle):
        build_welded_t_joint(_spec(**overrides))


@pytest.mark.parametrize("overrides, needle", [
    (dict(joint_type="T_JOINT_45"), "joint_type"),
    (dict(connection_type=CONNECTION_TYPE_BOLTED), "connection_type"),
    (dict(weld_type="BUTT"), "weld_type"),
    (dict(fillet_angle_deg=60.0), "45"),
    (dict(size_basis="ARBITRARY"), "size_basis"),
])
def test_unsupported_topology_is_refused(overrides, needle):
    with pytest.raises(GeometryValidationError, match=needle):
        build_welded_t_joint(_spec(**overrides))


def test_provenance_and_review_status_are_enforced():
    missing = _prov()
    missing.pop("weld_size")
    with pytest.raises(GeometryValidationError, match="no provenance"):
        build_welded_t_joint(_spec(provenance=missing))
    with pytest.raises(GeometryValidationError, match="AI_EXTRACTED"):
        build_welded_t_joint(_spec(provenance=_prov(PROVENANCE_AI_EXTRACTED)))
    with pytest.raises(GeometryValidationError, match="review_status"):
        build_welded_t_joint(_spec(review_status="extracted"))


# ======================================================================================
# 4. THE WELD SOLID MATCHES THE REVIEWED INPUTS.
# ======================================================================================
def test_the_weld_solid_matches_the_reviewed_size_run_and_side():
    small = build_welded_t_joint(_spec(weld_size_mm=4.0))
    large = build_welded_t_joint(_spec(weld_size_mm=8.0))
    assert small.weld_leg_mm == pytest.approx(4.0)
    assert large.weld_leg_mm == pytest.approx(8.0)
    assert small.weld_volume_mm3 == pytest.approx(0.5 * 4.0 * 4.0 * 160.0)
    assert large.weld_volume_mm3 == pytest.approx(0.5 * 8.0 * 8.0 * 160.0)
    assert small.weld_bounding_box_mm[5] == pytest.approx(16.0)
    assert large.weld_bounding_box_mm[5] == pytest.approx(20.0)

    short = build_welded_t_joint(_spec(run_start_x_mm=0.0, run_end_x_mm=40.0))
    assert short.weld_run_length_mm == pytest.approx(40.0)
    assert short.weld_volume_mm3 == pytest.approx(0.5 * 6.0 * 6.0 * 40.0)
    assert short.weld_bounding_box_mm[0:2] == pytest.approx((0.0, 40.0))


# ======================================================================================
# 5. DRAWING OUTPUT AND VERIFICATION.
# ======================================================================================
def test_the_welded_drawing_is_generated_and_verified(tmp_path):
    geometry = build_welded_t_joint(_spec())
    path = tmp_path / "synthetic-welded-t-joint.pdf"
    generate_welded_connection_drawing_pdf(geometry, path)
    assert path.read_bytes().startswith(b"%PDF")
    verification = verify_welded_connection_drawing(path, geometry)
    assert verification.verified is True
    assert verification.checks
    text = verification.text
    assert "CONNECTION WELDED - FILLET WELD - CONTINUOUS - 6 mm LEG" in text
    assert "SIDE WEB_POSITIVE_Y" in text
    assert "RUN -80.00..80.00 mm" in text
    assert "ELEVATION WELD SECTION YZ: (5.00,12.00) (5.00,18.00) (11.00,12.00)" in text
    assert "WELD VOLUME MM3: 2880.00" in text
    assert "NOT an A006 decision" in text
    assert "Not engineering approval" in text
    assert "Not fabrication ready" in text
    assert CAPTURED in text


def test_a_missing_callout_fails_verification(tmp_path):
    geometry = build_welded_t_joint(_spec())
    plan = build_welded_drawing_plan(geometry)
    path = tmp_path / "missing-callout.pdf"
    _render_welded_drawing(plan, path, include_callout=False)
    with pytest.raises(DrawingValidationError, match="does not state"):
        verify_welded_connection_drawing(path, geometry)


def test_an_altered_callout_fails_verification(tmp_path):
    geometry = build_welded_t_joint(_spec())
    plan = build_welded_drawing_plan(geometry)
    path = tmp_path / "altered-callout.pdf"
    _render_welded_drawing(
        plan, path,
        callout_override="CONNECTION WELDED - FILLET WELD - CONTINUOUS - 10 mm LEG "
                         "- SIDE WEB_POSITIVE_Y - RUN -80.00..80.00 mm")
    with pytest.raises(DrawingValidationError, match="does not state"):
        verify_welded_connection_drawing(path, geometry)


def test_altered_weld_geometry_fails_verification(tmp_path):
    geometry = build_welded_t_joint(_spec())
    plan = build_welded_drawing_plan(geometry)
    tampered = dataclasses.replace(
        plan, weld_elevation=tuple((x + 25.0, y) for x, y in plan.weld_elevation))
    path = tmp_path / "altered-geometry.pdf"
    _render_welded_drawing(tampered, path)
    with pytest.raises(DrawingValidationError, match="vector geometry is missing"):
        verify_welded_connection_drawing(path, geometry)


# ======================================================================================
# 6. WELDED NEVER FALLS BACK TO END_PLATE; EXISTING PATHS ARE UNCHANGED.
# ======================================================================================
def test_welded_never_falls_back_to_end_plate():
    result = _run(_package(captured="welded", reviewed=CONNECTION_TYPE_WELDED))
    assert result.validation_passed is False
    assert result.validation_failure is not None
    assert result.validation_failure.stage == "7AA_CONNECTION_TYPE"
    assert "no compatible welded-connection geometry implementation" in \
        result.validation_failure.message
    assert result.reviewed_assembly is None
    # The M47 specification is still the END_PLATE contract; no welded solid was substituted.
    assert not isinstance(result.specification, WeldedJointSpecification)


def test_bolted_and_bolted_and_welded_end_plate_paths_are_unchanged():
    bolted = _run(_package(captured="bolted", reviewed=CONNECTION_TYPE_BOLTED))
    both = _run(_package(captured="welded and bolted",
                         reviewed=CONNECTION_TYPE_BOLTED_AND_WELDED))
    assert bolted.validation_passed is True and bolted.reviewed_assembly is not None
    assert both.validation_passed is True and both.reviewed_assembly is not None
    assert bolted.automation_gate_result.decision == "AUTO"
    assert both.automation_gate_result.decision == "AUTO"


def test_the_welded_module_has_no_end_plate_dependency():
    """The welded path is separate: it imports no END_PLATE adapter or assembly builder."""
    import ast
    source = Path("app/cad_engine/welded_connection.py").read_text()
    tree = ast.parse(source)
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    for forbidden in (
        "app.cad_engine.real_connection_adapter",
        "app.cad_engine.reviewed_connection_assembly",
        "app.cad_engine.multi_member_connection",
        "app.cad_engine.two_member_connection",
        "app.cad_engine.connections",
    ):
        assert forbidden not in imported, forbidden
