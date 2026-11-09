"""MILESTONE 15 — SOURCE ISSUE AND REVISION CONTROL.

These tests pin the bounded source-issue/revision path:

    per-page drawing number/revision -> candidate -> title block
    exact source SHA-256             -> two-member title block
    explicit issue register          -> conflict/current/superseded without ranking
    coverage                         -> refusal of a PACKAGE_COMPLETE PASS when
                                        identity/applicability is unverified

No automatic issue discovery, no revision-order choice and no approval inference.
"""
from __future__ import annotations

import dataclasses
import datetime
import os

os.environ.setdefault("SUPABASE_URL", "https://m15-source-issue.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m15-source-issue-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.accuracy.sarsfield_002_inventory import (  # noqa: E402
    SARSFIELD_002_INVENTORY,
    SARSFIELD_002_REV_2_ISSUE,
)
from app.accuracy.selby_sheet_005_inventory import (  # noqa: E402
    SELBY_SHEET_005_INVENTORY,
    SELBY_SHEET_005_ISSUES,
    SELBY_SHEET_005_REV_A_ISSUE,
)
from app.cad_engine import fabricator_acceptance as fa  # noqa: E402
from app.cad_engine.package_coverage import (  # noqa: E402
    COVERED,
    MISSING,
    SOURCE_ISSUE_CURRENT,
    SOURCE_ISSUE_SUPERSEDED,
    SOURCE_ISSUE_UNVERIFIED,
    UNVERIFIED,
    evaluate_package_coverage,
)
from app.cad_engine.project_extraction_intake import (  # noqa: E402
    intake_page_extractions,
)
from app.cad_engine.project_workflow import WorkflowStageFailureError  # noqa: E402
from app.cad_engine.source_issue import (  # noqa: E402
    ISSUE_APPROVED,
    ISSUE_FOR_CONSTRUCTION,
    SourceIssueIdentity,
    SourceIssueRef,
    SourceIssueRegister,
    is_approved_issue,
)
from tests.test_real_world_multi_member_connection import _fabricator_answers  # noqa: E402
from tests.test_real_world_sarsfield_002_package import (  # noqa: E402
    _build as _build_sarsfield,
    _text as _package_text,
)
from tests.test_real_world_selby_sheet_005_complete import (  # noqa: E402
    _build as _build_selby,
)

SARSFIELD_SHA256 = (
    "cd301684f04c6f4b67d90c0571006e9759d4393f6eda65ec131bf3953b5beb7a")


@pytest.fixture(scope="module")
def sarsfield_rev2(tmp_path_factory):
    return _build_sarsfield(
        tmp_path_factory.mktemp("m15-sarsfield-rev2"),
        source_issue=SARSFIELD_002_REV_2_ISSUE,
    )


@pytest.fixture(scope="module")
def sarsfield_legacy(tmp_path_factory):
    return _build_sarsfield(
        tmp_path_factory.mktemp("m15-sarsfield-legacy"),
        source_issue=None,
    )


@pytest.fixture(scope="module")
def selby(tmp_path_factory):
    return _build_selby(tmp_path_factory.mktemp("m15-selby"))


# ======================================================================================
# 1. Per-page drawing number and revision survive intake.
# ======================================================================================
def test_per_page_drawing_number_and_revision_survive_intake():
    page5 = {
        "page_number": 5,
        "drawing_number": "005",
        "revision": "A",
        "parse_failed": False,
        "raw_members": [],
        "raw_connections": [{"detail_reference": "VIEW A-A", "connects_members": ["005"]}],
    }
    page2 = {
        "page_number": 2,
        "drawing_number": "002",
        "revision": "2",
        "parse_failed": False,
        "raw_members": [],
        "raw_connections": [{"detail_reference": "VIEW B-B", "connects_members": ["002"]}],
    }
    intake = intake_page_extractions(
        [page5, page2],
        project_id="PROJ-M15",
        source_drawing_id="M15-DOC",
        known_member_marks=(),
        source_document_sha256="a" * 64,
    )
    assert intake.collection.source_document_sha256 == "a" * 64
    first, second = intake.collection.candidates
    assert first.extraction.drawing_number == "005"
    assert first.extraction.source_revision == "A"
    assert second.extraction.drawing_number == "002"
    assert second.extraction.source_revision == "2"


