"""Cross-references between the sheets of a package, from what the pipeline really knows (M2.1, T1.3).

A reference is made only where a recorded fact joins two sheets in THIS package:

* a member sheet and an assembly sheet: the assembly was built from that run's end
  (``assemblies_from_manifest``), so each names the other;
* a member sheet and the bolt list / connection schedule: the run has end bolts, which come from
  the connection rows those two sheets print;
* the run schedule names every member sheet it lists;
* an assembly sheet names the connection schedule (it is built from the connection rows) and
  its source detail, as the detail number printed on the plans;
* the connection schedule and a part sheet: a plate row names that part by ``part_id``.

Nothing is guessed from names, marks or order.  A relationship nothing records (a part sheet to
the member that carries it, for example) is left empty, never inferred.  A sheet is only ever
pointed at if it is in the package, so every reference resolves.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.shop_package_assembler import PackageSheet

__all__ = ["add_cross_references"]


def _add(table: dict[str, dict[str, list[str]]], sheet: str, kind: str, target: str) -> None:
    if not sheet or not target or sheet == target:
        return
    bucket = table.setdefault(sheet, {}).setdefault(kind, [])
    if target not in bucket:
        bucket.append(target)


def add_cross_references(
    sheets: Sequence[PackageSheet], *,
    runs: Sequence[Mapping[str, Any]],
    assemblies: Sequence[Mapping[str, Any]],
    connection_rows: Mapping[str, Any] | None,
    parts_written: Sequence[Mapping[str, Any]] = (),
    schedule_number: str = "",
    connection_schedule_number: str = "",
    bolt_list_number: str = "",
    assembly_schedule_number: str = "",
    cutting_list_number: str = "",
) -> tuple[list[PackageSheet], dict[str, Any]]:
    """Return the sheets with the references set, and a count of what was made.

    ``runs`` are the member-run manifest entries (``instance``, ``drawing_number``,
    ``end_bolts``); ``assemblies`` come from ``assemblies_from_manifest`` (``drawing_number``,
    ``number``, ``members`` with ``run``); ``parts_written`` are ``write_part_outputs`` entries.
    A sheet that already has references keeps them.
    """
    present = {s.drawing_number for s in sheets}
    member_sheet = {str(r.get("instance")): str(r.get("drawing_number"))
                    for r in runs if str(r.get("drawing_number")) in present}
    refs: dict[str, dict[str, list[str]]] = {}
    detail_of: dict[str, str] = {}

    connection_sheet = connection_schedule_number if connection_schedule_number in present else ""
    bolt_sheet = bolt_list_number if bolt_list_number in present else ""
    schedule_sheet = schedule_number if schedule_number in present else ""
    assembly_schedule_sheet = assembly_schedule_number if assembly_schedule_number in present else ""
    cutting_list_sheet = cutting_list_number if cutting_list_number in present else ""

    for asm in assemblies:
        number = str(asm.get("drawing_number"))
        if number not in present:
            continue
        detail_of[number] = f"DETAIL {asm.get('number')}"
        _add(refs, assembly_schedule_sheet, "assembly", number)
        _add(refs, number, "connection", connection_sheet)
        for member in asm.get("members") or ():
            target = member_sheet.get(str(member.get("run")))
            if target:
                _add(refs, number, "member", target)
                _add(refs, target, "assembly", number)

    for run in runs:
        target = member_sheet.get(str(run.get("instance")))
        if not target:
            continue
        if schedule_sheet:
            _add(refs, schedule_sheet, "member", target)
        if cutting_list_sheet:
            _add(refs, cutting_list_sheet, "member", target)
        if run.get("end_bolts"):
            _add(refs, target, "connection", connection_sheet)
            _add(refs, target, "connection", bolt_sheet)
            if bolt_sheet:
                _add(refs, bolt_sheet, "member", target)

    part_sheet = {str(p.get("part_id")): str(p.get("drawing_number"))
                  for p in parts_written if str(p.get("drawing_number")) in present}
    if connection_sheet:
        for row in (connection_rows or {}).get("plate_rows", []) or ():
            target = part_sheet.get(str(row.get("part_id"))) if row.get("part_id") else None
            if target:
                _add(refs, connection_sheet, "part", target)
                _add(refs, target, "connection", connection_sheet)

    out: list[PackageSheet] = []
    made = 0
    for sheet in sheets:
        mine = refs.get(sheet.drawing_number, {})
        changes: dict[str, Any] = {}
        for kind, field in (("member", "member_drawings"), ("part", "part_drawings"),
                            ("assembly", "assembly_drawings"),
                            ("connection", "connection_drawings")):
            if mine.get(kind) and not getattr(sheet, field):
                changes[field] = tuple(mine[kind])
                made += len(mine[kind])
        if sheet.drawing_number in detail_of and not sheet.source_detail:
            changes["source_detail"] = detail_of[sheet.drawing_number]
        out.append(dataclasses.replace(sheet, **changes) if changes else sheet)
    return out, {"references_made": made,
                 "sheets_with_references": sum(1 for s in out if any(
                     (s.member_drawings, s.part_drawings, s.assembly_drawings,
                      s.connection_drawings))),
                 "sheets": len(out)}
