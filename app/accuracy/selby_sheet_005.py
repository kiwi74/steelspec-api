"""SELBY SQUARE C1136 SHEET 005 REV A — the source's own shop material list.

WHAT THIS IS
============
The six rows the draughtsman's sheet prints in its `SHOP MATERIAL LIST FOR 1 ASSEMBLY`,
captured as `SourceMaterialList` rows with the exact source citation and the source PDF's
SHA-256. This is the REFERENCE side of the sheet-level material-list work: it states what the
source says, not what SteelSpec's catalogue calculates.

THE TWO WEIGHTS THAT MUST NOT BE CONFUSED
=========================================
`source_weight_kg` is the sheet's own line weight, verbatim. `catalogue` is an OPTIONAL
comparison value computed from the local section catalogue (kg/m × length × quantity). The
renderer prints them in separate columns. A catalogue value is never substituted for the source
weight, and a missing catalogue match is "NOT STATED".

THE TOTALS
==========
The source prints `6.73` m² and `222.0` kg. The rounded row weights sum to `221.9` kg — a
0.1 kg rounding difference, recorded by `SourceMaterialList.rounding_note` rather than smoothed
away. The source totals are preserved verbatim.

SOURCE IDENTITY
===============
`FABs.pdf`, 32 pages, SHA-256
`ecc3481e6ee61a4809cef8266b362e76a42e15d252b9dfb601191154c55b145b`; sheet 005, revision A,
page 5 (1-based); drawing number 005; contract C1136; issue date 10/10/18.
"""
from __future__ import annotations

import datetime
import hashlib
import os
from pathlib import Path

from app.drawing_generator.material_list import (
    CatalogueWeight,
    SourceMaterialList,
    SourceMaterialListRow,
    build_source_material_list,
)
from app.engineering_data.section_catalogue import CatalogueMatcher

__all__ = [
    "SOURCE_DRAWING_ID",
    "SOURCE_DRAWING_NUMBER",
    "SOURCE_REVISION",
    "SOURCE_PAGE_NUMBER",
    "SOURCE_PAGE_COUNT",
    "SOURCE_ISSUE_DATE",
    "SOURCE_DOCUMENT_SHA256",
    "SOURCE_MATERIAL_LIST_CITATION",
    "SOURCE_MATERIAL_LIST",
    "GENERAL_NOTES",
    "GENERAL_NOTES_SOURCE",
    "SOURCE_ROWS",
    "SOURCE_MEMBERS",
    "SOURCE_PROJECT_NAME",
    "SOURCE_CONTRACT",
    "SOURCE_UNITS",
    "SOURCE_CONNECTION_MEMBERS",
    "SOURCE_CONNECTION_PLATES",
    "SOURCE_CONNECTION_HOLES",
    "SOURCE_CONNECTION_PATTERNS",
    "SOURCE_CONNECTION_CHAINS",
    "SOURCE_CONNECTION_CITATIONS",
    "SOURCE_CONNECTION_PLATE_LABELS",
    "SOURCE_CL004_HOLE_EVIDENCE",
    "SOURCE_OVERALL",
    "SOURCE_SECTION_CC",
    "SOURCE_REQUIRED_CONNECTIONS",
    "SOURCE_REQUIRED_VIEWS",
    "SOURCE_PDF_CANDIDATES",
    "sha256_of",
    "find_source_document",
    "verify_source_document",
]

SOURCE_DRAWING_ID = "SELBY-C1136"
SOURCE_DRAWING_NUMBER = "005"
SOURCE_REVISION = "A"
SOURCE_PAGE_NUMBER = 5
SOURCE_PAGE_COUNT = 32
#: The sheet's own issue date (10/10/18). Used as the generated sheets' presentation date so
#: repeated builds are deterministic and the drawing states the source's date, not "today".
SOURCE_ISSUE_DATE = datetime.date(2018, 10, 10)
SOURCE_DOCUMENT_SHA256 = (
    "ecc3481e6ee61a4809cef8266b362e76a42e15d252b9dfb601191154c55b145b")

SOURCE_MATERIAL_LIST_CITATION = (
    "SELBY-C1136 sheet 005 rev A, page 5, SHOP MATERIAL LIST FOR 1 ASSEMBLY "
    "(source totals 6.73 m2 / 222.0 kg)")

