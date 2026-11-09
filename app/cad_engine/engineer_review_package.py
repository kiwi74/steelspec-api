"""M1.30 — engineer review package for S401 Detail 38.

The package turns the accepted M1.29 evidence closure into a structured human
review workflow.  It asks separate questions A–G, records candidate
interpretations, and provides a decision ledger with strict validation.

It never manufactures a reviewer decision, never grants formal engineering
approval, and never makes the fabrication drawing generation gate pass by
itself.  An empty real ledger leaves the gate REFUSED.
"""
from __future__ import annotations

import copy
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from app.cad_engine import detail38_evidence_closure as dec

SCHEMA = "steelspec-engineer-review-package-1"
VERSION = "1.0.0"
MILESTONE = "M1.30"
DECISION_SCHEMA = "steelspec-engineer-review-decisions-1"
DECISION_VERSION = "1.0.0"

REPO = Path("/Users/chad/Downloads/steelspec-api")
SOURCE_PATH = dec.SOURCE_PATH
M1_29_MODEL_PATH = Path("/tmp/m1_29/evidence_closure_model.json")
M1_29_MANIFEST_PATH = Path("/tmp/m1_29/file_change_manifest.json")
M1_28_MODEL_PATH = dec.M1_28_MODEL_PATH
M1_28_PDF_PATH = dec.M1_28_PDF_PATH
M1_27_MODEL_PATH = dec.M1_27_MODEL_PATH
A007_SPEC_PATH = dec.A007_SPEC_PATH

EXPECTED_M1_29 = {
    "file": str(M1_29_MODEL_PATH),
    "sha256":
        "edb7f41708ddb31518b29c9a72bbc3a706a5e2c448cfc64c25c580f9d5043a51",
    "fingerprint":
        "3aa34340583b09ce83c7e13d376e6cc650655b5ba327a4f941f6ada64f6a4fe1",
    "manifest_sha256":
        "48bf9dea21d55a61b453698dbd70d0fe88b5d405164a4745898a33e73faf574d",
}
EXPECTED_M1_28 = dec.EXPECTED_M1_28
EXPECTED_M1_27 = dec.EXPECTED_M1_27
EXPECTED_SOURCE_SHA256 = dec.EXPECTED_SOURCE_SHA256

DECISION_VALUES = ("CONFIRM", "CORRECT", "REJECT", "NOT_APPLICABLE",
                   "UNKNOWN", "DEFER")
REVIEWER_ROLES = ("REVIEWER", "STEEL_DETAILER", "ENGINEER")
DECISION_STATUS_MAP = {
    "CONFIRM": "CONFIRMED",
    "CORRECT": "CORRECTED",
    "REJECT": "REJECTED",
    "NOT_APPLICABLE": "NOT_APPLICABLE",
    "UNKNOWN": "UNKNOWN",
    "DEFER": "DEFERRED",
}
CATEGORIES = (
    ("A", "Occurrence binding"),
    ("B", "Bolt allocation"),
    ("C", "End-plate geometry"),
    ("D", "Weld"),
    ("E", "Material"),
    ("F", "Member and connection dimensions"),
    ("G", "Fabrication identification"),
)
TARGET_TYPES = (
    "OCCURRENCE_BINDING",
    "BOLT_ALLOCATION",
    "END_PLATE_GEOMETRY",
    "END_PLATE_HOLES_APPLICABILITY",
    "END_PLATE_BOLTED_STATUS",
    "END_PLATE_HOLE_GEOMETRY",
    "WELD_INTERPRETATION",
    "WELD_LOCATION_EXTENT",
    "WELD_ADDITIONAL_INFORMATION",
    "MATERIAL_GRADE",
    "MEMBER_DIMENSIONS",
    "CONNECTION_DIMENSIONS",
    "MEASUREMENT_AUTHORIZATION",
    "FABRICATION_IDENTIFICATION",
    "VIEW_DEFINITION",
)
AUTHORITATIVE_TARGETS = {
    "MATERIAL_GRADE",
    "MEMBER_DIMENSIONS",
    "CONNECTION_DIMENSIONS",
    "VIEW_DEFINITION",
    "END_PLATE_HOLE_GEOMETRY",
    "MEASUREMENT_AUTHORIZATION",
}

STATUS_VOCABULARY = {
    "MACHINE_OBSERVATION": (
        "A source reading or visual observation from the accepted drawing "
        "set, with document/sheet/revision/page/crop provenance."),
    "MACHINE_PROPOSED_INTERPRETATION": (
        "A candidate interpretation proposed by SteelSpec.  It is not a fact "
        "and not engineering approval."),
    "HUMAN_REVIEWER_DECISION": (
        "A decision event supplied by a named reviewer in an exported ledger."),
    "ENGINEER_CONFIRMED_DESIGN_INFORMATION": (
        "Design information a named engineer explicitly confirmed or "
        "supplied from an authoritative source.  This is not formal "
        "engineering approval."),
    "FORMAL_ENGINEERING_APPROVAL": (
        "A suitably authorised engineer's formal approval.  Never inferred; "
        "always false in this package."),
    "FABRICATION_READINESS": (
        "Readiness to fabricate.  Never inferred; always false in this "
        "package."),
}


class ProvenanceError(RuntimeError):
    """Raised when an accepted input cannot be verified."""


class ReviewError(RuntimeError):
    """Raised when the review package cannot be built safely."""


def _canonical(payload: Any) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")


def model_fingerprint(model: Mapping[str, Any]) -> str:
    payload = {k: v for k, v in model.items()
               if k not in ("fingerprint", "generated_at_utc")}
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


def _review_fields() -> dict:
    return {
        "review_status": "PENDING_REVIEW",
        "review_history": [],
        "review_decision": None,
        "reviewed_value": None,
        "confirmed": False,
        "effective_decision": None,
    }


# ---------------------------------------------------------------------------
# provenance
# ---------------------------------------------------------------------------


def load_and_verify_inputs() -> dict:
    base = dec.load_and_verify_inputs()
    if not M1_29_MODEL_PATH.exists():
        raise ProvenanceError(f"M1.29 model not found: {M1_29_MODEL_PATH}")
    actual = sha256_file(M1_29_MODEL_PATH)
    if actual != EXPECTED_M1_29["sha256"]:
        raise ProvenanceError(f"M1.29 file SHA-256 mismatch: {actual}")
    model29 = _load(M1_29_MODEL_PATH)
    fp29 = dec.model_fingerprint(model29)
    if fp29 != EXPECTED_M1_29["fingerprint"]:
        raise ProvenanceError(f"M1.29 fingerprint mismatch: {fp29}")
    if model29.get("fingerprint") != fp29:
        raise ProvenanceError("M1.29 embedded fingerprint mismatch")
    if not M1_29_MANIFEST_PATH.exists():
        raise ProvenanceError("M1.29 manifest not found")
    manifest_sha = sha256_file(M1_29_MANIFEST_PATH)
    if manifest_sha != EXPECTED_M1_29["manifest_sha256"]:
        raise ProvenanceError(
            f"M1.29 manifest SHA-256 mismatch: {manifest_sha}")
    manifest = _load(M1_29_MANIFEST_PATH)
    stale = []
    for item in manifest.get("outputs") or []:
        path = Path("/tmp/m1_29") / item["path"]
        if not path.exists() or sha256_file(path) != item["sha256"]:
            stale.append(item["path"])
    if stale:
        raise ProvenanceError(f"M1.29 output drift: {stale[:5]}")
    repo_stale = []
    for item in manifest.get("created_repository_files") or []:
        path = Path("/Users/chad/Downloads/steelspec-api") / item["path"]
        if not path.exists() or sha256_file(path) != item["sha256"]:
            repo_stale.append(item["path"])
    if repo_stale:
        raise ProvenanceError(
            f"M1.29 repository file drift: {repo_stale}")
    return {
        "base": base,
        "model29": model29,
        "manifest29": manifest,
        "m1_29": {
            "file": str(M1_29_MODEL_PATH),
            "sha256": actual,
            "fingerprint": fp29,
            "manifest_file": str(M1_29_MANIFEST_PATH),
            "manifest_sha256": manifest_sha,
            "gate_outcome": model29["readiness"]["gate"]["outcome"],
        },
    }


# ---------------------------------------------------------------------------
# questions, register, requests, policy
# ---------------------------------------------------------------------------


def _field(model29: Mapping[str, Any], field_id: str) -> dict:
    return next(item for item in model29["field_register"]
                if item["field_id"] == field_id)


def _finding(model29: Mapping[str, Any], finding_id: str) -> dict:
    return next(item for item in model29["candidate_findings"]
                if item["finding_id"] == finding_id)


def _refs_for(model29: Mapping[str, Any], field_ids: list[str],
              finding_ids: list[str] | None = None) -> tuple[list[dict], list[str]]:
    refs: dict[str, dict] = {}
    for field_id in field_ids:
        for ref in _field(model29, field_id).get("source_refs") or []:
            refs[ref["ref_id"]] = ref
    for finding_id in finding_ids or []:
        for ref in _finding(model29, finding_id).get("source_refs") or []:
            refs[ref["ref_id"]] = ref
    return list(refs.values()), sorted(refs)


