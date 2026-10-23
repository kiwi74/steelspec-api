"""EXPLICIT RIGID TRANSFORM FOR PLACED MEMBER GEOMETRY.

`place_member_geometry()` transforms a member's LOCAL solid with exactly one
CadQuery operation:

    cq.Location(x, y, z, rotation_x, rotation_y, rotation_z)
    placed_solid = local_solid.moved(location)

with the rotation arguments in DEGREES and the rotation applied about the
member's own local origin before the translation. This module extracts that
SAME transform into a plain, testable record so the consistency verifier and
the assembly projection can map points/directions forward AND inverse without
re-deriving Euler angles or approximating a rotation with bounding boxes.

TRANSFORM CONVENTION (verified against the CAD library, not assumed)
====================================================================
For the library `Location` built from the placement:

    R[i][j] = trsf.Value(i + 1, j + 1)        (1-indexed OCC accessor)
    t       = trsf.TranslationPart()

    p_assembly = R * p_local + t
    p_local    = R^T * (p_assembly - t)

The `Location.inverse` object restores the local frame (verified by moving a
solid forward and back: identical volume and bounding box). A direction is
mapped by the rotation alone (`R * v`; inverse `R^T * v`).

Measured single-axis conventions (Z and X/Y axes are right-handed):
    RX +90: X->X, Y->Z, Z->-Y
    RY +90: X->-Z, Y->Y, Z->X
    RZ +90: X->Y, Y->-X, Z->Z

RIGIDITY
========
The public placement API can only build an OCC `Location`, which is rigid by
construction. This module still verifies the extracted matrix explicitly:
`R^T R = I`, `det(R) = +1`, and a finite translation. A non-rigid or
reflection transform is refused, never approximated.
"""
from __future__ import annotations

import dataclasses
import math
from typing import Any

import cadquery as cq

__all__ = [
    "RigidTransformError",
    "RigidTransformNonRigidError",
    "RigidTransform",
    "rigid_transform_from_placement",
]

_RIGIDITY_TOLERANCE = 1e-9
_PLACEMENT_FIELDS = (
    "x", "y", "z", "rotation_x", "rotation_y", "rotation_z",
)


class RigidTransformError(ValueError):
    """A placement that cannot be turned into a finite rigid transform."""


class RigidTransformNonRigidError(RigidTransformError):
    """A transform present but not rigid (non-orthonormal or a reflection)."""


def _number(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise RigidTransformError(
            f"placement field {field!r} must be a real number (got {value!r})")
    number = float(value)
    if not math.isfinite(number):
        raise RigidTransformError(
            f"placement field {field!r} must be finite (got {value!r})")
    return number


def _determinant(rotation) -> float:
    (a, b, c), (d, e, f), (g, h, i) = rotation
    return a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)


def _is_rigid(rotation, translation) -> tuple[bool, str]:
    for row in rotation:
        for value in row:
            if not math.isfinite(value):
                return False, f"rotation contains a non-finite value ({row!r})"
    for value in translation:
        if not math.isfinite(value):
            return False, f"translation contains a non-finite value ({translation!r})"
    for i in range(3):
        for j in range(3):
            dot = sum(rotation[k][i] * rotation[k][j] for k in range(3))
            expected = 1.0 if i == j else 0.0
            if abs(dot - expected) > _RIGIDITY_TOLERANCE:
                return False, (
                    f"the rotation matrix is not orthonormal (R^T R)[{i}][{j}] = "
                    f"{dot!r}, expected {expected!r}")
    determinant = _determinant(rotation)
    if abs(determinant - 1.0) > _RIGIDITY_TOLERANCE:
        return False, (
            f"the rotation determinant is {determinant!r}, not +1; a reflection is "
            "not a rigid placement")
    return True, ""


@dataclasses.dataclass(frozen=True)
class RigidTransform:
    """The exact forward/inverse rigid transform `place_member_geometry()` applied."""
    translation_mm: tuple[float, float, float]
    rotation_deg: tuple[float, float, float]
    #: Row-major 3x3 rotation: `rotation[i][j]` is `R[i][j]`.
    rotation: tuple[
        tuple[float, float, float],
        tuple[float, float, float],
        tuple[float, float, float],
    ]
    location: Any = dataclasses.field(repr=False, compare=False)
    inverse_location: Any = dataclasses.field(repr=False, compare=False)

    def forward_direction(self, vector) -> tuple[float, float, float]:
        x, y, z = (float(value) for value in vector)
        return tuple(
            self.rotation[i][0] * x + self.rotation[i][1] * y + self.rotation[i][2] * z
            for i in range(3)
        )

    def inverse_direction(self, vector) -> tuple[float, float, float]:
        x, y, z = (float(value) for value in vector)
        return tuple(
            self.rotation[0][i] * x + self.rotation[1][i] * y + self.rotation[2][i] * z
            for i in range(3)
        )

    def forward_point(self, point) -> tuple[float, float, float]:
        x, y, z = (float(value) for value in point)
        return tuple(
            self.rotation[i][0] * x + self.rotation[i][1] * y + self.rotation[i][2] * z
            + self.translation_mm[i]
            for i in range(3)
        )

    def inverse_point(self, point) -> tuple[float, float, float]:
        x, y, z = (
            float(point[i]) - self.translation_mm[i] for i in range(3))
        return tuple(
            self.rotation[0][i] * x + self.rotation[1][i] * y + self.rotation[2][i] * z
            for i in range(3)
        )


def rigid_transform_from_placement(placement) -> RigidTransform:
    """Build the exact rigid transform the placement applies, or refuse.

    The matrix is read from the SAME `cq.Location` object `place_member_geometry()`
    uses; the inverse is the library's own `Location.inverse`. Nothing here
    re-implements an Euler-angle convention.
    """
    if placement is None:
        raise RigidTransformError("no member placement was supplied")
    values = []
    for field in _PLACEMENT_FIELDS:
        if not hasattr(placement, field):
            raise RigidTransformError(
                f"the member placement has no {field!r} field; the transform is not "
                "established")
        values.append(_number(getattr(placement, field), field))
    x, y, z, rotation_x, rotation_y, rotation_z = values

    location = cq.Location(x, y, z, rotation_x, rotation_y, rotation_z)
    transformation = location.wrapped.Transformation()
    rotation = tuple(
        tuple(float(transformation.Value(row, column)) for column in (1, 2, 3))
        for row in (1, 2, 3)
    )
    translation_part = transformation.TranslationPart()
    translation = (
        float(translation_part.X()),
        float(translation_part.Y()),
        float(translation_part.Z()),
    )

    rigid, reason = _is_rigid(rotation, translation)
    if not rigid:
        raise RigidTransformNonRigidError(
            f"the member placement is not a rigid transform: {reason}")

    return RigidTransform(
        translation_mm=translation,
        rotation_deg=(rotation_x, rotation_y, rotation_z),
        rotation=rotation,
        location=location,
        inverse_location=location.inverse,
    )
