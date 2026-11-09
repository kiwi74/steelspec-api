"""M1.12B — A007 LEFT-JOINT SOURCE GEOMETRY RECOVERY.

WHAT THIS IS
============
A read-only recovery of the ORIGINAL A007 assembly drawing's left-joint geometry from
`ASSY.pdf` page 7 (A007 revision 2). It does not draw anything. It produces:

  * a source-addressed geometry register, where every entity names its page, content-stream
    operator range (or text-run index), coordinates, line style and extraction method;
  * explicit candidate classifications and INFERRED_ASSOCIATION findings, all PENDING human
    review;
  * an HTML/JSON review package with ACCEPT / REJECT / UNCERTAIN controls and no automatic
    acceptance.

WHAT IT REFUSES
===============
  * It does not modify the frozen M1.11A specification, the M1.11D generator, the M1.11E
    verifier or the generated A007 PDF.
  * It does not resolve the 22 mm / 14 mm hole-diameter conflict, the PL038 quantity, the
    mark-case, capture-defect or governing-issue conflicts.
  * It does not choose a hole diameter, invent a plate thickness, close an open outline,
    interpret a weld callout as a weld requirement, or promote an inferred association to
    established geometry.
  * It does not generate a supplementary drawing or claim fabrication readiness.

SOURCE AND COORDINATES
======================
Source: `/Users/chad/sarsfield-source/ASSY.pdf`, SHA-256
`ae5a9891062d1553b4157cc0c7f183886ff5ff386b838ad54de397a58ee93c14`, page 7.

The PDF page is 612 x 792 pt with /Rotate 90. The register stores coordinates in the PDF
content user space (points, origin bottom-left, before the page rotation) and also in the
rotated display space used by the review package:

    display_x = content_y
    display_y_from_top = content_x

The left-joint regions are declared in display points; the content-space equivalents are
derived by the same transform and recorded with the register.
"""
from __future__ import annotations

import dataclasses
import hashlib
import io
import json
import math
import shutil
import subprocess
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

from pypdf import PdfReader
from pypdf.generic import ContentStream

__all__ = [
    "SOURCE_PDF_SHA256",
    "SOURCE_PAGE_NUMBER",
    "SOURCE_PAGE_ROTATION",
    "FROZEN_100_ASSOCIATION",
    "CLASSIFICATIONS",
    "REVIEW_STATUSES",
    "REVIEW_PENDING",
    "REVIEW_ACCEPT",
    "REVIEW_REJECT",
    "REVIEW_UNCERTAIN",
    "GeometryEntity",
    "Region",
    "GeometryRegister",
    "ReviewFeature",
    "SourceIdentityError",
    "FEATURE_SCHEMA",
    "FEATURE_PRIORITIES",
    "build_review_features",
    "feature_groups_mapping",
    "extract_left_joint_geometry",
    "write_review_package",
    "write_review_html",
    "content_to_display",
    "display_to_content",
]

# ======================================================================================
# Frozen source identity and vocabulary.
# ======================================================================================
SOURCE_PDF_SHA256 = (
    "ae5a9891062d1553b4157cc0c7f183886ff5ff386b838ad54de397a58ee93c14")
SOURCE_PAGE_NUMBER = 7
SOURCE_PAGE_ROTATION = 90
SOURCE_PAGE_WIDTH_PT = 612.0
SOURCE_PAGE_HEIGHT_PT = 792.0
SOURCE_PAGE_MARKERS = (
    "SHOP MATERIAL LIST FOR 1 ASSEMBLY",
    "A007",
    "ISSUED FOR FABRICATION",
    "FABRICATION SOLUTIONS LTD",
)

#: The frozen M1.11A association for the 100 mm dimension. The source comparison places
#: the 100 text at the RIGHT joint; this string is preserved verbatim as comparison
#: evidence and is NOT edited in the frozen specification.
FROZEN_100_ASSOCIATION = (
    "elevation-left-chain-100: the left joint's lower vertical chain value")

CLASSIFICATION_DIRECT_VECTOR = "DIRECT_VECTOR_OBSERVATION"
CLASSIFICATION_TEXT = "TEXT_OBSERVATION"
CLASSIFICATION_CANDIDATE = "CANDIDATE_GEOMETRY"
CLASSIFICATION_INFERRED = "INFERRED_ASSOCIATION"
CLASSIFICATION_NOT_CLASSIFIED = "NOT_CLASSIFIED"
CLASSIFICATION_HUMAN = "REQUIRES_HUMAN_REVIEW"
CLASSIFICATIONS = (
    CLASSIFICATION_DIRECT_VECTOR,
    CLASSIFICATION_TEXT,
    CLASSIFICATION_CANDIDATE,
    CLASSIFICATION_INFERRED,
    CLASSIFICATION_NOT_CLASSIFIED,
    CLASSIFICATION_HUMAN,
)

REVIEW_PENDING = "PENDING"
REVIEW_ACCEPT = "ACCEPT"
REVIEW_REJECT = "REJECT"
REVIEW_UNCERTAIN = "UNCERTAIN"
REVIEW_STATUSES = (REVIEW_PENDING, REVIEW_ACCEPT, REVIEW_REJECT, REVIEW_UNCERTAIN)

CONFIDENCE_HIGH = "HIGH"
CONFIDENCE_MODERATE = "MODERATE"
CONFIDENCE_LOW = "LOW"
CONFIDENCE_NONE = "NONE"

SCOPE_STATEMENT = (
    "Source-geometry recovery only. Every entity is PENDING human review; no entity is "
    "accepted automatically. No drawing is generated and no engineering or fabrication "
    "readiness is claimed.")

#: Display-space review regions (x0, y0 from top, x1, y1 from top), in points.
CORE_REGION = "LEFT_JOINT_CORE"
DETAIL_REGION = "LEFT_JOINT_DETAIL"
DIMENSION_REGION = "LEFT_JOINT_DIMENSION_BAND"
RIGHT_REFERENCE_REGION = "RIGHT_JOINT_REFERENCE"

REGION_DISPLAY_BOXES = {
    CORE_REGION: (20.0, 200.0, 220.0, 420.0),
    DETAIL_REGION: (100.0, 350.0, 520.0, 550.0),
    DIMENSION_REGION: (20.0, 200.0, 400.0, 250.0),
    RIGHT_REFERENCE_REGION: (560.0, 200.0, 660.0, 340.0),
}
RIGHT_REFERENCE_DISPLAY_BOX = REGION_DISPLAY_BOXES[RIGHT_REFERENCE_REGION]
#: The VIEWER crop is larger than the register's reference region: it must show the whole
#: right joint, the 88/100 dimensions, the A-A markers, the 035X tag and the 2777 member.
RIGHT_REFERENCE_CROP_DISPLAY_BOX = (520.0, 190.0, 645.0, 480.0)
LEFT_JOINT_CROP_DISPLAY_BOX = (20.0, 200.0, 520.0, 550.0)
#: Plate-evidence crops. These are source renders only; no geometry is drawn on them.
PLATE_MAIN_CROP_DISPLAY_BOX = (66.0, 252.0, 112.0, 314.0)
PLATE_BB_CROP_DISPLAY_BOX = (630.0, 125.0, 730.0, 235.0)
PLATE_AA_CROP_DISPLAY_BOX = (640.0, 320.0, 740.0, 395.0)
REVIEW_REGION_NAMES = (CORE_REGION, DETAIL_REGION, DIMENSION_REGION,
                       RIGHT_REFERENCE_REGION)

#: Paths smaller than these are aggregated, never individually classified.
MICRO_STROKE_MAX_MM = 1.0
MICRO_FILL_MAX_MM = 0.5

#: The detail circle is drawn as many short vector segments, not one curve. The prior
#: centre/radius is measured from the source crop; the fit uses only actual vector points.
DETAIL_CIRCLE_PRIOR_DISPLAY = (295.0, 465.0, 75.0)
DETAIL_CIRCLE_FIT_TOLERANCE = 4.0
DETAIL_CIRCLE_MIN_INLIERS = 60


def content_to_display(x: float, y: float) -> tuple[float, float]:
    """Content user space (points) -> rotated display space (x, y from top)."""
    return (y, x)


def display_to_content(display_x: float, display_y: float) -> tuple[float, float]:
    """Rotated display space (x, y from top) -> content user space (points)."""
    return (display_y, display_x)


def _round(value: float, digits: int = 3) -> float:
    return round(float(value), digits)


def _box_display_to_content(box: tuple[float, float, float, float]
                            ) -> tuple[float, float, float, float]:
    x0, y0, x1, y1 = box
    return (y0, x0, y1, x1)


def _display_box(content_box: tuple[float, float, float, float]
                 ) -> tuple[float, float, float, float]:
    x0, y0, x1, y1 = content_box
    return (y0, x0, y1, x1)


def _intersects(first: tuple[float, float, float, float],
                second: tuple[float, float, float, float]) -> bool:
    return (first[0] < second[2] and second[0] < first[2]
            and first[1] < second[3] and second[1] < first[3])


def _contains(box: tuple[float, float, float, float], point: tuple[float, float],
              tolerance: float = 0.0) -> bool:
    return (box[0] - tolerance <= point[0] <= box[2] + tolerance
            and box[1] - tolerance <= point[1] <= box[3] + tolerance)


def _distance_to_box(box: tuple[float, float, float, float],
                     point: tuple[float, float]) -> float:
    dx = max(box[0] - point[0], 0.0, point[0] - box[2])
    dy = max(box[1] - point[1], 0.0, point[1] - box[3])
    return math.hypot(dx, dy)


# ======================================================================================
# Records.
# ======================================================================================
class SourceIdentityError(ValueError):
    """The supplied PDF is not the frozen ASSY.pdf page 7."""


@dataclass(frozen=True)
class Region:
    """One review region in both coordinate systems."""
    name: str
    display_box: tuple[float, float, float, float]
    content_box: tuple[float, float, float, float]

    @classmethod
    def from_display(cls, name: str, box: tuple[float, float, float, float]) -> "Region":
        return cls(name, box, _box_display_to_content(box))

    def as_mapping(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "display_box_pt": [ _round(v) for v in self.display_box ],
            "content_box_pt": [ _round(v) for v in self.content_box ],
            "coordinate_system": (
                "display: points, origin top-left of the rotated page; content: PDF user "
                "space points, origin bottom-left"),
        }


@dataclass(frozen=True)
class GeometryEntity:
    """One register entry. Every field required by the milestone is present."""
    entity_id: str
    entity_type: str
    classification: str
    source_pdf_sha256: str
    page_number: int
    source_locator: Mapping[str, Any]
    coordinate_system: str
    content_bbox: tuple[float, float, float, float] | None
    display_bbox: tuple[float, float, float, float] | None
    content_points: tuple[tuple[float, float], ...] = ()
    line_style: Mapping[str, Any] | None = None
    associated_text: tuple[str, ...] = ()
    extraction_method: str = ""
    confidence: str = CONFIDENCE_NONE
    review_status: str = REVIEW_PENDING
    evidence: str = ""
    notes: tuple[str, ...] = ()
    candidate_type: str | None = None
    label: str | None = None
    related_entity_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.entity_id:
            raise ValueError("entity_id must not be empty")
        if self.classification not in CLASSIFICATIONS:
            raise ValueError(f"unknown classification {self.classification!r}")
        if self.review_status not in REVIEW_STATUSES:
            raise ValueError(f"unknown review status {self.review_status!r}")
        if self.confidence not in (
                CONFIDENCE_HIGH, CONFIDENCE_MODERATE, CONFIDENCE_LOW,
                CONFIDENCE_NONE):
            raise ValueError(f"unknown confidence {self.confidence!r}")
        if self.classification != CLASSIFICATION_DIRECT_VECTOR \
                and self.classification != CLASSIFICATION_NOT_CLASSIFIED \
                and self.classification != CLASSIFICATION_TEXT \
                and self.classification != CLASSIFICATION_INFERRED \
                and self.classification != CLASSIFICATION_CANDIDATE \
                and self.classification != CLASSIFICATION_HUMAN:
            raise ValueError("classification outside the declared vocabulary")
        if self.review_status != REVIEW_PENDING:
            raise ValueError("the extractor never records a review decision")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "entity_id": self.entity_id,
            "entity_type": self.entity_type,
            "classification": self.classification,
            "source_pdf_sha256": self.source_pdf_sha256,
            "page_number": self.page_number,
            "source_locator": dict(self.source_locator),
            "coordinate_system": self.coordinate_system,
            "content_bbox_pt": list(self.content_bbox) if self.content_bbox else None,
            "display_bbox_pt": list(self.display_bbox) if self.display_bbox else None,
            "content_points_pt": [[ _round(x), _round(y) ] for x, y in self.content_points],
            "line_style": dict(self.line_style) if self.line_style else None,
            "associated_text": list(self.associated_text),
            "extraction_method": self.extraction_method,
            "confidence": self.confidence,
            "review_status": self.review_status,
            "evidence": self.evidence,
            "notes": list(self.notes),
            "candidate_type": self.candidate_type,
            "label": self.label,
            "related_entity_ids": list(self.related_entity_ids),
        }


@dataclass(frozen=True)
class GeometryRegister:
    source_pdf_sha256: str
    source_page_number: int
    source_page_rotation: int
    source_page_mediabox_pt: tuple[float, float, float, float]
    source_page_markers: tuple[str, ...]
    content_stream_sha256: str
    content_operator_count: int
    text_run_count: int
    regions: tuple[Region, ...]
    entities: tuple[GeometryEntity, ...]
    path_inventory: Mapping[str, int]

    @property
    def counts_by_classification(self) -> dict[str, int]:
        counts = Counter(entity.classification for entity in self.entities)
        return {name: counts.get(name, 0) for name in CLASSIFICATIONS}

    @property
    def counts_by_type(self) -> dict[str, int]:
        return dict(sorted(Counter(entity.entity_type for entity in self.entities).items()))

    @property
    def review_status_counts(self) -> dict[str, int]:
        counts = Counter(entity.review_status for entity in self.entities)
        return {name: counts.get(name, 0) for name in REVIEW_STATUSES}

    @property
    def all_pending(self) -> bool:
        return all(entity.review_status == REVIEW_PENDING for entity in self.entities)

    @property
    def issues(self) -> tuple[GeometryEntity, ...]:
        return tuple(entity for entity in self.entities
                     if entity.entity_type.startswith("UNRESOLVED_"))

    @property
    def associations(self) -> tuple[GeometryEntity, ...]:
        return tuple(entity for entity in self.entities
                     if entity.classification == CLASSIFICATION_INFERRED)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": "steelspec-a007-left-joint-source-geometry-1",
            "scope": SCOPE_STATEMENT,
            "source": {
                "pdf_sha256": self.source_pdf_sha256,
                "page_number": self.source_page_number,
                "page_rotation": self.source_page_rotation,
                "page_mediabox_pt": [ _round(v) for v in self.source_page_mediabox_pt ],
                "page_markers": list(self.source_page_markers),
                "content_stream_sha256": self.content_stream_sha256,
                "content_operator_count": self.content_operator_count,
                "text_run_count": self.text_run_count,
            },
            "path_inventory": dict(self.path_inventory),
            "coordinate_transform": {
                "display_from_content": "display_x = content_y; display_y = content_x",
                "content_from_display": "content_x = display_y; content_y = display_x",
                "note": ("page /Rotate 90; display coordinates are points with y measured "
                         "from the top of the rotated page"),
            },
            "regions": [region.as_mapping() for region in self.regions],
            "counts_by_classification": self.counts_by_classification,
            "counts_by_type": self.counts_by_type,
            "review_status_counts": self.review_status_counts,
            "all_pending": self.all_pending,
            "review_template": {
                entity.entity_id: REVIEW_PENDING for entity in self.entities},
            "entities": [entity.as_mapping() for entity in self.entities],
        }

    def canonical_json(self) -> str:
        return json.dumps(self.as_mapping(), sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False)

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(self.canonical_json().encode("utf-8")).hexdigest()


# ======================================================================================
# Source inspection.
# ======================================================================================
@dataclass
class _RawPath:
    paint: str
    subpaths: list[list[tuple[float, float]]]
    content_points: tuple[tuple[float, float], ...]
    content_bbox: tuple[float, float, float, float]
    display_bbox: tuple[float, float, float, float]
    is_closed: bool
    has_curve: bool
    line_width: float
    dash: tuple[float, ...]
    dash_phase: float
    stroke_color: tuple[float, ...] | None
    fill_color: tuple[float, ...] | None
    operator_start: int
    operator_end: int


@dataclass
class _TextRun:
    text: str
    raw_text: str
    text_run_index: int
    content_origin: tuple[float, float]
    display_origin: tuple[float, float]
    content_bbox: tuple[float, float, float, float]
    display_bbox: tuple[float, float, float, float]
    font: str
    size: float
    rotation: float
    region_names: list[str]


def _load_pdf(source: bytes | str | Path) -> tuple[bytes, PdfReader, Any]:
    data = bytes(source) if isinstance(source, (bytes, bytearray)) else Path(source).read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    if sha != SOURCE_PDF_SHA256:
        raise SourceIdentityError(
            f"source PDF SHA-256 is {sha}, expected {SOURCE_PDF_SHA256}; refusing to "
            "register geometry from an unidentified source")
    reader = PdfReader(io.BytesIO(data), strict=False)
    if len(reader.pages) != 7:
        raise SourceIdentityError(
            f"source PDF has {len(reader.pages)} pages, expected 7")
    page = reader.pages[SOURCE_PAGE_NUMBER - 1]
    rotation = int(page.get("/Rotate", 0) or 0) % 360
    if rotation != SOURCE_PAGE_ROTATION:
        raise SourceIdentityError(
            f"page {SOURCE_PAGE_NUMBER} rotation is {rotation}, expected "
            f"{SOURCE_PAGE_ROTATION}")
    text = page.extract_text() or ""
    missing = [marker for marker in SOURCE_PAGE_MARKERS if marker not in text]
    if missing:
        raise SourceIdentityError(
            f"page {SOURCE_PAGE_NUMBER} does not carry the A007 markers {missing}")
    return data, reader, page


def _compose(first: Sequence[float], second: Sequence[float]
             ) -> tuple[float, float, float, float, float, float]:
    a1, b1, c1, d1, e1, f1 = first
    a2, b2, c2, d2, e2, f2 = second
    return (
        a1 * a2 + b1 * c2,
        a1 * b2 + b1 * d2,
        c1 * a2 + d1 * c2,
        c1 * b2 + d1 * d2,
        e1 * a2 + f1 * c2 + e2,
        e1 * b2 + f1 * d2 + f2,
    )


def _apply(matrix: Sequence[float], x: float, y: float) -> tuple[float, float]:
    a, b, c, d, e, f = matrix
    return a * x + c * y + e, b * x + d * y + f


def _path_bbox(points: Sequence[tuple[float, float]]
               ) -> tuple[float, float, float, float]:
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    return (min(xs), min(ys), max(xs), max(ys))


def _parse_paths(page: Any, reader: PdfReader) -> list[_RawPath]:
    content = ContentStream(page.get_contents(), reader)
    ctm: tuple[float, float, float, float, float, float] = (1, 0, 0, 1, 0, 0)
    stack: list[tuple[tuple[float, float, float, float, float, float], float,
                      tuple[float, ...], float,
                      tuple[float, ...] | None, tuple[float, ...] | None]] = []
    line_width = 1.0
    dash: tuple[float, ...] = ()
    dash_phase = 0.0
    stroke_color: tuple[float, ...] | None = None
    fill_color: tuple[float, ...] | None = None

    subpaths: list[list[tuple[float, float]]] = []
    start_index: int | None = None
    has_curve = False
    is_closed = False
    paths: list[_RawPath] = []

    def finish(paint: str, end_index: int) -> None:
        nonlocal subpaths, start_index, has_curve, is_closed
        if subpaths and paint != "n":
            points = tuple(point for subpath in subpaths for point in subpath)
            content_bbox = _path_bbox(points)
            paths.append(_RawPath(
                paint=paint,
                subpaths=subpaths,
                content_points=points,
                content_bbox=content_bbox,
                display_bbox=_display_box(content_bbox),
                is_closed=is_closed or paint in ("f", "F", "f*", "B", "B*", "b", "b*"),
                has_curve=has_curve,
                line_width=line_width,
                dash=dash,
                dash_phase=dash_phase,
                stroke_color=stroke_color,
                fill_color=fill_color,
                operator_start=start_index if start_index is not None else end_index,
                operator_end=end_index,
            ))
        subpaths = []
        start_index = None
        has_curve = False
        is_closed = False

    for index, (operands, operator) in enumerate(content.operations):
        op = operator.decode("latin-1") if isinstance(operator, bytes) else operator
        if op == "q":
            stack.append((ctm, line_width, dash, dash_phase, stroke_color, fill_color))
        elif op == "Q":
            if stack:
                ctm, line_width, dash, dash_phase, stroke_color, fill_color = stack.pop()
        elif op == "cm" and len(operands) >= 6:
            ctm = _compose(ctm, tuple(float(value) for value in operands[:6]))
        elif op == "w" and operands:
            line_width = float(operands[0])
        elif op == "d" and len(operands) >= 2 and isinstance(operands[0], (list, tuple)):
            dash = tuple(float(value) for value in operands[0])
            dash_phase = float(operands[1])
        elif op == "RG" and len(operands) >= 3:
            stroke_color = tuple(float(value) for value in operands[:3])
        elif op == "rg" and len(operands) >= 3:
            fill_color = tuple(float(value) for value in operands[:3])
        elif op == "m" and len(operands) >= 2:
            if start_index is None:
                start_index = index
            subpaths.append([_apply(ctm, float(operands[0]), float(operands[1]))])
        elif op == "l" and len(operands) >= 2:
            if start_index is None:
                start_index = index
            point = _apply(ctm, float(operands[0]), float(operands[1]))
            if subpaths:
                subpaths[-1].append(point)
            else:
                subpaths.append([point])
        elif op in ("c", "v", "y"):
            if start_index is None:
                start_index = index
            values = [float(value) for value in operands]
            points = [_apply(ctm, values[offset], values[offset + 1])
                      for offset in range(0, len(values) - 1, 2)]
            if subpaths:
                subpaths[-1].extend(points)
            else:
                subpaths.append(points)
            has_curve = True
        elif op == "re" and len(operands) >= 4:
            if start_index is None:
                start_index = index
            x, y, width, height = (float(value) for value in operands[:4])
            subpaths.append([
                _apply(ctm, x, y), _apply(ctm, x + width, y),
                _apply(ctm, x + width, y + height), _apply(ctm, x, y + height)])
            is_closed = True
        elif op == "h":
            is_closed = True
        elif op in ("S", "s", "f", "F", "f*", "B", "B*", "b", "b*", "n"):
            finish(op, index)
    return paths


def _base_font(font_dict: Any) -> str:
    name = str(font_dict.get("/BaseFont", "/LucidaConsole")) if font_dict else "/LucidaConsole"
    name = name.lstrip("/")
    if "+" in name:
        name = name.split("+", 1)[1]
    return name


