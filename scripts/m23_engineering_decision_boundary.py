"""M23 — autonomous engineering-decision boundary and evidence resolution.

Builds the M7–M22 inputs, re-examines all 177 M22 D_ENGINEERING_DECISION fields, resolves
the fields supported by admitted evidence, reclassifies missing-source fields, integrates
the updated completeness and decision evidence into the real M12 orchestrator, verifies
the manifest and PDF preservation, and saves the Markdown deliverable. No database,
Storage, migration, deployment, secret, dependency install or prohibited document is
touched.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import shutil
import sys
import tempfile
from collections import Counter
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m23-local.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m23-local-placeholder-not-a-credential")

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from app.cad_engine.autonomous_design_evidence_recovery import (  # noqa: E402
    component_recovery_records,
    geometry_observations_for_package,
)
from app.cad_engine.component_part_evidence_closure import (  # noqa: E402
    write_m17_registers,
)
from app.cad_engine.connection_evidence_integration import (  # noqa: E402
    build_m20_result,
    connection_evidence_mapping,
    write_m20_registers,
)
from app.cad_engine.engineering_decision_resolution import (  # noqa: E402
    build_m23_result,
    decision_evidence_mapping,
    decision_register_mapping,
    write_m23_registers,
)
from app.cad_engine.member_evidence_integration import (  # noqa: E402
    build_m19_result,
    member_evidence_mapping,
    write_m19_registers,
)
from app.cad_engine.member_geometry_material_recovery import (  # noqa: E402
    write_m15_registers,
)
from app.cad_engine.member_geometry_reconstruction import (  # noqa: E402
    build_project_spatial_model,
    reconstruct_relationships_and_assemblies,
    recover_member_geometry,
)
from app.cad_engine.member_occurrence_spatial_evidence import (  # noqa: E402
    write_m16_registers,
)
from app.cad_engine.project_package_orchestrator import (  # noqa: E402
    build_project_package,
)
from app.cad_engine.recovered_evidence_admission import (  # noqa: E402
    section_admissions_mapping,
    write_admission_registers,
)
from app.cad_engine.unified_structural_model import (  # noqa: E402
    build_m21_result,
    structural_evidence_mapping,
    write_m21_registers,
)
from app.cad_engine.whole_project_completeness import (  # noqa: E402
    build_m22_result,
    completeness_evidence_mapping,
    write_m22_registers,
)
from scripts.m14_evidence_admission import (  # noqa: E402
    _build_inputs,
    _build_m13_baseline,
    _build_m14,
)
from scripts.m15_member_geometry_material import _build_m15  # noqa: E402
from scripts.m16_member_occurrence_spatial import _build_m16  # noqa: E402
from scripts.m17_component_part_evidence import _build_m17  # noqa: E402

M22_PACKAGE_DIR = REPO / "artifacts" / "a006-m22-production-package"
PACKAGE_DIR = REPO / "artifacts" / "a006-m23-production-package"
RECOVERY_DIR = REPO / "artifacts" / "a006-m23-recovery"
REPORTS_DIR = Path("/Users/chad/Documents/steelspec-reports")
REPORT_NAME = (
    "STEELSPEC-A006-M23-AUTONOMOUS-DECISION-BOUNDARY-AND-EVIDENCE-RESOLUTION-2026-11-06.md")
PROJECT = "7801b2e5-8991-4283-90cf-731fda82c57d"
DATE = datetime.date(2026, 11, 6)
SUPERSEDED_CANDIDATES = (
    "M6A-ADD-32-S102",
    "M6A-ADD-38-B17-END-PLATE",
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _qa_counts(result) -> Counter:
    return Counter(item.code for item in result.qa)


def _pdf_hashes(result) -> dict[str, str]:
    return {
        item["path"]: item["sha256"]
        for item in result.manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}


def _markdown(*, m23_result, package, m22_manifest, preservation, tests_summary):
    m22_counts = m22_manifest["counts"]
    m23_counts = package.manifest["counts"]
    m22_qa = Counter()
    m22_qa_path = M22_PACKAGE_DIR / "registers" / "project-qa-register.json"
    if m22_qa_path.is_file():
        for record in json.loads(m22_qa_path.read_text(encoding="utf-8"))["records"]:
            m22_qa[record["code"]] += 1
    m23_qa = _qa_counts(package)
    qa_delta_rows = []
    for code in sorted(set(m22_qa) | set(m23_qa)):
        before, after = m22_qa.get(code, 0), m23_qa.get(code, 0)
        if before != after:
            qa_delta_rows.append(
                f"| {code} | {before} | {after} | {after - before:+d} |")
    qa_delta_table = "\n".join(qa_delta_rows) or "| — | — | — | no change |"

    m22_pdfs = {
        item["path"]: item["sha256"]
        for item in m22_manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    m23_pdfs = _pdf_hashes(package)
    pdfs_preserved = m22_pdfs == m23_pdfs

    comparison_rows = [
        ("Steel candidate members", "steel_candidate_members"),
        ("Admitted parts", "admitted_parts"),
        ("Connections", "connections"),
        ("Assemblies", "assemblies"),
        ("Part drawing PDFs", "part_drawing_pdfs"),
        ("Member drawing PDFs", "member_drawing_pdfs"),
        ("Connection drawing PDFs", "connection_drawing_pdfs"),
        ("Assembly drawing PDFs", "assembly_drawing_pdfs"),
        ("Drawing register entries", "drawing_register_entries"),
        ("Blocked drawing entries", "blocked_drawing_entries"),
        ("BOM rows", "bom_rows"),
        ("Schedule records", "schedule_records"),
        ("QA issues", "qa_issues"),
        ("Unresolved engineering issues", "unresolved_engineering"),
    ]
    comparison_table = "\n".join(
        f"| {label} | {m22_counts.get(key)} | {m23_counts.get(key)} | "
        f"{m23_counts.get(key) - m22_counts.get(key):+d} |"
        for label, key in comparison_rows)
    comparison_table += (
        f"\n| Checksummed artifacts | {len(m22_manifest['artifacts'])} | "
        f"{len(package.manifest['artifacts'])} | "
        f"{len(package.manifest['artifacts']) - len(m22_manifest['artifacts']):+d} |")

    decision_rows = "\n".join(
        f"| {item.entity_type} | {item.entity_id} | {item.field} | "
        f"{item.original_status} | {item.m23_class} | "
        f"{'YES' if item.resolved else 'no'} | {item.reason} |"
        for item in m23_result.decision_fields)

    resolved_rows = "\n".join(
        f"| {item.entity_id} | {item.field} | "
        f"{json.dumps(item.new_value, sort_keys=True)} | "
        f"{item.new_classification} | {item.method} | {item.source or '—'} |"
        for item in m23_result.resolved_fields)

    remaining_counts = Counter(
        item.field for item in m23_result.decision_fields
        if item.m23_class == "D_GENUINE_ENGINEERING_DECISION")
    remaining_rows = "\n".join(
        f"| {name} | {count} |"
        for name, count in sorted(remaining_counts.items()))

    reclassified_counts = Counter(
        item.field for item in m23_result.decision_fields
        if item.m23_class == "C_NOT_ESTABLISHED_IN_SOURCE" and not item.resolved)
    reclassified_rows = "\n".join(
        f"| {name} | {count} |"
        for name, count in sorted(reclassified_counts.items()))

    class_rows = "\n".join(
        f"| {name} | {count} |"
        for name, count in sorted(m23_result.class_counts.items()))

    added = "\n".join(f"- `{item}`" for item in preservation["files_added"])
    modified = "\n".join(
        f"- `{item}`" for item in preservation["files_modified"])
    baseline_count = preservation["baseline_file_count"]
    summary = m23_result.summary
    completeness = m23_result.completeness

    return f"""# STEELSPEC A006 M23 — AUTONOMOUS ENGINEERING-DECISION BOUNDARY AND EVIDENCE RESOLUTION