def _question(question_id: str, category: str, title: str, prompt: str,
              target_type: str, affects_field_ids: list[str],
              proposed: Any, machine_status: str, refs: list[dict],
              ref_ids: list[str], *, not_applicable_allowed: bool,
              authoritative: bool, roles: tuple[str, ...],
              engineering_confirmation_required: bool,
              blocks_fabrication: bool, related_finding_ids: list[str] | None = None,
              note: str = "") -> dict:
    category_title = dict(CATEGORIES)[category]
    item = {
        "question_id": question_id,
        "category": category,
        "category_title": category_title,
        "title": title,
        "prompt": prompt,
        "subject": dec.SUBJECT_COMPONENT_ID,
        "proposed_interpretation": copy.deepcopy(proposed),
        "machine_status": machine_status,
        "options": list(DECISION_VALUES),
        "not_applicable_allowed": not_applicable_allowed,
        "authoritative_source_required": authoritative,
        "reviewer_roles_allowed": list(roles),
        "engineering_confirmation_required":
            engineering_confirmation_required,
        "engineering_approval_required": False,
        "blocks_fabrication": blocks_fabrication,
        "affects_field_ids": list(affects_field_ids),
        "decision_target_type": target_type,
        "source_refs": copy.deepcopy(refs),
        "source_ref_ids": list(ref_ids),
        "related_finding_ids": list(related_finding_ids or []),
        "note": note,
    }
    item.update(_review_fields())
    return item


def build_questions(model29: Mapping[str, Any]) -> list[dict]:
    subject = model29["subject"]
    occurrence = _field(model29, "FIELD-12")["proposed_value"]
    bolt = _field(model29, "FIELD-07")["proposed_value"]
    outline = _field(model29, "FIELD-03")["proposed_value"]
    thickness = _field(model29, "FIELD-04")["proposed_value"]
    holes = _field(model29, "FIELD-05")["proposed_value"]
    weld = _field(model29, "FIELD-08")["proposed_value"]
    grade = _field(model29, "FIELD-09")
    dimensions = _field(model29, "FIELD-10")
    measurement = _field(model29, "FIELD-11")
    quantity = _field(model29, "FIELD-13")
    view = _field(model29, "FIELD-14")
    occurrence_refs, occurrence_ref_ids = _refs_for(
        model29, ["FIELD-12"], ["CF-01", "CF-04"])
    bolt_refs, bolt_ref_ids = _refs_for(
        model29, ["FIELD-05", "FIELD-06", "FIELD-07"], ["CF-02", "CF-07"])
    geometry_refs, geometry_ref_ids = _refs_for(
        model29, ["FIELD-03", "FIELD-04"])
    hole_refs, hole_ref_ids = _refs_for(
        model29, ["FIELD-05", "FIELD-06"], ["CF-02", "CF-07"])
    weld_refs, weld_ref_ids = _refs_for(
        model29, ["FIELD-08"], ["CF-03", "CF-05"])
    grade_refs, grade_ref_ids = _refs_for(
        model29, ["FIELD-09"], ["CF-05", "CF-08"])
    dimension_refs, dimension_ref_ids = _refs_for(
        model29, ["FIELD-10", "FIELD-11"], ["CF-06", "CF-09"])
    quantity_refs, quantity_ref_ids = _refs_for(
        model29, ["FIELD-12", "FIELD-13"])
    view_refs, view_ref_ids = _refs_for(
        model29, ["FIELD-11", "FIELD-14"], ["CF-06", "CF-09"])

    return [
        _question(
            "Q-A1", "A", "Occurrence binding",
            "Confirm, correct, reject or defer the occurrence association "
            "for S101 38/S401.  Candidate: S101-B15-01 primary, with "
            "S101-B16-01 and S101-B17-01 at the junction, grid J/3.",
            "OCCURRENCE_BINDING", ["FIELD-12"], occurrence,
            "EVIDENCE_AVAILABLE_REVIEW_REQUIRED", occurrence_refs,
            occurrence_ref_ids, not_applicable_allowed=False,
            authoritative=False,
            roles=("REVIEWER", "STEEL_DETAILER", "ENGINEER"),
            engineering_confirmation_required=False,
            blocks_fabrication=True,
            related_finding_ids=["CF-01", "CF-04"],
            note="S102-DET-11 is D30 and must not be used here."),
        _question(
            "Q-B1", "B", "Bolt allocation",
            "Confirm that the four M20 8.8/S bolts belong to the 250x10 "
            "plate, correct the allocation with source evidence, or mark "
            "the allocation unresolved.",
            "BOLT_ALLOCATION", ["FIELD-07"], bolt,
            "EVIDENCE_AVAILABLE_REVIEW_REQUIRED", bolt_refs, bolt_ref_ids,
            not_applicable_allowed=False, authoritative=False,
            roles=("REVIEWER", "STEEL_DETAILER", "ENGINEER"),
            engineering_confirmation_required=False,
            blocks_fabrication=True,
            related_finding_ids=["CF-02", "CF-07"],
            note="The candidate allocation is FC-S401-D38-PLATES-01."),
        _question(
            "Q-C1", "C", "End-plate designation",
            "Confirm or correct the 250x240x10 PL END PLATE designation and "
            "its presentation outline.  A correction requires an "
            "authoritative source.",
            "END_PLATE_GEOMETRY", ["FIELD-03", "FIELD-04"],
            {"outline": outline, "thickness": thickness},
            "EVIDENCE_AVAILABLE_REVIEW_REQUIRED", geometry_refs,
            geometry_ref_ids, not_applicable_allowed=False,
            authoritative=False,
            roles=("REVIEWER", "STEEL_DETAILER", "ENGINEER"),
            engineering_confirmation_required=True,
            blocks_fabrication=True,
            note="The lower edge is occluded; the outline is presentation "
                 "only until confirmed."),
        _question(
            "Q-C2", "C", "Are holes required on the end plate?",
            "State whether the end plate requires holes.  'Not applicable' "
            "is accepted only with a justification and a confirmed unbolted "
            "status plus the bolt allocation to the 250x10 plate.",
            "END_PLATE_HOLES_APPLICABILITY", ["FIELD-05", "FIELD-06"],
            holes, "NOT_APPLICABLE_CANDIDATE_REVIEW_REQUIRED", hole_refs,
            hole_ref_ids, not_applicable_allowed=True, authoritative=False,
            roles=("REVIEWER", "STEEL_DETAILER", "ENGINEER"),
            engineering_confirmation_required=True,
            blocks_fabrication=True,
            related_finding_ids=["CF-02", "CF-07"],
            note="No holes are visible; the candidate is not-applicable only "
                 "after review."),
        _question(
            "Q-C3", "C", "Is the end plate bolted or unbolted?",
            "Confirm the end plate is unbolted (welded) or bolted.  This "
            "supports or contradicts the hole-applicability question.",
            "END_PLATE_BOLTED_STATUS", ["FIELD-05", "FIELD-06"],
            {"bolted": False, "basis": "6 FWAR; no visible bolts"},
            "EVIDENCE_AVAILABLE_REVIEW_REQUIRED", hole_refs,
            hole_ref_ids, not_applicable_allowed=False, authoritative=False,
            roles=("REVIEWER", "STEEL_DETAILER", "ENGINEER"),
            engineering_confirmation_required=True,
            blocks_fabrication=True,
            related_finding_ids=["CF-02", "CF-07"]),
        _question(
            "Q-C4", "C", "Hole geometry, if holes are required",
            "Supply authoritative hole positions, diameter and edge "
            "distances if the plate is bolted or holes are required.  "
            "'Not applicable' is accepted only when Q-C2 is not applicable.",
            "END_PLATE_HOLE_GEOMETRY", ["FIELD-05", "FIELD-06"],
            {"hole_geometry": None, "source_type": None},
            "MISSING", hole_refs, hole_ref_ids,
            not_applicable_allowed=True, authoritative=True,
            roles=("ENGINEER", "STEEL_DETAILER"),
            engineering_confirmation_required=True,
            blocks_fabrication=True,
            note="Measured or inferred hole geometry is not accepted for "
                 "fabrication."),
        _question(
            "Q-D1", "D", "6 FWAR interpretation",
            "Confirm or correct the interpretation of '6 FWAR' as a 6 mm "
            "fillet weld all round.  S001 defines FWAR and the 6 mm default.",
            "WELD_INTERPRETATION", ["FIELD-08"],
            {"weld_text": weld.get("weld_text"),
             "weld_type": weld.get("weld_type"),
             "weld_size": weld.get("weld_size_text")},
            "EVIDENCE_AVAILABLE_REVIEW_REQUIRED", weld_refs, weld_ref_ids,
            not_applicable_allowed=False, authoritative=False,
            roles=("REVIEWER", "STEEL_DETAILER", "ENGINEER"),
            engineering_confirmation_required=True,
            blocks_fabrication=True, related_finding_ids=["CF-03", "CF-05"]),
        _question(
            "Q-D2", "D", "Welded interfaces and extent",
            "Identify the welded interfaces and the weld extent for the end "
            "plate.  Candidate: all round the end plate perimeter.",
            "WELD_LOCATION_EXTENT", ["FIELD-08"],
            {"interfaces": ["END PLATE PERIMETER"],
             "extent": "ALL ROUND",
             "derived_weld_length_units": 980,
             "weld_length_approved": False},
            "EVIDENCE_AVAILABLE_REVIEW_REQUIRED", weld_refs, weld_ref_ids,
            not_applicable_allowed=False, authoritative=False,
            roles=("REVIEWER", "STEEL_DETAILER", "ENGINEER"),
            engineering_confirmation_required=True,
            blocks_fabrication=True, related_finding_ids=["CF-03"]),
        _question(
            "Q-D3", "D", "Additional weld information",
            "Record any additional weld information required (procedure, "
            "inspection, preparation).  This question does not resolve the "
            "mandatory geometry field.",
            "WELD_ADDITIONAL_INFORMATION", [], {"additional_information": []},
            "UNRESOLVED", weld_refs, weld_ref_ids,
            not_applicable_allowed=True, authoritative=False,
            roles=("REVIEWER", "STEEL_DETAILER", "ENGINEER"),
            engineering_confirmation_required=False,
            blocks_fabrication=False, related_finding_ids=["CF-03"]),
        _question(
            "Q-E1", "E", "Steel material grade",
            "Record the steel grade from an authoritative source.  A "
            "standard reference such as NZS 3404 is not a grade and is not "
            "accepted as a grade value.",
            "MATERIAL_GRADE", ["FIELD-09"],
            {"grade": None, "standard_reference": "NZS 3404",
             "authoritative_source": None},
            "MISSING", grade_refs, grade_ref_ids,
            not_applicable_allowed=False, authoritative=True,
            roles=("STEEL_DETAILER", "ENGINEER"),
            engineering_confirmation_required=True,
            blocks_fabrication=True, related_finding_ids=["CF-05", "CF-08"]),
        _question(
            "Q-F1", "F", "Member cut lengths and dimensions",
            "Record authoritative member cut lengths/dimensions.  Measured "
            "or inferred values are recorded as candidates only and cannot "
            "resolve this fabrication field.",
            "MEMBER_DIMENSIONS", ["FIELD-10"],
            {"dimensions": None, "source_type": "NOT_DIMENSIONED"},
            "MISSING", dimension_refs, dimension_ref_ids,
            not_applicable_allowed=False, authoritative=True,
            roles=("STEEL_DETAILER", "ENGINEER"),
            engineering_confirmation_required=True,
            blocks_fabrication=True, related_finding_ids=["CF-06"]),
        _question(
            "Q-F2", "F", "Connection dimensions and geometry",
            "Record authoritative connection dimensions/geometry.  Measured "
            "or inferred values are not accepted for fabrication.",
            "CONNECTION_DIMENSIONS", ["FIELD-11"],
            {"dimensions": None, "source_type": "NOT_DIMENSIONED"},
            "UNRESOLVED", dimension_refs, dimension_ref_ids,
            not_applicable_allowed=False, authoritative=True,
            roles=("STEEL_DETAILER", "ENGINEER"),
            engineering_confirmation_required=True,
            blocks_fabrication=True, related_finding_ids=["CF-06", "CF-09"]),
        _question(
            "Q-F3", "F", "Measurement method authorization",
            "Decide whether the raster measurement method may be used for "
            "fabrication dimensions.  Authorization is rejected while the "
            "sheet says DO NOT SCALE; measured geometry remains a candidate.",
            "MEASUREMENT_AUTHORIZATION", ["FIELD-11", "FIELD-14"],
            {"measurement_authorized": False,
             "reason": "DO NOT SCALE; conflicting scale statements"},
            "REJECTED_NOT_AUTHORIZED", view_refs, view_ref_ids,
            not_applicable_allowed=True, authoritative=True,
            roles=("ENGINEER",),
            engineering_confirmation_required=False,
            blocks_fabrication=False, related_finding_ids=["CF-06", "CF-09"],
            note="A CONFIRM/CORRECT decision authorizing measurement is "
                 "rejected by the decision validator."),
        _question(
            "Q-G1", "G", "Fabrication identification",
            "Confirm the component mark, quantity and intended drawing "
            "views.",
            "FABRICATION_IDENTIFICATION", ["FIELD-13"],
            {"mark": subject["component_id"], "quantity": None,
             "intended_views": ["END PLATE ELEVATION"]},
            "MISSING", quantity_refs, quantity_ref_ids,
            not_applicable_allowed=False, authoritative=False,
            roles=("REVIEWER", "STEEL_DETAILER", "ENGINEER"),
            engineering_confirmation_required=False,
            blocks_fabrication=True),
        _question(
            "Q-G2", "G", "View type and engineering scale",
            "Confirm the intended view types and an authoritative scale.  "
            "Measured or inferred scale is not accepted.",
            "VIEW_DEFINITION", ["FIELD-14"],
            {"view_types": ["END PLATE ELEVATION"],
             "scale": None, "scale_source_type": None},
            "UNRESOLVED", view_refs, view_ref_ids,
            not_applicable_allowed=False, authoritative=True,
            roles=("STEEL_DETAILER", "ENGINEER"),
            engineering_confirmation_required=True,
            blocks_fabrication=True, related_finding_ids=["CF-09"]),
    ]


