"""Draft bolt schedule, weld schedule and plate cutting list (A3 landscape).

Opt-in builders and a renderer for the connection-side schedules of a package.  They read only
what the package records and never invent a value:

* a value the package holds is shown as it is (status ``FACT``); a value it does not hold is
  ``NOT ESTABLISHED``;
* a bolt hole diameter the drawings do not print is shown only when the caller passes a
  :class:`PracticeProfile` that enables rule R1, and then flagged ``ASSUMED R1``;
* bolt quantities are PER DETAIL, as the detail shows them.  The number of times each detail
  occurs on the job is not established, so no job total is ever computed;
* plate mass is derived only when thickness, width and length are all held;
* the sheets carry the NOT FOR FABRICATION banner: nothing here is a cut list a shop could
  cut from.

Rows are plain dictionaries so the renderer depends on no engine.
"""
from __future__ import annotations

import datetime
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from app.cad_engine.detailer_practice import (
    STATUS_ASSUMED,
    PracticeProfile,
    R4_ASSUMED_GRADE,
    assume_bolt_grade,
    assume_hole_diameter,
    assume_weld_size,
    bolt_specification_note,
    standard_hole_diameter_mm,
)
from app.cad_engine.weld_symbols import symbol_refusals, weld_facts
from app.cad_engine.shop_part_sheet import (
    BANNER_INCOMPLETE,
    _Canvas,
    _table,
    plate_mass_kg,
)
from app.drawing_generator.sheet_layout import SheetMetadata, draw_notes_area, draw_sheet_frame

__all__ = [
    "ROWS_PER_PAGE",
    "build_bolt_rows",
    "build_weld_rows",
    "build_plate_rows",
    "render_connection_schedules",
    "plate_list_totals",
    "STATUS_PLATE_COMPLETE",
    "STATUS_PLATE_INCOMPLETE",
]

ROWS_PER_PAGE = 30
NOT_ESTABLISHED = "NOT ESTABLISHED"
NO_WELD_RECORD = "NO WELD RECORD"
STATUS_PLATE_COMPLETE = "OUTLINE, GRADE AND QUANTITY HELD"
STATUS_PLATE_INCOMPLETE = "INCOMPLETE"
PLATE_OUTLINE_NOT_ESTABLISHED = "PLATE OUTLINE NOT ESTABLISHED — EVIDENCE INCOMPLETE"


def _num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _detail(connection: Any) -> str:
    return _text(getattr(connection, "detail_reference", None)) or "NOT STATED"


def build_bolt_rows(package: Any, practice: PracticeProfile | None = None) -> list[dict[str, Any]]:
    """One row per bolt group of every connection, in connection order."""
    rows: list[dict[str, Any]] = []
    for connection in package.connections:
        for bolt in connection.bolts or ():
            size, grade, qty = _text(bolt.get("size")), _text(bolt.get("grade")), bolt.get("quantity")
            hole_text, hole_status, remark = NOT_ESTABLISHED, "NOT_ESTABLISHED", []
            assumed = assume_hole_diameter(
                bolt_size=size, printed_diameter_mm=None, conflicted_fields=(), profile=practice)
            if assumed is not None:
                hole_text, hole_status = f"{assumed.value:g} (ASSUMED {assumed.rule_id})", STATUS_ASSUMED
            grade_text, grade_status = grade or NOT_ESTABLISHED, "NOT_ESTABLISHED" if not grade else "FACT"
            assumed_grade = assume_bolt_grade(
                printed_grade=grade, conflicted_fields=tuple(connection.unresolved_fields or ()),
                profile=practice)
            if assumed_grade is not None:
                grade_text = f"8.8/S (ASSUMED {assumed_grade.rule_id})"
                grade_status = STATUS_ASSUMED
            spec = bolt_specification_note(
                grade=grade if grade else (R4_ASSUMED_GRADE if assumed_grade is not None else None),
                profile=practice)
            if spec is not None:
                remark.append(f"{spec.basis} (R3)")
            if size and standard_hole_diameter_mm(size) is None:
                remark.append(f"{size} IS NOT IN THE STANDARD HOLE TABLE: CHECK THE SIZE AGAINST THE DETAIL")
            length_mm = bolt.get("length_mm")
            if _num(length_mm):
                length_text, length_status = f"{length_mm:g}", "PRINTED"
            else:
                length_text, length_status = NOT_ESTABLISHED, "NOT_ESTABLISHED"
                remark.append("BOLT LENGTH NOT ESTABLISHED")
            bolt_parts = bolt.get("part_ids")
            if isinstance(bolt_parts, (list, tuple)) and bolt_parts and all(
                    _text(item) for item in bolt_parts):
                association = "PER BOLT GROUP: " + ", ".join(bolt_parts)
            else:
                association = "CONNECTION-LEVEL ONLY"
                remark.append("BOLT-TO-PART ASSOCIATION NOT ESTABLISHED")
            rows.append({
                "connection_id": connection.connection_id,
                "detail": _detail(connection),
                "type": _text(connection.connection_type) or NOT_ESTABLISHED,
                "parts": ", ".join(connection.part_ids or ()) or "—",
                "size": size or NOT_ESTABLISHED,
                "grade": grade_text, "grade_status": grade_status,
                "qty_per_detail": int(qty) if _num(qty) else None,
                "hole": hole_text, "hole_status": hole_status,
                "length": length_text, "length_status": length_status,
                "association": association,
                "remarks": "; ".join(remark),
            })
    return rows


