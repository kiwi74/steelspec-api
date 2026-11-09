"""M58 — SOURCE-ISSUE DECISIONS AT PROJECT-LEVEL COVERAGE.

WHAT THIS PROVES
================
`evaluate_project_coverage` consumes the SAME exact-scope resolver as package coverage:

  * a valid GOVERNING_ISSUE / SUPERSEDES decision clears only the source-issue condition;
  * package and project coverage agree on the issue-resolution rule;
  * no decision leaves the previous behaviour byte-for-byte unchanged;
  * UNRESOLVED, stale, contradictory, mismatched-hash, out-of-scope and other-project
    decisions remain UNVERIFIED;
  * independent limitations, unresolved items and missing package requirements still block;
  * a real source-issue decision is REFUSED at the write route because project ownership is
    not qualified engineering/document-control authority.

All decisions here are IN-MEMORY SYNTHETIC values. Nothing is written to a database, no
migration is applied, and no real Selby decision is recorded. The Selby identities are used
only because the existing test package contains the exact Rev A artifacts.
"""
from __future__ import annotations

import dataclasses

import pytest

from app.accuracy.selby_sheet_005 import (
    SOURCE_DOCUMENT_SHA256,
    SOURCE_DRAWING_NUMBER,
    SOURCE_PAGE_NUMBER,
    SOURCE_REVISION,
)
from app.accuracy.selby_sheet_005_inventory import (
    SELBY_SHEET_005_INVENTORY,
    SELBY_SHEET_005_ISSUES,
    SELBY_SHEET_005_REV_2_ISSUE,
    SELBY_SHEET_005_REV_A_ISSUE,
    SELBY_SHEET_005_SOURCE_ISSUE_NOTE,
)
from app.cad_engine.package_coverage import (
    COVERED as PACKAGE_COVERED,
    INVENTORY_COMPLETE,
    REQUIREMENT_PART_SHEET,
    SOURCE_ISSUE_UNVERIFIED,
    PackageInventory,
    SourceDeliverableRequirement,
    UnresolvedItem,
    UNVERIFIED as PACKAGE_UNVERIFIED,
    evaluate_package_coverage,
)
from app.cad_engine.project_coverage import (
    COVERED,
    MISSING,
    UNVERIFIED,
    ProjectCoverageEvidence,
    ProjectPackageEvidence,
    evaluate_project_coverage,
)
from app.cad_engine.project_deliverable_inventory import (
    ProjectDeliverableInventory,
    ScopedDeliverableInventory,
)
from app.cad_engine.source_issue import (
    ISSUE_FOR_APPROVAL,
    SOURCE_ISSUE_CURRENT,
    SourceIssueIdentity,
    SourceIssueRef,
)
from app.cad_engine.source_issue_decisions import (
    AUTHORITY_BASIS_PROJECT_OWNER,
    DECISION_GOVERNING_ISSUE,
    DECISION_SUPERSEDES,
    DECISION_UNRESOLVED,
    SOURCE_ISSUE_AUTHORITY_ESTABLISHED,
    SOURCE_ISSUE_AUTHORITY_GAP,
    SOURCE_ISSUE_DECISION_INVALID,
    SOURCE_ISSUE_DECISION_REFUSED_AUTHORITY,
    SourceIssueDecision,
    SourceIssueDecisionRefused,
)
from app.drawing_generator.selby_005_assembly_views import PROJECT_ID
from app.production_source_issue_decisions import (
    SOURCE_ISSUE_DECISION_REFUSED_AUTHORITY as ROUTE_REFUSED_AUTHORITY,
)
from app.production_source_issue_decisions import (
    record_source_issue_decision as record_route_decision,
)
from tests.test_real_world_milestone16_project_coverage import _selby_source_set
from tests.test_real_world_selby_sheet_005_complete import _build as _build_selby

SCOPE_ID = "m58-scope"
REVIEW_REVISION = 2
OTHER_PROJECT = "M58-OTHER-PROJECT"


# ======================================================================================
# Synthetic isolated data. The source identities are the exact Selby Rev A/Rev 2 issues;
# the inventory and every decision are this test's own.
# ======================================================================================
def _source_set():
    return dataclasses.replace(
        _selby_source_set(confirmed=True, conflict=True), project_id=PROJECT_ID)


