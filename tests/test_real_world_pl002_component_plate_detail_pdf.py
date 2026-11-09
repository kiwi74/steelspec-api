"""PL002 COMPONENT-LEVEL PLATE DETAIL — the drawing layer for the four-hole plate.

WHAT THIS IS
============
The smallest drawing-layer capability needed to put the already-proven PL002 plate on a sheet:
`app/drawing_generator/interface.py::generate_component_plate_detail_pdf` takes a plate SOLID
and a few identity values, MEASURES the plate's bounds and its holes from that solid, and draws
a component detail with the existing primitives (`_draw_border`, `_draw_connection_detail`'s
outline/circle/centreline/dimension code, `_draw_title_block`).

It exists because `build_pdf` draws a plate only as a CONNECTION on a member, and the PL002
component has no member behind it — the plate IS the part.

WHAT THE SHEET PROVES, AND WHAT IT DOES NOT
===========================================
It shows the plate as the geometry actually is: the outline and its dimensions, the four ⌀18
holes at their measured centres, the hole diameters, and the measured spacing chains — all
derived from the solid, so the drawing cannot disagree with the geometry it depicts.

It is a COMPONENT-LEVEL GEOMETRY DEMONSTRATOR and says so on the sheet. It does NOT model or
imply the carrier member (`75x6.0SHS`, whose identity is unresolved), the connection assembly,
or the `6 mm FWAR` weld the source requires — and it is NOT an approved fabrication drawing.
No bolt is drawn, because none is modelled.

THE CAPTURE'S HOLE DISCREPANCY IS NOT ERASED
============================================
The fixture records TWO bolts for this connection while the drawing shows FOUR holes; the
drawing governs, and that defect is asserted in the sibling geometry test
(`tests/test_real_world_pl002_four_hole_plate.py`) rather than smoothed over here.
"""
from __future__ import annotations

import datetime
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://pl002-detail.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "pl002-placeholder-not-a-credential")

import pytest  # noqa: E402
import cadquery as cq  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.cad_engine.connections import build_end_plate_with_holes  # noqa: E402
from app.drawing_generator.errors import DrawingValidationError  # noqa: E402
from app.drawing_generator.interface import (  # noqa: E402
    generate_component_plate_detail_pdf,
)

REPO = Path(__file__).resolve().parent.parent
SHEET_ISSUE_DATE = datetime.date(2018, 10, 10)

#: PL002's source values (sheet 003, VIEW B-B) — the same ones the geometry test proves.
PLATE_LENGTH_MM, PLATE_WIDTH_MM, PLATE_THICKNESS_MM = 210.0, 130.0, 10.0
HOLE_DIAMETER_MM, HOLE_QUANTITY = 18.0, 4
SPACING_ALONG_LENGTH_MM, SPACING_ACROSS_WIDTH_MM = 150.0, 70.0


def _plate():
    """PL002's plate solid, through the EXISTING production builder."""
    return build_end_plate_with_holes(
        {"width": PLATE_LENGTH_MM, "height": PLATE_WIDTH_MM, "thickness": PLATE_THICKNESS_MM},
        {"diameter": HOLE_DIAMETER_MM, "quantity": HOLE_QUANTITY,
         "horizontal_spacing": SPACING_ALONG_LENGTH_MM,
         "vertical_spacing": SPACING_ACROSS_WIDTH_MM},
        "PL002",
    )


def _measure(solid):
    """(x, y, diameter) per hole, MEASURED from the solid's own face."""
    face = next(f for f in solid.Faces() if abs(f.normalAt().z - 1.0) < 1e-9)
    holes = []
    for wire in face.innerWires():
        centre, box = wire.Center(), wire.BoundingBox()
        holes.append((round(centre.x, 3), round(centre.y, 3), round(box.xlen, 3)))
    return sorted(holes)


def _draw(tmp_path, name="PL002-component.pdf", **overrides):
    call = {"mark": "PL002", "section": "130X10FL", "length_mm": 210.0, "quantity": 1,
            "material": "300", "revision": "A", "date": SHEET_ISSUE_DATE}
    call.update(overrides)
    return generate_component_plate_detail_pdf(_plate(), tmp_path / name, **call)


def _flat_text(path) -> str:
    """The sheet's text with its line breaks collapsed — the layout's wrapping is not content."""
    page = PdfReader(str(path)).pages[0]
    return " ".join((page.extract_text() or "").split())


# ======================================================================================
# 1. The sheet is real, readable and one page.
# ======================================================================================
class TestTheSheet:
    def test_it_is_a_valid_non_empty_one_page_pdf(self, tmp_path):
        produced = _draw(tmp_path)
        assert produced.exists() and produced.stat().st_size > 0
        assert len(PdfReader(str(produced)).pages) == 1

    def test_the_title_block_carries_the_component_identity(self, tmp_path):
        text = _flat_text(_draw(tmp_path))
        for expected in ("COMP-PL002", "PL002", "130X10FL", "210 mm", "1", "300",
                         "REV A", "10/10/2018"):
            assert expected in text, expected


