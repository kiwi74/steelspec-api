"""PL008 END PLATE — a source-backed COMPONENT-LEVEL geometry proof (Selby Square sheet 008).

WHAT THIS PROVES
================
The PL008 plate of Selby Square drawing `C1136`, sheet `008`, VIEW A-A — a `180X20FL` flat bar
cut to 340 mm with FOUR 22 mm holes — is built by the EXISTING production plate/hole geometry
(`app/cad_engine/connections.build_end_plate_with_holes`) from source values, with no carrier
member, no connection object and no gate bypass:

    180X20FL  (an EXACT catalogue row: width 180, thickness 20)
        -> plate 340 x 180 x 20 mm, four O22 holes at 170 x 90 with 85/45 edge distances
        -> build_end_plate_with_holes()  -> the plate solid, holes cut
        -> the holes MEASURED from that solid's own face (never copied from the spec)

The plate's identity is the catalogue's own `180X20FL` — not a suffix fallback and not a
near-match substitution — and every dimension asserted below is either read from the fixture or
MEASURED from the generated solid.

WHAT THIS DOES NOT PROVE — and must not be read as proving
=========================================================
  * It is a COMPONENT-LEVEL proof of ONE plate. It is NOT a connection, NOT an assembly and NOT
    an approved fabrication drawing.
  * The CARRIER (`310UB40`, 4541 mm) is NOT modelled, its identity is NOT resolved, and no
    carrier geometry is fabricated or implied anywhere here. This proof deliberately proceeds
    while that question remains open — a plate is a part in its own right.
  * The sheet's own `ALL WELDS 6 mm FWAR UNO` note is retained as SOURCE EVIDENCE only. **No
    weld is modelled**: no weld solid, no weld symbol, no joint and no weld length is drawn or
    implied, and the component sheet says so in its own words.

THE SHEET IS FITTED TO THE PLATE (the previous layout limitation, now fixed)
==========================================================================
The component layout is derived from the plate's OWN measured bounds
(`pdf_builder._component_layout` against `COMPONENT_PLATE_REGION_MM`): this 340 x 180 mm plate
is drawn at scale **0.7833** from origin (54.85, 120.0), occupying 266.3 x 141.0 mm — inside the
reserved region, clear of the left height chain, the bottom width/chain, the right hole chain
and information block, the demonstrator note and the title block. The region's lower edge also
keeps the whole hole chain above the source-notes band. Scaling changes the DRAWING only — the
measured bounds, holes and volume below are unchanged.

SOURCE TRACEABILITY (Selby Square C1136, sheet 008, VIEW A-A)
============================================================
    material list   PL008  180X20FL  300  340  1  0.14  9.6
    plate detail    `340` with `85 | 170 | 85`; `180` with `45 | 90 | 45`; `4 x 22`
    notes block     ALL WELDS 6 mm FWAR UNO        (source evidence only — never modelled)
"""
from __future__ import annotations

import dataclasses
import datetime
import json
import math
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://pl008-plate.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "pl008-placeholder-not-a-credential")

import pytest  # noqa: E402
import cadquery as cq  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.cad_engine.connections import build_end_plate_with_holes  # noqa: E402
from app.cad_engine.weld_requirements import WeldRequirement  # noqa: E402
from app.drawing_generator.errors import DrawingValidationError  # noqa: E402
from app.drawing_generator.interface import (  # noqa: E402
    generate_component_plate_detail_pdf,
    generate_fabrication_drawing_pdf,
)
from app.engineering_data.section_catalogue import CatalogueMatcher  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
FIXTURE = REPO / "tests" / "data" / "selby_square_pages_6_10_extractions.json"
PAGE_NUMBER = 8
MEMBER_MARK = "PL008"
SHEET_ISSUE_DATE = datetime.date(2018, 10, 10)

# --- source values, from the drawing's own detail and material list (sheet 008) --------------
PLATE_SECTION = "180X20FL"              # the exact catalogue designation
PLATE_LENGTH_MM = 340.0                 # the `340` chain, and the material list's LENGTH
PLATE_WIDTH_MM = 180.0                  # the flat bar's width, from the designation
PLATE_THICKNESS_MM = 20.0               # the flat bar's thickness, from the designation
HOLE_DIAMETER_MM = 22.0                 # the detail's `4 x 22`
HOLE_QUANTITY = 4
SPACING_ALONG_LENGTH_MM = 170.0         # the detail's `85 | 170 | 85`
SPACING_ACROSS_WIDTH_MM = 90.0          # the detail's `45 | 90 | 45`
EDGE_ALONG_LENGTH_MM = 85.0
EDGE_ACROSS_WIDTH_MM = 45.0

