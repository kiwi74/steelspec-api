"""M67 — SELBY C1136 SHEET 017 (PAGE 17): the source's own statements about connection 017/PL008.

WHAT THIS IS
============
The REFERENCE side of page 17, recorded as plain source evidence: the two shop-material-list
rows, the notes block, the plate's own detail (`180X20FL X 340`, `4 X 22`, `85 | 170 | 85`,
`45 | 90 | 45`), the beam's own elevation values, and the source issue identity pinned to the
drawing's bytes. Nothing here reads a fixture, matches a section, builds geometry or draws
anything; it states what the drawing says.

WHAT THE SOURCE FIXES, AND WHAT IT DOES NOT
===========================================
Fixed and recorded:

  * PL008 is `180X20FL 300 340 1 0.14 9.6` — 180 mm wide, 20 mm thick, 340 mm long, grade 300.
  * The plate detail prints FOUR holes as `4 X 22`, located by the symmetric chains
    `85 | 170 | 85` along the 340 mm length and `45 | 90 | 45` across the 180 mm width.
  * The notes block states `ALL WELDS 6 mm FWAR UNO` — a fillet-weld REQUIREMENT (6 mm, all
    round, default scope), not a located weld.
  * The beam is `310UB40 - 4593 LG (304.0 X 165.0)`; the material list's length cell is 4592,
    its overall dimension is `4613 OVERALL`, and the two web holes are `40` from one end at
    `82` / `140`.

NOT fixed — and deliberately NOT chosen here:

  * HOLE DIAMETER. The plate detail says `4 X 22`; the same sheet's notes block says
    `ALL HOLES Ø18 mm UNO`. Both are the source's own statements about this plate's holes.
    This module records both (`HOLE_DIAMETER_COMPETING_MM`) and chooses neither. A
    fabrication artifact may not print either one as established until a human decides.
  * THE MATING MEMBER. The four holes bolt the plate to a member that sheet 017 does not
    draw or name. The captured connection names only `017` and `PL008`.
  * POSITION, PROJECT-SPACE LOCATION AND ATTACHMENT SURFACE. The drawing shows the plate at
    one END of 017, but the sheet defines no start/end datum and no project frame, so the
    engine's START/END vocabulary cannot be assigned from this page.
  * The second web-hole connection at the other end of 017 is visible but is not the
    `017/PL008` candidate and is not recorded as a connection here.

WHAT IS SAFE TO CONCLUDE FROM THE CHAINS
========================================
The chains are SYMMETRIC on both axes, so they place the same four centres measured from
either end: the hole POSITIONS are established without a datum decision. That is arithmetic,
not an engineering interpretation, and `resolve_page_17_plate_holes()` returns the four
centres with `HolePlacement.datum_independent=True`. It does NOT establish the diameter.

SOURCE IDENTITY
===============
`FABs.pdf`, 32 pages, SHA-256
`ecc3481e6ee61a4809cef8266b362e76a42e15d252b9dfb601191154c55b145b` (the same reviewed
document pinned by `selby_sheet_005`); sheet 017, revision A, page 17 (1-based); title block
`A3 C1136 017`, issue `FOR APPROVAL 10/10/18`, project `Selby Square`, client `Urban
Fabrication`, contract `C1136`.
"""
from __future__ import annotations

import dataclasses
import datetime
import hashlib
import os
from pathlib import Path

from app.cad_engine.package_coverage import UnresolvedItem
from app.cad_engine.plate_hole_detail import (
    HolePlacement,
    PlateHoleDetail,
    resolve_hole_placement,
)
from app.cad_engine.weld_requirements import (
    WELD_TYPE_FILLET,
    WeldRequirement,
    validate_weld_requirement,
)
from app.drawing_generator.material_list import (
    SourceMaterialList,
    SourceMaterialListRow,
    build_source_material_list,
)

