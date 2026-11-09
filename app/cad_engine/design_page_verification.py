"""M36 — original design page verification primitives.

The M35 engines consumed structured evidence already admitted into the M34 package.  M36
closes the verification gap: it reads the admitted original design page itself, extracts the
printed text observations and the vector linework, and binds leaders, dimension chains and
hole symbols to the feature they actually touch.

WHAT IS VERIFIED HERE
=====================
* source identity — original PDF SHA-256 and page count;
* page identity — drawing number, revision and page;
* text observations — OCR words with page coordinates, or targeted OCR of a rendered crop;
* vector evidence — stroked PDF linework transformed into page points;
* leader/arrow binding — the leader must start at the text block and its arrowhead must touch
  the claimed target; proximity alone is rejected;
* dimension chains — the number and order of witness ticks must match the printed segments;
  the values are the printed values, never a scaled measurement;
* hole patterns — each hole symbol must align uniquely with a printed chain tick.

The engine is pure except for the optional OCR helper.  It never invents a value: an
ambiguous or unbound observation is returned as UNRESOLVED.
"""
from __future__ import annotations

import dataclasses
import hashlib
import math
import re
import subprocess
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from app.cad_engine.field_evidence_status import (
    CONFLICTED,
    DERIVED,
    FACT,
    INFERENCE,
    NOT_ESTABLISHED,
    UNRESOLVED,
)

from app.cad_engine.geometry_evidence import GeometrySource

__all__ = [
    "PageVerificationRefused",
    "SourceIdentity",
    "PageIdentity",
    "TextObservation",
    "VectorSegment",
    "LeaderBinding",
    "HoleSymbol",
    "DimensionChainObservation",
    "DetailIdentity",
    "PageEvidence",
    "METHOD_TEXT_LAYER",
    "METHOD_OCR",
    "METHOD_VECTOR_GLYPH",
    "METHOD_PAGE_IMAGE",
    "ASSOCIATION_VERIFIED",
    "ASSOCIATION_UNRESOLVED",
    "ASSOCIATION_REJECTED",
    "sha256_file",
    "verify_source_identity",
    "parse_svg_matrix",
    "extract_svg_stroke_segments",
    "classify_segments",
    "segments_in_bbox",
    "normalise_text",
    "words_in_bbox",
    "overlaps",
    "distance_point_to_bbox",
    "distance_point_to_point",
    "distance_point_to_line_segment",
    "distance_point_to_polyline",
    "bind_leader",
    "derive_dimension_chain",
    "verify_chain_ticks",
    "bind_hole_centres",
    "ocr_png",
    "source_for_feature",
]

METHOD_TEXT_LAYER = "TEXT_LAYER"
METHOD_OCR = "OCR"
METHOD_VECTOR_GLYPH = "VECTOR_GLYPH"
METHOD_PAGE_IMAGE = "PAGE_IMAGE_OBSERVATION"

ASSOCIATION_VERIFIED = "VERIFIED"
ASSOCIATION_UNRESOLVED = "UNRESOLVED"
ASSOCIATION_REJECTED = "REJECTED"


class PageVerificationRefused(RuntimeError):
    """Raised when the original page does not support the claimed evidence."""

    def __init__(self, code: str, detail: str) -> None:
        self.code = code
        self.detail = detail
        super().__init__(f"{code}: {detail}")


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_source_identity(
    source: "SourceIdentity", path: str | Path, *,
    expected_sha256: str, expected_page_count: int,
) -> str:
    """Verify an admitted source and return its actual SHA-256."""
    source.verify(
        path, expected_sha256=expected_sha256,
        expected_page_count=expected_page_count)
    return sha256_file(path)


