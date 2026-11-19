"""A007 PLATE COMPONENTS — THE REMAINING SOURCE-STATES PLATE ROWS (ENVELOPE ONLY).

WHAT THIS PROVES
================
The A007 assembly sheet states three further plate rows beyond the PL013 first proof:

    PL022  68X10PL  300+  175 mm  qty 2
    PL026  90X6FL   300+  247 mm  qty 2
    PL027  180X6FL  300+  246 mm  qty 1

Each is built as its own rectangular envelope through the existing component plate-detail
path, and every saved artifact is checked by the existing single-part identity verifier.
The component sheet (FABS drawing 006X page 6) prints the same row, so the two documents
AGREE on every value drawn.

PL038 is DELIBERATELY REFUSED.  Its geometry is source-stated, but its quantity is not:
A007 page 7 says QTY 2, while the 032X and 035X component sheets (FABS pages 26 and 29)
each say QTY 1 for A007 — 1 + 1.  The project refuses to choose, so this module produces no
PL038 drawing and no title block states a quantity.

WHAT IT DOES NOT CLAIM
======================
The source establishes no hole, cut, chamfer, bend, datum, placement, contact face or weld.
The competing general notes (A007 page 7: 22 mm holes; the component sheets: 14 mm holes)
are disclosed and NOT reconciled: no diameter is chosen and no hole is drawn.  These are
INCOMPLETE component-level geometry demonstrators, never approved fabrication drawings.
"""
from __future__ import annotations

import datetime
import hashlib
import json
from pathlib import Path

import pytest
from pypdf import PdfReader

from app.cad_engine.a007_plate_components import (
    A007_PLATE_ROWS,
    ASSY_PDF_SHA256,
    DISCLAIMER,
    FABS_PDF_SHA256,
    NOTE_HOLES,
    PL038_QUANTITY_STATEMENTS,
    PROJECT_WIDE_CONFLICT_NOTE,
    ComponentArtifact,
    ComponentDrawingRefused,
    build_envelope_solid,
    extra_info,
    note_conflict,
    parse_flat_section,
    render_component,
    row_for,
    source_refs,
    validate_row_section,
)
from app.cad_engine.drawing_dispatch import SinglePartArtifactExpectation
from app.cad_engine.drawing_output_verification import (
    CHECK_PASSED,
    _single_part_identity_check,
)
from app.drawing_generator.interface import source_references_from_refs
from tests.source_paths import sarsfield_path

ASSY_PDF = sarsfield_path("ASSY.pdf")
FABS_PDF = sarsfield_path("FABS.pdf")
SOURCE_ROOT = ASSY_PDF.parent
CAPTURE = Path(__file__).resolve().parents[1] / "tests" / "data" / "sarsfield_fabs_page_extractions.json"

DATE = datetime.date(2026, 10, 25)
MARKS = tuple(sorted(A007_PLATE_ROWS))

#: mark -> (section, width, thickness, length, quantity), exactly as the source prints the row.
EXPECTED = {
    "PL022": ("68X10PL", 68.0, 10.0, 175.0, 2),
    "PL026": ("90X6FL", 90.0, 6.0, 247.0, 2),
    "PL027": ("180X6FL", 180.0, 6.0, 246.0, 1),
}

needs_source_pdfs = pytest.mark.skipif(
    not (ASSY_PDF.is_file() and FABS_PDF.is_file()),
    reason=(
        f"the verified Sarsfield source PDFs are not present at {SOURCE_ROOT}; the "
        "byte-anchored source checks are SKIPPED, not passed"),
)


def _text(path: Path) -> str:
    return " ".join(" ".join((page.extract_text() or "").split())
                    for page in PdfReader(str(path)).pages)


def _curve_operators(path: Path) -> int:
    count = 0
    for page in PdfReader(str(path)).pages:
        data = page.get_contents().get_data().decode("latin-1")
        for line in data.splitlines():
            if line.strip() in ("c", "v", "y"):
                count += 1
    return count


