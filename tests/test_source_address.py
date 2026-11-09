"""M2 — one source-address primitive, adopted by holes, welds and the material-list twin.

WHAT THIS PROVES
================
1. `source_address` is a stdlib-only leaf and contains no value check or verdict.
2. The comparator's per-term behaviour reproduces each family's EXISTING rule exactly:
   fail-closed for the located hole feature, fail-open (skip when either side is absent) for the
   reviewed weld requirement and the source material list.
3. The hole contract still produces the same refusal codes, in the same order, for every address
   term — including the terms that had no test before (drawing number, revision, missing
   recorded drawing/page/view).
4. An address match never authorizes the feature's values: an altered diameter or centre still
   refuses, and `FeatureEvidence` carries no verdict.
5. The migration is a real adoption, not a re-export: replacing the shared comparator changes
   what `binding_reasons` and the weld/material binding return.

PROOF KIND: captured fixtures and pure contracts. No database, Storage or network is touched.
"""
from __future__ import annotations

import ast
import dataclasses
import inspect
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.cad_engine import hole_feature_binding as hole
from app.cad_engine import source_address as core
from app.cad_engine import weld_requirements as weld
from app.drawing_generator import material_list

REPO_ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = REPO_ROOT / "app" / "cad_engine" / "source_address.py"

SHA = "ecc3481e6ee61a4809cef8266b362e76a42e15d252b9dfb601191154c55b145b"
CENTRES = ((85.0, 45.0), (255.0, 45.0), (85.0, 135.0), (255.0, 135.0))


def _binding_document(**overrides):
    binding = {
        "source_callout": "4 X 22",
        "document_sha256": SHA,
        "drawing_id": "SELBY-C1136",
        "drawing_number": "009x",
        "revision": "A",
        "page_number": 9,
        "detail_reference": "VIEW B-B",
        "quantity": 4,
        "diameter_mm": 22.0,
        "centres": [list(pair) for pair in CENTRES],
        "chain_along_length_mm": [85.0, 170.0, 85.0],
        "chain_along_width_mm": [45.0, 90.0, 45.0],
        "plate_along_length_mm": 340.0,
        "plate_along_width_mm": 180.0,
    }
    binding.update(overrides)
    return binding


def _answer(**overrides):
    values = {
        "source_callout": "4 X 22",
        "quantity": 4,
        "diameter_mm": 22.0,
        "centres": [list(pair) for pair in CENTRES],
    }
    values.update(overrides)
    return {
        "quantity": values["quantity"], "diameter_mm": values["diameter_mm"],
        "centres": values["centres"],
        hole.BINDING_KEY: _binding_document(**{
            k: v for k, v in values.items() if k != "centres"
        } | {"centres": values["centres"]}),
    }


def _reasons(**binding_overrides):
    answer = _answer()
    if binding_overrides:
        binding = dict(answer[hole.BINDING_KEY])
        binding.update(binding_overrides)
        answer[hole.BINDING_KEY] = binding
    parsed = hole.binding_from_answer(answer)
    assert parsed is not None
    return hole.binding_reasons(
        parsed,
        feature_quantity=answer["quantity"],
        feature_diameter_mm=answer["diameter_mm"],
        feature_centres=answer["centres"],
        recorded_drawing_id="SELBY-C1136",
        recorded_page=9,
        recorded_detail_reference="VIEW B-B",
        recorded_drawing_number="009x",
        recorded_revision="A",
        server_document_sha256=SHA,
        plate_along_length_mm=340.0,
        plate_along_width_mm=180.0,
    )


# --------------------------------------------------------------------------------------
# 1. The primitive is a stdlib leaf and carries no verdict.
# --------------------------------------------------------------------------------------
def test_the_primitive_imports_only_the_standard_library():
    tree = ast.parse(MODULE_PATH.read_text(encoding="utf-8"))
    roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            roots.add((node.module or "").split(".")[0])
    assert roots == {"__future__", "dataclasses", "collections", "typing"}


