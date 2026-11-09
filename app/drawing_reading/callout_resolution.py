"""OFFLINE, READ-ONLY CALLOUT RESOLUTION (M1.2).

WHAT THIS IS
============
A deterministic reader that turns a PDF's own text-showing operators and stroked
geometry into CALLOUT OBSERVATIONS, matches a callout to a plan-member label using the
callout's leader geometry, finds the target detail on the named sheet, and compares the
plan member's printed section with the sections printed in the detail title.

It is deliberately offline and non-persistent. It reads a PDF's bytes, returns frozen
dataclasses, and writes nothing. It is not called by the extraction pipeline, by A006,
by the review surface, or by any database path.

WHAT IT REUSES
==============
The deterministic primitives of Milestone J28, unchanged:

    text_operators, deduplicate_operators, reassemble_runs
    PageGeometry, TagBox, trace_leader, tag_box_for_mark
    source_bytes, source_document_sha256

The callout grammar is SEPARATE from J28's `mark_candidate` grammar. J28's grammar is
`^[A-Z]{1,3}\\d{1,3}[A-Z]?$` and deliberately does not admit `E-01` or `A-12`; this
module adds a callout-only grammar and does not change J28's rule set, stored readings or
extractor version.

THE FIVE STATES
===============
    CONFIRMED_TEXTUAL_MATCH       one plan member, one target detail, section present
    SECTION_MISMATCH              one plan member, one target detail, section absent
    AMBIGUOUS_LEADER              no unique geometric binding, or multiple targets
    MISSING_TARGET                target sheet/detail cannot be found
    INSUFFICIENT_IMAGE_EVIDENCE   text/geometry cannot establish the comparison

A CONFIRMED_TEXTUAL_MATCH is a textual match only. It is not engineering approval, not
fabrication readiness and not independent verification. `review_required` is True for EVERY
row, including a textual match: the flag records that no human has confirmed the row, and a
matching printed section string is not that confirmation.

M1.2 GEOMETRY (the conservative binding gate)
=============================================
A textual match is attempted only when every one of these is independently established:

  1. TAG LOOP        Exactly one maximal closed polygon loop of drawn segments encloses the
                     callout tag's origin. A drawn rectangle found by J28's own tag-box
                     search is used as the loop when present. An open, duplicated or
                     mutually-overlapping loop set is refused (`loop_detected=False`).
  2. EXIT            Exactly one drawn segment attaches to the loop boundary (at any point
                     on the boundary, not only a vertex) and leaves it. Zero exits and two
                     or more exits are both refused.
  3. BRANCH          Following that exit must give a simple branch: at every node exactly
                     one continuation. A fork, a re-entry into the loop and a chain that
                     hits the J28 reach/segment bounds are all refused (`endpoint=None`).
  4. LABEL REGION    The terminal leader point must lie within
                     `LABEL_REGION_MAX_DISTANCE_PT` (10.0) of exactly one orientation-aware
                     plan-label region. The runner-up must be at least
                     `LABEL_REGION_RUNNER_UP_MARGIN_PT` (5.0) farther away; a tie or a
                     closer crowd is refused and every candidate is retained.
  5. DIRECTION       The final leader stroke must point at that region: the angle between
                     the last stroke and the line from that stroke's start to the region's
                     centre must be at most `LEADER_DIRECTION_MAX_DEGREES` (25.0).

A label region is derived from the label run's own orientation, so a label printed at 90
degrees is a 90-degree region, not an axis-aligned box. `label_box` remains the
axis-aligned bounding box for provenance. The distances are point-to-oriented-rectangle
distances: zero anywhere inside the region.

UNINTERPRETED PARENTHETICAL TOKENS
==================================
A detail title may print a numeric parenthetical such as `(1)` or `(3)`. It is preserved
verbatim in `DetailTitleObservation.parenthetical_tokens` as evidence that the token exists.
This module does NOT decide whether it counts connections, bolts, members or anything else,
and no state may be read as satisfying or validating it.

WHAT THIS MODULE WILL NOT DO
============================
  * It does not bind a callout to a plan member by text proximity. Without the loop, exit,
    simple branch, label-region and direction gates above, the result is AMBIGUOUS_LEADER.
  * It does not treat the former ~20 pt binding tolerance as acceptable. The region cap is
    10.0 pt and no caller may widen it for a match.
  * It does not turn a detail reference into connection geometry. `connection_geometry`
    is always None and a note states why.
  * It does not overwrite an earlier observation. Every candidate is retained.
  * It does not invent a human confirmation. `human_confirmation` is always None.
  * It does not register a PDF as a source or write a Sarsfield artifact.
"""
from __future__ import annotations

import dataclasses
import io
import math
import re
from bisect import bisect_left, bisect_right
from collections.abc import Mapping, Sequence
from typing import Any

import pypdf
from pypdf.generic import ContentStream

from app.cad_engine.source_address import SourceAddress
from app.drawing_reading.pdf_annotation_extractor import (
    LEADER_MAX_REACH_PT,
    LEADER_MAX_SEGMENTS,
    LEADER_SNAP_PT,
    PageGeometry,
    TagBox,
    TextRun,
    deduplicate_operators,
    reassemble_runs,
    source_bytes,
    source_document_sha256,
    stroked_segments,
    tag_box_for_mark,
    text_operators,
)

__all__ = [
    "CALLOUT_SCHEMA",
    "STATE_CONFIRMED_TEXTUAL_MATCH",
    "STATE_SECTION_MISMATCH",
    "STATE_AMBIGUOUS_LEADER",
    "STATE_MISSING_TARGET",
    "STATE_INSUFFICIENT_IMAGE_EVIDENCE",
    "CALLOUT_STATES",
    "CalloutTag",
    "CalloutLeader",
    "LabelRegion",
    "RawTextRun",
    "content_stream_text_runs",
    "CalloutObservation",
    "PlanMemberObservation",
    "DetailTitleObservation",
    "CalloutEvidence",
    "CalloutResolution",
    "CalloutResolutionSet",
    "parse_callout_tag",
    "parse_plan_label",
    "parse_detail_title",
    "extract_callout_evidence",
    "build_detail_index",
    "bind_callout_to_plan_member",
    "resolve_callouts",
]

#: v3 adds `parenthetical_tokens` (preserved, uninterpreted) on every detail observation.
#: v2 added `track_segments`, occurrence-preserving section tokens, and the always-true
#: review contract. No external consumer reads any earlier mapping.
CALLOUT_SCHEMA = "steelspec-callout-resolution-3"

STATE_CONFIRMED_TEXTUAL_MATCH = "CONFIRMED_TEXTUAL_MATCH"
STATE_SECTION_MISMATCH = "SECTION_MISMATCH"
STATE_AMBIGUOUS_LEADER = "AMBIGUOUS_LEADER"
STATE_MISSING_TARGET = "MISSING_TARGET"
STATE_INSUFFICIENT_IMAGE_EVIDENCE = "INSUFFICIENT_IMAGE_EVIDENCE"
CALLOUT_STATES = (
    STATE_CONFIRMED_TEXTUAL_MATCH,
    STATE_SECTION_MISMATCH,
    STATE_AMBIGUOUS_LEADER,
    STATE_MISSING_TARGET,
    STATE_INSUFFICIENT_IMAGE_EVIDENCE,
)

#: Detail tags use a leading letter other than the sheet-ref prefix in this drawing
#: family (`E-01` is a detail; `A-12`/`A-16` are sheets). The parser also pairs a
#: detail-shaped run with a nearby sheet-shaped run, so a detail identifier beginning
#: with `A` would need a different sheet prefix or an explicit pairing.
DETAIL_TAG_PATTERN = re.compile(
    r"^[B-Z][A-Z]{0,2}-\d{1,3}[A-Z]?$", re.IGNORECASE)
SHEET_REF_PATTERN = re.compile(r"^[A-Z]{1,3}-\d{2,3}$")
MARK_ONLY_PATTERN = re.compile(r"^[A-Z]{1,3}\d{1,3}[A-Z]?$")
PLAN_LABEL_PATTERN = re.compile(
    r"^([A-Z]{1,3}\d{1,3}[A-Z]?)\s*[:\-]\s*(.+)$")
DETAIL_TITLE_HINT = re.compile(
    r"\b(?:TO|SEATING|CONNECTION|BUTT|WELDED)\b", re.IGNORECASE)
#: Titles that are legitimately printed without a section designation. Ordinary notes
#: (`New Connection detail`, `to suit`, `gauge to suit beam`) must not match.
DETAIL_TITLE_PHRASE_PATTERN = re.compile(
    r"(?:\bUC\s+TO\s+BLOCK\s+SEATING\b|\bBLOCK\s+SEATING\b|"
    r"\bBUTT\s+WELDED\b|\bSEATING\b)",
    re.IGNORECASE)

#: A printed section token. The module keeps the drawing's own spelling for provenance
#: and a normalised form only for comparison.
SECTION_TOKEN_PATTERN = re.compile(
    r"\b(?:"
    r"\d{2,4}\s*(?:UC|UB|PFC)\s*\d+"
    r"|\d+(?:\.\d+)?\s*[xX]\s*\d+(?:\.\d+)?"
    r"(?:\s*[xX]\s*\d+(?:\.\d+)?)?\s*(?:SHS|RHS|RHJ|RHU)"
    r"|\d{2,3}\s*SHS"
    r"|\d+(?:\.\d+)?\s*[xX]\s*\d+(?:\.\d+)?\s*(?:PL|FL|FB)"
    r")\b",
    re.IGNORECASE,
)

CALLOUT_SHEET_WINDOW_X_PT = 36.0
CALLOUT_SHEET_WINDOW_Y_PT = 18.0
CALLOUT_LEADER_START_PT = 18.0
CALLOUT_TAG_BOX_MAX_W_PT = 140.0
CALLOUT_TAG_BOX_MAX_H_PT = 40.0
PLAN_LABEL_BOX_MAX_W_PT = 220.0
PLAN_LABEL_BOX_MAX_H_PT = 32.0
PLAN_SECTION_GAP_PT = 90.0
PLAN_SAME_LINE_PT = 2.0
DETAIL_TITLE_WINDOW_X_PT = 220.0
DETAIL_TITLE_WINDOW_Y_PT = 60.0
DETAIL_ROW_Y_PT = 8.0
LEGACY_TEXT_COORD_TOLERANCE_PT = 0.05
TEXT_RECOVERY_METHOD = "PDF_CONTENT_STREAM_TJ"
TEXT_RECOVERY_CONFIDENCE = "EXACT_CONTENT_STREAM"
LEGACY_TEXT_SOURCE = "J28_EXTRACT_TEXT"
#: Retained from M1 for provenance. M1.2 does not bind by box snap; it uses the
#: label-region cap below.
BINDING_SNAP_PT = 6.0
COORDINATE_PRECISION = 2

# --- M1.2 callout loop, leader exit and label-region gates -------------------------------
#: The loop is searched only around the tag; these bounds keep one callout's geometry local.
CALLOUT_LOOP_SEARCH_PT = 55.0
CALLOUT_LOOP_MAX_DIM_PT = 140.0
CALLOUT_LOOP_MIN_DIM_PT = 12.0
CALLOUT_LOOP_MIN_AREA_PT2 = 20.0
CALLOUT_LOOP_MAX_SEGMENT_PT = 25.0
CALLOUT_LOOP_MAX_VERTICES = 40
CALLOUT_LOOP_MAX_CYCLES = 20000
#: A point is "on" a loop boundary within this tolerance (J28's leader snap is 0.5 pt).
CALLOUT_LOOP_BOUNDARY_TOL_PT = 0.5
#: The strict label-region distance cap. The former ~20 pt tolerance is NOT accepted.
LABEL_REGION_MAX_DISTANCE_PT = 10.0
#: The chosen runner-up rule. The acceptance floor is "> 2.0 pt"; the plan's proposed
#: 5.0 pt is used because the observed positive evidence separates best from runner-up by
#: far more than 5 pt (synthetic: no runner-up; A-12 E-04: 49.57 - 2.52 = 47.05 pt).
LABEL_REGION_RUNNER_UP_MARGIN_PT = 5.0
LEADER_DIRECTION_MAX_DEGREES = 25.0
#: Advance/height factors for a text-derived label region (unchanged from M1's text box).
LABEL_TEXT_ADVANCE_FACTOR = 0.55
LABEL_TEXT_DESCENT_FACTOR = 0.25
LABEL_TEXT_ASCENT_FACTOR = 1.0

