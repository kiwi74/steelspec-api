"""M67 — SELBY C1136 PAGE 17, CONNECTION 017/PL008: source evidence to a verified component sheet.

WHAT THIS FILE PROVES
=====================
  * Page 17 really is the captured `017` / `PL008` / `VIEW A-A` / `bolted and welded` candidate,
    and the whole-set ledger still accounts for it as REVIEW — no AUTO, no promotion.
  * The source document is the pinned 32-page `FABs.pdf` (same SHA-256 the Sheet 005 work
    pinned), and its page 17 text states the plate row, `4 X 22`, `85|170|85`, `45|90|45`,
    `ALL HOLES Ø18 mm UNO` and `ALL WELDS 6 mm FWAR UNO`.
  * The plate's symmetric chains place FOUR exact centres with NO datum decision, while an
    asymmetric chain with no datum is STILL refused. The resolver's ambiguity rule is not
    weakened — it is applied to the pattern's actual symmetry.
  * The Ø22 (detail) / Ø18 (general note) conflict is recorded, never chosen. The generated
    component sheet draws the measured outline and WITHHOLDS the holes, under the existing
    INCOMPLETE heading; its bytes are re-read and checked for identity, dimensions, both
    diameters, the resolved centres, the weld requirement and source provenance.
  * The existing review package still reports the connection as not ready: position, holes,
    location and attachments are missing; the AI fields are unconfirmed.
  * The Sheet 005 benchmark modules are untouched by this milestone (their own suites remain
    the regression; the constants imported here are read-only evidence).

WHAT IS DELIBERATELY NOT PROVEN
===============================
No hole diameter is established, no member is attached, no weld is located, and no connection
is assembled, approved or called fabrication-ready. Those are stated limitations, not passes.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m67-selby.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m67-selby-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.accuracy import selby_sheet_017 as evidence  # noqa: E402
from app.accuracy import selby_sheet_017_plate as artifact  # noqa: E402
from app.cad_engine.connection_review_package import build_review_report  # noqa: E402
from app.cad_engine.connections import build_end_plate_with_holes  # noqa: E402
from app.cad_engine.plate_hole_detail import (  # noqa: E402
    DATUM_END,
    DATUM_START,
    PlateHoleDetail,
    resolve_hole_placement,
)
from app.cad_engine.project_extraction_intake import intake_page_extractions  # noqa: E402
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


def _pages(*, names=CAPTURE_FILES):
    pages: list[dict] = []
    for name in names:
        pages.extend(json.loads((CAPTURE_DIR / name).read_text()))
    pages.sort(key=lambda page: page["page_number"])
    return pages


def _page_17() -> dict:
    pages = _pages(names=("selby_square_pages_16_20_extractions.json",))
    return next(page for page in pages if page["page_number"] == 17)


def _ledger():
    return build_project_package_ledger(
        _pages(),
        project_id="SELBY-C1136",
        source_drawing_id="selby-c1136-fabs",
        drawing_set_page_count=32,
    )


def _page_17_ledger_entry():
    return next(connection for connection in _ledger().connections
                if connection.page_number == 17)


def _flat(text: str) -> str:
    return " ".join(text.split())


# ======================================================================================
# 1. The captured candidate — identified from the real page, not from the mark alone.
# ======================================================================================
def test_page_17_is_the_017_pl008_view_a_a_candidate():
    page = _page_17()
    assert page["drawing_number"] == "017"
    assert page["revision"] == "A"
    assert {member["mark"] for member in page["raw_members"]} == {"017", "PL008"}

    plate_row = next(member for member in page["raw_members"] if member["mark"] == "PL008")
    assert plate_row["section"] == "180x20FL"
    assert plate_row["length_mm"] == 340

    connections = [c for c in page["raw_connections"]
                   if "PL008" in (c.get("connects_members") or [])]
    assert len(connections) == 1
    connection = connections[0]
    assert connection["detail_reference"] == "VIEW A-A"
    assert connection["connects_members"] == ["017", "PL008"]
    assert connection["connection_type"] == "bolted and welded"
    assert connection["bolts"] == [{"quantity": 4, "size": "22mm holes", "grade": None}]
    assert connection["plates"] == [
        {"type": "end_plate", "thickness_mm": 20, "width_mm": 180, "depth_mm": 340}]
    assert connection["welds"] == [{"type": "fillet", "size_mm": 6}]


def test_the_whole_set_ledger_still_accounts_for_page_17_as_review():
    ledger = _ledger()
    assert ledger.connections_total == 52
    assert ledger.review_count == 52
    assert ledger.auto_count == 0 and ledger.confirm_count == 0

    connection = _page_17_ledger_entry()
    assert connection.decision == "REVIEW"
    assert connection.connected_member_references == ("017", "PL008")
    assert connection.generic_connection_type == "bolted and welded"
    assert connection.detail_reference == "VIEW A-A"
    # The gate still refuses the connection for exactly these reasons. The plate itself is
    # not a PLATE blocker — its three dimensions are present — but nothing is resolved.
    assert set(connection.blocker_codes) == {
        "AUTOMATION_BLOCKER_REVIEW_STATUS",
        "AUTOMATION_BLOCKER_PROVENANCE",
        "AUTOMATION_BLOCKER_POSITION",
        "AUTOMATION_BLOCKER_HOLE_DIAMETER",
        "AUTOMATION_BLOCKER_LOCATION",
        "AUTOMATION_BLOCKER_ATTACHMENT",
        "AUTOMATION_BLOCKER_SPECIFICATION",
        "AUTOMATION_BLOCKER_VALIDATION",
    }
    assert connection.validation_passed is False
    assert connection.assembly_built is False


# ======================================================================================
# 2. The real source — identity, revision, page and the statements this milestone records.
# ======================================================================================
@needs_source
def test_the_source_document_is_the_pinned_page_17_sheet():
    path = evidence.find_source_document()
    actual = evidence.verify_source_document(path)
    assert actual == evidence.SOURCE_DOCUMENT_SHA256
    assert actual == (
        "ecc3481e6ee61a4809cef8266b362e76a42e15d252b9dfb601191154c55b145b")
    assert len(PdfReader(str(path)).pages) == 32
    assert evidence.SOURCE_DRAWING_NUMBER == "017"
    assert evidence.SOURCE_REVISION == "A"
    assert evidence.SOURCE_PAGE_NUMBER == 17
    assert evidence.SOURCE_ISSUE_STATUS == "FOR_APPROVAL"
    assert evidence.SOURCE_ISSUE_DATE.isoformat() == "2018-10-10"


def test_the_source_states_the_plate_row_dimensions_grade_and_mass():
    info = evidence.plate_source_evidence()
    assert (info.mark, info.section, info.grade) == ("PL008", "180X20FL", "300")
    assert (info.width_mm, info.length_mm, info.thickness_mm) == (180.0, 340.0, 20.0)
    assert (info.quantity, info.area_m2, info.weight_kg) == (1, 0.14, 9.6)

    row = evidence.plate_material_row()
    assert (row.mark, row.section, row.grade) == ("PL008", "180X20FL", "300")
    assert (row.length_mm, row.quantity, row.area_m2, row.source_weight_kg) == (
        340, 1, 0.14, 9.6)
    assert "SHOP MATERIAL LIST FOR 1 ASSEMBLY" in row.source_citation
    assert row.source_document_sha256 == evidence.SOURCE_DOCUMENT_SHA256

    assert evidence.SOURCE_MATERIAL_LIST.stated_total_area_m2 == 5.92
    assert evidence.SOURCE_MATERIAL_LIST.stated_total_weight_kg == 195.1


def test_the_beam_length_discrepancy_is_recorded_not_reconciled():
    assert evidence.BEAM_LIST_LENGTH_MM == 4592
    assert evidence.BEAM_LONG_GOING_MM == 4593
    assert "4592" in evidence.BEAM_LENGTH_DISCREPANCY_NOTE
    assert "4593" in evidence.BEAM_LENGTH_DISCREPANCY_NOTE
    assert "not averaged or chosen" in evidence.BEAM_LENGTH_DISCREPANCY_NOTE


def test_the_detail_chains_close_on_the_plate_they_dimension():
    assert sum(evidence.CHAIN_ALONG_LENGTH_MM) == evidence.PLATE_LENGTH_MM
    assert sum(evidence.CHAIN_ALONG_WIDTH_MM) == evidence.PLATE_WIDTH_MM
    assert evidence.CHAIN_ALONG_LENGTH_MM == (85.0, 170.0, 85.0)
    assert evidence.CHAIN_ALONG_WIDTH_MM == (45.0, 90.0, 45.0)


# ======================================================================================
# 3. Hole geometry — the symmetric pattern places; an asymmetric one still refuses.
# ======================================================================================
def test_the_symmetric_chains_place_four_exact_centres_without_a_datum():
    placement = evidence.resolve_page_17_plate_holes()
    assert placement.resolved is True
    assert placement.reasons == ()
    assert placement.datum_independent is True
    assert placement.centres == (
        (85.0, 45.0), (85.0, 135.0), (255.0, 45.0), (255.0, 135.0))

    # The flag is a proof, not a label: both stated ends produce the same position set.
    for end in (DATUM_START, DATUM_END):
        same = resolve_hole_placement(
            PlateHoleDetail(
                quantity=4, diameter_mm=22.0,
                chain_along_length_mm=evidence.CHAIN_ALONG_LENGTH_MM,
                chain_along_width_mm=evidence.CHAIN_ALONG_WIDTH_MM,
                source_drawing=evidence.SOURCE_DRAWING_ID,
                source_page=evidence.SOURCE_PAGE_NUMBER,
                datum_origin=end),
            plate_along_length_mm=evidence.PLATE_LENGTH_MM,
            plate_along_width_mm=evidence.PLATE_WIDTH_MM)
        assert set(same.centres) == set(placement.centres)


def test_an_asymmetric_chain_with_no_datum_is_still_refused():
    """The symmetric-chain allowance must not weaken the genuine ambiguity rule."""
    asymmetric = PlateHoleDetail(
        quantity=2, diameter_mm=18.0,
        chain_along_length_mm=(96.0, 140.0, 62.0),
        chain_along_width_mm=(31.0, 129.0),
        source_drawing="control", source_page=1, datum_origin=None)
    placement = resolve_hole_placement(
        asymmetric, plate_along_length_mm=298.0, plate_along_width_mm=160.0)
    assert placement.resolved is False
    assert placement.centres == ()
    assert placement.datum_independent is False
    assert "which end" in " ".join(placement.reasons)


def test_the_plate_outline_is_measured_and_has_no_hole_voids():
    solid = artifact.plate_solid()
    bounds = solid.BoundingBox()
    assert (bounds.xlen, bounds.ylen, bounds.zlen) == (180.0, 340.0, 20.0)
    # A solid with no voids has exactly the rectangular plate's volume.
    assert solid.Volume() == pytest.approx(180.0 * 340.0 * 20.0)

    # Control: the SAME plate with the detail's 4 x 22 holes IS smaller by the four voids, so
    # the volume assertion above is a real distinction rather than a property of the builder.
    # Built in the DETAIL's own frame — 170 along the 340 length, 90 across the 180 width —
    # which is the only orientation in which the four holes lie wholly inside the plate.
    with_holes = build_end_plate_with_holes(
        {"width": 340.0, "height": 180.0, "thickness": 20.0},
        {"diameter": 22.0, "quantity": 4,
         "horizontal_spacing": 170.0, "vertical_spacing": 90.0},
        "PL008")
    removal = 4 * 3.141592653589793 * (22.0 / 2.0) ** 2 * 20.0
    assert with_holes.Volume() == pytest.approx(
        solid.Volume() - removal, rel=1e-4)


# ======================================================================================
# 4. Bolted and welded evidence — kept apart, and neither converted into the other.
# ======================================================================================
def test_bolted_and_welded_requirements_are_kept_distinct():
    weld = evidence.WELD_REQUIREMENT
    assert (weld.weld_type, weld.size_mm, weld.all_round, weld.default_scope) == (
        "fillet", 6.0, True, True)
    assert weld.source_page == 17
    assert weld.source_notes_block == evidence.GENERAL_NOTES_SOURCE
    # A requirement, not a location: the record has no field for a face, joint or length.
    assert not hasattr(weld, "location")
    assert not hasattr(weld, "length_mm")

    # The bolted evidence is the plate detail's own call-out; the weld note carries no holes.
    assert evidence.HOLE_QUANTITY == 4
    assert evidence.HOLE_DIAMETER_DETAIL_MM == 22.0
    assert evidence.GENERAL_NOTES[0] == "ALL HOLES Ø18 mm UNO"
    assert evidence.GENERAL_NOTES[1] == "ALL WELDS 6 mm FWAR UNO"
    # Neither record can be read as the other: a weld requirement has no holes, and a plate
    # hole detail has no weld type.
    assert not hasattr(weld, "hole_quantity")
    assert not hasattr(evidence.plate_hole_detail(), "weld_type")


def test_the_competing_diameters_are_recorded_and_never_chosen():
    info = evidence.plate_source_evidence()
    assert info.hole_diameter_is_unresolved is True
    assert evidence.HOLE_DIAMETER_COMPETING_MM == (22.0, 18.0)
    assert "ALL HOLES Ø18 mm UNO" in evidence.GENERAL_NOTES
    assert any(item.item_id == "selby-017.plate-hole-diameter-22-vs-18"
               for item in evidence.UNRESOLVED_ITEMS)
    # The PlateHoleDetail carries the DETAIL's own statement; it is not a resolved plate value.
    assert evidence.plate_hole_detail().diameter_mm == 22.0
    assert info.hole_diameter_is_unresolved  # the conflict is a separate, still-open fact


def test_the_existing_review_package_still_refuses_the_connection():
    page = _page_17()
    marks = tuple(member["mark"] for member in page["raw_members"])
    intake = intake_page_extractions(
        [page], project_id="SELBY-C1136", source_drawing_id="selby-c1136-fabs",
        known_member_marks=marks, drawing_set_page_count=32)
    candidate = next(
        candidate for candidate in intake.collection.candidates
        if candidate.package.extraction.source_page == 17)
    report = build_review_report(candidate.package)

    assert report.ready_for_pipeline is False
    assert set(report.missing) == {
        "connection_type", "position", "holes", "location", "attachments"}
    assert set(report.needs_confirmation) == {
        "connected_member_marks", "plate", "material"}
    assert report.needs_supplementation == report.missing
    assert report.completeness.is_complete is False
    # The extracted "22mm holes" is preserved as a nominal bolt record and is NOT a hole
    # diameter; the reviewer must supply the numeric pattern.
    assert "nominal bolt size is not a hole diameter" in report.advisories["bolts"]


# ======================================================================================
# 5. The artifact — generated from the real source, then re-read from its own bytes.
# ======================================================================================
@needs_source
def test_the_component_sheet_is_generated_and_verified_from_the_real_source(tmp_path):
    path = artifact.build_page_17_plate_component_sheet(tmp_path / "PL008-page-017.pdf")
    verification = artifact.verify_page_17_plate_component_sheet(path)

    assert verification.verified is True, verification.failures
    assert verification.page_count == 1
    assert verification.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()

    text = _flat(verification.text)
    assert "MARK PL008" in text and "SECTION 180X20FL" in text
    assert "LENGTH 340 mm" in text and "QTY 1" in text
    assert "PLATE: 180 × 340 × 20 mm" in text
    assert artifact.INCOMPLETE_HEADING in text
    assert "DETAIL HOLES: 4 X 22" in text
    assert "ALL HOLES Ø18 mm UNO" in text
    assert "CONFLICT, NOT RESOLVED" in text
    assert (
        "CENTRES (ALONG 340, ACROSS 180): (85,45) (85,135) (255,45) (255,135)"
        in text)
    assert "DATUM-INDEPENDENT" in text
    assert "ALL WELDS 6 mm FWAR UNO" in text and "REQUIREMENT, NOT LOCATED" in text
    assert "SOURCE MASS 9.6 kg" in text and "SOURCE AREA 0.14 m²" in text
    assert evidence.SOURCE_DOCUMENT_SHA256 in text

    # It is a component sheet, not a fabrication drawing, and it claims no drawn holes.
    assert "NOT AN APPROVED FABRICATION DRAWING" in text
    assert "4-HOLE PLATE" not in text
    assert "PATTERN:" not in text
    assert "NO-HOLE" not in text


@needs_source
def test_the_component_sheet_is_deterministic(tmp_path):
    first = artifact.build_page_17_plate_component_sheet(tmp_path / "a.pdf")
    second = artifact.build_page_17_plate_component_sheet(tmp_path / "b.pdf")
    assert first.read_bytes() == second.read_bytes()


def test_a_wrong_source_is_refused_before_any_sheet_is_written(tmp_path, monkeypatch):
    impostor = tmp_path / "not-the-source.pdf"
    impostor.write_bytes(b"%PDF-1.4 not the reviewed document")
    with pytest.raises(ValueError, match="hashes"):
        evidence.verify_source_document(impostor)

    # The sheet must never be produced from a SOURCE row this module typed but did not
    # verify. The absence of the source is the same refusal as a wrong hash.
    monkeypatch.setattr(artifact, "find_source_document", lambda: None)
    with pytest.raises(ValueError, match="source document is not present"):
        artifact.build_page_17_plate_component_sheet(tmp_path / "refused.pdf")
    assert not (tmp_path / "refused.pdf").exists()
