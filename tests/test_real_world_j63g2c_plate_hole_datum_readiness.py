"""J63G2 (Stage 3A) — the plate hole datum READINESS gate and its PROJECTION.

WHAT THIS PROVES
================
`app.cad_engine.plate_hole_datum_readiness` decides whether a recorded datum decision may be
applied to a plate's SOURCE evidence, and projects that decision into a NEW source detail ONLY
when the source supports it. It fails closed on: an unavailable store (distinct from an empty
one), no decision, an unresolved/rejected governing decision, a tie, an unusable revision, a row
that does not hold together, a project/plate/axis mismatch, invalid evidence, a missing/foreign
source, an offset the source does not print, and a chain that does not close.

OFFLINE BY CONSTRUCTION: the module is pure — no database, no I/O, no CAD. A static check below
pins that it imports neither the client nor the geometry path.

THE FIXTURES ARE SYNTHETIC, AND SAY SO. The plate used for the mechanical cases is `PLT-TEST`;
its figures are TEST values, never PL028 engineering facts. The genuine PL028 source detail is
used ONLY in the final class, where the point is that the shipped evidence stays unresolved.
"""
from __future__ import annotations

import ast
import dataclasses
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://j63g2c.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "j63g2c-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.plate_hole_datum import PlateHoleDatumDecisionRead  # noqa: E402
from app.cad_engine.plate_hole_datum_readiness import (  # noqa: E402
    PLATE_HOLE_DATUM_REVIEW_REQUIRED,
    PLATE_HOLE_DATUM_SOURCE_MISSING,
    PLATE_HOLE_DATUM_SOURCE_UNSUPPORTED,
    PLATE_HOLE_DATUM_STORE_UNAVAILABLE,
    hole_datum_readiness,
    project_hole_datum_detail,
)
from app.cad_engine.plate_hole_detail import PlateHoleDetail, resolve_hole_placement  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
PROJECT = "0d05e86d-0000-4000-8000-000000000001"
OTHER_PROJECT = "0d05e86d-0000-4000-8000-0000000000ff"
PLATE = "PLT-TEST"
OTHER_PLATE = "PLT-OTHER"
AXIS = "LENGTH"


#: A SYNTHETIC source detail for the mechanical cases. Its figures are TEST values, never PL028
#: engineering facts: a 2-hole plate whose length chain prints 30 | 125 and whose width chain
#: 55 | 140 | 55, with 30 and 35 printed for the same length offset and no datum end stated.
def _source(**overrides) -> PlateHoleDetail:
    fields = dict(
        quantity=2, diameter_mm=18.0,
        chain_along_length_mm=(30.0, 125.0), chain_along_width_mm=(55.0, 140.0, 55.0),
        source_drawing="TEST drawing (synthetic)", source_page=1, source_note="TEST fixture",
        datum_origin=None, competing_dimensions_mm=(30.0, 35.0),
    )
    fields.update(overrides)
    return PlateHoleDetail(**fields)


#: A resolved SAME_DIMENSION governing row: START, offset 30 (one of the source's values).
def _row(**overrides) -> dict:
    row = dict(
        project_id=PROJECT, plate_mark=PLATE, chain_axis=AXIS, decision_kind="RESOLVED_HUMAN",
        rationale="read off the source's own detail", datum_end="START",
        datum_end_statement="the START edge of the length chain",
        dimension_interpretation="SAME_DIMENSION", governing_offset_mm=30.0,
        governing_chain_mm=[30.0, 125.0], evidence_document_id=None, evidence_page=None,
        review_revision=1,
    )
    row.update(overrides)
    return row


def _read(rows=(), *, store_read=True) -> PlateHoleDatumDecisionRead:
    return PlateHoleDatumDecisionRead(decisions=tuple(rows), store_read=store_read)


def _ready(rows, *, source=None, source_mark=PLATE, project=PROJECT, axis=AXIS):
    return hole_datum_readiness(
        PLATE, axis, _read(rows), project_id=project, source_mark=source_mark,
        source_detail=source if source is not None else _source())


def _blocked(rows, code, **kwargs):
    result = _ready(rows, **kwargs)
    assert result.ready is False
    assert code in result.blockers, result
    assert result.governing is None
    return result


