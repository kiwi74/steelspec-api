"""N1.1A — adapt existing M23/M34/M37/M38/M39 records into EvidenceClaims.

This module is the minimum input adapter needed to run the promotion guard in
shadow mode.  It does not change M39's ``_recorded_values`` or
``_established_values``; it only reconstructs the claim context those functions
currently flatten.

It is pure: it accepts already-loaded JSON mappings and returns claims.  It
performs no I/O.
"""
from __future__ import annotations

import dataclasses
import json
import re
from collections import defaultdict
from typing import Any, Iterable, Mapping, Sequence

from app.cad_engine.evidence_promotion import (
    AUTHORITY_DERIVED,
    AUTHORITY_SOURCE_SUPPORTED,
    EvidenceClaim,
    SourceAddress,
    canonical_field,
)

__all__ = [
    "SourceIndex",
    "build_source_index",
    "build_callout_index",
    "parse_citation",
    "build_m37_claims",
    "build_m37_association_claims",
    "build_m37_coverage_claims",
    "build_m34_plate_claims",
    "build_m34_connection_claims",
    "build_m35_connection_claims",
    "build_m35_component_claims",
    "build_m23_claims",
    "build_m38_claims",
    "build_m39_claims",
    "build_all_claims",
]


SourceIndex = Mapping[str, Mapping[str, Any]]


