"""M37 — original-design detail bubble discovery.

Detail bubbles are circles with a horizontal underline; the detail number is printed in the
upper half and the drawing number in the lower half.  The M36 locator searched only the page
cited by the M34 evidence, which is often a plan sheet.  M37 searches every structural detail
page and matches the printed number/drawing pair.

Discovery uses:

* vector circle geometry (stroked, near-circular, 20-90 pt);
* the horizontal underline crossing the circle;
* OCR words inside the bubble;
* targeted OCR of the bubble halves when the page OCR missed the small text.

A missing OCR result is not proof that a detail does not exist.  The bubble status distinguishes
a verified bubble, a partial bubble and an unlabelled circle.
"""
from __future__ import annotations

import dataclasses
import math
import re
from typing import Any, Callable, Iterable, Mapping, Sequence

from app.cad_engine.design_page_verification import (
    VectorSegment,
    extract_svg_stroke_segments,
    segments_in_bbox,
)

__all__ = [
    "DetailBubble",
    "BubbleMatch",
    "discover_bubbles",
    "match_detail_reference",
    "assign_words_to_bubbles",
    "detail_region_bbox",
    "parse_detail_reference",
    "BUBBLE_VERIFIED",
    "BUBBLE_PARTIAL",
    "BUBBLE_UNLABELLED",
    "MATCHED",
    "AMBIGUOUS",
    "NOT_FOUND",
]

BUBBLE_VERIFIED = "DETAIL_BUBBLE_VERIFIED"
BUBBLE_PARTIAL = "DETAIL_BUBBLE_PARTIAL"
BUBBLE_UNLABELLED = "DETAIL_BUBBLE_UNLABELLED"

MATCHED = "MATCHED"
AMBIGUOUS = "AMBIGUOUS"
NOT_FOUND = "NOT_FOUND"

_STEEL_DETAIL_PAGES = frozenset({12, 13})
_CONCRETE_DETAIL_PAGES = frozenset({9, 10, 11})


@dataclasses.dataclass(frozen=True)
class DetailBubble:
    bubble_id: str
    page_number: int
    drawing_number: str
    revision: str
    detail_number: str | None
    detail_reference: str | None
    scale: str | None
    centre: tuple[float, float]
    radius: float
    bbox: tuple[float, float, float, float]
    underline_bbox: tuple[float, float, float, float]
    number_bbox: tuple[float, float, float, float] | None
    drawing_bbox: tuple[float, float, float, float] | None
    number_source: str | None
    drawing_source: str | None
    confidence: float | None
    status: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "bubble_id": self.bubble_id,
            "page_number": self.page_number,
            "drawing_number": self.drawing_number,
            "revision": self.revision,
            "detail_number": self.detail_number,
            "detail_reference": self.detail_reference,
            "scale": self.scale,
            "centre": list(self.centre),
            "radius": self.radius,
            "bbox": list(self.bbox),
            "underline_bbox": list(self.underline_bbox),
            "number_bbox": list(self.number_bbox) if self.number_bbox else None,
            "drawing_bbox": (
                list(self.drawing_bbox) if self.drawing_bbox else None),
            "number_source": self.number_source,
            "drawing_source": self.drawing_source,
            "confidence": self.confidence,
            "status": self.status,
        }


@dataclasses.dataclass(frozen=True)
class BubbleMatch:
    detail_reference: str
    status: str
    bubble: DetailBubble | None
    candidates: tuple[DetailBubble, ...]
    reason: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "detail_reference": self.detail_reference,
            "status": self.status,
            "bubble": self.bubble.as_dict() if self.bubble else None,
            "candidates": [item.as_dict() for item in self.candidates],
            "reason": self.reason,
        }


