"""MILESTONE 20 — CL004 HOLE EVIDENCE AND DETAIL REQUIREMENT.

The source page-5 CL004 detail draws two Ø18 holes in the cleat itself on a 165 x 90 leg
face, with 38|90|37 along the 165 length and 45|45 across the 90 leg (hole line on the leg
centreline). The current reviewed model assigns the connection's 4 x 22 pattern to PL008
and carries no CL004 hole decision/geometry; the source does not establish how the face maps
onto the angle's two legs, a datum/end orientation for the asymmetric 38|37 chain, or the
CL004-to-PL008 attachment offset/orientation.

The package therefore records the CL004 evidence on the A-A connection drawing and keeps the
CL004 part sheet generic; it does not fabricate a hole-bearing CL004 part detail. The
completeness gate makes this visible rather than silently treating CL004 as verified for a
hole requirement that is not established.
"""
from __future__ import annotations

import dataclasses
import os
from io import BytesIO

os.environ.setdefault("SUPABASE_URL", "https://m20-cl004.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m20-cl004-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.accuracy import selby_sheet_005_package as completeness  # noqa: E402
from app.accuracy.selby_sheet_005 import (  # noqa: E402
    SOURCE_CL004_HOLE_EVIDENCE,
    SOURCE_CONNECTION_MEMBERS,
    SOURCE_CONNECTION_PLATE_LABELS,
)
from app.cad_engine.exception_resolution import (  # noqa: E402
    TASK_PROVIDE_HOLE_DIAMETER,
    TASK_PROVIDE_PLATE,
)
from app.drawing_generator.selby_005_relationships import (  # noqa: E402
    A_A_RELATIONSHIP,
)
from tests.test_real_world_selby_sheet_005_complete import _build  # noqa: E402

PLATE_MARK = "PL008"
CL004 = "CL004"


@pytest.fixture(scope="module")
def sheet(tmp_path_factory):
    return _build(tmp_path_factory.mktemp("m20-cl004"))


def _item(sheet, mark):
    return next(
        item for item in sheet.package.items
        if item.artifact_kind == "SINGLE_PART" and item.piece_mark == mark)


def _connection(sheet, drawing_number):
    return next(
        item for item in sheet.package.items
        if item.artifact_kind is None and item.drawing_number == drawing_number)


def _flat_item_text(item) -> str:
    text = "\n".join(
        page.extract_text() or ""
        for page in PdfReader(BytesIO(item.source_bytes)).pages)
    return " ".join(text.split())


def _package_with(package, **changes):
    return dataclasses.replace(package, **changes)


def _replace_item(package, predicate, **changes):
    return _package_with(
        package,
        items=tuple(
            dataclasses.replace(item, **changes) if predicate(item) else item
            for item in package.items))


# ======================================================================================
# 1. Source evidence.
# ======================================================================================
def test_source_cl004_detail_evidence_is_explicit():
    evidence = SOURCE_CL004_HOLE_EVIDENCE
    assert evidence["mark"] == CL004
    assert evidence["section"] == "90X10EA"
    assert evidence["length_mm"] == 165
    assert evidence["hole_count"] == 2
    assert evidence["hole_diameter_mm"] == 18.0
    assert evidence["chain_along_length_mm"] == (38.0, 90.0, 37.0)
    assert evidence["chain_across_mm"] == (45.0, 45.0)
    assert evidence["across_overall_mm"] == 90.0
    assert evidence["face_view_mm"] == (165.0, 90.0)
    assert "page 5" in evidence["citation"]
    assert "2 X 18" in evidence["citation"]
    assert "38|90|37" in evidence["citation"]
    assert "45|45" in evidence["citation"]
    assert any("mapping" in item for item in evidence["unresolved"])
    assert any("datum" in item for item in evidence["unresolved"])
    assert any("NOT DIMENSIONED" in item for item in evidence["unresolved"])

    assert CL004 in SOURCE_CONNECTION_MEMBERS["VIEW A-A"]
    assert any(CL004 in label for label in SOURCE_CONNECTION_PLATE_LABELS["VIEW A-A"])


def test_relationship_panel_carries_the_established_evidence():
    assert any("CL004" in hole and "2 x 18" in hole
               for hole in A_A_RELATIONSHIP.holes)
    assert any("CL004" in dimension and "38|90|37" in dimension
               for dimension in A_A_RELATIONSHIP.dimensions)
    assert any("centre of the 90 leg" in dimension
               for dimension in A_A_RELATIONSHIP.dimensions)
    assert any("ATTACHMENT OFFSET" in item or "NOT DIMENSIONED" in item
               for item in A_A_RELATIONSHIP.unresolved)


def test_a_a_connection_drawing_carries_cl004_evidence_and_unresolved_marker(sheet):
    text = _flat_item_text(_connection(sheet, "STEELSPEC-001"))
    assert CL004 in text
    assert "2 x 18" in text
    assert "38|90|37" in text
    assert "UNVERIFIED" in text


# ======================================================================================
# 2. Requirement conclusion and part-sheet state.
# ======================================================================================
def test_cl004_part_is_not_presented_as_a_hole_bearing_detail(sheet):
    text = _flat_item_text(_item(sheet, CL004))
    assert "PLATE:" not in text
    assert "HOLES:" not in text
    assert "PATTERN:" not in text

    report = completeness.evaluate_package_completeness(sheet.package)
    assert report.verdict == completeness.COMPLETE  # required view set only
    cl004_check = report.by_requirement("connection.a-a.cl004-holes")
    assert cl004_check is not None and cl004_check.status == completeness.SATISFIED
    assert report.by_requirement(f"part.plate-detail.{CL004}") is None
    assert any(CL004 in item and "2 x Ø18" in item
               for item in report.unverified_items)
    assert any(CL004 in item and "45|45" in item
               for item in report.unverified_items)
    assert report.engineering_approved is False
    assert report.fabrication_ready is False


def test_cl004_hole_evidence_gate_fails_when_the_a_a_connection_lacks_it(sheet):
    b_b_bytes = _connection(sheet, "STEELSPEC-002").source_bytes
    package = _replace_item(
        sheet.package,
        lambda item: item.artifact_kind is None
        and item.drawing_number == "STEELSPEC-001",
        source_bytes=b_b_bytes,
    )
    report = completeness.evaluate_package_completeness(package)
    assert report.verdict == completeness.INCOMPLETE
    check = report.by_requirement("connection.a-a.cl004-holes")
    assert check.status == completeness.FAILED
    assert "38|90|37" in check.detail


# ======================================================================================
# 3. Ownership and unchanged PL008/PL018 geometry.
# ======================================================================================
def test_reviewed_hole_ownership_is_still_pl008_not_cl004(sheet):
    connection = _connection(sheet, "STEELSPEC-001")
    decisions = {
        decision["task_type"]: decision.get("answer")
        for decision in dict(connection.audit).get("human_decisions", ())
    }
    plate = decisions[TASK_PROVIDE_PLATE]
    holes = decisions[TASK_PROVIDE_HOLE_DIAMETER]
    assert plate["plate_mark"] == PLATE_MARK
    assert plate["hole_pattern_owner_mark"] == PLATE_MARK
    assert holes["quantity"] == 4
    assert holes["diameter_mm"] == 22.0
    # CL004's source 2 x 18 is not transferred into PL008's reviewed hole answer.
    assert plate["plate_mark"] != CL004


def test_pl008_and_pl018_holes_are_unchanged_and_sheet_008_note_is_absent(sheet):
    pl008 = _flat_item_text(_item(sheet, PLATE_MARK))
    pl018 = _flat_item_text(_item(sheet, "PL018"))
    assert "4 × Ø22" in pl008 and "PATTERN: 90 H × 170 V" in pl008
    assert "2 × Ø18" in pl018 and "PATTERN: 140 V" in pl018
    assert "PLATE: 180 × 340 × 20 mm" in pl008
    assert "PLATE: 160 × 298 × 10 mm" in pl018

    all_text = " ".join(
        _flat_item_text(item) for item in sheet.package.items)
    assert "ALL HOLES" not in all_text.upper()
    assert "18 mm" not in all_text
    assert "PL041" not in all_text
    assert "350" not in all_text
