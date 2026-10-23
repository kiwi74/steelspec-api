"""M59 — EXPLICIT REVIEWED ATTACHMENT PLACEMENT AND ORIENTATION.

WHAT THIS PROVES
================
The reviewed connection workflow can now receive an explicit per-member
attachment placement — offset from the member's resolved attachment face to the
connection plate's local origin, plus the connection reference frame's rotation —
in a declared project frame. The record is human-owned, shape/unit/frame/member
validated, checked against the ACTUAL placement transform and plate interface,
and blocks geometry when required and absent.

All geometry, decisions and values here are SYNTHETIC test fixtures. No real
Selby or A006 decision is made or recorded; the CL004-to-PL008 limitation is
used only as the named engineering gap the mechanism must not infer around.
"""
from __future__ import annotations

import dataclasses

import pytest

from app.cad_engine.attachment_placement import (
    ATTACHMENT_PLACEMENT_TOLERANCE_MM,
    ATTACHMENT_ROTATION_TOLERANCE_DEG,
    PLATE_FACE_HI,
    PLATE_FACE_LO,
    SURFACE_REFERENCES,
    AttachmentPlacement,
    AttachmentPlacementError,
    attachment_placement_problems,
    attachment_placements_from_answer,
    bind_attachment_placement_answer_to_current_frame,
)
from app.cad_engine.attachment_placement_geometry import (
    attachment_placement_geometry_problems,
)
from app.cad_engine.automation_gate import (
    AUTOMATION_BLOCKER_ATTACHMENT_PLACEMENT,
    AUTOMATION_DECISION_AUTO,
    AUTOMATION_DECISION_REVIEW,
    evaluate_automation_gate,
)
from app.cad_engine.automation_pipeline import (
    ATTACHMENT_PLACEMENT_ERROR_CODE,
    PIPELINE_STAGE_ATTACHMENTS,
    evaluate_reviewed_connection_for_automation,
)
from app.cad_engine.connection_geometry_consistency import (
    GEOMETRIC_ALIGNMENT_TOLERANCE_MM,
)
from app.cad_engine.connection_interface_consistency import (
    NORMAL_CONSISTENCY_TOLERANCE,
)
from app.cad_engine.connection_review_package import (
    build_reviewed_connection_specification,
    create_review_package,
)
from app.cad_engine.connections import SUPPORTED_CONNECTION_POSITIONS
from app.cad_engine.exception_resolution import (
    ANSWER_ATTACHMENT_PLACEMENT_VALUE,
    STATUS_OPEN,
    TASK_SELECT_ATTACHMENT_PLACEMENT,
    HumanResolution,
    apply_human_resolution,
    build_exception_resolution_package,
    build_resolved_supplement,
)
from app.cad_engine.member_positions import MAX_ROTATION_DEG, MAX_TRANSLATION_MM
from app.cad_engine.reviewed_connection_specification import (
    PROVENANCE_AI_EXTRACTED,
    PROVENANCE_HUMAN_SUPPLEMENTED,
    ReviewedConnectionSpecification,
    check_reviewed_connection_specification_completeness,
)
from app.cad_engine.resolution_rerun import rerun_connection_after_resolutions
from tests.test_automation_gate import _reviewed_package
from tests.test_exception_resolution import _tasks
from tests.test_project_automation import _collection, _evaluate, _member_placements, _member_rows
from tests.test_real_multi_member_cad import make_multi_member_matcher
from tests.test_reviewed_connection_assembly import _build_primary_assembly

FRAME_ID = "FRAME-M59-SYNTHETIC"
REVIEW_REVISION = 2


# ======================================================================================
# Synthetic fixture: every value is derived from the ACTUAL built fixture, never guessed.
# ======================================================================================
@pytest.fixture(scope="module")
def assembly():
    return _build_primary_assembly()[0]