# --- split plan-label merge ----------------------------------------------------------------
#: A printed label can arrive as two text-showing runs in adjacent text objects. On this
#: drawing family the insertion CTM (including its translation) is identical for both runs,
#: as are the font, size and orientation; only the Tm offset differs, because the two runs
#: are the two lines of one label. The merge never uses proximity alone: CTM, font, size,
#: orientation, text-object adjacency and the two-run geometry must all agree.
LABEL_MERGE_MAX_RUN_DISTANCE_PT = 22.0
LABEL_MERGE_MAX_ALONG_GAP_PT = 6.0
LABEL_MERGE_MAX_PERPENDICULAR_GAP_PT = 6.0
LABEL_MERGE_MAX_UNION_PT = 160.0


def _clean(text: str) -> str:
    return " ".join(str(text).split())


def _round(value: float) -> float:
    return round(float(value), COORDINATE_PRECISION)


def _distance(a: Sequence[float], b: Sequence[float]) -> float:
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5


_IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _matrix(value: Any) -> tuple[float, float, float, float, float, float]:
    try:
        return (float(value[0]), float(value[1]), float(value[2]),
                float(value[3]), float(value[4]), float(value[5]))
    except Exception:
        return _IDENTITY


def _multiply(
    m1: Sequence[float],
    m2: Sequence[float],
) -> tuple[float, float, float, float, float, float]:
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (
        a1 * a2 + b1 * c2,
        a1 * b2 + b1 * d2,
        c1 * a2 + d1 * c2,
        c1 * b2 + d1 * d2,
        e1 * a2 + f1 * c2 + e2,
        e1 * b2 + f1 * d2 + f2,
    )


def _section_norm(token: str) -> str:
    return "".join(ch for ch in str(token).upper() if ch.isalnum())


def _section_tokens(text: str) -> tuple[str, ...]:
    """Every printed section token, in printed order, WITH repeats.

    Multiplicity is evidence: `200UC46 to 200UC46 (1)` states two identical sections,
    and collapsing that to one token would make one observed member indistinguishable
    from two. Callers that need a set use `dict.fromkeys` explicitly.
    """
    return tuple(_clean(match.group(0))
                 for match in SECTION_TOKEN_PATTERN.finditer(str(text)))


def _is_detail_tag(text: str) -> bool:
    return bool(DETAIL_TAG_PATTERN.fullmatch(_clean(text)))


def _is_sheet_ref(text: str) -> bool:
    return bool(SHEET_REF_PATTERN.fullmatch(_clean(text)))


def _spanning_positions(
    keys: Sequence[float],
    index: Mapping[float, list[tuple[float, float]]],
    low: float,
    high: float,
    span: float,
    limit: int = 8,
) -> list[float]:
    start = bisect_left(keys, low)
    end = bisect_right(keys, high)
    inside = [key for key in keys[start:end]
              if any(begin < span < finish for begin, finish in index[key])]
    inside.sort()
    return inside[:limit]


def _callout_tag_box(
    geometry: PageGeometry,
    x: float,
    y: float,
    *,
    max_w: float = CALLOUT_TAG_BOX_MAX_W_PT,
    max_h: float = CALLOUT_TAG_BOX_MAX_H_PT,
) -> TagBox | None:
    """The tightest drawn rectangle around a callout tag, with callout-sized bounds.

    J28's `tag_box_for_mark` intentionally caps its search at 30 x 30 pt for short member
    tags. A callout tag (`E-01 A-12`) is wider than that, so this companion finder uses
    callout-sized bounds. The geometry it reads is J28's own; J28 is not changed.
    """
    left = [key for key in _spanning_positions(
        geometry._vertical_x, geometry.verticals, x - max_w, x, y) if key <= x]
    right = [key for key in _spanning_positions(
        geometry._vertical_x, geometry.verticals, x, x + max_w, y) if key >= x]
    below = [key for key in _spanning_positions(
        geometry._horizontal_y, geometry.horizontals, y - max_h, y, x) if key <= y]
    above = [key for key in _spanning_positions(
        geometry._horizontal_y, geometry.horizontals, y, y + max_h, x) if key >= y]
    left = sorted(left, reverse=True)
    below = sorted(below, reverse=True)
    right = sorted(right)
    above = sorted(above)
    if not (left and right and below and above):
        return None
    best: tuple[float, TagBox] | None = None
    for x0 in left:
        for x1 in right:
            if x0 == x1:
                continue
            for y0 in below:
                for y1 in above:
                    if y0 == y1:
                        continue
                    quad = [((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)),
                            ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))]
                    if not all(edge in geometry.drawn for edge in quad):
                        continue
                    area = (x1 - x0) * (y1 - y0)
                    if best is None or area < best[0]:
                        best = (area, TagBox(x0=x0, y0=y0, x1=x1, y1=y1))
    return None if best is None else best[1]


def _oriented_basis(theta_degrees: float) -> tuple[tuple[float, float], tuple[float, float]]:
    """The text-space x-axis and y-axis in device space, from the run's orientation."""
    theta = math.radians(theta_degrees)
    direction = (math.cos(theta), math.sin(theta))
    # The glyph "up" direction: for 0 deg this is +y; for 90 deg it is -x.
    perpendicular = (-direction[1], direction[0])
    return direction, perpendicular


def _region_local(
    point: Sequence[float],
    origin: Sequence[float],
    direction: tuple[float, float],
    perpendicular: tuple[float, float],
) -> tuple[float, float]:
    dx, dy = point[0] - origin[0], point[1] - origin[1]
    return (dx * direction[0] + dy * direction[1],
            dx * perpendicular[0] + dy * perpendicular[1])


@dataclasses.dataclass(frozen=True)
class LabelRegion:
    """An orientation-aware rectangular region occupied by a printed plan label.

    Coordinates are device space (PDF convention, origin bottom-left). `origin` is the
    first glyph's baseline origin; `direction` is the run's own advance direction;
    `descent`/`ascent` are signed offsets along the run's up-axis. The region is therefore
    rotated exactly as the text is, not an axis-aligned approximation.
    """
    origin: tuple[float, float]
    orientation_degrees: float
    length: float
    descent: float
    ascent: float
    source: str

    def _basis(self) -> tuple[tuple[float, float], tuple[float, float]]:
        return _oriented_basis(self.orientation_degrees)

    def local(self, point: Sequence[float]) -> tuple[float, float]:
        direction, perpendicular = self._basis()
        return _region_local(point, self.origin, direction, perpendicular)

    def contains(self, point: Sequence[float]) -> bool:
        u, v = self.local(point)
        return 0.0 <= u <= self.length and self.descent <= v <= self.ascent

    def distance(self, point: Sequence[float]) -> float:
        u, v = self.local(point)
        clamped_u = min(max(u, 0.0), self.length)
        clamped_v = min(max(v, self.descent), self.ascent)
        return math.hypot(u - clamped_u, v - clamped_v)

    def nearest_point(self, point: Sequence[float]) -> tuple[float, float]:
        direction, perpendicular = self._basis()
        u, v = self.local(point)
        clamped_u = min(max(u, 0.0), self.length)
        clamped_v = min(max(v, self.descent), self.ascent)
        return (
            _round(self.origin[0] + direction[0] * clamped_u
                   + perpendicular[0] * clamped_v),
            _round(self.origin[1] + direction[1] * clamped_u
                   + perpendicular[1] * clamped_v),
        )

    def centroid(self) -> tuple[float, float]:
        direction, perpendicular = self._basis()
        middle_v = (self.descent + self.ascent) / 2.0
        return (
            self.origin[0] + direction[0] * self.length / 2.0
            + perpendicular[0] * middle_v,
            self.origin[1] + direction[1] * self.length / 2.0
            + perpendicular[1] * middle_v,
        )

    def corners(self) -> tuple[tuple[float, float], ...]:
        direction, perpendicular = self._basis()
        points: list[tuple[float, float]] = []
        for u in (0.0, self.length):
            for v in (self.descent, self.ascent):
                points.append((
                    _round(self.origin[0] + direction[0] * u + perpendicular[0] * v),
                    _round(self.origin[1] + direction[1] * u + perpendicular[1] * v),
                ))
        return tuple(points)

    def bounding_box(self) -> TagBox:
        corners = self.corners()
        xs = [point[0] for point in corners]
        ys = [point[1] for point in corners]
        return TagBox(x0=min(xs), y0=min(ys), x1=max(xs), y1=max(ys))

    def as_mapping(self) -> dict[str, Any]:
        return {
            "origin": list(self.origin),
            "orientation_degrees": self.orientation_degrees,
            "length": self.length,
            "descent": self.descent,
            "ascent": self.ascent,
            "source": self.source,
            "corners": [list(point) for point in self.corners()],
            "bounding_box": [
                self.bounding_box().x0, self.bounding_box().y0,
                self.bounding_box().x1, self.bounding_box().y1],
        }


def _text_label_region(run: Any, text: str) -> LabelRegion:
    """The text-derived region for one run, without consulting a drawn rectangle."""
    size = getattr(run, "effective_font_size", None) or run.font_size
    size = size if size and size > 0 else 8.0
    orientation = getattr(run, "orientation_degrees", None) or 0.0
    length = max(size * LABEL_TEXT_ADVANCE_FACTOR * len(text), size * 2.0)
    return LabelRegion(
        origin=(_round(run.x), _round(run.y)),
        orientation_degrees=_round(orientation),
        length=_round(length),
        descent=_round(-size * LABEL_TEXT_DESCENT_FACTOR),
        ascent=_round(size * LABEL_TEXT_ASCENT_FACTOR),
        source="ORIENTED_TEXT",
    )


def _label_region(
    geometry: PageGeometry,
    run: TextRun,
    *,
    text: str | None = None,
) -> LabelRegion:
    """The label's own orientation-aware region.

    An axis-aligned drawn rectangle is used when the run is axis-aligned and one is drawn;
    otherwise the region is derived from the run's orientation. A rotated run never uses an
    axis-aligned drawn box, because that box would not describe the printed label.
    """
    label = text if text is not None else run.text
    orientation = getattr(run, "orientation_degrees", None) or 0.0
    axis_aligned = abs(math.sin(math.radians(orientation))) <= 0.01
    if axis_aligned:
        drawn = _callout_tag_box(
            geometry, run.x, run.y,
            max_w=PLAN_LABEL_BOX_MAX_W_PT, max_h=PLAN_LABEL_BOX_MAX_H_PT)
        if drawn is not None:
            return LabelRegion(
                origin=(_round(drawn.x0), _round(drawn.y0)),
                orientation_degrees=orientation,
                length=_round(drawn.x1 - drawn.x0),
                descent=0.0,
                ascent=_round(drawn.y1 - drawn.y0),
                source="DRAWN_BOX",
            )
    return _text_label_region(run, label)


def _label_box(
    geometry: PageGeometry,
    run: TextRun,
    *,
    text: str | None = None,
) -> TagBox:
    """The axis-aligned bounding box of the label's orientation-aware region."""
    return _label_region(geometry, run, text=text).bounding_box()


def _region_extents(
    region: LabelRegion,
) -> tuple[float, float, float, float]:
    """The region's (min_u, max_u, min_v, max_v) in its own oriented basis."""
    direction, perpendicular = _oriented_basis(region.orientation_degrees)
    us: list[float] = []
    vs: list[float] = []
    for point in region.corners():
        us.append(point[0] * direction[0] + point[1] * direction[1])
        vs.append(point[0] * perpendicular[0] + point[1] * perpendicular[1])
    return min(us), max(us), min(vs), max(vs)


