"""Plan detail reader: MDS plans only (Blair, 19 Nov 2026)."""
import os
from pathlib import Path

import pytest

from app.cad_engine import plan_detail_reader as R
from app.cad_engine.plan_detail_reader import TextLine as T


def L(text, x, y, size=11.0, w=60.0):
    return T(x, y, x + w, y + size, text, size)


def e06():
    """E-06 as printed on Victoria A-12 (tag at 600,1568): a number above the word Seating."""
    return [L("E-06", 600, 1568, 15.4), L("A-12", 603, 1584, 15.4), L("UC to Block Seating", 881, 1568, 15.4, 200),
            L("1:10", 987, 1584, 15.4),
            L("200", 774, 1261), L("Seating", 767, 1271), L("2/M16 Hold Down Bolts", 891, 1386, w=110),
            L("Blockwork", 891, 1443), L("Specified UC", 891, 1308), L("Seating Height -   - 2600", 703, 1412, w=130)]


def e18_with_neighbour_above():
    """E-18 (250UC73 to 200UC46): a 40 | 40 chain, gauges, two bolts; a neighbour's title sits above."""
    return [L("E-16", 54, 1250, 15.4), L("250UC73 to 310UC137 (1)", 230, 1251, 15.4, 220),
            L("E-18", 56, 1512, 15.4), L("A-16", 59, 1528, 15.4), L("250UC73 to 200UC46 (1)", 243, 1513, 15.4, 220),
            L("1:10", 389, 1527, 15.4),
            L("40 40", 208, 1365), L("99", 194, 1385), L("55 100", 194, 1408),
            L("2/M24 bolts at", 325, 1389, w=80), L("gauge to suit beam", 325, 1401, w=90),
            L("10mm Stiffener both", 326, 1418, w=95), L("sides", 326, 1430, w=30),
            L("200 UC 46", 328, 1351), L("250 UC73", 76, 1400)]


def test_seat_is_read_only_where_a_number_sits_above_the_word_seating():
    page = R.read_page(e06())
    d = page.details[0]
    assert (d.detail_id, d.sheet, d.scale, d.title) == ("E-06", "A-12", "1:10", "UC to Block Seating")
    assert d.end_position["status"] == R.STATUS_PRINTED and d.end_position["mm"] == 200
    assert not d.flags
    assert [i.text for i in d.items if i.kind == "seat"] == ["200"]


def test_bolted_end_is_not_established_and_chain_is_listed_not_interpreted():
    page = R.read_page(e18_with_neighbour_above())
    d = [x for x in page.details if x.detail_id == "E-18"][0]
    assert d.title == "250UC73 to 200UC46 (1)"
    assert d.title_sections == ("250UC73", "200UC46") and d.title_suffix == "1"
    assert d.end_position["status"] == R.STATUS_NOT_ESTABLISHED
    assert [f["code"] for f in d.flags] == ["END_POSITION_NOT_ESTABLISHED"]
    assert "40 40" in [i.text for i in d.items if i.kind == "dimension"]
    bolt = [i for i in d.items if i.kind == "bolt"][0]
    assert bolt.value == {"count": 2, "size": "M24"} and "gauge to suit beam" in bolt.text
    # the neighbour's title above is not part of this detail
    assert all("310UC137" not in i.text for i in d.items)


def test_unlabelled_number_on_a_seat_detail_is_flagged_not_taken_as_the_seat():
    lines = [L("E-08", 42, 372, 15.4), L("A-16", 45, 388, 15.4),
             L("75", 194, 206), L("2/M16 Hold Down Bolts", 288, 243, w=110), L("Specified  UC", 287, 196)]
    d = R.read_page(lines).details[0]
    assert d.end_position["status"] == R.STATUS_NOT_ESTABLISHED and d.end_position["kind"] == "seat"
    codes = {f["code"] for f in d.flags}
    assert {"SEAT_NOT_PRINTED", "UNLABELLED_NUMBER", "TITLE_NOT_FOUND"} <= codes
    assert not [i for i in d.items if i.kind == "seat"]


def test_run_together_digits_are_flagged_and_kept_raw():
    lines = [L("E-21", 600, 1318, 15.4), L("200UC46 to 200UB22 (1)", 811, 1319, 15.4, 200),
             L("3030", 761, 1200, 8.8), L("2/M20 bolts at", 858, 1230, w=80)]
    d = R.read_page(lines).details[0]
    flag = [f for f in d.flags if f["code"] == "AMBIGUOUS_DIGITS"][0]
    assert flag["item"] == "3030" and "30 | 30" in flag["reason"]
    assert "3030" in [i.text for i in d.items if i.kind == "dimension"]


