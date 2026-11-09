"""M1.56H10 — build the self-contained visual-clarification evidence pack.

The pack copies the REAL Sarsfield crops produced by M1.56H5/H6/H9 into
`artifacts/m156h10-visual-clarification/crops/`, verifies each copied crop's
SHA-256 against the report that produced it where that report recorded one,
and writes one manifest that states, for every crop:

    the source document and its SHA-256
    the drawing number, page, revision and view
    the recorded observation id and location
    the crop's own SHA-256 and normalised region

It writes only inside the repository's artifacts directory. It reads the
registered source PDF (if present) solely to render one S102 plan-context crop
and to verify the registered structural SHA. It touches no database, storage,
network, CAD engine or fabrication output.

    .venv/bin/python scripts/build_m156h10_evidence_pack.py
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "artifacts" / "m156h10-visual-clarification"
CROPS = OUT / "crops"

H6_REPORT = REPO / "artifacts" / "m156h6-member-assembly-resolution" / \
    "member_assembly_resolution_report.json"
H6_DIR = H6_REPORT.parent
H5_REPORT = REPO / "artifacts" / "m156h5-stair-identity-reconciliation" / \
    "stair_identity_reconciliation_report.json"
H5_DIR = H5_REPORT.parent
H9_REPORT = REPO / "artifacts" / "m156h9-detail31-completeness" / \
    "detail31_completeness_assessment.json"
H9_DIR = H9_REPORT.parent

SOURCE_ROOT = Path(os.environ.get(
    "STEELSPEC_SARSFIELD_SOURCE_DIR",
    "/Users/chad/Downloads/Blair docs/60 Sarsfield",
))
STRUCTURAL_PDF = SOURCE_ROOT / "38958_60 Sarsfield Structural drawings.pdf"

STRUCTURAL_SHA = "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7"
A1_SHA = "f932c9681af5247aab9ce710bbb7e5b5717c871662f808fb7ede4a19d14ef1e0"
A3_SHA = "ddc5619860165dbff77e6738f08813fe05b834a6eb498cb93ccb99a29e01d1e1"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


SOURCES = {
    "a006-design-architectural-a1-160318": {
        "document_name": "SAR16_construction_A1sheets_160318.pdf",
        "sha256": A1_SHA,
        "page_count": 25,
        "role": "DESIGN_ARCHITECTURAL",
        "revision_text": "C construction 16/03/18",
    },
    "a006-design-architectural-a3-160318": {
        "document_name": "SAR16_construction_A3sheets_160318.pdf",
        "sha256": A3_SHA,
        "page_count": 58,
        "role": "DESIGN_ARCHITECTURAL",
        "revision_text": "B construction 16/03/18",
    },
    "a006-design-structural-38958": {
        "document_name": "38958_60 Sarsfield Structural drawings.pdf",
        "sha256": STRUCTURAL_SHA,
        "page_count": 13,
        "role": "DESIGN_STRUCTURAL",
        "revision_text": "Title blocks S100-S103 rev F; S401 rev E",
    },
}

SHEETS = {
    "AC-02.01": {"source_id": "a006-design-architectural-a1-160318",
                 "page_number": 6, "revision": "C",
                 "title": "main level plan - proposed"},
    "AC-02.03": {"source_id": "a006-design-architectural-a1-160318",
                 "page_number": 8, "revision": "C",
                 "title": "lower level plan - proposed"},
    "C-07.70": {"source_id": "a006-design-architectural-a3-160318",
                "page_number": 53, "revision": "B",
                "title": "stair plan detail 70"},
    "C-07.73": {"source_id": "a006-design-architectural-a3-160318",
                "page_number": 56, "revision": "B",
                "title": "stair section detail 73"},
    "C-07.74": {"source_id": "a006-design-architectural-a3-160318",
                "page_number": 57, "revision": "B",
                "title": "stair section detail 74"},
    "S101": {"source_id": "a006-design-structural-38958", "page_number": 4,
             "revision": "F", "title": "MAIN LEVEL FLOOR & FOUNDATION PLAN"},
    "S102": {"source_id": "a006-design-structural-38958", "page_number": 5,
             "revision": "F", "title": "UPPER LEVEL FLOOR & LOW ROOF PLAN"},
    "S103": {"source_id": "a006-design-structural-38958", "page_number": 6,
             "revision": "F", "title": "HIGH ROOF PLAN"},
    "S401": {"source_id": "a006-design-structural-38958", "page_number": 12,
             "revision": "E", "title": "STEEL DETAILS SHEET"},
}


def _observation(rep: dict, observation_id: str) -> dict:
    for observation in rep["observations"]:
        if observation["observation_id"] == observation_id:
            return observation
    raise KeyError(observation_id)


def add_observation(rows: list[dict], rep: dict, directory: Path,
                    observation_id: str, evidence_id: str, caption: str,
                    role: str, provenance_report: Path) -> None:
    observation = _observation(rep, observation_id)
    crop = observation["crop_image"]
    source = observation["source"]["field_source"]
    path = directory / f"{observation_id}.png"
    if not path.exists():
        raise FileNotFoundError(path)
    digest = sha256_file(path)
    if digest != crop["sha256"]:
        raise ValueError(
            f"{observation_id}: crop sha {digest} does not match report {crop['sha256']}")
    rows.append({
        "evidence_id": evidence_id,
        "caption": caption,
        "role": role,
        "observation_id": observation_id,
        "field_name": observation.get("field_name"),
        "observed_value": (observation.get("observed_value") or {}).get("value"),
        "document_name": observation["source"]["document_name"],
        "source_id": source["source_id"],
        "source_sha256": source["document_sha256"],
        "drawing_number": source["drawing_number"],
        "page_number": source["page_number"],
        "revision": source["revision"],
        "view_reference": observation["source"].get("view_reference"),
        "location": source["location"],
        "scope_limitation": source.get("scope_limitation"),
        "region": crop.get("region"),
        "pixel_rect": crop.get("pixel_rect"),
        "page_width_px": crop.get("page_width_px"),
        "page_height_px": crop.get("page_height_px"),
        "crop_sha256": digest,
        "crop_file": f"crops/{evidence_id}.png",
        "render_spec": crop.get("render_spec"),
        "authority": observation.get("review_status"),
        "evidence_classification": observation.get("evidence_classification"),
        "provenance_report": str(provenance_report.relative_to(REPO)),
        "notes": list(observation.get("notes") or ()),
    })
    (CROPS / f"{evidence_id}.png").write_bytes(path.read_bytes())


def add_h9(rows: list[dict], filename: str, evidence_id: str, caption: str,
           role: str) -> None:
    path = H9_DIR / filename
    if not path.exists():
        raise FileNotFoundError(path)
    digest = sha256_file(path)
    (CROPS / f"{evidence_id}.png").write_bytes(path.read_bytes())
    rows.append({
        "evidence_id": evidence_id,
        "caption": caption,
        "role": role,
        "observation_id": f"H9-{evidence_id}",
        "field_name": None,
        "observed_value": None,
        "document_name": "38958_60 Sarsfield Structural drawings.pdf",
        "source_id": "a006-design-structural-38958",
        "source_sha256": STRUCTURAL_SHA,
        "drawing_number": "S401",
        "page_number": 12,
        "revision": "E",
        "view_reference": "S401 rev E — STEEL DETAILS SHEET",
        "location": "S401 Detail 31 — STAIR BALUSTRADE (keyed S102)",
        "scope_limitation": (
            "The H9 crop records the printed detail; its exact page region was "
            "not recorded by H9, so no region is stated here."),
        "region": None,
        "pixel_rect": None,
        "page_width_px": None,
        "page_height_px": None,
        "crop_sha256": digest,
        "crop_file": f"crops/{evidence_id}.png",
        "render_spec": None,
        "authority": "AI_AWAITING_REVIEW",
        "evidence_classification": "SOURCE_VISUAL_CROP",
        "provenance_report": str(H9_REPORT.relative_to(REPO)),
        "notes": [
            "Real crop of the registered structural source, produced by M1.56H9.",
            "A crop is evidence of what is printed; it is not applicability, "
            "completeness or approval.",
        ],
    })


def add_pdf_context(rows: list[dict], *, page_number: int,
                    drawing_number: str, region: tuple[float, float, float, float],
                    evidence_id: str, caption: str, location: str,
                    role: str, observation_id: str,
                    scope_limitation: str) -> None:
    """Render one deterministic plan-context crop from the real PDF.

    A context crop is NOT a located detail key. It shows the surrounding plan
    so a reviewer can see grid and framing context. No highlight is claimed
    inside it beyond the crop frame.
    """
    if not STRUCTURAL_PDF.exists():
        print(f"SKIP {evidence_id}: {STRUCTURAL_PDF} not present")
        return
    if sha256_file(STRUCTURAL_PDF) != STRUCTURAL_SHA:
        raise ValueError("structural PDF does not hash to the registered SHA")
    from pdf2image import convert_from_bytes
    import io

    page = convert_from_bytes(
        STRUCTURAL_PDF.read_bytes(), dpi=150, first_page=page_number,
        last_page=page_number, fmt="PNG")[0]
    width, height = page.size
    box = (
        int(region[0] * width), int(region[1] * height),
        int(region[2] * width), int(region[3] * height),
    )
    crop = page.crop(box)
    buffer = io.BytesIO()
    crop.save(buffer, format="PNG", optimize=True)
    data = buffer.getvalue()
    digest = hashlib.sha256(data).hexdigest()
    (CROPS / f"{evidence_id}.png").write_bytes(data)
    rows.append({
        "evidence_id": evidence_id,
        "caption": caption,
        "role": role,
        "observation_id": observation_id,
        "field_name": None,
        "observed_value": None,
        "document_name": "38958_60 Sarsfield Structural drawings.pdf",
        "source_id": "a006-design-structural-38958",
        "source_sha256": STRUCTURAL_SHA,
        "drawing_number": drawing_number,
        "page_number": page_number,
        "revision": "F",
        "view_reference": {
            "S101": "S101 rev F — MAIN LEVEL FLOOR & FOUNDATION PLAN",
            "S102": "S102 rev F — UPPER LEVEL FLOOR & LOW ROOF PLAN",
        }.get(drawing_number, "Structural plan"),
        "location": location,
        "scope_limitation": scope_limitation,
        "region": list(region),
        "pixel_rect": list(box),
        "page_width_px": width,
        "page_height_px": height,
        "crop_sha256": digest,
        "crop_file": f"crops/{evidence_id}.png",
        "render_spec": {
            "dpi": 150,
            "image_format": "PNG",
            "renderer": "pdf2image/poppler",
        },
        "authority": "AI_AWAITING_REVIEW",
        "evidence_classification": "PAGE_CONTEXT",
        "provenance_report": "built by scripts/build_m156h10_evidence_pack.py",
        "notes": [
            "Real deterministic render of the registered source page.",
            "Plan context only: the crop frame is not a claim about a detail key.",
        ],
    })


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    CROPS.mkdir(parents=True, exist_ok=True)
    h6 = load(H6_REPORT)
    h5 = load(H5_REPORT)
    h9 = load(H9_REPORT)

    rows: list[dict] = []
    add_observation(rows, h6, H6_DIR, "S101-P4-B6-PLAN-LABEL",
                    "B6-S101-PLAN", "B6 plan label on S101 rev F", "PLAN_LABEL",
                    H6_REPORT)
    add_observation(rows, h6, H6_DIR, "S102-P5-B6-PLAN-LABEL",
                    "B6-S102-PLAN", "B6 plan label on S102 rev F", "PLAN_LABEL",
                    H6_REPORT)
    add_observation(rows, h6, H6_DIR, "S101-P4-B6-SECTION",
                    "B6-S101-SECTION", "S101 beam schedule row B6 = 250PFC",
                    "SCHEDULE_ROW", H6_REPORT)
    add_observation(rows, h6, H6_DIR, "S102-P5-B6-SECTION",
                    "B6-S102-SECTION", "S102 beam schedule row B6 = 250PFC",
                    "SCHEDULE_ROW", H6_REPORT)
    add_observation(rows, h6, H6_DIR, "S102-P5-B5-PLAN-LABEL",
                    "B5-S102-PLAN", "B5 plan label beside the stair void on S102",
                    "PLAN_LABEL", H6_REPORT)
    add_observation(rows, h6, H6_DIR, "S102-P5-B5-SECTION",
                    "B5-S102-SECTION", "S102 beam schedule row B5 = 250UB31",
                    "SCHEDULE_ROW", H6_REPORT)
    add_observation(rows, h6, H6_DIR, "S101-P4-B14-STRINGER",
                    "B14-S101-LABEL", "B14(STRINGER) plan label on S101 rev F",
                    "PLAN_LABEL", H6_REPORT)
    add_observation(rows, h6, H6_DIR, "S101-P4-B14-STAIR-LOCATION",
                    "B14-S101-LOCATION", "B14 stair-line location on S101",
                    "LOCATION_CONTEXT", H6_REPORT)
    add_observation(rows, h6, H6_DIR, "S101-P4-GRID-5",
                    "B14-GRID-5", "S101 printed gridline 5", "GRID_REFERENCE",
                    H6_REPORT)
    add_observation(rows, h6, H6_DIR, "S101-P4-GRID-6",
                    "B14-GRID-6", "S101 printed gridline 6", "GRID_REFERENCE",
                    H6_REPORT)
    add_observation(rows, h5, H5_DIR, "A3-P53-STAIR-TYPE",
                    "ST1-D70-TYPE", "C-07.70 detail 70 — internal secondary stair",
                    "ARCHITECTURAL_DETAIL", H5_REPORT)
    add_observation(rows, h5, H5_DIR, "A3-P56-STAIR-TYPE",
                    "ST1-D73-TYPE", "C-07.73 detail 73 — internal main stair",
                    "ARCHITECTURAL_DETAIL", H5_REPORT)
    add_observation(rows, h5, H5_DIR, "A1-P8-ST2",
                    "ST2-ARCH-LABEL", "AC-02.03 lower level plan — ST2 exterior stair",
                    "PLAN_LABEL", H5_REPORT)
    add_observation(rows, h5, H5_DIR, "A3-P57-STRINGERS",
                    "ST2-ARCH-STRINGERS", "C-07.74 detail 74 — 250PFC stringers note",
                    "ARCHITECTURAL_DETAIL", H5_REPORT)
    add_observation(rows, h5, H5_DIR, "A3-P57-GRID-K",
                    "ST2-ARCH-GRID-K", "C-07.74 detail 74 — grid K reference",
                    "GRID_REFERENCE", H5_REPORT)
    add_observation(rows, h6, H6_DIR, "S401-P12-D21-250PFC-NO-MARK",
                    "ST2-STRUCT-D21", "S401 detail 21 — 250PFC detail with no member mark",
                    "STRUCTURAL_DETAIL", H6_REPORT)
    add_observation(rows, h6, H6_DIR, "S401-P12-D30-250PFC-NO-MARK",
                    "ST2-STRUCT-D30", "S401 detail 30 — 250PFC detail with no member mark",
                    "STRUCTURAL_DETAIL", H6_REPORT)
    add_observation(rows, h6, H6_DIR, "S101-P4-SHEET-IDENTITY",
                    "ST2-STRUCT-S101-IDENTITY", "S101 title block — drawing S101 rev F",
                    "SHEET_IDENTITY", H6_REPORT)
    add_h9(rows, "DETAIL-31-OVERALL.png", "D31-OVERALL",
           "S401 Detail 31 — stair balustrade, overall crop", "DETAIL_CROP")
    add_h9(rows, "DETAIL-31-TOP.png", "D31-TOP",
           "S401 Detail 31 — top/cap crop", "DETAIL_CROP")
    add_h9(rows, "DETAIL-31-ADJACENT-NOTES-NOT-APPLIED.png", "D31-ADJACENT-NOTES",
           "S401 Detail 31 — adjacent notes that do not apply", "DETAIL_CROP")
    add_h9(rows, "S001-STEELWORK-REFERENCE.png", "D31-S001-NOTES",
           "S001 general steelwork notes — standards, not a Detail 31 callout",
           "GENERAL_NOTES")
    add_pdf_context(
        rows, page_number=4, drawing_number="S101",
        region=(0.58, 0.13, 0.75, 0.28), evidence_id="B6-S101-CONTEXT",
        caption="S101 main level plan context around the B6 label",
        location=("S101 main level plan — upper-right framing around the "
                  "printed B6 label"),
        role="PLAN_CONTEXT", observation_id="H10-B6-S101-CONTEXT",
        scope_limitation=(
            "Plan context around the printed B6 label. The tight label crop "
            "remains the exact evidence for the label itself."))
    add_pdf_context(
        rows, page_number=5, drawing_number="S102",
        region=(0.42, 0.30, 0.60, 0.46), evidence_id="B6-S102-CONTEXT",
        caption="S102 upper-level plan context around the B6 label",
        location=("S102 upper level plan — lower-left roof band around the "
                  "printed B6 label"),
        role="PLAN_CONTEXT", observation_id="H10-B6-S102-CONTEXT",
        scope_limitation=(
            "Plan context around the printed B6 label. The tight label crop "
            "remains the exact evidence for the label itself."))
    add_pdf_context(
        rows, page_number=5, drawing_number="S102",
        region=(0.30, 0.20, 0.58, 0.40), evidence_id="S102-STAIR-CONTEXT",
        caption="S102 upper-level stair and void plan context",
        location="S102 upper level plan — stair/void context around grids C-D, 4-6",
        role="PAGE_CONTEXT", observation_id="H10-S102-STAIR-CONTEXT",
        scope_limitation=(
            "M1.56H9 establishes that Detail 31 is keyed S102, but the inspected "
            "crops do not locate the 31/S401 key. This crop therefore shows plan "
            "context only; no key position or applicability is asserted."))

    manifest = {
        "schema": "steelspec-visual-evidence-pack-1",
        "version": "1.0.0",
        "project": {
            "project_id": "sarsfield-60",
            "name": "60 Sarsfield Street, Herne Bay",
            "job_number": "38958",
            "description": (
                "Real Sarsfield architectural and structural evidence. Every crop "
                "is a deterministic render of a registered source PDF. Crops are "
                "evidence, not interpretation or approval."),
        },
        "sources": SOURCES,
        "sheets": SHEETS,
        "crops": rows,
        "provenance": {
            "h5_report": str(H5_REPORT.relative_to(REPO)),
            "h6_report": str(H6_REPORT.relative_to(REPO)),
            "h9_report": str(H9_REPORT.relative_to(REPO)),
            "builder": "scripts/build_m156h10_evidence_pack.py",
        },
        "statement": (
            "M1.56H10 evidence pack. All crops are real Sarsfield source crops. "
            "No crop is a fabricated illustration. No crop grants human "
            "confirmation, engineering approval or fabrication authority."),
    }
    (OUT / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    readme = f"""# M1.56H10 visual evidence pack

Built by `scripts/build_m156h10_evidence_pack.py`.

- {len(rows)} real source crops, each with its own SHA-256.
- Sources: SAR16 A1 (25 pp), SAR16 A3 (58 pp), 38958 structural (13 pp).
- The structural source hashes to `{STRUCTURAL_SHA}`.
- `B6-S101-CONTEXT.png` and `B6-S102-CONTEXT.png` are real plan-context renders
  around the printed B6 labels. The tight label crops remain the exact evidence.
- `S102-STAIR-CONTEXT.png` is plan context only. H9 establishes Detail 31 is
  keyed S102 but does not record the key coordinate; no key position is
  asserted here.

Crops are evidence of what is printed. They are not human confirmation,
engineering design, applicability, completeness or fabrication approval.

## Screenshots

`screenshots/` holds five headless captures of the working local UI: the project
review queue, an engineer share page, an engineer receipt, a preserved conflict
receipt, and the owner conflict history with the escalation action.
"""
    (OUT / "README.md").write_text(readme, encoding="utf-8")
    print(f"wrote {OUT/'manifest.json'} ({len(rows)} crops)")
    print(f"structural source present: {STRUCTURAL_PDF.exists()}")


if __name__ == "__main__":
    main()
