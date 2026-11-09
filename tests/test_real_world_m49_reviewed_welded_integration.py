"""M49 — REVIEWED WELDED CONNECTION END-TO-END INTEGRATION.

WHAT THIS PROVES
================
The existing review workflow can collect the complete M48 welded T-joint specification as
ONE reviewed value, and a dedicated dispatcher can turn that reviewed value into actual M48
plate/weld solids and a PDF-verified drawing. WELDED never falls through to END_PLATE.

THE DATA PATH
=============
reviewer answer (PROVIDE_WELDED_JOINT, ANSWER_WELDED_JOINT_VALUE)
    -> ConnectionReviewSupplement.welded_joint
    -> build_resolved_supplement -> rebuilt ConnectionReviewPackage
    -> dispatch_reviewed_welded_connection(rebuilt spec, supplement.welded_joint)
    -> WeldedJointSpecification -> build_welded_t_joint -> M48 drawing + verification

The captured weld reading is shown on the task and preserved separately. It is NEVER used
to fill a missing reviewed field, and no real A006 decision is created or recorded.

WHAT IS NOT CLAIMED
===================
The END_PLATE 7V contract remains incomplete for a WELDED connection (it does not carry
welded geometry); the welded dispatch is a separate decision path. A verified synthetic
drawing is not engineering approval or fabrication readiness.
"""
from __future__ import annotations

import dataclasses
import math
from pathlib import Path

import pytest

from app.cad_engine.errors import GeometryValidationError
from app.cad_engine.connection_review_package import (
    ConnectionReviewSupplement,
    ai_connection_to_extraction,
    build_review_report,
    build_reviewed_connection_specification,
    create_review_package,
)
from app.cad_engine.exception_resolution import (
    ANSWER_WELDED_JOINT_VALUE,
    TASK_PROVIDE_WELDED_JOINT,
    HumanResolution,
    apply_human_resolution,
    build_resolved_supplement,
)
from app.cad_engine.reviewed_connection_specification import (
    CONNECTION_TYPE_BOLTED,
    CONNECTION_TYPE_BOLTED_AND_WELDED,
    CONNECTION_TYPE_WELDED,
    PROVENANCE_AI_EXTRACTED,
    PROVENANCE_HUMAN_SUPPLEMENTED,
    ReviewedConnectionSpecification,
)
from app.cad_engine.welded_connection import (
    REQUIRED_WELDED_PROVENANCE_FIELDS,
    WELDED_DECISION_VERIFIED,
    WELDED_DISPATCH_REFUSED_NOT_WELDED,
    WELDED_DISPATCH_REFUSED_NO_SPECIFICATION,
    WeldedDispatchRefused,
    build_welded_t_joint,
    dispatch_reviewed_welded_connection,
    welded_joint_specification_from_mapping,
)
from app.drawing_generator.errors import DrawingValidationError
from app.drawing_generator.welded_connection_drawing import (
    verify_welded_connection_drawing,
)
from tests.test_real_world_m47_connection_type_contract import _package, _run
from tests.test_resolution_rerun import _rerun, _seven_ad_package, _tasks

BASE_MARK = "BASE1"
WEB_MARK = "WEB1"
CONNECTION_ID = "SYN-WELD-1"
SOURCE_DRAWING = "SYN-DRAWING"
CAPTURED = "fillet 6 mm (captured descriptor)"
EVIDENCE = "SYN-DRAWING page 1; synthetic reviewed welded T-joint"


def _mapping(**overrides):
    mapping = {
        "connection_type": "WELDED",
        "joint_type": "T_JOINT_90",
        "base_plate": {
            "mark": BASE_MARK, "length_x_mm": 200, "width_y_mm": 120,
            "thickness_z_mm": 12,
            "placement": {
                "x_mm": 0, "y_mm": 0, "z_mm": 0,
                "rotation_x_deg": 0, "rotation_y_deg": 0, "rotation_z_deg": 0,
            },
        },
        "web_plate": {
            "mark": WEB_MARK, "length_x_mm": 200, "width_y_mm": 10,
            "thickness_z_mm": 80,
            "placement": {
                "x_mm": 0, "y_mm": 0, "z_mm": 12,
                "rotation_x_deg": 0, "rotation_y_deg": 0, "rotation_z_deg": 0,
            },
        },
        "base_mating_surface": "TOP",
        "web_mating_surface": "BOTTOM",
        "weld_side": "WEB_POSITIVE_Y",
        "weld_type": "FILLET",
        "weld_size_mm": 6,
        "size_basis": "LEG",
        "fillet_angle_deg": 45,
        "run_start_x_mm": -80,
        "run_end_x_mm": 80,
        "provenance": {name: PROVENANCE_HUMAN_SUPPLEMENTED
                       for name in REQUIRED_WELDED_PROVENANCE_FIELDS},
        "captured_weld_descriptor": CAPTURED,
    }
    mapping.update(overrides)
    return mapping


