"""G1.6.2 — bound adapters from existing specialist engine outputs to G1.6.1.

Each adapter is bound to one already-computed engine output.  It translates that
output into immutable ``Finding`` records; it does not rerun an engine, fetch
new evidence, merge findings, mutate a ``ProjectModel`` or grant approval.

No approval or fabrication-permission object is ever converted into a Finding.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.a006_source_registry import (
    DEFAULT_SOURCE_REGISTRY,
    SourceRegistry,
)
from app.cad_engine.cross_drawing_constraint_engine import (
    ConstraintResult,
    CrossDrawingReconciliation,
)
from app.cad_engine.evidence_promotion import (
    AUTHORITY_CONFLICTED,
    AUTHORITY_DERIVED,
    AUTHORITY_MISSING,
    AUTHORITY_REFERRAL,
    AUTHORITY_SOURCE_SUPPORTED,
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
from app.cad_engine.investigation_contracts import (
    ENTITY_TYPES,
    FIELD_STATUSES,
    REQUEST_REASONS,
    EngineCapability,
    EvidenceAddress,
    Finding,
    InvestigationRefused,
    InvestigationRequest,
)
from app.cad_engine.member_geometry_evidence import (
    CLASS_DERIVED,
    CLASS_FACT,
)
from app.cad_engine.member_geometry_reconstruction import (
    DIMENSION_STATUS_AMBIGUOUS,
    DIMENSION_STATUS_COMPLETE,
    DIMENSION_STATUS_CONFLICTED,
    DIMENSION_STATUS_INCOMPLETE,
    DIMENSION_STATUS_UNSUPPORTED,
    DimensionChainRequest,
    DimensionChainResult,
    MemberReconstruction,
    ReconstructionField,
)
from app.cad_engine.sarsfield_cross_drawing_cases import SarsfieldCrossDrawingCase
from app.cad_engine.sarsfield_feature_interpretations import (
    B17_FEATURE_TYPE,
    ST2_FEATURE_TYPE,
)

__all__ = [
    "MEMBER_ENGINE_ID",
    "DIMENSION_ENGINE_ID",
    "FEATURE_ENGINE_ID",
    "CONSTRAINT_ENGINE_ID",
    "SARSFIELD_ENGINE_ID",
    "IDENTITY_FIELD",
    "MemberReconstructionPort",
    "DimensionChainPort",
    "FeatureReconstructionPort",
    "CrossDrawingConstraintPort",
    "SarsfieldCrossDrawingCasePort",
]

MEMBER_ENGINE_ID = "G1.1-MEMBER"
DIMENSION_ENGINE_ID = "G1.1-DIMENSION"
FEATURE_ENGINE_ID = "G1.4-FEATURE"
CONSTRAINT_ENGINE_ID = "G1.5-CONSTRAINT"
SARSFIELD_ENGINE_ID = "G1.5-SARSFIELD"
ENGINE_VERSION = "1.0"
IDENTITY_FIELD = "identity"
_APPLICABILITY_DIRECT = "DIRECT"
_APPLICABILITY_INFERRED = "INFERRED"
_APPLICABILITY_UNRESOLVED = "UNRESOLVED"


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _authority_for_status(status: str) -> str:
    return {
        FACT: AUTHORITY_SOURCE_SUPPORTED,
        DERIVED: AUTHORITY_DERIVED,
        INFERENCE: AUTHORITY_SOURCE_SUPPORTED,
        UNRESOLVED: AUTHORITY_REFERRAL,
        NOT_ESTABLISHED: AUTHORITY_MISSING,
        CONFLICTED: AUTHORITY_CONFLICTED,
        ENGINEERING_APPROVAL_REQUIRED: AUTHORITY_REFERRAL,
    }[status]


def _applicability_for_status(status: str) -> str:
    if status in (FACT, DERIVED):
        return _APPLICABILITY_DIRECT
    if status == INFERENCE:
        return _APPLICABILITY_INFERRED
    return _APPLICABILITY_UNRESOLVED


def _require_admitted_addresses(
    status: str, addresses: Sequence[EvidenceAddress],
) -> None:
    if status in (FACT, DERIVED):
        if not addresses:
            raise InvestigationRefused(
                "ADAPTER_FACT_WITHOUT_SOURCE" if status == FACT
                else "ADAPTER_DERIVED_WITHOUT_SOURCE",
                "the engine field has no evidence address.")
        for address in addresses:
            address.admit()


def _dedupe(addresses: Sequence[EvidenceAddress]) -> tuple[EvidenceAddress, ...]:
    found = {address.address_id: address for address in addresses}
    return tuple(found[key] for key in sorted(found))


def _addresses_from_geometry_sources(
    sources: Sequence[GeometrySource],
) -> tuple[EvidenceAddress, ...]:
    addresses = []
    for source in sources:
        if not isinstance(source, GeometrySource):
            raise InvestigationRefused(
                "ADAPTER_SOURCE_INVALID",
                "engine sources must be GeometrySource values.")
        addresses.append(EvidenceAddress.from_geometry_source(source))
    return _dedupe(addresses)


def _page_number(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _address_from_reconstruction_mapping(
    mapping: Mapping[str, Any], field: ReconstructionField,
) -> EvidenceAddress:
    if not isinstance(mapping, Mapping):
        raise InvestigationRefused(
            "ADAPTER_SOURCE_MAPPING_INVALID",
            "a G1.1 source must be a mapping.")
    source_id = _text(mapping.get("source_id"))
    file_name = _text(mapping.get("file_name"))
    role = _text(mapping.get("role"))
    if not source_id or not file_name or not role:
        raise InvestigationRefused(
            "ADAPTER_SOURCE_MAPPING_INCOMPLETE",
            "a G1.1 source mapping needs source_id, file_name and role.")
    sha = (
        _text(mapping.get("sha256"))
        or _text(mapping.get("content_sha256"))
        or _text(mapping.get("document_sha256")))
    drawing = (
        _text(mapping.get("sheet"))
        or _text(mapping.get("drawing_number")))
    detail = (
        _text(mapping.get("detail"))
        or _text(mapping.get("detail_reference"))
        or field.detail)
    annotation = (
        _text(mapping.get("annotation"))
        or _text(mapping.get("annotation_reference")))
    bbox = mapping.get("bbox")
    if bbox is None:
        bbox = field.bbox
    bbox_system = (
        _text(mapping.get("bbox_coordinate_system"))
        or field.bbox_coordinate_system)
    citation = _text(mapping.get("citation"))
    return EvidenceAddress(
        source_id=source_id,
        file_name=file_name,
        role=role,
        content_sha256=sha,
        drawing_number=drawing,
        revision=_text(mapping.get("revision")),
        page_number=_page_number(
            mapping.get("page") or mapping.get("page_number")),
        detail_reference=detail,
        annotation_reference=annotation,
        bbox=bbox,
        bbox_coordinate_system=bbox_system,
        location_reference=citation or field.detail or field.text)


def _addresses_from_reconstruction_field(
    field: ReconstructionField,
) -> tuple[EvidenceAddress, ...]:
    mappings: list[Mapping[str, Any]] = []
    if isinstance(field.source, Mapping):
        mappings.append(field.source)
    for source in field.sources or ():
        if isinstance(source, Mapping):
            mappings.append(source)
    return _dedupe([
        _address_from_reconstruction_mapping(mapping, field)
        for mapping in mappings])


def _unit_from_reconstruction_field(field: ReconstructionField) -> str | None:
    extra = field.extra if isinstance(field.extra, Mapping) else {}
    unit = extra.get("unit")
    return _text(unit)


def _joined(values: Sequence[Any]) -> str | None:
    text = "; ".join(
        str(item) for item in values if _text(str(item)))
    return text or None


def _statement(*parts: Any) -> str:
    text = " — ".join(
        str(item) for item in parts if _text(str(item)))
    return text or "engine finding"


def _finding(
    *,
    request: InvestigationRequest,
    capability: EngineCapability,
    status: str,
    value: Any,
    unit: str | None,
    evidence: Sequence[EvidenceAddress],
    claim_ids: Sequence[str],
    calculation: str | None = None,
    calculation_inputs: Sequence[Any] = (),
    conflicts: Sequence[str] = (),
    missing: str | None = None,
    statement: str,
    applicability: str | None = None,
) -> Finding:
    if status == NOT_ESTABLISHED and value is not None:
        raise InvestigationRefused(
            "ADAPTER_STATUS_VALUE_CONFLICT",
            "a NOT_ESTABLISHED engine field carries a value.")
    addresses = tuple(evidence)
    _require_admitted_addresses(status, addresses)
    return Finding(
        project_id=request.project_id,
        entity_id=request.entity_id,
        field=request.field,
        status=status,
        authority_class=_authority_for_status(status),
        engine_id=capability.engine_id,
        engine_version=capability.engine_version,
        project_revision=request.project_revision,
        value=value,
        unit=unit,
        request_id=request.request_id,
        evidence=addresses,
        claim_ids=tuple(claim_ids),
        calculation=calculation,
        calculation_inputs=tuple(calculation_inputs),
        conflicts=tuple(conflicts),
        missing=missing,
        statement=statement,
        applicability=applicability or _applicability_for_status(status))


def _finding_from_reconstruction_field(
    *,
    request: InvestigationRequest,
    capability: EngineCapability,
    member: MemberReconstruction,
    field: ReconstructionField,
) -> Finding:
    missing = (
        _joined(field.unknown)
        or (field.statement if field.status in (NOT_ESTABLISHED, UNRESOLVED)
            else None))
    return _finding(
        request=request,
        capability=capability,
        status=field.status,
        value=field.value,
        unit=_unit_from_reconstruction_field(field),
        evidence=_addresses_from_reconstruction_field(field),
        claim_ids=(f"{member.reconstruction_id}:{field.field}",),
        calculation=field.calculation,
        calculation_inputs=field.calculation_inputs,
        conflicts=field.conflicts,
        missing=missing,
        statement=_statement(
            field.statement,
            f"authority={field.authority}",
            f"text={field.text}" if field.text else None,
            f"detail={field.detail}" if field.detail else None,
            "unknown=" + "; ".join(field.unknown) if field.unknown else None,
            "conflicts=" + "; ".join(field.conflicts)
            if field.conflicts else None))


def _finding_from_feature_field(
    *,
    request: InvestigationRequest,
    capability: EngineCapability,
    feature: FeatureReconstruction,
    field: FeatureField,
    claim_id: str,
    extra_statement: str = "",
) -> Finding:
    missing = (
        _joined(field.unknown)
        or (field.geometry.reason
            if field.status in (NOT_ESTABLISHED, UNRESOLVED) else None))
    return _finding(
        request=request,
        capability=capability,
        status=field.status,
        value=field.value,
        unit=field.unit,
        evidence=_addresses_from_geometry_sources(field.all_sources),
        claim_ids=(claim_id,),
        calculation=field.geometry.calculation,
        calculation_inputs=field.calculation_inputs,
        conflicts=field.conflicts,
        missing=missing,
        statement=_statement(
            field.geometry.reason,
            f"text={field.text}" if field.text else None,
            f"detail={field.detail}" if field.detail else None,
            "unknown=" + "; ".join(field.unknown) if field.unknown else None,
            "conflicts=" + "; ".join(field.conflicts)
            if field.conflicts else None,
            extra_statement or None))


def _finding_from_constraint_result(
    *,
    request: InvestigationRequest,
    capability: EngineCapability,
    result: ConstraintResult,
    claim_id: str,
    extra_statement: str = "",
) -> Finding:
    metadata = (
        f"arithmetic_status={result.arithmetic_status} "
        f"applicability_status={result.applicability_status} "
        f"final_status={result.final_status}")
    if result.propagated_from:
        metadata += " propagated_from=" + ",".join(result.propagated_from)
    return _finding(
        request=request,
        capability=capability,
        status=result.final_status,
        value=result.value,
        unit=result.unit,
        evidence=_addresses_from_geometry_sources(result.sources),
        claim_ids=(claim_id,),
        calculation=result.calculation,
        calculation_inputs=result.inputs,
        conflicts=result.conflicts,
        missing=_joined(result.missing),
        statement=_statement(
            result.statement, metadata, extra_statement or None))


def _status_from_dimension_result(result: DimensionChainResult) -> str:
    if result.status == DIMENSION_STATUS_COMPLETE:
        if result.classification == CLASS_FACT:
            return FACT
        if result.classification == CLASS_DERIVED:
            return DERIVED
        raise InvestigationRefused(
            "ADAPTER_DIMENSION_CLASSIFICATION_INVALID",
            f"complete chain has unsupported classification "
            f"{result.classification!r}.")
    if result.status == DIMENSION_STATUS_CONFLICTED:
        return CONFLICTED
    if result.status in (
            DIMENSION_STATUS_INCOMPLETE, DIMENSION_STATUS_AMBIGUOUS,
            DIMENSION_STATUS_UNSUPPORTED):
        return UNRESOLVED
    raise InvestigationRefused(
        "ADAPTER_DIMENSION_STATUS_INVALID",
        f"unknown dimension-chain status {result.status!r}.")


def _addresses_from_dimension_chain(
    chain: DimensionChainRequest,
    registry: SourceRegistry,
) -> tuple[EvidenceAddress, ...]:
    addresses: dict[str, EvidenceAddress] = {}
    for segment in chain.segments:
        if not _text(segment.source_id):
            raise InvestigationRefused(
                "ADAPTER_DIMENSION_SOURCE_MISSING",
                "every dimension segment needs a source id.")
        registered = registry.by_id(segment.source_id)
        if registered is None:
            raise InvestigationRefused(
                "ADAPTER_SOURCE_NOT_ADMITTED",
                f"segment source {segment.source_id!r} is not registered.")
        address = EvidenceAddress(
            source_id=registered.source_id,
            file_name=registered.file_name,
            role=registered.role,
            content_sha256=registered.content_sha256,
            location_reference=segment.citation)
        addresses[address.address_id] = address
    return tuple(addresses[key] for key in sorted(addresses))


def _finding_from_dimension_result(
    *,
    request: InvestigationRequest,
    capability: EngineCapability,
    chain: DimensionChainRequest,
    result: DimensionChainResult,
    registry: SourceRegistry,
) -> Finding:
    status = _status_from_dimension_result(result)
    complete = result.status == DIMENSION_STATUS_COMPLETE
    missing_parts = tuple(
        result.missing + result.unsupported + result.ambiguous)
    return _finding(
        request=request,
        capability=capability,
        status=status,
        value=result.total_mm if complete else None,
        unit="mm" if complete else None,
        evidence=_addresses_from_dimension_chain(chain, registry),
        claim_ids=(result.chain_id,),
        calculation=result.statement,
        calculation_inputs=tuple(
            (step.segment_id, step.value_mm, step.cumulative_mm)
            for step in result.steps),
        conflicts=result.conflicts,
        missing=_joined(missing_parts),
        statement=_statement(
            result.statement,
            f"chain_status={result.status}",
            f"classification={result.classification}"))


def _entity_type_for_feature(feature: FeatureReconstruction) -> str:
    if feature.feature_type == B17_FEATURE_TYPE:
        return "MEMBER"
    if feature.feature_type == ST2_FEATURE_TYPE:
        return "FEATURE"
    return "FEATURE"


# ======================================================================================
# Bound ports
# ======================================================================================
class MemberReconstructionPort:
    """Translates a G1.1 MemberReconstruction into field findings."""

    def __init__(
        self,
        member: MemberReconstruction,
        *,
        canonical_entity_id: str,
        engine_version: str = ENGINE_VERSION,
        engine_id: str | None = None,
    ) -> None:
        if not isinstance(member, MemberReconstruction):
            raise InvestigationRefused(
                "ADAPTER_MEMBER_INVALID",
                "member must be a MemberReconstruction.")
        if not _text(canonical_entity_id):
            raise InvestigationRefused(
                "ADAPTER_ENTITY_ID_MISSING",
                "canonical_entity_id is required.")
        self.member = member
        self.canonical_entity_id = canonical_entity_id
        fields = tuple(sorted({field.field for field in member.fields}))
        qualified_engine_id = (
            engine_id or f"{MEMBER_ENGINE_ID}:{canonical_entity_id}")
        self.capability = EngineCapability(
            engine_id=qualified_engine_id,
            engine_version=engine_version,
            entity_types=("MEMBER",),
            fields=fields,
            request_kinds=REQUEST_REASONS,
            finding_kinds=FIELD_STATUSES,
            authority_class=AUTHORITY_SOURCE_SUPPORTED,
            description="G1.1 MemberReconstruction field adapter.")

    def investigate(
        self, request: InvestigationRequest, model: Any,
    ) -> tuple[Finding, ...]:
        if request.entity_id != self.canonical_entity_id:
            raise InvestigationRefused(
                "ADAPTER_ENTITY_MISMATCH",
                "the request entity is not the bound member entity.")
        if request.project_revision != model.revision:
            raise InvestigationRefused(
                "ADAPTER_REVISION_MISMATCH",
                "the request revision is not the model revision.")
        field = next(
            (item for item in self.member.fields
             if item.field == request.field),
            None)
        if field is None:
            raise InvestigationRefused(
                "ADAPTER_FIELD_NOT_AVAILABLE",
                f"the bound member has no field {request.field!r}.")
        return (_finding_from_reconstruction_field(
            request=request,
            capability=self.capability,
            member=self.member,
            field=field),)


class DimensionChainPort:
    """Translates an already-evaluated member-assigned dimension chain."""

    def __init__(
        self,
        chain: DimensionChainRequest,
        result: DimensionChainResult,
        *,
        canonical_entity_id: str,
        target_field: str = "length",
        entity_type: str = "MEMBER",
        engine_version: str = ENGINE_VERSION,
        source_registry: SourceRegistry | None = None,
        engine_id: str | None = None,
    ) -> None:
        if not isinstance(chain, DimensionChainRequest):
            raise InvestigationRefused(
                "ADAPTER_CHAIN_INVALID",
                "chain must be a DimensionChainRequest.")
        if not isinstance(result, DimensionChainResult):
            raise InvestigationRefused(
                "ADAPTER_CHAIN_RESULT_INVALID",
                "result must be a DimensionChainResult.")
        if result.chain_id != chain.chain_id:
            raise InvestigationRefused(
                "ADAPTER_CHAIN_RESULT_MISMATCH",
                "the result does not belong to the supplied chain.")
        if not _text(chain.member_id):
            raise InvestigationRefused(
                "PLAN_LEVEL_CHAIN_REQUIRES_CONSTRAINT_PORT",
                "a plan-level chain is not a member length; use the "
                "cross-drawing constraint/case port.")
        if not _text(canonical_entity_id) or not _text(target_field):
            raise InvestigationRefused(
                "ADAPTER_IDENTITY_MISSING",
                "canonical_entity_id and target_field are required.")
        if entity_type not in ENTITY_TYPES:
            raise InvestigationRefused(
                "ADAPTER_ENTITY_TYPE_INVALID",
                f"unknown entity type {entity_type!r}.")
        self.chain = chain
        self.result = result
        self.canonical_entity_id = canonical_entity_id
        self.target_field = target_field
        self.source_registry = (
            source_registry if source_registry is not None
            else DEFAULT_SOURCE_REGISTRY)
        qualified_engine_id = engine_id or (
            f"{DIMENSION_ENGINE_ID}:{canonical_entity_id}:{target_field}")
        self.capability = EngineCapability(
            engine_id=qualified_engine_id,
            engine_version=engine_version,
            entity_types=(entity_type,),
            fields=(target_field,),
            request_kinds=REQUEST_REASONS,
            finding_kinds=FIELD_STATUSES,
            authority_class=AUTHORITY_DERIVED,
            description="G1.1 dimension-chain result adapter.")

    def investigate(
        self, request: InvestigationRequest, model: Any,
    ) -> tuple[Finding, ...]:
        if request.entity_id != self.canonical_entity_id:
            raise InvestigationRefused(
                "ADAPTER_ENTITY_MISMATCH",
                "the request entity is not the bound chain entity.")
        if request.project_revision != model.revision:
            raise InvestigationRefused(
                "ADAPTER_REVISION_MISMATCH",
                "the request revision is not the model revision.")
        if request.field != self.target_field:
            raise InvestigationRefused(
                "ADAPTER_FIELD_NOT_AVAILABLE",
                f"the bound chain answers {self.target_field!r} only.")
        return (_finding_from_dimension_result(
            request=request,
            capability=self.capability,
            chain=self.chain,
            result=self.result,
            registry=self.source_registry),)


class FeatureReconstructionPort:
    """Translates a G1.4 FeatureReconstruction's fields into findings."""

    def __init__(
        self,
        feature: FeatureReconstruction,
        *,
        canonical_entity_id: str,
        engine_version: str = ENGINE_VERSION,
        engine_id: str | None = None,
    ) -> None:
        if not isinstance(feature, FeatureReconstruction):
            raise InvestigationRefused(
                "ADAPTER_FEATURE_INVALID",
                "feature must be a FeatureReconstruction.")
        if not _text(canonical_entity_id):
            raise InvestigationRefused(
                "ADAPTER_ENTITY_ID_MISSING",
                "canonical_entity_id is required.")
        self.feature = feature
        self.canonical_entity_id = canonical_entity_id
        fields = tuple(sorted({field.field for field in feature.fields}))
        qualified_engine_id = (
            engine_id or f"{FEATURE_ENGINE_ID}:{canonical_entity_id}")
        self.capability = EngineCapability(
            engine_id=qualified_engine_id,
            engine_version=engine_version,
            entity_types=(_entity_type_for_feature(feature),),
            fields=fields,
            request_kinds=REQUEST_REASONS,
            finding_kinds=FIELD_STATUSES,
            authority_class=AUTHORITY_SOURCE_SUPPORTED,
            description="G1.4 FeatureReconstruction field adapter; approval and "
                        "fabrication permission are deliberately excluded.")

    def investigate(
        self, request: InvestigationRequest, model: Any,
    ) -> tuple[Finding, ...]:
        if request.entity_id != self.canonical_entity_id:
            raise InvestigationRefused(
                "ADAPTER_ENTITY_MISMATCH",
                "the request entity is not the bound feature entity.")
        if request.project_revision != model.revision:
            raise InvestigationRefused(
                "ADAPTER_REVISION_MISMATCH",
                "the request revision is not the model revision.")
        field = next(
            (item for item in self.feature.fields
             if item.field == request.field),
            None)
        if field is None:
            raise InvestigationRefused(
                "ADAPTER_FIELD_NOT_AVAILABLE",
                f"the bound feature has no field {request.field!r}.")
        return (_finding_from_feature_field(
            request=request,
            capability=self.capability,
            feature=self.feature,
            field=field,
            claim_id=f"{self.feature.feature_id}:{field.field}"),)


