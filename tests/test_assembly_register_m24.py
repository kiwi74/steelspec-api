"""M2.4 (T4.1, T4.2, T4.3): assembly candidate register, fit gate, assembly schedule sheet."""
from __future__ import annotations

import copy
import datetime
import math

import pytest
from pypdf import PdfReader

from app.cad_engine.assembly_register import (
    FITTED, NOT_ASSIGNED, NOT_ESTABLISHED, NOT_FITTED, build_assembly_register, fit_status,
)
from app.cad_engine.shop_assembly_schedule import ASSEMBLY_SCHEDULE_NUMBER, render_assembly_schedule

D = datetime.date(2026, 11, 23)


def end(type_="BOLTED", basis="PRINTED_DETAIL", evidence="Detail 20/S101 bubble: x"):
    return {"type": type_, "basis": basis, "evidence": evidence}


def asm(**kw):
    base = {"drawing_number": "SS-ASM-D20", "number": "20", "section": "250UB31",
            "members": [{"run": "B5-a", "side": "START"}],
            "plates": [{"part_id": "SS-PT-1", "member_run": "B5-a", "contact_source": "E-07"}],
            "bolts": [{"detail": "20/S101"}], "welds": [],
            "placements": [{"run": "B5-a", "side": "START", "x_mm": 0, "y_mm": 0, "z_mm": 0,
                            "rotation_deg": 90, "source": "S101 detail 20"}]}
    base.update(kw)
    return base


# ------------------------------------------------------------------------------------ fit gate
def test_fitted_only_when_everything_is_established():
    assert fit_status(asm()) == (FITTED, [])


def test_no_placements_means_not_fitted_with_a_reason_per_member():
    status, reasons = fit_status(asm(placements=[], members=[{"run": "B5-a", "side": "START"},
                                                             {"run": "B7-c", "side": "END"}]))
    assert status == NOT_FITTED
    assert "NO PLACEMENT FOR MEMBER B5-a START" in reasons and "NO PLACEMENT FOR MEMBER B7-c END" in reasons


@pytest.mark.parametrize("field", ["x_mm", "y_mm", "z_mm", "rotation_deg"])
@pytest.mark.parametrize("bad", [None, True, "12", math.nan, math.inf, [1]])
def test_each_placement_field_must_be_a_finite_number(field, bad):
    a = asm()
    a["placements"][0][field] = bad
    status, reasons = fit_status(a)
    assert status == NOT_FITTED
    assert any(field.upper() in r for r in reasons)


def test_zero_is_a_valid_coordinate():
    a = asm()
    a["placements"][0].update(x_mm=0, y_mm=0.0, z_mm=0, rotation_deg=0)
    assert fit_status(a)[0] == FITTED


@pytest.mark.parametrize("source", [None, "", "   ", 5])
def test_a_placement_needs_a_named_source(source):
    a = asm()
    a["placements"][0]["source"] = source
    status, reasons = fit_status(a)
    assert status == NOT_FITTED and any("NO SOURCE DRAWING" in r for r in reasons)


def test_a_plate_must_name_a_member_of_this_assembly():
    a = asm()
    a["plates"][0]["member_run"] = None
    assert any("NOT ASSOCIATED" in r for r in fit_status(a)[1])
    a["plates"][0]["member_run"] = "OTHER"
    assert any("NOT A MEMBER OF THIS ASSEMBLY" in r for r in fit_status(a)[1])


@pytest.mark.parametrize("contact", [None, "", " "])
def test_a_plate_needs_contact_evidence(contact):
    a = asm()
    a["plates"][0]["contact_source"] = contact
    assert any("NO CONTACT EVIDENCE" in r for r in fit_status(a)[1])


def test_no_plate_or_no_member_is_never_fitted():
    assert any("NO PLATE" in r for r in fit_status(asm(plates=[]))[1])
    status, reasons = fit_status(asm(members=[], placements=[]))
    assert status == NOT_FITTED and any("NO MEMBER END" in r for r in reasons)


