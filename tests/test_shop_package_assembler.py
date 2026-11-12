"""Package assembler: numbered set, honest register, banner only clears when every sheet is ready."""
import datetime

import pytest
from pypdf import PdfReader
from reportlab.lib.pagesizes import A3, landscape
from reportlab.pdfgen import canvas

from app.cad_engine import shop_package_assembler as pa
from app.cad_engine.shop_part_sheet import BANNER_INCOMPLETE, STAMP_FOR_APPROVAL

DATE = datetime.date(2026, 11, 9)


def _pdf(path, pages=1, label="SHEET"):
    c = canvas.Canvas(str(path), pagesize=landscape(A3))
    for n in range(pages):
        c.drawString(100, 500, f"{label} CONTENT PAGE {n + 1}")
        c.showPage()
    c.save()
    return path


def _sheets(tmp_path, specs):
    return [pa.PackageSheet(num, title, _pdf(tmp_path / f"{num}.pdf", pages, num), ready=ready)
            for num, title, pages, ready in specs]


def _text(path):
    return [p.extract_text() for p in PdfReader(str(path)).pages]


def test_package_has_front_sheets_then_every_page_in_order_numbered(tmp_path):
    sheets = _sheets(tmp_path, [("SS-A", "PLATES", 1, False), ("SS-B", "SCHEDULES", 3, False)])
    out = pa.assemble_package(sheets, tmp_path / "pkg.pdf", package_id="38958", project_id="60 Sarsfield",
                              issue_date=DATE)
    pages = _text(out)
    assert len(pages) == 3 + 1 + 3          # cover, register, summary + 1 + 3
    assert "SHOP DRAWING PACKAGE" in pages[0]
    assert "SS-A" in pages[1] and "SS-B" in pages[1]
    assert "SS-A CONTENT PAGE 1" in pages[3]
    assert "SS-B CONTENT PAGE 3" in pages[6]
    for n, text in enumerate(pages, start=1):
        assert f"PACKAGE PAGE {n} OF 7" in text


def test_register_gives_each_drawings_package_pages(tmp_path):
    sheets = _sheets(tmp_path, [("SS-A", "ONE", 1, False), ("SS-B", "THREE", 3, False)])
    out = pa.assemble_package(sheets, tmp_path / "pkg.pdf", package_id="P", project_id="J", issue_date=DATE)
    reg = _text(out)[1]
    assert "4" in reg and "5-7" in reg


def test_banner_stays_unless_every_sheet_is_ready(tmp_path):
    mixed = _sheets(tmp_path, [("A", "x", 1, True), ("B", "y", 1, False)])
    assert pa.package_status(mixed) == BANNER_INCOMPLETE
    out = pa.assemble_package(mixed, tmp_path / "m.pdf", package_id="P", project_id="J", issue_date=DATE)
    assert all(BANNER_INCOMPLETE in t for t in _text(out)[:3])
    ready = _sheets(tmp_path, [("C", "x", 1, True), ("D", "y", 1, True)])
    assert pa.package_status(ready) == STAMP_FOR_APPROVAL
    assert pa.package_status([]) == BANNER_INCOMPLETE


def test_assumptions_and_open_questions_are_listed_as_given(tmp_path):
    sheets = _sheets(tmp_path, [("A", "x", 1, False)])
    rules = [{"rule_id": "R4", "title": "Bolt grade where the detail prints none",
              "citation": "S001 note 4", "reviewed": False, "uses": 7}]
    qs = [{"id": "ISS-1", "owner": "FABRICATOR", "title": "How many times does each detail occur?", "blocking": "YES"},
          {"id": "ISS-2", "owner": "ENGINEER", "title": "Bolt grade for the anchors", "blocking": "YES"}]
    out = pa.assemble_package(sheets, tmp_path / "p.pdf", package_id="P", project_id="J", issue_date=DATE,
                              rules_used=rules, questions=qs)
    summary = _text(out)[2]
    assert "R4" in summary and "7" in summary and "NO" in summary
    assert "2 WAITING" in summary and "ENGINEER 1" in summary and "FABRICATOR 1" in summary


