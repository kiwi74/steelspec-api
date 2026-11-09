"""REVIEWED GENERAL WELD REQUIREMENT — Selby Square C1136 sheet 005, VIEW B-B.

WHAT THIS PROVES
================
The source's notes block states `ALL WELDS 6 mm FWAR UNO`. A human reviewer records that
as a `WeldRequirement` — fillet, 6 mm, all round, unless noted otherwise, cited to the
sheet — and it reaches the multi-member connection PDF as a SOURCE-ATTRIBUTED NOTE:

    WELD REQUIRED: FILLET 6 mm, ALL ROUND, UNLESS NOTED OTHERWISE —
    GENERAL SOURCE REQUIREMENT, NOT A LOCATED WELD

NOTHING ABOUT A LOCATION IS CLAIMED. The note carries no weld symbol, joint/face, length,
side, coordinate or extent, and the raw AI `welds[]` reading never authorizes the note on
its own. No PDF is generated here except the existing journey's own artifact.
"""
from __future__ import annotations

import dataclasses
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://reviewed-weld.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "reviewed-weld-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.cad_engine.fabrication_package import (  # noqa: E402
    PACKAGE_STATUS_READY,
    build_fabrication_package,
)
from app.cad_engine.production_acceptance import (  # noqa: E402
    ACCEPTANCE_STATUS_ACCEPTED,
    accept_production_job,
)
from app.cad_engine.review_contract import build_project_review_contract  # noqa: E402
from app.cad_engine.weld_requirements import WeldRequirement  # noqa: E402
from app.cad_engine.reviewed_connection_specification import (  # noqa: E402
    PROVENANCE_AI_EXTRACTED,
    PROVENANCE_HUMAN_SUPPLEMENTED,
    check_reviewed_connection_specification_completeness,
)
from tests.test_reviewed_connection_specification import make_synthetic_test_spec  # noqa: E402
from tests.test_real_world_multi_member_connection import (  # noqa: E402
    REVIEWED_WELD_REQUIREMENT,
    _page5_journey,
)
from tests.test_real_world_material_extraction import _selby_journey  # noqa: E402

NOTE = (
    "WELD REQUIRED: FILLET 6 mm, ALL ROUND, UNLESS NOTED OTHERWISE — "
    "GENERAL SOURCE REQUIREMENT, NOT A LOCATED WELD"
)
SOURCE = "Selby Square C1136 sheet 005, notes block"

#: The page-1 Selby two-member connection (001 + PL028) carries the SAME source note.
TWO_MEMBER_WELD_REQUIREMENT = WeldRequirement(
    weld_type="fillet", size_mm=6.0, all_round=True, default_scope=True,
    source_drawing="SELBY-C1136", source_page=1,
    source_notes_block="Selby Square C1136 sheet 001, notes block",
)
TWO_MEMBER_SOURCE = "Selby Square C1136 sheet 001, notes block"


def _text(path: Path) -> str:
    return " ".join(
        " ".join((page.extract_text() or "").split())
        for page in PdfReader(str(path)).pages
    )


def _journey(tmp_path, *, requirement=REVIEWED_WELD_REQUIREMENT):
    return _page5_journey(tmp_path, reviewed_weld_requirement=requirement)


# ======================================================================================
# 1. The requirement survives review -> supplement -> specification.
# ======================================================================================
def test_the_reviewed_requirement_reaches_the_rebuilt_supplement_and_specification(tmp_path):
    journey = _journey(tmp_path)
    record = journey.workflow.connection_records[0]

    assert record.rerun_outcome.rebuilt_package.supplement.weld_requirement \
        == REVIEWED_WELD_REQUIREMENT
    assert record.pipeline.specification.weld_requirement == REVIEWED_WELD_REQUIREMENT

    provenance = {
        entry.field: entry.provenance
        for entry in build_project_review_contract(journey.workflow).items[0].provenance
    }
    assert provenance["weld_requirement"] == PROVENANCE_HUMAN_SUPPLEMENTED


def test_the_requirement_reaches_the_multi_member_pdf_as_a_note(tmp_path):
    journey = _journey(tmp_path)
    text = _text(journey.workflow.generated_files[0])

    assert NOTE in text
    assert f"SOURCE: {SOURCE}" in text
    assert text.count("WELD REQUIRED:") == 1


