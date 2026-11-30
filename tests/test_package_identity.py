"""M2.1 T1.3: identities and cross-references in the package register (opt-in, fail closed)."""
from __future__ import annotations

import datetime

import pytest
from pypdf import PdfReader
from reportlab.lib.pagesizes import A3, landscape
from reportlab.pdfgen import canvas

from app.cad_engine import shop_package_assembler as pa

DATE = datetime.date(2026, 11, 20)


def _pdf(path, label, pages=1):
    c = canvas.Canvas(str(path), pagesize=landscape(A3))
    for n in range(pages):
        c.drawString(100, 500, f"{label} PAGE {n + 1}")
        c.showPage()
    c.save()
    return path


def _sheet(tmp_path, number, title="T", **kwargs):
    return pa.PackageSheet(number, title, _pdf(tmp_path / f"{number}.pdf", number), **kwargs)


def _build(sheets, tmp_path, name="pkg.pdf"):
    return pa.assemble_package(
        sheets, tmp_path / name, package_id="PKG", project_id="PROJ", issue_date=DATE)


def _text(path):
    return [p.extract_text() or "" for p in PdfReader(str(path)).pages]


def _identity_sheets(tmp_path):
    return [
        _sheet(tmp_path, "SS-MBR-B24", "MEMBER B24", canonical_id="SS-MBR-001",
               legacy_aliases=("SS-MBR-B24",), connection_drawings=("SS-DWG-X-AAAA",),
               source_detail="E-06"),
        _sheet(tmp_path, "SS-DWG-X-AAAA", "CONNECTION", canonical_id="SS-CON-001",
               legacy_aliases=("SS-DWG-X-AAAA",), member_drawings=("SS-MBR-001",),
               revision_history=("A",)),
    ]


# ----------------------------------------------------------------- default: nothing changes
def test_plain_sheets_are_registered_exactly_as_before(tmp_path):
    sheets = [_sheet(tmp_path, f"S{n:02d}") for n in range(1, 4)]
    text = _text(_build(sheets, tmp_path))
    assert "CANONICAL" not in text[1] and "REFERS TO" not in text[1]
    assert len(text) == 3 + 3
    assert pa.identity_problems(sheets) == []


def test_default_register_still_holds_26_rows_a_page(tmp_path):
    sheets = [_sheet(tmp_path, f"S{n:02d}") for n in range(1, 21)]
    assert len(_text(_build(sheets, tmp_path))) == 3 + 20     # one register page


# ----------------------------------------------------------------- identity register mode
def test_identity_columns_show_canonical_numbers_and_references(tmp_path):
    out = _build(_identity_sheets(tmp_path), tmp_path)
    register = _text(out)[1]
    assert "CANONICAL ID" in register
    assert "SS-MBR-001" in register and "SS-CON-001" in register
    assert "CONNECTION: SS-DWG-X-AAAA" in register
    assert "MEMBER: SS-MBR-001" in register
    assert "SOURCE DETAIL E-06" in register
    assert "EARLIER REVISIONS A" in register
    assert "NOT APPROVED" in register


def test_a_sheet_without_a_canonical_number_says_so(tmp_path):
    sheets = _identity_sheets(tmp_path) + [_sheet(tmp_path, "SS-X-9", "OTHER")]
    register = _text(_build(sheets, tmp_path))[1]
    assert "NOT ASSIGNED" in register and "NONE RECORDED" in register


def test_body_pages_keep_register_order_and_content(tmp_path):
    sheets = _identity_sheets(tmp_path)
    text = _text(_build(sheets, tmp_path))
    assert len(text) == 3 + 2
    assert "SS-MBR-B24 PAGE 1" in text[3] and "SS-DWG-X-AAAA PAGE 1" in text[4]


def test_identity_register_pages_hold_fewer_rows(tmp_path):
    sheets = [_sheet(tmp_path, f"S{n:02d}", canonical_id=f"SS-MBR-{n:03d}",
                     legacy_aliases=(f"S{n:02d}",))
              for n in range(1, 16)]
    text = _text(_build(sheets, tmp_path))
    assert pa.REGISTER_ROWS_PER_PAGE_WITH_IDENTITY == 14
    assert len(text) == 2 + 2 + 15          # cover, two register pages, summary, 15 sheets
    assert "S14" in text[1] and "S15" not in text[1]
    assert "S15" in text[2]


# ----------------------------------------------------------------- fail closed
@pytest.mark.parametrize("kwargs,needle", [
    (dict(connection_drawings=("SS-NOPE-1",)), "matches no drawing"),
    (dict(member_drawings=("SS-NOPE-1",)), "member reference"),
    (dict(part_drawings=("SS-NOPE-1",)), "part reference"),
    (dict(assembly_drawings=("SS-NOPE-1",)), "assembly reference"),
])
def test_a_broken_reference_stops_the_package(tmp_path, kwargs, needle):
    sheets = [_sheet(tmp_path, "A1", canonical_id="SS-GA-001", **kwargs)]
    assert any(needle in p for p in pa.identity_problems(sheets))
    with pytest.raises(pa.PackageError, match="cross-references are broken"):
        _build(sheets, tmp_path)


def test_a_reference_to_itself_is_broken(tmp_path):
    sheets = [_sheet(tmp_path, "A1", canonical_id="SS-GA-001", part_drawings=("SS-GA-001",))]
    assert any("points at itself" in p for p in pa.identity_problems(sheets))


