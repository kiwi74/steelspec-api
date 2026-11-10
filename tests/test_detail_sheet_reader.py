"""Detail-sheet reader: titles from OCR words, generous windows, and unconfirmed rows from a reading."""
from __future__ import annotations

from app.drawing_reading.detail_sheet_reader import (
    READ_STATUS,
    coverage,
    find_titles,
    reading_to_rows,
    windows_for_titles,
)


def _w(text, left, top, width=116, height=30, conf=93):
    return {"text": text, "left": str(left), "top": str(top), "width": str(width), "height": str(height), "conf": str(conf)}


WORDS = [_w("DETAIL", 500, 880), _w("DETAIL", 1900, 876), _w("DETAIL", 3500, 751),          # row 1 (one title set higher)
         _w("DETAIL", 400, 2420), _w("DETAIL", 1300, 2422), _w("SECTION", 2700, 2421, 130),  # row 2
         _w("DETAILS", 4500, 2984, 137, 31), _w("detail", 900, 1500, 40, 11), _w("DETAIL", 100, 100, conf=20),
         _w("M20", 800, 500), {"text": "DETAIL", "left": "x"}]


def test_titles_are_the_title_sized_words_only():
    titles = find_titles(WORDS)
    assert [(t.word, t.left) for t in titles] == [("DETAIL", 3500.0), ("DETAIL", 1900.0), ("DETAIL", 500.0),
                                                 ("DETAIL", 400.0), ("SECTION", 2700.0), ("DETAIL", 1300.0)]
    assert find_titles([]) == [] and find_titles([_w("NOTES", 1, 1)]) == []


def test_windows_group_rows_overlap_neighbours_and_contain_their_title():
    windows = windows_for_titles(find_titles(WORDS), 4967, 3508)
    assert sorted({w.row for w in windows}) == [0, 1] and sum(1 for w in windows if w.row == 0) == 3
    for w in windows:
        x0, y0, x1, y1 = w.box
        assert x0 <= w.title.left and w.title.left + w.title.width <= x1 and y0 <= w.title.top <= y1
        assert 0 <= x0 < x1 <= 4967 and 0 <= y0 < y1 <= 3508
    row2 = sorted((w for w in windows if w.row == 1), key=lambda w: w.title.left)
    assert row2[0].box[2] > row2[1].box[0]                 # neighbours overlap on purpose
    assert all(w.box[1] > 880 + 30 for w in row2)          # and start below the titles of the row above
    assert all(w.box[1] == 0 for w in windows if w.row == 0)
    assert windows_for_titles([], 100, 100) == []


def test_coverage_reports_found_clipped_and_missing_details():
    windows = windows_for_titles(find_titles(WORDS), 4967, 3508)
    result = coverage(windows, {"A": [300, 300, 900, 960], "B": [3300, 10, 4967, 3400], "Z": [4000, 3000, 4100, 3100]})
    assert result["details"]["A"] == {"found": True, "covered": 1.0, "window": result["details"]["A"]["window"]}
    assert result["not_found"] == ["Z"] and "B" in result["clipped"] and result["titles_found"] == 2


READING = {"38": {"reference": "S101", "items": [
    {"kind": "plate", "dims_mm": [250, 240, 10], "text": "250x240x10PL. END PLATE"},
    {"kind": "plate", "dims_mm": [250, 10], "text": "250x10 PL"},
    {"kind": "fastener", "size": "m20", "qty": 4, "grade": "8.8/S", "text": "4 - M20 8.8/S BOLTS"},
    {"kind": "fastener", "size": "M12", "qty": None, "grade": None},
    {"kind": "weld", "size_mm": 6, "type": "fillet all round"}, {"kind": "weld", "size_mm": None, "type": "fillet"},
    {"kind": "section", "designation": "250UC73"}, {"kind": "timber", "text": "90x45"},
    {"kind": "plate", "dims_mm": []}, {"kind": "fastener", "size": ""}, "junk"]},
    "5": [{"kind": "plate", "dims_mm": [10]}]}


