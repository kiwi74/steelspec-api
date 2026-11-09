"""PL008 ONE-PAGE COMPONENT-DETAIL DEMONSTRATOR — the plate, on genuine source evidence.

Produces ONE credible PDF page from real source material that a person (Blair) can inspect in
person. It runs the SAME production path the focused test drives and writes the sheet to
~/Downloads so it can be opened directly:

    tests/data/selby_square_pages_6_10_extractions.json  (Selby Square C1136, sheet 008, page 8)
        -> the member row PL008: 180x20FL, length 340 mm, quantity 1
        -> CatalogueMatcher.match()        an EXACT catalogue identity (no I/O, no fallback)
        -> build_end_plate_with_holes()    the plate solid, holes cut
        -> generate_component_plate_detail_pdf()
             a one-page component detail whose bounds and holes are MEASURED from the solid

WHAT IS REAL AND WHAT IS NOT (read this first):

  REAL, machine-captured: the mark, section, length and quantity come VERBATIM from the page-8
  fixture, and the hole quantity and diameter come from that page's recorded connection entry.
  The plate geometry and the PDF come from the existing production modules
  (`app.cad_engine.connections`, `app.drawing_generator.interface`); this script builds no
  geometry of its own and draws nothing itself. The catalogue identity is asserted EXACT — the
  matcher's own name must equal the source token, or this script fails closed.

  READ FROM THE DRAWING'S DETAIL, NOT MACHINE-CAPTURED: the four-hole SPACING — 170 mm
  horizontally, 90 mm vertically, with 85 mm / 45 mm edge distances — is read off sheet 008's
  own plate detail (its `85 | 170 | 85` and `45 | 90 | 45` chains and its `4 x 22`). The
  fixture does NOT carry this spacing. It is documented here as drawing-read, never presented
  as machine-extracted.

  NOT PROVEN, and stated so the output cannot be over-read:
    * the CARRIER member (`310UB40`, drawing mark `008`) is NOT modelled and its exact catalogue
      identity is UNRESOLVED (the live catalogue has no `310UB40` row; the token resolves only
      by substitution to `310UB40.4`, which is refused as identity);
    * the CONNECTION ASSEMBLY is NOT modelled — no placement, location, position or attachment;
    * the `ALL WELDS 6 mm FWAR UNO` WELD is NOT modelled: no weld solid, symbol, joint or length.
  This is a COMPONENT-LEVEL GEOMETRY DEMONSTRATOR, not an approved fabrication drawing, and the
  sheet says so in its own words.

OFFLINE: no network, no Supabase, no credentials, no migration, no production write, no drawing
dispatch. The PDF is written OUTSIDE the repository (into ~/Downloads).
"""
from __future__ import annotations

import datetime
import json
import os
import re
import sys
from pathlib import Path

