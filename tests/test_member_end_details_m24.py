"""M2.2 / T2.4: end details, holes and welds on the member sheet, only where established.

Everything new is opt-in (``member_information``); the older test files pin the default behaviour.
"""
from __future__ import annotations

import ast
import datetime
import inspect
import json
import math
import os

import pytest

os.environ.setdefault("SUPABASE_URL", "https://practice.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "practice-placeholder-not-a-credential")

from app.cad_engine import member_end_details as med  # noqa: E402
from app.cad_engine.member_end_details import build_end_details, detail_key  # noqa: E402
from app.cad_engine.member_run_sheets import build_run_sheets, render_run_sheets  # noqa: E402
from app.cad_engine import end_connection_deductions as ed  # noqa: E402

DATE = datetime.date(2026, 11, 22)
EV_S, EV_E = "Detail 32/S401 bubble 5", "Detail 40/S402"
BOLTS = [{"detail": "32/S401", "connection_id": "C1", "qty_per_detail": 4, "size": "M20", "grade": "8.8/S",
          "hole": "22 (ASSUMED R1)"}]
WELDS = [{"detail": "40/S402", "connection_id": "C2", "type": "FILLET", "size": "6 (ASSUMED R2)"},
         {"detail": "99/S999", "connection_id": "C9", "type": "BUTT", "size": "10"}]


def _ends(start_ev=EV_S, end_ev=EV_E, start_type="COLUMN_FLANGE", end_type="TIMBER_FRAMING", basis="PRINTED_DETAIL"):
    return {"start": {"type": start_type, "basis": basis, "evidence": start_ev},
            "end": {"type": end_type, "basis": basis, "evidence": end_ev}}


def _hole(**kw):
    item = dict(along_mm=40, across_mm=35, diameter_mm=22, face="web", source="Detail 32/S401, printed",
                confirmed_by="Blair Ashton", confirmed_on="2026-11-22")
    item.update(kw)
    return item


def _weld(**kw):
    item = dict(kind="fillet", size_mm=6, location="web to plate, both sides", source="Detail 40/S402, printed",
                confirmed_by="Blair Ashton", confirmed_on="2026-11-22")
    item.update(kw)
    return item


def _supplied(holes=(), welds=(), detail="32/S401", side="start"):
    return {side: {"detail": detail, "holes": list(holes), "welds": list(welds)}}


def _rows_text(details):
    return " | ".join(" ; ".join(r) for r in details.rows)


# ------------------------------------------------------------------ nothing supplied
def test_nothing_supplied_establishes_nothing_and_says_what_is_missing():
    d = build_end_details(_ends(), None, BOLTS, WELDS)
    assert not d.geometry_established and d.holes == () and d.welds == () and d.rejected == ()
    start = d.rows[0]
    assert start[:2] == ("S", "DETAIL") and "HOLES AND WELDS NOT ESTABLISHED" in start[2]
    assert "BOLT GROUP IS IN TABLE E" in start[3] and "NONE IS TAKEN FROM A BOLT DESIGNATION" in start[3]
    assert d.rows[-1] == ("—", "END DETAIL VIEW", "NOT DRAWN", "NO HOLE OR WELD GEOMETRY IS ESTABLISHED")


def test_a_bolt_group_never_creates_a_hole():
    d = build_end_details(_ends(), None, BOLTS, ())
    assert d.holes == () and not any(r[1].startswith("H") and r[1] != "HOLES" for r in d.rows)
    assert "4" not in " ".join(r[2] for r in d.rows if r[0] == "S")   # the bolt count is not echoed as holes


def test_weld_records_for_the_detail_are_recorded_not_placed_and_never_established():
    d = build_end_details(_ends(), None, BOLTS, WELDS)
    assert d.welds == ()
    placed = [r for r in d.rows if r[1] == "WELDS"]
    assert len(placed) == 1 and placed[0][0] == "E" and placed[0][3] == med.NOT_PLACED
    assert "FILLET" in placed[0][2] and "BUTT" not in _rows_text(d)     # detail 99 belongs to no end of this run


def test_weld_records_are_not_shown_for_an_unidentified_end():
    d = build_end_details(_ends(end_type="UNKNOWN"), None, BOLTS, WELDS)
    assert med.NOT_PLACED not in _rows_text(d)


@pytest.mark.parametrize("supplied", [[], "x", 5, True, {"start": "x"}, {"start": [1]}])
def test_malformed_supplied_blocks_are_ignored_without_error(supplied):
    d = build_end_details(_ends(), supplied, BOLTS, ())
    assert not d.geometry_established and d.rejected == ()


# ------------------------------------------------------------------ established
def test_a_complete_confirmed_hole_and_weld_are_established_with_their_authority_caveat():
    d = build_end_details(_ends(), {**_supplied(holes=[_hole()]), **_supplied(welds=[_weld()], detail="40", side="end")},
                          BOLTS, WELDS)
    assert d.geometry_established and d.rejected == ()
    hole, weld = d.holes[0], d.welds[0]
    assert (hole.side, hole.label, hole.along_mm, hole.across_mm, hole.diameter_mm, hole.face) == ("S", "H1", 40, 35, 22, "web")
    assert (weld.side, weld.label, weld.kind, weld.size_mm) == ("E", "W1", "FILLET", 6)
    text = _rows_text(d)
    assert "AUTHORITY NOT VERIFIED" in text and "CONFIRMED BY Blair Ashton, 2026-11-22" in text
    assert "MARKED ON THE ELEVATION" in text
    # a recorded weld row is replaced by the established weld at that end, not shown twice
    assert med.NOT_PLACED not in text


def test_labels_continue_across_the_two_ends():
    sup = {"start": {"detail": "32", "holes": [_hole(), _hole(along_mm=100)]},
           "end": {"detail": "40", "holes": [_hole(along_mm=60)]}}
    d = build_end_details(_ends(), sup, (), ())
    assert [(h.side, h.label) for h in d.holes] == [("S", "H1"), ("S", "H2"), ("E", "H3")]


def test_zero_along_and_zero_across_are_allowed_but_a_zero_diameter_is_not():
    ok = build_end_details(_ends(), _supplied(holes=[_hole(along_mm=0, across_mm=0)]), (), ())
    assert len(ok.holes) == 1
    bad = build_end_details(_ends(), _supplied(holes=[_hole(diameter_mm=0)]), (), ())
    assert bad.holes == () and "DIAMETER_MM" in bad.rejected[0]


@pytest.mark.parametrize("field", ["along_mm", "across_mm", "diameter_mm", "face", "source", "confirmed_by", "confirmed_on"])
def test_a_hole_missing_any_required_field_is_rejected_with_the_reason(field):
    item = _hole()
    del item[field]
    d = build_end_details(_ends(), _supplied(holes=[item]), (), ())
    assert d.holes == () and len(d.rejected) == 1
    assert d.rejected[0].startswith("S HOLE 1: HOLE NOT ESTABLISHED: MISSING OR INVALID")
    assert not d.geometry_established
    assert any(r[1] == "REJECTED" for r in d.rows)


@pytest.mark.parametrize("junk", [True, False, "40", None, float("nan"), float("inf"), -1, [40], {"v": 1}])
def test_a_hole_with_a_non_number_or_negative_along_is_rejected(junk):
    d = build_end_details(_ends(), _supplied(holes=[_hole(along_mm=junk)]), (), ())
    assert d.holes == () and "ALONG_MM" in d.rejected[0]


@pytest.mark.parametrize("field", ["face", "source", "confirmed_by", "confirmed_on"])
@pytest.mark.parametrize("junk", ["", "   ", None, 5, True])
def test_blank_or_non_text_hole_fields_are_rejected(field, junk):
    d = build_end_details(_ends(), _supplied(holes=[_hole(**{field: junk})]), (), ())
    assert d.holes == () and len(d.rejected) == 1
    assert field.upper() in d.rejected[0] or "NAMED CONFIRMATION" in d.rejected[0]


def test_a_hole_beyond_the_member_length_is_rejected_only_when_the_length_is_known():
    far = _supplied(holes=[_hole(along_mm=6000)])
    assert build_end_details(_ends(), far, (), (), length_mm=5901).holes == ()
    assert "BEYOND THE MEMBER LENGTH" in build_end_details(_ends(), far, (), (), length_mm=5901).rejected[0]
    assert len(build_end_details(_ends(), far, (), (), length_mm=None).holes) == 1


@pytest.mark.parametrize("field", ["kind", "size_mm", "location", "source", "confirmed_by", "confirmed_on"])
def test_a_weld_missing_any_required_field_is_rejected(field):
    item = _weld()
    del item[field]
    d = build_end_details(_ends(), _supplied(welds=[item], detail="32/S401"), (), ())
    assert d.welds == () and d.rejected[0].startswith("S WELD 1: WELD NOT ESTABLISHED: MISSING OR INVALID")


@pytest.mark.parametrize("junk", [0, -3, True, "6", None, float("nan")])
def test_a_weld_with_a_bad_size_is_rejected(junk):
    d = build_end_details(_ends(), _supplied(welds=[_weld(size_mm=junk)]), (), ())
    assert d.welds == () and "SIZE_MM" in d.rejected[0]


def test_an_item_that_is_not_a_record_is_rejected():
    d = build_end_details(_ends(), _supplied(holes=["x"], welds=[7]), (), ())
    assert not d.geometry_established and len(d.rejected) == 2


# ------------------------------------------------------------------ the end and its own detail
@pytest.mark.parametrize("ends, why", [
    (_ends(start_type="UNKNOWN"), "END NOT IDENTIFIED"),
    (_ends(basis=None), "END NOT IDENTIFIED"),
    (_ends(start_ev="test"), "NO PRINTED DETAIL NUMBER NAMED FOR THIS END"),
    (_ends(start_ev="Detail 32 bubble 5"), "NO PRINTED DETAIL NUMBER NAMED FOR THIS END"),
])
def test_items_for_an_end_with_no_identification_or_no_printed_detail_are_not_used(ends, why):
    d = build_end_details(ends, _supplied(holes=[_hole()], welds=[_weld()]), BOLTS, ())
    assert not d.geometry_established
    assert d.rejected == (f"S HOLE 1: NOT USED, {why}", f"S WELD 1: NOT USED, {why}")


def test_items_naming_another_detail_than_the_ends_own_are_not_used():
    d = build_end_details(_ends(), _supplied(holes=[_hole()], detail="40/S402"), (), ())
    assert d.holes == ()
    assert d.rejected == ("S HOLE 1: NOT USED, THEY NAME DETAIL 40 BUT THIS END'S OWN DETAIL IS 32",)


@pytest.mark.parametrize("detail", [None, "", "  ", "E-18", "abc", 32, True])
def test_items_with_no_usable_detail_are_not_used(detail):
    d = build_end_details(_ends(), _supplied(holes=[_hole()], detail=detail), (), ())
    assert d.holes == () and "NO PRINTED DETAIL GIVEN" in d.rejected[0]


@pytest.mark.parametrize("detail", ["32", "32/S401", "Detail 32/S401", "detail 32 / S401", " 32 "])
def test_the_detail_may_be_written_in_the_usual_forms(detail):
    d = build_end_details(_ends(), _supplied(holes=[_hole()], detail=detail), (), ())
    assert len(d.holes) == 1, detail


def test_detail_key_reads_only_numbers():
    assert detail_key("Detail 32/S401") == "32" and detail_key("40") == "40"
    assert detail_key("E-18") is None and detail_key(None) is None and detail_key(40) is None


def test_items_on_one_end_never_reach_the_other():
    d = build_end_details(_ends(), _supplied(holes=[_hole()], side="end", detail="40"), (), ())
    assert [h.side for h in d.holes] == ["E"]


# ------------------------------------------------------------------ the module itself
def test_the_result_serialises_and_carries_only_established_items():
    d = build_end_details(_ends(), _supplied(holes=[_hole(), _hole(source="")]), (), ())
    out = json.loads(json.dumps(d.as_mapping()))
    assert out["geometry_established"] is True and len(out["holes"]) == 1 and len(out["rejected"]) == 1
    assert not math.isnan(out["holes"][0]["along_mm"])


def test_the_module_does_not_import_geometry_engines_or_observed_end_rules():
    tree = ast.parse(inspect.getsource(med))
    imported = {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | {
        a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    for banned in ("observed_end_rules", "cadquery", "connection_geometry_engine", "component_geometry_engine",
                   "hole_layout", "member_face_holes", "plate_outline"):
        assert not any(banned in name for name in imported), banned


def test_no_provenance_or_status_in_the_module_says_fact():
    source = inspect.getsource(med)
    assert '"FACT"' not in source and "'FACT'" not in source


# ------------------------------------------------------------------ run sheets
def _entry(instance, mark, section, length):
    return {"instance": instance, "mark": mark, "schedule_section": section, "sheet": "S102",
            "start_mm": {"x": 0, "y": 0}, "end_mm": {"x": length or 0, "y": 0}, "scaled_length_mm": length,
            "status": "SCALED_UNCONFIRMED" if length else "NOT_ESTABLISHED", "confidence": "HIGH",
            "tolerance_mm": 60, "source": "S102"}


REGISTER = {"entries": [_entry("B2-a", "B2", "200UB30", 5911)]}
CLASSIFICATION = {"ends": {"B2-a": _ends()}}


def _table(confirmed=True):
    entries = {}
    for end_type, mm in (("COLUMN_FLANGE", 10), ("TIMBER_FRAMING", 0)):
        item = {"deduction_mm": mm, "source": "Blair, 9 Nov 2026"}
        if confirmed:
            item.update(confirmed_by="Blair Ashton", confirmed_on="2026-11-20")
        entries[end_type] = item
    return ed.table_from_mapping({"entries": entries})


SUPPLIED = {"B2-a": {"start": {"detail": "32/S401", "holes": [_hole(), _hole(along_mm=100)]},
                     "end": {"detail": "40/S402", "welds": [_weld()]}}}


def _pages(sheets, tmp_path, name):
    pypdf = pytest.importorskip("pypdf")
    paths = render_run_sheets(sheets, tmp_path / name, package_id="PKG", project_id="PRJ", issue_date=DATE)
    return [" ".join((p.extract_text() or "").split()) for p in pypdf.PdfReader(str(paths[0])).pages]


def test_the_default_sheet_is_unchanged_one_page_and_no_table_g(tmp_path):
    sheets, _ = build_run_sheets(REGISTER, CLASSIFICATION, _table(), bolt_rows=BOLTS)
    assert sheets[0].end_details is None
    pages = _pages(sheets, tmp_path, "off")
    assert len(pages) == 1 and "TABLE G" not in pages[0] and "SHEET 1 OF 1" in pages[0]


def test_end_details_without_member_information_are_refused_not_silently_ignored():
    with pytest.raises(ValueError):
        build_run_sheets(REGISTER, CLASSIFICATION, _table(), end_details=SUPPLIED)


def test_member_information_with_nothing_supplied_puts_tables_f_and_g_on_sheet_two(tmp_path):
    sheets, _ = build_run_sheets(REGISTER, CLASSIFICATION, _table(), bolt_rows=BOLTS, weld_rows=WELDS,
                                 member_information=True)
    assert not sheets[0].end_details.geometry_established
    one, two = _pages(sheets, tmp_path, "on")
    assert "SHEET 1 OF 2" in one and "SHEET 2 OF 2" in one and "TABLES F AND G" in one
    assert "TABLE F" not in one and "TABLE G" not in one            # they are on sheet 2, not squeezed in
    assert "TABLE F" in two and "TABLE G" in two and "DERIVED_CUT" in two
    assert "HOLES AND WELDS NOT ESTABLISHED" in two and med.NOT_PLACED in two
    assert "H1" not in one and "W1" not in one                      # nothing established, nothing marked


def test_established_items_are_marked_on_the_elevation_and_listed_in_table_g(tmp_path):
    sheets, _ = build_run_sheets(REGISTER, CLASSIFICATION, _table(), bolt_rows=BOLTS, weld_rows=WELDS,
                                 member_information=True, end_details=SUPPLIED)
    assert len(sheets[0].end_details.holes) == 2 and len(sheets[0].end_details.welds) == 1
    one, two = _pages(sheets, tmp_path, "est")
    assert " H1 " in f" {one} " and " H2 " in f" {one} " and " W1 " in f" {one} "
    assert "ITS POSITION ACROSS IS LISTED, NOT DRAWN" in one
    assert "HOLE 22 DIA, WEB, 40 FROM THIS END ALONG, 35 ACROSS" in two
    assert "FILLET WELD 6 MM, WEB TO PLATE, BOTH SIDES" in two and "AUTHORITY NOT VERIFIED" in two


def test_a_hole_is_marked_at_its_position_along_the_member_measured_from_its_own_end(tmp_path):
    pypdf = pytest.importorskip("pypdf")
    sup = {"B2-a": {"start": {"detail": "32/S401", "holes": [_hole(along_mm=1000)]},
                    "end": {"detail": "40/S402", "holes": [_hole(along_mm=1000)]}}}
    sheets, _ = build_run_sheets(REGISTER, CLASSIFICATION, _table(), member_information=True, end_details=sup)
    paths = render_run_sheets(sheets, tmp_path / "pos", package_id="PKG", project_id="PRJ", issue_date=DATE)
    found = {}

    def visit(text, cm, tm, font_dict, font_size):
        if text.strip() in ("H1", "H2") and "label" not in found.get(text.strip(), {}):
            found[text.strip()] = {"x": tm[4] * (cm[0] if cm[0] else 1) + cm[4], "label": True}

    pypdf.PdfReader(str(paths[0])).pages[0].extract_text(visitor_text=visit)
    assert set(found) == {"H1", "H2"}
    # cut length 5901 at 1:50 is 118.02 mm long on the sheet; 1000 along is 20 mm from either end
    expected_gap_pt = (5901 / 50 - 2 * 1000 / 50) * 72 / 25.4
    assert abs((found["H2"]["x"] - found["H1"]["x"]) - expected_gap_pt) < 1.0, found


def test_nothing_is_marked_when_the_length_is_not_established_but_table_g_still_lists_them(tmp_path):
    sheets, _ = build_run_sheets(REGISTER, CLASSIFICATION, _table(confirmed=False), member_information=True,
                                 end_details=SUPPLIED)
    assert sheets[0].cut.length_mm is None and sheets[0].end_details.geometry_established
    one, two = _pages(sheets, tmp_path, "nolen")
    assert " H1 " not in f" {one} " and " W1 " not in f" {one} "
    assert "NOT MARKED BECAUSE THE LENGTH IS NOT ESTABLISHED" in one
    assert "HOLE 22 DIA" in two


def test_a_hole_beyond_the_cut_length_is_rejected_on_the_run_sheet_only_when_a_cut_length_exists():
    sup = {"B2-a": {"start": {"detail": "32", "holes": [_hole(along_mm=6000)]}}}
    known, _ = build_run_sheets(REGISTER, CLASSIFICATION, _table(), member_information=True, end_details=sup)
    assert known[0].cut.length_mm == 5901
    assert known[0].end_details.holes == () and "BEYOND THE MEMBER LENGTH 5901" in known[0].end_details.rejected[0]
    unknown, _ = build_run_sheets(REGISTER, CLASSIFICATION, _table(confirmed=False), member_information=True,
                                  end_details=sup)
    assert unknown[0].cut.length_mm is None and len(unknown[0].end_details.holes) == 1


def test_rejected_items_are_visible_on_sheet_two_and_not_marked(tmp_path):
    sup = {"B2-a": {"start": {"detail": "32", "holes": [_hole(confirmed_by="")]}}}
    sheets, _ = build_run_sheets(REGISTER, CLASSIFICATION, _table(), member_information=True, end_details=sup)
    one, two = _pages(sheets, tmp_path, "rej")
    assert "REJECTED" in two and "NAMED CONFIRMATION" in two and " H1 " not in f" {one} "


def test_the_blocking_statement_says_only_established_items_are_read(tmp_path):
    plain, _ = build_run_sheets(REGISTER, CLASSIFICATION, _table(), bolt_rows=BOLTS, member_information=True)
    with_items, _ = build_run_sheets(REGISTER, CLASSIFICATION, _table(), bolt_rows=BOLTS, member_information=True,
                                     end_details=SUPPLIED)
    get = lambda s: next(q.statement for q in s[0].model.qa if q.code == "RUN_BOLTS_WELDS")
    assert get(plain).startswith("Welds at the ends are not read for this run")
    assert get(with_items).startswith("Only the holes and welds listed as established in TABLE G")
    assert any(q.severity == "BLOCKING" for q in with_items[0].model.qa if q.code == "RUN_BOLTS_WELDS")


def test_an_end_deduction_is_untouched_by_end_details():
    base, _ = build_run_sheets(REGISTER, CLASSIFICATION, _table(), member_information=True)
    more, _ = build_run_sheets(REGISTER, CLASSIFICATION, _table(), member_information=True, end_details=SUPPLIED)
    assert base[0].cut == more[0].cut and base[0].mark_text == more[0].mark_text
    assert base[0].provenance_rows == more[0].provenance_rows


# ------------------------------------------------------------------ pipeline and manifest
def _pipeline_register():
    grid = {"x": {"A": 0, "B": 10000}, "y": {"1": 0, "2": 6000}}
    return {"grid_mm_from_A_and_1": grid, "entries": [
        {"instance": "B0-a", "mark": "B0", "schedule_section": "250UB31", "sheet": "S102",
         "start_mm": {"x": 0, "y": 1000}, "end_mm": {"x": 9000, "y": 1000}, "scaled_length_mm": 9000,
         "status": "SCALED_UNCONFIRMED", "confidence": "HIGH", "tolerance_mm": 60}]}


def _manifest(path):
    return json.loads((path / "run-sheets" / "member-run-sheets-manifest.json").read_text())["runs"][0]


def test_the_pipeline_adds_end_details_to_the_manifest_only_with_the_flag(tmp_path):
    from scripts.run_package_pipeline import run_pipeline
    sup = {"B0-a": {"start": {"detail": "32", "holes": [_hole()]}}}
    off, on = tmp_path / "off", tmp_path / "on"
    run_pipeline(_pipeline_register(), {"ends": {}}, off, project_id="PRJ", package_id="PKG", issue_date=DATE)
    run_pipeline(_pipeline_register(), {"ends": {}}, on, project_id="PRJ", package_id="PKG", issue_date=DATE,
                 member_information=True, end_details=sup)
    assert "end_details" not in _manifest(off)
    shown = _manifest(on)["end_details"]
    # the end is not identified, so nothing is established and the reason is recorded
    assert shown["geometry_established"] is False and shown["holes"] == []
    assert shown["rejected"] == ["S HOLE 1: NOT USED, END NOT IDENTIFIED"]


def test_the_pipeline_refuses_end_details_without_the_flag(tmp_path):
    from scripts.run_package_pipeline import run_pipeline
    with pytest.raises(SystemExit):
        run_pipeline(_pipeline_register(), {"ends": {}}, tmp_path, project_id="PRJ", package_id="PKG",
                     issue_date=DATE, end_details={"B0-a": {}})
