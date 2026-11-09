"""M1.11B — A007 ASSEMBLY ELEVATION: SYNTHETIC, OFFLINE PROOFS.

WHAT THIS PROVES
================
The A3-landscape reproduction demonstrator is deterministic, prints every value the frozen
A007 specification states, keeps every conflict visible, draws only the elements its
geometry/evidence gate permits, and cannot present itself as an engineering-approved or
fabrication-ready drawing.

Every test is hermetic: the module reads the frozen specification and the existing PDF
primitives, never ASSY/FABS/GA, a model or the network. The generated PDF is written only
under pytest's `tmp_path`.
"""
from __future__ import annotations

import ast
import dataclasses
import hashlib
import io
import re
from pathlib import Path

import pytest
from pypdf import PdfReader
from reportlab.pdfbase.pdfmetrics import stringWidth

from app.cad_engine import a007_reproduction_spec as spec_module
from app.drawing_generator import a007_assembly_elevation as module
from app.drawing_generator import pdf_builder as pb

SPEC = spec_module.A007_REPRODUCTION_SPEC


@pytest.fixture(scope="module")
def pdf_bytes() -> bytes:
    return module.build_a007_assembly_elevation_pdf()


@pytest.fixture(scope="module")
def pdf_text(pdf_bytes: bytes) -> str:
    reader = PdfReader(io.BytesIO(pdf_bytes))
    assert len(reader.pages) == 1
    return " ".join((reader.pages[0].extract_text() or "").split())


def _overlaps(first: module.LayoutBox, second: module.LayoutBox) -> bool:
    return (
        first.x0 < second.x1 and second.x0 < first.x1
        and first.y0 < second.y1 and second.y0 < first.y1)


# ======================================================================================
# 1. Fingerprint, page, determinism.
# ======================================================================================
def test_the_frozen_specification_fingerprint_is_unchanged():
    assert SPEC.fingerprint == module.EXPECTED_SPEC_FINGERPRINT
    assert module.elevation_manifest()["spec_fingerprint"] == SPEC.fingerprint


def test_the_pdf_is_one_a3_landscape_page_and_is_byte_deterministic(pdf_bytes):
    second = module.build_a007_assembly_elevation_pdf()
    assert pdf_bytes == second
    assert hashlib.sha256(pdf_bytes).hexdigest() == hashlib.sha256(second).hexdigest()
    assert len(pdf_bytes) > 1000

    reader = PdfReader(io.BytesIO(pdf_bytes))
    assert len(reader.pages) == 1
    box = reader.pages[0].mediabox
    assert float(box.width) > float(box.height)
    assert float(box.width) == pytest.approx(1190.55, abs=0.1)
    assert float(box.height) == pytest.approx(841.89, abs=0.1)


def test_the_pdf_can_be_written_and_hashed(pdf_bytes, tmp_path):
    path = tmp_path / "a007_assembly_elevation.pdf"
    path.write_bytes(pdf_bytes)
    assert path.read_bytes() == pdf_bytes
    assert hashlib.sha256(path.read_bytes()).hexdigest() == (
        hashlib.sha256(pdf_bytes).hexdigest())


# ======================================================================================
# 2. Every printed value matches the specification.
# ======================================================================================
def test_every_schedule_value_matches_the_frozen_specification(pdf_text):
    assert f"MATERIAL SCHEDULE — {SPEC.row_count} ROWS / {SPEC.occurrence_count} " \
           "OCCURRENCES (SOURCE-STATED)" in pdf_text
    for row in SPEC.rows:
        prefix = f"{row.mark} {row.section} {row.grade} {row.length_mm}"
        assert prefix in pdf_text, prefix
        assert row.mark in pdf_text
        assert row.section in pdf_text
        assert row.grade in pdf_text
    assert "PL038 75X10FL 300+ 200 2" in pdf_text
    assert "† PL038 QTY 2 IS A CONFLICT (2 vs 1 + 1)" in pdf_text

    # The displayed marks are the case-preserved printed marks.
    for mark in ("006X", "032X", "035X"):
        assert mark in pdf_text


def test_all_eight_printed_dimensions_are_present(pdf_text):
    for dimension in SPEC.dimensions:
        assert str(dimension.value_mm) in pdf_text
    assert module.DIMENSION_DISPLAY_LINE in pdf_text
    assert "7821 overall" in pdf_text
    assert "7645 between verticals" in pdf_text
    assert "88 left end" in pdf_text
    assert "88 right end" in pdf_text
    assert "105 left chain" in pdf_text
    assert "100 left chain" in pdf_text
    assert "2772 left member" in pdf_text
    assert "2777 right member" in pdf_text