def _merged_label_region(
    first: RawTextRun,
    second: RawTextRun,
) -> LabelRegion:
    """The oriented rectangle covering two text runs that form one printed label.

    The union is measured in the runs' shared orientation basis. Its origin is the
    (min-u, min-v) corner of that basis, so the region spans the whole two-run label.
    `source` is `MERGED_TEXT`: no drawn box is claimed.
    """
    first_region = _text_label_region(first, first.text)
    second_region = _text_label_region(second, second.text)
    orientation = first_region.orientation_degrees
    direction, perpendicular = _oriented_basis(orientation)
    us: list[float] = []
    vs: list[float] = []
    for region in (first_region, second_region):
        for point in region.corners():
            us.append(point[0] * direction[0] + point[1] * direction[1])
            vs.append(point[0] * perpendicular[0] + point[1] * perpendicular[1])
    min_u, max_u = min(us), max(us)
    min_v, max_v = min(vs), max(vs)
    # A 0.01 pt pad keeps a run that lies exactly on the union edge inside the rounded
    # region; it is far below the drawing's own precision and does not widen the gates.
    padding = 0.01
    min_u -= padding
    min_v -= padding
    origin = (
        min_u * direction[0] + min_v * perpendicular[0],
        min_u * direction[1] + min_v * perpendicular[1],
    )
    return LabelRegion(
        origin=(_round(origin[0]), _round(origin[1])),
        orientation_degrees=orientation,
        length=_round(max_u - min_u + padding),
        descent=0.0,
        ascent=_round(max_v - min_v + padding),
        source="MERGED_TEXT",
    )


def _label_merge_geometry_ok(first: RawTextRun, second: RawTextRun) -> bool:
    """The two-run geometry gates for a split label.

    The runs must be physically close, adjacent in the line stack, and must not produce a
    union larger than one printed label. A pair that merely has nearby text fails here.
    """
    if _distance((first.x, first.y), (second.x, second.y)) \
            > LABEL_MERGE_MAX_RUN_DISTANCE_PT:
        return False
    first_region = _text_label_region(first, first.text)
    second_region = _text_label_region(second, second.text)
    if abs(first_region.orientation_degrees
           - second_region.orientation_degrees) > 0.01:
        return False
    first_u0, first_u1, first_v0, first_v1 = _region_extents(first_region)
    second_u0, second_u1, second_v0, second_v1 = _region_extents(second_region)
    along_gap = max(0.0, max(first_u0, second_u0) - min(first_u1, second_u1))
    perpendicular_gap = max(0.0, max(first_v0, second_v0)
                           - min(first_v1, second_v1))
    if along_gap > LABEL_MERGE_MAX_ALONG_GAP_PT:
        return False
    if perpendicular_gap > LABEL_MERGE_MAX_PERPENDICULAR_GAP_PT:
        return False
    union = _merged_label_region(first, second)
    box = union.bounding_box()
    return max(box.x1 - box.x0, box.y1 - box.y0) <= LABEL_MERGE_MAX_UNION_PT


@dataclasses.dataclass(frozen=True)
class CalloutTag:
    """The printed callout identifier and, when paired, its target sheet."""
    detail_identifier: str | None
    target_sheet: str | None
    raw_text: str
    ambiguous: bool
    note: str | None = None

    def as_mapping(self) -> dict[str, Any]:
        return {
            "detail_identifier": self.detail_identifier,
            "target_sheet": self.target_sheet,
            "raw_text": self.raw_text,
            "ambiguous": self.ambiguous,
            "note": self.note,
        }


def parse_callout_tag(text: str) -> CalloutTag | None:
    """Parse `E-01`, `E-01 A-12`, or `A-12 E-01` without using text proximity."""
    cleaned = _clean(text)
    tokens = cleaned.split()
    details = [token for token in tokens if _is_detail_tag(token)]
    # `E-01` also matches the shape of a sheet reference. A token already recognised as a
    # detail tag is not also counted as the target sheet; the sheet token is the other one
    # (`A-12`/`A-16`), or a token that is sheet-shaped but not detail-shaped.
    sheets = [token for token in tokens
              if _is_sheet_ref(token) and not _is_detail_tag(token)]
    if not details and not sheets:
        return None
    detail = details[0] if len(details) == 1 else None
    sheet = sheets[0] if len(sheets) == 1 else None
    ambiguous = len(details) > 1 or len(sheets) > 1
    note = None
    if ambiguous:
        note = "more than one detail or sheet token appears in one callout tag"
    elif details and not sheets:
        note = "no target sheet is printed with this detail tag"
    return CalloutTag(
        detail_identifier=detail,
        target_sheet=sheet,
        raw_text=cleaned,
        ambiguous=ambiguous,
        note=note,
    )


def parse_plan_label(text: str) -> tuple[str, str] | None:
    """Return `(mark, printed_section)` from `B26: 310UC97` or `B26 - 310UC97`."""
    match = PLAN_LABEL_PATTERN.match(_clean(text))
    if match is None:
        return None
    mark, remainder = match.group(1), match.group(2)
    sections = _section_tokens(remainder)
    if len(sections) != 1:
        return None
    return mark, sections[0]


#: A numeric parenthetical printed in a detail title, e.g. `(1)` or `(3)`. It is matched
#: ONLY to preserve the printed token. Its meaning (connections, bolts, members, something
#: else) is deliberately not established here, and no section-support state may claim it.
PARENTHETICAL_TOKEN_PATTERN = re.compile(r"\(\s*\d+\s*\)")


def _parenthetical_tokens(text: str) -> tuple[str, ...]:
    """The printed parenthetical tokens, verbatim and in printed order. UNINTERPRETED."""
    return tuple(match.group(0)
                 for match in PARENTHETICAL_TOKEN_PATTERN.finditer(str(text)))


def parse_detail_title(text: str) -> tuple[str, tuple[str, ...]] | None:
    """Return `(printed_title, sections)` for a detail-title-style run.

    A title must contain a section token and either a connector/hint (`to`, `Seating`,
    `Connection`, `Butt`, `Welded`) or at least two section tokens. A plan label is
    excluded; a bare single section is not a detail title.
    """
    cleaned = _clean(text)
    if parse_plan_label(cleaned) is not None:
        return None
    sections = _section_tokens(cleaned)
    if not sections:
        if DETAIL_TITLE_PHRASE_PATTERN.search(cleaned):
            return cleaned, ()
        return None
    if len(sections) < 2 and not DETAIL_TITLE_HINT.search(cleaned):
        return None
    return cleaned, sections


@dataclasses.dataclass(frozen=True)
class CalloutLeader:
    """Leader geometry read from the PDF, and whether each gate was unique.

    `loop_detected` is a polygon/rectangle fact, never a claim about the drawing's intent.
    `exit_count` is how many drawn segments leave the loop; the binding gate requires 1.
    `branch_simple` is True only when the traced branch never forks.
    `terminal_from` is the node before `endpoint`, used only for the direction gate.
    """
    endpoint: tuple[float, float] | None
    chain_nodes: int | None
    truncated: bool | None
    source: str
    ambiguous: bool
    candidates: tuple[tuple[float, float], ...]
    note: str | None = None
    loop_detected: bool = False
    loop_source: str | None = None
    loop_vertices: tuple[tuple[float, float], ...] = ()
    exit_count: int | None = None
    exit_point: tuple[float, float] | None = None
    branch_simple: bool | None = None
    terminal_from: tuple[float, float] | None = None
    #: Every drawn segment consumed by this leader trace, as `(ax, ay, bx, by)` in device
    #: space. This is PROVENANCE: the trace knows which segments it walked, so a downstream
    #: reader can exclude exactly those strokes instead of guessing from proximity or
    #: direction. Empty when no leader was traced.
    track_segments: tuple[tuple[float, float, float, float], ...] = ()

    @property
    def present(self) -> bool | None:
        if self.source == "NONE":
            return None
        return self.endpoint is not None or self.truncated is not None

    def as_mapping(self) -> dict[str, Any]:
        return {
            "endpoint": None if self.endpoint is None else list(self.endpoint),
            "chain_nodes": self.chain_nodes,
            "truncated": self.truncated,
            "source": self.source,
            "ambiguous": self.ambiguous,
            "candidates": [list(item) for item in self.candidates],
            "note": self.note,
            "loop_detected": self.loop_detected,
            "loop_source": self.loop_source,
            "loop_vertices": [list(item) for item in self.loop_vertices],
            "exit_count": self.exit_count,
            "exit_point": None if self.exit_point is None else list(self.exit_point),
            "branch_simple": self.branch_simple,
            "terminal_from": None if self.terminal_from is None
            else list(self.terminal_from),
            "track_segments": [list(item) for item in self.track_segments],
        }


def _vertex_key(point: Sequence[float]) -> tuple[int, int]:
    """The bucket a point falls in at J28's leader snap tolerance."""
    return (int(round(point[0] / LEADER_SNAP_PT)),
            int(round(point[1] / LEADER_SNAP_PT)))


def _key_point(key: tuple[int, int]) -> tuple[float, float]:
    return (_round(key[0] * LEADER_SNAP_PT), _round(key[1] * LEADER_SNAP_PT))


def _point_in_polygon(point: Sequence[float], polygon: Sequence[Sequence[float]]) -> bool:
    """Even-odd ray casting. A point exactly on the boundary is left to the caller."""
    x, y = point
    inside = False
    count = len(polygon)
    for index in range(count):
        x1, y1 = polygon[index]
        x2, y2 = polygon[(index + 1) % count]
        if (y1 > y) != (y2 > y):
            crossing = (x2 - x1) * (y - y1) / (y2 - y1) + x1
            if x < crossing:
                inside = not inside
    return inside


def _point_on_polygon_boundary(
    point: Sequence[float],
    polygon: Sequence[Sequence[float]],
    tolerance: float = CALLOUT_LOOP_BOUNDARY_TOL_PT,
) -> bool:
    x, y = point
    count = len(polygon)
    for index in range(count):
        x1, y1 = polygon[index]
        x2, y2 = polygon[(index + 1) % count]
        dx, dy = x2 - x1, y2 - y1
        length_squared = dx * dx + dy * dy
        if length_squared == 0.0:
            if math.hypot(x - x1, y - y1) <= tolerance:
                return True
            continue
        projection = ((x - x1) * dx + (y - y1) * dy) / length_squared
        projection = min(max(projection, 0.0), 1.0)
        near_x, near_y = x1 + projection * dx, y1 + projection * dy
        if math.hypot(x - near_x, y - near_y) <= tolerance:
            return True
    return False


def _polygon_area(polygon: Sequence[Sequence[float]]) -> float:
    total = 0.0
    count = len(polygon)
    for index in range(count):
        x1, y1 = polygon[index]
        x2, y2 = polygon[(index + 1) % count]
        total += x1 * y2 - x2 * y1
    return abs(total) / 2.0


def _polygon_contains(
    outer: Sequence[Sequence[float]],
    inner: Sequence[Sequence[float]],
) -> bool:
    """True when every vertex of `inner` is inside or on `outer`."""
    for point in inner:
        if _point_in_polygon(point, outer):
            continue
        if _point_on_polygon_boundary(point, outer, tolerance=0.5):
            continue
        return False
    return True


def _canonical_cycle(path: Sequence[tuple[int, int]]) -> tuple[tuple[int, int], ...]:
    """A cycle's canonical spelling, so the DFS cannot report it twice."""
    count = len(path)
    spellings: list[tuple[tuple[int, int], ...]] = []
    for sequence in (list(path), list(reversed(path))):
        for shift in range(count):
            spellings.append(tuple(sequence[shift:] + sequence[:shift]))
    return min(spellings)


def _local_geometry(
    geometry: PageGeometry,
    x: float,
    y: float,
) -> dict[tuple[int, int], dict[tuple[int, int], Any]]:
    """The bounded drawn graph around one tag, keyed by snapped vertex."""
    segments = sorted(
        geometry.segments_near(x, y, CALLOUT_LOOP_SEARCH_PT),
        key=lambda item: (item.a, item.b, item.width))
    adjacency: dict[tuple[int, int], dict[tuple[int, int], Any]] = {}
    for segment in segments:
        if _distance(segment.a, segment.b) > CALLOUT_LOOP_MAX_SEGMENT_PT:
            continue
        nearest = min(_distance(segment.a, (x, y)), _distance(segment.b, (x, y)))
        if nearest > CALLOUT_LOOP_SEARCH_PT:
            continue
        start, end = _vertex_key(segment.a), _vertex_key(segment.b)
        if start == end:
            continue
        adjacency.setdefault(start, {})
        adjacency.setdefault(end, {})
        adjacency[start].setdefault(end, segment)
        adjacency[end].setdefault(start, segment)
    return adjacency