class CrossDrawingConstraintPort:
    """Translates a G1.5 CrossDrawingReconciliation's constraint results."""

    def __init__(
        self,
        reconciliation: CrossDrawingReconciliation,
        *,
        canonical_entity_id: str,
        entity_type: str,
        engine_version: str = ENGINE_VERSION,
        engine_id: str | None = None,
    ) -> None:
        if not isinstance(reconciliation, CrossDrawingReconciliation):
            raise InvestigationRefused(
                "ADAPTER_RECONCILIATION_INVALID",
                "reconciliation must be a CrossDrawingReconciliation.")
        if not _text(canonical_entity_id):
            raise InvestigationRefused(
                "ADAPTER_ENTITY_ID_MISSING",
                "canonical_entity_id is required.")
        if entity_type not in ENTITY_TYPES:
            raise InvestigationRefused(
                "ADAPTER_ENTITY_TYPE_INVALID",
                f"unknown entity type {entity_type!r}.")
        self.reconciliation = reconciliation
        self.canonical_entity_id = canonical_entity_id
        fields = tuple(sorted({
            result.target_field
            for result in reconciliation.constraint_results}))
        qualified_engine_id = (
            engine_id
            or f"{CONSTRAINT_ENGINE_ID}:{canonical_entity_id}:{entity_type}")
        self.capability = EngineCapability(
            engine_id=qualified_engine_id,
            engine_version=engine_version,
            entity_types=(entity_type,),
            fields=fields,
            request_kinds=REQUEST_REASONS,
            finding_kinds=FIELD_STATUSES,
            authority_class=AUTHORITY_DERIVED,
            description="G1.5 ConstraintResult adapter; arithmetic and "
                        "applicability statuses are retained in the statement.")

    def investigate(
        self, request: InvestigationRequest, model: Any,
    ) -> tuple[Finding, ...]:
        if request.entity_id != self.canonical_entity_id:
            raise InvestigationRefused(
                "ADAPTER_ENTITY_MISMATCH",
                "the request entity is not the bound reconciliation entity.")
        if request.project_revision != model.revision:
            raise InvestigationRefused(
                "ADAPTER_REVISION_MISMATCH",
                "the request revision is not the model revision.")
        result = next(
            (item for item in self.reconciliation.constraint_results
             if item.target_field == request.field),
            None)
        if result is None:
            raise InvestigationRefused(
                "ADAPTER_FIELD_NOT_AVAILABLE",
                f"the bound reconciliation has no field {request.field!r}.")
        return (_finding_from_constraint_result(
            request=request,
            capability=self.capability,
            result=result,
            claim_id=result.constraint_id),)