__all__ = [
    "SOURCE_DRAWING_ID",
    "SOURCE_DRAWING_NUMBER",
    "SOURCE_REVISION",
    "SOURCE_PAGE_NUMBER",
    "SOURCE_PAGE_COUNT",
    "SOURCE_ISSUE_DATE",
    "SOURCE_ISSUE_STATUS",
    "SOURCE_DOCUMENT_SHA256",
    "SOURCE_CITATION",
    "SOURCE_MATERIAL_LIST_CITATION",
    "SOURCE_PROJECT_NAME",
    "SOURCE_CONTRACT",
    "SOURCE_UNITS",
    "SOURCE_PDF_CANDIDATES",
    "SOURCE_ROWS",
    "SOURCE_MATERIAL_LIST",
    "SOURCE_MEMBERS",
    "GENERAL_NOTES",
    "GENERAL_NOTES_SOURCE",
    "CONNECTION_DETAIL_REFERENCE",
    "CONNECTION_MEMBERS",
    "CONNECTION_TYPE_TEXT",
    "PLATE_MARK",
    "PLATE_SECTION",
    "PLATE_GRADE",
    "PLATE_WIDTH_MM",
    "PLATE_LENGTH_MM",
    "PLATE_THICKNESS_MM",
    "PLATE_QUANTITY",
    "PLATE_AREA_M2",
    "PLATE_WEIGHT_KG",
    "HOLE_QUANTITY",
    "HOLE_DIAMETER_DETAIL_MM",
    "HOLE_DIAMETER_GENERAL_NOTE_MM",
    "HOLE_DIAMETER_COMPETING_MM",
    "CHAIN_ALONG_LENGTH_MM",
    "CHAIN_ALONG_WIDTH_MM",
    "DETAIL_CITATION",
    "BEAM_SECTION",
    "BEAM_GRADE",
    "BEAM_LIST_LENGTH_MM",
    "BEAM_LONG_GOING_MM",
    "BEAM_DEPTH_MM",
    "BEAM_WIDTH_MM",
    "SOURCE_OVERALL_MM",
    "WEB_HOLE_EDGE_MM",
    "WEB_HOLE_SPACINGS_MM",
    "BEAM_LENGTH_DISCREPANCY_NOTE",
    "WELD_REQUIREMENT",
    "UNRESOLVED_ITEMS",
    "PlateSourceEvidence",
    "plate_source_evidence",
    "plate_hole_detail",
    "resolve_page_17_plate_holes",
    "plate_material_row",
    "source_refs",
    "sha256_of",
    "find_source_document",
    "verify_source_document",
]

SOURCE_DRAWING_ID = "SELBY-C1136"
SOURCE_DRAWING_NUMBER = "017"
SOURCE_REVISION = "A"
SOURCE_PAGE_NUMBER = 17
SOURCE_PAGE_COUNT = 32
#: The sheet's own title-block issue date (10/10/18); used as the generated sheet's date so a
#: rebuild is deterministic and the artifact states the source's date, not "today".
SOURCE_ISSUE_DATE = datetime.date(2018, 10, 10)
#: The source's OWN title-block status. `FOR APPROVAL` is NOT an approved fabrication
#: instruction; this module never promotes it.
SOURCE_ISSUE_STATUS = "FOR_APPROVAL"
SOURCE_DOCUMENT_SHA256 = (
    "ecc3481e6ee61a4809cef8266b362e76a42e15d252b9dfb601191154c55b145b")

SOURCE_CITATION = "SELBY-C1136 drawing 017 rev A page 17"
SOURCE_MATERIAL_LIST_CITATION = (
    "SELBY-C1136 sheet 017 rev A, page 17, SHOP MATERIAL LIST FOR 1 ASSEMBLY "
    "(source totals 5.92 m2 / 195.1 kg)")

SOURCE_PROJECT_NAME = "Selby Square"
SOURCE_CONTRACT = "C1136"
SOURCE_UNITS = "mm"

SOURCE_PDF_CANDIDATES = (
    Path.home() / "Downloads" / "Blair docs" / "Selby FABs copy.pdf",
    Path.home() / "Downloads" / "SteelSpec" / "FABs.pdf",
    Path.home() / "Downloads" / "FABs.pdf",
)