def test_a_single_page_keeps_its_own_drawing_number_not_none():
    page5 = {
        "page_number": 5,
        "drawing_number": "005",
        "revision": "A",
        "parse_failed": False,
        "raw_members": [],
        "raw_connections": [{"detail_reference": "VIEW A-A"}],
    }
    intake = intake_page_extractions(
        [page5], project_id="PROJ-M15", source_drawing_id="M15-DOC",
        known_member_marks=())
    candidate = intake.collection.candidates[0]
    assert candidate.extraction.drawing_number == "005"
    assert candidate.extraction.source_revision == "A"


# ======================================================================================
# 2. Sarsfield source Rev 2 reaches title blocks; source hash prints.
# ======================================================================================
def test_sarsfield_source_rev_2_reaches_connection_and_part_title_blocks(sarsfield_rev2):
    package = sarsfield_rev2.package
    connection = _package_text(package, "STEELSPEC-001")
    assert "REV 2" in connection
    assert "SOURCE SHA-256" in connection
    assert SARSFIELD_SHA256 in connection

    primary = next(item for item in package.items if item.artifact_kind is None)
    observed = dict(primary.observed)
    assert observed["revision"] == "2"
    assert observed["source_document_sha256"] == SARSFIELD_SHA256

    for drawing_number in ("STEELSPEC-001-2", "STEELSPEC-001-3"):
        text = _package_text(package, drawing_number)
        assert "REV 2" in text, drawing_number


# ======================================================================================
# 3. Missing revision remains unverified and cannot receive PACKAGE_COMPLETE PASS.
# ======================================================================================
def test_missing_source_revision_is_unverified_and_refuses_package_complete(
        sarsfield_rev2, tmp_path):
    unknown_revision = dataclasses.replace(SARSFIELD_002_REV_2_ISSUE, revision=None)
    register = SourceIssueRegister((unknown_revision,))
    assert register.resolve_for(unknown_revision).status == SOURCE_ISSUE_UNVERIFIED

    inventory = dataclasses.replace(
        SARSFIELD_002_INVENTORY,
        source_issue=unknown_revision,
        source_issues=(unknown_revision,),
        source_issue_status=SOURCE_ISSUE_UNVERIFIED,
        source_issue_note="the source states no revision; no default is accepted",
    )
    coverage = evaluate_package_coverage(sarsfield_rev2.package, inventory)
    assert coverage.source_identity_status == SOURCE_ISSUE_UNVERIFIED
    assert coverage.fully_covered is False

    result = fa.evaluate_fabricator_acceptance(
        sarsfield_rev2.package,
        acceptance_answers=_fabricator_answers(sarsfield_rev2.package),
        requirement_inventory=inventory,
    )
    assert result.status == fa.ACCEPTANCE_STATUS_REFUSED
    joined = " ".join(result.refusal_reasons).lower()
    assert "source identity" in joined
    assert "revision" in joined

    # The source-issue-driven workflow refuses the ambiguity rather than printing REV A.
    with pytest.raises(WorkflowStageFailureError, match="no revision|ambiguity"):
        _build_sarsfield(tmp_path / "ambiguous", source_issue=unknown_revision)


# ======================================================================================
# 4. Selby Rev A and Rev 2 remain distinct; no unsupported supersession.
# ======================================================================================
def test_selby_rev_a_and_rev_2_remain_distinct(selby):
    register = SourceIssueRegister(SELBY_SHEET_005_ISSUES)
    resolution = register.resolve_for(SELBY_SHEET_005_REV_A_ISSUE)
    assert resolution.status == SOURCE_ISSUE_UNVERIFIED
    assert len(register.conflicts_for("005")) == 2
    assert all(issue.supersedes is None for issue in SELBY_SHEET_005_ISSUES)

    coverage = evaluate_package_coverage(selby.package, SELBY_SHEET_005_INVENTORY)
    assert coverage.source_issue_status == SOURCE_ISSUE_UNVERIFIED
    assert coverage.source_identity_status == SOURCE_ISSUE_UNVERIFIED
    assert coverage.by_requirement("selby.source-revision").status == COVERED
    piece_marks = {item.piece_mark for item in selby.package.items if item.piece_mark}
    assert "PL008" in piece_marks
    assert "PL041" not in piece_marks


