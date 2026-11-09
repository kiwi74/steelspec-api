"""MILESTONE 14A — SOURCE-DERIVED DELIVERABLE INVENTORY AND COVERAGE.

These tests pin the first bounded whole-package question:

    does this generated package contain the exact deliverables an EXPLICIT,
    source-grounded inventory names?

They also pin the boundaries:

    coverage  ≠  engineering approval  ≠  fabrication readiness
    supplemental source-reference views  ≠  fabrication artifacts
    a source-superseded inventory  ≠  a complete package claim

The two inventories are deliberately small and explicit: Selby sheet 005 Rev A and
Sarsfield FABS drawing 002 Rev 2. No project-wide discovery is performed here.
"""
from __future__ import annotations

import dataclasses
import os

os.environ.setdefault("SUPABASE_URL", "https://m14a-coverage.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m14a-coverage-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.accuracy.sarsfield_002_inventory import (  # noqa: E402
    SARSFIELD_002_INVENTORY,
    SARSFIELD_002_REV_2_ISSUE,
)
from app.accuracy.selby_sheet_005_inventory import SELBY_SHEET_005_INVENTORY  # noqa: E402
from app.accuracy.selby_sheet_005_package import (  # noqa: E402
    evaluate_package_completeness,
)
from app.cad_engine import fabricator_acceptance as fa  # noqa: E402
from app.cad_engine.package_coverage import (  # noqa: E402
    COVERED,
    DISPOSITION_OUT_OF_SCOPE,
    DISPOSITION_UNRESOLVED,
    DUPLICATE,
    INVENTORY_COMPLETE,
    INVENTORY_INCOMPLETE,
    MISSING,
    NOT_APPLICABLE,
    REQUIREMENT_MATERIAL_LIST_ROW,
    UNVERIFIED,
    evaluate_package_coverage,
)
from tests.test_real_world_multi_member_connection import _fabricator_answers  # noqa: E402
from tests.test_real_world_sarsfield_002_package import (  # noqa: E402
    _build as _build_sarsfield,
)
from tests.test_real_world_selby_sheet_005_complete import (  # noqa: E402
    _build as _build_selby,
)


@pytest.fixture(scope="module")
def selby(tmp_path_factory):
    return _build_selby(tmp_path_factory.mktemp("m14a-selby"))


@pytest.fixture(scope="module")
def sarsfield(tmp_path_factory):
    return _build_sarsfield(
        tmp_path_factory.mktemp("m14a-sarsfield"),
        source_issue=SARSFIELD_002_REV_2_ISSUE,
    )


def _coverage(package, inventory):
    return evaluate_package_coverage(package, inventory)


def _statuses(coverage):
    return {item.requirement.requirement_id: item.status for item in coverage.results}


# ======================================================================================
# 1. The declared Selby Rev A inventory is covered by the existing artifacts.
# ======================================================================================
def test_selby_rev_a_inventory_is_covered_by_the_existing_artifacts(selby):
    coverage = _coverage(selby.package, SELBY_SHEET_005_INVENTORY)
    assert coverage.evaluated is True
    assert coverage.inventory_state == INVENTORY_COMPLETE
    # Two registered issues, no explicit supersession: a conflict, never SUPERSEDED.
    assert coverage.source_issue_status == UNVERIFIED
    assert coverage.source_identity_status == UNVERIFIED
    assert coverage.source_applicability_status == UNVERIFIED

    statuses = _statuses(coverage)
    for requirement_id, status in statuses.items():
        assert status == COVERED, (requirement_id, status, coverage.by_requirement(
            requirement_id).detail)

    assert len(coverage.fabrication_artifact_results) == 8
    assert coverage.supplemental_views_evaluated is True
    assert coverage.supplemental_views_covered is True
    assert len(coverage.supplemental_results) == 2
    assert all(item.status == COVERED for item in coverage.supplemental_results)
    # The pinned source is superseded, so the package result is UNVERIFIED even though
    # every Rev A artifact is present.
    assert coverage.status == UNVERIFIED
    assert coverage.fully_covered is False
    assert any("conflict" in problem.lower()
               for problem in coverage.exact_problems())


# ======================================================================================
# 2. Removing a required deliverable produces MISSING.
# ======================================================================================
def test_a_missing_required_selby_deliverable_is_missing(selby):
    items = tuple(
        item for item in selby.package.items
        if not (item.artifact_kind is None
                and "VIEW-AA" in f"{item.connection_id} {item.source_filename}".upper())
    )
    broken = dataclasses.replace(selby.package, items=items)
    coverage = _coverage(broken, SELBY_SHEET_005_INVENTORY)
    result = coverage.by_requirement("selby.connection.view-a-a")
    assert result is not None
    assert result.status == MISSING
    assert "VIEW-AA" in result.detail
    assert coverage.status == MISSING
    assert coverage.fully_covered is False


