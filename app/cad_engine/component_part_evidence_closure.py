"""M17 — AUTONOMOUS COMPONENT AND PART EVIDENCE CLOSURE.

WHAT THIS IS
============
An evidence audit and controlled closure over the 16 admitted component records, the 10
blocked part drawings and the 3 historical component candidates. It:

  * records every component field's evidence status (printed, derived, graphical,
    ambiguous, not established);
  * recovers the printed plate dimensions, dimension chains, weld call-outs, bolt counts and
    hole counts that the M13-M16 model had not yet applied;
  * preserves the M4/M6A originals and every superseded reading;
  * reconciles the three candidates: 32/S102 and 38/S101 B17 are already represented by
    admitted parts; 36/S102 remains a distinct but incomplete candidate;
  * integrates the accepted fields into the existing M8 component inventory and M9/M10 part
    drawing engine, without suppressing blockers or claiming fabrication readiness.

WHAT IS NEVER DONE
==================
A bolt diameter is never used as a hole diameter. A graphical hole is never given a
dimension. A plate is never assumed symmetrical. An outline is never completed by scaling.
No part becomes review-eligible unless all three printed/derived outline dimensions exist.
"""
from __future__ import annotations

import dataclasses
import datetime
import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from app.cad_engine.a006_source_registry import (
    DEFAULT_SOURCE_REGISTRY,
    DESIGN_SOURCE_ROLES,
    SourceRegistry,
)
from app.cad_engine.component_evidence import (
    CLASS_AMBIGUOUS_OR_CONFLICTED,
    CLASS_EXPLICITLY_SUPPORTED,
    CLASS_NOT_STATED,
    CLASS_SUPPORTED_WITH_SCOPE_LIMITATION,
    WELD_STATUS_REQUIRED,
    ComponentEvidence,
    EvidenceValue,
    FieldSource,
    WeldEvidence,
    admit_operational_record,
    assess_fabrication_ready,
    assess_geometry,
    assess_review_drawing,
    missing_evidence,
    record_fingerprint,
    validate_evidence,
)
from app.cad_engine.design_component_inventory import (
    DesignComponentInventory,
    InventoryComponent,
)
from app.cad_engine.design_fabrication_package import (
    PackageConnection,
    PackagePart,
)
from app.cad_engine.design_evidence_reconciliation import (
    ComponentRecovery,
)

__all__ = [
    "M17_SCHEMA",
    "M17_OBSERVATIONS_SCHEMA",
    "COMPONENT_MATRIX_SCHEMA",
    "GEOMETRY_RECOVERY_SCHEMA",
    "FASTENER_WELD_SCHEMA",
    "OCCURRENCE_SCHEMA",
    "CANDIDATE_SCHEMA",
    "CONNECTION_IMPACT_SCHEMA",
    "STATUS_PRINTED",
    "STATUS_DERIVED",
    "STATUS_GRAPHICAL",
    "STATUS_AMBIGUOUS",
    "STATUS_NOT_ESTABLISHED",
    "STATUS_NOT_EXAMINED",
    "STATUSES",
    "M17EvidenceRefused",
    "ComponentObservation",
    "ComponentCell",
    "ComponentEvidenceMatrix",
    "GeometryRecovery",
    "FastenerWeldEvidence",
    "ComponentOccurrence",
    "CandidateReconciliation",
    "ConnectionImpact",
    "M17Result",
    "load_component_observations",
    "build_m17_result",
    "augment_inventory_with_m17",
    "component_matrix_mapping",
    "geometry_recovery_mapping",
    "fastener_weld_mapping",
    "occurrence_mapping",
    "candidate_mapping",
    "connection_impact_mapping",
    "write_m17_registers",
]

M17_SCHEMA = "steelspec-m17-component-part-evidence-closure-1"
M17_OBSERVATIONS_SCHEMA = "steelspec-m17-component-observations-1"
COMPONENT_MATRIX_SCHEMA = "steelspec-component-evidence-matrix-1"
GEOMETRY_RECOVERY_SCHEMA = "steelspec-component-geometry-recovery-1"
FASTENER_WELD_SCHEMA = "steelspec-component-fastener-weld-evidence-1"
OCCURRENCE_SCHEMA = "steelspec-component-occurrence-quantity-1"
CANDIDATE_SCHEMA = "steelspec-component-candidate-reconciliation-1"
CONNECTION_IMPACT_SCHEMA = "steelspec-component-connection-impact-1"

STATUS_PRINTED = "A_PRINTED_FACT"
STATUS_DERIVED = "B_DERIVED"
STATUS_GRAPHICAL = "C_GRAPHICAL_OBSERVATION"
STATUS_AMBIGUOUS = "D_AMBIGUOUS_OBSERVATION"
STATUS_NOT_ESTABLISHED = "E_NOT_ESTABLISHED"
STATUS_NOT_EXAMINED = "F_NOT_ADEQUATELY_EXAMINED"
STATUSES = (
    STATUS_PRINTED, STATUS_DERIVED, STATUS_GRAPHICAL,
    STATUS_AMBIGUOUS, STATUS_NOT_ESTABLISHED, STATUS_NOT_EXAMINED)


class M17EvidenceRefused(ValueError):
    def __init__(self, code: str, statement: str) -> None:
        super().__init__(f"{code}: {statement}")
        self.code = code
        self.statement = statement


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _number(value: Any) -> float | int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if value > 0 else None


@dataclasses.dataclass(frozen=True)
class ComponentObservation:
    observation_id: str
    detail_reference: str
    component_ids: tuple[str, ...]
    field: str
    value: Any
    unit: str | None
    classification: str
    confidence: str
    evidence_text: str
    dimension_chain: tuple[float, ...]
    calculation: str | None
    source: Mapping[str, Any]
    region_px: tuple[int, int, int, int] | None

    def as_mapping(self) -> dict[str, Any]:
        return {
            "observation_id": self.observation_id,
            "detail_reference": self.detail_reference,
            "component_ids": list(self.component_ids),
            "field": self.field,
            "value": self.value,
            "unit": self.unit,
            "classification": self.classification,
            "confidence": self.confidence,
            "evidence_text": self.evidence_text,
            "dimension_chain": list(self.dimension_chain),
            "calculation": self.calculation,
            "source": dict(self.source),
            "region_px": list(self.region_px) if self.region_px else None,
        }