def _placement_answer_for(assembly) -> list[dict]:
    """The complete placement the reviewer would state for this exact built assembly.

    The offset is computed from the real face centroid and the reviewed location
    ONLY so the test can construct a consistent synthetic answer. It is not an
    inference performed by the product: the reviewer supplies these numbers.
    """
    location = assembly.location
    plate = assembly.connection_geometry.plate
    lo_face = plate.faces("<Z").vals()[0]
    hi_face = plate.faces(">Z").vals()[0]
    pairs = (
        (assembly.member_a, assembly.attachment_a,
         assembly.resolved_surfaces.member_a_face),
        (assembly.member_b, assembly.attachment_b,
         assembly.resolved_surfaces.member_b_face),
    )
    answer: list[dict] = []
    for member, attachment, face in pairs:
        centre = face.Center()
        offset = [
            round(float(location.x) - float(centre.x), 9),
            round(float(location.y) - float(centre.y), 9),
            round(float(location.z) - float(centre.z), 9),
        ]
        normal = face.normalAt()
        plate_face = (
            PLATE_FACE_LO
            if normal.dot(lo_face.normalAt()) <= normal.dot(hi_face.normalAt())
            else PLATE_FACE_HI
        )
        answer.append({
            "member_mark": member.mark,
            "surface_reference": attachment.surface_reference,
            "plate_face_reference": plate_face,
            "frame_id": FRAME_ID,
            "offset_mm": offset,
            "rotation_deg": [
                float(location.rotation_x),
                float(location.rotation_y),
                float(location.rotation_z),
            ],
            "source_citation": (
                "SYNTHETIC M59 citation: fixture geometry, not a real source dimension"),
            "source_page": 1,
        })
    return answer


def _required_package():
    return dataclasses.replace(_reviewed_package(), attachment_placement_required=True)


def _required_collection(package=None):
    return _collection(_required_package() if package is None else package)


def _rebuilt_with_placement(package, answer, *, evidence="SYNTHETIC M59 evidence"):
    """Package + its 7AC placement answer -> the resolved supplement (the existing path)."""
    result = _evaluate(_required_collection(package))
    exception = build_exception_resolution_package(
        result, _required_collection(package), member_rows=_member_rows(),
    )
    task = _tasks(exception.connection_tasks[0])[TASK_SELECT_ATTACHMENT_PLACEMENT]
    assert task.status == STATUS_OPEN
    assert task.answer_type == ANSWER_ATTACHMENT_PLACEMENT_VALUE
    resolved = apply_human_resolution(
        exception, HumanResolution(
            task.task_id, task.task_type, task.answer_type, answer, evidence))
    group = resolved.connection_tasks[0]
    supplement = build_resolved_supplement(package, [
        task.resolution for task in group.tasks if task.resolution is not None])
    return supplement, group


# ======================================================================================
# 1. The vocabulary/bounds re-use the existing owners (pure-module pins).
# ======================================================================================
def test_the_pure_record_pins_the_existing_vocabulary_and_bounds():
    assert SURFACE_REFERENCES == SUPPORTED_CONNECTION_POSITIONS
    assert MAX_TRANSLATION_MM == 1_000_000_000.0
    assert MAX_ROTATION_DEG == 360.0
    assert ATTACHMENT_PLACEMENT_TOLERANCE_MM == GEOMETRIC_ALIGNMENT_TOLERANCE_MM
    assert NORMAL_CONSISTENCY_TOLERANCE == 0.01
    assert ATTACHMENT_ROTATION_TOLERANCE_DEG == 1e-6


