"""M1.19 — independent verifier for the text-position A007 reconstruction.

The verifier never trusts the M1.19 renderer manifest.  It reads the generated PDF
content stream, the M1.14 geometry inventory and the M1.18 text-position inventory,
and checks:

  * source / inventory identity and non-mutation;
  * all 3,657 paths, construction commands, stroke widths and fills;
  * all 354 cubic commands and their control points;
  * all 80 text-show operators, 159 byte strings and 1,041 glyphs;
  * each rendered string and source-derived origin/rotation/size/Tz;
  * all 74 M1.14 text-run relationships;
  * schedule columns, TOTAL row order and title-block mixed origins;
  * no concatenation of separately positioned segments;
  * deterministic output when a second PDF is supplied.

The text strings are extracted with pypdf's visitor; the generated content stream is
parsed separately for paths, stroke widths, Tz/Tc/Tw/Ts/Tr and paint operators.
"""
from __future__ import annotations

import hashlib
import io
import math
from collections import Counter
from pathlib import Path
from typing import Any, Mapping, Sequence

from pypdf import PdfReader
from pypdf.generic import ContentStream

from app.cad_engine import a007_text_position_inventory as text_position
from app.cad_engine import a007_vector_reconstruction as base

__all__ = [
    "VERIFIER_SCHEMA",
    "EXPECTED_SOURCE_SHA256",
    "EXPECTED_M1_14_FINGERPRINT",
    "EXPECTED_M1_18_FINGERPRINT",
    "EXPECTED_M1_17_PDF_SHA256",
    "EXPECTED_PATH_COUNT",
    "EXPECTED_CUBIC_COUNT",
    "EXPECTED_SHOW_COUNT",
    "EXPECTED_STRING_COUNT",
    "EXPECTED_GLYPH_COUNT",
    "EXPECTED_RUN_COUNT",
    "verify_reconstruction",
]

VERIFIER_SCHEMA = "steelspec-a007-m1-19-verification-1"
EXPECTED_SOURCE_SHA256 = (
    "ae5a9891062d1553b4157cc0c7f183886ff5ff386b838ad54de397a58ee93c14")
EXPECTED_M1_14_FINGERPRINT = (
    "d2323bb2bd9fd7db4863527bedb59b94319b19b6b366f67cb833a5f602719153")
EXPECTED_M1_18_FINGERPRINT = (
    "556667f0109b90282eb3a5fe4fbe0ad77f34452bdc4f9d1fb03385e4574a0c79")
EXPECTED_M1_17_PDF_SHA256 = (
    "a17c00dd24738691cc096300479bb53358d55c62224ea8abe57497a2fcd56223")
EXPECTED_PATH_COUNT = 3657
EXPECTED_CUBIC_COUNT = 354
EXPECTED_SHOW_COUNT = 80
EXPECTED_STRING_COUNT = 159
EXPECTED_GLYPH_COUNT = 1041
EXPECTED_RUN_COUNT = 74
PAGE_WIDTH_PT = 792.0
PAGE_HEIGHT_PT = 612.0
SOURCE_WIDTH_EM = 0.603
ANDALE_WIDTH_EM = 0.6001
COURIER_WIDTH_EM = 0.600
ANDALE_PATH = Path("/System/Library/Fonts/Supplemental/Andale Mono.ttf")


def _check(report: dict[str, Any], name: str, passed: bool,
           detail: Any = None) -> None:
    report["checks"][name] = {"passed": bool(passed), "detail": detail}
    if not passed:
        report["passed"] = False


def _compose(first: Sequence[float], second: Sequence[float]
             ) -> tuple[float, float, float, float, float, float]:
    a, b, c, d, e, f = (float(v) for v in first)
    na, nb, nc, nd, ne, nf = (float(v) for v in second)
    return (a * na + b * nc, a * nb + b * nd,
            c * na + d * nc, c * nb + d * nd,
            e * na + f * nc + ne, e * nb + f * nd + nf)