def _text_runs(page: Any) -> list[_TextRun]:
    runs: list[_TextRun] = []

    def visitor(text: str, cm: Any, tm: Any, font_dict: Any, font_size: Any) -> None:
        raw = str(text).replace("\n", " ").rstrip()
        if not raw.strip():
            return
        size = float(font_size or 0)
        matrix_cm = tuple(float(value) for value in (cm if cm is not None else (1, 0, 0, 1, 0, 0)))
        matrix_tm = tuple(float(value) for value in (tm if tm is not None else (1, 0, 0, 1, 0, 0)))
        origin = _apply(matrix_cm, *_apply(matrix_tm, 0.0, 0.0))
        # LucidaConsole is monospaced; this is an approximate review box, not a claim
        # about the font metrics. The text origin itself is exact.
        width = 0.6 * size * len(raw)
        height = size
        corners = [
            _apply(matrix_cm, *_apply(matrix_tm, px, py))
            for px, py in ((0, 0), (width, 0), (width, height), (0, height))]
        xs = [point[0] for point in corners]
        ys = [point[1] for point in corners]
        content_bbox = (min(xs), min(ys), max(xs), max(ys))
        rotation = math.degrees(math.atan2(matrix_tm[1], matrix_tm[0]))
        runs.append(_TextRun(
            text=" ".join(raw.split()),
            raw_text=raw,
            text_run_index=len(runs),
            content_origin=(origin[0], origin[1]),
            display_origin=(origin[1], origin[0]),
            content_bbox=content_bbox,
            display_bbox=_display_box(content_bbox),
            font=_base_font(font_dict),
            size=size,
            rotation=rotation,
            region_names=[],
        ))

    page.extract_text(visitor_text=visitor)
    return runs


# ======================================================================================
# Extraction.
# ======================================================================================
def _region_names_for(box: tuple[float, float, float, float],
                      regions: Sequence[Region]) -> list[str]:
    return [region.name for region in regions if _intersects(box, region.display_box)]


def _style(path: _RawPath) -> dict[str, Any]:
    return {
        "line_width_pt": _round(path.line_width),
        "dash": [ _round(value) for value in path.dash ],
        "dash_phase": _round(path.dash_phase),
        "stroke_color": ([ _round(value) for value in path.stroke_color ]
                         if path.stroke_color else None),
        "fill_color": ([ _round(value) for value in path.fill_color ]
                       if path.fill_color else None),
        "paint_operator": path.paint,
    }


def _entity_display_origin(entity: GeometryEntity) -> tuple[float, float] | None:
    """The exact text/point origin in display space, when the entity carries one."""
    if entity.content_points:
        x, y = entity.content_points[0]
        return (y, x)
    if entity.display_bbox:
        return (entity.display_bbox[0], entity.display_bbox[1])
    return None


def _solve3(matrix: Sequence[Sequence[float]], vector: Sequence[float]
             ) -> tuple[float, float, float] | None:
    """Cramer's rule for a 3x3 system; None when the system is singular."""
    a, b, c = matrix
    det = (a[0] * (b[1] * c[2] - b[2] * c[1])
           - a[1] * (b[0] * c[2] - b[2] * c[0])
           + a[2] * (b[0] * c[1] - b[1] * c[0]))
    if abs(det) < 1e-9:
        return None

    def det_replace(index: int) -> float:
        rows = [list(row) for row in matrix]
        for row_index in range(3):
            rows[row_index][index] = vector[row_index]
        return (rows[0][0] * (rows[1][1] * rows[2][2] - rows[1][2] * rows[2][1])
                - rows[0][1] * (rows[1][0] * rows[2][2] - rows[1][2] * rows[2][0])
                + rows[0][2] * (rows[1][0] * rows[2][1] - rows[1][1] * rows[2][0]))

    return (det_replace(0) / det, det_replace(1) / det, det_replace(2) / det)


def _fit_circle(points: Sequence[tuple[float, float]]
                ) -> tuple[float, float, float] | None:
    """Kasa least-squares circle fit: return (cx, cy, radius)."""
    if len(points) < 3:
        return None
    n = len(points)
    sx = sum(x for x, _ in points)
    sy = sum(y for _, y in points)
    sxx = sum(x * x for x, _ in points)
    syy = sum(y * y for _, y in points)
    sxy = sum(x * y for x, y in points)
    sxz = sum(x * (x * x + y * y) for x, y in points)
    syz = sum(y * (x * x + y * y) for x, y in points)
    sz = sum(x * x + y * y for x, y in points)
    solution = _solve3(
        ((4 * sxx, 4 * sxy, 2 * sx),
         (4 * sxy, 4 * syy, 2 * sy),
         (2 * sx, 2 * sy, n)),
        (2 * sxz, 2 * syz, sz))
    if solution is None:
        return None
    a, b, c = solution
    radius_sq = c + a * a + b * b
    if radius_sq <= 0:
        return None
    return (a, b, math.sqrt(radius_sq))


def _path_entity(
    entity_id: str,
    entity_type: str,
    classification: str,
    path: _RawPath,
    regions: Sequence[str],
    *,
    confidence: str = CONFIDENCE_LOW,
    evidence: str = "",
    notes: Sequence[str] = (),
    candidate_type: str | None = None,
    label: str | None = None,
    associated_text: Sequence[str] = (),
    member_ranges: Sequence[tuple[int, int]] | None = None,
) -> GeometryEntity:
    locator: dict[str, Any] = {
        "content_stream_sha256": _CURRENT_CONTENT_SHA256[0],
        "operator_start": path.operator_start,
        "operator_end": path.operator_end,
        "paint_operator": path.paint,
        "region_names": list(regions),
    }
    if member_ranges is not None:
        locator["operator_ranges"] = [[start, end] for start, end in member_ranges]
        locator["member_count"] = len(member_ranges)
    return GeometryEntity(
        entity_id=entity_id,
        entity_type=entity_type,
        classification=classification,
        source_pdf_sha256=SOURCE_PDF_SHA256,
        page_number=SOURCE_PAGE_NUMBER,
        source_locator=locator,
        coordinate_system=(
            "PDF content user space, points, origin bottom-left, before /Rotate 90; "
            "display_bbox uses display_x=content_y, display_y_from_top=content_x"),
        content_bbox=tuple(_round(value) for value in path.content_bbox),
        display_bbox=tuple(_round(value) for value in path.display_bbox),
        content_points=tuple((_round(x), _round(y)) for x, y in path.content_points),
        line_style=_style(path),
        associated_text=tuple(associated_text),
        extraction_method=(
            "pypdf ContentStream operation parse with CTM and graphics-state tracking; "
            "path construction m/l/c/v/y/re/h, painting S/s/f/F/f*/B/B*/b/b*"),
        confidence=confidence,
        review_status=REVIEW_PENDING,
        evidence=evidence,
        notes=tuple(notes),
        candidate_type=candidate_type,
        label=label,
    )


_CURRENT_CONTENT_SHA256 = [""]


def _group_straight(paths: Sequence[_RawPath]) -> tuple[
        list[tuple[_RawPath, list[_RawPath]]], list[_RawPath]]:
    """Group axis-aligned single segments into collinear chains.

    The chain is a review aggregation, not an invented edge: every member path remains
    listed in the chain's operator ranges. Non-axis-aligned or multi-segment paths are
    returned individually.
    """
    groups: list[dict[str, Any]] = []
    individuals: list[_RawPath] = []
    for path in paths:
        if path.has_curve or len(path.subpaths) != 1 or len(path.subpaths[0]) != 2:
            individuals.append(path)
            continue
        (x0, y0), (x1, y1) = path.subpaths[0]
        length = math.hypot(x1 - x0, y1 - y0)
        if length < 1.0:
            individuals.append(path)
            continue
        if abs(y1 - y0) <= 0.2:
            orientation, coordinate, low, high = "H", (y0 + y1) / 2.0, min(x0, x1), max(x0, x1)
        elif abs(x1 - x0) <= 0.2:
            orientation, coordinate, low, high = "V", (x0 + x1) / 2.0, min(y0, y1), max(y0, y1)
        else:
            individuals.append(path)
            continue
        key = (orientation, _round(coordinate, 2), _round(path.line_width, 2),
               tuple(_round(v, 2) for v in path.dash),
               tuple(_round(v, 3) for v in (path.stroke_color or ())))
        placed = False
        for group in groups:
            if group["key"] == key and low <= group["high"] + 0.25 \
                    and high >= group["low"] - 0.25:
                group["low"] = min(group["low"], low)
                group["high"] = max(group["high"], high)
                group["members"].append(path)
                placed = True
                break
        if not placed:
            groups.append({"key": key, "orientation": orientation,
                           "coordinate": coordinate, "low": low, "high": high,
                           "members": [path]})
    chains: list[tuple[_RawPath, list[_RawPath]]] = []
    for group in groups:
        members = group["members"]
        if group["orientation"] == "H":
            start = (group["low"], group["coordinate"])
            end = (group["high"], group["coordinate"])
        else:
            start = (group["coordinate"], group["low"])
            end = (group["coordinate"], group["high"])
        first = members[0]
        chain = _RawPath(
            paint=first.paint,
            subpaths=[[start, end]],
            content_points=(start, end),
            content_bbox=(min(start[0], end[0]), min(start[1], end[1]),
                          max(start[0], end[0]), max(start[1], end[1])),
            display_bbox=_display_box((min(start[0], end[0]), min(start[1], end[1]),
                                       max(start[0], end[0]), max(start[1], end[1]))),
            is_closed=False,
            has_curve=False,
            line_width=first.line_width,
            dash=first.dash,
            dash_phase=first.dash_phase,
            stroke_color=first.stroke_color,
            fill_color=first.fill_color,
            operator_start=min(member.operator_start for member in members),
            operator_end=max(member.operator_end for member in members),
        )
        chains.append((chain, members))
    return chains, individuals


def _entity_label_for_text(run: _TextRun) -> str | None:
    text = run.text
    x, y = run.display_origin
    if text == "105":
        return "TEXT_105_LEFT_JOINT"
    if text == "100":
        return "TEXT_100_RIGHT_JOINT"
    if text == "7645":
        return "TEXT_7645"
    if text == "88":
        return "TEXT_88_LEFT_END" if x < 100 else "TEXT_88_RIGHT_END"
    if text == "B":
        return "TEXT_SECTION_B_LABEL"
    if text == "MK":
        return "TEXT_MK"
    if text == "FLANGES":
        return "TEXT_WELD_FLANGES"
    if text == "TO FLGS":
        return "TEXT_WELD_TO_FLGS"
    if text == "WELDING TYP BOTH SIDES":
        return "TEXT_WELD_BOTH_SIDES"
    if text == "032X":
        return "TEXT_MEMBER_032X"
    if text == "006X":
        return "TEXT_MEMBER_006X"
    return None


def _candidate_for_path(
    path: _RawPath,
    label: str | None,
    regions: Sequence[str],
    texts: Mapping[str, list[_TextRun]],
    *,
    is_chain: bool,
    is_filled: bool,
) -> tuple[str | None, str, str]:
    """Return (candidate_type, confidence, evidence). Conservative by design."""
    x0, y0, x1, y1 = path.display_bbox
    width, height = x1 - x0, y1 - y0
    max_dim = max(width, height)
    centre = ((x0 + x1) / 2.0, (y0 + y1) / 2.0)

    horizontal_member_band = (220.0 <= y0 <= 292.0) or (220.0 <= y1 <= 292.0)
    vertical_member_band = (65.0 <= x0 <= 110.0) or (65.0 <= x1 <= 110.0)

    def near(label_name: str, distance: float = 12.0) -> bool:
        for run in texts.get(label_name, ()):
            if _distance_to_box(run.display_bbox, centre) <= distance:
                return True
        return False

    if path.has_curve and width >= 80.0 and height >= 80.0 \
            and DETAIL_REGION in regions:
        return ("DETAIL_CIRCLE_CANDIDATE", CONFIDENCE_MODERATE,
                "large curved path in the detail region; circle-like bbox")

    if is_filled and 0.5 <= max_dim <= 8.0:
        if any(_distance_to_box(run.display_bbox, centre) <= 25.0
               for run in texts.get("TEXT_SECTION_B_LABEL", ())):
            return ("SECTION_ARROW_CANDIDATE", CONFIDENCE_LOW,
                    "small filled path within 25 pt of a B-B label")
        if DETAIL_REGION in regions:
            return ("HOLE_OR_BOLT_MARK_CANDIDATE", CONFIDENCE_LOW,
                    "small filled path in the detail region; hole/bolt/weld-symbol "
                    "candidate only")
        return ("SMALL_FILLED_MARK_CANDIDATE", CONFIDENCE_LOW,
                "small filled path; symbol or mark candidate")

    if near("TEXT_88_LEFT_END") or near("TEXT_7645") or near("TEXT_105_LEFT_JOINT") \
            or near("TEXT_100_RIGHT_JOINT"):
        return ("DIMENSION_LINE_CANDIDATE", CONFIDENCE_LOW,
                "line within 12 pt of a 88/7645/105/100 dimension text origin")
    if near("TEXT_SECTION_B_LABEL", 25.0):
        return ("SECTION_LINE_CANDIDATE", CONFIDENCE_LOW,
                "line within 25 pt of a B-B label")
    if near("TEXT_WELD_FLANGES", 25.0) or near("TEXT_WELD_TO_FLGS", 25.0) \
            or near("TEXT_WELD_BOTH_SIDES", 25.0):
        return ("WELD_LEADER_CANDIDATE", CONFIDENCE_LOW,
                "line within 25 pt of a weld annotation")
    if near("TEXT_MK", 20.0):
        return ("TAG_LEADER_CANDIDATE", CONFIDENCE_LOW,
                "line within 20 pt of the MK annotation")

    if horizontal_member_band and abs(y1 - y0) <= 0.5 and max_dim >= 100.0:
        return ("HORIZONTAL_MEMBER_LINE_CANDIDATE", CONFIDENCE_MODERATE,
                "long horizontal line in the horizontal member band")
    if vertical_member_band and abs(x1 - x0) <= 0.5 and max_dim >= 40.0:
        return ("VERTICAL_MEMBER_LINE_CANDIDATE", CONFIDENCE_MODERATE,
                "long vertical line in the vertical member band")

    if (is_chain or is_filled) and 3.0 <= max_dim <= 120.0 and path.is_closed:
        return ("PLATE_OUTLINE_CANDIDATE", CONFIDENCE_LOW,
                "closed observed outline in the joint/detail region; no thickness or "
                "missing edge inferred")
    if (is_chain or is_filled) and 3.0 <= max_dim <= 120.0 and DETAIL_REGION in regions:
        return ("PLATE_OUTLINE_CANDIDATE", CONFIDENCE_LOW,
                "open observed outline in the detail region; closure not inferred")
    return (None, CONFIDENCE_NONE, "")


def _split_member_roles(entities: list[GeometryEntity]) -> None:
    """Split member-line candidates into observed outline vs interior flange/web lines.

    The split is geometric and conservative: the extreme parallel coordinates are outline
    candidates; every interior parallel coordinate is a flange/web candidate. Neither role
    is established, and each entity remains PENDING review.
    """
    for member_type, outline_type in (
            ("HORIZONTAL_MEMBER_LINE_CANDIDATE", "HORIZONTAL_MEMBER_OUTLINE_CANDIDATE"),
            ("VERTICAL_MEMBER_LINE_CANDIDATE", "VERTICAL_MEMBER_OUTLINE_CANDIDATE")):
        candidates = [entity for entity in entities
                      if entity.candidate_type == member_type and entity.display_bbox]
        if len(candidates) < 2:
            continue
        axis = 1 if member_type.startswith("HORIZONTAL") else 0
        coordinates = sorted({round((entity.display_bbox[axis] +
                                     entity.display_bbox[axis + 2]) / 2.0, 2)
                              for entity in candidates})
        low, high = coordinates[0], coordinates[-1]
        for index, entity in enumerate(entities):
            if entity.candidate_type != member_type or not entity.display_bbox:
                continue
            coordinate = round((entity.display_bbox[axis] +
                                entity.display_bbox[axis + 2]) / 2.0, 2)
            if abs(coordinate - low) <= 0.5 or abs(coordinate - high) <= 0.5:
                new_type = outline_type
                note = ("extreme observed member line; proposed outline candidate, not an "
                        "established profile edge")
            else:
                new_type = "FLANGE_WEB_LINE_CANDIDATE"
                note = ("interior observed member line; proposed flange/web candidate, "
                        "role not established")
            entities[index] = dataclasses.replace(
                entity, entity_type=new_type, candidate_type=new_type,
                notes=tuple(entity.notes) + (note,))
    return None


