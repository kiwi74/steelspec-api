"""MILESTONE 27 — REVIEWED SINGLE-HOLE END-PLATE SUPPORT.

This is a SYNTHETIC, fully reviewed fixture. It does not use Sarsfield's `1 x 26`,
`81`, `ALL HOLES 20 mm DIAM UNO` or any unreviewed source annotation. The reviewed
answer below explicitly supplies one 26 mm hole at (70, 90) — a decision the test
owns, not an inference from any drawing.

The slice proves:
  * geometry builds exactly one measured hole at the reviewed centre;
  * the adapter accepts that explicit geometry and rejects missing/ambiguous
    single-hole records;
  * the connection and component-plate drawings report one hole, its diameter and
    the measured centre;
  * 7AG verifies the connection and single-part artifacts;
  * existing 2- and 4-hole grid behaviour is unchanged.
"""
from __future__ import annotations

import copy
import dataclasses
import datetime
import os
from pathlib import Path

os.environ.setdefault(
    "SUPABASE_URL", "https://single-hole-end-plate.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "single-hole-end-plate-placeholder-not-a-credential")

import cadquery as cq  # noqa: E402
import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.cad_engine import connections as connection_geometry  # noqa: E402
from app.cad_engine.errors import GeometryValidationError  # noqa: E402
from app.cad_engine.exception_resolution import (  # noqa: E402
    TASK_COMPLETE_REVIEW,
    TASK_CONFIRM_AI_VALUES,
    TASK_PROVIDE_CONNECTION_IDENTITY,
    TASK_PROVIDE_HOLE_DIAMETER,
    TASK_PROVIDE_LOCATION,
    TASK_PROVIDE_PLATE,
    TASK_REVIEW_SPECIFICATION,
    TASK_REVIEW_VALIDATION,
    TASK_SELECT_ATTACHMENT,
    TASK_SELECT_CONNECTION_TYPE,
    TASK_SELECT_MEMBER,
    TASK_SELECT_POSITION,
    HumanResolution,
    build_exception_resolution_package,
)
from app.cad_engine.fabrication_package import build_fabrication_package  # noqa: E402
from app.cad_engine.placement import MemberPlacement  # noqa: E402
from app.cad_engine.plate_joint_readiness import JointDecisionRead  # noqa: E402
from app.cad_engine.production_acceptance import accept_production_job  # noqa: E402
from app.cad_engine.project_automation import evaluate_project_for_automation  # noqa: E402
from app.cad_engine.project_connection_review import (  # noqa: E402
    create_project_connection_collection,
)
from app.cad_engine.project_extraction_intake import intake_page_extractions  # noqa: E402
from app.cad_engine.real_connection_adapter import (  # noqa: E402
    real_connection_to_validated_connection,
)
import app.cad_engine.project_workflow as workflow_module  # noqa: E402

PROJECT_ID = "PROJ-TEST-SINGLE-HOLE"
SOURCE_DRAWING_ID = "TEST-FABS"
#: The synthetic fixture's own document digest — a TEST constant, not a real source hash.
#: It is what the collection records and what the located feature's binding must name.
SOURCE_SHA256 = "4759ce63687c931aca654d3ea1a768c77decd9d65ef567f457440e13cc399b78"
CONNECTION_ID = "CONN-TEST-001-SINGLE"

PAGE = {
    "page_number": 1,
    "drawing_number": "TEST-001",
    "drawing_title": "SINGLE-HOLE REVIEW FIXTURE",
    "revision": "A",
    "raw_members": [
        {
            "mark": "M1", "member_type": None, "section": "89x6.0SHS",
            "quantity": 1, "length_mm": 1000, "grid_reference": None,
            "detail_reference": None, "assembly_reference": None, "confidence": 95,
        },
        {
            "mark": "P1", "member_type": "plate", "section": "250x10FL",
            "quantity": 1, "length_mm": 210, "grid_reference": None,
            "detail_reference": None, "assembly_reference": None, "confidence": 95,
        },
    ],
    "raw_connections": [
        {
            "detail_reference": "VIEW T-T", "grid_reference": None,
            "connects_members": ["M1", "P1"], "connection_type": "bolted",
            "bolts": [{"quantity": 1, "size": "26mm diameter", "grade": None}],
            "welds": [], "material": None, "confidence": 90,
        },
    ],
    "parse_failed": False,
    "stop_reason": None,
    "raw_response_excerpt": None,
    "response_shape": "fenced_json",
    "source_region": None,
}

MEMBER_ROWS = {
    "M1": {
        "mark": "M1", "section_name": "89X6.0SHS", "section_name_raw": "89X6.0SHS",
        "section_family": "SHS", "length_mm": 1000, "grade": "450", "quantity": 1,
        "review_status": "approved", "source_page": 1,
        "source_drawing_id": SOURCE_DRAWING_ID,
    },
    "P1": {
        "mark": "P1", "section_name": "250X10FL", "section_name_raw": "250X10FL",
        "section_family": "FL", "length_mm": 210, "grade": "300+", "quantity": 1,
        "review_status": "approved", "source_page": 1,
        "source_drawing_id": SOURCE_DRAWING_ID, "plate_orientation": "FACE",
    },
}

PLACEMENTS = {
    "M1": MemberPlacement(x=0, y=0, z=0, rotation_x=0, rotation_y=0, rotation_z=0),
    "P1": MemberPlacement(x=0, y=0, z=1000, rotation_x=0, rotation_y=0, rotation_z=0),
}

REVIEWED_CENTRE = (70.0, 90.0)  # (along_length_mm, along_width_mm)
REVIEWED_DIAMETER_MM = 26.0
PLATE = {
    "type": "end_plate", "thickness_mm": 10.0, "width_mm": 250.0,
    "depth_mm": 210.0, "plate_mark": "P1", "hole_pattern_owner_mark": "P1",
}
HOLES = {
    "quantity": 1,
    "diameter_mm": REVIEWED_DIAMETER_MM,
    "centres": [list(REVIEWED_CENTRE)],
    "source_binding": {
        "source_callout": "1 X 26mm diameter",
        "document_sha256": SOURCE_SHA256,
        "drawing_id": SOURCE_DRAWING_ID,
        "drawing_number": "TEST-001",
        "revision": "A",
        "page_number": 1,
        "detail_reference": "VIEW T-T",
        "quantity": 1,
        "diameter_mm": REVIEWED_DIAMETER_MM,
        "centres": [list(REVIEWED_CENTRE)],
        "chain_along_length_mm": [70.0, 140.0],
        "chain_along_width_mm": [90.0, 160.0],
        "plate_along_length_mm": 210.0,
        "plate_along_width_mm": 250.0,
        "datum_origin": "START",
    },
}
EVIDENCE = "TEST FIXTURE: explicit reviewed single-hole geometry."

ANSWERS = {
    TASK_COMPLETE_REVIEW: None,
    TASK_SELECT_MEMBER: ("M1", "P1"),
    TASK_SELECT_CONNECTION_TYPE: "BOLTED",
    TASK_SELECT_POSITION: "END",
    TASK_SELECT_ATTACHMENT: [
        {"member_mark": "M1", "surface_reference": "END"},
        {"member_mark": "P1", "surface_reference": "START"},
    ],
    TASK_CONFIRM_AI_VALUES: (),
    TASK_PROVIDE_PLATE: PLATE,
    TASK_PROVIDE_HOLE_DIAMETER: HOLES,
    TASK_PROVIDE_LOCATION: {
        "x": 0.0, "y": 0.0, "z": 1000.0,
        "rotation_x": 0.0, "rotation_y": 0.0, "rotation_z": 0.0,
    },
    TASK_REVIEW_SPECIFICATION: None,
    TASK_REVIEW_VALIDATION: None,
    TASK_PROVIDE_CONNECTION_IDENTITY: CONNECTION_ID,
}


class _Matcher:
    SECTIONS = {
        "89X6.0SHS": {
            "name": "89X6.0SHS", "family": "SHS", "depth": 89.0, "width": 89.0,
            "thickness": 6.0, "weight_per_metre": 14.7,
        },
        "250X10FL": {
            "name": "250X10FL", "family": "FL", "width": 250.0, "thickness": 10.0,
        },
    }

    def match(self, raw_name):
        return self.SECTIONS.get((raw_name or "").strip().upper())


def _plate_joint(mark):
    return JointDecisionRead(decisions=({
        "project_id": PROJECT_ID,
        "plate_mark": mark,
        "carrier_mark": "M1",
        "decision_kind": "RESOLVED_HUMAN",
        "rationale": "TEST FIXTURE: reviewed single-hole end plate",
        "joint_face_statement": "P1 is the reviewed connection plate at the M1 end.",
        "datum_statement": "measured from the M1 member start (test fixture)",
        "datum_offset_mm": None,
        "evidence_document_id": None,
        "evidence_page": None,
        "review_revision": 0,
    },), store_read=True)


@dataclasses.dataclass(frozen=True)
class _Built:
    workflow: object
    acceptance: object
    package: object
    root: Path


def _build(root: Path, *, holes_answer=None, plate_answer=None,
           connection_id=CONNECTION_ID) -> _Built:
    page = copy.deepcopy(PAGE)
    marks = tuple(member["mark"] for member in page["raw_members"])
    entry = {
        **page["raw_connections"][0],
        "page_num": 1,
        "source_drawing_number": page["drawing_number"],
        "source_revision": page["revision"],
    }
    full = intake_page_extractions(
        [page], project_id=PROJECT_ID, source_drawing_id=SOURCE_DRAWING_ID,
        known_member_marks=marks, drawing_set_page_count=1)
    scoped = create_project_connection_collection(
        [entry], project_id=PROJECT_ID, source_drawing_id=SOURCE_DRAWING_ID,
        known_member_marks=marks, source_document_sha256=SOURCE_SHA256)
    intake = dataclasses.replace(full, collection=scoped)
    initial = evaluate_project_for_automation(scoped, intake=intake)
    built = build_exception_resolution_package(
        initial, scoped, member_rows=MEMBER_ROWS)
    workflow = workflow_module.start_project_workflow(
        scoped, intake=intake, member_rows=MEMBER_ROWS,
        member_placements=PLACEMENTS, section_matcher=_Matcher(),
        plate_joint_reader=_plate_joint)
    output_dir = root / "drawings"
    answers = copy.deepcopy(ANSWERS)
    if holes_answer is not None:
        answers[TASK_PROVIDE_HOLE_DIAMETER] = copy.deepcopy(holes_answer)
    if plate_answer is not None:
        answers[TASK_PROVIDE_PLATE] = copy.deepcopy(plate_answer)
    answers[TASK_PROVIDE_CONNECTION_IDENTITY] = connection_id
    for group in built.connection_tasks:
        resolutions = [
            HumanResolution(
                task.task_id, task.task_type, task.answer_type,
                copy.deepcopy(answers[task.task_type]),
                evidence=(
                    EVIDENCE if task.task_type in
                    (TASK_PROVIDE_PLATE, TASK_PROVIDE_HOLE_DIAMETER)
                    else "TEST FIXTURE"))
            for task in group.tasks
        ]
        workflow = workflow_module.resolve_project_connection(
            workflow, package_id=group.review_package_id,
            resolutions=resolutions, output_dir=output_dir,
            general_notes=("TEST FIXTURE: reviewed connection.",),
            general_notes_source="TEST FIXTURE",
            drawing_date=datetime.date(2026, 1, 1),
            single_part_member_marks=("M1", "P1"))
    acceptance = accept_production_job(workflow)
    package = build_fabrication_package(acceptance, output_dir=root / "package")
    return _Built(workflow=workflow, acceptance=acceptance, package=package, root=root)


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    return _build(tmp_path_factory.mktemp("single-hole-end-plate"))


def _text(path: Path) -> str:
    reader = PdfReader(str(path))
    return " ".join(
        "\n".join(page.extract_text() or "" for page in reader.pages).split())


# ======================================================================================
# 1. Geometry: exactly one hole at the reviewed centre.
# ======================================================================================
def test_the_single_hole_plate_builds_exactly_one_measured_hole():
    plate_spec = {"width": 250.0, "height": 210.0, "thickness": 10.0}
    holes_spec = {"diameter": REVIEWED_DIAMETER_MM, "quantity": 1}
    solid, canonical = connection_geometry.build_connection_plate(
        plate_spec, holes_spec, (REVIEWED_CENTRE,), "P1")

    assert canonical == [(90.0, 70.0)]  # along_width -> x, along_length -> y
    measured = connection_geometry._ordered_plate_hole_records(
        cq.Workplane(obj=solid), canonical)
    assert len(measured) == 1
    x, y, _z, diameter = measured[0]
    assert (round(x, 6), round(y, 6)) == (90.0, 70.0)
    assert round(diameter, 6) == REVIEWED_DIAMETER_MM


def test_the_grid_builder_does_not_invent_a_single_hole_centre():
    with pytest.raises(GeometryValidationError, match="explicit reviewed hole centre"):
        connection_geometry._compute_hole_centers(
            250.0, 210.0, {"quantity": 1, "diameter": REVIEWED_DIAMETER_MM}, "P1")


# ======================================================================================
# 2. Adapter: explicit single-hole acceptance and fail-closed rejection.
# ======================================================================================
def _record(**overrides):
    record = {
        "connection_id": CONNECTION_ID,
        "connected_member_marks": ["M1", "P1"],
        "position": "END",
        "plates": [{
            "type": "end_plate", "width_mm": 250.0, "depth_mm": 210.0,
            "thickness_mm": 10.0,
        }],
        "bolts": [{"quantity": 1, "diameter_mm": REVIEWED_DIAMETER_MM}],
        "plate_hole_centres": [list(REVIEWED_CENTRE)],
        "plate_mark": "P1",
        "hole_pattern_owner_mark": "P1",
    }
    record.update(overrides)
    return record


def test_the_adapter_accepts_one_explicit_reviewed_hole():
    validated = real_connection_to_validated_connection(_record())
    assert validated.bolts[0]["quantity"] == 1
    assert validated.bolts[0]["diameter"] == REVIEWED_DIAMETER_MM
    assert validated.plate_hole_centres == (REVIEWED_CENTRE,)


def test_the_adapter_refuses_a_single_hole_without_an_explicit_centre():
    with pytest.raises(GeometryValidationError, match="explicit reviewed centres"):
        real_connection_to_validated_connection(
            _record(plate_hole_centres=None))


def test_the_adapter_refuses_an_ambiguous_single_hole_spacing():
    with pytest.raises(GeometryValidationError, match="single-hole pattern has no spacing"):
        real_connection_to_validated_connection(
            _record(bolts=[{
                "quantity": 1, "diameter_mm": REVIEWED_DIAMETER_MM,
                "vertical_spacing_mm": 100.0,
            }]))


def test_the_adapter_refuses_an_invalid_single_hole_centre():
    with pytest.raises(GeometryValidationError, match="positive finite"):
        real_connection_to_validated_connection(
            _record(plate_hole_centres=[[0.0, 90.0]]))


def test_zero_hole_welded_plates_remain_unsupported():
    with pytest.raises(GeometryValidationError, match="no hole/bolt information"):
        real_connection_to_validated_connection(
            _record(bolts=[], plate_hole_centres=None))


# ======================================================================================
# 3. Drawing output and 7AG verification.
# ======================================================================================
def test_the_connection_and_component_sheets_report_one_hole_and_its_centre(built):
    assert built.acceptance.status == "ACCEPTED"
    assert built.package.status == "READY"
    connection = built.workflow.connections[0]
    assert connection.verification_status == "VERIFIED"

    package_dir = Path(built.package.manifest_path).parent
    primary = next(
        item for item in built.package.items if item.artifact_kind is None)
    primary_text = _text(package_dir / primary.packaged_path)
    for needle in ("HOLES: 1 × Ø26", "PATTERN: 1 HOLE X=90 Y=70"):
        assert needle in primary_text, needle
    for forbidden in ("2 × Ø", "4 × Ø"):
        assert forbidden not in primary_text, forbidden

    part = next(item for item in built.package.items if item.piece_mark == "P1")
    part_text = _text(package_dir / part.packaged_path)
    for needle in (
        "1-HOLE PLATE — COMPONENT DETAIL",
        "PLATE: 250 × 210 × 10 mm",
        "HOLES: 1 × Ø26",
        "PATTERN: 1 HOLE X=90 Y=70",
    ):
        assert needle in part_text, needle
    for forbidden in ("2 × Ø", "4 × Ø"):
        assert forbidden not in part_text, forbidden

    verification = built.workflow.connection_records[0].verification_result
    assert verification.verification_status == "VERIFIED"
    assert all(
        artifact.verification_status == "VERIFIED"
        for artifact in verification.artifacts)


# ======================================================================================
# 4. Existing 2- and 4-hole grids are unchanged.
# ======================================================================================
def test_the_two_hole_vertical_grid_is_unchanged():
    centres = connection_geometry._compute_hole_centers(
        250.0, 210.0, {"quantity": 2, "vertical_spacing": 100.0}, "P1")
    assert centres == [(125.0, 55.0), (125.0, 155.0)]


def test_the_four_hole_grid_is_unchanged():
    centres = connection_geometry._compute_hole_centers(
        250.0, 210.0,
        {"quantity": 4, "vertical_spacing": 70.0, "horizontal_spacing": 70.0},
        "P1")
    assert centres == [
        (90.0, 70.0), (160.0, 70.0), (90.0, 140.0), (160.0, 140.0),
    ]
