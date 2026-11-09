"""M61 — END-TO-END REVIEWED ATTACHMENT GEOMETRY.

WHAT THIS PROVES
================
The reviewed attachment placement GOVERNS the connection plate transform, rather than
merely being checked against a separately supplied `ConnectionLocation`:

    member face centroid + reviewed offset -> ONE plate origin
    reviewed rotation                       -> plate orientation

That derived transform positions the plate built into the assembly, is compared with the
reviewed `ConnectionLocation` when both are supplied, and survives the review snapshot,
fresh reconstruction and the rerun/paired re-obtain. A missing, contradictory or stale
placement blocks geometry; a valid one produces a generated and verified drawing.

All geometry and values here are SYNTHETIC fixtures. No real Selby CL004 value is used, no
real fabrication package is released, and no live database is touched.
"""
from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from app.cad_engine.attachment_placement import (
    ATTACHMENT_PLACEMENT_TOLERANCE_MM,
    AttachmentPlacement,
    attachment_placements_from_answer,
)
from app.cad_engine.attachment_placement_geometry import (
    derive_connection_transform_from_placements,
)
from app.cad_engine.automation_gate import (
    AUTOMATION_BLOCKER_ATTACHMENT_PLACEMENT,
    AUTOMATION_DECISION_AUTO,
    AUTOMATION_DECISION_REVIEW,
)
from app.cad_engine.automation_pipeline import (
    ATTACHMENT_PLACEMENT_ERROR_CODE,
    evaluate_reviewed_connection_for_automation,
)
from app.cad_engine.connection_location import ConnectionLocation
from app.cad_engine.drawing_dispatch import OUTPUT_STATUS_GENERATED
from app.cad_engine.drawing_output_verification import VERIFICATION_STATUS_VERIFIED
from app.cad_engine.exception_resolution import (
    STATUS_RESOLVED,
    TASK_SELECT_ATTACHMENT_PLACEMENT,
    HumanResolution,
)
from app.cad_engine.project_workflow import resolve_project_connection
from app.production_review.project_workflow_resumption import (
    attachment_placement_required_package_ids,
)
from tests.test_project_automation import (
    _member_placements,
    _member_rows,
)
from tests.test_real_multi_member_cad import make_multi_member_matcher
from tests.test_real_world_m59_attachment_placement import (
    _placement_answer_for,
    _required_package,
)
from tests.test_real_world_m60_durable_attachment_requirement import (
    _placement_task,
    _snapshot,
    _workflow,
)
from tests.test_reviewed_connection_assembly import _build_primary_assembly


@pytest.fixture(scope="module")
def assembly():
    return _build_primary_assembly()[0]


def _package_with_placements(answer, *, location=None):
    package = _required_package()
    supplement = dataclasses.replace(
        package.supplement,
        attachment_placements=tuple(dict(entry) for entry in answer),
        **({} if location is None else {"location": dict(location)}),
    )
    return dataclasses.replace(package, supplement=supplement)


def _pipeline(package):
    return evaluate_reviewed_connection_for_automation(
        package,
        member_rows=_member_rows(),
        member_placements=_member_placements(),
        section_matcher=make_multi_member_matcher(),
    )


def _expected_transform(assembly, answer):
    """The transform the placements state, measured from the ACTUAL fixture faces."""
    faces = {
        assembly.member_a.mark: assembly.resolved_surfaces.member_a_face,
        assembly.member_b.mark: assembly.resolved_surfaces.member_b_face,
    }
    derived = []
    for entry in answer:
        centre = faces[entry["member_mark"]].Center()
        derived.append((
            float(centre.x) + entry["offset_mm"][0],
            float(centre.y) + entry["offset_mm"][1],
            float(centre.z) + entry["offset_mm"][2],
        ))
    return derived


# ======================================================================================
# 1. The reviewed placement governs the actual plate transform.
# ======================================================================================
def test_the_reviewed_placement_governs_the_plate_transform(assembly):
    answer = _placement_answer_for(assembly)
    package = _package_with_placements(answer)
    result = _pipeline(package)

    assert result.automation_gate_result.decision == AUTOMATION_DECISION_AUTO
    assert result.validation_passed is True
    built = result.reviewed_assembly
    assert isinstance(built.location, ConnectionLocation)

    derived = _expected_transform(assembly, answer)
    assert all(
        abs(built.location.x - derived[0][0]) <= ATTACHMENT_PLACEMENT_TOLERANCE_MM
        and abs(built.location.y - derived[0][1]) <= ATTACHMENT_PLACEMENT_TOLERANCE_MM
        and abs(built.location.z - derived[0][2]) <= ATTACHMENT_PLACEMENT_TOLERANCE_MM
        for _ in (0,)
    )
    assert all(
        abs(derived[index][axis] - derived[0][axis]) <= ATTACHMENT_PLACEMENT_TOLERANCE_MM
        for index in (1,) for axis in range(3)
    )

    # The BUILT plate's own bounding box starts at the derived transform (zero rotation in
    # this fixture), not at some separately trusted location.
    bbox = built.connection_geometry.plate.val().BoundingBox()
    assert abs(float(bbox.xmin) - derived[0][0]) <= ATTACHMENT_PLACEMENT_TOLERANCE_MM
    assert abs(float(bbox.ymin) - derived[0][1]) <= ATTACHMENT_PLACEMENT_TOLERANCE_MM
    assert abs(float(bbox.zmin) - derived[0][2]) <= ATTACHMENT_PLACEMENT_TOLERANCE_MM


