"""M64 — ACTUAL GEOMETRY FOR THE WELDED SHS-TO-PFC TEE.

SOURCE EVIDENCE
===============
The Sarsfield GA capture names two "SHS to PFC" connections (marks 023/041 and 043).
The capture names the topology but supplies no member sections, weld size, side, run or
placement; those remain the reviewer's explicit decisions. This is NOT A006's unresolved
welded joint and NOT a Selby/Sarsfield decision.

WHAT THIS IS
============
The CAD half of M64. The reviewed inputs and their pure shape/provenance validation live
in `welded_shs_pfc_spec.py` (no CadQuery). This module builds the ACTUAL placed SHS and
PFC section solids and one triangular fillet-weld prism along the reviewed root line, then
validates the weld against those solids: root/leg endpoints on the named members, touching
both, not overlapping either, expected volume and bounding box.

The drawing/verifier live in `app/drawing_generator/welded_shs_pfc_drawing.py`.

SCOPE
=====
No butt weld, unequal-leg/non-45° fillet, multiple/intermittent runs, curved/rolled
sections, bolt hardware, structural adequacy, engineering approval or fabrication
readiness. The existing END_PLATE and M48 plate T-joint paths are untouched.
"""
from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import cadquery as cq

from app.cad_engine.assembly import PlacedMember
from app.cad_engine.errors import GeometryValidationError
from app.cad_engine.reviewed_connection_specification import (
    CONNECTION_TYPE_WELDED,
    ReviewedConnectionSpecification,
)
from app.cad_engine.welded_shs_pfc_spec import (
    JOINT_SHS_PFC_TEE,
    REQUIRED_WELDED_SHS_PFC_PROVENANCE_FIELDS,
    SIZE_BASIS_LEG,
    SIZE_BASIS_THROAT,
    SUPPORTED_FILLET_ANGLE_DEG,
    SUPPORTED_WELD_SIZES,
    WELD_TYPE_FILLET,
    WELDED_SHS_PFC_OPTIONAL_FIELDS,
    WELDED_SHS_PFC_REQUIRED_FIELDS,
    WELDED_SHS_PFC_SERVER_OWNED_FIELDS,
    WELDED_SHS_PFC_TOLERANCE_MM,
    WeldedShsPfcSpecification,
    validate_welded_shs_pfc_specification,
    welded_shs_pfc_specification_from_mapping,
)

__all__ = [
    # re-exported pure contract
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
    # geometry/dispatch
    "WeldedShsPfcGeometry",
    "WeldedShsPfcDispatchRefused",
    "WeldedShsPfcDispatchOutcome",
    "build_welded_shs_pfc_connection",
    "dispatch_reviewed_welded_shs_pfc",
    "WELDED_SHS_PFC_DECISION_BUILT",
    "WELDED_SHS_PFC_DECISION_VERIFIED",
    "WELDED_SHS_PFC_GEOMETRY_VERSION",
]

WELDED_SHS_PFC_GEOMETRY_VERSION = "m64-welded-shs-pfc-1"
WELDED_SHS_PFC_DECISION_BUILT = "WELDED_SHS_PFC_BUILT"
WELDED_SHS_PFC_DECISION_VERIFIED = "WELDED_SHS_PFC_VERIFIED"


class WeldedShsPfcDispatchRefused(GeometryValidationError):
    """A reviewed SHS-PFC dispatch that was refused, named by its own code."""

    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code
        self.detail = detail


@dataclasses.dataclass(frozen=True)
class WeldedShsPfcGeometry:
    """The built SHS/PFC solids and the one reviewed fillet weld."""
    specification: WeldedShsPfcSpecification
    shs_member: PlacedMember
    pfc_member: PlacedMember
    weld_solid: Any
    run_length_mm: float
    weld_leg_mm: float
    weld_throat_mm: float
    weld_bbox_mm: tuple[float, float, float, float, float, float]
    weld_volume_mm3: float
    shs_distance_mm: float
    pfc_distance_mm: float
    root_start_mm: tuple[float, float, float]
    root_end_mm: tuple[float, float, float]
    checks: tuple[str, ...]


def _shape(member: PlacedMember):
    return member.geometry.solid.val()


def _point_distance(point, member: PlacedMember) -> float:
    vertex = cq.Vertex.makeVertex(*point)
    return float(vertex.distance(_shape(member)))


def _bbox(shape) -> tuple[float, float, float, float, float, float]:
    box = shape.val().BoundingBox()
    return (box.xmin, box.xmax, box.ymin, box.ymax, box.zmin, box.zmax)


