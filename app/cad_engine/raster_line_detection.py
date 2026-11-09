"""M1.24 — raster linework measurement for structural plans.

The structural drawing set is raster-only.  This module supplies the geometry
measurement that the spatial model consumes; it does not decide what a line
MEANS.  It works on grayscale page rasters and returns pixel-space segments
and axis peaks, with the source pixel coordinates retained.

WHY PROJECTION PROFILES AND NOT A FULL HOUGH TRANSFORM
------------------------------------------------------
A general Hough transform on a dense architectural sheet produces thousands
of spurious long diagonals because every hatch, tick and text edge votes.
This module instead measures lines by projecting the dark pixels onto a small
set of candidate directions, which is the same measurement restricted to the
directions the caller is willing to consider.  Every returned line carries its
vote count, density and visible extent, so a caller can refuse a weak one.

It deliberately does NOT:
  * decide that a line is a member;
  * convert pixels to millimetres;
  * call an intersection a connection.

numpy and scipy are imported lazily so the model module that consumes this
module's plain dictionaries remains importable without them.
"""
from __future__ import annotations

import math
from typing import Any, Iterable, Mapping, Sequence

__all__ = [
    "DEFAULT_ANGLES",
    "load_grayscale",
    "dark_mask",
    "mask_boxes",
    "projection_lines",
    "detect_axis_peaks",
    "find_local_line_candidates",
    "extend_segment_along_line",
    "segment_intersection",
    "point_to_segment_distance",
    "line_angle_deg",
    "segment_length",
    "segment_midpoint",
    "grid_support",
]

DEFAULT_ANGLES = (0, 15, 30, 45, 60, 75, 90, 105, 120, 135, 150, 165)


def load_grayscale(path: str):
    from PIL import Image
    import numpy as np
    return np.array(Image.open(path).convert("L"))


def dark_mask(gray, threshold: int = 150):
    return gray < int(threshold)


def mask_boxes(mask, boxes: Iterable[Sequence[float]], pad: int = 2):
    """Clear axis-aligned boxes given in the mask's own pixel coordinates."""
    import numpy as np
    height, width = mask.shape[:2]
    for box in boxes:
        if len(box) != 4:
            continue
        x0, y0, x1, y1 = [float(value) for value in box]
        left = max(0, int(math.floor(min(x0, x1))) - pad)
        top = max(0, int(math.floor(min(y0, y1))) - pad)
        right = min(width, int(math.ceil(max(x0, x1))) + pad)
        bottom = min(height, int(math.ceil(max(y0, y1))) + pad)
        if right > left and bottom > top:
            mask[top:bottom, left:right] = False
    return mask