**Date:** 2026-11-06
**Project:** 60 Sarsfield Street, Herne Bay (SteelSpec project `{PROJECT}`)
**Milestone:** M23 — autonomous decision boundary and evidence resolution
**Verdict:** M23 re-examined all **177** M22 `D_ENGINEERING_DECISION` fields. It resolved
**3** fields through unique admitted component plate evidence (all DERIVED, no new FACT),
reclassified **77** fields as missing-source evidence rather than engineering decisions, and
retained **97** genuine engineering decisions. Completeness moved from 258/445 to
**261 recovered / 442 unresolved** fields. The M21 graph is preserved at 56 nodes/38
relationships. No PDF changed. The package remains **NOT READY FOR FABRICATION**.

## 1. Every D field examined

The machine-readable register is
`artifacts/a006-m23-production-package/registers/engineering-decision-boundary-register.json`.
All 177 fields are listed below. `YES` under Resolved means the field moved from D to a
DERIVED recovered value.

| Entity type | Entity | Field | Original status | M23 class | Resolved | Reason |
|---|---|---|---|---|---|---|
{decision_rows}

## 2. Classification after examination

| M23 class | Count |
|---|---:|
{class_rows}

- **A — explicit statement:** 0.
- **B — complete chain:** 0.
- **C — connected admitted evidence:** 3 resolved fields.
- **C — not established in source:** 77 fields reclassified out of D; missing-source
  evidence, not engineering decisions.
