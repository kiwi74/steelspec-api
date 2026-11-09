"""CNC-ready DXF for a flat part (plate, cleat, base plate).

Same input and same refusal rule as ``shop_part_sheet.render_shop_part_sheet``: the part
model must carry an established LENGTH, WIDTH and THICKNESS.  Geometry only: nothing is
added to the part.  Outline on layer ``CUT``, holes on ``HOLES`` (true circles at the
printed diameter), marking text on ``MARK``.  Datum (0, 0) is the detail-local datum used on
the part sheet.  While anything is still open the file carries the sheet's issue status as
text on layer ``STATUS``, with the open fields and, when no hole is established, a line saying the
file is a blank only; a cut file can not be mistaken for a released one.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import ezdxf

from app.cad_engine.shop_part_sheet import BANNER_INCOMPLETE, _dimension, issue_status, open_items

__all__ = ["render_part_dxf"]


def render_part_dxf(model: Any, path: str | Path) -> Path:
    length = _dimension(model, "LENGTH")
    width = _dimension(model, "WIDTH")
    thickness = _dimension(model, "THICKNESS")
    if not (length and width and thickness):
        raise ValueError(
            "a part DXF needs an established LENGTH, WIDTH and THICKNESS")

    doc = ezdxf.new("R2010", setup=True)
    doc.units = ezdxf.units.MM
    for name, colour in (("CUT", 7), ("HOLES", 3), ("MARK", 5), ("STATUS", 1)):
        doc.layers.add(name, color=colour)
    msp = doc.modelspace()

    msp.add_lwpolyline(
        [(0, 0), (length, 0), (length, width), (0, width)],
        close=True, dxfattribs={"layer": "CUT"})
    for x, y, diameter in tuple(model.holes):
        msp.add_circle((float(x), float(y)), float(diameter) / 2,
                       dxfattribs={"layer": "HOLES"})

    height = max(min(width / 12, 20.0), 3.0)
    status = issue_status(model)
    msp.add_text(f"{model.part_id}  {thickness:g} PL  {length:g} x {width:g}",
                 height=height, dxfattribs={"layer": "MARK"}
                 ).set_placement((0, -2.5 * height))
    if status == BANNER_INCOMPLETE:
        open_fields = [str(row[0]) for row in open_items(model)]
        lines = [status]
        if "holes" in open_fields and not tuple(model.holes):
            lines.append("NO HOLES ARE SHOWN BECAUSE HOLES ARE NOT ESTABLISHED: THIS IS A BLANK ONLY, DO NOT CUT")
        if open_fields:
            lines.append("OPEN: " + ", ".join(open_fields))
        for i, line in enumerate(lines):
            msp.add_text(line, height=height * 0.8, dxfattribs={"layer": "STATUS"}
                         ).set_placement((0, -(4.0 + 1.5 * i) * height))

    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(out)
    return out
