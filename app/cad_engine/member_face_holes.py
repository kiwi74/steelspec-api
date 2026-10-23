"""Cut explicitly reviewed holes into one EA member's selected outer leg face.

The reviewed values come from `MemberHoleGroup`; this module never derives a face,
datum, centre, diameter or count from drawing text. It rebuilds the member's LOCAL
geometry from the validated member (the same EA profile/length the assembly used),
cuts the reviewed holes, and MEASURES the resulting member face and a separate flat
face plate used for the part detail.

Only the two outer leg faces are supported. Inner faces are refused rather than
approximated (see member_hole_group.py).
"""
from __future__ import annotations

import dataclasses
import math

import cadquery as cq

from app.cad_engine import connections as connection_geometry
from app.cad_engine import sections
from app.cad_engine.errors import GeometryValidationError
from app.cad_engine.member_hole_group import (
    DATUM_START,
    FACE_OUTER_HORIZONTAL,
    FACE_OUTER_VERTICAL,
    MemberHoleGroup,
)

__all__ = [
    "MemberFaceHole",
    "MemberFaceHoleResult",
    "cut_member_face_holes",
    "cut_member_face_holes_on_solid",
]

#: CAD robustness margin beyond the leg thickness; not an engineering dimension.
_CUT_MARGIN_MM = 5.0
#: Measurement tolerance for the face-plate/member cross-check.
_TOLERANCE_MM = 1e-6


@dataclasses.dataclass(frozen=True)
class MemberFaceHole:
    """One MEASURED hole in the selected face's own (across, along) frame."""
    face_x_mm: float
    face_y_mm: float
    diameter_mm: float


@dataclasses.dataclass(frozen=True)
class MemberFaceHoleResult:
    """The cut member, the flat face plate for the detail, and the measured holes."""
    member_solid: cq.Workplane
    face_plate_solid: cq.Solid
    measured_holes: tuple[MemberFaceHole, ...]
    face_dimensions_mm: tuple[float, float, float]
    face: str
    datum_end: str
    unresolved_notes: tuple[str, ...]
    source_citation: str


def _face_geometry(group: MemberHoleGroup, width: float, length: float, thickness: float):
    """(face_selector, other_leg_selector, axis, face dims, member z, face y) helpers."""
    along_face = tuple(
        along if group.datum_end == DATUM_START else length - along
        for along, _across in group.centres)
    # `along_face` is the physical low-edge coordinate (z from the member START) used
    # by the face plate and the drawing. The reviewed `along` is measured from the
    # selected datum; the datum only maps it to this physical coordinate.
    if group.face == FACE_OUTER_HORIZONTAL:
        return (
            "<Y", "<X", cq.Vector(0, 1, 0),
            (width, length, thickness), along_face, along_face,
        )
    if group.face == FACE_OUTER_VERTICAL:
        return (
            "<X", "<Y", cq.Vector(1, 0, 0),
            (width, length, thickness), along_face, along_face,
        )
    raise GeometryValidationError(
        f"member {group.member_mark!r}: face {group.face!r} has no supported EA face frame")


def _measure_face(face, group: MemberHoleGroup):
    measured: list[MemberFaceHole] = []
    for wire in face.innerWires():
        edges = [edge for edge in wire.Edges() if edge.geomType() == "CIRCLE"]
        if len(edges) != 1:
            raise GeometryValidationError(
                f"member {group.member_mark!r}: a hole void on the selected face is not a "
                "single circle; the geometry is not drawn/measured as a hole")
        radius = edges[0].Length() / (2 * math.pi)
        cx, cy, cz = wire.Center().toTuple()
        # The face's physical frame: across_leg across the width, member z along the
        # length from the START. The reviewed datum has already mapped the input to z.
        face_x = cx if group.face == FACE_OUTER_HORIZONTAL else cy
        face_y = cz
        measured.append(MemberFaceHole(
            face_x_mm=round(float(face_x), 6),
            face_y_mm=round(float(face_y), 6),
            diameter_mm=round(radius * 2.0, 6),
        ))
    return tuple(sorted(measured, key=lambda hole: (hole.face_x_mm, hole.face_y_mm)))


