"""M9 — DRAWING PRODUCTION ENGINE.

Focused tests for part, member and assembly drawing production over the real M8 Sarsfield
package and synthetic evidence fixtures. No database, Storage, network, secret or prohibited
fabrication-side document is used.
"""
from __future__ import annotations

import dataclasses
import datetime
import hashlib
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m9-drawings.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m9-drawings-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.cad_engine.a006_source_registry import (  # noqa: E402
    FABRICATION_COMPARISON_SOURCE_ID,
    STRUCTURAL_DESIGN_SOURCE_ID,
)
from app.cad_engine.design_fabrication_package import (  # noqa: E402
    DRAWING_STATUS_BLOCKED_MISSING_EVIDENCE,
    DRAWING_STATUS_FABRICATION_POSSIBLE,
    SupplementalFieldEvidence,
)
from app.cad_engine.drawing_production_engine import (  # noqa: E402
    DRAWING_CLASS_ASSEMBLY,
    DRAWING_CLASS_MEMBER,
    DRAWING_CLASS_PART,
    DRAWING_CLASS_PART_CANDIDATE,
    QA_BROKEN_REFERENCE,
    QA_DRAWING_BLOCKED,
    QA_INCONSISTENT_VIEW_DIMENSION,
    QA_INCORRECT_RELEASE_STATUS,
    QA_MISSING_APPROVAL,
    QA_MISSING_DIMENSION,
    QA_MISSING_HOLE_EVIDENCE,
    QA_MISSING_MATERIAL,
    QA_MISSING_QUANTITY,
    QA_MISSING_TITLE_BLOCK,
    QA_MISSING_WELD_EVIDENCE,
    QA_SCHEDULE_MISMATCH,
    REVIEW_BANNER,
    DrawingDimension,
    PlacementEvidence,
    ScheduleValidation,
    assess_drawing_models,
    build_assembly_drawing_model,
    build_member_drawing_model,
    build_part_drawing_model,
    drawing_number_for,
    generate_drawing_package,
)
from tests.test_real_world_a006_source_role_gate import (  # noqa: E402
    FABS,
    PROJECT,
    STRUCTURAL,
    build_store,
)
from tests.test_real_world_m7_design_fabrication_package import (  # noqa: E402
    GRADE,
    _build,
    _connection,
    _member,
    _page,
    _store,
)
from tests.test_real_world_m8_package_model_integration import (  # noqa: E402
    _build_real,
)

DATE = datetime.date(2026, 11, 6)


def _pdf_text(path: Path) -> str:
    return " ".join(
        page.extract_text() or "" for page in PdfReader(str(path)).pages)


@pytest.fixture(scope="module")
def real_package():
    return _build_real()


def _synthetic_member_package():
    member_a = _member(mark="B6")
    member_b = _member(mark="B7", detail="25/S101")
    store = build_store([{
        "source": STRUCTURAL,
        "document_id": "doc-synthetic",
        "drawing_id": "drawing-synthetic",
        "pages": [
            _page(4, members=[member_a, member_b]),
            _page(5, members=[member_a, member_b]),
            _page(12, connections=[_connection(
                connects=("B6", "B7"))]),
        ],
    }])
    grade_b = SupplementalFieldEvidence(
        evidence_id="SYNTHETIC-EV-B7-GRADE",
        mark="B7",
        field="grade",
        value="300PLUS",
        classification="FACT",
        source_id=STRUCTURAL_DESIGN_SOURCE_ID,
        drawing_number="S101",
        revision="F",
        page_number=4,
        citation=GRADE.citation,
        statement="SYNTHETIC: grade 300PLUS.",
    )
    return _build(store, supplemental_evidence=[GRADE, grade_b])


def _placements():
    return (
        PlacementEvidence(
            member_id="SS-M-0001", x_mm=0.0, y_mm=0.0, z_mm=0.0,
            rotation_z_deg=0.0, source_id=STRUCTURAL_DESIGN_SOURCE_ID,
            citation="SYNTHETIC placement: member 1 at the assembly origin"),
        PlacementEvidence(
            member_id="SS-M-0002", x_mm=5000.0, y_mm=0.0, z_mm=0.0,
            rotation_z_deg=0.0, source_id=STRUCTURAL_DESIGN_SOURCE_ID,
            citation="SYNTHETIC placement: member 2 at x=5000"),
    )


