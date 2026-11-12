"""Fitting / assembly sheets: only for member ends on a used basis that name a printed detail; nothing invented."""
from __future__ import annotations

import datetime
import os

os.environ.setdefault("SUPABASE_URL", "https://practice.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "practice-placeholder-not-a-credential")

from pypdf import PdfReader  # noqa: E402

from app.cad_engine.shop_assembly_sheet import (  # noqa: E402
    _bolt_diameter,
    assemblies_from_manifest,
    render_assembly_sheet,
)

DATE = datetime.date(2026, 11, 10)
PROFILE = {"shape": "I", "family": "UC", "depth": 253.8, "width": 254.0, "flange_thickness": 14.2, "web_thickness": 8.6}


def _run(instance, section, start=None, end=None, drawn=True):
    unknown = {"type": "UNKNOWN", "basis": None, "evidence": "no detail identified"}
    return {"instance": instance, "section": section, "start": start or unknown, "end": end or unknown,
            "end_view": {"drawn": True, "read_as": "250UC72.9", "profile": PROFILE} if drawn else {"drawn": False}}


def _end(detail_text, basis="PRINTED_DETAIL", kind="END_PLATE_TO_SHS_FACE"):
    return {"type": kind, "basis": basis, "evidence": f"Detail {detail_text} bubble: test"}


ROWS = {
    "bolt_rows": [{"connection_id": "SS-CX-9", "detail": "38/S101", "size": "M20", "grade": "8.8/S", "qty_per_detail": 4,
                   "hole": "22 (ASSUMED R1)"}, {"connection_id": "SS-CX-8", "detail": "39/S101", "size": "M16", "grade": "8.8/S"}],
    "plate_rows": [{"part_id": "SS-PT-12", "type": "end plate", "detail": "38/S101", "thickness": "10", "width": "250",
                    "length": "NOT ESTABLISHED", "grade": "NOT ESTABLISHED"}],
    "weld_rows": [],
}


def test_one_assembly_per_detail_and_section_with_every_member_end_listed():
    runs = [_run("B15-top", "250UC73", end=_end("38/S401")), _run("B15-bottom", "250UC73", end=_end("38/S101"))]
    (asm,) = assemblies_from_manifest(runs, ROWS)
    assert asm["number"] == "38" and asm["drawing_number"] == "SS-ASM-D38"
    assert [m["run"] for m in asm["members"]] == ["B15-top", "B15-bottom"]
    assert [b["connection_id"] for b in asm["bolts"]] == ["SS-CX-9"]      # 39/S101 is a different detail
    assert [p["part_id"] for p in asm["plates"]] == ["SS-PT-12"] and asm["welds"] == []


def test_inferred_unknown_or_detail_less_ends_get_no_sheet():
    runs = [_run("A", "250UC73", end=_end("38/S101", basis="INFERRED") | {"basis": None}),
            _run("B", "250UC73", end={"type": "UNKNOWN", "basis": None, "evidence": "Detail 38/S101"}),
            _run("C", "250UC73", end={"type": "END_PLATE_TO_SHS_FACE", "basis": "PRINTED_DETAIL",
                                      "evidence": "Beam lands on the SHS; detail 38 nearby"}),
            _run("D", "250UC73", end=_end("77/S101"))]               # printed detail with no connection rows
    assert assemblies_from_manifest(runs, ROWS) == []


def test_no_connection_rows_means_no_assemblies():
    assert assemblies_from_manifest([_run("A", "250UC73", end=_end("38/S101"))], None) == []
    assert assemblies_from_manifest([_run("A", "250UC73", end=_end("38/S101"))], {"bolt_rows": []}) == []


def test_same_detail_on_two_sections_gets_two_drawing_numbers():
    runs = [_run("A", "250UC73", end=_end("38/S101")), _run("B", "200UB30", end=_end("38/S101"))]
    numbers = [a["drawing_number"] for a in assemblies_from_manifest(runs, ROWS)]
    assert sorted(numbers) == ["SS-ASM-D38", "SS-ASM-D38-2"]


def test_sheet_renders_with_unestablished_plate_length_and_says_so(tmp_path):
    (asm,) = assemblies_from_manifest([_run("B15-top", "250UC73", end=_end("38/S101"))], ROWS)
    path = render_assembly_sheet(asm, tmp_path / "a.pdf", package_id="PKG", project_id="J", issue_date=DATE,
                                 general_notes=[("SHOP NOTE", "SS-STD-001")])
    text = " ".join(page.extract_text() for page in PdfReader(str(path)).pages)
    for expected in ("NOT FOR FABRICATION", "LENGTH NOT ESTABLISHED", "NO WELD RECORD FOR THIS DETAIL",
                     "SS-ASM-D38", "IS ENGINEER APPROVAL", "SHOP NOTE", "BOLT LENGTH"):
        assert expected in text, expected


def test_sheet_renders_without_a_profile_or_plates(tmp_path):
    asm = assemblies_from_manifest([_run("B", "250UC73", end=_end("38/S101"), drawn=False)],
                                   {"bolt_rows": ROWS["bolt_rows"]})[0]
    path = render_assembly_sheet(asm, tmp_path / "b.pdf", package_id="P", project_id="J", issue_date=DATE)
    text = PdfReader(str(path)).pages[0].extract_text()
    assert "NOT RESOLVED" in text and "NONE RECORDED" in text


def test_a_detail_label_mismatch_between_reading_and_record_is_flagged(tmp_path):
    rows = {"bolt_rows": [dict(ROWS["bolt_rows"][0], detail="38/S102")]}
    (asm,) = assemblies_from_manifest([_run("A", "250UC73", end=_end("38/S401"))], rows)
    text = PdfReader(str(render_assembly_sheet(asm, tmp_path / "c.pdf", package_id="P", project_id="J",
                                               issue_date=DATE))).pages[0].extract_text()
    assert "DIFFERENT SHEET REFERENCE" in text


def test_an_unusually_large_bolt_is_flagged_but_not_changed(tmp_path):
    assert _bolt_diameter("M45") == 45.0 and _bolt_diameter("NOT ESTABLISHED") is None
    rows = {"bolt_rows": [dict(ROWS["bolt_rows"][0], size="M45")]}
    (asm,) = assemblies_from_manifest([_run("A", "250UC73", end=_end("38/S101"))], rows)
    text = PdfReader(str(render_assembly_sheet(asm, tmp_path / "d.pdf", package_id="P", project_id="J",
                                               issue_date=DATE))).pages[0].extract_text()
    assert "UNUSUALLY LARGE" in text and "M45" in text


def test_shared_title_block_and_tables_do_not_truncate(tmp_path):
    rows = {
        "bolt_rows": [dict(ROWS["bolt_rows"][0])],
        "plate_rows": [dict(ROWS["plate_rows"][0], part_id=f"SS-PT-{index}", width=str(60 + index * 10))
                       for index in range(1, 5)],
        "weld_rows": [{"connection_id": f"SS-CX-W{index}", "detail": "38/S101", "type": "fillet",
                       "size": "6", "length": "NOT ESTABLISHED"} for index in range(1, 7)],
    }
    (asm,) = assemblies_from_manifest([_run("B15-top", "250UC73", end=_end("38/S101"))], rows)
    out = tmp_path / "assembly-layout.pdf"
    render_assembly_sheet(asm, out, package_id="PKG", project_id="J", issue_date=DATE,
                          general_notes=[("SHOP NOTE", "SS-STD-001")])
    data = out.read_bytes()
    for text in (b"STEELSPEC", b"ASSEMBLY SHOP DRAWING", b"PROJECT", b"DRAWING NO.",
                 b"APPROVAL", b"NOT APPROVED", b"TABLE A", b"TABLE B", b"TABLE C",
                 b"TABLE D", b"NOT FOR FABRICATION"):
        assert text in data, text
    assert b"TABLE CONTINUED" not in data