#: The sheet's own general weld note, retained as SOURCE EVIDENCE. It is never modelled.
SOURCE_WELD_NOTE = "ALL WELDS 6 mm FWAR UNO"
SOURCE_WELD_NOTE_SOURCE = "Selby Square C1136 sheet 008, notes block"


def _page() -> dict:
    return next(p for p in json.loads(FIXTURE.read_text()) if p.get("page_number") == PAGE_NUMBER)


def _member_row() -> dict:
    """PL008's row, VERBATIM from the fixture — never typed into this file."""
    rows = [m for m in _page()["raw_members"] if m.get("mark") == MEMBER_MARK]
    assert len(rows) == 1, rows
    return rows[0]


def _build_plate():
    """PL008's plate, through the EXISTING production builder. No carrier, no member."""
    return build_end_plate_with_holes(
        {"width": PLATE_LENGTH_MM, "height": PLATE_WIDTH_MM, "thickness": PLATE_THICKNESS_MM},
        {"diameter": HOLE_DIAMETER_MM, "quantity": HOLE_QUANTITY,
         "horizontal_spacing": SPACING_ALONG_LENGTH_MM,
         "vertical_spacing": SPACING_ACROSS_WIDTH_MM},
        MEMBER_MARK,
    )


def _measured_holes(solid):
    """(x, y, diameter) per hole, MEASURED from the plate's own face — never from the spec."""
    face = next(f for f in solid.Faces() if abs(f.normalAt().z - 1.0) < 1e-9)
    holes = []
    for wire in face.innerWires():
        centre, box = wire.Center(), wire.BoundingBox()
        holes.append((round(centre.x, 3), round(centre.y, 3), round(box.xlen, 3)))
    return sorted(holes)


def _flat_text(path) -> str:
    return " ".join((PdfReader(str(path)).pages[0].extract_text() or "").split())


# ======================================================================================
# 1. Source traceability, and the exact catalogue identity.
# ======================================================================================
class TestTheSource:
    def test_the_member_values_come_from_the_fixture(self):
        row = _member_row()
        assert row["mark"] == "PL008"
        assert row["section"] == "180x20FL"
        assert row["length_mm"] == 340
        assert row["quantity"] == 1
        assert row["member_type"] == "plate"

    def test_the_catalogue_identity_is_exact_not_a_fallback(self):
        """EXACT means the catalogue's own row IS the drawn token. The matcher's only other
        route — the '.0'..'.9' suffix fallback — returns a DIFFERENT name, so name-equality is
        the exact-identity test, and no sibling may exist for a fallback to have taken."""
        matcher = CatalogueMatcher()
        matched = matcher.match(PLATE_SECTION)
        assert matched is not None
        assert matched["name"].upper() == PLATE_SECTION.upper()
        assert [matcher.match(f"{PLATE_SECTION}.{d}") for d in range(10)] == [None] * 10
        assert matched["width"] == PLATE_WIDTH_MM and matched["thickness"] == PLATE_THICKNESS_MM
        assert matched["family"]                       # the authoritative source family

    def test_the_source_chains_account_for_the_plate(self):
        assert EDGE_ALONG_LENGTH_MM * 2 + SPACING_ALONG_LENGTH_MM == PLATE_LENGTH_MM
        assert EDGE_ACROSS_WIDTH_MM * 2 + SPACING_ACROSS_WIDTH_MM == PLATE_WIDTH_MM

    def test_the_weld_note_is_source_evidence_and_is_not_modelled(self):
        """The sheet's note is retained verbatim as evidence; nothing here models a weld, and no
        weld field is set on anything this test builds."""
        assert SOURCE_WELD_NOTE == "ALL WELDS 6 mm FWAR UNO"
        solid = _build_plate()
        for not_modelled in ("welds", "weld_solids", "weld_geometry"):
            assert not hasattr(solid, not_modelled), not_modelled


