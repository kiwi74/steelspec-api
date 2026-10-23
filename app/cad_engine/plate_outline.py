"""A SOURCE-SUPPORTED PLATE OUTLINE — ordered vertices, literal callout, source address.

WHY THIS EXISTS
===============
The plate component path builds a rectangle. The Selby C1136 sheet 005 VIEW B-B detail for
PL018 prints a fully chain-closed outline: `81|64|15` across 160, `34|264` along 298 and
`15|252|15|16` along the same 298, with `71|10` indexing the upper transition. Those chains
determine an ordered polygon with two 15x15 corner chamfers, an 81x34 rectangular step/notch
and a 10x16 OBLIQUE corner cut. The 10x16 cut is NOT 45 degrees and must never be labelled so;
the 15x15 corners are 45 degrees only because both legs are equal and printed.

WHAT THIS MODULE DOES
=====================
- Carries the reviewer's ORDERED VERTICES in the plate's own (width, length) frame, the
  LITERAL source callout (the printed chain text), and the source address. The literal is
  evidence of what was read; the vertices are the human-reviewed interpretation. They are
  never converted into one another.
- Validates the outline against the plate's own dimensions: the four extents must be the
  plate rectangle, so a cut can never shrink the bounding box the drawing and the hole frame
  depend on. A self-intersecting, duplicate-vertex, zero-area or out-of-plate outline is
  refused.
- Classifies each edge as STRAIGHT, CHAMFER_45 (equal legs) or OBLIQUE (unequal legs). The
  classification is descriptive only; no angle is inferred for an unequal-leg edge.
- Binds the outline to the recorded drawing/page/detail/number/revision and the server's
  document hash with the same per-term rules the hole contract uses.
- Checks that every reviewed hole lies wholly inside the polygon, not merely inside its
  bounding rectangle.

This module is stdlib-only (plus the shared pure address value object). It has no I/O, no
CadQuery and no database.
"""
from __future__ import annotations

import dataclasses
import math
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.reviewed_core import (
    PROVENANCE_HUMAN_REVIEWED,
    PROVENANCE_HUMAN_SUPPLEMENTED,
)
from app.cad_engine.source_address import (
    ADDRESS_DETAIL_REFERENCE,
    ADDRESS_DOCUMENT_SHA256,
    ADDRESS_DRAWING_ID,
    ADDRESS_DRAWING_NUMBER,
    ADDRESS_PAGE_NUMBER,
    ADDRESS_REVISION,
    FEATURE_PLATE_OUTLINE,
    MATCH_EXACT,
    MATCH_NORMALISED,
    MATCH_SHA,
    MISSING_RECORDED_REFUSES,
    MISSING_RECORDED_SKIPS,
    AddressRule,
    FeatureEvidence,
    SourceAddress,
    address_reasons,
)

__all__ = [
    "EDGE_STRAIGHT",
    "EDGE_CHAMFER_45",
    "EDGE_OBLIQUE",
    "EDGE_KINDS",
    "OUTLINE_VERTEX_COUNT",
    "OUTLINE_DUPLICATE_VERTEX",
    "OUTLINE_DIMENSION_MISMATCH",
    "OUTLINE_SELF_INTERSECTS",
    "OUTLINE_AREA_NOT_POSITIVE",
    "OUTLINE_HOLE_OUTSIDE",
    "OUTLINE_HOLE_BREACHES_EDGE",
    "OUTLINE_BINDING_DRAWING_MISMATCH",
    "OUTLINE_BINDING_PAGE_MISMATCH",
    "OUTLINE_BINDING_DETAIL_MISMATCH",
    "OUTLINE_BINDING_DRAWING_NUMBER_MISMATCH",
    "OUTLINE_BINDING_REVISION_MISMATCH",
    "OUTLINE_BINDING_SOURCE_SHA_MISMATCH",
    "OUTLINE_BINDING_SOURCE_SHA_UNAVAILABLE",
    "OUTLINE_BINDING_MALFORMED",
    "OUTLINE_BINDING_PLATE_MISSING",
    "OUTLINE_BINDING_REASONS",
    "PlateOutlineBindingRefused",
    "PlateOutline",
    "OutlineSegment",
    "outline_from_mapping",
    "outline_geometry_reasons",
    "outline_binding_reasons",
    "outline_segments",
    "outline_feature_summary",
    "outlines_match",
    "hole_clearance_reasons",
    "polygon_area_mm2",
    "point_in_polygon",
]

