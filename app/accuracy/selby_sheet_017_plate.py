"""M67 — THE PAGE 17 PL008 COMPONENT SHEET: what page 17 supports, drawn, with the gap stated.

WHAT THIS PRODUCES
==================
ONE source-evidence component sheet for Selby C1136 page 17's PL008 plate, through the existing
component-plate detail generator:

    page 17 source evidence (app.accuracy.selby_sheet_017)
        -> resolve_page_17_plate_holes()   the four centres, datum-independent
        -> build_plate_without_holes()     the 180 x 340 x 20 outline, NO hole voids
        -> generate_component_plate_detail_pdf()
             a measured-outline component sheet, INCOMPLETE for its holes

WHY THE HOLES ARE NOT DRAWN
===========================
The plate detail states `4 X 22`; the same sheet's notes block states `ALL HOLES Ø18 mm UNO`.
The hole POSITIONS are established (the chains are symmetric, so no datum is guessed), but the
DIAMETER is not: choosing 22 or 18 would be an engineering decision this milestone must not make.
The existing generator has exactly one honest state for that case — `incomplete_notes` — and it
draws the plate outline and every measured dimension while withholding the holes, under
`INCOMPLETE — HOLES NOT DRAWN; HUMAN REVIEW REQUIRED`. The four resolved centres, the competing
diameters, the weld requirement and the source identity are printed as EVIDENCE lines, so the
sheet states exactly what is known and exactly what a human must decide.

WHAT THIS IS NOT
================
  - NOT an approved fabrication drawing, and NOT a welded or bolted assembly: the mating member
    is not on page 17, no weld is located or modelled, and the sheet says both things itself.
  - NOT a resolution of the Ø22/Ø18 conflict. Both values are printed; neither is chosen.
  - NOT a database, network, catalogue-decision or dispatch operation. It reads the local source
    PDF for identity, writes one PDF, and nothing else.
"""
from __future__ import annotations

import dataclasses
import hashlib
from pathlib import Path

from app.accuracy.selby_sheet_017 import (
    CHAIN_ALONG_LENGTH_MM,
    CHAIN_ALONG_WIDTH_MM,
    HOLE_DIAMETER_DETAIL_MM,
    HOLE_DIAMETER_GENERAL_NOTE_MM,
    HOLE_QUANTITY,
    PLATE_GRADE,
    PLATE_LENGTH_MM,
    PLATE_MARK,
    PLATE_QUANTITY,
    PLATE_SECTION,
    PLATE_THICKNESS_MM,
    PLATE_WIDTH_MM,
    SOURCE_DRAWING_NUMBER,
    SOURCE_ISSUE_DATE,
    SOURCE_REVISION,
    find_source_document,
    plate_material_row,
    resolve_page_17_plate_holes,
    source_refs,
)
from app.cad_engine.connections import build_plate_without_holes
from app.drawing_generator.interface import generate_component_plate_detail_pdf

__all__ = [
    "DRAWING_NUMBER",
    "INCOMPLETE_HEADING",
    "PlateSheetCheck",
    "PlateSheetVerification",
    "plate_solid",
    "build_page_17_plate_component_sheet",
    "verify_page_17_plate_component_sheet",
]

#: The component sheet's own drawing number: the source sheet plus the part mark. It never
#: claims a globally unique part identity — PL008 repeats across the Selby set.
DRAWING_NUMBER = f"{SOURCE_DRAWING_NUMBER}-{PLATE_MARK}"

INCOMPLETE_HEADING = "INCOMPLETE — HOLES NOT DRAWN; HUMAN REVIEW REQUIRED"

def _g(value: float) -> str:
    """A dimension as the drawing prints it: 85, not 85.0."""
    return f"{float(value):g}"


