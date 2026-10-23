"""M64 — PURE SPECIFICATION AND VALIDATION FOR THE WELDED SHS-TO-PFC TEE.

This module contains NO CadQuery and no member-geometry import, so the review contract
(`app.cad_engine.exception_resolution`) can validate the explicit SHS/PFC answer without
pulling the CAD engine into the review layer.

`welded_shs_pfc.py` builds the actual section solids and weld and re-exports these names.
The geometry checks (contact, overlap, volume) live there; this layer owns the reviewed
inputs, their units/frames/directions and their human provenance.
"""
from __future__ import annotations

import dataclasses
import math
from collections.abc import Mapping
from typing import Any

from app.cad_engine.errors import GeometryValidationError
from app.cad_engine.reviewed_connection_specification import (
    CONNECTION_TYPE_WELDED,
    PROVENANCE_AI_EXTRACTED,
    PROVENANCE_HUMAN_REVIEWED,
    PROVENANCE_HUMAN_SUPPLEMENTED,
    REVIEW_STATUS_APPROVED,
    SUPPORTED_PROVENANCE_LABELS,
)

__all__ = [
    "JOINT_SHS_PFC_TEE",
    "WELD_TYPE_FILLET",
    "SIZE_BASIS_LEG",
    "SIZE_BASIS_THROAT",
    "SUPPORTED_FILLET_ANGLE_DEG",
    "SUPPORTED_WELD_SIZES",
    "WELDED_SHS_PFC_TOLERANCE_MM",
    "REQUIRED_WELDED_SHS_PFC_PROVENANCE_FIELDS",
    "WELDED_SHS_PFC_REQUIRED_FIELDS",
    "WELDED_SHS_PFC_OPTIONAL_FIELDS",
    "WELDED_SHS_PFC_SERVER_OWNED_FIELDS",
    "WeldedShsPfcSpecification",
    "validate_welded_shs_pfc_specification",
    "welded_shs_pfc_specification_from_mapping",
]

JOINT_SHS_PFC_TEE = "SHS_PFC_TEE"
WELD_TYPE_FILLET = "FILLET"
SIZE_BASIS_LEG = "LEG"
SIZE_BASIS_THROAT = "THROAT"
SUPPORTED_WELD_SIZES = (SIZE_BASIS_LEG, SIZE_BASIS_THROAT)
SUPPORTED_FILLET_ANGLE_DEG = 45.0

#: Numerical contact/containment tolerance, not an engineering allowance.
WELDED_SHS_PFC_TOLERANCE_MM = 1e-6

WELDED_SHS_PFC_REQUIRED_FIELDS = (
    "connection_type", "joint_type", "shs_member_mark", "pfc_member_mark",
    "weld_type", "weld_size_mm", "size_basis", "fillet_angle_deg",
    "weld_root_start_mm", "weld_root_end_mm",
    "shs_leg_direction", "pfc_leg_direction", "provenance",
)
WELDED_SHS_PFC_OPTIONAL_FIELDS = (
    "connection_id", "captured_weld_descriptor", "source_document_id", "source_page",
)
WELDED_SHS_PFC_SERVER_OWNED_FIELDS = (
    "review_status", "reviewer", "review_revision", "recorded_at",
)
REQUIRED_WELDED_SHS_PFC_PROVENANCE_FIELDS = (
    "connection_type", "joint_type", "shs_member_mark", "pfc_member_mark",
    "weld_type", "weld_size", "size_basis", "fillet_angle",
    "weld_root_start", "weld_root_end",
    "shs_leg_direction", "pfc_leg_direction",
)


@dataclasses.dataclass(frozen=True)
class WeldedShsPfcSpecification:
    """The complete reviewed input for one welded SHS-to-PFC tee."""
    connection_id: str | None
    shs_member_mark: str
    pfc_member_mark: str
    weld_type: str
    weld_size_mm: float
    size_basis: str
    fillet_angle_deg: float
    weld_root_start_mm: tuple[float, float, float]
    weld_root_end_mm: tuple[float, float, float]
    shs_leg_direction: tuple[float, float, float]
    pfc_leg_direction: tuple[float, float, float]
    provenance: Mapping[str, str]
    review_status: str = REVIEW_STATUS_APPROVED
    captured_weld_descriptor: str | None = None
    source_document_id: str | None = None
    source_page: int | None = None


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise GeometryValidationError(f"{name} must be a non-empty string.")
    return value.strip()


