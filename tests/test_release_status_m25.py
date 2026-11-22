"""M2.5 (T5.3, T5.4): issue/approval/release status sheet and design general notes sheet."""
from __future__ import annotations

import copy
import datetime

import pytest
from pypdf import PdfReader

from app.cad_engine.shop_package_assembler import PackageSheet
from app.cad_engine.shop_release_status_sheet import (
    GENERAL_NOTES_NUMBER, RELEASE_STATUS_NUMBER, build_release_status, clean_design_notes,
    render_design_general_notes, render_release_status,
)

D = datetime.date(2026, 11, 23)


def sheet(n, ready=False):
    return PackageSheet(n, "T", __import__("pathlib").Path(f"/x/{n}.pdf"), ready=ready)


def issue(i, status="OPEN", blocking=True, owner="Blair Ashton", title="q"):
    return {"issue_id": i, "status": status, "blocking": blocking, "owner": owner, "title": title}


def build(sheets=None, issues=None, **kw):
    return build_release_status([sheet("A")] if sheets is None else sheets,
                                {"issues": [issue("I1")]} if issues is None else {"issues": issues},
                                revision="A", issue_date=D, **kw)


def cond(status, start):
    return next(c for c in status["conditions"] if c["condition"].startswith(start))


# ------------------------------------------------------------------------------------ conditions
def test_nothing_is_met_for_a_draft_with_open_issues_and_no_records():
    s = build()
    assert s["all_conditions_met"] is False
    assert [c["met"] for c in s["conditions"]] == [False, False, False, False]


def test_sheet_readiness_counts_every_sheet():
    s = build([sheet("A", True), sheet("B", False)])
    assert cond(s, "EVERY SHEET")["met"] is False and cond(s, "EVERY SHEET")["detail"] == "1 OF 2 SHEETS READY"
    assert build([sheet("A", True)])["conditions"][0]["met"] is True


def test_no_sheets_never_meets_the_readiness_condition():
    assert build([])["conditions"][0]["met"] is False


def test_only_blocking_issues_block():
    s = build(issues=[issue("I1", blocking=False)])
    assert cond(s, "NO BLOCKING")["met"] is True and s["summary"]["waiting"] == 1
    assert build(issues=[issue("I1", status="REFERRED")])["conditions"][1]["met"] is False
    assert build(issues=[issue("I1", status="ANSWERED")])["conditions"][1]["met"] is True


def test_issue_counts_by_status_and_owner():
    s = build(issues=[issue("1"), issue("2", owner="Chad Sunde"), issue("3", status="ANSWERED"),
                      issue("4", status="OPEN", owner="")])
    assert s["issues_by_status"] == {"OPEN": 3, "ANSWERED": 1}
    assert s["waiting_by_owner"] == {"Blair Ashton": 1, "Chad Sunde": 1, "UNASSIGNED": 1}
    assert [b["id"] for b in s["blocking_waiting"]] == ["1", "2", "4"]


def test_no_issues_file_is_not_a_clear_record():
    s = build_release_status([sheet("A", True)], None, revision="A", issue_date=D)
    assert s["issues_by_status"] == {} and s["summary"]["issues"] == 0
    assert cond(s, "NO BLOCKING")["detail"].endswith("(0 RECORDED)")


# ------------------------------------------------------------------------------------ approvals
GOOD = {"role": "checked", "name": "A Checker", "date": "2026-11-20", "source": "email 20 Nov"}


def test_a_complete_record_is_printed_with_authority_not_verified():
    s = build(approvals=[GOOD])
    assert "A Checker ON 2026-11-20" in s["approval_block"]["CHECKED"]
    assert "AUTHORITY NOT VERIFIED" in s["approval_block"]["CHECKED"]
    assert cond(s, "A NAMED CHECKER")["met"] is True and cond(s, "A NAMED APPROVER")["met"] is False
    assert s["approval_block"]["APPROVED"] == "NOT APPROVED"


@pytest.mark.parametrize("field", ["role", "name", "date", "source"])
def test_a_record_missing_any_field_is_refused(field):
    bad = dict(GOOD, **{field: ""})
    s = build(approvals=[bad])
    assert s["summary"]["approval_records"] == 0 and s["summary"]["approval_records_refused"] == 1
    assert s["approval_block"]["CHECKED"] == "NOT CHECKED"


@pytest.mark.parametrize("bad", ["20/11/2026", "2026-13-40", None, 5, "soon"])
def test_a_bad_date_is_refused(bad):
    assert build(approvals=[dict(GOOD, date=bad)])["summary"]["approval_records_refused"] == 1


def test_a_date_object_is_accepted():
    assert build(approvals=[dict(GOOD, date=D)])["summary"]["approval_records"] == 1


