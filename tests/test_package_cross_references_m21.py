"""M2.1 (T1.3): cross-references come only from recorded joins, and every one resolves."""
from __future__ import annotations

import dataclasses
import datetime
import json

import pytest
from pypdf import PdfReader
from reportlab.lib.pagesizes import A3, landscape
from reportlab.pdfgen import canvas

from app.cad_engine import shop_package_assembler as pa
from app.cad_engine.package_cross_references import add_cross_references

D = datetime.date(2026, 11, 23)
SCHED, CONN, BOLT = "SS-SCH-M-002", "SS-SCH-C-001", "SS-BLT-001"


def sheet(number, **kw):
    return pa.PackageSheet(number, "T", pa.Path(f"/nowhere/{number}.pdf"), **kw)


def package(*extra):
    return [sheet(n) for n in (SCHED, CONN, BOLT, "SS-MBR-B5-a", "SS-MBR-B7-c", "SS-ASM-D20")] + list(extra)


RUNS = [{"instance": "B5-a", "drawing_number": "SS-MBR-B5-a", "end_bolts": [{"side": "START"}]},
        {"instance": "B7-c", "drawing_number": "SS-MBR-B7-c", "end_bolts": []}]
ASSEMBLIES = [{"drawing_number": "SS-ASM-D20", "number": "20", "members": [{"run": "B5-a", "side": "START"}]}]
ROWS = {"bolt_rows": [{"detail": "20/S101"}], "plate_rows": []}


def make(sheets=None, **kw):
    args = dict(runs=RUNS, assemblies=ASSEMBLIES, connection_rows=ROWS, schedule_number=SCHED,
                connection_schedule_number=CONN, bolt_list_number=BOLT)
    args.update(kw)
    return add_cross_references(sheets if sheets is not None else package(), **args)


def by(sheets):
    return {s.drawing_number: s for s in sheets}


def test_member_and_assembly_name_each_other_and_the_detail():
    out, summary = make()
    s = by(out)
    assert s["SS-MBR-B5-a"].assembly_drawings == ("SS-ASM-D20",)
    assert s["SS-ASM-D20"].member_drawings == ("SS-MBR-B5-a",)
    assert s["SS-ASM-D20"].source_detail == "DETAIL 20"
    assert s["SS-ASM-D20"].connection_drawings == (CONN,)
    assert s["SS-MBR-B7-c"].assembly_drawings == ()


def test_a_member_with_end_bolts_names_the_bolt_list_and_the_connection_schedule():
    s = by(make()[0])
    assert s["SS-MBR-B5-a"].connection_drawings == (CONN, BOLT)
    assert s[BOLT].member_drawings == ("SS-MBR-B5-a",)


def test_a_member_without_end_bolts_has_no_connection_reference():
    s = by(make()[0])
    assert s["SS-MBR-B7-c"].connection_drawings == ()


def test_the_run_schedule_lists_every_member_sheet():
    s = by(make()[0])
    assert s[SCHED].member_drawings == ("SS-MBR-B5-a", "SS-MBR-B7-c")


def test_summary_counts():
    out, summary = make()
    assert summary["sheets"] == len(out) == 6
    assert summary["references_made"] == sum(
        len(x.member_drawings) + len(x.part_drawings) + len(x.assembly_drawings)
        + len(x.connection_drawings) for x in out)
    assert summary["sheets_with_references"] == sum(1 for x in out if (
        x.member_drawings or x.part_drawings or x.assembly_drawings or x.connection_drawings))


def test_a_sheet_not_in_the_package_is_never_referenced():
    sheets = [s for s in package() if s.drawing_number not in (CONN, BOLT)]
    out, _ = make(sheets)
    names = {n for s in out for n in (*s.member_drawings, *s.part_drawings, *s.assembly_drawings,
                                      *s.connection_drawings)}
    assert CONN not in names and BOLT not in names
    assert pa.identity_problems(out) == []


def test_a_run_whose_member_sheet_is_not_in_the_package_is_skipped():
    sheets = [s for s in package() if s.drawing_number != "SS-MBR-B5-a"]
    out, _ = make(sheets)
    assert "SS-MBR-B5-a" not in {n for s in out for n in s.member_drawings}
    assert by(out)["SS-ASM-D20"].member_drawings == ()