def _setup():
    extraction = ai_connection_to_extraction({
        "detail_reference": "SYN-T", "grid_reference": None,
        "connects_members": [BASE_MARK, WEB_MARK],
        "connection_type": "welded",
        "bolts": [], "plates": [], "welds": [{"type": "fillet", "size_mm": 6}],
        "confidence": 80,
    }, source_page=1, source_drawing_id=SOURCE_DRAWING)
    supplement = ConnectionReviewSupplement(
        connection_id=CONNECTION_ID,
        review_status="approved",
        connected_member_marks=[BASE_MARK, WEB_MARK],
        connection_type="WELDED",
    )
    package = create_review_package(
        extraction, supplement, known_member_marks=[BASE_MARK, WEB_MARK])
    collection, built = _seven_ad_package(package)
    task = _tasks(built.connection_tasks[0])[TASK_PROVIDE_WELDED_JOINT]
    return extraction, package, collection, built, task


def _resolved(mapping=None, *, evidence=EVIDENCE):
    extraction, package, collection, built, task = _setup()
    resolution = HumanResolution(
        task.task_id, task.task_type, task.answer_type,
        _mapping() if mapping is None else mapping, evidence=evidence,
    )
    resolved_package = apply_human_resolution(built, resolution)
    supplement = build_resolved_supplement(package, [resolution])
    rebuilt = create_review_package(
        extraction, supplement, known_member_marks=[BASE_MARK, WEB_MARK])
    spec = build_reviewed_connection_specification(rebuilt)
    return collection, resolved_package, supplement, rebuilt, spec, resolution


def _dispatch(spec, supplement, tmp_path, name="welded.pdf"):
    return dispatch_reviewed_welded_connection(
        spec, supplement.welded_joint,
        reviewer="reviewer-1", review_revision=0, evidence=EVIDENCE,
        drawing_path=tmp_path / name,
    )


# ======================================================================================
# 1. THE REVIEW TASK EXISTS AND SHOWS THE CAPTURED READING WITHOUT SUBSTITUTING IT.
# ======================================================================================
def test_the_welded_task_is_offered_and_shows_the_captured_reading():
    _extraction, package, _collection, built, task = _setup()
    assert task.task_type == TASK_PROVIDE_WELDED_JOINT
    assert task.answer_type == ANSWER_WELDED_JOINT_VALUE
    assert task.current_ai_value == (("fillet", 6),)
    assert task.blocker_codes == ("AUTOMATION_BLOCKER_SPECIFICATION",)
    assert "Captured weld reading(s)" in task.evidence_requirement
    assert "NEVER used to fill a missing reviewed value" in task.evidence_requirement
    assert "never routes WELDED to END_PLATE" in task.evidence_requirement
    # The package itself carries the WELDED_JOINT_REQUIRED issue until the answer exists.
    report = build_review_report(package)
    assert any(issue.code == "WELDED_JOINT_REQUIRED" for issue in report.issues)
    assert report.ready_for_pipeline is False


def test_a_malformed_or_server_owned_welded_answer_is_refused():
    _extraction, _package_, _collection, built, task = _setup()
    missing_size = _mapping()
    missing_size.pop("weld_size_mm")
    with pytest.raises(ValueError, match="weld_size_mm"):
        apply_human_resolution(built, HumanResolution(
            task.task_id, task.task_type, task.answer_type, missing_size))
    server_owned = _mapping(review_status="approved")
    with pytest.raises(ValueError, match="server-owned"):
        apply_human_resolution(built, HumanResolution(
            task.task_id, task.task_type, task.answer_type, server_owned))


# ======================================================================================
# 2. AN INCOMPLETE REVIEW CANNOT PRODUCE WELDED GEOMETRY.
# ======================================================================================
def test_an_incomplete_review_is_refused_by_the_dedicated_dispatch():
    _collection, _resolved_package, supplement, _rebuilt, spec, _resolution = _resolved()
    with pytest.raises(WeldedDispatchRefused) as refused:
        dispatch_reviewed_welded_connection(
            spec, None, reviewer="reviewer-1", review_revision=0, evidence=EVIDENCE)
    assert refused.value.code == WELDED_DISPATCH_REFUSED_NO_SPECIFICATION
    assert "captured weld descriptor" in refused.value.detail
    # The supplement's mapping is what the review recorded; None here is the explicit test.
    assert supplement.welded_joint is not None


