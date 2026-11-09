"""M1.28 — controlled fabrication drawing generation from accepted evidence.

This module is the evidence and gate layer.  It reads only the accepted M1.27
integrated assembly model and the accepted source identity; it never reads the
A007 fabrication drawing or any other generated drawing as input.

The central rule is simple: a fabrication drawing is generated only when every
mandatory fabrication input is explicitly supported and reviewable.  No
connection in M1.27 meets that gate.  The engine therefore:

* records an exact readiness assessment for every connection and component;
* refuses to emit a fabrication drawing;
* produces a bounded *presentation-only* partial draft for the strongest
  explicit plate designation (S401 Detail 38, end plate 250x240x10);
* marks every derived presentation element as such;
* refuses to draw holes, bolt symbols, weld symbols, member geometry, sections,
  material schedules or fabrication marks without their own explicit evidence.

A PDF is evidence that the renderer ran, not evidence of engineering
correctness.  Engineering approval and fabrication readiness are always false.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from app.cad_engine import structural_assembly_model as m127

SCHEMA = "steelspec-controlled-fabrication-drawing-1"
VERSION = "1.0.0"
MILESTONE = "M1.28"
DECISION_SCHEMA = "steelspec-controlled-drawing-decisions-1"
DECISION_VERSION = "1.0.0"

REPO = Path("/Users/chad/Downloads/steelspec-api")
SOURCE_PATH = Path(
    "/Users/chad/sarsfield-source/38958_60 Sarsfield Structural drawings.pdf")
M1_27_PATH = Path("/tmp/m1_27/structural_assembly_model.json")
M1_27_LEDGER_PATH = Path("/tmp/m1_27/review_decisions.json")
M1_27_SESSION_PATH = Path("/tmp/m1_27/review_session.json")
M1_27_D38_CROP = Path(
    "/tmp/m1_27/visual_evidence/details/S401-D38.png")
A007_SPEC_PATH = REPO / "app/cad_engine/a007_reproduction_spec.py"

EXPECTED_SOURCE_SHA256 = m127.EXPECTED_SOURCE_SHA256
EXPECTED_SOURCE_SIZE = m127.EXPECTED_SOURCE_SIZE
EXPECTED_PAGE_COUNT = m127.EXPECTED_PAGE_COUNT

EXPECTED_M1_27 = {
    "file": str(M1_27_PATH),
    "sha256":
        "7b2f1f06247ccabf8fb5420661cc4547b16b5353f71dfd6efa4aebd688db3df8",
    "fingerprint":
        "68d6434d1cb1e50767b24bfa6f15f220f724ad485b5e608e7e3188c8f167599c",
    "schema": "steelspec-structural-assembly-model-1",
}
EXPECTED_M1_27_LEDGER = {
    "sha256":
        "785147c3176e135a3336cb562033d2ade3f2bef521f692aa1e813fdec2af304d",
    "fingerprint":
        "0c4bd4fda5903420db489f5038d78a5a63fa8a7688dabb28c19023ca2b26885b",
    "decision_count": 0,
}
EXPECTED_D38_CROP_SHA256 = (
    "5ba6e0c73c7240d8376a07f3663c9e1b4361522736e0c10ff3f03f325bfb20dd")

EXPECTED_PRIOR_SHA256 = {
    **m127.EXPECTED_PRIOR_SHA256,
    "m1_27": EXPECTED_M1_27["sha256"],
    "m1_27_ledger": EXPECTED_M1_27_LEDGER["sha256"],
    "m1_27_session":
        "5536e8010074e6a1679cd1aa3bfcef9991a011097b9a79e4611e2611df1eeae7",
    "m1_27_module":
        "e9365a3985b1d32cd6550c0d169472fd7c54ec095478ba6cad44cf4e55ce84c7",
    "m1_27_verifier":
        "fb5004a3fdae5a54d4268a651592a707dfbf3d4dd3045db29e0fb2c629342aee",
    "m1_27_test":
        "d5a268d24ccde52ded220240ac94f3868732b3d81477fb459dda80771980758f",
}
PRIOR_PATHS = {
    **m127.PRIOR_PATHS,
    "m1_27": M1_27_PATH,
    "m1_27_ledger": M1_27_LEDGER_PATH,
    "m1_27_session": M1_27_SESSION_PATH,
    "m1_27_module":
        REPO / "app/cad_engine/structural_assembly_model.py",
    "m1_27_verifier":
        REPO / "app/cad_engine/structural_assembly_model_verifier.py",
    "m1_27_test":
        REPO / "tests/test_real_world_structural_assembly_model.py",
}

SUBJECT_COMPONENT_ID = "FC-S401-D38-PLATES-02"
SUBJECT_DETAIL_ID = "S401-D38"
SUBJECT_CONNECTION_ID = "CONN-018"
SUBJECT_CONNECTION_INTEGRATION_ID = "CI-018"
SUBJECT_ASSEMBLY_ID = "ASM-002"
SUBJECT_MARKS = ("B15", "B16", "B17")
DRAWING_ID = "M1.28-D38-PARTIAL-01"
DRAWING_NUMBER = "M1.28-D38-PARTIAL"
DRAWING_REVISION = "DRAFT-A"
DRAWING_DATE = "2026-10-31"

DRAWING_STATUS_REFUSED = (
    "REFUSED_INSUFFICIENT_EVIDENCE_FOR_FABRICATION_DRAWING")
DRAFT_STATUS_PARTIAL = "PARTIAL_PRESENTATION_DRAFT"
GATE_REFUSED = "REFUSED"
GATE_PARTIAL = "PARTIAL_PRESENTATION_ONLY"

SOURCE_TYPES = (
    "SOURCE_EXPLICIT_TEXT",
    "DERIVED_PRESENTATION_GEOMETRY",
    "REVIEWER_CONFIRMED_INFORMATION",
    "MISSING_INFORMATION",
)
VIEW_TYPES = (
    "PLATE_ELEVATION",
    "MEMBER_ELEVATION",
    "PLAN",
    "SIDE",
    "SECTION",
    "CONNECTION_DETAIL",
)
DRAWING_STATUSES = (
    DRAWING_STATUS_REFUSED,
    "FABRICATION_DRAWING_SUPPORTED",
)
DRAFT_STATUSES = (
    DRAFT_STATUS_PARTIAL,
    "NONE",
)
DECISION_VALUES = ("CONFIRM", "CORRECT", "REJECT", "DEFER", "UNRESOLVED")
DECISION_TYPES = (
    "DRAWING_DRAFT",
    "DRAWING_VIEW",
    "DRAWING_DIMENSION",
    "DRAWING_ANNOTATION",
    "DRAWING_PANEL",
    "DRAWING_GAP",
)
DECISION_STATUS_MAP = {
    "CONFIRM": "CONFIRMED",
    "CORRECT": "CORRECTED",
    "REJECT": "REJECTED",
    "DEFER": "DEFERRED",
    "UNRESOLVED": "UNRESOLVED",
}

MANDATORY_FABRICATION_INPUTS = (
    ("member_identity", "Member identities bound to the connection"),
    ("occurrence_binding", "Plan occurrence(s) bound to the connection"),
    ("component_identity", "Bounded component identity"),
    ("component_outline_geometry", "Component outline / cut geometry"),
    ("hole_positions_and_diameters", "Hole positions, diameters and edge "
                                     "distances"),
    ("bolt_component_association", "Bolt callout explicitly allocated to the "
                                   "component"),
    ("weld_locations_and_extents", "Weld locations and extents"),
    ("material_grade", "Steel material grade"),
    ("member_lengths_and_connection_geometry",
     "Member lengths and measured connection geometry"),
    ("view_definition_and_engineering_scale",
     "Defined view type and verified engineering scale"),
    ("quantity_and_fabrication_marks",
     "Component quantity and fabrication marks"),
    ("reviewer_confirmation", "Reviewer-confirmed fabrication information"),
)
MANDATORY_KEYS = tuple(key for key, _ in MANDATORY_FABRICATION_INPUTS)

STATUS_VOCABULARY = {
    "MACHINE_OBSERVATION": (
        "A value read from the accepted M1.23–M1.27 evidence and recorded "
        "with its source reference."),
    "MACHINE_PROPOSAL": (
        "A machine-proposed drawing view, dimension, annotation or derived "
        "presentation geometry.  It remains PENDING_REVIEW."),
    "DERIVED_PRESENTATION_GEOMETRY": (
        "Geometry laid out for presentation from an explicit source "
        "designation or text.  It carries no fabrication authority."),
    "REVIEWER_DECISION": (
        "A decision event supplied by a named reviewer in an exported ledger."),
    "CONFIRMED_INFORMATION": (
        "A drawing element a reviewer explicitly accepted or corrected.  It "
        "is not engineering approval and not fabrication readiness."),
    "ENGINEERING_APPROVAL": (
        "A qualified engineer's approval of design or fabrication.  Never "
        "inferred; always false in this model."),
}

_THREE_DIM_RE = re.compile(
    r"^\s*(\d+(?:\.\d+)?)\s*[X×]\s*(\d+(?:\.\d+)?)\s*[X×]\s*"
    r"(\d+(?:\.\d+)?)\s*(?:MM)?\s*(.*)$",
    re.IGNORECASE,
)
_PLATE_LABEL_WORDS = ("PL", "PLATE", "CLEAT", "WASHER", "CAP")
_MEMBER_LABEL_WORDS = (
    "SHS", "RHS", "UB", "UC", "PFC", "RHJ", "BAR", "FLAT", "PIPE", "CHS")


class ProvenanceError(RuntimeError):
    """Raised when a source or input identity cannot be verified."""


class ReadinessError(RuntimeError):
    """Raised when no bounded subject can be selected."""


class DrawingRefusedError(RuntimeError):
    """Raised when the renderer is asked to draw unsupported engineering data."""


def _canonical(payload: Any) -> bytes:
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"),
        ensure_ascii=False).encode("utf-8")


def model_fingerprint(model: Mapping[str, Any]) -> str:
    # ``pdf`` is derived after rendering; the rendered PDF itself prints this
    # fingerprint, so the block is excluded to avoid a circular dependency.
    payload = {k: v for k, v in model.items()
               if k not in ("fingerprint", "generated_at_utc", "pdf")}
    return hashlib.sha256(_canonical(payload)).hexdigest()


def ledger_fingerprint(ledger: Mapping[str, Any]) -> str:
    payload = {k: v for k, v in ledger.items() if k != "fingerprint"}
    return hashlib.sha256(_canonical(payload)).hexdigest()


def sha256_file(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _load(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _value(fields: Mapping[str, Any], group: str) -> list[Any]:
    return [item.get("value") for item in fields.get(group) or []
            if item.get("value") is not None]


def parse_three_dimension_plate(designation_text: Any,
                                component_class: str | None = None) -> dict | None:
    """Read a three-number plate/cleat/washer designation as presentation data.

    The values are kept as source text.  No unit is assumed, and the order is
    explicitly presentation order only — the source does not say which number
    is horizontal, which is vertical, or that the third number is a physical
    thickness.  The result therefore carries no fabrication authority.
    """
    if not designation_text:
        return None
    text = str(designation_text)
    match = _THREE_DIM_RE.match(text)
    if not match:
        return None
    trailing = (match.group(4) or "").upper()
    if any(word in trailing for word in _MEMBER_LABEL_WORDS):
        return None
    if not any(word in trailing for word in _PLATE_LABEL_WORDS):
        return None
    allowed_classes = (None, "PLATE", "CLEAT", "END_PLATE",
                       "OTHER_CONNECTION_COMPONENT")
    if component_class not in allowed_classes:
        return None
    return {
        "pattern": "THREE_DIMENSION_PLATE_DESIGNATION",
        "dimension_1_text": match.group(1),
        "dimension_2_text": match.group(2),
        "dimension_3_text": match.group(3),
        "trailing_text": match.group(4).strip(),
        "component_class": component_class,
        "unit": None,
        "orientation_asserted": False,
        "thickness_asserted": False,
        "note": (
            "Three numbers read from a plate-like designation.  The order is "
            "presentation order only; no unit is assumed and the third "
            "number is not asserted to be a physical thickness."),
        "fabrication_authority": False,
    }


# ---------------------------------------------------------------------------
# provenance
# ---------------------------------------------------------------------------


def source_identity() -> dict:
    if not SOURCE_PATH.exists():
        raise ProvenanceError(f"source PDF not found: {SOURCE_PATH}")
    actual = sha256_file(SOURCE_PATH)
    if actual != EXPECTED_SOURCE_SHA256:
        raise ProvenanceError(f"source SHA-256 mismatch: {actual}")
    size = SOURCE_PATH.stat().st_size
    if size != EXPECTED_SOURCE_SIZE:
        raise ProvenanceError(f"source size mismatch: {size}")
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover
        raise ProvenanceError("pypdf is required to verify the source") from exc
    page_count = len(PdfReader(str(SOURCE_PATH)).pages)
    if page_count != EXPECTED_PAGE_COUNT:
        raise ProvenanceError(f"source page count mismatch: {page_count}")
    return {
        "schema": "steelspec-structural-source-identity-1",
        "file": str(SOURCE_PATH),
        "sha256": actual,
        "size_bytes": size,
        "page_count": page_count,
        "expected_sha256": EXPECTED_SOURCE_SHA256,
        "identity_verified": True,
    }


def load_and_verify_inputs() -> dict:
    if not M1_27_PATH.exists():
        raise ProvenanceError(f"M1.27 model not found: {M1_27_PATH}")
    actual_sha = sha256_file(M1_27_PATH)
    if actual_sha != EXPECTED_M1_27["sha256"]:
        raise ProvenanceError(f"M1.27 file SHA-256 mismatch: {actual_sha}")
    model27 = _load(M1_27_PATH)
    if model27.get("schema") != EXPECTED_M1_27["schema"]:
        raise ProvenanceError(
            f"M1.27 schema mismatch: {model27.get('schema')!r}")
    recomputed = m127.model_fingerprint(model27)
    if recomputed != EXPECTED_M1_27["fingerprint"]:
        raise ProvenanceError(
            f"M1.27 content fingerprint mismatch: {recomputed}")
    if model27.get("fingerprint") != recomputed:
        raise ProvenanceError("M1.27 embedded fingerprint mismatch")

    # Re-verify the accepted upstream chain through M1.27's own verifier.
    upstream = m127.load_and_verify_inputs()
    if upstream["models"]["m1_26"].get("fingerprint") != \
            m127.EXPECTED_INPUTS["m1_26"]["fingerprint"]:
        raise ProvenanceError("M1.26 fingerprint drift")

    if not M1_27_LEDGER_PATH.exists():
        raise ProvenanceError("M1.27 decision ledger not found")
    ledger = _load(M1_27_LEDGER_PATH)
    ledger_sha = sha256_file(M1_27_LEDGER_PATH)
    if ledger_sha != EXPECTED_M1_27_LEDGER["sha256"]:
        raise ProvenanceError(
            f"M1.27 ledger file SHA-256 mismatch: {ledger_sha}")
    ledger_fp = m127.ledger_fingerprint(ledger)
    if ledger_fp != EXPECTED_M1_27_LEDGER["fingerprint"]:
        raise ProvenanceError("M1.27 ledger fingerprint mismatch")
    if len(ledger.get("decisions") or []) != 0:
        raise ProvenanceError("M1.27 contains reviewer decisions")

    if not M1_27_D38_CROP.exists():
        raise ProvenanceError(f"D38 source crop not found: {M1_27_D38_CROP}")
    crop_sha = sha256_file(M1_27_D38_CROP)
    if crop_sha != EXPECTED_D38_CROP_SHA256:
        raise ProvenanceError(f"D38 crop SHA-256 mismatch: {crop_sha}")

    return {
        "model": model27,
        "source": source_identity(),
        "m1_27": {
            "file": str(M1_27_PATH),
            "sha256": actual_sha,
            "fingerprint": recomputed,
            "schema": model27.get("schema"),
            "ledger": {
                "file": str(M1_27_LEDGER_PATH),
                "sha256": ledger_sha,
                "fingerprint": ledger_fp,
                "decision_count": 0,
                "status": ledger.get("status"),
            },
        },
        "d38_crop": {
            "file": str(M1_27_D38_CROP),
            "sha256": crop_sha,
        },
    }


# ---------------------------------------------------------------------------
# Part A — readiness assessment
# ---------------------------------------------------------------------------


def _component_props(component: Mapping[str, Any]) -> Mapping[str, Any]:
    return component.get("properties") or {}


def _prop_value(component: Mapping[str, Any], name: str) -> Any:
    return ((_component_props(component).get(name) or {}).get("value"))


def assess_component(component: Mapping[str, Any]) -> dict:
    parsed = parse_three_dimension_plate(
        component.get("designation_text"), component.get("component_class"))
    props = _component_props(component)
    provided = {
        "component_identity": bool(component.get("component_id")),
        "designation_text": component.get("designation_text") is not None,
        "component_outline_geometry": _prop_value(
            component, "outline_or_cut_geometry") is not None,
        "presentation_outline_candidate": parsed is not None,
        "quantity": _prop_value(component, "quantity") is not None,
        "material_grade": _prop_value(component, "material_grade") is not None,
        "hole_positions_and_diameters": (
            _prop_value(component, "hole_locations") is not None
            and _prop_value(component, "hole_diameter") is not None),
        "weld_requirement": _prop_value(
            component, "weld_requirement") is not None,
        "component_identity_unambiguous": (
            (props.get("component_identity") or {}).get("value")
            is not None),
    }
    missing = [key for key, value in provided.items() if value is False]
    return {
        "component_id": component.get("component_id"),
        "component_class": component.get("component_class"),
        "component_scope": component.get("component_scope"),
        "detail_id": component.get("detail_id"),
        "member_record_id": component.get("member_record_id"),
        "designation_text": component.get("designation_text"),
        "parsed_presentation_outline": parsed,
        "provided": provided,
        "missing": missing,
        "fabrication_component_drawing_supported": False,
        "partial_presentation_outline_only": parsed is not None,
        "verdict": (
            "PARTIAL_PRESENTATION_OUTLINE_ONLY" if parsed is not None
            else "NOT_SUPPORTED_FOR_FABRICATION_DRAWING"),
        "source_m1_27_gap_ids": list(component.get("gap_ids") or []),
    }


def assess_connection(connection: Mapping[str, Any],
                      components_by_id: Mapping[str, Mapping[str, Any]]
                      ) -> dict:
    fields = connection.get("engineering_fields") or {}
    plates = _value(fields, "plates")
    cleats = _value(fields, "cleats")
    end_plates = _value(fields, "end_plates")
    stiffeners = _value(fields, "stiffeners")
    bolts = _value(fields, "bolts")
    welds = _value(fields, "welds")
    holes = _value(fields, "holes")
    grade = (fields.get("material_grade") or {}).get("value")
    marks = [mark for mark in connection.get("member_marks_named") or []
             if mark]
    parsed = []
    for text in plates + cleats + end_plates:
        item = parse_three_dimension_plate(text)
        if item:
            parsed.append({"text": text, **item})
    occurrence_binding = any(
        candidate.get("binding_status") == "REVIEWER_CONFIRMED"
        for candidate in connection.get(
            "participating_member_occurrences") or [])
    provided = {
        "member_identity": bool(marks),
        "occurrence_binding": occurrence_binding,
        "component_identity": bool(plates or cleats or end_plates),
        "component_outline_geometry": False,
        "presentation_outline_candidate": bool(parsed),
        "hole_positions_and_diameters": bool(holes),
        "bolt_component_association": False,
        "weld_locations_and_extents": False,
        "material_grade": grade is not None,
        "member_lengths_and_connection_geometry": False,
        "view_definition_and_engineering_scale": False,
        "quantity_and_fabrication_marks": False,
        "reviewer_confirmation": False,
    }
    missing = [key for key in MANDATORY_KEYS if not provided.get(key)]
    location = connection.get("structural_location") or {}
    return {
        "integration_id": connection.get("integration_id"),
        "connection_id": connection.get("connection_id"),
        "detail_id": connection.get("detail_id"),
        "member_marks_named": marks,
        "sections_named": list(connection.get("sections_named") or []),
        "plate_texts": plates + cleats + end_plates,
        "stiffener_texts": stiffeners,
        "bolt_texts": bolts,
        "weld_texts": welds,
        "hole_texts": holes,
        "dimension_texts": _value(fields, "dimensions"),
        "material_grade": grade,
        "parsed_presentation_outlines": parsed,
        "provided": provided,
        "missing": missing,
        "structural_location_assigned": location.get("assigned") is True,
        "candidate_interfaces": location.get("candidate_interfaces") or [],
        "fabrication_drawing_supported": not missing,
        "partial_presentation_outline_only": bool(parsed),
        "verdict": (
            "REFUSED_INSUFFICIENT_EVIDENCE_FOR_FABRICATION_DRAWING"),
        "source_m1_27_gap_ids": list(
            connection.get("gap_register_ids") or []),
    }


def build_readiness(model: Mapping[str, Any]) -> dict:
    components = model.get("candidate_fabrication_component_register") or []
    connections = model.get("connection_integration_register") or []
    components_by_id = {c["component_id"]: c for c in components}
    component_assessments = [assess_component(c) for c in components]
    connection_assessments = [
        assess_connection(c, components_by_id) for c in connections]
    partial_components = [
        a for a in component_assessments
        if a["partial_presentation_outline_only"]]
    partial_connections = [
        a for a in connection_assessments
        if a["partial_presentation_outline_only"]]
    d38_assessment = next(
        (a for a in connection_assessments
         if a["integration_id"] == SUBJECT_CONNECTION_INTEGRATION_ID), None)
    if d38_assessment is None:
        raise ReadinessError("selected connection assessment is absent")
    selected = components_by_id.get(SUBJECT_COMPONENT_ID)
    if not selected:
        raise ReadinessError(
            f"selected component {SUBJECT_COMPONENT_ID} is absent")
    selected_assessment = next(
        (a for a in component_assessments
         if a["component_id"] == SUBJECT_COMPONENT_ID), None)
    if not selected_assessment or not selected_assessment[
            "partial_presentation_outline_only"]:
        raise ReadinessError(
            "selected component has no explicit three-dimension outline")
    source_detail = next(
        (d for d in model.get("structural_details") or []
         if d.get("detail_id") == SUBJECT_DETAIL_ID), None)
    connection = next(
        (c for c in connections
         if c.get("integration_id") ==
         SUBJECT_CONNECTION_INTEGRATION_ID), None)
    if not source_detail or not connection:
        raise ReadinessError("selected detail or connection is absent")
    return {
        "schema": "steelspec-drawing-readiness-assessment-1",
        "version": VERSION,
        "milestone": MILESTONE,
        "input_m1_27_fingerprint": model.get("fingerprint"),
        "connection_count": len(connection_assessments),
        "component_count": len(component_assessments),
        "fabrication_drawing_supported_connections": sum(
            1 for a in connection_assessments
            if a["fabrication_drawing_supported"]),
        "fabrication_drawing_supported_components": sum(
            1 for a in component_assessments
            if a["fabrication_component_drawing_supported"]),
        "partial_presentation_outline_connection_count": len(
            partial_connections),
        "partial_presentation_outline_component_count": len(
            partial_components),
        "partial_connection_candidates": [
            {k: a[k] for k in (
                "integration_id", "connection_id", "detail_id",
                "member_marks_named", "parsed_presentation_outlines",
                "missing")} for a in partial_connections],
        "partial_component_candidates": [
            {k: a[k] for k in (
                "component_id", "component_class", "detail_id",
                "designation_text", "parsed_presentation_outline",
                "missing")} for a in partial_components],
        "connection_assessments": connection_assessments,
        "component_assessments": component_assessments,
        "selected_subject": {
            "component_id": SUBJECT_COMPONENT_ID,
            "detail_id": SUBJECT_DETAIL_ID,
            "connection_id": SUBJECT_CONNECTION_ID,
            "connection_integration_id":
                SUBJECT_CONNECTION_INTEGRATION_ID,
            "assembly_id": SUBJECT_ASSEMBLY_ID,
            "member_marks": list(SUBJECT_MARKS),
            "selection_rationale": (
                "S401 Detail 38 is the prioritized connection and contains "
                "the strongest explicit plate designation: "
                "250x240x10 PL END PLATE.  It has explicit member marks, "
                "plate texts, bolt count/type and weld sizes, but no hole "
                "positions, weld extents, material grade, member lengths or "
                "occurrence binding.  It therefore supports only a partial "
                "presentation draft, not a fabrication drawing."),
            "fabrication_drawing_supported": False,
            "partial_presentation_draft_permitted": True,
        },
        "detail_38_assessment": {
            "member_identities": {
                "marks": list(SUBJECT_MARKS),
                "sections_named": list(connection.get("sections_named") or []),
                "status": "EXPLICIT MARKS — OCCURRENCE UNBOUND",
                "note": (
                    "B15, B16 and B17 are written in the detail.  No "
                    "occurrence identifier or plan leader binds them."),
            },
            "component_geometry": {
                "end_plate_designation": "250x240x10 PL END PLATE",
                "end_plate_presentation_outline": True,
                "end_plate_fabrication_outline": False,
                "other_plate": "250x10 PL — length/outline not stated",
                "stiffener": "10mm STIFFENER PL EACH SIDE — outline and "
                             "quantity not stated",
                "note": (
                    "Only a presentation outline is derived from the "
                    "three-number designation; no measured outline exists."),
            },
            "connection_arrangement": {
                "observed_summary": (
                    (connection.get("detail_level_geometry") or {}).get(
                        "observed_geometry") or {}).get("summary"),
                "structural_role": connection.get("structural_role")
                or {},
                "status": "QUALITATIVE_ONLY",
                "measured_geometry": False,
                "note": (
                    "The source shows an arrangement, but no measured member "
                    "line coordinates or member lengths exist."),
            },
            "plate_geometry_and_dimensions": {
                "plate_texts": _value(
                    connection.get("engineering_fields") or {}, "plates"),
                "dimension_texts": _value(
                    connection.get("engineering_fields") or {},
                    "dimensions"),
                "only_source_dimensions": "250, 240, 10 PL (designation)",
                "unit_assumed": False,
                "note": (
                    "250 and 240 are the first two designation numbers; 10 "
                    "is presented as a plate thickness note only."),
            },
            "bolt_and_hole_information": {
                "bolt_texts": _value(
                    connection.get("engineering_fields") or {}, "bolts"),
                "hole_texts": _value(
                    connection.get("engineering_fields") or {}, "holes"),
                "hole_diameter": (
                    (connection.get("dimensions_and_material_information")
                     or {}).get("hole_diameter") or {}).get("value"),
                "positions_stated": False,
                "component_allocation_stated": False,
                "note": (
                    "4 - M20 8.8/S is a bolt count/type, not a hole pattern."),
            },
            "weld_information": {
                "weld_texts": _value(
                    connection.get("engineering_fields") or {}, "welds"),
                "locations_stated": False,
                "extents_stated": False,
                "note": "6 FWAR and 6 are sizes/types only.",
            },
            "material_specifications": {
                "material_grade": (
                    (connection.get("dimensions_and_material_information")
                     or {}).get("material_grade") or {}).get("value"),
                "status": "NOT_OBSERVED",
            },
            "views_and_dimensions_required": {
                "supported": ["END PLATE ELEVATION — PRESENTATION ONLY"],
                "refused": ["MEMBER_ELEVATION", "PLAN", "SIDE", "SECTION",
                            "CONNECTION_DETAIL"],
                "engineering_scale": None,
                "source_scale_text": source_detail.get("scale_text"),
            },
            "missing_fabrication_information": [
                description for key, description in
                MANDATORY_FABRICATION_INPUTS
                if not d38_assessment["provided"].get(key)],
            "plan_occurrence_link": {
                "linked": False,
                "candidate_occurrences": copy.deepcopy(
                    connection.get("participating_member_occurrences") or []),
                "candidate_interfaces": copy.deepcopy(
                    (connection.get("structural_location") or {}).get(
                        "candidate_interfaces") or []),
                "note": (
                    "All candidate occurrences are MARK_NAME_IN_DETAIL_ONLY "
                    "and all interfaces are PROXIMITY_ONLY; none is bound."),
            },
            "conclusion": (
                "Detail 38 supports a partial presentation outline for the "
                "end plate only.  It does not support a fabrication drawing; "
                "the fabrication gate is REFUSED."),
        },
        "gate": {
            "fabrication_drawing_allowed": False,
            "partial_presentation_draft_allowed": True,
            "decision": GATE_REFUSED,
            "reason": (
                "No connection or component provides every mandatory "
                "fabrication input.  The engine refuses to generate a "
                "fabrication drawing and does not fill any missing value."),
            "mandatory_inputs": [
                {"key": key, "description": description}
                for key, description in MANDATORY_FABRICATION_INPUTS],
        },
    }


# ---------------------------------------------------------------------------
# Part C — drawing model
# ---------------------------------------------------------------------------


def _new_review_fields() -> dict:
    return {
        "review_status": "PENDING_REVIEW",
        "review_history": [],
        "review_decision": None,
        "reviewed_value": None,
        "confirmed": False,
    }


def _trace_entry(trace_id: str, element_id: str, element_kind: str,
                 source_type: str, source_chain: list[dict],
                 derivation: str, fabrication_authority: bool = False,
                 status: str = "PENDING_REVIEW") -> dict:
    return {
        "trace_id": trace_id,
        "drawing_element_id": element_id,
        "element_kind": element_kind,
        "source_type": source_type,
        "source_chain": copy.deepcopy(source_chain),
        "derivation": derivation,
        "fabrication_authority": fabrication_authority,
        "review_status": status,
        "confirmed": False,
    }


def _source_chain(model: Mapping[str, Any], detail: Mapping[str, Any],
                  component: Mapping[str, Any], field_path: str,
                  field_text: str, extra: Mapping[str, Any] | None = None,
                  record_id: str | None = None,
                  source_text: str | None = None) -> list[dict]:
    chain = [{
        "milestone": "M1.27",
        "file": str(M1_27_PATH),
        "fingerprint": model.get("fingerprint"),
        "record": record_id or component.get("component_id"),
        "field": field_path,
        "value": field_text,
    }, {
        "milestone": "M1.26",
        "file": "/tmp/m1_26/structural_connection_model.json",
        "fingerprint": m127.EXPECTED_INPUTS["m1_26"]["fingerprint"],
        "record": detail.get("detail_id"),
        "detail_crop_file": detail.get("crop_file"),
        "detail_crop_sha256": detail.get("crop_sha256"),
        "detail_region":
            detail.get("source_region_normalized_top_origin"),
        "title_text": detail.get("title_text"),
        "scale_text": detail.get("scale_text"),
    }, {
        "milestone": "SOURCE",
        "file": str(SOURCE_PATH),
        "sha256": EXPECTED_SOURCE_SHA256,
        "sheet": detail.get("drawing_sheet"),
        "revision": detail.get("drawing_revision"),
        "page": detail.get("page"),
        "source_text": source_text or field_text,
    }]
    if extra:
        chain.append(dict(extra))
    return chain


def _gap(gap_id: str, category: str, subject_id: str, required: str,
         why: str, source_gap_ids: list[str], refused_feature: str,
         blocking: bool = True) -> dict:
    return {
        "gap_id": gap_id,
        "category": category,
        "subject_id": subject_id,
        "required_information": required,
        "why_missing": why,
        "source_m1_27_gap_ids": source_gap_ids,
        "refused_drawing_feature": refused_feature,
        "blocking_fabrication": blocking,
        "status": "OPEN",
        "review_status": "PENDING_REVIEW",
        "review_history": [],
        "review_decision": None,
        "confirmed": False,
        "note": "An explicit information gap, not a value.",
    }


def _build_gaps(component: Mapping[str, Any],
                connection: Mapping[str, Any],
                detail: Mapping[str, Any]) -> list[dict]:
    component_gaps = list(component.get("gap_ids") or [])
    detail_gaps = list(connection.get("gap_register_ids") or [])
    common = sorted(set(component_gaps) | set(detail_gaps))
    gaps = [
        _gap("DRW-GAP-D38-001", "OCCURRENCE_BINDING",
             SUBJECT_COMPONENT_ID,
             "Which plan occurrence of B15/B16/B17 participates",
             "M1.27 records mark-level candidates only; no occurrence is "
             "bound and no reviewer decision exists.",
             common, "MEMBER / CONNECTION LOCATION VIEWS"),
        _gap("DRW-GAP-D38-002", "PLAN_LOCATION",
             SUBJECT_COMPONENT_ID,
             "Structural plan location of Detail 38",
             "M1.27 structural_location.assigned is false; nearby interfaces "
             "are proximity only.",
             common, "PLAN VIEW"),
        _gap("DRW-GAP-D38-003", "HOLE_POSITIONS",
             SUBJECT_COMPONENT_ID,
             "Hole positions, gauge, edge distances and pattern",
             "The source detail shows bolt circles but states no hole "
             "coordinates or edge distances; M1.27 hole_locations is null.",
             common, "HOLE AND BOLT SYMBOLS"),
        _gap("DRW-GAP-D38-004", "HOLE_DIAMETER",
             SUBJECT_COMPONENT_ID,
             "Hole diameter",
             "M20 is a bolt designation, not a hole diameter; M1.26 "
             "hole_diameter is NOT_OBSERVED.",
             common, "HOLE CIRCLES"),
        _gap("DRW-GAP-D38-005", "BOLT_COMPONENT_ASSOCIATION",
             SUBJECT_COMPONENT_ID,
             "Whether the 4 - M20 8.8/S bolts belong to this end plate or "
             "the 250x10 PL",
             "The bolt callout is in the connection detail but is not "
             "explicitly allocated to a component.",
             common, "BOLT SYMBOLS AND BOLT SCHEDULE"),
        _gap("DRW-GAP-D38-006", "WELD_LOCATION_EXTENT",
             SUBJECT_COMPONENT_ID,
             "Location and extent of the 6 FWAR weld",
             "The weld size/type is stated; the weld location and extent are "
             "not stated and no weld symbol is placed.",
             common, "WELD SYMBOLS"),
        _gap("DRW-GAP-D38-007", "MATERIAL_GRADE",
             SUBJECT_COMPONENT_ID,
             "Steel material grade",
             "No material grade is written in the source detail; M1.26 "
             "material_grade is NOT_OBSERVED.",
             common, "MATERIAL SCHEDULE AND TITLE BLOCK"),
        _gap("DRW-GAP-D38-008", "MEMBER_LENGTHS",
             SUBJECT_COMPONENT_ID,
             "Cut lengths of B15, B16, B17 and the other members",
             "No member length or cut length is stated in the schedule or "
             "detail.",
             common, "MEMBER ELEVATIONS"),
        _gap("DRW-GAP-D38-009", "CONNECTION_GEOMETRY",
             SUBJECT_COMPONENT_ID,
             "Measured member arrangement and connection geometry",
             "M1.26 observed geometry is qualitative; no measured member "
             "line coordinates or physical dimensions exist.",
             common, "CONNECTION DETAIL VIEW"),
        _gap("DRW-GAP-D38-010", "PLATE_250x10_LENGTH",
             SUBJECT_COMPONENT_ID,
             "Length/outline of the 250x10 PL",
             "The two-number designation does not state the plate length; "
             "no outline is drawn.",
             common, "SECONDARY PLATE VIEW"),
        _gap("DRW-GAP-D38-011", "STIFFENER_OUTLINE",
             SUBJECT_COMPONENT_ID,
             "Outline and quantity of the 10mm stiffener plate each side",
             "Only the thickness text is stated; no outline or quantity is "
             "given.",
             common, "STIFFENER VIEW"),
        _gap("DRW-GAP-D38-012", "VIEW_DEFINITION",
             SUBJECT_COMPONENT_ID,
             "Defined view type and verified engineering scale",
             "The title prints DETAIL 38 / 1:10, but the view type is "
             "AMBIGUOUS and the raster scale is not verified for measurement.",
             common, "MEMBER/PLAN/SECTION/CONNECTION VIEWS"),
        _gap("DRW-GAP-D38-013", "QUANTITY",
             SUBJECT_COMPONENT_ID,
             "Component quantity",
             "No quantity is stated in the source or M1.27.",
             common, "MATERIAL SCHEDULE AND FABRICATION MARKS"),
        _gap("DRW-GAP-D38-014", "REVIEWER_CONFIRMATION",
             SUBJECT_COMPONENT_ID,
             "Reviewer confirmation of the drawing and its evidence",
             "The M1.25, M1.26, M1.27 and M1.28 ledgers contain no reviewer "
             "decisions.",
             common, "ALL ELEMENTS"),
        _gap("DRW-GAP-D38-015", "UNITS",
             SUBJECT_COMPONENT_ID,
             "Physical unit for the bare designation numbers",
             "No unit is assumed; the numbers are quoted as written.",
             common, "DIMENSION VALUES"),
        _gap("DRW-GAP-D38-016", "PRESENTATION_OUTLINE_AUTHORITY",
             SUBJECT_COMPONENT_ID,
             "A fabrication-authority outline measured from the source",
             "The 250x240x10 designation permits a presentation outline "
             "only; it is not a measured fabrication outline.",
             common, "PLATE OUTLINE"),
    ]
    for item in gaps:
        item["source_detail_id"] = detail.get("detail_id")
        item["source_connection_id"] = connection.get("connection_id")
    return gaps


def build_drawing_model(verified: Mapping[str, Any] | None = None,
                        generated_at_utc: str | None = None,
                        readiness: Mapping[str, Any] | None = None) -> dict:
    verified = verified or load_and_verify_inputs()
    model = verified["model"]
    source = verified["source"]
    readiness = readiness or build_readiness(model)
    detail = next(
        d for d in model["structural_details"]
        if d["detail_id"] == SUBJECT_DETAIL_ID)
    connection = next(
        c for c in model["connection_integration_register"]
        if c["integration_id"] == SUBJECT_CONNECTION_INTEGRATION_ID)
    component = next(
        c for c in model["candidate_fabrication_component_register"]
        if c["component_id"] == SUBJECT_COMPONENT_ID)
    assembly = next(
        a for a in model["candidate_assemblies"]
        if a["assembly_id"] == SUBJECT_ASSEMBLY_ID)
    d38_assessment = next(
        a for a in readiness["connection_assessments"]
        if a["integration_id"] == SUBJECT_CONNECTION_INTEGRATION_ID)
    parsed = parse_three_dimension_plate(
        component.get("designation_text"), component.get("component_class"))
    if not parsed:
        raise ReadinessError("selected component has no explicit outline")

    d1 = parsed["dimension_1_text"]
    d2 = parsed["dimension_2_text"]
    d3 = parsed["dimension_3_text"]
    origin_x, origin_y = 80.0, 155.0
    scale = min(100.0 / float(d1), 90.0 / float(d2))
    width_mm = round(float(d1) * scale, 3)
    height_mm = round(float(d2) * scale, 3)
    source_text = (
        ((component.get("properties", {}).get("designation_text") or {}
          ).get("evidence") or [{}])[0].get("text")
        or component.get("designation_text"))
    component_field = "properties.designation_text"
    trace_chain = _source_chain(
        model, detail, component, component_field,
        component.get("designation_text"), source_text=source_text)
    weld_chain = _source_chain(
        model, detail, component, "engineering_fields.welds[0]", "6 FWAR",
        record_id=SUBJECT_CONNECTION_INTEGRATION_ID,
        source_text="250x240x10PL. END PLATE 6 FWAR.")
    scale_chain = _source_chain(
        model, detail, component, "view_relationship",
        detail.get("scale_text"), record_id=SUBJECT_DETAIL_ID,
        source_text="DETAIL 38 / 1:10")
    connection_chain = _source_chain(
        model, detail, component, "engineering_fields",
        "connection evidence", record_id=SUBJECT_CONNECTION_INTEGRATION_ID,
        source_text="DETAIL 38 / S401")
    source_panel_chain = _source_chain(
        model, detail, component, "crop_file", str(M1_27_D38_CROP),
        record_id=SUBJECT_DETAIL_ID, source_text="S401-D38 crop")
    gap_chain = _source_chain(
        model, detail, component, "fabrication_information_gap_register",
        "drawing gaps", record_id=DRAWING_ID,
        source_text="M1.28 drawing gap register")
    provenance_chain = _source_chain(
        model, detail, component, "input_chain", model.get("fingerprint"),
        record_id=DRAWING_ID, source_text="M1.28 drawing model")
    title_chain = _source_chain(
        model, detail, component, "drawing_status",
        DRAWING_STATUS_REFUSED, record_id=DRAWING_ID,
        source_text="M1.28 drawing model")

    primitives = [{
        "primitive_id": "P-VIEW-RECT-001",
        "kind": "RECT",
        "view_id": "VIEW-001",
        "source_type": "DERIVED_PRESENTATION_GEOMETRY",
        "fabrication_authority": False,
        "geometry": {
            "x_mm": origin_x, "y_mm": origin_y,
            "width_mm": width_mm, "height_mm": height_mm,
        },
        "derivation": (
            "Rectangular plate elevation laid out from the three-number "
            "designation.  Presentation only; not a measured fabrication "
            "outline."),
        "source_ref": {
            "component_id": SUBJECT_COMPONENT_ID,
            "detail_id": SUBJECT_DETAIL_ID,
            "field": component_field,
            "text": component.get("designation_text"),
        },
    }]
    dimensions = [
        {
            "dimension_id": "DIM-001",
            "view_id": "VIEW-001",
            "kind": "HORIZONTAL_DIMENSION",
            "value_text": d1,
            "value_numeric": float(d1),
            "unit": None,
            "source_type": "SOURCE_EXPLICIT_TEXT",
            "fabrication_authority": False,
            "geometry": {
                "x1_mm": origin_x, "x2_mm": origin_x + width_mm,
                "y_mm": origin_y - 15.0,
                "ext1_y_mm": origin_y, "ext2_y_mm": origin_y,
            },
            "source_ref": {
                "field": "engineering_fields.plates[1]",
                "text": component.get("designation_text"),
                "source_text": source_text,
            },
            "note": (
                "Value is the first number of the source plate designation; "
                "unit is not assumed and orientation is presentation only."),
        },
        {
            "dimension_id": "DIM-002",
            "view_id": "VIEW-001",
            "kind": "VERTICAL_DIMENSION",
            "value_text": d2,
            "value_numeric": float(d2),
            "unit": None,
            "source_type": "SOURCE_EXPLICIT_TEXT",
            "fabrication_authority": False,
            "geometry": {
                "y1_mm": origin_y, "y2_mm": origin_y + height_mm,
                "x_mm": origin_x - 18.0,
                "ext1_x_mm": origin_x, "ext2_x_mm": origin_x,
            },
            "source_ref": {
                "field": "engineering_fields.plates[1]",
                "text": component.get("designation_text"),
                "source_text": source_text,
            },
            "note": (
                "Value is the second number of the source plate designation; "
                "unit is not assumed and orientation is presentation only."),
        },
    ]
    for primitive in primitives:
        primitive.update(_new_review_fields())
    for dimension in dimensions:
        dimension.update(_new_review_fields())
    annotations = [
        {
            "annotation_id": "ANN-001",
            "view_id": "VIEW-001",
            "kind": "NOTE",
            "text": (
                f"DIMENSIONS {d1} / {d2} / {d3} ARE SOURCE TEXT — NO UNIT "
                f"IS ASSUMED.  {d3} PL IS A PRESENTATION THICKNESS NOTE "
                "ONLY."),
            "source_type": "SOURCE_EXPLICIT_TEXT",
            "fabrication_authority": False,
            "status": "PARTIAL",
            "geometry": {
                "text_at_mm": [origin_x, origin_y - 23.0],
            },
            "source_ref": {
                "field": "engineering_fields.plates[1]",
                "text": component.get("designation_text"),
                "source_text": source_text,
            },
            "note": (
                "The third designation number is shown as a presentation "
                "thickness note.  No unit and no physical thickness are "
                "asserted."),
        },
        {
            "annotation_id": "ANN-002",
            "view_id": "VIEW-001",
            "kind": "NOTE",
            "text": (
                "6 FWAR — WELD SIZE/TYPE STATED; LOCATION AND EXTENT NOT "
                "STATED. NO WELD SYMBOL IS DRAWN."),
            "source_type": "SOURCE_EXPLICIT_TEXT",
            "fabrication_authority": False,
            "status": "INCOMPLETE",
            "geometry": {
                "text_at_mm": [origin_x, origin_y - 35.0],
            },
            "source_ref": {
                "field": "engineering_fields.welds[0]",
                "text": "6 FWAR",
                "source_text": "250x240x10PL. END PLATE 6 FWAR.",
            },
            "note": "The weld text is explicit; its location/extent is not.",
        },
        {
            "annotation_id": "ANN-003",
            "view_id": "VIEW-001",
            "kind": "NOTE",
            "text": (
                "NO HOLES, BOLT SYMBOLS, WELD SYMBOLS, MEMBER GEOMETRY, "
                "SECTIONS OR MATERIAL SCHEDULE ARE DRAWN: THE REQUIRED "
                "EVIDENCE IS NOT PRESENT."),
            "source_type": "MISSING_INFORMATION",
            "fabrication_authority": False,
            "status": "REFUSED",
            "geometry": {
                "text_at_mm": [origin_x, origin_y - 47.0],
            },
            "source_ref": {
                "gaps": [
                    "DRW-GAP-D38-003", "DRW-GAP-D38-004",
                    "DRW-GAP-D38-005", "DRW-GAP-D38-006",
                    "DRW-GAP-D38-007", "DRW-GAP-D38-008",
                    "DRW-GAP-D38-009"],
            },
            "note": "A refusal note, not an omission.",
        },
        {
            "annotation_id": "ANN-004",
            "view_id": "VIEW-001",
            "kind": "NOTE",
            "text": (
                "SOURCE DETAIL 38 / S401 REV E / PAGE 12 / 1:10 (SOURCE "
                "TEXT). THE SOURCE SCALE IS NOT USED FOR MEASUREMENT."),
            "source_type": "SOURCE_EXPLICIT_TEXT",
            "fabrication_authority": False,
            "status": "OBSERVED",
            "geometry": {
                "text_at_mm": [origin_x, origin_y - 59.0],
            },
            "source_ref": {
                "field": "view_relationship",
                "text": detail.get("scale_text"),
            },
            "note": "Scale text preserved; not used to derive dimensions.",
        },
    ]
    for annotation in annotations:
        annotation.update(_new_review_fields())
    panels = [
        {
            "panel_id": "PANEL-SOURCE",
            "kind": "SOURCE_IMAGE",
            "title": (
                "SOURCE EVIDENCE — NOT GENERATED GEOMETRY (CROP ALSO SHOWS "
                "ADJACENT DETAIL 33)"),
            "image_file": "visual_evidence/source/S401-D38.png",
            "image_sha256": EXPECTED_D38_CROP_SHA256,
            "source_detail_id": SUBJECT_DETAIL_ID,
            "note": (
                "Accepted M1.26 source crop.  It also contains the adjacent "
                "Detail 33; only Detail 38 evidence is used."),
        },
        {
            "panel_id": "PANEL-CONNECTION",
            "kind": "TABLE",
            "title": "CONNECTION EVIDENCE — NOT ALLOCATED TO THIS COMPONENT",
            "rows": [
                {"label": "B15", "value": "250UC73 (B15)",
                 "status": "MEMBER NAMED — OCCURRENCE UNBOUND"},
                {"label": "B16", "value": "75x5 SHS (schedule section match)",
                 "status": "MEMBER NAMED — SECTION NOT EXPLICITLY BOUND"},
                {"label": "B17", "value": "250 SHS (schedule section match)",
                 "status": "MEMBER NAMED — SECTION NOT EXPLICITLY BOUND"},
                {"label": "250x10 PL", "value": "250x10 PL",
                 "status": "LENGTH/OUTLINE NOT STATED"},
                {"label": "4 - M20 8.8/S", "value": "4 - M20 8.8/S BOLTS",
                 "status": "COUNT/TYPE STATED — POSITIONS AND COMPONENT "
                           "ALLOCATION NOT STATED"},
                {"label": "6 FWAR", "value": "6 FWAR",
                 "status": "SIZE/TYPE STATED — LOCATION/EXTENT NOT STATED"},
                {"label": "STIFFENER", "value": "10mm STIFFENER PL EACH SIDE",
                 "status": "THICKNESS STATED — OUTLINE/QUANTITY NOT STATED"},
                {"label": "100 CRS", "value": "BALUSTRADE AT 100 CRS",
                 "status": "REFERENCE TEXT — NOT A PLATE DIMENSION"},
            ],
            "note": (
                "This is an evidence table, not a material schedule or a "
                "component allocation."),
        },
        {
            "panel_id": "PANEL-MISSING",
            "kind": "TABLE",
            "title": "MISSING INFORMATION — DRAWING REFUSED",
            "rows": [],
            "note": "Rows are filled from the gap register.",
        },
        {
            "panel_id": "PANEL-PROVENANCE",
            "kind": "TABLE",
            "title": "PROVENANCE",
            "rows": [
                {"label": "M1.27 MODEL", "value": model["fingerprint"],
                 "status": "ACCEPTED"},
                {"label": "M1.26 DETAIL", "value": SUBJECT_DETAIL_ID,
                 "status": "ACCEPTED"},
                {"label": "SOURCE PDF", "value": EXPECTED_SOURCE_SHA256,
                 "status": "VERIFIED"},
                {"label": "D38 CROP", "value": EXPECTED_D38_CROP_SHA256,
                 "status": "VERIFIED"},
                {"label": "COMPONENT", "value": SUBJECT_COMPONENT_ID,
                 "status": "SOURCE RECORD"},
                {"label": "CONNECTION", "value": SUBJECT_CONNECTION_ID,
                 "status": "SOURCE RECORD"},
                {"label": "ASSEMBLY", "value": SUBJECT_ASSEMBLY_ID,
                 "status": "MACHINE PROPOSAL"},
                {"label": "HUMAN DECISIONS", "value": "0",
                 "status": "NONE"},
            ],
        },
    ]
    for panel in panels:
        panel.update(_new_review_fields())
    gaps = _build_gaps(component, connection, detail)
    panels[2]["rows"] = [
        {"label": gap["gap_id"], "value": gap["required_information"],
         "status": gap["category"]} for gap in gaps]
    refused_views = [
        {"view_type": "MEMBER_ELEVATION",
         "reason": "No member cut length exists.",
         "gap_ids": ["DRW-GAP-D38-008"]},
        {"view_type": "PLAN",
         "reason": "The detail is not bound to a plan occurrence or plan "
                   "location.",
         "gap_ids": ["DRW-GAP-D38-001", "DRW-GAP-D38-002"]},
        {"view_type": "SIDE",
         "reason": "No measured side-view geometry exists.",
         "gap_ids": ["DRW-GAP-D38-009"]},
        {"view_type": "SECTION",
         "reason": "No section line, section location or section orientation "
                   "is stated.",
         "gap_ids": ["DRW-GAP-D38-009", "DRW-GAP-D38-012"]},
        {"view_type": "CONNECTION_DETAIL",
         "reason": "Member arrangement is qualitative; hole positions, weld "
                   "extents and component allocation are missing.",
         "gap_ids": ["DRW-GAP-D38-003", "DRW-GAP-D38-005",
                     "DRW-GAP-D38-006", "DRW-GAP-D38-009"]},
    ]
    refused_features = [
        {"feature": "HOLE_CIRCLES", "reason": "No hole positions, gauge or "
         "edge distances.", "gap_ids": ["DRW-GAP-D38-003",
         "DRW-GAP-D38-004"]},
        {"feature": "BOLT_SYMBOLS", "reason": "No bolt positions and no "
         "component allocation.", "gap_ids": ["DRW-GAP-D38-005"]},
        {"feature": "WELD_SYMBOLS", "reason": "No weld location or extent.",
         "gap_ids": ["DRW-GAP-D38-006"]},
        {"feature": "MEMBER_GEOMETRY", "reason": "No member lengths or "
         "measured connection geometry.", "gap_ids": ["DRW-GAP-D38-008",
         "DRW-GAP-D38-009"]},
        {"feature": "SECONDARY_PLATE_VIEW", "reason": "250x10 PL length is "
         "not stated.", "gap_ids": ["DRW-GAP-D38-010"]},
        {"feature": "STIFFENER_VIEW", "reason": "Stiffener outline and "
         "quantity are not stated.", "gap_ids": ["DRW-GAP-D38-011"]},
        {"feature": "MATERIAL_SCHEDULE", "reason": "Material grade, quantity "
         "and cut length are not stated.", "gap_ids": ["DRW-GAP-D38-007",
         "DRW-GAP-D38-013"]},
        {"feature": "FABRICATION_MARKS", "reason": "No fabrication mark or "
         "quantity is stated.", "gap_ids": ["DRW-GAP-D38-013"]},
        {"feature": "ENGINEERING_SCALE", "reason": "Source scale text is not "
         "verified for measurement; drawing is NTS.", "gap_ids":
         ["DRW-GAP-D38-012", "DRW-GAP-D38-015"]},
    ]
    drawing = {
        "draft_review": {
            "drawing_id": DRAWING_ID,
            **_new_review_fields(),
        },
        "sheet": {
            "size": "A3",
            "orientation": "landscape",
            "width_mm": 420.0,
            "height_mm": 297.0,
            "scale": "NTS",
            "scale_note": (
                "Presentation fit only.  The source detail prints 1:10, but "
                "that scale is not used for measurement."),
            "units": "AS WRITTEN",
            "unit_assertion": None,
        },
        "title_block": {
            "drawing_number": DRAWING_NUMBER,
            "drawing_id": DRAWING_ID,
            "revision": DRAWING_REVISION,
            "date": DRAWING_DATE,
            "drawn_by": "STEELSPEC",
            "checked_by": "—",
            "scope": "CONTROLLED PARTIAL PRESENTATION DRAFT",
            "component_id": SUBJECT_COMPONENT_ID,
            "detail_id": SUBJECT_DETAIL_ID,
            "connection_id": SUBJECT_CONNECTION_ID,
            "member_marks": list(SUBJECT_MARKS),
            "material": "NOT OBSERVED",
            "status": "REFUSED — NOT A FABRICATION DRAWING",
            "sheet": "1 OF 1",
        },
        "views": [{
            "view_id": "VIEW-001",
            "view_type": "PLATE_ELEVATION",
            "title": "END PLATE ELEVATION — PRESENTATION ONLY",
            "status": "SUPPORTED_PARTIAL_PRESENTATION",
            "source_basis": "THREE_DIMENSION_PLATE_DESIGNATION",
            "source_dimensions": {
                "dimension_1_text": d1,
                "dimension_2_text": d2,
                "dimension_3_text": d3,
                "unit": None,
                "orientation_asserted": False,
                "thickness_asserted": False,
                "designation_text": component.get("designation_text"),
            },
            "presentation": {
                "origin_mm": [origin_x, origin_y],
                "scale_mm_per_source_unit": scale,
                "width_mm": width_mm,
                "height_mm": height_mm,
                "engineering_scale": False,
                "orientation_note": (
                    f"{d1} is drawn horizontally and {d2} vertically for "
                    "presentation only; the source does not state which is "
                    "horizontal."),
            },
            "primitives": primitives,
            "dimensions": dimensions,
            "annotations": annotations,
            "refused_features": refused_features,
            "refused_views": refused_views,
        }],
        "panels": panels,
        "refused_views": refused_views,
        "refused_features": refused_features,
        "notes": [
            "The plate outline is derived presentation geometry, not a "
            "measured fabrication outline.",
            "No hole, bolt, weld, member, section or material-schedule "
            "geometry is drawn.",
            "The only dimension values are the three numbers in the source "
            "plate designation; no unit is assumed.",
            "The source detail is embedded only as evidence and is labelled "
            "as such.",
        ],
    }

    traceability = []
    traceability.append(_trace_entry(
        "TR-VIEW-001", "VIEW-001", "VIEW",
        "DERIVED_PRESENTATION_GEOMETRY", trace_chain,
        "Presentation view layout only; no fabrication authority."))
    for primitive in primitives:
        traceability.append(_trace_entry(
            "TR-P-001", primitive["primitive_id"], primitive["kind"],
            primitive["source_type"], trace_chain,
            primitive["derivation"]))
    for dimension in dimensions:
        traceability.append(_trace_entry(
            f"TR-{dimension['dimension_id']}", dimension["dimension_id"],
            dimension["kind"], dimension["source_type"], trace_chain,
            "Dimension value is source text; dimension-line placement and "
            "extension lines are derived presentation geometry."))
    annotation_chains = {
        "ANN-001": trace_chain,
        "ANN-002": weld_chain,
        "ANN-003": gap_chain,
        "ANN-004": scale_chain,
    }
    for annotation in annotations:
        traceability.append(_trace_entry(
            f"TR-{annotation['annotation_id']}",
            annotation["annotation_id"], annotation["kind"],
            annotation["source_type"],
            annotation_chains.get(annotation["annotation_id"], trace_chain),
            "Annotation text is source text or an explicit refusal note; "
            "placement is derived presentation geometry.",
            status="PENDING_REVIEW"))
    panel_chains = {
        "PANEL-SOURCE": source_panel_chain,
        "PANEL-CONNECTION": connection_chain,
        "PANEL-MISSING": gap_chain,
        "PANEL-PROVENANCE": provenance_chain,
    }
    for panel in panels:
        traceability.append(_trace_entry(
            f"TR-{panel['panel_id']}", panel["panel_id"], panel["kind"],
            "SOURCE_EXPLICIT_TEXT" if panel["panel_id"] != "PANEL-MISSING"
            else "MISSING_INFORMATION",
            panel_chains.get(panel["panel_id"], trace_chain),
            "Evidence panel; no fabrication geometry."))
    for gap in gaps:
        traceability.append(_trace_entry(
            f"TR-{gap['gap_id']}", gap["gap_id"], "GAP",
            "MISSING_INFORMATION", gap_chain, gap["why_missing"]))
    traceability.append(_trace_entry(
        "TR-TITLE-BLOCK", "TITLE-BLOCK", "TITLE_BLOCK",
        "SOURCE_EXPLICIT_TEXT", title_chain,
        "Title-block identity and provenance are printed from the drawing "
        "model; status is a refusal, not an approval."))

    ledger = empty_ledger()
    review_targets = _review_targets(drawing, gaps)
    review = {
        "schema": "steelspec-controlled-drawing-review-1",
        "version": VERSION,
        "status_vocabulary": copy.deepcopy(STATUS_VOCABULARY),
        "status_separation": {
            "MACHINE_OBSERVATION": {
                "count": 8,
                "note": "Accepted M1.27/M1.26/source readings used here.",
            },
            "MACHINE_PROPOSAL": {
                "count": sum(
                    1 for item in traceability
                    if item["element_kind"] != "GAP"),
                "note": "Drawing views, dimensions, annotations and panels "
                        "are machine proposals; all PENDING_REVIEW.  Gaps are "
                        "missing-information records, not proposals.",
            },
            "DERIVED_PRESENTATION_GEOMETRY": {
                "count": sum(
                    1 for item in traceability
                    if item["source_type"] ==
                    "DERIVED_PRESENTATION_GEOMETRY"),
                "note": "Presentation only; no fabrication authority.",
            },
            "REVIEWER_DECISION": {"count": 0, "reviewers": []},
            "CONFIRMED_INFORMATION": {"count": 0},
            "ENGINEERING_APPROVAL": {
                "value": False,
                "note": "Never inferred.",
            },
        },
        "inputs": {
            "m1_25": {"decision_count": 0},
            "m1_26": {"decision_count": 0},
            "m1_27": copy.deepcopy(verified["m1_27"]["ledger"]),
            "m1_27_evidence": {
                "fingerprint": model.get("fingerprint"),
                "engineering_approval": False,
                "fabrication_ready": False,
            },
        },
        "m1_28_ledger": ledger,
        "target_index": review_targets,
        "decision_count": 0,
        "reviewers": [],
        "confirmed_information_count": 0,
        "engineering_approval": False,
        "fabrication_ready": False,
        "statement": (
            "Machine observations, derived presentation geometry, reviewer "
            "decisions, confirmed information and engineering approval are "
            "separate.  A drawing review is not an engineering approval."),
    }

    accounting = {
        "connections_assessed": readiness["connection_count"],
        "components_assessed": readiness["component_count"],
        "fabrication_drawing_supported_connections": readiness[
            "fabrication_drawing_supported_connections"],
        "fabrication_drawing_supported_components": readiness[
            "fabrication_drawing_supported_components"],
        "partial_presentation_outline_components": readiness[
            "partial_presentation_outline_component_count"],
        "selected_component": SUBJECT_COMPONENT_ID,
        "views_generated": 1,
        "views_refused": len(refused_views),
        "dimensions_generated": len(dimensions),
        "annotations_generated": len(annotations),
        "panels": len(panels),
        "traceability_entries": len(traceability),
        "gaps": len(gaps),
        "refused_features": len(refused_features),
        "holes_drawn": 0,
        "bolt_symbols_drawn": 0,
        "weld_symbols_drawn": 0,
        "material_schedule_rows": 0,
        "reviewer_decisions": 0,
        "fabrication_drawing_generated": False,
        "partial_presentation_draft_generated": True,
        "engineering_approval": False,
        "fabrication_ready": False,
        "a007_used_as_generation_input": False,
    }

    drawing_model = {
        "schema": SCHEMA,
        "version": VERSION,
        "milestone": MILESTONE,
        "generated_at_utc": generated_at_utc or _now(),
        "source": copy.deepcopy(source),
        "input_m1_27": copy.deepcopy(verified["m1_27"]),
        "input_chain": {
            "m1_27_fingerprint": model.get("fingerprint"),
            "m1_26_fingerprint": m127.EXPECTED_INPUTS["m1_26"][
                "fingerprint"],
            "m1_25_fingerprint": m127.EXPECTED_INPUTS["m1_25"][
                "fingerprint"],
            "m1_24_fingerprint": m127.EXPECTED_INPUTS["m1_24"][
                "fingerprint"],
            "m1_23_fingerprint": m127.EXPECTED_INPUTS["m1_23"][
                "fingerprint"],
            "a007_used_as_generation_input": False,
        },
        "drawing_id": DRAWING_ID,
        "drawing_number": DRAWING_NUMBER,
        "revision": DRAWING_REVISION,
        "drawing_date": DRAWING_DATE,
        "drawing_status": DRAWING_STATUS_REFUSED,
        "draft_status": DRAFT_STATUS_PARTIAL,
        "fabrication_drawing_generated": False,
        "partial_presentation_draft_generated": True,
        "readiness": {
            "gate": readiness["gate"],
            "selected_subject": readiness["selected_subject"],
            "connection_count": readiness["connection_count"],
            "component_count": readiness["component_count"],
            "fabrication_drawing_supported_connections": readiness[
                "fabrication_drawing_supported_connections"],
            "fabrication_drawing_supported_components": readiness[
                "fabrication_drawing_supported_components"],
            "partial_presentation_outline_connection_count": readiness[
                "partial_presentation_outline_connection_count"],
            "partial_presentation_outline_component_count": readiness[
                "partial_presentation_outline_component_count"],
        },
        "subject": {
            "subject_type": "CONNECTION_COMPONENT",
            "component_id": SUBJECT_COMPONENT_ID,
            "component_class": component.get("component_class"),
            "designation_text": component.get("designation_text"),
            "detail_id": SUBJECT_DETAIL_ID,
            "connection_id": SUBJECT_CONNECTION_ID,
            "connection_integration_id":
                SUBJECT_CONNECTION_INTEGRATION_ID,
            "assembly_id": SUBJECT_ASSEMBLY_ID,
            "member_marks": list(SUBJECT_MARKS),
            "member_sections": [
                item.get("value") for item in
                (detail.get("engineering_fields") or {}).get(
                    "sections", [])],
            "connection_type": connection.get("connection_type", {}).get(
                "value"),
            "structural_role": connection.get("structural_role", {}).get(
                "value"),
            "occurrence_binding_status": "UNRESOLVED",
            "structural_location_assigned": False,
            "candidate_member_occurrences": copy.deepcopy(
                connection.get("participating_member_occurrences") or []),
            "candidate_interfaces": copy.deepcopy(
                (connection.get("structural_location") or {}).get(
                    "candidate_interfaces") or []),
            "assembly_status": assembly.get("assembly_status"),
            "assembly_established": assembly.get("assembly_established"),
            "source_detail": {
                "detail_id": detail.get("detail_id"),
                "detail_number": detail.get("detail_number"),
                "drawing_sheet": detail.get("drawing_sheet"),
                "drawing_revision": detail.get("drawing_revision"),
                "page": detail.get("page"),
                "scale_text": detail.get("scale_text"),
                "view_relationship": copy.deepcopy(
                    detail.get("view_relationship")),
                "source_region_normalized_top_origin": copy.deepcopy(
                    detail.get("source_region_normalized_top_origin")),
                "crop_file": str(M1_27_D38_CROP),
                "crop_sha256": EXPECTED_D38_CROP_SHA256,
            },
            "source_text": source_text,
            "component_properties": copy.deepcopy(
                component.get("properties") or {}),
            "component_missing_properties": list(
                component.get("missing_properties") or []),
            "source_m1_27_gap_ids": list(
                component.get("gap_ids") or []),
        },
        "evidence": {
            "source_supported": [
                {"id": "EV-001", "text": component.get("designation_text"),
                 "source": "M1.26 engineering_fields.plates[1]",
                 "status": "SOURCE TEXT"},
                {"id": "EV-002", "text": "6 FWAR",
                 "source": "M1.26 engineering_fields.welds[0]",
                 "status": "SOURCE TEXT — LOCATION/EXTENT MISSING"},
                {"id": "EV-003", "text": "B15, B16, B17",
                 "source": "M1.26 engineering_fields.marks",
                 "status": "SOURCE TEXT — OCCURRENCE UNBOUND"},
                {"id": "EV-004", "text": "S401 DETAIL 38 / 1:10",
                 "source": "M1.26 title/view relationship",
                 "status": "SOURCE TEXT — VIEW TYPE AMBIGUOUS"},
            ],
            "reviewer_confirmed": [],
            "derived_presentation": [
                {"id": "DP-001", "text": "250 x 240 plate elevation",
                 "derivation": "Three-number plate designation",
                 "fabrication_authority": False},
                {"id": "DP-002", "text": "Dimension-line and extension-line "
                 "placement", "derivation": "Presentation layout",
                 "fabrication_authority": False},
                {"id": "DP-003", "text": "Thickness leader placement",
                 "derivation": "Presentation layout",
                 "fabrication_authority": False},
            ],
            "missing": [
                {"key": key, "description": description}
                for key, description in MANDATORY_FABRICATION_INPUTS
                if not d38_assessment["provided"].get(key)],
            "unresolved": [
                "Which plan occurrence of B15/B16/B17 participates",
                "Whether the 4 - M20 bolts belong to the end plate or the "
                "250x10 PL",
                "Weld location and extent for 6 FWAR",
                "Material grade",
                "Member cut lengths and measured connection geometry",
                "View type and verified engineering scale",
                "Component quantity and fabrication marks",
                "Reviewer confirmation",
            ],
        },
        "drawing": drawing,
        "traceability": traceability,
        "fabrication_information_gap_register": {
            "schema": "steelspec-controlled-drawing-gap-register-1",
            "version": VERSION,
            "drawing_gaps": gaps,
            "source_m1_27_gap_ids": sorted({
                gap_id for gap in gaps
                for gap_id in gap["source_m1_27_gap_ids"]}),
            "summary": {
                "drawing_gap_count": len(gaps),
                "blocking_gap_count": sum(
                    1 for gap in gaps if gap["blocking_fabrication"]),
                "source_m1_27_gap_count": len(sorted({
                    gap_id for gap in gaps
                    for gap_id in gap["source_m1_27_gap_ids"]})),
                "fabrication_drawing_blocked": True,
            },
        },
        "review": review,
        "limitations": [
            "The plate outline is derived presentation geometry from a "
            "three-number source designation.  It is not a measured "
            "fabrication outline and no unit is assumed.",
            "No hole, bolt, weld, member, section or material-schedule "
            "geometry is drawn because the required evidence is missing.",
            "The source detail is not bound to a plan occurrence or plan "
            "location.  Nearby interfaces are proximity only.",
            "The source detail contains visual bolt circles, but their "
            "positions and diameters were not extracted or dimensioned.",
            "A rendered PDF is not evidence of engineering correctness.",
            "No engineering approval and no fabrication readiness are "
            "asserted.",
            "A007 was not used as generation input.",
        ],
        "accounting": accounting,
        "engineering_approval": False,
        "fabrication_ready": False,
    }
    drawing_model["fingerprint"] = model_fingerprint(drawing_model)
    return drawing_model


def _review_targets(drawing: Mapping[str, Any],
                    gaps: list[Mapping[str, Any]]) -> list[dict]:
    targets = [{
        "target_type": "DRAWING_DRAFT",
        "target_id": DRAWING_ID,
        "review_status": "PENDING_REVIEW",
        "confirmed": False,
    }]
    for view in drawing.get("views") or []:
        targets.append({
            "target_type": "DRAWING_VIEW",
            "target_id": view["view_id"],
            "review_status": "PENDING_REVIEW",
            "confirmed": False,
        })
        for dimension in view.get("dimensions") or []:
            targets.append({
                "target_type": "DRAWING_DIMENSION",
                "target_id": dimension["dimension_id"],
                "review_status": "PENDING_REVIEW",
                "confirmed": False,
            })
        for annotation in view.get("annotations") or []:
            targets.append({
                "target_type": "DRAWING_ANNOTATION",
                "target_id": annotation["annotation_id"],
                "review_status": "PENDING_REVIEW",
                "confirmed": False,
            })
    for panel in drawing.get("panels") or []:
        targets.append({
            "target_type": "DRAWING_PANEL",
            "target_id": panel["panel_id"],
            "review_status": "PENDING_REVIEW",
            "confirmed": False,
        })
    for gap in gaps:
        targets.append({
            "target_type": "DRAWING_GAP",
            "target_id": gap["gap_id"],
            "review_status": "PENDING_REVIEW",
            "confirmed": False,
        })
    return targets


# ---------------------------------------------------------------------------
# reviewer decisions
# ---------------------------------------------------------------------------


def empty_ledger() -> dict:
    ledger = {
        "schema": DECISION_SCHEMA,
        "version": DECISION_VERSION,
        "ledger_id": "M1.28-UNREVIEWED",
        "created_at_utc": None,
        "reviewer": None,
        "status": "NO_HUMAN_DECISIONS_RECORDED",
        "decisions": [],
    }
    ledger["fingerprint"] = ledger_fingerprint(ledger)
    return ledger


def _target_maps(model: Mapping[str, Any]) -> dict[str, set[str]]:
    return {
        "DRAWING_DRAFT": {model.get("drawing_id")},
        "DRAWING_VIEW": {
            view["view_id"] for view in
            (model.get("drawing") or {}).get("views") or []},
        "DRAWING_DIMENSION": {
            dimension["dimension_id"]
            for view in (model.get("drawing") or {}).get("views") or []
            for dimension in view.get("dimensions") or []},
        "DRAWING_ANNOTATION": {
            annotation["annotation_id"]
            for view in (model.get("drawing") or {}).get("views") or []
            for annotation in view.get("annotations") or []},
        "DRAWING_PANEL": {
            panel["panel_id"]
            for panel in (model.get("drawing") or {}).get("panels") or []},
        "DRAWING_GAP": {
            gap["gap_id"] for gap in (
                model.get("fabrication_information_gap_register") or {}
            ).get("drawing_gaps") or []},
    }


def validate_decision_ledger(ledger: Mapping[str, Any],
                             model: Mapping[str, Any]) -> list[str]:
    problems: list[str] = []
    if ledger.get("schema") != DECISION_SCHEMA:
        problems.append(f"ledger schema is {ledger.get('schema')!r}")
    if ledger.get("version") != DECISION_VERSION:
        problems.append(f"ledger version is {ledger.get('version')!r}")
    if ledger.get("fingerprint") != ledger_fingerprint(ledger):
        problems.append("ledger fingerprint does not match the payload")
    decisions = ledger.get("decisions") or []
    if not decisions and ledger.get("status") != \
            "NO_HUMAN_DECISIONS_RECORDED":
        problems.append(
            "empty ledger status is not NO_HUMAN_DECISIONS_RECORDED")
    if decisions and ledger.get("status") != "HUMAN_DECISIONS_RECORDED":
        problems.append(
            "non-empty ledger status is not HUMAN_DECISIONS_RECORDED")
    targets = _target_maps(model)
    dimension_values = {
        dimension["dimension_id"]: dimension["value_text"]
        for view in (model.get("drawing") or {}).get("views") or []
        for dimension in view.get("dimensions") or []}
    seen_decisions: set[str] = set()
    seen_events: set[str] = set()
    for index, event in enumerate(decisions):
        label = f"decision[{index}]"
        did = event.get("decision_id")
        eid = event.get("review_event_id")
        if not did:
            problems.append(f"{label}: missing decision_id")
        elif did in seen_decisions:
            problems.append(f"{label}: duplicate decision_id {did}")
        seen_decisions.add(did)
        if not eid:
            problems.append(f"{label}: missing review_event_id")
        elif eid in seen_events:
            problems.append(f"{label}: duplicate review_event_id {eid}")
        seen_events.add(eid)
        target_type = event.get("target_type")
        if target_type not in DECISION_TYPES:
            problems.append(f"{label}: unknown target_type {target_type!r}")
            continue
        target_id = event.get("target_id")
        if target_id not in targets[target_type]:
            problems.append(
                f"{label}: target {target_id!r} is not a "
                f"{target_type} target")
        decision = event.get("decision")
        if decision not in DECISION_VALUES:
            problems.append(f"{label}: unknown decision {decision!r}")
        if not str(event.get("reviewer") or "").strip():
            problems.append(f"{label}: missing reviewer")
        try:
            parsed_time = datetime.fromisoformat(
                str(event.get("reviewed_at_utc")).replace("Z", "+00:00"))
            if parsed_time.tzinfo is None:
                problems.append(f"{label}: reviewed_at_utc lacks timezone")
        except (TypeError, ValueError):
            problems.append(f"{label}: missing/invalid reviewed_at_utc")
        if not str(event.get("reason") or "").strip():
            problems.append(f"{label}: missing reason")
        if "previous_value" not in event:
            problems.append(f"{label}: missing previous_value")
        evidence = event.get("source_evidence")
        if not isinstance(evidence, list) or not evidence:
            problems.append(f"{label}: missing source_evidence")
        else:
            for evidence_index, entry in enumerate(evidence):
                if not isinstance(entry, Mapping):
                    problems.append(
                        f"{label}: source_evidence[{evidence_index}] is not "
                        "an object")
                    continue
                if not (entry.get("text") or entry.get("ref")
                        or entry.get("sha256")):
                    problems.append(
                        f"{label}: source_evidence[{evidence_index}] lacks "
                        "text/ref/sha256")
        approved = event.get("approved_value")
        if decision in ("CONFIRM", "CORRECT") and approved is None:
            problems.append(f"{label}: approved_value required")
        if event.get("engineering_approval") is True:
            problems.append(
                f"{label}: engineering approval may not be set")
        if event.get("fabrication_ready") is True:
            problems.append(
                f"{label}: fabrication readiness may not be set")
        if isinstance(approved, Mapping):
            if approved.get("engineering_approval") is True:
                problems.append(
                    f"{label}: approved_value may not grant engineering "
                    "approval")
            if approved.get("fabrication_ready") is True:
                problems.append(
                    f"{label}: approved_value may not grant fabrication "
                    "readiness")
        if target_type == "DRAWING_DIMENSION" and \
                isinstance(approved, Mapping) and "value_text" in approved:
            expected = dimension_values.get(target_id)
            if approved.get("value_text") != expected:
                problems.append(
                    f"{label}: a reviewer may correct presentation, not the "
                    f"source dimension value {expected!r}")
        if target_type == "DRAWING_GAP" and isinstance(approved, Mapping):
            status = approved.get("status")
            if status is not None and status not in (
                    "OPEN", "CLARIFICATION_REQUESTED", "CLOSED_BY_REVIEW"):
                problems.append(f"{label}: invalid gap status {status!r}")
    return problems


def apply_decisions(model: dict, ledger: Mapping[str, Any]) -> None:
    by_target: dict[tuple[str, str], list[dict]] = {}
    for event in ledger.get("decisions") or []:
        by_target.setdefault(
            (event.get("target_type"), event.get("target_id")),
            []).append(event)

    def apply(collection: list[dict], target_type: str, key: str) -> None:
        for item in collection:
            events = by_target.get((target_type, item.get(key)))
            if not events:
                continue
            events = sorted(events, key=lambda e: e.get(
                "reviewed_at_utc", ""))
            latest = events[-1]
            item["review_history"] = copy.deepcopy(events)
            item["review_decision"] = copy.deepcopy(latest)
            item["reviewed_value"] = copy.deepcopy(
                latest.get("approved_value"))
            item["review_status"] = DECISION_STATUS_MAP.get(
                latest.get("decision"), "UNRESOLVED")
            item["confirmed"] = latest.get("decision") in (
                "CONFIRM", "CORRECT")
            if target_type == "DRAWING_DRAFT":
                item["reviewer_accepted_draft"] = item["confirmed"]
                item["fabrication_ready"] = False
                item["engineering_approval"] = False
            if target_type == "DRAWING_GAP":
                approved = latest.get("approved_value")
                if isinstance(approved, Mapping) and approved.get("status"):
                    item["status"] = approved["status"]
                item["blocking_fabrication"] = True

    drawing = model.get("drawing") or {}
    draft = drawing.setdefault("draft_review", {
        "drawing_id": model["drawing_id"], **_new_review_fields()})
    apply([draft], "DRAWING_DRAFT", "drawing_id")
    for view in drawing.get("views") or []:
        apply([view], "DRAWING_VIEW", "view_id")
        apply(view.get("dimensions") or [], "DRAWING_DIMENSION",
              "dimension_id")
        apply(view.get("annotations") or [], "DRAWING_ANNOTATION",
              "annotation_id")
    apply(drawing.get("panels") or [], "DRAWING_PANEL", "panel_id")
    apply((model.get("fabrication_information_gap_register") or {}).get(
        "drawing_gaps") or [], "DRAWING_GAP", "gap_id")

    decisions = ledger.get("decisions") or []
    confirmed = sum(1 for d in decisions
                    if d.get("decision") in ("CONFIRM", "CORRECT"))
    review = model.setdefault("review", {})
    review["m1_28_ledger"] = copy.deepcopy(ledger)
    review["decision_count"] = len(decisions)
    review["reviewers"] = sorted({
        d.get("reviewer") for d in decisions if d.get("reviewer")})
    review["confirmed_information_count"] = confirmed
    review["status_separation"]["REVIEWER_DECISION"] = {
        "count": len(decisions),
        "reviewers": review["reviewers"],
        "statuses": [DECISION_STATUS_MAP.get(d.get("decision"),
                                              "UNRESOLVED")
                     for d in decisions],
    }
    review["status_separation"]["CONFIRMED_INFORMATION"] = {
        "count": confirmed,
        "note": "Reviewer-accepted drawing elements only; not engineering "
                "approval.",
    }
    review["engineering_approval"] = False
    review["fabrication_ready"] = False
    model["engineering_approval"] = False
    model["fabrication_ready"] = False
    model["accounting"]["reviewer_decisions"] = len(decisions)
    model["accounting"]["engineering_approval"] = False
    model["accounting"]["fabrication_ready"] = False
    _refresh_target_index(model)


def _refresh_target_index(model: dict) -> None:
    drawing = model.get("drawing") or {}
    targets = []
    draft = drawing.get("draft_review") or {}
    targets.append({
        "target_type": "DRAWING_DRAFT",
        "target_id": model.get("drawing_id"),
        "review_status": draft.get("review_status", "PENDING_REVIEW"),
        "confirmed": draft.get("confirmed", False),
    })
    for view in drawing.get("views") or []:
        targets.append({
            "target_type": "DRAWING_VIEW",
            "target_id": view.get("view_id"),
            "review_status": view.get("review_status", "PENDING_REVIEW"),
            "confirmed": view.get("confirmed", False),
        })
        for dimension in view.get("dimensions") or []:
            targets.append({
                "target_type": "DRAWING_DIMENSION",
                "target_id": dimension.get("dimension_id"),
                "review_status": dimension.get(
                    "review_status", "PENDING_REVIEW"),
                "confirmed": dimension.get("confirmed", False),
            })
        for annotation in view.get("annotations") or []:
            targets.append({
                "target_type": "DRAWING_ANNOTATION",
                "target_id": annotation.get("annotation_id"),
                "review_status": annotation.get(
                    "review_status", "PENDING_REVIEW"),
                "confirmed": annotation.get("confirmed", False),
            })
    for panel in drawing.get("panels") or []:
        targets.append({
            "target_type": "DRAWING_PANEL",
            "target_id": panel.get("panel_id"),
            "review_status": panel.get("review_status", "PENDING_REVIEW"),
            "confirmed": panel.get("confirmed", False),
        })
    for gap in (model.get("fabrication_information_gap_register") or {}).get(
            "drawing_gaps") or []:
        targets.append({
            "target_type": "DRAWING_GAP",
            "target_id": gap.get("gap_id"),
            "review_status": gap.get("review_status", "PENDING_REVIEW"),
            "confirmed": gap.get("confirmed", False),
        })
    review = model.setdefault("review", {})
    review["target_index"] = targets
    review["confirmed_information_count"] = sum(
        1 for target in targets if target["confirmed"])


def build_model(decisions_path: str | Path | None = None,
                generated_at_utc: str | None = None) -> dict:
    verified = load_and_verify_inputs()
    readiness = build_readiness(verified["model"])
    model = build_drawing_model(
        verified=verified, generated_at_utc=generated_at_utc,
        readiness=readiness)
    if decisions_path is not None:
        supplied = _load(decisions_path)
        supplied.setdefault("schema", DECISION_SCHEMA)
        supplied.setdefault("version", DECISION_VERSION)
        supplied.setdefault("ledger_id", "M1.28-REVIEW")
        supplied.setdefault(
            "status",
            "HUMAN_DECISIONS_RECORDED" if supplied.get("decisions")
            else "NO_HUMAN_DECISIONS_RECORDED")
        supplied["fingerprint"] = ledger_fingerprint(supplied)
        problems = validate_decision_ledger(supplied, model)
        model["review_ledger_validation"] = {
            "valid": not problems, "problems": problems}
        if problems:
            raise ReadinessError(
                "review ledger is invalid: " + "; ".join(problems[:5]))
        apply_decisions(model, supplied)
        model["fingerprint"] = model_fingerprint(model)
    return model


# ---------------------------------------------------------------------------
# schema
# ---------------------------------------------------------------------------


def drawing_model_schema() -> dict:
    string = {"type": "string"}
    nullable_string = {"type": ["string", "null"]}
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://steelspec.local/schemas/"
               "steelspec-controlled-fabrication-drawing-1.json",
        "title": "SteelSpec controlled fabrication drawing model",
        "type": "object",
        "required": [
            "schema", "version", "milestone", "generated_at_utc", "source",
            "input_m1_27", "input_chain", "drawing_id", "drawing_number",
            "revision", "drawing_status", "draft_status",
            "fabrication_drawing_generated",
            "partial_presentation_draft_generated", "readiness", "subject",
            "evidence", "drawing", "traceability",
            "fabrication_information_gap_register", "review", "limitations",
            "accounting", "engineering_approval", "fabrication_ready",
            "fingerprint",
        ],
        "properties": {
            "schema": {"const": SCHEMA},
            "version": {"const": VERSION},
            "milestone": {"const": MILESTONE},
            "generated_at_utc": string,
            "source": {
                "type": "object",
                "required": ["sha256", "size_bytes", "page_count",
                             "identity_verified"],
            },
            "input_m1_27": {
                "type": "object",
                "required": ["sha256", "fingerprint", "schema"],
            },
            "input_chain": {
                "type": "object",
                "required": ["m1_27_fingerprint",
                             "a007_used_as_generation_input"],
                "properties": {
                    "a007_used_as_generation_input": {"const": False},
                },
            },
            "drawing_id": string,
            "drawing_number": string,
            "revision": string,
            "drawing_date": string,
            "drawing_status": {"enum": list(DRAWING_STATUSES)},
            "draft_status": {"enum": list(DRAFT_STATUSES)},
            "fabrication_drawing_generated": {"const": False},
            "partial_presentation_draft_generated": {"type": "boolean"},
            "readiness": {
                "type": "object",
                "required": ["gate", "selected_subject",
                             "connection_count", "component_count"],
            },
            "subject": {
                "type": "object",
                "required": [
                    "subject_type", "component_id", "designation_text",
                    "detail_id", "connection_id", "member_marks",
                    "designation_text", "occurrence_binding_status",
                    "structural_location_assigned", "source_detail"],
            },
            "evidence": {
                "type": "object",
                "required": ["source_supported", "reviewer_confirmed",
                             "derived_presentation", "missing",
                             "unresolved"],
            },
            "drawing": {
                "type": "object",
                "required": ["sheet", "title_block", "views", "panels",
                             "refused_views", "refused_features", "notes"],
            },
            "traceability": {"type": "array"},
            "pdf": {
                "type": "object",
                "required": ["file", "sha256", "size_bytes", "page_count",
                             "page_size", "fabrication_drawing"],
                "properties": {
                    "fabrication_drawing": {"const": False},
                },
            },
            "fabrication_information_gap_register": {
                "type": "object",
                "required": ["drawing_gaps", "summary"],
            },
            "review": {
                "type": "object",
                "required": ["status_vocabulary", "status_separation",
                             "inputs", "m1_28_ledger", "target_index",
                             "decision_count", "engineering_approval",
                             "fabrication_ready"],
            },
            "limitations": {"type": "array", "items": string},
            "accounting": {"type": "object"},
            "engineering_approval": {"const": False},
            "fabrication_ready": {"const": False},
            "fingerprint": string,
        },
    }


def decision_schema() -> dict:
    string = {"type": "string"}
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://steelspec.local/schemas/"
               "steelspec-controlled-drawing-decisions-1.json",
        "title": "SteelSpec controlled drawing review decisions",
        "type": "object",
        "required": ["schema", "version", "ledger_id", "status",
                     "decisions", "fingerprint"],
        "properties": {
            "schema": {"const": DECISION_SCHEMA},
            "version": {"const": DECISION_VERSION},
            "ledger_id": string,
            "status": {"enum": ["NO_HUMAN_DECISIONS_RECORDED",
                                "HUMAN_DECISIONS_RECORDED"]},
            "decisions": {"type": "array"},
            "fingerprint": string,
        },
    }
