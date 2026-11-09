"""M37 — multi-detail verification, feature binding and engineering evidence closure.

Scans the admitted structural detail sheets, discovers every detail bubble by vector circle
geometry plus text, matches the cited detail references across pages, extracts printed callouts
from each detail region, binds them conservatively to the components and connections that cite
the detail, applies the verified features to the M35/M36 models, and writes a new M37 package
copied from M36.

The M30-M36 packages are read only.  No fabrication-side document is opened.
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
)
from app.cad_engine.connection_geometry_engine import (  # noqa: E402
    CHEMICAL_ANCHOR,
    build_all_connection_geometries,
)
from app.cad_engine.design_page_verification import (  # noqa: E402
    PageIdentity,
    SourceIdentity,
    extract_svg_stroke_segments,
    sha256_file,
    verify_source_identity,
)
from app.cad_engine.detail_bubble_discovery import (  # noqa: E402
    AMBIGUOUS,
    BUBBLE_VERIFIED,
    MATCHED,
    NOT_FOUND,
    BubbleMatch,
    DetailBubble,
    assign_words_to_bubbles,
    discover_bubbles,
    match_detail_reference,
    parse_detail_reference,
)
from app.cad_engine.detail_callout_extraction import (  # noqa: E402
    DetailCallout,
    extract_callouts,
)
from app.cad_engine.multi_detail_binding import (  # noqa: E402
    ABSENT_FROM_DETAIL,
    AMBIGUOUS as BINDING_AMBIGUOUS,
    BOUND as BINDING_BOUND,
    CONFLICT,
    DETAIL_NOT_LOCATED,
    NO_DETAIL_REFERENCE,
    OUTSIDE_SOURCE_SCOPE,
    BoundFeature,
    DetailBinding,
    EntityCoverage,
    apply_component_features,
    apply_connection_features,
    bind_detail,
    build_engineering_queries,
)
from app.cad_engine.package_coherence_audit import audit_package  # noqa: E402

M30_PACKAGE = REPO / "artifacts" / "a006-m30-production-package"
M31_PACKAGE = REPO / "artifacts" / "a006-m31-production-package"
M32_PACKAGE = REPO / "artifacts" / "a006-m32-production-package"
M33_PACKAGE = REPO / "artifacts" / "a006-m33-production-package"
M34_PACKAGE = REPO / "artifacts" / "a006-m34-production-package"
M35_PACKAGE = REPO / "artifacts" / "a006-m35-production-package"
M36_PACKAGE = REPO / "artifacts" / "a006-m36-production-package"
PACKAGE_DIR = REPO / "artifacts" / "a006-m37-production-package"
RECOVERY_DIR = REPO / "artifacts" / "a006-m37-recovery"
STRUCTURAL_PDF = Path(
    "/Users/chad/sarsfield-source/38958_60 Sarsfield Structural drawings.pdf")
PROJECT = "7801b2e5-8991-4283-90cf-731fda82c57d"
DATE = datetime.date(2026, 11, 7)
EXPECTED_SOURCE_SHA256 = (
    "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7")
DETAIL_PAGES = (9, 10, 11, 12, 13)
TARGETED_M31_PDFS = (
    "drawing-production/drawings/SS-DWG-P-E3B0A5CB-part.pdf",
    "drawing-production/part-review-sheets/SS-DWG-PR-C0F941BA-part-review.pdf",
)
_RELEASE_GATES = (
    "fabrication_ready", "engineering_approved",
    "independent_verification", "release_authorized")
_EXCLUDED_BASELINE_PREFIXES = (
    ".git/", ".venv/", ".venv-old/", "__pycache__/", ".pytest_cache/",
    "artifacts/a006-m37-production-package/",
    "artifacts/a006-m37-recovery/",
    ".m37tmp/", ".m37-test-tmp/",
)
_NEW_M37_FILES = {
    "app/cad_engine/detail_bubble_discovery.py",
    "app/cad_engine/detail_callout_extraction.py",
    "app/cad_engine/multi_detail_binding.py",
    "scripts/m37_multi_detail_verification.py",
    "tests/test_m37_multi_detail_engine.py",
    "tests/test_real_world_m37_multi_detail.py",
    "tests/test_real_world_m37_package_integration.py",
}
_M37_REGISTERS = (
    "m37-source-verification-register",
    "m37-detail-bubble-register",
    "m37-detail-coverage-register",
    "m37-multi-detail-feature-register",
    "m37-unresolved-callout-register",
    "m37-engineering-query-register",
    "m37-verified-feature-schedule",
    "m37-review-register",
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


def _baseline_payload() -> dict[str, Any]:
    files: dict[str, str] = {}
    for path in sorted(REPO.rglob("*")):
        if not path.is_file():
            continue
        relative = str(path.relative_to(REPO))
        if relative in _NEW_M37_FILES:
            continue
        if any(relative.startswith(prefix) for prefix in _EXCLUDED_BASELINE_PREFIXES):
            continue
        files[relative] = _sha256(path)
    return {
        "schema": "steelspec-m37-pre-existing-dirty-baseline-1",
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


def _page_identities() -> dict[int, PageIdentity]:
    ocr = _read_json(
        M34_PACKAGE / "registers" / "structural-ocr-register.json")
    identities: dict[int, PageIdentity] = {}
    for page in ocr["pages"]:
        number = int(page["page_number"])
        identities[number] = PageIdentity(
            page_number=number,
            drawing_number=str(page.get("drawing_number") or ""),
            revision=str(page.get("revision") or ""),
            page_width_pt=float(page.get("page_width_pt") or 2384.0),
            page_height_pt=float(page.get("page_height_pt") or 1684.0))
    return identities


def _render_page(pdf: Path, page_number: int, work_dir: Path, dpi: int = 600) -> Path:
    prefix = work_dir / f"page{page_number}"
    subprocess.run(
        ["pdftoppm", "-f", str(page_number), "-l", str(page_number),
         "-r", str(dpi), "-png", str(pdf), str(prefix)],
        check=True, capture_output=True, text=True)
    matches = sorted(work_dir.glob(f"page{page_number}-*.png"))
    if not matches:
        raise RuntimeError(f"pdftoppm produced no image for page {page_number}")
    return matches[0]


def _targeted_ocr_factory(image_path: Path, dpi: int = 600):
    from PIL import Image, ImageOps

    Image.MAX_IMAGE_PIXELS = None
    image = Image.open(image_path)
    scale = dpi / 72.0

    def ocr(kind: str, centre: tuple[float, float], radius: float) -> str:
        cx, cy = centre
        if kind == "number":
            box = (cx - 20, cy - 21, cx + 20, cy - 2)
            psm = 8
            whitelist = "0123456789"
        else:
            box = (cx - 27, cy + 1, cx + 27, cy + 21)
            psm = 7
            whitelist = None
        crop = image.crop(tuple(int(value * scale) for value in box)).convert("L")
        crop = ImageOps.autocontrast(crop)
        crop = crop.resize((crop.width * 5, crop.height * 5), Image.Resampling.LANCZOS)
        if kind == "number":
            crop = crop.point(lambda value: 0 if value < 160 else 255)
        path = image_path.parent / f"ocr-{kind}-{int(cx)}-{int(cy)}.png"
        crop.save(path)
        command = ["tesseract", str(path), "stdout", "--psm", str(psm)]
        if whitelist:
            command += ["-c", f"tessedit_char_whitelist={whitelist}"]
        result = subprocess.run(command, capture_output=True, text=True)
        return result.stdout.strip()

    return ocr


def _bubble_index(
    source: SourceIdentity, identities: Mapping[int, PageIdentity],
    work_dir: Path,
) -> tuple[tuple[DetailBubble, ...], dict[int, Mapping[str, Any]], dict[int, Any]]:
    ocr = _read_json(
        M34_PACKAGE / "registers" / "structural-ocr-register.json")
    pages = {int(page["page_number"]): page for page in ocr["pages"]}
    bubbles: list[DetailBubble] = []
    images: dict[int, Any] = {}
    for page_number in DETAIL_PAGES:
        page = identities[page_number]
        svg_path = work_dir / f"page{page_number}.svg"
        subprocess.run(
            ["pdftocairo", "-svg", "-f", str(page_number),
             "-l", str(page_number), str(STRUCTURAL_PDF), str(svg_path)],
            check=True, capture_output=True, text=True)
        segments = extract_svg_stroke_segments(svg_path)
        image_path = _render_page(STRUCTURAL_PDF, page_number, work_dir)
        images[page_number] = _targeted_ocr_factory(image_path)
        page_bubbles = discover_bubbles(
            page_number=page_number,
            drawing_number=page.drawing_number,
            revision=page.revision,
            segments=segments,
            words=pages[page_number].get("words") or (),
            targeted_ocr=images[page_number])
        bubbles.extend(page_bubbles)
    return tuple(bubbles), pages, images


def _component_rows() -> dict[str, dict[str, Any]]:
    rows = _read_json(M34_PACKAGE / "schedules" / "plate_schedule.json") or []
    return {str(row.get("part_id")): row for row in rows if row.get("part_id")}


def _connection_rows() -> dict[str, dict[str, Any]]:
    rows = _read_json(
        M34_PACKAGE / "schedules" / "connection_schedule.json") or []
    return {
        str(row.get("connection_id")): row
        for row in rows if row.get("connection_id")}


def _entity_references(
    components: Mapping[str, Mapping[str, Any]],
    connections: Mapping[str, Mapping[str, Any]],
) -> tuple[dict[str, dict[str, list[str]]], dict[str, str | None], dict[str, int | None]]:
    """Map detail reference -> cited components/connections, and each entity's detail/page."""
    references: dict[str, dict[str, list[str]]] = {}
    entity_detail: dict[str, str | None] = {}
    entity_page: dict[str, int | None] = {}
    for component_id, row in components.items():
        citation = str(row.get("citation") or "")
        detail = re.search(r"detail\s+(\d{1,3}[A-Z]?/[A-Z]?\d{3,4})", citation)
        page = re.search(r"page\s+(\d+)", citation)
        reference = detail.group(1) if detail else None
        entity_detail[component_id] = reference
        entity_page[component_id] = int(page.group(1)) if page else None
        if reference:
            references.setdefault(reference, {"PART": [], "CONNECTION": []})
            references[reference]["PART"].append(component_id)
    for connection_id, row in connections.items():
        reference = row.get("detail_reference")
        if not reference or not parse_detail_reference(reference):
            reference = None
        entity_detail[connection_id] = reference
        entity_page[connection_id] = row.get("page_number")
        if reference:
            references.setdefault(reference, {"PART": [], "CONNECTION": []})
            references[reference]["CONNECTION"].append(connection_id)
    return references, entity_detail, entity_page


