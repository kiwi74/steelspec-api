"""Member-run sheets: a cut length only from used end bases plus real deductions; timber skipped; banner stays."""
from __future__ import annotations

import datetime
import os

os.environ.setdefault("SUPABASE_URL", "https://practice.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "practice-placeholder-not-a-credential")

from app.cad_engine.end_connection_deductions import (  # noqa: E402
    empty_table,
    table_from_mapping,
    template_mapping,
)
from app.cad_engine.member_run_sheets import build_run_sheets, render_run_sheets, safe_name  # noqa: E402

DATE = datetime.date(2026, 11, 10)


def _entry(instance, mark, section, length, **extra):
    base = {"instance": instance, "mark": mark, "schedule_section": section, "sheet": "S102",
            "start_mm": {"x": 0, "y": 0}, "end_mm": {"x": length or 0, "y": 0},
            "scaled_length_mm": length, "status": "SCALED_UNCONFIRMED" if length else "NOT_ESTABLISHED",
            "confidence": "HIGH", "tolerance_mm": 60, "source": "S102"}
    base.update(extra)
    return base


REGISTER = {"entries": [
    _entry("B2-a", "B2", "200UB30", 5911),
    _entry("B2-b", "B2", "200UB30", 5911),
    _entry("B3-h", "B3", "2/190x45 SG8 (timber, not steel)", 1525),
    _entry("B7-C", "B7", "200PFC", None),
    _entry("B1-x", "B1", None, 3000),
    _entry("B9-gone", "B9", "250UB31", 4000, excluded_by_fabricator=True),
]}


def _end(end_type, basis, **extra):
    return {"type": end_type, "basis": basis, "evidence": "test", **extra}


CLASSIFICATION = {"ends": {
    "B2-a": {"start": _end("TIMBER_FRAMING", "PRINTED_DETAIL"),
             "end": _end("STEEL_BEAM_WEB_CLEAT", "PRINTED_DETAIL")},
    "B2-b": {"start": _end("TIMBER_FRAMING", "PROPOSED"),
             "end": _end("STEEL_BEAM_WEB_CLEAT", "CONFIRMED_RULE")},  # no confirmed_by: not used
}}


def _table(values):
    raw = template_mapping()
    for key, mm in values.items():
        raw["entries"][key]["deduction_mm"] = mm
        raw["entries"][key]["source"] = "test"
    return table_from_mapping(raw)


def test_timber_no_section_and_excluded_runs_get_no_sheet():
    sheets, skipped = build_run_sheets(REGISTER, CLASSIFICATION, empty_table())
    assert [s.instance for s in sheets] == ["B2-a", "B2-b", "B7-C"]
    assert {s["instance"] for s in skipped} == {"B3-h", "B1-x", "B9-gone"}


def test_empty_table_gives_no_cut_length_and_says_why():
    sheets, _ = build_run_sheets(REGISTER, CLASSIFICATION, empty_table())
    a = sheets[0]
    assert a.cut.length_mm is None and a.scaled_length is None
    assert "NO DEDUCTION YET" in a.cut.reason
    assert any(q.field == "length" for q in a.model.qa)


def test_both_ends_and_deductions_give_a_scaled_cut_length():
    table = _table({"TIMBER_FRAMING": 10, "STEEL_BEAM_WEB_CLEAT": 15})
    sheets, _ = build_run_sheets(REGISTER, CLASSIFICATION, table)
    a = sheets[0]
    assert a.cut.length_mm == 5911 - 25
    assert a.cut.status == "SCALED_UNCONFIRMED"
    assert a.scaled_length["length_mm"] == 5886 and a.scaled_length["tolerance_mm"] == 60


def test_unconfirmed_rule_end_is_not_used():
    table = _table({"TIMBER_FRAMING": 10, "STEEL_BEAM_WEB_CLEAT": 15})
    sheets, _ = build_run_sheets(REGISTER, CLASSIFICATION, table)
    b = sheets[1]
    assert b.ends["start"]["type"] == "UNKNOWN"          # basis PROPOSED
    assert b.ends["end"]["type"] == "UNKNOWN"            # CONFIRMED_RULE with nobody named
    assert b.cut.length_mm is None
    assert any(q.field == "start end" for q in b.model.qa)


def test_deductions_that_leave_nothing_are_conflicted_not_drawn():
    table = _table({"TIMBER_FRAMING": 3000, "STEEL_BEAM_WEB_CLEAT": 3000})
    sheets, _ = build_run_sheets(REGISTER, CLASSIFICATION, table)
    assert sheets[0].cut.status == "CONFLICTED" and sheets[0].scaled_length is None


def test_run_with_no_grid_length_is_not_established():
    sheets, _ = build_run_sheets(REGISTER, CLASSIFICATION, empty_table())
    assert sheets[2].cut.reason == "NO GRID LENGTH TO DEDUCT FROM"


def test_sheets_render_keep_banner_and_show_table_d(tmp_path):
    table = _table({"TIMBER_FRAMING": 10, "STEEL_BEAM_WEB_CLEAT": 15})
    sheets, _ = build_run_sheets(REGISTER, CLASSIFICATION, table)
    paths = render_run_sheets(sheets, tmp_path, package_id="PKG", project_id="PRJ", issue_date=DATE)
    assert len(paths) == 3
    for path in paths:
        data = path.read_bytes()
        assert data.startswith(b"%PDF")
        assert b"NOT FOR FABRICATION" in data
        assert b"TABLE D" in data


def test_safe_name():
    assert safe_name("B8-b?") == "B8-b"