def test_long_lists_are_truncated_with_a_pointer_not_dropped_silently(tmp_path):
    sheets = _sheets(tmp_path, [("A", "x", 1, False)])
    qs = [{"id": f"ISS-{i}", "owner": "FABRICATOR", "title": f"q{i}", "blocking": "YES"} for i in range(30)]
    out = pa.assemble_package(sheets, tmp_path / "p.pdf", package_id="P", project_id="J", issue_date=DATE,
                              questions=qs)
    summary = _text(out)[2]
    assert "30 WAITING" in summary and "+ 14 MORE" in summary


def test_register_paginates(tmp_path):
    specs = [(f"S{i:02d}", f"T{i}", 1, False) for i in range(30)]
    sheets = _sheets(tmp_path, specs)
    out = pa.assemble_package(sheets, tmp_path / "p.pdf", package_id="P", project_id="J", issue_date=DATE)
    pages = _text(out)
    assert len(pages) == 4 + 30            # cover, 2 register pages, summary + 30
    assert "S29" in pages[2] and "S00" in pages[1]
    assert "PACKAGE PAGE 34 OF 34" in pages[-1]


def test_bad_inputs_are_errors(tmp_path):
    with pytest.raises(pa.PackageError):
        pa.assemble_package([], tmp_path / "p.pdf", package_id="P", project_id="J", issue_date=DATE)
    dup = _sheets(tmp_path, [("A", "x", 1, False)]) * 2
    with pytest.raises(pa.PackageError):
        pa.assemble_package(dup, tmp_path / "p.pdf", package_id="P", project_id="J", issue_date=DATE)
    missing = [pa.PackageSheet("Z", "gone", tmp_path / "nope.pdf")]
    with pytest.raises(pa.PackageError):
        pa.assemble_package(missing, tmp_path / "p.pdf", package_id="P", project_id="J", issue_date=DATE)
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"not a pdf")
    with pytest.raises(pa.PackageError):
        pa.assemble_package([pa.PackageSheet("Y", "bad", bad)], tmp_path / "p.pdf", package_id="P",
                            project_id="J", issue_date=DATE)


def test_source_sheets_are_not_modified(tmp_path):
    sheets = _sheets(tmp_path, [("A", "x", 2, False)])
    before = sheets[0].path.read_bytes()
    pa.assemble_package(sheets, tmp_path / "p.pdf", package_id="P", project_id="J", issue_date=DATE)
    assert sheets[0].path.read_bytes() == before


def test_issues_for_summary_keeps_only_waiting_questions():
    data = {"issues": [{"issue_id": "ISS-1", "owner": "FABRICATOR", "title": "a", "status": "OPEN", "blocking": True},
                       {"issue_id": "ISS-2", "owner": "ENGINEER", "title": "b", "status": "ANSWERED", "blocking": True},
                       {"issue_id": "ISS-3", "owner": "USER", "title": "c", "status": "REFERRED", "blocking": False}]}
    got = pa.issues_for_summary(data)
    assert [g["id"] for g in got] == ["ISS-1", "ISS-3"] and got[1]["blocking"] == "no"


def _notes():
    from app.cad_engine import shop_library_store as lib
    store = lib.new_store()
    lib.ingest_library(store, {
        "jobs": {"a": {}, "b": {}},
        "standing_notes_by_job": {
            "a": {"weld": [{"text": "ALL WELDS 6 MM UNO", "sheets": 1, "of_sheets": 1}],
                  "hole": [{"text": "ALL HOLES 14 MM UNO", "sheets": 1, "of_sheets": 1}]},
            "b": {"weld": [{"text": "ALL WELDS 6 MM UNO", "sheets": 1, "of_sheets": 1}],
                  "hole": [{"text": "ALL HOLES 22 MM UNO", "sheets": 1, "of_sheets": 1}]}},
        "grades_by_job_and_family": {}})
    lib.confirm(store, "Urban", "hole_diameter_for_bolt_mm", "M20", 20, by="Blair Ashton",
                on="2026-11-10", fabricators=["Blair Ashton"])
    return lib.standing_notes(store, "Urban")