def _apply(matrix: Sequence[float], x: float, y: float) -> tuple[float, float]:
    a, b, c, d, e, f = (float(v) for v in matrix)
    return (a * x + c * y + e, b * x + d * y + f)


def _expected_commands(path: Mapping[str, Any]
                       ) -> list[tuple[str, list[tuple[float, float]]]]:
    sequence = []
    for command in path["commands"]:
        kind = command["kind"]
        points = [tuple(item) for item in command["points_content_pt"]]
        if kind == "M":
            sequence.append(("M", [base._pdf_point(points[0])]))
        elif kind == "L":
            sequence.append(("L", [base._pdf_point(points[0])]))
        elif kind in ("C", "V", "Y"):
            sequence.append(("C", [base._pdf_point(p) for p in points[1:]]))
        elif kind == "RE":
            corners = [base._pdf_point(p) for p in points]
            sequence.append(("M", [corners[0]]))
            for corner in corners[1:]:
                sequence.append(("L", [corner]))
            sequence.append(("H", []))
        elif kind == "H":
            sequence.append(("H", []))
    return sequence


def _parse_paths(operations: Sequence[tuple[Any, Any]]
                 ) -> tuple[list[dict[str, Any]], Counter, Counter, list[float],
                            list[tuple[int, ...]]]:
    paths = []
    construction = Counter()
    paint = Counter()
    widths = []
    dashes = []
    current: list[tuple[str, list[tuple[float, float]]]] = []
    for operands, operator in operations:
        op = operator.decode("latin-1") if isinstance(operator, bytes) else operator
        if op in ("m", "l", "c", "h", "re"):
            construction[op] += 1
            if op == "m":
                current.append(("M", [(float(operands[0]), float(operands[1]))]))
            elif op == "l":
                current.append(("L", [(float(operands[0]), float(operands[1]))]))
            elif op == "c":
                current.append(("C", [
                    (float(operands[0]), float(operands[1])),
                    (float(operands[2]), float(operands[3])),
                    (float(operands[4]), float(operands[5]))]))
            elif op == "h":
                current.append(("H", []))
            elif op == "re":
                x, y, w, h = (float(v) for v in operands[:4])
                current.append(("RE", [(x, y), (x + w, y), (x + w, y + h),
                                       (x, y + h)]))
        elif op in ("S", "s", "f", "F", "f*", "B", "B*", "b", "b*"):
            paint[op] += 1
            paths.append({"commands": current, "paint": op})
            current = []
        elif op == "n":
            current = []
        elif op == "w":
            widths.append(round(float(operands[0]), 6))
        elif op == "d":
            dashes.append(tuple(round(float(v), 6) for v in operands[0]))
    return paths, construction, paint, widths, dashes


def _visitor_runs(pdf_bytes: bytes) -> list[dict[str, Any]]:
    reader = PdfReader(io.BytesIO(pdf_bytes))
    page = reader.pages[0]
    records: list[dict[str, Any]] = []

    def visitor(text, cm, tm, font_dict, font_size):
        raw = str(text).replace("\n", " ").rstrip()
        if not raw:
            return
        ctm = tuple(float(v) for v in (cm if cm is not None
                                       else (1, 0, 0, 1, 0, 0)))
        matrix = tuple(float(v) for v in (tm if tm is not None
                                          else (1, 0, 0, 1, 0, 0)))
        combined = _compose(matrix, ctm)
        records.append({
            "text": raw,
            "origin": [combined[4], combined[5]],
            "rotation_deg": math.degrees(math.atan2(combined[1], combined[0])),
            "font_size_pt": float(font_size or 0.0),
        })

    page.extract_text(visitor_text=visitor)
    return records


