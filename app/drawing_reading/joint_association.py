"""OFFLINE, READ-ONLY JOINT/MEMBER ASSOCIATION (M1.3).

WHAT THIS IS
============
A deterministic reader that takes the M1.2 callout evidence — the callout tag, its leader
geometry, the plan labels and the detail titles — and asks a different question from M1.2:

    WHERE DOES THE LEADER END, and WHICH DRAWN MEMBERS MEET THERE?

M1.2 finishes at a PLAN-LABEL REGION. This drawing family does not print a callout's target
as a label at the leader's end: the leader ends at a drawn JOINT LOOP — a small closed
polyline around a member intersection — and the member names are printed ALONG the member
axes, several points away. A label-centric binding therefore either misses the target or,
worse, binds a label the leader merely crosses (A-12 E-04 crosses the B24 label on its way to
the joint).

This module supplies the missing layer: joint-loop evidence, member axes inferred from drawn
edge pairs, label attachments that must satisfy geometric gates, and a separate textual
section/revision comparison. It is read-only and offline. It reads a PDF's bytes, returns
frozen dataclasses, and writes nothing. It is not called by the extraction pipeline, by A006,
by the review surface, or by any database path.

WHAT IT REUSES
==============
J28's public geometry reader, unchanged:

    stroked_segments, PageGeometry, source_bytes

M1.2's public evidence reader and value types, unchanged:

    CalloutEvidence, CalloutObservation, CalloutLeader, DetailTitleObservation,
    LabelRegion, PlanMemberObservation, content_stream_text_runs, extract_callout_evidence

M1.2's private cycle helpers are NOT imported. The small, well-defined geometry predicates
(point-in-polygon, point-on-boundary, polygon area, cycle walk) are carried here with their
provenance noted, so that M1.2's logic cannot change as a side effect of this module and this
module cannot change M1.2 by reaching into it.

THE STATES
==========
Leader termination (`TERMINATION_KINDS`):

    JOINT_TERMINAL          exactly one joint loop contains the endpoint (or the endpoint is
                            on its boundary), with no second joint within the runner-up margin
    JOINT_AMBIGUOUS         two or more joint loops are plausible terminals; none is chosen
    LABEL_CROSSED           no joint terminal, but the final stroke crosses a label region
    LABEL_PASSED_NEAR       no joint terminal, but the endpoint lies within the proximity cap
                            of a label region without entering it
    MEMBER_EDGE_TERMINAL    no joint terminal, but the endpoint lies on a drawn member edge
    NO_TERMINAL             the leader geometry cannot establish an endpoint at all (M1.2's
                            loop/exit/branch/truncation refusals)

Member-axis state (`AXIS_STATES`):

    CLEAR_PAIR              one clear parallel edge pair describes the member axis
    MULTIPLE_PAIRS          more than one distinct profile group with the same orientation
                            meets the joint; every one is retained
    AMBIGUOUS_PROFILE       more than two parallel drawn edges yield several accepted pair
                            combinations that may describe ONE multi-line member profile;
                            the group is retained with every supporting edge and pair, and no
                            distinct members are claimed
    NO_PAIR                 no accepted edge pair describes an axis at this joint

Label attachment state (`ATTACHMENT_STATES`):

    ALONG_AXIS              every attachment gate passed
    AMBIGUOUS               more than one label passed the gates on one axis, or one label
                            passed the gates on more than one axis; all are retained
    ADJACENT_ONLY           near the joint but not attached to an axis; never used as evidence

Section support (`SECTION_SUPPORT`):

    EXACT_SET               the attached member section OCCURRENCES equal the detail's
                            section occurrences, every relevant member candidate is
                            accounted for, no candidate is profile-ambiguous, and the detail
                            is a two-sided steel connection
    PARTIAL                 the sets overlap but are not equal
    INCOMPLETE_EVIDENCE     the sets agree only after deduplication, or a relevant member
                            candidate has no section evidence / remains ambiguous, or the
                            detail is a one-sided block/interface connection. A complete
                            status is explicitly refused
    UNSUPPORTED             the target detail was resolved and the comparison ran, but no
                            member section evidence supports the detail
    NO_TARGET_DETAIL        a joint/member association exists, but the callout's target
                            detail could not be resolved, so the section comparison was NOT
                            PERFORMED. This is not an evaluated "unsupported" result
    NO_SECTION_EVIDENCE     the comparison ran and the target detail states no section
                            designation
    NOT_EVALUATED           the comparison was NOT PERFORMED because no joint/member
                            association exists. This is not an evaluated "unsupported" result

Connection scope (`CONNECTION_SCOPES`):

    STEEL_TO_STEEL          the detail states both sides as steel sections
    STEEL_TO_INTERFACE      the detail is a block/interface connection (e.g. `Block
                            Seating`); at most one steel side is identified
    UNKNOWN                 the scope cannot be established

Revision state (`REVISION_STATES`): SAME, MISMATCH or UNKNOWN.

Every EXACT_SET is a TEXTUAL comparison, and even then only of section occurrences: it is not
engineering confirmation, not a connection design and not fabrication readiness. Every row
keeps `review_required=True`, `human_confirmation=None` and `connection_geometry=None`.

UNINTERPRETED PARENTHETICAL TOKENS
==================================
A detail title may print a numeric parenthetical such as `(1)` or `(3)`. It is preserved
verbatim in `detail_parenthetical_tokens`. Its meaning is NOT established, and EXACT_SET
neither satisfies nor validates it: `parenthetical_tokens_interpreted` is always `False`.

WHAT THIS MODULE WILL NOT DO
============================
  * It does not treat a joint loop as proof of a physical connection. A loop is a drawn
    symbol; the association is an inference recorded with its evidence.
  * It does not bind a member label by nearest distance. A label attaches only when the
    orientation, perpendicular, along-axis and span gates all pass; otherwise it is
    ADJACENT_ONLY or absent.
  * It does not choose a winner when multiple members meet at a joint. Every axis and every
    attached label is retained.
  * It does not let a callout's own leader stroke create a member axis. Every segment the M1.2
    leader trace walked is excluded from the edge-pair pool by recorded provenance, not by a
    direction or proximity guess.
  * It does not report the candidate-axis count as a verified member count.
  * It does not interpret a parenthetical count printed in a detail title, and no section
    state may be read as satisfying or validating one.
  * It does not promote an exact section-set match to a confirmed association. Even E-04 and
    E-22 — whose sets match — remain candidate associations.
  * It does not invent a human confirmation, a connection type, weld/bolt geometry or a
    member identity. `connection_geometry` is always None.
  * It does not persist anything, register a PDF as a source, or touch A006, the pipeline,
    storage or a migration.
"""
from __future__ import annotations

import dataclasses
import io
import math
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

import pypdf

from app.cad_engine.source_address import SourceAddress
# The geometry reader is taken through M1.2 rather than by importing J28's extractor
# directly. M1.2 is the offline, read-only consumer J28's own importer pin already declares;
# adding a fourth direct importer would make J28's exact pin fail, and the pin is a real
# boundary, not a formality. M1.2 re-exports the primitives unchanged.
from app.drawing_reading.callout_resolution import (
    LABEL_REGION_MAX_DISTANCE_PT,
    LEADER_SNAP_PT,
    CalloutEvidence,
    CalloutLeader,
    CalloutObservation,
    DetailTitleObservation,
    LabelRegion,
    PageGeometry,
    PlanMemberObservation,
    content_stream_text_runs,
    extract_callout_evidence,
    source_bytes,
    stroked_segments,
)

__all__ = [
    "JOINT_SCHEMA",
    "TERMINATION_JOINT_TERMINAL",
    "TERMINATION_JOINT_AMBIGUOUS",
    "TERMINATION_LABEL_CROSSED",
    "TERMINATION_LABEL_PASSED_NEAR",
    "TERMINATION_MEMBER_EDGE_TERMINAL",
    "TERMINATION_NO_TERMINAL",
    "TERMINATION_KINDS",
    "AXIS_CLEAR_PAIR",
    "AXIS_MULTIPLE_PAIRS",
    "AXIS_AMBIGUOUS_PROFILE",
    "AXIS_NO_PAIR",
    "AXIS_STATES",
    "ATTACHMENT_ALONG_AXIS",
    "ATTACHMENT_AMBIGUOUS",
    "ATTACHMENT_ADJACENT_ONLY",
    "ATTACHMENT_STATES",
    "SECTION_EXACT_SET",
    "SECTION_PARTIAL",
    "SECTION_UNSUPPORTED",
    "SECTION_NO_TARGET_DETAIL",
    "SECTION_INCOMPLETE_EVIDENCE",
    "SECTION_NOT_EVALUATED",
    "SECTION_NO_SECTION_EVIDENCE",
    "SECTION_SUPPORT",
    "CONNECTION_STEEL_TO_STEEL",
    "CONNECTION_STEEL_TO_INTERFACE",
    "CONNECTION_UNKNOWN",
    "CONNECTION_SCOPES",
    "REVISION_SAME",
    "REVISION_MISMATCH",
    "REVISION_UNKNOWN",
    "REVISION_STATES",
    "JointMarker",
    "RejectedJointCandidate",
    "MemberEdge",
    "MemberAxis",
    "MemberLabelAttachment",
    "JointMemberCandidate",
    "LeaderTermination",
    "JointAssociation",
    "JointAssociationSet",
    "JointEvidence",
    "detect_joint_markers",
    "infer_member_axes",
    "attach_member_labels",
    "classify_leader_termination",
    "associate_joint",
    "extract_joint_evidence",
    "resolve_joint_associations",
]

#: v4 adds NO_TARGET_DETAIL: a joint row whose target detail cannot be resolved is no
#: longer reported as an evaluated UNSUPPORTED. v3 adds NOT_EVALUATED, uninterpreted
#: parenthetical tokens, and all-cause incomplete reasons. v2 added leader-track exclusion,
#: profile grouping, connection scope, occurrence evidence and the unverified member-count
#: flag. No external consumer reads either mapping.
JOINT_SCHEMA = "steelspec-joint-association-4"

TERMINATION_JOINT_TERMINAL = "JOINT_TERMINAL"
TERMINATION_JOINT_AMBIGUOUS = "JOINT_AMBIGUOUS"
TERMINATION_LABEL_CROSSED = "LABEL_CROSSED"
TERMINATION_LABEL_PASSED_NEAR = "LABEL_PASSED_NEAR"
TERMINATION_MEMBER_EDGE_TERMINAL = "MEMBER_EDGE_TERMINAL"
TERMINATION_NO_TERMINAL = "NO_TERMINAL"
TERMINATION_KINDS = (
    TERMINATION_JOINT_TERMINAL,
    TERMINATION_JOINT_AMBIGUOUS,
    TERMINATION_LABEL_CROSSED,
    TERMINATION_LABEL_PASSED_NEAR,
    TERMINATION_MEMBER_EDGE_TERMINAL,
    TERMINATION_NO_TERMINAL,
)

AXIS_CLEAR_PAIR = "CLEAR_PAIR"
AXIS_MULTIPLE_PAIRS = "MULTIPLE_PAIRS"
#: More than two parallel drawn edges yield several accepted edge pairs that may describe ONE
#: multi-line member profile. The group is reported as one ambiguous profile, never as N
#: distinct members.
AXIS_AMBIGUOUS_PROFILE = "AMBIGUOUS_PROFILE"
AXIS_NO_PAIR = "NO_PAIR"
AXIS_STATES = (
    AXIS_CLEAR_PAIR, AXIS_MULTIPLE_PAIRS, AXIS_AMBIGUOUS_PROFILE, AXIS_NO_PAIR)

ATTACHMENT_ALONG_AXIS = "ALONG_AXIS"
ATTACHMENT_AMBIGUOUS = "AMBIGUOUS"
ATTACHMENT_ADJACENT_ONLY = "ADJACENT_ONLY"
ATTACHMENT_STATES = (
    ATTACHMENT_ALONG_AXIS, ATTACHMENT_AMBIGUOUS, ATTACHMENT_ADJACENT_ONLY)

SECTION_EXACT_SET = "EXACT_SET"
SECTION_PARTIAL = "PARTIAL"
SECTION_UNSUPPORTED = "UNSUPPORTED"
#: A joint/member association exists, but the callout's target detail could not be resolved,
#: so the section comparison was NOT PERFORMED. This is distinct from UNSUPPORTED, which
#: means the detail WAS resolved and the comparison ran and found no supporting member
#: section. A missing target is not an evaluated negative.
SECTION_NO_TARGET_DETAIL = "NO_TARGET_DETAIL"
#: The observed sections may still support the detail, but the evidence does not account for
#: every relevant member candidate OR the occurrence multiplicities do not meet OR the
#: connection is one-sided. It is an explicit refusal of a "complete" status, not a mismatch.
SECTION_INCOMPLETE_EVIDENCE = "INCOMPLETE_EVIDENCE"
#: Section support was NOT PERFORMED because no joint/member association exists (no joint
#: terminal). This is distinct from UNSUPPORTED, which means the comparison ran and found no
#: supporting member section.
SECTION_NOT_EVALUATED = "NOT_EVALUATED"
SECTION_NO_SECTION_EVIDENCE = "NO_SECTION_EVIDENCE"
SECTION_SUPPORT = (
    SECTION_EXACT_SET, SECTION_PARTIAL, SECTION_INCOMPLETE_EVIDENCE,
    SECTION_UNSUPPORTED, SECTION_NO_TARGET_DETAIL, SECTION_NO_SECTION_EVIDENCE,
    SECTION_NOT_EVALUATED)