def extract_left_joint_geometry(source: bytes | str | Path) -> GeometryRegister:
    """Extract and register the A007 left-joint geometry. Read-only and deterministic."""
    data, reader, page = _load_pdf(source)
    content = ContentStream(page.get_contents(), reader)
    content_bytes = page.get_contents().get_data()
    content_sha = hashlib.sha256(content_bytes).hexdigest()
    _CURRENT_CONTENT_SHA256[0] = content_sha

    regions = (
        Region.from_display(CORE_REGION, REGION_DISPLAY_BOXES[CORE_REGION]),
        Region.from_display(DETAIL_REGION, REGION_DISPLAY_BOXES[DETAIL_REGION]),
        Region.from_display(DIMENSION_REGION, REGION_DISPLAY_BOXES[DIMENSION_REGION]),
        Region.from_display(RIGHT_REFERENCE_REGION,
                            REGION_DISPLAY_BOXES[RIGHT_REFERENCE_REGION]),
    )
    paths = _parse_paths(page, reader)
    runs = _text_runs(page)

    # Text entities: all runs in the review regions plus the right-joint/right-end
    # reference texts. The 100 mm text is outside the left-joint crop by design.
    texts_by_label: dict[str, list[_TextRun]] = defaultdict(list)
    text_entities: list[GeometryEntity] = []
    for run in runs:
        run.region_names = _region_names_for(run.display_bbox, regions)
        label = _entity_label_for_text(run)
        outside_reference = label in (
            "TEXT_100_RIGHT_JOINT", "TEXT_88_RIGHT_END", "TEXT_MEMBER_006X")
        if not run.region_names and not outside_reference:
            continue
        if outside_reference:
            run.region_names = ["RIGHT_JOINT_REFERENCE" if label == "TEXT_100_RIGHT_JOINT"
                                else "OUTSIDE_LEFT_JOINT_CROP"]
        if label:
            texts_by_label[label].append(run)
        text_entities.append(GeometryEntity(
            entity_id="TEMP",  # assigned below
            entity_type="TEXT_OBSERVATION",
            classification=CLASSIFICATION_TEXT,
            source_pdf_sha256=SOURCE_PDF_SHA256,
            page_number=SOURCE_PAGE_NUMBER,
            source_locator={
                "content_stream_sha256": content_sha,
                "text_run_index": run.text_run_index,
                "text": run.raw_text,
                "font": run.font,
                "font_size_pt": _round(run.size),
            },
            coordinate_system=(
                "PDF content user space points (origin bottom-left) and rotated display "
                "points (origin top-left); origin is exact, bbox is an approximate "
                "monospace review box"),
            content_bbox=tuple(_round(value) for value in run.content_bbox),
            display_bbox=tuple(_round(value) for value in run.display_bbox),
            content_points=((_round(run.content_origin[0]), _round(run.content_origin[1])),),
            line_style=None,
            associated_text=(run.text,),
            extraction_method="pypdf text visitor with cm/tm composition",
            confidence=CONFIDENCE_HIGH,
            review_status=REVIEW_PENDING,
            evidence=(
                f"decoded text {run.text!r} at display origin "
                f"({_round(run.display_origin[0])}, {_round(run.display_origin[1])})"),
            notes=tuple([
                "text box is approximate (monospace width estimate); the origin is exact",
            ] + ([
                "outside the left-joint crop; retained as a right-joint reference"
            ] if outside_reference else [])),
            candidate_type=None,
            label=label,
        ))

    # Path entities: filter to the review regions, aggregate micro fragments, group
    # collinear straight segments, and classify conservatively.
    selected = [
        path for path in paths
        if any(_intersects(path.display_bbox, REGION_DISPLAY_BOXES[name])
               for name in REVIEW_REGION_NAMES)]
    stroked = [path for path in selected if path.paint in ("S", "s")]
    filled = [path for path in selected
              if path.paint in ("f", "F", "f*", "B", "B*", "b", "b*")]
    micro_strokes = [path for path in stroked
                     if max(path.display_bbox[2] - path.display_bbox[0],
                            path.display_bbox[3] - path.display_bbox[1])
                     < MICRO_STROKE_MAX_MM]
    micro_filled = [path for path in filled
                    if max(path.display_bbox[2] - path.display_bbox[0],
                           path.display_bbox[3] - path.display_bbox[1])
                    < MICRO_FILL_MAX_MM]
    macro_strokes = [path for path in stroked if path not in micro_strokes]
    macro_filled = [path for path in filled if path not in micro_filled]

    chains, individual_strokes = _group_straight(macro_strokes)
    path_entities: list[GeometryEntity] = []
    consumed_paths: list[_RawPath] = []

    def add_path_entity(path: _RawPath, regions_names: Sequence[str], *,
                        members: Sequence[_RawPath] | None = None,
                        is_chain: bool = False, is_filled: bool = False) -> None:
        nonlocal path_entities
        candidate, confidence, evidence = _candidate_for_path(
            path, None, regions_names, texts_by_label, is_chain=is_chain,
            is_filled=is_filled)
        classification = (CLASSIFICATION_CANDIDATE if candidate
                         else (CLASSIFICATION_DIRECT_VECTOR
                               if not is_chain and not is_filled
                               else CLASSIFICATION_NOT_CLASSIFIED))
        ranges = ([(member.operator_start, member.operator_end) for member in members]
                  if members is not None else None)
        label = None
        if candidate and candidate.startswith("DIMENSION"):
            for text_label in ("TEXT_88_LEFT_END", "TEXT_7645", "TEXT_105_LEFT_JOINT"):
                for run in texts_by_label.get(text_label, ()):
                    if _distance_to_box(run.display_bbox,
                                        ((path.display_bbox[0] + path.display_bbox[2]) / 2,
                                         (path.display_bbox[1] + path.display_bbox[3]) / 2)) <= 12:
                        label = f"DIMENSION_LINE_FOR_{text_label}"
                        break
                if label:
                    break
        notes_list: list[str] = []
        if is_chain:
            notes_list.append(
                f"aggregated from {len(members)} collinear segments; member operator "
                "ranges are recorded")
        if candidate == "PLATE_OUTLINE_CANDIDATE":
            notes_list.append(
                "closed observed outline; closure is not inferred" if path.is_closed
                else "open observed outline; missing edges are not inferred")
            notes_list.append(
                "cleat vs gusset role is not established; the outline is registered "
                "without a plate type")
        elif candidate == "HOLE_OR_BOLT_MARK_CANDIDATE":
            notes_list.append(
                "centroid recorded; no hole diameter assigned; 22 mm vs 14 mm remains "
                "unresolved")
        elif candidate in ("HORIZONTAL_MEMBER_OUTLINE_CANDIDATE",
                           "VERTICAL_MEMBER_OUTLINE_CANDIDATE"):
            notes_list.append(
                "observed extreme member line; profile-edge role is not established")
        elif candidate == "FLANGE_WEB_LINE_CANDIDATE":
            notes_list.append(
                "observed interior member line; flange/web role is not established")
        path_entities.append(_path_entity(
            "TEMP", candidate or "VECTOR_PATH", classification, path, regions_names,
            confidence=confidence, evidence=evidence,
            notes=tuple(notes_list),
            candidate_type=candidate, label=label,
            associated_text=(label,) if label else (),
            member_ranges=ranges,
        ))
        consumed_paths.extend(members if members is not None else [path])

    for chain, members in chains:
        regions_names = _region_names_for(chain.display_bbox, regions)
        add_path_entity(chain, regions_names, members=members, is_chain=True)
    for path in individual_strokes:
        regions_names = _region_names_for(path.display_bbox, regions)
        add_path_entity(path, regions_names)
    for path in macro_filled:
        regions_names = _region_names_for(path.display_bbox, regions)
        add_path_entity(path, regions_names, is_filled=True)

    # Micro clusters: one entity per region and style, never an individual classification.
    for scope, cluster_paths in (
            ("micro_stroke", micro_strokes), ("micro_fill", micro_filled)):
        grouped: dict[tuple[Any, ...], list[_RawPath]] = defaultdict(list)
        for path in cluster_paths:
            primary = next((name for name in REVIEW_REGION_NAMES
                            if _intersects(path.display_bbox, REGION_DISPLAY_BOXES[name])),
                           "UNKNOWN")
            key = (primary, path.paint, _round(path.line_width, 2),
                   tuple(_round(v, 2) for v in path.dash),
                   tuple(_round(v, 3) for v in (path.stroke_color or ())),
                   tuple(_round(v, 3) for v in (path.fill_color or ())))
            grouped[key].append(path)
        for key, members in sorted(grouped.items(), key=lambda item: item[0]):
            points = [point for member in members for point in member.content_points]
            content_bbox = _path_bbox(points)
            first = members[0]
            cluster = _RawPath(
                paint=first.paint,
                subpaths=[],
                content_points=tuple(points),
                content_bbox=content_bbox,
                display_bbox=_display_box(content_bbox),
                is_closed=False,
                has_curve=any(member.has_curve for member in members),
                line_width=first.line_width,
                dash=first.dash,
                dash_phase=first.dash_phase,
                stroke_color=first.stroke_color,
                fill_color=first.fill_color,
                operator_start=min(member.operator_start for member in members),
                operator_end=max(member.operator_end for member in members),
            )
            path_entities.append(_path_entity(
                "TEMP", f"{scope.upper()}_CLUSTER", CLASSIFICATION_NOT_CLASSIFIED, cluster,
                [key[0]], confidence=CONFIDENCE_NONE,
                evidence=(f"{len(members)} sub-{MICRO_STROKE_MAX_MM:g} pt fragments "
                          "aggregated for review; not individually classified"),
                notes=("no semantic type is claimed; the source crop shows the fragments",
                       "individual operator ranges are listed in the source locator"),
                member_ranges=[(member.operator_start, member.operator_end)
                               for member in members],
            ))
            consumed_paths.extend(members)

    _split_member_roles(path_entities)

    represented_paths = (
        sum(len(members) for _, members in chains)
        + len(individual_strokes)
        + len(macro_filled)
        + len(micro_strokes)
        + len(micro_filled))
    path_inventory = {
        "selected_paths": len(selected),
        "stroked_paths": len(stroked),
        "filled_paths": len(filled),
        "micro_stroked_paths": len(micro_strokes),
        "micro_filled_paths": len(micro_filled),
        "macro_stroked_paths": len(macro_strokes),
        "macro_filled_paths": len(macro_filled),
        "chain_count": len(chains),
        "individual_stroke_count": len(individual_strokes),
        "represented_paths": represented_paths,
        "unrepresented_paths": len(selected) - represented_paths,
    }

    # The detail circle is drawn as many short segments. Fit a circle to actual vector
    # points selected by the source-crop prior; the candidate records every member range.
    detail_points: list[tuple[float, float]] = []
    for path in selected:
        if not _intersects(path.display_bbox, REGION_DISPLAY_BOXES[DETAIL_REGION]):
            continue
        for x, y in path.content_points:
            dx, dy = content_to_display(x, y)
            detail_points.append((dx, dy))
    unique_points = sorted(set((round(x, 3), round(y, 3)) for x, y in detail_points))
    prior_x, prior_y, prior_r = DETAIL_CIRCLE_PRIOR_DISPLAY
    inliers = [point for point in unique_points
               if abs(math.hypot(point[0] - prior_x, point[1] - prior_y) - prior_r)
               <= DETAIL_CIRCLE_FIT_TOLERANCE]
    if len(inliers) >= DETAIL_CIRCLE_MIN_INLIERS:
        fit = _fit_circle(inliers)
        if fit is not None:
            centre_x, centre_y, radius = fit
            members = []
            for path in selected:
                if not _intersects(path.display_bbox, REGION_DISPLAY_BOXES[DETAIL_REGION]):
                    continue
                hits = 0
                for x, y in path.content_points:
                    dx, dy = content_to_display(x, y)
                    if abs(math.hypot(dx - centre_x, dy - centre_y) - radius) \
                            <= DETAIL_CIRCLE_FIT_TOLERANCE:
                        hits += 1
                if hits >= 2:
                    members.append(path)
            first = members[0] if members else selected[0]
            display_box = (centre_x - radius, centre_y - radius,
                           centre_x + radius, centre_y + radius)
            content_box = _box_display_to_content(display_box)
            circle_path = _RawPath(
                paint=first.paint,
                subpaths=[],
                content_points=((centre_y, centre_x),),
                content_bbox=content_box,
                display_bbox=display_box,
                is_closed=True,
                has_curve=True,
                line_width=first.line_width,
                dash=first.dash,
                dash_phase=first.dash_phase,
                stroke_color=first.stroke_color,
                fill_color=first.fill_color,
                operator_start=min(member.operator_start for member in members),
                operator_end=max(member.operator_end for member in members),
            )
            circle_entity = _path_entity(
                "TEMP", "DETAIL_CIRCLE_CANDIDATE", CLASSIFICATION_CANDIDATE, circle_path,
                [DETAIL_REGION], confidence=CONFIDENCE_MODERATE,
                evidence=(
                    f"{len(inliers)} unique vector points lie within "
                    f"{DETAIL_CIRCLE_FIT_TOLERANCE:g} pt of a least-squares circle "
                    f"(centre display ({_round(centre_x, 2)}, {_round(centre_y, 2)}), "
                    f"radius {_round(radius, 2)} pt); visual prior "
                    f"({prior_x:g}, {prior_y:g}, {prior_r:g}) used only to select the ring"),
                notes=(
                    "candidate fitted from actual vector segment points; the circle is "
                    "not a single PDF curve path",
                    "member operator ranges are recorded in the source locator",
                    "no detail label, scale or view is claimed"),
                candidate_type="DETAIL_CIRCLE_CANDIDATE",
                label="DETAIL_CIRCLE_CANDIDATE",
                member_ranges=[(member.operator_start, member.operator_end)
                               for member in members],
            )
            circle_entity = dataclasses.replace(circle_entity, source_locator={
                **circle_entity.source_locator,
                "fit_center_display_pt": [_round(centre_x), _round(centre_y)],
                "fit_radius_display_pt": _round(radius),
                "visual_prior_display_pt": [_round(prior_x), _round(prior_y), _round(prior_r)],
                "inlier_point_count": len(inliers),
            })
            path_entities.append(circle_entity)

    # Stable IDs: sort by operator range and text run index, then assign.
    path_entities.sort(key=lambda entity: (
        entity.source_locator.get("operator_start", 0),
        entity.entity_type,
        entity.display_bbox or (0, 0, 0, 0)))
    for index, entity in enumerate(path_entities, start=1):
        path_entities[index - 1] = dataclasses.replace(
            entity, entity_id=f"A007-P7-PATH-{index:04d}")
    text_entities.sort(key=lambda entity: (
        entity.source_locator.get("text_run_index", 0), entity.label or ""))
    for index, entity in enumerate(text_entities, start=1):
        text_entities[index - 1] = dataclasses.replace(
            entity, entity_id=f"A007-P7-TEXT-{index:04d}")

    # Association and unresolved entities are assigned after the path/text IDs exist.
    by_label: dict[str, list[GeometryEntity]] = defaultdict(list)
    for entity in text_entities:
        if entity.label:
            by_label[entity.label].append(entity)
    by_candidate: dict[str, list[GeometryEntity]] = defaultdict(list)
    for entity in path_entities:
        if entity.candidate_type:
            by_candidate[entity.candidate_type].append(entity)

    def nearest(entity: GeometryEntity, candidates: Sequence[GeometryEntity],
                limit: int = 3) -> list[GeometryEntity]:
        if not entity.display_bbox:
            return []
        point = ((entity.display_bbox[0] + entity.display_bbox[2]) / 2.0,
                 (entity.display_bbox[1] + entity.display_bbox[3]) / 2.0)
        scored = []
        for candidate in candidates:
            if not candidate.display_bbox:
                continue
            scored.append((_distance_to_box(candidate.display_bbox, point), candidate))
        scored.sort(key=lambda item: (item[0], item[1].entity_id))
        return [candidate for _, candidate in scored[:limit]]

    association_entities: list[GeometryEntity] = []

    def add_association(
        entity_type: str,
        label: str,
        related: Sequence[GeometryEntity],
        evidence: str,
        *,
        classification: str = CLASSIFICATION_INFERRED,
        confidence: str = CONFIDENCE_LOW,
        notes: Sequence[str] = (),
    ) -> None:
        if isinstance(notes, str):
            notes = (notes,)
        association_entities.append(GeometryEntity(
            entity_id="TEMP",
            entity_type=entity_type,
            classification=classification,
            source_pdf_sha256=SOURCE_PDF_SHA256,
            page_number=SOURCE_PAGE_NUMBER,
            source_locator={
                "content_stream_sha256": content_sha,
                "related_entity_ids": [item.entity_id for item in related],
                "association_kind": label,
            },
            coordinate_system="page identity plus referenced entity coordinates",
            content_bbox=None,
            display_bbox=None,
            content_points=(),
            line_style=None,
            associated_text=tuple(
                text for item in related for text in item.associated_text),
            extraction_method="deterministic proximity/exact-text association proposal",
            confidence=confidence,
            review_status=REVIEW_PENDING,
            evidence=evidence,
            notes=tuple(notes),
            candidate_type=None,
            label=label,
            related_entity_ids=tuple(item.entity_id for item in related),
        ))

    member_line_types = (
        "HORIZONTAL_MEMBER_LINE_CANDIDATE", "HORIZONTAL_MEMBER_OUTLINE_CANDIDATE",
        "VERTICAL_MEMBER_LINE_CANDIDATE", "VERTICAL_MEMBER_OUTLINE_CANDIDATE",
        "FLANGE_WEB_LINE_CANDIDATE")
    dimension_candidates = [
        entity for entity in path_entities
        if entity.candidate_type in ("DIMENSION_LINE_CANDIDATE",) + member_line_types]
    for text_label, finding_label, note in (
        ("TEXT_88_LEFT_END", "DIM_88_LEFT_END",
         "proposed 88 left-end dimension; face/centreline reference not established"),
        ("TEXT_7645", "DIM_7645_BETWEEN_VERTICALS",
         "proposed 7645 between-vertical dimension; face/centreline reference not established"),
        ("TEXT_105_LEFT_JOINT", "DIM_105_LEFT_JOINT",
         "proposed 105 left-joint chain; reference geometry not established"),
    ):
        text_entity = (by_label.get(text_label) or [None])[0]
        if text_entity is None:
            continue
        related = nearest(text_entity, dimension_candidates)
        add_association(
            "DIMENSION_ASSOCIATION", finding_label, [text_entity] + related,
            "nearest dimension/member line candidates to the text origin: "
            + ", ".join(f"{item.entity_id} ({_round(_distance_to_box(item.display_bbox, (text_entity.display_bbox[0], text_entity.display_bbox[1]))) } pt)" for item in related),
            notes=(note, "association is a proposal only; no reference is claimed"))

    text_100 = (by_label.get("TEXT_100_RIGHT_JOINT") or [None])[0]
    if text_100 is not None:
        origin_100 = _entity_display_origin(text_100) or (0.0, 0.0)
        related_100 = nearest(text_100, dimension_candidates)
        add_association(
            "DIMENSION_ASSOCIATION", "DIM_100_RIGHT_JOINT_DISCREPANCY",
            [text_100] + related_100,
            "the 100 text is at the right joint (display "
            f"{_round(origin_100[0])}, {_round(origin_100[1])}), "
            "symmetric to the 105 text at the left; the frozen M1.11A association is "
            f"{FROZEN_100_ASSOCIATION!r}; nearest right-joint line candidates: "
            + ", ".join(item.entity_id for item in related_100),
            classification=CLASSIFICATION_HUMAN, confidence=CONFIDENCE_MODERATE,
            notes=(
                "the 100 text is registered in the right-joint reference region",
                "the frozen specification is NOT altered; this is a discrepancy for human "
                "review",
            ))

    weld_texts = [entity for label in ("TEXT_WELD_FLANGES", "TEXT_WELD_TO_FLGS",
                                       "TEXT_WELD_BOTH_SIDES")
                  for entity in by_label.get(label, ())]
    weld_candidates = [entity for entity in path_entities
                       if entity.candidate_type == "WELD_LEADER_CANDIDATE"]
    for text_entity in weld_texts:
        related = nearest(text_entity, weld_candidates)
        add_association(
            "WELD_ANNOTATION_ASSOCIATION", f"WELD_{text_entity.label}",
            [text_entity] + related,
            "weld text is registered independently; nearby leader candidates: "
            + ", ".join(item.entity_id for item in related),
            notes=("no weld requirement, weld size, weld type or located weld geometry is "
                   "created from this annotation",
                   "the general 6 mm weld note remains the only source-stated weld note"))

    b_texts = by_label.get("TEXT_SECTION_B_LABEL", [])
    section_candidates = [entity for entity in path_entities
                          if entity.candidate_type in ("SECTION_LINE_CANDIDATE",
                                                       "SECTION_ARROW_CANDIDATE")]
    for index, text_entity in enumerate(b_texts, start=1):
        related = nearest(text_entity, section_candidates, limit=2)
        add_association(
            "SECTION_ASSOCIATION", f"SECTION_B_B_LABEL_{index}", [text_entity] + related,
            "B-B label and nearest section/arrow candidates: "
            + ", ".join(item.entity_id for item in related),
            classification=CLASSIFICATION_HUMAN,
            notes=("the B-B cut location is observed but is NOT admitted to the frozen "
                   "specification; no section view is generated"))

    detail_circles = by_candidate.get("DETAIL_CIRCLE_CANDIDATE", [])
    if detail_circles:
        add_association(
            "DETAIL_ASSOCIATION", "DETAIL_CIRCLE_LEFT_JOINT", detail_circles,
            "large curved outline in the detail region; proposed left-joint detail circle",
            classification=CLASSIFICATION_HUMAN,
            notes=("no detail label or scale is established by the source text layer",
                   "no detail drawing is generated"))

    plate_candidates = by_candidate.get("PLATE_OUTLINE_CANDIDATE", [])
    hole_candidates = by_candidate.get("HOLE_OR_BOLT_MARK_CANDIDATE", [])
    if plate_candidates or hole_candidates:
        add_association(
            "PLATE_AND_HOLE_ASSOCIATION", "PLATE_AND_HOLE_CANDIDATES",
            plate_candidates + hole_candidates,
            f"{len(plate_candidates)} plate outline candidate(s), "
            f"{len(hole_candidates)} hole/bolt mark candidate(s) in the detail region",
            classification=CLASSIFICATION_HUMAN,
            notes=("observed outlines are not closed or thickened by inference",
                   "hole/bolt marks carry no diameter; 22 mm vs 14 mm remains unresolved"))

    member_texts = [entity for label in ("TEXT_MEMBER_032X", "TEXT_MEMBER_006X")
                    for entity in by_label.get(label, ())]
    member_candidates = [entity for entity in path_entities
                         if entity.candidate_type in member_line_types]
    for text_entity in member_texts:
        related = nearest(text_entity, member_candidates, limit=3)
        add_association(
            "MEMBER_TAG_ASSOCIATION", f"MEMBER_{text_entity.label}", [text_entity] + related,
            "member tag text and nearest member-line candidates: "
            + ", ".join(item.entity_id for item in related),
            notes=("no member identity, section profile or structural membership is "
                   "inferred from tag proximity"))

    mk_text = (by_label.get("TEXT_MK") or [None])[0]
    if mk_text is not None:
        tag_candidates = [entity for entity in path_entities
                          if entity.candidate_type == "TAG_LEADER_CANDIDATE"]
        related = nearest(mk_text, tag_candidates)
        add_association(
            "ANNOTATION_ASSOCIATION", "MK_ANNOTATION", [mk_text] + related,
            "MK text and nearest tag/leader candidates: "
            + ", ".join(item.entity_id for item in related),
            notes=("the meaning of MK is not established by the frozen specification",
                   "no member identity, match mark or connection meaning is inferred"))

    # Explicit unresolved matters.
    unresolved: list[GeometryEntity] = []

    def add_issue(entity_type: str, label: str, statement: str,
                  evidence: str, notes: Sequence[str] = ()) -> None:
        unresolved.append(GeometryEntity(
            entity_id="TEMP",
            entity_type=entity_type,
            classification=CLASSIFICATION_HUMAN,
            source_pdf_sha256=SOURCE_PDF_SHA256,
            page_number=SOURCE_PAGE_NUMBER,
            source_locator={
                "content_stream_sha256": content_sha,
                "issue_label": label,
            },
            coordinate_system="source identity and page only",
            content_bbox=None,
            display_bbox=None,
            content_points=(),
            line_style=None,
            associated_text=(),
            extraction_method="explicit unresolved-matter record",
            confidence=CONFIDENCE_NONE,
            review_status=REVIEW_PENDING,
            evidence=evidence,
            notes=tuple(notes),
            candidate_type=None,
            label=label,
        ))

    add_issue(
        "UNRESOLVED_HOLE_DIAMETER", "HOLE_DIAMETER_22_VS_14",
        "The 22 mm (A007) versus 14 mm (FABS 006X) hole-diameter conflict remains "
        "unresolved.",
        "A007 page 7 general note says ALL HOLES 22 mm DIAM UNO; the frozen spec records "
        "the FABS 006X 14 mm side; no diameter is chosen here.",
        ("hole/bolt centre candidates carry no diameter",
         "no fabrication-ready hole geometry is created"))
    text_105 = (by_label.get("TEXT_105_LEFT_JOINT") or [None])[0]
    origin_100_text = _entity_display_origin(text_100) if text_100 else ()
    origin_105_text = _entity_display_origin(text_105) if text_105 else ()
    add_issue(
        "UNRESOLVED_DIMENSION_REFERENCE", "DIMENSION_105_100_ASSOCIATION",
        "The 100 mm dimension is observed at the right joint, while the frozen M1.11A "
        "association labels it as the left chain.",
        f"100 text display origin {tuple(round(v, 2) for v in origin_100_text)}; "
        f"105 text display origin {tuple(round(v, 2) for v in origin_105_text)}; "
        f"frozen association: {FROZEN_100_ASSOCIATION}",
        ("the frozen specification is not modified",
         "human review must decide whether the source or the frozen association governs"))
    add_issue(
        "UNRESOLVED_WELD_INTERPRETATION", "WELD_INTERPRETATION",
        "Visible weld leaders and text are registered, but no weld requirement or located "
        "weld geometry is established.",
        "FLANGES, TO FLGS and WELDING TYP BOTH SIDES are visible annotations; the general "
        "6 mm weld note remains the only source-stated weld note.",
        ("no weld size, type, joint or location is inferred",
         "a reviewed weld interpretation is required before any weld geometry"))
    add_issue(
        "UNRESOLVED_PLATE_PROFILE_COMPLETENESS", "PLATE_PROFILE_COMPLETENESS",
        "Plate and member outlines are observed; no missing edge, closure or thickness is "
        "inferred.",
        f"{len(plate_candidates)} plate outline candidate(s) and "
        f"{len(member_candidates)} member-line candidate(s) are registered.",
        ("open observations remain open",
         "no plate solid or profile thickness is generated"))
    add_issue(
        "UNRESOLVED_SECTION_CUT_LOCATION", "SECTION_CUT_LOCATION",
        "The B-B label and nearby section/arrow candidates are observed, but the cut "
        "location is not admitted to the frozen specification.",
        f"{len(b_texts)} B label text(s) and {len(section_candidates)} section/arrow "
        "candidate(s) are registered.",
        ("no section view is generated", "human review must establish the cut location"))
    add_issue(
        "UNRESOLVED_DETAIL_REFERENCE", "DETAIL_CIRCLE_REFERENCE",
        "A large curved outline is observed in the left-joint detail region; no detail "
        "label or scale is established.",
        f"{len(detail_circles)} detail-circle candidate(s) are registered.",
        ("no detail drawing is generated", "the circle's exact role requires review"))

    # Combine, assign stable IDs to associations and issues, and preserve all entities.
    association_entities.sort(key=lambda entity: (entity.entity_type, entity.label or "",
                                                  entity.related_entity_ids))
    for index, entity in enumerate(association_entities, start=1):
        association_entities[index - 1] = dataclasses.replace(
            entity, entity_id=f"A007-P7-ASSOC-{index:04d}")
    unresolved.sort(key=lambda entity: entity.entity_type)
    for index, entity in enumerate(unresolved, start=1):
        unresolved[index - 1] = dataclasses.replace(
            entity, entity_id=f"A007-P7-ISSUE-{index:04d}")

    entities = tuple(path_entities + text_entities + association_entities + unresolved)
    return GeometryRegister(
        source_pdf_sha256=SOURCE_PDF_SHA256,
        source_page_number=SOURCE_PAGE_NUMBER,
        source_page_rotation=SOURCE_PAGE_ROTATION,
        source_page_mediabox_pt=(0.0, 0.0, SOURCE_PAGE_WIDTH_PT, SOURCE_PAGE_HEIGHT_PT),
        source_page_markers=SOURCE_PAGE_MARKERS,
        content_stream_sha256=content_sha,
        content_operator_count=len(content.operations),
        text_run_count=len(runs),
        regions=regions,
        entities=entities,
        path_inventory=path_inventory,
    )


# ======================================================================================
# M1.12B review workflow — prioritised feature groups.
# ======================================================================================
#: A feature is a REVIEW AGGREGATION over existing register entities. It never changes an
#: entity, never adds geometry and never decides anything. Every entity belongs to exactly
#: one feature, so a decision made in a feature is a decision about a named register row.
FEATURE_SCHEMA = "steelspec-a007-feature-groups-1"
FEATURE_SCOPE_STATEMENT = (
    "Review grouping only. A feature groups existing register entities under a recorded "
    "rule; it adds no geometry, changes no classification and accepts nothing. Every "
    "member remains PENDING until a human decides it, individually or explicitly as a "
    "group. No engineering meaning, drawing or fabrication readiness is claimed.")

