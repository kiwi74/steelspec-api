"""Victoria pilot plates (E-07 base plate with post outline; the 306 end plate): plans only, fails closed."""
import datetime
import os
from pathlib import Path

import pytest
from pypdf import PdfReader

from app.cad_engine import pilot_plate_victoria as pp
from app.cad_engine.shop_part_sheet import render_shop_part_sheet

_E7 = {"chain_horizontal": [90, 150], "chain_vertical": [90, 150], "note": pp._PLATE_NOTE,
       "end_plate": {"ticks_measured_mm": [38.5, 39.0, 150.0, 39.0, 38.5],
                     "note": "6mm end plate with 4/M20 bolts"}}
_E9 = {"chain_horizontal": [90, 150], "chain_vertical": [], "note": pp._PLATE_NOTE,
       "end_plate": {"ticks_measured_mm": [39.5, 39.0, 150.0, 39.5, 39.0],
                     "note": "6mm end plate with 4/M20 bolts"}}
FACTS = {"details": {"E-07": _E7, "E-09": _E9}, "length_mm": 240, "width_mm": 240, "thickness_mm": 6,
         "post": {"x_mm": 90.0, "y_mm": 0.0, "size_mm": [150.0, 150.0]},
         "variant_e09": {"shape": "L_NOTCH", "notch_corner": "top-left", "notch_mm": [90.0, 90.0]},
         "end_plate": {"width_mm": 306, "thickness_mm": 6, "bolt_count": 4, "bolt": "M20", "details": ["E-07", "E-09"]}}


def _text(path):
    return " ".join((page.extract_text() or "") for page in PdfReader(str(path)).pages)


def _render(tmp_path, model, name="plate.pdf"):
    out = tmp_path / name
    render_shop_part_sheet(model, out, package_id="SS-C1152-PILOT", project_id="49 Victoria Ave (C1152)",
                           issue_date=datetime.date(2026, 11, 20),
                           general_notes=[(pp._PLATE_NOTE, "MDS A-12 E-07")])
    return out


def test_base_plate_sheet_keeps_the_banner_withholds_holes_and_lists_assumptions(tmp_path):
    text = _text(_render(tmp_path, pp.build_model(FACTS)))
    for value in ("NOT FOR FABRICATION", "NO ESTABLISHED HOLES", "TABLE A", "TABLE B", "R9", "R5",
                  "hole positions", "plate code", "NOT ESTABLISHED", "NOT ASSIGNED",
                  "150x6 SHS POST (REF.)", "plate shape", "thresh rebate"):
        assert value in text, value


def test_derived_outline_is_shown_in_brackets_and_thickness_plainly(tmp_path):
    text = _text(_render(tmp_path, pp.build_model(FACTS)))
    assert "(240)" in text            # arithmetic on printed chains, not a printed number
    assert "(6)" not in text          # "6mm Base plate" is printed


def test_base_plate_follows_e07_only_and_records_the_e09_variant():
    model = pp.build_model(FACTS)
    assert model.part_id == "VIC-BP-E07"
    assert model.views[0].overlays == ((90.0, 0.0, 150.0, 150.0, "150x6 SHS POST (REF.)"),)
    codes = [q.code for q in model.qa]
    assert "PILOT_E09_VARIANT" in codes
    without = pp.build_model({**FACTS, "variant_e09": None})
    assert "PILOT_E09_VARIANT" not in [q.code for q in without.qa]
    assert "E-09" in model.citations[0] and "not drawn" in model.citations[0]


def test_no_hole_positions_are_invented_and_no_shop_data_is_used():
    for model in (pp.build_model(FACTS), pp.build_end_plate_model(FACTS)):
        assert model.holes == () and not model.views[0].holes
    assert [a.value for a in pp.build_model(FACTS).assumptions] == [24, 300]
    src = Path(pp.__file__).read_text().lower()
    for shop_only in ("p018", "p005", "fabrication solutions", "shop_library", "wmf draughting"):
        assert shop_only not in src


