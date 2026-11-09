"""End-connection deductions (R12, Blair 9 Nov 2026): empty table gives nothing; filled table gives bracketed, unconfirmed lengths."""
import json

import pytest

from app.cad_engine import end_connection_deductions as ed

SRC = "Blair, review checklist, 9 Nov 2026"


def _table(**deductions):
    return ed.table_from_mapping({"entries": {
        t: {"deduction_mm": d, "source": SRC} for t, d in deductions.items()}})


def test_empty_table_establishes_nothing():
    r = ed.cut_length(grid_length_mm=5911, grid_length_status="SCALED_UNCONFIRMED",
                      start_type="COLUMN_FLANGE", end_type="COLUMN_FLANGE", table=ed.empty_table())
    assert r.length_mm is None and r.status == "NOT_ESTABLISHED"
    assert "NO DEDUCTION YET FOR COLUMN_FLANGE" in r.reason


def test_filled_table_gives_unconfirmed_length_with_arithmetic():
    t = _table(COLUMN_FLANGE=10, TIMBER_FRAMING=0)
    r = ed.cut_length(grid_length_mm=5911, grid_length_status="SCALED_UNCONFIRMED",
                      start_type="COLUMN_FLANGE", end_type="TIMBER_FRAMING", table=t)
    assert r.length_mm == 5901 and r.status == "SCALED_UNCONFIRMED"
    assert r.arithmetic == "5911 - 10 (COLUMN_FLANGE) - 0 (TIMBER_FRAMING)"
    assert r.sources == (SRC,)


def test_result_is_never_fact_even_from_a_fact_grid_length():
    t = _table(COLUMN_FLANGE=5)
    r = ed.cut_length(grid_length_mm=4000, grid_length_status="FACT",
                      start_type="COLUMN_FLANGE", end_type="COLUMN_FLANGE", table=t)
    assert r.length_mm == 3990 and r.status != "FACT"


def test_unknown_or_missing_end_type_is_never_deducted():
    t = _table(COLUMN_FLANGE=10)
    for bad in (ed.UNKNOWN_END, "", "WALL", None):
        r = ed.cut_length(grid_length_mm=5000, grid_length_status="SCALED_UNCONFIRMED",
                          start_type="COLUMN_FLANGE", end_type=bad, table=t)
        assert r.length_mm is None and "NOT IDENTIFIED" in r.reason


def test_one_end_waiting_blocks_the_whole_length():
    t = _table(COLUMN_FLANGE=10)
    r = ed.cut_length(grid_length_mm=5000, grid_length_status="SCALED_UNCONFIRMED",
                      start_type="COLUMN_FLANGE", end_type="BLOCK_WALL", table=t)
    assert r.length_mm is None and "BLOCK_WALL" in r.reason and "COLUMN_FLANGE" not in r.reason


def test_unusable_grid_lengths_are_refused():
    t = _table(COLUMN_FLANGE=10)
    for length, status in ((None, "SCALED_UNCONFIRMED"), (0, "SCALED_UNCONFIRMED"), (-5, "FACT"),
                           (float("nan"), "FACT"), (5000, "NOT_ESTABLISHED"), (5000, "CONFLICTED"), (5000, "")):
        r = ed.cut_length(grid_length_mm=length, grid_length_status=status,
                          start_type="COLUMN_FLANGE", end_type="COLUMN_FLANGE", table=t)
        assert r.length_mm is None and r.status == "NOT_ESTABLISHED"


def test_deductions_that_eat_the_member_are_a_conflict_not_a_length():
    t = _table(COLUMN_FLANGE=60)
    r = ed.cut_length(grid_length_mm=120, grid_length_status="SCALED_UNCONFIRMED",
                      start_type="COLUMN_FLANGE", end_type="COLUMN_FLANGE", table=t)
    assert r.length_mm is None and r.status == "CONFLICTED"


def test_table_input_is_validated():
    bad = [{"entries": {"WALL": {"deduction_mm": 1, "source": SRC}}},
           {"entries": {"CONCRETE": {"deduction_mm": -1, "source": SRC}}},
           {"entries": {"CONCRETE": {"deduction_mm": "ten", "source": SRC}}},
           {"entries": {"CONCRETE": {"deduction_mm": True, "source": SRC}}},
           {"entries": {"CONCRETE": {"deduction_mm": 5, "source": ""}}},
           {"nothing": 1}]
    for raw in bad:
        with pytest.raises(ed.DeductionError):
            ed.table_from_mapping(raw)


