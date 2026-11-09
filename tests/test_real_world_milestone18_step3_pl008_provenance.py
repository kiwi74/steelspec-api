"""MILESTONE 18 — STEP 3: PL008 SOURCE PROVENANCE AND SOURCE-SUPPORTED COMPLETENESS.

The PL008 component detail now carries the source's structured identity (drawing id,
drawing number, revision, page), the exact verified source SHA-256 when the provenance
chain supplies it, and the part's OWN source-stated material-list mass/area. It does not
import general notes whose applicability to the individual part is unresolved, and it does
not import sheet 008's conflicting ALL HOLES Ø18 note.

The component sheet's source-notes band was moved below the hole-dimension chains; a
supplied notes block can no longer collide with them.
"""
from __future__ import annotations

import dataclasses
import os

os.environ.setdefault("SUPABASE_URL", "https://m18-step3.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m18-step3-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.accuracy.selby_sheet_005 import (  # noqa: E402
    SOURCE_DOCUMENT_SHA256,
    SOURCE_ISSUE_DATE,
    SOURCE_MATERIAL_LIST,
)
from app.cad_engine.connections import build_end_plate_with_holes  # noqa: E402
from app.drawing_generator import pdf_builder  # noqa: E402
from app.drawing_generator.errors import DrawingValidationError  # noqa: E402
from app.drawing_generator.interface import (  # noqa: E402
    generate_component_plate_detail_pdf,
)
from app.drawing_generator.material_list import CatalogueWeight  # noqa: E402
from tests.test_real_world_selby_sheet_005_complete import (  # noqa: E402
    _7as,
    _build,
)

PLATE_MARK = "PL008"
CONNECTION_ID = "CONN-SELBY-VIEW-AA"
SOURCE_IDENTITY = "SELBY-C1136 drawing 005 rev A page 5"


@pytest.fixture(scope="module")
def sheet(tmp_path_factory):
    return _build(tmp_path_factory.mktemp("m18-step3-selby"))


def _item(sheet, mark=PLATE_MARK):
    return next(
        item for item in sheet.package.items
        if item.artifact_kind == "SINGLE_PART" and item.piece_mark == mark)


def _text(sheet, mark=PLATE_MARK) -> str:
    item = _item(sheet, mark)
    return "\n".join(
        page.extract_text() or ""
        for page in PdfReader(
            str(sheet.package_dir / "drawings" / item.filename)).pages)


def _flat(text: str) -> str:
    return " ".join(text.split())


def _plate():
    return build_end_plate_with_holes(
        {"width": 340.0, "height": 180.0, "thickness": 20.0},
        {"diameter": 22.0, "quantity": 4,
         "horizontal_spacing": 170.0, "vertical_spacing": 90.0},
        PLATE_MARK,
    )


def _draw(tmp_path, name="PL008-component.pdf", **overrides):
    kwargs = dict(
        mark=PLATE_MARK, section="180X20FL", length_mm=340.0, quantity=1,
        material="300", revision="A", date=SOURCE_ISSUE_DATE,
    )
    kwargs.update(overrides)
    return generate_component_plate_detail_pdf(
        _plate(), tmp_path / name, **kwargs)


def _component_text(path) -> str:
    return "\n".join(p.extract_text() or "" for p in PdfReader(str(path)).pages)


def _source_material_row():
    return next(row for row in SOURCE_MATERIAL_LIST.rows if row.mark == PLATE_MARK)


# ======================================================================================
# 1. Structured source identity and exact hash.
# ======================================================================================
def test_pl008_component_detail_prints_structured_source_identity(sheet):
    text = _text(sheet)
    flat = _flat(text)
    assert SOURCE_IDENTITY in text
    assert "drawing 005" in flat
    assert "rev A" in flat
    assert "page 5" in flat
    assert "SOURCE SHA-256" in flat
    assert SOURCE_DOCUMENT_SHA256 in flat
    assert "SOURCE MASS 9.6 kg" in flat
    assert "SOURCE AREA 0.14 m²" in flat


def test_exact_hash_is_only_printed_when_supplied(tmp_path):
    with_hash = _draw(
        tmp_path, name="with-hash.pdf",
        source_refs=({"drawing_id": "SELBY-C1136", "drawing_number": "005",
                      "revision": "A", "page": 5,
                      "document_sha256": SOURCE_DOCUMENT_SHA256},))
    with_text = _flat(_component_text(with_hash))
    assert SOURCE_DOCUMENT_SHA256 in with_text
    assert "SOURCE SHA-256" in with_text

    without_hash = _draw(
        tmp_path, name="without-hash.pdf",
        source_refs=({"drawing_id": "SELBY-C1136", "drawing_number": "005",
                      "revision": "A", "page": 5},))
    without_text = _flat(_component_text(without_hash))
    assert SOURCE_IDENTITY in without_text
    assert SOURCE_DOCUMENT_SHA256 not in without_text
    assert "SOURCE SHA-256" not in without_text

    malformed = _draw(
        tmp_path, name="malformed-hash.pdf",
        source_refs=({"drawing_id": "SELBY-C1136", "page": 5,
                      "document_sha256": "not-a-hash"},))
    malformed_text = _flat(_component_text(malformed))
    assert "not-a-hash" not in malformed_text
    assert "SOURCE SHA-256" not in malformed_text


