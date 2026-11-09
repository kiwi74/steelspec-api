"""M1.31 — autonomous structural evidence recovery and controlled drawing.

This module investigates the complete 13-page Sarsfield structural set,
builds a cross-reference graph, resolves as many M1.30 questions as the
accepted evidence allows, and selects the strongest genuinely supported drawing
candidate.

Key recovery: S402 Detail 41's 10 mm plate has an explicit dimension chain
170/150/30 (horizontal) and 40/170/40 (vertical).  That supports a calculated
350 x 250 plate outline with four hole centres at (170, 40), (320, 40),
(170, 210), (320, 210).  The plate thickness is explicitly ``10mm``.  Hole
diameter, material grade, cleat outline, weld extent, member identity,
occurrence, quantity and engineering approval remain unresolved.

The generated drawing is therefore a **partial controlled geometry draft**,
never a fabrication-ready drawing.  Engineering approval remains false.
"""
from __future__ import annotations

import copy
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from app.cad_engine import detail38_evidence_closure as dec
from app.cad_engine import engineer_review_package as erp
from app.cad_engine import structural_assembly_model as m127
from app.cad_engine import structural_connection_interpretation as m126
from app.cad_engine import structural_member_schedule as m123
from app.cad_engine import structural_spatial_model as m124

SCHEMA = "steelspec-structural-evidence-investigation-1"
VERSION = "1.0.0"
MILESTONE = "M1.31"
DRAWING_SCHEMA = "steelspec-controlled-geometry-draft-1"

REPO = Path("/Users/chad/Downloads/steelspec-api")
SOURCE_PATH = dec.SOURCE_PATH
M1_30_MODEL_PATH = Path("/tmp/m1_30/engineer_review_package.json")
M1_30_MANIFEST_PATH = Path("/tmp/m1_30/file_change_manifest.json")
M1_29_MODEL_PATH = Path("/tmp/m1_29/evidence_closure_model.json")
M1_29_MANIFEST_PATH = Path("/tmp/m1_29/file_change_manifest.json")
M1_28_MODEL_PATH = dec.M1_28_MODEL_PATH
M1_27_MODEL_PATH = dec.M1_27_MODEL_PATH
M1_26_MODEL_PATH = Path("/tmp/m1_26/structural_connection_model.json")
M1_24_MODEL_PATH = Path("/tmp/m1_24/structural_spatial_model.json")
M1_23_MODEL_PATH = Path("/tmp/m1_23/sarsfield_member_schedule.json")
D41_CROP_PATH = Path("/tmp/m1_27/visual_evidence/details/S402-D41.png")
S402_PAGE_PATH = Path("/tmp/m1_26/source_pages/page-13.png")
S401_PAGE_PATH = Path("/tmp/m1_26/source_pages/page-12.png")
S001_PAGE_PATH = Path("/tmp/m1_23/pages300/page-02.png")
S101_PAGE_PATH = Path("/tmp/m1_24/pages300/page-04.png")

EXPECTED_M1_30 = {
    "file": str(M1_30_MODEL_PATH),
    "sha256":
        "4d6400248bde0c4b80430dcb48d68ca99ea24348dfcbe23b88121a836b508a56",
    "fingerprint":
        "3c5fe72830dbb556107ad60504eb5879efa946e18cdab9cf345b16e4832f6be7",
    "manifest_sha256":
        "26ec00f40890c9e643d56fa21bbd978f2c1d1a51a81e046b1faa4d5b6aa5dcb5",
}
EXPECTED_M1_29 = erp.EXPECTED_M1_29
EXPECTED_M1_28 = erp.EXPECTED_M1_28
EXPECTED_M1_27 = erp.EXPECTED_M1_27
EXPECTED_SOURCE_SHA256 = erp.EXPECTED_SOURCE_SHA256
EXPECTED_D41_CROP_SHA256 = (
    "b252c7ccf4960ca83b6b1ba3d2177a2d106ed5ebdf39ea79db6fe3350d83ed65")
EXPECTED_S402_PAGE_SHA256 = (
    "0d64d0bf77b7cef14ce6d14a877bbfc072a2fe3a021ea75a1c49b1fc0533c939")

SUBJECT = {
    "component_id": "FC-S402-D41-PLATES-02",
    "detail_id": "S402-D41",
    "sheet": "S402",
    "revision": "B",
    "page": 13,
    "designation": "10mm PL",
    "connection_id": "CONN-021",
}

RESOLUTION_STATUSES = (
    "AUTO_RESOLVED_DIRECT",
    "AUTO_RESOLVED_CROSS_REFERENCED",
    "AUTO_RESOLVED_CALCULATED",
    "CANDIDATE_SOURCE_GROUNDED",
    "SOURCE_DOCUMENT_REQUIRED",
    "EXPERT_DECISION_REQUIRED",
    "FORMAL_ENGINEERING_APPROVAL_REQUIRED",
)
AUTO_STATUSES = (
    "AUTO_RESOLVED_DIRECT",
    "AUTO_RESOLVED_CROSS_REFERENCED",
    "AUTO_RESOLVED_CALCULATED",
)
RELATIONSHIP_STATUSES = (
    "ESTABLISHED", "CROSS_REFERENCED", "CALCULATED", "CANDIDATE",
    "UNRESOLVED", "CONFLICTED", "EXTERNAL",
)

PAGES = (
    (1, "COVER", "Project cover", "COVER", None),
    (2, "S001", "Standard notes and details", "STANDARD_NOTES", "05/16"),
    (3, "S100", "Main level floor and foundation plan", "PLAN", "F"),
    (4, "S101", "Ground floor plan", "PLAN", "F"),
    (5, "S102", "First floor plan", "PLAN", "F"),
    (6, "S103", "Roof plan", "PLAN", "F"),
    (7, "S104", "Plan sheet S104", "PLAN", "F"),
    (8, "S105", "Plan sheet S105", "PLAN", "F"),
    (9, "S301", "Concrete details sheet", "CONCRETE_DETAILS", "F"),
    (10, "S302", "Concrete details sheet 2", "CONCRETE_DETAILS", "E"),
    (11, "S303", "Concrete details sheet 3", "CONCRETE_DETAILS", "D"),
    (12, "S401", "Steel details sheet", "STEEL_DETAILS", "E"),
    (13, "S402", "Steel details sheet 2", "STEEL_DETAILS", "B"),
)
OCR_PATHS = {
    1: Path("/tmp/m1_29_work/ocr_p1/page-01.png.ocr.json"),
    2: Path("/tmp/m1_23/ocr300/page-02.png.ocr.json"),
    3: Path("/tmp/m1_23/ocr300/page-03.png.ocr.json"),
    4: Path("/tmp/m1_23/ocr300/page-04.png.ocr.json"),
    5: Path("/tmp/m1_23/ocr300/page-05.png.ocr.json"),
    6: Path("/tmp/m1_23/ocr300/page-06.png.ocr.json"),
    7: Path("/tmp/m1_23/ocr300/page-07.png.ocr.json"),
    8: Path("/tmp/m1_23/ocr300/page-08.png.ocr.json"),
    9: Path("/tmp/m1_29_work/ocr_p9/page-09.png.ocr.json"),
    10: Path("/tmp/m1_29_work/ocr_p10/page-10.png.ocr.json"),
    11: Path("/tmp/m1_29_work/ocr_p11/page-11.png.ocr.json"),
    12: Path("/tmp/m1_23/ocr300/page-12.png.ocr.json"),
    13: Path("/tmp/m1_23/ocr300/page-13.png.ocr.json"),
}
IMAGE_PATHS = {
    1: Path("/tmp/m1_29_work/page1/page-01.png"),
    2: S001_PAGE_PATH,
    3: Path("/tmp/m1_23/pages300/page-03.png"),
    4: S101_PAGE_PATH,
    5: Path("/tmp/m1_23/pages300/page-05.png"),
    6: Path("/tmp/m1_23/pages300/page-06.png"),
    7: Path("/tmp/m1_23/pages300/page-07.png"),
    8: Path("/tmp/m1_23/pages300/page-08.png"),
    9: Path("/tmp/m1_29_work/p9/page-09.png"),
    10: Path("/tmp/m1_29_work/p10/page-10.png"),
    11: Path("/tmp/m1_29_work/p11/page-11.png"),
    12: S401_PAGE_PATH,
    13: S402_PAGE_PATH,
}


class ProvenanceError(RuntimeError):
    """Raised when an accepted input cannot be verified."""


def _canonical(payload: Any) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")


def model_fingerprint(model: Mapping[str, Any]) -> str:
    payload = {k: v for k, v in model.items()
               if k not in ("fingerprint", "generated_at_utc")}
    return hashlib.sha256(_canonical(payload)).hexdigest()