# ======================================================================================
# 1. An unavailable store is NOT an empty history.
# ======================================================================================
class TestUnavailableVersusEmpty:
    def test_an_unavailable_store_is_its_own_blocker(self):
        result = hole_datum_readiness(PLATE, AXIS, _read(store_read=False))
        assert result.store_state == "UNAVAILABLE"
        assert result.blockers == (PLATE_HOLE_DATUM_STORE_UNAVAILABLE,)
        assert result.ready is False

    def test_an_empty_history_asks_for_a_review_not_a_store(self):
        result = hole_datum_readiness(PLATE, AXIS, _read(()))
        assert result.store_state == "READ"
        assert result.blockers == (PLATE_HOLE_DATUM_REVIEW_REQUIRED,)

    def test_the_two_states_are_distinct(self):
        unavailable = hole_datum_readiness(PLATE, AXIS, _read(store_read=False))
        empty = hole_datum_readiness(PLATE, AXIS, _read(()))
        assert unavailable.blockers != empty.blockers


# ======================================================================================
# 2. Governing selection — highest revision, kind-independent; ties and bad revisions fail closed.
# ======================================================================================
class TestGoverningSelection:
    def test_no_decision_requires_review(self):
        _blocked((), PLATE_HOLE_DATUM_REVIEW_REQUIRED)

    def test_a_newer_unresolved_supersedes_an_older_resolved(self):
        _blocked((_row(review_revision=1),
                  _row(review_revision=2, decision_kind="UNRESOLVED",
                       datum_end=None, datum_end_statement=None,
                       dimension_interpretation=None, governing_offset_mm=None,
                       governing_chain_mm=None)),
                 PLATE_HOLE_DATUM_REVIEW_REQUIRED)

    def test_a_newer_rejected_supersedes_an_older_resolved(self):
        _blocked((_row(review_revision=1),
                  _row(review_revision=2, decision_kind="REJECTED",
                       datum_end=None, datum_end_statement=None,
                       dimension_interpretation=None, governing_offset_mm=None,
                       governing_chain_mm=None)),
                 PLATE_HOLE_DATUM_REVIEW_REQUIRED)

    def test_a_newer_resolved_supersedes_an_older_unresolved(self):
        result = _ready((_row(review_revision=1, decision_kind="UNRESOLVED",
                              datum_end=None, datum_end_statement=None,
                              dimension_interpretation=None, governing_offset_mm=None,
                              governing_chain_mm=None),
                         _row(review_revision=2)))
        assert result.ready is True

    def test_a_tied_governing_revision_fails_closed(self):
        result = _blocked((_row(review_revision=2), _row(review_revision=2)),
                          PLATE_HOLE_DATUM_REVIEW_REQUIRED)
        assert "share revision" in result.note

    def test_rows_without_a_usable_revision_require_review(self):
        _blocked((_row(review_revision="x"), _row(review_revision=None)),
                 PLATE_HOLE_DATUM_REVIEW_REQUIRED)

    def test_a_row_without_a_revision_is_ignored_but_the_highest_with_one_governs(self):
        result = _ready((_row(review_revision=None), _row(review_revision=3)))
        assert result.ready is True


# ======================================================================================
# 3. A malformed governing row, and identity mismatches.
# ======================================================================================
class TestMalformedAndMismatch:
    def test_a_governing_row_that_fails_the_record_rules_requires_review(self):
        _blocked((_row(dimension_interpretation=None),), PLATE_HOLE_DATUM_REVIEW_REQUIRED)

    def test_a_governing_row_missing_a_required_key_requires_review(self):
        row = _row()
        del row["rationale"]
        _blocked((row,), PLATE_HOLE_DATUM_REVIEW_REQUIRED)

    def test_a_project_mismatch_requires_review(self):
        _blocked((_row(project_id=OTHER_PROJECT),), PLATE_HOLE_DATUM_REVIEW_REQUIRED)

    def test_a_plate_mismatch_requires_review(self):
        _blocked((_row(plate_mark=OTHER_PLATE),), PLATE_HOLE_DATUM_REVIEW_REQUIRED)

    def test_an_axis_mismatch_requires_review(self):
        _blocked((_row(chain_axis="WIDTH"),), PLATE_HOLE_DATUM_REVIEW_REQUIRED)

    def test_a_document_decision_without_its_document_requires_review(self):
        _blocked((_row(decision_kind="RESOLVED_DOCUMENT", evidence_document_id=None,
                       evidence_page=None),), PLATE_HOLE_DATUM_REVIEW_REQUIRED)


