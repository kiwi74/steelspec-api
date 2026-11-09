"""M1.29 — S401 Detail 38 evidence closure.

This milestone investigates every mandatory fabrication-information gap for
``FC-S401-D38-PLATES-02`` using only the accepted Sarsfield structural drawing
set.  It is an evidence-recovery and reviewer-decision layer, not a licence to
invent fabrication geometry.

What the evidence supports
--------------------------
* B15/B16/B17 are explicitly named in Detail 38.
* The end plate designation ``250x240x10 PL END PLATE`` is explicit.
* S001 defines FWAR as FILLET WELD ALL ROUND and states a default of 6 mm
  continuous fillet welds unless noted otherwise.
* The S101 38/S401 callout has a visible leader terminating at the measured
  right end of B15 occurrence S101-B15-01, at the B15/B16/B17 junction.
* The 4 - M20 8.8/S bolt callout is visually grouped with the 250x10 PL at the
  B15-to-89x6 SHS connection, not with the 250x240x10 end plate.
* S102-DET-11 was re-read in M1.26 as 30/S401, not 38/S401; it is not a D38
  callout.

What the evidence does not support
----------------------------------
* No material grade is stated anywhere in the accepted set.
* No member cut lengths or measured connection geometry are dimensioned.
* No hole positions, gauge, edge distances or hole diameter are stated for
  the end plate; the end plate has no visible holes.
* The printed scale statements conflict (Detail 38 1:10; S401 sheet 1:20;
  S001/S401 "DO NOT SCALE"; PDF page A1 vs sheet-size A3).  A measurement
  study is recorded and rejected; no measured geometry is promoted.
* No human reviewer is available, so every candidate remains PENDING_REVIEW.

The overall gate remains REFUSED because mandatory evidence is still missing.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from app.cad_engine import controlled_fabrication_drawing as cfd
from app.cad_engine import structural_assembly_model as m127

SCHEMA = "steelspec-detail38-evidence-closure-1"
VERSION = "1.0.0"
MILESTONE = "M1.29"
DECISION_SCHEMA = "steelspec-detail38-evidence-decisions-1"
DECISION_VERSION = "1.0.0"

REPO = Path("/Users/chad/Downloads/steelspec-api")
SOURCE_PATH = cfd.SOURCE_PATH
M1_28_MODEL_PATH = Path("/tmp/m1_28/drawing_model.json")
M1_28_PDF_PATH = Path("/tmp/m1_28/controlled_partial_draft_S401-D38.pdf")
M1_28_READINESS_PATH = Path("/tmp/m1_28/readiness_assessment.json")
M1_28_TRACE_PATH = Path(
    "/tmp/m1_28/source_to_drawing_traceability_register.json")
M1_28_GAP_PATH = Path("/tmp/m1_28/fabrication_information_gap_report.json")
M1_28_MANIFEST_PATH = Path("/tmp/m1_28/file_change_manifest.json")
M1_27_MODEL_PATH = Path("/tmp/m1_27/structural_assembly_model.json")
S401_PAGE_PATH = Path("/tmp/m1_26/source_pages/page-12.png")
S001_PAGE_PATH = Path("/tmp/m1_23/pages300/page-02.png")
S101_PAGE_PATH = Path("/tmp/m1_24/pages300/page-04.png")
S102_PAGE_PATH = Path("/tmp/m1_24/pages300/page-05.png")
D38_CROP_PATH = Path("/tmp/m1_27/visual_evidence/details/S401-D38.png")
A007_SPEC_PATH = cfd.A007_SPEC_PATH

EXPECTED_SOURCE_SHA256 = cfd.EXPECTED_SOURCE_SHA256
EXPECTED_SOURCE_SIZE = cfd.EXPECTED_SOURCE_SIZE
EXPECTED_PAGE_COUNT = cfd.EXPECTED_PAGE_COUNT

EXPECTED_M1_28 = {
    "file": str(M1_28_MODEL_PATH),
    "sha256":
        "9efa9be9a0f393e4ccdd4d5e54c33156df6aa222b241045102029a650897bed3",
    "fingerprint":
        "8de80c40f9263ad2ee3cf664c98ce65660511cfce396bf4c395d57444566797a",
    "pdf_file": str(M1_28_PDF_PATH),
    "pdf_sha256":
        "6ee40ec7fbe890e7709a73c7b2f880ec353a639897b213ea9ea5e021e4740c33",
    "manifest_sha256":
        "525500ad13294b966e660873e875c63b71e2f391afad6d190891320c9f145ba4",
}
EXPECTED_M1_27 = {
    "file": str(M1_27_MODEL_PATH),
    "sha256":
        "7b2f1f06247ccabf8fb5420661cc4547b16b5353f71dfd6efa4aebd688db3df8",
    "fingerprint":
        "68d6434d1cb1e50767b24bfa6f15f220f724ad485b5e608e7e3188c8f167599c",
}
EXPECTED_EVIDENCE_HASHES = {
    "source": EXPECTED_SOURCE_SHA256,
    "s401_page":
        "70dba5f83a252e3f3aa63db8fd766ff8b599c2c89aab1b292eaae97356a64506",
    "s001_page":
        "172bf0d141c6a9480214124b29c1ed7fe423c7b9036efc6e4230ddb3e68ba810",
    "s101_page":
        "c9f72892d98e24770991bb5cfeccbc5a605820711a19022bd87fa0bb69d8a247",
    "s102_page":
        "c956e8acb4596dde439056919529a84a0e2b909c7ae07e9eeea998a04734665b",
    "d38_crop":
        "5ba6e0c73c7240d8376a07f3663c9e1b4361522736e0c10ff3f03f325bfb20dd",
}

SUBJECT_COMPONENT_ID = cfd.SUBJECT_COMPONENT_ID
SUBJECT_DETAIL_ID = cfd.SUBJECT_DETAIL_ID
SUBJECT_CONNECTION_ID = cfd.SUBJECT_CONNECTION_ID
SUBJECT_CONNECTION_INTEGRATION_ID = cfd.SUBJECT_CONNECTION_INTEGRATION_ID
SUBJECT_ASSEMBLY_ID = cfd.SUBJECT_ASSEMBLY_ID
SUBJECT_MARKS = cfd.SUBJECT_MARKS
GATE_ID = "M1.29-D38-GATE"

FIELD_STATUSES = (
    "SUPPORTED",
    "EVIDENCE_AVAILABLE_REVIEW_REQUIRED",
    "NOT_APPLICABLE_CANDIDATE_REVIEW_REQUIRED",
    "MISSING",
    "UNRESOLVED",
    "REJECTED_MEASUREMENT",
)
FINDING_STATUSES = (
    "CANDIDATE_REVIEW_REQUIRED",
    "CORRECTION_SUPPORTED_REVIEW_REQUIRED",
    "GENERAL_NOTE_REFERENCE_REVIEW_REQUIRED",
    "REJECTED_NOT_AUTHORIZED",
    "MISSING",
    "UNRESOLVED",
)
GATE_OUTCOMES = (
    "REFUSED",
    "REVIEW_REQUIRED",
    "ELIGIBLE_FOR_ENGINEERING_REVIEW",
)
DECISION_VALUES = ("CONFIRM", "CORRECT", "REJECT", "DEFER", "UNRESOLVED")
DECISION_TYPES = (
    "EVIDENCE_FIELD",
    "CANDIDATE_FINDING",
    "MEASUREMENT_METHOD",
    "READINESS_GATE",
)
DECISION_STATUS_MAP = {
    "CONFIRM": "CONFIRMED",
    "CORRECT": "CORRECTED",
    "REJECT": "REJECTED",
    "DEFER": "DEFERRED",
    "UNRESOLVED": "UNRESOLVED",
}
MANDATORY_FIELDS = tuple(cfd.MANDATORY_KEYS)

STATUS_VOCABULARY = {
    "MACHINE_OBSERVATION": (
        "A source reading or visual observation recorded with its document, "
        "sheet, revision, page and crop."),
    "CANDIDATE_EVIDENCE": (
        "Evidence that supports a proposed value but still requires a named "
        "reviewer's decision."),
    "REVIEWER_DECISION": (
        "A decision event supplied by a named reviewer in an exported ledger."),
    "CONFIRMED_EVIDENCE": (
        "A candidate a reviewer explicitly confirmed or corrected.  It is not "
        "engineering approval."),
    "ENGINEERING_APPROVAL": (
        "A qualified engineer's approval.  Never inferred; always false."),
    "MEASUREMENT_REJECTED": (
        "A measurement method that was investigated and refused because the "
        "source scale is not reliable or authorized for fabrication."),
}


class ProvenanceError(RuntimeError):
    """Raised when a source or input identity cannot be verified."""


class EvidenceError(RuntimeError):
    """Raised when the evidence model cannot be built safely."""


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


def _review_fields() -> dict:
    return {
        "review_status": "PENDING_REVIEW",
        "review_history": [],
        "review_decision": None,
        "reviewed_value": None,
        "reviewed_status": None,
        "confirmed": False,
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
        raise ProvenanceError("pypdf is required") from exc
    reader = PdfReader(str(SOURCE_PATH))
    page_count = len(reader.pages)
    if page_count != EXPECTED_PAGE_COUNT:
        raise ProvenanceError(f"source page count mismatch: {page_count}")
    box = reader.pages[11].mediabox
    page_mm = [float(box.width) / 72 * 25.4,
               float(box.height) / 72 * 25.4]
    return {
        "schema": "steelspec-structural-source-identity-1",
        "file": str(SOURCE_PATH),
        "sha256": actual,
        "size_bytes": size,
        "page_count": page_count,
        "page_11_12_size_mm": page_mm,
        "page_size_name": "A1",
        "identity_verified": True,
    }


def load_and_verify_inputs() -> dict:
    for key, expected in (
            ("m1_28", EXPECTED_M1_28),
            ("m1_27", EXPECTED_M1_27)):
        path = Path(expected["file"])
        if not path.exists():
            raise ProvenanceError(f"{key} model not found: {path}")
        actual = sha256_file(path)
        if actual != expected["sha256"]:
            raise ProvenanceError(f"{key} file SHA-256 mismatch: {actual}")
    model28 = _load(M1_28_MODEL_PATH)
    if model28.get("schema") != cfd.SCHEMA:
        raise ProvenanceError("M1.28 schema mismatch")
    fp28 = cfd.model_fingerprint(model28)
    if fp28 != EXPECTED_M1_28["fingerprint"]:
        raise ProvenanceError(f"M1.28 fingerprint mismatch: {fp28}")
    if model28.get("fingerprint") != fp28:
        raise ProvenanceError("M1.28 embedded fingerprint mismatch")
    if _sha_or_none(M1_28_PDF_PATH) != EXPECTED_M1_28["pdf_sha256"]:
        raise ProvenanceError("M1.28 PDF SHA-256 mismatch")
    if (model28.get("pdf") or {}).get("sha256") != \
            EXPECTED_M1_28["pdf_sha256"]:
        raise ProvenanceError("M1.28 model PDF hash mismatch")
    if _sha_or_none(M1_28_MANIFEST_PATH) != \
            EXPECTED_M1_28["manifest_sha256"]:
        raise ProvenanceError("M1.28 manifest SHA-256 mismatch")

    manifest28 = _load(M1_28_MANIFEST_PATH)
    stale = []
    for item in manifest28.get("outputs") or []:
        path = Path("/tmp/m1_28") / item["path"]
        if not path.exists() or sha256_file(path) != item["sha256"]:
            stale.append(item["path"])
    if stale:
        raise ProvenanceError(
            f"M1.28 output drift: {stale[:5]}")
    for item in manifest28.get("created_repository_files") or []:
        path = Path("/Users/chad/Downloads/steelspec-api") / item["path"]
        if not path.exists() or sha256_file(path) != item["sha256"]:
            raise ProvenanceError(
                f"M1.28 repository file drift: {item['path']}")
    if manifest28.get("prior_artifacts_unchanged") is not True:
        raise ProvenanceError("M1.28 prior-artifact check was not clean")

    model27 = _load(M1_27_MODEL_PATH)
    fp27 = m127.model_fingerprint(model27)
    if fp27 != EXPECTED_M1_27["fingerprint"]:
        raise ProvenanceError(f"M1.27 fingerprint mismatch: {fp27}")

    for key, path, expected in (
            ("source", SOURCE_PATH, EXPECTED_EVIDENCE_HASHES["source"]),
            ("s401_page", S401_PAGE_PATH,
             EXPECTED_EVIDENCE_HASHES["s401_page"]),
            ("s001_page", S001_PAGE_PATH,
             EXPECTED_EVIDENCE_HASHES["s001_page"]),
            ("s101_page", S101_PAGE_PATH,
             EXPECTED_EVIDENCE_HASHES["s101_page"]),
            ("s102_page", S102_PAGE_PATH,
             EXPECTED_EVIDENCE_HASHES["s102_page"]),
            ("d38_crop", D38_CROP_PATH,
             EXPECTED_EVIDENCE_HASHES["d38_crop"])):
        if not path.exists():
            raise ProvenanceError(f"evidence file not found: {path}")
        actual = sha256_file(path)
        if actual != expected:
            raise ProvenanceError(f"{key} SHA-256 mismatch: {actual}")

    return {
        "model28": model28,
        "model27": model27,
        "manifest28": manifest28,
        "source": source_identity(),
        "m1_28": {
            "file": str(M1_28_MODEL_PATH),
            "sha256": EXPECTED_M1_28["sha256"],
            "fingerprint": fp28,
            "pdf_file": str(M1_28_PDF_PATH),
            "pdf_sha256": EXPECTED_M1_28["pdf_sha256"],
            "manifest_file": str(M1_28_MANIFEST_PATH),
            "manifest_sha256": EXPECTED_M1_28["manifest_sha256"],
        },
        "m1_27": {
            "file": str(M1_27_MODEL_PATH),
            "sha256": EXPECTED_M1_27["sha256"],
            "fingerprint": fp27,
        },
        "evidence_files": {
            "s401_page": {"file": str(S401_PAGE_PATH),
                          "sha256": EXPECTED_EVIDENCE_HASHES["s401_page"],
                          "sheet": "S401", "revision": "E", "page": 12},
            "s001_page": {"file": str(S001_PAGE_PATH),
                          "sha256": EXPECTED_EVIDENCE_HASHES["s001_page"],
                          "sheet": "S001", "revision": "05/16", "page": 2},
            "s101_page": {"file": str(S101_PAGE_PATH),
                          "sha256": EXPECTED_EVIDENCE_HASHES["s101_page"],
                          "sheet": "S101", "revision": "F", "page": 4},
            "s102_page": {"file": str(S102_PAGE_PATH),
                          "sha256": EXPECTED_EVIDENCE_HASHES["s102_page"],
                          "sheet": "S102", "revision": "F", "page": 5},
            "d38_crop": {"file": str(D38_CROP_PATH),
                         "sha256": EXPECTED_EVIDENCE_HASHES["d38_crop"],
                         "sheet": "S401", "revision": "E", "page": 12},
        },
    }


def _sha_or_none(path: str | Path) -> str | None:
    try:
        return sha256_file(path)
    except OSError:
        return None


# ---------------------------------------------------------------------------
# measurement study
# ---------------------------------------------------------------------------


def measurement_study() -> dict:
    """Measure the plate outline and decide whether the scale is usable.

    The study is deliberately a *negative* control: the width of the end plate
    is consistent with 1:10 at 300 dpi on an A1 page, but the visible height is
    occluded, the sheet title block says 1:20, the sheet is labelled A3 while
    the PDF page is A1, and the drawing says DO NOT SCALE.  No measured value
    is promoted to fabrication evidence.
    """
    from PIL import Image
    import numpy as np

    image = Image.open(S401_PAGE_PATH).convert("L")
    width_px, height_px = image.size
    box_norm = (0.69, 0.71, 0.81, 0.86)
    box = (int(box_norm[0] * width_px), int(box_norm[1] * height_px),
           int(box_norm[2] * width_px), int(box_norm[3] * height_px))
    crop = image.crop(box)
    array = np.array(crop)
    dark = array < 100
    cols = dark.sum(axis=0)
    rows = dark.sum(axis=1)

    def _runs(values, threshold, start, end, min_len=4):
        runs = []
        run_start = None
        for index in range(start, min(end, len(values))):
            if values[index] >= threshold:
                if run_start is None:
                    run_start = index
            else:
                if run_start is not None and index - run_start >= min_len:
                    runs.append((run_start, index - 1))
                run_start = None
        if run_start is not None and min(end, len(values)) - run_start >= min_len:
            runs.append((run_start, min(end, len(values)) - 1))
        return runs

    vertical_runs = _runs(cols, 200, 150, 600)
    horizontal_runs = _runs(rows, 500, 700, 1050)
    if len(vertical_runs) < 2 or len(horizontal_runs) < 2:
        raise EvidenceError("measurement study could not find plate edges")
    vertical_runs = sorted(
        vertical_runs, key=lambda run: cols[run[0]:run[1] + 1].sum(),
        reverse=True)[:2]
    horizontal_runs = sorted(
        horizontal_runs, key=lambda run: rows[run[0]:run[1] + 1].sum(),
        reverse=True)[:2]
    vertical_runs = sorted(vertical_runs)
    horizontal_runs = sorted(horizontal_runs)
    v_centers = [(a + b) / 2.0 for a, b in vertical_runs]
    h_centers = [(a + b) / 2.0 for a, b in horizontal_runs]
    width_measured = abs(v_centers[1] - v_centers[0])
    height_measured = abs(h_centers[1] - h_centers[0])

    page_mm_width = 841.0
    px_per_mm = width_px / page_mm_width
    def fit(scale_denominator: float) -> dict:
        width_units = width_measured / px_per_mm * scale_denominator
        height_units = height_measured / px_per_mm * scale_denominator
        return {
            "scale": f"1:{scale_denominator:g}",
            "width_units": round(width_units, 2),
            "width_error_pct": round((width_units / 250.0 - 1) * 100, 2),
            "visible_height_units": round(height_units, 2),
            "height_error_pct": round((height_units / 240.0 - 1) * 100, 2),
        }
    fits = [fit(10.0), fit(20.0)]
    best = min(fits, key=lambda item: abs(item["width_error_pct"]))
    return {
        "study_id": "MS-01",
        "purpose": (
            "Determine whether the printed scale or raster can support "
            "dimensional measurement of Detail 38."),
        "raster": {
            "file": str(S401_PAGE_PATH),
            "sha256": EXPECTED_EVIDENCE_HASHES["s401_page"],
            "width_px": width_px,
            "height_px": height_px,
            "page_size_mm": [841.0, 594.0],
            "page_size_name": "A1",
            "px_per_mm": round(px_per_mm, 4),
            "nominal_dpi": 300,
        },
        "sheet_scale_statements": [
            {"document": "S401", "location": "title block",
             "text": "SCALE 1:20", "source": "S401 page 12"},
            {"document": "S401 Detail 38", "location": "detail title",
             "text": "1:10", "source": "Detail 38 title"},
            {"document": "S001", "location": "abbreviations/notes",
             "text": "NTS = NOT TO SCALE; NOT DRAWN TO SCALE",
             "source": "S001 page 2"},
            {"document": "S401", "location": "title block",
             "text": "DO NOT SCALE IF IN DOUBT ASK",
             "source": "S401 page 12"},
        ],
        "page_size_conflict": (
            "The S401 title block is labelled A3, but the PDF page is A1 "
            "(841 x 594 mm).  The raster is 9934 x 7017 px, i.e. 300 dpi at "
            "A1, not A3."),
        "crop": {
            "normalized_box_top_origin": list(box_norm),
            "pixel_box": list(box),
            "width_px": crop.width,
            "height_px": crop.height,
        },
        "method": (
            "Fixed crop; dark-pixel projection profile (<100); contiguous "
            "vertical runs in x 150..600 with >=200 dark pixels; horizontal "
            "runs in y 700..1050 with >=500 dark pixels; strongest two runs "
            "each; centres used.  This is a finding aid, not an authorized "
            "fabrication measurement."),
        "detected_edges_px": {
            "vertical_runs": vertical_runs,
            "horizontal_runs": horizontal_runs,
            "vertical_centres": v_centers,
            "horizontal_centres": h_centers,
        },
        "measured_px": {
            "width": round(width_measured, 2),
            "visible_height": round(height_measured, 2),
        },
        "scale_fits": fits,
        "best_width_fit": best,
        "conclusion": (
            "The measured width is consistent with 1:10 at 300 dpi on the A1 "
            "page within about 0.3%, but the visible height is not (the lower "
            "plate edge is occluded), the sheet title block says 1:20, the "
            "sheet is labelled A3 while the page is A1, and the drawing says "
            "DO NOT SCALE.  Measurement is therefore not authorized for "
            "fabrication.  No hole position, weld length, member length or "
            "connection geometry is promoted from this study."),
        "measurement_authorized": False,
        "promoted_geometry": [],
        "limitations": [
            "Plate width is validated only against the explicit 250 "
            "designation; the designation is not a dimension line.",
            "Visible height is occluded by the 75x5 SHS/B16 member; full "
            "240 height cannot be validated.",
            "Scale statements conflict (1:10 vs 1:20; A3 vs A1).",
            "The drawing explicitly says DO NOT SCALE and NOT DRAWN TO SCALE.",
        ],
        "review_status": "PENDING_REVIEW",
        "confirmed": False,
    }


# ---------------------------------------------------------------------------
# evidence register
# ---------------------------------------------------------------------------


def _ref(ref_id: str, *, document: str, sheet: str, revision: str | None,
         page: int | None, crop: str | None, crop_sha: str | None,
         observed_text: str, evidence_kind: str,
         region: Mapping[str, Any] | None = None,
         note: str | None = None) -> dict:
    return {
        "ref_id": ref_id,
        "document": document,
        "sheet": sheet,
        "revision": revision,
        "page": page,
        "region": copy.deepcopy(region),
        "crop": crop,
        "crop_sha256": crop_sha,
        "observed_text": observed_text,
        "evidence_kind": evidence_kind,
        "note": note,
    }


def _field(field_id: str, field_name: str, mandatory_input: str,
           status: str, classification: str, proposed_value: Any,
           confidence: str, refs: list[dict], wording: str,
           limitations: list[str], human: bool, engineering: bool,
           previous: str, gap_ids: list[str], note: str) -> dict:
    if status not in FIELD_STATUSES:
        raise EvidenceError(f"invalid field status {status!r}")
    field = {
        "field_id": field_id,
        "field_name": field_name,
        "mandatory_input": mandatory_input,
        "mandatory": True,
        "component_id": SUBJECT_COMPONENT_ID,
        "status": status,
        "classification": classification,
        "proposed_value": copy.deepcopy(proposed_value),
        "confidence": confidence,
        "source_refs": copy.deepcopy(refs),
        "observed_wording": wording,
        "limitations": list(limitations),
        "human_confirmation_required": human,
        "engineering_confirmation_required": engineering,
        "previous_m1_28_status": previous,
        "gap_ids": list(gap_ids),
        "note": note,
    }
    field.update(_review_fields())
    return field


def build_fields(verified: Mapping[str, Any]) -> tuple[list[dict], dict]:
    model28 = verified["model28"]
    model27 = verified["model27"]
    subject = model28["subject"]
    detail = next(
        d for d in model27["structural_details"]
        if d["detail_id"] == SUBJECT_DETAIL_ID)
    connection = next(
        c for c in model27["connection_integration_register"]
        if c["integration_id"] == SUBJECT_CONNECTION_INTEGRATION_ID)
    component = next(
        c for c in model27["candidate_fabrication_component_register"]
        if c["component_id"] == SUBJECT_COMPONENT_ID)
    missing28 = {
        item["key"] for item in model28["evidence"]["missing"]}

    ref_s401 = _ref(
        "REF-S401-D38", document="SRC-PDF", sheet="S401", revision="E",
        page=12, crop="visual_evidence/source/S401-D38.png",
        crop_sha=EXPECTED_EVIDENCE_HASHES["d38_crop"],
        observed_text=subject["source_text"],
        evidence_kind="DIRECTLY_STATED",
        region=detail.get("source_region_normalized_top_origin"))
    ref_s401_annot = _ref(
        "REF-S401-D38-ANNOT", document="SRC-PDF", sheet="S401",
        revision="E", page=12,
        crop="visual_evidence/annotated/D38_bolt_endplate_annotated.png",
        crop_sha=None,
        observed_text=(
            "250x10 PL / 4 - M20 8.8/S BOLTS at the B15/89x6 SHS joint; "
            "250x240x10PL. END PLATE / 6 FWAR at the B17/B16 joint; no "
            "visible bolts or holes on the end plate."),
        evidence_kind="VISUALLY_OBSERVED",
        region=detail.get("source_region_normalized_top_origin"))
    ref_s001_abbrev = _ref(
        "REF-S001-ABBREV", document="SRC-PDF", sheet="S001",
        revision="05/16", page=2,
        crop="visual_evidence/source/S001_abbrev_full.png",
        crop_sha=None,
        observed_text=(
            "FWAR = FILLET WELD ALL ROUND; CRS = CENTRES; "
            "NTS = NOT TO SCALE"),
        evidence_kind="DIRECTLY_STATED",
        region={"x": 0.86, "y": 0.04, "w": 0.14, "h": 0.51})
    ref_s001_steel = _ref(
        "REF-S001-STEEL", document="SRC-PDF", sheet="S001",
        revision="05/16", page=2,
        crop="visual_evidence/source/S001_steelwork_notes.png",
        crop_sha=None,
        observed_text=(
            "STEELWORK: materials and workmanship to NZS 3404; welding to "
            "AS 1554.1 / NZS 3404 App D; bolts Mxx/8.8 high strength to "
            "AS 1252 fully tensioned; welds continuous single bevel butt or "
            "6mm continuous fillet unless noted otherwise; all connections "
            "to HERA R4-100 unless noted."),
        evidence_kind="GENERAL_NOTE",
        region={"x": 0.23, "y": 0.29, "w": 0.24, "h": 0.47})
    ref_s101_callout = _ref(
        "REF-S101-CALLOUT", document="SRC-PDF", sheet="S101",
        revision="F", page=4,
        crop="visual_evidence/annotated/S101_callout_annotated.png",
        crop_sha=None,
        observed_text=(
            "38/S401 callout with a visible leader terminating at the right "
            "end of the measured B15 occurrence S101-B15-01, at the "
            "B15/B16/B17 junction."),
        evidence_kind="VISUALLY_OBSERVED",
        region={"x": 0.645, "y": 0.2533, "w": 0.0098, "h": 0.0161})
    ref_s102_correction = _ref(
        "REF-S102-CORRECTION", document="SRC-PDF", sheet="S102",
        revision="F", page=5,
        crop="visual_evidence/annotated/S102_callout_correction.png",
        crop_sha=None,
        observed_text=(
            "M1.24 read 38/S401; M1.26 high-resolution re-read is 30/S401 "
            "with adjacent B8.  This is Detail 30, not Detail 38."),
        evidence_kind="DIRECTLY_STATED",
        region={"x": 0.4224, "y": 0.3289, "w": 0.0269, "h": 0.0122})
    ref_ledgers = _ref(
        "REF-LEDGERS",
        document="M1.25/M1.26/M1.27/M1.28 review ledgers",
        sheet="LEDGERS", revision=None, page=None, crop=None,
        crop_sha=None,
        observed_text=(
            "Each accepted ledger contains zero reviewer decisions: M1.25, "
            "M1.26, M1.27 and M1.28."),
        evidence_kind="DIRECTLY_STATED",
        note=("/tmp/m1_25/review_decisions.json; "
              "/tmp/m1_26/review_decisions.json; "
              "/tmp/m1_27/review_decisions.json; "
              "/tmp/m1_28/review_decisions.json — all decisions lists empty."))
    ref_grade_search = _ref(
        "REF-GRADE-SEARCH",
        document="S001/S401/S402/plans OCR and text search",
        sheet="MULTI", revision=None, page=None, crop=None,
        crop_sha=None,
        observed_text=(
            "No structural steel grade is stated.  The only GRADE hits are "
            "reinforcement GRADE 300E/500E; S001 names NZS 3404 for steelwork "
            "but no grade."),
        evidence_kind="ABSENCE_SEARCH")
    ref_length_search = _ref(
        "REF-LENGTH-SEARCH",
        document="S401/S402 and plan schedules",
        sheet="MULTI", revision=None, page=None, crop=None,
        crop_sha=None,
        observed_text=(
            "No member cut length or connection dimension is stated in the "
            "S401/S402 details or the plan schedules; the plans are not "
            "dimensioned and say DO NOT SCALE."),
        evidence_kind="ABSENCE_SEARCH")
    ref_measure = _ref(
        "REF-MEASUREMENT", document="SRC-PDF", sheet="S401",
        revision="E", page=12,
        crop="visual_evidence/annotated/measurement_plate_edges.png",
        crop_sha=None,
        observed_text=(
            "Plate outline measured as 290.5 px wide x 206 px visible high "
            "against a 250x240x10 designation; scale statements conflict "
            "and the drawing says DO NOT SCALE."),
        evidence_kind="MEASURED_REJECTED",
        region={"x": 0.69, "y": 0.71, "w": 0.12, "h": 0.15})

    def prev(key: str) -> str:
        return "MISSING" if key in missing28 else "PROVIDED"

    fields = [
        _field(
            "FIELD-01", "Member identities", "member_identity",
            "SUPPORTED", "DIRECTLY_STATED",
            {"marks": ["B15", "B16", "B17"],
             "sections": ["250UC73 (B15)", "250 SHS", "75x5 SHS"]},
            "HIGH", [ref_s401], "B15, B16 and B17 are written in Detail 38.",
            ["B16/B17 section bindings are schedule matches, not explicit "
             "detail text."],
            False, False, prev("member_identity"),
            ["DRW-GAP-D38-014"],
            "Member identities are explicit; the occurrence binding is "
            "assessed separately."),
        _field(
            "FIELD-02", "Component identity", "component_identity",
            "SUPPORTED", "DIRECTLY_STATED",
            {"component_id": SUBJECT_COMPONENT_ID,
             "designation": component.get("designation_text")},
            "HIGH", [ref_s401], "250x240x10 PL END PLATE",
            ["The component is one plate within the Detail 38 connection; it "
             "is not the whole connection."],
            False, False, prev("component_identity"),
            ["DRW-GAP-D38-014"],
            "Component identity is explicit."),
        _field(
            "FIELD-03", "Component outline / cut geometry",
            "component_outline_geometry",
            "EVIDENCE_AVAILABLE_REVIEW_REQUIRED", "VISUALLY_OBSERVED",
            {"shape": "RECTANGLE", "designation": "250x240x10",
             "presentation_outline": True,
             "fabrication_outline_confirmed": False,
             "visible_cutouts": "NONE VISIBLE",
             "lower_edge_occluded": True},
            "MODERATE", [ref_s401, ref_s401_annot, ref_measure],
            "250x240x10PL. END PLATE",
            ["The plate is drawn as a rectangle, but its lower edge is "
             "occluded by the 75x5 SHS/B16 member.",
             "No dimension lines define the outline; the designation is the "
             "only source of the three numbers.",
             "No cutouts are visible, but absence of visible cutouts is not a "
             "confirmed absence."],
            True, True, prev("component_outline_geometry"),
            ["DRW-GAP-D38-016"],
            "A rectangular presentation outline is supported; a measured "
            "fabrication outline still needs reviewer/engineering "
            "confirmation."),
        _field(
            "FIELD-04", "Component thickness", "component_outline_geometry",
            "EVIDENCE_AVAILABLE_REVIEW_REQUIRED", "DIRECTLY_STATED",
            {"third_designation_number": "10",
             "presented_as": "10 PL", "unit": None,
             "physical_thickness_confirmed": False},
            "MODERATE", [ref_s401, ref_measure],
            "250x240x10PL. END PLATE",
            ["The third number is read as a plate thickness by designation "
             "convention; no unit is stated in the detail callout.",
             "S001 note 4 uses 6mm fillet welds and the abbreviations list "
             "uses millimetres, but applying that unit to this designation "
             "requires confirmation."],
            True, True, prev("component_outline_geometry"),
            ["DRW-GAP-D38-015", "DRW-GAP-D38-016"],
            "10 is source text; the physical thickness and unit are not "
            "asserted."),
        _field(
            "FIELD-05", "Hole positions, gauge and edge distances",
            "hole_positions_and_diameters",
            "NOT_APPLICABLE_CANDIDATE_REVIEW_REQUIRED",
            "VISUALLY_OBSERVED",
            {"end_plate_holes": "NONE VISIBLE",
             "bolt_callout_allocation": "250x10 PL (candidate)",
             "hole_positions": None, "gauge": None,
             "edge_distances": None, "not_applicable_confirmed": False},
            "MODERATE", [ref_s401_annot, ref_measure],
            "250x10 PL 4 - M20 8.8/S BOLTS; 250x240x10PL. END PLATE 6 FWAR.",
            ["The 4 - M20 8.8/S bolts are grouped with the 250x10 PL at the "
             "left B15/89x6 SHS joint; the end plate has no visible bolts or "
             "holes.",
             "No hole positions, gauge or edge distances are dimensioned "
             "anywhere in Detail 38.",
             "The drawing says DO NOT SCALE, so the visible bolt circles "
             "cannot be measured for fabrication.",
             "The end plate holes may be not applicable only if a reviewer "
             "confirms the plate is welded and unbolted."],
            True, True, prev("hole_positions_and_diameters"),
            ["DRW-GAP-D38-003"],
            "Not-applicable is a candidate, not a confirmed conclusion.  The "
            "250x10 PL's holes remain unresolved for that other component."),
        _field(
            "FIELD-06", "Hole diameter", "hole_positions_and_diameters",
            "NOT_APPLICABLE_CANDIDATE_REVIEW_REQUIRED",
            "DIRECTLY_STATED",
            {"end_plate_hole_diameter": None,
             "bolt_designation": "M20",
             "bolt_designation_is_not_hole_diameter": True},
            "MODERATE", [ref_s401_annot],
            "4 - M20 8.8/S BOLTS",
            ["M20 is a bolt designation; it does not state a hole diameter.",
             "No hole diameter is stated for the end plate or the 250x10 PL."],
            True, True, prev("hole_positions_and_diameters"),
            ["DRW-GAP-D38-004"],
            "End-plate hole diameter is not applicable only if the plate is "
            "confirmed unbolted; the M20 bolt diameter is not a hole "
            "diameter."),
        _field(
            "FIELD-07", "Allocation of the four M20 8.8/S bolts",
            "bolt_component_association",
            "EVIDENCE_AVAILABLE_REVIEW_REQUIRED", "VISUALLY_OBSERVED",
            {"allocation": "FC-S401-D38-PLATES-01 (250x10 PL)",
             "end_plate_allocation": False,
             "end_plate_visible_bolts": "NONE",
             "confirmed": False},
            "HIGH", [ref_s401_annot],
            "250x10 PL 4 - M20 8.8/S BOLTS",
            ["The callout is visually grouped with the 250x10 PL at the "
             "B15/89x6 SHS joint.",
             "The 250x240x10 end plate has 6 FWAR and no visible bolts.",
             "No reviewer decision confirms the allocation."],
            True, False, prev("bolt_component_association"),
            ["DRW-GAP-D38-005"],
            "The bolts most likely belong to the 250x10 PL, not the end "
            "plate; this requires reviewer confirmation."),
        _field(
            "FIELD-08", "Weld location and extent (6 FWAR)",
            "weld_locations_and_extents",
            "EVIDENCE_AVAILABLE_REVIEW_REQUIRED", "DIRECTLY_STATED",
            {"weld_text": "6 FWAR",
             "weld_type": "FILLET WELD ALL ROUND",
             "weld_size_text": "6",
             "weld_size_interpretation": "6 mm continuous fillet "
                                         "(S001 note 4; requires review)",
             "location": "END PLATE perimeter",
             "extent": "ALL ROUND",
             "derived_weld_length_units": 980,
             "weld_length_approved": False},
            "MODERATE", [ref_s401, ref_s001_abbrev, ref_s001_steel],
            "250x240x10PL. END PLATE 6 FWAR.",
            ["FWAR is defined on S001 as FILLET WELD ALL ROUND.",
             "S001 note 4 defaults to 6mm continuous fillet unless noted "
             "otherwise; applying that default to Detail 38 requires "
             "engineering confirmation.",
             "The exact weld length (2 x (250+240) = 980 as-written units) is "
             "a derived quantity and is not approved."],
            True, True, prev("weld_locations_and_extents"),
            ["DRW-GAP-D38-006"],
            "The notation supports a 6mm fillet weld all round the end plate; "
            "exact joint geometry and weld length need review."),
        _field(
            "FIELD-09", "Material grade", "material_grade",
            "MISSING", "UNRESOLVED", None, "NONE",
            [ref_s001_steel, ref_s401, ref_grade_search],
            "STEELWORK materials and workmanship to NZS 3404; no grade is "
            "written.",
            ["S001 references NZS 3404 but does not name a steel grade.",
             "No grade is written on S401 Detail 38 or S402.",
             "A general standard reference is not a grade."],
            True, True, prev("material_grade"),
            ["DRW-GAP-D38-007"],
            "The material grade remains missing; engineering confirmation is "
            "required."),
        _field(
            "FIELD-10", "Member cut lengths", "member_lengths_and_connection_geometry",
            "MISSING", "UNRESOLVED", None, "NONE",
            [ref_s401, ref_measure, ref_length_search],
            "B15 250UC73; 250 SHS; 75x5 SHS; B17; B16 (no lengths)",
            ["No member length or cut length is written on Detail 38.",
             "The plan sheets are not dimensioned and say DO NOT SCALE."],
            True, True, prev("member_lengths_and_connection_geometry"),
            ["DRW-GAP-D38-008"],
            "Member lengths remain missing."),
        _field(
            "FIELD-11", "Measured connection geometry",
            "member_lengths_and_connection_geometry",
            "UNRESOLVED", "MEASURED_REJECTED", None, "NONE",
            [ref_measure, ref_s001_steel],
            "No dimensioned connection geometry; scale statements conflict; "
            "DO NOT SCALE.",
            ["The measurement study found a width consistent with 1:10 within "
             "about 0.3%, but the visible height was occluded and the scale "
             "statements conflict.",
             "The sheet says DO NOT SCALE and NOT DRAWN TO SCALE.",
             "No measured geometry is promoted."],
            True, True, prev("member_lengths_and_connection_geometry"),
            ["DRW-GAP-D38-009", "DRW-GAP-D38-012"],
            "Measured connection geometry remains unresolved; the "
            "measurement method was rejected."),
        _field(
            "FIELD-12", "Plan occurrence and location binding",
            "occurrence_binding",
            "EVIDENCE_AVAILABLE_REVIEW_REQUIRED", "VISUALLY_OBSERVED",
            {"primary_occurrence_id": "S101-B15-01",
             "candidate_occurrence_ids": [
                 "S101-B15-01", "S101-B16-01", "S101-B17-01"],
             "sheet": "S101", "page": 4, "revision": "F",
             "grid": {"vertical": "J", "horizontal": "3"},
             "callout_id": "S101-DET-02",
             "callout_read": "38/S401",
             "leader_visible": True,
             "leader_endpoint": "right end of measured S101-B15-01",
             "confirmed": False,
             "excluded_callout": {
                 "callout_id": "S102-DET-11",
                 "m1_24_read": "38/S401",
                 "m1_26_reread": "30/S401",
                 "corrected_detail": "S401-D30",
                 "excluded_from_d38": True}},
            "MODERATE", [ref_s101_callout, ref_s102_correction],
            "38/S401 callout with a leader to the B15/B16/B17 junction.",
            ["The leader termination is a visual observation against the "
             "measured B15 endpoint; the drawing does not print an occurrence "
             "ID.",
             "The callout is PENDING_REVIEW in M1.25/M1.26.",
             "S102-DET-11 is a corrected 30/S401 read and must not be used "
             "for D38."],
            True, False, prev("occurrence_binding"),
            ["DRW-GAP-D38-001", "DRW-GAP-D38-002"],
            "A specific occurrence candidate is supported by a visible "
            "leader, but it is not confirmed."),
        _field(
            "FIELD-13", "Quantity and fabrication mark",
            "quantity_and_fabrication_marks",
            "MISSING", "UNRESOLVED", None, "NONE",
            [ref_s401, ref_s101_callout],
            "No quantity and no fabrication mark are written.",
            ["The component ID is a SteelSpec identifier, not a source "
             "fabrication mark.",
             "Quantity depends on the occurrence binding and on whether the "
             "detail is typical."],
            True, True, prev("quantity_and_fabrication_marks"),
            ["DRW-GAP-D38-013"],
            "Quantity and fabrication mark remain missing."),
        _field(
            "FIELD-14", "Defined view type and verified engineering scale",
            "view_definition_and_engineering_scale",
            "UNRESOLVED", "MEASURED_REJECTED", None, "NONE",
            [ref_s401, ref_measure, ref_s001_steel],
            "DETAIL 38 / 1:10; S401 title block SCALE 1:20; S001 NOT DRAWN TO "
            "SCALE; S401 DO NOT SCALE IF IN DOUBT ASK.",
            ["Detail 38 prints 1:10; the S401 title block prints 1:20.",
             "The title block is labelled A3 but the PDF page is A1.",
             "The sheet says DO NOT SCALE / NOT DRAWN TO SCALE.",
             "The view type is not labelled; it is an unlabelled detail view.",
             "The measurement study is not authorized."],
            True, True, prev("view_definition_and_engineering_scale"),
            ["DRW-GAP-D38-012", "DRW-GAP-D38-015"],
            "View type and engineering scale remain unresolved."),
        _field(
            "FIELD-15", "Reviewer confirmation",
            "reviewer_confirmation",
            "MISSING", "UNRESOLVED", None, "NONE",
            [ref_ledgers],
            "No human reviewer decision exists in any ledger.",
            ["M1.25, M1.26, M1.27 and M1.28 ledgers contain zero decisions.",
             "No reviewer identity, timestamp or rationale exists for this "
             "evidence closure."],
            True, False, prev("reviewer_confirmation"),
            ["DRW-GAP-D38-014"],
            "Reviewer confirmation remains missing; no decision is simulated."),
    ]
    return fields, {
        "missing_m1_28": sorted(missing28),
        "refs": {
            "s401": ref_s401,
            "s401_annot": ref_s401_annot,
            "s001_abbrev": ref_s001_abbrev,
            "s001_steel": ref_s001_steel,
            "s101_callout": ref_s101_callout,
            "s102_correction": ref_s102_correction,
            "measurement": ref_measure,
        },
    }


def build_findings(verified: Mapping[str, Any], fields: list[dict],
                   study: dict) -> list[dict]:
    refs = {
        "s401": next(ref for field in fields for ref in field["source_refs"]
                     if ref["ref_id"] == "REF-S401-D38"),
        "s401_annot": next(ref for field in fields for ref in field["source_refs"]
                           if ref["ref_id"] == "REF-S401-D38-ANNOT"),
        "s001_abbrev": next(ref for field in fields for ref in field["source_refs"]
                            if ref["ref_id"] == "REF-S001-ABBREV"),
        "s001_steel": next(ref for field in fields for ref in field["source_refs"]
                           if ref["ref_id"] == "REF-S001-STEEL"),
        "s101_callout": next(ref for field in fields for ref in field["source_refs"]
                             if ref["ref_id"] == "REF-S101-CALLOUT"),
        "s102_correction": next(ref for field in fields for ref in field["source_refs"]
                                if ref["ref_id"] == "REF-S102-CORRECTION"),
        "measurement": next(ref for field in fields for ref in field["source_refs"]
                            if ref["ref_id"] == "REF-MEASUREMENT"),
        "grade_search": next(ref for field in fields for ref in field["source_refs"]
                             if ref["ref_id"] == "REF-GRADE-SEARCH"),
        "length_search": next(ref for field in fields for ref in field["source_refs"]
                              if ref["ref_id"] == "REF-LENGTH-SEARCH"),
    }

    def finding(fid: str, title: str, status: str, proposed: Any,
                confidence: str, refs_in: list[dict], rationale: str,
                limitations: list[str], human: bool, engineering: bool,
                field_ids: list[str]) -> dict:
        item = {
            "finding_id": fid,
            "title": title,
            "status": status,
            "proposed_value": copy.deepcopy(proposed),
            "confidence": confidence,
            "source_refs": copy.deepcopy(refs_in),
            "rationale": rationale,
            "limitations": list(limitations),
            "human_confirmation_required": human,
            "engineering_confirmation_required": engineering,
            "related_field_ids": field_ids,
        }
        item.update(_review_fields())
        return item

    return [
        finding(
            "CF-01", "S101 38/S401 callout binds to the B15/B16/B17 junction",
            "CANDIDATE_REVIEW_REQUIRED",
            {"primary_occurrence_id": "S101-B15-01",
             "candidate_occurrence_ids": [
                 "S101-B15-01", "S101-B16-01", "S101-B17-01"],
             "grid": {"vertical": "J", "horizontal": "3"},
             "callout_id": "S101-DET-02",
             "verified_read": "38/S401",
             "leader_visible": True,
             "confirmed": False},
            "MODERATE", [refs["s101_callout"]],
            "The S101 callout has a visible leader terminating at the right "
            "end of the measured B15-01 line, at the B15/B16/B17 junction.  "
            "M1.26 verified the 38/S401 read by high-resolution crop.",
            ["Leader termination is a visual observation, not a printed "
             "occurrence ID.",
             "The callout remains PENDING_REVIEW in M1.25/M1.26.",
             "B15-01 is a measured visible line, not a physical member end."],
            True, False,
            ["FIELD-12", "FIELD-13"]),
        finding(
            "CF-02", "The four M20 8.8/S bolts belong to the 250x10 PL, not "
                     "the 250x240x10 end plate",
            "CANDIDATE_REVIEW_REQUIRED",
            {"bolt_callout": "4 - M20 8.8/S BOLTS",
             "allocated_to": "FC-S401-D38-PLATES-01 (250x10 PL)",
             "end_plate_allocation": False,
             "end_plate_visible_bolts": "NONE",
             "confirmed": False},
            "HIGH", [refs["s401_annot"]],
            "The bolt callout sits at the left B15/89x6 SHS joint with the "
            "250x10 PL.  The 250x240x10 end plate is at the B17/B16 joint and "
            "carries 6 FWAR; no bolts or holes are visible on it.",
            ["Visual grouping is not a printed allocation statement.",
             "A reviewer must confirm that the end plate is welded and "
             "unbolted before the end-plate hole fields become not "
             "applicable."],
            True, False,
            ["FIELD-05", "FIELD-06", "FIELD-07"]),
        finding(
            "CF-03", "6 FWAR = 6 mm fillet weld all round the end plate",
            "CANDIDATE_REVIEW_REQUIRED",
            {"weld_text": "6 FWAR",
             "weld_type": "FILLET WELD ALL ROUND",
             "weld_size": "6",
             "weld_size_interpretation": "6 mm continuous fillet "
                                         "(S001 note 4 default)",
             "location": "end plate perimeter",
             "extent": "all round",
             "derived_weld_length_units": 980,
             "weld_length_approved": False,
             "confirmed": False},
            "MODERATE", [refs["s401"], refs["s001_abbrev"],
                         refs["s001_steel"]],
            "S001 defines FWAR as FILLET WELD ALL ROUND and states a default "
            "of 6mm continuous fillet welds unless noted otherwise.  Detail "
            "38 prints 6 FWAR on the end plate.",
            ["The S001 default is a general note; applying it to Detail 38 "
             "requires engineering confirmation.",
             "The exact weld joint and length are not dimensioned; 980 is a "
             "derived candidate only."],
            True, True,
            ["FIELD-08"]),
        finding(
            "CF-04", "S102-DET-11 is 30/S401, not 38/S401",
            "CORRECTION_SUPPORTED_REVIEW_REQUIRED",
            {"callout_id": "S102-DET-11",
             "m1_24_read": "38/S401",
             "m1_26_reread": "30/S401",
             "corrected_detail": "S401-D30",
             "exclude_from_d38": True,
             "verified_d38_callouts": ["S101-DET-02"]},
            "HIGH", [refs["s102_correction"]],
            "M1.26 re-read the S102 callout at high resolution as 30/S401 "
            "with adjacent member B8.  M1.27 preserves both readings and "
            "records NUMBER_DISAGREES.",
            ["M1.24's 38/S401 reading is preserved, not erased.",
             "The corrected read still requires reviewer confirmation before "
             "it is used as review evidence."],
            True, False,
            ["FIELD-12"]),
        finding(
            "CF-05", "General steelwork notes and abbreviations",
            "GENERAL_NOTE_REFERENCE_REVIEW_REQUIRED",
            {"documents": ["S001 rev 05/16"],
             "references": ["NZS 3404", "AS 1554.1",
                            "AS 1252", "HERA R4-100"],
             "abbreviations": {"FWAR": "FILLET WELD ALL ROUND",
                               "CRS": "CENTRES", "NTS": "NOT TO SCALE"},
             "default_weld": "6mm continuous fillet unless noted otherwise",
             "material_grade": None,
             "application_to_d38": "REQUIRES ENGINEERING CONFIRMATION"},
            "HIGH", [refs["s001_abbrev"], refs["s001_steel"]],
            "S001 provides the general steelwork specification, bolt and weld "
            "standards, the FWAR definition and the 6mm default.  It does not "
            "state a steel grade.",
            ["The notes are general, not Detail 38-specific.",
             "No grade is stated; NZS 3404 is a standard reference, not a "
             "grade.",
             "The notes must not be used to fill the grade or geometry."],
            True, True,
            ["FIELD-08", "FIELD-09"]),
        finding(
            "CF-06", "Measurement method investigated and rejected",
            "REJECTED_NOT_AUTHORIZED",
            {"study_id": "MS-01",
             "measurement_authorized": False,
             "best_width_fit": study["best_width_fit"],
             "visible_height_error_pct": [
                 item["height_error_pct"] for item in study["scale_fits"]],
             "promoted_geometry": [],
             "reason": "conflicting scale statements; A3/A1 page conflict; "
                       "occluded height; DO NOT SCALE"},
            "HIGH", [refs["measurement"]],
            "The plate width is consistent with 1:10 within about 0.3%, but "
            "the visible height is occluded, the sheet title block says 1:20, "
            "the sheet is labelled A3 while the PDF page is A1, and the "
            "drawing says DO NOT SCALE.",
            ["No hole position, weld length, member length or connection "
             "geometry is promoted.",
             "The study is a finding aid, not fabrication evidence."],
            True, False,
            ["FIELD-11", "FIELD-14"]),
        finding(
            "CF-07", "The end plate has no visible holes or bolts",
            "CANDIDATE_REVIEW_REQUIRED",
            {"end_plate_visible_holes": "NONE",
             "end_plate_visible_bolts": "NONE",
             "weld_present": "6 FWAR",
             "bolts_allocated_elsewhere": "250x10 PL",
             "confirmed": False},
            "MODERATE", [refs["s401_annot"]],
            "The 250x240x10 end plate at the B17/B16 joint is a plain plate "
            "with a 6 FWAR note; the visible bolts are on the left 250x10 PL.",
            ["Absence of visible holes is not a confirmed absence of holes.",
             "A reviewer must confirm the plate is welded and unbolted."],
            True, False,
            ["FIELD-05", "FIELD-06", "FIELD-07"]),
        finding(
            "CF-08", "No steel grade appears anywhere in the accepted set",
            "MISSING",
            {"material_grade": None,
             "standard_reference": "NZS 3404",
             "grade_stated": False},
            "HIGH", [refs["s001_steel"], refs["s401"],
                     refs["grade_search"]],
            "S001 names NZS 3404 for materials and workmanship, but no grade "
            "is written on S001, S401, S402 or the plan sheets.",
            ["A standard reference cannot be promoted to a grade.",
             "Engineering confirmation is required."],
            True, True,
            ["FIELD-09"]),
        finding(
            "CF-09", "View type and scale remain unresolved",
            "UNRESOLVED",
            {"view_type": "UNLABELLED_DETAIL_VIEW",
             "detail_scale_text": "1:10",
             "sheet_scale_text": "1:20",
             "sheet_size_text": "A3",
             "pdf_page_size": "A1 841x594 mm",
             "do_not_scale_notes": ["S001 NOT DRAWN TO SCALE",
                                    "S401 DO NOT SCALE IF IN DOUBT ASK"],
             "verified_scale": None},
            "HIGH", [refs["measurement"], refs["s001_steel"],
                     refs["s401"]],
            "The view type is not labelled; Detail 38 says 1:10, the S401 "
            "title block says 1:20, the PDF page is A1 while the sheet block "
            "says A3, and the drawing says DO NOT SCALE.",
            ["No scale is verified for measurement.",
             "The measurement study is rejected."],
            True, True,
            ["FIELD-14"]),
    ]


# ---------------------------------------------------------------------------
# gate
# ---------------------------------------------------------------------------


def effective_field_status(field: Mapping[str, Any]) -> str:
    if field.get("confirmed") and field.get("reviewed_status") in \
            FIELD_STATUSES:
        return field["reviewed_status"]
    return field["status"]


def gate_for_fields(fields: list[Mapping[str, Any]],
                    decisions: list[Mapping[str, Any]] | None = None) -> dict:
    by_input: dict[str, list[dict]] = {}
    for field in fields:
        by_input.setdefault(field["mandatory_input"], []).append(field)
    # Status precedence: missing/unresolved dominate; then candidate review;
    # then supported.
    precedence = {
        "UNRESOLVED": 0,
        "REJECTED_MEASUREMENT": 0,
        "MISSING": 1,
        "NOT_APPLICABLE_CANDIDATE_REVIEW_REQUIRED": 2,
        "EVIDENCE_AVAILABLE_REVIEW_REQUIRED": 3,
        "SUPPORTED": 4,
    }
    by_input_status = {}
    for key, items in by_input.items():
        statuses = [effective_field_status(item) for item in items]
        by_input_status[key] = min(statuses, key=lambda s: precedence[s])
    missing = [key for key, status in by_input_status.items()
               if status in ("MISSING", "UNRESOLVED",
                             "REJECTED_MEASUREMENT")]
    review_required = [
        key for key, status in by_input_status.items()
        if status in ("EVIDENCE_AVAILABLE_REVIEW_REQUIRED",
                      "NOT_APPLICABLE_CANDIDATE_REVIEW_REQUIRED")]
    supported = [key for key, status in by_input_status.items()
                 if status == "SUPPORTED"]
    decisions = decisions or []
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
            "All defined inputs have traceable evidence and reviewer "
            "decisions.  Eligibility for engineering review is not "
            "engineering approval or fabrication readiness.")
    return {
        "gate_id": GATE_ID,
        "outcome": outcome,
        "reason": reason,
        "by_mandatory_input": by_input_status,
        "missing_or_unresolved_inputs": missing,
        "review_required_inputs": review_required,
        "supported_inputs": supported,
        "decision_count": len(decisions),
        "reviewer_confirmation_present": bool(decisions),
        "eligible_for_engineering_review":
            outcome == "ELIGIBLE_FOR_ENGINEERING_REVIEW",
        "engineering_approval": False,
        "fabrication_ready": False,
        "fabrication_drawing_allowed": False,
        "note": (
            "Eligibility for engineering review is not engineering approval "
            "and not fabrication readiness."),
    }


# ---------------------------------------------------------------------------
# model
# ---------------------------------------------------------------------------


def empty_ledger() -> dict:
    ledger = {
        "schema": DECISION_SCHEMA,
        "version": DECISION_VERSION,
        "ledger_id": "M1.29-UNREVIEWED",
        "created_at_utc": None,
        "reviewer": None,
        "status": "NO_HUMAN_DECISIONS_RECORDED",
        "decisions": [],
    }
    ledger["fingerprint"] = ledger_fingerprint(ledger)
    return ledger


def build_model(verified: Mapping[str, Any] | None = None,
                generated_at_utc: str | None = None,
                decisions_path: str | Path | None = None) -> dict:
    verified = verified or load_and_verify_inputs()
    model28 = verified["model28"]
    fields, context = build_fields(verified)
    study = measurement_study()
    findings = build_findings(verified, fields, study)
    ledger = empty_ledger()
    gate = gate_for_fields(fields, [])
    before_after = _before_after(model28, fields, gate)
    review_targets = _review_targets(fields, findings, study)
    separation = {
        "MACHINE_OBSERVATION": {
            "count": sum(len(field["source_refs"]) for field in fields),
            "note": "Source readings and visual observations with document, "
                    "sheet, revision, page and crop references.",
        },
        "CANDIDATE_EVIDENCE": {
            "count": sum(
                1 for field in fields
                if field["status"] in (
                    "EVIDENCE_AVAILABLE_REVIEW_REQUIRED",
                    "NOT_APPLICABLE_CANDIDATE_REVIEW_REQUIRED"))
            + sum(1 for finding in findings
                  if finding["status"] in (
                      "CANDIDATE_REVIEW_REQUIRED",
                      "CORRECTION_SUPPORTED_REVIEW_REQUIRED",
                      "GENERAL_NOTE_REFERENCE_REVIEW_REQUIRED")),
            "note": "Candidate evidence remains PENDING_REVIEW.",
        },
        "REJECTED_MEASUREMENT": {
            "count": sum(1 for field in fields
                         if field["status"] == "REJECTED_MEASUREMENT")
            + sum(1 for finding in findings
                  if finding["status"] == "REJECTED_NOT_AUTHORIZED"),
            "note": "Measurement study investigated and rejected.",
        },
        "REVIEWER_DECISION": {
            "count": len(ledger.get("decisions") or []),
            "reviewers": sorted({
                d.get("reviewer") for d in ledger.get("decisions") or []
                if d.get("reviewer")}),
        },
        "CONFIRMED_EVIDENCE": {
            "count": sum(1 for field in fields if field.get("confirmed")),
            "note": "Reviewer-confirmed evidence only; not engineering "
                    "approval.",
        },
        "ENGINEERING_APPROVAL": {
            "value": False,
            "note": "Never inferred.",
        },
    }
    accounting = {
        "field_count": len(fields),
        "fields_supported": sum(1 for field in fields
                                if field["status"] == "SUPPORTED"),
        "fields_candidate_review_required": sum(
            1 for field in fields
            if field["status"] == "EVIDENCE_AVAILABLE_REVIEW_REQUIRED"),
        "fields_not_applicable_candidate": sum(
            1 for field in fields
            if field["status"] ==
            "NOT_APPLICABLE_CANDIDATE_REVIEW_REQUIRED"),
        "fields_missing": sum(1 for field in fields
                              if field["status"] == "MISSING"),
        "fields_unresolved": sum(1 for field in fields
                                 if field["status"] == "UNRESOLVED"),
        "candidate_findings": len(findings),
        "source_refs": sum(len(field["source_refs"]) for field in fields),
        "measurement_authorized": study["measurement_authorized"],
        "promoted_geometry_count": len(study["promoted_geometry"]),
        "reviewer_decisions": len(ledger.get("decisions") or []),
        "reviewers": sorted({
            d.get("reviewer") for d in ledger.get("decisions") or []
            if d.get("reviewer")}),
        "gate_outcome": gate["outcome"],
        "engineering_approval": False,
        "fabrication_ready": False,
        "a007_assy_fabs_ga_used": False,
    }
    model = {
        "schema": SCHEMA,
        "version": VERSION,
        "milestone": MILESTONE,
        "generated_at_utc": generated_at_utc or _now(),
        "source": copy.deepcopy(verified["source"]),
        "input_m1_28": copy.deepcopy(verified["m1_28"]),
        "input_m1_27": copy.deepcopy(verified["m1_27"]),
        "input_chain": {
            "m1_28_fingerprint": EXPECTED_M1_28["fingerprint"],
            "m1_27_fingerprint": EXPECTED_M1_27["fingerprint"],
            "m1_26_fingerprint": m127.EXPECTED_INPUTS["m1_26"][
                "fingerprint"],
            "m1_25_fingerprint": m127.EXPECTED_INPUTS["m1_25"][
                "fingerprint"],
            "m1_24_fingerprint": m127.EXPECTED_INPUTS["m1_24"][
                "fingerprint"],
            "m1_23_fingerprint": m127.EXPECTED_INPUTS["m1_23"][
                "fingerprint"],
            "a007_assy_fabs_ga_used": False,
        },
        "subject": {
            "component_id": SUBJECT_COMPONENT_ID,
            "detail_id": SUBJECT_DETAIL_ID,
            "connection_id": SUBJECT_CONNECTION_ID,
            "connection_integration_id":
                SUBJECT_CONNECTION_INTEGRATION_ID,
            "assembly_id": SUBJECT_ASSEMBLY_ID,
            "member_marks": list(SUBJECT_MARKS),
            "designation": "250x240x10 PL END PLATE",
            "previous_m1_28_status": model28.get("drawing_status"),
            "previous_m1_28_pdf_sha256": EXPECTED_M1_28["pdf_sha256"],
        },
        "evidence_documents": {
            "source": copy.deepcopy(verified["source"]),
            "s401": copy.deepcopy(verified["evidence_files"]["s401_page"]),
            "s001": copy.deepcopy(verified["evidence_files"]["s001_page"]),
            "s101": copy.deepcopy(verified["evidence_files"]["s101_page"]),
            "s102": copy.deepcopy(verified["evidence_files"]["s102_page"]),
            "d38_crop": copy.deepcopy(
                verified["evidence_files"]["d38_crop"]),
            "prohibited_documents": {
                "A007": "not used",
                "ASSY": "not used",
                "FABS": "not used",
                "GA": "not used",
            },
        },
        "field_register": fields,
        "candidate_findings": findings,
        "measurement_study": study,
        "before_after_m1_28": before_after,
        "readiness": {
            "gate": gate,
            "field_status_by_mandatory_input":
                gate["by_mandatory_input"],
            "supported_fields": gate["supported_inputs"],
            "review_required_fields": gate["review_required_inputs"],
            "missing_or_unresolved_fields":
                gate["missing_or_unresolved_inputs"],
            "engineering_approval": False,
            "fabrication_ready": False,
            "fabrication_drawing_allowed": False,
            "eligible_for_engineering_review":
                gate["eligible_for_engineering_review"],
        },
        "review": {
            "schema": "steelspec-detail38-evidence-review-1",
            "version": VERSION,
            "status_vocabulary": copy.deepcopy(STATUS_VOCABULARY),
            "status_separation": separation,
            "inputs": {
                "m1_25": {"decision_count": 0},
                "m1_26": {"decision_count": 0},
                "m1_27": {"decision_count": 0},
                "m1_28": {"decision_count": 0},
            },
            "m1_29_ledger": copy.deepcopy(ledger),
            "target_index": review_targets,
            "decision_count": len(ledger.get("decisions") or []),
            "reviewers": sorted({
                d.get("reviewer") for d in ledger.get("decisions") or []
                if d.get("reviewer")}),
            "confirmed_evidence_count": sum(
                1 for field in fields if field.get("confirmed")),
            "engineering_approval": False,
            "fabrication_ready": False,
            "statement": (
                "Machine observations, candidate evidence, reviewer "
                "decisions, confirmed evidence and engineering approval are "
                "separate.  A reviewer decision is not engineering approval."),
        },
        "safety": {
            "database_writes": False,
            "migrations": False,
            "deployment": False,
            "commit_or_push": False,
            "a007_assy_fabs_ga_used": False,
            "prior_artifacts_modified": False,
            "existing_work_modified": False,
            "note": (
                "M1.29 reads accepted artifacts and source crops only; it "
                "writes new files under /tmp/m1_29 and new repository "
                "evidence-closure files."),
        },
        "limitations": [
            "No steel grade is stated anywhere in the accepted drawing set.",
            "No member cut lengths or measured connection geometry are "
            "dimensioned.",
            "The end plate has no visible holes or bolts; the 4 - M20 8.8/S "
            "bolts are visually allocated to the 250x10 PL, subject to review.",
            "6 FWAR is defined by S001 as FILLET WELD ALL ROUND; the 6mm "
            "continuous fillet default is a general note.",
            "The S101 callout has a visible leader to the B15/B16/B17 "
            "junction; the occurrence binding remains a candidate.",
            "S102-DET-11 is a corrected 30/S401 read, not a D38 callout.",
            "The printed scales conflict and the drawing says DO NOT SCALE; "
            "the measurement study is rejected and promotes no geometry.",
            "No human reviewer is available; every candidate remains "
            "PENDING_REVIEW.",
            "Engineering approval and fabrication readiness remain false.",
        ],
        "accounting": accounting,
        "engineering_approval": False,
        "fabrication_ready": False,
    }
    model["fingerprint"] = model_fingerprint(model)
    if decisions_path is not None:
        supplied = _load(decisions_path)
        supplied.setdefault("schema", DECISION_SCHEMA)
        supplied.setdefault("version", DECISION_VERSION)
        supplied.setdefault("ledger_id", "M1.29-REVIEW")
        supplied.setdefault(
            "status",
            "HUMAN_DECISIONS_RECORDED" if supplied.get("decisions")
            else "NO_HUMAN_DECISIONS_RECORDED")
        supplied["fingerprint"] = ledger_fingerprint(supplied)
        problems = validate_decision_ledger(supplied, model)
        model["review_ledger_validation"] = {
            "valid": not problems, "problems": problems}
        if problems:
            raise EvidenceError(
                "review ledger is invalid: " + "; ".join(problems[:5]))
        apply_decisions(model, supplied)
        model["before_after_m1_28"] = _before_after(
            model28, model["field_register"],
            model["readiness"]["gate"])
        model["fingerprint"] = model_fingerprint(model)
    return model


def fill_crop_hashes(model: dict, root: str | Path) -> dict:
    """Fill ``crop_sha256`` from the package evidence tree and re-freeze."""
    root = Path(root)
    for field in model.get("field_register") or []:
        for ref in field.get("source_refs") or []:
            crop = ref.get("crop")
            if crop and (root / crop).exists():
                ref["crop_sha256"] = sha256_file(root / crop)
    for finding in model.get("candidate_findings") or []:
        for ref in finding.get("source_refs") or []:
            crop = ref.get("crop")
            if crop and (root / crop).exists():
                ref["crop_sha256"] = sha256_file(root / crop)
    model["fingerprint"] = model_fingerprint(model)
    return model


def _review_targets(fields: list[Mapping[str, Any]],
                    findings: list[Mapping[str, Any]],
                    study: Mapping[str, Any]) -> list[dict]:
    targets = [
        {"target_type": "EVIDENCE_FIELD",
         "target_id": field["field_id"],
         "review_status": field["review_status"],
         "confirmed": field["confirmed"]} for field in fields]
    targets += [
        {"target_type": "CANDIDATE_FINDING",
         "target_id": finding["finding_id"],
         "review_status": finding["review_status"],
         "confirmed": finding["confirmed"]} for finding in findings]
    targets += [
        {"target_type": "MEASUREMENT_METHOD",
         "target_id": study["study_id"],
         "review_status": study["review_status"],
         "confirmed": study["confirmed"]},
        {"target_type": "READINESS_GATE",
         "target_id": GATE_ID,
         "review_status": "PENDING_REVIEW",
         "confirmed": False},
    ]
    return targets


def _before_after(model28: Mapping[str, Any], fields: list[Mapping[str, Any]],
                  gate: Mapping[str, Any]) -> dict:
    missing28 = {
        item["key"] for item in model28["evidence"]["missing"]}
    keys = list(MANDATORY_FIELDS)
    rows = []
    for key in keys:
        status28 = "MISSING" if key in missing28 else "PROVIDED"
        status29 = gate["by_mandatory_input"].get(key)
        rows.append({
            "mandatory_input": key,
            "m1_28_status": status28,
            "m1_29_status": status29,
        })
    changed = [
        row for row in rows
        if row["m1_28_status"] != row["m1_29_status"]]
    moved_to_candidate = [
        row for row in changed
        if row["m1_29_status"] in (
            "EVIDENCE_AVAILABLE_REVIEW_REQUIRED",
            "NOT_APPLICABLE_CANDIDATE_REVIEW_REQUIRED")]
    still_missing = [
        row for row in rows
        if row["m1_29_status"] in ("MISSING", "UNRESOLVED",
                                   "REJECTED_MEASUREMENT")]
    return {
        "m1_28_gate": model28["readiness"]["gate"]["decision"],
        "m1_29_gate": gate["outcome"],
        "rows": rows,
        "changed_count": len(changed),
        "moved_to_candidate_review_required": moved_to_candidate,
        "still_missing_or_unresolved": still_missing,
        "summary": {
            "fields_supported": sum(
                1 for row in rows
                if row["m1_29_status"] == "SUPPORTED"),
            "fields_candidate_review_required": sum(
                1 for row in rows
                if row["m1_29_status"] in (
                    "EVIDENCE_AVAILABLE_REVIEW_REQUIRED",
                    "NOT_APPLICABLE_CANDIDATE_REVIEW_REQUIRED")),
            "fields_missing_or_unresolved": len(still_missing),
            "gate_changed": model28["readiness"]["gate"]["decision"] !=
                            gate["outcome"],
        },
    }


# ---------------------------------------------------------------------------
# decisions
# ---------------------------------------------------------------------------


def _target_maps(model: Mapping[str, Any]) -> dict[str, set[str]]:
    return {
        "EVIDENCE_FIELD": {
            field["field_id"] for field in model.get(
                "field_register") or []},
        "CANDIDATE_FINDING": {
            finding["finding_id"] for finding in model.get(
                "candidate_findings") or []},
        "MEASUREMENT_METHOD": {
            (model.get("measurement_study") or {}).get("study_id")},
        "READINESS_GATE": {GATE_ID},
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
    fields = {field["field_id"]: field for field in
              model.get("field_register") or []}
    findings = {finding["finding_id"]: finding for finding in
                model.get("candidate_findings") or []}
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
        if target_type == "EVIDENCE_FIELD":
            field = fields.get(target_id) or {}
            if decision in ("CONFIRM", "CORRECT"):
                if not isinstance(approved, Mapping) or \
                        approved.get("status") not in FIELD_STATUSES:
                    problems.append(
                        f"{label}: approved evidence status is invalid")
                elif approved.get("status") in (
                        "SUPPORTED", "NOT_APPLICABLE_CONFIRMED") and \
                        not field.get("source_refs"):
                    problems.append(
                        f"{label}: a supported/not-applicable field needs "
                        "source evidence")
            if approved and isinstance(approved, Mapping):
                if approved.get("hole_positions") or \
                        approved.get("member_length") or \
                        approved.get("weld_length_approved") is True:
                    problems.append(
                        f"{label}: geometry values may not be fabricated by "
                        "a reviewer decision")
        if target_type == "CANDIDATE_FINDING":
            finding = findings.get(target_id) or {}
            if decision in ("CONFIRM", "CORRECT"):
                if not isinstance(approved, Mapping) or not (
                        approved.get("finding_status") in FINDING_STATUSES
                        or approved.get("proposed_value") is not None):
                    problems.append(
                        f"{label}: approved finding value is invalid")
                if finding.get("finding_id") == "CF-06" and approved.get(
                        "measurement_authorized") is True:
                    problems.append(
                        f"{label}: the rejected measurement may not be "
                        "authorized")
        if target_type == "MEASUREMENT_METHOD":
            if isinstance(approved, Mapping) and approved.get(
                    "measurement_authorized") is True:
                problems.append(
                    f"{label}: measurement may not be authorized while the "
                    "source says DO NOT SCALE")
        if target_type == "READINESS_GATE":
            if decision in ("CONFIRM", "CORRECT") and not isinstance(
                    approved, Mapping):
                problems.append(f"{label}: gate review value is required")
    return problems


def apply_decisions(model: dict, ledger: Mapping[str, Any]) -> None:
    by_target: dict[tuple[str, str], list[dict]] = {}
    for event in ledger.get("decisions") or []:
        by_target.setdefault(
            (event.get("target_type"), event.get("target_id")),
            []).append(event)

    def apply(records: list[dict], target_type: str, key: str) -> None:
        for record in records:
            events = by_target.get((target_type, record.get(key)))
            if not events:
                continue
            events = sorted(events, key=lambda e: e.get(
                "reviewed_at_utc", ""))
            latest = events[-1]
            record["review_history"] = copy.deepcopy(events)
            record["review_decision"] = copy.deepcopy(latest)
            record["reviewed_value"] = copy.deepcopy(
                latest.get("approved_value"))
            record["review_status"] = DECISION_STATUS_MAP.get(
                latest.get("decision"), "UNRESOLVED")
            record["confirmed"] = latest.get("decision") in (
                "CONFIRM", "CORRECT")
            approved = latest.get("approved_value")
            if target_type == "EVIDENCE_FIELD" and isinstance(
                    approved, Mapping) and approved.get("status"):
                record["reviewed_status"] = approved["status"]
            if target_type == "CANDIDATE_FINDING" and isinstance(
                    approved, Mapping) and approved.get("finding_status"):
                record["reviewed_status"] = approved["finding_status"]
            if target_type == "MEASUREMENT_METHOD" and isinstance(
                    approved, Mapping):
                record["measurement_authorized"] = False

    apply(model.get("field_register") or [], "EVIDENCE_FIELD", "field_id")
    apply(model.get("candidate_findings") or [], "CANDIDATE_FINDING",
          "finding_id")
    apply([model.get("measurement_study") or {}], "MEASUREMENT_METHOD",
          "study_id")
    # Gate review is recorded; the gate is recomputed from effective field
    # statuses and never overridden by a reviewer decision.
    gate_events = by_target.get(("READINESS_GATE", GATE_ID)) or []
    if gate_events:
        model.setdefault("review", {})["gate_review_history"] = \
            copy.deepcopy(gate_events)
    decisions = ledger.get("decisions") or []
    model["review"]["m1_29_ledger"] = copy.deepcopy(ledger)
    model["review"]["decision_count"] = len(decisions)
    model["review"]["reviewers"] = sorted({
        d.get("reviewer") for d in decisions if d.get("reviewer")})
    model["review"]["confirmed_evidence_count"] = sum(
        1 for field in model.get("field_register") or []
        if field.get("confirmed"))
    model["review"]["status_separation"]["REVIEWER_DECISION"] = {
        "count": len(decisions),
        "reviewers": model["review"]["reviewers"],
        "statuses": [DECISION_STATUS_MAP.get(d.get("decision"),
                                              "UNRESOLVED")
                     for d in decisions],
    }
    model["review"]["status_separation"]["CONFIRMED_EVIDENCE"] = {
        "count": model["review"]["confirmed_evidence_count"],
        "note": "Reviewer-confirmed evidence only; not engineering approval.",
    }
    model["readiness"]["gate"] = gate_for_fields(
        model["field_register"], decisions)
    model["readiness"]["field_status_by_mandatory_input"] = \
        model["readiness"]["gate"]["by_mandatory_input"]
    model["readiness"]["supported_fields"] = model["readiness"]["gate"][
        "supported_inputs"]
    model["readiness"]["review_required_fields"] = model["readiness"][
        "gate"]["review_required_inputs"]
    model["readiness"]["missing_or_unresolved_fields"] = model["readiness"][
        "gate"]["missing_or_unresolved_inputs"]
    model["readiness"]["eligible_for_engineering_review"] = model[
        "readiness"]["gate"]["eligible_for_engineering_review"]
    model["review"]["target_index"] = _review_targets(
        model["field_register"], model["candidate_findings"],
        model["measurement_study"])
    model["accounting"]["reviewer_decisions"] = len(decisions)
    model["accounting"]["reviewers"] = model["review"]["reviewers"]
    model["accounting"]["gate_outcome"] = model["readiness"]["gate"][
        "outcome"]
    model["engineering_approval"] = False
    model["fabrication_ready"] = False
    model["readiness"]["engineering_approval"] = False
    model["readiness"]["fabrication_ready"] = False
    model["review"]["engineering_approval"] = False
    model["review"]["fabrication_ready"] = False


# ---------------------------------------------------------------------------
# independent model validation (used by the verifier and tests)
# ---------------------------------------------------------------------------

CLASSIFICATIONS = (
    "DIRECTLY_STATED", "VISUALLY_OBSERVED", "MEASURED", "INFERRED",
    "UNRESOLVED", "GENERAL_NOTE", "MEASURED_REJECTED",
)


def validate_evidence_model(model: Mapping[str, Any]) -> list[str]:
    problems: list[str] = []
    fields = model.get("field_register") or []
    field_ids = [field.get("field_id") for field in fields]
    if len(fields) != 15:
        problems.append(f"field count is {len(fields)}, expected 15")
    if len(set(field_ids)) != len(field_ids):
        problems.append("field_ids are not unique")
    represented = {field.get("mandatory_input") for field in fields}
    if represented != set(MANDATORY_FIELDS):
        problems.append(
            "mandatory inputs are not all represented: "
            f"{sorted(set(MANDATORY_FIELDS) - represented)}")
    for field in fields:
        fid = field.get("field_id")
        status = field.get("status")
        if status not in FIELD_STATUSES:
            problems.append(f"{fid}: invalid status {status!r}")
        classification = field.get("classification")
        if classification not in CLASSIFICATIONS:
            problems.append(f"{fid}: invalid classification {classification!r}")
        refs = field.get("source_refs") or []
        if not refs:
            problems.append(f"{fid}: no source references")
        for index, ref in enumerate(refs):
            for key in ("document", "sheet", "observed_text",
                        "evidence_kind"):
                if not ref.get(key):
                    problems.append(f"{fid}: source_ref[{index}] lacks {key}")
        if status == "SUPPORTED" and classification not in (
                "DIRECTLY_STATED", "VISUALLY_OBSERVED"):
            problems.append(
                f"{fid}: SUPPORTED requires direct/visual source evidence")
        if status in ("MISSING", "UNRESOLVED") and \
                field.get("proposed_value") is not None:
            problems.append(
                f"{fid}: {status} field must not carry a proposed value")
        if status in ("EVIDENCE_AVAILABLE_REVIEW_REQUIRED",
                      "NOT_APPLICABLE_CANDIDATE_REVIEW_REQUIRED") and \
                field.get("human_confirmation_required") is not True:
            problems.append(
                f"{fid}: candidate/not-applicable status needs human review")
        if field.get("confirmed") and field.get("review_status") not in (
                "CONFIRMED", "CORRECTED"):
            problems.append(
                f"{fid}: confirmed field has no reviewer confirmation")
        proposed = field.get("proposed_value")
        if isinstance(proposed, Mapping):
            if proposed.get("hole_positions") not in (None, [], {}):
                problems.append(f"{fid}: hole positions were promoted")
            if proposed.get("member_length") not in (None, "", []):
                problems.append(f"{fid}: member length was promoted")
            if proposed.get("weld_length_approved") is True:
                problems.append(f"{fid}: weld length was approved")
            if proposed.get("plate_outline_confirmed") is True:
                problems.append(f"{fid}: plate outline was approved")
        reviewed_status = field.get("reviewed_status")
        if reviewed_status is not None and reviewed_status not in FIELD_STATUSES:
            problems.append(f"{fid}: invalid reviewed_status {reviewed_status!r}")

    findings = model.get("candidate_findings") or []
    finding_ids = [finding.get("finding_id") for finding in findings]
    if len(findings) != 9:
        problems.append(f"finding count is {len(findings)}, expected 9")
    if len(set(finding_ids)) != len(finding_ids):
        problems.append("finding_ids are not unique")
    for finding in findings:
        fid = finding.get("finding_id")
        if finding.get("status") not in FINDING_STATUSES:
            problems.append(f"{fid}: invalid finding status")
        if not finding.get("source_refs"):
            problems.append(f"{fid}: no source references")
        if finding.get("confirmed") and finding.get("review_status") not in (
                "CONFIRMED", "CORRECTED"):
            problems.append(f"{fid}: confirmed finding has no reviewer")

    study = model.get("measurement_study") or {}
    if study.get("measurement_authorized") is not False:
        problems.append("measurement study is authorized")
    if study.get("promoted_geometry"):
        problems.append("measurement study promoted geometry")
    if len(study.get("scale_fits") or []) != 2:
        problems.append("measurement study scale fits are incomplete")
    if "DO NOT SCALE" not in str(study.get("conclusion", "")):
        problems.append("measurement conclusion does not record DO NOT SCALE")
    if study.get("best_width_fit", {}).get("scale") != "1:10":
        problems.append("measurement best width fit is not 1:10")

    gate = (model.get("readiness") or {}).get("gate") or {}
    if gate.get("outcome") not in GATE_OUTCOMES:
        problems.append(f"invalid gate outcome {gate.get('outcome')!r}")
    ledger = (model.get("review") or {}).get("m1_29_ledger") or {}
    recomputed = gate_for_fields(fields, ledger.get("decisions") or [])
    if gate.get("outcome") != recomputed["outcome"]:
        problems.append(
            f"gate outcome {gate.get('outcome')!r} does not match the "
            f"field-derived outcome {recomputed['outcome']!r}")
    if gate.get("engineering_approval") is not False:
        problems.append("gate sets engineering approval")
    if gate.get("fabrication_ready") is not False:
        problems.append("gate sets fabrication readiness")
    if model.get("engineering_approval") is not False:
        problems.append("model sets engineering approval")
    if model.get("fabrication_ready") is not False:
        problems.append("model sets fabrication readiness")

    problems.extend(validate_decision_ledger(ledger, model))
    safety = model.get("safety") or {}
    for key in ("database_writes", "migrations", "deployment",
                "commit_or_push", "a007_assy_fabs_ga_used",
                "prior_artifacts_modified", "existing_work_modified"):
        if safety.get(key) is not False:
            problems.append(f"safety flag {key} is not false")

    before_after = model.get("before_after_m1_28") or {}
    rows = before_after.get("rows") or []
    if len(rows) != len(MANDATORY_FIELDS):
        problems.append("before/after rows are incomplete")
    for row in rows:
        if row.get("m1_29_status") == "SUPPORTED" and \
                row.get("m1_28_status") == "MISSING":
            field = next(
                (item for item in fields
                 if item.get("mandatory_input") ==
                 row.get("mandatory_input")), {})
            if field.get("status") != "SUPPORTED":
                problems.append(
                    f"{row.get('mandatory_input')}: before/after claims an "
                    "unsupported promotion")
    return problems


# ---------------------------------------------------------------------------
# schema
# ---------------------------------------------------------------------------


def model_schema() -> dict:
    string = {"type": "string"}
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://steelspec.local/schemas/"
               "steelspec-detail38-evidence-closure-1.json",
        "title": "SteelSpec Detail 38 evidence closure",
        "type": "object",
        "required": [
            "schema", "version", "milestone", "generated_at_utc", "source",
            "input_m1_28", "input_m1_27", "input_chain", "subject",
            "evidence_documents", "field_register", "candidate_findings",
            "measurement_study", "before_after_m1_28", "readiness", "review",
            "safety", "limitations", "accounting", "engineering_approval",
            "fabrication_ready", "fingerprint",
        ],
        "properties": {
            "schema": {"const": SCHEMA},
            "version": {"const": VERSION},
            "milestone": {"const": MILESTONE},
            "generated_at_utc": string,
            "source": {"type": "object"},
            "input_m1_28": {
                "type": "object",
                "required": ["sha256", "fingerprint", "pdf_sha256"],
            },
            "input_m1_27": {
                "type": "object",
                "required": ["sha256", "fingerprint"],
            },
            "input_chain": {
                "type": "object",
                "properties": {
                    "a007_assy_fabs_ga_used": {"const": False},
                },
            },
            "subject": {"type": "object"},
            "evidence_documents": {"type": "object"},
            "field_register": {
                "type": "array",
                "minItems": 15,
                "items": {
                    "type": "object",
                    "required": [
                        "field_id", "field_name", "mandatory_input",
                        "status", "classification", "source_refs",
                        "human_confirmation_required",
                        "engineering_confirmation_required",
                        "previous_m1_28_status", "review_status",
                        "confirmed"],
                },
            },
            "candidate_findings": {"type": "array", "minItems": 9},
            "measurement_study": {
                "type": "object",
                "required": ["study_id", "measurement_authorized",
                             "promoted_geometry", "scale_fits",
                             "conclusion"],
                "properties": {
                    "measurement_authorized": {"const": False},
                    "promoted_geometry": {"type": "array",
                                          "maxItems": 0},
                },
            },
            "before_after_m1_28": {"type": "object"},
            "readiness": {
                "type": "object",
                "required": ["gate", "field_status_by_mandatory_input"],
            },
            "review": {"type": "object"},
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
               "steelspec-detail38-evidence-decisions-1.json",
        "title": "SteelSpec Detail 38 evidence decisions",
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
