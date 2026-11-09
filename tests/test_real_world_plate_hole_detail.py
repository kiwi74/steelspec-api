"""J63G1 — the PLATE HOLE DETAIL: placing holes from a source, or refusing to.

WHAT THIS PROVES
================
`app.cad_engine.plate_hole_detail` places a plate's holes from the drawing's own dimension
chains ONLY when the call-out is complete and unambiguous; otherwise it returns the reasons and
NO coordinates. And `generate_component_plate_detail_pdf` draws a plate whose holes are not
established WITHOUT holes, under an INCOMPLETE heading that states why — never a guessed pattern
and never a blank, silent plate.

TWO PATHS, BOTH ASSERTED
========================
  * SUPPORTED GEOMETRY — the plate's own outline (250 x 155 x 12) is drawn from the solid, and a
    complete call-out with a stated datum resolves to exact hole centres.
  * AMBIGUITY / VALIDATION FAILURE — the genuinely-ambiguous PL028 detail (unstated datum end;
    `30` and `35` printed for one offset) resolves to NO coordinates, with both reasons named; and
    the sheet that carries them is INCOMPLETE.

The source values here are the drawing's own (Selby sheet 001, PL028: `2 x 18`, chains
`55|140|55` and `30|125`) — NOT the repo's `4 x O22` plate-hole test fixture, which the source
does not support.
"""
from __future__ import annotations

import datetime
import math
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://plate-hole.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "plate-hole-placeholder-not-a-credential")

import cadquery as cq  # noqa: E402
import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.cad_engine.connections import build_plate_with_hole_centres  # noqa: E402
from app.cad_engine.errors import GeometryValidationError  # noqa: E402
from app.cad_engine.plate_hole_detail import (  # noqa: E402
    DATUM_END,
    DATUM_START,
    PlateHoleDetail,
    resolve_hole_placement,
)
from app.drawing_generator.errors import DrawingValidationError  # noqa: E402
from app.drawing_generator.interface import generate_component_plate_detail_pdf  # noqa: E402

PLATE_ALONG_LENGTH_MM = 155.0     # the member length
PLATE_ALONG_WIDTH_MM = 250.0      # the flat bar's own width
PLATE_THICKNESS_MM = 12.0
SHEET_ISSUE_DATE = datetime.date(2018, 10, 10)
PLATE_SOURCE = "Selby Square C1136 sheet 001, PL028 plate detail"


def _plate_solid():
    """The plate as a solid, oriented so the sheet prints its width x length x thickness."""
    return cq.Solid.makeBox(PLATE_ALONG_WIDTH_MM, PLATE_ALONG_LENGTH_MM, PLATE_THICKNESS_MM)


def _detail(**overrides) -> PlateHoleDetail:
    fields = dict(
        quantity=2, diameter_mm=18.0,
        chain_along_length_mm=(30.0, 125.0), chain_along_width_mm=(55.0, 140.0, 55.0),
        source_drawing="Selby Square C1136", source_page=1, source_note=PLATE_SOURCE,
        datum_origin=None, competing_dimensions_mm=(30.0, 35.0),
    )
    fields.update(overrides)
    return PlateHoleDetail(**fields)


def _flat_text(path) -> str:
    return " ".join((PdfReader(str(path)).pages[0].extract_text() or "").split())


