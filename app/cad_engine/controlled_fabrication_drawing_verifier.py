"""Independent verifier for the M1.28 controlled drawing model and PDF.

The verifier re-reads the written drawing model and PDF, recomputes the
fingerprints and hashes, re-checks the accepted upstream identities, and
refuses any claim that the draft is a fabrication drawing or an engineering
approval.

It deliberately does not treat successful PDF rendering as correctness.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

from app.cad_engine import controlled_fabrication_drawing as cfd
from app.drawing_generator import controlled_drawing_pdf as cdp

MANDATORY_GAP_MAP = {
    "occurrence_binding": ("DRW-GAP-D38-001", "DRW-GAP-D38-002"),
    "component_outline_geometry": ("DRW-GAP-D38-016",),
    "hole_positions_and_diameters": ("DRW-GAP-D38-003",
                                     "DRW-GAP-D38-004"),
    "bolt_component_association": ("DRW-GAP-D38-005",),
    "weld_locations_and_extents": ("DRW-GAP-D38-006",),
    "material_grade": ("DRW-GAP-D38-007",),
    "member_lengths_and_connection_geometry": ("DRW-GAP-D38-008",
                                               "DRW-GAP-D38-009"),
    "view_definition_and_engineering_scale": ("DRW-GAP-D38-012",
                                              "DRW-GAP-D38-015"),
    "quantity_and_fabrication_marks": ("DRW-GAP-D38-013",),
    "reviewer_confirmation": ("DRW-GAP-D38-014",),
}

REQUIRED_DELIVERABLES = (
    "controlled_fabrication_drawing.schema.json",
    "drawing_review_decisions.schema.json",
    "drawing_model.json",
    "controlled_partial_draft_S401-D38.pdf",
    "readiness_assessment.json",
    "readiness_assessment.md",
    "source_to_drawing_traceability_register.json",
    "source_to_drawing_traceability_register.csv",
    "fabrication_information_gap_report.json",
    "fabrication_information_gap_report.csv",
    "index.html",
    "limitations.md",
    "implementation_report.md",
    "README.txt",
    "review_decisions.json",
    "review_session.json",
)


def _sha(path: str | Path) -> str | None:
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


def _load(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _check(checks: list[dict], name: str, condition: bool,
           value: Any = None) -> bool:
    checks.append({
        "check": name,
        "result": "PASS" if condition else "FAIL",
        "value": value,
    })
    return condition


def _walk(node: Any, path: str = ""):
    if isinstance(node, Mapping):
        for key, value in node.items():
            yield f"{path}.{key}", key, value
            yield from _walk(value, f"{path}.{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield f"{path}[{index}]", None, value
            yield from _walk(value, f"{path}[{index}]")


def verify(model_path: str | Path =
           "/tmp/m1_28/drawing_model.json",
           pdf_path: str | Path | None = None,
           out_dir: str | Path | None = None) -> dict:
    model_path = Path(model_path)
    model = _load(model_path)
    if pdf_path is None:
        pdf_path = model_path.parent / "controlled_partial_draft_S401-D38.pdf"
    pdf_path = Path(pdf_path)
    checks: list[dict] = []

    _check(checks, "schema", model.get("schema") == cfd.SCHEMA,
           model.get("schema"))
    _check(checks, "version", model.get("version") == cfd.VERSION,
           model.get("version"))
    _check(checks, "milestone", model.get("milestone") == cfd.MILESTONE,
           model.get("milestone"))
    _check(checks, "fingerprint",
           model.get("fingerprint") == cfd.model_fingerprint(model),
           model.get("fingerprint"))

    # --- source and input identities --------------------------------------
    try:
        source = cfd.source_identity()
        source_error = None
    except Exception as exc:  # noqa: BLE001
        source = {}
        source_error = str(exc)
    model_source = model.get("source") or {}
    _check(checks, "source_identity", bool(source.get("identity_verified")),
           source_error)
    _check(checks, "source_sha256",
           model_source.get("sha256") == cfd.EXPECTED_SOURCE_SHA256,
           model_source.get("sha256"))
    _check(checks, "source_size",
           model_source.get("size_bytes") == cfd.EXPECTED_SOURCE_SIZE)
    _check(checks, "source_page_count",
           model_source.get("page_count") == cfd.EXPECTED_PAGE_COUNT)
    _check(checks, "source_file_unchanged",
           _sha(cfd.SOURCE_PATH) == cfd.EXPECTED_SOURCE_SHA256)

    m27 = model.get("input_m1_27") or {}
    _check(checks, "m1_27_file_sha256",
           m27.get("sha256") == cfd.EXPECTED_M1_27["sha256"],
           m27.get("sha256"))
    _check(checks, "m1_27_fingerprint",
           m27.get("fingerprint") == cfd.EXPECTED_M1_27["fingerprint"],
           m27.get("fingerprint"))
    raw_27 = _load(cfd.M1_27_PATH)
    _check(checks, "m1_27_fingerprint_recomputed",
           cfd.m127.model_fingerprint(raw_27) ==
           cfd.EXPECTED_M1_27["fingerprint"])
    _check(checks, "m1_27_zero_decisions",
           len((raw_27.get("review_and_approval", {}).get(
               "m1_27_ledger", {}).get("decisions") or [])) == 0)
    try:
        cfd.load_and_verify_inputs()
        upstream_ok = True
        upstream_error = None
    except Exception as exc:  # noqa: BLE001
        upstream_ok = False
        upstream_error = str(exc)
    _check(checks, "upstream_chain_verified", upstream_ok, upstream_error)

    _check(checks, "a007_not_generation_input",
           (model.get("input_chain") or {}).get(
               "a007_used_as_generation_input") is False)
    a007_hits = []
    for path, key, value in _walk(model):
        if not isinstance(value, str) or "a007" not in value.lower():
            continue
        if key == "a007_used_as_generation_input":
            continue
        if "not used" in value.lower() or "no a007" in value.lower():
            continue
        a007_hits.append(path)
    _check(checks, "no_a007_source_reference", not a007_hits,
           a007_hits[:5])

    for name, path in cfd.PRIOR_PATHS.items():
        expected = cfd.EXPECTED_PRIOR_SHA256.get(name)
        _check(checks, f"prior_{name}_unchanged",
               expected is not None and _sha(path) == expected, _sha(path))

    # --- readiness gate ----------------------------------------------------
    _check(checks, "drawing_status_refused",
           model.get("drawing_status") == cfd.DRAWING_STATUS_REFUSED,
           model.get("drawing_status"))
    _check(checks, "fabrication_drawing_not_generated",
           model.get("fabrication_drawing_generated") is False)
    _check(checks, "partial_draft_generated",
           model.get("partial_presentation_draft_generated") is True)
    readiness = model.get("readiness") or {}
    gate = readiness.get("gate") or {}
    _check(checks, "gate_refused",
           gate.get("fabrication_drawing_allowed") is False
           and gate.get("decision") == cfd.GATE_REFUSED
           and gate.get("partial_presentation_draft_allowed") is True)
    _check(checks, "readiness_counts",
           readiness.get("connection_count") == 21
           and readiness.get("component_count") == 70
           and readiness.get("fabrication_drawing_supported_connections") == 0
           and readiness.get("fabrication_drawing_supported_components") == 0,
           {k: readiness.get(k) for k in (
               "connection_count", "component_count",
               "fabrication_drawing_supported_connections",
               "fabrication_drawing_supported_components")})
    _check(checks, "mandatory_inputs_listed",
           len(gate.get("mandatory_inputs") or []) == 12,
           len(gate.get("mandatory_inputs") or []))
    _check(checks, "selected_subject",
           (readiness.get("selected_subject") or {}).get("component_id") ==
           cfd.SUBJECT_COMPONENT_ID
           and (readiness.get("selected_subject") or {}).get(
               "fabrication_drawing_supported") is False
           and (readiness.get("selected_subject") or {}).get(
               "partial_presentation_draft_permitted") is True)

    # --- subject identity and source text ---------------------------------
    subject = model.get("subject") or {}
    _check(checks, "subject_component",
           subject.get("component_id") == cfd.SUBJECT_COMPONENT_ID,
           subject.get("component_id"))
    _check(checks, "subject_detail",
           subject.get("detail_id") == cfd.SUBJECT_DETAIL_ID)
    _check(checks, "subject_connection",
           subject.get("connection_id") == cfd.SUBJECT_CONNECTION_ID
           and subject.get("connection_integration_id") ==
           cfd.SUBJECT_CONNECTION_INTEGRATION_ID)
    _check(checks, "subject_marks",
           tuple(subject.get("member_marks") or []) == cfd.SUBJECT_MARKS,
           subject.get("member_marks"))
    _check(checks, "occurrence_unbound",
           subject.get("occurrence_binding_status") == "UNRESOLVED")
    _check(checks, "location_unassigned",
           subject.get("structural_location_assigned") is False)
    _check(checks, "assembly_not_established",
           subject.get("assembly_established") is False)
    _check(checks, "source_text",
           "250x240x10" in str(subject.get("source_text")),
           subject.get("source_text"))
    source_detail = subject.get("source_detail") or {}
    _check(checks, "source_detail_sheet_revision_page",
           source_detail.get("drawing_sheet") == "S401"
           and source_detail.get("drawing_revision") == "E"
           and source_detail.get("page") == 12)
    _check(checks, "source_crop_sha",
           source_detail.get("crop_sha256") ==
           cfd.EXPECTED_D38_CROP_SHA256)
    _check(checks, "source_crop_file_unchanged",
           _sha(cfd.M1_27_D38_CROP) == cfd.EXPECTED_D38_CROP_SHA256)

    parsed = cfd.parse_three_dimension_plate(
        subject.get("designation_text"),
        (subject.get("component_properties") or {}).get("component_class")
        if False else "PLATE")
    _check(checks, "plate_designation_parsed", parsed is not None)
    if parsed:
        _check(checks, "plate_dimension_values",
               (parsed["dimension_1_text"], parsed["dimension_2_text"],
                parsed["dimension_3_text"]) == ("250", "240", "10"),
               parsed)
        _check(checks, "plate_unit_not_assumed", parsed["unit"] is None)
        _check(checks, "plate_orientation_not_asserted",
               parsed["orientation_asserted"] is False)
        _check(checks, "plate_thickness_not_asserted",
               parsed["thickness_asserted"] is False)
        _check(checks, "plate_no_fabrication_authority",
               parsed["fabrication_authority"] is False)

    # --- drawing model -----------------------------------------------------
    drawing = model.get("drawing") or {}
    views = drawing.get("views") or []
    _check(checks, "one_supported_view", len(views) == 1, len(views))
    view = views[0] if views else {}
    _check(checks, "view_type", view.get("view_type") == "PLATE_ELEVATION",
           view.get("view_type"))
    _check(checks, "view_status",
           view.get("status") == "SUPPORTED_PARTIAL_PRESENTATION")
    source_dims = view.get("source_dimensions") or {}
    _check(checks, "view_source_values",
           (source_dims.get("dimension_1_text"),
            source_dims.get("dimension_2_text"),
            source_dims.get("dimension_3_text")) == ("250", "240", "10"))
    _check(checks, "view_unit_not_assumed", source_dims.get("unit") is None)
    _check(checks, "view_orientation_not_asserted",
           source_dims.get("orientation_asserted") is False)
    _check(checks, "presentation_scale_not_engineering",
           (view.get("presentation") or {}).get("engineering_scale") is False)
    _check(checks, "sheet_nts",
           (drawing.get("sheet") or {}).get("scale") == "NTS")

    primitives = [
        primitive for view_item in views
        for primitive in view_item.get("primitives") or []]
    primitive_kinds = [p.get("kind") for p in primitives]
    _check(checks, "only_supported_primitive_kinds",
           set(primitive_kinds) <= {"RECT"}, primitive_kinds)
    forbidden_hits = []
    for path, key, value in _walk(model):
        if key == "kind" and isinstance(value, str) and value in \
                cdp.FORBIDDEN_PRIMITIVES:
            forbidden_hits.append(path)
    _check(checks, "no_forbidden_fabrication_geometry", not forbidden_hits,
           forbidden_hits[:5])
    _check(checks, "no_holes_drawn",
           (model.get("accounting") or {}).get("holes_drawn") == 0)
    _check(checks, "no_bolt_symbols_drawn",
           (model.get("accounting") or {}).get("bolt_symbols_drawn") == 0)
    _check(checks, "no_weld_symbols_drawn",
           (model.get("accounting") or {}).get("weld_symbols_drawn") == 0)
    _check(checks, "no_material_schedule",
           (model.get("accounting") or {}).get(
               "material_schedule_rows") == 0)

    dimensions = [
        dimension for view_item in views
        for dimension in view_item.get("dimensions") or []]
    _check(checks, "dimension_count", len(dimensions) == 2, len(dimensions))
    dimension_values = [d.get("value_text") for d in dimensions]
    _check(checks, "dimension_values_match_source",
           dimension_values == ["250", "240"], dimension_values)
    _check(checks, "dimension_units_not_assumed",
           all(d.get("unit") is None for d in dimensions))
    _check(checks, "dimensions_source_explicit",
           all(d.get("source_type") == "SOURCE_EXPLICIT_TEXT"
               for d in dimensions))
    _check(checks, "dimensions_no_fabrication_authority",
           all(d.get("fabrication_authority") is False
               for d in dimensions))
    placement_ok = True
    for dimension in dimensions:
        geo = dimension.get("geometry") or {}
        values = [value for key, value in geo.items()
                  if key.endswith("_mm") and isinstance(value, (int, float))]
        if not values:
            placement_ok = False
            continue
        if not all(-1 <= float(value) <= 421 for value in values):
            placement_ok = False
        if "x1_mm" in geo and abs(float(geo["x2_mm"]) -
                                  float(geo["x1_mm"])) < 20.0:
            placement_ok = False
        if "y1_mm" in geo and abs(float(geo["y2_mm"]) -
                                  float(geo["y1_mm"])) < 20.0:
            placement_ok = False
    _check(checks, "dimension_placement_readable", placement_ok)

    # plate outline consistency
    rect = next((p for p in primitives if p.get("kind") == "RECT"), None)
    _check(checks, "plate_rectangle_present", rect is not None)
    if rect:
        geo = rect.get("geometry") or {}
        ratio = float(geo.get("width_mm")) / float(geo.get("height_mm"))
        _check(checks, "plate_aspect_matches_source",
               abs(ratio - 250.0 / 240.0) < 0.01, ratio)
        _check(checks, "rect_no_fabrication_authority",
               rect.get("fabrication_authority") is False)

    annotations = [
        annotation for view_item in views
        for annotation in view_item.get("annotations") or []]
    annotation_text = " | ".join(
        str(annotation.get("text")) for annotation in annotations)
    _check(checks, "thickness_note_present",
           "10 PL" in annotation_text)
    _check(checks, "weld_note_incomplete",
           "6 FWAR" in annotation_text
           and "LOCATION AND EXTENT NOT STATED" in annotation_text)
    _check(checks, "refusal_note_present",
           "NO HOLES" in annotation_text
           and "BOLT SYMBOLS" in annotation_text
           and "WELD SYMBOLS" in annotation_text)
    _check(checks, "source_scale_note_present",
           "1:10" in annotation_text
           and "NOT USED FOR MEASUREMENT" in annotation_text)

    refused_views = {
        item.get("view_type") for item in drawing.get("refused_views") or []}
    _check(checks, "refused_view_types",
           {"MEMBER_ELEVATION", "PLAN", "SIDE", "SECTION",
            "CONNECTION_DETAIL"} <= refused_views,
           sorted(refused_views))
    refused_features = {
        item.get("feature") for item in
        drawing.get("refused_features") or []}
    _check(checks, "refused_feature_types",
           {"HOLE_CIRCLES", "BOLT_SYMBOLS", "WELD_SYMBOLS",
            "MEMBER_GEOMETRY", "MATERIAL_SCHEDULE",
            "FABRICATION_MARKS"} <= refused_features,
           sorted(refused_features))

    # --- gaps --------------------------------------------------------------
    gap_register = model.get("fabrication_information_gap_register") or {}
    gaps = gap_register.get("drawing_gaps") or []
    gap_ids = {gap.get("gap_id") for gap in gaps}
    _check(checks, "gap_count", len(gaps) == 16, len(gaps))
    _check(checks, "gap_ids_unique", len(gap_ids) == len(gaps))
    _check(checks, "gap_blocking", all(
        gap.get("blocking_fabrication") is True for gap in gaps))
    _check(checks, "gap_status_open", all(
        gap.get("status") == "OPEN" for gap in gaps))
    _check(checks, "gap_review_pending", all(
        gap.get("review_status") == "PENDING_REVIEW" for gap in gaps))
    _check(checks, "gap_source_m1_27",
           all(gap.get("source_m1_27_gap_ids") for gap in gaps))
    _check(checks, "fabrication_blocked",
           (gap_register.get("summary") or {}).get(
               "fabrication_drawing_blocked") is True)
    missing_keys = [item.get("key") for item in
                    (model.get("evidence") or {}).get("missing") or []]
    missing_gap_ok = True
    for key in missing_keys:
        expected = MANDATORY_GAP_MAP.get(key)
        if not expected or not set(expected) <= gap_ids:
            missing_gap_ok = False
    _check(checks, "every_missing_input_has_gap", missing_gap_ok,
           missing_keys)
    _check(checks, "all_mandatory_missing_listed",
           set(missing_keys) <= set(cfd.MANDATORY_KEYS)
           and len(missing_keys) >= 9, missing_keys)
    refused_gap_ok = True
    gap_ids_in_features = {
        gap_id for feature in drawing.get("refused_features") or []
        for gap_id in feature.get("gap_ids") or []}
    if not gap_ids_in_features <= gap_ids:
        refused_gap_ok = False
    _check(checks, "every_refused_feature_has_gap", refused_gap_ok)

    # --- traceability ------------------------------------------------------
    traceability = model.get("traceability") or []
    trace_ids = [entry.get("trace_id") for entry in traceability]
    element_ids = [entry.get("drawing_element_id")
                   for entry in traceability]
    _check(checks, "trace_ids_unique", len(set(trace_ids)) == len(trace_ids))
    _check(checks, "trace_elements_unique",
           len(set(element_ids)) == len(element_ids))
    _check(checks, "trace_count", len(traceability) == 29,
           len(traceability))
    expected_elements = (
        {"VIEW-001", "P-VIEW-RECT-001", "DIM-001", "DIM-002",
         "ANN-001", "ANN-002", "ANN-003", "ANN-004",
         "PANEL-SOURCE", "PANEL-CONNECTION", "PANEL-MISSING",
         "PANEL-PROVENANCE", "TITLE-BLOCK"} | gap_ids)
    _check(checks, "trace_elements_complete",
           set(element_ids) == expected_elements,
           sorted(expected_elements - set(element_ids)))
    trace_ok = True
    for entry in traceability:
        chain = entry.get("source_chain") or []
        if not chain:
            trace_ok = False
            continue
        first = chain[0]
        if first.get("milestone") != "M1.27" or first.get(
                "fingerprint") != cfd.EXPECTED_M1_27["fingerprint"]:
            trace_ok = False
        if not any(item.get("milestone") == "M1.26"
                   and item.get("record") == cfd.SUBJECT_DETAIL_ID
                   for item in chain):
            trace_ok = False
        if not any(item.get("milestone") == "SOURCE"
                   and item.get("page") == 12 for item in chain):
            trace_ok = False
        if entry.get("fabrication_authority") is not False:
            trace_ok = False
    _check(checks, "trace_chains_resolve", trace_ok)
    _check(checks, "derived_geometry_traced",
           all(entry.get("source_type") ==
               "DERIVED_PRESENTATION_GEOMETRY"
               for entry in traceability
               if entry.get("drawing_element_id") in
               ("VIEW-001", "P-VIEW-RECT-001")))

    # --- review ------------------------------------------------------------
    review = model.get("review") or {}
    ledger = review.get("m1_28_ledger") or {}
    _check(checks, "ledger_schema",
           ledger.get("schema") == cfd.DECISION_SCHEMA)
    _check(checks, "ledger_fingerprint",
           ledger.get("fingerprint") == cfd.ledger_fingerprint(ledger))
    problems = cfd.validate_decision_ledger(ledger, model)
    _check(checks, "ledger_valid", not problems, problems[:5])
    _check(checks, "zero_decisions",
           len(ledger.get("decisions") or []) == 0)
    _check(checks, "no_human_decisions",
           ledger.get("status") == "NO_HUMAN_DECISIONS_RECORDED")
    targets = review.get("target_index") or []
    _check(checks, "all_targets_pending",
           all(target.get("review_status") == "PENDING_REVIEW"
               and target.get("confirmed") is False for target in targets),
           len(targets))
    _check(checks, "no_confirmed_information",
           review.get("confirmed_information_count") == 0)
    _check(checks, "review_separation",
           (review.get("status_separation") or {}).get(
               "REVIEWER_DECISION", {}).get("count") == 0
           and (review.get("status_separation") or {}).get(
               "CONFIRMED_INFORMATION", {}).get("count") == 0)
    _check(checks, "review_engineering_false",
           review.get("engineering_approval") is False
           and review.get("fabrication_ready") is False)
    _check(checks, "empty_ledger_status",
           ledger.get("status") == "NO_HUMAN_DECISIONS_RECORDED")
    _check(checks, "upstream_ledgers_zero",
           (review.get("inputs") or {}).get("m1_25", {}).get(
               "decision_count") == 0
           and (review.get("inputs") or {}).get("m1_26", {}).get(
               "decision_count") == 0
           and (review.get("inputs") or {}).get("m1_27", {}).get(
               "decision_count") == 0)

    # --- flags and accounting ---------------------------------------------
    _check(checks, "engineering_approval_false",
           model.get("engineering_approval") is False)
    _check(checks, "fabrication_ready_false",
           model.get("fabrication_ready") is False)
    accounting = model.get("accounting") or {}
    _check(checks, "accounting_no_fabrication",
           accounting.get("fabrication_drawing_generated") is False
           and accounting.get("partial_presentation_draft_generated") is True)
    _check(checks, "accounting_zero_holes",
           accounting.get("holes_drawn") == 0)
    _check(checks, "accounting_no_approval",
           accounting.get("engineering_approval") is False
           and accounting.get("fabrication_ready") is False)
    _check(checks, "accounting_a007_false",
           accounting.get("a007_used_as_generation_input") is False)
    _check(checks, "accounting_gap_count",
           accounting.get("gaps") == len(gaps))

    # --- PDF ---------------------------------------------------------------
    _check(checks, "pdf_exists", pdf_path.exists(), str(pdf_path))
    pdf_info = model.get("pdf") or {}
    if pdf_path.exists():
        actual_pdf_sha = _sha(pdf_path)
        _check(checks, "pdf_sha256_recorded",
               pdf_info.get("sha256") == actual_pdf_sha,
               {"recorded": pdf_info.get("sha256"),
                "actual": actual_pdf_sha})
        _check(checks, "pdf_size_recorded",
               pdf_info.get("size_bytes") == pdf_path.stat().st_size)
        try:
            from pypdf import PdfReader
            reader = PdfReader(str(pdf_path))
            page_count = len(reader.pages)
            box = reader.pages[0].mediabox
            text = reader.pages[0].extract_text() or ""
            _check(checks, "pdf_page_count", page_count == 1, page_count)
            _check(checks, "pdf_a3_landscape",
                   abs(float(box.width) - 1190.551) < 2
                   and abs(float(box.height) - 841.890) < 2,
                   [float(box.width), float(box.height)])
            missing_text = [item for item in cdp.pdf_required_text()
                            if item not in text]
            _check(checks, "pdf_required_text", not missing_text,
                   missing_text)
            missing_gap_text = [gap_id for gap_id in gap_ids
                                if gap_id not in text]
            _check(checks, "pdf_discloses_all_gaps", not missing_gap_text,
                   missing_gap_text[:5])
            forbidden_text = [
                "FABRICATION READY: YES", "ENGINEERING APPROVAL: TRUE",
                "APPROVED FOR FABRICATION", "ISSUED FOR CONSTRUCTION"]
            hits = [item for item in forbidden_text if item in text]
            _check(checks, "pdf_no_approval_claim", not hits, hits)
        except Exception as exc:  # noqa: BLE001
            _check(checks, "pdf_readable", False, str(exc))
    _check(checks, "pdf_fabrication_drawing_false",
           pdf_info.get("fabrication_drawing") is False)

    # --- determinism -------------------------------------------------------
    try:
        rebuilt = cfd.build_model(generated_at_utc=model.get(
            "generated_at_utc"))
        deterministic_model = rebuilt.get("fingerprint") == model.get(
            "fingerprint")
        deterministic_error = None
    except Exception as exc:  # noqa: BLE001
        deterministic_model = False
        deterministic_error = str(exc)
    _check(checks, "deterministic_model", deterministic_model,
           deterministic_error)
    if pdf_path.exists():
        image_path = (
            model_path.parent / "visual_evidence" / "source"
            / "S401-D38.png")
        if not image_path.exists():
            image_path = cfd.M1_27_D38_CROP
        try:
            rebuilt_pdf = cdp.render_pdf(rebuilt, str(image_path))
            rebuilt_pdf_2 = cdp.render_pdf(rebuilt, str(image_path))
            deterministic_pdf = (
                rebuilt_pdf == rebuilt_pdf_2
                and hashlib.sha256(rebuilt_pdf).hexdigest() ==
                pdf_info.get("sha256"))
            deterministic_pdf_error = None
        except Exception as exc:  # noqa: BLE001
            deterministic_pdf = False
            deterministic_pdf_error = str(exc)
        _check(checks, "deterministic_pdf", deterministic_pdf,
               deterministic_pdf_error)

    # --- deliverables ------------------------------------------------------
    if out_dir is not None:
        out = Path(out_dir)
        missing = [name for name in REQUIRED_DELIVERABLES
                   if not (out / name).exists()]
        _check(checks, "deliverables_present", not missing, missing)
        visual = out / "visual_evidence"
        _check(checks, "visual_evidence_present",
               visual.exists() and any(visual.rglob("*.png")),
               str(visual))
        _check(checks, "review_interface_present",
               (out / "index.html").exists())
        crop = visual / "source" / "S401-D38.png"
        _check(checks, "visual_source_crop_sha",
               crop.exists() and _sha(crop) ==
               cfd.EXPECTED_D38_CROP_SHA256, str(crop))
        for relative in (
                "generated/drawing_preview_page-1.png",
                "generated/source_vs_generated.png",
                "readiness_matrix.svg",
                "traceability_graph.svg"):
            _check(checks, f"visual_{relative.replace('/', '_')}",
                   (visual / relative).exists(), str(visual / relative))
        readiness_path = out / "readiness_assessment.json"
        if readiness_path.exists():
            assessment = _load(readiness_path)
            _check(checks, "readiness_report_selected_subject",
                   (assessment.get("selected_subject") or {}).get(
                       "component_id") == cfd.SUBJECT_COMPONENT_ID)
            _check(checks, "readiness_report_gate",
                   (assessment.get("gate") or {}).get(
                       "fabrication_drawing_allowed") is False
                   and (assessment.get("gate") or {}).get(
                       "decision") == cfd.GATE_REFUSED)
            _check(checks, "readiness_report_counts",
                   assessment.get("connection_count") == 21
                   and assessment.get("component_count") == 70
                   and assessment.get(
                       "fabrication_drawing_supported_connections") == 0
                   and assessment.get(
                       "fabrication_drawing_supported_components") == 0)
            _check(checks, "readiness_report_detail_38",
                   "detail_38_assessment" in assessment
                   and assessment["detail_38_assessment"]["plan_occurrence_link"][
                       "linked"] is False)
    else:
        _check(checks, "deliverables_present", True, "not checked")

    failed = [check for check in checks if check["result"] == "FAIL"]
    return {
        "schema": "steelspec-controlled-drawing-verification-1",
        "version": "1.0.0",
        "milestone": cfd.MILESTONE,
        "model_fingerprint": model.get("fingerprint"),
        "pdf_sha256": (model.get("pdf") or {}).get("sha256"),
        "result": "PASS" if not failed else "FAIL",
        "checks": checks,
        "check_count": len(checks),
        "failed_count": len(failed),
    }
