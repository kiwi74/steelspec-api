"""SELBY SHEET 005 — GENERATED-DRAWING PARITY GATE TESTS.

WHAT THIS PROVES
================
  * The pinned source bytes, drawing identity, six member rows, source material list (source
    weights and areas), both connection views, notes and package structure are compared.
  * A correct generated value matches the independent source reference.
  * Altered dimensions, hole counts, sections, member marks and material-list values are
    detected with both values reported.
  * Missing fields, missing connection views, missing part sheets and a wrong/absent source
    hash fail closed.
  * A catalogue-derived weight cannot substitute for the source weight: the source field is a
    MISMATCH while the separate catalogue field still matches.
  * Visual items (leader convergence, leader crossing, clipping, source overall/SECTION C-C
    coverage) remain VISUAL_REVIEW/UNVERIFIED; engineering adequacy remains
    ENGINEERING_REVIEW/UNVERIFIED.
  * The existing package and 7AS gates are unchanged.

THE PROJECT IDENTITY
====================
The generated title block states the source's project name, `Selby Square`, and the source's
TEXT LAYER fixes that comparison as a MATCH. The internal fixture identifier `PROJ-7AV-SELBY`
is preserved separately as the title block's PROJECT ID and in the package manifest, so it
remains traceable; the source states no project identifier, so that comparison is
NOT_APPLICABLE rather than a match. With the name matched, the gate's automated text verdict
is PASS and every engineering-content comparison matches.
"""
from __future__ import annotations

import dataclasses
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://parity.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "parity-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.accuracy import selby_sheet_005_parity as parity  # noqa: E402
from app.accuracy.selby_sheet_005 import (  # noqa: E402
    SOURCE_CONNECTION_HOLES,
    SOURCE_CONNECTION_MEMBERS,
    SOURCE_CONNECTION_PLATE_LABELS,
    SOURCE_CONNECTION_PLATES,
    SOURCE_DOCUMENT_SHA256,
    SOURCE_PROJECT_NAME,
    find_source_document,
)
from tests.test_real_world_selby_sheet_005_complete import _7as, _build  # noqa: E402

_SOURCE = find_source_document()
needs_source = pytest.mark.skipif(
    _SOURCE is None, reason="the Selby C1136 FABs.pdf source is not present on this machine")


@pytest.fixture(scope="module")
def sheet(tmp_path_factory):
    return _build(tmp_path_factory.mktemp("parity"))


def _package_texts(sheet):
    texts = {}
    for item in sheet.package.items:
        path = sheet.package_dir / "drawings" / item.filename
        texts[item.filename] = "\n".join(
            page.extract_text() or "" for page in PdfReader(str(path)).pages)
    return texts


def _item(sheet, *, suffix=None, mark=None):
    for item in sheet.package.items:
        if suffix is not None and suffix in (item.source_filename or ""):
            return item
        if mark is not None and item.piece_mark == mark:
            return item
    raise AssertionError(f"no package item for {suffix or mark!r}")


def _report(sheet, texts=None, source_path=_SOURCE):
    return parity.evaluate_parity(
        sheet.package, source_pdf_path=source_path,
        document_texts=texts if texts is not None else _package_texts(sheet))


def _replace(texts, item, old, new):
    changed = dict(texts)
    assert old in changed[item.filename], old
    changed[item.filename] = changed[item.filename].replace(old, new)
    return changed


