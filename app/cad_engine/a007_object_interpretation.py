"""M1.20 — source-grounded A007 drawing-object interpretation.

This is an INTERPRETATION layer, not an engineering model.  It reads the frozen
M1.14 geometry inventory and the M1.18 text-position inventory, cites their path and
text-segment identities, and groups source geometry into reviewable candidate
objects.  It does not modify the M1.14, M1.18 or M1.19 artifacts, the geometry
register, the plate interpretation or the frozen A007 specification.

EVIDENCE RULES
==============
  * Every object cites the exact M1.14 path IDs and M1.18 segment IDs it uses.
  * The inventory's graphic classifications are preserved verbatim and reported as
    evidence, never silently promoted.
  * A candidate type is not an accepted component.  Every object starts
    ``reviewer_decision = PENDING`` and carries its unresolved questions.
  * Schedule marks are linked as candidate text associations only; the schedule's
    section descriptions are not independently derived from structural design
    drawings.
  * Filled marks and dense mark clusters are symbols with unresolved meaning.  They
    are not called bolts, holes or welds.
  * Dimensions keep the printed text and are not converted into engineering values;
    their unit basis is not independently established.
  * Ambiguous groups remain ``UNRESOLVED`` and are exposed to the reviewer.

GROUPING
========
The main elevation is the priority.  Long solid edge lines are paired into four
linear member candidates; the prior reviewed left-joint plate is used as a reference
region (not as an automatic truth); boxed mark labels, dense tiny-mark clusters,
filled marks, dimension/extension groups, leaders and section indicators are
separated; all remaining paths are accounted for in context or unresolved groups.
"""
from __future__ import annotations

import hashlib
import json
import math
import html
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from app.cad_engine import a007_plate_interpretation as plate_prior
from app.cad_engine import a007_text_position_inventory as text_position

__all__ = [
    "SCHEMA",
    "VERSION",
    "SOURCE_SHA256",
    "M1_14_FINGERPRINT",
    "M1_18_FINGERPRINT",
    "M1_19_PDF_SHA256",
    "OBJECT_TYPES",
    "CONFIDENCE_LEVELS",
    "STATUSES",
    "EVIDENCE_CLASSES",
    "InterpretationError",
    "build_object_interpretation",
    "write_interpretation",
    "write_schema",
    "write_review_html",
    "interpretation_fingerprint",
]

SCHEMA = "steelspec-a007-object-interpretation-1"
VERSION = "1.0.0"
SOURCE_SHA256 = (
    "ae5a9891062d1553b4157cc0c7f183886ff5ff386b838ad54de397a58ee93c14")
M1_14_FINGERPRINT = (
    "d2323bb2bd9fd7db4863527bedb59b94319b19b6b366f67cb833a5f602719153")
M1_18_FINGERPRINT = (
    "556667f0109b90282eb3a5fe4fbe0ad77f34452bdc4f9d1fb03385e4574a0c79")
M1_19_PDF_SHA256 = (
    "a179b2410e26f461163c4444a691ea83a3ceadb47218bea86f07c7ef87b25ef0")
M1_14_FILE_SHA256 = (
    "2ac00e25a3e4d739c6e7a9ec3821bb3237dce39faae060b0f5e29cd704431c51")
M1_18_FILE_SHA256 = (
    "b19260c4a05b27543bdc17ed47260c61a3aa39db736ea0f03b0f0b45fdcb2758")

OBJECT_TYPES = (
    "PFC_MEMBER_CANDIDATE",
    "LINEAR_MEMBER_CANDIDATE",
    "PLATE_CANDIDATE",
    "CLEAT_OR_GUSSET_CANDIDATE",
    "CONNECTION_OR_PLATE_CANDIDATE",
    "LABEL_BOX_CANDIDATE",
    "DENSE_MARK_CLUSTER_CANDIDATE",
    "FILLED_MARK_CLUSTER_CANDIDATE",
    "DIMENSION_OR_EXTENSION_GROUP",
    "LEADER_ANNOTATION_CANDIDATE",
    "WELD_ANNOTATION_CANDIDATE",
    "SECTION_INDICATOR_CANDIDATE",
    "DRAWING_CONTEXT",
    "UNRESOLVED_GEOMETRY_AGGREGATE",
)
CONFIDENCE_LEVELS = ("HIGH", "MODERATE", "LOW", "UNRESOLVED")
STATUSES = ("CANDIDATE", "UNRESOLVED", "CONTEXT")
EVIDENCE_CLASSES = (
    "OBSERVED_GEOMETRY",
    "INVENTORY_CLASSIFICATION",
    "TEXT_ASSOCIATION",
    "SCHEDULE_TEXT_ASSOCIATION",
    "PRIOR_REVIEW_EVIDENCE",
    "GEOMETRIC_PATTERN",
    "UNRESOLVED_EVIDENCE",
)
KNOWN_MARKS = ("006X", "032X", "035X", "PL013", "PL022", "PL026", "PL027", "PL038")
KNOWN_DIMENSIONS = ("88", "7645", "105", "100", "2772", "2777", "7821")
ANNOTATION_TEXTS = ("MK", "FLANGES", "TO FLGS", "WELDING TYP BOTH SIDES")
MAIN_ELEVATION_BOX = (20.0, 110.0, 645.0, 555.0)
SCHEDULE_BOX = (630.0, 25.0, 792.0, 125.0)
TITLE_BLOCK_BOX = (0.0, 540.0, 792.0, 612.0)
DETAIL_BOX = (215.0, 385.0, 480.0, 545.0)
SECTION_A_BOX = (650.0, 290.0, 745.0, 400.0)
SECTION_B_BOX = (665.0, 125.0, 745.0, 235.0)
SHEET_BORDER_BOX = (0.0, 0.0, 792.0, 612.0)
PRIOR_PLATE_BBOX = plate_prior.MAIN_ELEVATION_DISPLAY_BBOX


class InterpretationError(ValueError):
    """The source inventories cannot support the interpretation."""


# --------------------------------------------------------------------------------------
# Helpers.
# --------------------------------------------------------------------------------------
def _bbox(path: Mapping[str, Any]) -> tuple[float, float, float, float]:
    b = path["display_bbox_pt"]
    return (float(b[0]), float(b[1]), float(b[2]), float(b[3]))


def _max_dim(path: Mapping[str, Any]) -> float:
    b = _bbox(path)
    return max(b[2] - b[0], b[3] - b[1])


def _bbox_union(boxes: Iterable[Sequence[float]]) -> list[float]:
    boxes = list(boxes)
    if not boxes:
        return [0.0, 0.0, 0.0, 0.0]
    return [min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes)]


def _bbox_overlap(a: Sequence[float], b: Sequence[float],
                  margin: float = 0.0) -> bool:
    return not (a[2] + margin < b[0] or a[0] - margin > b[2]
                or a[3] + margin < b[1] or a[1] - margin > b[3])


def _bbox_distance(a: Sequence[float], b: Sequence[float]) -> float:
    dx = max(0.0, max(a[0], b[0]) - min(a[2], b[2]))
    dy = max(0.0, max(a[1], b[1]) - min(a[3], b[3]))
    return math.hypot(dx, dy)


def _orientation(path: Mapping[str, Any]) -> str | None:
    b = _bbox(path)
    width, height = b[2] - b[0], b[3] - b[1]
    if height <= 1.5 and width >= 30.0:
        return "H"
    if width <= 1.5 and height >= 30.0:
        return "V"
    return None


def _path_vertices(path: Mapping[str, Any]) -> list[tuple[float, float]]:
    points: list[tuple[float, float]] = []
    for command in path["commands"]:
        kind = command["kind"]
        if kind in ("M", "L"):
            points.append(tuple(command["points_content_pt"][0]))
        elif kind in ("C", "V", "Y"):
            points.append(tuple(command["points_content_pt"][0]))
            points.append(tuple(command["points_content_pt"][-1]))
        elif kind == "RE":
            points.extend(tuple(point) for point in command["points_content_pt"])
    return points


def _path_length(path: Mapping[str, Any]) -> float:
    points = _path_vertices(path)
    return sum(math.hypot(a[0] - b[0], a[1] - b[1])
               for a, b in zip(points, points[1:]))