FEATURE_HUMAN_ISSUE = "HUMAN_REVIEW_ISSUE"
FEATURE_HUMAN_ASSOCIATION = "HUMAN_REVIEW_ASSOCIATION"
FEATURE_MEMBER_OUTLINE = "MEMBER_OUTLINE_CANDIDATE"
FEATURE_PLATE_OUTLINE = "PLATE_OUTLINE_CANDIDATE"
FEATURE_HOLE = "HOLE_OR_BOLT_MARK_CANDIDATE"
FEATURE_WELD = "WELD_ANNOTATION_CANDIDATE"
FEATURE_SECTION = "SECTION_CANDIDATE"
FEATURE_DIMENSION = "DIMENSION_REFERENCE_CANDIDATE"
FEATURE_DETAIL_CIRCLE = "DETAIL_CIRCLE_CANDIDATE"
FEATURE_MEMBER_TAG = "MEMBER_TAG_ASSOCIATION"
FEATURE_ANNOTATION = "ANNOTATION_ASSOCIATION"
FEATURE_LOW_LEVEL = "LOW_LEVEL_OBSERVATION"
FEATURE_TEXT = "UNASSOCIATED_TEXT_OBSERVATION"
FEATURE_UNASSIGNED = "UNASSIGNED_ENTITY"
FEATURE_TYPES = (
    FEATURE_HUMAN_ISSUE, FEATURE_HUMAN_ASSOCIATION, FEATURE_MEMBER_OUTLINE,
    FEATURE_PLATE_OUTLINE, FEATURE_HOLE, FEATURE_WELD, FEATURE_SECTION,
    FEATURE_DIMENSION, FEATURE_DETAIL_CIRCLE, FEATURE_MEMBER_TAG, FEATURE_ANNOTATION,
    FEATURE_LOW_LEVEL, FEATURE_TEXT, FEATURE_UNASSIGNED,
)
#: Within one priority, unresolved matters are shown before supporting associations.
FEATURE_TYPE_ORDER = {feature_type: index
                      for index, feature_type in enumerate(FEATURE_TYPES)}

#: The pasted review priority order, highest first. Low-level observations are last and
#: do not require individual review.
FEATURE_PRIORITIES = {
    FEATURE_HUMAN_ISSUE: 1,
    FEATURE_HUMAN_ASSOCIATION: 1,
    FEATURE_MEMBER_OUTLINE: 2,
    FEATURE_PLATE_OUTLINE: 3,
    FEATURE_HOLE: 4,
    FEATURE_WELD: 5,
    FEATURE_SECTION: 6,
    FEATURE_DIMENSION: 7,
    FEATURE_DETAIL_CIRCLE: 8,
    FEATURE_MEMBER_TAG: 9,
    FEATURE_ANNOTATION: 9,
    FEATURE_LOW_LEVEL: 10,
    FEATURE_TEXT: 10,
    FEATURE_UNASSIGNED: 10,
}

FEATURE_REQUIRES_REVIEW = {
    feature_type: FEATURE_PRIORITIES[feature_type] <= 9
    for feature_type in FEATURE_TYPES
}

RULE_UNRESOLVED_MATTER = "R1_EXPLICIT_UNRESOLVED_MATTER"
RULE_RECORDED_ASSOCIATION = "R2_RECORDED_ASSOCIATION"
RULE_RECORDED_CANDIDATE = "R3_RECORDED_CANDIDATE_TYPE"
RULE_LOW_LEVEL_AGGREGATION = "R4_LOW_LEVEL_AGGREGATION"
FEATURE_RULES = {
    RULE_UNRESOLVED_MATTER: (
        "the register recorded this entity as an explicit unresolved matter; the feature "
        "is the issue itself and makes no engineering decision"),
    RULE_RECORDED_ASSOCIATION: (
        "the feature is the register's own recorded association plus its text anchor; "
        "related line entities stay in their own feature and are linked, not absorbed"),
    RULE_RECORDED_CANDIDATE: (
        "the members share one recorded candidate_type and one declared region or "
        "orientation; this is a review aggregation, not an engineering claim, and no "
        "geometry is invented"),
    RULE_LOW_LEVEL_AGGREGATION: (
        "low-level observations are aggregated for traceability only; they do not "
        "require individual review unless a reviewer chooses to inspect them"),
}

CONFIDENCE_RANK = {
    CONFIDENCE_NONE: 0,
    CONFIDENCE_LOW: 1,
    CONFIDENCE_MODERATE: 2,
    CONFIDENCE_HIGH: 3,
}

_ASSOCIATION_FEATURE_TYPES = {
    "DIMENSION_ASSOCIATION": FEATURE_DIMENSION,
    "WELD_ANNOTATION_ASSOCIATION": FEATURE_WELD,
    "SECTION_ASSOCIATION": FEATURE_SECTION,
    "MEMBER_TAG_ASSOCIATION": FEATURE_MEMBER_TAG,
    "ANNOTATION_ASSOCIATION": FEATURE_ANNOTATION,
    "DETAIL_ASSOCIATION": FEATURE_DETAIL_CIRCLE,
}

_ISSUE_TITLES = {
    "HOLE_DIAMETER_22_VS_14": "Hole diameter: 22 mm vs 14 mm",
    "DIMENSION_105_100_ASSOCIATION": "105 / 100 mm dimension association",
    "WELD_INTERPRETATION": "Weld interpretation",
    "PLATE_PROFILE_COMPLETENESS": "Plate profile completeness",
    "SECTION_CUT_LOCATION": "Section cut location",
    "DETAIL_CIRCLE_REFERENCE": "Detail-circle reference",
}

_MEMBER_CANDIDATE_FEATURES = {
    "HORIZONTAL_MEMBER_OUTLINE_CANDIDATE": (
        "Horizontal member outline candidates", "H"),
    "VERTICAL_MEMBER_OUTLINE_CANDIDATE": (
        "Vertical member outline candidates", "V"),
    "FLANGE_WEB_LINE_CANDIDATE": (
        "Flange / web line candidates", None),
}


@dataclass(frozen=True)
class ReviewFeature:
    """One prioritised review feature over existing register entities."""
    feature_id: str
    feature_type: str
    title: str
    priority: int
    review_required: bool
    entity_ids: tuple[str, ...]
    linked_entity_ids: tuple[str, ...]
    region_names: tuple[str, ...]
    display_bbox: tuple[float, float, float, float] | None
    confidence: str
    rule_id: str
    rule_text: str
    evidence: str
    outstanding_questions: tuple[str, ...]
    unresolved_issue_ids: tuple[str, ...] = ()
    related_feature_ids: tuple[str, ...] = ()

    def as_mapping(self) -> dict[str, Any]:
        return {
            "feature_id": self.feature_id,
            "feature_type": self.feature_type,
            "title": self.title,
            "priority": self.priority,
            "review_required": self.review_required,
            "entity_ids": list(self.entity_ids),
            "linked_entity_ids": list(self.linked_entity_ids),
            "region_names": list(self.region_names),
            "display_bbox_pt": ([_round(value) for value in self.display_bbox]
                                if self.display_bbox else None),
            "confidence": self.confidence,
            "rule_id": self.rule_id,
            "rule_text": self.rule_text,
            "evidence": self.evidence,
            "outstanding_questions": list(self.outstanding_questions),
            "unresolved_issue_ids": list(self.unresolved_issue_ids),
            "related_feature_ids": list(self.related_feature_ids),
        }


def _feature_bbox(entities: Sequence[GeometryEntity]
                  ) -> tuple[float, float, float, float] | None:
    boxes = [entity.display_bbox for entity in entities if entity.display_bbox]
    if not boxes:
        return None
    return (min(box[0] for box in boxes), min(box[1] for box in boxes),
            max(box[2] for box in boxes), max(box[3] for box in boxes))


def _feature_region_names(entities: Sequence[GeometryEntity]) -> tuple[str, ...]:
    names: list[str] = []
    for entity in entities:
        for name in (entity.source_locator.get("region_names") or ()):
            if name not in names:
                names.append(name)
    return tuple(names)


def _feature_confidence(entities: Sequence[GeometryEntity]) -> str:
    if not entities:
        return CONFIDENCE_NONE
    return min((entity.confidence for entity in entities),
               key=lambda value: CONFIDENCE_RANK.get(value, 0))


def _primary_region(entity: GeometryEntity) -> str:
    names = entity.source_locator.get("region_names") or ()
    return str(names[0]) if names else "UNKNOWN"


def _path_orientation(entity: GeometryEntity) -> str:
    box = entity.display_bbox
    if not box:
        return "U"
    return "H" if (box[2] - box[0]) >= (box[3] - box[1]) else "V"


def _is_closed_observation(entity: GeometryEntity) -> bool:
    """The closure the register itself observed; never an inferred closure."""
    if any("closed observed outline" in note for note in entity.notes):
        return True
    points = entity.content_points
    return bool(points) and points[0] == points[-1]


def build_review_features(register: GeometryRegister) -> tuple[ReviewFeature, ...]:
    """Partition a register into prioritised review features. Read-only and deterministic.

    Grouping uses only recorded evidence: the register's own unresolved matters, its
    recorded associations, and each entity's recorded candidate_type, region and observed
    orientation. Nothing is inferred from proximity, nothing is accepted, and every
    entity appears in exactly one feature.
    """
    by_id = {entity.entity_id: entity for entity in register.entities}
    assigned: set[str] = set()
    specs: list[dict[str, Any]] = []

    def add_spec(*, key: str, feature_type: str, title: str, rule_id: str,
                 entity_ids: Sequence[str], linked_entity_ids: Sequence[str] = (),
                 evidence: str) -> None:
        specs.append({
            "key": key,
            "feature_type": feature_type,
            "title": title,
            "rule_id": rule_id,
            "entity_ids": [entity_id for entity_id in entity_ids],
            "linked_entity_ids": [entity_id for entity_id in linked_entity_ids
                                  if entity_id in by_id],
            "evidence": evidence,
        })

    # 1. The register's explicit unresolved matters: one feature each, highest priority.
    for entity in register.entities:
        if not entity.entity_type.startswith("UNRESOLVED_"):
            continue
        add_spec(
            key=f"issue:{entity.entity_id}",
            feature_type=FEATURE_HUMAN_ISSUE,
            title=_ISSUE_TITLES.get(entity.label or "", entity.entity_type),
            rule_id=RULE_UNRESOLVED_MATTER,
            entity_ids=[entity.entity_id],
            evidence=entity.evidence,
        )
        assigned.add(entity.entity_id)

    # 2. The register's recorded associations. The association and its text anchor are
    #    members; related line entities are linked and stay in their own feature.
    for entity in register.entities:
        if entity.entity_id in assigned:
            continue
        if not entity.entity_type.endswith("ASSOCIATION"):
            continue
        human = entity.classification == CLASSIFICATION_HUMAN
        feature_type = (FEATURE_HUMAN_ASSOCIATION if human
                        else _ASSOCIATION_FEATURE_TYPES.get(entity.entity_type,
                                                            FEATURE_ANNOTATION))
        member_ids = [entity.entity_id]
        for related_id in entity.related_entity_ids:
            related = by_id.get(related_id)
            if related is None or related_id in assigned:
                continue
            if related.classification == CLASSIFICATION_TEXT:
                member_ids.append(related_id)
        linked_ids = [related_id for related_id in entity.related_entity_ids
                      if related_id not in member_ids]
        title = (entity.label or entity.entity_type).replace("_", " ")
        add_spec(
            key=f"association:{entity.entity_id}",
            feature_type=feature_type,
            title=title,
            rule_id=RULE_RECORDED_ASSOCIATION,
            entity_ids=member_ids,
            linked_entity_ids=linked_ids,
            evidence=entity.evidence,
        )
        assigned.update(member_ids)

    # 3. Candidate geometry grouped by its recorded candidate_type and declared region.
    groups: dict[str, dict[str, Any]] = {}

    def add_grouped(entity: GeometryEntity, *, key: str, feature_type: str, title: str,
                    rule_id: str = RULE_RECORDED_CANDIDATE,
                    evidence: str) -> None:
        group = groups.get(key)
        if group is None:
            group = groups[key] = {
                "feature_type": feature_type,
                "title": title,
                "rule_id": rule_id,
                "entity_ids": [],
                "evidence": evidence,
            }
        group["entity_ids"].append(entity.entity_id)
        assigned.add(entity.entity_id)

    for entity in register.entities:
        if entity.entity_id in assigned:
            continue
        candidate = entity.candidate_type or ""
        region = _primary_region(entity)
        if candidate in _MEMBER_CANDIDATE_FEATURES:
            base_title, fixed_orientation = _MEMBER_CANDIDATE_FEATURES[candidate]
            orientation = fixed_orientation or _path_orientation(entity)
            label = "horizontal" if orientation == "H" else "vertical"
            title = (f"{base_title}" if candidate != "FLANGE_WEB_LINE_CANDIDATE"
                     else f"Flange / web line candidates ({label})")
            if candidate != "FLANGE_WEB_LINE_CANDIDATE":
                title = f"{base_title} ({region})"
            add_grouped(
                entity, key=f"member:{candidate}:{orientation}",
                feature_type=FEATURE_MEMBER_OUTLINE, title=title,
                evidence=(f"recorded candidate_type {candidate} with observed "
                          f"{'horizontal' if orientation == 'H' else 'vertical'} "
                          "orientation in the declared member band"))
            continue
        if candidate == "PLATE_OUTLINE_CANDIDATE":
            closed = _is_closed_observation(entity)
            observation = "closed" if closed else "open"
            add_grouped(
                entity, key=f"plate:{observation}",
                feature_type=FEATURE_PLATE_OUTLINE,
                title=f"Plate / gusset outline candidates ({observation} observed "
                      "outlines)",
                evidence=(f"recorded candidate_type PLATE_OUTLINE_CANDIDATE with an "
                          f"{observation} observed outline in {region}; no thickness, "
                          "missing edge or plate type is inferred"))
            continue
        if candidate == "HOLE_OR_BOLT_MARK_CANDIDATE":
            add_grouped(
                entity, key=f"hole:{region}", feature_type=FEATURE_HOLE,
                title=f"Hole / bolt-mark candidates ({region})",
                evidence=(f"recorded candidate_type HOLE_OR_BOLT_MARK_CANDIDATE in "
                          f"{region}; no hole diameter is assigned"))
            continue
        if candidate == "WELD_LEADER_CANDIDATE":
            add_grouped(
                entity, key=f"weld-leader:{region}", feature_type=FEATURE_WELD,
                title=f"Weld leader candidates ({region})",
                evidence=(f"recorded candidate_type WELD_LEADER_CANDIDATE in {region}; "
                          "no weld size, type or located weld is inferred"))
            continue
        if candidate in ("SECTION_LINE_CANDIDATE", "SECTION_ARROW_CANDIDATE"):
            kind = ("line" if candidate == "SECTION_LINE_CANDIDATE" else "arrow")
            add_grouped(
                entity, key=f"section-{kind}:{region}", feature_type=FEATURE_SECTION,
                title=f"Section {kind} candidates ({region})",
                evidence=(f"recorded candidate_type {candidate} in {region}; no section "
                          "cut location is admitted"))
            continue
        if candidate == "DIMENSION_LINE_CANDIDATE":
            add_grouped(
                entity, key=f"dimension-line:{region}",
                feature_type=FEATURE_DIMENSION,
                title=f"Dimension line candidates ({region})",
                evidence=(f"recorded candidate_type DIMENSION_LINE_CANDIDATE in "
                          f"{region}; no dimension reference is established"))
            continue
        if candidate == "DETAIL_CIRCLE_CANDIDATE":
            add_grouped(
                entity, key="detail-circle", feature_type=FEATURE_DETAIL_CIRCLE,
                title="Detail-circle candidate (left joint)",
                evidence=(f"recorded candidate_type DETAIL_CIRCLE_CANDIDATE; "
                          f"{entity.evidence}"))
            continue
        if candidate == "SMALL_FILLED_MARK_CANDIDATE":
            add_grouped(
                entity, key=f"small-mark:{region}", feature_type=FEATURE_LOW_LEVEL,
                title=f"Small filled marks, low-level ({region})",
                rule_id=RULE_LOW_LEVEL_AGGREGATION,
                evidence=(f"recorded candidate_type SMALL_FILLED_MARK_CANDIDATE in "
                          f"{region}; symbol or mark candidate only"))
            continue
        if candidate == "TAG_LEADER_CANDIDATE":
            add_grouped(
                entity, key=f"tag-leader:{region}", feature_type=FEATURE_LOW_LEVEL,
                title=f"Tag / leader candidates, low-level ({region})",
                rule_id=RULE_LOW_LEVEL_AGGREGATION,
                evidence=(f"recorded candidate_type TAG_LEADER_CANDIDATE in {region}; "
                          "no tag meaning is inferred"))
            continue
        if candidate:
            add_grouped(
                entity, key=f"candidate-other:{candidate}:{region}",
                feature_type=FEATURE_LOW_LEVEL,
                title=f"Other candidate geometry ({candidate}, {region})",
                rule_id=RULE_LOW_LEVEL_AGGREGATION,
                evidence=f"recorded candidate_type {candidate} in {region}")
            continue
        if entity.entity_type == "MICRO_STROKE_CLUSTER":
            add_grouped(
                entity, key=f"micro-cluster:{region}", feature_type=FEATURE_LOW_LEVEL,
                title=f"Micro-fragment clusters, low-level ({region})",
                rule_id=RULE_LOW_LEVEL_AGGREGATION,
                evidence=(f"{len(entity.source_locator.get('operator_ranges', ()))} "
                          "aggregated fragments; not individually classified"))
            continue
        if entity.classification == CLASSIFICATION_TEXT or \
                entity.entity_type == "TEXT_OBSERVATION":
            add_grouped(
                entity, key="text:unassociated", feature_type=FEATURE_TEXT,
                title="Unassociated text observations",
                rule_id=RULE_LOW_LEVEL_AGGREGATION,
                evidence=("text observation not named by any recorded association; "
                          "registered verbatim"))
            continue
        # VECTOR_PATH and anything else: low-level, aggregated by class and region.
        add_grouped(
            entity, key=f"vector:{entity.classification}:{region}",
            feature_type=FEATURE_LOW_LEVEL,
            title=(f"Low-level vector observations — {entity.classification} — "
                   f"{region}"),
            rule_id=RULE_LOW_LEVEL_AGGREGATION,
            evidence=(f"{entity.entity_type} observation in {region}; aggregated for "
                      "traceability only"))

    for key, group in groups.items():
        add_spec(
            key=key,
            feature_type=group["feature_type"],
            title=group["title"],
            rule_id=group["rule_id"],
            entity_ids=group["entity_ids"],
            evidence=group["evidence"],
        )

    # Every register entity must appear in exactly one feature.
    covered = [entity_id for spec in specs for entity_id in spec["entity_ids"]]
    missing = [entity.entity_id for entity in register.entities
               if entity.entity_id not in assigned]
    if missing or len(covered) != len(set(covered)) or len(covered) != len(register.entities):
        raise ValueError(
            "feature grouping did not produce an exact partition of the register: "
            f"{len(covered)} covered, {len(set(covered))} unique, "
            f"{len(register.entities)} entities, {len(missing)} unassigned "
            f"({missing[:5]})")

    # Stable order, then stable feature IDs.
    specs.sort(key=lambda spec: (
        FEATURE_PRIORITIES[spec["feature_type"]],
        FEATURE_TYPE_ORDER[spec["feature_type"]],
        spec["entity_ids"][0] if spec["entity_ids"] else "",
        spec["title"],
    ))
    for index, spec in enumerate(specs, start=1):
        spec["feature_id"] = f"A007-P7-FEAT-{index:04d}"

    owner: dict[str, str] = {}
    for spec in specs:
        for entity_id in spec["entity_ids"]:
            owner[entity_id] = spec["feature_id"]

    features: list[ReviewFeature] = []
    for spec in specs:
        members = [by_id[entity_id] for entity_id in spec["entity_ids"]]
        linked = [by_id[entity_id] for entity_id in spec["linked_entity_ids"]]
        questions: list[str] = []
        for entity in members:
            for note in entity.notes:
                if note and note not in questions:
                    questions.append(note)
        if not questions:
            questions.append(
                "Confirm every member against the original drawing crop before deciding.")
        related: list[str] = []
        for entity in linked:
            feature_id = owner.get(entity.entity_id)
            if feature_id and feature_id != spec["feature_id"] \
                    and feature_id not in related:
                related.append(feature_id)
        features.append(ReviewFeature(
            feature_id=spec["feature_id"],
            feature_type=spec["feature_type"],
            title=spec["title"],
            priority=FEATURE_PRIORITIES[spec["feature_type"]],
            review_required=FEATURE_REQUIRES_REVIEW[spec["feature_type"]],
            entity_ids=tuple(spec["entity_ids"]),
            linked_entity_ids=tuple(spec["linked_entity_ids"]),
            region_names=_feature_region_names(members),
            display_bbox=_feature_bbox(members + linked),
            confidence=_feature_confidence(members),
            rule_id=spec["rule_id"],
            rule_text=FEATURE_RULES[spec["rule_id"]],
            evidence=spec["evidence"],
            outstanding_questions=tuple(questions[:12]),
            related_feature_ids=tuple(related),
        ))

    # Link each unresolved issue to the features it names, without deciding anything.
    issue_targets: dict[str, tuple[str, ...]] = {}
    for feature in features:
        if feature.feature_type != FEATURE_HUMAN_ISSUE:
            continue
        issue = by_id[feature.entity_ids[0]]
        label = issue.label or ""
        targets: list[str] = []
        if label == "HOLE_DIAMETER_22_VS_14":
            targets = [item.feature_id for item in features
                       if item.feature_type == FEATURE_HOLE]
        elif label == "PLATE_PROFILE_COMPLETENESS":
            targets = [item.feature_id for item in features
                       if item.feature_type == FEATURE_PLATE_OUTLINE]
        elif label == "SECTION_CUT_LOCATION":
            targets = [item.feature_id for item in features
                       if (item.feature_type == FEATURE_SECTION
                           or (item.feature_type == FEATURE_HUMAN_ASSOCIATION
                               and item.title.startswith("SECTION B B LABEL")))]
        elif label == "WELD_INTERPRETATION":
            targets = [item.feature_id for item in features
                       if item.feature_type == FEATURE_WELD]
        elif label == "DETAIL_CIRCLE_REFERENCE":
            targets = [item.feature_id for item in features
                       if item.feature_type == FEATURE_DETAIL_CIRCLE
                       or (item.feature_type == FEATURE_HUMAN_ASSOCIATION
                           and "DETAIL_CIRCLE_LEFT_JOINT" in item.title.replace(" ", "_"))]
        elif label == "DIMENSION_105_100_ASSOCIATION":
            targets = [item.feature_id for item in features
                       if item.feature_type == FEATURE_HUMAN_ASSOCIATION
                       and "DIM 100 RIGHT JOINT DISCREPANCY" in item.title
                       ] + [item.feature_id for item in features
                            if item.feature_type == FEATURE_DIMENSION]
        issue_targets[feature.feature_id] = tuple(targets)

    features = [
        dataclasses.replace(
            feature,
            related_feature_ids=tuple(dict.fromkeys(
                list(feature.related_feature_ids)
                + list(issue_targets.get(feature.feature_id, ())))))
        for feature in features
    ]
    issue_ids_by_feature: dict[str, list[str]] = defaultdict(list)
    for issue_feature_id, targets in issue_targets.items():
        for target in targets:
            if issue_feature_id != target:
                issue_ids_by_feature[target].append(issue_feature_id)
    features = [
        dataclasses.replace(
            feature,
            unresolved_issue_ids=tuple(issue_ids_by_feature.get(feature.feature_id,
                                                                ())),
            related_feature_ids=tuple(dict.fromkeys(
                feature.related_feature_ids
                + tuple(issue_ids_by_feature.get(feature.feature_id, ())))))
        for feature in features
    ]
    return tuple(features)


