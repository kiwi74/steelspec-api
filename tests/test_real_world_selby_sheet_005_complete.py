"""SELBY C1136 SHEET 005 REV A — the complete sheet package.

WHAT THIS PROVES
================
  * The source PDF is identified by SHA-256, page count, page and its six shop-material-list
    rows; a file at a path is not trusted until its bytes match.
  * `SourceMaterialList` keeps the draughtsman's own rows, areas and line weights separate
    from the catalogue comparison; it never substitutes one for the other.
  * The generated multi-member sheet prints all six source rows, the source totals, the
    rounded row sum and its 0.1 kg rounding note, a separately labelled catalogue column, the
    source citation and the source SHA-256; the general notes are printed below the list with
    no overlap.
  * Both source connections (VIEW A-A: 005/PL008/CL004, 4 × Ø22; VIEW B-B:
    005/PL018/PL032/PL025, 2 × Ø18) traverse the existing review path to AUTO/GENERATED/
    VERIFIED, and the package is READY with eight artifacts: two connection drawings and one
    single-part sheet for each of the six marks.
  * The package manifest carries the source document SHA-256 and the material-list citation.
  * Repeated builds are deterministic modulo ReportLab's per-save metadata.
  * Missing provenance, duplicate rows, wrong totals, malformed values and a list bound to a
    different sheet all fail closed.

WHAT THIS DOES NOT PROVE
========================
It does not make the package fabrication-ready. 7AG/7AQ/7AR/7AS remain identity/integrity and
deliverable-completeness boundaries, not engineering sign-off. The source list is the
draughtsman's statement; the engine reproduces it beside its own catalogue calculation.
"""
from __future__ import annotations

import copy
import dataclasses
import json
import os
import re
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://selby-sheet005.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "selby-sheet005-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.accuracy.selby_sheet_005_inventory import (  # noqa: E402
    SELBY_SHEET_005_REV_A_ISSUE,
)
from app.accuracy.selby_sheet_005_package import UNVERIFIED_ITEMS  # noqa: E402
from app.accuracy.selby_sheet_005 import (  # noqa: E402
    GENERAL_NOTES,
    GENERAL_NOTES_SOURCE,
    SOURCE_CONNECTION_PLATE_LABELS,
    SOURCE_CONNECTION_PLATE_LABELS,
    SOURCE_DOCUMENT_SHA256,
    SOURCE_DRAWING_ID,
    SOURCE_DRAWING_NUMBER,
    SOURCE_ISSUE_DATE,
    SOURCE_MATERIAL_LIST,
    SOURCE_MATERIAL_LIST_CITATION,
    SOURCE_PAGE_COUNT,
    SOURCE_PAGE_NUMBER,
    SOURCE_PROJECT_NAME,
    SOURCE_REVISION,
    SOURCE_ROWS,
    find_source_document,
    sha256_of,
    verify_source_document,
)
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
from app.cad_engine.interface import SINGLE_PART_DETAIL_PLATE_COMPONENT  # noqa: E402
from app.cad_engine.placement import MemberPlacement  # noqa: E402
from app.cad_engine.plate_joint_readiness import JointDecisionRead  # noqa: E402
from app.cad_engine.production_acceptance import accept_production_job  # noqa: E402
from app.drawing_generator.selby_005_assembly_views import build_selby_005_views  # noqa: E402
from app.drawing_generator.selby_005_relationships import panel_for_view  # noqa: E402
from app.cad_engine.project_automation import evaluate_project_for_automation  # noqa: E402
from app.cad_engine.project_connection_review import (  # noqa: E402
    create_project_connection_collection,
)
from app.cad_engine.project_extraction_intake import intake_page_extractions  # noqa: E402
import app.cad_engine.project_workflow as workflow_module  # noqa: E402
from app.drawing_generator import material_list  # noqa: E402
from app.drawing_generator import pdf_builder  # noqa: E402
from app.drawing_generator.errors import DrawingValidationError  # noqa: E402
from tests.test_material_specification import _strip_per_save_metadata  # noqa: E402
from tests.test_real_world_multi_member_connection import (  # noqa: E402
    JOURNEY_MEMBER_PLACEMENTS,
    JOURNEY_MEMBER_ROWS,
    JOURNEY_PROJECT_ID,
    JOURNEY_SOURCE_DRAWING_ID,
    SELBY_PAGE_COUNT,
    Page5SectionMatcher,
    _journey_reviewer_resolutions,
    _page5_capture,
    _page5_joint_decision,
)

_SOURCE = find_source_document()
needs_source = pytest.mark.skipif(
    _SOURCE is None, reason="the Selby C1136 FABs.pdf source is not present on this machine")