# ======================================================================================
# 4. The source — missing, foreign, or unsupportive.
# ======================================================================================
class TestTheSource:
    def test_a_missing_source_detail_is_reported_not_guessed(self):
        result = hole_datum_readiness(PLATE, AXIS, _read((_row(),)), project_id=PROJECT,
                                      source_mark=PLATE, source_detail=None)
        assert result.blockers == (PLATE_HOLE_DATUM_SOURCE_MISSING,)

    def test_a_source_bound_to_another_plate_is_refused(self):
        _blocked((_row(),), PLATE_HOLE_DATUM_SOURCE_MISSING, source_mark=OTHER_PLATE)

    def test_a_source_with_no_chain_on_this_axis_is_unsupported(self):
        _blocked((_row(),), PLATE_HOLE_DATUM_SOURCE_UNSUPPORTED,
                 source=_source(chain_along_length_mm=()))

    def test_a_source_end_the_decision_contradicts_is_unsupported(self):
        _blocked((_row(datum_end="END"),), PLATE_HOLE_DATUM_SOURCE_UNSUPPORTED,
                 source=_source(datum_origin="START"))

    def test_an_offset_the_source_does_not_print_is_unsupported(self):
        result = _blocked((_row(governing_offset_mm=33.0, governing_chain_mm=None),),
                          PLATE_HOLE_DATUM_SOURCE_UNSUPPORTED)
        assert "does not support it" in result.note

    def test_an_offset_the_source_prints_is_supported(self):
        assert _ready((_row(governing_offset_mm=35.0, governing_chain_mm=None),)).ready is True

    def test_an_offset_where_the_source_prints_no_competing_value_must_match_the_chain(self):
        assert _ready((_row(governing_offset_mm=30.0, governing_chain_mm=None),),
                      source=_source(competing_dimensions_mm=())).ready is True
        _blocked((_row(governing_offset_mm=35.0, governing_chain_mm=None),),
                 PLATE_HOLE_DATUM_SOURCE_UNSUPPORTED,
                 source=_source(competing_dimensions_mm=()))

    def test_a_governing_chain_that_does_not_close_is_unsupported(self):
        _blocked((_row(governing_offset_mm=30.0, governing_chain_mm=[30.0, 120.0]),),
                 PLATE_HOLE_DATUM_SOURCE_UNSUPPORTED)

    def test_a_governing_chain_of_the_wrong_shape_is_unsupported(self):
        _blocked((_row(governing_offset_mm=30.0, governing_chain_mm=[30.0]),),
                 PLATE_HOLE_DATUM_SOURCE_UNSUPPORTED)

    def test_a_reconciled_chain_that_closes_is_supported(self):
        result = _ready((_row(governing_offset_mm=35.0, governing_chain_mm=[35.0, 120.0]),))
        assert result.ready is True


# ======================================================================================
# 5. A ready projection — and what it preserves.
# ======================================================================================
class TestProjection:
    def test_a_resolved_decision_projects_the_datum_and_clears_the_conflict(self):
        source = _source()
        readiness = _ready((_row(),), source=source)
        projected = project_hole_datum_detail(source, readiness)
        assert projected.datum_origin == "START"
        assert projected.competing_dimensions_mm == ()
        assert projected is not source                       # a NEW value

    def test_the_projection_preserves_the_source_provenance_and_unrelated_fields(self):
        source = _source()
        projected = project_hole_datum_detail(source, _ready((_row(),), source=source))
        assert projected.quantity == source.quantity
        assert projected.diameter_mm == source.diameter_mm
        assert projected.chain_along_width_mm == source.chain_along_width_mm
        assert projected.source_drawing == source.source_drawing
        assert projected.source_page == source.source_page
        assert projected.source_note == source.source_note

    def test_the_projection_never_mutates_the_source(self):
        source = _source()
        project_hole_datum_detail(source, _ready((_row(),), source=source))
        assert source.datum_origin is None and source.competing_dimensions_mm == (30.0, 35.0)

    def test_a_stated_governing_chain_replaces_the_source_chain_on_its_axis(self):
        source = _source()
        projected = project_hole_datum_detail(
            source, _ready((_row(governing_offset_mm=35.0, governing_chain_mm=[35.0, 120.0]),),
                           source=source))
        assert projected.chain_along_length_mm == (35.0, 120.0)
        assert projected.chain_along_width_mm == source.chain_along_width_mm

    def test_a_not_ready_readiness_projects_nothing(self):
        source = _source()
        for readiness in (hole_datum_readiness(PLATE, AXIS, _read(store_read=False)),
                          hole_datum_readiness(PLATE, AXIS, _read(()))):
            assert project_hole_datum_detail(source, readiness) is source

    def test_a_resolved_decision_reports_its_provenance(self):
        assert _ready((_row(),)).provenance == "HUMAN_SUPPLEMENTED"


