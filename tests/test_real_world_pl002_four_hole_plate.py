"""PL002 FOUR-HOLE PLATE — a COMPONENT-LEVEL geometry proof (Selby Square, sheet 003).

WHAT THIS PROVES
================
The PL002 plate of Selby Square drawing `C1136`, sheet `003`, VIEW B-B — a `130X10FL` flat bar
cut to 210 mm with FOUR 18 mm holes — is built by the EXISTING production plate/hole geometry
(`app/cad_engine/connections.py`), from source values, with no carrier member, no connection
object and no gate bypass:

    build_end_plate_with_holes(plate, holes, mark)   -> the plate solid, holes cut
    (measured from the solid's own face)             -> four ⌀18 circles at the source centres

The holes are MEASURED from the generated solid — its own top face's inner wires — never copied
from the specification into the assertions, so a spec that disagreed with the geometry could not
pass. The volume is likewise checked against the geometry the holes actually remove.

WHAT THIS DOES NOT PROVE — stated so the output cannot be over-read
==================================================================
  * It is a COMPONENT-LEVEL demonstration of ONE plate. It is NOT a connection, NOT an assembly
    and NOT an approved fabrication drawing.
  * The CARRIER (`75x6.0SHS`) is NOT modelled and its identity is NOT verified: the repository's
    own reconciliation audit records that token as a drawing-only candidate with no catalogue row.
  * The `6 mm FWAR` WELD is NOT modelled — the existing `END_PLATE` geometry has no weld, and the
    source connection is welded. Nothing here relabels that connection to pass a type check.
  * No PDF is produced: the existing drawing code has NO component-level entry point for a bare
    plate (proved below), and constructing a connection object to reach one would require the
    unresolved carrier. The smallest required change is reported, not worked around.

THE SOURCE, AND TWO THINGS IT RESOLVED
======================================
Sheet `003` material list: `PL002 130X10FL 300 210 1 0.06 2.1`. The detail is labelled
`130X10FL X 210 / 1 X PL002`, dims `210` with `30 | 150 | 30`, `130` with `30 | 70 | 30`, and
FOUR `18` leaders — one per hole.

  * THICKNESS: `130X10FL` means width 130, thickness 10. An earlier assessment of this plate
    stated 12 mm; that was an error, and the source independently refutes it — the printed
    WEIGHT is 2.1 kg, and a 210 x 130 plate weighs 2.14 kg at 10 mm but 2.57 kg at 12 mm.
  * HOLE QUANTITY: the fixture records TWO bolts for this connection; the drawing shows FOUR
    holes. The fixture is wrong, the discrepancy is preserved here as an extraction defect, and
    the DRAWING's four holes are what is built — never the capture's two.
"""
from __future__ import annotations

import datetime
import json
import math
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://pl002-demonstrator.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "pl002-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.connections import build_end_plate_with_holes  # noqa: E402
from app.drawing_generator.errors import DrawingValidationError  # noqa: E402
from app.drawing_generator.interface import generate_fabrication_drawing_pdf  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
FIXTURE = REPO / "tests" / "data" / "selby_square_page_extractions.json"

PAGE_NUMBER = 3                       # Selby Square C1136 sheet 003
MEMBER_MARK = "PL002"
DETAIL_REFERENCE = "VIEW B-B"

# --- values taken from the DRAWING's own detail (sheet 003, VIEW B-B) ----------------------
# `130X10FL X 210`: width 130, thickness 10, cut length 210.
PLATE_WIDTH_MM = 130.0                # the `130` of the designation, and the detail's 130 chain
PLATE_LENGTH_MM = 210.0               # the `210` of the designation, and the detail's 210 chain
PLATE_THICKNESS_MM = 10.0             # the `10` of the designation; corroborated by 2.1 kg
HOLE_DIAMETER_MM = 18.0               # every leader on the detail reads `18`
DRAWING_HOLE_QUANTITY = 4             # FOUR leaders on the detail
SPACING_ALONG_LENGTH_MM = 150.0       # the detail's `30 | 150 | 30`
SPACING_ACROSS_WIDTH_MM = 70.0        # the detail's `30 | 70 | 30`
EDGE_DISTANCE_MM = 30.0               # both chains start and end at 30

