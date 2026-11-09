"""MILESTONE 16 — STEP 7: BLOCKER RELEVANCE AND GATE CALIBRATION.

The current `ProjectCoverageResult` carries limitations and ambiguities as free-text
strings and unconfirmed documents as display labels. It has no trustworthy, typed link
from those entries to a scope, source document, requirement or source issue.

These tests pin the resulting conservative behaviour:

  * unknown relevance remains blocking;
  * a free-text limitation that looks informational still blocks;
  * an unconfirmed-document label cannot be proven unrelated;
  * a source-issue conflict cannot be dismissed merely because no matching requirement was
    found;
  * no caller-supplied informational classification exists;
  * the real-world and controlled-positive outcomes remain unchanged.

No application code is changed by this step.
"""
from __future__ import annotations

import dataclasses
import inspect
import os

os.environ.setdefault("SUPABASE_URL", "https://m16-relevance.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m16-relevance-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.project_fabricator_acceptance import (  # noqa: E402
    BLOCKED_MISSING_DELIVERABLES,
    BLOCKED_PARTIAL_INVENTORY,
    BLOCKED_UNRESOLVED_REQUIREMENTS,
    BLOCKED_UNVERIFIED_EVIDENCE,
    REVIEW_REQUIRED,
    evaluate_project_fabricator_acceptance,
)
from tests.test_real_world_milestone16_project_fabricator_acceptance import (  # noqa: E402
    _a006_coverage,
    _positive_coverage,
    _sarsfield_coverage,
    _selby_coverage,
)
from tests.test_real_world_sarsfield_002_package import _build as _build_sarsfield  # noqa: E402
from tests.test_real_world_selby_sheet_005_complete import (  # noqa: E402
    _7as,
    _build as _build_selby,
)


@pytest.fixture(scope="module")
def selby_package(tmp_path_factory):
    return _build_selby(tmp_path_factory.mktemp("m16-relevance-selby"))


@pytest.fixture(scope="module")
def sarsfield_package(tmp_path_factory):
    from app.accuracy.sarsfield_002_inventory import SARSFIELD_002_REV_2_ISSUE

    return _build_sarsfield(
        tmp_path_factory.mktemp("m16-relevance-sarsfield"),
        source_issue=SARSFIELD_002_REV_2_ISSUE,
    )


def test_free_text_limitation_without_typed_relevance_still_blocks(selby_package):
    coverage = _positive_coverage(selby_package)
    assert evaluate_project_fabricator_acceptance(coverage).decision == REVIEW_REQUIRED

    limited = dataclasses.replace(
        coverage,
        limitations=("informational: an old title-block presentation note",),
    )
    result = evaluate_project_fabricator_acceptance(limited)
    assert result.decision == BLOCKED_UNVERIFIED_EVIDENCE
    assert result.review_eligible is False
    assert any("old title-block presentation note" in blocker.detail
               for blocker in result.blockers)
    assert "old title-block presentation note" in " ".join(result.reasons)


def test_unconfirmed_document_label_cannot_be_proven_irrelevant(selby_package):
    coverage = dataclasses.replace(
        _positive_coverage(selby_package),
        source_unconfirmed_documents=("some-unlinked-document",),
    )
    result = evaluate_project_fabricator_acceptance(coverage)
    assert result.decision == BLOCKED_UNVERIFIED_EVIDENCE
    assert result.review_eligible is False
    assert any("some-unlinked-document" in blocker.detail
               for blocker in result.blockers)


def test_unlinked_source_issue_conflict_remains_blocking(selby_package):
    """No matching requirement was found for drawing 999, but relevance is unknown, so the
    conflict is not dismissed."""
    coverage = dataclasses.replace(
        _positive_coverage(selby_package),
        source_issue_conflicts=({"drawing_number": "999", "issues": []},),
    )
    result = evaluate_project_fabricator_acceptance(coverage)
    assert result.decision == BLOCKED_UNVERIFIED_EVIDENCE
    assert result.review_eligible is False
    assert any("drawing '999'" in blocker.detail for blocker in result.blockers)


def test_limitation_and_conflict_fields_have_no_structured_scope_link(selby_package):
    coverage = _positive_coverage(selby_package)
    for field in ("limitations", "ambiguities", "conflicts"):
        values = getattr(coverage, field)
        assert isinstance(values, tuple)
        assert all(isinstance(value, str) for value in values), field
    assert all(isinstance(value, str)
               for value in coverage.source_unconfirmed_documents)
    assert not hasattr(coverage, "limitation_records")
    assert not hasattr(coverage, "limitation_relevance")
    for summary in coverage.scope_summaries:
        assert not hasattr(summary, "limitations")
        assert not hasattr(summary, "limitation_ids")


def test_no_caller_supplied_informational_classification_exists():
    signature = inspect.signature(evaluate_project_fabricator_acceptance)
    assert tuple(signature.parameters) == ("coverage",)
    assert "informational" not in " ".join(signature.parameters).lower()


def test_controlled_positive_fixture_remains_review_required(selby_package):
    """The positive fixture's applicability decision is TEST-ONLY; the gate returns only
    review eligibility, never engineering approval or fabrication readiness."""
    result = evaluate_project_fabricator_acceptance(_positive_coverage(selby_package))
    assert result.decision == REVIEW_REQUIRED
    assert result.review_eligible is True
    assert result.engineering_approved is False
    assert result.fabrication_ready is False
    assert not hasattr(result, "complete")
    assert not hasattr(result, "project_complete")


def test_real_world_outcomes_remain_blocked(selby_package, sarsfield_package):
    selby = evaluate_project_fabricator_acceptance(_selby_coverage(selby_package))
    sarsfield = evaluate_project_fabricator_acceptance(
        _sarsfield_coverage(sarsfield_package))
    a006 = evaluate_project_fabricator_acceptance(_a006_coverage())

    assert selby.decision == BLOCKED_UNVERIFIED_EVIDENCE
    assert sarsfield.decision == BLOCKED_MISSING_DELIVERABLES
    assert a006.decision == BLOCKED_MISSING_DELIVERABLES
    for result in (selby, sarsfield, a006):
        assert result.review_eligible is False
        assert result.engineering_approved is False
        assert result.fabrication_ready is False


def test_a006_secondary_blockers_remain_visible():
    result = evaluate_project_fabricator_acceptance(_a006_coverage())
    assert result.decision == BLOCKED_MISSING_DELIVERABLES
    assert BLOCKED_UNRESOLVED_REQUIREMENTS in result.blocker_codes
    assert BLOCKED_UNVERIFIED_EVIDENCE in result.blocker_codes
    assert BLOCKED_PARTIAL_INVENTORY in result.blocker_codes
    keys = [(blocker.code, blocker.requirement_id or "", blocker.detail)
            for blocker in result.blockers]
    assert keys == sorted(keys)


def test_existing_single_package_acceptance_is_unchanged(selby_package):
    assert _7as(selby_package).status == "ACCEPTED"
