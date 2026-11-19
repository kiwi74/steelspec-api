"""M2 re-audit F3 and F4 (20 Nov 2026).

F3: ``status_for_value`` with no status must not call an empty value FACT.
F4: a confirmation value is compared type-strictly (``True`` is not ``1``).
"""
from __future__ import annotations

import dataclasses
import math

import pytest

from app.cad_engine import human_decision as hd
from app.cad_engine.evidence_vocabulary import (
    ConfirmationRefused,
    confirmation_values_match,
)
from app.cad_engine.field_evidence_status import (
    FACT,
    NOT_ESTABLISHED,
    status_for_value,
)
from app.cad_engine.geometry_evidence import (
    GeometrySource,
    confirmed_field,
    fact_field,
)
from tests.confirmation_test_support import synthetic_confirmation
from tests.test_evidence_vocabulary import _engineering_decision


def _source() -> GeometrySource:
    return GeometrySource(
        source_id="S401-12", file_name="S401.pdf", role="DESIGN_DRAWING",
        drawing_number="S401", page_number=12)


# ------------------------------------------------------------------------- F3
@pytest.mark.parametrize(
    "value", [None, "", " ", "\t\n", [], (), {}, set(), frozenset()])
def test_empty_values_are_not_established_without_a_status(value):
    assert status_for_value(value) == NOT_ESTABLISHED


@pytest.mark.parametrize(
    "value", [0, 0.0, False, "0", "x", [0], [""], {"a": None}, 12, 3.5])
def test_real_looking_values_keep_the_legacy_fact_without_a_status(value):
    # 0 and False are real printed values; a container with content is not empty.
    assert status_for_value(value) == FACT


@pytest.mark.parametrize("value", ["", [], {}, None])
def test_empty_value_with_a_recognised_status_keeps_that_status(value):
    # A supplied, recognised status still wins; F3 only governs the no-status path.
    assert status_for_value(value, stated_status="A_PRINTED_FACT") == FACT


@pytest.mark.parametrize("value", ["", [], 12])
def test_empty_value_with_unrecognised_status_stays_closed(value):
    assert status_for_value(value, stated_status="bogus") == NOT_ESTABLISHED


@pytest.mark.parametrize("value", ["", "  ", []])
def test_empty_classification_path_is_closed_too(value):
    assert status_for_value(value, classification="bogus") == NOT_ESTABLISHED


# ------------------------------------------------------------------------- F4
SAME = [
    (1, 1), (1, 1.0), (1.0, 1), (12, 12.0), (0, 0.0), ("8.8/S", "8.8/S"),
    (True, True), (False, False), (None, None), ("", ""),
    ([1, 2], [1, 2]), ((1, 2), (1, 2)), ({"a": 1}, {"a": 1.0}),
]
DIFFERENT = [
    (True, 1), (False, 0), (True, 1.0), (True, "True"), (1, "1"), (1.0, "1.0"),
    (None, 0), (None, ""), (None, False), (" 8.8/S", "8.8/S"),
    ("8.8/s", "8.8/S"), (1, 2), ([True], [1]), ([1], (1,)), ([1, 2], [1]),
    ({"a": True}, {"a": 1}), ({"a": 1}, {"b": 1}), ({"a": 1}, [1]),
    (math.nan, math.nan), (math.nan, 1),
]


@pytest.mark.parametrize("a,b", SAME)
def test_matching_values(a, b):
    assert confirmation_values_match(a, b)
    assert confirmation_values_match(b, a)


@pytest.mark.parametrize("a,b", DIFFERENT)
def test_non_matching_values(a, b):
    assert not confirmation_values_match(a, b)
    assert not confirmation_values_match(b, a)


def test_other_types_match_only_the_same_type():
    class Liar:
        def __eq__(self, other):
            return True

    class Plain:
        pass

    assert not confirmation_values_match(Liar(), Plain())
    assert not confirmation_values_match(Plain(), Liar())


