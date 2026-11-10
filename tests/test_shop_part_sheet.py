"""Tests for the opt-in shop-style part sheet (no change to default outputs)."""
from __future__ import annotations

import dataclasses
import datetime
import os

import pytest

os.environ.setdefault("SUPABASE_URL", "https://practice.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "practice-placeholder-not-a-credential")

from app.cad_engine import detailer_practice as dp  # noqa: E402
from app.cad_engine import shop_part_sheet as sheet  # noqa: E402
from app.cad_engine.drawing_production_engine import build_part_drawing_model  # noqa: E402
from tests.test_real_world_m8_package_model_integration import _build_real  # noqa: E402

DATE = datetime.date(2026, 11, 9)


def _pt0014(package, **overrides):
    base = next(p for p in package.parts if p.part_id == "SS-PT-0014")
    values = dict(
        outline_length_mm=350, outline_width_mm=250, outline_thickness_mm=10,
        hole_count=4, hole_diameter_mm=None,
        hole_centres_mm=[[170, 40], [320, 40], [170, 210], [320, 210]],
        bolt_quantity=4, bolt_size="M16", bolt_grade="8.8", gate_c={"allowed": True},
        conflicted_fields=("bolt_grade",), field_status={"bolt_grade": "CONFLICTED"},
        conflict_statements={"bolt_grade": "anchor grade not printed on detail 41/S101"},
    )
    values.update(overrides)
    return dataclasses.replace(base, **values)


@pytest.fixture(scope="module")
def package():
    return _build_real()


@pytest.fixture()
def model(package):
    return build_part_drawing_model(package, _pt0014(package), practice=dp.PILOT_PROFILE)


def test_choose_scale_picks_largest_standard_fit():
    assert sheet.choose_scale(350, 250) == 2.0
    assert sheet.choose_scale(100, 80) == 1.0
    assert sheet.choose_scale(5000, 5000) == 20.0


def test_mass_is_calculated_from_dimensions():
    assert round(sheet.plate_mass_kg(350, 250, 10), 2) == 6.87


def test_conflicted_part_keeps_review_banner(model):
    assert sheet.issue_status(model) == sheet.BANNER_INCOMPLETE


def test_open_items_exclude_the_blocked_summary(model):
    fields = [row[0] for row in sheet.open_items(model)]
    assert "bolt_grade" in fields and "material_grade" in fields
    assert all(code != "QA_DRAWING_BLOCKED" for code in fields)


def test_stamp_only_when_nothing_but_approval_remains(package):
    clean = build_part_drawing_model(
        package, _pt0014(package, conflicted_fields=(), field_status={},
                         conflict_statements={}), practice=dp.PILOT_PROFILE)
    remaining = {row[0] for row in sheet.open_items(clean)}
    expected = (sheet.STAMP_FOR_APPROVAL if remaining <= {"approval"}
                else sheet.BANNER_INCOMPLETE)
    assert sheet.issue_status(clean) == expected
    # material, quantity, weld and mark are still open for this part, so no stamp yet
    assert sheet.issue_status(clean) == sheet.BANNER_INCOMPLETE


def test_sheet_renders_and_lists_assumption_and_open_items(model, tmp_path):
    out = tmp_path / "sheet.pdf"
    sheet.render_shop_part_sheet(
        model, out, package_id="PKG", project_id="PRJ", issue_date=DATE,
        general_notes=[("ALL STEELWORK HOT DIP GALVANISED", "S001 general note 3")])
    data = out.read_bytes()
    assert data.startswith(b"%PDF")
    for text in (b"TABLE A", b"TABLE B", b"HOLES", b"NOT FOR FABRICATION",
                 b"DERIVED", b"S001 general note 3", b"CONFLICTED"):
        assert text in data


def test_sheet_is_deterministic(model, tmp_path):
    a, b = tmp_path / "a.pdf", tmp_path / "b.pdf"
    for path in (a, b):
        sheet.render_shop_part_sheet(model, path, package_id="P", project_id="J",
                                     issue_date=DATE)
    strip = lambda raw: raw.split(b"trailer")[0]  # noqa: E731  (document ID lives in the trailer)
    assert strip(a.read_bytes()) == strip(b.read_bytes())


def test_refuses_without_established_dimensions(package, tmp_path):
    part = _pt0014(package, outline_length_mm=None)
    model = build_part_drawing_model(package, part, practice=dp.PILOT_PROFILE)
    with pytest.raises(ValueError):
        sheet.render_shop_part_sheet(model, tmp_path / "x.pdf", package_id="P",
                                     project_id="J", issue_date=DATE)


def test_a_plate_without_holes_does_not_print_its_overall_dimensions_twice():
    from app.cad_engine.shop_part_sheet import _inner_chain
    assert _inner_chain([], 250.0) == []
    assert _inner_chain([0, 250], 250.0) == []          # holes on the edge do not split it
    assert [c[2] for c in _inner_chain([40], 250.0)] == ["40", "210"]