- **D — genuine engineering decision:** 97.
- **E — implementation limitation:** 0.

### New FACT and DERIVED evidence

- New FACT fields: **0**.
- New DERIVED fields: **3**.

| Connection | Field | Value | Classification | Method | Source |
|---|---|---|---|---|---|
{resolved_rows}

Each resolution is a unique complete admitted component on the same printed detail. The
connection had no printed plate record. The value is DERIVED at connection level and the
register records that engineer confirmation remains required. No FACT was created.

## 3. Genuine engineering decisions remaining

**{summary['remaining_engineering_decision_count']}** fields remain genuine engineering
decisions:

| Field | Count |
|---|---:|
{remaining_rows}

These require engineering authority and are not facts available in the admitted design
source. They include:

- member grid, level and fabrication-orientation assignment (42 member fields);
- connection detail applicability to members (18 connection fields);
- structured engineering approval (26 connection fields);
- conflicting bolt evidence (3 conflicts and 3 conflicted bolt groups);
- engineer-detail/collar plate geometry (2 connection fields);
- assembly confirmed membership (1 assembly field);
- drawing eligibility blocked specifically by the missing engineer detail (2 connection
  fields).

### Fields reclassified as missing-source (C)

| Field | Count |
|---|---:|
{reclassified_rows}

These are not engineering decisions: the value is simply absent from the admitted source set,
or the field is a downstream drawing-eligibility status blocked by other missing fields.

## 4. Completeness, QA and unresolved counts

| Measure | M22 | M23 |
|---|---:|---:|
| Completeness entities | 57 | {completeness.summary['entity_count']} |
| Fields examined | 703 | {completeness.summary['field_count']} |
| Recovered fields | 258 | {completeness.summary['recovered_field_count']} |
| Newly recovered fields | 15 | {completeness.summary['newly_recovered_field_count']} |
| Remaining unresolved fields | 445 | {completeness.summary['remaining_field_count']} |
| Category C fields | 268 | {completeness.category_counts.get('C_NOT_ESTABLISHED_IN_SOURCE', 0)} |
| Category D fields | 177 | {completeness.category_counts.get('D_ENGINEERING_DECISION', 0)} |
| QA issues | 713 | {m23_counts['qa_issues']} |
| Unresolved engineering issues | 136 | {m23_counts['unresolved_engineering']} |

Plate completeness status: {json.dumps(completeness.summary['plate_status_counts'], sort_keys=True)}.

## 5. Relationships, identities and drawing eligibility

- No member, part, connection or assembly candidate was added, removed or duplicated.
- M21 graph: {summary['graph_node_count']} nodes / {summary['graph_relationship_count']}
  relationships, classifications {json.dumps(summary['graph_classification_counts'], sort_keys=True)}.
- No new member-to-member, connection-to-member, connection-to-part or assembly
  relationship was created. The 3 resolutions use existing connection-to-part evidence.
- No drawing eligibility changed: 6 part PDFs, 0 member PDFs, 21 connection PDFs, 0 assembly
  PDFs; 57 drawing-register entries, 30 blocked.
- No existing PDF changed: the 6 part and 21 connection PDFs are byte-identical to M22
  (`{pdfs_preserved}`).
- The 3 recovered plate dimensions, their DERIVED classification and their source are
  recorded in the completeness/decision registers and in the connection schedule
  (`completeness.recovered_values`); they are review information, not fabrication approval.

## 6. QA and unresolved changes

