"""M2.6: Cecil Road fixture provenance and the design-versus-shop reconciliation."""
from __future__ import annotations

import copy
import datetime
import hashlib
import json
import pathlib
import re
import subprocess
import sys

import pytest
from pypdf import PdfReader

from app.cad_engine import design_vs_shop_reconciliation as R

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = ROOT / "tests" / "data" / "cecil"
FIXTURE = DATA / "cecil-road-register-and-pairing.json"
README = DATA / "README.md"
D = datetime.date(2026, 11, 23)
BLAIR_DOCS = pathlib.Path.home() / "mnt" / "Blair docs"


def pairing():
    return R.load_pairing(FIXTURE)


def sha(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


# ---------------------------------------------------------------------------------- provenance
def test_readme_records_the_fixture_hash_and_it_matches():
    text = README.read_text()
    recorded = re.search(r"([0-9a-f]{64})\s+cecil-road-register-and-pairing\.json", text)
    assert recorded and recorded.group(1) == sha(FIXTURE)


def test_readme_says_admission_is_undecided_and_shop_values_are_observations():
    text = README.read_text()
    assert "has NOT been decided" in text and "SHOP-OBSERVED" in text and "never a design value" in text


@pytest.mark.parametrize("name", ["36113_26 Cecil Road, Milford_COORDINATION.pdf",
                                  "36113_26 Cecil Road, Milford_DOCUMENT REGISTER.pdf"])
def test_design_source_hashes_when_the_files_are_present(name):
    path = BLAIR_DOCS / name
    if not path.is_file():
        pytest.skip(f"design source not on this machine: {path}")
    recorded = re.search(r"([0-9a-f]{64})\s+" + re.escape(name), README.read_text())
    assert recorded and recorded.group(1) == sha(path)


# ---------------------------------------------------------------------------------- the recording
def test_the_recording_has_the_counts_the_plan_names():
    p = pairing()
    assert len(p["shop_straight_members"]) == 39 and len(p["shop_curved_level1"]) == 26
    assert len(p["shop_assembly_members"]) == 36
    assert len(p["design_marks_with_no_shop_section_found_in_provided_files"]) == 8
    assert len(p["discrepancies"]) == 4 and p["design_prints_member_lengths"] is False


def test_the_design_schedule_holds_no_length():
    for mark, text in pairing()["design_schedule_as_printed"].items():
        assert not re.search(r"\b\d{3,5}\s*(?:MM)?\s*(?:LONG|LG)\b", text.upper()), mark


def test_loader_refuses_a_file_missing_a_part(tmp_path):
    data = json.loads(FIXTURE.read_text())
    del data["discrepancies"]
    f = tmp_path / "p.json"
    f.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="discrepancies"):
        R.load_pairing(f)
    f.write_text("[]")
    with pytest.raises(ValueError, match="JSON object"):
        R.load_pairing(f)


# ---------------------------------------------------------------------------------- comparison
@pytest.mark.parametrize("design,shop,expected", [
    ("200 UB 25", "200UB25", R.SAME_DESIGNATION),
    ("150 PFC", "150X75PFC", R.SAME_FAMILY),
    ("219 x 6 CHS", "219X6.4CHS", R.SAME_FAMILY),
    ("FACETED 200 PFC", "200X75PFC (curved CRV marks)", R.SAME_FAMILY),
    ("2/250 PFC (WELDED TOE TO TOE)", "250X90PFC (curved CRV026/027)", R.DIFFERENT),
    ("200 UB 25", "200UC46", R.DIFFERENT),
    ("200 UB 25", "250UB25", R.DIFFERENT),
    ("89 x 6 SHS", "89X6.0SHS", R.SAME_FAMILY),
    ("250 UC 73", "250UC73 (in ASSY A003-A005)", R.SAME_DESIGNATION),
    ("250 UC 73 PORTAL BEAM", "250UC73 (in ASSY A003-A005)", R.SAME_FAMILY),
    ("250 x 100 x 9 S/S RHS", "250X100X9RHS", R.SAME_FAMILY),
    ("200 UB 25", "200 UC 25", R.DIFFERENT),
    ("250 PFC FLEA", "250X90PFC", R.SAME_FAMILY),
    ("200 UB UC", "200UB25", R.DIFFERENT),
    ("200 UBX 25", "200UB25", R.DIFFERENT),
])
def test_section_comparison(design, shop, expected):
    assert R.compare_sections(design, shop) == expected