def _operator_values(operations: Sequence[tuple[Any, Any]],
                     name: str) -> list[float]:
    values = []
    for operands, operator in operations:
        op = operator.decode("latin-1") if isinstance(operator, bytes) else operator
        if op == name and operands:
            values.append(float(operands[0]))
    return values


def _substitute_width() -> float:
    return ANDALE_WIDTH_EM if ANDALE_PATH.exists() else COURIER_WIDTH_EM


def _expected_tz(segment: Mapping[str, Any]) -> float:
    source_tz = float(segment["text_state"]["horizontal_scale"])
    return 100.0 * (SOURCE_WIDTH_EM * source_tz / _substitute_width())


def _base_origin(segment: Mapping[str, Any]) -> tuple[float, float]:
    content = _apply(_compose(segment["text_matrix_before"],
                              segment["ctm_before"]), 0.0, 0.0)
    display = (content[1], content[0])
    return (display[0], PAGE_HEIGHT_PT - display[1])


def verify_reconstruction(
        pdf_bytes: bytes,
        geometry_inventory: Mapping[str, Any],
        text_inventory: Mapping[str, Any],
        *,
        second_pdf_bytes: bytes | None = None,
        m1_14_path: str | Path | None = None,
        m1_18_path: str | Path | None = None,
        m1_17_path: str | Path | None = None,
        source_path: str | Path | None = None,
        rebuild_text_inventory: bool = False,
) -> dict[str, Any]:
    report: dict[str, Any] = {
        "schema": VERIFIER_SCHEMA,
        "passed": True,
        "checks": {},
        "counts": {},
        "position_errors": {},
        "notes": [],
    }

    # Identity and non-mutation.
    _check(report, "source_sha256",
           text_inventory.get("source", {}).get("sha256")
           == EXPECTED_SOURCE_SHA256,
           text_inventory.get("source", {}).get("sha256"))
    _check(report, "m1_14_fingerprint",
           geometry_inventory.get("fingerprint")
           == EXPECTED_M1_14_FINGERPRINT,
           geometry_inventory.get("fingerprint"))
    recomputed_text = text_position.inventory_fingerprint(text_inventory)
    _check(report, "m1_18_fingerprint",
           text_inventory.get("fingerprint") == EXPECTED_M1_18_FINGERPRINT
           and recomputed_text == EXPECTED_M1_18_FINGERPRINT,
           {"declared": text_inventory.get("fingerprint"),
            "recomputed": recomputed_text})
    _check(report, "m1_14_path_count",
           len(geometry_inventory.get("paths", ())) == EXPECTED_PATH_COUNT,
           len(geometry_inventory.get("paths", ())))
    _check(report, "m1_18_accounting",
           text_inventory.get("accounting", {}).get("show_operator_count")
           == EXPECTED_SHOW_COUNT
           and text_inventory.get("accounting", {}).get("byte_string_count")
           == EXPECTED_STRING_COUNT,
           text_inventory.get("accounting"))

    if rebuild_text_inventory:
        source = source_path or geometry_inventory.get("source", {}).get("path")
        rebuilt = text_position.build_text_position_inventory(
            source, m1_14_path)
        _check(report, "text_inventory_reproducible",
               rebuilt.fingerprint == EXPECTED_M1_18_FINGERPRINT,
               rebuilt.fingerprint)

    if m1_14_path is not None:
        _check(report, "m1_14_file_unchanged",
               hashlib.sha256(Path(m1_14_path).read_bytes()).hexdigest()
               == "2ac00e25a3e4d739c6e7a9ec3821bb3237dce39faae060b0f5e29cd704431c51",
               None)
    if m1_18_path is not None:
        _check(report, "m1_18_file_unchanged",
               hashlib.sha256(Path(m1_18_path).read_bytes()).hexdigest()
               == "b19260c4a05b27543bdc17ed47260c61a3aa39db736ea0f03b0f0b45fdcb2758",
               None)
    if m1_17_path is not None:
        _check(report, "m1_17_pdf_unchanged",
               hashlib.sha256(Path(m1_17_path).read_bytes()).hexdigest()
               == EXPECTED_M1_17_PDF_SHA256, None)
    if source_path is not None:
        _check(report, "source_file_unchanged",
               hashlib.sha256(Path(source_path).read_bytes()).hexdigest()
               == EXPECTED_SOURCE_SHA256, None)

    # Page and content stream.
    reader = PdfReader(io.BytesIO(pdf_bytes))
    page = reader.pages[0]
    operations = list(ContentStream(page.get_contents(), reader).operations)
    _check(report, "page_size",
           abs(float(page.mediabox.width) - PAGE_WIDTH_PT) < 1e-6
           and abs(float(page.mediabox.height) - PAGE_HEIGHT_PT) < 1e-6,
           [float(page.mediabox.width), float(page.mediabox.height)])
    _check(report, "no_xobject",
           not page.get("/Resources", {}).get("/XObject"), None)

    paths, construction, paint, widths, dashes = _parse_paths(operations)
    _check(report, "painted_path_count",
           len(paths) == EXPECTED_PATH_COUNT, len(paths))
    _check(report, "paint_operators",
           paint.get("S") == 3446 and paint.get("f*") == 211
           and paint.get("f") is None and paint.get("B*") is None,
           dict(paint))
    _check(report, "stroke_widths",
           len(widths) == EXPECTED_PATH_COUNT and set(widths) == {0.24},
           {"count": len(widths), "values": sorted(set(widths))})
    _check(report, "construction_counts",
           construction.get("m") == 3657 and construction.get("c") == 354,
           dict(construction))

    # Geometry against M1.14 (independent of the renderer manifest).
    ordered = sorted(geometry_inventory["paths"],
                     key=lambda item: (item["operator_start"],
                                       item["operator_end"],
                                       item["path_id"]))
    geometry_mismatches = []
    for path, rendered in zip(ordered, paths):
        expected = _expected_commands(path)
        actual = rendered["commands"]
        if len(expected) != len(actual):
            geometry_mismatches.append({"path_id": path["path_id"],
                                        "reason": "command count"})
            continue
        for (ekind, epoints), (akind, apoints) in zip(expected, actual):
            if ekind != akind or len(epoints) != len(apoints):
                geometry_mismatches.append({"path_id": path["path_id"],
                                            "reason": "kind/arity"})
                break
            if any(abs(ex - ax) > 1e-3 or abs(ey - ay) > 1e-3
                   for (ex, ey), (ax, ay) in zip(epoints, apoints)):
                geometry_mismatches.append({"path_id": path["path_id"],
                                            "reason": "point"})
                break
    _check(report, "path_geometry_matches_m1_14",
           len(geometry_mismatches) == 0, geometry_mismatches[:10])
    _check(report, "no_missing_or_extra_paths",
           len(paths) == EXPECTED_PATH_COUNT
           and len(ordered) == EXPECTED_PATH_COUNT, None)

    expected_cubics = []
    for path in geometry_inventory["paths"]:
        for command in path["commands"]:
            if command["kind"] in ("C", "V", "Y"):
                points = [tuple(item) for item in command["points_content_pt"]]
                expected_cubics.append(tuple(
                    tuple(round(v, 3) for v in base._pdf_point(p))
                    for p in points[1:]))
    rendered_cubics = []
    for path in paths:
        for kind, points in path["commands"]:
            if kind == "C":
                rendered_cubics.append(tuple(
                    tuple(round(v, 3) for v in point) for point in points))
    expected_counter = Counter(expected_cubics)
    rendered_counter = Counter(rendered_cubics)
    _check(report, "cubic_commands",
           len(rendered_cubics) == EXPECTED_CUBIC_COUNT
           and rendered_counter == expected_counter,
           {"rendered": len(rendered_cubics),
            "expected": len(expected_cubics),
            "missing": sum((expected_counter - rendered_counter).values()),
            "extra": sum((rendered_counter - expected_counter).values())})

    # Text extraction and comparison.
    segments = list(text_inventory["byte_strings"])
    runs = _visitor_runs(pdf_bytes)
    _check(report, "text_string_count",
           len(runs) == EXPECTED_STRING_COUNT, len(runs))
    _check(report, "glyph_count",
           sum(len(segment["decoded_text"]) for segment in segments)
           == EXPECTED_GLYPH_COUNT
           and sum(len(record["text"]) for record in runs) == EXPECTED_GLYPH_COUNT,
           {"inventory": sum(len(segment["decoded_text"])
                             for segment in segments),
            "rendered": sum(len(record["text"]) for record in runs)})

    string_mismatches = []
    origin_errors = []
    rotation_errors = []
    size_errors = []
    for segment, record in zip(segments, runs):
        if segment["decoded_text"] != record["text"]:
            string_mismatches.append({
                "segment_id": segment["segment_id"],
                "expected": segment["decoded_text"],
                "actual": record["text"]})
        expected_origin = _base_origin(segment)
        error = max(abs(expected_origin[0] - record["origin"][0]),
                    abs(expected_origin[1] - record["origin"][1]))
        origin_errors.append({"segment_id": segment["segment_id"],
                              "error_pt": error})
        expected_rotation = 90.0 - math.degrees(math.atan2(
            segment["text_matrix_before"][1],
            segment["text_matrix_before"][0]))
        difference = (record["rotation_deg"] - expected_rotation) % 360.0
        rotation_errors.append(min(difference, 360.0 - difference))
        size_errors.append(abs(record["font_size_pt"]
                               - float(segment["text_state"]["font_size_pt"])))
    _check(report, "text_strings_match_m1_18",
           len(string_mismatches) == 0, string_mismatches[:10])
    max_origin = max((item["error_pt"] for item in origin_errors), default=0.0)
    _check(report, "text_origins_match_source",
           max_origin <= 0.01, {"max_error_pt": max_origin})
    report["position_errors"]["text_max_origin_error_pt"] = max_origin
    _check(report, "text_rotations_match_source",
           max(rotation_errors, default=0.0) <= 0.01,
           {"max_error_deg": max(rotation_errors, default=0.0)})
    _check(report, "text_sizes_match_source",
           max(size_errors, default=0.0) <= 1e-6,
           {"max_error_pt": max(size_errors, default=0.0)})

    tz_values = _operator_values(operations, "Tz")
    tc_values = _operator_values(operations, "Tc")
    tw_values = _operator_values(operations, "Tw")
    ts_values = _operator_values(operations, "Ts")
    tr_values = _operator_values(operations, "Tr")
    expected_tz = [_expected_tz(segment) for segment in segments]
    _check(report, "horizontal_scale",
           len(tz_values) == EXPECTED_STRING_COUNT
           and all(abs(a - b) <= 1e-3 for a, b in zip(tz_values, expected_tz)),
           {"count": len(tz_values),
            "unique": sorted({round(v, 6) for v in tz_values})})
    _check(report, "char_spacing",
           len(tc_values) == EXPECTED_STRING_COUNT
           and all(abs(v - float(s["text_state"]["char_spacing_pt"])) <= 1e-9
                   for v, s in zip(tc_values, segments)),
           {"count": len(tc_values)})
    _check(report, "word_spacing",
           len(tw_values) == EXPECTED_STRING_COUNT
           and all(abs(v - float(s["text_state"]["word_spacing_pt"])) <= 1e-9
                   for v, s in zip(tw_values, segments)),
           {"count": len(tw_values)})
    _check(report, "text_rise",
           len(ts_values) == EXPECTED_STRING_COUNT
           and all(abs(v - float(s["text_state"]["rise_pt"])) <= 1e-9
                   for v, s in zip(ts_values, segments)),
           {"count": len(ts_values)})
    _check(report, "text_render_mode",
           all(abs(v) <= 1e-9 for v in tr_values)
           if tr_values else True,
           {"values": sorted(set(tr_values))})

    # No concatenation of separately positioned segments.
    multi_segment_runs = [
        run for run in text_inventory["m1_14_relation"]["runs"]
        if len(run["linked_segment_ids"]) > 1]
    # A legitimate single show elsewhere may have the same text as a multi-show
    # run (e.g. the schedule MARK "032X" and the character-level main-elevation
    # run "032X").  Those are not concatenation evidence; exclude them.
    individual_texts = {segment["decoded_text"] for segment in segments}
    forbidden = {run["raw_text"] for run in multi_segment_runs
                 if run["raw_text"] not in individual_texts}
    rendered_texts = {record["text"] for record in runs}
    concatenated = sorted(forbidden & rendered_texts)
    _check(report, "no_concatenated_multi_show_runs",
           not concatenated, concatenated[:10])

    # 74 M1.14 relationships, checked through rendered strings.
    by_segment_id = {segment["segment_id"]: record["text"]
                     for segment, record in zip(segments, runs)}
    relation_mismatches = []
    for run in text_inventory["m1_14_relation"]["runs"]:
        linked = run["linked_segment_ids"]
        if not linked or any(segment_id not in by_segment_id
                             for segment_id in linked):
            relation_mismatches.append({"text_id": run["text_id"],
                                        "reason": "missing segment"})
            continue
        rendered = "".join(by_segment_id[segment_id] for segment_id in linked)
        if strip_whitespace(rendered) != strip_whitespace(run["raw_text"]):
            relation_mismatches.append({"text_id": run["text_id"],
                                        "reason": "text"})
    _check(report, "m1_14_run_relationships",
           len(text_inventory["m1_14_relation"]["runs"]) == EXPECTED_RUN_COUNT
           and not relation_mismatches,
           relation_mismatches[:10])

    # Schedule columns.
    schedule_rows = text_inventory["known_areas"]["material_schedule_rows"]
    schedule_errors = []
    for row in schedule_rows["rows"]:
        for column in row["columns"]:
            record = None
            for segment, candidate in zip(segments, runs):
                if segment["segment_id"] == column["segment_id"]:
                    record = candidate
                    break
            if record is None:
                schedule_errors.append({"segment_id": column["segment_id"],
                                        "reason": "missing"})
                continue
            display = column["source_origin_display_pt"]
            expected_origin = (display[0], PAGE_HEIGHT_PT - display[1])
            error = max(abs(record["origin"][0] - expected_origin[0]),
                        abs(record["origin"][1] - expected_origin[1]))
            if record["text"] != column["decoded_text"] or error > 0.01:
                schedule_errors.append({
                    "segment_id": column["segment_id"],
                    "text": record["text"],
                    "expected_text": column["decoded_text"],
                    "origin_error_pt": error})
    _check(report, "schedule_columns",
           schedule_rows["row_count"] == 8
           and sum(len(row["columns"]) for row in schedule_rows["rows"]) == 56
           and not schedule_errors, schedule_errors[:10])
    report["position_errors"]["schedule_max_origin_error_pt"] = max(
        (max(abs(record["origin"][0]
                 - column["source_origin_display_pt"][0]),
             abs(record["origin"][1]
                 - (PAGE_HEIGHT_PT
                    - column["source_origin_display_pt"][1])))
         for row in schedule_rows["rows"] for column in row["columns"]
         for segment, record in zip(segments, runs)
         if segment["segment_id"] == column["segment_id"]), default=0.0)

    # TOTAL row.
    total = text_inventory["known_areas"]["total_row"]
    total_records = []
    for item in total["shows"]:
        record = next((candidate for segment, candidate in zip(segments, runs)
                       if segment["segment_id"] == item["segment_id"]), None)
        total_records.append(record)
    total_ok = all(record is not None for record in total_records)
    total_errors = []
    if total_ok:
        total_ok = (sorted(record["text"] for record in total_records)
                    == sorted(item["decoded_text"] for item in total["shows"]))
        for record, item in zip(total_records, total["shows"]):
            display = item["source_origin_display_pt"]
            total_errors.append(max(
                abs(record["origin"][0] - display[0]),
                abs(record["origin"][1] - (PAGE_HEIGHT_PT - display[1]))))
        total_ok = total_ok and all(error <= 0.01 for error in total_errors)
        visual = [record["text"] for record in sorted(
            total_records, key=lambda record: record["origin"][0])]
        total_ok = total_ok and visual == ["TOTAL", " 9.57", "316.5"]
        total_ok = total_ok and "316.5 9.57TOTAL" not in rendered_texts
    report["position_errors"]["total_row_max_origin_error_pt"] = max(
        total_errors, default=0.0)
    _check(report, "total_row_order_and_positions", total_ok,
           [record["text"] if record else None for record in total_records])

    # Title-block mixed-origin blocks.
    title_errors = []
    title_error_values = []
    for block in text_inventory["known_areas"]["title_block_blocks"]["blocks"]:
        for show in block["shows"]:
            record = next((candidate for segment, candidate in zip(segments, runs)
                           if segment["segment_id"] == show["segment_id"]), None)
            if record is None:
                title_errors.append({"segment_id": show["segment_id"],
                                     "reason": "missing"})
                continue
            display = show["source_origin_display_pt"]
            error = max(
                abs(record["origin"][0] - display[0]),
                abs(record["origin"][1] - (PAGE_HEIGHT_PT - display[1])))
            title_error_values.append(error)
            if record["text"] != show["decoded_text"] or error > 0.01:
                title_errors.append({"segment_id": show["segment_id"],
                                     "origin_error_pt": error})
    _check(report, "title_block_positions", not title_errors,
           title_errors[:10])
    report["position_errors"]["title_block_max_origin_error_pt"] = max(
        title_error_values, default=0.0)

    # Leading spaces: no pypdf-inserted spaces; literal spaces preserved.
    edge = text_inventory["known_areas"]["leading_space_runs"]
    edge_errors = []
    for item in edge["runs"]:
        linked = item["linked_segment_ids"]
        if not linked or linked[0] not in by_segment_id:
            edge_errors.append({"text_id": item["text_id"],
                                "reason": "missing segment"})
            continue
        rendered = by_segment_id[linked[0]]
        literal = item["literal_leading_space"]
        if literal and not rendered.startswith(" "):
            edge_errors.append({"text_id": item["text_id"],
                                "reason": "lost literal leading space"})
        if item["pypdf_inserted_leading_space"] and rendered.startswith(" "):
            edge_errors.append({"text_id": item["text_id"],
                                "reason": "retained pypdf leading space"})
    _check(report, "leading_spaces", not edge_errors, edge_errors[:10])

    # Determinism.
    if second_pdf_bytes is not None:
        _check(report, "deterministic",
               hashlib.sha256(pdf_bytes).hexdigest()
               == hashlib.sha256(second_pdf_bytes).hexdigest(),
               {"first": hashlib.sha256(pdf_bytes).hexdigest(),
                "second": hashlib.sha256(second_pdf_bytes).hexdigest()})

    report["counts"] = {
        "paths": len(paths),
        "cubic_commands": len(rendered_cubics),
        "text_show_operators": len(text_inventory["show_operators"]),
        "text_strings": len(runs),
        "glyphs": sum(len(record["text"]) for record in runs),
        "m1_14_runs": len(text_inventory["m1_14_relation"]["runs"]),
        "schedule_columns": sum(len(row["columns"])
                                for row in schedule_rows["rows"]),
    }
    return report


def strip_whitespace(text: str) -> str:
    return "".join((text or "").split())
