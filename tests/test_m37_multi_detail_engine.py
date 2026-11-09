"""M37 — synthetic tests for multi-detail discovery, callout parsing and binding.

These tests use invented page evidence and never claim real Sarsfield evidence.  Real-drawing
tests live in tests/test_real_world_m37_*.py.
"""
from __future__ import annotations

import math
from pathlib import Path

import pytest

from app.cad_engine.component_geometry_engine import build_component_geometry
from app.cad_engine.connection_geometry_engine import build_connection_geometry
from app.cad_engine.detail_bubble_discovery import (
    AMBIGUOUS,
    BUBBLE_VERIFIED,
    MATCHED,
    DetailBubble,
    assign_words_to_bubbles,
    discover_bubbles,
    match_detail_reference,
    parse_detail_reference,
)
from app.cad_engine.detail_callout_extraction import (
    EMBEDMENT,
    FASTENER,
    SIZE,
    THICKNESS,
    WELD,
    extract_callouts,
    parse_embedment_callouts,
    parse_fastener_callouts,
    parse_size_callouts,
    parse_thickness_callouts,
    parse_weld_callouts,
)
from app.cad_engine.design_page_verification import VectorSegment
from app.cad_engine.detail_bubble_discovery import MATCHED as BUBBLE_MATCHED
from app.cad_engine.multi_detail_binding import (
    ABSENT_FROM_DETAIL,
    BOUND,
    CONFLICT,
    CONFLICTED,
    DetailBinding,
    EntityCoverage,
    apply_component_features,
    apply_connection_features,
    bind_detail,
    build_engineering_queries,
)

PAGE = 12
DRAWING = "S401"
REVISION = "E"


def _word(text: str, x: float, y: float, width: float = 20.0,
          height: float = 9.0, confidence: float = 92.0) -> dict:
    return {
        "text": text,
        "bbox_pt": [x, y, x + width, y + height],
        "confidence": confidence,
    }


def _circle(cx: float, cy: float, radius: float, *, points: int = 40) -> VectorSegment:
    pts = tuple(
        (cx + radius * math.cos(2 * math.pi * i / points),
         cy + radius * math.sin(2 * math.pi * i / points))
        for i in range(points))
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return VectorSegment(
        segment_id="CIRCLE", kind="UNCLASSIFIED", points=pts,
        sbox=(min(xs), min(ys), max(xs), max(ys)), stroke_width=1.0)


def _line(x0: float, y0: float, x1: float, y1: float) -> VectorSegment:
    return VectorSegment(
        segment_id="LINE", kind="LINE", points=((x0, y0), (x1, y1)),
        sbox=(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)),
        stroke_width=1.0)


def _bubble_segments(cx: float, cy: float, radius: float = 22.6):
    circle = _circle(cx, cy, radius)
    underline = _line(cx - radius - 8, cy, cx + radius + 8, cy)
    return circle, underline


# ======================================================================================
# Bubble discovery
# ======================================================================================
def test_bubble_discovery_reads_number_drawing_and_scale():
    circle, underline = _bubble_segments(300.0, 400.0)
    words = (
        _word("DETAIL", 220.0, 380.0, 60.0),
        _word("24", 292.0, 382.0, 16.0),
        _word("S101", 285.0, 400.0, 30.0),
        _word("1:10", 220.0, 402.0, 25.0),
    )
    bubbles = discover_bubbles(
        page_number=PAGE, drawing_number=DRAWING, revision=REVISION,
        segments=(circle, underline), words=words)
    assert len(bubbles) == 1
    bubble = bubbles[0]
    assert bubble.status == BUBBLE_VERIFIED
    assert bubble.detail_number == "24"
    assert bubble.detail_reference == "24/S101"
    assert bubble.scale == "1:10"
    assert bubble.number_source == "PAGE_OCR"


def test_bubble_discovery_uses_targeted_ocr_fallback():
    circle, underline = _bubble_segments(300.0, 400.0)

    def targeted(kind, centre, radius):
        return "24" if kind == "number" else "S101"

    bubbles = discover_bubbles(
        page_number=PAGE, drawing_number=DRAWING, revision=REVISION,
        segments=(circle, underline), words=(), targeted_ocr=targeted)
    assert len(bubbles) == 1
    assert bubbles[0].detail_reference == "24/S101"
    assert bubbles[0].number_source == "TARGETED_OCR"
    assert bubbles[0].drawing_source == "TARGETED_OCR"