def _component_groups(paths: Sequence[Mapping[str, Any]],
                      tolerance: float = 1.0) -> list[list[Mapping[str, Any]]]:
    parent = list(range(len(paths)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(left: int, right: int) -> None:
        left, right = find(left), find(right)
        if left != right:
            parent[right] = left

    grid: dict[tuple[int, int], list[tuple[int, float, float]]] = defaultdict(list)
    for index, path in enumerate(paths):
        for x, y in _path_vertices(path):
            grid[(round(x / tolerance), round(y / tolerance))].append((index, x, y))
    for (cx, cy), items in grid.items():
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for j, x2, y2 in grid.get((cx + dx, cy + dy), ()):
                    for i, x1, y1 in items:
                        if i < j and math.hypot(x1 - x2, y1 - y2) <= tolerance:
                            union(i, j)
    groups: dict[int, list[Mapping[str, Any]]] = defaultdict(list)
    for index in range(len(paths)):
        groups[find(index)].append(paths[index])
    return list(groups.values())


# --------------------------------------------------------------------------------------
# Inventory loading.
# --------------------------------------------------------------------------------------
def _load_json(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _check_sha(path: str | Path, expected: str, label: str) -> str:
    sha = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    if sha != expected:
        raise InterpretationError(f"{label} SHA-256 is {sha}, expected {expected}")
    return sha


def _load_geometry(path: str | Path) -> dict[str, Any]:
    data = _load_json(path)
    if data.get("fingerprint") != M1_14_FINGERPRINT:
        raise InterpretationError("M1.14 fingerprint changed")
    if data.get("source", {}).get("sha256") != SOURCE_SHA256:
        raise InterpretationError("M1.14 source SHA-256 changed")
    if len(data.get("paths", ())) != 3657:
        raise InterpretationError("M1.14 path count changed")
    return data


def _load_text(path: str | Path) -> dict[str, Any]:
    data = _load_json(path)
    fingerprint = text_position.inventory_fingerprint(data)
    if fingerprint != M1_18_FINGERPRINT or data.get("fingerprint") != fingerprint:
        raise InterpretationError("M1.18 fingerprint changed")
    if data.get("source", {}).get("sha256") != SOURCE_SHA256:
        raise InterpretationError("M1.18 source SHA-256 changed")
    if len(data.get("byte_strings", ())) != 159:
        raise InterpretationError("M1.18 byte-string count changed")
    return data


def _text_bbox(segment: Mapping[str, Any]) -> list[float]:
    origin = segment["origin_display_pt"]
    size = float(segment["text_state"]["font_size_pt"])
    width = 0.603 * size * len(segment["decoded_text"])
    return [origin[0], origin[1] - size, origin[0] + max(width, 0.1),
            origin[1]]


def _segment_record(segment: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "segment_id": segment["segment_id"],
        "text": segment["decoded_text"],
        "origin_display_pt": segment["origin_display_pt"],
        "display_bbox_pt": _text_bbox(segment),
        "font_size_pt": segment["text_state"]["font_size_pt"],
        "area_tags": list(segment.get("area_tags", ())),
        "operator_index": segment["operator_index"],
        "raw_bytes_sha256": segment["raw_bytes_sha256"],
        "decoding_status": segment["decoding_status"],
    }


def _group_digit_texts(segments: Sequence[Mapping[str, Any]]
                       ) -> list[dict[str, Any]]:
    """Group source text segments into known printed values.

    Single-run values (006X, 88, 7645, 7821) are matched first, allowing more than
    one occurrence.  Character-level values (032X, 035X, 105, 100, 2772, 2777) are
    then reconstructed from vertically stacked single-character segments.
    """
    known = set(KNOWN_DIMENSIONS) | set(KNOWN_MARKS)
    groups: list[dict[str, Any]] = []
    remaining = list(segments)

    def add_group(value: str, used: Sequence[Mapping[str, Any]]) -> None:
        groups.append({
            "printed_text": value,
            "segments": [_segment_record(item) for item in used],
            "bbox_display_pt": _bbox_union(
                [_text_bbox(item) for item in used]),
            "orientation": ("VERTICAL" if len(used) > 1 else "HORIZONTAL"),
            "source": "M1.18 text-show segments",
        })

    # 1. Single-segment occurrences.
    for segment in list(remaining):
        text = segment["decoded_text"].strip()
        if text in known:
            add_group(text, [segment])
            remaining.remove(segment)

    # 2. Character-level vertical chains for values not already represented.
    already = {group["printed_text"] for group in groups}
    for value in KNOWN_DIMENSIONS + KNOWN_MARKS:
        if value in already:
            continue
        candidates = [segment for segment in remaining
                      if len(segment["decoded_text"].strip()) == 1]
        candidates.sort(key=lambda segment: (
            segment["origin_display_pt"][0],
            segment["origin_display_pt"][1]))
        used = None
        for start in candidates:
            for direction in (1, -1):
                chain = [start]
                current = start
                while True:
                    next_segment = None
                    for candidate in candidates:
                        if candidate in chain:
                            continue
                        if abs(candidate["origin_display_pt"][0]
                               - current["origin_display_pt"][0]) <= 1.0:
                            delta = (candidate["origin_display_pt"][1]
                                     - current["origin_display_pt"][1])
                            gap = delta * direction
                            if 2.0 <= gap <= 7.0:
                                next_segment = candidate
                                break
                    if next_segment is None:
                        break
                    chain.append(next_segment)
                    current = next_segment
                text = "".join(item["decoded_text"].strip() for item in chain)
                if text == value:
                    used = chain
                    break
            if used:
                break
        if used:
            for item in used:
                if item in remaining:
                    remaining.remove(item)
            add_group(value, used)
    return groups


# --------------------------------------------------------------------------------------
# Main builder.
# --------------------------------------------------------------------------------------
def build_object_interpretation(
        geometry_path: str | Path,
        text_path: str | Path,
        m1_19_pdf_path: str | Path,
) -> dict[str, Any]:
    geometry = _load_geometry(geometry_path)
    text_inventory = _load_text(text_path)
    m1_19_sha = _check_sha(m1_19_pdf_path, M1_19_PDF_SHA256, "M1.19 PDF")
    paths = list(geometry["paths"])
    path_by_id = {path["path_id"]: path for path in paths}
    segments = list(text_inventory["byte_strings"])
    segment_by_id = {segment["segment_id"]: segment for segment in segments}
    main_paths = [path for path in paths if path["view"] == "MAIN_ELEVATION"]
    all_path_ids = set(path_by_id)
    assigned: dict[str, str] = {}
    objects: list[dict[str, Any]] = []

    def new_object(object_id: str, candidate_type: str, status: str,
                   confidence: str, confidence_basis: str,
                   path_ids: Sequence[str], evidence: Sequence[dict[str, Any]],
                   text_associations: Sequence[dict[str, Any]] = (),
                   possible_interpretations: Sequence[str] = (),
                   unresolved_questions: Sequence[str] = (),
                   schedule_mark_association: Mapping[str, Any] | None = None,
                   prior_review_reference: str | None = None,
                   extra: Mapping[str, Any] | None = None) -> dict[str, Any]:
        unique_paths = []
        for path_id in path_ids:
            if path_id in assigned or path_id not in all_path_ids:
                continue
            assigned[path_id] = object_id
            unique_paths.append(path_id)
        boxes = [_bbox(path_by_id[path_id]) for path_id in unique_paths]
        bbox = _bbox_union(boxes)
        record = {
            "object_id": object_id,
            "candidate_type": candidate_type,
            "status": status,
            "confidence": confidence,
            "confidence_basis": confidence_basis,
            "evidence_classes": sorted({item["evidence_class"]
                                        for item in evidence}),
            "source_path_ids": unique_paths,
            "source_path_count": len(unique_paths),
            "source_text_segment_ids": sorted({
                segment_id for association in text_associations
                for segment_id in association.get("segment_ids", ())}),
            "source_operator_ranges": [
                [path_by_id[path_id]["operator_start"],
                 path_by_id[path_id]["operator_end"]]
                for path_id in unique_paths],
            "geometry": {
                "bbox_display_pt": [round(value, 4) for value in bbox],
                "path_count": len(unique_paths),
                "total_path_length_pt": round(sum(
                    _path_length(path_by_id[path_id])
                    for path_id in unique_paths), 4),
                "closed_path_count": sum(
                    1 for path_id in unique_paths
                    if path_by_id[path_id].get("is_closed")),
                "curve_path_count": sum(
                    1 for path_id in unique_paths
                    if path_by_id[path_id].get("has_curve")),
                "orientation": None,
                "path_classifications": dict(sorted(Counter(
                    path_by_id[path_id]["classification"]
                    for path_id in unique_paths).items())),
                "line_roles": dict(sorted(Counter(
                    path_by_id[path_id].get("line_role")
                    for path_id in unique_paths).items())),
                "path_ids_sample": unique_paths[:12],
            },
            "text_associations": [dict(item) for item in text_associations],
            "schedule_mark_association": (dict(schedule_mark_association)
                                          if schedule_mark_association else None),
            "possible_interpretations": list(possible_interpretations),
            "unresolved_questions": list(unresolved_questions),
            "prior_review_reference": prior_review_reference,
            "reviewer_decision": {
                "status": "PENDING",
                "reviewer": None,
                "note": None,
                "decided_at": None,
            },
            "provenance": {
                "source_sha256": SOURCE_SHA256,
                "m1_14_fingerprint": M1_14_FINGERPRINT,
                "m1_18_fingerprint": M1_18_FINGERPRINT,
                "m1_19_pdf_sha256": m1_19_sha,
            },
            "evidence": [dict(item) for item in evidence],
        }
        if extra:
            record.update(extra)
        objects.append(record)
        return record

    # ---- Mark text groups and dimension text groups. ----
    main_segments = [segment for segment in segments
                     if _bbox_overlap(_text_bbox(segment), MAIN_ELEVATION_BOX)]
    schedule_rows = text_inventory["known_areas"]["material_schedule_rows"]["rows"]
    schedule_by_mark = {}
    for row in schedule_rows:
        columns = {column["column"]: column["decoded_text"].strip()
                   for column in row["columns"]}
        mark = columns.get("MARK", "")
        if mark:
            schedule_by_mark[mark] = {"row": row, "columns": columns}
    digit_groups = _group_digit_texts(main_segments)
    mark_groups = [group for group in digit_groups
                   if group["printed_text"] in KNOWN_MARKS]
    dimension_text_groups = [group for group in digit_groups
                             if group["printed_text"] in KNOWN_DIMENSIONS]

    # ---- 1. Long-line member candidates. ----
    long_paths = [path for path in main_paths
                  if path["classification"] == "OBJECT_OR_DIMENSION_CANDIDATE"
                  and path.get("line_role") == "SOLID" and _orientation(path)]
    line_groups: list[dict[str, Any]] = []
    for orientation in ("H", "V"):
        items = sorted([path for path in long_paths
                        if _orientation(path) == orientation],
                       key=lambda path: (
                           (_bbox(path)[1] if orientation == "H"
                            else _bbox(path)[0]),
                           (_bbox(path)[0] if orientation == "H"
                            else _bbox(path)[1])))
        for path in items:
            box = _bbox(path)
            offset = ((box[1] + box[3]) / 2 if orientation == "H"
                      else (box[0] + box[2]) / 2)
            span = ((box[0], box[2]) if orientation == "H"
                    else (box[1], box[3]))
            placed = False
            for group in line_groups:
                if group["orientation"] != orientation:
                    continue
                if (abs(group["offset"] - offset) <= 1.5
                        and not (span[1] < group["span"][0] - 20
                                 or span[0] > group["span"][1] + 20)):
                    group["paths"].append(path)
                    group["offset"] = ((group["offset"] * group["count"] + offset)
                                       / (group["count"] + 1))
                    group["count"] += 1
                    group["span"] = (min(group["span"][0], span[0]),
                                     max(group["span"][1], span[1]))
                    placed = True
                    break
            if not placed:
                line_groups.append({"orientation": orientation,
                                    "offset": offset, "span": span,
                                    "paths": [path], "count": 1})
    pairs = []
    for orientation in ("H", "V"):
        candidates = sorted([group for group in line_groups
                             if group["orientation"] == orientation],
                            key=lambda group: group["offset"])
        used = set()
        for index, left in enumerate(candidates):
            if id(left) in used:
                continue
            best = None
            for right in candidates[index + 1:]:
                if id(right) in used:
                    continue
                gap = right["offset"] - left["offset"]
                if not 3.0 <= gap <= 20.0:
                    continue
                overlap = min(left["span"][1], right["span"][1]) - max(
                    left["span"][0], right["span"][0])
                minimum = min(left["span"][1] - left["span"][0],
                              right["span"][1] - right["span"][0])
                if minimum <= 0 or overlap < 0.5 * minimum:
                    continue
                if best is None or overlap > best[0]:
                    best = (overlap, right)
            if best is not None:
                right = best[1]
                used.add(id(left))
                used.add(id(right))
                pairs.append((orientation, left, right))
    member_objects = []
    for orientation, left, right in sorted(
            pairs, key=lambda pair: (pair[0], pair[1]["offset"])):
        path_ids = [path["path_id"] for group in (left, right)
                    for path in group["paths"]]
        bbox = _bbox_union([_bbox(path_by_id[path_id]) for path_id in path_ids])
        hidden_ids = [
            path["path_id"] for path in main_paths
            if path["path_id"] not in assigned
            and path["classification"] == "HIDDEN_LINE_CANDIDATE"
            and all(bbox[0] - 0.5 <= value <= bbox[2] + 0.5
                    for value in (_bbox(path)[0], _bbox(path)[2]))
            and all(bbox[1] - 0.5 <= value <= bbox[3] + 0.5
                    for value in (_bbox(path)[1], _bbox(path)[3]))]
        path_ids.extend(hidden_ids)
        axes = "HORIZONTAL" if orientation == "H" else "VERTICAL"
        center = ((bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2)
        nearest_mark = None
        nearest_distance = None
        for group in mark_groups:
            mark_box = group["bbox_display_pt"]
            distance = _bbox_distance(bbox, mark_box)
            if nearest_distance is None or distance < nearest_distance:
                nearest_distance = distance
                nearest_mark = group
        mark = None
        if nearest_mark and nearest_distance is not None and nearest_distance <= 60:
            mark = nearest_mark["printed_text"]
        schedule = schedule_by_mark.get(mark) if mark else None
        schedule_association = None
        if schedule:
            schedule_association = {
                "mark": mark,
                "schedule_text_run_id": schedule["row"]["text_run_id"],
                "printed_schedule_values": schedule["columns"],
                "confidence": "MODERATE",
                "basis": ("the drawing label is near the group and the material "
                          "schedule contains the same mark; the schedule is not "
                          "independently derived from structural design drawings"),
            }
        possible_type = None
        if schedule:
            possible_type = schedule["columns"].get("DESCRIPTION")
        candidate_type = ("PFC_MEMBER_CANDIDATE"
                          if possible_type and "PFC" in possible_type.upper()
                          else "LINEAR_MEMBER_CANDIDATE")
        evidence = [
            {"evidence_class": "OBSERVED_GEOMETRY",
             "basis": (f"paired {axes.lower()} edge-line groups at offset "
                       f"{left['offset']:.3f}/{right['offset']:.3f} pt span "
                       f"{left['span'][0]:.3f}..{left['span'][1]:.3f} pt; "
                       f"{len(path_ids)} source paths including "
                       f"{len(hidden_ids)} contained hidden-edge paths"),
             "source_ids": path_ids},
            {"evidence_class": "INVENTORY_CLASSIFICATION",
             "basis": ("M1.14 class OBJECT_OR_DIMENSION_CANDIDATE / SOLID for the "
                       "edge groups; contained HIDDEN_LINE_CANDIDATE paths are "
                       "reported as hidden-edge evidence"),
             "source_ids": path_ids,
             "classifications": [path_by_id[path_id]["classification"]
                                 for path_id in path_ids]},
        ]
        text_associations = []
        if mark:
            text_associations.append({
                "association": "MEMBER_MARK",
                "segment_ids": [segment["segment_id"]
                                for segment in nearest_mark["segments"]],
                "printed_text": mark,
                "distance_pt": round(nearest_distance or 0.0, 4),
                "confidence": "MODERATE",
            })
        unresolved = [
            "The group is a candidate linear member; its structural role is not "
            "independently established from structural design drawings.",
            ("The material-schedule section description is a text association, not "
             "an independently verified section property.") if possible_type else "",
            "The exact member ends, connections and any plate/cleat membership "
            "remain unresolved.",
        ]
        if mark == "006X" and orientation == "H":
            unresolved.append(
                "Two horizontal groups share the 006X label; whether the upper "
                "group is a separate member, a plan view, or the same member shown "
                "twice is unresolved.")
        object_record = new_object(
            f"A007-P7-OBJ-{len(objects) + 1:04d}",
            candidate_type,
            "CANDIDATE",
            "MODERATE",
            ("long-line pairing is observed geometry; member type is a candidate "
             "and any schedule type is a text association"),
            path_ids,
            evidence,
            text_associations,
            possible_interpretations=(
                ["linear structural member candidate",
                 "one representation of a member in a plan/elevation pair "
                 "(horizontal group; unresolved)"]
                if orientation == "H" else
                ["linear structural member candidate",
                 "vertical member or column candidate (unresolved)"]),
            unresolved_questions=[question for question in unresolved if question],
            schedule_mark_association=schedule_association,
            extra={
                "candidate_geometry": {
                    "axis": axes,
                    "edge_line_groups": [
                        {"offset_pt": round(group["offset"], 4),
                         "span_pt": [round(group["span"][0], 4),
                                     round(group["span"][1], 4)],
                         "path_count": group["count"]}
                        for group in (left, right)],
                    "center_display_pt": [round(center[0], 4),
                                          round(center[1], 4)],
                },
                "possible_section_type_from_schedule": possible_type,
                "schedule_type_confidence": "LOW" if possible_type else None,
            },
        )
        member_objects.append(object_record)

    # ---- 2. Boxed mark labels. ----
    for group in mark_groups:
        text_box = group["bbox_display_pt"]
        candidates = [
            path for path in main_paths
            if path["path_id"] not in assigned
            and 3.0 <= _max_dim(path) < 25.0
            and _bbox_overlap(_bbox(path), text_box, margin=5.0)
        ]
        if len(candidates) < 2:
            continue
        evidence = [
            {"evidence_class": "TEXT_ASSOCIATION",
             "basis": ("source paths form a small box around the printed mark "
                       f"{group['printed_text']!r}"),
             "source_ids": [segment["segment_id"] for segment in group["segments"]]},
            {"evidence_class": "OBSERVED_GEOMETRY",
             "basis": (f"{len(candidates)} small paths within 5 pt of the mark "
                       "text box"),
             "source_ids": [path["path_id"] for path in candidates]},
        ]
        new_object(
            f"A007-P7-OBJ-{len(objects) + 1:04d}",
            "LABEL_BOX_CANDIDATE",
            "CANDIDATE",
            "HIGH",
            "the box is observed around a source text mark; it carries no "
            "engineering meaning",
            [path["path_id"] for path in candidates],
            evidence,
            [{"association": "LABEL_BOX",
              "segment_ids": [segment["segment_id"]
                              for segment in group["segments"]],
              "printed_text": group["printed_text"],
              "distance_pt": 0.0,
              "confidence": "HIGH"}],
            possible_interpretations=["graphic box or outline around a mark label"],
            unresolved_questions=["The box is not evidence of a physical object."],
        )

    # ---- 3. Left-joint plate reference and right connection candidates. ----
    plate_paths = [
        path for path in main_paths
        if path["path_id"] not in assigned
        and _max_dim(path) <= 40.0
        and path["classification"] in (
            "OBJECT_OR_DIMENSION_CANDIDATE", "HIDDEN_LINE_CANDIDATE",
            "SECTION_INDICATOR_CANDIDATE")
        and _bbox_overlap(_bbox(path), PRIOR_PLATE_BBOX, margin=2.0)
    ]
    if plate_paths:
        new_object(
            f"A007-P7-OBJ-{len(objects) + 1:04d}",
            "PLATE_CANDIDATE",
            "CANDIDATE",
            "MODERATE",
            ("prior reviewed plate evidence places a plate at this joint; this "
             "layer only cites the overlapping M1.14 paths"),
            [path["path_id"] for path in plate_paths],
            [
                {"evidence_class": "PRIOR_REVIEW_EVIDENCE",
                 "basis": ("a007_plate_interpretation FEATURE_ID "
                           "A007-P7-PLATE-EVIDENCE-0001 records a physical plate "
                           "at the left joint; its main-elevation display bbox is "
                           f"{list(PRIOR_PLATE_BBOX)}"),
                 "source_ids": ["A007-P7-PLATE-EVIDENCE-0001"]},
                {"evidence_class": "INVENTORY_CLASSIFICATION",
                 "basis": ("overlapping M1.14 graphic classifications are "
                           "preserved; some plate strokes may be mislabelled "
                           "section/hidden candidates by proximity"),
                 "source_ids": [path["path_id"] for path in plate_paths],
                 "classifications": [path["classification"]
                                     for path in plate_paths]},
            ],
            possible_interpretations=[
                "physical plate at the left joint (prior reviewed evidence)",
                "gusset or connection plate (functional role unconfirmed)",
                "section/indicator strokes mislabelled by proximity (inventory)",
            ],
            unresolved_questions=[
                "Plate mark, thickness, profile completeness, dimensions and weld "
                "specification remain unresolved.",
                "The overlapping paths include section/hidden candidates; the exact "
                "plate outline is not re-derived here.",
            ],
            prior_review_reference="a007_plate_interpretation/A007-P7-PLATE-EVIDENCE-0001",
        )

    right_region = (520.0, 260.0, 610.0, 320.0)
    right_candidates = [
        path for path in main_paths
        if path["path_id"] not in assigned
        and 2.0 <= _max_dim(path) <= 80.0
        and path["classification"] in (
            "OBJECT_OR_DIMENSION_CANDIDATE", "HIDDEN_LINE_CANDIDATE")
        and _bbox_overlap(_bbox(path), right_region)
    ]
    if right_candidates:
        new_object(
            f"A007-P7-OBJ-{len(objects) + 1:04d}",
            "CONNECTION_OR_PLATE_CANDIDATE",
            "UNRESOLVED",
            "UNRESOLVED",
            "small joint-region paths are observed but their object role is not "
            "established",
            [path["path_id"] for path in right_candidates],
            [{"evidence_class": "OBSERVED_GEOMETRY",
              "basis": (f"{len(right_candidates)} small paths in the right-joint "
                        "region; no closed object or explicit label"),
              "source_ids": [path["path_id"] for path in right_candidates]},
             {"evidence_class": "UNRESOLVED_EVIDENCE",
              "basis": "possible plate, cleat, section cut or symbol geometry",
              "source_ids": [path["path_id"] for path in right_candidates]}],
            possible_interpretations=[
                "connection plate or cleat candidate",
                "section-cut geometry candidate",
                "symbol or annotation geometry",
            ],
            unresolved_questions=[
                "The object type, outline, connections and any plate/cleat role are "
                "unresolved.",
                "No schedule mark is linked to this group.",
            ],
        )

    # ---- 4. Dense tiny-mark clusters. ----
    tiny_paths = [
        path for path in main_paths
        if path["path_id"] not in assigned and _max_dim(path) < 2.5
        and path["classification"] == "OBJECT_OR_DIMENSION_CANDIDATE"
        and path.get("line_role") == "SOLID"]
    cells: dict[tuple[int, int], list[Mapping[str, Any]]] = defaultdict(list)
    for path in tiny_paths:
        box = _bbox(path)
        cells[(int(((box[0] + box[2]) / 2) // 4),
               int(((box[1] + box[3]) / 2) // 4))].append(path)
    dense_cells = {key: paths for key, paths in cells.items() if len(paths) >= 12}
    # Merge adjacent dense cells into one cluster.
    cell_keys = list(dense_cells)
    parent = {key: key for key in cell_keys}

    def find(key):
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    def union(left, right):
        left, right = find(left), find(right)
        if left != right:
            parent[right] = left

    for index, left in enumerate(cell_keys):
        for right in cell_keys[index + 1:]:
            if abs(left[0] - right[0]) <= 1 and abs(left[1] - right[1]) <= 1:
                union(left, right)
    clusters: dict[Any, list[Mapping[str, Any]]] = defaultdict(list)
    for key in cell_keys:
        clusters[find(key)].extend(dense_cells[key])
    for cluster_paths in sorted(clusters.values(),
                                key=lambda items: _bbox_union(
                                    [_bbox(path) for path in items])):
        cluster_bbox = _bbox_union([_bbox(path) for path in cluster_paths])
        if len(cluster_paths) < 12:
            continue
        new_object(
            f"A007-P7-OBJ-{len(objects) + 1:04d}",
            "DENSE_MARK_CLUSTER_CANDIDATE",
            "UNRESOLVED",
            "UNRESOLVED",
            "many tiny paths occupy a small area; the mark meaning is not "
            "established",
            [path["path_id"] for path in cluster_paths],
            [{"evidence_class": "GEOMETRIC_PATTERN",
              "basis": (f"{len(cluster_paths)} paths with max dimension <2.5 pt "
                        f"inside a {cluster_bbox[2] - cluster_bbox[0]:.2f} x "
                        f"{cluster_bbox[3] - cluster_bbox[1]:.2f} pt cluster"),
              "source_ids": [path["path_id"] for path in cluster_paths]}],
            possible_interpretations=[
                "weld symbol candidate (not established)",
                "bolt/hole mark candidate (not established)",
                "section tick or other small drawing symbol (not established)",
            ],
            unresolved_questions=[
                "The cluster meaning is unresolved; no legend, specification or "
                "explicit label establishes a bolt, hole or weld.",
            ],
        )

    # ---- 5. Filled-mark clusters, grouped by the member/plate they sit on. ----
    filled_paths = [path for path in main_paths
                    if path["path_id"] not in assigned
                    and path["classification"] == "FILLED_MARK_CANDIDATE"]
    member_boxes = [(record["object_id"],
                     record["geometry"]["bbox_display_pt"])
                    for record in member_objects]
    plate_record = next((record for record in objects
                         if record["candidate_type"] == "PLATE_CANDIDATE"), None)
    filled_groups: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for path in filled_paths:
        box = _bbox(path)
        center = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
        related = None
        if plate_record:
            plate_box = plate_record["geometry"]["bbox_display_pt"]
            if (plate_box[0] - 2 <= center[0] <= plate_box[2] + 2
                    and plate_box[1] - 2 <= center[1] <= plate_box[3] + 2):
                related = plate_record["object_id"]
        if related is None:
            for object_id, member_box in member_boxes:
                if (member_box[0] - 1 <= center[0] <= member_box[2] + 1
                        and member_box[1] - 1 <= center[1] <= member_box[3] + 1):
                    related = object_id
                    break
        filled_groups[related or "UNASSIGNED"].append(path)
    for related in sorted(filled_groups, key=lambda key: (key == "UNASSIGNED", key)):
        group_paths = filled_groups[related]
        bbox = _bbox_union([_bbox(path) for path in group_paths])
        if related != "UNASSIGNED":
            related_type = next(
                record["candidate_type"] for record in objects
                if record["object_id"] == related)
            basis = (f"{len(group_paths)} filled marks lie on or within the "
                     f"{related_type} {related}; they form a repeated mark pattern")
        else:
            basis = (f"{len(group_paths)} filled marks are not contained by a "
                     "member or plate candidate")
        new_object(
            f"A007-P7-OBJ-{len(objects) + 1:04d}",
            "FILLED_MARK_CLUSTER_CANDIDATE",
            "UNRESOLVED",
            "UNRESOLVED",
            "filled marks are observed; their meaning is not established",
            [path["path_id"] for path in group_paths],
            [{"evidence_class": "INVENTORY_CLASSIFICATION",
              "basis": ("M1.14 class FILLED_MARK_CANDIDATE; filled source paths "
                        "retained as symbols, not promoted to holes or bolts"),
              "source_ids": [path["path_id"] for path in group_paths]},
             {"evidence_class": "UNRESOLVED_EVIDENCE",
              "basis": basis,
              "source_ids": [path["path_id"] for path in group_paths]}],
            possible_interpretations=[
                "bolt/hole mark candidate (not established)",
                "weld or connection symbol candidate (not established)",
                "unknown filled drawing symbol",
            ],
            unresolved_questions=[
                "The filled mark meaning, size and any bolt/hole relationship are "
                "unresolved; no bolt or hole is inferred.",
                "Whether the repeated marks share one symbol meaning is unresolved.",
            ],
            extra={
                "related_object_id": (related if related != "UNASSIGNED" else None),
                "cluster_bbox_display_pt": [round(value, 4) for value in bbox],
            },
        )

    # ---- 6. Dimension and extension groups. ----
    dimension_paths = [path for path in main_paths
                       if path["path_id"] not in assigned
                       and path["classification"] == "DIMENSION_OR_EXTENSION_CANDIDATE"]
    dimension_groups = _component_groups(dimension_paths, tolerance=3.0)
    for group_paths in sorted(dimension_groups,
                              key=lambda items: _bbox_union(
                                  [_bbox(path) for path in items])):
        bbox = _bbox_union([_bbox(path) for path in group_paths])
        associated = []
        for group in dimension_text_groups:
            distance = _bbox_distance(bbox, group["bbox_display_pt"])
            if distance <= 30.0:
                associated.append((group, distance))
        associated.sort(key=lambda item: item[1])
        text_associations = [{
            "association": "DIMENSION_VALUE",
            "segment_ids": [segment["segment_id"]
                            for segment in group["segments"]],
            "printed_text": group["printed_text"],
            "distance_pt": round(distance, 4),
            "confidence": "MODERATE",
        } for group, distance in associated]
        new_object(
            f"A007-P7-OBJ-{len(objects) + 1:04d}",
            "DIMENSION_OR_EXTENSION_GROUP",
            "CANDIDATE",
            "MODERATE" if associated else "LOW",
            ("dimension/extension geometry is an inventory graphic role; any "
             "printed value is a text association, not an engineering conversion"),
            [path["path_id"] for path in group_paths],
            [{"evidence_class": "INVENTORY_CLASSIFICATION",
              "basis": ("M1.14 class DIMENSION_OR_EXTENSION_CANDIDATE; dimension "
                        "versus extension role and exact endpoints are not "
                        "resolved"),
              "source_ids": [path["path_id"] for path in group_paths]}]
            + ([{"evidence_class": "TEXT_ASSOCIATION",
                 "basis": (
                     f"{len(associated)} printed dimension text group(s) within "
                     "30 pt: " + ", ".join(
                         f"{group['printed_text']!r} at {distance:.3f} pt"
                         for group, distance in associated)),
                 "source_ids": [segment["segment_id"]
                                for group, _ in associated
                                for segment in group["segments"]]}]
               if associated else []),
            text_associations,
            possible_interpretations=[
                "dimension line with extension lines",
                "extension-line geometry only",
            ],
            unresolved_questions=[
                "Dimension versus extension role and the exact measured extent are "
                "unresolved.",
                ("The printed values keep the drawing text; their unit basis is not "
                 "independently established."),
            ],
            extra={
                "printed_dimension_texts": [group["printed_text"]
                                            for group, _ in associated] or None,
                "unit_status": "not independently established",
            },
        )

    # ---- 7. Leader annotations. ----
    leader_paths = [path for path in main_paths
                    if path["path_id"] not in assigned
                    and path["classification"] == "LEADER_CANDIDATE"]
    for group_paths in sorted(_component_groups(leader_paths, tolerance=1.5),
                              key=lambda items: _bbox_union(
                                  [_bbox(path) for path in items])):
        bbox = _bbox_union([_bbox(path) for path in group_paths])
        nearest = None
        nearest_distance = None
        for segment in segments:
            text = segment["decoded_text"].strip()
            if text not in ANNOTATION_TEXTS:
                continue
            distance = _bbox_distance(bbox, _text_bbox(segment))
            if nearest_distance is None or distance < nearest_distance:
                nearest = segment
                nearest_distance = distance
        text_associations = []
        if nearest and nearest_distance is not None and nearest_distance <= 40.0:
            text_associations.append({
                "association": "ANNOTATION",
                "segment_ids": [nearest["segment_id"]],
                "printed_text": nearest["decoded_text"].strip(),
                "distance_pt": round(nearest_distance, 4),
                "confidence": "MODERATE",
            })
        new_object(
            f"A007-P7-OBJ-{len(objects) + 1:04d}",
            "LEADER_ANNOTATION_CANDIDATE",
            "CANDIDATE",
            "MODERATE",
            "leader geometry is an inventory graphic role; the annotation meaning "
            "is not established",
            [path["path_id"] for path in group_paths],
            [{"evidence_class": "INVENTORY_CLASSIFICATION",
              "basis": "M1.14 class LEADER_CANDIDATE",
              "source_ids": [path["path_id"] for path in group_paths]}]
            + ([{"evidence_class": "TEXT_ASSOCIATION",
                 "basis": (f"nearest annotation text is "
                           f"{nearest['decoded_text'].strip()!r} at "
                           f"{nearest_distance:.3f} pt"),
                 "source_ids": [nearest["segment_id"]]}]
               if text_associations else []),
            text_associations,
            possible_interpretations=["leader to an annotation"],
            unresolved_questions=[
                "The annotation's engineering meaning is unresolved; no weld size, "
                "bolt or hole is inferred.",
            ],
        )

    # ---- 7b. Weld annotation text (no weld symbol or size is inferred). ----
    weld_segments = [segment for segment in segments
                     if segment["decoded_text"].strip() == "WELDING TYP BOTH SIDES"]
    if weld_segments:
        new_object(
            f"A007-P7-OBJ-{len(objects) + 1:04d}",
            "WELD_ANNOTATION_CANDIDATE",
            "CANDIDATE",
            "MODERATE",
            "the annotation text is source text; weld size, type and symbol geometry "
            "are not established",
            [],
            [{"evidence_class": "TEXT_ASSOCIATION",
              "basis": ("M1.18 text segment WELDING TYP BOTH SIDES; no weld symbol "
                        "or size is inferred"),
              "source_ids": [segment["segment_id"]
                             for segment in weld_segments]}],
            [{"association": "WELD_ANNOTATION",
              "segment_ids": [segment["segment_id"]
                              for segment in weld_segments],
              "printed_text": "WELDING TYP BOTH SIDES",
              "distance_pt": 0.0,
              "confidence": "MODERATE"}],
            possible_interpretations=[
                "weld annotation text",
                "weld symbol geometry is present nearby but is not isolated here",
            ],
            unresolved_questions=[
                "Weld size, weld type, symbol interpretation and applicability are "
                "unresolved; no weld requirement is inferred.",
            ],
            extra={"weld_details": "not established"},
        )

    # ---- 8. Section indicators. ----
    section_paths = [path for path in main_paths
                     if path["path_id"] not in assigned
                     and path["classification"] == "SECTION_INDICATOR_CANDIDATE"]
    section_label_segments = [segment for segment in segments
                              if segment["decoded_text"].strip() in ("A", "B")]
    for group_paths in sorted(_component_groups(section_paths, tolerance=2.0),
                              key=lambda items: _bbox_union(
                                  [_bbox(path) for path in items])):
        bbox = _bbox_union([_bbox(path) for path in group_paths])
        nearest = None
        nearest_distance = None
        for segment in section_label_segments:
            distance = _bbox_distance(bbox, _text_bbox(segment))
            if nearest_distance is None or distance < nearest_distance:
                nearest = segment
                nearest_distance = distance
        text_associations = []
        if nearest and nearest_distance is not None and nearest_distance <= 40.0:
            text_associations.append({
                "association": "SECTION_LABEL",
                "segment_ids": [nearest["segment_id"]],
                "printed_text": nearest["decoded_text"].strip(),
                "distance_pt": round(nearest_distance, 4),
                "confidence": "MODERATE",
            })
        new_object(
            f"A007-P7-OBJ-{len(objects) + 1:04d}",
            "SECTION_INDICATOR_CANDIDATE",
            "CANDIDATE",
            "MODERATE",
            "section-indicator geometry and an A/B text label are associated; the "
            "exact section cut is not resolved",
            [path["path_id"] for path in group_paths],
            [{"evidence_class": "INVENTORY_CLASSIFICATION",
              "basis": "M1.14 class SECTION_INDICATOR_CANDIDATE",
              "source_ids": [path["path_id"] for path in group_paths]}]
            + ([{"evidence_class": "TEXT_ASSOCIATION",
                 "basis": (f"nearest A/B text is "
                           f"{nearest['decoded_text'].strip()!r} at "
                           f"{nearest_distance:.3f} pt"),
                 "source_ids": [nearest["segment_id"]]}]
               if text_associations else []),
            text_associations,
            possible_interpretations=["section indicator or section cut marker"],
            unresolved_questions=[
                "The exact section cut location and direction remain unresolved.",
            ],
        )

    # ---- 9. Context objects for the other views. ----
    view_boxes = {
        "MATERIAL_SCHEDULE": SCHEDULE_BOX,
        "TITLE_BLOCK": TITLE_BLOCK_BOX,
        "SHEET_BORDER": SHEET_BORDER_BOX,
        "SECTION_A_A": SECTION_A_BOX,
        "SECTION_B_B": SECTION_B_BOX,
        "ENLARGED_DETAIL": DETAIL_BOX,
    }
    view_text_roles = {
        "MATERIAL_SCHEDULE": ("MATERIAL_SCHEDULE_ROW", "TOTAL_ROW"),
        "TITLE_BLOCK": ("TITLE_BLOCK_BT_",),
        "ENLARGED_DETAIL": (),
        "SECTION_A_A": (),
        "SECTION_B_B": (),
        "SHEET_BORDER": (),
    }
    for view, box in view_boxes.items():
        context_paths = [path for path in paths
                         if path["view"] == view
                         and path["path_id"] not in assigned]
        if not context_paths:
            continue
        linked_segments = []
        for segment in segments:
            tags = segment.get("area_tags", ())
            if any(any(tag.startswith(prefix) for prefix in
                       view_text_roles.get(view, ())) for tag in tags):
                linked_segments.append(segment)
                continue
            if view == "ENLARGED_DETAIL":
                if _bbox_overlap(_text_bbox(segment), DETAIL_BOX):
                    linked_segments.append(segment)
            elif view == "SECTION_A_A" and segment["decoded_text"].strip() == "SECTION A-A":
                linked_segments.append(segment)
            elif view == "SECTION_B_B" and segment["decoded_text"].strip() == "SECTION B-B":
                linked_segments.append(segment)
        new_object(
            f"A007-P7-OBJ-{len(objects) + 1:04d}",
            "DRAWING_CONTEXT",
            "CONTEXT",
            "HIGH",
            "the view and its source paths are observed; no engineering meaning is "
            "assigned",
            [path["path_id"] for path in context_paths],
            [{"evidence_class": "OBSERVED_GEOMETRY",
              "basis": (f"{len(context_paths)} paths assigned to the {view} view "
                        "by the M1.14 view box"),
              "source_ids": [path["path_id"] for path in context_paths]}],
            [{"association": "CONTEXT_TEXT",
              "segment_ids": [segment["segment_id"]
                              for segment in linked_segments],
              "printed_text": " | ".join(segment["decoded_text"].strip()
                                         for segment in linked_segments),
              "distance_pt": 0.0,
              "confidence": "HIGH"}] if linked_segments else [],
            possible_interpretations=["drawing context, not a physical object"],
            unresolved_questions=["This context does not identify a physical object."],
            extra={"view": view, "context_box_display_pt": list(box)},
        )

    # ---- 10. Text-only context for any text not yet linked. ----
    linked_segments = {
        segment_id for record in objects
        for segment_id in record["source_text_segment_ids"]}
    unlinked_segments = [segment for segment in segments
                         if segment["segment_id"] not in linked_segments]
    context_by_view = {record.get("view"): record for record in objects
                       if record["candidate_type"] == "DRAWING_CONTEXT"}

    def add_context_text(record: dict[str, Any],
                         context_segments: Sequence[Mapping[str, Any]]) -> None:
        ids = [segment["segment_id"] for segment in context_segments]
        record["source_text_segment_ids"] = sorted(
            set(record["source_text_segment_ids"]) | set(ids))
        record["text_associations"].append({
            "association": "CONTEXT_TEXT",
            "segment_ids": ids,
            "printed_text": " | ".join(segment["decoded_text"].strip()
                                       for segment in context_segments),
            "distance_pt": 0.0,
            "confidence": "HIGH",
        })

    sheet_text_segments: list[Mapping[str, Any]] = []
    for segment in unlinked_segments:
        bbox = _text_bbox(segment)
        target_view = None
        if _bbox_overlap(bbox, SCHEDULE_BOX) and bbox[1] >= 45.0:
            target_view = "MATERIAL_SCHEDULE"
        elif bbox[1] >= TITLE_BLOCK_BOX[1]:
            target_view = "TITLE_BLOCK"
        elif _bbox_overlap(bbox, DETAIL_BOX):
            target_view = "ENLARGED_DETAIL"
        elif _bbox_overlap(bbox, SECTION_A_BOX):
            target_view = "SECTION_A_A"
        elif _bbox_overlap(bbox, SECTION_B_BOX):
            target_view = "SECTION_B_B"
        target = context_by_view.get(target_view) if target_view else None
        if target is not None:
            add_context_text(target, [segment])
        else:
            sheet_text_segments.append(segment)
    if sheet_text_segments:
        new_object(
            f"A007-P7-OBJ-{len(objects) + 1:04d}",
            "DRAWING_CONTEXT",
            "CONTEXT",
            "HIGH",
            "text exists in the source text layer; it is context, not an object",
            [],
            [{"evidence_class": "TEXT_ASSOCIATION",
              "basis": ("M1.18 source text segments not linked to a geometric "
                        "candidate or view context; retained as sheet text context"),
              "source_ids": [segment["segment_id"]
                             for segment in sheet_text_segments]}],
            [{"association": "CONTEXT_TEXT",
              "segment_ids": [segment["segment_id"]
                              for segment in sheet_text_segments],
              "printed_text": " | ".join(segment["decoded_text"].strip()
                                         for segment in sheet_text_segments),
              "distance_pt": 0.0,
              "confidence": "HIGH"}],
            possible_interpretations=["drawing text context"],
            unresolved_questions=["This text context does not identify a physical object."],
            extra={"view": "SHEET_TEXT"},
        )

    # ---- 11. Remaining main-elevation paths: unresolved aggregates. ----
    remaining_main = [path for path in main_paths
                      if path["path_id"] not in assigned]
    families: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for path in remaining_main:
        classification = path["classification"]
        if classification == "OBJECT_OR_DIMENSION_CANDIDATE":
            family = "OBJECT_OR_DIMENSION_GEOMETRY"
        elif classification == "HIDDEN_LINE_CANDIDATE":
            family = "HIDDEN_EDGE_GEOMETRY"
        elif classification == "CENTRE_LINE_CANDIDATE":
            family = "CENTRE_LINE_GEOMETRY"
        elif classification == "FILLED_MARK_CANDIDATE":
            family = "FILLED_MARK_GEOMETRY"
        elif classification == "DIMENSION_OR_EXTENSION_CANDIDATE":
            family = "DIMENSION_OR_EXTENSION_GEOMETRY"
        elif classification == "LEADER_CANDIDATE":
            family = "LEADER_GEOMETRY"
        elif classification == "SECTION_INDICATOR_CANDIDATE":
            family = "SECTION_INDICATOR_GEOMETRY"
        else:
            family = "UNRESOLVED_GEOMETRY"
        families[family].append(path)
    for family in sorted(families):
        group_paths = families[family]
        new_object(
            f"A007-P7-OBJ-{len(objects) + 1:04d}",
            "UNRESOLVED_GEOMETRY_AGGREGATE",
            "UNRESOLVED",
            "UNRESOLVED",
            "paths remain after the explicit candidate rules; they are preserved "
            "as unresolved drawing geometry",
            [path["path_id"] for path in group_paths],
            [{"evidence_class": "UNRESOLVED_EVIDENCE",
              "basis": (f"{len(group_paths)} remaining main-elevation paths in the "
                        f"{family} family; no candidate object rule established a "
                        "role"),
              "source_ids": [path["path_id"] for path in group_paths]}],
            possible_interpretations=["unresolved drawing geometry"],
            unresolved_questions=[
                "The role of these paths is unresolved; no component is claimed.",
            ],
            extra={"role_family": family},
        )

    # ---- 11. Path roles. ----
    object_by_path = assigned
    object_by_id = {record["object_id"]: record for record in objects}
    path_roles = []
    for path in sorted(paths, key=lambda item: item["path_id"]):
        path_id = path["path_id"]
        object_id = object_by_path.get(path_id)
        if object_id:
            linked_object = object_by_id[object_id]
            if linked_object["candidate_type"] == "DRAWING_CONTEXT":
                role = "DRAWING_CONTEXT_GEOMETRY"
            elif linked_object["candidate_type"] == "UNRESOLVED_GEOMETRY_AGGREGATE":
                role = "UNRESOLVED_GEOMETRY"
            else:
                role = "CANDIDATE_OBJECT_GEOMETRY"
        elif path["view"] == "MATERIAL_SCHEDULE":
            role = "SCHEDULE_TABLE_GEOMETRY"
        elif path["view"] == "TITLE_BLOCK":
            role = "TITLE_BLOCK_GEOMETRY"
        elif path["view"] == "SHEET_BORDER":
            role = "SHEET_BORDER_GEOMETRY"
        elif path["view"] in ("SECTION_A_A", "SECTION_B_B"):
            role = "SECTION_VIEW_GEOMETRY"
        elif path["view"] == "ENLARGED_DETAIL":
            role = "DETAIL_VIEW_GEOMETRY"
        elif path["classification"] == "DIMENSION_OR_EXTENSION_CANDIDATE":
            role = "DIMENSION_OR_EXTENSION_GEOMETRY"
        elif path["classification"] == "LEADER_CANDIDATE":
            role = "LEADER_GEOMETRY"
        elif path["classification"] == "SECTION_INDICATOR_CANDIDATE":
            role = "SECTION_INDICATOR_GEOMETRY"
        elif path["classification"] == "FILLED_MARK_CANDIDATE":
            role = "FILLED_MARK_GEOMETRY"
        elif path["classification"] == "CENTRE_LINE_CANDIDATE":
            role = "CENTRE_LINE_GEOMETRY"
        elif path["classification"] == "HIDDEN_LINE_CANDIDATE":
            role = "HIDDEN_EDGE_GEOMETRY"
        else:
            role = "UNRESOLVED_GEOMETRY"
        path_roles.append({
            "path_id": path_id,
            "role": role,
            "object_id": object_id,
            "view": path["view"],
            "original_classification": path["classification"],
            "line_role": path.get("line_role"),
            "coverage_status": path.get("coverage_status"),
            "requires_human_review": path.get("requires_human_review"),
            "display_bbox_pt": [round(value, 4)
                                for value in _bbox(path)],
            "operator_start": path["operator_start"],
            "operator_end": path["operator_end"],
            "provenance": {
                "source_sha256": SOURCE_SHA256,
                "m1_14_fingerprint": M1_14_FINGERPRINT,
                "operator_range": [path["operator_start"],
                                   path["operator_end"]],
            },
        })

    # ---- 12. Text roles. ----
    object_by_segment: dict[str, str] = {}
    for object_record in objects:
        for segment_id in object_record["source_text_segment_ids"]:
            object_by_segment.setdefault(segment_id, object_record["object_id"])
    # Context/schedule/title text not already linked.
    context_by_view = {record.get("view"): record["object_id"]
                       for record in objects
                       if record["candidate_type"] == "DRAWING_CONTEXT"}
    dimension_segment_ids = {segment["segment_id"]
                             for group in dimension_text_groups
                             for segment in group["segments"]}
    mark_segment_ids = {segment["segment_id"]
                        for group in mark_groups
                        for segment in group["segments"]}
    text_roles = []
    for segment in sorted(segments, key=lambda item: item["segment_id"]):
        segment_id = segment["segment_id"]
        text = segment["decoded_text"].strip()
        tags = segment.get("area_tags", ())
        bbox = _text_bbox(segment)
        object_id = object_by_segment.get(segment_id)
        if any(tag.startswith("MATERIAL_SCHEDULE_ROW") for tag in tags):
            role = "SCHEDULE_ROW_TEXT"
            object_id = object_id or context_by_view.get("MATERIAL_SCHEDULE")
        elif any(tag.startswith("TOTAL_ROW") for tag in tags):
            role = "TOTAL_ROW_TEXT"
            object_id = object_id or context_by_view.get("MATERIAL_SCHEDULE")
        elif any(tag.startswith("TITLE_BLOCK") for tag in tags):
            role = "TITLE_BLOCK_TEXT"
            object_id = object_id or context_by_view.get("TITLE_BLOCK")
        elif segment_id in dimension_segment_ids:
            role = "DIMENSION_VALUE"
        elif segment_id in mark_segment_ids:
            role = "MEMBER_MARK"
        elif text in ("A", "B") and object_id:
            role = "SECTION_LABEL"
        elif text in ANNOTATION_TEXTS:
            role = ("WELD_ANNOTATION"
                    if text.startswith("WELDING") else "ANNOTATION")
            object_id = object_id or context_by_view.get("ENLARGED_DETAIL")
        elif _bbox_overlap(_text_bbox(segment), DETAIL_BOX):
            role = "DETAIL_ANNOTATION"
            object_id = object_id or context_by_view.get("ENLARGED_DETAIL")
        elif text in ("SECTION A-A", "SECTION B-B"):
            role = "SECTION_VIEW_TITLE"
            object_id = object_id or context_by_view.get(
                "SECTION_A_A" if text.endswith("A-A") else "SECTION_B_B")
        elif _bbox_overlap(bbox, TITLE_BLOCK_BOX):
            role = "TITLE_BLOCK_TEXT"
        elif _bbox_overlap(bbox, SCHEDULE_BOX) and bbox[1] >= 45.0:
            role = "SCHEDULE_HEADER_TEXT"
        elif _bbox_overlap(bbox, DETAIL_BOX):
            role = "DETAIL_ANNOTATION"
        elif text in ("A0", "A1", "A2", "A3") and bbox[1] < 60.0:
            role = "SHEET_IDENTIFIER_TEXT"
        else:
            role = "DRAWING_TEXT"
        text_roles.append({
            "segment_id": segment_id,
            "text": segment["decoded_text"],
            "text_role": role,
            "object_id": object_id,
            "view": ("MATERIAL_SCHEDULE"
                     if any(tag.startswith(("MATERIAL_SCHEDULE_ROW", "TOTAL_ROW"))
                            for tag in tags)
                     else "TITLE_BLOCK"
                     if any(tag.startswith("TITLE_BLOCK") for tag in tags)
                     else "ENLARGED_DETAIL"
                     if _bbox_overlap(_text_bbox(segment), DETAIL_BOX)
                     else "MAIN_ELEVATION"),
            "origin_display_pt": [round(value, 4)
                                  for value in segment["origin_display_pt"]],
            "decoding_status": segment["decoding_status"],
            "operator_index": segment["operator_index"],
            "raw_bytes_sha256": segment["raw_bytes_sha256"],
            "provenance": {
                "source_sha256": SOURCE_SHA256,
                "m1_18_fingerprint": M1_18_FINGERPRINT,
                "segment_id": segment_id,
            },
        })

    # ---- 13. Coverage and unresolved register. ----
    assigned_ids = set(object_by_path)
    missing = sorted(all_path_ids - assigned_ids)
    duplicated = sorted(
        path_id for path_id, count in Counter(
            path_id for record in objects
            for path_id in record["source_path_ids"]).items() if count > 1)
    text_missing = sorted(set(segment_by_id) - {role["segment_id"]
                                                for role in text_roles})
    unresolved_objects = [record for record in objects
                          if record["confidence"] in ("LOW", "UNRESOLVED")
                          or record["status"] == "UNRESOLVED"]
    counts_by_type = Counter(record["candidate_type"] for record in objects)
    counts_by_confidence = Counter(record["confidence"] for record in objects)
    unresolved_register = []
    for record in objects:
        if record["status"] != "CONTEXT" and record["unresolved_questions"]:
            unresolved_register.append({
                "object_id": record["object_id"],
                "candidate_type": record["candidate_type"],
                "confidence": record["confidence"],
                "questions": list(record["unresolved_questions"]),
            })
    result = {
        "schema": SCHEMA,
        "version": VERSION,
        "source": {
            "file": "ASSY.pdf",
            "path": str(Path(geometry.get("source", {}).get("path", ""))),
            "sha256": SOURCE_SHA256,
            "page_number": 7,
            "rotation_deg": 90,
        },
        "inputs": {
            "m1_14": {"fingerprint": M1_14_FINGERPRINT,
                      "file_sha256": _check_sha(
                          geometry_path, M1_14_FILE_SHA256, "M1.14 inventory"),
                      "path_count": len(paths)},
            "m1_18": {"fingerprint": M1_18_FINGERPRINT,
                      "file_sha256": _check_sha(
                          text_path, M1_18_FILE_SHA256, "M1.18 inventory"),
                      "byte_string_count": len(segments)},
            "m1_19": {"pdf_sha256": m1_19_sha,
                      "path": str(m1_19_pdf_path)},
        },
        "scope": {
            "priority_view": "MAIN_ELEVATION",
            "main_elevation_box_pt": list(MAIN_ELEVATION_BOX),
            "other_views": sorted(view_boxes),
            "note": ("This is a drawing-object interpretation, not an "
                     "engineering-approved fabrication model."),
        },
        "objects": objects,
        "path_roles": path_roles,
        "text_roles": text_roles,
        "accounting": {
            "path_count": len(paths),
            "path_roles": len(path_roles),
            "paths_assigned_to_objects": len(assigned_ids),
            "missing_path_ids": missing,
            "duplicated_path_ids": duplicated,
            "text_segment_count": len(segments),
            "text_roles": len(text_roles),
            "missing_text_segment_ids": text_missing,
            "object_count": len(objects),
            "objects_by_type": dict(sorted(counts_by_type.items())),
            "objects_by_confidence": dict(sorted(counts_by_confidence.items())),
            "unresolved_object_count": len(unresolved_objects),
        },
        "unresolved_register": unresolved_register,
        "reviewer_decisions": {
            "default_status": "PENDING",
            "decisions": [],
            "written_to_database": False,
        },
        "limitations": [
            "The source drawing is reproduction evidence only; schedule marks are "
            "not independently derived from structural design drawings.",
            "No hole diameter, bolt size, weld size, plate thickness, connection "
            "geometry or engineering relationship is inferred.",
            "Observed geometry is distinguished from inferred physical objects; "
            "every object is a candidate or an unresolved group.",
            "Dimensions keep their printed text; unit basis and engineering meaning "
            "are not independently established.",
            "Filled marks and dense mark clusters are symbols with unresolved "
            "meaning; they are not called bolts, holes or welds.",
            "The M1.14, M1.18 and M1.19 artifacts, the geometry register, the plate "
            "interpretation and the frozen A007 specification are read-only.",
        ],
        "read_only": True,
        "engineering_approval": False,
        "fabrication_ready": False,
    }
    result["fingerprint"] = interpretation_fingerprint(result)
    return result


def interpretation_fingerprint(mapping: Mapping[str, Any]) -> str:
    payload = {key: value for key, value in mapping.items()
               if key != "fingerprint"}
    return hashlib.sha256(json.dumps(
        payload, sort_keys=True, separators=(",", ":"),
        ensure_ascii=False).encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------------------
# Writers.
# --------------------------------------------------------------------------------------
def write_interpretation(interpretation: Mapping[str, Any],
                         path: str | Path) -> Path:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(interpretation, indent=2,
                                 ensure_ascii=False) + "\n", encoding="utf-8")
    return output


def schema_document() -> dict[str, Any]:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": f"steelspec:{SCHEMA}",
        "title": "A007 drawing-object interpretation",
        "type": "object",
        "required": ["schema", "version", "source", "inputs", "objects",
                     "path_roles", "text_roles", "accounting",
                     "unresolved_register", "reviewer_decisions", "fingerprint"],
        "properties": {
            "schema": {"const": SCHEMA},
            "version": {"const": VERSION},
            "source": {"type": "object", "required": ["sha256", "page_number"]},
            "inputs": {"type": "object"},
            "objects": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["object_id", "candidate_type", "status",
                                 "confidence", "source_path_ids",
                                 "evidence", "unresolved_questions",
                                 "reviewer_decision", "provenance"],
                    "properties": {
                        "object_id": {"type": "string"},
                        "candidate_type": {"enum": list(OBJECT_TYPES)},
                        "status": {"enum": list(STATUSES)},
                        "confidence": {"enum": list(CONFIDENCE_LEVELS)},
                        "source_path_ids": {"type": "array",
                                            "items": {"type": "string"}},
                        "source_text_segment_ids": {"type": "array",
                                                    "items": {"type": "string"}},
                        "evidence_classes": {"type": "array",
                                             "items": {"enum": list(EVIDENCE_CLASSES)}},
                        "unresolved_questions": {"type": "array",
                                                 "items": {"type": "string"}},
                        "reviewer_decision": {
                            "type": "object",
                            "required": ["status"],
                            "properties": {
                                "status": {"type": "string"},
                                "reviewer": {"type": ["string", "null"]},
                                "note": {"type": ["string", "null"]},
                                "decided_at": {"type": ["string", "null"]},
                            },
                        },
                    },
                },
            },
            "path_roles": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["path_id", "role", "object_id",
                                 "original_classification", "provenance"],
                },
            },
            "text_roles": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["segment_id", "text_role", "object_id",
                                 "provenance"],
                },
            },
            "accounting": {"type": "object"},
            "unresolved_register": {"type": "array"},
            "reviewer_decisions": {"type": "object"},
            "fingerprint": {"type": "string"},
        },
    }


def write_schema(path: str | Path) -> Path:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(schema_document(), indent=2) + "\n",
                      encoding="utf-8")
    return output


