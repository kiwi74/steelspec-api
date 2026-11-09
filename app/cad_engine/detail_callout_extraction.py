"""M37 — printed callout extraction from a verified detail region.

The structural details use printed size callouts (`180x70x8 CLEAT`, `250x90x10 PL`), fastener
callouts (`2 - M12 BOLTS`, `2 - M20 8.8/S CHEMSET`), weld callouts (`6mm FILLET WELD ALL
ROUND`), embedment notes (`DRILL 120 INTO CONC.`) and member/section notes.

This module groups the OCR words assigned to a detail region into lines and extracts those
callouts with their page-coordinate bboxes.  It never turns a nominal fastener size into a hole
diameter and never turns an absent weld callout into a no-weld instruction.
"""
from __future__ import annotations

import dataclasses
import re
from typing import Any, Iterable, Mapping, Sequence

__all__ = [
    "DetailCallout",
    "WordLine",
    "extract_callouts",
    "parse_size_callouts",
    "parse_thickness_callouts",
    "parse_fastener_callouts",
    "parse_weld_callouts",
    "parse_embedment_callouts",
    "SIZE",
    "THICKNESS",
    "FASTENER",
    "WELD",
    "EMBEDMENT",
]

SIZE = "SIZE"
THICKNESS = "THICKNESS"
FASTENER = "FASTENER"
WELD = "WELD"
EMBEDMENT = "EMBEDMENT"

_TYPE_WORDS = (
    "END PLATE", "BASE PLATE", "CAP PLATE", "TOP PLATE", "WEB CLEAT",
    "CLEAT", "PLATE", "FLAT BAR", "SHS", "RHS", "PFC", "UB", "UC", "EA",
    "PL", "FL",
)
_FASTENER_WORDS = (
    "CHEMICAL ANCHOR", "CHEMSETS", "CHEMSET", "COACH SCREWS", "COACH SCREW",
    "BOLTS", "BOLT", "SCREWS", "SCREW", "ANCHORS", "ANCHOR", "STUDS", "STUD",
)
_GRADE = re.compile(r"\b\d{1,2}\.\d{1,2}\s*/\s*[A-Z]\b")
_SIZE = re.compile(
    r"\b(\d{2,4})\s*[xX×]\s*(\d{1,4})(?:\s*[xX×]\s*(\d{1,3}))?(?![0-9])")
_THICKNESS = re.compile(
    r"\b(\d{1,2})\s*(?:mm)?\s*"
    r"(END PLATE|BASE PLATE|CAP PLATE|TOP PLATE|WEB CLEAT|CLEAT|PLATE|"
    r"FLAT BAR|PL|FL)\b", re.IGNORECASE)
_MM = re.compile(r"\b(\d{1,2})\s*mm\b", re.IGNORECASE)
_FASTENER = re.compile(
    r"\b(\d{1,2})\s*[-–]?\s*M\s*(\d{1,2})\b", re.IGNORECASE)
_WELD = re.compile(
    r"\b(\d{1,2})\s*mm\s*(FILLET|BUTT|PLUG|SPOT)?\s*WELD\b", re.IGNORECASE)
_WELD_BARE = re.compile(r"\b(PLUG WELD|FILLET WELD|BUTT WELD)\b", re.IGNORECASE)
_FWAR = re.compile(r"\bFWAR\b", re.IGNORECASE)
_DRILL = re.compile(r"\bDRILL\s*(\d{1,3})\b", re.IGNORECASE)
_EMBEDMENT = re.compile(
    r"\b(\d{1,3})\s*mm\s*MIN\.?\s*EMBEDMENT\b", re.IGNORECASE)


@dataclasses.dataclass(frozen=True)
class WordLine:
    text: str
    bbox: tuple[float, float, float, float]
    words: tuple[Mapping[str, Any], ...]
    y: float


@dataclasses.dataclass(frozen=True)
class DetailCallout:
    callout_id: str
    detail_reference: str
    page_number: int
    kind: str
    text: str
    bbox: tuple[float, float, float, float]
    parsed: dict[str, Any]
    word_bboxes: tuple[tuple[float, float, float, float], ...]
    status: str = "PRINTED"
    reason: str | None = None
    paired_callout_id: str | None = None
    paired_kind: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "callout_id": self.callout_id,
            "detail_reference": self.detail_reference,
            "page_number": self.page_number,
            "kind": self.kind,
            "text": self.text,
            "bbox": list(self.bbox),
            "parsed": dict(self.parsed),
            "word_bboxes": [list(item) for item in self.word_bboxes],
            "status": self.status,
            "reason": self.reason,
            "paired_callout_id": self.paired_callout_id,
            "paired_kind": self.paired_kind,
        }