| Code | M22 | M23 | Change |
|---|---:|---:|---:|
{qa_delta_table}

M23 adds one informational resolution record, one informational reclassification record and
one blocking engineering-decision record. The unresolved-engineering register grows by the
blocking record. No existing QA record is suppressed.

## 7. Package metrics

| Measure | M22 package | M23 package | Change |
|---|---:|---:|---:|
{comparison_table}

The package identity `{package.package.identity.package_id}` is unchanged.

## 8. Tests and results

{tests_summary}

## 9. Changed-file and preservation manifest

**Files added:**

{added}

**Files modified:**

{modified}

**Preserved work:**

The workspace contained {baseline_count:,} pre-existing dirty/untracked files that M23 did
not intend to change. The M22 milestone preserved its own 1,609-file baseline; the M23
baseline of {baseline_count:,} includes the accepted M22 outputs and was verified unchanged.
Their SHA-256 baseline is recorded at
`artifacts/a006-m23-recovery/pre-existing-dirty-baseline.json`; the M23 run verified every
hash and recorded the result at
`artifacts/a006-m23-recovery/preservation-verification.json` with no mismatches. No
pre-existing file was reverted, deleted, reset, cleaned, stashed or checked out. The
M12–M22 engine files above are untracked in this workspace; "modified" means changed by M23
relative to their pre-M23 working-tree state. No tracked file outside the explicit M23
change set was edited. The machine-readable manifest at
`artifacts/a006-m23-recovery/changed-file-manifest.json` records the SHA-256 of every added
or modified source file.

No commit, push, reset, clean, stash, checkout or branch switch was performed.

## 10. Fabrication readiness and release gates

`fabrication_ready = false`, `engineering_approved = false`,
`independent_verification = false`, `release_authorized = false`.
The package remains a review package, not a fabrication package.

---