# ======================================================================================
# Part drawings
# ======================================================================================
def test_part_drawing_generated_for_a_review_eligible_real_part(real_package, tmp_path):
    result = generate_drawing_package(
        real_package, tmp_path, issue_date=DATE)
    part = next(
        item for item in result.part_models if item.part_id == "SS-PT-0003")
    assert part.can_render is True
    assert part.status == "REVIEW_DRAWING_POSSIBLE"
    artifact = next(
        item for item in result.artifacts
        if item.subject_id == "SS-PT-0003")
    text = _pdf_text(tmp_path / artifact.path)
    assert part.drawing_number in text
    assert REVIEW_BANNER in text
    assert "S401" in text
    assert "90" in text and "250" in text and "10" in text
    assert "NOT FOR FABRICATION" in text
    assert result.rendered_part_count == 2


def test_part_drawing_blocked_when_outline_evidence_is_incomplete(real_package, tmp_path):
    result = generate_drawing_package(
        real_package, tmp_path, issue_date=DATE)
    blocked = next(
        item for item in result.plan
        if item.subject_id == "SS-PT-0001")
    assert blocked.drawing_class == DRAWING_CLASS_PART
    assert blocked.can_render is False
    assert blocked.rendered is False
    assert blocked.status == DRAWING_STATUS_BLOCKED_MISSING_EVIDENCE
    assert blocked.blockers
    assert not any(
        item.subject_id == "SS-PT-0001" for item in result.artifacts)
    codes = {item.code for item in result.qa if item.subject_id == "SS-PT-0001"}
    assert QA_MISSING_DIMENSION in codes or QA_DRAWING_BLOCKED in codes


def test_holes_are_drawn_only_when_count_diameter_and_centres_are_explicit(
    real_package, tmp_path,
):
    part = next(item for item in real_package.parts if item.part_id == "SS-PT-0003")
    without = build_part_drawing_model(real_package, part)
    assert without.holes == ()

    with_holes = dataclasses.replace(
        part, hole_count=2, hole_diameter_mm=22.0,
        hole_centres_mm=((30.0, 45.0), (60.0, 45.0)))
    model = build_part_drawing_model(real_package, with_holes)
    assert len(model.holes) == 2
    assert all(hole[2] == 22.0 for hole in model.holes)
    assert any("HOLES" in view.name for view in model.views) is False  # holes live in FRONT


def test_missing_hole_evidence_is_recorded_not_inferred(real_package):
    part = next(item for item in real_package.parts if item.part_id == "SS-PT-0003")
    model = build_part_drawing_model(real_package, part)
    codes = {item.code for item in model.qa}
    assert QA_MISSING_HOLE_EVIDENCE in codes
    assert model.holes == ()


# ======================================================================================
# Member drawings
# ======================================================================================
def test_member_drawing_generated_when_full_evidence_is_present(tmp_path):
    package = _synthetic_member_package()
    result = generate_drawing_package(
        package, tmp_path, issue_date=DATE)
    assert result.rendered_member_count == 2
    member = next(
        item for item in result.member_models if item.source_mark == "B6")
    assert member.can_render is True
    artifact = next(
        item for item in result.artifacts
        if item.drawing_class == DRAWING_CLASS_MEMBER
        and item.subject_id == member.member_id)
    text = _pdf_text(tmp_path / artifact.path)
    assert member.drawing_number in text
    assert REVIEW_BANNER in text
    assert "4000" in text
    assert "200PFC" in text
    assert "300PLUS" in text
    assert "QUANTITY" in text


def test_member_drawing_blocked_when_length_or_grade_is_absent(real_package, tmp_path):
    result = generate_drawing_package(
        real_package, tmp_path, issue_date=DATE)
    assert result.rendered_member_count == 0
    blocked = [item for item in result.plan
               if item.drawing_class == DRAWING_CLASS_MEMBER]
    assert blocked
    assert all(not item.rendered for item in blocked)
    assert all(item.blockers for item in blocked)
    all_codes = {item.code for item in result.qa}
    assert QA_MISSING_DIMENSION in all_codes
    assert QA_MISSING_MATERIAL in all_codes
    assert QA_MISSING_QUANTITY in all_codes


