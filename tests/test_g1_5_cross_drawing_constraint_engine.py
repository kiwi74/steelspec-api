"""G1.5 Slice 1 — cross-drawing relationship and constraint engine tests."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import app.cad_engine.cross_drawing_constraint_engine as engine
from app.cad_engine.a006_source_registry import DEFAULT_SOURCE_REGISTRY
from app.cad_engine.cross_drawing_constraint_engine import (
    APPLICABILITY_DIRECT,
    APPLICABILITY_INFERRED,
    CONFIDENCE_HIGH,
    CONFIDENCE_MEDIUM,
    CONSTRAINT_APPLICABILITY,
    CONSTRAINT_DIFFERENCE,
    CONSTRAINT_EQUAL,
    CONSTRAINT_GRID_SPAN,
    CONSTRAINT_MEMBER_LENGTH,
    CONSTRAINT_SUM,
    CrossDrawingRefused,
    DrawingAppearance,
    EvidenceReading,
    Constraint,
    MATCH_DETAIL_BUBBLE,
    MATCH_EXPLICIT_PRINTED_REFERENCE,
    MATCH_GRAPHICAL_PROXIMITY,
    MATCH_PLAN_LABEL,
    MATCH_SCHEDULE_MARK,
    MATCH_SECTION_ONLY,
    MATCH_RELATED,
    MATCH_SAME_ENTITY,
    MATCH_SAME_FEATURE,
    SCOPE_MEMBER,
    SCOPE_PLAN,
    admit_source,
    combine_field_readings,
    evaluate_constraints,
    match_appearances,
    reconcile_cross_drawing,
    to_geometry_fields,
)
from app.cad_engine.field_evidence_status import (
    CONFLICTED,
    DERIVED,
    FACT,
    INFERENCE,
    NOT_ESTABLISHED,
)
from app.cad_engine.geometry_evidence import GeometrySource
from app.cad_engine.member_geometry_reconstruction import (
    DimensionChainRequest,
    DimensionSegment,
)

STRUCT = DEFAULT_SOURCE_REGISTRY.by_id("a006-design-structural-38958")
A1 = DEFAULT_SOURCE_REGISTRY.by_id("a006-design-architectural-a1-160318")
A3 = DEFAULT_SOURCE_REGISTRY.by_id("a006-design-architectural-a3-160318")
assert STRUCT and A1 and A3


def _source(registered, drawing, page, revision, detail=None):
    return GeometrySource(
        source_id=registered.source_id,
        file_name=registered.file_name,
        role=registered.role,
        drawing_number=drawing,
        page_number=page,
        revision=revision,
        detail_reference=detail,
        document_sha256=registered.content_sha256)


S101 = _source(STRUCT, "S101", 4, "F")
S401 = _source(STRUCT, "S401", 12, "E", "38")
A1_P8 = _source(A1, "C-02.03", 8, "C")
A3_P57 = _source(A3, "C-07.74", 57, "B", "74")


def _appearance(
    appearance_id: str,
    printed_identity: str,
    role: str,
    basis: str,
    status: str,
    *,
    source: GeometrySource = S101,
    related=(),
):
    return DrawingAppearance(
        appearance_id=appearance_id,
        entity_kind="MEMBER",
        printed_identity=printed_identity,
        drawing_role=role,
        source=source,
        basis=basis,
        status=status,
        statement=f"{printed_identity} on {source.drawing_number}",
        related_printed_ids=tuple(related))


def _reading(
    reading_id: str,
    field: str,
    value,
    status: str,
    *,
    source: GeometrySource = S101,
    unit: str | None = "mm",
    statement: str = "test reading",
    calculation: str | None = None,
    applicability: str = APPLICABILITY_DIRECT,
    entity_id: str = "B17",
) -> EvidenceReading:
    return EvidenceReading(
        reading_id=reading_id,
        entity_id=entity_id,
        field=field,
        value=value,
        unit=unit,
        status=status,
        sources=(source,),
        statement=statement,
        calculation=calculation,
        applicability=applicability)


def _chain(*, member_id: str | None = "B17", source_id: str = STRUCT.source_id):
    first = DimensionSegment(
        segment_id="SEG-1", start_reference="A", end_reference="B",
        value=200, unit="mm", source_id=source_id,
        citation="S101 page 4 rev F")
    second = DimensionSegment(
        segment_id="SEG-2", start_reference="B", end_reference="C",
        value=180, unit="mm", source_id=source_id,
        citation="S101 page 4 rev F")
    return DimensionChainRequest(
        chain_id="CHAIN-1", member_id=member_id, axis="Z",
        start_reference="A", end_reference="C",
        segments=(first, second))


# --------------------------------------------------------------------------------------
# Matching policy
# --------------------------------------------------------------------------------------
def test_match_policy_rejects_section_only_decided_claim():
    appearance = _appearance(
        "A1", "250PFC", "SCHEDULE", MATCH_SECTION_ONLY, FACT)
    with pytest.raises(CrossDrawingRefused) as exc:
        match_appearances((appearance,))
    assert exc.value.code == "MATCH_POLICY_VIOLATION"


def test_match_policy_rejects_graphical_decided_claim():
    appearance = _appearance(
        "A1", "B17", "PLAN", MATCH_GRAPHICAL_PROXIMITY, FACT)
    with pytest.raises(CrossDrawingRefused) as exc:
        match_appearances((appearance,))
    assert exc.value.code == "MATCH_POLICY_VIOLATION"


def test_section_only_is_related_not_identity():
    appearances = (
        _appearance("A1", "250PFC", "SCHEDULE", MATCH_SECTION_ONLY, INFERENCE),
        _appearance("A2", "250PFC", "PLAN", MATCH_SECTION_ONLY, INFERENCE),
    )
    matches = match_appearances(appearances)
    assert len(matches) == 1
    assert matches[0].match_status == MATCH_RELATED
    assert matches[0].evidence_status == INFERENCE
    assert matches[0].instance_status != "ESTABLISHED"


def test_graphical_proximity_is_related_and_never_a_coordinate():
    appearance = _appearance(
        "A1", "B17", "PLAN", MATCH_GRAPHICAL_PROXIMITY, INFERENCE)
    match = match_appearances((appearance,))[0]
    assert match.match_status == MATCH_RELATED
    assert match.evidence_status == INFERENCE
    assert match.quantity_status == "NOT_ESTABLISHED"


def test_schedule_and_plan_establish_design_identity_not_instance_or_quantity():
    appearances = (
        _appearance("A1", "B17", "SCHEDULE", MATCH_SCHEDULE_MARK, FACT),
        _appearance("A2", "B17", "PLAN", MATCH_PLAN_LABEL, INFERENCE),
    )
    match = match_appearances(appearances)[0]
    assert match.match_status == MATCH_SAME_ENTITY
    assert match.evidence_status == FACT
    assert match.confidence == CONFIDENCE_HIGH
    assert match.instance_status == "UNRESOLVED"
    assert match.quantity_status == "NOT_ESTABLISHED"
    assert any("plan label" in item for item in match.unresolved_conditions)


def test_plan_label_alone_is_inferred_identity():
    match = match_appearances((
        _appearance("A1", "B17", "PLAN", MATCH_PLAN_LABEL, INFERENCE),
    ))[0]
    assert match.match_status == MATCH_SAME_ENTITY
    assert match.evidence_status == INFERENCE
    assert match.confidence == CONFIDENCE_MEDIUM
    assert match.instance_status == "UNRESOLVED"


def test_explicit_detail_callout_establishes_same_feature():
    match = match_appearances((
        _appearance(
            "A1", "38/S401", "DETAIL", MATCH_EXPLICIT_PRINTED_REFERENCE,
            FACT, source=S401),
    ))[0]
    assert match.match_status == MATCH_SAME_FEATURE
    assert match.evidence_status == FACT
    assert match.instance_status == "FEATURE_BOUND"


def test_detail_bubble_is_not_the_actual_detail():
    match = match_appearances((
        _appearance("A1", "38/S101", "DETAIL", MATCH_DETAIL_BUBBLE, INFERENCE),
    ))[0]
    assert match.match_status == MATCH_RELATED
    assert match.evidence_status == INFERENCE


# --------------------------------------------------------------------------------------
# Source admission
# --------------------------------------------------------------------------------------
def test_source_admission_accepts_registered_design_source():
    assert admit_source(S101) is S101


def test_source_admission_refuses_comparison_and_prohibited_source():
    comparison = GeometrySource(
        source_id="a006-comparison-assy", file_name="ASSY.pdf",
        role="ASSEMBLY_COMPARISON", drawing_number="X", page_number=1,
        revision="A")
    with pytest.raises(CrossDrawingRefused) as exc:
        admit_source(comparison)
    assert exc.value.code == "PROHIBITED_SOURCE"


def test_source_admission_refuses_unknown_source():
    unknown = GeometrySource(
        source_id="not-registered", file_name="design.pdf",
        role="DESIGN_STRUCTURAL", drawing_number="X", page_number=1,
        revision="A")
    with pytest.raises(CrossDrawingRefused) as exc:
        admit_source(unknown)
    assert exc.value.code == "SOURCE_NOT_ADMITTED"


def test_source_admission_refuses_sha_mismatch():
    bad = GeometrySource(
        source_id=STRUCT.source_id, file_name=STRUCT.file_name,
        role=STRUCT.role, drawing_number="S101", page_number=4,
        revision="F", document_sha256="0" * 64)
    with pytest.raises(CrossDrawingRefused) as exc:
        admit_source(bad)
    assert exc.value.code == "SOURCE_SHA_MISMATCH"


def test_source_admission_refuses_role_and_identity_mismatch():
    wrong_role = GeometrySource(
        source_id=STRUCT.source_id, file_name=STRUCT.file_name,
        role="DESIGN_ARCHITECTURAL", drawing_number="S101", page_number=4,
        revision="F")
    with pytest.raises(CrossDrawingRefused) as exc:
        admit_source(wrong_role)
    assert exc.value.code == "SOURCE_ROLE_MISMATCH"

    wrong_file = GeometrySource(
        source_id=STRUCT.source_id, file_name="other.pdf",
        role=STRUCT.role, drawing_number="S101", page_number=4, revision="F")
    with pytest.raises(CrossDrawingRefused) as exc:
        admit_source(wrong_file)
    assert exc.value.code == "SOURCE_IDENTITY_MISMATCH"


# --------------------------------------------------------------------------------------
# Dimension chains: member-assigned versus plan-level
# --------------------------------------------------------------------------------------
def test_dimension_chain_reuse_sum_is_derived():
    constraint = Constraint(
        constraint_id="C-SUM", kind=CONSTRAINT_SUM, target_field="length",
        scope=SCOPE_MEMBER, dimension_chain=_chain(), sources=(S101,))
    result = evaluate_constraints((), (constraint,))[0]
    assert result.arithmetic_status == "COMPLETE"
    assert result.final_status == DERIVED
    assert result.value == 380
    assert result.admitted is True
    assert result.calculation
    assert result.sources


def test_plan_level_chain_cannot_be_a_member_length():
    plan_chain = _chain(member_id=None)
    with pytest.raises(CrossDrawingRefused) as exc:
        Constraint(
            constraint_id="C-LEN-BAD", kind=CONSTRAINT_MEMBER_LENGTH,
            target_field="length", scope=SCOPE_MEMBER,
            dimension_chain=plan_chain, sources=(A1_P8,))
    assert exc.value.code == "PLAN_LEVEL_CHAIN_IS_NOT_MEMBER_LENGTH"

    with pytest.raises(CrossDrawingRefused) as exc:
        Constraint(
            constraint_id="C-SUM-BAD", kind=CONSTRAINT_SUM,
            target_field="length", scope=SCOPE_MEMBER,
            dimension_chain=plan_chain, sources=(A1_P8,))
    assert exc.value.code == "PLAN_LEVEL_CHAIN_IS_NOT_MEMBER_LENGTH"


def test_grid_span_is_plan_evidence_not_a_member_length():
    constraint = Constraint(
        constraint_id="C-GRID", kind=CONSTRAINT_GRID_SPAN,
        target_field="grid_span", scope=SCOPE_PLAN,
        dimension_chain=_chain(member_id=None, source_id=A1.source_id),
        sources=(A1_P8,))
    result = evaluate_constraints((), (constraint,))[0]
    assert result.final_status == DERIVED
    assert result.value == 380
    assert result.target_field == "grid_span"

    with pytest.raises(CrossDrawingRefused) as exc:
        Constraint(
            constraint_id="C-GRID-BAD", kind=CONSTRAINT_GRID_SPAN,
            target_field="length", scope=SCOPE_PLAN,
            dimension_chain=_chain(member_id=None, source_id=A1.source_id),
            sources=(A1_P8,))
    assert exc.value.code == "GRID_SPAN_IS_NOT_MEMBER_LENGTH"


# --------------------------------------------------------------------------------------
# Arithmetic versus applicability
# --------------------------------------------------------------------------------------
def _difference_constraint(applicability: str = APPLICABILITY_DIRECT):
    upper = _reading("R-UPPER", "upper_level", 22880.0, FACT)
    lower = _reading(
        "R-LOWER", "lower_level", 22500.0, FACT,
        applicability=applicability)
    constraint = Constraint(
        constraint_id="C-DIFF", kind=CONSTRAINT_DIFFERENCE,
        target_field="length", input_reading_ids=("R-UPPER", "R-LOWER"),
        scope=SCOPE_MEMBER, sources=(S101,))
    return (upper, lower), constraint


def test_arithmetic_complete_and_applicable_is_derived():
    readings, constraint = _difference_constraint()
    result = evaluate_constraints(readings, (constraint,))[0]
    assert result.arithmetic_status == "COMPLETE"
    assert result.final_status == DERIVED
    assert result.value == 380
    assert result.admitted is True


def test_arithmetic_complete_but_inapplicable_remains_inference():
    readings, constraint = _difference_constraint(APPLICABILITY_INFERRED)
    result = evaluate_constraints(readings, (constraint,))[0]
    assert result.arithmetic_status == "COMPLETE"
    assert result.final_status == INFERENCE
    assert result.value == 380
    assert result.admitted is False
    fields = to_geometry_fields((result,), entity_id="B17")
    assert fields[0].status == INFERENCE
    assert fields[0].value == 380
    assert fields[0].established is False


# --------------------------------------------------------------------------------------
# Missing and conflicting evidence
# --------------------------------------------------------------------------------------
def test_missing_member_length_is_not_established():
    constraint = Constraint(
        constraint_id="C-LEN", kind=CONSTRAINT_MEMBER_LENGTH,
        target_field="length", scope=SCOPE_MEMBER, sources=(S101,))
    result = evaluate_constraints((), (constraint,))[0]
    assert result.final_status == NOT_ESTABLISHED
    assert result.value is None
    assert result.missing
    assert result.arithmetic_status == "INCOMPLETE"


def test_difference_with_one_reading_is_incomplete():
    reading = _reading("R-UPPER", "upper_level", 22880.0, FACT)
    constraint = Constraint(
        constraint_id="C-DIFF", kind=CONSTRAINT_DIFFERENCE,
        target_field="length", input_reading_ids=("R-UPPER",),
        scope=SCOPE_MEMBER, sources=(S101,))
    result = evaluate_constraints((reading,), (constraint,))[0]
    assert result.final_status == NOT_ESTABLISHED
    assert result.missing


def test_conflicting_facts_are_conflicted_without_a_winner():
    left = _reading("R-A", "length", 380.0, FACT, source=S101)
    right = _reading("R-B", "length", 400.0, FACT, source=S401)
    combined = combine_field_readings("length", (left, right))
    assert combined.status == CONFLICTED
    assert combined.value is None
    assert combined.conflicts
    sources = {(item.source_id, item.drawing_number) for item in combined.sources}
    assert (S101.source_id, "S101") in sources
    assert (S401.source_id, "S401") in sources
    assert [item.reading_id for item in combined.facts_preserved] == [
        "R-A", "R-B"]


def test_conflict_propagates_to_a_dependent_constraint():
    left = _reading("R-A", "section", "250x250x8 SHS", FACT, source=S101)
    right = _reading("R-B", "section", "250 SHS", FACT, source=S401)
    first = Constraint(
        constraint_id="C-SECTION", kind=CONSTRAINT_EQUAL,
        target_field="section", input_reading_ids=("R-A", "R-B"),
        sources=(S101, S401))
    second = Constraint(
        constraint_id="C-APPLY", kind=CONSTRAINT_APPLICABILITY,
        target_field="applicability", depends_on=("C-SECTION",),
        sources=(S101, S401))
    results = evaluate_constraints(
        (left, right), (first, second), entity_id="B17")
    by_id = {result.constraint_id: result for result in results}
    assert by_id["C-SECTION"].final_status == CONFLICTED
    assert by_id["C-APPLY"].final_status == CONFLICTED
    assert "C-SECTION" in by_id["C-APPLY"].propagated_from


# --------------------------------------------------------------------------------------
# Explicit FACT plus INFERENCE
# --------------------------------------------------------------------------------------
def test_explicit_fact_plus_inference_preserves_fact_and_inference_separately():
    fact = _reading(
        "R-FACT", "section", "250x250x8 SHS", FACT, source=S101)
    inference = _reading(
        "R-INF", "section", "250x250x8 SHS", INFERENCE, source=A1_P8)
    combined = combine_field_readings("section", (fact, inference))
    assert combined.status == FACT
    assert combined.value == "250x250x8 SHS"
    assert combined.decisive_reading_id == "R-FACT"
    assert combined.admitted is True
    assert [item.reading_id for item in combined.inferences_preserved] == [
        "R-INF"]
    assert [item.reading_id for item in combined.facts_preserved] == [
        "R-FACT"]
    assert combined.inference_corroborates_fact is False

    constraint = Constraint(
        constraint_id="C-SECTION", kind=CONSTRAINT_EQUAL,
        target_field="section", input_reading_ids=("R-FACT", "R-INF"),
        sources=(S101, A1_P8))
    result = evaluate_constraints((fact, inference), (constraint,))[0]
    assert result.final_status == FACT
    assert result.value == "250x250x8 SHS"
    assert result.admitted is True
    assert [item.reading_id for item in result.inferences_preserved] == [
        "R-INF"]


def test_explicit_fact_and_disagreeing_inference_are_conflicted():
    fact = _reading("R-FACT", "section", "250x250x8 SHS", FACT, source=S101)
    inference = _reading("R-INF", "section", "250 SHS", INFERENCE, source=S401)
    combined = combine_field_readings("section", (fact, inference))
    assert combined.status == CONFLICTED
    assert combined.value is None
    assert combined.inferences_preserved
    assert [item.reading_id for item in combined.facts_preserved] == [
        "R-FACT"]
    assert combined.inference_corroborates_fact is False


def test_multiple_inferences_agreeing_are_not_promoted():
    first = _reading("R-I1", "grid", "J-K", INFERENCE, source=A1_P8)
    second = _reading("R-I2", "grid", "J-K", INFERENCE, source=S101)
    combined = combine_field_readings("grid", (first, second))
    assert combined.status == INFERENCE
    assert combined.admitted is False
    assert combined.inference_corroborates_fact is False


# --------------------------------------------------------------------------------------
# Reconciliation and determinism
# --------------------------------------------------------------------------------------
def _reconcile_b17():
    appearances = (
        _appearance("A1", "B17", "SCHEDULE", MATCH_SCHEDULE_MARK, FACT),
        _appearance("A2", "B17", "PLAN", MATCH_PLAN_LABEL, INFERENCE),
    )
    readings = (
        _reading("R-SECTION", "section", "250x250x8 SHS", FACT),
    )
    constraints = (
        Constraint(
            constraint_id="C-SECTION", kind=CONSTRAINT_EQUAL,
            target_field="section", input_reading_ids=("R-SECTION",),
            sources=(S101,)),
    )
    return reconcile_cross_drawing(
        "B17", appearances, readings, constraints)


def test_reconcile_is_deterministic_and_traceable():
    first = _reconcile_b17()
    second = _reconcile_b17()
    assert first.as_mapping() == second.as_mapping()
    mapping = first.as_mapping()
    assert mapping["schema"] == "steelspec-cross-drawing-constraint-1"
    assert mapping["entity_id"] == "B17"
    assert mapping["matches"]
    assert mapping["fields"]
    assert mapping["fields"][0]["status"] == FACT
    assert mapping["fields"][0]["source"]["drawing_number"] == "S101"
    assert mapping["fields"][0]["source"]["revision"] == "F"
    assert "approval" not in mapping
    assert "fabrication_permission" not in mapping
    assert "cad_permitted" not in mapping


def test_reconcile_rejects_reading_entity_mismatch():
    appearances = (
        _appearance("A1", "B17", "SCHEDULE", MATCH_SCHEDULE_MARK, FACT),
    )
    reading = _reading(
        "R-ST2", "section", "250PFC", FACT, entity_id="ST2")
    with pytest.raises(CrossDrawingRefused) as exc:
        reconcile_cross_drawing("B17", appearances, (reading,), ())
    assert exc.value.code == "READING_ENTITY_MISMATCH"


def test_reconcile_rejects_unrepresented_entity():
    appearances = (
        _appearance("A1", "ST2", "SECTION", MATCH_EXPLICIT_PRINTED_REFERENCE,
                    FACT),
    )
    with pytest.raises(CrossDrawingRefused) as exc:
        reconcile_cross_drawing("B17", appearances, (), ())
    assert exc.value.code == "ENTITY_NOT_REPRESENTED"


# --------------------------------------------------------------------------------------
# Engine purity
# --------------------------------------------------------------------------------------
def test_engine_source_has_no_direct_io_or_cad_imports():
    source = Path(engine.__file__).read_text(encoding="utf-8")
    for forbidden in (
            "import requests", "import httpx", "import supabase",
            "import cadquery", "import sqlite3", "import psycopg",
            "open(", "Path(", "urlopen", "socket."):
        assert forbidden not in source, forbidden


def test_public_output_mapping_is_json_serializable():
    mapping = _reconcile_b17().as_mapping()
    json.dumps(mapping, sort_keys=True)