EDGE_STRAIGHT = "STRAIGHT"
EDGE_CHAMFER_45 = "CHAMFER_45"
EDGE_OBLIQUE = "OBLIQUE"
EDGE_KINDS = (EDGE_STRAIGHT, EDGE_CHAMFER_45, EDGE_OBLIQUE)

OUTLINE_VERTEX_COUNT = "OUTLINE_VERTEX_COUNT"
OUTLINE_DUPLICATE_VERTEX = "OUTLINE_DUPLICATE_VERTEX"
OUTLINE_DIMENSION_MISMATCH = "OUTLINE_DIMENSION_MISMATCH"
OUTLINE_SELF_INTERSECTS = "OUTLINE_SELF_INTERSECTS"
OUTLINE_AREA_NOT_POSITIVE = "OUTLINE_AREA_NOT_POSITIVE"
OUTLINE_HOLE_OUTSIDE = "OUTLINE_HOLE_OUTSIDE"
OUTLINE_HOLE_BREACHES_EDGE = "OUTLINE_HOLE_BREACHES_EDGE"

OUTLINE_BINDING_DRAWING_MISMATCH = "OUTLINE_BINDING_DRAWING_MISMATCH"
OUTLINE_BINDING_PAGE_MISMATCH = "OUTLINE_BINDING_PAGE_MISMATCH"
OUTLINE_BINDING_DETAIL_MISMATCH = "OUTLINE_BINDING_DETAIL_MISMATCH"
OUTLINE_BINDING_DRAWING_NUMBER_MISMATCH = "OUTLINE_BINDING_DRAWING_NUMBER_MISMATCH"
OUTLINE_BINDING_REVISION_MISMATCH = "OUTLINE_BINDING_REVISION_MISMATCH"
OUTLINE_BINDING_SOURCE_SHA_MISMATCH = "OUTLINE_BINDING_SOURCE_SHA_MISMATCH"
OUTLINE_BINDING_SOURCE_SHA_UNAVAILABLE = "OUTLINE_BINDING_SOURCE_SHA_UNAVAILABLE"
OUTLINE_BINDING_MALFORMED = "OUTLINE_BINDING_MALFORMED"
OUTLINE_BINDING_PLATE_MISSING = "OUTLINE_BINDING_PLATE_MISSING"
OUTLINE_BINDING_REASONS = (
    OUTLINE_BINDING_DRAWING_MISMATCH,
    OUTLINE_BINDING_PAGE_MISMATCH,
    OUTLINE_BINDING_DETAIL_MISMATCH,
    OUTLINE_BINDING_DRAWING_NUMBER_MISMATCH,
    OUTLINE_BINDING_REVISION_MISMATCH,
    OUTLINE_BINDING_SOURCE_SHA_MISMATCH,
    OUTLINE_BINDING_SOURCE_SHA_UNAVAILABLE,
    OUTLINE_BINDING_MALFORMED,
    OUTLINE_BINDING_PLATE_MISSING,
)

_TOLERANCE_MM = 1e-6

