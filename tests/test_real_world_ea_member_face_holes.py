"""MILESTONE 31 — REVIEWED EA MEMBER-FACE HOLE DETAIL.

The reviewed member-hole group in this file is SYNTHETIC. It proves the software
capability; it does NOT decide the real Selby CL004 face/leg mapping, its 38|37 datum,
or the CL004-to-PL008 attachment offset. The real CL004 source evidence and the
existing Selby reviewed answers are unchanged.
"""
from __future__ import annotations

import dataclasses
import os
from pathlib import Path

os.environ.setdefault(
    "SUPABASE_URL", "https://ea-member-face-holes.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "ea-member-face-holes-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

import app.cad_engine.fabricator_acceptance as fa  # noqa: E402
import app.cad_engine.project_workflow as workflow_module  # noqa: E402
from app.accuracy.selby_sheet_005 import (  # noqa: E402
    GENERAL_NOTES,
    GENERAL_NOTES_SOURCE,
    SOURCE_CONNECTION_PLATE_LABELS,
    SOURCE_DOCUMENT_SHA256,
    SOURCE_ISSUE_DATE,
    SOURCE_MATERIAL_LIST,
)
from app.accuracy.selby_sheet_005_inventory import (  # noqa: E402
    SELBY_SHEET_005_REV_A_ISSUE,
)
from app.cad_engine.drawing_output_verification import (  # noqa: E402
    verify_drawing_artifact,
)
from app.cad_engine.errors import GeometryValidationError  # noqa: E402
from app.cad_engine.exception_resolution import (  # noqa: E402
    build_exception_resolution_package,
)
from app.cad_engine.fabrication_package import build_fabrication_package  # noqa: E402
from app.cad_engine.member_face_holes import cut_member_face_holes  # noqa: E402
from app.cad_engine.member_hole_group import (  # noqa: E402
    DATUM_END,
    DATUM_START,
    FACE_OUTER_HORIZONTAL,
    PROVENANCE_HUMAN_REVIEWED,
    MemberHoleGroup,
    MemberHoleValidationError,
)
from app.cad_engine.production_acceptance import accept_production_job  # noqa: E402
from app.cad_engine.project_automation import evaluate_project_for_automation  # noqa: E402
from app.cad_engine.project_connection_review import (  # noqa: E402
    create_project_connection_collection,
)
from app.cad_engine.project_extraction_intake import intake_page_extractions  # noqa: E402
from app.cad_engine.real_member_adapter import real_member_to_validated_member  # noqa: E402
from tests.test_real_world_multi_member_connection import (  # noqa: E402
    JOURNEY_PROJECT_ID,
    JOURNEY_SOURCE_DRAWING_ID,
    SELBY_PAGE_COUNT,
    _fabricator_answers,
    _page5_capture,
)
from tests.test_real_world_selby_sheet_005_complete import (  # noqa: E402
    _MEMBER_PLACEMENTS,
    _MEMBER_ROWS,
    _Matcher,
    _aa_resolutions,
    _plate_joint,
)

FIXTURE_CITATION = "SYNTHETIC REVIEWED MEMBER-HOLE FIXTURE"
UNRESOLVED_NOTE = "UNRESOLVED: CL004-to-PL008 attachment offset remains unestablished."


def _group(**changes) -> MemberHoleGroup:
    values = dict(
        member_mark="CL004",
        section_name="90X10EA",
        section_family="EA",
        length_mm=165,
        quantity=1,
        face=FACE_OUTER_HORIZONTAL,
        datum_end=DATUM_START,
        hole_count=2,
        diameter_mm=18.0,
        centres=((30.0, 45.0), (120.0, 45.0)),
        source_citation=FIXTURE_CITATION,
        provenance=PROVENANCE_HUMAN_REVIEWED,
        unresolved_notes=(UNRESOLVED_NOTE,),
    )
    values.update(changes)
    return MemberHoleGroup(**values)


def _validated_cl004():
    return real_member_to_validated_member(dict(_MEMBER_ROWS["CL004"]), _Matcher())


# ======================================================================================
# 1. Geometry: measured member face, other leg, profile and face plate.
# ======================================================================================
def test_datum_end_maps_the_reviewed_along_to_the_physical_face():
    result = cut_member_face_holes(
        _validated_cl004(), 1, _group(datum_end=DATUM_END))
    assert [(hole.face_x_mm, hole.face_y_mm, hole.diameter_mm)
            for hole in result.measured_holes] == [
        (45.0, 45.0, 18.0), (45.0, 135.0, 18.0)]


def test_the_reviewed_holes_are_cut_and_measured_on_the_selected_face():
    result = cut_member_face_holes(_validated_cl004(), 1, _group())
    assert result.face == FACE_OUTER_HORIZONTAL
    assert result.datum_end == DATUM_START
    assert result.face_dimensions_mm == (90.0, 165.0, 10.0)
    assert [(hole.face_x_mm, hole.face_y_mm, hole.diameter_mm)
            for hole in result.measured_holes] == [
        (45.0, 30.0, 18.0), (45.0, 120.0, 18.0)]
    selected = result.member_solid.faces("<Y").val()
    other_leg = result.member_solid.faces("<X").val()
    assert len(selected.innerWires()) == 2
    assert other_leg.innerWires() == []
    bounds = result.member_solid.val().BoundingBox()
    assert (round(bounds.xlen, 6), round(bounds.ylen, 6), round(bounds.zlen, 6)) == (
        90.0, 90.0, 165.0)
    plate_bounds = result.face_plate_solid.BoundingBox()
    assert (round(plate_bounds.xlen, 6), round(plate_bounds.ylen, 6),
            round(plate_bounds.zlen, 6)) == (90.0, 165.0, 10.0)
    assert len(result.face_plate_solid.faces("<Z").innerWires()) == 2


# ======================================================================================
# 2. Reviewed-input rejection.
# ======================================================================================
@pytest.mark.parametrize("changes", [
    {"member_mark": "OTHER"},
    {"section_name": "100X10EA"},
    {"section_family": "FL"},
    {"length_mm": 166.0},
    {"quantity": 2},
    {"face": "INNER_HORIZONTAL"},
    {"datum_end": "MIDDLE"},
    {"provenance": "AI_EXTRACTED"},
    {"hole_count": 3},
    {"diameter_mm": 0.0},
    {"centres": ()},
    {"centres": ((30.0, 45.0),)},
    {"source_citation": ""},
    {"source_document_sha256": "0" * 63},
    {"source_page": 0},
])
def test_invalid_member_hole_specs_are_rejected(changes):
    with pytest.raises((MemberHoleValidationError, GeometryValidationError)):
        cut_member_face_holes(_validated_cl004(), 1, _group(**changes))


@pytest.mark.parametrize("centres", [
    ((30.0, 15.0), (120.0, 45.0)),      # inside the corner: would cut the other leg
    ((30.0, 85.0), (120.0, 45.0)),      # outside the leg width
    ((30.0, 45.0), (160.0, 45.0)),      # outside the member length
    ((30.0, 45.0), (30.0, 45.0)),       # duplicate
    ((30.0, 45.0), (40.0, 45.0)),       # overlapping
])
def test_out_of_face_duplicate_and_overlapping_centres_are_rejected(centres):
    with pytest.raises(MemberHoleValidationError):
        _group(centres=centres).bind(_validated_cl004(), 1)


# ======================================================================================
# 3. Dispatch, drawing, 7AG and 7AS on the Selby A-A assembly.
# ======================================================================================
@dataclasses.dataclass(frozen=True)
class _Built:
    workflow: object
    acceptance: object
    package: object
    root: Path


def _build_aa(root: Path, group: MemberHoleGroup) -> _Built:
    page5 = _page5_capture()
    marks = tuple(member["mark"] for member in page5["raw_members"])
    aa = next(c for c in page5["raw_connections"]
              if c["detail_reference"] == "VIEW A-A")
    entry = {
        **aa, "page_num": 5,
        "source_drawing_number": page5.get("drawing_number"),
        "source_revision": page5.get("revision"),
    }
    full = intake_page_extractions(
        [page5], project_id=JOURNEY_PROJECT_ID,
        source_drawing_id=JOURNEY_SOURCE_DRAWING_ID, known_member_marks=marks,
        drawing_set_page_count=SELBY_PAGE_COUNT)
    scoped = create_project_connection_collection(
        [entry], project_id=JOURNEY_PROJECT_ID,
        source_drawing_id=JOURNEY_SOURCE_DRAWING_ID, known_member_marks=marks,
        source_document_sha256=SOURCE_DOCUMENT_SHA256)
    intake = dataclasses.replace(full, collection=scoped)
    initial = evaluate_project_for_automation(scoped, intake=intake)
    built = build_exception_resolution_package(
        initial, scoped, member_rows=_MEMBER_ROWS)
    workflow = workflow_module.start_project_workflow(
        scoped, intake=intake, member_rows=_MEMBER_ROWS,
        member_placements=_MEMBER_PLACEMENTS, section_matcher=_Matcher(),
        plate_joint_reader=_plate_joint)
    notes = (
        *GENERAL_NOTES,
        "SOURCE PLATE LABELS (SELBY-C1136 p5): "
        + "; ".join(SOURCE_CONNECTION_PLATE_LABELS["VIEW A-A"]),
    )
    workflow = workflow_module.resolve_project_connection(
        workflow, package_id=built.connection_tasks[0].review_package_id,
        resolutions=_aa_resolutions(built.connection_tasks[0]),
        output_dir=root / "drawings", general_notes=notes,
        general_notes_source=GENERAL_NOTES_SOURCE,
        drawing_date=SOURCE_ISSUE_DATE,
        single_part_member_marks=("PL008", "CL004"),
        source_issue=SELBY_SHEET_005_REV_A_ISSUE,
        source_material_list=SOURCE_MATERIAL_LIST,
        reviewed_member_hole_groups={"CL004": group})
    acceptance = accept_production_job(workflow)
    package = build_fabrication_package(acceptance, output_dir=root / "package")
    return _Built(workflow=workflow, acceptance=acceptance, package=package, root=root)


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    return _build_aa(tmp_path_factory.mktemp("ea-member-face-holes"), _group())


def _text(path: Path) -> str:
    reader = PdfReader(str(path))
    return " ".join(
        "\n".join(page.extract_text() or "" for page in reader.pages).split())


def _package_dir(built: _Built) -> Path:
    return Path(built.package.manifest_path).parent


def _part(built: _Built, mark: str):
    return next(item for item in built.package.items if item.piece_mark == mark)


def test_the_angle_detail_is_generated_and_verified(built):
    assert built.acceptance.status == "ACCEPTED"
    assert built.package.status == "READY"
    assert built.workflow.connections[0].verification_status == "VERIFIED"
    part = _part(built, "CL004")
    text = _text(_package_dir(built) / part.packaged_path)
    for needle in (
        "ANGLE LEG FACE — COMPONENT DETAIL",
        "FACE: 90 × 165 × 10 mm",
        "HOLES: 2 × Ø18",
        "PATTERN: 90 V",
        "CENTRES: (45, 30) | (45, 120)",
        "REVIEWED FACE: OUTER_HORIZONTAL (DATUM START)",
        "REVIEWED MEMBER-FACE HOLES — see source line.",
        "UNRESOLVED: CL004-to-PL008 attachment offset remains unestablished.",
        FIXTURE_CITATION,
        "MARK CL004",
        "SECTION 90X10EA",
        "LENGTH 165 mm",
        "QTY 1",
        "SOURCE MASS 2.1 kg",
    ):
        assert needle in text, needle

    pl008 = _text(_package_dir(built) / _part(built, "PL008").packaged_path)
    for needle in ("PLATE: 180 × 340 × 20 mm", "HOLES: 4 × Ø22",
                   "PATTERN: 90 H × 170 V"):
        assert needle in pl008, needle


def test_7ag_rejects_tampered_member_hole_centres(built):
    dispatch = built.workflow.connection_records[0].dispatch_result
    expectations = list(dispatch.single_part_expectations)
    index = next(i for i, exp in enumerate(expectations) if exp.piece_mark == "CL004")
    expectations[index] = dataclasses.replace(
        expectations[index],
        member_hole_centres_mm=((45.0, 31.0), (45.0, 120.0)))
    result = verify_drawing_artifact(
        dispatch,
        assembly=built.workflow.connection_records[0].pipeline.reviewed_assembly,
        single_part_expectations=tuple(expectations),
    )
    cl004 = next(
        artifact for artifact in result.artifacts
        if artifact.artifact_path == expectations[index].path)
    assert cl004.verification_status != "VERIFIED"
    assert any("CENTRES" in failure.detail for failure in cl004.failures)


def test_7as_recognises_the_reviewed_member_face_holes(built):
    result = fa.evaluate_fabricator_acceptance(
        built.package, acceptance_answers=_fabricator_answers(built.package))
    assert result.status == fa.ACCEPTANCE_STATUS_ACCEPTED
    assert result.engineering_approved is False
    assert result.fabrication_readiness is False
    part = _part(built, "CL004")
    drawing = next(
        drawing for drawing in result.drawings
        if drawing.drawing_number == part.drawing_number)
    dimensions = next(
        item for item in drawing.results
        if item.checklist_item == fa.CHECKLIST_ITEM_PART_DIMENSIONS_IDENTIFIED)
    assert dimensions.answer == fa.ANSWER_PASS
    assert dimensions.evidence_status == fa.EVIDENCE_PRESENT
    assert any(
        finding.kind == fa.FINDING_NOTE
        and "angle leg face detail states reviewed member-face hole evidence" in finding.detail
        for finding in drawing.findings)
    report = fa.fabricator_acceptance_report(result)
    assert "reviewed member-face hole evidence" in report
    assert "Engineering approved: NO" in report
    assert "Fabrication ready: NO" in report


def test_7as_part_dimensions_are_missing_without_hole_evidence():
    item = type("Item", (), {
        "drawing_number": "STEELSPEC-001-3", "filename": "STEELSPEC-001-3.pdf",
        "connection_id": "CONN-TEST", "piece_mark": "CL004",
    })()
    evidence = fa._DrawingEvidence(
        item=item, normalized="",
        lines=(), label_values={
            "SECTION": ["90X10EA"], "LENGTH": ["165 mm"], "QTY": ["1"]},
        info_lines={"FACE:": "90 × 165 × 10 mm"},
        audit={}, recorded_plate=None, recorded_holes=None,
        recorded_attachment=None)
    status, visible, findings = fa._evidence_status(
        fa.CHECKLIST_ITEM_PART_DIMENSIONS_IDENTIFIED, evidence, package=None)
    assert status == fa.EVIDENCE_MISSING
    assert visible is False