#: The two reasons the holes are withheld. Each names a SOURCE fact; neither interprets one.
#: Both quantities are formatted from the evidence module's own constants, so the sheet cannot
#: drift away from the source values it claims.
_INCOMPLETE_NOTES = (
    f"the plate detail states '{HOLE_QUANTITY} X {_g(HOLE_DIAMETER_DETAIL_MM)}' while the notes "
    f"block states 'ALL HOLES Ø{_g(HOLE_DIAMETER_GENERAL_NOTE_MM)} mm UNO'; no hole diameter "
    "is chosen.",
    "the member the four holes bolt to is not drawn or named on sheet 017, so no bolted member "
    "or attachment is modelled.",
)
_INCOMPLETE_SOURCE = (
    "SELBY-C1136 sheet 017 rev A, page 17 (plate detail and notes block)")


def _chain_text() -> str:
    """The source's two ordered chains, with the dimension each closes on."""
    along_length = " | ".join(_g(value) for value in CHAIN_ALONG_LENGTH_MM)
    along_width = " | ".join(_g(value) for value in CHAIN_ALONG_WIDTH_MM)
    return (f"CHAIN: {along_length} across {_g(PLATE_LENGTH_MM)}; "
            f"{along_width} across {_g(PLATE_WIDTH_MM)}")


def _centres_prefix() -> str:
    """The label that makes the resolver's frame unambiguous on the sheet."""
    return (f"CENTRES (ALONG {_g(PLATE_LENGTH_MM)}, "
            f"ACROSS {_g(PLATE_WIDTH_MM)}):")


def plate_solid():
    """The PL008 plate OUTLINE as the source states it, with NO hole voids.

    Oriented for the component sheet's own `PLATE: {x} × {y} × {z}` line: 180 mm across,
    340 mm along, 20 mm thick, matching the proven page-5 PL008 component sheet. No hole is
    cut, because the diameter is contested; `build_plate_without_holes` is the existing
    geometry for a plate whose hole voids are not established.
    """
    return build_plate_without_holes(
        {"width": PLATE_WIDTH_MM, "height": PLATE_LENGTH_MM,
         "thickness": PLATE_THICKNESS_MM},
        PLATE_MARK,
    )


def _evidence_lines() -> tuple[str, ...]:
    """The source evidence printed beside the outline — every value traced to page 17.

    The centres come from `resolve_page_17_plate_holes()`, never typed: if the resolver refuses,
    this function raises and no sheet is generated.
    """
    placement = resolve_page_17_plate_holes()
    if not placement.resolved:
        raise ValueError(
            "the page 17 chain does not place the holes without a guess: "
            + "; ".join(placement.reasons))
    centres = " ".join(
        f"({_g(x)},{_g(y)})" for x, y in placement.centres)
    return (
        f"DETAIL HOLES: {HOLE_QUANTITY} X {_g(HOLE_DIAMETER_DETAIL_MM)} (plate detail)",
        f"GENERAL NOTE: ALL HOLES Ø{_g(HOLE_DIAMETER_GENERAL_NOTE_MM)} mm UNO — "
        "CONFLICT, NOT RESOLVED",
        _chain_text(),
        f"{_centres_prefix()} {centres} — DATUM-INDEPENDENT",
        "WELD: ALL WELDS 6 mm FWAR UNO (REQUIREMENT, NOT LOCATED)",
    )


def build_page_17_plate_component_sheet(output_path: str | Path) -> Path:
    """Write the page-17 PL008 component sheet and return its path.

    Fails closed when the source document is absent or is not the pinned bytes: the sheet's
    SOURCE row and SHA-256 must be a checked identity, not a string this module typed.
    """
    if find_source_document() is None:
        raise ValueError(
            "the Selby C1136 source document is not present (or is not the pinned bytes); the "
            "page 17 component sheet is not generated without it.")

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
        incomplete_notes=_INCOMPLETE_NOTES,
        incomplete_source=_INCOMPLETE_SOURCE,
        extra_info_lines=_evidence_lines(),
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
    bytes (identity, dimensions, source provenance, and the incomplete-hole state) — never an
    engineering approval or a fabrication-ready claim.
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


