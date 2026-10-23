"""THE COMPONENT-PLATE SHEET'S LAYOUT — one pure function, shared by drawing and verifier.

The component sheet fits a plate into a reserved region and centres it. The generator and the
independent verifier must agree on that transform to compare the DRAWN outline with the
measured model outline; this module is the single copy of the arithmetic. It is stdlib-only:
no reportlab, no CadQuery, no file or page access.
"""
from __future__ import annotations

import math

__all__ = [
    "COMPONENT_PLATE_REGION_MM",
    "COMPONENT_MIN_SCALE",
    "component_layout",
]

#: (left, bottom, right, top) of the region reserved for the plate body, in page mm.
COMPONENT_PLATE_REGION_MM = (32.0, 120.0, 344.0, 261.0)
#: Below this scale the sheet would be illegible and is refused, never clipped.
COMPONENT_MIN_SCALE = 0.25


def component_layout(width_mm: float, height_mm: float) -> tuple[tuple[float, float], float]:
    """The `(origin_mm, scale)` that fits a plate's measured bounds into the sheet.

    The plate is centred in the reserved region. Invalid bounds and a plate that cannot fit
    legibly raise `ValueError`; the drawing wraps that in its own validation error.
    """
    width, height = float(width_mm), float(height_mm)
    for name, value in (("width", width), ("height", height)):
        if not math.isfinite(value) or value <= 0:
            raise ValueError(
                f"the component plate's measured {name} is not a positive, finite value "
                f"({value!r}); no scale is invented for it.")
    left, bottom, right, top = COMPONENT_PLATE_REGION_MM
    region_w, region_h = right - left, top - bottom
    scale = min(1.0, region_w / width, region_h / height)
    if not math.isfinite(scale) or scale < COMPONENT_MIN_SCALE:
        raise ValueError(
            f"a {width:g} x {height:g} mm plate fits the component sheet only at scale "
            f"{scale:.3f}, below the legible minimum {COMPONENT_MIN_SCALE:g}; it is refused "
            "rather than drawn clipped or overlapping.")
    origin = (
        left + (region_w - width * scale) / 2,
        bottom + (region_h - height * scale) / 2,
    )
    return origin, scale
