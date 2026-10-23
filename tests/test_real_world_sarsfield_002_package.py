"""SECOND-PROJECT GENERALISATION PROOF — SARSFIELD FABS DRAWING 002, VIEW B-B.

WHAT THIS PROVES
================
The SAME product engine used for Selby sheet 005 runs end-to-end on a second real project
from evidence already in the repository:

    captured page extraction (sarsfield_fabs_page_extractions.json, page 2)
      -> 7Y intake -> 7W connection review -> 7AB/7Z tasks -> human resolutions
      -> 7AD rerun -> 7K/7L/7O/7P/7Q geometry -> 7AA/7Z -> 7AE -> 7AF -> 7AG
      -> 7AQ acceptance -> 7AR package -> 7AS fabricator acceptance

The source is FABS drawing 002 rev 2, page 2: member 002 (89x6.0SHS × 2286, grade 450)
and plate PL001 (250X10FL × 210, grade 300+), joined by VIEW B-B with `4 x 22` holes and
`ALL WELDS 6 mm CONT. F.W.`. The capture is used verbatim. The plate and hole answers carry
the drawing citation in `HumanResolution.evidence`; the position, attachment and identity
answers are reviewer assertions marked `HUMAN-SUPPLIED TEST DATA (Sarsfield FABS 002
fixture)` and carry no drawing citation. Nothing is called live.

THE LIMITATION THIS FILE PINS
=============================
The engine's member model gives every member its material-list LENGTH along the connection
axis. That is correct for Selby's longitudinal splice plates and for the 002 SHS, but NOT
for a FACE plate perpendicular to the member axis: PL001 is 250 × 210 × 10 with holes
through its 10 mm thickness, while the member model draws a 250 × 10 bar 210 long. 7R
refuses the face-on ELEVATION placement (`nonzero rotation_x/rotation_y` is unsupported), so
the elevation's PL001 body is not source-faithful. The package therefore uses the
source-supported artifacts: the connection detail (250 × 210 plate, 4 × Ø22, 70/70 spacing,
90|70|90 and 70|70|70 edge chains), the 002 part sheet, and a PL001 part sheet generated
through the measured component-plan path (its 250 × 210 × 10 dimensions and 4 × Ø22 holes
are source-supported, but it remains a demonstrator, not an approved fabrication drawing).
This file still pins the 7R face-on elevation refusal so future support is a deliberate
change.

No engineering adequacy or fabrication readiness is claimed.
"""
from __future__ import annotations

import copy
import dataclasses
import datetime
import json
import os
import sys
import types
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://sarsfield-002.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "sarsfield-002-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine import fabrication_package as fp  # noqa: E402
from app.cad_engine import fabricator_acceptance as fa  # noqa: E402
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
from app.accuracy.sarsfield_002_inventory import (  # noqa: E402
    SARSFIELD_002_ENGINEERING_LIMITATIONS,
    SARSFIELD_002_REV_2_ISSUE,
)
from app.cad_engine.production_acceptance import accept_production_job  # noqa: E402
from app.cad_engine.project_automation import evaluate_project_for_automation  # noqa: E402
from app.cad_engine.project_connection_review import (  # noqa: E402
    create_project_connection_collection,
)
from app.cad_engine.project_extraction_intake import intake_page_extractions  # noqa: E402
import app.cad_engine.project_workflow as workflow_module  # noqa: E402
from app.drawing_generator.material_list import (  # noqa: E402
    SourceMaterialListRow,
    build_source_material_list,
    format_area_m2,
)
from tests.test_real_world_multi_member_connection import _fabricator_answers  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "tests" / "data"
CAPTURE = DATA / "sarsfield_fabs_page_extractions.json"
PAGE_IMAGE = DATA / "sarsfield_fabs_page_extractions_page_images" / "page-2.png"

#: The pinned Sarsfield FABS source. The hash is the identity; a path is only where it sits.
SOURCE_PDF = Path.home() / "Downloads" / "Blair docs" / "60 Sarsfield" / "FABS.pdf"
SOURCE_SHA256 = "cd301684f04c6f4b67d90c0571006e9759d4393f6eda65ec131bf3953b5beb7a"
SOURCE_PAGE = 2
SOURCE_DRAWING = "SARSFIELD-FABS"
SOURCE_DRAWING_NUMBER = "002"
PROJECT = "PROJ-SARSFIELD-002"