def test_circle_without_text_is_partial_not_verified():
    circle, underline = _bubble_segments(300.0, 400.0)
    bubbles = discover_bubbles(
        page_number=PAGE, drawing_number=DRAWING, revision=REVISION,
        segments=(circle, underline), words=())
    assert len(bubbles) == 1
    assert bubbles[0].status != BUBBLE_VERIFIED
    assert bubbles[0].detail_reference is None


def test_reference_matching_prefers_the_cited_page():
    circle_a, underline_a = _bubble_segments(300.0, 400.0)
    circle_b, underline_b = _bubble_segments(300.0, 400.0)
    words_a = (_word("24", 292.0, 382.0, 16.0), _word("S101", 285.0, 400.0, 30.0))
    words_b = (_word("24", 292.0, 382.0, 16.0), _word("S101", 285.0, 400.0, 30.0))
    page_11 = discover_bubbles(
        page_number=11, drawing_number="S303", revision="D",
        segments=(circle_a, underline_a), words=words_a)
    page_12 = discover_bubbles(
        page_number=12, drawing_number="S401", revision="E",
        segments=(circle_b, underline_b), words=words_b)
    match = match_detail_reference(
        page_11 + page_12, "24/S101", preferred_page=11)
    assert match.status == MATCHED
    assert match.bubble.page_number == 11


def test_reference_matching_without_preference_uses_steel_sheet():
    circle_a, underline_a = _bubble_segments(300.0, 400.0)
    circle_b, underline_b = _bubble_segments(300.0, 400.0)
    words = (_word("24", 292.0, 382.0, 16.0), _word("S101", 285.0, 400.0, 30.0))
    bubbles = (
        discover_bubbles(
            page_number=11, drawing_number="S303", revision="D",
            segments=(circle_a, underline_a), words=words)
        + discover_bubbles(
            page_number=12, drawing_number="S401", revision="E",
            segments=(circle_b, underline_b), words=words))
    match = match_detail_reference(bubbles, "24/S101")
    assert match.status == MATCHED
    assert match.bubble.page_number == 12


def test_non_standard_reference_is_not_found():
    match = match_detail_reference((), "refer engineer detail")
    assert match.status == "NOT_FOUND"
    assert match.bubble is None
    assert parse_detail_reference("detail 23") is None


def test_words_are_assigned_to_the_nearest_detail_region():
    circle_a, underline_a = _bubble_segments(300.0, 400.0)
    circle_b, underline_b = _bubble_segments(800.0, 400.0)
    words_a = (_word("24", 292.0, 382.0, 16.0), _word("S101", 285.0, 400.0, 30.0))
    words_b = (_word("25", 792.0, 382.0, 16.0), _word("S101", 785.0, 400.0, 30.0))
    bubbles = (
        discover_bubbles(
            page_number=12, drawing_number="S401", revision="E",
            segments=(circle_a, underline_a), words=words_a)
        + discover_bubbles(
            page_number=12, drawing_number="S401", revision="E",
            segments=(circle_b, underline_b), words=words_b))
    assigned = assign_words_to_bubbles(
        bubbles,
        (_word("180x70x8 CLEAT", 250.0, 320.0, 80.0),
         _word("2-M12 BOLTS", 260.0, 340.0, 70.0),
         _word("50x10 PL", 750.0, 320.0, 60.0)),
        page_number=12)
    texts = [
        word["text"] for items in assigned.values() for word in items]
    assert "180x70x8 CLEAT" in texts
    assert "2-M12 BOLTS" in texts
    assert "50x10 PL" in texts