def _finite(value: Any, name: str) -> float:
    if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
        raise GeometryValidationError(f"{name} must be a real number (got {value!r}).")
    number = float(value)
    if not math.isfinite(number):
        raise GeometryValidationError(f"{name} must be finite (got {value!r}).")
    return number


def _point(value: Any, name: str) -> tuple[float, float, float]:
    if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple)) \
            or len(value) != 3:
        raise GeometryValidationError(
            f"{name} must be a three-number [x, y, z] point (got {value!r}).")
    return tuple(_finite(item, f"{name}[{index}]") for index, item in enumerate(value))


def _direction(value: Any, name: str) -> tuple[float, float, float]:
    point = _point(value, name)
    length = math.sqrt(sum(component * component for component in point))
    if length <= WELDED_SHS_PFC_TOLERANCE_MM:
        raise GeometryValidationError(f"{name} must be a non-zero direction.")
    if abs(length - 1.0) > 1e-6:
        raise GeometryValidationError(
            f"{name} must be a unit vector (length {length!r}); a direction is never "
            "silently rescaled.")
    return point


def _dot(a, b) -> float:
    return sum(a[index] * b[index] for index in range(3))


def _unit(vector) -> tuple[float, float, float]:
    length = math.sqrt(sum(component * component for component in vector))
    return tuple(component / length for component in vector)


def _validate_provenance(spec: WeldedShsPfcSpecification) -> None:
    provenance = spec.provenance
    if not isinstance(provenance, Mapping):
        raise GeometryValidationError("provenance must be a mapping of field → label.")
    unknown = {
        name: label for name, label in provenance.items()
        if label not in SUPPORTED_PROVENANCE_LABELS
    }
    if unknown:
        raise GeometryValidationError(
            f"unknown provenance label(s) {unknown!r}; supported: "
            f"{list(SUPPORTED_PROVENANCE_LABELS)}.")
    missing = [name for name in REQUIRED_WELDED_SHS_PFC_PROVENANCE_FIELDS
               if name not in provenance]
    if missing:
        raise GeometryValidationError(
            f"no provenance recorded for required field(s) {missing}; every reviewed "
            "geometry input needs a human provenance label.")
    ai_only = [name for name in REQUIRED_WELDED_SHS_PFC_PROVENANCE_FIELDS
               if provenance[name] == PROVENANCE_AI_EXTRACTED]
    if ai_only:
        raise GeometryValidationError(
            f"required field(s) {ai_only} are still AI_EXTRACTED; a captured descriptor is "
            "not a reviewed weld value.")
    non_human = [name for name in REQUIRED_WELDED_SHS_PFC_PROVENANCE_FIELDS
                 if provenance[name] not in (
                     PROVENANCE_HUMAN_REVIEWED, PROVENANCE_HUMAN_SUPPLEMENTED)]
    if non_human:
        raise GeometryValidationError(
            f"required field(s) {non_human} are not human-owned.")


