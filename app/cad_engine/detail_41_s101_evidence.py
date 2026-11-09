"""M36 — detail 41/S101 original-page verification and feature binding.

Proving ground: S402 page 13 rev B detail 41/S101, binding:

    SS-PT-0014  — 10mm PL + 4 - M16 CHEMSETS
    SS-PT-0013  — 10mm WEB CLEAT + 2 - M16 8.8/S BOLTS
    SS-CX-0024  — the connection represented by detail 41/S101

The function below does not trust the recorded coordinates blindly.  It searches the actual
page evidence extracted from the admitted PDF, requires each recorded vector segment and text
observation to be present, requires each leader to start at its text block and its arrowhead to
touch exactly one target, and requires each hole symbol to align uniquely with the printed
dimension ticks.  Any mismatch raises ``PageVerificationRefused`` and the caller must stop.

Key verified findings:

* the plate outline is a 350 x 250 mm rectangle derived from the printed chains
  170 + 150 + 30 and 40 + 170 + 40 (the page says DO NOT SCALE; no value is scaled);
* the four hole centres are DERIVED from the printed chain ticks and the hole symbols;
* the two M16 8.8/S bolts are leader-bound to the WEB CLEAT only;
* the four M16 chemical anchor sets are leader-bound to the PLATE only;
* no hole diameter is printed — M16 is not a diameter;
* no weld call-out exists in detail 41/S101; the M35 6mm fillet weld claim for SS-PT-0013 is
  not verified and is recorded as a conflict, not admitted;
* no member applicability is printed.
"""
from __future__ import annotations

import dataclasses
from typing import Any, Sequence

from app.cad_engine.component_geometry_engine import ComponentGeometry
from app.cad_engine.connection_geometry_engine import ConnectionGeometry
from app.cad_engine.design_feature_binding import (
    PAGE_VERIFIED,
    DetailBindingResult,
    VerifiedComponentBinding,
    VerifiedConnectionBinding,
    VerifiedFastenerGroup,
    VerifiedFeature,
    VerifiedWeld,
)
from app.cad_engine.design_page_verification import (
    ASSOCIATION_VERIFIED,
    CONFLICTED,
    DERIVED,
    FACT,
    INFERENCE,
    METHOD_OCR,
    METHOD_PAGE_IMAGE,
    METHOD_VECTOR_GLYPH,
    NOT_ESTABLISHED,
    UNRESOLVED,
    DetailIdentity,
    DimensionChainObservation,
    HoleSymbol,
    LeaderBinding,
    PageEvidence,
    PageIdentity,
    PageVerificationRefused,
    TextObservation,
    VectorSegment,
    bind_hole_centres,
    bind_leader,
    derive_dimension_chain,
    distance_point_to_bbox,
    distance_point_to_point,
    segments_in_bbox,
    verify_chain_ticks,
)
from app.cad_engine.geometry_evidence import GeometrySource

__all__ = [
    "EXPECTED_SOURCE_SHA256",
    "PAGE_NUMBER",
    "DRAWING_NUMBER",
    "REVISION",
    "DETAIL_REFERENCE",
    "SCALE",
    "PLATE_OUTLINE_BBOX",
    "CLEAT_ENVELOPE_BBOX",
    "DETAIL_BUBBLE_BBOX",
    "M35_WELD_CONFLICT_ID",
    "verify_and_bind_detail_41_s101",
]

EXPECTED_SOURCE_SHA256 = (
    "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7")
PAGE_NUMBER = 13
DRAWING_NUMBER = "S402"
REVISION = "B"
DETAIL_REFERENCE = "41/S101"
SCALE = "1:10"
PLATE_OUTLINE_BBOX = (1245.1, 221.6, 1344.4, 292.5)
CLEAT_ENVELOPE_BBOX = (1245.1, 203.2, 1296.4, 284.2)
DETAIL_BUBBLE_BBOX = (1306.7, 398.1, 1351.8, 443.2)
DETAIL_REGION = (1140.0, 140.0, 1460.0, 470.0)
M35_WELD_CONFLICT_ID = "M36-SS-PT-0013-WELD-MISATTRIBUTION"
M30B_ANCHOR_CONFLICT_ID = "M30B-SS-PT-0014-ANCHOR-GRADE"

_LEADER_CLEAT = (
    (1295.8, 164.2), (1289.4, 164.2), (1271.2, 228.0))
_LEADER_PLATE = (
    (1294.9, 323.1), (1287.4, 323.1), (1273.7, 295.0))
_HORIZONTAL_TICKS = (1245.1, 1293.2, 1335.8, 1344.4)
_VERTICAL_TICKS = (221.6, 233.0, 281.1, 292.5)
_HORIZONTAL_LABELS = (170.0, 150.0, 30.0)
_VERTICAL_LABELS = (40.0, 170.0, 40.0)


def _source(
    page: PageEvidence, annotation: str, bbox: tuple[float, float, float, float],
) -> GeometrySource:
    return GeometrySource(
        source_id=page.source.source_id,
        file_name=page.source.file_name,
        role=page.source.role,
        drawing_number=page.page.drawing_number,
        revision=page.page.revision,
        page_number=page.page.page_number,
        detail_reference=DETAIL_REFERENCE,
        annotation_reference=annotation,
        bbox=bbox,
        document_sha256=page.source.sha256,
        interpretation=annotation,
        scope_limitation=(
            "page-verified printed observation; no fabrication approval and no "
            "inferred missing parameter."))