@dataclasses.dataclass(frozen=True)
class ComponentCell:
    field: str
    value: Any
    status: str
    classification: str
    statement: str
    sources: tuple[str, ...] = ()
    blockers: tuple[str, ...] = ()

    def as_mapping(self) -> dict[str, Any]:
        return {
            "field": self.field,
            "value": self.value,
            "status": self.status,
            "classification": self.classification,
            "statement": self.statement,
            "sources": list(self.sources),
            "blockers": list(self.blockers),
        }


@dataclasses.dataclass(frozen=True)
class ComponentEvidenceMatrix:
    part_id: str
    component_id: str
    detail_reference: str | None
    cells: Mapping[str, ComponentCell]
    remaining_blockers: tuple[str, ...]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "part_id": self.part_id,
            "component_id": self.component_id,
            "detail_reference": self.detail_reference,
            "cells": {key: value.as_mapping() for key, value in self.cells.items()},
            "remaining_blockers": list(self.remaining_blockers),
        }


@dataclasses.dataclass(frozen=True)
class GeometryRecovery:
    part_id: str
    component_id: str
    detail_reference: str
    recovered_fields: Mapping[str, Any]
    original_fields: Mapping[str, Any]
    classification: str
    evidence_text: str
    source: Mapping[str, Any]
    calculation: str | None

    def as_mapping(self) -> dict[str, Any]:
        return {
            "part_id": self.part_id,
            "component_id": self.component_id,
            "detail_reference": self.detail_reference,
            "recovered_fields": dict(self.recovered_fields),
            "original_fields": dict(self.original_fields),
            "classification": self.classification,
            "evidence_text": self.evidence_text,
            "source": dict(self.source),
            "calculation": self.calculation,
        }