def projection_lines(
    mask,
    angles: Sequence[float] = DEFAULT_ANGLES,
    *,
    min_votes: int = 30,
    tolerance: float = 2.5,
    min_length: float = 20.0,
) -> list[dict[str, Any]]:
    """Measure line candidates by projecting dark pixels onto each direction.

    Returns pixel-space dictionaries with endpoints in the mask's coordinate
    system.  ``theta`` is degrees from the +x axis; ``rho`` is the signed
    perpendicular offset in the same pixel units.
    """
    import numpy as np
    from scipy.ndimage import gaussian_filter1d

    ys, xs = np.nonzero(mask)
    if len(xs) < min_votes:
        return []
    output: list[dict[str, Any]] = []
    for angle in angles:
        theta = math.radians(float(angle))
        cos_t = math.cos(theta)
        sin_t = math.sin(theta)
        perpendicular = -xs * sin_t + ys * cos_t
        along = xs * cos_t + ys * sin_t
        low = float(perpendicular.min())
        high = float(perpendicular.max())
        if high <= low:
            continue
        count = int(math.ceil(high - low)) + 1
        histogram, edges = np.histogram(
            perpendicular, bins=count, range=(low, high + 1.0))
        smooth = gaussian_filter1d(histogram.astype(float), 1.0)
        for index in range(2, len(smooth) - 2):
            if not (smooth[index] >= smooth[index - 1]
                    and smooth[index] >= smooth[index + 1]):
                continue
            if smooth[index] < min_votes:
                continue
            rho = (edges[index] + edges[index + 1]) / 2.0
            selected = np.abs(perpendicular - rho) <= tolerance
            votes = int(selected.sum())
            if votes < min_votes:
                continue
            projection = along[selected]
            start, end = np.percentile(projection, [0.5, 99.5])
            length = float(end - start)
            if length < min_length:
                continue
            density = votes / max(length, 1.0)
            p0 = (rho * -sin_t + start * cos_t,
                  rho * cos_t + start * sin_t)
            p1 = (rho * -sin_t + end * cos_t,
                  rho * cos_t + end * sin_t)
            output.append({
                "theta_deg": float(angle),
                "rho_px": float(rho),
                "length_px": length,
                "density": float(density),
                "votes": votes,
                "p0_px": [float(p0[0]), float(p0[1])],
                "p1_px": [float(p1[0]), float(p1[1])],
            })
    # Keep the strongest of near-duplicate measurements at the same angle.
    output.sort(key=lambda item: (-item["votes"], -item["length_px"]))
    unique: list[dict[str, Any]] = []
    for item in output:
        duplicate = False
        for kept in unique:
            angle_delta = abs(item["theta_deg"] - kept["theta_deg"])
            angle_delta = min(angle_delta, 180 - angle_delta)
            if angle_delta <= 2.0 and abs(
                    item["rho_px"] - kept["rho_px"]) <= 3.0:
                duplicate = True
                break
        if not duplicate:
            unique.append(item)
    return unique


def detect_axis_peaks(
    mask,
    axis: str,
    *,
    min_distance: int = 20,
    sigma: float = 1.5,
    threshold_std: float = 1.5,
) -> list[dict[str, Any]]:
    """Find strong rows (axis='y') or columns (axis='x') by dark-pixel count."""
    import numpy as np
    from scipy.ndimage import gaussian_filter1d, maximum_filter

    if axis not in ("x", "y"):
        raise ValueError("axis must be 'x' or 'y'")
    profile = (mask.sum(axis=0) if axis == "x"
               else mask.sum(axis=1)).astype(float)
    smooth = gaussian_filter1d(profile, sigma)
    local_max = maximum_filter(smooth, size=max(3, min_distance))
    threshold = smooth.mean() + threshold_std * smooth.std()
    peaks: list[dict[str, Any]] = []
    for index in range(1, len(smooth) - 1):
        if smooth[index] < threshold:
            continue
        if smooth[index] < local_max[index]:
            continue
        if peaks and index - peaks[-1]["index"] < min_distance:
            if smooth[index] > peaks[-1]["score"]:
                peaks[-1] = {"index": index, "score": float(smooth[index])}
            continue
        peaks.append({"index": index, "score": float(smooth[index])})
    return peaks


def _point_segment_distance(point, start, end) -> float:
    px, py = point
    ax, ay = start
    bx, by = end
    dx, dy = bx - ax, by - ay
    if dx == 0 and dy == 0:
        return math.hypot(px - ax, py - ay)
    t = ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)
    t = max(0.0, min(1.0, t))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def point_to_segment_distance(point, start, end) -> float:
    return _point_segment_distance(point, start, end)


def segment_length(segment: Mapping[str, Any]) -> float:
    return math.hypot(segment["p1_px"][0] - segment["p0_px"][0],
                      segment["p1_px"][1] - segment["p0_px"][1])


def segment_midpoint(segment: Mapping[str, Any]) -> tuple[float, float]:
    return ((segment["p0_px"][0] + segment["p1_px"][0]) / 2.0,
            (segment["p0_px"][1] + segment["p1_px"][1]) / 2.0)


def line_angle_deg(segment: Mapping[str, Any]) -> float:
    dx = segment["p1_px"][0] - segment["p0_px"][0]
    dy = segment["p1_px"][1] - segment["p0_px"][1]
    angle = math.degrees(math.atan2(dy, dx)) % 180.0
    return angle


