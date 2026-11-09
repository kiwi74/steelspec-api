"""M30 — provenance-driven member geometry and spatial interpretation.

The interpreter reads admitted design evidence records and produces member-level spatial
results. It is deliberately conservative:

* a member length is recovered only from a complete, explicit dimension chain that names
  the member (or its identity) and retains its witness segments;
* a plan-level grid chain is represented as a grid coordinate model but is never converted
  into a member length;
* label proximity, pixel positions, drawing scale, section similarity and sheet titles are
  never promoted to member-to-grid, level, orientation, quantity or association facts;
* every derived value retains its source citation, method, calculation and classification.

The module also integrates the interpretation into a copy of an existing package without
touching any PDF.
"""
from __future__ import annotations

import csv
import dataclasses
import hashlib
import json
import re
import shutil
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

FACT = "FACT"
DERIVED = "DERIVED"
INFERENCE = "INFERENCE"
UNRESOLVED = "UNRESOLVED"
NOT_ESTABLISHED = "NOT_ESTABLISHED"
ENGINEERING_APPROVAL_REQUIRED = "ENGINEERING_APPROVAL_REQUIRED"

COMPLETE = "COMPLETE"
INCOMPLETE = "INCOMPLETE"
REJECTED = "REJECTED"

SHS_3 = re.compile(
    r"^\s*(\d+(?:\.\d+)?)\s*[xX]\s*(\d+(?:\.\d+)?)\s*[xX]\s*"
    r"(\d+(?:\.\d+)?)\s*SHS\s*$")
SHS_2 = re.compile(
    r"^\s*(\d+(?:\.\d+)?)\s*[xX]\s*(\d+(?:\.\d+)?)\s*SHS\s*$")

__all__ = [
    "build_grid_coordinate_model",
    "parse_dimension_chain",
    "interpret_member",
    "interpret_all_members",
    "apply_interpretations",
    "member_drawing_eligibility",
    "build_spatial_register",
    "build_spatial_schedule",
    "integrate_into_package",
]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _source(observation: Mapping[str, Any]) -> dict[str, Any] | None:
    source = observation.get("source")
    return dict(source) if isinstance(source, Mapping) else None


def _citation(observation: Mapping[str, Any]) -> str | None:
    source = observation.get("source")
    if isinstance(source, Mapping):
        return source.get("citation")
    return None


def _grid_sequence(grid_bubbles: Sequence[Mapping[str, Any]]) -> list[str]:
    """Return the printed grid-label sequence from the grid-bubble observations."""
    best: Mapping[str, Any] | None = None
    for item in grid_bubbles:
        positions = item.get("positions_px")
        if isinstance(positions, Mapping) and (
                best is None
                or len(positions) > len(best.get("positions_px") or {})):
            best = item
    if best is None:
        return []
    positions = best.get("positions_px") or {}
    return [
        str(label) for label, _ in sorted(
            positions.items(), key=lambda pair: pair[1])]


def _segments_from_axis(
    axis: str | None, values: Sequence[Any], sequence: Sequence[str],
) -> tuple[list[dict[str, Any]], str | None]:
    if not axis or not values:
        return [], "dimension chain has no axis or no segment values"
    match = re.fullmatch(r"GRID_([A-Z0-9]+)_TO_([A-Z0-9]+)", str(axis).upper())
    if not match:
        return [], f"unrecognised dimension-chain axis {axis!r}"
    start, end = match.group(1), match.group(2)
    if start not in sequence or end not in sequence:
        return [], f"axis grid labels {start}-{end} are not in the printed grid sequence"
    first, last = sequence.index(start), sequence.index(end)
    if last <= first:
        return [], "axis grid order is not ascending"
    labels = sequence[first:last + 1]
    if len(values) != len(labels) - 1:
        return [], (
            f"axis {start}-{end} has {len(labels) - 1} printed intervals but "
            f"{len(values)} segment values")
    segments = []
    for index, value in enumerate(values):
        if not isinstance(value, (int, float)) or value <= 0:
            return [], f"segment {index + 1} is not a positive millimetre value"
        segments.append({
            "from_grid": labels[index],
            "to_grid": labels[index + 1],
            "value_mm": value,
        })
    return segments, None


def _normalise_segments(
    observation: Mapping[str, Any], sequence: Sequence[str],
) -> tuple[list[dict[str, Any]], str | None]:
    raw = observation.get("segments")
    if isinstance(raw, list) and raw:
        segments = []
        for index, item in enumerate(raw):
            if not isinstance(item, Mapping):
                return [], f"segment {index + 1} is not an object"
            value = item.get("value_mm")
            start = item.get("from_grid") or item.get("from")
            end = item.get("to_grid") or item.get("to")
            if not start or not end:
                return [], f"segment {index + 1} has no witness grid labels"
            if not isinstance(value, (int, float)) or value <= 0:
                return [], f"segment {index + 1} is not a positive millimetre value"
            segments.append({
                "from_grid": str(start), "to_grid": str(end),
                "value_mm": value})
        return segments, None
    values = observation.get("segments_mm")
    if isinstance(values, list):
        return _segments_from_axis(observation.get("axis"), values, sequence)
    return [], "dimension chain has no segment values"


