"""PL028 MINIMAL ACCURACY DEMONSTRATOR — the member pipeline, on genuine source evidence.

WHAT THIS PROVES
================
One member from a real fabricator's shop drawing travels the EXISTING production path, with no
invented value and no human decision:

    tests/data/selby_square_page_extractions.json   (Selby Square, drawing 001, rev A)
        -> the member row PL028: 250X12FL, length 155, quantity 1
        -> CatalogueMatcher.match()  -> an EXACT catalogue identity (never a fallback)
        -> ValidatedSteelMember -> generate_geometry()
        -> generate_fabrication_drawing_pdf()  -> a one-page A3 fabrication-style sheet

Every value asserted below is read from the fixture or the fixture's own page, or is a fixed
presentation constant (the sheet's own issue date). Nothing is hard-coded as source evidence.

WHAT THIS DOES NOT PROVE — stated so the result cannot be over-read
==================================================================
  * The TWO 18 mm HOLES and their spacing are NOT modelled. The drawing prints `2 x 18` on
    PL028 with 55/140/55 and 30/125 spacing; this member-only path draws none of them, and the
    solid's volume is asserted to be that of a PLAIN plate (250 x 12 x 155 mm), which is how the
    absence is proved rather than asserted in prose.
  * The `6 mm FWAR` WELD is NOT modelled and is not drawn.
  * COMPLETE BUILDABILITY is NOT proven: a part with two unmodelled holes is not a part a shop
    can cut. This demonstrates the member pipeline, not a finished fabrication detail.
  * The assembly sheet carries `2 REQUIRED AS DRAWN MARKED 001`. That is the ASSEMBLY quantity.
    PL028's own quantity is 1, and it is taken from the member row — never from that note.

THE EVIDENCE GAP THIS FILE RECORDS RATHER THAN FILLS
====================================================
The member row in the fixture carries NO grade (its keys are mark, member_type, section,
quantity, length_mm, grid_reference, detail_reference, confidence). Grade 300 is recorded at
PAGE level — as the page's connection `material` — and is taken from there, explicitly. No
weight and no area exist in the fixture either (the material list's 3.7 kg / 0.09 m2 are on the
drawing only), so nothing here asserts either.

OFFLINE BY CONSTRUCTION: no network, no Supabase client, no credentials, no migration, no
production write. The matcher is the local, versioned, no-I/O catalogue.
"""
from __future__ import annotations

import datetime
import json
import os
import re
from pathlib import Path

