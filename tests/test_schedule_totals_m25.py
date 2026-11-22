"""M2.5 (T5.2): plate list totals only when complete; no bolt or weld totals."""
from __future__ import annotations

import datetime

import pytest
from pypdf import PdfReader

from app.cad_engine.shop_connection_schedules import (
    STATUS_PLATE_COMPLETE, STATUS_PLATE_INCOMPLETE, plate_list_totals, render_connection_schedules,
)

D = datetime.date(2026, 11, 23)


def row(qty=2, mass="1.50", status=STATUS_PLATE_COMPLETE, **kw):
    base = {"part_id": "SS-PT-1", "type": "plate", "detail": "20/S101", "thickness": "10", "width": "100",
            "length": "100", "grade": "300", "quantity": qty, "mass_kg": mass, "missing": (), "conflicted": (),
            "status": status}
    base.update(kw)
    return base


def test_totals_when_every_row_is_complete():
    t = plate_list_totals([row(2, "1.50"), row(3, "2.00")])
    assert t == {"rows": 2, "incomplete_rows": 0, "pieces": 5, "mass_kg": 9.0}


def test_one_incomplete_row_withholds_both_totals():
    t = plate_list_totals([row(), row(status=STATUS_PLATE_INCOMPLETE)])
    assert t["pieces"] is None and t["mass_kg"] is None and t["incomplete_rows"] == 1


@pytest.mark.parametrize("bad", [dict(qty=None), dict(qty=0), dict(qty=-1), dict(qty=True), dict(qty=2.0),
                                 dict(mass=None), dict(mass="0"), dict(mass="-1"), dict(mass="abc"),
                                 dict(mass="nan"), dict(mass="inf")])
def test_each_bad_value_makes_the_row_incomplete(bad):
    t = plate_list_totals([row(**bad)])
    assert t["incomplete_rows"] == 1 and t["pieces"] is None


def test_a_row_with_no_status_is_incomplete():
    r = row()
    del r["status"]
    assert plate_list_totals([r])["pieces"] is None


def test_no_rows_means_no_totals():
    t = plate_list_totals([])
    assert t["pieces"] is None and t["mass_kg"] is None


def text(path):
    return " ".join((p.extract_text() or "") for p in PdfReader(str(path)).pages).replace("\n", " ")


def render(tmp_path, rows, **kw):
    return render_connection_schedules(tmp_path / "s.pdf", bolt_rows=[], weld_rows=[], plate_rows=rows,
                                       package_id="P", project_id="J", issue_date=D, **kw)


def test_default_sheet_has_no_totals_line(tmp_path):
    t = text(render(tmp_path, [row()]))
    assert "PLATE LIST TOTAL" not in t and "NO PLATE TOTAL" not in t


def test_totals_flag_prints_the_total_and_denies_bolt_and_weld_totals(tmp_path):
    t = text(render(tmp_path, [row(2, "1.50")], totals=True))
    assert "PLATE LIST TOTAL: 2 PIECES, 3 KG" in t and "NO BOLT OR WELD TOTAL" in t


def test_totals_flag_with_an_incomplete_row_says_no_total(tmp_path):
    t = text(render(tmp_path, [row(), row(qty=None, status=STATUS_PLATE_INCOMPLETE)], totals=True))
    assert "NO PLATE TOTAL: 1 OF 2 ROWS ARE INCOMPLETE" in t and "PLATE LIST TOTAL" not in t


def test_bolt_rows_never_get_a_job_total(tmp_path):
    bolts = [{"connection_id": "C", "detail": "20", "type": "bolted", "parts": "P", "size": "M20", "grade": "8.8/S",
              "qty_per_detail": 4, "hole": "22", "remarks": ""}]
    out = render_connection_schedules(tmp_path / "b.pdf", bolt_rows=bolts, weld_rows=[], plate_rows=[],
                                      package_id="P", project_id="J", issue_date=D, totals=True)
    t = text(out)
    assert "NO PLATE TOTAL" not in t and "PLATE LIST TOTAL" not in t   # nothing to total, nothing claimed
    assert "NO JOB TOTAL IS GIVEN" in t


def _run(tmp_path, **kw):
    from scripts.run_package_pipeline import run_pipeline
    from tests.test_run_package_pipeline import CLASSIFICATION, DATE as PD, REGISTER
    rows = {"bolt_rows": [], "weld_rows": [], "plate_rows": [row(2, "1.50")]}
    run_pipeline(REGISTER, CLASSIFICATION, tmp_path, project_id="PRJ", package_id="PKG", issue_date=PD,
                 connection_rows=rows, **kw)
    return text(tmp_path / "package.pdf")


def test_pipeline_default_has_no_total(tmp_path):
    assert "PLATE LIST TOTAL" not in _run(tmp_path)


def test_pipeline_flag_gives_the_total(tmp_path):
    assert "PLATE LIST TOTAL: 2 PIECES, 3 KG" in _run(tmp_path, schedule_totals=True)
