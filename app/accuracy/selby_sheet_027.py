"""M67C — SELBY C1136 SHEET 027X (PAGE 27): the source's own statements about PL008.

WHAT THIS IS
============
The REFERENCE side of page 27, recorded as plain source evidence: the four shop-material-list
rows, the notes block, the PL008 plate detail (`180X20FL X 340`, `4 X 22`, `85 | 170 | 85`,
`45 | 90 | 45`), the beam's own elevation values, and the source issue identity pinned to the
drawing's bytes. Nothing here reads a fixture, matches a section, builds geometry or draws
anything; it states what the drawing says.

WHY PAGE 27
===========
Page 27 is the candidate with the clearest internally consistent PL008 evidence:

  * the material list says `027X 310UB40 300 2045 ...` and the elevation says
    `310UB40 - 2045 LG` — the same length, with no 1 mm discrepancy;
  * `PL008 180X20FL 300 340 2 0.29 19.2` — TWO plates, whose area and mass are exactly
    twice one plate's 0.14 m2 / 9.6 kg;
  * `2085 OVERALL` = 2045 + 2 x 20 — the two 20 mm PL008 plates account exactly for the
    overall length;
  * BOTH connection views (A-A and B-B) name the same two members, `027X` and `PL008`, and
    both plate details print the same `4 X 22` / `85 | 170 | 85` / `45 | 90 | 45`;
  * the notes block contains **no** general hole note. There is no `ALL HOLES Ø18 mm UNO`
    on this page, so the plate detail's `4 X 22` is the only hole call-out and is not
    contradicted. (Page 17's Ø22/Ø18 conflict is NOT carried here.)

ONE SOURCE ROUNDING DIFFERENCE, RECORDED: the printed row areas sum to 3.07 m2 against the
sheet's printed 3.06 m2 total (weights 108.8 kg against 108.9 kg). The component output binds
to the PL008 ROW (0.29 m2 / 19.2 kg), not to the sheet total, and the difference is preserved.

WHAT THE SOURCE FIXES
=====================
  * PL008 is `180X20FL 300 340 2 0.29 19.2` — 180 mm wide, 20 mm thick, 340 mm long,
    grade 300, two required.
  * The plate detail prints FOUR holes as `4 X 22`, located by the symmetric chains
    `85 | 170 | 85` along the 340 mm length and `45 | 90 | 45` across the 180 mm width.
  * The notes block states `ALL WELDS 6 mm FWAR UNO` — a fillet-weld REQUIREMENT (6 mm, all
    round, default scope), not a located weld.
  * The beam is `310UB40 - 2045 LG (304.0 X 165.0)`; the material list's length cell is 2045,
    and `2085 OVERALL` is the two 20 mm end plates plus the 2045 mm member.

WHAT IT DOES NOT ESTABLISH
==========================
  * THE MATING MEMBER. The two PL008 plates bolt to members that page 27 neither draws nor
    names; the captured connection names only `027X` and `PL008`.
  * POSITION, PROJECT-SPACE LOCATION AND ATTACHMENT SURFACE. The plates are at the two ends
    of 027X, but the sheet defines no start/end datum and no project frame.
  * A LOCATED WELD. The notes state a default requirement; no weld symbol, joint, face or
    length is marked.
  * APPROVAL. The title block says FOR APPROVAL 10/10/18; this module never promotes it.

SOURCE IDENTITY
===============
`FABs.pdf`, 32 pages, SHA-256
`ecc3481e6ee61a4809cef8266b362e76a42e15d252b9dfb601191154c55b145b` (the same reviewed
document pinned by the page-5 and page-17 source work); sheet 027X, revision A, page 27
(1-based); title block `A3 C1136 027X`, issue `FOR APPROVAL 10/10/18`, project `Selby
Square`, client `Urban Fabrication`, contract `C1136`.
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
from app.drawing_generator.material_list import SourceMaterialListRow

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
    "SOURCE_STATED_TOTAL_AREA_M2",
    "SOURCE_STATED_TOTAL_WEIGHT_KG",
    "SOURCE_ROW_SUM_AREA_M2",
    "SOURCE_ROW_SUM_WEIGHT_KG",
    "SOURCE_TOTAL_ROUNDING_NOTE",
    "PLATE_MATERIAL_ROW",
    "SOURCE_MEMBERS",
    "GENERAL_NOTES",
    "GENERAL_NOTES_SOURCE",
    "GENERAL_HOLE_NOTE_ABSENT",
    "CONNECTION_DETAIL_REFERENCES",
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
    "HOLE_DIAMETER_MM",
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
    "PLATE_CONTRIBUTION_MM",
    "WELD_REQUIREMENT",
    "UNRESOLVED_ITEMS",
    "PlateSourceEvidence",
    "plate_source_evidence",
    "plate_hole_detail",
    "resolve_page_27_plate_holes",
    "plate_material_row",
    "source_refs",
    "sha256_of",
    "find_source_document",
    "verify_source_document",
]

SOURCE_DRAWING_ID = "SELBY-C1136"
SOURCE_DRAWING_NUMBER = "027X"
SOURCE_REVISION = "A"
SOURCE_PAGE_NUMBER = 27
SOURCE_PAGE_COUNT = 32
#: The sheet's own title-block issue date (10/10/18); used as the generated sheet's date so a
#: rebuild is deterministic and the artifact states the source's date, not "today".
SOURCE_ISSUE_DATE = datetime.date(2018, 10, 10)
#: The source's OWN title-block status. FOR APPROVAL is not an approved fabrication instruction.
SOURCE_ISSUE_STATUS = "FOR_APPROVAL"
SOURCE_DOCUMENT_SHA256 = (
    "ecc3481e6ee61a4809cef8266b362e76a42e15d252b9dfb601191154c55b145b")

SOURCE_CITATION = "SELBY-C1136 drawing 027X rev A page 27"
SOURCE_MATERIAL_LIST_CITATION = (
    "SELBY-C1136 sheet 027X rev A, page 27, SHOP MATERIAL LIST FOR 1 ASSEMBLY "
    "(source totals 3.06 m2 / 108.9 kg)")

SOURCE_PROJECT_NAME = "Selby Square"
SOURCE_CONTRACT = "C1136"
SOURCE_UNITS = "mm"

SOURCE_PDF_CANDIDATES = (
    Path.home() / "Downloads" / "Blair docs" / "Selby FABs copy.pdf",
    Path.home() / "Downloads" / "SteelSpec" / "FABs.pdf",
    Path.home() / "Downloads" / "FABs.pdf",
)

#: The four rows exactly as the sheet prints them: (mark, size, grade, length, qty, area, weight,
#: quoted source row).
SOURCE_ROWS = (
    ("027X", "310UB40", "300", 2045, 1, 2.58, 82.6,
     "027X 310UB40 300 2045 1 2.58 82.6"),
    ("PL008", "180X20FL", "300", 340, 2, 0.29, 19.2,
     "PL008 180X20FL 300 340 2 0.29 19.2"),
    ("PL010", "210X10PL", "300", 282, 1, 0.10, 3.5,
     "PL010 210X10PL 300 282 1 0.10 3.5"),
    ("PL012", "210X10PL", "300", 282, 1, 0.10, 3.5,
     "PL012 210X10PL 300 282 1 0.10 3.5"),
)


def _row(mark, section, grade, length_mm, quantity, area_m2, source_weight_kg, quoted) -> \
        SourceMaterialListRow:
    """One source row, verbatim. `catalogue` is deliberately NOT populated: a catalogue
    comparison is not a source statement, and this module records only the drawing."""
    return SourceMaterialListRow(
        mark=mark, section=section, grade=grade, length_mm=length_mm, quantity=quantity,
        area_m2=area_m2, source_weight_kg=source_weight_kg,
        source_citation=(
            f"SELBY-C1136 sheet 027X rev A, page 27, SHOP MATERIAL LIST FOR 1 ASSEMBLY: "
            f"{quoted!r}"),
        source_document_sha256=SOURCE_DOCUMENT_SHA256,
    )


#: The sheet's printed totals, and the rounded ROW sums they are compared with. Page 27's rows
#: print 2.58 + 0.29 + 0.10 + 0.10 = 3.07 m2 while the sheet's total cell prints 3.06 m2; the
#: weights print 82.6 + 19.2 + 3.5 + 3.5 = 108.8 kg against a printed 108.9 kg. Both are
#: ROUNDING differences in the source and are preserved, never reconciled or averaged. The
#: shared material-list validator refuses the 0.01 m2 area difference at its tolerance, so this
#: module records the sheet list as ROWS + PRINTED TOTALS + this note rather than constructing
#: a `SourceMaterialList` whose totals would have to be altered to pass.
SOURCE_STATED_TOTAL_AREA_M2 = 3.06
SOURCE_STATED_TOTAL_WEIGHT_KG = 108.9
SOURCE_ROW_SUM_AREA_M2 = 3.07
SOURCE_ROW_SUM_WEIGHT_KG = 108.8
SOURCE_TOTAL_ROUNDING_NOTE = (
    "ROUNDING NOTE: round-sum area 3.07 m2 vs source total 3.06 m2 (+0.01 m2); round-sum "
    "weight 108.8 kg vs source total 108.9 kg (-0.1 kg). The source totals are preserved "
    "verbatim; no row was changed.")

#: The PL008 row alone, exactly as the sheet prints it. The component output binds to THIS row,
#: so the sheet-level rounding difference above never becomes a plate value.
PLATE_MATERIAL_ROW: SourceMaterialListRow = _row(*SOURCE_ROWS[1])

#: The sheet's notes block, verbatim. They are source EVIDENCE. Page 27 states NO general hole
#: diameter; the only hole call-out is the PL008 detail's `4 X 22`.
GENERAL_NOTES = (
    "ALL WELDS 6 mm FWAR UNO",
    "TOTAL WEIGHT 108.9 kg.",
    "STEEL GRADE 300 UNO",
)
GENERAL_NOTES_SOURCE = "SELBY-C1136 sheet 027X rev A, page 27, notes block"

#: The negative source fact this output relies on: page 27's notes block has no `ALL HOLES`
#: line, so the plate detail's `4 X 22` is not contradicted by a general note.
GENERAL_HOLE_NOTE_ABSENT = (
    "page 27's notes block states no general hole diameter; the plate detail's '4 X 22' is the "
    "only hole call-out on the sheet.")

SOURCE_MEMBERS = {
    mark: {
        "mark": mark, "section": section, "grade": grade, "length_mm": length,
        "quantity": quantity, "area_m2": area, "source_weight_kg": weight,
    }
    for mark, section, grade, length, quantity, area, weight, _quoted in SOURCE_ROWS
}

#: The captured connection this evidence is for: BOTH views name the same two members.
CONNECTION_DETAIL_REFERENCES = ("VIEW A-A", "VIEW B-B")
CONNECTION_MEMBERS = ("027X", "PL008")
CONNECTION_TYPE_TEXT = "bolted and welded"

#: PL008 as the material list and plate detail state it. `PLATE_LENGTH_MM` is the 340 cell;
#: `PLATE_WIDTH_MM` is the 180 in the designation. TWO plates are required.
PLATE_MARK = "PL008"
PLATE_SECTION = "180X20FL"
PLATE_GRADE = "300"
PLATE_WIDTH_MM = 180.0
PLATE_LENGTH_MM = 340.0
PLATE_THICKNESS_MM = 20.0
PLATE_QUANTITY = 2
PLATE_AREA_M2 = 0.29
PLATE_WEIGHT_KG = 19.2

HOLE_QUANTITY = 4
#: The plate detail's own call-out, `4 X 22`. There is no competing general note on this page.
HOLE_DIAMETER_MM = 22.0

#: The source's dimension chains, in the order the detail prints them. Each closes exactly on
#: the plate's own dimension: 85 + 170 + 85 = 340 and 45 + 90 + 45 = 180.
CHAIN_ALONG_LENGTH_MM = (85.0, 170.0, 85.0)
CHAIN_ALONG_WIDTH_MM = (45.0, 90.0, 45.0)

DETAIL_CITATION = (
    "SELBY-C1136 sheet 027X rev A, page 27, plate detail: '4 X 22', "
    "'180X20FL X 340', '2 X PL008', chain 85|170|85 along 340 mm and 45|90|45 across 180 mm.")

#: The beam's own elevation values. Page 27's list length and elevation length agree (2045);
#: `2085 OVERALL` is the member plus the two 20 mm PL008 plates.
BEAM_SECTION = "310UB40"
BEAM_GRADE = "300"
BEAM_LIST_LENGTH_MM = 2045
BEAM_LONG_GOING_MM = 2045
BEAM_DEPTH_MM = 304.0
BEAM_WIDTH_MM = 165.0
SOURCE_OVERALL_MM = 2085
#: 2 plates x 20 mm; 2045 + 40 = 2085. This is a source arithmetic check, not a new dimension.
PLATE_CONTRIBUTION_MM = PLATE_QUANTITY * PLATE_THICKNESS_MM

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
        item_id="selby-027.mating-members-not-on-sheet",
        summary=(
            "The two PL008 plates bolt to members that sheet 027X neither draws nor names; the "
            "captured connections name only 027X and PL008. No mating member or attachment face "
            "is established."
        ),
        source_citation=f"{SOURCE_CITATION}, VIEW A-A and VIEW B-B",
    ),
    UnresolvedItem(
        item_id="selby-027.position-location-undecided",
        summary=(
            "The plates are at the two ends of 027X, but the sheet defines no start/end datum "
            "and no project coordinate frame. START/END position and project-space location "
            "are human decisions, not page-27 facts."
        ),
        source_citation=f"{SOURCE_CITATION}, elevation and views A-A/B-B",
    ),
    UnresolvedItem(
        item_id="selby-027.weld-not-located",
        summary=(
            "'ALL WELDS 6 mm FWAR UNO' states a fillet-weld REQUIREMENT (6 mm, all round, "
            "default scope). The sheet marks no weld symbol, joint, face or length, so no weld "
            "is located or modelled."
        ),
        source_citation=f"{SOURCE_CITATION}, notes block",
    ),
    UnresolvedItem(
        item_id="selby-027.issue-for-approval",
        summary=(
            "The title block states FOR APPROVAL 10/10/18. It is not an approved fabrication "
            "instruction, and no approval is inferred."
        ),
        source_citation=f"{SOURCE_CITATION}, title block",
    ),
    UnresolvedItem(
        item_id="selby-027.bolted-and-welded-assembly-unverified",
        summary=(
            "Both captured connections are 'bolted and welded', but no reviewed assembly, "
            "attachments, position, location or located weld exists. The component output is "
            "not a verified connection."
        ),
        source_citation=f"{SOURCE_CITATION}, VIEW A-A and VIEW B-B",
    ),
)


@dataclasses.dataclass(frozen=True)
class PlateSourceEvidence:
    """Page 27's PL008 evidence, as one frozen value — every field a source statement.

    Unlike page 17, there is no competing diameter: `hole_diameter_mm` is the plate detail's
    only call-out. The two plates' quantity is the material list's own QTY cell.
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
    hole_diameter_mm: float = HOLE_DIAMETER_MM
    chain_along_length_mm: tuple[float, ...] = CHAIN_ALONG_LENGTH_MM
    chain_along_width_mm: tuple[float, ...] = CHAIN_ALONG_WIDTH_MM
    detail_citation: str = DETAIL_CITATION

    @property
    def hole_diameter_is_established(self) -> bool:
        """True because page 27 states no competing general hole diameter."""
        return self.hole_diameter_mm == HOLE_DIAMETER_MM


