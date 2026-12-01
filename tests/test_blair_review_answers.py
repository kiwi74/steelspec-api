"""The 30 Nov record of Blair's review-page answers: shape, and the claims it makes about the code."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.cad_engine import blair_review_answers as B
from app.cad_engine import detailer_practice as P
from app.cad_engine import fabrication_marks as M

APP = Path(B.__file__).parent


def test_counts_and_single_account():
    qs = [a for a in B.ANSWERS if a.kind == "question"]
    ss = [a for a in B.ANSWERS if a.kind == "statement"]
    assert (len(qs), len(ss), len(B.ANSWERS)) == (18, 12, 30)
    assert {a.by for a in B.ANSWERS} == {B.ACCOUNT}
    assert {a.status for a in B.ANSWERS} == {B.STATUS_ANSWERED}
    assert len({a.item for a in B.ANSWERS}) == 30
    assert B.UNANSWERED_QUESTIONS == ("confirm-deduction",)
    assert not set(B.UNANSWERED_QUESTIONS) & {a.item for a in B.ANSWERS}


def test_every_question_tag_is_distinct_and_the_unanswered_one_is_missing():
    tags = sorted(int(a.tag[1:]) for a in B.ANSWERS if a.kind == "question")
    assert tags == [n for n in range(1, 20) if n != 18]


def test_held_rows_are_exactly_the_unclear_ones_and_each_names_its_followup():
    assert set(B.held_items()) == {"seat-e08", "plate-owner", "junction-list", "catalogue", "repeat-names", "c-e18"}
    for a in B.ANSWERS:
        assert bool(a.followup) == (a.application == B.HELD), a.item
        if a.followup:
            assert re.search(r"Q2[0-5]", a.followup)


def test_in_force_rows_name_their_code_and_others_do_not_claim_code():
    for a in B.ANSWERS:
        assert a.application in (B.IN_FORCE, B.BUILT_OPT_IN, B.NOT_YET_BUILT, B.HELD, B.NO_CODE_CHANGE), a.item
        assert bool(a.code) == (a.application in (B.IN_FORCE, B.BUILT_OPT_IN)), a.item


def test_statement_choices_and_the_one_correction():
    st = {a.item: a for a in B.ANSWERS if a.kind == "statement"}
    assert [k for k, a in st.items() if a.choice == "wrong"] == ["c-e18"]
    assert all(a.choice in ("ok", "wrong") for a in st.values())
    assert "10mm gap" in st["c-e18"].note


def test_his_words_are_kept_verbatim():
    by = B.by_item()
    assert by["plate-owner"].note == "b11... 310uc158"
    assert by["repeat-names"].note == "left to right or top to bottom "
    assert by["endplate-depth"].note == "keep the same 39/39 border from the 150x6 shs , flag in orange "
    assert by["plate-shape-e09"].note == "E07 supports B23 and E09 supports B8"


def test_option_letters_match_the_wording_recorded():
    by = B.by_item()
    assert (by["seat-e27"].choice, by["seat-e27"].option.startswith("Show the scaled suggestion")) == ("d", True)
    assert (by["seat-e08"].choice, by["seat-e08"].option.startswith("Flag it")) == ("c", True)
    assert (by["mark-policy"].choice, "prints no mark" in by["mark-policy"].option) == ("c", True)


def test_answers_are_in_page_time_order_within_the_session():
    at = [a.at_ms for a in B.ANSWERS if a.kind == "question"]
    assert at == sorted(at)
    assert min(a.at_ms for a in B.ANSWERS) >= 1796009367580 and max(a.at_ms for a in B.ANSWERS if a.item != "title-suffix") <= 1796012063744


# --- what the IN_FORCE rows claim is true of the code ---------------------------------------------
def test_q10_q19_fillet_only_default_in_force():
    prof = P.R1_R2_R3_R4_R9_PROFILE
    got = P.assume_weld_size(weld_type="fillet", printed_size_mm=None, profile=prof)
    assert got is not None and got.value == 6.0 and got.unit == "mm"
    for kind in ("butt", "plug", None, "bent flange"):
        assert P.assume_weld_size(weld_type=kind, printed_size_mm=None, profile=prof) is None
    assert P.assume_weld_size(weld_type="fillet", printed_size_mm=8, profile=prof) is None
    assert P.assume_weld_size(weld_type="fillet", printed_size_mm=None, profile=None) is None


def test_q17_no_mark_policy_in_force():
    assert M.MARK_POLICY_APPROVED is False
    # a decision, not a gap: Blair answered Q17c and Chad decided to go with it
    assert M.MARK_DECISION["decision"] == "SHOP_ASSIGNS_ITS_OWN_MARKS_STEELSPEC_PRINTS_NONE"
    assert "Blair Ashton" in M.MARK_DECISION["answered_by"] and "Chad Sunde" in M.MARK_DECISION["decided_by"]
    assert "NOT VERIFIED" in M.MARK_DECISION["authority"]
    assert M.mark_text(None) == "FABRICATION MARK NOT ASSIGNED"


def test_q5_no_module_reads_title_order_as_an_end():
    offenders = []
    for p in APP.glob("*.py"):
        if p.name in ("plan_detail_reader.py", "blair_review_answers.py"):   # the reader owns the field; the record names it
            continue
        if "title_sections" in p.read_text():
            offenders.append(p.name)
    assert offenders == []


def test_nothing_reads_the_record_yet():
    """It is a record: no drawing, sheet or pipeline imports it."""
    importers = [p.name for p in APP.glob("*.py")
                 if p.name != "blair_review_answers.py" and "blair_review_answers" in p.read_text()]
    assert importers == []


def test_q4_title_suffix_is_a_quantity_and_is_recorded_as_answered_on_1_dec():
    a = B.by_item()["title-suffix"]
    assert (a.tag, a.choice, a.note, a.at_ms, a.application) == ("Q4", "a", "", 1796094640053, B.IN_FORCE)
    assert a.option == "How many of that connection there are"
    assert a.at_ms > max(x.at_ms for x in B.ANSWERS if x.item != "title-suffix")