def _bbox_close(
    a: Sequence[float], b: Sequence[float], tolerance: float = 1.0,
) -> bool:
    return all(abs(float(x) - float(y)) <= tolerance for x, y in zip(a, b))


def _find_segment(
    segments: Sequence[VectorSegment], bbox: Sequence[float], *,
    tolerance: float = 1.0, min_points: int | None = None,
) -> VectorSegment:
    matches = [
        item for item in segments
        if _bbox_close(item.sbox, bbox, tolerance)
        and (min_points is None or len(item.points) >= min_points)]
    if len(matches) != 1:
        raise PageVerificationRefused(
            "VECTOR_SEGMENT_NOT_UNIQUE",
            f"expected one vector segment at {tuple(bbox)}; found {len(matches)}")
    return matches[0]


def _find_polyline(
    segments: Sequence[VectorSegment], points: Sequence[tuple[float, float]], *,
    tolerance: float = 0.6,
) -> VectorSegment:
    """Find a polyline in either direction and normalise it text-end → arrow-end."""
    matches: list[VectorSegment] = []
    for item in segments:
        if len(item.points) != len(points):
            continue
        forward = all(
            distance_point_to_point(actual, expected) <= tolerance
            for actual, expected in zip(item.points, points))
        reverse = all(
            distance_point_to_point(actual, expected) <= tolerance
            for actual, expected in zip(reversed(item.points), points))
        if forward:
            matches.append(item)
        elif reverse:
            matches.append(dataclasses.replace(
                item, points=tuple(reversed(item.points))))
    if len(matches) != 1:
        raise PageVerificationRefused(
            "LEADER_NOT_UNIQUE",
            f"expected one leader with {len(points)} points; found {len(matches)}")
    return matches[0]


def _text(page: PageEvidence, observation_id: str) -> TextObservation:
    observation = page.text(observation_id)
    if observation is None:
        raise PageVerificationRefused(
            "TEXT_OBSERVATION_MISSING",
            f"required page observation {observation_id} is absent")
    return observation


def _hole_symbols(
    page: PageEvidence, plate_bbox: Sequence[float],
) -> tuple[HoleSymbol, ...]:
    by_centre: dict[tuple[float, float], list[VectorSegment]] = {}
    for segment in segments_in_bbox(page.segments, plate_bbox):
        if segment.kind != "HOLE_SYMBOL":
            continue
        x0, y0, x1, y1 = segment.sbox
        centre = (round((x0 + x1) / 2, 1), round((y0 + y1) / 2, 1))
        by_centre.setdefault(centre, []).append(segment)
    symbols: list[HoleSymbol] = []
    for index, (centre, items) in enumerate(sorted(by_centre.items()), start=1):
        symbols.append(HoleSymbol(
            symbol_id=f"HOLE-SYMBOL-{index:02d}",
            centre=centre,
            bbox=(
                min(item.sbox[0] for item in items),
                min(item.sbox[1] for item in items),
                max(item.sbox[2] for item in items),
                max(item.sbox[3] for item in items)),
            segment_ids=tuple(item.segment_id for item in items)))
    return tuple(symbols)


def _verified_hole_pattern(
    *, component_id: str, page: PageEvidence, centres: Sequence[Sequence[float]],
    source_annotation: str,
) -> tuple[VerifiedFeature, VerifiedFeature]:
    point_text = ", ".join(
        f"({float(point[0]):g}, {float(point[1]):g})" for point in centres)
    calculation = (
        f"{len(centres)} hole symbols aligned with the printed chain ticks: "
        f"x = 170 and 170 + 150 = 320; y = 40 and 40 + 170 = 210 (from the "
        "bottom edge). The values are the printed chain labels, not scaled "
        "measurements.")
    pattern = VerifiedFeature(
        entity_type="PART", entity_id=component_id, field="hole_pattern",
        value=tuple((float(point[0]), float(point[1])) for point in centres),
        status=DERIVED, unit="mm", calculation=calculation,
        observation_refs=(source_annotation,), vector_refs=(),
        method="VECTOR_SYMBOL_TO_PRINTED_TICK_BINDING")
    count = VerifiedFeature(
        entity_type="PART", entity_id=component_id, field="hole_count",
        value=len(centres), status=DERIVED, unit="count",
        calculation=f"{len(centres)} printed hole symbols = {len(centres)} holes",
        observation_refs=(source_annotation,))
    return pattern, count


