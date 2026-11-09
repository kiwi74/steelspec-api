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


def test_end_types_match_the_ten_rows_on_the_review_pdf():
    assert len(ed.END_TYPES) == 10 and "OTHER" in ed.END_TYPES