def _circle_candidates(
    segments: Iterable[VectorSegment],
) -> tuple[tuple[VectorSegment, float, float, float], ...]:
    output: list[tuple[VectorSegment, float, float, float]] = []
    for segment in segments:
        x0, y0, x1, y1 = segment.sbox
        width, height = x1 - x0, y1 - y0
        if not (20 <= width <= 90 and 20 <= height <= 90):
            continue
        if width / height < 0.7 or width / height > 1.4:
            continue
        if len(segment.points) < 16:
            continue
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        radii = [
            math.hypot(point[0] - cx, point[1] - cy)
            for point in segment.points]
        mean = sum(radii) / len(radii)
        if mean < 8 or mean > 50:
            continue
        if max(radii) - min(radii) > max(1.2, mean * 0.22):
            continue
        output.append((segment, cx, cy, mean))
    return tuple(output)


def _underline(
    segments: Iterable[VectorSegment], cx: float, cy: float, radius: float,
) -> VectorSegment | None:
    best: VectorSegment | None = None
    for segment in segments:
        if segment.kind != "LINE":
            continue
        x0, y0, x1, y1 = segment.sbox
        if abs(y0 - cy) > 2.5 or abs(y1 - cy) > 2.5:
            continue
        if not (x0 <= cx + radius and x1 >= cx - radius):
            continue
        if (x1 - x0) < 2 * radius:
            continue
        if best is None or (x1 - x0) > (best.sbox[2] - best.sbox[0]):
            best = segment
    return best