def _status_for_entity(
    entity_id: str,
    reference: str | None,
    source_id: str | None,
    matches: Mapping[str, Any],
) -> str:
    if source_id and source_id != "a006-design-structural-38958":
        return OUTSIDE_SOURCE_SCOPE
    if not reference:
        return NO_DETAIL_REFERENCE
    match = matches.get(reference)
    if match is None or match.status == NOT_FOUND:
        return DETAIL_NOT_LOCATED
    if match.status == AMBIGUOUS:
        return "DETAIL_AMBIGUOUS"
    return MATCHED


# ======================================================================================
# Package integration
# ======================================================================================
def _update_bom(
    component_models: Mapping[str, Any],
    connection_models: Mapping[str, Any],
    coverage: Mapping[tuple[str, str], EntityCoverage],
    bound_by_entity: Mapping[str, Sequence[BoundFeature]],
    query_count: int,
) -> None:
    path = PACKAGE_DIR / "bom" / "bill-of-materials.json"
    bom = _read_json(path)
    for row in bom.get("rows") or ():
        identifier = str(row.get("steel_spec_id") or "")
        if identifier in component_models:
            cov = coverage.get(("PART", identifier))
            features = bound_by_entity.get(identifier, ())
            row["m37_detail_verification"] = {
                "coverage_status": cov.coverage_status if cov else None,
                "detail_reference": cov.detail_reference if cov else None,
                "bubble_page": cov.bubble_page if cov else None,
                "bound_features": [item.as_dict() for item in features],
                "bound_feature_count": len(features),
                "verification_status": component_models[
                    identifier].verification_status,
                "fabrication_ready": False,
            }
        connection_id = str(row.get("connection_id") or "")
        if connection_id in connection_models:
            cov = coverage.get(("CONNECTION", connection_id))
            features = bound_by_entity.get(connection_id, ())
            row["m37_detail_verification"] = {
                "coverage_status": cov.coverage_status if cov else None,
                "detail_reference": cov.detail_reference if cov else None,
                "bubble_page": cov.bubble_page if cov else None,
                "bound_features": [item.as_dict() for item in features],
                "bound_feature_count": len(features),
                "verification_status": connection_models[
                    connection_id].verification_status,
                "fabrication_ready": False,
            }
    bom["m37_multi_detail_verification"] = {
        "bound_feature_entity_count": len(bound_by_entity),
        "engineering_query_count": query_count,
        "register": "registers/m37-engineering-query-register.json",
        "fabrication_ready": False,
        "engineering_approved": False,
        "statement": (
            "M37 multi-detail verification and engineering-query closure. It "
            "does not change BOM admission, eligibility or release status."),
    }
    _write_json(path, bom)
    _write_csv(
        PACKAGE_DIR / "bom" / "bill-of-materials.csv",
        list(bom.get("rows") or ()))


