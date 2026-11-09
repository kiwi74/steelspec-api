"""M1.27 — integrated structural assembly and fabrication component model.

This module combines the accepted M1.23–M1.26 outputs into one evidence-backed
structural assembly model.  It is deliberately conservative:

* machine observations are kept verbatim and retain their provenance;
* machine proposals (assembly, connection and fabrication component candidates)
  stay proposals and are never promoted by proximity, repetition or appearance;
* reviewer decisions come only from an explicitly supplied decision ledger;
* engineering approval is never inferred from a reviewer decision;
* no physical dimension, cut length, quantity, material grade, hole size or
  weld requirement is invented.

The build is deterministic: the content fingerprint excludes ``generated_at_utc``
and ``fingerprint`` itself.

Build with::

    .venv/bin/python /tmp/m1_27/build_m1_27.py
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

from app.cad_engine import structural_connection_interpretation as m126
from app.cad_engine import structural_member_schedule as m123
from app.cad_engine import structural_reviewed_model as m125
from app.cad_engine import structural_spatial_model as m124

SCHEMA = "steelspec-structural-assembly-model-1"
VERSION = "1.0.0"
MILESTONE = "M1.27"
DECISION_SCHEMA = "steelspec-structural-assembly-decisions-1"
DECISION_VERSION = "1.0.0"

REPO = Path("/Users/chad/Downloads/steelspec-api")
SOURCE_PATH = Path(
    "/Users/chad/sarsfield-source/38958_60 Sarsfield Structural drawings.pdf")
M1_20_PATH = Path("/tmp/m1_20/a007_interpretation.json")
M1_21_PATH = Path("/tmp/m1_21/a007_component_model.json")
M1_22_PATH = Path("/tmp/m1_22/structural_evidence_register.json")
M1_23_PATH = Path("/tmp/m1_23/sarsfield_member_schedule.json")
M1_24_PATH = Path("/tmp/m1_24/structural_spatial_model.json")
M1_24_REFERENCES_PATH = Path("/tmp/m1_24/source_coordinate_references.json")
M1_25_PATH = Path("/tmp/m1_25/reviewed_structural_model.json")
M1_25_LEDGER_PATH = Path("/tmp/m1_25/review_decisions.json")
M1_26_PATH = Path("/tmp/m1_26/structural_connection_model.json")
M1_26_LEDGER_PATH = Path("/tmp/m1_26/review_decisions.json")
A007_SPEC_PATH = REPO / "app/cad_engine/a007_reproduction_spec.py"

EXPECTED_SOURCE_SHA256 = (
    "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7")
EXPECTED_SOURCE_SIZE = 11715155
EXPECTED_PAGE_COUNT = 13

EXPECTED_INPUTS: dict[str, dict[str, str]] = {
    "m1_23": {
        "path": str(M1_23_PATH),
        "sha256":
            "b494066d9ef5f8f422c52b987fdb9c7c5aaab7eabf5b09c2de6056e3281b7946",
        "fingerprint":
            "7bd96df4e73987663e0d0116ba1fcdcacd1898833e63793803b70e9cb6f0e6e8",
        "schema": "steelspec-structural-member-schedule-1",
    },
    "m1_24": {
        "path": str(M1_24_PATH),
        "sha256":
            "43238d720dd4767fb8dbacffb360c7d15a9b940630cc48df7d8e443dec59bf8e",
        "fingerprint":
            "ef23b3c34fa8dbf2296b18406b3300346f1b878633e02f38922d94d4db638da5",
        "schema": "steelspec-structural-spatial-model-1",
    },
    "m1_25": {
        "path": str(M1_25_PATH),
        "sha256":
            "5d993d89b0894255a0b8a5612d9ce33bc7d041d99b4f9a5847fde810f43f2bbc",
        "fingerprint":
            "130875ff96df72bab44d1442924734bd3f6bb7f53c87c5dbcc9e925298f2c5fd",
        "schema": "steelspec-structural-reviewed-model-1",
    },
    "m1_26": {
        "path": str(M1_26_PATH),
        "sha256":
            "9452879a0c99570d1972805610fe706232ee7c558c855fe5439ff4a2861fc3bd",
        "fingerprint":
            "8bf4850953b237b3fba0301e22837b43bd49fd57b02ab7bf4fc59390ef239300",
        "schema": "steelspec-structural-connection-model-1",
    },
}

EXPECTED_M1_25_LEDGER = {
    "sha256":
        "34e991721022704bae9ab38e0d845b571f44742071ff7f6459bdfc614fa79319",
    "fingerprint":
        "7826ebba3f590caeaa3db75c954a6dce78be7785db550531f207515d21ecb314",
    "decision_count": 0,
    "status": "NO_HUMAN_DECISIONS_RECORDED",
}
EXPECTED_M1_26_LEDGER = {
    "sha256":
        "ba25486b82731c49d448f8a8ef2b0462bcc07ddd92df33d9c1426db3009b031d",
    "fingerprint":
        "050916ae55acf2052e5de560c4523ab15e4643a8e327f12d716bbc2a4dbd074c",
    "decision_count": 0,
    "status": "NO_HUMAN_DECISIONS_RECORDED",
}

EXPECTED_PRIOR_SHA256 = {
    "m1_20": "ab466b61347d5e184686b599d2550efa3f8a4536730e30539035628b02cfa20b",
    "m1_21": "f46225e67b2260b4451c13369bffe242aaa7192425264d12dd1006b18ee40e52",
    "m1_22": "2c5fa1db0f7c0fc91e9f79597c4d021db9553db7527b60a9dc555af4e55299a4",
    "m1_23": "b494066d9ef5f8f422c52b987fdb9c7c5aaab7eabf5b09c2de6056e3281b7946",
    "m1_24": "43238d720dd4767fb8dbacffb360c7d15a9b940630cc48df7d8e443dec59bf8e",
    "m1_24_references":
        "10867000093df739d8aaa6218665ec47c1165d94662d9c1156a4bd709d868ca6",
    "m1_25": "5d993d89b0894255a0b8a5612d9ce33bc7d041d99b4f9a5847fde810f43f2bbc",
    "m1_25_ledger":
        "34e991721022704bae9ab38e0d845b571f44742071ff7f6459bdfc614fa79319",
    "m1_26": "9452879a0c99570d1972805610fe706232ee7c558c855fe5439ff4a2861fc3bd",
    "m1_26_ledger":
        "ba25486b82731c49d448f8a8ef2b0462bcc07ddd92df33d9c1426db3009b031d",
    "a007_reproduction_spec":
        "972fc2aa972a166e1254242b52dc73ad31581314f6b0cc56c28a37014a9752fe",
    "source": EXPECTED_SOURCE_SHA256,
}
PRIOR_PATHS = {
    "m1_20": M1_20_PATH,
    "m1_21": M1_21_PATH,
    "m1_22": M1_22_PATH,
    "m1_23": M1_23_PATH,
    "m1_24": M1_24_PATH,
    "m1_24_references": M1_24_REFERENCES_PATH,
    "m1_25": M1_25_PATH,
    "m1_25_ledger": M1_25_LEDGER_PATH,
    "m1_26": M1_26_PATH,
    "m1_26_ledger": M1_26_LEDGER_PATH,
    "a007_reproduction_spec": A007_SPEC_PATH,
    "source": SOURCE_PATH,
}

RELATIONSHIP_CLASSES = (
    "SAME_PHYSICAL_MEMBER",
    "SEPARATE_MEMBERS_SAME_MARK",
    "SAME_ASSEMBLY",
    "GEOMETRIC_INTERSECTION_ONLY",
    "UNRESOLVED",
)
ASSEMBLY_STATUSES = (
    "MACHINE_PROPOSAL",
    "UNRESOLVED",
    "REVIEWER_CONFIRMED",
    "REVIEWER_REJECTED",
    "REVIEWER_DEFERRED",
)
CONNECTION_STATUSES = (
    "DETAIL_LEVEL_OBSERVED_UNASSIGNED",
    "DETAIL_LEVEL_REVIEWER_ACCEPTED_UNASSIGNED",
    "REVIEWER_REJECTED",
    "REVIEWER_DEFERRED",
)
REVIEW_STATUSES = (
    "PENDING_REVIEW",
    "CONFIRMED",
    "CORRECTED",
    "REJECTED",
    "DEFERRED",
    "UNRESOLVED",
)
DECISION_VALUES = ("CONFIRM", "CORRECT", "REJECT", "DEFER", "UNRESOLVED")
DECISION_TYPES = (
    "MEMBER_ASSEMBLY_RELATIONSHIP",
    "CANDIDATE_ASSEMBLY",
    "CONNECTION_INTEGRATION",
    "FABRICATION_COMPONENT",
    "FABRICATION_GAP",
)
DECISION_STATUS_MAP = {
    "CONFIRM": "CONFIRMED",
    "CORRECT": "CORRECTED",
    "REJECT": "REJECTED",
    "DEFER": "DEFERRED",
    "UNRESOLVED": "UNRESOLVED",
}

MEMBER_COMPONENT_PROPERTIES = (
    ("quantity", "Quantity of physical members", True),
    ("length_mm", "Physical member length", True),
    ("cut_length_mm", "Cut length", True),
    ("material_grade", "Steel material grade", True),
    ("mass_kg", "Member mass", False),
    ("hole_locations", "Hole locations and diameters", True),
    ("weld_requirements", "Weld requirements", True),
    ("surface_treatment", "Surface treatment or coating", False),
    ("primary_secondary_role", "Primary/secondary structural role", False),
    ("connection_assignment", "Connections assigned to this member", True),
)
CONNECTION_COMPONENT_PROPERTIES = (
    ("quantity", "Component quantity", True),
    ("outline_or_cut_geometry", "Component outline or cut geometry", True),
    ("explicit_thickness", "Component thickness stated in the source", True),
    ("material_grade", "Steel material grade", True),
    ("hole_diameter", "Hole diameter", True),
    ("hole_locations", "Hole locations and edge distances", True),
    ("weld_requirement", "Component-specific weld requirement", True),
    ("component_identity", "Unambiguous component identity", True),
)

DETAIL_FIELD_GROUPS = (
    "members", "marks", "sections", "plates", "cleats", "end_plates",
    "gussets", "stiffeners", "bolts", "holes", "welds", "anchors", "screws",
    "studs", "bars", "straps", "washers", "dimensions", "notes",
)

STATUS_VOCABULARY = {
    "MACHINE_OBSERVATION": (
        "A value or geometry read from the source and recorded with its "
        "source reference.  It is not a reviewer decision."),
    "MACHINE_PROPOSAL": (
        "A machine-proposed relationship, assembly, connection integration or "
        "fabrication component.  It remains PENDING_REVIEW."),
    "REVIEWER_DECISION": (
        "A decision event supplied by a named reviewer in an exported ledger.  "
        "It is recorded beside the machine value, never over it."),
    "CONFIRMED_STRUCTURAL_INFORMATION": (
        "A machine proposal or field that a reviewer has explicitly confirmed "
        "or corrected in a decision ledger.  This is not engineering approval."),
    "ENGINEERING_APPROVAL": (
        "A qualified engineer's approval for design or fabrication.  This "
        "model never infers it and always reports false."),
}

_SECTION_MM_RE = re.compile(r"(\d+(?:\.\d+)?)\s*mm\b", re.IGNORECASE)


class ProvenanceError(RuntimeError):
    """Raised when a source or input identity cannot be verified."""


def _canonical(payload: Any) -> bytes:
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"),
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


def _deep(value: Any) -> Any:
    return copy.deepcopy(value)


def _strip(record: Mapping[str, Any], added: Iterable[str]) -> dict:
    added = set(added)
    return {k: _deep(v) for k, v in record.items() if k not in added}


def _norm_section(value: Any) -> str:
    if not value:
        return ""
    text = str(value).upper().replace("×", "X").replace("Х", "X")
    return re.sub(r"\s+", "", text)


# ---------------------------------------------------------------------------
# provenance
# ---------------------------------------------------------------------------


def source_identity() -> dict:
    """Verify the source PDF and return its identity record."""
    if not SOURCE_PATH.exists():
        raise ProvenanceError(f"source PDF not found: {SOURCE_PATH}")
    actual_sha = sha256_file(SOURCE_PATH)
    if actual_sha != EXPECTED_SOURCE_SHA256:
        raise ProvenanceError(
            f"source SHA-256 mismatch: {actual_sha}")
    size = SOURCE_PATH.stat().st_size
    if size != EXPECTED_SOURCE_SIZE:
        raise ProvenanceError(f"source size mismatch: {size}")
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - environment guard
        raise ProvenanceError(
            "pypdf is required to verify the source page count") from exc
    page_count = len(PdfReader(str(SOURCE_PATH)).pages)
    if page_count != EXPECTED_PAGE_COUNT:
        raise ProvenanceError(f"source page count mismatch: {page_count}")
    return {
        "schema": "steelspec-structural-source-identity-1",
        "file": str(SOURCE_PATH),
        "sha256": actual_sha,
        "size_bytes": size,
        "page_count": page_count,
        "expected_sha256": EXPECTED_SOURCE_SHA256,
        "identity_verified": True,
    }


def _recompute_input_fingerprints(models: Mapping[str, Mapping[str, Any]]) -> dict:
    return {
        "m1_23": m123.schedule_fingerprint(models["m1_23"]),
        "m1_24": m124.spatial_fingerprint(models["m1_24"]),
        "m1_25": m125.reviewed_model_fingerprint(models["m1_25"]),
        "m1_26": m126.model_fingerprint(models["m1_26"]),
    }


def load_and_verify_inputs() -> dict[str, Any]:
    """Load every input, verify file and content identity, and refuse on drift.

    Returns a dict with the loaded models and the identity records that are
    embedded in the output model.
    """
    models: dict[str, Any] = {}
    identity: dict[str, Any] = {}
    for key, expected in EXPECTED_INPUTS.items():
        path = Path(expected["path"])
        if not path.exists():
            raise ProvenanceError(f"{key} model not found: {path}")
        actual_sha = sha256_file(path)
        if actual_sha != expected["sha256"]:
            raise ProvenanceError(
                f"{key} file SHA-256 mismatch: {actual_sha}")
        model = _load(path)
        if model.get("schema") != expected["schema"]:
            raise ProvenanceError(
                f"{key} schema mismatch: {model.get('schema')!r}")
        models[key] = model
        identity[key] = {
            "file": str(path),
            "sha256": actual_sha,
            "schema": model.get("schema"),
            "fingerprint": model.get("fingerprint"),
        }

    recomputed = _recompute_input_fingerprints(models)
    for key, value in recomputed.items():
        if value != EXPECTED_INPUTS[key]["fingerprint"]:
            raise ProvenanceError(
                f"{key} content fingerprint mismatch: {value}")
        if models[key].get("fingerprint") != value:
            raise ProvenanceError(
                f"{key} embedded fingerprint mismatch: "
                f"{models[key].get('fingerprint')!r}")
        identity[key]["fingerprint_recomputed"] = value
        identity[key]["identity_verified"] = True

    # M1.25 and M1.26 ledgers must be present, empty and unchanged.
    for key, path, expected in (
            ("m1_25", M1_25_LEDGER_PATH, EXPECTED_M1_25_LEDGER),
            ("m1_26", M1_26_LEDGER_PATH, EXPECTED_M1_26_LEDGER)):
        if not path.exists():
            raise ProvenanceError(f"{key} decision ledger not found: {path}")
        ledger = _load(path)
        actual_sha = sha256_file(path)
        if actual_sha != expected["sha256"]:
            raise ProvenanceError(
                f"{key} ledger file SHA-256 mismatch: {actual_sha}")
        fp = (m125._ledger_fingerprint(ledger) if key == "m1_25"
              else m126.ledger_fingerprint(ledger))
        if fp != expected["fingerprint"]:
            raise ProvenanceError(f"{key} ledger fingerprint mismatch: {fp}")
        if len(ledger.get("decisions", [])) != expected["decision_count"]:
            raise ProvenanceError(
                f"{key} ledger decision count is not "
                f"{expected['decision_count']}")
        identity[key]["review_ledger"] = {
            "file": str(path),
            "sha256": actual_sha,
            "fingerprint": fp,
            "schema": ledger.get("schema"),
            "decision_count": len(ledger.get("decisions", [])),
            "status": ledger.get("status"),
        }

    # Cross-check the identities M1.26 recorded for its own inputs.
    embedded = models["m1_26"].get("input_milestones", {})
    for key in ("m1_23", "m1_24", "m1_25"):
        record = embedded.get(key, {})
        if record.get("sha256") != identity[key]["sha256"]:
            raise ProvenanceError(
                f"M1.26 recorded a different {key} file SHA-256")
        if record.get("fingerprint") != identity[key]["fingerprint"]:
            raise ProvenanceError(
                f"M1.26 recorded a different {key} fingerprint")
    if (models["m1_25"].get("review_ledger") or {}).get("fingerprint") != \
            EXPECTED_M1_25_LEDGER["fingerprint"]:
        raise ProvenanceError("M1.25 embedded ledger fingerprint drift")
    if (models["m1_26"].get("review_ledger") or {}).get("fingerprint") != \
            EXPECTED_M1_26_LEDGER["fingerprint"]:
        raise ProvenanceError("M1.26 embedded ledger fingerprint drift")
    if (models["m1_25"].get("review_ledger") or {}).get("decision_count") != 0:
        raise ProvenanceError("M1.25 contains reviewer decisions")
    if (models["m1_26"].get("review_ledger") or {}).get("decisions"):
        raise ProvenanceError("M1.26 contains reviewer decisions")

    return {"models": models, "identity": identity}


# ---------------------------------------------------------------------------
# small extraction helpers
# ---------------------------------------------------------------------------


def _field(record: Mapping[str, Any], name: str) -> dict:
    field = (record.get("fields") or {}).get(name) or {}
    return {
        "value": field.get("value"),
        "status": field.get("status"),
    }


def _source_evidence(field: Mapping[str, Any], limit: int = 6) -> list[dict]:
    evidence = field.get("evidence") or []
    result = []
    for item in evidence[:limit]:
        result.append({
            "kind": item.get("kind") or "SCHEDULE_FIELD_EVIDENCE",
            "row_id": item.get("row_id"),
            "sheet": item.get("sheet"),
            "value": item.get("value"),
            "text": item.get("text"),
            "observation_id": item.get("observation_id"),
        })
    return result


def _absence(kind: str, text: str) -> dict:
    return {"kind": kind, "text": text}


def _explicit_mm_tokens(value: Any) -> list[str]:
    if value is None:
        return []
    return _SECTION_MM_RE.findall(str(value))


def _explicit_thickness_text(value: Any) -> str | None:
    """Return a thickness token only when the text supports that reading.

    The source uses millimetre tokens for several things (embedment, spacing,
    member dimensions).  A token is accepted as a component thickness only
    when it is attached to a plate-like component designation or is the final
    dimension of a plate/washer designation.  Everything else stays verbatim
    in ``explicit_mm_tokens_text`` and the thickness property remains a gap.
    """
    if value is None:
        return None
    text = str(value).upper()
    if any(keyword in text for keyword in (
            "EMBEDMENT", "EMBED", "MIN INTO", "SPACING", "CRS", "LONG",
            "GAUGE", "RADIUS", "DIAMETER", "DIA", "LG ")):
        return None
    tokens = _explicit_mm_tokens(value)
    if not tokens:
        return None
    if re.search(r"\bTHICK(?:NESS)?\b", text):
        return tokens[0] + "mm"
    if re.match(r"^\s*\d+(?:\.\d+)?\s*MM\b", text):
        return tokens[0] + "mm"
    if re.search(r"\bDEPTH\s+\d+(?:\.\d+)?\s*MM\b", text):
        return tokens[0] + "mm"
    if re.search(
            r"\d+\s*[X×]\s*\d+\s*[X×]\s*\d+(?:\.\d+)?\s*MM\b", text):
        return tokens[-1] + "mm"
    if re.search(
            r"\d+\s*[X×]\s*\d+(?:\.\d+)?\s*MM\s+(?:BASE\s+)?PL\b", text):
        return tokens[-1] + "mm"
    return None


def _value_of(fields: Mapping[str, Any], group: str) -> list[Any]:
    return [item.get("value") for item in fields.get(group, []) or []]


def _compact_association(record: Mapping[str, Any]) -> dict:
    return {
        "association_id": record.get("association_id"),
        "detail_id": record.get("detail_id"),
        "proposed_member_mark": record.get("proposed_member_mark"),
        "proposed_member_occurrence_id":
            record.get("proposed_member_occurrence_id"),
        "binding_level": record.get("binding_level"),
        "occurrence_binding_status": record.get("occurrence_binding_status"),
        "basis": record.get("basis"),
        "status": record.get("status"),
        "confirmed": False,
        "evidence_for": _deep(record.get("evidence_for") or []),
        "evidence_against": _deep(record.get("evidence_against") or []),
        "note": record.get("note"),
    }


def _review_target(target_type: str, target_id: str) -> dict:
    return {
        "target_type": target_type,
        "target_id": target_id,
        "review_status": "PENDING_REVIEW",
        "review_history": [],
        "review_decision": None,
        "reviewed_value": None,
        "confirmed": False,
    }


# ---------------------------------------------------------------------------
# Part A — integrated model pieces
# ---------------------------------------------------------------------------


def build_member_schedule(model23: Mapping[str, Any]) -> dict:
    rows = []
    for row in model23.get("rows", []):
        fields = row.get("fields") or {}
        rows.append({
            "row_id": row.get("row_id"),
            "panel_id": row.get("panel_id"),
            "panel_kind": row.get("panel_kind"),
            "row_index": row.get("row_index"),
            "page": row.get("page"),
            "sheet": row.get("sheet"),
            "status": row.get("status"),
            "confidence": row.get("confidence"),
            "member_mark": _field(row, "member_mark"),
            "section": _field(row, "section"),
            "description": _field(row, "description"),
            "material_grade": _field(row, "material_grade"),
            "length_mm": _field(row, "length_mm"),
            "quantity": _field(row, "quantity"),
            "grid_location": _field(row, "grid_location"),
            "drawing_reference": _field(row, "drawing_reference"),
            "revision": _field(row, "revision"),
        })
    return {
        "schema": model23.get("schema"),
        "version": model23.get("version"),
        "source_fingerprint": model23.get("fingerprint"),
        "consolidated_rows": _deep(model23.get("consolidated_rows") or []),
        "row_index": rows,
        "summary": {
            "consolidated_row_count": len(
                model23.get("consolidated_rows") or []),
            "per_sheet_row_count": len(rows),
            "rows_with_mark": sum(
                1 for r in rows
                if (r["member_mark"] or {}).get("value")),
            "rows_with_length": sum(
                1 for r in rows if (r["length_mm"] or {}).get("value")),
            "rows_with_quantity": sum(
                1 for r in rows if (r["quantity"] or {}).get("value")),
            "rows_with_material_grade": sum(
                1 for r in rows
                if (r["material_grade"] or {}).get("value")),
        },
    }


def build_member_records(
        consolidated_rows: list[Mapping[str, Any]],
        occurrences: list[Mapping[str, Any]],
        associations: list[Mapping[str, Any]],
        assembly_by_detail: Mapping[str, str],
        connection_by_detail: Mapping[str, str],
) -> tuple[list[dict], dict[str, dict]]:
    by_schedule_row: dict[str, list[Mapping[str, Any]]] = {}
    for occurrence in occurrences:
        row_id = (occurrence.get("section") or {}).get("source_row_id")
        by_schedule_row.setdefault(row_id, []).append(occurrence)

    by_mark: dict[str, list[Mapping[str, Any]]] = {}
    for occurrence in occurrences:
        by_mark.setdefault(occurrence.get("mark"), []).append(occurrence)

    records: list[dict] = []
    by_mark_record: dict[str, dict] = {}
    for row in consolidated_rows:
        row_id = row.get("consolidated_row_id")
        fields = row.get("fields") or {}
        mark_field = _field(row, "member_mark")
        mark = mark_field.get("value")
        section_field = _field(row, "section")
        occs = by_schedule_row.get(row_id, [])
        mismatches = [
            o.get("member_occurrence_id") for o in occs
            if mark and o.get("mark") != mark]
        detail_assocs = []
        if mark:
            detail_assocs = []
            for association in associations:
                if association.get("proposed_member_mark") != mark:
                    continue
                compact = _compact_association(association)
                detail_id = compact.get("detail_id")
                compact["connection_integration_id"] = (
                    connection_by_detail.get(detail_id))
                compact["candidate_assembly_ids"] = (
                    [assembly_by_detail[detail_id]]
                    if detail_id in assembly_by_detail else [])
                detail_assocs.append(compact)
        detail_ids = sorted({a["detail_id"] for a in detail_assocs
                             if a.get("detail_id")})
        record = {
            "member_record_id": f"MR-{row_id}",
            "consolidated_row_id": row_id,
            "panel_kind": row.get("panel_kind"),
            "mark": mark_field,
            "section": section_field,
            "description": _field(row, "description"),
            "grid_location": _field(row, "grid_location"),
            "drawing_references": _deep(
                fields.get("drawing_references") or []),
            "schedule_status": row.get("status"),
            "schedule_confidence": row.get("confidence"),
            "source_row_ids": _deep(row.get("source_rows") or []),
            "source_sheets": _deep(row.get("sheets") or []),
            "source_field_evidence": {
                "member_mark": _source_evidence(
                    fields.get("member_mark") or {}),
                "section": _source_evidence(fields.get("section") or {}),
                "description": _source_evidence(
                    fields.get("description") or {}),
            },
            "occurrence_ids": [o.get("member_occurrence_id")
                               for o in occs],
            "occurrence_count_observed": len(occs),
            "occurrence_link_basis": (
                "M1.24 occurrence section.source_row_id equals this "
                "consolidated schedule row; the label mark was checked."),
            "occurrence_mark_mismatches": mismatches,
            "geometry_available": any(
                (o.get("geometry") or {}).get("status") == "CANDIDATE"
                for o in occs),
            "detail_association_proposals": detail_assocs,
            "candidate_detail_ids": detail_ids,
            "candidate_connection_integration_ids": sorted(
                {connection_by_detail[d] for d in detail_ids
                 if d in connection_by_detail}),
            "candidate_assembly_ids": sorted(
                {assembly_by_detail[d] for d in detail_ids
                 if d in assembly_by_detail}),
            "unresolved": [],
            "status": "MACHINE_OBSERVATION",
            "review_status": "PENDING_REVIEW",
            "review_history": [],
            "confirmed": False,
            "engineering_approval": False,
        }
        if not occs:
            record["unresolved"].append(
                "no plan occurrence was measured for this schedule row")
        if row.get("status") in ("CONFLICTED", "AMBIGUOUS", "PARTIAL"):
            record["unresolved"].append(
                f"schedule row status is {row.get('status')}")
        if not section_field.get("value"):
            record["unresolved"].append("no section designation was observed")
        if not mark:
            record["unresolved"].append("no member mark was observed")
        record["unresolved"].extend([
            "physical quantity is not stated in the schedule",
            "physical length/cut length is not stated in the schedule",
            "material grade is not stated in the schedule",
        ])
        records.append(record)
        if mark:
            by_mark_record.setdefault(mark, record)
    return records, by_mark_record


def build_occurrences(
        occurrences: list[Mapping[str, Any]],
        member_records: list[Mapping[str, Any]],
        associations: list[Mapping[str, Any]],
        assemblies: list[Mapping[str, Any]],
        connections: list[Mapping[str, Any]],
        review25: Mapping[str, Mapping[str, Any]],
        m24_pages: list[Mapping[str, Any]],
) -> list[dict]:
    record_by_id = {r["member_record_id"]: r for r in member_records}
    record_by_row = {r["consolidated_row_id"]: r for r in member_records}
    assoc_by_mark: dict[str, list[dict]] = {}
    for item in associations:
        mark = item.get("proposed_member_mark")
        if mark:
            assoc_by_mark.setdefault(mark, []).append(item)
    assembly_by_detail = {}
    for assembly in assemblies:
        assembly_by_detail.setdefault(
            assembly.get("detail_id"), []).append(assembly["assembly_id"])
    connection_by_detail = {c["detail_id"]: c["integration_id"]
                            for c in connections
                            if c.get("detail_id")}
    page_by_sheet = {p.get("sheet"): p for p in m24_pages}
    result: list[dict] = []
    for occurrence in occurrences:
        occurrence = _deep(occurrence)
        row_id = (occurrence.get("section") or {}).get("source_row_id")
        record = record_by_row.get(row_id)
        review = review25.get(occurrence.get("member_occurrence_id")) or {
            "review_status": "MISSING_M1_25_REVIEW",
            "confirmed": False,
        }
        candidates = []
        for association in assoc_by_mark.get(occurrence.get("mark"), []):
            detail_id = association.get("detail_id")
            candidates.append({
                "association_id": association.get("association_id"),
                "detail_id": detail_id,
                "status": association.get("status"),
                "basis": association.get("basis"),
                "binding_level": association.get("binding_level"),
                "occurrence_binding_status":
                    association.get("occurrence_binding_status"),
                "connection_integration_id":
                    connection_by_detail.get(detail_id),
                "candidate_assembly_ids":
                    assembly_by_detail.get(detail_id, []),
                "confirmed": False,
            })
        page = page_by_sheet.get(occurrence.get("sheet"))
        occurrence["integration"] = {
            "schedule_record_id": row_id,
            "member_record_id": (record or {}).get("member_record_id"),
            "schedule_mark_match": (
                None if not record else
                (record["mark"]["value"] == occurrence.get("mark"))),
            "m1_25_review_reference": {
                "target_type": "MEMBER_GEOMETRY",
                "target_id": occurrence.get("member_occurrence_id"),
                "review_status": review.get("review_status"),
                "confirmed": False,
                "source": "M1.25",
            },
            "detail_association_candidates": candidates,
            "proximity_detail_references": _deep(
                occurrence.get("detail_references") or []),
            "candidate_connection_integration_ids": sorted(
                {c["connection_integration_id"] for c in candidates
                 if c.get("connection_integration_id")}),
            "candidate_assembly_ids": sorted(
                {a for c in candidates
                 for a in c.get("candidate_assembly_ids", [])}),
            "viewer_image": (page or {}).get("image", {}).get("file"),
            "viewer_sheet": occurrence.get("sheet"),
            "evidence_preserved": True,
            "physical_dimensions": False,
            "engineering_approval": False,
        }
        result.append(occurrence)
    return result


def _resolve_detail_reference(
        reference: str | None,
        known_detail_ids: Mapping[str, Mapping[str, Any]],
        known_numbers_by_sheet: Mapping[str, set[int]],
) -> dict:
    if not reference or "/" not in str(reference):
        return {
            "resolution": "UNPARSEABLE_REFERENCE",
            "detail_id": None,
            "available_in_evidence_set": False,
        }
    number_text, sheet = str(reference).split("/", 1)
    try:
        number = int(number_text.strip())
    except ValueError:
        return {
            "resolution": "UNPARSEABLE_REFERENCE",
            "detail_id": None,
            "available_in_evidence_set": False,
        }
    detail_id = f"{sheet.strip()}-D{number:02d}"
    if detail_id in known_detail_ids:
        return {
            "resolution": "RESOLVED_TO_M1_26_DETAIL",
            "detail_id": detail_id,
            "available_in_evidence_set": True,
        }
    if sheet.strip() in ("S401", "S402"):
        return {
            "resolution": "REFERENCED_DETAIL_NOT_IN_EVIDENCE_SET",
            "detail_id": detail_id,
            "available_in_evidence_set": False,
        }
    return {
        "resolution": "EXTERNAL_SHEET_NOT_IN_EVIDENCE_SET",
        "detail_id": detail_id,
        "available_in_evidence_set": False,
    }


def build_spatial_evidence(
        model24: Mapping[str, Any],
        details26: Mapping[str, Mapping[str, Any]],
        reviews25: Mapping[str, Mapping[str, Any]],
) -> dict:
    known_numbers: dict[str, set[int]] = {}
    for detail in details26.values():
        known_numbers.setdefault(detail.get("drawing_sheet"), set()).add(
            detail.get("detail_number"))

    callouts = []
    resolution_counts: dict[str, int] = {}
    for callout in model24.get("detail_callouts") or []:
        item = _deep(callout)
        resolved = _resolve_detail_reference(
            item.get("reference"), details26, known_numbers)
        item["resolution"] = resolved
        item["m1_26_detail_id"] = resolved.get("detail_id") \
            if resolved.get("available_in_evidence_set") else None
        item["m1_25_review_reference"] = {
            "target_type": "DETAIL_CALLOUT_BINDING",
            "target_id": item.get("detail_callout_id"),
            "review_status": (
                reviews25.get(item.get("detail_callout_id")) or {}
            ).get("review_status", "MISSING_M1_25_REVIEW"),
            "confirmed": False,
            "source": "M1.25",
        }
        item["promotion"] = {
            "promoted": False,
            "basis": "READ_ONLY_CALLOUT",
        }
        callouts.append(item)
        key = resolved["resolution"]
        resolution_counts[key] = resolution_counts.get(key, 0) + 1

    intersections = []
    for intersection in model24.get("member_intersections") or []:
        item = _deep(intersection)
        resolved = []
        for reference in item.get("nearby_detail_references") or []:
            ref = _resolve_detail_reference(
                reference.get("reference"), details26, known_numbers)
            resolved.append({
                "detail_callout_id": reference.get("detail_callout_id"),
                "reference": reference.get("reference"),
                "association_basis": reference.get("association_basis"),
                "resolution": ref["resolution"],
                "detail_id": ref.get("detail_id"),
            })
        item["integration"] = {
            "classification": "GEOMETRIC_INTERSECTION_ONLY",
            "connection_promoted": False,
            "assembly_promoted": False,
            "nearby_detail_resolution": resolved,
            "m1_25_review_reference": {
                "target_type": "CONNECTION_INTERFACE",
                "target_id": item.get("intersection_id"),
                "review_status": "SEE_CONNECTION_INTERFACE_INDEX",
                "confirmed": False,
                "source": "M1.25",
            },
            "note": (
                "A measured line crossing is geometry, not evidence of a "
                "connection or an assembly relationship."),
        }
        intersections.append(item)

    pages = []
    for page in model24.get("pages") or []:
        pages.append({
            "page": page.get("page"),
            "sheet": page.get("sheet"),
            "revision": page.get("revision"),
            "page_class": page.get("page_class"),
            "image": _deep(page.get("image") or {}),
            "plan_region": _deep(page.get("plan_region") or {}),
            "grid_region": _deep(page.get("grid_region") or {}),
        })

    return {
        "coordinate_system": _deep(model24.get("coordinate_system") or {}),
        "pages": pages,
        "grid_sequences": _deep(model24.get("grid_sequences") or {}),
        "grid_lines": _deep(model24.get("grid_lines") or []),
        "grid_intersections": _deep(
            model24.get("grid_intersections") or []),
        "level_references": _deep(
            model24.get("level_references") or []),
        "connection_text_observations": _deep(
            model24.get("connection_text_observations") or []),
        "unresolved_plan_marks": _deep(
            model24.get("unresolved_plan_marks") or []),
        "detail_callouts": callouts,
        "member_intersections": intersections,
        "callout_resolution_summary": resolution_counts,
    }


def build_structural_details(
        details26: list[Mapping[str, Any]],
        associations: list[Mapping[str, Any]],
        member_records_by_mark: Mapping[str, Mapping[str, Any]],
        connections_by_detail: Mapping[str, str],
        assemblies_by_detail: Mapping[str, str],
        callouts_by_detail: Mapping[str, list[str]],
        review25: Mapping[str, Mapping[str, Any]],
) -> list[dict]:
    assoc_by_detail: dict[str, list[Mapping[str, Any]]] = {}
    for association in associations:
        if association.get("detail_id"):
            assoc_by_detail.setdefault(
                association["detail_id"], []).append(association)
    result = []
    for detail in details26:
        item = _deep(detail)
        detail_id = item.get("detail_id")
        explicit_marks = [
            value for value in _value_of(
                item.get("engineering_fields") or {}, "marks")
            if value]
        explicit_member_records = []
        for mark in explicit_marks:
            record = member_records_by_mark.get(mark)
            if record:
                explicit_member_records.append({
                    "mark": mark,
                    "member_record_id": record["member_record_id"],
                    "evidence": "EXPLICIT_MARK_IN_DETAIL",
                })
        item["integration"] = {
            "m1_26_review_reference": {
                "target_type": "DETAIL_INTERPRETATION",
                "target_id": detail_id,
                "review_status": "PENDING_REVIEW",
                "confirmed": False,
                "source": "M1.26",
            },
            "m1_25_callout_binding_references": {
                callout_id: {
                    "target_type": "DETAIL_CALLOUT_BINDING",
                    "target_id": callout_id,
                    "review_status": (
                        review25.get(callout_id) or {}
                    ).get("review_status", "MISSING_M1_25_REVIEW"),
                }
                for callout_id in callouts_by_detail.get(detail_id, [])
            },
            "explicit_member_records": explicit_member_records,
            "detail_to_member_association_ids": [
                a["association_id"] for a in
                assoc_by_detail.get(detail_id, [])],
            "connection_integration_id": connections_by_detail.get(detail_id),
            "candidate_assembly_ids": (
                [assemblies_by_detail[detail_id]]
                if detail_id in assemblies_by_detail else []),
            "location_binding": {
                "assigned": False,
                "basis": "NO_EXPLICIT_PLAN_LOCATION_BINDING",
                "note": (
                    "The detail is a source object.  Its plan location is not "
                    "assigned unless a reviewer binds it with explicit "
                    "evidence."),
            },
            "engineering_approval": False,
        }
        result.append(item)
    return result


# ---------------------------------------------------------------------------
# Part B — member and assembly reconciliation
# ---------------------------------------------------------------------------


def _occurrence_summary(occurrence: Mapping[str, Any]) -> dict:
    grid = occurrence.get("grid_reference") or {}
    return {
        "member_occurrence_id": occurrence.get("member_occurrence_id"),
        "sheet": occurrence.get("sheet"),
        "page": occurrence.get("page"),
        "revision": occurrence.get("revision"),
        "mark": occurrence.get("mark"),
        "geometry_status": (occurrence.get("geometry") or {}).get("status"),
        "grid_vertical_span": (grid.get("vertical") or {}).get("span"),
        "grid_horizontal_span": (grid.get("horizontal") or {}).get("span"),
        "nearest_vertical": (grid.get("vertical") or {}).get("nearest"),
        "nearest_horizontal": (grid.get("horizontal") or {}).get("nearest"),
        "grid_complete": grid.get("complete"),
    }


def build_relationships(
        model24: Mapping[str, Any],
        details26: list[Mapping[str, Any]],
        connections: list[Mapping[str, Any]],
        member_records: list[Mapping[str, Any]],
        reviews25: Mapping[str, Mapping[str, Any]],
) -> dict:
    occurrences = model24.get("member_occurrences") or []
    by_mark: dict[str, list[Mapping[str, Any]]] = {}
    for occurrence in occurrences:
        by_mark.setdefault(occurrence.get("mark"), []).append(occurrence)
    record_by_mark = {}
    for record in member_records:
        mark = (record.get("mark") or {}).get("value")
        if mark:
            record_by_mark.setdefault(mark, record)

    relationships: list[dict] = []

    # 1. Same-mark occurrence groups.  Repeated marks never prove identity.
    for index, group in enumerate(
            model24.get("multi_sheet_reconciliation") or [], start=1):
        mark = group.get("mark")
        occs = by_mark.get(mark, [])
        summaries = [_occurrence_summary(o) for o in occs]
        sheets = sorted({o.get("sheet") for o in occs})
        verticals = sorted({s["nearest_vertical"] for s in summaries
                            if s.get("nearest_vertical")})
        same_sheet = len(sheets) == 1
        candidate = []
        indicators = []
        if len(occs) <= 1:
            indicators.append({
                "kind": "SINGLE_OCCURRENCE",
                "text": "Only one measured plan occurrence carries this mark.",
            })
        else:
            candidate = ["SAME_PHYSICAL_MEMBER",
                         "SEPARATE_MEMBERS_SAME_MARK"]
            indicators.append({
                "kind": "REPEATED_MARK",
                "text": (
                    f"Mark {mark} appears on {len(occs)} measured plan "
                    f"occurrence(s). A repeated mark is not proof of one "
                    "physical member."),
            })
            if same_sheet and len(verticals) > 1:
                indicators.append({
                    "kind": "DIFFERENT_GRID_COLUMNS_SAME_SHEET",
                    "text": (
                        "Occurrences on one sheet sit on different measured "
                        "grid columns; this is an indicator, not proof, that "
                        "they are separate members."),
                })
            if len(sheets) > 1:
                indicators.append({
                    "kind": "MULTIPLE_SHEETS",
                    "text": (
                        "The same mark appears on more than one plan sheet; "
                        "the occurrences may be repeated representations or "
                        "separate members at different locations/levels."),
                })
            if same_sheet and len(verticals) == 1 and verticals:
                indicators.append({
                    "kind": "SAME_GRID_COLUMN_CANDIDATE",
                    "text": (
                        "All occurrences share one measured grid column; "
                        "this is a candidate relationship only."),
                })
        review = reviews25.get(mark) or {}
        item = {
            "relation_id": f"REL-MARK-{index:03d}",
            "relationship_class": "UNRESOLVED",
            "proposed_relationship": "UNRESOLVED",
            "subject_type": "MARK",
            "subject_id": mark,
            "member_record_ids": (
                [record_by_mark[mark]["member_record_id"]]
                if mark in record_by_mark else []),
            "occurrence_ids": [o.get("member_occurrence_id") for o in occs],
            "occurrences": summaries,
            "candidate_relationships": candidate,
            "machine_indicator": group.get("status"),
            "evidence_for": indicators,
            "evidence_against": [
                {
                    "kind": "NO_OCCURRENCE_LEVEL_IDENTITY_EVIDENCE",
                    "text": (
                        "No leader, unique occurrence identifier, level "
                        "statement or reviewer decision binds these "
                        "occurrences to one physical member or proves they "
                        "are separate."),
                },
                {
                    "kind": "NO_MEMBER_LEVEL_ELEVATION_BINDING",
                    "text": (
                        "Level reference text is preserved on the plans, but "
                        "no elevation is bound to any member occurrence."),
                },
            ],
            "same_physical_member_established": False,
            "separate_members_established": False,
            "same_assembly_established": False,
            "confirmed": False,
            "status": "MACHINE_PROPOSAL",
            "review_status": "PENDING_REVIEW",
            "review_history": [],
            "review_decision": None,
            "reviewed_value": None,
            "m1_25_review_reference": {
                "target_type": "MULTI_SHEET_RELATIONSHIP",
                "target_id": mark,
                "review_status": review.get(
                    "review_status", "MISSING_M1_25_REVIEW"),
                "confirmed": False,
                "source": "M1.25",
            },
            "unresolved": _deep(group.get("unresolved") or []),
        }
        if not item["unresolved"]:
            item["unresolved"] = [
                "whether these occurrences are the same physical member"]
        relationships.append(item)

    # 2. Details that explicitly name more than one member mark.
    connection_by_detail = {c["detail_id"]: c for c in connections}
    assembly_index = 0
    for detail in details26:
        marks = [value for value in _value_of(
            detail.get("engineering_fields") or {}, "marks") if value]
        distinct = sorted(set(marks))
        if len(distinct) < 2:
            continue
        assembly_index += 1
        detail_id = detail.get("detail_id")
        member_record_ids = [
            record_by_mark[m]["member_record_id"]
            for m in distinct if m in record_by_mark]
        occ_ids = sorted({
            o.get("member_occurrence_id")
            for m in distinct for o in by_mark.get(m, [])})
        item = {
            "relation_id": f"REL-ASM-{assembly_index:03d}",
            "relationship_class": "SAME_ASSEMBLY",
            "proposed_relationship": "SAME_ASSEMBLY",
            "subject_type": "CONNECTION_DETAIL",
            "subject_id": detail_id,
            "member_marks": distinct,
            "member_record_ids": member_record_ids,
            "occurrence_ids": occ_ids,
            "assembly_candidate_id": f"ASM-{assembly_index:03d}",
            "connection_integration_id": (
                connection_by_detail.get(detail_id) or {}).get(
                    "integration_id"),
            "evidence_for": [{
                "kind": "EXPLICIT_MULTIPLE_MARKS_IN_DETAIL",
                "detail_id": detail_id,
                "text": (
                    f"Detail {detail_id} explicitly names member marks "
                    f"{', '.join(distinct)}."),
                "source": detail.get("crop_file"),
            }],
            "evidence_against": [{
                "kind": "OCCURRENCE_BINDING_UNRESOLVED",
                "text": (
                    "The detail does not identify which plan occurrence of "
                    "each mark participates, and no reviewer decision binds "
                    "them."),
            }],
            "same_physical_member_established": False,
            "separate_members_established": False,
            "same_assembly_established": False,
            "occurrence_binding_status": "UNRESOLVED",
            "confirmed": False,
            "status": "MACHINE_PROPOSAL",
            "review_status": "PENDING_REVIEW",
            "review_history": [],
            "review_decision": None,
            "reviewed_value": None,
            "m1_25_review_reference": None,
            "m1_26_review_reference": {
                "target_type": "DETAIL_INTERPRETATION",
                "target_id": detail_id,
                "review_status": "PENDING_REVIEW",
                "confirmed": False,
                "source": "M1.26",
            },
            "unresolved": [
                "which occurrence of each named mark participates",
                "whether the detail represents one assembly or a typical "
                "detail used at several locations",
            ],
        }
        relationships.append(item)

    # 3. Details with multiple sections but fewer than two explicit marks.
    section_index = 0
    for detail in details26:
        marks = [value for value in _value_of(
            detail.get("engineering_fields") or {}, "marks") if value]
        sections = [value for value in _value_of(
            detail.get("engineering_fields") or {}, "sections") if value]
        if len(set(sections)) < 2:
            continue
        if len(set(marks)) >= 2:
            continue
        section_index += 1
        detail_id = detail.get("detail_id")
        item = {
            "relation_id": f"REL-SECTION-{section_index:03d}",
            "relationship_class": "UNRESOLVED",
            "proposed_relationship": "UNRESOLVED",
            "subject_type": "CONNECTION_DETAIL",
            "subject_id": detail_id,
            "member_marks": sorted(set(marks)),
            "sections_named": sorted(set(sections)),
            "candidate_relationships": ["SAME_ASSEMBLY"],
            "evidence_for": [{
                "kind": "MULTIPLE_SECTIONS_IN_DETAIL",
                "detail_id": detail_id,
                "text": (
                    "The detail names more than one section, but fewer than "
                    "two explicit member marks; section appearance alone "
                    "does not identify a member."),
            }],
            "evidence_against": [{
                "kind": "SECTION_MATCH_IS_NOT_MARK_BINDING",
                "text": (
                    "A section designation may recur across many marks.  No "
                    "occurrence or assembly is promoted from section match."),
            }],
            "association_ids": (
                detail.get("integration") or {}
            ).get("detail_to_member_association_ids") or [],
            "same_physical_member_established": False,
            "separate_members_established": False,
            "same_assembly_established": False,
            "connection_integration_id": (
                connection_by_detail.get(detail_id) or {}).get(
                    "integration_id"),
            "confirmed": False,
            "status": "UNRESOLVED",
            "review_status": "PENDING_REVIEW",
            "review_history": [],
            "review_decision": None,
            "reviewed_value": None,
            "m1_25_review_reference": None,
            "m1_26_review_reference": {
                "target_type": "DETAIL_INTERPRETATION",
                "target_id": detail_id,
                "review_status": "PENDING_REVIEW",
                "confirmed": False,
                "source": "M1.26",
            },
            "unresolved": [
                "which members, if any, the unnamed sections belong to",
                "whether the sections participate in one assembly",
            ],
        }
        relationships.append(item)

    # 4. Geometric intersections: merely intersect, never connections.
    for intersection in model24.get("member_intersections") or []:
        item = {
            "relation_id": f"REL-INT-{intersection.get('intersection_id')}",
            "relationship_class": "GEOMETRIC_INTERSECTION_ONLY",
            "proposed_relationship": "GEOMETRIC_INTERSECTION_ONLY",
            "subject_type": "MEMBER_INTERSECTION",
            "subject_id": intersection.get("intersection_id"),
            "member_marks": _deep(intersection.get("member_marks") or []),
            "occurrence_ids": _deep(
                intersection.get("member_occurrence_ids") or []),
            "sheet": intersection.get("sheet"),
            "page": intersection.get("page"),
            "point_normalized": _deep(
                intersection.get("point_normalized")),
            "angle_between_deg": intersection.get("angle_between_deg"),
            "evidence_for": [{
                "kind": "MEASURED_LINE_CROSSING",
                "text": (
                    "Two measured member lines cross.  This is geometry, not "
                    "an explicit member-to-member connection."),
                "source": "M1.24",
            }],
            "evidence_against": _deep(
                intersection.get("missing_information") or []),
            "same_physical_member_established": False,
            "separate_members_established": False,
            "same_assembly_established": False,
            "connection_established": False,
            "connection_promoted": False,
            "assembly_promoted": False,
            "confirmed": False,
            "status": "OBSERVED_GEOMETRY_NOT_CONNECTION",
            "review_status": "PENDING_REVIEW",
            "review_history": [],
            "review_decision": None,
            "reviewed_value": None,
            "m1_25_review_reference": {
                "target_type": "CONNECTION_INTERFACE",
                "target_id": intersection.get("intersection_id"),
                "review_status": "SEE_CONNECTION_INTERFACE_INDEX",
                "confirmed": False,
                "source": "M1.25",
            },
            "unresolved": [
                "whether any explicit connection detail applies at this "
                "location"],
        }
        relationships.append(item)

    summary = {
        "total": len(relationships),
        "by_class": {
            cls: sum(1 for r in relationships
                     if r["relationship_class"] == cls)
            for cls in RELATIONSHIP_CLASSES},
        "same_physical_member_established": 0,
        "separate_members_same_mark_established": 0,
        "same_assembly_candidates": sum(
            1 for r in relationships
            if r["relationship_class"] == "SAME_ASSEMBLY"),
        "same_assembly_established": 0,
        "geometric_intersection_only": sum(
            1 for r in relationships
            if r["relationship_class"] == "GEOMETRIC_INTERSECTION_ONLY"),
        "unresolved": sum(
            1 for r in relationships
            if r["relationship_class"] == "UNRESOLVED"),
        "confirmed": 0,
        "proximity_promotions": 0,
    }
    return {
        "schema": "steelspec-member-assembly-reconciliation-1",
        "version": VERSION,
        "vocabulary": list(RELATIONSHIP_CLASSES),
        "relationships": relationships,
        "summary": summary,
        "statement": (
            "Repeated marks are not proof of physical identity.  Geometric "
            "intersection is not a connection.  Section match is not mark "
            "binding.  Only an explicit source statement supports an assembly "
            "candidate, and even then the candidate remains a machine "
            "proposal until a reviewer decides it."),
    }


def build_candidate_assemblies(
        details26: list[Mapping[str, Any]],
        relationships: Mapping[str, Any],
        connections: list[Mapping[str, Any]],
        member_records: list[Mapping[str, Any]],
        model24: Mapping[str, Any],
) -> list[dict]:
    by_detail: dict[str, list[dict]] = {}
    for relationship in relationships.get("relationships") or []:
        if relationship.get("subject_type") != "CONNECTION_DETAIL":
            continue
        by_detail.setdefault(relationship["subject_id"], []).append(
            relationship)
    occurrences = model24.get("member_occurrences") or []
    by_mark: dict[str, list[Mapping[str, Any]]] = {}
    for occurrence in occurrences:
        by_mark.setdefault(occurrence.get("mark"), []).append(occurrence)
    record_by_mark = {}
    for record in member_records:
        mark = (record.get("mark") or {}).get("value")
        if mark:
            record_by_mark.setdefault(mark, record)
    connection_by_detail = {c["detail_id"]: c for c in connections}
    result = []
    explicit_counter = 0
    unresolved_counter = 0
    for detail in details26:
        detail_id = detail.get("detail_id")
        relations = by_detail.get(detail_id) or []
        if not relations:
            continue
        relation = relations[0]
        marks = sorted(set(relation.get("member_marks") or []))
        explicit = relation["relationship_class"] == "SAME_ASSEMBLY"
        if explicit:
            explicit_counter += 1
            assembly_id = relation.get("assembly_candidate_id") or \
                f"ASM-{explicit_counter:03d}"
        else:
            unresolved_counter += 1
            assembly_id = f"ASM-U-{unresolved_counter:03d}"
        occurrence_candidates = []
        for mark in marks:
            for occurrence in by_mark.get(mark, []):
                occurrence_candidates.append({
                    "member_occurrence_id":
                        occurrence.get("member_occurrence_id"),
                    "mark": mark,
                    "sheet": occurrence.get("sheet"),
                    "page": occurrence.get("page"),
                    "geometry_status": (
                        occurrence.get("geometry") or {}).get("status"),
                    "binding_status": "UNRESOLVED",
                    "basis": "MARK_NAME_IN_DETAIL_ONLY",
                })
        result.append({
            "assembly_id": assembly_id,
            "assembly_kind": (
                "CONNECTION_DETAIL_MARK_GROUP" if explicit
                else "CONNECTION_DETAIL_SECTION_GROUP"),
            "detail_id": detail_id,
            "connection_integration_id": (
                connection_by_detail.get(detail_id) or {}).get(
                    "integration_id"),
            "member_marks": marks,
            "sections_named": _value_of(
                detail.get("engineering_fields") or {}, "sections"),
            "member_record_ids": sorted({
                record_by_mark[m]["member_record_id"]
                for m in marks if m in record_by_mark}),
            "occurrence_candidates": occurrence_candidates,
            "occurrence_binding_status": "UNRESOLVED",
            "basis": relation["evidence_for"][0]["kind"],
            "evidence_for": _deep(relation.get("evidence_for") or []),
            "evidence_against": _deep(relation.get("evidence_against") or []),
            "confidence": "MODERATE" if explicit else "LOW",
            "assembly_status": (
                "MACHINE_PROPOSAL" if explicit else "UNRESOLVED"),
            "assembly_established": False,
            "confirmed": False,
            "review_status": "PENDING_REVIEW",
            "review_history": [],
            "review_decision": None,
            "reviewed_value": None,
            "unresolved": _deep(relation.get("unresolved") or []),
            "note": (
                "Assembly membership is proposed from the detail's explicit "
                "mark text only.  No plan occurrence is bound and no "
                "reviewer decision exists." if explicit else
                "Assembly membership is unresolved; section match alone does "
                "not identify a member."),
        })
    return result


# ---------------------------------------------------------------------------
# Part C — connection integration
# ---------------------------------------------------------------------------


def _association_confidence(associations: list[Mapping[str, Any]]) -> str:
    statuses = {a.get("status") for a in associations}
    if "MARK_LEVEL_SUPPORTED" in statuses:
        return "MODERATE"
    if statuses & {"CANDIDATE_MARK_LEVEL", "SECTION_MATCH_ONLY"}:
        return "LOW"
    if "PROXIMITY_ONLY_NO_BINDING" in statuses:
        return "VERY_LOW"
    return "UNRESOLVED"


def build_connection_integrations(
        model26: Mapping[str, Any],
        model24: Mapping[str, Any],
        details26: list[Mapping[str, Any]],
        associations: list[Mapping[str, Any]],
        occurrences: list[Mapping[str, Any]],
        assemblies: list[Mapping[str, Any]],
        member_records: list[Mapping[str, Any]],
) -> list[dict]:
    detail_by_id = {d["detail_id"]: d for d in details26}
    assoc_by_detail: dict[str, list[Mapping[str, Any]]] = {}
    for association in associations:
        if association.get("detail_id"):
            assoc_by_detail.setdefault(
                association["detail_id"], []).append(association)
    by_mark: dict[str, list[Mapping[str, Any]]] = {}
    for occurrence in occurrences:
        by_mark.setdefault(occurrence.get("mark"), []).append(occurrence)
    record_by_mark = {
        (record.get("mark") or {}).get("value"): record
        for record in member_records
        if (record.get("mark") or {}).get("value")}
    assembly_by_detail: dict[str, list[str]] = {}
    for assembly in assemblies:
        assembly_by_detail.setdefault(
            assembly.get("detail_id"), []).append(assembly["assembly_id"])
    known_numbers: dict[str, set[int]] = {}
    for detail in details26:
        known_numbers.setdefault(detail.get("drawing_sheet"), set()).add(
            detail.get("detail_number"))
    callout_by_id = {
        c["detail_callout_id"]: c
        for c in model24.get("detail_callouts") or []}
    interfaces = model24.get("connection_interfaces") or []

    result = []
    for index, connection in enumerate(
            model26.get("connections") or [], start=1):
        item = _deep(connection)
        detail_id = item.get("detail_id")
        detail = detail_by_id.get(detail_id, {})
        detail_assocs = assoc_by_detail.get(detail_id, [])
        marks = [m for m in item.get("member_marks_named") or [] if m]
        occurrence_candidates = []
        for mark in marks:
            for occurrence in by_mark.get(mark, []):
                occurrence_candidates.append({
                    "member_occurrence_id":
                        occurrence.get("member_occurrence_id"),
                    "mark": mark,
                    "sheet": occurrence.get("sheet"),
                    "page": occurrence.get("page"),
                    "geometry_status": (
                        occurrence.get("geometry") or {}).get("status"),
                    "binding_status": "UNRESOLVED",
                    "basis": "MARK_NAME_IN_DETAIL_ONLY",
                    "note": (
                        "The mark is named in the detail; no occurrence "
                        "identifier or leader binds it."),
                })

        # Interface locations are proximity candidates only.
        interface_candidates = []
        for interface in interfaces:
            for reference in interface.get("detail_references") or []:
                callout = callout_by_id.get(reference.get("detail_callout_id"))
                if not callout:
                    continue
                resolved = _resolve_detail_reference(
                    callout.get("reference"), detail_by_id, known_numbers)
                if resolved.get("detail_id") == detail_id:
                    interface_candidates.append({
                        "interface_id": interface.get("interface_id"),
                        "sheet": interface.get("sheet"),
                        "page": interface.get("page"),
                        "location_normalized": _deep(
                            interface.get("location_normalized")),
                        "basis": "PROXIMITY_ONLY",
                        "promoted": False,
                        "note": (
                            "A nearby callout is not a location binding."),
                    })

        fields = detail.get("engineering_fields") or {}
        component_groups = (
            "plates", "cleats", "end_plates", "gussets", "stiffeners")
        observed_components = []
        for group in component_groups:
            for entry in fields.get(group) or []:
                observed_components.append({
                    "group": group,
                    "value": entry.get("value"),
                    "status": entry.get("status"),
                    "note": entry.get("note"),
                    "evidence": _deep(entry.get("evidence") or []),
                })
        fastener_groups = (
            "bolts", "welds", "anchors", "screws", "studs", "bars")
        explicit_fasteners = []
        for group in fastener_groups:
            for entry in fields.get(group) or []:
                explicit_fasteners.append({
                    "group": group,
                    "value": entry.get("value"),
                    "status": entry.get("status"),
                    "note": entry.get("note"),
                    "evidence": _deep(entry.get("evidence") or []),
                })
        other_observed = []
        for group in ("straps", "washers"):
            for entry in fields.get(group) or []:
                other_observed.append({
                    "group": group,
                    "value": entry.get("value"),
                    "status": entry.get("status"),
                    "note": entry.get("note"),
                    "evidence": _deep(entry.get("evidence") or []),
                })

        gap_ids = list(item.get("gap_register_ids") or [])
        gap_record = next(
            (g for g in model26.get(
                "fabrication_information_gap_register") or []
             if g.get("gap_id") in gap_ids), None)
        unresolved = []
        if marks:
            unresolved.append(
                "which member occurrence of each named mark participates")
        else:
            unresolved.append(
                "which structural member(s), if any, this connection detail "
                "applies to")
        unresolved.append(
            "where this connection is located on the structural plans")
        if not item.get("sections_named"):
            unresolved.append(
                "the member section is not stated in this detail")
        unresolved.append("material grade is not stated in the source")
        unresolved.append("hole diameter is not stated in the source")
        if gap_record:
            for category in (
                    "INFORMATION_REQUIRING_INTERPRETATION",
                    "INFORMATION_MISSING_FROM_SOURCE",
                    "INFORMATION_REQUIRING_ENGINEERING_CLARIFICATION"):
                for entry in (gap_record.get("categories") or {}).get(
                        category, []):
                    unresolved.append(f"{category}: {entry}")
        if detail_id == "S401-D33":
            unresolved.append(
                "detail 33 requires any splice to the bracing portal beam to "
                "be agreed with the engineer before fabrication")
        if detail_id == "S401-D26":
            unresolved.append(
                "detail 26 says REFER TABLE FOR BOLT SIZES; the table was "
                "not located or read")

        item["integration_id"] = f"CI-{index:03d}"
        item["referenced_structural_detail"] = {
            "detail_id": detail_id,
            "detail_number": detail.get("detail_number"),
            "drawing_sheet": detail.get("drawing_sheet"),
            "drawing_revision": detail.get("drawing_revision"),
            "page": detail.get("page"),
            "scale_text": detail.get("scale_text"),
            "title_text": detail.get("title_text"),
            "source_region_normalized_top_origin": _deep(
                detail.get("source_region_normalized_top_origin")),
            "crop_file": detail.get("crop_file"),
            "crop_sha256": detail.get("crop_sha256"),
            "available_in_evidence_set": bool(detail),
        }
        item["detail_level_geometry"] = {
            "observed_geometry": _deep(
                detail.get("observed_geometry") or {}),
            "view_relationship": _deep(
                detail.get("view_relationship") or {}),
        }
        item["participating_member_marks"] = marks
        item["participating_member_occurrences"] = occurrence_candidates
        section_candidates = []
        for association in detail_assocs:
            mark = association.get("proposed_member_mark")
            if association.get("status") not in (
                    "CANDIDATE_MARK_LEVEL", "SECTION_MATCH_ONLY"):
                continue
            if not mark or mark in marks:
                continue
            record = record_by_mark.get(mark)
            section_candidates.append({
                "association_id": association.get("association_id"),
                "mark": mark,
                "status": association.get("status"),
                "basis": association.get("basis"),
                "binding_level": "SECTION_MATCH_ONLY",
                "member_record_exists": bool(record),
                "member_record_id": (
                    record.get("member_record_id") if record else None),
                "confirmed": False,
            })
        for candidate in section_candidates:
            if not candidate["member_record_exists"]:
                unresolved.append(
                    f"association {candidate['association_id']} proposes "
                    f"mark {candidate['mark']}, which is not present in the "
                    "M1.23 member schedule")
        item["section_level_candidate_member_records"] = section_candidates
        item["participating_sections"] = _deep(
            item.get("sections_named") or [])
        item["observed_plates_and_components"] = observed_components
        item["explicit_bolt_and_weld_information"] = explicit_fasteners
        item["other_observed_connection_items"] = other_observed
        item["dimensions_and_material_information"] = {
            "dimensions": _deep(_value_of(fields, "dimensions")),
            "dimension_items": _deep(fields.get("dimensions") or []),
            "material_grade": _deep(
                detail.get("material_grade") or {}),
            "hole_diameter": _deep(
                detail.get("hole_diameter") or {}),
            "general_notes": _deep(
                detail.get(
                    "explicit_general_notes_vs_connection_requirement") or {}),
        }
        item["source_provenance"] = {
            "milestone": "M1.26",
            "model_file": str(M1_26_PATH),
            "model_sha256": EXPECTED_INPUTS["m1_26"]["sha256"],
            "model_fingerprint": EXPECTED_INPUTS["m1_26"]["fingerprint"],
            "detail_id": detail_id,
            "detail_register_sha256": detail.get("crop_sha256"),
            "m1_24_callout_ids": _deep(
                detail.get("referenced_by_m1_24_callouts") or []),
            "m1_26_additional_callout_ids": _deep(
                detail.get("referenced_by_m1_26_additional_callouts") or []),
        }
        item["association_evidence"] = {
            "association_ids": [a.get("association_id")
                                for a in detail_assocs],
            "associations": [_compact_association(a) for a in detail_assocs],
            "association_confidence": _association_confidence(detail_assocs),
            "proximity_only_association_ids": [
                a.get("association_id") for a in detail_assocs
                if a.get("status") == "PROXIMITY_ONLY_NO_BINDING"],
            "proximity_promoted": False,
        }
        item["structural_location"] = {
            "assigned": False,
            "basis": "NO_EXPLICIT_PLAN_LOCATION_BINDING",
            "candidate_interfaces": interface_candidates,
            "note": (
                "A connection detail may be represented without a structural "
                "location.  Nearby plan markings are proximity only and are "
                "not promoted."),
        }
        item["candidate_assembly_ids"] = assembly_by_detail.get(
            detail_id, [])
        item["unresolved_questions"] = unresolved
        item["gap_register_ids"] = gap_ids
        item["connection_status"] = "DETAIL_LEVEL_OBSERVED_UNASSIGNED"
        item["connection_confirmed"] = False
        item["confirmed"] = False
        item["review_status"] = "PENDING_REVIEW"
        item["review_history"] = []
        item["review_decision"] = None
        item["reviewed_value"] = None
        item["review_reference"] = {
            "target_type": "CONNECTION_INTEGRATION",
            "target_id": item["integration_id"],
            "m1_26_review_reference": {
                "target_type": "DETAIL_INTERPRETATION",
                "target_id": detail_id,
                "review_status": "PENDING_REVIEW",
                "source": "M1.26",
            },
            "review_status": "PENDING_REVIEW",
            "confirmed": False,
        }
        item["engineering_approval"] = False
        result.append(item)
    return result


def build_connection_interfaces(
        model24: Mapping[str, Any],
        details26: Mapping[str, Mapping[str, Any]],
        connections: list[Mapping[str, Any]],
        reviews25: Mapping[str, Mapping[str, Any]],
) -> list[dict]:
    detail_by_id = details26
    known_numbers: dict[str, set[int]] = {}
    for detail in details26.values():
        known_numbers.setdefault(detail.get("drawing_sheet"), set()).add(
            detail.get("detail_number"))
    connection_by_detail = {c["detail_id"]: c for c in connections}
    callout_by_id = {
        c["detail_callout_id"]: c
        for c in model24.get("detail_callouts") or []}
    result = []
    for interface in model24.get("connection_interfaces") or []:
        item = _deep(interface)
        candidates = []
        for reference in item.get("detail_references") or []:
            callout = callout_by_id.get(reference.get("detail_callout_id"))
            resolved_detail_id = None
            if callout:
                resolved = _resolve_detail_reference(
                    callout.get("reference"), detail_by_id, known_numbers)
                if resolved.get("available_in_evidence_set"):
                    resolved_detail_id = resolved["detail_id"]
            connection = connection_by_detail.get(resolved_detail_id)
            candidates.append({
                "detail_callout_id": reference.get("detail_callout_id"),
                "reference": reference.get("reference"),
                "association_basis": reference.get("association_basis"),
                "detail_id": resolved_detail_id,
                "connection_integration_id": (
                    connection or {}).get("integration_id"),
                "promoted": False,
            })
        review = reviews25.get(interface.get("interface_id")) or {}
        item["integration"] = {
            "candidate_connection_details": candidates,
            "candidate_connection_integration_ids": sorted({
                c["connection_integration_id"] for c in candidates
                if c.get("connection_integration_id")}),
            "connection_promoted": False,
            "assembly_promoted": False,
            "m1_25_review_reference": {
                "target_type": "CONNECTION_INTERFACE",
                "target_id": interface.get("interface_id"),
                "review_status": review.get(
                    "review_status", "MISSING_M1_25_REVIEW"),
                "confirmed": False,
                "source": "M1.25",
            },
            "note": (
                "The interface is a measured line crossing.  Nearby detail "
                "callouts are proximity evidence only and are not a "
                "connection."),
        }
        result.append(item)
    return result


# ---------------------------------------------------------------------------
# Part D — candidate fabrication components and gaps
# ---------------------------------------------------------------------------


def _property(value: Any, status: str, evidence: list[dict],
              note: str | None = None) -> dict:
    return {
        "value": value,
        "status": status,
        "evidence": evidence,
        "note": note,
    }


def build_components(
        member_records: list[Mapping[str, Any]],
        details26: list[Mapping[str, Any]],
        connections: list[Mapping[str, Any]],
        source_field_gaps: Mapping[str, list[Mapping[str, Any]]],
) -> list[dict]:
    components: list[dict] = []
    connection_by_detail = {c["detail_id"]: c for c in connections}
    for record in member_records:
        row_id = record["consolidated_row_id"]
        mark = (record.get("mark") or {}).get("value")
        section = record.get("section") or {}
        component_id = f"FC-M-{row_id}"
        absence = [
            _absence(
                "ABSENCE_IN_SCHEDULE",
                "The M1.23 member schedule does not state this property."),
        ]
        properties = {
            "section_designation": _property(
                section.get("value"),
                section.get("status") or "NOT_OBSERVED",
                _deep(record.get("source_field_evidence", {}).get(
                    "section") or []),
                "Schedule designation only; no cut dimension is derived."),
            "quantity": _property(
                None, "NOT_STATED", absence,
                "No quantity is stated; occurrence count is not a quantity."),
            "length_mm": _property(
                None, "NOT_STATED", absence,
                "No physical length is stated."),
            "cut_length_mm": _property(
                None, "NOT_STATED", absence,
                "No cut length is stated."),
            "material_grade": _property(
                None, "NOT_STATED", absence,
                "No material grade is stated."),
            "mass_kg": _property(
                None, "NOT_STATED", absence,
                "No mass is stated."),
            "hole_locations": _property(
                None, "NOT_STATED", absence,
                "No hole location or diameter is stated for this member."),
            "weld_requirements": _property(
                None, "NOT_STATED", absence,
                "No member-specific weld requirement is stated."),
            "surface_treatment": _property(
                None, "NOT_STATED", absence,
                "No surface treatment is stated."),
            "primary_secondary_role": _property(
                None, "NOT_STATED", absence,
                "The schedule panel kind is a layout fact, not a structural "
                "hierarchy statement."),
            "connection_assignment": _property(
                None, "NOT_STATED", absence,
                "No connection is assigned to this member record."),
        }
        missing = [name for name, _, _ in MEMBER_COMPONENT_PROPERTIES
                   if properties[name]["value"] is None]
        gap_ids = [f"GAP-M-{row_id}.{name}" for name in missing]
        components.append({
            "component_id": component_id,
            "component_class": "STRUCTURAL_MEMBER",
            "component_scope": "SCHEDULE_RECORD",
            "member_record_id": record["member_record_id"],
            "detail_id": None,
            "mark": mark,
            "schedule_panel_kind": record.get("panel_kind"),
            "candidate_role": {
                "value": record.get("panel_kind"),
                "status": "OBSERVED_AS_SCHEDULE_PANEL_KIND",
                "note": (
                    "COLUMN/BEAM is the schedule panel layout, not a "
                    "primary/secondary engineering classification."),
            },
            "occurrence_count_observed": record.get(
                "occurrence_count_observed", 0),
            "occurrence_count_is_quantity": False,
            "designation_text": section.get("value"),
            "properties": properties,
            "missing_properties": missing,
            "gap_ids": gap_ids,
            "source_evidence": {
                "milestone": "M1.23",
                "consolidated_row_id": row_id,
                "source_row_ids": _deep(record.get("source_row_ids") or []),
                "source_sheets": _deep(record.get("source_sheets") or []),
                "source_field_evidence": _deep(
                    record.get("source_field_evidence") or {}),
            },
            "status": "MACHINE_PROPOSAL",
            "review_status": "PENDING_REVIEW",
            "review_history": [],
            "review_decision": None,
            "reviewed_value": None,
            "confirmed": False,
            "fabrication_ready": False,
            "engineering_approval": False,
            "note": (
                "A candidate fabrication component at schedule-record level. "
                "It is not a physical piece and no property is inferred."),
        })

    for detail in details26:
        detail_id = detail.get("detail_id")
        connection = connection_by_detail.get(detail_id)
        fields = detail.get("engineering_fields") or {}
        for group, component_class in (
                ("plates", "PLATE"),
                ("cleats", "CLEAT"),
                ("end_plates", "END_PLATE"),
                ("gussets", "GUSSET"),
                ("stiffeners", "STIFFENER"),
                ("anchors", "OTHER_CONNECTION_COMPONENT"),
                ("screws", "OTHER_CONNECTION_COMPONENT"),
                ("studs", "OTHER_CONNECTION_COMPONENT"),
                ("bars", "OTHER_CONNECTION_COMPONENT"),
                ("straps", "OTHER_CONNECTION_COMPONENT"),
                ("washers", "OTHER_CONNECTION_COMPONENT")):
            for index, entry in enumerate(fields.get(group) or [], start=1):
                if entry.get("value") in (None, "", []):
                    continue
                component_id = (
                    f"FC-{detail_id}-{group.upper()}-{index:02d}")
                value = entry.get("value")
                mm_tokens = _explicit_mm_tokens(value)
                thickness_text = _explicit_thickness_text(value)
                evidence = _deep(entry.get("evidence") or [])
                source_gap_ids = _deep(
                    (connection or {}).get("gap_register_ids") or [])
                properties = {
                    "designation_text": _property(
                        value, entry.get("status") or "OBSERVED",
                        evidence,
                        "Verbatim source designation; not interpreted."),
                    "quantity": _property(
                        None, "NOT_STATED", evidence,
                        "No component quantity is stated."),
                    "outline_or_cut_geometry": _property(
                        None, "NOT_STATED", evidence,
                        "No component outline or cut geometry is stated."),
                    "explicit_thickness": _property(
                        thickness_text,
                        "OBSERVED_TEXT" if thickness_text else "NOT_STATED",
                        evidence,
                        ("Verbatim thickness token only; no dimensional "
                         "interpretation." if thickness_text else
                         "No explicit thickness token is stated.")),
                    "material_grade": _property(
                        None, "NOT_STATED", evidence,
                        "No material grade is stated."),
                    "hole_diameter": _property(
                        None, "NOT_STATED", evidence,
                        "No hole diameter is stated."),
                    "hole_locations": _property(
                        None, "NOT_STATED", evidence,
                        "No hole locations or edge distances are stated."),
                    "weld_requirement": _property(
                        None, "NOT_STATED", evidence,
                        "The detail may state welds, but no weld requirement "
                        "is assigned to this component."),
                    "component_identity": _property(
                        None,
                        ("AMBIGUOUS" if entry.get("status") == "AMBIGUOUS"
                         else "NOT_SEPARATELY_STATED"),
                        evidence,
                        "The component is identified by its detail and "
                        "verbatim text only; identical text in another detail "
                        "is not merged."),
                }
                missing = []
                for name, _, _ in CONNECTION_COMPONENT_PROPERTIES:
                    if name == "explicit_thickness" and thickness_text:
                        continue
                    if name == "component_identity" and \
                            entry.get("status") != "AMBIGUOUS":
                        continue
                    missing.append(name)
                gap_ids = [
                    f"GAP-C-{detail_id}-{group.upper()}-{index:02d}.{name}"
                    for name in missing]
                components.append({
                    "component_id": component_id,
                    "component_class": component_class,
                    "component_scope": "DETAIL_COMPONENT",
                    "member_record_id": None,
                    "detail_id": detail_id,
                    "connection_integration_id": (
                        connection or {}).get("integration_id"),
                    "mark": None,
                    "field_group": group,
                    "field_status": entry.get("status"),
                    "field_note": entry.get("note"),
                    "designation_text": value,
                    "declared_properties": {
                        "explicit_mm_tokens_text": mm_tokens,
                        "dimension_text": value,
                        "note": (
                            "Text is preserved verbatim.  No length, width, "
                            "thickness or outline is derived."),
                    },
                    "properties": properties,
                    "missing_properties": missing,
                    "gap_ids": gap_ids,
                    "source_detail_gap_ids": source_gap_ids,
                    "source_evidence": {
                        "milestone": "M1.26",
                        "detail_id": detail_id,
                        "drawing_sheet": detail.get("drawing_sheet"),
                        "drawing_revision": detail.get("drawing_revision"),
                        "page": detail.get("page"),
                        "crop_file": detail.get("crop_file"),
                        "crop_sha256": detail.get("crop_sha256"),
                        "source_region_normalized_top_origin": _deep(
                            detail.get(
                                "source_region_normalized_top_origin")),
                        "field_evidence": evidence,
                    },
                    "status": "MACHINE_PROPOSAL",
                    "review_status": "PENDING_REVIEW",
                    "review_history": [],
                    "review_decision": None,
                    "reviewed_value": None,
                    "confirmed": False,
                    "fabrication_ready": False,
                    "engineering_approval": False,
                    "note": (
                        "A candidate connection component derived verbatim "
                        "from the source detail.  Its identity and all "
                        "fabrication properties require review."),
                })
    return components


def build_gap_register(
        components: list[Mapping[str, Any]],
        model26: Mapping[str, Any],
) -> dict:
    source_gaps = _deep(
        model26.get("fabrication_information_gap_register") or [])
    gaps: list[dict] = []
    for component in components:
        if component["component_scope"] == "SCHEDULE_RECORD":
            specs = MEMBER_COMPONENT_PROPERTIES
            origin = "M1.27_MEMBER_COMPONENT"
            subject_kind = "MEMBER_RECORD"
            source_gap_ids = []
            evidence = component["source_evidence"]
        else:
            specs = CONNECTION_COMPONENT_PROPERTIES
            origin = "M1.27_CONNECTION_COMPONENT"
            subject_kind = "CONNECTION_COMPONENT"
            source_gap_ids = _deep(
                component.get("source_detail_gap_ids") or [])
            evidence = component["source_evidence"]
        for name, required, blocking in specs:
            if name not in (component.get("missing_properties") or []):
                continue
            gap_id = f"GAP-{'M' if origin.endswith('MEMBER_COMPONENT') else 'C'}-" \
                     f"{component['component_id'].split('-', 2)[-1]}.{name}"
            # Use the component's precomputed id when available.
            candidate = next(
                (g for g in component.get("gap_ids") or []
                 if g.endswith("." + name)), None)
            if candidate:
                gap_id = candidate
            gaps.append({
                "gap_id": gap_id,
                "origin": origin,
                "subject_kind": subject_kind,
                "subject_id": component["component_id"],
                "member_record_id": component.get("member_record_id"),
                "detail_id": component.get("detail_id"),
                "property": name,
                "required_information": required,
                "why_missing": (
                    "The accepted M1.23–M1.26 evidence does not state this "
                    "property.  M1.27 does not infer it."),
                "evidence_of_absence": _deep(evidence),
                "source_detail_gap_ids": source_gap_ids,
                "blocking_fabrication": blocking,
                "review_status": "PENDING_REVIEW",
                "review_history": [],
                "review_decision": None,
                "confirmed": False,
                "status": "OPEN",
                "note": (
                    "An explicit information gap; not a value and not an "
                    "engineering decision."),
            })

    # Every source detail gap is retained unchanged.
    summary = {
        "source_m1_26_gap_count": len(source_gaps),
        "assembly_model_gap_count": len(gaps),
        "total": len(source_gaps) + len(gaps),
        "blocking_gap_count": sum(
            1 for g in gaps if g["blocking_fabrication"]),
        "by_origin": {
            "M1.26_DETAIL": len(source_gaps),
            "M1.27_MEMBER_COMPONENT": sum(
                1 for g in gaps
                if g["origin"] == "M1.27_MEMBER_COMPONENT"),
            "M1.27_CONNECTION_COMPONENT": sum(
                1 for g in gaps
                if g["origin"] == "M1.27_CONNECTION_COMPONENT"),
        },
        "by_property": {},
    }
    for gap in gaps:
        summary["by_property"][gap["property"]] = \
            summary["by_property"].get(gap["property"], 0) + 1
    return {
        "schema": "steelspec-fabrication-information-gap-register-1",
        "version": VERSION,
        "source_detail_gaps": source_gaps,
        "assembly_model_gaps": gaps,
        "summary": summary,
        "statement": (
            "Every missing fabrication property is an explicit gap.  No gap "
            "is filled by inference, and no gap is an engineering decision."),
    }


# ---------------------------------------------------------------------------
# Part E — review and approval status
# ---------------------------------------------------------------------------


def empty_ledger() -> dict:
    ledger = {
        "schema": DECISION_SCHEMA,
        "version": DECISION_VERSION,
        "ledger_id": "M1.27-UNREVIEWED",
        "created_at_utc": None,
        "reviewer": None,
        "status": "NO_HUMAN_DECISIONS_RECORDED",
        "decisions": [],
    }
    ledger["fingerprint"] = ledger_fingerprint(ledger)
    return ledger


def _status_counts(
        member_records: list[Mapping[str, Any]],
        details26: list[Mapping[str, Any]],
        relationships: Mapping[str, Any],
        assemblies: list[Mapping[str, Any]],
        connections: list[Mapping[str, Any]],
        components: list[Mapping[str, Any]],
        gaps: Mapping[str, Any],
        ledger: Mapping[str, Any],
        model24: Mapping[str, Any],
) -> dict:
    schedule_observed = sum(
        1 for record in member_records
        for key in ("mark", "section", "description")
        if (record.get(key) or {}).get("status") == "OBSERVED")
    detail_observed = 0
    for detail in details26:
        fields = detail.get("engineering_fields") or {}
        for group in DETAIL_FIELD_GROUPS:
            for entry in fields.get(group) or []:
                if entry.get("status") == "OBSERVED":
                    detail_observed += 1
        for name in ("material_grade", "hole_diameter"):
            if (detail.get(name) or {}).get("status") == "OBSERVED":
                detail_observed += 1
    geometry_measurements = sum(
        1 for o in model24.get("member_occurrences") or []
        if (o.get("geometry") or {}).get("status") == "CANDIDATE")
    decisions = ledger.get("decisions") or []
    reviewer_statuses = [DECISION_STATUS_MAP.get(
        d.get("decision"), "UNRESOLVED") for d in decisions]
    confirmed = sum(
        1 for d in decisions
        if d.get("decision") in ("CONFIRM", "CORRECT"))
    proposals = (
        len(relationships.get("relationships") or [])
        + len(assemblies) + len(connections) + len(components))
    observation_components = {
        "schedule_field_observations": schedule_observed,
        "detail_field_observations": detail_observed,
        "measured_occurrence_geometries": geometry_measurements,
        "grid_line_measurements": len(model24.get("grid_lines") or []),
        "detail_callout_readings": len(
            model24.get("detail_callouts") or []),
        "level_reference_readings": len(
            model24.get("level_references") or []),
        "connection_text_readings": len(
            model24.get("connection_text_observations") or []),
    }
    return {
        "MACHINE_OBSERVATION": {
            "count": sum(observation_components.values()),
            "components": observation_components,
            "note": "Source readings with provenance, not decisions.",
        },
        "MACHINE_PROPOSAL": {
            "count": proposals,
            "components": {
                "member_assembly_relationships": len(
                    relationships.get("relationships") or []),
                "candidate_assemblies": len(assemblies),
                "connection_integrations": len(connections),
                "fabrication_components": len(components),
            },
            "note": "Every proposal is PENDING_REVIEW.",
        },
        "REVIEWER_DECISION": {
            "count": len(decisions),
            "reviewers": sorted({
                d.get("reviewer") for d in decisions if d.get("reviewer")}),
            "statuses": reviewer_statuses,
            "note": "Only exported decision-ledger events count.",
        },
        "CONFIRMED_STRUCTURAL_INFORMATION": {
            "count": confirmed,
            "note": (
                "Reviewer-confirmed interpretations only.  This is not "
                "engineering approval."),
        },
        "ENGINEERING_APPROVAL": {
            "value": False,
            "note": (
                "Never inferred.  A reviewer accepting a drawing "
                "interpretation is not an engineer approving design or "
                "fabrication."),
        },
    }


def build_review_and_approval(
        ledger: Mapping[str, Any],
        identity: Mapping[str, Any],
        relationships: Mapping[str, Any],
        assemblies: list[Mapping[str, Any]],
        connections: list[Mapping[str, Any]],
        components: list[Mapping[str, Any]],
        gaps: Mapping[str, Any],
        member_records: list[Mapping[str, Any]],
        details26: list[Mapping[str, Any]],
        model24: Mapping[str, Any],
) -> dict:
    targets = []
    for relationship in relationships.get("relationships") or []:
        targets.append({
            "target_type": "MEMBER_ASSEMBLY_RELATIONSHIP",
            "target_id": relationship["relation_id"],
            "review_status": relationship.get("review_status"),
            "confirmed": relationship.get("confirmed", False),
        })
    for assembly in assemblies:
        targets.append({
            "target_type": "CANDIDATE_ASSEMBLY",
            "target_id": assembly["assembly_id"],
            "review_status": assembly.get("review_status"),
            "confirmed": assembly.get("confirmed", False),
        })
    for connection in connections:
        targets.append({
            "target_type": "CONNECTION_INTEGRATION",
            "target_id": connection["integration_id"],
            "review_status": connection.get("review_status"),
            "confirmed": connection.get("confirmed", False),
        })
    for component in components:
        targets.append({
            "target_type": "FABRICATION_COMPONENT",
            "target_id": component["component_id"],
            "review_status": component.get("review_status"),
            "confirmed": component.get("confirmed", False),
        })
    for gap in gaps.get("assembly_model_gaps") or []:
        targets.append({
            "target_type": "FABRICATION_GAP",
            "target_id": gap["gap_id"],
            "review_status": gap.get("review_status"),
            "confirmed": gap.get("confirmed", False),
        })
    return {
        "schema": "steelspec-structural-review-and-approval-1",
        "version": VERSION,
        "status_vocabulary": _deep(STATUS_VOCABULARY),
        "status_separation": _status_counts(
            member_records, details26, relationships, assemblies,
            connections, components, gaps, ledger, model24),
        "inputs": {
            "m1_25": {
                "review_ledger": _deep(
                    identity["m1_25"].get("review_ledger") or {}),
                "decision_count": 0,
                "review_status": "NO_HUMAN_DECISIONS_RECORDED",
            },
            "m1_26": {
                "review_ledger": _deep(
                    identity["m1_26"].get("review_ledger") or {}),
                "decision_count": 0,
                "review_status": "NO_HUMAN_DECISIONS_RECORDED",
            },
        },
        "m1_27_ledger": _deep(ledger),
        "review_session_id": ledger.get("ledger_id"),
        "decision_count": len(ledger.get("decisions") or []),
        "reviewers": sorted({
            d.get("reviewer") for d in ledger.get("decisions") or []
            if d.get("reviewer")}),
        "target_index": targets,
        "confirmed_relationships": [
            t for t in targets if t["confirmed"]],
        "unresolved_relationship_count": sum(
            1 for t in targets
            if t["target_type"] == "MEMBER_ASSEMBLY_RELATIONSHIP"
            and not t["confirmed"]),
        "pending_review_target_count": sum(
            1 for t in targets if not t["confirmed"]),
        "engineering_approval": False,
        "fabrication_ready": False,
        "statement": (
            "Machine observations, machine proposals, reviewer decisions, "
            "confirmed structural information and engineering approval are "
            "separate.  A reviewer decision never implies engineering "
            "approval."),
    }


# ---------------------------------------------------------------------------
# model assembly
# ---------------------------------------------------------------------------


def _dimension_unit_policy() -> dict:
    return {
        "assumed_unit": None,
        "dimension_values_are": "SOURCE_TEXT_VERBATIM",
        "note": (
            "Dimensions such as 600, 75, 250x10 or 50x50x3mm are quoted "
            "exactly as written.  No unit is assigned to a bare number and "
            "no scaled measurement is derived."),
    }


def build_model(
        generated_at_utc: str | None = None,
        decisions_path: str | Path | None = None,
        verified_inputs: Mapping[str, Any] | None = None,
) -> dict:
    verified = verified_inputs or load_and_verify_inputs()
    models = verified["models"]
    identity = verified["identity"]
    model23 = models["m1_23"]
    model24 = models["m1_24"]
    model25 = models["m1_25"]
    model26 = models["m1_26"]

    references25 = {
        review["target_id"]: review
        for review in model25.get("member_geometry_reviews") or []
    }
    reconciliation25 = {
        review["target_id"]: review
        for review in model25.get(
            "multi_sheet_reconciliation_reviews") or []
    }
    callout_reviews25 = {
        review["target_id"]: review
        for review in model25.get(
            "detail_callout_binding_reviews") or []
    }
    interface25 = {
        review["target_id"]: review
        for review in model25.get(
            "connection_interface_reviews") or []
    }
    all_reviews25 = {}
    all_reviews25.update(references25)
    all_reviews25.update(reconciliation25)
    all_reviews25.update(callout_reviews25)
    all_reviews25.update(interface25)

    member_schedule = build_member_schedule(model23)
    details26 = _deep(model26.get("detail_register") or [])
    associations = _deep(
        model26.get("detail_to_member_associations") or [])

    # First pass: associations map details to marks; connections are built
    # next so member records can cite integration ids.
    provisional_connections = _deep(model26.get("connections") or [])
    for index, connection in enumerate(provisional_connections, start=1):
        connection["integration_id"] = f"CI-{index:03d}"
    connection_by_detail = {
        c["detail_id"]: c["integration_id"]
        for c in provisional_connections}

    member_records, member_by_mark = build_member_records(
        member_schedule["consolidated_rows"],
        model24.get("member_occurrences") or [],
        associations,
        {},
        connection_by_detail,
    )

    structural_details = build_structural_details(
        details26,
        associations,
        member_by_mark,
        connection_by_detail,
        {},
        {},
        callout_reviews25,
    )

    spatial = build_spatial_evidence(
        model24, {d["detail_id"]: d for d in structural_details},
        callout_reviews25)

    relationships = build_relationships(
        model24,
        structural_details,
        provisional_connections,
        member_records,
        reconciliation25,
    )

    assemblies = build_candidate_assemblies(
        structural_details,
        relationships,
        provisional_connections,
        member_records,
        model24,
    )
    assembly_by_detail = {
        a["detail_id"]: a["assembly_id"] for a in assemblies
        if a.get("detail_id")}

    connections = build_connection_integrations(
        model26, model24, structural_details, associations,
        model24.get("member_occurrences") or [], assemblies,
        member_records)

    # Re-run member records now that assembly ids are known, then refresh the
    # occurrence and detail indices that cite them.
    member_records, member_by_mark = build_member_records(
        member_schedule["consolidated_rows"],
        model24.get("member_occurrences") or [],
        associations,
        assembly_by_detail,
        connection_by_detail,
    )
    structural_details = build_structural_details(
        details26,
        associations,
        member_by_mark,
        connection_by_detail,
        assembly_by_detail,
        {c: d for c, d in _callouts_by_detail(model24).items()},
        callout_reviews25,
    )
    occurrences = build_occurrences(
        model24.get("member_occurrences") or [],
        member_records,
        associations,
        assemblies,
        connections,
        references25,
        model24.get("pages") or [],
    )
    interfaces = build_connection_interfaces(
        model24, {d["detail_id"]: d for d in structural_details},
        connections, interface25)

    components = build_components(
        member_records, structural_details, connections, {})
    gaps = build_gap_register(components, model26)

    ledger = empty_ledger()
    if decisions_path is not None:
        supplied = _load(decisions_path)
        supplied.setdefault("schema", DECISION_SCHEMA)
        supplied.setdefault("version", DECISION_VERSION)
        supplied.setdefault("ledger_id", "M1.27-REVIEW")
        supplied.setdefault(
            "status",
            "HUMAN_DECISIONS_RECORDED" if supplied.get("decisions")
            else "NO_HUMAN_DECISIONS_RECORDED")
        ledger = supplied
        ledger["fingerprint"] = ledger_fingerprint(ledger)

    review = build_review_and_approval(
        ledger, identity, relationships, assemblies, connections,
        components, gaps, member_records, structural_details, model24)

    component_by_member = {
        c["member_record_id"]: c["component_id"]
        for c in components if c.get("member_record_id")}
    for record in member_records:
        record["fabrication_component_id"] = component_by_member.get(
            record["member_record_id"])
        record["review_status"] = "PENDING_REVIEW"
        record["review_history"] = []
        record["review_decision"] = None
        record["reviewed_value"] = None
        record["confirmed"] = False

    accounting = {
        "member_schedule_rows": len(member_schedule["consolidated_rows"]),
        "per_sheet_schedule_rows": len(member_schedule["row_index"]),
        "member_records": len(member_records),
        "member_records_with_mark": sum(
            1 for r in member_records if r["mark"].get("value")),
        "member_occurrences": len(occurrences),
        "member_occurrences_with_geometry": sum(
            1 for o in occurrences
            if (o.get("geometry") or {}).get("status") == "CANDIDATE"),
        "grid_lines": len(spatial["grid_lines"]),
        "grid_intersections": len(spatial["grid_intersections"]),
        "detail_callouts": len(spatial["detail_callouts"]),
        "detail_callouts_resolved_to_m1_26": sum(
            1 for c in spatial["detail_callouts"]
            if c["resolution"]["resolution"] ==
            "RESOLVED_TO_M1_26_DETAIL"),
        "member_intersections": len(spatial["member_intersections"]),
        "structural_details": len(structural_details),
        "detail_to_member_associations": len(associations),
        "connection_integrations": len(connections),
        "connection_interfaces": len(interfaces),
        "candidate_assemblies": len(assemblies),
        "candidate_assemblies_confirmed": 0,
        "reconciliation_relationships": len(
            relationships["relationships"]),
        "same_physical_member_established": 0,
        "separate_members_same_mark_established": 0,
        "same_assembly_confirmed": 0,
        "geometric_intersection_only": relationships["summary"][
            "geometric_intersection_only"],
        "fabrication_components": len(components),
        "member_components": sum(
            1 for c in components
            if c["component_scope"] == "SCHEDULE_RECORD"),
        "connection_components": sum(
            1 for c in components
            if c["component_scope"] == "DETAIL_COMPONENT"),
        "fabrication_gaps_m1_26": gaps["summary"][
            "source_m1_26_gap_count"],
        "fabrication_gaps_m1_27": gaps["summary"][
            "assembly_model_gap_count"],
        "connections_confirmed": 0,
        "occurrence_bindings_confirmed": 0,
        "proximity_promotions": 0,
        "decision_count": len(ledger.get("decisions") or []),
        "reviewers": sorted({
            d.get("reviewer") for d in ledger.get("decisions") or []
            if d.get("reviewer")}),
        "automatic_promotions": 0,
        "engineering_approval": False,
        "fabrication_ready": False,
    }

    model = {
        "schema": SCHEMA,
        "version": VERSION,
        "milestone": MILESTONE,
        "generated_at_utc": generated_at_utc or _now(),
        "source": source_identity(),
        "input_milestones": _deep(identity),
        "coordinate_system": {
            "kind": "normalized_page_coordinates",
            "origin": "top-left",
            "x": "0..1 left-to-right",
            "y": "0..1 top-to-bottom",
            "units": "dimensionless page fraction",
            "physical_units": None,
            "note": (
                "No physical scale is applied.  Source text dimensions are "
                "recorded as written; their unit is not assumed."),
        },
        "dimension_unit_policy": _dimension_unit_policy(),
        "status_vocabulary": _deep(STATUS_VOCABULARY),
        "member_schedule": member_schedule,
        "member_records": member_records,
        "member_occurrences": occurrences,
        "spatial_evidence": spatial,
        "structural_details": structural_details,
        "detail_to_member_associations": associations,
        "plan_callout_verification": _deep(
            model26.get("plan_callout_verification") or []),
        "missing_detail_references": _deep(
            model26.get("missing_detail_references") or []),
        "member_and_assembly_reconciliation": relationships,
        "candidate_assemblies": assemblies,
        "connection_integration_register": connections,
        "connection_interfaces": interfaces,
        "candidate_fabrication_component_register": components,
        "fabrication_information_gap_register": gaps,
        "review_and_approval": review,
        "evidence_index": {
            "source_records": {
                "m1_23_consolidated_rows": len(
                    member_schedule["consolidated_rows"]),
                "m1_23_per_sheet_rows": len(
                    member_schedule["row_index"]),
                "m1_24_member_occurrences": len(occurrences),
                "m1_24_detail_callouts": len(spatial["detail_callouts"]),
                "m1_24_connection_interfaces": len(interfaces),
                "m1_24_member_intersections": len(
                    spatial["member_intersections"]),
                "m1_25_member_geometry_reviews": len(references25),
                "m1_25_reconciliation_reviews": len(reconciliation25),
                "m1_25_callout_binding_reviews": len(callout_reviews25),
                "m1_25_connection_interface_reviews": len(interface25),
                "m1_26_details": len(structural_details),
                "m1_26_connections": len(connections),
                "m1_26_associations": len(associations),
                "m1_26_gaps": gaps["summary"]["source_m1_26_gap_count"],
            },
            "preservation": {
                "occurrences_copied_with_full_geometry": True,
                "callouts_copied_with_provenance": True,
                "interfaces_copied_with_evidence": True,
                "details_copied_with_evidence": True,
                "associations_copied": True,
                "source_detail_gaps_copied_unchanged": True,
                "source_models_unchanged": True,
            },
            "m1_25_review_index": {
                "member_geometry": sorted(references25),
                "multi_sheet_reconciliation": sorted(reconciliation25),
                "detail_callout_binding": sorted(callout_reviews25),
                "connection_interface": sorted(interface25),
                "counts": {
                    "member_geometry": len(references25),
                    "multi_sheet_reconciliation": len(reconciliation25),
                    "detail_callout_binding": len(callout_reviews25),
                    "connection_interface": len(interface25),
                },
                "not_referenced_by_m1_27_spatial_index": sorted(
                    set(reconciliation25) - {
                        o.get("mark") for o in
                        model24.get("member_occurrences") or []}),
                "note": (
                    "The M1.25 review index is retained in full.  C2 and C7 "
                    "were reviewed in M1.25 but have no measured M1.24 plan "
                    "occurrence; they are listed here, not invented into the "
                    "spatial index."),
            },
            "source_paths": {
                "m1_23": str(M1_23_PATH),
                "m1_24": str(M1_24_PATH),
                "m1_25": str(M1_25_PATH),
                "m1_26": str(M1_26_PATH),
                "source_pdf": str(SOURCE_PATH),
            },
        },
        "safety": {
            "database_writes": False,
            "migrations": False,
            "deployment": False,
            "commit_or_push": False,
            "fabs_used": False,
            "ga_used": False,
            "prior_artifacts_modified": False,
            "a007_specification_modified": False,
            "existing_work_modified": False,
            "note": (
                "M1.27 is a read-only composition of accepted artifacts.  It "
                "writes only new files under /tmp/m1_27 and three new "
                "repository files (module, verifier, test)."),
        },
        "limitations": [
            "All plan geometry is measured linework in normalized page "
            "coordinates.  Endpoints are visible extents, not physical member "
            "ends, and no scale is applied.",
            "Repeated member marks are not proof of one physical member.  "
            "Same-mark groups remain unresolved.",
            "Geometric line crossings are not connections.  Proximity is "
            "never promoted to a connection or a structural location.",
            "Connection details are detail-level observations.  None is "
            "bound to a plan occurrence or a structural location.",
            "Fabrication components are candidates.  Quantity, cut length, "
            "material grade, holes, plate outlines and component-specific "
            "welds are not stated and remain explicit gaps.",
            "The M1.25 and M1.26 review ledgers contain no human decisions.  "
            "Every machine proposal in this model is PENDING_REVIEW.",
            "No engineering approval is asserted, and reviewer acceptance of "
            "a drawing interpretation would not itself be engineering "
            "approval.",
            "FABS and GA were not used as generation evidence.",
        ],
        "engineering_approval": False,
        "fabrication_ready": False,
        "accounting": accounting,
    }
    model["fingerprint"] = model_fingerprint(model)
    if decisions_path is not None:
        problems = validate_decision_ledger(ledger, model)
        model["review_ledger_validation"] = {
            "valid": not problems, "problems": problems}
        apply_decisions(model, ledger)
        model["fingerprint"] = model_fingerprint(model)
    return model


def _callouts_by_detail(model24: Mapping[str, Any]) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for callout in model24.get("detail_callouts") or []:
        reference = callout.get("reference")
        if not reference or "/" not in str(reference):
            continue
        number_text, sheet = str(reference).split("/", 1)
        try:
            number = int(number_text)
        except ValueError:
            continue
        detail_id = f"{sheet}-D{number:02d}"
        result.setdefault(detail_id, []).append(
            callout.get("detail_callout_id"))
    return result


# ---------------------------------------------------------------------------
# reviewer decisions
# ---------------------------------------------------------------------------


def validate_decision_ledger(
        ledger: Mapping[str, Any],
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
        problems.append("empty ledger status is not NO_HUMAN_DECISIONS_RECORDED")
    if decisions and ledger.get("status") != "HUMAN_DECISIONS_RECORDED":
        problems.append("non-empty ledger status is not HUMAN_DECISIONS_RECORDED")

    targets: dict[str, set[str]] = {
        "MEMBER_ASSEMBLY_RELATIONSHIP": {
            r["relation_id"] for r in (
                (model.get("member_and_assembly_reconciliation") or {}
                 ).get("relationships") or [])},
        "CANDIDATE_ASSEMBLY": {
            a["assembly_id"] for a in
            model.get("candidate_assemblies") or []},
        "CONNECTION_INTEGRATION": {
            c["integration_id"] for c in
            model.get("connection_integration_register") or []},
        "FABRICATION_COMPONENT": {
            c["component_id"] for c in
            model.get("candidate_fabrication_component_register") or []},
        "FABRICATION_GAP": {
            g["gap_id"] for g in (
                (model.get("fabrication_information_gap_register") or {}
                 ).get("assembly_model_gaps") or [])},
    }
    decision_ids: set[str] = set()
    event_ids: set[str] = set()
    for index, event in enumerate(decisions):
        label = f"decision[{index}]"
        did = event.get("decision_id")
        eid = event.get("review_event_id")
        if not did:
            problems.append(f"{label}: missing decision_id")
        elif did in decision_ids:
            problems.append(f"{label}: duplicate decision_id {did}")
        decision_ids.add(did)
        if not eid:
            problems.append(f"{label}: missing review_event_id")
        elif eid in event_ids:
            problems.append(f"{label}: duplicate review_event_id {eid}")
        event_ids.add(eid)
        ttype = event.get("target_type")
        if ttype not in DECISION_TYPES:
            problems.append(f"{label}: unknown target_type {ttype!r}")
            continue
        if event.get("target_id") not in targets[ttype]:
            problems.append(
                f"{label}: target {event.get('target_id')!r} is not a "
                f"{ttype} target")
        decision = event.get("decision")
        if decision not in DECISION_VALUES:
            problems.append(f"{label}: unknown decision {decision!r}")
        if not str(event.get("reviewer") or "").strip():
            problems.append(f"{label}: missing reviewer")
        reviewed_at = event.get("reviewed_at_utc")
        try:
            parsed = datetime.fromisoformat(
                str(reviewed_at).replace("Z", "+00:00"))
            if parsed.tzinfo is None:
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
            problems.append(f"{label}: engineering approval may not be set")
        if isinstance(approved, Mapping) and approved.get(
                "engineering_approval") is True:
            problems.append(
                f"{label}: approved_value may not grant engineering approval")
        if decision in ("CONFIRM", "CORRECT"):
            if ttype == "MEMBER_ASSEMBLY_RELATIONSHIP":
                if not isinstance(approved, Mapping) or \
                        approved.get("relationship_class") not in \
                        RELATIONSHIP_CLASSES:
                    problems.append(
                        f"{label}: approved relationship_class is invalid")
            elif ttype == "CANDIDATE_ASSEMBLY":
                if not isinstance(approved, Mapping) or not (
                        approved.get("assembly_status") in ASSEMBLY_STATUSES
                        or isinstance(approved.get("member_marks"), list)):
                    problems.append(
                        f"{label}: approved assembly value is invalid")
            elif ttype == "CONNECTION_INTEGRATION":
                if not isinstance(approved, Mapping) or \
                        approved.get("connection_status") not in \
                        CONNECTION_STATUSES:
                    problems.append(
                        f"{label}: approved connection_status is invalid")
                if approved.get("structural_location_assigned") is True:
                    if not approved.get("member_occurrence_ids") or not \
                            approved.get("location_evidence"):
                        problems.append(
                            f"{label}: a location assignment needs occurrence "
                            "ids and location evidence")
    return problems


def apply_decisions(model: dict, ledger: Mapping[str, Any]) -> None:
    """Attach reviewer decisions beside the machine records.

    Machine values are never overwritten.  A reviewer decision is recorded in
    ``review_history``/``reviewed_value``.  Engineering approval is never set.
    """
    by_target: dict[tuple[str, str], list[dict]] = {}
    for event in ledger.get("decisions") or []:
        key = (event.get("target_type"), event.get("target_id"))
        by_target.setdefault(key, []).append(event)

    def apply(collection: list[dict], target_type: str, key: str,
              approval_field: str | None = None) -> None:
        for item in collection:
            events = by_target.get((target_type, item.get(key)))
            if not events:
                continue
            events = sorted(events, key=lambda e: e.get("reviewed_at_utc", ""))
            latest = events[-1]
            item["review_history"] = _deep(events)
            item["review_decision"] = _deep(latest)
            item["reviewed_value"] = _deep(latest.get("approved_value"))
            item["review_status"] = DECISION_STATUS_MAP.get(
                latest.get("decision"), "UNRESOLVED")
            item["confirmed"] = latest.get("decision") in (
                "CONFIRM", "CORRECT")
            if approval_field:
                approved = latest.get("approved_value")
                if isinstance(approved, Mapping):
                    item[approval_field] = approved.get(approval_field)
            if target_type == "CONNECTION_INTEGRATION":
                # Detail-level review acceptance is not a physical
                # connection confirmation and never sets engineering approval.
                item["connection_confirmed"] = False
                item["engineering_approval"] = False
            if target_type == "CANDIDATE_ASSEMBLY":
                item["assembly_established"] = False
            if target_type == "MEMBER_ASSEMBLY_RELATIONSHIP":
                approved = latest.get("approved_value")
                if isinstance(approved, Mapping):
                    item["reviewed_relationship_class"] = approved.get(
                        "relationship_class")
                item["same_physical_member_established"] = False
                item["separate_members_established"] = False
                item["same_assembly_established"] = False
                item["connection_promoted"] = False
                item["assembly_promoted"] = False
            if target_type == "FABRICATION_COMPONENT":
                item["fabrication_ready"] = False
                item["engineering_approval"] = False

    relationships = model.get(
        "member_and_assembly_reconciliation", {}).get("relationships") or []
    apply(relationships, "MEMBER_ASSEMBLY_RELATIONSHIP", "relation_id")
    apply(model.get("candidate_assemblies") or [], "CANDIDATE_ASSEMBLY",
          "assembly_id")
    apply(model.get("connection_integration_register") or [],
          "CONNECTION_INTEGRATION", "integration_id")
    apply(model.get("candidate_fabrication_component_register") or [],
          "FABRICATION_COMPONENT", "component_id")
    apply((model.get("fabrication_information_gap_register") or {}).get(
        "assembly_model_gaps") or [], "FABRICATION_GAP", "gap_id")

    # A reviewer-corrected relationship may only record the reviewer's class;
    # the machine class stays in place and no physical fact is promoted.
    for relationship in relationships:
        if relationship.get("review_status") in ("CONFIRMED", "CORRECTED"):
            relationship["reviewer_accepted_interpretation"] = True

    model["review_and_approval"]["m1_27_ledger"] = _deep(ledger)
    model["review_and_approval"]["decision_count"] = len(
        ledger.get("decisions") or [])
    model["review_and_approval"]["reviewers"] = sorted({
        d.get("reviewer") for d in ledger.get("decisions") or []
        if d.get("reviewer")})
    targets = []
    for relationship in relationships:
        targets.append({
            "target_type": "MEMBER_ASSEMBLY_RELATIONSHIP",
            "target_id": relationship["relation_id"],
            "review_status": relationship.get("review_status"),
            "confirmed": relationship.get("confirmed", False)})
    for assembly in model.get("candidate_assemblies") or []:
        targets.append({
            "target_type": "CANDIDATE_ASSEMBLY",
            "target_id": assembly["assembly_id"],
            "review_status": assembly.get("review_status"),
            "confirmed": assembly.get("confirmed", False)})
    for connection in model.get("connection_integration_register") or []:
        targets.append({
            "target_type": "CONNECTION_INTEGRATION",
            "target_id": connection["integration_id"],
            "review_status": connection.get("review_status"),
            "confirmed": connection.get("confirmed", False)})
    for component in model.get(
            "candidate_fabrication_component_register") or []:
        targets.append({
            "target_type": "FABRICATION_COMPONENT",
            "target_id": component["component_id"],
            "review_status": component.get("review_status"),
            "confirmed": component.get("confirmed", False)})
    for gap in (model.get("fabrication_information_gap_register") or {}).get(
            "assembly_model_gaps") or []:
        targets.append({
            "target_type": "FABRICATION_GAP",
            "target_id": gap["gap_id"],
            "review_status": gap.get("review_status"),
            "confirmed": gap.get("confirmed", False)})
    model["review_and_approval"]["target_index"] = targets
    model["review_and_approval"]["confirmed_relationships"] = [
        t for t in targets if t["confirmed"]]
    model["review_and_approval"]["unresolved_relationship_count"] = sum(
        1 for t in targets
        if t["target_type"] == "MEMBER_ASSEMBLY_RELATIONSHIP"
        and not t["confirmed"])
    model["review_and_approval"]["pending_review_target_count"] = sum(
        1 for t in targets if not t["confirmed"])
    decisions = ledger.get("decisions") or []
    model["review_and_approval"]["status_separation"][
        "REVIEWER_DECISION"] = {
            "count": len(decisions),
            "reviewers": sorted({
                d.get("reviewer") for d in decisions if d.get("reviewer")}),
            "statuses": [DECISION_STATUS_MAP.get(
                d.get("decision"), "UNRESOLVED") for d in decisions],
            "note": "Only exported decision-ledger events count.",
        }
    confirmed = sum(1 for d in decisions
                    if d.get("decision") in ("CONFIRM", "CORRECT"))
    model["review_and_approval"]["status_separation"][
        "CONFIRMED_STRUCTURAL_INFORMATION"] = {
        "count": confirmed,
        "note": (
            "Reviewer-confirmed interpretations only.  This is not "
            "engineering approval."),
    }
    model["accounting"]["decision_count"] = len(decisions)
    model["accounting"]["reviewers"] = sorted({
        d.get("reviewer") for d in decisions if d.get("reviewer")})
    model["accounting"]["connections_confirmed"] = 0
    model["accounting"]["occurrence_bindings_confirmed"] = 0
    model["engineering_approval"] = False
    model["fabrication_ready"] = False


# ---------------------------------------------------------------------------
# schema
# ---------------------------------------------------------------------------


def model_schema() -> dict:
    """Return the versioned JSON schema for the M1.27 model."""
    string = {"type": "string"}
    nullable_string = {"type": ["string", "null"]}
    field = {
        "type": "object",
        "required": ["value", "status", "evidence"],
        "properties": {
            "value": {},
            "status": string,
            "evidence": {"type": "array"},
            "note": nullable_string,
        },
    }
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://steelspec.local/schemas/"
               "steelspec-structural-assembly-model-1.json",
        "title": "SteelSpec integrated structural assembly model",
        "type": "object",
        "required": [
            "schema", "version", "milestone", "generated_at_utc", "source",
            "input_milestones", "coordinate_system",
            "dimension_unit_policy", "status_vocabulary", "member_schedule",
            "member_records", "member_occurrences", "spatial_evidence",
            "structural_details", "detail_to_member_associations",
            "member_and_assembly_reconciliation", "candidate_assemblies",
            "connection_integration_register", "connection_interfaces",
            "candidate_fabrication_component_register",
            "fabrication_information_gap_register", "review_and_approval",
            "evidence_index", "safety", "limitations",
            "engineering_approval", "fabrication_ready", "accounting",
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
            "input_milestones": {"type": "object"},
            "coordinate_system": {
                "type": "object",
                "required": ["kind", "origin", "units", "physical_units"],
            },
            "dimension_unit_policy": {
                "type": "object",
                "required": ["assumed_unit", "dimension_values_are"],
            },
            "status_vocabulary": {
                "type": "object",
                "required": list(STATUS_VOCABULARY),
            },
            "member_schedule": {
                "type": "object",
                "required": ["consolidated_rows", "row_index", "summary"],
            },
            "member_records": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": [
                        "member_record_id", "consolidated_row_id", "mark",
                        "section", "occurrence_ids",
                        "occurrence_link_basis", "status", "review_status",
                        "confirmed", "engineering_approval"],
                },
            },
            "member_occurrences": {"type": "array"},
            "spatial_evidence": {
                "type": "object",
                "required": [
                    "pages", "grid_lines", "grid_intersections",
                    "detail_callouts", "member_intersections"],
            },
            "structural_details": {"type": "array"},
            "detail_to_member_associations": {"type": "array"},
            "member_and_assembly_reconciliation": {
                "type": "object",
                "required": ["vocabulary", "relationships", "summary"],
            },
            "candidate_assemblies": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": [
                        "assembly_id", "detail_id", "member_marks",
                        "occurrence_binding_status", "assembly_status",
                        "assembly_established", "confirmed",
                        "review_status"],
                },
            },
            "connection_integration_register": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": [
                        "integration_id", "connection_id", "detail_id",
                        "participating_member_occurrences",
                        "observed_plates_and_components",
                        "explicit_bolt_and_weld_information",
                        "other_observed_connection_items",
                        "dimensions_and_material_information",
                        "association_evidence", "structural_location",
                        "connection_status", "connection_confirmed",
                        "confirmed", "review_status",
                        "unresolved_questions"],
                },
            },
            "connection_interfaces": {"type": "array"},
            "candidate_fabrication_component_register": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": [
                        "component_id", "component_class", "properties",
                        "missing_properties", "gap_ids", "source_evidence",
                        "status", "review_status", "confirmed",
                        "fabrication_ready", "engineering_approval"],
                },
            },
            "fabrication_information_gap_register": {
                "type": "object",
                "required": [
                    "source_detail_gaps", "assembly_model_gaps", "summary"],
            },
            "review_and_approval": {
                "type": "object",
                "required": [
                    "status_vocabulary", "status_separation", "inputs",
                    "m1_27_ledger", "target_index", "decision_count",
                    "engineering_approval", "fabrication_ready"],
            },
            "evidence_index": {"type": "object"},
            "safety": {"type": "object"},
            "limitations": {"type": "array", "items": string},
            "engineering_approval": {"const": False},
            "fabrication_ready": {"const": False},
            "accounting": {"type": "object"},
            "fingerprint": string,
        },
        "$defs": {
            "required_fabrication_properties": {
                "type": "array",
                "items": string,
            },
        },
    }