def _simple_cycles(
    adjacency: Mapping[tuple[int, int], Mapping[tuple[int, int], Any]],
) -> tuple[list[tuple[int, int]], ...] | None:
    """Every simple cycle in the local graph, bounded; None when the bound is hit."""
    order = sorted(adjacency)
    found: dict[tuple[tuple[int, int], ...], list[tuple[int, int]]] = {}
    for start in order:
        stack: list[tuple[tuple[int, int], list[tuple[int, int]],
                          set[tuple[int, int]]]] = [(start, [start], {start})]
        while stack:
            node, path, visited = stack.pop()
            for neighbour in sorted(adjacency.get(node, ())):
                if neighbour == start and len(path) >= 3:
                    canonical = _canonical_cycle(path)
                    found.setdefault(canonical, list(path))
                    if len(found) > CALLOUT_LOOP_MAX_CYCLES:
                        return None
                    continue
                if neighbour in visited or neighbour < start:
                    continue
                if len(path) >= CALLOUT_LOOP_MAX_VERTICES:
                    continue
                stack.append((neighbour, path + [neighbour], visited | {neighbour}))
    return tuple(found.values())


def _loop_from_path(path: Sequence[tuple[int, int]]) -> tuple[tuple[float, float], ...]:
    return tuple(_key_point(key) for key in path)


def _detect_tag_loop(
    geometry: PageGeometry,
    x: float,
    y: float,
) -> tuple[tuple[tuple[float, float], ...] | None, str | None]:
    """The unique maximal closed loop enclosing the tag origin, or a refusal note."""
    adjacency = _local_geometry(geometry, x, y)
    if not adjacency:
        return None, "no drawn segments are close enough to form a callout loop"
    cycles = _simple_cycles(adjacency)
    if cycles is None:
        return None, ("the drawn cycles near the tag exceed the bounded search; the loop "
                      "is not uniquely established")
    candidates: list[tuple[float, tuple[tuple[float, float], ...]]] = []
    for path in cycles:
        polygon = _loop_from_path(path)
        area = _polygon_area(polygon)
        if area < CALLOUT_LOOP_MIN_AREA_PT2:
            continue
        xs = [point[0] for point in polygon]
        ys = [point[1] for point in polygon]
        width, height = max(xs) - min(xs), max(ys) - min(ys)
        if not (CALLOUT_LOOP_MIN_DIM_PT <= width <= CALLOUT_LOOP_MAX_DIM_PT
                and CALLOUT_LOOP_MIN_DIM_PT <= height <= CALLOUT_LOOP_MAX_DIM_PT):
            continue
        if not _point_in_polygon((x, y), polygon):
            continue
        candidates.append((area, polygon))
    if not candidates:
        return None, "no closed drawn loop encloses the callout tag"
    # Deduplicate a loop drawn twice (same polygon, same area).
    distinct: dict[tuple[Any, ...], tuple[float, tuple[tuple[float, float], ...]]] = {}
    for area, polygon in candidates:
        key = (round(area, 3),
               tuple((round(px, 2), round(py, 2)) for px, py in polygon))
        distinct.setdefault(key, (area, polygon))
    values = list(distinct.values())
    maximal = []
    for index, (area, polygon) in enumerate(values):
        dominated = False
        for other_index, (other_area, other_polygon) in enumerate(values):
            if index == other_index or other_area <= area + 1e-9:
                continue
            if _polygon_contains(other_polygon, polygon):
                dominated = True
                break
        if not dominated:
            maximal.append((area, polygon))
    if len(maximal) != 1:
        return None, (f"{len(maximal)} distinct maximal drawn loops enclose the callout "
                      f"tag; the loop is not unique")
    return maximal[0][1], None


