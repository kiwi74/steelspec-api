"""M1.21 — evidence-based A007 multi-view component reconciliation.

Builds on the accepted M1.20 drawing-object interpretation.  It proposes candidate
physical-component identities only where the source drawing supplies evidence, keeps
insufficiently supported objects separate, and records the evidence for and against
every proposed relationship.

This is a CANDIDATE COMPONENT MODEL, not an engineering-approved fabrication model.
No hole diameter, bolt size, weld size, plate thickness, connection geometry or
engineering relationship is inferred.  The M1.14, M1.18, M1.19 and M1.20 artifacts,
the geometry register, the plate interpretation and the frozen A007 specification are
read-only.

EVIDENCE KINDS
==============
  DIRECT_SOURCE_GEOMETRY     observed paths, spans, bboxes, line roles
  DIRECT_SOURCE_TEXT         source text-show strings and positions
  GEOMETRIC_SIMILARITY       span/depth ratios and shape comparisons
  POSITIONAL_ASSOCIATION     proximity/overlap between drawing content
  TEXT_ASSOCIATION           mark/dimension/annotation text near geometry
  SCHEDULE_TEXT_ASSOCIATION  drawing mark linked to a material-schedule row
  PRIOR_REVIEW_EVIDENCE      prior reviewed plate/section evidence
  INFERRED_COMPONENT_IDENTITY  a candidate shared identity, never a fact
  UNRESOLVED_EVIDENCE        evidence that limits or contradicts a relationship
"""
from __future__ import annotations

import hashlib
import json
import html
import math
from collections import Counter
from pathlib import Path
from typing import Any, Mapping, Sequence

from app.cad_engine import a007_plate_interpretation as plate_prior
from app.cad_engine import a007_text_position_inventory as text_position

__all__ = [
    "SCHEMA",
    "VERSION",
    "SOURCE_SHA256",
    "M1_14_FINGERPRINT",
    "M1_18_FINGERPRINT",
    "M1_19_PDF_SHA256",
    "M1_20_FINGERPRINT",
    "COMPONENT_TYPES",
    "RELATIONSHIP_TYPES",
    "EVIDENCE_KINDS",
    "CONFIDENCE_LEVELS",
    "STATUSES",
    "ReconciliationError",
    "build_component_model",
    "write_component_model",
    "write_schema",
    "write_review_html",
    "component_model_fingerprint",
]

SCHEMA = "steelspec-a007-component-model-1"
VERSION = "1.0.0"
SOURCE_SHA256 = (
    "ae5a9891062d1553b4157cc0c7f183886ff5ff386b838ad54de397a58ee93c14")
M1_14_FINGERPRINT = (
    "d2323bb2bd9fd7db4863527bedb59b94319b19b6b366f67cb833a5f602719153")
M1_18_FINGERPRINT = (
    "556667f0109b90282eb3a5fe4fbe0ad77f34452bdc4f9d1fb03385e4574a0c79")
M1_19_PDF_SHA256 = (
    "a179b2410e26f461163c4444a691ea83a3ceadb47218bea86f07c7ef87b25ef0")
M1_20_FINGERPRINT = (
    "743c86cc5e05f8031abe0b771c1cdd827457e6fa8743123e0d41fb51edd17742")
M1_14_FILE_SHA256 = (
    "2ac00e25a3e4d739c6e7a9ec3821bb3237dce39faae060b0f5e29cd704431c51")
M1_18_FILE_SHA256 = (
    "b19260c4a05b27543bdc17ed47260c61a3aa39db736ea0f03b0f0b45fdcb2758")
COMPONENT_TYPES = (
    "PFC_MEMBER_COMPONENT_CANDIDATE",
    "PLATE_COMPONENT_CANDIDATE",
)
RELATIONSHIP_TYPES = (
    "MULTI_VIEW_SAME_COMPONENT_CANDIDATE",
    "SECTION_CORROBORATION_CANDIDATE",
    "VIEW_ABSENCE_EVIDENCE",
    "DISTINCT_COMPONENT_EVIDENCE",
    "SINGLE_VIEW_ONLY",
    "NO_SHARED_REPRESENTATION_ESTABLISHED",
    "SCHEDULE_TEXT_ASSOCIATION",
    "DIMENSION_TEXT_ASSOCIATION",
    "ANNOTATION_ASSOCIATION",
    "CONNECTION_INTERFACE_CANDIDATE",
)
EVIDENCE_KINDS = (
    "DIRECT_SOURCE_GEOMETRY",
    "DIRECT_SOURCE_TEXT",
    "GEOMETRIC_SIMILARITY",
    "POSITIONAL_ASSOCIATION",
    "TEXT_ASSOCIATION",
    "SCHEDULE_TEXT_ASSOCIATION",
    "PRIOR_REVIEW_EVIDENCE",
    "INFERRED_COMPONENT_IDENTITY",
    "UNRESOLVED_EVIDENCE",
)
CONFIDENCE_LEVELS = ("HIGH", "MODERATE", "LOW", "UNRESOLVED")
STATUSES = ("CANDIDATE", "UNRESOLVED")
VIEW_NAMES = (
    "MAIN_ELEVATION_UPPER_GROUP",
    "MAIN_ELEVATION",
    "SECTION_A_A",
    "SECTION_B_B",
    "ENLARGED_DETAIL",
    "MATERIAL_SCHEDULE",
    "TITLE_BLOCK",
    "SHEET_BORDER",
)
DIMENSION_OBJECT_COMPONENT = {
    "A007-P7-OBJ-0034": ["CMP-0002"],
    "A007-P7-OBJ-0035": ["CMP-0001"],
    "A007-P7-OBJ-0036": ["CMP-0001"],
    "A007-P7-OBJ-0037": ["CMP-0003"],
}


class ReconciliationError(ValueError):
    """The M1.20 model or its source artifacts cannot support reconciliation."""