def validate_welded_shs_pfc_specification(
    spec: WeldedShsPfcSpecification,
    *,
    shs_member: Any,
    pfc_member: Any,
) -> dict[str, Any]:
    """Validate the reviewed inputs against the two named placed members.

    The members are read by their published attributes (`mark`, `geometry.section_family`)
    rather than imported, keeping this module free of the CAD assembly type.
    """
    if not isinstance(spec, WeldedShsPfcSpecification):
        raise TypeError(
            f"spec must be a WeldedShsPfcSpecification (got {type(spec).__name__}).")
    for label, member in (("shs_member", shs_member), ("pfc_member", pfc_member)):
        if not hasattr(member, "mark") or not hasattr(member, "geometry"):
            raise TypeError(f"{label} must be a placed member with mark and geometry.")
    if shs_member.mark == pfc_member.mark:
        raise GeometryValidationError(
            "the SHS and PFC members must be two distinct marks "
            f"(both were {shs_member.mark!r}).")
    if spec.shs_member_mark != shs_member.mark:
        raise GeometryValidationError(
            f"the reviewed SHS mark {spec.shs_member_mark!r} does not match the placed "
            f"member {shs_member.mark!r}.")
    if spec.pfc_member_mark != pfc_member.mark:
        raise GeometryValidationError(
            f"the reviewed PFC mark {spec.pfc_member_mark!r} does not match the placed "
            f"member {pfc_member.mark!r}.")
    shs_family = str(getattr(shs_member.geometry, "section_family", "")).upper()
    pfc_family = str(getattr(pfc_member.geometry, "section_family", "")).upper()
    if shs_family != "SHS":
        raise GeometryValidationError(
            f"member {shs_member.mark!r} is section family {shs_family!r}, not SHS.")
    if pfc_family != "PFC":
        raise GeometryValidationError(
            f"member {pfc_member.mark!r} is section family {pfc_family!r}, not PFC.")
    if spec.review_status != REVIEW_STATUS_APPROVED:
        raise GeometryValidationError(
            f"review_status is {spec.review_status!r}; a welded topology is only built "
            f"from an approved review ({REVIEW_STATUS_APPROVED!r}).")
    if spec.weld_type != WELD_TYPE_FILLET:
        raise GeometryValidationError(
            f"weld_type must be {WELD_TYPE_FILLET!r} (got {spec.weld_type!r}); this topology "
            "supports one continuous equal-leg fillet only.")
    if spec.size_basis not in SUPPORTED_WELD_SIZES:
        raise GeometryValidationError(
            f"size_basis must be one of {list(SUPPORTED_WELD_SIZES)} "
            f"(got {spec.size_basis!r}).")
    size = _finite(spec.weld_size_mm, "weld_size_mm")
    if size <= 0:
        raise GeometryValidationError(
            f"weld_size_mm must be positive (got {size!r}); a missing size is never "
            "defaulted.")
    if abs(_finite(spec.fillet_angle_deg, "fillet_angle_deg")
           - SUPPORTED_FILLET_ANGLE_DEG) > 1e-9:
        raise GeometryValidationError(
            f"fillet_angle_deg must be {SUPPORTED_FILLET_ANGLE_DEG:g} "
            f"(got {spec.fillet_angle_deg!r}).")

    start = _point(spec.weld_root_start_mm, "weld_root_start_mm")
    end = _point(spec.weld_root_end_mm, "weld_root_end_mm")
    run_vector = tuple(end[index] - start[index] for index in range(3))
    run_length = math.sqrt(sum(component * component for component in run_vector))
    if run_length <= WELDED_SHS_PFC_TOLERANCE_MM:
        raise GeometryValidationError(
            "weld_root_start_mm and weld_root_end_mm are the same point; the run has no "
            "length.")
    run_unit = _unit(run_vector)

    shs_leg = _direction(spec.shs_leg_direction, "shs_leg_direction")
    pfc_leg = _direction(spec.pfc_leg_direction, "pfc_leg_direction")
    if abs(_dot(shs_leg, run_unit)) > 1e-6:
        raise GeometryValidationError(
            "shs_leg_direction must be perpendicular to the weld run.")
    if abs(_dot(pfc_leg, run_unit)) > 1e-6:
        raise GeometryValidationError(
            "pfc_leg_direction must be perpendicular to the weld run.")
    if abs(_dot(shs_leg, pfc_leg)) > 1e-6:
        raise GeometryValidationError(
            "shs_leg_direction and pfc_leg_direction must be perpendicular (90° corner); "
            f"their dot product is {_dot(shs_leg, pfc_leg)!r}.")

    leg = size if spec.size_basis == SIZE_BASIS_LEG else size * math.sqrt(2.0)
    throat = size / math.sqrt(2.0) if spec.size_basis == SIZE_BASIS_LEG else size
    if leg <= 0 or throat <= 0:
        raise GeometryValidationError("the reviewed weld leg/throat is not positive.")

    _validate_provenance(spec)
    return {
        "start": start,
        "end": end,
        "run_unit": run_unit,
        "run_length_mm": run_length,
        "shs_leg": shs_leg,
        "pfc_leg": pfc_leg,
        "leg_mm": leg,
        "throat_mm": throat,
    }