def test_end_plate_is_306_wide_with_no_depth_and_says_so(tmp_path):
    model = pp.build_end_plate_model(FACTS)
    dims = {d.label: d for d in model.dimensions}
    assert dims["LENGTH"].value_mm == 306 and dims["LENGTH"].classification == "DERIVED"
    assert dims["WIDTH"].value_mm is None and dims["WIDTH"].classification == "NOT_ESTABLISHED"
    assert dims["THICKNESS"].value_mm == 6
    assert [a.value for a in model.assumptions] == [22, 300]
    text = _text(_render(tmp_path, model, "end.pdf"))
    for value in ("NOT FOR FABRICATION", "DEPTH NOT ESTABLISHED", "NOT DRAWN TO SCALE", "(306)", "plate depth",
                  "hole positions", "applicability", "NOT ESTABLISHED (depth not printed)", "6 PL 306 x NOT ESTABLISHED"):
        assert value in text, value
    assert "kg   (DERIVED" not in text         # no mass is calculated for an unknown depth


def test_the_renderer_still_refuses_a_missing_dimension_that_is_not_declared_open():
    import dataclasses
    model = pp.build_end_plate_model(FACTS)
    dims = tuple(d if d.label != "WIDTH" else dataclasses.replace(d, classification="FACT") for d in model.dimensions)
    with pytest.raises(ValueError):
        render_shop_part_sheet(dataclasses.replace(model, dimensions=dims), "/tmp/never.pdf", package_id="P",
                               project_id="J", issue_date=datetime.date(2026, 11, 20))


def test_notch_outline_and_post_are_read_from_synthetic_geometry():
    class R:  # a minimal stand-in for a PyMuPDF Rect
        def __init__(self, x0, y0, x1, y1):
            self.x0, self.y0, self.x1, self.y1 = x0, y0, x1, y1
    rect = R(0, 0, 68, 68)
    assert pp._outline(rect, [(0, 0), (68, 0), (68, 68), (0, 68)]) == {"shape": "RECTANGLE"}
    l_shape = [(25.5, 0), (68, 0), (68, 68), (0, 68), (0, 25.5), (25.5, 25.5)]
    out = pp._outline(rect, l_shape)
    assert out["shape"] == "L_NOTCH" and out["notch_corner"] == "top-left" and out["notch_mm"] == [90.0, 90.0]
    with pytest.raises(pp.PilotPlateError):
        pp._outline(rect, [(0, 0), (68, 0), (68, 68)])


def _plans():
    env = os.environ.get("STEELSPEC_VICTORIA_PLANS")
    if env and Path(env).exists():
        return Path(env)
    for root in (Path.home() / "mnt", Path.home() / "Documents"):
        if root.exists():
            for p in root.glob("**/49 Victoria Ave/MDS CONSTRUCTION PLANS/Archive/Revised Sheets 7*8*19.pdf"):
                return p
    return None


@pytest.mark.skipif(_plans() is None, reason="Victoria MDS plans not available")
def test_real_plans_give_the_square_base_plate_the_e09_variant_and_the_306_end_plate():
    pytest.importorskip("pymupdf")
    facts = pp.read_pilot_plate(str(_plans()))
    assert (facts["length_mm"], facts["width_mm"], facts["thickness_mm"]) == (240, 240, 6)
    e7, e9 = facts["details"]["E-07"], facts["details"]["E-09"]
    assert e7["chain_horizontal"] == [90, 150] and e7["chain_vertical"] == [90, 150]
    assert e9["chain_horizontal"] == [90, 150] and e9["chain_vertical"] == [] and e9["width_printed"] is False
    assert e7["outline"] == {"shape": "RECTANGLE"}
    assert e9["outline"]["shape"] == "L_NOTCH" and e9["outline"]["notch_corner"] == "top-left"
    assert facts["variant_e09"] == e9["outline"]
    for d in (e7, e9):
        assert all(abs(v - 240) <= 2 for v in d["plate_drawn_mm"])
        assert d["post"]["x_mm"] == pytest.approx(90, abs=2) and d["post"]["y_mm"] == pytest.approx(0, abs=2)
        assert d["end_plate"]["chain_read_mm"] == [39, 39, 150, 39, 39]
        assert all(abs(a - b) <= 1.5 for a, b in zip(d["end_plate"]["ticks_measured_mm"], (39, 39, 150, 39, 39)))
        assert d["end_plate"]["bolt_count"] == 4
    assert facts["end_plate"]["width_mm"] == 306
