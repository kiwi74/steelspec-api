"""SARSFIELD PL036 — FIRST GENUINE-SOURCE FABRICATION FEATURE.

WHAT THIS PROVES
================
A DEDICATED fitting drawing states one component's fabrication feature completely:

    FOR CONSTRUCTION/FITS.pdf, page 37, drawing PL036, revision 2
    SHA-256 1650d9afdb2f7974398accc22baa284659c6ddaf039f4aa824231aafddfa7c9f
    90X10FL x 230, 1 required, steel grade 300+
    35 / 160 / 35 and 45 / 45, general note "HLS 24 mm DIA UNO"

That is TWO Ø24 through-holes, 35 mm from each 230-mm end (160 mm apart) and 45 mm
from each 230-mm long edge — on the plate's 90-mm width centreline.  The positions
and diameter are printed on this sheet; the component drawing does not derive them.

The assembly sheet (FABS p3, drawing 003 rev 2) corroborates the same feature as
"2 x 24" with 79/81 measured from the member centreline.  Those are rounded
member-centre offsets of the dedicated 35/195, and are recorded as corroboration,
not used as a datum.  The 1 mm difference is explained on the sheet, not hidden.

WHAT THIS DOES NOT PROVE
========================
No other hole, cut, chamfer, bend, weld, contact face or 3D placement.  The
dedicated drawing does not print "THRU"; through-ness is a declared drafting
convention.  Only the existing single-part identity/disclosure presence check is
applied — no dimensional or engineering verification.  Engineering approval and
fabrication readiness remain FALSE.
"""
from __future__ import annotations

import datetime
import hashlib
import math
import re
from pathlib import Path

import pytest
from pypdf import PdfReader
from reportlab.pdfbase.pdfmetrics import stringWidth

from app.cad_engine.sarsfield_003_pl036_component import (
    ASSEMBLY_CORROBORATION,
    CORROBORATING_DRAWING_NUMBER,
    CORROBORATING_PAGE,
    CORROBORATING_REVISION,
    DISCLAIMER,
    EXTRA_INFO,
    FABS_PDF_SHA256,
    FITS_PDF_SHA256,
    GRADE,
    HOLE_DIAMETER_MM,
    HOLE_EDGE_OFFSETS_MM,
    HOLE_LINE_ACROSS_MM,
    HOLE_SPACING_MM,
    LENGTH_MM,
    MARK,
    QUANTITY,
    SECTION,
    SOURCE_DRAWING_NUMBER,
    SOURCE_PAGE,
    SOURCE_REVISION,
    THICKNESS_MM,
    WIDTH_MM,
    artifact_expectation,
    assembly_source_refs,
    build_holed_plate_solid,
    hole_centres_mm,
    render_component,
    source_refs,
)
from app.cad_engine.drawing_output_verification import (
    CHECK_PASSED,
    _single_part_identity_check,
)
from app.drawing_generator.interface import source_references_from_refs

SOURCE_ROOT = Path("/Users/chad/Downloads/Blair docs/60 Sarsfield")
FITS_PDF = SOURCE_ROOT / "FOR CONSTRUCTION" / "FITS.pdf"
FABS_PDF = SOURCE_ROOT / "FABS.pdf"
TRANSMITTAL = SOURCE_ROOT / "FOR CONSTRUCTION" / "Transmittal 2 Sarsfield.pdf"
TRANSMITTAL_SHA256 = (
    "b9db285fb4936ef29db5eb2c24d749eaa8ad0e5fdbb1cbbf40d4c07bc9de4911")
DATE = datetime.date(2026, 10, 25)

needs_fits = pytest.mark.skipif(
    not FITS_PDF.is_file(),
    reason=(
        f"the dedicated PL036 source {FITS_PDF} is not present; the byte-anchored "
        "source checks are SKIPPED, not passed"))
needs_fabs = pytest.mark.skipif(
    not FABS_PDF.is_file(),
    reason=(
        f"the assembly source {FABS_PDF} is not present; the corroboration checks "
        "are SKIPPED, not passed"))
needs_transmittal = pytest.mark.skipif(
    not TRANSMITTAL.is_file(),
    reason="the FOR CONSTRUCTION transmittal is not present; the currency check is skipped")


