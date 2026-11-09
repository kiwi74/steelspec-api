"""DISPATCH ONE SINGLE-PART SHEET alongside the reviewed connection PDF.

WHAT THIS PROVES
================
- The offline reviewed-connection workflow can generate a real single-part PDF for ONE
  explicitly named member, using the preserved `PlacedMember.validated_member`/quantity and
  the existing helper. The connection PDF remains the primary artifact.
- The dispatch result carries both files in deterministic order and the explicit 7AG
  identity expectation, derived from the member data — never from the generated PDF.
- 7AG verifies both, 7AQ accepts both, and 7AR packages both with deterministic names and
  manifest entries.
- An unknown member or a missing quantity makes the part generation fail honestly; nothing
  is marked ready.
"""
from __future__ import annotations

import dataclasses
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://dispatch-part.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "dispatch-part-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

import app.cad_engine.project_workflow as workflow_module  # noqa: E402
from app.cad_engine.drawing_dispatch import (  # noqa: E402
    OUTPUT_STATUS_GENERATION_FAILED,
    SinglePartArtifactExpectation,
)
from app.cad_engine.drawing_output_verification import (  # noqa: E402
    ARTIFACT_KIND_CONNECTION,
    ARTIFACT_KIND_SINGLE_PART,
    VERIFICATION_STATUS_NO_ARTIFACT,
    VERIFICATION_STATUS_VERIFIED,
)
from app.cad_engine.exception_resolution import (  # noqa: E402
    build_exception_resolution_package,
)
from app.cad_engine.fabrication_package import (  # noqa: E402
    PACKAGE_STATUS_BLOCKED,
    PACKAGE_STATUS_READY,
    build_fabrication_package,
)
from app.cad_engine.production_acceptance import (  # noqa: E402
    ACCEPTANCE_STATUS_ACCEPTED,
    ACCEPTANCE_STATUS_NOT_ACCEPTED,
    accept_production_job,
)
from app.cad_engine.project_automation import evaluate_project_for_automation  # noqa: E402
from app.cad_engine.project_connection_review import (  # noqa: E402
    create_project_connection_collection,
)
from app.cad_engine.project_extraction_intake import intake_page_extractions  # noqa: E402
from tests.test_project_extraction_intake import needs_real_capture  # noqa: E402
from tests.test_real_world_multi_member_connection import (  # noqa: E402
    JOURNEY_MEMBER_PLACEMENTS,
    JOURNEY_MEMBER_ROWS,
    JOURNEY_PACKAGE_ID,
    JOURNEY_PROJECT_ID,
    JOURNEY_SOURCE_DRAWING_ID,
    SELBY_PAGE_COUNT,
    SOURCE_DOCUMENT_SHA256,
    Page5SectionMatcher,
    _journey_reviewer_resolutions,
    _page5_capture,
    _page5_joint_decisions,
    _view_b_b_entry,
)


def _journey(tmp_path, *, member_mark="005", member_marks=None):
    page5 = _page5_capture()
    marks = tuple(member["mark"] for member in page5["raw_members"])
    full_intake = intake_page_extractions(
        [page5], project_id=JOURNEY_PROJECT_ID,
        source_drawing_id=JOURNEY_SOURCE_DRAWING_ID,
        known_member_marks=marks, drawing_set_page_count=SELBY_PAGE_COUNT,
    )
    scoped = create_project_connection_collection(
        [_view_b_b_entry(page5)], project_id=JOURNEY_PROJECT_ID,
        source_drawing_id=JOURNEY_SOURCE_DRAWING_ID, known_member_marks=marks,
        # The shared reviewer fixture's located-hole answer declares this document SHA;
        # a collection that cannot state it is (correctly) refused by the hole binding.
        source_document_sha256=SOURCE_DOCUMENT_SHA256,
    )
    intake = dataclasses.replace(full_intake, collection=scoped)
    initial = evaluate_project_for_automation(scoped, intake=intake)
    built = build_exception_resolution_package(
        initial, scoped, member_rows=JOURNEY_MEMBER_ROWS)
    group = next(g for g in built.connection_tasks
                 if g.review_package_id == JOURNEY_PACKAGE_ID)
    workflow = workflow_module.start_project_workflow(
        scoped, intake=intake, member_rows=JOURNEY_MEMBER_ROWS,
        member_placements=JOURNEY_MEMBER_PLACEMENTS,
        section_matcher=Page5SectionMatcher(),
        plate_joint_reader=_page5_joint_decisions,
    )
    return workflow_module.resolve_project_connection(
        workflow, package_id=JOURNEY_PACKAGE_ID,
        resolutions=_journey_reviewer_resolutions(group), output_dir=tmp_path,
        **({"single_part_member_marks": member_marks} if member_marks is not None
           else {"single_part_member_mark": member_mark}),
    )