EXPECTED_SOURCE = {
    "005": ("310UB40", "300", 5017, 1, 6.31, 202.7),
    "CL004": ("90X10EA", "300", 165, 1, 0.06, 2.1),
    "PL008": ("180X20FL", "300", 340, 1, 0.14, 9.6),
    "PL018": ("160X10PL", "300", 298, 1, 0.10, 3.4),
    "PL025": ("81X10PL", "300", 80, 1, 0.01, 0.2),
    "PL032": ("165X10PL", "300", 304, 1, 0.11, 3.9),
}


# ======================================================================================
# The reviewed fixtures for BOTH connections. Every geometry value is source-cited below.
# ======================================================================================
class _Matcher(Page5SectionMatcher):
    """The four B-B sections plus the two A-A sections, each with its source-traced values."""

    SECTIONS = dict(Page5SectionMatcher.SECTIONS)
    SECTIONS.update({
        "180X20FL": {"name": "180X20FL", "family": "FL", "width": 180.0,
                     "thickness": 20.0, "weight_per_metre": 28.3},
        "90X10EA": {"name": "90X10EA", "family": "EA", "width": 90.0,
                    "thickness": 10.0, "weight_per_metre": 13.3},
    })


_MEMBER_ROWS = {
    "005": {"mark": "005", "section_name": "310UB40", "section_name_raw": "310UB40",
            "section_family": "UB", "length_mm": 5017, "grade": "300", "quantity": 1,
            "review_status": "approved", "source_page": SOURCE_PAGE_NUMBER,
            "source_drawing_id": JOURNEY_SOURCE_DRAWING_ID},
    "PL008": {"mark": "PL008", "section_name": "180X20FL", "section_name_raw": "180X20FL",
              "section_family": "FL", "length_mm": 340, "grade": "300", "quantity": 1,
              "review_status": "approved", "source_page": SOURCE_PAGE_NUMBER,
              "source_drawing_id": JOURNEY_SOURCE_DRAWING_ID,
              # EXPLICIT REVIEWED ROUTING: PL008 is the connection's reviewed end plate, so
              # its part sheet is the component plate detail. This does NOT set FACE:
              # plate_orientation remains the separate geometry declaration.
              "single_part_detail": SINGLE_PART_DETAIL_PLATE_COMPONENT},
    "CL004": {"mark": "CL004", "section_name": "90X10EA", "section_name_raw": "90X10EA",
              "section_family": "EA", "length_mm": 165, "grade": "300", "quantity": 1,
              "review_status": "approved", "source_page": SOURCE_PAGE_NUMBER,
              "source_drawing_id": JOURNEY_SOURCE_DRAWING_ID},
    **JOURNEY_MEMBER_ROWS,
}
_MEMBER_PLACEMENTS = {
    **JOURNEY_MEMBER_PLACEMENTS,
    # VIEW A-A attaches at the 005 member's START face (z=0); the B-B plates attach at its
    # END face (z=5017) and keep the established journey placements.
    "PL008": MemberPlacement(x=0.0, y=0.0, z=0.0,
                             rotation_x=0.0, rotation_y=0.0, rotation_z=0.0),
    "CL004": MemberPlacement(x=0.0, y=0.0, z=0.0,
                             rotation_x=0.0, rotation_y=0.0, rotation_z=0.0),
}
_AA_ANSWERS = {
    TASK_COMPLETE_REVIEW: None,
    TASK_SELECT_CONNECTION_TYPE: "BOLTED_AND_WELDED",
    TASK_SELECT_POSITION: "START",
    TASK_SELECT_ATTACHMENT: [
        {"member_mark": "005", "surface_reference": "START"},
        {"member_mark": "PL008", "surface_reference": "START"},
        {"member_mark": "CL004", "surface_reference": "START"},
    ],
    TASK_SELECT_MEMBER: ("005", "PL008", "CL004"),
    TASK_CONFIRM_AI_VALUES: ("material",),
    # VIEW A-A: plate PL008-180X20FLX340LG, '4 X 22' holes; chain 85|170|85 along the
    # 340 mm plate and 45|90|45 across its 180 mm width (source text/image).
    TASK_PROVIDE_PLATE: {"type": "end_plate", "thickness_mm": 20.0, "width_mm": 180.0,
                         "depth_mm": 340.0, "plate_mark": "PL008",
                         "hole_pattern_owner_mark": "PL008"},
    # The located feature names the SOURCE it was read from. The values are the reviewer's;
    # the address, hash and chains are what the server binds them to before any drawing exists.
    TASK_PROVIDE_HOLE_DIAMETER: {
        "quantity": 4, "diameter_mm": 22.0,
        "centres": [[85.0, 45.0], [255.0, 45.0], [85.0, 135.0], [255.0, 135.0]],
        "source_binding": {
            "source_callout": "4 X 22",
            "document_sha256": SOURCE_DOCUMENT_SHA256,
            "drawing_id": SOURCE_DRAWING_ID,
            "drawing_number": SOURCE_DRAWING_NUMBER,
            "revision": SOURCE_REVISION,
            "page_number": SOURCE_PAGE_NUMBER,
            "detail_reference": "VIEW A-A",
            "quantity": 4, "diameter_mm": 22.0,
            "centres": [[85.0, 45.0], [255.0, 45.0], [85.0, 135.0], [255.0, 135.0]],
            "chain_along_length_mm": [85.0, 170.0, 85.0],
            "chain_along_width_mm": [45.0, 90.0, 45.0],
            "plate_along_length_mm": 340.0, "plate_along_width_mm": 180.0,
        },
    },
    TASK_PROVIDE_LOCATION: {"x": 0.0, "y": 0.0, "z": 0.0,
                            "rotation_x": 0.0, "rotation_y": 0.0, "rotation_z": 0.0},
    TASK_REVIEW_SPECIFICATION: None,
    TASK_REVIEW_VALIDATION: None,
    TASK_PROVIDE_CONNECTION_IDENTITY: "CONN-SELBY-VIEW-AA",
}
_AA_EVIDENCE = (
    "SELBY-C1136 sheet 005 rev A, page 5, VIEW A-A: plate PL008-180X20FLX340LG; "
    "'4 X 22' holes, chain 85|170|85 along the 340 mm plate and 45|90|45 across its "
    "180 mm width.")