def extend_segment_along_line(
    mask,
    *,
    p0_px: Sequence[float],
    p1_px: Sequence[float],
    max_gap_px: int = 18,
    perpendicular_tolerance: int = 2,
) -> dict[str, Any]:
    """Extend a measured line through its own dark support across the page.

    The local window is only a measurement aperture.  This walks along the
    measured direction across the whole page, allowing short gaps (dashed
    lines, text masks) and returns the longest supported run that contains the
    measured segment.  The result is a VISIBLE EXTENT, not a physical member
    end; a run that reaches the page edge is marked as page-clipped.
    """
    import math

    height, width = mask.shape[:2]
    ax, ay = float(p0_px[0]), float(p0_px[1])
    bx, by = float(p1_px[0]), float(p1_px[1])
    dx, dy = bx - ax, by - ay
    length = math.hypot(dx, dy)
    if length < 1e-6:
        return {
            "p0_px": [ax, ay], "p1_px": [bx, by], "length_px": 0.0,
            "support_px": 0, "gap_count": 0,
            "extension_basis": "DEGENERATE",
        }
    ux, uy = dx / length, dy / length
    limit = int(math.hypot(width, height)) + 2
    support: list[bool] = []
    for t in range(-limit, limit + 1):
        x = ax + ux * t
        y = ay + uy * t
        found = False
        for offset in range(-perpendicular_tolerance,
                            perpendicular_tolerance + 1):
            sx = int(round(x - uy * offset))
            sy = int(round(y + ux * offset))
            if 0 <= sx < width and 0 <= sy < height and mask[sy, sx]:
                found = True
                break
        support.append(found)
    # Runs of support, allowing gaps up to max_gap_px.
    runs: list[tuple[int, int, int]] = []
    run_start = None
    last_support = None
    gap = 0
    for index, value in enumerate(support):
        t = index - limit
        if value:
            if run_start is None:
                run_start = t
            last_support = t
            gap = 0
        elif run_start is not None:
            gap += 1
            if gap > max_gap_px:
                runs.append((run_start, last_support, gap))
                run_start = None
                last_support = None
                gap = 0
    if run_start is not None and last_support is not None:
        runs.append((run_start, last_support, gap))
    if not runs:
        return {
            "p0_px": [ax, ay], "p1_px": [bx, by], "length_px": 0.0,
            "support_px": 0, "gap_count": 0,
            "extension_basis": "NO_SUPPORT",
        }
    # The run containing t=0 (the measured segment start) or the longest run
    # when the start falls in a gap.
    containing = [run for run in runs if run[0] <= 0 <= run[1]]
    chosen = containing[0] if containing else max(
        runs, key=lambda run: run[1] - run[0])
    start_t, end_t, gaps = chosen
    ex0 = ax + ux * start_t
    ey0 = ay + uy * start_t
    ex1 = ax + ux * end_t
    ey1 = ay + uy * end_t
    return {
        "p0_px": [float(ex0), float(ey0)],
        "p1_px": [float(ex1), float(ey1)],
        "length_px": float(end_t - start_t),
        "support_px": int(end_t - start_t - gaps),
        "gap_count": int(gaps),
        "max_gap_px": int(max_gap_px),
        "extension_basis": "GLOBAL_DARK_SUPPORT_WITH_GAPS",
        "physical_interpretation": "NONE",
        "endpoint_basis": "VISIBLE_LINEWORK_EXTENT",
        "not_physical_member_end": True,
        "clipped_by_page": bool(
            start_t <= -limit + 2 or end_t >= limit - 2),
    }


