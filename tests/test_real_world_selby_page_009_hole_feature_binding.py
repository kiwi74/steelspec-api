"""The reviewed located hole feature is BOUND to the source it was read from.

WHAT THIS PROVES
================
The page-9 `HOLE FEATURE: 4 × Ø22 … / HOLE FEATURE SOURCE: SELBY-C1136 PAGE 9` output is
produced only from a reviewed feature whose diameter and centres are bound to the recorded
source: the document SHA, the drawing identity, the page, the VIEW (detail reference) and the
two dimension chains that place those centres on the plate actually cut.

It also proves the converse: an altered diameter, altered centre, wrong page, wrong drawing
identity, wrong source SHA, a missing binding, or chains that do not place the feature are
REFUSED before the package is rebuilt and before any artifact is written.

The positive case is the existing captured Selby C1136 page-9 fixture — the same fixture
`test_real_world_selby_sheet_005_page_009_three_request_production_route.py` drives end to
end. These tests are CAPTURED-FIXTURE proof: no database, Storage or network is touched.

THE DIAMETER LIMIT
==================
The capture records the call-out as a bolt-shaped observation (`bolts[].size == "22"`). That is
never read as a hole diameter here. The binding therefore proves the applied values agree with
what the reviewer declared AS THE SOURCE'S, and that the declared chains place exactly those
centres; it cannot independently re-derive a diameter from the capture, which holds no numeric
diameter at all.
"""
from __future__ import annotations

import copy

import pytest

from app.cad_engine.exception_resolution import TASK_PROVIDE_HOLE_DIAMETER
from app.cad_engine.hole_feature_binding import (
    BINDING_KEY,
    HOLE_BINDING_CENTRES_MISMATCH,
    HOLE_BINDING_CHAINS_DO_NOT_PLACE_THE_FEATURE,
    HOLE_BINDING_DETAIL_REFERENCE_MISMATCH,
    HOLE_BINDING_DIAMETER_MISMATCH,
    HOLE_BINDING_DRAWING_MISMATCH,
    HOLE_BINDING_MALFORMED,
    HOLE_BINDING_MISSING,
    HOLE_BINDING_PAGE_MISMATCH,
    HOLE_BINDING_SOURCE_SHA_MISMATCH,
    HOLE_BINDING_SOURCE_SHA_UNAVAILABLE,
    HoleFeatureBindingRefused,
    binding_from_answer,
    binding_reasons,
)
from app.production_review_resolution import (
    RESOLUTION_REFUSED_SOURCE_EVIDENCE,
    ResolutionRouteRefused,
)
from tests import test_real_world_selby_sheet_005_page_009_three_request_production_route \
    as page9

# The captured-fixture module's own Selby constants (drawing id, source hash, page-9 answers).
selby = page9.selby

PAGE9_SHA = selby.SOURCE_DOCUMENT_SHA256
PAGE9_DRAWING = selby.JOURNEY_SOURCE_DRAWING_ID
PAGE9_CENTRES = ((85.0, 45.0), (255.0, 45.0), (85.0, 135.0), (255.0, 135.0))


def _page9_binding(**overrides):
    """The valid page-9 binding, exactly as the captured fixture states it."""
    binding = {
        "source_callout": "4 X 22",
        "document_sha256": PAGE9_SHA,
        "drawing_id": PAGE9_DRAWING,
        "drawing_number": "009x",
        "revision": "A",
        "page_number": 9,
        "detail_reference": "VIEW B-B",
        "quantity": 4,
        "diameter_mm": 22.0,
        "centres": [list(pair) for pair in PAGE9_CENTRES],
        "chain_along_length_mm": [85.0, 170.0, 85.0],
        "chain_along_width_mm": [45.0, 90.0, 45.0],
        "plate_along_length_mm": 340.0,
        "plate_along_width_mm": 180.0,
    }
    binding.update(overrides)
    return binding


