"""M62 — PLACEMENT-DERIVED CONNECTION LOCATION.

WHAT THIS PROVES
================
A connection whose attachment placement is explicitly required and completely
reviewed no longer needs a redundant independent `ConnectionLocation`:

  * the review report marks the location as DERIVED_FROM_ATTACHMENT_PLACEMENTS, not
    MISSING and not HUMAN_SUPPLEMENTED;
  * the specification carries `location=None` plus the derivation flag and the exact
    source placements;
  * the 7V completeness gate accepts the derived contract, and the 7AA pipeline derives
    the transform from the actual placed member faces and uses it for the plate;
  * a supplied independent location is still corroboration only — a contradiction blocks;
  * the derived value and its provenance survive the snapshot, rerun and paired re-obtain.

All data is synthetic. No real CL004 offset/orientation is introduced, no fabrication
package is released, and no live database or migration is touched.
"""
from __future__ import annotations

import dataclasses

import pytest

from app.cad_engine.attachment_placement import (
    PROVENANCE_DERIVED_FROM_ATTACHMENT_PLACEMENTS,
    AttachmentPlacementError,
    attachment_placements_from_answer,
)
from app.cad_engine.automation_gate import (
    AUTOMATION_BLOCKER_ATTACHMENT_PLACEMENT,
    AUTOMATION_BLOCKER_LOCATION,
    AUTOMATION_DECISION_AUTO,
    AUTOMATION_DECISION_REVIEW,
    evaluate_automation_gate,
)
from app.cad_engine.automation_pipeline import (
    ATTACHMENT_PLACEMENT_ERROR_CODE,
    evaluate_reviewed_connection_for_automation,
)
from app.cad_engine.connection_review_package import (
    build_review_report,
    build_reviewed_connection_specification,
)
from app.cad_engine.exception_resolution import (
    HumanResolution,
)
from app.cad_engine.reviewed_connection_specification import (
    PROVENANCE_HUMAN_SUPPLEMENTED,
    check_reviewed_connection_specification_completeness,
)
from app.cad_engine.resolution_rerun import rerun_connection_after_resolutions
from app.production_review.project_workflow_resumption import (
    attachment_placement_required_package_ids,
)
from app.cad_engine.project_workflow import resolve_project_connection
from tests.test_project_automation import _member_placements, _member_rows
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


def _package_with_derived_location(answer):
    package = _required_package()
    supplement = dataclasses.replace(
        package.supplement,
        location=None,
        attachment_placements=tuple(dict(entry) for entry in answer),
    )
    return dataclasses.replace(package, supplement=supplement)


def _pipeline(package):
    return evaluate_reviewed_connection_for_automation(
        package,
        member_rows=_member_rows(),
        member_placements=_member_placements(),
        section_matcher=make_multi_member_matcher(),
    )


# ======================================================================================
# 1. No independent location: the derived contract satisfies the location gate.
# ======================================================================================
def test_complete_placements_with_no_location_pass_the_location_gate(assembly):
    package = _package_with_derived_location(_placement_answer_for(assembly))
    report = build_review_report(package)
    spec = build_reviewed_connection_specification(package)
    location_entry = next(entry for entry in report.entries if entry.field == "location")

    assert spec.location is None
    assert spec.location_derived_from_attachment_placements is True
    assert spec.attachment_placement_required is True
    assert spec.provenance["location"] == PROVENANCE_DERIVED_FROM_ATTACHMENT_PLACEMENTS
    assert location_entry.provenance == PROVENANCE_DERIVED_FROM_ATTACHMENT_PLACEMENTS
    assert location_entry.provenance != PROVENANCE_HUMAN_SUPPLEMENTED
    assert location_entry.category == "HUMAN_SUPPLEMENTED"
    assert location_entry.current_value["derived_from"] == "ATTACHMENT_PLACEMENTS"
    assert "location" not in report.missing

    completeness = check_reviewed_connection_specification_completeness(spec)
    assert completeness.is_complete is True
    assert completeness.connection_location is None

    gate = evaluate_automation_gate(package, validation_passed=True)
    assert gate.decision == AUTOMATION_DECISION_AUTO
    assert AUTOMATION_BLOCKER_LOCATION not in {blocker.code for blocker in gate.blockers}

    result = _pipeline(package)
    assert result.automation_gate_result.decision == AUTOMATION_DECISION_AUTO
    assert result.validation_passed is True
    assert result.reviewed_assembly is not None
    assert result.reviewed_assembly.location is not None
    assert result.derived_connection_transform is not None
    assert result.derived_connection_transform.established
    assert result.derived_connection_transform.provenance == \
        PROVENANCE_DERIVED_FROM_ATTACHMENT_PLACEMENTS
    assert result.derived_connection_transform.frame_id == "FRAME-M59-SYNTHETIC"
    assert result.derived_connection_transform.source_placements