def welded_shs_pfc_specification_from_mapping(
    mapping: Any,
    *,
    review_status: str,
    captured_weld_descriptor: str | None = None,
    source_document_id: str | None = None,
    source_page: int | None = None,
) -> WeldedShsPfcSpecification:
    """Build the reviewed specification from an explicit answer mapping.

    SHAPE ONLY here; the geometry/contact validation is
    `validate_welded_shs_pfc_specification` / the CAD builder. Unknown or server-owned
    fields are refused.
    """
    if not isinstance(mapping, Mapping):
        raise GeometryValidationError(
            f"the welded SHS/PFC answer must be a mapping (got {type(mapping).__name__}).")
    owned = sorted(set(mapping) & set(WELDED_SHS_PFC_SERVER_OWNED_FIELDS))
    if owned:
        raise GeometryValidationError(
            f"the answer names server-owned field(s) {owned}; review status, reviewer, "
            "revision and timestamp are server-controlled.")
    unknown = sorted(set(mapping) - set(WELDED_SHS_PFC_REQUIRED_FIELDS)
                     - set(WELDED_SHS_PFC_OPTIONAL_FIELDS))
    if unknown:
        raise GeometryValidationError(
            f"the answer names unknown field(s) {unknown}.")
    missing = [name for name in WELDED_SHS_PFC_REQUIRED_FIELDS if name not in mapping]
    if missing:
        raise GeometryValidationError(
            f"the answer is missing required field(s) {missing}; no weld value is inferred "
            "from the captured descriptor.")
    if mapping.get("connection_type") != CONNECTION_TYPE_WELDED:
        raise GeometryValidationError(
            f"connection_type must be {CONNECTION_TYPE_WELDED!r} "
            f"(got {mapping.get('connection_type')!r}).")
    if mapping.get("joint_type") != JOINT_SHS_PFC_TEE:
        raise GeometryValidationError(
            f"joint_type must be {JOINT_SHS_PFC_TEE!r} "
            f"(got {mapping.get('joint_type')!r}).")
    provenance = mapping.get("provenance")
    if not isinstance(provenance, Mapping) or not provenance:
        raise GeometryValidationError(
            "provenance must be a non-empty mapping of required field → human label.")
    spec = WeldedShsPfcSpecification(
        connection_id=mapping.get("connection_id"),
        shs_member_mark=_text(mapping.get("shs_member_mark"), "shs_member_mark"),
        pfc_member_mark=_text(mapping.get("pfc_member_mark"), "pfc_member_mark"),
        weld_type=_text(mapping.get("weld_type"), "weld_type"),
        weld_size_mm=_finite(mapping.get("weld_size_mm"), "weld_size_mm"),
        size_basis=_text(mapping.get("size_basis"), "size_basis"),
        fillet_angle_deg=_finite(mapping.get("fillet_angle_deg"), "fillet_angle_deg"),
        weld_root_start_mm=_point(mapping.get("weld_root_start_mm"), "weld_root_start_mm"),
        weld_root_end_mm=_point(mapping.get("weld_root_end_mm"), "weld_root_end_mm"),
        shs_leg_direction=_direction(
            mapping.get("shs_leg_direction"), "shs_leg_direction"),
        pfc_leg_direction=_direction(
            mapping.get("pfc_leg_direction"), "pfc_leg_direction"),
        provenance={str(name): str(label) for name, label in provenance.items()},
        review_status=review_status,
        captured_weld_descriptor=captured_weld_descriptor,
        source_document_id=source_document_id,
        source_page=source_page,
    )
    _validate_provenance(spec)
    return spec