#: What the target detail says about the TWO sides of the connection. A steel-to-block or
#: other interface detail identifies at most one steel side; a steel-section match on that
#: side must never imply that the other side has been identified.
CONNECTION_STEEL_TO_STEEL = "STEEL_TO_STEEL"
CONNECTION_STEEL_TO_INTERFACE = "STEEL_TO_INTERFACE"
CONNECTION_UNKNOWN = "UNKNOWN"
CONNECTION_SCOPES = (
    CONNECTION_STEEL_TO_STEEL, CONNECTION_STEEL_TO_INTERFACE, CONNECTION_UNKNOWN)

REVISION_SAME = "SAME"
REVISION_MISMATCH = "MISMATCH"
REVISION_UNKNOWN = "UNKNOWN"
REVISION_STATES = (REVISION_SAME, REVISION_MISMATCH, REVISION_UNKNOWN)

COORDINATE_PRECISION = 2

# --- joint-loop census -------------------------------------------------------------------
# MEASURED on the real A-12/A-16 set: a joint loop is a closed 14-segment polyline, bbox
# 16.5-17.0 pt, area ~248-261 pt^2, widths 0.25, and contains NO text. Callout tag bubbles are
# 25.5 pt across, area ~585, and contain the E-xx/A-xx callout text. The two primitives are
# separated by size, area, segment count and text occupancy.
JOINT_SNAP_PT = LEADER_SNAP_PT          # 0.5 pt; J28's own coincidence tolerance
JOINT_SHORT_SEGMENT_PT = 9.0            # a joint loop's chords are short
JOINT_MIN_SEGMENTS = 8
JOINT_MIN_DIM_PT = 13.0
JOINT_MAX_DIM_PT = 21.0
JOINT_MIN_AREA_PT2 = 180.0
JOINT_MAX_AREA_PT2 = 330.0
#: A loop containing readable text is not a joint marker. This is the discriminator that
#: separates a 25.5 pt callout bubble from a 17 pt joint loop even if a size rule were wrong.
JOINT_TEXT_INSIDE_REFUSES = True

# --- leader termination -------------------------------------------------------------------
#: The endpoint is a terminal when it lies inside a joint loop or within this tolerance of
#: its boundary. MEASURED on the four observed cases: boundary distances 0.01-1.16 pt.
JOINT_ENDPOINT_BOUNDARY_TOL_PT = 1.5
#: A second joint this close to the chosen one makes the terminal ambiguous, not a winner.
JOINT_CENTRE_RUNNER_UP_MARGIN_PT = 5.0
#: How far from an endpoint a drawn edge may be to be called a member-edge terminal.
MEMBER_EDGE_TERMINAL_TOL_PT = 1.0
MEMBER_EDGE_MIN_LENGTH_PT = 30.0

# --- member axes ---------------------------------------------------------------------------
# MEASURED on the four observed joints: edge pairs separated by 3.77-8.76 pt, overlap
# 40.3-250.5 pt, widths 0.13-0.5, and the pair's midline passes within a few points of the
# joint centre. Centerlines and dimension lines can duplicate an axis; near-coincident pairs
# are collapsed conservatively and the duplicates are retained in the representative's
# provenance rather than discarded.
AXIS_EDGE_SEARCH_PT = 14.0
AXIS_MIN_EDGE_LENGTH_PT = 30.0
AXIS_ORIENTATION_TOLERANCE_PT = 1.0      # |dy| for horizontal / |dx| for vertical
AXIS_MAX_EDGE_OFFSET_PT = 8.0            # perpendicular offset from the joint centre
AXIS_MIN_SEPARATION_PT = 3.0
AXIS_MAX_SEPARATION_PT = 12.0
AXIS_MIN_OVERLAP_PT = 10.0
AXIS_JOINT_END_TOLERANCE_PT = 11.0
AXIS_DEDUPE_MIDLINE_TOL_PT = 0.5
#: Two drawn edges within this perpendicular distance, with overlapping spans, are the same
#: drawn line (a duplicated stroke or a centreline overprint). Their pair combinations belong
#: to one profile group; they are never presented as separate members.
AXIS_PROFILE_EDGE_MATCH_PT = 0.5
#: A profile with more than this many distinct parallel lines has more than one possible edge
#: pair. It is reported as one AMBIGUOUS_PROFILE group, because the pairs may be one
#: multi-line member profile and the geometry cannot establish that they are separate members.
AXIS_PROFILE_LINE_LIMIT = 2

# --- label attachment ----------------------------------------------------------------------
# MEASURED on the four observed labels: perpendicular 6.0-9.9 pt, along-axis 27.4-83.0 pt,
# reading direction exactly 0 deg or 90 deg. The windows are wider than the observations and
# are gates, not preferences: a label that fails one is ADJACENT_ONLY, never a candidate.
LABEL_AXIS_MAX_PERPENDICULAR_PT = 16.0
LABEL_AXIS_MAX_ALONG_PT = 120.0
LABEL_AXIS_MAX_ORIENTATION_DELTA_DEGREES = 12.0
LABEL_AXIS_MIN_SPAN_OVERLAP_PT = 0.0
ADJACENT_LABEL_MAX_DISTANCE_PT = 25.0

#: Termination-independent proximity cap, reused from M1.2 (the rule is not widened here).
PASSED_NEAR_MAX_DISTANCE_PT = LABEL_REGION_MAX_DISTANCE_PT


# =========================================================================================
# Small geometry predicates. These are deliberately local copies of the rules M1.2 and J28
# use; importing M1.2's private helpers would couple this module to a milestone it must not
# modify, and duplicating three pure predicates is cheaper than that coupling.
# =========================================================================================
def _round(value: float) -> float:
    return round(float(value), COORDINATE_PRECISION)


def _distance(a: Sequence[float], b: Sequence[float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _point_in_polygon(
    point: Sequence[float],
    polygon: Sequence[Sequence[float]],
) -> bool:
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
    tolerance: float = JOINT_SNAP_PT,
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


def _polygon_boundary_distance(
    point: Sequence[float],
    polygon: Sequence[Sequence[float]],
) -> float:
    """The shortest distance from a point to a polygon's drawn edges."""
    x, y = point
    best = math.inf
    count = len(polygon)
    for index in range(count):
        x1, y1 = polygon[index]
        x2, y2 = polygon[(index + 1) % count]
        dx, dy = x2 - x1, y2 - y1
        length_squared = dx * dx + dy * dy
        if length_squared == 0.0:
            best = min(best, math.hypot(x - x1, y - y1))
            continue
        projection = ((x - x1) * dx + (y - y1) * dy) / length_squared
        projection = min(max(projection, 0.0), 1.0)
        best = min(best, math.hypot(x - (x1 + projection * dx),
                                    y - (y1 + projection * dy)))
    return best


def _polygon_area(polygon: Sequence[Sequence[float]]) -> float:
    total = 0.0
    count = len(polygon)
    for index in range(count):
        x1, y1 = polygon[index]
        x2, y2 = polygon[(index + 1) % count]
        total += x1 * y2 - x2 * y1
    return abs(total) / 2.0


def _segment_intersects_rect(
    first: Sequence[float],
    second: Sequence[float],
    rect: tuple[float, float, float, float],
    *,
    tolerance: float = 1e-9,
) -> bool:
    """Liang-Barsky clipping against the closed rectangle `(u0, v0, u1, v1)`."""
    u0, v0, u1, v1 = rect
    x0, y0 = first
    x1, y1 = second
    dx, dy = x1 - x0, y1 - y0
    lower, upper = 0.0, 1.0
    for p, q in ((-dx, x0 - u0), (dx, u1 - x0), (-dy, y0 - v0), (dy, v1 - y0)):
        if abs(p) <= tolerance:
            if q < -tolerance:
                return False
            continue
        ratio = q / p
        if p < 0:
            if ratio > upper + tolerance:
                return False
            lower = max(lower, ratio)
        else:
            if ratio < lower - tolerance:
                return False
            upper = min(upper, ratio)
    return lower <= upper + tolerance


def _vertex_key(point: Sequence[float]) -> tuple[int, int]:
    return (int(round(point[0] / JOINT_SNAP_PT)),
            int(round(point[1] / JOINT_SNAP_PT)))


def _key_point(key: tuple[int, int]) -> tuple[float, float]:
    return (_round(key[0] * JOINT_SNAP_PT), _round(key[1] * JOINT_SNAP_PT))


def _clean(text: str) -> str:
    return " ".join(str(text).split())


# =========================================================================================
# Records
# =========================================================================================
@dataclasses.dataclass(frozen=True)
class JointMarker:
    """One detected joint loop: a drawn closed polyline, and nothing about its meaning.

    `centre` is the bounding-box centre, `vertices` are the drawn vertices in cycle order,
    `drawn_segment_count` counts the segments the loop was assembled from, and
    `snapped_vertex_count` counts the distinct snapped vertices. `text_runs_inside` is kept
    as an explicit field even though an accepted marker must have none: it is the evidence
    that the "no text inside" gate was actually applied.
    """
    evidence_id: str
    source_address: SourceAddress
    centre: tuple[float, float]
    bounding_box: tuple[float, float, float, float]
    vertices: tuple[tuple[float, float], ...]
    drawn_segment_count: int
    snapped_vertex_count: int
    area_pt2: float
    drawn_widths: tuple[float, ...]
    text_runs_inside: tuple[str, ...]
    note: str | None = None

    def as_mapping(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "source_address": self.source_address.as_mapping(),
            "centre": list(self.centre),
            "bounding_box": list(self.bounding_box),
            "vertices": [list(point) for point in self.vertices],
            "drawn_segment_count": self.drawn_segment_count,
            "snapped_vertex_count": self.snapped_vertex_count,
            "area_pt2": self.area_pt2,
            "drawn_widths": list(self.drawn_widths),
            "text_runs_inside": list(self.text_runs_inside),
            "note": self.note,
        }


@dataclasses.dataclass(frozen=True)
class RejectedJointCandidate:
    """A loop-shaped drawn component that was NOT accepted, with its measured reason.

    Rejected candidates are retained so that "no joint here" is an accountable statement
    rather than an absence. A callout tag bubble is reported with reason
    `CALLOUT_TAG_BUBBLE`; a 17 pt loop containing text with `TEXT_INSIDE`.
    """
    evidence_id: str
    source_address: SourceAddress
    centre: tuple[float, float]
    bounding_box: tuple[float, float, float, float]
    drawn_segment_count: int
    area_pt2: float
    reason: str
    text_runs_inside: tuple[str, ...] = ()

    def as_mapping(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "source_address": self.source_address.as_mapping(),
            "centre": list(self.centre),
            "bounding_box": list(self.bounding_box),
            "drawn_segment_count": self.drawn_segment_count,
            "area_pt2": self.area_pt2,
            "reason": self.reason,
            "text_runs_inside": list(self.text_runs_inside),
        }


@dataclasses.dataclass(frozen=True)
class MemberEdge:
    """One drawn, long, axis-aligned edge near a joint. A drawn fact, not a member."""
    evidence_id: str
    source_address: SourceAddress
    orientation: str                       # "H" or "V"
    constant: float                        # y for H, x for V
    span: tuple[float, float]               # the along-axis extent
    length_pt: float
    width_pt: float
    a: tuple[float, float]
    b: tuple[float, float]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "source_address": self.source_address.as_mapping(),
            "orientation": self.orientation,
            "constant": self.constant,
            "span": list(self.span),
            "length_pt": self.length_pt,
            "width_pt": self.width_pt,
            "a": list(self.a),
            "b": list(self.b),
        }


@dataclasses.dataclass(frozen=True)
class MemberAxis:
    """A member axis inferred from one parallel edge pair.

    The axis is the midline between `edge_a` and `edge_b`, measured from the drawn segments.
    `separation_pt` is the distance between the two edges, `overlap_pt` is the along-axis span
    they share, and `widths` are the two drawn stroke widths. `duplicate_pairs` retains any
    near-coincident pairs collapsed into this representative, so deduplication never destroys
    the raw measurement it discarded.
    """
    evidence_id: str
    source_address: SourceAddress
    orientation: str                       # "H" or "V"
    orientation_degrees: float             # 0.0 or 90.0
    midline: float
    separation_pt: float
    overlap_pt: float
    span: tuple[float, float]
    edge_a: MemberEdge
    edge_b: MemberEdge
    widths: tuple[float, float]
    state: str
    duplicate_pairs: tuple[tuple[float, float, float, float], ...] = ()
    note: str | None = None
    #: Every distinct drawn edge that supports this candidate, including edges beyond the
    #: representative pair. An ambiguous multi-line profile keeps ALL of them.
    supporting_edges: tuple[MemberEdge, ...] = ()
    #: Every accepted pair measurement in this profile group: (midline, separation, overlap,
    #: max width). This is the pair-combination evidence, retained rather than collapsed.
    pair_combinations: tuple[tuple[float, float, float, float], ...] = ()
    #: The number of distinct parallel drawn lines in the group after near-coincident edges
    #: are merged. More than `AXIS_PROFILE_LINE_LIMIT` makes the profile ambiguous.
    profile_line_count: int = 0
    profile_ambiguous: bool = False

    def as_mapping(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "source_address": self.source_address.as_mapping(),
            "orientation": self.orientation,
            "orientation_degrees": self.orientation_degrees,
            "midline": self.midline,
            "separation_pt": self.separation_pt,
            "overlap_pt": self.overlap_pt,
            "span": list(self.span),
            "edge_a": self.edge_a.as_mapping(),
            "edge_b": self.edge_b.as_mapping(),
            "widths": list(self.widths),
            "state": self.state,
            "duplicate_pairs": [list(item) for item in self.duplicate_pairs],
            "note": self.note,
            "supporting_edges": [item.as_mapping() for item in self.supporting_edges],
            "pair_combinations": [list(item) for item in self.pair_combinations],
            "profile_line_count": self.profile_line_count,
            "profile_ambiguous": self.profile_ambiguous,
        }


@dataclasses.dataclass(frozen=True)
class MemberLabelAttachment:
    """A plan label measured against one axis, and whether it attached.

    `perpendicular_pt` is the label centroid's distance from the axis midline; `along_pt` is
    its distance from the joint along the axis; `orientation_delta_degrees` is the difference
    between the label's reading direction and the axis; `side` is the side of the axis the
    label sits on. `state` is ALONG_AXIS, AMBIGUOUS or ADJACENT_ONLY. Only ALONG_AXIS and
    AMBIGUOUS attachments can contribute section evidence; ADJACENT_ONLY never does.
    """
    label: PlanMemberObservation
    axis_evidence_id: str | None
    perpendicular_pt: float | None
    along_pt: float | None
    orientation_delta_degrees: float | None
    side: str | None
    state: str
    note: str | None = None

    def as_mapping(self) -> dict[str, Any]:
        return {
            "label": self.label.as_mapping(),
            "axis_evidence_id": self.axis_evidence_id,
            "perpendicular_pt": self.perpendicular_pt,
            "along_pt": self.along_pt,
            "orientation_delta_degrees": self.orientation_delta_degrees,
            "side": self.side,
            "state": self.state,
            "note": self.note,
        }


@dataclasses.dataclass(frozen=True)
class JointMemberCandidate:
    """One inferred member at a joint: an axis, its attachments and its uncertainties."""
    joint_evidence_id: str
    axis: MemberAxis
    labels: tuple[MemberLabelAttachment, ...]
    adjacent_labels: tuple[MemberLabelAttachment, ...]
    section_norms: tuple[str, ...]
    uncertainties: tuple[str, ...]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "joint_evidence_id": self.joint_evidence_id,
            "axis": self.axis.as_mapping(),
            "labels": [item.as_mapping() for item in self.labels],
            "adjacent_labels": [item.as_mapping() for item in self.adjacent_labels],
            "section_norms": list(self.section_norms),
            "uncertainties": list(self.uncertainties),
        }


