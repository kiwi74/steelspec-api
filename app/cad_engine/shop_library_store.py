"""Stored shop-practice library: observed patterns, and what a named fabricator confirmed.

Two layers, kept apart on purpose:

* ``observed``: what real shop sets showed (from ``connection_library.build_library``),
  pooled across shops and jobs, each value with the jobs it was seen on.  Never a rule.
* ``shops[name].confirmed``: one value per (kind, topic) that a named fabricator confirmed
  or changed, with who and when.  Only this layer is ever returned as CONFIRMED.

``lookup`` answers a question about a shop's practice with an evidence status:
CONFIRMED (that shop's own confirmation), ASSUMED_STANDARD_PRACTICE (one observed value, a
proposal), CONFLICTED (observed values disagree: nothing is proposed) or NOT_ESTABLISHED.
It never returns an engineer-owned value: only the kinds in ``SHOP_PRACTICE_KINDS`` exist
here, and ``ingest_library`` and ``confirm`` refuse any other kind.  Confirmation needs a
person on the caller's fabricator list; a later confirmation replaces an earlier one and the
earlier one stays in the shop's history.  Observations are replaced per job on re-ingest, so
ingesting the same library twice changes nothing.
"""
from __future__ import annotations

import datetime
import json
import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

__all__ = ["SHOP_PRACTICE_KINDS", "new_store", "load_store", "save_store", "ingest_library",
           "confirm", "reject", "lookup", "confirmed_summary"]

SCHEMA = 1
SHOP_PRACTICE_KINDS = (
    "weld_size_mm", "hole_diameter_mm", "notch_radius_mm_min", "steel_grade_note",
    "marking_note", "inspection_note", "material_note", "grade_by_family",
    "hole_diameter_for_bolt_mm",
)
_NOTE_KINDS = {"marking": "marking_note", "inspection": "inspection_note",
               "material": "material_note"}
_MM = re.compile(r"(\d+(?:\.\d+)?)\s*MM", re.I)
_GRADE = re.compile(r"GRADE\s+(\S+)", re.I)
CONFIRMED, PROPOSED, CONFLICTED, NOT_ESTABLISHED = (
    "CONFIRMED", "ASSUMED_STANDARD_PRACTICE", "CONFLICTED", "NOT_ESTABLISHED")


def new_store() -> dict[str, Any]:
    return {"schema": SCHEMA, "observed": {}, "shops": {}}


