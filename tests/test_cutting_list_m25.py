"""M2.5 (T5.1): member cutting list."""
from __future__ import annotations

import copy
import datetime

import pytest
from pypdf import PdfReader

from app.cad_engine.shop_member_cutting_list import (
    CUTTING_LIST_NUMBER, STATUS_CONFLICTED, STATUS_DERIVED, STATUS_NONE, build_cutting_list,
    render_cutting_list,
)

D = datetime.date(2026, 11, 23)


def run(instance="B5-a", cut=5976, grid=6000, **kw):
    base = {"instance": instance, "mark": "B5", "section": "250UB31", "cut_length_mm": cut,
            "cut_status": "DERIVED" if cut else "NOT_ESTABLISHED", "grid_length_mm": grid,
            "arithmetic": "6000 - 12 - 12 = 5976" if cut else "", "waiting_on": [] if cut else ["start end type"]}
    base.update(kw)
    return base


G = {"B5-a": {"grade": "300PLUS", "source": "S001 note 4"}}
Q = {"B5-a": {"quantity": 3, "source": "S102 schedule"}}


def test_a_complete_row_gets_a_total():
    cl = build_cutting_list([run()], grades=G, quantities=Q)
    assert cl["total_cut_length_mm"] == 3 * 5976
    r = cl["rows"][0]
    assert r["status"] == STATUS_DERIVED and r["grade"] == "300PLUS" and r["quantity"] == 3


def test_total_is_the_sum_of_quantity_times_cut_for_every_row():
    runs = [run(), run("B6-a", cut=1000)]
    g = {**G, "B6-a": {"grade": "300PLUS", "source": "S001"}}
    q = {**Q, "B6-a": {"quantity": 2, "source": "S102"}}
    assert build_cutting_list(runs, grades=g, quantities=q)["total_cut_length_mm"] == 3 * 5976 + 2 * 1000


@pytest.mark.parametrize("what", ["cut", "grade", "quantity"])
def test_no_total_when_any_row_lacks_cut_grade_or_quantity(what):
    runs = [run(), run("B6-a", cut=1000)]
    g = {**G, "B6-a": {"grade": "300PLUS", "source": "S001"}}
    q = {**Q, "B6-a": {"quantity": 2, "source": "S102"}}
    if what == "cut":
        runs[1] = run("B6-a", cut=None)
    elif what == "grade":
        g.pop("B6-a")
    else:
        q.pop("B6-a")
    cl = build_cutting_list(runs, grades=g, quantities=q)
    assert cl["total_cut_length_mm"] is None and cl["summary"]["incomplete_rows"] == 1


def test_no_rows_means_no_total():
    assert build_cutting_list([])["total_cut_length_mm"] is None


@pytest.mark.parametrize("bad", [{"grade": "S", "source": ""}, {"grade": "", "source": "x"},
                                 {"grade": None, "source": "x"}, {"grade": 5, "source": "x"}, "300", None])
def test_a_grade_needs_text_and_a_source(bad):
    r = build_cutting_list([run()], grades={"B5-a": bad}, quantities=Q)["rows"][0]
    assert r["grade"] == "NOT ESTABLISHED"


@pytest.mark.parametrize("bad", [0, -1, True, 2.5, "3", None])
def test_a_quantity_must_be_a_positive_whole_number_with_a_source(bad):
    r = build_cutting_list([run()], grades=G, quantities={"B5-a": {"quantity": bad, "source": "x"}})["rows"][0]
    assert r["quantity"] is None
    r = build_cutting_list([run()], grades=G, quantities={"B5-a": {"quantity": 3, "source": " "}})["rows"][0]
    assert r["quantity"] is None


def test_without_grades_or_quantities_nothing_is_invented():
    r = build_cutting_list([run()])["rows"][0]
    assert r["grade"] == "NOT ESTABLISHED" and r["quantity"] is None and r["fab_mark"] == "NOT ASSIGNED"


def test_a_run_with_no_cut_shows_what_it_waits_on_and_no_arithmetic():
    r = build_cutting_list([run(cut=None)])["rows"][0]
    assert r["status"] == STATUS_NONE and r["cut_length_mm"] is None
    assert "WAITING ON: start end type" in r["notes"] and r["arithmetic"] == "NOT ESTABLISHED"


@pytest.mark.parametrize("bad", [0, -5, True, float("nan"), float("inf"), "5976"])
def test_a_cut_length_must_be_a_positive_number(bad):
    assert build_cutting_list([run(cut=bad)])["rows"][0]["cut_length_mm"] is None


def test_a_conflicted_run_never_shows_a_cut_length():
    r = build_cutting_list([run(cut_status="CONFLICTED")], grades=G, quantities=Q)
    assert r["rows"][0]["status"] == STATUS_CONFLICTED and r["rows"][0]["cut_length_mm"] is None
    assert r["total_cut_length_mm"] is None and r["summary"]["conflicted"] == 1


def test_grid_length_is_kept_separate_from_the_cut_length():
    r = build_cutting_list([run()])["rows"][0]
    assert r["grid_length_mm"] == 6000 and r["cut_length_mm"] == 5976
    assert build_cutting_list([run(grid=None)])["rows"][0]["grid_length_mm"] is None


