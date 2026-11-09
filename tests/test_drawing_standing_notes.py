"""Shop standards on every individual drawing: confirmed values only, with who and when."""
from __future__ import annotations

import datetime

from pypdf import PdfReader

from app.cad_engine import shop_library_store as lib

FAB = ["Blair Ashton"]
DATE = datetime.date(2026, 11, 10)


def test_nothing_confirmed_says_so_and_points_to_the_front_sheet():
    lines = lib.drawing_notes(lib.new_store(), "Urban Fabrication")
    assert len(lines) == 1
    assert "NO SHOP STANDARDS ARE CONFIRMED FOR URBAN FABRICATION" in lines[0] and "SS-STD-001" in lines[0]


def test_a_confirmed_value_is_printed_with_who_and_when_and_is_not_engineer_approval():
    store = lib.new_store()
    lib.confirm(store, "Urban", "weld_size_mm", "ALL", 6, by="Blair Ashton", on="2026-11-12", fabricators=FAB)
    lines = lib.drawing_notes(store, "Urban")
    assert "BY Blair Ashton ON 2026-11-12" in lines[0]
    assert "FILLET WELD SIZE (MM) WHERE NONE PRINTED: 6" in lines[0]
    assert "NOT ENGINEER APPROVAL" in lines[0]
    assert any("NOT CONFIRMED: SEE SS-STD-001" in l for l in lines[1:])


def test_an_observed_value_is_never_printed_on_a_drawing():
    store = lib.new_store()
    lib.ingest_library(store, {"jobs": {"a": {}}, "standing_notes_by_job": {"a": {"weld": [
        {"text": "ALL WELDS 6 MM CONT. F.W UNO", "sheets": 5, "of_sheets": 5}]}}, "grades_by_job_and_family": {}})
    lines = lib.drawing_notes(store, "Urban")
    assert len(lines) == 1 and "NO SHOP STANDARDS ARE CONFIRMED" in lines[0] and "6" not in lines[0].replace("SS-STD-001", "")


def test_a_long_list_is_cut_and_points_to_the_front_sheet():
    store = lib.new_store()
    for fam in ("PLATE", "UB", "UC", "PFC", "EA", "UA", "SHS", "RHS", "CHS"):
        lib.confirm(store, "Urban", "grade_by_family", fam, "300+", by="Blair Ashton", on="2026-11-12", fabricators=FAB)
    line = lib.drawing_notes(store, "Urban", limit=200)[0]
    assert len(line) <= 200 + 40 and line.endswith("MORE ON SS-STD-001.")


def _all_text(path):
    return "\n".join(p.extract_text() for p in PdfReader(str(path)).pages)


def test_the_pipeline_prints_the_line_on_member_plate_plan_and_schedule_sheets(tmp_path):
    from tests.test_run_package_pipeline import CLASSIFICATION, REGISTER
    from tests.test_real_world_m8_package_model_integration import _build_real
    from scripts.run_package_pipeline import run_pipeline
    store = lib.new_store()
    lib.confirm(store, "Urban", "weld_size_mm", "ALL", 6, by="Blair Ashton", on="2026-11-12", fabricators=FAB)
    path = lib.save_store(store, tmp_path / "lib.json")
    conn = {"bolt_rows": [], "weld_rows": [{"connection_id": "C1", "detail": "1/S1", "type": "FILLET", "size": "6",
                                            "length": "—", "remarks": ""}], "plate_rows": []}
    report = run_pipeline(REGISTER, CLASSIFICATION, tmp_path / "out", project_id="PRJ", package_id="PKG",
                          issue_date=DATE, design_package=_build_real(), shop="Urban", library_store=path,
                          connection_rows=conn)
    assert report["stages"]["package"]["drawing_note_lines"] == 2
    text = _all_text(tmp_path / "out" / "package.pdf")
    # arrangement plan, connection schedule, member schedule, 2 member sheets, 2 plate sheets: 7 drawings
    assert text.count("SHOP STANDARDS FOR URBAN, CONFIRMED BY Blair Ashton ON 2026-11-12") >= 7


def test_without_a_shop_no_line_is_printed(tmp_path):
    from tests.test_run_package_pipeline import CLASSIFICATION, REGISTER
    from scripts.run_package_pipeline import run_pipeline
    report = run_pipeline(REGISTER, CLASSIFICATION, tmp_path / "out", project_id="PRJ", package_id="PKG", issue_date=DATE)
    assert report["stages"]["package"]["drawing_note_lines"] == 0
    assert "SHOP STANDARDS" not in _all_text(tmp_path / "out" / "package.pdf").replace("SHOP STANDING NOTES", "")