def test_an_assembly_not_in_the_package_is_skipped():
    sheets = [s for s in package() if s.drawing_number != "SS-ASM-D20"]
    out, _ = make(sheets)
    assert by(out)["SS-MBR-B5-a"].assembly_drawings == ()


def test_parts_and_the_connection_schedule_refer_to_each_other_through_a_plate_row():
    sheets = package(sheet("SS-DWG-P-AAAA"), sheet("SS-DWG-P-BBBB"))
    rows = {"plate_rows": [{"part_id": "SS-PT-1"}, {"detail": "no part id"}, {"part_id": "SS-PT-X"}]}
    parts = [{"part_id": "SS-PT-1", "drawing_number": "SS-DWG-P-AAAA"},
             {"part_id": "SS-PT-2", "drawing_number": "SS-DWG-P-BBBB"}]
    s = by(make(sheets, connection_rows=rows, parts_written=parts)[0])
    assert s[CONN].part_drawings == ("SS-DWG-P-AAAA",)
    assert s["SS-DWG-P-AAAA"].connection_drawings == (CONN,)
    assert s["SS-DWG-P-BBBB"].connection_drawings == ()          # no plate row names SS-PT-2


def test_a_part_is_never_tied_to_a_member_without_a_record():
    sheets = package(sheet("SS-DWG-P-AAAA"))
    parts = [{"part_id": "SS-PT-1", "drawing_number": "SS-DWG-P-AAAA"}]
    out, _ = make(sheets, parts_written=parts)
    assert by(out)["SS-DWG-P-AAAA"].member_drawings == ()
    assert all("SS-DWG-P-AAAA" not in s.part_drawings for s in out if s.drawing_number.startswith("SS-MBR"))


def test_existing_references_are_kept_not_overwritten():
    sheets = package()
    sheets[3] = dataclasses.replace(sheets[3], assembly_drawings=("SS-ASM-D99",))
    s = by(make(sheets)[0])
    assert s["SS-MBR-B5-a"].assembly_drawings == ("SS-ASM-D99",)


def test_no_duplicates_when_two_ends_of_one_run_share_an_assembly():
    asm = [{"drawing_number": "SS-ASM-D20", "number": "20",
            "members": [{"run": "B5-a", "side": "START"}, {"run": "B5-a", "side": "END"}]}]
    s = by(make(assemblies=asm)[0])
    assert s["SS-MBR-B5-a"].assembly_drawings == ("SS-ASM-D20",)
    assert s["SS-ASM-D20"].member_drawings == ("SS-MBR-B5-a",)


def test_no_inputs_means_no_references_and_unchanged_sheets():
    sheets = package()
    out, summary = add_cross_references(sheets, runs=[], assemblies=[], connection_rows=None)
    assert out == sheets and summary["references_made"] == 0


def test_a_sheet_never_refers_to_itself():
    out, _ = make()
    for s in out:
        assert s.drawing_number not in (*s.member_drawings, *s.part_drawings, *s.assembly_drawings,
                                        *s.connection_drawings)


def test_every_reference_made_resolves_in_the_package_checks():
    assert pa.identity_problems(make()[0]) == []


def test_a_sheet_with_no_changes_is_the_same_object():
    sheets = package()
    out, _ = make(sheets)
    assert by(out)["SS-MBR-B7-c"] is by(sheets)["SS-MBR-B7-c"]


