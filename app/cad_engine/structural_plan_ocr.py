"""M34 — structural plan OCR and leader/witness binding engine.

WHAT THIS IS
============
A reusable OCR and geometry-association engine for rasterised/vectorised structural drawings
that have no conventional PDF text layer.  It recovers:

* OCR words with page coordinates, confidence, PSM mode, alternatives and source;
* member marks, sections, dimensions, grid references, detail references, levels and revisions;
* horizontal/vertical dimension/witness/extension lines;
* diagonal leader candidates and arrowhead candidates;
* grid bubbles (using the admitted grid-bubble positions where available);
* detail bubbles and annotation-to-geometry candidates.

ASSOCIATION RULES
=================
* A member-to-grid association is FACT only when the printed OCR annotation explicitly names
  the member and the grid reference.
* A member length is DERIVED only when a complete dimension chain is explicitly assigned to
  the member.
* A leader/witness is a CANDIDATE unless the geometry and the text establish an unambiguous
  target.  Proximity is not a fact.
* OCR confidence is never engineering certainty; low-confidence readings retain alternatives.
* Unassociated vector linework remains unassociated.

The engine is evidence-recovery only.  It never invents a member length, position, elevation,
orientation, quantity or approval.
"""
from __future__ import annotations

import dataclasses
import json
import re
import subprocess
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from app.cad_engine.design_annotation_extraction import (
    Annotation,
    DimensionChain,
    TextWord,
    WitnessLine,
    classify_text_annotations,
    detect_member_to_grid_statements,
    extract_svg_witness_lines,
)
from app.cad_engine.field_evidence_status import (
    CONFLICTED,
    DERIVED,
    ENGINEERING_APPROVAL_REQUIRED,
    FACT,
    INFERENCE,
    NOT_ESTABLISHED,
    UNRESOLVED,
)

__all__ = [
    "OCR_SCHEMA",
    "OCRWord",
    "OCRPage",
    "GeometrySegment",
    "GridBubble",
    "DetailBubble",
    "MemberOCRAssociation",
    "OCREvidence",
    "render_page_png",
    "parse_tesseract_tsv",
    "ocr_page_image",
    "ocr_pdf_pages",
    "classify_ocr_words",
    "extract_svg_segments",
    "extract_page_geometry",
    "associate_member_evidence",
    "build_ocr_register",
    "build_geometry_register",
    "build_member_association_register",
    "hard_stop_determination",
]

OCR_SCHEMA = "steelspec-structural-plan-ocr-1"
_MATRIX = re.compile(r"matrix\(([^)]+)\)")
_SECTION = re.compile(
    r"\b(?:\d{2,4}(?:UB|UC|PFC|SHS|RHS|RHJ|EA|FL)\d*|"
    r"\d+x\d+(?:x\d+)?\s*(?:SHS|RHS|RHJ))\b", re.IGNORECASE)
_DETAIL = re.compile(r"\b\d{1,3}\s*/\s*S\d{2,4}\b", re.IGNORECASE)
_GRID_REF = re.compile(r"\b[A-K]\s*/\s*\d{1,3}(?:-\d{1,3})?\b")
_LEVEL = re.compile(r"\b(?:FFL|RL)\s*:?\s*\d+(?:\.\d+)?\b", re.IGNORECASE)
_DIMENSION = re.compile(r"^\d{1,4}(?:,\d{3})?(?:\.\d+)?$")


def _text(value: Any) -> str | None:
    if value is None:
        return None
    result = str(value).strip()
    return result or None