def _plate_joint(mark):
    data = _page5_joint_decision(mark)
    data["plate_mark"] = mark
    data["carrier_mark"] = "005"
    return JointDecisionRead(decisions=(data,), store_read=True)


def _aa_resolutions(group):
    return [
        HumanResolution(
            task.task_id, task.task_type, task.answer_type,
            copy.deepcopy(_AA_ANSWERS[task.task_type]),
            evidence=(_AA_EVIDENCE if task.task_type in
                      (TASK_PROVIDE_PLATE, TASK_PROVIDE_HOLE_DIAMETER)
                      else "HUMAN-SUPPLIED TEST DATA (Selby page-5 VIEW A-A fixture)"),
        )
        for task in group.tasks
    ]


def _build(root: Path):
    """Both source connections -> review -> generate -> accept -> package."""
    page5 = _page5_capture()
    marks = tuple(m["mark"] for m in page5["raw_members"])
    aa = next(c for c in page5["raw_connections"] if c["detail_reference"] == "VIEW A-A")
    bb = next(c for c in page5["raw_connections"] if c["detail_reference"] == "VIEW B-B")
    entries = [
        {**entry, "page_num": SOURCE_PAGE_NUMBER,
         "source_drawing_number": page5.get("drawing_number"),
         "source_revision": page5.get("revision")}
        for entry in (aa, bb)
    ]
    full = intake_page_extractions(
        [page5], project_id=JOURNEY_PROJECT_ID,
        source_drawing_id=JOURNEY_SOURCE_DRAWING_ID, known_member_marks=marks,
        drawing_set_page_count=SELBY_PAGE_COUNT)
    scoped = create_project_connection_collection(
        entries, project_id=JOURNEY_PROJECT_ID,
        source_drawing_id=JOURNEY_SOURCE_DRAWING_ID, known_member_marks=marks,
        source_document_sha256=SOURCE_DOCUMENT_SHA256)
    intake = dataclasses.replace(full, collection=scoped)
    initial = evaluate_project_for_automation(scoped, intake=intake)
    built = build_exception_resolution_package(initial, scoped, member_rows=_MEMBER_ROWS,
                                               )
    groups = {g.review_package_id: g for g in built.connection_tasks}
    workflow = workflow_module.start_project_workflow(
        scoped, intake=intake, member_rows=_MEMBER_ROWS,
        member_placements=_MEMBER_PLACEMENTS, section_matcher=_Matcher(),
        plate_joint_reader=_plate_joint)
    output_dir = root / "drawings"
    for package_id, group in groups.items():
        candidate = next(c for c in scoped.candidates
                         if c.review_package_id == package_id)
        detail = candidate.package.extraction.detail_reference
        if detail == "VIEW B-B":
            resolutions = _journey_reviewer_resolutions(group)
            single_parts = ("005", "PL018", "PL032", "PL025")
            view = "VIEW B-B"
        else:
            resolutions = _aa_resolutions(group)
            single_parts = ("PL008", "CL004")
            view = "VIEW A-A"
        notes = (
            *GENERAL_NOTES,
            "SOURCE PLATE LABELS (SELBY-C1136 p5): "
            + "; ".join(SOURCE_CONNECTION_PLATE_LABELS[view]),
        )
        workflow = workflow_module.resolve_project_connection(
            workflow, package_id=package_id, resolutions=resolutions,
            output_dir=output_dir, source_material_list=SOURCE_MATERIAL_LIST,
            general_notes=notes, general_notes_source=GENERAL_NOTES_SOURCE,
            drawing_date=SOURCE_ISSUE_DATE, single_part_member_marks=single_parts,
            source_issue=SELBY_SHEET_005_REV_A_ISSUE,
            project_name=SOURCE_PROJECT_NAME,
            # Milestone 12 — the source-reference assembly-relationship panel for this
            # connection's own view (A-A cleat/plate, B-B plate stack).
            relationship_panel=panel_for_view(view))
    acceptance = accept_production_job(
        workflow, engineering_limitations=UNVERIFIED_ITEMS)
    package_dir = root / "package"
    package = build_fabrication_package(
        acceptance, output_dir=package_dir,
        views=build_selby_005_views(),
        required_views=("OVERALL ELEVATION", "SECTION C-C"),
    )
    return dataclasses.replace(
        _Built(), workflow=workflow, acceptance=acceptance, package=package,
        root=root, output_dir=output_dir, package_dir=package_dir)


