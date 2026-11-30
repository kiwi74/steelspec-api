"""The opt-in plan readings sheet (SS-SUM-003): Blair's Q10, Q11, Q1/Q12 readers, wired into the package.

Evidence only: it feeds no cut length, hole, weld record, total or status, and with the flag off the package is
exactly what it was.
"""
from __future__ import annotations

import datetime
import os
import types

import pytest
from pypdf import PdfReader

os.environ.setdefault("SUPABASE_URL", "https://practice.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "practice-placeholder-not-a-credential")

from app.cad_engine.plan_readings_sheet import (  # noqa: E402
    PLAN_READINGS_NUMBER, build_plan_readings, render_plan_readings,
)
from app.cad_engine.plan_seat_scaling import SeatScaling  # noqa: E402
from app.cad_engine.plan_weld_symbols import WeldSymbolRead  # noqa: E402
from scripts.run_package_pipeline import run_pipeline  # noqa: E402
from tests.test_run_package_pipeline import CLASSIFICATION, DATE, REGISTER  # noqa: E402

VICTORIA = os.path.expanduser("~/mnt/Blair docs/49 Victoria Ave/MDS CONSTRUCTION PLANS/Archive/Revised Sheets 7:8:19.pdf")
ALT = "/mnt/user-data/uploads/Blair docs/49 Victoria Ave/MDS CONSTRUCTION PLANS/Archive/Revised Sheets 7:8:19.pdf"
PDF = VICTORIA if os.path.exists(VICTORIA) else ALT


def _detail(detail_id, *texts):
    items = [types.SimpleNamespace(kind="dimension", text=t) for t in texts]
    return types.SimpleNamespace(detail_id=detail_id, items=items)


def test_a_run_together_token_is_read_only_through_a_named_answer():
    r = build_plan_readings([_detail("E-21", "3030"), _detail("E-07", "3939")])
    by = {row["detail"]: row for row in r["dimensions"]}
    assert by["E-21"]["reading"] == "30 | 30" and "READ_BY_NAMED_PERSON" in by["E-21"]["status"]
    assert by["E-21"]["display"] == "ORANGE" and "CONFLICT" in by["E-21"]["note"]
    assert by["E-07"]["reading"] == "NOT ESTABLISHED"
    assert r["summary"]["dimensions_read_by_named_person"] == 1
    assert r["summary"]["dimensions_not_established"] == 1


def test_plainly_printed_numbers_are_not_listed():
    assert build_plan_readings([_detail("E-01", "250", "81 5 81")])["dimensions"] == []


def test_a_scaled_seat_is_a_suggestion_never_confirmed():
    s = SeatScaling("E-27", "OBSERVED_SCALED", "ORANGE", seat_mm=159.5, suggested_mm=160, wall_mm=189.8,
                    method="m", allowed_by="Q1", confirmed=False, limits="SEATS ONLY; NOT A DIMENSION")
    n = SeatScaling("E-08", "NOT ESTABLISHED", "ORANGE", reason="NO NAMED ANSWER ALLOWS A SCALED SEAT ON THIS DETAIL")
    r = build_plan_readings([], [s, n])
    assert r["seats"][0]["reading"].startswith("ABOUT 160") and r["seats"][0]["confirmation"] == "NONE"
    assert r["seats"][1]["reading"] == "NOT ESTABLISHED" and "NO NAMED ANSWER" in r["seats"][1]["note"]
    assert r["summary"]["seats_suggested"] == 1 and r["summary"]["seats_not_established"] == 1


def test_a_missing_weld_symbol_is_never_reported_as_no_weld():
    w = WeldSymbolRead(detail_id="E-07", size_mm=6.0, kind="fillet", all_round=True, arrow_tip=(0, 0),
                       text_at=(0, 0), flags=())
    r = build_plan_readings([_detail("E-07"), _detail("E-01")], [], [w])
    assert r["weld_symbols"][0]["size"] == "6" and r["weld_symbols"][0]["kind"] == "fillet"
    assert r["details_with_no_weld_symbol_recognised"] == ["E-01"]
    assert "details_without_weld_symbol" not in r


def _pipeline(tmp_path, **kw):
    return run_pipeline(REGISTER, CLASSIFICATION, tmp_path, project_id="PRJ", package_id="PKG",
                        issue_date=DATE, **kw)


def _numbers(report_dir):
    return sorted(p.name for p in report_dir.glob("SS-SUM-*.pdf"))


def test_with_the_flag_off_the_package_has_no_plan_readings(tmp_path):
    report = _pipeline(tmp_path)
    assert "plan_readings" not in report
    assert f"{PLAN_READINGS_NUMBER}.pdf" not in _numbers(tmp_path)


@pytest.mark.skipif(not os.path.exists(PDF), reason="Victoria plans not on this machine")
def test_with_the_flag_on_one_sheet_is_added_and_nothing_else_changes(tmp_path):
    off = _pipeline(tmp_path / "off")
    on = _pipeline(tmp_path / "on", plan_readings_pdf=PDF, plan_readings_pages=[1, 2])
    assert f"{PLAN_READINGS_NUMBER}.pdf" in _numbers(tmp_path / "on")
    assert on["stages"]["package"]["drawings"] == off["stages"]["package"]["drawings"] + 1
    assert on["stages"]["package"]["pages"] == off["stages"]["package"]["pages"] + 1
    assert on["stages"]["package"]["status"] == off["stages"]["package"]["status"]
    for stage in ("run_sheets", "parts"):
        assert on["stages"][stage] == off["stages"][stage]
    assert on["runs_with_cut_length"] == off["runs_with_cut_length"]
    assert on["plan_readings"]["summary"]["weld_symbols_printed"] == 4
    seats = {s["detail"]: s for s in on["plan_readings"]["seats"]}
    assert seats["E-27"]["reading"].startswith("ABOUT 160") and seats["E-26"]["reading"].startswith("ABOUT 190")
    assert seats["E-06"]["reading"] == "NOT ESTABLISHED"          # the plan prints it: printed wins
    assert seats["E-08"]["reading"] == "NOT ESTABLISHED"          # held: Q2 contradicts itself
    dims = {(d["detail"], d["printed"]): d for d in on["plan_readings"]["dimensions"]}
    assert dims[("E-21", "3030")]["reading"] == "30 | 30"
    assert dims[("E-07", "3939")]["reading"] == "NOT ESTABLISHED"  # no answer


def test_the_sheet_says_what_it_is_and_is_not(tmp_path):
    readings = build_plan_readings([_detail("E-21", "3030")])
    path = render_plan_readings(tmp_path / "s.pdf", readings=readings, package_id="PKG", project_id="PRJ",
                                issue_date=datetime.date(2026, 12, 1))
    text = "\n".join(p.extract_text() for p in PdfReader(str(path)).pages)
    assert "SS-SUM-003" in text and "THIS SHEET IS EVIDENCE" in text
    assert "NOT APPROVED" in text or "NOT FOR FABRICATION" in text or "INCOMPLETE" in text.upper()
    assert "30 | 30" in text and "ORANGE" in text


def test_the_flag_is_on_the_command_line():
    import subprocess, sys
    out = subprocess.run([sys.executable, "-m", "scripts.run_package_pipeline", "--help"],
                         capture_output=True, text=True, cwd=os.path.dirname(os.path.dirname(__file__)))
    assert "--plan-readings" in out.stdout and "--plan-readings-pages" in out.stdout


@pytest.mark.skipif(not os.path.exists(PDF), reason="Victoria plans not on this machine")
def test_the_sheet_is_registered_not_ready_and_with_its_own_status_note(tmp_path, monkeypatch):
    import scripts.run_package_pipeline as rp

    seen = []
    real = rp.assemble_package

    def spy(sheets, *a, **k):
        seen.extend(sheets)
        return real(sheets, *a, **k)

    monkeypatch.setattr(rp, "assemble_package", spy)
    _pipeline(tmp_path, plan_readings_pdf=PDF, plan_readings_pages=[1])
    sheet = next(s for s in seen if s.drawing_number == PLAN_READINGS_NUMBER)
    assert sheet.ready is False and "evidence only" in sheet.status_note
