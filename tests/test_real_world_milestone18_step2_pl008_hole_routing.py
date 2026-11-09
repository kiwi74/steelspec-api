"""MILESTONE 18 — STEP 2: PL008 HOLE-DETAIL ROUTING AND VERIFICATION.

The reviewed Selby sheet-005 Rev A PL008 part is routed through the existing component-plate
detail path by an explicit, rendering-only reviewed classification (`single_part_detail`).
`plate_orientation` is NOT set: it remains a separate geometric declaration.

The generated artifact must carry the reviewed plate's own measured outline, holes, pattern
and edge/spacing chains, plus the member's preserved source references. A dispatch expectation
that says the part is a plate component makes missing plate/hole evidence a verification
failure; the 7AS part-dimension checklist likewise treats a PLATE: sheet without HOLES:/PATTERN:
as missing information. Ordinary non-plate single-part sheets are unchanged.
"""
from __future__ import annotations

import dataclasses
import os
import re
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("SUPABASE_URL", "https://m18-step2.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m18-step2-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.accuracy.selby_sheet_005 import (  # noqa: E402
    SOURCE_DOCUMENT_SHA256,
    SOURCE_ISSUE_DATE,
)
from app.accuracy.selby_sheet_005_inventory import (  # noqa: E402
    SELBY_SHEET_005_REV_2_ISSUE,
)
from app.cad_engine import fabricator_acceptance as fa  # noqa: E402
from app.cad_engine.drawing_output_verification import (  # noqa: E402
    VERIFICATION_STATUS_FAILED,
    VERIFICATION_STATUS_VERIFIED,
    verify_drawing_artifact,
)
from app.cad_engine.drawing_dispatch import _is_reviewed_plate_member  # noqa: E402
from app.cad_engine.errors import GeometryValidationError  # noqa: E402
from app.cad_engine.interface import SINGLE_PART_DETAIL_PLATE_COMPONENT  # noqa: E402
from app.cad_engine.real_member_adapter import real_member_to_validated_member  # noqa: E402
from app.drawing_generator.interface import (  # noqa: E402
    generate_placed_member_fabrication_drawing_pdf,
)
from tests.test_real_world_multi_member_connection import (  # noqa: E402
    _fabricator_answers,
)
from tests.test_real_world_selby_sheet_005_complete import (  # noqa: E402
    _7as,
    _build,
    _Matcher,
    _MEMBER_ROWS,
)

CONNECTION_ID = "CONN-SELBY-VIEW-AA"
PLATE_MARK = "PL008"


@pytest.fixture(scope="module")
def sheet(tmp_path_factory):
    return _build(tmp_path_factory.mktemp("m18-step2-selby"))


def _record(sheet):
    return next(
        record for state, record in zip(
            sheet.workflow.connections, sheet.workflow.connection_records)
        if state.connection_id == CONNECTION_ID)


def _item(sheet, mark):
    return next(
        item for item in sheet.package.items
        if item.artifact_kind == "SINGLE_PART" and item.piece_mark == mark)


def _text(sheet, item) -> str:
    return "\n".join(
        page.extract_text() or ""
        for page in PdfReader(str(sheet.package_dir / "drawings" / item.filename)).pages)


def _expectation(sheet, mark):
    return next(
        expectation for expectation in
        _record(sheet).dispatch_result.single_part_expectations
        if expectation.piece_mark == mark)