#: The six rows, exactly as the sheet prints them. Each citation quotes the source row.
SOURCE_ROWS = (
    ("005", "310UB40", "300", 5017, 1, 6.31, 202.7,
     "005 310UB40 300  5017  1 6.31 202.7"),
    ("CL004", "90X10EA", "300", 165, 1, 0.06, 2.1,
     "CL004 90X10EA 300   165  1 0.06   2.1"),
    ("PL008", "180X20FL", "300", 340, 1, 0.14, 9.6,
     "PL008 180X20FL 300   340  1 0.14   9.6"),
    ("PL018", "160X10PL", "300", 298, 1, 0.10, 3.4,
     "PL018 160X10PL 300   298  1 0.10   3.4"),
    ("PL025", "81X10PL", "300", 80, 1, 0.01, 0.2,
     "PL025 81X10PL 300    80  1 0.01   0.2"),
    ("PL032", "165X10PL", "300", 304, 1, 0.11, 3.9,
     "PL032 165X10PL 300   304  1 0.11   3.9"),
)

_MATCHER = CatalogueMatcher()


def _catalogue(section: str, length_mm: int, quantity: int) -> CatalogueWeight | None:
    """The local catalogue's comparison value, or None when the section has no usable weight."""
    row = _MATCHER.match(section)
    if not row:
        return None
    unit = row.get("weight_per_metre")
    if unit is None:
        return None
    return CatalogueWeight(
        unit_weight_kg_per_m=float(unit),
        total_weight_kg=round(float(unit) * (length_mm / 1000.0) * quantity, 1),
        section_resolution="EXACT",
    )


def _row(mark, section, grade, length_mm, quantity, area_m2, source_weight_kg, quoted) -> \
        SourceMaterialListRow:
    return SourceMaterialListRow(
        mark=mark, section=section, grade=grade, length_mm=length_mm, quantity=quantity,
        area_m2=area_m2, source_weight_kg=source_weight_kg,
        source_citation=(
            f"SELBY-C1136 sheet 005 rev A, page 5, SHOP MATERIAL LIST FOR 1 ASSEMBLY: "
            f"{quoted!r}"),
        source_document_sha256=SOURCE_DOCUMENT_SHA256,
        catalogue=_catalogue(section, length_mm, quantity),
    )


SOURCE_MATERIAL_LIST: SourceMaterialList = build_source_material_list(
    (_row(*data) for data in SOURCE_ROWS),
    source_citation=SOURCE_MATERIAL_LIST_CITATION,
    source_document_sha256=SOURCE_DOCUMENT_SHA256,
    source_drawing_id=SOURCE_DRAWING_ID,
    source_page=SOURCE_PAGE_NUMBER,
    stated_total_area_m2=6.73,
    stated_total_weight_kg=222.0,
)

#: The sheet's notes block, verbatim. They are source EVIDENCE and are printed as notes; no
#: weld symbol or location is derived from them.
GENERAL_NOTES = (
    "ALL WELDS 6 mm FWAR UNO",
    "TOTAL WEIGHT 222.0 kg.",
    "STEEL GRADE 300 UNO",
)
GENERAL_NOTES_SOURCE = "SELBY-C1136 sheet 005 rev A, page 5, notes block"

# The source sheet's own project, contract and units.
SOURCE_PROJECT_NAME = "Selby Square"
SOURCE_CONTRACT = "C1136"
SOURCE_UNITS = "mm"

#: The six source member rows as mappings, from the pinned material list.
SOURCE_MEMBERS = {
    mark: {
        "mark": mark, "section": section, "grade": grade, "length_mm": length,
        "quantity": quantity, "area_m2": area, "source_weight_kg": weight,
    }
    for mark, section, grade, length, quantity, area, weight, _quoted in SOURCE_ROWS
}