def _pdf_text(path):
    return "\n".join(page.extract_text() or "" for page in PdfReader(str(path)).pages)


# ======================================================================================
# 1. Real part PDF alongside the connection PDF; both independently verified.
# ======================================================================================
@needs_real_capture
def test_one_member_produces_a_real_part_pdf_alongside_the_connection_pdf(tmp_path):
    workflow = _journey(tmp_path)
    record = workflow.connection_records[0]
    dispatch = record.dispatch_result

    assert dispatch.output_status != OUTPUT_STATUS_GENERATION_FAILED
    assert len(dispatch.generated_files) == 2
    connection_pdf, part_pdf = dispatch.generated_files
    assert connection_pdf.name.endswith("-fabrication.pdf")
    assert part_pdf.name.endswith("-005-part.pdf")
    assert part_pdf.is_file() and part_pdf.read_bytes().startswith(b"%PDF")

    part_text = _pdf_text(part_pdf)
    for needle in ("STEELSPEC", "FAB-005", "MARK", "005", "SECTION", "310UB40",
                   "LENGTH", "5017", "QTY", "1"):
        assert needle in part_text, needle

    assert len(dispatch.single_part_expectations) == 1
    expectation = dispatch.single_part_expectations[0]
    assert isinstance(expectation, SinglePartArtifactExpectation)
    assert expectation.path == part_pdf
    assert expectation.piece_mark == "005"
    assert expectation.section == "310UB40"
    assert expectation.length_mm == 5017
    assert expectation.quantity == 1

    verification = record.verification_result
    assert verification.verification_status == VERIFICATION_STATUS_VERIFIED
    assert [artifact.artifact_kind for artifact in verification.artifacts] == [
        ARTIFACT_KIND_CONNECTION, ARTIFACT_KIND_SINGLE_PART]
    assert all(artifact.verification_status == VERIFICATION_STATUS_VERIFIED
               for artifact in verification.artifacts)
    assert verification.artifacts[1].artifact_path == part_pdf


# ======================================================================================
# 2. 7AQ accepts both; 7AR packages both with deterministic manifest entries.
# ======================================================================================
@needs_real_capture
def test_acceptance_and_package_consume_both_artifacts(tmp_path):
    workflow = _journey(tmp_path)
    acceptance = accept_production_job(workflow)

    assert acceptance.status == ACCEPTANCE_STATUS_ACCEPTED
    connection_acceptance = acceptance.connections[0]
    assert connection_acceptance.accepted is True
    assert len(connection_acceptance.artifacts) == 2
    assert [artifact.artifact_kind for artifact in connection_acceptance.artifacts] == [
        ARTIFACT_KIND_CONNECTION, ARTIFACT_KIND_SINGLE_PART]

    package = build_fabrication_package(acceptance, output_dir=tmp_path / "pkg")
    assert package.status == PACKAGE_STATUS_READY
    assert [item.drawing_number for item in package.items] == [
        "STEELSPEC-001", "STEELSPEC-001-2"]
    assert [item.filename for item in package.items] == [
        "STEELSPEC-001.pdf", "STEELSPEC-001-2.pdf"]
    assert package.items[1].artifact_kind == ARTIFACT_KIND_SINGLE_PART
    assert package.items[1].piece_mark == "005"
    assert (tmp_path / "pkg" / "drawings" / "STEELSPEC-001-2.pdf").is_file()


# ======================================================================================
# 3. Unknown member / missing quantity: the part fails, nothing is ready.
# ======================================================================================
@needs_real_capture
def test_an_unknown_member_mark_fails_the_part_sheet(tmp_path):
    workflow = _journey(tmp_path, member_mark="NOT-A-MEMBER")
    record = workflow.connection_records[0]

    assert record.dispatch_result.output_status == OUTPUT_STATUS_GENERATION_FAILED
    assert record.verification_result.verification_status == VERIFICATION_STATUS_NO_ARTIFACT
    assert not list(tmp_path.glob("*-NOT-A-MEMBER-part.pdf"))

    acceptance = accept_production_job(workflow)
    assert acceptance.status == ACCEPTANCE_STATUS_NOT_ACCEPTED
    package = build_fabrication_package(acceptance, output_dir=tmp_path / "pkg")
    assert package.status == PACKAGE_STATUS_BLOCKED
    assert package.manifest_path is None


@needs_real_capture
def test_a_missing_quantity_fails_the_part_sheet(monkeypatch, tmp_path):
    monkeypatch.setitem(JOURNEY_MEMBER_ROWS["005"], "quantity", None)

    workflow = _journey(tmp_path, member_mark="005")
    record = workflow.connection_records[0]

    assert record.dispatch_result.output_status == OUTPUT_STATUS_GENERATION_FAILED
    assert record.verification_result.verification_status == VERIFICATION_STATUS_NO_ARTIFACT
    assert not list(tmp_path.glob("*-005-part.pdf"))

    acceptance = accept_production_job(workflow)
    assert acceptance.status == ACCEPTANCE_STATUS_NOT_ACCEPTED
    package = build_fabrication_package(acceptance, output_dir=tmp_path / "pkg")
    assert package.status == PACKAGE_STATUS_BLOCKED
    assert package.manifest_path is None


