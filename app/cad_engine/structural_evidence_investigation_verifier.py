"""Independent verifier for the M1.31 evidence investigation and D41 draft."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

from app.cad_engine import structural_evidence_investigation as inv
from app.drawing_generator import controlled_geometry_draft as cgd

REQUIRED_DELIVERABLES = (
    "structural_evidence_investigation.schema.json",
    "controlled_geometry_draft.schema.json",
    "evidence_investigation_model.json",
    "structural_evidence_inventory.json",
    "structural_evidence_inventory.md",
    "question_resolution_matrix.json",
    "question_resolution_matrix.csv",
    "question_resolution_matrix.md",
    "cross_reference_graph.json",
    "cross_reference_graph.csv",
    "evidence_register_updated.json",
    "evidence_register_updated.csv",
    "component_connection_gap_register.json",
    "component_connection_gap_register.csv",
    "drawing_candidate_assessment.json",
    "drawing_candidate_assessment.md",
    "d41_drawing_model.json",
    "d41_partial_draft.pdf",
    "d41_traceability_register.json",
    "d41_traceability_register.csv",
    "outstanding_information_report.md",
    "index.html",
    "limitations.md",
    "implementation_report.md",
    "README.txt",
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
    checks.append({"check": name,
                   "result": "PASS" if condition else "FAIL",
                   "value": value})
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
           "/tmp/m1_31/evidence_investigation_model.json",
           pdf_path: str | Path | None = None,
           out_dir: str | Path | None = None) -> dict:
    model_path = Path(model_path)
    model = _load(model_path)
    if pdf_path is None:
        pdf_path = model_path.parent / "d41_partial_draft.pdf"
    pdf_path = Path(pdf_path)
    checks: list[dict] = []

    _check(checks, "schema", model.get("schema") == inv.SCHEMA)
    _check(checks, "version", model.get("version") == inv.VERSION)
    _check(checks, "milestone", model.get("milestone") == inv.MILESTONE)
    _check(checks, "fingerprint",
           model.get("fingerprint") == inv.model_fingerprint(model))

    # accepted inputs
    m30 = model.get("input_m1_30") or {}
    _check(checks, "m1_30_sha256",
           m30.get("sha256") == inv.EXPECTED_M1_30["sha256"])
    _check(checks, "m1_30_fingerprint",
           m30.get("fingerprint") == inv.EXPECTED_M1_30["fingerprint"])
    _check(checks, "m1_30_manifest",
           m30.get("manifest_sha256") ==
           inv.EXPECTED_M1_30["manifest_sha256"])
    _check(checks, "m1_29_fingerprint",
           (model.get("input_m1_29") or {}).get("fingerprint") ==
           inv.EXPECTED_M1_29["fingerprint"])
    _check(checks, "m1_28_fingerprint",
           (model.get("input_m1_28") or {}).get("fingerprint") ==
           inv.EXPECTED_M1_28["fingerprint"])
    _check(checks, "m1_27_fingerprint",
           (model.get("input_m1_27") or {}).get("fingerprint") ==
           inv.EXPECTED_M1_27["fingerprint"])
    _check(checks, "source_sha256",
           (model.get("source") or {}).get("sha256") ==
           inv.EXPECTED_SOURCE_SHA256)
    _check(checks, "d41_crop_sha",
           _sha(inv.D41_CROP_PATH) == inv.EXPECTED_D41_CROP_SHA256)
    _check(checks, "s402_page_sha",
           _sha(inv.S402_PAGE_PATH) == inv.EXPECTED_S402_PAGE_SHA256)

    # prior artifacts
    manifest30 = _load(inv.M1_30_MANIFEST_PATH)
    stale30 = [item["path"] for item in manifest30.get("outputs") or []
               if not (Path("/tmp/m1_30") / item["path"]).exists()
               or _sha(Path("/tmp/m1_30") / item["path"]) != item["sha256"]]
    _check(checks, "m1_30_outputs_unchanged", not stale30, stale30[:5])
    stale30r = [item["path"] for item in
                manifest30.get("created_repository_files") or []
                if not (Path("/Users/chad/Downloads/steelspec-api") /
                        item["path"]).exists()
                or _sha(Path("/Users/chad/Downloads/steelspec-api") /
                        item["path"]) != item["sha256"]]
    _check(checks, "m1_30_repo_unchanged", not stale30r, stale30r)
    manifest29 = _load(inv.M1_29_MANIFEST_PATH)
    stale29 = [item["path"] for item in manifest29.get("outputs") or []
               if not (Path("/tmp/m1_29") / item["path"]).exists()
               or _sha(Path("/tmp/m1_29") / item["path"]) != item["sha256"]]
    _check(checks, "m1_29_outputs_unchanged", not stale29, stale29[:5])
    manifest28 = _load(inv.dec.M1_28_MANIFEST_PATH)
    _check(checks, "prior_m1_20_m1_27_unchanged",
           all(item.get("unchanged") is True
               for item in manifest28.get("prior_artifacts") or []))
    _check(checks, "m1_28_outputs_unchanged",
           all((Path("/tmp/m1_28") / item["path"]).exists()
               and _sha(Path("/tmp/m1_28") / item["path"]) ==
               item["sha256"]
               for item in manifest28.get("outputs") or []))
    _check(checks, "a007_assy_fabs_ga_not_used",
           (model.get("input_chain") or {}).get(
               "a007_assy_fabs_ga_used") is False)

    # page inventory
    pages = model.get("page_inventory") or []
    _check(checks, "page_count", len(pages) == 13, len(pages))
    _check(checks, "page_numbers",
           [item.get("page") for item in pages] == list(range(1, 14)))
    _check(checks, "page_sheets",
           [item.get("sheet") for item in pages] == [
               "COVER", "S001", "S100", "S101", "S102", "S103", "S104",
               "S105", "S301", "S302", "S303", "S401", "S402"],
           [item.get("sheet") for item in pages])
    _check(checks, "page_revisions",
           all(item.get("revision") for item in pages[1:]))
    _check(checks, "page_ocr_counts",
           all(isinstance(item.get("ocr_observation_count"), int)
               for item in pages))

    # inventory
    inventory = model.get("structural_inventory") or {}
    _check(checks, "inventory_schedule", inventory.get(
        "schedule_row_count") == 23)
    _check(checks, "inventory_occurrences", inventory.get(
        "member_occurrence_count") == 58)
    _check(checks, "inventory_details", inventory.get("detail_count") == 21)
    _check(checks, "inventory_connections", inventory.get(
        "connection_count") == 21)
    _check(checks, "inventory_components", inventory.get(
        "component_count") == 70)
    _check(checks, "inventory_no_grade", inventory.get(
        "material_grade_observed_anywhere") is False)

    # cross-reference graph
    graph = model.get("cross_reference_graph") or {}
    nodes = graph.get("nodes") or []
    edges = graph.get("edges") or []
    _check(checks, "graph_nodes", len(nodes) > 200, len(nodes))
    _check(checks, "graph_edges", len(edges) > 300, len(edges))
    _check(checks, "graph_statuses_valid",
           all(edge.get("status") in inv.RELATIONSHIP_STATUSES
               for edge in edges))
    bad_promotions = [
        edge for edge in edges
        if any(word in str(edge.get("relationship_type", "")).upper()
               for word in ("SECTION_MATCH", "PROXIMITY"))
        and edge.get("status") == "ESTABLISHED"]
    _check(checks, "graph_no_section_or_proximity_promotion",
           not bad_promotions, [e["edge_id"] for e in bad_promotions[:5]])
    _check(checks, "graph_conflicts_preserved",
           any(edge.get("status") == "CONFLICTED" for edge in edges)
           and any(edge.get("edge_id") == "E-S102-D38-CONFLICT"
                   for edge in edges))
    _check(checks, "graph_s101_leader",
           sum(1 for edge in edges
               if edge.get("relationship_type") ==
               "VISIBLE_LEADER_CROSS_REFERENCE") == 3)
    _check(checks, "graph_d41_calculated",
           any(edge.get("edge_id") == "E-D41-GEOM"
               and edge.get("status") == "CALCULATED"
               for edge in edges))

    # question resolution
    resolution = model.get("question_resolution") or {}
    records = resolution.get("records") or []
    summary = resolution.get("summary") or {}
    _check(checks, "question_count", len(records) == 15, len(records))
    _check(checks, "auto_resolved", summary.get("auto_resolved") == 5,
           summary.get("auto_resolved"))
    _check(checks, "candidate_questions",
           summary.get("candidate_source_grounded") == 3)
    _check(checks, "source_document_questions",
           summary.get("source_document_required") == 5)
    _check(checks, "expert_questions",
           summary.get("expert_decision_required") == 2)
    auto_ids = {item["question_id"] for item in records
                if item.get("auto_resolved")}
    _check(checks, "auto_ids",
           auto_ids == {"Q-A1", "Q-C1", "Q-D1", "Q-D2", "Q-F3"},
           sorted(auto_ids))
    _check(checks, "auto_records_have_sources",
           all(item.get("source_refs") for item in records
               if item.get("auto_resolved")))

    # evidence register
    evidence = model.get("updated_evidence_register") or {}
    esum = evidence.get("summary") or {}
    _check(checks, "d38_fields", esum.get("d38_field_count") == 15)
    _check(checks, "d38_auto", esum.get("d38_auto_resolved") == 4,
           esum.get("d38_auto_resolved"))
    _check(checks, "d38_candidate", esum.get("d38_candidate") == 3)
    _check(checks, "d38_source", esum.get("d38_source_required") == 4)
    _check(checks, "d38_expert", esum.get("d38_expert_required") == 2)
    _check(checks, "d41_fields", esum.get("d41_field_count") == 10)
    _check(checks, "d41_supported_geometry",
           esum.get("d41_calculated_or_direct") == 3)

    # gaps
    gaps = model.get("component_connection_gap_register") or {}
    _check(checks, "d41_gaps",
           len(gaps.get("m1_31_d41_gaps") or []) >= 8)
    _check(checks, "d41_gap_hole_diameter",
           any(item.get("gap_id") == "GAP-D41-HOLE-DIAMETER"
               for item in gaps.get("m1_31_d41_gaps") or []))
    _check(checks, "d41_gap_material_grade",
           any(item.get("gap_id") == "GAP-D41-MATERIAL-GRADE"
               for item in gaps.get("m1_31_d41_gaps") or []))

    # candidate assessment
    assessment = model.get("candidate_assessment") or {}
    selected = assessment.get("selected_candidate") or {}
    _check(checks, "selected_candidate",
           selected.get("component_id") == inv.SUBJECT["component_id"],
           selected.get("component_id"))
    _check(checks, "selected_detail",
           selected.get("detail_id") == inv.SUBJECT["detail_id"])
    _check(checks, "no_full_fabrication_candidate",
           assessment.get("full_fabrication_supported") is False
           and all(item.get("full_fabrication_supported") is False
                   for item in assessment.get("assessments") or []))
    _check(checks, "selected_explicit_geometry",
           selected.get("explicit_dimension_chain") is True
           and selected.get("explicit_hole_positions") is True)

    # geometry
    geometry = model.get("d41_geometry") or {}
    _check(checks, "width", geometry.get("width", {}).get("value") == 350)
    _check(checks, "height", geometry.get("height", {}).get("value") == 250)
    _check(checks, "thickness",
           geometry.get("thickness", {}).get("value") == "10mm")
    _check(checks, "hole_count", len(geometry.get("hole_centres") or []) == 4)
    _check(checks, "hole_diameter_missing",
           geometry.get("hole_diameter") is None)
    _check(checks, "cleat_not_drawn",
           (geometry.get("cleat") or {}).get("drawn") is False)
    _check(checks, "weld_not_drawn",
           (geometry.get("weld") or {}).get("drawn") is False)
    validation = geometry.get("validation") or {}
    _check(checks, "geometry_validation",
           validation.get("width_sum") == 350
           and validation.get("height_sum") == 250
           and validation.get("holes_inside") is True
           and validation.get("unique_centres") is True
           and validation.get("raster_measurement_used") is False
           and validation.get("independent_recomputation") is True,
           validation)
    _check(checks, "geometry_review_required",
           geometry.get("geometry_review_required") is True
           and geometry.get("chain_mapping_basis") ==
           "VISUAL_DIMENSION_CHAIN_POSITION")
    _check(checks, "hole_centres_exact",
           [(h.get("x"), h.get("y")) for h in
            geometry.get("hole_centres") or []] ==
           [(170, 40), (320, 40), (170, 210), (320, 210)])

    # drawing model/PDF
    drawing = model.get("d41_drawing_model") or {}
    _check(checks, "drawing_schema",
           drawing.get("schema") == inv.DRAWING_SCHEMA)
    _check(checks, "drawing_partial",
           drawing.get("drawing_status") ==
           "PARTIAL_CONTROLLED_GEOMETRY_DRAFT"
           and drawing.get("fabrication_drawing_generated") is False
           and drawing.get("partial_draft_generated") is True)
    _check(checks, "drawing_no_approval",
           drawing.get("engineering_approval") is False
           and drawing.get("fabrication_ready") is False)
    _check(checks, "drawing_pdf_block", bool(drawing.get("pdf")))
    _check(checks, "pdf_exists", pdf_path.exists())
    if pdf_path.exists():
        actual_pdf_sha = _sha(pdf_path)
        _check(checks, "pdf_sha_recorded",
               (drawing.get("pdf") or {}).get("sha256") == actual_pdf_sha,
               {"recorded": (drawing.get("pdf") or {}).get("sha256"),
                "actual": actual_pdf_sha})
        try:
            from pypdf import PdfReader
            reader = PdfReader(str(pdf_path))
            _check(checks, "pdf_pages", len(reader.pages) == 1)
            box = reader.pages[0].mediabox
            _check(checks, "pdf_a3_landscape",
                   abs(float(box.width) - 1190.551) < 2
                   and abs(float(box.height) - 841.890) < 2)
            text = reader.pages[0].extract_text() or ""
            missing = [marker for marker in cgd.pdf_required_text()
                       if marker not in text]
            _check(checks, "pdf_required_text", not missing, missing)
            forbidden = ["FABRICATION READY: YES",
                         "ENGINEERING APPROVAL: TRUE",
                         "APPROVED FOR FABRICATION",
                         "ISSUED FOR CONSTRUCTION"]
            _check(checks, "pdf_no_approval_claim",
                   not any(item in text for item in forbidden),
                   [item for item in forbidden if item in text])
        except Exception as exc:  # noqa: BLE001
            _check(checks, "pdf_readable", False, str(exc))
    _check(checks, "drawing_validation",
           _drawing_validation_ok(drawing))

    # gates
    d38 = model.get("d38_readiness") or {}
    d41 = model.get("d41_readiness") or {}
    _check(checks, "d38_gate_refused", d38.get("outcome") == "REFUSED")
    _check(checks, "d41_gate_refused", d41.get("outcome") == "REFUSED")
    _check(checks, "d41_partial_allowed",
           d41.get("partial_controlled_draft_allowed") is True
           and d41.get("fabrication_drawing_allowed") is False)
    _check(checks, "no_approval_flags",
           model.get("engineering_approval") is False
           and model.get("fabrication_ready") is False
           and d38.get("engineering_approval") is False
           and d41.get("engineering_approval") is False)

    model_problems = inv.validate_evidence_model(model)
    _check(checks, "evidence_model_valid", not model_problems,
           model_problems[:8])

    # no prohibited sources
    prohibited = []
    for path, key, value in _walk(model):
        if isinstance(value, str) and any(
                name in value.lower() for name in ("a007", "assy", "fabs")):
            if "not used" in value.lower():
                continue
            prohibited.append(path)
    _check(checks, "no_prohibited_sources", not prohibited, prohibited[:5])

    # determinism
    try:
        rebuilt = inv.build_model(generated_at_utc=model.get(
            "generated_at_utc"))
        if drawing.get("pdf"):
            rebuilt["d41_drawing_model"]["pdf"] = json.loads(json.dumps(
                drawing["pdf"]))
            rebuilt["fingerprint"] = inv.model_fingerprint(rebuilt)
        deterministic_model = rebuilt.get("fingerprint") == model.get(
            "fingerprint")
        deterministic_error = None
    except Exception as exc:  # noqa: BLE001
        deterministic_model = False
        deterministic_error = str(exc)
    _check(checks, "deterministic_model", deterministic_model,
           deterministic_error)
    if pdf_path.exists():
        try:
            pdf_a = cgd.render_pdf(drawing, str(inv.D41_CROP_PATH))
            pdf_b = cgd.render_pdf(drawing, str(inv.D41_CROP_PATH))
            deterministic_pdf = (
                pdf_a == pdf_b
                and hashlib.sha256(pdf_a).hexdigest() ==
                (drawing.get("pdf") or {}).get("sha256"))
        except Exception:  # noqa: BLE001
            deterministic_pdf = False
        _check(checks, "deterministic_pdf", deterministic_pdf)

    if out_dir is not None:
        out = Path(out_dir)
        missing = [name for name in REQUIRED_DELIVERABLES
                   if not (out / name).exists()]
        _check(checks, "deliverables_present", not missing, missing)
        visual = out / "visual_evidence"
        _check(checks, "visual_evidence", visual.exists() and
               any(visual.rglob("*")))
        _check(checks, "interface", (out / "index.html").exists())

    failed = [check for check in checks if check["result"] == "FAIL"]
    return {
        "schema": "steelspec-structural-evidence-verification-1",
        "version": "1.0.0",
        "milestone": inv.MILESTONE,
        "model_fingerprint": model.get("fingerprint"),
        "pdf_sha256": (drawing.get("pdf") or {}).get("sha256"),
        "result": "PASS" if not failed else "FAIL",
        "checks": checks,
        "check_count": len(checks),
        "failed_count": len(failed),
    }


def _drawing_validation_ok(drawing: Mapping[str, Any]) -> bool:
    try:
        cgd.validate_drawing_model(drawing)
        return True
    except Exception:  # noqa: BLE001
        return False