def test_the_primitive_loads_no_config_supabase_cad_or_pdf_module():
    code = (
        "import sys\n"
        "import app.cad_engine.source_address\n"
        "forbidden = ('app.config', 'app.supabase_client', 'cadquery', 'OCP', 'pypdf')\n"
        "loaded = [name for name in forbidden if name in sys.modules]\n"
        "assert not loaded, loaded\n"
    )
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("SUPABASE_", "ANTHROPIC_", "STEELSPEC_"))}
    completed = subprocess.run(
        [sys.executable, "-c", code], cwd=REPO_ROOT, env=env,
        capture_output=True, text=True)
    assert completed.returncode == 0, completed.stderr


def test_the_primitive_contains_no_feature_verdict_or_citation_vocabulary():
    text = MODULE_PATH.read_text(encoding="utf-8").lower()
    # The repository's citation-fence tests count modules containing this word; a new
    # stdlib leaf must not become an offender.
    assert "citation" not in text
    for verdict in ("def verified", "def bound", "value_verified", "def matches"):
        assert verdict not in text


def test_feature_evidence_is_address_only_and_refuses_an_unknown_kind():
    address = core.SourceAddress(drawing_id="SELBY-C1136", page_number=9)
    evidence = core.FeatureEvidence(feature_kind=core.FEATURE_HOLE, source_address=address)
    assert [f.name for f in dataclasses.fields(evidence)] == ["feature_kind", "source_address"]
    with pytest.raises(ValueError):
        core.FeatureEvidence(feature_kind="bracket", source_address=address)
    with pytest.raises(TypeError):
        core.FeatureEvidence(feature_kind=core.FEATURE_HOLE, source_address="SELBY-C1136")


# --------------------------------------------------------------------------------------
# 2. Comparator semantics — each mode reproduces one existing rule.
# --------------------------------------------------------------------------------------
def _rule(term, mode, *, reported="R", missing=core.MISSING_RECORDED_REFUSES, unavailable=None):
    return core.AddressRule(term, reported, mode, missing, unavailable)


def test_sha_mode_distinguishes_unavailable_from_mismatch():
    rules = (_rule(core.ADDRESS_DOCUMENT_SHA256, core.MATCH_SHA,
                   reported="MISMATCH", unavailable="UNAVAILABLE"),)
    declared = {core.ADDRESS_DOCUMENT_SHA256: SHA}
    assert core.address_reasons(declared, {core.ADDRESS_DOCUMENT_SHA256: None}, rules) \
        == ("UNAVAILABLE",)
    assert core.address_reasons(
        declared, {core.ADDRESS_DOCUMENT_SHA256: SHA.upper()}, rules) == ()
    assert core.address_reasons(
        declared, {core.ADDRESS_DOCUMENT_SHA256: "b" * 64}, rules) == ("MISMATCH",)


def test_normalised_required_mode_refuses_a_missing_recorded_term():
    rules = (_rule(core.ADDRESS_DRAWING_ID, core.MATCH_NORMALISED),)
    declared = {core.ADDRESS_DRAWING_ID: "SELBY-C1136"}
    assert core.address_reasons(declared, {core.ADDRESS_DRAWING_ID: " selby-c1136 "}, rules) \
        == ()
    assert core.address_reasons(declared, {}, rules) == ("R",)
    assert core.address_reasons(declared, {core.ADDRESS_DRAWING_ID: None}, rules) == ("R",)


def test_normalised_optional_mode_skips_when_either_side_is_absent():
    rules = (_rule(core.ADDRESS_DRAWING_NUMBER, core.MATCH_NORMALISED,
                   missing=core.MISSING_RECORDED_SKIPS),)
    declared = {core.ADDRESS_DRAWING_NUMBER: "009x"}
    assert core.address_reasons(declared, {}, rules) == ()
    assert core.address_reasons({}, {core.ADDRESS_DRAWING_NUMBER: "005"}, rules) == ()
    assert core.address_reasons(declared, {core.ADDRESS_DRAWING_NUMBER: "005"}, rules) \
        == ("R",)


