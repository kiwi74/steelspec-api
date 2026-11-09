"""Tests for the stored shop-practice library."""
from __future__ import annotations

import copy
import datetime

import pytest

from app.cad_engine import shop_library_store as lib

LIBRARY = {
    "jobs": {"a": {}, "b": {}},
    "standing_notes_by_job": {
        "a": {"weld": [{"text": "ALL WELDS 6 MM CONT. F.W UNO", "sheets": 5, "of_sheets": 5}],
              "hole": [{"text": "ALL HOLES 14 MM DIAM UNO", "sheets": 3, "of_sheets": 5}],
              "marking": [{"text": "All members to be hard stamped", "sheets": 5, "of_sheets": 5}]},
        "b": {"weld": [{"text": "ALL WELDS TO BE 6MM FWAR U.N.O.", "sheets": 4, "of_sheets": 4}],
              "hole": [{"text": "ALL HOLES 22 MM UNO", "sheets": 4, "of_sheets": 4}]},
    },
    "grades_by_job_and_family": {"a": {"PLATE": {"300+": 10}}, "b": {"PLATE": {"300+": 7}}},
}
FAB = ["Blair Ashton"]


@pytest.fixture()
def store():
    s = lib.new_store()
    lib.ingest_library(s, LIBRARY)
    return s


def test_agreeing_observations_are_a_proposal_not_a_confirmation(store):
    got = lib.lookup(store, "Urban", "weld_size_mm")
    assert got["status"] == lib.PROPOSED and got["value"] == "6"
    assert got["jobs"] == ["a", "b"]
    assert lib.lookup(store, "Urban", "grade_by_family", "PLATE")["value"] == "300+"


def test_disagreeing_observations_propose_nothing(store):
    got = lib.lookup(store, "Urban", "hole_diameter_mm")
    assert got["status"] == lib.CONFLICTED and got["value"] is None
    assert {a["value"] for a in got["alternatives"]} == {"14", "22"}


def test_unseen_is_not_established(store):
    assert lib.lookup(store, "Urban", "notch_radius_mm_min")["status"] == lib.NOT_ESTABLISHED


def test_only_a_named_fabricator_can_confirm(store):
    with pytest.raises(PermissionError):
        lib.confirm(store, "Urban", "hole_diameter_mm", "ALL", 18, by="Chad Sunde",
                    on=datetime.date(2026, 11, 10), fabricators=FAB)
    assert lib.lookup(store, "Urban", "hole_diameter_mm")["status"] == lib.CONFLICTED


def test_confirmation_is_per_shop_and_resolves_the_conflict(store):
    lib.confirm(store, "Urban", "hole_diameter_mm", "ALL", 18, by="blair ashton",
                on=datetime.date(2026, 11, 10), fabricators=FAB, note="M16 hole is 18")
    got = lib.lookup(store, "Urban", "hole_diameter_mm")
    assert got["status"] == lib.CONFIRMED and got["value"] == "18"
    assert got["confirmed_by"] == "blair ashton"
    assert lib.lookup(store, "Other shop", "hole_diameter_mm")["status"] == lib.CONFLICTED


def test_a_later_confirmation_replaces_and_keeps_history(store):
    for value in (18, 20):
        lib.confirm(store, "Urban", "hole_diameter_mm", "ALL", value, by="Blair Ashton",
                    on="2026-11-10", fabricators=FAB)
    assert lib.lookup(store, "Urban", "hole_diameter_mm")["value"] == "20"
    assert store["shops"]["Urban"]["history"][0]["superseded"]["value"] == "18"


def test_rejecting_an_observed_value_stops_it_being_proposed_to_that_shop(store):
    lib.reject(store, "Urban", "hole_diameter_mm", "ALL", 22, by="Blair Ashton", fabricators=FAB)
    got = lib.lookup(store, "Urban", "hole_diameter_mm")
    assert got["status"] == lib.PROPOSED and got["value"] == "14"
    assert lib.lookup(store, "Other shop", "hole_diameter_mm")["status"] == lib.CONFLICTED


def test_ingest_twice_changes_nothing_and_new_evidence_replaces_old_for_that_job(store):
    before = copy.deepcopy(store)
    lib.ingest_library(store, LIBRARY)
    assert store == before
    changed = copy.deepcopy(LIBRARY)
    changed["standing_notes_by_job"]["b"]["hole"][0]["text"] = "ALL HOLES 14 MM UNO"
    lib.ingest_library(store, changed)
    assert lib.lookup(store, "Urban", "hole_diameter_mm")["value"] == "14"
    assert "hole_diameter_mm|ALL|22" not in store["observed"]


def test_engineer_owned_kinds_are_refused(store):
    for fn in (lambda: lib.lookup(store, "Urban", "beam_section"),
               lambda: lib.confirm(store, "Urban", "design_load_kN", "ALL", 50, by="Blair Ashton",
                                   on="2026-11-10", fabricators=FAB)):
        with pytest.raises(ValueError):
            fn()


def test_save_and_load_round_trip(store, tmp_path):
    path = lib.save_store(store, tmp_path / "s.json")
    assert lib.load_store(path) == store
    assert lib.load_store(tmp_path / "missing.json") == lib.new_store()
