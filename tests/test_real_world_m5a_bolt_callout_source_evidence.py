"""M5A SOURCE EVIDENCE — S401 Rev E, page 12: Detail 26/S101, and the 38/S101 finding.

WHY THIS FILE EXISTS
====================
The M5A output-path test (`test_real_world_m5a_bolt_callout_production.py`) is a fully
SYNTHETIC fixture: test document, test address, test members/plate/holes. This file is the
voice of the REAL Sarsfield evidence, kept separate so no synthetic row can be mistaken for a
source reading.

WHAT THE SOURCE ACTUALLY ESTABLISHES (five-reviewer evidence pass, 2026-10-23)
=============================================================================
Original source: /Users/chad/sarsfield-source/38958_60 Sarsfield Structural drawings.pdf,
13 pages, A1, SHA-256 2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7
(the pinned audit hash). Page 12 is S401 Rev E, `STEEL DETAILS SHEET`. The PDF has no text
layer; every printed string is a vector outline.

  * Detail 26/S101 — the human audit transcribes the literal `'4 - M20 8.8/S BOLTS'` in the
    S401 fastener sweep (app/accuracy/sarsfield_set.py:311). It is a MASONRY-WALL detail
    (`'MASONRY WALL'`, capture `connection_type: "bolted to masonry wall"`,
    `connects_members: []`), so it is genuine SOURCE EVIDENCE for the bolt contract but NOT a
    steel-to-steel connection and NOT a geometry case.
  * Detail 38/S101 — a genuinely steel-to-steel detail (B15 250UC73, B16 75x5 SHS, B17
    250 SHS; plate `250x240x10PL END PLATE`, `10mm STIFFENER PL EACH SIDE`, `6 FWAR`).
    The page appears to print `4 - M20 8.8/S BOLTS`, but the HUMAN AUDIT PINS ONLY THE GRADE
    FRAGMENT `'8.8/S BOLTS'` (sarsfield_set.py:437-440). There is no 38/S101 entry in the
    fastener-size or grade sweeps, so quantity `4` and nominal `M20` are not human-pinned.
    The detail prints NO hole callout, diameter, count-as-holes, centres, datum, edge
    distances or dimension chain, and states no attachment face/orientation. Member lengths,
    quantities and assembly references are not stated; B17's wall thickness is read as
    `250x250x5 SHS` by one reviewer and `250x250x8 SHS` by another (UNRESOLVED). The capture
    misses the 240 plate dimension and the weld notes.

CONSEQUENCE
===========
38/S101 cannot serve as a genuine M5A acceptance case today: promoting it would require
inventing the callout quantity/nominal, a hole pattern, membership, placements and location.
The engine is ready for the literal (the parser accepts it); the missing gate is a human
transcription and the connection geometry itself.

PROOF KIND: pure contracts + captured fixtures; no database, Storage, network or migration.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from app.accuracy.sarsfield_set import (
    FIELD_DETAIL_BOLT_GRADE,
    FIELD_DETAIL_BOLT_SIZES,
    FIELD_DETAIL_CONTENT,
    SARSFIELD_EXPECTATIONS,
)
from app.accuracy.sarsfield_regions import SOURCE_PDF_SHA256
from app.cad_engine.bolt_specification import (
    BOLT_BINDING_DETAIL_MISMATCH,
    BOLT_BINDING_DRAWING_MISMATCH,
    BOLT_BINDING_PAGE_MISMATCH,
    BOLT_BINDING_SOURCE_SHA_MISMATCH,
    BOLT_BINDING_SOURCE_SHA_UNAVAILABLE,
    bolt_binding_reasons,
    parse_bolt_callout,
)
from app.cad_engine.source_address import SourceAddress

REPO = Path(__file__).resolve().parents[1]
CAPTURE = REPO / "tests" / "data" / "sarsfield_structural_page_extractions.json"
ORIGINAL_PDF = (
    Path.home() / "sarsfield-source" / "38958_60 Sarsfield Structural drawings.pdf")

#: The human-transcribed literal at S401 Rev E, page 12, Detail 26/S101
#: (app/accuracy/sarsfield_set.py:311). Quoted verbatim; the grade token is NOT interpreted.
HUMAN_LITERAL_26 = "4 - M20 8.8/S BOLTS"
DRAWING_ID = "SARSFIELD-S401"


def _address(detail: str, **overrides) -> SourceAddress:
    values = dict(
        document_sha256=SOURCE_PDF_SHA256,
        drawing_id=DRAWING_ID,
        drawing_number="S401",
        revision="E",
        page_number=12,
        detail_reference=detail,
    )
    values.update(overrides)
    return SourceAddress(**values)


def _page_12() -> dict:
    pages = json.loads(CAPTURE.read_text())
    return next(page for page in pages if page.get("page_number") == 12)


def _connection(page: dict, detail: str) -> dict:
    return next(
        conn for conn in page.get("raw_connections") or []
        if conn.get("detail_reference") == detail)


def _source_texts(mark: str) -> list[str]:
    return [
        expectation.source
        for expectations in SARSFIELD_EXPECTATIONS.values()
        for expectation in expectations
        if expectation.mark == mark
    ]


def _expectations(mark: str, field: str):
    return [
        expectation
        for expectations in SARSFIELD_EXPECTATIONS.values()
        for expectation in expectations
        if expectation.mark == mark and expectation.field == field
    ]


# ======================================================================================
# 1. The human-transcribed 26/S101 callout — source evidence, not an AI observation.
# ======================================================================================
def test_the_human_transcription_of_26_binds_to_the_real_s401_identity():
    specification = parse_bolt_callout(HUMAN_LITERAL_26, source_address=_address("26/S101"))
    assert specification.source_callout == HUMAN_LITERAL_26
    assert (specification.quantity, specification.nominal_size) == (4, "M20")
    # VERBATIM: the `/S` is printed and is never split, dropped or interpreted.
    assert specification.grade_token == "8.8/S"
    assert "grade_token_meaning" in specification.not_asserted
    assert "actual_diameter" in specification.not_asserted
    assert "hardware_supplied" in specification.not_asserted

    reasons = bolt_binding_reasons(
        specification,
        recorded_drawing_id=DRAWING_ID,
        recorded_page=12,
        recorded_detail_reference="26/S101",
        recorded_drawing_number="S401",
        recorded_revision="E",
        server_document_sha256=SOURCE_PDF_SHA256,
    )
    assert reasons == ()


def test_the_human_sweep_actually_quotes_the_whole_26_literal():
    sizes = _expectations("26/S101", FIELD_DETAIL_BOLT_SIZES)
    assert len(sizes) == 1
    assert sizes[0].expected == "M20"
    assert HUMAN_LITERAL_26 in sizes[0].source
    assert "MASONRY WALL" in sizes[0].source


@pytest.mark.parametrize("override, reason", [
    ({"drawing_id": "SARSFIELD-S400"}, BOLT_BINDING_DRAWING_MISMATCH),
    ({"page_number": 13}, BOLT_BINDING_PAGE_MISMATCH),
    ({"detail_reference": "38/S101"}, BOLT_BINDING_DETAIL_MISMATCH),
    ({"document_sha256": "b" * 64}, BOLT_BINDING_SOURCE_SHA_MISMATCH),
])
def test_a_different_source_address_is_refused(override, reason):
    specification = parse_bolt_callout(
        HUMAN_LITERAL_26, source_address=_address("26/S101", **override))
    reasons = bolt_binding_reasons(
        specification,
        recorded_drawing_id=DRAWING_ID,
        recorded_page=12,
        recorded_detail_reference="26/S101",
        recorded_drawing_number="S401",
        recorded_revision="E",
        server_document_sha256=SOURCE_PDF_SHA256,
    )
    assert reason in reasons


def test_a_declared_digest_the_server_cannot_corroborate_is_refused():
    specification = parse_bolt_callout(HUMAN_LITERAL_26, source_address=_address("26/S101"))
    reasons = bolt_binding_reasons(
        specification,
        recorded_drawing_id=DRAWING_ID,
        recorded_page=12,
        recorded_detail_reference="26/S101",
        recorded_drawing_number="S401",
        recorded_revision="E",
        server_document_sha256=None,
    )
    assert BOLT_BINDING_SOURCE_SHA_UNAVAILABLE in reasons


# ======================================================================================
# 2. The AI capture is an observation: it drops `/S` and authorizes nothing.
# ======================================================================================
def test_the_ai_capture_grade_is_not_the_source_token():
    capture = _connection(_page_12(), "26/S101")
    assert capture["connects_members"] == []
    assert capture["connection_type"] == "bolted to masonry wall"
    observed = capture["bolts"]
    assert observed == [{"quantity": 4, "size": "M20", "grade": "8.8"}]
    # The capture's grade is `8.8`; the source token is `8.8/S`. The spec never takes the
    # capture's value, and the capture is never parsed into a specification.
    assert observed[0]["grade"] != "8.8/S"
    specification = parse_bolt_callout(HUMAN_LITERAL_26, source_address=_address("26/S101"))
    assert specification.grade_token == "8.8/S"


# ======================================================================================
# 3. 38/S101 — a genuine steel-to-steel detail that is NOT yet an M5A case.
# ======================================================================================
def test_the_38_literal_parses_but_the_human_audit_pins_only_the_grade_fragment():
    specification = parse_bolt_callout(
        HUMAN_LITERAL_26, source_address=_address("38/S101"))
    assert (specification.quantity, specification.nominal_size) == (4, "M20")

    # The human record does NOT pin quantity or nominal size at 38/S101: there is no
    # fastener-size and no fastener-grade expectation for that detail.
    assert _expectations("38/S101", FIELD_DETAIL_BOLT_SIZES) == []
    assert _expectations("38/S101", FIELD_DETAIL_BOLT_GRADE) == []
    content = _expectations("38/S101", FIELD_DETAIL_CONTENT)
    assert len(content) == 1
    assert content[0].expected == "bolted end plate"
    assert "8.8/S BOLTS" in content[0].source
    # The human record quotes the grade fragment only; it never quotes `4 - M20`.
    assert "4 - M20" not in content[0].source
    assert not any("4 - M20" in text for text in _source_texts("38/S101"))


def test_the_38_capture_is_an_observation_with_missing_geometry():
    page = _page_12()
    capture = _connection(page, "38/S101")
    assert capture["connection_type"] == "bolted end plate"
    # AI observation only: the capture asserts membership; the drawing prints labels, not a
    # membership sentence. This is why membership stays a human decision.
    assert capture["connects_members"] == ["B15", "B17", "B16"]
    assert capture["bolts"] == [{"quantity": 4, "size": "M20", "grade": "8.8"}]
    # The capture has NO hole key at all — hole data is structurally absent, not wrong.
    assert "holes" not in capture
    assert capture["welds"] == []
    assert capture["grid_reference"] is None
    end_plate = next(p for p in capture["plates"] if p["type"] == "end plate")
    assert (end_plate["thickness_mm"], end_plate["width_mm"], end_plate["depth_mm"]) == (
        10, 250, None)
    assert any(p["type"] == "stiffener plate" for p in capture["plates"])

    rows = {
        row["mark"]: row for row in page.get("raw_members") or []
        if row.get("detail_reference") == "38/S101"
    }
    assert set(rows) == {"B15", "B17", "B16"}
    for mark in ("B15", "B17", "B16"):
        assert rows[mark]["length_mm"] is None
    assert rows["B17"]["section"] is None


def test_no_human_source_text_authorizes_38_quantity_or_nominal():
    """The evidence gate: 38 is an engine-ready literal with NO reviewed quantity/size.

    This is the deliberate pin of the evidence-review finding. It must fail loudly if a
    future human transcription adds the full callout to the audit, at which point the case
    may be promoted (subject to the still-missing hole/length/location evidence).
    """
    full = [text for text in _source_texts("38/S101") if "4 - M20" in text]
    assert full == []


# ======================================================================================
# 4. The pinned SHA is the reviewed source file, when the file is present.
# ======================================================================================
@pytest.mark.skipif(not ORIGINAL_PDF.exists(), reason="original S401 PDF not present")
def test_the_pinned_sha_is_the_reviewed_source_pdf():
    digest = hashlib.sha256(ORIGINAL_PDF.read_bytes()).hexdigest()
    assert digest == SOURCE_PDF_SHA256
    assert SOURCE_PDF_SHA256 == (
        "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7")