# ======================================================================================
# 4. ALL eligible members: one connection sheet plus one part sheet per member.
# ======================================================================================
ALL_MARKS = ("PL025", "005", "PL032", "PL018")  # deliberately scrambled caller order
ASSEMBLY_ORDER = ("005", "PL018", "PL032", "PL025")


@needs_real_capture
def test_all_eligible_members_get_their_own_part_sheet(tmp_path):
    workflow = _journey(tmp_path, member_marks=ALL_MARKS)
    dispatch = workflow.connection_records[0].dispatch_result

    assert len(dispatch.generated_files) == 5
    connection_pdf, *part_pdfs = dispatch.generated_files
    assert connection_pdf.name.endswith("-fabrication.pdf")
    # Deterministic: the ASSEMBLY's member order, not the caller's sequence order.
    assert [path.name for path in part_pdfs] == [
        f"CONN-SELBY-VIEW-BB-{mark}-part.pdf" for mark in ASSEMBLY_ORDER]

    assert [expectation.piece_mark for expectation in dispatch.single_part_expectations] == \
        list(ASSEMBLY_ORDER)
    for expectation in dispatch.single_part_expectations:
        row = JOURNEY_MEMBER_ROWS[expectation.piece_mark]
        assert expectation.section == row["section_name"]
        assert expectation.length_mm == row["length_mm"]
        assert expectation.quantity == row["quantity"]

    for mark, path in zip(ASSEMBLY_ORDER, part_pdfs):
        assert path.is_file()
        assert mark in _pdf_text(path)

    verification = workflow.connection_records[0].verification_result
    assert verification.verification_status == VERIFICATION_STATUS_VERIFIED
    assert len(verification.artifacts) == 5
    assert [artifact.artifact_kind for artifact in verification.artifacts] == [
        ARTIFACT_KIND_CONNECTION] + [ARTIFACT_KIND_SINGLE_PART] * 4
    assert all(artifact.verification_status == VERIFICATION_STATUS_VERIFIED
               for artifact in verification.artifacts)

    acceptance = accept_production_job(workflow)
    assert acceptance.status == ACCEPTANCE_STATUS_ACCEPTED
    assert len(acceptance.connections[0].artifacts) == 5

    package = build_fabrication_package(acceptance, output_dir=tmp_path / "pkg")
    assert package.status == PACKAGE_STATUS_READY
    assert [item.drawing_number for item in package.items] == [
        "STEELSPEC-001", "STEELSPEC-001-2", "STEELSPEC-001-3",
        "STEELSPEC-001-4", "STEELSPEC-001-5"]
    assert [item.piece_mark for item in package.items] == [
        None, *ASSEMBLY_ORDER]
    assert [item.artifact_kind for item in package.items] == [
        None] + [ARTIFACT_KIND_SINGLE_PART] * 4
    assert package.summary.total_accepted_connections == 1
    assert package.summary.total_drawing_artifacts == 5


# ======================================================================================
# 5. ONE invalid member prevents a complete package, while other sheets still generate.
# ======================================================================================
@needs_real_capture
def test_one_invalid_member_prevents_a_complete_package(monkeypatch, tmp_path):
    monkeypatch.setitem(JOURNEY_MEMBER_ROWS["PL018"], "quantity", None)

    workflow = _journey(tmp_path, member_marks=ALL_MARKS)
    record = workflow.connection_records[0]

    assert record.dispatch_result.output_status == OUTPUT_STATUS_GENERATION_FAILED
    assert "PL018" in (record.dispatch_result.generation_error or "")
    # The connection and the other eligible members were still generated; the failed
    # member's sheet was not, and the dispatch says so explicitly.
    generated_names = [path.name for path in record.dispatch_result.generated_files]
    assert generated_names[0] == "CONN-SELBY-VIEW-BB-fabrication.pdf"
    assert "CONN-SELBY-VIEW-BB-PL018-part.pdf" not in generated_names
    for mark in ("005", "PL032", "PL025"):
        assert f"CONN-SELBY-VIEW-BB-{mark}-part.pdf" in generated_names

    assert record.verification_result.verification_status == VERIFICATION_STATUS_NO_ARTIFACT
    acceptance = accept_production_job(workflow)
    assert acceptance.status == ACCEPTANCE_STATUS_NOT_ACCEPTED

    package = build_fabrication_package(acceptance, output_dir=tmp_path / "pkg")
    assert package.status == PACKAGE_STATUS_BLOCKED
    assert package.manifest_path is None
    assert not (tmp_path / "pkg" / "project-manifest.json").exists()
