"""Tests for the draft member schedule renderer."""
from __future__ import annotations

import datetime

import pytest
from pypdf import PdfReader

from app.cad_engine import shop_member_schedule as sched

DATE = datetime.date(2026, 11, 9)
KW = dict(package_id="PKG", project_id="PRJ", issue_date=DATE)


def _row(**over):
    base = {"mark": "B2", "run": "a", "printed_section": "200UB30",
            "resolved_section": "200UB29.8", "section_status": "ASSUMED_STANDARD_PRACTICE",
            "rule_id": "R11", "length_mm": 5911.0, "length_status": "SCALED_UNCONFIRMED",
            "confidence": "HIGH", "quantity": None, "remarks": "scaled from S102"}
    base.update(over)
    return base


def test_scaled_length_is_bracketed_and_section_assumption_is_flagged(tmp_path):
    out = tmp_path / "s.pdf"
    sched.render_member_schedule([_row()], out, **KW)
    data = out.read_bytes()
    assert b"~5911" in data and b"SCALED_UNCONFIRMED" in data
    assert b"ASSUMED R11" in data and b"200UB29.8" in data
    assert b"NOT FOR FABRICATION" in data


def test_missing_length_prints_not_established_and_never_a_number(tmp_path):
    out = tmp_path / "s.pdf"
    sched.render_member_schedule(
        [_row(length_mm=None, length_status="NOT_ESTABLISHED", resolved_section=None,
              section_status="UNRESOLVED")], out, **KW)
    data = out.read_bytes()
    assert b"NOT ESTABLISHED" in data and b"NOT RESOLVED" in data
    assert b"5911" not in data


def test_scaled_status_without_a_number_is_not_established(tmp_path):
    cells = sched._row_cells(_row(length_mm=None))
    assert cells[4] == "NOT ESTABLISHED"


def test_banner_flips_only_when_every_row_is_established():
    ok = _row(length_status="FACT", section_status="EXACT")
    assert sched.schedule_status([ok]) == "FOR ENGINEER APPROVAL — SCHEDULE COMPLETE"
    assert sched.schedule_status([ok, _row()]) == sched.BANNER_INCOMPLETE
    assert sched.schedule_status([_row(length_status="FACT")]) == sched.BANNER_INCOMPLETE


def test_no_total_is_given_and_summary_counts_are_correct(tmp_path):
    out = tmp_path / "s.pdf"
    rows = [_row(), _row(run="b"), _row(mark="B7", length_mm=None,
                                        length_status="NOT_ESTABLISHED")]
    sched.render_member_schedule(rows, out, **KW)
    data = out.read_bytes()
    assert b"3 RUNS" in data and b"2 SCALED FROM THE DESIGN PLAN" in data
    assert b"NO TOTAL LENGTH OR MASS IS GIVEN" in data


def test_paginates(tmp_path):
    out = tmp_path / "s.pdf"
    rows = [_row(run=str(i)) for i in range(sched.ROWS_PER_PAGE + 3)]
    sched.render_member_schedule(rows, out, **KW)
    data = out.read_bytes()
    assert data.count(b"/Type /Page\n") == 2 or data.count(b"/Type /Page ") + data.count(b"/Type /Page\n") >= 2
    assert b"SHEET 2 OF 2" in data


def test_empty_schedule_is_refused(tmp_path):
    with pytest.raises(ValueError):
        sched.render_member_schedule([], tmp_path / "s.pdf", **KW)


def test_output_is_deterministic(tmp_path):
    a, b = tmp_path / "a.pdf", tmp_path / "b.pdf"
    sched.render_member_schedule([_row()], a, **KW)
    sched.render_member_schedule([_row()], b, **KW)
    assert a.read_bytes().split(b"trailer")[0] == b.read_bytes().split(b"trailer")[0]


def test_shared_title_block_and_bounded_table(tmp_path):
    out = tmp_path / "s.pdf"
    sched.render_member_schedule([_row()], out, **KW)
    text = " ".join(page.extract_text() or "" for page in PdfReader(str(out)).pages)
    for value in ("STEELSPEC — SCHEDULE SHOP DRAWING", "PROJECT", "DRAWING NO.", "REV",
                  "DATE", "PACKAGE", "SCALE", "UNITS", "SHEET", "TITLE", "DRAWN",
                  "CHECKED", "APPROVAL", "NOT APPROVED", "STATUS", "NOT FOR FABRICATION"):
        assert value in text, value
    assert "TABLE CONTINUED" not in text