def test_bubbles_resolve_across_sheets_and_unknown_targets_are_reported():
    page1 = [L("E-01", 42, 1222, 15.4), L("A-12", 44, 1238, 15.4), L("310UC97 to 310UC158 (3)", 255, 1222, 15.4, 220),
             L("2/M24 bolts at", 300, 1100, w=80),
             L("E-23", 1552, 796, 7.8, 17), L("A-16", 1552, 805, 7.8, 17), L("B21: 310UC118", 1525, 820, 8.8, 60),
             L("E-99", 1000, 796, 7.8, 17), L("A-16", 1000, 805, 7.8, 17)]
    page2 = [L("E-23", 1111, 1086, 15.4), L("A-16", 1114, 1102, 15.4), L("200UC60 to 310UC118 (1)", 1330, 1086, 15.4, 220),
             L("2/M20 bolts at", 1300, 1000, w=80)]
    r1, r2 = R.read_page(page1, 0), R.read_page(page2, 1)
    R.resolve_bubbles([r1, r2])
    e23 = r2.details[0]
    assert len(e23.bubbles) == 1 and e23.bubbles[0].cross_sheet and e23.bubbles[0].nearby_labels[0][0] == "B21: 310UC118"
    assert [b.detail_id for b in r1.unresolved_bubbles] == ["E-99"]


def test_text_printed_twice_in_the_same_place_is_read_once():
    lines = [L("E-07", 1550, 1599, 15.4), L("150 SHS to 310UC97", 1700, 1599, 15.4, 520),
             L("6mm Base plate with 2/M20 Chemset", 1919, 1487, w=140), L("anchors (70mm min distance", 1919, 1499, w=140),
             L("6mm Base plate with 2/M20 Chemset", 1919, 1487, w=140), L("anchors (70mm min distance", 1919, 1499, w=140)]
    d = R.read_page(lines).details[0]
    bolts = [i for i in d.items if i.kind == "bolt"]
    assert len(bolts) == 1 and bolts[0].text == "6mm Base plate with 2/M20 Chemset anchors (70mm min distance"


def test_shop_data_is_not_an_input():
    """The module has no parameter, import or constant that takes a shop drawing."""
    src = Path(R.__file__).read_text().lower()
    for word in ("fabrication solutions", "shop_set", "shop mark"):
        assert word not in src.replace("shop drawings are never a source", "").replace(
            "fabrication solutions (shop) drawings never", "")


PLANS = Path(os.environ.get("STEELSPEC_VICTORIA_PLANS", "")) if os.environ.get("STEELSPEC_VICTORIA_PLANS") else None


def _find_plans():
    if PLANS and PLANS.exists():
        return PLANS
    for root in (Path.home() / "mnt", Path.home() / "Documents", Path("/mnt/user-data/uploads")):
        for p in root.glob("**/49 Victoria Ave/MDS CONSTRUCTION PLANS/Archive/Revised Sheets 7*8*19.pdf") if root.exists() else []:
            return p
    return None


@pytest.mark.skipif(_find_plans() is None, reason="Victoria MDS plans not available")
def test_victoria_a12_a16_real_read():
    pytest.importorskip("pymupdf")
    a12, a16 = R.read_pdf(str(_find_plans()), [1, 2])
    assert (a12.page_sheet, len(a12.details), len(a12.bubbles)) == ("A-12", 8, 19)   # 8 since 23 Nov: E-06B (butt weld) is read as its own detail
    assert (a16.page_sheet, len(a16.details), len(a16.bubbles)) == ("A-16", 15, 39)
    assert not a12.unresolved_bubbles and not a16.unresolved_bubbles
    by = {d.detail_id: d for d in a12.details + a16.details}
    assert by["E-06"].end_position["mm"] == 200
    for k in ("E-27", "E-08", "E-26"):
        assert by[k].end_position["status"] == R.STATUS_NOT_ESTABLISHED
    assert "75" in [i.text for i in by["E-08"].items if i.kind == "dimension"]
    assert by["E-18"].end_position["status"] == R.STATUS_NOT_ESTABLISHED
    assert "40 40" in [i.text for i in by["E-18"].items if i.kind == "dimension"]
    assert any(f["code"] == "AMBIGUOUS_DIGITS" and f["item"] == "3030" for f in by["E-21"].flags)
    assert any(b.cross_sheet for d in a16.details for b in d.bubbles)   # the A-12 E-23 bubble points to A-16


def test_bracketed_title_number_is_a_quantity_of_that_connection_and_changes_nothing_else():
    """Blair, Q4 (1 Dec 2026): "(3)" is how many of that connection there are."""
    page = R.read_page(e18_with_neighbour_above())
    d = [x for x in page.details if x.detail_id == "E-18"][0]
    assert d.title_quantity == 1 and d.title_suffix == "1"
    assert d.title_sections == ("250UC73", "200UC46")
    assert "title_quantity" not in d.to_dict()          # a reading's shape is unchanged
    assert not any("(" in s for s in d.title_sections)
    d.title_suffix = "3"
    assert d.title_quantity == 3
    d.title_suffix = None                                # no bracketed number: no quantity, which is not one
    assert d.title_quantity is None