# ======================================================================================
# Callout parsing
# ======================================================================================
def test_size_callout_forms():
    lxwxt = parse_size_callouts("180x70x8 CLEAT - 600 CRS")
    assert lxwxt[0]["length_mm"] == 180
    assert lxwxt[0]["width_mm"] == 70
    assert lxwxt[0]["thickness_mm"] == 8
    assert lxwxt[0]["dimension_form"] == "LxWxT"
    assert lxwxt[0]["member_type"] == "CLEAT"

    planxthk = parse_size_callouts("250x10 PL")
    assert planxthk[0]["length_mm"] == 250
    assert planxthk[0]["width_mm"] == 10
    assert planxthk[0]["thickness_mm"] is None
    assert planxthk[0]["dimension_form"] == "PLANxTHK"

    compact = parse_size_callouts("250x240x10PL")
    assert compact[0]["dimension_form"] == "LxWxT"
    assert compact[0]["thickness_mm"] == 10

    timber = parse_size_callouts("90x45 TIMBER STUDS")
    assert timber[0]["dimension_form"] == "NON_PLATE"

    shs = parse_size_callouts("75x5 SHS")
    assert shs[0]["dimension_form"] == "NON_PLATE"


def test_thickness_fastener_weld_and_embedment_parsing():
    assert parse_thickness_callouts("10mm BASE PLATE")[0]["thickness_mm"] == 10
    assert parse_thickness_callouts("10mm CAP PL")[0]["member_type"] == "PL"

    bolt = parse_fastener_callouts("2 - M12 BOLTS")[0]
    assert bolt["quantity"] == 2
    assert bolt["nominal_size"] == "M12"
    assert bolt["fastener_type"] == "BOLTS"

    anchor = parse_fastener_callouts("4-M20 8.8/S CHEMSET")[0]
    assert anchor["quantity"] == 4
    assert anchor["nominal_size"] == "M20"
    assert anchor["grade"] == "8.8/S"
    assert anchor["fastener_type"] == "CHEMSET"

    weld = parse_weld_callouts("6mm FILLET WELD ALL ROUND")[0]
    assert weld["size_mm"] == 6
    assert weld["weld_type"] == "fillet"
    assert weld["extent"] == "all round"

    plug = parse_weld_callouts("PLUG WELD TO FLANGE")[0]
    assert plug["weld_type"] == "plug"

    embed = parse_embedment_callouts("DRILL 120 INTO CONC.")[0]
    assert embed["embedment_mm"] == 120


def test_extract_callouts_pairs_size_and_fastener_lines():
    words = (
        _word("180x70x8", 250.0, 300.0, 45.0),
        _word("CLEAT", 300.0, 300.0, 30.0),
        _word("2-M12", 250.0, 314.0, 30.0),
        _word("BOLTS", 284.0, 314.0, 30.0),
    )
    circle, underline = _bubble_segments(300.0, 400.0)
    bubbles = discover_bubbles(
        page_number=12, drawing_number="S401", revision="E",
        segments=(circle, underline),
        words=(_word("24", 292.0, 382.0, 16.0),
               _word("S101", 285.0, 400.0, 30.0)))
    callouts = extract_callouts(
        bubble=bubbles[0], words=words, page_number=12)
    size = next(item for item in callouts if item.kind == SIZE)
    fastener = next(item for item in callouts if item.kind == FASTENER)
    assert fastener.paired_callout_id == size.callout_id


# ======================================================================================
# Binding
# ======================================================================================
def _synthetic_component(part_id: str = "SS-PT-X", **dims):
    length = dims.get("length_mm", 180)
    width = dims.get("width_mm", 70)
    thickness = dims.get("thickness_mm", 8)

    def entry(field, value):
        return {
            "value": value, "status": "A_PRINTED_FACT", "admitted": True,
            "classification": "EXPLICITLY_SUPPORTED", "note": None,
            "source": {
                "source_id": "a006-design-structural-38958",
                "drawing_number": "S401", "revision": "E", "page_number": 12,
                "detail_reference": "24/S101", "document_sha256": "0" * 64,
                "field": field,
            },
        }

    row = {
        "part_id": part_id, "source_component_id": "SYN",
        "description": "SYNTHETIC", "kind": "CLEAT", "quantity": None,
        "missing_fields": [], "connection_ids": [],
        "field_evidence": {
            "outline_length_mm": entry("outline_length_mm", length),
            "outline_width_mm": entry("outline_width_mm", width),
            "outline_thickness_mm": entry("outline_thickness_mm", thickness),
        },
    }
    return build_component_geometry(
        row, source_files={"a006-design-structural-38958": "drawings.pdf"},
        source_roles={"a006-design-structural-38958": "DESIGN_STRUCTURAL"})


