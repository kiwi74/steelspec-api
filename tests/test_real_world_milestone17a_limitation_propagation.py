"""MILESTONE 17A — COMPLETE EVIDENCE-LIMITATION PROPAGATION.

Limitations recorded by a source document or by a scoped package inventory are carried
into `ProjectCoverageResult` with their supported identity, surfaced as their own project
acceptance blockers and typed evidence records, and never collapsed into the project-level
free-text union.

Deduplication is exact and identity-aware:
  * identical text within one document identity is one limitation;
  * identical text on two documents is two limitations;
  * identical text from two scopes, or from the package inventory and its scope
    annotation, is two limitations.

No hash, scope id, requirement id, revision or relevance classification is invented. Every
propagated limitation is UNKNOWN/blocking under the existing gate rules.
"""
from __future__ import annotations

import dataclasses
import json
import os

os.environ.setdefault("SUPABASE_URL", "https://m17a-propagation.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m17a-propagation-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.accuracy.sarsfield_002_inventory import (  # noqa: E402
    SARSFIELD_002_INVENTORY,
    SARSFIELD_002_LIMITATIONS,
    SARSFIELD_002_REV_2_ISSUE,
)
from app.accuracy.selby_sheet_005 import SOURCE_DOCUMENT_SHA256  # noqa: E402
from app.accuracy.selby_sheet_005_inventory import (  # noqa: E402
    SELBY_SHEET_005_INVENTORY,
    SELBY_SHEET_005_LIMITATIONS,
)
from app.cad_engine.evidence_limitation import (  # noqa: E402
    CATEGORY_LIMITATION,
    LIMITATION_SOURCE_PACKAGE_INVENTORY,
    ORIGIN_PROJECT_DELIVERABLE_INVENTORY,
    ORIGIN_PROJECT_SOURCE_SET,
    ORIGIN_SCOPE_INVENTORY,
    ORIGIN_SOURCE_DOCUMENT,
    RELEVANCE_UNKNOWN,
    evidence_limitations_for_project_coverage,
)
from app.cad_engine.project_coverage import evaluate_project_coverage  # noqa: E402
from app.cad_engine.project_deliverable_inventory import (  # noqa: E402
    KIND_PART_SHEET,
    SCOPE_LIMITATION_PACKAGE_INVENTORY,
    SCOPE_LIMITATION_SCOPE,
    ProjectDeliverableInventory,
    ProjectDeliverableRequirement,
    ScopedDeliverableInventory,
)
from app.cad_engine.project_fabricator_acceptance import (  # noqa: E402
    BLOCKED_MISSING_DELIVERABLES,
    BLOCKED_UNRESOLVED_REQUIREMENTS,
    BLOCKED_UNVERIFIED_EVIDENCE,
    REVIEW_REQUIRED,
    evaluate_project_fabricator_acceptance,
)
from app.cad_engine.project_source_set import ProjectSourceSet  # noqa: E402
from tests.test_real_world_milestone16_project_coverage import (  # noqa: E402
    A006_MANIFEST,
    _pl008_item,
    _pl008_link,
    _pl008_requirement,
    _positive_evidence,
    _positive_inventory,
    _selby_source_set,
)
from tests.test_real_world_milestone16_project_fabricator_acceptance import (  # noqa: E402
    _a006_coverage,
    _positive_coverage,
    _sarsfield_coverage,
    _selby_coverage,
)
from tests.test_real_world_sarsfield_002_package import (  # noqa: E402
    _build as _build_sarsfield,
)
from tests.test_real_world_selby_sheet_005_complete import (  # noqa: E402
    _7as,
    _build as _build_selby,
)

_DOCUMENT_LIMITATION = "the title block omits the steel grade on page 12"


@pytest.fixture(scope="module")
def selby_package(tmp_path_factory):
    return _build_selby(tmp_path_factory.mktemp("m17a-propagation-selby"))


@pytest.fixture(scope="module")
def sarsfield_package(tmp_path_factory):
    return _build_sarsfield(
        tmp_path_factory.mktemp("m17a-propagation-sarsfield"),
        source_issue=SARSFIELD_002_REV_2_ISSUE,
    )


def _document_limited_source_set():
    base = _selby_source_set(confirmed=True, conflict=False)
    document = dataclasses.replace(
        base.documents[0], limitations=(_DOCUMENT_LIMITATION,))
    return dataclasses.replace(base, documents=(document,))


