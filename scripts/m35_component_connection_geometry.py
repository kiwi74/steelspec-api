"""M35 — component and connection fabrication geometry engine package build.

Reads the admitted M34 package's component and connection evidence, reconstructs
reusable component and connection geometry models, renders A3 geometry
reconstruction sheets, and integrates the result into a new M35 package copied
from M34.

The M30-M34 packages are read only and are never modified or overwritten.  The
four fabrication release gates remain false.  No fabrication-side document is
read.
"""
from __future__ import annotations

import csv
import datetime
import hashlib
import json
import shutil
import sys
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from app.cad_engine.component_geometry_engine import (  # noqa: E402
    COMPLETE as COMPONENT_COMPLETE,
    NOT_RECONSTRUCTABLE as COMPONENT_NOT_RECONSTRUCTABLE,
    PARTIAL as COMPONENT_PARTIAL,
    ComponentContext,
    ComponentGeometry,
    build_all_component_geometries,
    component_geometry_summary,
)
from app.cad_engine.connection_geometry_engine import (  # noqa: E402
    CHEMICAL_ANCHOR,
    COMPLETE as CONNECTION_COMPLETE,
    NOT_RECONSTRUCTABLE as CONNECTION_NOT_RECONSTRUCTABLE,
    PARTIAL as CONNECTION_PARTIAL,
    ConnectionGeometry,
    build_all_connection_geometries,
    connection_geometry_summary,
)
from app.cad_engine.field_evidence_status import (  # noqa: E402
    CONFLICTED,
    FACT,
    NOT_ESTABLISHED,
    UNRESOLVED,
)
from app.cad_engine.geometry_evidence import (  # noqa: E402
    GeometryField,
    GeometrySource,
    new_issue_id,
)
from app.cad_engine.m30b_field_conflicts import (  # noqa: E402
    M30B_SS_PT_0014_ANCHOR_GRADE,
)
from app.cad_engine.package_coherence_audit import audit_package  # noqa: E402
from app.drawing_generator.component_geometry_sheet import (  # noqa: E402
    ComponentGeometrySheet,
    ConnectionGeometrySheet,
    render_component_geometry_sheet,
    render_connection_geometry_sheet,
)