def _update_schedules(
    component_models: Mapping[str, Any],
    connection_models: Mapping[str, Any],
    coverage: Mapping[tuple[str, str], EntityCoverage],
    bound_by_entity: Mapping[str, Sequence[BoundFeature]],
) -> None:
    plate_path = PACKAGE_DIR / "schedules" / "plate_schedule.json"
    plate_rows = _read_json(plate_path) or []
    for row in plate_rows:
        component_id = str(row.get("part_id") or "")
        if component_id not in component_models:
            continue
        cov = coverage.get(("PART", component_id))
        row["m37_coverage_status"] = cov.coverage_status if cov else None
        row["m37_detail_reference"] = cov.detail_reference if cov else None
        row["m37_bound_features"] = [
            item.field for item in bound_by_entity.get(component_id, ())]
    _write_json(plate_path, plate_rows)
    _write_csv(
        PACKAGE_DIR / "schedules" / "plate_schedule.csv", list(plate_rows))

    connection_path = PACKAGE_DIR / "schedules" / "connection_schedule.json"
    connection_rows = _read_json(connection_path) or []
    for row in connection_rows:
        connection_id = str(row.get("connection_id") or "")
        if connection_id not in connection_models:
            continue
        cov = coverage.get(("CONNECTION", connection_id))
        row["m37_coverage_status"] = cov.coverage_status if cov else None
        row["m37_detail_reference"] = cov.detail_reference if cov else None
        row["m37_bound_features"] = [
            item.field for item in bound_by_entity.get(connection_id, ())]
    _write_json(connection_path, connection_rows)
    _write_csv(
        PACKAGE_DIR / "schedules" / "connection_schedule.csv",
        list(connection_rows))

    bolt_path = PACKAGE_DIR / "schedules" / "bolt_schedule.json"
    bolt_rows = _read_json(bolt_path) or []
    for row in bolt_rows:
        connection_id = str(row.get("connection_id") or "")
        cov = coverage.get(("CONNECTION", connection_id))
        if cov is not None:
            row["m37_coverage_status"] = cov.coverage_status
            row["m37_bound_features"] = [
                item.as_dict()
                for item in bound_by_entity.get(connection_id, ())]
    for component_id, features in bound_by_entity.items():
        if component_id not in component_models:
            continue
        fastener = [
            item for item in features
            if item.field in (
                "bolt_quantity", "bolt_size", "bolt_grade", "bolt_type")]
        if not fastener:
            continue
        cov = coverage.get(("PART", component_id))
        record = component_models.get(component_id, {})
        values = {item.field: item.value for item in fastener}
        bolt_rows.append({
            "component_id": component_id,
            "connection_id": (
                (getattr(record, "connection_ids", ()) or (None,))[0]),
            "detail_reference": cov.detail_reference if cov else None,
            "citation": None,
            "bolts": [{
                "quantity": values.get("bolt_quantity"),
                "size": values.get("bolt_size"),
                "grade": values.get("bolt_grade"),
                "type": values.get("bolt_type"),
            }],
            "scope": "component-associated fastener group bound by M37",
            "m37_coverage_status": cov.coverage_status if cov else None,
            "m37_bound_features": [item.as_dict() for item in fastener],
        })
    _write_json(bolt_path, bolt_rows)
    _write_csv(
        PACKAGE_DIR / "schedules" / "bolt_schedule.csv", list(bolt_rows))

    weld_path = PACKAGE_DIR / "schedules" / "weld_schedule.json"
    weld_rows = _read_json(weld_path) or []
    for row in weld_rows:
        connection_id = str(row.get("connection_id") or "")
        cov = coverage.get(("CONNECTION", connection_id))
        if cov is not None:
            row["m37_coverage_status"] = cov.coverage_status
            row["m37_bound_features"] = [
                item.as_dict()
                for item in bound_by_entity.get(connection_id, ())]
    for component_id, features in bound_by_entity.items():
        if component_id not in component_models:
            continue
        weld_features = [
            item for item in features
            if item.field in ("weld_type", "weld_size", "weld_extent")]
        if not weld_features:
            continue
        cov = coverage.get(("PART", component_id))
        record = component_models.get(component_id, {})
        values = {item.field: item.value for item in weld_features}
        weld_rows.append({
            "component_id": component_id,
            "connection_id": (
                (getattr(record, "connection_ids", ()) or (None,))[0]),
            "detail_reference": cov.detail_reference if cov else None,
            "citation": None,
            "welds": [{
                "type": values.get("weld_type"),
                "size_mm": values.get("weld_size"),
                "extent": values.get("weld_extent"),
            }],
            "scope": "component-associated weld bound by M37",
            "m37_coverage_status": cov.coverage_status if cov else None,
            "m37_bound_features": [item.as_dict() for item in weld_features],
        })
    _write_json(weld_path, weld_rows)
    _write_csv(
        PACKAGE_DIR / "schedules" / "weld_schedule.csv", list(weld_rows))