def _page_text(path: Path, page_number: int) -> str:
    page = PdfReader(str(path)).pages[page_number - 1]
    return " ".join((page.extract_text() or "").split())


def _text(path: Path) -> str:
    return " ".join(" ".join((page.extract_text() or "").split())
                    for page in PdfReader(str(path)).pages)


def _content_stream(path: Path) -> str:
    return PdfReader(str(path)).pages[0].get_contents().get_data().decode("latin-1")


def _curve_count(path: Path) -> int:
    return sum(
        1 for line in _content_stream(path).splitlines()
        if line.split()[-1:] in (["c"], ["v"], ["y"])
    )


def _circle_centres_pt(path: Path) -> tuple[tuple[float, float], ...]:
    lines = [line for line in _content_stream(path).splitlines()
             if line.split()[-1:] == ["c"]]
    centres: list[tuple[float, float]] = []
    for index in range(0, len(lines), 4):
        xs: list[float] = []
        ys: list[float] = []
        for line in lines[index:index + 4]:
            numbers = [float(value) for value in re.findall(r"-?\d+\.?\d*", line)]
            xs.extend(numbers[0::2])
            ys.extend(numbers[1::2])
        centres.append(((min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0))
    return tuple(centres)


# ======================================================================================
# 1. GENUINE SOURCE EVIDENCE — byte-anchored, SKIPPED (never passed) if absent.
# ======================================================================================
@needs_fits
class TestDedicatedSourceEvidence:
    def test_the_dedicated_drawing_hash_and_page_count(self):
        assert hashlib.sha256(FITS_PDF.read_bytes()).hexdigest() == FITS_PDF_SHA256
        assert len(PdfReader(str(FITS_PDF)).pages) == 69

    def test_page_thirty_seven_is_drawing_pl036_revision_two(self):
        text = _page_text(FITS_PDF, SOURCE_PAGE)
        assert "PL036 2" in text
        assert "REQUIRED AS DRAWN MARKED PL036" in text
        assert "90X10FL X 230" in text
        assert "ISSUE DATE" in text and "30/04/18" in text

    def test_the_dedicated_drawing_prints_both_positions_and_the_diameter(self):
        text = _page_text(FITS_PDF, SOURCE_PAGE)
        assert "35 160 35" in text
        assert "45 45" in text
        assert "90" in text and "230" in text
        assert "HLS 24 mm DIA UNO" in text
        assert "STEEL GRADE 300+" in text
        assert "TOTAL WT 1.6 kg" in text

    def test_the_dedicated_drawing_states_no_other_hole_diameter(self):
        text = _page_text(FITS_PDF, SOURCE_PAGE)
        assert "HLS 24 mm DIA UNO" in text
        assert "14 mm" not in text
        assert "22 mm" not in text

    @needs_transmittal
    def test_the_transmittal_lists_pl036_revision_two_as_fabrication(self):
        assert hashlib.sha256(
            TRANSMITTAL.read_bytes()).hexdigest() == TRANSMITTAL_SHA256
        text = _page_text(TRANSMITTAL, 3)
        assert "PL036 2" in text
        assert "FITTING" in text and "FABRICATION" in text


@needs_fabs
class TestAssemblyCorroboration:
    def test_the_assembly_sheet_states_the_same_callout_and_offsets(self):
        text = _page_text(FABS_PDF, CORROBORATING_PAGE)
        assert f"PL036 90X10FL 300+ 230 1" in text
        assert "2 x 24" in text
        assert "79" in text and "81" in text

    def test_the_assembly_sheet_has_no_general_hole_diameter_note(self):
        text = _page_text(FABS_PDF, CORROBORATING_PAGE)
        assert "ALL WELDS 6 mm CONT. F.W (SP E48XX)UNO" in text
        assert "ALL HOLES" not in text
        assert "DIAM" not in text


# ======================================================================================
# 2. SOURCE FACTS AND THE RECORDED CORROBORATION (NOT A DATUM).
# ======================================================================================
class TestSourceFacts:
    def test_the_component_identity_is_the_dedicated_drawing(self):
        assert (MARK, SECTION, GRADE, LENGTH_MM, QUANTITY) == (
            "PL036", "90X10FL", "300+", 230.0, 1)
        assert (WIDTH_MM, THICKNESS_MM) == (90.0, 10.0)
        assert (SOURCE_DRAWING_NUMBER, SOURCE_REVISION, SOURCE_PAGE) == (
            "PL036", "2", 37)

    def test_the_printed_dimensions_are_the_drawn_ones(self):
        assert HOLE_DIAMETER_MM == 24.0
        assert HOLE_EDGE_OFFSETS_MM == (35.0, 35.0)
        assert HOLE_SPACING_MM == 160.0
        assert HOLE_LINE_ACROSS_MM == 45.0
        assert 35.0 + 160.0 + 35.0 == LENGTH_MM
        assert 45.0 + 45.0 == WIDTH_MM
        assert hole_centres_mm() == ((35.0, 45.0), (195.0, 45.0))

    def test_the_title_block_cites_the_dedicated_drawing(self):
        assert source_refs() == ({
            "drawing_id": "Sarsfield FITS",
            "drawing_number": "PL036",
            "revision": "2",
            "page": 37,
            "document_sha256": FITS_PDF_SHA256,
        },)
        assert source_references_from_refs(source_refs()) == (
            "Sarsfield FITS drawing PL036 rev 2 page 37",)

    def test_the_assembly_sheet_is_recorded_separately(self):
        assert assembly_source_refs() == ({
            "drawing_id": "Sarsfield FABS",
            "drawing_number": CORROBORATING_DRAWING_NUMBER,
            "revision": CORROBORATING_REVISION,
            "page": CORROBORATING_PAGE,
            "document_sha256": FABS_PDF_SHA256,
        },)
        assert "MEMBER centreline" in ASSEMBLY_CORROBORATION
        assert "dedicated PL036 drawing governs" in ASSEMBLY_CORROBORATION
        assert "corroboration, not used as a datum" in ASSEMBLY_CORROBORATION

    def test_the_sheet_states_the_absences_and_the_through_convention(self):
        joined = " ".join(EXTRA_INFO)
        assert "FITS p37" in joined and "PL036 REV 2" in joined
        assert "35 / 160 / 35" in joined and "45 / 45" in joined
        assert "79/81 MEMBER-CENTRE" in joined
        assert "NO CUT, CHAMFER, BEND, WELD, CONTACT OR PLACEMENT" in joined
        assert "THROUGH-HOLES: CONVENTION" in joined

    def test_every_info_line_fits_the_reserved_block(self):
        """Guards the clipping defect found when a 230 mm plate fills the region."""
        widths = {
            line: stringWidth(line, "Helvetica", 6.8) / 72 * 25.4
            for line in EXTRA_INFO
        }
        over = {line: width for line, width in widths.items() if width > 72.0}
        assert not over, over


# ======================================================================================
# 3. GEOMETRY — SYNTHETIC ARITHMETIC FROM THE PRINTED SOURCE FACTS.
# ======================================================================================
class TestGeometry:
    def test_the_plate_is_the_source_envelope(self):
        solid = build_holed_plate_solid()
        bounds = solid.BoundingBox()
        assert (bounds.xlen, bounds.ylen, bounds.zlen) == (
            LENGTH_MM, WIDTH_MM, THICKNESS_MM)
        assert len(solid.Faces()) == 8  # box + two cylindrical hole faces

    def test_exactly_two_hole_voids_at_the_printed_positions(self):
        solid = build_holed_plate_solid()
        centres = sorted(
            (round(wire.Center().x, 3), round(wire.Center().y, 3))
            for wire in solid.faces(">Z").innerWires()
        )
        assert centres == [(35.0, 45.0), (195.0, 45.0)]

    def test_the_volume_is_the_plate_minus_the_two_holes(self):
        expected = (
            LENGTH_MM * WIDTH_MM * THICKNESS_MM
            - 2 * math.pi * (HOLE_DIAMETER_MM / 2.0) ** 2 * THICKNESS_MM
        )
        assert build_holed_plate_solid().Volume() == pytest.approx(expected, abs=0.5)


# ======================================================================================
# 4. THE DRAWING — DRAWN FEATURE, DISCLOSURES, IDENTITY AND INTEGRITY.
# ======================================================================================
class TestTheDrawing:
    def test_it_carries_identity_dimensions_and_source(self, tmp_path):
        artifact = render_component(tmp_path / "PL036.pdf", date=DATE)
        text = _text(artifact.path)
        for fragment in (
            "MARK PL036", "SECTION 90X10FL", "LENGTH 230 mm", "QTY 1",
            "MATERIAL 300+", "PLATE: 230 × 90 × 10 mm",
            "HOLES: 2 × Ø24", "PATTERN: 160 H",
            "Sarsfield FITS", "drawing PL036", "rev 2", "page 37",
            "SOURCE SHA-256", FITS_PDF_SHA256,
            "DRAWING NO. 003-PL036", "REV A", "DATE 25/10/2026",
        ):
            assert fragment in text, fragment
        assert artifact.path.is_file()

    def test_the_drawn_chain_is_the_printed_35_160_35(self, tmp_path):
        artifact = render_component(tmp_path / "PL036.pdf", date=DATE)
        text = _text(artifact.path)
        assert "230 90 45 35 160 35" in text

    def test_it_draws_two_circles_on_the_centreline_at_160_mm(self, tmp_path):
        artifact = render_component(tmp_path / "PL036.pdf", date=DATE)
        assert _curve_count(artifact.path) == 8  # two circles x four Béziers
        centres = _circle_centres_pt(artifact.path)
        assert len(centres) == 2
        assert centres[0][1] == pytest.approx(centres[1][1], abs=0.01)
        assert abs(centres[1][0] - centres[0][0]) == pytest.approx(
            HOLE_SPACING_MM * 72 / 25.4, abs=0.05)

    def test_it_states_the_feature_the_corroboration_and_the_absences(self, tmp_path):
        artifact = render_component(tmp_path / "PL036.pdf", date=DATE)
        text = _text(artifact.path)
        for fragment in EXTRA_INFO:
            assert fragment in text, fragment
        assert "COMPONENT-LEVEL FEATURE DEMONSTRATOR" in text
        assert "NOT AN APPROVED FABRICATION DRAWING" in text
        assert DISCLAIMER in text

    def test_it_does_not_claim_a_reviewed_no_hole_state(self, tmp_path):
        artifact = render_component(tmp_path / "PL036.pdf", date=DATE)
        text = _text(artifact.path)
        for forbidden in ("HOLES: NONE", "REVIEWED NO_HOLES", "NO-HOLE PLATE"):
            assert forbidden not in text, forbidden

    def test_the_existing_single_part_checker_accepts_the_sheet(self, tmp_path):
        artifact = render_component(tmp_path / "PL036.pdf", date=DATE)
        check = _single_part_identity_check(
            artifact.path, artifact_expectation(artifact.path))
        assert check.status == CHECK_PASSED, check.detail

    def test_the_saved_artifact_matches_its_recorded_hash(self, tmp_path):
        artifact = render_component(tmp_path / "PL036.pdf", date=DATE)
        assert hashlib.sha256(artifact.path.read_bytes()).hexdigest() == artifact.sha256
        assert (artifact.mark, artifact.section, artifact.quantity) == (
            "PL036", "90X10FL", 1)
        assert artifact.source_document_sha256 == FITS_PDF_SHA256

    def test_repeated_builds_are_byte_identical(self, tmp_path):
        one = render_component(tmp_path / "one.pdf", date=DATE)
        two = render_component(tmp_path / "two.pdf", date=DATE)
        assert one.path.read_bytes() == two.path.read_bytes()
        assert one.sha256 == two.sha256

    def test_an_implicit_date_is_refused(self, tmp_path):
        with pytest.raises(TypeError):
            render_component(tmp_path / "PL036.pdf", date=None)

    def test_the_module_is_independent_of_the_a007_components(self):
        import app.cad_engine.sarsfield_003_pl036_component as module

        source = Path(module.__file__).read_text()
        assert "a007_pl013_component" not in source
        assert "a007_plate_components" not in source