#: The source's connection participation, plate, holes, pattern and dimension chains.
#: These are the DRAWING'S statements, not inferred or catalogue values.
SOURCE_CONNECTION_MEMBERS = {
    "VIEW A-A": ("005", "PL008", "CL004"),
    "VIEW B-B": ("005", "PL018", "PL032", "PL025"),
}
#: (width mm, depth/length mm, thickness mm)
SOURCE_CONNECTION_PLATES = {
    "VIEW A-A": (180.0, 340.0, 20.0),
    "VIEW B-B": (160.0, 298.0, 10.0),
}
#: (count, diameter mm)
SOURCE_CONNECTION_HOLES = {
    "VIEW A-A": (4, 22.0),
    "VIEW B-B": (2, 18.0),
}
#: The hole spacings the source chains state. A value absent here is not a source statement.
SOURCE_CONNECTION_PATTERNS = {
    "VIEW A-A": {"H": 90.0, "V": 170.0},
    "VIEW B-B": {"V": 140.0},
}
#: The source's own chain dimensions, quoted in the order the sheet prints them.
SOURCE_CONNECTION_CHAINS = {
    "VIEW A-A": (85.0, 170.0, 85.0, 45.0, 90.0, 45.0),
    "VIEW B-B": (31.0, 96.0, 140.0, 62.0),
}
SOURCE_CONNECTION_CITATIONS = {
    "VIEW A-A": (
        "SELBY-C1136 sheet 005 rev A, page 5, VIEW A-A: '4 x 22'; "
        "PL008-180X20FLX340LG; chain 85|170|85 along 340 mm and 45|90|45 across 180 mm."),
    "VIEW B-B": (
        "SELBY-C1136 sheet 005 rev A, page 5, VIEW B-B: '2 X 18'; "
        "PL018-160X10PLX298LG; chain 96|140|62 along 298 mm and 31|129 across 160 mm."),
}
#: The source's own compound plate labels, including the FAR/NEA side designation where the
#: source prints one. They are PRESENTATION EVIDENCE: the engine's geometry does not model a
#: FAR/NEA face, so these are printed as source-attributed notes, never as generated geometry.
SOURCE_CONNECTION_PLATE_LABELS = {
    "VIEW A-A": (
        "PL008-180X20FLX340LG FAR",
        "CL004-90X10EAX165LG",
    ),
    "VIEW B-B": (
        "PL018-160X10PLX298LG NEA",
        "PL032-165X10PLX304LG FAR",
        "PL025-81X10PLX80LG",
    ),
}
#: CL004's OWN source detail on page 5, recorded as EVIDENCE only.
#:
#: The detail visibly draws two round holes in the cleat itself (not merely a
#: connection reference) on a 165 x 90 leg face. It labels them `2 X 18`, prints the
#: 165 chain `38|90|37`, and shows the 90 leg with `45|45` across it, i.e. the hole
#: line on the leg centreline. The 165 x 90 plan view shows the equal-angle form.
#:
#: What the source does NOT state: how that face maps onto the angle's two legs and
#: which leg/face attaches to PL008; a datum/end orientation for the asymmetric 38|37
#: chain; and the cleat-to-PL008 attachment offset/orientation (explicitly NOT
#: DIMENSIONED IN SOURCE). The reviewed model assigns the connection's 4 x 22 pattern
#: to PL008 and carries no CL004 hole decision/geometry. No CL004 hole coordinates or
#: generated geometry are derived from this record.
SOURCE_CL004_HOLE_EVIDENCE = {
    "mark": "CL004",
    "section": "90X10EA",
    "length_mm": 165,
    "hole_count": 2,
    "hole_diameter_mm": 18.0,
    "chain_along_length_mm": (38.0, 90.0, 37.0),
    "chain_across_mm": (45.0, 45.0),
    "across_overall_mm": 90.0,
    "face_view_mm": (165.0, 90.0),
    "citation": (
        "SELBY-C1136 sheet 005 rev A, page 5, CL004 detail: '2 X 18'; 165 chain "
        "38|90|37; 90 leg with 45|45 across (hole line on the leg centreline); "
        "90X10EA X 165, 1 X CL004; 165 x 90 angle plan."),
    "unresolved": (
        "the face/angle plan establishes the 90 leg face and the 45|45 centred hole "
        "line, but the mapping of that face onto the angle's two legs, and which "
        "leg/face attaches to PL008, is not stated;",
        "the 38|37 end chain is asymmetric and no datum or end orientation is stated;",
        "the CL004-to-PL008 attachment offset/orientation is explicitly NOT DIMENSIONED "
        "IN SOURCE.",
    ),
}

SOURCE_REQUIRED_CONNECTIONS = ("VIEW A-A", "VIEW B-B")
SOURCE_REQUIRED_VIEWS = ("OVERALL ELEVATION", "SECTION C-C", "VIEW A-A", "VIEW B-B")

#: The source's combined 005 elevation. Every value is read from page 5's own dimension
#: chain; the 100 mm A-A projection is the residual of 5137 - 5017 - 20 and is recorded as a
#: derived envelope value, never as an independently printed dimension.
SOURCE_OVERALL = {
    "member": "005",
    "section": "310UB40",
    "length_mm": 5017,
    "depth_mm": 304.0,
    "width_mm": 165.0,
    "overall_mm": 5137,
    "ns_fittings_mm": (4455, 562),
    "fs_fittings_mm": (5017, 20),
    "aa_projection_mm": 100,
    "citation": (
        "SELBY-C1136 sheet 005 rev A, page 5, OVERALL ELEVATION: '310UB40 - 5017 LG "
        "(304.0 X 165.0)'; '4455' + '562' N/S FITTINGS; '5137 OVERALL'; '5017' + '20' "
        "F/S FITTINGS."),
}