def build_weld_rows(
    package: Any, practice: PracticeProfile | None = None, *, include_missing: bool = False,
) -> list[dict[str, Any]]:
    """One row per weld record of every connection (R2 fills an unprinted fillet size).

    ``length``, ``location`` and ``side`` are shown only where the record prints them.  With
    ``include_missing`` a connection with no weld record gets one NO WELD RECORD row (that
    states the record is absent, not that no weld is required).
    """
    rows: list[dict[str, Any]] = []
    for connection in package.connections:
        if include_missing and not (connection.welds or ()):
            rows.append({
                "connection_id": connection.connection_id,
                "detail": _detail(connection),
                "type": NO_WELD_RECORD,
                "size": NOT_ESTABLISHED, "size_status": "NOT_ESTABLISHED",
                "length": NOT_ESTABLISHED,
                "location": NOT_ESTABLISHED, "side": NOT_ESTABLISHED,
                "symbol": "NO SYMBOL: NO WELD RECORD",
                "remarks": "NO WELD RECORD IN THE PACKAGE FOR THIS CONNECTION; THIS DOES NOT "
                           "STATE THAT NO WELD IS REQUIRED",
            })
        for weld in connection.welds or ():
            facts = weld_facts(weld)
            size = weld.get("size_mm")
            size_text, size_status = (f"{size:g}", "FACT") if _num(size) else (NOT_ESTABLISHED, "NOT_ESTABLISHED")
            remarks = "" if _num(size) else "SIZE NOT PRINTED IN THE PACKAGE RECORD"
            assumed = assume_weld_size(
                weld_type=weld.get("type"), printed_size_mm=size,
                conflicted_fields=tuple(connection.unresolved_fields or ()), profile=practice)
            if assumed is not None:
                size_text, size_status = f"{assumed.value:g} (ASSUMED {assumed.rule_id})", STATUS_ASSUMED
                remarks = "6 MM CONTINUOUS FILLET PER S001 STEELWORK NOTE 4"
            refusals = symbol_refusals(facts)
            symbol = ("SYMBOL POSSIBLE" if not refusals
                      else "SYMBOL NOT DRAWN: " + "; ".join(refusals))
            if refusals:
                remarks = f"{remarks}; {symbol}" if remarks else symbol
            rows.append({
                "connection_id": connection.connection_id,
                "detail": _detail(connection),
                "type": _text(weld.get("type")) or NOT_ESTABLISHED,
                "size": size_text, "size_status": size_status,
                "length": f"{facts.length_mm:g}" if facts.length_mm else NOT_ESTABLISHED,
                "location": facts.location or NOT_ESTABLISHED,
                "side": facts.side or NOT_ESTABLISHED,
                "symbol": symbol,
                "remarks": remarks,
            })
    return rows


