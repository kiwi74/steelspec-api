"""MILESTONE 25 — SARSFIELD A-A / PL062 FAIL-CLOSED REVIEW PROOF.

WHAT THIS PROVES
================
The existing human-reviewed workflow is used on the source's VIEW A-A candidate exactly as
captured. The source does not establish the plate classification, plate dimensions, hole
interpretation, position, attachment or project-space location those workflows require, so:

  * A-A remains REVIEW and is never dispatched or verified;
  * PL062 is never generated as a single-part sheet;
  * the PL062 material row is recorded verbatim (90X10FL / 300+ / 160 / 1 / 1.1 kg) with
    NO area, and its grade conflict with `STEEL GRADE 450` stays unresolved;
  * `1 x 26` and `81` are not converted into hole/bolt values;
  * the scoped B-B package keeps its verified overall-elevation view and remains missing
    A-A and PL062.

Every missing decision is named by the existing exception-resolution contract; this file
invents none of them.
"""
from __future__ import annotations

import dataclasses
import json
import os

os.environ.setdefault(
    "SUPABASE_URL", "https://sarsfield-002-aa.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "sarsfield-002-aa-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.accuracy.sarsfield_002_inventory import (  # noqa: E402
    NOTES,
    SARSFIELD_002_INVENTORY,
    SARSFIELD_002_REV_2_ISSUE,
    SARSFIELD_002_UNRESOLVED_ITEMS,
    SOURCE_ROWS,
)
from app.cad_engine.errors import GeometryValidationError  # noqa: E402
from app.cad_engine.exception_resolution import (  # noqa: E402
    TASK_COMPLETE_REVIEW,
    TASK_CONFIRM_AI_VALUES,
    TASK_PROVIDE_CONNECTION_IDENTITY,
    TASK_PROVIDE_HOLE_DIAMETER,
    TASK_PROVIDE_LOCATION,
    TASK_PROVIDE_PLATE,
    TASK_REVIEW_MEMBER_VALUES,
    TASK_REVIEW_SPECIFICATION,
    TASK_REVIEW_VALIDATION,
    TASK_SELECT_ATTACHMENT,
    TASK_SELECT_POSITION,
    build_exception_resolution_package,
)
from app.cad_engine.fabrication_package import build_fabrication_package  # noqa: E402
from app.cad_engine.package_coverage import (  # noqa: E402
    COVERED,
    MISSING,
    evaluate_package_coverage,
)
from app.cad_engine.production_acceptance import accept_production_job  # noqa: E402
from app.cad_engine.project_automation import evaluate_project_for_automation  # noqa: E402
from app.cad_engine.project_connection_review import (  # noqa: E402
    create_project_connection_collection,
)
from app.cad_engine.project_coverage import (  # noqa: E402
    ProjectCoverageEvidence,
    ProjectPackageEvidence,
    evaluate_project_coverage,
)
from app.cad_engine.project_extraction_intake import intake_page_extractions  # noqa: E402
from app.cad_engine.project_fabricator_acceptance import (  # noqa: E402
    BLOCKED_MISSING_DELIVERABLES,
    evaluate_project_fabricator_acceptance,
)
from app.cad_engine.real_member_adapter import real_member_to_validated_member  # noqa: E402
import app.cad_engine.project_workflow as workflow_module  # noqa: E402
from app.drawing_generator.material_list import format_area_m2  # noqa: E402
from app.drawing_generator.sarsfield_002_assembly_views import (  # noqa: E402
    build_sarsfield_002_views,
)
from tests.test_real_world_milestone16_project_coverage import (  # noqa: E402
    _sarsfield_inventory,
    _sarsfield_source_set,
)
from tests.test_real_world_sarsfield_002_package import (  # noqa: E402
    MEMBER_ROWS,
    PROJECT,
    SARSFIELD_SOURCE_MATERIAL_LIST,
    SOURCE_DRAWING,
    _build as _build_sarsfield,
    _page,
)

PL062_ROW = {
    "mark": "PL062",
    "section_name": "90X10FL",
    "section_name_raw": "90X10FL",
    "section_family": "FL",
    "length_mm": 160,
    "grade": "300+",
    "quantity": 1,
    "review_status": "review_required",
    "source_page": 2,
    "source_drawing_id": SOURCE_DRAWING,
}


class _Matcher:
    """Only the two source sections named by the A-A member rows."""

    SECTIONS = {
        "89X6.0SHS": {
            "name": "89X6.0SHS", "family": "SHS", "depth": 89.0, "width": 89.0,
            "thickness": 6.0, "weight_per_metre": 14.7,
        },
        "90X10FL": {
            "name": "90X10FL", "family": "FL", "width": 90.0, "thickness": 10.0,
        },
    }

    def match(self, raw_name):
        return self.SECTIONS.get((raw_name or "").strip().upper())


@dataclasses.dataclass(frozen=True)
class _Preflight:
    page: dict
    aa_entry: dict
    rows: dict
    initial: object
    exception: object
    workflow: object
    acceptance: object
    package: object


@pytest.fixture(scope="module")
def preflight(tmp_path_factory):
    page = _page()
    marks = tuple(member["mark"] for member in page["raw_members"])
    aa = next(
        connection for connection in page["raw_connections"]
        if connection["detail_reference"] == "VIEW A-A")
    entry = {
        **aa,
        "page_num": 2,
        "source_drawing_number": page.get("drawing_number"),
        "source_revision": page.get("revision"),
    }
    full = intake_page_extractions(
        [page], project_id=PROJECT, source_drawing_id=SOURCE_DRAWING,
        known_member_marks=marks, drawing_set_page_count=51)
    scoped = create_project_connection_collection(
        [entry], project_id=PROJECT, source_drawing_id=SOURCE_DRAWING,
        known_member_marks=marks)
    intake = dataclasses.replace(full, collection=scoped)
    initial = evaluate_project_for_automation(scoped, intake=intake)
    rows = dict(MEMBER_ROWS)
    rows["PL062"] = dict(PL062_ROW)
    exception = build_exception_resolution_package(
        initial, scoped, member_rows=rows)
    # NO placements are supplied: the source does not state them, and starting the workflow
    # must not require inventing them.
    workflow = workflow_module.start_project_workflow(
        scoped, intake=intake, member_rows=rows, member_placements={},
        section_matcher=_Matcher())
    acceptance = accept_production_job(workflow)
    package = build_fabrication_package(
        acceptance, output_dir=tmp_path_factory.mktemp("sarsfield-aa-blocked"))
    return _Preflight(
        page=page, aa_entry=entry, rows=rows, initial=initial,
        exception=exception, workflow=workflow, acceptance=acceptance, package=package)


# ======================================================================================
# 1. Source identity and the captured A-A fields.
# ======================================================================================
def test_the_a_a_source_identity_is_fabs_002_rev_2_page_2(preflight):
    assert preflight.aa_entry["page_num"] == 2
    assert preflight.aa_entry["source_drawing_number"] == "002"
    assert preflight.aa_entry["source_revision"] == "2"
    assert preflight.aa_entry["detail_reference"] == "VIEW A-A"
    assert preflight.aa_entry["connects_members"] == ["002", "PL062"]
    assert preflight.aa_entry["connection_type"] == "welded"
    assert preflight.aa_entry["welds"] == [{"type": "fillet", "size_mm": 6}]
    assert "plates" not in preflight.aa_entry
    assert "bolts" not in preflight.aa_entry


# ======================================================================================
# 2. The existing workflow names every required human decision; none is inferred.
# ======================================================================================
def test_a_a_is_review_and_the_workflow_is_not_dispatchable(preflight):
    outcome = preflight.initial.connection_results[0]
    assert outcome.decision == "REVIEW"
    assert not any(
        result.decision in ("AUTO", "CONFIRM")
        for result in preflight.initial.connection_results)

    connection = preflight.workflow.connections[0]
    assert connection.decision == "REVIEW"
    assert connection.output_status is None
    assert connection.verification_status is None


def test_the_exception_package_names_every_required_human_decision(preflight):
    group = preflight.exception.connection_tasks[0]
    assert [task.task_type for task in group.tasks] == [
        TASK_COMPLETE_REVIEW,
        TASK_SELECT_POSITION,
        TASK_SELECT_ATTACHMENT,
        TASK_CONFIRM_AI_VALUES,
        TASK_PROVIDE_PLATE,
        TASK_PROVIDE_HOLE_DIAMETER,
        TASK_PROVIDE_LOCATION,
        TASK_REVIEW_SPECIFICATION,
        TASK_REVIEW_VALIDATION,
        TASK_PROVIDE_CONNECTION_IDENTITY,
        TASK_REVIEW_MEMBER_VALUES,
    ]
    by_type = {task.task_type: task for task in group.tasks}

    # The source supplies none of these; the workflow shows no AI value for them.
    for task_type in (
        TASK_SELECT_POSITION,
        TASK_SELECT_ATTACHMENT,
        TASK_PROVIDE_PLATE,
        TASK_PROVIDE_HOLE_DIAMETER,
        TASK_PROVIDE_LOCATION,
        TASK_PROVIDE_CONNECTION_IDENTITY,
    ):
        assert by_type[task_type].current_ai_value is None, task_type

    # The only AI value on the connection is the member association, which the reviewer
    # must explicitly confirm or replace.
    assert by_type[TASK_CONFIRM_AI_VALUES].current_ai_value == (
        ("connected_member_marks", ["002", "PL062"]),)
    assert by_type[TASK_REVIEW_MEMBER_VALUES].field_name is None


def test_nothing_is_accepted_or_packaged_from_the_unreviewed_a_a_candidate(preflight):
    assert preflight.acceptance.status == "NOT_ACCEPTED"
    assert preflight.package.status == "BLOCKED"
    assert preflight.package.items == ()
    assert preflight.package.views == ()


# ======================================================================================
# 3. `1 x 26` and `81` are not interpreted as a hole, bolt, or plate dimension.
# ======================================================================================
def test_the_capture_does_not_turn_the_source_annotations_into_geometry(preflight):
    entry_text = json.dumps(preflight.aa_entry)
    assert "1 x 26" not in entry_text
    assert "81" not in entry_text

    # The annotation is preserved as source text in the inventory citation, not converted.
    requirements = {
        item.requirement_id: item
        for item in SARSFIELD_002_INVENTORY.requirements}
    assert "1 x 26" in requirements["sarsfield.connection.view-a-a"].citation

    by_type = {
        task.task_type: task for task in preflight.exception.connection_tasks[0].tasks}
    assert by_type[TASK_PROVIDE_PLATE].current_ai_value is None
    assert by_type[TASK_PROVIDE_HOLE_DIAMETER].current_ai_value is None
    assert "26" not in json.dumps(
        by_type[TASK_PROVIDE_HOLE_DIAMETER].current_ai_value)


# ======================================================================================
# 4. The PL062 material row is recorded verbatim; the grade conflict stays unresolved.
# ======================================================================================
def test_the_pl062_material_row_is_recorded_without_an_area(preflight):
    row = next(item for item in SOURCE_ROWS if item[0] == "PL062")
    assert row == ("PL062", "90X10FL", "300+", 160, 1, 1.1)

    requirements = {
        item.requirement_id: item
        for item in SARSFIELD_002_INVENTORY.requirements}
    assert "'PL062 90X10FL 300+ 160 1 1.1'" in requirements[
        "sarsfield.material-row.pl062"].citation

    material_row = next(
        item for item in SARSFIELD_SOURCE_MATERIAL_LIST.rows
        if item.mark == "PL062")
    assert (material_row.section, material_row.grade, material_row.length_mm,
            material_row.quantity, material_row.source_weight_kg) == (
        "90X10FL", "300+", 160, 1, 1.1)
    assert material_row.area_m2 is None
    assert SARSFIELD_SOURCE_MATERIAL_LIST.total_area_m2 is None
    assert format_area_m2(material_row.area_m2) == "NOT STATED"


def test_the_grade_conflict_remains_visible_and_unresolved(preflight):
    unresolved = {item.item_id: item for item in SARSFIELD_002_UNRESOLVED_ITEMS}
    grade_conflict = unresolved["sarsfield.plate-grade-300plus-vs-450"]
    assert "300+" in grade_conflict.summary
    assert "450" in grade_conflict.summary
    assert "No grade is chosen" in grade_conflict.summary

    material_row = next(
        item for item in SARSFIELD_SOURCE_MATERIAL_LIST.rows
        if item.mark == "PL062")
    assert material_row.grade == "300+"
    assert "STEEL GRADE 450" in NOTES
    # The A-A requirement status and the welded-path limitation are also still recorded.
    assert "sarsfield.view-a-a-welded-path" in unresolved
    assert "sarsfield.hole-diameter-20-vs-22" in unresolved


# ======================================================================================
# 5. The single-part workflow cannot consume the unreviewed PL062 row.
# ======================================================================================
def test_the_unreviewed_pl062_row_cannot_enter_the_single_part_adapter(preflight):
    with pytest.raises(GeometryValidationError, match="review_required"):
        real_member_to_validated_member(preflight.rows["PL062"], _Matcher())


# ======================================================================================
# 6. The scoped package is not rebuilt with A-A/PL062; the overall view is preserved.
# ======================================================================================
@pytest.fixture(scope="module")
def built(tmp_path_factory):
    return _build_sarsfield(
        tmp_path_factory.mktemp("sarsfield-002-aa-package"),
        source_issue=SARSFIELD_002_REV_2_ISSUE,
    )


def test_the_scoped_package_keeps_the_overall_view_and_a_a_pl062_remain_missing(
        built, tmp_path):
    package = build_fabrication_package(
        built.acceptance, output_dir=tmp_path,
        views=build_sarsfield_002_views(),
        required_views=("OVERALL ELEVATION",))
    assert package.status == "READY"
    assert [view.source_view for view in package.views] == ["OVERALL ELEVATION"]
    assert all(item.piece_mark != "PL062" for item in package.items)
    assert all(
        "VIEW-AA" not in f"{item.connection_id} {item.source_filename}".upper()
        for item in package.items)

    coverage = evaluate_package_coverage(package, SARSFIELD_002_INVENTORY)
    assert coverage.by_requirement("sarsfield.view.overall-elevation").status == COVERED
    for requirement_id in (
        "sarsfield.connection.view-a-a",
        "sarsfield.part.pl062",
        "sarsfield.material-row.pl062",
    ):
        assert coverage.by_requirement(requirement_id).status == MISSING

    project = evaluate_project_coverage(
        _sarsfield_source_set(confirmed=True), _sarsfield_inventory(),
        ProjectCoverageEvidence(packages=(
            ProjectPackageEvidence("sarsfield-002", package),)))
    result = evaluate_project_fabricator_acceptance(project)
    assert result.decision == BLOCKED_MISSING_DELIVERABLES
    assert result.review_eligible is False