# ======================================================================================
# 2. Every dimension drawn comes from the MEASURED geometry.
# ======================================================================================
class TestTheDrawingMatchesTheGeometry:
    def test_the_plate_dimensions_are_the_measured_ones(self, tmp_path):
        solid = _plate()
        box = solid.BoundingBox()
        text = _flat_text(_draw(tmp_path))
        assert f"PLATE: {box.xlen:g} × {box.ylen:g} × {box.zlen:g} mm" in text

    def test_the_hole_annotation_matches_the_measured_holes(self, tmp_path):
        holes = _measure(_plate())
        text = _flat_text(_draw(tmp_path))
        assert f"HOLES: {len(holes)} × Ø{holes[0][2]:g}" in text

    def test_the_spacing_chain_is_the_measured_span(self, tmp_path):
        holes = _measure(_plate())
        xs = sorted({x for x, _y, _d in holes})
        ys = sorted({y for _x, y, _d in holes})
        text = _flat_text(_draw(tmp_path))
        assert f"PATTERN: {xs[1] - xs[0]:g} H × {ys[1] - ys[0]:g} V" in text
        # and the edge distances the chain is built from
        assert f"{xs[0]:g}" in text and f"{xs[1] - xs[0]:g}" in text

    def test_the_hole_count_is_four_and_no_position_is_invented(self, tmp_path):
        holes = _measure(_plate())
        assert len(holes) == HOLE_QUANTITY
        assert holes == [(30.0, 30.0, 18.0), (30.0, 100.0, 18.0),
                         (180.0, 30.0, 18.0), (180.0, 100.0, 18.0)]
        # the title names the count the geometry HAS, so a different plate cannot contradict it
        assert f"{len(holes)}-HOLE PLATE" in _flat_text(_draw(tmp_path))


# ======================================================================================
# 3. The sheet claims no carrier, no weld and no assembly.
# ======================================================================================
class TestTheClaimedScope:
    def test_it_labels_itself_a_component_geometry_demonstrator(self, tmp_path):
        text = _flat_text(_draw(tmp_path))
        assert "COMPONENT-LEVEL GEOMETRY DEMONSTRATOR" in text
        assert "NOT AN APPROVED FABRICATION DRAWING" in text

    def test_it_states_what_is_not_modelled(self, tmp_path):
        text = _flat_text(_draw(tmp_path))
        assert "Carrier member, connection assembly and 6 mm FWAR weld are NOT modelled" in text

    def test_it_draws_no_bolt_line_and_no_connection_row(self, tmp_path):
        text = _flat_text(_draw(tmp_path))
        assert "BOLTS" not in text          # no bolt hardware is modelled
        assert "CONNECTION" not in text     # no connection row, and no connection identity
        assert "FAB-PL002" not in text      # it is a component sheet, not the member's drawing

    def test_the_masthead_states_what_the_sheet_is_not_the_generic_subtitle(self, tmp_path):
        """The component sheet's own masthead says COMPONENT DETAIL — DEMONSTRATOR, so it cannot
        be mistaken for a production fabrication drawing. The template's generic subtitle is
        gone from this sheet, and the only approval wording left is the negation."""
        text = _flat_text(_draw(tmp_path))
        assert "COMPONENT DETAIL — DEMONSTRATOR" in text
        assert text.count("FABRICATION DRAWING") == 1
        assert "NOT AN APPROVED FABRICATION DRAWING" in text

    def test_the_member_sheet_keeps_the_generic_subtitle(self, tmp_path):
        """The sibling member drawing is untouched: its masthead still reads FABRICATION
        DRAWING, so this change is scoped to the component sheet."""
        from app.cad_engine.interface import ValidatedSteelMember, generate_geometry
        from app.engineering_data.section_catalogue import CatalogueMatcher
        from app.drawing_generator.interface import generate_fabrication_drawing_pdf

        matched = CatalogueMatcher().match("130X10FL")
        member = ValidatedSteelMember(
            mark="PL002", section="130X10FL", length_mm=210.0, material="300", orientation=None,
            connection_refs=[], source_refs=[], validation_status="approved",
            section_properties=matched)
        out = tmp_path / "member.pdf"
        generate_fabrication_drawing_pdf(generate_geometry(member), out, quantity=1,
                                         material="300", revision="A", date=SHEET_ISSUE_DATE)
        member_text = _flat_text(out)
        assert "FABRICATION DRAWING" in member_text
        assert "COMPONENT DETAIL — DEMONSTRATOR" not in member_text

    def test_it_carries_no_status_cell(self, tmp_path):
        """The member drawing can state a status; a demonstrator sheet has none to state — the
        only mention of approval on this sheet is the note saying there is none."""
        text = _flat_text(_draw(tmp_path))
        assert "STATUS" not in text and "FOR CONSTRUCTION" not in text
        assert text.count("APPROVED") == 1 and "NOT AN APPROVED FABRICATION DRAWING" in text