def build_plate_rows(package: Any) -> list[dict[str, Any]]:
    """One row per part (plate, cleat, base plate) of the package."""
    rows: list[dict[str, Any]] = []
    for part in package.parts:
        t, w, l = part.outline_thickness_mm, part.outline_width_mm, part.outline_length_mm
        mass = f"{plate_mass_kg(l, w, t):.2f}" if _num(t) and _num(w) and _num(l) else None
        missing = tuple(
            name for name, held in (
                ("LENGTH", _num(l)), ("WIDTH", _num(w)), ("THICKNESS", _num(t)),
                ("GRADE", _text(part.material_grade) is not None),
                ("QUANTITY", _num(part.quantity)))
            if not held)
        conflicted = tuple(
            str(name) for name in (getattr(part, "conflicted_fields", None) or ()))
        rows.append({
            "part_id": part.part_id,
            "type": _text(part.plate_type) or _text(part.kind) or NOT_ESTABLISHED,
            "detail": _text(part.detail_reference) or "NOT STATED",
            "thickness": f"{t:g}" if _num(t) else NOT_ESTABLISHED,
            "width": f"{w:g}" if _num(w) else NOT_ESTABLISHED,
            "length": f"{l:g}" if _num(l) else NOT_ESTABLISHED,
            "grade": _text(part.material_grade) or NOT_ESTABLISHED,
            "quantity": part.quantity if _num(part.quantity) else None,
            "mass_kg": mass,
            "missing": missing,
            "conflicted": conflicted,
            "status": STATUS_PLATE_INCOMPLETE if missing or conflicted
            else STATUS_PLATE_COMPLETE,
        })
    return rows


# ----------------------------------------------------------------------------- rendering
_PLATE_W = (24, 30, 22, 26, 26, 26, 28, 14, 26, 166)
_PLATE_H = ("PART", "TYPE", "DETAIL", "T (MM)", "W (MM)", "L (MM)", "GRADE", "QTY",
            "MASS EACH (KG)", "REMARKS")
_HOLE_W = (24, 22, 14, 30, 30, 62, 26, 26, 52, 102)
_HOLE_H = ("PART", "DETAIL", "COUNT", "DIA (MM)", "STATUS", "CENTRES (X, Y)",
           "EDGE L (S | E)", "EDGE W (S | E)", "SOURCE", "REMARKS")
_BOLT_W = (22, 22, 36, 36, 26, 26, 26, 30, 28, 136)
_BOLT_H = ("CONNECTION", "DETAIL", "TYPE", "PARTS", "SIZE", "GRADE", "QTY / DETAIL",
           "HOLE DIA (MM)", "JOB TOTAL", "REMARKS")
_WELD_W = (24, 24, 40, 28, 28, 52, 168)
_WELD_H = ("CONNECTION", "DETAIL", "TYPE", "SIZE (MM)", "LENGTH", "LOCATION / SIDE", "REMARKS")


