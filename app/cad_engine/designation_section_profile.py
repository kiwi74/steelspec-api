"""M15 — SECTION PROFILE GEOMETRY FROM AN EXPLICIT DESIGNATION.

WHY THIS EXISTS
===============
The reference section catalogue answers some designations (for example 200PFC) but not
others (75x5 SHS, 89x6 SHS, 250x250x8 SHS, 200x100x5 RHJ). Those designations state their
own dimensions: a square hollow section `75x5 SHS` is 75 mm square with a 5 mm wall; a
rectangular section `200x100x5` is 200 mm deep, 100 mm wide with a 5 mm wall. The drawing
engine can therefore build a profile without inventing a dimension and without needing a
supplier catalogue row.

WHAT IT REFUSES
===============
It does not parse UB/UC/PFC weight designations into flange/web geometry, because those
designations state only a nominal depth and mass, not flange width or thickness. It does not
parse timber SG8 or concrete designations. An unrecognised designation returns no profile.

The returned profile is a DERIVED geometry, not a fabrication dimension. The member's
section identity, length, quantity and grade remain separate facts.
"""
from __future__ import annotations

import re
from typing import Any

__all__ = [
    "DESIGNATION_PROFILE_SCHEMA",
    "DesignationProfile",
    "profile_from_designation",
]

DESIGNATION_PROFILE_SCHEMA = "steelspec-designation-section-profile-1"

_NUMBER = r"\d+(?:\.\d+)?"
_SHS = re.compile(rf"^({_NUMBER})\s*X\s*({_NUMBER})\s*SHS$")
_SHS3 = re.compile(
    rf"^({_NUMBER})\s*X\s*({_NUMBER})\s*X\s*({_NUMBER})\s*SHS$")
_RHS = re.compile(
    rf"^({_NUMBER})\s*X\s*({_NUMBER})\s*X\s*({_NUMBER})\s*(RHS|RHJ)$")
_EA = re.compile(rf"^({_NUMBER})\s*X\s*({_NUMBER})\s*EA$")
_FLAT = re.compile(rf"^({_NUMBER})\s*X\s*({_NUMBER})\s*(FL|PL)$")


class DesignationProfile:
    """A profile derived solely from the dimensions printed in the designation."""

    def __init__(
        self,
        *,
        profile: dict[str, Any],
        family: str,
        basis: str,
        explicit_dimensions: tuple[float, ...],
    ) -> None:
        self.profile = profile
        self.family = family
        self.basis = basis
        self.explicit_dimensions = explicit_dimensions

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": DESIGNATION_PROFILE_SCHEMA,
            "profile": dict(self.profile),
            "family": self.family,
            "basis": self.basis,
            "explicit_dimensions": list(self.explicit_dimensions),
        }


def _positive(value: str) -> bool:
    try:
        return float(value) > 0
    except ValueError:
        return False


def profile_from_designation(
    section: str | None,
) -> tuple[dict[str, Any] | None, str | None]:
    """Return (profile, family) for an explicitly dimensioned designation.

    The profile is a TUBE/ANGLE/FLAT shape with dimensions taken verbatim from the
    designation. No UB/UC/PFC geometry is invented.
    """
    if not isinstance(section, str):
        return None, None
    text = re.sub(r"\s+", " ", section.strip().upper())
    if not text:
        return None, None

    match = _SHS.match(text)
    if match and all(_positive(item) for item in match.groups()):
        side, wall = float(match.group(1)), float(match.group(2))
        return {
            "shape": "TUBE",
            "family": "SHS",
            "depth": side,
            "width": side,
            "wall_thickness": wall,
            "_basis": (
                f"explicit SHS designation {text}: {side:g} mm square, "
                f"{wall:g} mm wall"),
        }, "SHS"

    match = _SHS3.match(text)
    if match and all(_positive(item) for item in match.groups()):
        depth, width, wall = (
            float(match.group(1)), float(match.group(2)), float(match.group(3)))
        return {
            "shape": "TUBE",
            "family": "SHS",
            "depth": depth,
            "width": width,
            "wall_thickness": wall,
            "_basis": (
                f"explicit SHS designation {text}: {depth:g} x {width:g} mm, "
                f"{wall:g} mm wall"),
        }, "SHS"

    match = _RHS.match(text)
    if match and all(_positive(item) for item in match.groups()[:3]):
        depth, width, wall = (
            float(match.group(1)), float(match.group(2)), float(match.group(3)))
        suffix = match.group(4)
        return {
            "shape": "TUBE",
            "family": "RHS",
            "depth": depth,
            "width": width,
            "wall_thickness": wall,
            "_basis": (
                f"explicit rectangular designation {text}: {depth:g} x {width:g} mm, "
                f"{wall:g} mm wall; suffix {suffix} preserved"),
        }, "RHS"

    match = _EA.match(text)
    if match and all(_positive(item) for item in match.groups()):
        leg, thickness = float(match.group(1)), float(match.group(2))
        return {
            "shape": "ANGLE",
            "family": "EA",
            "depth": leg,
            "width": leg,
            "thickness": thickness,
            "_basis": (
                f"explicit equal-angle designation {text}: {leg:g} mm legs, "
                f"{thickness:g} mm thickness"),
        }, "EA"

    match = _FLAT.match(text)
    if match and all(_positive(item) for item in match.groups()):
        width, thickness = float(match.group(1)), float(match.group(2))
        return {
            "shape": "FLAT",
            "family": "FL",
            "width": width,
            "thickness": thickness,
            "_basis": (
                f"explicit flat designation {text}: {width:g} mm wide, "
                f"{thickness:g} mm thick"),
        }, "FL"

    return None, None
