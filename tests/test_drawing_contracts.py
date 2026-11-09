"""M3 — one hole-layout classifier and one hole-feature grammar, shared and independently checked.

WHAT THIS PROVES
================
1. `hole_layout` is a total, closed classifier: single, vertical 2, horizontal 2 and a 2×2 grid
   are the ONLY supported shapes; a diagonal pair, an L/T set, three holes and a non-grid four
   are UNSUPPORTED and never become a pattern.
2. `drawing_contracts` formats the exact existing literals and parses them back; the parser is
   what the verifier uses, so it compares the ARTIFACT with reviewed values rather than trusting
   a generator string.
3. The verifier's structural check catches an altered centre, an altered count/diameter, a
   duplicated row and a mismatched source row — even when the generator's own formatter would
   have agreed with itself.
4. Dispatch uses the one classifier, so a diagonal pair no longer receives grid chain values.
5. The package/acceptance parsers read the lines the shared formatter produces.

PROOF KIND: pure contracts and captured fixtures; no database, Storage or network.
"""
from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.cad_engine import drawing_contracts as contracts
from app.cad_engine import hole_layout
from app.cad_engine.drawing_output_verification import _hole_feature_structure_failure

REPO_ROOT = Path(__file__).resolve().parents[1]
LAYOUT_PATH = REPO_ROOT / "app" / "cad_engine" / "hole_layout.py"
CONTRACTS_PATH = REPO_ROOT / "app" / "cad_engine" / "drawing_contracts.py"


def _layout(pairs):
    return hole_layout.classify_centres(pairs)


# --------------------------------------------------------------------------------------
# 1. The classifier is total and closed.
# --------------------------------------------------------------------------------------
def test_the_supported_shapes_are_classified_exactly():
    assert _layout([(10.0, 20.0)]).kind == hole_layout.SINGLE_HOLE
    assert _layout([(10.0, 20.0), (10.0, 40.0)]).kind == hole_layout.VERTICAL_2
    assert _layout([(10.0, 20.0), (30.0, 20.0)]).kind == hole_layout.HORIZONTAL_2
    assert _layout([(10.0, 20.0), (30.0, 20.0), (10.0, 40.0), (30.0, 40.0)]).kind \
        == hole_layout.GRID_2X2


@pytest.mark.parametrize("centres", [
    [(10.0, 20.0), (30.0, 40.0)],            # diagonal pair
    [(10.0, 20.0), (30.0, 40.0), (10.0, 40.0)],  # L shape (3 holes)
    [(10.0, 20.0), (30.0, 20.0), (50.0, 20.0)],  # 3 collinear
    [(10.0, 20.0), (30.0, 20.0), (10.0, 40.0), (50.0, 40.0)],  # non-grid 4
    [(10.0, 20.0), (30.0, 20.0), (10.0, 40.0), (30.0, 40.0), (50.0, 40.0)],  # 5 holes
    [],
])
def test_every_other_shape_is_unsupported(centres):
    layout = _layout(centres)
    assert layout.kind == hole_layout.UNSUPPORTED_LAYOUT
    assert layout.supported is False
    assert contracts.format_pattern_line(layout) is None
    assert hole_layout.chain_values(layout, extent_x=100.0, extent_y=100.0) == ()


def test_a_supported_shape_has_its_spacings_and_chain():
    grid = _layout([(45.0, 85.0), (135.0, 85.0), (45.0, 255.0), (135.0, 255.0)])
    assert grid.spacing_x() == 90.0
    assert grid.spacing_y() == 170.0
    assert hole_layout.chain_values(grid, extent_x=180.0, extent_y=340.0) == (
        45.0, 85.0, 90.0, 170.0)