def build_field_register(model29: Mapping[str, Any],
                         questions: list[dict]) -> list[dict]:
    question_by_field: dict[str, list[str]] = {}
    for question in questions:
        for field_id in question["affects_field_ids"]:
            question_by_field.setdefault(field_id, []).append(
                question["question_id"])
    register = []
    for field in model29["field_register"]:
        register.append({
            "field_id": field["field_id"],
            "field_name": field["field_name"],
            "mandatory_input": field["mandatory_input"],
            "m1_29_status": field["status"],
            "effective_status": field["status"],
            "review_question_ids": question_by_field.get(
                field["field_id"], []),
            "outstanding_question": (
                "Reviewer decision required"
                if field["status"] in (
                    "EVIDENCE_AVAILABLE_REVIEW_REQUIRED",
                    "NOT_APPLICABLE_CANDIDATE_REVIEW_REQUIRED",
                    "MISSING", "UNRESOLVED", "REJECTED_MEASUREMENT")
                else "No review question — supported by direct evidence"),
            "blocking": field["status"] != "SUPPORTED",
            "human_confirmation_required":
                field["human_confirmation_required"],
            "engineering_confirmation_required":
                field["engineering_confirmation_required"],
            "source_ref_ids": [ref["ref_id"]
                               for ref in field["source_refs"]],
            "previous_m1_28_status": field["previous_m1_28_status"],
            "note": field["note"],
        })
    return register


def build_outstanding_request(questions: list[dict]) -> dict:
    by_category: dict[str, list[dict]] = {}
    for question in questions:
        if not question["blocks_fabrication"]:
            continue
        by_category.setdefault(question["category"], []).append({
            "request_id": f"REQ-{question['question_id']}",
            "question_id": question["question_id"],
            "title": question["title"],
            "information_required": question["prompt"],
            "authority_required": (
                "Authoritative source and engineer/steel-detailer role"
                if question["authoritative_source_required"]
                else "Reviewer decision with source evidence"),
            "reviewer_roles_allowed": question["reviewer_roles_allowed"],
            "source_ref_ids": question["source_ref_ids"],
            "blocks_fabrication": True,
        })
    return {
        "schema": "steelspec-engineer-outstanding-information-1",
        "version": VERSION,
        "subject": dec.SUBJECT_COMPONENT_ID,
        "categories": [
            {"category": code, "title": title,
             "requests": by_category.get(code, [])}
            for code, title in CATEGORIES],
        "summary": {
            "request_count": sum(len(items) for items in by_category.values()),
            "categories_with_requests": sorted(by_category),
        },
        "statement": (
            "These are the exact information requests.  No request is "
            "answered by SteelSpec and no value is assumed."),
    }


def build_decision_policy() -> dict:
    return {
        "schema": "steelspec-engineer-decision-policy-1",
        "version": VERSION,
        "decision_values": list(DECISION_VALUES),
        "reviewer_roles": list(REVIEWER_ROLES),
        "rules": [
            {"rule_id": "DVP-01",
             "rule": "Every decision needs a named reviewer, reviewer role, "
                     "timestamp with timezone, rationale, previous_value and "
                     "at least one source_evidence entry."},
            {"rule_id": "DVP-02",
             "rule": "FORMAL engineering approval is never granted by this "
                     "workflow; engineering_approval_granted must be false."},
            {"rule_id": "DVP-03",
             "rule": "A material grade requires an authoritative source; a "
                     "standard reference such as NZS 3404 is not a grade."},
            {"rule_id": "DVP-04",
             "rule": "Member and connection dimensions must be DIMENSIONED or "
                     "from an AUTHORITATIVE_SOURCE.  MEASURED or INFERRED "
                     "values cannot resolve a fabrication field."},
            {"rule_id": "DVP-05",
             "rule": "Hole geometry must be authoritative and dimensioned; "
                     "no hole positions are invented or scaled from the "
                     "raster."},
            {"rule_id": "DVP-06",
             "rule": "NOT_APPLICABLE is accepted only where the question "
                     "allows it and a justification plus source evidence are "
                     "provided."},
            {"rule_id": "DVP-07",
             "rule": "Not-applicable end-plate holes require a confirmed "
                     "unbolted status and the bolts allocated to the 250x10 "
                     "plate; otherwise the decision is rejected."},
            {"rule_id": "DVP-08",
             "rule": "Measurement authorization cannot be confirmed while "
                     "the source says DO NOT SCALE."},
            {"rule_id": "DVP-09",
             "rule": "UNKNOWN, DEFER and REJECT decisions are recorded but "
                     "never resolve a mandatory field."},
            {"rule_id": "DVP-10",
             "rule": "Only role ENGINEER can set "
                     "engineering_confirmed_design_information, and only "
                     "with an authoritative source; it is not formal "
                     "engineering approval."},
        ],
        "authoritative_targets": sorted(AUTHORITATIVE_TARGETS),
        "formal_engineering_approval_allowed": False,
        "fabrication_readiness_allowed": False,
        "measured_or_inferred_not_accepted": [
            "MEMBER_DIMENSIONS", "CONNECTION_DIMENSIONS", "VIEW_DEFINITION",
            "END_PLATE_HOLE_GEOMETRY"],
    }


