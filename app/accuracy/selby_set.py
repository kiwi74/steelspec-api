"""J63H1 — THE SELBY SQUARE DRAWING SET: the source values the scorecard measures against.

WHAT THIS IS
============
The EXPECTATION side of the scorecard for one recurring project — Selby Square `C1136` — as plain
data: which page, which member, which field, the value the DRAWING states, and the `source` that
value was read from. Nothing here reads a fixture, matches a section or compares anything; the
`scorecard` module does that.

WHERE EVERY EXPECTED VALUE COMES FROM (never the extraction)
===========================================================
Each `source` cites the repository's own record of the DRAWING, so an expectation can never be
satisfied by copying the extraction's answer:

  * the shop MATERIAL LIST rows, quoted verbatim from the drawings and already transcribed in
    `tests/test_real_world_production_section_evidence_reconciliation_audit.py` — e.g.
    `PL008 180X20FL 300 340 1 0.14 9.6`, `PL028 250X12FL 300 155 1 0.09 3.7`;
  * the plate DETAILS, quoted in the component tests — sheet 008's `4 x 22` and `85|170|85`,
    sheet 003's `4 x 18`, sheet 001's `2 x 18`;
  * the sheets' own numbering, where page N is sheet N (pinned by `tests/test_real_world_pl002_*`
    citing "Sheet 003 material list" for page 3).

TWO KINDS OF EXPECTATION, KEPT APART
====================================
  - a value the drawing FIXES (`expected=`): the scorecard compares it and reports AGREES / DISAGREES.
  - a value the drawing does NOT fix (`source_states_no_value=True`): an ambiguous dimension, or
    an identity no authority has established. The outcome is UNRESOLVED — never AGREES — however
    confidently any model chose a reading.
"""
from __future__ import annotations

import json
from pathlib import Path

from app.accuracy.scorecard import (
    AGREES,
    DISAGREES,
    NOT_IN_CAPTURE,
    UNRESOLVED,
    FIELD_DRAWING_NUMBER,
    FIELD_HOLE_COUNT,
    FIELD_HOLE_DIAMETER_MM,
    FIELD_HOLE_PATTERN,
    FIELD_LENGTH_MM,
    FIELD_MATERIAL,
    FIELD_QUANTITY,
    FIELD_REVISION,
    FIELD_SECTION,
    FIELD_SECTION_IDENTITY,
    ExpectationOutcome,
    SourceExpectation,
    agrees,
)
from app.engineering_data.section_catalogue import CatalogueMatcher
from app.validation.hole_callouts import (
    STATUS_CAPTURED,
    STATUS_MISSING,
    hole_evidence_for,
)

REPO = Path(__file__).resolve().parents[2]
CAPTURE_DIR = REPO / "tests" / "data"

#: Every Selby capture the scorecard reads (not the page-26 recovery — a SECOND read of page 26).
CAPTURE_FILES = (
    "selby_square_page_extractions.json",
    "selby_square_pages_6_10_extractions.json",
    "selby_square_pages_11_15_extractions.json",
    "selby_square_pages_16_20_extractions.json",
    "selby_square_pages_21_25_extractions.json",
    "selby_square_pages_26_30_extractions.json",
    "selby_square_pages_31_32_extractions.json",
)

#: The shop material list, quoted as the drawings print it (the source of most expectations).
_LIST_001 = "Selby sheet 001 shop material list"
_LIST_003 = "Selby sheet 003 shop material list"
_LIST_005 = "Selby sheet 005 shop material list"
_LIST_032 = "Selby sheet 032 shop material list"
_SHEET = "Selby Square C1136 sheet {page:03d} (page {page} is sheet {page:03d})"


def selby_pages() -> list[dict]:
    """Every Selby capture page, in file then page order. The ACTUAL side of the scorecard."""
    pages: list[dict] = []
    for name in CAPTURE_FILES:
        pages.extend(json.loads((CAPTURE_DIR / name).read_text()))
    return pages


