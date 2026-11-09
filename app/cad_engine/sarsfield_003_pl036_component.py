"""SARSFIELD PL036 — THE FIRST GENUINE SOURCE-SUPPORTED FABRICATION FEATURE.

WHAT THIS IS
============
One real component drawing from the dedicated Sarsfield fitting sheet:

    FOR CONSTRUCTION/FITS.pdf, page 37, drawing PL036, revision 2
    SHA-256 1650d9afdb2f7974398accc22baa284659c6ddaf039f4aa824231aafddfa7c9f
    (69 pages; the transmittal lists PL036 rev 2 as FITTING / FABRICATION)

    90X10FL x 230, 1 required, steel grade 300+
    35 / 160 / 35 and 45 / 45, general note ``HLS 24 mm DIA UNO``

The dedicated drawing states the plate's only feature completely: TWO Ø24 holes,
35 mm from each 230-mm end (160 mm apart) and 45 mm from each 230-mm long edge —
that is, on the plate's 90-mm width centreline.  Both positions and the diameter
are PRINTED on this sheet; nothing is derived for the drawing.

ASSEMBLY CORROBORATION (RECORDED, NOT USED AS A DATUM)
======================================================
FABS.pdf page 3, drawing 003 revision 2 (SHA-256 cd30…beb7a), states the same
feature in its assembly context: ``2 x 24`` with dimensions 79 and 81 measured
from the member centreline.  The 89 mm SHS is drawn centred on the plate (its
centre is ~114.4 mm from the plate end), so those 79/81 values are the rounded
member-centre offsets of the dedicated drawing's 35/195.  The dedicated PL036
drawing governs the plate's hole positions; the assembly dimensions are recorded
as corroboration and are NOT used to derive the hole coordinates.  This also
explains — and records — the 1 mm difference between the two documents rather
than silently choosing one.

WHAT THIS DOES NOT ESTABLISH
============================
No other hole, cut, chamfer, bend, weld, contact face or 3D placement.  The
dedicated drawing does not print ``THRU``; this artifact models the two Ø24 holes
through the 10 mm plate as a stated drafting convention.  No dimensional or
engineering verification beyond the existing single-part identity/disclosure
presence check.  Engineering approval and fabrication readiness are NOT granted.
"""
from __future__ import annotations

import dataclasses
import datetime
import hashlib
from pathlib import Path

import cadquery as cq

from app.cad_engine.drawing_dispatch import SinglePartArtifactExpectation
from app.drawing_generator.interface import (
    generate_component_plate_detail_pdf,
    source_references_from_refs,
)

__all__ = [
    "FITS_PDF_SHA256",
    "FABS_PDF_SHA256",
    "MARK",
    "SECTION",
    "GRADE",
    "LENGTH_MM",
    "WIDTH_MM",
    "THICKNESS_MM",
    "QUANTITY",
    "SOURCE_DRAWING_ID",
    "SOURCE_DRAWING_NUMBER",
    "SOURCE_REVISION",
    "SOURCE_PAGE",
    "CORROBORATING_DRAWING_ID",
    "CORROBORATING_DRAWING_NUMBER",
    "CORROBORATING_REVISION",
    "CORROBORATING_PAGE",
    "HOLE_DIAMETER_MM",
    "HOLE_EDGE_OFFSETS_MM",
    "HOLE_SPACING_MM",
    "HOLE_LINE_ACROSS_MM",
    "DISCLAIMER",
    "EXTRA_INFO",
    "ASSEMBLY_CORROBORATION",
    "ComponentDrawingRefused",
    "ComponentArtifact",
    "hole_centres_mm",
    "build_holed_plate_solid",
    "source_refs",
    "assembly_source_refs",
    "artifact_expectation",
    "render_component",
]

FITS_PDF_SHA256 = "1650d9afdb2f7974398accc22baa284659c6ddaf039f4aa824231aafddfa7c9f"
FABS_PDF_SHA256 = "cd301684f04c6f4b67d90c0571006e9759d4393f6eda65ec131bf3953b5beb7a"
MARK = "PL036"
SECTION = "90X10FL"
GRADE = "300+"
LENGTH_MM = 230.0
WIDTH_MM = 90.0
THICKNESS_MM = 10.0
QUANTITY = 1