PLATE = {"type": "end_plate", "thickness_mm": 10.0, "width_mm": 250.0, "depth_mm": 210.0,
         "plate_mark": "PL001", "hole_pattern_owner_mark": "PL001"}
#: The source's own chain: 70|70 column spacing on the 250 mm face, 70 row spacing on the
#: 210 mm face, both centred (the detail draws the plate's centrelines and 125 = 250/2).
#: Centres are [along_length, along_width]; 90/160 follow from the 250 width, 70/140 from
#: the 210 length, both symmetric about the drawn centrelines.
HOLES = {
    "quantity": 4, "diameter_mm": 22.0,
    "centres": [[70.0, 90.0], [140.0, 90.0], [70.0, 160.0], [140.0, 160.0]],
    # The located feature names the source it was read from: Sarsfield sheet 002, page 2,
    # VIEW B-B, and the chains the detail prints (70|70|70 along 210, 90|70|90 across 250).
    "source_binding": {
        "source_callout": "4 X 22",
        "document_sha256": SOURCE_SHA256,
        "drawing_id": SOURCE_DRAWING,
        "drawing_number": SOURCE_DRAWING_NUMBER,
        "revision": "2",
        "page_number": SOURCE_PAGE,
        "detail_reference": "VIEW B-B",
        "quantity": 4, "diameter_mm": 22.0,
        "centres": [[70.0, 90.0], [140.0, 90.0], [70.0, 160.0], [140.0, 160.0]],
        "chain_along_length_mm": [70.0, 70.0, 70.0],
        "chain_along_width_mm": [90.0, 70.0, 90.0],
        "plate_along_length_mm": 210.0, "plate_along_width_mm": 250.0,
    },
}
MEMBER_ROWS = {
    "002": {"mark": "002", "section_name": "89x6.0SHS", "section_name_raw": "89x6.0SHS",
            "section_family": "SHS", "length_mm": 2286, "grade": "450", "quantity": 1,
            "review_status": "approved", "source_page": SOURCE_PAGE,
            "source_drawing_id": SOURCE_DRAWING},
    "PL001": {"mark": "PL001", "section_name": "250X10FL", "section_name_raw": "250X10FL",
              "section_family": "FL", "length_mm": 210, "grade": "300+", "quantity": 1,
              "review_status": "approved", "source_page": SOURCE_PAGE,
              "source_drawing_id": SOURCE_DRAWING, "plate_orientation": "FACE"},
}
ANSWERS = {
    TASK_COMPLETE_REVIEW: None,
    TASK_SELECT_MEMBER: ("002", "PL001"),
    # VIEW B-B's captured type is "bolted"; the reviewer selects the reviewed type explicitly.
    TASK_SELECT_CONNECTION_TYPE: "BOLTED",
    TASK_SELECT_POSITION: "END",
    TASK_SELECT_ATTACHMENT: [
        {"member_mark": "002", "surface_reference": "END"},
        {"member_mark": "PL001", "surface_reference": "START"},
    ],
    TASK_CONFIRM_AI_VALUES: (),
    TASK_PROVIDE_PLATE: PLATE,
    TASK_PROVIDE_HOLE_DIAMETER: HOLES,
    TASK_PROVIDE_LOCATION: {"x": 0.0, "y": 0.0, "z": 2286.0,
                            "rotation_x": 0.0, "rotation_y": 0.0, "rotation_z": 0.0},
    TASK_REVIEW_SPECIFICATION: None,
    TASK_REVIEW_VALIDATION: None,
    TASK_PROVIDE_CONNECTION_IDENTITY: "CONN-SARSFIELD-002-VIEW-BB",
}
EVIDENCE = (
    "SARSFIELD 60 Sarsfield St, FABS drawing 002 rev 2, page 2, VIEW B-B: "
    "PL001 250X10FL length 210; '4 x 22'; 70|70 column chain and 125 to the plate "
    "centreline; ALL WELDS 6 mm CONT. F.W. UNO.")


