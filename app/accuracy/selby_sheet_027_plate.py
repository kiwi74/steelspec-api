"""M67C — THE PAGE 27 PL008 COMPONENT SHEET: a hole-bearing component detail from page 27.

WHAT THIS PRODUCES
==================
ONE source-evidence component sheet for Selby C1136 page 27's PL008 plates, through the existing
component-plate detail generator:

    page 27 source evidence (app.accuracy.selby_sheet_027)
        -> resolve_page_27_plate_holes()   the four centres, datum-independent
        -> build_plate_with_hole_centres() the 180 x 340 x 20 plate, four Ø22 holes cut
        -> generate_component_plate_detail_pdf()
             a measured 4-hole component detail, source-attributed

WHY THIS PAGE SUPPORTS A HOLE-BEARING OUTPUT
============================================
Page 27 has no general hole note. The plate detail's `4 X 22` is the only hole call-out, and it
is not contradicted anywhere on the sheet. The chains are symmetric, so the four positions are
established without a datum decision. Unlike the page-17 sheet, the holes ARE drawn here — the
source supports the diameter.

WHAT THIS IS NOT
================
  - NOT an approved fabrication drawing: the generator's own masthead says so, and the source
    is FOR APPROVAL.
  - NOT a connection or an assembly: no mating member, attachment face, position, project-space
    location or located weld is modelled. The six-inch-fillet note is printed as a REQUIREMENT,
    explicitly not a located weld.
  - NOT page 17's output and not a copy of its assumptions: the member is 027X, the quantity is
    TWO, the source is page 27, and there is no Ø18 conflict to preserve.
"""
from __future__ import annotations

import dataclasses
import hashlib
from pathlib import Path

from app.accuracy.selby_sheet_027 import (
    CHAIN_ALONG_LENGTH_MM,
    CHAIN_ALONG_WIDTH_MM,
    HOLE_DIAMETER_MM,
    HOLE_QUANTITY,
    PLATE_GRADE,
    PLATE_LENGTH_MM,
    PLATE_MARK,
    PLATE_QUANTITY,
    PLATE_SECTION,
    PLATE_THICKNESS_MM,
    PLATE_WIDTH_MM,
    SOURCE_DOCUMENT_SHA256,
    SOURCE_DRAWING_NUMBER,
    SOURCE_ISSUE_DATE,
    SOURCE_REVISION,
    WELD_REQUIREMENT,
    find_source_document,
    plate_material_row,
    resolve_page_27_plate_holes,
    source_refs,
)
from app.cad_engine.connections import build_plate_with_hole_centres
from app.drawing_generator.interface import generate_component_plate_detail_pdf

__all__ = [
    "DRAWING_NUMBER",
    "PlateSheetCheck",
    "PlateSheetVerification",
    "plate_solid",
    "build_page_27_plate_component_sheet",
    "verify_page_27_plate_component_sheet",
]

#: The component sheet's own drawing number: the source sheet plus the part mark. It never
#: claims a globally unique part identity — PL008 repeats across the Selby set.
DRAWING_NUMBER = f"{SOURCE_DRAWING_NUMBER}-{PLATE_MARK}"


def _g(value: float) -> str:
    """A dimension as the drawing prints it: 85, not 85.0."""
    return f"{float(value):g}"


def _hole_records() -> tuple[dict, ...]:
    """The four source centres mapped into the plate solid's own frame, or a refusal.

    The resolver returns `(along the 340 length, across the 180 width)`. The component solid is
    built as x = across the width and y = along the length, so the mapping is explicit and
    comes from the resolved placement — never from typed coordinates.
    """
    placement = resolve_page_27_plate_holes()
    if not placement.resolved:
        raise ValueError(
            "the page 27 chain does not place the holes without a guess: "
            + "; ".join(placement.reasons))
    return tuple(
        {"x": float(across_width), "y": float(along_length),
         "diameter": float(HOLE_DIAMETER_MM)}
        for along_length, across_width in placement.centres
    )