# ======================================================================================
# 1. Source-document limitation propagation.
# ======================================================================================
def test_source_document_limitation_reaches_coverage_and_acceptance(selby_package):
    assert evaluate_project_fabricator_acceptance(
        _positive_coverage(selby_package)).decision == REVIEW_REQUIRED

    coverage = evaluate_project_coverage(
        _document_limited_source_set(),
        _positive_inventory(_pl008_requirement()),
        _positive_evidence(selby_package, _pl008_link(_pl008_item(selby_package))),
    )
    assert len(coverage.document_limitations) == 1
    entry = coverage.document_limitations[0]
    assert entry.text == _DOCUMENT_LIMITATION
    assert entry.document_id == "selby-fabs"
    assert entry.content_sha256 == SOURCE_DOCUMENT_SHA256

    gate = evaluate_project_fabricator_acceptance(coverage)
    assert gate.decision == BLOCKED_UNVERIFIED_EVIDENCE
    assert gate.review_eligible is False
    assert any(_DOCUMENT_LIMITATION in blocker.detail for blocker in gate.blockers)

    typed = gate.evidence_limitations
    record = next(item for item in typed.limitations
                  if item.category == CATEGORY_LIMITATION
                  and item.origin == ORIGIN_SOURCE_DOCUMENT)
    assert record.source_document_id == "selby-fabs"
    assert record.source_document_sha256 == SOURCE_DOCUMENT_SHA256
    assert record.relevance == RELEVANCE_UNKNOWN
    assert record.is_blocking is True
    assert record.legacy_text == _DOCUMENT_LIMITATION

    persisted = next(
        item for item in typed.as_dict()["limitations"]
        if item["origin"] == ORIGIN_SOURCE_DOCUMENT
        and item["explanation"] == _DOCUMENT_LIMITATION)
    assert persisted["source_document_id"] == "selby-fabs"
    assert persisted["source_document_sha256"] == SOURCE_DOCUMENT_SHA256


# ======================================================================================
# 2. Scoped PackageInventory limitation propagation.
# ======================================================================================
def test_scoped_package_inventory_limitation_reaches_project_with_provenance(
        selby_package):
    coverage = _selby_coverage(selby_package)
    entries = [
        entry for entry in coverage.scope_limitations
        if entry.producer == SCOPE_LIMITATION_PACKAGE_INVENTORY]
    assert len(entries) == len(SELBY_SHEET_005_LIMITATIONS)
    assert {entry.text for entry in entries} == set(SELBY_SHEET_005_LIMITATIONS)
    entry = entries[0]
    assert entry.scope_id == "selby-005"
    assert entry.inventory_id == SELBY_SHEET_005_INVENTORY.inventory_id
    assert entry.source_document_id == "selby-fabs"
    assert entry.source_document_sha256 == SOURCE_DOCUMENT_SHA256

    gate = evaluate_project_fabricator_acceptance(coverage)
    typed = gate.evidence_limitations
    records = [item for item in typed.limitations
               if item.origin == ORIGIN_SCOPE_INVENTORY]
    assert len(records) == len(SELBY_SHEET_005_LIMITATIONS)
    assert all(item.scope_id == "selby-005" for item in records)
    assert all(item.inventory_id == SELBY_SHEET_005_INVENTORY.inventory_id
               for item in records)
    assert all(item.limitation_source == LIMITATION_SOURCE_PACKAGE_INVENTORY
               for item in records)
    assert all(item.source_document_id == "selby-fabs" for item in records)
    assert all(item.source_document_sha256 == SOURCE_DOCUMENT_SHA256
               for item in records)
    assert all(item.relevance == RELEVANCE_UNKNOWN for item in records)
    assert all(item.is_blocking for item in records)

    scope_blockers = [blocker for blocker in gate.blockers
                      if "scope inventory limitation" in blocker.detail]
    assert len(scope_blockers) == len(SELBY_SHEET_005_LIMITATIONS)
    assert all(blocker.code == BLOCKED_UNVERIFIED_EVIDENCE
               for blocker in scope_blockers)
    assert any("scope 'selby-005'" in blocker.detail for blocker in scope_blockers)