def test_changing_the_reviewed_offset_moves_the_built_plate(assembly):
    answer = _placement_answer_for(assembly)
    # A deliberately small move that remains a genuine contact; a larger move is also
    # refused by the existing 7K/7L contact checks, which is the correct fail-closed result.
    delta = (1.0, 1.0, 1.0)
    moved = [dict(entry) for entry in answer]
    for entry in moved:
        entry["offset_mm"] = [
            entry["offset_mm"][index] + delta[index] for index in range(3)]
    original_location = _package_with_placements(answer).supplement.location
    moved_location = {
        **original_location,
        "x": original_location["x"] + delta[0],
        "y": original_location["y"] + delta[1],
        "z": original_location["z"] + delta[2],
    }
    result = _pipeline(_package_with_placements(moved, location=moved_location))

    assert result.automation_gate_result.decision == AUTOMATION_DECISION_AUTO
    built_location = result.reviewed_assembly.location
    assert abs(built_location.x - (original_location["x"] + delta[0])) \
        <= ATTACHMENT_PLACEMENT_TOLERANCE_MM
    assert abs(built_location.y - (original_location["y"] + delta[1])) \
        <= ATTACHMENT_PLACEMENT_TOLERANCE_MM
    assert abs(built_location.z - (original_location["z"] + delta[2])) \
        <= ATTACHMENT_PLACEMENT_TOLERANCE_MM


# ======================================================================================
# 2. Multiple members must state ONE frame and ONE transform.
# ======================================================================================
def test_multiple_members_must_state_one_transform(assembly):
    answer = [dict(entry) for entry in _placement_answer_for(assembly)]
    answer[0]["offset_mm"] = [value + 10.0 for value in answer[0]["offset_mm"]]
    result = _pipeline(_package_with_placements(answer))

    assert result.automation_gate_result.decision == AUTOMATION_DECISION_REVIEW
    assert result.validation_failure is not None
    assert result.validation_failure.error_code == ATTACHMENT_PLACEMENT_ERROR_CODE
    assert "ONE connection transform" in result.validation_failure.message
    assert result.reviewed_assembly is None


def test_a_stale_reviewed_location_cannot_overrule_the_placement(assembly):
    answer = _placement_answer_for(assembly)
    moved = [dict(entry) for entry in answer]
    for entry in moved:
        entry["offset_mm"] = [value + 15.0 for value in entry["offset_mm"]]
    # The separate reviewed location is deliberately left stale.
    result = _pipeline(_package_with_placements(moved))

    assert result.automation_gate_result.decision == AUTOMATION_DECISION_REVIEW
    assert result.validation_failure is not None
    assert result.validation_failure.error_code == ATTACHMENT_PLACEMENT_ERROR_CODE
    assert "disagrees with the reviewed ConnectionLocation" in \
        result.validation_failure.message
    assert result.reviewed_assembly is None


def test_rotations_must_agree_across_members(assembly):
    answer = [dict(entry) for entry in _placement_answer_for(assembly)]
    answer[0]["rotation_deg"] = [0.0, 0.0, 90.0]
    result = _pipeline(_package_with_placements(answer))
    assert result.validation_failure is not None
    assert result.validation_failure.error_code == ATTACHMENT_PLACEMENT_ERROR_CODE
    assert "orientation" in result.validation_failure.message.lower()


def test_the_derived_orientation_comes_from_the_placements(assembly):
    answer = [dict(entry) for entry in _placement_answer_for(assembly)]
    for entry in answer:
        entry["rotation_deg"] = [0.0, 0.0, 30.0]
    derived = derive_connection_transform_from_placements(
        attachment_placements_from_answer(answer),
        placed_members=(assembly.member_a, assembly.member_b),
        attachments=(assembly.attachment_a, assembly.attachment_b),
    )
    assert derived.established
    assert derived.rotation_deg == (0.0, 0.0, 30.0)


