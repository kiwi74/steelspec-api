"""A007 PL013 — FIRST GENUINE-SOURCE COMPONENT (ENVELOPE ONLY).

WHAT THIS IS
============
One real component drawing from the verified Sarsfield A007 source set:

    ASSY.pdf, drawing A007, revision 2, page 7 (SHA-256 ae5a…e93c14)
    PL013  75X12FL  300+  length 200 mm  quantity 2

The source states the flat-bar designation and length; `75X12FL` is 75 mm wide and
12 mm thick.  The component is therefore a 75 x 200 x 12 mm rectangular ENVELOPE.

WHAT IT DOES NOT ESTABLISH
==========================
The source does not establish PL013's holes, cuts, chamfers, bends, datum, placement,
contact face or weld.  In particular the package carries competing general notes — A007
page 7 says `ALL HOLES 22 mm DIAM UNO`, while the 006X component sheet says
`ALL HOLES 14 mm DIAM UNO` — so this drawing chooses NO diameter, draws NO hole, and
states that omitted features are not absent features.  It is an INCOMPLETE
component-level geometry demonstrator, not an approved fabrication drawing.

This module reuses the existing plate geometry (CadQuery box), the existing component
plate detail renderer and the existing single-part identity verifier.  It is not a
parallel CAD or drawing system.
"""
from __future__ import annotations

import dataclasses
import datetime
import hashlib
import re
from pathlib import Path

import cadquery as cq

from app.drawing_generator.interface import generate_component_plate_detail_pdf

__all__ = [
    "ASSY_PDF_SHA256",
    "MARK",
    "SECTION",
    "LENGTH_MM",
    "QUANTITY",
    "WIDTH_MM",
    "THICKNESS_MM",
    "MATERIAL",
    "SOURCE_DRAWING_ID",
    "SOURCE_DRAWING_NUMBER",
    "SOURCE_REVISION",
    "SOURCE_PAGE",
    "NOTE_HOLES",
    "NOTE_CONFLICT",
    "DISCLAIMER",
    "ComponentDrawingRefused",
    "ComponentArtifact",
    "parse_flat_section",
    "validate_source_section",
    "build_envelope_solid",
    "source_refs",
    "render_component",
]

ASSY_PDF_SHA256 = "ae5a9891062d1553b4157cc0c7f183886ff5ff386b838ad54de397a58ee93c14"
MARK = "PL013"
SECTION = "75X12FL"
LENGTH_MM = 200.0
QUANTITY = 2
WIDTH_MM = 75.0
THICKNESS_MM = 12.0
MATERIAL = "300+"
SOURCE_DRAWING_ID = "Sarsfield ASSY"
SOURCE_DRAWING_NUMBER = "A007"
SOURCE_REVISION = "2"
SOURCE_PAGE = 7

NOTE_HOLES = (
    "HOLE EVIDENCE NOT ESTABLISHED — HOLES NOT DRAWN; OMITTED FEATURES ARE NOT "
    "ABSENT FEATURES."
)
NOTE_CONFLICT = (
    "A007 p7: 22 mm HOLES; 006X p6: 14 mm — NOT RECONCILED; NO DIAMETER CHOSEN."
)
DISCLAIMER = (
    "COMPONENT-LEVEL ENVELOPE DEMONSTRATOR — NOT AN APPROVED FABRICATION DRAWING. "
    "No hole, cut, chamfer, bend, weld, contact or 3D placement is claimed. "
    "ENGINEERING APPROVAL AND FABRICATION READINESS ARE NOT GRANTED."
)
EXTRA_INFO = (
    "SOURCE ISSUE: 30-04-18 ISSUED FOR FABRICATION (LITERAL; STATUS UNKNOWN).",
    "LOCAL FRAME: X = WIDTH 75, Y = LENGTH 200; NO SOURCE DATUM OR PLACEMENT.",
    "PROJECT-WIDE A007: CONFLICTED (006x/006X, 032x/032X, 035x/035X; "
    "PL038 QTY 2 vs 1+1 — NOT SETTLED).",
)

_SECTION = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*[Xx]\s*(\d+(?:\.\d+)?)\s*(FL|PL)\s*$")


