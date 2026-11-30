"""Blair's 30 Nov answers on the Victoria pilot plates: Q13 scaled anchors, Q14 second plate, Q15 39 mm border.

Everything is opt-in (``blair_30nov=True``) or a new part; the 20 Nov output is unchanged.
"""
import copy
import datetime
import os
from pathlib import Path

import pytest
from pypdf import PdfReader

from app.cad_engine import pilot_plate_victoria as pp
from app.cad_engine.shop_part_sheet import render_shop_part_sheet

ANCHORS = {"status": "OBSERVED_SCALED", "method": "test",
           "holes": [{"x_mm": 45, "y_mm": 75, "raw_x_mm": 44.99, "raw_y_mm": 74.98, "drawn_diameter_mm": 24.0},
                     {"x_mm": 165, "y_mm": 195, "raw_x_mm": 164.96, "raw_y_mm": 194.95, "drawn_diameter_mm": 24.0}]}
_E7 = {"chain_horizontal": [90, 150], "chain_vertical": [90, 150], "note": pp._PLATE_NOTE,
       "post": {"x_mm": 90.0, "y_mm": 0.0, "size_mm": [150.0, 150.0]}, "plate_drawn_mm": (239.9, 239.9),
       "anchors": ANCHORS,
       "end_plate": {"ticks_measured_mm": [38.5, 39.0, 150.0, 39.0, 38.5], "chain_read_mm": [39, 39, 150, 39, 39],
                     "note": "6mm end plate with 4/M20 bolts"}}
_E9 = {"chain_horizontal": [90, 150], "chain_vertical": [], "note": pp._PLATE_NOTE,
       "post": {"x_mm": 90.0, "y_mm": 0.0, "size_mm": [150.0, 150.0]}, "plate_drawn_mm": (239.9, 239.9),
       "anchors": ANCHORS,
       "end_plate": {"ticks_measured_mm": [39.5, 39.0, 150.0, 39.5, 39.0], "chain_read_mm": [39, 39, 150, 39, 39],
                     "note": "6mm end plate with 4/M20 bolts"}}
FACTS = {"details": {"E-07": _E7, "E-09": _E9}, "length_mm": 240, "width_mm": 240, "thickness_mm": 6,
         "post": {"x_mm": 90.0, "y_mm": 0.0, "size_mm": [150.0, 150.0]}, "anchors": ANCHORS,
         "variant_e09": {"shape": "L_NOTCH", "notch_corner": "top-left", "notch_mm": [90.0, 90.0]},
         "end_plate": {"width_mm": 306, "thickness_mm": 6, "bolt_count": 4, "bolt": "M20", "details": ["E-07", "E-09"]}}


def _text(path):
    return " ".join((page.extract_text() or "") for page in PdfReader(str(path)).pages)


def _render(tmp_path, model, name="p.pdf"):
    out = tmp_path / name
    render_shop_part_sheet(model, out, package_id="SS-C1152-PILOT", project_id="49 Victoria Ave (C1152)",
                           issue_date=datetime.date(2026, 11, 30), general_notes=[(pp._PLATE_NOTE, "MDS A-12 E-07")])
    return out


def _area(poly):
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]))) / 2


# ------------------------------------------------------------------------------------------- Q13: anchor holes
class _R:
    def __init__(self, x0, y0, x1, y1):
        self.x0, self.y0, self.x1, self.y1 = x0, y0, x1, y1
        self.width, self.height = x1 - x0, y1 - y0


def _circle(cx, cy, dia_mm, colour=pp._ANCHOR_GREEN, items=4):
    r = dia_mm / pp._MM_PER_PT_AT_1_10 / 2
    return {"color": colour, "rect": _R(cx - r, cy - r, cx + r, cy + r), "items": [("c",)] * items}


PLATE = _R(100.0, 100.0, 168.0, 168.0)        # 240 mm at 1:10 is about 68 pt
K = pp._MM_PER_PT_AT_1_10


class _Page:
    def __init__(self, drawings):
        self._d = drawings

    def get_drawings(self):
        return self._d


def _at(x_mm, y_mm):                           # plate frame (x right, y up from the bottom) to page points
    return PLATE.x0 + x_mm / K, PLATE.y1 - y_mm / K


def test_anchor_holes_are_read_from_green_circles_and_rounded_to_a_mm():
    page = _Page([_circle(*_at(45.3, 74.6), 24.0), _circle(*_at(165.0, 195.0), 24.0)])
    got = pp._anchor_holes(page, PLATE)
    assert got["status"] == "OBSERVED_SCALED"
    assert [(h["x_mm"], h["y_mm"]) for h in got["holes"]] == [(45, 75), (165, 195)]
    assert got["holes"][0]["raw_x_mm"] == pytest.approx(45.3, abs=0.05)
    assert got["holes"][0]["drawn_diameter_mm"] == 24.0


