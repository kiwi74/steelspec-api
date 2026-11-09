"""Rule R4: bolt grade where the detail prints none (Blair: unmarked bolts are 8.8)."""
from __future__ import annotations

import os

import pytest

os.environ.setdefault("SUPABASE_URL", "https://practice.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "practice-placeholder-not-a-credential")

from app.cad_engine import detailer_practice as dp  # noqa: E402
from app.cad_engine import shop_connection_schedules as sc  # noqa: E402
from tests.test_real_world_m8_package_model_integration import _build_real  # noqa: E402

P = dp.R1_R4_PROFILE


def test_no_profile_no_assumption():
    assert dp.assume_bolt_grade(printed_grade=None, profile=None) is None
    assert dp.assume_bolt_grade(printed_grade=None, profile=dp.PILOT_PROFILE) is None  # R1 only


def test_unprinted_grade_is_assumed_8_8_and_flagged():
    a = dp.assume_bolt_grade(printed_grade=None, profile=P)
    assert a is not None and a.value == 8.8 and a.rule_id == "R4"
    assert a.status == dp.STATUS_ASSUMED and a.review_requirement == dp.CONFIRM_TEXT
    assert "Blair" in a.source_citation and "S001" in a.source_citation


def test_empty_string_counts_as_unprinted():
    assert dp.assume_bolt_grade(printed_grade="", profile=P) is not None


@pytest.mark.parametrize("printed", ["8.8/S", "4.6/S", "HD", "8.8"])
def test_printed_grade_always_wins(printed):
    assert dp.assume_bolt_grade(printed_grade=printed, profile=P) is None


@pytest.mark.parametrize("field", ["grade", "bolt_grade"])
def test_conflicted_grade_is_never_defaulted(field):
    assert dp.assume_bolt_grade(printed_grade=None, conflicted_fields=(field,), profile=P) is None


def test_rule_is_listed_and_unreviewed_flag_is_honest():
    assert "R4" in dp.RULES and dp.RULES["R4"].reviewed is False


def test_r1_behaviour_unchanged_with_the_combined_profile():
    assert dp.assume_hole_diameter(bolt_size="M16", printed_diameter_mm=None, profile=P).value == 18


@pytest.fixture(scope="module")
def package():
    return _build_real()


def test_schedule_assumes_only_unprinted_grades(package):
    rows = sc.build_bolt_rows(package, P)
    plain = sc.build_bolt_rows(package)
    ungraded = [r for r in plain if r["grade"] == sc.NOT_ESTABLISHED]
    assert len(ungraded) == 7
    for before, after in zip(plain, rows):
        if before["grade"] == sc.NOT_ESTABLISHED:
            assert after["grade"] == "8.8/S (ASSUMED R4)" and after["grade_status"] == dp.STATUS_ASSUMED
        else:
            assert after["grade"] == before["grade"] and after["grade_status"] == "FACT"


def test_printed_4_6_grades_survive(package):
    rows = sc.build_bolt_rows(package, P)
    by_conn = {r["connection_id"]: r for r in rows}
    assert by_conn["SS-CX-0015"]["grade"] == "4.6/S" and by_conn["SS-CX-0018"]["grade"] == "4.6/S"


def test_without_r4_the_schedule_is_unchanged(package):
    rows = sc.build_bolt_rows(package, dp.PILOT_PROFILE)
    assert all(r["grade"] != "8.8/S (ASSUMED R4)" for r in rows)
