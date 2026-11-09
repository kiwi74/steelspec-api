"""M33 — design annotation and dimension-witness extraction engine.

WHAT THIS IS
============
A reusable engine for turning original design-drawing annotations and dimension witnesses
into structured evidence, then associating that evidence with members through the M30/M31/M32
models.

EXTRACTION ADAPTERS
===================
* ``extract_pdf_text_words`` — `pdftotext -bbox` text words with page coordinates.
* ``extract_svg_witness_lines`` — stroked PDF vector linework converted to page-coordinate
  horizontal/vertical witness/extension/dimension lines.
* ``adapt_structured_observations`` — the existing OCR/visual observations of the structural
  PDF (which has no text layer), kept as a separate extraction method with its own confidence.

ASSOCIATION RULES
=================
* Explicit member-to-grid statement -> FACT.
* Complete explicit dimension chain with an established member association -> DERIVED.
* Adjacent grid lines + a nearby member label -> INFERENCE only.
* Conflicting statements -> CONFLICTED; competing values remain visible.
* No supporting evidence -> NOT_ESTABLISHED.
* A plan-level grid chain is NOT a member length.
* Witness-line lengths are page geometry, NOT millimetres; they never become member lengths.

The engine is stdlib-only for its model and arithmetic.  The PDF adapters call the installed
poppler tools ``pdftotext`` and ``pdftocairo``; callers may also supply pre-extracted words/
lines, which is how the unit tests exercise the logic.
"""
from __future__ import annotations

import dataclasses
import html
import re
import subprocess
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from app.cad_engine.field_evidence_status import (
    CONFLICTED,
    DERIVED,
    ENGINEERING_APPROVAL_REQUIRED,
    FACT,
    INFERENCE,
    NOT_ESTABLISHED,
    UNRESOLVED,
    validate_status,
)

__all__ = [
    "ANNOTATION_SCHEMA",
    "TextWord",
    "Annotation",
    "WitnessLine",
    "DimensionChain",
    "MemberGridStatement",
    "AnnotationConflict",
    "AnnotationEvidenceSet",
    "extract_pdf_text_words",
    "extract_svg_witness_lines",
    "classify_text_annotations",
    "reconstruct_grid_chain",
    "detect_member_to_grid_statements",
    "adapt_structured_observations",
    "reconcile_annotations",
    "build_annotation_register",
    "build_witness_register",
    "build_chain_register",
    "build_conflict_register",
    "build_member_annotation_association",
    "member_annotations_for_mark",
]

ANNOTATION_SCHEMA = "steelspec-design-annotation-extraction-1"
_DIMENSION = re.compile(r"^\d{1,3}(?:,\d{3})*(?:\.\d+)?$")
_MEMBER_MARK = re.compile(r"^[A-Z]{1,2}\d{1,3}$")
_SECTION = re.compile(
    r"\b(?:\d{2,4}(?:UB|UC|PFC|SHS|RHS|RHJ|EA|FL)\d*|"
    r"\d+x\d+(?:x\d+)?\s+(?:SHS|RHS|RHJ))\b", re.IGNORECASE)
_DETAIL = re.compile(r"\b\d{1,3}/[A-Z]\d{2,4}\b")
_LEVEL = re.compile(
    r"\b(?:FFL|RL)\s*:?\s*\d+(?:\.\d+)?\b", re.IGNORECASE)
_MATRIX = re.compile(r"matrix\(([^)]+)\)")


@dataclasses.dataclass(frozen=True)
class TextWord:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def center(self) -> tuple[float, float]:
        return ((self.x0 + self.x1) / 2, (self.y0 + self.y1) / 2)

    def as_mapping(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class Annotation:
    annotation_id: str
    kind: str
    text: str
    value: Any
    member_mark: str | None
    grid_reference: str | None
    detail_reference: str | None
    level: str | None
    source: Mapping[str, Any] | None
    bbox: tuple[float, float, float, float] | None
    extraction_method: str
    confidence: str
    classification: str
    note: str | None = None

    def __post_init__(self) -> None:
        validate_status(self.classification)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "annotation_id": self.annotation_id,
            "kind": self.kind,
            "text": self.text,
            "value": self.value,
            "member_mark": self.member_mark,
            "grid_reference": self.grid_reference,
            "detail_reference": self.detail_reference,
            "level": self.level,
            "source": dict(self.source) if self.source else None,
            "bbox": list(self.bbox) if self.bbox else None,
            "extraction_method": self.extraction_method,
            "confidence": self.confidence,
            "classification": self.classification,
            "note": self.note,
        }