def _external_exits(
    geometry: PageGeometry,
    polygon: Sequence[Sequence[float]],
) -> tuple[tuple[Any, tuple[float, float], tuple[float, float]], ...]:
    """Segments that attach anywhere on the loop boundary and leave it."""
    xs = [point[0] for point in polygon]
    ys = [point[1] for point in polygon]
    centre_x, centre_y = (min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0
    reach = math.hypot(max(xs) - min(xs), max(ys) - min(ys)) + CALLOUT_LOOP_SEARCH_PT
    segments = sorted(
        geometry.segments_near(centre_x, centre_y, reach),
        key=lambda item: (item.a, item.b, item.width))
    found: list[tuple[Any, tuple[float, float], tuple[float, float]]] = []
    seen: set[tuple[tuple[int, int], tuple[int, int]]] = set()
    for segment in segments:
        on_a = _point_on_polygon_boundary(segment.a, polygon)
        on_b = _point_on_polygon_boundary(segment.b, polygon)
        if on_a == on_b:
            continue
        outer_point = segment.b if on_a else segment.a
        attach_point = segment.a if on_a else segment.b
        if (_point_on_polygon_boundary(outer_point, polygon)
                or _point_in_polygon(outer_point, polygon)):
            continue
        pair = tuple(sorted([_vertex_key(segment.a), _vertex_key(segment.b)]))
        if pair in seen:
            continue
        seen.add(pair)
        found.append((segment, attach_point, outer_point))
    found.sort(key=lambda item: (item[1], item[2], item[0].width))
    return tuple(found)


def _trace_exit(
    geometry: PageGeometry,
    polygon: Sequence[Sequence[float]],
    seed: Any,
    attach_point: tuple[float, float],
    outer_point: tuple[float, float],
    origin: tuple[float, float],
) -> tuple[list[tuple[float, float]], list[Any], bool, bool]:
    """Follow one exit while it stays a simple branch.

    Returns `(path, used_segments, simple, truncated)`. The path starts at the loop
    attachment point and ends at the last reached node.
    """
    loop_keys = {_vertex_key(point) for point in polygon}
    used: list[Any] = [seed]
    path: list[tuple[float, float]] = [attach_point, outer_point]
    simple = True
    truncated = False
    current = outer_point
    while True:
        continuations: list[tuple[tuple[float, float], Any]] = []
        seen_pairs: set[tuple[tuple[int, int], tuple[int, int]]] = set()
        for segment in geometry.segments_near(current[0], current[1], LEADER_SNAP_PT):
            if any(segment is item for item in used):
                continue
            if _vertex_key(segment.a) == _vertex_key(current):
                far = segment.b
            elif _vertex_key(segment.b) == _vertex_key(current):
                far = segment.a
            else:
                continue
            if _vertex_key(far) in loop_keys:
                continue
            if (_point_in_polygon(far, polygon)
                    or _point_on_polygon_boundary(far, polygon)):
                continue
            pair = tuple(sorted([_vertex_key(segment.a), _vertex_key(segment.b)]))
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            continuations.append((far, segment))
        if not continuations:
            break
        if len(continuations) > 1:
            simple = False
            break
        far, segment = continuations[0]
        if (len(used) >= LEADER_MAX_SEGMENTS
                or _distance(far, origin) > LEADER_MAX_REACH_PT):
            truncated = True
            break
        used.append(segment)
        path.append(far)
        current = far
    return path, used, simple, truncated


def _callout_box(geometry: PageGeometry, run: TextRun) -> TagBox | None:
    """A callout tag's box: J28's short-tag search first, callout bounds second."""
    return tag_box_for_mark(geometry, run.x, run.y) or _callout_tag_box(
        geometry, run.x, run.y)


def _loop_centre(
    polygon: Sequence[Sequence[float]],
) -> tuple[float, float]:
    xs = [point[0] for point in polygon]
    ys = [point[1] for point in polygon]
    return ((min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0)


def _callout_leader(
    geometry: PageGeometry,
    run: TextRun,
) -> CalloutLeader:
    """The tag loop, its unique external exit and the simple branch beyond it.

    A drawn rectangle found by J28's own tag-box search is the loop when it exists. A
    circular or polygonal tag uses M1.2's own maximal-loop search. Neither path invents a
    loop: absence and ambiguity are reported as such.
    """
    box = _callout_box(geometry, run)
    if box is not None:
        polygon: tuple[tuple[float, float], ...] = (
            (box.x0, box.y0), (box.x1, box.y0), (box.x1, box.y1), (box.x0, box.y1))
        loop_source = "TAG_BOX"
        reason = None
    else:
        loop_source = "POLYGON_LOOP"
        polygon, reason = _detect_tag_loop(geometry, run.x, run.y)
        if polygon is None:
            return CalloutLeader(
                None, None, None, "NO_LOOP", True, (), reason,
                loop_detected=False, loop_source="NONE")
        polygon = tuple((_round(point[0]), _round(point[1])) for point in polygon)

    loop_vertices = tuple((_round(point[0]), _round(point[1])) for point in polygon)
    common = {
        "loop_detected": True,
        "loop_source": loop_source,
        "loop_vertices": loop_vertices,
    }
    exits = _external_exits(geometry, polygon)
    common["exit_count"] = len(exits)
    if not exits:
        return CalloutLeader(
            None, None, None, f"{loop_source}_NO_LEADER", False, (),
            "a callout loop was found, but no drawn leader leaves it", **common)
    if len(exits) > 1:
        return CalloutLeader(
            None, None, None, f"{loop_source}_AMBIGUOUS_EXIT", True,
            tuple((_round(item[1][0]), _round(item[1][1])) for item in exits),
            "more than one drawn segment leaves the callout loop", **common)

    seed, attach_point, outer_point = exits[0]
    origin = _loop_centre(polygon)
    path, used, simple, truncated = _trace_exit(
        geometry, polygon, seed, attach_point, outer_point, origin)
    exit_point = (_round(attach_point[0]), _round(attach_point[1]))
    if not simple:
        return CalloutLeader(
            None, len(used), None, f"{loop_source}_BRANCH", True, (),
            "the leader branch forks; it is not a simple branch",
            exit_point=exit_point, branch_simple=False, **common)
    track_segments = tuple(
        (_round(segment.a[0]), _round(segment.a[1]),
         _round(segment.b[0]), _round(segment.b[1]))
        for segment in used)
    if truncated:
        return CalloutLeader(
            None, len(used), True, loop_source, False, (),
            "the leader chain exceeds the J28 reach/segment bounds",
            exit_point=exit_point, branch_simple=True,
            track_segments=track_segments, **common)
    endpoint = (_round(path[-1][0]), _round(path[-1][1]))
    terminal_from = (_round(path[-2][0]), _round(path[-2][1]))
    return CalloutLeader(
        endpoint, len(used), False, loop_source, False, (),
        "traced from the unique external exit of the callout loop",
        exit_point=exit_point, branch_simple=True, terminal_from=terminal_from,
        track_segments=track_segments, **common)


@dataclasses.dataclass(frozen=True)
class RawTextRun:
    """One text-showing operation read from the PDF's own content stream.

    This is the RECOVERED reading. The legacy J28 reading of the same operator is kept
    beside it (`legacy_text`) rather than replacing it.
    """
    page_number: int
    text: str
    font_resource: str | None
    font_size: float | None
    text_matrix: tuple[float, float, float, float, float, float]
    ctm: tuple[float, float, float, float, float, float]
    x: float
    y: float
    y_top: float
    effective_font_size: float | None
    orientation_degrees: float | None
    text_op_index: int
    #: The BT/ET block the run was shown in. Adjacent runs of one printed label can be in
    #: separate text objects on these CAD-exported PDFs; the index proves adjacency rather
    #: than assuming a shared object.
    text_object_index: int = 0
    legacy_text: str | None = None
    legacy_font_resource: str | None = None
    legacy_font_size: float | None = None

    def as_mapping(self) -> dict[str, Any]:
        return {
            "page_number": self.page_number,
            "text": self.text,
            "font_resource": self.font_resource,
            "font_size": self.font_size,
            "effective_font_size": self.effective_font_size,
            "text_matrix": list(self.text_matrix),
            "ctm": list(self.ctm),
            "x": self.x,
            "y": self.y,
            "y_top": self.y_top,
            "orientation_degrees": self.orientation_degrees,
            "text_op_index": self.text_op_index,
            "text_object_index": self.text_object_index,
            "legacy_text": self.legacy_text,
            "legacy_font_resource": self.legacy_font_resource,
            "legacy_font_size": self.legacy_font_size,
            "recovery_method": TEXT_RECOVERY_METHOD,
            "recovery_confidence": TEXT_RECOVERY_CONFIDENCE,
            "legacy_text_source": LEGACY_TEXT_SOURCE if self.legacy_text is not None else None,
        }


def _text_string(value: Any) -> str:
    if isinstance(value, bytes):
        return value.decode("latin-1", "replace")
    return str(value)


def content_stream_text_runs(
    page: Any,
    reader: Any,
    page_number: int,
) -> tuple[RawTextRun, ...]:
    """Read text-showing operators directly, preserving text and device coordinates.

    This is deliberately separate from J28's `text_operators` (which uses
    `page.extract_text`). The content stream exposes the PDF's own text strings; a Type 1
    font whose text layer decodes incorrectly does not change those strings.
    """
    try:
        content = ContentStream(page.get_contents(), reader)
    except Exception:
        return ()
    height = float(page.mediabox.height)
    state_stack: list[tuple[Any, ...]] = []
    ctm = _IDENTITY
    text_matrix = _IDENTITY
    line_matrix = _IDENTITY
    font_resource: str | None = None
    font_size: float | None = None
    leading = 0.0
    text_op_index = 0
    text_object_index = -1
    runs: list[RawTextRun] = []

    for operands, operator in content.operations:
        try:
            if operator == b"q":
                state_stack.append((ctm, font_resource, font_size, text_matrix,
                                    line_matrix, leading))
            elif operator == b"Q":
                if state_stack:
                    ctm, font_resource, font_size, text_matrix, line_matrix, leading = (
                        state_stack.pop())
            elif operator == b"cm":
                ctm = _multiply(tuple(float(value) for value in operands), ctm)
            elif operator == b"BT":
                text_object_index += 1
                text_matrix = _IDENTITY
                line_matrix = _IDENTITY
            elif operator == b"Tf":
                font_resource = str(operands[0])
                font_size = float(operands[1])
            elif operator == b"Tm":
                text_matrix = _matrix(operands)
                line_matrix = text_matrix
            elif operator in (b"Td", b"TD"):
                tx, ty = float(operands[0]), float(operands[1])
                line_matrix = _multiply((1.0, 0.0, 0.0, 1.0, tx, ty), line_matrix)
                text_matrix = line_matrix
            elif operator == b"TL":
                leading = float(operands[0])
            elif operator == b"T*":
                line_matrix = _multiply(
                    (1.0, 0.0, 0.0, 1.0, 0.0, -leading), line_matrix)
                text_matrix = line_matrix
            elif operator in (b"Tj", b"TJ"):
                parts: list[str] = []
                if operator == b"TJ":
                    for item in operands[0]:
                        if isinstance(item, bool):
                            continue
                        if isinstance(item, (int, float)):
                            continue
                        parts.append(_text_string(item))
                else:
                    for item in operands:
                        if isinstance(item, bool):
                            continue
                        if isinstance(item, (int, float)):
                            continue
                        parts.append(_text_string(item))
                text = "".join(parts)
                text_op_index += 1
                if not text:
                    continue
                device = _multiply(text_matrix, ctm)
                x, y = float(device[4]), float(device[5])
                effective = None
                if font_size is not None:
                    effective = abs(font_size) * math.hypot(
                        text_matrix[0], text_matrix[1])
                orientation = math.degrees(math.atan2(device[1], device[0])) % 360.0
                runs.append(RawTextRun(
                    page_number=page_number,
                    text=text,
                    font_resource=font_resource,
                    font_size=font_size,
                    text_matrix=text_matrix,
                    ctm=ctm,
                    x=_round(x),
                    y=_round(y),
                    y_top=_round(height - y),
                    effective_font_size=None if effective is None
                    else _round(effective),
                    orientation_degrees=_round(orientation),
                    text_op_index=text_op_index,
                    text_object_index=text_object_index,
                ))
        except Exception:
            # A malformed or unsupported operator is skipped; the next operator is still
            # read. This reader never repairs a stream and never guesses a value.
            continue
    return tuple(runs)


def _pair_legacy_text(
    raw_runs: Sequence[RawTextRun],
    legacy_runs: Sequence[TextRun],
) -> tuple[RawTextRun, ...]:
    """Attach the nearest J28 reading at the same coordinate; never replace it."""
    paired: list[RawTextRun] = []
    for raw in raw_runs:
        best: TextRun | None = None
        best_distance: float | None = None
        for legacy in legacy_runs:
            if legacy.page_number != raw.page_number:
                continue
            distance = _distance((raw.x, raw.y), (legacy.x, legacy.y))
            if distance > LEGACY_TEXT_COORD_TOLERANCE_PT:
                continue
            if best is None or distance < best_distance:
                best, best_distance = legacy, distance
        paired.append(dataclasses.replace(
            raw,
            legacy_text=None if best is None else best.text,
            legacy_font_resource=None if best is None else best.font,
            legacy_font_size=None if best is None else best.font_size,
        ))
    return tuple(paired)


@dataclasses.dataclass(frozen=True)
class CalloutObservation:
    """One callout tag, with its target and available leader geometry."""
    evidence_id: str
    source_address: SourceAddress
    callout_identifier: str | None
    target_sheet: str | None
    target_detail: str | None
    raw_text_run: str
    annotation_x: float
    annotation_y: float
    tag_box: TagBox | None
    leader: CalloutLeader
    notes: tuple[str, ...] = ()
    legacy_text_run: str | None = None
    recovered_text_run: str | None = None
    text_matrix: tuple[float, float, float, float, float, float] | None = None
    ctm: tuple[float, float, float, float, float, float] | None = None
    font_resource: str | None = None
    font_size: float | None = None
    effective_font_size: float | None = None
    orientation_degrees: float | None = None
    recovery_method: str = TEXT_RECOVERY_METHOD
    recovery_confidence: str = TEXT_RECOVERY_CONFIDENCE
    legacy_text_source: str | None = None

    def as_mapping(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "source_address": self.source_address.as_mapping(),
            "callout_identifier": self.callout_identifier,
            "target_sheet": self.target_sheet,
            "target_detail": self.target_detail,
            "raw_text_run": self.raw_text_run,
            "legacy_text_run": self.legacy_text_run,
            "recovered_text_run": self.recovered_text_run,
            "text_matrix": None if self.text_matrix is None else list(self.text_matrix),
            "ctm": None if self.ctm is None else list(self.ctm),
            "font_resource": self.font_resource,
            "font_size": self.font_size,
            "effective_font_size": self.effective_font_size,
            "orientation_degrees": self.orientation_degrees,
            "recovery_method": self.recovery_method,
            "recovery_confidence": self.recovery_confidence,
            "legacy_text_source": self.legacy_text_source,
            "annotation_x": self.annotation_x,
            "annotation_y": self.annotation_y,
            "tag_box": None if self.tag_box is None else [
                self.tag_box.x0, self.tag_box.y0, self.tag_box.x1, self.tag_box.y1],
            "leader": self.leader.as_mapping(),
            "notes": list(self.notes),
        }


@dataclasses.dataclass(frozen=True)
class PlanMemberObservation:
    """One plan label: a mark and the section printed with it."""
    evidence_id: str
    source_address: SourceAddress
    mark: str
    printed_section: str
    section_norm: str
    annotation_x: float
    annotation_y: float
    label_box: TagBox
    label_region: LabelRegion
    evidence_text: str
    text_op_index: int | None = None
    text_object_index: int | None = None
    legacy_text_run: str | None = None
    recovered_text_run: str | None = None
    text_matrix: tuple[float, float, float, float, float, float] | None = None
    ctm: tuple[float, float, float, float, float, float] | None = None
    font_resource: str | None = None
    font_size: float | None = None
    effective_font_size: float | None = None
    orientation_degrees: float | None = None
    recovery_method: str = TEXT_RECOVERY_METHOD
    recovery_confidence: str = TEXT_RECOVERY_CONFIDENCE
    legacy_text_source: str | None = None
    #: The section run(s) merged into this observation. Empty for a single-run label.
    supporting_text_runs: tuple[RawTextRun, ...] = ()

    def as_mapping(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "source_address": self.source_address.as_mapping(),
            "mark": self.mark,
            "printed_section": self.printed_section,
            "section_norm": self.section_norm,
            "annotation_x": self.annotation_x,
            "annotation_y": self.annotation_y,
            "label_box": [self.label_box.x0, self.label_box.y0,
                          self.label_box.x1, self.label_box.y1],
            "label_region": self.label_region.as_mapping(),
            "evidence_text": self.evidence_text,
            "text_op_index": self.text_op_index,
            "text_object_index": self.text_object_index,
            "legacy_text_run": self.legacy_text_run,
            "recovered_text_run": self.recovered_text_run,
            "supporting_text_runs": [
                item.as_mapping() for item in self.supporting_text_runs],
            "text_matrix": None if self.text_matrix is None else list(self.text_matrix),
            "ctm": None if self.ctm is None else list(self.ctm),
            "font_resource": self.font_resource,
            "font_size": self.font_size,
            "effective_font_size": self.effective_font_size,
            "orientation_degrees": self.orientation_degrees,
            "recovery_method": self.recovery_method,
            "recovery_confidence": self.recovery_confidence,
            "legacy_text_source": self.legacy_text_source,
        }


@dataclasses.dataclass(frozen=True)
class DetailTitleObservation:
    """One detail tag's printed title and section list."""
    evidence_id: str
    source_address: SourceAddress
    target_sheet: str | None
    detail_identifier: str
    printed_title: str
    sections: tuple[str, ...]
    annotation_x: float
    annotation_y: float
    evidence_text: str
    #: Printed parenthetical tokens such as `(1)` or `(3)`, verbatim. UNINTERPRETED: this is
    #: evidence that the token exists, never a claim about what it counts or whether a
    #: section-support result satisfies it.
    parenthetical_tokens: tuple[str, ...] = ()
    legacy_text_run: str | None = None
    recovered_text_run: str | None = None
    text_matrix: tuple[float, float, float, float, float, float] | None = None
    ctm: tuple[float, float, float, float, float, float] | None = None
    font_resource: str | None = None
    font_size: float | None = None
    effective_font_size: float | None = None
    orientation_degrees: float | None = None
    recovery_method: str = TEXT_RECOVERY_METHOD
    recovery_confidence: str = TEXT_RECOVERY_CONFIDENCE
    legacy_text_source: str | None = None

    @property
    def section_norms(self) -> tuple[str, ...]:
        """The section set, normalised. Multiplicity is deliberately NOT kept here."""
        return tuple(dict.fromkeys(_section_norm(item) for item in self.sections))

    @property
    def section_norm_occurrences(self) -> tuple[str, ...]:
        """Every printed section occurrence, normalised, in printed order, with repeats.

        `sections` preserves the printed tokens; this property normalises them without
        deduplicating, so `200UC46 to 200UC46 (1)` yields two occurrences.
        """
        return tuple(_section_norm(item) for item in self.sections)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "source_address": self.source_address.as_mapping(),
            "target_sheet": self.target_sheet,
            "detail_identifier": self.detail_identifier,
            "printed_title": self.printed_title,
            "sections": list(self.sections),
            "parenthetical_tokens": list(self.parenthetical_tokens),
            "annotation_x": self.annotation_x,
            "annotation_y": self.annotation_y,
            "evidence_text": self.evidence_text,
            "legacy_text_run": self.legacy_text_run,
            "recovered_text_run": self.recovered_text_run,
            "text_matrix": None if self.text_matrix is None else list(self.text_matrix),
            "ctm": None if self.ctm is None else list(self.ctm),
            "font_resource": self.font_resource,
            "font_size": self.font_size,
            "effective_font_size": self.effective_font_size,
            "orientation_degrees": self.orientation_degrees,
            "recovery_method": self.recovery_method,
            "recovery_confidence": self.recovery_confidence,
            "legacy_text_source": self.legacy_text_source,
        }


@dataclasses.dataclass(frozen=True)
class CalloutEvidence:
    source_pdf_sha256: str
    page_count: int
    pages_extracted: tuple[int, ...]
    callouts: tuple[CalloutObservation, ...]
    plan_members: tuple[PlanMemberObservation, ...]
    detail_titles: tuple[DetailTitleObservation, ...]
    notes: tuple[str, ...]
    rule_set: tuple[tuple[str, str], ...]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": CALLOUT_SCHEMA,
            "source_pdf_sha256": self.source_pdf_sha256,
            "page_count": self.page_count,
            "pages_extracted": list(self.pages_extracted),
            "callout_count": len(self.callouts),
            "plan_member_count": len(self.plan_members),
            "detail_title_count": len(self.detail_titles),
            "text_recovery": {
                "method": TEXT_RECOVERY_METHOD,
                "confidence": TEXT_RECOVERY_CONFIDENCE,
                "legacy_text_retained": True,
                "legacy_text_source": LEGACY_TEXT_SOURCE,
            },
            "callouts": [item.as_mapping() for item in self.callouts],
            "plan_members": [item.as_mapping() for item in self.plan_members],
            "detail_titles": [item.as_mapping() for item in self.detail_titles],
            "notes": list(self.notes),
            "rule_set": [[name, value] for name, value in self.rule_set],
        }