def _weld_solid(start, end, shs_leg, pfc_leg, leg) -> Any:
    def triangle(root):
        return (
            cq.Vector(*root),
            cq.Vector(*(root[index] + leg * shs_leg[index] for index in range(3))),
            cq.Vector(*(root[index] + leg * pfc_leg[index] for index in range(3))),
        )

    start_points = triangle(start)
    end_points = triangle(end)
    wire_start = cq.Wire.makePolygon((*start_points, start_points[0]))
    wire_end = cq.Wire.makePolygon((*end_points, end_points[0]))
    solid = cq.Solid.makeLoft((wire_start, wire_end))
    return cq.Workplane(obj=solid)


def build_welded_shs_pfc_connection(
    spec: WeldedShsPfcSpecification,
    *,
    shs_member: PlacedMember,
    pfc_member: PlacedMember,
) -> WeldedShsPfcGeometry:
    """Build the actual SHS/PFC weld or refuse with a precise geometry reason."""
    values = validate_welded_shs_pfc_specification(
        spec, shs_member=shs_member, pfc_member=pfc_member)
    start = values["start"]
    end = values["end"]
    leg = values["leg_mm"]
    weld = _weld_solid(start, end, values["shs_leg"], values["pfc_leg"], leg)
    shape = weld.val()
    if shape.ShapeType() != "Solid" or not shape.isValid():
        raise GeometryValidationError(
            "the generated SHS/PFC fillet weld is not one valid solid; refused.")
    volume = float(shape.Volume())
    expected_volume = 0.5 * leg * leg * values["run_length_mm"]
    if abs(volume - expected_volume) > max(1e-6, expected_volume * 1e-9):
        raise GeometryValidationError(
            f"the generated weld volume ({volume!r}) does not match the reviewed "
            f"triangular section ({expected_volume!r}); the solid is not the reviewed weld.")
    weld_bbox = _bbox(weld)

    # The root line must lie on BOTH member solids, and each reviewed leg direction must
    # point along the member it names. These checks bind the annotation/geometry to the
    # ACTUAL sections, not to a generic descriptor.
    for label, point in (("root start", start), ("root end", end)):
        for member_label, member in (("SHS", shs_member), ("PFC", pfc_member)):
            distance = _point_distance(point, member)
            if distance > WELDED_SHS_PFC_TOLERANCE_MM:
                raise GeometryValidationError(
                    f"the weld {label} is {distance!r} mm from the {member_label} member "
                    f"{member.mark!r}; the root line does not lie on both members.")
    for label, root, direction, member in (
        ("SHS", start, values["shs_leg"], shs_member),
        ("SHS", end, values["shs_leg"], shs_member),
        ("PFC", start, values["pfc_leg"], pfc_member),
        ("PFC", end, values["pfc_leg"], pfc_member),
    ):
        endpoint = tuple(root[index] + leg * direction[index] for index in range(3))
        distance = _point_distance(endpoint, member)
        if distance > WELDED_SHS_PFC_TOLERANCE_MM:
            raise GeometryValidationError(
                f"the reviewed {label} leg endpoint is {distance!r} mm from member "
                f"{member.mark!r}; the leg direction does not follow that member's face.")

    shs_distance = float(shape.distance(_shape(shs_member)))
    pfc_distance = float(shape.distance(_shape(pfc_member)))
    if shs_distance > WELDED_SHS_PFC_TOLERANCE_MM \
            or pfc_distance > WELDED_SHS_PFC_TOLERANCE_MM:
        raise GeometryValidationError(
            f"the generated weld does not touch both members (SHS {shs_distance!r}, "
            f"PFC {pfc_distance!r}); it is not a joint weld.")
    for member_label, member in (("SHS", shs_member), ("PFC", pfc_member)):
        overlap = float(shape.intersect(_shape(member)).Volume())
        if overlap > 1e-6:
            raise GeometryValidationError(
                f"the generated weld overlaps the {member_label} member by {overlap!r} "
                "mm³; a fillet weld sits in the corner, it does not cut into a member.")

    return WeldedShsPfcGeometry(
        specification=spec,
        shs_member=shs_member,
        pfc_member=pfc_member,
        weld_solid=weld,
        run_length_mm=values["run_length_mm"],
        weld_leg_mm=leg,
        weld_throat_mm=values["throat_mm"],
        weld_bbox_mm=weld_bbox,
        weld_volume_mm3=volume,
        shs_distance_mm=shs_distance,
        pfc_distance_mm=pfc_distance,
        root_start_mm=start,
        root_end_mm=end,
        checks=(
            "reviewed provenance and approved review status",
            "two distinct members, SHS and PFC section families",
            "explicit project-frame root line on both members",
            "unit leg directions, perpendicular to the run and to each other",
            "equal-leg 45-degree fillet interpretation (LEG or THROAT)",
            "weld solid valid, single, expected volume",
            "weld root and leg endpoints touch the named member faces",
            "weld touches both members with zero distance",
            "weld does not overlap either member",
        ),
    )