def segment_intersection(seg_a: Mapping[str, Any],
                         seg_b: Mapping[str, Any]) -> list[float] | None:
    """Return the crossing point of two finite segments, or None."""
    ax0, ay0 = seg_a["p0_px"]
    ax1, ay1 = seg_a["p1_px"]
    bx0, by0 = seg_b["p0_px"]
    bx1, by1 = seg_b["p1_px"]
    denominator = (ax1 - ax0) * (by1 - by0) - (ay1 - ay0) * (bx1 - bx0)
    if abs(denominator) < 1e-9:
        return None
    t = ((bx0 - ax0) * (by1 - by0) - (by0 - ay0) * (bx1 - bx0)) / denominator
    u = ((bx0 - ax0) * (ay1 - ay0) - (by0 - ay0) * (ax1 - ax0)) / denominator
    if not (-1e-9 <= t <= 1.0 + 1e-9
            and -1e-9 <= u <= 1.0 + 1e-9):
        return None
    return [ax0 + t * (ax1 - ax0), ay0 + t * (ay1 - ay0)]


def grid_support(mask, *, x_px: int | None = None,
                 y_px: int | None = None,
                 band: int = 2) -> dict[str, Any]:
    """Measure dark-pixel support for a candidate grid line."""
    if x_px is None and y_px is None:
        raise ValueError("x_px or y_px is required")
    if x_px is not None:
        left = max(0, x_px - band)
        right = min(mask.shape[1], x_px + band + 1)
        column = mask[:, left:right]
        return {
            "axis": "x",
            "position_px": int(x_px),
            "dark_pixels": int(column.sum()),
            "extent_px": int((column.any(axis=1)).sum()),
            "height_px": int(mask.shape[0]),
        }
    top = max(0, y_px - band)
    bottom = min(mask.shape[0], y_px + band + 1)
    row = mask[top:bottom, :]
    return {
        "axis": "y",
        "position_px": int(y_px),
        "dark_pixels": int(row.sum()),
        "extent_px": int((row.any(axis=0)).sum()),
        "width_px": int(mask.shape[1]),
    }