# `app.config` reads its environment at IMPORT time; a placeholder keeps this file importable
# without a deployment configuration. Nothing here reads a database.
os.environ.setdefault("SUPABASE_URL", "https://pl028-demonstrator.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "pl028-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.cad_engine.interface import ValidatedSteelMember, generate_geometry  # noqa: E402
from app.drawing_generator.interface import generate_fabrication_drawing_pdf  # noqa: E402
from app.engineering_data.section_catalogue import CatalogueMatcher  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
FIXTURE = REPO / "tests" / "data" / "selby_square_page_extractions.json"

#: The source drawing's own issue date (title block: ISSUE DATE 10/10/18). Fixed so the PDF is
#: deterministic; it is evidence, not a default.
SHEET_ISSUE_DATE = datetime.date(2018, 10, 10)
SHEET_REVISION = "A"

PAGE_NUMBER = 1
MEMBER_MARK = "PL028"


def _normalise(name: str) -> str:
    """The matcher's own normalisation: whitespace removed, case folded."""
    return re.sub(r"\s+", "", str(name).strip().upper())


def _page() -> dict:
    """The genuine page-1 capture: the member row and the page-level evidence it carries."""
    pages = json.loads(FIXTURE.read_text())
    page = next(p for p in pages if p.get("page_number") == PAGE_NUMBER)
    assert page["drawing_number"] == "001" and page["revision"] == "A"
    return page


def _member_row() -> dict:
    """PL028's row, VERBATIM from the fixture — never typed into this file."""
    page = _page()
    rows = [m for m in page["raw_members"] if m.get("mark") == MEMBER_MARK]
    assert len(rows) == 1, rows
    return rows[0]


def _sheet_grade(page: dict) -> str:
    """Grade 300 as the PAGE records it — the member row itself states no grade.

    The capture records grade at page level, on the connection's `material`; the drawing's own
    material list prints the GRADE column and `STEEL GRADE 300 UNO`. This reads the page-level
    evidence and does not invent a member-level one.
    """
    connections = page.get("raw_connections") or []
    materials = {c.get("material") for c in connections if c.get("material")}
    assert materials == {"300"}, materials
    return "300"


def _matched_row() -> dict:
    row = _member_row()
    matched = CatalogueMatcher().match(row["section"])
    assert matched is not None, f"the catalogue has no answer for {row['section']!r}"
    return matched


def _generated():
    """PL028 built through the EXISTING production path, from the fixture's own values."""
    row = _member_row()
    member = ValidatedSteelMember(
        mark=row["mark"],
        section=row["section"],
        length_mm=row["length_mm"],
        material=_sheet_grade(_page()),
        orientation=None,
        connection_refs=[],
        source_refs=[],
        validation_status="approved",
        section_properties=_matched_row(),
    )
    return member, generate_geometry(member)


# ======================================================================================
# 1. The evidence is the fixture's, and the fixture's grade gap is stated, not filled.
# ======================================================================================
class TestTheEvidence:
    def test_the_member_values_come_from_the_fixture_not_from_this_file(self):
        row = _member_row()
        assert row["mark"] == "PL028"
        assert row["section"] == "250X12FL"
        assert row["length_mm"] == 155
        assert row["quantity"] == 1
        assert row["member_type"] == "plate"
        # restated as data the test READ, so a fixture edit is visible here rather than silent
        assert (row["mark"], row["section"], row["length_mm"], row["quantity"]) == \
            ("PL028", "250X12FL", 155, 1)

    def test_the_member_row_carries_no_grade_and_the_page_does(self):
        """The gap this file records rather than fills: there is no member-level grade."""
        row = _member_row()
        assert "grade" not in row
        assert _sheet_grade(_page()) == "300"

    def test_the_fixture_states_no_weight_and_no_area(self):
        """Nothing here may assert a weight: the material list's kg/m2 live on the drawing only."""
        row = _member_row()
        for absent in ("weight", "weight_per_metre", "total_weight_kg", "area", "area_m2"):
            assert absent not in row, absent


# ======================================================================================
# 2. The catalogue identity is EXACT.
# ======================================================================================
class TestTheIdentityIsExact:
    def test_the_catalogue_answers_the_drawn_token_itself(self):
        """EXACT means the catalogue's own row IS the token the drawing states. The matcher's
        other route — the ".0"..".9" suffix fallback — necessarily returns a DIFFERENT name
        (as `310UB40` is answered by `310UB40.4`), so name-equality is the exact-identity test."""
        row = _member_row()
        matched = _matched_row()
        assert _normalise(matched["name"]) == _normalise(row["section"])

    def test_no_suffix_sibling_exists_for_a_fallback_to_have_picked(self):
        matcher = CatalogueMatcher()
        row = _member_row()
        siblings = [matcher.match(f"{row['section']}.{digit}") for digit in range(10)]
        assert siblings == [None] * 10

    def test_the_matched_row_carries_the_geometry_the_plate_builder_needs(self):
        matched = _matched_row()
        assert matched["width"] == 250.0 and matched["thickness"] == 12.0
        assert matched["family"]  # the authoritative source family, never rewritten here


# ======================================================================================
# 3. The geometry is exactly the source dimensions — and is a PLAIN plate.
# ======================================================================================
class TestTheGeometry:
    def test_the_bounding_box_is_exactly_the_source_dimensions(self):
        _member, geometry = _generated()
        box = geometry.solid.val().BoundingBox()
        assert (box.xlen, box.ylen, box.zlen) == (250.0, 12.0, 155.0)
        assert geometry.section_name == "250X12FL"
        assert geometry.length_mm == 155

    def test_the_solid_is_a_plain_plate_with_no_holes(self):
        """The scope limitation, PROVED rather than promised: 250 x 12 x 155 mm3 is the volume
        of the solid rectangle, so no void — and therefore no `2 x 18` hole — is present."""
        _member, geometry = _generated()
        assert geometry.solid.val().Volume() == pytest.approx(250.0 * 12.0 * 155.0, abs=1e-6)

    def test_the_member_is_the_fixtures_own_construction(self):
        member, geometry = _generated()
        assert member.mark == "PL028" and member.section == "250X12FL"
        assert member.validation_status == "approved"      # never review_required
        assert member.section_properties["name"] == "250X12FL"


# ======================================================================================
# 4. A one-page, readable, fabrication-style PDF.
# ======================================================================================
class TestTheDrawingIsProduced:
    def test_a_one_page_pdf_is_generated_and_reads_back(self, tmp_path):
        _member, geometry = _generated()
        output = tmp_path / "PL028-fabrication.pdf"
        produced = generate_fabrication_drawing_pdf(
            geometry, output, quantity=_member_row()["quantity"], material=_sheet_grade(_page()),
            revision=SHEET_REVISION, date=SHEET_ISSUE_DATE,
        )
        assert produced.exists() and produced.stat().st_size > 0
        reader = PdfReader(str(produced))
        assert len(reader.pages) == 1
        text = reader.pages[0].extract_text() or ""
        for expected in ("PL028", "250X12FL", "155"):
            assert expected in text, expected

    def test_the_title_block_carries_the_recorded_values(self, tmp_path):
        _member, geometry = _generated()
        output = tmp_path / "PL028-titled.pdf"
        generate_fabrication_drawing_pdf(
            geometry, output, quantity=1, material="300", revision="A", date=SHEET_ISSUE_DATE)
        text = PdfReader(str(output)).pages[0].extract_text() or ""
        for expected in ("PL028", "250X12FL", "155", "1 OF 1", "10/10/2018"):
            assert expected in text, expected


# ======================================================================================
# 5. The scope boundaries, as assertions rather than prose.
# ======================================================================================
class TestTheScopeIsNotOverread:
    def test_the_assembly_quantity_note_is_not_p_l028s_quantity(self):
        """The sheet says `2 REQUIRED AS DRAWN MARKED 001` — the ASSEMBLY count. PL028's own
        quantity is 1, and it comes from the member row; the note is on the drawing, not the
        fixture, so it can never leak into this path."""
        row = _member_row()
        assert row["quantity"] == 1
        page = _page()
        assert "REQUIRED" not in json.dumps(page).upper()

    def test_the_drawing_does_not_claim_holes_or_welds(self, tmp_path):
        """The member drawing draws the MEMBER. No hole and no weld is claimed anywhere in it."""
        _member, geometry = _generated()
        output = tmp_path / "PL028-scope.pdf"
        generate_fabrication_drawing_pdf(geometry, output, quantity=1, material="300",
                                         revision="A", date=SHEET_ISSUE_DATE)
        text = (PdfReader(str(output)).pages[0].extract_text() or "").upper()
        for not_claimed in ("HOLE", "WELD", "END PLATE", "BOLT"):
            assert not_claimed not in text, not_claimed