def test_identity_notes_and_provenance_are_extractable(pdf_text):
    assert "A007 — ASSEMBLY ELEVATION — REPRODUCTION DEMONSTRATOR" in pdf_text
    assert "DRAWING A007" in pdf_text
    assert "REV 2" in pdf_text
    assert "PAGE 7" in pdf_text
    assert spec_module.ASSY_SHA256 in pdf_text
    assert SPEC.fingerprint in pdf_text
    assert "REPRODUCTION_SPECIFICATION" in pdf_text

    for note in SPEC.notes:
        assert note.text in pdf_text
    assert "HOLES: 22 mm (A007) vs 14 mm (FABS 006X) — UNRESOLVED; NO HOLES DRAWN." \
        in pdf_text
    assert "LOCATED WELD / BOLT / HOLE GEOMETRY: NOT ESTABLISHED" in pdf_text
    assert "PLATES / PL038 POSITION: NOT ESTABLISHED" in pdf_text

    assert "STRUCTURAL S-SERIES: NO A007 MEMBERSHIP STATEMENT" in pdf_text
    assert "FABS / GA / PFC: COMPARISON EVIDENCE — NOT READ DURING GENERATION." \
        in pdf_text
    assert "ENG APPROVED: NO" in pdf_text
    assert "FAB READY: NO" in pdf_text
    assert "READINESS: NO" in pdf_text
    assert "COMPARISON PHASE: NOT STARTED" in pdf_text

    # The title-block date and material are values the frozen specification states.
    source_issue = next(
        conflict for conflict in SPEC.conflicts
        if conflict.conflict_id == "source-issue-governing-not-established")
    assert any("30-04-18" in str(statement.value)
               for statement in source_issue.statements)
    assert "30-04-18" in pdf_text
    assert any(note.text == "STEEL GRADE 300+" for note in SPEC.notes)
    assert "300+" in pdf_text


# ======================================================================================
# 3. Every conflict remains visible and unresolved.
# ======================================================================================
def test_all_seven_conflicts_are_visible_and_unresolved(pdf_text):
    assert set(module.CONFLICT_DISPLAY) == {
        conflict.conflict_id for conflict in SPEC.conflicts}
    assert len(SPEC.conflicts) == 7
    for conflict in SPEC.conflicts:
        line = module.CONFLICT_DISPLAY[conflict.conflict_id]
        assert line.startswith("UNRESOLVED — ")
        assert line in pdf_text, line
    assert "RESOLUTION: UNRESOLVED FOR ALL 7 CONFLICTS — NO VALUE CHOSEN." in pdf_text
    assert pdf_text.count("UNRESOLVED") >= 7

    assert "A007 2 vs FABS 032X 1 vs 035X 1" in pdf_text
    assert "A007 22 mm vs FABS 006X 14 mm" in pdf_text
    assert "CAPTURE 006x/032x/035x" in pdf_text
    assert "71x12PL/320" in pdf_text
    assert "180x6PL" in pdf_text
    assert "NULL SECTION/LENGTH/QTY" in pdf_text
    assert "30/5/18" in pdf_text


# ======================================================================================
# 4. No unsupported geometry or readiness claim.
# ======================================================================================
def test_no_unsupported_geometry_is_drawn(pdf_text):
    assert "SECTIONS A-A / B-B: CUT LOCATIONS NOT ESTABLISHED — NOT PLACED." \
        in pdf_text
    assert "LOCATED CONNECTION GEOMETRY NOT ESTABLISHED" in pdf_text
    for line in module.OMITTED_GEOMETRY:
        assert line in pdf_text, line
    assert "Ø" not in pdf_text
    assert "BOLT GROUP" not in pdf_text
    assert "WELD SYMBOL" not in pdf_text
    assert "COORDINATE X" not in pdf_text


