"""Shop-practice answers from the review page go into the stored shop library, by named fabricators only."""
import pytest

from app.cad_engine import detailer_practice as dp
from app.cad_engine import shop_library_store as lib
from app.cad_engine.review_answers_ingest import apply_library_confirmations, ingest_answers
from app.cad_engine.shop_issues_list import RoleList
from tests.test_review_answers_ingest import doc

ROLES = RoleList.of("Blair Ashton", "Blair")


def _run(*docs, roles=ROLES):
    result = ingest_answers(list(docs), roles)
    store = lib.new_store()
    counts = apply_library_confirmations(store, "Urban Fabrication", result.library_confirmations, roles)
    return result, store, counts


def _got(store, kind, topic="ALL"):
    return lib.lookup(store, "Urban Fabrication", kind, topic)


def test_yes_to_weld_and_standard_holes_and_notes_confirms_each_value_with_who_and_when():
    result, store, counts = _run(doc("lib-weld", "YES"), doc("lib-hole-bolt", "YES"), doc("lib-notes", "YES"))
    assert counts == {"confirmed": 1 + 3 + 3, "refused": 0}
    assert _got(store, "weld_size_mm")["value"] == "6"
    assert [_got(store, "hole_diameter_for_bolt_mm", s)["value"] for s in ("M12", "M16", "M20")] == ["14", "18", "22"]
    assert _got(store, "notch_radius_mm_min")["value"] == "5"
    got = _got(store, "weld_size_mm")
    assert got["status"] == lib.CONFIRMED and got["confirmed_by"] == "Blair Ashton" and got["confirmed_on"] == "2026-11-10"
    assert result.counts["library_values"] == 7


def test_different_answers_carry_the_values_given_and_only_those():
    _, store, _ = _run(doc("lib-weld", "DIFFERENT", values={"mm": 8}),
                       doc("lib-hole-bolt", "DIFFERENT", values={"M20": 20}))
    assert _got(store, "weld_size_mm")["value"] == "8"
    assert _got(store, "hole_diameter_for_bolt_mm", "M20")["value"] == "20"
    assert _got(store, "hole_diameter_for_bolt_mm", "M16")["status"] == lib.NOT_ESTABLISHED


def test_grade_answers_set_every_family_in_their_group():
    _, store, _ = _run(doc("lib-grade-open", "300+"), doc("lib-grade-hollow", "350"))
    assert [_got(store, "grade_by_family", f)["value"] for f in ("PLATE", "UB", "PFC")] == ["300+"] * 3
    assert [_got(store, "grade_by_family", f)["value"] for f in ("SHS", "RHS", "CHS")] == ["350"] * 3
    assert _got(store, "grade_by_family", "ANGLE")["status"] == lib.NOT_ESTABLISHED


def test_a_confirmed_answer_changes_the_practice_rules_and_nothing_else_does():
    _, store, _ = _run(doc("lib-hole-bolt", "DIFFERENT", values={"M20": 20}))
    profile = dp.with_shop_library(dp.R1_R2_R3_R4_R9_PROFILE, store, "Urban Fabrication")
    hole = dp.assume_hole_diameter(bolt_size="M20", printed_diameter_mm=None, profile=profile)
    assert hole.value == 20.0 and hole.status == dp.STATUS_ASSUMED


@pytest.mark.parametrize("answer", [
    doc("lib-weld", "DIFFERENT", values={"mm": -4}),
    doc("lib-weld", "DIFFERENT", values={"mm": "six"}),
    doc("lib-weld", "OTHER"),
    doc("lib-hole-bolt", "DIFFERENT", values={"M20": 0}),
    doc("lib-hole-bolt", "DIFFERENT", values={"bolt": 22}),
    doc("lib-grade-open", "OTHER"),
    doc("lib-grade-hollow", "DIFFERENT", values={"grade": "x" * 20}),
    doc("lib-notes", "NO"),
])
def test_unusable_answers_store_nothing_and_go_to_the_follow_up_list(answer):
    result, store, counts = _run(answer)
    assert counts == {"confirmed": 0, "refused": 0} and store["shops"] == {}
    assert len(result.followups) == 1


def test_answers_from_someone_not_on_the_fabricator_list_are_ignored():
    result, store, counts = _run(doc("lib-weld", "YES", by="Chad Sunde"))
    assert result.library_confirmations == [] and store["shops"] == {}
    assert result.ignored[0]["reason"] == "NOT ON THE FABRICATOR ROLE LIST"


def test_apply_refuses_a_value_whose_person_is_not_on_the_list():
    result = ingest_answers([doc("lib-weld", "YES")], ROLES)
    store = lib.new_store()
    counts = apply_library_confirmations(store, "Urban", result.library_confirmations, RoleList.of("Someone Else"))
    assert counts == {"confirmed": 0, "refused": 1} and store["shops"] == {}


def test_plate_and_stud_answers_are_recorded_not_wired():
    result, store, _ = _run(doc("lib-plate-min", "YES"), doc("lib-studs", "YES"))
    assert set(result.practice_settings) == {"L5_plate_thickness_default", "L6_stud_starter_spacing"}
    assert all(not v["wired_into_engines"] for v in result.practice_settings.values())
    assert store["shops"] == {}
