"""MILESTONE 17 — STRUCTURED EVIDENCE LIMITATIONS AND PROVENANCE.

The typed adapter preserves provenance and relevance without changing the project gate's
blocker decisions. Free-text and unconfirmed-document entries remain UNKNOWN/blocking;
source-issue conflicts and requirement conflicts are BLOCKING; only an exhaustively
non-matching, fully identified page ambiguity is INFORMATIONAL.
"""
from __future__ import annotations

import dataclasses
import os

os.environ.setdefault("SUPABASE_URL", "https://m17-evidence.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m17-evidence-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.accuracy.sarsfield_002_inventory import SARSFIELD_002_REV_2_ISSUE  # noqa: E402
from app.accuracy.selby_sheet_005 import SOURCE_DOCUMENT_SHA256  # noqa: E402
from app.cad_engine.evidence_limitation import (  # noqa: E402
    CATEGORY_AMBIGUITY,
    CATEGORY_CONFLICT,
    CATEGORY_LIMITATION,
    CATEGORY_PAGE_AMBIGUITY,
    CATEGORY_UNCONFIRMED_DOCUMENT,
    EvidenceLimitation,
    EvidenceLimitationSet,
    ORIGIN_PROJECT_COVERAGE,
    ORIGIN_PROJECT_DELIVERABLE_INVENTORY,
    ORIGIN_PROJECT_SOURCE_SET,
    ORIGIN_REQUIREMENT,
    ORIGIN_SOURCE_DOCUMENT,
    ORIGIN_SOURCE_ISSUE,
    ORIGIN_SOURCE_PAGE,
    RELEVANCE_BLOCKING,
    RELEVANCE_INFORMATIONAL,
    RELEVANCE_UNKNOWN,
    evidence_limitations_for_project_coverage,
)
from app.cad_engine.project_fabricator_acceptance import (  # noqa: E402
    BLOCKED_MISSING_DELIVERABLES,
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
    return _build_selby(tmp_path_factory.mktemp("m17-evidence-selby"))


@pytest.fixture(scope="module")
def sarsfield_package(tmp_path_factory):
    return _build_sarsfield(
        tmp_path_factory.mktemp("m17-evidence-sarsfield"),
        source_issue=SARSFIELD_002_REV_2_ISSUE,
    )


def _page_ambiguity(page: int = 22) -> dict:
    return {
        "document_id": "selby-fabs",
        "content_sha256": SOURCE_DOCUMENT_SHA256,
        "page_number": page,
        "reason": "DRAWING_NUMBER_AMBIGUOUS",
    }


# ======================================================================================
# 1. Typed model validation.
# ======================================================================================
def test_informational_requires_evidence_and_a_supporting_link():
    with pytest.raises(ValueError, match="relevance_evidence"):
        EvidenceLimitation(
            limitation_id="l1", category=CATEGORY_LIMITATION,
            origin=ORIGIN_PROJECT_COVERAGE, explanation="x",
            relevance=RELEVANCE_INFORMATIONAL)
    with pytest.raises(ValueError, match="explicit scope/document"):
        EvidenceLimitation(
            limitation_id="l2", category=CATEGORY_LIMITATION,
            origin=ORIGIN_PROJECT_COVERAGE, explanation="x",
            relevance=RELEVANCE_INFORMATIONAL,
            relevance_evidence="caller says so")
    limitation = EvidenceLimitation(
        limitation_id="l3", category=CATEGORY_LIMITATION,
        origin=ORIGIN_REQUIREMENT, explanation="x",
        relevance=RELEVANCE_INFORMATIONAL,
        relevance_evidence="requirement is explicitly out of scope",
        requirement_id="r-1")
    assert limitation.is_informational is True
    assert limitation.as_dict()["relevance_evidence"] == \
        "requirement is explicitly out of scope"


def test_duplicate_limitation_ids_are_rejected():
    item = EvidenceLimitation(
        limitation_id="same", category=CATEGORY_LIMITATION,
        origin=ORIGIN_PROJECT_COVERAGE, explanation="x",
        relevance=RELEVANCE_UNKNOWN)
    with pytest.raises(ValueError, match="unique"):
        EvidenceLimitationSet((item, item))


def test_missing_identity_fields_are_not_filled():
    item = EvidenceLimitation(
        limitation_id="free-text", category=CATEGORY_LIMITATION,
        origin=ORIGIN_PROJECT_COVERAGE, explanation="a free-text note",
        relevance=RELEVANCE_UNKNOWN, legacy_text="a free-text note")
    assert item.scope_id is None
    assert item.source_document_id is None
    assert item.source_document_sha256 is None
    assert item.drawing_number is None
    assert item.revision is None
    assert item.source_page is None
    assert item.requirement_id is None
    assert item.is_blocking is True


# ======================================================================================
# 2. Free-text and unconfirmed-document labels remain UNKNOWN/blocking.
# ======================================================================================
def test_free_text_limitation_is_unknown_and_blocking(selby_package):
    coverage = dataclasses.replace(
        _positive_coverage(selby_package),
        limitations=("informational-looking but unlinked note",))
    typed = evidence_limitations_for_project_coverage(coverage)
    record = next(item for item in typed.limitations
                  if item.category == CATEGORY_LIMITATION)
    assert record.origin == ORIGIN_PROJECT_COVERAGE
    assert record.relevance == RELEVANCE_UNKNOWN
    assert record.is_blocking is True
    assert record.legacy_text == "informational-looking but unlinked note"
    assert record.scope_id is None and record.requirement_id is None
    assert evaluate_project_fabricator_acceptance(coverage).decision == \
        BLOCKED_UNVERIFIED_EVIDENCE


def test_unconfirmed_document_label_is_unknown_and_does_not_get_an_id(selby_package):
    coverage = dataclasses.replace(
        _positive_coverage(selby_package),
        source_unconfirmed_documents=("some-unlinked-document",))
    typed = evidence_limitations_for_project_coverage(coverage)
    record = next(item for item in typed.limitations
                  if item.category == CATEGORY_UNCONFIRMED_DOCUMENT)
    assert record.origin == ORIGIN_SOURCE_DOCUMENT
    assert record.relevance == RELEVANCE_UNKNOWN
    assert record.is_blocking is True
    assert record.source_document_id is None
    assert record.source_document_sha256 is None
    assert "some-unlinked-document" in record.explanation


# ======================================================================================
# 3. Source-issue and requirement conflicts remain explicit and blocking.
# ======================================================================================
def test_source_issue_conflict_without_a_matching_requirement_stays_blocking(selby_package):
    coverage = dataclasses.replace(
        _positive_coverage(selby_package),
        source_issue_conflicts=({"drawing_number": "999", "issues": []},),
    )
    typed = evidence_limitations_for_project_coverage(coverage)
    record = next(item for item in typed.limitations
                  if item.origin == ORIGIN_SOURCE_ISSUE)
    assert record.category == CATEGORY_CONFLICT
    assert record.relevance == RELEVANCE_BLOCKING
    assert record.drawing_number == "999"
    assert record.relevance_evidence
    assert "no governing issue" in record.explanation
    assert record.relevance != RELEVANCE_INFORMATIONAL


def test_requirement_conflict_carries_requirement_and_source_identity(selby_package):
    base = _positive_coverage(selby_package)
    result = dataclasses.replace(
        base.results[0],
        unresolved_conflicts=("source membership conflict",))
    coverage = dataclasses.replace(base, results=(result,))
    typed = evidence_limitations_for_project_coverage(coverage)
    record = next(item for item in typed.limitations
                  if item.origin == ORIGIN_REQUIREMENT
                  and item.category == CATEGORY_CONFLICT)
    assert record.requirement_id == result.requirement_id
    assert record.source_document_id == result.source_document_id
    assert record.source_document_sha256 == result.source_document_sha256
    assert record.drawing_number == result.drawing_number
    assert record.revision == result.revision
    assert record.source_page == result.source_page
    assert record.relevance == RELEVANCE_BLOCKING
    assert record.legacy_text == "source membership conflict"


# ======================================================================================
# 4. Page-ambiguity relevance.
# ======================================================================================
def test_non_matching_fully_identified_page_ambiguity_is_informational(selby_package):
    base = _positive_coverage(selby_package)
    coverage = dataclasses.replace(
        base, source_page_ambiguities=(_page_ambiguity(22),))
    typed = evidence_limitations_for_project_coverage(coverage)
    record = next(item for item in typed.limitations
                  if item.category == CATEGORY_PAGE_AMBIGUITY)
    assert record.origin == ORIGIN_SOURCE_PAGE
    assert record.relevance == RELEVANCE_INFORMATIONAL
    assert record.source_document_id == "selby-fabs"
    assert record.source_document_sha256 == SOURCE_DOCUMENT_SHA256
    assert record.source_page == 22
    assert record.relevance_evidence
    assert "none matches" in record.relevance_evidence
    serialized = typed.as_dict()
    persisted = next(item for item in serialized["limitations"]
                     if item["category"] == CATEGORY_PAGE_AMBIGUITY)
    assert persisted["relevance"] == RELEVANCE_INFORMATIONAL
    assert persisted["relevance_evidence"]
    assert persisted["source_document_sha256"] == SOURCE_DOCUMENT_SHA256
    assert typed.informational and not typed.blocking


def test_page_ambiguity_matching_a_required_page_is_blocking(selby_package):
    base = _positive_coverage(selby_package)
    result = dataclasses.replace(base.results[0], source_page=22)
    coverage = dataclasses.replace(
        base, results=(result,), source_page_ambiguities=(_page_ambiguity(22),))
    typed = evidence_limitations_for_project_coverage(coverage)
    record = next(item for item in typed.limitations
                  if item.category == CATEGORY_PAGE_AMBIGUITY)
    assert record.relevance == RELEVANCE_BLOCKING
    assert "matches a REQUIRED requirement" in record.relevance_evidence
    assert record.requirement_id == result.requirement_id


def test_page_ambiguity_with_a_required_page_missing_is_unknown(selby_package):
    base = _positive_coverage(selby_package)
    result = dataclasses.replace(base.results[0], source_page=None)
    coverage = dataclasses.replace(
        base, results=(result,), source_page_ambiguities=(_page_ambiguity(22),))
    typed = evidence_limitations_for_project_coverage(coverage)
    record = next(item for item in typed.limitations
                  if item.category == CATEGORY_PAGE_AMBIGUITY)
    assert record.relevance == RELEVANCE_UNKNOWN
    assert record.is_blocking is True
    assert "state no source page" in record.relevance_evidence


# ======================================================================================
# 5. Real-world provenance and unchanged gate outcomes.
# ======================================================================================
def test_limitation_origin_is_preserved_when_the_coverage_result_keeps_it(selby_package):
    base = _positive_coverage(selby_package)
    coverage = dataclasses.replace(
        base,
        limitations=("from the source set", "from the inventory", "from both"),
        source_set_limitations=("from the source set", "from both"),
        inventory_limitations=("from the inventory", "from both"),
    )
    typed = evidence_limitations_for_project_coverage(coverage)
    records = [item for item in typed.limitations
               if item.category == CATEGORY_LIMITATION]
    by_origin = {(item.origin, item.explanation): item for item in records}
    assert (ORIGIN_PROJECT_SOURCE_SET, "from the source set") in by_origin
    assert (ORIGIN_PROJECT_DELIVERABLE_INVENTORY, "from the inventory") in by_origin
    # Matching text from two producers is two facts, not one. Both remain visible.
    shared = [item for item in records if item.explanation == "from both"]
    assert len(shared) == 2
    assert {item.origin for item in shared} == {
        ORIGIN_PROJECT_SOURCE_SET, ORIGIN_PROJECT_DELIVERABLE_INVENTORY}
    assert all(item.relevance == RELEVANCE_UNKNOWN for item in records)
    assert all(item.is_blocking for item in records)


def test_requirement_records_carry_their_scope_id(selby_package):
    typed = evidence_limitations_for_project_coverage(_selby_coverage(selby_package))
    records = [item for item in typed.limitations if item.origin == ORIGIN_REQUIREMENT]
    assert records
    assert all(item.requirement_id for item in records)
    assert all(item.scope_id == "selby-005" for item in records)


def test_rev_a_and_rev_2_source_issue_conflict_remain_explicit(selby_package):
    typed = evidence_limitations_for_project_coverage(_selby_coverage(selby_package))
    record = next(item for item in typed.limitations
                  if item.origin == ORIGIN_SOURCE_ISSUE)
    assert record.category == CATEGORY_CONFLICT
    assert record.drawing_number == "005"
    assert record.relevance == RELEVANCE_BLOCKING
    assert "'2'" in record.explanation and "'A'" in record.explanation
    assert "FOR_APPROVAL" in record.explanation
    assert "FOR_CONSTRUCTION" in record.explanation
    assert "no governing issue" in record.explanation


@pytest.mark.parametrize("ambiguity", [
    {"document_id": "selby-fabs", "content_sha256": SOURCE_DOCUMENT_SHA256,
     "page_number": 0, "reason": "INVALID_PAGE"},
    {"document_id": "", "content_sha256": None,
     "page_number": 22, "reason": "NO_DOCUMENT_IDENTITY"},
    "not-a-structured-ambiguity",
])
def test_malformed_page_ambiguity_is_unknown_and_does_not_crash(
        selby_package, ambiguity):
    base = _positive_coverage(selby_package)
    coverage = dataclasses.replace(base, source_page_ambiguities=(ambiguity,))
    gate = evaluate_project_fabricator_acceptance(coverage)
    record = next(item for item in gate.evidence_limitations.limitations
                  if item.category == CATEGORY_PAGE_AMBIGUITY)
    assert record.relevance == RELEVANCE_UNKNOWN
    assert record.is_blocking is True
    assert record.source_page is None or record.source_page == 22
    assert record.relevance_evidence


def test_selby_typed_evidence_preserves_conflict_and_unconfirmed_document(selby_package):
    coverage = _selby_coverage(selby_package)
    gate = evaluate_project_fabricator_acceptance(coverage)
    typed = gate.evidence_limitations
    assert typed is not None

    issue = next(item for item in typed.limitations
                 if item.origin == ORIGIN_SOURCE_ISSUE)
    assert issue.drawing_number == "005"
    assert issue.relevance == RELEVANCE_BLOCKING

    unconfirmed = [item for item in typed.limitations
                   if item.category == CATEGORY_UNCONFIRMED_DOCUMENT]
    assert unconfirmed
    assert all(item.relevance == RELEVANCE_UNKNOWN for item in unconfirmed)
    assert all(item.is_blocking for item in unconfirmed)
    # The source set knows this document's exact identity; the typed record keeps it.
    assert all(item.source_document_id == "selby-fabs" for item in unconfirmed)
    assert all(item.source_document_sha256 == SOURCE_DOCUMENT_SHA256
               for item in unconfirmed)

    assert gate.decision == BLOCKED_UNVERIFIED_EVIDENCE
    assert gate.as_dict()["evidence_limitations"]["blocking_count"] > 0


def test_sarsfield_typed_evidence_and_gate_decision_unchanged(sarsfield_package):
    gate = evaluate_project_fabricator_acceptance(
        _sarsfield_coverage(sarsfield_package))
    assert gate.decision == BLOCKED_MISSING_DELIVERABLES
    typed = gate.evidence_limitations
    assert typed is not None
    assert any(item.category == CATEGORY_UNCONFIRMED_DOCUMENT
               and item.is_blocking for item in typed.limitations)


def test_a006_pl032_conflict_remains_explicit_in_typed_evidence():
    gate = evaluate_project_fabricator_acceptance(_a006_coverage())
    assert gate.decision == BLOCKED_MISSING_DELIVERABLES
    typed = gate.evidence_limitations
    assert typed is not None
    pl032 = [item for item in typed.limitations
             if item.requirement_id == "a006.assembly-member.PL032"
             and item.category == CATEGORY_CONFLICT]
    assert pl032
    assert pl032[0].relevance == RELEVANCE_BLOCKING
    assert "source membership remains UNRESOLVED" in pl032[0].explanation


def test_controlled_positive_fixture_remains_review_required(selby_package):
    coverage = _positive_coverage(selby_package)
    gate = evaluate_project_fabricator_acceptance(coverage)
    assert gate.decision == REVIEW_REQUIRED
    assert gate.review_eligible is True
    assert gate.engineering_approved is False
    assert gate.fabrication_ready is False
    typed = gate.evidence_limitations
    assert typed is not None
    # Page 22 is not a required page; it is visible as informational provenance and does
    # not independently block.
    assert any(item.category == CATEGORY_PAGE_AMBIGUITY
               and item.relevance == RELEVANCE_INFORMATIONAL
               for item in typed.limitations)


def test_typed_output_is_deterministic(selby_package):
    coverage = _selby_coverage(selby_package)
    first = evidence_limitations_for_project_coverage(coverage)
    second = evidence_limitations_for_project_coverage(coverage)
    assert first == second
    assert first.as_dict() == second.as_dict()
    ids = [item.limitation_id for item in first.limitations]
    assert ids == sorted(ids, key=lambda value: (
        first.by_id(value).origin, first.by_id(value).category, value))


def test_existing_single_package_acceptance_unchanged(selby_package):
    assert _7as(selby_package).status == "ACCEPTED"