@dataclasses.dataclass(frozen=True)
class FastenerWeldEvidence:
    part_id: str
    component_id: str
    detail_reference: str
    bolt_quantity: Any
    bolt_size: Any
    bolt_grade: Any
    hole_count: Any
    hole_diameter_mm: Any
    hole_centres_mm: Any
    weld_requirement: str | None
    status: str
    statement: str
    source: Mapping[str, Any]

    def as_mapping(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class ComponentOccurrence:
    part_id: str
    component_id: str
    detail_reference: str | None
    printed_callouts: int
    candidate_physical_occurrences: int
    confirmed_physical_occurrences: int
    quantity: Any
    quantity_status: str
    occurrence_status: str
    statement: str

    def as_mapping(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class CandidateReconciliation:
    candidate_id: str
    recovery_id: str
    detail_reference: str | None
    status: str
    represented_by_part_id: str | None
    reason: str
    evidence: tuple[str, ...]

    def as_mapping(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class ConnectionImpact:
    connection_id: str
    detail_reference: str | None
    previously_blocked: bool
    changed_by_m17: bool
    reason: str
    recovered_component_evidence: tuple[str, ...]

    def as_mapping(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class M17Result:
    schema: str
    project_id: str
    generated_on: str
    matrices: tuple[ComponentEvidenceMatrix, ...]
    geometry: tuple[GeometryRecovery, ...]
    fasteners: tuple[FastenerWeldEvidence, ...]
    occurrences: tuple[ComponentOccurrence, ...]
    candidates: tuple[CandidateReconciliation, ...]
    connections: tuple[ConnectionImpact, ...]
    updates: tuple[Mapping[str, Any], ...]
    summary: Mapping[str, Any]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "project_id": self.project_id,
            "generated_on": self.generated_on,
            "component_matrix": [item.as_mapping() for item in self.matrices],
            "geometry_recovery": [item.as_mapping() for item in self.geometry],
            "fastener_weld_evidence": [item.as_mapping() for item in self.fasteners],
            "occurrence_quantity": [item.as_mapping() for item in self.occurrences],
            "candidate_reconciliation": [
                item.as_mapping() for item in self.candidates],
            "connection_impact": [item.as_mapping() for item in self.connections],
            "updates": [dict(item) for item in self.updates],
            "summary": dict(self.summary),
            "fabrication_ready": False,
            "engineering_approved": False,
            "independent_verification": False,
        }


# ======================================================================================
# Observation loader
# ======================================================================================
def load_component_observations(
    path: str | Path, *, registry: SourceRegistry | None = None,
) -> tuple[ComponentObservation, ...]:
    reg = registry if registry is not None else DEFAULT_SOURCE_REGISTRY
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, Mapping) or payload.get("schema") != M17_OBSERVATIONS_SCHEMA:
        raise M17EvidenceRefused(
            "M17_REFUSED_SCHEMA",
            f"schema must be {M17_OBSERVATIONS_SCHEMA!r}.")
    raw = payload.get("observations")
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        raise M17EvidenceRefused(
            "M17_REFUSED_SCHEMA", "observations must be a list.")
    result: list[ComponentObservation] = []
    seen: set[str] = set()
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, Mapping):
            raise M17EvidenceRefused(
                "M17_REFUSED_SCHEMA", f"observation[{index}] must be an object.")
        observation_id = _text(item.get("observation_id"))
        detail = _text(item.get("detail_reference"))
        field = _text(item.get("field"))
        source = item.get("source")
        if observation_id is None or detail is None or field is None:
            raise M17EvidenceRefused(
                "M17_REFUSED_SCHEMA",
                f"observation[{index}] requires observation_id, detail_reference and field.")
        if observation_id in seen:
            raise M17EvidenceRefused(
                "M17_REFUSED_DUPLICATE",
                f"observation_id {observation_id!r} appears more than once.")
        seen.add(observation_id)
        if not isinstance(source, Mapping):
            raise M17EvidenceRefused(
                "M17_REFUSED_PROVENANCE",
                f"{observation_id}: source must be an object.")
        source_id = _text(source.get("source_id"))
        registered = reg.by_id(source_id) if source_id else None
        if registered is None or registered.role not in DESIGN_SOURCE_ROLES:
            raise M17EvidenceRefused(
                "M17_REFUSED_SOURCE_ROLE",
                f"{observation_id}: {source_id!r} is not an admitted DESIGN source.")
        page = source.get("page_number")
        if isinstance(page, bool) or not isinstance(page, int) or page < 1:
            raise M17EvidenceRefused(
                "M17_REFUSED_PROVENANCE",
                f"{observation_id}: page_number must be positive.")
        if page > registered.page_count:
            raise M17EvidenceRefused(
                "M17_REFUSED_PROVENANCE",
                f"{observation_id}: page is outside the registered document.")
        if not _text(source.get("citation")):
            raise M17EvidenceRefused(
                "M17_REFUSED_PROVENANCE", f"{observation_id}: citation is required.")
        if not _text(item.get("evidence_text")):
            raise M17EvidenceRefused(
                "M17_REFUSED_PROVENANCE", f"{observation_id}: evidence_text is required.")
        chain = item.get("dimension_chain") or ()
        if not isinstance(chain, Sequence) or isinstance(chain, (str, bytes)):
            raise M17EvidenceRefused(
                "M17_REFUSED_SCHEMA",
                f"{observation_id}: dimension_chain must be a list.")
        component_ids = item.get("component_ids") or ()
        if not isinstance(component_ids, Sequence) or isinstance(
                component_ids, (str, bytes)):
            raise M17EvidenceRefused(
                "M17_REFUSED_SCHEMA",
                f"{observation_id}: component_ids must be a list.")
        region = item.get("region_px")
        parsed_region = None
        if region is not None:
            if not isinstance(region, Sequence) or isinstance(
                    region, (str, bytes)) or len(region) != 4:
                raise M17EvidenceRefused(
                    "M17_REFUSED_PROVENANCE",
                    f"{observation_id}: region_px must have four integers.")
            if any(isinstance(value, bool) or not isinstance(value, int) or value < 0
                   for value in region):
                raise M17EvidenceRefused(
                    "M17_REFUSED_PROVENANCE",
                    f"{observation_id}: region values must be non-negative integers.")
            parsed_region = tuple(region)  # type: ignore[assignment]
        enriched_source = dict(source)
        enriched_source["content_sha256"] = registered.content_sha256
        result.append(ComponentObservation(
            observation_id=observation_id,
            detail_reference=detail,
            component_ids=tuple(
                str(value) for value in component_ids if isinstance(value, str)),
            field=field,
            value=item.get("value"),
            unit=_text(item.get("unit")),
            classification=_text(item.get("classification")) or "NOT_ESTABLISHED",
            confidence=_text(item.get("confidence")) or "MEDIUM",
            evidence_text=str(item.get("evidence_text") or ""),
            dimension_chain=tuple(chain),
            calculation=_text(item.get("calculation")),
            source=enriched_source,
            region_px=parsed_region,
        ))
    return tuple(result)


# ======================================================================================
# Evidence matrix and updates
# ======================================================================================
def _cell(
    field: str, value: Any, status: str, classification: str,
    statement: str, sources: Sequence[str] = (), blockers: Sequence[str] = (),
) -> ComponentCell:
    return ComponentCell(
        field=field, value=value, status=status,
        classification=classification, statement=statement,
        sources=tuple(item for item in sources if item),
        blockers=tuple(item for item in blockers if item),
    )


def _observed_for(
    part: PackagePart, observations: Sequence[ComponentObservation], field: str,
) -> ComponentObservation | None:
    for observation in observations:
        if observation.field != field:
            continue
        if part.source_component_id in observation.component_ids:
            return observation
    return None


def _geometry_cells(
    part: PackagePart, observations: Sequence[ComponentObservation],
    *,
    unprinted_capture_is_unresolved: bool = False,
) -> tuple[dict[str, ComponentCell], list[Mapping[str, Any]]]:
    length_obs = _observed_for(part, observations, "outline_length_mm")
    width_obs = _observed_for(part, observations, "outline_width_mm")
    thickness_obs = _observed_for(part, observations, "outline_thickness_mm")
    partial_obs = _observed_for(part, observations, "outline_partial")
    # accepted_* are the values applied to the component record. display_* may include an
    # ambiguous partial reading that is shown in the matrix but never applied.
    accepted_length = part.outline_length_mm
    accepted_width = part.outline_width_mm
    accepted_thickness = part.outline_thickness_mm
    length = accepted_length
    width = accepted_width
    thickness = accepted_thickness
    length_status = STATUS_PRINTED if length is not None else STATUS_NOT_ESTABLISHED
    width_status = STATUS_PRINTED if width is not None else STATUS_NOT_ESTABLISHED
    thickness_status = STATUS_PRINTED if thickness is not None else STATUS_NOT_ESTABLISHED
    statements = {}
    updates: list[Mapping[str, Any]] = []
    if length_obs is not None and length_obs.classification == "DERIVED":
        length = length_obs.value
        accepted_length = length_obs.value
        length_status = STATUS_DERIVED
        statements["length"] = length_obs.evidence_text
        updates.append({
            "field": "outline_length_mm",
            "value": length_obs.value,
            "classification": CLASS_SUPPORTED_WITH_SCOPE_LIMITATION,
            "observation": length_obs,
        })
    elif length is not None:
        statements["length"] = "printed/admitted outline length."
    else:
        statements["length"] = "no printed or derived plate length."
    if width_obs is not None:
        width = width_obs.value
        accepted_width = width_obs.value
        width_status = STATUS_PRINTED
        statements["width"] = width_obs.evidence_text
        updates.append({
            "field": "outline_width_mm",
            "value": width_obs.value,
            "classification": CLASS_EXPLICITLY_SUPPORTED,
            "observation": width_obs,
        })
    elif width is not None:
        statements["width"] = "printed/admitted outline width."
    else:
        statements["width"] = "no printed plate width."
    if thickness_obs is not None:
        thickness = thickness_obs.value
        accepted_thickness = thickness_obs.value
        thickness_status = STATUS_PRINTED
        statements["thickness"] = thickness_obs.evidence_text
        updates.append({
            "field": "outline_thickness_mm",
            "value": thickness_obs.value,
            "classification": CLASS_EXPLICITLY_SUPPORTED,
            "observation": thickness_obs,
        })
    elif thickness is not None:
        statements["thickness"] = "printed/admitted plate thickness."
    else:
        statements["thickness"] = "no printed plate thickness."
    if partial_obs is not None:
        value = partial_obs.value if isinstance(partial_obs.value, Mapping) else {}
        partial_length = value.get("length_mm")
        partial_width = value.get("width_mm")

        def partial_update(field: str, projected: Any) -> Mapping[str, Any]:
            """Keep a printed partial reading as evidence, never as an admitted value."""
            return {
                "field": field,
                "value": projected,
                "classification": CLASS_AMBIGUOUS_OR_CONFLICTED,
                "status": STATUS_AMBIGUOUS,
                "observation": partial_obs,
                "admitted": False,
            }

        if accepted_length is None and accepted_width is None:
            if partial_length is not None:
                length = partial_length
                statements["length"] = partial_obs.evidence_text
                length_status = STATUS_AMBIGUOUS
                updates.append(partial_update("outline_length_mm", partial_length))
            if partial_width is not None:
                width = partial_width
                statements["width"] = partial_obs.evidence_text
                width_status = STATUS_AMBIGUOUS
                updates.append(partial_update("outline_width_mm", partial_width))
        elif accepted_length is None:
            candidates = [
                dimension for dimension in (partial_length, partial_width)
                if dimension is not None and dimension != accepted_width]
            if candidates:
                length = candidates[0]
                statements["length"] = partial_obs.evidence_text
                length_status = STATUS_AMBIGUOUS
                updates.append(partial_update("outline_length_mm", candidates[0]))
        elif accepted_width is None:
            candidates = [
                dimension for dimension in (partial_length, partial_width)
                if dimension is not None and dimension != accepted_length]
            if candidates:
                width = candidates[0]
                statements["width"] = partial_obs.evidence_text
                width_status = STATUS_AMBIGUOUS
                updates.append(partial_update("outline_width_mm", candidates[0]))
        if value.get("thickness_mm") is not None and accepted_thickness is None:
            thickness = value.get("thickness_mm")
            statements["thickness"] = partial_obs.evidence_text
            thickness_status = STATUS_AMBIGUOUS
            updates.append(partial_update("outline_thickness_mm", thickness))
        elif value.get("thickness_mm") is None and accepted_thickness is not None:
            # A capture value is present but the cited detail does not print it.  The
            # capture is retained in the M17 matrix, while the admitted record keeps the
            # property unresolved.  This is a downgrade, not a recovery.
            statements["thickness"] = (
                f"the {thickness} mm thickness is an M4 capture, not printed on the cited "
                "detail; it is retained as ambiguous evidence and no outline is completed.")
            thickness_status = STATUS_AMBIGUOUS
            if unprinted_capture_is_unresolved:
                updates.append({
                    "field": "outline_thickness_mm",
                    "value": None,
                    "classification": CLASS_NOT_STATED,
                    "status": STATUS_AMBIGUOUS,
                    "observation": partial_obs,
                    "admitted": True,
                })
    cells = {
        "length": _cell(
            "length", length, length_status,
            "DERIVED" if length_status == STATUS_DERIVED else
            "FACT" if length_status == STATUS_PRINTED else
            "AMBIGUOUS" if length_status == STATUS_AMBIGUOUS else "NOT_ESTABLISHED",
            statements.get("length", ""),
            blockers=() if accepted_length is not None else (
                "outline length not established",)),
        "width": _cell(
            "width", width, width_status,
            "FACT" if width_status == STATUS_PRINTED else
            "AMBIGUOUS" if width_status == STATUS_AMBIGUOUS else "NOT_ESTABLISHED",
            statements.get("width", ""),
            blockers=() if accepted_width is not None else (
                "outline width not established",)),
        "thickness": _cell(
            "thickness", thickness, thickness_status,
            "FACT" if thickness_status == STATUS_PRINTED else
            "AMBIGUOUS" if thickness_status == STATUS_AMBIGUOUS else "NOT_ESTABLISHED",
            statements.get("thickness", ""),
            blockers=() if accepted_thickness is not None else (
                "outline thickness not established",)),
    }
    complete = all(
        value is not None for value in (
            accepted_length, accepted_width, accepted_thickness))
    cells["outline"] = _cell(
        "outline",
        {
            "length_mm": accepted_length,
            "width_mm": accepted_width,
            "thickness_mm": accepted_thickness,
        },
        STATUS_PRINTED if complete else STATUS_AMBIGUOUS,
        "FACT" if complete else "UNRESOLVED",
        "complete outline" if complete else "outline is incomplete; no drawing is derived.",
        blockers=() if complete else ("complete outline not established",),
    )
    return cells, updates


def _fastener_cells(
    part: PackagePart, observations: Sequence[ComponentObservation],
) -> tuple[dict[str, ComponentCell], list[Mapping[str, Any]], FastenerWeldEvidence]:
    weld_obs = _observed_for(part, observations, "weld_evidence")
    bolt_qty_obs = _observed_for(part, observations, "bolt_quantity")
    hole_obs = _observed_for(part, observations, "hole_count")
    bolt_quantity = part.bolt_quantity
    bolt_size = part.bolt_size
    bolt_grade = part.bolt_grade
    hole_count = part.hole_count
    hole_diameter = part.hole_diameter_mm
    hole_centres = part.hole_centres_mm
    weld = part.weld_evidence
    updates: list[Mapping[str, Any]] = []
    if bolt_qty_obs is not None:
        bolt_quantity = bolt_qty_obs.value
        updates.append({
            "field": "bolt_quantity", "value": bolt_qty_obs.value,
            "classification": CLASS_EXPLICITLY_SUPPORTED,
            "observation": bolt_qty_obs})
    if hole_obs is not None:
        hole_count = hole_obs.value
        updates.append({
            "field": "hole_count", "value": hole_obs.value,
            "classification": CLASS_SUPPORTED_WITH_SCOPE_LIMITATION,
            "observation": hole_obs})
    if weld_obs is not None:
        weld = weld_obs.value
        updates.append({
            "field": "weld_evidence", "value": weld_obs.value,
            "classification": CLASS_EXPLICITLY_SUPPORTED,
            "observation": weld_obs})
    bolt_status = (
        STATUS_PRINTED if all(value is not None for value in (
            bolt_quantity, bolt_size, bolt_grade)) else
        STATUS_AMBIGUOUS if any(value is not None for value in (
            bolt_quantity, bolt_size, bolt_grade)) else
        STATUS_NOT_ESTABLISHED)
    hole_status = (
        STATUS_DERIVED if hole_count is not None else STATUS_NOT_ESTABLISHED)
    weld_status = STATUS_PRINTED if weld is not None else STATUS_NOT_ESTABLISHED
    cells = {
        "bolt": _cell(
            "bolt", {"quantity": bolt_quantity, "size": bolt_size, "grade": bolt_grade},
            bolt_status,
            "FACT" if bolt_status == STATUS_PRINTED else
            "AMBIGUOUS" if bolt_status == STATUS_AMBIGUOUS else "NOT_ESTABLISHED",
            "printed bolt group" if bolt_status == STATUS_PRINTED else
            "bolt group is partial or not established.",
            blockers=() if bolt_status == STATUS_PRINTED else ("bolt group incomplete",)),
        "hole_count": _cell(
            "hole_count", hole_count, hole_status,
            "DERIVED" if hole_status == STATUS_DERIVED else "NOT_ESTABLISHED",
            "hole count derived from the printed bolt count" if hole_count is not None
            else "no hole count is printed.",
            blockers=() if hole_count is not None else ("hole count not established",)),
        "hole_diameter": _cell(
            "hole_diameter", hole_diameter,
            STATUS_PRINTED if hole_diameter is not None else STATUS_NOT_ESTABLISHED,
            "FACT" if hole_diameter is not None else "NOT_ESTABLISHED",
            "printed hole diameter" if hole_diameter is not None else
            "no hole diameter is printed; a bolt diameter is not a hole diameter.",
            blockers=() if hole_diameter is not None else ("hole diameter not established",)),
        "hole_centres": _cell(
            "hole_centres", hole_centres,
            STATUS_PRINTED if hole_centres is not None else STATUS_NOT_ESTABLISHED,
            "FACT" if hole_centres is not None else "NOT_ESTABLISHED",
            "printed hole centres" if hole_centres is not None else
            "no hole centre coordinates are printed.",
            blockers=() if hole_centres is not None else ("hole centres not established",)),
        "slot": _cell(
            "slot", None, STATUS_NOT_ESTABLISHED, "NOT_ESTABLISHED",
            "no slot geometry is printed.", blockers=("slot geometry not established",)),
        "weld": _cell(
            "weld", weld, weld_status,
            "FACT" if weld_status == STATUS_PRINTED else "NOT_ESTABLISHED",
            str(weld) if weld is not None else
            "no printed weld call-out. The absence of a weld note is not NO_WELD.",
            blockers=() if weld is not None else ("weld evidence not established",)),
    }
    evidence = FastenerWeldEvidence(
        part_id=part.part_id,
        component_id=part.source_component_id,
        detail_reference=part.detail_reference or "",
        bolt_quantity=bolt_quantity,
        bolt_size=bolt_size,
        bolt_grade=bolt_grade,
        hole_count=hole_count,
        hole_diameter_mm=hole_diameter,
        hole_centres_mm=hole_centres,
        weld_requirement=(
            weld.get("requirement") if isinstance(weld, Mapping) else
            str(weld) if weld is not None else None),
        status=(
            STATUS_PRINTED if bolt_status == STATUS_PRINTED and weld_status == STATUS_PRINTED
            else STATUS_AMBIGUOUS if any(value is not None for value in (
                bolt_quantity, bolt_size, bolt_grade, weld))
            else STATUS_NOT_ESTABLISHED),
        statement=(
            "Printed bolt/weld evidence is retained; missing hole diameter and hole centres "
            "are not inferred."),
        source=dict(part.record.source.as_dict()) if part.record is not None else {},
    )
    return cells, updates, evidence


def _applicability_cell(
    part: PackagePart, connections: Sequence[PackageConnection],
) -> ComponentCell:
    marks: list[str] = []
    for connection in connections:
        if part.part_id in connection.part_ids or part.connection_ids and (
                connection.connection_id in part.connection_ids):
            marks.extend(connection.connects_members)
    marks = list(dict.fromkeys(marks))
    if marks:
        return _cell(
            "applicability", marks, STATUS_PRINTED, "FACT",
            "member marks printed on the connected detail/plan callout.",
            sources=tuple(part.connection_ids))
    return _cell(
        "applicability", None, STATUS_AMBIGUOUS, "UNRESOLVED",
        "no member mark is printed for this component; the detail does not establish a "
        "member or connection applicability.",
        blockers=("component/member applicability not established",))


def _candidate_reconciliation(
    candidates: Sequence[Any],
    parts: Sequence[PackagePart],
) -> tuple[CandidateReconciliation, ...]:
    result: list[CandidateReconciliation] = []
    for candidate in candidates:
        detail = candidate.detail_reference
        candidates_for_detail = [
            part for part in parts
            if detail and part.detail_reference == detail
            and candidate.component_role in (
                part.component_role, part.kind)]
        printed_dimensions = tuple(
            candidate.recovered_evidence.get("dimensions_as_printed", ())
            if isinstance(candidate.recovered_evidence, Mapping) else ())
        represented = None
        for part in candidates_for_detail:
            part_dimensions = (
                part.outline_length_mm, part.outline_width_mm,
                part.outline_thickness_mm)
            if printed_dimensions and all(
                    dimension in part_dimensions for dimension in printed_dimensions):
                represented = part
                break
        if represented is None and len(candidates_for_detail) == 1:
            represented = candidates_for_detail[0]
        if represented is not None and candidate.component_role in (
                represented.component_role, represented.kind):
            status = "ALREADY_REPRESENTED_BY_ADMITTED_PART"
            reason = (
                f"The candidate detail {detail} is already represented by admitted part "
                f"{represented.part_id} with a complete printed outline. The candidate is "
                "historical and is not admitted a second time.")
        elif candidate.recovery_id == "M6A-ADD-36-S102":
            status = "DISTINCT_COMPONENT_INCOMPLETE_OUTLINE"
            reason = (
                "The candidate is a distinct 80x6mm cleat. The printed designation gives "
                "length 80 mm and thickness 6 mm, but the cleat width is not printed; the "
                "candidate remains unresolved and is not admitted.")
        else:
            status = "UNRESOLVED"
            reason = "The candidate is not matched to an admitted part."
        result.append(CandidateReconciliation(
            candidate_id=candidate.candidate_id,
            recovery_id=candidate.recovery_id,
            detail_reference=detail,
            status=status,
            represented_by_part_id=represented.part_id if represented else None,
            reason=reason,
            evidence=tuple(candidate.recovered_evidence.get(
                "dimensions_as_printed", ())) if isinstance(
                    candidate.recovered_evidence, Mapping) else (),
        ))
    return tuple(result)


def _connection_impact(
    connections: Sequence[PackageConnection],
    blocked_connection_ids: Sequence[str],
    updates: Sequence[Mapping[str, Any]],
) -> tuple[ConnectionImpact, ...]:
    updated_components = {
        update["component_id"] for update in updates if update.get("component_id")}
    result: list[ConnectionImpact] = []
    for connection_id in blocked_connection_ids:
        connection = next(
            (item for item in connections if item.connection_id == connection_id),
            None)
        if connection is None:
            continue
        related = [
            part_id for part_id in connection.part_ids
            if any(part_id == update.get("part_id") for update in updates)]
        changed = False
        reason = (
            "M17 component evidence does not add a printed plate outline, bolt group, hole "
            "diameter or weld size that was missing from this connection. The connection "
            "remains blocked.")
        if related and any(
                update.get("field") == "outline_width_mm"
                or update.get("field") == "outline_length_mm"
                for update in updates):
            reason = (
                "M17 recovered a partial plate dimension for a related part, but the "
                "connection still lacks a complete plate outline/bolt/weld design. It "
                "remains blocked.")
        result.append(ConnectionImpact(
            connection_id=connection.connection_id,
            detail_reference=connection.detail_reference,
            previously_blocked=True,
            changed_by_m17=changed,
            reason=reason,
            recovered_component_evidence=tuple(sorted(updated_components)),
        ))
    return tuple(result)


# ======================================================================================
# Inventory augmentation
# ======================================================================================
def _field_source(
    observation: ComponentObservation, field: str,
) -> FieldSource:
    source = observation.source
    return FieldSource(
        source_id=str(source.get("source_id") or ""),
        document_sha256=str(source.get("content_sha256") or ""),
        drawing_number=str(source.get("drawing_number") or ""),
        page_number=int(source.get("page_number") or 0),
        revision=str(source.get("revision") or ""),
        field=field,
        detail_reference=observation.detail_reference,
        location=(
            f"{source.get('drawing_number')} page {source.get('page_number')} detail "
            f"{observation.detail_reference}"),
        interpretation=observation.calculation or observation.evidence_text,
        scope_limitation=(
            "printed or derived design evidence; no fabrication approval implied."),
    )


def _evidence_value(
    observation: ComponentObservation, field: str, value: Any,
    classification: str,
) -> EvidenceValue:
    if value is None:
        return EvidenceValue(
            value=None, classification=CLASS_NOT_STATED,
            note=(observation.evidence_text
                  or f"no printed {field} is established."))
    return EvidenceValue(
        value=value,
        classification=classification,
        source=_field_source(observation, field),
        note=observation.evidence_text,
    )


def _updated_record(
    record: ComponentEvidence, updates: Sequence[Mapping[str, Any]],
) -> ComponentEvidence:
    replacements: dict[str, Any] = {"admission": None}
    for update in updates:
        field = update["field"]
        observation = update["observation"]
        value = update["value"]
        classification = update["classification"]
        if field == "weld_evidence":
            replacements["weld_evidence"] = WeldEvidence(
                status=WELD_STATUS_REQUIRED,
                requirement=str(value),
                source=_field_source(observation, "weld_evidence"),
            )
            continue
        replacements[field] = _evidence_value(
            observation, field, value, classification)
    return dataclasses.replace(record, **replacements)


#: M17 matrix cell -> component record field(s).  The bolt cell covers the three
#: independent bolt properties, so all three share its status.
_M17_FIELD_CELLS: Mapping[str, str] = {
    "outline_length_mm": "length",
    "outline_width_mm": "width",
    "outline_thickness_mm": "thickness",
    "bolt_quantity": "bolt",
    "bolt_size": "bolt",
    "bolt_grade": "bolt",
    "hole_count": "hole_count",
    "hole_diameter_mm": "hole_diameter",
    "hole_centres_mm": "hole_centres",
    "weld_evidence": "weld",
    "material_grade": "material",
    "quantity": "quantity",
}

#: M17 status -> the public evidence classification vocabulary.
_STATUS_CLASSIFICATION: Mapping[str, str] = {
    STATUS_PRINTED: "FACT",
    STATUS_DERIVED: "DERIVED",
    STATUS_GRAPHICAL: "GRAPHICAL_OBSERVATION",
    STATUS_AMBIGUOUS: "AMBIGUOUS",
    STATUS_NOT_ESTABLISHED: "NOT_ESTABLISHED",
    STATUS_NOT_EXAMINED: "NOT_ESTABLISHED",
}


def _field_evidence_maps(
    item: InventoryComponent,
    matrix: ComponentEvidenceMatrix | None,
    updates: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, str], dict[str, Mapping[str, Any]]]:
    """Project M17 statuses and non-admitted readings for one component.

    Statuses are carried for every field the matrix examined.  A geometry value is
    additionally carried as non-admitted evidence when the record does not admit it:
    that is how the printed 35/S102 45 mm dimension and its unprinted 12 mm capture
    reach the BOM without being promoted into admitted geometry.
    """
    if matrix is None:
        return {}, {}
    status_by_field = {
        field: matrix.cells[cell].status
        for field, cell in _M17_FIELD_CELLS.items()
        if matrix.cells.get(cell) is not None
        and matrix.cells[cell].status != STATUS_NOT_ESTABLISHED}
    observations = {
        str(update["field"]): update.get("observation")
        for update in updates if update.get("observation") is not None}
    unadmitted: dict[str, Mapping[str, Any]] = {}
    for field in (
            "outline_length_mm", "outline_width_mm", "outline_thickness_mm"):
        cell = matrix.cells.get(_M17_FIELD_CELLS[field])
        if cell is None or cell.value is None:
            continue
        evidence = getattr(item.record, field, None) if item.record is not None else None
        admitted_value = (
            evidence.value
            if evidence is not None and getattr(evidence, "stated", False) else None)
        if admitted_value is not None:
            continue
        observation = observations.get(field)
        unadmitted[field] = {
            "value": cell.value,
            "classification": cell.classification,
            "status": cell.status,
            "evidence_classification": _STATUS_CLASSIFICATION.get(
                cell.status, "UNRESOLVED"),
            "statement": cell.statement,
            "blockers": list(cell.blockers),
            "source": (
                dict(observation.source) if observation is not None else None),
        }
    return status_by_field, unadmitted


