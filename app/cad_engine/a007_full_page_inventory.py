"""M1.14 — A007 full-page source-vector inventory (read-only).

This module inventories the ENTIRE ASSY.pdf page 7 (A007 revision 2): every painted
path, every path-construction command (including cubic Bézier ``c``, ``v`` and ``y``),
every text run the PDF text layer exposes, and every content-stream operator.

It is deliberately separate from the frozen A007 reproduction specification, the
existing 583-entity geometry register and the plate-interpretation layer. It never
modifies them, never overwrites them, never infers engineering geometry and never
generates a drawing.

WHAT IS PRESERVED
=================
  * source identity (SHA-256, page 7, /Rotate 90, content-stream SHA-256);
  * every path's operator range and every command's operator index;
  * content coordinates and rotated display coordinates;
  * CTM, line width, dash pattern/phase and available RGB stroke/fill colours;
  * cubic Bézier control points and endpoints, unapproximated;
  * text strings, origins, fonts, sizes and rotations;
  * a complete operator census and per-primitive coverage status.

WHAT IS CLASSIFIED
==================
Graphic roles only: object, hidden, centre, dimension/extension, leader, section
indicator, detail boundary, schedule/table, title block, border, text/annotation, and
unclassified/requires-human-review. A classification is not an engineering meaning.
Ambiguous roles are marked ``REQUIRES_HUMAN_REVIEW`` and retained in the inventory.

COVERAGE
========
Every painted path and every non-empty text run appears in the inventory with exactly
one coverage status. Clipping/no-paint paths and text-show operators with no decoded
text are explicitly excluded with a reason. The operator census must sum to the page's
content-operator count. There is no silent disappearance.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import math
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from pypdf import PdfReader
from pypdf.generic import ContentStream

from app.cad_engine import a007_source_geometry as geometry

__all__ = [
    "SCHEMA",
    "VIEW_BOXES",
    "PATH_COMMANDS",
    "COVERAGE_STATUSES",
    "CLASSIFICATIONS",
    "PathCommand",
    "PathPrimitive",
    "TextPrimitive",
    "FullPageInventory",
    "build_full_page_inventory",
    "inventory_coverage_report",
    "write_inventory_json",
    "write_coverage_report",
]

SCHEMA = "steelspec-a007-full-page-inventory-1"

SOURCE_SHA256 = geometry.SOURCE_PDF_SHA256
SOURCE_PAGE_NUMBER = geometry.SOURCE_PAGE_NUMBER
SOURCE_PAGE_ROTATION = geometry.SOURCE_PAGE_ROTATION

VIEW_BOXES: dict[str, tuple[float, float, float, float]] = {
    "MAIN_ELEVATION": (20.0, 110.0, 645.0, 555.0),
    "SECTION_A_A": (650.0, 290.0, 745.0, 400.0),
    "SECTION_B_B": (665.0, 125.0, 745.0, 235.0),
    "ENLARGED_DETAIL": (215.0, 385.0, 375.0, 545.0),
    "MATERIAL_SCHEDULE": (630.0, 35.0, 792.0, 125.0),
    "TITLE_BLOCK": (0.0, 540.0, 792.0, 612.0),
}
BORDER_BAND_PT = 24.0
DISTANCE_TO_TEXT_PT = 15.0

PATH_COMMANDS = ("M", "L", "C", "V", "Y", "RE", "H")
COVERAGE_STATUSES = (
    "CLASSIFIED_AND_REPRESENTED",
    "REQUIRES_HUMAN_REVIEW",
    "EXPLICITLY_EXCLUDED_WITH_REASON",
)
CLASSIFICATIONS = (
    "OBJECT_OR_DIMENSION_CANDIDATE",
    "HIDDEN_LINE_CANDIDATE",
    "CENTRE_LINE_CANDIDATE",
    "DIMENSION_OR_EXTENSION_CANDIDATE",
    "LEADER_CANDIDATE",
    "SECTION_INDICATOR_CANDIDATE",
    "DETAIL_BOUNDARY_CANDIDATE",
    "DETAIL_GEOMETRY_CANDIDATE",
    "SCHEDULE_TABLE_GEOMETRY",
    "TITLE_BLOCK_GEOMETRY",
    "SHEET_BORDER_GEOMETRY",
    "CLIPPING_PATH",
    "UNPAINTED_PATH",
    "FILLED_MARK_CANDIDATE",
    "SECTION_VIEW_GEOMETRY",
    "UNCLASSIFIED_REQUIRES_HUMAN_REVIEW",
    "SCHEDULE_TEXT",
    "TITLE_BLOCK_TEXT",
    "DIMENSION_TEXT",
    "SECTION_INDICATOR_TEXT",
    "ANNOTATION_TEXT",
    "TEXT_AND_ANNOTATION",
)

_OP_CATEGORIES = {
    "m": "PATH_CONSTRUCTION", "l": "PATH_CONSTRUCTION", "c": "PATH_CONSTRUCTION",
    "v": "PATH_CONSTRUCTION", "y": "PATH_CONSTRUCTION", "re": "PATH_CONSTRUCTION",
    "h": "PATH_CONSTRUCTION",
    "S": "PATH_PAINT", "s": "PATH_PAINT", "f": "PATH_PAINT", "F": "PATH_PAINT",
    "f*": "PATH_PAINT", "B": "PATH_PAINT", "B*": "PATH_PAINT", "b": "PATH_PAINT",
    "b*": "PATH_PAINT", "n": "PATH_PAINT",
    "q": "GRAPHICS_STATE", "Q": "GRAPHICS_STATE", "cm": "GRAPHICS_STATE",
    "w": "GRAPHICS_STATE", "d": "GRAPHICS_STATE", "J": "GRAPHICS_STATE",
    "j": "GRAPHICS_STATE", "M": "GRAPHICS_STATE", "gs": "GRAPHICS_STATE",
    "RG": "COLOUR", "rg": "COLOUR", "G": "COLOUR", "g": "COLOUR",
    "K": "COLOUR", "k": "COLOUR", "CS": "COLOUR", "cs": "COLOUR",
    "SC": "COLOUR", "sc": "COLOUR", "SCN": "COLOUR", "scn": "COLOUR",
    "BT": "TEXT_STATE", "ET": "TEXT_STATE", "Tf": "TEXT_STATE", "Td": "TEXT_STATE",
    "TD": "TEXT_STATE", "Tm": "TEXT_STATE", "T*": "TEXT_STATE",
    "TL": "TEXT_STATE", "Tc": "TEXT_STATE", "Tw": "TEXT_STATE",
    "Tz": "TEXT_STATE", "Ts": "TEXT_STATE", "Tr": "TEXT_STATE",
    "Tj": "TEXT_SHOW", "TJ": "TEXT_SHOW", "'": "TEXT_SHOW", '"': "TEXT_SHOW",
    "W": "CLIPPING", "W*": "CLIPPING",
    "BDC": "MARKED_CONTENT", "BMC": "MARKED_CONTENT", "EMC": "MARKED_CONTENT",
    "MP": "MARKED_CONTENT", "DP": "MARKED_CONTENT",
    "Do": "XOBJECT", "BI": "INLINE_IMAGE", "EI": "INLINE_IMAGE", "sh": "SHADING",
}
PATH_CONSTRUCTION_OPS = {"m", "l", "c", "v", "y", "re", "h"}
PATH_PAINT_OPS = {"S", "s", "f", "F", "f*", "B", "B*", "b", "b*", "n"}
TEXT_SHOW_OPS = {"Tj", "TJ", "'", '"'}

_DIMENSION_TEXT = {"88", "7645", "105", "100", "2772", "2777", "7821"}
_ANNOTATION_TEXT = {"MK", "FLANGES", "TO FLGS", "WELDING TYP BOTH SIDES"}
_SECTION_TEXT = {"A", "B"}


@dataclass(frozen=True)
class PathCommand:
    kind: str
    operator_index: int
    points: tuple[tuple[float, float], ...]
    raw_operands: tuple[float, ...] = ()

    def as_mapping(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "operator_index": self.operator_index,
            "points_content_pt": [[round(x, 6), round(y, 6)] for x, y in self.points],
            "raw_operands": list(self.raw_operands),
        }


@dataclass(frozen=True)
class PathPrimitive:
    path_id: str
    operator_start: int
    operator_end: int
    paint: str
    commands: tuple[PathCommand, ...]
    subpath_command_indices: tuple[tuple[int, ...], ...]
    subpath_count: int
    has_curve: bool
    is_closed: bool
    ctm: tuple[float, float, float, float, float, float]
    line_width: float
    dash: tuple[float, ...]
    dash_phase: float
    stroke_color: tuple[float, ...] | None
    fill_color: tuple[float, ...] | None
    content_bbox: tuple[float, float, float, float]
    display_bbox: tuple[float, float, float, float]
    control_bbox: tuple[float, float, float, float]
    bbox_method: str
    clipping_path: bool
    view: str
    classification: str
    line_role: str
    classification_basis: str
    confidence: str
    coverage_status: str
    requires_human_review: bool
    notes: tuple[str, ...] = ()

    def as_mapping(self) -> dict[str, Any]:
        return {
            "path_id": self.path_id,
            "operator_start": self.operator_start,
            "operator_end": self.operator_end,
            "paint_operator": self.paint,
            "commands": [command.as_mapping() for command in self.commands],
            "command_count": len(self.commands),
            "subpaths": [list(group) for group in self.subpath_command_indices],
            "subpath_count": self.subpath_count,
            "has_curve": self.has_curve,
            "is_closed": self.is_closed,
            "ctm": [round(value, 6) for value in self.ctm],
            "line_width_pt": round(self.line_width, 6),
            "dash": [round(value, 6) for value in self.dash],
            "dash_phase": round(self.dash_phase, 6),
            "stroke_color": ([round(value, 6) for value in self.stroke_color]
                             if self.stroke_color else None),
            "fill_color": ([round(value, 6) for value in self.fill_color]
                           if self.fill_color else None),
            "content_bbox_pt": [round(value, 6) for value in self.content_bbox],
            "display_bbox_pt": [round(value, 6) for value in self.display_bbox],
            "control_bbox_pt": [round(value, 6) for value in self.control_bbox],
            "bbox_method": self.bbox_method,
            "clipping_path": self.clipping_path,
            "view": self.view,
            "classification": self.classification,
            "line_role": self.line_role,
            "classification_basis": self.classification_basis,
            "confidence": self.confidence,
            "coverage_status": self.coverage_status,
            "requires_human_review": self.requires_human_review,
            "notes": list(self.notes),
        }


@dataclass(frozen=True)
class TextPrimitive:
    text_id: str
    text_run_index: int
    show_operator_index: int | None
    text: str
    raw_text: str
    font: str
    size: float
    rotation: float
    content_origin: tuple[float, float]
    display_origin: tuple[float, float]
    content_bbox: tuple[float, float, float, float]
    display_bbox: tuple[float, float, float, float]
    view: str
    classification: str
    coverage_status: str
    notes: tuple[str, ...] = ()

    def as_mapping(self) -> dict[str, Any]:
        return {
            "text_id": self.text_id,
            "text_run_index": self.text_run_index,
            "show_operator_index": self.show_operator_index,
            "text": self.text,
            "raw_text": self.raw_text,
            "font": self.font,
            "font_size_pt": round(self.size, 6),
            "rotation_deg": round(self.rotation, 6),
            "content_origin_pt": [round(value, 6) for value in self.content_origin],
            "display_origin_pt": [round(value, 6) for value in self.display_origin],
            "content_bbox_pt": [round(value, 6) for value in self.content_bbox],
            "display_bbox_pt": [round(value, 6) for value in self.display_bbox],
            "bbox_method": "APPROXIMATE_MONOSPACED_REVIEW_BOX",
            "view": self.view,
            "classification": self.classification,
            "coverage_status": self.coverage_status,
            "notes": list(self.notes),
        }


@dataclass(frozen=True)
class FullPageInventory:
    source: Mapping[str, Any]
    page_boxes: Mapping[str, Any]
    operator_census: Mapping[str, Any]
    paths: tuple[PathPrimitive, ...]
    text_runs: tuple[TextPrimitive, ...]
    undecoded_show_operator_indices: tuple[int, ...]
    views: Mapping[str, Any]
    coverage: Mapping[str, Any]
    register_comparison: Mapping[str, Any]
    unresolved: tuple[Mapping[str, Any], ...]
    classification_issues: tuple[Mapping[str, Any], ...]
    fingerprint: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": SCHEMA,
            "source": dict(self.source),
            "page_boxes": dict(self.page_boxes),
            "operator_census": dict(self.operator_census),
            "paths": [path.as_mapping() for path in self.paths],
            "text_runs": [text.as_mapping() for text in self.text_runs],
            "undecoded_show_operator_indices": list(
                self.undecoded_show_operator_indices),
            "views": dict(self.views),
            "coverage": dict(self.coverage),
            "register_comparison": dict(self.register_comparison),
            "unresolved": [dict(item) for item in self.unresolved],
            "classification_issues": [dict(item) for item in self.classification_issues],
            "fingerprint": self.fingerprint,
            "read_only": True,
            "no_drawing_generated": True,
            "no_geometry_inferred": True,
        }

    def canonical_json(self) -> str:
        return json.dumps(self.as_mapping(), sort_keys=True,
                          separators=(",", ":"), ensure_ascii=False)


def _round_box(box: Sequence[float]) -> tuple[float, float, float, float]:
    return tuple(round(float(value), 6) for value in box)  # type: ignore[return-value]


def _display_box(box: Sequence[float]) -> tuple[float, float, float, float]:
    x0, y0, x1, y1 = box
    return (y0, x0, y1, x1)


def _compose(first: Sequence[float], second: Sequence[float]
             ) -> tuple[float, float, float, float, float, float]:
    a1, b1, c1, d1, e1, f1 = first
    a2, b2, c2, d2, e2, f2 = second
    return (
        a1 * a2 + b1 * c2, a1 * b2 + b1 * d2,
        c1 * a2 + d1 * c2, c1 * b2 + d1 * d2,
        e1 * a2 + f1 * c2 + e2, e1 * b2 + f1 * d2 + f2,
    )


def _apply(matrix: Sequence[float], x: float, y: float) -> tuple[float, float]:
    a, b, c, d, e, f = matrix
    return a * x + c * y + e, b * x + d * y + f


def _bbox_of_points(points: Iterable[tuple[float, float]]
                    ) -> tuple[float, float, float, float]:
    values = list(points)
    xs = [value[0] for value in values]
    ys = [value[1] for value in values]
    return min(xs), min(ys), max(xs), max(ys)


def _cubic_extrema(p0: float, p1: float, p2: float, p3: float) -> list[float]:
    """Interior extrema parameters of one cubic coordinate, in (0, 1)."""
    a = -p0 + 3 * p1 - 3 * p2 + p3
    b = 2 * (p0 - 2 * p1 + p2)
    c = p1 - p0
    roots: list[float] = []
    if abs(a) < 1e-12:
        if abs(b) > 1e-12:
            roots.append(-c / b)
    else:
        disc = b * b - 4 * a * c
        if disc >= 0:
            root = math.sqrt(disc)
            roots.extend(((-b - root) / (2 * a), (-b + root) / (2 * a)))
    return [t for t in roots if 1e-9 < t < 1.0 - 1e-9]


def _cubic_point(p0: tuple[float, float], p1: tuple[float, float],
                 p2: tuple[float, float], p3: tuple[float, float],
                 t: float) -> tuple[float, float]:
    u = 1.0 - t
    return (
        u * u * u * p0[0] + 3 * u * u * t * p1[0]
        + 3 * u * t * t * p2[0] + t * t * t * p3[0],
        u * u * u * p0[1] + 3 * u * u * t * p1[1]
        + 3 * u * t * t * p2[1] + t * t * t * p3[1],
    )


def _exact_bbox(paths: Sequence[PathCommand]
                ) -> tuple[tuple[float, float, float, float], str]:
    points: list[tuple[float, float]] = []
    has_curve = False
    for command in paths:
        if command.kind in ("C", "V", "Y"):
            has_curve = True
            p0, p1, p2, p3 = command.points
            samples = [p0, p3]
            for t in (_cubic_extrema(p0[0], p1[0], p2[0], p3[0])
                      + _cubic_extrema(p0[1], p1[1], p2[1], p3[1])):
                samples.append(_cubic_point(p0, p1, p2, p3, t))
            points.extend(samples)
        else:
            points.extend(command.points)
    if not points:
        points = [(0.0, 0.0)]
    return _bbox_of_points(points), (
        "EXACT_CUBIC_EXTREMA" if has_curve else "EXACT_COMMAND_POINTS")


def _control_bbox(paths: Sequence[PathCommand]) -> tuple[float, float, float, float]:
    points = [point for command in paths for point in command.points]
    return _bbox_of_points(points or [(0.0, 0.0)])


def _distance_to_box(box: Sequence[float], point: tuple[float, float]) -> float:
    dx = max(box[0] - point[0], 0.0, point[0] - box[2])
    dy = max(box[1] - point[1], 0.0, point[1] - box[3])
    return math.hypot(dx, dy)


def _box_distance(first: Sequence[float], second: Sequence[float]) -> float:
    dx = max(first[0] - second[2], 0.0, second[0] - first[2])
    dy = max(first[1] - second[3], 0.0, second[1] - first[3])
    return math.hypot(dx, dy)


def _overlap_area(first: Sequence[float], second: Sequence[float]) -> float:
    width = min(first[2], second[2]) - max(first[0], second[0])
    height = min(first[3], second[3]) - max(first[1], second[1])
    return max(0.0, width) * max(0.0, height)


def _view_for_box(box: Sequence[float]) -> str:
    """Graphic view assignment only; degenerate lines are placed by their centre."""
    page = (0.0, 0.0, 792.0, 612.0)
    # A long line in the outer border band is sheet furniture, not drawing content.
    if ((min(box[0], box[1]) <= 14.0
         or max(box[2], box[3]) >= max(page[2], page[3]) - 14.0)
            and max(box[2] - box[0], box[3] - box[1]) > 150.0):
        return "SHEET_BORDER"
    centre = ((box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0)
    # Priority order: sheet furniture first, then the drawing views. The centre test
    # handles zero-width/zero-height line primitives, which have no overlap area.
    for name in ("MATERIAL_SCHEDULE", "TITLE_BLOCK", "SECTION_A_A", "SECTION_B_B",
                 "ENLARGED_DETAIL", "MAIN_ELEVATION"):
        view_box = VIEW_BOXES[name]
        if (view_box[0] - 0.5 <= centre[0] <= view_box[2] + 0.5
                and view_box[1] - 0.5 <= centre[1] <= view_box[3] + 0.5):
            return name
    scores = []
    for name, view_box in VIEW_BOXES.items():
        horizontal = box[0] <= view_box[2] and box[2] >= view_box[0]
        vertical = box[1] <= view_box[3] and box[3] >= view_box[1]
        if not (horizontal and vertical):
            scores.append((name, 0.0))
            continue
        width = max(0.0, min(box[2], view_box[2]) - max(box[0], view_box[0]))
        height = max(0.0, min(box[3], view_box[3]) - max(box[1], view_box[1]))
        scores.append((name, width + height))
    name, score = max(scores, key=lambda item: item[1])
    if score > 0:
        return name
    return "UNASSIGNED"


def _line_role(dash: Sequence[float], filled: bool, has_curve: bool,
               is_closed: bool) -> str:
    if filled:
        return "FILLED"
    if not dash:
        return "SOLID"
    values = [abs(float(value)) for value in dash]
    if values and max(values) >= 24.0:
        return "DASHED_CENTRE_CANDIDATE"
    if values and max(values) <= 20.0:
        return "DASHED_HIDDEN_CANDIDATE"
    return "DASHED_OTHER_CANDIDATE"


def _safe_float(value: Any) -> float:
    return float(value)


def _extract_paths_and_text(
        page: Any, reader: PdfReader
) -> tuple[list[PathPrimitive], list[TextPrimitive], list[int], Counter,
           list[int], Counter]:
    content = ContentStream(page.get_contents(), reader)
    operations = content.operations
    ctm = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    stack: list[tuple[tuple[float, float, float, float, float, float], float,
                      tuple[float, ...], float,
                      tuple[float, ...] | None, tuple[float, ...] | None,
                      bool]] = []
    line_width = 1.0
    dash: tuple[float, ...] = ()
    dash_phase = 0.0
    stroke_color: tuple[float, ...] | None = None
    fill_color: tuple[float, ...] | None = None
    clip_pending = False

    commands: list[PathCommand] = []
    subpath_starts: list[int] = []
    current: tuple[float, float] | None = None
    subpath_start: tuple[float, float] | None = None
    start_index: int | None = None
    is_closed = False
    paths: list[PathPrimitive] = []
    temporary: list[dict[str, Any]] = []
    show_indices: list[int] = []
    operator_counts: Counter = Counter()
    unknown_ops: list[int] = []

    def finish(paint: str, end_index: int) -> None:
        nonlocal commands, subpath_starts, current, subpath_start
        nonlocal start_index, is_closed, clip_pending
        if commands:
            exact, method = _exact_bbox(commands)
            control = _control_bbox(commands)
            command_count = len(commands)
            temporary.append({
                "operator_start": start_index if start_index is not None else end_index,
                "operator_end": end_index,
                "paint": paint,
                "commands": tuple(commands),
                "subpath_command_indices": tuple(
                    tuple(range(start, subpath_starts[index + 1]
                                if index + 1 < len(subpath_starts) else len(commands)))
                    for index, start in enumerate(subpath_starts)),
                "subpath_count": len(subpath_starts),
                "has_curve": any(command.kind in ("C", "V", "Y")
                                 for command in commands),
                "is_closed": is_closed or paint in (
                    "f", "F", "f*", "B", "B*", "b", "b*"),
                "ctm": ctm,
                "line_width": line_width,
                "dash": dash,
                "dash_phase": dash_phase,
                "stroke_color": stroke_color,
                "fill_color": fill_color,
                "content_bbox": exact,
                "display_bbox": _display_box(exact),
                "control_bbox": control,
                "bbox_method": method,
                "clipping_path": bool(clip_pending),
                "command_count": command_count,
            })
        commands = []
        subpath_starts = []
        current = None
        subpath_start = None
        start_index = None
        is_closed = False
        clip_pending = False

    for index, (operands, operator) in enumerate(operations):
        op = operator.decode("latin-1") if isinstance(operator, bytes) else operator
        operator_counts[op] += 1
        if op in TEXT_SHOW_OPS:
            show_indices.append(index)
        if op not in _OP_CATEGORIES:
            unknown_ops.append(index)
        if op == "q":
            stack.append((ctm, line_width, dash, dash_phase, stroke_color,
                          fill_color, clip_pending))
        elif op == "Q":
            if stack:
                ctm, line_width, dash, dash_phase, stroke_color, fill_color, \
                    clip_pending = stack.pop()
        elif op == "cm" and len(operands) >= 6:
            ctm = _compose(ctm, tuple(_safe_float(value) for value in operands[:6]))
        elif op == "w" and operands:
            line_width = _safe_float(operands[0])
        elif op == "d" and len(operands) >= 2 and isinstance(operands[0], (list, tuple)):
            dash = tuple(_safe_float(value) for value in operands[0])
            dash_phase = _safe_float(operands[1])
        elif op == "RG" and len(operands) >= 3:
            stroke_color = tuple(_safe_float(value) for value in operands[:3])
        elif op == "rg" and len(operands) >= 3:
            fill_color = tuple(_safe_float(value) for value in operands[:3])
        elif op in ("G", "g") and operands:
            color = (_safe_float(operands[0]),) * 3
            if op == "G":
                stroke_color = color
            else:
                fill_color = color
        elif op == "m" and len(operands) >= 2:
            if start_index is None:
                start_index = index
            point = _apply(ctm, _safe_float(operands[0]), _safe_float(operands[1]))
            current = point
            subpath_start = point
            subpath_starts.append(len(commands))
            commands.append(PathCommand("M", index, (point,),
                                        tuple(_safe_float(v) for v in operands[:2])))
        elif op == "l" and len(operands) >= 2:
            if start_index is None:
                start_index = index
            point = _apply(ctm, _safe_float(operands[0]), _safe_float(operands[1]))
            if not commands:
                subpath_start = point
                subpath_starts.append(0)
            current = point
            commands.append(PathCommand("L", index, (point,),
                                        tuple(_safe_float(v) for v in operands[:2])))
        elif op in ("c", "v", "y"):
            if start_index is None:
                start_index = index
            values = tuple(_safe_float(value) for value in operands)
            start = current or (0.0, 0.0)
            if op == "c" and len(values) >= 6:
                p1 = _apply(ctm, values[0], values[1])
                p2 = _apply(ctm, values[2], values[3])
                p3 = _apply(ctm, values[4], values[5])
                kind = "C"
                points = (start, p1, p2, p3)
            elif op == "v" and len(values) >= 4:
                p1 = start
                p2 = _apply(ctm, values[0], values[1])
                p3 = _apply(ctm, values[2], values[3])
                kind = "V"
                points = (start, p1, p2, p3)
            elif op == "y" and len(values) >= 4:
                p1 = _apply(ctm, values[0], values[1])
                p3 = _apply(ctm, values[2], values[3])
                p2 = p3
                kind = "Y"
                points = (start, p1, p2, p3)
            else:
                continue
            if not commands:
                subpath_start = start
                subpath_starts.append(0)
            current = p3
            commands.append(PathCommand(kind, index, points, values))
        elif op == "re" and len(operands) >= 4:
            if start_index is None:
                start_index = index
            x, y, width, height = (_safe_float(value) for value in operands[:4])
            corners = (
                _apply(ctm, x, y),
                _apply(ctm, x + width, y),
                _apply(ctm, x + width, y + height),
                _apply(ctm, x, y + height),
            )
            current = corners[0]
            subpath_start = corners[0]
            subpath_starts.append(len(commands))
            is_closed = True
            commands.append(PathCommand("RE", index, corners,
                                        (x, y, width, height)))
        elif op == "h":
            is_closed = True
            current = subpath_start
            commands.append(PathCommand("H", index, ()))
        elif op in ("W", "W*"):
            clip_pending = True
        elif op in PATH_PAINT_OPS:
            finish(op, index)
        elif op == "Do":
            temporary.append({
                "non_path_xobject": True,
                "operator_index": index,
                "operator": op,
                "operands": [repr(value) for value in operands],
            })
    if commands:
        # A path with no paint operator is preserved as an unpainted path.
        finish("NONE", len(operations) - 1)

    # Classify after text boxes are known.
    text_runs_raw = geometry._text_runs(page)
    # Align visitor text runs with text-show operators in stream order. Empty shows
    # consume an index; any remaining indices are explicitly undecoded.
    text_runs: list[TextPrimitive] = []
    for run_index, run in enumerate(text_runs_raw):
        show_index = show_indices[run_index] if run_index < len(show_indices) else None
        text_runs.append(TextPrimitive(
            text_id="TEMP",
            text_run_index=run.text_run_index,
            show_operator_index=show_index,
            text=run.text,
            raw_text=run.raw_text,
            font=run.font,
            size=run.size,
            rotation=run.rotation,
            content_origin=run.content_origin,
            display_origin=run.display_origin,
            content_bbox=run.content_bbox,
            display_bbox=run.display_bbox,
            view=_view_for_box(run.display_bbox),
            classification="TEXT_AND_ANNOTATION",
            coverage_status="CLASSIFIED_AND_REPRESENTED",
        ))
    undecoded = show_indices[len(text_runs_raw):]

    dimension_boxes = [text.display_bbox for text in text_runs
                       if text.text in _DIMENSION_TEXT]
    annotation_boxes = [text.display_bbox for text in text_runs
                        if text.text in _ANNOTATION_TEXT]
    section_boxes = [text.display_bbox for text in text_runs
                     if text.text in _SECTION_TEXT]

    path_primitives: list[PathPrimitive] = []
    for record in temporary:
        if record.get("non_path_xobject"):
            continue
        view = _view_for_box(record["display_bbox"])
        filled = record["paint"] in ("f", "F", "f*", "B", "B*", "b", "b*")
        line_role = _line_role(record["dash"], filled, record["has_curve"],
                               record["is_closed"])
        bbox = record["display_bbox"]
        width = bbox[2] - bbox[0]
        height = bbox[3] - bbox[1]
        max_dim = max(width, height)
        near_dim = any(_distance_to_box(box, (
            (bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0))
            <= DISTANCE_TO_TEXT_PT for box in dimension_boxes)
        near_annotation = any(_distance_to_box(box, (
            (bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0))
            <= DISTANCE_TO_TEXT_PT for box in annotation_boxes)
        near_section = any(_distance_to_box(box, (
            (bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0))
            <= DISTANCE_TO_TEXT_PT for box in section_boxes)
        if record["clipping_path"]:
            classification = "CLIPPING_PATH"
            confidence = "HIGH"
            status = "EXPLICITLY_EXCLUDED_WITH_REASON"
            review = False
            basis = "W/W* clipping path; not drawing geometry"
        elif record["paint"] == "NONE":
            classification = "UNPAINTED_PATH"
            confidence = "HIGH"
            status = "EXPLICITLY_EXCLUDED_WITH_REASON"
            review = False
            basis = "path construction with no paint operator"
        elif view == "SHEET_BORDER":
            classification = "SHEET_BORDER_GEOMETRY"
            confidence = "HIGH"
            status = "CLASSIFIED_AND_REPRESENTED"
            review = False
            basis = "path at the sheet border band"
        elif view == "MATERIAL_SCHEDULE":
            classification = "SCHEDULE_TABLE_GEOMETRY"
            confidence = "HIGH"
            status = "CLASSIFIED_AND_REPRESENTED"
            review = False
            basis = "path inside the declared material-schedule box"
        elif view == "TITLE_BLOCK":
            classification = "TITLE_BLOCK_GEOMETRY"
            confidence = "HIGH"
            status = "CLASSIFIED_AND_REPRESENTED"
            review = False
            basis = "path inside the declared title-block box"
        elif view in ("SECTION_A_A", "SECTION_B_B"):
            classification = "SECTION_VIEW_GEOMETRY"
            confidence = "MODERATE"
            status = "CLASSIFIED_AND_REPRESENTED"
            review = False
            basis = f"path inside {view}; graphic line role {line_role}"
        elif view == "ENLARGED_DETAIL" and record["has_curve"] \
                and record["is_closed"] and max_dim >= 80.0:
            classification = "DETAIL_BOUNDARY_CANDIDATE"
            confidence = "MODERATE"
            status = "CLASSIFIED_AND_REPRESENTED"
            review = False
            basis = "large closed curved path in the enlarged-detail box; graphic boundary only"
        elif filled and max_dim <= 20.0:
            classification = "FILLED_MARK_CANDIDATE"
            confidence = "MODERATE"
            status = "CLASSIFIED_AND_REPRESENTED"
            review = False
            basis = "small filled path; graphic mark only; meaning not assigned"
        elif line_role == "DASHED_HIDDEN_CANDIDATE":
            classification = "HIDDEN_LINE_CANDIDATE"
            confidence = "MODERATE"
            status = "CLASSIFIED_AND_REPRESENTED"
            review = False
            basis = "short-dash path; graphic dash-style classification only"
        elif line_role == "DASHED_CENTRE_CANDIDATE":
            classification = "CENTRE_LINE_CANDIDATE"
            confidence = "MODERATE"
            status = "CLASSIFIED_AND_REPRESENTED"
            review = False
            basis = "long-dash path; graphic dash-style classification only"
        elif near_dim:
            classification = "DIMENSION_OR_EXTENSION_CANDIDATE"
            confidence = "LOW"
            status = "REQUIRES_HUMAN_REVIEW"
            review = True
            basis = "path within 15 pt of a printed dimension text value"
        elif near_annotation:
            classification = "LEADER_CANDIDATE"
            confidence = "LOW"
            status = "REQUIRES_HUMAN_REVIEW"
            review = True
            basis = "path within 15 pt of an annotation label"
        elif near_section:
            classification = "SECTION_INDICATOR_CANDIDATE"
            confidence = "LOW"
            status = "REQUIRES_HUMAN_REVIEW"
            review = True
            basis = "path within 15 pt of a section label"
        elif view == "ENLARGED_DETAIL":
            classification = "DETAIL_GEOMETRY_CANDIDATE"
            confidence = "MODERATE"
            status = "CLASSIFIED_AND_REPRESENTED"
            review = False
            basis = "path in the enlarged-detail box; graphic detail geometry only"
        elif view == "MAIN_ELEVATION":
            classification = "OBJECT_OR_DIMENSION_CANDIDATE"
            confidence = "LOW"
            status = "REQUIRES_HUMAN_REVIEW"
            review = True
            basis = "solid/unclassified path in the main elevation; object vs dimension/leader not established"
        else:
            classification = "UNCLASSIFIED_REQUIRES_HUMAN_REVIEW"
            confidence = "LOW"
            status = "REQUIRES_HUMAN_REVIEW"
            review = True
            basis = "path outside declared views and not otherwise classified"
        path_primitives.append(PathPrimitive(
            path_id="TEMP",
            operator_start=record["operator_start"],
            operator_end=record["operator_end"],
            paint=record["paint"],
            commands=record["commands"],
            subpath_command_indices=record["subpath_command_indices"],
            subpath_count=record["subpath_count"],
            has_curve=record["has_curve"],
            is_closed=record["is_closed"],
            ctm=record["ctm"],
            line_width=record["line_width"],
            dash=record["dash"],
            dash_phase=record["dash_phase"],
            stroke_color=record["stroke_color"],
            fill_color=record["fill_color"],
            content_bbox=record["content_bbox"],
            display_bbox=record["display_bbox"],
            control_bbox=record["control_bbox"],
            bbox_method=record["bbox_method"],
            clipping_path=record["clipping_path"],
            view=view,
            classification=classification,
            line_role=line_role,
            classification_basis=basis,
            confidence=confidence,
            coverage_status=status,
            requires_human_review=review,
            notes=(f"{record['command_count']} commands",),
        ))
    path_primitives.sort(key=lambda path: (
        path.operator_start, path.operator_end, path.content_bbox))
    for index, path in enumerate(path_primitives, start=1):
        path_primitives[index - 1] = dataclasses.replace(
            path, path_id=f"A007-P7-FULLPATH-{index:06d}")
    text_primitives: list[TextPrimitive] = []
    for index, text in enumerate(text_runs, start=1):
        dimension = text.text in _DIMENSION_TEXT
        annotation = text.text in _ANNOTATION_TEXT
        section = text.text in _SECTION_TEXT
        if text.text == "A1":
            classification = "TITLE_BLOCK_TEXT"
        elif text.view == "MATERIAL_SCHEDULE":
            classification = "SCHEDULE_TEXT"
        elif text.view == "TITLE_BLOCK":
            classification = "TITLE_BLOCK_TEXT"
        elif dimension:
            classification = "DIMENSION_TEXT"
        elif section:
            classification = "SECTION_INDICATOR_TEXT"
        elif annotation:
            classification = "ANNOTATION_TEXT"
        else:
            classification = "TEXT_AND_ANNOTATION"
        status = ("REQUIRES_HUMAN_REVIEW" if text.view == "UNASSIGNED"
                  else "CLASSIFIED_AND_REPRESENTED")
        text_primitives.append(dataclasses.replace(
            text, text_id=f"A007-P7-FULLTEXT-{index:04d}",
            classification=classification, coverage_status=status))
    return (path_primitives, text_primitives, undecoded, operator_counts,
            unknown_ops, Counter(show_indices))


def _page_boxes(page: Any) -> dict[str, Any]:
    names = ("/MediaBox", "/CropBox", "/TrimBox", "/BleedBox", "/ArtBox")
    boxes: dict[str, Any] = {}
    for name in names:
        value = page.get(name)
        boxes[name] = ([round(float(item), 6) for item in value]
                       if value is not None else None)
    media = boxes["/MediaBox"] or [0.0, 0.0, 612.0, 792.0]
    crop = boxes["/CropBox"] or media
    rotation = int(page.get("/Rotate", 0) or 0) % 360
    user_unit = page.get("/UserUnit", 1)
    display_width, display_height = crop[2] - crop[0], crop[3] - crop[1]
    if rotation in (90, 270):
        display_width, display_height = display_height, display_width
    return {
        "media_box_pt": boxes["/MediaBox"],
        "crop_box_pt": boxes["/CropBox"],
        "trim_box_pt": boxes["/TrimBox"],
        "bleed_box_pt": boxes["/BleedBox"],
        "art_box_pt": boxes["/ArtBox"],
        "effective_crop_box_pt": [round(float(value), 6) for value in crop],
        "rotation_deg": rotation,
        "user_unit": user_unit,
        "display_width_pt": round(float(display_width), 6),
        "display_height_pt": round(float(display_height), 6),
        "coordinate_transform": {
            "content_to_display": "display_x = content_y; display_y = content_x",
            "note": "page /Rotate 90; display coordinates are points from the top-left of the rotated page",
        },
    }


def _validate_curves(paths: Sequence[PathPrimitive]) -> dict[str, Any]:
    """Validate that every stored cubic contains its sampled curve points exactly."""
    sampled = 0
    failures: list[dict[str, Any]] = []
    curve_paths = 0
    for path in paths:
        if not path.has_curve:
            continue
        curve_paths += 1
        for command in path.commands:
            if command.kind not in ("C", "V", "Y"):
                continue
            if len(command.points) != 4:
                failures.append({"path_id": path.path_id,
                                 "operator_index": command.operator_index,
                                 "reason": "curve command does not carry 4 points"})
                continue
            p0, p1, p2, p3 = command.points
            for index in range(21):
                point = _cubic_point(p0, p1, p2, p3, index / 20.0)
                sampled += 1
                box = path.content_bbox
                if not (box[0] - 1e-6 <= point[0] <= box[2] + 1e-6
                        and box[1] - 1e-6 <= point[1] <= box[3] + 1e-6):
                    failures.append({
                        "path_id": path.path_id,
                        "operator_index": command.operator_index,
                        "sample_index": index,
                        "point_content_pt": [round(point[0], 6), round(point[1], 6)],
                        "bbox": [round(value, 6) for value in box],
                        "reason": "sampled curve point outside exact bbox",
                    })
                    break
    return {
        "curve_paths": curve_paths,
        "sampled_curve_points": sampled,
        "failures": failures,
        "pass": not failures,
        "method": "21 samples per cubic, checked against the exact cubic-extrema bbox",
    }


def _register_comparison(source: Path, paths: Sequence[PathPrimitive],
                        text_count: int) -> dict[str, Any]:
    register = geometry.extract_left_joint_geometry(source)
    by_id = {entity.entity_id: entity for entity in register.entities}
    path_entities = [entity for entity in register.entities
                     if entity.source_locator.get("operator_start") is not None]
    text_entities = [entity for entity in register.entities
                     if entity.source_locator.get("text_run_index") is not None]
    covered_ops: set[int] = set()
    for path in paths:
        covered_ops.update(range(path.operator_start, path.operator_end + 1))
    matched_paths = 0
    unmatched_paths: list[str] = []
    for entity in path_entities:
        locator = entity.source_locator
        ranges = locator.get("operator_ranges") or []
        if not ranges:
            start = locator.get("operator_start")
            end = locator.get("operator_end")
            ranges = [[start, end]] if start is not None and end is not None else []
        indices = {index for start, end in ranges
                   for index in range(int(start), int(end) + 1)}
        if indices and indices <= covered_ops:
            matched_paths += 1
        else:
            unmatched_paths.append(entity.entity_id)
    matched_texts = sum(
        1 for entity in text_entities
        if int(entity.source_locator.get("text_run_index", -1)) < text_count)
    return {
        "register_entity_count": len(register.entities),
        "register_path_entity_count": len(path_entities),
        "register_text_entity_count": len(text_entities),
        "register_path_entities_matched": matched_paths,
        "register_path_entities_unmatched": unmatched_paths,
        "register_text_entities_matched": matched_texts,
        "register_fingerprint": register.fingerprint,
        "register_represented_paths": register.path_inventory.get("represented_paths"),
        "register_selected_paths": register.path_inventory.get("selected_paths"),
        "comparison_note": (
            "Read-only comparison only. The existing 583-entity register is not "
            "modified, overwritten, merged or reclassified."),
        "register_entity_ids_preserved": len(by_id) == 583,
    }


def build_full_page_inventory(source: str | Path | None = None) -> FullPageInventory:
    """Build the complete read-only inventory of ASSY.pdf page 7."""
    source_path = Path(source or "/Users/chad/sarsfield-source/ASSY.pdf")
    data, reader, page = geometry._load_pdf(source_path)
    content = ContentStream(page.get_contents(), reader)
    content_sha = hashlib.sha256(page.get_contents().get_data()).hexdigest()
    path_primitives, text_primitives, undecoded, operator_counts, unknown_ops, \
        show_counter = _extract_paths_and_text(page, reader)
    page_boxes = _page_boxes(page)
    register_comparison = _register_comparison(
        source_path, path_primitives, len(text_primitives))

    curve_validation = _validate_curves(path_primitives)
    path_count = len(path_primitives)
    text_count = len(text_primitives)
    show_count = sum(show_counter.values())
    undecoded_count = len(undecoded)
    paint_ops = sum(count for op, count in operator_counts.items()
                    if op in PATH_PAINT_OPS)
    curve_ops = sum(operator_counts[op] for op in ("c", "v", "y"))
    curve_commands = sum(
        1 for path in path_primitives for command in path.commands
        if command.kind in ("C", "V", "Y"))
    path_status = Counter(path.coverage_status for path in path_primitives)
    text_status = Counter(text.coverage_status for text in text_primitives)
    class_counts = Counter(path.classification for path in path_primitives)
    text_class_counts = Counter(text.classification for text in text_primitives)
    view_counts = Counter(path.view for path in path_primitives)
    text_view_counts = Counter(text.view for text in text_primitives)

    operator_categories: dict[str, int] = defaultdict(int)
    for op, count in operator_counts.items():
        operator_categories[_OP_CATEGORIES.get(op, "UNCLASSIFIED")] += count
    operator_total = sum(operator_counts.values())
    command_counts = Counter(
        command.kind for path in path_primitives for command in path.commands)
    paint_counts = Counter(path.paint for path in path_primitives)
    clipping_paths = sum(1 for path in path_primitives if path.clipping_path)
    unpainted_paths = sum(1 for path in path_primitives if path.paint == "NONE")
    gs_operators = []
    for index, (operands, operator) in enumerate(content.operations):
        op = operator.decode("latin-1") if isinstance(operator, bytes) else operator
        if op == "gs" and operands:
            name = str(operands[0])
            resolved: dict[str, Any] | None = None
            try:
                resources = page.get("/Resources") or {}
                ext = resources.get("/ExtGState") or {}
                entry = ext.get(name)
                if entry is not None:
                    resolved = {str(key): str(value)
                                for key, value in entry.get_object().items()}
            except Exception:
                resolved = None
            gs_operators.append({"operator_index": index, "name": name,
                                 "resolved": resolved})
    operator_census = {
        "content_operator_count": len(content.operations),
        "operator_total": operator_total,
        "operator_counts": dict(sorted(operator_counts.items())),
        "operator_category_counts": dict(sorted(operator_categories.items())),
        "unclassified_operator_indices": list(unknown_ops),
        "unclassified_operator_count": len(unknown_ops),
        "path_paint_operator_count": paint_ops,
        "text_show_operator_count": show_count,
        "undecoded_text_show_operator_count": undecoded_count,
        "curve_operator_counts": {op: operator_counts[op]
                                  for op in ("c", "v", "y")},
        "curve_operator_count": curve_ops,
        "path_command_counts": dict(sorted(command_counts.items())),
        "path_paint_counts": dict(sorted(paint_counts.items())),
        "clipping_operator_count": operator_counts.get("W", 0) + operator_counts.get("W*", 0),
        "clipping_path_count": clipping_paths,
        "unpainted_path_count": unpainted_paths,
        "graphics_state_operators": gs_operators,
        "text_show_mapping": (
            "Visitor text runs are aligned sequentially to text-show operators; "
            "text strings/positions are authoritative, the show-operator mapping is "
            "sequential/approximate. Undecoded show operators are listed explicitly."),
    }

    views: dict[str, Any] = {}
    for name, box in VIEW_BOXES.items():
        views[name] = {
            "display_box_pt": [round(value, 3) for value in box],
            "path_count": view_counts.get(name, 0),
            "text_run_count": text_view_counts.get(name, 0),
            "path_classifications": dict(sorted(Counter(
                path.classification for path in path_primitives
                if path.view == name).items())),
            "text_classifications": dict(sorted(Counter(
                text.classification for text in text_primitives
                if text.view == name).items())),
        }
    views["SHEET_BORDER"] = {
        "path_count": view_counts.get("SHEET_BORDER", 0),
        "text_run_count": text_view_counts.get("SHEET_BORDER", 0),
    }
    views["UNASSIGNED"] = {
        "path_count": view_counts.get("UNASSIGNED", 0),
        "text_run_count": text_view_counts.get("UNASSIGNED", 0),
    }

    coverage = {
        "path_total": path_count,
        "text_run_total": text_count,
        "text_show_operator_total": show_count,
        "undecoded_text_show_operator_total": undecoded_count,
        "path_status_counts": dict(sorted(path_status.items())),
        "text_status_counts": dict(sorted(text_status.items())),
        "path_classification_counts": dict(sorted(class_counts.items())),
        "text_classification_counts": dict(sorted(text_class_counts.items())),
        "operator_total": operator_total,
        "operator_census_sum_matches": operator_total == len(content.operations),
        "all_paths_accounted": path_count == paint_ops,
        "all_text_runs_accounted": text_count + undecoded_count == show_count,
        "unclassified_operator_count": len(unknown_ops),
        "curve_operator_count": curve_ops,
        "curve_command_count": curve_commands,
        "curve_commands_match": curve_ops == curve_commands,
        "curve_validation": curve_validation,
        "coverage_proven": (
            path_count == paint_ops
            and text_count + undecoded_count == show_count
            and operator_total == len(content.operations)
            and not unknown_ops
            and curve_ops == curve_commands
            and curve_validation["pass"]),
    }

    unresolved = []
    for path in path_primitives:
        if path.coverage_status == "REQUIRES_HUMAN_REVIEW":
            unresolved.append({
                "primitive_id": path.path_id,
                "kind": "path",
                "classification": path.classification,
                "view": path.view,
                "basis": path.classification_basis,
                "operator_range": [path.operator_start, path.operator_end],
            })
    for text in text_primitives:
        if text.coverage_status == "REQUIRES_HUMAN_REVIEW":
            unresolved.append({
                "primitive_id": text.text_id,
                "kind": "text",
                "classification": text.classification,
                "view": text.view,
                "operator_index": text.show_operator_index,
            })

    source_info = {
        "file": source_path.name,
        "path": str(source_path),
        "sha256": hashlib.sha256(data).hexdigest(),
        "page_number": SOURCE_PAGE_NUMBER,
        "page_rotation": SOURCE_PAGE_ROTATION,
        "page_markers": list(geometry.SOURCE_PAGE_MARKERS),
        "content_stream_sha256": content_sha,
        "content_operator_count": len(content.operations),
        "page_primitive_counts": {
            "paths": path_count,
            "text_runs": text_count,
            "show_operators": show_count,
            "undecoded_show_operators": undecoded_count,
            "curve_operators": curve_ops,
            "curve_commands": curve_commands,
        },
    }
    # Page physical-scale investigation: no scale claim.
    title_text_boxes = {
        text.text: list(text.display_bbox) for text in text_primitives
        if text.text in ("A1", "NOT TO SCALE", "NOT TO SCALE. DETAILS")
    }
    page_boxes["scale_investigation"] = {
        "media_box_pt": page_boxes["media_box_pt"],
        "title_block_A1_marker": title_text_boxes.get("A1"),
        "title_block_not_to_scale": title_text_boxes.get("NOT TO SCALE")
        or title_text_boxes.get("NOT TO SCALE. DETAILS"),
        "physical_scale_claim": None,
        "note": ("PDF media is 612 x 792 pt with /Rotate 90; the title block prints an "
                 "A1 marker and NOT TO SCALE. These do not establish a physical sheet "
                 "size or a drawing scale. No scale is claimed."),
    }
    detail_paths = [path for path in path_primitives
                    if path.view == "ENLARGED_DETAIL"]
    classification_issues = (
        {
            "issue_id": "DETAIL_BOUNDARY_NOT_A_SINGLE_PRIMITIVE",
            "description": (
                "The enlarged detail-circle boundary is fragmented across many source "
                "paths; no single closed detail-boundary primitive was classified."),
            "detail_path_count": len(detail_paths),
            "detail_boundary_candidate_count": class_counts.get(
                "DETAIL_BOUNDARY_CANDIDATE", 0),
            "status": "REQUIRES_HUMAN_REVIEW",
            "note": "No boundary is fitted, closed or inferred.",
        },
        {
            "issue_id": "OBJECT_VS_DIMENSION_AMBIGUITY",
            "description": (
                "Solid main-elevation paths are classified as OBJECT_OR_DIMENSION_CANDIDATE "
                "because object-vs-dimension/leader role is not established by the "
                "graphic evidence alone."),
            "count": class_counts.get("OBJECT_OR_DIMENSION_CANDIDATE", 0),
            "status": "REQUIRES_HUMAN_REVIEW",
        },
        {
            "issue_id": "UNDECODED_TEXT_SHOW_OPERATORS",
            "description": (
                "Text-show operators with no decoded text run are explicitly listed; "
                "they are not silently dropped."),
            "operator_indices": list(undecoded),
            "count": len(undecoded),
            "status": "EXPLICITLY_EXCLUDED_WITH_REASON",
        },
        {
            "issue_id": "UNASSIGNED_TEXT_RUNS",
            "description": (
                "Text runs outside the declared view boxes are represented as "
                "REQUIRES_HUMAN_REVIEW; no view is invented."),
            "count": text_view_counts.get("UNASSIGNED", 0),
            "status": "REQUIRES_HUMAN_REVIEW",
        },
        {
            "issue_id": "PHYSICAL_SCALE_NOT_ESTABLISHED",
            "description": (
                "The PDF media box is 612 x 792 pt with /Rotate 90; the title block "
                "prints A1 and NOT TO SCALE. No physical sheet size or drawing scale is "
                "claimed."),
            "status": "NOT_ESTABLISHED",
        },
    )
    mapping_without_fingerprint = {
        "source": source_info,
        "page_boxes": page_boxes,
        "operator_census": operator_census,
        "paths": [path.as_mapping() for path in path_primitives],
        "text_runs": [text.as_mapping() for text in text_primitives],
        "undecoded_show_operator_indices": list(undecoded),
        "views": views,
        "coverage": coverage,
        "register_comparison": register_comparison,
        "unresolved": unresolved,
        "classification_issues": list(classification_issues),
    }
    fingerprint = hashlib.sha256(json.dumps(
        mapping_without_fingerprint, sort_keys=True, separators=(",", ":"),
        ensure_ascii=False).encode("utf-8")).hexdigest()
    return FullPageInventory(
        source=source_info,
        page_boxes=page_boxes,
        operator_census=operator_census,
        paths=tuple(path_primitives),
        text_runs=tuple(text_primitives),
        undecoded_show_operator_indices=tuple(undecoded),
        views=views,
        coverage=coverage,
        register_comparison=register_comparison,
        unresolved=tuple(unresolved),
        classification_issues=tuple(classification_issues),
        fingerprint=fingerprint,
    )


def inventory_coverage_report(inventory: FullPageInventory) -> str:
    coverage = inventory.coverage
    lines = [
        "A007 FULL-PAGE SOURCE-VECTOR INVENTORY — COVERAGE REPORT",
        "=========================================================",
        f"Source: {inventory.source['file']} page {inventory.source['page_number']} "
        f"(A007 revision 2)",
        f"Source SHA-256: {inventory.source['sha256']}",
        f"Content stream SHA-256: {inventory.source['content_stream_sha256']}",
        "",
        "Primitive coverage:",
        f"  paths: {coverage['path_total']}",
        f"  text runs: {coverage['text_run_total']}",
        f"  text-show operators: {coverage['text_show_operator_total']}",
        f"  undecoded text-show operators: "
        f"{coverage['undecoded_text_show_operator_total']}",
        f"  content operators: {coverage['operator_total']}",
        f"  curve operators: {coverage['curve_operator_count']}",
        f"  curve commands: {coverage['curve_command_count']}",
        f"  coverage proven: {coverage['coverage_proven']}",
        "",
        "Path commands:",
    ]
    lines.extend(f"  {key}: {value}" for key, value in
                 inventory.operator_census["path_command_counts"].items())
    lines.extend([
        "Path paint operators:",
    ])
    lines.extend(f"  {key}: {value}" for key, value in
                 inventory.operator_census["path_paint_counts"].items())
    lines.extend([
        f"Clipping operators: {inventory.operator_census['clipping_operator_count']}; "
        f"clipping paths: {inventory.operator_census['clipping_path_count']}; "
        f"unpainted paths: {inventory.operator_census['unpainted_path_count']}",
        f"Graphics-state operators: {inventory.operator_census['graphics_state_operators']}",
        f"Text-show mapping: {inventory.operator_census['text_show_mapping']}",
        "",
        "Path status counts:",
    ])
    lines.extend(f"  {key}: {value}" for key, value in
                 coverage["path_status_counts"].items())
    lines.append("Text status counts:")
    lines.extend(f"  {key}: {value}" for key, value in
                 coverage["text_status_counts"].items())
    lines.extend([
        "",
        "Operator categories:",
    ])
    lines.extend(f"  {key}: {value}" for key, value in
                 inventory.operator_census["operator_category_counts"].items())
    lines.extend([
        "",
        "Text-show operator status:",
        f"  decoded text runs: {coverage['text_run_total']}",
        f"  undecoded show operators: "
        f"{coverage['undecoded_text_show_operator_total']}",
        f"  show operators total: {coverage['text_show_operator_total']}",
        "",
        "Curve validation:",
        f"  pass: {coverage['curve_validation']['pass']}",
        f"  curve paths: {coverage['curve_validation']['curve_paths']}",
        f"  sampled points: {coverage['curve_validation']['sampled_curve_points']}",
        f"  failures: {len(coverage['curve_validation']['failures'])}",
        f"  method: {coverage['curve_validation']['method']}",
        "",
        "Views:",
    ])
    for name, data in inventory.views.items():
        lines.append(
            f"  {name}: paths={data.get('path_count', 0)}, "
            f"texts={data.get('text_run_count', 0)}")
    boxes = inventory.page_boxes
    lines.extend([
        "",
        "Page / media-box investigation:",
        f"  media box: {boxes['media_box_pt']}",
        f"  crop box: {boxes['crop_box_pt']}",
        f"  rotation: {boxes['rotation_deg']} deg",
        f"  display size: {boxes['display_width_pt']} x "
        f"{boxes['display_height_pt']} pt",
        f"  physical scale claim: "
        f"{boxes['scale_investigation']['physical_scale_claim']}",
        f"  note: {boxes['scale_investigation']['note']}",
        "",
        f"Existing register: {inventory.register_comparison['register_entity_count']} "
        f"entities; path entities matched "
        f"{inventory.register_comparison['register_path_entities_matched']}/"
        f"{inventory.register_comparison['register_path_entity_count']}; "
        "read-only comparison, not modified.",
        f"Unresolved primitive classifications/extractions: "
        f"{len(inventory.unresolved)}",
        "",
        "Classification / extraction issues:",
    ])
    for issue in inventory.classification_issues:
        lines.append(f"  {issue['issue_id']}: {issue.get('status')} — "
                     f"{issue.get('description', '')}")
    lines.extend([
        "",
        "No drawing was generated. No engineering geometry was inferred.",
    ])
    return "\n".join(lines) + "\n"


def write_inventory_json(inventory: FullPageInventory, path: str | Path) -> Path:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(inventory.as_mapping(), indent=2,
                                 ensure_ascii=False) + "\n", encoding="utf-8")
    return output


def write_coverage_report(inventory: FullPageInventory, path: str | Path) -> Path:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(inventory_coverage_report(inventory), encoding="utf-8")
    return output