# ======================================================================================
# 3. Duplicate drawing identities produce DUPLICATE.
# ======================================================================================
def test_duplicate_drawing_identities_are_duplicate(selby):
    items = list(selby.package.items)
    items[1] = dataclasses.replace(items[1], drawing_number=items[0].drawing_number)
    broken = dataclasses.replace(selby.package, items=tuple(items))
    coverage = _coverage(broken, SELBY_SHEET_005_INVENTORY)
    assert coverage.package_identity_problems
    assert any("duplicate item drawing number" in problem
               for problem in coverage.package_identity_problems)
    assert coverage.status == DUPLICATE
    assert coverage.fully_covered is False


# ======================================================================================
# 4. An absent or incomplete inventory is never COVERED.
# ======================================================================================
def test_an_absent_inventory_is_unverified_not_covered(selby):
    coverage = _coverage(selby.package, None)
    assert coverage.evaluated is False
    assert coverage.status == UNVERIFIED
    assert coverage.fully_covered is False
    assert coverage.results == ()
    assert any("not evaluated" in problem.lower()
               for problem in coverage.exact_problems())


def test_out_of_scope_and_unresolved_requirements_are_explicit(selby):
    base = next(requirement for requirement in SELBY_SHEET_005_INVENTORY.requirements
                if requirement.kind == "PART_SHEET")
    out_of_scope = dataclasses.replace(
        base,
        requirement_id="selby.part.out-of-scope",
        identity="PL999",
        package_match="PL999",
        disposition=DISPOSITION_OUT_OF_SCOPE,
        disposition_reason="test: explicitly out of scope",
    )
    unresolved = dataclasses.replace(
        base,
        requirement_id="selby.part.unresolved",
        identity="PL998",
        package_match="PL998",
        disposition=DISPOSITION_UNRESOLVED,
        disposition_reason="test: requirement status is uncertain",
    )
    inventory = dataclasses.replace(
        SELBY_SHEET_005_INVENTORY,
        requirements=(
            *SELBY_SHEET_005_INVENTORY.requirements, out_of_scope, unresolved),
    )
    coverage = _coverage(selby.package, inventory)
    assert coverage.by_requirement(
        "selby.part.out-of-scope").status == NOT_APPLICABLE
    assert coverage.by_requirement(
        "selby.part.unresolved").status == UNVERIFIED
    assert coverage.status == UNVERIFIED
    assert any("UNRESOLVED REQUIREMENT" in problem
               for problem in coverage.exact_problems())


def test_an_incomplete_or_empty_inventory_is_unverified_not_covered(selby):
    incomplete = dataclasses.replace(
        SELBY_SHEET_005_INVENTORY,
        state=INVENTORY_INCOMPLETE,
        limitations=("test: deliberately incomplete inventory",),
    )
    coverage = _coverage(selby.package, incomplete)
    assert coverage.status == UNVERIFIED
    assert coverage.fully_covered is False

    empty = dataclasses.replace(
        incomplete, requirements=(),
    )
    empty_coverage = _coverage(selby.package, empty)
    assert empty_coverage.status == UNVERIFIED
    assert empty_coverage.fully_covered is False
    assert empty_coverage.required_results == ()


# ======================================================================================
# 5. Sarsfield names VIEW A-A, PL062 and the overall elevation as missing.
# ======================================================================================
def test_sarsfield_inventory_names_the_missing_deliverables(sarsfield):
    coverage = _coverage(sarsfield.package, SARSFIELD_002_INVENTORY)
    assert coverage.status == MISSING
    assert coverage.fully_covered is False

    for requirement_id in (
        "sarsfield.connection.view-a-a",
        "sarsfield.part.pl062",
        "sarsfield.material-row.pl062",
        "sarsfield.view.overall-elevation",
    ):
        result = coverage.by_requirement(requirement_id)
        assert result is not None, requirement_id
        assert result.status == MISSING, (requirement_id, result.status, result.detail)

    for requirement_id in (
        "sarsfield.connection.view-b-b",
        "sarsfield.part.002",
        "sarsfield.part.pl001",
        "sarsfield.material-row.002",
        "sarsfield.material-row.pl001",
    ):
        result = coverage.by_requirement(requirement_id)
        assert result is not None, requirement_id
        assert result.status == COVERED, (requirement_id, result.status, result.detail)