#: The printed weight, from the sheet's own shop material list (`PL002 130X10FL 300 210 1 0.06 2.1`).
PRINTED_WEIGHT_KG = 2.1
STEEL_DENSITY_KG_M3 = 7850.0


def _page() -> dict:
    pages = json.loads(FIXTURE.read_text())
    return next(p for p in pages if p.get("page_number") == PAGE_NUMBER)


def _member_row() -> dict:
    """PL002's row, VERBATIM from the fixture — never typed into this file."""
    rows = [m for m in _page()["raw_members"] if m.get("mark") == MEMBER_MARK]
    assert len(rows) == 1, rows
    return rows[0]


def _sheet_grade() -> str:
    """Grade 300 as the PAGE records it (the member row states no grade — see PL028's proof)."""
    materials = {c.get("material") for c in (_page().get("raw_connections") or [])
                 if c.get("material")}
    assert materials == {"300"}, materials
    return "300"


def _fixture_bolt_quantity() -> object:
    """The capture's bolt quantity for this connection — the value the drawing contradicts."""
    page = _page()
    entry = next(c for c in page["raw_connections"]
                 if c.get("detail_reference") == DETAIL_REFERENCE)
    bolts = entry.get("bolts") or []
    return bolts[0].get("quantity") if bolts else None


def _build_plate():
    """PL002's plate component, through the EXISTING production builder. No carrier, no member."""
    plate = {"width": PLATE_LENGTH_MM, "height": PLATE_WIDTH_MM, "thickness": PLATE_THICKNESS_MM}
    holes = {
        "diameter": HOLE_DIAMETER_MM,
        "quantity": DRAWING_HOLE_QUANTITY,
        "horizontal_spacing": SPACING_ALONG_LENGTH_MM,
        "vertical_spacing": SPACING_ACROSS_WIDTH_MM,
    }
    return build_end_plate_with_holes(plate, holes, MEMBER_MARK)


def _measured_holes(solid):
    """(x, y, diameter) per hole, MEASURED from the plate's own face — never from the spec.

    The top face's inner wires ARE the hole voids: a plate with no hole has none, so the count
    is the proof that the solid genuinely contains holes."""
    face = next(f for f in solid.Faces() if abs(f.normalAt().z - 1.0) < 1e-9)
    holes = []
    for wire in face.innerWires():
        centre = wire.Center()
        box = wire.BoundingBox()
        holes.append((round(centre.x, 3), round(centre.y, 3), round(box.xlen, 3)))
    return sorted(holes)


# ======================================================================================
# 1. The source values, and the two the source resolved.
# ======================================================================================
class TestTheSourceValues:
    def test_the_member_values_come_from_the_fixture(self):
        row = _member_row()
        assert row["mark"] == "PL002"
        assert row["section"] == "130X10FL"
        assert row["length_mm"] == 210
        assert row["quantity"] == 1
        assert row["member_type"] == "plate"

    def test_the_plate_face_and_length_are_the_designation_and_the_detail(self):
        row = _member_row()
        # the designation's own numbers, and the detail's own chains, must agree
        assert (PLATE_WIDTH_MM, PLATE_THICKNESS_MM) == (130.0, 10.0)
        assert row["length_mm"] == PLATE_LENGTH_MM == 210
        assert EDGE_DISTANCE_MM * 2 + SPACING_ALONG_LENGTH_MM == PLATE_LENGTH_MM
        assert EDGE_DISTANCE_MM * 2 + SPACING_ACROSS_WIDTH_MM == PLATE_WIDTH_MM

    def test_the_thickness_is_10_and_the_printed_weight_refutes_12(self):
        """The conflict the brief asked to resolve: `130X10FL` says 10, an earlier assessment
        said 12, and the sheet's own printed weight settles it."""
        def kg(thickness_mm: float) -> float:
            return (PLATE_LENGTH_MM / 1000) * (PLATE_WIDTH_MM / 1000) \
                * (thickness_mm / 1000) * STEEL_DENSITY_KG_M3

        assert round(kg(10.0), 2) == 2.14 and round(PRINTED_WEIGHT_KG, 1) == 2.1
        assert abs(kg(10.0) - PRINTED_WEIGHT_KG) < 0.1      # 10 mm agrees with the printed weight
        assert abs(kg(12.0) - PRINTED_WEIGHT_KG) > 0.4      # 12 mm does not

    def test_the_capture_undercounts_the_holes_and_the_drawing_governs(self):
        """The extraction defect, preserved: the capture records TWO bolts for this connection
        while the drawing shows FOUR `18` leaders. The drawing's four are what is built."""
        assert _fixture_bolt_quantity() == 2                 # what the capture says
        assert DRAWING_HOLE_QUANTITY == 4                    # what the drawing shows
        assert _fixture_bolt_quantity() != DRAWING_HOLE_QUANTITY

    def test_the_sheet_states_the_grade_and_the_fixture_carries_no_weight(self):
        assert _sheet_grade() == "300"
        row = _member_row()
        for absent in ("weight", "weight_per_metre", "total_weight_kg", "area", "area_m2"):
            assert absent not in row, absent