def plate_source_evidence() -> PlateSourceEvidence:
    """The page 27 PL008 evidence. A new value each call; it holds no mutable state."""
    return PlateSourceEvidence()


def plate_hole_detail() -> PlateHoleDetail:
    """The plate detail as the SOURCE states it — `4 X 22`, no competing values.

    `datum_origin` is None because the sheet states no datum end; the chains are symmetric, so
    the resolver proves the datum cannot matter. `competing_dimensions_mm` is empty because the
    source prints no second value for any offset or diameter.
    """
    evidence = plate_source_evidence()
    return PlateHoleDetail(
        quantity=evidence.hole_quantity,
        diameter_mm=evidence.hole_diameter_mm,
        chain_along_length_mm=evidence.chain_along_length_mm,
        chain_along_width_mm=evidence.chain_along_width_mm,
        source_drawing=SOURCE_DRAWING_ID,
        source_page=SOURCE_PAGE_NUMBER,
        source_note=evidence.detail_citation,
        datum_origin=None,
        competing_dimensions_mm=(),
    )


def resolve_page_27_plate_holes() -> HolePlacement:
    """The four centres the plate detail places, with NO datum guess.

    Returned in the detail's own frame (along the 340 mm length, across the 180 mm width):
    (85, 45), (85, 135), (255, 45), (255, 135). The symmetric chains make the datum
    immaterial; `datum_independent` says so.
    """
    return resolve_hole_placement(
        plate_hole_detail(),
        plate_along_length_mm=PLATE_LENGTH_MM,
        plate_along_width_mm=PLATE_WIDTH_MM,
    )


