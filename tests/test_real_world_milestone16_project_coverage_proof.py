"""MILESTONE 16 — STEP 5 REAL-WORLD PROJECT COVERAGE PROOF.

End-to-end evidence composition only. These tests use the existing source-set,
deliverable-inventory and project-coverage contracts against:

  * Selby C1136 sheet 005 (Rev A vs the separate, unresolved Rev 2 evidence);
  * Sarsfield FABS drawing 002 (B-B package evidence; A-A/PL062/overall missing);
  * the A006 assembly pilot (PL032 conflict; unresolved material rows).

They do NOT integrate acceptance, claim fabrication readiness, choose a governing revision,
or invent source/artifact evidence. The one controlled COVERED proof uses an explicitly
labelled TEST-FIXTURE applicability decision; that is not engineering approval.
"""
from __future__ import annotations

import os

os.environ.setdefault("SUPABASE_URL", "https://m16-proof.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m16-proof-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.accuracy.sarsfield_002_inventory import (  # noqa: E402
    SARSFIELD_002_INVENTORY,
    SARSFIELD_002_REV_2_ISSUE,
)
from app.accuracy.selby_sheet_005 import (  # noqa: E402
    SOURCE_DOCUMENT_SHA256,
    SOURCE_DRAWING_NUMBER,
    SOURCE_PAGE_NUMBER,
    SOURCE_REVISION,
)
from app.cad_engine.project_coverage import (  # noqa: E402
    COVERED,
    MISSING,
    OUT_OF_SCOPE,
    UNRESOLVED,
    UNVERIFIED,
    ProjectCoverageEvidence,
    ProjectPackageEvidence,
    evaluate_project_coverage,
)
from app.cad_engine.project_deliverable_inventory import (  # noqa: E402
    KIND_MATERIAL_LIST_ROW,
    KIND_PART_SHEET,
    PROJECT_INVENTORY_PARTIAL,
)
from app.cad_engine.project_source_set import ProjectSourceSet  # noqa: E402
from tests.test_real_world_milestone16_project_coverage import (  # noqa: E402
    SARSFIELD_SHA256,
    _a006_inventory,
    _pl008_item,
    _pl008_link,
    _pl008_requirement,
    _positive_evidence,
    _positive_inventory,
    _sarsfield_inventory,
    _sarsfield_source_set,
    _selby_inventory,
    _selby_source_set,
)
from tests.test_real_world_sarsfield_002_package import _build as _build_sarsfield  # noqa: E402
from tests.test_real_world_selby_sheet_005_complete import _build as _build_selby  # noqa: E402


def _assert_no_project_success_state(result) -> None:
    """The project result never carries a COMPLETE/approval/fabrication-readiness claim."""
    for attribute in ("complete", "verified_complete", "approved", "fabrication_ready"):
        assert not hasattr(result, attribute), attribute
    assert "COMPLETE" not in result.status_counts
    assert "VERIFIED_COMPLETE" not in result.status_counts


def _status_counts(result) -> dict[str, int]:
    assert set(result.status_counts) == {
        COVERED, MISSING, UNVERIFIED, UNRESOLVED, OUT_OF_SCOPE}
    return result.status_counts


@pytest.fixture(scope="module")
def selby_package(tmp_path_factory):
    return _build_selby(tmp_path_factory.mktemp("m16-proof-selby"))


@pytest.fixture(scope="module")
def sarsfield_package(tmp_path_factory):
    return _build_sarsfield(
        tmp_path_factory.mktemp("m16-proof-sarsfield"),
        source_issue=SARSFIELD_002_REV_2_ISSUE,
    )


