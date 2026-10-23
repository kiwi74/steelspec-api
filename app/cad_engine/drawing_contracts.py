"""THE HOLE-FEATURE OUTPUT GRAMMAR — one documented format, one parser, no shared truth.

WHY THIS EXISTS
===============
The generator and the verifier each restated the same hole vocabulary: the `PATTERN:` line and
the located `HOLE FEATURE:` rows. They were line-for-line copies, so a change in one could
silently diverge from the other — and neither side parsed what the artifact actually said.

This module provides:
  - FORMATTERS that take PRIMITIVES ONLY (a classified layout, a count, a diameter, centres, a
    source reference). They never receive an assembly, a generated connection, a PDF or text,
    and they never measure or classify anything. The generator owns the values it formats.
  - PARSERS that read the artifact's own text and return a record. The verifier uses them to
    compare the artifact against the REVIEWED values it derived independently; it does not ask
    the formatter what it expects.

The split matters: sharing the grammar proves both sides agree on the WORDS. It never proves a
value is right, and this module exports no `verified` flag or verdict.

It imports only the standard library.
"""
from __future__ import annotations

import dataclasses
import re
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.hole_layout import (
    GRID_2X2,
    HORIZONTAL_2,
    SINGLE_HOLE,
    VERTICAL_2,
    HoleLayout,
)

__all__ = [
    "BOLT_CALLOUT_PREFIX",
    "BOLT_CALLOUT_SOURCE_PREFIX",
    "BoltCalloutText",
    "format_bolt_callout",
    "parse_bolt_callout_text",
    "parse_bolt_callouts",
    "GENERAL_WELD_NOTE_SUFFIX",
    "WeldNoteText",
    "format_general_weld_note",
    "parse_general_weld_note",
    "NOT_A_DRILLING_INSTRUCTION",
    "HOLE_FEATURE_CENTRES_LABEL",
    "HOLE_FEATURE_SOURCE_PREFIX",
    "PATTERN_PREFIX",
    "HoleFeatureText",
    "format_pattern_line",
    "format_hole_feature_rows",
    "parse_hole_feature_text",
    "parse_pattern_line",
    "PLATE_OUTLINE_REVIEWED_PREFIX",
    "PLATE_OUTLINE_CALLOUT_PREFIX",
    "PLATE_OUTLINE_SOURCE_PREFIX",
    "PlateOutlineText",
    "format_plate_outline_rows",
    "parse_plate_outline_text",
]

NOT_A_DRILLING_INSTRUCTION = "NOT A DRILLING INSTRUCTION"
HOLE_FEATURE_CENTRES_LABEL = "HOLE FEATURE CENTRES (L,W):"
HOLE_FEATURE_SOURCE_PREFIX = "HOLE FEATURE SOURCE:"
PATTERN_PREFIX = "PATTERN:"

_HOLE_FEATURE_RE = re.compile(
    r"HOLE FEATURE: (?P<count>\d+) × Ø(?P<diameter>[0-9.]+) "
    r"PLATE VOID — NOT BOLT HARDWARE")
_CENTRES_RE = re.compile(
    r"HOLE FEATURE CENTRES \(L,W\): (?P<body>(?:\(\s*-?[0-9.]+,\s*-?[0-9.]+\)\s*)+)")
_PAIR_RE = re.compile(r"\(\s*(-?[0-9.]+),\s*(-?[0-9.]+)\)")
_SOURCE_RE = re.compile(
    r"HOLE FEATURE SOURCE: (?P<drawing>\S+) PAGE (?P<page>\d+)")


BOLT_CALLOUT_PREFIX = "BOLT CALL-OUT (SOURCE):"
BOLT_CALLOUT_SOURCE_PREFIX = "BOLT CALL-OUT SOURCE:"
BOLT_CALLOUT_LIMIT = (
    "NOMINAL DESIGNATION ONLY; LENGTH/STANDARD/THREAD/FINISH/NUTS/WASHERS/ANCHORS NOT "
    "STATED; NOT HARDWARE SUPPLIED")

_BOLT_CALLOUT_RE = re.compile(
    r"BOLT CALL-OUT \(SOURCE\): (?P<quantity>\d+) × (?P<size>M\d{1,2})"
    r"(?:, GRADE TOKEN (?P<grade_stated>\"(?P<grade>[^\"]*)\"|NOT STATED))? — "
    + re.escape(BOLT_CALLOUT_LIMIT))
_BOLT_SOURCE_RE = re.compile(
    r"BOLT CALL-OUT SOURCE: (?P<drawing>\S+) PAGE (?P<page>\d+) DETAIL (?P<detail>\S+)")