def plate_solid():
    """The PL008 plate as the source states it, with the four `4 X 22` holes cut.

    Oriented for the component sheet's own `PLATE: {x} × {y} × {z}` line: 180 mm across,
    340 mm along, 20 mm thick. The hole centres come from the resolved source chains.
    """
    return build_plate_with_hole_centres(
        {"width": PLATE_WIDTH_MM, "height": PLATE_LENGTH_MM,
         "thickness": PLATE_THICKNESS_MM},
        _hole_records(),
        PLATE_MARK,
    )


def build_page_27_plate_component_sheet(output_path: str | Path) -> Path:
    """Write the page-27 PL008 component sheet and return its path.

    Fails closed when the source document is absent or is not the pinned bytes: the sheet's
    SOURCE row and SHA-256 must be a checked identity, not a string this module typed.
    """
    if find_source_document() is None:
        raise ValueError(
            "the Selby C1136 source document is not present (or is not the pinned bytes); the "
            "page 27 component sheet is not generated without it.")

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    return generate_component_plate_detail_pdf(
        plate_solid(),
        output_path,
        mark=PLATE_MARK,
        section=PLATE_SECTION,
        length_mm=PLATE_LENGTH_MM,
        quantity=PLATE_QUANTITY,
        material=PLATE_GRADE,
        revision=SOURCE_REVISION,
        date=SOURCE_ISSUE_DATE,
        drawing_number=DRAWING_NUMBER,
        weld_requirement=WELD_REQUIREMENT,
        source_refs=source_refs(),
        source_material_row=plate_material_row(),
    )


@dataclasses.dataclass(frozen=True)
class PlateSheetCheck:
    """One check on the generated artifact's OWN bytes and text."""

    name: str
    passed: bool
    detail: str


@dataclasses.dataclass(frozen=True)
class PlateSheetVerification:
    """The artifact's identity, the checks that ran, and their outcome.

    `verified` is True only when EVERY check passed. It is a statement about the generated
    bytes (identity, measured geometry, source provenance, and the drawn hole pattern) — never
    an engineering approval, a connection verification or a fabrication-ready claim.
    """

    artifact_path: Path
    sha256: str
    file_size_bytes: int
    page_count: int
    checks: tuple[PlateSheetCheck, ...]
    text: str

    @property
    def verified(self) -> bool:
        return bool(self.checks) and all(check.passed for check in self.checks)

    @property
    def failures(self) -> tuple[PlateSheetCheck, ...]:
        return tuple(check for check in self.checks if not check.passed)


def _flat(text: str) -> str:
    return " ".join(text.split())