def test_every_visual_element_is_classified_and_unestablished_ones_are_not_drawn():
    element_ids = {element.element_id for element in module.VISUAL_ELEMENTS}
    assert len(element_ids) == len(module.VISUAL_ELEMENTS)
    for element in module.VISUAL_ELEMENTS:
        assert element.classification in module.ELEMENT_CLASSES
        assert element.basis
    assert module.DRAWN_ELEMENT_IDS | module.OMITTED_ELEMENT_IDS == element_ids
    assert not (module.DRAWN_ELEMENT_IDS & module.OMITTED_ELEMENT_IDS)
    assert module.OMITTED_ELEMENT_IDS == {
        element.element_id for element in module.VISUAL_ELEMENTS
        if element.classification == module.ELEMENT_NOT_ESTABLISHED}
    assert module.DRAWN_ELEMENT_IDS == {
        element.element_id for element in module.VISUAL_ELEMENTS
        if element.classification != module.ELEMENT_NOT_ESTABLISHED}
    assert "structural-membership" in module.OMITTED_ELEMENT_IDS
    assert "3d-placement" in module.OMITTED_ELEMENT_IDS
    assert "hole-geometry" in module.OMITTED_ELEMENT_IDS
    assert "located-welds" in module.OMITTED_ELEMENT_IDS


def test_review_marking_and_non_readiness_are_present(pdf_text):
    assert "PILOT REVIEW — NOT FOR CONSTRUCTION" in pdf_text
    assert pdf_text.count("PILOT REVIEW — NOT FOR CONSTRUCTION") >= 2
    assert "NOT A FABRICATION-READY DRAWING" in pdf_text
    assert "NO ENGINEERING OR DIMENSIONAL VERIFICATION" in pdf_text

    manifest = module.elevation_manifest()
    readiness = manifest["readiness"]
    assert readiness["review_required"] is True
    assert readiness["engineering_approved"] is False
    assert readiness["fabrication_ready"] is False
    assert readiness["readiness_claimed"] is False
    assert readiness["comparison_phase_started"] is False


# ======================================================================================
# 5. M1.11D — the audit corrections.
# ======================================================================================
def test_the_035x_label_is_adjacent_to_its_right_member():
    """The 035X mark label is anchored to the band it names, not to free space."""
    boxes = module.vertical_member_label_boxes()
    rows = {row.mark: row for row in SPEC.rows}
    horizontal = rows["006X"]
    right_centre = (
        module.ELEVATION_X0_MM
        + (horizontal.length_mm - module.END_OFFSET_MM) * module.PRESENTATION_SCALE)
    band_x0 = right_centre - module.MEMBER_BAND_MM / 2.0
    band_x1 = right_centre + module.MEMBER_BAND_MM / 2.0

    label_x0, label_x1 = boxes["035X"]
    gap = max(band_x0 - label_x1, label_x0 - band_x1, 0.0)
    assert gap <= module.MEMBER_LABEL_MAX_GAP_MM
    assert band_x0 - module.MEMBER_LABEL_MAX_GAP_MM <= label_x1
    assert label_x1 <= band_x1 + module.MEMBER_LABEL_MAX_GAP_MM
    # It cannot be read as the left member's label.
    assert label_x0 > boxes["032X"][1]

    # The left label is anchored to the left member in the same way.
    left = boxes["032X"]
    left_centre = module.ELEVATION_X0_MM + module.END_OFFSET_MM * module.PRESENTATION_SCALE
    left_band = (
        left_centre - module.MEMBER_BAND_MM / 2.0,
        left_centre + module.MEMBER_BAND_MM / 2.0)
    assert max(left_band[0] - left[1], left[0] - left_band[1], 0.0) <= (
        module.MEMBER_LABEL_MAX_GAP_MM)


def test_the_scale_declaration_is_presentation_only_and_self_consistent(pdf_text):
    assert "OUTPUT SCALE" in pdf_text
    assert module.OUTPUT_SCALE_LABEL in pdf_text
    assert module.OUTPUT_SCALE_NOTE in pdf_text
    # The old contradictory, unsourced "NTS" declaration is gone.
    assert "NTS" not in pdf_text.split()


def test_document_control_and_adjacency_notices_are_present(pdf_text):
    assert module.DOCUMENT_CONTROL_NOTICE in pdf_text
    assert module.ADJACENCY_NOTICE in pdf_text
    assert "PILOT REVIEW — NOT FOR CONSTRUCTION" in pdf_text
    assert "NOT A FABRICATION-READY DRAWING" in pdf_text


def test_no_printed_text_is_below_the_minimum_note_size(pdf_bytes):
    stream = (
        PdfReader(io.BytesIO(pdf_bytes)).pages[0].get_contents().get_data()
        .decode("latin-1"))
    sizes = [float(match.group(1))
             for match in re.finditer(r"/F\d+ ([\d.]+) Tf", stream)]
    assert sizes
    assert min(sizes) >= module.MIN_NOTE_FONT_SIZE