def _expectation(mark: str, path: Path) -> SinglePartArtifactExpectation:
    row = A007_PLATE_ROWS[mark]
    _section, width, thickness, _length, quantity = EXPECTED[mark]
    return SinglePartArtifactExpectation(
        path=path,
        piece_mark=row.mark,
        section=row.section,
        length_mm=row.length_mm,
        quantity=quantity,
        plate_detail_required=True,
        plate_dimensions_mm=(width, row.length_mm, thickness),
        plate_holes_not_stated=True,
        plate_incomplete_notes=(NOTE_HOLES, note_conflict(row)),
        source_references=source_references_from_refs(source_refs(mark)),
        source_document_sha256=ASSY_PDF_SHA256,
    )


# ======================================================================================
# 1. GENUINE SOURCE EVIDENCE.
# ======================================================================================
@needs_source_pdfs
class TestGenuineSourceEvidence:
    def test_the_source_hashes_are_the_pinned_bytes(self):
        assert hashlib.sha256(ASSY_PDF.read_bytes()).hexdigest() == ASSY_PDF_SHA256
        assert hashlib.sha256(FABS_PDF.read_bytes()).hexdigest() == FABS_PDF_SHA256
        assert len(PdfReader(str(ASSY_PDF)).pages) == 7
        assert len(PdfReader(str(FABS_PDF)).pages) == 51

    def test_a007_page_seven_states_each_remaining_row(self):
        text = _text(ASSY_PDF)
        assert "PL022 68X10PL 300+ 175 2" in text
        assert "PL026 90X6FL 300+ 247 2" in text
        assert "PL027 180X6FL 300+ 246 1" in text
        assert "ALL HOLES 22 mm DIAM UNO" in text

    def test_the_006x_component_sheet_states_the_same_rows(self):
        text = " ".join((PdfReader(str(FABS_PDF)).pages[5].extract_text() or "").split())
        assert "PL022 68X10PL 300+ 175 2" in text
        assert "PL026 90X6FL 300+ 247 2" in text
        assert "PL027 180X6FL 300+ 246 1" in text
        assert "ALL HOLES 14 mm DIAM UNO" in text

    def test_the_pl038_quantity_statements_are_the_project_conflict(self):
        assy = _text(ASSY_PDF)
        assert "PL038 75X10FL 300+ 200 2" in assy
        pages = PdfReader(str(FABS_PDF)).pages
        for index, drawing in ((25, "032X"), (28, "035X")):
            text = " ".join((pages[index].extract_text() or "").split())
            assert f"{drawing} 2" in text
            assert "PL038 75X10FL 300+ 200 1" in text
        assert PL038_QUANTITY_STATEMENTS == (2, 1, 1)

    def test_the_known_capture_defects_are_recorded_not_repaired(self):
        """The committed FABS p6 capture disagrees for PL022/PL027; it is untouched."""
        pages = json.loads(CAPTURE.read_text())
        page6 = next(page for page in pages if page["page_number"] == 6)
        members = {member["mark"]: member for member in page6["raw_members"]}
        assert (members["PL022"]["section"], members["PL022"]["length_mm"]) == (
            "71x12PL", 320)
        assert members["PL027"]["section"] == "180x6PL"
        # PL026's committed capture row agrees with the PDF.
        assert (members["PL026"]["section"], members["PL026"]["length_mm"],
                members["PL026"]["quantity"]) == ("90x6FL", 247, 2)
        # The PDF states the values the capture lost or contradicted.
        text = _text(FABS_PDF)
        assert "PL022 68X10PL 300+ 175 2" in text
        assert "PL027 180X6FL 300+ 246 1" in text