def load_store(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    return json.loads(p.read_text()) if p.exists() else new_store()


def save_store(store: Mapping[str, Any], path: str | Path) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(store, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
    return p


def _check_kind(kind: str) -> None:
    if kind not in SHOP_PRACTICE_KINDS:
        raise ValueError(f"{kind!r} is not a shop-practice kind; this store never holds "
                         "engineer-owned or design values")


def _norm(value: Any) -> str:
    return f"{value:g}" if isinstance(value, float) else str(value).strip()


def _entry_id(kind: str, topic: str, value: str) -> str:
    return f"{kind}|{topic}|{value}"


def _mm(text: str) -> str | None:
    match = _MM.search(text)
    return _norm(float(match.group(1))) if match else None


def _observations(library: Mapping[str, Any]) -> Iterable[tuple[str, str, str, str, dict[str, int]]]:
    """(job, kind, topic, value, evidence) for every recordable pattern in a library."""
    for job, notes in library.get("standing_notes_by_job", {}).items():
        for category, rows in notes.items():
            for row in rows:
                text = str(row["text"]).strip()
                evidence = {"sheets": int(row["sheets"]), "of_sheets": int(row["of_sheets"])}
                if category == "weld":
                    kind, value = "weld_size_mm", _mm(text)
                elif category == "hole":
                    kind, value = "hole_diameter_mm", _mm(text)
                elif category == "notch":
                    kind, value = "notch_radius_mm_min", _mm(text)
                elif category == "grade":
                    match = _GRADE.search(text)
                    kind, value = "steel_grade_note", match.group(1) if match else None
                elif category in _NOTE_KINDS:
                    kind, value = _NOTE_KINDS[category], text.upper()
                else:
                    continue
                if value:
                    yield job, kind, "ALL", value, evidence
    for job, families in library.get("grades_by_job_and_family", {}).items():
        for family, grades in families.items():
            for grade, count in grades.items():
                yield job, "grade_by_family", family, str(grade), {"members": int(count)}


def ingest_library(store: dict[str, Any], library: Mapping[str, Any]) -> dict[str, int]:
    """Merge a ``connection_library`` JSON into ``store['observed']``.  Idempotent."""
    jobs = set(library.get("jobs", {}))
    for entry in store["observed"].values():  # re-ingest replaces each job's evidence
        for job in jobs:
            entry["jobs"].pop(job, None)
    added = 0
    for job, kind, topic, value, evidence in _observations(library):
        _check_kind(kind)
        key = _entry_id(kind, topic, value)
        entry = store["observed"].setdefault(
            key, {"kind": kind, "topic": topic, "value": value, "jobs": {}})
        entry["jobs"][job] = evidence
        added += 1
    store["observed"] = {k: v for k, v in store["observed"].items() if v["jobs"]}
    return {"observations": added, "entries": len(store["observed"])}


def _shop(store: dict[str, Any], name: str) -> dict[str, Any]:
    return store["shops"].setdefault(name, {"confirmed": {}, "rejected": [], "history": []})


def confirm(store: dict[str, Any], shop: str, kind: str, topic: str, value: Any, *,
            by: str, on: datetime.date | str, fabricators: Iterable[str],
            scope: str = "shop", note: str | None = None) -> dict[str, Any]:
    """Record that ``by`` (a named fabricator) confirmed or changed a shop's value."""
    _check_kind(kind)
    if by.strip().lower() not in {name.strip().lower() for name in fabricators}:
        raise PermissionError(f"{by!r} is not on the fabricator list: nothing recorded")
    record = {"kind": kind, "topic": topic, "value": _norm(value), "confirmed_by": by,
              "confirmed_on": on.isoformat() if isinstance(on, datetime.date) else str(on),
              "scope": scope, "note": note}
    entry = _shop(store, shop)
    key = f"{kind}|{topic}"
    if key in entry["confirmed"]:
        entry["history"].append({"superseded": entry["confirmed"][key]})
    entry["confirmed"][key] = record
    return record


def reject(store: dict[str, Any], shop: str, kind: str, topic: str, value: Any, *,
           by: str, fabricators: Iterable[str]) -> None:
    """The shop says an observed value is not its practice: it stops being proposed to it."""
    _check_kind(kind)
    if by.strip().lower() not in {name.strip().lower() for name in fabricators}:
        raise PermissionError(f"{by!r} is not on the fabricator list: nothing recorded")
    rejected = _shop(store, shop)["rejected"]
    key = _entry_id(kind, topic, _norm(value))
    if key not in rejected:
        rejected.append(key)


def lookup(store: Mapping[str, Any], shop: str, kind: str, topic: str = "ALL") -> dict[str, Any]:
    """The library's answer for one shop: status, value, and what it rests on."""
    _check_kind(kind)
    shop_entry = store["shops"].get(shop, {"confirmed": {}, "rejected": []})
    confirmed = shop_entry["confirmed"].get(f"{kind}|{topic}")
    if confirmed:
        return {"status": CONFIRMED, "value": confirmed["value"],
                "confirmed_by": confirmed["confirmed_by"],
                "confirmed_on": confirmed["confirmed_on"], "scope": confirmed["scope"]}
    seen = [e for e in store["observed"].values()
            if e["kind"] == kind and e["topic"] == topic
            and _entry_id(kind, topic, e["value"]) not in shop_entry["rejected"]]
    options = sorted(({"value": e["value"], "jobs": sorted(e["jobs"])} for e in seen),
                     key=lambda o: (-len(o["jobs"]), o["value"]))
    if not options:
        return {"status": NOT_ESTABLISHED, "value": None, "alternatives": []}
    if len(options) > 1:
        return {"status": CONFLICTED, "value": None, "alternatives": options}
    return {"status": PROPOSED, "value": options[0]["value"], "jobs": options[0]["jobs"],
            "alternatives": []}


def confirmed_summary(store: Mapping[str, Any], shop: str) -> list[dict[str, Any]]:
    return sorted(store["shops"].get(shop, {"confirmed": {}})["confirmed"].values(),
                  key=lambda r: (r["kind"], r["topic"]))