# ======================================================================================
# 2. Multiple placements must agree; missing/incomplete/unknown/frame mismatch block.
# ======================================================================================
def test_placements_must_agree_on_one_transform(assembly):
    answer = [dict(entry) for entry in _placement_answer_for(assembly)]
    answer[0]["offset_mm"] = [value + 10.0 for value in answer[0]["offset_mm"]]
    result = _pipeline(_package_with_derived_location(answer))
    assert result.automation_gate_result.decision == AUTOMATION_DECISION_REVIEW
    assert result.validation_failure.error_code == ATTACHMENT_PLACEMENT_ERROR_CODE
    assert result.reviewed_assembly is None


def test_missing_placement_does_not_derive_a_location():
    package = _required_package()
    package = dataclasses.replace(
        package,
        supplement=dataclasses.replace(package.supplement, location=None),
    )
    report = build_review_report(package)
    spec = build_reviewed_connection_specification(package)
    assert spec.location_derived_from_attachment_placements is False
    assert "location" in report.missing
    gate = evaluate_automation_gate(package, validation_passed=True)
    assert AUTOMATION_BLOCKER_LOCATION in {blocker.code for blocker in gate.blockers}
    assert AUTOMATION_BLOCKER_ATTACHMENT_PLACEMENT in {
        blocker.code for blocker in gate.blockers}
    result = _pipeline(package)
    assert result.reviewed_assembly is None


def test_unknown_member_or_frame_mismatch_is_blocked(assembly):
    answer = [dict(entry) for entry in _placement_answer_for(assembly)]
    unknown = [dict(entry) for entry in answer]
    unknown[0]["member_mark"] = "NOT-A-MEMBER"
    result = _pipeline(_package_with_derived_location(unknown))
    assert result.validation_failure is not None
    assert result.validation_failure.error_code == ATTACHMENT_PLACEMENT_ERROR_CODE

    mixed = [dict(entry) for entry in answer]
    mixed[0]["frame_id"] = "FRAME-OTHER"
    result = _pipeline(_package_with_derived_location(mixed))
    assert result.validation_failure is not None
    assert result.validation_failure.error_code == ATTACHMENT_PLACEMENT_ERROR_CODE
    assert "frame" in result.validation_failure.message.lower()


def test_incomplete_placement_provenance_is_refused(assembly):
    answer = _placement_answer_for(assembly)
    broken = [dict(entry) for entry in answer]
    del broken[0]["source_citation"]
    with pytest.raises(AttachmentPlacementError):
        attachment_placements_from_answer(broken)

    # A hand-built spec cannot use the derived label for a placement itself.
    package = _package_with_derived_location(answer)
    spec = build_reviewed_connection_specification(package)
    bad = dataclasses.replace(
        spec,
        provenance={
            **spec.provenance,
            "attachment_placements": PROVENANCE_DERIVED_FROM_ATTACHMENT_PLACEMENTS,
        },
    )
    result = check_reviewed_connection_specification_completeness(bad)
    assert result.is_complete is False
    assert "only valid for the connection location" in (result.error or "")


# ======================================================================================
# 3. A supplied contradictory location remains blocked.
# ======================================================================================
def test_a_contradictory_independent_location_still_blocks(assembly):
    answer = _placement_answer_for(assembly)
    package = _package_with_derived_location(answer)
    # Reintroduce an INDEPENDENT location that disagrees with the placements.
    stale_location = {
        "x": 0.0, "y": 0.0, "z": 3000.0,
        "rotation_x": 0.0, "rotation_y": 0.0, "rotation_z": 0.0,
    }
    package = dataclasses.replace(
        package,
        supplement=dataclasses.replace(package.supplement, location=stale_location),
    )
    spec = build_reviewed_connection_specification(package)
    assert spec.location_derived_from_attachment_placements is False
    result = _pipeline(package)
    assert result.automation_gate_result.decision == AUTOMATION_DECISION_REVIEW
    assert result.validation_failure is not None
    assert result.validation_failure.error_code == ATTACHMENT_PLACEMENT_ERROR_CODE
    assert "disagrees with the reviewed ConnectionLocation" in \
        result.validation_failure.message