@dataclasses.dataclass(frozen=True)
class _Built:
    workflow: object = None
    acceptance: object = None
    package: object = None
    root: Path | None = None
    output_dir: Path | None = None
    package_dir: Path | None = None


@pytest.fixture(scope="module")
def sheet(tmp_path_factory):
    return _build(tmp_path_factory.mktemp("selby-sheet-005"))


def _text(path: Path) -> str:
    return "\n".join(page.extract_text() or "" for page in PdfReader(str(path)).pages)


def _connection_items(package):
    return [item for item in package.items if item.artifact_kind is None]


def _single_part_items(package):
    return [item for item in package.items if item.artifact_kind == "SINGLE_PART"]


def _primary_items(package):
    return [item for item in package.items if item.artifact_kind is None]


def _7as(sheet):
    from app.cad_engine import fabricator_acceptance as fa
    from tests.test_real_world_multi_member_connection import _fabricator_answers

    return fa.evaluate_fabricator_acceptance(
        sheet.package, acceptance_answers=_fabricator_answers(sheet.package))


_ARTIFACT_HASH_KEYS = {"artifact_sha256", "recorded_sha256"}
_ARTIFACT_HASH_TEXT = re.compile(r"sha256 = [0-9a-f]{64}")


def _normalised_manifest(value):
    """The manifest with GENERATED-ARTIFACT hashes masked.

    ReportLab writes a new /ID and creation date on every save, so the raw bytes (and their
    SHA-256) differ between two otherwise identical builds. Every other manifest value — the
    source hash, the source citation, the rows, the checks, the ordering — must be identical.
    """
    if isinstance(value, dict):
        return {
            key: ("<artifact-hash>" if key in _ARTIFACT_HASH_KEYS and isinstance(val, str)
                  else _normalised_manifest(val))
            for key, val in value.items()
        }
    if isinstance(value, list):
        return [_normalised_manifest(entry) for entry in value]
    if isinstance(value, str):
        return _ARTIFACT_HASH_TEXT.sub("sha256 = <artifact-hash>", value)
    return value


# ======================================================================================
# 1. Source identity — bytes, not a path.
# ======================================================================================
class TestSourceIdentity:
    @needs_source
    def test_the_source_is_found_and_verified_by_sha256(self):
        assert sha256_of(_SOURCE) == SOURCE_DOCUMENT_SHA256
        assert verify_source_document(_SOURCE) == SOURCE_DOCUMENT_SHA256

    @needs_source
    def test_the_source_page_carries_the_six_rows_and_totals(self):
        text = " ".join(
            (PdfReader(str(_SOURCE)).pages[SOURCE_PAGE_NUMBER - 1].extract_text() or "").split())
        assert "C1136" in text
        assert "SHOP MATERIAL LIST FOR 1 ASSEMBLY" in text
        for row in SOURCE_ROWS:
            assert " ".join(row[7].split()) in text, row[0]
        assert "6.73" in text and "222.0" in text

    def test_the_reference_identity_is_pinned(self):
        assert (SOURCE_DRAWING_ID, SOURCE_DRAWING_NUMBER, SOURCE_REVISION,
                SOURCE_PAGE_NUMBER, SOURCE_PAGE_COUNT) == (
            "SELBY-C1136", "005", "A", 5, 32)