# ======================================================================================
# 3. Ambiguous origin remains visible and blocking.
# ======================================================================================
def test_ambiguous_origin_remains_visible_and_blocking():
    text = "a limitation claimed by both the source set and the inventory"
    requirement = ProjectDeliverableRequirement(
        requirement_id="test.ambiguous",
        kind=KIND_PART_SHEET,
        identity="PL008",
        citation="test evidence",
    )
    source_set = ProjectSourceSet(
        project_id="fixture:ambiguous", documents=(), limitations=(text,))
    inventory = ProjectDeliverableInventory(
        project_id="fixture:ambiguous",
        scopes=(),
        additional_requirements=(requirement,),
        limitations=(text,),
    )
    coverage = evaluate_project_coverage(source_set, inventory)
    # The legacy flat channel remains backward-compatible and blocking.
    assert coverage.limitations == (text,)

    typed = evidence_limitations_for_project_coverage(coverage)
    records = [item for item in typed.limitations if item.explanation == text]
    assert len(records) == 2
    assert {item.origin for item in records} == {
        ORIGIN_PROJECT_SOURCE_SET, ORIGIN_PROJECT_DELIVERABLE_INVENTORY}
    assert all(item.relevance == RELEVANCE_UNKNOWN for item in records)
    assert all(item.is_blocking for item in records)

    gate = evaluate_project_fabricator_acceptance(coverage)
    assert gate.review_eligible is False
    assert any(text in blocker.detail for blocker in gate.blockers)


# ======================================================================================
# 4. Duplicate-looking limitations are not silently merged.
# ======================================================================================
def test_duplicate_looking_limitations_from_different_scopes_are_not_merged():
    text = "identical text on two different scoped inventories"
    inventory = ProjectDeliverableInventory(
        project_id="fixture:duplicate-looking",
        scopes=(
            ScopedDeliverableInventory(
                scope_id="scope-a",
                inventory=dataclasses.replace(
                    SELBY_SHEET_005_INVENTORY, limitations=(text,)),
                source_document_id="selby-fabs",
            ),
            ScopedDeliverableInventory(
                scope_id="scope-b",
                inventory=dataclasses.replace(
                    SARSFIELD_002_INVENTORY, limitations=(text,)),
                source_document_id="sarsfield-fabs",
            ),
        ),
    )
    coverage = evaluate_project_coverage(
        ProjectSourceSet(project_id="fixture:duplicate-looking", documents=()),
        inventory,
    )
    entries = [entry for entry in coverage.scope_limitations if entry.text == text]
    assert len(entries) == 2
    assert {entry.scope_id for entry in entries} == {"scope-a", "scope-b"}
    assert len({entry.identity_key for entry in entries}) == 2

    gate = evaluate_project_fabricator_acceptance(coverage)
    blockers = [blocker for blocker in gate.blockers if text in blocker.detail]
    assert len(blockers) == 2
    assert any("scope-a" in blocker.detail for blocker in blockers)
    assert any("scope-b" in blocker.detail for blocker in blockers)

    records = [item for item in gate.evidence_limitations.limitations
               if item.explanation == text]
    assert len(records) == 2
    assert {item.scope_id for item in records} == {"scope-a", "scope-b"}


def test_scope_annotation_and_package_limitation_with_same_text_stay_separate():
    text = "same text from the package inventory and the scope annotation"
    scope = ScopedDeliverableInventory(
        scope_id="scope-x",
        inventory=dataclasses.replace(
            SELBY_SHEET_005_INVENTORY, limitations=(text,)),
        source_document_id="selby-fabs",
        limitations=(text,),
    )
    inventory = ProjectDeliverableInventory(
        project_id="fixture:producers", scopes=(scope,))
    coverage = evaluate_project_coverage(
        ProjectSourceSet(project_id="fixture:producers", documents=()),
        inventory,
    )
    entries = [entry for entry in coverage.scope_limitations if entry.text == text]
    assert len(entries) == 2
    assert {entry.producer for entry in entries} == {
        SCOPE_LIMITATION_PACKAGE_INVENTORY, SCOPE_LIMITATION_SCOPE}
    assert len({entry.identity_key for entry in entries}) == 2

    gate = evaluate_project_fabricator_acceptance(coverage)
    blockers = [blocker for blocker in gate.blockers if text in blocker.detail]
    assert len(blockers) == 2
    assert any(SCOPE_LIMITATION_PACKAGE_INVENTORY in blocker.detail
               for blocker in blockers)
    assert any(SCOPE_LIMITATION_SCOPE in blocker.detail for blocker in blockers)