def plate_list_totals(plate_rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Pieces and mass for the whole plate list, but ONLY when every row is complete.

    A row counts only when its status says the outline, grade and quantity are held and nothing conflicts,
    its quantity is a positive whole number and its mass (each) is a positive number.  One incomplete row
    withholds both totals: a partial sum would read as the job's plate quantity.  Bolt and weld schedules
    have no totals here: how often a detail occurs on the job is not established.
    """
    incomplete = 0
    pieces, mass = 0, 0.0
    for row in plate_rows:
        qty = row.get("quantity")
        try:
            each = float(row.get("mass_kg"))
        except (TypeError, ValueError):
            each = 0.0
        good = (row.get("status") == STATUS_PLATE_COMPLETE and isinstance(qty, int)
                and not isinstance(qty, bool) and qty > 0 and each > 0 and each == each
                and each != float("inf"))
        if good:
            pieces += qty
            mass += qty * each
        else:
            incomplete += 1
    complete = bool(plate_rows) and incomplete == 0
    return {"rows": len(plate_rows), "incomplete_rows": incomplete,
            "pieces": pieces if complete else None, "mass_kg": round(mass, 2) if complete else None}


def _plate_cells(row: Mapping[str, Any]) -> tuple[str, ...]:
    remarks = []
    missing = tuple(row.get("missing") or ())
    outline_missing = [name for name in missing if name in ("LENGTH", "WIDTH", "THICKNESS")]
    if outline_missing:
        remarks.append(
            f"{PLATE_OUTLINE_NOT_ESTABLISHED} ({', '.join(outline_missing)})")
    for name in ("GRADE", "QUANTITY"):
        if name in missing:
            remarks.append(f"{name} NOT ESTABLISHED")
    for name in row.get("conflicted") or ():
        remarks.append(f"CONFLICTING EVIDENCE: {name}")
    if row["mass_kg"] is None:
        remarks.append("MASS NOT DERIVED: A DIMENSION IS NOT ESTABLISHED")
    return (row["part_id"], row["type"], row["detail"], row["thickness"], row["width"],
            row["length"], row["grade"], "—" if row["quantity"] is None else str(row["quantity"]),
            row["mass_kg"] or "—", "; ".join(remarks))


def _hole_cells(row: Mapping[str, Any]) -> tuple[str, ...]:
    remarks = list(row.get("reasons") or ())
    if row.get("diameter_basis") == STATUS_ASSUMED:
        remarks.append("DIAMETER ASSUMED; HOLE COUNT AND POSITIONS ARE NOT ESTABLISHED BY IT")
    source = row.get("basis", "")
    if row.get("confirmation") not in (None, "—"):
        source = f"{source}; {row['confirmation']}"
    return (row["part_id"], row["detail"], row["count"], row["diameter"], row["status"],
            row["centres_text"], row["edge_length"], row["edge_width"], source,
            "; ".join(remarks))


def _bolt_cells(row: Mapping[str, Any]) -> tuple[str, ...]:
    qty = row["qty_per_detail"]
    return (row["connection_id"], row["detail"], row["type"], row["parts"], row["size"],
            row["grade"], "NOT ESTABLISHED" if qty is None else str(qty), row["hole"],
            "NOT ESTABLISHED", row["remarks"])


def _weld_cells(row: Mapping[str, Any]) -> tuple[str, ...]:
    location = row.get("location", NOT_ESTABLISHED)
    side = row.get("side", NOT_ESTABLISHED)
    return (row["connection_id"], row["detail"], row["type"], row["size"], row["length"],
            f"{location} / {side}", row["remarks"])


def _totals_note(plate_rows: Sequence[Mapping[str, Any]]) -> str:
    t = plate_list_totals(plate_rows)
    plates = (f"PLATE LIST TOTAL: {t['pieces']} PIECES, {t['mass_kg']:g} KG (EVERY ROW COMPLETE)"
              if t["pieces"] is not None else
              f"NO PLATE TOTAL: {t['incomplete_rows']} OF {t['rows']} ROWS ARE INCOMPLETE")
    return plates + ".  NO BOLT OR WELD TOTAL IS GIVEN: HOW OFTEN EACH DETAIL OCCURS IS NOT ESTABLISHED."


def render_connection_schedules(
    path: str | Path, *, bolt_rows: Sequence[Mapping[str, Any]],
    weld_rows: Sequence[Mapping[str, Any]], plate_rows: Sequence[Mapping[str, Any]],
    package_id: str, project_id: str, issue_date: datetime.date,
    hole_rows: Sequence[Mapping[str, Any]] = (),
    drawing_number: str = "SS-SCH-C-001", revision: str = "A", notes: Sequence[str] = (),
    totals: bool = False,
) -> Path:
    """Render the plate list, bolt schedule and weld schedule, paginated per table."""
    if not (bolt_rows or weld_rows or plate_rows or hole_rows):
        raise ValueError("nothing to schedule")
    blocks = [
        ("PLATE CUTTING LIST (PARTS)", _PLATE_W, _PLATE_H, [_plate_cells(r) for r in plate_rows]),
        ("BOLT SCHEDULE (QUANTITIES PER DETAIL)", _BOLT_W, _BOLT_H,
         [_bolt_cells(r) for r in bolt_rows]),
        ("WELD SCHEDULE", _WELD_W, _WELD_H, [_weld_cells(r) for r in weld_rows]),
        ("PLATE HOLE SCHEDULE", _HOLE_W, _HOLE_H, [_hole_cells(r) for r in hole_rows]),
    ]
    pages: list[tuple[str, tuple, tuple, list]] = []
    for title, widths, headers, rows in blocks:
        if not rows:
            continue
        chunks = [rows[i:i + ROWS_PER_PAGE] for i in range(0, len(rows), ROWS_PER_PAGE)]
        for number, chunk in enumerate(chunks, start=1):
            suffix = f" ({number} OF {len(chunks)})" if len(chunks) > 1 else ""
            pages.append((title + suffix, widths, headers, chunk))
    cv = _Canvas(path)
    cv.c.setTitle("SteelSpec draft connection schedules")
    for index, (title, widths, headers, chunk) in enumerate(pages, start=1):
        metadata = SheetMetadata(
            project_name=project_id,
            package_id=package_id,
            drawing_number=str(drawing_number),
            drawing_title=title,
            revision=str(revision),
            date=issue_date.isoformat(),
            scale="NTS",
            units="mm",
            status=BANNER_INCOMPLETE,
            drawn_by="STEELSPEC",
            checked_by="NOT CHECKED",
            approval="NOT APPROVED — ENGINEER APPROVAL REQUIRED",
            sheet_number=index,
            sheet_count=len(pages),
            sheet_class="SCHEDULE",
            source="CONNECTION RECORD",
        )
        zones = draw_sheet_frame(cv, metadata, title="CONNECTION SCHEDULES (DRAFT)")
        table_bottom = max(zones.notes[3] + 4.0, zones.title_block[3] + 10.0)
        _table(cv, 14, zones.tables[3], widths, headers, chunk, title=f"{title} — {project_id}",
               size=5.6, line_mm=2.6, bottom=table_bottom)
        schedule_notes = [
            "ALL DIMENSIONS IN MILLIMETRES.  A VALUE IS SHOWN ONLY WHERE THE PACKAGE HOLDS IT; "
            "OTHERWISE NOT ESTABLISHED.",
            "BOLT QUANTITIES ARE PER DETAIL AS SHOWN.  HOW MANY TIMES EACH DETAIL OCCURS ON THE "
            "JOB IS NOT ESTABLISHED, SO NO JOB TOTAL IS GIVEN.",
            "A HOLE DIAMETER MARKED ASSUMED R1 IS THE STANDARD HOLE FOR THE BOLT SIZE; A GRADE MARKED "
            "ASSUMED R4 IS 8.8/S WHERE NONE IS PRINTED: CONFIRM BOTH AT ENGINEER APPROVAL.",
            "A WELD SIZE MARKED ASSUMED R2 IS THE S001 DEFAULT 6 MM CONTINUOUS FILLET WHERE A FILLET WELD "
            "PRINTS NO SIZE; R3 DESCRIBES 8.8 BOLTS AS HIGH-STRENGTH TO AS 1252: CONFIRM AT ENGINEER APPROVAL.",
            *(("PLATE HOLES ARE PLACED ONLY FROM A SOURCE DETAIL WHOSE CHAINS CLOSE ON THE PLATE.  "
               "EDGE DISTANCES ARE CENTRE TO EDGE, FROM THE PRINTED CHAIN: S | E = FROM THE START "
               "EDGE | TO THE END EDGE.  NO HOLE IS MADE FROM A BOLT SIZE OR COUNT.",)
              if hole_rows else ()),
            *((_totals_note(plate_rows),) if totals and plate_rows else ()),
            f"PACKAGE {package_id}.  FABRICATION MARKS ARE NOT ASSIGNED.",
            *notes,
        ]
        draw_notes_area(cv, schedule_notes, zones.notes)
        if index < len(pages):
            cv.c.showPage()
    cv.save()
    return Path(path)