_BINDING_RULES = (
    AddressRule(
        ADDRESS_DOCUMENT_SHA256, OUTLINE_BINDING_SOURCE_SHA_MISMATCH, MATCH_SHA,
        MISSING_RECORDED_REFUSES, OUTLINE_BINDING_SOURCE_SHA_UNAVAILABLE),
    AddressRule(
        ADDRESS_DRAWING_ID, OUTLINE_BINDING_DRAWING_MISMATCH, MATCH_NORMALISED,
        MISSING_RECORDED_REFUSES),
    AddressRule(
        ADDRESS_PAGE_NUMBER, OUTLINE_BINDING_PAGE_MISMATCH, MATCH_EXACT,
        MISSING_RECORDED_REFUSES),
    AddressRule(
        ADDRESS_DETAIL_REFERENCE, OUTLINE_BINDING_DETAIL_MISMATCH, MATCH_NORMALISED,
        MISSING_RECORDED_REFUSES),
    # The drawing number and revision are optional source terms: compared when BOTH sides
    # state them, never invented on either side.
    AddressRule(
        ADDRESS_DRAWING_NUMBER, OUTLINE_BINDING_DRAWING_NUMBER_MISMATCH, MATCH_NORMALISED,
        MISSING_RECORDED_SKIPS),
    AddressRule(
        ADDRESS_REVISION, OUTLINE_BINDING_REVISION_MISMATCH, MATCH_NORMALISED,
        MISSING_RECORDED_SKIPS),
)


class PlateOutlineBindingRefused(ValueError):
    """A reviewed plate outline that does not bind to its plate/source, or is malformed."""

    def __init__(self, reasons, detail: str = "") -> None:
        self.reasons = tuple(reasons)
        message = ("the reviewed plate outline does not bind to the recorded source: "
                   + ", ".join(self.reasons))
        if detail:
            message = f"{message} ({detail})"
        super().__init__(message)


@dataclasses.dataclass(frozen=True)
class OutlineSegment:
    """One edge of the reviewed outline, in the plate's (width, length) frame."""
    start_mm: tuple[float, float]
    end_mm: tuple[float, float]
    kind: str
    leg_x_mm: float
    leg_y_mm: float


@dataclasses.dataclass(frozen=True)
class PlateOutline:
    """The reviewer's ordered outline, its literal callout and its declared source."""
    vertices: tuple[tuple[float, float], ...]
    source_callout: str
    source_address: SourceAddress
    provenance: str = PROVENANCE_HUMAN_REVIEWED
    datum_statement: str | None = None

    def address_evidence(self) -> FeatureEvidence:
        return FeatureEvidence(
            feature_kind=FEATURE_PLATE_OUTLINE, source_address=self.source_address)

    def segments(self) -> tuple[OutlineSegment, ...]:
        return outline_segments(self)