def test_the_derived_transform_is_the_one_placement_authority(assembly):
    answer = _placement_answer_for(assembly)
    placements = attachment_placements_from_answer(answer)
    derived = derive_connection_transform_from_placements(
        placements,
        placed_members=(assembly.member_a, assembly.member_b),
        attachments=(assembly.attachment_a, assembly.attachment_b),
    )
    assert derived.established
    expected = _expected_transform(assembly, answer)
    assert all(
        abs(derived.translation_mm[axis] - expected[0][axis])
        <= ATTACHMENT_PLACEMENT_TOLERANCE_MM for axis in range(3))
    assert derived.rotation_deg == (0.0, 0.0, 0.0)


# ======================================================================================
# 3. Valid placement -> reconstructed requirement -> rerun -> verified drawing.
# ======================================================================================
def test_valid_placement_survives_reconstruction_and_verifies_the_drawing(
        tmp_path, assembly):
    workflow = _workflow(_required_package())
    task = _placement_task(workflow)
    answer = _placement_answer_for(assembly)
    resolution = HumanResolution(
        task.task_id, task.task_type, task.answer_type,
        answer, "SYNTHETIC M61 placement evidence",
    )
    resolved = resolve_project_connection(
        workflow,
        package_id="RP-0001",
        resolutions=[resolution],
        output_dir=str(tmp_path),
    )
    state = resolved.connections[0]
    assert state.decision == AUTOMATION_DECISION_AUTO
    assert state.output_status == OUTPUT_STATUS_GENERATED
    assert state.verification_status == VERIFICATION_STATUS_VERIFIED
    assert state.generated_files
    for filename in state.generated_files:
        assert (tmp_path / filename).exists() or Path(filename).exists()

    # The requirement is still recorded after the answer, and a fresh derivation recovers it.
    snapshot = _snapshot(resolved, previous_revision=0)
    assert attachment_placement_required_package_ids((snapshot,)) == ("RP-0001",)
    placement_rows = [
        row for row in snapshot.items[0].tasks
        if row["task_type"] == TASK_SELECT_ATTACHMENT_PLACEMENT
    ]
    assert len(placement_rows) == 1
    assert placement_rows[0]["status"] == STATUS_RESOLVED

    # Rerun and paired re-obtain consume the same rebuilt package and agree.
    rerun = resolved.connection_records[0].rerun_outcome
    paired = evaluate_reviewed_connection_for_automation(
        rerun.rebuilt_package,
        member_rows=_member_rows(),
        member_placements=_member_placements(),
        section_matcher=make_multi_member_matcher(),
    )
    assert rerun.decision == paired.automation_gate_result.decision == AUTOMATION_DECISION_AUTO
    assert rerun.rebuilt_package.attachment_placement_required is True
    assert rerun.rebuilt_package.supplement.attachment_placements


def test_a_missing_required_placement_blocks_before_geometry():
    package = _required_package()
    result = _pipeline(package)
    assert result.automation_gate_result.decision == AUTOMATION_DECISION_REVIEW
    assert AUTOMATION_BLOCKER_ATTACHMENT_PLACEMENT in {
        blocker.code for blocker in result.automation_gate_result.blockers}
    assert result.reviewed_assembly is None
    assert result.validation_failure.error_code == ATTACHMENT_PLACEMENT_ERROR_CODE


# ======================================================================================
# 4. No AI-extracted placement and no real CL004 value.
# ======================================================================================
def test_an_ai_extracted_placement_is_not_a_reviewed_placement(assembly):
    answer = _placement_answer_for(assembly)
    answer[0]["provenance"] = "HUMAN_SUPPLEMENTED"   # a server-owned field
    from app.cad_engine.attachment_placement import AttachmentPlacementError
    with pytest.raises(AttachmentPlacementError):
        attachment_placements_from_answer(answer)

    # The record type itself refuses an AI provenance outright.
    concrete = attachment_placements_from_answer(
        _placement_answer_for(assembly))[0]
    with pytest.raises(AttachmentPlacementError):
        AttachmentPlacement(
            member_mark=concrete.member_mark,
            surface_reference=concrete.surface_reference,
            plate_face_reference=concrete.plate_face_reference,
            frame_id=concrete.frame_id,
            offset_mm=concrete.offset_mm,
            rotation_deg=concrete.rotation_deg,
            source_citation=concrete.source_citation,
            provenance="AI_EXTRACTED",
        )


def test_the_synthetic_fixture_contains_no_real_cl004_decision():
    answer = _placement_answer_for(_build_primary_assembly()[0])
    assert all("SYNTHETIC" in entry["source_citation"] for entry in answer)
    assert all(entry["member_mark"] in {"REAL-UB-CAD-001", "L2"} for entry in answer)