# --------------------------------------------------------------------------------------
# Loading and helpers.
# --------------------------------------------------------------------------------------
def _load_json(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _check_sha(path: str | Path, expected: str, label: str) -> str:
    sha = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    if sha != expected:
        raise ReconciliationError(f"{label} SHA-256 is {sha}, expected {expected}")
    return sha


def _load_m1_20(path: str | Path) -> dict[str, Any]:
    data = _load_json(path)
    if data.get("schema") != "steelspec-a007-object-interpretation-1":
        raise ReconciliationError("M1.20 schema changed")
    fingerprint = interpretation_fingerprint_like(data)
    if fingerprint != M1_20_FINGERPRINT or data.get("fingerprint") != fingerprint:
        raise ReconciliationError(
            f"M1.20 fingerprint is {data.get('fingerprint')!r}/{fingerprint!r}, "
            f"expected {M1_20_FINGERPRINT!r}")
    return data


def interpretation_fingerprint_like(mapping: Mapping[str, Any]) -> str:
    payload = {key: value for key, value in mapping.items()
               if key != "fingerprint"}
    return hashlib.sha256(json.dumps(
        payload, sort_keys=True, separators=(",", ":"),
        ensure_ascii=False).encode("utf-8")).hexdigest()


def _load_geometry(path: str | Path) -> dict[str, Any]:
    data = _load_json(path)
    if data.get("fingerprint") != M1_14_FINGERPRINT:
        raise ReconciliationError("M1.14 fingerprint changed")
    if data.get("source", {}).get("sha256") != SOURCE_SHA256:
        raise ReconciliationError("M1.14 source SHA-256 changed")
    return data


def _load_text(path: str | Path) -> dict[str, Any]:
    data = _load_json(path)
    fingerprint = text_position.inventory_fingerprint(data)
    if fingerprint != M1_18_FINGERPRINT or data.get("fingerprint") != fingerprint:
        raise ReconciliationError("M1.18 fingerprint changed")
    return data


def _bbox(object_record: Mapping[str, Any]) -> list[float]:
    return [float(value) for value in
            object_record["geometry"]["bbox_display_pt"]]


def _span(object_record: Mapping[str, Any]) -> tuple[float, float]:
    box = _bbox(object_record)
    return (box[2] - box[0], box[3] - box[1])


def _object(m1_20: Mapping[str, Any], object_id: str) -> dict[str, Any]:
    for object_record in m1_20["objects"]:
        if object_record["object_id"] == object_id:
            return object_record
    raise ReconciliationError(f"M1.20 object {object_id} not found")


def _path_ids(object_record: Mapping[str, Any]) -> list[str]:
    return list(object_record.get("source_path_ids", ()))


def _text_ids(object_record: Mapping[str, Any]) -> list[str]:
    return list(object_record.get("source_text_segment_ids", ()))


def _operator_ranges(object_record: Mapping[str, Any]) -> list[list[int]]:
    return [list(value) for value in
            object_record.get("source_operator_ranges", ())]


def _range_overlap(left: Sequence[int], right: Sequence[int]) -> bool:
    return not (left[1] < right[0] or left[0] > right[1])


def _relationship(relationship_id: str, relationship_type: str,
                  component_ids: Sequence[str],
                  representations: Sequence[Mapping[str, Any]],
                  views: Sequence[str],
                  evidence_for: Sequence[Mapping[str, Any]],
                  evidence_against: Sequence[Mapping[str, Any]],
                  confidence: str, confidence_basis: str,
                  alternative_hypotheses: Sequence[str],
                  unresolved_questions: Sequence[str],
                  provenance: Mapping[str, Any],
                  extra: Mapping[str, Any] | None = None
                  ) -> dict[str, Any]:
    record = {
        "relationship_id": relationship_id,
        "relationship_type": relationship_type,
        "component_ids": list(component_ids),
        "representation_ids": [item["representation_id"]
                               for item in representations],
        "source_object_ids": sorted({item["m1_20_object_id"]
                                     for item in representations}),
        "source_path_ids": sorted({path_id
                                   for item in representations
                                   for path_id in item["source_path_ids"]}),
        "source_text_segment_ids": sorted({
            segment_id for item in representations
            for segment_id in item["source_text_segment_ids"]}),
        "views": list(views),
        "evidence_for": [dict(item) for item in evidence_for],
        "evidence_against": [dict(item) for item in evidence_against],
        "confidence": confidence,
        "confidence_basis": confidence_basis,
        "alternative_hypotheses": list(alternative_hypotheses),
        "unresolved_questions": list(unresolved_questions),
        "reviewer_decision": {"status": "PENDING", "reviewer": None,
                              "note": None, "decided_at": None},
        "provenance": dict(provenance),
    }
    if extra:
        record.update(extra)
    return record


# --------------------------------------------------------------------------------------
# Builder.
# --------------------------------------------------------------------------------------
def build_component_model(
        geometry_path: str | Path,
        text_path: str | Path,
        m1_19_pdf_path: str | Path,
        m1_20_path: str | Path,
) -> dict[str, Any]:
    geometry = _load_geometry(geometry_path)
    text_inventory = _load_text(text_path)
    m1_19_sha = _check_sha(m1_19_pdf_path, M1_19_PDF_SHA256, "M1.19 PDF")
    m1_20 = _load_m1_20(m1_20_path)
    m1_14_file_sha = _check_sha(geometry_path, M1_14_FILE_SHA256,
                                "M1.14 inventory")
    m1_18_file_sha = _check_sha(text_path, M1_18_FILE_SHA256,
                                "M1.18 inventory")
    m1_20_file_sha = hashlib.sha256(Path(m1_20_path).read_bytes()).hexdigest()

    path_by_id = {path["path_id"]: path for path in geometry["paths"]}
    segment_by_id = {segment["segment_id"]: segment
                     for segment in text_inventory["byte_strings"]}
    provenance = {
        "source_sha256": SOURCE_SHA256,
        "m1_14_fingerprint": M1_14_FINGERPRINT,
        "m1_18_fingerprint": M1_18_FINGERPRINT,
        "m1_19_pdf_sha256": m1_19_sha,
        "m1_20_fingerprint": M1_20_FINGERPRINT,
    }

    upper = _object(m1_20, "A007-P7-OBJ-0001")
    main = _object(m1_20, "A007-P7-OBJ-0002")
    left_column = _object(m1_20, "A007-P7-OBJ-0003")
    right_column = _object(m1_20, "A007-P7-OBJ-0004")
    plate = _object(m1_20, "A007-P7-OBJ-0009")
    right_connection = _object(m1_20, "A007-P7-OBJ-0010")
    section_bb = _object(m1_20, "A007-P7-OBJ-0069")
    section_aa = _object(m1_20, "A007-P7-OBJ-0068")
    detail = _object(m1_20, "A007-P7-OBJ-0070")

    # Section B-B plate subset from the prior reviewed operator ranges.
    bb_ranges = [list(value) for value in plate_prior.BB_PLATE_OPERATOR_RANGES]
    bb_subset = [
        path_id for path_id in _path_ids(section_bb)
        if any(_range_overlap([path_by_id[path_id]["operator_start"],
                               path_by_id[path_id]["operator_end"]], rng)
               for rng in bb_ranges)]
    aa_matching = [
        path_id for path_id in _path_ids(section_aa)
        if any(_range_overlap([path_by_id[path_id]["operator_start"],
                               path_by_id[path_id]["operator_end"]], rng)
               for rng in bb_ranges)]

    def representation(representation_id: str, object_record: Mapping[str, Any],
                       view: str, basis: str,
                       path_ids: Sequence[str] | None = None,
                       text_ids: Sequence[str] | None = None,
                       subset_basis: str | None = None) -> dict[str, Any]:
        chosen_paths = list(path_ids if path_ids is not None
                            else _path_ids(object_record))
        chosen_text = list(text_ids if text_ids is not None
                           else _text_ids(object_record))
        boxes = [path_by_id[path_id]["display_bbox_pt"]
                 for path_id in chosen_paths]
        if boxes:
            bbox = [min(b[0] for b in boxes), min(b[1] for b in boxes),
                    max(b[2] for b in boxes), max(b[3] for b in boxes)]
        else:
            bbox = [0.0, 0.0, 0.0, 0.0]
        return {
            "representation_id": representation_id,
            "m1_20_object_id": object_record["object_id"],
            "m1_20_candidate_type": object_record["candidate_type"],
            "view": view,
            "source_path_ids": chosen_paths,
            "source_text_segment_ids": chosen_text,
            "source_operator_ranges": [
                [path_by_id[path_id]["operator_start"],
                 path_by_id[path_id]["operator_end"]]
                for path_id in chosen_paths],
            "bbox_display_pt": [round(value, 4) for value in bbox],
            "path_count": len(chosen_paths),
            "text_count": len(chosen_text),
            "representation_basis": basis,
            "path_subset": path_ids is not None,
            "subset_basis": subset_basis,
        }

    # ---- Schedule rows and text segment references. ----
    schedule_rows = text_inventory["known_areas"]["material_schedule_rows"]["rows"]
    schedule_by_mark = {}
    for row in schedule_rows:
        columns = {column["column"]: column for column in row["columns"]}
        mark = columns.get("MARK", {}).get("decoded_text", "").strip()
        if mark:
            schedule_by_mark[mark] = {
                "row": row,
                "columns": columns,
                "text_segment_ids": [column["segment_id"]
                                     for column in row["columns"]],
                "printed_values": {name: column["decoded_text"].strip()
                                   for name, column in columns.items()},
            }

    # ---- Component 1: 006X candidate shared identity. ----
    upper_span = _span(upper)
    main_span = _span(main)
    ratio = upper_span[1] / main_span[1] if main_span[1] else None
    schedule_006x = schedule_by_mark.get("006X")
    description = (schedule_006x["printed_values"].get("DESCRIPTION")
                   if schedule_006x else None)
    expected_ratio = None
    if description and "X" in description.upper():
        parts = description.upper().split("PFC")[0].split("X")
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            expected_ratio = int(parts[1]) / int(parts[0])
    rep_upper = representation(
        "REP-0001", upper, "MAIN_ELEVATION_UPPER_GROUP",
        "M1.20 long-line pair; upper horizontal group above the main beam")
    rep_main = representation(
        "REP-0002", main, "MAIN_ELEVATION",
        "M1.20 long-line pair; main beam group in the elevation")
    component_1: dict[str, Any] = {
        "component_id": "CMP-0001",
        "candidate_type": "PFC_MEMBER_COMPONENT_CANDIDATE",
        "status": "CANDIDATE",
        "confidence": "MODERATE",
        "confidence_basis": (
            "same 006X mark, identical 497.28 pt span, and a depth ratio matching "
            "the schedule description; no explicit plan/elevation label"),
        "representations": [rep_upper, rep_main],
        "schedule_mark_associations": [{
            "mark": "006X",
            "schedule_text_run_id": ("A007-P7-FULLTEXT-0030"
                                     if schedule_006x else None),
            "printed_schedule_values": (schedule_006x["printed_values"]
                                        if schedule_006x else None),
            "text_segment_ids": (schedule_006x["text_segment_ids"]
                                 if schedule_006x else []),
            "confidence": "MODERATE",
            "type_confidence": "LOW",
            "basis": ("drawing mark 006X and material-schedule row 006X; the "
                      "schedule is not independently derived from structural "
                      "design drawings"),
        }] if schedule_006x else [],
        "dimension_associations": [],
        "annotation_associations": [],
        "connection_interface_ids": ["INT-0001", "INT-0002"],
        "evidence_for": [
            {"evidence_class": "DIRECT_SOURCE_TEXT",
             "basis": ("both groups carry the 006X mark (M1.20 source text "
                       "segment references)"),
             "source_ids": _text_ids(upper) + _text_ids(main)},
            {"evidence_class": "DIRECT_SOURCE_GEOMETRY",
             "basis": (f"upper group span {upper_span[0]:.3f} x "
                       f"{upper_span[1]:.3f} pt; main group span "
                       f"{main_span[0]:.3f} x {main_span[1]:.3f} pt; both spans "
                       f"are identical"),
             "source_ids": _path_ids(upper) + _path_ids(main)},
            {"evidence_class": "GEOMETRIC_SIMILARITY",
             "basis": (f"upper/main depth ratio {ratio:.6f}; schedule description "
                       f"{description!r} gives 75/200 = {expected_ratio}"
                       if ratio is not None and expected_ratio is not None else
                       "depth ratio comparison unavailable"),
             "source_ids": _path_ids(upper) + _path_ids(main)},
            {"evidence_class": "TEXT_ASSOCIATION",
             "basis": ("dimension texts 7821 (upper) and 7645 + 88 + 88 (main) "
                       "both total 7821; printed text only, not an engineering "
                       "measurement"),
             "source_ids": (["A007-P7-OBJ-0036"] if True else [])
             + ["A007-P7-OBJ-0035"]},
            {"evidence_class": "SCHEDULE_TEXT_ASSOCIATION",
             "basis": ("schedule row 006X / 200X75PFC / length 7821; text "
                       "association only"),
             "source_ids": (schedule_006x["text_segment_ids"]
                            if schedule_006x else [])},
            {"evidence_class": "INFERRED_COMPONENT_IDENTITY",
             "basis": ("candidate: the upper and main groups may be plan/elevation "
                       "representations of one physical 006X member"),
             "source_ids": ["CMP-0001"]},
        ],
        "evidence_against": [
            {"evidence_class": "UNRESOLVED_EVIDENCE",
             "basis": ("the drawing has no explicit PLAN or ELEVATION label; both "
                       "M1.20 groups lie in the M1.14 main-elevation view box"),
             "source_ids": _text_ids(upper) + _text_ids(main)},
            {"evidence_class": "UNRESOLVED_EVIDENCE",
             "basis": ("the upper group is isolated above the frame and has no "
                       "projection or alignment lines connecting it to the main "
                       "beam"),
             "source_ids": _path_ids(upper)},
            {"evidence_class": "UNRESOLVED_EVIDENCE",
             "basis": ("the identical span/ratio is also consistent with two "
                       "separate members of the same section and length sharing "
                       "the 006X mark"),
             "source_ids": _path_ids(upper) + _path_ids(main)},
            {"evidence_class": "UNRESOLVED_EVIDENCE",
             "basis": ("the schedule section type is a text association, not an "
                       "independently derived structural property"),
             "source_ids": (schedule_006x["text_segment_ids"]
                            if schedule_006x else [])},
        ],
        "alternative_hypotheses": [
            "two views (plan/elevation) of one 006X physical member",
            "two separate physical members sharing the 006X mark and length",
            "one physical member plus a repeated or graphic representation",
            "unresolved relationship",
        ],
        "unresolved_questions": [
            "Is the upper horizontal group a plan view, a separate member, or a "
            "repeated representation of the 006X member?",
            "Do the identical span and 0.375 depth ratio establish one component, "
            "or merely two members of the same section and length?",
            "What are the member ends, connections and plate/cleat attachments?",
            "Is the schedule-derived section type structurally correct?",
        ],
        "reviewer_decision": {"status": "PENDING", "reviewer": None,
                              "note": None, "decided_at": None},
        "provenance": provenance,
    }

    # ---- Components 2/3: separate column candidates. ----
    def column_component(component_id: str, object_record: Mapping[str, Any],
                         rep_id: str, view: str, mark: str,
                         dim_object_ids: Sequence[str]) -> dict[str, Any]:
        schedule = schedule_by_mark.get(mark)
        return {
            "component_id": component_id,
            "candidate_type": "PFC_MEMBER_COMPONENT_CANDIDATE",
            "status": "CANDIDATE",
            "confidence": "MODERATE",
            "confidence_basis": (
                "long-line pair and a nearby mark text; no other-view "
                "representation is established"),
            "representations": [representation(
                rep_id, object_record, view,
                f"M1.20 long-line pair for the {mark} column candidate")],
            "schedule_mark_associations": [{
                "mark": mark,
                "schedule_text_run_id": (schedule["row"]["text_run_id"]
                                         if schedule else None),
                "printed_schedule_values": (schedule["printed_values"]
                                            if schedule else None),
                "text_segment_ids": (schedule["text_segment_ids"]
                                     if schedule else []),
                "confidence": "MODERATE",
                "type_confidence": "LOW",
                "basis": ("drawing mark and material-schedule row; the schedule is "
                          "not independently derived"),
            }] if schedule else [],
            "dimension_associations": [],
            "annotation_associations": [],
            "connection_interface_ids": (
                ["INT-0001"] if mark == "032X" else ["INT-0002"]),
            "evidence_for": [
                {"evidence_class": "DIRECT_SOURCE_GEOMETRY",
                 "basis": (f"paired vertical edge-line group "
                            f"{_span(object_record)[0]:.3f} x "
                            f"{_span(object_record)[1]:.3f} pt"),
                 "source_ids": _path_ids(object_record)},
                {"evidence_class": "DIRECT_SOURCE_TEXT",
                 "basis": f"mark text {mark!r} near the group",
                 "source_ids": _text_ids(object_record)},
                {"evidence_class": "SCHEDULE_TEXT_ASSOCIATION",
                 "basis": "schedule row text association only",
                 "source_ids": (schedule["text_segment_ids"]
                                if schedule else [])},
            ],
            "evidence_against": [
                {"evidence_class": "UNRESOLVED_EVIDENCE",
                 "basis": ("no matching representation in Section A-A, Section "
                           "B-B or the enlarged detail is established"),
                 "source_ids": ["A007-P7-OBJ-0068", "A007-P7-OBJ-0069",
                                "A007-P7-OBJ-0070"]},
                {"evidence_class": "UNRESOLVED_EVIDENCE",
                 "basis": ("the schedule section type is a text association, not "
                           "an independently derived structural property"),
                 "source_ids": (schedule["text_segment_ids"]
                                if schedule else [])},
            ],
            "alternative_hypotheses": [
                "vertical member or column candidate",
                "unresolved relationship to the beam/frame",
            ],
            "unresolved_questions": [
                "Does any section or detail view represent this column?",
                "What are the member ends, connections and base details?",
                "Is the schedule-derived section type correct?",
            ],
            "reviewer_decision": {"status": "PENDING", "reviewer": None,
                                  "note": None, "decided_at": None},
            "provenance": provenance,
        }

    component_2 = column_component(
        "CMP-0002", left_column, "REP-0003", "MAIN_ELEVATION", "032X",
        ["A007-P7-OBJ-0034"])
    component_3 = column_component(
        "CMP-0003", right_column, "REP-0004", "MAIN_ELEVATION", "035X",
        ["A007-P7-OBJ-0037"])

    # ---- Component 4: left-joint plate candidate across main and B-B. ----
    rep_plate_main = representation(
        "REP-0005", plate, "MAIN_ELEVATION",
        "M1.20 plate candidate at the left joint; prior reviewed plate region")
    rep_plate_bb = representation(
        "REP-0006", section_bb, "SECTION_B_B",
        "Section B-B sub-region matching the prior reviewed B-B plate operator "
        "ranges",
        path_ids=bb_subset,
        text_ids=_text_ids(section_bb),
        subset_basis=("paths whose source operator ranges overlap "
                      "a007_plate_interpretation BB_PLATE_OPERATOR_RANGES"))
    rep_plate_aa = representation(
        "REP-0007", section_aa, "SECTION_A_A",
        "Section A-A has no path overlapping the B-B plate operator ranges; prior "
        "review records no such plate",
        path_ids=aa_matching,
        text_ids=_text_ids(section_aa),
        subset_basis=("zero paths overlap the B-B plate operator ranges; this is "
                      "absence evidence, not a plate representation"))
    component_4: dict[str, Any] = {
        "component_id": "CMP-0004",
        "candidate_type": "PLATE_COMPONENT_CANDIDATE",
        "status": "CANDIDATE",
        "confidence": "MODERATE",
        "confidence_basis": (
            "prior reviewed plate evidence and a 13-path Section B-B sub-region; "
            "exact outline, mark and thickness are unresolved"),
        "representations": [rep_plate_main, rep_plate_bb, rep_plate_aa],
        "schedule_mark_associations": [],
        "dimension_associations": [],
        "annotation_associations": [],
        "connection_interface_ids": ["INT-0001"],
        "evidence_for": [
            {"evidence_class": "PRIOR_REVIEW_EVIDENCE",
             "basis": ("a007_plate_interpretation records a main-elevation plate "
                       "and states Section B-B shows the same plate in section "
                       "(corroborating view)"),
             "source_ids": ["A007-P7-PLATE-EVIDENCE-0001"]},
            {"evidence_class": "DIRECT_SOURCE_GEOMETRY",
             "basis": (f"{len(bb_subset)} Section B-B paths overlap the prior "
                       "plate operator ranges; the main-elevation plate candidate "
                       f"has {len(_path_ids(plate))} source paths"),
             "source_ids": _path_ids(plate) + bb_subset},
            {"evidence_class": "INFERRED_COMPONENT_IDENTITY",
             "basis": ("candidate: the main-elevation and Section B-B "
                       "representations may be the same physical plate"),
             "source_ids": ["CMP-0004"]},
        ],
        "evidence_against": [
            {"evidence_class": "UNRESOLVED_EVIDENCE",
             "basis": ("no plate mark, thickness or dimension attaches to either "
                       "representation; the B-B double-line is illustrative"),
             "source_ids": _text_ids(section_bb) + _text_ids(plate)},
            {"evidence_class": "UNRESOLVED_EVIDENCE",
             "basis": ("the exact plate outline is not re-derived and the two "
                       "representations are not geometrically matched point-for-"
                       "point"),
             "source_ids": _path_ids(plate) + bb_subset},
            {"evidence_class": "UNRESOLVED_EVIDENCE",
             "basis": ("Section A-A has no matching plate representation; the "
                       "plate may be one-sided or the A-A view may not depict the "
                       "same joint"),
             "source_ids": _text_ids(section_aa)},
        ],
        "alternative_hypotheses": [
            "one physical plate represented in the main elevation and Section B-B",
            "two separate plates or a one-sided plate; Section B-B is corroborating "
            "but not a point-for-point match",
            "unresolved plate identity",
        ],
        "unresolved_questions": [
            "Is the Section B-B sub-region the same physical plate as the "
            "main-elevation plate candidate?",
            "What are the plate mark, thickness, profile completeness and "
            "dimensions?",
            "Is the plate one-sided or paired?",
            "What weld/fastener details attach the plate?",
        ],
        "reviewer_decision": {"status": "PENDING", "reviewer": None,
                              "note": None, "decided_at": None},
        "provenance": provenance,
    }

    # ---- Dimension associations. ----
    dimension_objects = {obj_id: _object(m1_20, obj_id)
                         for obj_id in DIMENSION_OBJECT_COMPONENT}
    for component in (component_1, component_2, component_3, component_4):
        for object_id, component_ids in DIMENSION_OBJECT_COMPONENT.items():
            if component["component_id"] not in component_ids:
                continue
            dimension = dimension_objects[object_id]
            component["dimension_associations"].append({
                "m1_20_object_id": object_id,
                "printed_values": dimension.get("printed_dimension_texts"),
                "text_segment_ids": _text_ids(dimension),
                "confidence": "MODERATE",
                "unit_status": "not independently established",
                "basis": ("dimension text is near the component geometry; printed "
                          "text only, no engineering measurement"),
            })
    # MK leader annotation near the main beam: association only, meaning unresolved.
    for leader_id in ("A007-P7-OBJ-0038", "A007-P7-OBJ-0039"):
        leader = _object(m1_20, leader_id)
        component_1["annotation_associations"].append({
            "m1_20_object_id": leader_id,
            "printed_text": [association.get("printed_text")
                             for association in leader.get("text_associations", ())],
            "text_segment_ids": _text_ids(leader),
            "confidence": "LOW",
            "basis": ("leader geometry is near the main beam; the annotation "
                      "meaning is unresolved"),
        })

    dimension_text_ids = sorted({
        segment_id for association in component_1["dimension_associations"]
        for segment_id in association["text_segment_ids"]})
    dimension_object_ids = sorted({
        association["m1_20_object_id"]
        for association in component_1["dimension_associations"]})
    for evidence in component_1["evidence_for"]:
        if (evidence["evidence_class"] == "TEXT_ASSOCIATION"
                and "dimension texts" in evidence["basis"]):
            evidence["source_ids"] = dimension_text_ids
            evidence["source_object_ids"] = dimension_object_ids

    components = [component_1, component_2, component_3, component_4]

    # ---- Relationships. ----
    relationships: list[dict[str, Any]] = []

    def add(record: dict[str, Any]) -> None:
        relationships.append(record)

    add(_relationship(
        "REL-0001", "MULTI_VIEW_SAME_COMPONENT_CANDIDATE",
        ["CMP-0001"], [rep_upper, rep_main],
        ["MAIN_ELEVATION_UPPER_GROUP", "MAIN_ELEVATION"],
        component_1["evidence_for"], component_1["evidence_against"],
        "MODERATE",
        "same mark, identical span and a depth ratio matching the schedule; no "
        "explicit plan/elevation label",
        component_1["alternative_hypotheses"],
        component_1["unresolved_questions"], provenance,
        extra={"candidate_identity": "CMP-0001",
               "inferred_component_identity": True}))

    add(_relationship(
        "REL-0002", "SINGLE_VIEW_ONLY",
        ["CMP-0002"], component_2["representations"],
        ["MAIN_ELEVATION", "SECTION_A_A", "SECTION_B_B", "ENLARGED_DETAIL"],
        component_2["evidence_for"], component_2["evidence_against"],
        "UNRESOLVED",
        "no matching mark/geometry in the section or detail views is established",
        component_2["alternative_hypotheses"],
        component_2["unresolved_questions"], provenance))

    add(_relationship(
        "REL-0003", "SINGLE_VIEW_ONLY",
        ["CMP-0003"], component_3["representations"],
        ["MAIN_ELEVATION", "SECTION_A_A", "SECTION_B_B", "ENLARGED_DETAIL"],
        component_3["evidence_for"], component_3["evidence_against"],
        "UNRESOLVED",
        "no matching mark/geometry in the section or detail views is established",
        component_3["alternative_hypotheses"],
        component_3["unresolved_questions"], provenance))

    add(_relationship(
        "REL-0004", "SECTION_CORROBORATION_CANDIDATE",
        ["CMP-0004"], [rep_plate_main, rep_plate_bb],
        ["MAIN_ELEVATION", "SECTION_B_B"],
        component_4["evidence_for"], component_4["evidence_against"],
        "MODERATE",
        "prior reviewed plate evidence plus a 13-path B-B sub-region; no point-for-"
        "point match",
        component_4["alternative_hypotheses"],
        component_4["unresolved_questions"], provenance))

    add(_relationship(
        "REL-0005", "VIEW_ABSENCE_EVIDENCE",
        ["CMP-0004"], [rep_plate_main, rep_plate_aa],
        ["MAIN_ELEVATION", "SECTION_A_A"],
        [{"evidence_class": "PRIOR_REVIEW_EVIDENCE",
          "basis": "a007_plate_interpretation records no such plate in Section A-A",
          "source_ids": ["A007-P7-PLATE-EVIDENCE-0001"]},
         {"evidence_class": "DIRECT_SOURCE_GEOMETRY",
          "basis": "0 Section A-A paths overlap the B-B plate operator ranges",
          "source_ids": aa_matching}],
        [{"evidence_class": "UNRESOLVED_EVIDENCE",
          "basis": ("the absence may reflect a one-sided plate or a different "
                    "section view; it does not establish a negative engineering "
                    "fact"),
          "source_ids": _text_ids(section_aa)}],
        "MODERATE",
        "prior review plus zero overlapping paths; absence is evidence, not proof",
        ["the plate is one-sided", "Section A-A depicts a different joint",
         "unresolved absence relationship"],
        ["Does Section A-A depict the same joint?",
         "Is the plate one-sided or paired?"], provenance))

    add(_relationship(
        "REL-0006", "DISTINCT_COMPONENT_EVIDENCE",
        ["CMP-0002", "CMP-0003"], component_2["representations"]
        + component_3["representations"],
        ["MAIN_ELEVATION"],
        [{"evidence_class": "DIRECT_SOURCE_TEXT",
          "basis": "different marks 032X and 035X",
          "source_ids": _text_ids(left_column) + _text_ids(right_column)},
         {"evidence_class": "DIRECT_SOURCE_GEOMETRY",
          "basis": ("different vertical positions and dimensions: "
                    "2772 vs 2777 printed values"),
          "source_ids": _path_ids(left_column) + _path_ids(right_column)}],
        [{"evidence_class": "UNRESOLVED_EVIDENCE",
          "basis": ("the drawing does not establish whether the two columns are "
                    "symmetric counterparts or unrelated members"),
          "source_ids": _text_ids(left_column) + _text_ids(right_column)}],
        "HIGH",
        "different marks and different printed lengths; keep separate candidate "
        "identities",
        ["two separate column candidates", "symmetric counterpart candidates",
         "unresolved relationship"],
        ["Are the two columns related beyond their positions?",
         "Do the section views depict either column?"], provenance,
        extra={"inferred_component_identity": False}))

    add(_relationship(
        "REL-0007", "NO_SHARED_REPRESENTATION_ESTABLISHED",
        ["CMP-0001"], [rep_upper, rep_main],
        ["MAIN_ELEVATION", "ENLARGED_DETAIL"],
        [{"evidence_class": "POSITIONAL_ASSOCIATION",
          "basis": "the enlarged detail is a magnified connection view near the "
                   "main elevation; no 006X mark or matching group is established",
          "source_ids": ["A007-P7-OBJ-0070"]}],
        [{"evidence_class": "UNRESOLVED_EVIDENCE",
          "basis": "the detail may depict connection geometry without a 006X label",
          "source_ids": ["A007-P7-OBJ-0070"]}],
        "UNRESOLVED",
        "no shared representation is established",
        ["the detail shows a connection of the 006X member",
         "the detail is a separate/unresolved view"],
        ["Does the enlarged detail depict any part of CMP-0001?"], provenance))

    add(_relationship(
        "REL-0008", "SCHEDULE_TEXT_ASSOCIATION",
        ["CMP-0001", "CMP-0002", "CMP-0003"],
        [rep_upper, rep_main, component_2["representations"][0],
         component_3["representations"][0]],
        ["MATERIAL_SCHEDULE"],
        [{"evidence_class": "SCHEDULE_TEXT_ASSOCIATION",
          "basis": ("marks 006X/032X/035X occur in the drawing and in material-"
                    "schedule rows; text association only"),
          "source_ids": [segment_id for component in
                         (component_1, component_2, component_3)
                         for association in component["schedule_mark_associations"]
                         for segment_id in association["text_segment_ids"]]}],
        [{"evidence_class": "UNRESOLVED_EVIDENCE",
          "basis": ("the schedule is not independently derived from structural "
                    "design drawings; section types remain text associations"),
          "source_ids": []}],
        "MODERATE", "text association; type confidence LOW",
        ["schedule-derived section type is correct",
         "schedule text does not describe the drawn member"],
        ["Is the schedule section description structurally correct?"], provenance))

    add(_relationship(
        "REL-0009", "DIMENSION_TEXT_ASSOCIATION",
        ["CMP-0001", "CMP-0002", "CMP-0003"],
        [rep_upper, rep_main, component_2["representations"][0],
         component_3["representations"][0]],
        ["MAIN_ELEVATION"],
        [{"evidence_class": "TEXT_ASSOCIATION",
          "basis": ("printed dimension texts 7821/7645/88/105/2772/100/2777 are "
                    "near the component geometry"),
          "source_ids": [segment_id for component in
                         (component_1, component_2, component_3)
                         for association in component["dimension_associations"]
                         for segment_id in association["text_segment_ids"]]}],
        [{"evidence_class": "UNRESOLVED_EVIDENCE",
          "basis": "unit basis and engineering meaning are not established",
          "source_ids": []}],
        "MODERATE", "positional/text association; printed text only",
        ["the dimensions describe the candidate members",
         "the dimensions are illustrative or belong to other content"],
        ["What is the unit basis and exact measured extent?"], provenance))

    add(_relationship(
        "REL-0010", "ANNOTATION_ASSOCIATION",
        ["CMP-0001"], [rep_main],
        ["MAIN_ELEVATION"],
        [{"evidence_class": "TEXT_ASSOCIATION",
          "basis": "MK leader text is near the main beam",
          "source_ids": [segment_id for association in
                         component_1["annotation_associations"]
                         for segment_id in association["text_segment_ids"]]}],
        [{"evidence_class": "UNRESOLVED_EVIDENCE",
          "basis": "the MK annotation meaning is unresolved",
          "source_ids": []}],
        "LOW", "leader proximity only; meaning unresolved",
        ["MK is a member mark", "MK is an unrelated annotation"],
        ["What does MK mean?"], provenance))

    # Connection interfaces.
    interfaces = [
        {
            "interface_id": "INT-0001",
            "candidate_type": "CONNECTION_INTERFACE_CANDIDATE",
            "status": "CANDIDATE",
            "confidence": "LOW",
            "confidence_basis": ("component proximity at the left joint and prior "
                                 "reviewed plate evidence; no connection geometry"),
            "component_ids": ["CMP-0001", "CMP-0002", "CMP-0004"],
            "views": ["MAIN_ELEVATION", "SECTION_B_B"],
            "supporting_object_ids": ["A007-P7-OBJ-0009", "A007-P7-OBJ-0069"],
            "source_path_ids": sorted(set(_path_ids(plate) + bb_subset)),
            "source_text_segment_ids": sorted(set(_text_ids(section_bb))),
            "evidence_for": [
                {"evidence_class": "POSITIONAL_ASSOCIATION",
                 "basis": "the plate candidate lies at the beam/column joint",
                 "source_ids": _path_ids(plate)},
                {"evidence_class": "PRIOR_REVIEW_EVIDENCE",
                 "basis": "prior reviewed plate evidence at the left joint",
                 "source_ids": ["A007-P7-PLATE-EVIDENCE-0001"]},
            ],
            "evidence_against": [
                {"evidence_class": "UNRESOLVED_EVIDENCE",
                 "basis": "no bolt, weld, plate thickness or connection geometry "
                          "is established",
                 "source_ids": []},
            ],
            "unresolved_questions": [
                "What connects to what, and with what fasteners or welds?",
                "What is the plate mark, thickness and profile?",
            ],
            "reviewer_decision": {"status": "PENDING", "reviewer": None,
                                  "note": None, "decided_at": None},
            "provenance": provenance,
        },
        {
            "interface_id": "INT-0002",
            "candidate_type": "CONNECTION_INTERFACE_CANDIDATE",
            "status": "UNRESOLVED",
            "confidence": "UNRESOLVED",
            "confidence_basis": ("component proximity at the right joint plus an "
                                 "unresolved connection/plate object; no plate "
                                 "evidence in Section A-A"),
            "component_ids": ["CMP-0001", "CMP-0003"],
            "views": ["MAIN_ELEVATION", "SECTION_A_A"],
            "supporting_object_ids": ["A007-P7-OBJ-0010",
                                      "A007-P7-OBJ-0068"],
            "source_path_ids": sorted(set(_path_ids(right_connection))),
            "source_text_segment_ids": sorted(set(_text_ids(section_aa))),
            "evidence_for": [
                {"evidence_class": "POSITIONAL_ASSOCIATION",
                 "basis": "the unresolved right-joint object lies at the beam/"
                          "column joint",
                 "source_ids": _path_ids(right_connection)},
            ],
            "evidence_against": [
                {"evidence_class": "UNRESOLVED_EVIDENCE",
                 "basis": "Section A-A has no matching plate; the right-joint "
                          "object role is unresolved",
                 "source_ids": _text_ids(section_aa)},
            ],
            "unresolved_questions": [
                "Is the right-joint object a plate, cleat, section geometry or "
                "symbol?",
                "What connects to what, and with what fasteners or welds?",
            ],
            "reviewer_decision": {"status": "PENDING", "reviewer": None,
                                  "note": None, "decided_at": None},
            "provenance": provenance,
        },
    ]

    for interface in interfaces:
        interface_reps = [
            rep for component in components
            for rep in component["representations"]
            if component["component_id"] in interface["component_ids"]
            and rep["view"] in interface["views"]]
        record = _relationship(
            f"REL-{len(relationships) + 1:04d}",
            "CONNECTION_INTERFACE_CANDIDATE",
            interface["component_ids"],
            interface_reps,
            interface["views"],
            interface["evidence_for"], interface["evidence_against"],
            interface["confidence"], interface["confidence_basis"],
            ["physical connection interface", "unresolved connection/annotation"],
            interface["unresolved_questions"], provenance,
            extra={"interface_id": interface["interface_id"]})
        record["source_object_ids"] = sorted(
            set(record["source_object_ids"])
            | set(interface["supporting_object_ids"]))
        record["source_path_ids"] = sorted(
            set(record["source_path_ids"])
            | set(interface["source_path_ids"]))
        record["source_text_segment_ids"] = sorted(
            set(record["source_text_segment_ids"])
            | set(interface["source_text_segment_ids"]))
        add(record)

    # Attach the non-geometric association references to the relevant
    # relationships so every relationship carries object/text references.
    for relationship in relationships:
        if relationship["relationship_id"] == "REL-0008":
            schedule_ids = sorted({
                segment_id for component in (component_1, component_2, component_3)
                for association in component["schedule_mark_associations"]
                for segment_id in association["text_segment_ids"]})
            relationship["source_text_segment_ids"] = sorted(
                set(relationship["source_text_segment_ids"]) | set(schedule_ids))
            relationship["source_object_ids"] = sorted(
                set(relationship["source_object_ids"]) | {"A007-P7-OBJ-0065"})
            relationship["source_path_ids"] = sorted(
                set(relationship["source_path_ids"])
                | set(_path_ids(_object(m1_20, "A007-P7-OBJ-0065"))))
        elif relationship["relationship_id"] == "REL-0009":
            dimension_ids = sorted({
                association["m1_20_object_id"]
                for component in (component_1, component_2, component_3)
                for association in component["dimension_associations"]})
            dimension_texts = sorted({
                segment_id for component in (component_1, component_2, component_3)
                for association in component["dimension_associations"]
                for segment_id in association["text_segment_ids"]})
            relationship["source_object_ids"] = sorted(
                set(relationship["source_object_ids"]) | set(dimension_ids))
            relationship["source_text_segment_ids"] = sorted(
                set(relationship["source_text_segment_ids"]) | set(dimension_texts))
            relationship["source_path_ids"] = sorted(
                set(relationship["source_path_ids"])
                | {path_id for object_id in dimension_ids
                   for path_id in _path_ids(_object(m1_20, object_id))})
        elif relationship["relationship_id"] == "REL-0010":
            annotation_ids = sorted({
                association["m1_20_object_id"]
                for association in component_1["annotation_associations"]})
            annotation_texts = sorted({
                segment_id for association in
                component_1["annotation_associations"]
                for segment_id in association["text_segment_ids"]})
            relationship["source_object_ids"] = sorted(
                set(relationship["source_object_ids"]) | set(annotation_ids))
            relationship["source_text_segment_ids"] = sorted(
                set(relationship["source_text_segment_ids"]) | set(annotation_texts))
            relationship["source_path_ids"] = sorted(
                set(relationship["source_path_ids"])
                | {path_id for object_id in annotation_ids
                   for path_id in _path_ids(_object(m1_20, object_id))})

    # ---- Drawing-object dispositions. ----
    component_by_object = {}
    for component in components:
        for rep in component["representations"]:
            component_by_object.setdefault(rep["m1_20_object_id"],
                                           component["component_id"])
    component_by_object["A007-P7-OBJ-0068"] = "CMP-0004"
    component_by_object["A007-P7-OBJ-0069"] = "CMP-0004"

    dimension_by_object = dict(DIMENSION_OBJECT_COMPONENT)
    annotation_by_object = {
        "A007-P7-OBJ-0038": ["CMP-0001"], "A007-P7-OBJ-0039": ["CMP-0001"],
    }
    connection_by_object = {"A007-P7-OBJ-0010": ["INT-0002"]}
    drawing_objects = []
    for object_record in m1_20["objects"]:
        object_id = object_record["object_id"]
        candidate_type = object_record["candidate_type"]
        if object_id in ("A007-P7-OBJ-0068", "A007-P7-OBJ-0069"):
            disposition = "COMPONENT_VIEW_EVIDENCE"
            component_ids = [component_by_object[object_id]]
            reason = ("view context referenced as component view evidence; a path "
                      "subset is the representation where applicable")
        elif object_id in component_by_object:
            disposition = "COMPONENT_REPRESENTATION"
            component_ids = [component_by_object[object_id]]
            reason = "referenced as a view representation"
        elif object_id in dimension_by_object:
            disposition = "DIMENSION_CONTENT"
            component_ids = list(dimension_by_object[object_id])
            reason = "dimension/extension geometry; not a physical component"
        elif object_id in annotation_by_object:
            disposition = "ANNOTATION_CONTENT"
            component_ids = list(annotation_by_object[object_id])
            reason = "leader/annotation geometry; meaning unresolved"
        elif object_id in connection_by_object:
            disposition = "CONNECTION_INTERFACE_OBJECT"
            component_ids = list(connection_by_object[object_id])
            reason = "unresolved connection/plate object; not a component"
        elif candidate_type == "LEADER_ANNOTATION_CANDIDATE":
            disposition = "ANNOTATION_CONTENT"
            component_ids = []
            reason = ("leader/annotation geometry not tied to a component; meaning "
                      "unresolved")
        elif candidate_type == "LABEL_BOX_CANDIDATE":
            disposition = "MARK_LABEL_CONTENT"
            component_ids = []
            reason = "graphic label box; not a physical component"
        elif candidate_type in ("DENSE_MARK_CLUSTER_CANDIDATE",
                                "FILLED_MARK_CLUSTER_CANDIDATE"):
            disposition = "SYMBOL_CONTENT"
            component_ids = []
            reason = "unresolved symbol cluster; not a bolt, hole or weld"
        elif candidate_type == "SECTION_INDICATOR_CANDIDATE":
            disposition = "SECTION_INDICATOR_CONTENT"
            component_ids = []
            reason = "section indicator geometry; not a physical component"
        elif candidate_type == "WELD_ANNOTATION_CANDIDATE":
            disposition = "WELD_ANNOTATION_CONTENT"
            component_ids = []
            reason = "weld annotation text; no weld size or type inferred"
        elif candidate_type == "UNRESOLVED_GEOMETRY_AGGREGATE":
            disposition = "UNRESOLVED_GEOMETRY_CONTENT"
            component_ids = []
            reason = "unresolved drawing geometry; not assigned to a component"
        elif candidate_type == "DRAWING_CONTEXT":
            disposition = "DRAWING_CONTEXT"
            component_ids = (["CMP-0004"] if object_id in (
                "A007-P7-OBJ-0068", "A007-P7-OBJ-0069") else [])
            reason = "view/title/schedule context; not a physical component"
        else:
            disposition = "DRAWING_CONTENT"
            component_ids = []
            reason = "not assigned to a candidate component"
        drawing_objects.append({
            "m1_20_object_id": object_id,
            "m1_20_candidate_type": candidate_type,
            "disposition": disposition,
            "component_ids": component_ids,
            "reason": reason,
            "source_path_count": object_record["source_path_count"],
            "source_path_ids": _path_ids(object_record),
        })

    # ---- Unassigned schedule rows. ----
    associated_marks = {"006X", "032X", "035X"}
    unassigned_schedule = []
    for mark, row in sorted(schedule_by_mark.items()):
        if mark in associated_marks:
            continue
        unassigned_schedule.append({
            "mark": mark,
            "schedule_text_run_id": row["row"]["text_run_id"],
            "printed_values": row["printed_values"],
            "text_segment_ids": row["text_segment_ids"],
            "reason": ("no drawing mark or leader ties this schedule row to a "
                       "candidate plate; PL027 was only a low-confidence "
                       "conditional candidate in prior review"),
        })

    # ---- Unresolved register and accounting. ----
    unresolved_register = []
    for component in components:
        if component["unresolved_questions"]:
            unresolved_register.append({
                "subject_type": "COMPONENT",
                "subject_id": component["component_id"],
                "confidence": component["confidence"],
                "questions": list(component["unresolved_questions"]),
            })
    for relationship in relationships:
        if relationship["unresolved_questions"]:
            unresolved_register.append({
                "subject_type": "RELATIONSHIP",
                "subject_id": relationship["relationship_id"],
                "confidence": relationship["confidence"],
                "questions": list(relationship["unresolved_questions"]),
            })

    object_ids = {object_record["object_id"]
                  for object_record in m1_20["objects"]}
    accounted = [item["m1_20_object_id"] for item in drawing_objects]
    missing_objects = sorted(object_ids - set(accounted))
    duplicated_objects = sorted(
        object_id for object_id, count in Counter(accounted).items()
        if count > 1)
    component_paths = [path_id for component in components
                       for rep in component["representations"]
                       for path_id in rep["source_path_ids"]]
    duplicate_component_paths = sorted(
        path_id for path_id, count in Counter(component_paths).items()
        if count > 1)
    missing_path_refs = sorted({path_id for path_id in component_paths
                                if path_id not in path_by_id})
    component_text = [segment_id for component in components
                      for rep in component["representations"]
                      for segment_id in rep["source_text_segment_ids"]]
    missing_text_refs = sorted({segment_id for segment_id in component_text
                                if segment_id not in segment_by_id})

    model = {
        "schema": SCHEMA,
        "version": VERSION,
        "source": {
            "file": "ASSY.pdf",
            "sha256": SOURCE_SHA256,
            "page_number": 7,
            "rotation_deg": 90,
        },
        "inputs": {
            "m1_14": {"fingerprint": M1_14_FINGERPRINT,
                      "file_sha256": m1_14_file_sha},
            "m1_18": {"fingerprint": M1_18_FINGERPRINT,
                      "file_sha256": m1_18_file_sha},
            "m1_19": {"pdf_sha256": m1_19_sha},
            "m1_20": {"fingerprint": M1_20_FINGERPRINT,
                      "file_sha256": m1_20_file_sha},
        },
        "scope": {
            "priority_components": ["CMP-0001", "CMP-0002", "CMP-0003",
                                    "CMP-0004"],
            "note": ("candidate component model; not an engineering-approved "
                     "fabrication model"),
        },
        "components": components,
        "relationships": relationships,
        "connection_interfaces": interfaces,
        "drawing_objects": drawing_objects,
        "unassigned_schedule_rows": unassigned_schedule,
        "unresolved_register": unresolved_register,
        "reviewer_decisions": {
            "default_status": "PENDING",
            "decisions": [],
            "written_to_database": False,
        },
        "accounting": {
            "m1_20_object_count": len(m1_20["objects"]),
            "drawing_objects": len(drawing_objects),
            "missing_m1_20_object_ids": missing_objects,
            "duplicated_m1_20_object_ids": duplicated_objects,
            "component_count": len(components),
            "relationship_count": len(relationships),
            "interface_count": len(interfaces),
            "component_path_reference_count": len(component_paths),
            "duplicate_component_path_ids": duplicate_component_paths,
            "missing_path_ids": missing_path_refs,
            "missing_text_segment_ids": missing_text_refs,
            "components_by_type": dict(sorted(Counter(
                component["candidate_type"] for component in components).items())),
            "relationships_by_type": dict(sorted(Counter(
                relationship["relationship_type"]
                for relationship in relationships).items())),
        },
        "limitations": [
            "Candidate component identities are not engineering facts; no "
            "structural design drawings were used.",
            "No hole diameter, bolt size, weld size, plate thickness, connection "
            "geometry or engineering relationship is inferred.",
            "The 006X shared identity is a candidate supported by mark/span/ratio "
            "evidence; separate members sharing a mark remain possible.",
            "The plate cross-view relationship is corroborating prior evidence, "
            "not a point-for-point geometric match.",
            "Dimensions keep printed text; unit basis and engineering meaning are "
            "not independently established.",
            "Symbols, leaders, dimensions and annotations remain drawing content, "
            "not physical components.",
            "The M1.14, M1.18, M1.19 and M1.20 artifacts, the geometry register, "
            "the plate interpretation and the frozen A007 specification are "
            "read-only.",
        ],
        "read_only": True,
        "engineering_approval": False,
        "fabrication_ready": False,
    }
    model["fingerprint"] = component_model_fingerprint(model)
    return model


def component_model_fingerprint(mapping: Mapping[str, Any]) -> str:
    payload = {key: value for key, value in mapping.items()
               if key != "fingerprint"}
    return hashlib.sha256(json.dumps(
        payload, sort_keys=True, separators=(",", ":"),
        ensure_ascii=False).encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------------------
# Writers.
# --------------------------------------------------------------------------------------
def write_component_model(model: Mapping[str, Any], path: str | Path) -> Path:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(model, indent=2, ensure_ascii=False) + "\n",
                      encoding="utf-8")
    return output


def schema_document() -> dict[str, Any]:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": f"steelspec:{SCHEMA}",
        "title": "A007 candidate component model",
        "type": "object",
        "required": ["schema", "version", "source", "inputs", "components",
                     "relationships", "connection_interfaces", "drawing_objects",
                     "unassigned_schedule_rows", "unresolved_register",
                     "reviewer_decisions", "fingerprint"],
        "properties": {
            "schema": {"const": SCHEMA},
            "version": {"const": VERSION},
            "components": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["component_id", "candidate_type", "status",
                                 "confidence", "representations",
                                 "evidence_for", "evidence_against",
                                 "unresolved_questions", "reviewer_decision",
                                 "provenance"],
                    "properties": {
                        "component_id": {"type": "string"},
                        "candidate_type": {"enum": list(COMPONENT_TYPES)},
                        "status": {"enum": list(STATUSES)},
                        "confidence": {"enum": list(CONFIDENCE_LEVELS)},
                        "representations": {"type": "array"},
                        "evidence_for": {"type": "array"},
                        "evidence_against": {"type": "array"},
                        "unresolved_questions": {"type": "array"},
                        "reviewer_decision": {"type": "object"},
                    },
                },
            },
            "relationships": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["relationship_id", "relationship_type",
                                 "component_ids", "source_object_ids",
                                 "views", "evidence_for", "evidence_against",
                                 "confidence", "unresolved_questions",
                                 "reviewer_decision", "provenance"],
                    "properties": {
                        "relationship_id": {"type": "string"},
                        "relationship_type": {"enum": list(RELATIONSHIP_TYPES)},
                        "confidence": {"enum": list(CONFIDENCE_LEVELS)},
                        "reviewer_decision": {"type": "object"},
                    },
                },
            },
            "drawing_objects": {"type": "array"},
            "connection_interfaces": {"type": "array"},
            "unassigned_schedule_rows": {"type": "array"},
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