def test_a_reference_by_alias_resolves(tmp_path):
    sheets = [
        _sheet(tmp_path, "A1", canonical_id="SS-GA-001", legacy_aliases=("A1",),
               part_drawings=("OLD-2",)),
        _sheet(tmp_path, "B2", canonical_id="SS-PLT-001", legacy_aliases=("B2", "OLD-2")),
    ]
    assert pa.identity_problems(sheets) == []


def test_two_sheets_cannot_claim_one_number(tmp_path):
    sheets = [
        _sheet(tmp_path, "A1", canonical_id="SS-GA-001"),
        _sheet(tmp_path, "B2", canonical_id="SS-GA-001"),
    ]
    assert any("claimed by both" in p for p in pa.identity_problems(sheets))
    sheets = [
        _sheet(tmp_path, "A1", canonical_id="SS-GA-001", legacy_aliases=("SHARED",)),
        _sheet(tmp_path, "B2", canonical_id="SS-PLT-001", legacy_aliases=("SHARED",)),
    ]
    assert any("'SHARED' is claimed by both" in p for p in pa.identity_problems(sheets))


def test_the_number_shown_must_be_a_canonical_number_or_an_alias(tmp_path):
    sheets = [_sheet(tmp_path, "A1", canonical_id="SS-GA-001", legacy_aliases=("A9",))]
    assert any("neither its canonical number" in p for p in pa.identity_problems(sheets))


def test_a_blank_alias_is_a_problem(tmp_path):
    sheets = [_sheet(tmp_path, "A1", canonical_id="SS-GA-001", legacy_aliases=("A1", " "))]
    assert any("blank drawing number or alias" in p for p in pa.identity_problems(sheets))


@pytest.mark.parametrize("status", ["APPROVED", "approved", "FOR APPROVAL", ""])
def test_no_sheet_may_claim_approval_until_approval_records_exist(tmp_path, status):
    sheets = [_sheet(tmp_path, "A1", approval_status=status)]
    assert any("approval status" in p for p in pa.identity_problems(sheets))
    with pytest.raises(pa.PackageError):
        _build(sheets, tmp_path)


def test_approval_check_applies_even_when_no_identity_field_is_used(tmp_path):
    sheets = [_sheet(tmp_path, "A1", approval_status="APPROVED")]
    assert not pa._uses_identity(sheets)
    assert pa.identity_problems(sheets)


# ----------------------------------------------------------------- pipeline switch (opt-in)
def test_pipeline_without_the_switch_is_unchanged_and_writes_no_identity_file(tmp_path):
    from scripts.run_package_pipeline import run_pipeline
    from tests.test_run_package_pipeline import CLASSIFICATION, DATE as D, REGISTER

    report = run_pipeline(REGISTER, CLASSIFICATION, tmp_path, project_id="PRJ",
                          package_id="PKG", issue_date=D)
    assert "identities" not in report
    assert not list(tmp_path.rglob("*identit*"))
    register = _text(tmp_path / "package.pdf")[1]
    assert "CANONICAL" not in register


def test_pipeline_switch_adds_canonical_ids_keeps_numbers_and_is_stable(tmp_path):
    import json

    from scripts.run_package_pipeline import run_pipeline
    from tests.test_run_package_pipeline import CLASSIFICATION, DATE as D, REGISTER

    plain = run_pipeline(REGISTER, CLASSIFICATION, tmp_path / "plain", project_id="PRJ",
                         package_id="PKG", issue_date=D)
    reg = tmp_path / "ids.json"
    report = run_pipeline(REGISTER, CLASSIFICATION, tmp_path / "ids", project_id="PRJ",
                          package_id="PKG", issue_date=D, identity_register=reg)
    ids = report["identities"]
    assert ids["scheme_status"] == "APPROVED_BY_CHAD_SUNDE_2026-11-23_CONFIRMED_IN_CHAT_2026-11-30_AUTHORITY_NOT_VERIFIED"
    assert ids["unassigned"] == [] and ids["assigned"] == report["stages"]["package"]["drawings"]
    # the number every sheet shows is unchanged, and so is the page count
    assert report["stages"]["package"]["drawings"] == plain["stages"]["package"]["drawings"]
    text = _text(tmp_path / "ids" / "package.pdf")
    assert "CANONICAL ID" in text[1]
    assert "SS-SCH-M-002" in text[1] and "SS-MBR-001" in text[1]
    data = json.loads(reg.read_text())
    assert data["scheme_status"] == "APPROVED_BY_CHAD_SUNDE_2026-11-23_CONFIRMED_IN_CHAT_2026-11-30_AUTHORITY_NOT_VERIFIED"
    assert {d["canonical_id"] for d in data["drawings"]} >= {"SS-MBR-001", "SS-MBR-002"}
    # a second run keeps every number
    before = reg.read_text()
    run_pipeline(REGISTER, CLASSIFICATION, tmp_path / "ids2", project_id="PRJ",
                 package_id="PKG", issue_date=D, identity_register=reg)
    assert reg.read_text() == before


def test_pipeline_switch_leaves_unclassified_numbers_unassigned(tmp_path):
    from scripts.run_package_pipeline import _with_canonical_ids

    sheets = [_sheet(tmp_path, "SS-MBR-B1", "A"), _sheet(tmp_path, "SS-ARR-001", "B")]
    out, report = _with_canonical_ids(sheets, tmp_path / "r.json")
    assert out[0].canonical_id == "SS-MBR-001"
    assert out[1].canonical_id == "" and report["unassigned"] == ["SS-ARR-001"]
    assert out[0].drawing_number == "SS-MBR-B1"
    assert out[0].legacy_aliases == ("SS-MBR-B1",)
