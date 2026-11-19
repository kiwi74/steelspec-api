"""Victoria pilot plate (E-07 / E-09 base plate): plans only, fails closed."""
import datetime
import os
from pathlib import Path

import pytest
from pypdf import PdfReader

from app.cad_engine import pilot_plate_victoria as pp

FACTS = {"details": {"E-07": {"chain_horizontal": [90, 150], "chain_vertical": [90, 150], "note": pp._PLATE_NOTE},
                     "E-09": {"chain_horizontal": [90, 150], "chain_vertical": [], "note": pp._PLATE_NOTE}},
         "length_mm": 240, "width_mm": 240, "thickness_mm": 6}


def _text(path):
    return " ".join((page.extract_text() or "") for page in PdfReader(str(path)).pages)


def _render(tmp_path):
    out = tmp_path / "plate.pdf"
    from app.cad_engine.shop_part_sheet import render_shop_part_sheet
    model = pp.build_model(FACTS)
    render_shop_part_sheet(model, out, package_id="SS-C1152-PILOT", project_id="49 Victoria Ave (C1152)",
                           issue_date=datetime.date(2026, 11, 20),
                           general_notes=[(pp._PLATE_NOTE, "MDS A-12 E-07 and A-16 E-09")])
    return out


def test_sheet_keeps_the_banner_withholds_holes_and_lists_assumptions(tmp_path):
    text = _text(_render(tmp_path))
    for value in ("NOT FOR FABRICATION", "NO ESTABLISHED HOLES", "TABLE A", "TABLE B", "R9", "R5",
                  "hole positions", "plate code", "NOT ESTABLISHED", "NOT ASSIGNED"):
        assert value in text, value


def test_derived_outline_is_shown_in_brackets_and_thickness_plainly(tmp_path):
    text = _text(_render(tmp_path))
    assert "(240)" in text            # arithmetic on printed chains, not a printed number
    assert "(6)" not in text          # "6mm Base plate" is printed


def test_no_hole_positions_are_invented_and_no_shop_data_is_used():
    model = pp.build_model(FACTS)
    assert model.holes == () and not model.views[0].holes
    assert [a.value for a in model.assumptions] == [24, 300]
    src = Path(pp.__file__).read_text().lower()
    for shop_only in ("p018", "p005", "fabrication solutions", "shop_library", "wmf draughting"):
        assert shop_only not in src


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
def test_real_plans_give_240_by_240_by_6_and_the_two_details_agree():
    pytest.importorskip("pymupdf")
    facts = pp.read_pilot_plate(str(_plans()))
    assert (facts["length_mm"], facts["width_mm"], facts["thickness_mm"]) == (240, 240, 6)
    e7, e9 = facts["details"]["E-07"], facts["details"]["E-09"]
    assert e7["chain_horizontal"] == [90, 150] and e7["chain_vertical"] == [90, 150]
    assert e9["chain_horizontal"] == [90, 150] and e9["chain_vertical"] == [] and e9["width_printed"] is False
    for d in (e7, e9):
        assert all(abs(v - 240) <= 2 for v in d["plate_drawn_mm"])