#: The two rows exactly as the sheet prints them: (mark, size, grade, length, qty, area, weight,
#: quoted source row).
SOURCE_ROWS = (
    ("017", "310UB40", "300", 4592, 1, 5.78, 185.5,
     "017 310UB40 300 4592 1 5.78 185.5"),
    ("PL008", "180X20FL", "300", 340, 1, 0.14, 9.6,
     "PL008 180X20FL 300 340 1 0.14 9.6"),
)


def _row(mark, section, grade, length_mm, quantity, area_m2, source_weight_kg, quoted) -> \
        SourceMaterialListRow:
    """One source row, verbatim. `catalogue` is deliberately NOT populated: a catalogue
    comparison is not a source statement, and this module records only the drawing."""
    return SourceMaterialListRow(
        mark=mark, section=section, grade=grade, length_mm=length_mm, quantity=quantity,
        area_m2=area_m2, source_weight_kg=source_weight_kg,
        source_citation=(
            f"SELBY-C1136 sheet 017 rev A, page 17, SHOP MATERIAL LIST FOR 1 ASSEMBLY: "
            f"{quoted!r}"),
        source_document_sha256=SOURCE_DOCUMENT_SHA256,
    )


SOURCE_MATERIAL_LIST: SourceMaterialList = build_source_material_list(
    (_row(*data) for data in SOURCE_ROWS),
    source_citation=SOURCE_MATERIAL_LIST_CITATION,
    source_document_sha256=SOURCE_DOCUMENT_SHA256,
    source_drawing_id=SOURCE_DRAWING_ID,
    source_page=SOURCE_PAGE_NUMBER,
    stated_total_area_m2=5.92,
    stated_total_weight_kg=195.1,
)

#: The sheet's notes block, verbatim. They are source EVIDENCE. In particular the Ø18 note is
#: printed here side by side with the detail's `4 X 22`; this module does not reconcile them.
GENERAL_NOTES = (
    "ALL HOLES Ø18 mm UNO",
    "ALL WELDS 6 mm FWAR UNO",
    "TOTAL WEIGHT 195.1 kg.",
    "STEEL GRADE 300 UNO",
)
GENERAL_NOTES_SOURCE = "SELBY-C1136 sheet 017 rev A, page 17, notes block"

SOURCE_MEMBERS = {
    mark: {
        "mark": mark, "section": section, "grade": grade, "length_mm": length,
        "quantity": quantity, "area_m2": area, "source_weight_kg": weight,
    }
    for mark, section, grade, length, quantity, area, weight, _quoted in SOURCE_ROWS
}

#: The captured connection this evidence is for. `VIEW A-A` is the sheet's own detail reference.
CONNECTION_DETAIL_REFERENCE = "VIEW A-A"
CONNECTION_MEMBERS = ("017", "PL008")
CONNECTION_TYPE_TEXT = "bolted and welded"

#: PL008 as the material list and plate detail state it. `PLATE_LENGTH_MM` is the 340 cell;
#: `PLATE_WIDTH_MM` is the 180 in the designation.
PLATE_MARK = "PL008"
PLATE_SECTION = "180X20FL"
PLATE_GRADE = "300"
PLATE_WIDTH_MM = 180.0
PLATE_LENGTH_MM = 340.0
PLATE_THICKNESS_MM = 20.0
PLATE_QUANTITY = 1
PLATE_AREA_M2 = 0.14
PLATE_WEIGHT_KG = 9.6

HOLE_QUANTITY = 4
#: The plate detail's own call-out, `4 X 22`.
HOLE_DIAMETER_DETAIL_MM = 22.0
#: The same sheet's notes block, `ALL HOLES Ø18 mm UNO`.
HOLE_DIAMETER_GENERAL_NOTE_MM = 18.0
#: Both source statements, recorded side by side. NO value is chosen between them.
HOLE_DIAMETER_COMPETING_MM = (
    HOLE_DIAMETER_DETAIL_MM,
    HOLE_DIAMETER_GENERAL_NOTE_MM,
)