@dataclasses.dataclass(frozen=True)
class BoltCalloutText:
    """What ONE artifact states about a reviewed bolt CALL-OUT (never hardware)."""
    occurrences: int
    quantity: int | None
    nominal_size: str | None
    grade_token: str | None
    source_drawing: str | None
    source_page: int | None
    source_detail: str | None


def format_bolt_callout(
    *, quantity: int, nominal_size: str, grade_token: str | None,
    drawing_id: str, page: int, detail: str,
) -> tuple[str, str]:
    """The two lines a reviewed bolt CALL-OUT prints. Primitives only.

    The wording states the nominal designation and the verbatim grade token, and says in the
    same breath that everything else is not stated and that this is NOT hardware supplied.
    """
    grade = f', GRADE TOKEN "{grade_token}"' if grade_token else ", GRADE TOKEN NOT STATED"
    first = (f"{BOLT_CALLOUT_PREFIX} {int(quantity)} × {nominal_size}{grade} — "
             f"{BOLT_CALLOUT_LIMIT}")
    second = f"{BOLT_CALLOUT_SOURCE_PREFIX} {drawing_id} PAGE {int(page)} DETAIL {detail}"
    return (first, second)


def parse_bolt_callouts(text: str) -> tuple[BoltCalloutText, ...]:
    """EVERY bolt call-out row in the text, in printed order.

    Each row is parsed independently, so a missing, duplicated or altered row is visible to the
    caller rather than collapsed into one record.
    """
    rows: list[BoltCalloutText] = []
    for match in _BOLT_CALLOUT_RE.finditer(text):
        source = _BOLT_SOURCE_RE.search(text, match.end())
        rows.append(BoltCalloutText(
            occurrences=1,
            quantity=int(match.group("quantity")),
            nominal_size=match.group("size"),
            grade_token=match.group("grade"),
            source_drawing=source.group("drawing") if source else None,
            source_page=int(source.group("page")) if source else None,
            source_detail=source.group("detail") if source else None,
        ))
    return tuple(rows)


def parse_bolt_callout_text(text: str) -> BoltCalloutText:
    """Parse the bolt call-out rows out of an artifact's whitespace-normalized text."""
    occurrences = text.count(BOLT_CALLOUT_PREFIX)
    match = _BOLT_CALLOUT_RE.search(text)
    source = _BOLT_SOURCE_RE.search(text)
    return BoltCalloutText(
        occurrences=occurrences,
        quantity=int(match.group("quantity")) if match else None,
        nominal_size=match.group("size") if match else None,
        grade_token=match.group("grade") if match else None,
        source_drawing=source.group("drawing") if source else None,
        source_page=int(source.group("page")) if source else None,
        source_detail=source.group("detail") if source else None,
    )


GENERAL_WELD_NOTE_SUFFIX = "— GENERAL SOURCE REQUIREMENT, NOT A LOCATED WELD"

_WELD_NOTE_RE = re.compile(
    r"WELD REQUIRED: (?P<type>[A-Z]+) (?P<size>[0-9.]+) mm"
    r"(?P<round>, ALL ROUND)?(?P<scope>, UNLESS NOTED OTHERWISE)? "
    r"— GENERAL SOURCE REQUIREMENT, NOT A LOCATED WELD")


@dataclasses.dataclass(frozen=True)
class WeldNoteText:
    """What ONE artifact's text states about the GENERAL weld requirement.

    `occurrences` counts the note so a duplicate or missing note can be refused. Nothing here is
    a located weld: a note that names no location is a requirement, and its presence cannot
    authorise any joint.
    """
    occurrences: int
    weld_type: str | None
    size_mm: float | None
    all_round: bool
    default_scope: bool


def format_general_weld_note(
    *, weld_type: str, size_mm: float, all_round: bool, default_scope: bool,
) -> str:
    """The one general-weld note line. Primitives only; never a location."""
    parts = [f"WELD REQUIRED: {str(weld_type).upper()} {float(size_mm):g} mm"]
    if all_round:
        parts.append("ALL ROUND")
    if default_scope:
        parts.append("UNLESS NOTED OTHERWISE")
    return ", ".join(parts) + " " + GENERAL_WELD_NOTE_SUFFIX


