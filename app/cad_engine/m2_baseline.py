"""M2.0 — reproducible, read-only baseline metrics for Sarsfield and A006.

The helper operates only on data the caller supplies.  It never loads a PDF,
writes a file or treats absent information as zero:

* a supplied record with ``None``/empty values is counted as missing;
* an input that was not supplied is reported as ``available: False`` with a
  reason, not as a row of zeros;
* a count of zero is a real count only when the input itself was supplied and
  empty.

The A006 collector builds the existing drawing models and QA so the baseline
measures renderability, QA and cross-reference completeness as well as the raw
package fields.  It changes no model, status or gate.
"""
from __future__ import annotations

import collections
from typing import Any, Iterable, Mapping, Sequence

from app.cad_engine.design_fabrication_package import DesignFabricationPackage
from app.cad_engine.drawing_production_engine import (
    assess_drawing_models,
    build_assembly_drawing_model,
    build_connection_drawing_model,
    build_member_drawing_model,
    build_part_drawing_model,
)

__all__ = [
    "collect_a006_metrics",
    "collect_sarsfield_metrics",
    "collect_baseline",
    "BASELINE_SCHEMA",
]

BASELINE_SCHEMA = "steelspec-m2-baseline-1"


def _present(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple, dict, set, frozenset)):
        return len(value) > 0
    return True


def _positive_present(value: Any) -> bool:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    return value > 0


def _field_counts(records: Sequence[Any], fields: Iterable[str], *,
                  positive: Iterable[str] = ()) -> dict[str, dict[str, int]]:
    positive_set = set(positive)
    out: dict[str, dict[str, int]] = {}
    for field in fields:
        if field in positive_set:
            established = sum(
                1 for record in records
                if _positive_present(getattr(record, field, None)))
        else:
            established = sum(
                1 for record in records
                if _present(getattr(record, field, None)))
        out[field] = {
            "established": established,
            "missing": len(records) - established,
        }
    return out


def _counter(records: Sequence[Any], attribute: str) -> dict[str, int]:
    return dict(collections.Counter(
        str(getattr(record, attribute, None)) for record in records))


def _flatten_counter(records: Sequence[Any], attribute: str) -> dict[str, int]:
    values: list[str] = []
    for record in records:
        for value in (getattr(record, attribute, ()) or ()):
            values.append(str(value))
    return dict(collections.Counter(values))


def _empty_section(reason: str) -> dict[str, Any]:
    return {"available": False, "reason": reason}


def _drawing_metrics(
    package: DesignFabricationPackage, *, practice: Any = None,
) -> dict[str, Any]:
    part_models = [
        build_part_drawing_model(package, part, practice=practice)
        for part in package.parts
    ]
    member_models = [
        build_member_drawing_model(package, member)
        for member in package.members
    ]
    assembly_models = [
        build_assembly_drawing_model(package, assembly)
        for assembly in package.assemblies
    ]
    connection_models = [
        build_connection_drawing_model(package, connection)
        for connection in package.connections
    ]
    package_qa = assess_drawing_models(
        package, part_models, member_models, assembly_models,
        connection_models=connection_models)
    model_qa = [
        item for model in (*part_models, *member_models, *assembly_models,
                           *connection_models)
        for item in getattr(model, "qa", ())
    ]
    qa = list(package_qa) + model_qa

    def _summary(models: Sequence[Any]) -> dict[str, Any]:
        return {
            "total": len(models),
            "renderable": sum(1 for model in models if model.can_render),
            "blocked": sum(1 for model in models if not model.can_render),
            "statuses": dict(collections.Counter(
                str(model.status) for model in models)),
        }

    return {
        "part": _summary(part_models),
        "member": _summary(member_models),
        "connection": _summary(connection_models),
        "assembly": _summary(assembly_models),
        "qa": {
            "total": len(qa),
            "by_severity": dict(collections.Counter(
                str(item.severity) for item in qa)),
            "by_code": dict(collections.Counter(
                str(item.code) for item in qa)),
        },
        "cross_references": {
            "member_models_with_connection_drawings": sum(
                1 for model in member_models
                if model.connection_drawing_numbers),
            "part_models_with_connection_drawings": sum(
                1 for model in part_models
                if model.connection_drawing_numbers),
            "connection_models_with_member_drawings": sum(
                1 for model in connection_models
                if model.member_drawing_numbers),
            "connection_models_with_part_drawings": sum(
                1 for model in connection_models
                if model.part_drawing_numbers),
            "connection_models_with_assembly_ids": sum(
                1 for model in connection_models if model.assembly_ids),
        },
    }