# ======================================================================================
# 4. The derived value/provenance survives the snapshot, rerun and paired re-obtain.
# ======================================================================================
def test_derived_location_survives_snapshot_and_rerun(assembly):
    package = _package_with_derived_location(_placement_answer_for(assembly))
    workflow = _workflow(package)
    snapshot = _snapshot(workflow)

    assert attachment_placement_required_package_ids((snapshot,)) == ("RP-0001",)
    location_entry = next(
        entry for entry in snapshot.items[0].provenance.items()
        if entry[0] == "location"
    )
    assert location_entry[1] == PROVENANCE_DERIVED_FROM_ATTACHMENT_PLACEMENTS

    group = workflow._exception_package.connection_tasks[0]
    rerun = rerun_connection_after_resolutions(
        group, package,
        member_rows=_member_rows(),
        member_placements=_member_placements(),
        section_matcher=make_multi_member_matcher(),
    )
    assert rerun.rebuilt_package.attachment_placement_required is True
    assert rerun.rebuilt_package.supplement.location is None
    assert rerun.rebuilt_package.supplement.attachment_placements
    assert rerun.decision == AUTOMATION_DECISION_AUTO

    paired = evaluate_reviewed_connection_for_automation(
        rerun.rebuilt_package,
        member_rows=_member_rows(),
        member_placements=_member_placements(),
        section_matcher=make_multi_member_matcher(),
    )
    assert paired.automation_gate_result.decision == rerun.decision
    assert paired.derived_connection_transform.established
    assert paired.derived_connection_transform.provenance == \
        PROVENANCE_DERIVED_FROM_ATTACHMENT_PLACEMENTS


def test_derived_location_resolves_to_a_verified_drawing(tmp_path, assembly):
    # The natural workflow: the connection explicitly requires placement, has NO independent
    # location and NO placement yet. The location task is not offered; the reviewer answers
    # the placement task; the rerun derives the location and the drawing verifies.
    package = _required_package()
    package = dataclasses.replace(
        package,
        supplement=dataclasses.replace(package.supplement, location=None),
    )
    workflow = _workflow(package)
    assert not any(
        task.task_type == "PROVIDE_LOCATION"
        for task in workflow._exception_package.connection_tasks[0].tasks
    )
    task = _placement_task(workflow)
    resolution = HumanResolution(
        task.task_id, task.task_type, task.answer_type,
        _placement_answer_for(assembly), "SYNTHETIC M62 placement evidence",
    )
    resolved = resolve_project_connection(
        workflow,
        package_id="RP-0001",
        resolutions=[resolution],
        output_dir=str(tmp_path),
    )
    state = resolved.connections[0]
    assert state.decision == AUTOMATION_DECISION_AUTO
    assert state.output_status == "GENERATED"
    assert state.verification_status == "VERIFIED"


# ======================================================================================
# 5. Existing paths and the synthetic CL004-style limit.
# ======================================================================================
def test_an_independently_located_connection_is_unchanged(assembly):
    package = _required_package()
    supplement = dataclasses.replace(
        package.supplement,
        attachment_placements=tuple(dict(entry) for entry in _placement_answer_for(assembly)),
    )
    package = dataclasses.replace(package, supplement=supplement)
    spec = build_reviewed_connection_specification(package)
    assert spec.location_derived_from_attachment_placements is False
    assert spec.provenance["location"] == PROVENANCE_HUMAN_SUPPLEMENTED
    result = _pipeline(package)
    assert result.automation_gate_result.decision == AUTOMATION_DECISION_AUTO


def test_no_real_cl004_value_is_introduced(assembly):
    answer = _placement_answer_for(assembly)
    assert all("SYNTHETIC" in entry["source_citation"] for entry in answer)
    assert all(entry["member_mark"] in {"REAL-UB-CAD-001", "L2"} for entry in answer)
    package = _package_with_derived_location(answer)
    assert package.supplement.location is None