# ======================================================================================
# 2. A complete synthetic placement generates the expected transform.
# ======================================================================================
def test_a_complete_placement_generates_the_expected_transform(assembly):
    answer = _placement_answer_for(assembly)
    placements = attachment_placements_from_answer(answer)

    assert {placement.member_mark for placement in placements} == {
        assembly.member_a.mark, assembly.member_b.mark}
    assert all(placement.provenance == PROVENANCE_HUMAN_SUPPLEMENTED
               for placement in placements)
    assert attachment_placement_problems(
        placements,
        connected_members=assembly.connection.connected_members,
        location={"rotation_x": assembly.location.rotation_x,
                  "rotation_y": assembly.location.rotation_y,
                  "rotation_z": assembly.location.rotation_z},
    ) == ()
    assert attachment_placement_geometry_problems(
        placements,
        placed_members=(assembly.member_a, assembly.member_b),
        attachments=(assembly.attachment_a, assembly.attachment_b),
        connection_location=assembly.location,
        plate=assembly.connection_geometry.plate,
    ) == ()

    # The stated transform maps the face centroid to the connection reference origin.
    faces = {
        assembly.member_a.mark: assembly.resolved_surfaces.member_a_face,
        assembly.member_b.mark: assembly.resolved_surfaces.member_b_face,
    }
    target = (assembly.location.x, assembly.location.y, assembly.location.z)
    for placement in placements:
        centre = faces[placement.member_mark].Center()
        moved = (
            float(centre.x) + placement.offset_mm[0],
            float(centre.y) + placement.offset_mm[1],
            float(centre.z) + placement.offset_mm[2],
        )
        assert all(abs(moved[i] - target[i]) <= 1e-9 for i in range(3))


# ======================================================================================
# 3. Missing offset / orientation / frame / mating reference blocks.
# ======================================================================================
@pytest.mark.parametrize("missing", [
    "offset_mm", "rotation_deg", "frame_id", "plate_face_reference",
    "surface_reference", "source_citation",
])
def test_a_missing_placement_field_is_refused(assembly, missing):
    answer = _placement_answer_for(assembly)
    del answer[0][missing]
    with pytest.raises(AttachmentPlacementError) as refused:
        attachment_placements_from_answer(answer)
    assert missing in str(refused.value)


def test_a_missing_member_coverage_is_refused(assembly):
    answer = _placement_answer_for(assembly)[:1]
    problems = attachment_placement_problems(
        attachment_placements_from_answer(answer),
        connected_members=assembly.connection.connected_members,
    )
    assert any("no attachment placement" in problem for problem in problems)


def test_an_empty_placement_list_is_refused(assembly):
    with pytest.raises(AttachmentPlacementError):
        attachment_placements_from_answer([])


# ======================================================================================
# 4. Invalid values, units, rotations and member references are refused.
# ======================================================================================
@pytest.mark.parametrize("field,value", [
    ("offset_mm", [0.0, 0.0]),
    ("offset_mm", [True, 0.0, 0.0]),
    ("offset_mm", [float("nan"), 0.0, 0.0]),
    ("offset_mm", [float("inf"), 0.0, 0.0]),
    ("offset_mm", [MAX_TRANSLATION_MM * 2, 0.0, 0.0]),
    ("rotation_deg", [0.0, 0.0]),
    ("rotation_deg", [False, 0.0, 0.0]),
    ("rotation_deg", [0.0, 0.0, MAX_ROTATION_DEG * 2]),
    ("surface_reference", "SIDE"),
    ("plate_face_reference", "MIDDLE"),
])
def test_invalid_placement_values_are_refused(assembly, field, value):
    answer = _placement_answer_for(assembly)
    answer[0][field] = value
    with pytest.raises(AttachmentPlacementError):
        attachment_placements_from_answer(answer)


def test_a_client_chosen_provenance_is_refused(assembly):
    answer = _placement_answer_for(assembly)
    answer[0]["provenance"] = PROVENANCE_HUMAN_SUPPLEMENTED
    with pytest.raises(AttachmentPlacementError) as refused:
        attachment_placements_from_answer(answer)
    assert "server-owned" in str(refused.value)


def test_a_duplicate_or_unknown_member_is_refused(assembly):
    answer = _placement_answer_for(assembly)
    duplicate = list(answer) + [dict(answer[0])]
    with pytest.raises(AttachmentPlacementError) as refused:
        attachment_placements_from_answer(duplicate)
    assert "more than one" in str(refused.value)

    unknown = [dict(entry) for entry in answer]
    unknown[0]["member_mark"] = "NOT-A-MEMBER"
    problems = attachment_placement_problems(
        attachment_placements_from_answer(unknown),
        connected_members=assembly.connection.connected_members,
    )
    assert any("not among this connection" in problem for problem in problems)