def test_exact_mode_refuses_a_bool_where_a_page_is_required():
    rules = (_rule(core.ADDRESS_PAGE_NUMBER, core.MATCH_EXACT),)
    assert core.address_reasons({core.ADDRESS_PAGE_NUMBER: 1},
                                {core.ADDRESS_PAGE_NUMBER: True}, rules) == ("R",)
    assert core.address_reasons({core.ADDRESS_PAGE_NUMBER: 9},
                                {core.ADDRESS_PAGE_NUMBER: 9}, rules) == ()
    assert core.address_reasons({core.ADDRESS_PAGE_NUMBER: 9},
                                {core.ADDRESS_PAGE_NUMBER: "9"}, rules) == ("R",)


def test_strip_mode_is_case_sensitive_and_skips_absent_terms():
    rules = (_rule(core.ADDRESS_DRAWING_ID, core.MATCH_STRIP,
                   missing=core.MISSING_RECORDED_SKIPS),)
    assert core.address_reasons({"drawing_id": "SELBY-C1136"},
                                {"drawing_id": " SELBY-C1136 "}, rules) == ()
    assert core.address_reasons({"drawing_id": "SELBY-C1136"},
                                {"drawing_id": "selby-c1136"}, rules) == ("R",)
    assert core.address_reasons({"drawing_id": "SELBY-C1136"}, {}, rules) == ()
    assert core.address_reasons({}, {"drawing_id": "SELBY-C1136"}, rules) == ()


def test_plain_mode_preserves_bare_equality_semantics():
    rules = (_rule(core.ADDRESS_PAGE_NUMBER, core.MATCH_PLAIN,
                   missing=core.MISSING_RECORDED_SKIPS),)
    assert core.address_reasons({"page_number": 1}, {"page_number": True}, rules) == ()
    assert core.address_reasons({"page_number": 9}, {"page_number": 5}, rules) == ("R",)
    assert core.address_reasons({"page_number": 9}, {}, rules) == ()


def test_reports_are_ordered_and_accumulate():
    rules = (
        _rule(core.ADDRESS_DOCUMENT_SHA256, core.MATCH_SHA, reported="SHA", unavailable="UNAVAILABLE"),
        _rule(core.ADDRESS_DRAWING_ID, core.MATCH_NORMALISED, reported="DRAWING"),
        _rule(core.ADDRESS_PAGE_NUMBER, core.MATCH_EXACT, reported="PAGE"),
    )
    declared = {"document_sha256": SHA, "drawing_id": "A", "page_number": 9}
    recorded = {"document_sha256": "b" * 64, "drawing_id": "B", "page_number": 8}
    assert core.address_reasons(declared, recorded, rules) == ("SHA", "DRAWING", "PAGE")


def test_source_address_omits_absent_terms_and_refuses_bad_values():
    address = core.SourceAddress(drawing_id="SELBY-C1136", page_number=9)
    assert address.as_mapping() == {"drawing_id": "SELBY-C1136", "page_number": 9}
    for kwargs in ({"page_number": 0}, {"page_number": True}, {"page_number": "9"},
                   {"document_sha256": 7}, {"detail_reference": 7}):
        with pytest.raises(ValueError):
            core.SourceAddress(**kwargs)


# --------------------------------------------------------------------------------------
# 3. The hole contract produces the same codes, including previously unpinned terms.
# --------------------------------------------------------------------------------------
def test_the_valid_hole_feature_still_binds():
    assert _reasons() == ()