# ======================================================================================
# 1. The real package, its source identity, and its project identity.
# ======================================================================================
class TestTheRealPackage:
    @needs_source
    def test_source_hash_and_engineering_content_match(self, sheet):
        report = _report(sheet)
        assert report.source_hash_verified is True
        assert report.by_field("source.document_sha256").status == parity.MATCH
        assert report.by_field("source.drawing_number").status == parity.MATCH
        assert report.by_field("source.revision").status == parity.MATCH
        assert report.by_field("source.contract").status == parity.MATCH
        assert report.by_field("source.units").status == parity.MATCH
        assert report.by_field("source.project_name").status == parity.MATCH
        assert report.by_field("source.project_name").source_value == "Selby Square"
        assert report.by_field("source.project_name").generated_value == "Selby Square"
        assert report.by_field("source.project_id").status == parity.NOT_APPLICABLE
        assert report.by_field("source.project_id").generated_value == "PROJ-7AV-SELBY"
        assert report.blocking_failures == ()
        assert report.automated_text_passed is True
        for mark in ("005", "CL004", "PL008", "PL018", "PL025", "PL032"):
            for field in ("mark", "section", "length_mm", "quantity", "grade"):
                assert report.by_field(f"member.{mark}.{field}").status == parity.MATCH, \
                    (mark, field)
        for mark in ("005", "CL004", "PL008", "PL018", "PL025", "PL032"):
            assert report.by_field(f"material_list.{mark}.row").status == parity.MATCH
            assert report.by_field(f"material_list.{mark}.source_weight").status == parity.MATCH
            assert report.by_field(f"material_list.{mark}.catalogue_weight").status == parity.MATCH
        for field in ("total_area", "total_weight", "rounded_area", "rounded_weight",
                      "rounding_note", "repeated_on_both_connection_sheets"):
            assert report.by_field(f"material_list.{field}").status == parity.MATCH, field
        for view in ("VIEW A-A", "VIEW B-B"):
            for field in ("members", "plate", "hole_count", "hole_diameter",
                          "chain_dimensions", "source_label_text"):
                assert report.by_field(f"connection.{view}.{field}").status == parity.MATCH, \
                    (view, field)
            for member in SOURCE_CONNECTION_MEMBERS[view]:
                assert report.by_field(
                    f"connection.{view}.member.{member}.section").status == parity.MATCH
                assert report.by_field(
                    f"connection.{view}.member.{member}.length_mm").status == parity.MATCH
        for field in ("weld", "total_weight", "steel_grade", "source_citation"):
            assert report.by_field(f"notes.{field}").status == parity.MATCH
        for field in ("connection_views", "member_labels", "source_material_list_rows"):
            assert report.by_field(f"presentation.{field}").status == parity.MATCH
        for field in ("connection_drawings", "single_part_sheets", "parent_child_linkage",
                      "source_provenance"):
            assert report.by_field(f"package.{field}").status == parity.MATCH

    @needs_source
    def test_project_identity_matches_and_the_internal_id_is_traceable(self, sheet):
        report = _report(sheet)
        assert report.blocking_failures == ()
        assert report.automated_text_passed is True
        assert report.source_hash_verified is True
        project_name = report.by_field("source.project_name")
        assert project_name.status == parity.MATCH
        assert project_name.source_value == SOURCE_PROJECT_NAME == "Selby Square"
        assert project_name.generated_value == "Selby Square"
        project_id = report.by_field("source.project_id")
        assert project_id.status == parity.NOT_APPLICABLE
        assert project_id.generated_value == "PROJ-7AV-SELBY"
        # The internal identifier is preserved in the title block and the package manifest.
        connection_items = [item for item in sheet.package.items
                            if item.artifact_kind is None]
        assert len(connection_items) == 2
        for item in connection_items:
            observed = dict(item.observed)
            assert observed.get("project_name") == "Selby Square"
            assert observed.get("project_id") == "PROJ-7AV-SELBY"
        text = _package_texts(sheet)[
            _item(sheet, suffix="VIEW-AA").filename]
        for needle in ("PROJECT NAME", "Selby Square", "PROJECT ID", "PROJ-7AV-SELBY"):
            assert needle in text

    @needs_source
    def test_compound_plate_labels_are_present_as_source_notes(self, sheet):
        texts = _package_texts(sheet)
        report = _report(sheet, texts)
        suffixes = {"VIEW A-A": "VIEW-AA", "VIEW B-B": "VIEW-BB"}
        for view in ("VIEW A-A", "VIEW B-B"):
            item = _item(sheet, suffix=suffixes[view])
            text = texts[item.filename]
            for label in SOURCE_CONNECTION_PLATE_LABELS[view]:
                assert label in text, (view, label)
            assert report.by_field(
                f"connection.{view}.source_label_text").status == parity.MATCH
            # The text is present; the label-to-thin-plate association remains visual.
            assert report.by_field(
                f"connection.{view}.source_label").status == parity.UNVERIFIED

    @needs_source
    def test_visual_and_engineering_items_remain_unverified(self, sheet):
        report = _report(sheet)
        for field in (
            "presentation.label_geometry",
            "presentation.pl018_pl032_leader_convergence",
            "presentation.aa_leader_crossing",
            "presentation.clipping_or_obscured_annotations",
            "connection.VIEW A-A.source_label",
            "connection.VIEW B-B.source_label",
        ):
            result = report.by_field(field)
            assert result.category == parity.VISUAL_REVIEW
            assert result.status == parity.UNVERIFIED
        coverage = report.by_field("presentation.source_overall_elevation_section_c_c")
        assert coverage.category == parity.VISUAL_REVIEW
        assert coverage.status == parity.MATCH
        for field in ("assembly.overall.component_placement",
                      "section.cc.component_geometry"):
            result = report.by_field(field)
            assert result.category == parity.VISUAL_REVIEW
            assert result.status == parity.UNVERIFIED
        assert report.by_field("engineering.adequacy").category == parity.ENGINEERING_REVIEW
        assert report.by_field("engineering.adequacy").status == parity.UNVERIFIED
        assert report.visual_review_required is True
        assert report.engineering_review_required is True

    @needs_source
    def test_an_unrelated_project_name_still_fails_parity(self, sheet):
        texts = _package_texts(sheet)
        item = _item(sheet, suffix="VIEW-AA")
        texts = _replace(texts, item, "PROJECT NAME\nSelby Square\n",
                         "PROJECT NAME\nAnother Project\n")
        report = _report(sheet, texts)
        result = report.by_field("source.project_name")
        assert result.status == parity.MISMATCH
        assert result.source_value == "Selby Square"
        assert result.generated_value == "Another Project"
        assert report.automated_text_passed is False

    @needs_source
    def test_a_missing_project_name_fails_closed(self, sheet):
        texts = _package_texts(sheet)
        item = _item(sheet, suffix="VIEW-AA")
        texts = _replace(texts, item, "PROJECT NAME\nSelby Square\n", "")
        report = _report(sheet, texts)
        assert report.by_field("source.project_name").status == parity.MISSING
        assert report.automated_text_passed is False

    @needs_source
    def test_the_assembly_and_section_views_are_present_and_match(self, sheet):
        report = _report(sheet)
        for field in (
            "assembly.overall.present", "assembly.overall.member_identity",
            "assembly.overall.overall_dimension", "assembly.overall.ns_fittings",
            "assembly.overall.fs_fittings", "assembly.overall.plate_labels",
            "assembly.overall.source_provenance", "assembly.overall.parent_assembly",
            "section.cc.present", "section.cc.plate_stack",
            "section.cc.near_far_orientation", "section.cc.source_provenance",
            "section.cc.parent_assembly",
        ):
            assert report.by_field(field).status == parity.MATCH, field
        assert [view.drawing_number for view in sheet.package.views] == [
            "SHEET005-OVERALL", "SHEET005-SECTION-CC"]
        assert [view.source_view for view in sheet.package.views] == [
            "OVERALL ELEVATION", "SECTION C-C"]
        assert all(view.parent_assembly == "SHEET-005" for view in sheet.package.views)
        assert all(view.source_document_sha256 == SOURCE_DOCUMENT_SHA256
                   for view in sheet.package.views)
        assert all(view.status == "VERIFIED" for view in sheet.package.views)
        assert sheet.package.summary.total_views == 2
        manifest = json.loads(
            (sheet.package_dir / "project-manifest.json").read_text())
        assert len(manifest["views"]) == 2
        for entry in manifest["views"]:
            assert entry["source_document_sha256"] == SOURCE_DOCUMENT_SHA256
            assert entry["parent_assembly"] == "SHEET-005"

    @needs_source
    def test_a_missing_assembly_view_is_detected_and_blocks_package(self, sheet):
        # Parity: remove the section view from the package record.
        broken = dataclasses.replace(
            sheet.package,
            views=tuple(v for v in sheet.package.views
                        if v.source_view != "SECTION C-C"))
        report = parity.evaluate_parity(
            broken, source_pdf_path=_SOURCE, document_texts=_package_texts(sheet))
        assert report.by_field("section.cc.present").status == parity.MISSING
        assert report.by_field(
            "presentation.source_overall_elevation_section_c_c").status == parity.MISSING
        assert report.automated_text_passed is False

        # Package: a required view missing -> BLOCKED, never READY.
        from pathlib import Path
        import tempfile
        out = Path(tempfile.mkdtemp()) / "package-without-section"
        blocked = __import__(
            "app.cad_engine.fabrication_package", fromlist=["build_fabrication_package"]
        ).build_fabrication_package(
            sheet.acceptance, output_dir=out,
            views=tuple(v for v in sheet.package.views if v.source_view != "SECTION C-C"),
            required_views=("OVERALL ELEVATION", "SECTION C-C"))
        assert blocked.status == "BLOCKED"
        assert any("SECTION C-C" in issue.detail for issue in blocked.issues)
        assert not (out / "project-manifest.json").exists()

    @needs_source
    def test_the_package_and_7as_are_unchanged(self, sheet):
        before = (sheet.package.manifest, tuple(
            (item.filename, item.artifact_sha256) for item in sheet.package.items))
        _report(sheet)
        after = (sheet.package.manifest, tuple(
            (item.filename, item.artifact_sha256) for item in sheet.package.items))
        assert before == after
        assert sheet.package.status == "READY"
        assert _7as(sheet).status == "ACCEPTED"

    @needs_source
    def test_pl018_section_representation_is_unverified_from_the_source(self, sheet):
        """MILESTONE 6A — SECTION C-C shows PL018 edge-on and dimensions no hole spacing.

        The explicit 2 X 18 layout is VIEW B-B evidence only. The generated section must
        state that boundary, keep its single-circle presentation, and must not turn the
        visual item into a text-parity failure.
        """
        report = _report(sheet)
        result = report.by_field("section.cc.pl018_representation")
        assert result is not None
        assert result.category == parity.VISUAL_REVIEW
        assert result.status == parity.UNVERIFIED
        for needle in ("edge-on", "VIEW B-B", "96|140|62", "31|129",
                       "fabricated second hole"):
            assert needle in result.detail, needle
        assert report.automated_text_passed is True

        section = next(v for v in sheet.package.views if v.source_view == "SECTION C-C")
        text = " ".join((parity._view_text(section) or "").split())
        assert "PL018 SECTION REPRESENTATION: UNVERIFIED" in text
        assert "96|140|62" in text and "31|129" in text
        assert "EDGE-ON" in text