def _normalise(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _confidence(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return -1.0
    return number if number >= 0 else -1.0


@dataclasses.dataclass(frozen=True)
class OCRWord:
    word_id: str
    text: str
    normalised: str
    confidence: float
    psm: str
    page_number: int
    drawing_number: str | None
    revision: str | None
    source: Mapping[str, Any] | None
    bbox_px: tuple[int, int, int, int]
    bbox_pt: tuple[float, float, float, float]
    alternatives: tuple[Mapping[str, Any], ...]
    classification: str = "OCR_TEXT"
    note: str | None = None

    def as_text_word(self) -> TextWord:
        x0, y0, x1, y1 = self.bbox_pt
        return TextWord(self.text, x0, y0, x1, y1)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "word_id": self.word_id,
            "text": self.text,
            "normalised": self.normalised,
            "confidence": self.confidence,
            "psm": self.psm,
            "page_number": self.page_number,
            "drawing_number": self.drawing_number,
            "revision": self.revision,
            "source": dict(self.source) if self.source else None,
            "bbox_px": list(self.bbox_px),
            "bbox_pt": list(self.bbox_pt),
            "alternatives": [dict(item) for item in self.alternatives],
            "classification": self.classification,
            "note": self.note,
        }


@dataclasses.dataclass(frozen=True)
class OCRPage:
    page_number: int
    drawing_number: str | None
    revision: str | None
    source: Mapping[str, Any] | None
    dpi: int
    image_width_px: int
    image_height_px: int
    page_width_pt: float
    page_height_pt: float
    psm_modes: tuple[str, ...]
    words: tuple[OCRWord, ...]
    average_confidence: float
    note: str | None = None

    def as_mapping(self) -> dict[str, Any]:
        return {
            "page_number": self.page_number,
            "drawing_number": self.drawing_number,
            "revision": self.revision,
            "source": dict(self.source) if self.source else None,
            "dpi": self.dpi,
            "image_width_px": self.image_width_px,
            "image_height_px": self.image_height_px,
            "page_width_pt": self.page_width_pt,
            "page_height_pt": self.page_height_pt,
            "psm_modes": list(self.psm_modes),
            "word_count": len(self.words),
            "average_confidence": self.average_confidence,
            "words": [item.as_mapping() for item in self.words],
            "note": self.note,
        }


@dataclasses.dataclass(frozen=True)
class GeometrySegment:
    segment_id: str
    kind: str
    orientation: str
    x0: float
    y0: float
    x1: float
    y1: float
    length: float
    page_number: int
    source: Mapping[str, Any] | None
    status: str
    confidence: str
    note: str | None = None

    def as_mapping(self) -> dict[str, Any]:
        return {
            "segment_id": self.segment_id,
            "kind": self.kind,
            "orientation": self.orientation,
            "x0": self.x0,
            "y0": self.y0,
            "x1": self.x1,
            "y1": self.y1,
            "length": self.length,
            "page_number": self.page_number,
            "source": dict(self.source) if self.source else None,
            "status": self.status,
            "confidence": self.confidence,
            "note": self.note,
        }


@dataclasses.dataclass(frozen=True)
class GridBubble:
    grid: str
    x: float
    y: float
    radius: float
    page_number: int
    source: Mapping[str, Any] | None
    ocr_word_id: str | None
    status: str
    confidence: str
    note: str | None = None

    def as_mapping(self) -> dict[str, Any]:
        return {
            "grid": self.grid, "x": self.x, "y": self.y,
            "radius": self.radius, "page_number": self.page_number,
            "source": dict(self.source) if self.source else None,
            "ocr_word_id": self.ocr_word_id, "status": self.status,
            "confidence": self.confidence, "note": self.note,
        }


@dataclasses.dataclass(frozen=True)
class DetailBubble:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    page_number: int
    source: Mapping[str, Any] | None
    ocr_word_id: str | None
    status: str
    confidence: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "text": self.text, "x0": self.x0, "y0": self.y0,
            "x1": self.x1, "y1": self.y1,
            "page_number": self.page_number,
            "source": dict(self.source) if self.source else None,
            "ocr_word_id": self.ocr_word_id, "status": self.status,
            "confidence": self.confidence,
        }


@dataclasses.dataclass(frozen=True)
class MemberOCRAssociation:
    member_id: str
    source_mark: str
    section: str | None
    member_type: str | None
    page_numbers: tuple[int, ...]
    ocr_label_words: tuple[Mapping[str, Any], ...]
    section_pairs: tuple[Mapping[str, Any], ...]
    detail_words: tuple[Mapping[str, Any], ...]
    level_words: tuple[Mapping[str, Any], ...]
    grid_words: tuple[Mapping[str, Any], ...]
    dimension_words: tuple[Mapping[str, Any], ...]
    leader_candidates: tuple[Mapping[str, Any], ...]
    confirmed_leader_count: int
    explicit_m2g_count: int
    member_chain_count: int
    new_evidence: Mapping[str, Any]
    retained_statuses: Mapping[str, Any]
    unresolved_fields: tuple[str, ...]
    note: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "member_id": self.member_id,
            "source_mark": self.source_mark,
            "section": self.section,
            "member_type": self.member_type,
            "page_numbers": list(self.page_numbers),
            "ocr_label_words": [dict(item) for item in self.ocr_label_words],
            "section_pairs": [dict(item) for item in self.section_pairs],
            "detail_words": [dict(item) for item in self.detail_words],
            "level_words": [dict(item) for item in self.level_words],
            "grid_words": [dict(item) for item in self.grid_words],
            "dimension_words": [dict(item) for item in self.dimension_words],
            "leader_candidates": [
                dict(item) for item in self.leader_candidates],
            "confirmed_leader_count": self.confirmed_leader_count,
            "explicit_m2g_count": self.explicit_m2g_count,
            "member_chain_count": self.member_chain_count,
            "new_evidence": dict(self.new_evidence),
            "retained_statuses": dict(self.retained_statuses),
            "unresolved_fields": list(self.unresolved_fields),
            "note": self.note,
        }