# ======================================================================================
# 5. Frame and rotation consistency.
# ======================================================================================
def test_a_stale_or_mixed_frame_is_refused(assembly):
    answer = _placement_answer_for(assembly)
    answer[0]["frame_id"] = "FRAME-OTHER"
    problems = attachment_placement_problems(
        attachment_placements_from_answer(answer),
        connected_members=assembly.connection.connected_members,
    )
    assert any("different coordinate frames" in problem for problem in problems)

    bound, refusal = bind_attachment_placement_answer_to_current_frame(
        _placement_answer_for(assembly), current_frame_id="FRAME-OTHER")
    assert bound is None and "frame" in refusal

    bound, refusal = bind_attachment_placement_answer_to_current_frame(
        _placement_answer_for(assembly), current_frame_id=None)
    assert bound is None and "no ONE coordinate frame" in refusal


def test_a_mismatched_rotation_is_refused(assembly):
    answer = _placement_answer_for(assembly)
    answer[0]["rotation_deg"] = [
        float(assembly.location.rotation_x) + 90.0,
        float(assembly.location.rotation_y),
        float(assembly.location.rotation_z),
    ]
    problems = attachment_placement_problems(
        attachment_placements_from_answer(answer),
        connected_members=assembly.connection.connected_members,
        location={
            "rotation_x": assembly.location.rotation_x,
            "rotation_y": assembly.location.rotation_y,
            "rotation_z": assembly.location.rotation_z,
        },
    )
    assert any("does not match the reviewed connection location rotation" in problem
               for problem in problems)


def test_an_offset_that_disagrees_with_the_built_geometry_is_refused(assembly):
    answer = _placement_answer_for(assembly)
    answer[0]["offset_mm"] = [
        value + 25.0 for value in answer[0]["offset_mm"]]
    problems = attachment_placement_geometry_problems(
        attachment_placements_from_answer(answer),
        placed_members=(assembly.member_a, assembly.member_b),
        attachments=(assembly.attachment_a, assembly.attachment_b),
        connection_location=assembly.location,
        plate=assembly.connection_geometry.plate,
    )
    assert any("offset_mm" in problem and "not repositioned" in problem
               for problem in problems)


def test_a_wrong_plate_face_reference_is_refused(assembly):
    answer = _placement_answer_for(assembly)
    for entry in answer:
        entry["plate_face_reference"] = (
            PLATE_FACE_HI if entry["plate_face_reference"] == PLATE_FACE_LO
            else PLATE_FACE_LO)
    problems = attachment_placement_geometry_problems(
        attachment_placements_from_answer(answer),
        placed_members=(assembly.member_a, assembly.member_b),
        attachments=(assembly.attachment_a, assembly.attachment_b),
        connection_location=assembly.location,
        plate=assembly.connection_geometry.plate,
    )
    assert any("does not oppose" in problem for problem in problems)


# ======================================================================================
# 6. The gate blocks a required-but-missing placement, before geometry.
# ======================================================================================
def test_the_review_task_requests_the_complete_placement():
    package = _required_package()
    result = _evaluate(_required_collection(package))
    exception = build_exception_resolution_package(
        result, _required_collection(package), member_rows=_member_rows())
    task = _tasks(exception.connection_tasks[0])[TASK_SELECT_ATTACHMENT_PLACEMENT]

    assert task.answer_type == ANSWER_ATTACHMENT_PLACEMENT_VALUE
    assert task.blocker_codes == (AUTOMATION_BLOCKER_ATTACHMENT_PLACEMENT,)
    assert task.current_ai_value is None          # there is no AI path to this record
    for name in (
        "member_mark", "surface_reference", "plate_face_reference", "frame_id",
        "offset_mm", "rotation_deg", "source_citation",
    ):
        assert name in task.evidence_requirement
    assert "never defaulted to zero" in task.evidence_requirement