# ======================================================================================
# 2. COMPONENT IDENTITY AND DIMENSIONS.
# ======================================================================================
class TestComponentIdentity:
    @pytest.mark.parametrize("mark", MARKS)
    def test_the_selected_rows_are_the_source_rows(self, mark):
        row = A007_PLATE_ROWS[mark]
        section, width, thickness, length, quantity = EXPECTED[mark]
        assert (row.section, row.length_mm, row.quantity, row.grade) == (
            section, length, quantity, "300+")
        assert parse_flat_section(row.section) == (width, thickness, section[-2:])

    @pytest.mark.parametrize("mark", MARKS)
    def test_the_envelope_is_a_rectangular_blank(self, mark):
        _section, width, thickness, length, _quantity = EXPECTED[mark]
        solid = build_envelope_solid(mark)
        bounds = solid.BoundingBox()
        assert (bounds.xlen, bounds.ylen, bounds.zlen) == (width, length, thickness)
        assert round(solid.Volume(), 6) == width * length * thickness
        assert len(solid.Faces()) == 6

    def test_a_different_designation_is_refused(self):
        with pytest.raises(ComponentDrawingRefused):
            validate_row_section("PL022", "68X12PL")
        with pytest.raises(ComponentDrawingRefused):
            validate_row_section("PL027", "180X6PL")
        with pytest.raises(ComponentDrawingRefused):
            validate_row_section("PL022", "200X75PFC")

    def test_an_unknown_or_foreign_mark_is_refused(self):
        with pytest.raises(ComponentDrawingRefused):
            row_for("PL999")
        # PL013 is proven by its own module, not re-rendered here.
        with pytest.raises(ComponentDrawingRefused):
            row_for("PL013")

    def test_pl038_is_not_a_row_this_module_draws(self):
        with pytest.raises(ComponentDrawingRefused) as excinfo:
            row_for("PL038")
        assert "PL038" in str(excinfo.value)


# ======================================================================================
# 3. PL038 — THE QUANTITY CONFLICT REFUSES THE DRAWING.
# ======================================================================================
class TestPl038IsRefused:
    def test_the_refusal_names_both_quantity_statements(self):
        with pytest.raises(ComponentDrawingRefused) as excinfo:
            render_component("PL038", Path("/tmp/never-written-PL038.pdf"), date=DATE)
        message = str(excinfo.value)
        assert "QTY 2" in message
        assert "QTY 1" in message
        assert "1 + 1" in message
        assert "No quantity is chosen" in message
        assert "no PL038 component drawing is produced" in message

    def test_no_solid_or_drawing_is_produced(self, tmp_path):
        target = tmp_path / "PL038.pdf"
        with pytest.raises(ComponentDrawingRefused):
            build_envelope_solid("PL038")
        with pytest.raises(ComponentDrawingRefused):
            render_component("PL038", target, date=DATE)
        assert not target.exists()

    def test_the_pl038_surface_still_appears_as_a_project_disclosure(self, tmp_path):
        artifact = render_component("PL022", tmp_path / "PL022.pdf", date=DATE)
        text = _text(artifact.path)
        assert "PL038 QTY 2 vs 1+1" in text
        assert "NOT SETTLED" in text