def _part_requirement(requirement_id: str = "m58.part.pl008",
                      identity: str = "PL008") -> SourceDeliverableRequirement:
    return SourceDeliverableRequirement(
        requirement_id=requirement_id,
        kind=REQUIREMENT_PART_SHEET,
        identity=identity,
        source_document_sha256=SOURCE_DOCUMENT_SHA256,
        source_page=SOURCE_PAGE_NUMBER,
        drawing_number=SOURCE_DRAWING_NUMBER,
        revision=SOURCE_REVISION,
        citation="SYNTHETIC M58 citation pinned to the exact Selby sheet 005 Rev A identity",
    )


def _inventory(
    *,
    extra_limitation: str | None = None,
    unresolved_items: tuple[UnresolvedItem, ...] = (),
    extra_requirements: tuple[SourceDeliverableRequirement, ...] = (),
) -> PackageInventory:
    limitations = (SELBY_SHEET_005_SOURCE_ISSUE_NOTE,)
    if extra_limitation is not None:
        limitations += (extra_limitation,)
    return PackageInventory(
        inventory_id="m58-synthetic-selby-005",
        project_id=PROJECT_ID,
        source_document_sha256=SOURCE_DOCUMENT_SHA256,
        drawing_number=SOURCE_DRAWING_NUMBER,
        revision=SOURCE_REVISION,
        source_citation="SYNTHETIC M58 inventory: exact Selby sheet 005 Rev A identity",
        requirements=(_part_requirement(), *extra_requirements),
        state=INVENTORY_COMPLETE,
        source_issue_status=SOURCE_ISSUE_UNVERIFIED,
        source_issue_note=SELBY_SHEET_005_SOURCE_ISSUE_NOTE,
        source_issue=SELBY_SHEET_005_REV_A_ISSUE,
        source_issues=SELBY_SHEET_005_ISSUES,
        unresolved_items=unresolved_items,
        limitations=limitations,
    )


def _project_inventory(
    scope_inventory: PackageInventory | None = None,
    *,
    scope_id: str = SCOPE_ID,
) -> ProjectDeliverableInventory:
    scope = ScopedDeliverableInventory(
        scope_id=scope_id,
        inventory=_inventory() if scope_inventory is None else scope_inventory,
        source_document_id="selby-fabs",
    )
    return ProjectDeliverableInventory(project_id=PROJECT_ID, scopes=(scope,))


def _evidence(selby_package, *, scope_id: str = SCOPE_ID) -> ProjectCoverageEvidence:
    return ProjectCoverageEvidence(
        packages=(ProjectPackageEvidence(scope_id, selby_package.package),))


def _ref(issue: SourceIssueIdentity) -> SourceIssueRef:
    return SourceIssueRef(
        document_sha256=issue.document_sha256,
        drawing_number=issue.drawing_number,
        revision=issue.revision,
    )


def _decision(
    kind: str = DECISION_GOVERNING_ISSUE,
    *,
    governing: SourceIssueIdentity | None = SELBY_SHEET_005_REV_A_ISSUE,
    superseded: SourceIssueIdentity | None = None,
    identities: tuple[SourceIssueIdentity, ...] = SELBY_SHEET_005_ISSUES,
    revision: int = REVIEW_REVISION,
    project: str | None = PROJECT_ID,
    drawing: str = SOURCE_DRAWING_NUMBER,
    decision_id: str = "m58-synthetic-decision",
) -> SourceIssueDecision:
    return SourceIssueDecision(
        project_id=project,
        drawing_number=drawing,
        decision_kind=kind,
        issue_identities=tuple(_ref(issue) for issue in identities),
        rationale="SYNTHETIC M58 test rationale; not a recorded decision",
        evidence="SYNTHETIC M58 test evidence; not a recorded decision",
        review_revision=revision,
        reviewer="synthetic-m58-reviewer",
        governing_issue=None if governing is None else _ref(governing),
        superseded_issue=None if superseded is None else _ref(superseded),
        authority_basis=AUTHORITY_BASIS_PROJECT_OWNER,
        decision_id=decision_id,
    )


@pytest.fixture(scope="module")
def selby_package(tmp_path_factory):
    return _build_selby(tmp_path_factory.mktemp("m58-selby"))