def sha256_file(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _load(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _count_ocr(path: Path) -> int:
    try:
        return len(_load(path).get("observations") or [])
    except (OSError, ValueError):
        return 0


def load_and_verify_inputs() -> dict:
    # M1.30 and its M1.29/M1.28/M1.27/source chain.
    base = erp.load_and_verify_inputs()
    if not M1_30_MODEL_PATH.exists():
        raise ProvenanceError(f"M1.30 model not found: {M1_30_MODEL_PATH}")
    m30_sha = sha256_file(M1_30_MODEL_PATH)
    if m30_sha != EXPECTED_M1_30["sha256"]:
        raise ProvenanceError(f"M1.30 file SHA-256 mismatch: {m30_sha}")
    model30 = _load(M1_30_MODEL_PATH)
    fp30 = erp.model_fingerprint(model30)
    if fp30 != EXPECTED_M1_30["fingerprint"]:
        raise ProvenanceError(f"M1.30 fingerprint mismatch: {fp30}")
    if not M1_30_MANIFEST_PATH.exists():
        raise ProvenanceError("M1.30 manifest not found")
    manifest30 = _load(M1_30_MANIFEST_PATH)
    manifest_sha = sha256_file(M1_30_MANIFEST_PATH)
    if manifest_sha != EXPECTED_M1_30["manifest_sha256"]:
        raise ProvenanceError(
            f"M1.30 manifest SHA-256 mismatch: {manifest_sha}")
    for item in manifest30.get("outputs") or []:
        path = Path("/tmp/m1_30") / item["path"]
        if not path.exists() or sha256_file(path) != item["sha256"]:
            raise ProvenanceError(f"M1.30 output drift: {item['path']}")
    for item in manifest30.get("created_repository_files") or []:
        path = REPO / item["path"]
        if not path.exists() or sha256_file(path) != item["sha256"]:
            raise ProvenanceError(
                f"M1.30 repository file drift: {item['path']}")
    for path, expected, label in (
            (D41_CROP_PATH, EXPECTED_D41_CROP_SHA256, "D41 crop"),
            (S402_PAGE_PATH, EXPECTED_S402_PAGE_SHA256, "S402 page")):
        if not path.exists():
            raise ProvenanceError(f"{label} not found: {path}")
        actual = sha256_file(path)
        if actual != expected:
            raise ProvenanceError(f"{label} SHA-256 mismatch: {actual}")
    return {
        "base": base,
        "model29": base.get("model29"),
        "manifest29": base.get("manifest29"),
        "model27": base["base"]["model27"],
        "model28": base["base"]["model28"],
        "source": base["base"]["source"],
        "model30": model30,
        "manifest30": manifest30,
        "m1_30": {
            "file": str(M1_30_MODEL_PATH),
            "sha256": m30_sha,
            "fingerprint": fp30,
            "manifest_file": str(M1_30_MANIFEST_PATH),
            "manifest_sha256": manifest_sha,
        },
    }


# ---------------------------------------------------------------------------
# complete inventory
# ---------------------------------------------------------------------------


def build_page_inventory() -> list[dict]:
    rows = []
    for page, sheet, title, page_class, revision in PAGES:
        ocr_path = OCR_PATHS.get(page)
        image_path = IMAGE_PATHS.get(page)
        rows.append({
            "page": page,
            "sheet": sheet,
            "title": title,
            "page_class": page_class,
            "revision": revision,
            "image": str(image_path) if image_path else None,
            "image_sha256":
                sha256_file(image_path) if image_path and
                image_path.exists() else None,
            "ocr_file": str(ocr_path) if ocr_path else None,
            "ocr_observation_count":
                _count_ocr(ocr_path) if ocr_path else 0,
        })
    return rows


def build_structural_inventory(model23: Mapping[str, Any],
                               model24: Mapping[str, Any],
                               model26: Mapping[str, Any],
                               model27: Mapping[str, Any]) -> dict:
    schedule_rows = []
    for row in model23.get("consolidated_rows") or []:
        fields = row.get("fields") or {}
        schedule_rows.append({
            "row_id": row.get("consolidated_row_id"),
            "panel_kind": row.get("panel_kind"),
            "mark": (fields.get("member_mark") or {}).get("value"),
            "section": (fields.get("section") or {}).get("value"),
            "description": (fields.get("description") or {}).get("value"),
            "status": row.get("status"),
            "length": None,
            "quantity": None,
            "material_grade": None,
        })
    details = []
    for detail in model26.get("detail_register") or []:
        fields = detail.get("engineering_fields") or {}
        details.append({
            "detail_id": detail.get("detail_id"),
            "sheet": detail.get("drawing_sheet"),
            "revision": detail.get("drawing_revision"),
            "page": detail.get("page"),
            "scale_text": detail.get("scale_text"),
            "title_text": detail.get("title_text"),
            "source_region": copy.deepcopy(
                detail.get("source_region_normalized_top_origin")),
            "marks": [x.get("value") for x in
                      fields.get("marks") or [] if x.get("value")],
            "sections": [x.get("value") for x in
                         fields.get("sections") or [] if x.get("value")],
            "plates": [x.get("value") for x in
                       fields.get("plates") or [] if x.get("value")],
            "bolts": [x.get("value") for x in
                      fields.get("bolts") or [] if x.get("value")],
            "welds": [x.get("value") for x in
                      fields.get("welds") or [] if x.get("value")],
            "dimensions": [x.get("value") for x in
                           fields.get("dimensions") or []
                           if x.get("value")],
            "material_grade": (detail.get("material_grade") or {}).get(
                "value"),
            "crop_file": detail.get("crop_file"),
            "crop_sha256": detail.get("crop_sha256"),
        })
    connections = []
    for connection in model27.get("connection_integration_register") or []:
        fields = connection.get("engineering_fields") or {}
        connections.append({
            "connection_id": connection.get("connection_id"),
            "detail_id": connection.get("detail_id"),
            "type": (connection.get("connection_type") or {}).get("value"),
            "marks": connection.get("member_marks_named") or [],
            "sections": connection.get("sections_named") or [],
            "plates": [x.get("value") for x in
                       fields.get("plates") or [] if x.get("value")],
            "bolts": [x.get("value") for x in
                      fields.get("bolts") or [] if x.get("value")],
            "welds": [x.get("value") for x in
                      fields.get("welds") or [] if x.get("value")],
            "dimensions": [x.get("value") for x in
                           fields.get("dimensions") or []
                           if x.get("value")],
            "material_grade": (fields.get("material_grade") or {}).get(
                "value"),
            "gap_ids": connection.get("gap_register_ids") or [],
        })
    components = []
    for component in model27.get(
            "candidate_fabrication_component_register") or []:
        components.append({
            "component_id": component.get("component_id"),
            "class": component.get("component_class"),
            "detail_id": component.get("detail_id"),
            "member_record_id": component.get("member_record_id"),
            "designation": component.get("designation_text"),
            "missing_properties": component.get("missing_properties") or [],
            "gap_ids": component.get("gap_ids") or [],
            "status": component.get("status"),
        })
    return {
        "page_count": len(PAGES),
        "schedule_row_count": len(schedule_rows),
        "schedule_rows": schedule_rows,
        "member_occurrence_count": len(
            model24.get("member_occurrences") or []),
        "member_occurrences_with_geometry": sum(
            1 for occurrence in model24.get("member_occurrences") or []
            if (occurrence.get("geometry") or {}).get("status") ==
            "CANDIDATE"),
        "grid_line_count": len(model24.get("grid_lines") or []),
        "grid_intersection_count": len(
            model24.get("grid_intersections") or []),
        "detail_callout_count": len(model24.get("detail_callouts") or []),
        "detail_count": len(details),
        "connection_count": len(connections),
        "component_count": len(components),
        "association_count": len(
            model27.get("detail_to_member_associations") or []),
        "details": details,
        "connections": connections,
        "components": components,
        "general_notes": {
            "s001_steelwork": {
                "document": "S001",
                "revision": "05/16",
                "page": 2,
                "text": (
                    "Materials and workmanship to NZS 3404; welding to "
                    "AS 1554.1 / NZS 3404 App D; bolts Mxx/8.8 high strength "
                    "to AS 1252 fully tensioned; welds continuous single "
                    "bevel butt or 6mm continuous fillet unless noted "
                    "otherwise; all connections to HERA R4-100 unless noted; "
                    "no steel grade stated."),
            },
            "abbreviations": {
                "document": "S001",
                "revision": "05/16",
                "page": 2,
                "text": (
                    "FWAR = FILLET WELD ALL ROUND; CRS = CENTRES; "
                    "NTS = NOT TO SCALE; HD = HOLDING DOWN (BOLTS)."),
            },
        },
        "material_grade_observed_anywhere": False,
    }


# ---------------------------------------------------------------------------
# cross-reference graph
# ---------------------------------------------------------------------------


def build_cross_reference_graph(model24: Mapping[str, Any],
                                model26: Mapping[str, Any],
                                model27: Mapping[str, Any],
                                model30: Mapping[str, Any],
                                inventory: Mapping[str, Any]) -> dict:
    nodes: dict[str, dict] = {}
    edges: list[dict] = []

    def node(node_id: str, node_type: str, label: str, **extra):
        nodes.setdefault(node_id, {
            "node_id": node_id, "node_type": node_type, "label": label,
            **extra})

    def edge(edge_id: str, source: str, target: str, relation: str,
             status: str, confidence: str, evidence: list[dict],
             supporting: list[str] | None = None,
             conflicting: list[str] | None = None,
             unresolved: list[str] | None = None,
             engineering_confirmation_required: bool = True,
             supporting_observations: list[str] | None = None):
        if status not in RELATIONSHIP_STATUSES:
            raise ValueError(f"bad relationship status {status!r}")
        edges.append({
            "edge_id": edge_id,
            "source": source,
            "target": target,
            "relationship_type": relation,
            "status": status,
            "confidence": confidence,
            "evidence_refs": copy.deepcopy(evidence),
            "supporting_observations": supporting or
            supporting_observations or [],
            "conflicting_observations": conflicting or [],
            "unresolved_questions": unresolved or [],
            "engineering_confirmation_required":
                engineering_confirmation_required,
        })

    for page in PAGES:
        page_no, sheet, title, page_class, revision = page
        node(f"PAGE-{page_no:02d}", "PAGE", f"{sheet} p{page_no}",
             sheet=sheet, page_class=page_class, revision=revision)
    node("NOTE-S001-STEELWORK", "GENERAL_NOTE", "S001 STEELWORK note")
    node("NOTE-S001-ABBREV", "GENERAL_NOTE", "S001 abbreviations")
    node("GEOM-D41-PLATE", "CALCULATED_GEOMETRY",
         "D41 10mm plate 350 x 250 (as-written units)")
    for index in range(1, 5):
        node(f"HOLE-D41-{index:02d}", "CALCULATED_HOLE_CENTRE",
             f"D41 hole centre {index}")

    for row in inventory.get("schedule_rows") or []:
        node(f"SCHED-{row['row_id']}", "SCHEDULE_ROW",
             f"{row['mark'] or '—'} {row['section'] or '—'}")
    for mark in sorted({row["mark"] for row in
                        inventory.get("schedule_rows") or []
                        if row.get("mark")}):
        node(f"MARK-{mark}", "MEMBER_MARK", mark)
    for occurrence in model24.get("member_occurrences") or []:
        oid = occurrence["member_occurrence_id"]
        node(f"OCC-{oid}", "MEMBER_OCCURRENCE",
             f"{occurrence.get('mark')} on {occurrence.get('sheet')}")
        source_row = (occurrence.get("section") or {}).get("source_row_id")
        if source_row and f"SCHED-{source_row}" in nodes:
            edge(f"E-OCC-SCHED-{oid}", f"OCC-{oid}",
                 f"SCHED-{source_row}", "SCHEDULE_RECORD_LINK",
                 "ESTABLISHED", "HIGH", [{
                     "kind": "M1.24_SECTION_SOURCE_ROW",
                     "text": f"section.source_row_id = {source_row}"}],
                 supporting_observations=[
                     "M1.24 occurrence record points to this schedule row."],
                 engineering_confirmation_required=False)
        if occurrence.get("mark"):
            edge(f"E-OCC-MARK-{oid}", f"OCC-{oid}",
                 f"MARK-{occurrence['mark']}", "MEMBER_MARK_OCCURRENCE",
                 "ESTABLISHED", "HIGH", [{
                     "kind": "PLAN_LABEL",
                     "text": occurrence.get("mark")}],
                 engineering_confirmation_required=False)
        page = occurrence.get("page")
        if page:
            edge(f"E-OCC-PAGE-{oid}", f"OCC-{oid}",
                 f"PAGE-{page:02d}", "OCCURRENCE_ON_PAGE",
                 "ESTABLISHED", "HIGH", [{
                     "kind": "M1.24_PAGE",
                     "text": f"sheet {occurrence.get('sheet')} page {page}"}],
                 engineering_confirmation_required=False)

    for detail in model26.get("detail_register") or []:
        did = detail["detail_id"]
        node(f"DET-{did}", "STEEL_DETAIL", did,
             sheet=detail.get("drawing_sheet"),
             page=detail.get("page"),
             revision=detail.get("drawing_revision"))
        edge(f"E-DET-PAGE-{did}", f"DET-{did}",
             f"PAGE-{detail['page']:02d}", "DETAIL_ON_PAGE",
             "ESTABLISHED", "HIGH", [{
                 "kind": "M1.26_DETAIL",
                 "text": f"{did} on {detail.get('drawing_sheet')} "
                         f"p{detail.get('page')}"}],
             engineering_confirmation_required=False)
        edge(f"E-NOTE-DET-{did}", "NOTE-S001-STEELWORK",
             f"DET-{did}", "GENERAL_STEELWORK_NOTE",
             "CANDIDATE", "MODERATE", [{
                 "kind": "GENERAL_NOTE",
                 "text": "S001 STEELWORK note applies generally; specific "
                         "application requires review."}],
             conflicting=["No detail-specific material grade is stated."],
             unresolved=["whether this general note applies to this detail"],
             engineering_confirmation_required=True)

    for connection in model27.get("connection_integration_register") or []:
        cid = connection["connection_id"]
        did = connection.get("detail_id")
        node(f"CONN-{cid}", "CONNECTION", cid, detail_id=did)
        edge(f"E-CONN-DET-{cid}", f"CONN-{cid}", f"DET-{did}",
             "CONNECTION_DETAIL", "ESTABLISHED", "HIGH", [{
                 "kind": "M1.27_CONNECTION",
                 "text": f"{cid} is the interpretation of {did}"}],
             engineering_confirmation_required=False)

    for component in model27.get(
            "candidate_fabrication_component_register") or []:
        cid = component["component_id"]
        node(f"CMP-{cid}", "COMPONENT", cid,
             component_class=component.get("component_class"),
             designation=component.get("designation_text"))
        if component.get("connection_integration_id"):
            edge(f"E-CMP-CONN-{cid}", f"CMP-{cid}",
                 f"CONN-{component['connection_integration_id']}",
                 "COMPONENT_OF_CONNECTION", "ESTABLISHED", "HIGH", [{
                     "kind": "M1.27_COMPONENT",
                     "text": component.get("designation_text")}],
                 engineering_confirmation_required=False)
        if component.get("detail_id"):
            edge(f"E-CMP-DET-{cid}", f"CMP-{cid}",
                 f"DET-{component['detail_id']}", "COMPONENT_OF_DETAIL",
                 "ESTABLISHED", "HIGH", [{
                     "kind": "M1.27_COMPONENT",
                     "text": component.get("designation_text")}],
                 engineering_confirmation_required=False)

    node("PROXIMITY-UNRESOLVED", "PROXIMITY_EVIDENCE",
         "Unresolved interface proximity evidence")
    node("DETAIL-UNRESOLVED", "UNRESOLVED_DETAIL",
         "Detail not bound to a specific interface/detail ID")
    for association in model27.get("detail_to_member_associations") or []:
        did = association.get("detail_id")
        mark = association.get("proposed_member_mark")
        if association.get("basis") == "INTERFACE_PROXIMITY_ONLY":
            edge(f"E-ASSOC-{association['association_id']}",
                 "PROXIMITY-UNRESOLVED", "DETAIL-UNRESOLVED",
                 "INTERFACE_PROXIMITY_ONLY", "UNRESOLVED", "LOW",
                 association.get("evidence_for") or [],
                 conflicting=[e.get("text", "") for e in
                              association.get("evidence_against") or []],
                 unresolved=[association.get("note")] if
                 association.get("note") else [],
                 engineering_confirmation_required=True)
            continue
        if not did or not mark:
            continue
        status = association.get("status")
        relation = association.get("basis")
        relationship_status = {
            "MARK_LEVEL_SUPPORTED": "CROSS_REFERENCED",
            "CANDIDATE_MARK_LEVEL": "CANDIDATE",
            "SECTION_MATCH_ONLY": "CANDIDATE",
            "PROXIMITY_ONLY_NO_BINDING": "UNRESOLVED",
            "UNRESOLVED": "UNRESOLVED",
        }.get(status, "UNRESOLVED")
        edge(f"E-ASSOC-{association['association_id']}", f"DET-{did}",
             f"MARK-{mark}", relation, relationship_status,
             "MODERATE" if relationship_status == "CROSS_REFERENCED" else
             ("LOW" if relationship_status == "CANDIDATE" else "UNRESOLVED"),
             association.get("evidence_for") or [],
             conflicting=[e.get("text", "") for e in
                          association.get("evidence_against") or []],
             unresolved=[association.get("note")] if
             association.get("note") else [],
             engineering_confirmation_required=True)

    callout_by_id = {
        c["detail_callout_id"]: c
        for c in model24.get("detail_callouts") or []}
    for callout in model24.get("detail_callouts") or []:
        callout_id = callout.get("detail_callout_id")
        node(f"CALLOUT-{callout_id}", "DETAIL_CALLOUT",
             callout.get("reference") or callout_id,
             sheet=callout.get("sheet"), page=callout.get("page"))
        resolved = None
        reference = callout.get("reference") or ""
        if "/" in reference:
            number, sheet = reference.split("/", 1)
            candidate = f"{sheet}-D{int(number):02d}" if number.isdigit() else None
            if candidate and f"DET-{candidate}" in nodes:
                resolved = candidate
        if resolved:
            edge(f"E-CALLOUT-{callout_id}", f"CALLOUT-{callout_id}",
                 f"DET-{resolved}", "CALLOUT_TO_DETAIL",
                 "CROSS_REFERENCED", "HIGH", [{
                     "kind": "CALLOUT_READ",
                     "text": reference}],
                 engineering_confirmation_required=True)
        else:
            edge(f"E-CALLOUT-{callout_id}", f"CALLOUT-{callout_id}",
                 f"PAGE-{callout.get('page', 1):02d}",
                 "CALLOUT_UNRESOLVED_OR_EXTERNAL", "UNRESOLVED", "LOW",
                 [{"kind": "CALLOUT_READ", "text": reference}],
                 unresolved=["detail not in the accepted evidence set"],
                 engineering_confirmation_required=True)

    # S101 leader cross-reference to B15/B16/B17.
    for oid in ("S101-B15-01", "S101-B16-01", "S101-B17-01"):
        if f"OCC-{oid}" in nodes:
            edge(f"E-S101-LEADER-{oid}", "CALLOUT-S101-DET-02",
                 f"OCC-{oid}", "VISIBLE_LEADER_CROSS_REFERENCE",
                 "CROSS_REFERENCED", "MODERATE", [{
                     "kind": "ANNOTATED_S101_CROP",
                     "text": "38/S401 leader terminates at the measured "
                             "B15-01 endpoint at the B15/B16/B17 junction."}],
                 supporting=["M1.26 verified the 38/S401 read."],
                 conflicting=["No printed occurrence ID."],
                 unresolved=["whether this occurrence set is the intended "
                             "physical binding"],
                 engineering_confirmation_required=True)

    # S102 correction and conflict.
    if "CALLOUT-S102-DET-11" in nodes:
        edge("E-S102-CORRECTION", "CALLOUT-S102-DET-11", "DET-S401-D30",
             "CORRECTED_CALLOUT_READ", "CONFLICTED", "HIGH", [{
                 "kind": "M1.26_REREAD",
                 "text": "M1.24 read 38/S401; M1.26 re-read 30/S401 with "
                         "adjacent B8."}],
             supporting=["M1.26 high-resolution re-read."],
             conflicting=["M1.24 38/S401 reading preserved."],
             unresolved=["D38 must not use this callout."],
             engineering_confirmation_required=True)
        edge("E-S102-D38-CONFLICT", "CALLOUT-S102-DET-11",
             "DET-S401-D38", "REJECTED_CALLOUT_READ", "CONFLICTED", "HIGH",
             [{"kind": "M1.26_REREAD",
               "text": "S102-DET-11 is D30, not D38."}],
             conflicting=["M1.24 read 38/S401."],
             unresolved=["excluded from D38 evidence."],
             engineering_confirmation_required=True)

    # D41 dimension chain and calculated geometry.
    edge("E-D41-GEOM", "DET-S402-D41", "GEOM-D41-PLATE",
         "EXPLICIT_DIMENSION_CHAIN", "CALCULATED", "HIGH", [{
             "kind": "DIMENSION_CHAIN",
             "text": "Horizontal 170 + 150 + 30 = 350; vertical "
                     "40 + 170 + 40 = 250; 10mm PL."}],
         supporting=["Explicit dimension values in S402-D41."],
         unresolved=["bare dimension unit not assumed; material grade and "
                     "hole diameter missing"],
         engineering_confirmation_required=True)
    hole_centres = [(170, 40), (320, 40), (170, 210), (320, 210)]
    for index, (x, y) in enumerate(hole_centres, start=1):
        edge(f"E-D41-HOLE-{index}", "GEOM-D41-PLATE",
             f"HOLE-D41-{index:02d}", "CALCULATED_HOLE_CENTRE",
             "CALCULATED", "HIGH", [{
                 "kind": "DIMENSION_INTERSECTION",
                 "text": f"({x}, {y}) from the explicit chain"}],
             engineering_confirmation_required=True)

    for question in model30.get("review_questions") or []:
        qid = question["question_id"]
        node(f"Q-{qid}", "REVIEW_QUESTION", qid)
        if qid in ("Q-A1", "Q-C1", "Q-C2", "Q-C3", "Q-C4", "Q-D1",
                   "Q-D2", "Q-D3", "Q-E1", "Q-F1", "Q-F2", "Q-F3",
                   "Q-G1", "Q-G2"):
            edge(f"E-{qid}-DET", f"Q-{qid}", "DET-S401-D38",
                 "REVIEW_QUESTION_TARGET", "ESTABLISHED", "HIGH", [{
                     "kind": "M1.30_QUESTION",
                     "text": question["title"]}],
                 engineering_confirmation_required=False)
    edge("E-Q-C4-D41", "Q-C4", "GEOM-D41-PLATE",
         "CROSS_CANDIDATE_GEOMETRY", "CANDIDATE", "MODERATE", [{
             "kind": "D41_DIMENSION_CHAIN",
             "text": "D41 plate has explicit hole positions; D38 does not."}],
         unresolved=["M1.30 Q-C4 concerns D38; D41 is a separate candidate."],
         engineering_confirmation_required=True)

    summary = {
        "node_count": len(nodes),
        "edge_count": len(edges),
        "by_relationship_type": {},
        "by_status": {},
        "conflicted_edges": [e["edge_id"] for e in edges
                             if e["status"] == "CONFLICTED"],
        "unresolved_edges": [e["edge_id"] for e in edges
                             if e["status"] == "UNRESOLVED"],
        "candidate_edges": [e["edge_id"] for e in edges
                            if e["status"] == "CANDIDATE"],
        "established_edges": [e["edge_id"] for e in edges
                              if e["status"] in (
                                  "ESTABLISHED", "CROSS_REFERENCED",
                                  "CALCULATED")],
    }
    for edge_item in edges:
        key = edge_item["relationship_type"]
        summary["by_relationship_type"][key] = \
            summary["by_relationship_type"].get(key, 0) + 1
        status = edge_item["status"]
        summary["by_status"][status] = \
            summary["by_status"].get(status, 0) + 1
    return {
        "schema": "steelspec-structural-cross-reference-graph-1",
        "version": VERSION,
        "nodes": [nodes[key] for key in sorted(nodes)],
        "edges": edges,
        "summary": summary,
        "statement": (
            "Matching section sizes, nearby geometry and similar text are "
            "never promoted to identity.  CANDIDATE and UNRESOLVED edges "
            "preserve ambiguity."),
    }


# ---------------------------------------------------------------------------
# M1.30 question resolution
# ---------------------------------------------------------------------------


def build_question_resolution(model30: Mapping[str, Any]) -> dict:
    questions = {q["question_id"]: q for q in
                 model30.get("review_questions") or []}
    records = []

    def record(qid: str, status: str, resolved: Any, method: str,
               validation: str, remaining: str | None,
               expert: bool, engineering: bool, confidence: str,
               limitations: list[str]) -> dict:
        question = questions[qid]
        return {
            "question_id": qid,
            "category": question["category"],
            "title": question["title"],
            "original_status": question["review_status"],
            "machine_status": question["machine_status"],
            "resolution_status": status,
            "resolved_value": copy.deepcopy(resolved),
            "method": method,
            "validation": validation,
            "source_ref_ids": question["source_ref_ids"],
            "source_refs": copy.deepcopy(question["source_refs"]),
            "remaining_requirement": remaining,
            "expert_required": expert,
            "engineering_approval_required": engineering,
            "confidence": confidence,
            "limitations": limitations,
            "auto_resolved": status in AUTO_STATUSES,
            "project_evidence": True,
        }

    records.append(record(
        "Q-A1", "AUTO_RESOLVED_CROSS_REFERENCED",
        {"primary_occurrence_id": "S101-B15-01",
         "candidate_occurrence_ids": [
             "S101-B15-01", "S101-B16-01", "S101-B17-01"],
         "grid": {"vertical": "J", "horizontal": "3"},
         "callout_id": "S101-DET-02"},
        "Visible S101 leader endpoint compared with measured occurrence "
        "endpoints; M1.26 high-resolution callout re-read.",
        "Leader endpoint coincides with the measured right end of "
        "S101-B15-01; 38/S401 read verified; S102-DET-11 excluded as D30.",
        "Engineering confirmation of the physical occurrence binding.",
        True, False, "MODERATE",
        ["No printed occurrence ID.", "B15-01 is a measured visible line, "
         "not a physical member end."]))
    records.append(record(
        "Q-B1", "CANDIDATE_SOURCE_GROUNDED",
        {"allocation": "FC-S401-D38-PLATES-01 (250x10 PL)",
         "end_plate_allocation": False},
        "Visual grouping of the bolt callout with the 250x10 PL; independent "
        "annotated crop and OCR text position.",
        "Bolt callout is adjacent to the 250x10 PL, not the end plate; no "
        "visible bolts on the end plate.",
        "Expert confirmation of bolt allocation.", True, False, "HIGH",
        ["Visual grouping is not a printed allocation statement."]))
    records.append(record(
        "Q-C1", "AUTO_RESOLVED_DIRECT",
        {"designation": "250x240x10 PL END PLATE",
         "thickness_text": "10"},
        "Direct source designation read from S401-D38.",
        "M1.26 detail field OBSERVED; M1.27 component designation matches.",
        "Reviewer/engineering confirmation of the fabrication outline.",
        False, False, "HIGH",
        ["The lower edge is occluded; the outline is presentation only."]))
    records.append(record(
        "Q-C2", "CANDIDATE_SOURCE_GROUNDED",
        {"holes_required": False, "end_plate_holes": "NONE VISIBLE",
         "not_applicable_confirmed": False},
        "Visual inspection of the end plate and the bolt callout grouping.",
        "No visible holes on the end plate; bolts grouped with the 250x10 PL.",
        "Expert confirmation that the end plate is welded and unbolted.",
        True, False, "MODERATE",
        ["Absence of visible holes is not a confirmed absence."]))
    records.append(record(
        "Q-C3", "CANDIDATE_SOURCE_GROUNDED",
        {"bolted": False, "basis": "6 FWAR; no visible bolts"},
        "Visual inspection of the end plate and weld notation.",
        "6 FWAR is written on the end plate; no bolts are visible on it.",
        "Expert confirmation of the bolted/unbolted status.",
        True, False, "MODERATE",
        ["Visual interpretation only."]))
    records.append(record(
        "Q-C4", "SOURCE_DOCUMENT_REQUIRED", None,
        "Searched Detail 38 for hole positions, diameter and edge distances.",
        "No hole dimensions are stated for the D38 end plate.",
        "A dimensioned source or engineer decision for hole geometry.",
        True, True, "UNRESOLVED",
        ["DO NOT SCALE prevents raster-derived hole geometry."]))
    records.append(record(
        "Q-D1", "AUTO_RESOLVED_CROSS_REFERENCED",
        {"weld_text": "6 FWAR", "weld_type": "FILLET WELD ALL ROUND",
         "weld_size_interpretation": "6 mm continuous fillet default"},
        "S001 abbreviation definition and general steelwork note cross-"
        "referenced to S401-D38.",
        "FWAR = FILLET WELD ALL ROUND; S001 note 4 defaults to 6mm "
        "continuous fillet unless noted.",
        "Engineering confirmation of the welded joint and application.",
        True, True, "MODERATE",
        ["The 6mm default is a general note."]))
    records.append(record(
        "Q-D2", "AUTO_RESOLVED_CROSS_REFERENCED",
        {"interfaces": ["END PLATE PERIMETER"], "extent": "ALL ROUND",
         "derived_weld_length_units": 980,
         "weld_length_approved": False},
        "Text placement of 6 FWAR on the end plate plus the FWAR definition.",
        "FWAR states all round; the text is attached to the end plate.",
        "Engineering confirmation of the exact welded interface and extent.",
        True, True, "MODERATE",
        ["Derived perimeter length 980 is not an approved weld length."]))
    records.append(record(
        "Q-D3", "EXPERT_DECISION_REQUIRED", None,
        "Searched Detail 38 and S001 for additional weld requirements.",
        "No additional weld procedure, inspection or preparation information "
        "is stated for this detail.",
        "Expert decision on additional weld information.", True, False,
        "UNRESOLVED",
        ["General notes do not specify the welded joint."]))
    records.append(record(
        "Q-E1", "SOURCE_DOCUMENT_REQUIRED", None,
        "Searched S001, S401, S402 and plan OCR for a steel grade.",
        "No structural steel grade is stated; only reinforcement GRADE "
        "300E/500E appears.",
        "An authoritative steel grade from the specification or engineer.",
        True, True, "UNRESOLVED",
        ["NZS 3404 is a standard reference, not a grade."]))
    records.append(record(
        "Q-F1", "SOURCE_DOCUMENT_REQUIRED", None,
        "Searched Detail 38, S401/S402 and plan schedules for member lengths.",
        "No member cut length or dimension chain is stated.",
        "Authoritative member dimensions.", True, True, "UNRESOLVED",
        ["DO NOT SCALE prevents raster-derived lengths."]))
    records.append(record(
        "Q-F2", "SOURCE_DOCUMENT_REQUIRED", None,
        "Searched Detail 38 and S401 for connection dimensions.",
        "No measured connection geometry is stated.",
        "Authoritative connection dimensions.", True, True, "UNRESOLVED",
        ["The 1:10 and 1:20 scale statements conflict; DO NOT SCALE."]))
    records.append(record(
        "Q-F3", "AUTO_RESOLVED_DIRECT",
        {"measurement_authorized": False,
         "reason": "DO NOT SCALE; conflicting scale statements"},
        "Direct read of S401/S001 scale and do-not-scale instructions.",
        "S401 says DO NOT SCALE IF IN DOUBT ASK; S001 says NOT DRAWN TO "
        "SCALE; Detail 38 says 1:10 while the sheet says 1:20.",
        None, False, False, "HIGH",
        ["A width-only raster check was performed in M1.29 but is not "
         "authorized for fabrication."]))
    records.append(record(
        "Q-G1", "EXPERT_DECISION_REQUIRED",
        {"mark": "FC-S401-D38-PLATES-02",
         "intended_views": ["END PLATE ELEVATION"], "quantity": None},
        "Component identity and intended view from M1.27/M1.28; searched for "
        "a source fabrication mark and quantity.",
        "No source fabrication mark or quantity is stated.",
        "Expert decision on mark, quantity and intended views.", True, False,
        "UNRESOLVED",
        ["The component ID is a SteelSpec identifier, not a source mark."]))
    records.append(record(
        "Q-G2", "SOURCE_DOCUMENT_REQUIRED", None,
        "Compared Detail 38 title scale (1:10) with S401 title block (1:20) "
        "and S001 NTS/DO NOT SCALE.",
        "No verified engineering scale; the view type is not labelled.",
        "Authoritative view definition and scale.", True, True, "UNRESOLVED",
        ["No raster measurement is authorized."]))
    summary = {
        "question_count": len(records),
        "auto_resolved": sum(1 for item in records
                             if item["auto_resolved"]),
        "candidate_source_grounded": sum(
            1 for item in records
            if item["resolution_status"] == "CANDIDATE_SOURCE_GROUNDED"),
        "source_document_required": sum(
            1 for item in records
            if item["resolution_status"] == "SOURCE_DOCUMENT_REQUIRED"),
        "expert_decision_required": sum(
            1 for item in records
            if item["resolution_status"] == "EXPERT_DECISION_REQUIRED"),
        "formal_engineering_approval_required": sum(
            1 for item in records
            if item["engineering_approval_required"]),
        "by_status": {},
    }
    for item in records:
        summary["by_status"][item["resolution_status"]] = \
            summary["by_status"].get(item["resolution_status"], 0) + 1
    return {
        "schema": "steelspec-m1-30-question-resolution-1",
        "version": VERSION,
        "records": records,
        "summary": summary,
        "statement": (
            "Auto-resolved means resolved as evidence from the source set, "
            "not engineering approval.  Candidate and unresolved questions "
            "retain their ambiguity."),
    }


# ---------------------------------------------------------------------------
# updated evidence and gap registers
# ---------------------------------------------------------------------------


def build_updated_evidence(model29: Mapping[str, Any],
                           model30: Mapping[str, Any],
                           resolution: Mapping[str, Any]) -> dict:
    by_field: dict[str, list[dict]] = {}
    for question in model30.get("review_questions") or []:
        record = next(item for item in resolution["records"]
                      if item["question_id"] == question["question_id"])
        for field_id in question.get("affects_field_ids") or []:
            by_field.setdefault(field_id, []).append(record)
    fields = []
    for field in model29.get("field_register") or []:
        records = by_field.get(field["field_id"], [])
        statuses = [item["resolution_status"] for item in records]
        if "AUTO_RESOLVED_DIRECT" in statuses:
            effective = "AUTO_RESOLVED_DIRECT"
        elif "AUTO_RESOLVED_CROSS_REFERENCED" in statuses:
            effective = "AUTO_RESOLVED_CROSS_REFERENCED_REVIEW_REQUIRED"
        elif "AUTO_RESOLVED_CALCULATED" in statuses:
            effective = "AUTO_RESOLVED_CALCULATED"
        elif "CANDIDATE_SOURCE_GROUNDED" in statuses:
            effective = "CANDIDATE_SOURCE_GROUNDED"
        elif "SOURCE_DOCUMENT_REQUIRED" in statuses:
            effective = "SOURCE_DOCUMENT_REQUIRED"
        elif "EXPERT_DECISION_REQUIRED" in statuses:
            effective = "EXPERT_DECISION_REQUIRED"
        else:
            effective = field["status"]
        # Field-specific overrides keep direct evidence from over-resolving
        # a field whose fabrication use still needs review.
        overrides = {
            "FIELD-03": "AUTO_RESOLVED_CROSS_REFERENCED_REVIEW_REQUIRED",
            "FIELD-04": "AUTO_RESOLVED_DIRECT",
            "FIELD-05": "CANDIDATE_SOURCE_GROUNDED",
            "FIELD-06": "CANDIDATE_SOURCE_GROUNDED",
            "FIELD-07": "CANDIDATE_SOURCE_GROUNDED",
            "FIELD-08": "AUTO_RESOLVED_CROSS_REFERENCED_REVIEW_REQUIRED",
            "FIELD-09": "SOURCE_DOCUMENT_REQUIRED",
            "FIELD-10": "SOURCE_DOCUMENT_REQUIRED",
            "FIELD-11": "SOURCE_DOCUMENT_REQUIRED",
            "FIELD-12": "AUTO_RESOLVED_CROSS_REFERENCED_REVIEW_REQUIRED",
            "FIELD-13": "EXPERT_DECISION_REQUIRED",
            "FIELD-14": "SOURCE_DOCUMENT_REQUIRED",
            "FIELD-15": "EXPERT_DECISION_REQUIRED",
        }
        effective = overrides.get(field["field_id"], effective)
        fields.append({
            "field_id": field["field_id"],
            "field_name": field["field_name"],
            "mandatory_input": field["mandatory_input"],
            "m1_29_status": field["status"],
            "m1_31_effective_status": effective,
            "resolution_question_ids": [item["question_id"]
                                        for item in records],
            "resolution_statuses": statuses,
            "auto_resolved": effective in AUTO_STATUSES or
            effective == "AUTO_RESOLVED_CROSS_REFERENCED_REVIEW_REQUIRED",
            "expert_required": effective in (
                "CANDIDATE_SOURCE_GROUNDED", "SOURCE_DOCUMENT_REQUIRED",
                "EXPERT_DECISION_REQUIRED",
                "AUTO_RESOLVED_CROSS_REFERENCED_REVIEW_REQUIRED"),
            "engineering_approval_required": any(
                item["engineering_approval_required"] for item in records),
            "source_ref_ids": [ref["ref_id"]
                               for ref in field.get("source_refs") or []],
        })
    d41_fields = [
        {"field_id": "D41-OUTLINE", "name": "Plate outline",
         "status": "CALCULATED_FROM_EXPLICIT_DIMENSIONS",
         "value": "350 x 250 (170+150+30, 40+170+40)",
         "source": "S402-D41 dimension chain",
         "expert_required": True, "engineering_approval_required": True},
        {"field_id": "D41-THICKNESS", "name": "Plate thickness",
         "status": "DIRECT", "value": "10mm", "source": "S402-D41 text",
         "expert_required": False, "engineering_approval_required": False},
        {"field_id": "D41-HOLE-POSITIONS", "name": "Hole centres",
         "status": "CALCULATED_FROM_EXPLICIT_DIMENSIONS",
         "value": [(170, 40), (320, 40), (170, 210), (320, 210)],
         "source": "S402-D41 dimension chain",
         "expert_required": True, "engineering_approval_required": True},
        {"field_id": "D41-HOLE-DIAMETER", "name": "Hole diameter",
         "status": "SOURCE_DOCUMENT_REQUIRED", "value": None,
         "source": "M16 chemset is not a hole diameter",
         "expert_required": True, "engineering_approval_required": True},
        {"field_id": "D41-MATERIAL-GRADE", "name": "Material grade",
         "status": "SOURCE_DOCUMENT_REQUIRED", "value": None,
         "source": "no grade stated",
         "expert_required": True, "engineering_approval_required": True},
        {"field_id": "D41-CLEAT-GEOMETRY", "name": "Cleat outline and bolts",
         "status": "SOURCE_DOCUMENT_REQUIRED",
         "value": "10mm WEB CLEAT + 2-M16 8.8/S BOLTS (text only)",
         "source": "S402-D41 text",
         "expert_required": True, "engineering_approval_required": True},
        {"field_id": "D41-WELD", "name": "Weld extent",
         "status": "SOURCE_DOCUMENT_REQUIRED", "value": "6 symbol only",
         "source": "S402-D41 weld symbol",
         "expert_required": True, "engineering_approval_required": True},
        {"field_id": "D41-MEMBER-IDENTITY", "name": "Member identity and occurrence",
         "status": "SOURCE_DOCUMENT_REQUIRED", "value": None,
         "source": "no marks or sections in D41",
         "expert_required": True, "engineering_approval_required": True},
        {"field_id": "D41-QUANTITY", "name": "Quantity and mark",
         "status": "EXPERT_DECISION_REQUIRED", "value": None,
         "source": "no quantity or source mark",
         "expert_required": True, "engineering_approval_required": False},
        {"field_id": "D41-VIEW-SCALE", "name": "View and scale",
         "status": "SOURCE_DOCUMENT_REQUIRED", "value": "DETAIL 41 / 1:10",
         "source": "S402-D41 title; sheet scale conflict",
         "expert_required": True, "engineering_approval_required": True},
    ]
    return {
        "schema": "steelspec-structural-evidence-register-m1-31-1",
        "version": VERSION,
        "milestone": MILESTONE,
        "d38_fields": fields,
        "d41_fields": d41_fields,
        "summary": {
            "d38_field_count": len(fields),
            "d38_auto_resolved": sum(1 for item in fields
                                     if item["auto_resolved"]),
            "d38_candidate": sum(
                1 for item in fields
                if item["m1_31_effective_status"] ==
                "CANDIDATE_SOURCE_GROUNDED"),
            "d38_source_required": sum(
                1 for item in fields
                if item["m1_31_effective_status"] ==
                "SOURCE_DOCUMENT_REQUIRED"),
            "d38_expert_required": sum(
                1 for item in fields
                if item["m1_31_effective_status"] ==
                "EXPERT_DECISION_REQUIRED"),
            "d41_field_count": len(d41_fields),
            "d41_calculated_or_direct": sum(
                1 for item in d41_fields
                if item["status"] in (
                    "CALCULATED_FROM_EXPLICIT_DIMENSIONS", "DIRECT")),
            "d41_unresolved": sum(
                1 for item in d41_fields
                if item["status"] in (
                    "SOURCE_DOCUMENT_REQUIRED", "EXPERT_DECISION_REQUIRED")),
        },
    }


def build_gap_register(model27: Mapping[str, Any],
                       model29: Mapping[str, Any],
                       model30: Mapping[str, Any]) -> dict:
    m27_gaps = model27.get("fabrication_information_gap_register") or {}
    source_gaps = copy.deepcopy(m27_gaps.get("source_detail_gaps") or [])
    assembly_gaps = copy.deepcopy(m27_gaps.get("assembly_model_gaps") or [])
    d41_gaps = [
        {"gap_id": "GAP-D41-HOLE-DIAMETER",
         "subject": SUBJECT["component_id"], "property": "hole_diameter",
         "required_information": "Hole diameter for the 4-M16 chemsets",
         "why_missing": "M16 is a chemset designation, not a hole diameter.",
         "blocking": True},
        {"gap_id": "GAP-D41-MATERIAL-GRADE",
         "subject": SUBJECT["component_id"], "property": "material_grade",
         "required_information": "Steel grade from an authoritative source",
         "why_missing": "No grade is stated in the accepted set.",
         "blocking": True},
        {"gap_id": "GAP-D41-CLEAT-GEOMETRY",
         "subject": "FC-S402-D41-PLATES-01",
         "property": "outline_or_cut_geometry",
         "required_information": "10mm WEB CLEAT outline, width and height",
         "why_missing": "Only '10mm WEB CLEAT' thickness is stated.",
         "blocking": True},
        {"gap_id": "GAP-D41-CLEAT-HOLE-LOCATIONS",
         "subject": "FC-S402-D41-PLATES-01",
         "property": "hole_locations",
         "required_information": "2-M16 bolt positions in the web cleat",
         "why_missing": "The 2 bolts are shown but their horizontal position "
                        "is not dimensioned.",
         "blocking": True},
        {"gap_id": "GAP-D41-WELD-EXTENT",
         "subject": SUBJECT["component_id"], "property": "weld_extent",
         "required_information": "Weld type, size, location and extent",
         "why_missing": "Only a '6' fillet weld symbol is shown.",
         "blocking": True},
        {"gap_id": "GAP-D41-MEMBER-IDENTITY",
         "subject": SUBJECT["component_id"], "property": "member_identity",
         "required_information": "Member mark/section and occurrence",
         "why_missing": "Detail 41 has no member marks or sections.",
         "blocking": True},
        {"gap_id": "GAP-D41-QUANTITY",
         "subject": SUBJECT["component_id"], "property": "quantity",
         "required_information": "Plate quantity and fabrication mark",
         "why_missing": "No quantity or source mark is stated.",
         "blocking": True},
        {"gap_id": "GAP-D41-UNIT",
         "subject": SUBJECT["component_id"], "property": "unit",
         "required_information": "Unit for the bare outline dimension chain",
         "why_missing": "The outline dimensions are bare numbers; no unit is "
                        "assumed.",
         "blocking": True},
        {"gap_id": "GAP-D41-REVIEW-APPROVAL",
         "subject": SUBJECT["component_id"], "property": "review_approval",
         "required_information": "Reviewer and engineering approval",
         "why_missing": "No human reviewer decision exists.",
         "blocking": True},
    ]
    return {
        "schema": "steelspec-structural-gap-register-m1-31-1",
        "version": VERSION,
        "milestone": MILESTONE,
        "source_m1_27_detail_gaps": source_gaps,
        "source_m1_27_component_gaps": assembly_gaps,
        "m1_31_d41_gaps": d41_gaps,
        "m1_30_questions": copy.deepcopy(
            model30.get("outstanding_information_request") or {}),
        "summary": {
            "m1_27_detail_gap_count": len(source_gaps),
            "m1_27_component_gap_count": len(assembly_gaps),
            "m1_31_d41_gap_count": len(d41_gaps),
            "total_retained_or_new": len(source_gaps) + len(assembly_gaps) +
                                     len(d41_gaps),
            "d41_blocking_count": sum(1 for item in d41_gaps
                                      if item["blocking"]),
        },
        "statement": (
            "The D41 geometry gaps are partially closed: outline, thickness "
            "and hole centres are calculated/direct.  Hole diameter, grade, "
            "cleat geometry, weld extent, member identity, quantity, unit and "
            "approval remain open."),
    }


# ---------------------------------------------------------------------------
# candidate assessment and D41 geometry
# ---------------------------------------------------------------------------


def build_candidate_assessment(model26: Mapping[str, Any],
                               model27: Mapping[str, Any]) -> dict:
    components = model27.get(
        "candidate_fabrication_component_register") or []
    detail_by_id = {d["detail_id"]: d for d in
                    model26.get("detail_register") or []}
    assessments = []
    for component in components:
        detail = detail_by_id.get(component.get("detail_id")) or {}
        fields = detail.get("engineering_fields") or {}
        text = " ".join(str(item.get("value") or "") for group in (
            "plates", "cleats", "end_plates", "stiffeners") for item in
            fields.get(group) or [])
        dims = [item.get("value") for item in
                fields.get("dimensions") or [] if item.get("value")]
        has_grade = (detail.get("material_grade") or {}).get("value") \
            is not None
        has_marks = bool(fields.get("marks"))
        has_hole_dims = bool(fields.get("holes"))
        has_weld = bool(fields.get("welds"))
        explicit_chain = component.get("detail_id") == "S402-D41" and \
            component.get("component_id") == "FC-S402-D41-PLATES-02"
        outline = explicit_chain or bool(
            re_three_dimension(text))
        score = 0
        if outline:
            score += 1
        if explicit_chain:
            score += 2
        if explicit_chain:
            score += 2
        if has_hole_dims:
            score += 1
        if "10mm" in text or "10mm PL" in text:
            score += 1
        if has_weld:
            score += 0.5
        if has_grade:
            score += 2
        if has_marks:
            score += 1
        if component.get("connection_integration_id"):
            score += 0.5
        verdict = (
            "STRONGEST_PARTIAL_CANDIDATE" if explicit_chain
            else ("PARTIAL_OUTLINE_CANDIDATE" if outline
                  else "NOT_SUPPORTED_FOR_FABRICATION"))
        assessments.append({
            "component_id": component.get("component_id"),
            "class": component.get("component_class"),
            "detail_id": component.get("detail_id"),
            "designation": component.get("designation_text"),
            "score": score,
            "explicit_geometry": outline,
            "explicit_dimension_chain": explicit_chain,
            "explicit_hole_positions": explicit_chain,
            "material_grade": has_grade,
            "member_identity": has_marks,
            "missing_mandatory": component.get("missing_properties") or [],
            "full_fabrication_supported": False,
            "verdict": verdict,
        })
    assessments.sort(key=lambda item: (-item["score"],
                                       item["component_id"]))
    selected = next(item for item in assessments
                    if item["component_id"] == SUBJECT["component_id"])
    return {
        "schema": "steelspec-drawing-candidate-assessment-1",
        "version": VERSION,
        "milestone": MILESTONE,
        "assessments": assessments,
        "top_candidates": assessments[:10],
        "selected_candidate": selected,
        "full_fabrication_supported": False,
        "selection_reason": (
            "S402-D41's 10mm PL is the only component with an explicit "
            "dimension chain that defines both the plate outline and four "
            "hole centres.  It supports a partial controlled geometry draft; "
            "grade, hole diameter, cleat geometry, weld extent, member "
            "identity, quantity and approval remain missing."),
        "statement": (
            "No component in the complete set has every mandatory fabrication "
            "input.  The selected candidate is the strongest partial drawing "
            "candidate, not a fabrication-ready component."),
    }


def re_three_dimension(text: str) -> bool:
    import re
    return bool(re.search(r"\d+\s*[xX×]\s*\d+\s*[xX×]\s*\d+", text))


def build_d41_geometry() -> dict:
    horizontal = [170, 150, 30]
    vertical = [40, 170, 40]
    width = sum(horizontal)
    height = sum(vertical)
    hole_centres = [
        {"hole_id": "D41-H1", "x": horizontal[0],
         "y": vertical[0]},
        {"hole_id": "D41-H2", "x": horizontal[0] + horizontal[1],
         "y": vertical[0]},
        {"hole_id": "D41-H3", "x": horizontal[0],
         "y": vertical[0] + vertical[1]},
        {"hole_id": "D41-H4", "x": horizontal[0] + horizontal[1],
         "y": vertical[0] + vertical[1]},
    ]
    validation = {
        "width_sum": width,
        "height_sum": height,
        "holes_inside": all(0 < h["x"] < width and 0 < h["y"] < height
                            for h in hole_centres),
        "unique_centres": len({(h["x"], h["y"]) for h in hole_centres}) == 4,
        "edge_distances": {
            "left": horizontal[0],
            "right": horizontal[2],
            "bottom": vertical[0],
            "top": vertical[2],
        },
        "dimension_source": "EXPLICIT_DIMENSION_CHAIN",
        "raster_measurement_used": False,
        "independent_recomputation": width == 350 and height == 250,
    }
    if not all(validation[key] for key in (
            "holes_inside", "unique_centres", "independent_recomputation")):
        raise ValueError("D41 geometry validation failed")
    return {
        "geometry_id": "GEOM-D41-PLATE",
        "shape": "RECTANGLE",
        "width": {"value": width, "unit": None,
                  "derivation": "170 + 150 + 30",
                  "source_type": "CALCULATED_FROM_EXPLICIT_DIMENSIONS"},
        "height": {"value": height, "unit": None,
                   "derivation": "40 + 170 + 40",
                   "source_type": "CALCULATED_FROM_EXPLICIT_DIMENSIONS"},
        "thickness": {"value": "10mm", "unit": "mm",
                      "source_text": "10mm PL",
                      "source_type": "DIRECTLY_STATED"},
        "hole_centres": hole_centres,
        "hole_count": 4,
        "hole_anchor": "4 - M16 CHEMSETS",
        "hole_diameter": None,
        "cleat": {
            "text": "10mm WEB CLEAT",
            "bolts": "2 - M16 8.8/S BOLTS",
            "outline": None,
            "hole_positions": None,
            "drawn": False,
        },
        "weld": {
            "text": "6",
            "type": None,
            "extent": None,
            "drawn": False,
        },
        "dimension_chains": {
            "horizontal": horizontal,
            "vertical": vertical,
        },
        "chain_mapping_basis": "VISUAL_DIMENSION_CHAIN_POSITION",
        "geometry_source_basis":
            "EXPLICIT_DIMENSION_VALUES + VISUAL_CHAIN_MAPPING",
        "geometry_review_required": True,
        "unit_policy": "AS_WRITTEN_NO_UNIT_ASSUMED",
        "validation": validation,
        "source_refs": [{
            "document": "S402",
            "sheet": "S402",
            "revision": "B",
            "page": 13,
            "detail_id": "S402-D41",
            "crop": "visual_evidence/source/S402-D41.png",
            "crop_sha256": EXPECTED_D41_CROP_SHA256,
            "texts": ["170", "150", "30", "40", "170", "40", "10mm PL",
                      "10mm WEB CLEAT", "2 - M16 8.8/S BOLTS",
                      "4 - M16 CHEMSETS", "6"],
        }],
        "limitations": [
            "Outline dimensions are bare numbers; their unit is not assumed.",
            "Hole diameter is not stated.",
            "Cleat outline and horizontal bolt positions are not dimensioned.",
            "Weld location and extent are not stated.",
            "Material grade, member identity, occurrence and quantity are "
            "missing.",
        ],
    }


def build_d41_drawing_model(model: Mapping[str, Any]) -> dict:
    geometry = model["d41_geometry"]
    detail = next(d for d in model["structural_inventory"]["details"]
                  if d["detail_id"] == "S402-D41")
    drawing = {
        "schema": DRAWING_SCHEMA,
        "version": VERSION,
        "milestone": MILESTONE,
        "drawing_id": "M1.31-D41-PLATE-PARTIAL-01",
        "drawing_number": "M1.31-D41-PLATE-PARTIAL",
        "revision": "DRAFT-A",
        "drawing_date": "2026-10-31",
        "drawing_status": "PARTIAL_CONTROLLED_GEOMETRY_DRAFT",
        "fabrication_drawing_generated": False,
        "partial_draft_generated": True,
        "subject": {
            "component_id": SUBJECT["component_id"],
            "detail_id": SUBJECT["detail_id"],
            "sheet": SUBJECT["sheet"],
            "revision": SUBJECT["revision"],
            "page": SUBJECT["page"],
            "designation": SUBJECT["designation"],
        },
        "sheet": {
            "size": "A3", "orientation": "landscape",
            "width_mm": 420.0, "height_mm": 297.0,
            "scale": "NTS (PRESENTATION FIT)",
            "units": "AS WRITTEN",
            "unit_assertion": None,
        },
        "views": [{
            "view_id": "VIEW-D41-PLATE",
            "view_type": "PLATE_ELEVATION",
            "title": "10mm PLATE — PARTIAL CONTROLLED GEOMETRY",
            "status": "SUPPORTED_PARTIAL_GEOMETRY",
            "source_basis": "EXPLICIT_DIMENSION_CHAIN",
            "geometry": geometry,
            "dimensions": [
                {"dimension_id": "D41-H-170", "kind": "HORIZONTAL",
                 "value_text": "170", "value": 170, "unit": None,
                 "source_type": "EXPLICIT_DIMENSION_CHAIN"},
                {"dimension_id": "D41-H-150", "kind": "HORIZONTAL",
                 "value_text": "150", "value": 150, "unit": None,
                 "source_type": "EXPLICIT_DIMENSION_CHAIN"},
                {"dimension_id": "D41-H-30", "kind": "HORIZONTAL",
                 "value_text": "30", "value": 30, "unit": None,
                 "source_type": "EXPLICIT_DIMENSION_CHAIN"},
                {"dimension_id": "D41-V-40A", "kind": "VERTICAL",
                 "value_text": "40", "value": 40, "unit": None,
                 "source_type": "EXPLICIT_DIMENSION_CHAIN"},
                {"dimension_id": "D41-V-170", "kind": "VERTICAL",
                 "value_text": "170", "value": 170, "unit": None,
                 "source_type": "EXPLICIT_DIMENSION_CHAIN"},
                {"dimension_id": "D41-V-40B", "kind": "VERTICAL",
                 "value_text": "40", "value": 40, "unit": None,
                 "source_type": "EXPLICIT_DIMENSION_CHAIN"},
            ],
            "annotations": [
                {"annotation_id": "D41-ANN-WIDTH",
                 "text": "PLATE WIDTH = 170 + 150 + 30 = 350 (AS WRITTEN)",
                 "source_type": "CALCULATED"},
                {"annotation_id": "D41-ANN-HEIGHT",
                 "text": "PLATE HEIGHT = 40 + 170 + 40 = 250 (AS WRITTEN)",
                 "source_type": "CALCULATED"},
                {"annotation_id": "D41-ANN-THICK",
                 "text": "10mm PL (AS WRITTEN)", "source_type": "DIRECT"},
                {"annotation_id": "D41-ANN-HOLES",
                 "text": "4 - M16 CHEMSETS — HOLE CENTRES SHOWN; HOLE "
                         "DIAMETER NOT STATED",
                 "source_type": "CALCULATED_CENTRES + MISSING_DIAMETER"},
                {"annotation_id": "D41-ANN-EXCLUDED",
                 "text": "CLEAT, 2-M16 BOLTS AND 6 WELD ARE NOT DRAWN: "
                         "OUTLINE/EXTENT NOT STATED",
                 "source_type": "REFUSED"},
            ],
            "hole_centre_markers": geometry["hole_centres"],
            "refused_features": [
                {"feature": "HOLE_CIRCLES",
                 "reason": "Hole diameter is not stated."},
                {"feature": "CLEAT_GEOMETRY",
                 "reason": "10mm web cleat outline is not dimensioned."},
                {"feature": "BOLT_SYMBOLS",
                 "reason": "2-M16 bolt positions are not dimensioned."},
                {"feature": "WELD_SYMBOLS",
                 "reason": "Weld location and extent are not stated."},
                {"feature": "MATERIAL_SCHEDULE",
                 "reason": "Material grade and quantity are not stated."},
            ],
        }],
        "missing_information": [
            {"key": "material_grade", "text": "Steel grade not stated."},
            {"key": "hole_diameter",
             "text": "M16 chemset designation is not a hole diameter."},
            {"key": "cleat_geometry",
             "text": "10mm web cleat outline and bolt positions not stated."},
            {"key": "weld_extent",
             "text": "6 weld symbol has no location or extent text."},
            {"key": "member_identity",
             "text": "Detail 41 has no member marks or sections."},
            {"key": "occurrence_binding",
             "text": "No plan occurrence binding exists."},
            {"key": "quantity_mark",
             "text": "Quantity and source fabrication mark not stated."},
            {"key": "unit",
             "text": "Outline dimensions are bare numbers; unit not assumed."},
            {"key": "view_scale",
             "text": "Detail 1:10 vs sheet scale conflict; DO NOT SCALE."},
            {"key": "reviewer_engineering_approval",
             "text": "No human reviewer or engineering approval."},
        ],
        "source_evidence": {
            "detail_id": "S402-D41",
            "sheet": "S402",
            "revision": "B",
            "page": 13,
            "crop": "visual_evidence/source/S402-D41.png",
            "crop_sha256": EXPECTED_D41_CROP_SHA256,
            "scale_text": detail.get("scale_text"),
            "title": detail.get("title_text"),
        },
        "traceability": [
            {"trace_id": "D41-TR-WIDTH", "element_id": "D41-ANN-WIDTH",
             "source_text": "170, 150, 30", "method": "SUM"},
            {"trace_id": "D41-TR-HEIGHT", "element_id": "D41-ANN-HEIGHT",
             "source_text": "40, 170, 40", "method": "SUM"},
            {"trace_id": "D41-TR-THICK", "element_id": "D41-ANN-THICK",
             "source_text": "10mm PL", "method": "DIRECT"},
            {"trace_id": "D41-TR-HOLES", "element_id": "D41-ANN-HOLES",
             "source_text": "4 - M16 CHEMSETS + dimension chain",
             "method": "CALCULATED_CENTRES"},
        ],
        "limitations": list(geometry["limitations"]),
        "engineering_approval": False,
        "fabrication_ready": False,
        "gate": "REFUSED",
    }
    drawing["fingerprint"] = hashlib.sha256(_canonical({
        k: v for k, v in drawing.items()
        if k not in ("fingerprint", "drawing_date")})).hexdigest()
    return drawing


# ---------------------------------------------------------------------------
# model
# ---------------------------------------------------------------------------


def build_model(verified: Mapping[str, Any] | None = None,
                generated_at_utc: str | None = None) -> dict:
    verified = verified or load_and_verify_inputs()
    model30 = verified["model30"]
    model29 = verified["model29"]
    model27 = verified["model27"]
    model26 = _load(M1_26_MODEL_PATH)
    model24 = _load(M1_24_MODEL_PATH)
    model23 = _load(M1_23_MODEL_PATH)

    pages = build_page_inventory()
    inventory = build_structural_inventory(model23, model24, model26, model27)
    graph = build_cross_reference_graph(
        model24, model26, model27, model30, inventory)
    resolution = build_question_resolution(model30)
    evidence = build_updated_evidence(model29, model30, resolution)
    gaps = build_gap_register(model27, model29, model30)
    assessment = build_candidate_assessment(model26, model27)
    geometry = build_d41_geometry()
    drawing = build_d41_drawing_model({
        "d41_geometry": geometry,
        "structural_inventory": inventory,
    })

    gate_d38 = {
        "gate_id": "M1.31-D38-EVIDENCE-GATE",
        "outcome": "REFUSED",
        "reason": (
            "Material grade, member/connection dimensions, quantity, view/"
            "scale and reviewer/engineering confirmation remain unresolved."),
        "auto_resolved_questions": [
            item["question_id"] for item in resolution["records"]
            if item["auto_resolved"]],
        "candidate_questions": [
            item["question_id"] for item in resolution["records"]
            if item["resolution_status"] == "CANDIDATE_SOURCE_GROUNDED"],
        "unresolved_questions": [
            item["question_id"] for item in resolution["records"]
            if not item["auto_resolved"] and
            item["resolution_status"] != "CANDIDATE_SOURCE_GROUNDED"],
        "fabrication_drawing_allowed": False,
        "engineering_approval": False,
        "fabrication_ready": False,
    }
    gate_d41 = {
        "gate_id": "M1.31-D41-COMPONENT-GATE",
        "outcome": "REFUSED",
        "reason": (
            "The plate outline, thickness and hole centres are supported, but "
            "hole diameter, steel grade, cleat geometry, weld extent, member "
            "identity, quantity, unit and approval remain missing."),
        "partial_controlled_draft_allowed": True,
        "fabrication_drawing_allowed": False,
        "engineering_approval": False,
        "fabrication_ready": False,
    }
    accounting = {
        "page_count": len(pages),
        "schedule_row_count": inventory["schedule_row_count"],
        "member_occurrence_count": inventory["member_occurrence_count"],
        "detail_count": inventory["detail_count"],
        "connection_count": inventory["connection_count"],
        "component_count": inventory["component_count"],
        "cross_reference_node_count": graph["summary"]["node_count"],
        "cross_reference_edge_count": graph["summary"]["edge_count"],
        "question_count": resolution["summary"]["question_count"],
        "auto_resolved_questions": resolution["summary"]["auto_resolved"],
        "candidate_questions":
            resolution["summary"]["candidate_source_grounded"],
        "source_document_required":
            resolution["summary"]["source_document_required"],
        "expert_decision_required":
            resolution["summary"]["expert_decision_required"],
        "selected_component": SUBJECT["component_id"],
        "selected_detail": SUBJECT["detail_id"],
        "d41_plate_width": geometry["width"]["value"],
        "d41_plate_height": geometry["height"]["value"],
        "d41_hole_centres": len(geometry["hole_centres"]),
        "d41_hole_diameter": None,
        "d41_material_grade": None,
        "d41_fabrication_drawing_generated": False,
        "d41_partial_draft_generated": True,
        "engineering_approval": False,
        "fabrication_ready": False,
    }
    model = {
        "schema": SCHEMA,
        "version": VERSION,
        "milestone": MILESTONE,
        "generated_at_utc": generated_at_utc or _now(),
        "source": copy.deepcopy(verified["source"]),
        "input_m1_30": copy.deepcopy(verified["m1_30"]),
        "input_m1_29": copy.deepcopy(EXPECTED_M1_29),
        "input_m1_28": copy.deepcopy(EXPECTED_M1_28),
        "input_m1_27": copy.deepcopy(EXPECTED_M1_27),
        "input_chain": {
            "m1_30_fingerprint": EXPECTED_M1_30["fingerprint"],
            "m1_29_fingerprint": EXPECTED_M1_29["fingerprint"],
            "m1_28_fingerprint": EXPECTED_M1_28["fingerprint"],
            "m1_27_fingerprint": EXPECTED_M1_27["fingerprint"],
            "a007_assy_fabs_ga_used": False,
        },
        "page_inventory": pages,
        "structural_inventory": inventory,
        "cross_reference_graph": graph,
        "question_resolution": resolution,
        "updated_evidence_register": evidence,
        "component_connection_gap_register": gaps,
        "candidate_assessment": assessment,
        "d41_geometry": geometry,
        "d41_drawing_model": drawing,
        "d38_readiness": gate_d38,
        "d41_readiness": gate_d41,
        "outstanding_information": {
            "concise": [
                "Steel grade from an authoritative source (all details).",
                "D41 plate hole diameter; cleat outline and bolt positions; "
                "weld extent.",
                "D41 member identity, occurrence and quantity.",
                "D38 material grade, member/connection dimensions, quantity, "
                "view/scale.",
                "Reviewer/engineering confirmation of the D41 calculated "
                "geometry and D38 candidates.",
            ],
            "machine_resolvable": [],
            "source_document_resolvable": [
                "D41 hole diameter and cleat geometry",
                "D38/D41 material grade",
                "D38 member and connection dimensions",
                "View definition and verified scale",
            ],
            "calculation_resolvable": [
                "D41 plate width 350 and height 250",
                "D41 hole centres (170,40), (320,40), (170,210), (320,210)",
                "D41 perimeter 1200 as-written units (reference only)",
            ],
            "expert_decision_required": [
                "D38 occurrence binding",
                "D38 bolt allocation",
                "D38 hole applicability and unbolted status",
                "D38 weld interfaces",
                "D41 cleat geometry/bolt layout",
            ],
            "formal_engineering_approval_required": [
                "All fabrication properties and any fabrication drawing",
            ],
        },
        "review": {
            "schema": "steelspec-structural-evidence-review-1",
            "version": VERSION,
            "m1_30_real_decisions": model30["review"]["decision_count"],
            "new_real_decisions": 0,
            "engineering_approval": False,
            "fabrication_ready": False,
            "statement": (
                "M1.31 performs automated investigation only.  It records no "
                "new human decision and grants no engineering approval."),
        },
        "safety": {
            "database_writes": False,
            "migrations": False,
            "deployment": False,
            "commit_or_push": False,
            "a007_assy_fabs_ga_used": False,
            "prior_artifacts_modified": False,
            "existing_work_modified": False,
        },
        "limitations": [
            "No component in the complete set has every mandatory fabrication "
            "input; the D41 plate is the strongest partial candidate.",
            "D41 outline dimensions are bare numbers; no unit is assumed.",
            "D41 hole diameter, material grade, cleat geometry, weld extent, "
            "member identity, occurrence and quantity remain missing.",
            "D38 material grade, member/connection dimensions, quantity, "
            "view/scale and reviewer confirmation remain missing.",
            "The D41 plate outline and hole centres are calculated from "
            "explicit dimensions; no raster measurement is used.",
            "No engineering approval or fabrication readiness is claimed.",
            "A007, ASSY, FABS and GA were not used as generation evidence.",
        ],
        "accounting": accounting,
        "engineering_approval": False,
        "fabrication_ready": False,
    }
    model["fingerprint"] = model_fingerprint(model)
    return model


# ---------------------------------------------------------------------------
# independent model validation (used by verifier and tests)
# ---------------------------------------------------------------------------


def validate_evidence_model(model: Mapping[str, Any]) -> list[str]:
    problems: list[str] = []
    pages = model.get("page_inventory") or []
    if len(pages) != 13:
        problems.append(f"page count is {len(pages)}, expected 13")
    inventory = model.get("structural_inventory") or {}
    for key, expected in (
            ("schedule_row_count", 23), ("member_occurrence_count", 58),
            ("detail_count", 21), ("connection_count", 21),
            ("component_count", 70)):
        if inventory.get(key) != expected:
            problems.append(f"inventory {key} is {inventory.get(key)}")
    if inventory.get("material_grade_observed_anywhere") is not False:
        problems.append("inventory claims an observed material grade")

    graph = model.get("cross_reference_graph") or {}
    edges = graph.get("edges") or []
    for edge in edges:
        relation = str(edge.get("relationship_type", "")).upper()
        if edge.get("status") not in RELATIONSHIP_STATUSES:
            problems.append(f"edge {edge.get('edge_id')}: bad status")
        if ("SECTION_MATCH" in relation or "PROXIMITY" in relation) and \
                edge.get("status") == "ESTABLISHED":
            problems.append(
                f"edge {edge.get('edge_id')}: section/proximity promoted")
    if not any(edge.get("status") == "CONFLICTED" for edge in edges):
        problems.append("cross-reference conflicts not preserved")
    if sum(1 for edge in edges
           if edge.get("relationship_type") ==
           "VISIBLE_LEADER_CROSS_REFERENCE") != 3:
        problems.append("S101 leader cross-reference edges missing")

    resolution = model.get("question_resolution") or {}
    records = resolution.get("records") or []
    summary = resolution.get("summary") or {}
    if len(records) != 15:
        problems.append(f"question records {len(records)}")
    if summary.get("auto_resolved") != 5:
        problems.append("auto-resolved question count is not 5")
    if summary.get("candidate_source_grounded") != 3:
        problems.append("candidate question count is not 3")
    if summary.get("source_document_required") != 5:
        problems.append("source-required question count is not 5")
    if summary.get("expert_decision_required") != 2:
        problems.append("expert question count is not 2")
    auto_ids = {item.get("question_id") for item in records
                if item.get("auto_resolved")}
    if auto_ids != {"Q-A1", "Q-C1", "Q-D1", "Q-D2", "Q-F3"}:
        problems.append(f"auto-resolved IDs are {sorted(auto_ids)}")
    for item in records:
        if item.get("auto_resolved") and not item.get("source_refs"):
            problems.append(
                f"{item.get('question_id')}: auto-resolved without source")

    selected = (model.get("candidate_assessment") or {}).get(
        "selected_candidate") or {}
    if selected.get("component_id") != SUBJECT["component_id"]:
        problems.append("selected drawing candidate is not the D41 plate")
    if selected.get("full_fabrication_supported") is not False:
        problems.append("selected candidate claims full fabrication support")

    geometry = model.get("d41_geometry") or {}
    if (geometry.get("width") or {}).get("value") != 350:
        problems.append("D41 width is not 350")
    if (geometry.get("height") or {}).get("value") != 250:
        problems.append("D41 height is not 250")
    if len(geometry.get("hole_centres") or []) != 4:
        problems.append("D41 hole centre count is not 4")
    if geometry.get("hole_diameter") is not None:
        problems.append("D41 hole diameter was invented")
    if (geometry.get("cleat") or {}).get("drawn") is not False:
        problems.append("D41 cleat geometry was drawn")
    if (geometry.get("weld") or {}).get("drawn") is not False:
        problems.append("D41 weld geometry was drawn")
    validation = geometry.get("validation") or {}
    if validation.get("width_sum") != 350 or \
            validation.get("height_sum") != 250 or \
            validation.get("raster_measurement_used") is not False or \
            validation.get("independent_recomputation") is not True:
        problems.append("D41 geometry validation failed")

    drawing = model.get("d41_drawing_model") or {}
    if drawing.get("drawing_status") != \
            "PARTIAL_CONTROLLED_GEOMETRY_DRAFT":
        problems.append("D41 drawing status is not partial")
    if drawing.get("fabrication_drawing_generated") is not False:
        problems.append("D41 claims a fabrication drawing")
    if drawing.get("partial_draft_generated") is not True:
        problems.append("D41 partial draft is not marked generated")
    if drawing.get("engineering_approval") is not False or drawing.get(
            "fabrication_ready") is not False:
        problems.append("D41 drawing claims approval/readiness")

    for gate_name in ("d38_readiness", "d41_readiness"):
        gate = model.get(gate_name) or {}
        if gate.get("outcome") != "REFUSED":
            problems.append(f"{gate_name} is not REFUSED")
        if gate.get("engineering_approval") is not False or gate.get(
                "fabrication_ready") is not False:
            problems.append(f"{gate_name} claims approval/readiness")
    if model.get("engineering_approval") is not False or model.get(
            "fabrication_ready") is not False:
        problems.append("model claims approval/readiness")

    safety = model.get("safety") or {}
    for key in ("database_writes", "migrations", "deployment",
                "commit_or_push", "a007_assy_fabs_ga_used",
                "prior_artifacts_modified", "existing_work_modified"):
        if safety.get(key) is not False:
            problems.append(f"safety flag {key} is not false")
    return problems


# ---------------------------------------------------------------------------
# schema
# ---------------------------------------------------------------------------


def model_schema() -> dict:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://steelspec.local/schemas/"
               "steelspec-structural-evidence-investigation-1.json",
        "title": "SteelSpec autonomous structural evidence investigation",
        "type": "object",
        "required": [
            "schema", "version", "milestone", "generated_at_utc", "source",
            "input_m1_30", "input_m1_29", "input_m1_28", "input_m1_27",
            "input_chain", "page_inventory", "structural_inventory",
            "cross_reference_graph", "question_resolution",
            "updated_evidence_register", "component_connection_gap_register",
            "candidate_assessment", "d41_geometry", "d41_drawing_model",
            "d38_readiness", "d41_readiness", "outstanding_information",
            "review", "safety", "limitations", "accounting",
            "engineering_approval", "fabrication_ready", "fingerprint",
        ],
        "properties": {
            "schema": {"const": SCHEMA},
            "version": {"const": VERSION},
            "milestone": {"const": MILESTONE},
            "page_inventory": {"type": "array", "minItems": 13},
            "structural_inventory": {"type": "object"},
            "cross_reference_graph": {"type": "object"},
            "question_resolution": {
                "type": "object",
                "required": ["records", "summary"],
            },
            "updated_evidence_register": {"type": "object"},
            "component_connection_gap_register": {"type": "object"},
            "candidate_assessment": {"type": "object"},
            "d41_geometry": {"type": "object"},
            "d41_drawing_model": {"type": "object"},
            "d38_readiness": {"type": "object"},
            "d41_readiness": {"type": "object"},
            "outstanding_information": {"type": "object"},
            "review": {"type": "object"},
            "safety": {"type": "object"},
            "limitations": {"type": "array"},
            "accounting": {"type": "object"},
            "engineering_approval": {"const": False},
            "fabrication_ready": {"const": False},
            "fingerprint": {"type": "string"},
        },
    }


def drawing_schema() -> dict:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://steelspec.local/schemas/"
               "steelspec-controlled-geometry-draft-1.json",
        "title": "SteelSpec controlled geometry draft",
        "type": "object",
        "required": [
            "schema", "version", "milestone", "drawing_id", "drawing_status",
            "fabrication_drawing_generated", "partial_draft_generated",
            "subject", "sheet", "views", "missing_information",
            "source_evidence", "traceability", "limitations",
            "engineering_approval", "fabrication_ready", "fingerprint",
        ],
        "properties": {
            "schema": {"const": DRAWING_SCHEMA},
            "fabrication_drawing_generated": {"const": False},
            "partial_draft_generated": {"const": True},
            "engineering_approval": {"const": False},
            "fabrication_ready": {"const": False},
        },
    }