def test_a_placement_for_a_different_end_does_not_count():
    a = asm()
    a["placements"][0]["side"] = "END"
    assert fit_status(a)[0] == NOT_FITTED


def test_the_gate_does_not_change_its_input():
    a = asm()
    before = copy.deepcopy(a)
    fit_status(a)
    assert a == before


# ------------------------------------------------------------------------------------ register
def run(instance, start=None, end_=None, section="250UB31"):
    return {"instance": instance, "section": section, "start": start or end(), "end": end_ or {}}


ROWS = {"bolt_rows": [{"detail": "20/S101"}], "plate_rows": [], "weld_rows": []}


def test_one_row_per_assembly_with_no_mark_and_no_quantity():
    reg = build_assembly_register([asm(placements=[])], [run("B5-a")], ROWS)
    row = reg["rows"][0]
    assert row["mark"] == NOT_ASSIGNED and row["quantity"] == NOT_ESTABLISHED
    assert row["members"] == ["B5-a START"] and row["member_end_count"] == 1
    assert row["fit_status"] == NOT_FITTED and row["fit_reasons"]
    assert (row["plate_records"], row["bolt_records"], row["weld_records"]) == (1, 1, 0)


def test_no_assembly_without_evidence():
    reg = build_assembly_register([], [run("B5-a")], ROWS)
    assert reg["rows"] == []
    assert reg["summary"]["assembly_rows"] == 0


def test_summary_counts_ends_and_never_a_quantity():
    two = asm(members=[{"run": "B5-a", "side": "START"}, {"run": "B6-a", "side": "END"}])
    reg = build_assembly_register([two, asm(drawing_number="SS-ASM-D21", number="21")], [], ROWS)
    s = reg["summary"]
    assert s["assembly_rows"] == 2 and s["member_ends_listed"] == 3
    assert "quantity" not in s and "total" not in " ".join(s)
    assert s["fitted"] + s["not_fitted"] == 2


def test_a_named_detail_with_no_connection_record_is_listed_with_the_reason():
    runs = [run("B5-a", start=end(evidence="Detail 31/S101 bubble: x"))]
    reg = build_assembly_register([], runs, ROWS)
    assert reg["not_assembled"] == [{"run": "B5-a", "side": "START", "detail": "31",
                                     "reason": "NO CONNECTION RECORD HELD FOR DETAIL 31"}]


def test_an_end_with_unknown_type_is_listed_not_used():
    runs = [run("B5-a", start=end(type_="UNKNOWN"))]
    reg = build_assembly_register([], runs, ROWS)
    assert "NOT ESTABLISHED" in reg["not_assembled"][0]["reason"]
    runs = [run("B5-a", start=end(basis=""))]
    assert build_assembly_register([], runs, ROWS)["not_assembled"][0]["reason"].startswith("END TYPE")


def test_a_detail_recorded_only_away_from_a_member_end_says_so():
    runs = [run("B5-a")]
    reg = build_assembly_register([], runs, ROWS)
    # connection rows exist for detail 20 but no assembly was built from them
    assert reg["not_assembled"][0]["reason"] == "DETAIL 20 IS RECORDED ONLY AWAY FROM A MEMBER END"


def test_ends_that_name_no_detail_are_counted_not_listed():
    runs = [run("B5-a", start=end(evidence="plan reading"), end_={"type": None, "basis": "UNKNOWN",
                                                                  "evidence": ""})]
    reg = build_assembly_register([], runs, ROWS)
    assert reg["not_assembled"] == [] and reg["ends_without_detail_reference"] == 2
    assert reg["summary"]["ends_without_detail_reference"] == 2


def test_an_end_already_in_an_assembly_is_not_listed_again():
    reg = build_assembly_register([asm()], [run("B5-a")], ROWS)
    assert reg["not_assembled"] == []


def test_nothing_is_grouped_by_proximity_or_section():
    runs = [run("B5-a", start=end(evidence="Detail 20/S101 bubble: x")),
            run("B6-a", start=end(evidence="near B5-a, same section"))]
    reg = build_assembly_register([asm()], runs, ROWS)
    assert reg["rows"][0]["members"] == ["B5-a START"]
    assert reg["ends_without_detail_reference"] == 3