def test_fact_field_refuses_a_flag_confirmation_for_a_count():
    record = synthetic_confirmation(field="count", value=True, entity_id="P1")
    with pytest.raises(ConfirmationRefused, match="CONFIRMATION_VALUE_MISMATCH"):
        fact_field("MEMBER", "P1", "count", 1, source=_source(),
                   confirmation=record, project_id="P-SYNTHETIC")


def test_confirmed_field_refuses_a_count_confirmation_for_a_flag():
    record = synthetic_confirmation(field="galvanised", value=1, entity_id="P1")
    with pytest.raises(ConfirmationRefused, match="CONFIRMATION_VALUE_MISMATCH"):
        confirmed_field("MEMBER", "P1", "galvanised", True, source=_source(),
                        confirmation=record, project_id="P-SYNTHETIC")


def test_confirmed_field_accepts_a_numerically_equal_size():
    record = synthetic_confirmation(field="thickness", value=12, entity_id="P1")
    field = confirmed_field("PART", "P1", "thickness", 12.0, source=_source(),
                            confirmation=record, project_id="P-SYNTHETIC")
    assert field.user_facing_status == "CONFIRMED"


def test_geometry_field_construction_refuses_a_type_mismatch():
    good = fact_field(
        "MEMBER", "P1", "count", True, source=_source(),
        confirmation=synthetic_confirmation(
            field="count", value=True, entity_id="P1"),
        project_id="P-SYNTHETIC")
    assert good.user_facing_status == "CONFIRMED"
    with pytest.raises(ConfirmationRefused, match="CONFIRMATION_VALUE_MISMATCH"):
        dataclasses.replace(good, value=1)


def test_decision_value_override_may_not_swap_a_number_for_a_flag():
    decision = _engineering_decision(verified=True)
    decision = dataclasses.replace(decision, response_value=1)
    with pytest.raises(ConfirmationRefused, match="CONFIRMATION_VALUE_MISMATCH"):
        hd.confirmation_from_decision(decision, value=True)
    ok = hd.confirmation_from_decision(decision, value=1.0)
    assert ok.valid


def test_promotion_path_refuses_a_flag_confirmation_for_a_count():
    """The promotion adapter compares confirmation and claim values type-strictly."""
    from app.cad_engine import evidence_promotion as ep
    from app.cad_engine.evidence_vocabulary import promotion_to_user_facing
    from tests.test_evidence_vocabulary import SHA

    source = ep.SourceAddress(
        source_id="synthetic-source", file_name="source.pdf",
        role="DESIGN_STRUCTURAL", sha256=SHA, page_number=12,
        drawing_number="S401", revision="E", detail_reference="24/S101",
        bbox=(10.0, 20.0, 30.0, 40.0))
    context = ep.PromotionContext(
        admitted_source_ids=frozenset({"synthetic-source"}),
        entity_details={"SS-PT-T1": frozenset({"24/S101"})})

    def run(claim_value, confirmed_value):
        decision = ep.evaluate_claim(
            ep.EvidenceClaim(
                entity_type="PART", entity_id="SS-PT-T1", field="outline_thickness_mm",
                value=claim_value, source_status="A_PRINTED_FACT",
                authority=ep.AUTHORITY_SOURCE_SUPPORTED, source=source,
                supporting_text="180x70x1 CLEAT", method="OCR_CALLOUT",
                detail_scope="24/S101", origin="TEST",
                confirmation=synthetic_confirmation(
                    field="outline_thickness_mm", value=confirmed_value,
                    entity_id="SS-PT-T1")),
            context)
        return promotion_to_user_facing(decision, project_id="P-SYNTHETIC")

    refused = run(1, True)
    assert refused.status == "UNRESOLVED"
    assert refused.reason == "CONFIRMATION_VALUE_MISMATCH"
    assert run(1, 1.0).status == "CONFIRMED"
