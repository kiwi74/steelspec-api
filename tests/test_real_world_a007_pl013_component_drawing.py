"""A007 PL013 — FIRST GENUINE-SOURCE COMPONENT DRAWING (ENVELOPE ONLY).

WHAT THIS PROVES
================
PL013 is one of the eight source-stated A007 rows: ``75X12FL``, grade ``300+``,
length 200 mm, quantity 2, on ASSY.pdf page 7 (drawing A007, revision 2).  The
designation yields a 75 mm x 12 mm flat-bar section, so the component's supported
envelope is a 75 x 200 x 12 mm rectangular blank.

The test builds that blank through the existing plate/component-detail path, asserts
the actual PDF text and vector content, and verifies the saved artifact with the
existing single-part identity checker.

WHAT IT DOES NOT CLAIM
======================
The source does not establish this plate's holes, cuts, chamfers, bends, datum,
placement, contact face or weld.  The package's general notes conflict (A007 p7 says
22 mm holes; the 006X sheet says 14 mm), so the drawing chooses no diameter and draws
no hole.  It is an INCOMPLETE component-level geometry demonstrator, not an approved
fabrication drawing.
"""
from __future__ import annotations

import datetime
import hashlib
import json
from pathlib import Path

import pytest
from pypdf import PdfReader

from app.cad_engine.a007_pl013_component import (
    ASSY_PDF_SHA256,
    DISCLAIMER,
    LENGTH_MM,
    MARK,
    MATERIAL,
    NOTE_CONFLICT,
    NOTE_HOLES,
    QUANTITY,
    SECTION,
    THICKNESS_MM,
    WIDTH_MM,
    ComponentDrawingRefused,
    build_envelope_solid,
    parse_flat_section,
    render_component,
    source_refs,
    validate_source_section,
)
from app.cad_engine.drawing_dispatch import SinglePartArtifactExpectation
from app.cad_engine.drawing_output_verification import (
    CHECK_PASSED,
    _single_part_identity_check,
)
from app.drawing_generator.interface import source_references_from_refs

from tests.source_paths import sarsfield_candidates, sarsfield_source_dir

SOURCE_ROOT = sarsfield_source_dir() or sarsfield_candidates()[0]
ASSY_PDF = SOURCE_ROOT / "ASSY.pdf"
FABS_PDF = SOURCE_ROOT / "FABS.pdf"
CAPTURE = Path(__file__).resolve().parents[1] / "tests" / "data" / "sarsfield_fabs_page_extractions.json"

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


def _expectation(path: Path) -> SinglePartArtifactExpectation:
    return SinglePartArtifactExpectation(
        path=path,
        piece_mark=MARK,
        section=SECTION,
        length_mm=LENGTH_MM,
        quantity=QUANTITY,
        plate_detail_required=True,
        plate_dimensions_mm=(WIDTH_MM, LENGTH_MM, THICKNESS_MM),
        plate_holes_not_stated=True,
        plate_incomplete_notes=(NOTE_HOLES, NOTE_CONFLICT),
        source_references=source_references_from_refs(source_refs()),
        source_document_sha256=ASSY_PDF_SHA256,
    )


# ======================================================================================
# 1. GENUINE SOURCE EVIDENCE.
# ======================================================================================
@needs_source_pdfs
class TestGenuineSourceEvidence:
    def test_the_source_hashes_are_the_pinned_bytes(self):
        assert hashlib.sha256(ASSY_PDF.read_bytes()).hexdigest() == ASSY_PDF_SHA256
        assert len(PdfReader(str(ASSY_PDF)).pages) == 7
        assert len(PdfReader(str(FABS_PDF)).pages) == 51

    def test_a007_page_seven_states_the_pl013_row(self):
        text = _text(ASSY_PDF)
        assert "MARKED A007" in text
        assert "PL013 75X12FL 300+ 200 2" in text
        assert "ALL HOLES 22 mm DIAM UNO" in text
        assert "STEEL GRADE 300+" in text

    def test_the_006x_component_sheet_names_pl013(self):
        text = _text(FABS_PDF)
        assert "PL013 75X12FL 300+ 200 2" in text
        assert "ALL HOLES 14 mm DIAM UNO" in text
        assert "A007 1 1 1" in text

    def test_the_known_capture_defects_are_recorded_not_repaired(self):
        """The committed FABS p6 capture disagrees with the PDF; the fixture is untouched."""
        pages = json.loads(CAPTURE.read_text())
        page6 = next(page for page in pages if page["page_number"] == 6)
        members = {member["mark"]: member for member in page6["raw_members"]}
        assert (members["PL022"]["section"], members["PL022"]["length_mm"]) == (
            "71x12PL", 320)
        assert members["PL027"]["section"] == "180x6PL"
        assert (members["PL013"]["section"], members["PL013"]["length_mm"],
                members["PL013"]["quantity"]) == (None, None, None)
        # The PDF states the values the capture lost or contradicted.
        text = _text(FABS_PDF)
        assert "PL022 68X10PL 300+ 175 2" in text
        assert "PL027 180X6FL 300+ 246 1" in text
        assert "PL013 75X12FL 300+ 200 2" in text