# --------------------------------------------------------------------------- through the pipeline
def test_pipeline_with_canonical_ids_fills_the_register_references(tmp_path):
    from scripts.run_package_pipeline import run_pipeline
    from tests.test_run_package_pipeline import DATE as PD, REGISTER

    classification = {"ends": {"B5-a": {"start": {"type": "TIMBER_FRAMING", "basis": "PRINTED_DETAIL",
                                                  "evidence": "Detail 20/S101 bubble: test"},
                                        "end": {"type": None, "basis": "UNKNOWN", "evidence": ""}}}}
    rows = {"bolt_rows": [{"connection_id": "SS-CX-1", "detail": "20/S101", "type": "bolted",
                           "parts": "SS-PT-1", "size": "M20", "grade": "8.8/S", "qty_per_detail": 2,
                           "hole": "22 (ASSUMED R1)", "remarks": "", "grade_status": "FACT",
                           "hole_status": "ASSUMED_STANDARD_PRACTICE"}],
            "weld_rows": [], "plate_rows": []}
    reg = tmp_path / "ids.json"
    report = run_pipeline(REGISTER, classification, tmp_path / "out", project_id="PRJ",
                          package_id="PKG", issue_date=PD, connection_rows=rows, identity_register=reg)
    refs = report["cross_references"]
    assert refs["references_made"] >= 4 and refs["sheets_with_references"] >= 3
    assert report["identities"]["unassigned"] == []
    text = " ".join((p.extract_text() or "") for p in PdfReader(str(tmp_path / "out" / "package.pdf")).pages)
    assert "ASSEMBLY: SS-ASM-D20" in text.replace("\n", " ") or "SS-ASM-D20" in text
    assert "MEMBER: SS-MBR-" in text.replace("\n", " ")
    assert "NONE RECORDED" in text


def test_pipeline_without_canonical_ids_makes_no_references(tmp_path):
    from scripts.run_package_pipeline import run_pipeline
    from tests.test_run_package_pipeline import DATE as PD, REGISTER

    report = run_pipeline(REGISTER, {"ends": {}}, tmp_path, project_id="PRJ", package_id="PKG",
                          issue_date=PD)
    assert "cross_references" not in report and "identities" not in report


def test_canonical_ids_flag_keeps_the_register_in_the_output_folder(tmp_path):
    import subprocess
    import sys

    reg = tmp_path / "register.json"
    from tests.test_run_package_pipeline import REGISTER
    reg.write_text(json.dumps(REGISTER))
    cls = tmp_path / "cls.json"
    cls.write_text(json.dumps({"ends": {}}))
    out = tmp_path / "out"
    done = subprocess.run(
        [sys.executable, "-m", "scripts.run_package_pipeline", "--register", str(reg),
         "--classification", str(cls), "--out-dir", str(out), "--canonical-ids",
         "--date", "2026-11-23"], capture_output=True, text=True,
        cwd=str(__import__("pathlib").Path(__file__).resolve().parents[1]))
    assert done.returncode == 0, done.stderr[-800:]
    data = json.loads((out / "identity-register.json").read_text())
    assert data["scheme_status"].startswith("APPROVED_BY_CHAD_SUNDE_2026-11-23")


def test_the_self_reference_guard_holds_even_with_odd_numbers():
    out, _ = make(connection_schedule_number="SS-ASM-D20")
    assert "SS-ASM-D20" not in by(out)["SS-ASM-D20"].connection_drawings


def test_the_reverse_reference_runs_member_to_assembly_for_every_member():
    asm = [{"drawing_number": "SS-ASM-D20", "number": "20",
            "members": [{"run": "B5-a", "side": "START"}, {"run": "B7-c", "side": "END"}]}]
    s = by(make(assemblies=asm)[0])
    assert s["SS-MBR-B5-a"].assembly_drawings == ("SS-ASM-D20",) == s["SS-MBR-B7-c"].assembly_drawings


def test_a_run_schedule_not_in_the_package_is_never_referenced():
    sheets = [s for s in package() if s.drawing_number != SCHED]
    out, _ = make(sheets)
    names = {n for s in out for n in (*s.member_drawings, *s.part_drawings, *s.assembly_drawings,
                                      *s.connection_drawings)}
    assert SCHED not in names and SCHED not in by(out)
    assert by(out)["SS-MBR-B5-a"].member_drawings == ()


def test_a_part_sheet_not_in_the_package_is_never_referenced():
    rows = {"plate_rows": [{"part_id": "SS-PT-1"}]}
    parts = [{"part_id": "SS-PT-1", "drawing_number": "SS-DWG-P-GONE"}]
    out, _ = make(package(), connection_rows=rows, parts_written=parts)
    assert by(out)[CONN].part_drawings == ()
    assert pa.identity_problems(out) == []