# ======================================================================================
# 5. Conflicting issues are not chosen by revision number or date.
# ======================================================================================
def test_conflicting_issues_are_unverified_unless_explicitly_superseded():
    first = SourceIssueIdentity(
        document_sha256="a" * 64, drawing_number="X", revision="1",
        issue_status=ISSUE_FOR_CONSTRUCTION, issue_date=datetime.date(2018, 1, 1),
        citation="issue 1 evidence")
    second = SourceIssueIdentity(
        document_sha256="b" * 64, drawing_number="X", revision="2",
        issue_status=ISSUE_FOR_CONSTRUCTION, issue_date=datetime.date(2019, 1, 1),
        citation="issue 2 evidence")
    conflict = SourceIssueRegister((first, second))
    assert conflict.resolve_for(first).status == SOURCE_ISSUE_UNVERIFIED
    assert conflict.resolve_for(second).status == SOURCE_ISSUE_UNVERIFIED
    assert len(conflict.conflicts_for("X")) == 2

    explicit = SourceIssueIdentity(
        document_sha256="b" * 64, drawing_number="X", revision="2",
        issue_status=ISSUE_FOR_CONSTRUCTION,
        supersedes=SourceIssueRef("a" * 64, "X", "1"),
        citation="explicit supersession record")
    resolved = SourceIssueRegister((first, explicit))
    assert resolved.resolve_for(first).status == SOURCE_ISSUE_SUPERSEDED
    assert resolved.resolve_for(explicit).status == SOURCE_ISSUE_CURRENT


# ======================================================================================
# 6. FOR_CONSTRUCTION is not APPROVED.
# ======================================================================================
def test_for_construction_is_not_approved():
    issue = SourceIssueIdentity(
        document_sha256="a" * 64, drawing_number="X", revision="1",
        issue_status=ISSUE_FOR_CONSTRUCTION, citation="evidence")
    assert issue.is_approved is False
    assert is_approved_issue(issue) is False
    approved = dataclasses.replace(issue, issue_status=ISSUE_APPROVED)
    assert is_approved_issue(approved) is True


# ======================================================================================
# 7. Source SHA-256 mismatch remains unverified.
# ======================================================================================
def test_source_hash_mismatch_is_unverified(sarsfield_rev2, tmp_path):
    package = sarsfield_rev2.package
    items = list(package.items)
    index = next(i for i, item in enumerate(items) if item.artifact_kind is None)
    observed = tuple(
        (key, "f" * 64 if key == "source_document_sha256" else value)
        for key, value in items[index].observed
    )
    items[index] = dataclasses.replace(items[index], observed=observed)
    broken = dataclasses.replace(package, items=tuple(items))
    coverage = evaluate_package_coverage(broken, SARSFIELD_002_INVENTORY)
    revision = coverage.by_requirement("sarsfield.source-revision")
    assert revision is not None
    assert revision.status == UNVERIFIED
    assert "source hash" in revision.detail

    conflicting_issue = dataclasses.replace(
        SARSFIELD_002_REV_2_ISSUE, document_sha256="f" * 64)
    with pytest.raises(WorkflowStageFailureError, match="different source document|does not match"):
        _build_sarsfield(tmp_path / "hash-mismatch", source_issue=conflicting_issue)


# ======================================================================================
# 8/9. Two-member source hash and part-sheet revision are covered above.
# ======================================================================================
def test_two_member_sheet_displays_the_exact_source_hash(sarsfield_rev2):
    connection = _package_text(sarsfield_rev2.package, "STEELSPEC-001")
    assert "SOURCE SHA-256" in connection
    assert SARSFIELD_SHA256 in connection


# ======================================================================================
# 10. Legacy callers preserve established behaviour.
# ======================================================================================
def test_callers_without_source_issue_keep_legacy_acceptance_semantics(sarsfield_legacy):
    from app.drawing_generator.pdf_builder import DrawingMetadata

    package = sarsfield_legacy.package
    connection = _package_text(package, "STEELSPEC-001")
    # Per-page revision propagation does not require a source-issue identity.
    assert "REV 2" in connection
    # Without an explicit source-issue hash, the title block keeps its legacy layout.
    assert "SOURCE SHA-256" not in connection
    # The generator's own fallback for a caller with no source revision is unchanged.
    assert DrawingMetadata(drawing_number="LEGACY").revision == "A"

    result = fa.evaluate_fabricator_acceptance(
        package, acceptance_answers=_fabricator_answers(package))
    assert result.status == fa.ACCEPTANCE_STATUS_ACCEPTED
    assert result.package_coverage is None
    assert result.source_derived_completeness_evaluated is False
    assert "not evaluated" in result.reason