@dataclasses.dataclass(frozen=True)
class WitnessLine:
    witness_id: str
    orientation: str
    x0: float
    y0: float
    x1: float
    y1: float
    length: float
    source: Mapping[str, Any] | None
    classification: str = FACT
    note: str | None = None

    def as_mapping(self) -> dict[str, Any]:
        return {
            "witness_id": self.witness_id,
            "orientation": self.orientation,
            "x0": self.x0,
            "y0": self.y0,
            "x1": self.x1,
            "y1": self.y1,
            "length": self.length,
            "source": dict(self.source) if self.source else None,
            "classification": self.classification,
            "note": self.note,
        }


@dataclasses.dataclass(frozen=True)
class DimensionChain:
    chain_id: str
    axis: str
    grid_labels: tuple[str, ...]
    segments: tuple[Mapping[str, Any], ...]
    complete: bool
    total_mm: float | None
    member_mark: str | None
    source: Mapping[str, Any] | None
    calculation: str | None
    classification: str
    limitation: str | None
    witness_ids: tuple[str, ...] = ()

    def as_mapping(self) -> dict[str, Any]:
        return {
            "chain_id": self.chain_id,
            "axis": self.axis,
            "grid_labels": list(self.grid_labels),
            "segments": [dict(item) for item in self.segments],
            "complete": self.complete,
            "total_mm": self.total_mm,
            "member_mark": self.member_mark,
            "source": dict(self.source) if self.source else None,
            "calculation": self.calculation,
            "classification": self.classification,
            "limitation": self.limitation,
            "witness_ids": list(self.witness_ids),
        }


@dataclasses.dataclass(frozen=True)
class MemberGridStatement:
    member_mark: str
    status: str
    grid_reference: str | None
    source: Mapping[str, Any] | None
    evidence: str
    classification: str
    note: str | None = None

    def as_mapping(self) -> dict[str, Any]:
        return {
            "member_mark": self.member_mark,
            "status": self.status,
            "grid_reference": self.grid_reference,
            "source": dict(self.source) if self.source else None,
            "evidence": self.evidence,
            "classification": self.classification,
            "note": self.note,
        }


@dataclasses.dataclass(frozen=True)
class AnnotationConflict:
    conflict_id: str
    member_mark: str | None
    field: str
    values: tuple[Mapping[str, Any], ...]
    statement: str
    classification: str = CONFLICTED

    def as_mapping(self) -> dict[str, Any]:
        return {
            "conflict_id": self.conflict_id,
            "member_mark": self.member_mark,
            "field": self.field,
            "values": [dict(item) for item in self.values],
            "statement": self.statement,
            "classification": self.classification,
        }


@dataclasses.dataclass(frozen=True)
class AnnotationEvidenceSet:
    annotations: tuple[Annotation, ...]
    witnesses: tuple[WitnessLine, ...]
    chains: tuple[DimensionChain, ...]
    statements: tuple[MemberGridStatement, ...]
    conflicts: tuple[AnnotationConflict, ...]
    sources: tuple[Mapping[str, Any], ...]
    summary: Mapping[str, Any]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": ANNOTATION_SCHEMA,
            "annotation_count": len(self.annotations),
            "witness_count": len(self.witnesses),
            "chain_count": len(self.chains),
            "statement_count": len(self.statements),
            "conflict_count": len(self.conflicts),
            "summary": dict(self.summary),
            "annotations": [item.as_mapping() for item in self.annotations],
            "witnesses": [item.as_mapping() for item in self.witnesses],
            "chains": [item.as_mapping() for item in self.chains],
            "statements": [item.as_mapping() for item in self.statements],
            "conflicts": [item.as_mapping() for item in self.conflicts],
            "sources": [dict(item) for item in self.sources],
        }


# ======================================================================================
# PDF text adapter
# ======================================================================================
def extract_pdf_text_words(
    pdf_path: str | Path, page_number: int,
) -> tuple[TextWord, ...]:
    """Extract words with page coordinates using poppler's ``pdftotext -bbox``."""
    result = subprocess.run(
        ["pdftotext", "-bbox", "-f", str(page_number), "-l", str(page_number),
         str(pdf_path), "-"],
        capture_output=True, text=True, check=True)
    pattern = re.compile(
        r'<word xMin="([-\d.]+)" yMin="([-\d.]+)" '
        r'xMax="([-\d.]+)" yMax="([-\d.]+)"[^>]*>(.*?)</word>',
        re.DOTALL)
    words: list[TextWord] = []
    for match in pattern.finditer(result.stdout):
        text = html.unescape(match.group(5)).strip()
        if not text:
            continue
        words.append(TextWord(
            text=text,
            x0=float(match.group(1)), y0=float(match.group(2)),
            x1=float(match.group(3)), y1=float(match.group(4))))
    return tuple(words)