# ======================================================================================
# 2. The geometry, measured from the solid.
# ======================================================================================
class TestThePlateGeometry:
    def test_the_plate_measures_exactly_the_source_dimensions(self):
        box = _build_plate().BoundingBox()
        assert (box.xlen, box.ylen, box.zlen) == (340.0, 180.0, 20.0)

    def test_the_solid_contains_exactly_four_circular_voids(self):
        solid = _build_plate()
        holes = _measured_holes(solid)
        assert len(holes) == HOLE_QUANTITY
        assert {d for _x, _y, d in holes} == {HOLE_DIAMETER_MM}

    def test_the_holes_are_measured_at_the_source_centres(self):
        """The four centres, MEASURED from the geometry: 85/255 from the plate's own X origin and
        45/135 from its Y origin — the source's `85 | 170 | 85` and `45 | 90 | 45`."""
        assert _measured_holes(_build_plate()) == [
            (85.0, 45.0, 22.0), (85.0, 135.0, 22.0),
            (255.0, 45.0, 22.0), (255.0, 135.0, 22.0),
        ]

    def test_the_measured_spans_are_the_source_spacings(self):
        holes = _measured_holes(_build_plate())
        xs = sorted({x for x, _y, _d in holes})
        ys = sorted({y for _x, y, _d in holes})
        assert xs[1] - xs[0] == SPACING_ALONG_LENGTH_MM
        assert ys[1] - ys[0] == SPACING_ACROSS_WIDTH_MM

    def test_the_volume_is_the_plate_minus_four_through_holes(self):
        solid = _build_plate()
        expected = (PLATE_LENGTH_MM * PLATE_WIDTH_MM * PLATE_THICKNESS_MM
                    - HOLE_QUANTITY * math.pi * (HOLE_DIAMETER_MM / 2) ** 2 * PLATE_THICKNESS_MM)
        assert solid.Volume() == pytest.approx(expected, abs=1e-6)
        assert solid.Volume() < PLATE_LENGTH_MM * PLATE_WIDTH_MM * PLATE_THICKNESS_MM


# ======================================================================================
# 3. The component detail sheet, through the existing entry point.
# ======================================================================================
class TestTheComponentDetail:
    def _draw(self, tmp_path, name="PL008-component-detail.pdf"):
        return generate_component_plate_detail_pdf(
            _build_plate(), tmp_path / name, mark=MEMBER_MARK, section=PLATE_SECTION,
            length_mm=PLATE_LENGTH_MM, quantity=_member_row()["quantity"], material="300",
            revision="A", date=SHEET_ISSUE_DATE,
        )

    def test_it_is_a_valid_non_empty_one_page_component_sheet(self, tmp_path):
        produced = self._draw(tmp_path)
        assert produced.exists() and produced.stat().st_size > 0
        assert len(PdfReader(str(produced)).pages) == 1

    def test_the_sheet_carries_the_measured_geometry_and_the_component_identity(self, tmp_path):
        box = _build_plate().BoundingBox()
        text = _flat_text(self._draw(tmp_path))
        assert f"PLATE: {box.xlen:g} × {box.ylen:g} × {box.zlen:g} mm" in text
        assert f"HOLES: {HOLE_QUANTITY} × Ø{HOLE_DIAMETER_MM:g}" in text
        assert f"PATTERN: {SPACING_ALONG_LENGTH_MM:g} H × {SPACING_ACROSS_WIDTH_MM:g} V" in text
        for expected in ("PL008", "180X20FL", "340 mm", "300"):
            assert expected in text, expected

    def test_the_sheet_fits_the_plate_to_the_page(self, tmp_path):
        """The fitted layout puts the plate inside the reserved region — the defect this
        milestone fixed — and every drawn value is still the measured one."""
        from app.drawing_generator.pdf_builder import (
            COMPONENT_MIN_SCALE,
            COMPONENT_PLATE_REGION_MM,
            _component_layout,
        )

        box = _build_plate().BoundingBox()
        origin, scale = _component_layout(box)
        left, bottom, right, top = COMPONENT_PLATE_REGION_MM
        assert COMPONENT_MIN_SCALE <= scale <= 1.0
        assert origin[0] >= left and origin[1] >= bottom
        assert origin[0] + box.xlen * scale <= right
        assert origin[1] + box.ylen * scale <= top
        assert self._draw(tmp_path).exists()

    def test_it_is_a_component_detail_and_not_a_connection_drawing(self, tmp_path):
        text = _flat_text(self._draw(tmp_path))
        assert f"{HOLE_QUANTITY}-HOLE PLATE — COMPONENT DETAIL" in text
        assert "COMPONENT-LEVEL GEOMETRY DEMONSTRATOR" in text
        assert "NOT AN APPROVED FABRICATION DRAWING" in text
        for not_claimed in ("MEMBER A", "MEMBER B", "CONNECTION", "BOLTS", "STATUS", "FAB-PL008"):
            assert not_claimed not in text, not_claimed