@pytest.mark.parametrize("override,expected", [
    ({"document_sha256": "b" * 64}, hole.HOLE_BINDING_SOURCE_SHA_MISMATCH),
    ({"drawing_id": "SELBY-C9999"}, hole.HOLE_BINDING_DRAWING_MISMATCH),
    ({"page_number": 5}, hole.HOLE_BINDING_PAGE_MISMATCH),
    ({"detail_reference": "VIEW A-A"}, hole.HOLE_BINDING_DETAIL_REFERENCE_MISMATCH),
    ({"drawing_number": "005"}, hole.HOLE_BINDING_DRAWING_NUMBER_MISMATCH),
    ({"revision": "B"}, hole.HOLE_BINDING_REVISION_MISMATCH),
])
def test_every_address_term_still_refuses_with_its_own_code(override, expected):
    assert _reasons(**override) == (expected,)


@pytest.mark.parametrize("recorded_kwargs,expected", [
    ({"recorded_drawing_id": None}, hole.HOLE_BINDING_DRAWING_MISMATCH),
    ({"recorded_page": None}, hole.HOLE_BINDING_PAGE_MISMATCH),
    ({"recorded_detail_reference": None}, hole.HOLE_BINDING_DETAIL_REFERENCE_MISMATCH),
])
def test_a_missing_recorded_address_still_fails_closed(recorded_kwargs, expected):
    parsed = hole.binding_from_answer(_answer())
    assert parsed is not None
    kwargs = dict(
        feature_quantity=4, feature_diameter_mm=22.0, feature_centres=CENTRES,
        recorded_drawing_id="SELBY-C1136", recorded_page=9,
        recorded_detail_reference="VIEW B-B", recorded_drawing_number="009x",
        recorded_revision="A", server_document_sha256=SHA,
        plate_along_length_mm=340.0, plate_along_width_mm=180.0,
    )
    kwargs.update(recorded_kwargs)
    assert hole.binding_reasons(parsed, **kwargs) == (expected,)


def test_a_missing_optional_number_or_revision_is_not_a_mismatch():
    # Both-the-sides-or-skip is this contract's documented rule.
    assert _reasons(drawing_number=None) == ()
    assert _reasons(revision=None) == ()


def test_an_address_match_does_not_authorize_altered_values():
    # The binding still declares the source's 22 mm; the applied feature is 18 mm.
    parsed = hole.binding_from_answer(_answer())
    assert parsed is not None
    reasons = hole.binding_reasons(
        parsed, feature_quantity=4, feature_diameter_mm=18.0, feature_centres=CENTRES,
        recorded_drawing_id="SELBY-C1136", recorded_page=9,
        recorded_detail_reference="VIEW B-B", recorded_drawing_number="009x",
        recorded_revision="A", server_document_sha256=SHA,
        plate_along_length_mm=340.0, plate_along_width_mm=180.0)
    assert reasons == (hole.HOLE_BINDING_DIAMETER_MISMATCH,)


def test_the_hole_record_exposes_address_evidence_without_values():
    parsed = hole.binding_from_answer(_answer())
    evidence = parsed.address_evidence()
    assert evidence.feature_kind == core.FEATURE_HOLE
    assert evidence.source_address.document_sha256 == SHA
    assert evidence.source_address.detail_reference == "VIEW B-B"
    # No value field travels with the address.
    assert not hasattr(evidence, "diameter_mm")
    assert not hasattr(evidence, "centres")
    assert not hasattr(evidence, "source_callout")


# --------------------------------------------------------------------------------------
# 4. Real adoption — replacing the shared comparator changes each caller's output.
# --------------------------------------------------------------------------------------
def test_the_hole_contract_calls_the_shared_comparator(monkeypatch):
    monkeypatch.setattr(hole, "address_reasons", lambda *a, **k: ())
    assert _reasons(drawing_id="SELBY-C9999") == ()

    monkeypatch.setattr(hole, "address_reasons", lambda *a, **k: ("FORCED",))
    assert _reasons()[0] == "FORCED"