@dataclasses.dataclass(frozen=True)
class OCREvidence:
    pages: tuple[OCRPage, ...]
    words: tuple[OCRWord, ...]
    annotations: tuple[Annotation, ...]
    segments: tuple[GeometrySegment, ...]
    grid_bubbles: tuple[GridBubble, ...]
    detail_bubbles: tuple[DetailBubble, ...]
    summary: Mapping[str, Any]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": OCR_SCHEMA,
            "pages": [item.as_mapping() for item in self.pages],
            "word_count": len(self.words),
            "annotation_count": len(self.annotations),
            "geometry_count": len(self.segments),
            "grid_bubble_count": len(self.grid_bubbles),
            "detail_bubble_count": len(self.detail_bubbles),
            "summary": dict(self.summary),
            "annotations": [item.as_mapping() for item in self.annotations],
            "segments": [item.as_mapping() for item in self.segments],
            "grid_bubbles": [item.as_mapping() for item in self.grid_bubbles],
            "detail_bubbles": [item.as_mapping() for item in self.detail_bubbles],
        }


# ======================================================================================
# Rendering and OCR
# ======================================================================================
def render_page_png(
    pdf_path: str | Path, page_number: int, dpi: int,
    output_dir: str | Path,
) -> Path:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    prefix = output_dir / f"page-{page_number:03d}"
    subprocess.run(
        ["pdftoppm", "-f", str(page_number), "-l", str(page_number),
         "-r", str(dpi), "-gray", "-png", str(pdf_path), str(prefix)],
        capture_output=True, text=True, check=True)
    files = sorted(output_dir.glob(f"page-{page_number:03d}-*.png"))
    if not files:
        raise FileNotFoundError(f"pdftoppm produced no image for page {page_number}")
    return files[0]


def parse_tesseract_tsv(
    tsv: str, *,
    page_number: int, drawing_number: str | None, revision: str | None,
    source: Mapping[str, Any] | None, psm: str,
    image_size_px: tuple[int, int], page_size_pt: tuple[float, float],
    word_prefix: str,
) -> tuple[OCRWord, ...]:
    """Parse Tesseract TSV into page-coordinate OCR words.

    This is a pure parser; tests can supply a small TSV without running tesseract.
    """
    image_w, image_h = image_size_px
    page_w, page_h = page_size_pt
    sx = page_w / image_w if image_w else 1.0
    sy = page_h / image_h if image_h else 1.0
    words: list[OCRWord] = []
    for line in tsv.splitlines()[1:]:
        parts = line.split("\t")
        if len(parts) < 12 or parts[0] != "5":
            continue
        text = parts[11].strip()
        if not text:
            continue
        confidence = _confidence(parts[10])
        if confidence < 0:
            continue
        try:
            left, top, width, height = (
                int(parts[6]), int(parts[7]), int(parts[8]), int(parts[9]))
        except ValueError:
            continue
        bbox_px = (left, top, width, height)
        bbox_pt = (
            round(left * sx, 2), round(top * sy, 2),
            round((left + width) * sx, 2),
            round((top + height) * sy, 2))
        words.append(OCRWord(
            word_id=f"{word_prefix}-{len(words) + 1:05d}",
            text=text, normalised=_normalise(text),
            confidence=confidence, psm=psm, page_number=page_number,
            drawing_number=drawing_number, revision=revision, source=source,
            bbox_px=bbox_px, bbox_pt=bbox_pt, alternatives=(),
            classification="OCR_TEXT"))
    return tuple(words)


def _bbox_iou(
    left: tuple[float, float, float, float],
    right: tuple[float, float, float, float],
) -> float:
    x0 = max(left[0], right[0])
    y0 = max(left[1], right[1])
    x1 = min(left[2], right[2])
    y1 = min(left[3], right[3])
    if x1 <= x0 or y1 <= y0:
        return 0.0
    intersection = (x1 - x0) * (y1 - y0)
    area_left = (left[2] - left[0]) * (left[3] - left[1])
    area_right = (right[2] - right[0]) * (right[3] - right[1])
    union = area_left + area_right - intersection
    return intersection / union if union > 0 else 0.0


def _merge_psm_words(words: Sequence[OCRWord]) -> tuple[OCRWord, ...]:
    merged: list[OCRWord] = []
    for word in words:
        match = None
        for index, existing in enumerate(merged):
            if existing.normalised.upper() == word.normalised.upper() and _bbox_iou(
                    existing.bbox_pt, word.bbox_pt) >= 0.4:
                match = index
                break
        if match is None:
            merged.append(word)
            continue
        existing = merged[match]
        if word.confidence > existing.confidence:
            alternatives = tuple(existing.alternatives) + (
                {"text": existing.text, "psm": existing.psm,
                 "confidence": existing.confidence,
                 "bbox_pt": list(existing.bbox_pt)},)
            merged[match] = dataclasses.replace(
                word, alternatives=alternatives)
        else:
            merged[match] = dataclasses.replace(
                existing,
                alternatives=tuple(existing.alternatives) + (
                    {"text": word.text, "psm": word.psm,
                     "confidence": word.confidence,
                     "bbox_pt": list(word.bbox_pt)},))
    return tuple(sorted(
        merged, key=lambda item: (item.bbox_pt[1], item.bbox_pt[0])))