# ---------------------------------------------------------------------------
# decision ledger and validation
# ---------------------------------------------------------------------------


def empty_ledger() -> dict:
    ledger = {
        "schema": DECISION_SCHEMA,
        "version": DECISION_VERSION,
        "ledger_id": "M1.30-UNREVIEWED",
        "created_at_utc": None,
        "status": "NO_HUMAN_DECISIONS_RECORDED",
        "decisions": [],
    }
    ledger["fingerprint"] = ledger_fingerprint(ledger)
    return ledger


def _question_map(questions: list[Mapping[str, Any]]) -> dict[str, dict]:
    return {question["question_id"]: question for question in questions}


def _latest_decisions(events: list[Mapping[str, Any]]) -> dict[str, dict]:
    latest: dict[str, dict] = {}
    for event in sorted(events, key=lambda item: item.get(
            "reviewed_at_utc", "")):
        latest[event.get("target_id")] = event
    return latest


def _evidence_ok(evidence: Any) -> bool:
    if not isinstance(evidence, list) or not evidence:
        return False
    for item in evidence:
        if not isinstance(item, Mapping):
            return False
        if not (item.get("text") or item.get("ref")
                or item.get("sha256")):
            return False
    return True


def _authoritative_ok(source: Any) -> bool:
    if not isinstance(source, Mapping):
        return False
    required = ("document", "section")
    if not all(str(source.get(key) or "").strip() for key in required):
        return False
    # A standard reference alone is not an authoritative grade/dimension
    # source.
    text = " ".join(str(source.get(key) or "") for key in (
        "document", "section", "reference")).upper()
    if text.strip() in ("NZS 3404", "AS/NZS 3404"):
        return False
    return True