# ======================================================================================
# 6. A Sarsfield PACKAGE_COMPLETE PASS is refused when required deliverables are missing.
# ======================================================================================
def test_sarsfield_package_complete_pass_is_refused_with_an_inventory(sarsfield):
    answers = _fabricator_answers(sarsfield.package)
    result = fa.evaluate_fabricator_acceptance(
        sarsfield.package, acceptance_answers=answers,
        requirement_inventory=SARSFIELD_002_INVENTORY)
    assert result.status == fa.ACCEPTANCE_STATUS_REFUSED
    joined = " ".join(result.refusal_reasons)
    assert "PACKAGE_COMPLETE" in joined
    assert "VIEW A-A" in joined
    assert "PL062" in joined
    assert "OVERALL ELEVATION" in joined
    assert result.package_coverage is not None
    assert result.package_coverage.status == MISSING
    assert result.source_derived_completeness_evaluated is True


def test_selby_package_complete_pass_is_refused_for_an_unresolved_source_conflict(selby):
    answers = _fabricator_answers(selby.package)
    result = fa.evaluate_fabricator_acceptance(
        selby.package, acceptance_answers=answers,
        requirement_inventory=SELBY_SHEET_005_INVENTORY)
    assert result.status == fa.ACCEPTANCE_STATUS_REFUSED
    joined = " ".join(result.refusal_reasons).lower()
    assert "conflict" in joined
    assert result.package_coverage is not None
    assert result.package_coverage.source_issue_status == UNVERIFIED
    assert result.package_coverage.source_identity_status == UNVERIFIED
    assert result.source_derived_completeness_evaluated is True


# ======================================================================================
# 7. Every source material-list row maps to a part sheet or explicit disposition.
# ======================================================================================
@pytest.mark.parametrize("inventory", [SELBY_SHEET_005_INVENTORY, SARSFIELD_002_INVENTORY])
def test_every_source_material_list_row_has_a_part_sheet_requirement(inventory):
    part_requirements = {
        requirement.identity: requirement for requirement in inventory.requirements
        if requirement.kind == "PART_SHEET"
    }
    material_rows = [
        requirement for requirement in inventory.requirements
        if requirement.kind == REQUIREMENT_MATERIAL_LIST_ROW
    ]
    assert material_rows
    for row in material_rows:
        part = part_requirements.get(row.identity)
        assert part is not None, row.identity
        assert part.disposition == row.disposition, row.identity
        assert part.citation == row.citation, row.identity


def test_material_row_coverage_follows_its_part_sheet(sarsfield):
    coverage = _coverage(sarsfield.package, SARSFIELD_002_INVENTORY)
    part_sheets = {
        requirement.identity: requirement.requirement_id
        for requirement in SARSFIELD_002_INVENTORY.requirements
        if requirement.kind == "PART_SHEET"
    }
    for row in SARSFIELD_002_INVENTORY.material_rows:
        row_result = coverage.by_requirement(row.requirement_id)
        part_result = coverage.by_requirement(part_sheets[row.identity])
        assert (row_result.status == COVERED) == (part_result.status == COVERED)


# ======================================================================================
# 8. Revision conflicts are reported without automatic substitution.
# ======================================================================================
def test_revision_conflicts_are_reported_without_substitution(selby, sarsfield):
    selby_coverage = _coverage(selby.package, SELBY_SHEET_005_INVENTORY)
    assert selby_coverage.source_issue_status == UNVERIFIED
    assert "PL041" in selby_coverage.source_issue_note
    assert "PL008" in selby_coverage.source_issue_note
    assert "No explicit supersession" in selby_coverage.source_issue_note
    piece_marks = {item.piece_mark for item in selby.package.items if item.piece_mark}
    assert "PL008" in piece_marks
    assert "PL041" not in piece_marks

    sarsfield_coverage = _coverage(sarsfield.package, SARSFIELD_002_INVENTORY)
    revision = sarsfield_coverage.by_requirement("sarsfield.source-revision")
    assert revision is not None
    assert revision.status == COVERED
    primary = next(item for item in sarsfield.package.items
                   if item.artifact_kind is None)
    assert dict(primary.observed).get("revision") == "2"
    assert dict(primary.observed).get("source_document_sha256") == \
        "cd301684f04c6f4b67d90c0571006e9759d4393f6eda65ec131bf3953b5beb7a"