@pytest.mark.parametrize("drawings,why", [
    ([_circle(*_at(45, 75), 24.0)], "draws 1"),                                                       # one symbol
    ([_circle(*_at(45, 75), 24.0), _circle(*_at(165, 195), 24.0), _circle(*_at(100, 100), 24.0)], "draws 3"),
    ([_circle(*_at(45, 75), 24.0), _circle(*_at(165, 195), 24.0, colour=(0, 0, 0))], "draws 1"),      # not green
    ([_circle(*_at(45, 75), 24.0), _circle(*_at(165, 195), 20.8)], "draws 1"),                        # bolt in elevation
    ([_circle(*_at(45, 75), 24.0), _circle(*_at(400, 400), 24.0)], "draws 1"),                        # outside the plate
    ([_circle(*_at(45, 75), 24.0), _circle(*_at(165, 195), 24.0, items=2)], "draws 1"),               # not a full circle
])
def test_anything_but_two_anchor_symbols_is_not_established_and_nothing_is_taken(drawings, why):
    got = pp._anchor_holes(_Page(drawings), PLATE)
    assert got["status"] == "NOT_ESTABLISHED" and got["holes"] == [] and why in got["reason"]


def test_default_base_plate_still_withholds_the_holes_and_says_nothing_about_orange(tmp_path):
    model = pp.build_model(FACTS)
    assert model.holes == () and model.holes_basis is None and not model.views[0].holes
    text = _text(_render(tmp_path, model))
    assert "NO ESTABLISHED HOLES" in text and "ORANGE" not in text and "PILOT_E09" not in text


def test_blair_base_plate_draws_the_two_scaled_holes_orange_unconfirmed_and_keeps_the_banner(tmp_path):
    model = pp.build_model(FACTS, blair_30nov=True)
    assert model.holes == ((45.0, 75.0, 24.0), (165.0, 195.0, 24.0)) and model.holes_basis == "SCALED"
    qa = {q.code: q for q in model.qa}
    assert qa["PILOT_HOLE_SCALED"].classification == "OBSERVED_SCALED" and qa["PILOT_HOLE_SCALED"].severity == "BLOCKING"
    assert "PILOT_HOLE_POSITIONS" not in qa and "PILOT_E09_VARIANT" not in qa      # Q14 settled it
    assert "supports B23" in model.detail_reference and "not read from the plans" in model.detail_reference
    text = _text(_render(tmp_path, model))
    for value in ("NOT FOR FABRICATION", "SCALED (UNCONFIRMED)", "2 HOLES Ø24", "ORANGE = SCALED", "TABLE D",
                  "OBSERVED_SCALED", "(45)", "(120)", "(75)", "named account, authority not verified"):
        assert value in text, value
    assert "NO ESTABLISHED HOLES" not in text and "CONTINUED" not in text


def test_unreadable_anchors_keep_the_holes_withheld_and_say_why(tmp_path):
    facts = copy.deepcopy(FACTS)
    facts["details"]["E-07"]["anchors"] = {"status": "NOT_ESTABLISHED", "holes": [],
                                           "reason": "the plan view draws 1 anchor symbols inside the plate; the plans print 2/M20"}
    model = pp.build_model(facts, blair_30nov=True)
    assert model.holes == () and model.holes_basis is None
    statement = next(q.statement for q in model.qa if q.code == "PILOT_HOLE_POSITIONS")
    assert "could not be scaled" in statement and "draws 1 anchor" in statement


# -------------------------------------------------------------------------------------- Q14: the second plate
@pytest.mark.parametrize("corner,nw,nh", [("top-left", 90, 90), ("top-right", 90, 60), ("bottom-left", 30, 90),
                                          ("bottom-right", 100, 40)])
def test_notch_outline_has_six_vertices_inside_the_envelope_and_the_right_area(corner, nw, nh):
    poly = pp._notch_outline(240, 240, corner, nw, nh)
    assert len(poly) == 6 and all(0 <= x <= 240 and 0 <= y <= 240 for x, y in poly)
    assert _area(list(poly)) == pytest.approx(240 * 240 - nw * nh)


def test_top_left_notch_outline_matches_the_e09_drawing():
    assert pp._notch_outline(240, 240, "top-left", 90, 90) == ((0, 0), (240, 0), (240, 240), (90, 240), (90, 150), (0, 150))
    with pytest.raises(pp.PilotPlateError):
        pp._notch_outline(240, 240, "middle", 90, 90)