def parse_general_weld_note(text: str) -> WeldNoteText:
    """Parse the general weld note out of an artifact's normalized text."""
    occurrences = text.count("WELD REQUIRED:")
    match = _WELD_NOTE_RE.search(text)
    return WeldNoteText(
        occurrences=occurrences,
        weld_type=match.group("type") if match else None,
        size_mm=float(match.group("size")) if match else None,
        all_round=bool(match and match.group("round")),
        default_scope=bool(match and match.group("scope")),
    )


@dataclasses.dataclass(frozen=True)
class HoleFeatureText:
    """What ONE artifact's text states about a located hole feature.

    `occurrences` counts the `HOLE FEATURE:` rows so a duplicate row can be refused. Every
    field is what the artifact SAYS; none of them is a verdict about whether it is correct.
    """
    occurrences: int
    count: int | None
    diameter: float | None
    centres: tuple[tuple[float, float], ...]
    source_drawing: str | None
    source_page: int | None


def format_pattern_line(layout: HoleLayout) -> str | None:
    """The exact `PATTERN:` line for a supported layout, or None for an unsupported one.

    `None` is a REFUSAL, not an empty success: the caller must not print a pattern line and
    must not require one.
    """
    if layout.kind == SINGLE_HOLE:
        centre = layout.single_centre()
        assert centre is not None
        return f"{PATTERN_PREFIX} 1 HOLE X={float(centre[0]):g} Y={float(centre[1]):g}"
    if layout.kind == VERTICAL_2:
        return f"{PATTERN_PREFIX} {layout.spacing_y():g} V"
    if layout.kind == HORIZONTAL_2:
        return f"{PATTERN_PREFIX} {layout.spacing_x():g} H"
    if layout.kind == GRID_2X2:
        return f"{PATTERN_PREFIX} {layout.spacing_x():g} H × {layout.spacing_y():g} V"
    return None


def _first_source_ref(source_refs: Sequence[Mapping[str, Any]]) -> tuple[str, Any] | None:
    for reference in source_refs or ():
        if not isinstance(reference, Mapping):
            continue
        drawing = reference.get("drawing_id")
        page = reference.get("page")
        if not (isinstance(drawing, str) and drawing.strip()) and page is None:
            continue
        return (drawing.strip() if isinstance(drawing, str) and drawing.strip() else "",
                page)
    return None


def format_hole_feature_rows(
    *, count: int, diameter: float, centres: Sequence[Sequence[float]],
    source_refs: Sequence[Mapping[str, Any]] = (),
) -> tuple[str, ...]:
    """The located-hole rows for ONE unambiguous feature. Primitives only.

    The caller has already decided the feature is locatable (one diameter, a reviewed centre
    set). A source row is emitted only when a usable source reference exists.
    """
    lines = [
        f"HOLE FEATURE: {int(count)} × Ø{float(diameter):g} PLATE VOID — NOT BOLT HARDWARE",
        NOT_A_DRILLING_INSTRUCTION,
        HOLE_FEATURE_CENTRES_LABEL,
        " ".join(
            f"({float(along_length):g},{float(along_width):g})"
            for along_length, along_width in centres),
    ]
    source = _first_source_ref(source_refs)
    if source is not None:
        drawing, page = source
        parts: list[str] = []
        if drawing:
            parts.append(drawing)
        if page is not None:
            parts.append(f"PAGE {page}")
        lines.append(f"{HOLE_FEATURE_SOURCE_PREFIX} {' '.join(parts)}")
    return tuple(lines)


def parse_hole_feature_text(text: str) -> HoleFeatureText:
    """Parse the located-hole rows out of an artifact's whitespace-normalized text.

    The parser reports exactly what is present. A feature whose rows are absent yields
    `occurrences == 0` and no values — the caller decides whether absence was required.
    """
    occurrences = text.count("HOLE FEATURE:")
    match = _HOLE_FEATURE_RE.search(text)
    centres_match = _CENTRES_RE.search(text)
    source_match = _SOURCE_RE.search(text)
    return HoleFeatureText(
        occurrences=occurrences,
        count=int(match.group("count")) if match else None,
        diameter=float(match.group("diameter")) if match else None,
        centres=tuple(
            (float(pair.group(1)), float(pair.group(2)))
            for pair in _PAIR_RE.finditer(centres_match.group("body"))
        ) if centres_match else (),
        source_drawing=source_match.group("drawing") if source_match else None,
        source_page=int(source_match.group("page")) if source_match else None,
    )


def parse_pattern_line(text: str) -> str | None:
    """The `PATTERN:` line as printed, or None when the artifact carries none."""
    index = text.find(PATTERN_PREFIX)
    if index < 0:
        return None
    end = text.find(" HOLE FEATURE", index)
    line = text[index:end] if end >= 0 else text[index:]
    return line.strip()