# ======================================================================================
# 2. The geometry, and the holes the SOLID actually contains.
# ======================================================================================
class TestThePlateGeometry:
    def test_the_plate_is_exactly_the_source_face_and_thickness(self):
        box = _build_plate().BoundingBox()
        assert (box.xlen, box.ylen, box.zlen) == (210.0, 130.0, 10.0)

    def test_the_solid_contains_exactly_four_hole_voids(self):
        """A drawn circle is not proof of a hole; the solid's own face is."""
        solid = _build_plate()
        assert len(_measured_holes(solid)) == DRAWING_HOLE_QUANTITY

    def test_each_hole_is_18_mm_at_a_source_supported_centre(self):
        """Measured from the geometry, not restated from the spec. The source's chains are
        `30 | 150 | 30` along the length and `30 | 70 | 30` across the width."""
        expected = [(30.0, 30.0, 18.0), (30.0, 100.0, 18.0),
                    (180.0, 30.0, 18.0), (180.0, 100.0, 18.0)]
        assert _measured_holes(_build_plate()) == expected

    def test_the_span_between_holes_matches_the_source_chains(self):
        holes = _measured_holes(_build_plate())
        xs = sorted({x for x, _y, _d in holes})
        ys = sorted({y for _x, y, _d in holes})
        assert xs == [30.0, 180.0] and xs[1] - xs[0] == SPACING_ALONG_LENGTH_MM
        assert ys == [30.0, 100.0] and ys[1] - ys[0] == SPACING_ACROSS_WIDTH_MM

    def test_the_volume_is_the_plate_minus_four_through_holes(self):
        solid = _build_plate()
        expected = (PLATE_LENGTH_MM * PLATE_WIDTH_MM * PLATE_THICKNESS_MM
                    - DRAWING_HOLE_QUANTITY * math.pi * (HOLE_DIAMETER_MM / 2) ** 2
                    * PLATE_THICKNESS_MM)
        assert solid.Volume() == pytest.approx(expected, abs=1e-6)
        # and it is NOT the plain-plate volume, which is what a hole-less build would give
        assert solid.Volume() < PLATE_LENGTH_MM * PLATE_WIDTH_MM * PLATE_THICKNESS_MM


# ======================================================================================
# 3. Scope: what the existing drawing code cannot do for a bare component.
# ======================================================================================
class TestTheDrawingscope:
    def test_the_member_drawing_path_refuses_a_bare_plate_component(self, tmp_path):
        """The existing drawing code has NO component-level entry point: the member PDF requires
        a geometry carrying a mark, a section name and a length, which a plate component is not.
        Nothing here fabricates those to get a PDF out — the change is reported, not worked
        around."""
        solid = _build_plate()
        assert not hasattr(solid, "mark") and not hasattr(solid, "section_name")
        with pytest.raises(DrawingValidationError):
            generate_fabrication_drawing_pdf(
                solid, tmp_path / "should-not-exist.pdf", quantity=1, material="300",
                revision="A", date=datetime.date(2018, 10, 10),
            )
        assert not (tmp_path / "should-not-exist.pdf").exists()

    def test_the_component_is_not_a_connection_and_claims_no_weld(self):
        """The source connection is WELDED; the plate component carries no weld, and nothing
        here relabels the connection to fit the only supported type."""
        solid = _build_plate()
        assert not hasattr(solid, "welds") and not hasattr(solid, "connection_type")
        assert len(_measured_holes(solid)) == 4          # a plate with holes, and that is all