def build_source_index(source_register: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """source_id -> {file_name, role, sha256, page_count} from M38 verification."""
    index: dict[str, dict[str, Any]] = {}
    for row in source_register.get("sources") or ():
        source_id = str(row.get("source_id") or "")
        if not source_id:
            continue
        index[source_id] = {
            "file_name": row.get("file_name"),
            "role": row.get("role"),
            "sha256": row.get("actual_sha256") or row.get("expected_sha256"),
            "page_count": row.get("actual_page_count")
            or row.get("expected_page_count"),
        }
    return index


def _structural_source(source_index: SourceIndex) -> Mapping[str, Any]:
    for source_id, row in source_index.items():
        if str(row.get("role")) == "DESIGN_STRUCTURAL":
            return {"source_id": source_id, **dict(row)}
    for source_id, row in source_index.items():
        if "structural" in str(source_id).lower():
            return {"source_id": source_id, **dict(row)}
    return {}


def _preferred_source(
    source_index: SourceIndex, source_id: str | None = None,
) -> Mapping[str, Any]:
    if source_id and source_id in source_index:
        return {"source_id": source_id, **dict(source_index[source_id])}
    return _structural_source(source_index)


_CITATION = re.compile(
    r"(?:(?P<file>[^\s]+\.pdf)\s+)?"
    r"(?:(?P<drawing>[A-Z][A-Za-z0-9.-]*)\s+)?"
    r"page\s*(?P<page>\d+)"
    r"(?:\s+rev\s*(?P<revision>[A-Za-z0-9.]+))?"
    r"(?:\s+detail\s*(?P<detail>[^\s|,]+))?",
    re.IGNORECASE,
)


def _source_for_drawing(
    drawing: str | None, page: int | None, source_index: SourceIndex,
) -> Mapping[str, Any]:
    """Resolve a drawing prefix to the admitted structural/architectural source."""
    if not drawing:
        return _preferred_source(source_index)
    prefix = str(drawing).upper()[:1]
    wanted_role = "DESIGN_STRUCTURAL" if prefix == "S" else (
        "DESIGN_ARCHITECTURAL" if prefix in ("C", "A") else None)
    candidates = [
        {"source_id": sid, **dict(row)}
        for sid, row in source_index.items()
        if not wanted_role or str(row.get("role")) == wanted_role]
    if page is not None:
        fitting = [row for row in candidates
                   if int(row.get("page_count") or 0) >= int(page)]
        if fitting:
            candidates = fitting
    if not candidates:
        return {}
    # Prefer the larger architectural set (A3) for C-/A- details; the A1 set is
    # a separate admitted architectural document and must not be substituted.
    candidates.sort(
        key=lambda row: (
            0 if "a3" in str(row.get("source_id")).lower() else 1,
            -int(row.get("page_count") or 0)))
    return candidates[0]


def parse_citation(
    citation: str | None, source_index: SourceIndex,
) -> SourceAddress | None:
    """Parse a citation such as ``...pdf S401 page 12 rev E detail 24/S101``."""
    if not citation:
        return None
    text = str(citation).strip()
    match = _CITATION.search(text)
    if not match:
        # A bare callout id still identifies a source region, but not a page.
        preferred = _preferred_source(source_index)
        if not preferred:
            return None
        return SourceAddress(
            source_id=str(preferred.get("source_id") or ""),
            file_name=str(preferred.get("file_name") or ""),
            role=str(preferred.get("role") or ""),
            sha256=preferred.get("sha256"),
            annotation_reference=text,
        )
    page = int(match.group("page")) if match.group("page") else None
    source_id = _source_id_for_file(match.group("file"), source_index)
    preferred = _preferred_source(source_index, source_id) if source_id else {}
    if not preferred:
        preferred = _source_for_drawing(
            match.group("drawing"), page, source_index)
    if not preferred:
        return None
    detail = match.group("detail")
    return SourceAddress(
        source_id=str(preferred.get("source_id") or ""),
        file_name=str(preferred.get("file_name") or ""),
        role=str(preferred.get("role") or ""),
        sha256=preferred.get("sha256"),
        page_number=page,
        drawing_number=match.group("drawing"),
        revision=match.group("revision"),
        detail_reference=detail,
    )


def _source_id_for_file(
    file_name: str | None, source_index: SourceIndex,
) -> str | None:
    if not file_name:
        return None
    for source_id, row in source_index.items():
        if str(row.get("file_name")) == file_name:
            return source_id
    return None


def build_callout_index(
    feature_register: Mapping[str, Any],
) -> dict[str, dict[str, Any]]:
    """callout_id -> {text, bbox, detail_reference, page_number}."""
    index: dict[str, dict[str, Any]] = {}
    for detail in feature_register.get("details") or ():
        reference = detail.get("detail_reference")
        page = detail.get("page_number")
        for callout in detail.get("callouts") or ():
            callout_id = str(callout.get("callout_id") or "")
            if callout_id:
                index[callout_id] = {
                    "text": callout.get("text"),
                    "bbox": callout.get("bbox"),
                    "detail_reference": reference,
                    "page_number": page,
                }
    return index


def _fill_source(
    source: SourceAddress | None, source_index: SourceIndex,
) -> SourceAddress | None:
    if source is None:
        return None
    row = source_index.get(source.source_id) or {}
    return dataclasses.replace(
        source,
        file_name=source.file_name or str(row.get("file_name") or ""),
        role=source.role or str(row.get("role") or ""),
        sha256=source.sha256 or row.get("sha256"))


def _source_from_entry(
    entry: Mapping[str, Any] | None, source_index: SourceIndex,
) -> SourceAddress | None:
    if not entry:
        return None
    source = entry.get("source")
    if isinstance(source, Mapping) and source.get("source_id"):
        return _fill_source(SourceAddress(
            source_id=str(source.get("source_id") or ""),
            file_name=str(source.get("file_name") or ""),
            role=str(source.get("role") or ""),
            sha256=source.get("document_sha256") or source.get("sha256"),
            page_number=source.get("page_number"),
            drawing_number=source.get("drawing_number"),
            revision=source.get("revision"),
            detail_reference=source.get("detail_reference"),
            annotation_reference=source.get("annotation_reference"),
            bbox=tuple(source["bbox"]) if source.get("bbox") else None,
            bbox_coordinate_system=(
                "PDF_POINTS" if source.get("bbox") else None),
        ), source_index)
    if isinstance(source, str) and source.strip():
        return parse_citation(source, source_index)
    return parse_citation(str(entry.get("citation") or ""), source_index)


def _claim(
    entity_type: str, entity_id: str, field: str, value: Any,
    status: str, *, source: SourceAddress | None, supporting_text: str | None,
    method: str, origin: str, detail_scope: str | None = None,
    notes: str | None = None, conflicts: Iterable[str] = (),
    authority: str = AUTHORITY_SOURCE_SUPPORTED,
    calculation: str | None = None,
    calculation_method: str | None = None,
    calculation_inputs: Iterable[Any] = (),
    input_claim_ids: Iterable[str] = (),
    part_id: str | None = None,
    entity_association: str | None = None,
    source_verification_status: str | None = None,
    unit: str | None = None,
) -> EvidenceClaim:
    return EvidenceClaim(
        entity_type=entity_type, entity_id=entity_id,
        field=field, value=value, source_status=status,
        authority=authority, source=source, unit=unit,
        supporting_text=supporting_text, method=method,
        conflicts=tuple(conflicts), detail_scope=detail_scope,
        notes=notes, origin=origin, calculation=calculation,
        calculation_method=calculation_method,
        calculation_inputs=tuple(calculation_inputs),
        input_claim_ids=tuple(input_claim_ids), part_id=part_id,
        entity_association=entity_association,
        source_verification_status=source_verification_status)


def build_m37_claims(
    feature_register: Mapping[str, Any], source_index: SourceIndex,
) -> list[EvidenceClaim]:
    callouts = build_callout_index(feature_register)
    preferred = _preferred_source(source_index)
    if not preferred:
        return []
    claims: list[EvidenceClaim] = []
    for row in feature_register.get("bound_features") or ():
        callout_id = str(row.get("callout_id") or "")
        callout = callouts.get(callout_id) or {}
        detail = row.get("detail_reference") or callout.get("detail_reference")
        page = row.get("page_number") or callout.get("page_number")
        bbox = row.get("bbox") or callout.get("bbox")
        source = SourceAddress(
            source_id=str(preferred.get("source_id") or ""),
            file_name=str(preferred.get("file_name") or ""),
            role=str(preferred.get("role") or ""),
            sha256=preferred.get("sha256"),
            page_number=int(page) if page is not None else None,
            detail_reference=detail,
            bbox=tuple(bbox) if bbox else None,
            bbox_coordinate_system="PDF_POINTS" if bbox else None,
            annotation_reference=callout_id or None,
        )
        claims.append(_claim(
            str(row.get("entity_type") or ""), str(row.get("entity_id") or ""),
            str(row.get("field") or ""), row.get("value"),
            str(row.get("status") or "FACT"), source=source,
            supporting_text=callout.get("text"), method="OCR_CALLOUT",
            origin="M37", detail_scope=detail, notes=row.get("note")))
    return claims


def build_m34_plate_claims(
    rows: Sequence[Mapping[str, Any]], source_index: SourceIndex,
) -> list[EvidenceClaim]:
    claims: list[EvidenceClaim] = []
    for row in rows:
        part_id = str(row.get("part_id") or "")
        if not part_id:
            continue
        detail = row.get("detail_reference")
        evidence = row.get("field_evidence") or {}
        for field, entry in evidence.items():
            if not isinstance(entry, Mapping):
                continue
            source = _source_from_entry(entry, source_index)
            if source is None and detail:
                preferred = _preferred_source(source_index)
                if preferred:
                    source = SourceAddress(
                        source_id=str(preferred.get("source_id") or ""),
                        file_name=str(preferred.get("file_name") or ""),
                        role=str(preferred.get("role") or ""),
                        sha256=preferred.get("sha256"),
                        detail_reference=detail)
            claims.append(_claim(
                "PART", part_id, field, entry.get("value"),
                str(entry.get("status") or entry.get("evidence_classification")
                    or "NOT_ESTABLISHED"),
                source=source,
                supporting_text=entry.get("supporting_text")
                or entry.get("verbatim") or entry.get("text"),
                method="CAPTURE", origin="M34_PLATE",
                detail_scope=detail, notes=entry.get("note")))
    return claims


def build_m34_connection_claims(
    rows: Sequence[Mapping[str, Any]], source_index: SourceIndex,
) -> list[EvidenceClaim]:
    claims: list[EvidenceClaim] = []
    for row in rows:
        connection_id = str(row.get("connection_id") or "")
        if not connection_id:
            continue
        detail = row.get("detail_reference")
        for entry in row.get("bolt_evidence") or ():
            if not isinstance(entry, Mapping):
                continue
            source = _source_from_entry(entry, source_index)
            if source is None and detail:
                preferred = _preferred_source(source_index)
                if preferred:
                    source = SourceAddress(
                        source_id=str(preferred.get("source_id") or ""),
                        file_name=str(preferred.get("file_name") or ""),
                        role=str(preferred.get("role") or ""),
                        sha256=preferred.get("sha256"),
                        detail_reference=detail)
            status = str(entry.get("status") or entry.get("classification")
                         or "NOT_ESTABLISHED")
            for field, key in (
                    ("bolt_quantity", "quantity"),
                    ("bolt_size", "nominal_size"),
                    ("bolt_grade", "grade"),
                    ("bolt_type", "type")):
                value = entry.get(key)
                if value is None:
                    continue
                claims.append(_claim(
                    "CONNECTION", connection_id, field, value, status,
                    source=source, supporting_text=entry.get("supporting_text"),
                    method="CAPTURE", origin="M34_CONNECTION",
                    detail_scope=detail, notes=entry.get("note")))
        for entry in row.get("weld_evidence") or ():
            if not isinstance(entry, Mapping):
                continue
            source = _source_from_entry(entry, source_index)
            if source is None and detail:
                preferred = _preferred_source(source_index)
                if preferred:
                    source = SourceAddress(
                        source_id=str(preferred.get("source_id") or ""),
                        file_name=str(preferred.get("file_name") or ""),
                        role=str(preferred.get("role") or ""),
                        sha256=preferred.get("sha256"),
                        detail_reference=detail)
            status = str(entry.get("status") or entry.get("classification")
                         or "NOT_ESTABLISHED")
            for field, key in (
                    ("weld_type", "type"),
                    ("weld_size", "size_mm"),
                    ("weld_extent", "extent")):
                value = entry.get(key)
                if value is None:
                    continue
                claims.append(_claim(
                    "CONNECTION", connection_id, field, value, status,
                    source=source, supporting_text=entry.get("supporting_text"),
                    method="CAPTURE", origin="M34_CONNECTION",
                    detail_scope=detail, notes=entry.get("note")))
    return claims


def _geometry_claim(
    entity_type: str, entity_id: str, field_entry: Mapping[str, Any],
    *, origin: str, detail_scope: str | None,
    source_index: SourceIndex,
    supporting_text: str | None = None,
) -> EvidenceClaim | None:
    if not isinstance(field_entry, Mapping) or not field_entry.get("field"):
        return None
    field = str(field_entry.get("field") or "")
    value = field_entry.get("value")
    if value is None:
        return None
    source = _source_from_entry(field_entry, source_index)
    return _claim(
        entity_type, entity_id, field, value,
        str(field_entry.get("status") or "NOT_ESTABLISHED"),
        source=source, supporting_text=supporting_text,
        method="GEOMETRY", origin=origin, detail_scope=detail_scope,
        notes=field_entry.get("reason"),
        calculation=field_entry.get("calculation"),
        unit=field_entry.get("unit"))


def build_m35_connection_claims(
    register: Mapping[str, Any], source_index: SourceIndex,
) -> list[EvidenceClaim]:
    claims: list[EvidenceClaim] = []
    for connection in register.get("connections") or ():
        cid = str(connection.get("connection_id") or "")
        if not cid:
            continue
        detail = (connection.get("detail_reference") or {}).get("value")
        for entry in connection.get("fields") or ():
            claim = _geometry_claim(
                "CONNECTION", cid, entry, origin="M35_CONNECTION",
                detail_scope=detail, source_index=source_index)
            if claim is not None:
                claim = dataclasses.replace(
                    claim,
                    source=_source_from_entry(entry, source_index) or claim.source)
                claims.append(claim)
        for group in connection.get("fastener_groups") or ():
            for field, key in (
                    ("bolt_grade", "grade_field"),
                    ("bolt_size", "nominal_size_field"),
                    ("bolt_quantity", "quantity_field"),
                    ("hole_diameter", "hole_diameter_field")):
                entry = group.get(key)
                if isinstance(entry, Mapping):
                    claim = _geometry_claim(
                        "CONNECTION", cid, entry, origin="M35_CONNECTION",
                        detail_scope=detail, source_index=source_index)
                    if claim is not None:
                        claims.append(dataclasses.replace(
                            claim,
                            source=_source_from_entry(entry, source_index)
                            or claim.source))
        for weld in connection.get("welds") or ():
            for key in ("weld_type", "weld_size", "weld_extent"):
                entry = weld.get(key)
                if isinstance(entry, Mapping):
                    claim = _geometry_claim(
                        "CONNECTION", cid, entry, origin="M35_CONNECTION",
                        detail_scope=detail, source_index=source_index)
                    if claim is not None:
                        claims.append(dataclasses.replace(
                            claim,
                            source=_source_from_entry(entry, source_index)
                            or claim.source))
        for interface in connection.get("interfaces") or ():
            for field, key in (("interface_face", "face"),
                               ("interface_orientation", "orientation")):
                entry = interface.get(key)
                if isinstance(entry, Mapping):
                    claim = _geometry_claim(
                        "CONNECTION", cid, entry, origin="M35_CONNECTION",
                        detail_scope=detail, source_index=source_index)
                    if claim is not None:
                        claims.append(claim)
        association = connection.get("member_association")
        if isinstance(association, Mapping) and association.get("value") is not None:
            claims.append(_claim(
                "CONNECTION", cid, "member_association",
                association.get("value"),
                str(association.get("status") or "NOT_ESTABLISHED"),
                source=_source_from_entry(association, source_index),
                supporting_text=None, method="GEOMETRY",
                origin="M35_CONNECTION", detail_scope=detail,
                notes=association.get("reason")))
    return claims


def _detail_from_component_id(value: Any) -> str | None:
    """``SS-24-S101-P12-01`` -> ``24/S101`` (the source detail reference)."""
    text = str(value or "")
    match = re.match(r"SS-(\d+)-S(\d+)-", text)
    if match:
        return f"{match.group(1)}/S{match.group(2)}"
    return None


_DERIVATION_FIELDS = frozenset({
    "outline_length_mm", "outline_width_mm", "hole_count", "hole_pattern",
    "hole_centres_mm",
})
_NUMBER = re.compile(r"\d+(?:\.\d+)?")


def _numbers(text: str) -> list[float]:
    return [float(item) for item in _NUMBER.findall(text)]


def _dedupe(values: Sequence[float]) -> list[float]:
    return list(dict.fromkeys(values))


def _axis_chain(calculation: str | None, axis: str) -> list[float]:
    """Printed dimension-chain inputs from the register's calculation text.

    ``axis`` is ``horizontal``/``vertical`` (outline chains) or ``x``/``y``
    (hole-chain coordinates).  Only numbers printed to the left of the result
    are returned; the result itself is never reused as an input.
    """
    if not calculation:
        return []
    text = str(calculation)
    # Observation refs such as ``D41-HORIZONTAL`` carry a digit that is not a
    # printed dimension.
    text = re.sub(
        r"\b[A-Za-z]\d+[-_ ](?:horizontal|vertical)\b", " ", text,
        flags=re.IGNORECASE)
    for clause in re.split(r";", text):
        low = clause.strip().lower()
        if axis in ("horizontal", "vertical"):
            if axis in low:
                return _numbers(clause.split("=", 1)[0])
        else:
            match = re.search(r"(?:^|\W)" + axis + r"\s*=", clause,
                              re.IGNORECASE)
            if match:
                segment = clause[match.end():]
                return _dedupe(_numbers(segment.rsplit("=", 1)[0]))
    low = text.lower()
    if axis in ("horizontal", "vertical") and (
            "horizontal" not in low and "vertical" not in low):
        # A single unlabelled printed chain (e.g. "35 + 75 + 35 = 145 mm").
        return _numbers(text.rsplit("=", 1)[0])
    return []


def _chain_inputs(chain: Sequence[float], value: Any) -> list[float]:
    """Inputs of one printed chain that produce ``value`` (cumulative sums)."""
    try:
        target = float(value)
    except (TypeError, ValueError):
        return []
    running = 0.0
    for index, number in enumerate(chain):
        running += number
        if abs(running - target) <= 1e-6:
            return list(chain[: index + 1])
    return []


def _flatten_numbers(value: Any) -> list[float]:
    if isinstance(value, (list, tuple)):
        out: list[float] = []
        for item in value:
            out.extend(_flatten_numbers(item))
        return out
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return [float(value)]
    return []


class _LabelRegistry:
    """One printed-label claim per origin/entity/source/detail/number."""

    def __init__(self) -> None:
        self.claims: list[EvidenceClaim] = []
        self._by_key: dict[tuple, EvidenceClaim] = {}

    def get(self, claim: EvidenceClaim, number: float) -> str:
        source_id = claim.source.source_id if claim.source else None
        key = (
            claim.origin, claim.entity_id, source_id, claim.detail_scope,
            float(number))
        if key not in self._by_key:
            label = _claim(
                claim.entity_type, claim.entity_id, "dimension_label",
                float(number), "FACT", source=claim.source,
                supporting_text=f"{float(number):g}",
                method="PRINTED_DIMENSION_LABEL",
                origin=f"{claim.origin}_LABEL",
                detail_scope=claim.detail_scope,
                part_id=(
                    claim.entity_id if claim.entity_type == "PART" else None),
                entity_association="PRINTED_CHAIN_LABEL",
                source_verification_status=claim.source_verification_status,
                notes="printed dimension-chain label / tick")
            self._by_key[key] = label
            self.claims.append(label)
        return self._by_key[key].resolved_claim_id

    def ids(self, claim: EvidenceClaim, numbers: Sequence[float]) -> tuple[str, ...]:
        return tuple(self.get(claim, number) for number in numbers)


def _derived(
    claim: EvidenceClaim, inputs: Sequence[float], ids: Sequence[str],
    method: str = "PRINTED_DIMENSION_CHAIN",
) -> EvidenceClaim:
    return dataclasses.replace(
        claim, authority=AUTHORITY_DERIVED,
        calculation=str(claim.calculation),
        calculation_method=method,
        calculation_inputs=tuple(inputs), input_claim_ids=tuple(ids))


def _enrich_derivations(
    claims: Sequence[EvidenceClaim],
) -> list[EvidenceClaim]:
    """Carry the register's printed-chain formula/inputs into the claim model.

    R9 is unchanged: a derived claim without a calculation and input claim ids
    is still blocked.  This function only supplies inputs that the source
    register already states; it never derives a value by scaling or proximity.
    """
    registry = _LabelRegistry()
    output: list[EvidenceClaim] = []
    deferred: list[EvidenceClaim] = []
    for claim in claims:
        field = claim.canonical_field
        if field in ("outline_length_mm", "outline_width_mm"):
            axis = "horizontal" if field == "outline_length_mm" else "vertical"
            chain = _axis_chain(claim.calculation, axis)
            if not chain:
                output.append(claim)
                continue
            output.append(_derived(
                claim, chain, registry.ids(claim, chain)))
            continue
        if field == "hole_pattern":
            x_chain = _axis_chain(claim.calculation, "x")
            y_chain = _axis_chain(claim.calculation, "y")
            chain = x_chain + y_chain
            if not chain:
                output.append(claim)
                continue
            output.append(_derived(
                claim, chain, registry.ids(claim, chain)))
            continue
        if field == "hole_centres_mm":
            x_chain = _axis_chain(claim.calculation, "x")
            y_chain = _axis_chain(claim.calculation, "y")
            value = claim.value if isinstance(claim.value, (list, tuple)) else []
            if len(value) != 2 or not x_chain or not y_chain:
                output.append(claim)
                continue
            x_inputs = _chain_inputs(x_chain, value[0])
            y_inputs = _chain_inputs(y_chain, value[1])
            chain = x_inputs + y_inputs
            if not chain:
                output.append(claim)
                continue
            output.append(_derived(
                claim, chain, registry.ids(claim, chain)))
            continue
        if field == "hole_count":
            deferred.append(claim)
            continue
        output.append(claim)

    for claim in deferred:
        centres = list({
            item.resolved_claim_id: item for item in output
            if item.canonical_field == "hole_centres_mm"
            and item.entity_id == claim.entity_id
            and item.origin == claim.origin
            and item.detail_scope == claim.detail_scope}.values())
        if not centres or not isinstance(claim.value, (int, float)):
            output.append(claim)
            continue
        if len(centres) != int(claim.value):
            output.append(claim)
            continue
        inputs = [value for item in centres
                  for value in _flatten_numbers(item.value)]
        ids = [item.resolved_claim_id for item in centres]
        output.append(_derived(
            claim, inputs, ids, method="PRINTED_HOLE_SYMBOLS"))

    output.extend(registry.claims)
    return output


def build_m35_component_claims(
    register: Mapping[str, Any], source_index: SourceIndex,
) -> list[EvidenceClaim]:
    claims: list[EvidenceClaim] = []
    for component in register.get("components") or ():
        pid = str(component.get("component_id") or "")
        if not pid:
            continue
        detail = _detail_from_component_id(component.get("source_component_id"))
        # source_component_id encodes the detail (SS-24-S101-P12-01); use the
        # explicit context if the register ever carries one.
        context = component.get("context") or {}
        if isinstance(context, Mapping) and context.get("detail_reference"):
            detail = context.get("detail_reference")
        for entry in component.get("fields") or ():
            claim = _geometry_claim(
                "PART", pid, entry, origin="M35_COMPONENT",
                detail_scope=detail, source_index=source_index)
            if claim is not None:
                claim = dataclasses.replace(
                    claim,
                    source=_source_from_entry(entry, source_index)
                    or claim.source)
                claims.append(claim)
        for entry in component.get("fastener_fields") or ():
            claim = _geometry_claim(
                "PART", pid, entry, origin="M35_COMPONENT",
                detail_scope=detail, source_index=source_index)
            if claim is not None:
                claim = dataclasses.replace(
                    claim,
                    source=_source_from_entry(entry, source_index)
                    or claim.source)
                claims.append(claim)
        for key in ("hole_diameters", "hole_pattern", "orientation"):
            entry = component.get(key)
            claim = _geometry_claim(
                "PART", pid, entry, origin="M35_COMPONENT",
                detail_scope=detail, source_index=source_index)
            if claim is not None:
                claims.append(claim)
        for hole in component.get("holes") or ():
            if not isinstance(hole, Mapping):
                continue
            centre = hole.get("centre")
            if not isinstance(centre, Mapping) or centre.get("value") is None:
                continue
            claims.append(_claim(
                "PART", pid, str(centre.get("field") or "hole_centres_mm"),
                centre.get("value"),
                str(centre.get("status") or "NOT_ESTABLISHED"),
                source=_source_from_entry(centre, source_index),
                supporting_text=None, method="GEOMETRY",
                origin="M35_COMPONENT", detail_scope=detail,
                notes=(
                    f"hole {hole.get('hole_id') or ''} "
                    f"({hole.get('kind') or 'HOLE'}) centre"),
                unit=centre.get("unit")))
        outline = component.get("outline") or {}
        if isinstance(outline, Mapping):
            for key in ("length", "width", "thickness"):
                entry = outline.get(key)
                if isinstance(entry, Mapping):
                    claim = _geometry_claim(
                        "PART", pid, entry, origin="M35_COMPONENT",
                        detail_scope=detail, source_index=source_index)
                    if claim is not None:
                        claims.append(claim)
        for cut in component.get("cuts") or ():
            entry = cut.get("geometry") if isinstance(cut, Mapping) else None
            if isinstance(entry, Mapping):
                claim = _geometry_claim(
                    "PART", pid, entry, origin="M35_COMPONENT",
                    detail_scope=detail, source_index=source_index)
                if claim is not None:
                    claims.append(claim)
    return claims


def build_m36_connection_claims(
    register: Mapping[str, Any], source_index: SourceIndex,
) -> list[EvidenceClaim]:
    claims: list[EvidenceClaim] = []
    for connection in register.get("connections") or ():
        cid = str(connection.get("connection_id") or "")
        if not cid:
            continue
        detail = connection.get("detail_reference")
        verification = str(connection.get("verification_status") or "")
        for entry in list(connection.get("established_features") or ()) + list(
                connection.get("fastener_fields") or ()):
            claim = _geometry_claim(
                "CONNECTION", cid, entry, origin="M36_CONNECTION",
                detail_scope=detail, source_index=source_index)
            if claim is None:
                continue
            claims.append(dataclasses.replace(
                claim, source_verification_status=verification,
                entity_association=f"M36_{verification}"))
        for group in connection.get("fastener_groups") or ():
            for key in ("grade_field", "nominal_size_field", "quantity_field",
                        "hole_diameter_field"):
                entry = group.get(key)
                claim = _geometry_claim(
                    "CONNECTION", cid, entry, origin="M36_CONNECTION",
                    detail_scope=detail, source_index=source_index)
                if claim is not None:
                    claims.append(dataclasses.replace(
                        claim, source_verification_status=verification,
                        entity_association=f"M36_{verification}"))
    return claims


def build_m36_component_claims(
    register: Mapping[str, Any], source_index: SourceIndex,
) -> list[EvidenceClaim]:
    claims: list[EvidenceClaim] = []
    for component in register.get("components") or ():
        pid = str(component.get("component_id") or "")
        if not pid:
            continue
        detail = component.get("detail_reference") or _detail_from_component_id(
            component.get("source_component_id"))
        verification = str(component.get("verification_status") or "")
        for entry in list(component.get("established_features") or ()) + list(
                component.get("fastener_fields") or ()):
            claim = _geometry_claim(
                "PART", pid, entry, origin="M36_COMPONENT",
                detail_scope=detail, source_index=source_index)
            if claim is None:
                continue
            claims.append(dataclasses.replace(
                claim, source_verification_status=verification,
                entity_association=f"M36_{verification}"))
    return claims


def build_m37_association_claims(
    unresolved_register: Mapping[str, Any], source_index: SourceIndex,
) -> list[EvidenceClaim]:
    preferred = _preferred_source(source_index)
    if not preferred:
        return []
    claims: list[EvidenceClaim] = []
    for row in unresolved_register.get("records") or ():
        callout = row.get("callout") if isinstance(row.get("callout"), Mapping) else {}
        callout_id = str(row.get("callout_id") or "")
        if not callout_id:
            continue
        detail = row.get("detail_reference") or callout.get("detail_reference")
        page = callout.get("page_number")
        bbox = callout.get("bbox")
        source = SourceAddress(
            source_id=str(preferred.get("source_id") or ""),
            file_name=str(preferred.get("file_name") or ""),
            role=str(preferred.get("role") or ""),
            sha256=preferred.get("sha256"),
            page_number=int(page) if page is not None else None,
            detail_reference=detail,
            bbox=tuple(bbox) if bbox else None,
            bbox_coordinate_system="PDF_POINTS" if bbox else None,
            annotation_reference=callout_id)
        claims.append(EvidenceClaim(
            entity_type="CALLOUT", entity_id=callout_id,
            field="association", value=None,
            source_status=str(row.get("status") or "UNBOUND"),
            authority=AUTHORITY_SOURCE_SUPPORTED, source=source,
            supporting_text=callout.get("text"),
            method="OCR_CALLOUT", origin="M37_ASSOCIATION",
            detail_scope=detail, notes=str(row.get("reason") or ""),
            entity_association="M37_UNRESOLVED_CALLOUT"))
    return claims


def build_m37_coverage_claims(
    feature_register: Mapping[str, Any], source_index: SourceIndex,
) -> list[EvidenceClaim]:
    """Represent every M37 UNBOUND/AMBIGUOUS coverage case explicitly.

    The multi-detail register records per-detail, per-entity coverage entries.
    These are association cases, not design values: UNBOUND is blocked and
    AMBIGUOUS is candidate-only.  They must not be silently dropped.
    """
    preferred = _preferred_source(source_index)
    if not preferred:
        return []
    claims: list[EvidenceClaim] = []
    for detail in feature_register.get("details") or ():
        detail_ref = detail.get("detail_reference")
        page = detail.get("page_number")
        for index, coverage in enumerate(detail.get("coverage") or ()):
            status = str(coverage.get("binding_status") or "")
            if status not in ("UNBOUND", "AMBIGUOUS"):
                continue
            entity_id = str(coverage.get("entity_id") or "")
            callout_id = (
                f"M37-COVERAGE-{detail_ref}-{entity_id}-{index}")
            source = SourceAddress(
                source_id=str(preferred.get("source_id") or ""),
                file_name=str(preferred.get("file_name") or ""),
                role=str(preferred.get("role") or ""),
                sha256=preferred.get("sha256"),
                page_number=int(page) if page is not None else None,
                detail_reference=detail_ref,
                annotation_reference=callout_id)
            claims.append(EvidenceClaim(
                entity_type="CALLOUT", entity_id=callout_id,
                field="association", value=None, source_status=status,
                authority=AUTHORITY_SOURCE_SUPPORTED, source=source,
                supporting_text=None, method="M37_COVERAGE",
                origin="M37_COVERAGE", detail_scope=detail_ref,
                notes=(
                    f"coverage_status={coverage.get('coverage_status')}; "
                    f"candidate_entity={entity_id}; "
                    f"unresolved_callout_count="
                    f"{coverage.get('unresolved_callout_count')}"),
                entity_association=f"M37_COVERAGE_{status}"))
    return claims


def build_m23_claims(
    recovered_fields: Sequence[Mapping[str, Any]], source_index: SourceIndex,
    *,
    connection_parts: Mapping[str, Sequence[str]] | None = None,
    connection_details: Mapping[str, str] | None = None,
    component_outlines: Mapping[str, tuple[float, float]] | None = None,
    m37_weld_parts: Mapping[tuple[str, str], str] | None = None,
) -> list[EvidenceClaim]:
    claims: list[EvidenceClaim] = []
    for row in recovered_fields:
        entity_id = str(row.get("entity_id") or "")
        entity_type = str(row.get("entity_type") or "")
        field = str(row.get("field") or "")
        value = row.get("value")
        source = parse_citation(str(row.get("source") or ""), source_index)
        status = str(row.get("status") or "NOT_ESTABLISHED")
        if field == "weld_evidence" and isinstance(value, Mapping):
            # M17/M22 store the printed connection-level weld requirement in a
            # composite.  Carry the verbatim requirement and its nested source,
            # but never promote it as a part-level weld subject: which part is
            # welded to which is not established by the connection callout.
            requirement = (
                value.get("requirement") or value.get("verbatim")
                or value.get("text"))
            nested_source = value.get("source")
            nested = (
                _source_from_entry({"source": nested_source}, source_index)
                if isinstance(nested_source, Mapping) else None)
            detail = (
                (nested_source or {}).get("detail_reference")
                if isinstance(nested_source, Mapping) else None)
            claims.append(_claim(
                entity_type, entity_id, "weld_evidence", requirement,
                "PRINTED_REQUIREMENT", source=nested or source,
                supporting_text=requirement, method="M23_COMPOSITE",
                origin="M23", detail_scope=detail or (
                    source.detail_reference if source else None),
                part_id=entity_id if entity_type == "PART" else None,
                entity_association=(
                    "CONNECTION_LEVEL_WELD_SUBJECT_UNRESOLVED"
                    if entity_type == "PART" else None),
                notes=(
                    "connection-level printed weld requirement retained; the "
                    "actual weld subject is not established")))
            continue
        if field == "bolt_group" and isinstance(value, list):
            for group in value:
                if not isinstance(group, Mapping):
                    continue
                group_status = (
                    "PRINTED_COMPLETE"
                    if str(group.get("classification")) == "FACT" else status)
                for subfield, key in (
                        ("bolt_quantity", "quantity"),
                        ("bolt_size", "nominal_size"),
                        ("bolt_grade", "grade"),
                        ("hole_diameter", "hole_diameter_mm"),
                        ("hole_count", "hole_count"),
                        ("hole_centres_mm", "hole_centres_mm"),
                        ("slot_cutout", "slot_geometry")):
                    subvalue = group.get(key)
                    if subvalue is None:
                        continue
                    claims.append(_claim(
                        entity_type, entity_id, subfield, subvalue,
                        group_status, source=source, supporting_text=None,
                        method="M23_COMPOSITE", origin="M23",
                        notes=group.get("note")))
            continue
        if field == "weld_requirement" and isinstance(value, list):
            for item in value:
                if isinstance(item, str):
                    claims.append(_claim(
                        entity_type, entity_id, "weld_evidence", item,
                        "COMPONENT_EVIDENCE_AVAILABLE", source=source,
                        supporting_text=item, method="M23_COMPOSITE",
                        origin="M23"))
                    detail = (
                        (connection_details or {}).get(entity_id)
                        or (source.detail_reference if source else None))
                    parts = list((connection_parts or {}).get(entity_id, ())) if (
                        entity_type == "CONNECTION") else []
                    targets: list[str] = []
                    if len(parts) == 1:
                        targets = parts
                    elif m37_weld_parts and detail:
                        targets = [
                            part for part in parts
                            if (detail, part) in m37_weld_parts]
                    for part in targets:
                        claims.append(_claim(
                            "PART", part, "weld_evidence", item,
                            "PRINTED_REQUIREMENT",
                            source=source, supporting_text=item,
                            method="M23_COMPOSITE", origin="M23_PART",
                            detail_scope=detail, part_id=part,
                            entity_association="CONNECTION_PART_ASSOCIATION",
                            notes=(
                                "connection-level weld text associated to a part; "
                                "the actual weld subject is not established")))
                    size = re.search(
                        r"(\d+(?:\.\d+)?)\s*(?:mm)?\s*(?:FWAR|FILLET|WELD)",
                        item, re.IGNORECASE)
                    if size:
                        claims.append(_claim(
                            entity_type, entity_id, "weld_size",
                            float(size.group(1)),
                            "COMPONENT_EVIDENCE_AVAILABLE", source=source,
                            supporting_text=item, method="M23_COMPOSITE",
                            origin="M23"))
                    if re.search(r"PLUG", item, re.IGNORECASE):
                        claims.append(_claim(
                            entity_type, entity_id, "weld_type", "plug",
                            "COMPONENT_EVIDENCE_AVAILABLE", source=source,
                            supporting_text=item, method="M23_COMPOSITE",
                            origin="M23"))
                elif isinstance(item, Mapping):
                    for subfield, key in (
                            ("weld_type", "type"),
                            ("weld_size", "size_mm"),
                            ("weld_extent", "extent")):
                        subvalue = item.get(key)
                        if subvalue is None:
                            continue
                        claims.append(_claim(
                            entity_type, entity_id, subfield, subvalue,
                            str(item.get("status") or status), source=source,
                            supporting_text=None, method="M23_COMPOSITE",
                            origin="M23", notes=item.get("statement")))
            continue
        if field == "applicable_members" and isinstance(value, list):
            association = (
                "ARCHITECTURAL_APPLICABILITY"
                if source is not None and str(source.role) == "DESIGN_ARCHITECTURAL"
                else "M23_PRINTED_APPLICABILITY")
            for subfield in ("member_association", "connected_members"):
                claims.append(_claim(
                    entity_type, entity_id, subfield, value, status,
                    source=source, supporting_text=None,
                    method="M23_COMPOSITE", origin="M23",
                    entity_association=association))
            continue
        if field in ("plate_geometry", "plate_1_geometry", "plate_2_geometry") and isinstance(
                value, Mapping):
            target = str(value.get("part_id") or "")
            target_type = "PART" if target else entity_type
            association = "PART_DIRECT" if target else "CONNECTION_LEVEL"
            if not target and entity_type == "CONNECTION" and (
                    component_outlines and connection_parts):
                length = value.get("length_mm") or value.get("depth_mm")
                width = value.get("width_mm")
                matches = [
                    part for part in connection_parts.get(entity_id, ())
                    if component_outlines.get(part) is not None
                    and length is not None and width is not None
                    and abs(float(component_outlines[part][0]) - float(length)) <= 1
                    and abs(float(component_outlines[part][1]) - float(width)) <= 1]
                if len(matches) == 1:
                    target = matches[0]
                    target_type = "PART"
                    association = "CONNECTION_PART_ASSOCIATION"
                else:
                    target = entity_id
                    association = "UNRESOLVED_PLATE_TARGET"
            elif not target:
                target = entity_id
            for subfield, key in (
                    ("outline_length_mm", "length_mm"),
                    ("outline_length_mm", "depth_mm"),
                    ("outline_width_mm", "width_mm"),
                    ("outline_thickness_mm", "thickness_mm")):
                subvalue = value.get(key)
                if subvalue is None:
                    continue
                claims.append(_claim(
                    target_type, target, subfield, subvalue, status,
                    source=source, supporting_text=None, method="M23_COMPOSITE",
                    origin="M23", part_id=(
                        target if target_type == "PART" else None),
                    entity_association=association))
            continue
        claims.append(_claim(
            entity_type, entity_id, field, value, status, source=source,
            supporting_text=row.get("verbatim") or row.get("text"),
            method="M23_RECOVERED", origin="M23",
            notes=row.get("note")))
    return claims


_EVIDENCE_PAGE = re.compile(
    r"(?:(?P<file>[^\s]+\.pdf)\s+)?(?:page|p)\s*(?P<page>\d+)",
    re.IGNORECASE,
)


def _m38_source(
    row: Mapping[str, Any], source_index: SourceIndex,
    callout_index: Mapping[str, Mapping[str, Any]] | None,
) -> tuple[SourceAddress | None, str | None]:
    """Resolve the M38 evidence address and its referenced callout text.

    M38 stores page-level evidence addresses plus explicit ``evidence_refs``.
    A reference is not proximity: the register itself names the callout that
    the reassessment matched.  No text is invented when the reference has no
    printed text.
    """
    pages = [
        str(item) for item in row.get("evidence_pages") or () if item]
    source: SourceAddress | None = None
    for page_entry in pages:
        match = _EVIDENCE_PAGE.search(page_entry)
        if not match:
            continue
        page = int(match.group("page"))
        file_name = match.group("file")
        source_id = _source_id_for_file(file_name, source_index) if file_name else None
        if source_id:
            preferred = _preferred_source(source_index, source_id)
        else:
            detail = str(row.get("detail_reference") or "")
            prefix = detail[:1].upper()
            preferred = (
                _source_for_drawing(detail, page, source_index)
                if prefix in ("C", "A") else _preferred_source(source_index))
        if not preferred:
            continue
        source = SourceAddress(
            source_id=str(preferred.get("source_id") or ""),
            file_name=str(preferred.get("file_name") or ""),
            role=str(preferred.get("role") or ""),
            sha256=preferred.get("sha256"),
            page_number=page,
            detail_reference=row.get("detail_reference"))
        break
    if source is None:
        explicit = parse_citation(str(row.get("source") or ""), source_index)
        if explicit is not None:
            source = dataclasses.replace(
                explicit,
                detail_reference=(
                    explicit.detail_reference or row.get("detail_reference")))
    refs = [str(item) for item in row.get("evidence_refs") or () if item]
    text: str | None = None
    bbox: tuple[float, float, float, float] | None = None
    for ref in refs:
        callout = (callout_index or {}).get(ref) or {}
        if text is None and callout.get("text"):
            text = str(callout["text"])
        if bbox is None and callout.get("bbox"):
            bbox = tuple(callout["bbox"])
    if source is not None and bbox and not source.bbox:
        source = dataclasses.replace(
            source, bbox=bbox, bbox_coordinate_system="PDF_POINTS")
    return source, text


def build_m38_claims(
    records: Sequence[Mapping[str, Any]], source_index: SourceIndex,
    feature_register: Mapping[str, Any] | None = None,
) -> list[EvidenceClaim]:
    callout_index = (
        build_callout_index(feature_register) if feature_register else {})
    claims: list[EvidenceClaim] = []
    for row in records:
        if row.get("value") is None:
            continue
        detail = row.get("detail_reference")
        source, text = _m38_source(row, source_index, callout_index)
        if source is None and detail:
            preferred = _preferred_source(source_index)
            if preferred:
                source = SourceAddress(
                    source_id=str(preferred.get("source_id") or ""),
                    file_name=str(preferred.get("file_name") or ""),
                    role=str(preferred.get("role") or ""),
                    sha256=preferred.get("sha256"),
                    detail_reference=detail)
        claims.append(_claim(
            str(row.get("entity_type") or ""), str(row.get("entity_id") or ""),
            str(row.get("field") or ""), row.get("value"),
            str(row.get("outcome") or "NOT_ESTABLISHED"), source=source,
            supporting_text=text, method="M38_REASSESSMENT", origin="M38",
            detail_scope=detail, notes=row.get("note"),
            entity_association="M38_EVIDENCE_REFERENCE" if text else None,
            unit=row.get("unit")))
    return claims


def build_m39_claims(
    decisions: Sequence[Mapping[str, Any]], source_index: SourceIndex,
) -> list[EvidenceClaim]:
    claims: list[EvidenceClaim] = []
    for decision in decisions:
        for value in decision.get("established_values") or ():
            entity_id = str(value.get("entity_id") or "")
            entity_type = (
                "CONNECTION" if entity_id.startswith("SS-CX") else "PART")
            claims.append(EvidenceClaim(
                entity_type=entity_type, entity_id=entity_id,
                field=str(value.get("field") or ""), value=value.get("value"),
                source_status=str(value.get("status")
                                  or "FACT_OR_DERIVED_FROM_ADMITTED_EVIDENCE"),
                authority=AUTHORITY_SOURCE_SUPPORTED, source=None,
                supporting_text=None, method="M39_ESTABLISHED",
                origin="M39", notes=str(decision.get("decision_id") or "")))
    return claims


def _value_key(value: Any) -> str:
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, (int, float)):
        return f"{float(value):g}"
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(sorted(_value_key(item) for item in value)) + "]"
    if isinstance(value, Mapping):
        return json.dumps(value, sort_keys=True, default=str).lower()
    return str(value).strip().lower()


