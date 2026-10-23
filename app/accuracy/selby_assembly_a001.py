"""M67D — SELBY C1136 ASSEMBLY A001: what the assembly drawing itself says about 027X and PL008.

WHAT THIS IS
============
The source-evidence record for C1136 assembly A001, transcribed from the pinned `ASMs.pdf`
page 1: its eleven material-list rows, its notes block and its issue identity. It answers ONE
question the page-27 fabrication sheet cannot:

    does the assembly drawing explicitly place member 027X and its PL008 plates in A001?

YES, and the answer is a material-list statement, not an inference: A001's own
`SHOP MATERIAL LIST FOR 1 ASSEMBLY` prints `027X 310UB40 300 2045 1 2.58 82.6` and
`PL008 180X20FL 300 340 4 0.57 38.4`.

HOW THE EXISTING PATH READS IT
==============================
`a001_source_page()` transcribes the sheet into the capture shape the existing, explicit-only
`assembly_membership`/`assembly_schedule` path already consumes. Each row carries
`assembly_reference="A001"`, which is the SHEET'S OWN IDENTITY (title block `A001` plus
`SHOP MATERIAL LIST FOR 1 ASSEMBLY`) — not a per-row field the sheet prints. That transcription
is the only new representation here; `a001_schedule()` is the existing `assembly_schedule()`
unchanged, and its `COMPLETE` verdict is the schedule's own, never a fabrication-readiness claim.

WHAT IS EXPLICIT, WHAT IS CORROBORATED, WHAT IS NOT
===================================================
  * EXPLICIT: A001 contains 027X (qty 1) and PL008 (qty 4).
  * CORROBORATED: page 27 requires 2 PL008 and page 28's 028X requires 2; 2 + 2 = A001's 4.
    The A001 list does NOT say which two are 027X's.
  * PLAUSIBLE, NOT ESTABLISHED: that A001's four PL008 are exactly the end plates of 027X and
    028X, and that the page-27 A-A/B-B occurrences are the top/bottom ends of 027X in A001.
  * NOT ESTABLISHED: which member or face each PL008 plate bolts to; the plate-to-member
    assignment; the mating-hole evidence; the occurrence-to-end mapping; a coordinate frame;
    the weld's location and extent. A001's elevation shows end plates with visible bolt heads
    but prints no plate tag, member tag or mating face at those ends.

The A001 notes also state `ALL HOLES Ø22 mm UNO`, which agrees with page 27's `4 X 22`. That is
assembly-level corroboration of the diameter; it does not create page 17's Ø18 conflict here.

SOURCE IDENTITY
===============
`ASMs.pdf`, 6 pages, SHA-256
`9db426ee90fd4910387f948049db5b6007d237a6bc5589e07ff08656411a3152`, sheet A001, revision A,
page 1 (1-based), issue `FOR APPROVAL 10/10/18`, contract C1136.
"""
from __future__ import annotations

import dataclasses
import datetime
import hashlib
import os
from pathlib import Path
from typing import Any

from app.accuracy.selby_sheet_027 import (
    CONNECTION_DETAIL_REFERENCES,
    CONNECTION_MEMBERS,
    PLATE_MARK,
    PLATE_QUANTITY as PAGE_27_PL008_QUANTITY,
)
from app.cad_engine.assembly_schedule import AssemblySchedule, assembly_schedule

__all__ = [
    "ASSEMBLY_REFERENCE",
    "SOURCE_DRAWING_NUMBER",
    "SOURCE_REVISION",
    "SOURCE_PAGE_NUMBER",
    "SOURCE_PAGE_COUNT",
    "SOURCE_ISSUE_DATE",
    "SOURCE_ISSUE_STATUS",
    "SOURCE_DOCUMENT_SHA256",
    "SOURCE_CITATION",
    "SOURCE_PDF_CANDIDATES",
    "A001_ROWS",
    "A001_MEMBER_MARKS",
    "A001_NOTES",
    "A001_STATED_TOTAL_AREA_M2",
    "A001_STATED_TOTAL_WEIGHT_KG",
    "A001_ROW_SUM_AREA_M2",
    "A001_ROW_SUM_WEIGHT_KG",
    "A001_TOTAL_ROUNDING_NOTE",
    "A001_PL008_QUANTITY",
    "PAGE_28_PL008_QUANTITY",
    "PAGE_28_CITATION",
    "PLATE_TO_MEMBER_ASSIGNMENT_UNRESOLVED",
    "MATING_MEMBER_FACE_UNRESOLVED",
    "MATING_HOLE_EVIDENCE_UNRESOLVED",
    "OCCURRENCE_MAPPING_UNRESOLVED",
    "COORDINATE_FRAME_UNRESOLVED",
    "WELD_EXTENT_UNRESOLVED",
    "PLATE_TO_MEMBER_ASSIGNMENT_NOTE",
    "MATING_MEMBER_FACE_NOTE",
    "Page27AssemblyRelationship",
    "a001_source_page",
    "a001_schedule",
    "page_27_assembly_relationship",
    "sha256_of",
    "find_source_document",
    "verify_source_document",
]

