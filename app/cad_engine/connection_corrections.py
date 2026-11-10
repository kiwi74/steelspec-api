"""Corrections to connection rows from a re-reading of the printed detail, kept as a separate, auditable overlay.

The connection rows (bolts, welds, plates) are read from the design details.  When a later, closer reading of the
printed detail shows a row is wrong or incomplete, the row is NOT edited in place: a correction is written to a
corrections file and applied here, so the original value, the new value, the reason, the source and who read it all
stay on record and print on the sheets.

A corrections file is ``{"corrections": [...]}``.  Each correction is one of:

* ``{"action": "update", "table": "bolt_rows", "id": "SS-CX-0017", "set": {...}, "reason", "source", "read_by", "read_on"}``
  (the id is the row's ``connection_id``, or ``part_id`` for ``plate_rows``);
* ``{"action": "add", "table": "plate_rows", "row": {...}, "reason", "source", "read_by", "read_on"}``.

Rules:

* a correction with no reason, source, reader or date is refused;
* an update whose target row does not exist, or matches more than one row, is refused (nothing is guessed);
* an added row whose id already exists is refused;
* every changed or added row gains ``corrected`` (the audit record, including each replaced value) and its
  ``remarks`` say RE-READ and CONFIRM.  A correction is a reading, never an engineer's approval.
"""
from __future__ import annotations

import copy
from collections.abc import Mapping, Sequence
from typing import Any

__all__ = ["TABLES", "CorrectionRefused", "apply_corrections"]

TABLES = ("bolt_rows", "weld_rows", "plate_rows")
_REQUIRED = ("reason", "source", "read_by", "read_on")


class CorrectionRefused(ValueError):
    """A correction that cannot be applied exactly as written."""


def _row_id(table: str, row: Mapping[str, Any]) -> str:
    return str(row.get("part_id") if table == "plate_rows" else row.get("connection_id"))


def _audit(item: Mapping[str, Any]) -> dict[str, Any]:
    return {key: str(item[key]) for key in _REQUIRED}


def _remark(row: dict[str, Any], audit: Mapping[str, Any], was: str = "") -> None:
    text = f"RE-READ {audit['read_on']} FROM {audit['source']}{was}; CONFIRM"
    existing = str(row.get("remarks") or "").strip()
    row["remarks"] = f"{text}. {existing}".strip() if existing else text


def apply_corrections(
    rows: Mapping[str, Sequence[Mapping[str, Any]]], corrections: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
    """``(new_rows, applied)``.  ``rows`` is never changed; ``applied`` lists what was done, for the report."""
    out = {table: [copy.deepcopy(dict(r)) for r in rows.get(table, [])] for table in TABLES}
    for key, value in rows.items():
        if key not in out:
            out[key] = copy.deepcopy(value)  # type: ignore[assignment]
    applied: list[dict[str, Any]] = []
    for index, item in enumerate(corrections):
        missing = [key for key in _REQUIRED if not str(item.get(key) or "").strip()]
        if missing:
            raise CorrectionRefused(f"correction {index} has no {', '.join(missing)}")
        table, action = item.get("table"), item.get("action")
        if table not in TABLES:
            raise CorrectionRefused(f"correction {index}: unknown table {table!r}")
        audit = _audit(item)
        if action == "update":
            target = str(item.get("id") or "")
            changes = item.get("set")
            if not target or not isinstance(changes, Mapping) or not changes:
                raise CorrectionRefused(f"correction {index}: an update needs an id and a non-empty set")
            hits = [r for r in out[table] if _row_id(table, r) == target]
            if len(hits) != 1:
                raise CorrectionRefused(f"correction {index}: {len(hits)} rows in {table} have id {target}")
            row = hits[0]
            replaced = {key: row.get(key) for key in changes}
            row.update(copy.deepcopy(dict(changes)))
            row["corrected"] = {**audit, "replaced": replaced}
            shown = ", ".join(f"{k} {v}" for k, v in replaced.items()
                              if k in ("size", "type", "thickness", "width", "length") and v not in (None, ""))
            _remark(row, audit, f" (WAS {shown})" if shown else "")
            applied.append({"action": "update", "table": table, "id": target, "replaced": replaced, **audit})
        elif action == "add":
            new = item.get("row")
            if not isinstance(new, Mapping) or _row_id(table, new) in ("", "None"):
                raise CorrectionRefused(f"correction {index}: an added row needs its id")
            new_id = _row_id(table, new)
            if any(_row_id(table, r) == new_id for r in out[table]):
                raise CorrectionRefused(f"correction {index}: {table} already has a row {new_id}")
            row = copy.deepcopy(dict(new))
            row["corrected"] = {**audit, "added": True}
            _remark(row, audit, " (ROW ADDED)")
            out[table].append(row)
            applied.append({"action": "add", "table": table, "id": new_id, **audit})
        else:
            raise CorrectionRefused(f"correction {index}: unknown action {action!r}")
    return out, applied