def _text(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-blank string (got {value!r}).")
    return " ".join(value.split())


def _number(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a real number (got {value!r}).")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{name} must be finite (got {value!r}).")
    return number


def _vertices(value: object) -> tuple[tuple[float, float], ...]:
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise ValueError(f"outline vertices must be a sequence of [x, y] pairs (got {value!r}).")
    points: list[tuple[float, float]] = []
    for index, pair in enumerate(value):
        if isinstance(pair, (str, bytes)) or not isinstance(pair, Sequence) or len(pair) != 2:
            raise ValueError(
                f"outline vertices[{index}] must be one [x, y] pair (got {pair!r}).")
        points.append((
            _number(pair[0], f"outline vertices[{index}].x"),
            _number(pair[1], f"outline vertices[{index}].y"),
        ))
    return tuple(points)


def _source_address(value: object) -> SourceAddress:
    if not isinstance(value, Mapping):
        raise ValueError(
            f"outline source_binding must be a mapping (got {value!r}).")
    required = {
        ADDRESS_DRAWING_ID: "drawing_id",
        ADDRESS_PAGE_NUMBER: "page_number",
        ADDRESS_DETAIL_REFERENCE: "detail_reference",
    }
    allowed = set(required) | {
        ADDRESS_DRAWING_NUMBER, ADDRESS_REVISION, ADDRESS_DOCUMENT_SHA256}
    unknown = sorted(set(value) - allowed)
    missing = sorted(set(required) - set(value))
    if unknown:
        raise ValueError(f"outline source_binding carries unrecognised keys {unknown}.")
    if missing:
        raise ValueError(f"outline source_binding is missing required keys {missing}.")
    page = value[ADDRESS_PAGE_NUMBER]
    if isinstance(page, bool) or not isinstance(page, int) or page <= 0:
        raise ValueError(f"outline source_binding.page_number must be a positive int (got {page!r}).")
    drawing_id = _text(value[ADDRESS_DRAWING_ID], "outline source_binding.drawing_id")
    detail = _text(
        value[ADDRESS_DETAIL_REFERENCE], "outline source_binding.detail_reference")
    drawing_number = value.get(ADDRESS_DRAWING_NUMBER)
    revision = value.get(ADDRESS_REVISION)
    sha = value.get(ADDRESS_DOCUMENT_SHA256)
    return SourceAddress(
        drawing_id=drawing_id,
        page_number=page,
        detail_reference=detail,
        drawing_number=(
            _text(drawing_number, "outline source_binding.drawing_number")
            if drawing_number is not None else None),
        revision=(
            _text(revision, "outline source_binding.revision")
            if revision is not None else None),
        document_sha256=(
            _text(sha, "outline source_binding.document_sha256")
            if sha is not None else None),
    )


def outline_from_mapping(
    value: object, *, provenance: str = PROVENANCE_HUMAN_REVIEWED,
) -> PlateOutline:
    """One reviewed outline from a PLATE_VALUE `outline` mapping, or a named refusal.

    Allowed keys: `vertices`, `source_callout`, `source_binding`, optional `datum_statement`.
    The literal callout is required; an outline without the source text it was read from is
    refused rather than recorded unsupported.
    """
    if provenance not in (PROVENANCE_HUMAN_REVIEWED, PROVENANCE_HUMAN_SUPPLEMENTED):
        raise ValueError(f"outline provenance {provenance!r} is not a human-owned label.")
    if not isinstance(value, Mapping):
        raise ValueError(f"outline must be a mapping (got {value!r}).")
    allowed = {"vertices", "source_callout", "source_binding", "datum_statement"}
    unknown = sorted(set(value) - allowed)
    missing = sorted({"vertices", "source_callout", "source_binding"} - set(value))
    if unknown:
        raise ValueError(f"outline carries unrecognised keys {unknown}.")
    if missing:
        raise ValueError(f"outline is missing required keys {missing}.")
    datum = value.get("datum_statement")
    return PlateOutline(
        vertices=_vertices(value["vertices"]),
        source_callout=_text(value["source_callout"], "outline source_callout"),
        source_address=_source_address(value["source_binding"]),
        provenance=provenance,
        datum_statement=(
            _text(datum, "outline datum_statement") if datum is not None else None),
    )


def _cross(ax: float, ay: float, bx: float, by: float, cx: float, cy: float) -> float:
    return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)


def _on_segment(a, b, c) -> bool:
    return (min(a[0], b[0]) - _TOLERANCE_MM <= c[0] <= max(a[0], b[0]) + _TOLERANCE_MM
            and min(a[1], b[1]) - _TOLERANCE_MM <= c[1] <= max(a[1], b[1]) + _TOLERANCE_MM)


def _segments_intersect(a, b, c, d) -> bool:
    d1 = _cross(*a, *b, *c)
    d2 = _cross(*a, *b, *d)
    d3 = _cross(*c, *d, *a)
    d4 = _cross(*c, *d, *b)
    if ((d1 > _TOLERANCE_MM and d2 < -_TOLERANCE_MM)
            or (d1 < -_TOLERANCE_MM and d2 > _TOLERANCE_MM)) \
            and ((d3 > _TOLERANCE_MM and d4 < -_TOLERANCE_MM)
                 or (d3 < -_TOLERANCE_MM and d4 > _TOLERANCE_MM)):
        return True
    if abs(d1) <= _TOLERANCE_MM and _on_segment(a, b, c):
        return True
    if abs(d2) <= _TOLERANCE_MM and _on_segment(a, b, d):
        return True
    if abs(d3) <= _TOLERANCE_MM and _on_segment(c, d, a):
        return True
    if abs(d4) <= _TOLERANCE_MM and _on_segment(c, d, b):
        return True
    return False