def test_a_supplied_but_incomplete_placement_blocks_without_a_requirement():
    package = _reviewed_package()
    supplement = dataclasses.replace(
        package.supplement,
        attachment_placements=({"member_mark": "REAL-UB-CAD-001"},),
    )
    package = dataclasses.replace(package, supplement=supplement)
    result = evaluate_automation_gate(package, validation_passed=True)
    assert result.decision == AUTOMATION_DECISION_REVIEW
    assert AUTOMATION_BLOCKER_ATTACHMENT_PLACEMENT in {
        blocker.code for blocker in result.blockers}
    assert "supplied but is not usable" in " ".join(
        blocker.message for blocker in result.blockers).lower()


def test_the_gate_blocks_a_required_but_missing_placement():
    package = _required_package()
    result = evaluate_automation_gate(package, validation_passed=True)
    assert result.decision == AUTOMATION_DECISION_REVIEW
    assert AUTOMATION_BLOCKER_ATTACHMENT_PLACEMENT in {
        blocker.code for blocker in result.blockers}
    assert "no offset is defaulted to zero" in " ".join(
        blocker.message for blocker in result.blockers).lower()


def test_the_pipeline_blocks_before_any_geometry_when_placement_is_required():
    package = _required_package()
    result = evaluate_reviewed_connection_for_automation(
        package,
        member_rows=_member_rows(),
        member_placements=_member_placements(),
        section_matcher=make_multi_member_matcher(),
    )
    assert result.automation_gate_result.decision == AUTOMATION_DECISION_REVIEW
    assert result.validation_passed is False
    assert result.reviewed_assembly is None          # stopped before geometry
    assert result.validation_failure is not None
    assert result.validation_failure.stage == PIPELINE_STAGE_ATTACHMENTS
    assert result.validation_failure.error_code == ATTACHMENT_PLACEMENT_ERROR_CODE
    assert "No explicit attachment placement is recorded" in \
        result.validation_failure.message
    assert result.attachment_placements == ()


def test_the_gate_accepts_a_complete_placement(assembly):
    package = dataclasses.replace(_reviewed_package(), attachment_placement_required=True)
    answer = _placement_answer_for(assembly)
    supplement = dataclasses.replace(
        package.supplement,
        attachment_placements=tuple(dict(entry) for entry in answer),
    )
    package = dataclasses.replace(package, supplement=supplement)
    result = evaluate_automation_gate(package, validation_passed=True)
    assert result.decision == AUTOMATION_DECISION_AUTO
    assert result.blockers == ()


# ======================================================================================
# 7. Human-supplemented values stay distinguishable from AI-extracted values.
# ======================================================================================
def test_placement_provenance_is_human_and_the_extraction_is_untouched(assembly):
    package = _required_package()
    answer = _placement_answer_for(assembly)
    supplement, group = _rebuilt_with_placement(package, answer)

    assert supplement.attachment_placements
    assert all(entry["member_mark"] for entry in supplement.attachment_placements)
    built = create_review_package(package.extraction, supplement)
    spec = build_reviewed_connection_specification(built)
    assert spec.provenance["attachment_placements"] == PROVENANCE_HUMAN_SUPPLEMENTED
    assert spec.attachment_placements == supplement.attachment_placements
    # The original extraction is the same object/content; no placement was written into it.
    assert built.extraction == package.extraction
    assert group.tasks[-1].resolution.answer == tuple(answer)

    # An AI label on this human-only record is refused rather than repaired.
    refused = check_reviewed_connection_specification_completeness(
        ReviewedConnectionSpecification(
            connection_id="SYNTHETIC",
            review_status="approved",
            connected_member_marks=["A", "B"],
            position="END",
            plate={"type": "end_plate", "thickness_mm": 12,
                   "width_mm": 180, "depth_mm": 250},
            holes={"quantity": 4, "diameter_mm": 22,
                   "vertical_spacing_mm": 90, "horizontal_spacing_mm": 170},
            location={"x": 0, "y": 0, "z": 0,
                      "rotation_x": 0, "rotation_y": 0, "rotation_z": 0},
            attachments=[
                {"member_mark": "A", "surface_reference": "END"},
                {"member_mark": "B", "surface_reference": "START"},
            ],
            attachment_placements=list(supplement.attachment_placements),
            provenance={
                "connected_member_marks": PROVENANCE_HUMAN_SUPPLEMENTED,
                "connection_type": PROVENANCE_HUMAN_SUPPLEMENTED,
                "position": PROVENANCE_HUMAN_SUPPLEMENTED,
                "plate": PROVENANCE_HUMAN_SUPPLEMENTED,
                "holes": PROVENANCE_HUMAN_SUPPLEMENTED,
                "location": PROVENANCE_HUMAN_SUPPLEMENTED,
                "attachments": PROVENANCE_HUMAN_SUPPLEMENTED,
                "attachment_placements": PROVENANCE_AI_EXTRACTED,
            },
        )
    )
    assert refused.is_complete is False
    assert "AI_EXTRACTED" in (refused.error or "")