# ======================================================================================
# 2. COMPONENT IDENTITY AND DIMENSIONS.
# ======================================================================================
class TestComponentIdentity:
    def test_the_selected_component_is_the_source_row(self):
        assert (MARK, SECTION, LENGTH_MM, QUANTITY, MATERIAL) == (
            "PL013", "75X12FL", 200.0, 2, "300+")

    def test_the_designation_parses_to_the_supported_envelope(self):
        assert parse_flat_section("75X12FL") == (75.0, 12.0, "FL")
        assert validate_source_section("75X12FL") == (75.0, 12.0)

    def test_a_different_designation_is_refused(self):
        with pytest.raises(ComponentDrawingRefused):
            validate_source_section("75X10FL")
        with pytest.raises(ComponentDrawingRefused):
            parse_flat_section("200X75PFC")

    def test_the_envelope_is_a_rectangular_blank(self):
        solid = build_envelope_solid()
        bounds = solid.BoundingBox()
        assert (bounds.xlen, bounds.ylen, bounds.zlen) == (75.0, 200.0, 12.0)
        assert round(solid.Volume(), 6) == 75.0 * 200.0 * 12.0
        assert len(solid.Faces()) == 6


# ======================================================================================
# 3. THE DRAWING.
# ======================================================================================
class TestTheDrawing:
    def test_it_carries_identity_dimensions_and_source(self, tmp_path):
        artifact = render_component(tmp_path / "PL013.pdf",
                                    date=datetime.date(2026, 10, 25))
        text = _text(artifact.path)
        for fragment in (
            "MARK PL013", "SECTION 75X12FL", "LENGTH 200 mm", "QTY 2",
            "MATERIAL 300+", "PLATE: 75 × 200 × 12 mm",
            "Sarsfield ASSY", "drawing A007", "rev 2", "page 7",
            "SOURCE SHA-256", ASSY_PDF_SHA256,
            "DRAWING NO. A007-PL013", "REV A", "DATE 25/10/2026",
        ):
            assert fragment in text, fragment
        assert artifact.path.is_file()

    def test_it_distinguishes_supported_geometry_from_unresolved_features(self, tmp_path):
        artifact = render_component(tmp_path / "PL013.pdf",
                                    date=datetime.date(2026, 10, 25))
        text = _text(artifact.path)
        assert "PLATE — HOLES NOT DRAWN" in text
        assert "INCOMPLETE — HOLES NOT DRAWN" in text
        assert NOTE_HOLES in text
        assert "OMITTED FEATURES ARE NOT ABSENT FEATURES" in text
        assert "NOT AN APPROVED FABRICATION DRAWING" in text
        assert DISCLAIMER in text
        assert "NO SOURCE DATUM OR PLACEMENT" in text
        assert "PROJECT-WIDE A007: CONFLICTED" in text
        assert "PL038 QTY 2 vs 1+1" in text and "NOT SETTLED" in text

    def test_the_competing_hole_notes_are_disclosed_without_choosing(self, tmp_path):
        artifact = render_component(tmp_path / "PL013.pdf",
                                    date=datetime.date(2026, 10, 25))
        text = _text(artifact.path)
        assert "22 mm HOLES" in text
        assert "14 mm" in text
        assert "NOT RECONCILED" in text
        assert "NO DIAMETER CHOSEN" in text
        assert NOTE_CONFLICT in text

    def test_no_hole_or_pattern_is_drawn_or_claimed(self, tmp_path):
        artifact = render_component(tmp_path / "PL013.pdf",
                                    date=datetime.date(2026, 10, 25))
        text = _text(artifact.path)
        for forbidden in ("HOLES:", "PATTERN:", "Ø", "NO_HOLES", "HOLES: NONE",
                          "REVIEWED NO_HOLES"):
            assert forbidden not in text, forbidden
        assert _curve_operators(artifact.path) == 0
        assert "PLATE OUTLINE (REVIEWED):" not in text

    def test_pl038_is_not_selected_as_a_component(self, tmp_path):
        artifact = render_component(tmp_path / "PL013.pdf",
                                    date=datetime.date(2026, 10, 25))
        text = _text(artifact.path)
        assert "MARK PL038" not in text
        # PL038 appears only as the project-wide conflict disclosure.
        assert "PL038 QTY 2 vs 1+1 — NOT SETTLED" in text


# ======================================================================================
# 4. ARTIFACT INTEGRITY AND VERIFICATION.
# ======================================================================================
class TestArtifact:
    def test_the_saved_artifact_matches_its_recorded_hash(self, tmp_path):
        artifact = render_component(tmp_path / "PL013.pdf",
                                    date=datetime.date(2026, 10, 25))
        assert hashlib.sha256(artifact.path.read_bytes()).hexdigest() == artifact.sha256

    def test_repeated_builds_are_byte_identical(self, tmp_path):
        one = render_component(tmp_path / "one.pdf", date=datetime.date(2026, 10, 25))
        two = render_component(tmp_path / "two.pdf", date=datetime.date(2026, 10, 25))
        assert one.path.read_bytes() == two.path.read_bytes()
        assert one.sha256 == two.sha256

    def test_the_existing_single_part_checker_accepts_the_sheet(self, tmp_path):
        artifact = render_component(tmp_path / "PL013.pdf",
                                    date=datetime.date(2026, 10, 25))
        check = _single_part_identity_check(artifact.path, _expectation(artifact.path))
        assert check.status == CHECK_PASSED, check.detail

    def test_an_implicit_date_is_refused(self, tmp_path):
        with pytest.raises(TypeError):
            render_component(tmp_path / "PL013.pdf", date=None)
