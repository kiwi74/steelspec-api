"""The practice rules read a shop's confirmed library values, and nothing weaker."""
from __future__ import annotations

import os

import pytest

os.environ.setdefault("SUPABASE_URL", "https://practice.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "practice-placeholder-not-a-credential")

from app.cad_engine import detailer_practice as dp  # noqa: E402
from app.cad_engine import shop_library_store as lib  # noqa: E402

FAB = ["Blair Ashton"]
BASE = dp.R1_R2_R3_R4_R9_PROFILE


def _store():
    s = lib.new_store()
    lib.ingest_library(s, {
        "jobs": {"a": {}, "b": {}},
        "standing_notes_by_job": {
            "a": {"weld": [{"text": "ALL WELDS 8 MM UNO", "sheets": 1, "of_sheets": 1}],
                  "hole": [{"text": "ALL HOLES 14 MM UNO", "sheets": 1, "of_sheets": 1}]},
            "b": {"hole": [{"text": "ALL HOLES 22 MM UNO", "sheets": 1, "of_sheets": 1}]}},
        "grades_by_job_and_family": {}})
    return s


def _hole(profile, size="M20"):
    return dp.assume_hole_diameter(bolt_size=size, printed_diameter_mm=None, profile=profile)


def _weld(profile):
    return dp.assume_weld_size(weld_type="fillet", printed_size_mm=None, profile=profile)


def test_without_a_library_nothing_changes():
    assert _hole(BASE).value == 22.0 and _weld(BASE).value == 6.0


def test_observed_or_conflicted_library_values_change_nothing():
    profile = dp.with_shop_library(BASE, _store(), "Urban")
    assert _hole(profile).value == 22.0          # standard table, not an observed note
    assert _weld(profile).value == 6.0           # observed 8 mm is only a proposal


def test_shop_confirmed_hole_for_bolt_replaces_the_table_and_says_who():
    store = _store()
    lib.confirm(store, "Urban", "hole_diameter_for_bolt_mm", "M20", 20, by="Blair Ashton",
                on="2026-11-10", fabricators=FAB)
    got = _hole(dp.with_shop_library(BASE, store, "Urban"))
    assert got.value == 20.0 and got.status == dp.STATUS_ASSUMED
    assert "Blair Ashton" in got.basis and "2026-11-10" in got.source_citation
    assert "CONFIRM AT ENGINEER APPROVAL" in got.drawing_text()
    assert _hole(dp.with_shop_library(BASE, store, "Urban"), "M16").value == 18.0
    assert _hole(dp.with_shop_library(BASE, store, "Other"), "M20").value == 22.0


def test_shop_confirmed_weld_size_replaces_r2_default():
    store = _store()
    lib.confirm(store, "Urban", "weld_size_mm", "ALL", 8, by="Blair Ashton",
                on="2026-11-10", fabricators=FAB)
    got = _weld(dp.with_shop_library(BASE, store, "Urban"))
    assert got.value == 8.0 and "Blair Ashton" in got.basis


def test_printed_values_and_disabled_rules_still_win():
    store = _store()
    lib.confirm(store, "Urban", "weld_size_mm", "ALL", 8, by="Blair Ashton",
                on="2026-11-10", fabricators=FAB)
    profile = dp.with_shop_library(BASE, store, "Urban")
    assert dp.assume_weld_size(weld_type="fillet", printed_size_mm=5, profile=profile) is None
    assert dp.assume_weld_size(weld_type="butt", printed_size_mm=None, profile=profile) is None
    off = dp.with_shop_library(dp.PILOT_PROFILE, store, "Urban")
    assert _weld(off) is None


def test_only_a_named_fabricator_can_put_a_value_in_the_library():
    store = _store()
    with pytest.raises(PermissionError):
        lib.confirm(store, "Urban", "weld_size_mm", "ALL", 10, by="Chad Sunde",
                    on="2026-11-10", fabricators=FAB)
    assert _weld(dp.with_shop_library(BASE, store, "Urban")).value == 6.0