# ======================================================================================
# 2. The source list model — source values and catalogue values stay separate.
# ======================================================================================
class TestSourceMaterialList:
    def test_the_six_source_rows_are_exact(self):
        assert [row.mark for row in SOURCE_MATERIAL_LIST.rows] == list(EXPECTED_SOURCE)
        for row in SOURCE_MATERIAL_LIST.rows:
            assert (row.section, row.grade, row.length_mm, row.quantity,
                    row.area_m2, row.source_weight_kg) == EXPECTED_SOURCE[row.mark]
            assert row.source_document_sha256 == SOURCE_DOCUMENT_SHA256
            assert row.source_citation

    def test_the_source_totals_are_preserved_and_the_rounding_note_is_explicit(self):
        source = SOURCE_MATERIAL_LIST
        assert source.stated_total_area_m2 == 6.73
        assert source.stated_total_weight_kg == 222.0
        assert source.total_area_m2 == 6.73
        assert source.total_weight_kg == 221.9
        assert source.total_weight_rounding_difference_kg == -0.1
        assert "221.9" in source.rounding_note and "222.0" in source.rounding_note
        assert "no row was changed" in source.rounding_note

    def test_catalogue_values_are_separate_and_labelled(self):
        by_mark = {row.mark: row for row in SOURCE_MATERIAL_LIST.rows}
        assert by_mark["PL018"].source_weight_kg == 3.4
        assert by_mark["PL018"].catalogue.total_weight_kg == 3.8
        assert by_mark["PL025"].source_weight_kg == 0.2
        assert by_mark["PL025"].catalogue.total_weight_kg == 0.5
        for row in SOURCE_MATERIAL_LIST.rows:
            assert row.catalogue.provenance == material_list.CATALOGUE_PROVENANCE
            assert row.catalogue.unit_weight_kg_per_m > 0

    @pytest.mark.parametrize("field,value", [
        ("mark", ""), ("section", " "), ("grade", ""), ("length_mm", 0),
        ("quantity", 0), ("area_m2", -1), ("source_weight_kg", 0),
        ("source_citation", ""), ("source_document_sha256", "not-a-hash"),
    ])
    def test_malformed_source_rows_are_refused(self, field, value):
        with pytest.raises(ValueError):
            dataclasses.replace(SOURCE_MATERIAL_LIST.rows[0], **{field: value})

    def test_a_duplicate_mark_is_refused(self):
        row = SOURCE_MATERIAL_LIST.rows[0]
        with pytest.raises(ValueError, match="more than once"):
            material_list.SourceMaterialList(
                rows=(row, row), source_citation=SOURCE_MATERIAL_LIST.source_citation,
                source_document_sha256=SOURCE_DOCUMENT_SHA256)

    def test_a_row_from_another_document_is_refused(self):
        row = dataclasses.replace(
            SOURCE_MATERIAL_LIST.rows[0], source_document_sha256="a" * 64)
        with pytest.raises(ValueError, match="cannot mix documents"):
            material_list.SourceMaterialList(
                rows=(row,), source_citation=SOURCE_MATERIAL_LIST.source_citation,
                source_document_sha256=SOURCE_DOCUMENT_SHA256)

    def test_a_stated_total_outside_the_rounding_tolerance_is_refused(self):
        with pytest.raises(ValueError, match="beyond the rounding tolerance"):
            material_list.build_source_material_list(
                SOURCE_MATERIAL_LIST.rows,
                source_citation=SOURCE_MATERIAL_LIST.source_citation,
                source_document_sha256=SOURCE_DOCUMENT_SHA256,
                stated_total_area_m2=6.73, stated_total_weight_kg=225.0)

    def test_a_catalogue_value_cannot_claim_source_provenance(self):
        with pytest.raises(ValueError, match="catalogue comparison"):
            material_list.CatalogueWeight(
                unit_weight_kg_per_m=1.0, total_weight_kg=1.0,
                section_resolution="EXACT", provenance="SOURCE DRAWING")


