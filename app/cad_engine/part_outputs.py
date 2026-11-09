"""Part sheet (PDF) and CNC file (DXF) for every part of a package that can have them.

A part gets both files only when its LENGTH, WIDTH and THICKNESS are established; every
other part is listed with the reason it was skipped, never silently dropped and never
filled in.  Returns a manifest the caller can print or store.
"""
from __future__ import annotations

import datetime
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from app.cad_engine.drawing_production_engine import build_part_drawing_model
from app.cad_engine.part_dxf import render_part_dxf
from app.cad_engine.shop_part_sheet import issue_status, render_shop_part_sheet

__all__ = ["write_part_outputs"]


def _safe(name: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in name)


def write_part_outputs(package: Any, out_dir: str | Path, *, practice: Any,
                       package_id: str, project_id: str,
                       issue_date: datetime.date, general_notes: Sequence[tuple[str, str]] = ()) -> dict[str, Any]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    written: list[dict[str, str]] = []
    skipped: list[dict[str, str]] = []
    for part in package.parts:
        part_id = str(part.part_id)
        try:
            model = build_part_drawing_model(package, part, practice=practice)
            stem = _safe(part_id)
            pdf = render_shop_part_sheet(model, out / f"{stem}.pdf", package_id=package_id,
                                         project_id=project_id, issue_date=issue_date,
                                         general_notes=general_notes)
            dxf = render_part_dxf(model, out / f"{stem}.dxf")
        except ValueError as exc:
            skipped.append({"part_id": part_id, "reason": str(exc)})
            continue
        written.append({"part_id": part_id, "drawing_number": str(model.drawing_number), "pdf": pdf.name,
                        "dxf": dxf.name, "status": issue_status(model),
                        "title": f"PART {part_id} (PLATE SHEET AND CNC FILE)"})
    return {"written": written, "skipped": skipped}
