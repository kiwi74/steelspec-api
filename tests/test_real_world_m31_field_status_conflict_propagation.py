"""M31 — field-level evidence status and conflict propagation tests.

These tests prove the M30B SS-PT-0014 anchor-grade conflict is represented as CONFLICTED,
that the recorded 8.8 capture is preserved but not admitted, that the conflict reaches the
register/schedule/PDF/QA surfaces, and that the four release gates remain false.

The M30 package is read-only: the tests assert it is unchanged and still carries the pre-M31
representation.
"""
from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from pypdf import PdfReader

from app.cad_engine import field_conflict_overlay as overlay
from app.cad_engine import field_evidence_status as status
from app.cad_engine import m30b_field_conflicts as m30b
from app.cad_engine.preliminary_package_gate import evaluate_preliminary_package

REPO = Path(__file__).resolve().parents[1]
PACKAGE = REPO / "artifacts" / "a006-m31-production-package"
M30_PACKAGE = REPO / "artifacts" / "a006-m30-production-package"
TARGET = "SS-PT-0014"
FIELD = "bolt_grade"
RECORDED = "8.8"


def _read(relative: str) -> object:
    return json.loads((PACKAGE / relative).read_text(encoding="utf-8"))


def _pdf_text(path: Path) -> str:
    return "\n".join(
        (page.extract_text() or "") for page in PdfReader(str(path)).pages)


def _require_package() -> None:
    if not PACKAGE.is_dir():
        pytest.skip("the M31 package has not been built")


@dataclasses.dataclass(frozen=True)
class _Part:
    part_id: str
    bolt_grade: str | None
    field_status: dict = dataclasses.field(default_factory=dict)
    conflicted_fields: tuple = ()
    conflict_statements: dict = dataclasses.field(default_factory=dict)
    conflict_ids: dict = dataclasses.field(default_factory=dict)


# ======================================================================================
# Vocabulary
# ======================================================================================
def test_canonical_status_vocabulary_accepts_all_seven_statuses():
    assert status.STATUSES == (
        "FACT", "DERIVED", "INFERENCE", "UNRESOLVED",
        "NOT_ESTABLISHED", "CONFLICTED", "ENGINEERING_APPROVAL_REQUIRED")
    for value in status.STATUSES:
        assert status.validate_status(value) == value
    with pytest.raises(ValueError):
        status.validate_status("SUPPORTED")


def test_status_translation_from_component_and_completeness_vocabularies():
    assert status.translate_component_classification(
        "EXPLICITLY_SUPPORTED") == "FACT"
    assert status.translate_component_classification(
        "AMBIGUOUS_OR_CONFLICTED") == "CONFLICTED"
    assert status.translate_component_classification(
        "REQUIRES_ENGINEER_CONFIRMATION") == "ENGINEERING_APPROVAL_REQUIRED"
    assert status.translate_component_status("A_PRINTED_FACT") == "FACT"
    assert status.translate_component_status("E_NOT_ESTABLISHED") == "NOT_ESTABLISHED"
    assert status.translate_completeness_classification(
        "CONFLICTED") == "CONFLICTED"
    assert status.translate_reconciliation_state("CONFLICTED") == "CONFLICTED"


def test_resolve_status_conflicted_outranks_fact():
    assert status.resolve_status("FACT", "CONFLICTED") == "CONFLICTED"
    assert status.resolve_status("FACT", "NOT_ESTABLISHED") == "NOT_ESTABLISHED"
    assert status.resolve_status("DERIVED", "FACT") == "DERIVED"
    assert status.is_decided("CONFLICTED") is False
    assert status.is_decided("FACT") is True


# ======================================================================================
# M30B record and overlay validation
# ======================================================================================
def test_m30b_conflict_record_is_complete_and_cited():
    conflict = m30b.M30B_SS_PT_0014_ANCHOR_GRADE
    assert conflict.entity_type == "PART"
    assert conflict.entity_id == TARGET
    assert conflict.field == FIELD
    assert conflict.recorded_value == RECORDED
    assert conflict.admitted_status == "CONFLICTED"
    assert conflict.no_replacement_value is True
    assert conflict.raw_capture_preserved is True
    assert any("M30B" in item for item in conflict.citations)
    assert any("S402" in item for item in conflict.citations)
    overlay.validate_conflict(conflict)


def test_overlay_refuses_missing_recorded_value():
    conflict = dataclasses.replace(
        m30b.M30B_SS_PT_0014_ANCHOR_GRADE, recorded_value=None)
    with pytest.raises(overlay.ConflictRefused):
        overlay.validate_conflict(conflict)


def test_overlay_refuses_replacement_value():
    conflict = dataclasses.replace(
        m30b.M30B_SS_PT_0014_ANCHOR_GRADE, no_replacement_value=False)
    with pytest.raises(overlay.ConflictRefused):
        overlay.validate_conflict(conflict)


def test_overlay_refuses_missing_m30b_citation():
    conflict = dataclasses.replace(
        m30b.M30B_SS_PT_0014_ANCHOR_GRADE,
        citations=("38958_60 Sarsfield Structural drawings.pdf S402 page 13 rev B "
                   "detail 41/S101", "another design citation"))
    with pytest.raises(overlay.ConflictRefused):
        overlay.validate_conflict(conflict)