def plate_material_row() -> SourceMaterialListRow:
    """The PL008 source material-list row, for the component sheet's SOURCE MASS / SOURCE AREA."""
    if PLATE_MATERIAL_ROW.mark != PLATE_MARK:
        raise ValueError(
            f"the source material row is for {PLATE_MATERIAL_ROW.mark!r}, not {PLATE_MARK!r}.")
    return PLATE_MATERIAL_ROW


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


#: Every text marker `verify_source_document` requires on page 27. Each is a value or statement
#: this module's constants claim the sheet carries; the list is the page's own text, not a
#: re-reading of the capture.
_PAGE_27_MARKERS = (
    "SHOP MATERIAL LIST FOR 1 ASSEMBLY",
    "027X 310UB40 300 2045 1 2.58 82.6",
    "PL008 180X20FL 300 340 2 0.29 19.2",
    "PL010 210X10PL 300 282 1 0.10 3.5",
    "PL012 210X10PL 300 282 1 0.10 3.5",
    "4 X 22",
    "85 170 85",
    "45 90 45",
    "2 X PL008",
    "2085 OVERALL",
    "310UB40 - 2045 LG",
    "1 REQUIRED AS DRAWN MARKED 027X",
    "ALL WELDS 6 mm FWAR UNO",
    "STEEL GRADE 300 UNO",
    "TOTAL WEIGHT 108.9 kg.",
    "C1136",
    "FOR APPROVAL",
    "10/10/18",
)

#: Statements that must NOT appear on page 27. The general hole note is the one this output
#: relies on being absent; if it ever appears, the evidence changes and the output is refused.
_PAGE_27_ABSENT_MARKERS = (
    "ALL HOLES",
)


def verify_source_document(path: Path | str) -> str:
    """Verify the source's hash, page count and page-27 text markers.

    Raises ValueError with the exact mismatch; returns the verified SHA-256. This is a
    SOURCE-IDENTITY check, not an engineering reading: it proves the bytes are the reviewed
    document and that page 27 carries the statements this module records — including the
    ABSENCE of a general hole note.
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
    missing = [marker for marker in _PAGE_27_MARKERS if marker not in text]
    if missing:
        raise ValueError(
            f"page {SOURCE_PAGE_NUMBER} does not carry the expected source marker(s) "
            f"{missing}.")
    present = [marker for marker in _PAGE_27_ABSENT_MARKERS if marker in text]
    if present:
        raise ValueError(
            f"page {SOURCE_PAGE_NUMBER} now carries the statement(s) {present}; the page-27 "
            "evidence assumes no general hole note, so the output is refused rather than "
            "silently reinterpreted.")
    return actual
