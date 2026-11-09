"""Tests for the CNC part DXF (geometry only, same refusal rule as the part sheet)."""
from __future__ import annotations

import os

import pytest

os.environ.setdefault("SUPABASE_URL", "https://practice.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "practice-placeholder-not-a-credential")

import ezdxf  # noqa: E402

from app.cad_engine import detailer_practice as dp  # noqa: E402
from app.cad_engine import part_dxf  # noqa: E402
from app.cad_engine.drawing_production_engine import build_part_drawing_model  # noqa: E402
from tests.test_shop_part_sheet import _pt0014, package  # noqa: E402,F401


@pytest.fixture()
def model(package):  # noqa: F811
    return build_part_drawing_model(package, _pt0014(package), practice=dp.PILOT_PROFILE)


def test_outline_holes_and_layers(model, tmp_path):
    out = part_dxf.render_part_dxf(model, tmp_path / "pt.dxf")
    msp = ezdxf.readfile(out).modelspace()
    outline = list(msp.query('LWPOLYLINE[layer=="CUT"]'))
    assert len(outline) == 1
    assert sorted(outline[0].get_points("xy")) == [(0, 0), (0, 250), (350, 0), (350, 250)]
    circles = list(msp.query('CIRCLE[layer=="HOLES"]'))
    assert len(circles) == 4
    assert sorted((c.dxf.center.x, c.dxf.center.y) for c in circles) == [
        (170, 40), (170, 210), (320, 40), (320, 210)]


def test_unreleased_part_carries_status_text(model, tmp_path):
    out = part_dxf.render_part_dxf(model, tmp_path / "pt.dxf")
    texts = [t.dxf.text for t in ezdxf.readfile(out).modelspace().query('TEXT[layer=="STATUS"]')]
    assert any("NOT FOR FABRICATION" in t for t in texts)


def test_refuses_without_established_dimensions(package, tmp_path):  # noqa: F811
    part = _pt0014(package, outline_length_mm=None)
    model = build_part_drawing_model(package, part, practice=dp.PILOT_PROFILE)
    with pytest.raises(ValueError):
        part_dxf.render_part_dxf(model, tmp_path / "x.dxf")


def test_a_part_with_no_established_holes_is_marked_as_a_blank_only(package, tmp_path):  # noqa: F811
    part = _pt0014(package, hole_count=None, hole_centres_mm=None)
    model = build_part_drawing_model(package, part, practice=dp.PILOT_PROFILE)
    msp = ezdxf.readfile(part_dxf.render_part_dxf(model, tmp_path / "b.dxf")).modelspace()
    texts = [t.dxf.text for t in msp.query('TEXT[layer=="STATUS"]')]
    assert not list(msp.query("CIRCLE"))
    assert any("BLANK ONLY, DO NOT CUT" in t for t in texts)
    assert any(t.startswith("OPEN:") and "holes" in t for t in texts)