ASSEMBLY_REFERENCE = "A001"
SOURCE_DRAWING_NUMBER = "A001"
SOURCE_REVISION = "A"
SOURCE_PAGE_NUMBER = 1
SOURCE_PAGE_COUNT = 6
SOURCE_ISSUE_DATE = datetime.date(2018, 10, 10)
SOURCE_ISSUE_STATUS = "FOR_APPROVAL"
SOURCE_DOCUMENT_SHA256 = (
    "9db426ee90fd4910387f948049db5b6007d237a6bc5589e07ff08656411a3152")
SOURCE_CITATION = "SELBY-C1136 assembly A001 rev A page 1"

SOURCE_PDF_CANDIDATES = (
    Path.home() / "Downloads" / "Blair docs" / "ASMs.pdf",
    Path.home() / "Downloads" / "SteelSpec" / "ASMs.pdf",
)

#: The eleven rows exactly as A001's `SHOP MATERIAL LIST FOR 1 ASSEMBLY` prints them:
#: (mark, section, grade, length_mm, quantity, area_m2, source_weight_kg, quoted row).
A001_ROWS = (
    ("016X", "310UB40", "300", 5345, 2, 13.22, 431.9,
     "016X 310UB40 300 5345 2 13.22 431.9"),
    ("024X", "200UB25", "300", 2249, 2, 4.14, 114.3,
     "024X 200UB25 300 2249 2 4.14 114.3"),
    ("027X", "310UB40", "300", 2045, 1, 2.58, 82.6,
     "027X 310UB40 300 2045 1 2.58 82.6"),
    ("028X", "310UB40", "300", 2045, 1, 2.58, 82.6,
     "028X 310UB40 300 2045 1 2.58 82.6"),
    ("029X", "310UB40", "300", 841, 1, 1.01, 34.0,
     "029X 310UB40 300 841 1 1.01 34.0"),
    ("PL008", "180X20FL", "300", 340, 4, 0.57, 38.4,
     "PL008 180X20FL 300 340 4 0.57 38.4"),
    ("PL009", "210X10PL", "300", 282, 1, 0.10, 3.5,
     "PL009 210X10PL 300 282 1 0.10 3.5"),
    ("PL010", "210X10PL", "300", 282, 1, 0.10, 3.5,
     "PL010 210X10PL 300 282 1 0.10 3.5"),
    ("PL011", "210X10PL", "300", 282, 1, 0.10, 3.5,
     "PL011 210X10PL 300 282 1 0.10 3.5"),
    ("PL012", "210X10PL", "300", 282, 1, 0.10, 3.5,
     "PL012 210X10PL 300 282 1 0.10 3.5"),
    ("PL022", "140X10PL", "300", 295, 1, 0.09, 3.2,
     "PL022 140X10PL 300 295 1 0.09 3.2"),
)

A001_MEMBER_MARKS = tuple(row[0] for row in A001_ROWS)

A001_NOTES = (
    "ALL HOLES Ø22 mm UNO",
    "ALL WELDS 6 mm FWAR UNO",
    "TOTAL WEIGHT 801.2 kg.",
    "STEEL GRADE 300 UNO",
)

#: A001's printed totals and the rounded row sums. The areas sum exactly; the weights print
#: 801.0 kg against the sheet's 801.2 kg. The 0.2 kg difference is a SOURCE rounding difference,
#: preserved rather than reconciled.
A001_STATED_TOTAL_AREA_M2 = 24.59
A001_STATED_TOTAL_WEIGHT_KG = 801.2
A001_ROW_SUM_AREA_M2 = 24.59
A001_ROW_SUM_WEIGHT_KG = 801.0
A001_TOTAL_ROUNDING_NOTE = (
    "ROUNDING NOTE: round-sum weight 801.0 kg vs source total 801.2 kg (-0.2 kg). The source "
    "total is preserved verbatim; no row was changed.")

A001_PL008_QUANTITY = next(row[4] for row in A001_ROWS if row[0] == PLATE_MARK)

#: The OTHER fabrication page that states two PL008 for the same assembly. Corroboration only:
#: A001 does not say which pair belongs to 027X.
PAGE_28_PL008_QUANTITY = 2
PAGE_28_CITATION = (
    "SELBY-C1136 sheet 028X rev A, page 28, SHOP MATERIAL LIST FOR 1 ASSEMBLY: "
    "'PL008 180X20FL 300 340 2 0.29 19.2'")