#: The source's dimension chains, in the order the detail prints them. Each closes exactly on
#: the plate's own dimension: 85 + 170 + 85 = 340 and 45 + 90 + 45 = 180.
CHAIN_ALONG_LENGTH_MM = (85.0, 170.0, 85.0)
CHAIN_ALONG_WIDTH_MM = (45.0, 90.0, 45.0)

DETAIL_CITATION = (
    "SELBY-C1136 sheet 017 rev A, page 17, plate detail: '4 X 22', "
    "'180X20FL X 340', chain 85|170|85 along 340 mm and 45|90|45 across 180 mm.")

#: The beam's own elevation values, recorded for completeness. They are NOT used to infer a
#: connection position, location or attachment.
BEAM_SECTION = "310UB40"
BEAM_GRADE = "300"
BEAM_LIST_LENGTH_MM = 4592
BEAM_LONG_GOING_MM = 4593
BEAM_DEPTH_MM = 304.0
BEAM_WIDTH_MM = 165.0
SOURCE_OVERALL_MM = 4613
WEB_HOLE_EDGE_MM = 40.0
WEB_HOLE_SPACINGS_MM = (82.0, 140.0)

#: The sheet's own 1 mm length inconsistency: the material-list cell says 4592, the elevation
#: says `4593 LG`. It is RECORDED, not reconciled, and it is not used by the plate evidence.
BEAM_LENGTH_DISCREPANCY_NOTE = (
    "the 017 material-list LENGTH cell is 4592 while the elevation prints '310UB40 - 4593 LG' "
    "and '4613 OVERALL'; the 1 mm difference is preserved, not averaged or chosen.")

#: `ALL WELDS 6 mm FWAR UNO`, read through the existing requirement vocabulary: a fillet weld,
#: 6 mm, all round, default scope. It is validated here so a malformed requirement cannot be
#: imported. It LOCATES nothing.
WELD_REQUIREMENT = WeldRequirement(
    weld_type=WELD_TYPE_FILLET,
    size_mm=6.0,
    all_round=True,
    default_scope=True,
    source_drawing=SOURCE_DRAWING_ID,
    source_page=SOURCE_PAGE_NUMBER,
    source_notes_block=GENERAL_NOTES_SOURCE,
)
validate_weld_requirement(
    weld_type=WELD_REQUIREMENT.weld_type,
    size_mm=WELD_REQUIREMENT.size_mm,
    all_round=WELD_REQUIREMENT.all_round,
    default_scope=WELD_REQUIREMENT.default_scope,
    source_drawing=WELD_REQUIREMENT.source_drawing,
    source_page=WELD_REQUIREMENT.source_page,
    source_notes_block=WELD_REQUIREMENT.source_notes_block,
)

UNRESOLVED_ITEMS = (
    UnresolvedItem(
        item_id="selby-017.plate-hole-diameter-22-vs-18",
        summary=(
            "The page 17 plate detail states '4 X 22' while the same sheet's notes block states "
            "'ALL HOLES Ø18 mm UNO'. Both are statements about this plate's holes. No diameter "
            "is chosen and no hole is drawn until a human decides."
        ),
        source_citation=f"{SOURCE_CITATION}, plate detail and notes block",
    ),
    UnresolvedItem(
        item_id="selby-017.mating-member-not-on-sheet",
        summary=(
            "The four plate holes bolt to a member that sheet 017 neither draws nor names; the "
            "captured connection names only 017 and PL008. The bolted half of the connection has "
            "no source identity on this page."
        ),
        source_citation=f"{SOURCE_CITATION}, VIEW A-A",
    ),
    UnresolvedItem(
        item_id="selby-017.position-location-attachment-undecided",
        summary=(
            "The plate is drawn at one END of 017, but the sheet defines no start/end datum and "
            "no project coordinate frame. START/END position, project-space location and the "
            "attachment surface are therefore human decisions, not page-17 facts."
        ),
        source_citation=f"{SOURCE_CITATION}, elevation and VIEW A-A",
    ),
    UnresolvedItem(
        item_id="selby-017.weld-not-located",
        summary=(
            "'ALL WELDS 6 mm FWAR UNO' states a fillet-weld REQUIREMENT (6 mm, all round, "
            "default scope). The sheet marks no weld symbol, joint, face or length, so no weld "
            "is located or modelled."
        ),
        source_citation=f"{SOURCE_CITATION}, notes block",
    ),
    UnresolvedItem(
        item_id="selby-017.issue-for-approval",
        summary=(
            "The title block states FOR APPROVAL 10/10/18. It is not an approved fabrication "
            "instruction, and no approval is inferred."
        ),
        source_citation=f"{SOURCE_CITATION}, title block",
    ),
)