def test_a_fabrication_mark_is_shown_only_when_the_run_sheet_printed_one():
    assert build_cutting_list([run(fabrication_mark="B5-01")])["rows"][0]["fab_mark"] == "B5-01"
    assert build_cutting_list([run(fabrication_mark="  ")])["rows"][0]["fab_mark"] == "NOT ASSIGNED"


def test_inputs_are_not_changed():
    runs, g, q = [run()], copy.deepcopy(G), copy.deepcopy(Q)
    before = copy.deepcopy((runs, g, q))
    build_cutting_list(runs, grades=g, quantities=q)
    assert (runs, g, q) == before


def pdf_text(path):
    return " ".join((p.extract_text() or "") for p in PdfReader(str(path)).pages).replace("\n", " ")


def test_sheet_says_no_total_and_how_many_rows_are_incomplete(tmp_path):
    cl = build_cutting_list([run(), run("B6-a", cut=None)])
    out = render_cutting_list(tmp_path / "c.pdf", cutting_list=cl, package_id="P", project_id="J", issue_date=D)
    text = pdf_text(out)
    assert CUTTING_LIST_NUMBER == "SS-SCH-M-003" and "SS-SCH-M-003" in text
    assert "NO TOTAL IS GIVEN: 2 OF 2 ROWS" in text and "NOT FOR FABRICATION" in text
    assert "NOT ESTABLISHED" in text and "(~6000)" in text and "6000 - 12 - 12 = 5976" in text


def test_sheet_prints_the_total_only_when_complete(tmp_path):
    cl = build_cutting_list([run()], grades=G, quantities=Q)
    text = pdf_text(render_cutting_list(tmp_path / "c.pdf", cutting_list=cl, package_id="P", project_id="J",
                                        issue_date=D))
    assert "TOTAL CUT LENGTH: 17928 MM" in text and "NO TOTAL IS GIVEN" not in text


def test_sheet_paginates(tmp_path):
    cl = build_cutting_list([run(f"B{n}-a") for n in range(30)])
    out = render_cutting_list(tmp_path / "c.pdf", cutting_list=cl, package_id="P", project_id="J", issue_date=D)
    assert len(PdfReader(str(out)).pages) == 2


def test_empty_list_raises(tmp_path):
    with pytest.raises(ValueError):
        render_cutting_list(tmp_path / "c.pdf", cutting_list={"rows": []}, package_id="P", project_id="J",
                            issue_date=D)


# ------------------------------------------------------------------------------------ pipeline
def _pipeline(tmp_path, **kw):
    from scripts.run_package_pipeline import run_pipeline
    from tests.test_run_package_pipeline import CLASSIFICATION, DATE as PD, REGISTER
    return run_pipeline(REGISTER, CLASSIFICATION, tmp_path, project_id="PRJ", package_id="PKG", issue_date=PD, **kw)


def test_default_pipeline_has_no_cutting_list(tmp_path):
    report = _pipeline(tmp_path)
    assert "cutting_list" not in report["stages"]
    assert "SS-SCH-M-003" not in pdf_text(tmp_path / "package.pdf")


def test_flag_adds_the_cutting_list_and_no_total_for_runs_without_cut_lengths(tmp_path):
    report = _pipeline(tmp_path, cutting_list=True)
    stage = report["stages"]["cutting_list"]
    assert stage["runs"] >= 1 and stage["with_cut_length"] == 0 and stage["total_cut_length_mm"] is None
    assert "SS-SCH-M-003" in pdf_text(tmp_path / "package.pdf")
    assert report["stages"]["package"]["status"].startswith("NOT FOR FABRICATION")


def test_records_flow_through_only_with_a_named_source(tmp_path):
    report = _pipeline(tmp_path, cutting_list=True, cutting_list_records={
        "grades": {"B5-a": {"grade": "300PLUS", "source": "S001 note 4"}, "B7-C": {"grade": "300PLUS", "source": ""}},
        "quantities": {"B5-a": {"quantity": 2, "source": "S102"}}})
    stage = report["stages"]["cutting_list"]
    assert stage["with_grade"] == 1 and stage["with_quantity"] == 1


def test_cross_references_list_the_members_on_the_cutting_list():
    from app.cad_engine import shop_package_assembler as pa
    from app.cad_engine.package_cross_references import add_cross_references
    sheets = [pa.PackageSheet(n, "T", pa.Path(f"/x/{n}.pdf")) for n in ("SS-SCH-M-003", "SS-MBR-B5-a")]
    runs = [{"instance": "B5-a", "drawing_number": "SS-MBR-B5-a", "end_bolts": []}]
    out, _ = add_cross_references(sheets, runs=runs, assemblies=[], connection_rows=None,
                                  cutting_list_number="SS-SCH-M-003")
    assert {s.drawing_number: s for s in out}["SS-SCH-M-003"].member_drawings == ("SS-MBR-B5-a",)
    out, _ = add_cross_references(sheets[1:], runs=runs, assemblies=[], connection_rows=None,
                                  cutting_list_number="SS-SCH-M-003")
    assert all(not s.member_drawings for s in out)