@dataclasses.dataclass(frozen=True)
class LeaderTermination:
    """Where one callout's leader ended, with crossed/passed-near labels kept separate.

    `kind` is a `TERMINATION_KINDS` value. `joint` is set only for JOINT_TERMINAL; for
    JOINT_AMBIGUOUS every candidate is in `joint_candidates`. `crossed_labels` and
    `passed_near_labels` are recorded independently of the terminal: E-04 crosses B24 AND
    ends at a joint loop, and both facts are retained. `leader_geometry` is M1.2's record,
    unchanged.
    """
    callout: CalloutObservation
    kind: str
    endpoint: tuple[float, float] | None
    joint: JointMarker | None
    joint_candidates: tuple[JointMarker, ...]
    joint_boundary_distance_pt: float | None
    joint_centre_distance_pt: float | None
    runner_up_joint_distance_pt: float | None
    crossed_labels: tuple[PlanMemberObservation, ...]
    passed_near_labels: tuple[PlanMemberObservation, ...]
    member_edge: MemberEdge | None
    leader_geometry: CalloutLeader
    note: str | None = None

    def as_mapping(self) -> dict[str, Any]:
        return {
            "callout": self.callout.as_mapping(),
            "kind": self.kind,
            "endpoint": None if self.endpoint is None else list(self.endpoint),
            "joint": None if self.joint is None else self.joint.as_mapping(),
            "joint_candidates": [item.as_mapping() for item in self.joint_candidates],
            "joint_boundary_distance_pt": self.joint_boundary_distance_pt,
            "joint_centre_distance_pt": self.joint_centre_distance_pt,
            "runner_up_joint_distance_pt": self.runner_up_joint_distance_pt,
            "crossed_labels": [item.as_mapping() for item in self.crossed_labels],
            "passed_near_labels": [item.as_mapping() for item in self.passed_near_labels],
            "member_edge": None if self.member_edge is None
            else self.member_edge.as_mapping(),
            "leader_geometry": self.leader_geometry.as_mapping(),
            "note": self.note,
        }


@dataclasses.dataclass(frozen=True)
class JointAssociation:
    """One callout's joint/member association, with the textual comparison kept separate."""
    termination: LeaderTermination
    joint: JointMarker | None
    members: tuple[JointMemberCandidate, ...]
    axis_state: str
    target_detail: DetailTitleObservation | None
    detail_section_norms: tuple[str, ...]
    matched_member_sections: tuple[str, ...]
    unsupported_member_sections: tuple[str, ...]
    unmatched_detail_sections: tuple[str, ...]
    section_support: str
    revision_state: str
    revisions: tuple[str, ...]
    review_required: bool
    review_reason: str | None
    human_confirmation: None
    connection_geometry: None
    uncertainties: tuple[str, ...]
    notes: tuple[str, ...]
    #: STEEL_TO_STEEL, STEEL_TO_INTERFACE or UNKNOWN, read from the target detail's title.
    connection_scope: str = CONNECTION_UNKNOWN
    #: The detail's printed section occurrences, WITH repeats (normalised).
    detail_section_occurrences: tuple[str, ...] = ()
    #: The distinct attached member labels' section occurrences, WITH repeats.
    member_section_occurrences: tuple[str, ...] = ()
    #: Parenthetical tokens printed in the target detail, verbatim and UNINTERPRETED. The
    #: section-support state makes no claim about them.
    detail_parenthetical_tokens: tuple[str, ...] = ()
    #: Always False today. `members` is a list of CANDIDATE axes, not a verified member count;
    #: this field makes that explicit to any downstream reader.
    member_count_verified: bool = False

    def as_mapping(self) -> dict[str, Any]:
        return {
            "callout_id": self.termination.callout.callout_identifier,
            "target_sheet": self.termination.callout.target_sheet,
            "target_detail": self.termination.callout.target_detail,
            "termination": self.termination.as_mapping(),
            "joint": None if self.joint is None else self.joint.as_mapping(),
            "members": [item.as_mapping() for item in self.members],
            "axis_state": self.axis_state,
            "target_detail_evidence": None if self.target_detail is None
            else self.target_detail.as_mapping(),
            "detail_section_norms": list(self.detail_section_norms),
            "matched_member_sections": list(self.matched_member_sections),
            "unsupported_member_sections": list(self.unsupported_member_sections),
            "unmatched_detail_sections": list(self.unmatched_detail_sections),
            "section_support": self.section_support,
            "revision_state": self.revision_state,
            "revisions": list(self.revisions),
            "review_required": self.review_required,
            "review_reason": self.review_reason,
            "human_confirmation": self.human_confirmation,
            "connection_geometry": self.connection_geometry,
            "uncertainties": list(self.uncertainties),
            "notes": list(self.notes),
            "connection_scope": self.connection_scope,
            "detail_section_occurrences": list(self.detail_section_occurrences),
            "member_section_occurrences": list(self.member_section_occurrences),
            "detail_parenthetical_tokens": list(self.detail_parenthetical_tokens),
            "parenthetical_tokens_interpreted": False,
            "member_count_verified": self.member_count_verified,
        }


@dataclasses.dataclass(frozen=True)
class JointAssociationSet:
    """Every callout's association, every candidate, and the rules that produced them."""
    source_pdf_sha256: str
    page_count: int
    pages_extracted: tuple[int, ...]
    joint_markers: tuple[JointMarker, ...]
    rejected_candidates: tuple[RejectedJointCandidate, ...]
    rows: tuple[JointAssociation, ...]
    notes: tuple[str, ...]
    rule_set: tuple[tuple[str, str], ...]

    @property
    def termination_counts(self) -> tuple[tuple[str, int], ...]:
        return tuple((kind, sum(1 for row in self.rows
                                if row.termination.kind == kind))
                     for kind in TERMINATION_KINDS)

    @property
    def section_support_counts(self) -> tuple[tuple[str, int], ...]:
        return tuple((state, sum(1 for row in self.rows
                                 if row.section_support == state))
                     for state in SECTION_SUPPORT)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": JOINT_SCHEMA,
            "source_pdf_sha256": self.source_pdf_sha256,
            "page_count": self.page_count,
            "pages_extracted": list(self.pages_extracted),
            "joint_marker_count": len(self.joint_markers),
            "rejected_candidate_count": len(self.rejected_candidates),
            "row_count": len(self.rows),
            "termination_counts": dict(self.termination_counts),
            "section_support_counts": dict(self.section_support_counts),
            "joint_markers": [item.as_mapping() for item in self.joint_markers],
            "rejected_candidates": [item.as_mapping() for item in self.rejected_candidates],
            "rows": [row.as_mapping() for row in self.rows],
            "notes": list(self.notes),
            "rule_set": [[name, value] for name, value in self.rule_set],
        }


@dataclasses.dataclass(frozen=True)
class JointEvidence:
    """The PDF's joint markers, plus the M1.2 evidence they are associated with.

    `joint_shaped_count_by_page` counts every closed loop that passed the size/area rules
    BEFORE the no-text gate. `joint_markers` is the accepted, text-free set. The difference is
    visible in `rejected_candidates`, not silently dropped.
    """
    source_pdf_sha256: str
    page_count: int
    pages_extracted: tuple[int, ...]
    callout_evidence: CalloutEvidence
    joint_markers: tuple[JointMarker, ...]
    rejected_candidates: tuple[RejectedJointCandidate, ...]
    joint_shaped_count_by_page: tuple[tuple[int, int], ...]
    page_identity_by_page: tuple[tuple[int, tuple[tuple[str, Any], ...]], ...]
    text_runs_by_page: tuple[tuple[int, tuple[Any, ...]], ...]
    notes: tuple[str, ...]
    rule_set: tuple[tuple[str, str], ...]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": JOINT_SCHEMA,
            "source_pdf_sha256": self.source_pdf_sha256,
            "page_count": self.page_count,
            "pages_extracted": list(self.pages_extracted),
            "joint_shaped_count_by_page": dict(self.joint_shaped_count_by_page),
            "page_identity": {
                str(page): dict(items) for page, items in self.page_identity_by_page
            },
            "joint_marker_count": len(self.joint_markers),
            "rejected_candidate_count": len(self.rejected_candidates),
            "joint_markers": [item.as_mapping() for item in self.joint_markers],
            "rejected_candidates": [item.as_mapping() for item in self.rejected_candidates],
            "callout_evidence": self.callout_evidence.as_mapping(),
            "notes": list(self.notes),
            "rule_set": [[name, value] for name, value in self.rule_set],
        }


# =========================================================================================
# Joint-loop census
# =========================================================================================
def _source_address(
    *,
    page_number: int,
    page_identity: Mapping[str, Any],
    document_sha256: str,
) -> SourceAddress:
    return SourceAddress(
        drawing_id=page_identity.get("drawing_id"),
        page_number=page_number,
        document_sha256=document_sha256,
        drawing_number=page_identity.get("drawing_number"),
        revision=page_identity.get("revision"),
    )


def _ordered_cycle(
    vertices: Sequence[tuple[int, int]],
    adjacency: Mapping[tuple[int, int], Mapping[tuple[int, int], Any]],
) -> list[tuple[int, int]] | None:
    """Walk a degree-2 component once, deterministically, from its smallest vertex."""
    if not vertices:
        return None
    start = min(vertices)
    if len(adjacency.get(start, {})) != 2:
        return None
    path = [start]
    previous: tuple[int, int] | None = None
    current = start
    while True:
        neighbours = sorted(adjacency.get(current, ()))
        candidates = [item for item in neighbours if item != previous]
        if not candidates:
            return None
        nxt = candidates[0]
        if nxt == start:
            return path if len(path) >= 3 else None
        if nxt in path:
            return None
        path.append(nxt)
        previous, current = current, nxt
        if len(path) > len(vertices) + 1:
            return None


def _visible_text_runs(runs: Sequence[Any]) -> tuple[Any, ...]:
    return tuple(run for run in runs if any(ch.strip() for ch in str(run.text)))