def write_review_html(interpretation: Mapping[str, Any],
                      image_path: str | Path,
                      output_path: str | Path) -> Path:
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    image_name = Path(image_path).name
    payload = json.dumps(interpretation, ensure_ascii=False,
                         separators=(",", ":"))
    image_width, image_height = 3300, 2550
    scale = image_width / 792.0
    objects = interpretation["objects"]
    overlay = []
    for object_record in objects:
        if object_record["candidate_type"] == "DRAWING_CONTEXT":
            continue
        bbox = object_record["geometry"]["bbox_display_pt"]
        if bbox[2] <= bbox[0] and bbox[3] <= bbox[1]:
            continue
        color = {
            "PFC_MEMBER_CANDIDATE": "#1d6b3a",
            "LINEAR_MEMBER_CANDIDATE": "#2f6f4e",
            "PLATE_CANDIDATE": "#8a5a00",
            "CLEAT_OR_GUSSET_CANDIDATE": "#8a5a00",
            "CONNECTION_OR_PLATE_CANDIDATE": "#8a5a00",
            "LABEL_BOX_CANDIDATE": "#5c6470",
            "DENSE_MARK_CLUSTER_CANDIDATE": "#9b1c1c",
            "FILLED_MARK_CLUSTER_CANDIDATE": "#9b1c1c",
            "DIMENSION_OR_EXTENSION_GROUP": "#315f9b",
            "LEADER_ANNOTATION_CANDIDATE": "#6b4c9a",
            "SECTION_INDICATOR_CANDIDATE": "#a03b6b",
            "UNRESOLVED_GEOMETRY_AGGREGATE": "#777777",
        }.get(object_record["candidate_type"], "#555555")
        overlay.append({
            "id": object_record["object_id"],
            "x": bbox[0] * scale,
            "y": bbox[1] * scale,
            "w": max(2.0, (bbox[2] - bbox[0]) * scale),
            "h": max(2.0, (bbox[3] - bbox[1]) * scale),
            "color": color,
            "label": object_record["candidate_type"].replace("_", " "),
        })
    html_text = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>A007 M1.20 object interpretation</title>
