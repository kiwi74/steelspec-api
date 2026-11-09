"""M6 — MULTI-PLATE COMPONENT COVERAGE ON REAL SELBY SHEET 005 EVIDENCE.

WHAT THIS PROVES
================
Selby C1136 sheet 005 Rev A, page 5, VIEW B-B is the one genuinely multi-component
connection in the captured corpus. Its own audited material list states three SEPARATE
fabricated plate components, each with a mark, section and source-stated length:

    PL018  160X10PL  length 298  qty 1   (the connection plate; 2 x 18 holes)
    PL032  165X10PL  length 304  qty 1   (no hole evidence stated)
    PL025   81X10PL  length  80  qty 1   (no hole evidence stated; source shows a 45° cut)

Source: app/accuracy/selby_sheet_005.py:95-108 (material rows), :176-221 (connection
members/plate/holes), :296-326 (SECTION C-C). The through-thickness stack offsets are
explicitly NOT DIMENSIONED IN SOURCE (app/drawing_generator/selby_005_relationships.py),
so this capability does NOT place, stack or transform the plates. It only:

  * draws EACH explicitly routed plate component from ITS OWN section width/thickness and
    source-stated length — never from the single connection-plate solid;
  * gives each component a CONNECTION-SCOPED identity `(connection_id, piece_mark)`;
  * prints the reviewed hole pattern ONLY for the hole-bearing connection plate;
  * draws an additional plate with NO holes and an explicit INCOMPLETE statement, and
    refuses any hole/pattern evidence on it (a plate never borrows another plate's holes);
  * adds a `plate_bom` to the reviewed package manifest with dimensions, quantity and the
    exact hole disposition;
  * fails closed on a duplicate part request, a non-plate member routed to the plate path,
    and a plate with no readable PLATE dimensions.

PROOF KIND: real captured page-5 evidence and the existing end-to-end Selby package build.
The reviewer-supplied member placements are the same fixture the existing Selby suite uses;
this file makes no claim that the plate stack is dimensioned. No database, Storage,
migration or network is touched, and engineering approval / fabrication readiness remain
FALSE.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from pypdf import PdfReader

import tests.test_real_world_selby_sheet_005_complete as selby
from app.production_review_resolution import (
    INPUT_REFUSED_SINGLE_PART_MEMBER_MARKS,
    ResolutionInputRefused,
    parse_resolution_request,
)

B_B_CONNECTION = "CONN-SELBY-VIEW-BB"
A_A_CONNECTION = "CONN-SELBY-VIEW-AA"


def _text(path: Path) -> str:
    return " ".join(
        "\n".join(page.extract_text() or "" for page in PdfReader(str(path)).pages).split())


def _build(root: Path, *, extra_routes: dict[str, str] | None = None):
    """The real page-5 package, with the named members explicitly routed as plates."""
    saved = selby._MEMBER_ROWS
    rows = copy.deepcopy(saved)
    for mark, detail in (extra_routes or {
            "PL032": "PLATE_COMPONENT", "PL025": "PLATE_COMPONENT"}).items():
        rows[mark]["single_part_detail"] = detail
    selby._MEMBER_ROWS = rows
    try:
        return selby._build(root)
    finally:
        selby._MEMBER_ROWS = saved


def _part_items(package, connection_id: str):
    return {
        item.piece_mark: item
        for item in package.items
        if item.artifact_kind == "SINGLE_PART"
        and item.connection_id == connection_id
    }


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    return _build(tmp_path_factory.mktemp("m6-multi-plate"))


# ======================================================================================
# 1. All three plate components are drawn, verified and scheduled.
# ======================================================================================
def test_all_three_plate_components_are_drawn_and_verified(built):
    assert built.package.status == "READY"
    assert built.acceptance.status == "ACCEPTED"
    parts = _part_items(built.package, B_B_CONNECTION)
    assert set(parts) == {"005", "PL018", "PL032", "PL025"}
    for mark in ("PL018", "PL032", "PL025"):
        assert parts[mark].verification_status == "VERIFIED", mark
        assert Path(built.package_dir / "drawings" / parts[mark].filename).exists()


def test_the_hole_bearing_connection_plate_keeps_its_measured_holes(built):
    parts = _part_items(built.package, B_B_CONNECTION)
    text = _text(Path(built.package_dir / "drawings" / parts["PL018"].filename))
    assert "PLATE: 160 × 298 × 10 mm" in text
    assert "HOLES: 2 × Ø18" in text
    assert "PATTERN:" in text
    assert "HOLE EVIDENCE NOT STATED" not in text


def test_an_additional_plate_is_outline_only_and_never_borrows_holes(built):
    parts = _part_items(built.package, B_B_CONNECTION)
    for mark, expected in (
            ("PL032", "PLATE: 165 × 304 × 10 mm"),
            ("PL025", "PLATE: 81 × 80 × 10 mm")):
        text = _text(Path(built.package_dir / "drawings" / parts[mark].filename))
        assert expected in text, (mark, expected)
        # The incomplete state is explicit and the hole pattern is withheld.
        assert "HOLE EVIDENCE NOT STATED FOR THIS PLATE — OUTLINE ONLY" in text, mark
        assert "SOURCE OUTLINE FEATURES NOT MODELLED (e.g. chamfers)" in text, mark
        assert "INCOMPLETE — HOLES NOT DRAWN; HUMAN REVIEW REQUIRED" in text, mark
        assert "HOLES:" not in text, mark
        assert "PATTERN:" not in text, mark
        assert "2 × Ø18" not in text, mark


def test_the_manifest_plate_bom_is_connection_scoped_and_complete(built):
    manifest = json.loads(Path(built.package.manifest_path).read_text())
    assert "plate_bom" in manifest
    rows = {(row["connection_id"], row["piece_mark"]): row
            for row in manifest["plate_bom"]["rows"]}
    assert set(rows) == {
        (A_A_CONNECTION, "PL008"),
        (B_B_CONNECTION, "PL018"),
        (B_B_CONNECTION, "PL032"),
        (B_B_CONNECTION, "PL025"),
    }
    assert rows[(B_B_CONNECTION, "PL018")]["plate_dimensions_mm"] == [160.0, 298.0, 10.0]
    assert rows[(B_B_CONNECTION, "PL018")]["hole_evidence"] == "REVIEWED HOLES"
    assert rows[(B_B_CONNECTION, "PL018")]["quantity"] == 1
    for mark, dims in (
            ("PL032", [165.0, 304.0, 10.0]),
            ("PL025", [81.0, 80.0, 10.0])):
        row = rows[(B_B_CONNECTION, mark)]
        assert row["plate_dimensions_mm"] == dims
        assert row["hole_evidence"] == "NOT STATED — OUTLINE ONLY"
        assert row["quantity"] == 1
        assert row["verification_status"] == "VERIFIED"
        assert row["section"]
    assert manifest["readiness"]["engineering_approved"] is False
    assert manifest["readiness"]["fabrication_ready"] is False
    assert "not globally unique" in manifest["plate_bom"]["statement"]


def test_no_plate_disappears_or_duplicates(built):
    rows = json.loads(Path(built.package.manifest_path).read_text())["plate_bom"]["rows"]
    keys = [(row["connection_id"], row["piece_mark"]) for row in rows]
    assert len(keys) == len(set(keys))
    for mark in ("PL018", "PL032", "PL025"):
        assert (B_B_CONNECTION, mark) in keys


# ======================================================================================
# 2. Fail-closed negative proofs.
# ======================================================================================
def test_a_duplicate_part_request_is_refused_not_collapsed():
    with pytest.raises(ResolutionInputRefused) as refused:
        parse_resolution_request({
            "expected_revision": 0,
            "resolutions": [{
                "task_id": "task-1", "task_type": "COMPLETE_REVIEW",
                "answer_type": "APPROVE_REVIEW", "answer": True,
            }],
            "single_part_member_marks": ["PL032", "PL032"],
        })
    assert refused.value.code == INPUT_REFUSED_SINGLE_PART_MEMBER_MARKS
    assert "repeats" in str(refused.value)


def test_a_non_plate_member_cannot_be_forced_onto_the_plate_path(tmp_path):
    built = _build(tmp_path / "misrouted", extra_routes={"005": "PLATE_COMPONENT"})
    connection = next(
        state for state in built.workflow.connections
        if state.connection_id == B_B_CONNECTION)
    assert connection.output_status == "GENERATION_FAILED"
    record = next(
        record for record, state in zip(
            built.workflow.connection_records, built.workflow.connections)
        if state.connection_id == B_B_CONNECTION)
    error = record.dispatch_result.generation_error
    assert error is not None
    assert "not a plate family" in error


def test_the_bom_rows_are_derived_from_packaged_artifacts(built):
    """No caller supplies a BOM row; each row is the packaged sheet's own evidence."""
    from app.cad_engine import fabrication_package as fp

    rows = fp._plate_bom_rows(built.package.items)
    for row in rows:
        # Every row has a connection-scoped identity, explicit dimensions and a
        # verification status that came from the packaged artifact.
        assert row["connection_id"]
        assert row["piece_mark"]
        assert row["plate_dimensions_mm"] is not None
        assert row["verification_status"] == "VERIFIED"