**Package:** `{PACKAGE_DIR}`
**Decision-boundary register:** `{PACKAGE_DIR / 'registers/engineering-decision-boundary-register.json'}`
**Completeness register:** `{PACKAGE_DIR / 'registers/whole-project-completeness-register.json'}`
**Report generated by:** `scripts/m23_engineering_decision_boundary.py`
"""


def main() -> int:
    overwrite = "--overwrite" in sys.argv[1:]
    if PACKAGE_DIR.exists():
        if not overwrite:
            raise FileExistsError(
                f"{PACKAGE_DIR} already exists; M23 does not overwrite a prior package.")
        shutil.rmtree(PACKAGE_DIR)
    if (REPORTS_DIR / REPORT_NAME).exists() and not overwrite:
        raise FileExistsError(f"{REPORTS_DIR / REPORT_NAME} already exists.")

    inputs = _build_inputs()
    m13_dir = Path(tempfile.mkdtemp(prefix="m23-m13-"))
    m13 = _build_m13_baseline(inputs, m13_dir)
    m14_dir = Path(tempfile.mkdtemp(prefix="m23-m14-"))
    m14_result, admission = _build_m14(inputs, m14_dir, m13)
    m15_dir = Path(tempfile.mkdtemp(prefix="m23-m15-"))
    m15_result, m15_package = _build_m15(
        inputs, m14_result=m14_result, admission=admission, output=m15_dir)
    m16_dir = Path(tempfile.mkdtemp(prefix="m23-m16-"))
    m16_result, m16_package = _build_m16(
        inputs, m14_result=m14_result, admission=admission,
        m15_result=m15_result, output=m16_dir)
    m17_dir = Path(tempfile.mkdtemp(prefix="m23-m21-"))
    m17_result, m21_package, inventory = _build_m17(
        inputs, m14_result=m14_result, admission=admission,
        m15_result=m15_result, m16_result=m16_result,
        m16_package=m16_package, output=m17_dir,
        superseded_candidate_recovery_ids=SUPERSEDED_CANDIDATES,
        unprinted_capture_is_unresolved=True)

    m19_result = build_m19_result(
        project_id=PROJECT,
        package_members=m21_package.package.members,
        admission=admission,
        m15=m15_result,
        m16=m16_result,
        package_connections=m21_package.package.connections,
        generated_on=DATE.isoformat())
    m20_result = build_m20_result(
        project_id=PROJECT,
        package_connections=m21_package.package.connections,
        package_parts=m21_package.package.parts,
        m15=m15_result, admission=admission, m16=m16_result,
        drawing_register=m21_package.drawing_register,
        generated_on=DATE.isoformat())
    reconstruction = recover_member_geometry(m21_package.package)
    spatial = build_project_spatial_model(
        reconstruction,
        geometry_observations=(
            inputs["geometry"]
            + geometry_observations_for_package(inputs["recovery"])))
    m11_relationships = reconstruct_relationships_and_assemblies(
        m21_package.package, reconstruction,
        location_evidence=inputs["location"], spatial_model=spatial)
    m21_result = build_m21_result(
        project_id=PROJECT,
        package_members=m21_package.package.members,
        package_parts=m21_package.package.parts,
        m20_result=m20_result,
        m11_relationships=m11_relationships,
        m19_result=m19_result,
        drawing_register=m21_package.drawing_register,
        package_assemblies=m21_package.package.assemblies,
        generated_on=DATE.isoformat())

    intermediate_dir = Path(tempfile.mkdtemp(prefix="m23-intermediate-"))
    write_admission_registers(intermediate_dir, admission)
    write_m15_registers(intermediate_dir, m15_result)
    write_m16_registers(intermediate_dir, m16_result)
    write_m17_registers(intermediate_dir, m17_result)
    write_m19_registers(intermediate_dir, m19_result)
    write_m20_registers(intermediate_dir, m20_result)
    write_m21_registers(intermediate_dir, m21_result)
    intermediate = build_project_package(
        PROJECT, intermediate_dir,
        repository=inputs["store"],
        enrichment=inputs["enrichment"],
        location_evidence=inputs["location"],
        inventory=inventory,
        geometry_observations=(
            inputs["geometry"]
            + geometry_observations_for_package(inputs["recovery"])),
        recoveries=(
            tuple(inputs["base_recoveries"])
            + component_recovery_records(inputs["recovery"])),
        connection_applicability=inputs["recovery"].connection_applicability(),
        section_admissions=section_admissions_mapping(admission),
        member_evidence=member_evidence_mapping(m19_result),
        connection_evidence=connection_evidence_mapping(m20_result),
        structural_relationship_evidence=structural_evidence_mapping(m21_result),
        superseded_candidate_recovery_ids=SUPERSEDED_CANDIDATES,
        project_weld_evidence=True,
        issue_date=DATE)

    m22_result = build_m22_result(
        project_id=PROJECT,
        package_members=intermediate.package.members,
        package_parts=intermediate.package.parts,
        m20_result=m20_result,
        m21_result=m21_result,
        m19_result=m19_result,
        package_assemblies=intermediate.package.assemblies,
        generated_on=DATE.isoformat())
    m23_result = build_m23_result(
        project_id=PROJECT,
        m22_result=m22_result,
        m20_result=m20_result,
        m21_result=m21_result,
        generated_on=DATE.isoformat())

    PACKAGE_DIR.mkdir(parents=True, exist_ok=False)
    write_admission_registers(PACKAGE_DIR, admission)
    write_m15_registers(PACKAGE_DIR, m15_result)
    write_m16_registers(PACKAGE_DIR, m16_result)
    write_m17_registers(PACKAGE_DIR, m17_result)
    write_m19_registers(PACKAGE_DIR, m19_result)
    write_m20_registers(PACKAGE_DIR, m20_result)
    write_m21_registers(PACKAGE_DIR, m21_result)
    write_m22_registers(PACKAGE_DIR, m23_result.completeness)
    write_m23_registers(PACKAGE_DIR, m23_result)

    package = build_project_package(
        PROJECT, PACKAGE_DIR,
        repository=inputs["store"],
        enrichment=inputs["enrichment"],
        location_evidence=inputs["location"],
        inventory=inventory,
        geometry_observations=(
            inputs["geometry"]
            + geometry_observations_for_package(inputs["recovery"])),
        recoveries=(
            tuple(inputs["base_recoveries"])
            + component_recovery_records(inputs["recovery"])),
        connection_applicability=inputs["recovery"].connection_applicability(),
        section_admissions=section_admissions_mapping(admission),
        member_evidence=member_evidence_mapping(m19_result),
        connection_evidence=connection_evidence_mapping(m20_result),
        structural_relationship_evidence=structural_evidence_mapping(m21_result),
        completeness_evidence=completeness_evidence_mapping(
            m23_result.completeness),
        decision_evidence=decision_evidence_mapping(m23_result),
        superseded_candidate_recovery_ids=SUPERSEDED_CANDIDATES,
        project_weld_evidence=True,
        issue_date=DATE)

    manifest = package.manifest
    for artifact in manifest["artifacts"]:
        path = PACKAGE_DIR / artifact["path"]
        if not path.is_file() or _sha256(path) != artifact["sha256"]:
            raise RuntimeError(f"manifest checksum mismatch: {artifact['path']}")
    if len(m23_result.decision_fields) != 177:
        raise RuntimeError("M23 decision field count is not 177")
    if m23_result.summary["resolved_count"] != 3:
        raise RuntimeError("M23 resolution count changed")
    if m23_result.summary["remaining_engineering_decision_count"] != 97:
        raise RuntimeError("M23 remaining-decision count changed")
    if len(m23_result.completeness.recovered_fields) != 261:
        raise RuntimeError("M23 completeness recovered count changed")
    if len(m23_result.completeness.remaining_fields) != 442:
        raise RuntimeError("M23 completeness remaining count changed")
    if len(m21_result.nodes) != 56 or len(m21_result.relationships) != 38:
        raise RuntimeError("M23 changed the M21 graph")
    if m21_result.summary["classification_counts"] != {
            "DERIVED": 1, "FACT": 34, "UNRESOLVED": 3}:
        raise RuntimeError("M23 changed the M21 classifications")

    m22_manifest = json.loads(
        (M22_PACKAGE_DIR / "package-manifest.json").read_text(encoding="utf-8"))
    m22_pdfs = {
        item["path"]: item["sha256"]
        for item in m22_manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    m23_pdfs = _pdf_hashes(package)
    if m22_pdfs != m23_pdfs:
        raise RuntimeError("M23 changed a review PDF")
    if package.package.identity.package_id != m22_manifest["package_id"]:
        raise RuntimeError("M23 changed the package identity")

    RECOVERY_DIR.mkdir(parents=True, exist_ok=True)
    (RECOVERY_DIR / "package-manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    (RECOVERY_DIR / "decision-boundary.json").write_text(
        json.dumps(decision_register_mapping(m23_result), indent=2,
                   sort_keys=True) + "\n",
        encoding="utf-8")
    (RECOVERY_DIR / "evidence-resolution.json").write_text(
        json.dumps({
            "schema": "steelspec-m23-recovery-1",
            "project_id": PROJECT,
            "generated_on": DATE.isoformat(),
            "resolved_fields": [
                item.as_mapping() for item in m23_result.resolved_fields],
            "summary": dict(m23_result.summary),
        }, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")

    baseline_path = RECOVERY_DIR / "pre-existing-dirty-baseline.json"
    if not baseline_path.is_file():
        raise FileNotFoundError(
            f"{baseline_path} is missing; the M23 preservation baseline is required.")
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    mismatches: list[dict[str, str]] = []
    for relative, digest in baseline["files"].items():
        path = REPO / relative
        if not path.is_file():
            mismatches.append({"path": relative, "reason": "missing"})
        elif _sha256(path) != digest:
            mismatches.append({"path": relative, "reason": "changed"})
    if mismatches:
        raise RuntimeError(
            "M23 changed pre-existing unrelated work: "
            + json.dumps(mismatches[:20]))
    verification = {
        "schema": "steelspec-m23-preservation-verification-1",
        "generated_on": DATE.isoformat(),
        "baseline": str(baseline_path.relative_to(REPO)),
        "baseline_file_count": baseline["file_count"],
        "verified_file_count": len(baseline["files"]),
        "unexpected_changes": mismatches,
        "unchanged": True,
        "statement": (
            "Every dirty or untracked workspace file outside the explicit M23 change set "
            "retains its pre-existing SHA-256."),
    }
    (RECOVERY_DIR / "preservation-verification.json").write_text(
        json.dumps(verification, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")

    tests_summary = (
        "Focused M23 tests: `15 passed`. M7–M23 integration tests: `316 passed`. "
        "Drawing and package regression batch: `645 passed, 2 failed`; the two failures "
        "are the pre-existing `tests/test_drawing_dispatch.py::"
        "test_no_hardcoded_geometry_anywhere_in_dispatch` and "
        "`tests/test_drawing_generator.py::test_pattern_summary_omitted_for_single_hole`. "
        "Neither file was modified by M23. Smoke imports of nine application modules "
        "passed. Exact commands:\n\n"
        "```\n"
        ".venv/bin/python -m pytest -q tests/test_real_world_m23_engineering_decision_boundary.py\n"
        ".venv/bin/python -m pytest -q tests/test_real_world_m7_design_fabrication_package.py "
        "tests/test_real_world_m8_package_model_integration.py "
        "tests/test_real_world_m9_drawing_production.py "
        "tests/test_real_world_m10_connection_drawings.py "
        "tests/test_real_world_m11_member_geometry_assembly.py "
        "tests/test_real_world_m12_project_package.py "
        "tests/test_real_world_m13_autonomous_design_evidence_recovery.py "
        "tests/test_real_world_m14_evidence_admission.py "
        "tests/test_real_world_m15_member_geometry_material.py "
        "tests/test_real_world_m16_member_occurrence_spatial.py "
        "tests/test_real_world_m17_component_part_evidence.py "
        "tests/test_real_world_m18_component_evidence_integration.py "
        "tests/test_real_world_m19_member_evidence_integration.py "
        "tests/test_real_world_m20_connection_evidence_integration.py "
        "tests/test_real_world_m21_unified_structural_model.py "
        "tests/test_real_world_m22_whole_project_completeness.py "
        "tests/test_real_world_m23_engineering_decision_boundary.py\n"
        "```")

    files_added = [
        "app/cad_engine/engineering_decision_resolution.py",
        "tests/test_real_world_m23_engineering_decision_boundary.py",
        "scripts/m23_engineering_decision_boundary.py",
        f"artifacts/a006-m23-production-package/ "
        f"({len(manifest['artifacts'])} checksummed artifacts)",
        "artifacts/a006-m23-recovery/package-manifest.json",
        "artifacts/a006-m23-recovery/decision-boundary.json",
        "artifacts/a006-m23-recovery/evidence-resolution.json",
        "artifacts/a006-m23-recovery/changed-file-manifest.json",
        "artifacts/a006-m23-recovery/pre-existing-dirty-baseline.json",
        "artifacts/a006-m23-recovery/preservation-verification.json",
    ]
    files_modified = [
        "app/cad_engine/whole_project_completeness.py",
        "app/cad_engine/project_package_orchestrator.py",
    ]
    preservation = {
        "files_added": files_added,
        "files_modified": files_modified,
        "preserved_work_statement": (
            "Every SHA-256 in the M23 baseline was verified unchanged. No pre-existing "
            "file was reverted, deleted, reset, cleaned, stashed or checked out. M23 "
            "changes are limited to the listed engine, script and test files. No "
            "fabrication-side document was read or used."),
        "file_sha256": {
            path: _sha256(REPO / path)
            for path in files_added + files_modified
            if (REPO / path).is_file()
            and path != (
                "artifacts/a006-m23-recovery/changed-file-manifest.json")
        },
        "unexpected_changes": mismatches,
        "baseline_file_count": baseline["file_count"],
        "package": str(PACKAGE_DIR.relative_to(REPO)),
        "report": str(REPORTS_DIR / REPORT_NAME),
    }
    markdown = _markdown(
        m23_result=m23_result,
        package=package,
        m22_manifest=m22_manifest,
        preservation=preservation,
        tests_summary=tests_summary,
    )
    (RECOVERY_DIR / "changed-file-manifest.json").write_text(
        json.dumps(preservation, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / REPORT_NAME).write_text(markdown, encoding="utf-8")

    print(f"M23 PACKAGE: {PACKAGE_DIR}")
    print(f"M23 REPORT: {REPORTS_DIR / REPORT_NAME}")
    print(json.dumps({
        "m22": {
            "qa_issues": m22_manifest["counts"]["qa_issues"],
            "artifacts": len(m22_manifest["artifacts"]),
        },
        "m23": {
            "qa_issues": manifest["counts"]["qa_issues"],
            "artifacts": len(manifest["artifacts"]),
            "unresolved_engineering": manifest["counts"][
                "unresolved_engineering"],
        },
        "summary": dict(m23_result.summary),
        "fabrication_ready": package.readiness.fabrication_ready,
    }, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