def test_the_weld_contract_calls_the_shared_comparator(monkeypatch):
    requirement = weld.WeldRequirement(
        weld_type="fillet", size_mm=6.0, all_round=True, default_scope=True,
        source_drawing="SELBY-C1136", source_page=9)
    assert weld.weld_requirement_binding_reasons(
        requirement, source_drawing_id="SELBY-C1136", source_page=9) == ()
    assert weld.weld_requirement_binding_reasons(
        requirement, source_drawing_id="SELBY-C9999", source_page=9) != ()

    monkeypatch.setattr(weld, "address_reasons", lambda *a, **k: ())
    assert weld.weld_requirement_binding_reasons(
        requirement, source_drawing_id="SELBY-C9999", source_page=9) == ()


def test_the_material_list_calls_the_shared_comparator(monkeypatch):
    row = material_list.SourceMaterialListRow(
        mark="005", section="310UB40", grade="300", length_mm=5017, quantity=1,
        area_m2=6.31, source_weight_kg=202.7,
        source_citation="SELBY-C1136 page 9", source_document_sha256=SHA)
    source_list = material_list.SourceMaterialList(
        rows=(row,), source_citation="SELBY-C1136 page 9",
        source_document_sha256=SHA, source_drawing_id="SELBY-C1136", source_page=9)
    assert material_list.source_material_list_binding_reasons(
        source_list, source_drawing_id="SELBY-C1136", source_page=9) == ()
    assert material_list.source_material_list_binding_reasons(
        source_list, source_drawing_id="SELBY-C9999", source_page=9) != ()

    monkeypatch.setattr(material_list, "address_reasons", lambda *a, **k: ())
    assert material_list.source_material_list_binding_reasons(
        source_list, source_drawing_id="SELBY-C9999", source_page=9) == ()


def test_the_weld_address_rule_stays_fail_open():
    # A requirement that names a page binds to a connection that records none — the existing
    # behaviour, not a tightened one.
    requirement = weld.WeldRequirement(
        weld_type="fillet", size_mm=6.0, all_round=True, default_scope=True,
        source_drawing="SELBY-C1136", source_page=9)
    assert weld.weld_requirement_binding_reasons(
        requirement, source_drawing_id=None, source_page=None) == ()


def test_a_weld_address_match_does_not_authorize_unsupported_attributes():
    requirement = weld.WeldRequirement(
        weld_type="fillet", size_mm=6.0, all_round=True, default_scope=True,
        source_drawing="SELBY-C1136", source_page=9)
    evidence = requirement.address_evidence()
    assert evidence.feature_kind == core.FEATURE_WELD
    assert not hasattr(evidence, "size_mm")
    assert not hasattr(evidence, "weld_type")
    # The address binds; an unsupported size is still refused by the value check.
    assert weld.weld_requirement_binding_reasons(
        requirement, source_drawing_id="SELBY-C1136", source_page=9) == ()
    with pytest.raises(ValueError):
        weld.validate_weld_requirement(
            weld_type="butt", size_mm=6.0, all_round=True, default_scope=True,
            source_drawing="SELBY-C1136", source_page=9, source_notes_block=None)


def test_the_three_contracts_share_one_comparator_by_identity():
    import app.cad_engine.hole_feature_binding as hole_module
    import app.cad_engine.weld_requirements as weld_module
    import app.drawing_generator.material_list as list_module
    assert hole_module.address_reasons is core.address_reasons
    assert weld_module.address_reasons is core.address_reasons
    assert list_module.address_reasons is core.address_reasons


def test_each_contract_keeps_its_own_rule_table():
    hole_modes = {(r.term, r.mode, r.missing_recorded) for r in hole._ADDRESS_RULES}
    weld_modes = {(r.term, r.mode, r.missing_recorded) for r in weld._ADDRESS_RULES}
    assert (core.ADDRESS_DRAWING_ID, core.MATCH_NORMALISED,
            core.MISSING_RECORDED_REFUSES) in hole_modes
    assert (core.ADDRESS_DRAWING_ID, core.MATCH_STRIP,
            core.MISSING_RECORDED_SKIPS) in weld_modes
    # The hole contract's strict rule never leaks into the weld contract, or the reverse.
    assert hole_modes != weld_modes