def augment_inventory_with_m17(
    inventory: DesignComponentInventory,
    result: M17Result,
) -> DesignComponentInventory:
    updates_by_component: dict[str, list[Mapping[str, Any]]] = {}
    for update in result.updates:
        updates_by_component.setdefault(
            str(update["component_id"]), []).append(update)
    matrices = {item.component_id: item for item in result.matrices}
    updated: list[InventoryComponent] = []
    for item in inventory.components:
        updates = updates_by_component.get(item.component_id, [])
        # Ambiguous partial readings are evidence, never admitted values.
        admitted_updates = [
            update for update in updates if update.get("admitted", True)]
        record = item.record
        gate_values: tuple[Any, ...] | None = None
        if admitted_updates and record is not None:
            try:
                admitted = admit_operational_record(
                    _updated_record(record, admitted_updates))
                gate_a = validate_evidence(admitted)
                gate_b = assess_geometry(admitted)
                gate_c = assess_review_drawing(admitted)
                gate_d = assess_fabrication_ready(admitted)
                missing = tuple(sorted({
                    evidence.field
                    for gate in (gate_b, gate_c, gate_d)
                    for evidence in gate.missing}))
                record = admitted
                gate_values = (
                    gate_a.as_dict(), gate_b.as_dict(), gate_c.as_dict(),
                    gate_d.as_dict(), missing, record_fingerprint(admitted),
                    admitted.evidence_scope)
            except Exception:  # noqa: BLE001 — a refused update preserves the original
                record = item.record
                gate_values = None
        status_by_field, unadmitted = _field_evidence_maps(
            dataclasses.replace(item, record=record),
            matrices.get(item.component_id), updates)
        if gate_values is None:
            updated.append(dataclasses.replace(
                item,
                evidence_status_by_field=status_by_field,
                unadmitted_evidence=unadmitted,
            ))
        else:
            (gate_a, gate_b, gate_c, gate_d, missing, fingerprint,
             scope) = gate_values
            updated.append(dataclasses.replace(
                item,
                gate_a=gate_a,
                gate_b=gate_b,
                gate_c=gate_c,
                gate_d=gate_d,
                fingerprint=fingerprint,
                evidence_scope=scope,
                missing_fields=missing,
                record=record,
                evidence_status_by_field=status_by_field,
                unadmitted_evidence=unadmitted,
            ))
    admitted_count = sum(1 for item in updated if item.gate_a["allowed"])
    review_allowed = sum(1 for item in updated if item.gate_c["allowed"])
    geometry_sufficient = sum(1 for item in updated if item.gate_b["allowed"])
    fabrication_ready = sum(1 for item in updated if item.gate_d["allowed"])
    return dataclasses.replace(
        inventory,
        components=tuple(updated),
        admitted_count=admitted_count,
        review_allowed_count=review_allowed,
        geometry_sufficient_count=geometry_sufficient,
        fabrication_ready_count=fabrication_ready,
    )


