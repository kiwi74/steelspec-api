"""MILESTONE 29 — 7AS EXPLICIT NO_HOLES ACCEPTANCE.

7AG verifies the single-hole/no-hole artifacts; 7AS must also recognise the explicitly
reviewed NO_HOLES state without inventing it from missing evidence. The positive fixture
is synthetic and explicitly reviewed; it does not use Sarsfield's source, inventory or
answers.
"""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault(
    "SUPABASE_URL", "https://no-holes-7as.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "no-holes-7as-placeholder-not-a-credential")

import pytest  # noqa: E402

import app.cad_engine.fabricator_acceptance as fa  # noqa: E402
from tests.test_real_world_multi_member_connection import _fabricator_answers  # noqa: E402
from tests.test_real_world_no_holes_end_plate import (  # noqa: E402
    NO_HOLES,
    NO_HOLES_PLATE,
)
from tests.test_real_world_single_hole_end_plate import _build  # noqa: E402

NO_HOLES_LINE = {"HOLES:": "NONE (REVIEWED NO_HOLES)"}
NO_HOLES_DECISION = {"state": "NO_HOLES"}


def _evidence(recorded_holes, info_lines=None):
    return fa._DrawingEvidence(
        item=None,
        normalized="",
        lines=(),
        label_values={},
        info_lines=info_lines or {},
        audit={},
        recorded_plate=None,
        recorded_holes=recorded_holes,
        recorded_attachment=None,
    )


def _status(recorded_holes, info_lines=None):
    return fa._evidence_status(
        fa.CHECKLIST_ITEM_HOLE_INFORMATION,
        _evidence(recorded_holes, info_lines),
        package=None,
    )


# ======================================================================================
# 1. Positive: explicit reviewed NO_HOLES is present evidence, with a clear note.
# ======================================================================================
def test_explicit_no_holes_satisfies_the_hole_information_requirement():
    status, visible, findings = _status(NO_HOLES_DECISION, NO_HOLES_LINE)
    assert status == fa.EVIDENCE_PRESENT
    assert visible is True
    assert len(findings) == 1
    assert findings[0].kind == fa.FINDING_NOTE
    assert "explicitly reviewed as NO_HOLES" in findings[0].detail


# ======================================================================================
# 2. Missing, empty, unknown and contradictory evidence never become NO_HOLES.
# ======================================================================================
@pytest.mark.parametrize("recorded_holes,info_lines,expected", [
    (None, {}, fa.EVIDENCE_MISSING),
    ({}, {}, fa.EVIDENCE_MISSING),
    ([], {}, fa.EVIDENCE_MISSING),
    ([], NO_HOLES_LINE, fa.EVIDENCE_MISSING),
    ({"state": "NO_HOLES"}, {}, fa.EVIDENCE_MISSING),
    ({"state": "NO_HOLES", "quantity": 1}, NO_HOLES_LINE, fa.EVIDENCE_CONTRADICTED),
    ({"state": "UNKNOWN"}, NO_HOLES_LINE, fa.EVIDENCE_CONTRADICTED),
    ({
        "quantity": 4, "diameter_mm": 22.0,
        "vertical_spacing_mm": 70.0, "horizontal_spacing_mm": 70.0,
    }, NO_HOLES_LINE, fa.EVIDENCE_CONTRADICTED),
    (NO_HOLES_DECISION, {
        "HOLES:": "NONE (REVIEWED NO_HOLES)",
        "PATTERN:": "70 H × 70 V",
    }, fa.EVIDENCE_CONTRADICTED),
])
def test_non_explicit_or_contradictory_hole_evidence_is_not_no_holes(
        recorded_holes, info_lines, expected):
    status, _visible, _findings = _status(recorded_holes, info_lines)
    assert status == expected


# ======================================================================================
# 3. Existing 1-, 2- and 4-hole evidence remains PRESENT.
# ======================================================================================
@pytest.mark.parametrize("recorded_holes,info_lines", [
    (
        {"quantity": 1, "diameter_mm": 26.0, "vertical_spacing_mm": None,
         "horizontal_spacing_mm": None},
        {"HOLES:": "1 × Ø26", "PATTERN:": "1 HOLE X=90 Y=70"},
    ),
    (
        {"quantity": 2, "diameter_mm": 22.0, "vertical_spacing_mm": 100.0,
         "horizontal_spacing_mm": None},
        {"HOLES:": "2 × Ø22", "PATTERN:": "100 V"},
    ),
    (
        {"quantity": 4, "diameter_mm": 22.0, "vertical_spacing_mm": 70.0,
         "horizontal_spacing_mm": 70.0},
        {"HOLES:": "4 × Ø22", "PATTERN:": "70 H × 70 V"},
    ),
])
def test_existing_hole_patterns_remain_present(recorded_holes, info_lines):
    status, visible, findings = _status(recorded_holes, info_lines)
    # The existing comparison requires a pattern only when all four recorded values
    # are present; the 1- and 2-hole fixtures above intentionally omit horizontal
    # spacing, so the existing "no comparison made" path returns PRESENT.
    assert status == fa.EVIDENCE_PRESENT
    assert visible is True
    assert findings == ()


# ======================================================================================
# 4. Full 7AS integration: the NO_HOLES package is ACCEPTED with the note, and the
#    report still says engineering approval / fabrication readiness are NO.
# ======================================================================================
@pytest.fixture(scope="module")
def no_holes_package(tmp_path_factory):
    return _build(
        tmp_path_factory.mktemp("no-holes-7as"),
        holes_answer=NO_HOLES,
        plate_answer=NO_HOLES_PLATE,
        connection_id="CONN-TEST-001-NO-HOLES",
    )


def test_the_no_holes_package_is_accepted_with_the_explicit_state(no_holes_package):
    result = fa.evaluate_fabricator_acceptance(
        no_holes_package.package,
        acceptance_answers=_fabricator_answers(no_holes_package.package),
    )
    assert result.status == fa.ACCEPTANCE_STATUS_ACCEPTED

    primary_item = next(
        item for item in no_holes_package.package.items
        if item.artifact_kind is None)
    drawing = next(
        drawing for drawing in result.drawings
        if drawing.drawing_number == primary_item.drawing_number)
    hole_result = next(
        item for item in drawing.results
        if item.checklist_item == fa.CHECKLIST_ITEM_HOLE_INFORMATION)
    assert hole_result.answer == fa.ANSWER_PASS
    assert hole_result.evidence_status == fa.EVIDENCE_PRESENT
    assert any(
        finding.kind == fa.FINDING_NOTE
        and "explicitly reviewed as NO_HOLES" in finding.detail
        for finding in drawing.findings)

    report = fa.fabricator_acceptance_report(result)
    assert "explicitly reviewed as NO_HOLES" in report
    assert "Engineering approved: NO" in report
    assert "Fabrication ready: NO" in report
    assert result.engineering_approved is False
    assert result.fabrication_readiness is False