# ======================================================================================
# 1. A valid decision affects project-level coverage.
# ======================================================================================
def test_a_valid_governing_decision_affects_project_coverage(selby_package):
    source_set = _source_set()
    inventory = _project_inventory()
    evidence = _evidence(selby_package)

    baseline = evaluate_project_coverage(source_set, inventory, evidence)
    assert baseline.results[0].status == UNVERIFIED
    assert "scope source issue is UNVERIFIED" in baseline.results[0].detail
    assert baseline.source_issue_decision_applied_scopes == ()

    resolved = evaluate_project_coverage(
        source_set, inventory, evidence,
        source_issue_decisions=(_decision(),),
        source_set_revision=REVIEW_REVISION,
    )
    assert resolved.results[0].status == COVERED
    assert resolved.source_issue_decision_applied_scopes == (SCOPE_ID,)
    assert resolved.scope_summaries[0].source_issue_status == SOURCE_ISSUE_CURRENT
    assert resolved.scope_summaries[0].source_issue_decision_applied is True
    assert resolved.inventory_state  # the structural state is still reported, never COMPLETE


def test_an_explicit_supersession_affects_project_coverage(selby_package):
    decision = _decision(
        DECISION_SUPERSEDES,
        governing=SELBY_SHEET_005_REV_2_ISSUE,
        superseded=SELBY_SHEET_005_REV_A_ISSUE,
    )
    result = evaluate_project_coverage(
        _source_set(), _project_inventory(), _evidence(selby_package),
        source_issue_decisions=(decision,), source_set_revision=REVIEW_REVISION)
    assert result.results[0].status == COVERED
    assert result.scope_summaries[0].source_issue_status == SOURCE_ISSUE_CURRENT


# ======================================================================================
# 2. Package and project coverage use equivalent issue-resolution rules.
# ======================================================================================
def test_package_and_project_coverage_use_the_same_issue_rules(selby_package):
    inventory = _inventory()
    decision = _decision()

    package_result = evaluate_package_coverage(
        selby_package.package, inventory,
        source_issue_decisions=(decision,), source_set_revision=REVIEW_REVISION)
    project_result = evaluate_project_coverage(
        _source_set(), _project_inventory(inventory), _evidence(selby_package),
        source_issue_decisions=(decision,), source_set_revision=REVIEW_REVISION)

    assert package_result.source_issue_status == SOURCE_ISSUE_CURRENT
    assert package_result.source_issue_decision_applied is True
    assert package_result.status == PACKAGE_COVERED
    assert project_result.scope_summaries[0].source_issue_status == \
        package_result.source_issue_status
    assert project_result.scope_summaries[0].source_issue_decision_applied is True
    assert project_result.results[0].status == COVERED


# ======================================================================================
# 3. No recorded decision -> previous behaviour, unchanged.
# ======================================================================================
def test_no_recorded_decision_leaves_behaviour_unchanged(selby_package):
    source_set = _source_set()
    inventory = _project_inventory()
    evidence = _evidence(selby_package)

    implicit = evaluate_project_coverage(source_set, inventory, evidence)
    explicit = evaluate_project_coverage(
        source_set, inventory, evidence,
        source_issue_decisions=(), source_set_revision=None)

    assert implicit.as_dict() == explicit.as_dict()
    assert implicit.results[0].status == UNVERIFIED
    assert implicit.scope_summaries[0].source_issue_decision_applied is False
    assert implicit.source_issue_decision_applied_scopes == ()


# ======================================================================================
# 4. UNRESOLVED, stale, contradictory, mismatched, out-of-scope, other-project.
# ======================================================================================
def _changed_issue() -> SourceIssueIdentity:
    return SourceIssueIdentity(
        document_sha256="c" * 64,
        drawing_number=SOURCE_DRAWING_NUMBER,
        revision=SOURCE_REVISION,
        issue_status=ISSUE_FOR_APPROVAL,
        project_id=PROJECT_ID,
        citation="SYNTHETIC changed source bytes",
    )


def _unrelated_issue() -> SourceIssueIdentity:
    return SourceIssueIdentity(
        document_sha256="d" * 64,
        drawing_number=SOURCE_DRAWING_NUMBER,
        revision="3",
        issue_status=ISSUE_FOR_APPROVAL,
        project_id=PROJECT_ID,
        citation="SYNTHETIC unrelated later issue",
    )


