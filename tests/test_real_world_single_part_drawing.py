"""FIRST SINGLE-PART DRAWING PROOF — one reviewed member, existing builders.

WHAT THIS PROVES
================
A `PlacedMember` from the reviewed Selby connection can produce a readable single-part PDF
from its **local-frame** geometry, regenerated deterministically from the preserved
`validated_member` — never from the placed/project-space solid and never by inverse transform.

The sheet carries the real piece mark, section, length, material and the persisted quantity.
A missing or invalid quantity refuses generation; it is never defaulted to 1.

SOURCE TRACEABILITY: the existing single-member title block has no project/source-drawing
field (the multi-member sheet does). The preserved `source_refs` are therefore not rendered,
and this file does not claim otherwise.
"""
from __future__ import annotations

import datetime
import os

os.environ.setdefault("SUPABASE_URL", "https://single-part-proof.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "single-part-proof-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.cad_engine.assembly import PlacedMember  # noqa: E402
from app.cad_engine.interface import ValidatedSteelMember, generate_geometry  # noqa: E402
from app.cad_engine.placement import MemberPlacement, place_member_geometry  # noqa: E402
from app.drawing_generator.errors import DrawingValidationError  # noqa: E402
from app.drawing_generator.interface import (  # noqa: E402
    generate_fabrication_drawing_pdf,
    generate_placed_member_fabrication_drawing_pdf,
)
from tests.test_material_specification import _strip_per_save_metadata  # noqa: E402
from tests.test_real_world_multi_member_connection import (  # noqa: E402
    Page5SectionMatcher,
    _page5_journey,
)

FIXED_DATE = datetime.date(2026, 10, 17)
SECTION = Page5SectionMatcher.SECTIONS["310UB40"]
SOURCE_REFS = [{"page": 5, "drawing_id": "SELBY-C1136"}]


def _member(*, source_refs=SOURCE_REFS) -> ValidatedSteelMember:
    return ValidatedSteelMember(
        mark="005",
        section="310UB40",
        length_mm=5017,
        material="300",
        orientation=None,
        connection_refs=[],
        source_refs=list(source_refs),
        validation_status="extracted",
        section_properties=dict(SECTION),
    )


def _placed_member(quantity=3, *, source_refs=SOURCE_REFS) -> PlacedMember:
    member = _member(source_refs=source_refs)
    placement = MemberPlacement(x=100.0, y=200.0, z=300.0, rotation_z=30.0)
    placed = place_member_geometry(generate_geometry(member), placement)
    return PlacedMember(
        mark=member.mark, geometry=placed, placement=placement,
        validated_member=member, quantity=quantity,
    )


def _text(path) -> str:
    return "\n".join(page.extract_text() or "" for page in PdfReader(str(path)).pages)


# ======================================================================================
# 1. A reviewed connection member produces a readable single-part PDF.
# ======================================================================================
def test_a_reviewed_connection_member_produces_a_readable_single_part_pdf(tmp_path):
    journey = _page5_journey(tmp_path / "journey")
    assembly = journey.workflow.connection_records[0].pipeline.reviewed_assembly
    placed = next(member for member in assembly.members if member.mark == "005")

    output = tmp_path / "005.pdf"
    returned = generate_placed_member_fabrication_drawing_pdf(
        placed, output, revision="A", date=FIXED_DATE,
    )

    assert returned == output
    assert output.is_file()
    assert output.read_bytes().startswith(b"%PDF")

    text = _text(output)
    for needle in ("FAB-005", "STEELSPEC", "MARK", "005", "SECTION",
                   "310UB40", "LENGTH", "5017", "QTY"):
        assert needle in text, needle


# ======================================================================================
# 2. The sheet is drawn from local geometry, not the placed solid.
# ======================================================================================
def test_the_sheet_is_drawn_from_local_geometry_not_the_placed_solid(tmp_path):
    placed_member = _placed_member(quantity=3)

    through_helper = tmp_path / "helper.pdf"
    generate_placed_member_fabrication_drawing_pdf(
        placed_member, through_helper, date=FIXED_DATE,
    )

    direct_local = tmp_path / "local.pdf"
    generate_fabrication_drawing_pdf(
        generate_geometry(placed_member.validated_member), direct_local,
        quantity=3, material="300", revision="A", date=FIXED_DATE,
        section_properties=placed_member.validated_member.section_properties,
        source_references=("SELBY-C1136 page 5",),
    )

    # Identical to a sheet generated directly from the local solid …
    assert _strip_per_save_metadata(through_helper.read_bytes()) == \
        _strip_per_save_metadata(direct_local.read_bytes())

    # … and the project-space solid is a genuinely different drawing input (rotation/offset).
    direct_placed = tmp_path / "placed.pdf"
    generate_fabrication_drawing_pdf(
        placed_member.geometry, direct_placed,
        quantity=3, material="300", revision="A", date=FIXED_DATE,
        section_properties=placed_member.validated_member.section_properties,
    )
    assert _strip_per_save_metadata(through_helper.read_bytes()) != \
        _strip_per_save_metadata(direct_placed.read_bytes())


# ======================================================================================
# 3. Piece mark, section, material and quantity are used verbatim.
# ======================================================================================
def test_piece_mark_section_material_and_quantity_are_used_verbatim(tmp_path):
    output = tmp_path / "005-qty7.pdf"
    generate_placed_member_fabrication_drawing_pdf(
        _placed_member(quantity=7), output, date=FIXED_DATE,
    )
    text = _text(output)
    for needle in ("FAB-005", "MARK", "005", "SECTION", "310UB40",
                   "LENGTH", "5017", "QTY", "7", "MATERIAL", "300"):
        assert needle in text, needle


# ======================================================================================
# 4. Missing or invalid quantity cannot produce a fabrication-ready sheet.
# ======================================================================================
@pytest.mark.parametrize("quantity", [None, 0, -1, True, 1.5], ids=[
    "missing", "zero", "negative", "bool", "float",
])
def test_missing_or_invalid_quantity_cannot_produce_a_sheet(tmp_path, quantity):
    output = tmp_path / "invalid.pdf"
    with pytest.raises(DrawingValidationError):
        generate_placed_member_fabrication_drawing_pdf(
            _placed_member(quantity=quantity), output,
        )
    assert not output.exists()


# ======================================================================================
# 5. Source references rendered from the validated member; absence explicit.
# ======================================================================================
def test_source_references_are_rendered_in_the_title_block(tmp_path):
    output = tmp_path / "source.pdf"
    generate_placed_member_fabrication_drawing_pdf(
        _placed_member(), output, date=FIXED_DATE,
    )
    normalized = " ".join(_text(output).split())
    assert "SOURCE" in normalized
    assert "SELBY-C1136 page 5" in normalized


def test_multiple_source_references_are_deterministic(tmp_path):
    references = [
        {"page": 5, "drawing_id": "SELBY-C1136"},
        {"page": 6, "drawing_id": "SELBY-C1136"},
    ]
    output = tmp_path / "multi-source.pdf"
    generate_placed_member_fabrication_drawing_pdf(
        _placed_member(source_refs=references), output, date=FIXED_DATE,
    )
    normalized = " ".join(_text(output).split())
    first = normalized.index("SELBY-C1136 page 5")
    second = normalized.index("SELBY-C1136 page 6")
    assert first < second
    assert "SELBY-C1136 page 5; SELBY-C1136 page 6" in normalized


def test_missing_source_references_are_not_fabricated(tmp_path):
    output = tmp_path / "no-source.pdf"
    generate_placed_member_fabrication_drawing_pdf(
        _placed_member(source_refs=[]), output, date=FIXED_DATE,
    )
    normalized = " ".join(_text(output).split())
    assert "SOURCE" in normalized
    assert "NOT RECORDED" in normalized
    assert "SELBY-C1136" not in normalized


def test_a_direct_sheet_without_source_references_keeps_its_appearance(tmp_path):
    output = tmp_path / "direct.pdf"
    generate_fabrication_drawing_pdf(
        generate_geometry(_member()), output, quantity=3, material="300",
        date=FIXED_DATE, section_properties=SECTION,
    )
    normalized = " ".join(_text(output).split())
    assert "SOURCE" not in normalized