def _bbox_union(
    boxes: Iterable[Sequence[float]],
) -> tuple[float, float, float, float]:
    values = [tuple(float(item) for item in box[:4]) for box in boxes]
    if not values:
        return (0.0, 0.0, 0.0, 0.0)
    return (
        min(item[0] for item in values), min(item[1] for item in values),
        max(item[2] for item in values), max(item[3] for item in values))


def _group_lines(
    words: Sequence[Mapping[str, Any]], *, tolerance: float = 6.0,
) -> tuple[WordLine, ...]:
    ordered = sorted(
        words, key=lambda word: (
            word["bbox_pt"][1], word["bbox_pt"][0]))
    groups: list[list[Mapping[str, Any]]] = []
    for word in ordered:
        bbox = word["bbox_pt"]
        if not groups:
            groups.append([word])
            continue
        last = groups[-1]
        last_y = sum(item["bbox_pt"][1] for item in last) / len(last)
        if abs(bbox[1] - last_y) <= tolerance:
            last.append(word)
        else:
            groups.append([word])
    lines: list[WordLine] = []
    for group in groups:
        group = sorted(group, key=lambda word: word["bbox_pt"][0])
        text = " ".join(str(word.get("text") or "") for word in group)
        lines.append(WordLine(
            text=text,
            bbox=_bbox_union([word["bbox_pt"] for word in group]),
            words=tuple(group),
            y=min(word["bbox_pt"][1] for word in group)))
    return tuple(lines)


def _type_word(text: str) -> str | None:
    upper = text.upper()
    for value in _TYPE_WORDS:
        if re.search(rf"\b{re.escape(value)}\b", upper):
            return value
    return None


def _fastener_word(text: str) -> str | None:
    upper = text.upper()
    for value in _FASTENER_WORDS:
        if re.search(rf"\b{re.escape(value)}\b", upper):
            return value
    return None


def _grade(text: str) -> str | None:
    match = _GRADE.search(text)
    return match.group(0).replace(" ", "") if match else None


def parse_size_callouts(text: str) -> list[dict[str, Any]]:
    output = []
    upper = text.upper()
    type_word = _type_word(text)
    non_plate_context = bool(re.search(
        r"\b(TIMBER|WASHER|STUD|STRAP|MEMBER|UB|UC|PFC|SHS|RHS|EA)\b",
        upper)) or "JOIST HANGER" in upper
    for match in _SIZE.finditer(text):
        length = int(match.group(1))
        width = int(match.group(2))
        thickness = int(match.group(3)) if match.group(3) else None
        if thickness is not None:
            dimension_form = "LxWxT"
        elif non_plate_context:
            dimension_form = "NON_PLATE"
        elif type_word in (
                "PL", "PLATE", "CLEAT", "FL", "FLAT BAR", "END PLATE",
                "BASE PLATE", "CAP PLATE", "TOP PLATE", "WEB CLEAT"):
            dimension_form = "PLANxTHK"
        else:
            dimension_form = "UNSPECIFIED"
        output.append({
            "length_mm": length,
            "width_mm": width,
            "thickness_mm": thickness,
            "dimension_form": dimension_form,
            "member_type": type_word,
            "non_plate_context": non_plate_context,
            "raw": match.group(0),
        })
    return output


def parse_thickness_callouts(text: str) -> list[dict[str, Any]]:
    output = []
    for match in _THICKNESS.finditer(text):
        output.append({
            "thickness_mm": int(match.group(1)),
            "member_type": match.group(2).upper(),
            "raw": match.group(0),
        })
    if not output:
        type_word = _type_word(text)
        if type_word:
            for match in _MM.finditer(text):
                output.append({
                    "thickness_mm": int(match.group(1)),
                    "member_type": type_word,
                    "raw": match.group(0),
                })
    return output


def parse_fastener_callouts(text: str) -> list[dict[str, Any]]:
    output = []
    for match in _FASTENER.finditer(text):
        output.append({
            "quantity": int(match.group(1)),
            "nominal_size": f"M{int(match.group(2))}",
            "grade": _grade(text),
            "fastener_type": _fastener_word(text),
            "raw": match.group(0),
        })
    return output