# ======================================================================================
# 6. The module is PURE — no database, no I/O, no geometry.
# ======================================================================================
class TestTheModuleIsPure:
    def test_the_module_reaches_no_client_and_calls_no_geometry(self):
        """Read against the CODE, not the prose: the module's docstring names `resolve_hole_placement`
        to say it does NOT reach for it, exactly as the J22 store pins its own imports."""
        tree = ast.parse((REPO / "app" / "cad_engine"
                          / "plate_hole_datum_readiness.py").read_text(encoding="utf-8"))
        imports: set[str] = set()
        used: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports |= {alias.name for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.add(node.module)
            elif isinstance(node, ast.Name):
                used.add(node.id)
            elif isinstance(node, ast.Attribute):
                used.add(node.attr)
        for module in imports:
            assert not module.startswith("cadquery"), module
            assert not module.startswith("app.supabase_client"), module
            assert module not in ("requests", "httpx"), module
        for name in ("resolve_hole_placement", "generate_geometry", "build_plate_with_hole_centres"):
            assert name not in used, name

    def test_the_readiness_carries_no_coordinate(self):
        result = _ready((_row(),))
        assert not hasattr(result, "centres")
        assert dataclasses.fields(result)                          # it is plain data


# ======================================================================================
# 7. PL028 — the shipped evidence stays UNRESOLVED, with no decision and with one.
# ======================================================================================
PL028_SOURCE = PlateHoleDetail(
    quantity=2, diameter_mm=18.0, chain_along_length_mm=(30.0, 125.0),
    chain_along_width_mm=(55.0, 140.0, 55.0), source_drawing="Selby Square C1136",
    source_page=1, source_note="Selby Square C1136 sheet 001, PL028 plate detail",
    datum_origin=None, competing_dimensions_mm=(30.0, 35.0),
)


class TestPL028StaysUnresolved:
    def test_with_no_decision_the_pl028_source_is_projected_unchanged_and_still_unresolved(self):
        readiness = hole_datum_readiness("PL028", "LENGTH", _read(()), project_id=PROJECT,
                                         source_mark="PL028", source_detail=PL028_SOURCE)
        assert readiness.ready is False
        projected = project_hole_datum_detail(PL028_SOURCE, readiness)
        assert projected is PL028_SOURCE
        placement = resolve_hole_placement(projected, plate_along_length_mm=155.0,
                                            plate_along_width_mm=250.0)
        assert placement.resolved is False and placement.centres == ()

    def test_an_unresolved_pl028_decision_projects_nothing(self):
        readiness = hole_datum_readiness(
            "PL028", "LENGTH",
            _read((_row(plate_mark="PL028", decision_kind="UNRESOLVED", datum_end=None,
                        datum_end_statement=None, dimension_interpretation=None,
                        governing_offset_mm=None, governing_chain_mm=None),)),
            project_id=PROJECT, source_mark="PL028", source_detail=PL028_SOURCE)
        assert readiness.ready is False
        assert project_hole_datum_detail(PL028_SOURCE, readiness) is PL028_SOURCE

    def test_a_hypothetical_resolved_decision_is_the_only_thing_that_would_place_the_holes(self):
        """NOT an engineering fact: a hypothetical decision, labelled as a test, shows what the
        projection DOES — and that nothing else here would place a hole. It is never PL028 data."""
        readiness = hole_datum_readiness(
            "PL028", "LENGTH",
            _read((_row(plate_mark="PL028"),)),        # a test decision, not a recorded one
            project_id=PROJECT, source_mark="PL028", source_detail=PL028_SOURCE)
        assert readiness.ready is True
        projected = project_hole_datum_detail(PL028_SOURCE, readiness)
        assert projected.datum_origin == "START" and projected.competing_dimensions_mm == ()
        # The projection produces the SOURCE VALUE; only resolve_hole_placement builds centres.
        placement = resolve_hole_placement(projected, plate_along_length_mm=155.0,
                                            plate_along_width_mm=250.0)
        assert placement.resolved is True
        assert placement.centres == ((30.0, 55.0), (30.0, 195.0))
        # ...and the resolver is the caller's, untouched by this module.
        assert PL028_SOURCE.datum_origin is None and PL028_SOURCE.competing_dimensions_mm == (30.0, 35.0)


# ======================================================================================
# 8. Input guards.
# ======================================================================================
class TestInputGuards:
    @pytest.mark.parametrize("axis", ["AXIS", "length", "", None])
    def test_an_unknown_chain_axis_is_refused(self, axis):
        with pytest.raises(ValueError):
            hole_datum_readiness(PLATE, axis, _read((_row(),)))

    @pytest.mark.parametrize("plate", ["", "   ", None])
    def test_a_blank_plate_mark_is_refused(self, plate):
        with pytest.raises(ValueError):
            hole_datum_readiness(plate, AXIS, _read((_row(),)))