# ======================================================================================
# 1. The production workflow takes the intended component-detail path.
# ======================================================================================
def test_production_pl008_workflow_uses_component_detail_path(sheet):
    expectation = _expectation(sheet, PLATE_MARK)
    assert expectation.plate_detail_required is True
    assert expectation.plate_dimensions_mm == (180.0, 340.0, 20.0)
    assert expectation.hole_groups == ((4, 22.0),)
    assert expectation.chain_values_mm == (45.0, 85.0, 90.0, 170.0)
    assert expectation.source_references == (
        "SELBY-C1136 drawing 005 rev A page 5",)
    assert expectation.source_document_sha256 == SOURCE_DOCUMENT_SHA256
    assert expectation.source_mass_kg == 9.6
    assert expectation.source_area_m2 == 0.14

    text = _text(sheet, _item(sheet, PLATE_MARK))
    assert "4-HOLE PLATE — COMPONENT DETAIL" in text
    assert "PLATE: 180 × 340 × 20 mm" in text
    assert "HOLES: 4 × Ø22" in text
    assert "PATTERN: 90 H × 170 V" in text
    assert "SELBY-C1136 drawing 005 rev A page 5" in text
    assert SOURCE_DOCUMENT_SHA256 in text
    flat = " ".join(text.split())
    assert "SOURCE MASS 9.6 kg" in flat
    assert "SOURCE AREA 0.14 m²" in flat

    # The generic member sheet is NOT what was produced.
    assert "CROSS SECTION" not in text

    artifact = next(
        artifact for artifact in _record(sheet).verification_result.artifacts
        if artifact.artifact_path is not None
        and Path(artifact.artifact_path).name.endswith(f"{PLATE_MARK}-part.pdf"))
    assert artifact.verification_status == VERIFICATION_STATUS_VERIFIED
    identity = next(
        check for check in artifact.checks
        if check.code == "IDENTITY_VERIFIABLE")
    assert identity.status == "PASSED"
    assert "plate/hole evidence" in identity.detail


# ======================================================================================
# 2. The generated artifact carries four Ø22 holes and both source chains.
# ======================================================================================
def test_generated_pl008_carries_four_holes_and_both_source_chains(sheet):
    text = _text(sheet, _item(sheet, PLATE_MARK))
    assert "4 × Ø22" in text
    # 85 | 170 | 85 along 340 and 45 | 90 | 45 across 180: the chain values are drawn.
    for value in ("45", "85", "90", "170"):
        assert re.search(rf"(?<![0-9.]){value}(?![0-9.])", text), value
    # The plate's measured dimensions are present (the component frame is 180 × 340 × 20).
    assert "PLATE: 180 × 340 × 20 mm" in text
    assert "340" in text and "180" in text and "20" in text


# ======================================================================================
# 3. Missing plate/hole evidence fails verification.
# ======================================================================================
def test_missing_plate_hole_evidence_fails_single_part_verification(sheet, tmp_path):
    record = _record(sheet)
    assembly = record.pipeline.reviewed_assembly
    dispatch = record.dispatch_result
    placed = next(
        member for member in assembly.members if member.mark == PLATE_MARK)
    expectation = _expectation(sheet, PLATE_MARK)

    generic = generate_placed_member_fabrication_drawing_pdf(
        placed, tmp_path / "PL008-generic.pdf",
        material="300", revision="A", date=SOURCE_ISSUE_DATE)
    generic_text = "\n".join(
        page.extract_text() or "" for page in PdfReader(str(generic)).pages)
    assert "PLATE:" not in generic_text and "HOLES:" not in generic_text

    generic_expectation = dataclasses.replace(expectation, path=generic)
    combined = dataclasses.replace(
        dispatch,
        generated_files=(dispatch.generated_files[0], generic),
        single_part_expectations=(generic_expectation,),
    )
    verified = verify_drawing_artifact(
        combined, assembly=assembly,
        single_part_expectations=(generic_expectation,))
    secondary = verified.artifacts[1]
    assert secondary.verification_status == VERIFICATION_STATUS_FAILED
    failure = next(
        check for check in secondary.checks
        if check.code == "IDENTITY_VERIFIABLE" and check.status == "FAILED")
    assert "PLATE:" in failure.detail or "HOLES:" in failure.detail
    assert "PATTERN:" in failure.detail or "HOLES:" in failure.detail


def test_plate_dimension_checklist_rejects_missing_holes():
    base = dict(
        item=SimpleNamespace(piece_mark=PLATE_MARK),
        normalized="",
        lines=(),
        label_values={
            "MARK": [PLATE_MARK], "SECTION": ["180X20FL"],
            "LENGTH": ["340 mm"], "QTY": ["1"],
        },
        audit={},
        recorded_plate=None,
        recorded_holes=None,
        recorded_attachment=None,
    )
    without_holes = fa._DrawingEvidence(
        info_lines={"PLATE:": "180 × 340 × 20 mm"}, **base)
    status, _visible, _findings = fa._evidence_status(
        fa.CHECKLIST_ITEM_PART_DIMENSIONS_IDENTIFIED, without_holes, None)
    assert status == fa.EVIDENCE_MISSING

    with_holes = fa._DrawingEvidence(
        info_lines={
            "PLATE:": "180 × 340 × 20 mm",
            "HOLES:": "4 × Ø22",
            "PATTERN:": "90 H × 170 V",
        },
        **base)
    status, _visible, _findings = fa._evidence_status(
        fa.CHECKLIST_ITEM_PART_DIMENSIONS_IDENTIFIED, with_holes, None)
    assert status == fa.EVIDENCE_PRESENT

    # An ordinary single-part sheet has no PLATE: line and keeps its existing behaviour.
    ordinary = fa._DrawingEvidence(info_lines={}, **base)
    status, _visible, _findings = fa._evidence_status(
        fa.CHECKLIST_ITEM_PART_DIMENSIONS_IDENTIFIED, ordinary, None)
    assert status == fa.EVIDENCE_PRESENT