def ocr_page_image(
    image_path: str | Path, *,
    page_number: int, drawing_number: str | None, revision: str | None,
    source: Mapping[str, Any] | None, page_size_pt: tuple[float, float],
    psm_modes: Sequence[str] = ("4", "11"), dpi: int = 400,
) -> OCRPage:
    from PIL import Image

    # The admitted A1 pages are large but trusted local design renders.
    Image.MAX_IMAGE_PIXELS = None
    with Image.open(image_path) as image:
        image_size_px = image.size
    all_words: list[OCRWord] = []
    for psm in psm_modes:
        result = subprocess.run(
            ["tesseract", str(image_path), "stdout", "--psm", str(psm), "tsv"],
            capture_output=True, text=True, check=True)
        all_words.extend(parse_tesseract_tsv(
            result.stdout, page_number=page_number,
            drawing_number=drawing_number, revision=revision, source=source,
            psm=str(psm), image_size_px=image_size_px,
            page_size_pt=page_size_pt,
            word_prefix=f"P{page_number}-PSM{psm}"))
    words = _merge_psm_words(all_words)
    average = (
        sum(item.confidence for item in words) / len(words) if words else 0.0)
    return OCRPage(
        page_number=page_number, drawing_number=drawing_number,
        revision=revision, source=source, dpi=dpi,
        image_width_px=image_size_px[0], image_height_px=image_size_px[1],
        page_width_pt=page_size_pt[0], page_height_pt=page_size_pt[1],
        psm_modes=tuple(str(item) for item in psm_modes),
        words=words, average_confidence=round(average, 2),
        note=(
            "Tesseract OCR at "
            f"{dpi} DPI; PSM {', '.join(str(item) for item in psm_modes)}. "
            "OCR confidence is not engineering certainty."))


def ocr_pdf_pages(
    pdf_path: str | Path, pages: Sequence[int], *,
    page_identities: Mapping[int, Mapping[str, Any]],
    work_dir: str | Path, dpi: int = 400,
    psm_modes: Sequence[str] = ("4", "11"),
) -> tuple[OCRPage, ...]:
    results: list[OCRPage] = []
    for page_number in pages:
        identity = dict(page_identities.get(page_number) or {})
        source = identity.get("source") or {
            "citation": f"{Path(pdf_path).name} page {page_number}"}
        image = render_page_png(pdf_path, page_number, dpi, work_dir)
        results.append(ocr_page_image(
            image, page_number=page_number,
            drawing_number=identity.get("drawing_number"),
            revision=identity.get("revision"), source=source,
            page_size_pt=(2384.0, 1684.0), psm_modes=psm_modes, dpi=dpi))
    return tuple(results)


# ======================================================================================
# OCR classification
# ======================================================================================
def _line_groups(words: Sequence[OCRWord]) -> list[list[OCRWord]]:
    ordered = sorted(words, key=lambda item: (item.bbox_pt[1], item.bbox_pt[0]))
    groups: list[list[OCRWord]] = []
    for word in ordered:
        center_y = (word.bbox_pt[1] + word.bbox_pt[3]) / 2
        if groups:
            last = groups[-1]
            last_y = sum(
                (item.bbox_pt[1] + item.bbox_pt[3]) / 2 for item in last
            ) / len(last)
            if abs(center_y - last_y) <= 4.0:
                last.append(word)
                continue
        groups.append([word])
    for group in groups:
        group.sort(key=lambda item: item.bbox_pt[0])
    return groups


def _classify_word(word: OCRWord, member_marks: set[str]) -> str:
    text = word.normalised.upper()
    plain = re.sub(r"[^A-Z0-9]", "", text)
    if plain in member_marks:
        return "MEMBER_MARK"
    if _SECTION.search(text) or _SECTION.search(plain):
        return "SECTION"
    if _DETAIL.search(text):
        return "DETAIL_REFERENCE"
    if _GRID_REF.search(text):
        return "GRID_REFERENCE"
    if _LEVEL.search(text):
        return "LEVEL"
    if _DIMENSION.match(text.replace(" ", "")):
        return "DIMENSION"
    if len(plain) == 1 and plain.isalpha():
        return "GRID_LABEL"
    if re.search(r"\b(?:REV|REVISION)\b", text):
        return "REVISION"
    return "OCR_TEXT"