def test_overlay_refuses_unknown_field():
    part = _Part(part_id=TARGET, bolt_grade=RECORDED)
    conflict = dataclasses.replace(
        m30b.M30B_SS_PT_0014_ANCHOR_GRADE, field="not_a_field")
    with pytest.raises(overlay.ConflictRefused):
        overlay.apply_conflicts_to_parts((part,), (conflict,))


def test_overlay_applies_conflict_without_changing_recorded_value():
    part = _Part(part_id=TARGET, bolt_grade=RECORDED)
    updated = overlay.apply_conflicts_to_parts(
        (part,), m30b.M30B_FIELD_CONFLICTS)[0]
    assert updated.bolt_grade == RECORDED
    assert updated.field_status[FIELD] == "CONFLICTED"
    assert updated.conflicted_fields == (FIELD,)
    assert updated.conflict_ids[FIELD] == m30b.M30B_SS_PT_0014_ANCHOR_GRADE.conflict_id
    assert "CONFLICTED" in updated.conflict_statements[FIELD]


def test_field_status_projection_marks_conflicted_and_missing():
    part = _Part(part_id=TARGET, bolt_grade=RECORDED)
    part = dataclasses.replace(
        part,
        field_status={FIELD: "CONFLICTED"},
        conflicted_fields=(FIELD,),
        conflict_statements={FIELD: "conflicted"},
        conflict_ids={FIELD: m30b.M30B_SS_PT_0014_ANCHOR_GRADE.conflict_id})
    # The projection uses duck-typed attribute access; add the fields it reads.
    part = SimpleNamespace(
        **dataclasses.asdict(part),
        field_evidence_status={},
        citation="S402 page 13 rev B detail 41/S101",
        outline_length_mm=350,
        outline_width_mm=250,
        outline_thickness_mm=10,
        hole_count=4,
        hole_diameter_mm=None,
        hole_centres_mm=[[170, 40], [320, 40], [170, 210], [320, 210]],
        bolt_quantity=4,
        bolt_size="M16",
        material_grade=None,
        quantity=None,
        weld_evidence=None,
        approval_status="NOT_APPROVED",
    )
    package = SimpleNamespace(
        identity=SimpleNamespace(package_id="test-package"),
        parts=(part,), members=(), connections=())
    register = overlay.build_field_status_register(
        package, m30b.M30B_FIELD_CONFLICTS, generated_on="2026-11-06")
    rows = {
        (row["entity_type"], row["entity_id"], row["field"]): row
        for row in register["records"]}
    grade = rows[("PART", TARGET, FIELD)]
    assert grade["status"] == "CONFLICTED"
    assert grade["admitted"] is False
    assert grade["value"] == RECORDED
    assert grade["conflict_id"]
    hole = rows[("PART", TARGET, "hole_diameter_mm")]
    assert hole["status"] == "NOT_ESTABLISHED"
    assert hole["value"] is None


# ======================================================================================
# Built M31 package
# ======================================================================================
def test_m31_package_exists_and_gate_passes():
    _require_package()
    result = evaluate_preliminary_package(PACKAGE)
    assert result.passed, [
        (check.code, check.findings) for check in result.checks
        if not check.passed]
    assert [check.code for check in result.checks] == [
        f"FS{number:02d}" for number in range(1, 11)]


def test_m31_package_marks_conflict_and_preserves_raw_value():
    _require_package()
    rows = _read("schedules/plate_schedule.json")
    row = next(item for item in rows if item["part_id"] == TARGET)
    assert row["bolt_grade"] == RECORDED
    assert row["bolt_grade_status"] == "CONFLICTED"
    assert row["bolt_grade_admitted"] is False
    evidence = row["field_evidence"][FIELD]
    assert evidence["classification"] == "CONFLICTED"
    assert evidence["admitted"] is False
    assert evidence["raw_capture_classification"]
    assert evidence["conflict_id"]


def test_m31_package_component_matrix_marks_conflict():
    _require_package()
    matrix = _read("registers/component-evidence-matrix.json")
    record = next(
        item for item in matrix["records"] if item.get("part_id") == TARGET)
    cell = record["cells"]["bolt"]
    assert cell["classification"] == "CONFLICTED"
    assert cell["admitted"] is False
    assert cell["value"]["grade"] == RECORDED
    assert cell["raw_capture_classification"] == "FACT"
    assert record["conflicted_fields"] == [FIELD]


def test_m31_package_completeness_marks_conflict():
    _require_package()
    completeness = _read("registers/whole-project-completeness-register.json")
    entity = next(
        item for item in completeness["entities"]
        if item.get("entity_id") == TARGET and item.get("entity_type") == "PART")
    field = next(item for item in entity["fields"] if item["field"] == FIELD)
    assert field["classification"] == "CONFLICTED"
    assert field["status"] == "CONFLICTED"
    assert field["value"] == RECORDED
    assert field["raw_capture_classification"] == "FACT"
    assert field["admitted"] is False


