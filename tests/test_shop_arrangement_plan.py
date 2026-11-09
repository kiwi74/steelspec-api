"""Tests for the draft arrangement plan renderer."""
from __future__ import annotations

import datetime

import pytest

from app.cad_engine import shop_arrangement_plan as ga

DATE = datetime.date(2026, 11, 9)
KW = dict(package_id="PKG", project_id="PRJ", issue_date=DATE)
GRID = {"x": {"A": 0, "B": 4600, "C": 12840}, "y": {"1": 0, "2": 2540, "3": 3940}}


def _run(**over):
    base = {"mark": "B2", "start": {"x": 0, "y": 2540}, "end": {"x": 4600, "y": 2540},
            "confidence": "HIGH", "length_mm": 4600.0, "length_status": "SCALED_UNCONFIRMED"}
    base.update(over)
    return base


def _sheet(*runs, name="S102"):
    return {"sheet": name, "title": "ROOF FRAMING", "runs": list(runs) or [_run()]}


def test_renders_banner_scaled_length_and_do_not_scale(tmp_path):
    out = tmp_path / "ga.pdf"
    ga.render_arrangement_plan([_sheet()], GRID, out, **KW)
    data = out.read_bytes()
    assert data.startswith(b"%PDF")
    assert b"NOT FOR FABRICATION" in data and b"DO NOT SCALE" in data
    assert b"B2" in data and b"~4600" in data


def test_missing_length_is_labelled_not_established_never_a_number(tmp_path):
    out = tmp_path / "ga.pdf"
    ga.render_arrangement_plan(
        [_sheet(_run(length_mm=None, length_status="NOT_ESTABLISHED"))], GRID, out, **KW)
    data = out.read_bytes()
    assert b"LENGTH NOT ESTABLISHED" in data and b"4600" not in data


def test_sloped_member_shows_plan_label_only(tmp_path):
    out = tmp_path / "ga.pdf"
    run = _run(mark="B1", length_mm=None, length_status="NOT_ESTABLISHED", plan_only=True,
               plan_length_mm=4153, confidence="LOW")
    ga.render_arrangement_plan([_sheet(run)], GRID, out, **KW)
    data = out.read_bytes()
    assert b"PLAN ~4153" in data and b"LENGTH NOT ESTABLISHED" not in data


def test_one_page_per_sheet(tmp_path):
    out = tmp_path / "ga.pdf"
    ga.render_arrangement_plan([_sheet(name="S101"), _sheet(name="S102")], GRID, out, **KW)
    data = out.read_bytes()
    assert b"1 OF 2" in data and b"2 OF 2" in data


def test_low_confidence_is_counted_and_keyed(tmp_path):
    out = tmp_path / "ga.pdf"
    ga.render_arrangement_plan([_sheet(_run(), _run(mark="B7", confidence="LOW"))], GRID, out, **KW)
    data = out.read_bytes()
    assert b"2 RUNS DRAWN, 1 LOW CONFIDENCE" in data and b"NOT USABLE UNTIL" in data


@pytest.mark.parametrize("bad", [
    {"start": None}, {"start": {"x": 1}}, {"end": {"x": float("nan"), "y": 1}},
    {"start": {"x": True, "y": 1}}])
def test_bad_positions_raise(tmp_path, bad):
    with pytest.raises(ValueError):
        ga.render_arrangement_plan([_sheet(_run(**bad))], GRID, tmp_path / "x.pdf", **KW)


def test_empty_inputs_raise(tmp_path):
    with pytest.raises(ValueError):
        ga.render_arrangement_plan([], GRID, tmp_path / "x.pdf", **KW)
    with pytest.raises(ValueError):
        ga.render_arrangement_plan([{"sheet": "S1", "runs": []}], GRID, tmp_path / "x.pdf", **KW)
    with pytest.raises(ValueError):
        ga.render_arrangement_plan([_sheet()], {"x": {}, "y": {}}, tmp_path / "x.pdf", **KW)


def test_output_is_deterministic(tmp_path):
    a, b = tmp_path / "a.pdf", tmp_path / "b.pdf"
    ga.render_arrangement_plan([_sheet()], GRID, a, **KW)
    ga.render_arrangement_plan([_sheet()], GRID, b, **KW)
    assert a.read_bytes().split(b"trailer")[0] == b.read_bytes().split(b"trailer")[0]