#: The states this module deliberately leaves unresolved. They are strings, not booleans, so a
#: caller cannot read "False" as "no connection exists" or "True" as "established".
PLATE_TO_MEMBER_ASSIGNMENT_UNRESOLVED = "UNRESOLVED"
MATING_MEMBER_FACE_UNRESOLVED = "UNRESOLVED"
MATING_HOLE_EVIDENCE_UNRESOLVED = "UNRESOLVED"
OCCURRENCE_MAPPING_UNRESOLVED = "UNRESOLVED"
COORDINATE_FRAME_UNRESOLVED = "UNRESOLVED"
WELD_EXTENT_UNRESOLVED = "UNRESOLVED"

PLATE_TO_MEMBER_ASSIGNMENT_NOTE = (
    "A001 states PL008 quantity 4 but prints no plate tag, member tag or leader that assigns a "
    "particular PL008 to 027X or 028X. The 2 + 2 quantity match is corroboration, not an "
    "assignment.")
MATING_MEMBER_FACE_NOTE = (
    "A001's elevation shows an end plate with two visible bolt heads at each end of the "
    "027X/028X posts, but the member and face above and below the assembly are not drawn, "
    "named or tagged in A001. No mating member or face is established.")


def _row(mark, section, grade, length_mm, quantity, area_m2, source_weight_kg, quoted) -> dict:
    """One A001 material-list row in the capture shape, verbatim.

    `assembly_reference` is the SHEET'S OWN IDENTITY, not a field the sheet prints per row.
    `source_quoted` preserves the printed row for the audit trail.
    """
    return {
        "mark": mark,
        "section": section,
        "grade": grade,
        "length_mm": length_mm,
        "quantity": quantity,
        "area_m2": area_m2,
        "source_weight_kg": source_weight_kg,
        "assembly_reference": ASSEMBLY_REFERENCE,
        "source_quoted": quoted,
    }


def a001_source_page() -> dict[str, Any]:
    """A001's material list as the existing capture/assembly path consumes it.

    The page is a SOURCE TRANSCRIPTION, not a vision extraction: every row is quoted from the
    pinned `ASMs.pdf` page 1, and `assembly_reference` is set from the sheet's own title block.
    The returned mapping is fresh each call; callers may not mutate shared state.
    """
    return {
        "page_number": SOURCE_PAGE_NUMBER,
        "drawing_number": SOURCE_DRAWING_NUMBER,
        "drawing_title": "ASSEMBLY 1",
        "revision": SOURCE_REVISION,
        "raw_members": [_row(*data) for data in A001_ROWS],
        "raw_connections": [],
        "parse_failed": False,
    }


def a001_schedule() -> AssemblySchedule:
    """A001's schedule, composed by the EXISTING `assembly_schedule` path, unchanged.

    The schedule's `COMPLETE` state is the schedule's own verdict about its rows — not an
    engineering approval, not a connection package, and not fabrication readiness.
    """
    return assembly_schedule(ASSEMBLY_REFERENCE, (a001_source_page(),))


@dataclasses.dataclass(frozen=True)
class Page27AssemblyRelationship:
    """What the C1136 package explicitly establishes about page 27's two PL008 occurrences.

    The strongest established link is ASSEMBLY MEMBERSHIP: A001's material list names 027X and
    PL008. `plate_to_member_assignment`, `mating_member_face`, `mating_hole_evidence`,
    `occurrence_mapping`, `coordinate_frame` and `weld_extent` are the unresolved states — no
    field here claims a mating member, a face or a connection.
    """
    assembly_reference: str
    member_mark: str
    member_in_assembly: bool
    member_quantity_in_assembly: int
    plate_mark: str
    pl008_quantity_in_assembly: int
    page_27_pl008_quantity: int
    page_28_pl008_quantity: int
    quantity_corroborated: bool
    page_27_connection_members: tuple[str, ...]
    page_27_detail_references: tuple[str, ...]
    plate_to_member_assignment: str
    mating_member_face: str
    mating_hole_evidence: str
    occurrence_mapping: str
    coordinate_frame: str
    weld_extent: str
    evidence: tuple[str, ...]


