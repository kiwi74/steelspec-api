"""Bolt list: bolts by size and grade, and the bolt group at member ends that name a printed detail."""
from __future__ import annotations

import datetime

from pypdf import PdfReader

from app.cad_engine.bolt_list import bolts_at_ends, detail_number, render_bolt_list, summarise_bolts

ROWS = [
    {"connection_id": "SS-CX-0021", "detail": "32/S102", "type": "bolted", "parts": "—", "size": "M20", "grade": "8.8/S", "qty_per_detail": 2,
     "hole": "22 (ASSUMED R1)", "remarks": ""},
    {"connection_id": "SS-CX-0020", "detail": "38/S101", "type": "bolted", "parts": "—", "size": "M20", "grade": "8.8/S", "qty_per_detail": 4,
     "hole": "22 (ASSUMED R1)", "remarks": ""},
    {"connection_id": "SS-CX-0017", "detail": "35/S102", "type": "bolted", "parts": "—", "size": "M12", "grade": "8.8/S (ASSUMED R4)", "qty_per_detail": None,
     "hole": "14 (ASSUMED R1)", "remarks": ""},
]


def _end(type_, basis, evidence):
    return {"type": type_, "basis": basis, "evidence": evidence}


def test_detail_number_reads_only_a_leading_detail_reference():
    assert detail_number("Detail 32/S401 bubble points at this end: ...") == "32"
    assert detail_number("Detail 38/S101: same end plate") == "38"
    assert detail_number("Same mark as B2-a; Detail 35/S401 is printed elsewhere") is None
    assert detail_number("") is None


def test_a_bolt_group_goes_only_to_an_end_with_a_used_type_and_a_printed_detail():
    ends = {"start": _end("TIMBER_FRAMING", "PRINTED_DETAIL", "Detail 35/S401 bubble points at this end: strap"),
            "end": _end("UNKNOWN", None, "Detail 32/S401 is mentioned here but this end is not identified")}
    got = bolts_at_ends(ends, ROWS)
    assert [(g["side"], g["detail"]) for g in got] == [("START", "35/S102")]
    assert got[0]["group"] == "M12 8.8/S (ASSUMED R4); QTY NOT ESTABLISHED"


def test_an_inferred_end_gets_no_bolts():
    ends = {"start": _end("STEEL_BEAM_WEB_CLEAT", None, "Detail 32/S401 bubble"), "end": {}}
    assert bolts_at_ends(ends, ROWS) == []


def test_the_summary_groups_by_size_grade_and_hole_and_gives_no_total():
    rows = summarise_bolts(ROWS)
    m20 = next(r for r in rows if r["size"] == "M20")
    assert m20["connections"] == 2 and m20["with_printed_qty"] == 2 and "32/S102: 2" in m20["per_detail"]
    assert all("total" not in str(r).lower() for r in rows)
    m12 = next(r for r in rows if r["size"] == "M12")
    assert m12["per_detail"] == "NONE PRINTED"


def test_the_sheet_renders_with_the_banner_and_no_job_total(tmp_path):
    ends = bolts_at_ends({"start": _end("END_PLATE_TO_SHS_FACE", "PRINTED_DETAIL", "Detail 38/S101 bubble"), "end": {}}, ROWS)
    ends = [dict(e, run="B15-top") for e in ends]
    out = render_bolt_list(tmp_path / "b.pdf", bolt_rows=ROWS, end_rows=ends, ends_without_detail=33, package_id="PKG",
                           project_id="PRJ", issue_date=datetime.date(2026, 11, 10))
    text = PdfReader(str(out)).pages[0].extract_text()
    assert "NOT FOR FABRICATION" in text and "NO JOB TOTAL IS GIVEN" in text and "33 MEMBER ENDS" in text
    assert "B15-top START" in text and "4-M20 8.8/S" in text


def test_the_pipeline_adds_the_bolt_list_and_member_table_e(tmp_path):
    from scripts.run_package_pipeline import run_pipeline
    from tests.test_run_package_pipeline import CLASSIFICATION, DATE, REGISTER
    import copy
    classification = {"ends": {"B5-a": {"start": _end("STEEL_BEAM_WEB_CLEAT", "PRINTED_DETAIL", "Detail 32/S401 bubble points at this end"),
                                        "end": {}}}}
    conn = {"bolt_rows": ROWS, "weld_rows": [], "plate_rows": []}
    report = run_pipeline(copy.deepcopy(REGISTER), classification, tmp_path / "out", project_id="PRJ", package_id="PKG",
                          issue_date=DATE, connection_rows=conn)
    assert report["bolt_list"]["member_ends_with_bolts"] == 1
    text = "\n".join(p.extract_text() for p in PdfReader(str(tmp_path / "out" / "package.pdf")).pages)
    assert "SS-BLT-001" in text and "TABLE E" in text
