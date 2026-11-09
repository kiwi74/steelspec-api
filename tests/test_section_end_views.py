"""Section end views: published rows are admitted before use; every drawn profile says where it came from."""
from __future__ import annotations

import datetime
import os

os.environ.setdefault("SUPABASE_URL", "https://practice.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "practice-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.end_connection_deductions import empty_table  # noqa: E402
from app.cad_engine.member_run_sheets import (  # noqa: E402
    build_run_sheets,
    render_run_sheets,
    resolve_run_profile,
)
from app.cad_engine.section_designation_practice import PRACTICE_PROFILE_R11, SERIES  # noqa: E402
from app.cad_engine.shop_member_sheet import profile_is_complete  # noqa: E402
from app.engineering_data.published_section_rows import (  # noqa: E402
    PUBLISHED_SECTION_RECORDS,
    published_catalogue,
)
from app.engineering_data.section_property_intake import admit_section_properties  # noqa: E402

CAT = published_catalogue()


def test_every_published_record_is_admitted_with_a_page_citation():
    for record in PUBLISHED_SECTION_RECORDS:
        admission = admit_section_properties(record)
        assert admission.accepted, (record["designation"], admission.missing, admission.contradictions)
        assert record["provenance"]["source_page"] in (10, 12, 15)
        assert record["provenance"]["approval_status"] == "AUTHORITATIVE_CATALOGUE"


def test_every_series_entry_has_a_published_row():
    for entry in SERIES:
        assert entry.designation in CAT and CAT[entry.designation].get("depth"), entry.designation


def test_published_catalogue_is_new_and_does_not_touch_the_base():
    from app.engineering_data.section_catalogue import CATALOGUE
    assert "250UC72.9" in CAT and "250UC72.9" not in CATALOGUE


@pytest.mark.parametrize("printed,shape,depth,width,read_as", [
    ("200UB30", "I", 207.0, 134.0, "200UB29.8"),
    ("250UB31", "I", 251.6, 146.0, "250UB31.4"),
    ("250UC73", "I", 253.8, 254.0, "250UC72.9"),
    ("230PFC", "CHANNEL", 230.0, 75.0, "230X75PFC"),
    ("200PFC", "CHANNEL", 200.0, 75.0, "200X75PFC"),
    ("250PFC", "CHANNEL", 250.0, 90.0, "250X90PFC"),
])
def test_shorthand_resolves_to_published_geometry_and_is_flagged(printed, shape, depth, width, read_as):
    profile, resolution = resolve_run_profile(printed, catalogue=CAT, practice=PRACTICE_PROFILE_R11)
    assert profile["shape"] == shape and profile["depth"] == depth and profile["width"] == width
    assert profile_is_complete(profile)
    assert resolution.is_assumption and resolution.resolved == read_as and resolution.rule_id == "R11"


@pytest.mark.parametrize("printed", ["230/250PFC", "200UB30 (if same mark as S102)", "999PFC", "200UB40"])
def test_ambiguous_or_unknown_is_not_drawn(printed):
    profile, _ = resolve_run_profile(printed, catalogue=CAT, practice=PRACTICE_PROFILE_R11)
    assert not profile_is_complete(profile)


def test_without_r11_nothing_new_is_drawn_for_shorthand():
    profile, resolution = resolve_run_profile("250UC73", catalogue=CAT, practice=None)
    assert not profile_is_complete(profile) and resolution is None


def test_tubes_use_their_own_printed_size_and_wall():
    for printed, side, wall in (("250x250x8 SHS", 250.0, 8.0), ("75x5 SHS", 75.0, 5.0)):
        profile, resolution = resolve_run_profile(printed, catalogue=CAT, practice=PRACTICE_PROFILE_R11)
        assert profile_is_complete(profile) and resolution is None
        assert profile["depth"] == side == profile["width"] and profile["wall_thickness"] == wall


@pytest.mark.parametrize("profile", [
    {"shape": "TUBE", "depth": 50, "width": 50, "wall_thickness": 25},   # no hollow left
    {"shape": "TUBE", "depth": 50, "width": 50, "wall_thickness": 0},
    {"shape": "TUBE", "depth": 50, "width": 50},
    {"shape": "TUBE", "depth": 50, "width": 50, "wall_thickness": True},
])
def test_impossible_tube_is_not_complete(profile):
    assert not profile_is_complete(profile)


def _entry(instance, mark, section):
    return {"instance": instance, "mark": mark, "schedule_section": section, "sheet": "S102",
            "start_mm": {"x": 0, "y": 0}, "end_mm": {"x": 5000, "y": 0}, "scaled_length_mm": 5000,
            "status": "SCALED_UNCONFIRMED", "confidence": "HIGH", "tolerance_mm": 60}


def test_run_sheets_carry_profile_and_render(tmp_path):
    register = {"entries": [_entry("B2-a", "B2", "200UB30"), _entry("B17", "B17", "250x250x8 SHS"),
                            _entry("B8-b?", "B8", "230/250PFC")]}
    sheets, _ = build_run_sheets(register, {"ends": {}}, empty_table(), catalogue=CAT,
                                 practice=PRACTICE_PROFILE_R11)
    by = {s.instance: s for s in sheets}
    assert by["B2-a"].profile["depth"] == 207.0 and by["B2-a"].resolution.resolved == "200UB29.8"
    assert by["B17"].profile["shape"] == "TUBE" and by["B17"].resolution is None
    assert by["B8-b?"].profile is None
    paths = render_run_sheets(sheets, tmp_path, package_id="P", project_id="J",
                              issue_date=datetime.date(2026, 11, 10))
    assert all(p.exists() and p.stat().st_size > 1000 for p in paths)


def test_default_run_sheets_are_unchanged_without_catalogue_or_practice():
    sheets, _ = build_run_sheets({"entries": [_entry("B2-a", "B2", "200UB30")]}, {"ends": {}}, empty_table())
    assert sheets[0].profile is None and sheets[0].resolution is None