def test_e09_plate_is_an_l_shape_with_scaled_dimensions_orange_and_its_own_part_id(tmp_path):
    model = pp.build_e09_base_plate_model(FACTS)
    assert model.part_id == "VIC-BP-E09" and model.part_id != pp.build_model(FACTS).part_id
    assert model.drawing_number != pp.build_model(FACTS, blair_30nov=True).drawing_number
    dims = {d.label: d for d in model.dimensions}
    assert dims["LENGTH"].classification == "DERIVED" and dims["WIDTH"].classification == "OBSERVED_SCALED"
    assert dims["THICKNESS"].classification == "FACT"
    view = model.views[0]
    assert view.notch == ("top-left", 90.0, 90.0) and len(view.outline) == 6
    assert model.area_mm2 == 240 * 240 - 90 * 90
    assert model.holes == ((45.0, 75.0, 24.0), (165.0, 195.0, 24.0)) and model.holes_basis == "SCALED"
    assert "supports B8" in model.detail_reference
    codes = {q.code: q for q in model.qa}
    assert codes["PILOT_E09_NOTCH"].classification == "OBSERVED_SCALED"
    text = _text(_render(tmp_path, model))
    for value in ("VIC-BP-E09", "NOT FOR FABRICATION", "(90)", "(240)", "240 x 240 (SCALED)", "plate shape",
                  "2.3 kg", "area 49500 mm2", "SCALED (UNCONFIRMED)", "supports B8"):
        assert value in text, value
    assert "CONTINUED" not in text


def test_e09_mass_uses_the_notched_area_not_the_envelope(tmp_path):
    text = _text(_render(tmp_path, pp.build_e09_base_plate_model(FACTS)))
    assert "2.3 kg" in text and "2.7 kg" not in text           # 240 x 240 x 6 would be 2.7 kg


def test_e09_plate_refuses_when_e09_draws_no_l_shape_and_can_withhold_the_holes():
    with pytest.raises(pp.PilotPlateError):
        pp.build_e09_base_plate_model({**FACTS, "variant_e09": None})
    m = pp.build_e09_base_plate_model(FACTS, scaled_holes=False)
    assert m.holes == () and m.holes_basis is None
    assert any(q.code == "PILOT_HOLE_POSITIONS" for q in m.qa)


def test_the_two_base_plates_are_different_parts():
    a, b = pp.build_model(FACTS, blair_30nov=True), pp.build_e09_base_plate_model(FACTS)
    assert not a.views[0].outline and b.views[0].outline
    assert a.area_mm2 is None and b.area_mm2 < 240 * 240


# ------------------------------------------------------------------------------- Q15: the 39 mm border standard
def test_default_end_plate_is_unchanged_open_ended():
    m = pp.build_end_plate_model(FACTS)
    dims = {d.label: d for d in m.dimensions}
    assert dims["WIDTH"].value_mm is None and dims["WIDTH"].classification == "NOT_ESTABLISHED"
    assert m.holes == () and m.holes_basis is None and len(m.citations) == 1


def test_blair_end_plate_is_306_deep_with_four_bolts_39_in_from_each_edge_all_orange(tmp_path):
    m = pp.build_end_plate_model(FACTS, blair_30nov=True)
    dims = {d.label: d for d in m.dimensions}
    assert dims["LENGTH"].value_mm == 306 and dims["LENGTH"].classification == "DERIVED"
    assert dims["WIDTH"].value_mm == 306 and dims["WIDTH"].classification == "ASSUMED_STANDARD"
    assert sorted(m.holes) == [(39.0, 39.0, 22.0), (39.0, 267.0, 22.0), (267.0, 39.0, 22.0), (267.0, 267.0, 22.0)]
    assert m.holes_basis == "ASSUMED_STANDARD" and m.views[0].overlays == ((78.0, 78.0, 150.0, 150.0, "150x6 SHS POST (REF.)"),)
    qa = {q.code: q for q in m.qa}
    assert qa["PILOT_EP_DEPTH"].classification == "ASSUMED_STANDARD" and "Q26" in qa["PILOT_EP_DEPTH"].statement
    assert "our reading" in qa["PILOT_EP_DEPTH"].statement
    assert qa["PILOT_EP_HOLES"].classification == "ASSUMED_STANDARD"
    text = _text(_render(tmp_path, m, "end.pdf"))
    for value in ("NOT FOR FABRICATION", "6 PL 306 x 306 (ASSUMED)", "4 HOLES Ø22", "ASSUMED STANDARD, UNCONFIRMED",
                  "X PRINTED, Y ASSUMED", "(306)", "ORANGE = SCALED", "plate depth", "Q15 c", "ASSUMED_STANDARD",
                  "FROM AN ASSUMED OR SCALED DIMENSION"):
        assert value in text, value
    assert "DEPTH NOT ESTABLISHED" not in text and "CONTINUED" not in text