def test_reading_becomes_unconfirmed_rows_and_nothing_is_assumed():
    rows = reading_to_rows(READING, sheet="S401", reader="test-reader", read_on="2026-11-11")
    plates, bolts, welds = rows["plate_rows"], rows["bolt_rows"], rows["weld_rows"]
    assert [p["part_id"] for p in plates] == ["SS-RD-S401-D5-P1", "SS-RD-S401-D38-P1", "SS-RD-S401-D38-P2"]
    full = plates[1]
    assert (full["thickness"], full["width"], full["length"], full["detail"]) == ("10", "240", "250", "38/S101")
    assert full["mass_kg"] == "4.71" and plates[2]["mass_kg"] is None      # 250 x 240 x 10 steel, derived
    two = plates[2]
    assert (two["thickness"], two["width"], two["length"]) == ("10", "250", "NOT ESTABLISHED")
    assert two["printed_dims"] == [250.0, 10.0] and "SMALLER IS THE THICKNESS" in two["dims_basis"]
    assert (plates[0]["thickness"], plates[0]["width"]) == ("10", "NOT ESTABLISHED")
    many = reading_to_rows({"1": [{"kind": "plate", "dims_mm": [10, 35, 75, 35]}]}, sheet="S", reader="r", read_on="d")
    assert many["plate_rows"][0]["thickness"] == "NOT ESTABLISHED" and len(many["plate_rows"][0]["printed_dims"]) == 4
    assert plates[0]["detail"] == "5/S401"
    assert bolts[0]["size"] == "M20" and bolts[0]["qty_per_detail"] == 4 and bolts[0]["grade_status"] == "FACT"
    assert bolts[1]["grade"] == "NOT ESTABLISHED" and bolts[1]["qty_per_detail"] is None and len(bolts) == 2
    assert all(b["hole"] == "NOT ESTABLISHED" for b in bolts)          # no hole size is assumed here
    assert [w["size"] for w in welds] == ["6", "NOT ESTABLISHED"]
    assert rows["section_rows"][0]["designation"] == "250UC73"
    for row in (*plates, *bolts, *welds):
        assert row["read_status"] == READ_STATUS and row["read_by"] == "test-reader" and "CONFIRM" in row["remarks"]


def test_an_unusually_wide_gap_gets_a_window_with_no_title_to_mark():
    words = [_w("DETAIL", x, 900) for x in (300, 1000, 1700, 3900)] + [_w("DETAIL", x, 2400) for x in (300, 1000, 1700)]
    windows = windows_for_titles(find_titles(words), 4967, 3508)
    ghosts = [w for w in windows if w.synthetic]
    assert len(ghosts) == 1 and ghosts[0].row == 0
    x0, _, x1, _ = ghosts[0].box
    assert x0 < (1700 + 3900) / 2 + 128 < x1 and len([w for w in windows if not w.synthetic]) == 7


def test_holes_are_assumed_only_for_bolts_and_only_with_a_practice_profile():
    from app.cad_engine.detailer_practice import R1_R2_R3_R4_R9_PROFILE
    from app.drawing_reading.detail_sheet_reader import assume_holes
    reading = {"1": [{"kind": "fastener", "size": "M20", "qty": 2, "grade": "8.8/S", "text": "2 - M20 8.8/S BOLTS"},
                     {"kind": "fastener", "size": "M12", "qty": 2, "text": "2-M12 COACH SCREWS"},
                     {"kind": "fastener", "size": "M16", "qty": 4, "text": "4 - M16 CHEMSETS"}]}
    rows = reading_to_rows(reading, sheet="S", reader="r", read_on="d")
    assert assume_holes(rows, None) == 0 and all(b["hole"] == "NOT ESTABLISHED" for b in rows["bolt_rows"])
    assert assume_holes(rows, R1_R2_R3_R4_R9_PROFILE) == 1
    assert rows["bolt_rows"][0]["hole"] == "22 (ASSUMED R1)" and rows["bolt_rows"][0]["hole_status"] == "ASSUMED_STANDARD_PRACTICE"
    assert rows["bolt_rows"][1]["hole"] == rows["bolt_rows"][2]["hole"] == "NOT ESTABLISHED"
