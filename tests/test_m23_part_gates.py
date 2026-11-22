"""M2.3 (T3.1) — what a part sheet may show: outline, material, quantity, mark, block reasons.

Uses the real Sarsfield package part SS-PT-0014 with hand-set fields (same fixture the
part-sheet layout test uses), so it needs Python 3.12 (the fixture module does not parse on
3.10).  No database, Storage or network.
"""
from __future__ import annotations

import dataclasses
import datetime
import os

import pytest
from pypdf import PdfReader

from app.cad_engine.drawing_production_engine import build_part_drawing_model
from app.cad_engine.shop_part_sheet import render_shop_part_sheet
from tests.test_real_world_m8_package_model_integration import _build_real

DATE = datetime.date(2026, 11, 23)
PART_ID = "SS-PT-0014"


@pytest.fixture(scope="module")
def package():
    return _build_real()


def _part(package, **changes):
    base = next(p for p in package.parts if p.part_id == PART_ID)
    fields = dict(outline_length_mm=350, outline_width_mm=250, outline_thickness_mm=10,
                  gate_c={"allowed": True}, material_grade=None, quantity=None)
    fields.update(changes)
    return dataclasses.replace(base, **fields)


def _model(package, **changes):
    return build_part_drawing_model(package, _part(package, **changes))


def _render(package, tmp_path, **changes):
    out = tmp_path / "p.pdf"
    render_shop_part_sheet(_model(package, **changes), out, package_id="PKG-M23",
                           project_id="PRJ-M23", issue_date=DATE, general_notes=[])
    return out


def _text(path):
    return " ".join(
        " ".join((page.extract_text() or "") for page in PdfReader(str(path)).pages).split())


# ---- outline: only with the gate and all three dimensions --------------------------------

def test_complete_outline_with_an_open_gate_draws_three_views(package):
    model = _model(package)
    assert model.can_render and [view.kind for view in model.views] == ["FRONT", "SIDE", "PLAN"]


@pytest.mark.parametrize("field", ["outline_length_mm", "outline_width_mm",
                                   "outline_thickness_mm"])
@pytest.mark.parametrize("bad", [None, 0, -5, True, "300", float("nan"), float("inf")])
def test_no_views_unless_every_dimension_is_a_positive_number(package, field, bad):
    assert _model(package, **{field: bad}).views == ()


def test_a_closed_gate_draws_no_views_even_with_a_full_outline(package):
    model = _model(package, gate_c={"allowed": False}, gate_d={"allowed": False})
    assert model.views == () and model.can_render is False


@pytest.mark.parametrize("field", ["outline_length_mm", "outline_thickness_mm"])
@pytest.mark.parametrize("bad", [None, 0, -5, True, "300"])
def test_the_sheet_refuses_a_missing_length_or_thickness(package, tmp_path, field, bad):
    with pytest.raises(ValueError, match="LENGTH, WIDTH and THICKNESS"):
        _render(package, tmp_path, **{field: bad})


@pytest.mark.parametrize("bad", [0, -5, True, "250"])
def test_the_sheet_refuses_an_unusable_width(package, tmp_path, bad):
    with pytest.raises(ValueError):
        _render(package, tmp_path, outline_width_mm=bad)


def test_the_sheet_prints_the_outline_it_was_given_and_nothing_else(package, tmp_path):
    text = _text(_render(package, tmp_path))
    assert "350" in text and "250" in text and "10 PL" in text


# ---- material, quantity and mark ---------------------------------------------------------

def test_absent_material_and_quantity_read_not_established(package, tmp_path):
    text = _text(_render(package, tmp_path))
    assert "MATERIAL NOT ESTABLISHED" in text and "QUANTITY NOT ESTABLISHED" in text


def test_held_material_and_quantity_are_printed(package, tmp_path):
    text = _text(_render(package, tmp_path, material_grade="300", quantity=3))
    assert "MATERIAL 300" in text and "QUANTITY 3" in text


@pytest.mark.parametrize("bad", [None, True, False, 0, -2, "2", 2.0, [2]])
def test_only_a_positive_whole_number_is_a_quantity(package, bad):
    assert _model(package, quantity=bad).quantity is None


def test_a_positive_whole_number_is_kept_as_the_quantity(package):
    assert _model(package, quantity=3).quantity == 3


@pytest.mark.parametrize("bad", [None, "", "   ", 0, True, {"grade": "300"}, ["300"]])
def test_only_a_text_grade_is_a_material(package, bad):
    assert _model(package, material_grade=bad).material is None


def test_a_text_grade_is_kept_without_surrounding_space(package):
    assert _model(package, material_grade="  300 ").material == "300"


@pytest.mark.parametrize("bad", [True, 0, -2])
def test_a_bad_quantity_prints_as_not_established_on_the_sheet(package, tmp_path, bad):
    assert "QUANTITY NOT ESTABLISHED" in _text(_render(package, tmp_path, quantity=bad))


def test_the_fabrication_mark_is_never_assigned_here(package, tmp_path):
    text = _text(_render(package, tmp_path, material_grade="300", quantity=3))
    assert "FABRICATION MARK NOT ASSIGNED" in text


# ---- blocked reasons ---------------------------------------------------------------------

def test_missing_fields_and_conflicts_are_listed_as_blockers(package):
    model = _model(package, missing_fields=("outline_length_mm", "material_grade"),
                   conflicted_fields=("bolt_grade",), gate_c={"allowed": False})
    assert "missing outline_length_mm" in model.blockers
    assert "missing material_grade" in model.blockers
    assert "conflicted bolt_grade" in model.blockers
    assert model.can_render is False


def test_a_blocked_part_has_a_blocking_qa_record_and_no_sheet_views(package):
    model = _model(package, missing_fields=("outline_length_mm",), gate_c={"allowed": False},
                   gate_d={"allowed": False})
    assert model.views == ()
    assert any(item.severity == "BLOCKING" for item in model.qa)


def test_nothing_is_added_to_an_open_gate_part_without_blockers(package):
    model = _model(package, missing_fields=(), conflicted_fields=())
    assert model.blockers == ()