def test_the_border_and_depth_follow_the_printed_chain_not_a_hard_coded_39():
    facts = copy.deepcopy(FACTS)
    facts["details"]["E-07"]["end_plate"]["chain_read_mm"] = [40, 40, 150, 40, 40]
    facts["end_plate"]["width_mm"] = 310
    m = pp.build_end_plate_model(facts, blair_30nov=True)
    assert {d.label: d.value_mm for d in m.dimensions}["WIDTH"] == 310
    assert sorted({x for x, _, _ in m.holes}) == [40.0, 270.0] and sorted({y for _, y, _ in m.holes}) == [40.0, 270.0]


def test_blair_flag_does_not_leak_into_the_default_models():
    for build in (pp.build_model, pp.build_end_plate_model):
        m = build(FACTS)
        assert m.holes_basis is None and m.holes == () and BLAIR_TEXT not in " ".join(m.citations)


BLAIR_TEXT = "30 Nov 2026"


def test_no_scaled_or_assumed_value_is_classified_as_printed():
    for m in (pp.build_model(FACTS, blair_30nov=True), pp.build_e09_base_plate_model(FACTS),
              pp.build_end_plate_model(FACTS, blair_30nov=True)):
        assert not any(q.classification == "FACT" for q in m.qa)
        for d in m.dimensions:
            if d.label == "WIDTH" and m.part_id != "VIC-BP-E07":
                assert d.classification in ("OBSERVED_SCALED", "ASSUMED_STANDARD")
        assert m.holes_basis in ("SCALED", "ASSUMED_STANDARD")


def test_nothing_imports_the_blair_builders_outside_the_pilot_and_its_script():
    root = Path(pp.__file__).resolve().parents[2]
    hits = []
    for folder in ("app", "scripts"):
        for p in (root / folder).rglob("*.py"):
            if p.name in ("pilot_plate_victoria.py", "blair_review_answers.py"):     # the module, its script, the record
                continue
            if "build_e09_base_plate_model" in p.read_text(encoding="utf-8") or "blair_30nov" in p.read_text(encoding="utf-8"):
                hits.append(str(p.relative_to(root)))
    assert hits == []


# ---------------------------------------------------------------------------------------------- real plans
def _plans():
    env = os.environ.get("STEELSPEC_VICTORIA_PLANS")
    if env and Path(env).exists():
        return Path(env)
    for base in (Path.home() / "mnt", Path.home() / "Documents"):
        if base.exists():
            for p in base.glob("**/49 Victoria Ave/MDS CONSTRUCTION PLANS/Archive/Revised Sheets 7*8*19.pdf"):
                return p
    return None


@pytest.mark.skipif(_plans() is None, reason="Victoria MDS plans not available")
def test_real_plans_anchor_positions_and_all_three_blair_sheets(tmp_path):
    pytest.importorskip("pymupdf")
    facts = pp.read_pilot_plate(str(_plans()))
    for detail in ("E-07", "E-09"):
        a = facts["details"][detail]["anchors"]
        assert a["status"] == "OBSERVED_SCALED"
        assert [(h["x_mm"], h["y_mm"]) for h in a["holes"]] == [(45, 75), (165, 195)]
        assert all(h["drawn_diameter_mm"] == 24.0 for h in a["holes"])
        assert all(abs(h["raw_x_mm"] - h["x_mm"]) < 0.2 and abs(h["raw_y_mm"] - h["y_mm"]) < 0.2 for h in a["holes"])
    assert facts["anchors"] == facts["details"]["E-07"]["anchors"]
    day = datetime.date(2026, 11, 30)
    pp.render_pilot_plate(str(_plans()), tmp_path / "a.pdf", day, blair_30nov=True)
    pp.render_pilot_e09_base_plate(str(_plans()), tmp_path / "b.pdf", day, facts=facts)
    pp.render_pilot_end_plate(str(_plans()), tmp_path / "c.pdf", day, facts=facts, blair_30nov=True)
    for name, needles in (("a.pdf", ("VIC-BP-E07", "2 HOLES Ø24", "supports B23")),
                          ("b.pdf", ("VIC-BP-E09", "supports B8", "(90)")),
                          ("c.pdf", ("VIC-EP-E07-E09", "4 HOLES Ø22", "306 x 306 (ASSUMED)"))):
        text = _text(tmp_path / name)
        assert "NOT FOR FABRICATION" in text and "CONTINUED" not in text
        for n in needles:
            assert n in text, (name, n)