def find_local_line_candidates(
    gray,
    *,
    label_center_px: Sequence[float],
    text_boxes_px: Sequence[Sequence[float]],
    window_px: float,
    angles: Sequence[float] = DEFAULT_ANGLES,
    prior_angle_deg: float | None = None,
    grid_x_px: Sequence[float] = (),
    grid_y_px: Sequence[float] = (),
    threshold: int = 150,
    max_candidates: int = 8,
) -> list[dict[str, Any]]:
    """Measure and score line candidates in a window around a label.

    The score is a transparent mixture of proximity, visible length, dark
    density and orientation prior, with penalties for a line that coincides
    with a known grid line or sits in a dense parallel hatch field.  It is a
    CANDIDATE score, not a probability that the line is the named member.
    """
    import numpy as np
    from scipy.ndimage import gaussian_filter1d

    height, width = gray.shape[:2]
    cx, cy = float(label_center_px[0]), float(label_center_px[1])
    x0 = max(0, int(round(cx - window_px)))
    x1 = min(width, int(round(cx + window_px)))
    y0 = max(0, int(round(cy - window_px)))
    y1 = min(height, int(round(cy + window_px)))
    if x1 <= x0 or y1 <= y0:
        return []
    local = gray[y0:y1, x0:x1]
    mask = dark_mask(local, threshold)
    local_boxes = []
    for box in text_boxes_px:
        bx0, by0, bx1, by1 = [float(value) for value in box]
        if bx1 < x0 or bx0 > x1 or by1 < y0 or by0 > y1:
            continue
        local_boxes.append((bx0 - x0, by0 - y0, bx1 - x0, by1 - y0))
    mask_boxes(mask, local_boxes, pad=2)
    lines = projection_lines(mask, angles)
    if not lines:
        return []
    page_width = float(width)
    page_height = float(height)
    window_fraction = window_px / max(page_width, page_height)
    scored: list[dict[str, Any]] = []
    for line in lines:
        p0 = [line["p0_px"][0] + x0, line["p0_px"][1] + y0]
        p1 = [line["p1_px"][0] + x0, line["p1_px"][1] + y0]
        distance = _point_segment_distance((cx, cy), p0, p1)
        proximity = max(0.0, 1.0 - distance / max(window_px * 0.65, 1.0))
        length_score = min(1.0, line["length_px"]
                           / max(page_width * 0.10, 1.0))
        density_score = min(1.0, line["density"] / 3.0)
        angle = line_angle_deg({"p0_px": p0, "p1_px": p1})
        if prior_angle_deg is None:
            orientation_score = 0.5
        else:
            delta = abs(angle - prior_angle_deg) % 180.0
            delta = min(delta, 180.0 - delta)
            orientation_score = max(0.0, 1.0 - delta / 75.0)
        grid_penalty = 0.0
        if grid_x_px and (abs(angle) <= 5 or abs(angle - 180) <= 5):
            for gx in grid_x_px:
                if min(abs(p0[0] - gx), abs(p1[0] - gx)) <= 4:
                    grid_penalty = 0.45
                    break
        if grid_y_px and abs(angle - 90) <= 5:
            for gy in grid_y_px:
                if min(abs(p0[1] - gy), abs(p1[1] - gy)) <= 4:
                    grid_penalty = 0.45
                    break
        parallel_neighbours = 0
        for other in lines:
            if other is line:
                continue
            other_angle = float(other["theta_deg"])
            delta = abs(angle - other_angle) % 180.0
            delta = min(delta, 180.0 - delta)
            if delta <= 4.0 and abs(
                    other["rho_px"] - line["rho_px"]) <= page_width * 0.006:
                parallel_neighbours += 1
        hatch_penalty = 0.25 if parallel_neighbours >= 4 else (
            0.10 if parallel_neighbours >= 2 else 0.0)
        score = (0.45 * proximity + 0.25 * length_score
                 + 0.15 * density_score + 0.15 * orientation_score
                 - grid_penalty - hatch_penalty)
        clipped = any(
            point[0] <= x0 + 3 or point[0] >= x1 - 3
            or point[1] <= y0 + 3 or point[1] >= y1 - 3
            for point in (p0, p1))
        scored.append({
            "theta_deg": angle,
            "length_px": float(math.hypot(p1[0] - p0[0], p1[1] - p0[1])),
            "density": float(line["density"]),
            "votes": int(line["votes"]),
            "p0_px": [float(p0[0]), float(p0[1])],
            "p1_px": [float(p1[0]), float(p1[1])],
            "label_distance_px": float(distance),
            "proximity_score": round(float(proximity), 6),
            "length_score": round(float(length_score), 6),
            "density_score": round(float(density_score), 6),
            "orientation_score": round(float(orientation_score), 6),
            "grid_penalty": round(float(grid_penalty), 6),
            "hatch_penalty": round(float(hatch_penalty), 6),
            "parallel_neighbours": parallel_neighbours,
            "score": round(float(score), 6),
            "clipped_by_window": bool(clipped),
            "window_px": [int(x0), int(y0), int(x1), int(y1)],
            "window_fraction_of_page": round(float(window_fraction), 6),
            "measurement_basis": "DARK_PIXEL_PROJECTION_PROFILE",
            "physical_interpretation": "NONE",
        })
    scored.sort(key=lambda item: item["score"], reverse=True)
    # Keep the strongest candidate at each distinct line (angle + offset).
    unique: list[dict[str, Any]] = []
    for item in scored:
        duplicate = False
        for kept in unique:
            angle_delta = abs(item["theta_deg"] - kept["theta_deg"])
            angle_delta = min(angle_delta, 180 - angle_delta)
            if angle_delta <= 3.0:
                midpoint_a = segment_midpoint({"p0_px": item["p0_px"],
                                               "p1_px": item["p1_px"]})
                midpoint_b = segment_midpoint({"p0_px": kept["p0_px"],
                                               "p1_px": kept["p1_px"]})
                if math.hypot(midpoint_a[0] - midpoint_b[0],
                              midpoint_a[1] - midpoint_b[1]) <= 8:
                    duplicate = True
                    break
        if not duplicate:
            unique.append(item)
    return unique[:max_candidates]