def parse_weld_callouts(text: str) -> list[dict[str, Any]]:
    output = []
    upper = text.upper()
    extent = None
    if "ALL ROUND" in upper or "ALL-ROUND" in upper:
        extent = "all round"
    elif "CONTINUOUS" in upper:
        extent = "continuous"
    elif "ALONG" in upper:
        extent = "along"
    for match in _WELD.finditer(text):
        output.append({
            "size_mm": int(match.group(1)),
            "weld_type": (match.group(2) or "weld").lower(),
            "extent": extent,
            "raw": match.group(0),
        })
    if not output:
        for match in _WELD_BARE.finditer(text):
            output.append({
                "size_mm": None,
                "weld_type": match.group(1).split()[0].lower(),
                "extent": extent,
                "raw": match.group(1),
            })
    if not output and _FWAR.search(text):
        output.append({
            "size_mm": None, "weld_type": "fillet", "extent": extent,
            "raw": "FWAR",
            "note": "FWAR is read as a full fillet weld notation; no size is printed.",
        })
    return output


def parse_embedment_callouts(text: str) -> list[dict[str, Any]]:
    output = []
    for match in _DRILL.finditer(text):
        output.append({
            "embedment_mm": int(match.group(1)),
            "raw": match.group(0),
        })
    for match in _EMBEDMENT.finditer(text):
        output.append({
            "embedment_mm": int(match.group(1)),
            "raw": match.group(0),
        })
    return output


def extract_callouts(
    *,
    bubble: Any,
    words: Sequence[Mapping[str, Any]],
    page_number: int,
) -> tuple[DetailCallout, ...]:
    """Extract printed callouts from the words assigned to one detail region."""
    if not bubble.detail_reference:
        return ()
    lines = _group_lines(words)
    callouts: list[DetailCallout] = []
    seen: set[tuple[str, str]] = set()

    def add(kind: str, line: WordLine, parsed: dict[str, Any],
            extra_lines: Sequence[WordLine] = ()) -> None:
        key = (kind, str(parsed.get("raw") or "") + "@" +
               f"{line.bbox[0]:.1f},{line.bbox[1]:.1f}")
        if key in seen:
            return
        seen.add(key)
        boxes = [line.bbox] + [item.bbox for item in extra_lines]
        callouts.append(DetailCallout(
            callout_id=(
                f"C{pageslug(bubble.page_number)}-"
                f"{bubble.bubble_id.split('-')[-1]}-{len(callouts) + 1:02d}"),
            detail_reference=bubble.detail_reference,
            page_number=page_number,
            kind=kind,
            text=" | ".join([line.text] + [item.text for item in extra_lines]),
            bbox=_bbox_union(boxes),
            parsed=dict(parsed),
            word_bboxes=tuple(
                tuple(word["bbox_pt"])
                for item in (line, *extra_lines) for word in item.words)))

    for index, line in enumerate(lines):
        next_lines = lines[index + 1:index + 2]
        for parsed in parse_size_callouts(line.text):
            add(SIZE, line, parsed, next_lines)
        for parsed in parse_thickness_callouts(line.text):
            add(THICKNESS, line, parsed, next_lines)
        for parsed in parse_fastener_callouts(line.text):
            # grade and type may be on the next line of the same callout block
            context = " ".join([line.text] + [item.text for item in next_lines])
            parsed = dict(parsed)
            if not parsed["grade"]:
                parsed["grade"] = _grade(context)
            if not parsed["fastener_type"]:
                parsed["fastener_type"] = _fastener_word(context)
            add(FASTENER, line, parsed, next_lines)
        for parsed in parse_weld_callouts(line.text):
            add(WELD, line, parsed, next_lines)
        for parsed in parse_embedment_callouts(line.text):
            add(EMBEDMENT, line, parsed, next_lines)
    # Fastener and weld callouts usually sit beside the plate/cleat callout they
    # qualify.  Record that pairing; the binding layer uses it as the preferred
    # entity anchor.
    paired: list[DetailCallout] = []
    for callout in callouts:
        if callout.kind not in (FASTENER, WELD):
            paired.append(callout)
            continue
        anchors = [
            item for item in callouts
            if item.kind in (SIZE, THICKNESS)
            and item.callout_id != callout.callout_id]
        best: tuple[float, DetailCallout] | None = None
        callout_y = (callout.bbox[1] + callout.bbox[3]) / 2
        for anchor in anchors:
            anchor_y = (anchor.bbox[1] + anchor.bbox[3]) / 2
            if abs(anchor_y - callout_y) > 24:
                continue
            if anchor.bbox[2] < callout.bbox[0] or anchor.bbox[0] > callout.bbox[2]:
                continue
            distance = abs(anchor_y - callout_y)
            if best is None or distance < best[0]:
                best = (distance, anchor)
        if best is not None:
            paired.append(dataclasses.replace(
                callout,
                paired_callout_id=best[1].callout_id,
                paired_kind=best[1].kind))
        else:
            paired.append(callout)
    return tuple(paired)


def pageslug(page_number: int) -> str:
    return f"P{page_number:02d}"