# ======================================================================================
# 5. Backward-compatible free text and real-world outcomes.
# ======================================================================================
def test_existing_free_text_limitations_remain_backward_compatible():
    coverage = _a006_coverage()
    expected = tuple(sorted(set(
        json.loads(A006_MANIFEST.read_text()).get("limitations") or ())))
    assert expected
    assert coverage.limitations == expected
    assert coverage.document_limitations == ()
    assert coverage.scope_limitations == ()

    typed = evidence_limitations_for_project_coverage(coverage)
    records = [item for item in typed.limitations
               if item.category == CATEGORY_LIMITATION
               and item.origin == ORIGIN_PROJECT_DELIVERABLE_INVENTORY]
    assert tuple(item.legacy_text for item in records) == expected
    assert all(item.explanation == item.legacy_text for item in records)
    assert all(item.relevance == RELEVANCE_UNKNOWN for item in records)
    assert all(item.is_blocking for item in records)


def test_real_world_outcomes_and_newly_surfaced_limitations(
        selby_package, sarsfield_package):
    selby_coverage = _selby_coverage(selby_package)
    sarsfield_coverage = _sarsfield_coverage(sarsfield_package)
    a006_coverage = _a006_coverage()

    assert len(selby_coverage.scope_limitations) == \
        len(SELBY_SHEET_005_LIMITATIONS)
    assert len(sarsfield_coverage.scope_limitations) == \
        len(SARSFIELD_002_LIMITATIONS)
    assert a006_coverage.scope_limitations == ()
    assert a006_coverage.document_limitations == ()

    selby = evaluate_project_fabricator_acceptance(selby_coverage)
    sarsfield = evaluate_project_fabricator_acceptance(sarsfield_coverage)
    a006 = evaluate_project_fabricator_acceptance(a006_coverage)

    assert selby.decision == BLOCKED_UNVERIFIED_EVIDENCE
    assert sarsfield.decision == BLOCKED_MISSING_DELIVERABLES
    assert a006.decision == BLOCKED_MISSING_DELIVERABLES
    for gate, expected in (
        (selby, len(SELBY_SHEET_005_LIMITATIONS)),
        (sarsfield, len(SARSFIELD_002_LIMITATIONS)),
    ):
        surfaced = [blocker for blocker in gate.blockers
                    if "scope inventory limitation" in blocker.detail]
        assert len(surfaced) == expected
        assert all(blocker.code == BLOCKED_UNVERIFIED_EVIDENCE
                   for blocker in surfaced)

    # Existing reasons remain explicit and separately visible.
    assert any("source issue conflict" in blocker.detail
               for blocker in selby.blockers)
    assert any("not confirmed applicable" in blocker.detail
               for blocker in selby.blockers)
    assert any(blocker.requirement_id == "a006.assembly-member.PL032"
               and blocker.code == BLOCKED_UNRESOLVED_REQUIREMENTS
               for blocker in a006.blockers)


def test_propagated_limitation_serialization_is_deterministic(selby_package):
    first_coverage = _selby_coverage(selby_package)
    second_coverage = _selby_coverage(selby_package)
    assert first_coverage == second_coverage
    assert first_coverage.as_dict() == second_coverage.as_dict()

    first_gate = evaluate_project_fabricator_acceptance(first_coverage)
    second_gate = evaluate_project_fabricator_acceptance(second_coverage)
    assert first_gate.as_dict() == second_gate.as_dict()
    scope_ids = [
        entry.limitation_id for entry in
        first_gate.evidence_limitations.limitations
        if entry.origin == ORIGIN_SCOPE_INVENTORY]
    assert scope_ids == sorted(scope_ids)


def test_controlled_positive_fixture_stays_review_required(selby_package):
    coverage = _positive_coverage(selby_package)
    assert coverage.document_limitations == ()
    assert coverage.scope_limitations == ()
    gate = evaluate_project_fabricator_acceptance(coverage)
    assert gate.decision == REVIEW_REQUIRED
    assert gate.blockers == ()
    assert gate.review_eligible is True
    assert gate.engineering_approved is False
    assert gate.fabrication_ready is False


def test_existing_single_package_acceptance_is_unchanged(selby_package):
    assert _7as(selby_package).status == "ACCEPTED"