def _synthetic_binding():
    circle, underline = _bubble_segments(300.0, 400.0)
    bubbles = discover_bubbles(
        page_number=12, drawing_number="S401", revision="E",
        segments=(circle, underline),
        words=(_word("24", 292.0, 382.0, 16.0),
               _word("S101", 285.0, 400.0, 30.0)))
    words = (
        _word("180x70x8", 250.0, 300.0, 45.0),
        _word("CLEAT", 300.0, 300.0, 30.0),
        _word("2-M12", 250.0, 314.0, 30.0),
        _word("BOLTS", 284.0, 314.0, 30.0),
    )
    callouts = extract_callouts(
        bubble=bubbles[0], words=words, page_number=12)
    components = {"SS-PT-X": {
        "part_id": "SS-PT-X", "kind": "CLEAT",
        "length_mm": 180, "width_mm": 70, "thickness_mm": 8,
        "bolt_quantity": 2, "bolt_size": "M12", "bolt_grade": None,
        "bolt_type": None}}
    return bind_detail(
        detail_reference="24/S101", bubble=bubbles[0], page_number=12,
        callouts=callouts, component_ids=("SS-PT-X",),
        connection_ids=(), components=components, connections={},
        detail_status=MATCHED)


def test_binding_size_and_paired_fastener_to_the_component():
    binding = _synthetic_binding()
    fields = {(item.entity_id, item.field): item for item in binding.bound_features}
    assert ("SS-PT-X", "outline_length_mm") in fields
    assert ("SS-PT-X", "outline_width_mm") in fields
    assert ("SS-PT-X", "outline_thickness_mm") in fields
    assert ("SS-PT-X", "bolt_quantity") in fields
    assert ("SS-PT-X", "bolt_size") in fields
    assert fields[("SS-PT-X", "bolt_size")].value == "M12"


def test_binding_is_ambiguous_when_two_components_match():
    circle, underline = _bubble_segments(300.0, 400.0)
    bubbles = discover_bubbles(
        page_number=12, drawing_number="S401", revision="E",
        segments=(circle, underline),
        words=(_word("24", 292.0, 382.0, 16.0),
               _word("S101", 285.0, 400.0, 30.0)))
    words = (
        _word("180x70x8", 250.0, 300.0, 45.0),
        _word("CLEAT", 300.0, 300.0, 30.0),
    )
    callouts = extract_callouts(
        bubble=bubbles[0], words=words, page_number=12)
    components = {
        "SS-PT-A": {"part_id": "SS-PT-A", "kind": "CLEAT",
                    "length_mm": 180, "width_mm": 70, "thickness_mm": 8},
        "SS-PT-B": {"part_id": "SS-PT-B", "kind": "CLEAT",
                    "length_mm": 180, "width_mm": 70, "thickness_mm": 8},
    }
    binding = bind_detail(
        detail_reference="24/S101", bubble=bubbles[0], page_number=12,
        callouts=callouts, component_ids=("SS-PT-A", "SS-PT-B"),
        connection_ids=(), components=components, connections={},
        detail_status=MATCHED)
    assert binding.bound_features == ()
    assert binding.unresolved_callouts[0]["status"] == AMBIGUOUS


def test_cross_detail_value_match_is_not_admitted():
    circle, underline = _bubble_segments(300.0, 400.0)
    bubbles = discover_bubbles(
        page_number=12, drawing_number="S401", revision="E",
        segments=(circle, underline),
        words=(_word("29", 292.0, 382.0, 16.0),
               _word("S101", 285.0, 400.0, 30.0)))
    words = (
        _word("250x90x10", 240.0, 300.0, 55.0),
        _word("PL", 300.0, 300.0, 14.0),
    )
    callouts = extract_callouts(
        bubble=bubbles[0], words=words, page_number=12)
    components = {
        "SS-PT-Z": {"part_id": "SS-PT-Z", "kind": "PLATE",
                    "length_mm": 250, "width_mm": 90, "thickness_mm": 10},
    }
    binding = bind_detail(
        detail_reference="29/S101", bubble=bubbles[0], page_number=12,
        callouts=callouts, component_ids=(), connection_ids=(),
        components=components, connections={}, detail_status=MATCHED)
    assert binding.bound_features == ()
    assert binding.unresolved_callouts[0]["candidates"] == ["SS-PT-Z"]
    assert "does not cite this detail" in binding.unresolved_callouts[0]["reason"]