def test_standing_notes_say_confirmed_observed_or_conflicted_and_what_uses_them():
    rows = {r["item"]: r for r in _notes()}
    m20 = rows["HOLE DIAMETER FOR M20 BOLT (MM)"]
    assert (m20["status"], m20["value"], m20["used_by"]) == ("CONFIRMED", "20", "R1")
    assert "BLAIR ASHTON" not in m20["detail"] and "Blair Ashton" in m20["detail"]
    weld = rows["FILLET WELD SIZE (MM) WHERE NONE PRINTED"]
    assert (weld["status"], weld["value"], weld["used_by"]) == ("OBSERVED, NOT CONFIRMED", "6", "NOT USED")
    hole = rows["DEFAULT HOLE DIAMETER NOTE (MM)"]
    assert hole["status"] == "CONFLICTED" and hole["value"] == "NONE" and "14 (1 JOBS)" in hole["detail"]
    assert rows["MARKING NOTE"]["status"] == "NOT ESTABLISHED"


def test_standing_notes_sheet_is_an_extra_front_sheet_and_the_numbers_stay_right(tmp_path):
    sheets = _sheets(tmp_path, [("SS-A", "PLATES", 1, False), ("SS-B", "SCHEDULES", 3, False)])
    out = pa.assemble_package(sheets, tmp_path / "pkg.pdf", package_id="P", project_id="J", issue_date=DATE,
                              standing_notes=_notes(), shop="Urban")
    pages = _text(out)
    assert len(pages) == 4 + 1 + 3
    assert "SHOP STANDING NOTES" in pages[3] and "SS-STD-001" in pages[3]
    assert "OBSERVED, NOT CONFIRMED" in pages[3] and "CONFLICTED" in pages[3]
    assert "SS-A CONTENT PAGE 1" in pages[4]
    for n, text in enumerate(pages, start=1):
        assert f"PACKAGE PAGE {n} OF 8" in text
    reg = pages[1]
    assert "5" in reg and "6-8" in reg


def test_without_standing_notes_the_package_is_unchanged(tmp_path):
    sheets = _sheets(tmp_path, [("SS-A", "PLATES", 1, False)])
    out = pa.assemble_package(sheets, tmp_path / "pkg.pdf", package_id="P", project_id="J", issue_date=DATE)
    assert len(_text(out)) == 3 + 1
    assert not any("SHOP STANDING NOTES" in t for t in _text(out))


def test_front_matter_uses_the_shared_title_block_and_keeps_the_banner(tmp_path):
    sheets = _sheets(tmp_path, [("SS-A", "PLATES", 1, False)])
    out = pa.assemble_package(sheets, tmp_path / "pkg.pdf", package_id="P", project_id="J", issue_date=DATE,
                              standing_notes=_notes(), shop="Urban")
    pages = _text(out)
    for page, sheet_class in zip(pages[:4], ("PACKAGE", "REGISTER", "SUMMARY", "NOTES")):
        for field in (f"STEELSPEC — {sheet_class} SHOP DRAWING", "PROJECT", "DRAWING NO.",
                      "REV", "DATE", "PACKAGE", "SCALE", "UNITS", "SHEET", "TITLE",
                      "DRAWN", "CHECKED", "APPROVAL", "NOT APPROVED", "STATUS",
                      "NOT FOR FABRICATION"):
            assert field in page, (sheet_class, field)
    assert "TABLE CONTINUED" not in " ".join(pages[:4])


def test_cover_keeps_a_long_project_name_readable(tmp_path):
    long_name = "PROJECT " * 24
    sheets = _sheets(tmp_path, [("SS-A", "PLATES", 1, False)])
    out = pa.assemble_package(sheets, tmp_path / "pkg.pdf", package_id="P", project_id=long_name,
                              issue_date=DATE)
    cover = " ".join(_text(out)[0].split())
    assert " ".join(long_name.split()) in cover
    assert "…" not in cover