def detect_joint_markers(
    geometry: PageGeometry,
    text_runs: Sequence[Any],
    *,
    page_number: int,
    page_identity: Mapping[str, Any],
    document_sha256: str,
) -> tuple[tuple[JointMarker, ...], tuple[RejectedJointCandidate, ...], int]:
    """Every joint loop on one page, plus every loop-shaped candidate that was rejected.

    A joint loop is a closed drawn component whose snapped vertices each have degree exactly
    two, whose bounding box is 13-21 pt in both directions, whose area is 180-330 pt^2, and
    whose interior contains no readable text. The last gate is what makes a callout bubble
    — a 25.5 pt loop containing `E-xx`/`A-xx` text — ineligible even if the size windows were
    ever wrong. The returned count is the number of loops that passed the size/area gates
    BEFORE the text gate, so the census is auditable.
    """
    short = [segment for segment in geometry.segments
             if _distance(segment.a, segment.b) <= JOINT_SHORT_SEGMENT_PT]
    parent: dict[tuple[int, int], tuple[int, int]] = {}

    def find(node: tuple[int, int]) -> tuple[int, int]:
        root = node
        while parent[root] != root:
            root = parent[root]
        while parent[node] != node:
            nxt = parent[node]
            parent[node] = root
            node = nxt
        return root

    def union(first: tuple[int, int], second: tuple[int, int]) -> None:
        root_a, root_b = find(first), find(second)
        if root_a != root_b:
            if root_a <= root_b:
                parent[root_b] = root_a
            else:
                parent[root_a] = root_b

    for segment in short:
        start, end = _vertex_key(segment.a), _vertex_key(segment.b)
        if start == end:
            continue
        parent.setdefault(start, start)
        parent.setdefault(end, end)
        union(start, end)

    components: dict[tuple[int, int], list[Any]] = defaultdict(list)
    for segment in short:
        start = _vertex_key(segment.a)
        if start in parent:
            components[find(start)].append(segment)

    visible = _visible_text_runs(text_runs)
    accepted: list[JointMarker] = []
    rejected: list[RejectedJointCandidate] = []
    shaped = 0

    for root in sorted(components):
        segments = sorted(
            components[root],
            key=lambda item: (item.a, item.b, item.width))
        adjacency: dict[tuple[int, int], dict[tuple[int, int], Any]] = defaultdict(dict)
        degree: Counter[tuple[int, int]] = Counter()
        for segment in segments:
            start, end = _vertex_key(segment.a), _vertex_key(segment.b)
            if start == end:
                continue
            adjacency[start][end] = segment
            adjacency[end][start] = segment
            degree[start] += 1
            degree[end] += 1
        if len(segments) < JOINT_MIN_SEGMENTS or not degree:
            continue
        if not all(value == 2 for value in degree.values()):
            continue
        vertices = sorted(degree)
        points = [_key_point(key) for key in vertices]
        xs = [point[0] for point in points]
        ys = [point[1] for point in points]
        width = max(xs) - min(xs)
        height = max(ys) - min(ys)
        cycle = _ordered_cycle(vertices, adjacency)
        if cycle is None:
            continue
        polygon = tuple(_key_point(key) for key in cycle)
        area = _polygon_area(polygon)
        bbox = (min(xs), min(ys), max(xs), max(ys))
        centre = (_round((min(xs) + max(xs)) / 2.0),
                  _round((min(ys) + max(ys)) / 2.0))
        text_inside = tuple(sorted(dict.fromkeys(
            run.text for run in visible
            if _point_in_polygon((run.x, run.y), polygon))))
        evidence_id = f"joint:{page_number}:{centre[0]}:{centre[1]}"
        address = _source_address(
            page_number=page_number, page_identity=page_identity,
            document_sha256=document_sha256)

        size_ok = (JOINT_MIN_DIM_PT <= width <= JOINT_MAX_DIM_PT
                   and JOINT_MIN_DIM_PT <= height <= JOINT_MAX_DIM_PT)
        area_ok = JOINT_MIN_AREA_PT2 <= area <= JOINT_MAX_AREA_PT2
        if not (size_ok and area_ok):
            # A callout bubble is 25.5 pt across (area ~585) and contains E-xx/A-xx text.
            # The 21.5 pt grid bubbles (letters A-R, area ~417) are a different symbol and
            # are not called callout bubbles.
            if 23.0 <= width <= 28.0 and 23.0 <= height <= 28.0:
                reason = "CALLOUT_TAG_BUBBLE"
            elif max(width, height) > JOINT_MAX_DIM_PT or area > JOINT_MAX_AREA_PT2:
                reason = "SYMBOL_OUT_OF_RANGE"
            else:
                reason = "DIMENSION_OR_AREA_OUT_OF_RANGE"
            rejected.append(RejectedJointCandidate(
                evidence_id=f"rejected:{page_number}:{centre[0]}:{centre[1]}",
                source_address=address,
                centre=centre,
                bounding_box=(_round(bbox[0]), _round(bbox[1]),
                              _round(bbox[2]), _round(bbox[3])),
                drawn_segment_count=len(segments),
                area_pt2=_round(area),
                reason=reason,
                text_runs_inside=text_inside,
            ))
            continue
        shaped += 1
        if text_inside and JOINT_TEXT_INSIDE_REFUSES:
            rejected.append(RejectedJointCandidate(
                evidence_id=f"rejected:{page_number}:{centre[0]}:{centre[1]}",
                source_address=address,
                centre=centre,
                bounding_box=(_round(bbox[0]), _round(bbox[1]),
                              _round(bbox[2]), _round(bbox[3])),
                drawn_segment_count=len(segments),
                area_pt2=_round(area),
                reason="TEXT_INSIDE",
                text_runs_inside=text_inside,
            ))
            continue
        accepted.append(JointMarker(
            evidence_id=evidence_id,
            source_address=address,
            centre=centre,
            bounding_box=(_round(bbox[0]), _round(bbox[1]),
                          _round(bbox[2]), _round(bbox[3])),
            vertices=polygon,
            drawn_segment_count=len(segments),
            snapped_vertex_count=len(vertices),
            area_pt2=_round(area),
            drawn_widths=tuple(sorted({_round(segment.width) for segment in segments})),
            text_runs_inside=text_inside,
            note="a closed drawn loop with no text inside; a joint CANDIDATE, not a "
                 "connection",
        ))

    accepted.sort(key=lambda item: (item.centre[1], item.centre[0], item.evidence_id))
    rejected.sort(key=lambda item: (item.centre[1], item.centre[0], item.reason))
    return tuple(accepted), tuple(rejected), shaped


# =========================================================================================
# Leader termination
# =========================================================================================
def _leader_refusal(leader: CalloutLeader) -> str | None:
    """Why M1.2's leader geometry cannot establish an endpoint, or None when it can."""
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


def _crossed_labels(
    callout: CalloutObservation,
    plan_members: Sequence[PlanMemberObservation],
    endpoint: tuple[float, float],
) -> tuple[PlanMemberObservation, ...]:
    """Labels whose oriented region the final leader stroke actually intersects."""
    terminal_from = callout.leader.terminal_from
    if terminal_from is None:
        return ()
    found: list[PlanMemberObservation] = []
    for member in plan_members:
        if member.source_address.page_number != callout.source_address.page_number:
            continue
        if (member.source_address.drawing_number
                and callout.source_address.drawing_number
                and member.source_address.drawing_number
                != callout.source_address.drawing_number):
            continue
        region: LabelRegion = member.label_region
        first = region.local(terminal_from)
        second = region.local(endpoint)
        rect = (0.0, region.descent, region.length, region.ascent)
        inside_first = (rect[0] <= first[0] <= rect[2]
                        and rect[1] <= first[1] <= rect[3])
        inside_second = (rect[0] <= second[0] <= rect[2]
                         and rect[1] <= second[1] <= rect[3])
        if inside_first and inside_second:
            continue
        if _segment_intersects_rect(first, second, rect):
            found.append(member)
    return tuple(sorted(found, key=lambda item: (item.mark, item.evidence_id)))


def _passed_near_labels(
    callout: CalloutObservation,
    plan_members: Sequence[PlanMemberObservation],
    endpoint: tuple[float, float],
) -> tuple[PlanMemberObservation, ...]:
    found: list[tuple[float, PlanMemberObservation]] = []
    for member in plan_members:
        if member.source_address.page_number != callout.source_address.page_number:
            continue
        if (member.source_address.drawing_number
                and callout.source_address.drawing_number
                and member.source_address.drawing_number
                != callout.source_address.drawing_number):
            continue
        distance = member.label_region.distance(endpoint)
        if distance <= PASSED_NEAR_MAX_DISTANCE_PT:
            found.append((distance, member))
    found.sort(key=lambda item: (item[0], item[1].mark, item[1].evidence_id))
    return tuple(member for _, member in found)


def _member_edge_at(
    geometry: PageGeometry,
    point: tuple[float, float],
    *,
    page_number: int,
    page_identity: Mapping[str, Any],
    document_sha256: str,
    leader_stroke: tuple[tuple[float, float], tuple[float, float]] | None = None,
) -> MemberEdge | None:
    """The nearest long drawn edge within the terminal tolerance of a point.

    The leader's own final stroke is excluded. Without that exclusion an endpoint would
    always find the stroke that drew it, and "the leader ends on a member edge" would be a
    claim about the leader rather than the drawing. `leader_stroke` is
    `(terminal_from, endpoint)` from M1.2's traced geometry.
    """
    best: tuple[float, Any] | None = None
    for segment in geometry.segments_near(point[0], point[1], MEMBER_EDGE_TERMINAL_TOL_PT):
        if _distance(segment.a, segment.b) < MEMBER_EDGE_MIN_LENGTH_PT:
            continue
        if leader_stroke is not None:
            first, second = leader_stroke
            forward = (_distance(segment.a, first) <= JOINT_SNAP_PT
                       and _distance(segment.b, second) <= JOINT_SNAP_PT)
            reverse = (_distance(segment.a, second) <= JOINT_SNAP_PT
                       and _distance(segment.b, first) <= JOINT_SNAP_PT)
            if forward or reverse:
                continue
        dx, dy = segment.b[0] - segment.a[0], segment.b[1] - segment.a[1]
        length_squared = dx * dx + dy * dy
        if length_squared == 0.0:
            continue
        projection = ((point[0] - segment.a[0]) * dx
                      + (point[1] - segment.a[1]) * dy) / length_squared
        projection = min(max(projection, 0.0), 1.0)
        near = (segment.a[0] + projection * dx, segment.a[1] + projection * dy)
        distance = _distance(point, near)
        if distance > MEMBER_EDGE_TERMINAL_TOL_PT:
            continue
        if best is None or distance < best[0]:
            best = (distance, segment)
    if best is None:
        return None
    segment = best[1]
    orientation = "H" if abs(segment.b[1] - segment.a[1]) <= abs(
        segment.b[0] - segment.a[0]) else "V"
    if orientation == "H":
        constant = _round((segment.a[1] + segment.b[1]) / 2.0)
        span = (_round(min(segment.a[0], segment.b[0])),
                _round(max(segment.a[0], segment.b[0])))
    else:
        constant = _round((segment.a[0] + segment.b[0]) / 2.0)
        span = (_round(min(segment.a[1], segment.b[1])),
                _round(max(segment.a[1], segment.b[1])))
    return MemberEdge(
        evidence_id=(f"edge:{page_number}:{orientation}:{constant}:"
                     f"{span[0]}:{span[1]}"),
        source_address=_source_address(
            page_number=page_number, page_identity=page_identity,
            document_sha256=document_sha256),
        orientation=orientation,
        constant=constant,
        span=span,
        length_pt=_round(_distance(segment.a, segment.b)),
        width_pt=_round(segment.width),
        a=(_round(segment.a[0]), _round(segment.a[1])),
        b=(_round(segment.b[0]), _round(segment.b[1])),
    )