# --------------------------------------------------------------------------------------
# Review interface.
# --------------------------------------------------------------------------------------
def write_review_html(model: Mapping[str, Any], image_path: str | Path,
                      view_images: Mapping[str, str],
                      output_path: str | Path) -> Path:
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(model, ensure_ascii=False, separators=(",", ":"))
    image_name = Path(image_path).name
    view_images_json = json.dumps(view_images)
    html_text = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>A007 M1.21 component reconciliation</title>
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
 .layout {{ display:grid; grid-template-columns: minmax(0,1.3fr) minmax(390px,1fr);
   gap:16px; padding:0 22px 40px; align-items:start; }}
 .viewer {{ background:var(--card); border:1px solid var(--line); border-radius:10px;
   padding:10px; position:sticky; top:10px; }}
 .tabs {{ display:flex; gap:6px; flex-wrap:wrap; margin-bottom:8px; }}
 .btn {{ border:1px solid var(--line); background:#fff; border-radius:7px;
   padding:5px 9px; cursor:pointer; font-size:12.5px; margin:3px 4px 3px 0; }}
 .btn:hover {{ background:#eef4ff; }}
 .btn.sel {{ background:#1d6b3a; color:#fff; border-color:#1d6b3a; }}
 .canvas {{ max-height:78vh; overflow:auto; border:1px solid var(--line);
   border-radius:8px; background:#fff; }}
 .canvas img {{ display:block; width:100%; height:auto; }}
 .side {{ display:flex; flex-direction:column; gap:12px; }}
 .card {{ background:var(--card); border:1px solid var(--line); border-radius:10px;
   padding:14px 16px; }}
 h2 {{ font-size:16px; margin:0 0 8px; }}
 h3 {{ font-size:13px; margin:14px 0 6px; color:#3a4250; }}
 .list {{ max-height:230px; overflow:auto; border:1px solid var(--line);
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
 .evidence {{ border-left:3px solid #d9dee5; padding-left:10px; margin:8px 0; }}
 .evidence b {{ font-size:12px; color:#3a4250; }}
 code, .mono {{ font-family:ui-monospace, Menlo, monospace; font-size:12px; }}
 ul {{ margin:6px 0 6px 18px; padding:0; }} li {{ margin:3px 0; }}
 .small {{ font-size:12px; color:var(--muted); }}
 .kv {{ display:grid; grid-template-columns:160px 1fr; gap:4px 12px; font-size:13px; }}
 .kv div:nth-child(odd) {{ color:var(--muted); }}
 @media (max-width:900px) {{ .layout {{ grid-template-columns:1fr; }} .viewer {{ position:static; }} }}
</style></head><body>
<header>
<h1>A007 M1.21 — multi-view candidate component model</h1>
<div class="sub">Source ASSY.pdf page 7 (A007 rev 2) · {len(model['components'])} candidate components · {len(model['relationships'])} relationships · {len(model['drawing_objects'])} drawing-object dispositions · everything starts PENDING</div>
<div class="warn"><b>Candidate model, not an approved fabrication model.</b> Shared identities are evidence-based candidates. The 006X two-view relationship is not a fact; separate members sharing a mark remain possible. No hole, bolt, weld size, plate thickness or connection geometry is inferred. Decisions are local and export as JSON; no database is written.</div>
</header>
<div class="layout">
  <div class="viewer">
    <div class="tabs" id="tabs"></div>
    <div class="canvas"><img id="viewImage" src="{html.escape(image_name)}" alt="A007 view"></div>
    <div class="small">View images are pre-rendered crops/overlays. Component boxes are shown on the full-page image.</div>
  </div>
  <div class="side">
    <div class="card"><h2>Candidate components</h2><div class="list" id="list"></div></div>
    <div class="card" id="details"><h2>Select a component</h2><p class="small">The detail panel shows all representations, evidence for and against, unresolved questions and decision controls.</p></div>
    <div class="card"><h2>Drawing content</h2><p class="small">Dimensions, symbols, leaders, annotations, section indicators and contexts remain separate from physical components.</p><div class="list" id="contentList"></div></div>
    <div class="card"><h2>Reviewer decisions</h2><p class="small">Decisions are local; export writes JSON to your downloads; no database is touched.</p><button class="btn" id="export">Export decisions JSON</button></div>
  </div>
</div>
<script>
const DATA = {payload};
const VIEWS = {view_images_json};
const local = {{}};
const components = DATA.components;
const byId = Object.fromEntries(components.map(c => [c.component_id, c]));
const colors = {{'CMP-0001':'#1d6b3a','CMP-0002':'#2f6f4e','CMP-0003':'#4b7f62','CMP-0004':'#8a5a00'}};
let selected = components[0].component_id;
function esc(v) {{ return String(v ?? '').replace(/[&<>"']/g, c => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[c])); }}
function decisionOf(id) {{ return local[id]?.status || 'PENDING'; }}
function renderTabs() {{
  const tabs = document.getElementById('tabs');
  tabs.innerHTML = '';
  const entries = [['FULL_PAGE', {image_name}]], ...Object.entries(VIEWS);
  for (const [name, src] of entries) {{
    const b = document.createElement('button');
    b.className = 'btn' + (document.getElementById('viewImage').dataset.view === name ? ' sel' : '');
    b.textContent = name.replaceAll('_',' ');
    b.onclick = () => {{ const img = document.getElementById('viewImage'); img.src = src; img.dataset.view = name; renderTabs(); }};
    tabs.appendChild(b);
  }}
}}
function renderList() {{
  const list = document.getElementById('list');
  list.innerHTML = '';
  for (const c of components) {{
    const item = document.createElement('div');
    item.className = 'item' + (selected === c.component_id ? ' sel' : '');
    item.innerHTML = `<span class="dot" style="background:${{colors[c.component_id] || '#555'}}"></span>` +
      `<span><b>${{esc(c.component_id)}}</b><br><span class="small">${{esc(c.candidate_type.replaceAll('_',' '))}}</span></span>` +
      `<span class="tag ${{esc(c.confidence)}}">${{esc(c.confidence)}}</span>`;
    item.onclick = () => {{ selected = c.component_id; renderList(); renderDetails(); }};
    list.appendChild(item);
  }}
}}
function evidenceHtml(items) {{
  return (items || []).map(e => `<div class="evidence"><b>${{esc(e.evidence_class)}}</b><br>${{esc(e.basis)}}<br><span class="mono">${{esc((e.source_ids||[]).slice(0,7).join(', '))}}${{(e.source_ids||[]).length>7?' …':''}}</span></div>`).join('');
}}
function renderDetails() {{
  const c = byId[selected];
  const panel = document.getElementById('details');
  const rels = DATA.relationships.filter(r => (r.component_ids || []).includes(c.component_id));
  const interfaces = (DATA.connection_interfaces || []).filter(i => (i.component_ids || []).includes(c.component_id));
  const interfaceHtml = interfaces.length
    ? interfaces.map(i => `<li><b>${{esc(i.interface_id)}}</b> — ${{esc(i.candidate_type.replaceAll('_',' '))}} <span class="tag ${{esc(i.confidence)}}">${{esc(i.confidence)}}</span><br><span class="small">${{esc(i.confidence_basis)}}</span><br><span class="small">${{esc((i.unresolved_questions||[]).join(' '))}}</span></li>`).join('')
    : '<li class="small">No connection interface candidate.</li>';
  const reps = c.representations.map(r => `<li><b>${{esc(r.representation_id)}}</b> — ${{esc(r.view.replaceAll('_',' '))}} · ${{esc(r.m1_20_object_id)}} · ${{r.path_count}} paths · ${{r.text_count}} texts<br><span class="small">${{esc(r.representation_basis)}}</span><br><span class="mono">${{esc((r.source_path_ids||[]).slice(0,6).join(', '))}}${{(r.source_path_ids||[]).length>6?' …':''}}</span></li>`).join('');
  const relHtml = rels.map(r => `<li><b>${{esc(r.relationship_id)}}</b> — ${{esc(r.relationship_type.replaceAll('_',' '))}} <span class="tag ${{esc(r.confidence)}}">${{esc(r.confidence)}}</span><br><span class="small">${{esc(r.confidence_basis)}}</span><br><span class="mono">${{esc((r.views||[]).join(' / '))}}</span><br>`
    + ['PENDING','UNCERTAIN','RELATIONSHIP_ACCEPTED','REJECTED'].map(s =>
      `<button class="btn ${{decisionOf(r.relationship_id)===s?'sel':''}}" data-rel-id="${{esc(r.relationship_id)}}" data-rel-decision="${{s}}">${{s}}</button>`).join('')
    + `</li>`).join('');
  const decisionButtons = ['PENDING','UNCERTAIN','CANDIDATE_ACCEPTED','REJECTED'].map(s => `<button class="btn ${{decisionOf(c.component_id)===s?'sel':''}}" data-decision="${{s}}">${{s}}</button>`).join('');
  panel.innerHTML = `<h2>${{esc(c.component_id)}} <span class="tag ${{esc(c.confidence)}}">${{esc(c.confidence)}}</span></h2>
    <div class="kv">
      <div>Candidate type</div><div>${{esc(c.candidate_type.replaceAll('_',' '))}}</div>
      <div>Status</div><div>${{esc(c.status)}} — not an accepted component</div>
      <div>Confidence basis</div><div>${{esc(c.confidence_basis)}}</div>
      <div>Connection interfaces</div><div>${{esc((c.connection_interface_ids||[]).join(', ') || 'none')}}</div>
    </div>
    <h3>Representations</h3><ul>${{reps}}</ul>
    <h3>Relationships</h3><ul>${{relHtml}}</ul>
    <h3>Connection interfaces</h3><ul>${{interfaceHtml}}</ul>
    <h3>Evidence for</h3>${{evidenceHtml(c.evidence_for)}}
    <h3>Evidence against / limits</h3>${{evidenceHtml(c.evidence_against)}}
    <h3>Alternative hypotheses</h3><ul>${{(c.alternative_hypotheses||[]).map(x=>`<li>${{esc(x)}}</li>`).join('')}}</ul>
    <h3>Unresolved questions</h3><ul>${{(c.unresolved_questions||[]).map(x=>`<li>${{esc(x)}}</li>`).join('')}}</ul>
    <h3>Reviewer decision</h3><div>${{decisionButtons}}</div>
    <p class="small">CANDIDATE_ACCEPTED records a local review decision; it does not create an engineering-approved component or fabrication model.</p>`;
  panel.querySelectorAll('[data-decision]').forEach(button => button.onclick = () => {{
    local[c.component_id] = {{status: button.dataset.decision, reviewer: 'local-reviewer', note: '', decided_at: new Date().toISOString()}};
    renderDetails();
  }});
  panel.querySelectorAll('[data-rel-decision]').forEach(button => button.onclick = () => {{
    local[button.dataset.relId] = {{status: button.dataset.relDecision, reviewer: 'local-reviewer', note: '', decided_at: new Date().toISOString()}};
    renderDetails();
  }});
}}
function renderContent() {{
  const list = document.getElementById('contentList');
  list.innerHTML = '';
  const counts = {{}};
  for (const d of DATA.drawing_objects) counts[d.disposition] = (counts[d.disposition] || 0) + 1;
  for (const [name, count] of Object.entries(counts)) {{
    const item = document.createElement('div'); item.className = 'item';
    item.innerHTML = `<span><b>${{esc(name.replaceAll('_',' '))}}</b><br><span class="small">${{count}} M1.20 drawing objects; not physical components</span></span>`;
    list.appendChild(item);
  }}
}}
document.getElementById('export').onclick = () => {{
  const decisions = Object.entries(local).map(([id, d]) => ({{subject_id: id, ...d}}));
  const blob = new Blob([JSON.stringify({{schema: DATA.schema, version: DATA.version,
    fingerprint: DATA.fingerprint, decisions}}, null, 2)], {{type:'application/json'}});
  const link = document.createElement('a');
  link.href = URL.createObjectURL(blob);
  link.download = 'a007_m1_21_reviewer_decisions.json';
  link.click(); URL.revokeObjectURL(link.href);
}};
document.getElementById('viewImage').dataset.view = 'FULL_PAGE';
renderTabs(); renderList(); renderDetails(); renderContent();
</script>
</body></html>
"""
    output.write_text(html_text, encoding="utf-8")
    return output