def _decision_problem(question: Mapping[str, Any], event: Mapping[str, Any],
                      latest: Mapping[str, Mapping[str, Any]]) -> list[str]:
    problems: list[str] = []
    label = event.get("decision_id") or "decision"
    decision = event.get("decision")
    if decision not in DECISION_VALUES:
        problems.append(f"{label}: invalid decision {decision!r}")
        return problems
    reviewer = str(event.get("reviewer") or "").strip()
    role = event.get("reviewer_role")
    if not reviewer:
        problems.append(f"{label}: missing reviewer")
    if role not in REVIEWER_ROLES:
        problems.append(f"{label}: invalid reviewer_role {role!r}")
    elif role not in question.get("reviewer_roles_allowed", REVIEWER_ROLES):
        problems.append(
            f"{label}: role {role} is not allowed for this question")
    try:
        parsed = datetime.fromisoformat(
            str(event.get("reviewed_at_utc")).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            problems.append(f"{label}: timestamp lacks timezone")
    except (TypeError, ValueError):
        problems.append(f"{label}: missing/invalid timestamp")
    if not str(event.get("reason") or "").strip():
        problems.append(f"{label}: missing reason")
    if "previous_value" not in event:
        problems.append(f"{label}: missing previous_value")
    if not _evidence_ok(event.get("source_evidence")):
        problems.append(f"{label}: missing/invalid source_evidence")
    if event.get("engineering_approval_granted") is True:
        problems.append(
            f"{label}: formal engineering approval may not be granted")
    if event.get("engineering_approval_required") is not False:
        problems.append(
            f"{label}: engineering_approval_required must be false in "
            "M1.30")
    approved = event.get("approved_value")
    if decision in ("CONFIRM", "CORRECT") and approved is None:
        problems.append(f"{label}: approved_value required")
    if decision == "NOT_APPLICABLE":
        if question.get("not_applicable_allowed") is not True:
            problems.append(
                f"{label}: NOT_APPLICABLE is not allowed for this question")
        if not str(event.get("not_applicable_justification") or "").strip():
            problems.append(
                f"{label}: NOT_APPLICABLE requires a justification")
    authoritative = event.get("authoritative_source") or (
        approved.get("authoritative_source")
        if isinstance(approved, Mapping) else None)
    if question.get("authoritative_source_required") is True and \
            decision in ("CONFIRM", "CORRECT"):
        if not _authoritative_ok(authoritative):
            problems.append(
                f"{label}: an authoritative source is required")
    if event.get("engineering_confirmed_design_information") is True:
        if role != "ENGINEER":
            problems.append(
                f"{label}: only an ENGINEER may set "
                "engineering_confirmed_design_information")
        if not _authoritative_ok(authoritative):
            problems.append(
                f"{label}: engineer-confirmed design information needs an "
                "authoritative source")

    target = question["decision_target_type"]
    if target == "OCCURRENCE_BINDING":
        if decision in ("CONFIRM", "CORRECT"):
            occurrence_ids = (approved or {}).get("occurrence_ids") or []
            proposed_ids = set(
                (question.get("proposed_interpretation") or {}).get(
                    "candidate_occurrence_ids") or [])
            m29 = _question_model_occurrences()
            if not occurrence_ids:
                problems.append(
                    f"{label}: occurrence_ids required")
            if not set(occurrence_ids) <= set(m29):
                problems.append(
                    f"{label}: occurrence IDs do not resolve to M1.27")
            if decision == "CONFIRM" and not set(occurrence_ids) <= \
                    proposed_ids:
                problems.append(
                    f"{label}: CONFIRM must use the proposed occurrence set")
    elif target == "BOLT_ALLOCATION":
        if decision in ("CONFIRM", "CORRECT"):
            component_id = (approved or {}).get("component_id")
            if not component_id:
                problems.append(f"{label}: component_id required")
            elif decision == "CONFIRM" and component_id != \
                    "FC-S401-D38-PLATES-01":
                problems.append(
                    f"{label}: CONFIRM must use the proposed 250x10 plate")
    elif target == "END_PLATE_GEOMETRY":
        if decision in ("CONFIRM", "CORRECT"):
            designation = (approved or {}).get("designation")
            if not designation:
                problems.append(f"{label}: designation required")
            elif decision == "CONFIRM" and designation != \
                    "250x240x10 PL END PLATE":
                problems.append(
                    f"{label}: CONFIRM must use the proposed designation")
            if decision == "CORRECT" and not _authoritative_ok(
                    authoritative):
                problems.append(
                    f"{label}: a corrected designation requires an "
                    "authoritative source")
    elif target == "END_PLATE_HOLES_APPLICABILITY":
        if decision == "CONFIRM" and isinstance(approved, Mapping):
            holes_required = approved.get("holes_required")
            if holes_required is True:
                c4 = latest.get("Q-C4")
                if not c4 or c4.get("decision") not in ("CONFIRM", "CORRECT"):
                    problems.append(
                        f"{label}: hole geometry decision Q-C4 is required")
    elif target == "END_PLATE_HOLE_GEOMETRY":
        if decision in ("CONFIRM", "CORRECT"):
            geometry = (approved or {}).get("hole_geometry")
            if not isinstance(geometry, Mapping) or not geometry:
                problems.append(f"{label}: hole_geometry required")
            else:
                if not geometry.get("positions") or not geometry.get(
                        "diameter"):
                    problems.append(
                        f"{label}: hole positions and diameter required")
                if geometry.get("source_type") not in (
                        "DIMENSIONED", "AUTHORITATIVE_SOURCE"):
                    problems.append(
                        f"{label}: measured/inferred hole geometry is not "
                        "accepted")
        if decision == "NOT_APPLICABLE":
            c2 = latest.get("Q-C2")
            if not c2 or c2.get("decision") != "NOT_APPLICABLE":
                problems.append(
                    f"{label}: Q-C4 NOT_APPLICABLE requires Q-C2 "
                    "NOT_APPLICABLE")
    elif target in ("WELD_INTERPRETATION", "WELD_LOCATION_EXTENT"):
        if decision in ("CONFIRM", "CORRECT"):
            if target == "WELD_INTERPRETATION":
                if not (approved or {}).get("weld_type"):
                    problems.append(f"{label}: weld_type required")
            else:
                if not (approved or {}).get("interfaces") or not (
                        approved or {}).get("extent"):
                    problems.append(
                        f"{label}: interfaces and extent required")
                if (approved or {}).get("weld_length_approved") is True:
                    problems.append(
                        f"{label}: weld length may not be approved without "
                        "authoritative dimensioning")
    elif target == "MATERIAL_GRADE":
        if decision in ("CONFIRM", "CORRECT"):
            grade = (approved or {}).get("grade")
            if not grade:
                problems.append(f"{label}: grade required")
            elif str(grade).strip().upper() in ("NZS 3404", "AS/NZS 3404"):
                problems.append(
                    f"{label}: a standard reference is not a steel grade")
    elif target in ("MEMBER_DIMENSIONS", "CONNECTION_DIMENSIONS"):
        if decision in ("CONFIRM", "CORRECT"):
            dimensions = (approved or {}).get("dimensions")
            if not isinstance(dimensions, list) or not dimensions:
                problems.append(f"{label}: dimensions required")
            else:
                for index, item in enumerate(dimensions):
                    if not isinstance(item, Mapping):
                        problems.append(
                            f"{label}: dimension[{index}] is not an object")
                        continue
                    if item.get("source_type") not in (
                            "DIMENSIONED", "AUTHORITATIVE_SOURCE"):
                        problems.append(
                            f"{label}: dimension[{index}] is measured/"
                            "inferred and cannot resolve fabrication")
                    if item.get("value") in (None, ""):
                        problems.append(
                            f"{label}: dimension[{index}] has no value")
    elif target == "MEASUREMENT_AUTHORIZATION":
        if decision in ("CONFIRM", "CORRECT") and \
                (approved or {}).get("measurement_authorized") is True:
            problems.append(
                f"{label}: measurement authorization is rejected while the "
                "source says DO NOT SCALE")
    elif target == "FABRICATION_IDENTIFICATION":
        if decision in ("CONFIRM", "CORRECT"):
            if not (approved or {}).get("mark"):
                problems.append(f"{label}: mark required")
            quantity = (approved or {}).get("quantity")
            if not isinstance(quantity, int) or quantity < 1:
                problems.append(f"{label}: quantity must be a positive integer")
            if not (approved or {}).get("intended_views"):
                problems.append(f"{label}: intended_views required")
    elif target == "VIEW_DEFINITION":
        if decision in ("CONFIRM", "CORRECT"):
            if not (approved or {}).get("view_types"):
                problems.append(f"{label}: view_types required")
            if not (approved or {}).get("scale"):
                problems.append(f"{label}: scale required")
            if (approved or {}).get("scale_source_type") not in (
                    "DIMENSIONED", "AUTHORITATIVE_SOURCE"):
                problems.append(
                    f"{label}: measured/inferred scale is not accepted")
    return problems


_M29_CACHE: dict[str, Any] = {}


def _question_model_occurrences() -> list[str]:
    if "occurrences" not in _M29_CACHE:
        model = _load(M1_29_MODEL_PATH)
        # M1.29 does not embed the full M1.27 occurrence list; use the
        # accepted M1.27 model directly.
        model27 = _load(M1_27_MODEL_PATH)
        _M29_CACHE["occurrences"] = [
            item["member_occurrence_id"]
            for item in model27["member_occurrences"]]
    return _M29_CACHE["occurrences"]


def validate_decision_ledger(ledger: Mapping[str, Any],
                             package: Mapping[str, Any]) -> list[str]:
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
    questions = _question_map(package.get("review_questions") or [])
    seen_ids: set[str] = set()
    seen_events: set[str] = set()
    for index, event in enumerate(decisions):
        label = f"decision[{index}]"
        did = event.get("decision_id")
        eid = event.get("review_event_id")
        if not did:
            problems.append(f"{label}: missing decision_id")
        elif did in seen_ids:
            problems.append(f"{label}: duplicate decision_id {did}")
        seen_ids.add(did)
        if not eid:
            problems.append(f"{label}: missing review_event_id")
        elif eid in seen_events:
            problems.append(f"{label}: duplicate review_event_id {eid}")
        seen_events.add(eid)
        target_id = event.get("target_id")
        question = questions.get(target_id)
        if not question:
            problems.append(
                f"{label}: target {target_id!r} is not a review question")
            continue
        if event.get("target_type") != question["decision_target_type"]:
            problems.append(
                f"{label}: target_type {event.get('target_type')!r} does not "
                f"match question {target_id}")
        latest = _latest_decisions(decisions)
        problems.extend(_decision_problem(question, event, latest))
    # Cross-question rules.
    latest = _latest_decisions(decisions)
    c2 = latest.get("Q-C2")
    if c2 and c2.get("decision") == "NOT_APPLICABLE":
        c3 = latest.get("Q-C3")
        b1 = latest.get("Q-B1")
        if not c3 or c3.get("decision") not in ("CONFIRM", "CORRECT") or \
                (c3.get("approved_value") or {}).get("bolted") is not False:
            problems.append(
                "Q-C2 NOT_APPLICABLE requires Q-C3 confirmed unbolted")
        if not b1 or b1.get("decision") not in ("CONFIRM", "CORRECT") or \
                (b1.get("approved_value") or {}).get("component_id") != \
                "FC-S401-D38-PLATES-01":
            problems.append(
                "Q-C2 NOT_APPLICABLE requires Q-B1 allocation to the "
                "250x10 plate")
    d2 = latest.get("Q-D2")
    if d2 and d2.get("decision") in ("CONFIRM", "CORRECT"):
        d1 = latest.get("Q-D1")
        if not d1 or d1.get("decision") not in ("CONFIRM", "CORRECT"):
            problems.append(
                "Q-D2 requires Q-D1 weld interpretation confirmed")
    return problems


# ---------------------------------------------------------------------------
# application and gate
# ---------------------------------------------------------------------------


def _resolved_fields(questions: list[Mapping[str, Any]],
                     latest: Mapping[str, Mapping[str, Any]]
                     ) -> dict[str, str]:
    resolved: dict[str, str] = {}

    def confirm(question_id: str) -> bool:
        event = latest.get(question_id)
        return bool(event and event.get("decision") in (
            "CONFIRM", "CORRECT"))

    def not_applicable(question_id: str) -> bool:
        event = latest.get(question_id)
        return bool(event and event.get("decision") == "NOT_APPLICABLE")

    if confirm("Q-A1"):
        resolved["FIELD-12"] = "SUPPORTED"
    if confirm("Q-B1"):
        resolved["FIELD-07"] = "SUPPORTED"
    if confirm("Q-C1"):
        resolved["FIELD-03"] = "SUPPORTED"
        resolved["FIELD-04"] = "SUPPORTED"
    if confirm("Q-D1") and confirm("Q-D2"):
        resolved["FIELD-08"] = "SUPPORTED"
    if confirm("Q-E1"):
        resolved["FIELD-09"] = "SUPPORTED"
    if confirm("Q-F1"):
        resolved["FIELD-10"] = "SUPPORTED"
    if confirm("Q-F2"):
        resolved["FIELD-11"] = "SUPPORTED"
    if confirm("Q-G1"):
        resolved["FIELD-13"] = "SUPPORTED"
    if confirm("Q-G2"):
        resolved["FIELD-14"] = "SUPPORTED"
    # Hole applicability: either authoritative geometry, or confirmed
    # not-applicable with unbolted + bolt-allocation support.
    c3 = latest.get("Q-C3") or {}
    b1 = latest.get("Q-B1") or {}
    unbolted = (
        c3.get("decision") in ("CONFIRM", "CORRECT")
        and (c3.get("approved_value") or {}).get("bolted") is False)
    bolts_elsewhere = (
        b1.get("decision") in ("CONFIRM", "CORRECT")
        and (b1.get("approved_value") or {}).get("component_id") ==
        "FC-S401-D38-PLATES-01")
    if confirm("Q-C4"):
        resolved["FIELD-05"] = "SUPPORTED"
        resolved["FIELD-06"] = "SUPPORTED"
    elif (not_applicable("Q-C2") or (
            (latest.get("Q-C2") or {}).get("decision") in (
                "CONFIRM", "CORRECT")
            and (latest.get("Q-C2", {}).get("approved_value") or {}).get(
                "holes_required") is False)) and unbolted and bolts_elsewhere:
        resolved["FIELD-05"] = "NOT_APPLICABLE_CONFIRMED"
        resolved["FIELD-06"] = "NOT_APPLICABLE_CONFIRMED"
    elif not_applicable("Q-C4") and unbolted and bolts_elsewhere:
        resolved["FIELD-05"] = "NOT_APPLICABLE_CONFIRMED"
        resolved["FIELD-06"] = "NOT_APPLICABLE_CONFIRMED"
    # Reviewer confirmation is complete when every blocking question has a
    # decision.  This does not resolve any other field; UNKNOWN/REJECT
    # decisions still leave their own fields blocked.
    blocking_questions = [
        question for question in questions
        if question.get("blocks_fabrication")]
    if blocking_questions and all(
            latest.get(question["question_id"])
            for question in blocking_questions):
        resolved["FIELD-15"] = "SUPPORTED"
    return resolved


def _field_statuses(model29: Mapping[str, Any],
                    resolved: Mapping[str, str]) -> list[dict]:
    fields = []
    for field in model29["field_register"]:
        item = copy.deepcopy(field)
        item["effective_status"] = resolved.get(
            field["field_id"], field["status"])
        fields.append(item)
    return fields


def gate_for_package(model29: Mapping[str, Any],
                     questions: list[Mapping[str, Any]],
                     decisions: list[Mapping[str, Any]],
                     review_register: list[dict] | None = None) -> dict:
    latest = _latest_decisions(decisions)
    resolved = _resolved_fields(questions, latest)
    fields = _field_statuses(model29, resolved)
    by_input: dict[str, list[str]] = {}
    for field in fields:
        by_input.setdefault(field["mandatory_input"], []).append(
            field["effective_status"])
    precedence = {
        "UNRESOLVED": 0,
        "REJECTED_MEASUREMENT": 0,
        "MISSING": 1,
        "NOT_APPLICABLE_CANDIDATE_REVIEW_REQUIRED": 2,
        "EVIDENCE_AVAILABLE_REVIEW_REQUIRED": 3,
        "SUPPORTED": 4,
        "NOT_APPLICABLE_CONFIRMED": 4,
    }
    by_input_status = {
        key: min(statuses, key=lambda s: precedence[s])
        for key, statuses in by_input.items()}
    missing = [key for key, status in by_input_status.items()
               if status in ("MISSING", "UNRESOLVED",
                             "REJECTED_MEASUREMENT")]
    review_required = [
        key for key, status in by_input_status.items()
        if status in ("EVIDENCE_AVAILABLE_REVIEW_REQUIRED",
                      "NOT_APPLICABLE_CANDIDATE_REVIEW_REQUIRED")]
    supported = [key for key, status in by_input_status.items()
                 if status in ("SUPPORTED", "NOT_APPLICABLE_CONFIRMED")]
    if missing:
        outcome = "REFUSED"
        reason = (
            "Mandatory evidence remains missing or unresolved: "
            + ", ".join(missing))
    elif review_required or not decisions:
        outcome = "REVIEW_REQUIRED"
        reason = (
            "All remaining mandatory inputs have candidate evidence, but a "
            "named reviewer decision is still outstanding.")
    else:
        outcome = "ELIGIBLE_FOR_ENGINEERING_REVIEW"
        reason = (
            "Every mandatory input has a valid reviewer decision or a "
            "confirmed not-applicable decision.  Eligibility for engineering "
            "review is not formal engineering approval and not fabrication "
            "readiness.")
    if review_register is not None:
        for item in review_register:
            item["effective_status"] = next(
                field["effective_status"] for field in fields
                if field["field_id"] == item["field_id"])
            item["blocking"] = item["effective_status"] not in (
                "SUPPORTED", "NOT_APPLICABLE_CONFIRMED")
    return {
        "gate_id": "M1.30-D38-GATE",
        "outcome": outcome,
        "reason": reason,
        "by_mandatory_input": by_input_status,
        "effective_field_status": {
            field["field_id"]: field["effective_status"]
            for field in fields},
        "missing_or_unresolved_inputs": missing,
        "review_required_inputs": review_required,
        "supported_inputs": supported,
        "decision_count": len(decisions),
        "eligible_for_engineering_review":
            outcome == "ELIGIBLE_FOR_ENGINEERING_REVIEW",
        "formal_engineering_approval": False,
        "fabrication_ready": False,
        "fabrication_drawing_allowed": False,
        "note": (
            "Eligibility for engineering review is not formal engineering "
            "approval and not fabrication readiness."),
    }


def apply_decisions(package: dict, ledger: Mapping[str, Any]) -> None:
    questions = package["review_questions"]
    latest = _latest_decisions(ledger.get("decisions") or [])
    for question in questions:
        event = latest.get(question["question_id"])
        if not event:
            continue
        question["review_history"] = copy.deepcopy([
            item for item in ledger.get("decisions") or []
            if item.get("target_id") == question["question_id"]])
        question["review_decision"] = copy.deepcopy(event)
        question["reviewed_value"] = copy.deepcopy(
            event.get("approved_value"))
        question["review_status"] = DECISION_STATUS_MAP.get(
            event.get("decision"), "UNKNOWN")
        question["confirmed"] = event.get("decision") in (
            "CONFIRM", "CORRECT")
        question["effective_decision"] = event.get("decision")
    model29 = package.get("_model29") or _load(M1_29_MODEL_PATH)
    gate = gate_for_package(
        model29, questions, ledger.get("decisions") or [],
        package["field_review_register"])
    package["readiness"]["gate"] = gate
    package["readiness"]["by_mandatory_input"] = gate["by_mandatory_input"]
    package["readiness"]["effective_field_status"] = gate[
        "effective_field_status"]
    package["readiness"]["missing_or_unresolved_inputs"] = gate[
        "missing_or_unresolved_inputs"]
    package["readiness"]["review_required_inputs"] = gate[
        "review_required_inputs"]
    package["readiness"]["supported_inputs"] = gate["supported_inputs"]
    package["readiness"]["eligible_for_engineering_review"] = gate[
        "eligible_for_engineering_review"]
    package["readiness"]["engineering_approval"] = False
    package["readiness"]["fabrication_ready"] = False
    package["readiness"]["fabrication_drawing_allowed"] = False
    decisions = ledger.get("decisions") or []
    package["review"]["m1_30_ledger"] = copy.deepcopy(ledger)
    package["review"]["decision_count"] = len(decisions)
    package["review"]["reviewers"] = sorted({
        d.get("reviewer") for d in decisions if d.get("reviewer")})
    engineer_confirmed = sum(
        1 for event in decisions
        if event.get("engineering_confirmed_design_information") is True
        and event.get("reviewer_role") == "ENGINEER")
    package["review"]["engineer_confirmed_design_information_count"] = \
        engineer_confirmed
    package["review"]["decision_statuses"] = [
        DECISION_STATUS_MAP.get(event.get("decision"), "UNKNOWN")
        for event in decisions]
    package["review"]["status_separation"]["HUMAN_REVIEWER_DECISION"] = {
        "count": len(decisions),
        "reviewers": package["review"]["reviewers"],
    }
    package["review"]["status_separation"][
        "ENGINEER_CONFIRMED_DESIGN_INFORMATION"] = {
            "count": engineer_confirmed,
            "note": "Engineer-confirmed design information; not formal "
                    "engineering approval."}
    package["review"]["status_separation"]["FORMAL_ENGINEERING_APPROVAL"] = {
        "value": False,
        "note": "Never granted by this workflow."}
    package["review"]["status_separation"]["FABRICATION_READINESS"] = {
        "value": False,
        "note": "Never granted by this workflow."}
    package["review"]["formal_engineering_approval"] = False
    package["review"]["fabrication_ready"] = False
    package["review"]["target_index"] = _target_index(package, questions)
    package["accounting"]["reviewer_decisions"] = len(decisions)
    package["accounting"]["reviewers"] = package["review"]["reviewers"]
    package["accounting"]["gate_outcome"] = gate["outcome"]
    package["accounting"]["engineer_confirmed_design_information"] = \
        engineer_confirmed
    package["accounting"]["formal_engineering_approval"] = False
    package["accounting"]["fabrication_ready"] = False
    package["engineering_approval"] = False
    package["fabrication_ready"] = False


def _target_index(package: Mapping[str, Any],
                  questions: list[Mapping[str, Any]]) -> list[dict]:
    targets = [{
        "target_type": "REVIEW_QUESTION",
        "target_id": question["question_id"],
        "review_status": question.get("review_status"),
        "confirmed": question.get("confirmed", False),
    } for question in questions]
    targets.append({
        "target_type": "READINESS_GATE",
        "target_id": "M1.30-D38-GATE",
        "review_status": "PENDING_REVIEW",
        "confirmed": False,
    })
    return targets


# ---------------------------------------------------------------------------
# synthetic validation (never project evidence)
# ---------------------------------------------------------------------------


def _synthetic_event(question_id: str, target_type: str, role: str,
                     decision: str, approved: Any,
                     authoritative: Any = None,
                     justification: str | None = None,
                     reviewer: str = "SYNTHETIC-REVIEWER",
                     source_evidence: list | None = None,
                     engineering_confirmed: bool = False) -> dict:
    event = {
        "decision_id": f"SYNTHETIC-{question_id}",
        "review_event_id": f"SYNTHETIC-EVENT-{question_id}",
        "target_type": target_type,
        "target_id": question_id,
        "decision": decision,
        "reviewer": reviewer,
        "reviewer_role": role,
        "reviewed_at_utc": "2026-10-31T00:00:00+00:00",
        "reason": "SYNTHETIC TEST ONLY — not a project decision",
        "previous_value": {"synthetic": True},
        "approved_value": copy.deepcopy(approved),
        "authoritative_source": copy.deepcopy(authoritative),
        "not_applicable_justification": justification,
        "source_evidence": source_evidence or [{
            "kind": "SYNTHETIC_TEST",
            "ref": "SYNTHETIC-ONLY",
            "text": "Synthetic test evidence; not project evidence."}],
        "engineering_approval_required": False,
        "engineering_approval_granted": False,
        "engineering_confirmed_design_information": engineering_confirmed,
    }
    return event


def _synthetic_ledger(events: list[dict]) -> dict:
    ledger = {
        "schema": DECISION_SCHEMA,
        "version": DECISION_VERSION,
        "ledger_id": "SYNTHETIC-M1.30-TEST",
        "created_at_utc": "2026-10-31T00:00:00+00:00",
        "status": "HUMAN_DECISIONS_RECORDED",
        "decisions": events,
    }
    ledger["fingerprint"] = ledger_fingerprint(ledger)
    return ledger


def _full_synthetic_ledger(package: Mapping[str, Any]) -> dict:
    questions = _question_map(package["review_questions"])
    authoritative = {
        "document": "SYNTHETIC authoritative specification",
        "section": "SYNTHETIC section",
        "revision": "A",
        "page": 1,
        "note": "Synthetic test only.",
    }
    events = [
        _synthetic_event(
            "Q-A1", questions["Q-A1"]["decision_target_type"], "REVIEWER",
            "CONFIRM",
            {"occurrence_ids": ["S101-B15-01"],
             "grid": {"vertical": "J", "horizontal": "3"}}),
        _synthetic_event(
            "Q-B1", questions["Q-B1"]["decision_target_type"], "REVIEWER",
            "CONFIRM",
            {"component_id": "FC-S401-D38-PLATES-01",
             "allocation": "250x10 PL"}),
        _synthetic_event(
            "Q-C1", questions["Q-C1"]["decision_target_type"], "ENGINEER",
            "CONFIRM", {"designation": "250x240x10 PL END PLATE"},
            authoritative=authoritative, engineering_confirmed=True),
        _synthetic_event(
            "Q-C2", questions["Q-C2"]["decision_target_type"], "ENGINEER",
            "NOT_APPLICABLE", {"holes_required": False},
            justification=(
                "Synthetic: end plate confirmed welded and unbolted; no "
                "holes required.")),
        _synthetic_event(
            "Q-C3", questions["Q-C3"]["decision_target_type"], "REVIEWER",
            "CONFIRM", {"bolted": False}),
        _synthetic_event(
            "Q-C4", questions["Q-C4"]["decision_target_type"], "ENGINEER",
            "NOT_APPLICABLE", {},
            justification="Synthetic: Q-C2 not applicable."),
        _synthetic_event(
            "Q-D1", questions["Q-D1"]["decision_target_type"], "REVIEWER",
            "CONFIRM", {"weld_type": "FILLET WELD ALL ROUND",
                        "weld_size": "6"}),
        _synthetic_event(
            "Q-D2", questions["Q-D2"]["decision_target_type"], "REVIEWER",
            "CONFIRM", {"interfaces": ["END PLATE PERIMETER"],
                        "extent": "ALL ROUND",
                        "weld_length_approved": False}),
        _synthetic_event(
            "Q-D3", questions["Q-D3"]["decision_target_type"], "REVIEWER",
            "CONFIRM", {"additional_information": []}),
        _synthetic_event(
            "Q-E1", questions["Q-E1"]["decision_target_type"], "ENGINEER",
            "CONFIRM", {"grade": "300"}, authoritative=authoritative,
            engineering_confirmed=True),
        _synthetic_event(
            "Q-F1", questions["Q-F1"]["decision_target_type"],
            "STEEL_DETAILER", "CONFIRM",
            {"dimensions": [{"item": "B15", "value": 6000, "unit": "mm",
                             "source_type": "DIMENSIONED"}]},
            authoritative=authoritative),
        _synthetic_event(
            "Q-F2", questions["Q-F2"]["decision_target_type"],
            "STEEL_DETAILER", "CONFIRM",
            {"dimensions": [{"item": "connection", "value": 100,
                             "unit": "mm",
                             "source_type": "AUTHORITATIVE_SOURCE"}]},
            authoritative=authoritative),
        _synthetic_event(
            "Q-F3", questions["Q-F3"]["decision_target_type"], "ENGINEER",
            "REJECT", {"measurement_authorized": False}),
        _synthetic_event(
            "Q-G1", questions["Q-G1"]["decision_target_type"], "REVIEWER",
            "CONFIRM", {"mark": "FC-S401-D38-PLATES-02", "quantity": 1,
                        "intended_views": ["END PLATE ELEVATION"]}),
        _synthetic_event(
            "Q-G2", questions["Q-G2"]["decision_target_type"], "ENGINEER",
            "CONFIRM", {"view_types": ["END PLATE ELEVATION"],
                        "scale": "1:10",
                        "scale_source_type": "AUTHORITATIVE_SOURCE"},
            authoritative=authoritative),
    ]
    return _synthetic_ledger(events)


def _run_scenario(package: Mapping[str, Any], name: str, description: str,
                  ledger: Mapping[str, Any],
                  expected_valid: bool,
                  expected_gate: str | None) -> dict:
    problems = validate_decision_ledger(ledger, package)
    valid = not problems
    gate_outcome = None
    if valid:
        trial = copy.deepcopy(package)
        apply_decisions(trial, ledger)
        gate_outcome = trial["readiness"]["gate"]["outcome"]
        formal = trial["review"]["formal_engineering_approval"]
        fabrication = trial["review"]["fabrication_ready"]
    else:
        formal = False
        fabrication = False
    passed = (
        valid == expected_valid
        and (expected_gate is None or gate_outcome == expected_gate)
        and formal is False
        and fabrication is False)
    return {
        "scenario": name,
        "description": description,
        "expected_valid": expected_valid,
        "actual_valid": valid,
        "expected_gate": expected_gate,
        "actual_gate": gate_outcome,
        "formal_engineering_approval": formal,
        "fabrication_ready": fabrication,
        "problems": problems[:5],
        "passed": passed,
        "project_evidence": False,
        "note": "SYNTHETIC TEST ONLY — no decision is project evidence.",
    }


def run_synthetic_validation(package: Mapping[str, Any]) -> dict:
    empty = empty_ledger()
    full = _full_synthetic_ledger(package)
    # Missing source evidence.
    missing_source = copy.deepcopy(full)
    missing_source["decisions"][0]["source_evidence"] = []
    missing_source["fingerprint"] = ledger_fingerprint(missing_source)
    # Grade from a standard reference only.
    standard_grade = copy.deepcopy(full)
    for event in standard_grade["decisions"]:
        if event["target_id"] == "Q-E1":
            event["approved_value"] = {"grade": "NZS 3404"}
            event["authoritative_source"] = {
                "document": "NZS 3404", "section": "Steelwork"}
    standard_grade["fingerprint"] = ledger_fingerprint(standard_grade)
    # Measured dimensions.
    measured = copy.deepcopy(full)
    for event in measured["decisions"]:
        if event["target_id"] == "Q-F1":
            event["approved_value"] = {
                "dimensions": [{"item": "B15", "value": 6000,
                                "unit": "mm",
                                "source_type": "MEASURED"}]}
    measured["fingerprint"] = ledger_fingerprint(measured)
    # N/A holes without unbolted/bolt allocation.
    no_unbolted = copy.deepcopy(full)
    no_unbolted["decisions"] = [
        event for event in no_unbolted["decisions"]
        if event["target_id"] not in ("Q-C3", "Q-B1")]
    no_unbolted["fingerprint"] = ledger_fingerprint(no_unbolted)
    # Ordinary reviewer claiming formal approval.
    approval_claim = copy.deepcopy(full)
    approval_claim["decisions"][0]["reviewer_role"] = "REVIEWER"
    approval_claim["decisions"][0]["engineering_approval_granted"] = True
    approval_claim["fingerprint"] = ledger_fingerprint(approval_claim)
    # Unsupported target.
    unsupported = copy.deepcopy(full)
    unsupported["decisions"][0]["target_id"] = "Q-NOT-A-QUESTION"
    unsupported["fingerprint"] = ledger_fingerprint(unsupported)
    # Unknown mandatory field.
    unknown = copy.deepcopy(full)
    for event in unknown["decisions"]:
        if event["target_id"] == "Q-E1":
            event["decision"] = "UNKNOWN"
            event["approved_value"] = None
    unknown["fingerprint"] = ledger_fingerprint(unknown)
    # Not-applicable holes justified (full ledger is the valid case).
    scenarios = [
        _run_scenario(
            package, "S1_EMPTY_LEDGER",
            "Empty real ledger must leave the gate REFUSED.",
            empty, True, "REFUSED"),
        _run_scenario(
            package, "S2_VALID_FULL_LEDGER",
            "A complete synthetic reviewer/engineer ledger resolves all "
            "fields and reaches ELIGIBLE_FOR_ENGINEERING_REVIEW, without "
            "formal approval or fabrication readiness.",
            full, True, "ELIGIBLE_FOR_ENGINEERING_REVIEW"),
        _run_scenario(
            package, "S3_MISSING_SOURCE_EVIDENCE",
            "A decision with no source evidence is rejected.",
            missing_source, False, None),
        _run_scenario(
            package, "S4_GRADE_STANDARD_ONLY",
            "A standard reference cannot be used as a steel grade.",
            standard_grade, False, None),
        _run_scenario(
            package, "S5_MEASURED_DIMENSIONS",
            "Measured dimensions cannot resolve a fabrication field.",
            measured, False, None),
        _run_scenario(
            package, "S6_NA_HOLES_WITHOUT_UNBOLTED",
            "Not-applicable holes without confirmed unbolted status and "
            "bolt allocation are rejected.",
            no_unbolted, False, None),
        _run_scenario(
            package, "S7_ORDINARY_REVIEWER_APPROVAL",
            "An ordinary reviewer cannot claim formal engineering approval.",
            approval_claim, False, None),
        _run_scenario(
            package, "S8_UNSUPPORTED_TARGET",
            "A decision against an unsupported target is rejected.",
            unsupported, False, None),
        _run_scenario(
            package, "S9_UNKNOWN_REMAINS_BLOCKED",
            "An UNKNOWN mandatory field leaves the gate REFUSED.",
            unknown, True, "REFUSED"),
        _run_scenario(
            package, "S10_NOT_APPLICABLE_JUSTIFIED",
            "A justified not-applicable hole decision with unbolted/bolt "
            "allocation support is accepted; the gate can reach eligibility.",
            full, True, "ELIGIBLE_FOR_ENGINEERING_REVIEW"),
    ]
    return {
        "schema": "steelspec-engineer-synthetic-validation-1",
        "version": VERSION,
        "project_evidence": False,
        "note": (
            "All decisions in these scenarios are synthetic test fixtures.  "
            "They are not written to review_decisions.json and are not "
            "project evidence."),
        "scenarios": scenarios,
        "summary": {
            "scenario_count": len(scenarios),
            "passed": sum(1 for item in scenarios if item["passed"]),
            "failed": sum(1 for item in scenarios if not item["passed"]),
        },
    }


# ---------------------------------------------------------------------------
# model
# ---------------------------------------------------------------------------


def build_model(verified: Mapping[str, Any] | None = None,
                generated_at_utc: str | None = None,
                decisions_path: str | Path | None = None) -> dict:
    verified = verified or load_and_verify_inputs()
    model29 = verified["model29"]
    questions = build_questions(model29)
    register = build_field_register(model29, questions)
    outstanding = build_outstanding_request(questions)
    policy = build_decision_policy()
    ledger = empty_ledger()
    gate = gate_for_package(model29, questions, [])
    targets = _target_index({"review": {}}, questions)
    separation = {
        "MACHINE_OBSERVATION": {
            "count": sum(len(field["source_refs"])
                         for field in model29["field_register"]),
            "note": "Source readings from M1.29, with provenance.",
        },
        "MACHINE_PROPOSED_INTERPRETATION": {
            "count": len(questions) + len(
                model29["candidate_findings"]),
            "note": "Questions and candidate findings are proposals.",
        },
        "HUMAN_REVIEWER_DECISION": {
            "count": 0, "reviewers": [],
            "note": "No human decision is recorded.",
        },
        "ENGINEER_CONFIRMED_DESIGN_INFORMATION": {
            "count": 0,
            "note": "No engineer-confirmed design information yet.",
        },
        "FORMAL_ENGINEERING_APPROVAL": {
            "value": False,
            "note": "Never granted by this workflow.",
        },
        "FABRICATION_READINESS": {
            "value": False,
            "note": "Never granted by this workflow.",
        },
    }
    accounting = {
        "question_count": len(questions),
        "field_register_count": len(register),
        "outstanding_request_count": outstanding["summary"][
            "request_count"],
        "decision_count": 0,
        "reviewer_decision_count": 0,
        "engineer_confirmed_design_information_count": 0,
        "formal_engineering_approval": False,
        "fabrication_ready": False,
        "gate_outcome": gate["outcome"],
        "synthetic_validation_passed": 0,
        "synthetic_validation_failed": 0,
    }
    model = {
        "schema": SCHEMA,
        "version": VERSION,
        "milestone": MILESTONE,
        "generated_at_utc": generated_at_utc or _now(),
        "source": copy.deepcopy(verified["base"]["source"]),
        "input_m1_29": copy.deepcopy(verified["m1_29"]),
        "input_m1_28": copy.deepcopy(EXPECTED_M1_28),
        "input_m1_27": copy.deepcopy(EXPECTED_M1_27),
        "input_chain": {
            "m1_29_fingerprint": EXPECTED_M1_29["fingerprint"],
            "m1_28_fingerprint": EXPECTED_M1_28["fingerprint"],
            "m1_27_fingerprint": EXPECTED_M1_27["fingerprint"],
            "a007_assy_fabs_ga_used": False,
        },
        "subject": {
            "component_id": dec.SUBJECT_COMPONENT_ID,
            "detail_id": dec.SUBJECT_DETAIL_ID,
            "connection_id": dec.SUBJECT_CONNECTION_ID,
            "member_marks": list(dec.SUBJECT_MARKS),
            "designation": "250x240x10 PL END PLATE",
        },
        "evidence_documents": copy.deepcopy(
            model29["evidence_documents"]),
        "source_index": _source_index(model29, questions),
        "review_questions": questions,
        "field_review_register": register,
        "outstanding_information_request": outstanding,
        "decision_policy": policy,
        "readiness": {
            "gate": gate,
            "by_mandatory_input": gate["by_mandatory_input"],
            "effective_field_status": gate["effective_field_status"],
            "missing_or_unresolved_inputs": gate[
                "missing_or_unresolved_inputs"],
            "review_required_inputs": gate["review_required_inputs"],
            "supported_inputs": gate["supported_inputs"],
            "eligible_for_engineering_review": gate[
                "eligible_for_engineering_review"],
            "engineering_approval": False,
            "fabrication_ready": False,
            "fabrication_drawing_allowed": False,
        },
        "review": {
            "schema": "steelspec-engineer-review-1",
            "version": VERSION,
            "status_vocabulary": copy.deepcopy(STATUS_VOCABULARY),
            "status_separation": separation,
            "inputs": {
                "m1_25": {"decision_count": 0},
                "m1_26": {"decision_count": 0},
                "m1_27": {"decision_count": 0},
                "m1_28": {"decision_count": 0},
                "m1_29": {"decision_count": 0},
            },
            "m1_30_ledger": copy.deepcopy(ledger),
            "target_index": targets,
            "decision_count": 0,
            "reviewers": [],
            "engineer_confirmed_design_information_count": 0,
            "formal_engineering_approval": False,
            "fabrication_ready": False,
            "statement": (
                "Machine observation, machine-proposed interpretation, human "
                "reviewer decision, engineer-confirmed design information, "
                "formal engineering approval and fabrication readiness are "
                "separate.  A reviewer decision is not formal engineering "
                "approval."),
        },
        "limitations": [
            "No human reviewer decision is recorded; every question is "
            "PENDING_REVIEW.",
            "No steel grade is stated in the accepted source set.",
            "No authoritative member or connection dimensions exist.",
            "The apparent 1:10 measurement match is not authorized because "
            "the sheet says DO NOT SCALE and the scale statements conflict.",
            "The end plate has no visible holes; the four M20 bolts are "
            "visually grouped with the 250x10 plate.  Both are candidates.",
            "Formal engineering approval and fabrication readiness are false.",
            "A007, ASSY, FABS and GA were not used as generation evidence.",
        ],
        "safety": {
            "database_writes": False,
            "migrations": False,
            "deployment": False,
            "commit_or_push": False,
            "a007_assy_fabs_ga_used": False,
            "prior_artifacts_modified": False,
            "existing_work_modified": False,
        },
        "accounting": accounting,
        "engineering_approval": False,
        "fabrication_ready": False,
        "_model29": model29,
    }
    model["synthetic_validation_summary"] = run_synthetic_validation(model)
    model["accounting"]["synthetic_validation_passed"] = \
        model["synthetic_validation_summary"]["summary"]["passed"]
    model["accounting"]["synthetic_validation_failed"] = \
        model["synthetic_validation_summary"]["summary"]["failed"]
    if decisions_path is not None:
        supplied = _load(decisions_path)
        supplied.setdefault("schema", DECISION_SCHEMA)
        supplied.setdefault("version", DECISION_VERSION)
        supplied.setdefault("ledger_id", "M1.30-REVIEW")
        supplied.setdefault(
            "status",
            "HUMAN_DECISIONS_RECORDED" if supplied.get("decisions")
            else "NO_HUMAN_DECISIONS_RECORDED")
        supplied["fingerprint"] = ledger_fingerprint(supplied)
        problems = validate_decision_ledger(supplied, model)
        model["review_ledger_validation"] = {
            "valid": not problems, "problems": problems}
        if problems:
            raise ReviewError(
                "review ledger is invalid: " + "; ".join(problems[:5]))
        apply_decisions(model, supplied)
    model.pop("_model29", None)
    model["fingerprint"] = model_fingerprint(model)
    return model


def _source_index(model29: Mapping[str, Any],
                  questions: list[Mapping[str, Any]]) -> list[dict]:
    refs: dict[str, dict] = {}
    for question in questions:
        for ref in question.get("source_refs") or []:
            refs[ref["ref_id"]] = ref
    return [refs[key] for key in sorted(refs)]


# ---------------------------------------------------------------------------
# schemas
# ---------------------------------------------------------------------------


def model_schema() -> dict:
    string = {"type": "string"}
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://steelspec.local/schemas/"
               "steelspec-engineer-review-package-1.json",
        "title": "SteelSpec engineer review package",
        "type": "object",
        "required": [
            "schema", "version", "milestone", "generated_at_utc", "source",
            "input_m1_29", "input_m1_28", "input_m1_27", "input_chain",
            "subject", "evidence_documents", "source_index",
            "review_questions", "field_review_register",
            "outstanding_information_request", "decision_policy",
            "readiness", "review", "synthetic_validation_summary",
            "limitations", "safety", "accounting",
            "engineering_approval", "fabrication_ready", "fingerprint",
        ],
        "properties": {
            "schema": {"const": SCHEMA},
            "version": {"const": VERSION},
            "milestone": {"const": MILESTONE},
            "generated_at_utc": string,
            "review_questions": {
                "type": "array",
                "minItems": 15,
                "items": {
                    "type": "object",
                    "required": [
                        "question_id", "category", "title", "prompt",
                        "options", "decision_target_type",
                        "source_refs", "affects_field_ids",
                        "not_applicable_allowed",
                        "authoritative_source_required",
                        "review_status", "confirmed"],
                },
            },
            "field_review_register": {"type": "array", "minItems": 15},
            "outstanding_information_request": {"type": "object"},
            "decision_policy": {"type": "object"},
            "readiness": {
                "type": "object",
                "required": ["gate", "by_mandatory_input",
                             "effective_field_status"],
            },
            "review": {"type": "object"},
            "synthetic_validation_summary": {
                "type": "object",
                "required": ["project_evidence", "scenarios", "summary"],
                "properties": {"project_evidence": {"const": False}},
            },
            "safety": {"type": "object"},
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
               "steelspec-engineer-review-decisions-1.json",
        "title": "SteelSpec engineer review decisions",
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