def polygon_area_mm2(vertices: Sequence[tuple[float, float]]) -> float:
    """The unsigned shoelace area of a simple polygon."""
    total = 0.0
    for index, (x, y) in enumerate(vertices):
        nx, ny = vertices[(index + 1) % len(vertices)]
        total += x * ny - nx * y
    return abs(total) / 2.0


def point_in_polygon(point: tuple[float, float], vertices: Sequence[tuple[float, float]]) -> bool:
    """Ray-casting containment; a boundary point is treated as inside."""
    x, y = point
    inside = False
    count = len(vertices)
    for index in range(count):
        x1, y1 = vertices[index]
        x2, y2 = vertices[(index + 1) % count]
        if abs(_cross(x1, y1, x2, y2, x, y)) <= _TOLERANCE_MM \
                and _on_segment((x1, y1), (x2, y2), (x, y)):
            return True
        if (y1 > y) != (y2 > y):
            crossing_x = (x2 - x1) * (y - y1) / (y2 - y1) + x1
            if x < crossing_x:
                inside = not inside
    return inside


def _distance_point_to_segment(point, a, b) -> float:
    px, py = point
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    length_sq = dx * dx + dy * dy
    if length_sq <= _TOLERANCE_MM:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length_sq))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def outline_geometry_reasons(
    outline: PlateOutline, *, width_mm: float, height_mm: float,
) -> tuple[str, ...]:
    """Why the outline is not a valid cut of the plate rectangle, or `()`.

    `width_mm` is the plate's local X extent (the section width) and `height_mm` its local Y
    extent (the source length). The outline MUST retain all four extents: anything that
    shrinks the bounding box would change the drawing's `PLATE:` dimensions and the hole
    frame, and is refused rather than re-based.
    """
    reasons: list[str] = []
    if not (math.isfinite(width_mm) and math.isfinite(height_mm)
            and width_mm > 0 and height_mm > 0):
        return (OUTLINE_DIMENSION_MISMATCH,)
    vertices = outline.vertices
    if len(vertices) < 4:
        reasons.append(OUTLINE_VERTEX_COUNT)
    for index in range(len(vertices)):
        if vertices[index] == vertices[(index + 1) % len(vertices)]:
            reasons.append(OUTLINE_DUPLICATE_VERTEX)
            break
    xs = [point[0] for point in vertices]
    ys = [point[1] for point in vertices]
    if (abs(min(xs)) > _TOLERANCE_MM or abs(max(xs) - width_mm) > _TOLERANCE_MM
            or abs(min(ys)) > _TOLERANCE_MM or abs(max(ys) - height_mm) > _TOLERANCE_MM):
        reasons.append(OUTLINE_DIMENSION_MISMATCH)
    if len(vertices) >= 3:
        if polygon_area_mm2(vertices) <= _TOLERANCE_MM:
            reasons.append(OUTLINE_AREA_NOT_POSITIVE)
        count = len(vertices)
        for i in range(count):
            a, b = vertices[i], vertices[(i + 1) % count]
            for j in range(i + 1, count):
                if j == i or (j + 1) % count == i or (i + 1) % count == j:
                    continue
                c, d = vertices[j], vertices[(j + 1) % count]
                if _segments_intersect(a, b, c, d):
                    reasons.append(OUTLINE_SELF_INTERSECTS)
                    break
            if OUTLINE_SELF_INTERSECTS in reasons:
                break
    return tuple(reasons)


def outlines_match(
    reviewed: Sequence[tuple[float, float]],
    measured: Sequence[tuple[float, float]],
    *, tolerance: float = 1e-6,
) -> bool:
    """Whether two vertex cycles describe the same polygon, in either direction.

    The geometry is read back from a solid face, whose edge chain may start at a different
    vertex and may run the other way. Only that cyclic/reversal freedom is allowed; the
    ordered shape and every vertex coordinate must match.
    """
    left = tuple((float(x), float(y)) for x, y in reviewed)
    right = tuple((float(x), float(y)) for x, y in measured)
    if len(left) != len(right) or len(left) < 4:
        return False

    def same_sequence(candidate):
        for start in range(len(candidate)):
            rotated = candidate[start:] + candidate[:start]
            if all(abs(a[0] - b[0]) <= tolerance and abs(a[1] - b[1]) <= tolerance
                   for a, b in zip(left, rotated)):
                return True
        return False

    return same_sequence(right) or same_sequence(tuple(reversed(right)))