@dataclasses.dataclass(frozen=True)
class PlateSourceEvidence:
    """Page 17's PL008 evidence, as one frozen value — every field a source statement.

    `hole_diameter_detail_mm` and `hole_diameter_general_note_mm` are kept apart on purpose:
    they are two statements, not one value with a default. `chains` are the detail's own
    ordered chains. Nothing here chooses a diameter, a datum or a position.
    """

    mark: str = PLATE_MARK
    section: str = PLATE_SECTION
    grade: str = PLATE_GRADE
    length_mm: float = PLATE_LENGTH_MM
    width_mm: float = PLATE_WIDTH_MM
    thickness_mm: float = PLATE_THICKNESS_MM
    quantity: int = PLATE_QUANTITY
    area_m2: float = PLATE_AREA_M2
    weight_kg: float = PLATE_WEIGHT_KG
    hole_quantity: int = HOLE_QUANTITY
    hole_diameter_detail_mm: float = HOLE_DIAMETER_DETAIL_MM
    hole_diameter_general_note_mm: float = HOLE_DIAMETER_GENERAL_NOTE_MM
    chain_along_length_mm: tuple[float, ...] = CHAIN_ALONG_LENGTH_MM
    chain_along_width_mm: tuple[float, ...] = CHAIN_ALONG_WIDTH_MM
    detail_citation: str = DETAIL_CITATION

    @property
    def hole_diameter_is_unresolved(self) -> bool:
        """True exactly while the detail and the general note state different diameters."""
        return self.hole_diameter_detail_mm != self.hole_diameter_general_note_mm


def plate_source_evidence() -> PlateSourceEvidence:
    """The page 17 PL008 evidence. A new value each call; it holds no mutable state."""
    return PlateSourceEvidence()


def plate_hole_detail() -> PlateHoleDetail:
    """The plate detail as the SOURCE states it — including its own `4 X 22` diameter.

    `datum_origin` is None because the sheet states no datum end. `competing_dimensions_mm` is
    empty because the source prints no second value for an OFFSET; the competing DIAMETER is a
    different fact and is recorded separately (`HOLE_DIAMETER_COMPETING_MM`).
    """
    evidence = plate_source_evidence()
    return PlateHoleDetail(
        quantity=evidence.hole_quantity,
        diameter_mm=evidence.hole_diameter_detail_mm,
        chain_along_length_mm=evidence.chain_along_length_mm,
        chain_along_width_mm=evidence.chain_along_width_mm,
        source_drawing=SOURCE_DRAWING_ID,
        source_page=SOURCE_PAGE_NUMBER,
        source_note=evidence.detail_citation,
        datum_origin=None,
        competing_dimensions_mm=(),
    )


def resolve_page_17_plate_holes() -> HolePlacement:
    """The four centres the plate detail places, with NO datum guess.

    The chains are symmetric on both axes, so the mirrored placement is the same set of
    centres; the resolver reports `datum_independent=True`. This settles the hole POSITIONS
    only. It says nothing about the diameter, which remains contested.
    """
    return resolve_hole_placement(
        plate_hole_detail(),
        plate_along_length_mm=PLATE_LENGTH_MM,
        plate_along_width_mm=PLATE_WIDTH_MM,
    )