#: The DEDICATED PL036 fitting drawing — the primary, authoritative source.
SOURCE_DRAWING_ID = "Sarsfield FITS"
SOURCE_DRAWING_NUMBER = "PL036"
SOURCE_REVISION = "2"
SOURCE_PAGE = 37

#: The assembly sheet that states the same feature in its member context.
CORROBORATING_DRAWING_ID = "Sarsfield FABS"
CORROBORATING_DRAWING_NUMBER = "003"
CORROBORATING_REVISION = "2"
CORROBORATING_PAGE = 3

#: The dedicated drawing's general note is "HLS 24 mm DIA UNO"; the drawn holes are
#: Ø24, and FABS p3 states "2 x 24".  Count 2, diameter 24.
HOLE_DIAMETER_MM = 24.0
#: 35 mm from each 230-mm end; 160 mm apart.
HOLE_EDGE_OFFSETS_MM = (35.0, 35.0)
HOLE_SPACING_MM = 160.0
#: 45 / 45 across the 90-mm width: the holes lie on the plate's width centreline.
HOLE_LINE_ACROSS_MM = 45.0

ASSEMBLY_CORROBORATION = (
    "FABS p3 drawing 003 rev 2 states the same '2 x 24' feature for the assembly; "
    "its 79/81 dimensions are rounded offsets from the MEMBER centreline, which "
    "correspond to the dedicated PL036 drawing's printed 35/160/35. The dedicated "
    "PL036 drawing governs the plate's hole positions; the assembly values are "
    "recorded as corroboration, not used as a datum."
)

DISCLAIMER = (
    "COMPONENT-LEVEL FEATURE DEMONSTRATOR — NOT AN APPROVED FABRICATION DRAWING. "
    "Only the source-stated Ø24 holes are modelled; no other feature, weld, "
    "contact or 3D placement is claimed. ENGINEERING APPROVAL AND FABRICATION "
    "READINESS ARE NOT GRANTED."
)
EXTRA_INFO = (
    "SOURCE: FITS p37, DRAWING PL036 REV 2.",
    "HOLES: 2 x Ø24 — HLS 24 mm DIA UNO.",
    "DIMS: 35 / 160 / 35; 45 / 45 TO THE 90 mm WIDTH.",
    "FABS p3 (003): 2 x 24; 79/81 MEMBER-CENTRE (ROUNDED).",
    "NO CUT, CHAMFER, BEND, WELD, CONTACT OR PLACEMENT.",
    "THROUGH-HOLES: CONVENTION (NOT PRINTED 'THRU').",
)


class ComponentDrawingRefused(ValueError):
    """The verified component cannot support the requested drawing."""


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


def hole_centres_mm() -> tuple[tuple[float, float], ...]:
    """The two hole centres in the plate's (length, width) frame.

    35 mm from each end (160 mm apart) and 45 mm from each long edge, exactly as
    the dedicated PL036 drawing prints them.
    """
    if HOLE_EDGE_OFFSETS_MM != (35.0, 35.0):
        raise ComponentDrawingRefused(
            "the verified PL036 edge offsets have changed; no hole is moved.")
    if HOLE_EDGE_OFFSETS_MM[0] + HOLE_SPACING_MM + HOLE_EDGE_OFFSETS_MM[1] != LENGTH_MM:
        raise ComponentDrawingRefused(
            "35 + 160 + 35 does not close to the source-stated 230 mm plate length.")
    if HOLE_LINE_ACROSS_MM != WIDTH_MM / 2.0:
        raise ComponentDrawingRefused(
            "the verified 45 / 45 dimensions are not the plate width centreline.")
    y = HOLE_LINE_ACROSS_MM
    return (
        (HOLE_EDGE_OFFSETS_MM[0], y),
        (LENGTH_MM - HOLE_EDGE_OFFSETS_MM[1], y),
    )