def test_a_resolution_without_evidence_is_refused(assembly):
    package = _required_package()
    result = _evaluate(_required_collection(package))
    exception = build_exception_resolution_package(
        result, _required_collection(package), member_rows=_member_rows())
    task = _tasks(exception.connection_tasks[0])[TASK_SELECT_ATTACHMENT_PLACEMENT]
    with pytest.raises(ValueError) as refused:
        apply_human_resolution(
            exception,
            HumanResolution(task.task_id, task.task_type, task.answer_type,
                            _placement_answer_for(assembly), ""),
        )
    assert "source evidence" in str(refused.value)


# ======================================================================================
# 8. The rerun and the paired re-obtain agree, with the requirement surviving rebuild.
# ======================================================================================
def test_rerun_and_paired_reobtain_use_identical_reviewed_inputs(assembly):
    package = _required_package()
    answer = _placement_answer_for(assembly)
    supplement, group = _rebuilt_with_placement(package, answer)

    rerun = rerun_connection_after_resolutions(
        group, package,
        member_rows=_member_rows(),
        member_placements=_member_placements(),
        section_matcher=make_multi_member_matcher(),
    )
    assert rerun.rebuilt_package.attachment_placement_required is True
    assert rerun.decision == AUTOMATION_DECISION_AUTO
    assert rerun.validation_passed is True
    assert rerun.rebuilt_package.supplement.attachment_placements

    paired = evaluate_reviewed_connection_for_automation(
        rerun.rebuilt_package,
        member_rows=_member_rows(),
        member_placements=_member_placements(),
        section_matcher=make_multi_member_matcher(),
    )
    assert paired.automation_gate_result.decision == rerun.decision
    assert paired.validation_passed == rerun.validation_passed
    assert paired.attachment_placements
    assert {
        (placement.member_mark, placement.offset_mm)
        for placement in paired.attachment_placements
    } == {
        (entry["member_mark"], tuple(entry["offset_mm"]))
        for entry in rerun.rebuilt_package.supplement.attachment_placements
    }


def test_existing_paths_without_a_requirement_are_unchanged():
    package = _reviewed_package()
    assert package.attachment_placement_required is False
    result = evaluate_reviewed_connection_for_automation(
        package,
        member_rows=_member_rows(),
        member_placements=_member_placements(),
        section_matcher=make_multi_member_matcher(),
    )
    assert result.automation_gate_result.decision == AUTOMATION_DECISION_AUTO
    assert result.validation_passed is True
    assert result.attachment_placements == ()


# ======================================================================================
# 9. The real CL004-to-PL008 dimension remains unresolved, never inferred.
# ======================================================================================
def test_a_missing_real_dimension_is_not_inferred():
    """The source's explicit non-dimension stays a blocker; nothing is defaulted."""
    package = _required_package()
    result = evaluate_reviewed_connection_for_automation(
        package,
        member_rows=_member_rows(),
        member_placements=_member_placements(),
        section_matcher=make_multi_member_matcher(),
    )
    failure = result.validation_failure
    assert failure is not None
    assert failure.error_code == ATTACHMENT_PLACEMENT_ERROR_CODE
    # There is no fabricated zero offset, member-centre value or assumed rotation anywhere.
    assert not package.supplement.attachment_placements
    assert result.attachment_placements == ()
    assert "offset" in failure.message.lower()