# `app.config` reads its environment at import time; a placeholder keeps this runnable without a
# deployment configuration. Nothing here opens a database or makes a network call.
os.environ.setdefault("SUPABASE_URL", "https://pl008-demonstrator.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "pl008-placeholder-not-a-credential")

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from app.cad_engine.connections import build_end_plate_with_holes  # noqa: E402
from app.drawing_generator.interface import generate_component_plate_detail_pdf  # noqa: E402
from app.engineering_data.section_catalogue import CatalogueMatcher  # noqa: E402

FIXTURE = REPO / "tests" / "data" / "selby_square_pages_6_10_extractions.json"
PAGE_NUMBER = 8
MEMBER_MARK = "PL008"                              # the row this script reads; never typed as data
DETAIL_REFERENCE = "VIEW A-A"                      # the connection detail this plate is on
SHEET_ISSUE_DATE = datetime.date(2018, 10, 10)     # the sheet's own ISSUE DATE
SHEET_REVISION = "A"

OUTPUT_DIR = Path.home() / "Downloads"
OUTPUT_NAME = "PL008-component-demonstrator.pdf"

# READ FROM THE DRAWING'S OWN DETAIL (sheet 008, VIEW A-A) — NOT machine-captured. The fixture
# records neither the spacing nor the edge distances; the detail's `85 | 170 | 85` and
# `45 | 90 | 45` chains do, and they account exactly for the plate's 340 x 180 (below).
SPACING_ALONG_LENGTH_MM = 170.0                    # the detail's `85 | 170 | 85`
SPACING_ACROSS_WIDTH_MM = 90.0                     # the detail's `45 | 90 | 45`
EDGE_ALONG_LENGTH_MM = 85.0
EDGE_ACROSS_WIDTH_MM = 45.0

#: The sheet's own general weld note, reproduced VERBATIM as SOURCE EVIDENCE with the notes block
#: it was read from. The note states a requirement; it locates nothing, and no weld is modelled
#: from it — the sheet says so in its own words (see the disclaimer it already carries).
SOURCE_WELD_NOTE = "ALL WELDS 6 mm FWAR UNO"
SOURCE_WELD_NOTE_SOURCE = "Selby Square C1136 sheet 008, notes block"


def _page() -> dict:
    pages = json.loads(FIXTURE.read_text())
    return next(p for p in pages if p.get("page_number") == PAGE_NUMBER)


def _member_row(page: dict) -> dict:
    rows = [m for m in page["raw_members"] if m.get("mark") == MEMBER_MARK]
    if len(rows) != 1:
        raise SystemExit(f"expected exactly one {MEMBER_MARK} row in the fixture; found {len(rows)}")
    return rows[0]


def _connection_for_plate(page: dict) -> dict:
    """The recorded connection entry whose connected members include PL008."""
    matches = [
        c for c in (page.get("raw_connections") or [])
        if MEMBER_MARK in (c.get("connects_members") or [])
    ]
    if len(matches) != 1:
        raise SystemExit(
            f"expected exactly one recorded connection naming {MEMBER_MARK}; found {len(matches)}"
        )
    return matches[0]


def _hole_diameter_and_quantity(connection: dict) -> tuple[float, int]:
    """The plate's hole diameter and quantity, from the page's recorded connection entry.

    The entry records `bolts: [{quantity, size}]` for this connection; `size` here is the hole
    call-out ("22mm holes"), from which the diameter is read. A missing or unparseable call-out
    is refused rather than filled in — no diameter is invented.
    """
    bolts = connection.get("bolts") or []
    if len(bolts) != 1:
        raise SystemExit(f"expected exactly one recorded bolt entry; found {len(bolts)}")
    entry = bolts[0]
    quantity = entry.get("quantity")
    if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity <= 0:
        raise SystemExit(f"the recorded hole quantity is not a positive whole number: {quantity!r}")
    size = str(entry.get("size") or "")
    numbers = re.findall(r"\d+(?:\.\d+)?", size)
    if not numbers:
        raise SystemExit(f"the recorded hole call-out {size!r} carries no diameter")
    return float(numbers[0]), quantity


def _sheet_grade(page: dict) -> str:
    """Grade 300 as the PAGE records it: the member row states no grade of its own."""
    materials = {c.get("material") for c in (page.get("raw_connections") or []) if c.get("material")}
    if materials != {"300"}:
        raise SystemExit(f"the page's recorded material is {materials!r}, not the expected 300")
    return "300"


def _unique_path(directory: Path, name: str) -> Path:
    """A path that does not overwrite an existing file."""
    candidate = directory / name
    if not candidate.exists():
        return candidate
    stem, suffix = candidate.stem, candidate.suffix
    for n in range(2, 1000):
        candidate = directory / f"{stem}-{n}{suffix}"
        if not candidate.exists():
            return candidate
    raise SystemExit(f"could not find an unused filename for {name} in {directory}")


def main() -> None:
    if not FIXTURE.exists():
        raise SystemExit(f"the source fixture is not present at {FIXTURE}")
    if not OUTPUT_DIR.is_dir():
        raise SystemExit(f"the output directory does not exist: {OUTPUT_DIR}")

    page = _page()
    row = _member_row(page)
    connection = _connection_for_plate(page)
    grade = _sheet_grade(page)
    hole_diameter, hole_quantity = _hole_diameter_and_quantity(connection)

    # The plate's designations, through the catalogue's own matching. EXACT or fail closed.
    matcher = CatalogueMatcher()
    matched = matcher.match(row["section"])
    if matched is None:
        raise SystemExit(f"the catalogue has no answer for {row['section']!r}")
    normalise = lambda s: re.sub(r"[\s]+", "", str(s).strip().upper())
    if normalise(matched["name"]) != normalise(row["section"]):
        raise SystemExit(
            f"catalogue answered {matched['name']!r} for source token {row['section']!r} — "
            "not an exact identity; refusing to draw a substituted section."
        )
    if not normalise(connection.get("detail_reference") or "") == normalise(DETAIL_REFERENCE):
        raise SystemExit(
            f"the recorded detail is {connection.get('detail_reference')!r}, not {DETAIL_REFERENCE!r}"
        )

    plate_length = float(row["length_mm"])            # the material list's own LENGTH (340)
    plate_width = float(matched["width"])             # the designation's own width  (180)
    plate_thickness = float(matched["thickness"])     # the designation's own thickness (20)

    # The detail's chains must account for the plate — else the source and the geometry disagree.
    if EDGE_ALONG_LENGTH_MM * 2 + SPACING_ALONG_LENGTH_MM != plate_length:
        raise SystemExit("the detail's length chain does not account for the plate length")
    if EDGE_ACROSS_WIDTH_MM * 2 + SPACING_ACROSS_WIDTH_MM != plate_width:
        raise SystemExit("the detail's width chain does not account for the plate width")

    solid = build_end_plate_with_holes(
        {"width": plate_length, "height": plate_width, "thickness": plate_thickness},
        {"diameter": hole_diameter, "quantity": hole_quantity,
         "horizontal_spacing": SPACING_ALONG_LENGTH_MM,
         "vertical_spacing": SPACING_ACROSS_WIDTH_MM},
        MEMBER_MARK,
    )
    box = solid.BoundingBox()

    output = _unique_path(OUTPUT_DIR, OUTPUT_NAME)
    generate_component_plate_detail_pdf(
        solid, output, mark=row["mark"], section=matched["name"], length_mm=plate_length,
        quantity=row["quantity"], material=grade, revision=SHEET_REVISION, date=SHEET_ISSUE_DATE,
        general_notes=(SOURCE_WELD_NOTE,), general_notes_source=SOURCE_WELD_NOTE_SOURCE,
    )
    if output.parent.resolve() == REPO.resolve() or REPO.resolve() in output.resolve().parents:
        raise SystemExit(f"refusing to write the drawing inside the repository: {output}")

    print(f"source      : {FIXTURE.name} page {PAGE_NUMBER} (drawing "
          f"{page['drawing_number']} rev {page['revision']}, detail {connection['detail_reference']})")
    print(f"member      : {row['mark']}  section '{row['section']}'  "
          f"length {row['length_mm']} mm  qty {row['quantity']}  grade {grade} (page-level)")
    print(f"identity    : catalogue row '{matched['name']}' — EXACT match asserted")
    print(f"geometry    : plate {box.xlen:g} x {box.ylen:g} x {box.zlen:g} mm  "
          f"({hole_quantity} x O{hole_diameter:g} holes)")
    print()
    print("source-captured (machine) : mark, section, length, quantity, material, "
          f"hole quantity ({hole_quantity}) and diameter (O{hole_diameter:g})")
    print(f"drawing-read (detail 008) : hole spacing {SPACING_ALONG_LENGTH_MM:g} H x "
          f"{SPACING_ACROSS_WIDTH_MM:g} V, edges {EDGE_ALONG_LENGTH_MM:g}/{EDGE_ACROSS_WIDTH_MM:g} "
          "— NOT machine-captured")
    print()
    print(f"source note : '{SOURCE_WELD_NOTE}' printed verbatim as evidence "
          f"(SOURCE: {SOURCE_WELD_NOTE_SOURCE}) — it states a requirement and locates nothing")
    print("NOT modelled / NOT proven:")
    print("  - carrier member '310UB40' (drawing mark 008): identity UNRESOLVED, not modelled")
    print("  - connection assembly: no placement, location, position or attachment")
    print("  - the 6 mm FWAR weld: no weld solid, symbol, joint or length")
    print("  - NOT an approved fabrication drawing (a component-level demonstrator)")
    print()
    print(f"PDF path    : {output}")
    print(f"written outside the repository: "
          f"{REPO.resolve() not in output.resolve().parents}")


if __name__ == "__main__":
    main()