def feature_groups_mapping(register: GeometryRegister) -> dict[str, Any]:
    """The feature groups as a JSON-ready payload. No decisions are recorded here."""
    features = build_review_features(register)
    owner = {entity_id: feature.feature_id
             for feature in features for entity_id in feature.entity_ids}
    review_required = [feature for feature in features if feature.review_required]
    low_level = [feature for feature in features if not feature.review_required]
    return {
        "schema": FEATURE_SCHEMA,
        "scope": FEATURE_SCOPE_STATEMENT,
        "source_pdf_sha256": register.source_pdf_sha256,
        "page_number": register.source_page_number,
        "rule_set": {rule_id: text for rule_id, text in FEATURE_RULES.items()},
        "priority_scale": {
            "1": "human-review issues and human-review associations",
            "2": "horizontal and vertical member outline candidates",
            "3": "plate and gusset outline candidates",
            "4": "hole / bolt-mark candidates",
            "5": "weld leaders and annotations",
            "6": "section lines and arrows",
            "7": "dimension / reference-point associations and lines",
            "8": "detail-circle references",
            "9": "member-tag and annotation associations",
            "10": "low-level observations (review optional)",
        },
        "summary": {
            "entities": len(register.entities),
            "features": len(features),
            "review_required_features": len(review_required),
            "low_level_features": len(low_level),
            "unresolved_issues": sum(
                1 for feature in features
                if feature.feature_type == FEATURE_HUMAN_ISSUE),
            "entities_in_review_required_features": sum(
                len(feature.entity_ids) for feature in review_required),
            "entities_in_low_level_features": sum(
                len(feature.entity_ids) for feature in low_level),
            "unassigned_entities": sum(
                1 for entity in register.entities
                if entity.entity_id not in owner),
        },
        "entity_index": owner,
        "features": [feature.as_mapping() for feature in features],
    }


# ======================================================================================
# Review package.
# ======================================================================================
_HTML_TEMPLATE = r'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>A007 left-joint source geometry — human review</title>
<style>
:root {
  --ink:#17202a; --muted:#5b6b7c; --line:#d5dde5; --bg:#f4f6f8; --card:#ffffff;
  --accent:#0b6e99; --pending:#b45309; --accept:#166534; --reject:#991b1b; --uncertain:#7c3aed;
}
* { box-sizing:border-box; }
body { margin:0; font:14px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
       color:var(--ink); background:var(--bg); }