def classify_ocr_words(
    words: Sequence[OCRWord], *,
    member_marks: Iterable[str], grid_labels: Iterable[str],
) -> tuple[tuple[OCRWord, ...], tuple[Annotation, ...], tuple[Mapping[str, Any], ...]]:
    marks = {str(item).strip().upper() for item in member_marks}
    grids = {str(item).strip().upper() for item in grid_labels}
    classified: list[OCRWord] = []
    for word in words:
        kind = _classify_word(word, marks)
        classified.append(dataclasses.replace(word, classification=kind))
    annotations = list(classify_text_annotations(
        [item.as_text_word() for item in classified],
        member_marks=marks, grid_labels=grids,
        source=classified[0].source if classified else None,
        page_number=classified[0].page_number if classified else None))
    # Tesseract often splits "FFL:" and "22.900" into two words.  Pair them on
    # one line and retain a LEVEL annotation without inventing a value.
    for group in _line_groups(classified):
        marker = next(
            (item for item in group
             if item.text.upper().rstrip(":").strip() in ("FFL", "RL")), None)
        numeric = next(
            (item for item in group
             if _DIMENSION.match(item.text.replace(" ", ""))), None)
        if marker is None or numeric is None:
            continue
        for index, item in enumerate(classified):
            if item.word_id == numeric.word_id:
                classified[index] = dataclasses.replace(
                    item, classification="LEVEL",
                    note="FFL/RL marker paired with its numeric value.")
                break
        if not any(
                annotation.kind == "LEVEL"
                and numeric.text in str(annotation.text)
                for annotation in annotations):
            annotations.append(Annotation(
                annotation_id=f"OCR-LEVEL-{numeric.word_id}",
                kind="LEVEL",
                text=f"{marker.text} {numeric.text}",
                value=numeric.text,
                member_mark=None, grid_reference=None,
                detail_reference=None,
                level=f"{marker.text} {numeric.text}",
                source=numeric.source, bbox=numeric.bbox_pt,
                extraction_method="OCR_FFL_RL_PAIR",
                confidence=f"{min(marker.confidence, numeric.confidence):.1f}",
                classification=FACT,
                note="Split FFL/RL marker and numeric value paired on one OCR line."))
    annotations = tuple(annotations)
    # Member/section pairs on one OCR line are retained as corroborating evidence.
    pairs: list[dict[str, Any]] = []
    for group in _line_groups(classified):
        marks_in_line = [
            item for item in group if item.classification == "MEMBER_MARK"]
        sections_in_line = [
            item for item in group if item.classification == "SECTION"]
        if len(marks_in_line) == 1 and len(sections_in_line) == 1:
            mark_word = marks_in_line[0]
            section_word = sections_in_line[0]
            pairs.append({
                "member_mark": mark_word.text.upper(),
                "section": section_word.text,
                "member_word_id": mark_word.word_id,
                "section_word_id": section_word.word_id,
                "page_number": mark_word.page_number,
                "drawing_number": mark_word.drawing_number,
                "revision": mark_word.revision,
                "source": dict(mark_word.source) if mark_word.source else None,
                "bbox_pt": [
                    min(mark_word.bbox_pt[0], section_word.bbox_pt[0]),
                    min(mark_word.bbox_pt[1], section_word.bbox_pt[1]),
                    max(mark_word.bbox_pt[2], section_word.bbox_pt[2]),
                    max(mark_word.bbox_pt[3], section_word.bbox_pt[3])],
                "confidence": min(
                    mark_word.confidence, section_word.confidence),
                "status": FACT,
                "note": "Printed member mark and section on one OCR line.",
            })
    return tuple(classified), tuple(annotations), tuple(pairs)


