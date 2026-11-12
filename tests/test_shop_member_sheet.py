"""Tests for the opt-in shop-style member sheet (no change to default outputs)."""
from __future__ import annotations

import datetime
import os

import pytest

os.environ.setdefault("SUPABASE_URL", "https://practice.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "practice-placeholder-not-a-credential")

from app.cad_engine import shop_member_sheet as sheet  # noqa: E402
from app.cad_engine.drawing_production_engine import (  # noqa: E402
    _section_profile,
    build_member_drawing_model,
)
from tests.test_real_world_m8_package_model_integration import _build_real  # noqa: E402

DATE = datetime.date(2026, 11, 9)


@pytest.fixture(scope="module")
def package():
    return _build_real()


def _model(package, mark):
    member = next(m for m in package.members if m.source_mark == mark)
    return build_member_drawing_model(package, member)


def test_profile_completeness_check():
    assert sheet.profile_is_complete(_section_profile("200PFC")[0])
    assert not sheet.profile_is_complete(_section_profile("200UB30")[0])  # no dimensions
    assert not sheet.profile_is_complete(None)


def test_status_keeps_review_banner_while_length_is_missing(package):
    assert sheet.member_issue_status(_model(package, "B7")) == sheet.BANNER_INCOMPLETE


def test_member_without_length_renders_symbolic_and_never_invents_one(package, tmp_path):
    model = _model(package, "B7")
    assert model.length_mm is None
    out = tmp_path / "b7.pdf"
    sheet.render_shop_member_sheet(
        model, out, package_id="PKG", project_id="PRJ", issue_date=DATE,
        profile=_section_profile(model.section)[0])
    data = out.read_bytes()
    assert data.startswith(b"%PDF")
    for text in (b"LENGTH NOT ESTABLISHED", b"NOT TO SCALE", b"TABLE B", b"TABLE C",
                 b"NOT FOR FABRICATION", b"END VIEW"):
        assert text in data


def test_unresolved_profile_is_not_drawn(package, tmp_path):
    model = _model(package, "B2")  # 200UB30: catalogue has no dimensions
    out = tmp_path / "b2.pdf"
    sheet.render_shop_member_sheet(
        model, out, package_id="PKG", project_id="PRJ", issue_date=DATE,
        profile=_section_profile(model.section)[0])
    assert b"SECTION PROFILE NOT RESOLVED" in out.read_bytes()


def test_member_with_no_section_still_renders(package, tmp_path):
    model = _model(package, "B1")
    out = tmp_path / "b1.pdf"
    sheet.render_shop_member_sheet(model, out, package_id="PKG", project_id="PRJ",
                                   issue_date=DATE)
    assert b"SECTION NOT ESTABLISHED" in out.read_bytes()


def test_established_length_is_drawn_to_scale_and_dimensioned(package, tmp_path):
    import dataclasses
    model = dataclasses.replace(_model(package, "B7"), length_mm=3600.0)
    out = tmp_path / "b7_len.pdf"
    sheet.render_shop_member_sheet(
        model, out, package_id="PKG", project_id="PRJ", issue_date=DATE,
        profile=_section_profile(model.section)[0])
    data = out.read_bytes()
    assert b"3600" in data and b"SCALE 1:50" in data


_SCALED = {"length_mm": 5911.0, "tolerance_mm": 60, "confidence": "HIGH",
           "source": "S102 ROOF FRAMING PLAN AGAINST THE GRID (SARSFIELD MEMBER POSITION REGISTER)"}


def test_scaled_length_is_drawn_bracketed_flagged_and_keeps_banner(package, tmp_path):
    model = _model(package, "B7")
    out = tmp_path / "b7_scaled.pdf"
    sheet.render_shop_member_sheet(
        model, out, package_id="PKG", project_id="PRJ", issue_date=DATE,
        profile=_section_profile(model.section)[0], scaled_length=_SCALED)
    data = out.read_bytes()
    assert b"~5911" in data  # drawn inside brackets by _dim_h(bracket=True)
    assert b"SCALED_UNCONFIRMED" in data
    assert b"NOT PRINTED, NOT CONFIRMED" in data
    assert b"SCALE 1:50" in data
    assert b"NOT FOR FABRICATION" in data  # em dash is cp1252-encoded in the PDF
    assert sheet.member_issue_status(model, _SCALED) == sheet.BANNER_INCOMPLETE


def test_established_length_beats_scaled_length(package, tmp_path):
    import dataclasses
    model = dataclasses.replace(_model(package, "B7"), length_mm=3600.0)
    out = tmp_path / "b7_both.pdf"
    sheet.render_shop_member_sheet(
        model, out, package_id="PKG", project_id="PRJ", issue_date=DATE,
        profile=_section_profile(model.section)[0], scaled_length=_SCALED)
    data = out.read_bytes()
    assert b"3600" in data and b"5911" not in data and b"SCALED_UNCONFIRMED" not in data


def test_scaled_length_must_be_positive_number(package, tmp_path):
    model = _model(package, "B7")
    for bad in ({"length_mm": 0}, {"length_mm": -5}, {"length_mm": "5911"}, {"length_mm": True}):
        with pytest.raises(ValueError):
            sheet.render_shop_member_sheet(
                model, tmp_path / "bad.pdf", package_id="PKG", project_id="PRJ",
                issue_date=DATE, scaled_length=bad)


def test_default_member_sheet_unchanged_without_scaled_length(package, tmp_path):
    model = _model(package, "B7")
    a, b = tmp_path / "a.pdf", tmp_path / "b.pdf"
    kw = dict(package_id="PKG", project_id="PRJ", issue_date=DATE,
              profile=_section_profile(model.section)[0])
    sheet.render_shop_member_sheet(model, a, **kw)
    sheet.render_shop_member_sheet(model, b, scaled_length=None, **kw)
    assert a.read_bytes().split(b"trailer")[0] == b.read_bytes().split(b"trailer")[0]


def test_designation_assumption_is_listed_in_table_a_and_notes(package, tmp_path):
    from app.cad_engine.section_designation_practice import (
        PRACTICE_PROFILE_R11,
        resolve_section_designation,
    )
    model = _model(package, "B7")
    res = resolve_section_designation(model.section, PRACTICE_PROFILE_R11)
    assert res.is_assumption
    out = tmp_path / "b7_r2.pdf"
    sheet.render_shop_member_sheet(
        model, out, package_id="PKG", project_id="PRJ", issue_date=DATE,
        profile=_section_profile(model.section)[0], section_resolution=res)
    data = out.read_bytes()
    assert b"TABLE A" in data and b"R11 ASSUMED" in data and b"200X75PFC" in data
    assert b"CONFIRM AT ENGINEER APPROVAL" in data
    assert b"NOT FOR FABRICATION" in data


def test_exact_or_unresolved_designation_adds_no_table_a(package, tmp_path):
    from app.cad_engine.section_designation_practice import (
        PRACTICE_PROFILE_R11,
        resolve_section_designation,
    )
    model = _model(package, "B7")
    for printed in ("200X75PFC", "250x250x8 SHS"):
        res = resolve_section_designation(printed, PRACTICE_PROFILE_R11)
        out = tmp_path / f"{printed}.pdf"
        sheet.render_shop_member_sheet(
            model, out, package_id="PKG", project_id="PRJ", issue_date=DATE,
            profile=_section_profile(model.section)[0], section_resolution=res)
        assert b"TABLE A" not in out.read_bytes()


def test_shared_title_block_and_tables_do_not_truncate(package, tmp_path):
    import dataclasses
    model = dataclasses.replace(_model(package, "B7"), length_mm=3600.0)
    ends = {
        "start": {"type": "TIMBER_FRAMING", "basis": "PRINTED_DETAIL", "deduction_mm": 10},
        "end": {"type": "END_PLATE_TO_SHS_FACE", "basis": "PRINTED_DETAIL", "deduction_mm": 10},
        "grid_length_mm": 3600, "cut_length_mm": 3580, "arithmetic": "3600 - 10 - 10",
        "reason": "",
    }
    end_bolts = [{"side": "START", "end_type": "TIMBER_FRAMING", "detail": "35/S102",
                  "group": "2-M12 8.8/S", "hole": "NOT ESTABLISHED"}]
    out = tmp_path / "member-layout.pdf"
    sheet.render_shop_member_sheet(
        model, out, package_id="PKG", project_id="PRJ", issue_date=DATE,
        profile=_section_profile(model.section)[0], ends=ends, end_bolts=end_bolts,
        general_notes=[("ALL STEELWORK HOT DIP GALVANISED", "S001 general note 3")])
    data = out.read_bytes()
    for text in (b"STEELSPEC", b"MEMBER SHOP DRAWING", b"PROJECT", b"DRAWING NO.",
                 b"APPROVAL", b"NOT APPROVED", b"TABLE E", b"START"):
        assert text in data
    assert b"TABLE CONTINUED" not in data
