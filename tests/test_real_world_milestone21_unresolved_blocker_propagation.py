"""MILESTONE 21 — UNRESOLVED ENGINEERING BLOCKER PROPAGATION.

The known CL004 hole-orientation/datum/attachment limitation and the Rev A vs Rev 2 / PL041
source-issue conflict must remain visible through:

    source evidence -> package completeness -> production acceptance -> package manifest
    -> 7AS acceptance

while the required-view set can still be complete and the artifacts verified. COMPLETE,
READY and ACCEPTED are not engineering approval and not fabrication readiness; a package
with no unresolved text is not blocked merely because the reporting field exists.
"""
from __future__ import annotations

import dataclasses
import os

os.environ.setdefault("SUPABASE_URL", "https://m21-propagation.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m21-propagation-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.accuracy import selby_sheet_005_package as completeness  # noqa: E402
from app.accuracy.selby_sheet_005 import SOURCE_CL004_HOLE_EVIDENCE  # noqa: E402
from app.accuracy.selby_sheet_005_inventory import (  # noqa: E402
    SELBY_SHEET_005_ISSUES,
    SELBY_SHEET_005_SOURCE_ISSUE_NOTE,
)
from app.accuracy.selby_sheet_005_package import UNVERIFIED_ITEMS  # noqa: E402
from app.cad_engine.evidence_limitation import (  # noqa: E402
    CATEGORY_CONFLICT,
    ORIGIN_SOURCE_ISSUE,
    RELEVANCE_BLOCKING,
)
from app.cad_engine.fabricator_acceptance import (  # noqa: E402
    fabricator_acceptance_report,
)
from app.cad_engine.project_coverage import (  # noqa: E402
    ProjectCoverageEvidence,
    ProjectPackageEvidence,
    evaluate_project_coverage,
)
from app.cad_engine.project_fabricator_acceptance import (  # noqa: E402
    BLOCKED_UNVERIFIED_EVIDENCE,
    evaluate_project_fabricator_acceptance,
)
from tests.test_real_world_milestone16_project_coverage import (  # noqa: E402
    _selby_inventory,
    _selby_source_set,
)
from tests.test_real_world_selby_sheet_005_complete import (  # noqa: E402
    _7as,
    _build,
)

CL004 = "CL004"
CONNECTION_ID = "CONN-SELBY-VIEW-AA"


@pytest.fixture(scope="module")
def sheet(tmp_path_factory):
    return _build(tmp_path_factory.mktemp("m21-propagation"))


def _flat_item_text(item) -> str:
    from io import BytesIO
    from pypdf import PdfReader
    text = "\n".join(
        page.extract_text() or ""
        for page in PdfReader(BytesIO(item.source_bytes)).pages)
    return " ".join(text.split())


# ======================================================================================
# 1. The known limitation set.
# ======================================================================================
def test_known_limitations_are_explicitly_recorded():
    assert len(UNVERIFIED_ITEMS) == 3
    assert any("PL018" in item and "SECTION C-C" in item
               for item in UNVERIFIED_ITEMS)
    assert any(CL004 in item and "2 x Ø18" in item and "38|90|37" in item
               and "45|45" in item for item in UNVERIFIED_ITEMS)
    assert SELBY_SHEET_005_SOURCE_ISSUE_NOTE in UNVERIFIED_ITEMS
    assert "Rev A" in SELBY_SHEET_005_SOURCE_ISSUE_NOTE
    assert "Rev 2" in SELBY_SHEET_005_SOURCE_ISSUE_NOTE
    assert "PL041" in SELBY_SHEET_005_SOURCE_ISSUE_NOTE
    # No source-issue choice is made by the limitation text.
    assert "neither is chosen" in SELBY_SHEET_005_SOURCE_ISSUE_NOTE

    # The CL004 evidence remains the source transcription, not a generated hole claim.
    assert SOURCE_CL004_HOLE_EVIDENCE["hole_count"] == 2
    assert SOURCE_CL004_HOLE_EVIDENCE["hole_diameter_mm"] == 18.0


# ======================================================================================
# 2. Source limitation -> package completeness.
# ======================================================================================
def test_package_completeness_is_view_set_only_and_lists_limitations(sheet):
    report = completeness.evaluate_package_completeness(sheet.package)
    assert report.verdict == completeness.COMPLETE
    assert report.engineering_approved is False
    assert report.fabrication_ready is False
    assert report.unverified_items == UNVERIFIED_ITEMS
    assert report.by_requirement(
        "verification.required-artifacts").status == completeness.SATISFIED
    assert any(CL004 in item for item in report.unverified_items)
    assert any("Rev 2" in item and "PL041" in item for item in report.unverified_items)


# ======================================================================================
# 3. Production acceptance -> package -> manifest.
# ======================================================================================
def test_production_acceptance_carries_the_limitations(sheet):
    assert sheet.acceptance.status == "ACCEPTED"
    assert sheet.acceptance.engineering_limitations == UNVERIFIED_ITEMS


def test_package_and_manifest_carry_limitations_and_false_readiness(sheet):
    assert sheet.package.status == "READY"
    assert sheet.package.engineering_limitations == UNVERIFIED_ITEMS
    assert all(getattr(item, "verification_status", None) == "VERIFIED"
               for item in sheet.package.items)
    assert all(view.status == "VERIFIED" for view in sheet.package.views)

    manifest = dict(sheet.package.manifest)
    readiness = manifest["readiness"]
    assert readiness["artifacts_packaged_and_verified"] is True
    assert tuple(readiness["engineering_limitations"]) == UNVERIFIED_ITEMS
    assert readiness["engineering_approved"] is False
    assert readiness["fabrication_ready"] is False
    assert "not engineering approval" in readiness["statement"]
    # Successful artifact verification did not remove the limitations.
    assert any(CL004 in item for item in readiness["engineering_limitations"])
    assert any("Rev 2" in item for item in readiness["engineering_limitations"])


# ======================================================================================
# 4. 7AS acceptance.
# ======================================================================================
def test_7as_carries_limitations_and_false_readiness(sheet):
    result = _7as(sheet)
    assert result.status == "ACCEPTED"
    assert result.engineering_limitations == UNVERIFIED_ITEMS
    assert result.engineering_approved is False
    assert result.fabrication_readiness is False

    report = fabricator_acceptance_report(result)
    assert "Unresolved engineering requirements:" in report
    assert CL004 in report
    assert "Rev 2" in report and "PL041" in report
    assert "Engineering approved: NO" in report
    assert "Fabrication ready: NO" in report


# ======================================================================================
# 5. Rev A / Rev 2 conflict at the project gate as well.
# ======================================================================================
def test_rev_conflict_is_explicit_in_the_project_gate(sheet):
    coverage = evaluate_project_coverage(
        _selby_source_set(confirmed=False, conflict=True),
        _selby_inventory(),
        ProjectCoverageEvidence(packages=(
            ProjectPackageEvidence("selby-005", sheet.package),)),
    )
    assert any(conflict.get("drawing_number") == "005"
               for conflict in coverage.source_issue_conflicts)
    gate = evaluate_project_fabricator_acceptance(coverage)
    assert gate.decision == BLOCKED_UNVERIFIED_EVIDENCE
    assert any("source issue conflict" in blocker.detail
               for blocker in gate.blockers)
    assert gate.evidence_limitations is not None
    assert any(
        item.category == CATEGORY_CONFLICT
        and item.origin == ORIGIN_SOURCE_ISSUE
        and item.relevance == RELEVANCE_BLOCKING
        for item in gate.evidence_limitations.limitations
    )
    assert {issue.revision for issue in SELBY_SHEET_005_ISSUES} == {"A", "2"}


# ======================================================================================
# 6. No blanket prohibition on unresolved text.
# ======================================================================================
def test_a_package_with_no_limitations_is_not_unnecessarily_blocked(sheet):
    empty = dataclasses.replace(sheet.package, engineering_limitations=())
    result = _7as(dataclasses.replace(sheet, package=empty))
    assert empty.status == "READY"
    assert result.status == "ACCEPTED"
    assert result.engineering_limitations == ()
    assert result.engineering_approved is False
    assert result.fabrication_readiness is False
    assert "Unresolved engineering requirements: none recorded" in \
        fabricator_acceptance_report(result)


# ======================================================================================
# 7. CL004 stays represented, not silently converted to a hole-bearing part.
# ======================================================================================
def test_cl004_remains_visible_and_not_presented_as_hole_bearing(sheet):
    cl004 = next(item for item in sheet.package.items
                 if item.artifact_kind == "SINGLE_PART"
                 and item.piece_mark == CL004)
    text = _flat_item_text(cl004)
    assert "PLATE:" not in text and "HOLES:" not in text and "PATTERN:" not in text

    a_a = next(item for item in sheet.package.items
               if item.artifact_kind is None
               and item.connection_id == CONNECTION_ID)
    a_a_text = _flat_item_text(a_a)
    assert CL004 in a_a_text and "2 x 18" in a_a_text
    assert "38|90|37" in a_a_text and "UNVERIFIED" in a_a_text

    report = completeness.evaluate_package_completeness(sheet.package)
    assert report.by_requirement(
        "connection.a-a.cl004-holes").status == completeness.SATISFIED