# ======================================================================================
# 3-4. A COMPLETE VALID SPECIFICATION PRODUCES SOLIDS AND A VERIFIED DRAWING.
# ======================================================================================
def test_a_complete_review_produces_the_expected_solids_and_verified_drawing(tmp_path):
    _collection, _resolved_package, supplement, rebuilt, spec, resolution = _resolved()
    assert supplement.connection_type == "WELDED"
    assert supplement.welded_joint is not None
    assert supplement.welded_joint["captured_weld_descriptor"] == CAPTURED
    outcome = _dispatch(spec, supplement, tmp_path)
    assert outcome.decision == WELDED_DECISION_VERIFIED
    assert outcome.geometry.weld_leg_mm == pytest.approx(6.0)
    assert outcome.geometry.weld_throat_mm == pytest.approx(6.0 / math.sqrt(2.0))
    assert outcome.geometry.weld_volume_mm3 == pytest.approx(0.5 * 6.0 * 6.0 * 160.0)
    assert outcome.geometry.weld_bounding_box_mm == pytest.approx(
        (-80.0, 80.0, 5.0, 11.0, 12.0, 18.0))
    assert outcome.geometry.base_plate.val().isValid()
    assert outcome.geometry.web_plate.val().isValid()
    assert outcome.geometry.weld_solid.val().isValid()
    assert outcome.drawing_path is not None and outcome.drawing_path.read_bytes().startswith(b"%PDF")
    assert outcome.drawing_verification is not None
    assert outcome.drawing_verification.verified is True
    assert outcome.reviewer == "reviewer-1"
    assert outcome.review_revision == 0
    assert outcome.evidence == EVIDENCE
    assert "NOT engineering approval" in outcome.statement
    assert "NOT fabrication readiness" in outcome.statement
    # The captured descriptor is preserved and drawn separately; it did not fill a field.
    assert outcome.welded_specification.captured_weld_descriptor == CAPTURED
    assert CAPTURED in outcome.drawing_verification.text


def test_the_review_report_shows_the_welded_mapping_but_not_end_plate_readiness():
    _collection, _resolved_package, supplement, rebuilt, _spec, _resolution = _resolved()
    report = build_review_report(rebuilt)
    entry = next(e for e in report.entries if e.field == "welded_joint")
    assert entry.provenance == PROVENANCE_HUMAN_SUPPLEMENTED
    assert entry.current_value["connection_type"] == "WELDED"
    assert report.provenance["welded_joint"] == PROVENANCE_HUMAN_SUPPLEMENTED
    # The END_PLATE 7V contract is not the welded contract; the welded dispatch is separate.
    assert report.ready_for_pipeline is False
    assert any(issue.code == "WELDED_JOINT_SEPARATE_PATH" for issue in report.issues)


# ======================================================================================
# 5. A TAMPERED OR MISMATCHED ARTIFACT FAILS VERIFICATION.
# ======================================================================================
def test_a_drawing_verified_against_different_weld_geometry_fails(tmp_path):
    _collection, _resolved_package, supplement, _rebuilt, spec, _resolution = _resolved()
    outcome = _dispatch(spec, supplement, tmp_path, name="valid.pdf")
    other_mapping = _mapping(weld_size_mm=8)
    other_spec = welded_joint_specification_from_mapping(
        other_mapping, review_status="approved",
        captured_weld_descriptor=CAPTURED,
        captured_source_document_id=SOURCE_DRAWING, captured_source_page=1)
    other_geometry = build_welded_t_joint(other_spec)
    with pytest.raises(DrawingValidationError):
        verify_welded_connection_drawing(outcome.drawing_path, other_geometry)