# ======================================================================================
# SELBY — Rev A evidence, Rev 2 conflict preserved, no PL041 substitution.
# ======================================================================================
def test_selby_project_coverage_keeps_rev_a_and_rev_2_separate(selby_package):
    """Sheet 005 Rev A is covered only within its scoped package; the unresolved source
    issue conflict prevents a project-level COVERED result. Rev 2 is never substituted."""
    result = evaluate_project_coverage(
        _selby_source_set(confirmed=False, conflict=True),
        _selby_inventory(),
        ProjectCoverageEvidence(
            packages=(ProjectPackageEvidence("selby-005", selby_package.package),)),
    )

    assert _status_counts(result) == {
        COVERED: 0,
        MISSING: 0,
        UNVERIFIED: 18,
        UNRESOLVED: 0,
        OUT_OF_SCOPE: 0,
    }
    assert result.inventory_state == PROJECT_INVENTORY_PARTIAL
    assert _assert_no_project_success_state(result) is None

    assert result.source_document_count == 1
    assert result.source_unconfirmed_documents == ("selby-fabs",)
    assert len(result.source_issue_conflicts) == 1
    conflict = result.source_issue_conflicts[0]
    assert conflict["drawing_number"] == "005"
    revisions = {issue["revision"] for issue in conflict["issues"]}
    assert revisions == {"A", "2"}

    by_id = {item.requirement_id: item for item in result.results}
    pl008 = by_id["selby.part.pl008"]
    assert pl008.status == UNVERIFIED
    assert pl008.source_document_sha256 == SOURCE_DOCUMENT_SHA256
    assert pl008.drawing_number == SOURCE_DRAWING_NUMBER
    assert pl008.revision == SOURCE_REVISION
    assert pl008.source_page == SOURCE_PAGE_NUMBER
    assert "source issue conflict" in pl008.detail
    assert "not CURRENT" in pl008.detail
    assert "selby.part.pl041" not in by_id
    assert all(item.status == UNVERIFIED for item in result.results)


# ======================================================================================
# SARSFIELD — B-B evidence exists; A-A, PL062 part, PL062 row and overall are missing.
# ======================================================================================
def test_sarsfield_project_coverage_preserves_missing_deliverables(sarsfield_package):
    result = evaluate_project_coverage(
        _sarsfield_source_set(confirmed=False),
        _sarsfield_inventory(),
        ProjectCoverageEvidence(
            packages=(
                ProjectPackageEvidence("sarsfield-002", sarsfield_package.package),)),
    )

    assert _status_counts(result) == {
        COVERED: 0,
        MISSING: 4,
        UNVERIFIED: 7,
        UNRESOLVED: 0,
        OUT_OF_SCOPE: 0,
    }
    assert result.inventory_state == PROJECT_INVENTORY_PARTIAL
    assert _assert_no_project_success_state(result) is None
    assert result.source_unconfirmed_documents == ("sarsfield-fabs",)
    assert result.source_issue_conflicts == ()

    by_id = {item.requirement_id: item for item in result.results}
    assert {item.requirement_id for item in result.results
            if item.status == MISSING} == {
        "sarsfield.connection.view-a-a",
        "sarsfield.part.pl062",
        "sarsfield.material-row.pl062",
        "sarsfield.view.overall-elevation",
    }
    assert "no primary connection drawing matches 'VIEW-AA'" in \
        by_id["sarsfield.connection.view-a-a"].detail
    assert "no single-part sheet exists for mark 'PL062'" in \
        by_id["sarsfield.part.pl062"].detail
    assert "no source material-list row exists for mark 'PL062'" in \
        by_id["sarsfield.material-row.pl062"].detail
    assert "no supplemental source-reference view matches 'OVERALL ELEVATION'" in \
        by_id["sarsfield.view.overall-elevation"].detail

    view_b_b = by_id["sarsfield.connection.view-b-b"]
    assert view_b_b.status == UNVERIFIED
    assert "scope source issue is UNVERIFIED" in view_b_b.detail
    assert "UNCONFIRMED, not CONFIRMED_APPLICABLE" in view_b_b.detail

    overall = by_id["sarsfield.view.overall-elevation"]
    assert overall.identity == "OVERALL ELEVATION"
    assert overall.kind != view_b_b.kind
    assert overall.source_document_sha256 == SARSFIELD_SHA256
    assert overall.drawing_number == "002"
    assert overall.revision == "2"
    assert overall.source_page == 2

    # The recorded engineering conflicts remain in the source inventory; the project
    # coverage result neither resolves nor covers them.
    unresolved_ids = {item.item_id for item in SARSFIELD_002_INVENTORY.unresolved_items}
    assert {
        "sarsfield.hole-diameter-20-vs-22",
        "sarsfield.plate-grade-300plus-vs-450",
        "sarsfield.overall-2306-vs-b-b-2296",
        "sarsfield.pl001-component-representation",
        "sarsfield.source-issue-applicability",
        "sarsfield.view-a-a-welded-path",
    } <= unresolved_ids
    assert all(item.status != COVERED for item in result.results)