# ======================================================================================
# 2. Altered generated values are detected.
# ======================================================================================
class TestAlteredValues:
    @needs_source
    def test_altered_plate_thickness_is_detected(self, sheet):
        texts = _package_texts(sheet)
        item = _item(sheet, suffix="VIEW-AA")
        texts = _replace(texts, item, "PLATE: 180 × 340 × 20 mm",
                         "PLATE: 180 × 340 × 25 mm")
        result = _report(sheet, texts).by_field("connection.VIEW A-A.plate")
        assert result.status == parity.MISMATCH
        assert result.source_value == SOURCE_CONNECTION_PLATES["VIEW A-A"]
        assert result.generated_value == (180.0, 340.0, 25.0)
        assert "plate" in result.detail.lower()

    @needs_source
    def test_altered_hole_count_is_detected(self, sheet):
        texts = _package_texts(sheet)
        item = _item(sheet, suffix="VIEW-AA")
        texts = _replace(texts, item, "HOLES: 4 × Ø22", "HOLES: 5 × Ø22")
        result = _report(sheet, texts).by_field("connection.VIEW A-A.hole_count")
        assert result.status == parity.MISMATCH
        assert result.source_value == SOURCE_CONNECTION_HOLES["VIEW A-A"][0] == 4
        assert result.generated_value == 5

    @needs_source
    def test_altered_member_section_is_detected(self, sheet):
        texts = _package_texts(sheet)
        item = _item(sheet, mark="PL008")
        texts = _replace(texts, item, "180X20FL", "180X20PL")
        result = _report(sheet, texts).by_field("member.PL008.section")
        assert result.status == parity.MISMATCH
        assert result.source_value == "180X20FL"
        assert result.generated_value == "180X20PL"

    @needs_source
    def test_altered_member_mark_is_detected(self, sheet):
        texts = _package_texts(sheet)
        item = _item(sheet, mark="PL018")
        texts = _replace(texts, item, "PL018", "PL019")
        result = _report(sheet, texts).by_field("member.PL018.mark")
        assert result.status == parity.MISMATCH
        assert result.source_value == "PL018"
        assert result.generated_value == "PL019"

    @needs_source
    def test_altered_material_list_area_is_detected(self, sheet):
        texts = _package_texts(sheet)
        item = _item(sheet, suffix="VIEW-AA")
        old = "PL018\n160X10PL\n300\n298\n1\n0.10\n3.4\n3.8"
        new = "PL018\n160X10PL\n300\n298\n1\n0.20\n3.4\n3.8"
        texts = _replace(texts, item, old, new)
        result = _report(sheet, texts).by_field("material_list.PL018.row")
        assert result.status == parity.MISMATCH
        assert "area" in result.detail.lower()

    @needs_source
    def test_catalogue_value_cannot_substitute_for_the_source_weight(self, sheet):
        texts = _package_texts(sheet)
        item = _item(sheet, suffix="VIEW-AA")
        # PL018: source 3.4, catalogue 3.8. Put the catalogue value in the SOURCE column.
        old = "PL018\n160X10PL\n300\n298\n1\n0.10\n3.4\n3.8"
        new = "PL018\n160X10PL\n300\n298\n1\n0.10\n3.8\n3.8"
        texts = _replace(texts, item, old, new)
        report = _report(sheet, texts)
        source = report.by_field("material_list.PL018.source_weight")
        catalogue = report.by_field("material_list.PL018.catalogue_weight")
        assert source.status == parity.MISMATCH
        assert source.source_value == 3.4 and source.generated_value == "3.8"
        assert catalogue.status == parity.MATCH          # the catalogue column is still right

    @needs_source
    def test_a_missing_pattern_is_detected(self, sheet):
        texts = _package_texts(sheet)
        item = _item(sheet, suffix="VIEW-AA")
        texts = _replace(texts, item, "PATTERN: 90 H × 170 V\n", "")
        report = _report(sheet, texts)
        assert report.by_field("connection.VIEW A-A.pattern.H").status == parity.MISSING
        assert report.by_field("connection.VIEW A-A.pattern.V").status == parity.MISSING


