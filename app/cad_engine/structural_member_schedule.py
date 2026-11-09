"""M1.23 — structural member schedule extraction and traceability.

WHAT THIS MODULE IS
-------------------
A reusable, versioned capability for turning the OCR findings of a raster
drawing sheet into a row/column-reconstructed STRUCTURAL MEMBER SCHEDULE, and
for comparing that schedule with frozen fabrication evidence without ever
promoting a section-family similarity into a member identity.

It is deliberately narrow:

  * it reads OCR observations that the caller supplies (text + normalised
    bounding box + confidence + scale) and reconstructs schedule panels and
    rows from their geometry;
  * it records every field with its own STATUS, so "the schedule does not
    carry a length column" is distinguishable from "the length was not read";
  * a member mark that was not observed is left ``None``.  A conflicting
    reading is left ``None`` with the variants preserved.  Nothing is filled
    in from a neighbouring row, a section family, a convention or a majority
    vote;
  * cross-sheet consolidation may CORROBORATE a mark that was observed on
    another sheet of the same set, but it never invents one and it keeps the
    per-sheet evidence addressable;
  * the A007 comparison can return ``SECTION_FAMILY_ONLY``.  It cannot return
    an association unless explicit evidence (a matching mark, an explicit
    drawing reference, an engineer-provided mapping or unambiguous location
    and dimension evidence) is present.

It does not render pages, call a model, read Storage or touch the database.
The caller owns acquisition; this module owns the representation and the
rules.  It imports only the standard library.

REPRESENTATION VERSION
----------------------
SCHEMA  ``steelspec-structural-member-schedule-1``
VERSION ``1.0.0``

FIELD STATUS VOCABULARY
-----------------------
OBSERVED                 read from at least one OCR observation
NOT_OBSERVED             the schedule has the column/field, but this row did
                         not yield a value
AMBIGUOUS                read only as an OCR variant, or the readings differ
                         in a way that was not resolvable
CONFLICTED               two or more direct readings disagree; no value is
                         asserted
NOT_PRESENT_IN_SCHEDULE  the schedule itself has no such column/field
UNPARSED                 text was observed but no section designation parsed

ROW STATUS VOCABULARY
---------------------
EXTRACTED   mark and description both observed and no conflict
PARTIAL     one of mark/description is missing
AMBIGUOUS   a field is ambiguous or the section text did not parse
CONFLICTED  a direct reading disagrees with another direct reading

The module is written so that a verifier can check every asserted value
against the observation it cites.  It is not an engineering-approved
fabrication model and says so in its output.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any, Mapping, Sequence

__all__ = [
    "SCHEMA",
    "VERSION",
    "FIELD_STATUSES",
    "ROW_STATUSES",
    "PAGE_CLASSES",
    "SECTION_KINDS",
    "PANEL_KINDS",
    "MEMBER_PANEL_KINDS",
    "BBox",
    "Observation",
    "observations_from_ocr",
    "normalize_text",
    "normalize_mark",
    "parse_member_mark",
    "split_mark_prefix",
    "parse_sections",
    "select_section",
    "find_schedule_titles",
    "detect_schedule_panels",
    "classify_page",
    "reconstruct_panel_rows",
    "extract_member_schedule",
    "consolidate_rows",
    "schedule_fingerprint",
    "validate_schedule_structure",
    "compare_a007_to_structural",
    "traceability_fingerprint",
    "A007_SEARCH_PATTERNS",
    "search_a007_evidence",
    "find_section_observations",
]

SCHEMA = "steelspec-structural-member-schedule-1"
VERSION = "1.0.0"

FIELD_STATUSES = (
    "OBSERVED",
    "NOT_OBSERVED",
    "AMBIGUOUS",
    "CONFLICTED",
    "NOT_PRESENT_IN_SCHEDULE",
    "UNPARSED",
)
ROW_STATUSES = ("EXTRACTED", "PARTIAL", "AMBIGUOUS", "CONFLICTED")
PAGE_CLASSES = (
    "COVER",
    "NOTES",
    "PLAN",
    "CONCRETE_DETAIL",
    "STEEL_DETAIL",
    "UNKNOWN",
)
SECTION_KINDS = (
    "STEEL_OPEN_SECTION",
    "STEEL_HOLLOW_SECTION",
    "STEEL_PLATE",
    "TIMBER",
    "CONCRETE_OR_MASONRY",
    "MIXED",
    "UNPARSED",
)
PANEL_KINDS = ("BEAM", "COLUMN", "FOUNDATION", "FLOOR", "WALL")
MEMBER_PANEL_KINDS = ("BEAM", "COLUMN")

#: A mark is a short alphanumeric token read from the schedule's mark column.
#: The pattern is deliberately generic: the capability is not tied to this
#: project's B/C/R/FJ vocabulary.  It is only ever applied to observations
#: that sit in the panel's MARK column, never to descriptive text.
MARK_RE = re.compile(r"^[A-Z]{1,3}\d{1,3}$")
MARK_PREFIX_RE = re.compile(r"^([A-Z]{1,3}\d{1,3})(?:\s+|$)(.*)$")
VARIANT_RE = re.compile(r"^[A-Z]{1,3}\d{0,3}$")
SHEET_RE = re.compile(r"^S\d{3}$")
REVISION_RE = re.compile(r"^[A-Z]$")

_TRANSLATE = str.maketrans({
    "×": "x",   # multiplication sign
    "✕": "x",
    "⨯": "x",
    "Х": "X",   # Cyrillic capital Ha
    "х": "x",   # Cyrillic small ha
    "М": "M",   # Cyrillic capital Em
    "м": "M",
    "О": "O",
    "о": "o",
    "Ø": "0",   # slashed zero used by this drawing set
    "ø": "0",
    "–": "-",
    "—": "-",
    "−": "-",
})


def normalize_text(text: Any) -> str:
    """Uppercase, unify drawing glyphs and collapse whitespace.

    Normalisation is for MATCHING ONLY.  Raw observation text is always kept
    alongside it, so a normalised reading can never be mistaken for what the
    page actually printed.
    """
    value = unicodedata.normalize("NFKC", str(text or ""))
    value = value.translate(_TRANSLATE)
    value = value.upper()
    value = value.replace("°", "0")
    value = re.sub(r"\s+", " ", value).strip()
    return value


def normalize_mark(text: Any) -> str:
    return normalize_text(text).replace(" ", "")


def parse_member_mark(text: Any) -> str | None:
    """Return the whole token when it is a member-mark shape, else None."""
    token = normalize_mark(text)
    return token if MARK_RE.fullmatch(token) else None


def split_mark_prefix(text: Any) -> tuple[str | None, str]:
    """Split a combined OCR token such as ``B4 2/140x45 SG8``.

    Returns ``(mark, remainder)``.  The mark is only returned when the token
    BEGINS with a mark-shaped word; a description that merely contains a
    mark-shaped word is not split.
    """
    normalised = normalize_text(text)
    match = MARK_PREFIX_RE.match(normalised)
    if not match:
        return None, normalised
    return match.group(1), match.group(2).strip()


@dataclass(frozen=True)
class BBox:
    """Normalised bounding box, Vision convention (origin bottom-left)."""

    x: float
    y: float
    w: float
    h: float

    def __post_init__(self) -> None:
        for name in ("x", "y", "w", "h"):
            value = getattr(self, name)
            if not isinstance(value, (int, float)) or value != value:
                raise ValueError(f"bbox {name} must be a finite number")
        if self.w < 0 or self.h < 0:
            raise ValueError("bbox width/height must be non-negative")

    @property
    def center_x(self) -> float:
        return self.x + self.w / 2.0

    @property
    def center_y(self) -> float:
        return self.y + self.h / 2.0

    @property
    def x1(self) -> float:
        return self.x + self.w

    @property
    def y1(self) -> float:
        return self.y + self.h

    def union(self, other: "BBox") -> "BBox":
        x0 = min(self.x, other.x)
        y0 = min(self.y, other.y)
        x1 = max(self.x1, other.x1)
        y1 = max(self.y1, other.y1)
        return BBox(x0, y0, x1 - x0, y1 - y0)

    def to_dict(self, *, top_origin: bool = False) -> dict[str, float]:
        if top_origin:
            return {"x": self.x, "y_top": 1.0 - self.y1,
                    "w": self.w, "h": self.h}
        return {"x": self.x, "y": self.y, "w": self.w, "h": self.h}

    def to_pixels(self, width: int, height: int) -> dict[str, int]:
        return {
            "x0": int(round(self.x * width)),
            "y0_top": int(round((1.0 - self.y1) * height)),
            "x1": int(round(self.x1 * width)),
            "y1_top": int(round((1.0 - self.y) * height)),
        }

    @classmethod
    def from_ocr(cls, item: Mapping[str, Any]) -> "BBox":
        return cls(float(item["x"]), float(item["y"]),
                   float(item["w"]), float(item["h"]))


@dataclass(frozen=True)
class Observation:
    """One OCR reading, addressed by page, scale and its index in that file."""

    page: int
    scale: str
    text: str
    confidence: float
    bbox: BBox
    source_file: str
    source_sha256: str
    index: int

    @property
    def observation_id(self) -> str:
        return f"p{self.page:02d}-{self.scale}-{self.index:04d}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "observation_id": self.observation_id,
            "page": self.page,
            "scale": self.scale,
            "text": self.text,
            "normalized_text": normalize_text(self.text),
            "confidence": round(float(self.confidence), 6),
            "bbox_normalized": self.bbox.to_dict(),
            "bbox_top_origin": self.bbox.to_dict(top_origin=True),
            "source_file": self.source_file,
            "source_sha256": self.source_sha256,
            "index": self.index,
        }


def observations_from_ocr(
    page: int,
    scale: str,
    payload: Mapping[str, Any],
    *,
    source_file: str,
    source_sha256: str,
) -> list[Observation]:
    """Convert one Vision OCR JSON payload into observations.

    Observations without a usable box are skipped rather than guessed.  The
    index is retained so every reading can be traced back to its source file.
    """
    out: list[Observation] = []
    for index, item in enumerate(payload.get("observations", [])):
        try:
            bbox = BBox.from_ocr(item)
        except (KeyError, TypeError, ValueError):
            continue
        text = str(item.get("text", ""))
        if not text.strip():
            continue
        try:
            confidence = float(item.get("confidence", 0.0))
        except (TypeError, ValueError):
            confidence = 0.0
        out.append(Observation(
            page=page,
            scale=scale,
            text=text,
            confidence=confidence,
            bbox=bbox,
            source_file=source_file,
            source_sha256=source_sha256,
            index=index,
        ))
    return out


# ---------------------------------------------------------------------------
# Section / profile parsing
# ---------------------------------------------------------------------------

_OPEN_SECTION_RE = re.compile(
    r"\b(\d{2,3})\s*[xX]\s*(\d{2,3})\s*(PFC|UB|UC|EA|UA|TFB|WB)\b")
_DEPTH_SECTION_RE = re.compile(
    r"\b(\d{2,3})\s*(PFC|UB|UC|EA|UA|TFB|WB)\s*(\d+(?:\.\d+)?)?\b")
_HOLLOW_3_RE = re.compile(
    r"\b(\d{2,3})\s*[xX]\s*(\d{2,3})\s*[xX]\s*(\d+(?:\.\d+)?)\s*"
    r"(SHS|RHS|CHS)\b")
_HOLLOW_2_RE = re.compile(
    r"\b(\d{2,3})\s*[xX]\s*(\d+(?:\.\d+)?)\s*(SHS|RHS|CHS)\b")
_RHJ_RE = re.compile(
    r"\b(\d{2,3})\s*[xX]\s*(\d{2,3})\s*[xX]\s*(\d+(?:\.\d+)?)\s*RHJ\b")
_PLATE_3_RE = re.compile(
    r"\b(\d{2,3})\s*[xX]\s*(\d{2,3})\s*[xX]\s*(\d+(?:\.\d+)?)\s*"
    r"(PL|FL|CLEAT)\b")
_PLATE_2_RE = re.compile(
    r"\b(\d{2,3})\s*[xX]\s*(\d+(?:\.\d+)?)\s*(PL|FL|CLEAT)\b")
_TIMBER_COUNT_RE = re.compile(
    r"\b(\d+)\s*/\s*(\d{2,3})\s*[xX]\s*(\d{2,3})\s*SG8\b")
_TIMBER_RE = re.compile(r"\b(\d{2,3})\s*[xX]\s*(\d{2,3})\s*SG8\b")
_TIMBER_PLAIN_RE = re.compile(
    r"\b(\d+)\s*/\s*(\d{2,3})\s*[xX]\s*(\d{2,3})\b")
_CONCRETE_RE = re.compile(
    r"\b(BLOCK|CONC|CONCRETE|PAD|FOOTING|LINTEL|MASONRY|SENTON)\b")


def _number(value: str | None) -> float | int | None:
    if value is None or value == "":
        return None
    number = float(value)
    return int(number) if number.is_integer() else number


def _designation(text: str) -> str:
    return re.sub(r"\s+", "", normalize_text(text))


def _component_comparison_key(component: Mapping[str, Any]) -> tuple:
    """A comparison key that treats compatible OCR readings as one component.

    A lost ``SG8`` suffix does not turn a timber member into a different
    member, and punctuation around a concrete description is not a different
    schedule row.  The DISPLAYED component keeps its original designation;
    this key is only for deciding whether two readings conflict.
    """
    kind = component.get("kind")
    family = component.get("family")
    designation = str(component.get("designation") or "")
    if kind == "TIMBER":
        family = "TIMBER"
        designation = re.sub(r"SG8$", "", designation)
    elif kind == "CONCRETE_OR_MASONRY":
        designation = re.sub(r"[^A-Z0-9]", "", normalize_text(designation))
    return (kind, family, designation)


def parse_sections(description: Any) -> list[dict[str, Any]]:
    """Parse every section designation in a schedule description.

    A description can state more than one component (for example a built-up
    timber beam with a steel plate).  All components are returned; the caller
    decides which is primary.  No component is inferred from a section family
    or a neighbouring row.
    """
    text = normalize_text(description)
    found: list[dict[str, Any]] = []

    def add(payload: dict[str, Any], span: tuple[int, int]) -> None:
        payload["span"] = [span[0], span[1]]
        found.append(payload)

    for match in _HOLLOW_3_RE.finditer(text):
        add({
            "kind": "STEEL_HOLLOW_SECTION",
            "family": match.group(4),
            "designation": _designation(match.group(0)),
            "nominal_depth_mm": _number(match.group(1)),
            "nominal_width_mm": _number(match.group(2)),
            "thickness_mm": _number(match.group(3)),
            "raw": match.group(0),
        }, match.span())

    for match in _RHJ_RE.finditer(text):
        add({
            "kind": "STEEL_HOLLOW_SECTION",
            "family": "RHJ",
            "designation": _designation(match.group(0)),
            "nominal_depth_mm": _number(match.group(1)),
            "nominal_width_mm": _number(match.group(2)),
            "thickness_mm": _number(match.group(3)),
            "raw": match.group(0),
        }, match.span())

    for match in _HOLLOW_2_RE.finditer(text):
        add({
            "kind": "STEEL_HOLLOW_SECTION",
            "family": match.group(3),
            "designation": _designation(match.group(0)),
            "nominal_depth_mm": _number(match.group(1)),
            "nominal_width_mm": _number(match.group(1)),
            "thickness_mm": _number(match.group(2)),
            "raw": match.group(0),
        }, match.span())

    for match in _OPEN_SECTION_RE.finditer(text):
        add({
            "kind": "STEEL_OPEN_SECTION",
            "family": match.group(3),
            "designation": _designation(match.group(0)),
            "nominal_depth_mm": _number(match.group(1)),
            "nominal_width_mm": _number(match.group(2)),
            "thickness_mm": None,
            "raw": match.group(0),
        }, match.span())

    for match in _DEPTH_SECTION_RE.finditer(text):
        # Skip if this span was already captured as a width x depth form.
        if any(span[0] <= match.start() < span[1]
               for span in (item["span"] for item in found)):
            continue
        add({
            "kind": "STEEL_OPEN_SECTION",
            "family": match.group(2),
            "designation": _designation(match.group(0)),
            "nominal_depth_mm": _number(match.group(1)),
            "nominal_width_mm": None,
            "thickness_mm": None,
            "weight_code": match.group(3),
            "raw": match.group(0),
        }, match.span())

    for match in _PLATE_3_RE.finditer(text):
        add({
            "kind": "STEEL_PLATE",
            "family": match.group(4),
            "designation": _designation(match.group(0)),
            "nominal_depth_mm": _number(match.group(2)),
            "nominal_width_mm": _number(match.group(1)),
            "thickness_mm": _number(match.group(3)),
            "raw": match.group(0),
        }, match.span())

    for match in _PLATE_2_RE.finditer(text):
        if any(span[0] <= match.start() < span[1]
               for span in (item["span"] for item in found)):
            continue
        add({
            "kind": "STEEL_PLATE",
            "family": match.group(3),
            "designation": _designation(match.group(0)),
            "nominal_depth_mm": None,
            "nominal_width_mm": _number(match.group(1)),
            "thickness_mm": _number(match.group(2)),
            "raw": match.group(0),
        }, match.span())

    for match in _TIMBER_COUNT_RE.finditer(text):
        add({
            "kind": "TIMBER",
            "family": "SG8",
            "designation": _designation(match.group(0)),
            "count": _number(match.group(1)),
            "nominal_depth_mm": _number(match.group(2)),
            "nominal_width_mm": _number(match.group(3)),
            "thickness_mm": None,
            "raw": match.group(0),
        }, match.span())

    for match in _TIMBER_RE.finditer(text):
        if any(span[0] <= match.start() < span[1]
               for span in (item["span"] for item in found)):
            continue
        add({
            "kind": "TIMBER",
            "family": "SG8",
            "designation": _designation(match.group(0)),
            "nominal_depth_mm": _number(match.group(1)),
            "nominal_width_mm": _number(match.group(2)),
            "thickness_mm": None,
            "raw": match.group(0),
        }, match.span())

    for match in _TIMBER_PLAIN_RE.finditer(text):
        if any(span[0] <= match.start() < span[1]
               for span in (item["span"] for item in found)):
            continue
        add({
            "kind": "TIMBER",
            "family": "UNSPECIFIED",
            "designation": _designation(match.group(0)),
            "count": _number(match.group(1)),
            "nominal_depth_mm": _number(match.group(2)),
            "nominal_width_mm": _number(match.group(3)),
            "thickness_mm": None,
            "raw": match.group(0),
        }, match.span())

    if not found and _CONCRETE_RE.search(text):
        match = _CONCRETE_RE.search(text)
        add({
            "kind": "CONCRETE_OR_MASONRY",
            "family": match.group(1),
            "designation": text,
            "nominal_depth_mm": None,
            "nominal_width_mm": None,
            "thickness_mm": None,
            "raw": match.group(0),
        }, match.span())

    # Deduplicate identical spans (a three-number hollow section also matches
    # the two-number pattern at a different start; the span guard above keeps
    # the more specific reading only).
    unique: list[dict[str, Any]] = []
    seen: set[tuple[int, int]] = set()
    for item in sorted(found, key=lambda item: item["span"]):
        key = (item["span"][0], item["span"][1])
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique


def select_section(description: Any) -> dict[str, Any]:
    """Choose the primary section for one description.

    Returns a field-shaped payload with ``value``, ``status``, ``kind``,
    ``family``, dimensions and the complete component list.  A description
    with two different families is marked ``MIXED``, not collapsed.
    """
    components = parse_sections(description)
    if not components:
        return {
            "value": None,
            "status": "UNPARSED" if normalize_text(description) else "NOT_OBSERVED",
            "kind": "UNPARSED",
            "family": None,
            "nominal_depth_mm": None,
            "nominal_width_mm": None,
            "thickness_mm": None,
            "components": [],
        }

    primary = components[0]
    kinds = {item["kind"] for item in components}
    kind = primary["kind"] if len(kinds) == 1 else "MIXED"
    if kind == "MIXED" and len({item["family"] for item in components}) == 1:
        kind = primary["kind"]
    return {
        "value": primary["designation"],
        "status": "OBSERVED",
        "kind": kind,
        "family": primary["family"],
        "nominal_depth_mm": primary.get("nominal_depth_mm"),
        "nominal_width_mm": primary.get("nominal_width_mm"),
        "thickness_mm": primary.get("thickness_mm"),
        "components": [
            {key: value for key, value in item.items() if key != "span"}
            for item in components
        ],
    }


# ---------------------------------------------------------------------------
# Page / panel detection
# ---------------------------------------------------------------------------

_TITLE_ALIASES = {
    "BEAM": ("BEAM SCHEDULE",),
    "COLUMN": ("COLUMN SCHEDULE", "COLMN SCHEDULE", "COLMN CCHEHS"),
    "FOUNDATION": ("FOUNDATION SCHEDULE",),
    "FLOOR": ("FLOOR SCHEDULE",),
    "WALL": ("WALL SCHEDULE",),
}


def _schedule_title_kind(text: Any) -> str | None:
    normalised = normalize_text(text)
    compact = normalised.replace(" ", "")
    for kind, aliases in _TITLE_ALIASES.items():
        for alias in aliases:
            if compact == alias.replace(" ", ""):
                return kind
    if "SCHEDULE" not in normalised:
        return None
    if "FOUNDATION" in normalised:
        return "FOUNDATION"
    if "FLOOR" in normalised:
        return "FLOOR"
    if "WALL" in normalised:
        return "WALL"
    if "BEAM" in normalised:
        return "BEAM"
    if "COLUMN" in normalised or "COLMN" in normalised:
        return "COLUMN"
    return None


def find_schedule_titles(
    observations: Sequence[Observation]) -> list[dict[str, Any]]:
    """Locate schedule title anchors, deduplicated across OCR scales."""
    scale_rank = {"100dpi": 0, "200dpi": 1, "300dpi": 2}
    ordered = sorted(
        observations,
        key=lambda item: (-scale_rank.get(item.scale, -1),
                          -float(item.confidence), -item.bbox.h, item.index),
    )
    titles: list[dict[str, Any]] = []
    for observation in ordered:
        kind = _schedule_title_kind(observation.text)
        if kind is None:
            continue
        duplicate = any(
            title["kind"] == kind
            and abs(title["bbox"].center_x - observation.bbox.center_x) < 0.02
            and abs(title["bbox"].center_y - observation.bbox.center_y) < 0.02
            for title in titles
        )
        if duplicate:
            continue
        titles.append({
            "kind": kind,
            "text": observation.text,
            "normalized_text": normalize_text(observation.text),
            "bbox": observation.bbox,
            "scale": observation.scale,
            "observation_id": observation.observation_id,
            "confidence": observation.confidence,
        })
    return sorted(titles, key=lambda item: (item["bbox"].x, -item["bbox"].y))


@dataclass(frozen=True)
class Panel:
    page: int
    sheet: str | None
    kind: str
    title_text: str
    title_observation_id: str
    bbox: BBox
    in_scope: bool

    @property
    def panel_id(self) -> str:
        return f"{self.sheet or 'P' + str(self.page)}-{self.kind}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "panel_id": self.panel_id,
            "page": self.page,
            "sheet": self.sheet,
            "kind": self.kind,
            "title_text": self.title_text,
            "title_observation_id": self.title_observation_id,
            "bbox_normalized": self.bbox.to_dict(),
            "bbox_top_origin": self.bbox.to_dict(top_origin=True),
            "in_scope": self.in_scope,
        }


def detect_schedule_panels(
    page: int,
    sheet: str | None,
    observations: Sequence[Observation],
    *,
    panel_width: float = 0.115,
) -> list[Panel]:
    """Reconstruct schedule panels from title anchors and column geometry.

    A panel begins just left of its title and is one schedule width wide.  The
    width is a normalised page fraction, not a template for one drawing set:
    it covers the mark and description columns of the schedules in this
    capability's evidence without reaching into a neighbouring schedule's
    mark column.

    The y-range runs from just below the title down to the next schedule title
    whose anchor is horizontally near the same column (a schedule stacked
    directly below another), or to the page margin.  Horizontal proximity of
    the TITLE anchors — not overlap of their bounding boxes — is what bounds a
    stacked schedule, because the entry columns of two stacked schedules often
    share the same x position.
    """
    titles = find_schedule_titles(observations)
    panels: list[Panel] = []
    for title in titles:
        x0 = max(0.0, title["bbox"].x - 0.035)
        x1 = min(1.0, x0 + panel_width)
        y_max = title["bbox"].y - 0.008
        below = [
            other["bbox"].y for other in titles
            if other["bbox"].y < title["bbox"].y - 0.005
            and abs(other["bbox"].center_x
                    - title["bbox"].center_x) <= 0.08
        ]
        y_min = (min(below) - 0.005) if below else 0.02
        if y_min >= y_max:
            y_min = max(0.0, y_max - 0.05)
        bbox = BBox(x0, y_min, x1 - x0, y_max - y_min)
        panels.append(Panel(
            page=page,
            sheet=sheet,
            kind=title["kind"],
            title_text=title["text"],
            title_observation_id=title["observation_id"],
            bbox=bbox,
            in_scope=title["kind"] in MEMBER_PANEL_KINDS,
        ))
    # Keep one panel per kind at the same position; leave genuinely repeated
    # schedules as separate panels.
    unique: list[Panel] = []
    for panel in panels:
        if any(existing.kind == panel.kind
               and abs(existing.bbox.center_x - panel.bbox.center_x) < 0.02
               and abs(existing.bbox.center_y - panel.bbox.center_y) < 0.02
               for existing in unique):
            continue
        unique.append(panel)
    return unique


def _panel_observations(
    panel: Panel,
    observations: Sequence[Observation],
) -> list[Observation]:
    title_ids = {
        title["observation_id"]
        for title in find_schedule_titles(observations)
    }
    selected: list[Observation] = []
    for observation in observations:
        if observation.observation_id in title_ids:
            continue
        if _schedule_title_kind(observation.text) is not None:
            continue
        if not (panel.bbox.x <= observation.bbox.x <= panel.bbox.x1):
            continue
        if not (panel.bbox.y <= observation.bbox.center_y <= panel.bbox.y1):
            continue
        selected.append(observation)
    return selected


@dataclass(frozen=True)
class PageIdentity:
    page: int
    sheet: str | None
    revision: str | None
    observed_sheet: str | None
    observed_revision: str | None
    observed_title: str | None
    page_class: str
    identity_status: str
    manifest: Mapping[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "page": self.page,
            "sheet": self.sheet,
            "revision": self.revision,
            "observed_sheet": self.observed_sheet,
            "observed_revision": self.observed_revision,
            "observed_title": self.observed_title,
            "page_class": self.page_class,
            "identity_status": self.identity_status,
            "manifest_title": self.manifest.get("title"),
            "page_image": self.manifest.get("page_image"),
            "page_image_sha256": self.manifest.get("page_image_sha256"),
        }


def classify_page(
    page: int,
    observations: Sequence[Observation],
    manifest: Mapping[str, Any],
) -> PageIdentity:
    """Derive the sheet identity from the page itself and compare it to the
    manifest.  The manifest never supplies a value the page did not show; it
    is only used to state agreement or disagreement.
    """
    sheet_candidates = sorted(
        [item for item in observations
         if SHEET_RE.fullmatch(normalize_text(item.text))
         and item.bbox.y < 0.10 and item.bbox.x > 0.80],
        key=lambda item: (-float(item.confidence), item.bbox.y,
                          -item.bbox.x),
    )
    revision_candidates = sorted(
        [item for item in observations
         if REVISION_RE.fullmatch(normalize_text(item.text))
         and item.bbox.y < 0.07 and item.bbox.x > 0.94],
        key=lambda item: (-float(item.confidence), item.bbox.y,
                          -item.bbox.x),
    )
    observed_sheet = (normalize_text(sheet_candidates[0].text)
                      if sheet_candidates else None)
    observed_revision = (normalize_text(revision_candidates[0].text)
                         if revision_candidates else None)

    title_texts: list[str] = []
    for item in sorted(observations, key=lambda item: -item.bbox.y):
        if item.bbox.x < 0.85 or not 0.08 <= item.bbox.y <= 0.18:
            continue
        text = normalize_text(item.text)
        if text and text not in title_texts:
            title_texts.append(text)
    observed_title = " ".join(title_texts) if title_texts else None

    manifest_sheet = manifest.get("sheet")
    manifest_revision = manifest.get("revision")
    if observed_sheet and manifest_sheet:
        status = ("OBSERVED_MATCH" if observed_sheet == manifest_sheet
                  else "OBSERVED_CONFLICT")
    elif observed_sheet:
        status = "OBSERVED_ONLY"
    elif manifest_sheet:
        status = "MANIFEST_ONLY"
    else:
        status = "UNIDENTIFIED"

    sheet = observed_sheet or manifest_sheet
    revision = observed_revision or manifest_revision
    if sheet is None:
        page_class = "COVER"
    elif sheet == "S001":
        page_class = "NOTES"
    elif sheet.startswith("S1"):
        page_class = "PLAN"
    elif sheet.startswith("S3"):
        page_class = "CONCRETE_DETAIL"
    elif sheet.startswith("S4"):
        page_class = "STEEL_DETAIL"
    else:
        page_class = "UNKNOWN"

    return PageIdentity(
        page=page,
        sheet=sheet,
        revision=revision,
        observed_sheet=observed_sheet,
        observed_revision=observed_revision,
        observed_title=observed_title,
        page_class=page_class,
        identity_status=status,
        manifest=manifest,
    )


# ---------------------------------------------------------------------------
# Row reconstruction
# ---------------------------------------------------------------------------

_SCALE_RANK = {"100dpi": 0, "200dpi": 1, "300dpi": 2}


def _cluster_by_y(
    observations: Sequence[Observation],
    tolerance: float = 0.0075,
) -> list[list[Observation]]:
    ordered = sorted(observations,
                     key=lambda item: (-item.bbox.center_y, item.bbox.x))
    clusters: list[list[Observation]] = []
    for observation in ordered:
        if clusters:
            mean_y = sum(item.bbox.center_y
                         for item in clusters[-1]) / len(clusters[-1])
            if abs(observation.bbox.center_y - mean_y) <= tolerance:
                clusters[-1].append(observation)
                continue
        clusters.append([observation])
    return clusters


def _field(value: Any, status: str, **extra: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {"value": value, "status": status}
    payload.update(extra)
    return payload


def _observation_ref(observation: Observation) -> dict[str, Any]:
    return {
        "observation_id": observation.observation_id,
        "scale": observation.scale,
        "text": observation.text,
        "normalized_text": normalize_text(observation.text),
        "confidence": round(float(observation.confidence), 6),
        "bbox_normalized": observation.bbox.to_dict(),
        "source_file": observation.source_file,
        "source_sha256": observation.source_sha256,
    }


def _looks_like_mark_variant(text: Any) -> bool:
    token = normalize_mark(text)
    return bool(token) and len(token) <= 6 and bool(
        VARIANT_RE.fullmatch(token)) and not bool(MARK_RE.fullmatch(token))


def _select_description(
    candidates: Sequence[tuple[str, Observation]],
) -> dict[str, Any]:
    """Choose the best description reading and record every alternative.

    A parseable designation outranks an unparseable one; confidence and the
    source scale break ties; text length breaks the remaining ties.

    Two readings conflict only when their component sets are INCOMPARABLE.  A
    reading that lost a component to OCR (its set is a subset of the richer
    reading's set) is a partial reading, not a contradiction; the richer
    reading is selected and the alternatives are preserved.
    """
    cleaned: list[tuple[str, str, Observation]] = []
    for text, observation in candidates:
        normalised = normalize_text(text)
        if not normalised:
            continue
        cleaned.append((normalised, text, observation))
    if not cleaned:
        return _field(None, "NOT_OBSERVED", observed=[], variants=[])

    def score(item: tuple[str, str, Observation]) -> tuple:
        normalised, _raw, observation = item
        parsed = parse_sections(normalised)
        parseable = 1 if parsed else 0
        return (parseable, round(float(observation.confidence), 6),
                _SCALE_RANK.get(observation.scale, -1), len(normalised))

    unique_texts: list[str] = []
    for normalised, raw, _observation in cleaned:
        if normalised not in unique_texts:
            unique_texts.append(normalised)

    parsed_candidates: list[dict[str, Any]] = []
    for normalised, raw, observation in cleaned:
        parsed = parse_sections(normalised)
        parsed_candidates.append({
            "normalized": normalised,
            "raw": raw,
            "observation": observation,
            "parsed": parsed,
            "keys": frozenset(_component_comparison_key(item)
                              for item in parsed),
        })

    non_empty = [item for item in parsed_candidates if item["keys"]]
    conflict = False
    for left in non_empty:
        for right in non_empty:
            if left is right:
                continue
            if not (left["keys"] <= right["keys"]
                    or right["keys"] <= left["keys"]):
                conflict = True
                break
        if conflict:
            break

    best = max(cleaned, key=score)
    observed = [
        {"text": raw, "normalized_text": normalised,
         "observation": _observation_ref(observation)}
        for normalised, raw, observation in cleaned
    ]
    variants = [text for text in unique_texts if text != best[0]]

    if conflict:
        conflicting = sorted({
            item["designation"]
            for candidate in parsed_candidates
            for item in candidate["parsed"]})
        return _field(
            None, "CONFLICTED",
            observed=observed,
            variants=variants,
            selected=None,
            conflicting_designations=conflicting,
        )

    richest = max(
        (item["keys"] for item in non_empty),
        key=len, default=frozenset())
    if richest:
        richest_candidates = [
            item for item in parsed_candidates if item["keys"] == richest]
        best_rich = max(
            richest_candidates,
            key=lambda item: score(
                (item["normalized"], item["raw"], item["observation"])))
        best = (best_rich["normalized"], best_rich["raw"],
                best_rich["observation"])
        variants = [text for text in unique_texts if text != best[0]]

    if len(unique_texts) > 1 and not non_empty:
        return _field(
            best[1], "AMBIGUOUS",
            observed=observed,
            variants=variants,
            selected=_observation_ref(best[2]),
        )
    return _field(
        best[1], "OBSERVED",
        observed=observed,
        variants=variants,
        selected=_observation_ref(best[2]),
    )


def reconstruct_panel_rows(
    panel: Panel,
    observations: Sequence[Observation],
    *,
    page_image: str | None,
    page_width: int | None,
    page_height: int | None,
) -> list[dict[str, Any]]:
    """Reconstruct the rows of one panel from geometry and OCR readings."""
    panel_observations = _panel_observations(panel, observations)
    clusters = _cluster_by_y(panel_observations)
    mark_threshold = panel.bbox.x + 0.022
    rows: list[dict[str, Any]] = []
    for index, cluster in enumerate(clusters, start=1):
        exact_marks: list[tuple[str, Observation]] = []
        variant_marks: list[tuple[str, Observation]] = []
        description_candidates: list[tuple[str, Observation]] = []
        for observation in cluster:
            if observation.bbox.x < mark_threshold:
                mark, remainder = split_mark_prefix(observation.text)
                if mark is not None and MARK_RE.fullmatch(mark):
                    exact_marks.append((mark, observation))
                    if remainder:
                        description_candidates.append((remainder, observation))
                elif _looks_like_mark_variant(observation.text):
                    variant_marks.append((normalize_mark(observation.text),
                                          observation))
                else:
                    description_candidates.append((observation.text,
                                                    observation))
            else:
                description_candidates.append((observation.text, observation))

        exact_values = sorted({mark for mark, _observation in exact_marks})
        variant_values = sorted({mark for mark, _observation in variant_marks})
        if len(exact_values) == 1:
            mark_value = exact_values[0]
            mark_status = "OBSERVED"
        elif len(exact_values) > 1:
            mark_value = None
            mark_status = "CONFLICTED"
        elif variant_values:
            mark_value = None
            mark_status = "AMBIGUOUS"
        else:
            mark_value = None
            mark_status = "NOT_OBSERVED"

        mark_field = _field(
            mark_value,
            mark_status,
            observed=[{
                "value": mark,
                "observation": _observation_ref(observation),
            } for mark, observation in exact_marks],
            variants=[{
                "value": mark,
                "observation": _observation_ref(observation),
            } for mark, observation in variant_marks],
            observed_exact_marks=exact_values,
        )

        description_field = _select_description(description_candidates)
        if description_field["status"] == "CONFLICTED":
            section = {
                "value": None,
                "status": "CONFLICTED",
                "kind": "UNPARSED",
                "family": None,
                "nominal_depth_mm": None,
                "nominal_width_mm": None,
                "thickness_mm": None,
                "components": [],
                "observed_variants": description_field.get(
                    "conflicting_designations", []),
            }
        else:
            section = select_section(description_field["value"] or "")

        bbox = cluster[0].bbox
        for observation in cluster[1:]:
            bbox = bbox.union(observation.bbox)

        review_flags: list[str] = []
        if mark_status == "NOT_OBSERVED":
            review_flags.append("MEMBER_MARK_NOT_OBSERVED")
        elif mark_status == "AMBIGUOUS":
            review_flags.append("MEMBER_MARK_AMBIGUOUS")
        elif mark_status == "CONFLICTED":
            review_flags.append("MEMBER_MARK_CONFLICT")
        if variant_values and mark_status == "OBSERVED":
            review_flags.append("OCR_VARIANT_PRESENT")
        if description_field["status"] == "AMBIGUOUS":
            review_flags.append("DESCRIPTION_AMBIGUOUS")
        elif description_field["status"] == "CONFLICTED":
            review_flags.append("DESCRIPTION_CONFLICT")
        if section["status"] == "UNPARSED":
            review_flags.append("SECTION_UNPARSED")
        if any(item.confidence < 0.5 for item in cluster):
            review_flags.append("LOW_CONFIDENCE_OBSERVATION")
        if len({observation.scale for observation in cluster}) > 1:
            if mark_values_disagree(exact_marks):
                review_flags.append("CROSS_SCALE_MARK_DISAGREEMENT")

        if (mark_status == "CONFLICTED"
                or description_field["status"] == "CONFLICTED"
                or section["status"] == "CONFLICTED"):
            row_status = "CONFLICTED"
        elif (mark_status in ("AMBIGUOUS",)
              or description_field["status"] == "AMBIGUOUS"
              or section["status"] == "UNPARSED"):
            row_status = "AMBIGUOUS"
        elif mark_value is None or description_field["value"] is None:
            row_status = "PARTIAL"
        else:
            row_status = "EXTRACTED"

        if row_status == "CONFLICTED" or section["status"] == "UNPARSED":
            confidence = "LOW"
        elif mark_status == "OBSERVED" and description_field["status"] == "OBSERVED":
            mark_scales = {observation.scale
                           for _mark, observation in exact_marks}
            confidence = "HIGH" if len(mark_scales) >= 2 else "MODERATE"
        elif mark_status == "OBSERVED":
            confidence = "MODERATE"
        else:
            confidence = "LOW"

        fields = {
            "member_mark": mark_field,
            "description": description_field,
            "section": section,
            "material_grade": _field(None, "NOT_PRESENT_IN_SCHEDULE"),
            "length_mm": _field(None, "NOT_PRESENT_IN_SCHEDULE"),
            "quantity": _field(None, "NOT_PRESENT_IN_SCHEDULE"),
            "grid_location": _field(None, "NOT_PRESENT_IN_SCHEDULE"),
            "drawing_reference": _field(panel.sheet, "OBSERVED"
                                        if panel.sheet else "NOT_OBSERVED"),
            "revision": _field(None, "NOT_OBSERVED"),
        }
        unresolved_fields = [
            name for name, field in fields.items()
            if field["value"] is None
            and field["status"] not in ("NOT_PRESENT_IN_SCHEDULE",)
        ]
        not_present_fields = [
            name for name, field in fields.items()
            if field["status"] == "NOT_PRESENT_IN_SCHEDULE"
        ]

        row_id = f"{panel.sheet or 'P' + str(panel.page)}-{panel.kind}-R{index:02d}"
        rows.append({
            "row_id": row_id,
            "panel_id": panel.panel_id,
            "panel_kind": panel.kind,
            "row_index": index,
            "page": panel.page,
            "sheet": panel.sheet,
            "status": row_status,
            "confidence": confidence,
            "fields": fields,
            "unresolved_fields": unresolved_fields,
            "not_present_fields": not_present_fields,
            "review_flags": sorted(set(review_flags)),
            "observed_text": [
                _observation_ref(observation) for observation in cluster
            ],
            "scale_count": len({observation.scale for observation in cluster}),
            "source_region": {
                "page": panel.page,
                "sheet": panel.sheet,
                "bbox_normalized": bbox.to_dict(),
                "bbox_top_origin": bbox.to_dict(top_origin=True),
                "panel_bbox_normalized": panel.bbox.to_dict(),
                "page_image": page_image,
                "page_image_size_px": (
                    [page_width, page_height]
                    if page_width and page_height else None),
                "page_image_pixels": (
                    bbox.to_pixels(page_width, page_height)
                    if page_width and page_height else None),
            },
        })
    return rows


def mark_values_disagree(
    exact_marks: Sequence[tuple[str, Observation]],
) -> bool:
    return len({mark for mark, _observation in exact_marks}) > 1


# ---------------------------------------------------------------------------
# Top-level extraction
# ---------------------------------------------------------------------------

def _page_identity_rows(
    pages: Sequence[Mapping[str, Any]],
) -> tuple[list[PageIdentity], dict[int, list[Observation]]]:
    identities: list[PageIdentity] = []
    observations_by_page: dict[int, list[Observation]] = {}
    for page in pages:
        page_number = int(page["page"])
        observations: list[Observation] = []
        for corpus in page.get("corpora", []):
            observations.extend(observations_from_ocr(
                page_number,
                str(corpus["scale"]),
                corpus["payload"],
                source_file=str(corpus["source_file"]),
                source_sha256=str(corpus["sha256"]),
            ))
        observations_by_page[page_number] = observations
        identities.append(classify_page(
            page_number, observations, page.get("manifest", {})))
    return identities, observations_by_page


def extract_member_schedule(
    pages: Sequence[Mapping[str, Any]],
    *,
    source: Mapping[str, Any],
) -> dict[str, Any]:
    """Build the versioned member schedule from multi-scale OCR readings.

    ``pages`` is a sequence of::

        {
          "page": 4,
          "manifest": {"sheet": "S101", "revision": "F", ...},
          "corpora": [
            {"scale": "100dpi", "source_file": "...", "sha256": "...",
             "width": 3312, "height": 2339, "payload": {...}},
            {"scale": "300dpi", ...}
          ]
        }
    """
    identities, observations_by_page = _page_identity_rows(pages)
    identity_by_page = {identity.page: identity for identity in identities}

    page_records: list[dict[str, Any]] = []
    all_panels: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    observation_count = 0
    scales: set[str] = set()

    for page in pages:
        page_number = int(page["page"])
        identity = identity_by_page[page_number]
        observations = observations_by_page[page_number]
        observation_count += len(observations)
        scales.update(observation.scale for observation in observations)

        corpus_meta = []
        width = height = None
        width_scale = None
        for corpus in page.get("corpora", []):
            corpus_meta.append({
                "scale": corpus["scale"],
                "source_file": corpus["source_file"],
                "sha256": corpus["sha256"],
                "observation_count": len(corpus["payload"].get(
                    "observations", [])),
                "width_px": corpus.get("width"),
                "height_px": corpus.get("height"),
            })
            if corpus.get("width") and corpus.get("height"):
                # The page image named by the source manifest is the 100 dpi
                # raster.  Keep its pixel dimensions for the row's display
                # address even when higher-resolution OCR is also supplied.
                if width is None or corpus["scale"] == "100dpi":
                    width = int(corpus["width"])
                    height = int(corpus["height"])
                    width_scale = corpus["scale"]

        panels = detect_schedule_panels(
            page_number, identity.sheet, observations)
        page_panel_records = []
        for panel in panels:
            panel_record = panel.to_dict()
            if panel.in_scope:
                panel_rows = reconstruct_panel_rows(
                    panel,
                    observations,
                    page_image=identity.manifest.get("page_image"),
                    page_width=width,
                    page_height=height,
                )
                for row in panel_rows:
                    row["fields"]["revision"] = _field(
                        identity.revision, "OBSERVED"
                        if identity.revision else "NOT_OBSERVED")
                    row["page_class"] = identity.page_class
                    row["source_region"]["page_image_scale"] = width_scale
                    # The revision was assigned after row reconstruction;
                    # recompute the unresolved list so a populated field is
                    # never still reported as unresolved.
                    row["unresolved_fields"] = [
                        name for name, field in row["fields"].items()
                        if field.get("value") is None
                        and field.get("status") not in
                        ("NOT_PRESENT_IN_SCHEDULE",)
                    ]
                panel_record["rows"] = panel_rows
                panel_record["row_count"] = len(panel_rows)
                rows.extend(panel_rows)
            else:
                panel_record["rows"] = []
                panel_record["row_count"] = 0
                panel_record["excluded_reason"] = (
                    "not a structural member schedule panel")
            page_panel_records.append(panel_record)
            all_panels.append(panel_record)

        page_records.append({
            **identity.to_dict(),
            "contains_member_schedule": any(
                panel["in_scope"] for panel in page_panel_records),
            "page_image_scale": width_scale,
            "corpora": corpus_meta,
            "panels": page_panel_records,
        })

    consolidated = consolidate_rows(rows)
    accounting = {
        "page_count": len(pages),
        "pages_with_member_schedule": sum(
            1 for page in page_records if page["contains_member_schedule"]),
        "panels_detected": len(all_panels),
        "member_panels": sum(1 for panel in all_panels if panel["in_scope"]),
        "row_count": len(rows),
        "rows_by_panel_kind": dict(sorted(Counter(
            row["panel_kind"] for row in rows).items())),
        "rows_by_status": dict(sorted(Counter(
            row["status"] for row in rows).items())),
        "rows_with_mark": sum(
            1 for row in rows
            if row["fields"]["member_mark"]["value"] is not None),
        "rows_without_mark": sum(
            1 for row in rows
            if row["fields"]["member_mark"]["value"] is None),
        "rows_with_parseable_section": sum(
            1 for row in rows
            if row["fields"]["section"]["status"] == "OBSERVED"),
        "rows_with_length": 0,
        "rows_with_quantity": 0,
        "rows_with_material_grade": 0,
        "consolidated_row_count": len(consolidated),
        "consolidated_rows_with_mark": sum(
            1 for row in consolidated
            if row["fields"]["member_mark"]["value"] is not None),
        "consolidated_conflicts": sum(
            1 for row in consolidated
            if row["status"] == "CONFLICTED"),
        "ocr_observation_count": observation_count,
        "ocr_scales": sorted(scales),
    }

    schedule = {
        "schema": SCHEMA,
        "version": VERSION,
        "source": dict(source),
        "representation": {
            "field_statuses": list(FIELD_STATUSES),
            "row_statuses": list(ROW_STATUSES),
            "page_classes": list(PAGE_CLASSES),
            "section_kinds": list(SECTION_KINDS),
            "panel_kinds": list(PANEL_KINDS),
            "member_panel_kinds": list(MEMBER_PANEL_KINDS),
            "coordinate_system": (
                "normalized MediaBox coordinates, origin bottom-left; "
                "bbox_top_origin is derived for display only"),
        },
        "pages": page_records,
        "panels": all_panels,
        "rows": rows,
        "consolidated_rows": consolidated,
        "accounting": accounting,
        "limitations": [
            "OCR is a finding aid, not an exhaustive reading of the sheet; "
            "a mark that was not observed is recorded as not observed, not "
            "as absent from the drawing.",
            "The structural member schedules state a mark and a description "
            "only. They do not carry a length, quantity, material-grade or "
            "grid/location column in the observed panels; those fields are "
            "NOT_PRESENT_IN_SCHEDULE, not zero and not inferred.",
            "A cross-sheet consolidated mark is corroboration by another "
            "sheet of the same drawing set, not a reading of the row on the "
            "sheet where it was not observed.",
            "Conflicting direct readings are preserved as CONFLICTED with all "
            "variants; no majority vote resolves them.",
            "This representation is evidence, not an engineering-approved "
            "fabrication model.",
        ],
        "engineering_approval": False,
        "fabrication_ready": False,
    }
    schedule["fingerprint"] = schedule_fingerprint(schedule)
    return schedule


# ---------------------------------------------------------------------------
# Cross-sheet consolidation
# ---------------------------------------------------------------------------

def _row_alignment_key(row: Mapping[str, Any]) -> str:
    description = row["fields"]["description"].get("value")
    if description:
        return normalize_text(description)
    section = row["fields"]["section"].get("value")
    if section:
        return normalize_text(section)
    mark = row["fields"]["member_mark"].get("value")
    if mark:
        return normalize_mark(mark)
    return f"ROW{row['row_index']:02d}"


def _key_similarity(left: str, right: str) -> float:
    return SequenceMatcher(None, left, right, autojunk=False).ratio()


def _align_rows_to_reference(
    reference: Sequence[Mapping[str, Any]],
    other: Sequence[Mapping[str, Any]],
) -> tuple[dict[int, Mapping[str, Any]], list[Mapping[str, Any]]]:
    """Globally align an ordered row list to the reference row list.

    Row order is the same in a repeated schedule, but OCR can miss a row on
    one sheet or split one row into two.  A free-gap global alignment over the
    row descriptions recovers the correspondence without relying on the row
    index being equal everywhere.
    """
    n, m = len(reference), len(other)
    reference_keys = [_row_alignment_key(row) for row in reference]
    other_keys = [_row_alignment_key(row) for row in other]
    gap = -0.65
    match_threshold = 0.45
    scores = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        scores[i][0] = scores[i - 1][0] + gap
    for j in range(1, m + 1):
        scores[0][j] = scores[0][j - 1] + gap
    similarities = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            similarity = _key_similarity(reference_keys[i - 1],
                                         other_keys[j - 1])
            similarities[i][j] = similarity
            match = scores[i - 1][j - 1] + (
                similarity if similarity >= match_threshold else -1.0)
            scores[i][j] = max(match, scores[i - 1][j] + gap,
                               scores[i][j - 1] + gap)

    pairs: dict[int, Mapping[str, Any]] = {}
    unaligned: list[Mapping[str, Any]] = []
    i, j = n, m
    while i > 0 or j > 0:
        if (i > 0 and j > 0
                and similarities[i][j] >= match_threshold
                and abs(scores[i][j] - (scores[i - 1][j - 1]
                                        + similarities[i][j])) < 1e-9):
            pairs[i - 1] = other[j - 1]
            i -= 1
            j -= 1
            continue
        if i > 0 and abs(scores[i][j] - (scores[i - 1][j] + gap)) < 1e-9:
            i -= 1
            continue
        if j > 0 and abs(scores[i][j] - (scores[i][j - 1] + gap)) < 1e-9:
            unaligned.append(other[j - 1])
            j -= 1
            continue
        if i > 0:
            i -= 1
        else:
            unaligned.append(other[j - 1])
            j -= 1
    return pairs, list(reversed(unaligned))


def _consolidate_section(
    group: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Union the section components observed across the aligned rows.

    A component that OCR missed on one sheet but that the same schedule shows
    on another sheet is CORROBORATED, not invented: every component carries the
    source row ids that printed it.  Two different designations for the same
    section family are a conflict.
    """
    component_evidence: dict[tuple[Any, Any, Any], dict[str, Any]] = {}
    for row in group:
        section = row["fields"]["section"]
        for component in section.get("components", []):
            key = _component_comparison_key(component)
            entry = component_evidence.setdefault(
                key, {"component": dict(component), "row_ids": []})
            entry["row_ids"].append(row["row_id"])

    if not component_evidence:
        values = sorted({
            row["fields"]["section"].get("value")
            for row in group if row["fields"]["section"].get("value")})
        if len(values) == 1:
            section = dict(group[0]["fields"]["section"])
            section["status"] = "OBSERVED"
            section["consolidated_from"] = [
                row["row_id"] for row in group]
            return section
        if values:
            return _field(
                None, "CONFLICTED", observed_variants=values,
                components=[], kind="UNPARSED", family=None,
                nominal_depth_mm=None, nominal_width_mm=None,
                thickness_mm=None)
        return _field(
            None, "NOT_OBSERVED", components=[], kind="UNPARSED",
            family=None, nominal_depth_mm=None, nominal_width_mm=None,
            thickness_mm=None)

    families: dict[tuple[Any, Any], set[str]] = defaultdict(set)
    for (kind, family, designation) in component_evidence:
        families[(kind, family)].add(designation)
    conflicts = {key: sorted(values)
                 for key, values in families.items() if len(values) > 1}
    if conflicts:
        return _field(
            None, "CONFLICTED",
            observed_variants=[item for values in conflicts.values()
                               for item in values],
            components=[
                {**entry["component"],
                 "source_row_ids": entry["row_ids"]}
                for entry in component_evidence.values()],
            kind="UNPARSED", family=None, nominal_depth_mm=None,
            nominal_width_mm=None, thickness_mm=None)

    components = [
        {**entry["component"], "source_row_ids": entry["row_ids"]}
        for entry in component_evidence.values()
    ]
    reference_value = group[0]["fields"]["section"].get("value")
    primary = next(
        (component for component in components
         if component.get("designation") == reference_value),
        components[0])
    kinds = {component.get("kind") for component in components}
    return {
        "value": primary.get("designation"),
        "status": "OBSERVED",
        "kind": (primary.get("kind") if len(kinds) == 1 else "MIXED"),
        "family": primary.get("family"),
        "nominal_depth_mm": primary.get("nominal_depth_mm"),
        "nominal_width_mm": primary.get("nominal_width_mm"),
        "thickness_mm": primary.get("thickness_mm"),
        "components": components,
        "consolidated_from": [row["row_id"] for row in group],
    }


def _consolidate_description(
    group: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    observations: list[tuple[str, str, str]] = []
    seen: set[str] = set()
    for row in group:
        value = row["fields"]["description"].get("value")
        if not value:
            continue
        normalized = normalize_text(value)
        if normalized in seen:
            continue
        seen.add(normalized)
        observations.append((normalized, value, row["row_id"]))
    if not observations:
        return _field(None, "NOT_OBSERVED", observed=[], variants=[])
    reference = group[0]["fields"]["description"].get("value")
    selected = reference or observations[0][1]
    return _field(
        selected,
        "OBSERVED" if len(observations) == 1 else "AMBIGUOUS",
        observed=[{"row_id": row_id, "text": raw,
                   "normalized_text": normalized}
                  for normalized, raw, row_id in observations],
        variants=[raw for _normalized, raw, _row_id in observations
                  if raw != selected],
    )


def consolidate_rows(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Align repeated member schedules across sheets and corroborate fields.

    The most complete panel is the reference.  Every other panel is aligned to
    it by a global alignment over the rows' descriptions.  A consolidated mark
    is asserted only when every DIRECT reading across the aligned rows agrees;
    a component missed by OCR on one sheet may be corroborated by another
    sheet only when that sheet printed it.
    """
    by_panel: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in rows:
        by_panel[row["panel_id"]].append(row)
    if not by_panel:
        return []

    by_kind: dict[str, dict[str, list[Mapping[str, Any]]]] = defaultdict(dict)
    for panel_id, panel_rows in by_panel.items():
        panel_rows.sort(key=lambda item: item["row_index"])
        by_kind[panel_rows[0]["panel_kind"]][panel_id] = panel_rows

    consolidated: list[dict[str, Any]] = []
    for kind in sorted(by_kind):
        panels = by_kind[kind]

        def panel_score(item: tuple[str, list[Mapping[str, Any]]]) -> tuple:
            panel_rows = item[1]
            parseable = sum(
                1 for row in panel_rows
                if row["fields"]["section"].get("status") == "OBSERVED")
            marked = sum(
                1 for row in panel_rows
                if row["fields"]["member_mark"].get("value") is not None)
            return (parseable, marked, len(panel_rows))

        reference_id, reference_rows = max(panels.items(), key=panel_score)
        aligned: dict[str, dict[int, Mapping[str, Any]]] = {}
        extras: list[Mapping[str, Any]] = []
        for panel_id, panel_rows in sorted(panels.items()):
            if panel_id == reference_id:
                continue
            pairs, unaligned = _align_rows_to_reference(
                reference_rows, panel_rows)
            aligned[panel_id] = pairs
            extras.extend(unaligned)

        groups: list[dict[str, Any]] = []
        for index, reference_row in enumerate(reference_rows):
            group = [reference_row]
            for panel_id in sorted(aligned):
                if index in aligned[panel_id]:
                    group.append(aligned[panel_id][index])
            groups.append({"rows": group, "extra": False})
        for extra in extras:
            groups.append({"rows": [extra], "extra": True})

        for index, group_info in enumerate(groups, start=1):
            group = group_info["rows"]
            evidence: list[dict[str, Any]] = []
            exact_values: list[str] = []
            for row in group:
                mark_field = row["fields"]["member_mark"]
                for item in mark_field.get("observed", []):
                    value = item["value"]
                    if value not in exact_values:
                        exact_values.append(value)
                    observation = item["observation"]
                    evidence.append({
                        "sheet": row["sheet"],
                        "row_id": row["row_id"],
                        "value": value,
                        "scale": observation.get("scale"),
                        "text": observation.get("text"),
                        "observation_id": observation.get("observation_id"),
                    })
            unique_marks = sorted(set(exact_values))
            if len(unique_marks) == 1:
                mark_value = unique_marks[0]
                mark_status = "OBSERVED"
            elif len(unique_marks) > 1:
                mark_value = None
                mark_status = "CONFLICTED"
            else:
                mark_value = None
                mark_status = "NOT_OBSERVED"

            sheets_with_mark = sorted({
                item["sheet"] for item in evidence if item["sheet"]})
            mark_field = _field(
                mark_value,
                mark_status,
                evidence=evidence,
                variants=unique_marks if len(unique_marks) > 1 else [],
                sheets_with_mark=sheets_with_mark,
                cross_sheet_corroborated=len(sheets_with_mark) >= 2,
            )

            section = _consolidate_section(group)
            description = _consolidate_description(group)

            review_flags: list[str] = []
            if mark_status == "CONFLICTED":
                review_flags.append("CROSS_SHEET_MARK_CONFLICT")
            if mark_status == "NOT_OBSERVED":
                review_flags.append("MEMBER_MARK_NOT_OBSERVED")
            if 0 < len(sheets_with_mark) < len(group):
                review_flags.append("MARK_NOT_OBSERVED_ON_ALL_SHEETS")
            if section["status"] == "CONFLICTED":
                review_flags.append("CROSS_SHEET_SECTION_CONFLICT")
            if section.get("value") is None:
                review_flags.append("SECTION_NOT_OBSERVED")
            if description["status"] == "AMBIGUOUS":
                review_flags.append("DESCRIPTION_VARIANTS_PRESENT")
            if group_info["extra"]:
                review_flags.append("UNALIGNED_EXTRA_ROW")

            if mark_status == "CONFLICTED" or section["status"] == "CONFLICTED":
                status = "CONFLICTED"
            elif mark_value is None or section.get("value") is None:
                status = "PARTIAL"
            else:
                status = "EXTRACTED"

            consolidated_id = f"{kind}-R{index:02d}"
            sheets = sorted({row["sheet"] for row in group if row["sheet"]})
            unresolved = []
            if mark_value is None:
                unresolved.append("member_mark")
            if section.get("value") is None:
                unresolved.append("section")
            if description.get("value") is None:
                unresolved.append("description")

            consolidated.append({
                "consolidated_row_id": consolidated_id,
                "panel_kind": kind,
                "row_index": index,
                "status": status,
                "confidence": (
                    "HIGH" if mark_status == "OBSERVED"
                    and len(sheets_with_mark) >= 2
                    and section.get("value") is not None
                    else "MODERATE" if mark_status == "OBSERVED"
                    else "LOW"),
                "alignment": {
                    "method": "DESCRIPTION_GLOBAL_ALIGNMENT",
                    "reference_panel_id": reference_id,
                    "reference_row_count": len(reference_rows),
                    "aligned_panels": sorted(aligned),
                    "unaligned_extra_rows": len(extras),
                    "this_row_is_aligned_extra": group_info["extra"],
                },
                "source_rows": [row["row_id"] for row in group],
                "sheets": sheets,
                "fields": {
                    "member_mark": mark_field,
                    "section": section,
                    "description": description,
                    "material_grade": _field(
                        None, "NOT_PRESENT_IN_SCHEDULE"),
                    "length_mm": _field(None, "NOT_PRESENT_IN_SCHEDULE"),
                    "quantity": _field(None, "NOT_PRESENT_IN_SCHEDULE"),
                    "grid_location": _field(None, "NOT_PRESENT_IN_SCHEDULE"),
                    "drawing_references": _field(sheets, "OBSERVED"),
                },
                "unresolved_fields": unresolved,
                "not_present_fields": [
                    "material_grade", "length_mm", "quantity",
                    "grid_location"],
                "review_flags": sorted(set(review_flags)),
                "source_regions": [
                    {
                        "row_id": row["row_id"],
                        "page": row["page"],
                        "sheet": row["sheet"],
                        "bbox_normalized": row["source_region"][
                            "bbox_normalized"],
                    }
                    for row in group
                ],
            })
    return consolidated


# ---------------------------------------------------------------------------
# Fingerprints / structural validation
# ---------------------------------------------------------------------------

def _canonical(payload: Any) -> bytes:
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"),
        ensure_ascii=False).encode("utf-8")


def schedule_fingerprint(schedule: Mapping[str, Any]) -> str:
    payload = {key: value for key, value in schedule.items()
               if key != "fingerprint"}
    return hashlib.sha256(_canonical(payload)).hexdigest()


def validate_schedule_structure(schedule: Mapping[str, Any]) -> list[str]:
    """Check the representation against its own vocabulary.

    Returns a list of human-readable problems; an empty list means valid.
    This is deliberately structural: it checks that statuses are known, that
    fields carry a status, that bounding boxes are in range, and that the
    accounting agrees with the rows.  It does not re-read the source.
    """
    problems: list[str] = []
    if schedule.get("schema") != SCHEMA:
        problems.append(f"schema is {schedule.get('schema')!r}, expected {SCHEMA!r}")
    if schedule.get("version") != VERSION:
        problems.append(f"version is {schedule.get('version')!r}, expected {VERSION!r}")

    rows = schedule.get("rows", [])
    if not isinstance(rows, list):
        problems.append("rows is not a list")
        return problems
    seen_ids: set[str] = set()
    for row in rows:
        row_id = row.get("row_id")
        if not row_id:
            problems.append("row without row_id")
            continue
        if row_id in seen_ids:
            problems.append(f"duplicate row_id {row_id}")
        seen_ids.add(row_id)
        if row.get("status") not in ROW_STATUSES:
            problems.append(f"{row_id}: unknown row status {row.get('status')!r}")
        fields = row.get("fields")
        if not isinstance(fields, Mapping):
            problems.append(f"{row_id}: missing fields")
            continue
        for name in ("member_mark", "description", "section", "material_grade",
                     "length_mm", "quantity", "grid_location",
                     "drawing_reference", "revision"):
            if name not in fields:
                problems.append(f"{row_id}: missing field {name}")
                continue
            status = fields[name].get("status")
            if status not in FIELD_STATUSES:
                problems.append(
                    f"{row_id}.{name}: unknown field status {status!r}")
        bbox = row.get("source_region", {}).get("bbox_normalized", {})
        for key in ("x", "y", "w", "h"):
            value = bbox.get(key)
            if not isinstance(value, (int, float)):
                problems.append(f"{row_id}: bbox {key} is not numeric")
            elif key in ("x", "y") and not 0.0 <= value <= 1.0:
                problems.append(f"{row_id}: bbox {key} outside [0,1]")
        if not row.get("observed_text"):
            problems.append(f"{row_id}: no observed_text evidence")
        unresolved = set(row.get("unresolved_fields", []))
        for name in unresolved:
            if fields.get(name, {}).get("value") is not None:
                problems.append(
                    f"{row_id}.{name}: unresolved marker on a populated field")
        for name, field in fields.items():
            if (field.get("value") is None
                    and field.get("status") not in
                    ("NOT_PRESENT_IN_SCHEDULE", "NOT_OBSERVED")
                    and name not in unresolved):
                problems.append(
                    f"{row_id}.{name}: null value without unresolved marker")

    accounting = schedule.get("accounting", {})
    if accounting.get("row_count") != len(rows):
        problems.append(
            f"accounting row_count {accounting.get('row_count')} != {len(rows)}")
    if schedule.get("fingerprint") != schedule_fingerprint(schedule):
        problems.append("fingerprint does not match the payload")
    return problems


# ---------------------------------------------------------------------------
# A007 traceability
# ---------------------------------------------------------------------------

#: Strings that would be EXPLICIT cross-document evidence if they appeared in
#: the structural set.  They are searched, never assumed absent: every hit is
#: reported with its page and text so a reviewer can judge it.
A007_SEARCH_PATTERNS = {
    "006X": r"[0O]{2}6\s*[Xx]",
    "032X": r"0\s*3\s*2\s*[Xx]",
    "035X": r"0\s*3\s*5\s*[Xx]",
    "PL013": r"P\s*L\s*0?13\b",
    "PL022": r"P\s*L\s*0?22\b",
    "PL026": r"P\s*L\s*0?26\b",
    "PL027": r"P\s*L\s*0?27\b",
    "PL038": r"P\s*L\s*0?38\b",
    "7821": r"7\s*8\s*2\s*1",
    "7645": r"7\s*6\s*4\s*5",
    "2772": r"2\s*7\s*7\s*2",
    "2777": r"2\s*7\s*7\s*7",
    "105": r"(?<![A-Za-z0-9])105(?![A-Za-z0-9])",
    "88": r"(?<![A-Za-z0-9])88(?![A-Za-z0-9])",
    "200X75PFC": r"200\s*[Xx]\s*75\s*PFC",
    "200PFC": r"200\s*PFC",
    "TO_FLGS": r"TO\s*FLGS?",
    "FLANGES": r"FLANGES?",
}


def search_a007_evidence(
    observations_by_page: Mapping[int, Sequence[Observation]],
) -> dict[str, Any]:
    """Search the whole OCR corpus for A007 marks, dimensions and phrases.

    Every hit is preserved with its page, text and box.  A hit is a finding to
    be judged, not an association: the comparison layer decides what it means.
    """
    compiled = {name: re.compile(pattern)
                for name, pattern in A007_SEARCH_PATTERNS.items()}
    results: dict[str, list[dict[str, Any]]] = {
        name: [] for name in A007_SEARCH_PATTERNS}
    for page in sorted(observations_by_page):
        for observation in observations_by_page[page]:
            text = normalize_text(observation.text)
            for name, regex in compiled.items():
                if not regex.search(text):
                    continue
                results[name].append({
                    "page": page,
                    "observation_id": observation.observation_id,
                    "scale": observation.scale,
                    "text": observation.text,
                    "normalized_text": text,
                    "bbox_normalized": observation.bbox.to_dict(),
                })
    return {
        "patterns": dict(A007_SEARCH_PATTERNS),
        "hits": results,
        "hit_counts": {name: len(hits) for name, hits in results.items()},
        "pages_searched": sorted(observations_by_page),
        "observation_count": sum(
            len(items) for items in observations_by_page.values()),
    }


def find_section_observations(
    observations_by_page: Mapping[int, Sequence[Observation]],
    *,
    kinds: Sequence[str] | None = None,
) -> list[dict[str, Any]]:
    """Return every observation that states a parsable section designation.

    This is a read-only index for cross-checking a schedule row against other
    sheets (for example, plate details on a steel-detail sheet).  It does not
    turn a matching section into a member identity.
    """
    wanted = set(kinds) if kinds else None
    results: list[dict[str, Any]] = []
    for page in sorted(observations_by_page):
        for observation in observations_by_page[page]:
            for component in parse_sections(observation.text):
                if wanted is not None and component["kind"] not in wanted:
                    continue
                results.append({
                    "page": page,
                    "observation_id": observation.observation_id,
                    "scale": observation.scale,
                    "text": observation.text,
                    "bbox_normalized": observation.bbox.to_dict(),
                    "component": {
                        key: value for key, value in component.items()
                        if key != "span"},
                })
    return results


def compare_a007_to_structural(
    schedule: Mapping[str, Any],
    a007_evidence: Mapping[str, Any],
) -> dict[str, Any]:
    """Compare the extracted structural schedule with frozen A007 evidence.

    Explicit evidence is a matching member mark, an explicit drawing
    reference, an engineer-provided mapping, or unambiguous location AND
    dimension evidence.  A shared section family is recorded as
    ``SECTION_FAMILY_ONLY`` and is never promoted.
    """
    consolidated = schedule.get("consolidated_rows", [])
    by_mark: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in consolidated:
        mark = row["fields"]["member_mark"].get("value")
        if mark:
            by_mark[normalize_mark(mark)].append(row)

    structural_sections: list[dict[str, Any]] = []
    for row in consolidated:
        section = row["fields"]["section"]
        if section.get("value"):
            structural_sections.append({
                "row_id": row["consolidated_row_id"],
                "mark": row["fields"]["member_mark"].get("value"),
                "designation": section["value"],
                "kind": section.get("kind"),
                "family": section.get("family"),
                "nominal_depth_mm": section.get("nominal_depth_mm"),
                "nominal_width_mm": section.get("nominal_width_mm"),
                "thickness_mm": section.get("thickness_mm"),
            })

    targets: list[dict[str, Any]] = []
    for item in a007_evidence.get("targets", []):
        target_id = item["target_id"]
        mark = item.get("mark")
        designation = item.get("designation")
        target_section = select_section(designation or "")
        mark_matches = by_mark.get(normalize_mark(mark), []) if mark else []
        family_matches = [
            section for section in structural_sections
            if target_section.get("family")
            and section.get("family") == target_section.get("family")
            and (
                target_section.get("nominal_depth_mm") is None
                or section.get("nominal_depth_mm") ==
                target_section.get("nominal_depth_mm"))
        ]

        explicit_evidence: list[str] = []
        if mark_matches:
            explicit_evidence.append("MATCHING_MEMBER_MARK")
        if item.get("drawing_reference") and any(
                item["drawing_reference"] in row["fields"][
                    "drawing_references"].get("value", [])
                for row in consolidated):
            explicit_evidence.append("EXPLICIT_DRAWING_REFERENCE")
        if item.get("engineer_mapping"):
            explicit_evidence.append("ENGINEER_PROVIDED_MAPPING")

        length_value = item.get("length_mm")
        quantity_value = item.get("quantity")
        grade_value = item.get("grade")
        length_matches = [
            section for section in structural_sections
            if length_value is not None
            and section.get("length_mm") == length_value]
        structural_has_lengths = any(
            section.get("length_mm") is not None
            for section in structural_sections)

        if explicit_evidence:
            status = "ASSOCIATED"
        elif family_matches:
            status = "SECTION_FAMILY_ONLY"
        else:
            status = "NO_ASSOCIATION_ESTABLISHED"

        negative_findings: list[str] = []
        if mark is None:
            negative_findings.append(
                "the A007 target states no member mark")
        elif not mark_matches:
            negative_findings.append(
                f"no structural member schedule row carries mark {mark!r}")
        if not explicit_evidence:
            negative_findings.append(
                "no explicit drawing reference or engineer-provided mapping")
        if not structural_has_lengths and length_value is not None:
            negative_findings.append(
                "the structural member schedule states no member length, "
                "so the A007 length cannot be matched")
        if quantity_value is not None:
            negative_findings.append(
                "the structural member schedule states no quantity column")
        if grade_value is not None:
            negative_findings.append(
                "the structural member schedule states no material-grade column")
        if family_matches:
            negative_findings.append(
                "section-family similarity alone is not member identity")

        unresolved: list[str] = []
        if family_matches:
            unresolved.append(
                "Is any listed structural member the physical member this A007 "
                "row fabricates, rather than merely the same section family?")
        if length_value is not None:
            unresolved.append(
                "What structural-design length, if any, corresponds to the A007 "
                "fabrication length?")
        if not mark_matches:
            unresolved.append(
                "Is there an explicit mark, drawing reference or engineer "
                "mapping that ties this A007 target to a structural member?")

        plate_details = a007_evidence.get("structural_plate_details", [])
        plate_comparison = None
        target_type = item.get("target_type", "MEMBER")
        target_designation = _designation(designation or "")
        is_plate_target = (
            target_type == "PLATE_SCHEDULE_ROW"
            or target_type.startswith("PLATE")
            or bool(re.search(r"(?:PL|FL)$", target_designation)))
        if is_plate_target:
            exact_plate_matches = [
                detail for detail in plate_details
                if _designation(detail.get("designation")) == target_designation
            ] if target_designation else []
            plate_comparison = {
                "target_designation": target_designation or None,
                "exact_designation_matches": exact_plate_matches,
                "structural_plate_detail_count": len(plate_details),
                "basis": (
                    "an equal plate/flat designation is section similarity, "
                    "not plate identity; no mark or drawing reference ties "
                    "the two"),
            }
            if target_designation and not exact_plate_matches:
                negative_findings.append(
                    "no structural plate detail prints this A007 plate "
                    "designation")
            elif not target_designation:
                negative_findings.append(
                    "the A007 plate target states no plate designation")
            elif exact_plate_matches and not explicit_evidence:
                negative_findings.append(
                    "an equal plate designation alone is not an explicit "
                    "association")

        targets.append({
            "target_id": target_id,
            "target_type": target_type,
            "a007": {
                "mark": mark,
                "designation": designation,
                "grade": grade_value,
                "length_mm": length_value,
                "quantity": quantity_value,
                "drawing_reference": item.get("drawing_reference"),
            },
            "status": status,
            "confidence": "MODERATE" if status != "ASSOCIATED" else "HIGH",
            "explicit_evidence": explicit_evidence,
            "structural_candidates": [
                {
                    "row_id": section["row_id"],
                    "mark": section["mark"],
                    "designation": section["designation"],
                    "basis": "same section family/depth; not identity",
                }
                for section in family_matches
            ],
            "length_matches": length_matches,
            "plate_detail_comparison": plate_comparison,
            "negative_findings": negative_findings,
            "unresolved": unresolved,
        })

    status_counts = Counter(target["status"] for target in targets)
    associated = status_counts.get("ASSOCIATED", 0)
    summary = {
        "target_count": len(targets),
        "associated_count": associated,
        "section_family_only_count": status_counts.get(
            "SECTION_FAMILY_ONLY", 0),
        "no_association_count": status_counts.get(
            "NO_ASSOCIATION_ESTABLISHED", 0),
        "overall_status": (
            "COMPONENT_ASSOCIATION_ESTABLISHED" if associated
            else "NO_COMPONENT_ASSOCIATION_ESTABLISHED"),
        "structural_member_marks": sorted(
            {section["mark"] for section in structural_sections
             if section["mark"]}),
        "a007_marks": sorted({
            target["a007"]["mark"] for target in targets
            if target["a007"]["mark"]}),
        "mark_intersection": sorted(
            {normalize_mark(target["a007"]["mark"])
             for target in targets if target["a007"]["mark"]}
            & set(by_mark)),
    }

    traceability = {
        "schema": "steelspec-a007-structural-member-traceability-1",
        "version": VERSION,
        "structural_schedule": {
            "schema": schedule.get("schema"),
            "version": schedule.get("version"),
            "fingerprint": schedule.get("fingerprint"),
            "source": schedule.get("source"),
        },
        "a007_evidence": dict(a007_evidence.get("provenance", {})),
        "association_rules": [
            "A matching member mark is explicit evidence.",
            "An explicit drawing reference is explicit evidence.",
            "An engineer-provided mapping is explicit evidence.",
            "Unambiguous location AND dimension evidence is explicit evidence.",
            "Section-family similarity alone is NEVER evidence of identity.",
        ],
        "targets": targets,
        "summary": summary,
        "structural_corpus_search": dict(
            a007_evidence.get("structural_corpus_search", {})),
        "structural_plate_detail_references": list(
            a007_evidence.get("structural_plate_details", [])),
        "prior_review_findings": list(
            a007_evidence.get("prior_review_findings", [])),
        "limitations": [
            "The structural member schedules state mark and description only; "
            "they carry no length, quantity, grade or grid/location column.",
            "Absence from OCR is not proof of absence from the drawing.",
            "This comparison is evidence analysis, not an engineering-approved "
            "fabrication model.",
        ],
        "engineering_approval": False,
        "fabrication_ready": False,
    }
    traceability["fingerprint"] = traceability_fingerprint(traceability)
    return traceability


def traceability_fingerprint(traceability: Mapping[str, Any]) -> str:
    payload = {key: value for key, value in traceability.items()
               if key != "fingerprint"}
    return hashlib.sha256(_canonical(payload)).hexdigest()