# ======================================================================================
# 3. The printed sheet — both blocks readable, no overlap.
# ======================================================================================
class TestThePrintedSheet:
    def test_both_connection_sheets_carry_all_six_source_rows_and_totals(self, sheet):
        assert sheet.package.status == "READY"
        for item in _connection_items(sheet.package):
            text = _text(sheet.package_dir / "drawings" / item.filename)
            assert "SHOP MATERIAL LIST — SOURCE STATED" in text
            for row in SOURCE_MATERIAL_LIST.rows:
                assert row.mark in text, item.filename
                assert f"{row.source_weight_kg:.1f}" in text, item.filename
                assert f"{row.area_m2:.2f}" in text, item.filename
            assert "SOURCE TOTAL" in text and "222.0" in text
            assert "ROUNDED ROW SUM" in text and "221.9" in text
            assert "CATALOGUE =" in text and "CATALOGUE kg" in text
            assert "never a substitute for the source weight" in text
            assert SOURCE_DOCUMENT_SHA256 in text
            assert SOURCE_MATERIAL_LIST_CITATION in text
            for note in GENERAL_NOTES:
                assert note in text, item.filename
            assert GENERAL_NOTES_SOURCE in text

    def test_catalogue_and_source_values_both_print(self, sheet):
        text = _text(sheet.package_dir / "drawings" /
                     _connection_items(sheet.package)[0].filename)
        # PL018: source 3.4, catalogue 3.8; PL025: source 0.2, catalogue 0.5.
        for value in ("3.4", "3.8", "0.2", "0.5"):
            assert value in text

    def test_the_layout_places_the_notes_below_the_list_and_above_the_title_block(self):
        list_height = pdf_builder._source_material_list_height(6)
        list_bottom = pdf_builder.SOURCE_MATERIAL_LIST_ORIGIN_MM[1] - list_height
        list_rect = (pdf_builder.SOURCE_MATERIAL_LIST_ORIGIN_MM[0], list_bottom,
                     pdf_builder.SOURCE_MATERIAL_LIST_ORIGIN_MM[0]
                     + pdf_builder.SOURCE_MATERIAL_LIST_WIDTH_MM,
                     pdf_builder.SOURCE_MATERIAL_LIST_ORIGIN_MM[1])
        notes = (
            *GENERAL_NOTES,
            "SOURCE PLATE LABELS (SELBY-C1136 p5): "
            + "; ".join(SOURCE_CONNECTION_PLATE_LABELS["VIEW B-B"]),
        )
        notes_origin = (pdf_builder.SOURCE_MATERIAL_LIST_ORIGIN_MM[0], list_bottom - 2.0)
        notes_rect = pdf_builder._notes_block_rect(
            notes, notes_origin, line_height=3.6)
        assert not pdf_builder._rects_overlap(list_rect, notes_rect)
        # The B-B sheet has four member rows; its title block is the taller of the two.
        title_block_top = (pdf_builder.TITLE_BLOCK_ORIGIN_MM[1] + 9.0 + 6.5
                           + (4.2 + 6.3) * (4 + 6))
        assert notes_rect[1] >= title_block_top + 2.0

    def test_an_overlapping_source_list_is_refused(self):
        with pytest.raises(DrawingValidationError, match="overlap"):
            pdf_builder._source_material_list_rect(
                SOURCE_MATERIAL_LIST, elevation_rect=(0, 0, 420, 297),
                title_block_rect=(0, 0, 0, 0))

    def test_a_schedule_and_a_source_list_cannot_both_be_printed(self, sheet):
        assembly = next(record.pipeline.reviewed_assembly
                        for record in sheet.workflow.connection_records
                        if record.pipeline is not None)
        with pytest.raises(DrawingValidationError, match="ONE material list"):
            pdf_builder.build_multi_member_connection_pdf(
                assembly, schedule=object(), source_material_list=SOURCE_MATERIAL_LIST)