def _backfill_text(
    claims: list[EvidenceClaim],
    feature_register: Mapping[str, Any] | None,
    m38_design_register: Mapping[str, Any] | None,
) -> list[EvidenceClaim]:
    """Attach existing same-entity callout/page text where the adapter lost it."""
    by_key: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    if feature_register:
        callouts = build_callout_index(feature_register)
        for bound in feature_register.get("bound_features") or ():
            callout = callouts.get(str(bound.get("callout_id") or "")) or {}
            text = callout.get("text")
            if not text:
                continue
            cf = canonical_field(bound.get("field"), bound.get("entity_type"))
            record = {
                "text": text, "bbox": callout.get("bbox") or bound.get("bbox"),
                "detail": bound.get("detail_reference"),
                "page": callout.get("page_number") or bound.get("page_number"),
                "callout_id": bound.get("callout_id")}
            by_key[(str(bound.get("entity_id")),
                    cf, _value_key(bound.get("value")))].append(record)
    pages: dict[int, list[Mapping[str, Any]]] = defaultdict(list)
    if m38_design_register:
        for record in m38_design_register.get("records") or ():
            pages[int(record.get("page_number") or 0)].append(record)

    output: list[EvidenceClaim] = []
    for claim in claims:
        if claim.supporting_text or claim.origin in ("M37", "M37_ASSOCIATION", "M39"):
            output.append(claim)
            continue
        cf = claim.canonical_field
        key = (claim.entity_id, cf, _value_key(claim.value))
        # Same entity, same canonical field, same value only.  A same-detail
        # callout bound to a different entity is not this entity's text, and a
        # page contains several details; neither may be substituted silently.
        candidates = by_key.get(key, [])
        record = candidates[0] if candidates else None
        # Deliberately do not backfill from M38 page-level text: a page contains
        # multiple details, and page text is not entity/detail association.
        if record is None:
            output.append(claim)
            continue
        bbox = tuple(record["bbox"]) if record.get("bbox") else None
        source = claim.source
        if source is not None and bbox and not source.bbox:
            source = dataclasses.replace(
                source, bbox=bbox, bbox_coordinate_system="PDF_POINTS")
        association = claim.entity_association or "SAME_ENTITY_TEXT_BACKFILL"
        if claim.entity_association and (
                "SAME_ENTITY_TEXT_BACKFILL" not in association):
            association = f"{association}+SAME_ENTITY_TEXT_BACKFILL"
        text_note = (
            f"supporting_text_source=M37:{record.get('callout_id')} "
            f"detail={record.get('detail')} page={record.get('page')}")
        notes = (
            f"{claim.notes}; {text_note}" if claim.notes else text_note)
        output.append(dataclasses.replace(
            claim, supporting_text=str(record["text"]), source=source,
            entity_association=association, notes=notes))
    return output


