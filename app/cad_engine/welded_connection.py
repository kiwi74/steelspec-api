"""M48 — THE FIRST EXPLICIT WELDED-CONNECTION GEOMETRY PATH.

WHAT THIS IS, AND WHAT IT IS NOT
================================
One deliberately NARROW welded topology, implemented as a separate typed path from the
END_PLATE connection:

    two rectangular plates forming a 90-degree T-joint
    one continuous equal-leg 45-degree FILLET weld on ONE explicitly named side
    an explicit weld run along the joint

This is a synthetic geometry capability. It is NOT an A006 connection decision, and it does
NOT interpret A006's captured "6 mm fillet" descriptor as a complete weld definition. A
captured descriptor is preserved for audit beside the reviewed values and is never used to
fill a missing reviewed input.

THE TYPED CONTRACT
==================
Every geometry input is explicit and reviewed:
  * participating plate marks and their dimensions;
  * each plate's placement (bottom-centre, axis-aligned);
  * the two mating surfaces (base TOP, web BOTTOM);
  * the weld side (the web's +Y or -Y face);
  * the weld type (FILLET), size, size basis (LEG or THROAT) and fillet angle (45°);
  * the weld run's start/end along the project X axis;
  * provenance for every required input (HUMAN_REVIEWED or HUMAN_SUPPLEMENTED; never
    AI_EXTRACTED) and an approved review status.

Missing or contradictory inputs are REFUSED with a precise GeometryValidationError. Nothing
is defaulted, inferred from a capture, or repaired.

THE GEOMETRY
============
The base plate is a box whose top face is the web's mating plane. The web plate is a box whose
bottom face sits on that plane and whose footprint lies inside the base top. The weld is a
triangular prism in the Y-Z plane, extruded along X from run_start to run_end:

    +Y side: (y_face, z_top), (y_face, z_top + leg), (y_face + leg, z_top)
    -Y side: (y_face, z_top), (y_face, z_top + leg), (y_face - leg, z_top)

For a 45° equal-leg fillet, LEG -> leg = size, throat = size/√2; THROAT -> throat = size,
leg = size·√2. The solid is validated against the actual plate solids: valid, one solid,
positive volume, expected bounding box, touching BOTH plates (distance ≈ 0) and NOT
overlapping either plate (intersection volume ≈ 0).

SCOPE BOUNDARY
==============
No butt weld, no multiple weld runs, no intermittent weld, no unequal-leg/other-angle fillet,
no curved/rolled geometry, no rotated plate placement, no weld hardware, no structural
adequacy, no engineering approval and no fabrication readiness. The existing END_PLATE path
is untouched; the automation pipeline's M47 WELDED gate still blocks every WELDED reviewed
connection from entering END_PLATE, and this module is a separate entry point.
"""
from __future__ import annotations

import dataclasses
import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import cadquery as cq

from app.cad_engine.errors import GeometryValidationError
from app.cad_engine.reviewed_connection_specification import (
    CONNECTION_TYPE_WELDED,
    PROVENANCE_AI_EXTRACTED,
    REVIEW_STATUS_APPROVED,
    ReviewedConnectionSpecification,
    SUPPORTED_PROVENANCE_LABELS,
)

__all__ = [
    "JOINT_T_JOINT_90",
    "BASE_MATING_SURFACE_TOP",
    "WEB_MATING_SURFACE_BOTTOM",
    "WELD_SIDE_WEB_POSITIVE_Y",
    "WELD_SIDE_WEB_NEGATIVE_Y",
    "WELD_TYPE_FILLET",
    "SIZE_BASIS_LEG",
    "SIZE_BASIS_THROAT",
    "SUPPORTED_FILLET_ANGLE_DEG",
    "SUPPORTED_WELD_SIDES",
    "SUPPORTED_SIZE_BASES",
    "REQUIRED_WELDED_PROVENANCE_FIELDS",
    "WELDED_GEOMETRY_TOLERANCE_MM",
    "PlatePlacement",
    "PlateSpecification",
    "WeldedJointSpecification",
    "WeldedConnectionGeometry",
    "validate_welded_joint_specification",
    "build_welded_t_joint",
    "WeldedDispatchRefused",
    "ReviewedWeldedDispatchOutcome",
    "WELDED_DISPATCH_REFUSED_NOT_WELDED",
    "WELDED_DISPATCH_REFUSED_NO_SPECIFICATION",
    "WELDED_DISPATCH_REFUSED_MEMBERS",
    "WELDED_DECISION_VERIFIED",
    "WELDED_DECISION_BUILT",
    "WELDED_GEOMETRY_GENERATOR_VERSION",
    "welded_joint_specification_from_mapping",
    "dispatch_reviewed_welded_connection",
]

