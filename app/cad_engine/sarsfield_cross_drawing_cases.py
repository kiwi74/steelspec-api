"""G1.5 Slice 2 — Sarsfield B17/ST2 cross-drawing case adapters.

This module connects the generic G1.5 cross-drawing constraint engine to the
existing G1.1 B17 reconstruction and G1.4 Sarsfield feature reconstructions.
It is an adapter, not a second reconstruction engine:

* it reads only the public outputs of G1.1/G1.4;
* it creates ``DrawingAppearance``, ``EvidenceReading`` and ``Constraint``
  values from those outputs;
* it calls the G1.5 engine;
* it preserves every unresolved condition and never creates an approval or a
  fabrication permission.

No PDF, file, database, storage or network I/O is performed here.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.cross_drawing_constraint_engine import (
    APPLICABILITY_DIRECT,
    APPLICABILITY_INFERRED,
    CONFIDENCE_HIGH,
    CONSTRAINT_DIFFERENCE,
    CONSTRAINT_EQUAL,
    CONSTRAINT_GRID_SPAN,
    CONSTRAINT_MEMBER_LENGTH,
    CONSTRAINT_MEMBERSHIP,
    CONSTRAINT_ORIENTATION,
    CONSTRAINT_START_END,
    CONSTRAINT_SUM,
    CrossDrawingReconciliation,
    Constraint,
    ConstraintResult,
    DrawingAppearance,
    EntityMatch,
    EvidenceReading,
    MATCH_DETAIL_BUBBLE,
    MATCH_DETAIL_CALLOUT,
    MATCH_DETAIL_GROUP,
    MATCH_ELEVATION_LABEL,
    MATCH_EXPLICIT_PRINTED_REFERENCE,
    MATCH_LOCATION_AND_TYPE,
    MATCH_PLAN_LABEL,
    MATCH_SCHEDULE_MARK,
    MATCH_SECTION_ONLY,
    MATCH_AMBIGUOUS,
    SCOPE_MEMBER,
    SCOPE_PLAN,
    combine_field_readings,
    match_appearances,
    reconcile_cross_drawing,
)
from app.cad_engine.feature_reconstruction import (
    FeatureField,
    FeatureReconstruction,
)
from app.cad_engine.field_evidence_status import (
    CONFLICTED,
    DERIVED,
    ENGINEERING_APPROVAL_REQUIRED,
    FACT,
    INFERENCE,
    NOT_ESTABLISHED,
    UNRESOLVED,
)
from app.cad_engine.geometry_evidence import GeometrySource
from app.cad_engine.member_geometry_reconstruction import (
    DimensionChainRequest,
    DimensionSegment,
    MemberReconstruction,
)
from app.cad_engine.sarsfield_feature_interpretations import (
    B17_FEATURE_TYPE,
    B17FeatureAdapter,
    ST2_FEATURE_TYPE,
    ST2FeatureReconstructor,
    default_sarsfield_design_sources,
)

__all__ = [
    "SarsfieldCrossDrawingCase",
    "build_b17_case",
    "build_b17_case_from_feature",
    "build_st2_case",
    "build_st2_case_from_feature",
]

B17_CASE_ID = "B17"
ST2_CASE_ID = "ST2"
_SCHEDULE_SHEETS = frozenset({"S101", "S102", "S103"})
_UNSET = object()


class SarsfieldCrossDrawingCase:
    """One B17 or ST2 case: the existing feature, the engine result and the
    four separate questions — design identity, physical instance, applicability
    and quantity."""

    def __init__(
        self,
        *,
        case_id: str,
        feature: FeatureReconstruction,
        reconciliation: CrossDrawingReconciliation,
        design_identity_match: EntityMatch,
        applicability_status: str,
    ) -> None:
        self.case_id = case_id
        self.feature = feature
        self.reconciliation = reconciliation
        self.design_identity_match = design_identity_match
        self.design_identity_status = design_identity_match.evidence_status
        self.physical_instance_status = design_identity_match.instance_status
        self.quantity_status = design_identity_match.quantity_status
        self.applicability_status = applicability_status
        unresolved = list(feature.unresolved_fields)
        unresolved.extend(str(item) for item in feature.blockers)
        unresolved.extend(design_identity_match.unresolved_conditions)
        self.unresolved_conditions = tuple(dict.fromkeys(unresolved))

    def result(self, field_name: str) -> ConstraintResult:
        for result in self.reconciliation.constraint_results:
            if result.target_field == field_name:
                return result
        raise KeyError(field_name)

    def field(self, field_name: str) -> ConstraintResult:
        return self.result(field_name)

    def field_status(self, field_name: str) -> str:
        return self.result(field_name).final_status

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": "steelspec-sarsfield-cross-drawing-case-1",
            "case_id": self.case_id,
            "design_identity_status": self.design_identity_status,
            "physical_instance_status": self.physical_instance_status,
            "applicability_status": self.applicability_status,
            "quantity_status": self.quantity_status,
            "unresolved_conditions": list(self.unresolved_conditions),
            "design_identity_match": self.design_identity_match.as_mapping(),
            "fields": {
                result.target_field: result.as_mapping()
                for result in sorted(
                    self.reconciliation.constraint_results,
                    key=lambda item: item.target_field)},
            "readings": [
                reading.as_mapping()
                for reading in sorted(
                    self.reconciliation.readings,
                    key=lambda item: item.reading_id)],
            "matches": [
                match.as_mapping()
                for match in sorted(
                    self.reconciliation.matches,
                    key=lambda item: item.match_id)],
            "conflicts": [
                conflict.as_mapping()
                for conflict in self.reconciliation.conflicts],
            "missing_information": [
                item.as_mapping()
                for item in self.reconciliation.missing_information],
            "notes": list(self.reconciliation.notes),
        }


# ======================================================================================
# Helpers
# ======================================================================================
def _field(feature: FeatureReconstruction, name: str) -> FeatureField:
    try:
        return feature.field(name)
    except KeyError as exc:
        raise ValueError(f"feature has no field {name!r}") from exc


def _fallback_source(feature: FeatureReconstruction) -> GeometrySource:
    for field in feature.fields:
        for source in field.all_sources:
            if source.drawing_number and source.page_number is not None:
                return source
    for source in feature.sources:
        if source.drawing_number and source.page_number is not None:
            return source
    raise ValueError("the feature carries no source with drawing/page provenance")


def _sources(
    field: FeatureField, fallback: GeometrySource,
) -> tuple[GeometrySource, ...]:
    values = tuple(
        source for source in field.all_sources
        if source.drawing_number and source.page_number is not None)
    return values or (fallback,)


def _statement(field: FeatureField) -> str:
    parts = []
    reason = field.geometry.reason
    if reason:
        parts.append(reason)
    if field.text:
        parts.append(field.text)
    if field.detail:
        parts.append(field.detail)
    if field.conflicts:
        parts.append("; ".join(field.conflicts))
    return " — ".join(dict.fromkeys(parts)) or field.field


def _reading(
    feature: FeatureReconstruction,
    name: str,
    *,
    entity_id: str,
    fallback: GeometrySource,
    applicability: str = APPLICABILITY_DIRECT,
    status: str | None = None,
    value: Any = _UNSET,
    statement: str | None = None,
    calculation: str | None = None,
    sources: Sequence[GeometrySource] | None = None,
) -> EvidenceReading:
    field = _field(feature, name)
    reading_status = status or field.status
    reading_value = field.value if value is _UNSET else value
    if reading_status == NOT_ESTABLISHED:
        reading_value = None
    reading_sources = tuple(sources or _sources(field, fallback))
    reading_statement = statement or _statement(field)
    reading_calculation = (
        calculation if calculation is not None else field.geometry.calculation)
    if reading_status == DERIVED and not reading_calculation:
        reading_calculation = reading_statement
    return EvidenceReading(
        reading_id=f"R-{entity_id}-{name}",
        entity_id=entity_id,
        field=name,
        value=reading_value,
        unit=field.unit,
        status=reading_status,
        sources=reading_sources,
        statement=reading_statement,
        calculation=reading_calculation,
        inputs=tuple(field.calculation_inputs),
        applicability=applicability)


def _free_reading(
    *,
    reading_id: str,
    entity_id: str,
    field: str,
    value: Any,
    status: str,
    source: GeometrySource,
    statement: str,
    calculation: str | None = None,
    unit: str | None = None,
    applicability: str = APPLICABILITY_DIRECT,
) -> EvidenceReading:
    """A reading that is not one of the feature's declared fields.

    It is used only for alternative interpretations that the existing feature
    records in derivations rather than as fields.  It never adds a new fact;
    it preserves the alternative as UNRESOLVED with its calculation.
    """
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


def _appearance(
    appearance_id: str,
    printed_identity: str,
    drawing_role: str,
    source: GeometrySource,
    basis: str,
    status: str,
    statement: str,
    *,
    entity_kind: str = "MEMBER",
    related: Sequence[str] = (),
) -> DrawingAppearance:
    return DrawingAppearance(
        appearance_id=appearance_id,
        entity_kind=entity_kind,
        printed_identity=printed_identity,
        drawing_role=drawing_role,
        source=source,
        basis=basis,
        status=status,
        statement=statement,
        related_printed_ids=tuple(related))


def _equal(
    entity_id: str,
    name: str,
    reading: EvidenceReading,
    *,
    kind: str = CONSTRAINT_EQUAL,
    scope: str = SCOPE_MEMBER,
    sources: Sequence[GeometrySource] | None = None,
    depends_on: Sequence[str] = (),
    expression: str | None = None,
) -> Constraint:
    return Constraint(
        constraint_id=f"C-{entity_id}-{name}",
        kind=kind,
        target_field=name,
        input_reading_ids=(reading.reading_id,),
        scope=scope,
        sources=tuple(sources or reading.sources),
        depends_on=tuple(depends_on),
        expression=expression)


def _conservative_match(
    match: EntityMatch, *, quantity_status: str,
) -> EntityMatch:
    conditions = list(match.unresolved_conditions)
    conditions.append("physical instance is not established")
    conditions.append("quantity is not established")
    return dataclasses.replace(
        match,
        instance_status="UNRESOLVED",
        quantity_status=quantity_status,
        unresolved_conditions=tuple(dict.fromkeys(conditions)))


def _main_match(
    appearances: Sequence[DrawingAppearance],
    matches: Sequence[EntityMatch],
    case_id: str,
) -> EntityMatch:
    by_id = {item.appearance_id: item for item in appearances}
    key = case_id.casefold()
    for match in matches:
        for appearance_id in match.appearance_ids:
            appearance = by_id.get(appearance_id)
            if appearance is None:
                continue
            related = {
                item.strip().casefold()
                for item in appearance.related_printed_ids}
            if appearance.identity_key == key or key in related:
                return match
        if match.entity_id.casefold() == key:
            return match
    raise ValueError(f"no match represents {case_id!r}")


def _replace_matches(
    reconciliation: CrossDrawingReconciliation,
    matches: Sequence[EntityMatch],
) -> CrossDrawingReconciliation:
    return dataclasses.replace(
        reconciliation, matches=tuple(sorted(matches, key=lambda item: item.match_id)))


def _preserve_calculations(
    reconciliation: CrossDrawingReconciliation,
) -> CrossDrawingReconciliation:
    """Carry a feature's recorded calculation onto a copied reading result.

    The generic EQUAL/MEMBER_LENGTH path can preserve the status and value but
    not the source feature's exact calculation string.  The adapter restores it
    from the reading; it adds no new calculation.
    """
    reading_by_field = {
        reading.field: reading for reading in reconciliation.readings}
    results = []
    for result in reconciliation.constraint_results:
        reading = reading_by_field.get(result.target_field)
        calculation = result.calculation
        statement = result.statement
        if reading is not None:
            if not calculation:
                calculation = reading.calculation
            if result.final_status in (FACT, DERIVED, INFERENCE):
                statement = reading.statement or result.statement
            elif reading.statement and reading.statement not in result.statement:
                statement = f"{result.statement} {reading.statement}"
        results.append(dataclasses.replace(
            result, calculation=calculation, statement=statement))
    return dataclasses.replace(
        reconciliation, constraint_results=tuple(results))


# ======================================================================================
# B17
# ======================================================================================
def _b17_grid_chain(source: GeometrySource) -> DimensionChainRequest:
    segment = DimensionSegment(
        segment_id="B17-GRID-J-K",
        start_reference="J",
        end_reference="K",
        value=2050.0,
        unit="mm",
        source_id=source.source_id,
        citation=source.citation)
    return DimensionChainRequest(
        chain_id="B17-GRID-J-K",
        member_id=None,
        axis="GRID_J_TO_K",
        start_reference="J",
        end_reference="K",
        segments=(segment,),
        description="Plan-level J-K grid span; never a B17 member length.")


def build_b17_case(
    member: MemberReconstruction,
    *,
    admitted_sources: Mapping[str, Mapping[str, Any]],
) -> SarsfieldCrossDrawingCase:
    """Wrap the existing G1.1 member reconstruction through G1.4 and G1.5."""
    feature = B17FeatureAdapter().reconstruct(
        member, admitted_sources=admitted_sources)
    return build_b17_case_from_feature(feature)


def build_b17_case_from_feature(
    feature: FeatureReconstruction,
) -> SarsfieldCrossDrawingCase:
    """Translate an already-built B17 feature reconstruction into G1.5."""
    if feature.feature_type != B17_FEATURE_TYPE:
        raise ValueError(
            f"expected a {B17_FEATURE_TYPE} feature, got {feature.feature_type!r}")
    fallback = _fallback_source(feature)
    section_field = _field(feature, "section")
    schedule_sources = tuple(
        source for source in _sources(section_field, fallback)
        if source.drawing_number in _SCHEDULE_SHEETS)
    schedule_sources = schedule_sources or (fallback,)
    appearances: list[DrawingAppearance] = []
    for index, source in enumerate(schedule_sources, start=1):
        appearances.append(_appearance(
            f"A-B17-SCHEDULE-{index}",
            "B17", "SCHEDULE", source, MATCH_SCHEDULE_MARK, FACT,
            "B17 is printed in the BEAM SCHEDULE.",
            entity_kind="MEMBER"))
    plan_source = _sources(
        _field(feature, "plan_location"), fallback)[0]
    appearances.append(_appearance(
        "A-B17-PLAN", "B17", "PLAN", plan_source, MATCH_PLAN_LABEL,
        INFERENCE,
        "B17 plan label; it is an appearance, not a coordinate.",
        entity_kind="MEMBER"))
    grouping_source = _sources(
        _field(feature, "design_grouping"), fallback)[0]
    appearances.append(_appearance(
        "A-B17-DETAIL-GROUP", "B15/B16/B17", "DETAIL", grouping_source,
        MATCH_DETAIL_GROUP, FACT,
        "Printed S401 detail 38 group B15/B16/B17; a design grouping only.",
        entity_kind="DETAIL", related=("B17",)))
    callout_source = _sources(
        _field(feature, "detail_callout"), fallback)[0]
    appearances.append(_appearance(
        "A-B17-CALLOUT", "38/S401", "DETAIL", callout_source,
        MATCH_EXPLICIT_PRINTED_REFERENCE, FACT,
        "Printed plan callout 38/S401.", entity_kind="DETAIL"))
    actual_source = _sources(
        _field(feature, "actual_detail"), fallback)[0]
    appearances.append(_appearance(
        "A-B17-ACTUAL-DETAIL", "Detail 38 on S401 page 12 rev E",
        "DETAIL", actual_source, MATCH_EXPLICIT_PRINTED_REFERENCE, FACT,
        "Actual detail is S401 page 12 rev E detail 38.",
        entity_kind="DETAIL"))
    bubble_source = _sources(
        _field(feature, "detail_bubble_label"), fallback)[0]
    appearances.append(_appearance(
        "A-B17-BUBBLE", "38/S101", "DETAIL", bubble_source,
        MATCH_DETAIL_BUBBLE, INFERENCE,
        "38/S101 is a printed bubble label, not the actual detail.",
        entity_kind="DETAIL"))
    length_sources = _sources(_field(feature, "length"), fallback)
    post_source = next(
        (source for source in length_sources
         if source.drawing_number == "C-07.11"),
        length_sources[0])
    appearances.append(_appearance(
        "A-B17-A3-POST", "250SHS post detail 11", "DETAIL", post_source,
        MATCH_SECTION_ONLY, INFERENCE,
        "A3 detail 11 post is labelled 250SHS, not B17; the association is "
        "an inference.", entity_kind="DETAIL"))

    readings: list[EvidenceReading] = [
        _reading(feature, "mark", entity_id="B17", fallback=fallback),
        _reading(feature, "section", entity_id="B17", fallback=fallback),
        _reading(feature, "section_profile", entity_id="B17", fallback=fallback),
        _reading(feature, "detail_callout", entity_id="B17", fallback=fallback),
        _reading(feature, "actual_detail", entity_id="B17", fallback=fallback),
        _reading(feature, "detail_bubble_label", entity_id="B17",
                 fallback=fallback),
        _reading(feature, "design_grouping", entity_id="B17", fallback=fallback),
        _reading(feature, "member_type", entity_id="B17", fallback=fallback),
        _reading(feature, "grade", entity_id="B17", fallback=fallback),
        _reading(feature, "quantity", entity_id="B17", fallback=fallback),
        _reading(feature, "start", entity_id="B17", fallback=fallback),
        _reading(feature, "end", entity_id="B17", fallback=fallback),
        _reading(
            feature, "length", entity_id="B17", fallback=fallback,
            applicability=APPLICABILITY_INFERRED),
        _reading(
            feature, "grid_band", entity_id="B17", fallback=fallback,
            applicability=APPLICABILITY_INFERRED),
        _reading(
            feature, "grid_band_span_mm", entity_id="B17", fallback=fallback,
            applicability=APPLICABILITY_INFERRED),
        _reading(
            feature, "level_context", entity_id="B17", fallback=fallback,
            applicability=APPLICABILITY_INFERRED),
        _reading(feature, "member_top_level", entity_id="B17",
                 fallback=fallback),
        _reading(feature, "member_bottom_level", entity_id="B17",
                 fallback=fallback),
        _reading(
            feature, "orientation", entity_id="B17", fallback=fallback,
            applicability=APPLICABILITY_INFERRED),
        _reading(feature, "fabrication_orientation", entity_id="B17",
                 fallback=fallback),
        _reading(feature, "fabrication_assembly", entity_id="B17",
                 fallback=fallback),
    ]
    by_name = {reading.field: reading for reading in readings}

    constraints: list[Constraint] = []
    for name in (
            "mark", "section", "section_profile", "detail_callout",
            "actual_detail", "detail_bubble_label", "member_type", "grade",
            "quantity", "start", "end", "level_context", "grid_band",
            "member_top_level", "member_bottom_level"):
        constraints.append(_equal("B17", name, by_name[name]))
    constraints.append(_equal(
        "B17", "length", by_name["length"],
        kind=CONSTRAINT_MEMBER_LENGTH))
    grid_source = _sources(
        _field(feature, "grid_band_span_mm"), fallback)[0]
    constraints.append(Constraint(
        constraint_id="C-B17-grid_band_span_mm",
        kind=CONSTRAINT_GRID_SPAN,
        target_field="grid_band_span_mm",
        input_reading_ids=(by_name["grid_band"].reading_id,),
        scope=SCOPE_PLAN,
        sources=(grid_source,),
        dimension_chain=_b17_grid_chain(grid_source),
        expression="Plan-level J-K grid span; never a B17 member length."))
    constraints.append(Constraint(
        constraint_id="C-B17-start_end",
        kind=CONSTRAINT_START_END,
        target_field="start_end",
        input_reading_ids=(
            by_name["start"].reading_id,
            by_name["end"].reading_id),
        scope=SCOPE_MEMBER,
        sources=(by_name["start"].sources + by_name["end"].sources),
        expression="Start/end requires explicit grid, length and orientation."))
    constraints.append(_equal(
        "B17", "orientation", by_name["orientation"],
        kind=CONSTRAINT_ORIENTATION))
    constraints.append(_equal(
        "B17", "fabrication_orientation",
        by_name["fabrication_orientation"], kind=CONSTRAINT_ORIENTATION))
    constraints.append(_equal(
        "B17", "design_grouping", by_name["design_grouping"],
        kind=CONSTRAINT_MEMBERSHIP))
    constraints.append(_equal(
        "B17", "fabrication_assembly", by_name["fabrication_assembly"],
        kind=CONSTRAINT_MEMBERSHIP))

    reconciliation = reconcile_cross_drawing(
        "B17", appearances, readings, constraints)
    reconciliation = _preserve_calculations(reconciliation)
    matches = tuple(
        _conservative_match(match, quantity_status=UNRESOLVED)
        for match in reconciliation.matches)
    reconciliation = _replace_matches(reconciliation, matches)
    main = _main_match(appearances, reconciliation.matches, "B17")
    length_result = next(
        result for result in reconciliation.constraint_results
        if result.target_field == "length")
    return SarsfieldCrossDrawingCase(
        case_id="B17",
        feature=feature,
        reconciliation=reconciliation,
        design_identity_match=main,
        applicability_status=length_result.final_status)


# ======================================================================================
# ST2
# ======================================================================================
def _st2_repeat_chain(
    *,
    chain_id: str,
    source: GeometrySource,
    count: int,
    value_mm: float,
    axis: str,
    prefix: str,
) -> DimensionChainRequest:
    segments = tuple(
        DimensionSegment(
            segment_id=f"{prefix}-{index}",
            start_reference=f"{prefix}-{index - 1}",
            end_reference=f"{prefix}-{index}",
            value=value_mm,
            unit="mm",
            source_id=source.source_id,
            citation=source.citation)
        for index in range(1, count + 1))
    return DimensionChainRequest(
        chain_id=chain_id,
        member_id="ST2",
        axis=axis,
        start_reference=f"{prefix}-0",
        end_reference=f"{prefix}-{count}",
        segments=segments,
        description=f"{count} equal segments of {value_mm:g} mm.")


def _st2_source_by_drawing(
    feature: FeatureReconstruction,
    drawing_number: str,
    fallback: GeometrySource,
) -> GeometrySource:
    for field in feature.fields:
        for source in field.all_sources:
            if source.drawing_number == drawing_number:
                return source
    return fallback


def build_st2_case(
    feature: FeatureReconstruction | None = None,
) -> SarsfieldCrossDrawingCase:
    """Build the ST2 case from the existing G1.4 st2 reconstruction."""
    if feature is None:
        feature = ST2FeatureReconstructor().reconstruct(
            admitted_sources=default_sarsfield_design_sources())
    return build_st2_case_from_feature(feature)


def build_st2_case_from_feature(
    feature: FeatureReconstruction,
) -> SarsfieldCrossDrawingCase:
    if feature.feature_type != ST2_FEATURE_TYPE:
        raise ValueError(
            f"expected a {ST2_FEATURE_TYPE} feature, got {feature.feature_type!r}")
    fallback = _fallback_source(feature)
    identity_source = _sources(
        _field(feature, "design_identity"), fallback)[0]
    detail_source = _sources(
        _field(feature, "detail_reference"), fallback)[0]
    lower_source = _st2_source_by_drawing(feature, "C-02.03", identity_source)
    elevation_source = _st2_source_by_drawing(
        feature, "C-03.01", identity_source)
    section_ee_source = _sources(
        _field(feature, "section_ee_st2_instance_ambiguity"),
        fallback)[0]
    b6_source = _sources(_field(feature, "b6_association"), fallback)[0]

    appearances = (
        _appearance(
            "A-ST2-SECTION-FF", "ST2", "SECTION", identity_source,
            MATCH_EXPLICIT_PRINTED_REFERENCE, FACT,
            "Section FF labels ST2 - TIMBER STAIR and calls out 74/C-07.74.",
            entity_kind="FEATURE"),
        _appearance(
            "A-ST2-DETAIL-74", "ST2", "DETAIL", detail_source,
            MATCH_DETAIL_CALLOUT, FACT,
            "C-07.74 detail 74 is the printed ST2 detail.",
            entity_kind="FEATURE"),
        _appearance(
            "A-ST2-LOWER-PLAN", "ST2", "PLAN", lower_source,
            MATCH_PLAN_LABEL, INFERENCE,
            "Lower plan labels ST2 at grid K / 1-2; no coordinate is implied.",
            entity_kind="FEATURE"),
        _appearance(
            "A-ST2-NORTH-ELEVATION", "ST2", "ELEVATION", elevation_source,
            MATCH_ELEVATION_LABEL, INFERENCE,
            "North elevation labels ST2; no placement is implied.",
            entity_kind="FEATURE"),
        _appearance(
            "A-ST2-SECTION-EE", "ST2 (Section EE)", "SECTION",
            section_ee_source, MATCH_LOCATION_AND_TYPE, UNRESOLVED,
            "Section EE also labels ST2 near grids 9/8; the drawing does not "
            "state whether this is the same stair in another section or a "
            "second ST2 instance.",
            entity_kind="FEATURE"),
        _appearance(
            "A-B6-SECTION-MATCH", "B6", "SCHEDULE", b6_source,
            MATCH_SECTION_ONLY, INFERENCE,
            "B6 is 250PFC; a section match alone is not an ST2 stringer.",
            entity_kind="MEMBER"),
    )

    names = (
        "design_identity", "detail_reference", "st2_detail_74_link",
        "section", "stringers_each_side", "stringers_per_drawn_flight",
        "stringer_project_quantity", "riser_count", "riser_height_mm",
        "tread_count", "tread_depth_mm", "going_mm", "nosing_mm",
        "lower_level_mm", "main_ffl_mm", "deck_level_mm",
        "level_discrepancy_resolution", "stair_top_interface",
        "stair_bottom_interface", "stringer_cut_length",
        "stringer_end_conditions", "structural_connections", "grade",
        "fabrication_orientation", "fabrication_assembly",
        "st2_instance_count", "section_ee_st2_instance_ambiguity",
        "b6_association", "material_standard",
    )
    readings = [
        _reading(feature, name, entity_id="ST2", fallback=fallback)
        for name in names]
    # The discrepancies are arithmetic facts whose applicability is blocked by
    # the unresolved governing top interface.  Preserve the value and the
    # calculation but expose the engineering-decision status.
    for name, value in (
            ("rise_ffl_discrepancy_mm", 15.0),
            ("rise_deck_discrepancy_mm", 35.0)):
        readings.append(_reading(
            feature, name, entity_id="ST2", fallback=fallback,
            status=ENGINEERING_APPROVAL_REQUIRED,
            value=value,
            statement=(
                f"{name} = {value:g} mm; the governing stair top interface "
                "is unresolved and requires an engineering decision.")))
    readings.append(_free_reading(
        reading_id="R-ST2-horizontal_run_alternative",
        entity_id="ST2", field="horizontal_run_alternative", value=4270.0,
        status=UNRESOLVED, source=detail_source, unit="mm",
        statement=(
            "14 x 305 = 4,270 mm alternative; the 305 mm tread includes the "
            "25 mm nosing, so the primary run uses the printed 280 mm going. "
            "The alternative is not chosen."),
        calculation="14 x 305 = 4,270 mm (alternative, not primary)"))
    readings.append(_free_reading(
        reading_id="R-ST2-stair_slope_alternative",
        entity_id="ST2", field="stair_slope_alternative", value=5060.1,
        status=UNRESOLVED, source=detail_source, unit="mm",
        statement=(
            "sqrt(2,715^2 + 4,270^2) = 5,060.1 mm alternative; never primary."),
        calculation="sqrt(2,715^2 + 4,270^2) = 5,060.1 mm"))
    readings.append(_free_reading(
        reading_id="R-ST2-stair_pitch_alternative",
        entity_id="ST2", field="stair_pitch_alternative", value=32.45,
        status=UNRESOLVED, source=detail_source, unit="deg",
        statement="atan(2,715 / 4,270) = 32.45 deg alternative; never primary.",
        calculation="atan(2,715 / 4,270) = 32.45 deg"))
    by_name = {reading.field: reading for reading in readings}

    constraints: list[Constraint] = []
    for name in (
            "design_identity", "detail_reference", "st2_detail_74_link",
            "section", "stringers_each_side", "stringers_per_drawn_flight",
            "stringer_project_quantity", "riser_count", "riser_height_mm",
            "tread_count", "tread_depth_mm", "going_mm", "nosing_mm",
            "lower_level_mm", "main_ffl_mm", "deck_level_mm",
            "rise_ffl_discrepancy_mm", "rise_deck_discrepancy_mm",
            "level_discrepancy_resolution", "stair_top_interface",
            "stair_bottom_interface", "stringer_end_conditions",
            "structural_connections", "grade", "st2_instance_count",
            "section_ee_st2_instance_ambiguity", "b6_association",
            "material_standard", "horizontal_run_alternative",
            "stair_slope_alternative", "stair_pitch_alternative"):
        constraints.append(_equal("ST2", name, by_name[name]))

    rise_chain = _st2_repeat_chain(
        chain_id="ST2-RISE-15x181", source=detail_source, count=15,
        value_mm=181.0, axis="VERTICAL", prefix="RISE")
    run_chain = _st2_repeat_chain(
        chain_id="ST2-RUN-14x280", source=detail_source, count=14,
        value_mm=280.0, axis="HORIZONTAL", prefix="RUN")
    constraints.append(Constraint(
        constraint_id="C-ST2-total_rise_mm", kind=CONSTRAINT_SUM,
        target_field="total_rise_mm", scope=SCOPE_MEMBER,
        sources=(detail_source,), dimension_chain=rise_chain,
        expression="15 equal risers @ 181 mm."))
    constraints.append(Constraint(
        constraint_id="C-ST2-horizontal_run_mm", kind=CONSTRAINT_SUM,
        target_field="horizontal_run_mm", scope=SCOPE_MEMBER,
        sources=(detail_source,), dimension_chain=run_chain,
        expression="14 equal goings @ 280 mm."))
    constraints.append(Constraint(
        constraint_id="C-ST2-ffl_to_lower_level_mm",
        kind=CONSTRAINT_DIFFERENCE, target_field="ffl_to_lower_level_mm",
        input_reading_ids=(
            by_name["main_ffl_mm"].reading_id,
            by_name["lower_level_mm"].reading_id),
        scope=SCOPE_MEMBER,
        sources=(by_name["main_ffl_mm"].sources
                 + by_name["lower_level_mm"].sources),
        expression="main FFL - lower level"))
    constraints.append(Constraint(
        constraint_id="C-ST2-deck_to_lower_level_mm",
        kind=CONSTRAINT_DIFFERENCE, target_field="deck_to_lower_level_mm",
        input_reading_ids=(
            by_name["deck_level_mm"].reading_id,
            by_name["lower_level_mm"].reading_id),
        scope=SCOPE_MEMBER,
        sources=(by_name["deck_level_mm"].sources
                 + by_name["lower_level_mm"].sources),
        expression="deck level - lower level"))
    slope_reading = _reading(
        feature, "stair_slope_geometry_mm", entity_id="ST2",
        fallback=fallback,
        statement=(
            "sqrt(2,715^2 + 3,920^2) = 4,768.4 mm; stair-slope geometry "
            "only, never a stringer cut length."))
    pitch_reading = _reading(
        feature, "stair_pitch_deg", entity_id="ST2", fallback=fallback,
        statement=(
            "atan(2,715 / 3,920) = 34.71 deg; geometry only, never a "
            "fabrication angle."))
    readings.extend((slope_reading, pitch_reading))
    constraints.append(_equal(
        "ST2", "stair_slope_geometry_mm", slope_reading))
    constraints.append(_equal(
        "ST2", "stair_pitch_deg", pitch_reading))
    constraints.append(_equal(
        "ST2", "stringer_cut_length", by_name["stringer_cut_length"],
        kind=CONSTRAINT_MEMBER_LENGTH))
    constraints.append(_equal(
        "ST2", "fabrication_orientation", by_name["fabrication_orientation"],
        kind=CONSTRAINT_ORIENTATION))
    constraints.append(_equal(
        "ST2", "fabrication_assembly", by_name["fabrication_assembly"],
        kind=CONSTRAINT_MEMBERSHIP))

    reconciliation = reconcile_cross_drawing(
        "ST2", appearances, readings, constraints)
    reconciliation = _preserve_calculations(reconciliation)

    def st2_match(match: EntityMatch) -> EntityMatch:
        if "A-ST2-SECTION-EE" in match.appearance_ids:
            return dataclasses.replace(
                match,
                match_status=MATCH_AMBIGUOUS,
                evidence_status=UNRESOLVED,
                instance_status="UNRESOLVED",
                quantity_status="UNRESOLVED",
                unresolved_conditions=tuple(dict.fromkeys(
                    list(match.unresolved_conditions)
                    + ["Section EE ST2 may be the same stair in another "
                       "section or a second instance; the drawing does not "
                       "decide."])))
        if any(
                appearance_id in {
                    item.appearance_id for item in appearances
                    if item.printed_identity == "ST2"}
                for appearance_id in match.appearance_ids):
            return _conservative_match(match, quantity_status=UNRESOLVED)
        return match

    matches = tuple(st2_match(match) for match in reconciliation.matches)
    reconciliation = _replace_matches(reconciliation, matches)
    main = _main_match(appearances, reconciliation.matches, "ST2")
    cut_length_result = next(
        result for result in reconciliation.constraint_results
        if result.target_field == "stringer_cut_length")
    return SarsfieldCrossDrawingCase(
        case_id="ST2",
        feature=feature,
        reconciliation=reconciliation,
        design_identity_match=main,
        applicability_status=cut_length_result.final_status)
