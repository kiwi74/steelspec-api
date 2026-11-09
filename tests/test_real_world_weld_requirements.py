"""J63F1 — THE WELD REQUIREMENT on genuine source evidence, and its refusals.

WHAT THIS PROVES
================
`app.cad_engine.weld_requirements.WeldRequirement` records a weld a source states — its type,
size, treatment and the source it was read from — and REFUSES a record that does not hold
together. The motivating case is Selby Square `C1136`, sheet `008`, whose notes block reads,
verbatim,

    ALL WELDS 6 mm FWAR UNO

read as a fillet weld, 6 mm, all round, as a default.

WHAT THIS DOES NOT CLAIM
========================
This record is a REQUIREMENT, not a located weld. It carries no location, length, extent,
coordinate or joint/face reference, and the field-set test below asserts that structurally —
so the module cannot be over-read as having placed a weld. The plausible fillet bounds are the
ones `app.validation.extraction_field_rules` already defines; this file asserts the record
REUSES them rather than restating a second copy.
"""
from __future__ import annotations

import dataclasses

import pytest

from app.cad_engine.weld_requirements import (
    MAX_WELD_SIZE_MM,
    MIN_WELD_SIZE_MM,
    SUPPORTED_WELD_TYPES,
    WELD_TYPE_FILLET,
    WeldRequirement,
    validate_weld_requirement,
)
from app.validation.extraction_field_rules import _MAX_WELD_MM, _MIN_WELD_MM

#: The source's own wording, and the sheet it came from — the genuine sheet-008 note.
SHEET_NOTE = "ALL WELDS 6 mm FWAR UNO"
SOURCE_DRAWING = "Selby Square C1136"
SOURCE_PAGE = 8
SOURCE_NOTES_BLOCK = "Selby Square C1136 sheet 008, notes block"


def _valid(**overrides) -> dict:
    """The genuine requirement, with any field overridden for a refusal case."""
    fields = dict(
        weld_type="fillet", size_mm=6.0, all_round=True, default_scope=True,
        source_drawing=SOURCE_DRAWING, source_page=SOURCE_PAGE,
        source_notes_block=SOURCE_NOTES_BLOCK,
    )
    fields.update(overrides)
    return fields


# ======================================================================================
# 1. The genuine, source-backed requirement.
# ======================================================================================
class TestTheGenuineRequirement:
    def test_the_sheet_note_reads_as_a_fillet_weld_6mm_all_round_default(self):
        requirement = WeldRequirement(**_valid())
        assert requirement.weld_type == WELD_TYPE_FILLET
        assert requirement.size_mm == 6.0
        assert requirement.all_round is True          # FWAR
        assert requirement.default_scope is True      # UNO
        assert requirement.source_drawing == SOURCE_DRAWING
        assert requirement.source_page == SOURCE_PAGE
        # the note's own words ARE the fields: `6 mm` -> size, FWAR -> fillet all round,
        # UNO -> default scope; `source_notes_block` names where the note was read from.
        assert "6 mm" in SHEET_NOTE and "FWAR" in SHEET_NOTE and "UNO" in SHEET_NOTE
        assert requirement.source_notes_block == SOURCE_NOTES_BLOCK

    def test_the_validator_accepts_it(self):
        validate_weld_requirement(**_valid())         # does not raise

    def test_fillet_is_the_only_supported_type_today(self):
        assert SUPPORTED_WELD_TYPES == (WELD_TYPE_FILLET,)

    def test_the_bounds_are_reused_not_restated(self):
        assert MIN_WELD_SIZE_MM == _MIN_WELD_MM
        assert MAX_WELD_SIZE_MM == _MAX_WELD_MM


# ======================================================================================
# 2. The refusals — every one a ValueError.
# ======================================================================================
class TestTheRefusals:
    @pytest.mark.parametrize("weld_type", ["butt", "FILLET", "", "  ", None, 6])
    def test_an_unsupported_or_empty_type_is_refused(self, weld_type):
        with pytest.raises(ValueError):
            validate_weld_requirement(**_valid(weld_type=weld_type))

    @pytest.mark.parametrize("size_mm", [0, -1, -0.5, True, False, None, "6", float("nan"),
                                         float("inf"), float("-inf")])
    def test_a_size_that_is_not_a_real_positive_number_is_refused(self, size_mm):
        with pytest.raises(ValueError):
            validate_weld_requirement(**_valid(size_mm=size_mm))

    @pytest.mark.parametrize("size_mm", [2.9, 20.1, 120])
    def test_a_size_outside_the_plausible_fillet_range_is_refused(self, size_mm):
        with pytest.raises(ValueError):
            validate_weld_requirement(**_valid(size_mm=size_mm))

    @pytest.mark.parametrize("size_mm", [3, 6, 20])
    def test_a_size_on_the_bounds_is_accepted(self, size_mm):
        validate_weld_requirement(**_valid(size_mm=size_mm))   # does not raise

    def test_a_requirement_with_no_named_source_is_refused(self):
        with pytest.raises(ValueError):
            validate_weld_requirement(**_valid(
                source_drawing=None, source_page=None, source_notes_block=None))
        with pytest.raises(ValueError):
            # whitespace-only is not a source
            validate_weld_requirement(**_valid(
                source_drawing="   ", source_page=None, source_notes_block=None))

    def test_a_page_named_without_a_drawing_is_refused(self):
        with pytest.raises(ValueError):
            validate_weld_requirement(**_valid(source_drawing=None, source_notes_block=None))

    @pytest.mark.parametrize("source_page", [0, -1, True, "8"])
    def test_an_invalid_source_page_is_refused(self, source_page):
        with pytest.raises(ValueError):
            validate_weld_requirement(**_valid(source_page=source_page))

    @pytest.mark.parametrize("flag", ["yes", 1, 0, None])
    def test_a_non_boolean_treatment_flag_is_refused(self, flag):
        with pytest.raises(ValueError):
            validate_weld_requirement(**_valid(all_round=flag))
        with pytest.raises(ValueError):
            validate_weld_requirement(**_valid(default_scope=flag))

    def test_a_notes_block_alone_is_a_sufficient_source(self):
        # A requirement read from a notes block names the block; no drawing is required.
        validate_weld_requirement(**_valid(
            source_drawing=None, source_page=None, source_notes_block=SOURCE_NOTES_BLOCK))


# ======================================================================================
# 3. The record's shape — frozen, and without any notion of WHERE the weld is.
# ======================================================================================
class TestTheRecordShape:
    def test_the_record_is_frozen(self):
        requirement = WeldRequirement(**_valid())
        with pytest.raises(dataclasses.FrozenInstanceError):
            requirement.size_mm = 8.0            # type: ignore[misc]

    def test_the_record_carries_no_location_extent_or_joint_field(self):
        names = {field.name for field in dataclasses.fields(WeldRequirement)}
        assert names == {
            "weld_type", "size_mm", "all_round", "default_scope",
            "source_drawing", "source_page", "source_notes_block",
        }
        forbidden = {
            "location", "length", "length_mm", "extent", "start", "end", "position",
            "x", "y", "z", "coordinate", "coordinates", "joint", "joint_id", "face",
            "face_reference", "member_mark", "surface_reference",
        }
        assert names & forbidden == set()