def plate_material_row() -> SourceMaterialListRow:
    """The PL008 source material-list row, for the component sheet's SOURCE MASS / SOURCE AREA."""
    row = next(
        (candidate for candidate in SOURCE_MATERIAL_LIST.rows if candidate.mark == PLATE_MARK),
        None,
    )
    if row is None:
        raise ValueError(f"the source material list has no {PLATE_MARK} row.")
    return row


def source_refs() -> tuple[dict, ...]:
    """The ONE source address this evidence was read from, including the verified hash."""
    return ({
        "drawing_id": SOURCE_DRAWING_ID,
        "drawing_number": SOURCE_DRAWING_NUMBER,
        "revision": SOURCE_REVISION,
        "page": SOURCE_PAGE_NUMBER,
        "document_sha256": SOURCE_DOCUMENT_SHA256,
    },)


def sha256_of(path: Path | str) -> str:
    """The file's SHA-256, read in chunks. Reads only."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _candidates():
    configured = os.environ.get("STEELSPEC_SELBY_SOURCE_PDF")
    if configured:
        yield Path(configured)
    yield from SOURCE_PDF_CANDIDATES


def find_source_document() -> Path | None:
    """The first candidate whose BYTES are this sheet's source, or None.

    A file at the expected path with different bytes is not the source: the hash is checked,
    never the filename. None means the source is absent, not that the reference is wrong.
    """
    seen: set[Path] = set()
    for candidate in _candidates():
        candidate = Path(candidate)
        if candidate in seen or not candidate.is_file():
            continue
        seen.add(candidate)
        if sha256_of(candidate) == SOURCE_DOCUMENT_SHA256:
            return candidate
    return None


#: Every text marker `verify_source_document` requires on page 17. Each is a value or statement
#: this module's constants claim the sheet carries; the list is the page's own text, not a
#: re-reading of the capture.
_PAGE_17_MARKERS = (
    "SHOP MATERIAL LIST FOR 1 ASSEMBLY",
    "017 310UB40 300 4592 1 5.78 185.5",
    "PL008 180X20FL 300 340 1 0.14 9.6",
    "4 X 22",
    "85 170 85",
    "45 90 45",
    "ALL HOLES Ø18 mm UNO",
    "ALL WELDS 6 mm FWAR UNO",
    "STEEL GRADE 300 UNO",
    "TOTAL WEIGHT 195.1 kg.",
    "1 REQUIRED AS DRAWN MARKED 017",
    "C1136",
    "FOR APPROVAL",
    "10/10/18",
)


def verify_source_document(path: Path | str) -> str:
    """Verify the source's hash, page count and page-17 text markers.

    Raises ValueError with the exact mismatch; returns the verified SHA-256. This is a
    SOURCE-IDENTITY check, not an engineering reading: it proves the bytes are the reviewed
    document and that page 17 carries the statements this module records.
    """
    from pypdf import PdfReader

    candidate = Path(path)
    if not candidate.is_file():
        raise ValueError(f"the source document is absent: {candidate}")
    actual = sha256_of(candidate)
    if actual != SOURCE_DOCUMENT_SHA256:
        raise ValueError(
            f"the source document hashes {actual}, but this reference was read from "
            f"{SOURCE_DOCUMENT_SHA256}.")
    reader = PdfReader(str(candidate))
    if len(reader.pages) != SOURCE_PAGE_COUNT:
        raise ValueError(
            f"the source document has {len(reader.pages)} page(s), not the pinned "
            f"{SOURCE_PAGE_COUNT}.")
    text = " ".join((reader.pages[SOURCE_PAGE_NUMBER - 1].extract_text() or "").split())
    missing = [marker for marker in _PAGE_17_MARKERS if marker not in text]
    if missing:
        raise ValueError(
            f"page {SOURCE_PAGE_NUMBER} does not carry the expected source marker(s) "
            f"{missing}.")
    return actual