def verify_page_17_plate_component_sheet(path: str | Path) -> PlateSheetVerification:
    """Read the generated PDF's bytes and verify what the page-17 sheet must state.

    Presence checks are the source identity, the plate's own dimensions, the source-stated
    mass/area, BOTH competing diameters, the resolved centres and the weld requirement. The
    negative checks prove the sheet does NOT claim drawn holes, a hole pattern, a reviewed
    no-hole state or a fabrication status. Dimensional correctness beyond the plate's own
    outline is not claimed here, and the Ø22/Ø18 conflict is left exactly as it is.
    """
    from pypdf import PdfReader

    artifact = Path(path)
    data = artifact.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    reader = PdfReader(str(artifact))
    text = "\n".join(page.extract_text() or "" for page in reader.pages)
    flat = _flat(text)

    detail_d, note_d = HOLE_DIAMETER_DETAIL_MM, HOLE_DIAMETER_GENERAL_NOTE_MM
    centres = " ".join(
        f"({_g(x)},{_g(y)})" for x, y in resolve_page_17_plate_holes().centres)
    required = (
        ("pdf_header", data.startswith(b"%PDF-"), "the artifact is not a PDF"),
        ("one_page", len(reader.pages) == 1, f"page count is {len(reader.pages)}, not 1"),
        ("mark", f"MARK {PLATE_MARK}" in flat, "the title block does not state the plate mark"),
        ("section", f"SECTION {PLATE_SECTION}" in flat,
         "the title block does not state the source section"),
        ("length", f"LENGTH {_g(PLATE_LENGTH_MM)} mm" in flat,
         "the title block does not state the source length"),
        ("quantity", f"QTY {PLATE_QUANTITY}" in flat,
         "the title block does not state the source quantity"),
        ("drawing_number", f"DRAWING NO. {DRAWING_NUMBER}" in flat,
         "the title block does not state the page-17 drawing number"),
        ("plate_dimensions",
         f"PLATE: {_g(PLATE_WIDTH_MM)} × {_g(PLATE_LENGTH_MM)} × {_g(PLATE_THICKNESS_MM)} mm"
         in flat,
         "the sheet does not state the measured plate outline"),
        ("incomplete_heading", INCOMPLETE_HEADING in flat,
         "the sheet does not state that its holes are not drawn"),
        ("detail_diameter", f"{HOLE_QUANTITY} X {_g(detail_d)}" in flat,
         "the plate detail's own hole call-out is not printed"),
        ("general_note_diameter", f"ALL HOLES Ø{_g(note_d)} mm UNO" in flat,
         "the competing general note is not printed"),
        ("conflict_not_resolved", "CONFLICT, NOT RESOLVED" in flat,
         "the sheet does not state that the diameter conflict is unresolved"),
        ("chains", _chain_text() in flat,
         "the source's own dimension chains are not printed"),
        ("centres", f"{_centres_prefix()} {centres}" in flat,
         "the resolved hole centres are not printed"),
        ("datum_independent", "DATUM-INDEPENDENT" in flat,
         "the sheet does not state that the centres need no datum"),
        ("weld_requirement", "ALL WELDS 6 mm FWAR UNO" in flat,
         "the source weld requirement is not printed"),
        ("weld_not_located", "REQUIREMENT, NOT LOCATED" in flat,
         "the sheet does not distinguish the weld requirement from a located weld"),
        ("source_identity", "SELBY-C1136 drawing 017 rev A page 17" in flat,
         "the source identity is not printed"),
        ("source_hash", "ecc3481e6ee61a4809cef8266b362e76a42e15d252b9dfb601191154c55b145b"
         in flat, "the source SHA-256 is not printed"),
        ("source_mass", "SOURCE MASS 9.6 kg" in flat,
         "the source-stated mass is not printed"),
        ("source_area", "SOURCE AREA 0.14 m²" in flat,
         "the source-stated area is not printed"),
        ("no_drawn_holes", "4-HOLE PLATE" not in flat and "HOLES: 4 ×" not in flat,
         "the sheet claims drawn holes although the diameter is unresolved"),
        ("no_pattern_claim", "PATTERN:" not in flat,
         "the sheet claims a hole pattern it did not draw"),
        ("not_no_holes", "NO-HOLE" not in flat,
         "the sheet misstates the withheld holes as a reviewed NO_HOLES plate"),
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