# ======================================================================================
# 6. RERUN AND THE PAIRED RE-OBTAIN ARE DETERMINISTIC OVER THE SAME REVIEWED INPUTS.
# ======================================================================================
def test_rerun_and_paired_re_obtain_use_identical_reviewed_inputs(tmp_path):
    collection, resolved_package, _supplement, _rebuilt, _spec, _resolution = _resolved()
    rerun = _rerun(resolved_package, collection)
    rebuilt = rerun.outcomes[0].rebuilt_package
    assert rebuilt.supplement.welded_joint is not None
    spec = build_reviewed_connection_specification(rebuilt)
    first = _dispatch(spec, rebuilt.supplement, tmp_path, name="first.pdf")
    second = _dispatch(spec, rebuilt.supplement, tmp_path, name="second.pdf")
    assert first.decision == second.decision == WELDED_DECISION_VERIFIED
    assert first.geometry.weld_volume_mm3 == second.geometry.weld_volume_mm3
    assert first.geometry.weld_bounding_box_mm == second.geometry.weld_bounding_box_mm
    assert first.drawing_verification.verified == second.drawing_verification.verified is True
    # The existing rerun's END_PLATE decision remains fail-closed for WELDED; the welded
    # dispatch is the separate decision path and never silently replaces it.
    assert rerun.outcomes[0].decision == "REVIEW"


# ======================================================================================
# 7. INVALID PROVENANCE, TOPOLOGY AND CONTRADICTORY DIMENSIONS FAIL CLOSED.
# ======================================================================================
def test_ai_only_provenance_is_refused(tmp_path):
    mapping = _mapping()
    mapping["provenance"] = dict(mapping["provenance"])
    mapping["provenance"]["weld_size"] = PROVENANCE_AI_EXTRACTED
    # Refused at the review-answer boundary, so the task cannot appear resolved on an
    # AI-only field. The M48 dispatcher independently enforces the same rule.
    with pytest.raises(ValueError, match="AI_EXTRACTED"):
        _resolved(mapping)


@pytest.mark.parametrize("overrides, needle", [
    (dict(joint_type="T_JOINT_45"), "joint_type"),
    (dict(connection_type="BOLTED"), "connection_type"),
    (dict(web_plate={
        "mark": WEB_MARK, "length_x_mm": 200, "width_y_mm": 10, "thickness_z_mm": 80,
        "placement": {"x_mm": 0, "y_mm": 100, "z_mm": 12,
                      "rotation_x_deg": 0, "rotation_y_deg": 0, "rotation_z_deg": 0},
    }), "not contained"),
    (dict(run_start_x_mm=-200, run_end_x_mm=200), "not within the joint"),
    (dict(weld_size_mm=-6), "positive"),
])
def test_unsupported_topology_and_contradictory_geometry_fail_closed(
        overrides, needle, tmp_path):
    # The review layer refuses the closed-vocabulary connection_type at answer time; the
    # dispatcher/M48 refuses the geometry contradictions. Both are ValueError families.
    with pytest.raises(ValueError, match=needle):
        _collection, _resolved_package, supplement, _rebuilt, spec, _resolution = _resolved(
            _mapping(**overrides))
        _dispatch(spec, supplement, tmp_path)


# ======================================================================================
# 8. THE DISPATCH IS WELDED-ONLY; BOLTED PATHS ARE UNCHANGED.
# ======================================================================================
def test_the_dispatch_refuses_a_bolted_connection_and_never_falls_through(tmp_path):
    bolted = ReviewedConnectionSpecification(
        connection_id="SYN-BOLT-1", review_status="approved",
        connected_member_marks=[BASE_MARK, WEB_MARK],
        connection_type=CONNECTION_TYPE_BOLTED,
    )
    with pytest.raises(WeldedDispatchRefused) as refused:
        dispatch_reviewed_welded_connection(
            bolted, _mapping(), reviewer="reviewer-1", review_revision=0,
            evidence=EVIDENCE, drawing_path=tmp_path / "bolted.pdf")
    assert refused.value.code == WELDED_DISPATCH_REFUSED_NOT_WELDED
    assert "END_PLATE" in refused.value.detail
    assert not (tmp_path / "bolted.pdf").exists()


def test_welded_is_still_blocked_from_end_plate_and_bolted_remains_unchanged():
    welded = _run(_package(captured="welded", reviewed=CONNECTION_TYPE_WELDED))
    assert welded.validation_failure.stage == "7AA_CONNECTION_TYPE"
    assert welded.reviewed_assembly is None
    bolted = _run(_package(captured="bolted", reviewed=CONNECTION_TYPE_BOLTED))
    both = _run(_package(captured="welded and bolted",
                         reviewed=CONNECTION_TYPE_BOLTED_AND_WELDED))
    assert bolted.validation_passed is True and bolted.reviewed_assembly is not None
    assert both.validation_passed is True and both.reviewed_assembly is not None