JOINT_T_JOINT_90 = "T_JOINT_90"
BASE_MATING_SURFACE_TOP = "TOP"
WEB_MATING_SURFACE_BOTTOM = "BOTTOM"
WELD_SIDE_WEB_POSITIVE_Y = "WEB_POSITIVE_Y"
WELD_SIDE_WEB_NEGATIVE_Y = "WEB_NEGATIVE_Y"
WELD_TYPE_FILLET = "FILLET"
SIZE_BASIS_LEG = "LEG"
SIZE_BASIS_THROAT = "THROAT"
SUPPORTED_FILLET_ANGLE_DEG = 45.0
SUPPORTED_WELD_SIDES = (WELD_SIDE_WEB_POSITIVE_Y, WELD_SIDE_WEB_NEGATIVE_Y)
SUPPORTED_SIZE_BASES = (SIZE_BASIS_LEG, SIZE_BASIS_THROAT)

#: Geometry comparisons are exact where the inputs are exact, with this stated tolerance for
#: face contact and containment. It is a numerical tolerance, not an engineering allowance.
WELDED_GEOMETRY_TOLERANCE_MM = 1e-6

#: Every field whose value is engineering content a reviewer owns. Each needs a provenance
#: label, and none may still be AI_EXTRACTED.
REQUIRED_WELDED_PROVENANCE_FIELDS = (
    "connection_type",
    "joint_type",
    "base_plate",
    "web_plate",
    "base_mating_surface",
    "web_mating_surface",
    "weld_side",
    "weld_type",
    "weld_size",
    "size_basis",
    "fillet_angle",
    "run_start",
    "run_end",
)


@dataclasses.dataclass(frozen=True)
class PlatePlacement:
    """The explicit placement of a plate's BOTTOM-CENTRE in project space.

    Rotations are carried explicitly and validated: this synthetic topology supports only
    axis-aligned plates (rotation exactly zero). A non-zero rotation is refused rather than
    approximated or silently ignored.
    """
    x_mm: float = 0.0
    y_mm: float = 0.0
    z_mm: float = 0.0
    rotation_x_deg: float = 0.0
    rotation_y_deg: float = 0.0
    rotation_z_deg: float = 0.0


@dataclasses.dataclass(frozen=True)
class PlateSpecification:
    """One participating plate: its mark, explicit box dimensions and placement."""
    mark: str
    length_x_mm: float
    width_y_mm: float
    thickness_z_mm: float
    placement: PlatePlacement


@dataclasses.dataclass(frozen=True)
class WeldedJointSpecification:
    """The complete reviewed input for ONE synthetic welded T-joint.

    `captured_*` fields preserve the source's own descriptor and its address for audit. They
    are NEVER read by the geometry builder to fill a missing reviewed field: the reviewed
    fields below must stand on their own.
    """
    joint_type: str
    #: The M47 reviewed connection type this path is entered for. It must be WELDED; this is
    #: the explicit link from the M47 contract into the separate welded geometry dispatch.
    connection_type: str
    base_plate: PlateSpecification
    web_plate: PlateSpecification
    base_mating_surface: str
    web_mating_surface: str
    weld_side: str
    weld_type: str
    weld_size_mm: float
    size_basis: str
    fillet_angle_deg: float
    run_start_x_mm: float
    run_end_x_mm: float
    review_status: str
    provenance: Mapping[str, str] = dataclasses.field(default_factory=dict)
    captured_weld_descriptor: str | None = None
    captured_source_document_id: str | None = None
    captured_source_page: int | None = None


