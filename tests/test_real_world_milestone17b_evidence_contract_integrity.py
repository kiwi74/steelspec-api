"""MILESTONE 17B — EVIDENCE CONTRACT INTEGRITY CHECK.

Pins:
  * every name declared in `__all__` by the affected modules is actually defined;
  * the prefixed accuracy aliases are the unambiguous existing constants;
  * an older `ProjectCoverageResult` construction path keeps safe empty defaults and
    still blocks on its backward-compatible free-text limitations;
  * the production `evaluate_project_coverage` path always propagates document and scope
    limitations;
  * propagated provenance is deterministic and UNKNOWN/blocking;
  * serialization keeps both the legacy text fields and the new typed records.
"""
from __future__ import annotations

import dataclasses
import importlib
import os

os.environ.setdefault("SUPABASE_URL", "https://m17b-integrity.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m17b-integrity-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.accuracy import sarsfield_002_inventory as sarsfield_inventory  # noqa: E402
from app.accuracy import selby_sheet_005_inventory as selby_inventory  # noqa: E402
from app.accuracy.selby_sheet_005 import SOURCE_DOCUMENT_SHA256  # noqa: E402
from app.accuracy.selby_sheet_005_inventory import (  # noqa: E402
    SELBY_SHEET_005_INVENTORY,
    SELBY_SHEET_005_LIMITATIONS,
)
from app.cad_engine.evidence_limitation import (  # noqa: E402
    ORIGIN_PROJECT_COVERAGE,
    ORIGIN_SCOPE_INVENTORY,
    ORIGIN_SOURCE_DOCUMENT,
    RELEVANCE_UNKNOWN,
    evidence_limitations_for_project_coverage,
)
from app.cad_engine.project_coverage import (  # noqa: E402
    ProjectCoverageResult,
    evaluate_project_coverage,
)
from app.cad_engine.project_deliverable_inventory import (  # noqa: E402
    PROJECT_INVENTORY_PRESENT,
    SCOPE_LIMITATION_PACKAGE_INVENTORY,
    ProjectDeliverableInventory,
    ScopedDeliverableInventory,
)
from app.cad_engine.project_fabricator_acceptance import (  # noqa: E402
    BLOCKED_UNVERIFIED_EVIDENCE,
    evaluate_project_fabricator_acceptance,
)
from app.cad_engine.project_source_set import (  # noqa: E402
    DiscoveredSourceDocument,
    ProjectSourceSet,
)

_AFFECTED_MODULES = (
    "app.cad_engine.evidence_limitation",
    "app.cad_engine.project_source_set",
    "app.cad_engine.project_deliverable_inventory",
    "app.cad_engine.project_coverage",
    "app.cad_engine.project_fabricator_acceptance",
    "app.accuracy.selby_sheet_005_inventory",
    "app.accuracy.sarsfield_002_inventory",
)

_DOCUMENT_LIMITATION = "document limitation for integrity check"


def _structured_coverage():
    document = DiscoveredSourceDocument(
        document_id="doc-1",
        content_sha256=SOURCE_DOCUMENT_SHA256,
        limitations=(_DOCUMENT_LIMITATION,),
    )
    source_set = ProjectSourceSet(
        project_id="fixture:integrity", documents=(document,))
    scope = ScopedDeliverableInventory(
        scope_id="scope-1",
        inventory=SELBY_SHEET_005_INVENTORY,
        source_document_id="doc-1",
    )
    inventory = ProjectDeliverableInventory(
        project_id="fixture:integrity", scopes=(scope,))
    coverage = evaluate_project_coverage(source_set, inventory)
    return coverage, source_set, inventory


# ======================================================================================
# 1. Public exports.
# ======================================================================================
@pytest.mark.parametrize("module_name", _AFFECTED_MODULES)
def test_every_declared_export_is_defined(module_name):
    module = importlib.import_module(module_name)
    assert getattr(module, "__all__", None), module_name
    missing = [name for name in module.__all__ if not hasattr(module, name)]
    assert missing == []


def test_prefixed_accuracy_aliases_match_existing_definitions():
    assert selby_inventory.SELBY_SHEET_005_LIMITATIONS is \
        selby_inventory.LIMITATIONS
    assert selby_inventory.SELBY_SHEET_005_UNRESOLVED_ITEMS is \
        selby_inventory.UNRESOLVED_ITEMS
    assert sarsfield_inventory.SARSFIELD_002_LIMITATIONS is \
        sarsfield_inventory.LIMITATIONS
    assert sarsfield_inventory.SARSFIELD_002_UNRESOLVED_ITEMS is \
        sarsfield_inventory.UNRESOLVED_ITEMS


# ======================================================================================
# 2. Older construction paths keep safe defaults and do not hide limitations.
# ======================================================================================
def test_legacy_project_coverage_construction_keeps_safe_defaults_and_blocks():
    result = ProjectCoverageResult(
        project_id="fixture:legacy",
        inventory_state=PROJECT_INVENTORY_PRESENT,
        results=(),
        scope_summaries=(),
        source_document_count=0,
        source_unconfirmed_documents=(),
        source_page_ambiguities=(),
        source_issue_conflicts=(),
        limitations=("legacy text limitation",),
    )
    # New fields default to empty; the legacy text channel is untouched.
    assert result.document_limitations == ()
    assert result.scope_limitations == ()
    assert result.source_set_limitations == ()
    assert result.inventory_limitations == ()

    serialized = result.as_dict()
    assert serialized["limitations"] == ["legacy text limitation"]
    assert serialized["document_limitations"] == []
    assert serialized["scope_limitations"] == []

    gate = evaluate_project_fabricator_acceptance(result)
    assert gate.decision == BLOCKED_UNVERIFIED_EVIDENCE
    assert gate.review_eligible is False
    assert any("legacy text limitation" in blocker.detail
               for blocker in gate.blockers)

    typed = evidence_limitations_for_project_coverage(result)
    record = next(item for item in typed.limitations
                  if item.explanation == "legacy text limitation")
    assert record.origin == ORIGIN_PROJECT_COVERAGE
    assert record.relevance == RELEVANCE_UNKNOWN
    assert record.is_blocking is True


# ======================================================================================
# 3. Production propagation.
# ======================================================================================
def test_production_path_propagates_document_and_scope_limitations():
    coverage, _, _ = _structured_coverage()
    assert len(coverage.document_limitations) == 1
    document_entry = coverage.document_limitations[0]
    assert document_entry.text == _DOCUMENT_LIMITATION
    assert document_entry.document_id == "doc-1"
    assert document_entry.content_sha256 == SOURCE_DOCUMENT_SHA256

    assert len(coverage.scope_limitations) == len(SELBY_SHEET_005_LIMITATIONS)
    assert all(entry.scope_id == "scope-1"
               for entry in coverage.scope_limitations)
    assert all(entry.producer == SCOPE_LIMITATION_PACKAGE_INVENTORY
               for entry in coverage.scope_limitations)
    assert all(entry.source_document_id == "doc-1"
               for entry in coverage.scope_limitations)


def test_propagated_provenance_is_deterministic_and_unknown_blocking():
    coverage, source_set, inventory = _structured_coverage()
    second = evaluate_project_coverage(source_set, inventory)
    assert coverage == second
    assert coverage.as_dict() == second.as_dict()

    typed = evidence_limitations_for_project_coverage(coverage)
    ids = [item.limitation_id for item in typed.limitations]
    assert len(ids) == len(set(ids))
    propagated = [
        item for item in typed.limitations
        if item.origin in (ORIGIN_SOURCE_DOCUMENT, ORIGIN_SCOPE_INVENTORY)]
    assert propagated
    assert all(item.relevance == RELEVANCE_UNKNOWN for item in propagated)
    assert all(item.is_blocking for item in propagated)

    gate = evaluate_project_fabricator_acceptance(coverage)
    assert gate.review_eligible is False
    assert any(_DOCUMENT_LIMITATION in blocker.detail
               for blocker in gate.blockers)
    assert len([blocker for blocker in gate.blockers
                if "scope inventory limitation" in blocker.detail]) == \
        len(SELBY_SHEET_005_LIMITATIONS)


# ======================================================================================
# 4. Serialization keeps legacy text and typed records together.
# ======================================================================================
def test_serialization_preserves_text_fields_and_typed_records():
    coverage, _, _ = _structured_coverage()
    combined = dataclasses.replace(
        coverage,
        limitations=("legacy text limitation",),
        source_set_limitations=("legacy text limitation",),
    )
    serialized = combined.as_dict()
    assert serialized["limitations"] == ["legacy text limitation"]
    assert serialized["source_set_limitations"] == ["legacy text limitation"]
    assert serialized["document_limitations"][0]["text"] == _DOCUMENT_LIMITATION
    assert len(serialized["scope_limitations"]) == \
        len(SELBY_SHEET_005_LIMITATIONS)

    gate = evaluate_project_fabricator_acceptance(combined)
    typed_serialized = gate.as_dict()["evidence_limitations"]
    assert any(item["legacy_text"] == "legacy text limitation"
               for item in typed_serialized["limitations"])
    assert any(item["legacy_text"] == _DOCUMENT_LIMITATION
               for item in typed_serialized["limitations"])
    assert any(item["inventory_id"] == SELBY_SHEET_005_INVENTORY.inventory_id
               for item in typed_serialized["limitations"])