# ======================================================================================
# 4. Ordinary non-FACE members keep their existing path.
# ======================================================================================
def test_ordinary_non_plate_member_still_uses_generic_path(sheet):
    expectation = _expectation(sheet, "CL004")
    assert expectation.plate_detail_required is False
    assert expectation.plate_dimensions_mm is None
    text = _text(sheet, _item(sheet, "CL004"))
    assert "ELEVATION" in text and "CROSS SECTION" in text
    assert "PLATE:" not in text and "HOLES:" not in text and "PATTERN:" not in text


def test_reviewed_plate_identity_routes_without_the_optional_field():
    """A real member row needs no new column: the connection's reviewed plate mark and
    the authoritative plate family are sufficient routing evidence."""
    pl008 = real_member_to_validated_member(dict(_MEMBER_ROWS["PL008"]), _Matcher())
    pl008.single_part_detail = None  # simulate a production row without the optional field
    assert _is_reviewed_plate_member(pl008, {"PL008"}) is True
    assert _is_reviewed_plate_member(pl008, {"CL004"}) is False
    assert _is_reviewed_plate_member(pl008, set()) is False

    cl004 = real_member_to_validated_member(dict(_MEMBER_ROWS["CL004"]), _Matcher())
    assert _is_reviewed_plate_member(cl004, {"PL008"}) is False


def test_routing_field_is_validated_and_never_infers_face():
    pl008 = real_member_to_validated_member(dict(_MEMBER_ROWS["PL008"]), _Matcher())
    assert pl008.single_part_detail == SINGLE_PART_DETAIL_PLATE_COMPONENT
    assert pl008.plate_orientation is None  # routing is not geometry

    cl004 = real_member_to_validated_member(dict(_MEMBER_ROWS["CL004"]), _Matcher())
    assert cl004.single_part_detail is None

    unsupported = dict(_MEMBER_ROWS["PL008"])
    unsupported["single_part_detail"] = "FACE"
    with pytest.raises(GeometryValidationError, match="single_part_detail"):
        real_member_to_validated_member(unsupported, _Matcher())


# ======================================================================================
# 5. Rev A PL008 remains distinct from Rev 2 PL041.
# ======================================================================================
def test_pl008_rev_a_remains_distinct_from_rev_2_pl041(sheet):
    text = _text(sheet, _item(sheet, PLATE_MARK))
    assert "PL008" in text
    assert "180X20FL" in text
    assert "300" in text
    assert "PL041" not in text
    assert "350" not in text
    assert "Rev 2" not in text and "REV 2" not in text
    # The Rev 2 evidence remains separately recorded; this sheet does not choose it.
    assert SELBY_SHEET_005_REV_2_ISSUE.revision == "2"


# ======================================================================================
# 6. The unresolved sheet-008 ALL HOLES Ø18 note is not imported.
# ======================================================================================
def test_sheet_008_all_holes_note_is_not_imported(sheet):
    text = _text(sheet, _item(sheet, PLATE_MARK))
    assert "ALL HOLES" not in text.upper()
    assert "Ø18" not in text
    assert "18 mm" not in text


# ======================================================================================
# 7. Existing package/acceptance behaviour remains intact for the corrected artifact.
# ======================================================================================
def test_existing_package_and_acceptance_remain_unchanged(sheet):
    assert sheet.package.status == "READY"
    result = _7as(sheet)
    assert result.status == "ACCEPTED"
    assert result.summary.total_drawings == 8
    assert result.summary.accepted_drawings == 8
    # The corrected PL008 part remains traceable to its parent connection.
    item = _item(sheet, PLATE_MARK)
    assert item.connection_id == CONNECTION_ID