# ======================================================================================
# 9. Known engineering conflicts remain unresolved and block a complete claim.
# ======================================================================================
def test_known_engineering_conflicts_prevent_a_false_completeness_claim(sarsfield):
    coverage = _coverage(sarsfield.package, SARSFIELD_002_INVENTORY)
    assert coverage.blocking_unresolved
    assert coverage.fully_covered is False
    assert coverage.status != COVERED
    joined = " ".join(item.summary for item in coverage.blocking_unresolved)
    for needle in ("20", "22", "300+", "450", "2306", "2296"):
        assert needle in joined, needle
    assert "Rev 2" in coverage.source_issue_note
    ids = {item.item_id for item in coverage.blocking_unresolved}
    assert "sarsfield.hole-diameter-20-vs-22" in ids
    assert "sarsfield.plate-grade-300plus-vs-450" in ids
    assert "sarsfield.overall-2306-vs-b-b-2296" in ids
    assert "sarsfield.source-issue-applicability" in ids


# ======================================================================================
# 10. Supplemental views cannot make a package complete.
# ======================================================================================
def test_supplemental_views_are_not_counted_as_fabrication_artifacts(selby):
    views_only = dataclasses.replace(selby.package, items=())
    coverage = _coverage(views_only, SELBY_SHEET_005_INVENTORY)
    assert coverage.supplemental_views_evaluated is True
    assert coverage.supplemental_views_covered is True
    assert all(item.status == MISSING for item in coverage.fabrication_artifact_results)
    assert coverage.status == MISSING
    assert coverage.fully_covered is False
    # The two source-reference views are covered, but they are not in the fabrication set.
    assert len(coverage.supplemental_results) == 2
    assert all(item.status == COVERED for item in coverage.supplemental_results)


# ======================================================================================
# 11. The evaluator is deterministic and does not mutate its inputs.
# ======================================================================================
def test_evaluator_is_deterministic_and_does_not_mutate(selby):
    package = selby.package
    before = (package.items, package.views, package.manifest, package.issues)
    first = _coverage(package, SELBY_SHEET_005_INVENTORY)
    second = _coverage(package, SELBY_SHEET_005_INVENTORY)
    after = (package.items, package.views, package.manifest, package.issues)
    assert first == second
    assert before == after
    assert first.as_dict() == second.as_dict()


# ======================================================================================
# 12. Existing behaviour without an inventory is unchanged.
# ======================================================================================
def test_legacy_acceptance_is_unchanged_without_an_inventory(selby, sarsfield):
    selby_legacy = fa.evaluate_fabricator_acceptance(
        selby.package, acceptance_answers=_fabricator_answers(selby.package))
    assert selby_legacy.status == fa.ACCEPTANCE_STATUS_ACCEPTED
    assert selby_legacy.package_coverage is None
    assert selby_legacy.source_derived_completeness_evaluated is False
    assert selby_legacy.package_item_results[0].evidence_status == fa.EVIDENCE_PRESENT
    assert "complete" in selby_legacy.reason

    sarsfield_legacy = fa.evaluate_fabricator_acceptance(
        sarsfield.package, acceptance_answers=_fabricator_answers(sarsfield.package))
    assert sarsfield_legacy.status == fa.ACCEPTANCE_STATUS_ACCEPTED
    assert sarsfield_legacy.package_coverage is None
    assert sarsfield_legacy.source_derived_completeness_evaluated is False

    # The existing Selby completeness verdict is untouched.
    assert evaluate_package_completeness(selby.package).verdict == "COMPLETE"


def test_report_states_whether_source_derived_completeness_was_evaluated(selby):
    legacy = fa.evaluate_fabricator_acceptance(
        selby.package, acceptance_answers=_fabricator_answers(selby.package))
    legacy_report = fa.fabricator_acceptance_report(legacy)
    assert "Source-derived package completeness: NOT EVALUATED" in legacy_report

    with_inventory = fa.evaluate_fabricator_acceptance(
        selby.package, acceptance_answers=_fabricator_answers(selby.package),
        requirement_inventory=SELBY_SHEET_005_INVENTORY)
    inventory_report = fa.fabricator_acceptance_report(with_inventory)
    assert "Source-derived coverage: UNVERIFIED" in inventory_report
    assert "conflict" in inventory_report.lower()
    assert "Supplemental source-reference views: evaluated separately" in inventory_report


def test_not_applicable_package_complete_is_refused_with_an_inventory(selby):
    answers = _fabricator_answers(selby.package)
    package_answers = (
        fa.FabricatorChecklistAnswer(
            fa.CHECKLIST_ITEM_PACKAGE_COMPLETE, fa.ANSWER_NOT_APPLICABLE),
    )
    overridden = dataclasses.replace(
        answers, package_answers=package_answers)
    result = fa.evaluate_fabricator_acceptance(
        selby.package, acceptance_answers=overridden,
        requirement_inventory=SELBY_SHEET_005_INVENTORY)
    assert result.status == fa.ACCEPTANCE_STATUS_REFUSED
    assert "always applicable" in " ".join(result.refusal_reasons).lower()