def test_null_deduction_means_not_answered_yet():
    t = ed.table_from_mapping(ed.template_mapping())
    assert t.entries == {} and set(t.missing()) == set(ed.END_TYPES)


def test_template_round_trips_through_a_file(tmp_path):
    raw = ed.template_mapping()
    raw["entries"]["CONCRETE"].update(deduction_mm=12, source=SRC)
    p = tmp_path / "table.json"
    p.write_text(json.dumps(raw))
    t = ed.load_table(p)
    assert t.get("CONCRETE").deduction_mm == 12 and len(t.entries) == 1


def test_schedule_rows_pass_other_keys_through_and_keep_the_grid_length_visible():
    t = _table(COLUMN_FLANGE=10)
    rows = ed.schedule_rows([
        {"mark": "B2", "run": "a", "confidence": "HIGH", "remarks": "between 3 and 4",
         "grid_length_mm": 5911, "grid_length_status": "SCALED_UNCONFIRMED",
         "start_type": "COLUMN_FLANGE", "end_type": "COLUMN_FLANGE"},
        {"mark": "B5", "grid_length_mm": 5000, "grid_length_status": "SCALED_UNCONFIRMED"},
    ], t)
    assert rows[0]["length_mm"] == 5891 and rows[0]["length_status"] == "SCALED_UNCONFIRMED"
    assert "5911 - 10" in rows[0]["remarks"] and "between 3 and 4" in rows[0]["remarks"]
    assert rows[0]["mark"] == "B2" and "grid_length_mm" not in rows[0]
    assert rows[1]["length_mm"] is None and "NOT IDENTIFIED" in rows[1]["remarks"]


def test_end_types_are_the_ten_review_pdf_rows_plus_end_plate_to_shs():
    assert len(ed.END_TYPES) == 11 and "OTHER" in ed.END_TYPES


def test_classification_uses_only_printed_detail_and_plan_feature_bases():
    raw = {"ends": {
        "B2-a": {"start": {"type": "TIMBER_FRAMING", "basis": "PRINTED_DETAIL", "evidence": "35/S401"},
                 "end": {"type": "STEEL_BEAM_WEB_CLEAT", "basis": "PRINTED_DETAIL", "evidence": "32/S401"}},
        "B2-b": {"start": {"type": "TIMBER_FRAMING", "basis": "INFERRED"},
                 "end": {"type": "STEEL_BEAM_WEB_CLEAT", "basis": "INFERRED"}},
        "X": {"start": {"type": "WALL", "basis": "PRINTED_DETAIL"}, "end": {}},
        "Y": {"start": {"type": "BLOCK_WALL", "basis": "PLAN_FEATURE"}}}}
    got = ed.end_types_from_mapping(raw)
    assert got["B2-a"] == ("TIMBER_FRAMING", "STEEL_BEAM_WEB_CLEAT")
    assert got["B2-b"] == (ed.UNKNOWN_END, ed.UNKNOWN_END)
    assert got["X"] == (ed.UNKNOWN_END, ed.UNKNOWN_END)
    assert got["Y"] == ("BLOCK_WALL", ed.UNKNOWN_END)
    with pytest.raises(ed.DeductionError):
        ed.end_types_from_mapping({})


def test_register_members_flow_through_the_table_and_stay_unconfirmed():
    register = {"entries": [
        {"instance": "B2-a", "mark": "B2", "schedule_section": "200UB30", "confidence": "HIGH",
         "scaled_length_mm": 5911, "status": "SCALED_UNCONFIRMED"},
        {"instance": "B14", "mark": "B14", "scaled_length_mm": None, "status": "NOT_ESTABLISHED"},
        {"instance": "Z", "mark": "Z", "scaled_length_mm": 100, "status": "SCALED_UNCONFIRMED"}]}
    end_types = {"B2-a": ("TIMBER_FRAMING", "STEEL_BEAM_WEB_CLEAT"), "B14": (ed.UNKNOWN_END, ed.UNKNOWN_END)}
    members = ed.members_from_register(register, end_types)
    assert [m["run"] for m in members] == ["B2-a", "B14"]       # Z has no classification
    empty = ed.schedule_rows(members, ed.empty_table())
    assert all(r["length_mm"] is None for r in empty)
    t = _table(TIMBER_FRAMING=0, STEEL_BEAM_WEB_CLEAT=10)
    rows = ed.schedule_rows(members, t)
    assert rows[0]["length_mm"] == 5901 and rows[0]["length_status"] == "SCALED_UNCONFIRMED"
    assert rows[1]["length_mm"] is None