# ======================================================================================
# Assembly drawings
# ======================================================================================
def test_assembly_drawing_generated_with_explicit_placements(tmp_path):
    package = _synthetic_member_package()
    result = generate_drawing_package(
        package, tmp_path, issue_date=DATE, placements=_placements())
    assert result.rendered_assembly_count == 1
    model = result.assembly_models[0]
    assert model.can_render is True
    artifact = next(
        item for item in result.artifacts
        if item.drawing_class == DRAWING_CLASS_ASSEMBLY)
    text = _pdf_text(tmp_path / artifact.path)
    assert model.drawing_number in text
    assert REVIEW_BANNER in text
    assert "ASSEMBLY PLAN" in text
    assert "B6" in text and "B7" in text
    assert "4000" in text
    assert model.bom


def test_assembly_drawing_blocked_without_placement_evidence(tmp_path):
    package = _synthetic_member_package()
    result = generate_drawing_package(
        package, tmp_path, issue_date=DATE)
    assert result.rendered_assembly_count == 0
    entry = next(
        item for item in result.plan
        if item.drawing_class == DRAWING_CLASS_ASSEMBLY)
    assert entry.rendered is False
    assert entry.blockers
    assert any(
        item.code == "QA_MISSING_ASSEMBLY_PLACEMENT"
        for item in result.qa)
    assert not any(
        item.drawing_class == DRAWING_CLASS_ASSEMBLY
        for item in result.artifacts)


# ======================================================================================
# Numbering, identity and review marking
# ======================================================================================
def test_drawing_numbers_are_deterministic_unique_and_steelspec_owned(real_package, tmp_path):
    first = generate_drawing_package(
        real_package, tmp_path / "first", issue_date=DATE)
    second = generate_drawing_package(
        real_package, tmp_path / "second", issue_date=DATE)
    first_numbers = [item.drawing_number for item in first.plan]
    second_numbers = [item.drawing_number for item in second.plan]
    assert first_numbers == second_numbers
    assert len(first_numbers) == len(set(first_numbers))
    assert all(number.startswith("SS-DWG-") for number in first_numbers)
    for forbidden in ("A006", "FAB-", "ISO-", "ASSY"):
        assert all(forbidden not in number for number in first_numbers)


def test_every_rendered_review_pdf_carries_the_review_banner(real_package, tmp_path):
    result = generate_drawing_package(
        real_package, tmp_path, issue_date=DATE)
    assert result.artifacts
    for artifact in result.artifacts:
        text = _pdf_text(tmp_path / artifact.path)
        assert REVIEW_BANNER in text
        assert "APPROVED FOR FABRICATION" not in text
        assert "FABRICATION_READY" not in text


# ======================================================================================
# Automated QA
# ======================================================================================
def test_qa_records_missing_evidence_for_real_package(real_package, tmp_path):
    result = generate_drawing_package(
        real_package, tmp_path, issue_date=DATE)
    codes = {item.code for item in result.qa}
    assert QA_MISSING_DIMENSION in codes
    assert QA_MISSING_MATERIAL in codes
    assert QA_MISSING_QUANTITY in codes
    assert QA_MISSING_HOLE_EVIDENCE in codes
    assert QA_MISSING_WELD_EVIDENCE in codes
    assert QA_MISSING_APPROVAL in codes
    assert QA_DRAWING_BLOCKED in codes


def test_qa_detects_duplicate_and_conflicting_identities(real_package):
    part = next(item for item in real_package.parts if item.part_id == "SS-PT-0003")
    model = build_part_drawing_model(real_package, part)
    records = assess_drawing_models(
        real_package, (model, model), (), (), ())
    codes = {item.code for item in records}
    assert "QA_DUPLICATE_IDENTITY" in codes


def test_qa_detects_inconsistent_view_dimensions(real_package):
    part = next(item for item in real_package.parts if item.part_id == "SS-PT-0003")
    model = build_part_drawing_model(real_package, part)
    conflicting = dataclasses.replace(
        model,
        dimensions=(
            DrawingDimension("LENGTH", 90.0, "FACT", part.citation),
            DrawingDimension("LENGTH", 250.0, "FACT", part.citation),
        ),
    )
    records = assess_drawing_models(real_package, (conflicting,), (), (), ())
    assert QA_INCONSISTENT_VIEW_DIMENSION in {
        item.code for item in records}


