"""M7 — A SOURCE-BOUND PLATE OUTLINE (CUT / EDGE FEATURES) ON SELBY SHEET 005.

WHAT THIS PROVES
================
The accepted M7 case is Selby C1136 sheet 005 Rev A, page 5, VIEW B-B, PL018
`160X10PL X 298`. The source prints a closed outline whose chains close exactly:

    81 | 64 | 15      across the 160 width   (81+64+15 = 160)
    34 | 264          along the 298 length    (34+264 = 298)
    15 | 252 | 15 | 16 along the same 298     (15+252+15+16 = 298)
    71 | 10           indexing the upper transition (71+10 = 81)

The reviewed polygon has two 15x15 corner chamfers, an 81x34 rectangular step/notch and a
10x16 OBLIQUE corner cut. The 10x16 cut is NOT 45 degrees; the 15x15 corners are 45 degrees
only because both legs are printed equal. The material list and every PL025 callout agree
with PL018's own 160x298 envelope.

PL025's 45-degree cut on the same sheet was REJECTED as a source case: no printed angle, no
datum statement, an 80 vs 81 length conflict, and an undimensioned full-face 45-degree line.
It remains source-reference evidence only and is not modelled here.

PROOF KIND
==========
This is a CAPTURED-FIXTURE, COMPONENT-LEVEL proof: the real source outline, literal callout,
page/detail and SHA are reviewed; the plate component is built, drawn and verified exactly.
The multi-member Selby assembly is NOT claimed for this plate: its through-thickness stack
offsets are explicitly undimensioned, and the reviewed notch removes the corner at which the
existing synthetic PL025 placement touched the plate, so the assembly correctly fails closed
at its contact check. That is a stated limitation, not a fabrication claim.

No database, Storage, migration or network is touched. Engineering approval and fabrication
readiness remain FALSE.
"""
from __future__ import annotations

import math
from pathlib import Path
from types import SimpleNamespace

import pytest
from pypdf import PdfReader

from app.accuracy.selby_sheet_005 import SOURCE_DOCUMENT_SHA256
from app.cad_engine.connections import build_connection_plate
from app.cad_engine.drawing_contracts import (
    format_plate_outline_rows,
    parse_plate_outline_text,
)
from app.cad_engine.drawing_dispatch import SinglePartArtifactExpectation
from app.cad_engine.drawing_output_verification import (
    _plate_outline_check,
    _single_part_identity_check,
)
from app.cad_engine.errors import GeometryValidationError
from app.cad_engine.plate_outline import (
    OUTLINE_BINDING_PAGE_MISMATCH,
    OUTLINE_BINDING_PLATE_MISSING,
    OUTLINE_BINDING_SOURCE_SHA_MISMATCH,
    OUTLINE_DIMENSION_MISMATCH,
    OUTLINE_HOLE_OUTSIDE,
    OUTLINE_SELF_INTERSECTS,
    outline_binding_reasons,
    outline_feature_summary,
    outline_from_mapping,
    outline_geometry_reasons,
    outlines_match,
    polygon_area_mm2,
)
from app.cad_engine.resolution_rerun import _plate_outline_binding_failures
from app.drawing_generator.interface import (
    _measured_plate_holes,
    _measured_plate_outline,
    generate_component_plate_detail_pdf,
)

MARK = "PL018"
SECTION = "160X10PL"
WIDTH = 160.0
LENGTH = 298.0
THICKNESS = 10.0
#: The reviewed vertices, in the plate's (width, length) frame. Every vertex is an
#: intersection of printed chain boundaries; the review's datum/handing decision is the view's
#: lower-left with x = width and y = length.
VERTICES = (
    (0.0, 34.0), (0.0, 298.0), (71.0, 298.0), (81.0, 282.0), (145.0, 282.0),
    (160.0, 267.0), (160.0, 15.0), (145.0, 0.0), (81.0, 0.0), (81.0, 34.0),
)
SOURCE_CALLOUT = "81|64|15; 34|264; 15|252|15|16; 71|10"
CENTRES = ((96.0, 31.0), (236.0, 31.0))  # (along_length, along_width) — the reviewed chains
BINDING = {
    "drawing_id": "SELBY-C1136",
    "page_number": 5,
    "detail_reference": "VIEW B-B",
    "drawing_number": "005",
    "revision": "A",
    "document_sha256": SOURCE_DOCUMENT_SHA256,
}
OUTLINE_MAPPING = {
    "vertices": [list(point) for point in VERTICES],
    "source_callout": SOURCE_CALLOUT,
    "source_binding": dict(BINDING),
    "datum_statement": (
        "Human-reviewed frame: x = plate width 160, y = source length 298, origin at the "
        "view's lower-left, handedness as drawn. The source prints no datum."),
}


def _outline():
    return outline_from_mapping(OUTLINE_MAPPING)