# ======================================================================================
# SVG witness-line adapter
# ======================================================================================
def _parse_transform(value: str | None) -> tuple[float, float, float, float, float, float]:
    match = _MATRIX.search(value or "")
    if not match:
        return (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    values = [float(item) for item in re.split(r"[,\s]+", match.group(1).strip())]
    return tuple(values[:6]) if len(values) >= 6 else (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _apply(
    matrix: tuple[float, float, float, float, float, float],
    x: float, y: float,
) -> tuple[float, float]:
    a, b, c, d, e, f = matrix
    return (a * x + c * y + e, b * x + d * y + f)


def _path_segments(path_data: str) -> tuple[tuple[float, float, float, float], ...]:
    tokens = re.findall(r"([MLml])\s*([-\d.]+)[,\s]+([-\d.]+)", path_data or "")
    points: list[tuple[float, float]] = []
    current: tuple[float, float] | None = None
    for command, raw_x, raw_y in tokens:
        x, y = float(raw_x), float(raw_y)
        if command in "Mm":
            if command == "m" and current is not None:
                x += current[0]
                y += current[1]
            current = (x, y)
            points.append(current)
        else:
            if command == "l" and current is not None:
                x += current[0]
                y += current[1]
            current = (x, y)
            points.append(current)
    return tuple(zip(points, points[1:]))


def extract_svg_witness_lines(
    svg_path: str | Path, *, source: Mapping[str, Any] | None = None,
    min_length_pt: float = 20.0, tolerance_pt: float = 0.8,
) -> tuple[WitnessLine, ...]:
    """Extract long horizontal/vertical stroked linework from a PDF-to-SVG page."""
    root = ET.parse(str(svg_path)).getroot()
    namespace = "{http://www.w3.org/2000/svg}"
    rows: dict[tuple[str, int, int, int, int], WitnessLine] = {}

    def add(x0: float, y0: float, x1: float, y1: float) -> None:
        dx, dy = abs(x1 - x0), abs(y1 - y0)
        if dx >= min_length_pt and dy <= tolerance_pt:
            orientation = "H"
            length = dx
            key = (orientation, round(min(x0, x1), 1), round(y0, 1),
                   round(max(x0, x1), 1), round(y1, 1))
        elif dy >= min_length_pt and dx <= tolerance_pt:
            orientation = "V"
            length = dy
            key = (orientation, round(x0, 1), round(min(y0, y1), 1),
                   round(x1, 1), round(max(y0, y1), 1))
        else:
            return
        if key in rows:
            return
        rows[key] = WitnessLine(
            witness_id=f"WIT-{len(rows) + 1:05d}",
            orientation=orientation,
            x0=round(x0, 2), y0=round(y0, 2),
            x1=round(x1, 2), y1=round(y1, 2),
            length=round(length, 2), source=source,
            classification=FACT,
            note=(
                "Stroked PDF vector linework; page-coordinate geometry, not a "
                "millimetre dimension."))

    for element in root.iter():
        if element.tag == namespace + "path":
            if not element.attrib.get("stroke") or element.attrib.get(
                    "fill") not in (None, "none"):
                continue
            matrix = _parse_transform(element.attrib.get("transform"))
            for (x0, y0), (x1, y1) in _path_segments(
                    element.attrib.get("d") or ""):
                ax0, ay0 = _apply(matrix, x0, y0)
                ax1, ay1 = _apply(matrix, x1, y1)
                add(ax0, ay0, ax1, ay1)
        elif element.tag == namespace + "line":
            try:
                x0 = float(element.attrib.get("x1", "0"))
                y0 = float(element.attrib.get("y1", "0"))
                x1 = float(element.attrib.get("x2", "0"))
                y1 = float(element.attrib.get("y2", "0"))
            except ValueError:
                continue
            add(x0, y0, x1, y1)
    return tuple(sorted(rows.values(), key=lambda item: item.witness_id))


# ======================================================================================
# Text classification
# ======================================================================================
def _source_for(
    source: Mapping[str, Any] | None, page_number: int | None = None,
) -> dict[str, Any] | None:
    if source is None:
        return None
    result = dict(source)
    if page_number is not None:
        result.setdefault("page_number", page_number)
    return result


def _line_groups(words: Sequence[TextWord]) -> list[list[TextWord]]:
    ordered = sorted(words, key=lambda item: ((item.y0 + item.y1) / 2, item.x0))
    groups: list[list[TextWord]] = []
    for word in ordered:
        center = (word.y0 + word.y1) / 2
        if groups:
            last = groups[-1]
            last_center = sum((item.y0 + item.y1) / 2 for item in last) / len(last)
            if abs(center - last_center) <= 2.5:
                last.append(word)
                continue
        groups.append([word])
    for group in groups:
        group.sort(key=lambda item: item.x0)
    return groups


def classify_text_annotations(
    words: Sequence[TextWord], *,
    member_marks: Iterable[str] = (),
    grid_labels: Iterable[str] = (),
    source: Mapping[str, Any] | None = None,
    page_number: int | None = None,
) -> tuple[Annotation, ...]:
    """Classify text words into annotation kinds without inventing associations."""
    marks = {str(item).strip().upper() for item in member_marks}
    grids = {str(item).strip().upper() for item in grid_labels}
    annotations: list[Annotation] = []
    counter = 0

    def add(
        kind: str, text: str, value: Any, *,
        member_mark: str | None = None, grid_reference: str | None = None,
        detail_reference: str | None = None, level: str | None = None,
        bbox: tuple[float, float, float, float] | None = None,
        classification: str = FACT, note: str | None = None,
    ) -> None:
        nonlocal counter
        counter += 1
        annotations.append(Annotation(
            annotation_id=f"ANN-{counter:05d}",
            kind=kind, text=text, value=value,
            member_mark=member_mark, grid_reference=grid_reference,
            detail_reference=detail_reference, level=level,
            source=_source_for(source, page_number), bbox=bbox,
            extraction_method="PDF_TEXT_LAYER_BBOX",
            confidence="HIGH", classification=classification, note=note))

    for group in _line_groups(words):
        line_text = " ".join(item.text for item in group)
        for word in group:
            text = word.text.strip()
            upper = text.upper()
            bbox = (word.x0, word.y0, word.x1, word.y1)
            if upper in grids and len(upper) == 1:
                add("GRID_LABEL", text, upper, grid_reference=upper, bbox=bbox)
            elif _MEMBER_MARK.match(upper) and upper in marks:
                add("MEMBER_MARK", text, upper, member_mark=upper, bbox=bbox)
            elif _DIMENSION.match(text.replace(" ", "")):
                value = float(text.replace(",", ""))
                add("DIMENSION", text, value, bbox=bbox)
            elif _SECTION.search(text):
                add("SECTION", text, _SECTION.search(text).group(0), bbox=bbox)
            elif _DETAIL.search(text):
                ref = _DETAIL.search(text).group(0)
                add("DETAIL_REFERENCE", text, ref, detail_reference=ref, bbox=bbox)
            elif _LEVEL.search(text):
                level = _LEVEL.search(text).group(0)
                add("LEVEL", text, level, level=level, bbox=bbox)
        # An explicit member-to-grid statement is only FACT when the line itself
        # contains a member mark, a grid reference and an explicit association word.
        marks_in_line = [
            item.upper() for item in line_text.upper().split()
            if _MEMBER_MARK.match(item) and item in marks]
        grids_in_line = [
            item for item in line_text.upper().split() if item in grids]
        if marks_in_line and grids_in_line and re.search(
                r"\b(ON|AT|BETWEEN|GRID|SPANS|ALONG)\b", line_text.upper()):
            add(
                "MEMBER_TO_GRID_STATEMENT", line_text,
                f"{marks_in_line[0]} {'-'.join(grids_in_line)}",
                member_mark=marks_in_line[0],
                grid_reference="-".join(grids_in_line),
                bbox=(
                    min(item.x0 for item in group),
                    min(item.y0 for item in group),
                    max(item.x1 for item in group),
                    max(item.y1 for item in group)),
                classification=FACT,
                note="Explicit printed member-to-grid statement.")
    return tuple(annotations)


# ======================================================================================
# Dimension chain reconstruction
# ======================================================================================
def _line_groups_for_kind(
    annotations: Sequence[Annotation], kind: str,
) -> list[list[Annotation]]:
    ordered = sorted(
        (item for item in annotations if item.kind == kind),
        key=lambda item: ((item.bbox or (0, 0, 0, 0))[1],
                          (item.bbox or (0, 0, 0, 0))[0]))
    groups: list[list[Annotation]] = []
    for item in ordered:
        y = (item.bbox or (0, 0, 0, 0))[1]
        if groups:
            last_y = sum(
                (other.bbox or (0, 0, 0, 0))[1] for other in groups[-1]
            ) / len(groups[-1])
            if abs(y - last_y) <= 5:
                groups[-1].append(item)
                continue
        groups.append([item])
    return groups


def reconstruct_grid_chain(
    annotations: Sequence[Annotation],
    witnesses: Sequence[WitnessLine],
    *,
    axis: str,
    expected_grids: Sequence[str],
    grid_model: Mapping[str, Any] | None = None,
    source: Mapping[str, Any] | None = None,
) -> DimensionChain | None:
    """Reconstruct a plan-level grid chain from printed labels, dimensions and witnesses."""
    expected = tuple(str(item).upper() for item in expected_grids)
    grid_groups = _line_groups_for_kind(annotations, "GRID_LABEL")
    best: list[Annotation] | None = None
    best_score = 0
    for group in grid_groups:
        values = [
            item.value for item in group
            if item.value in expected]
        score = 0
        for value in expected:
            if value in values:
                score += 1
        if score > best_score:
            best, best_score = group, score
    if best is None or best_score < len(expected) - 1:
        return None
    grids = sorted(
        (item for item in best if item.value in expected),
        key=lambda item: (item.bbox or (0, 0, 0, 0))[0])
    if tuple(item.value for item in grids) != expected:
        return None
    dimension_annotations = [
        item for item in annotations if item.kind == "DIMENSION"]
    dimension_row_y = (
        sum((item.bbox or (0, 0, 0, 0))[1] for item in grids) / len(grids))
    dimensions = [
        item for item in dimension_annotations
        if abs((item.bbox or (0, 0, 0, 0))[1] - dimension_row_y) <= 40]
    if len(dimensions) < len(expected) - 1:
        return None
    segments: list[dict[str, Any]] = []
    witness_ids: list[str] = []
    for left, right in zip(grids, grids[1:]):
        left_x = (left.bbox or (0, 0, 0, 0))[0]
        right_x = (right.bbox or (0, 0, 0, 0))[0]
        low, high = sorted((left_x, right_x))
        candidates = [
            item for item in dimensions
            if low - 4 <= ((item.bbox or (0, 0, 0, 0))[0]
                           + (item.bbox or (0, 0, 0, 0))[2]) / 2 <= high + 4]
        if not candidates:
            return None
        dimension = min(
            candidates,
            key=lambda item: abs(
                ((item.bbox or (0, 0, 0, 0))[0]
                 + (item.bbox or (0, 0, 0, 0))[2]) / 2
                - (low + high) / 2))
        witness = next(
            (line for line in witnesses
             if line.orientation == "H"
             and min(line.x0, line.x1) <= low + 6
             and max(line.x0, line.x1) >= high - 6
             and abs(line.y0 - ((left.bbox or (0, 0, 0, 0))[3])) <= 40), None)
        if witness is not None:
            witness_ids.append(witness.witness_id)
        page_length = None
        if witness is not None:
            page_length = round(witness.length, 2)
        segments.append({
            "from_grid": left.value,
            "to_grid": right.value,
            "value_mm": dimension.value,
            "dimension_annotation_id": dimension.annotation_id,
            "witness_id": witness.witness_id if witness else None,
            "page_length_pt": page_length,
        })
    total = sum(float(item["value_mm"]) for item in segments)
    complete = len(segments) == len(expected) - 1
    coordinate_span = None
    if isinstance(grid_model, Mapping):
        axes = grid_model.get("axes") or ()
        if axes and isinstance(axes[0], Mapping):
            coords = {
                item.get("grid"): item.get("coordinate_mm")
                for item in axes[0].get("grid_coordinates") or ()
                if isinstance(item, Mapping)}
            if expected[0] in coords and expected[-1] in coords:
                coordinate_span = abs(
                    float(coords[expected[-1]]) - float(coords[expected[0]]))
    if coordinate_span is not None and abs(coordinate_span - total) > 1:
        complete = False
    calculation = "; ".join(
        f"{item['from_grid']}-{item['to_grid']} {item['value_mm']:g} mm"
        for item in segments) + f"; total {total:g} mm"
    return DimensionChain(
        chain_id=f"CHAIN-{axis}",
        axis=axis,
        grid_labels=tuple(item.value for item in grids),
        segments=tuple(segments),
        complete=complete,
        total_mm=total,
        member_mark=None,
        source=_source_for(source),
        calculation=calculation,
        classification=FACT,
        limitation=(
            "Plan-level grid dimension chain. It is not a member length, and no "
            "member is assigned to it."),
        witness_ids=tuple(witness_ids))


# ======================================================================================
# Member-to-grid statements
# ======================================================================================
def detect_member_to_grid_statements(
    annotations: Sequence[Annotation], *,
    member_marks: Iterable[str],
    grid_labels: Iterable[str],
) -> tuple[MemberGridStatement, ...]:
    marks = {str(item).upper() for item in member_marks}
    grids = {str(item).upper() for item in grid_labels}
    statements: dict[str, list[Annotation]] = {}
    for item in annotations:
        if item.kind == "MEMBER_TO_GRID_STATEMENT" and item.member_mark in marks:
            statements.setdefault(item.member_mark, []).append(item)
    result: list[MemberGridStatement] = []
    for mark, items in sorted(statements.items()):
        references = sorted({
            str(item.grid_reference) for item in items if item.grid_reference})
        if len(references) == 1:
            result.append(MemberGridStatement(
                member_mark=mark, status="FOUND", grid_reference=references[0],
                source=items[0].source, evidence=items[0].text,
                classification=FACT,
                note="Explicit printed member-to-grid statement."))
        else:
            result.append(MemberGridStatement(
                member_mark=mark, status="CONFLICTED", grid_reference=None,
                source=items[0].source,
                evidence="; ".join(item.text for item in items),
                classification=CONFLICTED,
                note="Explicit member-to-grid statements disagree."))
    return tuple(result)


# ======================================================================================
# Structured OCR / visual observation adapter
# ======================================================================================
def adapt_structured_observations(
    *,
    spatial_observations: Sequence[Mapping[str, Any]] = (),
    location_observations: Sequence[Mapping[str, Any]] = (),
    detail_observations: Sequence[Mapping[str, Any]] = (),
    geometry_observations: Sequence[Mapping[str, Any]] = (),
    member_register_rows: Sequence[Mapping[str, Any]] = (),
    source_id: str | None = None,
) -> tuple[Annotation, ...]:
    """Turn the admitted OCR/visual observations into M33 annotations."""
    annotations: list[Annotation] = []
    counter = 0

    def add(
        kind: str, text: str, value: Any, *,
        member_mark: str | None = None, grid_reference: str | None = None,
        detail_reference: str | None = None, level: str | None = None,
        source: Mapping[str, Any] | None = None,
        bbox: tuple[float, float, float, float] | None = None,
        method: str = "PAGE_IMAGE_OCR_AND_VISUAL_VERIFICATION",
        confidence: str = "MEDIUM", classification: str = FACT,
        note: str | None = None,
    ) -> None:
        nonlocal counter
        counter += 1
        annotations.append(Annotation(
            annotation_id=f"OBS-{counter:05d}",
            kind=kind, text=text, value=value, member_mark=member_mark,
            grid_reference=grid_reference, detail_reference=detail_reference,
            level=level, source=_source_for(source), bbox=bbox,
            extraction_method=method, confidence=confidence,
            classification=classification, note=note))

    for item in spatial_observations:
        mark = item.get("mark")
        if not mark:
            continue
        add(
            "MEMBER_LABEL", str(mark), mark, member_mark=str(mark),
            grid_reference=item.get("grid_band"),
            source=item.get("source"),
            bbox=tuple(item.get("regions_px")[0][:2]) if item.get(
                "regions_px") else None,
            confidence=str(item.get("confidence") or "MEDIUM"),
            classification=(
                FACT if item.get("kind") == "SEARCH_RECORD" else INFERENCE),
            note=str(item.get("note") or ""))
        if item.get("adjacent_gridlines"):
            add(
                "GRID_ASSOCIATION_CANDIDATE",
                str(item.get("grid_band") or ""), item.get("grid_band"),
                member_mark=str(mark),
                grid_reference=item.get("grid_band"),
                source=item.get("source"),
                confidence=str(item.get("confidence") or "MEDIUM"),
                classification=INFERENCE,
                note=(
                    "Printed member label plus adjacent printed grid lines; "
                    "not a member-to-grid statement."))
        if item.get("graphical_direction"):
            add(
                "GRAPHICAL_DIRECTION", str(item["graphical_direction"]),
                item["graphical_direction"], member_mark=str(mark),
                source=item.get("source"),
                confidence=str(item.get("confidence") or "MEDIUM"),
                classification=INFERENCE,
                note="Drawing presentation only, not fabrication orientation.")

    for item in location_observations:
        mark = item.get("mark")
        if not mark:
            continue
        kind = str(item.get("kind") or "ANNOTATION")
        status = str(item.get("status") or "")
        directness = str(item.get("directness") or "")
        classification = (
            FACT if status == "OBSERVED" and directness in (
                "DIRECT", "DRAWING_ESTABLISHED") else
            CONFLICTED if status == "CONFLICTED" else
            INFERENCE if status == "AMBIGUOUS" or directness == "AMBIGUOUS" else
            NOT_ESTABLISHED)
        add(
            f"LOCATION_{kind}", str(item.get("evidence_text") or kind),
            item.get("detail_reference") or item.get("grid_reference") or kind,
            member_mark=str(mark),
            grid_reference=item.get("grid_reference"),
            detail_reference=item.get("detail_reference"),
            level=item.get("level_context"),
            source=item.get("source"),
            confidence=directness or "MEDIUM",
            classification=classification,
            note=str(item.get("note") or ""))

    for item in detail_observations:
        mark = item.get("mark")
        if not mark:
            continue
        status = str(item.get("status") or "")
        directness = str(item.get("directness") or "")
        classification = (
            FACT if status == "OBSERVED" and directness in (
                "DIRECT", "DRAWING_ESTABLISHED") else
            INFERENCE if status == "AMBIGUOUS" else NOT_ESTABLISHED)
        add(
            "DETAIL_CALLOUT", str(item.get("evidence_text") or ""),
            item.get("detail_reference"), member_mark=str(mark),
            detail_reference=item.get("detail_reference"),
            source=item.get("source"),
            confidence=directness or "MEDIUM",
            classification=classification,
            note=str(item.get("note") or ""))

    for item in geometry_observations:
        kind = str(item.get("kind") or "")
        if kind == "DIMENSION_CHAIN":
            add(
                "DIMENSION_CHAIN", str(item.get("evidence_text") or ""),
                {
                    "axis": item.get("axis"),
                    "segments_mm": list(item.get("segments_mm") or ()),
                    "complete": item.get("complete"),
                },
                source=item.get("source"),
                confidence="HIGH", classification=FACT,
                note=str(item.get("note") or ""))
        elif kind == "LEVEL_REFERENCE":
            add(
                "LEVEL", str(item.get("value") or ""), item.get("value"),
                level=item.get("value"), source=item.get("source"),
                confidence="HIGH", classification=FACT,
                note=str(item.get("note") or ""))

    for row in member_register_rows:
        mark = row.get("mark")
        if not mark:
            continue
        sections = row.get("sections") or ()
        if sections:
            add(
                "SECTION", str(sections[0]), sections[0],
                member_mark=str(mark), confidence="HIGH",
                classification=FACT,
                note="Admitted member schedule reading.")
        types = row.get("member_types") or ()
        if types:
            add(
                "MEMBER_TYPE", str(types[0]), types[0],
                member_mark=str(mark), confidence="HIGH",
                classification=FACT,
                note="Admitted member schedule reading.")
        for reference in row.get("grid_references") or ():
            add(
                "GRID_REFERENCE", str(reference), reference,
                member_mark=str(mark), grid_reference=str(reference),
                confidence="HIGH", classification=FACT,
                note="Printed grid reference in the member register.")
    return tuple(annotations)


# ======================================================================================
# Reconciliation
# ======================================================================================
def reconcile_annotations(
    annotations: Sequence[Annotation],
    *,
    structured_conflicts: Sequence[Mapping[str, Any]] = (),
) -> tuple[AnnotationConflict, ...]:
    conflicts: dict[tuple[str | None, str], list[Annotation]] = {}
    for item in annotations:
        if item.member_mark is None:
            continue
        if item.kind in ("SECTION", "GRID_REFERENCE",
                         "GRID_ASSOCIATION_CANDIDATE", "LEVEL"):
            key = (item.member_mark, item.kind)
            conflicts.setdefault(key, []).append(item)
    result: list[AnnotationConflict] = []
    for (mark, kind), items in sorted(
            conflicts.items(), key=lambda pair: (pair[0][0] or "", pair[0][1])):
        values: dict[str, list[Mapping[str, Any]]] = {}
        for item in items:
            value = str(item.value if item.value is not None else item.text)
            values.setdefault(value, []).append(item.source or {})
        if len(values) <= 1:
            continue
        result.append(AnnotationConflict(
            conflict_id=f"CONFLICT-{mark}-{kind}",
            member_mark=mark, field=kind,
            values=tuple(
                {"value": value, "sources": sources}
                for value, sources in sorted(values.items())),
            statement=(
                f"{mark}.{kind} has multiple printed values across the admitted "
                "sources; none is chosen."),
            classification=CONFLICTED))
    for item in structured_conflicts:
        mark = item.get("mark")
        field = str(item.get("field") or item.get("kind") or "EVIDENCE")
        values = item.get("values") or ()
        result.append(AnnotationConflict(
            conflict_id=str(
                item.get("conflict_id") or item.get("evidence_id") or
                f"CONFLICT-{mark}-{field}"),
            member_mark=str(mark) if mark else None,
            field=field,
            values=tuple(
                {"value": value, "sources": item.get("sources") or ()}
                for value in (values if isinstance(values, (list, tuple))
                              else [values])),
            statement=str(item.get("statement") or item.get("note") or
                          "Competing admitted evidence remains unresolved."),
            classification=CONFLICTED))
    return tuple(result)


# ======================================================================================
# Registers and member association
# ======================================================================================
def build_annotation_register(
    annotations: Sequence[Annotation], *,
    generated_on: str, sources: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    kinds = sorted({item.kind for item in annotations})
    return {
        "schema": ANNOTATION_SCHEMA,
        "generated_on": generated_on,
        "annotation_count": len(annotations),
        "kinds": kinds,
        "kind_counts": {
            kind: sum(1 for item in annotations if item.kind == kind)
            for kind in kinds},
        "annotations": [item.as_mapping() for item in annotations],
        "sources": [dict(item) for item in sources],
        "statement": (
            "Design annotation extraction. Every annotation retains its source, "
            "method, confidence and classification. No annotation is promoted "
            "without explicit supporting evidence."),
    }


def build_witness_register(
    witnesses: Sequence[WitnessLine], chains: Sequence[DimensionChain], *,
    generated_on: str,
) -> dict[str, Any]:
    return {
        "schema": "steelspec-dimension-witness-register-1",
        "generated_on": generated_on,
        "witness_count": len(witnesses),
        "chain_count": len(chains),
        "witnesses": [item.as_mapping() for item in witnesses],
        "chains": [item.as_mapping() for item in chains],
        "statement": (
            "Dimension-witness evidence. Line geometry is page-coordinate "
            "geometry, not a millimetre dimension. A chain is plan-level unless "
            "the source explicitly assigns it to a member."),
    }


def build_chain_register(
    chains: Sequence[DimensionChain], *, generated_on: str,
) -> dict[str, Any]:
    return {
        "schema": "steelspec-dimension-chain-register-1",
        "generated_on": generated_on,
        "chain_count": len(chains),
        "chains": [item.as_mapping() for item in chains],
    }


def build_conflict_register(
    conflicts: Sequence[AnnotationConflict], *, generated_on: str,
) -> dict[str, Any]:
    return {
        "schema": "steelspec-cross-drawing-reconciliation-register-1",
        "generated_on": generated_on,
        "conflict_count": len(conflicts),
        "conflicts": [item.as_mapping() for item in conflicts],
        "statement": (
            "Cross-drawing reconciliation. Competing evidence remains visible; "
            "no conflict is silently resolved."),
    }


def member_annotations_for_mark(
    annotations: Sequence[Annotation], mark: str,
) -> tuple[Annotation, ...]:
    return tuple(item for item in annotations if item.member_mark == mark)


def build_member_annotation_association(
    member_association: Any,
    *,
    annotations: Sequence[Annotation],
    statements: Sequence[MemberGridStatement],
    chains: Sequence[DimensionChain],
    conflicts: Sequence[AnnotationConflict],
) -> dict[str, Any]:
    """Combine the M32 field statuses with the M33 annotation/witness evidence.

    M33 may promote a field only when it has an explicit statement or a complete
    member-assigned chain.  Otherwise the M32 status is retained unchanged.
    """
    mark = member_association.source_mark
    own_annotations = member_annotations_for_mark(annotations, mark)
    own_statements = [item for item in statements if item.member_mark == mark]
    own_chains = [item for item in chains if item.member_mark == mark]
    own_conflicts = [item for item in conflicts if item.member_mark == mark]
    explicit_grid = [
        item for item in own_statements if item.classification == FACT]
    member_chain = [
        item for item in own_chains
        if item.complete and item.member_mark == mark]
    grid_status = member_association.grid_association.status
    grid_value = (
        member_association.grid_association.value
        if member_association.grid_association.established else None)
    if len({item.grid_reference for item in explicit_grid}) == 1:
        grid_status = FACT
        grid_value = explicit_grid[0].grid_reference
    elif len(explicit_grid) > 1:
        grid_status = CONFLICTED
        grid_value = None
    length_status = member_association.length.status
    length_value = member_association.length.value
    if member_chain:
        length_status = DERIVED
        length_value = member_chain[0].total_mm
    return {
        "member_id": member_association.member_id,
        "source_mark": mark,
        "section": member_association.section,
        "member_type": member_association.member_type,
        "m32": member_association.as_mapping(),
        "m33": {
            "annotation_count": len(own_annotations),
            "annotations": [item.as_mapping() for item in own_annotations],
            "explicit_member_to_grid_statements": [
                item.as_mapping() for item in own_statements],
            "member_assigned_dimension_chains": [
                item.as_mapping() for item in own_chains],
            "conflicts": [item.as_mapping() for item in own_conflicts],
            "grid_association_status": grid_status,
            "grid_reference": grid_value,
            "length_status": length_status,
            "length_mm": length_value,
            "start_position_status": member_association.start_position.status,
            "end_position_status": member_association.end_position.status,
            "grid_elevation_status": member_association.grid_elevation.status,
            "floor_level_context_status": (
                member_association.floor_level_context.status),
            "floor_level_context": member_association.floor_level_context.value,
            "member_top_level_status": member_association.member_top_level.status,
            "member_bottom_level_status": (
                member_association.member_bottom_level.status),
            "member_centreline_elevation_status": (
                member_association.member_centreline_elevation.status),
            "graphical_direction_status": (
                member_association.graphical_direction.status),
            "fabrication_orientation_status": (
                member_association.fabrication_orientation.status),
            "quantity_status": member_association.quantity.status,
            "detail_reference_status": (
                member_association.detail_reference.status),
            "detail_reference": member_association.detail_reference.value,
            "unresolved_fields": list(member_association.unresolved_fields),
        },
    }