def _reasons(answer, **overrides):
    """The refusal reasons for one hole answer against the recorded page-9 address."""
    parsed = binding_from_answer(answer)
    assert parsed is not None
    recorded = {
        "recorded_drawing_id": PAGE9_DRAWING,
        "recorded_page": 9,
        "recorded_detail_reference": "VIEW B-B",
        "recorded_drawing_number": "009x",
        "recorded_revision": "A",
        "server_document_sha256": PAGE9_SHA,
        "plate_along_length_mm": 340.0,
        "plate_along_width_mm": 180.0,
    }
    recorded.update(overrides)
    return binding_reasons(
        parsed,
        feature_quantity=answer.get("quantity"),
        feature_diameter_mm=answer.get("diameter_mm"),
        feature_centres=answer.get("centres"),
        **recorded,
    )


# --------------------------------------------------------------------------------------
# The valid reviewed feature still binds — and still generates (see the route module).
# --------------------------------------------------------------------------------------
def test_the_valid_page9_feature_binds_to_its_recorded_source():
    answer = {"quantity": 4, "diameter_mm": 22.0,
              "centres": [list(pair) for pair in PAGE9_CENTRES],
              BINDING_KEY: _page9_binding()}
    assert _reasons(answer) == ()


# --------------------------------------------------------------------------------------
# Altered values, address, or evidence are refused.
# --------------------------------------------------------------------------------------
def test_an_altered_diameter_is_refused():
    answer = {"quantity": 4, "diameter_mm": 18.0,
              "centres": [list(pair) for pair in PAGE9_CENTRES],
              BINDING_KEY: _page9_binding()}
    assert _reasons(answer) == (HOLE_BINDING_DIAMETER_MISMATCH,)


def test_an_altered_centre_is_refused():
    centres = [[90.0, 45.0], [255.0, 45.0], [85.0, 135.0], [255.0, 135.0]]
    answer = {"quantity": 4, "diameter_mm": 22.0, "centres": centres,
              BINDING_KEY: _page9_binding()}
    assert _reasons(answer) == (HOLE_BINDING_CENTRES_MISMATCH,)


def test_a_binding_to_the_wrong_page_is_refused():
    answer = {"quantity": 4, "diameter_mm": 22.0,
              "centres": [list(pair) for pair in PAGE9_CENTRES],
              BINDING_KEY: _page9_binding(page_number=5)}
    assert _reasons(answer) == (HOLE_BINDING_PAGE_MISMATCH,)


def test_a_binding_to_another_drawing_is_refused():
    answer = {"quantity": 4, "diameter_mm": 22.0,
              "centres": [list(pair) for pair in PAGE9_CENTRES],
              BINDING_KEY: _page9_binding(drawing_id="SELBY-C9999")}
    assert _reasons(answer) == (HOLE_BINDING_DRAWING_MISMATCH,)


def test_a_binding_to_another_view_is_refused():
    answer = {"quantity": 4, "diameter_mm": 22.0,
              "centres": [list(pair) for pair in PAGE9_CENTRES],
              BINDING_KEY: _page9_binding(detail_reference="VIEW A-A")}
    assert _reasons(answer) == (HOLE_BINDING_DETAIL_REFERENCE_MISMATCH,)


def test_a_binding_to_another_document_hash_is_refused():
    answer = {"quantity": 4, "diameter_mm": 22.0,
              "centres": [list(pair) for pair in PAGE9_CENTRES],
              BINDING_KEY: _page9_binding(document_sha256="b" * 64)}
    assert _reasons(answer) == (HOLE_BINDING_SOURCE_SHA_MISMATCH,)


def test_a_missing_server_hash_cannot_prove_a_binding():
    answer = {"quantity": 4, "diameter_mm": 22.0,
              "centres": [list(pair) for pair in PAGE9_CENTRES],
              BINDING_KEY: _page9_binding()}
    assert _reasons(answer, server_document_sha256=None) == (
        HOLE_BINDING_SOURCE_SHA_UNAVAILABLE,)


def test_chains_that_do_not_place_the_declared_centres_are_refused():
    # The chains are the source's arithmetic: 85|170|85 and 45|90|45 place (85,45) (255,45)
    # (85,135) (255,135) on a 340 x 180 plate. A different chain cannot carry them.
    answer = {"quantity": 4, "diameter_mm": 22.0,
              "centres": [list(pair) for pair in PAGE9_CENTRES],
              BINDING_KEY: _page9_binding(
                  chain_along_length_mm=[80.0, 170.0, 90.0],
                  datum_origin="START")}
    assert _reasons(answer) == (HOLE_BINDING_CHAINS_DO_NOT_PLACE_THE_FEATURE,)