def build_all_claims(
    *,
    plate_schedule: Sequence[Mapping[str, Any]] = (),
    connection_schedule: Sequence[Mapping[str, Any]] = (),
    feature_register: Mapping[str, Any] | None = None,
    m38_records: Sequence[Mapping[str, Any]] = (),
    m23_recovered: Sequence[Mapping[str, Any]] = (),
    m39_decisions: Sequence[Mapping[str, Any]] = (),
    source_register: Mapping[str, Any] | None = None,
    m35_connection_register: Mapping[str, Any] | None = None,
    m35_component_register: Mapping[str, Any] | None = None,
    m36_connection_register: Mapping[str, Any] | None = None,
    m36_component_register: Mapping[str, Any] | None = None,
    m37_unresolved_register: Mapping[str, Any] | None = None,
    m38_design_register: Mapping[str, Any] | None = None,
) -> list[EvidenceClaim]:
    source_index = build_source_index(source_register or {})
    claims: list[EvidenceClaim] = []
    claims.extend(build_m34_plate_claims(plate_schedule, source_index))
    claims.extend(build_m34_connection_claims(connection_schedule, source_index))
    if m35_connection_register:
        claims.extend(build_m35_connection_claims(
            m35_connection_register, source_index))
    if m35_component_register:
        claims.extend(build_m35_component_claims(
            m35_component_register, source_index))
    if m36_connection_register:
        claims.extend(build_m36_connection_claims(
            m36_connection_register, source_index))
    if m36_component_register:
        claims.extend(build_m36_component_claims(
            m36_component_register, source_index))
    if feature_register:
        claims.extend(build_m37_claims(feature_register, source_index))
    if m37_unresolved_register:
        claims.extend(build_m37_association_claims(
            m37_unresolved_register, source_index))
    if feature_register:
        claims.extend(build_m37_coverage_claims(
            feature_register, source_index))
    claims.extend(build_m38_claims(
        m38_records, source_index, feature_register))

    connection_parts: dict[str, list[str]] = {}
    connection_details: dict[str, str] = {}
    component_outlines: dict[str, tuple[float, float]] = {}
    if m35_connection_register:
        for connection in m35_connection_register.get("connections") or ():
            cid = str(connection.get("connection_id") or "")
            connection_parts[cid] = [
                str(part) for part in connection.get("part_ids") or ()]
            detail = (connection.get("detail_reference") or {}).get("value")
            if detail:
                connection_details[cid] = str(detail)
    if m35_component_register:
        for component in m35_component_register.get("components") or ():
            pid = str(component.get("component_id") or "")
            outline = component.get("outline") or {}
            length = (outline.get("length") or {}).get("value")
            width = (outline.get("width") or {}).get("value")
            if pid and length is not None and width is not None:
                component_outlines[pid] = (float(length), float(width))
    m37_weld_parts: set[tuple[str, str]] = set()
    if feature_register:
        for bound in feature_register.get("bound_features") or ():
            if str(bound.get("field")) in (
                    "weld_type", "weld_size", "weld_extent"):
                detail = bound.get("detail_reference")
                entity_id = bound.get("entity_id")
                if detail and entity_id:
                    m37_weld_parts.add((str(detail), str(entity_id)))
    claims.extend(build_m23_claims(
        m23_recovered, source_index,
        connection_parts=connection_parts,
        connection_details=connection_details,
        component_outlines=component_outlines,
        m37_weld_parts={item: item[1] for item in m37_weld_parts}))
    claims.extend(build_m39_claims(m39_decisions, source_index))
    claims = _dedupe_claims(claims)
    claims = _enrich_derivations(claims)
    claims = _dedupe_claims(claims)
    return _backfill_text(claims, feature_register, m38_design_register)


def _dedupe_claims(claims: Sequence[EvidenceClaim]) -> list[EvidenceClaim]:
    """Drop byte-identical provenance duplicates within the same origin."""
    seen: set[tuple] = set()
    output: list[EvidenceClaim] = []
    for claim in claims:
        # M36 registers one value field per claim; duplicates there are the
        # register's own field multiplicity and must be preserved so the
        # evidence-class counts stay exact.
        if claim.origin in ("M36_COMPONENT", "M36_CONNECTION"):
            output.append(claim)
            continue
        key = (
            claim.origin, claim.entity_type, claim.entity_id,
            claim.canonical_field, _value_key(claim.value),
            claim.source_status, claim.authority,
            claim.supporting_text, claim.calculation,
            claim.detail_scope, claim.source_verification_status,
            json.dumps(claim.source.as_dict(), sort_keys=True)
            if claim.source else None)
        if key in seen:
            continue
        seen.add(key)
        output.append(claim)
    return output
