"""M2.7 T7.1: the Sarsfield regeneration script builds the right command and records what it was built from."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import regenerate_sarsfield_package as R


def inputs(tmp_path):
    found = R.pinned_inputs(tmp_path)
    for p in found.values():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("{}")
    return found


def test_command_turns_on_every_opt_in_sheet_and_nothing_that_approves(tmp_path):
    cmd = R.pipeline_command(inputs(tmp_path), tmp_path / "out")
    expected = {"--canonical-ids", "--assembly-schedule", "--cutting-list", "--release-status",
                "--schedule-totals", "--member-information"}
    assert set(R.OPT_IN_FLAGS) == expected
    for flag in expected:
        assert flag in cmd
    for forbidden in ("--approvals", "--revisions", "--design-notes", "--deductions", "--answers",
                      "--identity-register", "--end-details", "--cutting-list-records"):
        assert forbidden not in cmd


def test_command_pins_the_issue_date_project_and_package(tmp_path):
    cmd = R.pipeline_command(inputs(tmp_path), tmp_path / "out")
    assert cmd[cmd.index("--date") + 1] == R.ISSUE_DATE == "2026-11-12"
    assert cmd[cmd.index("--package-id") + 1] == "SS-38958-DRAFT"
    assert cmd[cmd.index("--project-id") + 1] == "38958 60 Sarsfield Street"


def test_missing_inputs_stop_the_run_and_are_named(tmp_path, capsys):
    assert R.main(["--reports-dir", str(tmp_path), "--out-dir", str(tmp_path / "o")]) == 2
    err = capsys.readouterr().err
    assert "missing pinned inputs" in err and "register" in err and "slopes" in err


def pdf(path: Path, text: str):
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(path))
    c.drawString(72, 700, text)
    c.save()
    return path


def test_page_hashes_follow_the_text_and_repeat(tmp_path):
    a, b = pdf(tmp_path / "a.pdf", "ONE"), pdf(tmp_path / "b.pdf", "TWO")
    assert R.page_text_hashes(a) == R.page_text_hashes(a)
    assert R.page_text_hashes(a) != R.page_text_hashes(b)
    assert len(R.page_text_hashes(a)) == 1


def test_record_lists_every_input_hash_and_the_page_count(tmp_path):
    found = inputs(tmp_path)
    rec = R.build_record(found, pdf(tmp_path / "p.pdf", "X"))
    assert set(rec["inputs"]) == set(found) and rec["pages"] == 1
    assert all(len(v["sha256"]) == 64 for v in rec["inputs"].values())
    assert rec["flags"] == list(R.OPT_IN_FLAGS)
    json.dumps(rec)


def test_a_changed_input_changes_its_recorded_hash(tmp_path):
    found = inputs(tmp_path)
    p = pdf(tmp_path / "p.pdf", "X")
    before = R.build_record(found, p)["inputs"]["slopes"]["sha256"]
    found["slopes"].write_text('{"slopes": {}}')
    assert R.build_record(found, p)["inputs"]["slopes"]["sha256"] != before


def pdf_pages(path: Path, pages: list[str]):
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(path))
    for text in pages:
        c.drawString(72, 700, text)
        c.showPage()
    c.save()
    return path


def test_a_clean_package_has_no_problems(tmp_path):
    p = pdf_pages(tmp_path / "p.pdf", ["NOT FOR FABRICATION - ENGINEERING INFORMATION INCOMPLETE", "NOT FOR FABRICATION"])
    assert R.verify_package(p) == []


@pytest.mark.parametrize("text,fragment", [
    ("SHEET WITHOUT THE BANNER", "no NOT FOR FABRICATION banner"),
    ("NOT FOR FABRICATION {'a': 1}", "raw dict"),
    ("NOT FOR FABRICATION None", "None"),
    ("NOT FOR FABRICATION nan", "nan or inf"),
    ("NOT FOR FABRICATION inf", "nan or inf"),
    ("NOT FOR FABRICATION <Row object", "Python object"),
    ("NOT FOR FABRICATION READY FOR FABRICATION", "claim"),
    ("NOT FOR FABRICATION FOR CONSTRUCTION", "claim"),
])
def test_each_kind_of_problem_is_found_and_names_its_page(tmp_path, text, fragment):
    p = pdf_pages(tmp_path / "p.pdf", ["NOT FOR FABRICATION", text])
    found = R.verify_package(p)
    assert found and all(f.startswith("page 2:") for f in found) and any(fragment in f for f in found)


def test_finish_writes_the_record_and_fails_when_the_package_has_a_problem(tmp_path):
    found = inputs(tmp_path)
    good = tmp_path / "good"
    good.mkdir()
    pdf_pages(good / "package.pdf", ["NOT FOR FABRICATION"])
    assert R.finish(found, good) == 0
    assert json.loads((good / "reproducibility.json").read_text())["problems"] == []
    bad = tmp_path / "bad"
    bad.mkdir()
    pdf_pages(bad / "package.pdf", ["NOT FOR FABRICATION None"])
    assert R.finish(found, bad) == 1
    assert json.loads((bad / "reproducibility.json").read_text())["problems"] == ["page 1: the word None is printed"]