def test_qa_detects_broken_assembly_member_reference(real_package):
    package = _synthetic_member_package()
    model = build_assembly_drawing_model(package, package.assemblies[0])
    broken = dataclasses.replace(
        model, member_ids=("SS-M-9999",))
    records = assess_drawing_models(package, (), (), (broken,), ())
    assert QA_BROKEN_REFERENCE in {item.code for item in records}


def test_qa_detects_schedule_mismatch(real_package, tmp_path):
    package = dataclasses.replace(real_package, schedules={})
    result = generate_drawing_package(
        package, tmp_path, issue_date=DATE)
    assert QA_SCHEDULE_MISMATCH in {item.code for item in result.qa}


def test_qa_detects_missing_title_block_and_provenance(real_package):
    part = next(item for item in real_package.parts if item.part_id == "SS-PT-0003")
    model = build_part_drawing_model(real_package, part)
    missing_title = dataclasses.replace(
        model, drawing_number="", source_ids=(), citations=())
    records = assess_drawing_models(
        real_package, (missing_title,), (), (), ())
    codes = {item.code for item in records}
    assert QA_MISSING_TITLE_BLOCK in codes
    assert "QA_MISSING_PROVENANCE" in codes


def test_fabrication_possible_does_not_release_without_approval(real_package):
    part = next(item for item in real_package.parts if item.part_id == "SS-PT-0003")
    model = build_part_drawing_model(real_package, part)
    fabrication_possible = dataclasses.replace(
        model, status=DRAWING_STATUS_FABRICATION_POSSIBLE)
    records = assess_drawing_models(
        real_package, (fabrication_possible,), (), (), ())
    assert QA_INCORRECT_RELEASE_STATUS in {item.code for item in records}
    assert real_package.fabrication_ready is False


# ======================================================================================
# Manifest, plan and prohibited sources
# ======================================================================================
def test_manifest_and_qa_register_cover_every_artifact_and_blocked_drawing(
    real_package, tmp_path,
):
    result = generate_drawing_package(
        real_package, tmp_path, issue_date=DATE)
    manifest = json.loads((tmp_path / "drawing-manifest.json").read_text())
    qa_register = json.loads(
        (tmp_path / "drawing-qa-register.json").read_text())
    plan = json.loads((tmp_path / "drawing-plan.json").read_text())

    assert manifest["schema"] == "steelspec-drawing-production-1"
    assert manifest["readiness"]["fabrication_ready"] is False
    assert manifest["source_provenance"]["prohibited_sources_used"] == []
    assert len(manifest["plan"]) == len(plan["plan"]) == len(
        real_package.parts) + len(real_package.members) + len(
        real_package.assemblies) + len(real_package.connections) + len(
        real_package.part_candidates)
    for artifact in manifest["artifacts"]:
        path = tmp_path / artifact["path"]
        assert path.exists()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == artifact["sha256"]
    assert len(qa_register["records"]) == len(manifest["qa"])
    assert qa_register["counts"]
    blocked = [item for item in plan["plan"] if not item["rendered"]]
    assert blocked
    assert all(item["blockers"] for item in blocked)


def test_prohibited_comparison_source_never_reaches_a_drawing(tmp_path):
    store = _store(extra_entries=[{
        "source": FABS,
        "document_id": "doc-fabs",
        "drawing_id": "drawing-fabs",
        "pages": [_page(
            44, connections=[_connection(detail="FAB-25/S101")],
            drawing="FAB-044", revision="2")],
    }])
    package = _build(store)
    result = generate_drawing_package(
        package, tmp_path, issue_date=DATE)
    manifest = json.loads((tmp_path / "drawing-manifest.json").read_text())
    assert manifest["source_provenance"]["prohibited_sources_used"] == []
    for artifact in result.artifacts:
        text = _pdf_text(tmp_path / artifact.path)
        assert "FAB-044" not in text
        assert "FAB-25/S101" not in text
    assert all(
        part.source_id != FABRICATION_COMPARISON_SOURCE_ID
        for part in package.parts)