def test_the_note_does_not_fabricate_a_location_symbol_length_side_or_coordinate(tmp_path):
    journey = _journey(tmp_path)
    text = _text(journey.workflow.generated_files[0])

    for fabricated in ("WELD SYMBOL", "WELD LENGTH", "MM LONG", "ARROW SIDE",
                       "OTHER SIDE", "WELD AT", "JOINT", "X MM", "Y MM", "Z MM"):
        assert fabricated not in text, fabricated
    assert "NOT A LOCATED WELD" in text


# ======================================================================================
# 2. Missing requirement and AI-only readings.
# ======================================================================================
def test_no_reviewed_requirement_leaves_the_drawing_without_a_weld_note(tmp_path):
    journey = _journey(tmp_path, requirement=None)
    record = journey.workflow.connection_records[0]
    text = _text(journey.workflow.generated_files[0])

    assert record.pipeline.specification.weld_requirement is None
    assert "WELD REQUIRED:" not in text
    assert f"SOURCE: {SOURCE}" not in text
    assert "NOT A LOCATED WELD" not in text


def test_a_weld_requirement_labelled_ai_extracted_is_never_complete():
    base = make_synthetic_test_spec()
    spec = make_synthetic_test_spec(
        weld_requirement=REVIEWED_WELD_REQUIREMENT,
        provenance={**base.provenance, "weld_requirement": PROVENANCE_AI_EXTRACTED},
    )
    result = check_reviewed_connection_specification_completeness(spec)

    assert not result.is_complete
    assert "weld_requirement" in result.error
    assert "AI_EXTRACTED" in result.error
    assert result.validated_connection is None


def test_a_weld_requirement_with_no_provenance_is_not_complete():
    result = check_reviewed_connection_specification_completeness(
        make_synthetic_test_spec(weld_requirement=REVIEWED_WELD_REQUIREMENT))

    assert not result.is_complete
    assert "weld_requirement" in result.error
    assert "no provenance label" in result.error


def test_the_raw_ai_weld_reading_alone_never_authorizes_the_note(tmp_path):
    journey = _journey(tmp_path, requirement=None)
    record = journey.workflow.connection_records[0]
    extraction = record.rerun_outcome.rebuilt_package.extraction

    # The capture DID record a weld (the reading is preserved), but without a reviewed
    # requirement the specification carries none and the sheet shows no note.
    assert extraction.welds
    assert record.pipeline.specification.weld_requirement is None
    assert "WELD REQUIRED:" not in _text(journey.workflow.generated_files[0])


# ======================================================================================
# 3. Invalid or mismatched requirements are refused before anything is produced.
# ======================================================================================
@pytest.mark.parametrize("changes", [
    {"weld_type": "butt"},
    {"size_mm": 0.0},
    {"size_mm": 120.0},
    {"all_round": "yes"},
    {"default_scope": None},
    {"source_drawing": None, "source_notes_block": None},
])
def test_an_invalid_requirement_is_refused(tmp_path, changes):
    bad = dataclasses.replace(REVIEWED_WELD_REQUIREMENT, **changes)
    with pytest.raises((ValueError, TypeError)):
        _journey(tmp_path, requirement=bad)
    assert not any(Path(tmp_path).iterdir())


def test_a_requirement_from_another_page_is_refused(tmp_path):
    bad = dataclasses.replace(REVIEWED_WELD_REQUIREMENT, source_page=4)
    with pytest.raises(ValueError, match="does not bind"):
        _journey(tmp_path, requirement=bad)
    assert not any(Path(tmp_path).iterdir())


def test_a_requirement_from_another_drawing_is_refused(tmp_path):
    bad = dataclasses.replace(REVIEWED_WELD_REQUIREMENT, source_drawing="OTHER-DRAWING")
    with pytest.raises(ValueError, match="does not bind"):
        _journey(tmp_path, requirement=bad)
    assert not any(Path(tmp_path).iterdir())


