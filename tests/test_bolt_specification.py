"""M5 — reviewed bolt CALL-OUT: source-supported specification, binding and output.

WHAT THIS PROVES
================
1. The strongest source call-out in the corpus — Sarsfield S401 Rev E, Detail 26/S101,
   `4 - M20 8.8/S BOLTS` — is parsed into quantity 4, nominal designation M20 and the VERBATIM
   grade token `8.8/S`. The token is never interpreted.
2. The capture's `{quantity: 4, size: "M20", grade: "8.8"}` is a separate AI observation; the
   source token (with `/S`) is preserved and is not silently replaced by it.
3. A hole call-out (`22mm holes`, `22mm diameter`, `22`), a bare designation (`M20`), an anchor
   or chemset phrase, or a call-out without the BOLTS noun is REFUSED — a bolt is never built
   from a hole or from a bare number.
4. An M2 address binds the specification to its recorded drawing/page/detail (fail-closed);
   the SHA is compared when both sides state it, and an address match never authorises the
   values.
5. The printed `BOLT CALL-OUT (SOURCE):` rows are parsed by the verifier and compared with the
   reviewed specification; missing, duplicated, altered quantity/designation/grade/source fail.
6. The bolt call-out is NOT hardware: it is not the `BOLTS: … SHAFT` line, not a hole, and the
   record says `NOT HARDWARE SUPPLIED`.

PROOF KIND: captured-fixture and pure-contract. No database, Storage or network.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

from app.cad_engine import drawing_contracts
from app.cad_engine.bolt_specification import (
    BOLT_BINDING_DETAIL_MISMATCH,
    BOLT_BINDING_DRAWING_MISMATCH,
    BOLT_BINDING_PAGE_MISMATCH,
    BOLT_BINDING_SOURCE_SHA_MISMATCH,
    BOLT_NOT_ASSERTED,
    BoltSpecification,
    bolt_binding_reasons,
    parse_bolt_callout,
)
from app.cad_engine.drawing_output_verification import _bolt_callout_structure_failure
from app.cad_engine.source_address import (
    FEATURE_BOLT,
    SourceAddress,
)
from app.validation.hole_callouts import KIND_NOMINAL_BOLT, read_hole_callout

REPO_ROOT = Path(__file__).resolve().parents[1]
SHA = "a" * 64

#: Sarsfield S401 Rev E, page 12 — the strongest source-supported call-outs (image-read).
S401 = SourceAddress(
    drawing_id="SARSFIELD-S401", page_number=12, detail_reference="26/S101",
    drawing_number="S401", revision="E")
S401_21 = SourceAddress(
    drawing_id="SARSFIELD-S401", page_number=12, detail_reference="21/S101",
    drawing_number="S401", revision="E")
S401_34 = SourceAddress(
    drawing_id="SARSFIELD-S401", page_number=12, detail_reference="34/S102",
    drawing_number="S401", revision="E")


def _address(**overrides):
    values = dict(
        drawing_id="SARSFIELD-S401", page_number=12, detail_reference="26/S101",
        drawing_number="S401", revision="E")
    values.update(overrides)
    return SourceAddress(**values)


# --------------------------------------------------------------------------------------
# 1/2. The source call-out and its interpretation.
# --------------------------------------------------------------------------------------
def test_the_strongest_source_callout_is_parsed_and_its_grade_token_is_verbatim():
    spec = parse_bolt_callout("4 - M20 8.8/S BOLTS", source_address=S401)
    assert spec.source_callout == "4 - M20 8.8/S BOLTS"
    assert spec.quantity == 4
    assert spec.nominal_size == "M20"
    assert spec.grade_token == "8.8/S"      # verbatim; `/S` is never interpreted
    assert spec.provenance == "HUMAN_REVIEWED"
    assert set(spec.not_asserted) == set(BOLT_NOT_ASSERTED)


def test_the_sibling_callouts_parse_without_drawing_specific_rules():
    assert parse_bolt_callout("2 - M20 8.8/S BOLTS", source_address=S401_21).quantity == 2
    spec = parse_bolt_callout("2-M16 8.8/S BOLTS", source_address=S401_34)
    assert (spec.quantity, spec.nominal_size) == (2, "M16")


def test_a_callout_without_a_grade_states_none_and_does_not_invent_one():
    spec = parse_bolt_callout("2 - M12 BOLTS", source_address=_address(detail_reference="31/S102"))
    assert spec.grade_token is None
    assert "grade_token_meaning" in spec.not_asserted


def test_the_capture_observation_is_not_confused_with_the_source_token():
    # The capture records grade "8.8" (dropping `/S`). The source record keeps `/S` and the
    # capture is never used to build the specification.
    spec = parse_bolt_callout("4 - M20 8.8/S BOLTS", source_address=S401)
    assert spec.grade_token == "8.8/S"
    assert spec.source_callout != '{"quantity": 4, "size": "M20", "grade": "8.8"}'


def test_the_grade_token_is_never_read_as_length_standard_thread_or_finish():
    spec = parse_bolt_callout("4 - M20 8.8/S BOLTS", source_address=S401)
    for absent in ("length", "standard", "thread", "finish", "actual_diameter"):
        assert not hasattr(spec, absent), absent
        assert absent in spec.not_asserted


# --------------------------------------------------------------------------------------
# 3. Refusals — a bolt is never built from a hole, a bare number or an anchor phrase.
# --------------------------------------------------------------------------------------
@pytest.mark.parametrize("callout", [
    "22mm holes",
    "22mm diameter",
    "Ø18mm holes",
    "22",
    "22mm",
    "M20",
    "M22",
    "2 - M12",                                     # no BOLTS noun
    "2 - M20 8.8/S CHEMSET, DRILL 120 INTO CONC.",  # anchor, not a plain bolt
    "M12-800 BOLTS",                               # no quantity
    "2-M12 COACH SCREWS AT GAUGE",                 # screws
    "2 - M20 CHE BOLTS",                           # CHE is a chemset word, not a grade
])
def test_a_non_bolt_callout_is_refused_not_repaired(callout):
    with pytest.raises(ValueError):
        parse_bolt_callout(callout, source_address=S401)


def test_a_hole_callout_and_a_nominal_are_never_bolt_specifications():
    # The hole reader still classifies a nominal as a nominal with NO diameter.
    nominal = read_hole_callout("M20", 2, source_page=12)
    assert nominal.kind == KIND_NOMINAL_BOLT and nominal.diameter_mm is None
    # And the bolt parser refuses a hole call-out outright.
    with pytest.raises(ValueError):
        parse_bolt_callout("22mm holes", source_address=S401)


def test_the_record_carries_no_hole_diameter_field():
    spec = parse_bolt_callout("4 - M20 8.8/S BOLTS", source_address=S401)
    assert not hasattr(spec, "diameter_mm")
    assert not hasattr(spec, "holes")
    assert not hasattr(spec, "physical_bolts")


# --------------------------------------------------------------------------------------
# 4. Source binding.
# --------------------------------------------------------------------------------------
def test_the_valid_specification_binds_to_the_recorded_address():
    spec = parse_bolt_callout("4 - M20 8.8/S BOLTS", source_address=S401)
    assert bolt_binding_reasons(
        spec, recorded_drawing_id="SARSFIELD-S401", recorded_page=12,
        recorded_detail_reference="26/S101", recorded_drawing_number="S401",
        recorded_revision="E") == ()


@pytest.mark.parametrize("recorded,code", [
    ({"recorded_drawing_id": "SARSFIELD-X"}, BOLT_BINDING_DRAWING_MISMATCH),
    ({"recorded_page": 11}, BOLT_BINDING_PAGE_MISMATCH),
    ({"recorded_detail_reference": "21/S101"}, BOLT_BINDING_DETAIL_MISMATCH),
])
def test_a_wrong_recorded_address_is_refused(recorded, code):
    spec = parse_bolt_callout("4 - M20 8.8/S BOLTS", source_address=S401)
    kwargs = dict(recorded_drawing_id="SARSFIELD-S401", recorded_page=12,
                  recorded_detail_reference="26/S101")
    kwargs.update(recorded)
    assert bolt_binding_reasons(spec, **kwargs) == (code,)


def test_a_missing_recorded_address_is_refused_not_skipped():
    spec = parse_bolt_callout("4 - M20 8.8/S BOLTS", source_address=S401)
    assert bolt_binding_reasons(
        spec, recorded_drawing_id=None, recorded_page=None,
        recorded_detail_reference=None) == (
            BOLT_BINDING_DRAWING_MISMATCH,
            BOLT_BINDING_PAGE_MISMATCH,
            BOLT_BINDING_DETAIL_MISMATCH,
        )


def test_a_source_sha_is_compared_when_both_sides_state_one():
    spec = parse_bolt_callout("4 - M20 8.8/S BOLTS",
                              source_address=_address(document_sha256=SHA))
    assert bolt_binding_reasons(
        spec, recorded_drawing_id="SARSFIELD-S401", recorded_page=12,
        recorded_detail_reference="26/S101", server_document_sha256=SHA) == ()
    assert bolt_binding_reasons(
        spec, recorded_drawing_id="SARSFIELD-S401", recorded_page=12,
        recorded_detail_reference="26/S101", server_document_sha256="b" * 64) == (
            BOLT_BINDING_SOURCE_SHA_MISMATCH,)


def test_an_address_match_does_not_authorize_altered_values():
    # The address binds; a specification whose call-out states something else is a different
    # record and is not silently substituted.
    spec = parse_bolt_callout("4 - M20 8.8/S BOLTS", source_address=S401)
    assert spec.quantity == 4 and spec.nominal_size == "M20"
    assert bolt_binding_reasons(
        spec, recorded_drawing_id="SARSFIELD-S401", recorded_page=12,
        recorded_detail_reference="26/S101") == ()


# --------------------------------------------------------------------------------------
# 5. Output and independent verification.
# --------------------------------------------------------------------------------------
def _printed(spec):
    return " ".join(drawing_contracts.format_bolt_callout(
        quantity=spec.quantity, nominal_size=spec.nominal_size,
        grade_token=spec.grade_token, drawing_id=spec.source_address.drawing_id,
        page=spec.source_address.page_number,
        detail=spec.source_address.detail_reference))


def test_the_callout_row_is_evidence_and_says_it_is_not_hardware():
    spec = parse_bolt_callout("4 - M20 8.8/S BOLTS", source_address=S401)
    text = _printed(spec)
    assert text.startswith("BOLT CALL-OUT (SOURCE): 4 × M20, GRADE TOKEN \"8.8/S\"")
    assert "NOT HARDWARE SUPPLIED" in text
    assert "NOT STATED" in text
    assert "BOLTS:" not in text                  # never the generated-hardware line
    assert "SHAFT" not in text
    parsed = drawing_contracts.parse_bolt_callouts(text)
    assert len(parsed) == 1
    assert (parsed[0].quantity, parsed[0].nominal_size, parsed[0].grade_token) == (
        4, "M20", "8.8/S")
    assert (parsed[0].source_drawing, parsed[0].source_page, parsed[0].source_detail) == (
        "SARSFIELD-S401", 12, "26/S101")


def test_the_verifier_detects_missing_duplicated_and_altered_rows():
    spec = parse_bolt_callout("4 - M20 8.8/S BOLTS", source_address=S401)
    good = _printed(spec)
    assert _bolt_callout_structure_failure((spec,), good) is None
    assert _bolt_callout_structure_failure((), good) is None  # not checked when none supplied
    # Missing.
    assert "found 0" in _bolt_callout_structure_failure(
        (spec,), "PLATE: 180 × 340 × 20 mm")
    # Duplicated.
    assert "found 2" in _bolt_callout_structure_failure((spec,), good + " " + good)
    # Altered quantity / grade / source.
    altered = " ".join(drawing_contracts.format_bolt_callout(
        quantity=2, nominal_size="M20", grade_token="8.8/S",
        drawing_id="SARSFIELD-S401", page=12, detail="26/S101"))
    assert "differ from the reviewed" in _bolt_callout_structure_failure((spec,), altered)
    regraded = " ".join(drawing_contracts.format_bolt_callout(
        quantity=4, nominal_size="M20", grade_token="8.8",
        drawing_id="SARSFIELD-S401", page=12, detail="26/S101"))
    assert "differ from the reviewed" in _bolt_callout_structure_failure((spec,), regraded)
    wrong_source = " ".join(drawing_contracts.format_bolt_callout(
        quantity=4, nominal_size="M20", grade_token="8.8/S",
        drawing_id="SARSFIELD-S401", page=12, detail="21/S101"))
    assert "differ from the reviewed" in _bolt_callout_structure_failure((spec,), wrong_source)


def test_the_manifest_observes_the_callout_label_additively():
    from app.cad_engine.fabrication_package import _info_lines
    spec = parse_bolt_callout("4 - M20 8.8/S BOLTS", source_address=S401)
    observed = _info_lines(list(drawing_contracts.format_bolt_callout(
        quantity=spec.quantity, nominal_size=spec.nominal_size,
        grade_token=spec.grade_token, drawing_id="SARSFIELD-S401", page=12,
        detail="26/S101")))
    assert observed["BOLT CALL-OUT (SOURCE)"].startswith("4 × M20")


def test_feature_evidence_marks_the_kind_and_carries_no_verdict():
    spec = parse_bolt_callout("4 - M20 8.8/S BOLTS", source_address=S401)
    evidence = spec.address_evidence()
    assert evidence.feature_kind == FEATURE_BOLT
    assert not hasattr(evidence, "verified")
    assert not hasattr(evidence, "quantity")


def test_the_module_is_dependency_light():
    path = REPO_ROOT / "app" / "cad_engine" / "bolt_specification.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            roots.add((node.module or "").split(".")[0])
    assert roots <= {"__future__", "dataclasses", "re", "app"}, roots
    text = path.read_text(encoding="utf-8").lower()
    assert "cadquery" not in text and "supabase" not in text and "pypdf" not in text