def _annotation(outline) -> tuple[str, str, str]:
    summary = outline_feature_summary(outline)
    # The summary is descriptive; the M3 formatter takes the primitive counts.
    counts = {"CHAMFER_45": 0, "OBLIQUE": 0, "STRAIGHT": 0}
    for segment in outline.segments():
        counts[segment.kind] += 1
    return format_plate_outline_rows(
        vertex_count=len(outline.vertices),
        chamfer_count=counts["CHAMFER_45"],
        oblique_count=counts["OBLIQUE"],
        straight_count=counts["STRAIGHT"],
        callout=outline.source_callout,
        drawing_id=outline.source_address.drawing_id,
        page=outline.source_address.page_number,
        detail=outline.source_address.detail_reference,
    )


def _build(root: Path, *, outline_mapping=None, centres=CENTRES):
    mapping = OUTLINE_MAPPING if outline_mapping is None else outline_mapping
    plate = {
        "width": WIDTH, "height": LENGTH, "thickness": THICKNESS,
        "outline": mapping,
    }
    solid, canonical = build_connection_plate(
        plate, {"quantity": 2, "diameter": 18.0}, centres, MARK)
    outline = outline_from_mapping(mapping)
    lines = _annotation(outline)
    path = root / "FAB-PL018.pdf"
    generate_component_plate_detail_pdf(
        solid, path, mark=MARK, section=SECTION, length_mm=LENGTH, quantity=1,
        drawing_number="FAB-PL018", extra_info_lines=lines,
    )
    return solid, path, outline, lines


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    return _build(tmp_path_factory.mktemp("m7-pl018-outline"))


def _text(path: Path) -> str:
    return " ".join(
        "\n".join(page.extract_text() or "" for page in PdfReader(str(path)).pages).split())


# ======================================================================================
# 1. The reviewed outline is the ACTUAL plate geometry.
# ======================================================================================
def test_the_cut_is_built_into_the_plate_and_preserves_envelope_and_holes(built):
    solid, _path, outline, _lines = built
    bounds = solid.BoundingBox()
    assert (bounds.xlen, bounds.ylen, bounds.zlen) == (WIDTH, LENGTH, THICKNESS)
    assert (bounds.xmin, bounds.ymin) == (0.0, 0.0)

    measured = _measured_plate_outline(solid)
    assert measured is not None
    assert outlines_match(outline.vertices, measured)

    holes = _measured_plate_holes(solid)
    assert [(round(h.center[0], 6), round(h.center[1], 6), round(h.diameter, 6))
            for h in holes] == [(31.0, 96.0, 18.0), (31.0, 236.0, 18.0)]

    expected_volume = (
        polygon_area_mm2(outline.vertices) * THICKNESS
        - 2 * math.pi * (18.0 / 2) ** 2 * THICKNESS)
    assert solid.Volume() == pytest.approx(expected_volume, rel=1e-6)


def test_the_feature_types_stay_distinct(built):
    _solid, _path, outline, _lines = built
    summary = outline_feature_summary(outline)
    assert "2 CHAMFER (EQUAL LEGS)" in summary
    assert "1 OBLIQUE (UNEQUAL LEGS)" in summary
    # The 10x16 cut is explicitly not called 45 degrees.
    assert "45" not in summary


def test_the_component_sheet_prints_the_cut_geometry_and_its_source(built):
    _solid, path, outline, lines = built
    text = _text(path)
    assert "PLATE: 160 × 298 × 10 mm" in text
    assert "HOLES: 2 × Ø18" in text
    for line in lines:
        assert line in text, line
    parsed = parse_plate_outline_text(
        "\n".join(page.extract_text() or "" for page in PdfReader(str(path)).pages))
    assert parsed.occurrences == 1
    assert parsed.vertex_count == 10
    assert (parsed.chamfer_count, parsed.oblique_count, parsed.straight_count) == (2, 1, 7)
    assert parsed.callout == SOURCE_CALLOUT
    assert parsed.source_drawing == "SELBY-C1136"
    assert parsed.source_page == 5
    assert parsed.source_detail == "VIEW B-B"


# ======================================================================================
# 2. The verifier independently checks the drawn outline.
# ======================================================================================
def test_the_verifier_checks_the_measured_outline_and_the_annotation(built):
    solid, path, outline, lines = built
    measured = _measured_plate_outline(solid)
    expectation = SinglePartArtifactExpectation(
        path=path, piece_mark=MARK, section=SECTION, length_mm=LENGTH, quantity=1,
        plate_detail_required=True, plate_dimensions_mm=(WIDTH, LENGTH, THICKNESS),
        hole_groups=((2, 18.0),), chain_values_mm=(96.0, 140.0, 62.0),
        plate_outline=measured, plate_outline_reviewed=outline.vertices,
        plate_outline_annotation=lines,
    )
    identity = _single_part_identity_check(path, expectation)
    assert identity.status == "PASSED", identity.detail
    outline_check = _plate_outline_check(path, expectation)
    assert outline_check is not None
    assert outline_check.status == "PASSED", outline_check.detail