def selby_matcher() -> CatalogueMatcher:
    """The local, no-I/O catalogue — the authority for a section token's IDENTITY."""
    return CatalogueMatcher()


def hole_resolver(pages):
    """The scorecard's resolver for the plate HOLE fields — the one place hole evidence is read.

    A hole call-out lives on a connection's bolt entry, not on a member row, so these two fields
    are answered here:

      * DIAMETER — from the call-out evidence (`hole_callouts.hole_evidence_for`). One established
        diameter is compared; AMBIGUOUS or CONFLICTING evidence is UNRESOLVED and is NEVER a
        choice between call-outs (PL008 reads 22 mm on most sheets and 18 mm on sheet 028).
      * COUNT — NOT_IN_CAPTURE, always. A hole call-out carries the drawing's BOLT-GROUP quantity,
        which is not a hole count: sheet 003's PL002 records quantity 2 while its drawing shows 4.
    """
    def resolve(expectation):
        if expectation.field == FIELD_HOLE_COUNT:
            evidence = hole_evidence_for(pages, expectation.mark)
            recorded = [c.recorded_quantity for c in evidence.callouts]
            return ExpectationOutcome(
                expectation, None, NOT_IN_CAPTURE,
                "a hole call-out carries the drawing's BOLT-GROUP quantity, which is not a hole "
                f"count (recorded group quantities: {recorded}); no hole count is captured.")
        if expectation.field != FIELD_HOLE_DIAMETER_MM:
            return None
        evidence = hole_evidence_for(pages, expectation.mark)
        if evidence.status == STATUS_CAPTURED:
            status = AGREES if agrees(expectation.expected, evidence.diameter_mm,
                                      FIELD_HOLE_DIAMETER_MM) else DISAGREES
            pages_seen = sorted({c.source_page for c in evidence.callouts})
            return ExpectationOutcome(
                expectation, evidence.diameter_mm, status,
                f"read from the recorded call-out(s) on page(s) {pages_seen}.")
        if evidence.status == STATUS_MISSING:
            return ExpectationOutcome(expectation, None, NOT_IN_CAPTURE,
                                      "the capture records no hole call-out for this member.")
        return ExpectationOutcome(
            expectation, None, UNRESOLVED,
            f"the recorded call-outs are {evidence.status} "
            f"({sorted(evidence.diameters)} mm); no diameter is chosen.")
    return resolve


def _e(page, mark, field, expected, source, *, unresolved=False) -> SourceExpectation:
    return SourceExpectation(page=page, mark=mark, field=field, expected=expected, source=source,
                             source_states_no_value=unresolved)