#: The source's SECTION C-C plate-stack components. The section shows PL032's 304 x 165
#: outline, PL025's 81 x 80 profile with the 66/15 chain, and the PL018 NEA plate with a
#: hole. The exact PL025 chamfer is read from the drawn 45-degree line and its 66/15 chain;
#: the section's 3D placement consistency is a separate, UNVERIFIED item.
#:
#: MILESTONE 6A — PL018 IN SECTION C-C. The section itself draws PL018 EDGE-ON: a vertical
#: plate thickness with bolt heads (solid circles crossed by centre lines) and an adjacent
#: L-shaped bracket. It prints NO hole spacing for PL018. The explicit 2 X 18 layout is
#: dimensioned only in VIEW B-B: 96|140|62 along the 298 mm length (holes at 96 and 236 from
#: the chain's left end) and 31|129 across the 160 mm width (31 from the adjacent edge).
#: Those values are already recorded in `SOURCE_CONNECTION_CHAINS` and
#: `SOURCE_CONNECTION_PATTERNS`. Applying them to the SECTION-C-C depiction is NOT
#: established by the section: which bolt line the section crosses, and how the L-shaped
#: bracket is represented, is an engineering decision. The generated section therefore keeps
#: its single-circle presentation and marks the PL018 representation UNVERIFIED.
SOURCE_SECTION_CC = {
    "pl032": {"mark": "PL032", "section": "165X10PL", "width_mm": 165.0,
              "length_mm": 304.0, "thickness_mm": 10.0, "side": "FAR"},
    "pl025": {"mark": "PL025", "section": "81X10PL", "width_mm": 81.0,
              "length_mm": 80.0, "thickness_mm": 10.0, "side": "FAR",
              "chain_mm": (66.0, 15.0)},
    "pl018": {"mark": "PL018", "section": "160X10PL", "width_mm": 160.0,
              "length_mm": 298.0, "thickness_mm": 10.0, "side": "NEA",
              "hole_count": 2, "hole_diameter_mm": 18.0},
    #: What SECTION C-C ITSELF establishes about PL018, and what it leaves open.
    "pl018_section_evidence": {
        "orientation": "edge-on",
        "visible_profile": (
            "plate thickness in section, with bolt heads crossed by centre lines and an "
            "adjacent L-shaped bracket"),
        "bolt_heads_visible": True,
        "hole_spacing_dimensioned_in_section": False,
        "hole_layout_dimensioned_in": "VIEW B-B",
        "hole_chain_mm": (96.0, 140.0, 62.0),      # along the 298 mm length
        "hole_offset_mm": (31.0, 129.0),           # across the 160 mm width
        "representation": "UNVERIFIED",
        "required_engineering_decision": (
            "Confirm how the SECTION C-C plane is taken through PL018 (which bolt line it "
            "crosses) and how the adjacent L-shaped bracket is represented, or approve "
            "presenting the plate face-on from VIEW B-B's explicit 2 X 18 layout at "
            "96/236 along 298 and 31 across 160. SECTION C-C alone does not fix this."),
    },
    "citation": (
        "SELBY-C1136 sheet 005 rev A, page 5, SECTION C-C: 'PL018-160X10PLX298LG NEA'; "
        "'165X10PL X 304 / 1 X PL032'; '81X10PL X 80 / 1 X PL025'; 66/15 chain."),
}

#: Candidate locations for the source PDF. The HASH is the identity; a path is only a place
#: to look. `STEELSPEC_SELBY_SOURCE_PDF` lets an operator name another copy without changing
#: the reference.
SOURCE_PDF_CANDIDATES = (
    Path.home() / "Downloads" / "SteelSpec" / "FABs.pdf",
    Path.home() / "Downloads" / "FABs.pdf",
)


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


def verify_source_document(path: Path | str) -> str:
    """Verify the source's hash, page count, page and six material-list rows.

    Raises ValueError with the exact mismatch; returns the verified SHA-256. This is a
    SOURCE-IDENTITY check, not an engineering reading: it proves the bytes are the reviewed
    sheet and that the sheet's own text carries the rows the reference pins.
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
    if "C1136" not in text or "SHOP MATERIAL LIST FOR 1 ASSEMBLY" not in text:
        raise ValueError(
            f"page {SOURCE_PAGE_NUMBER} does not carry the C1136 shop material list.")
    if f"{SOURCE_DRAWING_NUMBER} {SOURCE_REVISION}" not in text:
        raise ValueError(
            f"page {SOURCE_PAGE_NUMBER} does not carry drawing {SOURCE_DRAWING_NUMBER} "
            f"revision {SOURCE_REVISION} in its title block.")
    for _mark, _section, _grade, _length, _qty, _area, _weight, quoted in SOURCE_ROWS:
        expected = " ".join(quoted.split())
        if expected not in text:
            raise ValueError(
                f"the source text does not carry the referenced row {expected!r}; the "
                "reference and the source disagree.")
    for needle in ("6.73", "222.0"):
        if needle not in text:
            raise ValueError(f"the source text does not carry its stated total {needle!r}.")
    return actual