# ======================================================================================
# 1. The ambiguity — the genuine PL028 detail places NOTHING.
# ======================================================================================
class TestTheAmbiguousSource:
    def test_the_genuine_pl028_detail_places_no_holes(self):
        placement = resolve_hole_placement(
            _detail(), plate_along_length_mm=PLATE_ALONG_LENGTH_MM,
            plate_along_width_mm=PLATE_ALONG_WIDTH_MM)
        assert placement.resolved is False
        assert placement.centres == ()
        assert len(placement.reasons) == 2

    def test_it_names_the_unstated_datum_and_the_competing_dimensions(self):
        reasons = " ".join(resolve_hole_placement(
            _detail(), plate_along_length_mm=PLATE_ALONG_LENGTH_MM,
            plate_along_width_mm=PLATE_ALONG_WIDTH_MM).reasons)
        assert "which end" in reasons
        assert "30 mm and 35 mm" in reasons

    def test_a_stated_datum_alone_leaves_the_competing_dimension_blocking(self):
        placement = resolve_hole_placement(
            _detail(datum_origin=DATUM_START), plate_along_length_mm=PLATE_ALONG_LENGTH_MM,
            plate_along_width_mm=PLATE_ALONG_WIDTH_MM)
        assert placement.resolved is False and placement.centres == ()

    def test_a_chain_that_does_not_close_is_refused(self):
        placement = resolve_hole_placement(
            _detail(datum_origin=DATUM_START, competing_dimensions_mm=(),
                    chain_along_width_mm=(55.0, 140.0, 60.0)),
            plate_along_length_mm=PLATE_ALONG_LENGTH_MM, plate_along_width_mm=PLATE_ALONG_WIDTH_MM)
        assert placement.resolved is False
        assert "does not close" in " ".join(placement.reasons)

    def test_a_count_the_chains_do_not_match_is_refused(self):
        placement = resolve_hole_placement(
            _detail(datum_origin=DATUM_START, competing_dimensions_mm=(), quantity=3),
            plate_along_length_mm=PLATE_ALONG_LENGTH_MM, plate_along_width_mm=PLATE_ALONG_WIDTH_MM)
        assert placement.resolved is False
        assert "place 2 holes but the call-out states 3" in " ".join(placement.reasons)


# ======================================================================================
# 2. The supported geometry — a complete call-out places exact centres.
# ======================================================================================
class TestTheSupportedGeometry:
    def test_a_complete_call_out_places_the_centres_exactly(self):
        placement = resolve_hole_placement(
            _detail(datum_origin=DATUM_START, competing_dimensions_mm=()),
            plate_along_length_mm=PLATE_ALONG_LENGTH_MM, plate_along_width_mm=PLATE_ALONG_WIDTH_MM)
        assert placement.resolved is True
        assert placement.reasons == ()
        assert placement.centres == ((30.0, 55.0), (30.0, 195.0))

    def test_an_end_datum_mirrors_the_chain(self):
        placement = resolve_hole_placement(
            _detail(datum_origin=DATUM_END, competing_dimensions_mm=()),
            plate_along_length_mm=PLATE_ALONG_LENGTH_MM, plate_along_width_mm=PLATE_ALONG_WIDTH_MM)
        assert placement.centres == ((125.0, 55.0), (125.0, 195.0))


