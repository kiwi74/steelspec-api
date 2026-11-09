"""SHOP MATERIAL LIST — the readable summary on a single-member fabrication sheet.

WHAT THIS PROVES
================
`app.drawing_generator.material_list` builds one row per member (mark, section, grade, length,
quantity, unit weight, total weight) with the unit weight taken ONLY from the section catalogue's
own `weight_per_metre` (kg/m); and the single-member PDF gains a SHOP MATERIAL LIST block that is
PLACED SAFELY or REFUSED — never clipped, never drawn over a view, never given an invented weight.

ON GENUINE SOURCE EVIDENCE: the PL028 row is the Selby Square C1136 member (`250X12FL`, grade 300,
155 mm, qty 1) whose source material list prints a rounded 3.7 kg. 250X12FL's catalogue unit weight
is 23.6 kg/m, so 23.6 × 0.155 × 1 = 3.658 kg rounds to 3.7 — checked here against the source's own
figure, never against the draughtsperson's output.

OFFLINE: local catalogue, in-memory geometry, temporary output paths only. No database, no network.
"""
from __future__ import annotations

import datetime
import os

os.environ.setdefault("SUPABASE_URL", "https://material-list.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "material-list-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.cad_engine.interface import ValidatedSteelMember, generate_geometry  # noqa: E402
from app.drawing_generator.errors import DrawingValidationError  # noqa: E402
from app.drawing_generator.interface import generate_fabrication_drawing_pdf  # noqa: E402
from app.drawing_generator.material_list import (  # noqa: E402
    MaterialListRow,
    format_total_weight,
    format_unit_weight,
    material_list_row,
    total_weight_kg,
    unit_weight_kg_per_m,
)
from app.engineering_data.section_catalogue import CatalogueMatcher  # noqa: E402

PLATE_ROW = CatalogueMatcher().match("250X12FL")
SHEET_DATE = datetime.date(2018, 10, 10)


def _geometry(*, length_mm: float = 155.0, section: str = "250X12FL"):
    member = ValidatedSteelMember(
        mark="PL028", section=section, length_mm=length_mm, material="300", orientation=None,
        connection_refs=[], source_refs=[], validation_status="approved",
        section_properties=CatalogueMatcher().match(section))
    return generate_geometry(member)


def _sheet_text(tmp_path, *, quantity=1, section_properties=PLATE_ROW, length_mm=155.0):
    out = tmp_path / "sheet.pdf"
    generate_fabrication_drawing_pdf(
        _geometry(length_mm=length_mm), out, quantity=quantity, material="300", revision="A",
        date=SHEET_DATE, section_properties=section_properties)
    return " ".join((PdfReader(str(out)).pages[0].extract_text() or "").split())


# ======================================================================================
# 1. The pure row model.
# ======================================================================================
class TestTheRowModel:
    def test_the_source_row_catalogue_weight_is_23_6_kg_per_m(self):
        assert PLATE_ROW and PLATE_ROW["name"] == "250X12FL"
        assert unit_weight_kg_per_m(PLATE_ROW) == 23.6

    def test_total_weight_is_unit_weight_times_metres_times_quantity(self):
        assert total_weight_kg(23.6, 155.0, 1) == pytest.approx(3.658, abs=1e-6)
        assert total_weight_kg(23.6, 155.0, 4) == pytest.approx(14.632, abs=1e-6)

    def test_a_missing_unit_weight_is_absent_not_invented(self):
        assert unit_weight_kg_per_m(None) is None
        assert unit_weight_kg_per_m({}) is None                      # no weight_per_metre key
        assert unit_weight_kg_per_m({"weight_per_metre": None}) is None
        row = material_list_row(mark="M1", section="X", grade="300", length_mm=1000.0, quantity=1,
                                section_properties={})
        assert row.unit_weight_kg_per_m is None and row.total_weight_kg is None

    def test_the_live_evidence_key_is_never_substituted(self):
        """`live_catalogue_weight_per_metre` is recorded EVIDENCE, not a unit weight."""
        assert unit_weight_kg_per_m({"live_catalogue_weight_per_metre": 8.33}) is None

    @pytest.mark.parametrize("bad", [-1.0, 0.0, float("nan"), float("inf"), "23.6", True, [23.6]])
    def test_a_malformed_unit_weight_is_refused(self, bad):
        with pytest.raises(ValueError):
            unit_weight_kg_per_m({"weight_per_metre": bad})

    def test_a_malformed_unit_weight_refuses_the_row(self):
        with pytest.raises(ValueError):
            material_list_row(mark="M1", section="X", grade="300", length_mm=1000.0, quantity=1,
                              section_properties={"weight_per_metre": -1})

    @pytest.mark.parametrize("override", [
        {"mark": "  "}, {"section": ""}, {"length_mm": 0.0}, {"length_mm": -5.0},
        {"length_mm": float("nan")}, {"quantity": 0}, {"quantity": 1.5}, {"quantity": True},
    ])
    def test_malformed_row_inputs_are_refused(self, override):
        fields = dict(mark="M1", section="X", grade="300", length_mm=1000.0, quantity=1,
                      section_properties={})
        fields.update(override)
        with pytest.raises(ValueError):
            material_list_row(**fields)

    def test_grade_defaults_to_not_specified_when_absent(self):
        row = material_list_row(mark="M1", section="X", grade=None, length_mm=1000.0, quantity=1,
                                section_properties={})
        assert isinstance(row, MaterialListRow) and row.grade == "NOT SPECIFIED"

    def test_the_formatters_state_an_absence_rather_than_a_number(self):
        assert format_unit_weight(None) == "NOT STATED" and format_total_weight(None) == "NOT STATED"
        assert format_unit_weight(23.6) == "23.6" and format_total_weight(3.658) == "3.7"


# ======================================================================================
# 2. The printed sheet.
# ======================================================================================
class TestThePrintedSheet:
    def test_the_pl028_row_matches_the_source(self, tmp_path):
        text = _sheet_text(tmp_path)
        assert "SHOP MATERIAL LIST" in text
        for expected in ("PL028", "250X12FL", "300", "155", "kg/m", "TOTAL kg"):
            assert expected in text, expected
        # the SOURCE's own rounded weight (Selby C1136 material list: '... 0.09 3.7')
        assert "3.7" in text
        assert "23.6" in text                       # the catalogue's unit weight, printed

    def test_quantity_greater_than_one_scales_the_total(self, tmp_path):
        assert "14.6" in _sheet_text(tmp_path, quantity=4)      # 23.6 × 0.155 × 4 = 14.632

    def test_a_missing_catalogue_weight_prints_not_stated(self, tmp_path):
        text = _sheet_text(tmp_path, section_properties={})
        assert "SHOP MATERIAL LIST" in text
        assert "NOT STATED" in text                 # no invented number

    def test_an_invalid_catalogue_weight_refuses_the_sheet(self, tmp_path):
        with pytest.raises(ValueError):
            _sheet_text(tmp_path, section_properties={"weight_per_metre": -1})

    def test_a_long_member_still_places_the_list_below_the_elevation(self, tmp_path):
        """A long member's elevation grows RIGHT, above the list's column but not into it — the
        list is anchored below it, so the sheet is still produced rather than refused."""
        text = _sheet_text(tmp_path, length_mm=6000.0)
        assert "SHOP MATERIAL LIST" in text
        assert "141.6" in text                      # 23.6 kg/m × 6.0 m × 1 = 141.6 kg

    def test_a_list_too_tall_to_fit_above_the_detail_column_is_refused(self):
        from app.drawing_generator import pdf_builder

        row = material_list_row(mark="M1", section="X", grade="300", length_mm=1000.0,
                                quantity=1, section_properties={})
        with pytest.raises(DrawingValidationError, match="does not fit"):
            pdf_builder._material_list_rect([row] * 12, elevation_rect=(0, 0, 0, 0),
                                            title_block_rect=(0, 0, 0, 0))

    def test_a_list_that_would_overlap_the_title_block_is_refused(self):
        from app.drawing_generator import pdf_builder

        row = material_list_row(mark="M1", section="X", grade="300", length_mm=1000.0,
                                quantity=1, section_properties={})
        with pytest.raises(DrawingValidationError, match="title block"):
            pdf_builder._material_list_rect(
                [row], elevation_rect=(0, 0, 0, 0), title_block_rect=(264, 200, 404, 250))

    def test_a_list_that_would_overlap_the_elevation_is_refused(self):
        from app.drawing_generator import pdf_builder

        row = material_list_row(mark="M1", section="X", grade="300", length_mm=1000.0,
                                quantity=1, section_properties={})
        with pytest.raises(DrawingValidationError, match="elevation"):
            pdf_builder._material_list_rect(
                [row], elevation_rect=(16, 214, 320, 260), title_block_rect=(0, 0, 0, 0))

    def test_no_list_is_drawn_without_a_catalogue_row(self, tmp_path):
        """Existing callers (no section_properties) keep exactly the sheet they always had."""
        out = tmp_path / "bare.pdf"
        generate_fabrication_drawing_pdf(_geometry(), out, quantity=1, material="300", revision="A",
                                         date=SHEET_DATE)
        text = " ".join((PdfReader(str(out)).pages[0].extract_text() or "").split())
        assert "SHOP MATERIAL LIST" not in text

    def test_the_sheet_still_carries_no_status_or_approval_claim(self, tmp_path):
        text = _sheet_text(tmp_path)
        for forbidden in ("STATUS", "APPROVED", "ISSUE"):
            assert forbidden not in text.upper(), forbidden
