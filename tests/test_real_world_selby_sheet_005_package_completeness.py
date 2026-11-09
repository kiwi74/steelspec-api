"""SELBY SHEET 005 — PACKAGE-LEVEL COMPLETENESS REGRESSION TESTS.

These tests pin the distinction the milestone exists to make:

    package completeness  ≠  text parity  ≠  7AR readiness  ≠  7AS acceptance
                          ≠  engineering approval  ≠  fabrication readiness

The real package is COMPLETE. Removing a required view, breaking an identity, a parent
linkage or provenance makes it INCOMPLETE — and the tests prove that 7AS can still accept
the reduced artifact set, so acceptance is never mistaken for completeness.
"""
from __future__ import annotations

import dataclasses
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://package-completeness.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "package-completeness-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.accuracy import selby_sheet_005_package as completeness  # noqa: E402
from tests.test_real_world_selby_sheet_005_complete import _7as, _build  # noqa: E402
from tests.test_real_world_selby_sheet_005_parity import _report as _parity_report  # noqa: E402


@pytest.fixture(scope="module")
def sheet(tmp_path_factory):
    return _build(tmp_path_factory.mktemp("package-completeness"))


def _package_with(package, **changes):
    return dataclasses.replace(package, **changes)


def _sheet_with(sheet, package):
    return dataclasses.replace(sheet, package=package)


def _replace_view(package, source_view, **changes):
    views = tuple(dataclasses.replace(view, **changes)
                  if view.source_view == source_view else view
                  for view in package.views)
    return _package_with(package, views=views)


def test_the_real_package_is_complete_and_every_requirement_is_satisfied(sheet):
    report = completeness.evaluate_package_completeness(sheet.package)
    assert report.verdict == completeness.COMPLETE
    assert report.complete is True
    assert report.unsatisfied == ()
    assert report.by_requirement("package.status").status == completeness.SATISFIED
    assert report.by_requirement("identity.unique").status == completeness.SATISFIED
    for requirement in (
        "views.count", "view.overall-elevation", "view.section-c-c",
        "connections.count", "connection.view-a-a", "connection.view-b-b",
        "connection.a-a.cl004-holes",
        "parts.005", "parts.CL004", "parts.PL008",
        "parts.PL018", "parts.PL025", "parts.PL032",
        "part.plate-detail.PL008", "part.plate-detail.PL018",
        "material-list.source-rows", "material-list.source-totals",
        "notes.general", "labels.compound-plates",
        "classification.pl018-section",
        "verification.required-artifacts", "revision.source",
    ):
        check = report.by_requirement(requirement)
        assert check is not None, requirement
        assert check.status == completeness.SATISFIED, (requirement, check.detail)


def test_completeness_is_not_engineering_or_fabrication_approval(sheet):
    report = completeness.evaluate_package_completeness(sheet.package)
    assert report.engineering_approved is False
    assert report.fabrication_ready is False
    assert any("PL018" in item for item in report.unverified_items)
    projected = report.as_dict()
    assert projected["engineering_approved"] is False
    assert projected["fabrication_ready"] is False


def test_a_missing_section_view_is_incomplete_although_7as_accepts(sheet):
    package = _package_with(
        sheet.package,
        views=tuple(view for view in sheet.package.views
                    if view.source_view != "SECTION C-C"))
    report = completeness.evaluate_package_completeness(package)
    assert report.verdict == completeness.INCOMPLETE
    assert report.by_requirement("view.section-c-c").status == completeness.MISSING
    assert report.by_requirement("classification.pl018-section").status == completeness.FAILED
    # 7AS evaluates the package's drawing ITEMS; it does not know this required view is
    # absent. Acceptance therefore cannot stand in for completeness.
    assert _7as(_sheet_with(sheet, package)).status == "ACCEPTED"


def test_a_missing_connection_view_is_incomplete(sheet):
    items = tuple(
        item for item in sheet.package.items
        if not (item.artifact_kind is None
                and "VIEW-BB" in f"{item.connection_id} {item.source_filename}".upper()))
    report = completeness.evaluate_package_completeness(_package_with(sheet.package, items=items))
    assert report.verdict == completeness.INCOMPLETE
    assert report.by_requirement("connection.view-b-b").status == completeness.MISSING


def test_a_missing_part_sheet_is_incomplete(sheet):
    items = tuple(item for item in sheet.package.items
                  if not (item.artifact_kind == "SINGLE_PART"
                          and (item.piece_mark or "").upper() == "PL018"))
    report = completeness.evaluate_package_completeness(_package_with(sheet.package, items=items))
    assert report.verdict == completeness.INCOMPLETE
    assert report.by_requirement("parts.PL018").status == completeness.MISSING
    assert report.by_requirement("parts.count").status == completeness.FAILED


def test_a_duplicate_view_identity_is_incomplete_even_when_text_parity_passes(sheet):
    overall = next(view for view in sheet.package.views
                   if view.source_view == "OVERALL ELEVATION")
    duplicate = dataclasses.replace(overall, source_view="SOURCE DETAIL")
    package = _package_with(sheet.package, views=sheet.package.views + (duplicate,))
    report = completeness.evaluate_package_completeness(package)
    assert report.verdict == completeness.INCOMPLETE
    identity = report.by_requirement("identity.unique")
    assert identity.status == completeness.FAILED
    assert "duplicate drawing number" in identity.detail
    # Text parity does not check identity uniqueness, so it still passes on this record.
    assert _parity_report(_sheet_with(sheet, package)).automated_text_passed is True
    assert _7as(_sheet_with(sheet, package)).status == "ACCEPTED"


def test_an_incorrect_parent_assembly_is_incomplete(sheet):
    package = _replace_view(sheet.package, "SECTION C-C",
                            parent_assembly="SHEET-999")
    report = completeness.evaluate_package_completeness(package)
    assert report.verdict == completeness.INCOMPLETE
    check = report.by_requirement("view.section-c-c")
    assert check.status == completeness.FAILED
    assert "SHEET-999" in check.detail


def test_a_part_linked_to_an_unknown_connection_is_incomplete(sheet):
    pl018 = next(item for item in sheet.package.items
                 if item.artifact_kind == "SINGLE_PART"
                 and (item.piece_mark or "").upper() == "PL018")
    items = tuple(
        dataclasses.replace(item, connection_id="CONN-NOT-A-REQUIRED-VIEW")
        if item is pl018 else item
        for item in sheet.package.items)
    report = completeness.evaluate_package_completeness(_package_with(sheet.package, items=items))
    assert report.verdict == completeness.INCOMPLETE
    check = report.by_requirement("parts.PL018")
    assert check.status == completeness.FAILED
    assert "parent connection" in check.detail


def test_missing_view_provenance_is_incomplete(sheet):
    package = _replace_view(sheet.package, "SECTION C-C",
                            source_document_sha256="")
    report = completeness.evaluate_package_completeness(package)
    assert report.verdict == completeness.INCOMPLETE
    check = report.by_requirement("view.section-c-c")
    assert check.status == completeness.FAILED
    assert "pinned source SHA-256" in check.detail