# ======================================================================================
# 4. THE DRAWINGS.
# ======================================================================================
class TestTheDrawings:
    @pytest.mark.parametrize("mark", MARKS)
    def test_it_carries_identity_dimensions_and_source(self, mark, tmp_path):
        row = A007_PLATE_ROWS[mark]
        _section, width, thickness, _length, _quantity = EXPECTED[mark]
        artifact = render_component(mark, tmp_path / f"{mark}.pdf", date=DATE)
        text = _text(artifact.path)
        for fragment in (
            f"MARK {mark}", f"SECTION {row.section}",
            f"LENGTH {row.length_mm:g} mm", f"QTY {row.quantity}",
            f"MATERIAL {row.grade}",
            f"PLATE: {width:g} × {row.length_mm:g} × {thickness:g} mm",
            "Sarsfield ASSY", "drawing A007", "rev 2", "page 7",
            "SOURCE SHA-256", ASSY_PDF_SHA256,
            f"DRAWING NO. A007-{mark}", "REV A", "DATE 25/10/2026",
            "PLATE — HOLES NOT DRAWN", "INCOMPLETE — HOLES NOT DRAWN",
            NOTE_HOLES, note_conflict(row),
            "OMITTED FEATURES ARE NOT ABSENT FEATURES",
            "NOT AN APPROVED FABRICATION DRAWING", DISCLAIMER,
            "NO SOURCE DATUM OR PLACEMENT", PROJECT_WIDE_CONFLICT_NOTE,
        ):
            assert fragment in text, (mark, fragment)
        assert artifact.path.is_file()

    @pytest.mark.parametrize("mark", MARKS)
    def test_it_discloses_the_competing_hole_notes_without_choosing(self, mark, tmp_path):
        artifact = render_component(mark, tmp_path / f"{mark}.pdf", date=DATE)
        text = _text(artifact.path)
        assert "A007 p7: 22 mm HOLES;" in text
        assert "006X p6: 14 mm" in text
        assert "NOT RECONCILED" in text
        assert "NO DIAMETER CHOSEN" in text

    @pytest.mark.parametrize("mark", MARKS)
    def test_it_cites_the_component_sheet_and_its_bytes(self, mark, tmp_path):
        row = A007_PLATE_ROWS[mark]
        artifact = render_component(mark, tmp_path / f"{mark}.pdf", date=DATE)
        text = _text(artifact.path)
        assert (
            f"COMPONENT SHEET: Sarsfield FABS drawing {row.component_drawing} "
            f"rev 2 page {row.component_page}" in text)
        assert f"SOURCE SHA-256 — FABS.pdf: {FABS_PDF_SHA256}" in text

    @pytest.mark.parametrize("mark", ["PL022", "PL027"])
    def test_a_capture_defect_is_disclosed_and_not_repaired(self, mark, tmp_path):
        artifact = render_component(mark, tmp_path / f"{mark}.pdf", date=DATE)
        text = _text(artifact.path)
        assert A007_PLATE_ROWS[mark].capture_defect in text
        assert "CAPTURE NOT REPAIRED" in text

    def test_pl026_carries_no_capture_defect_because_its_capture_agrees(self, tmp_path):
        artifact = render_component("PL026", tmp_path / "PL026.pdf", date=DATE)
        assert "CAPTURE NOT REPAIRED" not in _text(artifact.path)
        assert all("CAPTURE NOT REPAIRED" not in line
                   for line in extra_info("PL026"))

    @pytest.mark.parametrize("mark", MARKS)
    def test_no_hole_or_pattern_is_drawn_or_claimed(self, mark, tmp_path):
        artifact = render_component(mark, tmp_path / f"{mark}.pdf", date=DATE)
        text = _text(artifact.path)
        for forbidden in ("HOLES:", "PATTERN:", "Ø", "NO_HOLES", "HOLES: NONE",
                          "REVIEWED NO_HOLES"):
            assert forbidden not in text, (mark, forbidden)
        assert _curve_operators(artifact.path) == 0
        assert "PLATE OUTLINE (REVIEWED):" not in text


# ======================================================================================
# 5. ARTIFACT INTEGRITY AND VERIFICATION.
# ======================================================================================
class TestArtifact:
    @pytest.mark.parametrize("mark", MARKS)
    def test_the_saved_artifact_matches_its_recorded_hash(self, mark, tmp_path):
        artifact = render_component(mark, tmp_path / f"{mark}.pdf", date=DATE)
        assert isinstance(artifact, ComponentArtifact)
        assert hashlib.sha256(artifact.path.read_bytes()).hexdigest() == artifact.sha256

    @pytest.mark.parametrize("mark", MARKS)
    def test_repeated_builds_are_byte_identical(self, mark, tmp_path):
        one = render_component(mark, tmp_path / "one.pdf", date=DATE)
        two = render_component(mark, tmp_path / "two.pdf", date=DATE)
        assert one.path.read_bytes() == two.path.read_bytes()
        assert one.sha256 == two.sha256

    @pytest.mark.parametrize("mark", MARKS)
    def test_the_existing_single_part_checker_accepts_the_sheet(self, mark, tmp_path):
        artifact = render_component(mark, tmp_path / f"{mark}.pdf", date=DATE)
        check = _single_part_identity_check(artifact.path, _expectation(mark, artifact.path))
        assert check.status == CHECK_PASSED, check.detail

    @pytest.mark.parametrize("mark", MARKS)
    def test_an_implicit_date_is_refused(self, mark, tmp_path):
        with pytest.raises(TypeError):
            render_component(mark, tmp_path / f"{mark}.pdf", date=None)