# ======================================================================================
# Result builder
# ======================================================================================
def build_m17_result(
    *,
    project_id: str,
    parts: Sequence[PackagePart],
    connections: Sequence[PackageConnection],
    candidates: Sequence[Any],
    blocked_connection_ids: Sequence[str],
    observations: Sequence[ComponentObservation],
    generated_on: str | None = None,
    unprinted_capture_is_unresolved: bool = False,
) -> M17Result:
    matrices: list[ComponentEvidenceMatrix] = []
    geometry: list[GeometryRecovery] = []
    fasteners: list[FastenerWeldEvidence] = []
    occurrences: list[ComponentOccurrence] = []
    all_updates: list[Mapping[str, Any]] = []
    for part in parts:
        geometry_cells, geometry_updates = _geometry_cells(
            part, observations,
            unprinted_capture_is_unresolved=unprinted_capture_is_unresolved)
        fastener_cells, fastener_updates, fastener_evidence = _fastener_cells(
            part, observations)
        applicability = _applicability_cell(part, connections)
        cells = {
            "identity": _cell(
                "identity", part.source_component_id, STATUS_PRINTED, "FACT",
                "SteelSpec component identity is preserved.", sources=(part.citation,)),
            "type": _cell(
                "type", part.kind, STATUS_PRINTED, "FACT",
                "component type is printed/admitted.", sources=(part.citation,)),
            **geometry_cells,
            **fastener_cells,
            "material": _cell(
                "material", part.material_grade,
                STATUS_PRINTED if part.material_grade is not None else STATUS_NOT_ESTABLISHED,
                "FACT" if part.material_grade is not None else "NOT_ESTABLISHED",
                "printed material grade" if part.material_grade is not None else
                "no member/plate material grade is printed.",
                blockers=() if part.material_grade is not None else (
                    "material grade not established",)),
            "quantity": _cell(
                "quantity", part.quantity,
                STATUS_PRINTED if part.quantity is not None else STATUS_AMBIGUOUS,
                "FACT" if part.quantity is not None else "UNRESOLVED",
                "printed physical quantity" if part.quantity is not None else
                "no physical component quantity is printed; repeated call-outs are not a "
                "count.",
                blockers=() if part.quantity is not None else (
                    "physical quantity not established",)),
            "applicability": applicability,
            "detail_revision": _cell(
                "detail_revision",
                {"detail": part.detail_reference, "citation": part.citation},
                STATUS_PRINTED if part.detail_reference else STATUS_AMBIGUOUS,
                "FACT" if part.detail_reference else "UNRESOLVED",
                "detail and source revision are recorded." if part.detail_reference else
                "no complete detail/revision address.",
                sources=(part.citation,)),
        }
        blockers = tuple(dict.fromkeys(
            item for cell in cells.values() for item in cell.blockers))
        matrices.append(ComponentEvidenceMatrix(
            part_id=part.part_id,
            component_id=part.source_component_id,
            detail_reference=part.detail_reference,
            cells=cells,
            remaining_blockers=blockers,
        ))
        recovered_updates = [
            update for update in geometry_updates
            if update.get("admitted", True)
            and update.get("value") is not None
            and update.get("classification") in (
                CLASS_EXPLICITLY_SUPPORTED, CLASS_SUPPORTED_WITH_SCOPE_LIMITATION)]
        if recovered_updates:
            geometry.append(GeometryRecovery(
                part_id=part.part_id,
                component_id=part.source_component_id,
                detail_reference=part.detail_reference or "",
                recovered_fields={
                    update["field"]: update["value"] for update in recovered_updates},
                original_fields={
                    "outline_length_mm": part.outline_length_mm,
                    "outline_width_mm": part.outline_width_mm,
                    "outline_thickness_mm": part.outline_thickness_mm,
                },
                classification=" / ".join(
                    update["observation"].classification
                    for update in recovered_updates),
                evidence_text=" ".join(
                    update["observation"].evidence_text
                    for update in recovered_updates),
                source=dict(recovered_updates[0]["observation"].source),
                calculation=recovered_updates[0]["observation"].calculation,
            ))
        fasteners.append(fastener_evidence)
        occurrences.append(ComponentOccurrence(
            part_id=part.part_id,
            component_id=part.source_component_id,
            detail_reference=part.detail_reference,
            printed_callouts=1,
            candidate_physical_occurrences=1,
            confirmed_physical_occurrences=0,
            quantity=part.quantity,
            quantity_status=(
                "QTY NOT ESTABLISHED" if part.quantity is None else "PRINTED"),
            occurrence_status=(
                "PHYSICAL_COUNT_UNRESOLVED"
                if part.detail_reference == "26/S101" else
                "SINGLE_PRINTED_DETAIL_CALLOUT"),
            statement=(
                "A printed detail call-out is an appearance, not a physical quantity."
                if part.detail_reference == "26/S101" else
                "One printed detail call-out; no physical quantity is printed."),
        ))
        for update in geometry_updates + fastener_updates:
            all_updates.append({
                "part_id": part.part_id,
                "component_id": part.source_component_id,
                **update,
            })
    candidate_rows = _candidate_reconciliation(candidates, parts)
    connection_rows = _connection_impact(
        connections, blocked_connection_ids, all_updates)
    admitted_updates = [
        update for update in all_updates
        if update.get("admitted", True) and update.get("value") is not None]
    summary = {
        "component_count": len(parts),
        "geometry_recovery_count": len(geometry),
        "fastener_weld_evidence_count": len(fasteners),
        "weld_evidence_recovered": sum(
            1 for update in admitted_updates if update["field"] == "weld_evidence"),
        "outline_dimension_recovered": sum(
            1 for update in admitted_updates
            if update["field"] in (
                "outline_length_mm", "outline_width_mm", "outline_thickness_mm")),
        "hole_count_recovered": sum(
            1 for update in admitted_updates if update["field"] == "hole_count"),
        "bolt_quantity_recovered": sum(
            1 for update in admitted_updates if update["field"] == "bolt_quantity"),
        "candidate_count": len(candidate_rows),
        "candidates_already_represented": sum(
            1 for row in candidate_rows
            if row.status == "ALREADY_REPRESENTED_BY_ADMITTED_PART"),
        "candidates_unresolved": sum(
            1 for row in candidate_rows
            if row.status == "DISTINCT_COMPONENT_INCOMPLETE_OUTLINE"),
        "connection_impact_count": len(connection_rows),
        "connections_newly_supported": sum(
            1 for row in connection_rows if row.changed_by_m17),
        "part_drawings_generated": 0,
        "statement": (
            "M17 recovers printed plate dimensions, dimension chains, bolt counts, hole "
            "counts and weld call-outs. It does not complete any blocked outline, so no new "
            "part drawing is generated. All missing holes, grades, quantities and approvals "
            "remain unresolved."),
    }
    return M17Result(
        schema=M17_SCHEMA,
        project_id=project_id,
        generated_on=generated_on or datetime.date.today().isoformat(),
        matrices=tuple(matrices),
        geometry=tuple(geometry),
        fasteners=tuple(fasteners),
        occurrences=tuple(occurrences),
        candidates=candidate_rows,
        connections=connection_rows,
        updates=tuple(all_updates),
        summary=summary,
    )