# ======================================================================================
# 3. The sheet — the outline IS drawn; the holes are NOT, and the reason is stated.
# ======================================================================================
class TestTheIncompleteSheet:
    def _draw(self, tmp_path, **overrides):
        kwargs = dict(
            mark="PL028", section="250X12FL", length_mm=PLATE_ALONG_LENGTH_MM, quantity=1,
            material="300", revision="A", date=SHEET_ISSUE_DATE,
        )
        kwargs.update(overrides)
        return generate_component_plate_detail_pdf(
            _plate_solid(), tmp_path / "PL028-plate.pdf", **kwargs)

    def test_the_plate_outline_is_drawn_and_the_holes_are_not(self, tmp_path):
        placement = resolve_hole_placement(
            _detail(), plate_along_length_mm=PLATE_ALONG_LENGTH_MM,
            plate_along_width_mm=PLATE_ALONG_WIDTH_MM)
        text = _flat_text(self._draw(
            tmp_path, incomplete_notes=placement.reasons, incomplete_source=PLATE_SOURCE))
        assert "PLATE: 250 × 155 × 12 mm" in text        # the supported outline IS drawn
        assert "HOLES:" not in text and "PATTERN:" not in text   # no holes, no pattern claimed
        assert "0-HOLE" not in text                      # never mislabelled as a no-hole plate
        assert "PLATE — HOLES NOT DRAWN" in text
        assert "INCOMPLETE — HOLES NOT DRAWN; HUMAN REVIEW REQUIRED" in text
        assert "which end" in text and "30 mm and 35 mm" in text

    def test_the_incomplete_sheet_is_source_attributed_and_still_a_demonstrator(self, tmp_path):
        text = _flat_text(self._draw(
            tmp_path, incomplete_notes=("a stated reason",), incomplete_source=PLATE_SOURCE))
        assert f"SOURCE: {PLATE_SOURCE}" in text
        assert "NOT AN APPROVED FABRICATION DRAWING" in text

    def test_a_hole_less_plate_without_a_reason_is_still_refused(self, tmp_path):
        target = tmp_path / "blank.pdf"
        with pytest.raises(DrawingValidationError):
            generate_component_plate_detail_pdf(
                _plate_solid(), target, mark="PL028", section="250X12FL",
                length_mm=PLATE_ALONG_LENGTH_MM, quantity=1)
        assert not target.exists()

    def test_an_incomplete_sheet_cannot_also_carry_source_notes(self, tmp_path):
        with pytest.raises(DrawingValidationError):
            self._draw(tmp_path, incomplete_notes=("a reason",), incomplete_source=PLATE_SOURCE,
                       general_notes=("a note",), general_notes_source=PLATE_SOURCE)


# ======================================================================================
# 5. The arbitrary-centre builder — the capability a RESOLVED PL028 would need.
#
# The plate frame is [0, width] x [0, height] = [0, 250] x [0, 155]: the drawing's `55 | 140 | 55`
# chain runs along the 250 axis and its `30 | 125` chain along the 155 axis, so PL028's holes sit
# at x = 55 / 195 and y = 30 — ASYMMETRIC in y (30 mm from one edge), which no grid can hold.
# ======================================================================================
def _measured_holes(solid):
    """(x, y, diameter) per hole, MEASURED from the plate's own face — never from the spec."""
    face = next(f for f in solid.Faces() if abs(f.normalAt().z - 1.0) < 1e-9)
    holes = []
    for wire in face.innerWires():
        centre, box = wire.Center(), wire.BoundingBox()
        holes.append((round(centre.x, 3), round(centre.y, 3), round(box.xlen, 3)))
    return sorted(holes)