header { padding:14px 18px 10px; background:var(--card); border-bottom:1px solid var(--line); }
header h1 { margin:0 0 3px; font-size:19px; letter-spacing:-.01em; }
.meta { color:var(--muted); font-size:12px; }
.summary { display:flex; gap:8px; flex-wrap:wrap; margin-top:8px; }
.chip { font-size:11px; padding:3px 8px; border-radius:999px; border:1px solid var(--line);
        background:#fff; color:var(--muted); }
.chip b { color:var(--ink); }
.chip.pending { color:var(--pending); border-color:#fcd34d; background:#fffbeb; }
.chip.accept { color:var(--accept); border-color:#86efac; background:#f0fdf4; }
.chip.reject { color:var(--reject); border-color:#fca5a5; background:#fef2f2; }
.chip.uncertain { color:var(--uncertain); border-color:#c4b5fd; background:#f5f3ff; }
.notice { margin:10px 14px 0; padding:9px 12px; border:1px solid #fdba74; background:#fff7ed;
          border-radius:7px; font-size:12px; color:#7c2d12; }
.workspace { display:grid; grid-template-columns:minmax(0,1fr) 440px; gap:14px;
             padding:14px; align-items:start; }
.card { background:var(--card); border:1px solid var(--line); border-radius:9px; padding:10px; }
button { font:12px/1.2 inherit; padding:5px 10px; border-radius:6px; border:1px solid var(--line);
         background:#fff; color:var(--ink); cursor:pointer; }
button:hover { background:#f3f4f6; }
button:disabled { opacity:.45; cursor:not-allowed; }
button.primary { background:var(--accent); border-color:var(--accent); color:#fff; }
button.accept { color:var(--accept); border-color:var(--accept); }
button.reject { color:var(--reject); border-color:var(--reject); }
button.uncertain { color:var(--uncertain); border-color:var(--uncertain); }
button.pending { color:var(--pending); border-color:var(--pending); }
label.switch { display:inline-flex; align-items:center; gap:5px; font-size:11px; color:var(--muted);
               user-select:none; }
label.switch input { accent-color:var(--accent); }
.hint { color:var(--muted); font-size:10.5px; }
.visibility { display:flex; gap:10px 14px; flex-wrap:wrap; align-items:center; margin-bottom:10px;
              padding:8px 10px; border:1px solid var(--line); border-radius:7px;
              background:#fcfdfe; font-size:11px; color:var(--muted); }
.visibility b { color:var(--ink); font-size:11px; }
.visibility label { display:inline-flex; align-items:center; gap:4px; user-select:none; }
.visibility input { accent-color:var(--accent); }
.visibility .hint { margin-left:auto; }
.views { display:grid; grid-template-columns:minmax(0,1.55fr) minmax(280px,0.65fr); gap:10px; }
.view-card { border:1px solid var(--line); border-radius:7px; overflow:hidden; background:#fff;
             min-width:0; }
.view-head { display:flex; align-items:baseline; gap:8px; flex-wrap:wrap; padding:7px 9px;
             background:#f8fafc; border-bottom:1px solid var(--line); font-size:10.5px;
             color:var(--muted); }
.view-head b { color:var(--ink); font-size:12px; }
.view-head .crop { font-family:ui-monospace, SFMono-Regular, Menlo, monospace; }
.view-head .coord { margin-left:auto; font-family:ui-monospace, SFMono-Regular, Menlo, monospace;
                    color:#334155; min-height:14px; }
.view-toolbar { display:flex; align-items:center; gap:5px; flex-wrap:wrap; padding:6px 9px;
                border-bottom:1px solid #eef2f6; }
.view-toolbar .zoomlabel { font-size:10.5px; color:var(--muted); min-width:36px; text-align:right; }
.view-viewport { position:relative; height:68vh; min-height:430px; overflow:hidden; background:#fff;
                 cursor:grab; touch-action:none; }
.view-viewport.dragging { cursor:grabbing; }
.view-stage { position:absolute; top:0; left:0; transform-origin:0 0; }
.view-stage img { display:block; width:100%; height:100%; pointer-events:none; user-select:none;
                  -webkit-user-drag:none; }
/* Overlays live in SCREEN space, outside the zoomed stage. Their outlines therefore keep
   the same thin width at fit and at high zoom, and they never carry text on the canvas. */
.overlay-layer { position:absolute; inset:0; pointer-events:none; overflow:hidden; }
.box { position:absolute; box-sizing:border-box; border:1px solid var(--cat, #0b6e99);
       background:transparent; cursor:pointer; pointer-events:auto; }
.box.selected { border:2px solid #f59e0b; z-index:20;
                box-shadow:0 0 0 1px rgba(255,255,255,.95),
                           0 0 0 2.5px rgba(245,158,11,.55); }
.view-foot { padding:5px 9px; font-size:10.5px; color:var(--muted); border-top:1px solid #eef2f6;
             min-height:28px; }
.panel { display:flex; flex-direction:column; }
.searchrow { display:flex; gap:6px; margin-bottom:8px; }
.searchrow input { flex:1; min-width:0; padding:6px 9px; border:1px solid var(--line);
                   border-radius:6px; font:12px inherit; }
.filters { display:grid; grid-template-columns:1fr; gap:3px 9px; padding:6px 0 8px;
           border-bottom:1px solid var(--line); max-height:340px; overflow:auto;
           flex:0 0 auto; }
.filter { display:flex; align-items:center; gap:5px; font-size:11px; color:var(--muted);
          user-select:none; min-width:0; }
.filter .name { min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.filter input { accent-color:var(--accent); }
.filter .count { margin-left:auto; color:#94a3b8; font-variant-numeric:tabular-nums; }
.list-head { display:flex; justify-content:space-between; align-items:center; padding:7px 0 5px;
             font-size:11px; color:var(--muted); }
.list { overflow:auto; min-height:200px; flex:1; border-top:1px solid var(--line); }
.row { display:grid; grid-template-columns:1fr auto; gap:2px 6px; padding:6px 7px;
       border-bottom:1px solid #eef2f6; cursor:pointer; font-size:11.5px; }
.row:hover { background:#f8fafc; }
.row.selected { background:#fff7ed; box-shadow:inset 3px 0 0 #f59e0b; }
.row .id { font:11px/1.35 ui-monospace, SFMono-Regular, Menlo, monospace; color:var(--ink);
           overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.row .sub { color:var(--muted); font-size:10.5px; overflow:hidden; text-overflow:ellipsis;
            white-space:nowrap; }
.row .status { align-self:center; }
.badge { display:inline-block; font-size:9.5px; line-height:1.5; padding:0 5px; border-radius:999px;
         border:1px solid var(--line); color:var(--muted); white-space:nowrap; }
.badge.candidate { color:var(--accent); border-color:#7dd3fc; background:#f0f9ff; }
.badge.direct { color:#374151; border-color:#d1d5db; background:#f9fafb; }
.badge.human { color:var(--reject); border-color:#fca5a5; background:#fef2f2; }
.badge.text { color:var(--uncertain); border-color:#c4b5fd; background:#f5f3ff; }
.badge.association { color:#0369a1; border-color:#7dd3fc; background:#f0f9ff; }
.badge.PENDING { color:var(--pending); border-color:#fcd34d; background:#fffbeb; }
.badge.ACCEPT { color:var(--accept); border-color:#86efac; background:#f0fdf4; }
.badge.REJECT { color:var(--reject); border-color:#fca5a5; background:#fef2f2; }
.badge.UNCERTAIN { color:var(--uncertain); border-color:#c4b5fd; background:#f5f3ff; }
.selected-panel { border-top:1px solid var(--line); padding-top:10px; margin-top:8px; }
.selected-panel h2 { font-size:13px; margin:0 0 6px; }
.details { font-size:11.5px; color:var(--muted); }
.details h3 { font-size:12px; margin:0 0 4px; color:var(--ink); }
.details .badges { display:flex; gap:6px; flex-wrap:wrap; margin-bottom:5px; }
.details dl { display:grid; grid-template-columns:98px 1fr; gap:3px 8px; margin:6px 0; }
.details dt { color:#94a3b8; }
.details dd { margin:0; color:var(--ink); word-break:break-word; }
.details ul { margin:4px 0 6px 16px; padding:0; }
.details pre { margin:4px 0; padding:7px; background:#f8fafc; border:1px solid #eef2f6;
               border-radius:5px; font-size:10px; max-height:150px; overflow:auto; white-space:pre-wrap; }
.related { display:flex; gap:4px; flex-wrap:wrap; margin:4px 0; }
.related button { font:10px/1.2 ui-monospace, monospace; padding:2px 5px; }
.decision-row { display:flex; gap:6px; flex-wrap:wrap; margin-top:8px; }
.decision-row button.active { box-shadow:0 0 0 2px currentColor inset; }
.export-row { display:flex; gap:6px; align-items:center; flex-wrap:wrap; margin-top:10px;
              padding-top:9px; border-top:1px solid var(--line); }
.export-hint { font-size:10.5px; color:var(--muted); }
/* M1.12B grouped review: dashboard, feature queue, feature detail, enlarged view. */
.dashboard { display:grid; grid-template-columns:repeat(auto-fit,minmax(108px,1fr)); gap:7px;
             margin-top:9px; }
.dash { background:#fff; border:1px solid var(--line); border-radius:7px; padding:6px 8px; }
.dash b { display:block; font-size:17px; line-height:1.15; color:var(--ink); }
.dash span { font-size:10px; color:var(--muted); }
.dash.attention { border-color:#fcd34d; background:#fffbeb; }
.dash.attention b { color:var(--pending); }
.dashnote { grid-column:1 / -1; margin:2px 0 0; font-size:10.5px; color:var(--muted); }
.tabs { display:flex; gap:6px; margin-bottom:8px; }
.tabs button { flex:1; }
.tabs button.active { background:var(--accent); border-color:var(--accent); color:#fff; }
.tab-pane { display:flex; flex-direction:column; min-height:0; }
.tab-pane.hidden { display:none; }
.queue-head { display:flex; justify-content:space-between; align-items:baseline;
              font-size:11px; color:var(--muted); padding:2px 0 6px; }
.feature-list { overflow:auto; flex:1; min-height:180px; max-height:300px;
                border-top:1px solid var(--line); }
.feature-row { display:grid; grid-template-columns:26px minmax(0,1fr) auto; gap:2px 7px;
               padding:7px; border-bottom:1px solid #eef2f6; cursor:pointer; font-size:11.5px; }
.feature-row:hover { background:#f8fafc; }
.feature-row.selected { background:#eff6ff; box-shadow:inset 3px 0 0 var(--accent); }
.feature-row .prio { font:10px/1.4 ui-monospace, SFMono-Regular, Menlo, monospace;
                     color:var(--muted); }
.feature-row .fid { font:11px/1.35 ui-monospace, SFMono-Regular, Menlo, monospace;
                    color:var(--ink); }
.feature-row .ftitle { color:var(--ink); overflow:hidden; text-overflow:ellipsis;
                       white-space:nowrap; }
.feature-row .fsub { color:var(--muted); font-size:10.5px; overflow:hidden;
                     text-overflow:ellipsis; white-space:nowrap; }
.feature-row .statuses { text-align:right; }
.badge.PARTIAL { color:var(--pending); border-color:#fcd34d; background:#fffbeb; }
.badge.MIXED { color:var(--uncertain); border-color:#c4b5fd; background:#f5f3ff; }
.badge.required { color:#0369a1; border-color:#7dd3fc; background:#f0f9ff; }
.badge.optional { color:#64748b; border-color:#e2e8f0; background:#f8fafc; }
.feature-detail h2 { font-size:13px; margin:0 0 5px; }
.feature-detail h3 { font-size:12px; margin:0 0 5px; color:var(--ink); }
.feature-detail .badges { display:flex; gap:5px; flex-wrap:wrap; margin-bottom:5px; }
.feature-detail dl { display:grid; grid-template-columns:96px 1fr; gap:3px 8px; margin:6px 0; }
.feature-detail dt { color:#94a3b8; }
.feature-detail dd { margin:0; color:var(--ink); word-break:break-word; }
.feature-detail ul { margin:3px 0 6px 16px; padding:0; }
.member-list { border-top:1px solid var(--line); margin-top:7px; max-height:210px;
               overflow:auto; }
.member-row { display:grid; grid-template-columns:minmax(0,1fr) auto; gap:2px 5px;
              padding:5px 2px; border-bottom:1px solid #eef2f6; font-size:11px;
              cursor:pointer; }
.member-row:hover { background:#f8fafc; }
.member-row .mid { font:10.5px/1.3 ui-monospace, SFMono-Regular, Menlo, monospace; }
.member-row .mtype { color:var(--muted); font-size:10px; overflow:hidden;
                     text-overflow:ellipsis; white-space:nowrap; }
.member-actions { display:flex; gap:3px; align-items:center; }
.member-actions button { padding:1px 5px; font-size:10px; }
.member-actions button.on { box-shadow:0 0 0 2px currentColor inset; }
.selected-panel.hidden { display:none; }
.group-actions { display:flex; gap:5px; flex-wrap:wrap; align-items:center; margin-top:8px;
                 padding-top:8px; border-top:1px solid var(--line); }
.group-note { font-size:10px; color:var(--muted); margin-top:5px; }
.feature-view { grid-column:1 / -1; order:-1; }
.feature-view.hidden { display:none; }
.feature-view .view-viewport { height:42vh; min-height:280px; }
.legend { display:flex; gap:9px; flex-wrap:wrap; font-size:10px; color:var(--muted); }
.legend i { display:inline-block; width:9px; height:9px; border-radius:2px; margin-right:3px;
            vertical-align:-1px; }
body.enhance .view-stage img { filter:contrast(1.16) brightness(1.02); }
/* Reviewed plate evidence — separate interpretation layer, no drawn geometry. */
.plate-jump { margin-top:8px; font-size:11.5px; }
.plate-jump a { color:var(--accent); text-decoration:none; }
.plate-jump a:hover { text-decoration:underline; }
.plate-evidence { margin:10px 14px 0; }
.plate-head { display:flex; gap:8px; flex-wrap:wrap; align-items:baseline; }
.plate-head b { font-size:13px; letter-spacing:.01em; }
.plate-note { margin:6px 0 8px; font-size:10.5px; color:var(--muted); }
.plate-grid { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:10px; }
.plate-grid figure { margin:0; border:1px solid var(--line); border-radius:7px;
                     overflow:hidden; background:#fff; }
.plate-grid img { display:block; width:100%; height:230px; object-fit:contain;
                  background:#fff; }
.plate-grid figcaption { padding:6px 8px; font-size:10.5px; color:var(--muted);
                         border-top:1px solid #eef2f6; min-height:34px; }
.plate-details { font-size:11.5px; color:var(--muted); margin-top:8px; }
.plate-details dl { display:grid; grid-template-columns:170px 1fr; gap:3px 8px;
                    margin:6px 0; }
.plate-details dt { color:#94a3b8; }
.plate-details dd { margin:0; color:var(--ink); word-break:break-word; }
.plate-details ul { margin:3px 0 6px 16px; }
.plate-actions { display:flex; gap:6px; flex-wrap:wrap; margin-top:7px; }
.plate-actions button { font-size:11px; }
.plate-entity { font:10.5px/1.2 ui-monospace, SFMono-Regular, Menlo, monospace; }
@media (max-width:900px) {
  .plate-grid { grid-template-columns:1fr; }
  .plate-grid img { height:190px; }
}
@media (max-width:1200px) {
  .workspace { grid-template-columns:1fr; }
  .views { grid-template-columns:1fr; }
  .view-viewport { height:55vh; }
  .panel { max-height:none; }
  .feature-list { max-height:none; }
}
</style>
</head>
<body>
<header>
  <h1>A007 left-joint source geometry — human review</h1>
  <div class="meta">Source ASSY.pdf page 7 (A007 rev 2) · SHA-256 __SOURCE_SHA__ · __ENTITY_COUNT__ entities · __FEATURE_COUNT__ review features · everything starts PENDING</div>
  <div class="summary" id="summary"></div>
  <div class="dashboard" id="dashboard"></div>
  <div class="plate-jump"><a href="#plateEvidence">Plate evidence — 032X/006X physical plate · HIGH confidence ↓</a></div>
</header>
<div class="notice"><b>Nothing is accepted automatically.</b> Every entity starts PENDING. Entities are grouped into __FEATURE_COUNT__ prioritised features. A feature decision is explicit, applies only to members still PENDING, and never overwrites an individual decision. Individual ACCEPT, REJECT or UNCERTAIN decisions still apply to one entity. Decisions are written to <code>decisions.json</code> only when you download it. The geometry register and the source PDF are read-only.</div>
<div class="workspace">
  <section class="card">
    <div class="visibility" id="visibility"></div>
    <div class="views">
      <section class="view-card">
        <div class="view-head"><b>MAIN DRAWING</b><span class="crop" id="mainCropLabel"></span><span class="coord" id="mainCoord"></span></div>
        <div class="view-toolbar">
          <label class="switch"><input type="checkbox" id="mainOverlayToggle"> Overlays</label>
          <button id="mainZoomOut" title="Zoom out">−</button>
          <button id="mainZoomIn" title="Zoom in">+</button>
          <button id="mainFit">Fit</button>
          <button id="mainReset">Reset</button>
          <span class="zoomlabel" id="mainZoomLabel">100%</span>
          <span class="hint">wheel to zoom · drag to pan</span>
        </div>
        <div class="view-viewport" id="mainViewport">
          <div class="view-stage" id="mainStage">
            <img id="mainImage" src="__LEFT_IMAGE__" alt="A007 left-joint main drawing crop" draggable="false">
          </div>
          <div class="overlay-layer" id="mainOverlays"></div>
        </div>
        <div class="view-foot" id="mainHint">Clean drawing. Overlays are off.</div>
      </section>
      <section class="view-card">
        <div class="view-head"><b>RIGHT JOINT · 100 REFERENCE</b><span class="crop" id="rightCropLabel"></span><span class="coord" id="rightCoord"></span></div>
        <div class="view-toolbar">
          <label class="switch"><input type="checkbox" id="rightOverlayToggle"> Overlays</label>
          <button id="rightZoomOut" title="Zoom out">−</button>
          <button id="rightZoomIn" title="Zoom in">+</button>
          <button id="rightFit">Fit</button>
          <button id="rightReset">Reset</button>
          <span class="zoomlabel" id="rightZoomLabel">100%</span>
          <span class="hint">wheel · drag</span>
        </div>
        <div class="view-viewport" id="rightViewport">
          <div class="view-stage" id="rightStage">
            <img id="rightImage" src="__RIGHT_IMAGE__" alt="A007 right-joint 100 reference crop" draggable="false">
          </div>
          <div class="overlay-layer" id="rightOverlays"></div>
        </div>
        <div class="view-foot" id="rightHint">Clean drawing. Overlays are off.</div>
      </section>
      <section class="view-card feature-view hidden" id="featureViewCard">
        <div class="view-head"><b>FEATURE DETAIL · ENLARGED</b><span class="crop" id="featureCropLabel">no feature selected</span><span class="coord" id="featureCoord"></span></div>
        <div class="view-toolbar">
          <label class="switch"><input type="checkbox" id="featureOverlayToggle"> Overlays</label>
          <button id="featureZoomOut" title="Zoom out">−</button>
          <button id="featureZoomIn" title="Zoom in">+</button>
          <button id="featureFit">Fit</button>
          <button id="featureReset">Reset</button>
          <span class="zoomlabel" id="featureZoomLabel">100%</span>
          <span class="hint">feature crop · wheel to zoom · drag to pan</span>
        </div>
        <div class="view-viewport" id="featureViewport">
          <div class="view-stage" id="featureStage">
            <img id="featureImage" src="__LEFT_IMAGE__" alt="A007 feature detail crop" draggable="false">
          </div>
          <div class="overlay-layer" id="featureOverlays"></div>
        </div>
        <div class="view-foot" id="featureHint">Select a feature to see its enlarged detail from the original source crop.</div>
      </section>
    </div>
  </section>
  <aside class="card panel">
    <div class="tabs" id="tabs">
      <button id="tabFeatures" class="active">Features <b>__FEATURE_COUNT__</b></button>
      <button id="tabEntities">Entities <b>__ENTITY_COUNT__</b></button>
    </div>
    <div class="tab-pane" id="featurePane">
      <div class="queue-head"><span><b>Prioritised review queue</b></span><span class="hint">P1 first · low-level last</span></div>
      <div class="feature-list" id="featureList"></div>
      <div class="selected-panel feature-detail" id="featurePanel">
        <h2>Selected feature</h2>
        <div class="details" id="featureDetails">Select a feature from the queue to review its members.</div>
      </div>
    </div>
    <div class="tab-pane hidden" id="entityPane">
      <div class="searchrow">
        <input id="search" placeholder="Search ID, type, text, evidence…">
        <button id="allFilters">All</button>
        <button id="noneFilters">None</button>
      </div>
      <div class="filters" id="filters"></div>
      <div class="list-head"><span id="listCount"></span><span id="filterSummary"></span></div>
      <div class="list" id="list"></div>
    </div>
    <div class="selected-panel" id="selectedPanel">
      <h2>Selected entity</h2>
      <div class="details" id="selectedDetails">Select one entity from the list or from an overlay.</div>
      <div class="decision-row" id="decisionRow">
        <button data-decision="ACCEPT" class="accept" disabled>ACCEPT</button>
        <button data-decision="REJECT" class="reject" disabled>REJECT</button>
        <button data-decision="UNCERTAIN" class="uncertain" disabled>UNCERTAIN</button>
        <button data-decision="PENDING" class="pending" disabled>PENDING</button>
        <button id="clearSelection" class="clear" disabled>Clear selection</button>
      </div>
    </div>
    <div class="export-row">
      <button id="download" class="primary">Download decisions.json</button>
      <button id="downloadFeatures">Download feature-groups.json</button>
      <button id="resetAll">Reset all decisions</button>
      <span class="export-hint" id="exportHint">All __ENTITY_COUNT__ entity decisions are exported with their feature memberships; unreviewed entities stay PENDING. No entity is accepted automatically.</span>
    </div>
  </aside>
</div>
<section class="card plate-evidence" id="plateEvidence">
  <div class="plate-head">
    <b>PLATE EVIDENCE · 032X / 006X LEFT JOINT</b>
    <span id="plateBadges"></span>
  </div>
  <p class="plate-note" id="plateNote">Reviewed interpretation over original source entities. The geometry register, classifications and coordinates are unchanged; this panel only links the evidence.</p>
  <div class="plate-grid">
    <figure>
      <img id="plateMainImage" src="__PLATE_MAIN_IMAGE__" alt="A007 032X/006X left-joint plate, main elevation crop" draggable="false">
      <figcaption><b>MAIN ELEVATION</b><br>Original source crop · plate geometry and B-B marks</figcaption>
    </figure>
    <figure>
      <img id="plateBBImage" src="__PLATE_BB_IMAGE__" alt="A007 SECTION B-B plate corroboration" draggable="false">
      <figcaption><b>SECTION B-B</b><br>Corroborating view · same plate shown in section</figcaption>
    </figure>
    <figure>
      <img id="plateAAImage" src="__PLATE_AA_IMAGE__" alt="A007 SECTION A-A comparative control" draggable="false">
      <figcaption><b>SECTION A-A · CONTROL</b><br>Right joint 035X/006X · no angled plate</figcaption>
    </figure>
  </div>
  <div class="plate-details" id="plateDetails"></div>
</section>
<script>
const SOURCE_SHA = "__SOURCE_SHA__";
const ENTITY_COUNT = __ENTITY_COUNT__;
const LEFT_CROP = __LEFT_CROP__;
const RIGHT_CROP = __RIGHT_CROP__;
const ENTITIES = __ENTITIES_JSON__;
const INITIAL = __INITIAL_JSON__;
const BY_ID = Object.fromEntries(ENTITIES.map(e => [e.entity_id, e]));
const FEATURES = __FEATURES_JSON__;
const FEATURE_BY_ID = Object.fromEntries(FEATURES.map(f => [f.feature_id, f]));
const PLATE = __PLATE_JSON__;
const STORE = "a007-left-joint-review-decisions-v3";
const GROUP_STORE = "a007-left-joint-group-decisions-v1";
const MAX_OVERLAYS = 120;

const CATEGORIES = [
  {key:"member_outline", label:"Horizontal & vertical member outlines", color:"#0b6e99"},
  {key:"flange_web", label:"Flange / web line candidates", color:"#0891b2"},
  {key:"plate", label:"Plate outlines", color:"#7c3aed"},
  {key:"hole", label:"Hole / bolt-mark candidates", color:"#b45309"},
  {key:"weld", label:"Weld leaders", color:"#be123c"},
  {key:"section", label:"Section lines & arrows", color:"#4d7c0f"},
  {key:"dimension", label:"Dimension lines", color:"#4338ca"},
  {key:"detail_circle", label:"Detail circles", color:"#a21caf"},
  {key:"small_mark", label:"Small filled marks", color:"#9a3412"},
  {key:"tag_leader", label:"Tag / leader candidates", color:"#64748b"},
  {key:"unclassified", label:"Unclassified paths", color:"#6b7280"},
  {key:"association", label:"Inferred associations", color:"#0369a1"},
  {key:"human", label:"Human-review issues", color:"#dc2626"},
  {key:"text", label:"Text observations", color:"#7e22ce"},
  {key:"direct", label:"Direct vector observations", color:"#374151"}
];
const CATEGORY_BY_KEY = Object.fromEntries(CATEGORIES.map(c => [c.key, c]));
const CATEGORY_ORDER = Object.fromEntries(CATEGORIES.map((c, i) => [c.key, i]));

const VISIBILITY = [
  {key:"member", label:"Member outlines"},
  {key:"plate", label:"Plate outlines"},
  {key:"hidden_centre", label:"Centre / hidden lines"},
  {key:"dimension", label:"Dimensions"},
  {key:"leaders", label:"Leaders & annotations"},
  {key:"text", label:"Text observations"},
  {key:"candidate", label:"Candidate geometry"}
];

function categoryFor(e) {
  const t = e.entity_type || "";
  const c = e.classification || "";
  if (c === "REQUIRES_HUMAN_REVIEW") return "human";
  if (t.endsWith("ASSOCIATION")) return "association";
  if (c === "TEXT_OBSERVATION") return "text";
  if (c === "DIRECT_VECTOR_OBSERVATION") return "direct";
  if (c === "NOT_CLASSIFIED") return "unclassified";
  switch (t) {
    case "HORIZONTAL_MEMBER_OUTLINE_CANDIDATE":
    case "VERTICAL_MEMBER_OUTLINE_CANDIDATE": return "member_outline";
    case "FLANGE_WEB_LINE_CANDIDATE": return "flange_web";
    case "PLATE_OUTLINE_CANDIDATE": return "plate";
    case "HOLE_OR_BOLT_MARK_CANDIDATE": return "hole";
    case "WELD_LEADER_CANDIDATE": return "weld";
    case "SECTION_LINE_CANDIDATE":
    case "SECTION_ARROW_CANDIDATE": return "section";
    case "DIMENSION_LINE_CANDIDATE": return "dimension";
    case "DETAIL_CIRCLE_CANDIDATE": return "detail_circle";
    case "SMALL_FILLED_MARK_CANDIDATE": return "small_mark";
    case "TAG_LEADER_CANDIDATE": return "tag_leader";
    default: return "unclassified";
  }
}
function hasDash(e) {
  return !!(e.line_style && Array.isArray(e.line_style.dash) && e.line_style.dash.length);
}
function visibilityGroupFor(e) {
  const cat = categoryFor(e);
  if (cat === "member_outline" || cat === "flange_web") return "member";
  if (cat === "plate") return "plate";
  if (cat === "dimension") return "dimension";
  if (cat === "weld" || cat === "tag_leader" || cat === "section") return "leaders";
  if (cat === "text") return "text";
  return null;
}
function overlayEligible(e) {
  if (!state.filters.has(categoryFor(e))) return false;
  if (e.classification === "CANDIDATE_GEOMETRY" && !state.visibility.has("candidate")) return false;
  const group = visibilityGroupFor(e);
  if (group && !state.visibility.has(group)) return false;
  if (hasDash(e) && !state.visibility.has("hidden_centre")) return false;
  return true;
}

function esc(value) {
  return String(value == null ? "" : value).replace(/[&<>"']/g, ch => (
    {"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"}[ch]));
}
let MEMORY = {};
let GROUP_MEMORY = {};
function decisions() {
  try { const raw = localStorage.getItem(STORE); if (raw) return JSON.parse(raw); }
  catch (e) {}
  return MEMORY;
}
function save(d) { MEMORY = d; try { localStorage.setItem(STORE, JSON.stringify(d)); } catch (e) {} }
function groupDecisions() {
  try { const raw = localStorage.getItem(GROUP_STORE); if (raw) return JSON.parse(raw); }
  catch (e) {}
  return GROUP_MEMORY;
}
function saveGroup(g) {
  GROUP_MEMORY = g;
  try { localStorage.setItem(GROUP_STORE, JSON.stringify(g)); } catch (e) {}
}
function statusOf(id) { return decisions()[id] || INITIAL[id] || "PENDING"; }
function counts() {
  const out = {total: ENTITIES.length, pending:0, accepted:0, rejected:0, uncertain:0};
  for (const e of ENTITIES) {
    const s = statusOf(e.entity_id);
    if (s === "ACCEPT") out.accepted++;
    else if (s === "REJECT") out.rejected++;
    else if (s === "UNCERTAIN") out.uncertain++;
    else out.pending++;
  }
  out.reviewed = out.total - out.pending;
  return out;
}

/* Feature state is DERIVED from member decisions; no feature decision is ever implied. */
function featureStatus(f) {
  const values = new Set();
  let decided = 0;
  for (const id of f.entity_ids) {
    const s = statusOf(id);
    if (s !== "PENDING") { decided++; values.add(s); }
  }
  if (decided === 0) return "PENDING";
  if (decided < f.entity_ids.length) return "PARTIAL";
  if (values.size === 1) return Array.from(values)[0];
  return "MIXED";
}
function featureCounts() {
  const out = {features:FEATURES.length, review_required:0, review_optional:0,
               reviewed:0, pending:0, partial:0, accepted:0, rejected:0,
               uncertain:0, mixed:0, unresolved_issues:0,
               entities_in_features:0, entities_pending:counts().pending};
  for (const f of FEATURES) {
    out.entities_in_features += f.entity_ids.length;
    if (f.review_required) out.review_required++; else out.review_optional++;
    if (f.feature_type === "HUMAN_REVIEW_ISSUE") out.unresolved_issues++;
    const status = featureStatus(f);
    const key = status.toLowerCase();
    if (key in out) out[key]++;
    if (f.review_required &&
        (status === "ACCEPT" || status === "REJECT" || status === "UNCERTAIN" ||
         status === "MIXED")) out.reviewed++;
  }
  return out;
}

const state = {
  selected:null,
  selectedFeature:null,
  tab:"features",
  filters:new Set(CATEGORIES.map(c => c.key)),
  visibility:new Set(VISIBILITY.map(v => v.key)),
  search:"",
  enhance:true,
  highlight:true,
  plateHighlight:false
};

const VIEWS = {
  main: {key:"main", crop:LEFT_CROP, state:{scale:1, tx:0, ty:0, sw:0, sh:0, drag:null,
         overlays:false, fitted:false}},
  right: {key:"right", crop:RIGHT_CROP, state:{scale:1, tx:0, ty:0, sw:0, sh:0, drag:null,
          overlays:false, fitted:false}},
  feature: {key:"feature", crop:LEFT_CROP, state:{scale:1, tx:0, ty:0, sw:0, sh:0,
            drag:null, overlays:false, fitted:false}, pendingFocus:null}
};
function viewEls(v) {
  const p = v.key;
  return {
    viewport: document.getElementById(p + "Viewport"),
    stage: document.getElementById(p + "Stage"),
    image: document.getElementById(p + "Image"),
    overlays: document.getElementById(p + "Overlays"),
    toggle: document.getElementById(p + "OverlayToggle"),
    zoomLabel: document.getElementById(p + "ZoomLabel"),
    coord: document.getElementById(p + "Coord"),
    hint: document.getElementById(p + "Hint")
  };
}
function setCropLabel(v) {
  const p = v.key, c = v.crop;
  document.getElementById(p + "CropLabel").textContent =
    "display " + c[0] + ".." + c[2] + " × " + c[1] + ".." + c[3] + " pt";
}

function renderSummary() {
  const c = counts();
  document.getElementById("summary").innerHTML =
    '<span class="chip"><b>' + c.total + '</b> total</span>' +
    '<span class="chip"><b>' + c.reviewed + '</b> reviewed</span>' +
    '<span class="chip pending"><b>' + c.pending + '</b> pending</span>' +
    '<span class="chip accept"><b>' + c.accepted + '</b> accepted</span>' +
    '<span class="chip reject"><b>' + c.rejected + '</b> rejected</span>' +
    '<span class="chip uncertain"><b>' + c.uncertain + '</b> uncertain</span>';
  renderDashboard();
}

function renderDashboard() {
  const c = featureCounts();
  const cards = [
    ["features", c.features, "candidate features", ""],
    ["review_required", c.review_required, "requiring review", "attention"],
    ["reviewed", c.reviewed, "features reviewed", ""],
    ["accepted", c.accepted, "accepted features", ""],
    ["rejected", c.rejected, "rejected features", ""],
    ["uncertain", c.uncertain, "uncertain features", ""],
    ["entities_pending", c.entities_pending, "entities still pending", "attention"],
    ["unresolved_issues", c.unresolved_issues, "unresolved engineering issues", "attention"]
  ];
  document.getElementById("dashboard").innerHTML =
    cards.map(card => '<div class="dash ' + card[3] + '"><b data-dash="' + card[0] + '">' +
      card[1] + '</b><span>' + esc(card[2]) + '</span></div>').join("") +
    '<p class="dashnote">' + ENTITY_COUNT + ' extracted entities are grouped into ' +
    c.features + ' candidate features; ' + c.review_required + ' require review and ' +
    c.review_optional + ' are low-level observations where review is optional. ' +
    ENTITY_COUNT + ' entities do not mean ' + ENTITY_COUNT + ' independent human decisions.</p>';
}

function renderPlateEvidence() {
  const host = document.getElementById("plateDetails");
  const badges = document.getElementById("plateBadges");
  const note = document.getElementById("plateNote");
  if (!host || !PLATE || !PLATE.plate_geometry) return;
  const physical = PLATE.physical_classification || {};
  const functional = PLATE.functional_interpretation || {};
  const candidate = PLATE.material_list_candidate || {};
  const geo = PLATE.plate_geometry;
  if (badges) {
    badges.innerHTML =
      '<span class="badge required">' + esc(physical.value || "PHYSICAL_PLATE") +
      '</span> <span class="badge accept">confidence ' +
      esc(physical.confidence || "HIGH") + '</span> ' +
      '<span class="badge uncertain">' +
      esc(functional.value || "PROBABLE_GUSSET_OR_CONNECTION_PLATE") + ' · ' +
      esc(functional.status || "PROBABLE_NOT_CONFIRMED") + '</span> ' +
      '<span class="badge optional">' + esc(candidate.mark || "PL027") + ' · ' +
      esc(candidate.status || "LOW_CONFIDENCE_CONDITIONAL_ONLY") + '</span>';
  }
  if (note) {
    note.textContent = PLATE.source_verified
      ? "Reviewed interpretation over original source entities; the source PDF was re-verified. The geometry register, classifications and coordinates are unchanged; no geometry is invented or closed."
      : "Reviewed interpretation over original source entities. The geometry register, classifications and coordinates are unchanged; no geometry is invented or closed.";
  }
  const views = (PLATE.corroborating_views || []).map(v =>
    '<div><b>' + esc(v.view) + '</b> · ' +
    esc(v.title_text || "main elevation") + ' · display ' +
    esc((v.display_bbox_pt || []).join(", ")) + ' pt · ops ' +
    esc((v.operator_ranges || []).map(r => r.join("–")).join(", ")) +
    (v.entity_ids && v.entity_ids.length ? ' · entity IDs ' + esc(v.entity_ids.join(", ")) : '') +
    '</div>').join("");
  const control = PLATE.control_view || {};
  const controlText = esc(control.view || "SECTION_A_A") + ' · plate present: ' +
    esc(String(control.plate_present)) + ' · ' +
    esc((control.notes || []).join(" · "));
  const unresolved = (PLATE.unresolved || []).map(item =>
    '<li>' + esc(item) + '</li>').join("");
  const entities = (geo.entities || []).map(e =>
    '<button class="plate-entity" data-plate-entity="' + esc(e.entity_id) +
    '" title="original classification: ' + esc(e.original_classification) +
    ' · ops ' + esc((e.operator_ranges || []).map(r => r.join("–")).join(", ")) +
    '">' + esc(e.entity_id) + '</button>').join(" ");
  const partial = (geo.partially_contributing_entities || []).map(p =>
    esc(p.entity_id) + ' ranges ' +
    esc((p.contributing_operator_ranges || []).map(r => r.join("–")).join(", ")) +
    ' — entity also contains unrelated strokes; not wholly plate').join("<br>");
  const marks = (geo.associated_marks || []).map(m =>
    esc(m.entity_id) + ' (' + esc(m.role) + ')').join(", ");
  const excluded = PLATE.excluded_from_plate || {};
  const arrows = (excluded.section_arrow_entity_ids || []).map(esc).join(", ");
  const otherArrowCandidates = (excluded.other_section_arrow_candidates || [])
    .map(item => esc(item.entity_id)).join(", ");
  host.innerHTML =
    '<dl>' +
    '<dt>Feature</dt><dd>' + esc(PLATE.feature_id) + '</dd>' +
    '<dt>Physical classification</dt><dd><b>' + esc(physical.value) + '</b> — ' +
    esc(physical.confidence) + '<br><span class="hint">' +
    esc((physical.basis || []).join(" · ")) + '</span></dd>' +
    '<dt>Functional interpretation</dt><dd><b>' + esc(functional.value) + '</b> — ' +
    esc(functional.status) + '<br><span class="hint">' + esc(functional.note) +
    '</span></dd>' +
    '<dt>Material-list candidate</dt><dd><b>' + esc(candidate.mark) + ' ' +
    esc(candidate.description) + ' · qty ' + esc(candidate.qty) + '</b> — ' +
    esc(candidate.status) + '; confirmed: ' + esc(String(candidate.confirmed)) +
    '<br><span class="hint">' + esc(candidate.basis) + '</span></dd>' +
    '<dt>Corroborating views</dt><dd>' + views + '</dd>' +
    '<dt>Comparative control</dt><dd>' + controlText + '</dd>' +
    '<dt>Plate source entities</dt><dd>' + entities +
    '<br><span class="hint">Original entity IDs and classifications are preserved. ' +
    'The highlight draws only source-entity bounds; no edge is added or closed.</span></dd>' +
    '<dt>Partially contributing</dt><dd>' + (partial || "—") + '</dd>' +
    '<dt>Associated marks</dt><dd>' + (marks || "—") +
    ' — identity unresolved; not plate outline</dd>' +
    '<dt>Actual B-B arrows (excluded)</dt><dd>' + (arrows || "—") + '</dd>' +
    '<dt>Other arrow candidates</dt><dd>' + (otherArrowCandidates || "—") +
    ' — small marks, not actual arrows and not plate outline</dd>' +
    '<dt>Unresolved</dt><dd><ul>' + unresolved + '</ul></dd>' +
    '</dl>' +
    '<div class="plate-actions">' +
    '<button id="plateHighlight">Highlight plate source bounds</button>' +
    '<button id="plateClear">Clear plate highlight</button></div>';
}

function renderFeatureList() {
  const rows = FEATURES.slice().sort((a, b) =>
    a.priority - b.priority || a.feature_id.localeCompare(b.feature_id));
  document.getElementById("featureList").innerHTML = rows.map(f => {
    const status = featureStatus(f);
    const linked = f.linked_entity_ids.length ?
      ' · ' + f.linked_entity_ids.length + ' linked' : '';
    return '<div class="feature-row' +
      (state.selectedFeature === f.feature_id ? ' selected' : '') +
      '" data-feature="' + esc(f.feature_id) + '">' +
      '<div class="prio">P' + f.priority + '</div>' +
      '<div><div class="fid">' + esc(f.feature_id) + '</div>' +
      '<div class="ftitle">' + esc(f.title) + '</div>' +
      '<div class="fsub">' + esc(f.feature_type) + ' · ' + f.entity_ids.length +
      (f.entity_ids.length === 1 ? ' entity' : ' entities') + linked + '</div></div>' +
      '<div class="statuses"><span class="badge ' + status + '">' + status + '</span> ' +
      '<span class="badge ' + (f.review_required ? 'required' : 'optional') + '">' +
      (f.review_required ? 'review' : 'optional') + '</span></div></div>';
  }).join("");
}

function relatedFeatureButtons(ids) {
  if (!ids || !ids.length) return "";
  return '<div class="related">' + ids.map(id =>
    '<button data-related-feature="' + esc(id) + '">' + esc(id) + '</button>').join("") +
    '</div>';
}

function memberRow(id) {
  const e = BY_ID[id];
  if (!e) return '<div class="member-row"><div class="mid">' + esc(id) + '</div></div>';
  const status = statusOf(id);
  const buttons = ["ACCEPT", "REJECT", "UNCERTAIN", "PENDING"].map(value =>
    '<button data-member-decision="' + value + '" data-member="' + esc(id) +
    '" title="' + value + ' for ' + esc(id) + '" class="' + value.toLowerCase() +
    (status === value ? ' on' : '') + '">' + value[0] + '</button>').join("");
  return '<div class="member-row" data-member="' + esc(id) + '">' +
    '<div><div class="mid">' + esc(id) + '</div>' +
    '<div class="mtype">' + esc(e.entity_type) + ' · ' + esc(e.classification) + '</div></div>' +
    '<div class="member-actions">' + buttons +
    '<span class="badge ' + status + '">' + status + '</span></div></div>';
}

function renderFeatureDetail() {
  const host = document.getElementById("featureDetails");
  if (!state.selectedFeature || !FEATURE_BY_ID[state.selectedFeature]) {
    host.textContent = "Select a feature from the queue to review its members.";
    return;
  }
  const f = FEATURE_BY_ID[state.selectedFeature];
  const status = featureStatus(f);
  const recorded = groupDecisions()[f.feature_id];
  const bbox = f.display_bbox_pt ?
    f.display_bbox_pt.map(v => Number(v).toFixed(2)).join(", ") : "none";
  const questions = (f.outstanding_questions || []).map(q =>
    '<li>' + esc(q) + '</li>').join("");
  const linked = f.linked_entity_ids.length ? relatedButtons(f.linked_entity_ids) : "";
  host.innerHTML =
    '<div class="badges">' +
    '<span class="badge ' + (f.review_required ? 'required' : 'optional') + '">' +
    esc(f.feature_type) + '</span>' +
    '<span class="badge ' + status + '">' + status + '</span>' +
    '<span class="badge">P' + f.priority + '</span>' +
    '<span class="badge">confidence ' + esc(f.confidence) + '</span></div>' +
    '<h3>' + esc(f.feature_id) + ' <span class="hint">' + esc(f.title) + '</span></h3>' +
    '<dl>' +
    '<dt>Members</dt><dd>' + f.entity_ids.length + ' entities (owned by this feature)</dd>' +
    '<dt>Regions</dt><dd>' + esc((f.region_names || []).join(", ") || "—") + '</dd>' +
    '<dt>Display box</dt><dd>' + bbox + '</dd>' +
    '<dt>Rule</dt><dd>' + esc(f.rule_id) + ' — ' + esc(f.rule_text) + '</dd>' +
    '<dt>Evidence</dt><dd>' + esc(f.evidence) + '</dd></dl>' +
    (questions ? '<div><b>Outstanding questions</b><ul>' + questions + '</ul></div>' : "") +
    (linked ? '<div><b>Related source entity IDs (linked, not owned)</b>' + linked +
      '</div>' : "") +
    ((f.related_feature_ids || []).length ?
      '<div><b>Related features</b>' + relatedFeatureButtons(f.related_feature_ids) +
      '</div>' : "") +
    ((f.unresolved_issue_ids || []).length ?
      '<div><b>Unresolved issues</b>' + relatedFeatureButtons(f.unresolved_issue_ids) +
      '</div>' : "") +
    '<div class="group-actions">' +
    '<button data-group-decision="ACCEPT" class="accept">ACCEPT GROUP</button>' +
    '<button data-group-decision="REJECT" class="reject">REJECT GROUP</button>' +
    '<button data-group-decision="UNCERTAIN" class="uncertain">UNCERTAIN GROUP</button>' +
    '<button id="resetGroup">Reset group decision</button></div>' +
    '<div class="group-note" id="groupNote">' +
    (recorded ? 'Last group decision ' + esc(recorded.decision) + ': ' +
      recorded.applied_count + ' applied, ' + recorded.skipped_count +
      ' already decided and left untouched.' :
      'No group decision recorded. A group decision applies only to members still PENDING.') +
    '</div>' +
    '<div><b>Members — individual decisions</b></div>' +
    '<div class="member-list">' + f.entity_ids.map(memberRow).join("") + '</div>';
}

function renderFilters() {
  document.getElementById("filters").innerHTML = CATEGORIES.map(cat => {
    const n = ENTITIES.filter(e => categoryFor(e) === cat.key).length;
    return '<label class="filter"><input type="checkbox" data-cat="' + cat.key + '"' +
      (state.filters.has(cat.key) ? ' checked' : '') + '>' +
      '<span class="dot" style="--c:' + cat.color + '"></span>' +
      '<span class="name" title="' + esc(cat.label) + '">' + esc(cat.label) +
      '</span><span class="count">' + n + '</span></label>';
  }).join("");
}

function renderVisibility() {
  const countsBy = {};
  for (const v of VISIBILITY) countsBy[v.key] = 0;
  countsBy.hidden_centre = ENTITIES.filter(hasDash).length;
  countsBy.candidate = ENTITIES.filter(e => e.classification === "CANDIDATE_GEOMETRY").length;
  for (const e of ENTITIES) {
    const g = visibilityGroupFor(e);
    if (g) countsBy[g] = (countsBy[g] || 0) + 1;
  }
  const legend = ["member_outline", "plate", "hole", "weld", "section", "dimension",
                  "detail_circle"].map(key => {
    const cat = CATEGORY_BY_KEY[key];
    return '<span><i style="background:' + cat.color + '"></i>' + esc(cat.label) + '</span>';
  }).join("");
  document.getElementById("visibility").innerHTML =
    '<b>Overlay layers</b>' +
    '<span class="hint">source crop always shows the original; switches affect extracted overlays only</span>' +
    VISIBILITY.map(v =>
      '<label><input type="checkbox" data-vis="' + v.key + '"' +
      (state.visibility.has(v.key) ? ' checked' : '') + '>' +
      esc(v.label) + ' <span class="hint">(' + (countsBy[v.key] || 0) + ')</span></label>'
    ).join("") +
    '<label title="Off keeps the selected entity in the information panel and removes ' +
    'its outline from the drawing"><input type="checkbox" id="highlightToggle"' +
    (state.highlight ? ' checked' : '') + '> Selection highlight</label>' +
    '<label><input type="checkbox" id="enhanceToggle"' +
    (state.enhance ? ' checked' : '') + '> Enhance display</label>' +
    '<span class="hint">display-only contrast; the source PDF is unchanged and overlay ' +
    'colours are review aids, not source lineweights</span>' +
    '<span class="legend">' + legend + '</span>';
}

function visibleEntities() {
  const q = state.search.toLowerCase();
  return ENTITIES.filter(e => {
    if (!state.filters.has(categoryFor(e))) return false;
    if (!q) return true;
    const hay = [e.entity_id, e.entity_type, e.label, e.classification,
                 (e.associated_text || []).join(" "), e.evidence,
                 (e.notes || []).join(" ")].join(" ").toLowerCase();
    return hay.includes(q);
  }).sort((a, b) => {
    const ca = CATEGORY_ORDER[categoryFor(a)] ?? 99;
    const cb = CATEGORY_ORDER[categoryFor(b)] ?? 99;
    return ca === cb ? a.entity_id.localeCompare(b.entity_id) : ca - cb;
  });
}

function renderList() {
  const rows = visibleEntities();
  document.getElementById("listCount").textContent =
    rows.length + " of " + ENTITIES.length + " entities shown";
  document.getElementById("filterSummary").textContent =
    state.filters.size + "/" + CATEGORIES.length + " categories";
  const list = document.getElementById("list");
  if (!rows.length) {
    list.innerHTML = '<div class="details" style="padding:14px">No entities match. Use All or widen the search.</div>';
    return;
  }
  list.innerHTML = rows.map(e => {
    const status = statusOf(e.entity_id);
    const cls = e.classification === "CANDIDATE_GEOMETRY" ? "candidate" :
                e.classification === "REQUIRES_HUMAN_REVIEW" ? "human" :
                e.classification === "TEXT_OBSERVATION" ? "text" :
                e.classification === "INFERRED_ASSOCIATION" ? "association" : "direct";
    const sub = [e.entity_type, e.label].filter(Boolean).join(" · ");
    return '<div class="row' + (state.selected === e.entity_id ? ' selected' : '') +
      '" data-id="' + esc(e.entity_id) + '" id="row-' + esc(e.entity_id) + '">' +
      '<div><div class="id">' + esc(e.entity_id) + '</div><div class="sub">' + esc(sub) + '</div></div>' +
      '<div class="status"><span class="badge ' + cls + '">' + esc(e.classification) + '</span> ' +
      '<span class="badge ' + status + '">' + status + '</span></div></div>';
  }).join("");
}

function relatedButtons(ids) {
  if (!ids || !ids.length) return "";
  return '<div class="related">' + ids.map(id =>
    '<button data-related="' + esc(id) + '">' + esc(id) + '</button>').join("") + '</div>';
}

function renderSelected() {
  const host = document.getElementById("selectedDetails");
  const buttons = document.querySelectorAll("#decisionRow button[data-decision]");
  const clear = document.getElementById("clearSelection");
  const panel = document.getElementById("selectedPanel");
  if (panel) panel.classList.toggle("hidden", !state.selected);
  if (!state.selected || !BY_ID[state.selected]) {
    host.textContent = "Select one entity from the list or from an overlay.";
    buttons.forEach(b => b.disabled = true);
    if (clear) clear.disabled = true;
    return;
  }
  const e = BY_ID[state.selected];
  const status = statusOf(e.entity_id);
  const cat = CATEGORY_BY_KEY[categoryFor(e)] || {label:"Unclassified"};
  const locator = JSON.stringify(e.source_locator, null, 2);
  const notes = (e.notes || []).map(n => '<li>' + esc(n) + '</li>').join("");
  const bbox = (e.display_bbox_pt || []).map(v => Number(v).toFixed(2)).join(", ") || "none";
  const cbox = (e.content_bbox_pt || []).map(v => Number(v).toFixed(2)).join(", ") || "none";
  host.innerHTML =
    '<div class="badges"><span class="badge ' + (e.classification === "REQUIRES_HUMAN_REVIEW" ? "human" : "candidate") + '">' + esc(e.classification) + '</span> ' +
    '<span class="badge ' + status + '">' + status + '</span> ' +
    '<span class="badge">confidence ' + esc(e.confidence) + '</span></div>' +
    '<h3>' + esc(e.entity_id) + '</h3>' +
    '<dl>' +
    '<dt>Type</dt><dd>' + esc(e.entity_type) + '</dd>' +
    '<dt>Classification</dt><dd>' + esc(e.classification) + '</dd>' +
    '<dt>Category</dt><dd>' + esc(cat.label) + '</dd>' +
    '<dt>Candidate</dt><dd>' + esc(e.candidate_type || "—") + '</dd>' +
    '<dt>Label</dt><dd>' + esc(e.label || "—") + '</dd>' +
    '<dt>Text</dt><dd>' + esc((e.associated_text || []).join(" | ") || "—") + '</dd>' +
    '<dt>Display bbox</dt><dd>' + bbox + '</dd>' +
    '<dt>Content bbox</dt><dd>' + cbox + '</dd>' +
    '<dt>Evidence</dt><dd>' + esc(e.evidence || "—") + '</dd>' +
    '<dt>Confidence</dt><dd>' + esc(e.confidence) + '</dd>' +
    '</dl>' +
    (notes ? '<div><b>Notes</b><ul>' + notes + '</ul></div>' : '') +
    (e.related_entity_ids && e.related_entity_ids.length ?
      '<div><b>Related entities</b>' + relatedButtons(e.related_entity_ids) + '</div>' : '') +
    '<details><summary>Source locator</summary><pre>' + esc(locator) + '</pre></details>' +
    (!e.display_bbox_pt ? '<p class="hint">This entity has no geometry of its own (association or issue); nothing is highlighted on the drawing.</p>' : '');
  buttons.forEach(b => {
    b.disabled = false;
    b.classList.toggle("active", b.dataset.decision === status);
  });
  if (clear) clear.disabled = false;
}

function addBox(v, e, selected) {
  if (!e.display_bbox_pt) return false;
  const b = e.display_bbox_pt, c = v.crop;
  // An observed straight line has zero height (or width). It is still on the drawing,
  // so degenerate intersections are drawn with the minimum screen size below rather than
  // being silently dropped.
  const x0 = Math.max(b[0], c[0]), y0 = Math.max(b[1], c[1]);
  const x1 = Math.min(b[2], c[2]), y1 = Math.min(b[3], c[3]);
  if (x1 < x0 - 1e-6 || y1 < y0 - 1e-6) return false;
  const cat = CATEGORY_BY_KEY[categoryFor(e)] || {color:"#0b6e99"};
  const box = document.createElement("div");
  box.className = "box" + (selected ? " selected" : "");
  box.style.setProperty("--cat", cat.color);
  box._bbox = [x0, y0, x1, y1];
  box.dataset.id = e.entity_id;
  box.dataset.classification = e.classification;
  box.dataset.category = categoryFor(e);
  box.title = e.entity_id + " · " + e.entity_type + " · " + e.classification;
  // No text node is ever added to the canvas. The identifier, classification and
  // evidence live in the information panel, outside the zoomed drawing.
  v.overlays.appendChild(box);
  return true;
}
function positionBoxes(v) {
  const els = viewEls(v), s = v.state, c = v.crop;
  if (!s.sw || !s.sh || !els.overlays) return;
  const pxX = s.sw / (c[2] - c[0]);
  const pxY = s.sh / (c[3] - c[1]);
  for (const box of els.overlays.children) {
    const b = box._bbox;
    if (!b) continue;
    box.style.left = (s.tx + (b[0] - c[0]) * pxX * s.scale) + "px";
    box.style.top = (s.ty + (b[1] - c[1]) * pxY * s.scale) + "px";
    box.style.width = Math.max((b[2] - b[0]) * pxX * s.scale, 1.5) + "px";
    box.style.height = Math.max((b[3] - b[1]) * pxY * s.scale, 1.5) + "px";
  }
}
function renderOverlays() {
  for (const v of [VIEWS.main, VIEWS.right, VIEWS.feature]) {
    const els = viewEls(v);
    els.overlays.innerHTML = "";
    if (state.selected && BY_ID[state.selected]) {
      const e = BY_ID[state.selected];
      if (!state.highlight) {
        els.hint.textContent = "Selection highlighting is off; " + e.entity_id +
          " remains in the information panel.";
        continue;
      }
      const hit = addBox(v, e, true);
      els.hint.textContent = hit
        ? "Selected entity only: " + e.entity_id + ". Clear the selection to return to the clean drawing."
        : "Selected entity is not in this crop.";
      continue;
    }
    if (state.plateHighlight) {
      const ids = (PLATE && PLATE.plate_geometry && PLATE.plate_geometry.entity_ids) || [];
      let count = 0;
      for (const id of ids) {
        const entity = BY_ID[id];
        if (entity && addBox(v, entity, false)) count++;
      }
      els.hint.textContent = count + " plate source-entity bound(s) shown. " +
        "These are original source coordinates; no geometry is drawn, closed or smoothed.";
      continue;
    }
    if (state.selectedFeature && FEATURE_BY_ID[state.selectedFeature]) {
      const f = FEATURE_BY_ID[state.selectedFeature];
      if (!state.highlight) {
        els.hint.textContent = "Selection highlighting is off; " + f.feature_id +
          " remains in the information panel.";
        continue;
      }
      const members = f.entity_ids.map(id => BY_ID[id]).filter(Boolean)
        .slice(0, MAX_OVERLAYS);
      let count = 0;
      for (const e of members) if (addBox(v, e, false)) count++;
      els.hint.textContent = count + " feature member overlay(s) shown for " +
        f.feature_id + ". Select one member to isolate it.";
      continue;
    }
    if (!v.state.overlays || v.key === "feature") {
      els.hint.textContent = v.key === "feature"
        ? "Select a feature to see its enlarged detail from the original source crop."
        : "Clean drawing. Overlays are off.";
      continue;
    }
    const filtered = ENTITIES.filter(e => overlayEligible(e) && e.display_bbox_pt);
    const shown = filtered.slice(0, MAX_OVERLAYS);
    let count = 0;
    for (const e of shown) if (addBox(v, e, false)) count++;
    els.hint.textContent = filtered.length > MAX_OVERLAYS
      ? "Showing " + MAX_OVERLAYS + " of " + filtered.length +
        " filtered overlays (no labels). Refine filters or select an entity."
      : "Showing " + filtered.length + " filtered overlay(s), no labels. Select an entity to isolate it.";
  }
  for (const v of [VIEWS.main, VIEWS.right, VIEWS.feature]) positionBoxes(v);
}

function render() {
  renderSummary();
  renderFilters();
  renderVisibility();
  renderPlateEvidence();
  renderFeatureList();
  renderFeatureDetail();
  renderList();
  renderSelected();
  renderOverlays();
  for (const v of [VIEWS.main, VIEWS.right, VIEWS.feature]) {
    const els = viewEls(v);
    if (els.toggle) els.toggle.checked = v.state.overlays;
  }
  document.body.classList.toggle("enhance", !!state.enhance);
}

function setTab(tab) {
  state.tab = tab;
  document.getElementById("tabFeatures").classList.toggle("active", tab === "features");
  document.getElementById("tabEntities").classList.toggle("active", tab === "entities");
  document.getElementById("featurePane").classList.toggle("hidden", tab !== "features");
  document.getElementById("entityPane").classList.toggle("hidden", tab !== "entities");
}

function selectEntity(id) {
  if (!BY_ID[id]) return;
  state.selected = id;
  try { history.replaceState(null, "", "#entity=" + encodeURIComponent(id)); } catch (e) {}
  render();
  const row = document.getElementById("row-" + id);
  if (row) row.scrollIntoView({block:"nearest"});
}
function clearSelection() {
  state.selected = null;
  try {
    history.replaceState(null, "", state.selectedFeature
      ? "#feature=" + encodeURIComponent(state.selectedFeature)
      : location.pathname + location.search);
  } catch (e) {}
  render();
}
function selectFeature(id) {
  if (!FEATURE_BY_ID[id]) return;
  state.selectedFeature = id;
  try { history.replaceState(null, "", "#feature=" + encodeURIComponent(id)); }
  catch (e) {}
  setTab("features");
  const card = document.getElementById("featureViewCard");
  const hasGeometry = !!(FEATURE_BY_ID[id].display_bbox_pt);
  if (card) card.classList.toggle("hidden", !hasGeometry);
  render();
  focusFeatureView(FEATURE_BY_ID[id]);
  const row = document.querySelector('.feature-row[data-feature="' + id + '"]');
  if (row) row.scrollIntoView({block:"nearest"});
}
function clearGroupProvenance(id) {
  const g = groupDecisions();
  let changed = false;
  for (const featureId of Object.keys(g)) {
    const record = g[featureId];
    const index = record.applied_entity_ids.indexOf(id);
    if (index >= 0) {
      record.applied_entity_ids.splice(index, 1);
      record.skipped_decided_entity_ids.push(id);
      record.applied_count = record.applied_entity_ids.length;
      record.skipped_count = record.skipped_decided_entity_ids.length;
      changed = true;
    }
  }
  if (changed) saveGroup(g);
}
function setDecision(value) {
  if (!state.selected) return;
  const d = decisions();
  d[state.selected] = value;
  clearGroupProvenance(state.selected);
  save(d);
  render();
}
function setEntityDecision(id, value) {
  if (!BY_ID[id]) return;
  state.selected = id;
  setDecision(value);
  const row = document.getElementById("row-" + id);
  if (row) row.scrollIntoView({block:"nearest"});
}
/* A group decision is explicit, applies only to members still PENDING and records which
   members it changed. It never overwrites an individual decision and accepts nothing by
   being rendered or by being a member of a reviewed feature. */
function applyGroupDecision(value, confirmed) {
  if (!confirmed) return null;
  const f = FEATURE_BY_ID[state.selectedFeature];
  if (!f) return null;
  const d = decisions();
  const applied = [];
  const skipped = [];
  for (const id of f.entity_ids) {
    if (statusOf(id) === "PENDING") {
      if (value === "PENDING") delete d[id]; else d[id] = value;
      applied.push(id);
    } else {
      skipped.push(id);
    }
  }
  save(d);
  const g = groupDecisions();
  if (value === "PENDING" || !applied.length) {
    if (value === "PENDING") delete g[f.feature_id];
  } else {
    g[f.feature_id] = {
      decision: value,
      applied_entity_ids: applied,
      skipped_decided_entity_ids: skipped,
      applied_count: applied.length,
      skipped_count: skipped.length
    };
  }
  saveGroup(g);
  render();
  return g[f.feature_id] || null;
}
function resetGroupDecision(confirmed) {
  if (!confirmed) return null;
  const f = FEATURE_BY_ID[state.selectedFeature];
  if (!f) return null;
  const g = groupDecisions();
  const record = g[f.feature_id];
  if (!record) return null;
  const d = decisions();
  for (const id of record.applied_entity_ids) {
    if (statusOf(id) === record.decision) delete d[id];
  }
  delete g[f.feature_id];
  save(d);
  saveGroup(g);
  render();
  return record;
}
function resetAll() {
  if (!confirm("Reset every decision to PENDING? This cannot be undone.")) return;
  save({});
  saveGroup({});
  render();
}
function buildDecisionsPayload() {
  const c = counts();
  const out = {
    source_pdf_sha256: SOURCE_SHA,
    page: 7,
    note: "Human review decisions; PENDING means not decided. No entity was accepted automatically.",
    summary: {total:c.total, reviewed:c.reviewed, pending:c.pending,
              accepted:c.accepted, rejected:c.rejected, uncertain:c.uncertain},
    decisions: {}
  };
  for (const e of ENTITIES) out.decisions[e.entity_id] = statusOf(e.entity_id);
  out.group_summary = featureCounts();
  out.features = FEATURES.map(f => ({
    feature_id: f.feature_id,
    feature_type: f.feature_type,
    title: f.title,
    priority: f.priority,
    review_required: f.review_required,
    rule_id: f.rule_id,
    entity_ids: f.entity_ids.slice(),
    linked_entity_ids: f.linked_entity_ids.slice(),
    derived_status: featureStatus(f),
    group_decision: groupDecisions()[f.feature_id] || null,
    member_decisions: Object.fromEntries(
      f.entity_ids.map(id => [id, statusOf(id)]))
  }));
  return out;
}
function downloadDecisions() {
  const out = buildDecisionsPayload();
  const blob = new Blob([JSON.stringify(out, null, 2)], {type:"application/json"});
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "decisions.json";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
function buildFeatureGroupsPayload() {
  return {
    schema: "steelspec-a007-feature-groups-1",
    source_pdf_sha256: SOURCE_SHA,
    page: 7,
    note: ("Feature groups over existing register entities. Grouping adds no geometry, " +
           "changes no classification and accepts nothing. PENDING means not decided."),
    summary: featureCounts(),
    group_decisions: groupDecisions(),
    features: FEATURES.map(f => ({
      feature_id: f.feature_id,
      feature_type: f.feature_type,
      title: f.title,
      priority: f.priority,
      review_required: f.review_required,
      rule_id: f.rule_id,
      rule_text: f.rule_text,
      entity_ids: f.entity_ids.slice(),
      linked_entity_ids: f.linked_entity_ids.slice(),
      display_bbox_pt: f.display_bbox_pt,
      derived_status: featureStatus(f),
      member_decisions: Object.fromEntries(
        f.entity_ids.map(id => [id, statusOf(id)]))
    }))
  };
}
function downloadFeatureGroups() {
  const out = buildFeatureGroupsPayload();
  const blob = new Blob([JSON.stringify(out, null, 2)], {type:"application/json"});
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "feature-groups.json";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

/* Per-view fit, zoom, pan and coordinate readout. */
function applyView(v) {
  const els = viewEls(v), s = v.state;
  els.stage.style.transform = "translate(" + s.tx + "px," + s.ty + "px) scale(" + s.scale + ")";
  els.zoomLabel.textContent = Math.round(s.scale * 100) + "%";
  positionBoxes(v);
}
function fitView(v, factor) {
  const els = viewEls(v), s = v.state;
  if (!els.image.naturalWidth || !els.image.naturalHeight) return;
  const vw = els.viewport.clientWidth, vh = els.viewport.clientHeight;
  const ratio = Math.min(vw / els.image.naturalWidth, vh / els.image.naturalHeight);
  s.sw = els.image.naturalWidth * ratio;
  s.sh = els.image.naturalHeight * ratio;
  els.stage.style.width = s.sw + "px";
  els.stage.style.height = s.sh + "px";
  s.scale = factor || 1;
  s.tx = (vw - s.sw * s.scale) / 2;
  s.ty = (vh - s.sh * s.scale) / 2;
  s.fitted = !factor || factor === 1;
  applyView(v);
}
function zoomView(v, factor, clientX, clientY) {
  const els = viewEls(v), s = v.state;
  const rect = els.viewport.getBoundingClientRect();
  const mx = clientX == null ? rect.width / 2 : clientX - rect.left;
  const my = clientY == null ? rect.height / 2 : clientY - rect.top;
  const next = Math.max(0.25, Math.min(8, s.scale * factor));
  const wx = (mx - s.tx) / s.scale;
  const wy = (my - s.ty) / s.scale;
  s.tx = mx - wx * next;
  s.ty = my - wy * next;
  s.scale = next;
  s.fitted = false;
  applyView(v);
}
function focusBox(v, box) {
  const els = viewEls(v), s = v.state;
  if (!els.image.naturalWidth) { v.pendingFocus = () => focusBox(v, box); return; }
  fitView(v, 1);
  const c = v.crop;
  const pxPerPt = s.sw / (c[2] - c[0]);
  const bw = Math.max(box[2] - box[0], 0.8);
  const bh = Math.max(box[3] - box[1], 0.8);
  const vw = els.viewport.clientWidth, vh = els.viewport.clientHeight;
  let scale = Math.min(vw / (bw * pxPerPt), vh / (bh * pxPerPt)) * 0.86;
  scale = Math.max(0.4, Math.min(scale, 16));
  const cx = (((box[0] + box[2]) / 2) - c[0]) * pxPerPt;
  const cy = (((box[1] + box[3]) / 2) - c[1]) * pxPerPt;
  s.scale = scale;
  s.tx = vw / 2 - cx * scale;
  s.ty = vh / 2 - cy * scale;
  s.fitted = false;
  applyView(v);
}
function featureCropFor(f) {
  const b = f.display_bbox_pt;
  if (!b) return null;
  const overlap = c => Math.max(0, Math.min(b[2], c[2]) - Math.max(b[0], c[0])) *
    Math.max(0, Math.min(b[3], c[3]) - Math.max(b[1], c[1]));
  const left = overlap(LEFT_CROP), right = overlap(RIGHT_CROP);
  return right > left ? {src:"right_reference.png", crop:RIGHT_CROP}
                      : {src:"left_joint.png", crop:LEFT_CROP};
}
function focusFeatureView(f) {
  const v = VIEWS.feature, els = viewEls(v);
  const target = featureCropFor(f);
  if (!target || !f.display_bbox_pt) {
    els.hint.textContent = "This feature has no geometry of its own; review its member " +
      "and linked entity IDs.";
    return;
  }
  const apply = () => {
    v.crop = target.crop;
    setCropLabel(v);
    document.getElementById("featureCropLabel").textContent =
      f.feature_id + " · display " + target.crop[0] + ".." + target.crop[2] +
      " × " + target.crop[1] + ".." + target.crop[3] + " pt";
    focusBox(v, f.display_bbox_pt);
    renderOverlays();
  };
  if (els.image.getAttribute("src") !== target.src) {
    v.pendingFocus = apply;
    els.image.src = target.src;
    if (els.image.complete) { v.pendingFocus = null; apply(); }
  } else {
    apply();
  }
}
function updateCoord(v, event) {
  const els = viewEls(v), s = v.state, c = v.crop;
  if (!s.sw || !s.sh) return;
  const rect = els.viewport.getBoundingClientRect();
  const mx = event.clientX - rect.left, my = event.clientY - rect.top;
  const u = (mx - s.tx) / s.scale / s.sw;
  const w = (my - s.ty) / s.scale / s.sh;
  if (u < 0 || u > 1 || w < 0 || w > 1) { els.coord.textContent = ""; return; }
  const x = c[0] + u * (c[2] - c[0]);
  const y = c[1] + w * (c[3] - c[1]);
  els.coord.textContent = "x " + x.toFixed(1) + " · y " + y.toFixed(1) + " pt";
}
function initViews() {
  for (const v of [VIEWS.main, VIEWS.right, VIEWS.feature]) {
    const els = viewEls(v);
    v.viewport = els.viewport; v.stage = els.stage; v.image = els.image;
    v.overlays = els.overlays;
    setCropLabel(v);
    const p = v.key;
    document.getElementById(p + "ZoomIn").onclick = () => zoomView(v, 1.25);
    document.getElementById(p + "ZoomOut").onclick = () => zoomView(v, 0.8);
    document.getElementById(p + "Fit").onclick = () => fitView(v);
    document.getElementById(p + "Reset").onclick = () => {
      const f = FEATURE_BY_ID[state.selectedFeature];
      if (v.key === "feature" && f) focusFeatureView(f); else fitView(v);
    };
    els.toggle.onchange = e => { v.state.overlays = e.target.checked; renderOverlays(); };
    els.viewport.addEventListener("wheel", e => {
      e.preventDefault();
      zoomView(v, Math.exp(-e.deltaY * 0.0015), e.clientX, e.clientY);
    }, {passive:false});
    els.viewport.addEventListener("pointerdown", e => {
      if (e.target.closest(".box")) return;
      v.state.drag = {x:e.clientX, y:e.clientY, tx:v.state.tx, ty:v.state.ty};
      els.viewport.classList.add("dragging");
      try { els.viewport.setPointerCapture(e.pointerId); } catch (err) {}
    });
    els.viewport.addEventListener("pointermove", e => {
      updateCoord(v, e);
      if (!v.state.drag) return;
      v.state.tx = v.state.drag.tx + (e.clientX - v.state.drag.x);
      v.state.ty = v.state.drag.ty + (e.clientY - v.state.drag.y);
      v.state.fitted = false;
      applyView(v);
    });
    const end = e => {
      v.state.drag = null;
      els.viewport.classList.remove("dragging");
      try { els.viewport.releasePointerCapture(e.pointerId); } catch (err) {}
    };
    els.viewport.addEventListener("pointerup", end);
    els.viewport.addEventListener("pointercancel", end);
    els.viewport.addEventListener("pointerleave", () => { els.coord.textContent = ""; });
    els.image.addEventListener("load", () => {
      if (v.pendingFocus) {
        const pending = v.pendingFocus;
        v.pendingFocus = null;
        pending();
      } else {
        fitView(v, v.key === "main" ? 1.2 : 1);
      }
    });
    if (els.image.complete) fitView(v, v.key === "main" ? 1.2 : 1);
  }
  window.addEventListener("resize", () => {
    for (const v of [VIEWS.main, VIEWS.right, VIEWS.feature]) {
      if (v.state.fitted) fitView(v);
    }
  });
}

document.getElementById("filters").addEventListener("change", e => {
  const key = e.target.dataset.cat;
  if (!key) return;
  if (e.target.checked) state.filters.add(key); else state.filters.delete(key);
  renderList(); renderOverlays();
});
document.getElementById("visibility").addEventListener("change", e => {
  if (e.target.id === "highlightToggle") {
    state.highlight = e.target.checked;
    renderOverlays();
    return;
  }
  if (e.target.id === "enhanceToggle") {
    state.enhance = e.target.checked;
    document.body.classList.toggle("enhance", state.enhance);
    return;
  }
  const key = e.target.dataset.vis;
  if (!key) return;
  if (e.target.checked) state.visibility.add(key); else state.visibility.delete(key);
  renderOverlays();
});
document.getElementById("tabFeatures").onclick = () => setTab("features");
document.getElementById("tabEntities").onclick = () => setTab("entities");
document.getElementById("featureList").addEventListener("click", e => {
  const row = e.target.closest(".feature-row");
  if (row && row.dataset.feature) selectFeature(row.dataset.feature);
});
document.getElementById("featurePanel").addEventListener("click", e => {
  const related = e.target.closest("[data-related-feature]");
  if (related) { selectFeature(related.dataset.relatedFeature); return; }
  const entityLink = e.target.closest("[data-related]");
  if (entityLink) { selectEntity(entityLink.dataset.related); return; }
  const groupButton = e.target.closest("button[data-group-decision]");
  if (groupButton) { confirmGroupDecision(groupButton.dataset.groupDecision); return; }
  if (e.target.closest("#resetGroup")) {
    if (confirm("Reset this group's recorded decision? Members changed only by the group " +
                "return to PENDING; individual decisions are kept.")) {
      resetGroupDecision(true);
    }
    return;
  }
  const memberButton = e.target.closest("button[data-member-decision]");
  if (memberButton) {
    setEntityDecision(memberButton.dataset.member, memberButton.dataset.memberDecision);
    return;
  }
  const memberRowEl = e.target.closest("[data-member]");
  if (memberRowEl && memberRowEl.dataset.member) {
    selectEntity(memberRowEl.dataset.member);
  }
});
document.getElementById("plateEvidence").addEventListener("click", e => {
  const entity = e.target.closest("[data-plate-entity]");
  if (entity) { selectEntity(entity.dataset.plateEntity); return; }
  if (e.target.closest("#plateHighlight")) {
    state.plateHighlight = true;
    renderOverlays();
    return;
  }
  if (e.target.closest("#plateClear")) {
    state.plateHighlight = false;
    renderOverlays();
    return;
  }
});
function confirmGroupDecision(value) {
  const f = FEATURE_BY_ID[state.selectedFeature];
  if (!f) return;
  const pending = f.entity_ids.filter(id => statusOf(id) === "PENDING").length;
  const decided = f.entity_ids.length - pending;
  const message = value + " for " + f.feature_id + "?\n\n" +
    pending + " PENDING member(s) will be recorded as " + value +
    " as an explicit group decision.\n" +
    decided + " already-decided member(s) will NOT be changed.\n\n" +
    "No entity is accepted automatically.";
  if (confirm(message)) applyGroupDecision(value, true);
}
document.getElementById("allFilters").onclick = () => {
  state.filters = new Set(CATEGORIES.map(c => c.key)); render();
};
document.getElementById("noneFilters").onclick = () => {
  state.filters = new Set(); render();
};
document.getElementById("search").addEventListener("input", e => {
  state.search = e.target.value; renderList();
});
document.getElementById("list").addEventListener("click", e => {
  const row = e.target.closest(".row");
  if (row && row.dataset.id) selectEntity(row.dataset.id);
});
document.getElementById("mainOverlays").addEventListener("click", e => {
  const box = e.target.closest(".box");
  if (box && box.dataset.id) selectEntity(box.dataset.id);
});
document.getElementById("rightOverlays").addEventListener("click", e => {
  const box = e.target.closest(".box");
  if (box && box.dataset.id) selectEntity(box.dataset.id);
});
document.getElementById("featureOverlays").addEventListener("click", e => {
  const box = e.target.closest(".box");
  if (box && box.dataset.id) selectEntity(box.dataset.id);
});
document.getElementById("selectedDetails").addEventListener("click", e => {
  const rel = e.target.closest("[data-related]");
  if (rel) selectEntity(rel.dataset.related);
});
document.getElementById("decisionRow").addEventListener("click", e => {
  const btn = e.target.closest("button[data-decision]");
  if (!btn || !state.selected) return;
  setDecision(btn.dataset.decision);
});
document.getElementById("clearSelection").onclick = clearSelection;
document.getElementById("download").onclick = downloadDecisions;
document.getElementById("downloadFeatures").onclick = downloadFeatureGroups;
document.getElementById("resetAll").onclick = resetAll;

renderFilters();
renderVisibility();
setTab("features");
render();
initViews();
(function () {
  const featureMatch = (location.hash || "").match(/^#feature=(.+)$/);
  if (featureMatch) {
    try { selectFeature(decodeURIComponent(featureMatch[1])); } catch (e) {}
    return;
  }
  const match = (location.hash || "").match(/^#entity=(.+)$/);
  if (match) {
    try { selectEntity(decodeURIComponent(match[1])); } catch (e) {}
  }
})();
</script>
</body>
</html>
'''


def _crop_image(source_pdf: str | Path, output_png: Path,
                box: tuple[float, float, float, float], dpi: int = 600) -> bool:
    """Render one crop of the source page with pdftoppm, if available."""
    if not shutil.which("pdftoppm"):
        return False
    x0, y0, x1, y1 = box
    scale = dpi / 72.0
    left = int(round(x0 * scale))
    top = int(round(y0 * scale))
    width = int(round((x1 - x0) * scale))
    height = int(round((y1 - y0) * scale))
    prefix = output_png.with_suffix("")
    result = subprocess.run(
        ["pdftoppm", "-f", str(SOURCE_PAGE_NUMBER), "-l", str(SOURCE_PAGE_NUMBER),
         "-r", str(dpi), "-png", "-singlefile", "-x", str(left), "-y", str(top),
         "-W", str(width), "-H", str(height), str(source_pdf), str(prefix)],
        capture_output=True, text=True)
    return result.returncode == 0 and output_png.exists()


def _write_readme(register: GeometryRegister, output: Path) -> None:
    counts = register.counts_by_classification
    (output / "README.txt").write_text(
        "A007 LEFT-JOINT SOURCE GEOMETRY — HUMAN REVIEW PACKAGE\n"
        "======================================================\n\n"
        f"Source: ASSY.pdf page {register.source_page_number}, SHA-256 "
        f"{register.source_pdf_sha256}\n"
        f"Register fingerprint: {register.fingerprint}\n"
        f"Entities: {len(register.entities)}\n\n"
        "Files:\n"
        "  index.html                 clean review UI (drawing first, overlays optional)\n"
        "  geometry_register.json     every entity, coordinates and source locator\n"
        "  decisions.template.json    all entities PENDING (unchanged by the UI)\n"
        "  left_joint.png             source crop (600 dpi)\n"
        "  right_reference.png        right-joint 100 reference crop (600 dpi)\n"
        "  plate_main.png             close crop of the 032X/006X plate evidence\n"
        "  section_bb.png             SECTION B-B corroboration crop\n"
        "  section_aa.png             SECTION A-A comparative-control crop\n"
        "  plate_interpretation.json  separate reviewed plate evidence layer\n\n"
        "Three views:\n"
        "  MAIN DRAWING      the left joint and connection detail, display 20..520 x\n"
        "                    200..550 pt; opened at 120% of fit (Fit shows the whole\n"
        "                    crop). Display-only contrast enhancement can be switched\n"
        "                    off; it never changes the source PDF and is not a claim\n"
        "                    about source lineweights.\n"
        "  RIGHT JOINT       the 100 reference, display 520..645 x 190..480 pt; the\n"
        "                    whole joint, 88/100 dimensions, A-A markers, 035X tag and\n"
        "                    2777 member are inside the crop.\n"
        "  FEATURE DETAIL    an enlarged crop of the selected feature's union bounding\n"
        "                    box, drawn from the same original source crop.\n\n"
        "Grouped review:\n"
        "  The 583 register entities are partitioned into candidate features under\n"
        "  recorded rules only: explicit unresolved matters, the register's recorded\n"
        "  associations, and each entity's recorded candidate type plus region or\n"
        "  observed orientation. No geometry is invented and no engineering meaning\n"
        "  is inferred from proximity. Low-level vector observations are grouped for\n"
        "  traceability and do not require individual review.\n"
        "  A feature decision is explicit. It applies only to members still PENDING,\n"
        "  never overwrites an individual decision, and records which members it\n"
        "  changed. Reset returns only those members to PENDING. No entity is\n"
        "  accepted, rejected or resolved automatically.\n\n"
        "Plate evidence:\n"
        "  The PLATE EVIDENCE panel below the drawing shows the 032X/006X left-joint\n"
        "  angled plate as a PHYSICAL_PLATE (HIGH confidence) with the main elevation,\n"
        "  SECTION B-B corroboration and SECTION A-A control. The register's own\n"
        "  SECTION_LINE_CANDIDATE labels are preserved and shown as the original\n"
        "  classifications; they are proximity candidates, not plate evidence.\n"
        "  Gusset/connection plate is a PROBABLE functional interpretation, not a\n"
        "  confirmed engineering designation. PL027 (180X6FL, qty 1) is a\n"
        "  LOW-CONFIDENCE CONDITIONAL material-list candidate only. The exact plate\n"
        "  mark, thickness, dimensions, weld specification and mating member remain\n"
        "  unresolved. The actual B-B arrows are separate entities and are excluded.\n"
        "  Highlighting plate source bounds draws only original source-entity bounds:\n"
        "  no edge is added, closed or smoothed.\n\n"
        "How to review:\n"
        "  1. Open index.html. The views open clean, fitted and centred; overlays are\n"
        "     off. Each view states its display-coordinate range.\n"
        "  2. Each view has Fit, Reset, +/−, mouse-wheel zoom and drag-to-pan. The\n"
        "     coordinate readout follows the pointer in source display points.\n"
        "  3. The Overlay layers switches independently hide/show member outlines,\n"
        "     plate outlines, centre/hidden lines, dimensions, leaders/annotations,\n"
        "     text observations and candidate geometry. The source crop itself always\n"
        "     shows the original drawing.\n"
        "  4. Use the category filters and search to find an entity.\n"
        "  5. Select an entity in the list or click its overlay. The selected geometry\n"
        "     gets a thin amber screen-space outline. No text is drawn on the canvas;\n"
        "     the entity ID, classification, candidate type, evidence and confidence\n"
        "     are shown in the Selected entity information panel.\n"
        "  6. Selection highlight in the overlay bar hides the outline and keeps the\n"
        "     selected entity in the information panel. Zooming or panning never\n"
        "     scales the outline thickness or adds text to the drawing.\n"
        "  7. Choose ACCEPT, REJECT or UNCERTAIN for the selected entity. PENDING is\n"
        "     the initial state; decisions can be changed before export.\n"
        "  8. Download decisions.json. Every entity is included; the summary reports\n"
        "     reviewed, pending, accepted, rejected and uncertain counts.\n\n"
        "No entity is accepted automatically. Overlays are off by default; when on,\n"
        "they show filtered shapes without labels. The canvas is always the original\n"
        "source crop. The geometry register and source PDF are read-only. No drawing\n"
        "is generated.\n\n"
        "Counts by classification:\n"
        + "\n".join(f"  {name}: {counts[name]}" for name in CLASSIFICATIONS)
        + "\n\nNo engineering or fabrication readiness is claimed.\n",
        encoding="utf-8")


def write_review_html(
    register: GeometryRegister,
    output_dir: str | Path,
    *,
    write_readme: bool = True,
    plate_interpretation: Any | None = None,
) -> Path:
    """Write only the review HTML (and optionally the README).

    This is the non-destructive path used to restyle an existing package: the supplied
    geometry_register.json and decisions.template.json are never rewritten. The plate
    interpretation is embedded as a separate reviewed evidence layer; it never edits the
    register.
    """
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    mapping = register.as_mapping()
    html_entities = [entity.as_mapping() for entity in register.entities]
    feature_payload = feature_groups_mapping(register)
    if plate_interpretation is not None:
        plate_payload = plate_interpretation.as_mapping()
    elif (output / "plate_interpretation.json").exists():
        # Restyling an existing package preserves the reviewed evidence layer.
        plate_payload = json.loads(
            (output / "plate_interpretation.json").read_text(encoding="utf-8"))
    else:
        from app.cad_engine import a007_plate_interpretation as plate_layer
        plate_payload = plate_layer.build_plate_interpretation(register).as_mapping()
    html = (_HTML_TEMPLATE
            .replace("__SOURCE_SHA__", register.source_pdf_sha256)
            .replace("__ENTITY_COUNT__", str(len(register.entities)))
            .replace("__FEATURE_COUNT__", str(feature_payload["summary"]["features"]))
            .replace("__FEATURES_JSON__", json.dumps(
                feature_payload["features"], ensure_ascii=False))
            .replace("__PLATE_JSON__", json.dumps(plate_payload, ensure_ascii=False))
            .replace("__PLATE_MAIN_IMAGE__", "plate_main.png")
            .replace("__PLATE_BB_IMAGE__", "section_bb.png")
            .replace("__PLATE_AA_IMAGE__", "section_aa.png")
            .replace("__LEFT_IMAGE__", "left_joint.png")
            .replace("__RIGHT_IMAGE__", "right_reference.png")
            .replace("__LEFT_CROP__", json.dumps(list(LEFT_JOINT_CROP_DISPLAY_BOX)))
            .replace("__RIGHT_CROP__", json.dumps(list(RIGHT_REFERENCE_CROP_DISPLAY_BOX)))
            .replace("__ENTITIES_JSON__", json.dumps(html_entities, ensure_ascii=False))
            .replace("__INITIAL_JSON__", json.dumps(
                mapping["review_template"], ensure_ascii=False)))
    (output / "index.html").write_text(html, encoding="utf-8")
    if write_readme:
        _write_readme(register, output)
    return output / "index.html"


def write_review_package(
    register: GeometryRegister,
    output_dir: str | Path,
    *,
    source_pdf: str | Path | None = None,
    dpi: int = 600,
) -> Path:
    """Write a fresh read-only review package. No drawing is generated."""
    from app.cad_engine import a007_plate_interpretation as plate_layer

    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    mapping = register.as_mapping()
    (output / "geometry_register.json").write_text(
        json.dumps(mapping, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (output / "decisions.template.json").write_text(json.dumps({
        "source_pdf_sha256": register.source_pdf_sha256,
        "page": register.source_page_number,
        "instructions": (
            "Review every entity against the source crop. Set each decision to ACCEPT, "
            "REJECT or UNCERTAIN. PENDING means not decided. No entity is accepted "
            "automatically."),
        "decisions": {entity.entity_id: REVIEW_PENDING for entity in register.entities},
    }, indent=2) + "\n", encoding="utf-8")
    plate_interpretation = plate_layer.build_plate_interpretation(
        register, source_pdf=source_pdf)
    (output / "plate_interpretation.json").write_text(
        json.dumps(plate_interpretation.as_mapping(), indent=2,
                   ensure_ascii=False) + "\n", encoding="utf-8")
    left_png = output / "left_joint.png"
    right_png = output / "right_reference.png"
    plate_main_png = output / "plate_main.png"
    section_bb_png = output / "section_bb.png"
    section_aa_png = output / "section_aa.png"
    if source_pdf is not None:
        _crop_image(source_pdf, left_png, LEFT_JOINT_CROP_DISPLAY_BOX, dpi)
        _crop_image(source_pdf, right_png, RIGHT_REFERENCE_CROP_DISPLAY_BOX, dpi)
        _crop_image(source_pdf, plate_main_png, PLATE_MAIN_CROP_DISPLAY_BOX, dpi)
        _crop_image(source_pdf, section_bb_png, PLATE_BB_CROP_DISPLAY_BOX, dpi)
        _crop_image(source_pdf, section_aa_png, PLATE_AA_CROP_DISPLAY_BOX, dpi)
    write_review_html(register, output, write_readme=False,
                      plate_interpretation=plate_interpretation)
    _write_readme(register, output)
    return output