def test_a_printed_outline_without_a_reviewed_record_is_refused(built):
    _solid, path, outline, _lines = built
    expectation = SinglePartArtifactExpectation(
        path=path, piece_mark=MARK, section=SECTION, length_mm=LENGTH, quantity=1,
        plate_detail_required=True, plate_dimensions_mm=(WIDTH, LENGTH, THICKNESS),
        hole_groups=((2, 18.0),), chain_values_mm=(96.0, 140.0, 62.0),
    )
    result = _single_part_identity_check(path, expectation)
    assert result.status == "FAILED"
    assert "PLATE OUTLINE" in result.detail


# ======================================================================================
# 3. Source binding and fail-closed negatives.
# ======================================================================================
def test_the_outline_binds_to_the_real_s401_style_source_address():
    outline = _outline()
    assert outline_binding_reasons(
        outline,
        recorded_drawing_id="SELBY-C1136", recorded_page=5,
        recorded_detail_reference="VIEW B-B", recorded_drawing_number="005",
        recorded_revision="A", server_document_sha256=SOURCE_DOCUMENT_SHA256,
    ) == ()
    assert OUTLINE_BINDING_PAGE_MISMATCH in outline_binding_reasons(
        outline, recorded_drawing_id="SELBY-C1136", recorded_page=6,
        recorded_detail_reference="VIEW B-B", recorded_drawing_number="005",
        recorded_revision="A", server_document_sha256=SOURCE_DOCUMENT_SHA256)
    assert OUTLINE_BINDING_SOURCE_SHA_MISMATCH in outline_binding_reasons(
        outline, recorded_drawing_id="SELBY-C1136", recorded_page=5,
        recorded_detail_reference="VIEW B-B", recorded_drawing_number="005",
        recorded_revision="A", server_document_sha256="b" * 64)


def test_the_reviewed_plate_answer_carries_the_outline_and_refuses_a_wrong_plate_size():
    from app.cad_engine.exception_resolution import (
        ANSWER_PLATE_VALUE,
        _validate_payload,
    )

    payload = {
        "type": "end_plate", "thickness_mm": THICKNESS, "width_mm": WIDTH,
        "depth_mm": LENGTH, "plate_mark": MARK, "hole_pattern_owner_mark": MARK,
        "outline": OUTLINE_MAPPING,
    }
    validated = _validate_payload(ANSWER_PLATE_VALUE, payload)
    assert validated["outline"]["vertices"] == [list(point) for point in VERTICES]

    wrong = dict(payload)
    wrong["width_mm"] = 150.0
    with pytest.raises(ValueError, match="does not describe a valid cut"):
        _validate_payload(ANSWER_PLATE_VALUE, wrong)


def test_a_missing_plate_identity_is_refused_before_geometry(tmp_path):
    package = SimpleNamespace(extraction=SimpleNamespace(
        source_drawing_id="SELBY-C1136", source_page=5, detail_reference="VIEW B-B",
        drawing_number="005", source_revision="A"))
    supplement = SimpleNamespace(
        plate={"width_mm": WIDTH, "depth_mm": LENGTH, "outline": OUTLINE_MAPPING},
        plate_mark=None, plate_hole_centres=CENTRES,
        holes={"diameter_mm": 18.0},
    )
    reasons = _plate_outline_binding_failures(
        package, supplement, SOURCE_DOCUMENT_SHA256)
    assert OUTLINE_BINDING_PLATE_MISSING in reasons


def test_an_outline_that_changes_the_plate_envelope_is_refused(tmp_path):
    broken = dict(OUTLINE_MAPPING)
    # Move every x=160 vertex inward: the polygon no longer retains the plate's width.
    broken["vertices"] = [[min(x, 150.0), y] for x, y in VERTICES]
    with pytest.raises(GeometryValidationError, match="bounding box|extent|OUTLINE"):
        _build(tmp_path / "envelope", outline_mapping=broken)


def test_a_self_intersecting_outline_is_refused(tmp_path):
    broken = dict(OUTLINE_MAPPING)
    broken["vertices"] = [[0, 0], [160, 298], [0, 298], [160, 0]]
    with pytest.raises(GeometryValidationError, match="OUTLINE"):
        _build(tmp_path / "crossing", outline_mapping=broken)


def test_a_hole_inside_the_removed_notch_is_refused(tmp_path):
    with pytest.raises(GeometryValidationError, match="outline"):
        _build(tmp_path / "hole-in-notch", centres=((10.0, 10.0), (236.0, 31.0)))


def test_a_missing_source_callout_is_refused():
    broken = dict(OUTLINE_MAPPING)
    broken = {key: value for key, value in broken.items() if key != "source_callout"}
    with pytest.raises(ValueError, match="source_callout"):
        outline_from_mapping(broken)


def test_an_outline_for_a_different_plate_size_is_refused():
    reasons = outline_geometry_reasons(_outline(), width_mm=150.0, height_mm=LENGTH)
    assert OUTLINE_DIMENSION_MISMATCH in reasons


def test_the_m3_grammar_round_trips_and_counts_duplicates():
    rows = _annotation(_outline())
    parsed = parse_plate_outline_text("\n".join(rows))
    assert parsed.occurrences == 1
    assert parsed.vertex_count == 10
    duplicated = parse_plate_outline_text("\n".join((rows[0], rows[0], rows[1], rows[2])))
    assert duplicated.occurrences == 2
