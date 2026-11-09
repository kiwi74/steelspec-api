"""M36 — original design detail verification and feature binding package build.

Verifies detail 41/S101 on S402 page 13 rev B against the admitted original structural PDF,
binds the printed callouts, leaders, dimension chains and hole symbols to SS-PT-0013,
SS-PT-0014 and SS-CX-0024, applies the verified features to the M35 models, and writes a new
M36 package copied from M35.

The M30-M35 packages are read only and are never modified.  No fabrication-side document is
opened.  The four fabrication release gates remain false.
"""
from __future__ import annotations

import csv
import datetime
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from app.cad_engine.component_geometry_engine import (  # noqa: E402
    ComponentContext,
    build_all_component_geometries,
    component_geometry_summary,
)
from app.cad_engine.connection_geometry_engine import (  # noqa: E402
    CHEMICAL_ANCHOR,
    build_all_connection_geometries,
    connection_geometry_summary,
)
from app.cad_engine.design_feature_binding import (  # noqa: E402
    apply_component_binding,
    apply_connection_binding,
    binding_summary,
)
from app.cad_engine.design_page_verification import (  # noqa: E402
    METHOD_OCR,
    PageEvidence,
    PageIdentity,
    SourceIdentity,
    TextObservation,
    extract_svg_stroke_segments,
    ocr_png,
    overlaps,
    sha256_file,
    source_for_feature,
    verify_source_identity,
)
from app.cad_engine.detail_41_s101_evidence import (  # noqa: E402
    DETAIL_REFERENCE,
    DRAWING_NUMBER,
    EXPECTED_SOURCE_SHA256,
    PAGE_NUMBER,
    REVISION,
    SCALE,
    verify_and_bind_detail_41_s101,
)
from app.cad_engine.field_evidence_status import (  # noqa: E402
    CONFLICTED,
    FACT,
    NOT_ESTABLISHED,
    UNRESOLVED,
)
from app.cad_engine.geometry_evidence import (  # noqa: E402
    GeometrySource,
    new_issue_id,
)
from app.cad_engine.package_coherence_audit import audit_package  # noqa: E402
from app.drawing_generator.verified_geometry_sheet import (  # noqa: E402
    VerifiedGeometrySheet,
    render_verified_component_sheet,
    render_verified_connection_sheet,
)

M30_PACKAGE = REPO / "artifacts" / "a006-m30-production-package"
M31_PACKAGE = REPO / "artifacts" / "a006-m31-production-package"
M32_PACKAGE = REPO / "artifacts" / "a006-m32-production-package"
M33_PACKAGE = REPO / "artifacts" / "a006-m33-production-package"
M34_PACKAGE = REPO / "artifacts" / "a006-m34-production-package"
M35_PACKAGE = REPO / "artifacts" / "a006-m35-production-package"
PACKAGE_DIR = REPO / "artifacts" / "a006-m36-production-package"
RECOVERY_DIR = REPO / "artifacts" / "a006-m36-recovery"
STRUCTURAL_PDF = Path(
    "/Users/chad/sarsfield-source/38958_60 Sarsfield Structural drawings.pdf")
PROJECT = "7801b2e5-8991-4283-90cf-731fda82c57d"
DATE = datetime.date(2026, 11, 7)
TARGETED_M31_PDFS = (
    "drawing-production/drawings/SS-DWG-P-E3B0A5CB-part.pdf",
    "drawing-production/part-review-sheets/SS-DWG-PR-C0F941BA-part-review.pdf",
)
_RELEASE_GATES = (
    "fabrication_ready", "engineering_approved",
    "independent_verification", "release_authorized")
_EXCLUDED_BASELINE_PREFIXES = (
    ".git/", ".venv/", ".venv-old/", "__pycache__/", ".pytest_cache/",
    "artifacts/a006-m36-production-package/",
    "artifacts/a006-m36-recovery/",
)
_NEW_M36_FILES = {
    "app/cad_engine/design_page_verification.py",
    "app/cad_engine/design_feature_binding.py",
    "app/cad_engine/detail_41_s101_evidence.py",
    "app/drawing_generator/verified_geometry_sheet.py",
    "scripts/m36_design_detail_feature_binding.py",
    "tests/test_m36_design_page_verification.py",
    "tests/test_real_world_m36_detail_41_verification.py",
    "tests/test_real_world_m36_package_integration.py",
}
_M36_REGISTERS = (
    "m36-source-verification-register",
    "m36-page-observation-register",
    "m36-detail-verification-register",
    "m36-component-feature-binding-register",
    "m36-connection-feature-binding-register",
    "m36-fastener-verification-register",
    "m36-weld-verification-register",
    "m36-unresolved-feature-candidate-register",
    "m36-verified-feature-schedule",
    "m36-review-register",
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    keys = sorted({key for row in rows for key in row})
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=keys)
        writer.writeheader()
        for row in rows:
            writer.writerow({
                key: (
                    json.dumps(value, sort_keys=True)
                    if isinstance(value, (dict, list, tuple)) else value)
                for key, value in row.items()})


def _pdf_text(path: Path) -> str:
    from pypdf import PdfReader

    return "\n".join(
        (page.extract_text() or "") for page in PdfReader(str(path)).pages)


def _baseline_payload() -> dict[str, Any]:
    files: dict[str, str] = {}
    for path in sorted(REPO.rglob("*")):
        if not path.is_file():
            continue
        relative = str(path.relative_to(REPO))
        if relative in _NEW_M36_FILES:
            continue
        if any(relative.startswith(prefix) for prefix in _EXCLUDED_BASELINE_PREFIXES):
            continue
        files[relative] = _sha256(path)
    return {
        "schema": "steelspec-m36-pre-existing-dirty-baseline-1",
        "generated_on": DATE.isoformat(),
        "file_count": len(files),
        "files": files,
    }


