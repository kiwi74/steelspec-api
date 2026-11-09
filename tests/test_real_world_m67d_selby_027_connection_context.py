"""M67D — SELBY 027X / PL008: THE ASSEMBLY-LEVEL CONNECTION CONTEXT, AND ITS LIMITS.

WHAT THIS FILE PROVES
=====================
  * The pinned C1136 assembly set (`ASMs.pdf`, A001 page 1) explicitly lists `027X` and
    `PL008` qty 4 — so page 27's two PL008 occurrences are traceable to assembly A001.
  * The EXISTING explicit-only assembly path reads that transcription: `assembly_schedule`
    reports 027X and PL008 as EXPLICIT members of A001. Its COMPLETE verdict is the schedule's
    own, not an approval.
  * Page 27 requires 2 PL008 and page 28's 028X requires 2; 2 + 2 = A001's 4. That is
    corroboration, not proof of which plates belong to 027X.
  * The A001 sheet does NOT assign a plate to a member, name a mating member, show a mating
    face or hole interface, fix a coordinate frame, or locate the weld. Every one of those
    remains UNRESOLVED on the relationship record.
  * The page-27 component output and every connection status are unchanged: the ledger still
    reports 52 connections, all REVIEW, 0 AUTO.

WHAT IS DELIBERATELY NOT PROVEN
===============================
No mating member, plate/member face, bolted interface, occurrence-to-end mapping, coordinate
frame or weld extent is established. A001 is FOR APPROVAL, and this file claims no connection
package, no engineering approval and no fabrication readiness.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m67d-selby.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m67d-selby-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.accuracy import selby_assembly_a001 as evidence  # noqa: E402
from app.accuracy import selby_sheet_027  # noqa: E402
from app.accuracy import selby_sheet_027_plate as page_27_artifact  # noqa: E402
from app.cad_engine.project_package_ledger import build_project_package_ledger  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
CAPTURE_DIR = REPO / "tests" / "data"
CAPTURE_FILES = (
    "selby_square_page_extractions.json",
    "selby_square_pages_6_10_extractions.json",
    "selby_square_pages_11_15_extractions.json",
    "selby_square_pages_16_20_extractions.json",
    "selby_square_pages_21_25_extractions.json",
    "selby_square_pages_26_30_extractions.json",
    "selby_square_pages_31_32_extractions.json",
)

needs_assembly_source = pytest.mark.skipif(
    evidence.find_source_document() is None,
    reason="the pinned Selby C1136 assembly set is not present in this workspace",
)


def _pages():
    pages: list[dict] = []
    for name in CAPTURE_FILES:
        pages.extend(json.loads((CAPTURE_DIR / name).read_text()))
    pages.sort(key=lambda page: page["page_number"])
    return pages


def _ledger():
    return build_project_package_ledger(
        _pages(),
        project_id="SELBY-C1136",
        source_drawing_id="selby-c1136-fabs",
        drawing_set_page_count=32,
    )


# ======================================================================================
# 1. The assembly source and its explicit membership statement.
# ======================================================================================
@needs_assembly_source
def test_the_a001_source_is_the_pinned_assembly_set():
    path = evidence.find_source_document()
    assert evidence.verify_source_document(path) == evidence.SOURCE_DOCUMENT_SHA256
    assert evidence.SOURCE_DOCUMENT_SHA256 == (
        "9db426ee90fd4910387f948049db5b6007d237a6bc5589e07ff08656411a3152")
    assert len(PdfReader(str(path)).pages) == 6
    assert (evidence.SOURCE_DRAWING_NUMBER, evidence.SOURCE_REVISION,
            evidence.SOURCE_PAGE_NUMBER) == ("A001", "A", 1)
    assert evidence.SOURCE_ISSUE_STATUS == "FOR_APPROVAL"
    assert evidence.SOURCE_ISSUE_DATE.isoformat() == "2018-10-10"


def test_a001_material_list_explicitly_places_027x_and_pl008():
    assert evidence.A001_MEMBER_MARKS == (
        "016X", "024X", "027X", "028X", "029X", "PL008",
        "PL009", "PL010", "PL011", "PL012", "PL022")
    rows = {row[0]: row for row in evidence.A001_ROWS}
    assert rows["027X"][:7] == ("027X", "310UB40", "300", 2045, 1, 2.58, 82.6)
    assert rows["PL008"][:7] == ("PL008", "180X20FL", "300", 340, 4, 0.57, 38.4)
    assert evidence.A001_PL008_QUANTITY == 4
    assert evidence.PAGE_28_PL008_QUANTITY == 2


@needs_assembly_source
def test_the_a001_sheet_prints_no_plate_or_member_tag_at_the_ends():
    text = " ".join(
        (PdfReader(str(evidence.find_source_document())).pages[0].extract_text() or "").split())
    # The only PL008 reference is the material-list row; the drawing prints no plate label,
    # FAR/NEA side, or bolt callout that would assign a plate to a member or a face.
    assert "PL008-" not in text
    assert "FAR" not in text and "NEA" not in text
    assert "M20" not in text and "M16" not in text


# ======================================================================================
# 2. The existing assembly path reads the transcription — and claims no more.
# ======================================================================================
def test_the_existing_schedule_resolves_027x_membership():
    schedule = evidence.a001_schedule()
    assert schedule.assembly_reference == "A001"
    assert schedule.state == "COMPLETE"
    assert len(schedule.rows) == 11
    by_mark = {row.mark: row for row in schedule.rows}
    assert by_mark["027X"].membership_state == "EXPLICIT"
    assert by_mark["027X"].membership_reason == "EXPLICIT_SOURCE_STATEMENT"
    assert by_mark["027X"].section == "310UB40"
    assert by_mark["027X"].length_mm == 2045
    assert by_mark["027X"].quantity == 1
    assert by_mark["PL008"].membership_state == "EXPLICIT"
    assert by_mark["PL008"].quantity == 4
    assert all(row.placed for row in schedule.rows)

    # A single PL008 row of quantity 4 — the schedule does not split it into plate/member
    # assignments, because the source does not.
    assert [row.mark for row in schedule.rows].count("PL008") == 1


def test_the_relationship_is_assembly_membership_not_a_mating_face():
    relationship = evidence.page_27_assembly_relationship()
    assert relationship.assembly_reference == "A001"
    assert relationship.member_mark == "027X"
    assert relationship.member_in_assembly is True
    assert relationship.member_quantity_in_assembly == 1
    assert relationship.pl008_quantity_in_assembly == 4
    assert relationship.page_27_pl008_quantity == 2
    assert relationship.page_28_pl008_quantity == 2
    assert relationship.quantity_corroborated is True
    assert relationship.page_27_connection_members == ("027X", "PL008")
    assert relationship.page_27_detail_references == ("VIEW A-A", "VIEW B-B")

    # Every connection-interface fact remains explicitly unresolved.
    assert relationship.plate_to_member_assignment == "UNRESOLVED"
    assert relationship.mating_member_face == "UNRESOLVED"
    assert relationship.mating_hole_evidence == "UNRESOLVED"
    assert relationship.occurrence_mapping == "UNRESOLVED"
    assert relationship.coordinate_frame == "UNRESOLVED"
    assert relationship.weld_extent == "UNRESOLVED"

    # The relationship record names no mating member mark.
    for line in relationship.evidence:
        assert "PL008-" not in line
        assert "FAR" not in line and "NEA" not in line


def test_a001_notes_agree_with_the_page_27_diameter():
    assert "ALL HOLES Ø22 mm UNO" in evidence.A001_NOTES
    assert selby_sheet_027.HOLE_DIAMETER_MM == 22.0
    # Page 27 itself still has no general hole note; A001 is a separate assembly-level source.
    assert selby_sheet_027.GENERAL_HOLE_NOTE_ABSENT
    assert "ALL HOLES" not in " ".join(selby_sheet_027.GENERAL_NOTES)


def test_the_a001_weight_rounding_difference_is_preserved():
    assert evidence.A001_STATED_TOTAL_WEIGHT_KG == 801.2
    assert evidence.A001_ROW_SUM_WEIGHT_KG == 801.0
    assert "-0.2 kg" in evidence.A001_TOTAL_ROUNDING_NOTE
    assert evidence.A001_STATED_TOTAL_AREA_M2 == evidence.A001_ROW_SUM_AREA_M2 == 24.59


@pytest.mark.skipif(
    selby_sheet_027.find_source_document() is None,
    reason="the pinned Selby C1136 FAB set is not present in this workspace")
def test_page_28_quantity_corroboration_is_quoted_from_the_pinned_sheet():
    path = selby_sheet_027.find_source_document()
    text = " ".join(
        (PdfReader(str(path)).pages[27].extract_text() or "").split())
    assert "PL008 180X20FL 300 340 2 0.29 19.2" in text
    assert "PL008 180X20FL 300 340 2 0.29 19.2" in evidence.PAGE_28_CITATION


def test_a_wrong_assembly_source_is_refused(tmp_path):
    impostor = tmp_path / "not-the-assembly-set.pdf"
    impostor.write_bytes(b"%PDF-1.4 not the reviewed assembly set")
    with pytest.raises(ValueError, match="hashes"):
        evidence.verify_source_document(impostor)


# ======================================================================================
# 3. Nothing downstream changed: the page-27 output and every connection status.
# ======================================================================================
def test_the_page_27_component_output_is_still_verified(tmp_path):
    path = page_27_artifact.build_page_27_plate_component_sheet(tmp_path / "PL008-page-027.pdf")
    verification = page_27_artifact.verify_page_27_plate_component_sheet(path)
    assert verification.verified is True, verification.failures
    assert page_27_artifact.DRAWING_NUMBER == "027X-PL008"
    assert "HOLES: 4 × Ø22" in " ".join(verification.text.split())


def test_connection_statuses_are_unchanged():
    ledger = _ledger()
    assert ledger.connections_total == 52
    assert ledger.review_count == 52
    assert ledger.auto_count == 0 and ledger.confirm_count == 0

    page_27 = [connection for connection in ledger.connections
               if connection.page_number == 27]
    assert len(page_27) == 4
    assert all(connection.decision == "REVIEW" for connection in page_27)
    plate_connections = [connection for connection in page_27
                         if "PL008" in connection.connected_member_references]
    assert len(plate_connections) == 2
    for connection in plate_connections:
        assert connection.detail_reference in ("VIEW A-A", "VIEW B-B")
        assert connection.validation_passed is False
        assert connection.assembly_built is False