def test_the_document_control_and_adjacency_notes_are_classified():
    by_id = {element.element_id: element for element in module.VISUAL_ELEMENTS}
    for element_id in ("document-control-notice", "member-adjacency-note"):
        assert by_id[element_id].classification == module.ELEMENT_PRESENTATION_ONLY
        assert element_id in module.DRAWN_ELEMENT_IDS


# ======================================================================================
# 6. Layout integrity.
# ======================================================================================
def test_layout_boxes_are_inside_the_content_margin_and_do_not_overlap():
    assert len({box.box_id for box in module.LAYOUT_BOXES}) == len(module.LAYOUT_BOXES)
    for box in module.LAYOUT_BOXES:
        assert box.x0 >= 16.0
        assert box.y0 >= 16.0
        assert box.x1 <= pb.PAGE_WIDTH_MM - 16.0
        assert box.y1 <= pb.PAGE_HEIGHT_MM - 16.0
    for index, first in enumerate(module.LAYOUT_BOXES):
        for second in module.LAYOUT_BOXES[index + 1:]:
            assert not _overlaps(first, second), (first.box_id, second.box_id)
    module._validate_layout()


def test_schedule_cells_and_note_lines_fit_without_clipping():
    for row in SPEC.rows:
        qty = f"{row.quantity} †" if row.mark == "PL038" else str(row.quantity)
        values = (row.mark, row.section, row.grade, str(row.length_mm), qty)
        for (_, _, _, max_width_mm), value in zip(module.SCHEDULE_COLUMNS, values):
            assert stringWidth(value, "Helvetica", 7.0) <= (
                max_width_mm * 72.0 / 25.4)

    notes = tuple(note.text for note in SPEC.notes) + (
        "HOLES: 22 mm (A007) vs 14 mm (FABS 006X) — UNRESOLVED; NO HOLES DRAWN.",
        "LOCATED WELD / BOLT / HOLE GEOMETRY: NOT ESTABLISHED — GENERAL WELD NOTE ONLY.",
        "PLATES / PL038 POSITION: NOT ESTABLISHED — SCHEDULE ONLY.",
        "ASSY.pdf page 7 A007 general notes; conflict and omission statements from "
        "the frozen specification.",
    )
    notes_box = next(
        box for box in module.LAYOUT_BOXES if box.box_id == "general-notes")
    inner_width_pt = (notes_box.x1 - notes_box.x0 - 4.0) * 72.0 / 25.4
    for line in notes:
        assert stringWidth(line, *pb.FONT_INFO_LABEL) <= inner_width_pt


def test_the_manifest_classifies_every_element_without_rendering():
    manifest = module.elevation_manifest()
    assert manifest["schema"] == module.SHEET_SCHEMA
    assert manifest["pilot_marking"] == module.PILOT_MARKING
    assert manifest["row_count"] == 8
    assert manifest["occurrence_count"] == 12
    assert manifest["conflict_ids"] == [
        conflict.conflict_id for conflict in SPEC.conflicts]
    assert len(manifest["visual_elements"]) == len(module.VISUAL_ELEMENTS)
    assert manifest["drawn_element_ids"] == sorted(module.DRAWN_ELEMENT_IDS)
    assert manifest["omitted_element_ids"] == sorted(module.OMITTED_ELEMENT_IDS)
    assert manifest["omitted_geometry"] == list(module.OMITTED_GEOMETRY)
    assert len(manifest["layout_boxes"]) == len(module.LAYOUT_BOXES)


def test_the_module_is_offline_and_does_not_read_comparison_documents():
    source = Path(module.__file__).read_text()
    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    assert imported == {
        "__future__",
        "dataclasses",
        "io",
        "typing",
        "reportlab.pdfbase.pdfmetrics",
        "reportlab.pdfgen",
        "app.cad_engine",
        "app.drawing_generator",
        "app.drawing_generator.errors",
    }
    app_names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("app."):
            app_names.update(alias.name for alias in node.names)
    assert app_names == {"a007_reproduction_spec", "pdf_builder", "DrawingValidationError"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id != "open"
    roots = {name.split(".")[0] for name in imported}
    for forbidden in ("pypdf", "anthropic", "openai", "requests", "httpx", "cadquery",
                      "subprocess", "sqlite3", "psycopg", "supabase", "PIL"):
        assert forbidden not in roots, forbidden