@dataclasses.dataclass(frozen=True)
class SourceIdentity:
    source_id: str
    file_name: str
    role: str
    sha256: str
    page_count: int
    path: str | None = None

    def verify(
        self, path: str | Path, *, expected_sha256: str,
        expected_page_count: int,
    ) -> None:
        actual = sha256_file(path)
        if actual != expected_sha256:
            raise PageVerificationRefused(
                "SOURCE_SHA_MISMATCH",
                f"{self.file_name} SHA-256 is {actual}; expected "
                f"{expected_sha256}. Refusing to substitute another source.")
        if self.sha256 != actual:
            raise PageVerificationRefused(
                "SOURCE_IDENTITY_MISMATCH",
                f"recorded source SHA-256 {self.sha256} does not match the file")
        if self.page_count != expected_page_count:
            raise PageVerificationRefused(
                "SOURCE_PAGE_COUNT_MISMATCH",
                f"recorded page count {self.page_count} != {expected_page_count}")

    def as_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class PageIdentity:
    page_number: int
    drawing_number: str
    revision: str
    page_width_pt: float
    page_height_pt: float
    title: str | None = None

    def verify(self, other: "PageIdentity") -> None:
        for field in ("page_number", "drawing_number", "revision"):
            if getattr(self, field) != getattr(other, field):
                raise PageVerificationRefused(
                    "PAGE_IDENTITY_MISMATCH",
                    f"{field} is {getattr(self, field)!r}; expected "
                    f"{getattr(other, field)!r}")
        if abs(self.page_width_pt - other.page_width_pt) > 0.5 or abs(
                self.page_height_pt - other.page_height_pt) > 0.5:
            raise PageVerificationRefused(
                "PAGE_SIZE_MISMATCH",
                "page dimensions do not match the recorded admitted page")

    def as_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class TextObservation:
    observation_id: str
    text: str
    bbox: tuple[float, float, float, float]
    method: str
    confidence: float | None
    page: PageIdentity
    source_sha256: str
    status: str = FACT
    correction: str | None = None
    limitation: str | None = None

    def __post_init__(self) -> None:
        if self.status not in (
                FACT, DERIVED, INFERENCE, UNRESOLVED, NOT_ESTABLISHED, CONFLICTED):
            raise PageVerificationRefused(
                "TEXT_STATUS_INVALID", f"unsupported status {self.status!r}")
        if not self.text:
            raise PageVerificationRefused(
                "TEXT_EMPTY", "a text observation needs its printed text")

    def as_dict(self) -> dict[str, Any]:
        return {
            "observation_id": self.observation_id,
            "text": self.text,
            "bbox": list(self.bbox),
            "method": self.method,
            "confidence": self.confidence,
            "page": self.page.as_dict(),
            "source_sha256": self.source_sha256,
            "status": self.status,
            "correction": self.correction,
            "limitation": self.limitation,
        }


@dataclasses.dataclass(frozen=True)
class VectorSegment:
    segment_id: str
    kind: str
    points: tuple[tuple[float, float], ...]
    sbox: tuple[float, float, float, float]
    stroke_width: float | None = None

    @property
    def start(self) -> tuple[float, float]:
        return self.points[0]

    @property
    def end(self) -> tuple[float, float]:
        return self.points[-1]

    @property
    def length(self) -> float:
        return sum(
            distance_point_to_point(a, b)
            for a, b in zip(self.points, self.points[1:]))

    def as_dict(self) -> dict[str, Any]:
        return {
            "segment_id": self.segment_id,
            "kind": self.kind,
            "points": [list(item) for item in self.points],
            "bbox": list(self.sbox),
            "stroke_width": self.stroke_width,
        }


@dataclasses.dataclass(frozen=True)
class LeaderBinding:
    leader_id: str
    text_observation_id: str
    text_bbox: tuple[float, float, float, float]
    leader_points: tuple[tuple[float, float], ...]
    arrow_tip: tuple[float, float]
    target_feature_id: str | None
    target_bbox: tuple[float, float, float, float] | None
    association_status: str
    text_to_leader_distance_pt: float
    arrow_to_target_distance_pt: float | None
    candidates: tuple[str, ...] = ()
    note: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "leader_id": self.leader_id,
            "text_observation_id": self.text_observation_id,
            "text_bbox": list(self.text_bbox),
            "leader_points": [list(item) for item in self.leader_points],
            "arrow_tip": list(self.arrow_tip),
            "target_feature_id": self.target_feature_id,
            "target_bbox": (
                list(self.target_bbox) if self.target_bbox else None),
            "association_status": self.association_status,
            "text_to_leader_distance_pt": self.text_to_leader_distance_pt,
            "arrow_to_target_distance_pt": self.arrow_to_target_distance_pt,
            "candidates": list(self.candidates),
            "note": self.note,
        }