def test_an_unknown_role_cannot_check_or_approve():
    s = build(approvals=[dict(GOOD, role="OWNER"), dict(GOOD, role="drawn")])
    assert s["summary"]["approval_records"] == 0
    assert "ROLE MUST BE CHECKED OR APPROVED" in s["approvals_refused"][0]["reason"]


def test_every_condition_met_still_does_not_release():
    s = build([sheet("A", True)], issues=[issue("1", status="ANSWERED")],
              approvals=[GOOD, dict(GOOD, role="approved", name="B Approver")])
    assert s["all_conditions_met"] is True


# ------------------------------------------------------------------------------------ revisions
def test_history_starts_with_the_software_issue_only():
    assert build()["revision_history"] == [{"revision": "A", "date": "2026-11-23",
                                            "description": "DRAFT ISSUE GENERATED BY STEELSPEC",
                                            "by": "STEELSPEC (SOFTWARE)"}]


def test_supplied_revisions_are_added_only_when_complete():
    s = build(revisions=[{"revision": "B", "date": "2026-11-24", "description": "re-issued", "by": "Chad"},
                         {"revision": "C", "date": "", "description": "x"}, {"revision": "", "date": "2026-11-24",
                                                                              "description": "x"}])
    assert [r["revision"] for r in s["revision_history"]] == ["A", "B"]
    assert len(s["revision_problems"]) == 2
    assert s["revision_history"][1]["by"] == "Chad"
    assert build(revisions=[{"revision": "B", "date": "2026-11-24", "description": "d"}])["revision_history"][1]["by"] == "NOT STATED"


def test_inputs_are_not_changed():
    sheets, issues, appr = [sheet("A")], {"issues": [issue("1")]}, [dict(GOOD)]
    before = copy.deepcopy((issues, appr))
    build_release_status(sheets, issues, revision="A", issue_date=D, approvals=appr)
    assert (issues, appr) == before


# ------------------------------------------------------------------------------------ sheets
def pdf_text(path):
    return " ".join((p.extract_text() or "") for p in PdfReader(str(path)).pages).replace("\n", " ")


def test_release_sheet_says_not_met_and_shows_the_block(tmp_path):
    s = build(issues=[issue("Q1", title="WHAT IS THE MARK POLICY")])
    out = render_release_status(tmp_path / "r.pdf", status=s, package_id="P", project_id="J", issue_date=D)
    text = pdf_text(out)
    assert RELEASE_STATUS_NUMBER == "SS-SUM-002" and "SS-SUM-002" in text
    assert "RELEASE CONDITIONS ARE NOT MET" in text and "NOT FOR FABRICATION" in text
    assert "WHAT IS THE MARK POLICY" in text and "NOT CHECKED" in text and "NOT APPROVED" in text
    assert "DRAFT ISSUE GENERATED BY STEELSPEC" in text


def test_release_sheet_never_claims_release_even_when_all_met(tmp_path):
    s = build([sheet("A", True)], issues=[issue("1", status="ANSWERED")],
              approvals=[GOOD, dict(GOOD, role="approved", name="B Approver")])
    text = pdf_text(render_release_status(tmp_path / "r.pdf", status=s, package_id="P", project_id="J",
                                          issue_date=D))
    assert "THIS SHEET DOES NOT RELEASE THE PACKAGE" in text and "AUTHORITY NOT VERIFIED" in text
    assert "RELEASE CONDITIONS ARE NOT MET" not in text


def test_release_sheet_lists_refused_records(tmp_path):
    s = build(approvals=[dict(GOOD, name="")])
    text = pdf_text(render_release_status(tmp_path / "r.pdf", status=s, package_id="P", project_id="J",
                                          issue_date=D))
    assert "APPROVAL RECORD REFUSED" in text and "NO NAME" in text


def test_many_blocking_issues_are_cut_with_a_count(tmp_path):
    s = build(issues=[issue(f"I{n}") for n in range(20)])
    text = pdf_text(render_release_status(tmp_path / "r.pdf", status=s, package_id="P", project_id="J",
                                          issue_date=D))
    assert "+ 6 MORE BLOCKING ISSUES" in text


# ------------------------------------------------------------------------------------ design notes
NOTE = {"text": "ALL WELDS 6 FW U.N.O.", "sheet": "S001", "note": "4"}


def test_a_note_needs_text_sheet_and_note_number():
    kept, refused = clean_design_notes([NOTE, dict(NOTE, text=""), dict(NOTE, sheet=" "), dict(NOTE, note=None),
                                        {"text": 5, "sheet": "S001", "note": "1"}])
    assert kept == [{"text": "ALL WELDS 6 FW U.N.O.", "sheet": "S001", "note": "4"}]
    assert [r["reason"] for r in refused] == ["NO TEXT", "NO DESIGN SHEET CITED", "NO NOTE NUMBER", "NO TEXT"]