class TestTheArbitraryCentreBuilder:
    def _plate(self, holes):
        return build_plate_with_hole_centres(
            {"width": PLATE_ALONG_WIDTH_MM, "height": PLATE_ALONG_LENGTH_MM,
             "thickness": PLATE_THICKNESS_MM},
            holes, "PL028")

    def test_asymmetric_positions_are_placed_exactly(self):
        solid = self._plate([{"x": 55.0, "y": 30.0, "diameter": 18.0},
                             {"x": 195.0, "y": 30.0, "diameter": 18.0}])
        assert _measured_holes(solid) == [(55.0, 30.0, 18.0), (195.0, 30.0, 18.0)]

    def test_the_bounding_box_is_the_plate(self):
        box = self._plate([{"x": 55.0, "y": 30.0, "diameter": 18.0}]).BoundingBox()
        assert (box.xlen, box.ylen, box.zlen) == (250.0, 155.0, 12.0)

    def test_the_volume_is_the_plate_minus_the_holes(self):
        solid = self._plate([{"x": 55.0, "y": 30.0, "diameter": 18.0},
                             {"x": 195.0, "y": 30.0, "diameter": 18.0}])
        expected = (250.0 * 155.0 * 12.0
                    - 2 * math.pi * (18.0 / 2) ** 2 * 12.0)
        assert solid.Volume() == pytest.approx(expected, abs=1e-6)
        assert solid.Volume() < 250.0 * 155.0 * 12.0

    @pytest.mark.parametrize("holes", [
        [],                                                     # unresolved -> nothing to draw
        [{"x": 6.0, "y": 30.0, "diameter": 18.0}],              # breaches the left edge
        [{"x": 55.0, "y": 4.0, "diameter": 18.0}],              # breaches the bottom edge
        [{"x": 300.0, "y": 30.0, "diameter": 18.0}],            # centre outside the plate
        [{"x": 55.0, "y": 30.0, "diameter": 0.0}],              # zero diameter
        [{"x": 55.0, "y": 30.0, "diameter": -1.0}],             # negative diameter
        [{"x": 55.0, "y": 30.0, "diameter": 300.0}],            # bigger than the plate
        [{"x": float("nan"), "y": 30.0, "diameter": 18.0}],     # NaN
        [{"x": True, "y": 30.0, "diameter": 18.0}],             # boolean
        [{"x": "55", "y": 30.0, "diameter": 18.0}],             # not a number
        [{"x": 55.0, "y": 30.0}],                               # missing diameter
        [{"x": 55.0, "y": 30.0, "diameter": 18.0},
         {"x": 60.0, "y": 30.0, "diameter": 18.0}],             # overlapping holes
    ])
    def test_invalid_or_ambiguous_geometry_is_refused(self, holes):
        with pytest.raises(GeometryValidationError):
            self._plate(holes)

    # -- the 2-HOLE ROW: the mirror of the 2-hole column, and the shape a plate whose holes lie
    # -- along its length needs. Until this was added it drew NO hole dimensions and NO pattern.
    def _row_plate(self, holes):
        return build_plate_with_hole_centres(
            {"width": 250.0, "height": 155.0, "thickness": 12.0}, holes, "PL028")

    def _row_text(self, tmp_path, holes, name):
        out = generate_component_plate_detail_pdf(
            self._row_plate(holes), tmp_path / name, mark="PL028", section="250X12FL",
            length_mm=155.0, quantity=1, material="300", revision="A",
            date=datetime.date(2018, 10, 10))
        return _flat_text(out)

    def test_a_row_of_two_holes_is_dimensioned_and_named_a_pattern(self, tmp_path):
        text = self._row_text(tmp_path, [{"x": 55.0, "y": 30.0, "diameter": 18.0},
                                         {"x": 195.0, "y": 30.0, "diameter": 18.0}], "row.pdf")
        assert "HOLES: 2 × Ø18" in text
        assert "PATTERN: 140 H" in text          # MEASURED from the solid, never a spacing input
        assert "55 140 55" in text               # the chain, also measured
        assert "30" in text                      # the row's offset from the plate's edge
        # A SUPPLIED pattern is never described as source-authorised: the sheet states what it
        # is (a demonstrator) and claims no approval, authorisation or verification.
        for not_claimed in ("AUTHORISED", "AUTHORIZED", "VERIFIED", "FAB-"):
            assert not_claimed not in text, not_claimed

    def test_the_row_dimensions_follow_the_measured_centres(self, tmp_path):
        text = self._row_text(tmp_path, [{"x": 40.0, "y": 25.0, "diameter": 18.0},
                                         {"x": 210.0, "y": 25.0, "diameter": 18.0}], "row2.pdf")
        assert "PATTERN: 170 H" in text and "40 170 40" in text and "25" in text

    def test_the_vertical_column_still_renders_exactly_as_before(self, tmp_path):
        text = self._row_text(tmp_path, [{"x": 30.0, "y": 40.0, "diameter": 18.0},
                                         {"x": 30.0, "y": 115.0, "diameter": 18.0}], "col.pdf")
        assert "PATTERN: 75 V" in text
        assert "PATTERN: 75 H" not in text                       # a column is not a row

    def test_a_grid_still_renders_exactly_as_before(self, tmp_path):
        text = self._row_text(tmp_path, [{"x": 45.0, "y": 45.0, "diameter": 18.0},
                                         {"x": 205.0, "y": 45.0, "diameter": 18.0},
                                         {"x": 45.0, "y": 110.0, "diameter": 18.0},
                                         {"x": 205.0, "y": 110.0, "diameter": 18.0}], "grid.pdf")
        assert "PATTERN: 160 H × 65 V" in text

    def test_a_shape_that_is_not_a_pattern_still_gets_no_pattern_line(self, tmp_path):
        """The safety rule stands: the pattern line requires the hole count to MATCH what the
        coordinate shape implies, so three holes in a line are never labelled a pattern."""
        text = self._row_text(tmp_path, [{"x": 30.0, "y": 30.0, "diameter": 18.0},
                                         {"x": 120.0, "y": 30.0, "diameter": 18.0},
                                         {"x": 210.0, "y": 30.0, "diameter": 18.0}], "three.pdf")
        assert "PATTERN" not in text

    # -- the MEASURED-HOLE GUARDS. The entry point measures every hole off the solid and refuses
    # -- a void it cannot call a circle. The hole-less refusal is covered by the PL008 component
    # -- tests; the NON-CIRCULAR one had no direct test until here.
    def _plate_with_void(self, void_length, void_width):
        cutter = cq.Solid.makeBox(void_length, void_width, 20.0).moved(
            cq.Location(cq.Vector(40.0, 40.0, -4.0)))
        return cq.Solid.makeBox(250.0, 155.0, 12.0).cut(cutter)

    def _refused(self, tmp_path, solid, name):
        target = tmp_path / f"{name}.pdf"
        with pytest.raises(DrawingValidationError):
            generate_component_plate_detail_pdf(
                solid, target, mark="X", section="250X12FL", length_mm=155.0)
        assert not target.exists()
        return target

    def test_a_rectangular_void_is_refused_and_nothing_is_written(self, tmp_path):
        self._refused(tmp_path, self._plate_with_void(30.0, 20.0), "rect")

    def test_a_SQUARE_void_is_refused_too(self, tmp_path):
        """THE DEFECT THIS CLOSES: a square shares its bounding box with a circle (equal sides),
        so bounding-box equality could never prove circularity — the void must BE one circular
        edge, and a square is four LINE edges."""
        self._refused(tmp_path, self._plate_with_void(20.0, 20.0), "square")

    def test_another_polygonal_void_is_refused(self, tmp_path):
        """Any other shape, not just a quadrilateral: a hexagonal void is six LINE edges."""
        hexagon = cq.Workplane("XY").polygon(6, 20.0).extrude(20.0).val().moved(
            cq.Location(cq.Vector(60.0, 60.0, -4.0)))
        self._refused(tmp_path, cq.Solid.makeBox(250.0, 155.0, 12.0).cut(hexagon), "hexagon")

    def test_genuine_circles_at_other_positions_and_diameters_are_accepted(self, tmp_path):
        """The guard accepts what IS a circle, wherever it sits and whatever its size — and the
        diameter it reports is the circle's own radius doubled, not a bounding box."""
        solid = build_plate_with_hole_centres(
            {"width": 250.0, "height": 155.0, "thickness": 12.0},
            [{"x": 45.0, "y": 25.0, "diameter": 22.0}, {"x": 205.0, "y": 120.0, "diameter": 12.0}],
            "X")
        out = generate_component_plate_detail_pdf(
            solid, tmp_path / "circles.pdf", mark="X", section="250X12FL", length_mm=155.0)
        text = _flat_text(out)
        assert "HOLES: 1 × Ø12" in text and "1 × Ø22" in text     # both measured, both sizes

    def test_an_unresolved_detail_supplies_no_centres_to_build_from(self):
        """There is no path from unresolved source data to a drawn hole: the resolver returns no
        centres, and the builder refuses an empty pattern rather than drawing a hole-less plate."""
        placement = resolve_hole_placement(
            _detail(), plate_along_length_mm=PLATE_ALONG_LENGTH_MM,
            plate_along_width_mm=PLATE_ALONG_WIDTH_MM)
        assert placement.resolved is False and placement.centres == ()
        with pytest.raises(GeometryValidationError):
            self._plate(list(placement.centres))