def test_missing_provenance_is_not_fabricated(tmp_path):
    produced = _draw(
        tmp_path, name="minimal-source.pdf",
        source_refs=({"drawing_id": "SELBY-C1136", "page": 5},))
    flat = _flat(_component_text(produced))
    assert "SELBY-C1136 page 5" in flat
    assert "drawing 005" not in flat
    assert "rev A" not in flat
    assert SOURCE_DOCUMENT_SHA256 not in flat
    assert "SOURCE MASS" not in flat and "SOURCE AREA" not in flat


# ======================================================================================
# 2. Source-stated material values are kept separate from the catalogue.
# ======================================================================================
def test_source_mass_and_area_are_source_stated_not_catalogue(tmp_path):
    row = _source_material_row()
    assert (row.source_weight_kg, row.area_m2) == (9.6, 0.14)
    fake_catalogue = CatalogueWeight(
        unit_weight_kg_per_m=1.0, total_weight_kg=99.9,
        section_resolution="EXACT")
    produced = _draw(
        tmp_path, name="source-material.pdf",
        source_material_row=dataclasses.replace(row, catalogue=fake_catalogue))
    flat = _flat(_component_text(produced))
    assert "SOURCE MASS 9.6 kg" in flat
    assert "SOURCE AREA 0.14 m²" in flat
    assert "99.9" not in flat


def test_a_source_material_row_for_another_mark_is_refused(tmp_path):
    row = dataclasses.replace(_source_material_row(), mark="PL018")
    with pytest.raises(DrawingValidationError, match="another mark"):
        _draw(tmp_path, name="wrong-mark.pdf", source_material_row=row)


# ======================================================================================
# 3. Geometry/chains are unchanged; notes layout is safe; unresolved notes stay out.
# ======================================================================================
def test_pl008_geometry_and_chains_are_unchanged(sheet):
    flat = _flat(_text(sheet))
    assert "PLATE: 180 × 340 × 20 mm" in flat
    assert "HOLES: 4 × Ø22" in flat
    assert "PATTERN: 90 H × 170 V" in flat
    for value in ("45", "85", "90", "170"):
        assert f" {value} " in flat


def test_supplied_notes_cannot_overlap_the_dimension_chain(tmp_path):
    box = _plate().BoundingBox()
    origin, _scale = pdf_builder._component_layout(box)
    chain_y = origin[1] - pdf_builder._DIM_LEVEL_SECONDARY_MM
    # The notes band starts BELOW the lowest hole-dimension chain.
    assert pdf_builder.COMPONENT_NOTES_ORIGIN_MM[1] < chain_y

    # With the maximum component title block (source identity/hash + source mass/area),
    # the notes band still ends above it.
    title_block_top = (
        pdf_builder.TITLE_BLOCK_ORIGIN_MM[1] + 9.0 + 6.5
        + (4.2 + 6.3) * 5)
    assert pdf_builder.COMPONENT_NOTES_BOTTOM_LIMIT_MM >= title_block_top

    notes = ("ALL WELDS 6 mm FWAR UNO", "TOTAL WEIGHT 222.0 kg.")
    produced = _draw(
        tmp_path, name="notes-safe.pdf", general_notes=notes,
        general_notes_source="SELBY-C1136 sheet 005 rev A, page 5, notes block")
    flat = _flat(_component_text(produced))
    assert "ALL WELDS 6 mm FWAR UNO" in flat
    assert "SOURCE: SELBY-C1136 sheet 005 rev A, page 5, notes block" in flat


def test_unresolved_note_applicability_is_not_silently_resolved(sheet):
    """The sheet-005 general notes are NOT passed to the PL008 part sheet: whether the
    assembly-wide note applies to this individual part is not established by the current
    model. They remain on the connection sheet only."""
    flat = _flat(_text(sheet))
    assert "ALL WELDS" not in flat
    assert "TOTAL WEIGHT" not in flat
    assert "STEEL GRADE 300 UNO" not in flat
    assert "GENERAL NOTES" not in flat


def test_sheet_008_all_holes_note_is_not_imported(sheet):
    flat = _flat(_text(sheet))
    assert "ALL HOLES" not in flat.upper()
    assert "Ø18" not in flat
    assert "18 mm" not in flat


# ======================================================================================
# 4. Ordinary behaviours remain intact.
# ======================================================================================
def test_ordinary_single_part_and_bare_component_detail_are_unchanged(sheet, tmp_path):
    cl004 = _flat(_text(sheet, "CL004"))
    assert "ELEVATION" in cl004 and "CROSS SECTION" in cl004
    assert "PLATE:" not in cl004 and "HOLES:" not in cl004
    # STAGE 51K5 — a reviewed single-part sheet now carries the server-recorded source
    # document identity. That is provenance, not a plate/hole detail; the M18 behaviour
    # (no plate/hole evidence on an ordinary member sheet) is unchanged.
    assert "SOURCE SHA-256" in cl004

    bare = _draw(tmp_path, name="bare.pdf")
    bare_flat = _flat(_component_text(bare))
    assert "SOURCE" not in bare_flat
    assert "SOURCE SHA-256" not in bare_flat
    assert "SOURCE MASS" not in bare_flat


def test_package_and_acceptance_remain_green(sheet):
    assert sheet.package.status == "READY"
    result = _7as(sheet)
    assert result.status == "ACCEPTED"
    assert result.summary.total_drawings == 8
    item = _item(sheet)
    assert item.connection_id == CONNECTION_ID