def test_the_register_does_not_change_its_inputs():
    a, r = [asm()], [run("B5-a")]
    before = copy.deepcopy((a, r))
    build_assembly_register(a, r, ROWS)
    assert (a, r) == before


# ------------------------------------------------------------------------------------ sheet
def pdf_text(path):
    return " ".join((p.extract_text() or "") for p in PdfReader(str(path)).pages)


def test_the_schedule_sheet_says_not_fitted_not_assigned_and_no_quantity(tmp_path):
    reg = build_assembly_register([asm(placements=[])], [run("B5-a"), run("B6-a", start=end(evidence="Detail 31/S1"))],
                                  ROWS)
    out = render_assembly_schedule(tmp_path / "s.pdf", register=reg, package_id="PKG", project_id="PRJ", issue_date=D)
    text = pdf_text(out).replace("\n", " ")
    assert ASSEMBLY_SCHEDULE_NUMBER == "SS-SCH-A-001" and "SS-SCH-A-001" in text
    assert "SS-ASM-D20" in text and "NOT FITTED" in text and "NOT ASSIGNED" in text
    assert "NOT ESTABLISHED" in text and "NO CONNECTION RECORD HELD FOR DETAIL 31" in text
    assert "NOT FOR FABRICATION" in text
    assert "NOT AN ASSEMBLY MARK" in text


def test_a_fitted_assembly_prints_fitted(tmp_path):
    reg = build_assembly_register([asm()], [], ROWS)
    out = render_assembly_schedule(tmp_path / "s.pdf", register=reg, package_id="P", project_id="J", issue_date=D)
    text = pdf_text(out).replace("\n", " ")
    assert "FITTED" in text and "ALL PLACEMENTS AND ASSOCIATIONS ESTABLISHED" in text


def test_pages_split_at_the_row_limit(tmp_path):
    many = [asm(drawing_number=f"SS-ASM-D{n}", number=str(n)) for n in range(30)]
    reg = build_assembly_register(many, [], ROWS)
    out = render_assembly_schedule(tmp_path / "s.pdf", register=reg, package_id="P", project_id="J", issue_date=D)
    assert len(PdfReader(str(out)).pages) == 2
    assert "(1 OF 2)" in pdf_text(out)


def test_nothing_to_schedule_raises(tmp_path):
    with pytest.raises(ValueError):
        render_assembly_schedule(tmp_path / "s.pdf", register={"rows": [], "not_assembled": []},
                                 package_id="P", project_id="J", issue_date=D)


def test_the_sheet_counts_ends_with_no_detail(tmp_path):
    reg = build_assembly_register([asm()], [run("B5-a", start=end(evidence="plan"))], ROWS)
    out = render_assembly_schedule(tmp_path / "s.pdf", register=reg, package_id="P", project_id="J", issue_date=D)
    assert "2 MEMBER ENDS NAME NO DETAIL" in pdf_text(out).replace("\n", " ")


# ------------------------------------------------------------------------------------ pipeline
def _classification():
    return {"ends": {"B5-a": {"start": {"type": "TIMBER_FRAMING", "basis": "PRINTED_DETAIL",
                                        "evidence": "Detail 20/S101 bubble: test"},
                              "end": {"type": None, "basis": "UNKNOWN", "evidence": ""}}}}


def _rows():
    return {"bolt_rows": [{"connection_id": "SS-CX-1", "detail": "20/S101", "type": "bolted", "parts": "SS-PT-1",
                           "size": "M20", "grade": "8.8/S", "qty_per_detail": 2, "hole": "22 (ASSUMED R1)",
                           "remarks": "", "grade_status": "FACT", "hole_status": "ASSUMED_STANDARD_PRACTICE"}],
            "weld_rows": [], "plate_rows": []}


def _run(tmp_path, **kw):
    from scripts.run_package_pipeline import run_pipeline
    from tests.test_run_package_pipeline import DATE as PD, REGISTER
    return run_pipeline(REGISTER, _classification(), tmp_path, project_id="PRJ", package_id="PKG",
                        issue_date=PD, connection_rows=_rows(), **kw)