def _source_material_row(mark, section, grade, length_mm, source_weight_kg):
    """One row exactly as the FABS 002 shop material list prints it.

    The source sheet's material list has NO surface-area column; `area_m2=None` is the
    explicit absence, never an estimate. The source weight is the sheet's own line weight.
    """
    quoted = f"{mark} {section} {grade} {length_mm} 1 {source_weight_kg}"
    return SourceMaterialListRow(
        mark=mark, section=section, grade=grade, length_mm=length_mm, quantity=1,
        area_m2=None, source_weight_kg=source_weight_kg,
        source_citation=(
            "SARSFIELD FABS drawing 002 rev 2, page 2, material list row "
            f"'{quoted}'"),
        source_document_sha256=SOURCE_SHA256,
    )


ENVELOPE_LABEL = "B-B CONNECTION ENVELOPE"
ENVELOPE_NOTE = (
    "ENVELOPE NOTE (SOURCE: FABS 002 p2 OVERALL/MATERIAL LIST): "
    "2306 O/ALL = PL062 10 (A-A) + 002 2286 + PL001 10 (B-B); "
    "THIS B-B SHEET = 002 2286 + PL001 10 = 2296. PL062 IS NOT MODELLED HERE.")


SARSFIELD_SOURCE_MATERIAL_LIST = build_source_material_list(
    (
        _source_material_row("002", "89X6.0SHS", "450", 2286, 33.6),
        _source_material_row("PL001", "250X10FL", "300+", 210, 4.1),
        _source_material_row("PL062", "90X10FL", "300+", 160, 1.1),
    ),
    source_citation=(
        "SARSFIELD FABS drawing 002 rev 2, page 2, SHOP MATERIAL LIST FOR 1 ASSEMBLY "
        "(source total 38.9 kg; source area not stated)"),
    source_document_sha256=SOURCE_SHA256,
    source_drawing_id=SOURCE_DRAWING,
    source_page=SOURCE_PAGE,
    stated_total_area_m2=None,
    stated_total_weight_kg=38.9,
)


def _page() -> dict:
    return json.loads(CAPTURE.read_text())[SOURCE_PAGE - 1]


class _Matcher:
    """The two source sections. Neither row exists in the LOCAL catalogue — see the report."""

    SECTIONS = {
        "89X6.0SHS": {"name": "89X6.0SHS", "family": "SHS", "depth": 89.0,
                      "width": 89.0, "thickness": 6.0, "weight_per_metre": 14.7},
        "250X10FL": {"name": "250X10FL", "family": "FL", "width": 250.0,
                     "thickness": 10.0, "weight_per_metre": 19.5},
    }

    def match(self, raw_name):
        return self.SECTIONS.get((raw_name or "").strip().upper())


def _plate_joint(mark):
    return JointDecisionRead(decisions=({
        "project_id": PROJECT, "plate_mark": mark, "carrier_mark": "002",
        "decision_kind": "RESOLVED_HUMAN",
        "rationale": "HUMAN-SUPPLIED TEST DATA (Sarsfield FABS 002 reviewer fixture)",
        "joint_face_statement": (
            "PL001 welded to the 002 SHS face; ALL WELDS 6 mm CONT. F.W. UNO (source notes)"),
        "datum_statement": "measured from the 002 member start (reviewer fixture)",
        "datum_offset_mm": None, "evidence_document_id": None, "evidence_page": None,
        "review_revision": 0,
    },), store_read=True)


@dataclasses.dataclass(frozen=True)
class _Built:
    workflow: object
    acceptance: object
    package: object
    root: Path


