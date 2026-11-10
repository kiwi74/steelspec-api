"""The one-command pipeline: answers in, package out, nothing assumed, banner never clears."""
from __future__ import annotations

import datetime
import json
import os

import pytest
from pypdf import PdfReader
from reportlab.lib.pagesizes import A3, landscape
from reportlab.pdfgen import canvas

os.environ.setdefault("SUPABASE_URL", "https://practice.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "practice-placeholder-not-a-credential")

from app.cad_engine.end_connection_deductions import template_mapping  # noqa: E402
from app.cad_engine.shop_package_assembler import PackageSheet  # noqa: E402
from app.cad_engine.package_inputs import arrangement_sheets_from_register, build_issues  # noqa: E402
from scripts.run_package_pipeline import _parse_extra, run_pipeline  # noqa: E402

DATE = datetime.date(2026, 11, 10)
GRID = {"x": {"A": 0, "B": 10000}, "y": {"1": 0, "2": 6000}}


def _entry(instance, mark, section, start, end):
    return {"instance": instance, "mark": mark, "schedule_section": section, "sheet": "S102",
            "start_mm": {"x": start[0], "y": start[1]}, "end_mm": {"x": end[0], "y": end[1]},
            "scaled_length_mm": abs(end[0] - start[0]) + abs(end[1] - start[1]),
            "status": "SCALED_UNCONFIRMED", "confidence": "HIGH", "tolerance_mm": 60}


REGISTER = {"grid_mm_from_A_and_1": GRID, "entries": [
    _entry("B5-a", "B5", "250UB31", (0, 3000), (9000, 3000)),
    _entry("B7-C", "B7", "200PFC", (0, 0), (0, 6000)),
    _entry("B3-t", "B3", "2/190x45 SG8 (timber, not steel)", (0, 0), (1500, 0)),
]}
CLASSIFICATION = {"ends": {}}


def _answer(qid, choice, **extra):
    base = {"qid": qid, "group": "x", "title": qid, "status": "ANSWERED", "choice": choice, "label": choice,
            "note": "", "by": "Blair Ashton", "at": "2026-11-10T01:02:03Z", "source": "blair-review-page"}
    base.update(extra)
    return base


def _pdf(path):
    c = canvas.Canvas(str(path), pagesize=landscape(A3))
    c.drawString(100, 500, "EXTRA SHEET")
    c.showPage()
    c.save()
    return path


def test_no_answers_still_builds_a_package_and_says_what_is_missing(tmp_path):
    report = run_pipeline(REGISTER, CLASSIFICATION, tmp_path, project_id="PRJ", package_id="PKG", issue_date=DATE)
    assert report["stages"]["ingest"].startswith("skipped")
    assert report["stages"]["run_sheets"]["sheets"] == 2 and report["stages"]["run_sheets"]["skipped"] == 1
    assert report["runs_with_cut_length"] == []
    assert report["stages"]["package"]["status"].startswith("NOT FOR FABRICATION")
    pages = PdfReader(str(tmp_path / "package.pdf")).pages
    assert len(pages) == report["stages"]["package"]["pages"] == 3 + 1 + 1 + 2   # front, plan, schedule, 2 run sheets


def test_answers_flow_through_to_a_cut_length_and_the_banner_stays(tmp_path):
    answers = {"answers": [
        _answer("rule-e1", "YES"),                      # B5 starts side-on against B7's web: a web cleat
        _answer("end-b5a-end", "BLOCK_WALL"),
        _answer("ded-table", "TABLE", values={"STEEL_BEAM_WEB_CLEAT": {"mm": 20, "varies": False},
                                              "BLOCK_WALL": {"mm": 10, "varies": False}}),
    ]}
    report = run_pipeline(REGISTER, CLASSIFICATION, tmp_path, project_id="PRJ", package_id="PKG", issue_date=DATE,
                          answers=answers, fabricators=["Blair Ashton"])
    assert report["stages"]["ingest"]["deduction_table_answered"] is True
    assert report["runs_with_cut_length"] == ["B5-a"]
    assert report["runs_without_cut_length"] == ["B7-C"]
    manifest = json.loads((tmp_path / "run-sheets" / "member-run-sheets-manifest.json").read_text())
    b5 = next(r for r in manifest["runs"] if r["instance"] == "B5-a")
    assert b5["cut_length_mm"] == 9000 - 20 - 10 and b5["cut_status"] == "SCALED_UNCONFIRMED"
    assert report["stages"]["package"]["status"].startswith("NOT FOR FABRICATION")


def test_answer_from_someone_not_named_as_fabricator_changes_nothing(tmp_path):
    answers = {"answers": [_answer("rule-e1", "YES", by="Someone Else"),
                           _answer("ded-table", "TABLE", by="Someone Else",
                                   values={"BLOCK_WALL": {"mm": 10, "varies": False}})]}
    report = run_pipeline(REGISTER, CLASSIFICATION, tmp_path, project_id="PRJ", package_id="PKG", issue_date=DATE,
                          answers=answers, fabricators=["Blair Ashton"])
    assert report["runs_with_cut_length"] == []
    assert len(report["stages"]["ingest"]["ignored"]) == 2


def test_answers_without_fabricator_names_are_refused(tmp_path):
    with pytest.raises(SystemExit):
        run_pipeline(REGISTER, CLASSIFICATION, tmp_path, project_id="PRJ", package_id="PKG", issue_date=DATE,
                     answers={"answers": [_answer("end-b5a-end", "BLOCK_WALL")]})


def test_extra_sheets_come_first_and_inputs_are_not_changed(tmp_path):
    before = json.dumps(REGISTER, sort_keys=True)
    extra = PackageSheet("SS-ARR-001", "ARRANGEMENT PLANS", _pdf(tmp_path / "arr.pdf"))
    run_pipeline(REGISTER, CLASSIFICATION, tmp_path / "out", project_id="PRJ", package_id="PKG", issue_date=DATE,
                 extra_sheets=[extra])
    assert json.dumps(REGISTER, sort_keys=True) == before
    text = PdfReader(str(tmp_path / "out" / "package.pdf")).pages[1].extract_text()
    assert text.index("SS-ARR-001") < text.index("SS-SCH-M-002")


def test_extra_sheet_argument_needs_three_parts():
    assert _parse_extra("A|B|c.pdf").drawing_number == "A"
    with pytest.raises(SystemExit):
        _parse_extra("A|B")


def test_arrangement_plan_is_rebuilt_from_the_register_and_leaves_out_timber_and_unplaced_runs():
    register = {"grid_mm_from_A_and_1": GRID, "entries": REGISTER["entries"] + [
        {**_entry("B9-n", "B9", "250UB31", (0, 0), (1000, 0)), "start_mm": {"x": 0, "y": None}}]}
    sheets, undrawn = arrangement_sheets_from_register(register)
    assert [r["mark"] for r in sheets[0]["runs"]] == ["B5", "B7"]       # timber B3 not drawn
    assert undrawn == ["B9-n: no usable start and end position"]


def test_pipeline_report_counts_the_rebuilt_plan_and_issues(tmp_path):
    report = run_pipeline(REGISTER, CLASSIFICATION, tmp_path, project_id="PRJ", package_id="PKG", issue_date=DATE)
    inputs = report["stages"]["inputs"]
    assert inputs["arrangement_sheets"] == 1 and inputs["connection_schedules"] is False
    issues = json.loads((tmp_path / "inputs" / "issues-list.json").read_text())["issues"]
    ends = [i for i in issues if i["field"] == "end_connection"]
    assert {i["entity"] for i in ends} == {"B5-a", "B7-C"} and all(i["owner"] == "FABRICATOR" for i in ends)


def test_earlier_answers_are_carried_over_by_id_and_never_created():
    first, _ = build_issues(REGISTER)
    target = first["issues"][0]
    answer = {"issue_id": target["issue_id"], "answered_by": "Blair Ashton", "claimed_role": "FABRICATOR",
              "identity_status": "ROLE_LIST_MEMBER", "answer_key": "CENTRELINE", "note": "n",
              "answered_at": "2026-11-09", "standing": "AUTHORITATIVE", "applied": True}
    prior = {"issues": [{**target, "status": "ANSWERED", "answers": [answer]},
                        {**target, "issue_id": "ISS-GONE", "status": "ANSWERED", "answers": [answer]}]}
    again, info = build_issues(REGISTER, prior_issues=prior)
    carried = next(i for i in again["issues"] if i["issue_id"] == target["issue_id"])
    assert carried["status"] == "ANSWERED" and carried["answers"][0]["answered_by"] == "Blair Ashton"
    assert carried["answers"][0]["approval_status"] == "NOT_AN_APPROVAL"
    assert info["answers_carried_over"] == [target["issue_id"]] and info["prior_issues_not_regenerated"] == ["ISS-GONE"]
    assert all(i["status"] == "OPEN" for i in again["issues"] if i["issue_id"] != target["issue_id"])


def test_connection_rows_make_the_connection_schedule_sheet(tmp_path):
    rows = {"bolt_rows": [], "weld_rows": [], "plate_rows": [
        {"part_id": "SS-PT-0001", "type": "ribbon plate", "detail": "24/S101", "thickness": "NOT ESTABLISHED",
         "width": "190", "length": "45", "grade": "NOT ESTABLISHED", "quantity": None, "mass_kg": None}]}
    report = run_pipeline(REGISTER, CLASSIFICATION, tmp_path, project_id="PRJ", package_id="PKG", issue_date=DATE,
                          connection_rows=rows)
    assert report["stages"]["inputs"]["connection_schedules"] is True
    assert "SS-SCH-C-001" in PdfReader(str(tmp_path / "package.pdf")).pages[1].extract_text()


def test_observation_answers_carry_over_only_when_the_source_name_matches():
    obs = [{"title": "How many times does each detail occur?", "question": "q", "entity": "job", "field": "quantity",
            "why_blocking": "w", "options": [], "evidence": [], "affects": [], "blocking": True}]
    first, _ = build_issues(REGISTER, observations=obs, observations_source="job-package")
    target = next(i for i in first["issues"] if i["source"] == "job-package")
    answer = {"issue_id": target["issue_id"], "answered_by": "Blair Ashton", "claimed_role": "FABRICATOR",
              "identity_status": "ROLE_LIST_MEMBER", "answer_key": "OTHER", "note": "n", "answered_at": "2026-11-09",
              "standing": "AUTHORITATIVE", "applied": True}
    prior = {"issues": [{**target, "status": "ANSWERED", "answers": [answer]}]}
    _, same = build_issues(REGISTER, observations=obs, prior_issues=prior, observations_source="job-package")
    _, other = build_issues(REGISTER, observations=obs, prior_issues=prior)
    assert same["answers_carried_over"] == [target["issue_id"]]
    assert other["answers_carried_over"] == [] and other["prior_issues_not_regenerated"] == [target["issue_id"]]


def test_observation_can_keep_an_earlier_issue_id():
    obs = [{"title": "T", "question": "q", "entity": "job", "field": "quantity", "why_blocking": "w",
            "options": [], "evidence": [], "affects": [], "blocking": True, "issue_id": "ISS-KEEPME"}]
    out, _ = build_issues(REGISTER, observations=obs)
    assert "ISS-KEEPME" in {i["issue_id"] for i in out["issues"]}


def test_a_design_package_adds_plate_sheets_and_dxf_files_and_says_what_it_skipped(tmp_path):
    from tests.test_real_world_m8_package_model_integration import _build_real
    package = _build_real()
    report = run_pipeline(REGISTER, CLASSIFICATION, tmp_path, project_id="PRJ", package_id="PKG", issue_date=DATE,
                          design_package=package)
    parts = report["stages"]["parts"]
    assert parts["sheets"] == parts["dxf_files"] >= 1
    assert parts["sheets"] + len(parts["skipped"]) == len(package.parts)
    assert all(item["reason"] for item in parts["skipped"])
    assert len(list((tmp_path / "parts").glob("*.dxf"))) == parts["sheets"]
    pages = PdfReader(str(tmp_path / "package.pdf")).pages
    assert len(pages) == report["stages"]["package"]["pages"] == 3 + 1 + 1 + 2 + parts["sheets"]
    assert report["stages"]["package"]["status"].startswith("NOT FOR FABRICATION")


def test_without_a_design_package_the_parts_stage_says_it_was_skipped(tmp_path):
    report = run_pipeline(REGISTER, CLASSIFICATION, tmp_path, project_id="PRJ", package_id="PKG", issue_date=DATE)
    assert report["stages"]["parts"].startswith("skipped")
    assert not (tmp_path / "parts").exists()


def test_a_shops_confirmed_hole_size_reaches_the_plate_sheets_through_the_pipeline(tmp_path):
    from app.cad_engine import shop_library_store as lib
    from tests.test_real_world_m8_package_model_integration import _build_real
    store = lib.new_store()
    lib.confirm(store, "Urban", "hole_diameter_for_bolt_mm", "M16", 20, by="Blair Ashton", on="2026-11-10",
                fabricators=["Blair Ashton"])
    store_path = lib.save_store(store, tmp_path / "lib.json")
    report = run_pipeline(REGISTER, CLASSIFICATION, tmp_path / "out", project_id="PRJ", package_id="PKG",
                          issue_date=DATE, design_package=_build_real(), shop="Urban", library_store=store_path)
    assert report["stages"]["parts"]["practice"].endswith("+Urban")
    assert report["stages"]["package"]["standing_notes_sheet"] is True


def test_assembly_sheets_are_built_for_used_ends_with_a_printed_detail_and_join_the_package(tmp_path):
    classification = {"ends": {"B5-a": {"start": {"type": "TIMBER_FRAMING", "basis": "PRINTED_DETAIL",
                                                  "evidence": "Detail 20/S101 bubble: test"},
                                        "end": {"type": None, "basis": "UNKNOWN", "evidence": ""}}}}
    rows = {"bolt_rows": [{"connection_id": "SS-CX-1", "detail": "20/S101", "type": "bolted", "parts": "SS-PT-1",
                           "size": "M20", "grade": "8.8/S", "qty_per_detail": 2, "hole": "22 (ASSUMED R1)", "remarks": "", "grade_status": "FACT",
                           "hole_status": "ASSUMED_STANDARD_PRACTICE"}],
            "weld_rows": [], "plate_rows": []}
    report = run_pipeline(REGISTER, classification, tmp_path, project_id="PRJ", package_id="PKG", issue_date=DATE,
                          connection_rows=rows)
    assert report["stages"]["assemblies"]["details"] == ["20"]
    assert (tmp_path / "assemblies" / "SS-ASM-D20.pdf").exists()
    assert report["stages"]["package"]["status"].startswith("NOT FOR FABRICATION")


def test_rows_read_by_a_model_are_named_as_unconfirmed_in_the_report(tmp_path):
    rows = {"bolt_rows": [{"connection_id": "SS-RD-S1-D20-B1", "detail": "20/S101", "type": "fastener", "parts": "—",
                           "size": "M20", "grade": "8.8/S", "grade_status": "FACT", "qty_per_detail": 2,
                           "hole": "NOT ESTABLISHED", "hole_status": "NOT_ESTABLISHED", "remarks": "",
                           "read_status": "MODEL_READING_UNCONFIRMED", "read_by": "some-model", "read_on": "2026-11-11"}],
            "weld_rows": [], "plate_rows": []}
    report = run_pipeline(REGISTER, CLASSIFICATION, tmp_path, project_id="PRJ", package_id="PKG", issue_date=DATE,
                          connection_rows=rows)
    assert report["connection_rows_read_by"] == [{"reader": "some-model", "read_on": "2026-11-11"}]
    text = " ".join(p.extract_text() for p in PdfReader(str(tmp_path / "inputs" / "connection-schedules.pdf")).pages)
    assert "HAVE NOT BEEN CONFIRMED BY A PERSON" in text