# --------------------------------------------------------------------------------------
# 2. The grammar is the existing grammar and round-trips.
# --------------------------------------------------------------------------------------
def test_the_pattern_lines_are_the_existing_literals():
    assert contracts.format_pattern_line(_layout([(45.0, 85.0)])) \
        == "PATTERN: 1 HOLE X=45 Y=85"
    assert contracts.format_pattern_line(_layout([(45.0, 85.0), (45.0, 255.0)])) \
        == "PATTERN: 170 V"
    assert contracts.format_pattern_line(_layout([(45.0, 85.0), (135.0, 85.0)])) \
        == "PATTERN: 90 H"
    assert contracts.format_pattern_line(
        _layout([(45.0, 85.0), (135.0, 85.0), (45.0, 255.0), (135.0, 255.0)])) \
        == "PATTERN: 90 H × 170 V"


def test_the_hole_feature_rows_are_the_existing_literals():
    rows = contracts.format_hole_feature_rows(
        count=4, diameter=22.0,
        centres=((85.0, 45.0), (255.0, 45.0), (85.0, 135.0), (255.0, 135.0)),
        source_refs=[{"drawing_id": "SELBY-C1136", "page": 9}])
    assert rows == (
        "HOLE FEATURE: 4 × Ø22 PLATE VOID — NOT BOLT HARDWARE",
        "NOT A DRILLING INSTRUCTION",
        "HOLE FEATURE CENTRES (L,W):",
        "(85,45) (255,45) (85,135) (255,135)",
        "HOLE FEATURE SOURCE: SELBY-C1136 PAGE 9",
    )


def test_the_parser_reads_back_what_the_formatter_wrote():
    rows = contracts.format_hole_feature_rows(
        count=2, diameter=18.0, centres=((96.0, 31.0), (236.0, 31.0)),
        source_refs=[{"drawing_id": "SELBY-C1136", "page": 5}])
    parsed = contracts.parse_hole_feature_text(" ".join(rows))
    assert parsed.occurrences == 1
    assert parsed.count == 2
    assert parsed.diameter == 18.0
    assert parsed.centres == ((96.0, 31.0), (236.0, 31.0))
    assert (parsed.source_drawing, parsed.source_page) == ("SELBY-C1136", 5)


def test_a_missing_feature_parses_as_absent_not_as_a_match():
    parsed = contracts.parse_hole_feature_text("PLATE: 180 × 340 × 20 mm HOLES: 4 × Ø22")
    assert parsed.occurrences == 0
    assert parsed.count is None and parsed.centres == ()


# --------------------------------------------------------------------------------------
# 3. The verifier compares the ARTIFACT with reviewed values.
# --------------------------------------------------------------------------------------
class _Hole:
    def __init__(self, diameter):
        self.diameter = diameter


def _assembly(centres, *, count=4, diameter=22.0, source_page=9):
    connection = SimpleNamespace(
        plate_hole_centres=tuple(centres),
        holes_state=None,
        source_refs=[{"drawing_id": "SELBY-C1136", "page": source_page}],
    )
    geometry = SimpleNamespace(holes=tuple(_Hole(diameter) for _ in range(count)))
    return SimpleNamespace(connection=connection, connection_geometry=geometry)


def _text(rows):
    return " ".join(rows)


def _rows(**overrides):
    values = dict(
        count=4, diameter=22.0,
        centres=((85.0, 45.0), (255.0, 45.0), (85.0, 135.0), (255.0, 135.0)),
        source_refs=[{"drawing_id": "SELBY-C1136", "page": 9}])
    values.update(overrides)
    return contracts.format_hole_feature_rows(**values)


def test_a_correct_artifact_passes_the_structural_check():
    assembly = _assembly(((85.0, 45.0), (255.0, 45.0), (85.0, 135.0), (255.0, 135.0)))
    assert _hole_feature_structure_failure(assembly, _text(_rows())) is None


def test_an_altered_printed_centre_is_detected():
    assembly = _assembly(((85.0, 45.0), (255.0, 45.0), (85.0, 135.0), (255.0, 135.0)))
    altered = _rows(centres=((90.0, 45.0), (255.0, 45.0), (85.0, 135.0), (255.0, 135.0)))
    failure = _hole_feature_structure_failure(assembly, _text(altered))
    assert failure is not None and "centres differ" in failure