SELBY_EXPECTATIONS: tuple[SourceExpectation, ...] = (
    # ---- sheet 001 ------------------------------------------------------------------------
    _e(1, "001", FIELD_SECTION, "250X90PFC", f"{_LIST_001}: '001 250X90PFC 300 2613 1 2.21 92.8'"),
    _e(1, "001", FIELD_LENGTH_MM, 2613, f"{_LIST_001}: '001 250X90PFC 300 2613 1 2.21 92.8'"),
    _e(1, "001", FIELD_QUANTITY, 1, f"{_LIST_001}: '001 250X90PFC 300 2613 1 2.21 92.8'"),
    _e(1, "PL028", FIELD_SECTION, "250X12FL", f"{_LIST_001}: 'PL028 250X12FL 300 155 1 0.09 3.7'"),
    _e(1, "PL028", FIELD_LENGTH_MM, 155, f"{_LIST_001}: 'PL028 250X12FL 300 155 1 0.09 3.7'"),
    _e(1, "PL028", FIELD_QUANTITY, 1, f"{_LIST_001}: 'PL028 250X12FL 300 155 1 0.09 3.7'"),
    _e(1, "PL028", FIELD_HOLE_COUNT, 2, "Selby sheet 001 PL028 plate detail: '2 x 18'"),
    _e(1, "PL028", FIELD_HOLE_DIAMETER_MM, 18, "Selby sheet 001 PL028 plate detail: '2 x 18'"),
    _e(1, "PL028", FIELD_HOLE_PATTERN, None,
       "the PL028 hole DATUM is unstated (which end the 30 mm offset is from) and the 30/35 mm "
       "dimensions are unreconciled — the drawing fixes neither, so no pattern is scored correct.",
       unresolved=True),
    _e(1, "", FIELD_DRAWING_NUMBER, "001", _SHEET.format(page=1)),
    _e(1, "", FIELD_REVISION, "A", _SHEET.format(page=1) + " title block"),
    _e(1, "", FIELD_MATERIAL, "300", _LIST_001 + " grade column"),

    # ---- sheet 002 ------------------------------------------------------------------------
    _e(2, "002", FIELD_SECTION, "75X6.0SHS", "Selby sheet 002 material list SIZE cell (mark 002)"),
    _e(2, "PL027", FIELD_SECTION, "90X10FL", "Selby sheet 002 material list SIZE cell (mark PL027)"),
    _e(2, "PL029", FIELD_SECTION, "130X12FL", "Selby sheet 002 material list SIZE cell (mark PL029)"),
    _e(2, "002", FIELD_SECTION_IDENTITY, None,
       "75x6.0SHS is a token the catalogue carries no row for — the identity is not established.",
       unresolved=True),
    _e(2, "", FIELD_DRAWING_NUMBER, "002", _SHEET.format(page=2)),
    _e(2, "", FIELD_REVISION, "A", _SHEET.format(page=2) + " title block"),
    _e(2, "", FIELD_MATERIAL, "300", "Selby sheet 002 shop material list grade column"),

    # ---- sheet 003 ------------------------------------------------------------------------
    _e(3, "003", FIELD_SECTION, "75X6.0SHS", "Selby sheet 003 material list SIZE cell (mark 003)"),
    _e(3, "PL002", FIELD_SECTION, "130X10FL", f"{_LIST_003}: 'PL002 130X10FL 300 210 1 0.06 2.1'"),
    _e(3, "PL002", FIELD_LENGTH_MM, 210, f"{_LIST_003}: 'PL002 130X10FL 300 210 1 0.06 2.1'"),
    _e(3, "PL002", FIELD_QUANTITY, 1, f"{_LIST_003}: 'PL002 130X10FL 300 210 1 0.06 2.1'"),
    _e(3, "PL030", FIELD_SECTION, "130X12FL", "Selby sheet 003 material list SIZE cell (mark PL030)"),
    _e(3, "PL002", FIELD_HOLE_COUNT, 4, "Selby sheet 003 PL002 plate detail: four '18' leaders"),
    _e(3, "PL002", FIELD_HOLE_DIAMETER_MM, 18, "Selby sheet 003 PL002 plate detail: four '18' leaders"),
    _e(3, "", FIELD_DRAWING_NUMBER, "003", _SHEET.format(page=3)),
    _e(3, "", FIELD_REVISION, "A", _SHEET.format(page=3) + " title block"),
    _e(3, "", FIELD_MATERIAL, "300", _LIST_003 + " grade column"),

    # ---- sheet 004 ------------------------------------------------------------------------
    _e(4, "004", FIELD_SECTION, "75X6.0SHS", "Selby sheet 004 material list SIZE cell (mark 004)"),
    _e(4, "PL031", FIELD_SECTION, "130X12FL", "Selby sheet 004 material list SIZE cell (mark PL031)"),
    _e(4, "", FIELD_DRAWING_NUMBER, "004", _SHEET.format(page=4)),
    _e(4, "", FIELD_REVISION, "A", _SHEET.format(page=4) + " title block"),

    # ---- sheet 005 ------------------------------------------------------------------------
    _e(5, "005", FIELD_SECTION, "310UB40", "Selby sheet 005: the carrier prints 310UB40"),
    _e(5, "005", FIELD_SECTION_IDENTITY, None,
       "310UB40's catalogue identity is NOT authorised (the live catalogue answers only by "
       "substitution to 310UB40.4) — the drawing does not establish the identity.", unresolved=True),
    _e(5, "PL008", FIELD_SECTION, "180X20FL", f"{_LIST_005}: 'PL008 180X20FL 300 340 1 0.14 9.6'"),
    _e(5, "PL008", FIELD_LENGTH_MM, 340, f"{_LIST_005}: 'PL008 180X20FL 300 340 1 0.14 9.6'"),
    _e(5, "PL008", FIELD_QUANTITY, 1, f"{_LIST_005}: 'PL008 180X20FL 300 340 1 0.14 9.6'"),
    _e(5, "PL008", FIELD_HOLE_COUNT, 4, "Selby sheet 005 PL008 plate detail: '4 x 22'"),
    _e(5, "PL008", FIELD_HOLE_DIAMETER_MM, 22, "Selby sheet 005 PL008 plate detail: '4 x 22'"),
    _e(5, "PL018", FIELD_SECTION, "160X10PL", "Selby sheet 005 VIEW B-B four-member connection"),
    _e(5, "PL032", FIELD_SECTION, "165X10PL", "Selby sheet 005 VIEW B-B four-member connection"),
    _e(5, "PL025", FIELD_SECTION, "81X10PL", "Selby sheet 005 VIEW B-B four-member connection"),
    _e(5, "CL004", FIELD_SECTION, "90X10EA", "Selby sheet 005 A-A (CL004 90X10EA)"),
    _e(5, "", FIELD_DRAWING_NUMBER, "005", _SHEET.format(page=5)),
    _e(5, "", FIELD_REVISION, "A", _SHEET.format(page=5) + " title block"),
    _e(5, "", FIELD_MATERIAL, "300", _LIST_005 + " grade column"),

    # ---- sheet 008 ------------------------------------------------------------------------
    _e(8, "008", FIELD_SECTION, "310UB40", "Selby sheet 008: the carrier prints 310UB40"),
    _e(8, "008", FIELD_SECTION_IDENTITY, None,
       "310UB40's catalogue identity is NOT authorised — the drawing does not establish it.",
       unresolved=True),
    _e(8, "PL008", FIELD_SECTION, "180X20FL", "Selby sheet 008 material list SIZE cell (mark PL008)"),
    _e(8, "PL008", FIELD_LENGTH_MM, 340, "Selby sheet 008 material list: 'PL008 180X20FL 300 340 1'"),
    _e(8, "008", FIELD_LENGTH_MM, None,
       "the two issues disagree (For Approval 4541 mm; archived For Construction 4540 mm) and the "
       "governing issue is unconfirmed — no length is scored correct.", unresolved=True),
    _e(8, "", FIELD_DRAWING_NUMBER, "008", _SHEET.format(page=8)),
    _e(8, "", FIELD_REVISION, "A", _SHEET.format(page=8) + " title block"),
    _e(8, "", FIELD_MATERIAL, "300", "Selby sheet 008 shop material list grade column"),

    # ---- sheet 013 / 015: the sheet's own number, where the capture added a stray suffix ----
    _e(13, "", FIELD_DRAWING_NUMBER, "013", _SHEET.format(page=13)),
    _e(15, "", FIELD_DRAWING_NUMBER, "015", _SHEET.format(page=15)),

    # ---- sheet 032 ------------------------------------------------------------------------
    _e(32, "032", FIELD_SECTION, "250X90PFC", f"{_LIST_032}: '032 250X90PFC 300 6590 1 5.57 233.9'"),
    _e(32, "032", FIELD_LENGTH_MM, 6590, f"{_LIST_032}: '032 250X90PFC 300 6590 1 5.57 233.9'"),
    _e(32, "032", FIELD_QUANTITY, 1, f"{_LIST_032}: '032 250X90PFC 300 6590 1 5.57 233.9'"),
    _e(32, "", FIELD_DRAWING_NUMBER, "032", _SHEET.format(page=32)),
)