@dataclasses.dataclass(frozen=True)
class CalloutResolution:
    callout: CalloutObservation
    plan_member: PlanMemberObservation | None
    target_detail: DetailTitleObservation | None
    state: str
    matched_sections: tuple[str, ...]
    candidate_plan_members: tuple[PlanMemberObservation, ...]
    candidate_details: tuple[DetailTitleObservation, ...]
    conflicting: bool
    review_required: bool
    review_reason: str | None
    human_confirmation: None
    connection_geometry: None
    notes: tuple[str, ...]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "callout_id": self.callout.callout_identifier,
            "target_sheet": self.callout.target_sheet,
            "target_detail": self.callout.target_detail,
            "state": self.state,
            "plan_member": None if self.plan_member is None
            else self.plan_member.as_mapping(),
            "target_detail_evidence": None if self.target_detail is None
            else self.target_detail.as_mapping(),
            "matched_sections": list(self.matched_sections),
            "candidate_plan_members": [
                item.as_mapping() for item in self.candidate_plan_members],
            "candidate_details": [
                item.as_mapping() for item in self.candidate_details],
            "conflicting": self.conflicting,
            "review_required": self.review_required,
            "review_reason": self.review_reason,
            "parenthetical_tokens_interpreted": False,
            "human_confirmation": self.human_confirmation,
            "connection_geometry": self.connection_geometry,
            "notes": list(self.notes),
            "callout": self.callout.as_mapping(),
        }


@dataclasses.dataclass(frozen=True)
class CalloutResolutionSet:
    source_pdf_sha256: str
    rows: tuple[CalloutResolution, ...]
    conflicting: bool
    notes: tuple[str, ...]

    @property
    def state_counts(self) -> tuple[tuple[str, int], ...]:
        return tuple((state, sum(1 for row in self.rows if row.state == state))
                     for state in CALLOUT_STATES)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": CALLOUT_SCHEMA,
            "source_pdf_sha256": self.source_pdf_sha256,
            "callout_count": len(self.rows),
            "state_counts": dict(self.state_counts),
            "conflicting": self.conflicting,
            "rows": [row.as_mapping() for row in self.rows],
            "notes": list(self.notes),
        }


def _page_identity_value(
    page_identity: Mapping[int, Mapping[str, Any]] | None,
    page_number: int,
) -> Mapping[str, Any]:
    if not page_identity:
        return {}
    value = page_identity.get(page_number) or {}
    return value if isinstance(value, Mapping) else {}


def _source_address(
    *,
    page_number: int,
    page_identity: Mapping[str, Any],
    document_sha256: str,
    detail_reference: str | None = None,
) -> SourceAddress:
    return SourceAddress(
        drawing_id=page_identity.get("drawing_id"),
        page_number=page_number,
        detail_reference=detail_reference,
        document_sha256=document_sha256,
        drawing_number=page_identity.get("drawing_number"),
        revision=page_identity.get("revision"),
    )


def _runs_for_page(page: Any, page_number: int) -> tuple[TextRun, ...]:
    operators = text_operators(page, page_number)
    kept, counts = deduplicate_operators(operators)
    return reassemble_runs(kept, {operator.text_op_index: count
                                  for operator, count in zip(kept, counts)})


def _nearby_sheet_ref(
    run: TextRun,
    runs: Sequence[TextRun],
) -> tuple[str | None, bool]:
    """The sheet reference printed with a callout tag, if unique."""
    values: list[str] = []
    for other in runs:
        if other is run:
            continue
        if not _is_sheet_ref(other.text) or _is_detail_tag(other.text):
            continue
        if (abs(other.x - run.x) <= CALLOUT_SHEET_WINDOW_X_PT
                and abs(other.y - run.y) <= CALLOUT_SHEET_WINDOW_Y_PT):
            values.append(_clean(other.text))
    distinct = tuple(dict.fromkeys(values))
    if len(distinct) == 1:
        return distinct[0], False
    if len(distinct) > 1:
        return None, True
    return None, False


def _text_recovery_kwargs(
    run: RawTextRun,
    *,
    legacy_text: str | None = None,
    recovered_text: str | None = None,
) -> dict[str, Any]:
    """The recovered reading and the legacy reading, side by side."""
    legacy = run.legacy_text if legacy_text is None else legacy_text
    return {
        "legacy_text_run": legacy,
        "recovered_text_run": run.text if recovered_text is None else recovered_text,
        "text_matrix": run.text_matrix,
        "ctm": run.ctm,
        "font_resource": run.font_resource,
        "font_size": run.font_size,
        "effective_font_size": run.effective_font_size,
        "orientation_degrees": run.orientation_degrees,
        "recovery_method": TEXT_RECOVERY_METHOD,
        "recovery_confidence": TEXT_RECOVERY_CONFIDENCE,
        "legacy_text_source": LEGACY_TEXT_SOURCE if legacy is not None else None,
    }


def _cluster_by_y(
    runs: Sequence[RawTextRun],
    *,
    gap: float,
) -> list[list[RawTextRun]]:
    ordered = sorted(runs, key=lambda item: (item.y, item.x))
    clusters: list[list[RawTextRun]] = []
    for run in ordered:
        if not clusters or abs(run.y - clusters[-1][-1].y) > gap:
            clusters.append([run])
        else:
            clusters[-1].append(run)
    return clusters


def _detail_titles_for_page(
    runs: Sequence[RawTextRun],
    *,
    page_number: int,
    identity: Mapping[str, Any],
    document_sha256: str,
) -> tuple[DetailTitleObservation, ...]:
    """Pair detail tags with titles by drawing ROW, not a fixed x-window.

    Side-by-side page-1 details have tag/title x gaps of 212-240 pt; page-2 E-08 has a
    634 pt gap. A fixed x-window misses those. Tags and titles are clustered by y and
    paired within the row in x order (or nearest x for a single tag).
    """
    tag_runs = [run for run in runs if _is_detail_tag(run.text)]
    title_runs = [
        run for run in runs if parse_detail_title(run.text) is not None]
    tag_clusters = _cluster_by_y(tag_runs, gap=DETAIL_ROW_Y_PT)
    title_clusters = _cluster_by_y(title_runs, gap=DETAIL_ROW_Y_PT)
    titles: list[DetailTitleObservation] = []
    seen: set[tuple[Any, ...]] = set()
    used_title_clusters: set[int] = set()

    for tag_cluster in tag_clusters:
        tag_y0 = min(run.y for run in tag_cluster) - DETAIL_ROW_Y_PT
        tag_y1 = max(run.y for run in tag_cluster) + DETAIL_ROW_Y_PT
        candidates: list[tuple[float, int, list[RawTextRun]]] = []
        for index, title_cluster in enumerate(title_clusters):
            if index in used_title_clusters:
                continue
            title_y0 = min(run.y for run in title_cluster)
            title_y1 = max(run.y for run in title_cluster)
            if title_y1 < tag_y0 or title_y0 > tag_y1:
                continue
            candidates.append((
                abs((title_y0 + title_y1) / 2.0 - (tag_y0 + tag_y1) / 2.0),
                index, title_cluster))
        if not candidates:
            continue
        candidates.sort(key=lambda item: (item[0], item[1]))
        _, index, title_cluster = candidates[0]
        used_title_clusters.add(index)

        tags = sorted(tag_cluster, key=lambda item: item.x)
        titles_in_row = sorted(title_cluster, key=lambda item: item.x)
        if len(tags) == len(titles_in_row):
            pairs = list(zip(tags, titles_in_row))
        elif len(tags) == 1:
            tag = tags[0]
            title = min(titles_in_row, key=lambda item: abs(item.x - tag.x))
            pairs = [(tag, title)]
        else:
            # Unequal counts: one-to-one nearest x, deterministic.
            remaining = list(titles_in_row)
            pairs = []
            for tag in tags:
                if not remaining:
                    break
                title = min(remaining, key=lambda item: (abs(item.x - tag.x),
                                                         item.x, item.y))
                remaining.remove(title)
                pairs.append((tag, title))
        for tag_run, title_run in pairs:
            tag = parse_callout_tag(tag_run.text)
            if tag is None or tag.detail_identifier is None or tag.ambiguous:
                continue
            parsed = parse_detail_title(title_run.text)
            if parsed is None:
                continue
            title, sections = parsed
            key = (tag.detail_identifier, title, title_run.x, title_run.y)
            if key in seen:
                continue
            seen.add(key)
            titles.append(DetailTitleObservation(
                evidence_id=(f"detail:{page_number}:{tag.detail_identifier}:"
                             f"{_round(title_run.x)}:{_round(title_run.y)}"),
                source_address=_source_address(
                    page_number=page_number, page_identity=identity,
                    document_sha256=document_sha256,
                    detail_reference=tag.detail_identifier),
                target_sheet=identity.get("drawing_number"),
                detail_identifier=tag.detail_identifier,
                printed_title=title,
                sections=sections,
                parenthetical_tokens=_parenthetical_tokens(title),
                annotation_x=_round(title_run.x),
                annotation_y=_round(title_run.y_top),
                evidence_text=title_run.text,
                **_text_recovery_kwargs(title_run),
            ))
    return tuple(sorted(titles, key=lambda item: (
        item.detail_identifier, item.annotation_y, item.annotation_x,
        item.printed_title)))