def classify_leader_termination(
    callout: CalloutObservation,
    plan_members: Sequence[PlanMemberObservation],
    joint_markers: Sequence[JointMarker],
    geometry: PageGeometry,
    *,
    page_identity: Mapping[str, Any] | None = None,
    document_sha256: str = "",
) -> LeaderTermination:
    """Classify one callout's leader termination, keeping every candidate and label fact."""
    leader = callout.leader
    page_number = callout.source_address.page_number or 0
    identity = page_identity or {}
    endpoint = leader.endpoint
    refusal = _leader_refusal(leader)
    if refusal is not None or endpoint is None:
        return LeaderTermination(
            callout=callout,
            kind=TERMINATION_NO_TERMINAL,
            endpoint=None,
            joint=None,
            joint_candidates=(),
            joint_boundary_distance_pt=None,
            joint_centre_distance_pt=None,
            runner_up_joint_distance_pt=None,
            crossed_labels=(),
            passed_near_labels=(),
            member_edge=None,
            leader_geometry=leader,
            note=refusal or "the leader has no established endpoint",
        )

    same_page = [marker for marker in joint_markers
                 if marker.source_address.page_number == page_number]
    enclosing: list[tuple[float, JointMarker]] = []
    for marker in same_page:
        distance = _polygon_boundary_distance(endpoint, marker.vertices)
        if (_point_in_polygon(endpoint, marker.vertices)
                or distance <= JOINT_ENDPOINT_BOUNDARY_TOL_PT):
            enclosing.append((distance, marker))
    enclosing.sort(key=lambda item: (item[0], item[1].evidence_id))

    crossed = _crossed_labels(callout, plan_members, endpoint)
    passed = _passed_near_labels(callout, plan_members, endpoint)
    chosen: JointMarker | None = None
    candidates: tuple[JointMarker, ...] = ()
    boundary_distance: float | None = None
    centre_distance: float | None = None
    runner_up: float | None = None
    kind: str
    note: str | None = None

    if len(enclosing) == 1:
        boundary_distance, chosen = enclosing[0]
        centre_distance = _round(_distance(endpoint, chosen.centre))
        others = [marker for marker in same_page if marker is not chosen]
        nearest_other = min(
            ((_distance(endpoint, marker.centre), marker) for marker in others),
            key=lambda item: (item[0], item[1].evidence_id),
            default=None)
        if nearest_other is not None:
            runner_up = _round(nearest_other[0])
        if (nearest_other is not None
                and nearest_other[0] <= JOINT_CENTRE_RUNNER_UP_MARGIN_PT):
            kind = TERMINATION_JOINT_AMBIGUOUS
            candidates = (chosen, nearest_other[1])
            chosen = None
            note = (f"two joint loops are within {JOINT_CENTRE_RUNNER_UP_MARGIN_PT:.1f} pt "
                    f"of the endpoint; the terminal is not unique")
        else:
            kind = TERMINATION_JOINT_TERMINAL
            candidates = (chosen,)
            note = ("the leader endpoint lies in exactly one joint loop; the loop is a "
                    "joint CANDIDATE, not a connection")
    elif len(enclosing) > 1:
        kind = TERMINATION_JOINT_AMBIGUOUS
        candidates = tuple(marker for _, marker in enclosing)
        boundary_distance = enclosing[0][0]
        note = (f"{len(enclosing)} joint loops contain the endpoint or lie within "
                f"{JOINT_ENDPOINT_BOUNDARY_TOL_PT:.1f} pt of it; no terminal is chosen")
    else:
        boundary_distance = None
        centre_distance = None
        leader_stroke = None
        if leader.terminal_from is not None:
            leader_stroke = (leader.terminal_from, endpoint)
        edge = _member_edge_at(
            geometry, endpoint, page_number=page_number, page_identity=identity,
            document_sha256=document_sha256, leader_stroke=leader_stroke)
        if crossed:
            kind = TERMINATION_LABEL_CROSSED
            chosen = None
            note = ("the final leader stroke crosses a plan-label region; the crossed "
                    "label is recorded and is never the terminal")
        elif passed:
            kind = TERMINATION_LABEL_PASSED_NEAR
            chosen = None
            note = ("the leader endpoint is within the label proximity cap but outside "
                    "every joint loop; proximity is not a joint")
        elif edge is not None:
            kind = TERMINATION_MEMBER_EDGE_TERMINAL
            chosen = None
            note = ("the leader ends on a drawn member edge; an edge is not a joint loop")
        else:
            kind = TERMINATION_NO_TERMINAL
            chosen = None
            note = "no joint loop, crossed label, nearby label or member edge is established"

    edge = None
    if kind == TERMINATION_MEMBER_EDGE_TERMINAL:
        leader_stroke = None
        if leader.terminal_from is not None:
            leader_stroke = (leader.terminal_from, endpoint)
        edge = _member_edge_at(
            geometry, endpoint, page_number=page_number, page_identity=identity,
            document_sha256=document_sha256, leader_stroke=leader_stroke)

    return LeaderTermination(
        callout=callout,
        kind=kind,
        endpoint=(_round(endpoint[0]), _round(endpoint[1])),
        joint=chosen,
        joint_candidates=candidates,
        joint_boundary_distance_pt=None if boundary_distance is None
        else _round(boundary_distance),
        joint_centre_distance_pt=centre_distance,
        runner_up_joint_distance_pt=runner_up,
        crossed_labels=crossed,
        passed_near_labels=passed,
        member_edge=edge,
        leader_geometry=leader,
        note=note,
    )


# =========================================================================================
# Member axes
# =========================================================================================
def _member_edge(
    segment: Any,
    orientation: str,
    *,
    page_number: int,
    page_identity: Mapping[str, Any],
    document_sha256: str,
) -> MemberEdge:
    if orientation == "H":
        constant = _round((segment.a[1] + segment.b[1]) / 2.0)
        span = (_round(min(segment.a[0], segment.b[0])),
                _round(max(segment.a[0], segment.b[0])))
    else:
        constant = _round((segment.a[0] + segment.b[0]) / 2.0)
        span = (_round(min(segment.a[1], segment.b[1])),
                _round(max(segment.a[1], segment.b[1])))
    return MemberEdge(
        evidence_id=(f"edge:{page_number}:{orientation}:{constant}:"
                     f"{span[0]}:{span[1]}"),
        source_address=_source_address(
            page_number=page_number, page_identity=page_identity,
            document_sha256=document_sha256),
        orientation=orientation,
        constant=constant,
        span=span,
        length_pt=_round(_distance(segment.a, segment.b)),
        width_pt=_round(segment.width),
        a=(_round(segment.a[0]), _round(segment.a[1])),
        b=(_round(segment.b[0]), _round(segment.b[1])),
    )


def _segment_key(
    first: Sequence[float],
    second: Sequence[float],
) -> tuple[tuple[float, float], tuple[float, float]]:
    """An order-independent exact key for one drawn segment at the reported precision."""
    a = (_round(first[0]), _round(first[1]))
    b = (_round(second[0]), _round(second[1]))
    return (a, b) if a <= b else (b, a)


def _leader_segment_keys(
    leader_segments: Sequence[Sequence[float]],
) -> set[tuple[tuple[float, float], tuple[float, float]]]:
    keys: set[tuple[tuple[float, float], tuple[float, float]]] = set()
    for item in leader_segments:
        if len(item) != 4:
            continue
        keys.add(_segment_key((item[0], item[1]), (item[2], item[3])))
    return keys


def _axis_pairs(
    geometry: PageGeometry,
    centre: tuple[float, float],
    *,
    page_number: int,
    page_identity: Mapping[str, Any],
    document_sha256: str,
    leader_segments: Sequence[Sequence[float]] = (),
) -> tuple[list[tuple[str, float, float, float, MemberEdge, MemberEdge]], int]:
    """Every accepted parallel edge pair near a joint, before grouping.

    `leader_segments` are the segments M1.2's leader trace actually walked. They are excluded
    by exact provenance: a callout's own stroke is not a drawn member edge, even when it is
    long, axis-aligned and close to the joint. The second return value counts how many
    otherwise-eligible segments were excluded this way.
    """
    excluded_keys = _leader_segment_keys(leader_segments)
    edges: dict[str, list[tuple[float, float, MemberEdge]]] = {"H": [], "V": []}
    excluded_count = 0
    for segment in geometry.segments_near(centre[0], centre[1], AXIS_EDGE_SEARCH_PT):
        length = _distance(segment.a, segment.b)
        if length < AXIS_MIN_EDGE_LENGTH_PT:
            continue
        if _segment_key(segment.a, segment.b) in excluded_keys:
            excluded_count += 1
            continue
        dx = segment.b[0] - segment.a[0]
        dy = segment.b[1] - segment.a[1]
        if abs(dy) <= AXIS_ORIENTATION_TOLERANCE_PT:
            orientation = "H"
            constant = (segment.a[1] + segment.b[1]) / 2.0
            perpendicular = abs(centre[1] - constant)
        elif abs(dx) <= AXIS_ORIENTATION_TOLERANCE_PT:
            orientation = "V"
            constant = (segment.a[0] + segment.b[0]) / 2.0
            perpendicular = abs(centre[0] - constant)
        else:
            continue
        if perpendicular > AXIS_MAX_EDGE_OFFSET_PT:
            continue
        edge = _member_edge(
            segment, orientation, page_number=page_number,
            page_identity=page_identity, document_sha256=document_sha256)
        edges[orientation].append((_round(constant), length, edge))

    pairs: list[tuple[str, float, float, float, MemberEdge, MemberEdge]] = []
    for orientation in ("H", "V"):
        items = sorted(edges[orientation],
                       key=lambda item: (item[0], item[1], item[2].evidence_id))
        # The along-axis coordinate: x for a horizontal axis, y for a vertical one.
        joint_projection = centre[0] if orientation == "H" else centre[1]
        for first_index in range(len(items)):
            for second_index in range(first_index + 1, len(items)):
                first_constant, _, first_edge = items[first_index]
                second_constant, _, second_edge = items[second_index]
                separation = abs(second_constant - first_constant)
                if not (AXIS_MIN_SEPARATION_PT <= separation <= AXIS_MAX_SEPARATION_PT):
                    continue
                low = max(first_edge.span[0], second_edge.span[0])
                high = min(first_edge.span[1], second_edge.span[1])
                overlap = high - low
                if overlap < AXIS_MIN_OVERLAP_PT:
                    continue
                if not (low - AXIS_JOINT_END_TOLERANCE_PT <= joint_projection
                        <= high + AXIS_JOINT_END_TOLERANCE_PT):
                    continue
                pairs.append((
                    orientation,
                    _round((first_constant + second_constant) / 2.0),
                    _round(separation),
                    _round(overlap),
                    first_edge,
                    second_edge,
                ))
    return pairs, excluded_count


def _edges_are_same_line(first: MemberEdge, second: MemberEdge) -> bool:
    """Two drawn edges are the same LINE when they are near-coincident and span-overlap.

    Exact identity is not required: an overprinted stroke or centreline can be a few
    hundredths of a point away. The tolerance is a measured coincidence gate, not a
    similarity score, and a non-overlapping span never matches.
    """
    if first.orientation != second.orientation:
        return False
    if abs(first.constant - second.constant) > AXIS_PROFILE_EDGE_MATCH_PT:
        return False
    overlap = min(first.span[1], second.span[1]) - max(first.span[0], second.span[0])
    return overlap > 0.0


def _pair_shares_line(
    first: tuple[str, float, float, float, MemberEdge, MemberEdge],
    second: tuple[str, float, float, float, MemberEdge, MemberEdge],
) -> bool:
    return any(_edges_are_same_line(a, b)
               for a in (first[4], first[5])
               for b in (second[4], second[5]))


def _pair_measurement(
    pair: tuple[str, float, float, float, MemberEdge, MemberEdge],
) -> tuple[float, float, float, float]:
    _, midline, separation, overlap, first_edge, second_edge = pair
    return (midline, separation, overlap,
            _round(max(first_edge.width_pt, second_edge.width_pt)))


def _pairs_share_profile(
    first: tuple[str, float, float, float, MemberEdge, MemberEdge],
    second: tuple[str, float, float, float, MemberEdge, MemberEdge],
) -> bool:
    """Pairs belong to one profile when they share a drawn line or are near-coincident.

    The second clause is the M1.3 midline-dedupe rule: two pairs whose midlines differ by
    less than `AXIS_DEDUPE_MIDLINE_TOL_PT` are the same axis, so a duplicated stroke cannot
    be reported as a second member.
    """
    if _pair_shares_line(first, second):
        return True
    return abs(first[1] - second[1]) <= AXIS_DEDUPE_MIDLINE_TOL_PT