def _build(root: Path, *, plate_rotation_x: float = 0.0,
           plate_rotation_z: float = 0.0, plate_z: float = 2286.0,
           plate_mark: str = "PL001", include_source_list: bool = True,
           source_issue=None) -> _Built:
    page = _page()
    marks = tuple(m["mark"] for m in page["raw_members"])
    bb = next(c for c in page["raw_connections"] if c["detail_reference"] == "VIEW B-B")
    entry = {
        **bb, "page_num": SOURCE_PAGE,
        "source_drawing_number": page.get("drawing_number"),
        "source_revision": page.get("revision"),
    }
    full = intake_page_extractions(
        [page], project_id=PROJECT, source_drawing_id=SOURCE_DRAWING,
        known_member_marks=marks, drawing_set_page_count=51)
    scoped = create_project_connection_collection(
        [entry], project_id=PROJECT, source_drawing_id=SOURCE_DRAWING,
        known_member_marks=marks, source_document_sha256=SOURCE_SHA256)
    intake = dataclasses.replace(full, collection=scoped)
    initial = evaluate_project_for_automation(scoped, intake=intake)
    built = build_exception_resolution_package(initial, scoped, member_rows=MEMBER_ROWS)
    placements = {
        "002": MemberPlacement(x=0, y=0, z=0, rotation_x=0, rotation_y=0, rotation_z=0),
        "PL001": MemberPlacement(x=0, y=0, z=plate_z, rotation_x=plate_rotation_x,
                                 rotation_y=0, rotation_z=plate_rotation_z),
    }
    workflow = workflow_module.start_project_workflow(
        scoped, intake=intake, member_rows=MEMBER_ROWS,
        member_placements=placements, section_matcher=_Matcher(),
        plate_joint_reader=_plate_joint)
    output_dir = root / "drawings"
    answers = copy.deepcopy(ANSWERS)
    answers[TASK_PROVIDE_PLATE] = {
        **PLATE, "plate_mark": plate_mark, "hole_pattern_owner_mark": plate_mark,
    }
    for group in built.connection_tasks:
        resolutions = [
            HumanResolution(
                task.task_id, task.task_type, task.answer_type,
                copy.deepcopy(answers[task.task_type]),
                evidence=(EVIDENCE if task.task_type in
                          (TASK_PROVIDE_PLATE, TASK_PROVIDE_HOLE_DIAMETER)
                          else "HUMAN-SUPPLIED TEST DATA (Sarsfield FABS 002 fixture)"))
            for task in group.tasks
        ]
        workflow = workflow_module.resolve_project_connection(
            workflow, package_id=group.review_package_id,
            resolutions=resolutions, output_dir=output_dir,
            general_notes=("ALL HOLES 20 mm DIAM UNO",
                           "ALL WELDS 6 mm CONT. F.W. (SP E48XX)UNO",
                           "TOTAL WEIGHT 38.9 kg.", "STEEL GRADE 450"),
            general_notes_source=(
                "SARSFIELD FABS drawing 002 rev 2, page 2, notes block"),
            drawing_date=datetime.date(2018, 4, 30),
            # The source's own three-row material list; the source sheet has no area column,
            # so every row carries area_m2=None (printed NOT STATED). The orientation-error
            # tests omit it so they exercise the geometry refusal, not the list-binding path.
            source_material_list=(
                SARSFIELD_SOURCE_MATERIAL_LIST if include_source_list else None),
            source_issue=source_issue,
            envelope_label=ENVELOPE_LABEL if include_source_list else None,
            envelope_note=ENVELOPE_NOTE if include_source_list else None,
            # Both source-supported parts: the 002 SHS and the PL001 FACE plate. The face
            # plate's part sheet is the measured component-plate detail (4 x 22 holes).
            single_part_member_marks=("002", "PL001"),
        )
    acceptance = accept_production_job(
        workflow,
        engineering_limitations=SARSFIELD_002_ENGINEERING_LIMITATIONS,
    )
    package = build_fabrication_package(acceptance, output_dir=root / "package")
    return _Built(workflow=workflow, acceptance=acceptance, package=package, root=root)


def _7as(package):
    return fa.evaluate_fabricator_acceptance(
        package, acceptance_answers=_fabricator_answers(package))


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    return _build(
        tmp_path_factory.mktemp("sarsfield-002"),
        source_issue=SARSFIELD_002_REV_2_ISSUE,
    )


def _text(package, drawing_number: str) -> str:
    item = next(item for item in package.items
                if item.drawing_number == drawing_number)
    from io import BytesIO
    from pypdf import PdfReader
    return " ".join("\n".join(page.extract_text() or ""
                              for page in PdfReader(BytesIO(item.source_bytes)).pages).split())


