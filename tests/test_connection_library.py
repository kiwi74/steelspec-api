"""Connection library: observations with provenance, never a confirmed rule."""
from __future__ import annotations

import os

os.environ.setdefault("SUPABASE_URL", "https://practice.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "practice-placeholder-not-a-credential")

from app.cad_engine.connection_library import build_library, plate_size, render_markdown  # noqa: E402
from app.cad_engine.shop_list_parser import parse_sheet_text  # noqa: E402


def _sheet(mark, section, length, plates=(), fixings=(), notes=""):
    rows = f" {mark} {section} 300+ {length} 1 100.0\n"
    for i, (desc, ln, qty) in enumerate(plates, 1):
        rows += f" PL{i:03d} {desc} 300+ {ln} {qty} 2.0\n"
    for i, (desc, ln, qty) in enumerate(fixings, 1):
        rows += f" CL{i:03d} {desc} 300+ {ln} {qty} 1.0\n"
    return parse_sheet_text(" SHOP MATERIAL LIST FOR 1 ASSEMBLY\n" + rows + notes
                            + f" 1 REQ'D AS DRN MARKED {mark}\n")


def test_plate_size():
    assert plate_size("122X10PL") == (122.0, 10.0, "PL")
    assert plate_size("180x6FL") == (180.0, 6.0, "FL")
    assert plate_size("250UC73") is None


def test_library_counts_signatures_and_never_carries_a_confirmation():
    a = _sheet("001", "250UC73", 5000, plates=[("122X10PL", 224, 2)], fixings=[("19-NELSON-STUD", 80, 10)])
    b = _sheet("002", "250UC73", 6000, plates=[("122X10PL", 224, 2)], fixings=[("19-NELSON-STUD", 80, 12)])
    c = _sheet("003", "200UB25", 4000)
    lib = build_library({"jobA": [a, b], "jobB": [c]})
    assert lib["status"] == "OBSERVED_IN_SHOP_SET" and lib["confirmed_by"] == []
    sig = [e for e in lib["sheet_signatures"] if e["section"] == "250UC73"]
    assert sig[0]["plates"] == ["2x122X10PL"] and sig[0]["jobs"] == {"jobA": 2}
    assert sig[0]["fixings"] != [] and lib["plate_thickness_mm_overall"] == {"10.0": 4}
    fx = lib["fixings"][0]
    assert fx["description"] == "19-NELSON-STUD" and fx["rows"] == 2 and fx["per_metre_min"] == 2.0 and fx["per_metre_max"] == 2.0
    assert lib["by_member_family"]["UC"]["plates_per_sheet_median"] == 2


def test_same_mark_and_length_in_two_issues_counts_once():
    a = _sheet("019", "89X6.0SHS", 2617, plates=[("190X10PL", 270, 1)])
    lib = build_library({"cecil": [a, a]})
    assert lib["by_member_family"]["SHS"]["main_member_sheets"] == 1
    assert lib["plate_thickness_mm_overall"] == {"10.0": 1}


def test_standing_notes_by_job_and_where_jobs_disagree():
    n1 = " ALL WELDS 6 mm CONT. F.W (SP E48XX)UNO\n ALL HOLES 18 mm DIAM UNO\n"
    n2 = " ALL WELDS TO BE 6mm FWAR U.N.O. IN ACCORDANCE WITH NZS1554\n ALL HOLES 22 mm DIAMETER U.N.O.\n"
    lib = build_library({"A": [_sheet("001", "250UC73", 5000, notes=n1)], "B": [_sheet("002", "250UC73", 5000, notes=n2)]})
    assert lib["standing_notes_by_job"]["A"]["hole"][0]["text"] == "ALL HOLES 18 MM DIAM UNO"
    assert set(lib["standing_notes_where_jobs_disagree"]) >= {"weld", "hole"}


def test_markdown_states_it_is_not_a_rule_and_counts_plain_sheets():
    lib = build_library({"A": [_sheet("001", "250UC73", 5000), _sheet("002", "250UC73", 6000, plates=[("122X10PL", 224, 2)])]})
    md = render_markdown(lib)
    assert "None of it is a rule" in md and "1 of 2 main-member sheets have no plates" in md