def test_default_pipeline_has_no_assembly_schedule(tmp_path):
    report = _run(tmp_path)
    assert "assembly_schedule" not in report["stages"]
    assert not (tmp_path / "assemblies" / "SS-SCH-A-001.pdf").exists()
    assert "SS-SCH-A-001" not in pdf_text(tmp_path / "package.pdf")


def test_flag_adds_the_schedule_to_the_package_and_report(tmp_path):
    report = _run(tmp_path, assembly_schedule=True)
    assert report["stages"]["assembly_schedule"]["assembly_rows"] == 1
    assert report["stages"]["assembly_schedule"]["not_fitted"] == 1
    assert (tmp_path / "assemblies" / "SS-SCH-A-001.pdf").exists()
    assert "SS-SCH-A-001" in pdf_text(tmp_path / "package.pdf")
    assert report["stages"]["package"]["status"].startswith("NOT FOR FABRICATION")


def test_flag_with_nothing_to_assemble_adds_no_sheet(tmp_path):
    from scripts.run_package_pipeline import run_pipeline
    from tests.test_run_package_pipeline import DATE as PD, REGISTER
    report = run_pipeline(REGISTER, {"ends": {}}, tmp_path, project_id="PRJ", package_id="PKG",
                          issue_date=PD, assembly_schedule=True)
    assert report["stages"]["assembly_schedule"]["assembly_rows"] == 0
    assert not (tmp_path / "assemblies" / "SS-SCH-A-001.pdf").exists()


def test_canonical_ids_give_the_schedule_its_own_class_and_it_lists_the_assembly_sheets(tmp_path):
    from app.cad_engine.drawing_identity import CLASS_CODES, class_for_legacy_number, IdentityRegister
    assert "SCH-A" in CLASS_CODES and class_for_legacy_number("SS-SCH-A-001") == "SCH-A"
    report = _run(tmp_path, assembly_schedule=True, identity_register=tmp_path / "ids.json")
    assert report["identities"]["unassigned"] == []
    data = IdentityRegister.from_mapping(__import__("json").loads((tmp_path / "ids.json").read_text()))
    assert data.resolve("SS-SCH-A-001").canonical_id.startswith("SS-SCH-A-")
    text = pdf_text(tmp_path / "package.pdf").replace("\n", " ")
    assert "SS-SCH-A-001" in text and "SS-ASM-" in text


def test_cross_references_put_the_assembly_sheets_on_the_schedule():
    from app.cad_engine import shop_package_assembler as pa
    from app.cad_engine.package_cross_references import add_cross_references
    sheets = [pa.PackageSheet(n, "T", pa.Path(f"/x/{n}.pdf")) for n in ("SS-SCH-A-001", "SS-ASM-D20", "SS-ASM-D21")]
    asms = [{"drawing_number": "SS-ASM-D20", "number": "20", "members": []},
            {"drawing_number": "SS-ASM-D21", "number": "21", "members": []},
            {"drawing_number": "SS-ASM-D99", "number": "99", "members": []}]
    out, _ = add_cross_references(sheets, runs=[], assemblies=asms, connection_rows=None,
                                  assembly_schedule_number="SS-SCH-A-001")
    sched = {s.drawing_number: s for s in out}["SS-SCH-A-001"]
    assert sched.assembly_drawings == ("SS-ASM-D20", "SS-ASM-D21")
    assert pa.identity_problems(out) == []
    out, _ = add_cross_references(sheets[1:], runs=[], assemblies=asms, connection_rows=None,
                                  assembly_schedule_number="SS-SCH-A-001")
    assert all(not s.assembly_drawings for s in out)


def test_an_end_side_member_with_its_own_end_placement_is_fitted():
    a = asm(members=[{"run": "B5-a", "side": "END"}],
            placements=[{"run": "B5-a", "side": "END", "x_mm": 1, "y_mm": 2, "z_mm": 3,
                         "rotation_deg": 0, "source": "S101"}])
    assert fit_status(a) == (FITTED, [])