class SarsfieldCrossDrawingCasePort:
    """Translates a G1.5 Slice 2 B17/ST2 case into findings."""

    def __init__(
        self,
        case: SarsfieldCrossDrawingCase,
        *,
        engine_version: str = ENGINE_VERSION,
        engine_id: str | None = None,
    ) -> None:
        if not isinstance(case, SarsfieldCrossDrawingCase):
            raise InvestigationRefused(
                "ADAPTER_CASE_INVALID",
                "case must be a SarsfieldCrossDrawingCase.")
        self.case = case
        self.canonical_entity_id = case.case_id
        result_fields = {
            result.target_field
            for result in case.reconciliation.constraint_results}
        feature_fields = {field.field for field in case.feature.fields}
        fields = tuple(sorted(result_fields | feature_fields | {IDENTITY_FIELD}))
        qualified_engine_id = engine_id or (
            f"{SARSFIELD_ENGINE_ID}:{case.case_id}")
        self.capability = EngineCapability(
            engine_id=qualified_engine_id,
            engine_version=engine_version,
            entity_types=(_entity_type_for_feature(case.feature),),
            fields=fields,
            request_kinds=REQUEST_REASONS,
            finding_kinds=FIELD_STATUSES,
            authority_class=AUTHORITY_SOURCE_SUPPORTED,
            description="G1.5 Sarsfield B17/ST2 case adapter; instance and "
                        "quantity statuses are retained in the identity finding.")

    def _context(self) -> str:
        return (
            f"case={self.case.case_id} "
            f"design_identity={self.case.design_identity_status} "
            f"instance={self.case.physical_instance_status} "
            f"applicability={self.case.applicability_status} "
            f"quantity={self.case.quantity_status}")

    def _identity_finding(
        self, request: InvestigationRequest,
    ) -> Finding:
        match = self.case.design_identity_match
        status = self.case.design_identity_status
        value = match.match_status
        if status == NOT_ESTABLISHED:
            value = None
        conflicts = (
            tuple(match.unresolved_conditions)
            if status == CONFLICTED else ())
        if status == CONFLICTED and not conflicts:
            conflicts = ("identity evidence is conflicted",)
        return _finding(
            request=request,
            capability=self.capability,
            status=status,
            value=value,
            unit=None,
            evidence=_addresses_from_geometry_sources(match.sources),
            claim_ids=(match.match_id,),
            conflicts=conflicts,
            missing=_joined(match.unresolved_conditions),
            statement=_statement(
                f"identity match={match.match_status} "
                f"evidence={match.evidence_status} "
                f"confidence={match.confidence}",
                f"instance_status={self.case.physical_instance_status}",
                f"quantity_status={self.case.quantity_status}",
                f"applicability_status={self.case.applicability_status}",
                match.statement))

    def investigate(
        self, request: InvestigationRequest, model: Any,
    ) -> tuple[Finding, ...]:
        if request.entity_id != self.canonical_entity_id:
            raise InvestigationRefused(
                "ADAPTER_ENTITY_MISMATCH",
                "the request entity is not the bound case entity.")
        if request.project_revision != model.revision:
            raise InvestigationRefused(
                "ADAPTER_REVISION_MISMATCH",
                "the request revision is not the model revision.")
        if request.field == IDENTITY_FIELD:
            return (self._identity_finding(request),)
        result = next(
            (item for item in self.case.reconciliation.constraint_results
             if item.target_field == request.field),
            None)
        if result is not None:
            return (_finding_from_constraint_result(
                request=request,
                capability=self.capability,
                result=result,
                claim_id=result.constraint_id,
                extra_statement=self._context()),)
        field = next(
            (item for item in self.case.feature.fields
             if item.field == request.field),
            None)
        if field is not None:
            return (_finding_from_feature_field(
                request=request,
                capability=self.capability,
                feature=self.case.feature,
                field=field,
                claim_id=f"{self.case.case_id}:{field.field}",
                extra_statement=self._context()),)
        raise InvestigationRefused(
            "ADAPTER_FIELD_NOT_AVAILABLE",
            f"the bound case has no field {request.field!r}.")