def test_the_notes_sheet_cites_each_note_and_says_it_is_not_shop_practice(tmp_path):
    out, refused = render_design_general_notes(tmp_path / "g.pdf", notes=[NOTE, dict(NOTE, text="")],
                                               package_id="P", project_id="J", issue_date=D)
    text = pdf_text(out)
    assert GENERAL_NOTES_NUMBER == "SS-GEN-001" and "SS-GEN-001" in text
    assert "ALL WELDS 6 FW U.N.O." in text and "S001" in text
    assert "NOT THE SHOP'S STANDING NOTES" in text and "NOTE REFUSED, NOT PRINTED" in text
    assert len(refused) == 1


def test_no_usable_note_means_no_sheet(tmp_path):
    with pytest.raises(ValueError):
        render_design_general_notes(tmp_path / "g.pdf", notes=[dict(NOTE, sheet="")], package_id="P",
                                    project_id="J", issue_date=D)
    assert not (tmp_path / "g.pdf").exists()


def test_notes_paginate(tmp_path):
    out, _ = render_design_general_notes(tmp_path / "g.pdf", notes=[dict(NOTE, note=str(n)) for n in range(30)],
                                         package_id="P", project_id="J", issue_date=D)
    assert len(PdfReader(str(out)).pages) == 2


# ------------------------------------------------------------------------------------ pipeline
def _pipeline(tmp_path, **kw):
    from scripts.run_package_pipeline import run_pipeline
    from tests.test_run_package_pipeline import CLASSIFICATION, DATE as PD, REGISTER
    return run_pipeline(REGISTER, CLASSIFICATION, tmp_path, project_id="PRJ", package_id="PKG", issue_date=PD, **kw)


def test_default_pipeline_has_neither_sheet(tmp_path):
    report = _pipeline(tmp_path)
    assert "release_status" not in report and "design_general_notes" not in report
    text = pdf_text(tmp_path / "package.pdf")
    assert "SS-SUM-002" not in text and "SS-GEN-001" not in text


def test_flags_add_the_sheets_and_the_package_stays_not_for_fabrication(tmp_path):
    report = _pipeline(tmp_path, release_status=True, design_notes=[NOTE, dict(NOTE, text="")],
                       approvals=[GOOD], revisions=[{"revision": "B", "date": "2026-11-24", "description": "d"}])
    assert report["release_status"]["summary"]["approval_records"] == 1
    assert report["release_status"]["all_conditions_met"] is False
    assert report["design_general_notes"]["printed"] == 1 and len(report["design_general_notes"]["refused"]) == 1
    assert report["stages"]["package"]["status"].startswith("NOT FOR FABRICATION")
    text = pdf_text(tmp_path / "package.pdf")
    assert "SS-SUM-002" in text and "SS-GEN-001" in text and "A Checker ON 2026-11-20" in text


def test_the_release_sheet_counts_the_sheets_that_were_in_the_package_before_it(tmp_path):
    report = _pipeline(tmp_path, release_status=True)
    s = report["release_status"]["summary"]
    assert s["sheets"] == report["stages"]["package"]["drawings"] - 1
    assert s["sheets_not_ready"] == s["sheets"]


def test_design_notes_with_nothing_usable_stop_the_run_instead_of_printing_nothing(tmp_path):
    with pytest.raises(ValueError):
        _pipeline(tmp_path, design_notes=[dict(NOTE, sheet="")])


def test_canonical_ids_cover_the_new_sheets(tmp_path):
    from app.cad_engine.drawing_identity import CLASS_CODES, class_for_legacy_number
    assert "GEN" in CLASS_CODES and class_for_legacy_number("SS-GEN-001") == "GEN"
    assert class_for_legacy_number("SS-SUM-002") == "SUM"
    report = _pipeline(tmp_path, release_status=True, design_notes=[NOTE], identity_register=tmp_path / "ids.json")
    assert report["identities"]["unassigned"] == []


def test_an_approver_record_does_not_count_as_a_checker_and_the_reverse():
    only_approved = build(approvals=[dict(GOOD, role="approved")])
    assert cond(only_approved, "A NAMED CHECKER")["met"] is False
    assert cond(only_approved, "A NAMED APPROVER")["met"] is True
    only_checked = build(approvals=[GOOD])
    assert cond(only_checked, "A NAMED APPROVER")["met"] is False


def test_a_revision_without_a_description_is_refused():
    s = build(revisions=[{"revision": "B", "date": "2026-11-24", "description": "  "}])
    assert [r["revision"] for r in s["revision_history"]] == ["A"] and len(s["revision_problems"]) == 1