def cut_member_face_holes_on_solid(
        solid, validated_member, quantity: int,
        group: MemberHoleGroup) -> MemberFaceHoleResult:
    """Cut the reviewed holes into an EXISTING local EA member solid.

    This is the one shared geometry operation: `generate_geometry()` supplies the
    member's own local solid, and the returned cut solid is the member that enters
    placement/assembly and the component-detail drawing. The function never rebuilds
    the member independently.
    """
    if not isinstance(group, MemberHoleGroup):
        raise TypeError(
            "group must be a MemberHoleGroup (got "
            f"{type(group).__name__}); arbitrary mappings are never converted")
    group.bind(validated_member, quantity)

    properties = validated_member.section_properties or {}
    width = float(properties["width"])
    thickness = float(properties["thickness"])
    length = float(validated_member.length_mm)
    if sections.cad_family_for(properties.get("family")) != "EA":
        raise GeometryValidationError(
            f"member {group.member_mark!r}: only EA profiles are supported for member-face holes")

    face_selector, other_selector, axis, face_dims, member_z, along_face = \
        _face_geometry(group, width, length, thickness)

    member_solid = solid.val() if hasattr(solid, "val") else solid

    radius = group.diameter_mm / 2.0
    cut_height = thickness + 2.0 * _CUT_MARGIN_MM
    for (_along, across), z in zip(group.centres, member_z):
        start = cq.Vector(
            (across if group.face == FACE_OUTER_HORIZONTAL else -_CUT_MARGIN_MM),
            (_CUT_MARGIN_MM * -1.0 if group.face == FACE_OUTER_HORIZONTAL else across),
            z,
        )
        cutter = cq.Solid.makeCylinder(
            radius, cut_height, pnt=start, dir=axis)
        member_solid = member_solid.cut(cutter)
    member_wp = cq.Workplane(obj=member_solid)

    # The selected face is measured from the actual cut member.
    selected_face = member_wp.faces(face_selector).val()
    measured = _measure_face(selected_face, group)
    if len(measured) != group.hole_count:
        raise GeometryValidationError(
            f"member {group.member_mark!r}: the cut member's selected face carries "
            f"{len(measured)} hole(s), not the reviewed {group.hole_count}")
    for hole in measured:
        if not math.isclose(hole.diameter_mm, group.diameter_mm,
                            rel_tol=0.0, abs_tol=_TOLERANCE_MM):
            raise GeometryValidationError(
                f"member {group.member_mark!r}: a measured hole diameter "
                f"{hole.diameter_mm:g} mm does not match the reviewed "
                f"{group.diameter_mm:g} mm")

    # The other leg must remain unperforated.
    other_face = member_wp.faces(other_selector).val()
    if other_face.innerWires():
        raise GeometryValidationError(
            f"member {group.member_mark!r}: the other leg is perforated; the reviewed "
            "single-leg hole zone is violated")

    # EA profile and length unchanged: the cut must not change the member's bounds.
    bounds = member_solid.BoundingBox()
    expected = (width, width, length)
    actual = (bounds.xlen, bounds.ylen, bounds.zlen)
    if any(not math.isclose(a, e, rel_tol=0.0, abs_tol=1e-6)
           for a, e in zip(actual, expected)):
        raise GeometryValidationError(
            f"member {group.member_mark!r}: the cut changed the EA profile/length "
            f"(bounds {actual!r}, expected {expected!r})")

    # The flat face plate is the drawing/measurement representation of the selected
    # face. Its holes are the same reviewed centres, mapped (across -> x, along -> y).
    face_plate = connection_geometry.build_plate_with_hole_centres(
        {"width": width, "height": length, "thickness": thickness},
        [
            {"x": across, "y": y, "diameter": group.diameter_mm}
            for (_along, across), y in zip(group.centres, along_face)
        ],
        group.member_mark,
    )
    canonical = sorted(
        (across, y) for (_along, across), y in zip(group.centres, along_face))
    measured_face_plate = connection_geometry._ordered_plate_hole_records(
        cq.Workplane(obj=face_plate), canonical)
    if len(measured_face_plate) != group.hole_count:
        raise GeometryValidationError(
            f"member {group.member_mark!r}: the face plate carries the wrong hole count")
    plate_measured = tuple(sorted(
        (MemberFaceHole(
            face_x_mm=round(float(x), 6), face_y_mm=round(float(y), 6),
            diameter_mm=round(float(diameter), 6))
         for x, y, _z, diameter in measured_face_plate),
        key=lambda hole: (hole.face_x_mm, hole.face_y_mm)))
    for member_hole, plate_hole in zip(measured, plate_measured):
        if not (math.isclose(member_hole.face_x_mm, plate_hole.face_x_mm,
                             rel_tol=0.0, abs_tol=_TOLERANCE_MM)
                and math.isclose(member_hole.face_y_mm, plate_hole.face_y_mm,
                                 rel_tol=0.0, abs_tol=_TOLERANCE_MM)
                and math.isclose(member_hole.diameter_mm, plate_hole.diameter_mm,
                                 rel_tol=0.0, abs_tol=_TOLERANCE_MM)):
            raise GeometryValidationError(
                f"member {group.member_mark!r}: the measured member face and face plate "
                "disagree on a hole centre/diameter")

    return MemberFaceHoleResult(
        member_solid=member_wp,
        face_plate_solid=face_plate,
        measured_holes=measured,
        face_dimensions_mm=(width, length, thickness),
        face=group.face,
        datum_end=group.datum_end,
        unresolved_notes=group.unresolved_notes,
        source_citation=group.source_citation,
    )


def cut_member_face_holes(validated_member, quantity: int,
                          group: MemberHoleGroup) -> MemberFaceHoleResult:
    """Rebuild one bare local EA member and cut the reviewed holes.

    This convenience entry is for direct geometry tests and callers that already hold
    a validated member. The WORKFLOW path uses `cut_member_face_holes_on_solid()` from
    `generate_geometry()`, so the assembly and the detail share one cut solid.
    """
    properties = validated_member.section_properties or {}
    length = float(validated_member.length_mm)
    member_wp = sections.PROFILE_BUILDERS["EA"](properties, group.member_mark) \
        .extrude(length)
    return cut_member_face_holes_on_solid(member_wp, validated_member, quantity, group)