# ======================================================================================
# Geometry
# ======================================================================================
def _parse_transform(value: str | None) -> tuple[float, float, float, float, float, float]:
    match = _MATRIX.search(value or "")
    if not match:
        return (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    values = [float(item) for item in re.split(r"[,\s]+", match.group(1).strip())]
    return tuple(values[:6]) if len(values) >= 6 else (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _apply(matrix, x, y):
    a, b, c, d, e, f = matrix
    return (a * x + c * y + e, b * x + d * y + f)


def _segments_from_path(path_data: str):
    tokens = re.findall(r"([MLml])\s*([-\d.]+)[,\s]+([-\d.]+)", path_data or "")
    points = []
    current = None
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


def extract_svg_segments(
    svg_path: str | Path, *, page_number: int,
    source: Mapping[str, Any] | None = None,
    min_length_pt: float = 8.0,
) -> tuple[GeometrySegment, ...]:
    root = ET.parse(str(svg_path)).getroot()
    namespace = "{http://www.w3.org/2000/svg}"
    rows: dict[tuple[int, int, int, int], GeometrySegment] = {}
    for element in root.iter(namespace + "path"):
        if not element.attrib.get("stroke") or element.attrib.get(
                "fill") not in (None, "none"):
            continue
        matrix = _parse_transform(element.attrib.get("transform"))
        for (x0, y0), (x1, y1) in _segments_from_path(
                element.attrib.get("d") or ""):
            ax0, ay0 = _apply(matrix, x0, y0)
            ax1, ay1 = _apply(matrix, x1, y1)
            dx, dy = abs(ax1 - ax0), abs(ay1 - ay0)
            length = (dx * dx + dy * dy) ** 0.5
            if length < min_length_pt:
                continue
            orientation = (
                "H" if dy <= 0.8 else "V" if dx <= 0.8 else "DIAGONAL")
            key = (
                round(min(ax0, ax1)), round(min(ay0, ay1)),
                round(max(ax0, ax1)), round(max(ay0, ay1)))
            if key in rows:
                continue
            rows[key] = GeometrySegment(
                segment_id=f"GEO-P{page_number}-{len(rows) + 1:05d}",
                kind="UNASSOCIATED_LINEWORK", orientation=orientation,
                x0=round(ax0, 2), y0=round(ay0, 2),
                x1=round(ax1, 2), y1=round(ay1, 2),
                length=round(length, 2), page_number=page_number,
                source=source, status=NOT_ESTABLISHED, confidence="PAGE_GEOMETRY",
                note="Stroked PDF linework; page geometry, not a dimension.")
    return tuple(sorted(rows.values(), key=lambda item: item.segment_id))


def _word_near(
    words: Sequence[OCRWord], x: float, y: float, *, tolerance: float,
    kinds: Iterable[str] | None = None,
) -> OCRWord | None:
    candidates = []
    for word in words:
        if kinds is not None and word.classification not in set(kinds):
            continue
        cx = (word.bbox_pt[0] + word.bbox_pt[2]) / 2
        cy = (word.bbox_pt[1] + word.bbox_pt[3]) / 2
        distance = ((cx - x) ** 2 + (cy - y) ** 2) ** 0.5
        if distance <= tolerance:
            candidates.append((distance, word))
    return min(candidates, key=lambda item: item[0])[1] if candidates else None


def extract_page_geometry(
    svg_path: str | Path, *,
    page_number: int, words: Sequence[OCRWord],
    source: Mapping[str, Any] | None,
    grid_bubble_positions: Sequence[Mapping[str, Any]] = (),
    grid_bubble_scale: tuple[float, float] = (1.0, 1.0),
) -> tuple[tuple[GeometrySegment, ...], tuple[GridBubble, ...], tuple[DetailBubble, ...]]:
    raw = extract_svg_segments(
        svg_path, page_number=page_number, source=source)
    dimension_words = [
        item for item in words if item.classification == "DIMENSION"]
    detail_words = [
        item for item in words if item.classification == "DETAIL_REFERENCE"]
    member_words = [
        item for item in words if item.classification == "MEMBER_MARK"]
    segments: list[GeometrySegment] = []
    leader_segments: list[GeometrySegment] = []
    for segment in raw:
        kind = "UNASSOCIATED_LINEWORK"
        status = NOT_ESTABLISHED
        confidence = "PAGE_GEOMETRY"
        note = segment.note
        if segment.orientation in ("H", "V"):
            near_dimension = any(
                abs((word.bbox_pt[1] + word.bbox_pt[3]) / 2 - segment.y0) <= 6
                if segment.orientation == "H" else
                abs((word.bbox_pt[0] + word.bbox_pt[2]) / 2 - segment.x0) <= 6
                for word in dimension_words)
            if near_dimension:
                kind = "DIMENSION_LINE_CANDIDATE"
                status = INFERENCE
                confidence = "CANDIDATE"
                note = "H/V line near printed dimension text; candidate witness."
        elif segment.orientation == "DIAGONAL":
            start_detail = _word_near(
                detail_words, segment.x0, segment.y0,
                tolerance=10, kinds={"DETAIL_REFERENCE"})
            end_member = _word_near(
                member_words, segment.x1, segment.y1,
                tolerance=10, kinds={"MEMBER_MARK"})
            if start_detail is not None and end_member is not None:
                kind = "LEADER_CANDIDATE"
                status = INFERENCE
                confidence = "CANDIDATE"
                note = (
                    f"Diagonal line endpoint near detail {start_detail.text} "
                    f"and member {end_member.text}; arrowhead not confirmed.")
                leader_segments.append(segment)
        segments.append(dataclasses.replace(
            segment, kind=kind, status=status, confidence=confidence,
            note=note))
    grid_bubbles: list[GridBubble] = []
    for item in grid_bubble_positions:
        grid = str(item.get("grid") or "").upper()
        if not grid:
            continue
        x = float(item.get("x_px", 0)) * grid_bubble_scale[0]
        y = float(item.get("y_px", 0)) * grid_bubble_scale[1]
        word = _word_near(
            words, x, y, tolerance=15, kinds={"GRID_LABEL"})
        grid_bubbles.append(GridBubble(
            grid=grid, x=round(x, 2), y=round(y, 2),
            radius=float(item.get("radius") or 0), page_number=page_number,
            source=source, ocr_word_id=word.word_id if word else None,
            status=FACT if word is not None else "CANDIDATE",
            confidence="OCR_AND_VISUAL" if word is not None else "VISUAL_ONLY",
            note=(
                "Printed grid bubble and OCR grid label agree."
                if word is not None else
                "Grid bubble position from the admitted visual capture; no "
                "matching OCR grid label found.")))
    detail_bubbles = tuple(DetailBubble(
        text=word.text, x0=word.bbox_pt[0], y0=word.bbox_pt[1],
        x1=word.bbox_pt[2], y1=word.bbox_pt[3],
        page_number=page_number, source=source, ocr_word_id=word.word_id,
        status=FACT, confidence=f"{word.confidence:.1f}") for word in detail_words)
    return tuple(segments), tuple(grid_bubbles), detail_bubbles


# ======================================================================================
# Member association
# ======================================================================================
def _words_for_mark(
    words: Sequence[OCRWord], mark: str,
) -> tuple[OCRWord, ...]:
    return tuple(
        item for item in words
        if item.classification == "MEMBER_MARK"
        and item.text.upper().replace(" ", "") == mark.upper())


def associate_member_evidence(
    m33_association: Mapping[str, Any], *,
    words: Sequence[OCRWord],
    annotations: Sequence[Annotation],
    segments: Sequence[GeometrySegment],
    grid_bubbles: Sequence[GridBubble],
    section_pairs: Sequence[Mapping[str, Any]],
    chains: Sequence[DimensionChain] = (),
) -> MemberOCRAssociation:
    mark = str(m33_association.get("source_mark"))
    member_id = str(m33_association.get("member_id"))
    m33 = m33_association.get("m33") or {}
    label_words = _words_for_mark(words, mark)
    page_numbers = tuple(sorted({item.page_number for item in label_words}))
    pair_rows = tuple(
        item for item in section_pairs
        if str(item.get("member_mark")).upper() == mark.upper())
    detail_words = tuple(
        item for item in words
        if item.classification == "DETAIL_REFERENCE"
        and any(
            label.page_number == item.page_number
            and abs(label.bbox_pt[1] - item.bbox_pt[1]) <= 40
            for label in label_words))
    level_words = tuple(
        item for item in words
        if item.classification == "LEVEL"
        and any(
            label.page_number == item.page_number
            and abs(label.bbox_pt[1] - item.bbox_pt[1]) <= 80
            for label in label_words))
    grid_words = tuple(
        item for item in words
        if item.classification == "GRID_REFERENCE"
        and any(
            label.page_number == item.page_number
            and abs(label.bbox_pt[1] - item.bbox_pt[1]) <= 40
            for label in label_words))
    dimension_words = tuple(
        item for item in words
        if item.classification == "DIMENSION"
        and any(
            label.page_number == item.page_number
            and abs(label.bbox_pt[1] - item.bbox_pt[1]) <= 16
            for label in label_words))
    statements = detect_member_to_grid_statements(
        annotations, member_marks={mark}, grid_labels=set("ABCDEFGHJK"))
    explicit = tuple(
        item for item in statements if item.classification == FACT)
    member_chains = tuple(
        item for item in chains
        if item.member_mark == mark and item.complete)
    leader_candidates = tuple(
        segment for segment in segments
        if segment.kind in ("LEADER_CANDIDATE", "LEADER_CONFIRMED")
        and any(
            word.page_number == segment.page_number
            and min(
                ((segment.x0 - (word.bbox_pt[0] + word.bbox_pt[2]) / 2) ** 2
                 + (segment.y0 - (word.bbox_pt[1] + word.bbox_pt[3]) / 2) ** 2)
                ** 0.5,
                ((segment.x1 - (word.bbox_pt[0] + word.bbox_pt[2]) / 2) ** 2
                 + (segment.y1 - (word.bbox_pt[1] + word.bbox_pt[3]) / 2) ** 2)
                ** 0.5) <= 10
            for word in label_words))
    retained = {
        "length_status": m33.get("length_status", NOT_ESTABLISHED),
        "grid_association_status": m33.get(
            "grid_association_status", NOT_ESTABLISHED),
        "start_position_status": m33.get(
            "start_position_status", NOT_ESTABLISHED),
        "end_position_status": m33.get(
            "end_position_status", NOT_ESTABLISHED),
        "fabrication_orientation_status": m33.get(
            "fabrication_orientation_status", NOT_ESTABLISHED),
        "quantity_status": m33.get("quantity_status", NOT_ESTABLISHED),
        "detail_reference_status": m33.get(
            "detail_reference_status", NOT_ESTABLISHED),
    }
    new_evidence = {
        "explicit_member_to_grid": bool(explicit),
        "member_assigned_dimension_chain": bool(member_chains),
        "member_length": bool(member_chains),
        "start_end": False,
        "member_elevation": False,
        "section_profile": bool(pair_rows),
        "connection_reference": bool(detail_words),
        "quantity": False,
    }
    unresolved = list(m33.get("unresolved_fields") or ())
    note = (
        f"{mark}: {len(label_words)} OCR label word(s), "
        f"{len(pair_rows)} member/section pair(s), "
        f"{len(detail_words)} nearby detail word(s), "
        f"{len(level_words)} nearby level word(s), "
        f"{len(dimension_words)} nearby dimension word(s), "
        f"{len(leader_candidates)} leader candidate(s). "
        "OCR confidence is not engineering certainty.")
    return MemberOCRAssociation(
        member_id=member_id, source_mark=mark,
        section=m33_association.get("section"),
        member_type=m33_association.get("member_type"),
        page_numbers=page_numbers,
        ocr_label_words=tuple(item.as_mapping() for item in label_words),
        section_pairs=tuple(dict(item) for item in pair_rows),
        detail_words=tuple(item.as_mapping() for item in detail_words),
        level_words=tuple(item.as_mapping() for item in level_words),
        grid_words=tuple(item.as_mapping() for item in grid_words),
        dimension_words=tuple(item.as_mapping() for item in dimension_words),
        leader_candidates=tuple(item.as_mapping() for item in leader_candidates),
        confirmed_leader_count=sum(
            1 for item in leader_candidates if item.kind == "LEADER_CONFIRMED"),
        explicit_m2g_count=len(explicit),
        member_chain_count=len(member_chains),
        new_evidence=new_evidence,
        retained_statuses=retained,
        unresolved_fields=tuple(unresolved),
        note=note)


# ======================================================================================
# Registers
# ======================================================================================
def build_ocr_register(
    pages: Sequence[OCRPage], *, generated_on: str,
) -> dict[str, Any]:
    words = [word for page in pages for word in page.words]
    classification_counts: dict[str, int] = {}
    for word in words:
        classification_counts[word.classification] = (
            classification_counts.get(word.classification, 0) + 1)
    return {
        "schema": "steelspec-structural-ocr-register-1",
        "generated_on": generated_on,
        "page_count": len(pages),
        "word_count": len(words),
        "average_confidence": round(
            sum(word.confidence for word in words) / len(words), 2
        ) if words else 0.0,
        "classification_counts": dict(sorted(classification_counts.items())),
        "pages": [page.as_mapping() for page in pages],
        "statement": (
            "Structural OCR. Every word retains drawing, page, revision, page "
            "coordinates, OCR confidence, PSM mode, alternatives and "
            "classification. OCR confidence is not engineering certainty."),
    }


def build_geometry_register(
    segments: Sequence[GeometrySegment],
    grid_bubbles: Sequence[GridBubble],
    detail_bubbles: Sequence[DetailBubble], *,
    generated_on: str,
) -> dict[str, Any]:
    kinds: dict[str, int] = {}
    for segment in segments:
        kinds[segment.kind] = kinds.get(segment.kind, 0) + 1
    return {
        "schema": "steelspec-structural-geometry-register-1",
        "generated_on": generated_on,
        "segment_count": len(segments),
        "kind_counts": dict(sorted(kinds.items())),
        "grid_bubble_count": len(grid_bubbles),
        "detail_bubble_count": len(detail_bubbles),
        "segments": [item.as_mapping() for item in segments],
        "grid_bubbles": [item.as_mapping() for item in grid_bubbles],
        "detail_bubbles": [item.as_mapping() for item in detail_bubbles],
        "statement": (
            "Structural geometry. Confirmed dimension witnesses, candidate "
            "witness/leader geometry and unassociated linework are kept "
            "separate. Page geometry is not a millimetre dimension."),
    }


def build_member_association_register(
    associations: Sequence[MemberOCRAssociation], *,
    generated_on: str,
) -> dict[str, Any]:
    return {
        "schema": "steelspec-member-structural-ocr-association-register-1",
        "generated_on": generated_on,
        "member_count": len(associations),
        "members": [item.as_mapping() for item in associations],
        "statement": (
            "M34 member OCR/geometry associations. The existing M31/M32/M33 "
            "statuses are retained; OCR/geometry promotes a member value only "
            "when the printed annotation explicitly names the member or a "
            "complete dimension chain is assigned."),
    }


def hard_stop_determination(
    associations: Sequence[MemberOCRAssociation],
) -> dict[str, Any]:
    new_explicit = sum(
        1 for item in associations if item.new_evidence.get(
            "explicit_member_to_grid"))
    new_chains = sum(
        1 for item in associations if item.new_evidence.get(
            "member_assigned_dimension_chain"))
    new_lengths = sum(
        1 for item in associations if item.new_evidence.get("member_length"))
    new_start_end = sum(
        1 for item in associations if item.new_evidence.get("start_end"))
    new_elevations = sum(
        1 for item in associations if item.new_evidence.get("member_elevation"))
    new_quantities = sum(
        1 for item in associations if item.new_evidence.get("quantity"))
    triggered = (
        new_explicit == 0 and new_chains == 0 and new_lengths == 0
        and new_start_end == 0 and new_elevations == 0
        and new_quantities == 0)
    return {
        "hard_stop_triggered": triggered,
        "new_explicit_member_to_grid_statements": new_explicit,
        "new_member_assigned_dimension_chains": new_chains,
        "new_member_lengths": new_lengths,
        "new_start_end_positions": new_start_end,
        "new_member_elevations": new_elevations,
        "new_quantities": new_quantities,
        "statement": (
            "The original structural drawings contain no additional "
            "member-specific length, grid, start/end, elevation or quantity "
            "evidence after OCR and geometric association. Preserve the "
            "missing values as NOT_ESTABLISHED and stop member-geometry "
            "evidence recovery."
            if triggered else
            "M34 recovered new member-specific evidence; review and promote "
            "only the explicit/complete evidence through M31/M32/M33."),
    }