@dataclasses.dataclass(frozen=True)
class WeldedConnectionGeometry:
    """The validated synthetic joint: two plate solids and one fillet-weld solid."""
    specification: WeldedJointSpecification
    base_plate: cq.Workplane
    web_plate: cq.Workplane
    weld_solid: cq.Workplane
    weld_leg_mm: float
    weld_throat_mm: float
    weld_run_length_mm: float
    weld_cross_section_yz: tuple[tuple[float, float], ...]
    weld_bounding_box_mm: tuple[float, float, float, float, float, float]
    base_bounding_box_mm: tuple[float, float, float, float, float, float]
    web_bounding_box_mm: tuple[float, float, float, float, float, float]
    weld_volume_mm3: float
    checks: tuple[str, ...]


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _positive(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise GeometryValidationError(f"{label} must be a positive number (got {value!r}).")
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise GeometryValidationError(f"{label} must be a positive finite number (got {value!r}).")
    return number


def _finite(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise GeometryValidationError(f"{label} must be a finite number (got {value!r}).")
    number = float(value)
    if not math.isfinite(number):
        raise GeometryValidationError(f"{label} must be a finite number (got {value!r}).")
    return number


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= WELDED_GEOMETRY_TOLERANCE_MM


def _validate_plate(plate: PlateSpecification, role: str) -> None:
    if not isinstance(plate, PlateSpecification):
        raise GeometryValidationError(f"{role} must be a PlateSpecification (got {type(plate).__name__}).")
    if _text(plate.mark) is None:
        raise GeometryValidationError(f"{role} must name its participating plate mark.")
    _positive(plate.length_x_mm, f"{role} length_x_mm")
    _positive(plate.width_y_mm, f"{role} width_y_mm")
    _positive(plate.thickness_z_mm, f"{role} thickness_z_mm")
    placement = plate.placement
    if not isinstance(placement, PlatePlacement):
        raise GeometryValidationError(
            f"{role} placement must be a PlatePlacement (got {type(placement).__name__}); a "
            "missing placement is never defaulted to the origin.")
    for name in ("x_mm", "y_mm", "z_mm", "rotation_x_deg", "rotation_y_deg", "rotation_z_deg"):
        _finite(getattr(placement, name), f"{role} placement {name}")
    for name in ("rotation_x_deg", "rotation_y_deg", "rotation_z_deg"):
        if not _close(getattr(placement, name), 0.0):
            raise GeometryValidationError(
                f"{role} placement {name}={getattr(placement, name)!r} is not supported: the "
                "synthetic T-joint topology requires an axis-aligned plate (rotation exactly 0). "
                "The rotation is refused rather than approximated or ignored.")


def _validate_provenance(spec: WeldedJointSpecification) -> None:
    if spec.review_status != REVIEW_STATUS_APPROVED:
        raise GeometryValidationError(
            f"review_status must be {REVIEW_STATUS_APPROVED!r} (got {spec.review_status!r}); "
            "an unreviewed weld specification is never built.")
    provenance = spec.provenance if isinstance(spec.provenance, Mapping) else {}
    missing = [name for name in REQUIRED_WELDED_PROVENANCE_FIELDS if name not in provenance]
    if missing:
        raise GeometryValidationError(
            f"no provenance recorded for required welded-joint field(s) {missing}; every "
            "explicit geometry input must carry the reviewer's own HUMAN_REVIEWED or "
            "HUMAN_SUPPLEMENTED label.")
    for name in REQUIRED_WELDED_PROVENANCE_FIELDS:
        label = provenance[name]
        if label not in SUPPORTED_PROVENANCE_LABELS:
            raise GeometryValidationError(
                f"provenance label for {name!r} is {label!r}; supported labels are "
                f"{list(SUPPORTED_PROVENANCE_LABELS)}.")
        if label == PROVENANCE_AI_EXTRACTED:
            raise GeometryValidationError(
                f"required welded-joint field {name!r} is still AI_EXTRACTED; a reviewed "
                "weld geometry input must be HUMAN_REVIEWED or HUMAN_SUPPLEMENTED.")


def validate_welded_joint_specification(spec: WeldedJointSpecification) -> dict[str, Any]:
    """Validate one welded-joint specification and return its own computed values.

    Raises GeometryValidationError for every refusal. It never reads the captured descriptor
    to fill a missing reviewed value.
    """
    if not isinstance(spec, WeldedJointSpecification):
        raise GeometryValidationError(
            f"spec must be a WeldedJointSpecification (got {type(spec).__name__}); WELDED "
            "geometry has its own typed dispatch and is never routed through END_PLATE.")

    missing_reviewed = [
        name for name in (
            "connection_type", "joint_type", "base_plate", "web_plate",
            "base_mating_surface", "web_mating_surface", "weld_side", "weld_type",
            "weld_size_mm", "size_basis", "fillet_angle_deg", "run_start_x_mm",
            "run_end_x_mm",
        )
        if getattr(spec, name, None) is None
    ]
    if missing_reviewed:
        raise GeometryValidationError(
            f"reviewed welded-joint field(s) {missing_reviewed} are missing. The captured "
            f"descriptor {spec.captured_weld_descriptor!r} is preserved for audit and is NOT "
            "used to fill them; the reviewer must supply each value explicitly.")
    _validate_provenance(spec)

    if spec.connection_type != CONNECTION_TYPE_WELDED:
        raise GeometryValidationError(
            f"connection_type must be {CONNECTION_TYPE_WELDED!r} (got "
            f"{spec.connection_type!r}); this path is entered only for a reviewed WELDED "
            "connection and never for END_PLATE.")
    if spec.joint_type != JOINT_T_JOINT_90:
        raise GeometryValidationError(
            f"joint_type must be {JOINT_T_JOINT_90!r} (got {spec.joint_type!r}); this is the "
            "only supported welded topology.")
    _validate_plate(spec.base_plate, "base_plate")
    _validate_plate(spec.web_plate, "web_plate")
    if spec.base_plate.mark == spec.web_plate.mark:
        raise GeometryValidationError(
            f"base_plate and web_plate must be DISTINCT participating members (both are "
            f"{spec.base_plate.mark!r}).")

    if spec.base_mating_surface != BASE_MATING_SURFACE_TOP:
        raise GeometryValidationError(
            f"base_mating_surface must be {BASE_MATING_SURFACE_TOP!r} (got "
            f"{spec.base_mating_surface!r}); the synthetic T-joint seats the web on the base's "
            "top face.")
    if spec.web_mating_surface != WEB_MATING_SURFACE_BOTTOM:
        raise GeometryValidationError(
            f"web_mating_surface must be {WEB_MATING_SURFACE_BOTTOM!r} (got "
            f"{spec.web_mating_surface!r}); the synthetic T-joint seats the web on its bottom "
            "face.")
    if spec.weld_side not in SUPPORTED_WELD_SIDES:
        raise GeometryValidationError(
            f"weld_side must be one of {list(SUPPORTED_WELD_SIDES)} (got {spec.weld_side!r}); "
            "a weld side is never inferred from the plates or the capture.")
    if spec.weld_type != WELD_TYPE_FILLET:
        raise GeometryValidationError(
            f"weld_type must be {WELD_TYPE_FILLET!r} (got {spec.weld_type!r}); no other weld "
            "type has a supported geometry implementation.")
    size = _positive(spec.weld_size_mm, "weld_size_mm")
    if spec.size_basis not in SUPPORTED_SIZE_BASES:
        raise GeometryValidationError(
            f"size_basis must be one of {list(SUPPORTED_SIZE_BASES)} (got "
            f"{spec.size_basis!r}); the weld size is never interpreted without an explicit "
            "basis.")
    angle = _finite(spec.fillet_angle_deg, "fillet_angle_deg")
    if not _close(angle, SUPPORTED_FILLET_ANGLE_DEG):
        raise GeometryValidationError(
            f"fillet_angle_deg must be {SUPPORTED_FILLET_ANGLE_DEG} (got {angle!r}); only a "
            "45-degree equal-leg fillet is supported.")
    run_start = _finite(spec.run_start_x_mm, "run_start_x_mm")
    run_end = _finite(spec.run_end_x_mm, "run_end_x_mm")
    if run_end <= run_start:
        raise GeometryValidationError(
            f"the weld run end ({run_end!r}) must be greater than its start ({run_start!r}); "
            "a run extent is never defaulted or reversed.")

    # Geometry extents from the explicit placements.
    base = spec.base_plate
    web = spec.web_plate
    base_x_min = base.placement.x_mm - base.length_x_mm / 2.0
    base_x_max = base.placement.x_mm + base.length_x_mm / 2.0
    base_y_min = base.placement.y_mm - base.width_y_mm / 2.0
    base_y_max = base.placement.y_mm + base.width_y_mm / 2.0
    base_z_top = base.placement.z_mm + base.thickness_z_mm
    web_x_min = web.placement.x_mm - web.length_x_mm / 2.0
    web_x_max = web.placement.x_mm + web.length_x_mm / 2.0
    web_y_min = web.placement.y_mm - web.width_y_mm / 2.0
    web_y_max = web.placement.y_mm + web.width_y_mm / 2.0
    web_z_bottom = web.placement.z_mm
    web_z_top = web.placement.z_mm + web.thickness_z_mm

    if not _close(base_z_top, web_z_bottom):
        raise GeometryValidationError(
            f"the base top (z={base_z_top:.6f}) and web bottom (z={web_z_bottom:.6f}) are not "
            "coplanar; the explicit mating surfaces do not meet.")
    if web_x_min < base_x_min - WELDED_GEOMETRY_TOLERANCE_MM \
            or web_x_max > base_x_max + WELDED_GEOMETRY_TOLERANCE_MM:
        raise GeometryValidationError(
            f"the web's X footprint [{web_x_min:.6f}, {web_x_max:.6f}] is not contained in the "
            f"base top [{base_x_min:.6f}, {base_x_max:.6f}].")
    if web_y_min < base_y_min - WELDED_GEOMETRY_TOLERANCE_MM \
            or web_y_max > base_y_max + WELDED_GEOMETRY_TOLERANCE_MM:
        raise GeometryValidationError(
            f"the web's Y footprint [{web_y_min:.6f}, {web_y_max:.6f}] is not contained in the "
            f"base top [{base_y_min:.6f}, {base_y_max:.6f}].")

    run_min_x = max(base_x_min, web_x_min)
    run_max_x = min(base_x_max, web_x_max)
    if run_start < run_min_x - WELDED_GEOMETRY_TOLERANCE_MM \
            or run_end > run_max_x + WELDED_GEOMETRY_TOLERANCE_MM:
        raise GeometryValidationError(
            f"the weld run [{run_start:.6f}, {run_end:.6f}] is not within the joint's own X "
            f"overlap [{run_min_x:.6f}, {run_max_x:.6f}]; the weld is never extended beyond "
            "the plates that carry it.")

    # The reviewed size and its explicit interpretation.
    if spec.size_basis == SIZE_BASIS_LEG:
        leg = size
        throat = size / math.sqrt(2.0)
    else:  # SIZE_BASIS_THROAT
        throat = size
        leg = size * math.sqrt(2.0)

    if spec.weld_side == WELD_SIDE_WEB_POSITIVE_Y:
        weld_y_min = web_y_max
        weld_y_max = web_y_max + leg
        if weld_y_max > base_y_max + WELDED_GEOMETRY_TOLERANCE_MM:
            raise GeometryValidationError(
                f"the reviewed weld leg ({leg:.6f} mm) overhangs the base's +Y edge "
                f"({base_y_max:.6f} mm); the geometry is incompatible.")
    else:  # WELD_SIDE_WEB_NEGATIVE_Y
        weld_y_min = web_y_min - leg
        weld_y_max = web_y_min
        if weld_y_min < base_y_min - WELDED_GEOMETRY_TOLERANCE_MM:
            raise GeometryValidationError(
                f"the reviewed weld leg ({leg:.6f} mm) overhangs the base's -Y edge "
                f"({base_y_min:.6f} mm); the geometry is incompatible.")
    if base_z_top + leg > web_z_top + WELDED_GEOMETRY_TOLERANCE_MM:
        raise GeometryValidationError(
            f"the reviewed weld leg ({leg:.6f} mm) rises above the web's top "
            f"({web_z_top:.6f} mm); the geometry is incompatible.")

    if spec.captured_source_page is not None:
        page = spec.captured_source_page
        if isinstance(page, bool) or not isinstance(page, int) or page < 1:
            raise GeometryValidationError(
                f"captured_source_page must be a positive whole number (got {page!r}).")

    return {
        "weld_leg_mm": leg,
        "weld_throat_mm": throat,
        "run_start_x_mm": run_start,
        "run_end_x_mm": run_end,
        "run_length_mm": run_end - run_start,
        "web_y_min": web_y_min,
        "web_y_max": web_y_max,
        "web_z_bottom": web_z_bottom,
        "web_z_top": web_z_top,
        "base_z_top": base_z_top,
        "base_y_min": base_y_min,
        "base_y_max": base_y_max,
        "base_x_min": base_x_min,
        "base_x_max": base_x_max,
        "web_x_min": web_x_min,
        "web_x_max": web_x_max,
        "weld_y_min": weld_y_min,
        "weld_y_max": weld_y_max,
    }


def _plate_solid(plate: PlateSpecification) -> cq.Workplane:
    """The plate as a box whose bottom-centre is the explicit placement."""
    return (
        cq.Workplane("XY")
        .box(plate.length_x_mm, plate.width_y_mm, plate.thickness_z_mm,
             centered=(True, True, False))
        .translate((plate.placement.x_mm, plate.placement.y_mm, plate.placement.z_mm))
    )


def _weld_solid(spec: WeldedJointSpecification, values: Mapping[str, Any]) -> cq.Workplane:
    """The triangular-prism fillet weld, extruded along the explicit run."""
    z_top = values["base_z_top"]
    leg = values["weld_leg_mm"]
    run_start = values["run_start_x_mm"]
    run_length = values["run_length_mm"]
    if spec.weld_side == WELD_SIDE_WEB_POSITIVE_Y:
        y_face = values["web_y_max"]
        section = [(y_face, z_top), (y_face, z_top + leg), (y_face + leg, z_top)]
    else:
        y_face = values["web_y_min"]
        section = [(y_face, z_top), (y_face, z_top + leg), (y_face - leg, z_top)]
    return (
        cq.Workplane("YZ")
        .polyline([(y, z) for y, z in section])
        .close()
        .extrude(run_length)
        .translate((run_start, 0.0, 0.0))
    )


def _bbox(shape) -> tuple[float, float, float, float, float, float]:
    box = shape.val().BoundingBox()
    return (box.xmin, box.xmax, box.ymin, box.ymax, box.zmin, box.zmax)


def build_welded_t_joint(spec: WeldedJointSpecification) -> WeldedConnectionGeometry:
    """Build the synthetic T-joint and one fillet-weld solid, or refuse with a precise reason."""
    values = validate_welded_joint_specification(spec)
    base = _plate_solid(spec.base_plate)
    web = _plate_solid(spec.web_plate)
    weld = _weld_solid(spec, values)

    base_bbox = _bbox(base)
    web_bbox = _bbox(web)
    weld_bbox = _bbox(weld)
    run_length = values["run_length_mm"]
    leg = values["weld_leg_mm"]

    if weld.val().ShapeType() != "Solid" or not weld.val().isValid():
        raise GeometryValidationError(
            "the generated fillet weld is not one valid solid; the geometry is refused.")
    volume = float(weld.val().Volume())
    expected_volume = 0.5 * leg * leg * run_length
    if abs(volume - expected_volume) > max(1e-6, expected_volume * 1e-9):
        raise GeometryValidationError(
            f"the generated weld volume ({volume!r}) does not match the reviewed triangular "
            f"section ({expected_volume!r}); the solid is not the reviewed weld.")
    expected_bbox = (
        values["run_start_x_mm"], values["run_end_x_mm"],
        values["weld_y_min"], values["weld_y_max"],
        values["base_z_top"], values["base_z_top"] + leg,
    )
    for got, expected, label in zip(weld_bbox, expected_bbox,
                                    ("xmin", "xmax", "ymin", "ymax", "zmin", "zmax")):
        if abs(got - expected) > max(1e-6, abs(expected) * 1e-9):
            raise GeometryValidationError(
                f"the generated weld bounding box {label}={got!r} does not match the reviewed "
                f"value {expected!r}; the weld is not placed on the reviewed run/surfaces.")

    # Contact is zero distance; overlap is zero intersection volume. Both are measured on the
    # ACTUAL solids, not inferred from the specification.
    base_distance = float(weld.val().distance(base.val()))
    web_distance = float(weld.val().distance(web.val()))
    if base_distance > WELDED_GEOMETRY_TOLERANCE_MM or web_distance > WELDED_GEOMETRY_TOLERANCE_MM:
        raise GeometryValidationError(
            f"the generated weld does not touch both plates (base distance {base_distance!r}, "
            f"web distance {web_distance!r}); it is not a joint weld.")
    for plate_name, plate in (("base", base), ("web", web)):
        overlap = float(weld.val().intersect(plate.val()).Volume())
        if overlap > 1e-6:
            raise GeometryValidationError(
                f"the generated weld overlaps the {plate_name} plate by {overlap!r} mm³; a "
                "fillet weld sits in the corner, it does not cut into the connected plates.")

    section = _weld_section_points(spec, values)
    return WeldedConnectionGeometry(
        specification=spec,
        base_plate=base,
        web_plate=web,
        weld_solid=weld,
        weld_leg_mm=leg,
        weld_throat_mm=values["weld_throat_mm"],
        weld_run_length_mm=run_length,
        weld_cross_section_yz=section,
        weld_bounding_box_mm=weld_bbox,
        base_bounding_box_mm=base_bbox,
        web_bounding_box_mm=web_bbox,
        weld_volume_mm3=volume,
        checks=(
            "reviewed provenance and approved review status",
            "explicit plate dimensions and axis-aligned placements",
            "mating surfaces coplanar and in contact",
            "web footprint contained in the base top",
            "weld run within the joint's X overlap",
            "reviewed size interpreted as an equal-leg 45-degree fillet",
            "weld solid valid, single, positive volume",
            "weld bounding box matches the reviewed run and leg",
            "weld touches both plates with zero distance",
            "weld does not overlap either plate",
        ),
    )


def _weld_section_points(
    spec: WeldedJointSpecification, values: Mapping[str, Any],
) -> tuple[tuple[float, float], ...]:
    z_top = values["base_z_top"]
    leg = values["weld_leg_mm"]
    if spec.weld_side == WELD_SIDE_WEB_POSITIVE_Y:
        y_face = values["web_y_max"]
        return ((y_face, z_top), (y_face, z_top + leg), (y_face + leg, z_top))
    y_face = values["web_y_min"]
    return ((y_face, z_top), (y_face, z_top + leg), (y_face - leg, z_top))


# ======================================================================================
# M49 — THE DEDICATED REVIEWED-WELDED DISPATCH
# ======================================================================================
WELDED_DISPATCH_REFUSED_NOT_WELDED = "WELDED_DISPATCH_REFUSED_NOT_WELDED"
WELDED_DISPATCH_REFUSED_NO_SPECIFICATION = "WELDED_DISPATCH_REFUSED_NO_SPECIFICATION"
WELDED_DISPATCH_REFUSED_MEMBERS = "WELDED_DISPATCH_REFUSED_MEMBERS"
WELDED_DECISION_VERIFIED = "WELDED_GEOMETRY_VERIFIED"
WELDED_DECISION_BUILT = "WELDED_GEOMETRY_BUILT"

#: M51A — the stable identity of the M48 geometry builder this dispatch used. It is recorded
#: WITH a generated result, so it describes the code that produced that result; it is never
#: re-derived later from whatever version happens to be deployed. A change to the geometry
#: builder's output must change this identifier.
WELDED_GEOMETRY_GENERATOR_VERSION = "m48-welded-t-joint-v1"

_WELDED_MAPPING_FIELDS = (
    "connection_type", "joint_type", "base_plate", "web_plate",
    "base_mating_surface", "web_mating_surface", "weld_side", "weld_type",
    "weld_size_mm", "size_basis", "fillet_angle_deg", "run_start_x_mm", "run_end_x_mm",
    "provenance", "captured_weld_descriptor", "captured_source_document_id",
    "captured_source_page",
)
_WELDED_PLATE_MAPPING_FIELDS = (
    "mark", "length_x_mm", "width_y_mm", "thickness_z_mm", "placement",
)
_WELDED_PLACEMENT_MAPPING_FIELDS = (
    "x_mm", "y_mm", "z_mm", "rotation_x_deg", "rotation_y_deg", "rotation_z_deg",
)
_WELDED_SERVER_OWNED_FIELDS = ("review_status", "reviewer", "review_revision", "recorded_at")


class WeldedDispatchRefused(GeometryValidationError):
    """The dedicated WELDED dispatch refused this input, named by its own code."""

    def __init__(self, code: str, detail: str):
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


@dataclasses.dataclass(frozen=True)
class ReviewedWeldedDispatchOutcome:
    """The result of the dedicated WELDED dispatch.

    `decision` is a GEOMETRY/DRAWING statement only. It is not engineering approval and not
    fabrication readiness; `statement` says so on every outcome. Reviewer, revision and
    evidence are carried from the caller's recorded review values — this dispatcher never
    invents them.
    """
    decision: str
    specification: ReviewedConnectionSpecification
    welded_specification: WeldedJointSpecification
    geometry: WeldedConnectionGeometry
    drawing_path: Path | None
    drawing_verification: object | None
    reviewer: str | None
    review_revision: int | None
    evidence: str | None
    checks: tuple[str, ...]
    statement: str
    #: M51A — recorded AT GENERATION TIME, not looked up when evidence is later written.
    #: A result produced before these existed has the generator default and no verifier
    #: version, which is stated rather than back-filled.
    generator_version: str = WELDED_GEOMETRY_GENERATOR_VERSION
    verifier_version: str | None = None


def _mapping_required(mapping: Mapping[str, Any], names: tuple[str, ...], label: str) -> None:
    missing = [name for name in names if name not in mapping]
    if missing:
        raise GeometryValidationError(
            f"{label} is missing required field(s) {missing}; the captured weld descriptor "
            "never fills a reviewed field.")


def _plate_from_mapping(mapping: Any, role: str) -> PlateSpecification:
    if not isinstance(mapping, Mapping):
        raise GeometryValidationError(
            f"{role} must be a mapping of the plate's reviewed fields (got {mapping!r}).")
    unknown = sorted(set(mapping) - set(_WELDED_PLATE_MAPPING_FIELDS))
    if unknown:
        raise GeometryValidationError(f"{role} names unknown field(s) {unknown}.")
    _mapping_required(mapping, _WELDED_PLATE_MAPPING_FIELDS, role)
    placement = mapping["placement"]
    if not isinstance(placement, Mapping):
        raise GeometryValidationError(
            f"{role}.placement must be an explicit mapping (got {placement!r}); a placement "
            "is never defaulted.")
    unknown_placement = sorted(set(placement) - set(_WELDED_PLACEMENT_MAPPING_FIELDS))
    if unknown_placement:
        raise GeometryValidationError(
            f"{role}.placement names unknown field(s) {unknown_placement}.")
    _mapping_required(placement, _WELDED_PLACEMENT_MAPPING_FIELDS, f"{role}.placement")
    return PlateSpecification(
        mark=mapping["mark"],
        length_x_mm=mapping["length_x_mm"],
        width_y_mm=mapping["width_y_mm"],
        thickness_z_mm=mapping["thickness_z_mm"],
        placement=PlatePlacement(
            x_mm=placement["x_mm"],
            y_mm=placement["y_mm"],
            z_mm=placement["z_mm"],
            rotation_x_deg=placement["rotation_x_deg"],
            rotation_y_deg=placement["rotation_y_deg"],
            rotation_z_deg=placement["rotation_z_deg"],
        ),
    )


def welded_joint_specification_from_mapping(
    mapping: Any,
    *,
    review_status: str,
    captured_weld_descriptor: str | None = None,
    captured_source_document_id: str | None = None,
    captured_source_page: int | None = None,
) -> WeldedJointSpecification:
    """Build and VALIDATE a WeldedJointSpecification from one reviewed mapping.

    The mapping's reviewed fields stand on their own. `captured_*` values are preserved for
    audit only; a fallback captured value never fills a missing reviewed input. The M48
    validation is run here, so an incomplete, contradictory, unsupported or AI-owned
    specification is refused before any CAD is built.
    """
    if not isinstance(mapping, Mapping):
        raise GeometryValidationError(
            f"the reviewed welded-joint value must be a mapping (got {mapping!r}).")
    owned = sorted(set(mapping) & set(_WELDED_SERVER_OWNED_FIELDS))
    if owned:
        raise GeometryValidationError(
            f"the reviewed welded-joint mapping names server-owned field(s) {owned}; the "
            "review status, reviewer, revision and timestamp are decided by the workflow.")
    unknown = sorted(set(mapping) - set(_WELDED_MAPPING_FIELDS))
    if unknown:
        raise GeometryValidationError(
            f"the reviewed welded-joint mapping names unknown field(s) {unknown}.")
    _mapping_required(
        mapping,
        ("connection_type", "joint_type", "base_plate", "web_plate",
         "base_mating_surface", "web_mating_surface", "weld_side", "weld_type",
         "weld_size_mm", "size_basis", "fillet_angle_deg", "run_start_x_mm", "run_end_x_mm",
         "provenance"),
        "the reviewed welded-joint mapping",
    )
    provenance = mapping["provenance"]
    if not isinstance(provenance, Mapping):
        raise GeometryValidationError(
            "the reviewed welded-joint mapping's provenance must be a mapping of required "
            "field name to HUMAN_REVIEWED/HUMAN_SUPPLEMENTED.")

    captured_descriptor = mapping.get("captured_weld_descriptor")
    if not isinstance(captured_descriptor, str) or not captured_descriptor.strip():
        captured_descriptor = captured_weld_descriptor
    captured_document = mapping.get("captured_source_document_id")
    if not isinstance(captured_document, str) or not captured_document.strip():
        captured_document = captured_source_document_id
    captured_page = mapping.get("captured_source_page")
    if captured_page is None:
        captured_page = captured_source_page

    spec = WeldedJointSpecification(
        joint_type=mapping["joint_type"],
        connection_type=mapping["connection_type"],
        base_plate=_plate_from_mapping(mapping["base_plate"], "base_plate"),
        web_plate=_plate_from_mapping(mapping["web_plate"], "web_plate"),
        base_mating_surface=mapping["base_mating_surface"],
        web_mating_surface=mapping["web_mating_surface"],
        weld_side=mapping["weld_side"],
        weld_type=mapping["weld_type"],
        weld_size_mm=mapping["weld_size_mm"],
        size_basis=mapping["size_basis"],
        fillet_angle_deg=mapping["fillet_angle_deg"],
        run_start_x_mm=mapping["run_start_x_mm"],
        run_end_x_mm=mapping["run_end_x_mm"],
        review_status=review_status,
        provenance=dict(provenance),
        captured_weld_descriptor=captured_descriptor,
        captured_source_document_id=captured_document,
        captured_source_page=captured_page,
    )
    validate_welded_joint_specification(spec)
    return spec


def dispatch_reviewed_welded_connection(
    specification: ReviewedConnectionSpecification,
    welded_joint_mapping: Any,
    *,
    reviewer: str | None = None,
    review_revision: int | None = None,
    evidence: str | None = None,
    drawing_path: str | Path | None = None,
    captured_weld_descriptor: str | None = None,
) -> ReviewedWeldedDispatchOutcome:
    """The dedicated WELDED dispatch: reviewed answers -> M48 geometry -> verified drawing.

    ONLY a reviewed connection whose `connection_type` is WELDED enters here. BOLTED and
    BOLTED_AND_WELDED remain on the existing END_PLATE path; an attempt to dispatch either
    through this function is REFUSED, never silently routed to END_PLATE or the reverse.
    """
    if not isinstance(specification, ReviewedConnectionSpecification):
        raise WeldedDispatchRefused(
            WELDED_DISPATCH_REFUSED_NOT_WELDED,
            f"expected a ReviewedConnectionSpecification (got {type(specification).__name__}).",
        )
    if specification.connection_type != CONNECTION_TYPE_WELDED:
        raise WeldedDispatchRefused(
            WELDED_DISPATCH_REFUSED_NOT_WELDED,
            f"the reviewed connection type is {specification.connection_type!r}; this "
            "dedicated dispatch accepts only WELDED. BOLTED and BOLTED_AND_WELDED remain on "
            "the existing END_PLATE path and are never routed here.",
        )
    if welded_joint_mapping is None:
        raise WeldedDispatchRefused(
            WELDED_DISPATCH_REFUSED_NO_SPECIFICATION,
            "the reviewed connection type is WELDED, but no complete reviewed welded-joint "
            "specification is recorded. The captured weld descriptor is preserved for audit "
            "and is not a substitute for the missing reviewed fields.",
        )
    welded_spec = welded_joint_specification_from_mapping(
        welded_joint_mapping,
        review_status=specification.review_status,
        captured_weld_descriptor=captured_weld_descriptor,
        captured_source_document_id=specification.source_drawing_id,
        captured_source_page=specification.source_page,
    )
    reviewed_marks = set(specification.connected_member_marks)
    welded_marks = {welded_spec.base_plate.mark, welded_spec.web_plate.mark}
    if not reviewed_marks or reviewed_marks != welded_marks:
        raise WeldedDispatchRefused(
            WELDED_DISPATCH_REFUSED_MEMBERS,
            f"the welded specification names participating plates "
            f"{sorted(welded_marks)}, but the reviewed connection's member set is "
            f"{sorted(reviewed_marks)}. The supported topology is exactly the two reviewed "
            "plates; no member is added, removed or inferred.",
        )

    geometry = build_welded_t_joint(welded_spec)
    drawing = None
    verification = None
    verifier_version = None
    if drawing_path is not None:
        # Lazy import: the drawing module imports this module's geometry type, so importing it
        # at module scope would close a cycle. The M48 verification is the only drawing check.
        from app.drawing_generator.welded_connection_drawing import (
            WELDED_DRAWING_VERIFIER_VERSION,
            generate_welded_connection_drawing_pdf,
            verify_welded_connection_drawing,
        )
        drawing = generate_welded_connection_drawing_pdf(geometry, drawing_path)
        verification = verify_welded_connection_drawing(drawing, geometry)
        verifier_version = WELDED_DRAWING_VERIFIER_VERSION

    checks = geometry.checks + (
        "dispatch: reviewed type is WELDED (never END_PLATE)",
        "dispatch: participating plates equal the reviewed connection member set",
    )
    if verification is not None:
        checks = checks + tuple(f"drawing: {check}" for check in verification.checks)
    decision = WELDED_DECISION_VERIFIED if verification is not None else WELDED_DECISION_BUILT
    return ReviewedWeldedDispatchOutcome(
        decision=decision,
        specification=specification,
        welded_specification=welded_spec,
        geometry=geometry,
        drawing_path=Path(drawing) if drawing is not None else None,
        drawing_verification=verification,
        reviewer=reviewer,
        review_revision=review_revision,
        evidence=evidence,
        checks=checks,
        statement=(
            "Verified synthetic welded T-joint geometry"
            + (" and drawing" if verification is not None else "")
            + ". This is NOT engineering approval and NOT fabrication readiness."
        ),
        generator_version=WELDED_GEOMETRY_GENERATOR_VERSION,
        verifier_version=verifier_version,
    )