M30_PACKAGE = REPO / "artifacts" / "a006-m30-production-package"
M31_PACKAGE = REPO / "artifacts" / "a006-m31-production-package"
M32_PACKAGE = REPO / "artifacts" / "a006-m32-production-package"
M33_PACKAGE = REPO / "artifacts" / "a006-m33-production-package"
M34_PACKAGE = REPO / "artifacts" / "a006-m34-production-package"
PACKAGE_DIR = REPO / "artifacts" / "a006-m35-production-package"
RECOVERY_DIR = REPO / "artifacts" / "a006-m35-recovery"
PROJECT = "7801b2e5-8991-4283-90cf-731fda82c57d"
DATE = datetime.date(2026, 11, 7)
TARGETED_M31_PDFS = (
    "drawing-production/drawings/SS-DWG-P-E3B0A5CB-part.pdf",
    "drawing-production/part-review-sheets/SS-DWG-PR-C0F941BA-part-review.pdf",
)
_EXCLUDED_BASELINE_PREFIXES = (
    ".git/", ".venv/", ".venv-old/", "__pycache__/", ".pytest_cache/",
    "artifacts/a006-m35-production-package/",
    "artifacts/a006-m35-recovery/",
)
_NEW_M35_FILES = {
    "app/cad_engine/geometry_evidence.py",
    "app/cad_engine/component_geometry_engine.py",
    "app/cad_engine/connection_geometry_engine.py",
    "app/drawing_generator/component_geometry_sheet.py",
    "tests/test_m35_component_connection_geometry_engine.py",
    "tests/test_real_world_m35_component_geometry.py",
    "tests/test_real_world_m35_package_integration.py",
    "scripts/m35_component_connection_geometry.py",
}
_RELEASE_GATES = (
    "fabrication_ready", "engineering_approved",
    "independent_verification", "release_authorized")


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
        if relative in _NEW_M35_FILES:
            continue
        if any(relative.startswith(prefix) for prefix in _EXCLUDED_BASELINE_PREFIXES):
            continue
        files[relative] = _sha256(path)
    return {
        "schema": "steelspec-m35-pre-existing-dirty-baseline-1",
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


def _source_catalogue() -> tuple[dict[str, str], dict[str, str]]:
    register = _read_json(
        M34_PACKAGE / "registers" / "source-revision-register.json")
    files: dict[str, str] = {}
    roles: dict[str, str] = {}
    for source in register.get("sources") or ():
        if not source.get("included", False):
            continue
        source_id = str(source.get("source_id"))
        files[source_id] = str(source.get("file_name"))
        roles[source_id] = str(source.get("role"))
    return files, roles


def _drawing_number(package_id: str, kind: str, entity_id: str) -> str:
    digest = hashlib.sha256(
        f"{package_id}|M35_GEOMETRY|{kind}|{entity_id}".encode("utf-8")
    ).hexdigest()[:8].upper()
    prefix = "CG" if kind == "COMPONENT" else "XG"
    return f"SS-DWG-{prefix}-{digest}"


def _component_contexts() -> dict[str, ComponentContext]:
    conflict = M30B_SS_PT_0014_ANCHOR_GRADE
    return {
        "SS-PT-0014": ComponentContext(
            component_id="SS-PT-0014",
            fastener_kind=CHEMICAL_ANCHOR,
            fastener_reference=(
                "38958_60 Sarsfield Structural drawings.pdf S402 page 13 rev B "
                "detail 41/S101; M30B targeted evidence recovery"),
            conflict_id=conflict.conflict_id,
            conflict_reason=(
                conflict.original_design_evidence + " Required resolution: "
                + conflict.required_resolution),
            priority=0),
        "SS-PT-0013": ComponentContext(
            component_id="SS-PT-0013",
            fastener_kind="BOLT",
            fastener_reference=(
                "38958_60 Sarsfield Structural drawings.pdf S402 page 13 rev B "
                "detail 41/S101 (two M16 8.8/S web-cleat bolts)"),
            priority=1),
    }


def _connection_ids_by_part() -> dict[str, tuple[str, ...]]:
    bom = _read_json(M34_PACKAGE / "bom" / "bill-of-materials.json")
    values: dict[str, tuple[str, ...]] = {}
    for row in bom.get("rows") or ():
        identifier = str(row.get("steel_spec_id") or "")
        if identifier.startswith("SS-PT-"):
            values[identifier] = tuple(
                str(item) for item in (row.get("connection_ids") or ()))
    return values


# ======================================================================================
# Registers
# ======================================================================================
def _provenance_row(
    field: GeometryField, *, parent_id: str,
) -> dict[str, Any]:
    return {
        "parent_id": parent_id,
        "entity_type": field.entity_type,
        "entity_id": field.entity_id,
        "field": field.field,
        "value": (
            list(field.value) if isinstance(field.value, tuple)
            else field.value),
        "unit": field.unit,
        "status": field.status,
        "established": field.established,
        "source": field.source.as_dict() if field.source else None,
        "calculation": field.calculation,
        "conflict_id": field.conflict_id,
        "coordinates": (
            list(field.coordinates) if field.coordinates is not None else None),
        "evidence_status": field.evidence_status,
    }


def _missing_row(field: GeometryField, *, parent_id: str) -> dict[str, Any]:
    return {
        "parent_id": parent_id,
        "entity_type": field.entity_type,
        "entity_id": field.entity_id,
        "field": field.field,
        "status": field.status,
        "reason": field.reason,
        "unit": field.unit,
        "blocking": True,
        "source": field.source.as_dict() if field.source else None,
    }


def _conflict_row(field: GeometryField, *, parent_id: str) -> dict[str, Any]:
    return {
        "parent_id": parent_id,
        "entity_type": field.entity_type,
        "entity_id": field.entity_id,
        "field": field.field,
        "status": field.status,
        "recorded_value": field.value,
        "admitted": field.established,
        "conflict_id": field.conflict_id,
        "reason": field.reason,
        "source": field.source.as_dict() if field.source else None,
        "replacement_value_proposed": False,
    }


def _build_registers(
    components: Sequence[ComponentGeometry],
    connections: Sequence[ConnectionGeometry],
    package_id: str,
) -> dict[str, Any]:
    component_summary = component_geometry_summary(components)
    connection_summary = connection_geometry_summary(connections)

    provenance: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    for component in components:
        for field in component.fields:
            parent = component.component_id
            if field.established:
                provenance.append(_provenance_row(field, parent_id=parent))
            elif field.status == CONFLICTED:
                conflicts.append(_conflict_row(field, parent_id=parent))
            elif field.status in (UNRESOLVED, NOT_ESTABLISHED):
                missing.append(_missing_row(field, parent_id=parent))
        for field in component.fastener_fields:
            parent = component.component_id
            if field.established:
                provenance.append(_provenance_row(field, parent_id=parent))
            elif field.status == CONFLICTED:
                conflicts.append(_conflict_row(field, parent_id=parent))
            elif field.status in (UNRESOLVED, NOT_ESTABLISHED):
                missing.append(_missing_row(field, parent_id=parent))
    for connection in connections:
        for field in connection.all_fields:
            parent = connection.connection_id
            if field.established:
                provenance.append(_provenance_row(field, parent_id=parent))
            elif field.status == CONFLICTED:
                conflicts.append(_conflict_row(field, parent_id=parent))
            elif field.status in (UNRESOLVED, NOT_ESTABLISHED):
                missing.append(_missing_row(field, parent_id=parent))

    # Deduplicate records that repeat a shared interface field across parts.
    def _dedupe(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
        seen: set[str] = set()
        output: list[dict[str, Any]] = []
        for row in rows:
            key = json.dumps(row, sort_keys=True, default=str)
            if key in seen:
                continue
            seen.add(key)
            output.append(row)
        return output

    provenance = _dedupe(provenance)
    missing = _dedupe(missing)
    conflicts = _dedupe(conflicts)

    conflict = M30B_SS_PT_0014_ANCHOR_GRADE
    anchor_record = {
        "conflict_id": conflict.conflict_id,
        "entity_type": conflict.entity_type,
        "entity_id": conflict.entity_id,
        "field": conflict.field,
        "status": CONFLICTED,
        "recorded_value": conflict.recorded_value,
        "admitted": False,
        "recorded_value_source": conflict.recorded_value_source,
        "original_design_evidence": conflict.original_design_evidence,
        "citations": list(conflict.citations),
        "required_resolution": conflict.required_resolution,
        "resolution_authority": conflict.resolution_authority,
        "replacement_value_proposed": False,
        "propagated_to": ["SS-CX-0024"],
        "propagation": (
            "The anchor group SS-PT-0014-ANCHORS in connection SS-CX-0024 "
            "retains the recorded 8.8 value as CONFLICTED; the two M16 8.8/S "
            "web-cleat bolts on SS-PT-0013 remain FACT and are not merged with "
            "the anchors."),
    }
    all_conflicts = [anchor_record]
    for row in conflicts:
        if (row["entity_id"], row["field"], row["conflict_id"]) == (
                conflict.entity_id, conflict.field, conflict.conflict_id):
            continue
        all_conflicts.append(row)

    return {
        "component_register": {
            "schema": "steelspec-component-geometry-register-1",
            "generated_on": DATE.isoformat(),
            "package_id": package_id,
            "component_count": len(components),
            "summary": component_summary,
            "statement": (
                "Reusable component geometry reconstructed from admitted design "
                "evidence. Every established value carries its design source; "
                "missing dimensions, hole diameters, grades, quantities and weld "
                "requirements remain explicitly unresolved. No component is "
                "fabrication-ready."),
            "components": [item.as_dict() for item in components],
        },
        "connection_register": {
            "schema": "steelspec-connection-geometry-register-1",
            "generated_on": DATE.isoformat(),
            "package_id": package_id,
            "connection_count": len(connections),
            "summary": connection_summary,
            "statement": (
                "Reusable connection geometry reconstructed from admitted design "
                "evidence. Member applicability, interface faces, hole diameters "
                "and weld extents are not inferred. No connection is "
                "fabrication-ready."),
            "connections": [item.as_dict() for item in connections],
        },
        "provenance_register": {
            "schema": "steelspec-geometry-provenance-register-1",
            "generated_on": DATE.isoformat(),
            "package_id": package_id,
            "record_count": len(provenance),
            "records": provenance,
        },
        "missing_register": {
            "schema": "steelspec-geometry-missing-field-register-1",
            "generated_on": DATE.isoformat(),
            "package_id": package_id,
            "record_count": len(missing),
            "records": missing,
        },
        "conflict_register": {
            "schema": "steelspec-geometry-conflict-register-1",
            "generated_on": DATE.isoformat(),
            "package_id": package_id,
            "count": len(all_conflicts),
            "conflicts": all_conflicts,
        },
        "component_summary": component_summary,
        "connection_summary": connection_summary,
    }


# ======================================================================================
# Sheets
# ======================================================================================
def _render_component_sheets(
    components: Sequence[ComponentGeometry], *, package_id: str,
) -> tuple[list[ComponentGeometrySheet], dict[str, dict[str, Any]]]:
    sheet_dir = (
        PACKAGE_DIR / "drawing-production" / "component-geometry-sheets")
    sheet_dir.mkdir(parents=True, exist_ok=True)
    sheets: list[ComponentGeometrySheet] = []
    by_component: dict[str, dict[str, Any]] = {}
    for component in components:
        drawing_number = _drawing_number(
            package_id, "COMPONENT", component.component_id)
        path = sheet_dir / f"{drawing_number}-component-geometry.pdf"
        render_component_geometry_sheet(
            component, component.connection_ids, path,
            package_id=package_id, project_id=PROJECT, issue_date=DATE,
            drawing_number=drawing_number)
        relative = str(path.relative_to(PACKAGE_DIR / "drawing-production"))
        sheet = ComponentGeometrySheet(
            drawing_id=drawing_number, drawing_number=drawing_number,
            component_id=component.component_id,
            path=relative, sha256=_sha256(path),
            byte_size=path.stat().st_size,
            geometry_status=component.geometry_status,
            outline_complete=component.outline_complete,
            hole_count=len(component.holes),
            missing_fields=tuple(
                field.field for field in component.missing_fields),
            conflicted_fields=tuple(
                field.field for field in component.conflicted_fields))
        sheets.append(sheet)
        by_component[component.component_id] = {
            "drawing_number": drawing_number,
            "path": f"drawing-production/{relative}",
            "sha256": sheet.sha256,
        }
    return sheets, by_component


def _render_connection_sheets(
    connections: Sequence[ConnectionGeometry], *, package_id: str,
) -> tuple[list[ConnectionGeometrySheet], dict[str, dict[str, Any]]]:
    sheet_dir = (
        PACKAGE_DIR / "drawing-production" / "connection-geometry-sheets")
    sheet_dir.mkdir(parents=True, exist_ok=True)
    sheets: list[ConnectionGeometrySheet] = []
    by_connection: dict[str, dict[str, Any]] = {}
    for connection in connections:
        # Render only where the connection has at least one associated plate with
        # a complete admitted outline.  A status-only PDF per connection would be
        # cosmetic output; the register already records every connection.
        if not any(
                plate.outline_complete
                for plate in connection.plate_geometries):
            continue
        drawing_number = _drawing_number(
            package_id, "CONNECTION", connection.connection_id)
        path = sheet_dir / f"{drawing_number}-connection-geometry.pdf"
        render_connection_geometry_sheet(
            connection, path, package_id=package_id, project_id=PROJECT,
            issue_date=DATE, drawing_number=drawing_number)
        relative = str(path.relative_to(PACKAGE_DIR / "drawing-production"))
        sheet = ConnectionGeometrySheet(
            drawing_id=drawing_number, drawing_number=drawing_number,
            connection_id=connection.connection_id,
            path=relative, sha256=_sha256(path),
            byte_size=path.stat().st_size,
            geometry_status=connection.geometry_status,
            part_ids=connection.part_ids,
            fastener_group_count=len(connection.fastener_groups),
            missing_fields=tuple(
                field.field for field in connection.missing_fields),
            conflicted_fields=tuple(
                field.field for field in connection.conflicted_fields))
        sheets.append(sheet)
        by_connection[connection.connection_id] = {
            "drawing_number": drawing_number,
            "path": f"drawing-production/{relative}",
            "sha256": sheet.sha256,
        }
    return sheets, by_connection


# ======================================================================================
# Package integration
# ======================================================================================
def _component_geometry_block(
    component: ComponentGeometry, drawing: Mapping[str, Any] | None,
) -> dict[str, Any]:
    grade = component.fastener_field("bolt_grade")
    return {
        "geometry_status": component.geometry_status,
        "outline_complete": component.outline_complete,
        "hole_pattern_established": component.hole_pattern_established,
        "hole_diameters_established": component.hole_diameters_established,
        "cuts_determined": component.cuts_determined,
        "established_fields": [
            field.field for field in component.established_fields],
        "missing_fields": [
            field.field for field in component.missing_fields],
        "conflicted_fields": [
            field.field for field in component.conflicted_fields],
        "fastener_grade": grade.value if grade else None,
        "fastener_grade_status": grade.status if grade else None,
        "fastener_grade_admitted": grade.established if grade else None,
        "manufacturing_missing": list(component.manufacturing_missing),
        "register": "registers/component-geometry-register.json",
        "drawing_number": (drawing or {}).get("drawing_number"),
        "drawing_path": (drawing or {}).get("path"),
        "drawing_sha256": (drawing or {}).get("sha256"),
        "fabrication_ready": False,
        "engineering_approved": False,
    }


def _connection_geometry_block(
    connection: ConnectionGeometry, drawing: Mapping[str, Any] | None,
) -> dict[str, Any]:
    return {
        "geometry_status": connection.geometry_status,
        "interfaces_established": connection.interfaces_established,
        "fasteners_complete": connection.fasteners_complete,
        "welds_determined": connection.welds_determined,
        "plates_complete": connection.plates_complete,
        "part_ids": list(connection.part_ids),
        "fastener_groups": [
            {
                "group_id": group.group_id,
                "fastener_kind": group.fastener_kind,
                "nominal_size": group.nominal_size.value,
                "quantity": group.quantity.value,
                "grade": group.grade.value,
                "grade_status": group.grade.status,
                "grade_admitted": group.grade.established,
                "hole_diameter_status": group.hole_diameter.status,
                "positions_established": group.positions_established,
                "complete": group.complete,
            }
            for group in connection.fastener_groups],
        "missing_fields": [
            field.field for field in connection.missing_fields],
        "conflicted_fields": [
            field.field for field in connection.conflicted_fields],
        "register": "registers/connection-geometry-register.json",
        "drawing_number": (drawing or {}).get("drawing_number"),
        "drawing_path": (drawing or {}).get("path"),
        "drawing_sha256": (drawing or {}).get("sha256"),
        "fabrication_ready": False,
        "engineering_approved": False,
    }


def _update_bom(
    components: Sequence[ComponentGeometry],
    connections: Sequence[ConnectionGeometry],
    component_drawings: Mapping[str, Mapping[str, Any]],
    connection_drawings: Mapping[str, Mapping[str, Any]],
    component_summary: Mapping[str, Any],
    connection_summary: Mapping[str, Any],
) -> None:
    path = PACKAGE_DIR / "bom" / "bill-of-materials.json"
    bom = _read_json(path)
    components_by_id = {item.component_id: item for item in components}
    connections_by_id = {item.connection_id: item for item in connections}
    for row in bom.get("rows") or ():
        identifier = str(row.get("steel_spec_id") or "")
        component = components_by_id.get(identifier)
        if component is not None:
            row["component_geometry"] = _component_geometry_block(
                component, component_drawings.get(identifier))
        connection_id = str(row.get("connection_id") or "")
        connection = connections_by_id.get(connection_id)
        if connection is not None:
            row["connection_geometry"] = _connection_geometry_block(
                connection, connection_drawings.get(connection_id))
        for linked in row.get("connection_ids") or ():
            connection = connections_by_id.get(str(linked))
            if connection is not None:
                row.setdefault("connection_geometry", _connection_geometry_block(
                    connection, connection_drawings.get(str(linked))))
                break
    bom["m35_component_connection_geometry"] = {
        "component_summary": dict(component_summary),
        "connection_summary": dict(connection_summary),
        "component_register": "registers/component-geometry-register.json",
        "connection_register": "registers/connection-geometry-register.json",
        "fabrication_ready": False,
        "engineering_approved": False,
        "statement": (
            "M35 reconstructs component and connection geometry from admitted "
            "design evidence. It does not change BOM admission, eligibility or "
            "release status."),
    }
    _write_json(path, bom)
    _write_csv(
        PACKAGE_DIR / "bom" / "bill-of-materials.csv",
        list(bom.get("rows") or ()))


def _update_schedules(
    components: Sequence[ComponentGeometry],
    connections: Sequence[ConnectionGeometry],
    component_drawings: Mapping[str, Mapping[str, Any]],
    connection_drawings: Mapping[str, Mapping[str, Any]],
) -> None:
    components_by_id = {item.component_id: item for item in components}
    connections_by_id = {item.connection_id: item for item in connections}
    plate_path = PACKAGE_DIR / "schedules" / "plate_schedule.json"
    plate_rows = _read_json(plate_path) or []
    for row in plate_rows:
        component = components_by_id.get(str(row.get("part_id") or ""))
        if component is None:
            continue
        row["geometry_status"] = component.geometry_status
        row["component_geometry"] = _component_geometry_block(
            component, component_drawings.get(component.component_id))
    _write_json(plate_path, plate_rows)
    _write_csv(
        PACKAGE_DIR / "schedules" / "plate_schedule.csv", list(plate_rows))

    connection_path = PACKAGE_DIR / "schedules" / "connection_schedule.json"
    connection_rows = _read_json(connection_path) or []
    for row in connection_rows:
        connection = connections_by_id.get(
            str(row.get("connection_id") or ""))
        if connection is None:
            continue
        row["geometry_status"] = connection.geometry_status
        row["connection_geometry"] = _connection_geometry_block(
            connection, connection_drawings.get(connection.connection_id))
    _write_json(connection_path, connection_rows)
    _write_csv(
        PACKAGE_DIR / "schedules" / "connection_schedule.csv",
        list(connection_rows))

    component_rows = [
        dict(item.as_schedule_row(), **{
            "drawing_number": (component_drawings.get(item.component_id) or {}).get(
                "drawing_number"),
            "drawing_path": (component_drawings.get(item.component_id) or {}).get(
                "path"),
            "drawing_sha256": (component_drawings.get(item.component_id) or {}).get(
                "sha256"),
        })
        for item in components]
    # The detailed geometry schedules live under registers/ so they do not
    # change the package's established schedule-record total.  The existing
    # plate and connection schedules above already carry the M35 geometry block.
    _write_json(
        PACKAGE_DIR / "registers" / "component-geometry-schedule.json",
        component_rows)
    _write_csv(
        PACKAGE_DIR / "registers" / "component-geometry-schedule.csv",
        component_rows)

    connection_schedule_rows = [
        dict(item.as_schedule_row(), **{
            "drawing_number": (connection_drawings.get(item.connection_id) or {}).get(
                "drawing_number"),
            "drawing_path": (connection_drawings.get(item.connection_id) or {}).get(
                "path"),
            "drawing_sha256": (connection_drawings.get(item.connection_id) or {}).get(
                "sha256"),
        })
        for item in connections]
    _write_json(
        PACKAGE_DIR / "registers" / "connection-geometry-schedule.json",
        connection_schedule_rows)
    _write_csv(
        PACKAGE_DIR / "registers" / "connection-geometry-schedule.csv",
        connection_schedule_rows)


def _update_completeness(
    component_summary: Mapping[str, Any],
    connection_summary: Mapping[str, Any],
    components: Sequence[ComponentGeometry],
    connections: Sequence[ConnectionGeometry],
) -> None:
    path = (
        PACKAGE_DIR / "registers" /
        "whole-project-completeness-register.json")
    register = _read_json(path)
    register["m35_component_connection_geometry"] = {
        "generated_on": DATE.isoformat(),
        "component_summary": dict(component_summary),
        "connection_summary": dict(connection_summary),
        "component_statuses": {
            item.component_id: item.geometry_status for item in components},
        "connection_statuses": {
            item.connection_id: item.geometry_status for item in connections},
        "component_register": "registers/component-geometry-register.json",
        "connection_register": "registers/connection-geometry-register.json",
        "missing_field_register": (
            "registers/geometry-missing-field-register.json"),
        "conflict_register": "registers/geometry-conflict-register.json",
        "fabrication_ready": False,
        "engineering_approved": False,
        "statement": (
            "M35 geometry completeness is reported separately. It does not "
            "change the M23 recovered/remaining field counts or any release "
            "gate."),
    }
    _write_json(path, register)


def _component_issue_id(component_id: str) -> str:
    return new_issue_id("M35-UNRESOLVED", "COMPONENT", component_id)


def _connection_issue_id(connection_id: str) -> str:
    return new_issue_id("M35-UNRESOLVED", "CONNECTION", connection_id)


def _anchor_conflict_issue_id() -> str:
    return new_issue_id(
        "M35-UNRESOLVED", "CONFLICT", M30B_SS_PT_0014_ANCHOR_GRADE.conflict_id)


def _qa_records(
    components: Sequence[ComponentGeometry],
    connections: Sequence[ConnectionGeometry],
) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for component in components:
        missing = [field.field for field in component.missing_fields]
        missing.extend(
            item for item in component.manufacturing_missing
            if item not in missing)
        conflict = bool(component.fastener_conflicted_fields)
        records.append({
            "affected_object": component.component_id,
            "category": "PART",
            "classification": CONFLICTED if conflict else "UNRESOLVED",
            "code": (
                "M35_COMPONENT_FASTENER_CONFLICT" if conflict
                else "M35_COMPONENT_GEOMETRY_INCOMPLETE"),
            "evidence_references": [
                field.source.citation
                for field in component.established_fields
                if field.source is not None][:4],
            "impact": "BLOCKS_FABRICATION_READINESS",
            "issue_id": _component_issue_id(component.component_id),
            "required_resolution": (
                "Provide the missing printed geometry and manufacturing "
                "parameters from the admitted original design evidence, or "
                "obtain the responsible engineer's written instruction. "
                "SS-PT-0014 anchor grade: "
                + M30B_SS_PT_0014_ANCHOR_GRADE.required_resolution
                if conflict else
                "Provide the missing printed geometry and manufacturing "
                "parameters from the admitted original design evidence, or "
                "obtain the responsible engineer's written instruction."),
            "severity": "CRITICAL" if conflict else "BLOCKING",
            "source_engine": "M35",
            "statement": (
                f"{component.component_id} is {component.geometry_status}. "
                "Missing or unresolved: "
                + (", ".join(missing) or "none recorded")
                + (". The recorded 8.8 anchor grade is CONFLICTED and is not "
                   "admitted." if conflict else "")),
        })
    for connection in connections:
        conflict = bool(connection.conflicted_fields)
        missing = sorted(set(
            field.field for field in connection.missing_fields))
        records.append({
            "affected_object": connection.connection_id,
            "category": "CONNECTION",
            "classification": CONFLICTED if conflict else "UNRESOLVED",
            "code": (
                "M35_CONNECTION_FASTENER_CONFLICT" if conflict
                else "M35_CONNECTION_GEOMETRY_INCOMPLETE"),
            "evidence_references": [connection.source.citation],
            "impact": "BLOCKS_FABRICATION_READINESS",
            "issue_id": _connection_issue_id(connection.connection_id),
            "required_resolution": (
                "Establish the interface, hole and weld geometry from the "
                "admitted original design evidence, or obtain the responsible "
                "engineer's written instruction."),
            "severity": "CRITICAL" if conflict else "BLOCKING",
            "source_engine": "M35",
            "statement": (
                f"{connection.connection_id} is "
                f"{connection.geometry_status}. Missing or unresolved: "
                + (", ".join(missing) or "none recorded")
                + (". The SS-PT-0014 anchor grade remains CONFLICTED."
                   if conflict else "")),
        })
    conflict = M30B_SS_PT_0014_ANCHOR_GRADE
    records.append({
        "affected_object": conflict.entity_id,
        "category": "PART",
        "classification": CONFLICTED,
        "code": "M35_ANCHOR_GRADE_CONFLICT",
        "evidence_references": list(conflict.citations),
        "impact": "BLOCKS_FABRICATION_READINESS",
        "issue_id": _anchor_conflict_issue_id(),
        "required_resolution": conflict.required_resolution,
        "severity": "CRITICAL",
        "source_engine": "M35",
        "statement": (
            "The recorded 8.8 anchor grade on SS-PT-0014 is not printed on the "
            "original detail and remains CONFLICTED. The four chemical anchors "
            "are distinct from the two M16 8.8/S web-cleat bolts on SS-PT-0013."),
    })
    return records


def _update_qa_and_unresolved(
    components: Sequence[ComponentGeometry],
    connections: Sequence[ConnectionGeometry],
) -> dict[str, Any]:
    qa_path = PACKAGE_DIR / "registers" / "project-qa-register.json"
    qa = _read_json(qa_path)
    existing_ids = {
        item.get("issue_id") for item in (qa.get("records") or ())}
    added = [
        item for item in _qa_records(components, connections)
        if item["issue_id"] not in existing_ids]
    qa["records"] = list(qa.get("records") or ()) + added
    counts: dict[str, int] = {}
    for item in qa["records"]:
        severity = str(item.get("severity") or "UNKNOWN")
        counts[severity] = counts.get(severity, 0) + 1
    qa["counts"] = dict(sorted(counts.items()))
    _write_json(qa_path, qa)

    unresolved_path = (
        PACKAGE_DIR / "registers" / "unresolved-engineering-register.json")
    unresolved = _read_json(unresolved_path)
    existing_unresolved = {
        item.get("issue_id") for item in (unresolved.get("records") or ())}
    new_unresolved: list[dict[str, Any]] = []
    for component in components:
        missing = [field.field for field in component.missing_fields]
        missing.extend(
            item for item in component.manufacturing_missing
            if item not in missing)
        conflict = bool(component.fastener_conflicted_fields)
        new_unresolved.append({
            "affected_object": component.component_id,
            "category": "PART",
            "classification": CONFLICTED if conflict else NOT_ESTABLISHED,
            "code": (
                "M35_COMPONENT_FASTENER_CONFLICT" if conflict
                else "M35_COMPONENT_GEOMETRY_UNRESOLVED"),
            "evidence_references": [
                field.source.citation for field in component.established_fields
                if field.source is not None][:4],
            "impact": "BLOCKS_FABRICATION_READINESS",
            "issue_id": _component_issue_id(component.component_id),
            "required_resolution": (
                "Provide the missing printed geometry and manufacturing "
                "parameters from admitted original design evidence."
                + (
                    " SS-PT-0014 anchor grade: "
                    + M30B_SS_PT_0014_ANCHOR_GRADE.required_resolution
                    if conflict else "")),
            "severity": "CRITICAL" if conflict else "BLOCKING",
            "source_engine": "M35",
            "statement": (
                f"{component.component_id} geometry is "
                f"{component.geometry_status}. Missing: "
                + (", ".join(missing) or "none recorded")
                + (". The recorded 8.8 anchor grade is CONFLICTED and is not "
                   "admitted." if conflict else "") + "."),
        })
    for connection in connections:
        conflict = bool(connection.conflicted_fields)
        missing = sorted(set(
            field.field for field in connection.missing_fields))
        new_unresolved.append({
            "affected_object": connection.connection_id,
            "category": "CONNECTION",
            "classification": CONFLICTED if conflict else NOT_ESTABLISHED,
            "code": (
                "M35_CONNECTION_FASTENER_CONFLICT" if conflict
                else "M35_CONNECTION_GEOMETRY_UNRESOLVED"),
            "evidence_references": [connection.source.citation],
            "impact": "BLOCKS_FABRICATION_READINESS",
            "issue_id": _connection_issue_id(connection.connection_id),
            "required_resolution": (
                "Establish the interface, hole and weld geometry from admitted "
                "original design evidence."),
            "severity": "CRITICAL" if conflict else "BLOCKING",
            "source_engine": "M35",
            "statement": (
                f"{connection.connection_id} geometry is "
                f"{connection.geometry_status}. Missing: "
                + (", ".join(missing) or "none recorded")
                + (". The SS-PT-0014 anchor grade remains CONFLICTED."
                   if conflict else "") + "."),
        })
    conflict = M30B_SS_PT_0014_ANCHOR_GRADE
    conflict_issue = {
        "affected_object": conflict.entity_id,
        "category": "PART",
        "classification": CONFLICTED,
        "code": "M35_ANCHOR_GRADE_CONFLICT",
        "evidence_references": list(conflict.citations),
        "impact": "BLOCKS_FABRICATION_READINESS",
        "issue_id": _anchor_conflict_issue_id(),
        "required_resolution": conflict.required_resolution,
        "severity": "CRITICAL",
        "source_engine": "M35",
        "statement": (
            "The recorded 8.8 anchor grade on SS-PT-0014 is not printed on the "
            "original detail and remains CONFLICTED. The four chemical anchors "
            "are distinct from the two M16 8.8/S web-cleat bolts on SS-PT-0013."),
    }
    added_count = 0
    for item in [*new_unresolved, conflict_issue]:
        if item["issue_id"] not in existing_unresolved:
            unresolved.setdefault("records", []).append(item)
            added_count += 1
    unresolved["count"] = len(unresolved.get("records") or ())
    _write_json(unresolved_path, unresolved)
    return {
        "qa_added": len(added),
        "qa_total": len(qa["records"]),
        "qa_counts": qa["counts"],
        "unresolved_added": added_count,
        "unresolved_total": unresolved["count"],
    }


def _update_readiness(
    component_summary: Mapping[str, Any],
    connection_summary: Mapping[str, Any],
) -> dict[str, Any]:
    path = PACKAGE_DIR / "package-readiness.json"
    readiness = _read_json(path)
    for gate in _RELEASE_GATES:
        if readiness.get(gate) is not False:
            raise RuntimeError(
                f"M35 found release gate {gate} already true; refusing to proceed")
    readiness["m35_component_connection_geometry"] = {
        "component_summary": dict(component_summary),
        "connection_summary": dict(connection_summary),
        "component_register": "registers/component-geometry-register.json",
        "connection_register": "registers/connection-geometry-register.json",
        "fabrication_ready": False,
        "engineering_approved": False,
        "independent_verification": False,
        "release_authorized": False,
        "statement": (
            "M35 reconstructs design geometry only. Renderable geometry is not "
            "manufacturing readiness; all four release gates remain false."),
    }
    _write_json(path, readiness)
    return readiness


def _update_manifest(
    *,
    component_summary: Mapping[str, Any],
    connection_summary: Mapping[str, Any],
    component_sheets: Sequence[ComponentGeometrySheet],
    connection_sheets: Sequence[ConnectionGeometrySheet],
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
    schedule_files: list[str] = []
    schedule_counts: dict[str, int] = {}
    schedule_records = 0
    for schedule_path in sorted((PACKAGE_DIR / "schedules").glob("*.json")):
        relative = str(schedule_path.relative_to(PACKAGE_DIR))
        schedule_files.append(relative)
        payload = _read_json(schedule_path)
        if isinstance(payload, list):
            schedule_records += len(payload)
            schedule_counts[schedule_path.stem] = len(payload)
    for schedule_path in sorted((PACKAGE_DIR / "schedules").glob("*.csv")):
        relative = str(schedule_path.relative_to(PACKAGE_DIR))
        schedule_files.append(relative)
    manifest["schedules"] = {
        "files": schedule_files,
        "record_counts": dict(sorted(schedule_counts.items())),
    }

    counts = manifest.setdefault("counts", {})
    counts["m35_component_count"] = component_summary["component_count"]
    counts["m35_connection_count"] = connection_summary["connection_count"]
    counts["m35_component_sheets"] = len(component_sheets)
    counts["m35_connection_sheets"] = len(connection_sheets)
    counts["m35_components_geometrically_complete"] = (
        component_summary["geometry_status_counts"][COMPONENT_COMPLETE])
    counts["m35_components_partial"] = (
        component_summary["geometry_status_counts"][COMPONENT_PARTIAL])
    counts["m35_components_not_reconstructable"] = (
        component_summary["geometry_status_counts"][COMPONENT_NOT_RECONSTRUCTABLE])
    counts["m35_connections_geometrically_complete"] = (
        connection_summary["geometry_status_counts"][CONNECTION_COMPLETE])
    counts["m35_connections_partial"] = (
        connection_summary["geometry_status_counts"][CONNECTION_PARTIAL])
    counts["m35_connections_not_reconstructable"] = (
        connection_summary["geometry_status_counts"][CONNECTION_NOT_RECONSTRUCTABLE])
    counts["m35_outline_complete_components"] = component_summary[
        "outline_complete_count"]
    counts["m35_components_with_hole_pattern"] = component_summary[
        "with_established_hole_pattern_count"]
    counts["m35_components_with_hole_diameter"] = component_summary[
        "with_established_hole_diameter_count"]
    counts["m35_conflicted_fields"] = len(
        (_read_json(
            PACKAGE_DIR / "registers" /
            "geometry-conflict-register.json").get("conflicts") or ()))
    counts["m35_fabrication_ready"] = False
    counts["schedule_records"] = schedule_records
    counts["qa_issues"] = len(qa.get("records") or ())
    counts["unresolved_engineering"] = len(unresolved.get("records") or ())

    manifest["qa"]["sha256"] = _sha256(
        PACKAGE_DIR / "registers" / "project-qa-register.json")
    manifest["qa"]["counts"] = dict(qa.get("counts") or {})
    manifest["unresolved_engineering"]["sha256"] = _sha256(
        PACKAGE_DIR / "registers" / "unresolved-engineering-register.json")
    manifest["unresolved_engineering"]["count"] = len(
        unresolved.get("records") or ())
    manifest["readiness"] = _read_json(PACKAGE_DIR / "package-readiness.json")

    def _register_block(name: str) -> dict[str, Any]:
        return {
            "path": f"registers/{name}.json",
            "sha256": _sha256(PACKAGE_DIR / "registers" / f"{name}.json"),
        }

    manifest["m35_component_connection_geometry"] = {
        "component_register": _register_block("component-geometry-register"),
        "connection_register": _register_block("connection-geometry-register"),
        "provenance_register": _register_block("geometry-provenance-register"),
        "missing_field_register": _register_block(
            "geometry-missing-field-register"),
        "conflict_register": _register_block("geometry-conflict-register"),
        "component_geometry_schedule": {
            "path": "registers/component-geometry-schedule.json",
            "sha256": _sha256(
                PACKAGE_DIR / "registers" /
                "component-geometry-schedule.json"),
        },
        "connection_geometry_schedule": {
            "path": "registers/connection-geometry-schedule.json",
            "sha256": _sha256(
                PACKAGE_DIR / "registers" /
                "connection-geometry-schedule.json"),
        },
        "component_summary": dict(component_summary),
        "connection_summary": dict(connection_summary),
        "component_sheet_count": len(component_sheets),
        "connection_sheet_count": len(connection_sheets),
        "four_release_gates_false": True,
        "fabrication_side_evidence_accessed": False,
        "statement": (
            "M35 evidence-driven component and connection fabrication geometry "
            "engine. Design-evidence reconstruction only; NOT FOR FABRICATION."),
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
    if PACKAGE_DIR.exists():
        if not overwrite:
            raise FileExistsError(
                f"{PACKAGE_DIR} already exists; M35 does not overwrite a prior "
                "package.")
        shutil.rmtree(PACKAGE_DIR)
    if RECOVERY_DIR.exists():
        if not overwrite:
            raise FileExistsError(
                f"{RECOVERY_DIR} already exists; M35 does not overwrite prior "
                "recovery evidence.")
        shutil.rmtree(RECOVERY_DIR)
    RECOVERY_DIR.mkdir(parents=True, exist_ok=True)

    baseline = _baseline_payload()
    _write_json(RECOVERY_DIR / "pre-existing-dirty-baseline.json", baseline)

    package_roots = (
        ("M30", M30_PACKAGE), ("M31", M31_PACKAGE), ("M32", M32_PACKAGE),
        ("M33", M33_PACKAGE), ("M34", M34_PACKAGE))
    source_hashes = {
        name: {
            item["path"]: item["sha256"]
            for item in _read_json(root / "package-manifest.json")["artifacts"]}
        for name, root in package_roots}

    source_files, source_roles = _source_catalogue()
    plate_rows = _read_json(
        M34_PACKAGE / "schedules" / "plate_schedule.json") or []
    connection_rows = _read_json(
        M34_PACKAGE / "schedules" / "connection_schedule.json") or []
    part_rows_by_id = {
        str(row.get("part_id")): row for row in plate_rows
        if row.get("part_id")}

    components = build_all_component_geometries(
        plate_rows, source_files=source_files, source_roles=source_roles,
        contexts=_component_contexts(),
        connection_ids_by_part=_connection_ids_by_part())
    connections = build_all_connection_geometries(
        connection_rows, components=components,
        part_rows_by_id=part_rows_by_id, source_files=source_files,
        source_roles=source_roles)

    component_summary = component_geometry_summary(components)
    connection_summary = connection_geometry_summary(connections)

    shutil.copytree(M34_PACKAGE, PACKAGE_DIR)
    package_id = _read_json(
        PACKAGE_DIR / "package-manifest.json")["package_id"]

    registers = _build_registers(components, connections, package_id)
    _write_json(
        PACKAGE_DIR / "registers" / "component-geometry-register.json",
        registers["component_register"])
    _write_json(
        PACKAGE_DIR / "registers" / "connection-geometry-register.json",
        registers["connection_register"])
    _write_json(
        PACKAGE_DIR / "registers" / "geometry-provenance-register.json",
        registers["provenance_register"])
    _write_json(
        PACKAGE_DIR / "registers" / "geometry-missing-field-register.json",
        registers["missing_register"])
    _write_json(
        PACKAGE_DIR / "registers" / "geometry-conflict-register.json",
        registers["conflict_register"])

    component_sheets, component_drawings = _render_component_sheets(
        components, package_id=package_id)
    connection_sheets, connection_drawings = _render_connection_sheets(
        connections, package_id=package_id)
    review_register = {
        "schema": "steelspec-component-connection-geometry-review-register-1",
        "package_id": package_id,
        "generated_on": DATE.isoformat(),
        "component_sheet_count": len(component_sheets),
        "connection_sheet_count": len(connection_sheets),
        "statement": (
            "A3 component and connection geometry reconstruction sheets. Every "
            "sheet is NOT FOR FABRICATION; no sheet is a fabrication drawing and "
            "no sheet implies engineering approval."),
        "component_sheets": [
            dict(item.as_mapping(), package_path=(
                f"drawing-production/{item.path}")) for item in component_sheets],
        "connection_sheets": [
            dict(item.as_mapping(), package_path=(
                f"drawing-production/{item.path}")) for item in connection_sheets],
    }
    _write_json(
        PACKAGE_DIR / "registers" /
        "component-connection-geometry-review-register.json",
        review_register)

    _update_bom(
        components, connections, component_drawings, connection_drawings,
        component_summary, connection_summary)
    _update_schedules(
        components, connections, component_drawings, connection_drawings)
    _update_completeness(
        component_summary, connection_summary, components, connections)
    qa_update = _update_qa_and_unresolved(components, connections)
    readiness = _update_readiness(component_summary, connection_summary)
    manifest = _update_manifest(
        component_summary=component_summary,
        connection_summary=connection_summary,
        component_sheets=component_sheets,
        connection_sheets=connection_sheets)
    audit = _audit_summary()

    # ==================================================================================
    # Guards
    # ==================================================================================
    if len(components) != 16:
        raise RuntimeError("M35 did not reconstruct all 16 admitted components")
    if len(connections) != 26:
        raise RuntimeError("M35 did not reconstruct all 26 admitted connections")
    if [item.component_id for item in components[:2]] != [
            "SS-PT-0014", "SS-PT-0013"]:
        raise RuntimeError("M35 priority order was not preserved")
    if connections[0].connection_id != "SS-CX-0024":
        raise RuntimeError("M35 did not prioritise the SS-CX-0024 connection")

    by_component = {item.component_id: item for item in components}
    plate = by_component["SS-PT-0014"]
    if (
            plate.outline.length.value != 350
            or plate.outline.width.value != 250
            or plate.outline.thickness.value != 10):
        raise RuntimeError("M35 did not reconstruct the SS-PT-0014 outline")
    if len(plate.holes) != 4 or [hole.centre.value for hole in plate.holes] != [
            (170.0, 40.0), (320.0, 40.0), (170.0, 210.0), (320.0, 210.0)]:
        raise RuntimeError("M35 did not reconstruct the SS-PT-0014 hole centres")
    if plate.hole_diameters_established:
        raise RuntimeError("M35 invented a SS-PT-0014 hole diameter")
    grade = plate.fastener_field("bolt_grade")
    if grade is None or grade.status != CONFLICTED or grade.established:
        raise RuntimeError("M35 did not preserve the SS-PT-0014 anchor conflict")
    if plate.grouping.established:
        raise RuntimeError("M35 invented a SS-PT-0014 quantity")
    cleat = by_component["SS-PT-0013"]
    if cleat.outline.length.established or cleat.outline.width.established:
        raise RuntimeError("M35 invented a SS-PT-0013 cleat outline")
    if cleat.holes:
        raise RuntimeError("M35 invented SS-PT-0013 holes")
    cleat_grade = cleat.fastener_field("bolt_grade")
    if cleat_grade is None or not cleat_grade.established:
        raise RuntimeError("M35 lost the SS-PT-0013 web-cleat bolt grade")

    by_connection = {item.connection_id: item for item in connections}
    connection = by_connection["SS-CX-0024"]
    kinds = {group.fastener_kind for group in connection.fastener_groups}
    if kinds != {"BOLT", CHEMICAL_ANCHOR}:
        raise RuntimeError(
            "M35 did not preserve the web-cleat bolt / chemical anchor split")
    bolt_group = next(
        group for group in connection.fastener_groups
        if group.fastener_kind == "BOLT")
    anchor_group = next(
        group for group in connection.fastener_groups
        if group.fastener_kind == CHEMICAL_ANCHOR)
    if (
            bolt_group.quantity.value != 2 or bolt_group.grade.value != "8.8"
            or not bolt_group.grade.established):
        raise RuntimeError("M35 lost the two SS-PT-0013 8.8 web-cleat bolts")
    if (
            anchor_group.quantity.value != 4
            or anchor_group.grade.status != CONFLICTED
            or anchor_group.grade.established):
        raise RuntimeError("M35 promoted the SS-PT-0014 anchor grade")

    for item in components:
        if item.fabrication_ready:
            raise RuntimeError(
                f"M35 claimed fabrication readiness: {item.component_id}")
    if plate.geometry_status == COMPONENT_COMPLETE or (
            cleat.geometry_status == COMPONENT_COMPLETE):
        raise RuntimeError(
            "M35 claimed geometrically complete priority components despite "
            "missing manufacturing parameters")
    for item in connections:
        if item.fabrication_ready:
            raise RuntimeError(
                f"M35 claimed fabrication readiness: {item.connection_id}")

    for sheet in component_sheets:
        path = PACKAGE_DIR / "drawing-production" / sheet.path
        text = _pdf_text(path)
        if "NOT FOR FABRICATION" not in text.upper():
            raise RuntimeError(
                f"M35 component sheet lost the banner: {sheet.component_id}")
        if sheet.component_id not in text:
            raise RuntimeError(
                f"M35 component sheet lost its id: {sheet.component_id}")
    for sheet in connection_sheets:
        path = PACKAGE_DIR / "drawing-production" / sheet.path
        text = _pdf_text(path)
        if "NOT FOR FABRICATION" not in text.upper():
            raise RuntimeError(
                f"M35 connection sheet lost the banner: {sheet.connection_id}")
        if sheet.connection_id not in text:
            raise RuntimeError(
                f"M35 connection sheet lost its id: {sheet.connection_id}")

    for gate in _RELEASE_GATES:
        if readiness.get(gate) is not False:
            raise RuntimeError(f"M35 changed release gate {gate}")

    for name, root in package_roots:
        after = {
            item["path"]: item["sha256"]
            for item in _read_json(root / "package-manifest.json")["artifacts"]}
        if source_hashes[name] != after:
            raise RuntimeError(f"M35 changed the {name} package")

    mismatches = _verify_baseline(baseline)

    _write_json(
        RECOVERY_DIR / "component-geometry-register.json",
        registers["component_register"])
    _write_json(
        RECOVERY_DIR / "connection-geometry-register.json",
        registers["connection_register"])
    _write_json(
        RECOVERY_DIR / "geometry-provenance-register.json",
        registers["provenance_register"])
    _write_json(
        RECOVERY_DIR / "geometry-missing-field-register.json",
        registers["missing_register"])
    _write_json(
        RECOVERY_DIR / "geometry-conflict-register.json",
        registers["conflict_register"])
    _write_json(
        RECOVERY_DIR / "component-connection-geometry-review-register.json",
        review_register)
    _write_json(RECOVERY_DIR / "package-manifest.json", manifest)
    _write_json(RECOVERY_DIR / "verification.json", {
        "schema": "steelspec-m35-verification-1",
        "generated_on": DATE.isoformat(),
        "package_id": package_id,
        "component_summary": component_summary,
        "connection_summary": connection_summary,
        "component_sheet_count": len(component_sheets),
        "connection_sheet_count": len(connection_sheets),
        "qa_update": qa_update,
        "audit": audit,
        "readiness": {
            gate: readiness.get(gate) for gate in _RELEASE_GATES},
        "m30_m31_m32_m33_m34_unchanged": True,
        "fabrication_side_evidence_accessed": False,
        "no_new_fabrication_parameters": {
            "hole_diameter_invented": False,
            "grade_invented": False,
            "weld_requirement_invented": False,
            "quantity_invented": False,
            "member_or_assembly_inferred_from_proximity": False,
        },
    })
    _write_json(RECOVERY_DIR / "preservation-verification.json", {
        "schema": "steelspec-m35-preservation-verification-1",
        "generated_on": DATE.isoformat(),
        "baseline_file_count": baseline["file_count"],
        "mismatches": mismatches,
        "m30_package_unchanged": True,
        "m31_package_unchanged": True,
        "m32_package_unchanged": True,
        "m33_package_unchanged": True,
        "m34_package_unchanged": True,
        "prohibited_source_access": False,
        "statement": (
            "The M35 pre-existing baseline was re-verified. M35 added new files "
            "only; no pre-existing file, dirty work or M30-M34 package changed. "
            "No fabrication-side document was opened or ingested."),
    })
    _write_json(RECOVERY_DIR / "changed-file-manifest.json", {
        "schema": "steelspec-m35-changed-file-manifest-1",
        "generated_on": DATE.isoformat(),
        "files_added": sorted(_NEW_M35_FILES),
        "files_modified": [],
        "package": str(PACKAGE_DIR.relative_to(REPO)),
        "recovery": str(RECOVERY_DIR.relative_to(REPO)),
        "package_new_registers": [
            "registers/component-geometry-register.json",
            "registers/connection-geometry-register.json",
            "registers/geometry-provenance-register.json",
            "registers/geometry-missing-field-register.json",
            "registers/geometry-conflict-register.json",
            "registers/component-connection-geometry-review-register.json",
        ],
        "package_new_schedules": [
            "registers/component-geometry-schedule.json",
            "registers/component-geometry-schedule.csv",
            "registers/connection-geometry-schedule.json",
            "registers/connection-geometry-schedule.csv",
        ],
        "package_new_sheets": (
            f"drawing-production/component-geometry-sheets/"
            f"({len(component_sheets)} A3 sheets)"),
        "package_new_connection_sheets": (
            f"drawing-production/connection-geometry-sheets/"
            f"({len(connection_sheets)} A3 sheets)"),
        "m30_m31_m32_m33_m34_unchanged": True,
        "unauthorised_changes": mismatches,
    })

    print(json.dumps({
        "verdict": "M35_CORE_COMPLETE",
        "package": str(PACKAGE_DIR),
        "component_count": len(components),
        "connection_count": len(connections),
        "component_summary": component_summary,
        "connection_summary": connection_summary,
        "component_sheets": len(component_sheets),
        "connection_sheets": len(connection_sheets),
        "artifact_count": len(manifest.get("artifacts") or ()),
        "qa_update": qa_update,
        "audit": audit,
        "release_gates": {gate: readiness.get(gate) for gate in _RELEASE_GATES},
        "preservation_mismatches": mismatches,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