@dataclasses.dataclass(frozen=True)
class HoleSymbol:
    symbol_id: str
    centre: tuple[float, float]
    bbox: tuple[float, float, float, float]
    segment_ids: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "symbol_id": self.symbol_id,
            "centre": list(self.centre),
            "bbox": list(self.bbox),
            "segment_ids": list(self.segment_ids),
        }


@dataclasses.dataclass(frozen=True)
class DimensionChainObservation:
    chain_id: str
    orientation: str
    labels: tuple[float, ...]
    ticks: tuple[float, ...]
    total: float
    calculation: str
    status: str
    observation_refs: tuple[str, ...] = ()
    vector_refs: tuple[str, ...] = ()
    limitation: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "chain_id": self.chain_id,
            "orientation": self.orientation,
            "labels": list(self.labels),
            "ticks": list(self.ticks),
            "total": self.total,
            "calculation": self.calculation,
            "status": self.status,
            "observation_refs": list(self.observation_refs),
            "vector_refs": list(self.vector_refs),
            "limitation": self.limitation,
        }


@dataclasses.dataclass(frozen=True)
class DetailIdentity:
    detail_reference: str
    drawing_number: str
    revision: str
    page_number: int
    scale: str | None
    bubble_bbox: tuple[float, float, float, float]
    text_observations: tuple[str, ...]
    vector_refs: tuple[str, ...]
    status: str = FACT

    def as_dict(self) -> dict[str, Any]:
        return {
            "detail_reference": self.detail_reference,
            "drawing_number": self.drawing_number,
            "revision": self.revision,
            "page_number": self.page_number,
            "scale": self.scale,
            "bubble_bbox": list(self.bubble_bbox),
            "text_observations": list(self.text_observations),
            "vector_refs": list(self.vector_refs),
            "status": self.status,
        }


@dataclasses.dataclass(frozen=True)
class PageEvidence:
    source: SourceIdentity
    page: PageIdentity
    text_observations: tuple[TextObservation, ...]
    segments: tuple[VectorSegment, ...]
    leaders: tuple[LeaderBinding, ...]
    chains: tuple[DimensionChainObservation, ...]
    hole_symbols: tuple[HoleSymbol, ...]
    details: tuple[DetailIdentity, ...]
    unresolved_candidates: tuple[dict[str, Any], ...] = ()
    notes: tuple[str, ...] = ()

    def text(self, observation_id: str) -> TextObservation | None:
        return next(
            (item for item in self.text_observations
             if item.observation_id == observation_id), None)

    def segment(self, segment_id: str) -> VectorSegment | None:
        return next(
            (item for item in self.segments
             if item.segment_id == segment_id), None)

    def as_dict(self) -> dict[str, Any]:
        return {
            "source": self.source.as_dict(),
            "page": self.page.as_dict(),
            "text_observations": [
                item.as_dict() for item in self.text_observations],
            "segments": [item.as_dict() for item in self.segments],
            "leaders": [item.as_dict() for item in self.leaders],
            "chains": [item.as_dict() for item in self.chains],
            "hole_symbols": [item.as_dict() for item in self.hole_symbols],
            "details": [item.as_dict() for item in self.details],
            "unresolved_candidates": list(self.unresolved_candidates),
            "notes": list(self.notes),
        }


# ======================================================================================
# Vector extraction
# ======================================================================================
_NUM = re.compile(r"-?\d+(?:\.\d+)?")