# ======================================================================================
# A006 — pilot relationships only; PL032 and material rows unresolved.
# ======================================================================================
def test_a006_project_coverage_preserves_pl032_and_material_rows():
    result = evaluate_project_coverage(
        ProjectSourceSet(project_id="fixture:a006", documents=()),
        _a006_inventory(),
    )

    assert _status_counts(result) == {
        COVERED: 0,
        MISSING: 4,
        UNVERIFIED: 0,
        UNRESOLVED: 6,
        OUT_OF_SCOPE: 0,
    }
    assert result.inventory_state == PROJECT_INVENTORY_PARTIAL
    assert _assert_no_project_success_state(result) is None
    assert result.source_document_count == 0

    by_id = {item.requirement_id: item for item in result.results}
    missing_members = {item.requirement_id for item in result.results
                       if item.status == MISSING}
    assert missing_members == {
        "a006.assembly-member.054X",
        "a006.assembly-member.055X",
        "a006.assembly-member.CL006",
        "a006.assembly-member.PL052",
    }
    assert all("no explicit artifact evidence link was supplied" in
               by_id[requirement_id].detail for requirement_id in missing_members)

    pl032 = by_id["a006.assembly-member.PL032"]
    assert pl032.status == UNRESOLVED
    assert "CONFLICTING_ASSEMBLY" in pl032.detail
    assert "approved membership 'A006'" in pl032.detail
    assert pl032.unresolved_conflicts

    material_rows = [item for item in result.results
                     if item.kind == KIND_MATERIAL_LIST_ROW]
    assert len(material_rows) == 5
    assert all(item.status == UNRESOLVED for item in material_rows)
    assert all(item.kind == KIND_MATERIAL_LIST_ROW for item in material_rows)
    assert not any(item.kind == KIND_PART_SHEET for item in material_rows)
    assert not any(item.status == COVERED for item in result.results)


# ======================================================================================
# Controlled mechanism proof — COVERED only with explicit link and complete identity.
# The applicability decision is a TEST FIXTURE, not engineering approval.
# ======================================================================================
def test_controlled_explicit_link_can_cover_a_requirement(selby_package):
    requirement = _pl008_requirement()
    result = evaluate_project_coverage(
        _selby_source_set(confirmed=True, conflict=False),
        _positive_inventory(requirement),
        _positive_evidence(selby_package, _pl008_link(_pl008_item(selby_package))),
    )
    assert _status_counts(result) == {
        COVERED: 1,
        MISSING: 0,
        UNVERIFIED: 0,
        UNRESOLVED: 0,
        OUT_OF_SCOPE: 0,
    }
    covered = result.results[0]
    assert covered.status == COVERED
    assert covered.matched_piece_mark == "PL008"
    assert covered.matched_artifact_drawing_number == \
        _pl008_item(selby_package).drawing_number
    assert covered.source_document_sha256 == SOURCE_DOCUMENT_SHA256
    assert covered.drawing_number == "005"
    assert covered.revision == "A"
    assert covered.source_page == 5
    assert _assert_no_project_success_state(result) is None


# ======================================================================================
# Evidence gaps are explicit, not positive.
# ======================================================================================
def test_real_world_absence_of_applicability_decisions_is_visible(
        selby_package, sarsfield_package):
    selby = evaluate_project_coverage(
        _selby_source_set(confirmed=False, conflict=True),
        _selby_inventory(),
        ProjectCoverageEvidence(
            packages=(ProjectPackageEvidence("selby-005", selby_package.package),)),
    )
    sarsfield = evaluate_project_coverage(
        _sarsfield_source_set(confirmed=False),
        _sarsfield_inventory(),
        ProjectCoverageEvidence(
            packages=(
                ProjectPackageEvidence("sarsfield-002", sarsfield_package.package),)),
    )
    for result in (selby, sarsfield):
        assert result.source_unconfirmed_documents
        assert result.status_counts[COVERED] == 0
        assert result.status_counts[UNVERIFIED] > 0
        assert _assert_no_project_success_state(result) is None
