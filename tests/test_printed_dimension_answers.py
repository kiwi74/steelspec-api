"""Run-together printed dimensions resolved only by a matching named answer (Q11, E-21)."""
from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from app.cad_engine import printed_dimension_answers as D


def _detail(detail_id, *texts):
    return NS(detail_id=detail_id, items=[NS(kind="dimension", text=t, value=None) for t in texts])


def _answer(**kw):
    base = dict(detail_id="E-21", token="3030", parts=(30.0, 30.0), question="Q11", by="u_x", at_ms=1, note="n")
    base.update(kw)
    return D.PrintedReadingAnswer(**base)


def test_e21_3030_is_read_as_30_30_by_the_answer_and_stays_orange():
    (r,) = D.resolve_dimensions(_detail("E-21", "3030"))
    assert (r.parts, r.status, r.display) == ((30.0, 30.0), D.STATUS_READ_BY_PERSON, D.DISPLAY_ORANGE)
    assert r.printed_text == "3030" and "Q11" in r.source and "u_9vsyqxH4" in r.source
    assert len(r.conflicts) == 1 and "40 | 40" in r.conflicts[0] and "not applied" in r.conflicts[0]
    assert "FACT" not in r.status and "CONFIRMED" not in r.status and "authority not verified" in r.status


def test_the_standard_40_40_is_never_supplied():
    (r,) = D.resolve_dimensions(_detail("E-21", "3030"))
    assert 40.0 not in r.parts


def test_the_same_token_on_another_detail_is_not_resolved():
    (r,) = D.resolve_dimensions(_detail("E-07", "3030"))
    assert (r.parts, r.status, r.display) == ((), D.STATUS_NOT_ESTABLISHED, D.DISPLAY_ORANGE)
    assert r.reason.startswith("NO ANSWER")


def test_3939_on_e07_and_e09_has_no_answer():
    for d in ("E-07", "E-09"):
        (r,) = D.resolve_dimensions(_detail(d, "3939"))
        assert r.status == D.STATUS_NOT_ESTABLISHED and r.parts == ()


def test_another_token_on_e21_is_not_resolved_by_the_3030_answer():
    (r,) = D.resolve_dimensions(_detail("E-21", "4040"))
    assert r.status == D.STATUS_NOT_ESTABLISHED


def test_short_and_multi_token_dimensions_are_printed_numbers():
    rs = D.resolve_dimensions(_detail("E-21", "64", "5", "51 100 52", "81 5 81"))
    assert [r.parts for r in rs] == [(64.0,), (5.0,), (51.0,), (100.0,), (52.0,), (81.0,), (5.0,), (81.0,)]
    assert {r.status for r in rs} == {D.STATUS_PRINTED} and {r.display for r in rs} == {D.DISPLAY_NORMAL}


def test_three_digit_number_is_a_printed_number_not_run_together():
    (r,) = D.resolve_dimensions(_detail("E-21", "203"))
    assert (r.parts, r.status) == ((203.0,), D.STATUS_PRINTED)


def test_a_non_number_token_is_not_established():
    (r,) = D.resolve_dimensions(_detail("E-21", "x5"))
    assert r.status == D.STATUS_NOT_ESTABLISHED and r.reason == "NOT A NUMBER"


def test_answer_whose_parts_do_not_join_back_is_refused():
    (r,) = D.resolve_dimensions(_detail("E-21", "3030"), [_answer(parts=(40.0, 40.0))])
    assert r.status == D.STATUS_NOT_ESTABLISHED and "DO NOT JOIN BACK" in r.reason


@pytest.mark.parametrize("parts", [(), (0.0, 3030.0), (-30.0, -30.0)])
def test_empty_zero_or_negative_parts_are_refused(parts):
    (r,) = D.resolve_dimensions(_detail("E-21", "3030"), [_answer(parts=parts)])
    assert r.status == D.STATUS_NOT_ESTABLISHED


def test_two_answers_for_one_token_resolve_nothing():
    (r,) = D.resolve_dimensions(_detail("E-21", "3030"), [_answer(), _answer(by="u_y")])
    assert r.status == D.STATUS_NOT_ESTABLISHED and "MORE THAN ONE" in r.reason


def test_an_answer_without_a_conflict_is_not_orange():
    (r,) = D.resolve_dimensions(_detail("E-21", "3030"), [_answer(conflict="")])
    assert (r.display, r.conflicts) == (D.DISPLAY_NORMAL, ())


def test_non_dimension_items_are_ignored_and_no_items_is_empty():
    d = NS(detail_id="E-21", items=[NS(kind="note", text="3030", value=None)])
    assert D.resolve_dimensions(d) == [] and D.resolve_dimensions(NS(detail_id="E-21")) == []


def test_only_the_one_answer_exists_and_it_is_blairs_q11():
    assert [(a.detail_id, a.token, a.parts, a.question) for a in D.ANSWERS] == [("E-21", "3030", (30.0, 30.0), "Q11 (e21-dims)")]


# --- the real plans ---------------------------------------------------------------------------------
def _find(name):
    for root in (Path.home() / "mnt" / "Blair docs", Path.home() / "Documents" / "Blair docs", Path("/mnt/user-data/uploads")):
        if root.exists():
            for p in root.glob(f"**/{name}"):
                return p
    return None


PLAN_2019 = _find("Revised Sheets 7:8:19.pdf")


@pytest.mark.skipif(PLAN_2019 is None, reason="Victoria revised sheets 7/8/19 not available")
def test_real_e21_resolves_3030_and_leaves_every_other_number_as_printed():
    pytest.importorskip("pymupdf")
    from app.cad_engine.plan_detail_reader import read_pdf
    a16 = read_pdf(str(PLAN_2019), [2])[0]
    e21 = {d.detail_id: d for d in a16.details}["E-21"]
    got = D.resolve_dimensions(e21)
    resolved = [r for r in got if r.status == D.STATUS_READ_BY_PERSON]
    assert [(r.printed_text, r.parts) for r in resolved] == [("3030", (30.0, 30.0))]
    assert all(r.status == D.STATUS_PRINTED for r in got if r not in resolved)
    assert [r.parts[0] for r in got if r.status == D.STATUS_PRINTED] == [64.0, 5.0, 64.0, 51.0, 100.0, 52.0]