def _verify_baseline(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    mismatches: list[dict[str, Any]] = []
    for relative, digest in (payload.get("files") or {}).items():
        path = REPO / relative
        if not path.is_file():
            mismatches.append({"path": relative, "reason": "missing"})
        elif _sha256(path) != digest:
            mismatches.append({"path": relative, "reason": "changed"})
    return mismatches


def _source_catalogue() -> tuple[dict[str, str], dict[str, str], dict[str, Any]]:
    register = _read_json(
        M34_PACKAGE / "registers" / "source-revision-register.json")
    files: dict[str, str] = {}
    roles: dict[str, str] = {}
    structural: dict[str, Any] = {}
    for source in register.get("sources") or ():
        if not source.get("included", False):
            continue
        source_id = str(source.get("source_id"))
        files[source_id] = str(source.get("file_name"))
        roles[source_id] = str(source.get("role"))
        if source_id == "a006-design-structural-38958":
            structural = source
    return files, roles, structural


def _page_identity() -> PageIdentity:
    rows = _read_json(
        REPO / "artifacts" / "a006-design-source-captures" /
        "a006-design-source-page-identity.json")
    row = next(
        item for item in rows
        if item.get("source_id") == "a006-design-structural-38958"
        and item.get("page_number") == PAGE_NUMBER)
    if row.get("drawing_number") != DRAWING_NUMBER or row.get("revision") != REVISION:
        raise RuntimeError(
            "the recorded page identity does not match detail 41/S101")
    return PageIdentity(
        page_number=PAGE_NUMBER, drawing_number=DRAWING_NUMBER,
        revision=REVISION, page_width_pt=2384.0, page_height_pt=1684.0,
        title=row.get("drawing_title"))


def _render_page_png(work_dir: Path, dpi: int = 600) -> Path:
    prefix = work_dir / f"page{PAGE_NUMBER}"
    subprocess.run(
        ["pdftoppm", "-f", str(PAGE_NUMBER), "-l", str(PAGE_NUMBER),
         "-r", str(dpi), "-png", str(STRUCTURAL_PDF), str(prefix)],
        check=True, capture_output=True, text=True)
    matches = sorted(work_dir.glob(f"page{PAGE_NUMBER}-*.png"))
    if not matches:
        # pdftoppm zero-pads the page number.
        matches = sorted(work_dir.glob("page*-*.png"))
    if not matches:
        raise RuntimeError("pdftoppm produced no page image")
    return matches[0]


def _ocr_crop(
    image: Any, dpi: int, bbox_pt: Sequence[float], *, name: str,
    work_dir: Path, rotate: int = 0, psm: int = 6,
) -> str:
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = None
    scale = dpi / 72.0
    box = tuple(int(value * scale) for value in bbox_pt)
    crop = image.crop(box)
    if rotate:
        crop = crop.rotate(rotate, expand=True)
    crop = crop.resize(
        (crop.width * 2, crop.height * 2), Image.Resampling.LANCZOS)
    path = work_dir / f"ocr-{name}.png"
    crop.save(path)
    return ocr_png(path, psm=psm)


def _word_confidence(
    words: Sequence[Mapping[str, Any]],
    bbox: tuple[float, float, float, float],
) -> float | None:
    values = []
    for word in words:
        word_bbox = tuple(word.get("bbox_pt") or ())
        if len(word_bbox) == 4 and overlaps(word_bbox, bbox):
            values.append(float(word.get("confidence") or 0.0))
    if not values:
        return None
    return round(sum(values) / len(values), 2)


def _build_page_evidence(
    source: SourceIdentity, page: PageIdentity, work_dir: Path,
    ocr_words: Sequence[Mapping[str, Any]],
) -> tuple[PageEvidence, dict[str, Any]]:
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = None
    png = _render_page_png(work_dir)
    image = Image.open(png)
    ocr: dict[str, str] = {}
    regions = {
        "cleat": ((1288.0, 152.0, 1415.0, 184.0), 0, 6),
        "plate": ((1288.0, 312.0, 1415.0, 343.0), 0, 6),
        "vertical": ((1346.0, 212.0, 1386.0, 298.0), -90, 6),
        "detail": ((1240.0, 398.0, 1360.0, 446.0), 0, 11),
        "title": ((2150.0, 1550.0, 2384.0, 1684.0), 0, 6),
    }
    for name, (bbox, rotate, psm) in regions.items():
        ocr[name] = _ocr_crop(
            image, 600, bbox, name=name, work_dir=work_dir,
            rotate=rotate, psm=psm)

    checks = {
        "cleat": ("WEB CLEAT", "M16", "BOLTS", "8.8"),
        "plate": ("PL", "M16", "CHEMSETS"),
        "vertical": ("40", "170"),
        "detail": ("DETAIL", "41", "S101", "1:10"),
        "title": ("S402",),
    }
    for name, expected in checks.items():
        normalized = ocr[name].upper()
        missing = [item for item in expected if item not in normalized]
        if missing:
            raise RuntimeError(
                f"M36 OCR verification failed for {name}: missing {missing}; "
                f"read {ocr[name]!r}")

    def observation(
        observation_id: str, text: str, bbox: tuple[float, float, float, float],
        *, method: str = METHOD_OCR, confidence: float | None = None,
        correction: str | None = None, limitation: str | None = None,
    ) -> TextObservation:
        return TextObservation(
            observation_id=observation_id, text=text, bbox=bbox,
            method=method, confidence=confidence, page=page,
            source_sha256=source.sha256, status=FACT,
            correction=correction, limitation=limitation)

    cleat_bbox = (1295.0, 157.0, 1410.0, 182.0)
    plate_bbox = (1288.0, 313.0, 1410.0, 342.0)
    texts = (
        observation(
            "T-DETAIL", "DETAIL", (1245.2, 403.5, 1300.8, 417.8),
            confidence=_word_confidence(
                ocr_words, (1245.2, 403.5, 1300.8, 417.8)),
            limitation="targeted 600 dpi OCR read DETAIL / 41 / 1:10 / S101"),
        observation(
            "T-DETAIL-41", "41", (1321.8, 403.5, 1330.0, 417.8),
            limitation="targeted 600 dpi OCR read the detail number 41"),
        observation(
            "T-S101", "S101", (1305.5, 420.3, 1351.7, 444.4),
            confidence=_word_confidence(
                ocr_words, (1305.5, 420.3, 1351.7, 444.4))),
        observation(
            "T-SCALE", "1:10", (1245.2, 423.3, 1263.0, 430.5),
            confidence=_word_confidence(
                ocr_words, (1245.2, 423.3, 1263.0, 430.5))),
        observation(
            "T-CLEAT-CALLOUT",
            "10mm WEB CLEAT + 2 - M16 8.8/S BOLTS", cleat_bbox,
            confidence=_word_confidence(ocr_words, cleat_bbox),
            correction=(
                "targeted OCR read 8.8/5; the printed suffix is S by vector "
                "glyph shape and page-image observation.")),
        observation(
            "T-PLATE-CALLOUT",
            "10mm PL + 4 - M16 CHEMSETS", plate_bbox,
            confidence=_word_confidence(ocr_words, plate_bbox),
            limitation=(
                "targeted 600 dpi OCR read the complete line; the M34 OCR "
                "merged the leader with PL+4-M16.")),
        observation(
            "T-H-170", "170", (1262.3, 194.4, 1275.8, 201.6),
            confidence=_word_confidence(
                ocr_words, (1262.3, 194.4, 1275.8, 201.6))),
        observation(
            "T-H-150", "150", (1307.7, 194.4, 1321.1, 201.6),
            confidence=_word_confidence(
                ocr_words, (1307.7, 194.4, 1321.1, 201.6))),
        observation(
            "T-H-30", "30", (1335.4, 194.4, 1346.9, 201.6),
            confidence=_word_confidence(
                ocr_words, (1335.4, 194.4, 1346.9, 201.6))),
        observation(
            "T-V-40-TOP", "40", (1358.4, 222.5, 1365.6, 231.9),
            limitation=(
                "the vertical dimension is rotated; OCR was run on a rotated "
                "600 dpi crop.")),
        observation(
            "T-V-170", "170", (1358.4, 250.2, 1365.6, 263.7),
            limitation="rotated 600 dpi crop OCR"),
        observation(
            "T-V-40-BOTTOM", "40", (1358.4, 282.0, 1365.6, 291.4),
            limitation="rotated 600 dpi crop OCR"),
        observation(
            "T-TITLE-S402", "S402", (2206.0, 1605.0, 2264.0, 1629.0),
            limitation="title block OCR read S402 and revision B"),
    )
    evidence = PageEvidence(
        source=source, page=page, text_observations=texts,
        segments=extract_svg_stroke_segments(work_dir / "page13.svg"),
        leaders=(), chains=(), hole_symbols=(), details=(),
        notes=(
            "Vector linework extracted with pdftocairo and transformed to page "
            "points. Text is OCR (no text layer). Rendered page-image crops were "
            "used to confirm the callouts and rotated dimensions."))
    return evidence, ocr


def _locate_detail(
    pages: Mapping[int, Mapping[str, Any]], detail_reference: str | None,
    page_number: int | None, source_id: str | None,
) -> dict[str, Any]:
    if source_id and source_id != "a006-design-structural-38958":
        return {
            "status": "OUTSIDE_M36_PAGE_SCOPE",
            "reason": (
                "the cited source is not the structural PDF verified by M36"),
            "detail_reference": detail_reference,
            "page_number": page_number,
        }
    if not detail_reference:
        return {
            "status": "NO_DETAIL_REFERENCE",
            "reason": "no detail reference is recorded",
        }
    match = re.match(
        r"(\d+)/([A-Z]\d+)", re.sub(r"[^A-Za-z0-9/]", "", detail_reference.upper()))
    if not match:
        return {
            "status": "NON_STANDARD_DETAIL_REFERENCE",
            "reason": f"{detail_reference!r} is not a standard detail bubble reference",
        }
    if page_number is None or int(page_number) not in pages:
        return {
            "status": "PAGE_NOT_IN_OCR_SCOPE",
            "reason": f"page {page_number} has no OCR evidence",
            "detail_reference": detail_reference,
        }
    number, drawing = match.group(1), match.group(2)
    words = pages[int(page_number)].get("words") or ()
    number_words = [
        word for word in words
        if re.sub(r"[^0-9]", "", str(word.get("text"))) == number]
    drawing_words = [
        word for word in words
        if drawing in re.sub(r"[^A-Z0-9/]", "", str(word.get("text")).upper())]
    best: tuple[float, Mapping[str, Any], Mapping[str, Any]] | None = None
    for a in number_words:
        for b in drawing_words:
            ax = (a["bbox_pt"][0] + a["bbox_pt"][2]) / 2
            ay = (a["bbox_pt"][1] + a["bbox_pt"][3]) / 2
            bx = (b["bbox_pt"][0] + b["bbox_pt"][2]) / 2
            by = (b["bbox_pt"][1] + b["bbox_pt"][3]) / 2
            distance = ((ax - bx) ** 2 + (ay - by) ** 2) ** 0.5
            if distance <= 80 and (best is None or distance < best[0]):
                best = (distance, a, b)
    if best is None:
        return {
            "status": "DETAIL_LABEL_NOT_LOCATED",
            "reason": (
                "the detail number and drawing number were not found as a "
                "bubble pair on the cited page"),
            "detail_reference": detail_reference,
            "page_number": page_number,
        }
    distance, a, b = best
    return {
        "status": "DETAIL_LABEL_LOCATED",
        "detail_reference": detail_reference,
        "page_number": page_number,
        "detail_number_bbox": list(a["bbox_pt"]),
        "drawing_number_bbox": list(b["bbox_pt"]),
        "detail_number_confidence": a.get("confidence"),
        "drawing_number_confidence": b.get("confidence"),
        "bubble_pair_distance_pt": round(distance, 2),
        "reason": (
            "the detail bubble number and drawing number are present as a "
            "nearby pair; feature binding was not performed for this detail"),
    }


# ======================================================================================
# Registers
# ======================================================================================
def _component_verification_rows(
    m35_components: Sequence[Any], verified_by_id: Mapping[str, Any],
    bindings_by_id: Mapping[str, Any],
    pages: Mapping[int, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for component in m35_components:
        model = verified_by_id.get(component.component_id, component)
        binding = bindings_by_id.get(component.component_id)
        citation = ""
        for row in _read_json(
                M34_PACKAGE / "schedules" / "plate_schedule.json"):
            if row.get("part_id") == component.component_id:
                citation = str(row.get("citation") or "")
                break
        page_match = re.search(r"page\s+(\d+)", citation)
        detail_match = re.search(r"detail\s+([0-9]+/[A-Z]\d+)", citation)
        locate = _locate_detail(
            pages,
            detail_match.group(1) if detail_match else None,
            int(page_match.group(1)) if page_match else None,
            "a006-design-structural-38958")
        rows.append({
            "component_id": component.component_id,
            "detail_reference": (
                binding.detail_reference if binding
                else (detail_match.group(1) if detail_match else None)),
            "page_number": page_match.group(1) if page_match else None,
            "verification_status": (
                binding.status if binding else locate["status"]),
            "detail_locate": locate,
            "established_features": [
                field.as_dict() for field in model.established_fields],
            "missing_fields": [
                field.field for field in model.missing_fields],
            "conflicted_fields": [
                field.field for field in model.conflicted_fields],
            "fastener_fields": [
                field.as_dict() for field in model.fastener_fields],
            "verification_refs": list(model.verification_refs),
            "limitations": list(model.verification_notes),
            "conflicts": list(binding.conflicts) if binding else [],
            "unresolved": list(binding.unresolved) if binding else [],
            "fabrication_ready": False,
            "engineering_approved": False,
        })
    return rows


def _connection_verification_rows(
    m35_connections: Sequence[Any], verified_by_id: Mapping[str, Any],
    bindings_by_id: Mapping[str, Any],
    pages: Mapping[int, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for connection in m35_connections:
        model = verified_by_id.get(connection.connection_id, connection)
        binding = bindings_by_id.get(connection.connection_id)
        row_source = next(
            (row for row in _read_json(
                M34_PACKAGE / "schedules" / "connection_schedule.json")
             if row.get("connection_id") == connection.connection_id),
            {})
        locate = _locate_detail(
            pages, row_source.get("detail_reference"),
            row_source.get("page_number"), row_source.get("source_id"))
        rows.append({
            "connection_id": connection.connection_id,
            "detail_reference": (
                binding.detail_reference if binding
                else row_source.get("detail_reference")),
            "page_number": row_source.get("page_number"),
            "verification_status": (
                binding.status if binding else locate["status"]),
            "detail_locate": locate,
            "part_ids": list(connection.part_ids),
            "established_features": [
                field.as_dict() for field in model.established_fields],
            "fastener_groups": [
                group.as_dict() for group in model.fastener_groups],
            "welds": [weld.as_dict() for weld in model.welds],
            "missing_fields": [
                field.field for field in model.missing_fields],
            "conflicted_fields": [
                field.field for field in model.conflicted_fields],
            "verification_refs": list(model.verification_refs),
            "limitations": list(model.verification_notes),
            "conflicts": list(binding.conflicts) if binding else [],
            "unresolved": list(binding.unresolved) if binding else [],
            "fabrication_ready": False,
            "engineering_approved": False,
        })
    return rows


def _fastener_rows(
    component_rows: Sequence[Mapping[str, Any]],
    connection_rows: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for row in connection_rows:
        for group in row.get("fastener_groups") or ():
            if isinstance(group, Mapping) and "group_id" in group:
                rows.append({
                    "connection_id": row["connection_id"],
                    "verification_status": row["verification_status"],
                    "group_id": group["group_id"],
                    "fastener_kind": group.get("fastener_kind"),
                    "nominal_size": group.get("nominal_size"),
                    "nominal_size_status": group.get("nominal_size_status"),
                    "quantity": group.get("quantity"),
                    "quantity_status": group.get("quantity_status"),
                    "grade": group.get("grade"),
                    "grade_status": group.get("grade_status"),
                    "grade_admitted": group.get("grade_admitted"),
                    "hole_diameter": group.get("hole_diameter"),
                    "hole_diameter_status": group.get("hole_diameter_status"),
                    "position_count": group.get("position_count"),
                    "positions_established": group.get("positions_established"),
                    "complete": group.get("complete"),
                    "edge_distance_status": "NOT_ESTABLISHED",
                    "pitch_status": "NOT_ESTABLISHED",
                    "gauge_status": "NOT_ESTABLISHED",
                    "embedment_status": (
                        "NOT_ESTABLISHED" if group.get("fastener_kind") ==
                        CHEMICAL_ANCHOR else "NOT_APPLICABLE"),
                    "installation_status": (
                        "NOT_ESTABLISHED" if group.get("fastener_kind") ==
                        CHEMICAL_ANCHOR else "NOT_APPLICABLE"),
                    "fabrication_ready": False,
                })
    for row in component_rows:
        for field in row.get("fastener_fields") or ():
            if not isinstance(field, Mapping):
                continue
            if field.get("field") in ("bolt_size", "bolt_quantity", "bolt_grade"):
                rows.append({
                    "connection_id": None,
                    "component_id": row["component_id"],
                    "verification_status": row["verification_status"],
                    "group_id": f"{row['component_id']}-COMPONENT-FASTENER",
                    "field": field.get("field"),
                    "value": field.get("value"),
                    "status": field.get("status"),
                    "admitted": field.get("established"),
                    "observation_refs": field.get("observation_refs"),
                    "fabrication_ready": False,
                })
    return rows


def _weld_rows(
    m35_components: Sequence[Any], m35_connections: Sequence[Any],
    detail_result: Any,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for component in m35_components:
        recorded = None
        for connection in m35_connections:
            for weld in connection.welds:
                if weld.part_id == component.component_id:
                    recorded = {
                        "association": weld.association,
                        "type": weld.weld_type.value,
                        "size": weld.weld_size.value,
                        "extent": weld.weld_extent.value,
                        "connection_id": connection.connection_id,
                    }
                    break
            if recorded:
                break
        row = {
            "component_id": component.component_id,
            "m35_recorded_weld": recorded,
            "m36_verification_status": "NOT_PAGE_VERIFIED",
            "detail_reference": None,
            "reason": (
                "the component's weld evidence was not page-verified in M36 "
                "unless the component is SS-PT-0013 on detail 41/S101"),
            "fabrication_ready": False,
        }
        if component.component_id == "SS-PT-0013":
            row.update({
                "detail_reference": DETAIL_REFERENCE,
                "m35_recorded_weld": recorded or {"value": "6mm fillet weld"},
                "m36_verification_status": "CONFLICTED",
                "conflict_id": detail_result.weld_verification["conflict_id"],
                "reason": detail_result.weld_verification["statement"],
            })
        rows.append(row)
    rows.append({
        "connection_id": detail_result.connection_bindings[0].connection_id,
        "m35_recorded_weld": None,
        "m36_verification_status": "NOT_ESTABLISHED",
        "detail_reference": DETAIL_REFERENCE,
        "reason": detail_result.weld_verification["statement"],
        "detail_has_weld_callout": False,
        "fabrication_ready": False,
    })
    return rows


def _unresolved_rows(
    detail_result: Any, component_rows: Sequence[Mapping[str, Any]],
    connection_rows: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    rows = [dict(item) for item in detail_result.unresolved_candidates]
    for row in connection_rows:
        locate = row.get("detail_locate") or {}
        if locate.get("status") in (
                "DETAIL_LABEL_NOT_LOCATED", "NON_STANDARD_DETAIL_REFERENCE",
                "NO_DETAIL_REFERENCE", "PAGE_NOT_IN_OCR_SCOPE"):
            rows.append({
                "candidate_id": f"U-DETAIL-{row['connection_id']}",
                "entity_id": row["connection_id"],
                "entity_type": "CONNECTION",
                "status": UNRESOLVED,
                "reason": locate.get("reason"),
                "detail_reference": row.get("detail_reference"),
                "page_number": row.get("page_number"),
            })
    for row in component_rows:
        locate = row.get("detail_locate") or {}
        if locate.get("status") in (
                "DETAIL_LABEL_NOT_LOCATED", "NON_STANDARD_DETAIL_REFERENCE"):
            rows.append({
                "candidate_id": f"U-DETAIL-{row['component_id']}",
                "entity_id": row["component_id"],
                "entity_type": "PART",
                "status": UNRESOLVED,
                "reason": locate.get("reason"),
                "detail_reference": row.get("detail_reference"),
                "page_number": row.get("page_number"),
            })
    return rows


# ======================================================================================
# Package integration
# ======================================================================================
def _update_bom(
    verified_components: Mapping[str, Any],
    verified_connection: Any,
    component_bindings: Mapping[str, Any],
    connection_binding: Any,
    summary: Mapping[str, Any],
) -> None:
    path = PACKAGE_DIR / "bom" / "bill-of-materials.json"
    bom = _read_json(path)
    for row in bom.get("rows") or ():
        identifier = str(row.get("steel_spec_id") or "")
        component = verified_components.get(identifier)
        if component is not None:
            binding = component_bindings.get(identifier)
            row["m36_component_verification"] = {
                "verification_status": component.verification_status,
                "detail_reference": (
                    binding.detail_reference if binding else None),
                "established_features": [
                    field.field for field in component.established_fields],
                "missing_fields": [
                    field.field for field in component.missing_fields],
                "conflicted_fields": [
                    field.field for field in component.conflicted_fields],
                "fastener_grade": (
                    component.fastener_field("bolt_grade").value
                    if component.fastener_field("bolt_grade") else None),
                "fastener_grade_status": (
                    component.fastener_field("bolt_grade").status
                    if component.fastener_field("bolt_grade") else None),
                "fastener_grade_admitted": (
                    component.fastener_field("bolt_grade").established
                    if component.fastener_field("bolt_grade") else None),
                "observation_refs": list(component.verification_refs),
                "fabrication_ready": False,
                "engineering_approved": False,
            }
        if (
                row.get("connection_ids")
                and verified_connection is not None
                and row["connection_ids"][0] == verified_connection.connection_id):
            row["m36_connection_verification"] = {
                "verification_status": verified_connection.verification_status,
                "detail_reference": connection_binding.detail_reference,
                "fastener_groups": [
                    group.as_dict()
                    for group in verified_connection.fastener_groups],
                "welds": [
                    weld.as_dict() for weld in verified_connection.welds],
                "missing_fields": [
                    field.field for field in verified_connection.missing_fields],
                "conflicted_fields": [
                    field.field for field in verified_connection.conflicted_fields],
                "observation_refs": list(verified_connection.verification_refs),
                "fabrication_ready": False,
                "engineering_approved": False,
            }
    bom["m36_design_detail_feature_binding"] = {
        "summary": dict(summary),
        "detail_reference": DETAIL_REFERENCE,
        "source_page": f"{DRAWING_NUMBER} page {PAGE_NUMBER} rev {REVISION}",
        "registers": {
            "detail": "registers/m36-detail-verification-register.json",
            "components": (
                "registers/m36-component-feature-binding-register.json"),
            "connections": (
                "registers/m36-connection-feature-binding-register.json"),
            "weld": "registers/m36-weld-verification-register.json",
        },
        "fabrication_ready": False,
        "engineering_approved": False,
        "statement": (
            "M36 verifies original page evidence and binds printed features. "
            "It does not change BOM admission, eligibility or release status."),
    }
    _write_json(path, bom)
    _write_csv(
        PACKAGE_DIR / "bom" / "bill-of-materials.csv",
        list(bom.get("rows") or ()))


def _update_schedules(
    verified_components: Mapping[str, Any],
    verified_connection: Any,
    component_bindings: Mapping[str, Any],
    connection_binding: Any,
) -> None:
    plate_path = PACKAGE_DIR / "schedules" / "plate_schedule.json"
    plate_rows = _read_json(plate_path) or []
    for row in plate_rows:
        component = verified_components.get(str(row.get("part_id") or ""))
        if component is None:
            continue
        binding = component_bindings.get(component.component_id)
        row["m36_verification_status"] = component.verification_status
        row["m36_detail_reference"] = (
            binding.detail_reference if binding else None)
        row["m36_established_features"] = [
            field.field for field in component.established_fields]
    _write_json(plate_path, plate_rows)
    _write_csv(
        PACKAGE_DIR / "schedules" / "plate_schedule.csv", list(plate_rows))

    connection_path = PACKAGE_DIR / "schedules" / "connection_schedule.json"
    connection_rows = _read_json(connection_path) or []
    for row in connection_rows:
        if (
                verified_connection is not None
                and row.get("connection_id") == verified_connection.connection_id):
            row["m36_verification_status"] = (
                verified_connection.verification_status)
            row["m36_detail_reference"] = connection_binding.detail_reference
            row["m36_fastener_groups"] = [
                group.as_dict()
                for group in verified_connection.fastener_groups]
            row["m36_welds"] = [
                weld.as_dict() for weld in verified_connection.welds]
    _write_json(connection_path, connection_rows)
    _write_csv(
        PACKAGE_DIR / "schedules" / "connection_schedule.csv",
        list(connection_rows))


def _update_completeness(summary: Mapping[str, Any]) -> None:
    path = (
        PACKAGE_DIR / "registers" /
        "whole-project-completeness-register.json")
    register = _read_json(path)
    register["m36_design_detail_feature_binding"] = {
        "generated_on": DATE.isoformat(),
        "summary": dict(summary),
        "detail_reference": DETAIL_REFERENCE,
        "source_page": f"{DRAWING_NUMBER} page {PAGE_NUMBER} rev {REVISION}",
        "detail_register": (
            "registers/m36-detail-verification-register.json"),
        "component_register": (
            "registers/m36-component-feature-binding-register.json"),
        "connection_register": (
            "registers/m36-connection-feature-binding-register.json"),
        "weld_register": "registers/m36-weld-verification-register.json",
        "fabrication_ready": False,
        "engineering_approved": False,
        "statement": (
            "M36 page verification is reported separately. It does not change "
            "the M23 recovered/remaining field counts or any release gate."),
    }
    _write_json(path, register)


def _update_qa_and_unresolved(detail_result: Any) -> dict[str, Any]:
    qa_path = PACKAGE_DIR / "registers" / "project-qa-register.json"
    qa = _read_json(qa_path)
    unresolved_path = (
        PACKAGE_DIR / "registers" / "unresolved-engineering-register.json")
    unresolved = _read_json(unresolved_path)
    existing_qa = {item.get("issue_id") for item in qa.get("records") or ()}
    existing_unresolved = {
        item.get("issue_id") for item in unresolved.get("records") or ()}

    weld_issue_id = new_issue_id("M36", "WELD", "SS-PT-0013")
    anchor_issue_id = new_issue_id("M36", "ANCHOR", "SS-PT-0014")
    member_issue_id = new_issue_id("M36", "MEMBER", "SS-CX-0024")
    qa_records = [
        {
            "affected_object": "SS-PT-0013",
            "category": "PART",
            "classification": CONFLICTED,
            "code": "M36_WELD_EVIDENCE_NOT_VERIFIED",
            "evidence_references": [
                "38958_60 Sarsfield Structural drawings.pdf S402 page 13 rev B "
                "detail 41/S101",
                "38958_60 Sarsfield Structural drawings.pdf S401 page 12",
            ],
            "impact": "BLOCKS_FABRICATION_READINESS",
            "issue_id": weld_issue_id,
            "required_resolution": (
                "Confirm whether SS-PT-0013 requires a weld and provide the "
                "welded detail, size and extent. The M35 6mm fillet weld is not "
                "admitted by M36."),
            "severity": "CRITICAL",
            "source_engine": "M36",
            "statement": (
                "detail 41/S101 prints no weld call-out. The M35 component-"
                "associated 6mm fillet weld is not verified; the only 6mm "
                "fillet weld text is on S401 page 12 in a different detail."),
        },
        {
            "affected_object": "SS-PT-0014",
            "category": "PART",
            "classification": CONFLICTED,
            "code": "M36_ANCHOR_GRADE_CONFLICT_REVERIFIED",
            "evidence_references": list(
                detail_result.conflicts[1].get("citations") or ()) or [
                "38958_60 Sarsfield Structural drawings.pdf S402 page 13 rev B "
                "detail 41/S101"],
            "impact": "BLOCKS_FABRICATION_READINESS",
            "issue_id": anchor_issue_id,
            "required_resolution": (
                "Confirm the specification and grade of the four M16 chemical "
                "anchors. The recorded 8.8 value is not admitted."),
            "severity": "CRITICAL",
            "source_engine": "M36",
            "statement": (
                "page verification confirms detail 41/S101 prints no anchor "
                "grade; the M30B conflict is preserved."),
        },
        {
            "affected_object": "SS-CX-0024",
            "category": "CONNECTION",
            "classification": NOT_ESTABLISHED,
            "code": "M36_MEMBER_APPLICABILITY_NOT_PRINTED",
            "evidence_references": [
                "38958_60 Sarsfield Structural drawings.pdf S402 page 13 rev B "
                "detail 41/S101"],
            "impact": "BLOCKS_FABRICATION_READINESS",
            "issue_id": member_issue_id,
            "required_resolution": (
                "Provide the member and assembly applicability of detail "
                "41/S101; drawing-set proximity is not applicability."),
            "severity": "BLOCKING",
            "source_engine": "M36",
            "statement": detail_result.member_applicability["statement"],
        },
    ]
    for entity_id, category in (
            ("SS-PT-0014", "PART"), ("SS-PT-0013", "PART"),
            ("SS-CX-0024", "CONNECTION")):
        qa_records.append({
            "affected_object": entity_id,
            "category": category,
            "classification": FACT,
            "code": "M36_PAGE_VERIFICATION_COMPLETED",
            "evidence_references": [
                "38958_60 Sarsfield Structural drawings.pdf S402 page 13 rev B "
                "detail 41/S101"],
            "impact": "INFORMATIONAL",
            "issue_id": new_issue_id("M36", "VERIFIED", entity_id),
            "required_resolution": (
                "No action required for verification; manufacturing parameters "
                "remain unresolved where stated."),
            "severity": "INFORMATIONAL",
            "source_engine": "M36",
            "statement": (
                f"{entity_id} was page-verified against detail 41/S101."),
        })
    added_qa = 0
    for record in qa_records:
        if record["issue_id"] not in existing_qa:
            qa.setdefault("records", []).append(record)
            added_qa += 1
    counts: dict[str, int] = {}
    for item in qa["records"]:
        severity = str(item.get("severity") or "UNKNOWN")
        counts[severity] = counts.get(severity, 0) + 1
    qa["counts"] = dict(sorted(counts.items()))
    _write_json(qa_path, qa)

    added_unresolved = 0
    for record in qa_records[:3]:
        if record["issue_id"] in existing_unresolved:
            continue
        unresolved.setdefault("records", []).append({
            "affected_object": record["affected_object"],
            "category": record["category"],
            "classification": record["classification"],
            "code": record["code"],
            "evidence_references": record["evidence_references"],
            "impact": "BLOCKS_FABRICATION_READINESS",
            "issue_id": record["issue_id"],
            "required_resolution": record["required_resolution"],
            "severity": record["severity"],
            "source_engine": "M36",
            "statement": record["statement"],
        })
        added_unresolved += 1
    unresolved["count"] = len(unresolved.get("records") or ())
    _write_json(unresolved_path, unresolved)
    return {
        "qa_added": added_qa,
        "qa_total": len(qa["records"]),
        "qa_counts": qa["counts"],
        "unresolved_added": added_unresolved,
        "unresolved_total": unresolved["count"],
    }


def _update_readiness(summary: Mapping[str, Any]) -> dict[str, Any]:
    path = PACKAGE_DIR / "package-readiness.json"
    readiness = _read_json(path)
    for gate in _RELEASE_GATES:
        if readiness.get(gate) is not False:
            raise RuntimeError(
                f"M36 found release gate {gate} already true; refusing to proceed")
    readiness["m36_design_detail_feature_binding"] = {
        "summary": dict(summary),
        "detail_reference": DETAIL_REFERENCE,
        "source_page": f"{DRAWING_NUMBER} page {PAGE_NUMBER} rev {REVISION}",
        "fabrication_ready": False,
        "engineering_approved": False,
        "independent_verification": False,
        "release_authorized": False,
        "statement": (
            "Page verification establishes printed features only. It is not "
            "manufacturing readiness; all four release gates remain false."),
    }
    _write_json(path, readiness)
    return readiness


def _update_manifest(
    summary: Mapping[str, Any], sheet_count: int,
) -> dict[str, Any]:
    path = PACKAGE_DIR / "package-manifest.json"
    manifest = _read_json(path)
    artifacts: list[dict[str, Any]] = []
    for artifact_path in sorted(PACKAGE_DIR.rglob("*")):
        if not artifact_path.is_file() or artifact_path.name == "package-manifest.json":
            continue
        relative = str(artifact_path.relative_to(PACKAGE_DIR))
        artifacts.append({
            "path": relative,
            "sha256": _sha256(artifact_path),
            "byte_size": artifact_path.stat().st_size,
        })
    manifest["artifacts"] = artifacts
    qa = _read_json(PACKAGE_DIR / "registers" / "project-qa-register.json")
    unresolved = _read_json(
        PACKAGE_DIR / "registers" / "unresolved-engineering-register.json")
    schedule_records = 0
    schedule_files: list[str] = []
    schedule_counts: dict[str, int] = {}
    for schedule_path in sorted((PACKAGE_DIR / "schedules").glob("*.json")):
        payload = _read_json(schedule_path)
        schedule_files.append(str(schedule_path.relative_to(PACKAGE_DIR)))
        if isinstance(payload, list):
            schedule_records += len(payload)
            schedule_counts[schedule_path.stem] = len(payload)
    for schedule_path in sorted((PACKAGE_DIR / "schedules").glob("*.csv")):
        schedule_files.append(str(schedule_path.relative_to(PACKAGE_DIR)))
    manifest["schedules"] = {
        "files": schedule_files,
        "record_counts": dict(sorted(schedule_counts.items())),
    }
    counts = manifest.setdefault("counts", {})
    counts["schedule_records"] = schedule_records
    counts["qa_issues"] = len(qa.get("records") or ())
    counts["unresolved_engineering"] = len(unresolved.get("records") or ())
    counts["m36_page_verified_components"] = summary[
        "component_page_verified"]
    counts["m36_page_verified_connections"] = summary[
        "connection_page_verified"]
    counts["m36_detail_label_located"] = summary["detail_label_located"]
    counts["m36_detail_label_not_located"] = summary[
        "detail_label_not_located"]
    counts["m36_established_features"] = summary[
        "established_component_features"]
    counts["m36_conflicted_fields"] = summary["conflict_count"]
    counts["m36_unresolved_candidates"] = summary[
        "unresolved_candidate_count"]
    counts["m36_verified_sheets"] = sheet_count
    counts["m36_fabrication_ready"] = False
    manifest["qa"]["sha256"] = _sha256(
        PACKAGE_DIR / "registers" / "project-qa-register.json")
    manifest["qa"]["counts"] = dict(qa.get("counts") or {})
    manifest["unresolved_engineering"]["sha256"] = _sha256(
        PACKAGE_DIR / "registers" / "unresolved-engineering-register.json")
    manifest["unresolved_engineering"]["count"] = len(
        unresolved.get("records") or ())
    manifest["readiness"] = _read_json(PACKAGE_DIR / "package-readiness.json")
    register_blocks = {
        name.replace("m36-", "").replace("-", "_"): {
            "path": f"registers/{name}.json",
            "sha256": _sha256(PACKAGE_DIR / "registers" / f"{name}.json"),
        }
        for name in _M36_REGISTERS if name != "m36-verified-feature-schedule"
    }
    register_blocks["verified_feature_schedule"] = {
        "path": "registers/m36-verified-feature-schedule.json",
        "sha256": _sha256(
            PACKAGE_DIR / "registers" / "m36-verified-feature-schedule.json"),
    }
    manifest["m36_design_detail_feature_binding"] = {
        **register_blocks,
        "summary": dict(summary),
        "detail_reference": DETAIL_REFERENCE,
        "source_page": f"{DRAWING_NUMBER} page {PAGE_NUMBER} rev {REVISION}",
        "source_sha256": EXPECTED_SOURCE_SHA256,
        "verified_sheet_count": sheet_count,
        "four_release_gates_false": True,
        "fabrication_side_evidence_accessed": False,
        "statement": (
            "M36 original design detail verification and feature binding. "
            "Evidence only; NOT FOR FABRICATION."),
    }
    _write_json(path, manifest)
    return manifest


def _audit_summary() -> dict[str, Any]:
    manifest = _read_json(PACKAGE_DIR / "package-manifest.json")
    counts = manifest.get("counts") or {}
    result = audit_package(
        PACKAGE_DIR,
        expected_counts={
            "schedule_records": counts.get("schedule_records"),
            "qa_issues": counts.get("qa_issues"),
            "unresolved_engineering": counts.get("unresolved_engineering"),
            "artifact_count": len(manifest.get("artifacts") or ()),
        },
        allowed_pdf_changes=TARGETED_M31_PDFS,
    )
    checks = list(getattr(result, "checks", ()) or ())
    failures = [
        {
            "code": getattr(item, "check_id", ""),
            "status": getattr(item, "status", ""),
            "severity": getattr(item, "severity", ""),
            "explanation": getattr(item, "explanation", ""),
        }
        for item in checks if getattr(item, "status", "") == "FAIL"]
    return {
        "verdict": getattr(result, "verdict", None),
        "check_count": len(checks),
        "failure_count": len(failures),
        "failures": failures,
    }


# ======================================================================================
# Main
# ======================================================================================
def main() -> int:
    overwrite = "--overwrite" in sys.argv[1:]
    if not M35_PACKAGE.is_dir():
        raise RuntimeError("the M35 package is required")
    if PACKAGE_DIR.exists():
        if not overwrite:
            raise FileExistsError(
                f"{PACKAGE_DIR} already exists; M36 does not overwrite a prior "
                "package.")
        shutil.rmtree(PACKAGE_DIR)
    if RECOVERY_DIR.exists():
        if not overwrite:
            raise FileExistsError(
                f"{RECOVERY_DIR} already exists; M36 does not overwrite prior "
                "recovery evidence.")
        shutil.rmtree(RECOVERY_DIR)
    RECOVERY_DIR.mkdir(parents=True, exist_ok=True)

    baseline = _baseline_payload()
    _write_json(RECOVERY_DIR / "pre-existing-dirty-baseline.json", baseline)

    package_roots = (
        ("M30", M30_PACKAGE), ("M31", M31_PACKAGE), ("M32", M32_PACKAGE),
        ("M33", M33_PACKAGE), ("M34", M34_PACKAGE), ("M35", M35_PACKAGE))
    source_hashes = {
        name: {
            item["path"]: item["sha256"]
            for item in _read_json(root / "package-manifest.json")["artifacts"]}
        for name, root in package_roots}

    files, roles, structural = _source_catalogue()
    source = SourceIdentity(
        source_id="a006-design-structural-38958",
        file_name=structural["file_name"], role=structural["role"],
        sha256=str(structural["content_sha256"]),
        page_count=int(structural["page_count"]),
        path=str(STRUCTURAL_PDF))
    verify_source_identity(
        source, STRUCTURAL_PDF, expected_sha256=EXPECTED_SOURCE_SHA256,
        expected_page_count=PAGE_NUMBER)
    page = _page_identity()

    ocr_pages = {
        int(item["page_number"]): item
        for item in _read_json(
            M34_PACKAGE / "registers" / "structural-ocr-register.json")["pages"]}
    page_words = ocr_pages[PAGE_NUMBER]["words"]

    work_root = REPO / ".m36tmp"
    work_root.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(dir=work_root) as tmp:
            work_dir = Path(tmp)
            # Vector export for page 13.
            subprocess.run(
                ["pdftocairo", "-svg", "-f", str(PAGE_NUMBER),
                 "-l", str(PAGE_NUMBER), str(STRUCTURAL_PDF),
                 str(work_dir / "page13.svg")],
                check=True, capture_output=True, text=True)
            page_evidence, ocr_text = _build_page_evidence(
                source, page, work_dir, page_words)
    finally:
        shutil.rmtree(work_root, ignore_errors=True)

    plate_rows = _read_json(
        M34_PACKAGE / "schedules" / "plate_schedule.json") or []
    connection_rows = _read_json(
        M34_PACKAGE / "schedules" / "connection_schedule.json") or []
    bom_rows = _read_json(
        M34_PACKAGE / "bom" / "bill-of-materials.json")["rows"]
    connection_ids_by_part = {
        row["steel_spec_id"]: tuple(row.get("connection_ids") or ())
        for row in bom_rows if row.get("steel_spec_id")}
    contexts = {
        "SS-PT-0014": ComponentContext(
            component_id="SS-PT-0014", fastener_kind=CHEMICAL_ANCHOR,
            conflict_id="M30B-SS-PT-0014-ANCHOR-GRADE",
            conflict_reason="the original detail prints no anchor grade"),
    }
    m35_components = build_all_component_geometries(
        plate_rows, source_files=files, source_roles=roles,
        contexts=contexts, connection_ids_by_part=connection_ids_by_part)
    m35_connections = build_all_connection_geometries(
        connection_rows, components=m35_components,
        part_rows_by_id={row["part_id"]: row for row in plate_rows},
        source_files=files, source_roles=roles)
    by_component = {item.component_id: item for item in m35_components}
    by_connection = {item.connection_id: item for item in m35_connections}

    detail_result = verify_and_bind_detail_41_s101(
        page_evidence,
        plate_component=by_component["SS-PT-0014"],
        cleat_component=by_component["SS-PT-0013"],
        connection=by_connection["SS-CX-0024"])

    apply_source = GeometrySource(
        source_id=source.source_id, file_name=source.file_name,
        role=source.role, drawing_number=DRAWING_NUMBER, revision=REVISION,
        page_number=PAGE_NUMBER, detail_reference=DETAIL_REFERENCE,
        annotation_reference="M36-VERIFIED-BINDING",
        document_sha256=source.sha256,
        interpretation="page-verified component/connection feature binding",
        scope_limitation="design evidence only; not a fabrication approval")
    verified_components = {
        binding.component_id: apply_component_binding(
            by_component[binding.component_id], binding, source=apply_source,
            source_for=lambda feature: source_for_feature(
                page_evidence, feature, annotation_reference=feature.field,
                detail_reference=DETAIL_REFERENCE))
        for binding in detail_result.component_bindings}
    verified_connection = apply_connection_binding(
        by_connection["SS-CX-0024"], detail_result.connection_bindings[0],
        source=apply_source,
        source_for=lambda feature: source_for_feature(
            page_evidence, feature, annotation_reference=feature.field,
            detail_reference=DETAIL_REFERENCE))
    component_bindings = {
        item.component_id: item for item in detail_result.component_bindings}
    connection_binding = detail_result.connection_bindings[0]

    summary = binding_summary(
        detail_result.component_bindings,
        detail_result.connection_bindings)
    summary["conflict_count"] = len({
        item.get("conflict_id") for item in detail_result.conflicts
        if item.get("conflict_id")})
    component_rows = _component_verification_rows(
        m35_components, verified_components, component_bindings, ocr_pages)
    connection_rows = _connection_verification_rows(
        m35_connections, {"SS-CX-0024": verified_connection},
        {"SS-CX-0024": connection_binding}, ocr_pages)
    detail_label_located = sum(
        1 for row in (*component_rows, *connection_rows)
        if (row.get("detail_locate") or {}).get("status")
        == "DETAIL_LABEL_LOCATED")
    detail_label_not_located = sum(
        1 for row in (*component_rows, *connection_rows)
        if (row.get("detail_locate") or {}).get("status")
        == "DETAIL_LABEL_NOT_LOCATED")
    summary.update({
        "detail_label_located": detail_label_located,
        "detail_label_not_located": detail_label_not_located,
        "detail_reference": DETAIL_REFERENCE,
        "source_page": f"{DRAWING_NUMBER} page {PAGE_NUMBER} rev {REVISION}",
        "source_sha256": source.sha256,
        "weld_verified": False,
        "weld_conflict_id": detail_result.weld_verification["conflict_id"],
        "member_applicability_status": detail_result.member_applicability[
            "status"],
    })

    shutil.copytree(M35_PACKAGE, PACKAGE_DIR)
    package_id = _read_json(
        PACKAGE_DIR / "package-manifest.json")["package_id"]

    # ---------------------------------------------------------------------------------
    # Registers
    # ---------------------------------------------------------------------------------
    source_register = {
        "schema": "steelspec-m36-source-verification-1",
        "generated_on": DATE.isoformat(),
        "source": source.as_dict(),
        "expected_sha256": EXPECTED_SOURCE_SHA256,
        "actual_sha256": sha256_file(STRUCTURAL_PDF),
        "page_identity": page.as_dict(),
        "page_identity_register_match": True,
        "title_block_ocr": ocr_text["title"],
        "status": "VERIFIED",
        "statement": (
            "The source SHA-256 matches the recorded admitted structural PDF "
            "exactly. The page is S402 rev B page 13. No substitute source was "
            "used."),
    }
    _write_json(
        PACKAGE_DIR / "registers" / "m36-source-verification-register.json",
        source_register)

    page_register = {
        "schema": "steelspec-m36-page-observation-1",
        "generated_on": DATE.isoformat(),
        "package_id": package_id,
        "source_sha256": source.sha256,
        "page": page.as_dict(),
        "text_observations": [
            item.as_dict() for item in page_evidence.text_observations],
        "vector_segment_count": len(page_evidence.segments),
        "vector_kind_counts": {
            kind: sum(1 for item in page_evidence.segments if item.kind == kind)
            for kind in sorted({item.kind for item in page_evidence.segments})},
        "leaders": [item.as_dict() for item in detail_result.leaders],
        "chains": [item.as_dict() for item in detail_result.chains],
        "hole_symbols": [
            item.as_dict() for item in detail_result.hole_symbols],
        "hole_bindings": list(detail_result.hole_bindings),
        "ocr_text": ocr_text,
        "notes": list(page_evidence.notes),
    }
    _write_json(
        PACKAGE_DIR / "registers" / "m36-page-observation-register.json",
        page_register)

    detail_register = {
        "schema": "steelspec-m36-detail-verification-1",
        "generated_on": DATE.isoformat(),
        "package_id": package_id,
        "detail": detail_result.detail.as_dict(),
        "source": source.as_dict(),
        "page": page.as_dict(),
        "component_bindings": [
            item.as_dict() for item in detail_result.component_bindings],
        "connection_bindings": [
            item.as_dict() for item in detail_result.connection_bindings],
        "leaders": [item.as_dict() for item in detail_result.leaders],
        "chains": [item.as_dict() for item in detail_result.chains],
        "hole_bindings": list(detail_result.hole_bindings),
        "fastener_verification": list(detail_result.fastener_verification),
        "weld_verification": dict(detail_result.weld_verification),
        "member_applicability": dict(detail_result.member_applicability),
        "conflicts": list(detail_result.conflicts),
        "unresolved_candidates": list(detail_result.unresolved_candidates),
        "statement": (
            "Detail 41/S101 is bound to SS-PT-0013, SS-PT-0014 and SS-CX-0024. "
            "The two M16 8.8/S bolts are leader-bound to the web cleat; the four "
            "M16 chemical anchor sets are leader-bound to the plate. No weld "
            "call-out or member applicability is printed."),
    }
    _write_json(
        PACKAGE_DIR / "registers" / "m36-detail-verification-register.json",
        detail_register)

    component_register = {
        "schema": "steelspec-m36-component-feature-binding-1",
        "generated_on": DATE.isoformat(),
        "package_id": package_id,
        "component_count": len(component_rows),
        "page_verified_count": sum(
            1 for row in component_rows
            if row["verification_status"] == "PAGE_VERIFIED"),
        "components": component_rows,
        "statement": (
            "Component feature binding across all 16 components. Only SS-PT-0013 "
            "and SS-PT-0014 are fully page-verified in M36; the other components "
            "are marked with the page/detail locator result."),
    }
    _write_json(
        PACKAGE_DIR / "registers" /
        "m36-component-feature-binding-register.json", component_register)

    connection_register = {
        "schema": "steelspec-m36-connection-feature-binding-1",
        "generated_on": DATE.isoformat(),
        "package_id": package_id,
        "connection_count": len(connection_rows),
        "page_verified_count": sum(
            1 for row in connection_rows
            if row["verification_status"] == "PAGE_VERIFIED"),
        "connections": connection_rows,
        "statement": (
            "Connection feature binding across all 26 connections. Only "
            "SS-CX-0024 is fully page-verified in M36; the other connections are "
            "marked with the page/detail locator result."),
    }
    _write_json(
        PACKAGE_DIR / "registers" /
        "m36-connection-feature-binding-register.json", connection_register)

    fastener_rows = _fastener_rows(component_rows, connection_rows)
    _write_json(
        PACKAGE_DIR / "registers" / "m36-fastener-verification-register.json", {
            "schema": "steelspec-m36-fastener-verification-1",
            "generated_on": DATE.isoformat(),
            "package_id": package_id,
            "record_count": len(fastener_rows),
            "records": fastener_rows,
            "statement": (
                "Each fastener property is recorded independently. A nominal "
                "size never establishes a hole diameter, edge distance, pitch, "
                "gauge, grade, embedment or installation."),
        })

    weld_rows = _weld_rows(m35_components, m35_connections, detail_result)
    _write_json(
        PACKAGE_DIR / "registers" / "m36-weld-verification-register.json", {
            "schema": "steelspec-m36-weld-verification-1",
            "generated_on": DATE.isoformat(),
            "package_id": package_id,
            "record_count": len(weld_rows),
            "records": weld_rows,
            "detail_weld_verification": dict(detail_result.weld_verification),
            "statement": (
                "Absence of a weld call-out is NOT a no-weld instruction. The "
                "M35 6mm fillet weld claim for SS-PT-0013 is not verified and "
                "remains a recorded conflict."),
        })

    unresolved_rows = _unresolved_rows(
        detail_result, component_rows, connection_rows)
    summary["unresolved_candidate_count"] = len(unresolved_rows)
    _write_json(
        PACKAGE_DIR / "registers" /
        "m36-unresolved-feature-candidate-register.json", {
            "schema": "steelspec-m36-unresolved-feature-candidate-1",
            "generated_on": DATE.isoformat(),
            "package_id": package_id,
            "count": len(unresolved_rows),
            "records": unresolved_rows,
            "statement": (
                "Ambiguous leaders, undimensioned geometry, section markers, "
                "unlocated detail bubbles and cross-page observations remain "
                "unresolved candidates. None is admitted as geometry."),
        })

    verified_features = []
    for binding in detail_result.component_bindings:
        for field in (*binding.features, *binding.fastener_features):
            verified_features.append(dict(
                field.as_dict(), parent_id=binding.component_id,
                parent_type="PART", detail_reference=binding.detail_reference))
    for binding in detail_result.connection_bindings:
        for field in binding.features:
            verified_features.append(dict(
                field.as_dict(), parent_id=binding.connection_id,
                parent_type="CONNECTION",
                detail_reference=binding.detail_reference))
        for group in binding.fastener_groups:
            for field in (
                    group.nominal_size, group.quantity, group.grade,
                    group.hole_diameter, *group.extra_fields):
                verified_features.append(dict(
                    field.as_dict(), parent_id=group.group_id,
                    parent_type="FASTENER_GROUP",
                    detail_reference=binding.detail_reference))
    _write_json(
        PACKAGE_DIR / "registers" / "m36-verified-feature-schedule.json",
        verified_features)
    _write_csv(
        PACKAGE_DIR / "registers" / "m36-verified-feature-schedule.csv",
        verified_features)

    # ---------------------------------------------------------------------------------
    # Verified sheets
    # ---------------------------------------------------------------------------------
    sheet_dir = PACKAGE_DIR / "drawing-production" / "m36-verified-sheets"
    sheet_dir.mkdir(parents=True, exist_ok=True)
    sheets: list[VerifiedGeometrySheet] = []

    def _drawing_number(kind: str, entity_id: str) -> str:
        digest = hashlib.sha256(
            f"{package_id}|M36_VERIFIED|{kind}|{entity_id}".encode("utf-8")
        ).hexdigest()[:8].upper()
        return f"SS-DWG-{'VC' if kind == 'COMPONENT' else 'VX'}-{digest}"

    for component_id in ("SS-PT-0014", "SS-PT-0013"):
        component = verified_components[component_id]
        binding = component_bindings[component_id]
        number = _drawing_number("COMPONENT", component_id)
        path = sheet_dir / f"{number}-verified-component.pdf"
        render_verified_component_sheet(
            component, binding, detail_result, path, package_id=package_id,
            project_id=PROJECT, issue_date=DATE, drawing_number=number)
        sheets.append(VerifiedGeometrySheet(
            drawing_id=number, drawing_number=number,
            drawing_class="VERIFIED_COMPONENT_GEOMETRY",
            entity_id=component_id,
            path=str(path.relative_to(PACKAGE_DIR / "drawing-production")),
            sha256=_sha256(path), byte_size=path.stat().st_size,
            verification_status=component.verification_status,
            established_feature_count=len(component.established_fields),
            conflict_count=len(component.conflicted_fields),
            unresolved_count=len(component.missing_fields)))
    number = _drawing_number("CONNECTION", "SS-CX-0024")
    path = sheet_dir / f"{number}-verified-connection-geometry.pdf"
    render_verified_connection_sheet(
        verified_connection, connection_binding, detail_result, path,
        package_id=package_id, project_id=PROJECT, issue_date=DATE,
        drawing_number=number)
    sheets.append(VerifiedGeometrySheet(
        drawing_id=number, drawing_number=number,
        drawing_class="VERIFIED_CONNECTION_GEOMETRY",
        entity_id="SS-CX-0024",
        path=str(path.relative_to(PACKAGE_DIR / "drawing-production")),
        sha256=_sha256(path), byte_size=path.stat().st_size,
        verification_status=verified_connection.verification_status,
        established_feature_count=len(verified_connection.established_fields),
        conflict_count=len(verified_connection.conflicted_fields),
        unresolved_count=len(verified_connection.missing_fields)))

    review_register = {
        "schema": "steelspec-m36-review-register-1",
        "package_id": package_id,
        "generated_on": DATE.isoformat(),
        "sheet_count": len(sheets),
        "sheets": [
            dict(item.as_mapping(), package_path=(
                f"drawing-production/{item.path}")) for item in sheets],
        "statement": (
            "A3 verified component and connection sheets for detail 41/S101. "
            "Every sheet is NOT FOR FABRICATION; verification is not an "
            "engineering approval."),
    }
    _write_json(
        PACKAGE_DIR / "registers" / "m36-review-register.json",
        review_register)

    # ---------------------------------------------------------------------------------
    # Package integration
    # ---------------------------------------------------------------------------------
    all_verified_components = {
        item.component_id: verified_components.get(item.component_id, item)
        for item in m35_components}
    verified_all = dict(all_verified_components)
    verified_all["SS-CX-0024"] = verified_connection
    _update_bom(
        verified_all, verified_connection, component_bindings,
        connection_binding, summary)
    _update_schedules(
        verified_all, verified_connection, component_bindings,
        connection_binding)
    _update_completeness(summary)
    qa_update = _update_qa_and_unresolved(detail_result)
    readiness = _update_readiness(summary)
    manifest = _update_manifest(summary, len(sheets))
    audit = _audit_summary()

    # ---------------------------------------------------------------------------------
    # Guards
    # ---------------------------------------------------------------------------------
    if sha256_file(STRUCTURAL_PDF) != EXPECTED_SOURCE_SHA256:
        raise RuntimeError("M36 source SHA-256 changed during the build")
    if len(component_rows) != 16 or len(connection_rows) != 26:
        raise RuntimeError("M36 did not evaluate all 16 components and 26 connections")
    if summary["component_page_verified"] != 2:
        raise RuntimeError("M36 did not page-verify SS-PT-0013 and SS-PT-0014")
    if summary["connection_page_verified"] != 1:
        raise RuntimeError("M36 did not page-verify SS-CX-0024")

    plate = verified_components["SS-PT-0014"]
    if (
            plate.outline.length.value != 350
            or plate.outline.width.value != 250
            or plate.outline.thickness.value != 10
            or plate.outline.length.status != "DERIVED"
            or plate.outline.width.status != "DERIVED"):
        raise RuntimeError("M36 did not page-verify the SS-PT-0014 outline")
    if [hole.centre.value for hole in plate.holes] != [
            (170.0, 40.0), (320.0, 40.0), (170.0, 210.0), (320.0, 210.0)]:
        raise RuntimeError("M36 did not page-verify the SS-PT-0014 hole centres")
    if any(hole.centre.status != "DERIVED" for hole in plate.holes):
        raise RuntimeError("M36 did not reclassify hole centres as DERIVED")
    if plate.hole_diameters_established:
        raise RuntimeError("M36 invented a hole diameter")
    anchor_grade = plate.fastener_field("bolt_grade")
    if (
            anchor_grade is None or anchor_grade.status != CONFLICTED
            or anchor_grade.established):
        raise RuntimeError("M36 did not preserve the anchor-grade conflict")

    cleat = verified_components["SS-PT-0013"]
    if cleat.outline.length.established or cleat.outline.width.established:
        raise RuntimeError("M36 invented a cleat outline dimension")
    cleat_grade = cleat.fastener_field("bolt_grade")
    if (
            cleat_grade is None or cleat_grade.value != "8.8/S"
            or cleat_grade.status != FACT or not cleat_grade.established):
        raise RuntimeError("M36 did not verify the two M16 8.8/S bolts")

    groups = {
        group.fastener_kind: group
        for group in verified_connection.fastener_groups}
    if set(groups) != {"BOLT", CHEMICAL_ANCHOR}:
        raise RuntimeError("M36 did not preserve the bolt/anchor separation")
    if (
            groups["BOLT"].quantity.value != 2
            or groups["BOLT"].grade.value != "8.8/S"
            or not groups["BOLT"].grade.established):
        raise RuntimeError("M36 lost the two 8.8/S web-cleat bolts")
    if (
            groups[CHEMICAL_ANCHOR].quantity.value != 4
            or groups[CHEMICAL_ANCHOR].grade.status != CONFLICTED
            or groups[CHEMICAL_ANCHOR].grade.established
            or len(groups[CHEMICAL_ANCHOR].hole_centres) != 4):
        raise RuntimeError("M36 did not preserve the four conflicted anchors")
    if verified_connection.welds:
        raise RuntimeError("M36 admitted an unverified weld")
    if detail_result.weld_verification["detail_has_weld_callout"]:
        raise RuntimeError("M36 found a weld callout that is not printed")

    for gate in _RELEASE_GATES:
        if readiness.get(gate) is not False:
            raise RuntimeError(f"M36 changed release gate {gate}")
    if readiness["m36_design_detail_feature_binding"]["fabrication_ready"]:
        raise RuntimeError("M36 claimed fabrication readiness")

    for name, root in package_roots:
        after = {
            item["path"]: item["sha256"]
            for item in _read_json(root / "package-manifest.json")["artifacts"]}
        if source_hashes[name] != after:
            raise RuntimeError(f"M36 changed the {name} package")

    mismatches = _verify_baseline(baseline)
    if mismatches:
        raise RuntimeError(
            "M36 changed a pre-existing file: "
            + json.dumps(mismatches[:10]))

    for sheet in sheets:
        path = PACKAGE_DIR / "drawing-production" / sheet.path
        text = _pdf_text(path)
        if "NOT FOR FABRICATION" not in text.upper():
            raise RuntimeError(
                f"M36 sheet lost the banner: {sheet.entity_id}")
        if sheet.entity_id not in text:
            raise RuntimeError(
                f"M36 sheet lost its entity id: {sheet.entity_id}")
        if re.search(r"Ø\s*\d", text):
            raise RuntimeError(
                f"M36 sheet contains a fabricated hole diameter: "
                f"{sheet.drawing_number}")

    # ---------------------------------------------------------------------------------
    # Recovery evidence
    # ---------------------------------------------------------------------------------
    for name in _M36_REGISTERS:
        for suffix in (".json", ".csv"):
            source_path = PACKAGE_DIR / "registers" / f"{name}{suffix}"
            if source_path.is_file():
                destination = RECOVERY_DIR / f"{name}{suffix}"
                shutil.copy2(source_path, destination)
    _write_json(RECOVERY_DIR / "package-manifest.json", manifest)
    _write_json(RECOVERY_DIR / "verification.json", {
        "schema": "steelspec-m36-verification-1",
        "generated_on": DATE.isoformat(),
        "package_id": package_id,
        "source": source.as_dict(),
        "page": page.as_dict(),
        "ocr": ocr_text,
        "summary": summary,
        "qa_update": qa_update,
        "audit": audit,
        "release_gates": {
            gate: readiness.get(gate) for gate in _RELEASE_GATES},
        "m30_m31_m32_m33_m34_m35_unchanged": True,
        "fabrication_side_evidence_accessed": False,
        "no_invented_values": {
            "hole_diameter": False,
            "material_grade": False,
            "weld_extent": False,
            "member_applicability": False,
            "quantity": False,
        },
    })
    _write_json(RECOVERY_DIR / "preservation-verification.json", {
        "schema": "steelspec-m36-preservation-verification-1",
        "generated_on": DATE.isoformat(),
        "baseline_file_count": baseline["file_count"],
        "mismatches": mismatches,
        "m30_package_unchanged": True,
        "m31_package_unchanged": True,
        "m32_package_unchanged": True,
        "m33_package_unchanged": True,
        "m34_package_unchanged": True,
        "m35_package_unchanged": True,
        "prohibited_source_access": False,
        "statement": (
            "The M36 pre-existing baseline was re-verified. M36 added new files "
            "only; no pre-existing file, dirty work or M30-M35 package changed. "
            "No fabrication-side document was opened or ingested."),
    })
    _write_json(RECOVERY_DIR / "changed-file-manifest.json", {
        "schema": "steelspec-m36-changed-file-manifest-1",
        "generated_on": DATE.isoformat(),
        "files_added": sorted(_NEW_M36_FILES),
        "files_modified": [],
        "package": str(PACKAGE_DIR.relative_to(REPO)),
        "recovery": str(RECOVERY_DIR.relative_to(REPO)),
        "package_new_registers": [
            f"registers/{name}.json" for name in _M36_REGISTERS],
        "package_new_sheets": (
            f"drawing-production/m36-verified-sheets/"
            f"({len(sheets)} A3 sheets)"),
        "m30_m31_m32_m33_m34_m35_unchanged": True,
        "unauthorised_changes": mismatches,
    })

    print(json.dumps({
        "verdict": "M36_CORE_COMPLETE",
        "package": str(PACKAGE_DIR),
        "detail": DETAIL_REFERENCE,
        "source_sha256": source.sha256,
        "summary": summary,
        "component_rows": len(component_rows),
        "connection_rows": len(connection_rows),
        "sheets": len(sheets),
        "artifact_count": len(manifest.get("artifacts") or ()),
        "qa_update": qa_update,
        "audit": audit,
        "release_gates": {
            gate: readiness.get(gate) for gate in _RELEASE_GATES},
        "preservation_mismatches": mismatches,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
