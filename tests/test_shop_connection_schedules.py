"""Tests for the draft bolt schedule, weld schedule and plate list."""
from __future__ import annotations

import datetime
import os

import pytest

os.environ.setdefault("SUPABASE_URL", "https://practice.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "practice-placeholder-not-a-credential")

from app.cad_engine import shop_connection_schedules as sc  # noqa: E402
from app.cad_engine.detailer_practice import PILOT_PROFILE, STATUS_ASSUMED  # noqa: E402
from tests.test_real_world_m8_package_model_integration import _build_real  # noqa: E402

DATE = datetime.date(2026, 11, 9)
KW = dict(package_id="PKG", project_id="PRJ", issue_date=DATE)


@pytest.fixture(scope="module")
def package():
    return _build_real()


def test_one_bolt_row_per_bolt_group(package):
    expected = sum(len(c.bolts or ()) for c in package.connections)
    assert len(sc.build_bolt_rows(package)) == expected > 0


def test_hole_diameter_is_not_established_without_a_profile(package):
    rows = sc.build_bolt_rows(package)
    assert all(r["hole"] == sc.NOT_ESTABLISHED and r["hole_status"] == "NOT_ESTABLISHED"
               for r in rows)


def test_r1_profile_assumes_standard_hole_and_flags_it(package):
    rows = sc.build_bolt_rows(package, PILOT_PROFILE)
    m20 = next(r for r in rows if r["size"] == "M20")
    assert m20["hole"] == "22 (ASSUMED R1)" and m20["hole_status"] == STATUS_ASSUMED
    m16 = next(r for r in rows if r["size"] == "M16")
    assert m16["hole"].startswith("18")


def test_size_outside_the_standard_table_is_not_assumed_and_is_flagged(package):
    rows = sc.build_bolt_rows(package, PILOT_PROFILE)
    odd = next(r for r in rows if r["size"] == "M45")
    assert odd["hole"] == sc.NOT_ESTABLISHED
    assert "NOT IN THE STANDARD HOLE TABLE" in odd["remarks"]


def test_missing_size_grade_and_quantity_stay_not_established(package):
    rows = sc.build_bolt_rows(package)
    no_size = next(r for r in rows if r["connection_id"] == "SS-CX-0009")
    assert no_size["size"] == sc.NOT_ESTABLISHED and no_size["qty_per_detail"] == 3
    no_qty = next(r for r in rows if r["connection_id"] == "SS-CX-0001")
    assert no_qty["qty_per_detail"] is None and no_qty["grade"] == sc.NOT_ESTABLISHED


def test_printed_grades_are_kept_as_printed(package):
    rows = sc.build_bolt_rows(package)
    assert next(r for r in rows if r["connection_id"] == "SS-CX-0015")["grade"] == "4.6/S"
    assert next(r for r in rows if r["connection_id"] == "SS-CX-0005")["grade"] == "8.8/S"


def test_weld_rows_carry_printed_size_only(package):
    rows = sc.build_weld_rows(package)
    fillet = next(r for r in rows if r["connection_id"] == "SS-CX-0013")
    assert fillet["type"] == "fillet" and fillet["size"] == "6"
    plug = next(r for r in rows if r["connection_id"] == "SS-CX-0004")
    assert plug["size"] == sc.NOT_ESTABLISHED and plug["remarks"]
    assert all(r["length"] == sc.NOT_ESTABLISHED for r in rows)


def test_plate_mass_only_when_every_dimension_is_held(package):
    rows = {r["part_id"]: r for r in sc.build_plate_rows(package)}
    assert rows["SS-PT-0003"]["mass_kg"] == "1.77"  # 90 x 250 x 10
    assert rows["SS-PT-0001"]["mass_kg"] is None
    assert rows["SS-PT-0003"]["grade"] == sc.NOT_ESTABLISHED
    assert rows["SS-PT-0003"]["quantity"] is None


def test_render_has_banner_no_job_total_and_not_established(package, tmp_path):
    out = tmp_path / "s.pdf"
    sc.render_connection_schedules(
        out, bolt_rows=sc.build_bolt_rows(package, PILOT_PROFILE),
        weld_rows=sc.build_weld_rows(package), plate_rows=sc.build_plate_rows(package), **KW)
    data = out.read_bytes()
    assert b"NOT FOR FABRICATION" in data and b"ASSUMED R1" in data
    assert b"NO JOB TOTAL IS GIVEN" in data and b"PLATE CUTTING LIST" in data
    assert b"BOLT SCHEDULE" in data and b"WELD SCHEDULE" in data
    assert b"SCHEDULE SHOP DRAWING" in data and b"STEELSPEC" in data
    for field in (b"PROJECT", b"DRAWING NO.", b"PACKAGE", b"APPROVAL", b"NOT APPROVED",
                  b"CHECKED", b"STATUS"):
        assert field in data, field
    assert b"TABLE CONTINUED" not in data


def test_paginates_long_tables(package, tmp_path):
    out = tmp_path / "s.pdf"
    rows = sc.build_plate_rows(package) * 3
    sc.render_connection_schedules(out, bolt_rows=[], weld_rows=[], plate_rows=rows, **KW)
    assert b"1 OF 2" in out.read_bytes() and b"SHEET 2 OF 2" in out.read_bytes()


def test_nothing_to_schedule_is_refused(tmp_path):
    with pytest.raises(ValueError):
        sc.render_connection_schedules(tmp_path / "s.pdf", bolt_rows=[], weld_rows=[],
                                       plate_rows=[], **KW)


def test_output_is_deterministic(package, tmp_path):
    a, b = tmp_path / "a.pdf", tmp_path / "b.pdf"
    for target in (a, b):
        sc.render_connection_schedules(
            target, bolt_rows=sc.build_bolt_rows(package), weld_rows=[],
            plate_rows=sc.build_plate_rows(package), **KW)
    assert a.read_bytes().split(b"trailer")[0] == b.read_bytes().split(b"trailer")[0]
