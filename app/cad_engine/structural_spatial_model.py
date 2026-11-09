"""M1.24 — structural member spatial interpretation model.

This module is the representation and reconciliation layer.  It consumes:

  * M1.23's extracted member schedule (member identity, section, revision);
  * OCR observations from the structural plan sheets, in normalised page
    coordinates with the origin TOP-LEFT;
  * line candidates measured by ``raster_line_detection`` in page pixels;
  * detail callouts and level references read by OCR.

It produces a versioned spatial model of member OCCURRENCES.  An occurrence is
one place a schedule mark was read on one plan sheet.  It is not a claim that
the member is the same physical member as an occurrence on another sheet.

EVIDENCE AND INFERENCE ARE KEPT APART
-------------------------------------
``geometry.status`` is CANDIDATE, UNRESOLVED or AMBIGUOUS.  A line candidate
is a measurement, not a member identity: the selected segment carries its
score, density, votes, measurement window and penalties, and its endpoints are
labelled VISIBLE_LINEWORK_EXTENT / not_physical_member_end.

A grid label may be DIRECT_OCR or SEQUENCE_INFERRED.  Sequence inference is
allowed only between two directly observed labels whose count of intervening
grid lines matches the drawing's own grid sequence, and it is marked as an
inference.  A grid line with neither is UNRESOLVED.

Two member lines crossing is recorded as GEOMETRIC_INTERSECTION_ONLY.  It is
never promoted to a connection.  Connection evidence must be explicit text or
an explicit detail reference near the geometry, and even then it is a
candidate, not an established fabrication interface.

No physical dimension, length in millimetres, elevation, quantity or
connection specification is produced.  Pixel lengths are retained only as
measurements under ``length_px`` / ``length_normalized`` with
``physical_interpretation: NONE``.

The module imports only the standard library.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from typing import Any, Iterable, Mapping, Sequence

__all__ = [
    "SCHEMA",
    "VERSION",
    "COORDINATE_SYSTEM",
    "GRID_LETTER_SEQUENCE",
    "GRID_NUMBER_SEQUENCE",
    "FIELD_STATUSES",
    "GEOMETRY_STATUSES",
    "CONFIDENCE_LEVELS",
    "normalize_text",
    "normalize_mark",
    "resolve_member_mark",
    "infer_grid_labels",
    "grid_reference_for_point",
    "build_member_occurrence",
    "compute_intersections",
    "reconcile_occurrences",
    "compare_a007_to_spatial",
    "spatial_fingerprint",
    "validate_spatial_model",
]

SCHEMA = "steelspec-structural-spatial-model-1"
VERSION = "1.0.0"
COORDINATE_SYSTEM = {
    "kind": "NORMALIZED_PAGE_TOP_ORIGIN",
    "x": "0 at page left, 1 at page right",
    "y": "0 at page top, 1 at page bottom",
    "units": "normalised page fraction",
    "physical_units": "NONE",
    "note": (
        "Pixel coordinates are retained alongside every normalised coordinate. "
        "No scale conversion to millimetres is performed."),
}
GRID_LETTER_SEQUENCE = ("A", "B", "C", "D", "E", "F", "G", "H", "J", "K")
GRID_NUMBER_SEQUENCE = ("1", "2", "3", "4", "5", "6", "7", "8", "9")
FIELD_STATUSES = (
    "OBSERVED",
    "NOT_OBSERVED",
    "AMBIGUOUS",
    "CONFLICTED",
    "NOT_PRESENT",
    "UNRESOLVED",
)
GEOMETRY_STATUSES = ("CANDIDATE", "AMBIGUOUS", "UNRESOLVED")
CONFIDENCE_LEVELS = ("HIGH", "MODERATE", "LOW", "UNRESOLVED")

_TRANSLATE = str.maketrans({
    "×": "X", "✕": "X", "⨯": "X",
    "Х": "X", "х": "X",
    "М": "M", "м": "M",
    "О": "O", "о": "O",
    "Ø": "0", "ø": "0",
    "–": "-", "—": "-", "−": "-",
})
MARK_RE = re.compile(r"^[A-Z]{1,3}\d{1,3}$")


def normalize_text(value: Any) -> str:
    text = str(value or "").translate(_TRANSLATE).upper()
    text = text.replace("°", "0")
    return re.sub(r"\s+", " ", text).strip()


def normalize_mark(value: Any) -> str:
    return normalize_text(value).replace(" ", "")


def resolve_member_mark(
    observed_text: Any,
    m1_23_marks: Iterable[str],
) -> dict[str, Any]:
    """Resolve an OCR token to an M1.23 member mark, or record a variant.

    Only an exact (normalised) match is an identity.  A one-edit-distance
    variant is recorded for review but never used as a member identity.
    """
    token = normalize_mark(observed_text)
    vocabulary = {normalize_mark(mark) for mark in m1_23_marks}
    if token in vocabulary:
        return {
            "value": token,
            "status": "EXACT_M1_23_MARK",
            "observed_text": normalize_text(observed_text),
            "variant_of": None,
        }
    candidates = [
        mark for mark in sorted(vocabulary)
        if _edit_distance(token, mark) <= 1
    ]
    if candidates:
        return {
            "value": None,
            "status": "OCR_VARIANT",
            "observed_text": normalize_text(observed_text),
            "variant_of": candidates[0],
        }
    return {
        "value": None,
        "status": "NOT_A_M1_23_MARK",
        "observed_text": normalize_text(observed_text),
        "variant_of": None,
    }


def _edit_distance(left: str, right: str) -> int:
    if left == right:
        return 0
    if abs(len(left) - len(right)) > 1:
        return 2
    if len(left) == len(right):
        return sum(a != b for a, b in zip(left, right))
    if len(left) > len(right):
        left, right = right, left
    for index in range(len(right)):
        if left == right[:index] + right[index + 1:]:
            return 1
    return 2


def infer_grid_labels(
    peaks: Sequence[Mapping[str, Any]],
    direct_labels: Sequence[Mapping[str, Any]],
    sequence: Sequence[str],
    *,
    axis: str,
    tolerance: float = 0.018,
) -> list[dict[str, Any]]:
    """Assign grid labels to measured grid-line positions.

    ``peaks`` are ``{"position": normalised, "score": ..., "index": ...}``.
    ``direct_labels`` are ``{"label": "A", "position": normalised, ...}``.

    Direct labels are matched to the nearest peak.  A missing label between two
    direct labels is inferred only when the number of unlabelled peaks between
    them equals the number of sequence labels between them.  Everything else
    remains UNRESOLVED.
    """
    ordered = sorted(peaks, key=lambda item: float(item["position"]))
    lines: list[dict[str, Any]] = []
    for rank, peak in enumerate(ordered, start=1):
        position = float(peak["position"])
        lines.append({
            "grid_line_id": f"{axis.lower()}-{rank:02d}",
            "axis": axis,
            "position": position,
            "position_px": peak.get("position_px"),
            "measurement_score": peak.get("score"),
            "label": None,
            "label_status": "UNRESOLVED",
            "label_evidence": [],
        })

    # Direct labels: nearest peak within tolerance.
    for observation in direct_labels:
        label = normalize_text(observation.get("label"))
        if label not in sequence:
            continue
        position = float(observation["position"])
        nearest = min(lines, key=lambda line: abs(line["position"] - position))
        if abs(nearest["position"] - position) > tolerance:
            continue
        if nearest["label"] is not None and nearest["label"] != label:
            nearest["label_status"] = "CONFLICTED"
            nearest["label_evidence"].append({
                "label": label,
                "basis": "DIRECT_OCR",
                "position": position,
                "conflict": True,
                "observation": observation,
            })
            continue
        nearest["label"] = label
        nearest["label_status"] = "DIRECT_OCR"
        nearest["label_evidence"].append({
            "label": label,
            "basis": "DIRECT_OCR",
            "position": position,
            "observation": observation,
        })

    # Sequence inference between direct anchors only.
    labelled_indices = [
        index for index, line in enumerate(lines)
        if line["label_status"] == "DIRECT_OCR" and line["label"] in sequence
    ]
    for left_index, right_index in zip(labelled_indices,
                                       labelled_indices[1:]):
        left_label = lines[left_index]["label"]
        right_label = lines[right_index]["label"]
        left_seq = sequence.index(left_label)
        right_seq = sequence.index(right_label)
        if right_seq <= left_seq:
            continue
        expected = list(sequence[left_seq + 1:right_seq])
        unlabelled = [
            index for index in range(left_index + 1, right_index)
            if lines[index]["label"] is None
        ]
        if len(unlabelled) != len(expected):
            continue
        for index, label in zip(unlabelled, expected):
            lines[index]["label"] = label
            lines[index]["label_status"] = "SEQUENCE_INFERRED"
            lines[index]["label_evidence"] = [
                {"label": left_label, "basis": "DIRECT_OCR_ANCHOR",
                 "position": lines[left_index]["position"]},
                {"label": right_label, "basis": "DIRECT_OCR_ANCHOR",
                 "position": lines[right_index]["position"]},
                {"basis": "GRID_SEQUENCE_BETWEEN_ANCHORS",
                 "sequence": list(sequence)},
            ]

    # Extend the sequence outside the direct anchors only when the number of
    # unlabelled peaks exactly matches the missing prefix or suffix.  This is
    # still anchored by a directly read label, and it is marked as inference.
    if labelled_indices:
        first_index = labelled_indices[0]
        first_sequence = sequence.index(lines[first_index]["label"])
        prefix = list(sequence[:first_sequence])
        before = [index for index in range(0, first_index)
                  if lines[index]["label"] is None]
        if prefix and len(before) == len(prefix):
            for index, label in zip(before, prefix):
                lines[index]["label"] = label
                lines[index]["label_status"] = "SEQUENCE_INFERRED"
                lines[index]["label_evidence"] = [
                    {"label": lines[first_index]["label"],
                     "basis": "DIRECT_OCR_ANCHOR",
                     "position": lines[first_index]["position"]},
                    {"basis": "GRID_SEQUENCE_OUTSIDE_DIRECT_ANCHORS",
                     "sequence": list(sequence),
                     "direction": "PREFIX"},
                ]
        last_index = labelled_indices[-1]
        last_sequence = sequence.index(lines[last_index]["label"])
        suffix = list(sequence[last_sequence + 1:])
        after = [index for index in range(last_index + 1, len(lines))
                 if lines[index]["label"] is None]
        if suffix and len(after) == len(suffix):
            for index, label in zip(after, suffix):
                lines[index]["label"] = label
                lines[index]["label_status"] = "SEQUENCE_INFERRED"
                lines[index]["label_evidence"] = [
                    {"label": lines[last_index]["label"],
                     "basis": "DIRECT_OCR_ANCHOR",
                     "position": lines[last_index]["position"]},
                    {"basis": "GRID_SEQUENCE_OUTSIDE_DIRECT_ANCHORS",
                     "sequence": list(sequence),
                     "direction": "SUFFIX"},
                ]
    return lines


def grid_reference_for_point(
    x: float,
    y: float,
    vertical_lines: Sequence[Mapping[str, Any]],
    horizontal_lines: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    def span(value: float, lines: Sequence[Mapping[str, Any]]) -> dict:
        labelled = sorted(
            [line for line in lines if line.get("label")],
            key=lambda line: float(line["position"]))
        if not labelled:
            return {"span": None, "nearest": None, "complete": False,
                    "basis": "NO_LABELLED_GRID_LINES"}
        left = [line for line in labelled
                if float(line["position"]) <= value]
        right = [line for line in labelled
                 if float(line["position"]) >= value]
        nearest = min(labelled,
                      key=lambda line: abs(float(line["position"]) - value))
        if left and right:
            left_line = max(left, key=lambda line: float(line["position"]))
            right_line = min(right, key=lambda line: float(line["position"]))
            return {
                "span": [left_line["label"], right_line["label"]],
                "nearest": nearest["label"],
                "complete": True,
                "basis": "NEAREST_LABELLED_GRID_LINES",
            }
        return {
            "span": None,
            "nearest": nearest["label"],
            "complete": False,
            "basis": "ONLY_ONE_SIDE_LABELLED",
        }

    vertical = span(x, vertical_lines)
    horizontal = span(y, horizontal_lines)
    complete = vertical["complete"] and horizontal["complete"]
    return {
        "vertical": vertical,
        "horizontal": horizontal,
        "complete": complete,
        "basis": (
            "BOTH_AXES_LABELLED" if complete
            else "PARTIAL_GRID_REFERENCE"),
    }


def _segment_payload(candidate: Mapping[str, Any],
                     occurrence_id: str, index: int,
                     width: int, height: int) -> dict[str, Any]:
    p0 = candidate["p0_px"]
    p1 = candidate["p1_px"]
    width = max(int(width), 1)
    height = max(int(height), 1)
    return {
        "segment_id": f"{occurrence_id}-L{index:02d}",
        "p0_px": [float(p0[0]), float(p0[1])],
        "p1_px": [float(p1[0]), float(p1[1])],
        "p0_normalized": [round(float(p0[0]) / width, 6),
                          round(float(p0[1]) / height, 6)],
        "p1_normalized": [round(float(p1[0]) / width, 6),
                          round(float(p1[1]) / height, 6)],
        "orientation_deg": round(float(candidate["theta_deg"]), 3),
        "length_px": round(float(candidate["length_px"]), 3),
        "length_normalized": round(float(candidate["length_px"])
                                   / max(width, height), 6),
        "density": round(float(candidate.get("density", 0.0)), 6),
        "votes": int(candidate.get("votes", 0)),
        "score": round(float(candidate.get("score", 0.0)), 6),
        "label_distance_px": round(float(
            candidate.get("label_distance_px", 0.0)), 3),
        "proximity_score": candidate.get("proximity_score"),
        "length_score": candidate.get("length_score"),
        "density_score": candidate.get("density_score"),
        "orientation_score": candidate.get("orientation_score"),
        "grid_penalty": candidate.get("grid_penalty"),
        "hatch_penalty": candidate.get("hatch_penalty"),
        "parallel_neighbours": candidate.get("parallel_neighbours"),
        "clipped_by_window": bool(
            candidate.get("clipped_by_window", False)),
        "window_px": candidate.get("window_px"),
        "measurement_basis": "DARK_PIXEL_PROJECTION_PROFILE",
        "endpoint_basis": "VISIBLE_LINEWORK_EXTENT_WITHIN_MEASUREMENT_WINDOW",
        "not_physical_member_end": True,
        "physical_interpretation": "NONE",
        "note": (
            "The endpoints are the visible extent of a measured line inside "
            "the local measurement window. They are not physical member ends "
            "and are not a length in millimetres."),
    }


def build_member_occurrence(
    *,
    occurrence_id: str,
    mark: str,
    section: Mapping[str, Any] | None,
    sheet: str,
    revision: str | None,
    page: int,
    label_observation: Mapping[str, Any],
    geometry_candidates: Sequence[Mapping[str, Any]],
    vertical_grid_lines: Sequence[Mapping[str, Any]],
    horizontal_grid_lines: Sequence[Mapping[str, Any]],
    detail_callouts: Sequence[Mapping[str, Any]],
    page_width: int,
    page_height: int,
    source_image: Mapping[str, Any],
    minimum_geometry_score: float = 0.40,
) -> dict[str, Any]:
    label_bbox = label_observation["bbox_normalized_top_origin"]
    center_x = float(label_bbox["x"]) + float(label_bbox["w"]) / 2.0
    center_y = float(label_bbox["y"]) + float(label_bbox["h"]) / 2.0
    grid_reference = grid_reference_for_point(
        center_x, center_y, vertical_grid_lines, horizontal_grid_lines)

    segments = [
        _segment_payload(candidate, occurrence_id, index + 1,
                         page_width, page_height)
        for index, candidate in enumerate(geometry_candidates[:4])
    ]
    selected = None
    geometry_status = "UNRESOLVED"
    if segments and float(segments[0]["score"]) >= minimum_geometry_score:
        selected = segments[0]
        geometry_status = "CANDIDATE"
        if (len(segments) > 1
                and abs(float(segments[1]["score"])
                        - float(segments[0]["score"])) < 0.04):
            geometry_status = "AMBIGUOUS"

    if selected is None:
        confidence = "LOW"
    elif (geometry_status == "CANDIDATE"
          and float(selected["score"]) >= 0.75
          and not selected["clipped_by_window"]
          and not selected["grid_penalty"]
          and not selected["hatch_penalty"]):
        confidence = "HIGH"
    elif geometry_status == "CANDIDATE" and float(selected["score"]) >= 0.55:
        confidence = "MODERATE"
    else:
        confidence = "LOW"

    unresolved: list[str] = []
    review_flags: list[str] = []
    if selected is None:
        unresolved.append("member_geometry")
        review_flags.append("GEOMETRY_UNRESOLVED")
    else:
        review_flags.append("GEOMETRY_CANDIDATE_ONLY")
        if selected["clipped_by_window"]:
            unresolved.append("member_endpoints")
            review_flags.append("ENDPOINTS_CLIPPED_BY_MEASUREMENT_WINDOW")
        if selected["not_physical_member_end"]:
            review_flags.append("ENDPOINTS_ARE_VISIBLE_EXTENT")
        if selected["grid_penalty"]:
            review_flags.append("LINE_COINCIDES_WITH_GRID_LINE")
        if selected["hatch_penalty"]:
            review_flags.append("LINE_IN_PARALLEL_HATCH_FIELD")
    if not grid_reference["complete"]:
        unresolved.append("complete_grid_reference")
        review_flags.append("GRID_REFERENCE_PARTIAL")
    if not detail_callouts:
        unresolved.append("detail_reference")
    else:
        review_flags.append("DETAIL_REFERENCE_PROXIMITY_ONLY")

    nearby_details = []
    for callout in detail_callouts:
        nearby_details.append({
            "detail_callout_id": callout.get("detail_callout_id"),
            "reference": callout.get("reference"),
            "distance_normalized": callout.get("distance_normalized"),
            "association_basis": "PROXIMITY_ONLY",
            "status": "CANDIDATE",
        })

    return {
        "member_occurrence_id": occurrence_id,
        "mark": mark,
        "mark_status": "EXACT_M1_23_MARK",
        "section": dict(section) if section else None,
        "sheet": sheet,
        "revision": revision,
        "page": page,
        "label": {
            "observed_text": label_observation.get("text"),
            "normalized_text": normalize_text(label_observation.get("text")),
            "bbox_normalized_top_origin": dict(label_bbox),
            "bbox_px": label_observation.get("bbox_px"),
            "rotation_deg": label_observation.get("rotation_deg", 0),
            "ocr_observation_id": label_observation.get(
                "observation_id"),
            "ocr_source_file": label_observation.get("source_file"),
            "ocr_source_sha256": label_observation.get("source_sha256"),
            "confidence": label_observation.get("confidence"),
        },
        "geometry": {
            "status": geometry_status,
            "selected": selected,
            "alternatives": segments[1:] if selected else segments,
            "minimum_score": minimum_geometry_score,
            "note": (
                "Candidate segment measured from dark linework near the "
                "member label. It is not an engineering member axis and its "
                "extent is not a physical length."),
        },
        "grid_reference": grid_reference,
        "detail_references": nearby_details,
        "connected_or_intersecting_candidate_members": [],
        "confidence": confidence,
        "unresolved": unresolved,
        "review_flags": review_flags,
        "source_image": dict(source_image),
        "provenance": {
            "schedule_reference": "M1.23",
            "label_observation_id": label_observation.get(
                "observation_id"),
            "label_source_file": label_observation.get("source_file"),
            "label_source_sha256": label_observation.get("source_sha256"),
            "geometry_measurement": "app/cad_engine/raster_line_detection.py",
        },
        "physical_dimensions": False,
        "engineering_approval": False,
    }


def compute_intersections(
    occurrences: Sequence[Mapping[str, Any]],
    *,
    detail_callouts_by_page: Mapping[int, Sequence[Mapping[str, Any]]],
    connection_texts_by_page: Mapping[int, Sequence[Mapping[str, Any]]],
    tolerance_normalized: float = 0.012,
) -> list[dict[str, Any]]:
    """Pairwise geometric intersections of selected member segments."""
    by_page: dict[int, list[Mapping[str, Any]]] = defaultdict(list)
    for occurrence in occurrences:
        selected = occurrence["geometry"].get("selected")
        if selected:
            by_page[int(occurrence["page"])].append(occurrence)

    intersections: list[dict[str, Any]] = []
    seen_points: dict[int, list[tuple[float, float]]] = defaultdict(list)
    for page in sorted(by_page):
        items = by_page[page]
        for left_index in range(len(items)):
            for right_index in range(left_index + 1, len(items)):
                left = items[left_index]
                right = items[right_index]
                seg_a = left["geometry"]["selected"]
                seg_b = right["geometry"]["selected"]
                denominator = (
                    (seg_a["p1_px"][0] - seg_a["p0_px"][0])
                    * (seg_b["p1_px"][1] - seg_b["p0_px"][1])
                    - (seg_a["p1_px"][1] - seg_a["p0_px"][1])
                    * (seg_b["p1_px"][0] - seg_b["p0_px"][0]))
                if abs(denominator) < 1e-9:
                    continue
                ax0, ay0 = seg_a["p0_px"]
                ax1, ay1 = seg_a["p1_px"]
                bx0, by0 = seg_b["p0_px"]
                bx1, by1 = seg_b["p1_px"]
                t = ((bx0 - ax0) * (by1 - by0)
                     - (by0 - ay0) * (bx1 - bx0)) / denominator
                u = ((bx0 - ax0) * (ay1 - ay0)
                     - (by0 - ay0) * (ax1 - ax0)) / denominator
                if not (-1e-9 <= t <= 1 + 1e-9
                        and -1e-9 <= u <= 1 + 1e-9):
                    continue
                x_px = ax0 + t * (ax1 - ax0)
                y_px = ay0 + t * (ay1 - ay0)
                width = left["source_image"]["width_px"]
                height = left["source_image"]["height_px"]
                x = x_px / max(width, 1)
                y = y_px / max(height, 1)
                if any(abs(x - px) < tolerance_normalized
                       and abs(y - py) < tolerance_normalized
                       for px, py in seen_points[page]):
                    continue
                seen_points[page].append((x, y))
                nearby_details = []
                for callout in detail_callouts_by_page.get(page, []):
                    box = callout["bbox_normalized_top_origin"]
                    cx = box["x"] + box["w"] / 2
                    cy = box["y"] + box["h"] / 2
                    distance = ((cx - x) ** 2 + (cy - y) ** 2) ** 0.5
                    if distance <= 0.035:
                        nearby_details.append({
                            "detail_callout_id": callout.get(
                                "detail_callout_id"),
                            "reference": callout.get("reference"),
                            "distance_normalized": round(distance, 6),
                            "association_basis": "PROXIMITY_ONLY",
                        })
                nearby_connection_text = []
                for text in connection_texts_by_page.get(page, []):
                    box = text["bbox_normalized_top_origin"]
                    cx = box["x"] + box["w"] / 2
                    cy = box["y"] + box["h"] / 2
                    distance = ((cx - x) ** 2 + (cy - y) ** 2) ** 0.5
                    if distance <= 0.035:
                        nearby_connection_text.append({
                            "observation_id": text.get("observation_id"),
                            "text": text.get("text"),
                            "distance_normalized": round(distance, 6),
                            "association_basis": "PROXIMITY_ONLY",
                        })
                intersections.append({
                    "intersection_id": (
                        f"P{page:02d}-GI-{len(intersections) + 1:03d}"),
                    "page": page,
                    "sheet": left["sheet"],
                    "point_normalized": [round(x, 6), round(y, 6)],
                    "point_px": [round(x_px, 2), round(y_px, 2)],
                    "member_occurrence_ids": [
                        left["member_occurrence_id"],
                        right["member_occurrence_id"]],
                    "member_marks": [left["mark"], right["mark"]],
                    "angle_between_deg": round(abs(
                        (left["geometry"]["selected"]["orientation_deg"]
                         - right["geometry"]["selected"]["orientation_deg"])
                        % 180.0), 3),
                    "status": "GEOMETRIC_INTERSECTION_ONLY",
                    "connection_established": False,
                    "connection_basis": (
                        "Two measured member lines cross. A crossing alone is "
                        "not connection evidence."),
                    "nearby_detail_references": nearby_details,
                    "nearby_connection_text": nearby_connection_text,
                    "visible_connection_symbols": [],
                    "missing_information": [
                        "explicit member-to-member detail",
                        "bolt/weld/plate schedule assigned to this interface",
                        "reviewer confirmation",
                    ],
                    "confidence": "LOW",
                    "review_flags": [
                        "GEOMETRIC_INTERSECTION_ONLY",
                        "CONNECTION_NOT_ESTABLISHED",
                    ],
                })
    return intersections


def reconcile_occurrences(
    occurrences: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    by_mark: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for occurrence in occurrences:
        by_mark[occurrence["mark"]].append(occurrence)
    reconciled = []
    for mark in sorted(by_mark):
        items = sorted(by_mark[mark],
                       key=lambda item: (item["page"],
                                         item["member_occurrence_id"]))
        sheets = sorted({item["sheet"] for item in items})
        spans = []
        for item in items:
            vertical = item["grid_reference"]["vertical"]
            spans.append({
                "member_occurrence_id": item["member_occurrence_id"],
                "sheet": item["sheet"],
                "page": item["page"],
                "vertical_span": vertical.get("span"),
                "nearest_vertical": vertical.get("nearest"),
                "geometry_status": item["geometry"]["status"],
                "confidence": item["confidence"],
            })
        complete_spans = [
            tuple(span["vertical_span"]) for span in spans
            if span["vertical_span"]]
        if len(items) == 1:
            status = "SINGLE_OCCURRENCE"
        elif len(complete_spans) == len(items) and len(set(complete_spans)) == 1:
            status = "SAME_MARK_SAME_GRID_COLUMN_CANDIDATE"
        elif complete_spans and len(set(complete_spans)) > 1:
            status = "SAME_MARK_DIFFERENT_GRID_COLUMNS"
        else:
            status = "SAME_MARK_GRID_UNRESOLVED"
        reconciled.append({
            "mark": mark,
            "section_from_m1_23": items[0].get("section"),
            "occurrence_count": len(items),
            "sheet_count": len(sheets),
            "sheets": sheets,
            "occurrences": spans,
            "status": status,
            "identity_established": False,
            "inference": "CANDIDATE_ONLY",
            "note": (
                "The same mark on more than one sheet is not evidence that the "
                "occurrences are one physical member. A shared grid column is "
                "a candidate relationship only."),
            "unresolved": [] if status in (
                "SAME_MARK_SAME_GRID_COLUMN_CANDIDATE",
                "SINGLE_OCCURRENCE") else [
                    "whether these occurrences are the same physical member"],
        })
    return reconciled


def compare_a007_to_spatial(
    model: Mapping[str, Any],
    a007_evidence: Mapping[str, Any],
) -> dict[str, Any]:
    occurrences = model.get("member_occurrences", [])
    by_mark: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for occurrence in occurrences:
        by_mark[normalize_mark(occurrence["mark"])].append(occurrence)

    def matches_section(target_designation: str,
                        occurrence: Mapping[str, Any]) -> bool:
        target = _parse_designation(target_designation)
        section = occurrence.get("section") or {}
        if not target.get("family") or not section.get("family"):
            return False
        if target["family"] != section.get("family"):
            return False
        return (target.get("nominal_depth_mm") is None
                or section.get("nominal_depth_mm")
                == target.get("nominal_depth_mm"))

    targets = []
    for item in a007_evidence.get("targets", []):
        target_id = item["target_id"]
        mark = normalize_mark(item.get("mark") or "")
        designation = item.get("designation") or ""
        mark_matches = by_mark.get(mark, []) if mark else []
        matched_sections = [
            occurrence for occurrence in occurrences
            if designation and matches_section(designation, occurrence)]
        explicit = []
        if mark_matches:
            explicit.append("MATCHING_MEMBER_MARK")
        if item.get("engineer_mapping"):
            explicit.append("ENGINEER_PROVIDED_MAPPING")
        if item.get("drawing_reference") and any(
                item["drawing_reference"] == occurrence["sheet"]
                for occurrence in occurrences):
            explicit.append("EXPLICIT_DRAWING_REFERENCE")
        if explicit:
            status = "ASSOCIATED"
        elif matched_sections:
            status = "SECTION_FAMILY_ONLY"
        else:
            status = "NO_ASSOCIATION_ESTABLISHED"
        negative = []
        if not mark_matches and mark:
            negative.append(
                f"no spatial member occurrence carries mark {mark!r}")
        if not matched_sections:
            negative.append(
                "no spatial member occurrence states a matching section")
        if not explicit:
            negative.append(
                "no explicit mark, drawing reference or engineer mapping")
        if matched_sections and not explicit:
            negative.append(
                "section-family similarity alone is not member identity")
        targets.append({
            "target_id": target_id,
            "target_type": item.get("target_type", "MEMBER"),
            "a007": {
                "mark": item.get("mark"),
                "designation": item.get("designation"),
                "grade": item.get("grade"),
                "length_mm": item.get("length_mm"),
                "quantity": item.get("quantity"),
                "drawing_reference": item.get("drawing_reference"),
            },
            "status": status,
            "explicit_evidence": explicit,
            "spatial_candidates": [
                {
                    "member_occurrence_id": occurrence[
                        "member_occurrence_id"],
                    "mark": occurrence["mark"],
                    "sheet": occurrence["sheet"],
                    "grid_reference": occurrence["grid_reference"],
                    "geometry_status": occurrence["geometry"]["status"],
                    "basis": "same section family/depth; not identity",
                }
                for occurrence in matched_sections
            ],
            "negative_findings": negative,
            "unresolved": [
                "whether any structural occurrence is the physical member "
                "the A007 row fabricates"],
            "confidence": "MODERATE" if status != "ASSOCIATED" else "HIGH",
        })

    status_counts = Counter(target["status"] for target in targets)
    associated = status_counts.get("ASSOCIATED", 0)
    summary = {
        "target_count": len(targets),
        "associated_count": associated,
        "section_family_only_count": status_counts.get(
            "SECTION_FAMILY_ONLY", 0),
        "no_association_count": status_counts.get(
            "NO_ASSOCIATION_ESTABLISHED", 0),
        "overall_status": (
            "COMPONENT_ASSOCIATION_ESTABLISHED" if associated
            else "NO_COMPONENT_ASSOCIATION_ESTABLISHED"),
        "member_marks_in_spatial_model": sorted(by_mark),
        "mark_intersection": sorted(set(by_mark) & {
            normalize_mark(item.get("mark") or "")
            for item in a007_evidence.get("targets", [])
            if item.get("mark")}),
    }
    result = {
        "schema": "steelspec-a007-structural-spatial-comparison-1",
        "version": VERSION,
        "spatial_model_fingerprint": model.get("fingerprint"),
        "a007_evidence": dict(a007_evidence.get("provenance", {})),
        "association_rules": [
            "A matching member mark is explicit evidence.",
            "An explicit drawing reference is explicit evidence.",
            "An engineer-provided mapping is explicit evidence.",
            "Unambiguous location AND dimension evidence is explicit evidence.",
            "Section-family similarity alone is NEVER evidence of identity.",
            "A measured pixel length is not a physical dimension.",
        ],
        "targets": targets,
        "summary": summary,
        "limitations": [
            "The spatial model records candidate linework, not physical member "
            "axes or lengths.",
            "No A007 grid reference or explicit structural location was found.",
            "This comparison is evidence analysis, not an engineering-approved "
            "fabrication model.",
        ],
        "engineering_approval": False,
        "fabrication_ready": False,
    }
    result["fingerprint"] = spatial_fingerprint(result)
    return result


def _parse_designation(designation: str) -> dict[str, Any]:
    text = normalize_text(designation).replace(" ", "")
    match = re.search(
        r"(\d{2,3})X(\d{2,3})(PFC|UB|UC|EA|UA|SHS|RHS|CHS|RHJ|PL|FL)\b",
        text)
    if match:
        family = match.group(3)
        return {
            "family": family,
            "nominal_depth_mm": int(match.group(1)),
            "nominal_width_mm": int(match.group(2)),
        }
    match = re.search(r"(\d{2,3})(PFC|UB|UC|EA|UA)\b", text)
    if match:
        return {
            "family": match.group(2),
            "nominal_depth_mm": int(match.group(1)),
            "nominal_width_mm": None,
        }
    match = re.search(r"(\d{2,3})X(\d+(?:\.\d+)?)(SHS|RHS|CHS|PL|FL)\b", text)
    if match:
        return {
            "family": match.group(3),
            "nominal_depth_mm": int(match.group(1)),
            "nominal_width_mm": None,
        }
    return {"family": None, "nominal_depth_mm": None,
            "nominal_width_mm": None}


def _canonical(payload: Any) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")


def spatial_fingerprint(model: Mapping[str, Any]) -> str:
    payload = {key: value for key, value in model.items()
               if key != "fingerprint"}
    return hashlib.sha256(_canonical(payload)).hexdigest()


def validate_spatial_model(model: Mapping[str, Any]) -> list[str]:
    problems: list[str] = []
    if model.get("schema") != SCHEMA:
        problems.append(f"schema is {model.get('schema')!r}")
    if model.get("version") != VERSION:
        problems.append(f"version is {model.get('version')!r}")
    if model.get("coordinate_system", {}).get("kind") != (
            COORDINATE_SYSTEM["kind"]):
        problems.append("coordinate system is not the declared one")
    occurrences = model.get("member_occurrences", [])
    seen = set()
    for occurrence in occurrences:
        occurrence_id = occurrence.get("member_occurrence_id")
        if not occurrence_id:
            problems.append("occurrence without id")
            continue
        if occurrence_id in seen:
            problems.append(f"duplicate occurrence id {occurrence_id}")
        seen.add(occurrence_id)
        if not occurrence.get("mark"):
            problems.append(f"{occurrence_id}: no mark")
        if occurrence.get("geometry", {}).get("status") not in (
                GEOMETRY_STATUSES):
            problems.append(f"{occurrence_id}: unknown geometry status")
        selected = occurrence.get("geometry", {}).get("selected")
        if selected:
            for key in ("p0_normalized", "p1_normalized"):
                for value in selected[key]:
                    if not 0.0 <= float(value) <= 1.0:
                        problems.append(
                            f"{occurrence_id}: {key} outside [0,1]")
            if selected.get("physical_interpretation") != "NONE":
                problems.append(
                    f"{occurrence_id}: geometry claims a physical meaning")
        if occurrence.get("physical_dimensions") is not False:
            problems.append(
                f"{occurrence_id}: physical_dimensions is not False")
    intersections = model.get("member_intersections", [])
    occurrence_ids = {item.get("member_occurrence_id") for item in occurrences}
    for intersection in intersections:
        if intersection.get("connection_established") is not False:
            problems.append(
                f"{intersection.get('intersection_id')}: connection asserted")
        for occurrence_id in intersection.get(
                "member_occurrence_ids", []):
            if occurrence_id not in occurrence_ids:
                problems.append(
                    f"{intersection.get('intersection_id')}: unknown "
                    f"occurrence {occurrence_id}")
    for field in ("length_mm", "elevation_m", "quantity"):
        if field in model:
            problems.append(f"top-level physical field {field} present")
    if model.get("fingerprint") != spatial_fingerprint(model):
        problems.append("fingerprint does not match the payload")
    return problems