def collect_a006_metrics(
    package: DesignFabricationPackage | None, *, practice: Any = None,
    include_drawings: bool = True,
) -> dict[str, Any]:
    """Measure the A006 package model; never fills a missing value with zero."""
    if package is None:
        return _empty_section("A006 package not supplied")

    members = list(package.members)
    parts = list(package.parts)
    connections = list(package.connections)
    assemblies = list(package.assemblies)

    member_fields = (
        "section", "grade", "length_mm", "quantity", "orientation",
        "detail_reference",
    )
    part_fields = (
        "outline_length_mm", "outline_width_mm", "outline_thickness_mm",
        "hole_count", "hole_diameter_mm", "hole_centres_mm",
        "bolt_quantity", "bolt_size", "bolt_grade", "material_grade",
        "quantity", "weld_evidence",
    )
    connection_fields = (
        "detail_reference", "connection_type", "connects_members",
        "bolts", "plates", "welds", "material_evidence",
        "member_association_evidence", "plate_evidence", "bolt_evidence",
        "hole_evidence", "weld_evidence",
    )

    out: dict[str, Any] = {
        "available": True,
        "package_id": package.identity.package_id,
        "project_id": package.identity.project_id,
        "state": package.state,
        "gates": {
            str(gate.name): str(gate.status) for gate in package.gates
        },
        "members": {
            "count": len(members),
            "field_count_meaning": "non-empty field values; not confirmation",
            "fields": _field_counts(members, member_fields),
            "missing_fields": _flatten_counter(members, "missing_fields"),
            "package_status": _counter(members, "package_status"),
            "evidence_status": _counter(members, "evidence_status"),
            "part_drawing_status": _counter(members, "part_drawing_status"),
        },
        "parts": {
            "count": len(parts),
            "field_count_meaning": (
                "non-empty value fields; approval status is separate; "
                "not fabrication readiness"),
            "fields": _field_counts(
                parts, part_fields,
                positive=("outline_length_mm", "outline_width_mm",
                          "outline_thickness_mm", "hole_count",
                          "hole_diameter_mm", "bolt_quantity", "quantity")),
            "missing_fields": _flatten_counter(parts, "missing_fields"),
            "conflicted_fields": _flatten_counter(parts, "conflicted_fields"),
            "approval_status": _counter(parts, "approval_status"),
            "gate_c_allowed": sum(
                1 for part in parts if part.gate_c.get("allowed")),
            "gate_d_allowed": sum(
                1 for part in parts if part.gate_d.get("allowed")),
        },
        "connections": {
            "count": len(connections),
            "field_count_meaning": (
                "non-empty evidence collections; not completeness or "
                "fabrication readiness"),
            "fields": _field_counts(connections, connection_fields),
            "unresolved_fields": _flatten_counter(
                connections, "unresolved_fields"),
            "package_status": _counter(connections, "package_status"),
            "assembly_applicability": _counter(
                connections, "assembly_applicability"),
            "connection_blockers": _flatten_counter(
                connections, "connection_blockers"),
        },
        "assemblies": {
            "count": len(assemblies),
            "drawing_status": _counter(assemblies, "drawing_status"),
        },
    }
    if include_drawings:
        out["drawings"] = _drawing_metrics(package, practice=practice)
    return out


def _end_counts(classification: Mapping[str, Any]) -> dict[str, Any]:
    ends = classification.get("ends")
    if not isinstance(ends, Mapping):
        return _empty_section("classification has no ends mapping")
    pairs = 0
    basis: collections.Counter[str] = collections.Counter()
    types: collections.Counter[str] = collections.Counter()
    for value in ends.values():
        if not isinstance(value, Mapping):
            continue
        found = False
        for side in ("start", "end"):
            end = value.get(side)
            if isinstance(end, Mapping):
                found = True
                basis[str(end.get("basis"))] += 1
                types[str(end.get("type"))] += 1
        if found:
            pairs += 1
    return {
        "available": True,
        "pairs": pairs,
        "ends": sum(basis.values()),
        "by_basis": dict(basis),
        "by_type": dict(types),
        "unknown_ends": sum(
            count for key, count in basis.items()
            if key in ("None", "UNKNOWN", "")),
    }