# ======================================================================================
# 3. Missing structure and bad source identity fail closed.
# ======================================================================================
class TestFailClosed:
    @needs_source
    def test_a_missing_connection_view_is_detected(self, sheet):
        items = tuple(item for item in sheet.package.items
                      if not (item.artifact_kind is None
                              and "VIEW-AA" in item.source_filename))
        broken = dataclasses.replace(sheet.package, items=items)
        report = parity.evaluate_parity(
            broken, source_pdf_path=_SOURCE, document_texts=_package_texts(sheet))
        assert report.by_field("connection.VIEW A-A.members").status == parity.MISSING
        assert report.by_field("presentation.connection_views").status == parity.MISSING
        assert report.by_field("package.connection_drawings").status == parity.MISSING
        assert report.automated_text_passed is False

    @needs_source
    def test_a_missing_part_sheet_is_detected(self, sheet):
        items = tuple(item for item in sheet.package.items
                      if not (item.artifact_kind == "SINGLE_PART"
                              and item.piece_mark == "PL008"))
        broken = dataclasses.replace(sheet.package, items=items)
        report = parity.evaluate_parity(
            broken, source_pdf_path=_SOURCE, document_texts=_package_texts(sheet))
        assert report.by_field("member.PL008.mark").status == parity.MISSING
        assert report.by_field("presentation.part_sheets").status == parity.MISSING
        assert report.by_field("package.single_part_sheets").status == parity.MISSING
        assert report.automated_text_passed is False

    def test_a_wrong_source_hash_fails_closed(self, sheet, tmp_path):
        wrong = tmp_path / "wrong.pdf"
        wrong.write_bytes(b"not the pinned source")
        report = _report(sheet, source_path=wrong)
        assert report.source_hash_verified is False
        assert report.by_field("source.document_sha256").status == parity.MISMATCH
        assert report.automated_text_passed is False

    def test_an_absent_source_fails_closed(self, sheet, tmp_path):
        report = _report(sheet, source_path=tmp_path / "missing.pdf")
        assert report.source_hash_verified is False
        assert report.by_field("source.document_sha256").status == parity.MISMATCH
        assert report.automated_text_passed is False

    @needs_source
    def test_a_mismatch_reports_both_values(self, sheet):
        texts = _package_texts(sheet)
        item = _item(sheet, suffix="VIEW-AA")
        texts = _replace(texts, item, "PLATE: 180 × 340 × 20 mm",
                         "PLATE: 180 × 340 × 25 mm")
        result = _report(sheet, texts).by_field("connection.VIEW A-A.plate")
        assert result.source_value == (180.0, 340.0, 20.0)
        assert result.generated_value == (180.0, 340.0, 25.0)
        assert result.source_citation
        assert result.detail