<style>
 :root {{ --ink:#171a20; --muted:#5c6470; --line:#d9dee5; --bg:#f6f7f9; --card:#fff; }}
 * {{ box-sizing:border-box; }}
 body {{ margin:0; background:var(--bg); color:var(--ink);
   font:14px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", Arial, sans-serif; }}
 header {{ padding:18px 22px 10px; }}
 h1 {{ font-size:22px; margin:0 0 2px; }}
 .sub {{ color:var(--muted); }}
 .warn {{ background:#fbf0d8; color:#6b4a00; border:1px solid #e5cf9c;
   border-radius:8px; padding:10px 14px; margin:10px 0; font-size:13px; }}
 .layout {{ display:grid; grid-template-columns: minmax(0,1.35fr) minmax(360px,1fr);
   gap:16px; padding:0 22px 40px; align-items:start; }}
 .viewer {{ background:var(--card); border:1px solid var(--line); border-radius:10px;
   padding:10px; position:sticky; top:10px; }}
 .canvas {{ position:relative; overflow:auto; max-height:78vh; border-radius:6px;
   background:white; }}
 .canvas img {{ display:block; width:100%; height:auto; }}
 svg {{ position:absolute; inset:0; width:100%; height:100%; }}
 rect.obj {{ fill:rgba(255,255,255,0.02); stroke-width:2.5; cursor:pointer; }}
 rect.obj:hover {{ fill:rgba(20,90,200,0.12); }}
 rect.obj.sel {{ fill:rgba(20,90,200,0.20); stroke-width:5; }}
 .side {{ display:flex; flex-direction:column; gap:12px; }}
 .card {{ background:var(--card); border:1px solid var(--line); border-radius:10px;
   padding:14px 16px; }}
 h2 {{ font-size:16px; margin:0 0 8px; }}
 h3 {{ font-size:13px; margin:14px 0 6px; color:#3a4250; }}
 .list {{ max-height:260px; overflow:auto; border:1px solid var(--line);
   border-radius:8px; }}
 .item {{ padding:7px 9px; border-bottom:1px solid var(--line); cursor:pointer;
   display:flex; gap:8px; align-items:center; }}
 .item:last-child {{ border-bottom:none; }}
 .item:hover, .item.sel {{ background:#eef4ff; }}
 .dot {{ width:10px; height:10px; border-radius:3px; flex:0 0 auto; }}
 .tag {{ font-size:11px; padding:1px 6px; border-radius:999px; background:#eef1f5;
   color:#3a4250; margin-left:auto; white-space:nowrap; }}
 .tag.HIGH {{ background:#e5f3ea; color:#1d6b3a; }}
 .tag.MODERATE {{ background:#fbf0d8; color:#8a5a00; }}
 .tag.LOW, .tag.UNRESOLVED {{ background:#fbe4e4; color:#9b1c1c; }}
 code, .mono {{ font-family:ui-monospace, Menlo, monospace; font-size:12px; }}
 ul {{ margin:6px 0 6px 18px; padding:0; }} li {{ margin:3px 0; }}
 .kv {{ display:grid; grid-template-columns:150px 1fr; gap:4px 12px; font-size:13px; }}
 .kv div:nth-child(odd) {{ color:var(--muted); }}
 .btn {{ border:1px solid var(--line); background:#fff; border-radius:7px;
   padding:5px 9px; cursor:pointer; font-size:12.5px; margin:3px 4px 3px 0; }}
 .btn:hover {{ background:#eef4ff; }}
 .btn.sel {{ background:#1d6b3a; color:#fff; border-color:#1d6b3a; }}
 .evidence {{ border-left:3px solid #d9dee5; padding-left:10px; margin:8px 0; }}
 .evidence b {{ font-size:12px; color:#3a4250; }}
 .small {{ font-size:12px; color:var(--muted); }}
 @media (max-width:900px) {{ .layout {{ grid-template-columns:1fr; }} .viewer {{ position:static; }} }}
</style></head><body>
<header>
<h1>A007 M1.20 — drawing-object interpretation</h1>
<div class="sub">Source ASSY.pdf page 7 (A007 rev 2) · {len(objects)} candidate/context groups · {interpretation['accounting']['path_roles']} path roles · everything starts PENDING</div>
<div class="warn"><b>Interpretation, not an approved model.</b> Every object is a
candidate, unresolved group or drawing context. Schedule marks are text associations,
not independently derived section properties. No bolt, hole, weld size, plate
thickness or connection geometry is inferred. Reviewer decisions are local and are
not written to any database.</div>
</header>
<div class="layout">
  <div class="viewer">
    <div class="canvas" id="canvas">
      <img src="{html.escape(image_name)}" alt="A007 source page">
      <svg id="overlay" viewBox="0 0 {image_width} {image_height}"></svg>
    </div>
    <div class="small">Click a box or list row. Boxes are object bounding rectangles,
    not object outlines.</div>
  </div>
  <div class="side">
    <div class="card">
      <h2>Objects</h2>
      <div class="list" id="list"></div>
    </div>
    <div class="card" id="details">
      <h2>Select an object</h2>
      <p class="small">The detail panel will show source paths, classifications,
      linked text, evidence, confidence, unresolved questions and the reviewer
      decision.</p>
    </div>
    <div class="card">
      <h2>Reviewer decisions</h2>
      <p class="small">Decisions are local to this page. Export writes a JSON file
      to your downloads; no database is touched.</p>
      <button class="btn" id="export">Export decisions JSON</button>
    </div>
  </div>
</div>
<script>
const DATA = {payload};
const OVERLAY = {json.dumps(overlay)};
const byId = Object.fromEntries(DATA.objects.map(o => [o.object_id, o]));
const colors = {json.dumps({t: c for t, c in {
    'PFC_MEMBER_CANDIDATE':'#1d6b3a','LINEAR_MEMBER_CANDIDATE':'#2f6f4e',
    'PLATE_CANDIDATE':'#8a5a00','CLEAT_OR_GUSSET_CANDIDATE':'#8a5a00',
    'CONNECTION_OR_PLATE_CANDIDATE':'#8a5a00','LABEL_BOX_CANDIDATE':'#5c6470',
    'DENSE_MARK_CLUSTER_CANDIDATE':'#9b1c1c','FILLED_MARK_CLUSTER_CANDIDATE':'#9b1c1c',
    'DIMENSION_OR_EXTENSION_GROUP':'#315f9b','LEADER_ANNOTATION_CANDIDATE':'#6b4c9a',
    'SECTION_INDICATOR_CANDIDATE':'#a03b6b','UNRESOLVED_GEOMETRY_AGGREGATE':'#777777',
    'DRAWING_CONTEXT':'#999999'}.items()})};
const local = {{}};
const overlay = document.getElementById('overlay');
const svgNS = 'http://www.w3.org/2000/svg';
let selected = null;
function esc(value) {{ return String(value ?? '').replace(/[&<>"']/g, c => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[c])); }}
function decisionOf(id) {{ return local[id]?.status || 'PENDING'; }}
function renderList() {{
  const list = document.getElementById('list');
  list.innerHTML = '';
  for (const o of DATA.objects) {{
    const item = document.createElement('div');
    item.className = 'item' + (selected === o.object_id ? ' sel' : '');
    item.dataset.id = o.object_id;
    item.innerHTML = `<span class="dot" style="background:${{colors[o.candidate_type] || '#555'}}"></span>` +
      `<span><b>${{esc(o.object_id)}}</b><br><span class="small">${{esc(o.candidate_type.replaceAll('_',' '))}}</span></span>` +
      `<span class="tag ${{esc(o.confidence)}}">${{esc(o.confidence)}}</span>`;
    item.onclick = () => select(o.object_id);
    list.appendChild(item);
  }}
}}
function renderOverlay() {{
  overlay.innerHTML = '';
  for (const item of OVERLAY) {{
    const rect = document.createElementNS(svgNS, 'rect');
    rect.setAttribute('x', item.x); rect.setAttribute('y', item.y);
    rect.setAttribute('width', item.w); rect.setAttribute('height', item.h);
    rect.setAttribute('class', 'obj' + (selected === item.id ? ' sel' : ''));
    rect.setAttribute('stroke', item.color);
    rect.dataset.id = item.id;
    rect.onclick = () => select(item.id);
    const title = document.createElementNS(svgNS, 'title');
    title.textContent = item.id + ' — ' + item.label;
    rect.appendChild(title);
    overlay.appendChild(rect);
    if (item.w > 24 && item.h > 14) {{
      const text = document.createElementNS(svgNS, 'text');
      text.setAttribute('x', item.x + 3); text.setAttribute('y', item.y + 13);
      text.setAttribute('font-size', 13); text.setAttribute('fill', item.color);
      text.setAttribute('font-family', 'Arial, sans-serif');
      text.textContent = item.id.replace('A007-P7-OBJ-', '#');
      overlay.appendChild(text);
    }}
  }}
}}
function evidenceHtml(o) {{
  return (o.evidence || []).map(e => `<div class="evidence"><b>${{esc(e.evidence_class || '')}}</b><br>${{esc(e.basis || '')}}<br><span class="mono">${{esc((e.source_ids || []).slice(0,8).join(', '))}}${{(e.source_ids||[]).length>8?' …':''}}</span></div>`).join('');
}}
function textHtml(o) {{
  if (!o.text_associations || !o.text_associations.length) return '<p class="small">No text association.</p>';
  return '<ul>' + o.text_associations.map(a => `<li><b>${{esc(a.association)}}</b>: ${{esc(a.printed_text)}} <span class="small">(${{esc(a.segment_ids.join(', '))}}, d=${{esc(a.distance_pt)}} pt, ${{esc(a.confidence)}})</span></li>`).join('') + '</ul>';
}}
function select(id) {{
  selected = id;
  renderList(); renderOverlay();
  const o = byId[id];
  const panel = document.getElementById('details');
  const status = decisionOf(id);
  panel.innerHTML = `<h2>${{esc(o.object_id)}} <span class="tag ${{esc(o.confidence)}}">${{esc(o.confidence)}}</span></h2>
    <div class="kv">
      <div>Candidate type</div><div>${{esc(o.candidate_type.replaceAll('_',' '))}}</div>
      <div>Status</div><div>${{esc(o.status)}} — not an accepted component</div>
      <div>Source paths</div><div>${{o.source_path_count}}</div>
      <div>BBox (display pt)</div><div class="mono">${{esc(JSON.stringify(o.geometry.bbox_display_pt))}}</div>
      <div>Source classifications</div><div class="mono">${{esc(JSON.stringify(o.geometry.path_classifications || {{}}))}}</div>
      <div>Source path sample</div><div class="mono">${{esc((o.geometry.path_ids_sample || []).join(', '))}}${{(o.source_path_ids||[]).length > 12 ? ' …' : ''}}</div>
      <div>Schedule mark</div><div>${{o.schedule_mark_association ? esc(o.schedule_mark_association.mark) + ' (text association)' : 'none'}}</div>
      <div>Confidence basis</div><div>${{esc(o.confidence_basis)}}</div>
    </div>
    <h3>Possible interpretations</h3><ul>${{(o.possible_interpretations||[]).map(x=>`<li>${{esc(x)}}</li>`).join('') || '<li class="small">none</li>'}}</ul>
    <h3>Why (evidence)</h3>${{evidenceHtml(o)}}
    <h3>Linked text</h3>${{textHtml(o)}}
    <h3>Unresolved questions</h3><ul>${{(o.unresolved_questions||[]).map(x=>`<li>${{esc(x)}}</li>`).join('') || '<li class="small">none</li>'}}</ul>
    <h3>Reviewer decision</h3>
    <div>${{['PENDING','UNCERTAIN','CANDIDATE_ACCEPTED','REJECTED'].map(s => `<button class="btn ${{status===s?'sel':''}}" data-decision="${{s}}">${{s}}</button>`).join('')}}</div>
    <p class="small">CANDIDATE_ACCEPTED records a review decision only; it does not create an engineering-approved component or a fabrication model.</p>`;
  panel.querySelectorAll('[data-decision]').forEach(button => button.onclick = () => {{
    local[id] = {{status: button.dataset.decision, reviewer: 'local-reviewer', note: '', decided_at: new Date().toISOString()}};
    select(id);
  }});
}}
document.getElementById('export').onclick = () => {{
  const payload = {{schema: DATA.schema, version: DATA.version, fingerprint: DATA.fingerprint,
    decisions: Object.entries(local).map(([object_id, d]) => ({{object_id, ...d}}))}};
  const blob = new Blob([JSON.stringify(payload, null, 2)], {{type:'application/json'}});
  const link = document.createElement('a');
  link.href = URL.createObjectURL(blob);
  link.download = 'a007_m1_20_reviewer_decisions.json';
  link.click(); URL.revokeObjectURL(link.href);
}};
renderList(); renderOverlay();
</script>
</body></html>
"""
    output.write_text(html_text, encoding="utf-8")
    return output