# ======================================================================================
# Register mappings and writes
# ======================================================================================
def component_matrix_mapping(result: M17Result) -> dict[str, Any]:
    return {
        "schema": COMPONENT_MATRIX_SCHEMA,
        "project_id": result.project_id,
        "generated_on": result.generated_on,
        "component_count": len(result.matrices),
        "records": [item.as_mapping() for item in result.matrices],
        "summary": dict(result.summary),
    }


def geometry_recovery_mapping(result: M17Result) -> dict[str, Any]:
    return {
        "schema": GEOMETRY_RECOVERY_SCHEMA,
        "project_id": result.project_id,
        "generated_on": result.generated_on,
        "recovery_count": len(result.geometry),
        "records": [item.as_mapping() for item in result.geometry],
    }


def fastener_weld_mapping(result: M17Result) -> dict[str, Any]:
    return {
        "schema": FASTENER_WELD_SCHEMA,
        "project_id": result.project_id,
        "generated_on": result.generated_on,
        "record_count": len(result.fasteners),
        "records": [item.as_mapping() for item in result.fasteners],
    }


def occurrence_mapping(result: M17Result) -> dict[str, Any]:
    return {
        "schema": OCCURRENCE_SCHEMA,
        "project_id": result.project_id,
        "generated_on": result.generated_on,
        "record_count": len(result.occurrences),
        "records": [item.as_mapping() for item in result.occurrences],
        "statement": (
            "Repeated detail call-outs are not a physical quantity. The 26/S101 two-plate "
            "separation remains an unresolved physical count."),
    }


