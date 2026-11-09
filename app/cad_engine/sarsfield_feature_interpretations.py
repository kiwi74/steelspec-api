"""G1.4 — Sarsfield feature interpretations.

This module contains ONLY feature-specific evidence and interpretation for the two G1.4
implementation cases:

  * ST2 — the external open-riser timber deck stair at A1 Section FF / A3 detail 74;
  * B17 — the 250x250x8 SHS structural member already reconstructed by G1.1.

It also supplies the second-feature adapter over the existing G1.1 reconstruction and a
default registry composition.  It contains no generic status, source-admission,
completeness, permission or registry logic; those live in ``feature_reconstruction``.

No fabrication-side document is read, referenced or used.  No fabrication permission is
granted.  The real feature paths use ``UnavailableTrustVerifier`` through the generic
fail-closed approval state.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.a006_source_registry import (
    A1_ARCHITECTURAL_SOURCE_ID,
    A3_ARCHITECTURAL_SOURCE_ID,
    DEFAULT_SOURCE_REGISTRY,
    STRUCTURAL_DESIGN_SOURCE_ID,
)
from app.cad_engine.feature_reconstruction import (
    FEATURE_MILESTONE,
    FEATURE_RECONSTRUCTION_SCHEMA,
    FEATURE_SPEC_CONVENTIONAL,
    FEATURE_SPEC_VARIATION,
    FEATURE_STATUS_PARTIAL,
    FeatureDerivation,
    FeatureField,
    FeatureReconstruction,
    FeatureReconstructionRefused,
    FeatureRegistry,
    FeatureSpec,
    DerivationInput,
    assess_reconstruction_completeness,
    stable_feature_id,
    unapproved_approval_state,
    validate_feature_reconstruction,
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
from app.cad_engine.geometry_evidence import (
    GeometryField,
    GeometrySource,
    conflicted_field,
    derived_field,
    engineering_approval_required_field,
    fact_field,
    inference_field,
    not_established_field,
    unresolved_field,
)
from app.cad_engine.member_geometry_reconstruction import (
    MemberReconstruction,
    ReconstructionField,
    ReconstructionRefused,
    admit_design_sources,
    design_evidence_source,
    reconstruct_member_from_design_evidence,
    validate_design_evidence_sources,
)

__all__ = [
    "ST2_FEATURE_TYPE",
    "B17_FEATURE_TYPE",
    "ST2_SPEC",
    "ST2_SECTION_EE_SPEC",
    "B17_SPEC",
    "ST2_CANONICAL_GEOMETRY",
    "ST2FeatureReconstructor",
    "B17FeatureAdapter",
    "default_sarsfield_design_sources",
    "build_default_registry",
]

ST2_FEATURE_TYPE = "EXTERNAL_STAIR_ASSEMBLY"
B17_FEATURE_TYPE = "STEEL_MEMBER"
B17_MEMBER_ID = "SS-M-0011"
B17_MARK = "B17"

_PROHIBITED_MEMBER_SOURCE_TOKENS = (
    "assy", "fab", "iso", "fabricat", "draughtsman",
    "a006-m30", "a006_m30", "a006/m30",
    "m30-production", "m30_production",
)

STRUCTURAL_SOURCE_ID = STRUCTURAL_DESIGN_SOURCE_ID
A1_SOURCE_ID = A1_ARCHITECTURAL_SOURCE_ID
A3_SOURCE_ID = A3_ARCHITECTURAL_SOURCE_ID

#: Printed geometry retained from the G1.3 evidence.  The tests cross-check this
#: against the existing stair-identity evidence constants.
ST2_CANONICAL_GEOMETRY = {
    "risers": 15,
    "riser_mm": 181,
    "treads": 14,
    "tread_mm": 305,
    "going_mm": 280,
    "nosing_mm": 25,
    "stringer_section": "250PFC",
    "width_mm": 1000,
}

#: ST2's printed and derived values.  All values are evidence-backed; none is a
#: fabrication cut length.
ST2_SPEC = FeatureSpec(
    feature_type=ST2_FEATURE_TYPE,
    label="ST2 external open-riser timber deck stair",
    required_fields=(
        "design_identity", "detail_reference", "section",
        "riser_count", "riser_height_mm", "tread_count", "tread_depth_mm",
        "going_mm", "nosing_mm", "lower_level_mm", "main_ffl_mm",
        "deck_level_mm"),
    critical_fields=(
        "stair_slope_geometry_mm", "stair_pitch_deg", "stringer_cut_length",
        "stringer_end_conditions", "structural_connections", "grade",
        "fabrication_orientation", "fabrication_assembly", "st2_instance_count",
        "section_ee_st2_instance_ambiguity", "stringer_project_quantity",
        "level_discrepancy_resolution", "b6_association", "stair_top_interface",
        "stair_bottom_interface"),
    optional_fields=(
        "design_identity_label", "st2_detail_74_link", "stair_type",
        "grid_reference", "project_coordinates", "stringers_each_side",
        "stringers_per_drawn_flight", "stringer_profile", "total_rise_mm",
        "horizontal_run_mm", "ffl_to_lower_level_mm", "deck_to_lower_level_mm",
        "rise_ffl_discrepancy_mm", "rise_deck_discrepancy_mm",
        "material_standard", "engineer_structural_detail"),
    fabrication_fields=("stringer_cut_length",),
    required_approval_scopes=("STRUCTURAL_DESIGN", "CONNECTION_DESIGN"),
    variant="BASE",
    status=FEATURE_SPEC_CONVENTIONAL,
    interpretation_version="G1.3-2026-11-08",
)

ST2_SECTION_EE_SPEC = dataclasses.replace(
    ST2_SPEC,
    variant="SECTION_EE_INSTANCE",
    status=FEATURE_SPEC_VARIATION,
    label="ST2 external stair — Section EE instance variation",
)

B17_SPEC = FeatureSpec(
    feature_type=B17_FEATURE_TYPE,
    label="B17 steel member",
    required_fields=("mark", "section", "detail_callout", "actual_detail"),
    critical_fields=(
        "length", "start", "end", "quantity", "member_type", "grade",
        "fabrication_orientation", "fabrication_assembly"),
    optional_fields=(
        "member_identity", "section_profile", "detail_bubble_label",
        "grid_band", "grid_coordinates", "grid_band_span_mm", "level_context",
        "member_top_level", "member_bottom_level", "orientation",
        "material_standard", "design_grouping", "plan_location"),
    fabrication_fields=(),
    required_approval_scopes=("STRUCTURAL_DESIGN",),
    variant="BASE",
    status=FEATURE_SPEC_CONVENTIONAL,
    interpretation_version="G1.1-adapted",
)


# ======================================================================================
# Source and field helpers
# ======================================================================================
def default_sarsfield_design_sources() -> dict[str, dict[str, Any]]:
    """The three admitted design sources only, from the registered identities."""
    result: dict[str, dict[str, Any]] = {}
    for source_id in (STRUCTURAL_SOURCE_ID, A1_SOURCE_ID, A3_SOURCE_ID):
        registered = DEFAULT_SOURCE_REGISTRY.by_id(source_id)
        if registered is None:
            raise FeatureReconstructionRefused(
                "ADMITTED_SOURCE_MISSING",
                f"registered design source {source_id!r} is unavailable.")
        result[source_id] = {
            "source_id": source_id,
            "file_name": registered.file_name,
            "role": registered.role,
            "sha256": registered.content_sha256,
            "expected_sha256": registered.content_sha256,
            "page_count": registered.page_count,
        }
    return result


def _geometry_source(reference: Mapping[str, Any]) -> GeometrySource:
    return GeometrySource(
        source_id=str(reference.get("source_id") or ""),
        file_name=str(reference.get("file_name") or ""),
        role=str(reference.get("role") or ""),
        drawing_number=reference.get("sheet") or reference.get("drawing_number"),
        revision=reference.get("revision"),
        page_number=reference.get("page") or reference.get("page_number"),
        detail_reference=reference.get("detail") or reference.get(
            "detail_reference"),
        document_sha256=reference.get("sha256") or reference.get(
            "document_sha256"),
        interpretation=reference.get("citation"),
    )


def _source(
    admitted: Mapping[str, Mapping[str, Any]], source_id: str,
    sheet: str, page: int, revision: str, detail: str | None = None,
) -> tuple[GeometrySource, str]:
    file_name = str(admitted[source_id]["file_name"])
    citation = f"{file_name} {sheet} page {page} rev {revision}"
    reference = design_evidence_source(
        source_id, admitted_sources=admitted, sheet=sheet, page=page,
        revision=revision, detail=detail, citation=citation)
    return _geometry_source(reference), citation


def _sources(values: Sequence[GeometrySource]) -> tuple[GeometrySource, ...]:
    found: dict[tuple, GeometrySource] = {}
    for source in values:
        found[(source.source_id, source.drawing_number, source.page_number,
               source.revision)] = source
    return tuple(found[key] for key in sorted(
        found, key=lambda item: tuple("" if part is None else str(part)
                                      for part in item)))


def _fact(
    entity_type: str, entity_id: str, field: str, value: Any,
    source: GeometrySource, *, statement: str | None = None,
    sources: Sequence[GeometrySource] = (), detail: str | None = None,
    text: str | None = None, unit: str | None = None,
    annotations: Mapping[str, Any] | None = None,
) -> FeatureField:
    geometry = fact_field(entity_type, entity_id, field, value, source=source)
    if unit:
        geometry = dataclasses.replace(geometry, unit=unit)
    if statement:
        geometry = dataclasses.replace(geometry, reason=statement)
    return FeatureField(
        geometry=geometry, sources=_sources(sources), detail=detail, text=text,
        annotations=dict(annotations or {}))


def _derived(
    entity_type: str, entity_id: str, field: str, value: Any,
    source: GeometrySource, calculation: str, *, statement: str | None = None,
    sources: Sequence[GeometrySource] = (), unit: str | None = None,
    inputs: Sequence[Any] = (),
    conflicts: Sequence[str] = (),
    annotations: Mapping[str, Any] | None = None,
) -> FeatureField:
    geometry = derived_field(
        entity_type, entity_id, field, value, source=source,
        calculation=calculation, unit=unit)
    if statement:
        geometry = dataclasses.replace(geometry, reason=statement)
    return FeatureField(
        geometry=geometry, sources=_sources(sources),
        calculation_inputs=tuple(inputs), conflicts=tuple(conflicts),
        annotations=dict(annotations or {}))


def _inference(
    entity_type: str, entity_id: str, field: str, value: Any, reason: str,
    source: GeometrySource | None = None, *,
    sources: Sequence[GeometrySource] = (),
    annotations: Mapping[str, Any] | None = None,
) -> FeatureField:
    return FeatureField(
        geometry=inference_field(
            entity_type, entity_id, field, value, reason=reason, source=source),
        sources=_sources(sources), unknown=(reason,),
        annotations=dict(annotations or {}))


def _unresolved(
    entity_type: str, entity_id: str, field: str, value: Any, reason: str,
    source: GeometrySource | None = None, *,
    sources: Sequence[GeometrySource] = (),
    annotations: Mapping[str, Any] | None = None,
) -> FeatureField:
    return FeatureField(
        geometry=unresolved_field(
            entity_type, entity_id, field, value, reason=reason, source=source),
        sources=_sources(sources), unknown=(reason,),
        annotations=dict(annotations or {}))


def _not_established(
    entity_type: str, entity_id: str, field: str, reason: str, *,
    sources: Sequence[GeometrySource] = (),
    annotations: Mapping[str, Any] | None = None,
) -> FeatureField:
    return FeatureField(
        geometry=not_established_field(
            entity_type, entity_id, field, reason=reason),
        sources=_sources(sources), unknown=(reason,),
        annotations=dict(annotations or {}))


def _engineering(
    entity_type: str, entity_id: str, field: str, reason: str, *,
    annotations: Mapping[str, Any] | None = None,
) -> FeatureField:
    return FeatureField(
        geometry=engineering_approval_required_field(
            entity_type, entity_id, field, reason=reason),
        unknown=(reason,), annotations=dict(annotations or {}))


def _derivation(
    derivation_id: str, field: str, formula: str, inputs: Sequence[DerivationInput],
    result: Any, unit: str | None, role: str, status: str,
    sources: Sequence[GeometrySource], *,
    fabrication_use: str = "PROHIBITED",
    conflicts: Sequence[str] = (),
) -> FeatureDerivation:
    return FeatureDerivation(
        derivation_id=derivation_id, field=field, formula=formula,
        inputs=tuple(inputs), result=result, unit=unit, role=role,
        status=status, sources=_sources(sources),
        fabrication_use=fabrication_use, conflicts=tuple(conflicts))


# ======================================================================================
# ST2 — external open-riser timber deck stair
# ======================================================================================
class ST2FeatureReconstructor:
    """Reconstruct ST2 from the admitted architectural and structural design evidence."""

    def __init__(self, spec: FeatureSpec = ST2_SPEC) -> None:
        self.spec = spec

    def reconstruct(
        self,
        evidence: Mapping[str, Any] | Any | None = None,
        *,
        admitted_sources: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> FeatureReconstruction:
        admitted = admit_design_sources(
            admitted_sources or default_sarsfield_design_sources())
        fields, derivations = _st2_fields(admitted)
        completeness = assess_reconstruction_completeness(fields, self.spec)
        approval = unapproved_approval_state(
            feature_id="ST2", feature_type=self.spec.feature_type,
            required_scopes=self.spec.required_approval_scopes,
            completeness=completeness, design_sources=admitted)
        sources = _sources([
            source for field in fields for source in field.all_sources])
        feature_id = stable_feature_id(
            self.spec.feature_type,
            {"identity": "ST2", "variant": self.spec.variant,
             "fields": [field.as_mapping() for field in fields]})
        result = FeatureReconstruction(
            schema=FEATURE_RECONSTRUCTION_SCHEMA,
            milestone=FEATURE_MILESTONE,
            feature_id=feature_id,
            feature_type=self.spec.feature_type,
            variant=self.spec.variant,
            identity="ST2",
            identity_status=FACT,
            scope={
                "design_identity": "ST2",
                "detail_reference": "C-07.74 detail 74",
                "grid_reference": "K/J x 1/2",
                "evidence_authority": "G1.3",
                "variant": self.spec.variant,
            },
            overall_status=FEATURE_STATUS_PARTIAL,
            fields=fields,
            derivations=derivations,
            unresolved_fields=tuple(
                field.field for field in fields if not field.admitted),
            blockers=(
                "The stringer cut length and end conditions are not printed.",
                "Structural connections and the structural engineer detail are "
                "not established; engineering approval is required.",
                "The steel grade, fabrication orientation and fabrication "
                "assembly are not established.",
                "The project-wide stringer quantity and ST2 instance count are "
                "unresolved.",
                "The Section EE ST2 instance is ambiguous.",
                "The 15 mm and 35 mm level discrepancies are preserved; the "
                "governing top interface is not resolved.",
                "The 4,768.4 mm value is stair-slope geometry only and is never a "
                "stringer cut length.",
            ),
            sources=sources,
            completeness=completeness,
            approval_record_validation=approval.approval_record_validation,
            verification_evidence_validation=(
                approval.verification_evidence_validation),
            trusted_attestation_verification=(
                approval.trusted_attestation_verification),
            fabrication_permission=approval.fabrication_permission,
            capabilities={
                "safe_representation": True,
                "autonomous_feature_recognition": False,
                "automatic_evidence_extraction": False,
                "autonomous_interpretation": False,
                "geometry_invention": False,
                "real_world_authenticity_proven": False,
                "production_trust_anchor_used": False,
            },
            notes=(
                "ST2 partial design-assembly reconstruction only; not "
                "engineering-approved and not fabrication-ready.",
                "The 4,768.4 mm stair-slope geometry is not a fabrication cut "
                "length and is never passed to fabrication.",
                "B6 250PFC is a separate horizontal structural beam; the section "
                "match is not an association.",
                "The Section EE ST2 label is preserved as an unresolved instance "
                "ambiguity.",
                "No real engineering approval exists; all approval levels are "
                "false and fabrication permission is not granted.",
            ))
        validate_feature_reconstruction(result, self.spec)
        return result


def _st2_fields(
    admitted: Mapping[str, Mapping[str, Any]],
) -> tuple[tuple[FeatureField, ...], tuple[FeatureDerivation, ...]]:
    a1_p1, _ = _source(admitted, A1_SOURCE_ID, "C-01", 1, "B", "Key Notes")
    a1_p8, _ = _source(admitted, A1_SOURCE_ID, "C-02.03", 8, "C",
                       "Lower Level Plan")
    a1_p10, _ = _source(admitted, A1_SOURCE_ID, "C-03.01", 10, "B",
                        "North Elevation")
    a1_p20, _ = _source(admitted, A1_SOURCE_ID, "C-04.05", 20, "B",
                        "Section EE")
    a1_p21, _ = _source(admitted, A1_SOURCE_ID, "C-04.06", 21, "B",
                        "Section FF")
    a3_p57, _ = _source(admitted, A3_SOURCE_ID, "C-07.74", 57, "B", "Detail 74")
    s001_p2, _ = _source(admitted, STRUCTURAL_SOURCE_ID, "S001", 2, "05.16",
                         "Steelwork notes")
    s101_p4, _ = _source(admitted, STRUCTURAL_SOURCE_ID, "S101", 4, "F",
                         "Main level plan")
    s102_p5, _ = _source(admitted, STRUCTURAL_SOURCE_ID, "S102", 5, "F",
                         "Upper level plan")

    entity_type = ST2_FEATURE_TYPE
    entity_id = "ST2"
    fields: list[FeatureField] = []
    derivations: list[FeatureDerivation] = []

    fields.append(_fact(
        entity_type, entity_id, "design_identity", "ST2", a1_p21,
        statement=(
            "Section FF explicitly labels the stair ST2 - TIMBER STAIR and "
            "calls out detail 74 / C-07.74."),
        sources=(a1_p8, a1_p10, a1_p1),
        detail="A1 C-04.06 page 21 rev B Section FF",
        text="ST2 - TIMBER STAIR"))
    fields.append(_fact(
        entity_type, entity_id, "design_identity_label",
        "ST2 - TIMBER STAIR / ST2 - EXTERIOR STAIR / ST2 - TIMBER DECK STAIR",
        a1_p21, sources=(a1_p8, a1_p10), text=(
            "ST2 - TIMBER STAIR; ST2 - EXTERIOR STAIR; ST2 - TIMBER DECK STAIR")))
    fields.append(_fact(
        entity_type, entity_id, "detail_reference", "C-07.74 detail 74",
        a3_p57, sources=(a1_p21,),
        detail="A1 Section FF callout; A3 C-07.74 page 57 rev B",
        text="74 / C-07.74; C-07.74 detail 74"))
    fields.append(_fact(
        entity_type, entity_id, "st2_detail_74_link",
        "Section FF callout 74 / C-07.74 -> ST2 - TIMBER STAIR", a1_p21,
        sources=(a3_p57,), detail="A1 C-04.06 page 21 rev B Section FF",
        text="74 / C-07.74 at ST2 - TIMBER STAIR"))
    fields.append(_derived(
        entity_type, entity_id, "stair_type",
        "external open-riser timber deck stair with steel stringers", a1_p21,
        "ST2 label + key note + external construction notes + open-riser detail",
        statement=(
            "Derived from the printed ST2 labels, the key-note definition, the "
            "open-riser detail and the external construction notes."),
        sources=(a1_p1, a1_p10, a3_p57)))
    fields.append(_fact(
        entity_type, entity_id, "grid_reference", "K/J x 1/2", a1_p21,
        sources=(a1_p8, a1_p10),
        text="grid lines K and J; lower plan K/1-2; north elevation 1/2"))
    fields.append(_not_established(
        entity_type, entity_id, "project_coordinates",
        "No project coordinates are printed; grid labels are not coordinates."))
    fields.append(_fact(
        entity_type, entity_id, "section", "250PFC", a3_p57,
        statement="The printed stringer note states 250PFC stringers each side.",
        text="250PFC stringers each side. Toes out. Galv and painted finish."))
    fields.append(_fact(
        entity_type, entity_id, "stringers_each_side", 2, a3_p57,
        statement=(
            "The printed phrase 'each side' states one stringer each side, two "
            "per drawn flight. This is not a project-wide quantity."),
        text="250PFC stringers each side"))
    fields.append(_fact(
        entity_type, entity_id, "stringers_per_drawn_flight", 2, a3_p57,
        statement="One stringer each side gives two stringers per drawn flight.",
        text="each side"))
    fields.append(_not_established(
        entity_type, entity_id, "stringer_profile",
        "PFC catalogue profile geometry is not established in the admitted "
        "design evidence."))
    fields.append(_fact(
        entity_type, entity_id, "riser_count", 15, a3_p57,
        text="Risers: 15 equal @ 181 mm"))
    fields.append(_fact(
        entity_type, entity_id, "riser_height_mm", 181, a3_p57, unit="mm",
        text="Risers: 15 equal @ 181 mm"))
    fields.append(_fact(
        entity_type, entity_id, "tread_count", 14, a3_p57,
        text="Treads: 14 equal @ 305 mm"))
    fields.append(_fact(
        entity_type, entity_id, "tread_depth_mm", 305, a3_p57, unit="mm",
        text="Treads: 14 equal @ 305 mm"))
    fields.append(_fact(
        entity_type, entity_id, "going_mm", 280, a3_p57, unit="mm",
        text="Going: 280 mm"))
    fields.append(_fact(
        entity_type, entity_id, "nosing_mm", 25, a3_p57, unit="mm",
        text="280/25 dimension chain; 25 mm nosing"))

    fields.append(_derived(
        entity_type, entity_id, "total_rise_mm", 2715.0, a3_p57,
        "15 x 181 = 2,715 mm", unit="mm", inputs=(15, 181, 2715.0),
        statement="Derived from the printed equal risers."))
    fields.append(_derived(
        entity_type, entity_id, "horizontal_run_mm", 3920.0, a3_p57,
        "14 x 280 = 3,920 mm", unit="mm", inputs=(14, 280, 3920.0),
        statement="Derived from the printed equal treads and going."))
    fields.append(_derived(
        entity_type, entity_id, "stair_slope_geometry_mm", 4768.4, a3_p57,
        "sqrt(2,715^2 + 3,920^2) = 4,768.4 mm", unit="mm",
        inputs=(2715.0, 3920.0, 4768.4),
        statement=(
            "Stair-slope geometry only. It is not a stringer cut length, end "
            "extension, toe-out or fabrication dimension."),
        annotations={
            "geometry_role": "STAIR_SLOPE_GEOMETRY_ONLY",
            "fabrication_cut_length": False,
            "fabrication_use": "PROHIBITED",
        }))
    fields.append(_derived(
        entity_type, entity_id, "stair_pitch_deg", 34.71, a3_p57,
        "atan(2,715 / 3,920) = 34.71 deg", unit="deg",
        inputs=(2715.0, 3920.0, 34.71),
        statement="Stair-pitch geometry only; not a fabrication angle.",
        annotations={"geometry_role": "STAIR_PITCH_GEOMETRY_ONLY",
                     "fabrication_use": "PROHIBITED"}))

    fields.append(_fact(
        entity_type, entity_id, "lower_level_mm", 20200.0, a1_p21, unit="mm",
        sources=(a1_p10,), text="+20.200 lower level"))
    fields.append(_fact(
        entity_type, entity_id, "main_ffl_mm", 22900.0, a1_p21, unit="mm",
        sources=(a1_p10,), text="+22.900 main FFL"))
    fields.append(_fact(
        entity_type, entity_id, "deck_level_mm", 22880.0, a1_p21, unit="mm",
        sources=(a1_p10,), text="+22.880 deck"))
    fields.append(_derived(
        entity_type, entity_id, "ffl_to_lower_level_mm", 2700.0, a1_p21,
        "22,900 - 20,200 = 2,700 mm", unit="mm",
        inputs=(22900.0, 20200.0, 2700.0), sources=(a1_p10,)))
    fields.append(_derived(
        entity_type, entity_id, "deck_to_lower_level_mm", 2680.0, a1_p21,
        "22,880 - 20,200 = 2,680 mm", unit="mm",
        inputs=(22880.0, 20200.0, 2680.0), sources=(a1_p10,)))
    fields.append(_derived(
        entity_type, entity_id, "rise_ffl_discrepancy_mm", 15.0, a3_p57,
        "2,715 - 2,700 = 15 mm", unit="mm",
        inputs=(2715.0, 2700.0, 15.0), sources=(a1_p21, a1_p10),
        statement=(
            "The 15 mm difference between the stair rise and the main-FFL pair "
            "is preserved; the governing top interface is unresolved."),
        conflicts=("The governing top interface is unresolved.",),
        annotations={"resolution": "UNRESOLVED"}))
    fields.append(_derived(
        entity_type, entity_id, "rise_deck_discrepancy_mm", 35.0, a3_p57,
        "2,715 - 2,680 = 35 mm", unit="mm",
        inputs=(2715.0, 2680.0, 35.0), sources=(a1_p21, a1_p10),
        statement=(
            "The 35 mm difference between the stair rise and the deck pair is "
            "preserved; the governing top interface is unresolved."),
        conflicts=("The governing top interface is unresolved.",),
        annotations={"resolution": "UNRESOLVED"}))
    fields.append(_engineering(
        entity_type, entity_id, "level_discrepancy_resolution",
        "The 15 mm and 35 mm level discrepancies require an engineering decision "
        "on the governing stair top interface."))
    fields.append(_not_established(
        entity_type, entity_id, "stair_top_interface",
        "Which surface (deck board at +22.880 or main FFL at +22.900) is the "
        "stringer top is not printed."))
    fields.append(_not_established(
        entity_type, entity_id, "stair_bottom_interface",
        "The bottom pad/connection interface is not printed."))
    fields.append(_not_established(
        entity_type, entity_id, "stringer_cut_length",
        "No stringer cut length, end extension, toe-out or connection allowance "
        "is printed. The 4,768.4 mm slope is geometry only, never a cut length.",
        annotations={
            "fabrication_dimension": True,
            "slope_geometry_used_as_cut_length": False,
            "geometry_candidate_mm": 4768.4,
        }))
    fields.append(_not_established(
        entity_type, entity_id, "stringer_end_conditions",
        "No base plate, bolt, weld, embedment or end-preparation detail is "
        "printed."))
    fields.append(_engineering(
        entity_type, entity_id, "structural_connections",
        "No structural stair connection detail exists; connection design "
        "requires engineering approval."))
    fields.append(_engineering(
        entity_type, entity_id, "engineer_structural_detail",
        "No structural engineer stair detail or member mark is printed; "
        "structural design requires engineering approval."))
    fields.append(_not_established(
        entity_type, entity_id, "grade",
        "No steel grade is printed. NZS 3404 is a standard, not a grade."))
    fields.append(_fact(
        entity_type, entity_id, "material_standard", "NZS 3404", s001_p2,
        statement="NZS 3404 is a design standard, not a member grade.",
        text="STEELWORK: NZS 3404", annotations={"is_material_grade": False}))
    fields.append(_not_established(
        entity_type, entity_id, "fabrication_orientation",
        "The stair pitch is geometry; fabrication orientation is not printed."))
    fields.append(_not_established(
        entity_type, entity_id, "fabrication_assembly",
        "No fabrication assembly is established by the design evidence."))
    fields.append(_not_established(
        entity_type, entity_id, "b6_association",
        "B6 250PFC is a horizontal structural beam in the BEAM SCHEDULE. No "
        "printed cross-reference links B6 to ST2; a section match is not "
        "identity.",
        sources=(s101_p4, s102_p5),
        annotations={
            "b6_mark": "B6",
            "b6_section": "250PFC",
            "linked": False,
            "section_match_only": True,
            "sources": [s101_p4.citation, s102_p5.citation],
        }))
    fields.append(_unresolved(
        entity_type, entity_id, "stringer_project_quantity", None,
        "Two stringers per drawn flight is established; no stair schedule or "
        "project-wide count is printed.",
        annotations={"per_drawn_flight": 2, "project_wide_quantity": None}))
    fields.append(_unresolved(
        entity_type, entity_id, "st2_instance_count", None,
        "No stair schedule or instance count is printed. Section EE also labels "
        "an ST2 stair; it may be the same stair in another section or a second "
        "instance.",
        sources=(a1_p20,)))
    fields.append(_unresolved(
        entity_type, entity_id, "section_ee_st2_instance_ambiguity",
        "Section EE labels an ST2 stair near grids 9/8 with SE2 steel beam "
        "labels; the drawing does not establish whether this is the same stair "
        "in another section or a second ST2 instance.",
        reason=(
            "The Section EE ST2 instance ambiguity is preserved; no instance "
            "count is inferred."),
        source=a1_p20,
        annotations={"same_stair_or_second_instance": "UNRESOLVED"}))

    derivations.extend((
        _derivation(
            "ST2-D0-stair-type", "stair_type",
            "ST2 label + key note + external construction notes + open-riser detail",
            (DerivationInput("identity", "ST2"),
             DerivationInput("open_riser", "Open Riser Stair"),
             DerivationInput("external", "H5 posts / weatherboards")),
            "external open-riser timber deck stair with steel stringers", None,
            "INTERPRETATION", DERIVED, (a1_p1, a1_p10, a3_p57)),
        _derivation(
            "ST2-D1-total-rise", "total_rise_mm", "15 x 181 = 2,715 mm",
            (DerivationInput("risers", 15), DerivationInput("riser_mm", 181, "mm")),
            2715.0, "mm", "GEOMETRY", DERIVED, (a3_p57,)),
        _derivation(
            "ST2-D2-horizontal-run", "horizontal_run_mm",
            "14 x 280 = 3,920 mm",
            (DerivationInput("treads", 14), DerivationInput("going_mm", 280, "mm")),
            3920.0, "mm", "GEOMETRY", DERIVED, (a3_p57,)),
        _derivation(
            "ST2-D3-slope-geometry", "stair_slope_geometry_mm",
            "sqrt(2,715^2 + 3,920^2) = 4,768.4 mm",
            (DerivationInput("total_rise_mm", 2715.0, "mm"),
             DerivationInput("horizontal_run_mm", 3920.0, "mm")),
            4768.4, "mm", "SLOPE_GEOMETRY_ONLY", DERIVED, (a3_p57,),
            conflicts=(
                "Not a fabrication cut length; end extensions and connection "
                "allowances are not printed.",)),
        _derivation(
            "ST2-D4-pitch-geometry", "stair_pitch_deg",
            "atan(2,715 / 3,920) = 34.71 deg",
            (DerivationInput("total_rise_mm", 2715.0, "mm"),
             DerivationInput("horizontal_run_mm", 3920.0, "mm")),
            34.71, "deg", "SLOPE_GEOMETRY_ONLY", DERIVED, (a3_p57,)),
        _derivation(
            "ST2-D5-ffl-level-difference", "ffl_to_lower_level_mm",
            "22,900 - 20,200 = 2,700 mm",
            (DerivationInput("main_ffl_mm", 22900.0, "mm"),
             DerivationInput("lower_level_mm", 20200.0, "mm")),
            2700.0, "mm", "LEVEL_DIFFERENCE", DERIVED, (a1_p21, a1_p10)),
        _derivation(
            "ST2-D6-deck-level-difference", "deck_to_lower_level_mm",
            "22,880 - 20,200 = 2,680 mm",
            (DerivationInput("deck_level_mm", 22880.0, "mm"),
             DerivationInput("lower_level_mm", 20200.0, "mm")),
            2680.0, "mm", "LEVEL_DIFFERENCE", DERIVED, (a1_p21, a1_p10)),
        _derivation(
            "ST2-D7-ffl-discrepancy", "rise_ffl_discrepancy_mm",
            "2,715 - 2,700 = 15 mm",
            (DerivationInput("total_rise_mm", 2715.0, "mm"),
             DerivationInput("ffl_to_lower_level_mm", 2700.0, "mm")),
            15.0, "mm", "DISCREPANCY", DERIVED, (a3_p57, a1_p21, a1_p10),
            conflicts=("The governing top interface is unresolved.",)),
        _derivation(
            "ST2-D8-deck-discrepancy", "rise_deck_discrepancy_mm",
            "2,715 - 2,680 = 35 mm",
            (DerivationInput("total_rise_mm", 2715.0, "mm"),
             DerivationInput("deck_to_lower_level_mm", 2680.0, "mm")),
            35.0, "mm", "DISCREPANCY", DERIVED, (a3_p57, a1_p21, a1_p10),
            conflicts=("The governing top interface is unresolved.",)),
        _derivation(
            "ST2-D9-alt-run", "horizontal_run_mm",
            "14 x 305 = 4,270 mm (alternative, not primary)",
            (DerivationInput("treads", 14), DerivationInput("tread_mm", 305, "mm")),
            4270.0, "mm", "INTERPRETATION_CONFLICT", DERIVED, (a3_p57,),
            conflicts=(
                "The 305 mm tread includes the 25 mm nosing; the primary run "
                "uses the printed 280 mm going.",)),
        _derivation(
            "ST2-D10-alt-slope", "stair_slope_geometry_mm",
            "sqrt(2,715^2 + 4,270^2) = 5,060.1 mm (alternative, not primary)",
            (DerivationInput("total_rise_mm", 2715.0, "mm"),
             DerivationInput("alt_run_mm", 4270.0, "mm")),
            5060.1, "mm", "INTERPRETATION_CONFLICT", DERIVED, (a3_p57,),
            conflicts=("Alternative interpretation only; never primary.",)),
        _derivation(
            "ST2-D11-alt-pitch", "stair_pitch_deg",
            "atan(2,715 / 4,270) = 32.45 deg (alternative, not primary)",
            (DerivationInput("total_rise_mm", 2715.0, "mm"),
             DerivationInput("alt_run_mm", 4270.0, "mm")),
            32.45, "deg", "INTERPRETATION_CONFLICT", DERIVED, (a3_p57,),
            conflicts=("Alternative interpretation only; never primary.",)),
    ))
    return tuple(fields), tuple(derivations)


# ======================================================================================
# B17 — structural member, adapted from the existing G1.1 reconstruction
# ======================================================================================
def _validate_member_source(
    source: Any, admitted: Mapping[str, Mapping[str, Any]],
) -> None:
    """Validate one MemberReconstruction source against the admitted design index."""
    if isinstance(source, GeometrySource):
        if not source.document_sha256:
            raise FeatureReconstructionRefused(
                "B17_SOURCE_SHA_REQUIRED",
                "every B17 source must carry an admitted SHA-256.")
        mapping: Any = {
            "source_id": source.source_id,
            "file_name": source.file_name,
            "role": source.role,
            "sha256": source.document_sha256,
            "citation": source.interpretation,
            "drawing_number": source.drawing_number,
            "page_number": source.page_number,
            "revision": source.revision,
        }
    elif isinstance(source, Mapping):
        mapping = dict(source)
        if not mapping.get("sha256") and not mapping.get("document_sha256"):
            raise FeatureReconstructionRefused(
                "B17_SOURCE_SHA_REQUIRED",
                "every B17 source must carry an admitted SHA-256.")
    elif isinstance(source, str):
        mapping = source
    else:
        raise FeatureReconstructionRefused(
            "B17_SOURCE_INVALID",
            "a MemberReconstruction source must be a mapping, citation or "
            "GeometrySource.")

    blob = (
        " ".join(str(mapping.get(key) or "") for key in (
            "source_id", "file_name", "citation"))
        if isinstance(mapping, Mapping) else str(mapping)).lower()
    if any(token in blob for token in _PROHIBITED_MEMBER_SOURCE_TOKENS):
        raise FeatureReconstructionRefused(
            "PROHIBITED_SOURCE",
            "a B17 source names a fabrication-side or prohibited source.")
    try:
        validate_design_evidence_sources(mapping, admitted)
    except ReconstructionRefused as exc:
        raise FeatureReconstructionRefused(exc.code, exc.statement) from exc
    if isinstance(mapping, Mapping):
        source_id = str(mapping.get("source_id") or "")
        row = admitted.get(source_id)
        if row is not None:
            supplied_file = str(mapping.get("file_name") or "")
            admitted_file = str(row.get("file_name") or "")
            if supplied_file and admitted_file and supplied_file != admitted_file:
                raise FeatureReconstructionRefused(
                    "SOURCE_FILE_MISMATCH",
                    f"B17 source {source_id!r} has a file name that does not "
                    "match the admitted design source.")
            supplied_role = str(mapping.get("role") or "")
            admitted_role = str(row.get("role") or "")
            if supplied_role and admitted_role and supplied_role != admitted_role:
                raise FeatureReconstructionRefused(
                    "SOURCE_ROLE_MISMATCH",
                    f"B17 source {source_id!r} has a role that does not match the "
                    "admitted design source.")


def _validate_b17_member(
    member: MemberReconstruction,
    admitted: Mapping[str, Mapping[str, Any]],
) -> None:
    """Reject source bypass and unrelated identity before adapting a member."""
    if member.member_id != B17_MEMBER_ID or member.mark != B17_MARK:
        raise FeatureReconstructionRefused(
            "B17_IDENTITY_MISMATCH",
            f"expected {B17_MARK}/{B17_MEMBER_ID}, got "
            f"{member.mark or '?'}/{member.member_id or '?'}; an unrelated member "
            "is not interpreted as B17.")
    for source in member.sources or ():
        _validate_member_source(source, admitted)
    for field in member.fields:
        if field.source:
            _validate_member_source(field.source, admitted)
        for source in field.sources or ():
            _validate_member_source(source, admitted)


class B17FeatureAdapter:
    """Adapt the existing G1.1 member reconstruction to the common feature interface.

    The adapter does not reimplement member reconstruction and does not read any
    production register.  The caller supplies the same pure evidence mapping the G1.1
    function already accepts, or an already-built MemberReconstruction.
    """

    spec = B17_SPEC

    def reconstruct(
        self,
        evidence: Mapping[str, Any] | MemberReconstruction | None = None,
        *,
        admitted_sources: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> FeatureReconstruction:
        admitted = admit_design_sources(
            admitted_sources or default_sarsfield_design_sources())
        if isinstance(evidence, MemberReconstruction):
            member = evidence
        elif isinstance(evidence, Mapping):
            member = reconstruct_member_from_design_evidence(
                admitted_sources=admitted, **dict(evidence))
        else:
            raise FeatureReconstructionRefused(
                "B17_EVIDENCE_REQUIRED",
                "B17 requires a MemberReconstruction or the G1.1 evidence mapping.")
        _validate_b17_member(member, admitted)
        fields, derivations = _b17_fields(member)
        completeness = assess_reconstruction_completeness(fields, self.spec)
        approval = unapproved_approval_state(
            feature_id=member.mark, feature_type=self.spec.feature_type,
            required_scopes=self.spec.required_approval_scopes,
            completeness=completeness, design_sources=admitted)
        sources = _sources([
            source for field in fields for source in field.all_sources])
        feature_id = stable_feature_id(
            self.spec.feature_type,
            {"identity": member.mark, "member_id": member.member_id,
             "fields": [field.as_mapping() for field in fields]})
        result = FeatureReconstruction(
            schema=FEATURE_RECONSTRUCTION_SCHEMA,
            milestone=FEATURE_MILESTONE,
            feature_id=feature_id,
            feature_type=self.spec.feature_type,
            variant=self.spec.variant,
            identity=member.mark,
            identity_status=FACT,
            scope={
                "design_identity": member.mark,
                "member_id": member.member_id,
                "detail_reference": "Detail 38 on S401 page 12 rev E",
                "evidence_authority": "G1.1",
            },
            overall_status=FEATURE_STATUS_PARTIAL,
            fields=fields,
            derivations=derivations,
            unresolved_fields=tuple(
                field.field for field in fields if not field.admitted),
            blockers=tuple(member.blockers) + (
                "The 380 mm length is a candidate INFERENCE, not an admitted "
                "fabrication dimension.",
                "The member type is conflicted by the drawing's own BEAM "
                "SCHEDULE.",
                "The physical quantity and grade are not established.",
            ),
            sources=sources,
            completeness=completeness,
            approval_record_validation=approval.approval_record_validation,
            verification_evidence_validation=(
                approval.verification_evidence_validation),
            trusted_attestation_verification=(
                approval.trusted_attestation_verification),
            fabrication_permission=approval.fabrication_permission,
            capabilities={
                "safe_representation": True,
                "autonomous_feature_recognition": False,
                "automatic_evidence_extraction": False,
                "autonomous_interpretation": False,
                "geometry_invention": False,
                "real_world_authenticity_proven": False,
                "production_trust_anchor_used": False,
            },
            notes=(
                "B17 is adapted from the existing G1.1 member reconstruction; no "
                "new evidence system was created.",
                "The 380 mm length candidate is INFERENCE only and cannot be used "
                "as a fabrication dimension.",
                "The design grouping is not a fabrication assembly.",
                "No real engineering approval exists; all approval levels are "
                "false and fabrication permission is not granted.",
            ))
        validate_feature_reconstruction(result, self.spec)
        return result


def _b17_fields(
    member: MemberReconstruction,
) -> tuple[tuple[FeatureField, ...], tuple[FeatureDerivation, ...]]:
    entity_type = B17_FEATURE_TYPE
    entity_id = member.mark
    fields: list[FeatureField] = []
    derivations: list[FeatureDerivation] = []
    fallback_source: GeometrySource | None = None
    for item in member.fields:
        if item.source:
            fallback_source = _member_geometry_source(item.source)
            break
    for item in member.fields:
        geometry = _member_geometry_field(item, fallback_source)
        sources = tuple(
            _member_geometry_source(source) for source in item.sources)
        fields.append(FeatureField(
            geometry=geometry, sources=_sources(sources),
            detail=item.detail, text=item.text,
            calculation_inputs=tuple(item.calculation_inputs),
            conflicts=tuple(item.conflicts), unknown=tuple(item.unknown),
            annotations=dict(item.extra)))
        if item.field == "length" and item.calculation:
            derivations.append(_derivation(
                "B17-D-length-candidate", "length", item.calculation,
                (DerivationInput("upper_level_mm", 22880.0, "mm"),
                 DerivationInput("lower_level_mm", 22500.0, "mm")),
                item.value, "mm", "CANDIDATE_ONLY", INFERENCE,
                tuple(_member_geometry_source(source) for source in item.sources),
                conflicts=(
                    "The 250SHS post is not labelled B17; the association is an "
                    "inference.",)))
        if item.status == DERIVED:
            inputs = tuple(
                DerivationInput(f"input_{index + 1}", value)
                for index, value in enumerate(item.calculation_inputs))
            derivations.append(_derivation(
                f"B17-D-{item.field}", item.field,
                item.calculation or "derived from admitted evidence",
                inputs, item.value, None, "GEOMETRY", DERIVED,
                tuple(_member_geometry_source(source) for source in item.sources),
                fabrication_use="PERMITTED_IF_DECIDED"))
    return tuple(fields), tuple(derivations)


def _member_geometry_source(reference: Mapping[str, Any]) -> GeometrySource:
    return _geometry_source(reference)


def _member_geometry_field(
    item: ReconstructionField, fallback_source: GeometrySource | None,
) -> GeometryField:
    source = _member_geometry_source(item.source) if item.source else None
    status = item.status
    value = item.value
    reason = item.statement or "; ".join(item.conflicts) or None
    if status == NOT_ESTABLISHED:
        value = None
        reason = reason or "not established by the admitted design evidence"
    elif status in (INFERENCE, UNRESOLVED, ENGINEERING_APPROVAL_REQUIRED):
        reason = reason or "the admitted evidence does not decide this field"
    elif status == CONFLICTED:
        reason = reason or "competing admitted evidence"
    elif status in (FACT, DERIVED) and source is None:
        source = fallback_source
    if status in (FACT, DERIVED) and source is None:
        status = NOT_ESTABLISHED
        value = None
        reason = "no admitted source is available for this field"
    return GeometryField(
        entity_type=B17_FEATURE_TYPE,
        entity_id="B17",
        field=item.field,
        value=value,
        status=status,
        source=source,
        calculation=item.calculation,
        conflict_id=(f"B17-{item.field}" if status == CONFLICTED else None),
        reason=reason,
        candidates=tuple(item.conflicts),
    )


def build_default_registry() -> FeatureRegistry:
    """Compose the G1.4 registry from the two feature implementations."""
    registry = FeatureRegistry()
    registry.register(ST2FeatureReconstructor())
    registry.register(ST2FeatureReconstructor(spec=ST2_SECTION_EE_SPEC))
    registry.register(B17FeatureAdapter())
    return registry
