"""The survey reads only: what do printed plan details give the hole and weld proposals?"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.cad_engine import detail_survey as S
from app.cad_engine.plan_detail_reader import PlanDetail, PlanItem


def item(kind, text, value=None):
    return PlanItem(kind, text, "PRINTED_ON_PLAN", (0.0, 0.0, 1.0, 1.0), value)


def detail(items, detail_id="E-99", sheet="A-12"):
    return PlanDetail(detail_id, sheet, "1:10", 1, "t", (), None, (0, 0, 1, 1), list(items), {}, [])


CHAINS = [item("dimension", "40 40", [40, 40]), item("dimension", "94", [94])]


def test_a_bolt_count_is_not_a_hole_count():
    r = S.survey_detail(detail([item("bolt", "2/M24 bolts at gauge to suit beam",
                                     {"count": 2, "size": "M24"}), *CHAINS]))
    assert r["hole_count"] == S.NOT_PRINTED and r["hole_diameter"] == S.NOT_PRINTED
    assert r["hole_note_with_count_and_diameter"] == [] and r["proposal_possible"] is False
    assert r["bolt_notes"][0]["text"].startswith("2/M24")


def test_a_note_with_count_and_diameter_is_reported_as_a_hole_note():
    r = S.survey_detail(detail([item("note", "4/Ø22 HOLES"), *CHAINS]))
    assert r["hole_note_with_count_and_diameter"] == [{"item": 0, "text": "4/Ø22 HOLES"}]
    assert r["hole_count"] == "PRINTED" and r["proposal_possible"] is True


def test_a_diameter_without_a_count_is_not_a_hole_note():
    r = S.survey_detail(detail([item("note", "Ø22 holes"), *CHAINS]))
    assert r["hole_note_with_count_and_diameter"] == []


def test_a_count_without_a_diameter_is_not_a_hole_note():
    r = S.survey_detail(detail([item("note", "4 holes"), *CHAINS]))
    assert r["hole_note_with_count_and_diameter"] == []


def test_two_counts_in_one_note_is_not_a_clean_hole_note():
    r = S.survey_detail(detail([item("note", "4/Ø22 and 6/Ø22 HOLES"), *CHAINS]))
    assert r["hole_note_with_count_and_diameter"] == []


def test_survey_works_with_no_chains_at_all():
    r = S.survey_detail(detail([item("note", "4/Ø22 HOLES")]))
    assert r["hole_note_with_count_and_diameter"] and r["printed_chains"] == []


def test_a_fillet_with_a_printed_size_is_a_weld_size_and_side_comes_only_from_its_words():
    r = S.survey_detail(detail([item("note", "8mm fillet weld arrow side")]))
    assert r["weld_size"] == [{"item": 0, "text": "8mm fillet weld arrow side", "size_mm": 8.0,
                               "side": "ARROW"}]
    assert r["weld_side"] == ["ARROW"] and r["proposal_possible"] is True
    assert r["weld_length"] == "READ ONLY WHEN A PERSON PICKS IT"


def test_a_fillet_without_side_words_has_no_side():
    r = S.survey_detail(detail([item("note", "6mm fillet weld")]))
    assert r["weld_side"] == [S.NOT_PRINTED]


def test_welding_words_without_a_size_are_listed_as_mentions_only():
    r = S.survey_detail(detail([
        item("general_note", "Cut web to suit roof. Flange to be bent and welded back to web"),
        item("section_label", "200UC Butt welded to 310UC")]))
    assert r["weld_size"] == S.NOT_PRINTED and r["weld_length"] == S.NOT_PRINTED
    assert [m["size_printed"] for m in r["weld_mentions"]] == [False, False]
    assert [m["kind"] for m in r["weld_mentions"]] == ["general_note", "section_label"]
    assert r["proposal_possible"] is False


def test_a_weld_mention_with_a_size_is_flagged_as_sized():
    r = S.survey_detail(detail([item("general_note", "all welds 6mm fillet")]))
    assert r["weld_mentions"][0]["size_printed"] is True
    # a general note is not a weld note a proposal can be built from: still a person's call
    assert r["weld_size"] == S.NOT_PRINTED


def test_a_stiffener_note_is_listed_but_is_not_a_weld():
    r = S.survey_detail(detail([item("note", "10mm Stiffener both sides")]))
    assert r["plate_and_stiffener_words"] == [{"item": 0, "text": "10mm Stiffener both sides"}]
    assert r["weld_mentions"] == [] and r["weld_size"] == S.NOT_PRINTED


def test_gauge_words_are_listed_without_reading_a_gauge():
    r = S.survey_detail(detail([item("bolt", "2/M20 bolts at gauge to suit beam",
                                     {"count": 2, "size": "M20"})]))
    assert [g["text"] for g in r["gauge_words"]] == ["2/M20 bolts at gauge to suit beam"]


def test_the_survey_never_builds_a_proposal_object():
    r = S.survey_detail(detail([item("note", "4/Ø22 HOLES"), item("note", "8mm fillet"), *CHAINS]))
    flat = repr(r)
    assert "HoleProposal" not in flat and "WeldProposal" not in flat
    assert "confirmed_by" not in flat and "SuppliedHoleDetail" not in flat


def test_a_detail_with_no_items_is_empty_not_an_error():
    r = S.survey_detail(detail([]))
    assert r["proposal_possible"] is False and r["bolt_notes"] == [] and r["printed_chains"] == []


def test_summary_counts():
    rows = S.survey_details([
        detail([item("note", "4/Ø22 HOLES"), *CHAINS], "E-01"),
        detail([item("note", "8mm fillet weld")], "E-02"),
        detail([item("bolt", "2/M24 bolts at gauge", {"count": 2, "size": "M24"})], "E-03"),
        detail([item("general_note", "welded back to web")], "E-04")])
    s = S.summarise(rows)
    assert s == {"details": 4, "with_hole_count_and_diameter": 1, "with_weld_size": 1,
                 "with_any_weld_word": 2, "weld_mentions_with_size": 1, "with_bolt_note": 1,
                 "with_gauge_words": 1, "proposal_possible": 2}


def test_summary_of_nothing():
    assert S.summarise([])["details"] == 0


def _find_plans():
    env = os.environ.get("STEELSPEC_VICTORIA_PLANS")
    if env and Path(env).exists():
        return Path(env)
    for root in (Path.home() / "mnt", Path.home() / "Documents", Path("/mnt/user-data/uploads")):
        for p in root.glob("**/49 Victoria Ave/MDS CONSTRUCTION PLANS/Archive/Revised Sheets 7*8*19.pdf") if root.exists() else []:
            return p
    return None


@pytest.mark.skipif(_find_plans() is None, reason="Victoria MDS plans not available")
def test_real_victoria_details_print_no_hole_count_diameter_or_weld_size():
    pytest.importorskip("pymupdf")
    from app.cad_engine import plan_detail_reader as R
    readings = R.read_pdf(str(_find_plans()), [1, 2])
    rows = S.survey_details([d for r in readings for d in r.details])
    summary = S.summarise(rows)
    assert summary["details"] == 23
    assert summary["with_hole_count_and_diameter"] == 0 and summary["with_weld_size"] == 0
    assert summary["proposal_possible"] == 0
    assert summary["with_any_weld_word"] == 2 and summary["weld_mentions_with_size"] == 0
    assert {r["detail_id"] for r in rows if r["weld_mentions"]} == {"E-06B", "E-08"}
    assert summary["with_bolt_note"] == 22      # every detail except E-06B prints a bolt note
