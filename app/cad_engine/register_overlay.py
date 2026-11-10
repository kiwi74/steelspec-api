"""Register overlay: audited additions and corrections to a member position register, kept beside it.

The register is a reading of the plans.  When a later reading adds members (columns found on another sheet) or
corrects a field (a section text that carried a caveat the drawings resolve), the register file is not edited: the
change goes in an overlay file and is applied here, so what changed, why, from which sheet, by whom and when stay
on record.

    {"set": [{"instance": "S103-B2-top", "fields": {"schedule_section": "200UB30"}, "reason", "source", "read_by", "read_on"}],
     "add": [{"entry": {...register entry...}, "reason", "source", "read_by", "read_on"}]}

Rules: every item needs reason, source, read_by and read_on; ``set`` must name an existing run and may only change
the fields in ``SETTABLE``; ``add`` must bring a new instance name.  Positions and lengths cannot be changed by
``set`` (a re-measured position is a new reading of the register itself).  Each touched entry gains ``overlay``
(the audit record) and nothing here confirms or approves anything.
"""
from __future__ import annotations

import copy
from collections.abc import Mapping
from typing import Any

__all__ = ["SETTABLE", "OverlayRefused", "apply_register_overlay"]

SETTABLE = ("schedule_section", "mark", "open_question", "notes")
_REQUIRED = ("reason", "source", "read_by", "read_on")


class OverlayRefused(ValueError):
    """An overlay item that cannot be applied exactly as written."""


def _audit(item: Mapping[str, Any], where: str) -> dict[str, str]:
    missing = [k for k in _REQUIRED if not str(item.get(k) or "").strip()]
    if missing:
        raise OverlayRefused(f"{where} has no {', '.join(missing)}")
    return {k: str(item[k]) for k in _REQUIRED}


def apply_register_overlay(
    register: Mapping[str, Any], overlay: Mapping[str, Any] | None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """``(new_register, applied)``; the register passed in is not changed."""
    reg = copy.deepcopy(dict(register))
    applied: list[dict[str, Any]] = []
    if not overlay:
        return reg, applied
    entries = reg.setdefault("entries", [])
    by_name = {str(e.get("instance")): e for e in entries}
    for index, item in enumerate(overlay.get("set", [])):
        audit = _audit(item, f"set {index}")
        name, fields = str(item.get("instance") or ""), item.get("fields")
        if name not in by_name:
            raise OverlayRefused(f"set {index}: no run {name!r} in the register")
        if not isinstance(fields, Mapping) or not fields:
            raise OverlayRefused(f"set {index}: no fields given")
        bad = [k for k in fields if k not in SETTABLE]
        if bad:
            raise OverlayRefused(f"set {index}: {', '.join(bad)} cannot be changed by an overlay")
        entry = by_name[name]
        replaced = {k: entry.get(k) for k in fields}
        entry.update(copy.deepcopy(dict(fields)))
        entry["overlay"] = {**audit, "replaced": replaced}
        applied.append({"action": "set", "instance": name, "replaced": replaced, **audit})
    for index, item in enumerate(overlay.get("add", [])):
        audit = _audit(item, f"add {index}")
        entry = item.get("entry")
        name = str(entry.get("instance") or "") if isinstance(entry, Mapping) else ""
        if not name:
            raise OverlayRefused(f"add {index}: the entry needs an instance name")
        if name in by_name:
            raise OverlayRefused(f"add {index}: the register already has a run {name!r}")
        new = copy.deepcopy(dict(entry))
        new["overlay"] = {**audit, "added": True}
        entries.append(new)
        by_name[name] = new
        applied.append({"action": "add", "instance": name, **audit})
    return reg, applied