def _other_drawing_issue() -> SourceIssueIdentity:
    return SourceIssueIdentity(
        document_sha256="e" * 64,
        drawing_number="006",
        revision=SOURCE_REVISION,
        issue_status=ISSUE_FOR_APPROVAL,
        project_id=PROJECT_ID,
        citation="SYNTHETIC other-drawing issue",
    )


FAIL_CLOSED_CASES = (
    (
        "unresolved",
        (_decision(DECISION_UNRESOLVED, governing=None),),
        "UNRESOLVED",
    ),
    (
        "stale-revision",
        (_decision(revision=1),),
        "stale",
    ),
    (
        "contradictory",
        (
            _decision(decision_id="m58-decision-a"),
            _decision(governing=SELBY_SHEET_005_REV_2_ISSUE,
                      decision_id="m58-decision-b"),
        ),
        "contradictory",
    ),
    (
        "mismatched-hash",
        (_decision(governing=_changed_issue(),
                   identities=(_changed_issue(), SELBY_SHEET_005_REV_2_ISSUE)),),
        "exactly match",
    ),
    (
        "out-of-scope-identity",
        (_decision(identities=(
            SELBY_SHEET_005_REV_A_ISSUE,
            SELBY_SHEET_005_REV_2_ISSUE,
            _unrelated_issue())),),
        "exactly match",
    ),
    (
        "other-project",
        (_decision(project=OTHER_PROJECT),),
        "another project",
    ),
    (
        "different-drawing",
        (_decision(
            drawing="006",
            governing=_other_drawing_issue(),
            identities=(_other_drawing_issue(),)),),
        "scope source issue is UNVERIFIED",
    ),
)


@pytest.mark.parametrize(
    "decisions,expected_detail",
    [(case[1], case[2]) for case in FAIL_CLOSED_CASES],
    ids=[case[0] for case in FAIL_CLOSED_CASES],
)
def test_non_applicable_decisions_remain_unverified(
        selby_package, decisions, expected_detail):
    result = evaluate_project_coverage(
        _source_set(), _project_inventory(), _evidence(selby_package),
        source_issue_decisions=decisions, source_set_revision=REVIEW_REVISION)

    assert result.results[0].status == UNVERIFIED
    assert result.scope_summaries[0].source_issue_status != SOURCE_ISSUE_CURRENT
    assert result.scope_summaries[0].source_issue_decision_applied is False
    assert result.source_issue_decision_applied_scopes == ()
    assert expected_detail in result.results[0].detail
    assert result.results[0].source_issue_status != SOURCE_ISSUE_CURRENT


# ======================================================================================
# 5. Independent limitations, unresolved items and missing requirements still block.
# ======================================================================================
def test_independent_limitations_still_block_after_a_valid_decision(selby_package):
    inventory = _inventory(
        extra_limitation="SYNTHETIC independent engineering limitation")
    result = evaluate_project_coverage(
        _source_set(), _project_inventory(inventory), _evidence(selby_package),
        source_issue_decisions=(_decision(),), source_set_revision=REVIEW_REVISION)

    assert result.scope_summaries[0].source_issue_status == SOURCE_ISSUE_CURRENT
    assert result.scope_summaries[0].source_issue_decision_applied is True
    assert result.results[0].status == UNVERIFIED
    assert "independent engineering limitations remain" in result.results[0].detail

    package_result = evaluate_package_coverage(
        selby_package.package, inventory,
        source_issue_decisions=(_decision(),), source_set_revision=REVIEW_REVISION)
    assert package_result.status == PACKAGE_UNVERIFIED


def test_unresolved_engineering_items_still_block_after_a_valid_decision(selby_package):
    item = UnresolvedItem(
        item_id="m58.synthetic-unresolved",
        summary="SYNTHETIC unresolved engineering item",
        source_citation="SYNTHETIC M58 citation",
        blocks_completeness=False,
    )
    inventory = _inventory(unresolved_items=(item,))
    result = evaluate_project_coverage(
        _source_set(), _project_inventory(inventory), _evidence(selby_package),
        source_issue_decisions=(_decision(),), source_set_revision=REVIEW_REVISION)

    assert result.results[0].status == UNVERIFIED
    assert "unresolved engineering item(s) remain" in result.results[0].detail
    assert "m58.synthetic-unresolved" in result.results[0].detail


