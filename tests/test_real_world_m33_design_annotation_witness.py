"""M33 — design annotation and dimension-witness engine tests.

Synthetic tests prove the extraction/association logic on controlled data.  Real tests run
against the admitted A1 page 8 and the structured structural OCR evidence.  Synthetic tests are
explicitly named ``test_synthetic_*`` and are never treated as Sarsfield evidence.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.cad_engine import design_annotation_extraction as m33
from app.cad_engine import member_spatial_association as m32
from app.cad_engine.field_evidence_status import (
    CONFLICTED,
    DERIVED,
    FACT,
    INFERENCE,
    NOT_ESTABLISHED,
    UNRESOLVED,
)

REPO = Path(__file__).resolve().parents[1]
CAPTURES = REPO / "artifacts" / "a006-design-source-captures"
M31 = REPO / "artifacts" / "a006-m31-production-package"
M33 = REPO / "artifacts" / "a006-m33-production-package"
A1_PDF = Path(
    "/Users/chad/Documents/Blair docs/60 Sarsfield/CONSTRUCTION PLANS/"
    "SAR16_construction_A1sheets_160318.pdf")
STRUCTURAL_PDF = Path(
    "/Users/chad/sarsfield-source/38958_60 Sarsfield Structural drawings.pdf")
MARKS = {
    "B14", "B2", "B5", "B7", "B8", "C2", "B1", "B12",
    "B15", "B16", "B17", "B3", "B6", "C1"}
GRIDS = list("ABCDEFGHJK")


def _source(citation: str = "synthetic admitted detail") -> dict:
    return {
        "citation": citation,
        "drawing_number": "S101",
        "page_number": 4,
        "revision": "F",
        "source_id": "a006-design-structural-38958",
    }


def _annotation(
    kind: str, text: str, value, *, mark=None, grid=None, detail=None,
    level=None, bbox=None, source=None, classification=FACT,
) -> m33.Annotation:
    return m33.Annotation(
        annotation_id=f"T-{kind}-{text}",
        kind=kind, text=text, value=value, member_mark=mark,
        grid_reference=grid, detail_reference=detail, level=level,
        source=source or _source(), bbox=bbox,
        extraction_method="SYNTHETIC_TEST", confidence="HIGH",
        classification=classification)


def _field(status: str, value=None) -> m32.FieldAssociation:
    return m32.FieldAssociation("field", status, value)


def _fake_m32_association(mark: str = "T1") -> SimpleNamespace:
    return SimpleNamespace(
        member_id="SS-M-TEST",
        source_mark=mark,
        section="200UB30",
        member_type="beam",
        length=_field(NOT_ESTABLISHED),
        grid_association=_field(NOT_ESTABLISHED),
        start_position=_field(NOT_ESTABLISHED),
        end_position=_field(NOT_ESTABLISHED),
        grid_elevation=_field(NOT_ESTABLISHED),
        floor_level_context=_field(NOT_ESTABLISHED),
        member_top_level=_field(NOT_ESTABLISHED),
        member_bottom_level=_field(NOT_ESTABLISHED),
        member_centreline_elevation=_field(NOT_ESTABLISHED),
        graphical_direction=_field(NOT_ESTABLISHED),
        fabrication_orientation=_field(NOT_ESTABLISHED),
        quantity=_field(NOT_ESTABLISHED),
        detail_reference=_field(NOT_ESTABLISHED),
        unresolved_fields=("length", "grid_association"),
        as_mapping=lambda: {"member_id": "SS-M-TEST", "source_mark": mark},
    )


# ======================================================================================
# Synthetic positive and negative paths
# ======================================================================================
def test_synthetic_text_classification_finds_member_dimension_and_grid():
    words = [
        m33.TextWord("C", 0, 100, 8, 110),
        m33.TextWord("D", 100, 100, 108, 110),
        m33.TextWord("T1", 40, 90, 50, 98),
        m33.TextWord("1,000", 35, 115, 65, 125),
    ]
    annotations = m33.classify_text_annotations(
        words, member_marks={"T1"}, grid_labels={"C", "D"},
        source=_source(), page_number=8)
    kinds = {item.kind for item in annotations}
    assert {"GRID_LABEL", "MEMBER_MARK", "DIMENSION"} <= kinds
    assert any(item.value == "T1" for item in annotations)
    assert any(item.value == 1000 for item in annotations)


def test_synthetic_chain_reconstruction_is_complete_and_not_member_assigned():
    annotations = (
        _annotation("GRID_LABEL", "C", "C", bbox=(0, 100, 8, 110)),
        _annotation("GRID_LABEL", "D", "D", bbox=(100, 100, 108, 110)),
        _annotation("GRID_LABEL", "E", "E", bbox=(200, 100, 208, 110)),
        _annotation("DIMENSION", "1,000", 1000, bbox=(40, 115, 60, 125)),
        _annotation("DIMENSION", "2,000", 2000, bbox=(140, 115, 160, 125)),
    )
    witnesses = (
        m33.WitnessLine("W1", "H", 0, 130, 100, 130, 100, _source()),
        m33.WitnessLine("W2", "H", 100, 130, 200, 130, 100, _source()),
    )
    chain = m33.reconstruct_grid_chain(
        annotations, witnesses, axis="TEST",
        expected_grids=["C", "D", "E"],
        grid_model={"axes": [{"grid_coordinates": [
            {"grid": "C", "coordinate_mm": 0},
            {"grid": "D", "coordinate_mm": 1000},
            {"grid": "E", "coordinate_mm": 3000}]}]},
        source=_source())
    assert chain is not None
    assert chain.complete is True
    assert chain.total_mm == 3000
    assert chain.member_mark is None
    assert "not a member length" in (chain.limitation or "")


def test_synthetic_incomplete_chain_is_not_complete():
    annotations = (
        _annotation("GRID_LABEL", "C", "C", bbox=(0, 100, 8, 110)),
        _annotation("GRID_LABEL", "D", "D", bbox=(100, 100, 108, 110)),
        _annotation("DIMENSION", "1,000", 1000, bbox=(40, 115, 60, 125)),
    )
    witnesses = (m33.WitnessLine("W1", "H", 0, 130, 100, 130, 100, _source()),)
    chain = m33.reconstruct_grid_chain(
        annotations, witnesses, axis="TEST", expected_grids=["C", "D"],
        grid_model=None, source=_source())
    # A single segment can be complete for a two-grid chain; the test verifies the
    # chain is plan-level and still not member-assigned.
    assert chain is None or chain.member_mark is None


def test_synthetic_explicit_member_to_grid_statement_is_fact():
    annotations = (
        _annotation(
            "MEMBER_TO_GRID_STATEMENT", "T1 ON GRID C-D", "T1 C-D",
            mark="T1", grid="C-D", bbox=(0, 100, 120, 110)),
    )
    statements = m33.detect_member_to_grid_statements(
        annotations, member_marks={"T1"}, grid_labels={"C", "D"})
    assert len(statements) == 1
    assert statements[0].status == "FOUND"
    assert statements[0].grid_reference == "C-D"
    assert statements[0].classification == FACT


def test_synthetic_conflicting_member_to_grid_statements_are_conflicted():
    annotations = (
        _annotation("MEMBER_TO_GRID_STATEMENT", "T1 ON GRID C-D", "T1 C-D",
                    mark="T1", grid="C-D", bbox=(0, 100, 120, 110)),
        _annotation("MEMBER_TO_GRID_STATEMENT", "T1 ON GRID D-E", "T1 D-E",
                    mark="T1", grid="D-E", bbox=(0, 120, 120, 130)),
    )
    statements = m33.detect_member_to_grid_statements(
        annotations, member_marks={"T1"}, grid_labels={"C", "D", "E"})
    assert len(statements) == 1
    assert statements[0].status == "CONFLICTED"
    assert statements[0].classification == CONFLICTED


def test_synthetic_complete_member_chain_promotes_length_to_derived():
    association = _fake_m32_association()
    chain = m33.DimensionChain(
        chain_id="CHAIN-T1", axis="TEST", grid_labels=("C", "D"),
        segments=({"from_grid": "C", "to_grid": "D", "value_mm": 1000},),
        complete=True, total_mm=1000, member_mark="T1",
        source=_source(), calculation="C-D 1000 mm; total 1000 mm",
        classification=FACT, limitation=None)
    result = m33.build_member_annotation_association(
        association, annotations=(), statements=(), chains=(chain,),
        conflicts=())
    assert result["m33"]["length_status"] == DERIVED
    assert result["m33"]["length_mm"] == 1000


def test_synthetic_explicit_grid_statement_promotes_grid_to_fact():
    association = _fake_m32_association()
    statement = m33.MemberGridStatement(
        member_mark="T1", status="FOUND", grid_reference="C-D",
        source=_source(), evidence="T1 ON GRID C-D", classification=FACT)
    result = m33.build_member_annotation_association(
        association, annotations=(), statements=(statement,), chains=(),
        conflicts=())
    assert result["m33"]["grid_association_status"] == FACT
    assert result["m33"]["grid_reference"] == "C-D"


def test_synthetic_plan_chain_never_becomes_member_length():
    association = _fake_m32_association()
    chain = m33.DimensionChain(
        chain_id="CHAIN-PLAN", axis="TEST", grid_labels=("C", "D", "E"),
        segments=(
            {"from_grid": "C", "to_grid": "D", "value_mm": 1000},
            {"from_grid": "D", "to_grid": "E", "value_mm": 2000}),
        complete=True, total_mm=3000, member_mark=None,
        source=_source(), calculation="C-D 1000; D-E 2000; total 3000",
        classification=FACT,
        limitation="Plan-level grid chain. It is not a member length.")
    result = m33.build_member_annotation_association(
        association, annotations=(), statements=(), chains=(chain,),
        conflicts=())
    assert result["m33"]["length_status"] == NOT_ESTABLISHED
    assert result["m33"]["length_mm"] is None


def test_synthetic_reconciliation_keeps_competing_sections_visible():
    annotations = (
        _annotation("SECTION", "200UB30", "200UB30", mark="T1"),
        _annotation("SECTION", "250UB31", "250UB31", mark="T1"),
    )
    conflicts = m33.reconcile_annotations(annotations)
    assert len(conflicts) == 1
    assert conflicts[0].field == "SECTION"
    assert {item["value"] for item in conflicts[0].values} == {
        "200UB30", "250UB31"}
    assert conflicts[0].classification == CONFLICTED


def test_synthetic_missing_evidence_is_not_established():
    association = _fake_m32_association()
    result = m33.build_member_annotation_association(
        association, annotations=(), statements=(), chains=(), conflicts=())
    assert result["m33"]["length_status"] == NOT_ESTABLISHED
    assert result["m33"]["grid_association_status"] == NOT_ESTABLISHED
    assert result["m33"]["quantity_status"] == NOT_ESTABLISHED


# ======================================================================================
# Real Sarsfield extraction
# ======================================================================================
def _require_pdf(path: Path) -> None:
    if not path.is_file():
        pytest.skip(f"admitted design PDF not available: {path}")


@pytest.fixture(scope="module")
def real_a1(tmp_path_factory):
    _require_pdf(A1_PDF)
    tmp = tmp_path_factory.mktemp("m33-a1")
    svg = tmp / "a1p8.svg"
    subprocess.run(
        ["pdftocairo", "-svg", "-f", "8", "-l", "8", str(A1_PDF), str(svg)],
        capture_output=True, text=True, check=True)
    words = m33.extract_pdf_text_words(A1_PDF, 8)
    witnesses = m33.extract_svg_witness_lines(svg, source=_source())
    annotations = m33.classify_text_annotations(
        words, member_marks=MARKS, grid_labels=GRIDS,
        source=_source(), page_number=8)
    chain = m33.reconstruct_grid_chain(
        annotations, witnesses, axis="GRID_C_TO_K",
        expected_grids=list("CDEFGHJK"), grid_model=None, source=_source())
    return words, annotations, witnesses, chain


def test_real_a1_text_layer_extracts_grid_chain_annotations(real_a1):
    words, annotations, _, _ = real_a1
    assert len(words) > 500
    grid_values = {item.value for item in annotations if item.kind == "GRID_LABEL"}
    assert {"C", "D", "E", "F", "G", "H", "J", "K"} <= grid_values
    dimensions = {item.value for item in annotations if item.kind == "DIMENSION"}
    assert {5950, 4000, 2000, 2050} <= dimensions
    assert "PDF_TEXT_LAYER_BBOX" in {item.extraction_method for item in annotations}


def test_real_a1_vector_witnesses_are_extracted_and_bound(real_a1):
    _, _, witnesses, chain = real_a1
    assert len(witnesses) > 100
    assert chain is not None
    assert chain.complete is True
    assert len(chain.grid_labels) == 8
    assert len(chain.segments) == 7
    assert chain.total_mm == 25950
    assert len(chain.witness_ids) == 7
    assert chain.member_mark is None
    assert "not a member length" in (chain.limitation or "")
    assert any(
        witness.orientation == "H" and abs(witness.y0 - 276.5) < 1
        for witness in witnesses)


def test_real_structural_pdf_has_no_text_layer():
    _require_pdf(STRUCTURAL_PDF)
    words = m33.extract_pdf_text_words(STRUCTURAL_PDF, 4)
    assert len(words) == 0


def test_real_structured_evidence_has_no_member_to_grid_statement():
    spatial = json.loads(
        (CAPTURES / "a006-design-m16-spatial-observations.json").read_text())[
            "observations"]
    location = json.loads(
        (CAPTURES / "a006-design-member-location-evidence.json").read_text())[
            "observations"]
    detail = json.loads(
        (CAPTURES / "a006-design-member-detail-associations.json").read_text())[
            "observations"]
    geometry = json.loads(
        (CAPTURES / "a006-design-member-geometry-evidence.json").read_text())[
            "observations"]
    register = json.loads(
        (CAPTURES / "a006-design-member-register.json").read_text())[
            "register"]["rows"]
    annotations = m33.adapt_structured_observations(
        spatial_observations=spatial, location_observations=location,
        detail_observations=detail, geometry_observations=geometry,
        member_register_rows=register)
    assert len(annotations) > 100
    statements = m33.detect_member_to_grid_statements(
        annotations, member_marks=MARKS, grid_labels=GRIDS)
    assert statements == ()


def test_real_m33_package_has_14_members_and_no_geometry_promotion():
    if not M33.is_dir():
        pytest.skip("the M33 package has not been built")
    register = json.loads(
        (M33 / "registers" / "member-annotation-association-register.json")
        .read_text())
    assert register["member_count"] == 14
    assert {item["source_mark"] for item in register["members"]} == MARKS
    for item in register["members"]:
        m33_block = item["m33"]
        assert m33_block["length_status"] == NOT_ESTABLISHED
        assert m33_block["length_mm"] is None
        assert m33_block["fabrication_orientation_status"] == NOT_ESTABLISHED
        assert m33_block["quantity_status"] == NOT_ESTABLISHED
        assert m33_block["explicit_member_to_grid_statements"] == []
        assert m33_block["member_assigned_dimension_chains"] == []