def _profile_components(
    pairs: Sequence[tuple[str, float, float, float, MemberEdge, MemberEdge]],
) -> list[list[tuple[str, float, float, float, MemberEdge, MemberEdge]]]:
    """Group accepted pairs that share a drawn line, transitively.

    A multi-line profile's pair combinations all share lines, so they form ONE component.
    Two components exist only when no accepted pair connects their lines (the separating
    span or offset is outside the axis gates). A cross-pair that does connect them makes the
    evidence indistinguishable from one multi-line profile, and the single ambiguous group is
    the conservative result.
    """
    parent = list(range(len(pairs)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for first_index in range(len(pairs)):
        for second_index in range(first_index + 1, len(pairs)):
            if _pairs_share_profile(pairs[first_index], pairs[second_index]):
                first_root, second_root = find(first_index), find(second_index)
                if first_root != second_root:
                    parent[second_root] = first_root

    components: dict[int, list[tuple[str, float, float, float, MemberEdge, MemberEdge]]]
    components = defaultdict(list)
    for index, pair in enumerate(pairs):
        components[find(index)].append(pair)
    return list(components.values())


def infer_member_axes(
    joint: JointMarker,
    geometry: PageGeometry,
    *,
    page_identity: Mapping[str, Any] | None = None,
    document_sha256: str = "",
    leader_segments: Sequence[Sequence[float]] = (),
) -> tuple[tuple[MemberAxis, ...], tuple[str, ...]]:
    """The member-axis CANDIDATES at one joint, grouped and conservatively reported.

    Accepted edge pairs are grouped by shared drawn line. One group with one pair is
    CLEAR_PAIR; one group with more than two distinct lines is AMBIGUOUS_PROFILE (the pairs
    may describe one multi-line member profile, so no distinct members are claimed); more than
    one group of an orientation is MULTIPLE_PAIRS. Every supporting edge and every pair
    measurement is retained. No group is chosen as the member, and the number of groups is
    not a verified member count.

    `leader_segments` is M1.2's recorded leader track; those segments are excluded from the
    edge pool by provenance before any pair is formed.
    """
    page_number = joint.source_address.page_number or 0
    identity = page_identity or {}
    pairs, excluded_count = _axis_pairs(
        geometry, joint.centre, page_number=page_number, page_identity=identity,
        document_sha256=document_sha256, leader_segments=leader_segments)
    uncertainties: list[str] = []
    if excluded_count:
        uncertainties.append(
            f"{excluded_count} drawn segment(s) from this callout's leader track were "
            f"excluded from the member-axis edge pool by recorded provenance")
    if not pairs:
        uncertainties.append(
            "no accepted parallel edge pair meets the axis gates at this joint")
        return (), tuple(sorted(set(uncertainties)))

    by_orientation: dict[str, list[
        tuple[str, float, float, float, MemberEdge, MemberEdge]]] = {"H": [], "V": []}
    for pair in pairs:
        by_orientation.setdefault(pair[0], []).append(pair)

    axes: list[MemberAxis] = []
    for orientation in ("H", "V"):
        orientation_pairs = by_orientation.get(orientation, [])
        if not orientation_pairs:
            continue
        orientation_degrees = 0.0 if orientation == "H" else 90.0
        components = _profile_components(orientation_pairs)
        multiple_groups = len(components) > 1
        for component in components:
            representative = max(
                component,
                key=lambda item: (item[3], item[2], -max(item[4].width_pt,
                                                         item[5].width_pt),
                                  item[4].evidence_id, item[5].evidence_id))
            duplicates = tuple(
                _pair_measurement(item)
                for item in component if item is not representative)
            pair_combinations = tuple(sorted({_pair_measurement(item)
                                              for item in component}))
            edges: list[MemberEdge] = []
            for item in component:
                for edge in (item[4], item[5]):
                    if edge not in edges:
                        edges.append(edge)
            edges.sort(key=lambda item: (item.constant, item.span, item.evidence_id))
            lines: list[list[MemberEdge]] = []
            for edge in edges:
                for line in lines:
                    if _edges_are_same_line(line[0], edge):
                        line.append(edge)
                        break
                else:
                    lines.append([edge])
            line_count = len(lines)
            profile_ambiguous = line_count > AXIS_PROFILE_LINE_LIMIT
            state = AXIS_CLEAR_PAIR
            note = None
            if multiple_groups:
                state = AXIS_MULTIPLE_PAIRS
                note = ("more than one distinct profile group with this orientation meets "
                        "the joint; every group is retained and none is chosen")
                uncertainties.append(
                    f"{orientation} orientation: {len(components)} distinct profile groups "
                    f"meet the joint")
            elif profile_ambiguous:
                state = AXIS_AMBIGUOUS_PROFILE
                note = (f"{line_count} parallel drawn edges form {len(component)} accepted "
                        f"pair combination(s) that may describe one multi-line member "
                        f"profile; every supporting edge is retained and no distinct members "
                        f"are claimed")
                uncertainties.append(
                    f"{orientation} orientation: {line_count} parallel edges may describe "
                    f"one multi-line member profile")
            if duplicates:
                note = ((note + "; ") if note else "") + (
                    "near-coincident pair measurements were collapsed into this "
                    "representative; they are retained in duplicate_pairs and "
                    "pair_combinations")
            _, midline, separation, overlap, first_edge, second_edge = representative
            low = max(first_edge.span[0], second_edge.span[0])
            high = min(first_edge.span[1], second_edge.span[1])
            axes.append(MemberAxis(
                evidence_id=f"axis:{page_number}:{orientation}:{midline}:"
                            f"{separation}:{overlap}:{line_count}:"
                            f"{edges[0].constant}:{edges[-1].constant}",
                source_address=_source_address(
                    page_number=page_number, page_identity=identity,
                    document_sha256=document_sha256),
                orientation=orientation,
                orientation_degrees=orientation_degrees,
                midline=midline,
                separation_pt=separation,
                overlap_pt=overlap,
                span=(_round(low), _round(high)),
                edge_a=first_edge,
                edge_b=second_edge,
                widths=(first_edge.width_pt, second_edge.width_pt),
                state=state,
                duplicate_pairs=duplicates,
                note=note,
                supporting_edges=tuple(edges),
                pair_combinations=pair_combinations,
                profile_line_count=line_count,
                profile_ambiguous=profile_ambiguous,
            ))
    axes.sort(key=lambda item: (item.orientation, item.midline, item.evidence_id))
    return tuple(axes), tuple(sorted(set(uncertainties)))


# =========================================================================================
# Label attachment
# =========================================================================================
def _region_along_span(
    region: LabelRegion,
    orientation: str,
) -> tuple[float, float]:
    corners = region.corners()
    values = [point[0] for point in corners] if orientation == "H" \
        else [point[1] for point in corners]
    return min(values), max(values)


def _label_measurement(
    label: PlanMemberObservation,
    axis: MemberAxis,
    joint_centre: tuple[float, float],
) -> tuple[float, float, float, str]:
    centroid = label.label_region.centroid()
    theta = label.orientation_degrees or 0.0
    axis_angle = 0.0 if axis.orientation == "H" else 90.0
    delta = abs((theta - axis_angle) % 180.0)
    delta = min(delta, 180.0 - delta)
    if axis.orientation == "H":
        perpendicular = abs(centroid[1] - axis.midline)
        along = abs(centroid[0] - joint_centre[0])
        side = "ABOVE" if centroid[1] >= axis.midline else "BELOW"
    else:
        perpendicular = abs(centroid[0] - axis.midline)
        along = abs(centroid[1] - joint_centre[1])
        side = "RIGHT" if centroid[0] >= axis.midline else "LEFT"
    return _round(perpendicular), _round(along), _round(delta), side


def attach_member_labels(
    joint: JointMarker,
    axes: Sequence[MemberAxis],
    plan_members: Sequence[PlanMemberObservation],
) -> tuple[tuple[JointMemberCandidate, ...], tuple[str, ...]]:
    """Attach plan labels to axes only when every geometric gate passes.

    The gates are: the label's reading direction is within 12 degrees of the axis; its
    centroid is within 16 pt perpendicular to the axis midline; it is within 120 pt along the
    axis from the joint; and its along-axis span overlaps the edge pair's span. A label that
    passes on one axis and fails on another is AMBIGUOUS on both; two labels passing on one
    axis are both retained as AMBIGUOUS. No label is chosen by nearest distance.
    """
    page_number = joint.source_address.page_number or 0
    pool = [label for label in plan_members
            if label.source_address.page_number == page_number
            and not (
                label.source_address.drawing_number
                and joint.source_address.drawing_number
                and label.source_address.drawing_number
                != joint.source_address.drawing_number)]
    passing: dict[str, list[tuple[MemberLabelAttachment, str]]] = defaultdict(list)
    adjacent: dict[str, list[MemberLabelAttachment]] = defaultdict(list)

    for axis in axes:
        for label in pool:
            perpendicular, along, delta, side = _label_measurement(
                label, axis, joint.centre)
            geometry_ok = (
                perpendicular <= LABEL_AXIS_MAX_PERPENDICULAR_PT
                and along <= LABEL_AXIS_MAX_ALONG_PT
                and delta <= LABEL_AXIS_MAX_ORIENTATION_DELTA_DEGREES)
            span_low, span_high = _region_along_span(label.label_region, axis.orientation)
            overlap = min(axis.span[1], span_high) - max(axis.span[0], span_low)
            if not geometry_ok:
                reason: str | None = (
                    "outside the label attachment windows "
                    "(orientation, perpendicular or along-axis distance)")
            elif overlap < LABEL_AXIS_MIN_SPAN_OVERLAP_PT:
                reason = "the label's along-axis span does not overlap the edge pair"
            else:
                reason = None
            if reason is not None:
                # Near the joint but failing at least one gate: retained as ADJACENT_ONLY
                # when it is close enough to be worth recording, never as evidence.
                if _distance(label.label_region.centroid(), joint.centre) \
                        <= ADJACENT_LABEL_MAX_DISTANCE_PT:
                    adjacent[axis.evidence_id].append(MemberLabelAttachment(
                        label=label,
                        axis_evidence_id=axis.evidence_id,
                        perpendicular_pt=perpendicular,
                        along_pt=along,
                        orientation_delta_degrees=delta,
                        side=side,
                        state=ATTACHMENT_ADJACENT_ONLY,
                        note=reason,
                    ))
                continue
            passing[axis.evidence_id].append((MemberLabelAttachment(
                label=label,
                axis_evidence_id=axis.evidence_id,
                perpendicular_pt=perpendicular,
                along_pt=along,
                orientation_delta_degrees=delta,
                side=side,
                state=ATTACHMENT_ALONG_AXIS,
                note="every label attachment gate passed",
            ), axis.evidence_id))

    # A label passing on more than one axis is ambiguous; mark every copy and retain them.
    by_label: dict[str, set[str]] = defaultdict(set)
    for axis_id, items in passing.items():
        for attachment, _ in items:
            by_label[attachment.label.evidence_id].add(axis_id)
    ambiguous_labels = {key for key, axis_ids in by_label.items() if len(axis_ids) > 1}

    candidates: list[JointMemberCandidate] = []
    uncertainties: list[str] = []
    for axis in axes:
        attachments: list[MemberLabelAttachment] = []
        for attachment, _ in passing.get(axis.evidence_id, ()):
            if len(passing[axis.evidence_id]) > 1 or \
                    attachment.label.evidence_id in ambiguous_labels:
                attachments.append(dataclasses.replace(
                    attachment,
                    state=ATTACHMENT_AMBIGUOUS,
                    note="more than one label passed the gates on one axis, or one label "
                         "passed on more than one axis; every candidate is retained",
                ))
            else:
                attachments.append(attachment)
        attachments.sort(key=lambda item: (
            item.along_pt or 0.0, item.perpendicular_pt or 0.0,
            item.label.mark, item.label.evidence_id))
        section_norms = tuple(dict.fromkeys(
            item.label.section_norm for item in attachments
            if item.state in (ATTACHMENT_ALONG_AXIS, ATTACHMENT_AMBIGUOUS)))
        axis_uncertainties: list[str] = []
        if not attachments:
            axis_uncertainties.append(
                "no plan label satisfies the attachment gates for this axis")
        if any(item.state == ATTACHMENT_AMBIGUOUS for item in attachments):
            axis_uncertainties.append(
                "the label attachment on this axis is ambiguous; every label is retained")
        if axis.state == AXIS_MULTIPLE_PAIRS:
            axis_uncertainties.append(
                "more than one distinct axis with this orientation meets the joint")
        candidates.append(JointMemberCandidate(
            joint_evidence_id=joint.evidence_id,
            axis=axis,
            labels=tuple(attachments),
            adjacent_labels=tuple(sorted(
                adjacent.get(axis.evidence_id, ()),
                key=lambda item: (item.label.mark, item.label.evidence_id))),
            section_norms=section_norms,
            uncertainties=tuple(axis_uncertainties),
        ))
        uncertainties.extend(axis_uncertainties)
    return tuple(candidates), tuple(sorted(set(uncertainties)))


# =========================================================================================
# Association
# =========================================================================================
def _target_detail_for(
    callout: CalloutObservation,
    detail_titles: Sequence[DetailTitleObservation],
) -> tuple[DetailTitleObservation | None, tuple[DetailTitleObservation, ...], str | None]:
    if callout.target_sheet is None or callout.target_detail is None:
        return None, (), "the callout does not state a unique target sheet and detail"
    matches = tuple(
        detail for detail in detail_titles
        if detail.target_sheet == callout.target_sheet
        and detail.detail_identifier == callout.target_detail)
    if not matches:
        return None, (), (f"no detail {callout.target_detail!r} was found on "
                          f"{callout.target_sheet!r}")
    if len(matches) > 1:
        return None, matches, (f"{len(matches)} detail titles match "
                              f"{callout.target_detail!r} on {callout.target_sheet!r}")
    return matches[0], matches, None


def _axis_state(axes: Sequence[MemberAxis]) -> str:
    if not axes:
        return AXIS_NO_PAIR
    if any(axis.state == AXIS_MULTIPLE_PAIRS for axis in axes):
        return AXIS_MULTIPLE_PAIRS
    if any(axis.state == AXIS_AMBIGUOUS_PROFILE for axis in axes):
        return AXIS_AMBIGUOUS_PROFILE
    return AXIS_CLEAR_PAIR


@dataclasses.dataclass(frozen=True)
class _SectionEvaluation:
    """One row's section comparison, with occurrences kept separate from the set."""
    support: str
    detail_sections: tuple[str, ...]
    detail_occurrences: tuple[str, ...]
    member_sections: tuple[str, ...]
    member_occurrences: tuple[str, ...]
    matched: tuple[str, ...]
    unsupported: tuple[str, ...]
    unmatched_detail: tuple[str, ...]
    reason: str | None


def _connection_scope(target_detail: DetailTitleObservation | None) -> str:
    """Whether the detail states two steel sides, one steel side plus an interface, or neither.

    A block/seating title is an INTERFACE detail: it can identify at most one steel side. A
    title that prints two section occurrences states both sides as steel, even when the two
    occurrences are the same designation.
    """
    if target_detail is None:
        return CONNECTION_UNKNOWN
    title = _clean(target_detail.printed_title).upper()
    if "BLOCK" in title or "SEATING" in title:
        return CONNECTION_STEEL_TO_INTERFACE
    if "BUTT WELDED" in title:
        return CONNECTION_STEEL_TO_STEEL
    if len(target_detail.section_norm_occurrences) >= 2:
        return CONNECTION_STEEL_TO_STEEL
    return CONNECTION_UNKNOWN


def _member_section_occurrences(
    members: Sequence[JointMemberCandidate],
) -> tuple[str, ...]:
    """Each distinct attached label's section, with repeats across labels preserved.

    A label is counted once even if it passes the attachment gates on more than one axis:
    it is one printed observation. Two labels with the same section remain two occurrences,
    which is the evidence that distinguishes one observed member from two.
    """
    occurrences: list[str] = []
    seen: set[str] = set()
    for member in members:
        for attachment in member.labels:
            if attachment.state not in (ATTACHMENT_ALONG_AXIS, ATTACHMENT_AMBIGUOUS):
                continue
            key = attachment.label.evidence_id
            if key in seen:
                continue
            seen.add(key)
            occurrences.append(attachment.label.section_norm)
    return tuple(occurrences)


def _unaccounted_member_notes(
    members: Sequence[JointMemberCandidate],
) -> tuple[str, ...]:
    """Why a member candidate cannot be accounted for by section evidence, if it cannot."""
    notes: list[str] = []
    for member in members:
        axis = member.axis
        if not member.labels:
            notes.append(
                f"the {axis.orientation} candidate at midline {axis.midline} carries no "
                f"section-bearing label")
        elif axis.state == AXIS_MULTIPLE_PAIRS:
            notes.append(
                f"the {axis.orientation} candidate at midline {axis.midline} shares its "
                f"orientation with another candidate group; the member count is not "
                f"established")
        elif axis.profile_ambiguous:
            notes.append(
                f"the {axis.orientation} candidate at midline {axis.midline} is an "
                f"ambiguous multi-line profile ({axis.profile_line_count} parallel edges); "
                f"it may be one member or more")
        elif any(attachment.state == ATTACHMENT_AMBIGUOUS
                 for attachment in member.labels):
            notes.append(
                f"the section-bearing label on the {axis.orientation} candidate at midline "
                f"{axis.midline} is ambiguous between labels or axes")
    return tuple(notes)


def _section_result(
    members: Sequence[JointMemberCandidate],
    target_detail: DetailTitleObservation | None,
    detail_note: str | None,
    connection_scope: str,
) -> _SectionEvaluation:
    detail_occurrences = (() if target_detail is None
                          else target_detail.section_norm_occurrences)
    detail_sections = tuple(dict.fromkeys(detail_occurrences))
    member_occurrences = _member_section_occurrences(members)
    member_sections = tuple(dict.fromkeys(member_occurrences))
    if target_detail is None:
        reason = detail_note or "no unique target detail title was found"
        return _SectionEvaluation(
            SECTION_NO_TARGET_DETAIL, detail_sections, detail_occurrences,
            member_sections, member_occurrences, (), (), (), reason)
    if not detail_occurrences:
        return _SectionEvaluation(
            SECTION_NO_SECTION_EVIDENCE, (), (), member_sections, member_occurrences,
            (), (), (),
            "the target detail title states no section designation; section support cannot "
            "be established")
    if not member_occurrences:
        return _SectionEvaluation(
            SECTION_UNSUPPORTED, detail_sections, detail_occurrences, (), (),
            (), (), detail_sections,
            "no plan label is attached to any member axis, so no member section supports the "
            "detail")
    detail_set = set(detail_sections)
    member_set = set(member_sections)
    matched = tuple(section for section in member_sections if section in detail_set)
    unsupported = tuple(section for section in member_sections if section not in detail_set)
    unmatched_detail = tuple(section for section in detail_sections
                             if section not in member_set)
    if member_set != detail_set:
        if matched:
            return _SectionEvaluation(
                SECTION_PARTIAL, detail_sections, detail_occurrences,
                member_sections, member_occurrences, matched, unsupported,
                unmatched_detail,
                f"the attached member sections only partly match the detail; unsupported "
                f"member sections {list(unsupported)}; unmatched detail sections "
                f"{list(unmatched_detail)}")
        return _SectionEvaluation(
            SECTION_UNSUPPORTED, detail_sections, detail_occurrences,
            member_sections, member_occurrences, matched, unsupported, unmatched_detail,
            f"none of the attached member sections appears in the detail; detail sections "
            f"{list(detail_sections)}")
    # The SETS agree. A complete status additionally requires agreement of occurrence
    # multiplicity, an accountable candidate for every member, and a two-sided steel detail.
    causes: list[str] = []
    if Counter(member_occurrences) != Counter(detail_occurrences):
        causes.append(
            "the observed member sections equal the detail only after deduplication: the "
            f"detail states {len(detail_occurrences)} occurrence(s) "
            f"{list(detail_occurrences)} and {len(member_occurrences)} distinct member "
            f"label(s) were observed {list(member_occurrences)}; one observed member cannot "
            f"be distinguished from two identical-section members")
    unaccounted = _unaccounted_member_notes(members)
    if unaccounted:
        causes.append(
            "the evidence does not account for every relevant member candidate: "
            + "; ".join(unaccounted))
    if connection_scope == CONNECTION_STEEL_TO_INTERFACE:
        causes.append(
            f"the target detail {target_detail.printed_title!r} is a one-sided "
            f"block/interface connection; a steel-section match identifies only the steel "
            f"side and does not identify the other side of the connection")
    if causes:
        return _SectionEvaluation(
            SECTION_INCOMPLETE_EVIDENCE, detail_sections, detail_occurrences,
            member_sections, member_occurrences, matched, unsupported, unmatched_detail,
            "incomplete section evidence — " + "; ".join(causes)
            + "; a complete section match is explicitly NOT claimed")
    return _SectionEvaluation(
        SECTION_EXACT_SET, detail_sections, detail_occurrences,
        member_sections, member_occurrences, matched, unsupported, unmatched_detail,
        None)


def _revision_result(
    callout: CalloutObservation,
    members: Sequence[JointMemberCandidate],
    target_detail: DetailTitleObservation | None,
) -> tuple[str, tuple[str, ...]]:
    revisions: list[str] = []
    addresses = [callout.source_address]
    for member in members:
        for attachment in member.labels:
            addresses.append(attachment.label.source_address)
    if target_detail is not None:
        addresses.append(target_detail.source_address)
    for address in addresses:
        if address.revision:
            revisions.append(address.revision.strip())
    distinct = tuple(sorted(dict.fromkeys(revisions)))
    if not distinct:
        return REVISION_UNKNOWN, ()
    if len(distinct) > 1:
        return REVISION_MISMATCH, distinct
    return REVISION_SAME, distinct


def associate_joint(
    termination: LeaderTermination,
    *,
    joint_markers: Sequence[JointMarker],
    plan_members: Sequence[PlanMemberObservation],
    detail_titles: Sequence[DetailTitleObservation],
    geometry: PageGeometry,
    page_identity: Mapping[str, Any] | None = None,
    document_sha256: str = "",
) -> JointAssociation:
    """One callout's full association: joint, axes, labels, sections, revisions."""
    callout = termination.callout
    joint = termination.joint
    notes = [
        "A joint loop is a drawn symbol and a candidate terminal, not proof of a physical "
        "connection.",
        "Member axes are inferred from parallel drawn edge pairs; they are not member "
        "identities.",
        "A label attachment is a geometric inference, not a semantic declaration.",
        "Section support compares section OCCURRENCES, never engineering confirmation; a "
        "complete status also requires every relevant member candidate to be accounted for.",
        "The member list is a list of CANDIDATE axes, not a verified member count.",
        "connection_geometry is always None: a printed detail reference is not connection "
        "geometry.",
        "A parenthetical token printed in a detail title is preserved verbatim and "
        "uninterpreted; no section-support state satisfies or validates it.",
    ]
    uncertainties: list[str] = []
    if termination.note:
        notes.append(termination.note)
    if termination.kind != TERMINATION_JOINT_TERMINAL or joint is None:
        target_detail, candidates, detail_note = _target_detail_for(
            callout, detail_titles)
        if detail_note:
            notes.append(detail_note)
        section_support = SECTION_NOT_EVALUATED
        detail_sections = () if target_detail is None else target_detail.section_norms
        detail_occurrences = (() if target_detail is None
                              else target_detail.section_norm_occurrences)
        parenthetical_tokens = (() if target_detail is None
                                else target_detail.parenthetical_tokens)
        if parenthetical_tokens:
            notes.append(
                f"the detail prints parenthetical token(s) {list(parenthetical_tokens)}; "
                f"they are preserved verbatim and uninterpreted, and this row's state makes "
                f"no claim about them")
        reason = (termination.note or termination.kind) + (
            "; no joint member association is established, so section support was NOT "
            "EVALUATED (this is not an evaluated 'unsupported' result)"
        )
        if candidates:
            notes.append(
                f"{len(candidates)} detail titles match the callout's target; every one is "
                f"retained")
        return JointAssociation(
            termination=termination,
            joint=None,
            members=(),
            axis_state=AXIS_NO_PAIR,
            target_detail=target_detail,
            detail_section_norms=detail_sections,
            matched_member_sections=(),
            unsupported_member_sections=(),
            unmatched_detail_sections=(),
            section_support=section_support,
            revision_state=REVISION_UNKNOWN,
            revisions=(),
            review_required=True,
            review_reason=reason,
            human_confirmation=None,
            connection_geometry=None,
            uncertainties=(termination.note,) if termination.note else (),
            notes=tuple(notes),
            connection_scope=_connection_scope(target_detail),
            detail_section_occurrences=detail_occurrences,
            member_section_occurrences=(),
            detail_parenthetical_tokens=parenthetical_tokens,
            member_count_verified=False,
        )

    axes, axis_uncertainties = infer_member_axes(
        joint, geometry, page_identity=page_identity,
        document_sha256=document_sha256,
        leader_segments=termination.leader_geometry.track_segments)
    members, label_uncertainties = attach_member_labels(joint, axes, plan_members)
    uncertainties.extend(axis_uncertainties)
    uncertainties.extend(label_uncertainties)
    if not axes:
        uncertainties.append("NO_PAIR: no member axis was inferred at this joint")
    target_detail, detail_candidates, detail_note = _target_detail_for(
        callout, detail_titles)
    if detail_note:
        notes.append(detail_note)
    parenthetical_tokens = (() if target_detail is None
                            else target_detail.parenthetical_tokens)
    if parenthetical_tokens:
        notes.append(
            f"the detail prints parenthetical token(s) {list(parenthetical_tokens)}; they "
            f"are preserved verbatim and uninterpreted, and this row's state makes no claim "
            f"about them")
    if len(detail_candidates) > 1:
        uncertainties.append(
            f"{len(detail_candidates)} detail titles match the callout's target; the target "
            f"detail is not unique")
    connection_scope = _connection_scope(target_detail)
    evaluation = _section_result(
        members, target_detail, detail_note, connection_scope)
    section_support = evaluation.support
    detail_sections = evaluation.detail_sections
    member_sections = evaluation.member_sections
    matched = evaluation.matched
    unsupported = evaluation.unsupported
    section_reason = evaluation.reason
    revision_state, revisions = _revision_result(callout, members, target_detail)
    if revision_state == REVISION_MISMATCH:
        uncertainties.append(
            f"the cited records carry different revisions {list(revisions)}; "
            f"applicability is not established")

    if section_reason:
        notes.append(section_reason)
    if section_support == SECTION_EXACT_SET:
        reason = (
            "the joint loop, inferred member axes and attached labels support a candidate "
            "joint/member association; the member section occurrences equal the detail's "
            "section occurrences and every relevant member candidate is accounted for; this "
            "is textual evidence only, not engineering confirmation; EXACT_SET compares "
            "printed section occurrences only and neither satisfies nor validates "
            + (f"the parenthetical token(s) {list(parenthetical_tokens)}"
               if parenthetical_tokens else "any parenthetical token")
        )
    elif section_support == SECTION_INCOMPLETE_EVIDENCE:
        # `_section_result` already ends its reason with the explicit refusal; do not repeat
        # it here (M1.8 lists every cause exactly once).
        reason = section_reason or (
            "the section evidence is incomplete; a complete section match is explicitly NOT "
            "claimed")
    elif section_support == SECTION_NO_SECTION_EVIDENCE:
        reason = ("the target detail states no section designation; section support cannot "
                  "be established")
    elif section_support == SECTION_NO_TARGET_DETAIL:
        reason = (
            "the callout's target detail could not be resolved, so the section comparison "
            "was NOT PERFORMED; this is not an evaluated 'unsupported' result"
            + (f"; {section_reason}" if section_reason else ""))
    elif section_support == SECTION_PARTIAL:
        reason = section_reason or (
            "the attached member sections only partly match the detail sections")
    else:
        reason = section_reason or "no member section evidence supports the detail"
    if revision_state == REVISION_MISMATCH:
        reason = f"{reason}; the cited records carry different revisions {list(revisions)}"
    if any(member.axis.state == AXIS_MULTIPLE_PAIRS for member in members):
        reason = f"{reason}; more than one distinct profile group meets the joint"
    if any(member.axis.profile_ambiguous for member in members):
        reason = (f"{reason}; at least one candidate is an ambiguous multi-line profile and "
                  f"is not counted as a distinct member")
    if any(attachment.state == ATTACHMENT_AMBIGUOUS
           for member in members for attachment in member.labels):
        reason = f"{reason}; the label attachment is ambiguous"

    return JointAssociation(
        termination=termination,
        joint=joint,
        members=members,
        axis_state=_axis_state(axes),
        target_detail=target_detail,
        detail_section_norms=detail_sections,
        matched_member_sections=matched,
        unsupported_member_sections=unsupported,
        unmatched_detail_sections=evaluation.unmatched_detail,
        section_support=section_support,
        revision_state=revision_state,
        revisions=revisions,
        review_required=True,
        review_reason=reason,
        human_confirmation=None,
        connection_geometry=None,
        uncertainties=tuple(sorted(set(uncertainties))),
        notes=tuple(notes),
        connection_scope=connection_scope,
        detail_section_occurrences=evaluation.detail_occurrences,
        member_section_occurrences=evaluation.member_occurrences,
        detail_parenthetical_tokens=parenthetical_tokens,
        member_count_verified=False,
    )


# =========================================================================================
# Reading a PDF
# =========================================================================================
def _rule_set() -> tuple[tuple[str, str], ...]:
    return (
        ("joint_schema", JOINT_SCHEMA),
        ("joint_snap_pt", str(JOINT_SNAP_PT)),
        ("joint_short_segment_pt", str(JOINT_SHORT_SEGMENT_PT)),
        ("joint_min_segments", str(JOINT_MIN_SEGMENTS)),
        ("joint_min_dim_pt", str(JOINT_MIN_DIM_PT)),
        ("joint_max_dim_pt", str(JOINT_MAX_DIM_PT)),
        ("joint_min_area_pt2", str(JOINT_MIN_AREA_PT2)),
        ("joint_max_area_pt2", str(JOINT_MAX_AREA_PT2)),
        ("joint_text_inside_refuses", str(JOINT_TEXT_INSIDE_REFUSES)),
        ("joint_endpoint_boundary_tol_pt", str(JOINT_ENDPOINT_BOUNDARY_TOL_PT)),
        ("joint_centre_runner_up_margin_pt", str(JOINT_CENTRE_RUNNER_UP_MARGIN_PT)),
        ("member_edge_terminal_tol_pt", str(MEMBER_EDGE_TERMINAL_TOL_PT)),
        ("member_edge_min_length_pt", str(MEMBER_EDGE_MIN_LENGTH_PT)),
        ("axis_edge_search_pt", str(AXIS_EDGE_SEARCH_PT)),
        ("axis_min_edge_length_pt", str(AXIS_MIN_EDGE_LENGTH_PT)),
        ("axis_orientation_tolerance_pt", str(AXIS_ORIENTATION_TOLERANCE_PT)),
        ("axis_max_edge_offset_pt", str(AXIS_MAX_EDGE_OFFSET_PT)),
        ("axis_min_separation_pt", str(AXIS_MIN_SEPARATION_PT)),
        ("axis_max_separation_pt", str(AXIS_MAX_SEPARATION_PT)),
        ("axis_min_overlap_pt", str(AXIS_MIN_OVERLAP_PT)),
        ("axis_joint_end_tolerance_pt", str(AXIS_JOINT_END_TOLERANCE_PT)),
        ("axis_dedupe_midline_tol_pt", str(AXIS_DEDUPE_MIDLINE_TOL_PT)),
        ("axis_profile_edge_match_pt", str(AXIS_PROFILE_EDGE_MATCH_PT)),
        ("axis_profile_line_limit", str(AXIS_PROFILE_LINE_LIMIT)),
        ("axis_leader_track_excluded", "True"),
        ("label_axis_max_perpendicular_pt", str(LABEL_AXIS_MAX_PERPENDICULAR_PT)),
        ("label_axis_max_along_pt", str(LABEL_AXIS_MAX_ALONG_PT)),
        ("label_axis_max_orientation_delta_degrees",
         str(LABEL_AXIS_MAX_ORIENTATION_DELTA_DEGREES)),
        ("label_axis_min_span_overlap_pt", str(LABEL_AXIS_MIN_SPAN_OVERLAP_PT)),
        ("adjacent_label_max_distance_pt", str(ADJACENT_LABEL_MAX_DISTANCE_PT)),
        ("passed_near_max_distance_pt", str(PASSED_NEAR_MAX_DISTANCE_PT)),
        ("coordinate_precision", str(COORDINATE_PRECISION)),
        ("termination_kinds", ",".join(TERMINATION_KINDS)),
        ("axis_states", ",".join(AXIS_STATES)),
        ("attachment_states", ",".join(ATTACHMENT_STATES)),
        ("section_support", ",".join(SECTION_SUPPORT)),
        ("section_not_evaluated_meaning", "NO_JOINT_ASSOCIATION"),
        ("section_no_target_detail_meaning", "TARGET_DETAIL_UNRESOLVED"),
        ("incomplete_reason", "ALL_DETECTED_CAUSES"),
        ("parenthetical_tokens", "PRESERVED_UNINTERPRETED"),
        ("connection_scopes", ",".join(CONNECTION_SCOPES)),
        ("member_count_verified", "False (the member count is a candidate-axis count)"),
        ("revision_states", ",".join(REVISION_STATES)),
    )


def extract_joint_evidence(
    pdf: Any,
    *,
    page_identity: Mapping[int, Mapping[str, Any]] | None = None,
    pages: Sequence[int] | None = None,
) -> JointEvidence:
    """Read joint markers and the M1.2 evidence they are associated with.

    The M1.2 reader is the one place callout text/leader/label/detail evidence is produced;
    this function adds only the drawn joint-loop census. It reads the PDF's bytes through
    J28's own `source_bytes`, so the digest is the same document hash M1.2 records.
    """
    callout_evidence = extract_callout_evidence(
        pdf, page_identity=page_identity, pages=pages)
    payload = source_bytes(pdf)
    digest = callout_evidence.source_pdf_sha256
    try:
        reader = pypdf.PdfReader(io.BytesIO(payload))
    except Exception as error:  # noqa: BLE001 — J28's own refusal boundary
        raise ValueError(
            f"the source PDF could not be opened as a PDF ({error.__class__.__name__})."
        ) from error

    count = len(reader.pages)
    wanted = tuple(pages) if pages is not None else tuple(range(1, count + 1))
    identity_map = page_identity or {}
    markers: list[JointMarker] = []
    rejected: list[RejectedJointCandidate] = []
    shaped_counts: list[tuple[int, int]] = []
    identity_by_page: list[tuple[int, tuple[tuple[str, Any], ...]]] = []
    text_by_page: list[tuple[int, tuple[Any, ...]]] = []

    for page_number in wanted:
        page = reader.pages[page_number - 1]
        identity = identity_map.get(page_number) or {}
        geometry = PageGeometry(stroked_segments(page))
        text_runs = content_stream_text_runs(page, reader, page_number)
        page_markers, page_rejected, shaped = detect_joint_markers(
            geometry, text_runs,
            page_number=page_number, page_identity=identity,
            document_sha256=digest)
        markers.extend(page_markers)
        rejected.extend(page_rejected)
        shaped_counts.append((page_number, shaped))
        identity_by_page.append((page_number, tuple(sorted(identity.items()))))
        text_by_page.append((page_number, tuple(text_runs)))

    return JointEvidence(
        source_pdf_sha256=digest,
        page_count=count,
        pages_extracted=wanted,
        callout_evidence=callout_evidence,
        joint_markers=tuple(sorted(markers, key=lambda item: (
            item.source_address.page_number or 0, item.centre[1], item.centre[0],
            item.evidence_id))),
        rejected_candidates=tuple(sorted(rejected, key=lambda item: (
            item.source_address.page_number or 0, item.centre[1], item.centre[0],
            item.reason))),
        joint_shaped_count_by_page=tuple(shaped_counts),
        page_identity_by_page=tuple(identity_by_page),
        text_runs_by_page=tuple(text_by_page),
        notes=(
            "Joint markers are closed drawn loops that passed the size, area, topology and "
            "no-text gates. They are joint CANDIDATES, not connections.",
            "Callout tag bubbles (25.5 pt, area ~585, containing E-xx/A-xx text) are recorded "
            "as rejected candidates, never as joint loops.",
            "A joint loop containing readable text is rejected and its text is retained in "
            "the rejection's text_runs_inside.",
            "The M1.2 callout, plan-label and detail-title evidence is reused unchanged; no "
            "M1.2 rule, threshold or stored reading was modified.",
            "No OCR, vision inference, persistence or human confirmation is used.",
            "A joint loop carries no connection type, weld/bolt geometry or member identity.",
        ),
        rule_set=_rule_set(),
    )


def _geometry_by_page(
    pdf: Any,
    pages: Sequence[int],
) -> dict[int, PageGeometry]:
    payload = source_bytes(pdf)
    try:
        reader = pypdf.PdfReader(io.BytesIO(payload))
    except Exception as error:  # noqa: BLE001
        raise ValueError(
            f"the source PDF could not be opened as a PDF ({error.__class__.__name__})."
        ) from error
    return {page_number: PageGeometry(stroked_segments(reader.pages[page_number - 1]))
            for page_number in pages}


def resolve_joint_associations(
    evidence: JointEvidence,
    *,
    pdf: Any | None = None,
) -> JointAssociationSet:
    """Resolve every callout's joint/member association from the joint evidence.

    `evidence` already carries the joint markers and the M1.2 evidence, but not the drawn
    segments themselves. Axis inference needs those segments, so the caller must supply the
    same source as a path or as bytes. A caller holding only the frozen evidence cannot
    reconstruct the linework, and this function refuses rather than guess.
    """
    if pdf is None:
        raise ValueError(
            "resolve_joint_associations needs the source PDF for member-axis geometry; "
            "a frozen evidence set alone cannot reconstruct drawn edges"
        )
    geometries = _geometry_by_page(pdf, evidence.pages_extracted)
    callout_evidence = evidence.callout_evidence
    identity_map = {page: dict(items) for page, items in evidence.page_identity_by_page}
    rows: list[JointAssociation] = []
    for callout in callout_evidence.callouts:
        page_number = callout.source_address.page_number or 0
        geometry = geometries.get(page_number)
        if geometry is None:
            raise ValueError(f"no geometry was read for page {page_number}.")
        identity = identity_map.get(page_number, {})
        termination = classify_leader_termination(
            callout, callout_evidence.plan_members, evidence.joint_markers, geometry,
            page_identity=identity,
            document_sha256=evidence.source_pdf_sha256)
        rows.append(associate_joint(
            termination,
            joint_markers=evidence.joint_markers,
            plan_members=callout_evidence.plan_members,
            detail_titles=callout_evidence.detail_titles,
            geometry=geometry,
            page_identity=identity,
            document_sha256=evidence.source_pdf_sha256,
        ))
    rows.sort(key=lambda row: (
        row.termination.callout.source_address.page_number or 0,
        row.termination.callout.annotation_y,
        row.termination.callout.annotation_x,
        row.termination.callout.callout_identifier or "",
        row.termination.callout.evidence_id,
    ))
    return JointAssociationSet(
        source_pdf_sha256=evidence.source_pdf_sha256,
        page_count=evidence.page_count,
        pages_extracted=evidence.pages_extracted,
        joint_markers=evidence.joint_markers,
        rejected_candidates=evidence.rejected_candidates,
        rows=tuple(rows),
        notes=(
            "Every row is review-required and carries human_confirmation=None and "
            "connection_geometry=None.",
            "Every candidate joint, axis, label and detail is retained; no earlier "
            "observation is overwritten.",
            "An EXACT_SET section comparison is textual evidence over section occurrences, "
            "not engineering confirmation. INCOMPLETE_EVIDENCE explicitly refuses a complete "
            "status when the evidence cannot account for every member candidate or the "
            "connection is one-sided, and lists every detected cause. NOT_EVALUATED means no "
            "joint association existed and section support was not performed. "
            "NO_TARGET_DETAIL means a joint association existed but its target detail could "
            "not be resolved, so the comparison was not performed; it is not an evaluated "
            "UNSUPPORTED result.",
            "A crossed label is recorded separately and is never treated as the leader "
            "terminal.",
            "Ambiguous member associations (multiple axes, labels or joint terminals) remain "
            "explicit and are never resolved by proximity.",
        ),
        rule_set=evidence.rule_set,
    )