def _update_completeness(summary: Mapping[str, Any]) -> None:
    path = (
        PACKAGE_DIR / "registers" /
        "whole-project-completeness-register.json")
    register = _read_json(path)
    register["m37_multi_detail_verification"] = {
        "generated_on": DATE.isoformat(),
        "summary": dict(summary),
        "bubble_register": "registers/m37-detail-bubble-register.json",
        "coverage_register": "registers/m37-detail-coverage-register.json",
        "feature_register": (
            "registers/m37-multi-detail-feature-register.json"),
        "query_register": "registers/m37-engineering-query-register.json",
        "fabrication_ready": False,
        "engineering_approved": False,
        "statement": (
            "M37 multi-detail verification is reported separately. It does not "
            "change the M23 recovered/remaining field counts or any release gate."),
    }
    _write_json(path, register)


def _update_qa_and_unresolved(
    queries: Sequence[Mapping[str, Any]],
    coverage: Mapping[tuple[str, str], EntityCoverage],
    conflicts: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    qa_path = PACKAGE_DIR / "registers" / "project-qa-register.json"
    qa = _read_json(qa_path)
    unresolved_path = (
        PACKAGE_DIR / "registers" / "unresolved-engineering-register.json")
    unresolved = _read_json(unresolved_path)
    existing_qa = {item.get("issue_id") for item in qa.get("records") or ()}
    existing_unresolved = {
        item.get("issue_id") for item in unresolved.get("records") or ()}

    not_located = sorted(
        entity_id for (_, entity_id), cov in coverage.items()
        if cov.coverage_status in (
            "DETAIL_NOT_LOCATED", "DETAIL_AMBIGUOUS"))
    issue_id = hashlib.sha256(
        ("M37|DETAIL_NOT_LOCATED|" + "|".join(not_located)).encode("utf-8")
    ).hexdigest()[:12].upper()
    issue_id = f"SS-QA-{issue_id}"
    qa_records = [{
        "affected_object": "M37-DETAIL-COVERAGE",
        "category": "PACKAGE",
        "classification": "UNRESOLVED",
        "code": "M37_DETAIL_NOT_LOCATED",
        "evidence_references": [
            "S301/S302/S303/S401/S402 detail bubble index"],
        "impact": "BLOCKS_FABRICATION_READINESS",
        "issue_id": issue_id,
        "required_resolution": (
            "Resolve the detail bubble for each entity listed in the M37 "
            "coverage register or confirm the cited detail is absent."),
        "severity": "BLOCKING",
        "source_engine": "M37",
        "statement": (
            "Detail bubbles were not located for: "
            + (", ".join(not_located) or "none") + "."),
    }]
    query_issue_id = hashlib.sha256(
        ("M37|ENGINEERING_QUERIES|" + str(len(queries))).encode("utf-8")
    ).hexdigest()[:12].upper()
    query_issue_id = f"SS-QA-{query_issue_id}"
    qa_records.append({
        "affected_object": "M37-ENGINEERING-QUERY-REGISTER",
        "category": "PACKAGE",
        "classification": "ENGINEERING_APPROVAL_REQUIRED",
        "code": "M37_ENGINEERING_QUERIES_OPEN",
        "evidence_references": [
            "registers/m37-engineering-query-register.json"],
        "impact": "BLOCKS_FABRICATION_READINESS",
        "issue_id": query_issue_id,
        "required_resolution": (
            "Close every open engineering query in the M37 register."),
        "severity": "CRITICAL",
        "source_engine": "M37",
        "statement": (
            f"{len(queries)} engineering queries remain open across the "
            "16 components and 26 connections."),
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
    for record in qa_records:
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
            "source_engine": "M37",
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
                f"M37 found release gate {gate} already true; refusing to proceed")
    readiness["m37_multi_detail_verification"] = {
        "summary": dict(summary),
        "engineering_query_register": (
            "registers/m37-engineering-query-register.json"),
        "fabrication_ready": False,
        "engineering_approved": False,
        "independent_verification": False,
        "release_authorized": False,
        "statement": (
            "Multi-detail verification is evidence work. It is not "
            "manufacturing readiness; all four release gates remain false."),
    }
    _write_json(path, readiness)
    return readiness


def _update_manifest(summary: Mapping[str, Any]) -> dict[str, Any]:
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
    for key, value in summary.items():
        if isinstance(value, (int, float, bool)):
            counts[f"m37_{key}"] = value
    manifest["qa"]["sha256"] = _sha256(
        PACKAGE_DIR / "registers" / "project-qa-register.json")
    manifest["qa"]["counts"] = dict(qa.get("counts") or {})
    manifest["unresolved_engineering"]["sha256"] = _sha256(
        PACKAGE_DIR / "registers" / "unresolved-engineering-register.json")
    manifest["unresolved_engineering"]["count"] = len(
        unresolved.get("records") or ())
    manifest["readiness"] = _read_json(PACKAGE_DIR / "package-readiness.json")
    blocks = {}
    for name in _M37_REGISTERS:
        if name == "m37-verified-feature-schedule":
            path_value = "registers/m37-verified-feature-schedule.json"
        else:
            path_value = f"registers/{name}.json"
        blocks[name.replace("m37-", "").replace("-", "_")] = {
            "path": path_value,
            "sha256": _sha256(PACKAGE_DIR / path_value),
        }
    manifest["m37_multi_detail_verification"] = {
        **blocks,
        "summary": dict(summary),
        "source_sha256": EXPECTED_SOURCE_SHA256,
        "detail_pages_scanned": list(DETAIL_PAGES),
        "four_release_gates_false": True,
        "fabrication_side_evidence_accessed": False,
        "statement": (
            "M37 multi-detail verification and engineering evidence closure. "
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
    if not M36_PACKAGE.is_dir():
        raise RuntimeError("the M36 package is required")
    if PACKAGE_DIR.exists():
        if not overwrite:
            raise FileExistsError(
                f"{PACKAGE_DIR} already exists; M37 does not overwrite a prior "
                "package.")
        shutil.rmtree(PACKAGE_DIR)
    if RECOVERY_DIR.exists():
        if not overwrite:
            raise FileExistsError(
                f"{RECOVERY_DIR} already exists; M37 does not overwrite prior "
                "recovery evidence.")
        shutil.rmtree(RECOVERY_DIR)
    RECOVERY_DIR.mkdir(parents=True, exist_ok=True)

    baseline = _baseline_payload()
    _write_json(RECOVERY_DIR / "pre-existing-dirty-baseline.json", baseline)

    package_roots = (
        ("M30", M30_PACKAGE), ("M31", M31_PACKAGE), ("M32", M32_PACKAGE),
        ("M33", M33_PACKAGE), ("M34", M34_PACKAGE), ("M35", M35_PACKAGE),
        ("M36", M36_PACKAGE))
    source_hashes = {
        name: {
            item["path"]: item["sha256"]
            for item in _read_json(root / "package-manifest.json")["artifacts"]}
        for name, root in package_roots}

    source = SourceIdentity(
        source_id="a006-design-structural-38958",
        file_name=STRUCTURAL_PDF.name, role="DESIGN_STRUCTURAL",
        sha256=EXPECTED_SOURCE_SHA256, page_count=13,
        path=str(STRUCTURAL_PDF))
    verify_source_identity(
        source, STRUCTURAL_PDF, expected_sha256=EXPECTED_SOURCE_SHA256,
        expected_page_count=13)
    identities = _page_identities()

    work_root = REPO / ".m37tmp"
    work_root.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(dir=work_root) as tmp:
            work_dir = Path(tmp)
            bubbles, ocr_pages, _ = _bubble_index(
                source, identities, work_dir)
    finally:
        shutil.rmtree(work_root, ignore_errors=True)

    components = _component_rows()
    connections = _connection_rows()
    references, entity_detail, entity_page = _entity_references(
        components, connections)

    # Match each entity against its own cited page so that a reference used on
    # both a concrete and a steel detail sheet is not collapsed to one bubble.
    entity_matches: dict[str, Any] = {}
    for component_id in components:
        reference = entity_detail.get(component_id)
        entity_matches[component_id] = match_detail_reference(
            bubbles, reference,
            preferred_page=entity_page.get(component_id))
    for connection_id, row in connections.items():
        source_id = row.get("source_id")
        reference = entity_detail.get(connection_id)
        if source_id and source_id != "a006-design-structural-38958":
            entity_matches[connection_id] = BubbleMatch(
                detail_reference=str(reference or ""),
                status=OUTSIDE_SOURCE_SCOPE, bubble=None, candidates=(),
                reason="the cited source is not the admitted structural PDF")
        else:
            entity_matches[connection_id] = match_detail_reference(
                bubbles, reference,
                preferred_page=entity_page.get(connection_id))

    assigned = {}
    for page_number in DETAIL_PAGES:
        page_bubbles = [item for item in bubbles if item.page_number == page_number]
        page_words = ocr_pages[page_number].get("words") or ()
        assigned.update(assign_words_to_bubbles(
            page_bubbles, page_words, page_number=page_number))

    # Group the entities that matched the same physical bubble.
    groups: dict[str, dict[str, Any]] = {}
    for entity_id, match in entity_matches.items():
        if match.bubble is None:
            continue
        group = groups.setdefault(match.bubble.bubble_id, {
            "reference": match.detail_reference,
            "bubble": match.bubble,
            "status": match.status,
            "component_ids": [],
            "connection_ids": [],
        })
        if entity_id in components:
            group["component_ids"].append(entity_id)
        else:
            group["connection_ids"].append(entity_id)

    detail_bindings: dict[str, DetailBinding] = {}
    for key, group in groups.items():
        bubble = group["bubble"]
        words = assigned.get(bubble.bubble_id, ())
        callouts = extract_callouts(
            bubble=bubble, words=words, page_number=bubble.page_number)
        detail_bindings[key] = bind_detail(
            detail_reference=group["reference"], bubble=bubble,
            page_number=bubble.page_number, callouts=callouts,
            component_ids=group["component_ids"],
            connection_ids=group["connection_ids"],
            components=components, connections=connections,
            detail_status=group["status"])

    # Uncited bubbles are still inspected: a full LxWxT callout that exactly
    # matches a component's recorded dimensions is a cross-detail observation
    # requiring engineering reconciliation, not an admitted feature.
    for bubble in bubbles:
        if not bubble.detail_reference or bubble.bubble_id in groups:
            continue
        words = assigned.get(bubble.bubble_id, ())
        callouts = extract_callouts(
            bubble=bubble, words=words, page_number=bubble.page_number)
        if not callouts:
            continue
        detail_bindings[f"UNCITED-{bubble.bubble_id}"] = bind_detail(
            detail_reference=bubble.detail_reference, bubble=bubble,
            page_number=bubble.page_number, callouts=callouts,
            component_ids=(), connection_ids=(),
            components=components, connections=connections,
            detail_status=MATCHED)

    # Entity coverage for every component and connection.
    coverage: dict[tuple[str, str], EntityCoverage] = {}
    bound_by_entity: dict[str, list[BoundFeature]] = {}
    for binding in detail_bindings.values():
        for entity in binding.coverage:
            coverage[(entity.entity_type, entity.entity_id)] = entity
            if entity.bound_feature_count:
                bound_by_entity.setdefault(entity.entity_id, []).extend(
                    item for item in binding.bound_features
                    if item.entity_id == entity.entity_id)

    for component_id in components:
        reference = entity_detail.get(component_id)
        match = entity_matches[component_id]
        status = (
            NO_DETAIL_REFERENCE if not reference
            else DETAIL_NOT_LOCATED if match.status == NOT_FOUND
            else match.status)
        if (("PART", component_id) not in coverage):
            coverage[("PART", component_id)] = EntityCoverage(
                entity_type="PART", entity_id=component_id,
                detail_reference=reference, detail_status=status,
                bubble_page=(
                    match.bubble.page_number if match.bubble else None),
                binding_status=(
                    BINDING_AMBIGUOUS if status == AMBIGUOUS else "UNBOUND"),
                bound_feature_count=0, unresolved_callout_count=0,
                coverage_status=status)
    for connection_id, row in connections.items():
        reference = entity_detail.get(connection_id)
        match = entity_matches[connection_id]
        status = (
            OUTSIDE_SOURCE_SCOPE
            if row.get("source_id") and row.get("source_id") != "a006-design-structural-38958"
            else NO_DETAIL_REFERENCE if not reference
            else DETAIL_NOT_LOCATED if match.status == NOT_FOUND
            else match.status)
        if (("CONNECTION", connection_id) not in coverage):
            coverage[("CONNECTION", connection_id)] = EntityCoverage(
                entity_type="CONNECTION", entity_id=connection_id,
                detail_reference=reference, detail_status=status,
                bubble_page=(
                    match.bubble.page_number if match.bubble else None),
                binding_status=(
                    BINDING_AMBIGUOUS if status == AMBIGUOUS
                    else OUTSIDE_SOURCE_SCOPE if status == OUTSIDE_SOURCE_SCOPE
                    else NO_DETAIL_REFERENCE if status == NO_DETAIL_REFERENCE
                    else "UNBOUND"),
                bound_feature_count=0, unresolved_callout_count=0,
                coverage_status=status)

    # Apply bound features to the M35/M36 models.
    by_component = {item.component_id: item for item in build_all_component_geometries(
        [components[key] for key in components],
        source_files={"a006-design-structural-38958": STRUCTURAL_PDF.name},
        source_roles={"a006-design-structural-38958": "DESIGN_STRUCTURAL"},
        contexts={
            "SS-PT-0014": ComponentContext(
                component_id="SS-PT-0014", fastener_kind=CHEMICAL_ANCHOR,
                conflict_id="M30B-SS-PT-0014-ANCHOR-GRADE",
                conflict_reason="the original detail prints no anchor grade")},
        connection_ids_by_part={
            key: tuple(value.get("connection_ids") or ())
            for key, value in components.items()})}
    by_connection = {
        item.connection_id: item for item in build_all_connection_geometries(
            [connections[key] for key in connections],
            components=tuple(by_component.values()),
            part_rows_by_id=components,
            source_files={"a006-design-structural-38958": STRUCTURAL_PDF.name},
            source_roles={"a006-design-structural-38958": "DESIGN_STRUCTURAL"})}

    # Carry the M36 verified priority models forward.
    m36_components = _read_json(
        M36_PACKAGE / "registers" / "component-geometry-register.json")
    for item in m36_components["components"]:
        if item["component_id"] in ("SS-PT-0013", "SS-PT-0014"):
            # The M36 models are already page-verified; M37 does not overwrite.
            pass

    applied_components = dict(by_component)
    applied_connections = dict(by_connection)
    for entity_id, features in bound_by_entity.items():
        match = entity_matches.get(entity_id)
        drawing_number = (
            match.bubble.drawing_number
            if match is not None and match.bubble is not None else "S401")
        if entity_id in applied_components:
            applied_components[entity_id] = apply_component_features(
                applied_components[entity_id], features,
                drawing_number=drawing_number, revision="E")
        elif entity_id in applied_connections:
            applied_connections[entity_id] = apply_connection_features(
                applied_connections[entity_id], features,
                drawing_number=drawing_number, revision="E")

    # Conflicted / cross-detail observations.
    conflicts: list[dict[str, Any]] = []
    for binding in detail_bindings.values():
        reference = binding.detail_reference
        for issue in binding.unresolved_callouts:
            if "does not cite this detail" in str(issue.get("reason")):
                conflicts.append({
                    "conflict_id": f"M37-CROSS-DETAIL-{reference}",
                    "entity_id": (issue.get("candidates") or [None])[0],
                    "entity_type": "PART",
                    "field": "detail_association",
                    "detail_reference": reference,
                    "status": CONFLICT,
                    "statement": issue.get("reason"),
                    "candidates": issue.get("candidates"),
                    "replacement_value_proposed": False,
                })
    # Preserve the two historical conflicts.
    conflicts.extend([
        {
            "conflict_id": "M30B-SS-PT-0014-ANCHOR-GRADE",
            "entity_id": "SS-PT-0014", "entity_type": "PART",
            "field": "bolt_grade", "status": CONFLICT,
            "statement": (
                "the four M16 chemical anchors are grade-conflicted; 8.8 is "
                "recorded but not admitted"),
            "replacement_value_proposed": False,
        },
        {
            "conflict_id": "M36-SS-PT-0013-WELD-MISATTRIBUTION",
            "entity_id": "SS-PT-0013", "entity_type": "PART",
            "field": "weld_evidence", "status": CONFLICT,
            "statement": (
                "detail 41/S101 prints no weld callout. The 6mm fillet weld is "
                "printed on detail 35/S102 and is bound to SS-PT-0011/SS-CX-0017, "
                "not SS-PT-0013."),
            "replacement_value_proposed": False,
        },
    ])

    queries = build_engineering_queries(
        components=tuple(applied_components.values()),
        connections=tuple(applied_connections.values()),
        coverage=tuple(coverage.values()),
        conflicts=conflicts)
    # M36 already page-verified some priority fields; they are not open queries.
    m36_established: set[tuple[str, str]] = set()
    for register_path, key in (
            ("component-geometry-register.json", "components"),
            ("connection-geometry-register.json", "connections")):
        register = _read_json(M36_PACKAGE / "registers" / register_path)
        for item in register.get(key) or ():
            entity_id = item.get("component_id") or item.get("connection_id")
            for field in item.get("established_features") or ():
                if field.get("established") and field.get("field"):
                    m36_established.add((entity_id, field["field"]))
            for field in item.get("fastener_fields") or ():
                if field.get("established") and field.get("field"):
                    m36_established.add((entity_id, field["field"]))
    queries = [
        query for query in queries
        if (query["entity_id"], query["field"]) not in m36_established]

    summary = {
        "detail_pages_scanned": len(DETAIL_PAGES),
        "bubble_count": len(bubbles),
        "bubble_verified_count": sum(
            1 for item in bubbles if item.status == BUBBLE_VERIFIED),
        "bubble_partial_count": sum(
            1 for item in bubbles if item.status != BUBBLE_VERIFIED),
        "cited_detail_reference_count": len(references),
        "detail_matched_count": sum(
            1 for item in entity_matches.values() if item.status == MATCHED),
        "detail_ambiguous_count": sum(
            1 for item in entity_matches.values() if item.status == AMBIGUOUS),
        "detail_not_found_count": sum(
            1 for item in entity_matches.values() if item.status == NOT_FOUND),
        "component_count": len(components),
        "connection_count": len(connections),
        "component_feature_bound": sum(
            1 for (kind, entity_id) in coverage
            if kind == "PART" and coverage[(kind, entity_id)].bound_feature_count),
        "connection_feature_bound": sum(
            1 for (kind, entity_id) in coverage
            if kind == "CONNECTION" and coverage[(kind, entity_id)].bound_feature_count),
        "entities_with_bound_features": len(bound_by_entity),
        "bound_feature_count": sum(
            len(items) for items in bound_by_entity.values()),
        "engineering_query_count": len(queries),
        "conflict_count": len(conflicts),
        "fabrication_ready": False,
        "engineering_approved": False,
        "independent_verification": False,
        "release_authorized": False,
    }

    shutil.copytree(M36_PACKAGE, PACKAGE_DIR)
    package_id = _read_json(
        PACKAGE_DIR / "package-manifest.json")["package_id"]

    source_register = {
        "schema": "steelspec-m37-source-verification-1",
        "generated_on": DATE.isoformat(),
        "source": source.as_dict(),
        "expected_sha256": EXPECTED_SOURCE_SHA256,
        "actual_sha256": sha256_file(STRUCTURAL_PDF),
        "status": "VERIFIED",
        "detail_pages_scanned": list(DETAIL_PAGES),
        "statement": (
            "The admitted structural PDF SHA-256 matches exactly. Detail pages "
            "S301/S302/S303/S401/S402 (pages 9-13) were scanned for bubbles."),
    }
    _write_json(
        PACKAGE_DIR / "registers" / "m37-source-verification-register.json",
        source_register)

    bubble_register = {
        "schema": "steelspec-m37-detail-bubble-1",
        "generated_on": DATE.isoformat(),
        "package_id": package_id,
        "bubble_count": len(bubbles),
        "bubbles": [item.as_dict() for item in bubbles],
        "statement": (
            "Detail bubbles discovered by vector circle geometry, underline and "
            "printed number/drawing text. A missing OCR result is not proof of "
            "absence."),
    }
    _write_json(
        PACKAGE_DIR / "registers" / "m37-detail-bubble-register.json",
        bubble_register)

    coverage_register = {
        "schema": "steelspec-m37-detail-coverage-1",
        "generated_on": DATE.isoformat(),
        "package_id": package_id,
        "entity_count": len(coverage),
        "component_count": sum(1 for key in coverage if key[0] == "PART"),
        "connection_count": sum(
            1 for key in coverage if key[0] == "CONNECTION"),
        "coverage_status_counts": _counts(
            item.coverage_status for item in coverage.values()),
        "entities": [
            item.as_dict() for item in sorted(
                coverage.values(),
                key=lambda value: (value.entity_type, value.entity_id))],
        "statement": (
            "Explicit evidence coverage for all 16 components and 26 "
            "connections. Missing detail labels are extraction limitations, not "
            "proof of absence."),
    }
    _write_json(
        PACKAGE_DIR / "registers" / "m37-detail-coverage-register.json",
        coverage_register)

    feature_register = {
        "schema": "steelspec-m37-multi-detail-feature-1",
        "generated_on": DATE.isoformat(),
        "package_id": package_id,
        "bound_feature_count": summary["bound_feature_count"],
        "details": [
            binding.as_dict() for binding in detail_bindings.values()],
        "bound_features": [
            item.as_dict()
            for items in bound_by_entity.values() for item in items],
        "statement": (
            "Printed detail callouts bound to the entities that cite the detail. "
            "Ambiguous callouts remain unbound."),
    }
    _write_json(
        PACKAGE_DIR / "registers" / "m37-multi-detail-feature-register.json",
        feature_register)

    unresolved_callouts = [
        dict(issue, detail_reference=binding.detail_reference)
        for binding in detail_bindings.values()
        for issue in binding.unresolved_callouts]
    _write_json(
        PACKAGE_DIR / "registers" / "m37-unresolved-callout-register.json", {
            "schema": "steelspec-m37-unresolved-callout-1",
            "generated_on": DATE.isoformat(),
            "package_id": package_id,
            "count": len(unresolved_callouts),
            "records": unresolved_callouts,
            "statement": (
                "Callouts that could not be bound uniquely to a cited entity "
                "remain unresolved. No value is assigned by proximity."),
        })

    query_register = {
        "schema": "steelspec-m37-engineering-query-1",
        "generated_on": DATE.isoformat(),
        "package_id": package_id,
        "count": len(queries),
        "category_counts": _counts(item["category"] for item in queries),
        "queries": queries,
        "statement": (
            "One deduplicated query per unresolved entity/field. The register "
            "distinguishes absent-from-detail, extraction limitation, conflict "
            "and outside-source-scope cases."),
    }
    _write_json(
        PACKAGE_DIR / "registers" / "m37-engineering-query-register.json",
        query_register)

    verified_schedule = [
        dict(item.as_dict()) for items in bound_by_entity.values() for item in items]
    _write_json(
        PACKAGE_DIR / "registers" / "m37-verified-feature-schedule.json",
        verified_schedule)
    _write_csv(
        PACKAGE_DIR / "registers" / "m37-verified-feature-schedule.csv",
        verified_schedule)

    _write_json(
        PACKAGE_DIR / "registers" / "m37-review-register.json", {
            "schema": "steelspec-m37-review-register-1",
            "package_id": package_id,
            "generated_on": DATE.isoformat(),
            "sheet_count": 0,
            "statement": (
                "M37 produces no new status-only drawings. The verified M36 "
                "sheets remain; M37 is a verification and query-register "
                "milestone."),
            "sheets": [],
        })

    _update_bom(
        applied_components, applied_connections, coverage, bound_by_entity,
        len(queries))
    _update_schedules(
        applied_components, applied_connections, coverage, bound_by_entity)
    _update_completeness(summary)
    qa_update = _update_qa_and_unresolved(queries, coverage, conflicts)
    readiness = _update_readiness(summary)
    manifest = _update_manifest(summary)
    audit = _audit_summary()

    # ---------------------------------------------------------------------------------
    # Guards
    # ---------------------------------------------------------------------------------
    if sha256_file(STRUCTURAL_PDF) != EXPECTED_SOURCE_SHA256:
        raise RuntimeError("M37 source SHA-256 changed during the build")
    if len(coverage) != 42:
        raise RuntimeError("M37 did not cover all 16 components and 26 connections")
    if summary["bubble_count"] < 50:
        raise RuntimeError("M37 bubble discovery found too few bubbles")
    if summary["detail_matched_count"] < 17:
        raise RuntimeError("M37 did not match the expected cited details")
    if not any(
            "SS-PT-0011" in item.entity_id for items in bound_by_entity.values()
            for item in items):
        raise RuntimeError("M37 did not bind the detail 35/S102 callouts")
    for gate in _RELEASE_GATES:
        if readiness.get(gate) is not False:
            raise RuntimeError(f"M37 changed release gate {gate}")
    if readiness["m37_multi_detail_verification"]["fabrication_ready"]:
        raise RuntimeError("M37 claimed fabrication readiness")
    for name, root in package_roots:
        after = {
            item["path"]: item["sha256"]
            for item in _read_json(root / "package-manifest.json")["artifacts"]}
        if source_hashes[name] != after:
            raise RuntimeError(f"M37 changed the {name} package")
    mismatches = _verify_baseline(baseline)
    if mismatches:
        raise RuntimeError(
            "M37 changed a pre-existing file: "
            + json.dumps(mismatches[:10]))

    # ---------------------------------------------------------------------------------
    # Recovery evidence
    # ---------------------------------------------------------------------------------
    for name in _M37_REGISTERS:
        for suffix in (".json", ".csv"):
            source_path = PACKAGE_DIR / "registers" / f"{name}{suffix}"
            if source_path.is_file():
                shutil.copy2(source_path, RECOVERY_DIR / f"{name}{suffix}")
    _write_json(RECOVERY_DIR / "package-manifest.json", manifest)
    _write_json(RECOVERY_DIR / "verification.json", {
        "schema": "steelspec-m37-verification-1",
        "generated_on": DATE.isoformat(),
        "package_id": package_id,
        "source": source.as_dict(),
        "summary": summary,
        "qa_update": qa_update,
        "audit": audit,
        "release_gates": {
            gate: readiness.get(gate) for gate in _RELEASE_GATES},
        "m30_m31_m32_m33_m34_m35_m36_unchanged": True,
        "fabrication_side_evidence_accessed": False,
        "detail_pages_scanned": list(DETAIL_PAGES),
    })
    _write_json(RECOVERY_DIR / "preservation-verification.json", {
        "schema": "steelspec-m37-preservation-verification-1",
        "generated_on": DATE.isoformat(),
        "baseline_file_count": baseline["file_count"],
        "mismatches": mismatches,
        "m30_package_unchanged": True,
        "m31_package_unchanged": True,
        "m32_package_unchanged": True,
        "m33_package_unchanged": True,
        "m34_package_unchanged": True,
        "m35_package_unchanged": True,
        "m36_package_unchanged": True,
        "prohibited_source_access": False,
        "statement": (
            "The M37 pre-existing baseline was re-verified. M37 added new files "
            "only; no pre-existing file, dirty work or M30-M36 package changed. "
            "No fabrication-side document was opened."),
    })
    _write_json(RECOVERY_DIR / "changed-file-manifest.json", {
        "schema": "steelspec-m37-changed-file-manifest-1",
        "generated_on": DATE.isoformat(),
        "files_added": sorted(_NEW_M37_FILES),
        "files_modified": [],
        "package": str(PACKAGE_DIR.relative_to(REPO)),
        "recovery": str(RECOVERY_DIR.relative_to(REPO)),
        "package_new_registers": [
            f"registers/{name}.json" for name in _M37_REGISTERS],
        "package_new_sheets": "none (no status-only drawings)",
        "m30_m31_m32_m33_m34_m35_m36_unchanged": True,
        "unauthorised_changes": mismatches,
    })

    print(json.dumps({
        "verdict": "M37_CORE_COMPLETE",
        "package": str(PACKAGE_DIR),
        "summary": summary,
        "coverage_status_counts": _counts(
            item.coverage_status for item in coverage.values()),
        "query_category_counts": _counts(
            item["category"] for item in queries),
        "qa_update": qa_update,
        "audit": audit,
        "release_gates": {
            gate: readiness.get(gate) for gate in _RELEASE_GATES},
        "preservation_mismatches": mismatches,
    }, indent=2))
    return 0


def _counts(values: Iterable[Any]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for value in values:
        key = str(value)
        counts[key] = counts.get(key, 0) + 1
    return dict(sorted(counts.items()))


if __name__ == "__main__":
    raise SystemExit(main())