def _plan_members_for_page(
    runs: Sequence[RawTextRun],
    geometry: PageGeometry,
    *,
    page_number: int,
    identity: Mapping[str, Any],
    document_sha256: str,
) -> tuple[PlanMemberObservation, ...]:
    found: list[PlanMemberObservation] = []
    seen: set[tuple[Any, ...]] = set()

    def add(
        run: RawTextRun,
        mark: str,
        section: str,
        box_text: str,
        *,
        legacy_text: str | None = None,
        region: LabelRegion | None = None,
        supporting: Sequence[RawTextRun] = (),
    ) -> None:
        key = (mark, _section_norm(section), _round(run.x), _round(run.y))
        if key in seen:
            return
        seen.add(key)
        label_region = region if region is not None \
            else _label_region(geometry, run, text=box_text)
        found.append(PlanMemberObservation(
            evidence_id=f"plan:{page_number}:{mark}:{_round(run.x)}:{_round(run.y)}",
            source_address=_source_address(
                page_number=page_number, page_identity=identity,
                document_sha256=document_sha256),
            mark=mark,
            printed_section=section,
            section_norm=_section_norm(section),
            annotation_x=_round(run.x),
            annotation_y=_round(run.y_top),
            label_box=label_region.bounding_box(),
            label_region=label_region,
            evidence_text=box_text,
            text_op_index=run.text_op_index,
            text_object_index=run.text_object_index,
            supporting_text_runs=tuple(supporting),
            **_text_recovery_kwargs(run, legacy_text=legacy_text,
                                    recovered_text=box_text),
        ))

    for run in runs:
        direct = parse_plan_label(run.text)
        if direct is not None:
            add(run, direct[0], direct[1], _clean(run.text),
                legacy_text=run.legacy_text)

    # A printed label can arrive as two text runs: the mark, then its section. On the CAD
    # exports behind this drawing the two runs are separate BT/ET objects that share one
    # insertion CTM, font, size and orientation; they are consecutive text-showing
    # operators. A run is merged only when every one of those facts agrees and the
    # two-run geometry is one compact label. Proximity alone never merges text.
    for run in runs:
        mark_display = _clean(run.text)
        mark_text = mark_display.rstrip(":").strip()
        if not MARK_ONLY_PATTERN.fullmatch(mark_text):
            continue
        candidates: list[tuple[RawTextRun, str, str]] = []
        for other in runs:
            if other is run or other.page_number != run.page_number:
                continue
            if abs(other.text_op_index - run.text_op_index) != 1:
                continue
            if abs(other.text_object_index - run.text_object_index) > 1:
                continue
            if any(abs(a - b) > 1e-9 for a, b in zip(other.ctm, run.ctm)):
                continue
            if other.font_resource != run.font_resource:
                continue
            if other.font_size != run.font_size:
                continue
            if other.effective_font_size != run.effective_font_size:
                continue
            if abs((other.orientation_degrees or 0.0)
                   - (run.orientation_degrees or 0.0)) > 0.01:
                continue
            cleaned = _clean(other.text)
            if parse_plan_label(cleaned) is not None:
                continue
            if parse_detail_title(cleaned) is not None:
                continue
            sections = _section_tokens(cleaned)
            if len(sections) != 1 or cleaned != sections[0]:
                continue
            if not _label_merge_geometry_ok(run, other):
                continue
            candidates.append((other, sections[0], cleaned))
        unique: dict[tuple[Any, ...], tuple[RawTextRun, str, str]] = {}
        for candidate in candidates:
            section_run = candidate[0]
            unique[(section_run.text_op_index, section_run.x, section_run.y)] = candidate
        if len(unique) != 1:
            # No candidate, or more than one equally plausible section: leave the mark
            # unmerged. Both raw runs remain available from content_stream_text_runs.
            continue
        other, section, section_text = next(iter(unique.values()))
        recovered = f"{mark_display} {section_text}"
        legacy = None
        if run.legacy_text is not None and other.legacy_text is not None:
            legacy = f"{run.legacy_text} {other.legacy_text}"
        add(run, mark_text, section, recovered, legacy_text=legacy,
            region=_merged_label_region(run, other), supporting=(other,))
    return tuple(sorted(found, key=lambda item: (
        item.mark, item.annotation_y, item.annotation_x, item.printed_section)))


def _callouts_for_page(
    runs: Sequence[RawTextRun],
    geometry: PageGeometry,
    detail_titles: Sequence[DetailTitleObservation],
    *,
    page_number: int,
    identity: Mapping[str, Any],
    document_sha256: str,
) -> tuple[CalloutObservation, ...]:
    callouts: list[CalloutObservation] = []
    for run in runs:
        tag = parse_callout_tag(run.text)
        if tag is None or tag.detail_identifier is None:
            continue
        # A detail tag on the same drawing row as its printed title is a detail label,
        # not a plan callout. The row rule is the same one used to pair them.
        if any(item.detail_identifier == tag.detail_identifier
               and abs(item.annotation_y - run.y_top) <= DETAIL_ROW_Y_PT
               for item in detail_titles):
            continue
        target_sheet = tag.target_sheet
        notes: list[str] = []
        if target_sheet is None:
            paired, ambiguous = _nearby_sheet_ref(run, runs)
            target_sheet = paired
            if ambiguous:
                notes.append("more than one sheet reference is printed with this callout")
            elif paired is None:
                notes.append("no target sheet is printed with this callout")
        leader = _callout_leader(geometry, run)
        legacy = run.legacy_text if run.legacy_text is not None else run.text
        callouts.append(CalloutObservation(
            evidence_id=f"callout:{page_number}:{tag.detail_identifier}:"
                        f"{_round(run.x)}:{_round(run.y)}",
            source_address=_source_address(
                page_number=page_number, page_identity=identity,
                document_sha256=document_sha256,
                detail_reference=tag.detail_identifier),
            callout_identifier=tag.detail_identifier,
            target_sheet=target_sheet,
            target_detail=tag.detail_identifier,
            raw_text_run=legacy,
            annotation_x=_round(run.x),
            annotation_y=_round(run.y_top),
            tag_box=_callout_box(geometry, run),
            leader=leader,
            notes=tuple(notes),
            **_text_recovery_kwargs(run, legacy_text=run.legacy_text,
                                    recovered_text=run.text),
        ))
    return tuple(sorted(callouts, key=lambda item: (
        item.annotation_y, item.annotation_x, item.callout_identifier or "")))


def _rule_set() -> tuple[tuple[str, str], ...]:
    return (
        ("detail_tag_pattern", DETAIL_TAG_PATTERN.pattern),
        ("sheet_ref_pattern", SHEET_REF_PATTERN.pattern),
        ("mark_only_pattern", MARK_ONLY_PATTERN.pattern),
        ("plan_label_pattern", PLAN_LABEL_PATTERN.pattern),
        ("section_token_pattern", SECTION_TOKEN_PATTERN.pattern),
        ("callout_sheet_window_x_pt", str(CALLOUT_SHEET_WINDOW_X_PT)),
        ("callout_sheet_window_y_pt", str(CALLOUT_SHEET_WINDOW_Y_PT)),
        ("callout_leader_start_pt_legacy", str(CALLOUT_LEADER_START_PT)),
        ("plan_section_gap_pt", str(PLAN_SECTION_GAP_PT)),
        ("plan_same_line_pt", str(PLAN_SAME_LINE_PT)),
        ("detail_title_window_x_pt", str(DETAIL_TITLE_WINDOW_X_PT)),
        ("detail_title_window_y_pt", str(DETAIL_TITLE_WINDOW_Y_PT)),
        ("detail_row_y_pt", str(DETAIL_ROW_Y_PT)),
        ("legacy_text_coord_tolerance_pt", str(LEGACY_TEXT_COORD_TOLERANCE_PT)),
        ("text_recovery_method", TEXT_RECOVERY_METHOD),
        ("text_recovery_confidence", TEXT_RECOVERY_CONFIDENCE),
        ("legacy_text_source", LEGACY_TEXT_SOURCE),
        ("binding_snap_pt_legacy", str(BINDING_SNAP_PT)),
        ("callout_loop_search_pt", str(CALLOUT_LOOP_SEARCH_PT)),
        ("callout_loop_min_dim_pt", str(CALLOUT_LOOP_MIN_DIM_PT)),
        ("callout_loop_max_dim_pt", str(CALLOUT_LOOP_MAX_DIM_PT)),
        ("callout_loop_min_area_pt2", str(CALLOUT_LOOP_MIN_AREA_PT2)),
        ("callout_loop_max_segment_pt", str(CALLOUT_LOOP_MAX_SEGMENT_PT)),
        ("callout_loop_max_vertices", str(CALLOUT_LOOP_MAX_VERTICES)),
        ("callout_loop_max_cycles", str(CALLOUT_LOOP_MAX_CYCLES)),
        ("callout_loop_boundary_tol_pt", str(CALLOUT_LOOP_BOUNDARY_TOL_PT)),
        ("label_region_max_distance_pt", str(LABEL_REGION_MAX_DISTANCE_PT)),
        ("label_region_runner_up_margin_pt", str(LABEL_REGION_RUNNER_UP_MARGIN_PT)),
        ("leader_direction_max_degrees", str(LEADER_DIRECTION_MAX_DEGREES)),
        ("leader_direction_rule",
         "angle between the final leader stroke and the stroke start to region centre"),
        ("label_text_advance_factor", str(LABEL_TEXT_ADVANCE_FACTOR)),
        ("label_text_descent_factor", str(LABEL_TEXT_DESCENT_FACTOR)),
        ("label_text_ascent_factor", str(LABEL_TEXT_ASCENT_FACTOR)),
        ("label_merge_max_run_distance_pt", str(LABEL_MERGE_MAX_RUN_DISTANCE_PT)),
        ("label_merge_max_along_gap_pt", str(LABEL_MERGE_MAX_ALONG_GAP_PT)),
        ("label_merge_max_perpendicular_gap_pt",
         str(LABEL_MERGE_MAX_PERPENDICULAR_GAP_PT)),
        ("label_merge_max_union_pt", str(LABEL_MERGE_MAX_UNION_PT)),
        ("label_merge_rule",
         "same CTM, font, size and orientation; adjacent text objects; compact "
         "two-run geometry; one section token"),
        ("leader_snap_pt", str(LEADER_SNAP_PT)),
        ("leader_max_reach_pt", str(LEADER_MAX_REACH_PT)),
        ("leader_max_segments", str(LEADER_MAX_SEGMENTS)),
        ("coordinate_precision", str(COORDINATE_PRECISION)),
    )


def extract_callout_evidence(
    pdf: Any,
    *,
    page_identity: Mapping[int, Mapping[str, Any]] | None = None,
    pages: Sequence[int] | None = None,
) -> CalloutEvidence:
    """Read callouts, plan labels and detail titles from a PDF's own operators/geometry."""
    payload = source_bytes(pdf)
    digest = source_document_sha256(payload)
    try:
        reader = pypdf.PdfReader(io.BytesIO(payload))
    except Exception as error:  # noqa: BLE001 — the error type is J28's refusal boundary
        raise ValueError(
            f"the source PDF could not be opened as a PDF ({error.__class__.__name__})."
        ) from error

    count = len(reader.pages)
    wanted = tuple(range(1, count + 1)) if pages is None else tuple(int(p) for p in pages)
    for page_number in wanted:
        if page_number < 1 or page_number > count:
            raise ValueError(
                f"page {page_number} was asked for, and the document has {count} page(s).")

    callouts: list[CalloutObservation] = []
    plan_members: list[PlanMemberObservation] = []
    detail_titles: list[DetailTitleObservation] = []
    for page_number in wanted:
        page = reader.pages[page_number - 1]
        identity = _page_identity_value(page_identity, page_number)
        legacy_runs = _runs_for_page(page, page_number)
        raw_runs = content_stream_text_runs(page, reader, page_number)
        runs = _pair_legacy_text(raw_runs, legacy_runs)
        geometry = PageGeometry(stroked_segments(page))
        page_details = _detail_titles_for_page(
            runs, page_number=page_number, identity=identity,
            document_sha256=digest)
        detail_titles.extend(page_details)
        plan_members.extend(_plan_members_for_page(
            runs, geometry, page_number=page_number, identity=identity,
            document_sha256=digest))
        callouts.extend(_callouts_for_page(
            runs, geometry, page_details, page_number=page_number,
            identity=identity, document_sha256=digest))

    return CalloutEvidence(
        source_pdf_sha256=digest,
        page_count=count,
        pages_extracted=wanted,
        callouts=tuple(sorted(callouts, key=lambda item: (
            item.source_address.page_number or 0, item.annotation_y,
            item.annotation_x, item.callout_identifier or ""))),
        plan_members=tuple(sorted(plan_members, key=lambda item: (
            item.source_address.page_number or 0, item.annotation_y,
            item.annotation_x, item.mark))),
        detail_titles=tuple(sorted(detail_titles, key=lambda item: (
            item.source_address.page_number or 0, item.annotation_y,
            item.annotation_x, item.detail_identifier, item.printed_title))),
        notes=(
            "Callout evidence is read from the PDF's own content-stream text operators "
            "and stroked geometry. It is not a member, a connection or an engineering "
            "approval.",
            "The recovered text is read directly from the PDF's Tj/TJ operators; the J28 "
            "extract_text reading is retained beside it as legacy_text_run and is never "
            "replaced or discarded.",
            "The callout tag grammar is separate from J28's mark_candidate grammar; J28's "
            "stored readings and extractor version are unchanged.",
            "Text recovery is exact for the content-stream operators. It uses no OCR and "
            "no font CMap reconstruction.",
            "Text whose font/encoding does not expose readable content-stream text is not "
            "guessed; a document with such text may yield fewer plan labels or detail "
            "titles.",
            "A detail/connection reference is not connection geometry.",
        ),
        rule_set=_rule_set(),
    )


