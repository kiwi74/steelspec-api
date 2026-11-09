"""Scorecard: parse real shop sheets, match runs credibly, never count a placeholder as information."""
from __future__ import annotations

import os

os.environ.setdefault("SUPABASE_URL", "https://practice.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "practice-placeholder-not-a-credential")

from app.cad_engine.shop_list_parser import parse_sheet_text, sheet_features  # noqa: E402
from app.cad_engine.shop_scorecard import (  # noqa: E402
    parse_section,
    render_markdown,
    score,
    sections_compatible,
)

REAL_008 = """ IF IN DOUBT ASK. A1
 SHOP MATERIAL LIST FOR 1 ASSEMBLY
 MARK DESCRIPTION GRADE LENGTH QTY WEIGHT
 MM KG
 008 250UC73 300+ 7200 1 524.8
 CL002 19-NELSON-STUD 300+ 80 19 3.4
 PL002 122X10PL 300+ 224 1 2.1
 PL003 122X10PL 300+ 224 1 2.1
 TOTAL 532.5
 NOTES
 1. PRESET ENDS 8mm ON END SHOWN
 250UC73 x 7200 LENGTH
 121 550 550 5979 WEB HLS
 1 REQ'D AS DRN MARKED 008
 ALL WELDS 6 mm CONT. F.W (SP E48XX)UNO
 STEEL GRADE 300
"""

REAL_ODD_LAYOUT = """ SHOP MATERIAL LIST FOR 1 ASSEMBLY
 MARK DESCRIPTION GRADE LENGTH QTY WEIGHT
 B 066X 200UB30
 MM
 300+
 KG
 3640 1 108.5
 PL028 100X10FL 300+ 134 1 1.1
 200UB30 x 3640 LENGTH 41 TOTAL 113.4
 1 REQ'D AS DRN MARKED 066X
"""

OUR_SHEET = """MEMBER B15 — 250UC73 DRAWING SS-MBR-B15-top
NOT FOR FABRICATION — ENGINEERING INFORMATION INCOMPLETE
 SECTION 250UC73 FACT
 GRADE NOT ESTABLISHED NOT_ESTABLISHED
 grade / quantity NOT_ESTABLISHED Grade, quantity and fabrication mark are not read for this run.
 bolts and welds NOT_ESTABLISHED Bolt groups, holes and welds at the ends are not read for this run.
 CUT LENGTH NOT ESTABLISHED — START CONNECTION NOT IDENTIFIED
 SECTION PROFILE NOT RESOLVED — NOT DRAWN
"""


def _sheet(text, page=1):
    return parse_sheet_text(text, page)


def _manifest(*runs):
    return {"runs": [
        {"instance": i, "mark": i, "section": sec, "grid_length_mm": ln, "cut_length_mm": cut,
         "start": {"type": "UNKNOWN"}, "end": {"type": "UNKNOWN"}} for i, sec, ln, cut in runs]}


def test_parse_real_sheet_rows_kinds_and_features():
    s = _sheet(REAL_008)
    kinds = {r.mark: r.kind for r in s.rows}
    assert kinds["008"] == "member" and kinds["PL002"] == "plate" and kinds["CL002"] == "fixing"
    member = [r for r in s.rows if r.kind == "member"][0]
    assert (member.description, member.length_mm, member.qty) == ("250UC73", 7200, 1)
    assert s.drawing_mark == "008" and s.required == 1
    f = s.features
    assert f["weld_note"] and f["hole_data"] and f["plate_rows"] and f["total_weight"]
    assert f["grade"]


def test_parse_falls_back_to_title_line_for_odd_layout_and_leaves_weight_empty():
    s = _sheet(REAL_ODD_LAYOUT)
    member = [r for r in s.rows if r.kind == "member"]
    assert len(member) == 1 and member[0].mark == "066X" and member[0].length_mm == 3640
    assert member[0].weight_kg == 0.0 and member[0].grade == ""


def test_our_placeholders_are_not_counted_as_information():
    f = sheet_features(OUR_SHEET)
    assert f["section_designation"]
    for k in ("grade", "cut_length_value", "weld_note", "bolt_list", "hole_data", "plate_rows",
              "total_weight", "section_view", "quantity_and_mark"):
        assert not f[k], k


def test_parse_section_forms():
    assert parse_section("200UB30").mass == 30 and parse_section("250 UC 73").family == "UC"
    p = parse_section("230X75PFC")
    assert p.depths == (230,) and p.flange == 75
    assert parse_section("230/250PFC").depths == (230, 250)
    h = parse_section("250x250x8 SHS")
    assert (h.size, h.thickness) == (250, 8.0)
    assert parse_section("75X5.0SHS").thickness == 5.0
    assert parse_section("(stair stringer)") is None and parse_section(None) is None


def test_compatibility_rules():
    assert sections_compatible(parse_section("200PFC"), parse_section("200X75PFC")) == (True, "flange width added by the detailer")
    assert sections_compatible(parse_section("200UB30"), parse_section("200UB25"))[0] is False
    ok, note = sections_compatible(parse_section("250x250x8 SHS"), parse_section("250X9.0SHS"))
    assert ok and note.startswith("thickness differs")
    assert sections_compatible(parse_section("200PFC"), parse_section("89X6.0SHS"))[0] is False


def _row(mark, desc, length, qty=1):
    return f" {mark} {desc} 300+ {length} {qty} 10.0\n"


def _shop(*rows):
    out = []
    for i, (mark, desc, length) in enumerate(rows, 1):
        out.append(_sheet(" SHOP MATERIAL LIST FOR 1 ASSEMBLY\n" + _row(mark, desc, length)
                          + f" 1 REQ'D AS DRN MARKED {mark}\n", i))
    return out


def test_single_match_reports_difference_and_credibility_limit():
    r = score(_manifest(("B5", "250UB31", 5865, None), ("B2", "200UB30", 5911, None)),
              _shop(("049", "250UB31", 5751), ("033X", "200UB30", 3648)))
    assert [m["shop_mark"] for m in r["matches"]] == ["049"]
    assert r["matches"][0]["delta_mm"] == 114
    assert "033X" in r["runs_unmatched"][0]["why"] and "not credible" in r["runs_unmatched"][0]["why"]
    assert r["summary"]["runs_matched"] == 1 and r["summary"]["shop_marks_matched"] == 1


def test_split_run_matches_two_pieces_of_the_same_section_only():
    r = score(_manifest(("B8", "230PFC", 11987, None)),
              _shop(("034", "230X75PFC", 5934), ("040", "230X75PFC", 6035)))
    assert r["matches"][0]["kind"] == "split" and r["matches"][0]["shop_mark"] == "034+040"
    mixed = score(_manifest(("B8", "230/250PFC", 11987, None)),
                  _shop(("023", "230X75PFC", 3760), ("054X", "250X90PFC", 8178)))
    assert mixed["matches"] == []


def test_one_shop_piece_is_not_matched_twice_and_cut_length_is_compared():
    r = score(_manifest(("A", "250UC73", 7655, 7200), ("B", "250UC73", 7655, None)),
              _shop(("008", "250UC73", 7200)))
    assert r["summary"]["runs_matched"] == 1
    assert r["summary"]["cut_lengths_produced"] == 1 and r["summary"]["cut_lengths_equal_to_shop"] == 1


def test_features_and_markdown_say_what_we_do_not_produce():
    shop = [_sheet(REAL_008)]
    r = score(_manifest(("B15", "250UC73", 7655, None)), shop, {"SS-MBR-B15.pdf": OUR_SHEET})
    assert r["features"]["real_sheets_with"]["weld_note"] == 1
    assert r["features"]["our_sheets_with"]["weld_note"] == 0
    assert r["summary"]["shop_plate_rows"] == 2 and r["summary"]["plate_rows_we_produce"] == 0
    md = render_markdown(r, title="T")
    assert "Cut lengths SteelSpec produced | 0 of 1" in md and "weld note | 1 of 1 | 0 of 1" in md


def test_runs_without_a_length_or_a_readable_section_are_listed_not_forced():
    r = score(_manifest(("B7-C", "200PFC", None, None), ("B14", "(stair stringer)", 3000, None)),
              _shop(("006X", "200X75PFC", 7821)))
    whys = {u["run"]: u["why"] for u in r["runs_unmatched"]}
    assert "no length" in whys["B7-C"] and "not readable" in whys["B14"]
    assert r["matches"] == []


def test_angle_section_and_other_detailer_numbering():
    a = parse_section("100X10EA")
    assert (a.family, a.size, a.thickness) == ("EA", 100, 10.0)
    assert sections_compatible(parse_section("100 x 10 EA"), a) == (True, "")
    s = _sheet(" SHOP MATERIAL LIST FOR 1 ASSEMBLY\n 155 M001 310UC137 300 5500 1 10.09 744.3\n"
               " C019 D12-STARTER 300+ 1000 14 0.53 12.4\n C060 100X10EA 300 250 1 0.10 3.6\n"
               " P004 146X10PL 300 276 1 0.09 3.1\n 1 REQ'D AS DRN MARKED 155\n")
    kinds = {r.mark: r.kind for r in s.rows}
    assert kinds == {"M001": "member", "C019": "fixing", "C060": "cleat", "P004": "plate"}
    c = _sheet(" SHOP MATERIAL LIST FOR 1 ASSEMBLY\n CRV002 200X75PFC\n 300+ 677 1 15.8\n 1 REQ'D AS DRN MARKED CRV002\n")
    assert [r.kind for r in c.rows] == ["member"]