# ======================================================================================
# 4. Existing dispatch, verification and packaging claims are unchanged.
# ======================================================================================
def test_dispatch_and_verification_remain_identity_and_integrity_only(tmp_path):
    journey = _journey(tmp_path)
    record = journey.workflow.connection_records[0]

    assert record.dispatch_result.output_status == "GENERATED"
    assert record.verification_result.verification_status == "VERIFIED"
    assert not any("WELD" in check.code for check in record.verification_result.checks)


def test_the_note_does_not_block_an_otherwise_ready_package(tmp_path):
    journey = _journey(tmp_path)
    acceptance = accept_production_job(journey.workflow)
    package = build_fabrication_package(acceptance, output_dir=tmp_path / "pkg")

    assert acceptance.status == ACCEPTANCE_STATUS_ACCEPTED
    assert package.status == PACKAGE_STATUS_READY
    assert NOTE in _text(Path(package.items[0].source_artifact))


# ======================================================================================
# 5. The Two-member sheet — same reviewed note, its own wider notes band.
# ======================================================================================
def _two_member_journey(tmp_path, *, requirement=TWO_MEMBER_WELD_REQUIREMENT):
    return _selby_journey(tmp_path, reviewed_weld_requirement=requirement)


def test_the_reviewed_requirement_reaches_the_two_member_pdf(tmp_path):
    journey = _two_member_journey(tmp_path)
    record = journey.workflow.connection_records[0]
    text = _text(journey.workflow.generated_files[0])

    assert record.rerun_outcome.rebuilt_package.supplement.weld_requirement \
        == TWO_MEMBER_WELD_REQUIREMENT
    assert record.pipeline.specification.weld_requirement == TWO_MEMBER_WELD_REQUIREMENT
    assert NOTE in text
    assert f"SOURCE: {TWO_MEMBER_SOURCE}" in text
    assert text.count("WELD REQUIRED:") == 1
    for fabricated in ("WELD SYMBOL", "WELD LENGTH", "MM LONG", "ARROW SIDE",
                       "OTHER SIDE", "WELD AT", "JOINT", "X MM", "Y MM", "Z MM"):
        assert fabricated not in text, fabricated


def test_a_two_member_sheet_without_a_requirement_is_unchanged(tmp_path):
    journey = _two_member_journey(tmp_path, requirement=None)
    record = journey.workflow.connection_records[0]
    text = _text(journey.workflow.generated_files[0])

    assert record.pipeline.specification.weld_requirement is None
    assert "WELD REQUIRED:" not in text
    assert f"SOURCE: {TWO_MEMBER_SOURCE}" not in text


def test_two_member_ai_only_weld_reading_does_not_authorize_the_note(tmp_path):
    journey = _two_member_journey(tmp_path, requirement=None)
    record = journey.workflow.connection_records[0]
    extraction = record.rerun_outcome.rebuilt_package.extraction

    assert extraction.welds
    assert record.pipeline.specification.weld_requirement is None
    assert "WELD REQUIRED:" not in _text(journey.workflow.generated_files[0])


def test_a_two_member_requirement_from_another_page_is_refused(tmp_path):
    bad = dataclasses.replace(TWO_MEMBER_WELD_REQUIREMENT, source_page=5)
    with pytest.raises(ValueError, match="does not bind"):
        _two_member_journey(tmp_path, requirement=bad)
    assert not any(Path(tmp_path).iterdir())


def test_the_two_member_dispatch_and_verification_remain_unchanged(tmp_path):
    journey = _two_member_journey(tmp_path)
    record = journey.workflow.connection_records[0]

    assert record.dispatch_result.output_status == "GENERATED"
    assert record.verification_result.verification_status == "VERIFIED"
    assert not any("WELD" in check.code for check in record.verification_result.checks)


def test_the_two_member_note_does_not_block_a_ready_package(tmp_path):
    journey = _two_member_journey(tmp_path)
    acceptance = accept_production_job(journey.workflow)
    package = build_fabrication_package(acceptance, output_dir=tmp_path / "pkg")

    assert acceptance.status == ACCEPTANCE_STATUS_ACCEPTED
    assert package.status == PACKAGE_STATUS_READY
    assert NOTE in _text(Path(package.items[0].source_artifact))