def outline_segments(outline: PlateOutline) -> tuple[OutlineSegment, ...]:
    """Every edge, classified as STRAIGHT / CHAMFER_45 / OBLIQUE. No angle is invented."""
    vertices = outline.vertices
    segments: list[OutlineSegment] = []
    for index, start in enumerate(vertices):
        end = vertices[(index + 1) % len(vertices)]
        dx = end[0] - start[0]
        dy = end[1] - start[1]
        if abs(dx) <= _TOLERANCE_MM or abs(dy) <= _TOLERANCE_MM:
            kind = EDGE_STRAIGHT
        elif abs(abs(dx) - abs(dy)) <= _TOLERANCE_MM:
            kind = EDGE_CHAMFER_45
        else:
            kind = EDGE_OBLIQUE
        segments.append(OutlineSegment(
            start_mm=start, end_mm=end, kind=kind,
            leg_x_mm=abs(dx), leg_y_mm=abs(dy)))
    return tuple(segments)


def outline_feature_summary(outline: PlateOutline) -> str:
    """A deterministic, non-interpretive summary for the drawing and the schedule."""
    segments = outline_segments(outline)
    counts = {kind: 0 for kind in EDGE_KINDS}
    for segment in segments:
        counts[segment.kind] += 1
    return (
        f"{len(outline.vertices)} VERTICES; "
        f"{counts[EDGE_STRAIGHT]} STRAIGHT, "
        f"{counts[EDGE_CHAMFER_45]} CHAMFER (EQUAL LEGS), "
        f"{counts[EDGE_OBLIQUE]} OBLIQUE (UNEQUAL LEGS)")


def hole_clearance_reasons(
    outline: PlateOutline,
    centres: Sequence[tuple[float, float, float]],
) -> tuple[str, ...]:
    """Why a hole is not wholly inside the polygon, or `()`.

    `centres` are `(x, y, radius)` in the same plate frame. A circle must have its centre
    inside the polygon and every polygon edge at least its radius away; a hole that breaches
    a cut edge is refused, never moved.
    """
    reasons: list[str] = []
    vertices = outline.vertices
    for x, y, radius in centres:
        if not point_in_polygon((x, y), vertices):
            reasons.append(OUTLINE_HOLE_OUTSIDE)
            continue
        for index, start in enumerate(vertices):
            end = vertices[(index + 1) % len(vertices)]
            if _distance_point_to_segment((x, y), start, end) < radius - _TOLERANCE_MM:
                reasons.append(OUTLINE_HOLE_BREACHES_EDGE)
                break
    return tuple(reasons)


def outline_binding_reasons(
    outline: PlateOutline,
    *,
    recorded_drawing_id: object,
    recorded_page: object,
    recorded_detail_reference: object,
    recorded_drawing_number: object = None,
    recorded_revision: object = None,
    server_document_sha256: object = None,
) -> tuple[str, ...]:
    """Why the reviewed outline does not bind to the recorded source, or `()`."""
    if not isinstance(outline, PlateOutline):
        raise TypeError(f"outline must be a PlateOutline (got {type(outline).__name__}).")
    return address_reasons(
        outline.source_address.as_mapping(),
        {
            ADDRESS_DRAWING_ID: recorded_drawing_id,
            ADDRESS_PAGE_NUMBER: recorded_page,
            ADDRESS_DETAIL_REFERENCE: recorded_detail_reference,
            ADDRESS_DRAWING_NUMBER: recorded_drawing_number,
            ADDRESS_REVISION: recorded_revision,
            ADDRESS_DOCUMENT_SHA256: server_document_sha256,
        },
        _BINDING_RULES,
    )