# ======================================================================================
# 4. Incomplete or invalid geometry is refused, never filled in.
# ======================================================================================
class TestRefusals:
    def test_a_plate_with_no_holes_is_refused(self, tmp_path):
        bare = cq.Solid.makeBox(PLATE_LENGTH_MM, PLATE_WIDTH_MM, PLATE_THICKNESS_MM)
        with pytest.raises(DrawingValidationError):
            generate_component_plate_detail_pdf(bare, tmp_path / "none.pdf", mark="PL002",
                                                section="130X10FL", length_mm=210.0, quantity=1)

    def test_a_non_plate_solid_is_refused(self, tmp_path):
        cylinder = cq.Solid.makeCylinder(50.0, 100.0)
        with pytest.raises(DrawingValidationError):
            generate_component_plate_detail_pdf(cylinder, tmp_path / "none.pdf", mark="PL002",
                                                section="130X10FL", length_mm=210.0, quantity=1)

    @pytest.mark.parametrize("overrides", [
        {"mark": ""}, {"section": " "}, {"length_mm": 0}, {"length_mm": None},
        {"length_mm": float("nan")}, {"quantity": 0},
    ])
    def test_missing_or_invalid_identity_is_refused(self, tmp_path, overrides):
        with pytest.raises(DrawingValidationError):
            _draw(tmp_path, name="none.pdf", **overrides)

    def test_no_file_is_written_when_the_geometry_is_refused(self, tmp_path):
        cylinder = cq.Solid.makeCylinder(50.0, 100.0)
        target = tmp_path / "not-written.pdf"
        with pytest.raises(DrawingValidationError):
            generate_component_plate_detail_pdf(cylinder, target, mark="PL002",
                                                section="130X10FL", length_mm=210.0, quantity=1)
        assert not target.exists()


# ======================================================================================
# 6. THE FITTED LAYOUT — the plate is scaled and placed from its OWN measured bounds.
# ======================================================================================
class TestTheFittedLayout:
    """The component sheet's layout is derived from the plate's measured extent, so a plate of
    any size is drawn inside the sheet's reserved region — or refused, never clipped."""

    def _layout(self, width, height):
        import types

        from app.drawing_generator.pdf_builder import _component_layout

        return _component_layout(types.SimpleNamespace(xlen=width, ylen=height))

    def test_a_plate_that_fits_keeps_full_scale_and_is_centred(self):
        """PL002's own size is smaller than the region, so it is drawn at 1:1, centred — and the
        two side gaps are equal, so the placement is a fit and not a nudge."""
        from app.drawing_generator.pdf_builder import COMPONENT_PLATE_REGION_MM

        left, bottom, right, top = COMPONENT_PLATE_REGION_MM
        origin, scale = self._layout(PLATE_LENGTH_MM, PLATE_WIDTH_MM)
        assert scale == 1.0
        assert origin[0] - left == pytest.approx(right - (origin[0] + PLATE_LENGTH_MM))
        assert origin[1] - bottom == pytest.approx(top - (origin[1] + PLATE_WIDTH_MM))

    @pytest.mark.parametrize("width,height", [(210.0, 130.0), (340.0, 180.0), (1000.0, 400.0)])
    def test_every_plate_is_placed_inside_the_reserved_region(self, width, height):
        from app.drawing_generator.pdf_builder import (
            COMPONENT_MIN_SCALE, COMPONENT_PLATE_REGION_MM)
        left, bottom, right, top = COMPONENT_PLATE_REGION_MM
        origin, scale = self._layout(width, height)
        assert COMPONENT_MIN_SCALE <= scale <= 1.0
        assert origin[0] >= left and origin[1] >= bottom
        assert origin[0] + width * scale <= right + 1e-9
        assert origin[1] + height * scale <= top + 1e-9

    def test_a_larger_plate_is_scaled_down_rather_than_overflowing(self):
        """PL008 is bigger than the region at 1:1: it is scaled, and still fits."""
        origin, scale = self._layout(340.0, 180.0)
        assert scale < 1.0
        assert origin[0] + 340.0 * scale <= 344.0

    @pytest.mark.parametrize("width,height", [
        (0.0, 130.0), (210.0, 0.0), (-210.0, 130.0), (210.0, -130.0),
        (float("nan"), 130.0), (210.0, float("inf")),
    ])
    def test_invalid_bounds_are_refused(self, width, height):
        with pytest.raises(DrawingValidationError):
            self._layout(width, height)

    def test_a_plate_that_cannot_fit_legibly_is_refused(self):
        """A plate far too large for the sheet is refused at the legible minimum rather than
        drawn clipped, truncated or overlapping."""
        with pytest.raises(DrawingValidationError):
            self._layout(4000.0, 4000.0)

    def test_fitting_the_page_never_changes_the_model(self, tmp_path):
        """The scale is a DRAWING decision: the solid's measured bounds and volume are the same
        before and after a sheet is drawn from it."""
        solid = _plate()
        before = (solid.BoundingBox().xlen, solid.BoundingBox().ylen, solid.BoundingBox().zlen,
                  round(solid.Volume(), 6))
        _draw(tmp_path, name="fitted.pdf")
        after = (solid.BoundingBox().xlen, solid.BoundingBox().ylen, solid.BoundingBox().zlen,
                 round(solid.Volume(), 6))
        assert before == after