def parse_svg_matrix(value: str | None) -> tuple[float, float, float, float, float, float]:
    if not value:
        return (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    match = re.search(r"matrix\(([^)]*)\)", value)
    if not match:
        return (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    parts = [float(item.strip()) for item in match.group(1).split(",")]
    if len(parts) != 6:
        raise PageVerificationRefused(
            "SVG_MATRIX_INVALID", f"unsupported matrix {value!r}")
    return tuple(parts)  # type: ignore[return-value]


def _apply_matrix(
    matrix: tuple[float, float, float, float, float, float],
    x: float, y: float,
) -> tuple[float, float]:
    a, b, c, d, e, f = matrix
    return (a * x + c * y + e, b * x + d * y + f)


def extract_svg_stroke_segments(svg_path: str | Path) -> tuple[VectorSegment, ...]:
    """Extract stroked vector subpaths and classify them in page points."""
    text = Path(svg_path).read_text(encoding="utf-8")
    segments: list[VectorSegment] = []
    for path_index, match in enumerate(
            re.finditer(r"<path([^>]*)>", text), start=1):
        attrs = match.group(1)
        if "stroke=" not in attrs:
            continue
        data = re.search(r'd="([^"]*)"', attrs)
        if not data:
            continue
        matrix = parse_svg_matrix(
            (re.search(r'transform="([^"]*)"', attrs) or [None, None])[1]
            if re.search(r'transform="([^"]*)"', attrs) else None)
        stroke_width = re.search(r'stroke-width="([^"]*)"', attrs)
        width = float(stroke_width.group(1)) if stroke_width else None
        for sub_index, subpath in enumerate(
                re.split(r"(?=M )", data.group(1)), start=1):
            values = [float(item) for item in _NUM.findall(subpath)]
            if len(values) < 4:
                continue
            points = tuple(
                _apply_matrix(matrix, values[index], values[index + 1])
                for index in range(0, len(values) - 1, 2))
            xs = [point[0] for point in points]
            ys = [point[1] for point in points]
            bbox = (min(xs), min(ys), max(xs), max(ys))
            segment = VectorSegment(
                segment_id=f"P{path_index:04d}-S{sub_index:02d}",
                kind="UNCLASSIFIED",
                points=points,
                sbox=bbox,
                stroke_width=width)
            segments.append(segment)
    return classify_segments(segments)


def classify_segments(
    segments: Iterable[VectorSegment],
) -> tuple[VectorSegment, ...]:
    classified: list[VectorSegment] = []
    for segment in segments:
        x0, y0, x1, y1 = segment.sbox
        width, height = x1 - x0, y1 - y0
        count = len(segment.points)
        if 3.5 <= width <= 9.5 and 3.5 <= height <= 9.5 and count >= 8:
            kind = "HOLE_SYMBOL"
        elif count == 2 and (width >= 3.0 or height >= 3.0):
            kind = "LINE"
        elif max(width, height) >= 18.0 and count >= 3:
            kind = "OUTLINE_OR_LEADER"
        elif max(width, height) <= 12.0 and count >= 3:
            kind = "ARROW_OR_TICK"
        else:
            kind = "OTHER"
        classified.append(dataclasses.replace(segment, kind=kind))
    return tuple(classified)


def segments_in_bbox(
    segments: Iterable[VectorSegment],
    bbox: tuple[float, float, float, float],
) -> tuple[VectorSegment, ...]:
    x0, y0, x1, y1 = bbox
    return tuple(
        item for item in segments
        if item.sbox[2] >= x0 and item.sbox[0] <= x1
        and item.sbox[3] >= y0 and item.sbox[1] <= y1)


# ======================================================================================
# Text helpers
# ======================================================================================
def normalise_text(value: Any) -> str:
    cleaned = re.sub(r"[^A-Z0-9./+\- ]", "", str(value).upper())
    return re.sub(r"\s+", " ", cleaned).strip()


def overlaps(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
) -> bool:
    return not (a[2] < b[0] or a[0] > b[2] or a[3] < b[1] or a[1] > b[3])


def words_in_bbox(
    words: Iterable[Mapping[str, Any]],
    bbox: tuple[float, float, float, float],
) -> tuple[Mapping[str, Any], ...]:
    return tuple(
        word for word in words
        if overlaps(tuple(word.get("bbox_pt") or ()), bbox))


def distance_point_to_point(
    a: Sequence[float], b: Sequence[float],
) -> float:
    return math.hypot(float(a[0]) - float(b[0]), float(a[1]) - float(b[1]))


def distance_point_to_bbox(
    point: Sequence[float], bbox: Sequence[float],
) -> float:
    x, y = float(point[0]), float(point[1])
    x0, y0, x1, y1 = (float(item) for item in bbox[:4])
    dx = 0.0 if x0 <= x <= x1 else min(abs(x - x0), abs(x - x1))
    dy = 0.0 if y0 <= y <= y1 else min(abs(y - y0), abs(y - y1))
    return math.hypot(dx, dy)


def distance_point_to_line_segment(
    point: Sequence[float],
    start: Sequence[float],
    end: Sequence[float],
) -> float:
    px, py = float(point[0]), float(point[1])
    ax, ay = float(start[0]), float(start[1])
    bx, by = float(end[0]), float(end[1])
    dx, dy = bx - ax, by - ay
    if dx == 0 and dy == 0:
        return math.hypot(px - ax, py - ay)
    t = ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)
    t = max(0.0, min(1.0, t))
    cx, cy = ax + t * dx, ay + t * dy
    return math.hypot(px - cx, py - cy)


def distance_point_to_polyline(
    point: Sequence[float], segments: Iterable[VectorSegment],
) -> float:
    distances: list[float] = []
    for segment in segments:
        if len(segment.points) == 1:
            distances.append(distance_point_to_point(point, segment.points[0]))
        for start, end in zip(segment.points, segment.points[1:]):
            distances.append(distance_point_to_line_segment(point, start, end))
    return min(distances) if distances else math.inf


# ======================================================================================
# Binding
# ======================================================================================
def bind_leader(
    leader: VectorSegment,
    *,
    leader_id: str,
    text_observation: TextObservation,
    targets: Mapping[str, tuple[float, float, float, float]],
    text_tolerance_pt: float = 8.0,
    target_tolerance_pt: float = 1.0,
    arrow_bbox: tuple[float, float, float, float] | None = None,
    target_segments: Mapping[str, Sequence[VectorSegment]] | None = None,
) -> LeaderBinding:
    """Bind a leader to exactly one target by its start and arrow tip.

    The leader is ordered text-end → arrow-end.  A target is accepted only when the
    arrow tip reaches that target's linework (preferred) or bbox within tolerance
    and the leader starts at the text block.  Multiple touching targets are
    ambiguous and stay unresolved.  Bbox containment alone is not enough when two
    outlines overlap — the caller supplies the target linework.
    """
    text_distance = distance_point_to_bbox(leader.start, text_observation.bbox)
    if target_segments:
        distances = {
            feature_id: distance_point_to_polyline(
                leader.end, target_segments.get(feature_id, ()))
            for feature_id in targets}
    else:
        arrow_probe = arrow_bbox if arrow_bbox is not None else leader.end
        distances = {
            feature_id: distance_point_to_bbox(arrow_probe, bbox)
            for feature_id, bbox in targets.items()}
    candidates = [
        (feature_id, distance)
        for feature_id, distance in distances.items()
        if distance <= target_tolerance_pt]
    candidate_ids = tuple(sorted(feature_id for feature_id, _ in candidates))
    if text_distance > text_tolerance_pt:
        return LeaderBinding(
            leader_id=leader_id,
            text_observation_id=text_observation.observation_id,
            text_bbox=text_observation.bbox,
            leader_points=leader.points,
            arrow_tip=leader.end,
            target_feature_id=None,
            target_bbox=None,
            association_status=ASSOCIATION_UNRESOLVED,
            text_to_leader_distance_pt=round(text_distance, 3),
            arrow_to_target_distance_pt=None,
            candidates=candidate_ids,
            note=(
                "the leader does not start at the claimed text block; the "
                "association is not admitted"))
    if len(candidates) != 1:
        return LeaderBinding(
            leader_id=leader_id,
            text_observation_id=text_observation.observation_id,
            text_bbox=text_observation.bbox,
            leader_points=leader.points,
            arrow_tip=leader.end,
            target_feature_id=None,
            target_bbox=None,
            association_status=ASSOCIATION_UNRESOLVED,
            text_to_leader_distance_pt=round(text_distance, 3),
            arrow_to_target_distance_pt=(
                round(candidates[0][1], 3) if candidates else None),
            candidates=candidate_ids,
            note=(
                "the arrowhead touches no target or more than one target; "
                "proximity alone is not proof"))
    feature_id, distance = candidates[0]
    return LeaderBinding(
        leader_id=leader_id,
        text_observation_id=text_observation.observation_id,
        text_bbox=text_observation.bbox,
        leader_points=leader.points,
        arrow_tip=leader.end,
        target_feature_id=feature_id,
        target_bbox=targets[feature_id],
        association_status=ASSOCIATION_VERIFIED,
        text_to_leader_distance_pt=round(text_distance, 3),
        arrow_to_target_distance_pt=round(distance, 3),
        candidates=candidate_ids,
        note="leader start and arrowhead both bind to the recorded target")


def derive_dimension_chain(
    *,
    chain_id: str, orientation: str, labels: Sequence[float],
    ticks: Sequence[float],
    observation_refs: Sequence[str] = (),
    vector_refs: Sequence[str] = (),
    limitation: str | None = None,
) -> DimensionChainObservation:
    """Derive a chain total from printed segment labels, never from scaling.

    ``ticks`` are page coordinates of the witness ticks in reading order.  The
    chain is valid only when there are exactly ``len(labels) + 1`` ticks and they
    are strictly monotonic.  The total is the sum of the printed labels.
    """
    values = [float(item) for item in labels]
    if not values or any(value <= 0 for value in values):
        raise PageVerificationRefused(
            "CHAIN_LABELS_INVALID", "chain labels must all be positive")
    tick_values = [float(item) for item in ticks]
    if len(tick_values) != len(values) + 1:
        raise PageVerificationRefused(
            "CHAIN_TICK_COUNT_MISMATCH",
            f"{chain_id} has {len(tick_values)} ticks for {len(values)} segments")
    increasing = all(b > a for a, b in zip(tick_values, tick_values[1:]))
    decreasing = all(b < a for a, b in zip(tick_values, tick_values[1:]))
    if not (increasing or decreasing):
        raise PageVerificationRefused(
            "CHAIN_TICKS_NOT_MONOTONIC",
            f"{chain_id} witness ticks are not in reading order")
    total = round(sum(values), 6)
    rendered = " + ".join(
        str(int(item)) if float(item).is_integer() else f"{item:g}"
        for item in values)
    calculation = (
        f"{chain_id}: {rendered} = "
        f"{int(total) if total.is_integer() else f'{total:g}'} mm "
        "(printed dimension chain; not a scaled measurement)")
    return DimensionChainObservation(
        chain_id=chain_id,
        orientation=orientation,
        labels=tuple(values),
        ticks=tuple(tick_values),
        total=total,
        calculation=calculation,
        status=DERIVED,
        observation_refs=tuple(observation_refs),
        vector_refs=tuple(vector_refs),
        limitation=limitation)


def verify_chain_ticks(
    chain: DimensionChainObservation,
    *,
    chain_segments: Sequence[VectorSegment],
    tolerance_pt: float = 0.8,
) -> dict[str, Any]:
    """Verify that a dimension line and its witness ticks exist on the page."""
    if not chain_segments:
        raise PageVerificationRefused(
            "CHAIN_VECTOR_MISSING",
            f"{chain.chain_id} has no supporting vector evidence")
    recorded = set(round(item, 1) for item in chain.ticks)
    found = set()
    for segment in chain_segments:
        for point in (segment.start, segment.end):
            value = point[0] if chain.orientation == "HORIZONTAL" else point[1]
            if any(abs(value - tick) <= tolerance_pt for tick in chain.ticks):
                found.add(round(value, 1))
    missing = sorted(recorded - found)
    return {
        "chain_id": chain.chain_id,
        "recorded_tick_count": len(chain.ticks),
        "matched_tick_count": len(found),
        "missing_ticks": missing,
        "verified": not missing,
    }


def bind_hole_centres(
    *,
    x_ticks: Sequence[tuple[float, float]],
    y_ticks: Sequence[tuple[float, float]],
    hole_symbols: Sequence[HoleSymbol],
    tolerance_pt: float = 1.0,
) -> tuple[dict[str, Any], ...]:
    """Bind each hole symbol to the printed chain ticks it aligns with.

    ``x_ticks`` and ``y_ticks`` are ``(page_coordinate, printed_mm)`` pairs.  The
    returned centre values are the printed mm labels of the aligned ticks.  No
    pixel or point distance is converted to millimetres.
    """
    bindings: list[dict[str, Any]] = []
    for symbol in hole_symbols:
        x, y = symbol.centre
        x_candidates = [
            (abs(x - coordinate), mm) for coordinate, mm in x_ticks
            if abs(x - coordinate) <= tolerance_pt]
        y_candidates = [
            (abs(y - coordinate), mm) for coordinate, mm in y_ticks
            if abs(y - coordinate) <= tolerance_pt]
        if len(x_candidates) != 1 or len(y_candidates) != 1:
            bindings.append({
                "symbol_id": symbol.symbol_id,
                "centre_pt": list(symbol.centre),
                "centre_mm": None,
                "status": UNRESOLVED,
                "x_candidates": [item[1] for item in x_candidates],
                "y_candidates": [item[1] for item in y_candidates],
                "reason": (
                    "the hole symbol does not align uniquely with one printed "
                    "x tick and one printed y tick"),
            })
            continue
        bindings.append({
            "symbol_id": symbol.symbol_id,
            "centre_pt": list(symbol.centre),
            "centre_mm": [float(x_candidates[0][1]), float(y_candidates[0][1])],
            "status": DERIVED,
            "x_candidates": [float(x_candidates[0][1])],
            "y_candidates": [float(y_candidates[0][1])],
            "reason": None,
        })
    return tuple(bindings)


def ocr_png(path: str | Path, *, psm: int = 6) -> str:
    """OCR one rendered PNG.  The caller supplies the crop and its coordinates."""
    result = subprocess.run(
        ["tesseract", str(path), "stdout", "--psm", str(psm)],
        capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise PageVerificationRefused(
            "OCR_FAILED",
            f"tesseract failed on {Path(path).name}: {result.stderr.strip()}")
    return result.stdout.strip()


def source_for_feature(
    page: PageEvidence,
    feature: Any,
    *,
    annotation_reference: str | None = None,
    detail_reference: str | None = None,
) -> GeometrySource:
    """Build a page-coordinate GeometrySource for one verified feature."""
    bbox = None
    for reference in getattr(feature, "observation_refs", ()) or ():
        observation = page.text(str(reference))
        if observation is not None:
            bbox = observation.bbox
            break
    return GeometrySource(
        source_id=page.source.source_id,
        file_name=page.source.file_name,
        role=page.source.role,
        drawing_number=page.page.drawing_number,
        revision=page.page.revision,
        page_number=page.page.page_number,
        detail_reference=(
            detail_reference
            or (page.details[0].detail_reference if page.details else None)),
        annotation_reference=(
            annotation_reference or getattr(feature, "field", None)),
        bbox=bbox,
        document_sha256=page.source.sha256,
        interpretation=(
            getattr(feature, "calculation", None)
            or getattr(feature, "field", None)),
        scope_limitation=(
            "page-verified printed observation; no fabrication approval and no "
            "inferred missing parameter."))
