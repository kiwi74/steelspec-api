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
           "confirm", "reject", "lookup", "confirmed_summary", "standing_notes"]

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


#: (item label, kind, topic, practice rule that uses a confirmed value, or "" when shown as a note only)
_STANDING_ITEMS = (
    ("FILLET WELD SIZE (MM) WHERE NONE PRINTED", "weld_size_mm", "ALL", "R2"),
    ("HOLE DIAMETER FOR M12 BOLT (MM)", "hole_diameter_for_bolt_mm", "M12", "R1"),
    ("HOLE DIAMETER FOR M16 BOLT (MM)", "hole_diameter_for_bolt_mm", "M16", "R1"),
    ("HOLE DIAMETER FOR M20 BOLT (MM)", "hole_diameter_for_bolt_mm", "M20", "R1"),
    ("DEFAULT HOLE DIAMETER NOTE (MM)", "hole_diameter_mm", "ALL", ""),
    ("NOTCH RADIUS, MINIMUM (MM)", "notch_radius_mm_min", "ALL", ""),
    ("MARKING NOTE", "marking_note", "ALL", ""),
    ("INSPECTION NOTE", "inspection_note", "ALL", ""),
    ("MATERIAL NOTE", "material_note", "ALL", ""),
    ("STEEL GRADE NOTE", "steel_grade_note", "ALL", ""),
) + tuple((f"GRADE, {family}", "grade_by_family", family, "")
          for family in ("PLATE", "UB", "UC", "PFC", "EA", "UA", "SHS", "RHS", "CHS"))


def drawing_notes(store: Mapping[str, Any], shop: str, *, limit: int = 380) -> list[str]:
    """Short note lines for the GENERAL NOTES of every individual drawing.

    Only CONFIRMED values are printed (with who confirmed them and when); everything else is left to the front
    sheet SS-STD-001.  When nothing is confirmed the line says so, so a reader never has to guess whether the
    shop's standards were applied.  The lines are shop practice, never engineer approval.
    """
    rows = standing_notes(store, shop)
    name = shop.upper() or "THIS SHOP"
    confirmed = [r for r in rows if r["status"] == "CONFIRMED"]
    if not confirmed:
        return [f"NO SHOP STANDARDS ARE CONFIRMED FOR {name}: SEE SS-STD-001 FOR WHAT HAS BEEN SEEN ON OTHER JOBS."]
    by_who: dict[str, list[str]] = {}
    for r in confirmed:
        by_who.setdefault(r["detail"], []).append(f"{r['item']}: {r['value']}")
    lines = []
    for who, items in by_who.items():
        text = f"SHOP STANDARDS FOR {name}, CONFIRMED {who} (SHOP PRACTICE, NOT ENGINEER APPROVAL): " + "; ".join(items) + "."
        if len(text) > limit:
            text = text[:limit].rsplit(";", 1)[0] + "; MORE ON SS-STD-001."
        lines.append(text)
    rest = len(rows) - len(confirmed)
    if rest:
        lines.append(f"{rest} OTHER SHOP STANDARDS ARE NOT CONFIRMED: SEE SS-STD-001.")
    return lines


def standing_notes(store: Mapping[str, Any], shop: str) -> list[dict[str, str]]:
    """Rows for the package's shop-standing-notes sheet: what the library holds for ``shop``.

    Status is one of CONFIRMED (the shop's named fabricator confirmed it), OBSERVED (seen on real jobs,
    not confirmed by this shop), CONFLICTED (observed values disagree) or NOT_ESTABLISHED.  Only a
    CONFIRMED value is ever used by a practice rule, and only for the items that name a rule.
    """
    rows = []
    for label, kind, topic, rule in _STANDING_ITEMS:
        got = lookup(store, shop, kind, topic)
        used = rule if rule and got["status"] == CONFIRMED else ""
        if got["status"] == CONFIRMED:
            status, value = "CONFIRMED", got["value"]
            detail = f"BY {got['confirmed_by']} ON {got['confirmed_on']}"
        elif got["status"] == PROPOSED:
            status, value = "OBSERVED, NOT CONFIRMED", got["value"]
            detail = f"SEEN ON {len(got['jobs'])} JOB(S); NOT USED UNTIL {shop.upper()} CONFIRMS"
        elif got["status"] == CONFLICTED:
            status, value = "CONFLICTED", "NONE"
            detail = "JOBS DISAGREE: " + "; ".join(
                f"{a['value']} ({len(a['jobs'])} JOBS)" for a in got["alternatives"])
        else:
            status, value, detail = "NOT ESTABLISHED", "NONE", "NOT SEEN ON ANY JOB READ"
        rows.append({"item": label, "value": str(value)[:70], "status": status, "detail": detail[:110],
                     "used_by": used or ("SHOWN ONLY" if got["status"] == CONFIRMED else "NOT USED")})
    return rows