def verify_page_27_plate_component_sheet(path: str | Path) -> PlateSheetVerification:
    """Read the generated PDF's bytes and verify what the page-27 sheet must state.

    Presence checks are the source identity, the plate's own dimensions and quantity, the
    measured four-hole pattern, the source-stated mass/area and the weld REQUIREMENT. The
    negative checks prove the sheet does NOT claim a general Ø18 hole note (page 27 has none),
    an assembly total, a mating member, a position, an attachment, a located weld or a
    fabrication-approval status.
    """
    from pypdf import PdfReader

    artifact = Path(path)
    data = artifact.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    reader = PdfReader(str(artifact))
    text = "\n".join(page.extract_text() or "" for page in reader.pages)
    flat = _flat(text)

    chain = " ".join(
        _g(value) for value in (*CHAIN_ALONG_WIDTH_MM, *CHAIN_ALONG_LENGTH_MM))
    required = (
        ("pdf_header", data.startswith(b"%PDF-"), "the artifact is not a PDF"),
        ("one_page", len(reader.pages) == 1, f"page count is {len(reader.pages)}, not 1"),
        ("mark", f"MARK {PLATE_MARK}" in flat, "the title block does not state the plate mark"),
        ("section", f"SECTION {PLATE_SECTION}" in flat,
         "the title block does not state the source section"),
        ("length", f"LENGTH {_g(PLATE_LENGTH_MM)} mm" in flat,
         "the title block does not state the source length"),
        ("quantity", f"QTY {PLATE_QUANTITY}" in flat,
         "the title block does not state the source quantity (TWO plates)"),
        ("drawing_number", f"DRAWING NO. {DRAWING_NUMBER}" in flat,
         "the title block does not state the page-27 drawing number"),
        ("plate_dimensions",
         f"PLATE: {_g(PLATE_WIDTH_MM)} × {_g(PLATE_LENGTH_MM)} × "
         f"{_g(PLATE_THICKNESS_MM)} mm" in flat,
         "the sheet does not state the measured plate outline"),
        ("detail_title", "4-HOLE PLATE — COMPONENT DETAIL" in flat,
         "the sheet is not titled as a four-hole component detail"),
        ("hole_count_and_diameter", f"HOLES: {HOLE_QUANTITY} × Ø{_g(HOLE_DIAMETER_MM)}" in flat,
         "the sheet does not state the measured four Ø22 holes"),
        ("pattern", "PATTERN: 90 H × 170 V" in flat,
         "the sheet does not state the measured 90 H x 170 V pattern"),
        ("chains", chain in flat,
         "the source's 45|90|45 and 85|170|85 chains are not printed"),
        ("source_identity", "SELBY-C1136 drawing 027X rev A page 27" in flat,
         "the source identity is not printed"),
        ("source_hash", SOURCE_DOCUMENT_SHA256 in flat,
         "the source SHA-256 is not printed"),
        ("source_mass", "SOURCE MASS 19.2 kg" in flat,
         "the source-stated mass for TWO plates is not printed"),
        ("source_area", "SOURCE AREA 0.29 m²" in flat,
         "the source-stated area for TWO plates is not printed"),
        ("weld_requirement",
         "WELD REQUIRED: FILLET 6 mm, ALL ROUND, UNLESS NOTED OTHERWISE" in flat,
         "the source weld requirement is not printed"),
        ("weld_not_located", "NOT A LOCATED WELD" in flat,
         "the sheet does not distinguish the weld requirement from a located weld"),
        ("component_not_shop_drawing", "NOT AN APPROVED FABRICATION DRAWING" in flat,
         "the sheet does not identify itself as a non-approved component detail"),
        # Negative claims: page 27 supports none of these, and the sheet must not invent them.
        ("no_general_hole_note", "ALL HOLES" not in flat,
         "the sheet claims a general hole note that page 27 does not state"),
        ("no_18_diameter", "Ø18" not in flat and "18 mm UNO" not in flat,
         "the sheet carries a diameter page 27 does not state"),
        ("no_incomplete_claim", "INCOMPLETE" not in flat,
         "the sheet states an incompleteness claim although its holes are drawn"),
        ("no_no_hole_claim", "NO-HOLE" not in flat,
         "the sheet misstates the plate as hole-less"),
        ("no_assembly_total", "108.9" not in flat and "TOTAL WEIGHT" not in flat,
         "the sheet presents the assembly total as the plate's"),
        ("no_other_parts", "PL010" not in flat and "PL012" not in flat,
         "the sheet claims a web plate outside this component"),
        ("no_page_17_assumptions", "017" not in flat and "A001" not in flat,
         "the sheet carries a page-17 member/assembly mark"),
        ("no_position_claim", "POSITION" not in flat and "ATTACHMENT" not in flat,
         "the sheet claims a position or attachment page 27 does not establish"),
        ("no_bolts_claim", "BOLTS:" not in flat,
         "the sheet claims bolt hardware it did not model"),
    )
    checks = tuple(
        PlateSheetCheck(name=name, passed=bool(passed), detail="" if passed else detail)
        for name, passed, detail in required
    )
    return PlateSheetVerification(
        artifact_path=artifact,
        sha256=digest,
        file_size_bytes=len(data),
        page_count=len(reader.pages),
        checks=checks,
        text=text,
    )