# --------------------------------------------------------------------------------------
# M7 — a REVIEWED PLATE OUTLINE. The literal callout and the reviewed feature summary are
# separate rows, and the source address is its own row. The grammar is shared so the
# generator and the verifier parse the same words; it carries no geometry and no verdict.
# --------------------------------------------------------------------------------------
PLATE_OUTLINE_REVIEWED_PREFIX = "PLATE OUTLINE (REVIEWED):"
PLATE_OUTLINE_CALLOUT_PREFIX = "PLATE OUTLINE CALLOUT:"
PLATE_OUTLINE_SOURCE_PREFIX = "PLATE OUTLINE SOURCE:"

_PLATE_OUTLINE_REVIEWED_RE = re.compile(
    r"^PLATE OUTLINE \(REVIEWED\): (?P<vertices>\d+) VERTICES; "
    r"(?P<chamfer>\d+) CHAMFER, (?P<oblique>\d+) OBLIQUE, (?P<straight>\d+) STRAIGHT$")
_PLATE_OUTLINE_SOURCE_RE = re.compile(
    r"^PLATE OUTLINE SOURCE: (?P<drawing>\S+) P(?P<page>\d+) (?P<detail>.+)$")


@dataclasses.dataclass(frozen=True)
class PlateOutlineText:
    """What one artifact states about its reviewed plate outline (no geometry, no verdict)."""
    occurrences: int
    vertex_count: int | None
    chamfer_count: int | None
    oblique_count: int | None
    straight_count: int | None
    callout: str | None
    source_drawing: str | None
    source_page: int | None
    source_detail: str | None


def format_plate_outline_rows(
    *, vertex_count: int, chamfer_count: int, oblique_count: int, straight_count: int,
    callout: str, drawing_id: str, page: int, detail: str,
) -> tuple[str, str, str]:
    """The three rows a reviewed outline prints. Primitives only; never geometry."""
    for name, value in (
            ("vertex_count", vertex_count), ("chamfer_count", chamfer_count),
            ("oblique_count", oblique_count), ("straight_count", straight_count),
            ("page", page)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{name} must be a non-negative int (got {value!r}).")
    for name, value in (("callout", callout), ("drawing_id", drawing_id), ("detail", detail)):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{name} must be a non-blank string (got {value!r}).")
    return (
        f"{PLATE_OUTLINE_REVIEWED_PREFIX} {vertex_count} VERTICES; "
        f"{chamfer_count} CHAMFER, {oblique_count} OBLIQUE, {straight_count} STRAIGHT",
        f"{PLATE_OUTLINE_CALLOUT_PREFIX} {' '.join(callout.split())}",
        f"{PLATE_OUTLINE_SOURCE_PREFIX} {' '.join(drawing_id.split())} "
        f"P{page} {' '.join(detail.split())}",
    )


def parse_plate_outline_text(text: str) -> PlateOutlineText:
    """Parse the reviewed outline rows from an artifact's extracted text.

    Line-based: the three rows are separate lines. Duplicate reviewed rows are counted so a
    caller can refuse a doubled annotation; a malformed source row leaves its fields None.
    """
    lines = [line.strip() for line in str(text).splitlines()]
    reviewed = [line for line in lines if line.startswith(PLATE_OUTLINE_REVIEWED_PREFIX)]
    callouts = [line for line in lines if line.startswith(PLATE_OUTLINE_CALLOUT_PREFIX)]
    sources = [line for line in lines if line.startswith(PLATE_OUTLINE_SOURCE_PREFIX)]
    reviewed_match = (
        _PLATE_OUTLINE_REVIEWED_RE.match(reviewed[0]) if reviewed else None)
    source_match = (
        _PLATE_OUTLINE_SOURCE_RE.match(sources[0]) if sources else None)
    return PlateOutlineText(
        occurrences=len(reviewed),
        vertex_count=int(reviewed_match.group("vertices")) if reviewed_match else None,
        chamfer_count=int(reviewed_match.group("chamfer")) if reviewed_match else None,
        oblique_count=int(reviewed_match.group("oblique")) if reviewed_match else None,
        straight_count=int(reviewed_match.group("straight")) if reviewed_match else None,
        callout=(
            callouts[0][len(PLATE_OUTLINE_CALLOUT_PREFIX):].strip() if callouts else None),
        source_drawing=(
            source_match.group("drawing") if source_match else None),
        source_page=int(source_match.group("page")) if source_match else None,
        source_detail=(
            source_match.group("detail") if source_match else None),
    )