def test_source_identity_and_captured_values_are_pinned():
    assert PAGE_IMAGE.is_file()
    page = _page()
    assert page["page_number"] == SOURCE_PAGE
    assert page["drawing_number"] == SOURCE_DRAWING_NUMBER
    assert page["revision"] == "2"
    members = {m["mark"]: m for m in page["raw_members"]}
    assert members["002"]["section"] == "89x6.0SHS"
    assert members["002"]["length_mm"] == 2286
    assert members["PL001"]["section"] == "250x10FL" or \
        members["PL001"]["section"].upper() == "250X10FL"
    assert members["PL001"]["length_mm"] == 210
    view_bb = next(c for c in page["raw_connections"]
                   if c["detail_reference"] == "VIEW B-B")
    assert view_bb["bolts"] == [{"quantity": 4, "size": "22mm diameter", "grade": None}]
    assert view_bb["welds"] == [{"type": "fillet", "size_mm": 6}]
    if SOURCE_PDF.is_file():
        import hashlib
        digest = hashlib.sha256()
        with open(SOURCE_PDF, "rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
        assert digest.hexdigest() == SOURCE_SHA256


def test_the_connection_reaches_auto_generated_verified(built):
    state = built.workflow.connections[0]
    assert (state.decision, state.output_status, state.verification_status) == (
        "AUTO", "GENERATED", "VERIFIED")
    assert state.blockers == ()
    assert built.acceptance.status == "ACCEPTED"
    assert built.acceptance.summary.connections_accepted == 1
    assert built.acceptance.summary.verified_artifacts


def test_the_supported_package_is_ready_and_source_traceable(built):
    package = built.package
    assert package.status == "READY"
    assert package.issues == ()
    assert [item.drawing_number for item in package.items] == [
        "STEELSPEC-001", "STEELSPEC-001-2", "STEELSPEC-001-3"]
    assert [(item.artifact_kind, item.piece_mark) for item in package.items] == [
        (None, None), ("SINGLE_PART", "002"), ("SINGLE_PART", "PL001")]
    assert fa._identity_refusals(package) == []
    assert _7as(package).status == "ACCEPTED"

    text = _text(package, "STEELSPEC-001")
    for needle in ("PLATE: 250 × 210 × 10 mm", "HOLES: 4 × Ø22",
                   "PATTERN: 70 H × 70 V",
                   # The plate's 10 mm thickness is on the connection axis: 2286 + 10.
                   "2296",
                   "002", "89x6.0SHS", "2286 mm", "PL001", "250X10FL", "210 mm",
                   "ALL WELDS 6 mm CONT. F.W. (SP E48XX)UNO",
                   "STEEL GRADE 450", "TOTAL WEIGHT 38.9 kg.",
                   "SOURCE: SARSFIELD FABS drawing 002 rev 2, page 2, notes block",
                   "REV 2", "SOURCE SHA-256", SOURCE_SHA256):
        assert needle in text, needle
    part_002 = _text(package, "STEELSPEC-001-2")
    for needle in ("002", "89x6.0SHS", "2286 mm", "450", "33.6", "REV 2"):
        assert needle in part_002, needle
    part_pl001 = _text(package, "STEELSPEC-001-3")
    for needle in ("FAB-PL001", "PL001", "250X10FL", "210 mm", "300+",
                   "PLATE: 250 × 210 × 10 mm", "HOLES: 4 × Ø22",
                   "PATTERN: 70 H × 70 V", "90", "70", "REV 2"):
        assert needle in part_pl001, needle


def test_known_source_conflicts_are_carried_as_engineering_limitations(built):
    """The six recorded Sarsfield 002 source conflicts reach acceptance, the package
    manifest and 7AS verbatim. None is resolved and no status is changed."""
    acceptance = built.acceptance
    package = built.package
    assert acceptance.status == "ACCEPTED"
    assert package.status == "READY"
    assert acceptance.engineering_limitations == SARSFIELD_002_ENGINEERING_LIMITATIONS
    assert package.engineering_limitations == SARSFIELD_002_ENGINEERING_LIMITATIONS

    readiness = dict(dict(package.manifest)["readiness"])
    assert tuple(readiness["engineering_limitations"]) == \
        SARSFIELD_002_ENGINEERING_LIMITATIONS
    assert readiness["engineering_approved"] is False
    assert readiness["fabrication_ready"] is False

    result = _7as(package)
    assert result.status == "ACCEPTED"
    assert result.engineering_limitations == SARSFIELD_002_ENGINEERING_LIMITATIONS
    assert result.engineering_approved is False
    assert result.fabrication_readiness is False

    # Both competing source facts remain visible, and the conflict is stated as unresolved.
    text = _text(package, "STEELSPEC-001")
    assert "HOLES: 4 × Ø22" in text
    assert "ALL HOLES 20 mm DIAM UNO" in text
    conflict = next(item for item in package.engineering_limitations
                    if "hole-diameter-20-vs-22" in item)
    assert "20" in conflict and "22" in conflict
    assert "not resolved" in conflict

    # The PL001 limitation matches the artifact it describes: the component detail prints
    # its source identity/mass, and the limitation says it is still not an approval.
    part_pl001 = _text(package, "STEELSPEC-001-3")
    assert "SOURCE MASS 4.1 kg" in part_pl001
    assert "SOURCE AREA NOT RECORDED" in part_pl001
    pl001 = next(item for item in package.engineering_limitations
                 if "pl001-component-representation" in item)
    assert "not an approved fabrication drawing" in pl001
    assert "SOURCE MASS 4.1 kg" in pl001
    assert "SOURCE AREA NOT RECORDED" in pl001

    for item_id in (
        "sarsfield.plate-grade-300plus-vs-450",
        "sarsfield.overall-2306-vs-b-b-2296",
        "sarsfield.source-issue-applicability",
        "sarsfield.pl001-component-representation",
        "sarsfield.view-a-a-welded-path",
    ):
        assert any(item_id in item for item in package.engineering_limitations), item_id


def test_a_missing_catalogue_row_is_reported_not_masked_by_the_material_list(
        tmp_path, monkeypatch):
    """The operator must see the section that is absent from the reference table.

    Before this fix the source-material-list binding raised "the list was not printed",
    hiding the member-stage catalogue failure. The pipeline's own stage/error/message is
    now preserved.
    """
    class _NoRows:
        def match(self, raw_name):
            return None

    monkeypatch.setattr(
        sys.modules[__name__], "_Matcher", lambda: _NoRows())
    with pytest.raises(workflow_module.WorkflowStageFailureError) as excinfo:
        _build(tmp_path, source_issue=SARSFIELD_002_REV_2_ISSUE)
    message = str(excinfo.value)
    assert "section '89x6.0SHS' is not a recognised entry" in message
    assert "[7A_MEMBER]" in message
    assert "source-stated sheet material list is supported" not in message


def test_the_connection_sheet_prints_the_source_material_list(built):
    package = built.package
    assert package.status == "READY"
    text = _text(package, "STEELSPEC-001")
    for needle in (
        "SHOP MATERIAL LIST — SOURCE STATED",
        "002", "89X6.0SHS", "450", "2286", "1", "33.6",
        "PL001", "250X10FL", "300+", "210", "4.1",
        "PL062", "90X10FL", "300+", "160", "1.1",
        "NOT STATED", "SOURCE TOTAL", "38.9",
        "ROUNDED ROW SUM", "38.8",
    ):
        assert needle in text, needle
    assert _7as(package).status == "ACCEPTED"


def test_missing_source_area_is_explicit_and_never_invented():
    source = SARSFIELD_SOURCE_MATERIAL_LIST
    assert all(row.area_m2 is None for row in source.rows)
    assert source.total_area_m2 is None
    assert source.stated_total_area_m2 is None
    assert format_area_m2(None) == "NOT STATED"
    # The rounding note may state the weight difference; it must not claim an area.
    note = source.rounding_note or ""
    assert "38.8 kg" in note and "38.9 kg" in note
    assert "m²" not in note
    # The unrelated source values are preserved verbatim.
    assert [(row.mark, row.section, row.grade, row.length_mm, row.quantity,
             row.source_weight_kg) for row in source.rows] == [
        ("002", "89X6.0SHS", "450", 2286, 1, 33.6),
        ("PL001", "250X10FL", "300+", 210, 1, 4.1),
        ("PL062", "90X10FL", "300+", 160, 1, 1.1),
    ]
    assert source.stated_total_weight_kg == 38.9


@pytest.mark.parametrize("area", [0, -1, "unknown", True])
def test_a_bad_source_area_is_refused_not_converted(area):
    with pytest.raises(ValueError):
        SourceMaterialListRow(
            mark="002", section="89X6.0SHS", grade="450", length_mm=2286, quantity=1,
            area_m2=area, source_weight_kg=33.6,
            source_citation="SARSFIELD FABS drawing 002 rev 2, page 2",
            source_document_sha256=SOURCE_SHA256)


def test_the_envelope_label_and_source_note_are_present(built):
    package = built.package
    assert package.status == "READY"
    text = _text(package, "STEELSPEC-001")
    for needle in (
        "2296 B-B CONNECTION ENVELOPE",
        "ENVELOPE NOTE",
        "2306 O/ALL",
        "PL062 10 (A-A)",
        "PL001 10 (B-B)",
        "002 2286",
        "PL062 IS NOT MODELLED",
    ):
        assert needle in text, needle
    # The underlying values are unchanged.
    assert "2286" in text
    assert "PLATE: 250 × 210 × 10 mm" in text


def test_face_orientation_keeps_material_dimensions_distinct():
    from app.cad_engine.interface import generate_geometry
    from app.cad_engine.real_member_adapter import real_member_to_validated_member

    geometry = generate_geometry(real_member_to_validated_member(
        MEMBER_ROWS["PL001"], _Matcher()))
    bounds = geometry.solid.val().BoundingBox()
    assert geometry.plate_orientation == "FACE"
    # width (x) 250, material-list length (y) 210 = the face depth, thickness (z) 10.
    assert (round(bounds.xlen, 6), round(bounds.ylen, 6), round(bounds.zlen, 6)) == (
        250.0, 210.0, 10.0)


def test_the_default_orientation_is_still_the_longitudinal_bar():
    from app.cad_engine.interface import generate_geometry
    from app.cad_engine.real_member_adapter import real_member_to_validated_member

    row = dict(MEMBER_ROWS["PL001"])
    row.pop("plate_orientation")
    geometry = generate_geometry(real_member_to_validated_member(row, _Matcher()))
    bounds = geometry.solid.val().BoundingBox()
    assert geometry.plate_orientation is None
    assert (round(bounds.xlen, 6), round(bounds.ylen, 6), round(bounds.zlen, 6)) == (
        250.0, 10.0, 210.0)


def test_an_unknown_plate_orientation_is_refused():
    from app.cad_engine.errors import GeometryValidationError
    from app.cad_engine.real_member_adapter import real_member_to_validated_member

    row = dict(MEMBER_ROWS["PL001"])
    row["plate_orientation"] = "EDGE"
    with pytest.raises(GeometryValidationError):
        real_member_to_validated_member(row, _Matcher())


def test_face_orientation_on_a_non_plate_section_is_refused():
    from app.cad_engine.errors import GeometryValidationError
    from app.cad_engine.interface import generate_geometry
    from app.cad_engine.real_member_adapter import real_member_to_validated_member

    row = dict(MEMBER_ROWS["002"])
    row["plate_orientation"] = "FACE"
    with pytest.raises(GeometryValidationError):
        generate_geometry(real_member_to_validated_member(row, _Matcher()))


def test_nonzero_member_rotations_still_fail_closed():
    """The rotation guard is unchanged: unsupported rotations are refused, never removed."""
    from tempfile import mkdtemp

    refused = _build(Path(mkdtemp(prefix="sarsfield-002-rotated-")),
                     plate_rotation_x=-90.0, include_source_list=False)
    state = refused.workflow.connections[0]
    assert (state.decision, state.output_status) == ("REVIEW", "BLOCKED_REVIEW")
    failure = refused.workflow.connection_records[0].pipeline.validation_failure
    assert failure is not None
    assert "PL001" in failure.message
    assert "nonzero rotation_x/rotation_y" in failure.message
    assert refused.acceptance.status == "NOT_ACCEPTED"
    assert refused.package.status == "BLOCKED"


def test_a_face_plate_not_coincident_with_the_connection_plate_is_refused():
    from tempfile import mkdtemp

    refused = _build(Path(mkdtemp(prefix="sarsfield-002-offset-")), plate_z=2300.0,
                     include_source_list=False)
    state = refused.workflow.connections[0]
    assert (state.decision, state.output_status) == ("REVIEW", "BLOCKED_REVIEW")
    failure = refused.workflow.connection_records[0].pipeline.validation_failure
    assert failure is not None
    assert "contact" in failure.message or "coincident" in failure.message
    assert refused.package.status == "BLOCKED"


def test_a_face_plate_with_a_different_z_rotation_is_refused():
    from tempfile import mkdtemp

    refused = _build(Path(mkdtemp(prefix="sarsfield-002-zrot-")), plate_rotation_z=90.0,
                     include_source_list=False)
    state = refused.workflow.connections[0]
    assert (state.decision, state.output_status) == ("REVIEW", "BLOCKED_REVIEW")
    failure = refused.workflow.connection_records[0].pipeline.validation_failure
    assert failure is not None
    assert ("rotation_z" in failure.message or "contact" in failure.message
            or "coincident" in failure.message)
    assert refused.package.status == "BLOCKED"


def test_a_face_plate_that_is_not_the_reviewed_connection_plate_is_refused():
    from tempfile import mkdtemp

    refused = _build(Path(mkdtemp(prefix="sarsfield-002-platemark-")),
                     plate_mark="PL999", include_source_list=False)
    state = refused.workflow.connections[0]
    assert (state.decision, state.output_status) == ("REVIEW", "BLOCKED_REVIEW")
    failure = refused.workflow.connection_records[0].pipeline.validation_failure
    assert failure is not None
    assert ("reviewed connection plate" in failure.message
            or "reviewed plate identity" in failure.message)
    assert refused.package.status == "BLOCKED"


# ======================================================================================
# Generic engine checks — reused because they are project-independent, never Selby's
# required-view set.
# ======================================================================================
def _view_spec(*, drawing_number="VIEW-002", parent="002", source_view="VIEW-BB",
               source_hash=f"sha256:{SOURCE_SHA256}", citation="source"):
    return types.SimpleNamespace(
        drawing_number=drawing_number, parent_assembly=parent, source_view=source_view,
        source_document_sha256=source_hash, source_citation=citation,
        required_text=(), pdf_bytes=None)


def test_a_missing_required_view_is_a_failed_check_not_a_pass():
    _, checks = fp._evaluate_views((), ("VIEW B-B",))
    failed = [check for check in checks if check.status == fp.CHECK_FAILED]
    assert [check.code for check in failed] == [fp.CHECK_REQUIRED_VIEW_PRESENT]
    assert "VIEW B-B" in failed[0].detail


def test_duplicate_view_identities_are_refused():
    _, checks = fp._evaluate_views(
        (_view_spec(drawing_number="DUP"), _view_spec(drawing_number="DUP")), ())
    assert any(check.code == fp.CHECK_NO_DUPLICATE_IDENTITY
               and check.status == fp.CHECK_FAILED for check in checks)


def test_duplicate_item_identity_and_wrong_parent_are_refused(built):
    package = built.package
    duplicate = dataclasses.replace(
        package, items=(package.items[0],
                        dataclasses.replace(package.items[1],
                                            drawing_number=package.items[0].drawing_number)))
    assert any("duplicate drawing identities" in reason
               for reason in fa._identity_refusals(duplicate))

    orphan = dataclasses.replace(
        package, items=(package.items[0],
                        dataclasses.replace(package.items[1],
                                            connection_id="CONN-NOT-IN-PACKAGE")))
    assert any("orphan part sheet" in reason
               for reason in fa._identity_refusals(orphan))

    contradictory = dataclasses.replace(
        package, items=(package.items[0],
                        dataclasses.replace(package.items[1], package_id="RP-OTHER")))
    assert any("contradictory parent-child relationship" in reason
               for reason in fa._identity_refusals(contradictory))


def test_missing_view_provenance_is_refused():
    record = fp._evaluate_view(_view_spec(source_hash="", citation=""))
    assert record.status == fp.PACKAGE_VIEW_STATUS_FAILED
    assert any(check.code == fp.CHECK_SOURCE_VIEW_PROVENANCE
               and check.status == fp.CHECK_FAILED for check in record.checks)