class TestTheComponentEntryPoint:
    """The entry point's FAIL-CLOSED behaviour for inputs it must never draw."""

    def test_an_incomplete_plate_is_refused_rather_than_filled_in(self, tmp_path):
        """A hole-less plate is not this entry point's case, and the refusal writes nothing."""
        bare = cq.Solid.makeBox(PLATE_LENGTH_MM, PLATE_WIDTH_MM, PLATE_THICKNESS_MM)
        target = tmp_path / "bare.pdf"
        with pytest.raises(DrawingValidationError):
            generate_component_plate_detail_pdf(bare, target, mark=MEMBER_MARK,
                                                section=PLATE_SECTION, length_mm=PLATE_LENGTH_MM,
                                                quantity=1)
        assert not target.exists()


# ======================================================================================
# 4. The optional source-notes block — the weld REQUIREMENT, never a located weld.
# ======================================================================================
SHEET_WELD_NOTE = "ALL WELDS 6 mm FWAR UNO"
SHEET_WELD_NOTE_SOURCE = "Selby Square C1136 sheet 008, notes block"


def _defined_weld_requirement() -> WeldRequirement:
    """The sheet-008 requirement, as the validated model states it."""
    return WeldRequirement(
        weld_type="fillet", size_mm=6.0, all_round=True, default_scope=True,
        source_drawing="Selby Square C1136", source_page=PAGE_NUMBER,
        source_notes_block=SHEET_WELD_NOTE_SOURCE,
    )


class TestTheWeldRequirementNotes:
    """The weld requirement reaches the sheet as a SOURCE-ATTRIBUTED REQUIREMENT — a note, not
    geometry: nothing here places, sizes on the sheet, or draws a weld."""

    def _draw(self, tmp_path, **overrides):
        kwargs = dict(
            mark=MEMBER_MARK, section=PLATE_SECTION, length_mm=PLATE_LENGTH_MM,
            quantity=_member_row()["quantity"], material="300", revision="A",
            date=SHEET_ISSUE_DATE,
        )
        kwargs.update(overrides)
        return generate_component_plate_detail_pdf(
            _build_plate(), tmp_path / "PL008-weld-requirement.pdf", **kwargs)

    def test_the_requirement_is_displayed_with_type_size_note_and_source(self, tmp_path):
        text = _flat_text(self._draw(
            tmp_path, general_notes=(SHEET_WELD_NOTE,),
            general_notes_source=SHEET_WELD_NOTE_SOURCE,
            weld_requirement=_defined_weld_requirement()))
        assert "NOTES" in text
        assert "WELD REQUIRED: FILLET 6 mm, ALL ROUND, UNLESS NOTED OTHERWISE" in text  # type + size
        assert "GENERAL SOURCE REQUIREMENT, NOT A LOCATED WELD" in text                 # not located
        assert SHEET_WELD_NOTE in text                                                  # verbatim
        assert f"SOURCE: {SHEET_WELD_NOTE_SOURCE}" in text                              # attribution

    def test_no_weld_symbol_location_length_or_extent_is_introduced(self, tmp_path):
        text = _flat_text(self._draw(
            tmp_path, general_notes=(SHEET_WELD_NOTE,),
            general_notes_source=SHEET_WELD_NOTE_SOURCE,
            weld_requirement=_defined_weld_requirement()))
        for not_drawn in ("WELD SYMBOL", "JOINT", "WELD LENGTH", "MM LONG", "X mm", "Y mm",
                          "Z mm", "ROTATION", "ATTACH"):
            assert not_drawn not in text, not_drawn
        # the required disclaimers are still present and unchanged
        assert "COMPONENT-LEVEL GEOMETRY DEMONSTRATOR" in text
        assert "NOT AN APPROVED FABRICATION DRAWING" in text

    def test_without_the_new_arguments_the_sheet_is_unchanged(self, tmp_path):
        """Omitting the notes shows no notes block: the default output is untouched."""
        text = _flat_text(self._draw(tmp_path))
        assert "NOTES" not in text and "WELD REQUIRED" not in text and "SOURCE:" not in text

    def test_a_note_without_its_source_is_refused(self, tmp_path):
        with pytest.raises(DrawingValidationError):
            self._draw(tmp_path, general_notes=(SHEET_WELD_NOTE,))

    @pytest.mark.parametrize("field,value", [("weld_type", "butt"), ("size_mm", 120.0),
                                             ("size_mm", 0.0)])
    def test_an_invalid_weld_requirement_is_refused_not_displayed(self, tmp_path, field, value):
        bad = dataclasses.replace(_defined_weld_requirement(), **{field: value})
        with pytest.raises(ValueError):
            self._draw(tmp_path, weld_requirement=bad)

    def test_a_notes_block_that_would_reach_the_title_block_is_refused(self, tmp_path):
        """Fail clearly rather than silently clipping or overlapping the title block."""
        with pytest.raises(DrawingValidationError):
            self._draw(tmp_path, general_notes=("A", "B", "C"),
                       general_notes_source=SHEET_WELD_NOTE_SOURCE)