def page_27_assembly_relationship() -> Page27AssemblyRelationship:
    """The strongest source-traceable relationship for page 27's two PL008 occurrences.

    It is ASSEMBLY MEMBERSHIP (A001 contains 027X and PL008), plus the 2 + 2 quantity
    corroboration. It is NOT a mating member, face, interface or connection.
    """
    member_rows = [row for row in A001_ROWS if row[0] == "027X"]
    if len(member_rows) != 1:
        raise ValueError("A001's material list does not state exactly one 027X row.")
    member_quantity = member_rows[0][4]
    return Page27AssemblyRelationship(
        assembly_reference=ASSEMBLY_REFERENCE,
        member_mark="027X",
        member_in_assembly=True,
        member_quantity_in_assembly=member_quantity,
        plate_mark=PLATE_MARK,
        pl008_quantity_in_assembly=A001_PL008_QUANTITY,
        page_27_pl008_quantity=PAGE_27_PL008_QUANTITY,
        page_28_pl008_quantity=PAGE_28_PL008_QUANTITY,
        quantity_corroborated=(
            PAGE_27_PL008_QUANTITY + PAGE_28_PL008_QUANTITY == A001_PL008_QUANTITY),
        page_27_connection_members=CONNECTION_MEMBERS,
        page_27_detail_references=CONNECTION_DETAIL_REFERENCES,
        plate_to_member_assignment=PLATE_TO_MEMBER_ASSIGNMENT_UNRESOLVED,
        mating_member_face=MATING_MEMBER_FACE_UNRESOLVED,
        mating_hole_evidence=MATING_HOLE_EVIDENCE_UNRESOLVED,
        occurrence_mapping=OCCURRENCE_MAPPING_UNRESOLVED,
        coordinate_frame=COORDINATE_FRAME_UNRESOLVED,
        weld_extent=WELD_EXTENT_UNRESOLVED,
        evidence=(
            "A001 material list: '027X 310UB40 300 2045 1 2.58 82.6'",
            "A001 material list: 'PL008 180X20FL 300 340 4 0.57 38.4'",
            "A001 notes: 'ALL HOLES Ø22 mm UNO'",
            f"page 27 material list: 'PL008 180X20FL 300 340 {PAGE_27_PL008_QUANTITY} "
            "0.29 19.2'",
            PAGE_28_CITATION,
            "A001 elevation: end plates with visible bolt heads at the 027X/028X ends; no "
            "plate/member tag or mating face.",
        ),
    )


def sha256_of(path: Path | str) -> str:
    """The file's SHA-256, read in chunks. Reads only."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _candidates():
    configured = os.environ.get("STEELSPEC_SELBY_ASSEMBLY_PDF")
    if configured:
        yield Path(configured)
    yield from SOURCE_PDF_CANDIDATES


def find_source_document() -> Path | None:
    """The first candidate whose BYTES are A001's source, or None."""
    seen: set[Path] = set()
    for candidate in _candidates():
        candidate = Path(candidate)
        if candidate in seen or not candidate.is_file():
            continue
        seen.add(candidate)
        if sha256_of(candidate) == SOURCE_DOCUMENT_SHA256:
            return candidate
    return None


#: Every text marker `verify_source_document` requires on A001 page 1.
_PAGE_1_MARKERS = (
    "SHOP MATERIAL LIST FOR 1 ASSEMBLY",
    *(quoted for *_rest, quoted in A001_ROWS),
    "ALL HOLES Ø22 mm UNO",
    "ALL WELDS 6 mm FWAR UNO",
    "STEEL GRADE 300 UNO",
    "TOTAL WEIGHT 801.2 kg.",
    "1 REQ'D AS DRN MARKED A001",
    "C1136",
    "FOR APPROVAL",
    "10/10/18",
)


def verify_source_document(path: Path | str) -> str:
    """Verify ASMs.pdf's hash, page count and A001 page-1 text markers.

    Raises ValueError with the exact mismatch; returns the verified SHA-256. This proves the
    bytes are the pinned assembly set and that page 1 carries the rows and notes this module
    records — nothing about the engineering.
    """
    from pypdf import PdfReader

    candidate = Path(path)
    if not candidate.is_file():
        raise ValueError(f"the assembly source document is absent: {candidate}")
    actual = sha256_of(candidate)
    if actual != SOURCE_DOCUMENT_SHA256:
        raise ValueError(
            f"the assembly source document hashes {actual}, but this reference was read from "
            f"{SOURCE_DOCUMENT_SHA256}.")
    reader = PdfReader(str(candidate))
    if len(reader.pages) != SOURCE_PAGE_COUNT:
        raise ValueError(
            f"the assembly source document has {len(reader.pages)} page(s), not the pinned "
            f"{SOURCE_PAGE_COUNT}.")
    text = " ".join((reader.pages[SOURCE_PAGE_NUMBER - 1].extract_text() or "").split())
    missing = [marker for marker in _PAGE_1_MARKERS if marker not in text]
    if missing:
        raise ValueError(
            f"assembly page {SOURCE_PAGE_NUMBER} does not carry the expected source marker(s) "
            f"{missing}.")
    return actual