def test_missing_package_requirements_still_block_after_a_valid_decision(selby_package):
    missing = _part_requirement("m58.part.missing", identity="PL999")
    inventory = _inventory(extra_requirements=(missing,))
    result = evaluate_project_coverage(
        _source_set(), _project_inventory(inventory), _evidence(selby_package),
        source_issue_decisions=(_decision(),), source_set_revision=REVIEW_REVISION)

    by_id = {item.requirement_id: item for item in result.results}
    assert by_id["m58.part.pl008"].status == COVERED
    assert by_id["m58.part.missing"].status == MISSING
    assert "no single-part sheet" in by_id["m58.part.missing"].detail


def test_selby_real_limitations_survive_a_valid_decision(selby_package):
    """A decision establishes the issue, but Selby's own limitations remain and block."""
    result = evaluate_project_coverage(
        _source_set(),
        _project_inventory(SELBY_SHEET_005_INVENTORY, scope_id="selby-005"),
        _evidence(selby_package, scope_id="selby-005"),
        source_issue_decisions=(_decision(),), source_set_revision=REVIEW_REVISION)

    assert result.scope_summaries[0].source_issue_status == SOURCE_ISSUE_CURRENT
    assert result.scope_summaries[0].source_issue_decision_applied is True
    assert result.status_counts[COVERED] == 0
    assert any("independent engineering limitations remain" in item.detail
               or "unresolved engineering item(s) remain" in item.detail
               for item in result.results)


# ======================================================================================
# 6. Authority: recording a REAL decision is blocked pending a governance decision.
# ======================================================================================
def _route_body() -> dict:
    return {
        "expected_revision": REVIEW_REVISION,
        "drawing_number": SOURCE_DRAWING_NUMBER,
        "decision_kind": DECISION_GOVERNING_ISSUE,
        "governing_document_id": "doc-a",
        "governing_document_sha256": SOURCE_DOCUMENT_SHA256,
        "governing_revision": SOURCE_REVISION,
        "issue_identities": [
            {
                "document_sha256": issue.document_sha256,
                "drawing_number": issue.drawing_number,
                "revision": issue.revision,
            }
            for issue in SELBY_SHEET_005_ISSUES
        ],
        "rationale": "SYNTHETIC M58 authority-gate rationale",
        "evidence": "SYNTHETIC M58 authority-gate evidence",
    }


def test_the_governance_prerequisite_is_explicit_and_unsatisfied():
    assert SOURCE_ISSUE_AUTHORITY_ESTABLISHED is False
    assert "governance" in SOURCE_ISSUE_AUTHORITY_GAP.lower()
    assert "not establish" in SOURCE_ISSUE_AUTHORITY_GAP.lower()


def test_recording_a_real_decision_is_refused_before_any_read_or_write():
    touched: list[str] = []

    class _Store:
        def project_documents_for_project(self, project_id):
            touched.append("store")
            return []

    class _Claims:
        def acquire_project_review_claim(self, *args, **kwargs):
            touched.append("claim")
            raise AssertionError("authority must be checked before the claim")

        def release_project_review_claim(self, *args, **kwargs):
            touched.append("release")

    with pytest.raises(SourceIssueDecisionRefused) as refused:
        record_route_decision(
            PROJECT_ID, reviewer="synthetic-m58-reviewer", body=_route_body(),
            store=_Store(), claims=_Claims(),
            decisions_reader=lambda *a, **k: (),
            decisions_writer=lambda *a, **k: None,
            head_revision=REVIEW_REVISION,
        )
    assert refused.value.code == ROUTE_REFUSED_AUTHORITY
    assert refused.value.code == SOURCE_ISSUE_DECISION_REFUSED_AUTHORITY
    assert touched == []


def test_an_invented_authority_basis_is_refused():
    with pytest.raises(SourceIssueDecisionRefused) as refused:
        dataclasses.replace(_decision(), authority_basis="SOURCE_AUTHORITY")
    assert refused.value.code == SOURCE_ISSUE_DECISION_INVALID