def test_a_missing_binding_is_not_accepted():
    answer = {"quantity": 4, "diameter_mm": 22.0,
              "centres": [list(pair) for pair in PAGE9_CENTRES]}
    assert binding_from_answer(answer) is None


def test_a_malformed_binding_is_refused_not_repaired():
    answer = {"quantity": 4, "diameter_mm": 22.0,
              "centres": [list(pair) for pair in PAGE9_CENTRES],
              BINDING_KEY: {"document_sha256": "not-a-hash"}}
    with pytest.raises(ValueError):
        binding_from_answer(answer)


# --------------------------------------------------------------------------------------
# The production route refuses BEFORE anything is written.
# --------------------------------------------------------------------------------------
def _mutated_page9_answers(mutator):
    answers = copy.deepcopy(page9._C_ANSWERS)
    mutator(answers[TASK_PROVIDE_HOLE_DIAMETER])
    return answers


def _drive_and_expect_refusal(monkeypatch, tmp_path, mutator, expected):
    monkeypatch.setattr(page9, "_C_ANSWERS", _mutated_page9_answers(mutator))
    with pytest.raises(ResolutionRouteRefused) as refused:
        page9._drive_three(monkeypatch, tmp_path)
    assert refused.value.code == RESOLUTION_REFUSED_SOURCE_EVIDENCE
    assert expected in refused.value.statement
    # The third request's workspace carries no artifact: the refusal is pre-emission.
    assert not list((tmp_path / "request-3").glob("**/*.pdf"))


def test_the_route_refuses_an_altered_diameter(monkeypatch, tmp_path):
    _drive_and_expect_refusal(
        monkeypatch, tmp_path,
        lambda holes: holes.__setitem__("diameter_mm", 18.0),
        HOLE_BINDING_DIAMETER_MISMATCH)


def test_the_route_refuses_an_altered_centre(monkeypatch, tmp_path):
    _drive_and_expect_refusal(
        monkeypatch, tmp_path,
        lambda holes: holes["centres"].__setitem__(0, [90.0, 45.0]),
        HOLE_BINDING_CENTRES_MISMATCH)


def test_the_route_refuses_a_page5_binding_on_the_page9_connection(monkeypatch, tmp_path):
    _drive_and_expect_refusal(
        monkeypatch, tmp_path,
        lambda holes: holes[BINDING_KEY].__setitem__("page_number", 5),
        HOLE_BINDING_PAGE_MISMATCH)


def test_the_route_refuses_another_drawing_identity(monkeypatch, tmp_path):
    _drive_and_expect_refusal(
        monkeypatch, tmp_path,
        lambda holes: holes[BINDING_KEY].__setitem__("drawing_id", "SELBY-C9999"),
        HOLE_BINDING_DRAWING_MISMATCH)


def test_the_route_refuses_another_source_sha(monkeypatch, tmp_path):
    _drive_and_expect_refusal(
        monkeypatch, tmp_path,
        lambda holes: holes[BINDING_KEY].__setitem__("document_sha256", "b" * 64),
        HOLE_BINDING_SOURCE_SHA_MISMATCH)


def test_the_route_refuses_a_located_feature_with_no_binding(monkeypatch, tmp_path):
    _drive_and_expect_refusal(
        monkeypatch, tmp_path,
        lambda holes: holes.pop(BINDING_KEY),
        HOLE_BINDING_MISSING)


def test_the_route_refuses_a_malformed_binding(monkeypatch, tmp_path):
    _drive_and_expect_refusal(
        monkeypatch, tmp_path,
        lambda holes: holes[BINDING_KEY].pop("chain_along_length_mm"),
        HOLE_BINDING_MALFORMED)


def test_the_route_refuses_a_binding_without_a_located_feature(monkeypatch, tmp_path):
    _drive_and_expect_refusal(
        monkeypatch, tmp_path,
        lambda holes: holes.pop("centres"),
        HOLE_BINDING_MALFORMED)
