"""M2.3 (T3.1) — plate cutting list status and reasons.

Light harness: duck-typed parts, so no database, Storage or network. A plate is never
marked complete unless length, width, thickness, grade and quantity are all held.
"""
from __future__ import annotations

import datetime
import os
from types import SimpleNamespace

os.environ.setdefault("SUPABASE_URL", "https://m23-plates.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m23-plates-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.cad_engine import shop_connection_schedules as sc  # noqa: E402
from app.cad_engine.drawing_production_engine import (  # noqa: E402
    PLATE_OUTLINE_NOT_ESTABLISHED as ENGINE_PLACEHOLDER,
)

KW = dict(package_id="PKG", project_id="PRJ", issue_date=datetime.date(2026, 11, 21))


def _part(part_id="SS-PT-9001", *, t=12, w=150, l=300, grade="300PLUS", qty=2,
          conflicted=(), plate_type="end plate"):
    return SimpleNamespace(
        part_id=part_id, plate_type=plate_type, kind="plate",
        detail_reference="25/S101", outline_thickness_mm=t, outline_width_mm=w,
        outline_length_mm=l, material_grade=grade, quantity=qty,
        conflicted_fields=conflicted)


def _rows(*parts):
    return sc.build_plate_rows(SimpleNamespace(parts=tuple(parts)))


def test_placeholder_wording_is_the_same_on_connection_sheet_and_schedule():
    assert sc.PLATE_OUTLINE_NOT_ESTABLISHED == ENGINE_PLACEHOLDER


def test_fully_held_plate_is_complete_with_no_reasons():
    row = _rows(_part())[0]
    assert row["status"] == sc.STATUS_PLATE_COMPLETE
    assert row["missing"] == () and row["conflicted"] == ()
    assert row["mass_kg"] is not None


@pytest.mark.parametrize("field,name", [
    ({"t": None}, "THICKNESS"), ({"w": None}, "WIDTH"), ({"l": None}, "LENGTH"),
    ({"grade": None}, "GRADE"), ({"qty": None}, "QUANTITY"),
    ({"grade": "  "}, "GRADE"), ({"qty": 0}, "QUANTITY"), ({"l": 0}, "LENGTH"),
    ({"w": -3}, "WIDTH"), ({"qty": True}, "QUANTITY"), ({"t": "12"}, "THICKNESS"),
])
def test_one_missing_item_makes_the_plate_incomplete_and_names_it(field, name):
    row = _rows(_part(**field))[0]
    assert row["status"] == sc.STATUS_PLATE_INCOMPLETE
    assert row["missing"] == (name,)


def test_several_missing_items_are_all_named_in_order():
    row = _rows(_part(t=None, l=None, grade=None, qty=None))[0]
    assert row["missing"] == ("LENGTH", "THICKNESS", "GRADE", "QUANTITY")


def test_conflicting_evidence_makes_the_plate_incomplete_even_when_all_held():
    row = _rows(_part(conflicted=("bolt_grade",)))[0]
    assert row["status"] == sc.STATUS_PLATE_INCOMPLETE
    assert row["conflicted"] == ("bolt_grade",)
    assert row["missing"] == ()


def test_values_are_never_filled_in():
    row = _rows(_part(l=None, grade=None, qty=None))[0]
    assert row["length"] == sc.NOT_ESTABLISHED
    assert row["grade"] == sc.NOT_ESTABLISHED
    assert row["quantity"] is None
    assert row["mass_kg"] is None


def test_remarks_state_each_reason_and_the_outline_placeholder():
    cells = sc._plate_cells(_rows(_part(l=None, grade=None, qty=None,
                                        conflicted=("quantity",)))[0])
    remarks = cells[-1]
    assert f"{sc.PLATE_OUTLINE_NOT_ESTABLISHED} (LENGTH)" in remarks
    assert "GRADE NOT ESTABLISHED" in remarks
    assert "QUANTITY NOT ESTABLISHED" in remarks
    assert "CONFLICTING EVIDENCE: quantity" in remarks
    assert "MASS NOT DERIVED" in remarks


def test_complete_plate_has_empty_remarks():
    assert sc._plate_cells(_rows(_part())[0])[-1] == ""


def test_grade_only_missing_does_not_claim_the_outline_is_missing():
    remarks = sc._plate_cells(_rows(_part(grade=None))[0])[-1]
    assert remarks == "GRADE NOT ESTABLISHED"


def test_rows_without_the_new_keys_still_render_old_remarks():
    row = _rows(_part(l=None))[0]
    for key in ("missing", "conflicted", "status"):
        row.pop(key)
    assert sc._plate_cells(row)[-1] == "MASS NOT DERIVED: A DIMENSION IS NOT ESTABLISHED"


def test_rendered_schedule_carries_the_reasons(tmp_path):
    out = tmp_path / "s.pdf"
    sc.render_connection_schedules(
        out, bolt_rows=[], weld_rows=[],
        plate_rows=_rows(_part(l=None, grade=None)), **KW)
    text = "\n".join(page.extract_text() for page in PdfReader(str(out)).pages)
    assert "PLATE OUTLINE NOT ESTABLISHED" in text
    assert "GRADE NOT ESTABLISHED" in text
    assert "NOT FOR FABRICATION" in text


def test_part_with_no_conflicted_attribute_is_handled():
    part = _part()
    del part.conflicted_fields
    assert _rows(part)[0]["conflicted"] == ()


def test_complete_and_incomplete_labels_differ_and_are_plain_text():
    assert sc.STATUS_PLATE_COMPLETE != sc.STATUS_PLATE_INCOMPLETE
    assert _rows(_part(l=None))[0]["status"] == "INCOMPLETE"
    assert _rows(_part())[0]["status"] == "OUTLINE, GRADE AND QUANTITY HELD"
