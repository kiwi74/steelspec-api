"""Tests for practice rule R11 (section designation shorthand); defaults unchanged."""
from __future__ import annotations

import pytest

from app.cad_engine import section_designation_practice as sd
from app.cad_engine.detailer_practice import (
    CONFIRM_TEXT,
    PILOT_PROFILE,
    STATUS_ASSUMED,
    PracticeProfile,
)

P = sd.PRACTICE_PROFILE_R11


def test_nothing_happens_without_a_profile_that_enables_r2():
    assert sd.resolve_section_designation("200UB30", None) is None
    assert sd.resolve_section_designation("200UB30", PILOT_PROFILE) is None  # R1 only
    assert sd.resolve_section_designation("200UB30", PracticeProfile("x", frozenset())) is None


@pytest.mark.parametrize("printed,resolved", [
    ("200UB30", "200UB29.8"),
    ("150UB18", "150UB18.0"),
    ("250UB31", "250UB31.4"),
    ("230PFC", "230X75PFC"),
    ("250PFC", "250X90PFC"),
    ("200PFC", "200X75PFC"),
])
def test_sarsfield_shorthand_resolves_as_a_flagged_assumption(printed, resolved):
    r = sd.resolve_section_designation(printed, P)
    assert r.resolved == resolved
    assert r.status == STATUS_ASSUMED and r.is_assumption
    assert r.rule_id == "R11" and r.source_citation and r.review_requirement == CONFIRM_TEXT
    assert "READ AS" in r.note_text() and "CONFIRM AT ENGINEER APPROVAL" in r.note_text()


def test_exact_designation_is_not_an_assumption():
    r = sd.resolve_section_designation("200UB29.8", P)
    assert r.status == sd.STATUS_EXACT and not r.is_assumption
    assert r.resolved == "200UB29.8" and r.rule_id is None


def test_local_catalogue_key_is_offered_where_it_differs():
    assert sd.resolve_section_designation("200PFC", P).catalogue_key == "200X75PFC"
    assert sd.resolve_section_designation("230PFC", P).catalogue_key == "230X75PFC"
    assert sd.resolve_section_designation("200UB30", P).catalogue_key == "200UB29.8"


@pytest.mark.parametrize("text", ["200 UB 30", "200ub30", " 200-UB-30 ", "200_UB30"])
def test_formatting_variants_resolve_the_same(text):
    assert sd.resolve_section_designation(text, P).resolved == "200UB29.8"


def test_pfc_with_explicit_width_must_match():
    assert sd.resolve_section_designation("230X75PFC", P).status == sd.STATUS_EXACT
    r = sd.resolve_section_designation("230X90PFC", P)
    assert r.status == sd.STATUS_UNRESOLVED and r.resolved is None


@pytest.mark.parametrize("printed", [
    "200UB40",         # no checked 200UB rounds to 40
    "200UB29.9",       # decimal that is not a published designation
    "250UC72",         # no checked 250UC rounds to 72
    "200UC46",         # 200UC is not in the checked table
    "250x250x8 SHS", "75x5 SHS", "89x6 SHS",
    "2/190x45 SG8",    # timber
    "300PFC",          # depth not in the checked table
])
def test_unknown_or_out_of_scope_is_unresolved_not_guessed(printed):
    r = sd.resolve_section_designation(printed, P)
    assert r.status == sd.STATUS_UNRESOLVED and r.resolved is None and r.reason
    assert "NOT RESOLVED" in r.note_text()
    assert not r.is_assumption


@pytest.mark.parametrize("bad", [None, "", "   ", 200, 29.8, ["200UB30"]])
def test_non_text_input_returns_none(bad):
    assert sd.resolve_section_designation(bad, P) is None


def test_series_table_has_unique_designations_and_no_dimensions():
    names = [e.designation for e in sd.SERIES]
    assert len(names) == len(set(names))
    assert not hasattr(sd.SERIES[0], "depth_mm")  # serial depth only; no properties here


def test_rule_is_unreviewed_until_blair_signs_off():
    assert sd.R11.reviewed is False
    assert sd.R11.rule_id == "R11"


def test_mapping_is_json_serialisable():
    import json
    json.dumps(sd.resolve_section_designation("200UB30", P).as_mapping())


def test_uc_shorthand_resolves_only_to_the_checked_uc():
    r = sd.resolve_section_designation("250UC73", P)
    assert r.status == sd.STATUS_ASSUMED and r.resolved == "250UC72.9" and r.rule_id == "R11"
    assert sd.resolve_section_designation("250UC72.9", P).status == sd.STATUS_EXACT
    # a UB shorthand never lands on a UC entry and vice versa
    assert sd.resolve_section_designation("250UB73", P).resolved is None