def collect_sarsfield_metrics(
    *,
    register: Mapping[str, Any] | None = None,
    classification: Mapping[str, Any] | None = None,
    deductions: Mapping[str, Any] | None = None,
    manifest: Mapping[str, Any] | None = None,
    issues: Mapping[str, Any] | None = None,
    connection_rows: Mapping[str, Any] | None = None,
    pipeline_report: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Measure the Sarsfield pipeline inputs.  Absent inputs are not zero."""
    supplied = any(
        item is not None
        for item in (register, classification, deductions, manifest, issues,
                     connection_rows, pipeline_report))
    out: dict[str, Any] = {"available": supplied}
    if not supplied:
        out["reason"] = "no Sarsfield inputs supplied"

    if register is None:
        out["register"] = _empty_section("register not supplied")
    else:
        entries = list(register.get("entries") or ())
        out["register"] = {
            "available": True,
            "entries": len(entries),
            "scaled_lengths": sum(
                1 for entry in entries
                if _positive_present(entry.get("scaled_length_mm"))),
            "sections": sum(
                1 for entry in entries if _present(entry.get("schedule_section"))),
            "statuses": dict(collections.Counter(
                str(entry.get("status")) for entry in entries)),
        }

    out["ends"] = (
        _end_counts(classification) if classification is not None
        else _empty_section("classification not supplied"))

    if deductions is None and pipeline_report is not None:
        stages = pipeline_report.get("stages") or {}
        run_stage = stages.get("run_sheets")
        if isinstance(run_stage, Mapping) and "deductions_given" in run_stage:
            deductions = {"deductions": run_stage.get("deductions_given") or []}

    if deductions is None:
        out["deductions"] = _empty_section("deductions not supplied")
    else:
        raw = deductions.get("deductions") if isinstance(deductions, Mapping) else None
        count = len(raw) if isinstance(raw, (list, tuple, Mapping)) else None
        out["deductions"] = {
            "available": True,
            "count": count,
            "supplied": count is not None,
        }

    if manifest is None:
        out["run_sheets"] = _empty_section("member-run manifest not supplied")
    else:
        runs = list(manifest.get("runs") or ())
        counts = manifest.get("counts") or {}
        out["run_sheets"] = {
            "available": True,
            "runs": len(runs),
            "counts": dict(counts),
            "with_cut_length": sum(
                1 for run in runs if _positive_present(run.get("cut_length_mm"))),
            "waiting_on": dict(collections.Counter(
                str(reason) for run in runs
                for reason in (run.get("waiting_on") or ()))),
        }

    if issues is None:
        out["issues"] = _empty_section("issues list not supplied")
    else:
        items = list(issues.get("issues") or ())
        out["issues"] = {
            "available": True,
            "total": len(items),
            "by_status": dict(collections.Counter(
                str(item.get("status")) for item in items)),
            "by_owner": dict(collections.Counter(
                str(item.get("owner")) for item in items)),
            "blocking": sum(1 for item in items if item.get("blocking")),
        }

    if connection_rows is None:
        out["connection_rows"] = _empty_section("connection rows not supplied")
    else:
        out["connection_rows"] = {
            "available": True,
            "bolt_rows": len(connection_rows.get("bolt_rows") or ()),
            "weld_rows": len(connection_rows.get("weld_rows") or ()),
            "plate_rows": len(connection_rows.get("plate_rows") or ()),
        }

    if pipeline_report is None:
        out["package"] = _empty_section("pipeline report not supplied")
    else:
        stages = pipeline_report.get("stages") or {}
        package_stage = stages.get("package") or {}
        parts_stage = stages.get("parts") or {}
        assemblies_stage = stages.get("assemblies") or {}
        out["package"] = {
            "available": True,
            "pages": package_stage.get("pages"),
            "drawings": package_stage.get("drawings"),
            "status": package_stage.get("status"),
            "parts_sheets": (
                parts_stage.get("sheets")
                if isinstance(parts_stage, Mapping) else None),
            "parts_skipped": (
                len(parts_stage.get("skipped") or ())
                if isinstance(parts_stage, Mapping) else None),
            "assembly_sheets": (
                assemblies_stage.get("sheets")
                if isinstance(assemblies_stage, Mapping) else None),
        }
    return out


def collect_baseline(
    a006_package: DesignFabricationPackage | None = None,
    *,
    sarsfield: Mapping[str, Any] | None = None,
    source_provenance: Mapping[str, Any] | None = None,
    practice: Any = None,
) -> dict[str, Any]:
    """Assemble the M2.0 baseline report; every unavailable input is explicit."""
    return {
        "schema": BASELINE_SCHEMA,
        "a006": collect_a006_metrics(
            a006_package, practice=practice) if a006_package is not None
        else _empty_section("A006 package not supplied"),
        "sarsfield": (
            dict(sarsfield) if sarsfield is not None
            else _empty_section("Sarsfield inputs not supplied")),
        "source_provenance": (
            dict(source_provenance) if source_provenance is not None
            else _empty_section("source provenance not supplied")),
    }