@dataclasses.dataclass(frozen=True)
class WeldedShsPfcDispatchOutcome:
    """One reviewed SHS/PFC dispatch: geometry, optional drawing/verification, statement."""
    decision: str
    specification: WeldedShsPfcSpecification
    geometry: WeldedShsPfcGeometry
    drawing_path: Path | None
    drawing_verification: Any
    reviewer: str | None
    review_revision: int | None
    evidence: str | None
    checks: tuple[str, ...]
    statement: str
    generator_version: str = WELDED_SHS_PFC_GEOMETRY_VERSION
    verifier_version: str | None = None


def dispatch_reviewed_welded_shs_pfc(
    specification: Any,
    welded_mapping: Any,
    *,
    shs_member: PlacedMember,
    pfc_member: PlacedMember,
    reviewer: str | None = None,
    review_revision: int | None = None,
    evidence: str | None = None,
    drawing_path: str | Path | None = None,
    captured_weld_descriptor: str | None = None,
) -> WeldedShsPfcDispatchOutcome:
    """The dedicated SHS/PFC dispatch: reviewed answer → actual sections/weld → drawing."""
    if not isinstance(specification, ReviewedConnectionSpecification):
        raise WeldedShsPfcDispatchRefused(
            "WELDED_SHS_PFC_REFUSED_NOT_REVIEWED_SPEC",
            f"expected a ReviewedConnectionSpecification (got "
            f"{type(specification).__name__}).")
    if specification.connection_type != CONNECTION_TYPE_WELDED:
        raise WeldedShsPfcDispatchRefused(
            "WELDED_SHS_PFC_REFUSED_NOT_WELDED",
            f"the reviewed connection type is {specification.connection_type!r}; this "
            "dedicated SHS/PFC dispatch accepts only WELDED.")
    if welded_mapping is None:
        raise WeldedShsPfcDispatchRefused(
            "WELDED_SHS_PFC_REFUSED_NO_SPECIFICATION",
            "no explicit SHS/PFC welded mapping is recorded; the captured descriptor is "
            "not a substitute.")
    reviewed_marks = set(specification.connected_member_marks)
    if reviewed_marks != {shs_member.mark, pfc_member.mark}:
        raise WeldedShsPfcDispatchRefused(
            "WELDED_SHS_PFC_REFUSED_MEMBERS",
            f"the SHS/PFC members {sorted({shs_member.mark, pfc_member.mark})} do not "
            f"match the reviewed connection members {sorted(reviewed_marks)}.")
    spec = welded_shs_pfc_specification_from_mapping(
        welded_mapping,
        review_status=specification.review_status,
        captured_weld_descriptor=captured_weld_descriptor,
        source_document_id=specification.source_drawing_id,
        source_page=specification.source_page,
    )
    geometry = build_welded_shs_pfc_connection(
        spec, shs_member=shs_member, pfc_member=pfc_member)
    drawing = None
    verification = None
    verifier_version = None
    if drawing_path is not None:
        from app.drawing_generator.welded_shs_pfc_drawing import (
            WELDED_SHS_PFC_DRAWING_VERIFIER_VERSION,
            generate_welded_shs_pfc_drawing_pdf,
            verify_welded_shs_pfc_drawing,
        )
        drawing = generate_welded_shs_pfc_drawing_pdf(geometry, drawing_path)
        verification = verify_welded_shs_pfc_drawing(drawing, geometry)
        verifier_version = WELDED_SHS_PFC_DRAWING_VERIFIER_VERSION
    checks = geometry.checks + (
        "dispatch: reviewed type is WELDED (never END_PLATE)",
        "dispatch: SHS/PFC members equal the reviewed connection member set",
    )
    if verification is not None:
        checks = checks + tuple(f"drawing: {check}" for check in verification.checks)
    return WeldedShsPfcDispatchOutcome(
        decision=(
            WELDED_SHS_PFC_DECISION_VERIFIED if verification is not None
            else WELDED_SHS_PFC_DECISION_BUILT),
        specification=specification,
        geometry=geometry,
        drawing_path=Path(drawing) if drawing is not None else None,
        drawing_verification=verification,
        reviewer=reviewer,
        review_revision=review_revision,
        evidence=evidence,
        checks=checks,
        statement=(
            "Built and " + ("verified " if verification is not None else "")
            + "the reviewed welded SHS-to-PFC tee. This is NOT engineering approval, "
            "structural adequacy or fabrication readiness."),
        verifier_version=verifier_version,
    )
