"""J63G2 (Stage 3B) — the SOURCE-BINDING boundary: is `source_mark` proven, or merely claimed?

WHAT THIS PINS
==============
Stage 3A's readiness takes the plate a source detail is FOR as an explicit `source_mark`, because
`PlateHoleDetail` carries no plate identity. These tests record WHAT THAT MEANS, as executable
fact:

  * the check that DOES exist — a `source_mark` that is not the requested plate is refused;
  * the check that does NOT — nothing authenticates the detail's own drawing or page, so a caller
    that supplies a matching mark with another source's detail is ACCEPTED;
  * and that NO persisted/production record supplies a `PlateHoleDetail` at all: the only
    constructor outside the type's own module is the local demo's hard-coded constant.

They are a GAP RECORD, not a binding. They assert the ABSENCE of an authoritative source-to-plate
evidence path, so that adding a real one would redden them and force review. They invent no
evidence and encode no engineering fact.
"""
from __future__ import annotations

import ast
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://j63g2d.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "j63g2d-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.plate_hole_datum import PlateHoleDatumDecisionRead  # noqa: E402
from app.cad_engine.plate_hole_datum_readiness import (  # noqa: E402
    PLATE_HOLE_DATUM_SOURCE_MISSING,
    hole_datum_readiness,
    project_hole_datum_detail,
)
from app.cad_engine.plate_hole_detail import PlateHoleDetail  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
PROJECT = "00000000-0000-4000-8000-000000000001"
PLATE = "PLAUX"                          # a SYNTHETIC mark, never PL028


def _detail(*, drawing: str, page: int) -> PlateHoleDetail:
    """A SYNTHETIC source detail, whose drawing and page the test names. TEST values, not facts."""
    return PlateHoleDetail(
        quantity=2, diameter_mm=18.0, chain_along_length_mm=(30.0, 125.0),
        chain_along_width_mm=(55.0, 140.0, 55.0), source_drawing=drawing, source_page=page,
        source_note="TEST fixture", datum_origin=None, competing_dimensions_mm=(30.0, 35.0))


def _read_row() -> PlateHoleDatumDecisionRead:
    row = dict(project_id=PROJECT, plate_mark=PLATE, chain_axis="LENGTH",
               decision_kind="RESOLVED_HUMAN", rationale="a test decision", datum_end="START",
               datum_end_statement="the START edge", dimension_interpretation="SAME_DIMENSION",
               governing_offset_mm=30.0, governing_chain_mm=[30.0, 125.0], review_revision=1)
    return PlateHoleDatumDecisionRead(decisions=(row,), store_read=True)


# ======================================================================================
# 1. `source_mark` is a CALLER'S CLAIM — the readiness checks it equals the plate and nothing more.
# ======================================================================================
class TestTheSourceMarkIsAClaimNotAProof:
    def test_a_matching_mark_is_accepted_even_when_the_detail_names_another_drawing_and_page(self):
        """The false-match surface, as executable fact: the readiness never looks at
        `source_drawing`/`source_page`, so a caller can bind ANOTHER source's detail to this plate
        by asserting the mark. This is the gap Stage 3B exists to name."""
        other = _detail(drawing="SOME OTHER DRAWING, PAGE 99", page=99)
        readiness = hole_datum_readiness(
            PLATE, "LENGTH", _read_row(), project_id=PROJECT, source_mark=PLATE, source_detail=other)
        assert readiness.ready is True                    # nothing checked the drawing or the page
        projected = project_hole_datum_detail(other, readiness)
        assert projected.source_drawing == "SOME OTHER DRAWING, PAGE 99"
        assert projected.source_page == 99                # provenance carried, not authenticated

    def test_a_source_mark_that_is_not_the_requested_plate_is_the_one_check_that_exists(self):
        readiness = hole_datum_readiness(
            PLATE, "LENGTH", _read_row(), project_id=PROJECT, source_mark="SOME-OTHER-MARK",
            source_detail=_detail(drawing="TEST drawing", page=1))
        assert readiness.ready is False
        assert readiness.blockers == (PLATE_HOLE_DATUM_SOURCE_MISSING,)

    def test_a_missing_source_mark_is_refused(self):
        for source_mark in (None, "", "   "):
            readiness = hole_datum_readiness(
                PLATE, "LENGTH", _read_row(), project_id=PROJECT, source_mark=source_mark,
                source_detail=_detail(drawing="TEST drawing", page=1))
            assert readiness.blockers == (PLATE_HOLE_DATUM_SOURCE_MISSING,)


# ======================================================================================
# 2. NO persisted production record supplies a `PlateHoleDetail` — the evidence path is a GAP.
# ======================================================================================
class TestNoPersistedSourceSuppliesAPlateHoleDetail:
    def test_only_source_evidence_or_the_local_demo_constructs_a_plate_hole_detail(self):
        """A `PlateHoleDetail` is still built by no REPOSITORY, reader or persistence step.

        Three constructors under `app/` are legitimate source evidence and nothing more: the
        local demo's hard-coded PL028 constant, and the page-specific Selby evidence for
        pages 17 and 27 (`app/accuracy/selby_sheet_017.py`, `app/accuracy/selby_sheet_027.py`).
        Each transcribes ONE named drawing and page and carries no `project_id`, `document_id`
        or persisted plate identity — they bind no project record, and nothing in
        `engineering_data`, the pipeline or the repositories constructs one. The Stage 3B/3D
        gap (no persisted production record supplies a detail that can be bound to a
        project/plate identity) is therefore unchanged."""
        naming = sorted(
            str(path.relative_to(REPO)) for path in (REPO / "app").rglob("*.py")
            if "PlateHoleDetail(" in path.read_text(encoding="utf-8"))
        assert naming == [
            "app/accuracy/selby_sheet_017.py",
            "app/accuracy/selby_sheet_027.py",
            "app/local_demo/app.py",
        ], naming
        # The guard's own intent, stated independently of the list: no persistence/ingest
        # module may become a constructor.
        assert not any(
            name.startswith(("app/engineering_data/", "app/drawing_reading/"))
            for name in naming
        ), naming

    def test_the_readiness_module_reads_no_persisted_table(self):
        """The readiness/projection layer has no database dependency, so it cannot itself establish
        the binding — the gap is not closed downstream of the decision store."""
        tree = ast.parse((REPO / "app" / "cad_engine"
                          / "plate_hole_datum_readiness.py").read_text(encoding="utf-8"))
        imports: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                imports.add(node.module)
            elif isinstance(node, ast.Import):
                imports |= {alias.name for alias in node.names}
        assert not any(module.startswith("app.engineering_data")
                       or module.startswith("app.supabase_client") for module in imports), imports