def test_m31_package_part_review_register_lists_conflict():
    _require_package()
    register = _read("registers/part-review-register.json")
    sheet = next(
        item for item in register["sheets"] if item["part_id"] == TARGET)
    assert sheet["conflicted_fields"] == [FIELD]
    assert sheet["conflict_ids"][FIELD]
    assert "NOT FOR FABRICATION" in sheet["banner"].upper()
    assert "conflicted bolt_grade" in sheet["fabrication_blockers"]


def test_m31_package_unresolved_and_qa_contain_conflict():
    _require_package()
    qa = _read("registers/project-qa-register.json")
    unresolved = _read("registers/unresolved-engineering-register.json")
    for payload in (qa, unresolved):
        record = next(
            item for item in payload["records"]
            if item.get("code") == "CONFLICTED_FIELD_NOT_RESOLVED")
        assert record["affected_object"] == TARGET
        assert record["classification"] == "CONFLICTED"
        assert FIELD in record["statement"]
        assert record["required_resolution"]
        assert any("M30B" in item for item in record["evidence_references"])
    assert unresolved["count"] == len(unresolved["records"])


def test_m31_package_bom_row_is_unresolved_and_not_admitted():
    _require_package()
    bom = _read("bom/bill-of-materials.json")
    row = next(
        item for item in bom["rows"] if item["steel_spec_id"] == TARGET)
    assert row["status"] == "UNRESOLVED"
    assert row["bolt_grade"] == RECORDED
    assert row["bolt_grade_status"] == "CONFLICTED"
    assert row["bolt_grade_admitted"] is False
    assert "conflicted bolt_grade" in row["reasons"]
    assert row["quantity"] is None


def test_m31_package_readiness_keeps_four_gates_false():
    _require_package()
    readiness = _read("package-readiness.json")
    for gate in (
            "fabrication_ready", "engineering_approved",
            "independent_verification", "release_authorized"):
        assert readiness[gate] is False
    assert any(
        f"{TARGET}.{FIELD}" in blocker for blocker in readiness["blockers"])


def test_m31_review_and_production_pdfs_show_conflict():
    _require_package()
    review = _pdf_text(
        PACKAGE / "drawing-production/part-review-sheets/"
        "SS-DWG-PR-C0F941BA-part-review.pdf")
    production = _pdf_text(
        PACKAGE / "drawing-production/drawings/SS-DWG-P-E3B0A5CB-part.pdf")
    assert "CONFLICTED" in review.upper()
    assert "NOT FOR FABRICATION" in review.upper()
    assert "8.8  [SUPPORTED" not in review
    assert "8.8 [SUPPORTED" not in review
    assert "GRADE CONFLICTED" in production.upper()
    assert "HOLE DIAMETER NOT STATED" in production.upper()
    assert "NOT FOR FABRICATION" in production.upper()
    assert "4 × M16 8.8 — NOMINAL" not in production


def test_m31_package_keeps_other_established_ss_pt_0014_facts():
    _require_package()
    rows = _read("schedules/plate_schedule.json")
    row = next(item for item in rows if item["part_id"] == TARGET)
    assert row["length_mm"] == 350
    assert row["width_mm"] == 250
    assert row["thickness_mm"] == 10
    assert row["hole_count"] == 4
    assert row["hole_centres_mm"] == [
        [170, 40], [320, 40], [170, 210], [320, 210]]
    assert row["bolt_quantity"] == 4
    assert row["bolt_size"] == "M16"
    assert row["hole_diameter_mm"] is None
    assert row["material_grade"] is None
    assert row["quantity"] is None
    assert "weld_evidence" in row["missing_fields"]
    assert row["weld_type"] is None
    assert row["weld_size"] is None
    assert row["weld_extent"] is None
    assert row["approval_status"] == "NOT_APPROVED"


def test_m31_package_does_not_infer_hole_diameter_or_no_weld():
    _require_package()
    rows = _read("schedules/plate_schedule.json")
    row = next(item for item in rows if item["part_id"] == TARGET)
    assert row["hole_diameter_mm"] is None
    assert "hole_diameter_mm" in row["missing_fields"]
    assert "weld_evidence" in row["missing_fields"]
    assert all("NO_WELD" not in str(item) for item in row["missing_fields"])
    assert row["weld_type"] is None
    assert row["weld_size"] is None
    assert row["weld_extent"] is None


def test_m30_package_is_unchanged_and_retains_pre_m31_representation():
    _require_package()
    manifest = json.loads(
        (M30_PACKAGE / "package-manifest.json").read_text(encoding="utf-8"))
    for artifact in manifest["artifacts"]:
        path = M30_PACKAGE / artifact["path"]
        assert path.is_file(), artifact["path"]
        import hashlib

        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        assert digest == artifact["sha256"], artifact["path"]
    review = _pdf_text(
        M30_PACKAGE / "drawing-production/part-review-sheets/"
        "SS-DWG-PR-C0F941BA-part-review.pdf")
    assert "SUPPORTED_WITH_SCOPE_LIMITATION" in review
    assert "CONFLICTED" not in review.upper()
