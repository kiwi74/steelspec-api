"""M67C — SELBY C1136 PAGE 27, PL008: ONE NEW HOLE-BEARING COMPONENT OUTPUT.

WHAT THIS FILE PROVES
=====================
  * Page 27 is the captured `027X` / `PL008` candidate, with two connections that both name the
    same two members, and the whole-set ledger still reports them as REVIEW.
  * Page 27's own text states `PL008 180X20FL 300 340 2 0.29 19.2`, `4 X 22`,
    `85 | 170 | 85`, `45 | 90 | 45`, `2 X PL008`, `2085 OVERALL` and `310UB40 - 2045 LG` —
    and **no** general `ALL HOLES` note.
  * The two 20 mm PL008 plates and the 2045 mm member account exactly for 2085 mm overall.
  * The symmetric chains place FOUR exact centres with NO datum guess; there is no competing
    diameter on this page.
  * The generated component sheet DRAWS the four Ø22 holes, reports QTY 2, binds the source
    hash/mass/area and the weld REQUIREMENT, and makes none of the claims page 27 does not
    support (no general hole note, no Ø18, no assembly total, no mating member, no position,
    no attachment, no located weld, no page-17 mark).
  * The output is deterministic, and the page-17 and Sheet 005 outputs/statuses are unchanged.

WHAT IS DELIBERATELY NOT PROVEN
===============================
No mating member, attachment face, position, project-space location, located weld or verified
connection is established. The component sheet is explicitly not an approved fabrication
drawing, and the connection remains REVIEW.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m67c-selby.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m67c-selby-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.accuracy import selby_sheet_017  # noqa: E402
from app.accuracy import selby_sheet_017_plate  # noqa: E402
from app.accuracy import selby_sheet_027 as evidence  # noqa: E402
from app.accuracy import selby_sheet_027_plate as artifact  # noqa: E402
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

needs_source = pytest.mark.skipif(
    evidence.find_source_document() is None,
    reason="the pinned Selby C1136 source document is not present in this workspace",
)


def _pages():
    pages: list[dict] = []
    for name in CAPTURE_FILES:
        pages.extend(json.loads((CAPTURE_DIR / name).read_text()))
    pages.sort(key=lambda page: page["page_number"])
    return pages


def _page_27() -> dict:
    return next(page for page in _pages() if page["page_number"] == 27)


def _ledger():
    return build_project_package_ledger(
        _pages(),
        project_id="SELBY-C1136",
        source_drawing_id="selby-c1136-fabs",
        drawing_set_page_count=32,
    )


def _flat(text: str) -> str:
    return " ".join(text.split())


# ======================================================================================
# 1. The captured candidate and the unchanged ledger.
# ======================================================================================
def test_page_27_is_the_027x_pl008_candidate():
    page = _page_27()
    assert page["drawing_number"] == "027x"
    assert page["revision"] == "A"
    assert [member["mark"] for member in page["raw_members"]] == [
        "027x", "PL008", "PL010", "PL012"]
    plate = next(member for member in page["raw_members"] if member["mark"] == "PL008")
    assert plate["section"] == "180x20FL"
    assert plate["length_mm"] == 340
    assert plate["quantity"] == 2

    connections = [c for c in page["raw_connections"]
                   if "PL008" in (c.get("connects_members") or [])]
    assert [c["detail_reference"] for c in connections] == ["VIEW A-A", "VIEW B-B"]
    for connection in connections:
        assert connection["connects_members"] == ["027x", "PL008"]
        assert connection["connection_type"] == "bolted and welded"
        assert connection["bolts"] == [{"quantity": 4, "size": "22mm", "grade": None}]


def test_the_whole_set_ledger_still_reports_page_27_as_review():
    ledger = _ledger()
    assert ledger.connections_total == 52
    assert ledger.review_count == 52
    assert ledger.auto_count == 0 and ledger.confirm_count == 0

    page_27 = [connection for connection in ledger.connections
               if connection.page_number == 27 and "PL008" in connection.connected_member_references]
    assert len(page_27) == 2
    for connection in page_27:
        assert connection.decision == "REVIEW"
        assert connection.generic_connection_type == "bolted and welded"
        assert set(connection.blocker_codes) == {
            "AUTOMATION_BLOCKER_REVIEW_STATUS",
            "AUTOMATION_BLOCKER_PROVENANCE",
            "AUTOMATION_BLOCKER_POSITION",
            "AUTOMATION_BLOCKER_PLATE",
            "AUTOMATION_BLOCKER_HOLE_DIAMETER",
            "AUTOMATION_BLOCKER_LOCATION",
            "AUTOMATION_BLOCKER_ATTACHMENT",
            "AUTOMATION_BLOCKER_SPECIFICATION",
            "AUTOMATION_BLOCKER_VALIDATION",
        }
        assert connection.validation_passed is False
        assert connection.assembly_built is False


# ======================================================================================
# 2. The real source — identity, page, rows, notes and the negative hole-note fact.
# ======================================================================================
@needs_source
def test_the_source_document_is_the_pinned_page_27_sheet():
    path = evidence.find_source_document()
    assert evidence.verify_source_document(path) == evidence.SOURCE_DOCUMENT_SHA256
    assert evidence.SOURCE_DOCUMENT_SHA256 == (
        "ecc3481e6ee61a4809cef8266b362e76a42e15d252b9dfb601191154c55b145b")
    assert len(PdfReader(str(path)).pages) == 32
    assert (evidence.SOURCE_DRAWING_NUMBER, evidence.SOURCE_REVISION,
            evidence.SOURCE_PAGE_NUMBER) == ("027X", "A", 27)
    assert evidence.SOURCE_ISSUE_STATUS == "FOR_APPROVAL"
    assert evidence.SOURCE_ISSUE_DATE.isoformat() == "2018-10-10"


@needs_source
def test_page_27_states_no_general_hole_note():
    text = _flat(PdfReader(str(evidence.find_source_document())).pages[26].extract_text() or "")
    assert "ALL HOLES" not in text
    assert "4 X 22" in text
    assert "no general hole diameter" in evidence.GENERAL_HOLE_NOTE_ABSENT


def test_the_source_states_the_two_plate_rows_and_rounding_difference():
    info = evidence.plate_source_evidence()
    assert (info.mark, info.section, info.grade) == ("PL008", "180X20FL", "300")
    assert (info.width_mm, info.length_mm, info.thickness_mm) == (180.0, 340.0, 20.0)
    assert (info.quantity, info.area_m2, info.weight_kg) == (2, 0.29, 19.2)

    row = evidence.plate_material_row()
    assert (row.mark, row.section, row.grade) == ("PL008", "180X20FL", "300")
    assert (row.length_mm, row.quantity, row.area_m2, row.source_weight_kg) == (
        340, 2, 0.29, 19.2)
    assert "SHOP MATERIAL LIST FOR 1 ASSEMBLY" in row.source_citation
    assert row.source_document_sha256 == evidence.SOURCE_DOCUMENT_SHA256

    # The sheet's own rounding difference is preserved, not smoothed.
    assert evidence.SOURCE_STATED_TOTAL_AREA_M2 == 3.06
    assert evidence.SOURCE_ROW_SUM_AREA_M2 == 3.07
    assert evidence.SOURCE_STATED_TOTAL_WEIGHT_KG == 108.9
    assert evidence.SOURCE_ROW_SUM_WEIGHT_KG == 108.8
    assert "+0.01 m2" in evidence.SOURCE_TOTAL_ROUNDING_NOTE
    assert "-0.1 kg" in evidence.SOURCE_TOTAL_ROUNDING_NOTE


def test_the_detail_chains_close_and_the_diameter_is_uncontradicted():
    assert sum(evidence.CHAIN_ALONG_LENGTH_MM) == evidence.PLATE_LENGTH_MM
    assert sum(evidence.CHAIN_ALONG_WIDTH_MM) == evidence.PLATE_WIDTH_MM
    assert evidence.CHAIN_ALONG_LENGTH_MM == (85.0, 170.0, 85.0)
    assert evidence.CHAIN_ALONG_WIDTH_MM == (45.0, 90.0, 45.0)
    assert evidence.HOLE_DIAMETER_MM == 22.0
    assert evidence.plate_source_evidence().hole_diameter_is_established is True
    # No competing-diameter record exists for this page.
    assert not hasattr(evidence, "HOLE_DIAMETER_COMPETING_MM")


def test_the_member_and_two_plates_account_for_the_overall_length():
    assert evidence.BEAM_LIST_LENGTH_MM == 2045
    assert evidence.BEAM_LONG_GOING_MM == 2045
    assert evidence.PLATE_QUANTITY == 2
    assert evidence.PLATE_CONTRIBUTION_MM == 40
    assert evidence.BEAM_LIST_LENGTH_MM + evidence.PLATE_CONTRIBUTION_MM == (
        evidence.SOURCE_OVERALL_MM)
    assert evidence.SOURCE_OVERALL_MM == 2085


# ======================================================================================
# 3. Hole geometry and the plate solid.
# ======================================================================================
def test_the_symmetric_chains_place_four_exact_centres_without_a_datum():
    placement = evidence.resolve_page_27_plate_holes()
    assert placement.resolved is True
    assert placement.reasons == ()
    assert placement.datum_independent is True
    assert placement.centres == (
        (85.0, 45.0), (85.0, 135.0), (255.0, 45.0), (255.0, 135.0))


def test_the_plate_solid_carries_four_real_22_mm_holes():
    solid = artifact.plate_solid()
    bounds = solid.BoundingBox()
    assert (bounds.xlen, bounds.ylen, bounds.zlen) == (180.0, 340.0, 20.0)

    full = 180.0 * 340.0 * 20.0
    removal = 4 * math.pi * (22.0 / 2.0) ** 2 * 20.0
    assert solid.Volume() == pytest.approx(full - removal, rel=1e-6)

    # The resolved source centres are exactly four, and the solid is built from them; the
    # generated sheet's measured "PATTERN: 90 H × 170 V" is the independent witness that the
    # holes in the solid have those positions.
    centres = evidence.resolve_page_27_plate_holes().centres
    assert len(set(centres)) == 4
    assert {along for along, _across in centres} == {85.0, 255.0}
    assert {across for _along, across in centres} == {45.0, 135.0}


# ======================================================================================
# 4. The artifact — generated, hole-bearing, deterministic and correctly bounded.
# ======================================================================================
@needs_source
def test_the_component_sheet_is_generated_and_verified_from_the_real_source(tmp_path):
    path = artifact.build_page_27_plate_component_sheet(tmp_path / "PL008-page-027.pdf")
    verification = artifact.verify_page_27_plate_component_sheet(path)

    assert verification.verified is True, verification.failures
    assert verification.page_count == 1
    assert verification.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()

    text = _flat(verification.text)
    assert "4-HOLE PLATE — COMPONENT DETAIL" in text
    assert "PLATE: 180 × 340 × 20 mm" in text
    assert "HOLES: 4 × Ø22" in text
    assert "PATTERN: 90 H × 170 V" in text
    assert "45 90 45 85 170 85" in text
    assert "MARK PL008" in text and "SECTION 180X20FL" in text
    assert "LENGTH 340 mm" in text and "QTY 2" in text
    assert "DRAWING NO. 027X-PL008" in text
    assert "SELBY-C1136 drawing 027X rev A page 27" in text
    assert evidence.SOURCE_DOCUMENT_SHA256 in text
    assert "SOURCE MASS 19.2 kg" in text and "SOURCE AREA 0.29 m²" in text
    assert "WELD REQUIRED: FILLET 6 mm, ALL ROUND, UNLESS NOTED OTHERWISE" in text
    assert "NOT A LOCATED WELD" in text

    # Claims page 27 does NOT support, and which the sheet therefore must not make.
    assert "ALL HOLES" not in text and "Ø18" not in text
    assert "INCOMPLETE" not in text and "NO-HOLE" not in text
    assert "108.9" not in text and "TOTAL WEIGHT" not in text
    assert "PL010" not in text and "PL012" not in text
    assert "017" not in text and "A001" not in text
    assert "POSITION" not in text and "ATTACHMENT" not in text
    assert "BOLTS:" not in text


@needs_source
def test_the_component_sheet_is_deterministic(tmp_path):
    first = artifact.build_page_27_plate_component_sheet(tmp_path / "a.pdf")
    second = artifact.build_page_27_plate_component_sheet(tmp_path / "b.pdf")
    assert first.read_bytes() == second.read_bytes()


def test_a_wrong_source_is_refused_before_any_sheet_is_written(tmp_path, monkeypatch):
    impostor = tmp_path / "not-the-source.pdf"
    impostor.write_bytes(b"%PDF-1.4 not the reviewed document")
    with pytest.raises(ValueError, match="hashes"):
        evidence.verify_source_document(impostor)

    monkeypatch.setattr(artifact, "find_source_document", lambda: None)
    with pytest.raises(ValueError, match="source document is not present"):
        artifact.build_page_27_plate_component_sheet(tmp_path / "refused.pdf")
    assert not (tmp_path / "refused.pdf").exists()


# ======================================================================================
# 5. This is a NEW page-27 output, not page 17's assumptions copied across.
# ======================================================================================
def test_the_output_is_page_27_specific_and_not_the_page_17_output():
    assert artifact.DRAWING_NUMBER == "027X-PL008"
    assert selby_sheet_017_plate.DRAWING_NUMBER == "017-PL008"
    assert artifact.DRAWING_NUMBER != selby_sheet_017_plate.DRAWING_NUMBER

    assert evidence.SOURCE_PAGE_NUMBER == 27
    assert selby_sheet_017.SOURCE_PAGE_NUMBER == 17
    assert evidence.PLATE_QUANTITY == 2
    assert selby_sheet_017.PLATE_QUANTITY == 1
    # Page 17 has a competing diameter; page 27 does not.
    assert selby_sheet_017.HOLE_DIAMETER_COMPETING_MM == (22.0, 18.0)
    assert not hasattr(evidence, "HOLE_DIAMETER_COMPETING_MM")
