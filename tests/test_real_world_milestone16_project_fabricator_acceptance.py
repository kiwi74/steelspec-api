"""MILESTONE 16 (Stage 4) — PROJECT REVIEW-ELIGIBILITY GATE.

The gate consumes an already-computed `ProjectCoverageResult`. It never recomputes
coverage, creates links, selects revisions or claims fabrication readiness.
"""
from __future__ import annotations

import os

os.environ.setdefault("SUPABASE_URL", "https://m16-project-acceptance.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m16-project-acceptance-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.accuracy.sarsfield_002_inventory import SARSFIELD_002_REV_2_ISSUE  # noqa: E402
from app.cad_engine.package_coverage import (  # noqa: E402
    DISPOSITION_OUT_OF_SCOPE,
    DISPOSITION_UNRESOLVED,
)
from app.cad_engine.project_coverage import (  # noqa: E402
    ProjectCoverageEvidence,
    ProjectPackageEvidence,
    evaluate_project_coverage,
)
from app.cad_engine.project_deliverable_inventory import (  # noqa: E402
    KIND_PART_SHEET,
    ProjectDeliverableInventory,
    ProjectDeliverableRequirement,
)
from app.cad_engine.project_fabricator_acceptance import (  # noqa: E402
    BLOCKED_EMPTY_INVENTORY,
    BLOCKED_MISSING_DELIVERABLES,
    BLOCKED_PARTIAL_INVENTORY,
    BLOCKED_UNRESOLVED_REQUIREMENTS,
    BLOCKED_UNVERIFIED_EVIDENCE,
    DECISIONS,
    DECISION_PRECEDENCE,
    REVIEW_REQUIRED,
    PROJECT_ACCEPTANCE_SCOPE_STATEMENT,
    evaluate_project_fabricator_acceptance,
)
from app.cad_engine.project_source_set import ProjectSourceSet  # noqa: E402
from tests.test_real_world_milestone16_project_coverage import (  # noqa: E402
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
from tests.test_real_world_selby_sheet_005_complete import (  # noqa: E402
    _7as,
    _build as _build_selby,
)
from tests.test_real_world_sarsfield_002_package import _build as _build_sarsfield  # noqa: E402


@pytest.fixture(scope="module")
def selby_package(tmp_path_factory):
    return _build_selby(tmp_path_factory.mktemp("m16-acceptance-selby"))


@pytest.fixture(scope="module")
def sarsfield_package(tmp_path_factory):
    return _build_sarsfield(
        tmp_path_factory.mktemp("m16-acceptance-sarsfield"),
        source_issue=SARSFIELD_002_REV_2_ISSUE,
    )


def _selby_coverage(selby_package):
    return evaluate_project_coverage(
        _selby_source_set(confirmed=False, conflict=True),
        _selby_inventory(),
        ProjectCoverageEvidence(
            packages=(ProjectPackageEvidence("selby-005", selby_package.package),)),
    )


def _sarsfield_coverage(sarsfield_package):
    return evaluate_project_coverage(
        _sarsfield_source_set(confirmed=False),
        _sarsfield_inventory(),
        ProjectCoverageEvidence(
            packages=(
                ProjectPackageEvidence("sarsfield-002", sarsfield_package.package),)),
    )


def _a006_coverage():
    return evaluate_project_coverage(
        ProjectSourceSet(project_id="fixture:a006", documents=()),
        _a006_inventory(),
    )


def _positive_coverage(selby_package):
    return evaluate_project_coverage(
        _selby_source_set(confirmed=True, conflict=False),
        _positive_inventory(_pl008_requirement()),
        _positive_evidence(selby_package, _pl008_link(_pl008_item(selby_package))),
    )


def _single_requirement_coverage(*, disposition: str, reason: str | None = None):
    requirement = ProjectDeliverableRequirement(
        requirement_id="test.single",
        kind=KIND_PART_SHEET,
        identity="PL008",
        citation="test evidence",
        disposition=disposition,
        disposition_reason=reason,
    )
    inventory = ProjectDeliverableInventory(
        project_id="fixture:single",
        scopes=(),
        additional_requirements=(requirement,),
    )
    return evaluate_project_coverage(
        ProjectSourceSet(project_id="fixture:single", documents=()),
        inventory,
    )


def _assert_no_fabrication_claim(result):
    assert result.engineering_approved is False
    assert result.fabrication_ready is False
    assert not hasattr(result, "complete")
    assert not hasattr(result, "project_complete")
    assert "FABRICATION_READY" not in DECISIONS
    assert "ENGINEERING_APPROVED" not in DECISIONS
    assert "PROJECT_COMPLETE" not in DECISIONS
    assert "REVIEW_REQUIRED" in PROJECT_ACCEPTANCE_SCOPE_STATEMENT or \
        "REVIEW-ELIGIBILITY" in PROJECT_ACCEPTANCE_SCOPE_STATEMENT


# ======================================================================================
# 1. Missing deliverables block review eligibility.
# ======================================================================================
def test_missing_deliverables_block_review_eligibility(sarsfield_package):
    coverage = _sarsfield_coverage(sarsfield_package)
    result = evaluate_project_fabricator_acceptance(coverage)
    assert result.decision == BLOCKED_MISSING_DELIVERABLES
    assert result.review_eligible is False
    assert result.required_requirement_count == 11
    assert result.covered_required_count == 0
    assert result.missing_required_count == 4
    assert result.unverified_required_count == 7
    missing_ids = {blocker.requirement_id for blocker in result.blockers
                   if blocker.code == BLOCKED_MISSING_DELIVERABLES}
    assert missing_ids == {
        "sarsfield.connection.view-a-a",
        "sarsfield.part.pl062",
        "sarsfield.material-row.pl062",
        "sarsfield.view.overall-elevation",
    }
    assert BLOCKED_UNVERIFIED_EVIDENCE in result.blocker_codes
    _assert_no_fabrication_claim(result)


# ======================================================================================
# 2. Unresolved requirements block review eligibility.
# ======================================================================================
def test_unresolved_requirements_block_review_eligibility():
    coverage = _single_requirement_coverage(
        disposition=DISPOSITION_UNRESOLVED,
        reason="the source does not establish this deliverable",
    )
    result = evaluate_project_fabricator_acceptance(coverage)
    assert result.decision == BLOCKED_UNRESOLVED_REQUIREMENTS
    assert result.review_eligible is False
    assert result.unresolved_requirement_count == 1
    assert any(blocker.code == BLOCKED_UNRESOLVED_REQUIREMENTS
               and blocker.requirement_id == "test.single"
               for blocker in result.blockers)


# ======================================================================================
# 3. Unverified required coverage blocks review eligibility.
# ======================================================================================
def test_unverified_required_coverage_blocks_review_eligibility(selby_package):
    coverage = _selby_coverage(selby_package)
    result = evaluate_project_fabricator_acceptance(coverage)
    assert result.decision == BLOCKED_UNVERIFIED_EVIDENCE
    assert result.review_eligible is False
    assert result.required_requirement_count == 18
    assert result.covered_required_count == 0
    assert result.unverified_required_count == 18
    assert result.missing_required_count == 0
    assert any(blocker.requirement_id == "selby.part.pl008"
               and blocker.code == BLOCKED_UNVERIFIED_EVIDENCE
               for blocker in result.blockers)
    _assert_no_fabrication_claim(result)


# ======================================================================================
# 4. Source-issue conflicts and unconfirmed applicability remain blockers.
# ======================================================================================
def test_source_issue_conflict_and_unconfirmed_document_remain_blockers(selby_package):
    coverage = _selby_coverage(selby_package)
    result = evaluate_project_fabricator_acceptance(coverage)
    details = " ".join(blocker.detail for blocker in result.blockers)
    assert "source issue conflict" in details
    assert "not confirmed applicable" in details
    assert BLOCKED_UNVERIFIED_EVIDENCE in result.blocker_codes


# ======================================================================================
# 5. Empty and partial inventories cannot pass.
# ======================================================================================
def test_empty_inventory_is_blocked():
    empty = evaluate_project_coverage(
        ProjectSourceSet(project_id="fixture:empty", documents=()),
        ProjectDeliverableInventory(project_id="fixture:empty", scopes=()),
    )
    result = evaluate_project_fabricator_acceptance(empty)
    assert result.decision == BLOCKED_EMPTY_INVENTORY
    assert result.review_eligible is False
    assert result.required_requirement_count == 0
    assert BLOCKED_EMPTY_INVENTORY in result.blocker_codes
    assert BLOCKED_PARTIAL_INVENTORY in result.blocker_codes


def test_partial_inventory_is_blocked():
    coverage = _a006_coverage()
    result = evaluate_project_fabricator_acceptance(coverage)
    assert result.decision != REVIEW_REQUIRED
    assert result.review_eligible is False
    assert BLOCKED_PARTIAL_INVENTORY in result.blocker_codes


# ======================================================================================
# 6. OUT_OF_SCOPE is neither missing nor covered.
# ======================================================================================
def test_out_of_scope_is_not_missing_or_covered():
    coverage = _single_requirement_coverage(
        disposition=DISPOSITION_OUT_OF_SCOPE,
        reason="explicitly excluded from this package",
    )
    assert coverage.results[0].status == "OUT_OF_SCOPE"
    result = evaluate_project_fabricator_acceptance(coverage)
    assert result.required_requirement_count == 0
    assert result.out_of_scope_count == 1
    assert result.missing_required_count == 0
    assert result.covered_required_count == 0
    assert not any(blocker.code == BLOCKED_MISSING_DELIVERABLES
                   for blocker in result.blockers)
    assert result.decision == BLOCKED_PARTIAL_INVENTORY
    assert result.review_eligible is False


# ======================================================================================
# 7. All required covered with sufficient evidence -> REVIEW_REQUIRED only.
# ======================================================================================
def test_controlled_positive_fixture_can_be_review_eligible(selby_package):
    """The source applicability decision in this fixture is TEST-ONLY; it is not
    engineering approval, fabrication readiness or a real project decision."""
    coverage = _positive_coverage(selby_package)
    result = evaluate_project_fabricator_acceptance(coverage)
    assert result.decision == REVIEW_REQUIRED
    assert result.review_eligible is True
    assert result.required_requirement_count == 1
    assert result.covered_required_count == 1
    assert result.missing_required_count == 0
    assert result.unverified_required_count == 0
    assert result.blockers == ()
    _assert_no_fabrication_claim(result)


# ======================================================================================
# 8. Multiple blockers are all preserved and deterministically ordered.
# ======================================================================================
def test_multiple_blockers_are_preserved_and_ordered():
    coverage = _a006_coverage()
    result = evaluate_project_fabricator_acceptance(coverage)
    assert result.decision == BLOCKED_MISSING_DELIVERABLES
    codes = set(result.blocker_codes)
    assert {BLOCKED_MISSING_DELIVERABLES, BLOCKED_UNRESOLVED_REQUIREMENTS,
            BLOCKED_PARTIAL_INVENTORY, BLOCKED_UNVERIFIED_EVIDENCE} <= codes
    keys = [(blocker.code, blocker.requirement_id or "", blocker.detail)
            for blocker in result.blockers]
    assert keys == sorted(keys)
    assert result.missing_required_count == 4
    assert result.unresolved_requirement_count == 6
    assert result.covered_required_count == 0
    _assert_no_fabrication_claim(result)


# ======================================================================================
# 9. Serialization is stable for the same coverage result.
# ======================================================================================
def test_output_serialization_is_stable():
    coverage = _a006_coverage()
    first = evaluate_project_fabricator_acceptance(coverage)
    second = evaluate_project_fabricator_acceptance(coverage)
    assert first == second
    assert first.as_dict() == second.as_dict()
    assert tuple(DECISION_PRECEDENCE) == (
        BLOCKED_EMPTY_INVENTORY,
        BLOCKED_MISSING_DELIVERABLES,
        BLOCKED_UNRESOLVED_REQUIREMENTS,
        BLOCKED_UNVERIFIED_EVIDENCE,
        BLOCKED_PARTIAL_INVENTORY,
        REVIEW_REQUIRED,
    )


# ======================================================================================
# 10. Real-world outcomes.
# ======================================================================================
def test_real_world_outcomes(selby_package, sarsfield_package):
    selby = evaluate_project_fabricator_acceptance(_selby_coverage(selby_package))
    sarsfield = evaluate_project_fabricator_acceptance(
        _sarsfield_coverage(sarsfield_package))
    a006 = evaluate_project_fabricator_acceptance(_a006_coverage())

    assert selby.decision == BLOCKED_UNVERIFIED_EVIDENCE
    assert sarsfield.decision == BLOCKED_MISSING_DELIVERABLES
    assert a006.decision == BLOCKED_MISSING_DELIVERABLES
    for result in (selby, sarsfield, a006):
        assert result.review_eligible is False
        _assert_no_fabrication_claim(result)
    assert any(blocker.requirement_id == "a006.assembly-member.PL032"
               and blocker.code == BLOCKED_UNRESOLVED_REQUIREMENTS
               for blocker in a006.blockers)
    assert any(blocker.requirement_id == "a006.material-row.054X"
               and blocker.code == BLOCKED_UNRESOLVED_REQUIREMENTS
               for blocker in a006.blockers)


# ======================================================================================
# 11. Existing single-package acceptance is unchanged.
# ======================================================================================
def test_existing_single_package_acceptance_is_unchanged(selby_package):
    assert _7as(selby_package).status == "ACCEPTED"