def build_detail_index(
    details: Sequence[DetailTitleObservation],
) -> dict[tuple[str | None, str], tuple[DetailTitleObservation, ...]]:
    index: dict[tuple[str | None, str], list[DetailTitleObservation]] = {}
    for item in details:
        index.setdefault((item.target_sheet, item.detail_identifier), []).append(item)
    return {key: tuple(values) for key, values in index.items()}


def _angle_between(
    first: Sequence[float],
    second: Sequence[float],
) -> float | None:
    first_length = math.hypot(first[0], first[1])
    second_length = math.hypot(second[0], second[1])
    if first_length == 0.0 or second_length == 0.0:
        return None
    cosine = (first[0] * second[0] + first[1] * second[1]) / (
        first_length * second_length)
    cosine = min(max(cosine, -1.0), 1.0)
    return math.degrees(math.acos(cosine))


def _leader_geometry_refusal(leader: CalloutLeader) -> str | None:
    """Why the leader geometry alone cannot bind, or None when every gate is met."""
    if not leader.loop_detected:
        return "no unique callout loop was detected around the tag"
    if leader.exit_count is None:
        return "the callout loop's external exits were not established"
    if leader.exit_count == 0:
        return "no drawn leader leaves the callout loop"
    if leader.exit_count > 1:
        return (f"{leader.exit_count} drawn segments leave the callout loop; the leader "
                f"exit is not unique")
    if leader.branch_simple is False:
        return "the leader branch forks; it is not a simple bounded branch"
    if leader.truncated:
        return "the leader chain is truncated; its end is not established"
    if leader.endpoint is None:
        return "the leader has no established endpoint"
    return None


@dataclasses.dataclass(frozen=True)
class _BindingEvaluation:
    """The conservative binding gates' outcome, with every candidate retained."""
    candidates: tuple[PlanMemberObservation, ...]
    plan_member: PlanMemberObservation | None
    refusal: str | None
    best_distance: float | None
    runner_up_distance: float | None
    direction_degrees: float | None


def _evaluate_binding(
    callout: CalloutObservation,
    plan_members: Sequence[PlanMemberObservation],
) -> _BindingEvaluation:
    leader = callout.leader
    refusal = _leader_geometry_refusal(leader)
    if refusal is not None:
        return _BindingEvaluation((), None, refusal, None, None, None)
    endpoint = leader.endpoint
    assert endpoint is not None  # guaranteed by _leader_geometry_refusal

    pool: list[tuple[float, PlanMemberObservation]] = []
    for member in plan_members:
        if member.source_address.page_number != callout.source_address.page_number:
            continue
        if (member.source_address.drawing_number
                and callout.source_address.drawing_number
                and member.source_address.drawing_number
                != callout.source_address.drawing_number):
            continue
        distance = member.label_region.distance(endpoint)
        if distance <= LABEL_REGION_MAX_DISTANCE_PT:
            pool.append((distance, member))
    pool.sort(key=lambda item: (item[0], item[1].mark, item[1].evidence_id))
    candidates = tuple(member for _, member in pool)
    best_distance = pool[0][0] if pool else None
    runner_up = pool[1][0] if len(pool) > 1 else None
    if not pool:
        return _BindingEvaluation(
            (), None,
            f"no plan label region is within {LABEL_REGION_MAX_DISTANCE_PT:.1f} pt of "
            f"the leader endpoint",
            None, None, None)
    if (runner_up is not None
            and runner_up - best_distance < LABEL_REGION_RUNNER_UP_MARGIN_PT):
        return _BindingEvaluation(
            candidates, None,
            f"the nearest label region is not unique: {best_distance:.2f} pt vs "
            f"runner-up {runner_up:.2f} pt (required margin "
            f"{LABEL_REGION_RUNNER_UP_MARGIN_PT:.1f} pt)",
            best_distance, runner_up, None)
    best = pool[0][1]
    direction = None
    if leader.terminal_from is not None:
        stroke = (endpoint[0] - leader.terminal_from[0],
                  endpoint[1] - leader.terminal_from[1])
        centre = best.label_region.centroid()
        to_region = (centre[0] - leader.terminal_from[0],
                     centre[1] - leader.terminal_from[1])
        direction = _angle_between(stroke, to_region)
    if direction is None or direction > LEADER_DIRECTION_MAX_DEGREES:
        shown = "undefined" if direction is None else f"{direction:.1f} deg"
        return _BindingEvaluation(
            candidates, None,
            f"the final leader stroke does not point at the label region "
            f"(angle {shown}, limit {LEADER_DIRECTION_MAX_DEGREES:.1f} deg)",
            best_distance, runner_up, direction)
    return _BindingEvaluation(
        candidates, best, None, best_distance, runner_up, direction)


def bind_callout_to_plan_member(
    callout: CalloutObservation,
    plan_members: Sequence[PlanMemberObservation],
    *,
    max_distance_pt: float = LABEL_REGION_MAX_DISTANCE_PT,
) -> tuple[PlanMemberObservation, ...]:
    """Every plan label whose orientation-aware region is within the strict cap.

    This returns the candidates. The unique `plan_member` additionally requires the
    runner-up margin and the direction gate; see `_evaluate_binding`.
    """
    if max_distance_pt != LABEL_REGION_MAX_DISTANCE_PT:
        # The cap is a rule, not a tunable. A caller may only tighten it.
        if max_distance_pt > LABEL_REGION_MAX_DISTANCE_PT:
            max_distance_pt = LABEL_REGION_MAX_DISTANCE_PT
    endpoint = callout.leader.endpoint
    if _leader_geometry_refusal(callout.leader) is not None or endpoint is None:
        return ()
    candidates = [
        member for member in plan_members
        if member.source_address.page_number == callout.source_address.page_number
        and not (
            member.source_address.drawing_number
            and callout.source_address.drawing_number
            and member.source_address.drawing_number
            != callout.source_address.drawing_number)
        and member.label_region.distance(endpoint) <= max_distance_pt
    ]
    return tuple(sorted(candidates, key=lambda item: (item.mark, item.evidence_id)))


def _revision_mismatch(
    callout: CalloutObservation,
    plan_member: PlanMemberObservation | None,
    target_detail: DetailTitleObservation | None,
) -> str | None:
    revisions = []
    for address in (
            callout.source_address,
            None if plan_member is None else plan_member.source_address,
            None if target_detail is None else target_detail.source_address):
        if address is not None and address.revision:
            revisions.append(address.revision.strip())
    distinct = tuple(dict.fromkeys(revisions))
    if len(distinct) > 1:
        return f"the cited pages carry different revisions {list(distinct)}; applicability is not established"
    return None


def _resolution_for(
    callout: CalloutObservation,
    plan_members: Sequence[PlanMemberObservation],
    detail_index: Mapping[tuple[str | None, str], Sequence[DetailTitleObservation]],
) -> CalloutResolution:
    notes = list(callout.notes)
    binding = _evaluate_binding(callout, plan_members)
    candidates = binding.candidates
    plan_member = binding.plan_member
    target_details: tuple[DetailTitleObservation, ...] = ()
    target_detail = None
    if callout.target_sheet is None or callout.target_detail is None:
        state = STATE_MISSING_TARGET
        reason = "the callout does not state a unique target sheet and detail"
    else:
        target_details = tuple(detail_index.get(
            (callout.target_sheet, callout.target_detail), ()))
        if len(target_details) == 1:
            target_detail = target_details[0]
        elif not target_details:
            state = STATE_MISSING_TARGET
            reason = (f"no detail {callout.target_detail!r} was found on "
                      f"{callout.target_sheet!r}")
        else:
            state = STATE_AMBIGUOUS_LEADER
            reason = (f"{len(target_details)} detail titles match "
                      f"{callout.target_detail!r} on {callout.target_sheet!r}")
        if target_details and len(target_details) == 1:
            if plan_member is None:
                state = STATE_AMBIGUOUS_LEADER
                reason = binding.refusal or (
                    "no unique plan label is established by the binding gates")
            else:
                mismatch = _revision_mismatch(callout, plan_member, target_detail)
                if mismatch is not None:
                    state = STATE_INSUFFICIENT_IMAGE_EVIDENCE
                    reason = mismatch
                elif not target_detail.sections:
                    state = STATE_INSUFFICIENT_IMAGE_EVIDENCE
                    reason = "the target detail title states no section designation"
                elif plan_member.section_norm in target_detail.section_norms:
                    state = STATE_CONFIRMED_TEXTUAL_MATCH
                    reason = None
                else:
                    state = STATE_SECTION_MISMATCH
                    reason = (
                        f"plan section {plan_member.printed_section!r} is not among "
                        f"the detail sections {list(target_detail.sections)}")
        elif not target_details:
            pass
        else:
            reason = reason if 'reason' in locals() else None
    if state not in CALLOUT_STATES:
        state = STATE_INSUFFICIENT_IMAGE_EVIDENCE
        reason = "the comparison could not establish a state"
    if state == STATE_CONFIRMED_TEXTUAL_MATCH and reason is None:
        # A textual match is a comparison result, never a release from review. The flag is
        # True for every row so no consumer can read a printed-string match as engineering
        # confirmation or as permission to proceed.
        reason = ("the printed section strings match; this is textual evidence only, not "
                  "engineering confirmation, and the row still requires review")
    parenthetical_tokens = (() if target_detail is None
                            else target_detail.parenthetical_tokens)
    if state == STATE_CONFIRMED_TEXTUAL_MATCH and parenthetical_tokens:
        reason = (reason + "; the detail's parenthetical token(s) "
                  f"{list(parenthetical_tokens)} are preserved verbatim and uninterpreted, "
                  "and this match makes no claim about them")
    review_required = True
    matched = ()
    if plan_member is not None and target_detail is not None:
        matched = tuple(
            section for section in target_detail.sections
            if _section_norm(section) == plan_member.section_norm)
    notes.append("A detail/connection reference is not connection geometry.")
    if state == STATE_CONFIRMED_TEXTUAL_MATCH:
        notes.append("The printed section strings match; this is not engineering approval.")
    if parenthetical_tokens:
        notes.append(
            f"The detail prints parenthetical token(s) {list(parenthetical_tokens)}; they "
            f"are uninterpreted evidence and no resolution state satisfies or validates "
            f"them.")
    return CalloutResolution(
        callout=callout,
        plan_member=plan_member,
        target_detail=target_detail,
        state=state,
        matched_sections=matched,
        candidate_plan_members=candidates,
        candidate_details=target_details,
        conflicting=False,
        review_required=review_required,
        review_reason=reason,
        human_confirmation=None,
        connection_geometry=None,
        notes=tuple(notes),
    )


def resolve_callouts(evidence: CalloutEvidence) -> CalloutResolutionSet:
    """Resolve every extracted callout; retain every candidate and conflict."""
    index = build_detail_index(evidence.detail_titles)
    rows = tuple(
        _resolution_for(callout, evidence.plan_members, index)
        for callout in evidence.callouts
    )
    # Conflict: two resolutions for one plan member disagree on state or section.
    by_mark: dict[str, list[CalloutResolution]] = {}
    for row in rows:
        if row.plan_member is not None:
            by_mark.setdefault(row.plan_member.mark, []).append(row)
    conflicting = False
    for mark_rows in by_mark.values():
        signatures = {
            (row.state,
             tuple(row.matched_sections),
             None if row.target_detail is None else row.target_detail.printed_title)
            for row in mark_rows
        }
        if len(signatures) > 1:
            conflicting = True
            break
    return CalloutResolutionSet(
        source_pdf_sha256=evidence.source_pdf_sha256,
        rows=rows,
        conflicting=conflicting,
        notes=(
            "Resolution is a textual evidence classification only. It is not engineering "
            "verification, fabrication readiness or approval.",
            "Every candidate and observation is retained; no earlier resolution is "
            "overwritten.",
            "Every row requires review, including a CONFIRMED_TEXTUAL_MATCH, and carries "
            "human_confirmation=None. A textual match is never engineering confirmation.",
        ),
    )