def _word_centre(word: Mapping[str, Any]) -> tuple[float, float]:
    bbox = word["bbox_pt"]
    return ((bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2)


def _number_from_words(
    words: Sequence[Mapping[str, Any]], cx: float, cy: float, radius: float,
) -> tuple[str | None, tuple[float, float, float, float] | None, float | None]:
    candidates: list[tuple[float, str, tuple[float, float, float, float], float]] = []
    for word in words:
        wx, wy = _word_centre(word)
        if abs(wx - cx) > radius + 12 or not (cy - radius - 15 <= wy <= cy + 2):
            continue
        text = str(word.get("text") or "").strip()
        match = re.search(r"\d{1,3}[A-Z]?", text)
        if not match:
            continue
        distance = abs(wx - cx) + abs(wy - (cy - radius / 2))
        candidates.append((
            distance, match.group(0), tuple(word["bbox_pt"]),
            float(word.get("confidence") or 0)))
    if not candidates:
        return None, None, None
    candidates.sort()
    return candidates[0][1], candidates[0][2], candidates[0][3]


def _drawing_from_words(
    words: Sequence[Mapping[str, Any]], cx: float, cy: float, radius: float,
) -> tuple[str | None, tuple[float, float, float, float] | None, float | None]:
    candidates: list[tuple[float, str, tuple[float, float, float, float], float]] = []
    for word in words:
        wx, wy = _word_centre(word)
        if abs(wx - cx) > radius + 25 or not (cy - 4 <= wy <= cy + radius + 32):
            continue
        text = re.sub(r"[^A-Z0-9]", "", str(word.get("text") or "").upper())
        match = re.search(r"[A-Z]?\d{3,4}", text)
        if not match:
            continue
        value = match.group(0)
        if value.isdigit():
            value = "S" + value
        distance = abs(wx - cx) + abs(wy - (cy + radius / 2))
        candidates.append((
            distance, value, tuple(word["bbox_pt"]),
            float(word.get("confidence") or 0)))
    if not candidates:
        return None, None, None
    candidates.sort()
    return candidates[0][1], candidates[0][2], candidates[0][3]


def discover_bubbles(
    *,
    page_number: int,
    drawing_number: str,
    revision: str,
    segments: Sequence[VectorSegment],
    words: Sequence[Mapping[str, Any]],
    targeted_ocr: Callable[[str, tuple[float, float], float], str] | None = None,
) -> tuple[DetailBubble, ...]:
    """Discover every detail bubble on one page.

    ``targeted_ocr(kind, centre, radius)`` should return OCR text for the
    ``"number"`` or ``"drawing"`` half of the bubble.  It is only called when
    the page OCR missed that half.
    """
    bubbles: list[DetailBubble] = []
    for index, (segment, cx, cy, radius) in enumerate(
            _circle_candidates(segments), start=1):
        underline = _underline(segments, cx, cy, radius)
        if underline is None:
            continue
        number, number_bbox, number_conf = _number_from_words(
            words, cx, cy, radius)
        number_source = "PAGE_OCR" if number else None
        if number is None and targeted_ocr is not None:
            text = targeted_ocr("number", (cx, cy), radius)
            match = re.search(r"\d{1,3}[A-Z]?", text)
            if match:
                number = match.group(0)
                number_source = "TARGETED_OCR"
                number_conf = None
        drawing, drawing_bbox, drawing_conf = _drawing_from_words(
            words, cx, cy, radius)
        drawing_source = "PAGE_OCR" if drawing else None
        if drawing is None and targeted_ocr is not None:
            text = targeted_ocr("drawing", (cx, cy), radius)
            match = re.search(r"[A-Z]?\d{3,4}", text.upper())
            if match:
                drawing = match.group(0)
                if drawing.isdigit():
                    drawing = "S" + drawing
                drawing_source = "TARGETED_OCR"
                drawing_conf = None
        scale = None
        for word in words:
            wx, wy = _word_centre(word)
            if abs(wx - cx) <= 110 and abs(wy - cy) <= 55:
                match = re.search(r"1:\d+", str(word.get("text") or ""))
                if match:
                    scale = match.group(0)
                    break
        if number and drawing:
            status = BUBBLE_VERIFIED
            detail_reference = f"{number}/{drawing}"
        elif number or drawing:
            status = BUBBLE_PARTIAL
            detail_reference = None
        else:
            status = BUBBLE_UNLABELLED
            detail_reference = None
        confidences = [
            value for value in (number_conf, drawing_conf)
            if value is not None]
        bubbles.append(DetailBubble(
            bubble_id=f"P{page_number:02d}-B{index:03d}",
            page_number=page_number,
            drawing_number=drawing_number,
            revision=revision,
            detail_number=number,
            detail_reference=detail_reference,
            scale=scale,
            centre=(round(cx, 2), round(cy, 2)),
            radius=round(radius, 2),
            bbox=tuple(round(value, 2) for value in segment.sbox),
            underline_bbox=tuple(round(value, 2) for value in underline.sbox),
            number_bbox=number_bbox,
            drawing_bbox=drawing_bbox,
            number_source=number_source,
            drawing_source=drawing_source,
            confidence=(
                round(sum(confidences) / len(confidences), 2)
                if confidences else None),
            status=status))
    return tuple(bubbles)


def parse_detail_reference(value: str | None) -> tuple[str, str] | None:
    if not value:
        return None
    match = re.match(
        r"\s*(\d{1,3}[A-Z]?)\s*/\s*([A-Z]?\d{3,4})\s*$",
        str(value).upper())
    if not match:
        return None
    number, drawing = match.group(1), match.group(2)
    if drawing.isdigit():
        drawing = "S" + drawing
    return number, drawing


def match_detail_reference(
    bubbles: Sequence[DetailBubble],
    detail_reference: str | None,
    *,
    preferred_page: int | None = None,
) -> BubbleMatch:
    parsed = parse_detail_reference(detail_reference)
    if parsed is None:
        return BubbleMatch(
            detail_reference=str(detail_reference or ""),
            status=NOT_FOUND, bubble=None, candidates=(),
            reason=(
                "the reference is not a standard detail bubble reference"))
    number, drawing = parsed
    candidates = tuple(
        bubble for bubble in bubbles
        if bubble.detail_number == number
        and bubble.detail_reference
        and bubble.detail_reference.endswith("/" + drawing))
    if not candidates:
        return BubbleMatch(
            detail_reference=f"{number}/{drawing}", status=NOT_FOUND,
            bubble=None, candidates=(),
            reason=(
                "no bubble with this number/drawing pair was found on the "
                "scanned structural detail pages"))
    if preferred_page is not None:
        on_page = tuple(
            bubble for bubble in candidates
            if bubble.page_number == preferred_page)
        if len(on_page) == 1:
            return BubbleMatch(
                detail_reference=f"{number}/{drawing}", status=MATCHED,
                bubble=on_page[0], candidates=candidates,
                reason=(
                    f"the bubble is on the cited page {preferred_page}"))
        if len(on_page) > 1:
            return BubbleMatch(
                detail_reference=f"{number}/{drawing}", status=AMBIGUOUS,
                bubble=None, candidates=on_page,
                reason=(
                    f"more than one matching bubble exists on page "
                    f"{preferred_page}"))
    steel = tuple(
        bubble for bubble in candidates
        if bubble.page_number in _STEEL_DETAIL_PAGES)
    concrete = tuple(
        bubble for bubble in candidates
        if bubble.page_number in _CONCRETE_DETAIL_PAGES)
    if len(steel) == 1:
        return BubbleMatch(
            detail_reference=f"{number}/{drawing}", status=MATCHED,
            bubble=steel[0], candidates=candidates,
            reason="the bubble is on a steel detail sheet")
    if len(concrete) == 1:
        return BubbleMatch(
            detail_reference=f"{number}/{drawing}", status=MATCHED,
            bubble=concrete[0], candidates=candidates,
            reason="the bubble is on a concrete detail sheet")
    return BubbleMatch(
        detail_reference=f"{number}/{drawing}", status=AMBIGUOUS,
        bubble=None, candidates=candidates,
        reason=(
            "multiple matching bubbles exist and the cited page does not "
            "disambiguate them"))


def detail_region_bbox(
    bubble: DetailBubble, row_bubbles: Sequence[DetailBubble],
) -> tuple[float, float, float, float]:
    """The text region above a bubble, bounded by adjacent bubbles in its row."""
    cx, cy = bubble.centre
    row = [
        other for other in row_bubbles
        if other.bubble_id != bubble.bubble_id
        and abs(other.centre[1] - cy) <= 260]
    left = cx - 300
    right = cx + 300
    for other in row:
        ox = other.centre[0]
        if ox < cx:
            left = max(left, (ox + cx) / 2)
        else:
            right = min(right, (ox + cx) / 2)
    return (round(left, 2), round(cy - 350, 2), round(right, 2), round(cy + 8, 2))


def assign_words_to_bubbles(
    bubbles: Sequence[DetailBubble],
    words: Sequence[Mapping[str, Any]],
    *,
    page_number: int,
) -> dict[str, tuple[Mapping[str, Any], ...]]:
    """Assign OCR words to the detail region they sit above."""
    page_bubbles = [item for item in bubbles if item.page_number == page_number]
    assigned: dict[str, list[Mapping[str, Any]]] = {
        item.bubble_id: [] for item in page_bubbles}
    for word in words:
        wx, wy = _word_centre(word)
        candidates = []
        for bubble in page_bubbles:
            cx, cy = bubble.centre
            if not (cy - 350 <= wy <= cy + 8):
                continue
            horizontal = abs(wx - cx)
            if horizontal > 300:
                continue
            candidates.append((horizontal, bubble))
        if not candidates:
            continue
        candidates.sort(key=lambda item: item[0])
        best_distance, best = candidates[0]
        if len(candidates) > 1 and candidates[1][0] - best_distance < 80:
            # A word between two detail regions is not safely attributable.
            continue
        assigned[best.bubble_id].append(word)
    return {
        bubble_id: tuple(sorted(
            items, key=lambda item: (item["bbox_pt"][1], item["bbox_pt"][0])))
        for bubble_id, items in assigned.items()}
