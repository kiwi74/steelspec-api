"""MILESTONE 11 — THE SHARED DRAFTING STANDARD IS IN FORCE.

These tests pin the presentation layer without re-testing engineering content:

  * the shared style tokens are the single source of the fonts/line weights/dimension rules;
  * a long title-block value is fitted inside its own cell rather than crossing into a
    neighbouring cell (the Sarsfield drawing-number defect);
  * rendering is byte-deterministic for the same inputs;
  * the representative engineering values, material rows, source citations and the Selby
    PL018 UNVERIFIED marker survive the presentation changes unchanged.

Layout/collision regressions are covered by the existing drawing, label-layout and package
suites; this file adds the measurable style-specific boundaries.
"""
from __future__ import annotations

import os
from io import BytesIO
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://drafting-style.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "drafting-style-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402
from reportlab.pdfbase.pdfmetrics import stringWidth  # noqa: E402

from app.drawing_generator import drafting_style  # noqa: E402
from app.drawing_generator import pdf_builder as pb  # noqa: E402
from app.drawing_generator.selby_005_assembly_views import (  # noqa: E402
    build_selby_005_views,
)


def _text(data: bytes) -> str:
    return " ".join(
        "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(data)).pages).split())


def test_the_shared_style_tokens_are_the_single_source():
    style = drafting_style.DEFAULT_STYLE
    assert pb.FONT_SHEET_TITLE == style.type.sheet_title
    assert pb.FONT_VIEW_TITLE == style.type.view_title
    assert pb.FONT_DIM_TEXT == style.type.dimension
    assert pb.FONT_INFO_LABEL == style.type.info
    assert pb.FONT_TB_LABEL == style.type.table_label
    assert pb.FONT_TB_VALUE == style.type.table_value
    assert pb.LW_OBJECT == style.lines.object
    assert pb.LW_BORDER_OUTER == style.lines.border_outer
    assert pb.LW_HEAVY_RULE == style.lines.heavy_rule
    assert pb.DIM_ARROW_LENGTH_MM == style.dimensions.arrow_length
    assert pb.DIM_ARROW_MIN_MM == style.dimensions.arrow_min_length


def test_legibility_floors_hold():
    # Measurable lower bounds for the shared drafting hierarchy; these are presentation
    # floors, not engineering tolerances.
    assert pb.FONT_DIM_TEXT[1] >= 7.0
    assert pb.FONT_INFO_LABEL[1] >= 6.5
    assert pb.FONT_TB_LABEL[1] >= 5.0
    assert pb.FONT_TB_VALUE[1] >= 8.0


def test_a_long_title_block_value_is_fitted_inside_its_cell():
    value = "FAB-CONN-SARSFIELD-002-VIEW-BB"
    col_w = 44.0
    font_name, size = pb._fit_value_font(value, col_w)
    available_pt = (col_w - 4.0) * 72 / 25.4
    assert stringWidth(value, font_name, size) <= available_pt + 1e-9
    # A short value keeps the base style untouched.
    assert pb._fit_value_font("A", col_w) == pb.FONT_TB_VALUE


@pytest.fixture(scope="module")
def sarsfield_package(tmp_path_factory):
    from tests.test_real_world_sarsfield_002_package import _build

    return _build(tmp_path_factory.mktemp("drafting-style-sarsfield"))


def test_rendering_is_byte_deterministic(tmp_path):
    from tests.test_real_world_sarsfield_002_package import _build

    first = _build(tmp_path / "first")
    second = _build(tmp_path / "second")
    first_pdf = next(item.source_bytes for item in first.package.items
                     if item.artifact_kind is None)
    second_pdf = next(item.source_bytes for item in second.package.items
                      if item.artifact_kind is None)
    assert first_pdf == second_pdf


def test_engineering_values_and_material_rows_are_unchanged(sarsfield_package):
    package = sarsfield_package.package
    connection = next(item for item in package.items if item.artifact_kind is None)
    text = _text(connection.source_bytes)
    for needle in ("PLATE: 250 × 210 × 10 mm", "HOLES: 4 × Ø22",
                   "PATTERN: 70 H × 70 V", "2296", "89x6.0SHS", "250X10FL",
                   "2286 mm", "210 mm",
                   "ALL WELDS 6 mm CONT. F.W. (SP E48XX)UNO",
                   "TOTAL WEIGHT 38.9 kg.", "STEEL GRADE 450"):
        assert needle in text, needle
    part = next(item for item in package.items
                if (item.piece_mark or "").upper() == "PL001")
    part_text = _text(part.source_bytes)
    for needle in ("PLATE: 250 × 210 × 10 mm", "HOLES: 4 × Ø22",
                   "PATTERN: 70 H × 70 V", "PL001", "250X10FL", "210 mm", "300+"):
        assert needle in part_text, needle


def test_selby_engineering_values_and_unverified_marker_are_unchanged():
    views = {view.source_view: view for view in build_selby_005_views()}
    overall = _text(views["OVERALL ELEVATION"].pdf_bytes)
    for needle in ("4455", "562", "5137 OVERALL", "5017", "304.0 X 165.0"):
        assert needle in overall, needle
    section = _text(views["SECTION C-C"].pdf_bytes)
    for needle in ("304", "165", "81", "66", "15",
                   "PL018 SECTION REPRESENTATION: UNVERIFIED",
                   "2 X 18 HOLES (VIEW B-B): 96|140|62 / 298; 31|129 / 160"):
        assert needle in section, needle