def verify_and_bind_detail_41_s101(
    page: PageEvidence, *,
    plate_component: ComponentGeometry,
    cleat_component: ComponentGeometry,
    connection: ConnectionGeometry,
) -> DetailBindingResult:
    if page.source.sha256 != EXPECTED_SOURCE_SHA256:
        raise PageVerificationRefused(
            "SOURCE_SHA_MISMATCH",
            "the page evidence was not extracted from the admitted structural PDF")
    if (
            page.page.page_number != PAGE_NUMBER
            or page.page.drawing_number != DRAWING_NUMBER
            or page.page.revision != REVISION):
        raise PageVerificationRefused(
            "PAGE_IDENTITY_MISMATCH",
            f"page evidence is {page.page.page_number} {page.page.drawing_number} "
            f"rev {page.page.revision}; expected {PAGE_NUMBER} {DRAWING_NUMBER} "
            f"rev {REVISION}")

    # ---------------------------------------------------------------------------------
    # 1. Detail bubble and scale
    # ---------------------------------------------------------------------------------
    bubble = _find_segment(page.segments, DETAIL_BUBBLE_BBOX, tolerance=1.5)
    if len(bubble.points) < 30:
        raise PageVerificationRefused(
            "DETAIL_BUBBLE_INVALID", "the detail bubble circle is not present")
    text_detail = _text(page, "T-DETAIL")
    text_41 = _text(page, "T-DETAIL-41")
    text_s101 = _text(page, "T-S101")
    text_scale = _text(page, "T-SCALE")
    for observation, expected in (
            (text_detail, "DETAIL"), (text_41, "41"),
            (text_s101, "S101"), (text_scale, "1:10")):
        if expected.upper() not in observation.text.upper():
            raise PageVerificationRefused(
                "DETAIL_TEXT_MISMATCH",
                f"expected {expected!r} in {observation.text!r}")
    detail_identity = DetailIdentity(
        detail_reference=DETAIL_REFERENCE, drawing_number=DRAWING_NUMBER,
        revision=REVISION, page_number=PAGE_NUMBER, scale=SCALE,
        bubble_bbox=bubble.sbox,
        text_observations=(
            text_detail.observation_id, text_41.observation_id,
            text_s101.observation_id, text_scale.observation_id),
        vector_refs=(bubble.segment_id,), status=FACT)

    # ---------------------------------------------------------------------------------
    # 2. Outlines
    # ---------------------------------------------------------------------------------
    plate_outline = _find_segment(
        page.segments, PLATE_OUTLINE_BBOX, tolerance=0.5, min_points=4)
    cleat_segments = [
        item for item in segments_in_bbox(page.segments, CLEAT_ENVELOPE_BBOX)
        if item.sbox[0] >= CLEAT_ENVELOPE_BBOX[0] - 0.2
        and item.sbox[2] <= CLEAT_ENVELOPE_BBOX[2] + 0.2
        and item.sbox[1] >= CLEAT_ENVELOPE_BBOX[1] - 0.2
        and item.sbox[3] <= CLEAT_ENVELOPE_BBOX[3] + 0.2
        and item.kind in ("OUTLINE_OR_LEADER", "LINE", "ARROW_OR_TICK")]
    if len(cleat_segments) < 3:
        raise PageVerificationRefused(
            "CLEAT_OUTLINE_MISSING",
            "too little vector cleat geometry exists in the recorded envelope")
    cleat_vector_refs = tuple(item.segment_id for item in cleat_segments)

    # ---------------------------------------------------------------------------------
    # 3. Callout text and leader binding
    # ---------------------------------------------------------------------------------
    cleat_text = _text(page, "T-CLEAT-CALLOUT")
    plate_text = _text(page, "T-PLATE-CALLOUT")
    if "WEB CLEAT" not in cleat_text.text.upper():
        raise PageVerificationRefused(
            "CLEAT_CALLOUT_TEXT", "the cleat callout does not name WEB CLEAT")
    if "PL" not in plate_text.text.upper():
        raise PageVerificationRefused(
            "PLATE_CALLOUT_TEXT", "the plate callout does not name PL")
    if "8.8" not in cleat_text.text:
        raise PageVerificationRefused(
            "BOLT_GRADE_TEXT", "the cleat callout does not print 8.8")
    if "8.8" in plate_text.text:
        raise PageVerificationRefused(
            "ANCHOR_GRADE_TRANSFER",
            "the plate callout contains the 8.8 designation; the bolt/anchor "
            "distinction cannot be verified")

    leader_cleat = _find_polyline(page.segments, _LEADER_CLEAT)
    leader_plate = _find_polyline(page.segments, _LEADER_PLATE)
    cleat_arrow = _find_segment(
        page.segments, (1270.3, 222.3, 1274.0, 230.8), tolerance=0.6)
    plate_arrow = _find_segment(
        page.segments, (1272.5, 292.5, 1277.4, 300.8), tolerance=0.6)
    targets = {
        plate_component.component_id: plate_outline.sbox,
        cleat_component.component_id: CLEAT_ENVELOPE_BBOX,
    }
    binding_cleat = bind_leader(
        leader_cleat, leader_id=leader_cleat.segment_id,
        text_observation=cleat_text, targets=targets,
        arrow_bbox=cleat_arrow.sbox, target_tolerance_pt=3.0,
        target_segments={
            plate_component.component_id: (plate_outline,),
            cleat_component.component_id: tuple(cleat_segments),
        })
    binding_plate = bind_leader(
        leader_plate, leader_id=leader_plate.segment_id,
        text_observation=plate_text, targets=targets,
        arrow_bbox=plate_arrow.sbox, target_tolerance_pt=3.0,
        target_segments={
            plate_component.component_id: (plate_outline,),
            cleat_component.component_id: tuple(cleat_segments),
        })
    if binding_cleat.association_status != ASSOCIATION_VERIFIED or (
            binding_cleat.target_feature_id != cleat_component.component_id):
        raise PageVerificationRefused(
            "CLEAT_LEADER_NOT_BOUND",
            "the WEB CLEAT callout leader does not bind uniquely to the cleat")
    if binding_plate.association_status != ASSOCIATION_VERIFIED or (
            binding_plate.target_feature_id != plate_component.component_id):
        raise PageVerificationRefused(
            "PLATE_LEADER_NOT_BOUND",
            "the PL callout leader does not bind uniquely to the plate")

    # ---------------------------------------------------------------------------------
    # 4. Dimension chains and hole symbols
    # ---------------------------------------------------------------------------------
    h_segments = segments_in_bbox(
        page.segments, (1240.0, 203.0, 1350.0, 210.0))
    v_segments = segments_in_bbox(
        page.segments, (1365.0, 215.0, 1375.0, 300.0))
    horizontal = derive_dimension_chain(
        chain_id="D41-HORIZONTAL", orientation="HORIZONTAL",
        labels=_HORIZONTAL_LABELS, ticks=_HORIZONTAL_TICKS,
        observation_refs=(
            "T-H-170", "T-H-150", "T-H-30"),
        vector_refs=tuple(item.segment_id for item in h_segments))
    vertical = derive_dimension_chain(
        chain_id="D41-VERTICAL", orientation="VERTICAL",
        labels=_VERTICAL_LABELS, ticks=_VERTICAL_TICKS,
        observation_refs=(
            "T-V-40-TOP", "T-V-170", "T-V-40-BOTTOM"),
        vector_refs=tuple(item.segment_id for item in v_segments),
        limitation=(
            "the printed vertical dimensions are rotated; OCR was run on a "
            "rotated high-resolution crop. The values are the printed labels, "
            "not scaled measurements."))
    horizontal_tick_check = verify_chain_ticks(
        horizontal, chain_segments=h_segments)
    vertical_tick_check = verify_chain_ticks(
        vertical, chain_segments=v_segments)
    if not horizontal_tick_check["verified"]:
        raise PageVerificationRefused(
            "HORIZONTAL_TICKS_MISSING", str(horizontal_tick_check))
    if not vertical_tick_check["verified"]:
        raise PageVerificationRefused(
            "VERTICAL_TICKS_MISSING", str(vertical_tick_check))

    hole_symbols = _hole_symbols(page, plate_outline.sbox)
    if len(hole_symbols) != 4:
        raise PageVerificationRefused(
            "HOLE_SYMBOL_COUNT",
            f"expected four hole symbols in the plate outline; found "
            f"{len(hole_symbols)}")
    x_ticks = (
        (1245.1, 0.0), (1293.2, 170.0), (1335.8, 320.0), (1344.4, 350.0))
    y_ticks = (
        (292.5, 0.0), (281.1, 40.0), (233.0, 210.0), (221.6, 250.0))
    hole_bindings = bind_hole_centres(
        x_ticks=x_ticks, y_ticks=y_ticks, hole_symbols=hole_symbols,
        tolerance_pt=1.0)
    if any(item["status"] != DERIVED for item in hole_bindings):
        raise PageVerificationRefused(
            "HOLE_BINDING_AMBIGUOUS",
            "one or more hole symbols do not align uniquely with printed ticks")
    centres = tuple(sorted(
        ((float(item["centre_mm"][0]), float(item["centre_mm"][1]))
         for item in hole_bindings),
        key=lambda point: (point[1], point[0])))
    expected = ((170.0, 40.0), (320.0, 40.0), (170.0, 210.0), (320.0, 210.0))
    if centres != expected:
        raise PageVerificationRefused(
            "HOLE_CENTRES_MISMATCH",
            f"derived hole centres {centres} do not match the printed chain "
            f"binding {expected}")

    # ---------------------------------------------------------------------------------
    # 5. Fastener and weld feature binding
    # ---------------------------------------------------------------------------------
    plate_annotation = "T-PLATE-CALLOUT"
    cleat_annotation = "T-CLEAT-CALLOUT"
    plate_fasteners = (
        VerifiedFeature(
            entity_type="PART", entity_id=plate_component.component_id,
            field="bolt_size", value="M16", status=FACT, unit=None,
            observation_refs=(plate_annotation,), method=METHOD_OCR),
        VerifiedFeature(
            entity_type="PART", entity_id=plate_component.component_id,
            field="bolt_quantity", value=4, status=FACT, unit="count",
            observation_refs=(plate_annotation,), method=METHOD_OCR),
        VerifiedFeature(
            entity_type="PART", entity_id=plate_component.component_id,
            field="fastener_type", value="CHEMICAL_ANCHOR", status=INFERENCE,
            reason=(
                "the printed word is CHEMSETS, read as chemical anchor sets; "
                "the full anchor specification, grade, embedment and "
                "installation are not printed."),
            observation_refs=(plate_annotation,), method=METHOD_OCR),
        VerifiedFeature(
            entity_type="PART", entity_id=plate_component.component_id,
            field="bolt_grade", value=None, status=CONFLICTED,
            conflict_id=M30B_ANCHOR_CONFLICT_ID,
            recorded_value="8.8",
            reason=(
                "detail 41/S101 prints no grade for the four M16 chemical "
                "anchors. The recorded 8.8 value is the M13 capture's "
                "over-read and remains CONFLICTED (M30B)."),
            observation_refs=(plate_annotation,), method=METHOD_OCR),
    )
    cleat_fasteners = (
        VerifiedFeature(
            entity_type="PART", entity_id=cleat_component.component_id,
            field="bolt_size", value="M16", status=FACT, unit=None,
            observation_refs=(cleat_annotation,), method=METHOD_OCR),
        VerifiedFeature(
            entity_type="PART", entity_id=cleat_component.component_id,
            field="bolt_quantity", value=2, status=FACT, unit="count",
            observation_refs=(cleat_annotation,), method=METHOD_OCR),
        VerifiedFeature(
            entity_type="PART", entity_id=cleat_component.component_id,
            field="bolt_grade", value="8.8/S", status=FACT,
            observation_refs=(cleat_annotation,), method=METHOD_OCR,
            limitation=(
                "OCR read the suffix as 5; the printed character is S by vector "
                "glyph shape and page-image observation.")),
        VerifiedFeature(
            entity_type="PART", entity_id=cleat_component.component_id,
            field="fastener_type", value="BOLT", status=FACT,
            observation_refs=(cleat_annotation,), method=METHOD_OCR),
    )

    hole_pattern, hole_count = _verified_hole_pattern(
        component_id=plate_component.component_id, page=page, centres=centres,
        source_annotation="T-PLATE-CALLOUT")
    plate_features = (
        VerifiedFeature(
            entity_type="PART", entity_id=plate_component.component_id,
            field="outline_length_mm", value=350.0, status=DERIVED, unit="mm",
            calculation=horizontal.calculation,
            observation_refs=("T-H-170", "T-H-150", "T-H-30"),
            vector_refs=horizontal.vector_refs,
            method="PRINTED_CHAIN_TOTAL"),
        VerifiedFeature(
            entity_type="PART", entity_id=plate_component.component_id,
            field="outline_width_mm", value=250.0, status=DERIVED, unit="mm",
            calculation=vertical.calculation,
            observation_refs=(
                "T-V-40-TOP", "T-V-170", "T-V-40-BOTTOM"),
            vector_refs=vertical.vector_refs,
            method="PRINTED_CHAIN_TOTAL"),
        VerifiedFeature(
            entity_type="PART", entity_id=plate_component.component_id,
            field="outline_thickness_mm", value=10.0, status=FACT, unit="mm",
            observation_refs=(plate_annotation,), method=METHOD_OCR),
        VerifiedFeature(
            entity_type="PART", entity_id=plate_component.component_id,
            field="coordinate_frame", value="DRAWING_LOCAL_MM",
            status=DERIVED,
            calculation=(
                "the printed dimension chains and the four hole symbols share "
                "the detail's drawing-local millimetre frame; no global project "
                "frame or fabrication orientation is printed."),
            observation_refs=(plate_annotation,), method="PAGE_GEOMETRY"),
        hole_pattern,
        hole_count,
        VerifiedFeature(
            entity_type="PART", entity_id=plate_component.component_id,
            field="hole_diameters_mm", value=None,
            status=NOT_ESTABLISHED, unit="mm",
            reason=(
                "no hole diameter dimension or call-out is printed. The hole "
                "symbols are graphical; the drawing states DO NOT SCALE. M16 is "
                "a nominal anchor size, not a hole diameter."),
            observation_refs=(plate_annotation,)),
    )
    cleat_features = (
        VerifiedFeature(
            entity_type="PART", entity_id=cleat_component.component_id,
            field="outline_length_mm", value=None, status=NOT_ESTABLISHED,
            unit="mm",
            reason=(
                "the web cleat is drawn but no length or depth dimension is "
                "printed; the vector envelope is graphical and the drawing "
                "states DO NOT SCALE."),
            observation_refs=(cleat_annotation,)),
        VerifiedFeature(
            entity_type="PART", entity_id=cleat_component.component_id,
            field="outline_width_mm", value=None, status=NOT_ESTABLISHED,
            unit="mm",
            reason=(
                "the web cleat is drawn but no width dimension is printed; the "
                "vector envelope is not a scaled measurement."),
            observation_refs=(cleat_annotation,)),
        VerifiedFeature(
            entity_type="PART", entity_id=cleat_component.component_id,
            field="outline_thickness_mm", value=10.0, status=FACT, unit="mm",
            observation_refs=(cleat_annotation,), method=METHOD_OCR),
        VerifiedFeature(
            entity_type="PART", entity_id=cleat_component.component_id,
            field="coordinate_frame", value="DRAWING_LOCAL_MM",
            status=DERIVED,
            calculation=(
                "the cleat shares detail 41/S101's drawing-local millimetre "
                "frame; no global frame is printed."),
            observation_refs=(cleat_annotation,), method="PAGE_GEOMETRY"),
        VerifiedFeature(
            entity_type="PART", entity_id=cleat_component.component_id,
            field="hole_pattern", value=None, status=NOT_ESTABLISHED,
            unit="mm",
            reason=(
                "two M16 bolts are drawn on the cleat, but no bolt-hole "
                "positions, pitch, gauge or edge distances are printed."),
            observation_refs=(cleat_annotation,)),
        VerifiedFeature(
            entity_type="PART", entity_id=cleat_component.component_id,
            field="weld_evidence", value=None, status=NOT_ESTABLISHED,
            reason=(
                "detail 41/S101 prints no weld call-out. An absent call-out is "
                "not a no-weld instruction. The M35 6mm fillet weld claim is "
                "not verified and is recorded as a conflict."),
            observation_refs=(cleat_annotation,),
            conflict_id=M35_WELD_CONFLICT_ID),
    )

    plate_binding = VerifiedComponentBinding(
        component_id=plate_component.component_id,
        detail_reference=DETAIL_REFERENCE,
        source_sha256=page.source.sha256,
        features=plate_features,
        fastener_features=plate_fasteners,
        hole_centres_mm=centres,
        hole_centre_derivation=hole_pattern.calculation,
        status=PAGE_VERIFIED,
        observation_refs=(
            "T-PLATE-CALLOUT", "T-H-170", "T-H-150", "T-H-30",
            "T-V-40-TOP", "T-V-170", "T-V-40-BOTTOM", "T-DETAIL-41",
            "T-S101", "T-SCALE"),
        vector_refs=(
            plate_outline.segment_id, *horizontal.vector_refs,
            *vertical.vector_refs,
            *[item.symbol_id for item in hole_symbols]),
        limitations=(
            "hole diameter not printed",
            "anchor grade not printed; M30B conflict preserved",
            "slot/cut-out/notch condition not printed",
            "component orientation and physical quantity not printed",
            "no engineering approval"),
        conflicts=(),
        unresolved=())
    cleat_binding = VerifiedComponentBinding(
        component_id=cleat_component.component_id,
        detail_reference=DETAIL_REFERENCE,
        source_sha256=page.source.sha256,
        features=cleat_features,
        fastener_features=cleat_fasteners,
        hole_centres_mm=(),
        hole_centre_derivation=None,
        status=PAGE_VERIFIED,
        observation_refs=("T-CLEAT-CALLOUT", "T-DETAIL-41", "T-S101"),
        vector_refs=(*cleat_vector_refs, leader_cleat.segment_id),
        limitations=(
            "cleat outline not dimensioned",
            "bolt hole positions not dimensioned",
            "no weld call-out on the detail",
            "no member applicability printed",
            "no engineering approval"),
        conflicts=(
            {
                "conflict_id": M35_WELD_CONFLICT_ID,
                "entity_id": cleat_component.component_id,
                "field": "weld_evidence",
                "recorded_value": "6mm fillet weld",
                "recorded_source": (
                    "M18/M34 weld_evidence citing S402 page 13 rev B detail "
                    "41/S101"),
                "page_verification": (
                    "detail 41/S101 prints no weld call-out. The only 6mm "
                    "fillet weld text in the admitted structural PDF is on "
                    "S401 page 12 within a roof-beam top plate/stud detail and "
                    "is not bound to detail 41/S101 or SS-PT-0013."),
                "status": CONFLICTED,
                "replacement_value_proposed": False,
                "required_resolution": (
                    "Confirm whether SS-PT-0013 requires a weld and, if so, "
                    "provide the welded detail, size and extent. The M35 "
                    "component-associated weld is not admitted by M36."),
            },)
    )

    bolt_grade = VerifiedFeature(
        entity_type="FASTENER_GROUP",
        entity_id=f"{connection.connection_id}-BG-BOLTS",
        field="grade", value="8.8/S", status=FACT,
        observation_refs=(cleat_annotation,), method=METHOD_OCR,
        limitation="OCR read the suffix as 5; the printed character is S.")
    anchor_grade = VerifiedFeature(
        entity_type="FASTENER_GROUP",
        entity_id=f"{connection.connection_id}-BG-ANCHORS",
        field="grade", value=None, status=CONFLICTED,
        conflict_id=M30B_ANCHOR_CONFLICT_ID, recorded_value="8.8",
        reason=(
            "detail 41/S101 prints no grade for the four M16 chemical anchors. "
            "The recorded 8.8 value is not admitted."),
        observation_refs=(plate_annotation,), method=METHOD_OCR)
    bolt_group = VerifiedFastenerGroup(
        group_id=f"{connection.connection_id}-BG-BOLTS",
        connection_id=connection.connection_id, fastener_kind="BOLT",
        nominal_size=VerifiedFeature(
            entity_type="FASTENER_GROUP", entity_id=f"{connection.connection_id}-BG-BOLTS",
            field="nominal_size", value="M16", status=FACT,
            observation_refs=(cleat_annotation,), method=METHOD_OCR),
        quantity=VerifiedFeature(
            entity_type="FASTENER_GROUP", entity_id=f"{connection.connection_id}-BG-BOLTS",
            field="quantity", value=2, status=FACT, unit="count",
            observation_refs=(cleat_annotation,), method=METHOD_OCR),
        grade=bolt_grade,
        hole_diameter=VerifiedFeature(
            entity_type="FASTENER_GROUP", entity_id=f"{connection.connection_id}-BG-BOLTS",
            field="hole_diameter_mm", value=None, status=NOT_ESTABLISHED,
            unit="mm",
            reason=(
                "no bolt-hole diameter is printed. M16 is a nominal bolt size, "
                "not a hole diameter."),
            observation_refs=(cleat_annotation,)),
        positions=(),
        position_derivation=None,
        part_ids=(cleat_component.component_id,),
        scope=(
            "the two M16 8.8/S bolts are leader-bound to the 10mm WEB CLEAT "
            "callout. Their hole positions are not dimensioned."),
        extra_fields=(
            VerifiedFeature(
                entity_type="FASTENER_GROUP",
                entity_id=f"{connection.connection_id}-BG-BOLTS",
                field="edge_distance_mm", value=None, status=NOT_ESTABLISHED,
                unit="mm", reason="no edge distance is printed."),
            VerifiedFeature(
                entity_type="FASTENER_GROUP",
                entity_id=f"{connection.connection_id}-BG-BOLTS",
                field="pitch_mm", value=None, status=NOT_ESTABLISHED,
                unit="mm", reason="no pitch is printed."),
            VerifiedFeature(
                entity_type="FASTENER_GROUP",
                entity_id=f"{connection.connection_id}-BG-BOLTS",
                field="gauge_mm", value=None, status=NOT_ESTABLISHED,
                unit="mm", reason="no gauge is printed."),
        ))
    anchor_group = VerifiedFastenerGroup(
        group_id=f"{connection.connection_id}-BG-ANCHORS",
        connection_id=connection.connection_id,
        fastener_kind="CHEMICAL_ANCHOR",
        nominal_size=VerifiedFeature(
            entity_type="FASTENER_GROUP", entity_id=f"{connection.connection_id}-BG-ANCHORS",
            field="nominal_size", value="M16", status=FACT,
            observation_refs=(plate_annotation,), method=METHOD_OCR),
        quantity=VerifiedFeature(
            entity_type="FASTENER_GROUP", entity_id=f"{connection.connection_id}-BG-ANCHORS",
            field="quantity", value=4, status=FACT, unit="count",
            observation_refs=(plate_annotation,), method=METHOD_OCR),
        grade=anchor_grade,
        hole_diameter=VerifiedFeature(
            entity_type="FASTENER_GROUP", entity_id=f"{connection.connection_id}-BG-ANCHORS",
            field="hole_diameter_mm", value=None, status=NOT_ESTABLISHED,
            unit="mm",
            reason=(
                "no anchor hole diameter is printed. M16 is a nominal anchor "
                "size, not a hole diameter."),
            observation_refs=(plate_annotation,)),
        positions=centres,
        position_derivation=hole_pattern.calculation,
        part_ids=(plate_component.component_id,),
        scope=(
            "the four M16 chemical anchor sets are leader-bound to the 10mm PL "
            "callout. Their positions follow the printed hole-tick chain; "
            "grade, embedment and installation are not printed."),
        extra_fields=(
            VerifiedFeature(
                entity_type="FASTENER_GROUP",
                entity_id=f"{connection.connection_id}-BG-ANCHORS",
                field="embedment_mm", value=None, status=NOT_ESTABLISHED,
                unit="mm", reason="no anchor embedment is printed."),
            VerifiedFeature(
                entity_type="FASTENER_GROUP",
                entity_id=f"{connection.connection_id}-BG-ANCHORS",
                field="installation_requirement", value=None,
                status=NOT_ESTABLISHED,
                reason="no anchor installation requirement is printed."),
        ))

    weld_verification = {
        "detail_reference": DETAIL_REFERENCE,
        "detail_has_weld_callout": False,
        "m35_recorded_claim": "6mm fillet weld on SS-PT-0013",
        "m35_claim_citation": "S402 page 13 rev B detail 41/S101",
        "verified_status": NOT_ESTABLISHED,
        "conflict_id": M35_WELD_CONFLICT_ID,
        "conflict_status": CONFLICTED,
        "replacement_value_proposed": False,
        "page_12_observation": {
            "page_number": 12,
            "drawing_number": "S401",
            "bbox_pt": [397.78, 1360.38, 501.82, 1439.57],
            "text": "REWELD WITH CONTINUOUS 6mm FILLET WELD ALL ROUND",
            "binding": (
                "bound by leaders to a roof-beam top plate/stud detail; not "
                "detail 41/S101 and not SS-PT-0013"),
        },
        "statement": (
            "No weld call-out is printed in detail 41/S101. Absence of a weld "
            "call-out is NOT a no-weld instruction. The M35 component-associated "
            "6mm fillet weld is not admitted by M36; it remains a recorded "
            "conflict requiring engineer resolution."),
    }
    member_applicability = {
        "status": NOT_ESTABLISHED,
        "member_marks": [],
        "statement": (
            "detail 41/S101 prints no member mark or assembly applicability. The "
            "drawn I-section is a section, not a member identity. Drawing-set "
            "proximity is not applicability evidence."),
        "observation_refs": ("T-DETAIL-41", "T-S101"),
    }

    connection_features = (
        VerifiedFeature(
            entity_type="CONNECTION", entity_id=connection.connection_id,
            field="connection_type", value="bolted", status=FACT,
            observation_refs=("T-PLATE-CALLOUT", "T-CLEAT-CALLOUT"),
            method=METHOD_OCR),
        VerifiedFeature(
            entity_type="CONNECTION", entity_id=connection.connection_id,
            field="detail_reference", value=DETAIL_REFERENCE, status=FACT,
            observation_refs=("T-DETAIL-41", "T-S101"),
            vector_refs=(bubble.segment_id,), method="DETAIL_BUBBLE"),
        VerifiedFeature(
            entity_type="CONNECTION", entity_id=connection.connection_id,
            field="member_association", value=None, status=NOT_ESTABLISHED,
            reason=member_applicability["statement"],
            observation_refs=("T-DETAIL-41", "T-S101")),
        VerifiedFeature(
            entity_type="CONNECTION", entity_id=connection.connection_id,
            field="interface_face", value=None, status=NOT_ESTABLISHED,
            reason=(
                "no interface face or orientation label is printed; the drawn "
                "section is graphical context, not a fabrication interface."),
            observation_refs=("T-DETAIL-41",)),
        VerifiedFeature(
            entity_type="CONNECTION", entity_id=connection.connection_id,
            field="interface_orientation", value=None, status=NOT_ESTABLISHED,
            reason="no connection orientation or coordinate frame is printed.",
            observation_refs=("T-DETAIL-41",)),
    )
    connection_binding = VerifiedConnectionBinding(
        connection_id=connection.connection_id,
        detail_reference=DETAIL_REFERENCE,
        source_sha256=page.source.sha256,
        features=connection_features,
        fastener_groups=(bolt_group, anchor_group),
        welds=(),
        status=PAGE_VERIFIED,
        observation_refs=(
            "T-CLEAT-CALLOUT", "T-PLATE-CALLOUT", "T-DETAIL-41", "T-S101"),
        vector_refs=(
            plate_outline.segment_id, *cleat_vector_refs,
            leader_cleat.segment_id, leader_plate.segment_id,
            bubble.segment_id),
        limitations=(
            "member applicability not printed",
            "interface face/orientation not printed",
            "no weld call-out printed",
            "no engineering approval"),
        conflicts=(
            cleat_binding.conflicts[0],
            {
                "conflict_id": M30B_ANCHOR_CONFLICT_ID,
                "entity_id": "SS-PT-0014",
                "field": "bolt_grade",
                "recorded_value": "8.8",
                "status": CONFLICTED,
                "admitted": False,
                "replacement_value_proposed": False,
                "statement": (
                    "the four M16 chemical anchors remain grade-conflicted; the "
                    "two M16 8.8/S bolts are a separate FACT group."),
            },
        ),
        unresolved=())

    unresolved = (
        {
            "candidate_id": "U-SECTION-MARKER-6",
            "bbox_pt": [1155.0, 215.0, 1257.4, 245.4],
            "observation": "section cut marker 6 with a leader/arrow to the left",
            "status": UNRESOLVED,
            "reason": (
                "it is a section cut marker, not a weld size or fastener "
                "callout; it is not bound to a geometry value"),
        },
        {
            "candidate_id": "U-CLEAT-ENVELOPE",
            "bbox_pt": list(CLEAT_ENVELOPE_BBOX),
            "observation": "graphical cleat envelope",
            "status": UNRESOLVED,
            "reason": (
                "the cleat outline is drawn but not dimensioned; the envelope "
                "is not a scaled measurement"),
        },
        {
            "candidate_id": "U-HOLE-SYMBOL-SIZE",
            "bbox_pt": list(hole_symbols[0].bbox),
            "observation": "graphical hole symbol size",
            "status": UNRESOLVED,
            "reason": (
                "the symbol size is graphical; the page states DO NOT SCALE and "
                "no diameter is printed"),
        },
        {
            "candidate_id": "U-PAGE12-WELD",
            "bbox_pt": [397.78, 1360.38, 501.82, 1439.57],
            "observation": "6mm FILLET WELD ALL ROUND on S401 page 12",
            "status": UNRESOLVED,
            "reason": (
                "the observation is on another drawing page and is bound to a "
                "roof-beam top plate/stud detail, not detail 41/S101"),
        },
    )
    conflicts = (
        cleat_binding.conflicts[0],
        connection_binding.conflicts[1],
    )

    return DetailBindingResult(
        detail=detail_identity,
        component_bindings=(plate_binding, cleat_binding),
        connection_bindings=(connection_binding,),
        leaders=(binding_cleat, binding_plate),
        chains=(horizontal, vertical),
        hole_bindings=hole_bindings,
        hole_symbols=hole_symbols,
        fastener_verification=(
            bolt_group.as_dict(), anchor_group.as_dict()),
        weld_verification=weld_verification,
        member_applicability=member_applicability,
        unresolved_candidates=unresolved,
        conflicts=conflicts,
        page_evidence=page,
    )
