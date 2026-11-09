"""MILESTONE 19 — SELBY SHEET 005 SOURCE-TO-PACKAGE COVERAGE GATE.

The authoritative expected inventory is the reviewed source-derived inventory
(`SELBY_SHEET_005_INVENTORY`) plus the source's own member/connection/hole/pattern evidence.
These tests prove that package completeness is measured against that evidence, not against
the generated package agreeing with itself:

  * every reviewed member/connection/view is present;
  * reviewed hole-bearing plates carry component-detail hole evidence;
  * connection member relationships match the source;
  * revision, section, length and quantity match the reviewed member rows;
  * an unverified or generic artifact cannot satisfy completeness;
  * duplicates and missing artifacts are rejected.

The package remains a REVIEW-ELIGIBILITY/completeness artifact, never engineering approval.
"""
from __future__ import annotations

import dataclasses
import os
from collections import Counter
from io import BytesIO

os.environ.setdefault("SUPABASE_URL", "https://m19-package-gate.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m19-package-gate-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.accuracy import selby_sheet_005_package as completeness  # noqa: E402
from app.accuracy.selby_sheet_005 import (  # noqa: E402
    SOURCE_ISSUE_DATE,
    SOURCE_REVISION,
)
from app.accuracy.selby_sheet_005_inventory import (  # noqa: E402
    SELBY_SHEET_005_INVENTORY,
    SELBY_SHEET_005_REV_2_ISSUE,
)
from app.cad_engine.package_coverage import (  # noqa: E402
    REQUIREMENT_CONNECTION_VIEW,
    REQUIREMENT_MATERIAL_LIST_ROW,
    REQUIREMENT_NOTES,
    REQUIREMENT_PART_SHEET,
    REQUIREMENT_SOURCE_REVISION,
    REQUIREMENT_SUPPLEMENTAL_VIEW,
)
from app.drawing_generator.interface import (  # noqa: E402
    generate_placed_member_fabrication_drawing_pdf,
)
from tests.test_real_world_selby_sheet_005_complete import _build  # noqa: E402

PLATE_MARK = "PL008"
CONNECTION_ID = "CONN-SELBY-VIEW-AA"


@pytest.fixture(scope="module")
def sheet(tmp_path_factory):
    return _build(tmp_path_factory.mktemp("m19-package-gate"))


def _package_with(package, **changes):
    return dataclasses.replace(package, **changes)


def _part(sheet, mark=PLATE_MARK):
    return next(
        item for item in sheet.package.items
        if item.artifact_kind == "SINGLE_PART" and item.piece_mark == mark)


def _connection(sheet, drawing_number="STEELSPEC-001"):
    return next(
        item for item in sheet.package.items
        if item.artifact_kind is None and item.drawing_number == drawing_number)


def _flat_item_text(item) -> str:
    text = "\n".join(
        page.extract_text() or ""
        for page in PdfReader(BytesIO(item.source_bytes)).pages)
    return " ".join(text.split())


def _replace_item(package, predicate, **changes):
    return _package_with(
        package,
        items=tuple(
            dataclasses.replace(item, **changes) if predicate(item) else item
            for item in package.items),
    )


def _replace_observed(item, **changes):
    observed = tuple(
        (key, changes.get(key, value)) for key, value in item.observed)
    return dataclasses.replace(item, observed=observed)


def _record(sheet):
    return next(
        record for state, record in zip(
            sheet.workflow.connections, sheet.workflow.connection_records)
        if state.connection_id == CONNECTION_ID)


# ======================================================================================
# 1. Authoritative inventory and expected/generated reconciliation.
# ======================================================================================
def test_authoritative_inventory_is_the_reviewed_18_requirement_set(sheet):
    requirements = SELBY_SHEET_005_INVENTORY.requirements
    counts = Counter(requirement.kind for requirement in requirements)
    assert counts == {
        REQUIREMENT_CONNECTION_VIEW: 2,
        REQUIREMENT_PART_SHEET: 6,
        REQUIREMENT_MATERIAL_LIST_ROW: 6,
        REQUIREMENT_NOTES: 1,
        REQUIREMENT_SOURCE_REVISION: 1,
        REQUIREMENT_SUPPLEMENTAL_VIEW: 2,
    }
    assert len(requirements) == 18

    report = completeness.evaluate_package_completeness(sheet.package)
    assert report.verdict == completeness.COMPLETE
    assert report.unsatisfied == ()
    for requirement in (
        "connections.count", "connection.view-a-a", "connection.view-b-b",
        "connection.a-a.cl004-holes",
        "parts.005", "parts.CL004", "parts.PL008",
        "parts.PL018", "parts.PL025", "parts.PL032",
        "part.plate-detail.PL008", "part.plate-detail.PL018",
        "material-list.source-rows", "material-list.source-totals",
        "notes.general", "revision.source",
        "views.count", "view.overall-elevation", "view.section-c-c",
        "verification.required-artifacts",
    ):
        check = report.by_requirement(requirement)
        assert check is not None, requirement
        assert check.status == completeness.SATISFIED, (requirement, check.detail)

    # Expected inventory is not the package artifact count: material rows/notes/revision
    # are printed ON the connection sheets, not separate PDFs.
    items = sheet.package.items
    assert sum(1 for item in items if item.artifact_kind is None) == 2
    assert sum(1 for item in items if item.artifact_kind == "SINGLE_PART") == 6
    assert len(sheet.package.views) == 2


def test_reviewed_hole_bearing_plates_are_component_details(sheet):
    report = completeness.evaluate_package_completeness(sheet.package)
    for mark in ("PL008", "PL018"):
        check = report.by_requirement(f"part.plate-detail.{mark}")
        assert check is not None and check.status == completeness.SATISFIED
        text = _flat_item_text(_part(sheet, mark))
        assert "PLATE:" in text and "HOLES:" in text and "PATTERN:" in text


# ======================================================================================
# 2. Negative controls: missing, duplicate, mismatched, generic, unverified.
# ======================================================================================
def test_a_missing_hole_bearing_part_is_incomplete(sheet):
    package = _package_with(
        sheet.package,
        items=tuple(item for item in sheet.package.items
                    if not (item.artifact_kind == "SINGLE_PART"
                            and item.piece_mark == PLATE_MARK)))
    report = completeness.evaluate_package_completeness(package)
    assert report.verdict == completeness.INCOMPLETE
    assert report.by_requirement(f"parts.{PLATE_MARK}").status == completeness.MISSING
    assert report.by_requirement(
        f"part.plate-detail.{PLATE_MARK}").status == completeness.MISSING


def test_duplicate_part_deliverable_is_incomplete(sheet):
    original = _part(sheet)
    duplicate = dataclasses.replace(
        original,
        drawing_number="STEELSPEC-DUPLICATE",
        filename="STEELSPEC-DUPLICATE.pdf",
        source_filename="duplicate-source.pdf",
        packaged_path=original.packaged_path,
    )
    package = _package_with(
        sheet.package, items=sheet.package.items + (duplicate,))
    report = completeness.evaluate_package_completeness(package)
    assert report.verdict == completeness.INCOMPLETE
    count = report.by_requirement("parts.count")
    assert count.status == completeness.FAILED
    assert "7 part sheet" in count.detail


def test_an_extra_unrequired_connection_is_incomplete(sheet):
    extra = dataclasses.replace(
        _connection(sheet),
        drawing_number="STEELSPEC-EXTRA",
        filename="STEELSPEC-EXTRA.pdf",
        source_filename="EXTRA.pdf",
        connection_id="CONN-EXTRA",
    )
    package = _package_with(
        sheet.package, items=sheet.package.items + (extra,))
    report = completeness.evaluate_package_completeness(package)
    assert report.verdict == completeness.INCOMPLETE
    assert report.by_requirement("connections.count").status == completeness.FAILED
    # The extra artifact's identity is unique; the count is what catches it.
    assert report.by_requirement("identity.unique").status == completeness.SATISFIED


def test_an_extra_unrequired_view_is_incomplete(sheet):
    overall = next(view for view in sheet.package.views
                   if view.source_view == "OVERALL ELEVATION")
    extra = dataclasses.replace(
        overall,
        source_view="SOURCE DETAIL",
        drawing_number="SHEET005-EXTRA",
        filename="SHEET005-EXTRA.pdf",
    )
    package = _package_with(
        sheet.package, views=sheet.package.views + (extra,))
    report = completeness.evaluate_package_completeness(package)
    assert report.verdict == completeness.INCOMPLETE
    assert report.by_requirement("views.count").status == completeness.FAILED
    assert report.by_requirement("identity.unique").status == completeness.SATISFIED


def test_a_generic_detail_for_a_reviewed_hole_bearing_plate_fails(
        sheet, tmp_path):
    record = _record(sheet)
    placed = next(
        member for member in record.pipeline.reviewed_assembly.members
        if member.mark == PLATE_MARK)
    generic = generate_placed_member_fabrication_drawing_pdf(
        placed, tmp_path / "PL008-generic.pdf",
        material="300", revision="A", date=SOURCE_ISSUE_DATE)
    generic_bytes = generic.read_bytes()

    package = _replace_item(
        sheet.package,
        lambda item: item.artifact_kind == "SINGLE_PART"
        and item.piece_mark == PLATE_MARK,
        source_bytes=generic_bytes,
    )
    report = completeness.evaluate_package_completeness(package)
    assert report.verdict == completeness.INCOMPLETE
    check = report.by_requirement(f"part.plate-detail.{PLATE_MARK}")
    assert check.status == completeness.FAILED
    assert "hole pattern" in check.detail or "generic" in check.detail


def test_an_unverified_required_artifact_cannot_satisfy_completeness(sheet):
    package = _replace_item(
        sheet.package,
        lambda item: item.artifact_kind == "SINGLE_PART"
        and item.piece_mark == PLATE_MARK,
        verification_status="FAILED",
    )
    report = completeness.evaluate_package_completeness(package)
    assert report.verdict == completeness.INCOMPLETE
    check = report.by_requirement("verification.required-artifacts")
    assert check.status == completeness.FAILED
    assert "verification" in check.detail.lower()


def test_an_unverified_view_cannot_satisfy_completeness(sheet):
    views = tuple(
        dataclasses.replace(view, status="FAILED")
        if view.source_view == "OVERALL ELEVATION" else view
        for view in sheet.package.views)
    report = completeness.evaluate_package_completeness(
        _package_with(sheet.package, views=views))
    assert report.verdict == completeness.INCOMPLETE
    assert report.by_requirement(
        "view.overall-elevation").status == completeness.FAILED
    assert report.by_requirement(
        "verification.required-artifacts").status == completeness.FAILED


def test_a_connection_member_relationship_mismatch_fails(sheet):
    package = _replace_item(
        sheet.package,
        lambda item: item.artifact_kind is None
        and item.drawing_number == "STEELSPEC-001",
        observed=_replace_observed(
            _connection(sheet), member_b_mark="CL004").observed,
    )
    report = completeness.evaluate_package_completeness(package)
    assert report.verdict == completeness.INCOMPLETE
    check = report.by_requirement("connection.view-a-a")
    assert check.status == completeness.FAILED
    assert "reviewed members" in check.detail


def test_a_revision_mismatch_fails(sheet):
    package = _replace_item(
        sheet.package,
        lambda item: item.artifact_kind == "SINGLE_PART"
        and item.piece_mark == PLATE_MARK,
        observed=_replace_observed(_part(sheet), revision="2").observed,
    )
    report = completeness.evaluate_package_completeness(package)
    assert report.verdict == completeness.INCOMPLETE
    check = report.by_requirement("revision.source")
    assert check.status == completeness.FAILED
    assert "revision '2'" in check.detail
    assert f"REV {SOURCE_REVISION!r}" in check.detail


def test_a_quantity_mismatch_fails(sheet):
    package = _replace_item(
        sheet.package,
        lambda item: item.artifact_kind == "SINGLE_PART"
        and item.piece_mark == PLATE_MARK,
        observed=_replace_observed(_part(sheet), quantity="2").observed,
    )
    report = completeness.evaluate_package_completeness(package)
    assert report.verdict == completeness.INCOMPLETE
    check = report.by_requirement(f"parts.{PLATE_MARK}")
    assert check.status == completeness.FAILED
    assert "quantity" in check.detail


# ======================================================================================
# 3. Revision separation and scope.
# ======================================================================================
def test_rev_a_completeness_does_not_merge_rev_2_or_claim_approval(sheet):
    report = completeness.evaluate_package_completeness(sheet.package)
    assert report.complete is True
    assert report.engineering_approved is False
    assert report.fabrication_ready is False
    assert report.by_requirement("revision.source").status == completeness.SATISFIED
    assert "A" in report.by_requirement("revision.source").detail
    # The Rev 2 PL041 evidence remains a separate recorded issue; this Rev A package
    # completeness gate does not choose it or claim it.
    assert SELBY_SHEET_005_REV_2_ISSUE.revision == "2"
    for item in sheet.package.items:
        text = _flat_item_text(item)
        assert "PL041" not in text
        assert "350" not in text