def parse_dimension_chain(
    observation: Mapping[str, Any],
    grid_sequence: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Parse one dimension-chain observation into a derivation record.

    Completeness requires: the source states the chain is complete, every segment is a
    positive millimetre value, grid labels are contiguous, and a source citation exists.
    """
    sequence = list(grid_sequence or ())
    segments, problem = _normalise_segments(observation, sequence)
    source = _source(observation)
    citation = _citation(observation)
    if observation.get("complete") is not True:
        problem = problem or "the source does not state that the chain is complete"
    if not citation:
        problem = problem or "the chain has no source citation"
    if segments:
        for index in range(len(segments) - 1):
            if segments[index]["to_grid"] != segments[index + 1]["from_grid"]:
                problem = problem or (
                    f"segment {index + 1} ends at {segments[index]['to_grid']} but "
                    f"segment {index + 2} starts at "
                    f"{segments[index + 1]['from_grid']}")
                break
    if problem:
        return {
            "status": INCOMPLETE if observation.get("complete") is False
            else REJECTED,
            "reason": problem,
            "segments": segments,
            "total_mm": None,
            "grid_coordinates": [],
            "calculation": None,
            "classification": UNRESOLVED,
            "segment_classification": FACT if segments else NOT_ESTABLISHED,
            "source": source,
            "citation": citation,
            "axis": observation.get("axis"),
            "evidence_text": observation.get("evidence_text"),
        }
    coordinates = [{
        "grid": segments[0]["from_grid"],
        "coordinate_mm": 0,
        "calculation": "origin",
    }]
    running = 0
    steps = [f"{segments[0]['from_grid']}=0"]
    for segment in segments:
        running += segment["value_mm"]
        steps.append(
            f"{segment['to_grid']}={running} "
            f"({segment['from_grid']}+{segment['value_mm']})")
        coordinates.append({
            "grid": segment["to_grid"],
            "coordinate_mm": running,
            "calculation": (
                f"{segment['from_grid']} {coordinates[-1]['coordinate_mm']} + "
                f"{segment['value_mm']} = {running}"),
        })
    total = sum(item["value_mm"] for item in segments)
    return {
        "status": COMPLETE,
        "reason": None,
        "segments": segments,
        "total_mm": total,
        "grid_coordinates": coordinates,
        "calculation": "; ".join(steps) + f"; total={total}",
        "classification": DERIVED,
        "segment_classification": FACT,
        "source": source,
        "citation": citation,
        "axis": observation.get("axis"),
        "evidence_text": observation.get("evidence_text"),
    }


def build_grid_coordinate_model(
    geometry_observations: Sequence[Mapping[str, Any]],
    grid_bubbles: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Build a provenance-driven grid coordinate axis model from explicit chains."""
    sequence = _grid_sequence(grid_bubbles)
    axes: list[dict[str, Any]] = []
    unresolved: list[dict[str, Any]] = []
    for observation in geometry_observations:
        if not isinstance(observation, Mapping):
            continue
        if observation.get("kind") != "DIMENSION_CHAIN":
            continue
        parsed = parse_dimension_chain(observation, sequence)
        if parsed["status"] != COMPLETE:
            unresolved.append({
                "observation_id": observation.get("observation_id"),
                "axis": observation.get("axis"),
                "status": parsed["status"],
                "reason": parsed["reason"],
                "source": parsed["source"],
            })
            continue
        axes.append({
            "axis_id": observation.get("observation_id"),
            "axis": observation.get("axis"),
            "origin_grid": parsed["segments"][0]["from_grid"],
            "origin_coordinate_mm": 0,
            "origin_note": (
                "Local axis origin, grid "
                f"{parsed['segments'][0]['from_grid']} = 0. It is not a project "
                "survey datum."),
            "end_grid": parsed["segments"][-1]["to_grid"],
            "total_mm": parsed["total_mm"],
            "segments": parsed["segments"],
            "grid_coordinates": parsed["grid_coordinates"],
            "calculation": parsed["calculation"],
            "segment_classification": FACT,
            "coordinate_classification": DERIVED,
            "method": "COMPLETE_PRINTED_DIMENSION_CHAIN",
            "source": parsed["source"],
            "grid_sequence_source": (
                "Printed grid bubbles on the admitted structural plans"
                if sequence else "NOT ESTABLISHED"),
            "grid_sequence": sequence,
            "evidence_text": parsed["evidence_text"],
            "structural_member_applicability": NOT_ESTABLISHED,
            "structural_member_applicability_note": (
                "The printed chain is an architectural plan dimension chain. No "
                "admitted page states that a structural member spans these grids, so "
                "the coordinates are not assigned to any member."),
        })
    return {
        "schema": "steelspec-grid-coordinate-model-1",
        "generated_on": None,
        "axes": axes,
        "unresolved_chains": unresolved,
        "grid_sequence": sequence,
        "grid_sequence_classification": DERIVED if sequence else NOT_ESTABLISHED,
        "structural_member_applicability": NOT_ESTABLISHED,
        "notes": [
            "Coordinate values are cumulative sums of printed dimension segments; the "
            "calculation is retained per gridline.",
            "The axis origin is a local grid origin, not a project survey coordinate.",
            "No member start/end position, length or orientation is derived from the "
            "grid axis without an explicit member-to-grid statement.",
            "Pixel positions and page scale are not used.",
        ],
    }


def _member_chain_candidates(
    member: Mapping[str, Any], geometry: Sequence[Mapping[str, Any]],
) -> tuple[list[Mapping[str, Any]], list[Mapping[str, Any]]]:
    mark = str(member.get("source_mark") or member.get("mark") or "")
    member_id = str(member.get("member_id") or "")
    assigned: list[Mapping[str, Any]] = []
    plan_level: list[Mapping[str, Any]] = []
    for observation in geometry:
        if not isinstance(observation, Mapping):
            continue
        if observation.get("kind") != "DIMENSION_CHAIN":
            continue
        obs_mark = str(observation.get("mark") or "")
        obs_member = str(observation.get("member_id") or "")
        if (obs_mark and obs_mark == mark) or (
                obs_member and obs_member == member_id):
            assigned.append(observation)
        elif not obs_mark and not obs_member:
            plan_level.append(observation)
    return assigned, plan_level


def _interpret_length(
    member: Mapping[str, Any], geometry: Sequence[Mapping[str, Any]],
    grid_sequence: Sequence[str],
) -> dict[str, Any]:
    assigned, plan_level = _member_chain_candidates(member, geometry)
    if assigned:
        parsed = [parse_dimension_chain(item, grid_sequence) for item in assigned]
        complete = [item for item in parsed if item["status"] == COMPLETE]
        totals = {item["total_mm"] for item in complete}
        if len(totals) > 1:
            return {
                "value_mm": None, "status": UNRESOLVED,
                "classification": UNRESOLVED,
                "method": "DIMENSION_CHAIN_SUM",
                "sources": [item["citation"] for item in complete],
                "calculation": None,
                "blockers": ["conflicting member dimension chains"],
                "chains_considered": [item["axis"] for item in complete],
            }
        if complete:
            chain = complete[0]
            return {
                "value_mm": chain["total_mm"], "status": COMPLETE,
                "classification": DERIVED,
                "method": "DIMENSION_CHAIN_SUM",
                "sources": [chain["citation"]],
                "calculation": chain["calculation"],
                "blockers": [],
                "chains_considered": [chain["axis"]],
            }
        chain = parsed[0]
        return {
            "value_mm": None, "status": NOT_ESTABLISHED,
            "classification": NOT_ESTABLISHED,
            "method": "DIMENSION_CHAIN_SUM",
            "sources": [chain["citation"]] if chain["citation"] else [],
            "calculation": None,
            "blockers": [chain["reason"] or "incomplete member dimension chain"],
            "chains_considered": [chain["axis"]],
        }
    if plan_level:
        return {
            "value_mm": None, "status": NOT_ESTABLISHED,
            "classification": NOT_ESTABLISHED,
            "method": "DIMENSION_CHAIN_SUM",
            "sources": sorted({
                item.get("source", {}).get("citation")
                for item in plan_level
                if isinstance(item.get("source"), Mapping)} - {None}),
            "calculation": None,
            "blockers": [
                "only plan-level grid dimension chains exist; a plan-level chain is "
                "not a member length and no member-to-grid statement assigns one"],
            "chains_considered": [item.get("axis") for item in plan_level],
            "plan_level_chains_not_assigned": [
                item.get("observation_id") for item in plan_level],
        }
    return {
        "value_mm": None, "status": NOT_ESTABLISHED,
        "classification": NOT_ESTABLISHED,
        "method": "DIMENSION_CHAIN_SUM",
        "sources": [], "calculation": None,
        "blockers": ["no dimension chain is associated with this member"],
        "chains_considered": [],
    }


def _explicit_records(
    observations: Sequence[Mapping[str, Any]], mark: str, kind: str,
) -> list[Mapping[str, Any]]:
    return [
        item for item in observations
        if isinstance(item, Mapping)
        and str(item.get("mark") or "") == mark
        and item.get("kind") == kind
        and item.get("directness") in ("DIRECT", "DRAWING_ESTABLISHED")
        and item.get("grid_reference") is not None]


def _interpret_grid(
    member: Mapping[str, Any], location: Sequence[Mapping[str, Any]],
    spatial: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    mark = str(member.get("source_mark") or "")
    explicit = _explicit_records(location, mark, "GRID_REFERENCE")
    values = sorted({
        str(item["grid_reference"]) for item in explicit
        if item.get("grid_reference")})
    graphical = [
        item for item in spatial
        if isinstance(item, Mapping) and str(item.get("mark") or "") == mark
        and (item.get("adjacent_gridlines") or item.get("grid_band"))]
    if len(values) == 1:
        return {
            "value": values[0], "status": "ESTABLISHED", "classification": FACT,
            "method": "PRINTED_MEMBER_TO_GRID_STATEMENT",
            "sources": sorted({
                str(item.get("source", {}).get("citation"))
                for item in explicit if isinstance(item.get("source"), Mapping)
                and item.get("source", {}).get("citation")}),
            "graphical_observations": [],
            "blockers": [],
        }
    if len(values) > 1:
        return {
            "value": None, "status": UNRESOLVED, "classification": UNRESOLVED,
            "method": "PRINTED_MEMBER_TO_GRID_STATEMENT",
            "sources": [], "graphical_observations": graphical,
            "blockers": ["conflicting printed member-to-grid statements"],
        }
    return {
        "value": None, "status": NOT_ESTABLISHED,
        "classification": INFERENCE if graphical else NOT_ESTABLISHED,
        "method": "PRINTED_MEMBER_TO_GRID_STATEMENT",
        "sources": [],
        "graphical_observations": [{
            "observation_id": item.get("observation_id"),
            "adjacent_gridlines": item.get("adjacent_gridlines") or [],
            "grid_band": item.get("grid_band"),
            "confidence": item.get("confidence"),
            "classification": INFERENCE,
            "status": "OBSERVED_NOT_ASSIGNED",
            "note": (
                "Graphical adjacency is not a member-to-grid statement and is not "
                "assigned."),
        } for item in graphical],
        "blockers": [
            "no printed member-to-grid statement; graphical adjacency is not "
            "assignment evidence"],
    }


def _interpret_level(
    member: Mapping[str, Any], location: Sequence[Mapping[str, Any]],
    geometry: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    mark = str(member.get("source_mark") or "")
    explicit = [
        item for item in location
        if isinstance(item, Mapping)
        and str(item.get("mark") or "") == mark
        and item.get("kind") in ("LEVEL", "LEVEL_REFERENCE", "MEMBER_LEVEL")
        and item.get("directness") in ("DIRECT", "DRAWING_ESTABLISHED")
        and (item.get("value") or item.get("level_reference"))]
    if explicit:
        values = sorted({
            str(item.get("value") or item.get("level_reference"))
            for item in explicit})
        if len(values) == 1:
            return {
                "value": values[0], "status": "ESTABLISHED",
                "classification": FACT,
                "method": "PRINTED_MEMBER_LEVEL",
                "sources": sorted({
                    str(item.get("source", {}).get("citation"))
                    for item in explicit
                    if isinstance(item.get("source"), Mapping)
                    and item.get("source", {}).get("citation")}),
                "plan_level_context": [],
                "blockers": [],
            }
        return {
            "value": None, "status": UNRESOLVED, "classification": UNRESOLVED,
            "method": "PRINTED_MEMBER_LEVEL", "sources": [],
            "plan_level_context": [], "blockers": ["conflicting member levels"],
        }
    context = [
        {
            "observation_id": item.get("observation_id"),
            "value": item.get("value"),
            "classification": FACT,
            "source": item.get("source"),
            "assigned_to_member": False,
            "note": item.get("note"),
        }
        for item in geometry
        if isinstance(item, Mapping)
        and item.get("kind") == "LEVEL_REFERENCE"
        and item.get("value")]
    sheet_context = sorted({
        str(item.get("level_context"))
        for item in location
        if isinstance(item, Mapping)
        and str(item.get("mark") or "") == mark
        and item.get("level_context")})
    blockers = [
        "no printed member level; plan-level FFL notes are not member assignments"]
    if sheet_context:
        blockers.append(
            "sheet level title(s) " + ", ".join(sheet_context)
            + " are drawing context, not a member elevation")
    return {
        "value": None, "status": NOT_ESTABLISHED,
        "classification": NOT_ESTABLISHED,
        "method": "PRINTED_MEMBER_LEVEL",
        "sources": [], "plan_level_context": context,
        "sheet_level_context": sheet_context,
        "blockers": blockers,
    }


def _interpret_orientation(
    member: Mapping[str, Any], location: Sequence[Mapping[str, Any]],
    spatial: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    mark = str(member.get("source_mark") or "")
    explicit = [
        item for item in location
        if isinstance(item, Mapping)
        and str(item.get("mark") or "") == mark
        and item.get("kind") in ("ORIENTATION", "MEMBER_ORIENTATION")
        and item.get("directness") in ("DIRECT", "DRAWING_ESTABLISHED")
        and (item.get("value") or item.get("orientation"))]
    if explicit:
        values = sorted({
            str(item.get("value") or item.get("orientation"))
            for item in explicit})
        if len(values) == 1:
            return {
                "value": values[0], "status": "ESTABLISHED",
                "classification": FACT,
                "method": "PRINTED_MEMBER_ORIENTATION",
                "sources": [], "graphical_observations": [], "blockers": [],
            }
        return {
            "value": None, "status": UNRESOLVED, "classification": UNRESOLVED,
            "method": "PRINTED_MEMBER_ORIENTATION", "sources": [],
            "graphical_observations": [],
            "blockers": ["conflicting printed member orientations"],
        }
    graphical = [
        {
            "observation_id": item.get("observation_id"),
            "graphical_direction": item.get("graphical_direction"),
            "classification": INFERENCE,
            "status": "OBSERVED_NOT_ASSIGNED",
            "note": (
                "A label/graphic direction is not a fabrication orientation."),
        }
        for item in spatial
        if isinstance(item, Mapping)
        and str(item.get("mark") or "") == mark
        and item.get("graphical_direction")]
    return {
        "value": None, "status": NOT_ESTABLISHED,
        "classification": NOT_ESTABLISHED,
        "method": "PRINTED_MEMBER_ORIENTATION",
        "sources": [], "graphical_observations": graphical,
        "blockers": [
            "no printed fabrication orientation; graphical direction is not an "
            "orientation assignment"],
    }


def _interpret_quantity(
    member: Mapping[str, Any], location: Sequence[Mapping[str, Any]],
    spatial: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    mark = str(member.get("source_mark") or "")
    existing = member.get("quantity")
    if existing is not None:
        return {
            "value": existing, "status": "ESTABLISHED",
            "classification": FACT, "method": "EXISTING_ADMITTED_QUANTITY",
            "sources": member.get("citations") or [],
            "appearance_count": None, "blockers": [],
        }
    labels = [
        item for item in location
        if isinstance(item, Mapping)
        and str(item.get("mark") or "") == mark
        and item.get("kind") == "MEMBER_LABEL"]
    graphical = [
        item for item in spatial
        if isinstance(item, Mapping)
        and str(item.get("mark") or "") == mark
        and item.get("kind") in ("PLAN_LABEL_GRAPHICAL", "SEARCH_RECORD")]
    observation_ids = {
        str(item.get("observation_id") or item.get("evidence_id"))
        for item in [*labels, *graphical]
        if item.get("observation_id") or item.get("evidence_id")}
    appearance_count = len(observation_ids)
    return {
        "value": None, "status": NOT_ESTABLISHED,
        "classification": NOT_ESTABLISHED,
        "method": "EXPLICIT_QUANTITY",
        "sources": [], "appearance_count": appearance_count,
        "blockers": [
            "no printed member quantity or count column; repeated drawing "
            "appearances are not physical quantities"],
    }


def _interpret_profile(member: Mapping[str, Any]) -> dict[str, Any]:
    existing = member.get("section_profile")
    if isinstance(existing, Mapping) and existing:
        complete = member.get("section_profile_complete") is True
        return {
            "value": dict(existing),
            "status": "COMPLETE" if complete else "PARTIAL",
            "classification": (
                member.get("section_profile_classification") or DERIVED),
            "method": member.get("section_profile_basis") or "EXISTING_PROFILE",
            "sources": member.get("citations") or [],
            "blockers": [] if complete else [
                "the existing profile evidence is incomplete"],
            "preserved": True,
        }
    section = str(member.get("section") or "").strip()
    match = SHS_3.fullmatch(section)
    if match:
        depth, width, wall = (float(value) for value in match.groups())
        return {
            "value": {
                "shape": "TUBE", "family": "SHS",
                "depth": depth, "width": width, "wall_thickness": wall,
                "_basis": (
                    f"explicit SHS designation {section}: {depth:g} x {width:g} mm, "
                    f"{wall:g} mm wall"),
            },
            "status": "COMPLETE",
            "classification": DERIVED,
            "method": "EXPLICIT_SHS_DESIGNATION",
            "sources": member.get("citations") or [],
            "blockers": [],
            "preserved": False,
        }
    match = SHS_2.fullmatch(section)
    if match:
        size, wall = (float(value) for value in match.groups())
        return {
            "value": {
                "shape": "TUBE", "family": "SHS",
                "depth": size, "width": size, "wall_thickness": wall,
                "_basis": (
                    f"explicit SHS designation {section}: {size:g} mm square, "
                    f"{wall:g} mm wall"),
            },
            "status": "COMPLETE",
            "classification": DERIVED,
            "method": "EXPLICIT_SHS_DESIGNATION",
            "sources": member.get("citations") or [],
            "blockers": [],
            "preserved": False,
        }
    return {
        "value": None, "status": NOT_ESTABLISHED,
        "classification": NOT_ESTABLISHED,
        "method": "EXPLICIT_SECTION_DESIGNATION",
        "sources": member.get("citations") or [],
        "blockers": [
            "the printed section designation does not state the profile "
            "dimensions; no catalogue geometry is substituted"],
        "preserved": False,
    }


def _interpret_grade(member: Mapping[str, Any]) -> dict[str, Any]:
    existing = member.get("grade")
    if existing:
        return {
            "value": existing, "status": "ESTABLISHED", "classification": FACT,
            "method": "EXISTING_ADMITTED_GRADE",
            "sources": member.get("citations") or [], "blockers": [],
            "preserved": True,
        }
    return {
        "value": None, "status": NOT_ESTABLISHED,
        "classification": NOT_ESTABLISHED,
        "method": "EXPLICIT_MATERIAL_GRADE",
        "sources": [], "blockers": [
            "no member material grade is printed; a section designation and the "
            "general NZS 3404 note are not grades"],
        "preserved": False,
    }


def member_drawing_eligibility(
    interpretation: Mapping[str, Any],
    existing: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Fail-closed member drawing eligibility; review status is preserved."""
    existing = dict(existing or {})
    requirements = {
        "length": interpretation["length"]["value_mm"] is not None,
        "quantity": interpretation["quantity"]["value"] is not None,
        "grade": interpretation["grade"]["value"] is not None,
        "grid_reference": interpretation["grid_reference"]["value"] is not None,
        "level": interpretation["level"]["value"] is not None,
        "start_end_coordinates": (
            interpretation["start_coordinate"]["value"] is not None
            and interpretation["end_coordinate"]["value"] is not None),
        "orientation": interpretation["orientation"]["value"] is not None,
        "section_profile_complete": (
            interpretation["profile"]["status"] == "COMPLETE"),
        "engineering_approval": False,
    }
    missing = [key for key, established in requirements.items()
               if not established]
    return {
        "fabrication_supported": False,
        "review_supported": bool(existing.get("review_supported", False)),
        "requirements": requirements,
        "missing_requirements": missing,
        "blockers": [
            f"{key.replace('_', ' ')} not established" for key in missing],
        "statement": (
            "No member fabrication drawing is supported. Missing geometry, quantity, "
            "grade, placement, orientation or engineering approval remains a blocker."),
        "existing_eligibility_preserved": True,
    }


def interpret_member(
    member: Mapping[str, Any], *,
    geometry_observations: Sequence[Mapping[str, Any]] = (),
    location_observations: Sequence[Mapping[str, Any]] = (),
    spatial_observations: Sequence[Mapping[str, Any]] = (),
    grid_model: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Interpret one member from admitted evidence without promoting uncertainty."""
    grid_model = dict(grid_model or {})
    sequence = list(grid_model.get("grid_sequence") or ())
    mark = str(member.get("source_mark") or member.get("mark") or "")
    member_id = str(member.get("member_id") or "")
    length = _interpret_length(member, geometry_observations, sequence)
    grid = _interpret_grid(member, location_observations, spatial_observations)
    level = _interpret_level(member, location_observations, geometry_observations)
    orientation = _interpret_orientation(
        member, location_observations, spatial_observations)
    quantity = _interpret_quantity(
        member, location_observations, spatial_observations)
    profile = _interpret_profile(member)
    grade = _interpret_grade(member)

    start_coordinate = {
        "value": None, "status": NOT_ESTABLISHED,
        "classification": NOT_ESTABLISHED,
        "method": "GRID_COORDINATE_AXIS",
        "provenance": None,
        "blockers": ["no explicit member-to-grid start assignment"],
    }
    end_coordinate = dict(start_coordinate)
    end_coordinate["blockers"] = ["no explicit member-to-grid end assignment"]
    if grid["value"] and length.get("chains_considered"):
        # A coordinate can only be assigned when the chain names a from/to grid and
        # the member's grid statement is explicit. The admitted member has no such
        # chain; this branch is for a future explicit member chain.
        chain = next(
            (item for item in geometry_observations
             if isinstance(item, Mapping)
             and item.get("kind") == "DIMENSION_CHAIN"
             and str(item.get("mark") or "") == mark
             and item.get("segments")), None)
        if chain:
            segments = chain.get("segments") or []
            axis = next(
                (item for item in grid_model.get("axes", [])
                 if item.get("axis") == chain.get("axis")), None)
            if axis:
                coords = {item["grid"]: item["coordinate_mm"]
                          for item in axis.get("grid_coordinates", [])}
                start_grid = segments[0].get("from_grid")
                end_grid = segments[-1].get("to_grid")
                if start_grid in coords:
                    start_coordinate = {
                        "value": {"grid": start_grid, "axis": axis.get("axis"),
                                  "coordinate_mm": coords[start_grid]},
                        "status": "ESTABLISHED", "classification": DERIVED,
                        "method": "EXPLICIT_CHAIN_AND_GRID_COORDINATE",
                        "provenance": {
                            "axis": axis.get("axis"),
                            "origin_grid": axis.get("origin_grid"),
                            "source": axis.get("source")},
                        "blockers": [],
                    }
                if end_grid in coords:
                    end_coordinate = {
                        "value": {"grid": end_grid, "axis": axis.get("axis"),
                                  "coordinate_mm": coords[end_grid]},
                        "status": "ESTABLISHED", "classification": DERIVED,
                        "method": "EXPLICIT_CHAIN_AND_GRID_COORDINATE",
                        "provenance": {
                            "axis": axis.get("axis"),
                            "origin_grid": axis.get("origin_grid"),
                            "source": axis.get("source")},
                        "blockers": [],
                    }

    explicit_associations = [
        item for item in location_observations
        if isinstance(item, Mapping)
        and str(item.get("mark") or "") == mark
        and item.get("kind") == "MEMBER_TO_MEMBER"
        and item.get("directness") in ("DIRECT", "DRAWING_ESTABLISHED")]
    rejected_associations = [
        item for item in location_observations
        if isinstance(item, Mapping)
        and str(item.get("mark") or "") == mark
        and item.get("kind") in ("MEMBER_TO_MEMBER", "DETAIL_CALLOUT")
        and item.get("directness") == "AMBIGUOUS"]
    occurrences = [
        item for item in location_observations
        if isinstance(item, Mapping)
        and str(item.get("mark") or "") == mark
        and item.get("kind") == "MEMBER_LABEL"]
    spatial_occurrences = [
        item for item in spatial_observations
        if isinstance(item, Mapping)
        and str(item.get("mark") or "") == mark
        and item.get("kind") == "PLAN_LABEL_GRAPHICAL"]
    sheets = sorted({
        str(item.get("source", {}).get("drawing_number"))
        for item in [*occurrences, *spatial_occurrences]
        if isinstance(item.get("source"), Mapping)
        and item.get("source", {}).get("drawing_number")})
    occurrence_ids = {
        str(item.get("observation_id") or item.get("evidence_id"))
        for item in [*occurrences, *spatial_occurrences]
        if item.get("observation_id") or item.get("evidence_id")}

    unresolved: list[str] = []
    for field, cell in (
            ("length", length), ("grid_reference", grid),
            ("level", level), ("orientation", orientation),
            ("quantity", quantity), ("grade", grade),
            ("section_profile", profile),
            ("start_coordinate", start_coordinate),
            ("end_coordinate", end_coordinate)):
        if cell.get("status") != "ESTABLISHED" or cell.get("value") is None:
            unresolved.append(field)
    interpretation = {
        "member_id": member_id,
        "source_mark": mark,
        "section": {
            "value": member.get("section"),
            "status": "ESTABLISHED" if member.get("section") else NOT_ESTABLISHED,
            "classification": FACT if member.get("section") else NOT_ESTABLISHED,
            "preserved": True,
        },
        "profile": profile,
        "length": length,
        "grid_reference": grid,
        "level": level,
        "start_coordinate": start_coordinate,
        "end_coordinate": end_coordinate,
        "orientation": orientation,
        "quantity": quantity,
        "grade": grade,
        "cross_sheet": {
            "occurrence_sheets": sheets,
            "occurrence_count": len(occurrence_ids),
            "classification": DERIVED if sheets else NOT_ESTABLISHED,
            "status": (
                "RECONCILED_APPEARANCES_NOT_QUANTITY" if sheets
                else NOT_ESTABLISHED),
            "note": (
                "Repeated appearances are one member identity across sheets; they "
                "are not a physical quantity."),
        },
        "associations": {
            "existing_member_relationships": list(
                member.get("member_relationships") or ()),
            "existing_design_grouping": list(
                member.get("design_grouping") or ()),
            "explicit_relationship_evidence": explicit_associations,
            "rejected_ambiguous_observations": rejected_associations,
            "note": (
                "Section similarity and graphical proximity are not member "
                "associations."),
        },
        "rejected_evidence": {
            "grid_proximity": grid.get("graphical_observations", []),
            "graphical_orientation": orientation.get("graphical_observations", []),
            "plan_level_ffl": level.get("plan_level_context", []),
            "appearance_count_as_quantity": quantity.get("appearance_count"),
        },
        "unresolved_fields": unresolved,
        "existing_evidence_preserved": True,
    }
    interpretation["drawing_eligibility"] = member_drawing_eligibility(
        interpretation, member.get("drawing_eligibility"))
    return interpretation


def interpret_all_members(
    members: Sequence[Mapping[str, Any]], *,
    geometry_observations: Sequence[Mapping[str, Any]] = (),
    location_observations: Sequence[Mapping[str, Any]] = (),
    spatial_observations: Sequence[Mapping[str, Any]] = (),
    grid_model: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    results = []
    seen: set[str] = set()
    for member in members:
        member_id = str(member.get("member_id") or "")
        if not member_id:
            raise ValueError("member has no member_id")
        if member_id in seen:
            raise ValueError(f"duplicate member identity {member_id}")
        seen.add(member_id)
        results.append(interpret_member(
            member,
            geometry_observations=geometry_observations,
            location_observations=location_observations,
            spatial_observations=spatial_observations,
            grid_model=grid_model))
    return results


def apply_interpretations(
    member_records: Sequence[Mapping[str, Any]],
    interpretations: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Add interpretation fields to member schedule rows without overwriting values."""
    by_id = {str(item["member_id"]): item for item in interpretations}
    updated: list[dict[str, Any]] = []
    for record in member_records:
        item = dict(record)
        member_id = str(item.get("member_id"))
        result = by_id.get(member_id)
        if result is None:
            raise ValueError(f"no interpretation for member {member_id}")
        for key in ("length_mm", "quantity", "grade", "grid_reference",
                    "level", "orientation"):
            field_result = {
                "length_mm": result["length"],
                "quantity": result["quantity"],
                "grade": result["grade"],
                "grid_reference": result["grid_reference"],
                "level": result["level"],
                "orientation": result["orientation"],
            }[key]
            interpretation_value = (
                field_result.get("value_mm")
                if key == "length_mm" else field_result.get("value"))
            existing = item.get(key)
            if existing is not None and interpretation_value is not None and (
                    existing != interpretation_value):
                item.setdefault("reconciliation_required", []).append({
                    "field": key,
                    "existing_value": existing,
                    "interpreted_value": interpretation_value,
                    "action": "existing admitted value preserved",
                })
            elif existing is None and interpretation_value is not None:
                item[key] = interpretation_value
                item.setdefault("m30_recovered_fields", {})[key] = {
                    "value": interpretation_value,
                    "classification": field_result.get("classification"),
                    "method": field_result.get("method"),
                    "sources": field_result.get("sources")
                    or field_result.get("source"),
                    "note": (
                        "Filled only because the field was null; classified as "
                        f"{field_result.get('classification')}, never as FACT unless "
                        "the evidence itself is printed."),
                }
        item["spatial_interpretation_id"] = (
            f"M30-SPATIAL-{member_id}")
        item["spatial_interpretation"] = {
            "length_status": result["length"].get("status"),
            "length_classification": result["length"].get("classification"),
            "grid_status": result["grid_reference"].get("status"),
            "level_status": result["level"].get("status"),
            "orientation_status": result["orientation"].get("status"),
            "quantity_status": result["quantity"].get("status"),
            "profile_status": result["profile"].get("status"),
            "start_coordinate_status": result["start_coordinate"].get("status"),
            "end_coordinate_status": result["end_coordinate"].get("status"),
            "occurrence_sheets": result["cross_sheet"].get("occurrence_sheets"),
            "unresolved_fields": list(result["unresolved_fields"]),
            "fabrication_supported": False,
        }
        updated.append(item)
    return updated


def build_spatial_register(
    interpretations: Sequence[Mapping[str, Any]],
    grid_model: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        "schema": "steelspec-member-spatial-interpretation-register-1",
        "member_count": len(interpretations),
        "grid_axis_count": len(grid_model.get("axes") or []),
        "grid_coordinate_count": sum(
            len(axis.get("grid_coordinates") or [])
            for axis in grid_model.get("axes") or []),
        "members_with_length_established": sum(
            1 for item in interpretations
            if item["length"].get("value_mm") is not None),
        "members_with_grid_established": sum(
            1 for item in interpretations
            if item["grid_reference"].get("value") is not None),
        "members_with_level_established": sum(
            1 for item in interpretations
            if item["level"].get("value") is not None),
        "members_with_orientation_established": sum(
            1 for item in interpretations
            if item["orientation"].get("value") is not None),
        "members_with_coordinates_established": sum(
            1 for item in interpretations
            if item["start_coordinate"].get("value") is not None
            and item["end_coordinate"].get("value") is not None),
        "members_fabrication_supported": sum(
            1 for item in interpretations
            if item["drawing_eligibility"].get("fabrication_supported")),
        "statement": (
            "Provenance-driven member spatial interpretation. No member length, "
            "position, level, orientation or quantity is assigned without explicit "
            "design evidence. Plan-level dimension chains are not member lengths."),
        "members": list(interpretations),
        "grid_model": dict(grid_model),
    }


def build_spatial_schedule(
    interpretations: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    rows = []
    for item in interpretations:
        rows.append({
            "member_id": item["member_id"],
            "source_mark": item["source_mark"],
            "section": item["section"].get("value"),
            "section_classification": item["section"].get("classification"),
            "profile_status": item["profile"].get("status"),
            "profile_classification": item["profile"].get("classification"),
            "length_mm": item["length"].get("value_mm"),
            "length_status": item["length"].get("status"),
            "length_classification": item["length"].get("classification"),
            "length_method": item["length"].get("method"),
            "grid_reference": item["grid_reference"].get("value"),
            "grid_status": item["grid_reference"].get("status"),
            "grid_classification": item["grid_reference"].get("classification"),
            "level": item["level"].get("value"),
            "level_status": item["level"].get("status"),
            "level_classification": item["level"].get("classification"),
            "start_coordinate": item["start_coordinate"].get("value"),
            "end_coordinate": item["end_coordinate"].get("value"),
            "coordinate_status": item["start_coordinate"].get("status"),
            "orientation": item["orientation"].get("value"),
            "orientation_status": item["orientation"].get("status"),
            "orientation_classification": item["orientation"].get("classification"),
            "quantity": item["quantity"].get("value"),
            "quantity_status": item["quantity"].get("status"),
            "occurrence_sheets": item["cross_sheet"].get("occurrence_sheets"),
            "unresolved_fields": item["unresolved_fields"],
            "fabrication_supported": False,
        })
    return rows


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _write_csv(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = sorted({key for row in rows for key in row})
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({
                key: json.dumps(value, sort_keys=True)
                if isinstance(value, (dict, list)) else value
                for key, value in row.items()})


def integrate_into_package(
    source_package: str | Path,
    output_package: str | Path,
    *,
    interpretations: Sequence[Mapping[str, Any]],
    grid_model: Mapping[str, Any],
    generated_on: str,
) -> dict[str, Any]:
    """Copy a package, add M30 evidence, and update the manifest without touching PDFs."""
    source = Path(source_package)
    output = Path(output_package)
    if output.exists():
        raise FileExistsError(f"{output} already exists")
    shutil.copytree(source, output)

    register = build_spatial_register(interpretations, grid_model)
    register["generated_on"] = generated_on
    _write_json(output / "registers" / "member-spatial-interpretation-register.json",
                register)
    _write_json(output / "registers" / "grid-coordinate-register.json", grid_model)
    schedule = build_spatial_schedule(interpretations)
    _write_json(output / "schedules" / "member_spatial_schedule.json", schedule)
    _write_csv(output / "schedules" / "member_spatial_schedule.csv", schedule)

    member_schedule_path = output / "schedules" / "member_schedule.json"
    member_records = _read_json(member_schedule_path)
    updated_members = apply_interpretations(member_records, interpretations)
    _write_json(member_schedule_path, updated_members)
    _write_csv(output / "schedules" / "member_schedule.csv", updated_members)

    qa_path = output / "registers" / "project-qa-register.json"
    qa = _read_json(qa_path)
    issue = {
        "issue_id": "SS-QA-M30-SPATIAL-INTERPRETATION",
        "code": "MEMBER_SPATIAL_INTERPRETATION_RECORDED",
        "severity": "INFORMATIONAL",
        "category": "MEMBER_GEOMETRY",
        "affected_object": "M30",
        "statement": (
            f"{len(interpretations)} member spatial interpretation(s) recorded. "
            f"{len(grid_model.get('axes') or [])} complete printed grid axis "
            f"model(s) with "
            f"{sum(len(axis.get('grid_coordinates') or []) for axis in grid_model.get('axes') or [])} "
            "gridline coordinates. No member length, position, level, orientation "
            "or quantity was established."),
        "required_resolution": (
            "Retain the coordinate model and the per-member unresolved fields. Do not "
            "convert a plan-level chain into a member length without an explicit "
            "member-to-grid statement."),
        "evidence_references": sorted({
            str(item.get("citation")) for axis in grid_model.get("axes") or []
            if isinstance(axis.get("source"), Mapping)
            for item in [axis["source"]] if item.get("citation")}),
        "impact": "INFORMATIONAL",
        "classification": "FACT",
        "source_engine": "M30",
    }
    qa.setdefault("records", []).append(issue)
    qa["counts"] = {
        severity: sum(1 for item in qa["records"]
                      if item.get("severity") == severity)
        for severity in ("CRITICAL", "BLOCKING", "INFORMATIONAL")}
    _write_json(qa_path, qa)

    manifest_path = output / "package-manifest.json"
    manifest = _read_json(manifest_path)
    artifacts = manifest.get("artifacts") or []
    hashes = {item["path"]: _sha256(output / item["path"])
              for item in artifacts
              if (output / item["path"]).is_file()}
    new_paths = [
        "registers/member-spatial-interpretation-register.json",
        "registers/grid-coordinate-register.json",
        "schedules/member_spatial_schedule.json",
        "schedules/member_spatial_schedule.csv",
    ]
    for path in new_paths:
        hashes[path] = _sha256(output / path)
    manifest["artifacts"] = [
        {"path": path, "sha256": digest, "byte_size": (output / path).stat().st_size}
        for path, digest in sorted(hashes.items())]
    counts = manifest.setdefault("counts", {})
    counts["qa_issues"] = len(qa["records"])
    counts["schedule_records"] = (
        int(counts.get("schedule_records") or 0) + len(schedule))
    counts["member_spatial_interpretation_records"] = len(interpretations)
    counts["grid_coordinate_axis_count"] = len(grid_model.get("axes") or [])
    counts["grid_coordinate_count"] = sum(
        len(axis.get("grid_coordinates") or [])
        for axis in grid_model.get("axes") or [])
    manifest["m30_spatial"] = {
        "register": "registers/member-spatial-interpretation-register.json",
        "register_sha256": _sha256(
            output / "registers" / "member-spatial-interpretation-register.json"),
        "grid_register": "registers/grid-coordinate-register.json",
        "grid_register_sha256": _sha256(
            output / "registers" / "grid-coordinate-register.json"),
        "schedule": "schedules/member_spatial_schedule.json",
        "member_count": len(interpretations),
        "grid_axis_count": len(grid_model.get("axes") or []),
        "grid_coordinate_count": sum(
            len(axis.get("grid_coordinates") or [])
            for axis in grid_model.get("axes") or []),
        "members_with_length_established": sum(
            1 for item in interpretations
            if item["length"].get("value_mm") is not None),
        "members_with_grid_established": sum(
            1 for item in interpretations
            if item["grid_reference"].get("value") is not None),
        "members_with_coordinates_established": sum(
            1 for item in interpretations
            if item["start_coordinate"].get("value") is not None
            and item["end_coordinate"].get("value") is not None),
        "fabrication_ready": False,
        "engineering_approved": False,
        "independent_verification": False,
        "release_authorized": False,
        "statement": (
            "M30 member spatial interpretation. Evidence only; no release gate "
            "changed and no PDF was regenerated."),
    }
    _write_json(manifest_path, manifest)

    source_manifest = _read_json(source / "package-manifest.json")
    source_pdfs = {
        item["path"]: item["sha256"]
        for item in source_manifest.get("artifacts", [])
        if item["path"].endswith(".pdf")}
    output_pdfs = {
        item["path"]: item["sha256"]
        for item in manifest["artifacts"]
        if item["path"].endswith(".pdf")}
    if source_pdfs != output_pdfs:
        raise RuntimeError("M30 changed a package PDF")
    preserved = {
        item["path"]: item["sha256"]
        for item in source_manifest.get("artifacts", [])
        if item["path"] not in (
            "schedules/member_schedule.json",
            "schedules/member_schedule.csv",
            "registers/project-qa-register.json")}
    for path, digest in preserved.items():
        target = output / path
        if not target.is_file() or _sha256(target) != digest:
            raise RuntimeError(f"M30 changed a pre-existing package artifact: {path}")
    return {
        "package_dir": str(output),
        "artifact_count": len(manifest["artifacts"]),
        "schedule_records": counts["schedule_records"],
        "qa_issues": counts["qa_issues"],
        "grid_axis_count": len(grid_model.get("axes") or []),
        "grid_coordinate_count": manifest["m30_spatial"]["grid_coordinate_count"],
        "members_with_length_established": manifest["m30_spatial"][
            "members_with_length_established"],
        "members_with_grid_established": manifest["m30_spatial"][
            "members_with_grid_established"],
        "pdfs_preserved": source_pdfs == output_pdfs,
        "preserved_artifacts": len(preserved),
    }