def build_holed_plate_solid():
    """The 230 x 90 x 10 plate with exactly the two source-stated Ø24 holes."""
    if (LENGTH_MM != 230.0 or WIDTH_MM != 90.0 or THICKNESS_MM != 10.0
            or HOLE_DIAMETER_MM != 24.0):
        raise ComponentDrawingRefused(
            "the source-stated component dimensions have changed; this module "
            "draws only the verified 230 x 90 x 10 plate with 2 x Ø24 holes.")
    solid = cq.Solid.makeBox(LENGTH_MM, WIDTH_MM, THICKNESS_MM)
    for x, y in hole_centres_mm():
        if not (0 < x < LENGTH_MM and 0 < y < WIDTH_MM):
            raise ComponentDrawingRefused(
                f"hole centre ({x:g}, {y:g}) lies outside the plate; no hole is "
                "moved or added.")
        cutter = cq.Solid.makeCylinder(
            HOLE_DIAMETER_MM / 2.0,
            THICKNESS_MM + 2.0,
            cq.Vector(x, y, -1.0),
            cq.Vector(0.0, 0.0, 1.0),
        )
        solid = solid.cut(cutter)
    if not solid.isValid():
        raise ComponentDrawingRefused(
            "the holed plate solid is not valid; no drawing is produced.")
    bounds = solid.BoundingBox()
    if (bounds.xlen, bounds.ylen, bounds.zlen) != (
            LENGTH_MM, WIDTH_MM, THICKNESS_MM):
        raise ComponentDrawingRefused(
            "the holed plate's measured bounding box does not match the source "
            f"({bounds.xlen} x {bounds.ylen} x {bounds.zlen}); no drawing is produced.")
    return solid


def source_refs() -> tuple[dict[str, object], ...]:
    """The PRIMARY, dedicated PL036 source the feature is drawn from."""
    return ({
        "drawing_id": SOURCE_DRAWING_ID,
        "drawing_number": SOURCE_DRAWING_NUMBER,
        "revision": SOURCE_REVISION,
        "page": SOURCE_PAGE,
        "document_sha256": FITS_PDF_SHA256,
    },)


def assembly_source_refs() -> tuple[dict[str, object], ...]:
    """The corroborating assembly sheet; recorded, never used as the datum."""
    return ({
        "drawing_id": CORROBORATING_DRAWING_ID,
        "drawing_number": CORROBORATING_DRAWING_NUMBER,
        "revision": CORROBORATING_REVISION,
        "page": CORROBORATING_PAGE,
        "document_sha256": FABS_PDF_SHA256,
    },)


def artifact_expectation(path: str | Path) -> SinglePartArtifactExpectation:
    """The existing single-part expectation for THIS source-grounded sheet."""
    return SinglePartArtifactExpectation(
        path=Path(path),
        piece_mark=MARK,
        section=SECTION,
        length_mm=LENGTH_MM,
        quantity=QUANTITY,
        plate_detail_required=True,
        plate_dimensions_mm=(LENGTH_MM, WIDTH_MM, THICKNESS_MM),
        hole_groups=((2, HOLE_DIAMETER_MM),),
        chain_values_mm=(HOLE_SPACING_MM,),
        source_references=source_references_from_refs(source_refs()),
        source_document_sha256=FITS_PDF_SHA256,
    )


def render_component(
    output_path: str | Path, *, date: datetime.date,
) -> ComponentArtifact:
    """Render the PL036 feature sheet through the existing component-detail path.

    `date` is REQUIRED: the renderer would otherwise default to today, which is
    not a deterministic artifact property.
    """
    if not isinstance(date, datetime.date):
        raise TypeError(
            "date must be an explicit datetime.date; a component artifact is never "
            "stamped with an implicit 'today'.")
    path = generate_component_plate_detail_pdf(
        build_holed_plate_solid(),
        output_path,
        mark=MARK,
        section=SECTION,
        length_mm=LENGTH_MM,
        quantity=QUANTITY,
        material=GRADE,
        revision="A",
        date=date,
        drawing_number=f"003-{MARK}",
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
        width_mm=WIDTH_MM,
        length_mm=LENGTH_MM,
        thickness_mm=THICKNESS_MM,
        quantity=QUANTITY,
        source_document_sha256=FITS_PDF_SHA256,
    )
