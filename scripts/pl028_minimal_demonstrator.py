"""PL028 MINIMAL ACCURACY DEMONSTRATOR — the member pipeline, on genuine source evidence.

Runs the SAME production path the focused test drives, and writes the resulting PDF to a FRESH
TEMPORARY directory so a person (Blair) can open it:

    tests/data/selby_square_page_extractions.json   (Selby Square, drawing 001, rev A, page 1)
        -> the member row PL028: 250X12FL, length 155 mm, quantity 1
        -> CatalogueMatcher.match()        an EXACT catalogue identity (no I/O, no fallback)
        -> ValidatedSteelMember -> generate_geometry()
        -> generate_fabrication_drawing_pdf()  a one-page A3 fabrication-style sheet

WHAT IS REAL AND WHAT IS NOT (read this first):

  REAL: every value — mark, section, length, quantity — is read from the repository's genuine
  capture fixture, never typed into this file. The geometry and the PDF come from the existing
  production modules (`app.cad_engine.interface`, `app.drawing_generator.interface`); this script
  builds no geometry of its own and draws nothing itself.

  NOT PROVEN, and stated so the output cannot be over-read:
    * the TWO 18 mm HOLES drawn on PL028 (`2 x 18`, spacing 140, edges 55/30) are NOT modelled;
    * the `6 mm FWAR` WELD is NOT modelled and is not drawn;
    * COMPLETE BUILDABILITY is NOT proven — a part with two unmodelled holes is not cuttable.
  This demonstrates the MEMBER pipeline. The sheet's `2 REQUIRED AS DRAWN MARKED 001` is the
  ASSEMBLY quantity, and PL028's own quantity (1) is taken from its member row.

GRADE: the member row records NO grade; grade 300 is read from the page's own recorded
connection material and is documented as page-level evidence. No weight and no area exist in
the fixture, and none is asserted or printed.

OFFLINE: no network, no Supabase, no credentials, no migration, no production write, no drawing
dispatch. The PDF is written to a temporary directory — NEVER into this repository.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import sys
import tempfile
from pathlib import Path

# `app.config` reads its environment at import time; a placeholder keeps this runnable without a
# deployment configuration. Nothing here opens a database.
os.environ.setdefault("SUPABASE_URL", "https://pl028-demonstrator.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "pl028-placeholder-not-a-credential")

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from app.cad_engine.interface import ValidatedSteelMember, generate_geometry  # noqa: E402
from app.drawing_generator.interface import generate_fabrication_drawing_pdf  # noqa: E402
from app.engineering_data.section_catalogue import CatalogueMatcher  # noqa: E402

FIXTURE = REPO / "tests" / "data" / "selby_square_page_extractions.json"
PAGE_NUMBER = 1
MEMBER_MARK = "PL028"
SHEET_ISSUE_DATE = datetime.date(2018, 10, 10)      # the sheet's own ISSUE DATE
SHEET_REVISION = "A"


def _page() -> dict:
    pages = json.loads(FIXTURE.read_text())
    return next(p for p in pages if p.get("page_number") == PAGE_NUMBER)


def _member_row() -> dict:
    page = _page()
    rows = [m for m in page["raw_members"] if m.get("mark") == MEMBER_MARK]
    if len(rows) != 1:
        raise SystemExit(f"expected exactly one {MEMBER_MARK} row in the fixture; found {len(rows)}")
    return rows[0]


def _sheet_grade(page: dict) -> str:
    """Grade 300 as the PAGE records it: the member row states no grade of its own."""
    materials = {c.get("material") for c in (page.get("raw_connections") or []) if c.get("material")}
    if materials != {"300"}:
        raise SystemExit(f"the page's recorded material is {materials!r}, not the expected 300")
    return "300"


def main() -> None:
    if not FIXTURE.exists():
        raise SystemExit(f"the source fixture is not present at {FIXTURE}")

    row = _member_row()
    page = _page()
    grade = _sheet_grade(page)
    matched = CatalogueMatcher().match(row["section"])
    if matched is None:
        raise SystemExit(f"the catalogue has no answer for {row['section']!r}")

    member = ValidatedSteelMember(
        mark=row["mark"], section=row["section"], length_mm=row["length_mm"], material=grade,
        orientation=None, connection_refs=[], source_refs=[], validation_status="approved",
        section_properties=matched,
    )
    geometry = generate_geometry(member)
    box = geometry.solid.val().BoundingBox()

    output_dir = Path(tempfile.mkdtemp(prefix="pl028-demonstrator-"))
    output = output_dir / "PL028-fabrication.pdf"
    generate_fabrication_drawing_pdf(
        geometry, output, quantity=row["quantity"], material=grade,
        revision=SHEET_REVISION, date=SHEET_ISSUE_DATE,
    )

    normalise = lambda s: re.sub(r"\s+", "", str(s).strip().upper())
    exact = normalise(matched["name"]) == normalise(row["section"])
    print(f"source      : {FIXTURE.name} page {PAGE_NUMBER} (drawing "
          f"{page['drawing_number']} rev {page['revision']})")
    print(f"member      : {row['mark']}  section '{row['section']}'  "
          f"length {row['length_mm']} mm  qty {row['quantity']}  grade {grade} (page-level)")
    print(f"identity    : catalogue row '{matched['name']}' — exact match: {exact}")
    print(f"geometry    : bounding box {box.xlen} x {box.ylen} x {box.zlen} mm "
          f"({geometry.solid.val().Volume():,.0f} mm3 — a PLAIN plate, no holes)")
    print(f"drawing     : {output}")
    print("NOT proven  : the 2 x 18 mm holes, the 6 mm FWAR weld, complete buildability")


if __name__ == "__main__":
    main()