def test_an_omitted_feature_row_is_detected():
    assembly = _assembly(((85.0, 45.0), (255.0, 45.0), (85.0, 135.0), (255.0, 135.0)))
    failure = _hole_feature_structure_failure(assembly, "PLATE: 180 × 340 × 20 mm")
    assert failure is not None and "exactly one HOLE FEATURE row" in failure


def test_a_duplicated_feature_row_is_detected():
    assembly = _assembly(((85.0, 45.0), (255.0, 45.0), (85.0, 135.0), (255.0, 135.0)))
    doubled = _text(_rows()) + " " + _text(_rows())
    failure = _hole_feature_structure_failure(assembly, doubled)
    assert failure is not None and "exactly one HOLE FEATURE row, found 2" in failure


def test_an_altered_count_or_diameter_is_detected():
    assembly = _assembly(((85.0, 45.0), (255.0, 45.0), (85.0, 135.0), (255.0, 135.0)))
    wrong_diameter = _rows(diameter=18.0)
    assert "measured diameter" in _hole_feature_structure_failure(
        assembly, _text(wrong_diameter))
    wrong_count = _rows(count=2, centres=((85.0, 45.0), (255.0, 45.0)))
    assert "reviewed assembly has 4" in _hole_feature_structure_failure(
        assembly, _text(wrong_count))


def test_a_mismatched_source_row_is_detected():
    assembly = _assembly(((85.0, 45.0), (255.0, 45.0), (85.0, 135.0), (255.0, 135.0)))
    wrong_source = _rows(source_refs=[{"drawing_id": "SELBY-C9999", "page": 9}])
    failure = _hole_feature_structure_failure(assembly, _text(wrong_source))
    assert failure is not None and "SELBY-C9999" in failure


def test_the_verifier_does_not_ask_the_formatter_what_to_expect():
    # The structural check parses the artifact and compares with the ASSEMBLY's reviewed
    # values. Changing the assembly alone must fail an unchanged artifact.
    good = _text(_rows())
    changed = _assembly(((85.0, 45.0), (255.0, 45.0), (85.0, 135.0), (200.0, 135.0)))
    failure = _hole_feature_structure_failure(changed, good)
    assert failure is not None and "reviewed centres" in failure


# --------------------------------------------------------------------------------------
# 4/5. Adoption and boundaries.
# --------------------------------------------------------------------------------------
def test_dispatch_uses_the_one_classifier():
    import app.cad_engine.drawing_dispatch as dispatch
    assert dispatch.hole_layout is hole_layout


def test_the_generator_and_verifier_share_the_grammar():
    import app.drawing_generator.pdf_builder as pdf_builder
    import app.cad_engine.drawing_output_verification as verification
    assert pdf_builder.drawing_contracts is contracts
    assert pdf_builder.hole_layout is hole_layout
    assert verification.drawing_contracts is contracts
    assert verification.hole_layout is hole_layout


def test_the_package_parser_reads_the_shared_lines():
    from app.cad_engine.fabrication_package import _info_lines
    rows = list(_rows()) + [contracts.format_pattern_line(
        _layout([(45.0, 85.0), (135.0, 85.0), (45.0, 255.0), (135.0, 255.0)]))]
    observed = _info_lines(rows)
    assert observed["PATTERN"] == "90 H × 170 V"
    assert "HOLES" not in observed  # the HOLE FEATURE rows are not the info block


def test_the_shared_modules_import_only_the_standard_library():
    for path in (LAYOUT_PATH, CONTRACTS_PATH):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        roots = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                roots.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                roots.add((node.module or "").split(".")[0])
        assert roots <= {"__future__", "dataclasses", "collections", "typing", "re",
                         "app"}, path.name
        # `app` may only be the sibling layout module, never a heavy one.
        if "app" in roots:
            text = path.read_text(encoding="utf-8")
            assert "app.cad_engine.hole_layout" in text, path.name