class ComponentDrawingRefused(ValueError):
    """The source designation cannot support the requested envelope."""


@dataclasses.dataclass(frozen=True)
class ComponentArtifact:
    path: Path
    sha256: str
    mark: str
    section: str
    width_mm: float
    length_mm: float
    thickness_mm: float
    quantity: int
    source_document_sha256: str


def parse_flat_section(section: str) -> tuple[float, float, str]:
    """Parse one flat-bar designation, or refuse.

    Only `<width>X<thickness><FL|PL>` is accepted.  Nothing is rounded, defaulted or
    looked up in a catalogue; the two numbers are the source's own designation.
    """
    match = _SECTION.fullmatch(section or "")
    if match is None:
        raise ComponentDrawingRefused(
            f"section {section!r} is not a flat-bar designation of the form "
            "WIDTHxTHICKNESS(FL|PL); no envelope is inferred for it.")
    width, thickness = float(match.group(1)), float(match.group(2))
    family = match.group(3)
    if not (0 < width and 0 < thickness):
        raise ComponentDrawingRefused(
            f"section {section!r} does not state positive width and thickness.")
    return width, thickness, family


def validate_source_section(section: str) -> tuple[float, float]:
    """Parse a designation and require it to equal the verified PL013 source row."""
    width, thickness, family = parse_flat_section(section)
    if family not in ("FL", "PL"):
        raise ComponentDrawingRefused(
            f"section {section!r} is not a flat plate family (got {family!r}).")
    if (width, thickness) != (WIDTH_MM, THICKNESS_MM):
        raise ComponentDrawingRefused(
            f"section {section!r} states {width:g} x {thickness:g}, but the verified "
            f"A007 row requires {WIDTH_MM:g} x {THICKNESS_MM:g}.")
    return width, thickness


def _validated_dimensions() -> tuple[float, float]:
    return validate_source_section(SECTION)


def build_envelope_solid():
    """The 75 x 200 x 12 mm rectangular blank. No hole, cut, chamfer or bend is made."""
    width, thickness = _validated_dimensions()
    return cq.Solid.makeBox(width, LENGTH_MM, thickness)


def source_refs() -> tuple[dict[str, object], ...]:
    return ({
        "drawing_id": SOURCE_DRAWING_ID,
        "drawing_number": SOURCE_DRAWING_NUMBER,
        "revision": SOURCE_REVISION,
        "page": SOURCE_PAGE,
        "document_sha256": ASSY_PDF_SHA256,
    },)


def render_component(
    output_path: str | Path, *, date: datetime.date,
) -> ComponentArtifact:
    """Render the PL013 envelope sheet through the existing component-detail path.

    `date` is REQUIRED: the renderer would otherwise default to today, which is not a
    deterministic artifact property.  Every other identity field is explicit; no source
    default (quantity 1, revision A, COMP-<mark>, NOT SPECIFIED) is relied on.
    """
    if not isinstance(date, datetime.date):
        raise TypeError(
            "date must be an explicit datetime.date; a component artifact is never "
            "stamped with an implicit 'today'.")
    width, thickness = _validated_dimensions()
    path = generate_component_plate_detail_pdf(
        build_envelope_solid(),
        output_path,
        mark=MARK,
        section=SECTION,
        length_mm=LENGTH_MM,
        quantity=QUANTITY,
        material=MATERIAL,
        revision="A",
        date=date,
        drawing_number="A007-PL013",
        incomplete_notes=(NOTE_HOLES, NOTE_CONFLICT),
        incomplete_source=(
            "Sarsfield ASSY.pdf page 7, drawing A007 revision 2; content SHA-256 "
            + ASSY_PDF_SHA256),
        extra_info_lines=EXTRA_INFO,
        source_refs=source_refs(),
        demonstrator_note=DISCLAIMER,
    )
    path = Path(path)
    return ComponentArtifact(
        path=path,
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        mark=MARK,
        section=SECTION,
        width_mm=width,
        length_mm=LENGTH_MM,
        thickness_mm=thickness,
        quantity=QUANTITY,
        source_document_sha256=ASSY_PDF_SHA256,
    )