# ======================================================================================
# Application and queries
# ======================================================================================
def test_apply_component_features_sets_fact_with_page_provenance():
    component = _synthetic_component()
    binding = _synthetic_binding()
    features = [
        item for item in binding.bound_features
        if item.entity_id == "SS-PT-X"]
    verified = apply_component_features(
        component, features, drawing_number="S401", revision="E")
    assert verified.verification_status == "MULTI_DETAIL_VERIFIED"
    assert verified.outline.length.status == "FACT"
    assert verified.outline.length.value == 180
    assert verified.outline.length.source.bbox is not None
    assert verified.outline.length.source.detail_reference == "24/S101"


def test_apply_connection_features_updates_the_single_group():
    component = _synthetic_component()
    row = {
        "connection_id": "SS-CX-X", "connection_type": "bolted",
        "detail_reference": "24/S101", "source_id": "a006-design-structural-38958",
        "drawing_number_source": "S401", "revision_source": "E",
        "page_number": 12, "part_ids": ["SS-PT-X"], "connects_members": [],
        "connection_field_evidence": {
            "connection_type": {
                "classification": "FACT", "admitted": True,
                "value": "bolted", "status": "PRINTED"},
            "detail_reference": {
                "classification": "FACT", "admitted": True,
                "value": "24/S101", "status": "PRINTED"},
            "member_association": {
                "classification": "NOT_ESTABLISHED", "admitted": False,
                "value": [], "status": "NOT_ESTABLISHED",
                "statement": "no member applicability"},
        },
        "bolt_evidence": [{
            "classification": "FACT", "quantity": 2,
            "nominal_size": "M12", "grade": None,
            "hole_diameter_mm": None, "hole_centres_mm": None}],
        "weld_evidence": [],
    }
    connection = build_connection_geometry(
        row, components_by_id={"SS-PT-X": component},
        part_rows_by_id={"SS-PT-X": {"part_id": "SS-PT-X"}},
        source_files={"a006-design-structural-38958": "drawings.pdf"},
        source_roles={"a006-design-structural-38958": "DESIGN_STRUCTURAL"})
    binding = _synthetic_binding()
    features = [
        item for item in binding.bound_features
        if item.entity_id == "SS-PT-X" and item.field in (
            "bolt_quantity", "bolt_size")]
    # rebind the features to the connection id for this test
    from app.cad_engine.multi_detail_binding import BoundFeature

    features = [
        BoundFeature(
            entity_type="CONNECTION", entity_id="SS-CX-X",
            field=item.field, value=item.value, unit=item.unit,
            status=item.status, callout_id=item.callout_id,
            detail_reference=item.detail_reference,
            page_number=item.page_number, bbox=item.bbox)
        for item in features]
    verified = apply_connection_features(
        connection, features, drawing_number="S401", revision="E")
    assert verified.verification_status == "MULTI_DETAIL_VERIFIED"
    assert len(verified.fastener_groups) == 1
    group = verified.fastener_groups[0]
    assert group.quantity.value == 2
    assert group.nominal_size.value == "M12"
    assert group.quantity.status == "FACT"


def test_engineering_queries_deduplicate_and_classify():
    component = _synthetic_component()
    binding = _synthetic_binding()
    features = [
        item for item in binding.bound_features
        if item.entity_id == "SS-PT-X"]
    verified = apply_component_features(
        component, features, drawing_number="S401", revision="E")
    coverage = (EntityCoverage(
        entity_type="PART", entity_id="SS-PT-X",
        detail_reference="24/S101", detail_status="MATCHED",
        bubble_page=12, binding_status="BOUND", bound_feature_count=5,
        unresolved_callout_count=0, coverage_status="FEATURE_BOUND"),)
    queries = build_engineering_queries(
        components=(verified,), connections=(), coverage=coverage,
        conflicts=())
    keys = [(item["entity_id"], item["field"]) for item in queries]
    assert len(keys) == len(set(keys))
    assert all(item["blocks_fabrication"] is True for item in queries)
    assert all(item["required_decision"] for item in queries)
    for item in queries:
        assert item["category"] in (
            ABSENT_FROM_DETAIL, CONFLICT, "DETAIL_NOT_LOCATED",
            "NO_DETAIL_REFERENCE", "OUTSIDE_SOURCE_SCOPE", "AMBIGUOUS")