# ======================================================================================
# 4. The complete package — both views, all six parts, provenance, determinism.
# ======================================================================================
class TestTheCompletePackage:
    def test_both_connections_are_ready_and_verified(self, sheet):
        states = {state.connection_id: state for state in sheet.workflow.connections}
        assert set(states) == {"CONN-SELBY-VIEW-AA", "CONN-SELBY-VIEW-BB"}
        for state in states.values():
            assert (state.decision, state.output_status, state.verification_status) == (
                "AUTO", "GENERATED", "VERIFIED")
            assert state.blockers == ()
        assert sheet.acceptance.status == "ACCEPTED"
        assert sheet.acceptance.summary.connections_accepted == 2
        assert sheet.package.status == "READY"
        assert sheet.package.issues == ()

    def test_the_package_has_two_connection_sheets_and_one_part_per_mark(self, sheet):
        connections = _connection_items(sheet.package)
        parts = _single_part_items(sheet.package)
        assert len(connections) == 2
        assert len(parts) == 6
        assert len(sheet.package.items) == 8
        assert {item.piece_mark for item in parts} == {
            "005", "PL008", "CL004", "PL018", "PL032", "PL025"}
        connection_text = " ".join(
            _text(sheet.package_dir / "drawings" / item.filename) for item in connections)
        assert "CONN-SELBY-VIEW-AA" in connection_text
        assert "CONN-SELBY-VIEW-BB" in connection_text

    def test_7as_accepts_the_complete_multi_artifact_package(self, sheet):
        result = _7as(sheet)
        assert result.status == "ACCEPTED"
        assert result.summary.total_drawings == 8
        assert result.summary.accepted_drawings == 8
        assert result.summary.not_accepted_drawings == 0
        assert result.refusal_reasons == ()

    def test_every_artifact_has_a_unique_stable_identity(self, sheet):
        from app.cad_engine import fabricator_acceptance as fa

        items = sheet.package.items
        assert len(items) == 8
        assert len({item.drawing_number for item in items}) == 8
        assert len({item.source_filename for item in items}) == 8
        assert len({item.piece_mark for item in _single_part_items(sheet.package)}) == 6
        assert len({item.connection_id for item in _primary_items(sheet.package)}) == 2
        assert fa._identity_refusals(sheet.package) == []

    def test_legitimate_parent_child_relationships_are_accepted(self, sheet):
        primaries = {item.connection_id: item for item in _primary_items(sheet.package)}
        for part in _single_part_items(sheet.package):
            parent = primaries[part.connection_id]
            assert part.package_id == parent.package_id
            assert part.piece_mark
            assert part.source_filename != parent.source_filename
            assert part.drawing_number != parent.drawing_number
        assert _7as(sheet).status == "ACCEPTED"

    def test_a_part_sheet_uses_the_part_checklist_not_the_connection_checklist(self, sheet):
        from app.cad_engine import fabricator_acceptance as fa

        result = _7as(sheet)
        parts = {item.drawing_number for item in _single_part_items(sheet.package)}
        part_results = [drawing for drawing in result.drawings
                        if drawing.drawing_number in parts]
        assert len(part_results) == 6
        for drawing in part_results:
            assert tuple(r.checklist_item for r in drawing.results) == \
                fa.SINGLE_PART_CHECKLIST_ITEMS
            assert all(r.evidence_status == fa.EVIDENCE_PRESENT for r in drawing.results)
            assert not any("PLATE" in r.checklist_item or "HOLE" in r.checklist_item
                           for r in drawing.results)

    def test_no_engineering_correctness_is_inferred_from_acceptance(self, sheet):
        from app.cad_engine import fabricator_acceptance as fa

        result = _7as(sheet)
        assert result.status == "ACCEPTED"
        assert "deliverable usability" in fa.FABRICATOR_ACCEPTANCE_SCOPE_STATEMENT
        assert "not engineering approval" in fa.FABRICATOR_ACCEPTANCE_SCOPE_STATEMENT
        # The part checklist's items assert identity/presence, never a dimension value.
        assert fa.SINGLE_PART_CHECKLIST_ITEMS == (
            fa.CHECKLIST_ITEM_PART_MARK_IDENTIFIED,
            fa.CHECKLIST_ITEM_PART_DIMENSIONS_IDENTIFIED,
            fa.CHECKLIST_ITEM_PART_DRAWING_IDENTITY,
            fa.CHECKLIST_ITEM_PART_TRACEABILITY,
        )

    def test_duplicate_artifact_identity_is_refused(self, sheet):
        from app.cad_engine import fabricator_acceptance as fa

        items = list(sheet.package.items)
        items[1] = dataclasses.replace(items[1], drawing_number=items[0].drawing_number)
        broken = dataclasses.replace(sheet.package, items=tuple(items))
        refusals = fa._identity_refusals(broken)
        assert any("duplicate drawing identities" in reason for reason in refusals)

    def test_duplicate_source_artifact_is_refused(self, sheet):
        from app.cad_engine import fabricator_acceptance as fa

        items = list(sheet.package.items)
        items[1] = dataclasses.replace(
            items[1], source_filename=items[0].source_filename)
        broken = dataclasses.replace(sheet.package, items=tuple(items))
        refusals = fa._identity_refusals(broken)
        assert any("same source artifact" in reason for reason in refusals)

    def test_duplicate_part_mark_is_refused(self, sheet):
        from app.cad_engine import fabricator_acceptance as fa

        items = list(sheet.package.items)
        parts = [index for index, item in enumerate(items)
                 if item.artifact_kind == "SINGLE_PART"]
        items[parts[1]] = dataclasses.replace(
            items[parts[1]], piece_mark=items[parts[0]].piece_mark)
        broken = dataclasses.replace(sheet.package, items=tuple(items))
        refusals = fa._identity_refusals(broken)
        assert any("duplicate drawing identities" in reason for reason in refusals)

    def test_an_orphan_part_sheet_is_refused_end_to_end(self, sheet):
        from app.cad_engine import fabricator_acceptance as fa
        from tests.test_real_world_multi_member_connection import _fabricator_answers

        part = _single_part_items(sheet.package)[0]
        items = tuple(item for item in sheet.package.items
                      if not (item.artifact_kind is None
                              and item.connection_id == part.connection_id))
        broken = dataclasses.replace(sheet.package, items=items)
        result = fa.evaluate_fabricator_acceptance(
            broken, acceptance_answers=_fabricator_answers(broken))
        assert result.status == "REFUSED"
        assert "no primary drawing" in result.reason

    def test_a_contradictory_parent_package_is_refused(self, sheet):
        from app.cad_engine import fabricator_acceptance as fa

        items = list(sheet.package.items)
        part_index = next(index for index, item in enumerate(items)
                          if item.artifact_kind == "SINGLE_PART")
        items[part_index] = dataclasses.replace(
            items[part_index], package_id="RP-DIFFERENT")
        broken = dataclasses.replace(sheet.package, items=tuple(items))
        refusals = fa._identity_refusals(broken)
        assert any("contradictory parent-child" in reason for reason in refusals)

    def test_a_part_audit_from_another_package_is_refused(self, sheet):
        from app.cad_engine import fabricator_acceptance as fa

        items = list(sheet.package.items)
        part_index = next(index for index, item in enumerate(items)
                          if item.artifact_kind == "SINGLE_PART")
        part = items[part_index]
        audit = tuple((key, "RP-DIFFERENT" if key == "package_id" else value)
                      for key, value in part.audit)
        items[part_index] = dataclasses.replace(part, audit=audit)
        broken = dataclasses.replace(sheet.package, items=tuple(items))
        refusals = fa._identity_refusals(broken)
        assert any("own audit records" in reason for reason in refusals)

    def test_the_manifest_preserves_source_hash_and_citation(self, sheet):
        manifest = json.loads((sheet.package_dir / "project-manifest.json").read_text())
        connection_drawings = [d for d in manifest["drawings"]
                               if d.get("artifact_kind") is None]
        assert len(connection_drawings) == 2
        for drawing in connection_drawings:
            observed = dict(drawing["observed"])
            assert observed["source_document_sha256"] == SOURCE_DOCUMENT_SHA256
            assert observed["source_material_list_citation"]
            assert observed["source_material_list_citation_full"] == \
                SOURCE_MATERIAL_LIST_CITATION
            assert observed["source_drawing"] == JOURNEY_SOURCE_DRAWING_ID

    def test_repeated_builds_are_deterministic(self, sheet):
        """Same inputs, same output directory -> the same manifest and drawing content.

        The manifest records the absolute artifact paths, so the repeat is built in the SAME
        directory; what is compared is the content, not two different temporary locations.
        ReportLab's per-save /ID and dates are the only permitted byte differences.
        """
        first_manifest = (sheet.package_dir / "project-manifest.json").read_bytes()
        first_drawings = {
            item.filename: (sheet.package_dir / "drawings" / item.filename).read_bytes()
            for item in sheet.package.items
        }
        repeat = _build(sheet.root)
        repeated_manifest = (repeat.package_dir / "project-manifest.json").read_bytes()
        assert _normalised_manifest(json.loads(first_manifest)) == \
            _normalised_manifest(json.loads(repeated_manifest))
        for filename, original in first_drawings.items():
            repeated = (repeat.package_dir / "drawings" / filename).read_bytes()
            assert _strip_per_save_metadata(original) == _strip_per_save_metadata(repeated), \
                filename

    def test_the_supplemental_views_are_byte_identical_when_rebuilt(self):
        """The two source-reference views carry their own identity, not the clock.

        They are not package ITEMS, so the loop above does not cover them. ReportLab's
        per-save metadata is suppressed with `invariant=1`; a per-run timestamp would make
        the same pinned evidence produce a different artifact on every build.
        """
        first = build_selby_005_views()
        second = build_selby_005_views()
        assert [view.drawing_number for view in first] == [
            "SHEET005-OVERALL", "SHEET005-SECTION-CC"]
        assert [view.pdf_bytes for view in first] == [view.pdf_bytes for view in second]


# ======================================================================================
# 5. Binding and fail-closed behaviour.
# ======================================================================================
class TestBinding:
    def test_a_list_from_another_page_is_refused(self):
        reasons = material_list.source_material_list_binding_reasons(
            SOURCE_MATERIAL_LIST, source_drawing_id=SOURCE_DRAWING_ID,
            source_page=SOURCE_PAGE_NUMBER + 1)
        assert reasons and "page" in reasons[0]

    def test_a_list_from_another_drawing_is_refused(self):
        reasons = material_list.source_material_list_binding_reasons(
            SOURCE_MATERIAL_LIST, source_drawing_id="ANOTHER-DRAWING",
            source_page=SOURCE_PAGE_NUMBER)
        assert reasons and "drawing" in reasons[0]

    def test_an_unbound_list_is_accepted_when_the_connection_records_no_address(self):
        assert material_list.source_material_list_binding_reasons(
            SOURCE_MATERIAL_LIST, source_drawing_id=None, source_page=None) == ()