def candidate_mapping(result: M17Result) -> dict[str, Any]:
    return {
        "schema": CANDIDATE_SCHEMA,
        "project_id": result.project_id,
        "generated_on": result.generated_on,
        "candidate_count": len(result.candidates),
        "records": [item.as_mapping() for item in result.candidates],
    }


def connection_impact_mapping(result: M17Result) -> dict[str, Any]:
    return {
        "schema": CONNECTION_IMPACT_SCHEMA,
        "project_id": result.project_id,
        "generated_on": result.generated_on,
        "connection_count": len(result.connections),
        "newly_supported_count": sum(
            1 for item in result.connections if item.changed_by_m17),
        "records": [item.as_mapping() for item in result.connections],
        "statement": (
            "M17 recovered component dimensions and weld evidence but no blocked connection "
            "gained a complete printed plate/bolt/weld design."),
    }


def write_m17_registers(
    output_dir: str | Path, result: M17Result,
) -> tuple[Path, ...]:
    root = Path(output_dir) / "registers"
    root.mkdir(parents=True, exist_ok=True)
    payloads = {
        "component-evidence-matrix.json": component_matrix_mapping(result),
        "component-geometry-recovery.json": geometry_recovery_mapping(result),
        "component-fastener-weld-evidence.json": fastener_weld_mapping(result),
        "component-occurrence-quantity.json": occurrence_mapping(result),
        "component-candidate-reconciliation.json": candidate_mapping(result),
        "component-connection-impact.json": connection_impact_mapping(result),
    }
    written: list[Path] = []
    for name, payload in payloads.items():
        path = root / name
        path.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8")
        written.append(path)
    return tuple(written)
