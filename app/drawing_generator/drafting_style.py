"""SHARED DRAFTING STYLE — the presentation tokens every drawing sheet uses.

Milestone 11. This module is deliberately PURE PRESENTATION CONFIGURATION: fonts, sizes, line
weights and drafting conventions. It carries no geometry, no engineering value and no
project-specific override. `pdf_builder` reads these tokens for every sheet it renders; the
Selby source-reference views and the component-plate detail reuse `pdf_builder`'s primitives,
so they inherit the same style.

The benchmark is the original draughtsman's sheets: a clear line-weight hierarchy, compact
bold technical lettering, filled arrowheads, boxed dimension text, a dense title block and a
structured notes/material block. These tokens encode that hierarchy without changing any
dimension, label, material value, source reference or engineering marker.
"""
from __future__ import annotations

import dataclasses


@dataclasses.dataclass(frozen=True)
class Typography:
    """Font names and sizes, in points. ReportLab's built-in fonts only — no install needed."""

    sheet_title: tuple[str, float] = ("Helvetica-Bold", 14.0)
    view_title: tuple[str, float] = ("Helvetica-Bold", 10.5)
    mark_label: tuple[str, float] = ("Helvetica-Bold", 11.0)
    dimension: tuple[str, float] = ("Helvetica", 7.2)
    info: tuple[str, float] = ("Helvetica", 6.8)
    table_label: tuple[str, float] = ("Helvetica-Bold", 5.2)
    table_value: tuple[str, float] = ("Helvetica-Bold", 8.2)
    subtitle: tuple[str, float] = ("Helvetica-Bold", 8.5)
    notes_heading: tuple[str, float] = ("Helvetica-Bold", 7.5)


@dataclasses.dataclass(frozen=True)
class LineWeights:
    """Line weights in points, from heaviest (border) to lightest (extension/centreline)."""

    object: float = 0.75          # real geometry: member/plate outline, hole circles
    border_outer: float = 1.2
    border_inner: float = 0.35
    title_block: float = 0.6
    table_rule: float = 0.3
    heavy_rule: float = 0.9
    dimension: float = 0.3
    extension: float = 0.18
    centerline: float = 0.2
    hardware: float = 0.35


@dataclasses.dataclass(frozen=True)
class DimensionStyle:
    """Dimension and leader conventions, in millimetres on the sheet."""

    arrow_length: float = 2.2
    arrow_half_width: float = 0.85
    #: Below this line length the arrowheads would collide; a perpendicular tick is used
    #: instead — the conventional short-dimension treatment.
    arrow_min_length: float = 4.0
    tick_length: float = 1.8
    ext_gap: float = 1.2
    ext_overshoot: float = 1.5
    text_offset: float = 1.4


@dataclasses.dataclass(frozen=True)
class DraftingStyle:
    type: Typography = dataclasses.field(default_factory=Typography)
    lines: LineWeights = dataclasses.field(default_factory=LineWeights)
    dimensions: DimensionStyle = dataclasses.field(default_factory=DimensionStyle)


DEFAULT_STYLE = DraftingStyle()
