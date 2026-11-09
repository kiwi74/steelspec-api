"""SELBY SHEET 005 — CONNECTION ASSEMBLY RELATIONSHIP PANELS (MILESTONE 12).

These tests prove the connection sheets now carry actual component outlines and hole
patterns for the source relationships, not merely labels:

  * A-A: PL008's plate/holes and the CL004 cleat's face/holes;
  * B-B: the PL018/PL032/PL025 plate stack with its widths, near/far labels and 82|83 split.

They also pin the evidence boundary: the cleat-to-plate attachment offset/orientation and
the through-thickness stack offsets are NOT dimensioned in the source and are explicitly
marked UNVERIFIED. Existing dimensions, hole counts, material rows and the part sheets are
unchanged; the panels are additive presentation/source evidence.
"""
from __future__ import annotations

import os
from io import BytesIO
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://selby-relationships.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "selby-relationships-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.drawing_generator import pdf_builder as pb  # noqa: E402
from app.drawing_generator import selby_005_relationships as rel  # noqa: E402
from tests.test_real_world_selby_sheet_005_complete import _build  # noqa: E402


@pytest.fixture(scope="module")
def sheet(tmp_path_factory):
    return _build(tmp_path_factory.mktemp("selby-relationships"))


def _connection_text(package, drawing_number: str) -> str:
    item = next(item for item in package.items
                if item.drawing_number == drawing_number)
    return " ".join(
        "\n".join(page.extract_text() or ""
                  for page in PdfReader(BytesIO(item.source_bytes)).pages).split())


def test_the_a_a_connection_sheet_represents_plate_and_cleat(sheet):
    text = _connection_text(sheet.package, "STEELSPEC-001")
    for needle in (
        "A-A", "ASSEMBLY RELATIONSHIP", "SOURCE-REFERENCE",
        "PL008 180 x 340 x 20", "4 x 22",
        "CL004 90 x 10EA x 165", "2 x 18",
        "PL008 85|170|85 / 45|90|45",
        "CL004 38|90|37 / 165; 2 x 18",
        "ATTACHMENT OFFSET", "NOT DIMENSIONED", "UNVERIFIED",
    ):
        assert needle in text, needle


def test_the_b_b_connection_sheet_represents_the_plate_stack(sheet):
    text = _connection_text(sheet.package, "STEELSPEC-002")
    for needle in (
        "B-B", "PLATE STACK", "SOURCE-REFERENCE",
        "PL032 FAR 165 x 10", "PL018 NEA 160 x 10", "PL025 FAR 81 x 10",
        "82|83",
        "PL018 2 x 18", "96|140|62 / 298", "31|129 / 160",
        "THROUGH-THICKNESS", "NOT DIMENSIONED", "UNVERIFIED",
    ):
        assert needle in text, needle


def test_existing_dimensions_holes_and_material_rows_are_unchanged(sheet):
    a_a = _connection_text(sheet.package, "STEELSPEC-001")
    for needle in ("PLATE: 180 × 340 × 20 mm", "HOLES: 4 × Ø22",
                   "PATTERN: 90 H × 170 V",
                   "005", "CL004", "PL008", "PL018", "PL025", "PL032",
                   "222.0"):
        assert needle in a_a, needle
    b_b = _connection_text(sheet.package, "STEELSPEC-002")
    for needle in ("PLATE: 160 × 298 × 10 mm", "HOLES: 2 × Ø18",
                   "PATTERN: 140 V", "96", "140", "62", "222.0"):
        assert needle in b_b, needle


def _draw_panel(panel, width=160.0, height=240.0) -> tuple[str, bytes]:
    buffer = BytesIO()
    c = pb.canvas.Canvas(buffer, pagesize=pb.PAGE_SIZE, invariant=1)
    panel(c, (10.0, 10.0), width, height)
    c.showPage()
    c.save()
    data = buffer.getvalue()
    text = " ".join(page.extract_text() or "" for page in PdfReader(BytesIO(data)).pages)
    return text, data


def test_the_panels_draw_geometry_not_only_labels():
    for panel, min_rects, min_curves, markers in (
        (rel.draw_view_aa_relationship, 3, 6,
         ("ASSEMBLY RELATIONSHIP", "PL008", "CL004", "4 x 22", "2 x 18", "UNVERIFIED")),
        (rel.draw_view_bb_relationship, 4, 2,
         ("PLATE STACK", "PL032", "PL018", "PL025", "NEA", "FAR", "82|83", "UNVERIFIED")),
    ):
        text, data = _draw_panel(panel)
        for marker in markers:
            assert marker in " ".join(text.split()), marker
        content = PdfReader(BytesIO(data)).pages[0].get_contents().get_data().decode("latin-1")
        rects = content.count(" re") + content.count("re\n")
        curves = content.count(" c") + content.count("c\n")
        lines = content.count(" l") + content.count("l\n")
        assert rects >= min_rects, (panel.__name__, "rectangles", rects)
        assert curves >= min_curves, (panel.__name__, "circles/curves", curves)
        assert lines > 0, (panel.__name__, "lines")


def test_the_unresolved_relationships_are_stated_not_invented():
    # The source does not dimension these; the panel data says so explicitly.
    assert any("NOT DIMENSIONED" in item for item in rel.A_A_RELATIONSHIP.unresolved)
    assert any("ATTACHMENT OFFSET" in item for item in rel.A_A_RELATIONSHIP.unresolved)
    assert any("THROUGH-THICKNESS" in item for item in rel.B_B_RELATIONSHIP.unresolved)
    assert any("NOT DIMENSIONED" in item for item in rel.B_B_RELATIONSHIP.unresolved)
    # The source-stated values are carried exactly.
    assert "2 x 18" in rel.A_A_RELATIONSHIP.holes[1]
    assert "38|90|37" in " ".join(rel.A_A_RELATIONSHIP.dimensions)
    assert "96|140|62" in " ".join(rel.B_B_RELATIONSHIP.dimensions)
    assert "82|83" in " ".join(rel.B_B_RELATIONSHIP.dimensions)
    assert rel.panel_for_view("VIEW A-A") is rel.draw_view_aa_relationship
    assert rel.panel_for_view("VIEW B-B") is rel.draw_view_bb_relationship
    assert rel.panel_for_view("VIEW C-C") is None


def test_an_oversized_relationship_panel_is_refused(tmp_path, monkeypatch):
    """A panel that does not fit the measured free area fails closed, never overlaps."""
    def oversized(canvas, origin, max_width, max_height):
        return max_width + 100.0, max_height + 100.0

    monkeypatch.setitem(rel._PANELS, "VIEW A-A", oversized)
    built = _build(tmp_path)
    assert built.package.status == "BLOCKED"
    errors = [record.dispatch_result.generation_error
              for record in built.workflow.connection_records
              if record.dispatch_result is not None]
    assert any("relationship panel" in (error or "") for error in errors), errors
