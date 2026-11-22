"""M2.3 (T3.2) — plate hole schedule, hole placement gate, bolt length and association gaps.

Light harness: duck-typed parts and connections, so no database, Storage or network.
"""
from __future__ import annotations

import datetime
import os
from types import SimpleNamespace

os.environ.setdefault("SUPABASE_URL", "https://m23-holes.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m23-holes-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.cad_engine import hole_schedule as hs  # noqa: E402
from app.cad_engine import shop_connection_schedules as sc  # noqa: E402
from app.cad_engine.detailer_practice import PILOT_PROFILE  # noqa: E402
from app.cad_engine.plate_hole_detail import PlateHoleDetail  # noqa: E402

KW = dict(package_id="PKG", project_id="PRJ", issue_date=datetime.date(2026, 11, 22))


def _part(part_id="SS-PT-9001", *, length=340, width=180, count=None, diameter=None,
          centres=None, bolt_size=None, bolt_quantity=None, conflicted=()):
    return SimpleNamespace(
        part_id=part_id, detail_reference="25/S101", outline_length_mm=length,
        outline_width_mm=width, hole_count=count, hole_diameter_mm=diameter,
        hole_centres_mm=centres, bolt_size=bolt_size, bolt_quantity=bolt_quantity,
        conflicted_fields=conflicted)


def _detail(*, quantity=4, diameter=22.0, along_length=(85.0, 170.0, 85.0),
            along_width=(45.0, 90.0, 45.0), source="S101", page=12, datum=None,
            competing=()):
    return PlateHoleDetail(
        quantity=quantity, diameter_mm=diameter, chain_along_length_mm=along_length,
        chain_along_width_mm=along_width, source_drawing=source, source_page=page,
        datum_origin=datum, competing_dimensions_mm=competing)


def _rows(part, detail=None, *, by=None, on=None, practice=None):
    supplied = None
    if detail is not None:
        supplied = {part.part_id: hs.SuppliedHoleDetail(detail, by, on)}
    return hs.build_hole_rows(SimpleNamespace(parts=(part,)), supplied, practice)[0]


ASYMMETRIC = dict(quantity=4, diameter=22.0, along_length=(96.0, 140.0, 62.0),
                  along_width=(50.0, 100.0, 50.0))


# ---- placed ------------------------------------------------------------------------------

def test_symmetric_chains_place_the_holes_without_a_datum():
    row = _rows(_part(), _detail())
    assert row["status"] == hs.STATUS_PLACED
    assert row["centres"] == ((85.0, 45.0), (85.0, 135.0), (255.0, 45.0), (255.0, 135.0))
    assert row["count"] == "4" and row["diameter"] == "22"
    assert row["edge_length"] == "85 | 85" and row["edge_width"] == "45 | 45"
    assert row["basis"] == "S101 P12"
    assert row["reasons"] == ()


def test_asymmetric_chain_with_stated_start_datum_is_placed():
    row = _rows(_part(length=298, width=200), _detail(**ASYMMETRIC, datum="START"))
    assert row["status"] == hs.STATUS_PLACED
    assert (96.0, 50.0) in row["centres"] and (236.0, 150.0) in row["centres"]
    assert row["edge_length"] == "96 | 62"


def test_asymmetric_chain_with_stated_end_datum_is_mirrored():
    row = _rows(_part(length=298, width=200), _detail(**ASYMMETRIC, datum="END"))
    assert row["status"] == hs.STATUS_PLACED
    assert row["edge_length"] == "62 | 96"


def test_placed_pattern_is_never_called_a_fact_and_says_if_confirmed():
    row = _rows(_part(), _detail())
    assert row["confirmation"] == "NOT CONFIRMED BY A NAMED PERSON"
    assert "FACT" not in row["status"] and "FACT" not in row["confirmation"]
    confirmed = _rows(_part(), _detail(), by="Blair Ashton", on="2026-11-22")
    assert confirmed["confirmation"] == (
        "CONFIRMED BY Blair Ashton 2026-11-22 (NAMED, AUTHORITY NOT VERIFIED)")
    assert confirmed["status"] == hs.STATUS_PLACED


@pytest.mark.parametrize("by,on", [("Blair", None), (None, "2026-11-22"), ("  ", "2026-11-22"),
                                   ("Blair", ""), (5, "2026-11-22")])
def test_confirmation_needs_both_a_name_and_a_date(by, on):
    assert _rows(_part(), _detail(), by=by, on=on)["confirmation"] == (
        "NOT CONFIRMED BY A NAMED PERSON")


def test_source_without_a_page_prints_the_drawing_only():
    assert _rows(_part(), _detail(page=None))["basis"] == "S101"


# ---- refused -----------------------------------------------------------------------------

def test_asymmetric_chain_without_a_datum_is_not_placed():
    row = _rows(_part(length=298, width=200), _detail(**ASYMMETRIC))
    assert row["status"] == hs.STATUS_NOT_PLACED
    assert row["centres"] == () and row["centres_text"] == hs.HOLE_NOT_ESTABLISHED
    assert row["edge_length"] == hs.HOLE_NOT_ESTABLISHED
    assert any("DOES NOT STATE WHICH END" in item for item in row["reasons"])


def test_competing_dimensions_are_not_reconciled():
    row = _rows(_part(), _detail(competing=(30.0, 35.0)))
    assert row["status"] == hs.STATUS_NOT_PLACED
    assert any("MORE THAN ONE DIMENSION" in item for item in row["reasons"])


def test_chain_that_does_not_close_is_not_placed():
    row = _rows(_part(length=350), _detail())
    assert row["status"] == hs.STATUS_NOT_PLACED
    assert any("DOES NOT CLOSE" in item for item in row["reasons"])


def test_chains_that_place_a_different_number_of_holes_are_not_placed():
    row = _rows(_part(), _detail(quantity=6))
    assert row["status"] == hs.STATUS_NOT_PLACED
    assert any("PLACE 4 HOLES" in item for item in row["reasons"])


def test_a_hole_detail_without_a_named_source_places_nothing():
    for source in (None, "", "   "):
        row = _rows(_part(), _detail(source=source))
        assert row["status"] == hs.STATUS_NOT_PLACED
        assert "THE HOLE DETAIL DOES NOT NAME A SOURCE DRAWING" in row["reasons"]
        assert row["basis"] == "SOURCE NOT NAMED"


@pytest.mark.parametrize("length,width,expected", [
    (None, 180, "PLATE LENGTH NOT ESTABLISHED"),
    (340, None, "PLATE WIDTH NOT ESTABLISHED"),
    (0, 180, "PLATE LENGTH NOT ESTABLISHED"),
    (-340, 180, "PLATE LENGTH NOT ESTABLISHED"),
    (340, True, "PLATE WIDTH NOT ESTABLISHED"),
    (float("nan"), 180, "PLATE LENGTH NOT ESTABLISHED"),
    (340, float("inf"), "PLATE WIDTH NOT ESTABLISHED"),
    ("340", 180, "PLATE LENGTH NOT ESTABLISHED"),
])
def test_plate_size_must_be_held_and_positive(length, width, expected):
    row = _rows(_part(length=length, width=width), _detail())
    assert row["status"] == hs.STATUS_NOT_PLACED
    assert expected in row["reasons"]
    assert row["centres"] == ()


def test_a_zero_chain_segment_means_a_zero_edge_distance_and_is_refused():
    row = _rows(_part(length=200, width=200), _detail(
        along_length=(0.0, 100.0, 100.0), along_width=(50.0, 100.0, 50.0), datum="START"))
    assert row["status"] == hs.STATUS_NOT_PLACED
    assert any("EDGE DISTANCE" in item for item in row["reasons"])
    assert row["edge_length"] == hs.HOLE_NOT_ESTABLISHED


def test_a_negative_chain_segment_is_refused():
    row = _rows(_part(length=200, width=200), _detail(
        along_length=(-10.0, 110.0, 100.0), along_width=(50.0, 100.0, 50.0), datum="START"))
    assert row["status"] == hs.STATUS_NOT_PLACED
    assert any("WOULD NOT BE POSITIVE" in item for item in row["reasons"])


def test_package_hole_count_that_disagrees_with_the_detail_is_refused():
    row = _rows(_part(count=6), _detail())
    assert row["status"] == hs.STATUS_NOT_PLACED
    assert any("RECORDS 6 HOLES BUT THE DETAIL STATES 4" in item for item in row["reasons"])


def test_package_hole_diameter_that_disagrees_with_the_detail_is_refused():
    row = _rows(_part(diameter=24), _detail())
    assert row["status"] == hs.STATUS_NOT_PLACED
    assert any("24 MM HOLE BUT THE DETAIL STATES 22 MM" in item for item in row["reasons"])


def test_package_values_that_agree_with_the_detail_are_accepted():
    row = _rows(_part(count=4, diameter=22), _detail())
    assert row["status"] == hs.STATUS_PLACED


def test_a_conflicted_hole_field_blocks_placement_but_another_does_not():
    blocked = _rows(_part(conflicted=("hole_diameter_mm",)), _detail())
    assert blocked["status"] == hs.STATUS_NOT_PLACED
    assert any("CONFLICTING EVIDENCE ON: hole_diameter_mm" in item for item in blocked["reasons"])
    assert _rows(_part(conflicted=("bolt_grade",)), _detail())["status"] == hs.STATUS_PLACED


def test_several_reasons_are_all_listed():
    row = _rows(_part(count=6, diameter=24), _detail())
    assert len(row["reasons"]) == 2


# ---- no invented holes -------------------------------------------------------------------

def test_bolt_designation_and_count_never_make_holes():
    row = _rows(_part(bolt_size="M20", bolt_quantity=4))
    assert row["status"] == hs.STATUS_NOT_PLACED
    assert row["count"] == hs.HOLE_NOT_ESTABLISHED
    assert row["centres"] == () and row["basis"] == hs.NO_DETAIL
    assert row["reasons"] == ()


def test_recorded_hole_centres_are_not_read_as_a_placement():
    row = _rows(_part(count=2, diameter=22, centres=[[50, 50], [290, 130]]))
    assert row["status"] == hs.STATUS_NOT_PLACED
    assert row["centres"] == () and row["edge_length"] == hs.HOLE_NOT_ESTABLISHED
    assert row["reasons"] == (
        "THE PACKAGE RECORDS HOLE COUNT, DIAMETER, CENTRES BUT NO SOURCE DETAIL WITH "
        "CHAINS WAS SUPPLIED",)
    assert row["count"] == "2"


def test_detail_supplied_for_another_part_is_not_used():
    package = SimpleNamespace(parts=(_part("SS-PT-1"), _part("SS-PT-2")))
    rows = hs.build_hole_rows(
        package, {"SS-PT-2": hs.SuppliedHoleDetail(_detail())})
    assert [r["status"] for r in rows] == [hs.STATUS_NOT_PLACED, hs.STATUS_PLACED]
    assert [r["part_id"] for r in rows] == ["SS-PT-1", "SS-PT-2"]


def test_no_supplied_details_gives_one_row_per_part_all_unplaced():
    package = SimpleNamespace(parts=(_part("A"), _part("B"), _part("C")))
    rows = hs.build_hole_rows(package)
    assert len(rows) == 3 and all(r["status"] == hs.STATUS_NOT_PLACED for r in rows)


# ---- diameter ----------------------------------------------------------------------------

def test_diameter_comes_from_package_then_detail_then_flagged_assumption():
    assert _rows(_part(diameter=22))["diameter_basis"] == "PRINTED IN THE PACKAGE RECORD"
    assert _rows(_part(), _detail(competing=(30.0, 35.0)))["diameter_basis"] == (
        "PRINTED ON THE SOURCE DETAIL")
    assumed = _rows(_part(bolt_size="M20"), practice=PILOT_PROFILE)
    assert assumed["diameter"] == "22 (ASSUMED R1)"
    assert assumed["status"] == hs.STATUS_NOT_PLACED and assumed["count"] == hs.HOLE_NOT_ESTABLISHED
    assert assumed["centres"] == ()


def test_no_profile_means_no_assumed_diameter():
    row = _rows(_part(bolt_size="M20"))
    assert row["diameter"] == hs.HOLE_NOT_ESTABLISHED
    assert row["diameter_basis"] == "NOT ESTABLISHED"


def test_a_printed_diameter_beats_the_assumption():
    assert _rows(_part(diameter=24, bolt_size="M20"), practice=PILOT_PROFILE)["diameter"] == "24"


def test_conflicting_diameter_is_not_assumed():
    row = _rows(_part(bolt_size="M20", conflicted=("hole_diameter_mm",)), practice=PILOT_PROFILE)
    assert row["diameter"] == hs.HOLE_NOT_ESTABLISHED


# ---- the sheet ---------------------------------------------------------------------------

def _text(path):
    joined = "\n".join(page.extract_text() for page in PdfReader(str(path)).pages)
    return " ".join(joined.split())   # table cells wrap, so compare on normalised spacing


def test_schedule_sheet_has_a_hole_table_with_placed_and_unplaced_rows(tmp_path):
    package = SimpleNamespace(parts=(_part("SS-PT-1"), _part("SS-PT-2")))
    rows = hs.build_hole_rows(package, {"SS-PT-1": hs.SuppliedHoleDetail(_detail())})
    out = tmp_path / "s.pdf"
    sc.render_connection_schedules(out, bolt_rows=[], weld_rows=[], plate_rows=[],
                                   hole_rows=rows, **KW)
    text = _text(out)
    assert "PLATE HOLE SCHEDULE" in text
    assert "PLACED FROM PRINTED CHAINS" in text and "NOT PLACED" in text
    assert "NO HOLE IS MADE FROM A BOLT SIZE OR COUNT" in text
    assert "NOT CONFIRMED BY A NAMED PERSON" in text
    assert "{" not in text and "}" not in text
    assert "NOT FOR FABRICATION" in text


def test_without_hole_rows_the_sheet_has_no_hole_table_or_note(tmp_path):
    out = tmp_path / "s.pdf"
    sc.render_connection_schedules(
        out, bolt_rows=[], weld_rows=[],
        plate_rows=sc.build_plate_rows(SimpleNamespace(parts=(
            SimpleNamespace(
                part_id="P", plate_type="end plate", kind="plate", detail_reference="1/S1",
                outline_thickness_mm=10, outline_width_mm=100, outline_length_mm=200,
                material_grade="300", quantity=1, conflicted_fields=()),))), **KW)
    text = _text(out)
    assert "PLATE HOLE SCHEDULE" not in text
    assert "NO HOLE IS MADE FROM A BOLT SIZE" not in text


def test_nothing_to_schedule_still_raises():
    with pytest.raises(ValueError):
        sc.render_connection_schedules("x.pdf", bolt_rows=[], weld_rows=[], plate_rows=[],
                                       hole_rows=[], **KW)


def test_hole_rows_alone_are_enough_to_render(tmp_path):
    rows = hs.build_hole_rows(SimpleNamespace(parts=(_part(),)))
    out = tmp_path / "s.pdf"
    sc.render_connection_schedules(out, bolt_rows=[], weld_rows=[], plate_rows=[],
                                   hole_rows=rows, **KW)
    assert out.exists()


def test_hole_table_paginates(tmp_path):
    rows = hs.build_hole_rows(SimpleNamespace(parts=tuple(
        _part(f"SS-PT-{n:04d}") for n in range(sc.ROWS_PER_PAGE + 3))))
    out = tmp_path / "s.pdf"
    sc.render_connection_schedules(out, bolt_rows=[], weld_rows=[], plate_rows=[],
                                   hole_rows=rows, **KW)
    text = _text(out)
    assert "PLATE HOLE SCHEDULE (1 OF 2)" in text and "PLATE HOLE SCHEDULE (2 OF 2)" in text


def test_assumed_diameter_remark_says_it_establishes_no_holes():
    row = _rows(_part(bolt_size="M20"), practice=PILOT_PROFILE)
    assert "HOLE COUNT AND POSITIONS ARE NOT ESTABLISHED BY IT" in sc._hole_cells(row)[-1]


def test_unplaced_reasons_appear_in_the_remarks_cell():
    row = _rows(_part(length=350), _detail())
    cells = sc._hole_cells(row)
    assert "DOES NOT CLOSE" in cells[-1]
    assert cells[4] == hs.STATUS_NOT_PLACED


def test_source_cell_carries_source_and_confirmation():
    cells = sc._hole_cells(_rows(_part(), _detail(), by="Blair Ashton", on="2026-11-22"))
    assert cells[8].startswith("S101 P12; CONFIRMED BY Blair Ashton 2026-11-22")
    assert sc._hole_cells(_rows(_part()))[8] == hs.NO_DETAIL


def test_rows_are_deterministic():
    part, detail = _part(), _detail()
    assert _rows(part, detail) == _rows(part, detail)


# ---- bolt rows: length and association ---------------------------------------------------

def _bolt_rows(bolts):
    connection = SimpleNamespace(
        connection_id="SS-CX-9001", detail_reference="25/S101", connection_type="bolted",
        bolts=tuple(bolts), part_ids=("SS-PT-1",), unresolved_fields=())
    return sc.build_bolt_rows(SimpleNamespace(connections=(connection,)))


def test_bolt_length_is_not_established_unless_printed():
    row = _bolt_rows([{"size": "M20", "grade": "8.8/S", "quantity": 2}])[0]
    assert row["length"] == sc.NOT_ESTABLISHED and row["length_status"] == "NOT_ESTABLISHED"
    assert "BOLT LENGTH NOT ESTABLISHED" in row["remarks"]


def test_printed_bolt_length_is_shown_and_not_flagged():
    row = _bolt_rows([{"size": "M20", "grade": "8.8/S", "quantity": 2, "length_mm": 60}])[0]
    assert row["length"] == "60" and row["length_status"] == "PRINTED"
    assert "BOLT LENGTH NOT ESTABLISHED" not in row["remarks"]


@pytest.mark.parametrize("bad", [0, -60, "60", True, None, float("nan")])
def test_unusable_bolt_length_is_not_established(bad):
    row = _bolt_rows([{"size": "M20", "quantity": 2, "length_mm": bad}])[0]
    assert row["length"] == sc.NOT_ESTABLISHED


def test_bolt_length_is_never_derived_from_size_or_plates():
    row = _bolt_rows([{"size": "M24", "quantity": 4}])[0]
    assert row["length"] == sc.NOT_ESTABLISHED


def test_association_is_connection_level_unless_the_bolt_group_names_parts():
    default = _bolt_rows([{"size": "M20", "quantity": 2}])[0]
    assert default["association"] == "CONNECTION-LEVEL ONLY"
    assert "BOLT-TO-PART ASSOCIATION NOT ESTABLISHED" in default["remarks"]
    named = _bolt_rows([{"size": "M20", "quantity": 2, "part_ids": ["SS-PT-1", "SS-PT-2"]}])[0]
    assert named["association"] == "PER BOLT GROUP: SS-PT-1, SS-PT-2"
    assert "ASSOCIATION NOT ESTABLISHED" not in named["remarks"]


@pytest.mark.parametrize("bad", [[], "SS-PT-1", ["SS-PT-1", ""], [None], 5])
def test_malformed_part_list_is_not_an_association(bad):
    row = _bolt_rows([{"size": "M20", "quantity": 2, "part_ids": bad}])[0]
    assert row["association"] == "CONNECTION-LEVEL ONLY"


def test_existing_bolt_row_values_are_unchanged():
    row = _bolt_rows([{"size": "M20", "grade": "8.8/S", "quantity": 2}])[0]
    assert row["size"] == "M20" and row["qty_per_detail"] == 2
    assert row["hole"] == sc.NOT_ESTABLISHED and row["grade"] == "8.8/S"
    assert row["parts"] == "SS-PT-1"


@pytest.mark.parametrize("bad", [True, False, 0, -4, "4", 4.0, None])
def test_an_unusable_recorded_hole_count_is_not_shown_as_a_count(bad):
    row = _rows(_part(count=bad))
    assert row["count"] == hs.HOLE_NOT_ESTABLISHED
    placed = _rows(_part(count=bad), _detail())
    assert placed["status"] == hs.STATUS_PLACED and placed["count"] == "4"
