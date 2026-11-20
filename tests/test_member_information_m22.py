"""M2.2 first slice: deduction confirmation gate, length and property provenance, fabrication marks.

Everything new is opt-in; the existing behaviour is pinned by the older test files.
"""
from __future__ import annotations

import ast
import datetime
import inspect
import math
import os
from pathlib import Path

import pytest

os.environ.setdefault("SUPABASE_URL", "https://practice.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "practice-placeholder-not-a-credential")

from app.cad_engine import end_connection_deductions as ed  # noqa: E402
from app.cad_engine import fabrication_marks as fm  # noqa: E402
from app.cad_engine import member_information as mi  # noqa: E402
from app.cad_engine.member_run_sheets import build_run_sheets, render_run_sheets  # noqa: E402

DATE = datetime.date(2026, 11, 20)
SRC = "Blair, review checklist, 9 Nov 2026"


def _table(confirmed=("COLUMN_FLANGE", "TIMBER_FRAMING"), **deductions):
    entries = {}
    for end_type, mm in deductions.items():
        item = {"deduction_mm": mm, "source": SRC}
        if end_type in confirmed:
            item.update(confirmed_by="Blair Ashton", confirmed_on="2026-11-20")
        entries[end_type] = item
    return ed.table_from_mapping({"entries": entries})


def _cut(table, *, grid=5911, status="SCALED_UNCONFIRMED", start="COLUMN_FLANGE", end="TIMBER_FRAMING",
         require=False):
    return ed.cut_length(grid_length_mm=grid, grid_length_status=status, start_type=start, end_type=end,
                         table=table, require_confirmed=require)


# ------------------------------------------------------------------ deduction confirmation (T2.3)
def test_entry_confirmed_needs_a_name_and_a_date():
    base = dict(end_type="COLUMN_FLANGE", deduction_mm=10.0, source=SRC)
    assert ed.DeductionEntry(**base, confirmed_by="Blair", confirmed_on="2026-11-20").confirmed
    assert not ed.DeductionEntry(**base).confirmed
    assert not ed.DeductionEntry(**base, confirmed_by="Blair").confirmed
    assert not ed.DeductionEntry(**base, confirmed_on="2026-11-20").confirmed
    assert not ed.DeductionEntry(**base, confirmed_by="  ", confirmed_on="2026-11-20").confirmed
    assert not ed.DeductionEntry(**base, confirmed_by="Blair", confirmed_on="  ").confirmed


@pytest.mark.parametrize("junk", [True, 5, 1.5, ["Blair"], {"a": 1}, None])
def test_non_string_confirmation_fields_are_ignored_when_reading_a_table(junk):
    table = ed.table_from_mapping({"entries": {"COLUMN_FLANGE": {
        "deduction_mm": 10, "source": SRC, "confirmed_by": junk, "confirmed_on": junk}}})
    entry = table.get("COLUMN_FLANGE")
    assert entry.confirmed_by == "" and entry.confirmed_on == "" and not entry.confirmed


def test_table_reads_confirmation_and_rule_id():
    table = ed.table_from_mapping({"entries": {"COLUMN_FLANGE": {
        "deduction_mm": 10, "source": SRC, "confirmed_by": " Blair Ashton ", "confirmed_on": "2026-11-20",
        "rule_id": "R12"}}})
    entry = table.get("COLUMN_FLANGE")
    assert (entry.confirmed_by, entry.confirmed_on, entry.rule_id) == ("Blair Ashton", "2026-11-20", "R12")
    assert entry.confirmed


def test_default_cut_length_is_unchanged_by_the_new_fields():
    table = _table(confirmed=(), COLUMN_FLANGE=10, TIMBER_FRAMING=0)
    result = _cut(table)
    assert result.length_mm == 5901 and result.status == "SCALED_UNCONFIRMED"


def test_require_confirmed_withholds_a_cut_length_without_confirmation():
    table = _table(confirmed=(), COLUMN_FLANGE=10, TIMBER_FRAMING=0)
    result = _cut(table, require=True)
    assert result.length_mm is None and result.status == "NOT_ESTABLISHED"
    assert result.reason == "DEDUCTION FOR COLUMN_FLANGE AND TIMBER_FRAMING NOT CONFIRMED BY A NAMED PERSON"
    assert result.start_deduction_mm == 10 and result.end_deduction_mm == 0


def test_require_confirmed_names_only_the_unconfirmed_end_type():
    table = _table(confirmed=("COLUMN_FLANGE",), COLUMN_FLANGE=10, TIMBER_FRAMING=0)
    result = _cut(table, require=True)
    assert result.length_mm is None
    assert result.reason == "DEDUCTION FOR TIMBER_FRAMING NOT CONFIRMED BY A NAMED PERSON"


def test_require_confirmed_gives_a_length_when_both_are_confirmed_and_it_is_still_never_fact():
    table = _table(COLUMN_FLANGE=10, TIMBER_FRAMING=0)
    result = _cut(table, require=True)
    assert result.length_mm == 5901 and result.status == "SCALED_UNCONFIRMED"
    assert _cut(table, status="FACT", require=True).status != "FACT"


def test_require_confirmed_does_not_replace_the_older_refusals():
    table = _table(COLUMN_FLANGE=10, TIMBER_FRAMING=0)
    assert "NOT IDENTIFIED" in _cut(table, start="UNKNOWN", require=True).reason
    assert "CANNOT BE DEDUCTED" in _cut(table, status="NOT_ESTABLISHED", require=True).reason
    assert "NO GRID LENGTH" in _cut(table, grid=None, require=True).reason
    waiting = _cut(_table(COLUMN_FLANGE=10), require=True)
    assert waiting.reason == "NO DEDUCTION YET FOR TIMBER_FRAMING"
    big = _table(COLUMN_FLANGE=3000, TIMBER_FRAMING=3000)
    assert _cut(big, require=True).status == "CONFLICTED"


def test_schedule_rows_honour_require_confirmed():
    table = _table(confirmed=(), COLUMN_FLANGE=10, TIMBER_FRAMING=0)
    member = {"mark": "B1", "grid_length_mm": 5911, "grid_length_status": "SCALED_UNCONFIRMED",
              "start_type": "COLUMN_FLANGE", "end_type": "TIMBER_FRAMING"}
    assert ed.schedule_rows([member], table)[0]["length_mm"] == 5901
    row = ed.schedule_rows([member], table, require_confirmed=True)[0]
    assert row["length_mm"] is None and "NOT CONFIRMED BY A NAMED PERSON" in row["remarks"]


# ------------------------------------------------------------------ length provenance
@pytest.mark.parametrize("status,expected", [
    ("FACT", "DESIGN_PRINTED"), ("SCALED_UNCONFIRMED", "OBSERVED_SCALED"),
    ("NOT_ESTABLISHED", "NOT_ESTABLISHED"), ("CONFLICTED", "NOT_ESTABLISHED"), ("OBSERVED", "NOT_ESTABLISHED"),
    ("fact", "NOT_ESTABLISHED"), (" FACT", "NOT_ESTABLISHED"), (None, "NOT_ESTABLISHED"), (1, "NOT_ESTABLISHED"),
    ("", "NOT_ESTABLISHED"), (True, "NOT_ESTABLISHED"),
])
def test_grid_provenance_table(status, expected):
    assert mi.grid_provenance(status) == expected


def test_derived_cut_needs_both_deductions_confirmed():
    table = _table(COLUMN_FLANGE=10, TIMBER_FRAMING=0)
    cut = _cut(table)
    lp = mi.length_provenance(cut, "SCALED_UNCONFIRMED", table)
    assert lp.cut_provenance == mi.PROV_DERIVED_CUT and lp.cut_length_mm == 5901
    assert lp.grid_provenance == mi.PROV_OBSERVED_SCALED and lp.blockers == ()
    assert lp.confirmed_by == ("Blair Ashton, 2026-11-20",)
    assert lp.arithmetic == "5911 - 10 (COLUMN_FLANGE) - 0 (TIMBER_FRAMING)"


def test_a_cut_worked_out_from_unconfirmed_deductions_is_withheld():
    table = _table(confirmed=("COLUMN_FLANGE",), COLUMN_FLANGE=10, TIMBER_FRAMING=0)
    cut = _cut(table)                       # computed without the gate: there IS a number
    assert cut.length_mm == 5901
    lp = mi.length_provenance(cut, "SCALED_UNCONFIRMED", table)
    assert lp.cut_length_mm is None and lp.cut_provenance == mi.PROV_NOT_ESTABLISHED
    assert lp.blockers == ("DEDUCTION FOR TIMBER_FRAMING NOT CONFIRMED BY A NAMED PERSON",)
    assert lp.grid_length_mm == 5911 and lp.arithmetic == "" and lp.confirmed_by == ()


def test_length_provenance_with_no_table_is_withheld():
    table = _table(COLUMN_FLANGE=10, TIMBER_FRAMING=0)
    lp = mi.length_provenance(_cut(table), "SCALED_UNCONFIRMED", None)
    assert lp.cut_length_mm is None and lp.cut_provenance == mi.PROV_NOT_ESTABLISHED and lp.blockers


def test_length_provenance_for_conflict_and_missing_cut():
    big = _table(COLUMN_FLANGE=3000, TIMBER_FRAMING=3000)
    lp = mi.length_provenance(_cut(big), "SCALED_UNCONFIRMED", big)
    assert lp.cut_length_mm is None and "NO POSITIVE LENGTH" in lp.blockers[0]
    none = mi.length_provenance(_cut(ed.empty_table()), "SCALED_UNCONFIRMED", ed.empty_table())
    assert none.cut_length_mm is None and none.blockers == ("NO DEDUCTION YET FOR COLUMN_FLANGE AND TIMBER_FRAMING",)
    assert none.grid_length_mm == 5911


def test_an_unknown_grid_status_gives_no_grid_length():
    table = _table(COLUMN_FLANGE=10, TIMBER_FRAMING=0)
    lp = mi.length_provenance(_cut(table, status="NOT_ESTABLISHED"), "NOT_ESTABLISHED", table)
    assert lp.grid_length_mm is None and lp.grid_provenance == mi.PROV_NOT_ESTABLISHED


# ------------------------------------------------------------------ property provenance (T2.2)
def test_a_missing_value_is_not_established_whatever_provenance_is_claimed():
    for value in (None, "", "   ", True, False, float("nan"), math.inf):
        row = mi.property_provenance("GRADE", value, mi.PROV_DESIGN_PRINTED, source="S001 note 4")
        assert row.provenance == mi.PROV_NOT_ESTABLISHED and row.value == "NOT ESTABLISHED", value


@pytest.mark.parametrize("claim", [None, "FACT", "CONFIRMED", "design_printed", "NAMED_PERSON", 5, ["x"]])
def test_an_unrecognised_or_missing_provenance_is_not_used(claim):
    row = mi.property_provenance("GRADE", "300", claim, source="S001")
    assert row.provenance == mi.PROV_NOT_ESTABLISHED and row.value == "NOT ESTABLISHED"
    assert "NOT USED" in row.flag


def test_design_printed_needs_a_source():
    ok = mi.property_provenance("GRADE", "300", mi.PROV_DESIGN_PRINTED, source="S001 note 4")
    assert ok.provenance == mi.PROV_DESIGN_PRINTED and ok.value == "300" and ok.source == "S001 note 4"
    for source in (None, "", "  ", 5):
        row = mi.property_provenance("GRADE", "300", mi.PROV_DESIGN_PRINTED, source=source)
        assert row.provenance == mi.PROV_NOT_ESTABLISHED and "NO SOURCE" in row.flag


def test_assumed_rule_needs_a_rule_and_a_source_and_is_flagged():
    ok = mi.property_provenance("GRADE", "300", mi.PROV_ASSUMED_RULE, source="R4 citation", rule_id="R4")
    assert ok.provenance == mi.PROV_ASSUMED_RULE and "ASSUMED (R4)" in ok.flag
    assert "CONFIRM AT ENGINEER APPROVAL" in ok.flag
    for rule, source in ((None, "x"), ("R4", None), ("", "x"), ("R4", " ")):
        row = mi.property_provenance("GRADE", "300", mi.PROV_ASSUMED_RULE, source=source, rule_id=rule)
        assert row.provenance == mi.PROV_NOT_ESTABLISHED


def test_derived_cut_is_only_for_length():
    row = mi.property_provenance("GRADE", "300", mi.PROV_DERIVED_CUT, source="x")
    assert row.provenance == mi.PROV_NOT_ESTABLISHED and "ONLY TO LENGTH" in row.flag


def test_numbers_are_shown_without_trailing_zeros():
    assert mi.property_provenance("QUANTITY", 2, mi.PROV_DESIGN_PRINTED, source="s").value == "2"
    assert mi.property_provenance("LENGTH", 5911.0, mi.PROV_OBSERVED_SCALED, source="s").value == "5911"


def test_section_row_assumed_under_r11_is_flagged_and_printed_otherwise():
    class Res:
        is_assumption = True
        printed = "250UB31"
        resolved = "250UB31.4"
        rule_id = "R11"
        source_citation = "InfraBuild 9th ed."

    row = mi.section_property("250UB31", Res())
    assert row.provenance == mi.PROV_ASSUMED_RULE and "R11" in row.flag and "250UB31.4" in row.value

    class Exact(Res):
        is_assumption = False

    row2 = mi.section_property("200UB30", Exact(), source="S102")
    assert row2.provenance == mi.PROV_DESIGN_PRINTED and row2.value == "200UB30"
    assert mi.section_property(None).provenance == mi.PROV_NOT_ESTABLISHED
    assert mi.section_property("200UB30").provenance == mi.PROV_NOT_ESTABLISHED   # printed but no source


def test_length_property_prefers_a_derived_cut_then_a_scaled_grid_then_nothing():
    table = _table(COLUMN_FLANGE=10, TIMBER_FRAMING=0)
    derived = mi.length_property(mi.length_provenance(_cut(table), "SCALED_UNCONFIRMED", table))
    assert derived.provenance == mi.PROV_DERIVED_CUT and derived.value == "~5901 mm CUT"
    assert "Blair Ashton, 2026-11-20" in derived.flag
    partial = _table(confirmed=(), COLUMN_FLANGE=10, TIMBER_FRAMING=0)
    grid = mi.length_property(mi.length_provenance(_cut(partial), "SCALED_UNCONFIRMED", partial))
    assert grid.provenance == mi.PROV_OBSERVED_SCALED and grid.value.startswith("~5911")
    assert "NO CUT LENGTH" in grid.value and "NOT CONFIRMED BY A NAMED PERSON" in grid.flag
    printed = mi.length_property(mi.length_provenance(_cut(partial, status="FACT"), "FACT", partial))
    assert printed.provenance == mi.PROV_DESIGN_PRINTED and not printed.value.startswith("~")
    nothing = mi.length_property(mi.length_provenance(_cut(ed.empty_table(), grid=None), "NOT_ESTABLISHED",
                                                      ed.empty_table()))
    assert nothing.provenance == mi.PROV_NOT_ESTABLISHED and nothing.value == "NOT ESTABLISHED"


def test_run_properties_gives_six_rows_in_sheet_order_and_fills_nothing():
    table = _table(confirmed=(), COLUMN_FLANGE=10, TIMBER_FRAMING=0)
    lp = mi.length_provenance(_cut(table), "SCALED_UNCONFIRMED", table)
    props = mi.run_properties(section="200UB30", resolution=None, length=lp,
                              mark_status_text=fm.mark_text(None), source="S102")
    rows = mi.property_rows(props)
    assert [r[0] for r in rows] == list(mi.MEMBER_FIELDS)
    by = {r[0]: r for r in rows}
    assert by["MARK"][1] == "NOT ASSIGNED" and by["MARK"][2] == mi.PROV_NOT_ESTABLISHED
    for field in ("GRADE", "QUANTITY", "ORIENTATION"):
        assert by[field][1] == "NOT ESTABLISHED" and by[field][2] == mi.PROV_NOT_ESTABLISHED
    assert by["SECTION"][2] == mi.PROV_DESIGN_PRINTED
    assert not any(r[2] == "FACT" for r in rows)


def test_a_confirmed_mark_row_is_a_named_persons_and_never_design_printed():
    text = fm.mark_text(fm.MarkResult("B2-a", fm.STATUS_NAMED_PERSON, "PM01", None, (), "Blair Ashton", "2026-11-20"))
    row = mi._mark_row(text)
    assert row.provenance == mi.PROV_NAMED_PERSON and row.provenance != mi.PROV_DESIGN_PRINTED
    assert "AUTHORITY NOT VERIFIED" in row.flag
    assert mi.PROV_NAMED_PERSON not in mi.PROVENANCES
    assert mi.property_provenance("MARK", "PM01", mi.PROV_NAMED_PERSON, source="x").provenance == mi.PROV_NOT_ESTABLISHED


def test_property_rows_put_unknown_fields_last():
    rows = mi.property_rows([mi.property_provenance("EXTRA", "x", mi.PROV_DESIGN_PRINTED, source="s"),
                             mi.property_provenance("LENGTH", None), mi.property_provenance("MARK", None)])
    assert [r[0] for r in rows] == ["MARK", "LENGTH", "EXTRA"]


# ------------------------------------------------------------------ fabrication marks (T2.1)
APPROVED = fm.MarkPolicy("piece mark = P + 3 digits", approved_by="Chad Sunde", approved_on="2026-11-21")
MARK = fm.FabricationMark("B2-a", "P001", source="mark schedule v1", confirmed_by="Blair Ashton",
                          confirmed_on="2026-11-21")


def test_no_policy_is_approved_today():
    assert fm.MARK_POLICY_APPROVED is False
    for policy in (None, True, "approved", {"approved": True}, fm.MarkPolicy("x"), fm.MarkPolicy("x", "Chad"),
                   fm.MarkPolicy("", "Chad", "2026-11-21"), fm.MarkPolicy("x", " ", "2026-11-21")):
        result = fm.resolve_mark("B2-a", MARK, policy=policy)
        assert result.status == fm.STATUS_NOT_ASSIGNED and result.piece_mark is None
        assert "NO APPROVED MARK STRUCTURE" in result.reasons


def test_default_call_assigns_nothing():
    result = fm.resolve_mark("B2-a", MARK)
    assert not result.assigned and fm.mark_text(result) == "FABRICATION MARK NOT ASSIGNED"


def test_a_mark_needs_a_supplied_confirmed_mark_for_that_member():
    assert fm.resolve_mark("B2-a", None, policy=APPROVED).reasons == ("NO MARK SUPPLIED FOR THIS MEMBER",)
    other = fm.FabricationMark("B9", "P009", "s", "Blair", "2026-11-21")
    assert fm.resolve_mark("B2-a", other, policy=APPROVED).reasons == (
        "THE SUPPLIED MARK BELONGS TO A DIFFERENT MEMBER",)
    for broken in (fm.FabricationMark("B2-a", "P001", "s"), fm.FabricationMark("B2-a", "P001", "s", "Blair"),
                   fm.FabricationMark("B2-a", "P001", "", "Blair", "2026-11-21"),
                   fm.FabricationMark("B2-a", " ", "s", "Blair", "2026-11-21"),
                   fm.FabricationMark("B2-a", "P001", "s", " ", "2026-11-21")):
        result = fm.resolve_mark("B2-a", broken, policy=APPROVED)
        assert not result.assigned and "NOT CONFIRMED BY A NAMED PERSON" in result.reasons[0]


def test_a_supplied_confirmed_mark_under_an_approved_policy_is_assigned_as_a_named_persons():
    result = fm.resolve_mark("B2-a", MARK, policy=APPROVED)
    assert result.assigned and result.status == fm.STATUS_NAMED_PERSON and result.piece_mark == "P001"
    assert result.confirmed_by == "Blair Ashton" and result.reasons == ()
    text = fm.mark_text(result)
    assert text.startswith("FABRICATION MARK P001") and "AUTHORITY NOT VERIFIED" in text
    assert "FACT" not in text


def test_assembly_mark_is_carried_only_when_supplied():
    with_asm = fm.FabricationMark("B2-a", "P001", "s", "Blair", "2026-11-21", assembly_mark="A01")
    assert fm.resolve_mark("B2-a", with_asm, policy=APPROVED).assembly_mark == "A01"
    assert fm.resolve_mark("B2-a", MARK, policy=APPROVED).assembly_mark is None
    assert "(ASSEMBLY A01)" in fm.mark_text(fm.resolve_mark("B2-a", with_asm, policy=APPROVED))


def test_a_mark_is_never_made_up_from_the_member_identity_or_a_neighbour():
    members = ["B2-a", "B2-b", "SS-MBR-B2-a", "M001"]
    results = fm.marks_for_members(members, {"B2-a": MARK}, policy=APPROVED)
    assert [r.assigned for r in results] == [True, False, False, False]
    assert all(r.piece_mark is None for r in results[1:])
    assert not fm.resolve_mark("", MARK, policy=APPROVED).assigned
    assert not fm.resolve_mark("  ", MARK, policy=APPROVED).assigned
    assert not fm.resolve_mark(None, MARK, policy=APPROVED).assigned  # type: ignore[arg-type]


def test_check_marks_finds_duplicates_and_repeated_members():
    a = fm.resolve_mark("B2-a", MARK, policy=APPROVED)
    b = fm.resolve_mark("B2-b", fm.FabricationMark("B2-b", "P001", "s", "Blair", "2026-11-21"), policy=APPROVED)
    c = fm.resolve_mark("B2-c", fm.FabricationMark("B2-c", "P002", "s", "Blair", "2026-11-21"), policy=APPROVED)
    assert fm.check_marks([a, c]) == []
    assert fm.check_marks([a, b]) == ["MARK P001 USED BY B2-a AND B2-b"]
    assert fm.check_marks([a, a]) == ["MEMBER B2-a LISTED 2 TIMES"]
    unassigned = fm.resolve_mark("B9")
    assert fm.check_marks([unassigned, fm.resolve_mark("B8")]) == []


# ------------------------------------------------------------------ hygiene
def test_new_modules_do_not_use_observed_end_rules():
    for module in (mi, fm):
        tree = ast.parse(inspect.getsource(module))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            assert not any("observed_end_rules" in n for n in names), module.__name__
    for path in ("member_run_sheets.py", "end_connection_deductions.py"):
        source = (Path(inspect.getsourcefile(mi)).parent / path).read_text()
        assert "observed_end_rules" not in source.replace("do not integrate", ""), path


def test_nothing_in_the_new_modules_returns_a_fact_provenance():
    assert "FACT" not in mi.PROVENANCES
    assert fm.STATUS_NAMED_PERSON != "FACT"


# ------------------------------------------------------------------ run sheets
def _entry(instance, mark, section, length):
    return {"instance": instance, "mark": mark, "schedule_section": section, "sheet": "S102",
            "start_mm": {"x": 0, "y": 0}, "end_mm": {"x": length or 0, "y": 0}, "scaled_length_mm": length,
            "status": "SCALED_UNCONFIRMED" if length else "NOT_ESTABLISHED", "confidence": "HIGH",
            "tolerance_mm": 60, "source": "S102"}


REGISTER = {"entries": [_entry("B2-a", "B2", "200UB30", 5911)]}


def _end(end_type):
    return {"type": end_type, "basis": "PRINTED_DETAIL", "evidence": "test"}


CLASSIFICATION = {"ends": {"B2-a": {"start": _end("COLUMN_FLANGE"), "end": _end("TIMBER_FRAMING")}}}


def test_run_sheets_are_unchanged_when_the_options_are_off():
    table = _table(confirmed=(), COLUMN_FLANGE=10, TIMBER_FRAMING=0)
    sheets, _ = build_run_sheets(REGISTER, CLASSIFICATION, table)
    run = sheets[0]
    assert run.cut.length_mm == 5901 and run.provenance_rows == () and run.mark_text == ""
    assert run.length_provenance is None


def test_require_confirmed_deductions_removes_an_unconfirmed_cut_from_the_sheet():
    table = _table(confirmed=(), COLUMN_FLANGE=10, TIMBER_FRAMING=0)
    sheets, _ = build_run_sheets(REGISTER, CLASSIFICATION, table, require_confirmed_deductions=True)
    run = sheets[0]
    assert run.cut.length_mm is None and run.scaled_length is None
    assert "NOT CONFIRMED BY A NAMED PERSON" in run.cut.reason
    assert run.provenance_rows == ()           # the table itself needs member_information


def test_member_information_implies_the_gate_and_adds_rows_and_the_mark_line():
    table = _table(confirmed=(), COLUMN_FLANGE=10, TIMBER_FRAMING=0)
    sheets, _ = build_run_sheets(REGISTER, CLASSIFICATION, table, member_information=True)
    run = sheets[0]
    assert run.cut.length_mm is None
    assert [r[0] for r in run.provenance_rows] == list(mi.MEMBER_FIELDS)
    assert run.mark_text == "FABRICATION MARK NOT ASSIGNED"
    assert run.length_provenance.cut_provenance == mi.PROV_NOT_ESTABLISHED
    by = {r[0]: r for r in run.provenance_rows}
    assert by["LENGTH"][2] == mi.PROV_OBSERVED_SCALED and by["SECTION"][2] == mi.PROV_DESIGN_PRINTED


def test_member_information_with_confirmed_deductions_shows_a_derived_cut_with_its_arithmetic():
    table = _table(COLUMN_FLANGE=10, TIMBER_FRAMING=0)
    sheets, _ = build_run_sheets(REGISTER, CLASSIFICATION, table, member_information=True)
    run = sheets[0]
    assert run.cut.length_mm == 5901
    by = {r[0]: r for r in run.provenance_rows}
    assert by["LENGTH"][2] == mi.PROV_DERIVED_CUT and "5911 - 10 (COLUMN_FLANGE) - 0 (TIMBER_FRAMING)" in by["LENGTH"][3]
    assert all(by[f][2] == mi.PROV_NOT_ESTABLISHED for f in ("GRADE", "QUANTITY", "ORIENTATION", "MARK"))


def test_a_supplied_mark_reaches_the_sheet_only_under_an_approved_policy():
    table = _table(COLUMN_FLANGE=10, TIMBER_FRAMING=0)
    kwargs = dict(member_information=True, supplied_marks={"B2-a": MARK})
    off, _ = build_run_sheets(REGISTER, CLASSIFICATION, table, **kwargs)
    assert off[0].mark_text == "FABRICATION MARK NOT ASSIGNED"
    on, _ = build_run_sheets(REGISTER, CLASSIFICATION, table, mark_policy=APPROVED, **kwargs)
    assert "P001" in on[0].mark_text and "AUTHORITY NOT VERIFIED" in on[0].mark_text
    assert {r[0]: r for r in on[0].provenance_rows}["MARK"][2] == mi.PROV_NAMED_PERSON


def test_the_rendered_sheet_carries_table_f_and_the_mark_line_only_when_asked(tmp_path):
    pypdf = pytest.importorskip("pypdf")
    table = _table(COLUMN_FLANGE=10, TIMBER_FRAMING=0)

    def text_of(**kwargs):
        sheets, _ = build_run_sheets(REGISTER, CLASSIFICATION, table, **kwargs)
        out = tmp_path / ("on" if kwargs else "off")
        paths = render_run_sheets(sheets, out, package_id="PKG", project_id="PRJ", issue_date=DATE)
        return " ".join(page.extract_text() or "" for page in pypdf.PdfReader(str(paths[0])).pages)

    off, on = text_of(), text_of(member_information=True)
    assert "TABLE F" not in off and "TABLE F" in on
    assert "WHERE EACH MEMBER VALUE CAME FROM" in on
    assert "FABRICATION MARK NOT ASSIGNED" in off and "FABRICATION MARK NOT ASSIGNED" in on
    assert "DERIVED_CUT" in on


# ------------------------------------------------------------------ pipeline
def _pipeline_register(sections):
    grid = {"x": {"A": 0, "B": 10000}, "y": {"1": 0, "2": 6000}}
    entries = []
    for i, section in enumerate(sections):
        y = 1000 * (i + 1)
        entries.append({"instance": f"B{i}-a", "mark": f"B{i}", "schedule_section": section, "sheet": "S102",
                        "start_mm": {"x": 0, "y": y}, "end_mm": {"x": 9000, "y": y}, "scaled_length_mm": 9000,
                        "status": "SCALED_UNCONFIRMED", "confidence": "HIGH", "tolerance_mm": 60})
    return {"grid_mm_from_A_and_1": grid, "entries": entries}


def _summary_text(out_dir):
    pypdf = pytest.importorskip("pypdf")
    pages = pypdf.PdfReader(str(out_dir / "package.pdf")).pages
    return " ".join(page.extract_text() or "" for page in pages[:3])


def test_r11_appears_in_the_package_summary_with_its_use_count(tmp_path):
    pytest.importorskip("pypdf")
    from scripts.run_package_pipeline import run_pipeline
    register = _pipeline_register(["250UB31", "200UB30"])
    report = run_pipeline(register, {"ends": {}}, tmp_path, project_id="PRJ", package_id="PKG", issue_date=DATE)
    text = _summary_text(tmp_path)
    assert "R11" in text and "SECTION DESIGNATION SHORTHAND" in text.upper()
    assert report["stages"]["run_sheets"]["sheets"] == 2


def test_r11_is_left_out_of_the_summary_when_no_run_used_it(tmp_path):
    pytest.importorskip("pypdf")
    from scripts.run_package_pipeline import run_pipeline
    register = _pipeline_register(["310UC97"])
    run_pipeline(register, {"ends": {}}, tmp_path, project_id="PRJ", package_id="PKG", issue_date=DATE)
    assert "R11" not in _summary_text(tmp_path)


def test_the_pipeline_member_information_flag_is_off_by_default_and_adds_provenance_when_on(tmp_path):
    import json
    from scripts.run_package_pipeline import run_pipeline
    register = _pipeline_register(["250UB31"])
    off_dir, on_dir = tmp_path / "off", tmp_path / "on"
    run_pipeline(register, {"ends": {}}, off_dir, project_id="PRJ", package_id="PKG", issue_date=DATE)
    run_pipeline(register, {"ends": {}}, on_dir, project_id="PRJ", package_id="PKG", issue_date=DATE,
                 member_information=True)
    off = json.loads((off_dir / "run-sheets" / "member-run-sheets-manifest.json").read_text())["runs"][0]
    on = json.loads((on_dir / "run-sheets" / "member-run-sheets-manifest.json").read_text())["runs"][0]
    assert "length_provenance" not in off and "fabrication_mark" not in off
    assert on["length_provenance"]["cut_provenance"] == "NOT_ESTABLISHED"
    assert on["fabrication_mark"] == "FABRICATION MARK NOT ASSIGNED"
    assert on["mark"] == off["mark"] == "B0"      # the design mark is not overwritten