# ======================================================================================
# 6. The demonstrator's own configuration: the source weld NOTE, verbatim + attributed.
#
# The PL008 demonstrator prints sheet 008's note as SOURCE EVIDENCE — the exact wording, with the
# notes block it came from — and models no weld from it. This pins that, and pins that a caller
# who supplies nothing keeps the output they had.
# ======================================================================================
class TestTheDemonstratorReproducesTheSourceNote:
    def _draw(self, tmp_path, **overrides):
        kwargs = dict(
            mark=MEMBER_MARK, section=PLATE_SECTION, length_mm=PLATE_LENGTH_MM,
            quantity=_member_row()["quantity"], material="300", revision="A", date=SHEET_ISSUE_DATE,
        )
        kwargs.update(overrides)
        return generate_component_plate_detail_pdf(
            _build_plate(), tmp_path / "PL008-source-note.pdf", **kwargs)

    def test_the_source_note_is_printed_verbatim_with_its_provenance(self, tmp_path):
        text = _flat_text(self._draw(
            tmp_path, general_notes=(SOURCE_WELD_NOTE,),
            general_notes_source=SOURCE_WELD_NOTE_SOURCE))
        assert SOURCE_WELD_NOTE in text                              # the sheet's own words
        assert f"SOURCE: {SOURCE_WELD_NOTE_SOURCE}" in text          # and where they came from

    def test_reproducing_the_note_models_no_weld_and_claims_nothing_new(self, tmp_path):
        text = _flat_text(self._draw(
            tmp_path, general_notes=(SOURCE_WELD_NOTE,),
            general_notes_source=SOURCE_WELD_NOTE_SOURCE))
        for not_modelled in ("WELD SYMBOL", "WELD LENGTH", "JOINT", "310UB40", "MEMBER A",
                             "CONNECTION LOCATION"):
            assert not_modelled not in text, not_modelled
        assert "6 mm FWAR weld are NOT modelled" in text             # the disclaimer is unchanged
        assert "NOT AN APPROVED FABRICATION DRAWING" in text


# ======================================================================================
# 7. Source-image verification — values read DIRECTLY from the rendered sheet 008.
#
# These were read off the sheet image that ships in this repo
# (`tests/data/selby_square_pages_6_10_extractions_page_images/page-8.png`, sheet C1136 008 REV A):
# the material list row `PL008 180X20FL 300 340 1 0.14 9.6` and the plate detail `340` /
# `85 | 170 | 85` / `45 | 90 | 45` / `4 x 22` / `180X20FL X 340`. Neither value is in the capture
# fixture, so these are INDEPENDENT of the extraction.
# ======================================================================================
SOURCE_AREA_M2 = 0.14            # the sheet's own AREA cell for PL008
SOURCE_WEIGHT_KG = 9.6           # the sheet's own WEIGHT cell for PL008
STEEL_DENSITY_KG_M3 = 7850.0     # the sheet's own grade-300 steel density convention


class TestTheSourceSheetCorroboratesThePlate:
    def test_the_lists_area_and_weight_agree_with_the_measured_plate(self):
        """The sheet's AREA (0.14 m2) is the plate's SURFACE area and its WEIGHT (9.6 kg) is the
        volume at 7850 kg/m3 — two cells, independent of the extraction, that together pin all
        three dimensions (340 x 180 x 20) from the source."""
        box = _build_plate().BoundingBox()
        length_m, width_m, thick_m = box.xlen / 1000, box.ylen / 1000, box.zlen / 1000
        surface_m2 = 2 * length_m * width_m + 2 * (length_m + width_m) * thick_m
        weight_kg = length_m * width_m * thick_m * STEEL_DENSITY_KG_M3
        assert round(surface_m2, 2) == SOURCE_AREA_M2
        assert round(weight_kg, 1) == SOURCE_WEIGHT_KG

    def test_the_chains_are_symmetric_so_the_datum_end_cannot_move_a_hole(self):
        """`85 | 170 | 85` and `45 | 90 | 45` are symmetric about the plate's centre, so measuring
        from EITHER end gives the same hole positions — the datum-end question that leaves PL028
        unresolved does not arise for PL008."""
        holes = _measured_holes(_build_plate())
        xs = sorted({x for x, _y, _d in holes})
        ys = sorted({y for _x, y, _d in holes})
        assert {round(PLATE_LENGTH_MM - x, 6) for x in xs} == set(xs)
        assert {round(PLATE_WIDTH_MM - y, 6) for y in ys} == set(ys)