# ---------------------------------------------------------------------------------- reconciliation
def test_every_design_mark_gets_exactly_one_row_and_a_relation():
    p = pairing()
    rec = R.build_reconciliation(p)
    assert [r["mark"] for r in rec["rows"]] == list(p["design_schedule_as_printed"])
    assert all(r["relation"] for r in rec["rows"])
    assert rec["counts"]["design_marks"] == 30
    assert rec["counts"]["design_marks_without_shop_counterpart"] == 8
    assert sum(1 for r in rec["rows"] if r["shop_section"] is not None) == 22


def test_the_eight_unpaired_marks_say_so():
    rec = R.build_reconciliation(pairing())
    unpaired = {r["mark"] for r in rec["rows"] if r["relation"] == R.NO_COUNTERPART}
    assert unpaired == {"B8", "B11", "B12", "B29", "B31", "EA2", "EA3", "C6"}


def test_nothing_is_resolved_and_every_difference_is_open():
    rec = R.build_reconciliation(pairing())
    assert rec["counts"]["resolved"] == 0
    assert all(c["resolved"] is False and c["owner"] == "NOT ASSIGNED" for c in rec["conflicts"])
    assert all("UNRESOLVED" in r["status"] for r in rec["rows"])
    statuses = [c["status"] for c in rec["conflicts"]]
    assert statuses == ["OPEN CONFLICT", "OPEN CONFLICT", "INFORMATION", "NOT ESTABLISHED"]
    assert rec["counts"]["conflicts"] == 2


def test_no_shop_value_reaches_a_design_field():
    p = pairing()
    rec = R.build_reconciliation(p)
    for r in rec["rows"]:
        assert r["design_length"] == R.NOT_PRINTED
        assert r["design_section"] == p["design_schedule_as_printed"][r["mark"]]
    shop_lengths = {str(v[1]) for v in p["shop_straight_members"].values()}
    assert not any(str(r["design_section"]) in shop_lengths for r in rec["rows"])


def test_the_c10_row_links_to_the_wall_thickness_conflict():
    rec = R.build_reconciliation(pairing())
    c10 = next(r for r in rec["rows"] if r["mark"] == "C10")
    assert c10["relation"] == R.SAME_FAMILY and c10["conflicts"] == [1]
    assert next(r for r in rec["rows"] if r["mark"] == "B4")["conflicts"] == []


def test_a_mark_in_neither_list_is_called_out():
    p = copy.deepcopy(pairing())
    p["design_schedule_as_printed"]["ZZ9"] = "100 UB 10"
    row = next(r for r in R.build_reconciliation(p)["rows"] if r["mark"] == "ZZ9")
    assert row["relation"] == "NOT PAIRED AND NOT LISTED AS MISSING"


def test_the_input_is_not_changed():
    p = pairing()
    before = copy.deepcopy(p)
    R.build_reconciliation(p)
    assert p == before


# ---------------------------------------------------------------------------------- sheet
def text(path):
    return " ".join((pg.extract_text() or "") for pg in PdfReader(str(path)).pages).replace("\n", " ")


def test_sheet_states_the_rules_and_does_not_claim_readiness(tmp_path):
    out = R.render_reconciliation(tmp_path / "r.pdf", R.build_reconciliation(pairing()), package_id="P",
                                  issue_date=D)
    t = text(out)
    assert len(PdfReader(str(out)).pages) == 2
    assert "NOTHING HERE IS RESOLVED" in t and "NOT PRINTED ON THE DESIGN SHEETS" in t
    assert "SHOP-OBSERVED" in t and "PAIRING IS BY SECTION NAME ONLY" in t and "NOT FOR FABRICATION" in t
    assert "30 DESIGN MARKS; 8 HAVE NO SHOP COUNTERPART" in t and "39 STRAIGHT MEMBERS, 26 CURVED, 36 ASSEMBLY" in t
    assert "219X6.4CHS" in t and "3874" in t
    assert "READY FOR FABRICATION" not in t.replace("DOES NOT SAY THE JOB IS READY FOR FABRICATION", "")


def test_the_script_writes_the_sheet_and_a_report(tmp_path):
    done = subprocess.run([sys.executable, "-m", "scripts.cecil_reconciliation", "--out-dir", str(tmp_path),
                           "--date", "2026-11-23"], capture_output=True, text=True, cwd=str(ROOT))
    assert done.returncode == 0, done.stderr[-600:]
    report = json.loads((tmp_path / "cecil-reconciliation.json").read_text())
    assert report["counts"]["resolved"] == 0 and (tmp_path / "SS-REC-001.pdf").exists()
    assert report["source_sha256"] == sha(FIXTURE)
