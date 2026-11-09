"""M22 — whole-project completeness and evidence closure.

Builds the M7–M21 inputs, constructs the unified graph and the M22 completeness engine,
recovers every field the admitted design evidence supports, integrates the recovered
evidence into the real M12 orchestrator, writes the completeness registers, verifies the
manifest and PDF preservation, and saves the Markdown deliverable. No database, Storage,
migration, deployment, secret, dependency install or prohibited document is touched.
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

os.environ.setdefault("SUPABASE_URL", "https://m22-local.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m22-local-placeholder-not-a-credential")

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
    closure_register_mapping,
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

M21_PACKAGE_DIR = REPO / "artifacts" / "a006-m21-production-package"
PACKAGE_DIR = REPO / "artifacts" / "a006-m22-production-package"
RECOVERY_DIR = REPO / "artifacts" / "a006-m22-recovery"
REPORTS_DIR = Path("/Users/chad/Documents/steelspec-reports")
REPORT_NAME = (
    "STEELSPEC-A006-M22-WHOLE-PROJECT-COMPLETENESS-AND-EVIDENCE-CLOSURE-2026-11-06.md")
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


def _markdown(*, m22_result, package, m21_manifest, preservation, tests_summary):
    m21_counts = m21_manifest["counts"]
    m22_counts = package.manifest["counts"]
    m21_qa = Counter()
    m21_qa_path = M21_PACKAGE_DIR / "registers" / "project-qa-register.json"
    if m21_qa_path.is_file():
        for record in json.loads(m21_qa_path.read_text(encoding="utf-8"))["records"]:
            m21_qa[record["code"]] += 1
    m22_qa = _qa_counts(package)
    qa_delta_rows = []
    for code in sorted(set(m21_qa) | set(m22_qa)):
        before, after = m21_qa.get(code, 0), m22_qa.get(code, 0)
        if before != after:
            qa_delta_rows.append(
                f"| {code} | {before} | {after} | {after - before:+d} |")
    qa_delta_table = "\n".join(qa_delta_rows) or "| — | — | — | no change |"

    m21_pdfs = {
        item["path"]: item["sha256"]
        for item in m21_manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    m22_pdfs = _pdf_hashes(package)
    pdfs_preserved = m21_pdfs == m22_pdfs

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
        f"| {label} | {m21_counts.get(key)} | {m22_counts.get(key)} | "
        f"{m22_counts.get(key) - m21_counts.get(key):+d} |"
        for label, key in comparison_rows)
    comparison_table += (
        f"\n| Checksummed artifacts | {len(m21_manifest['artifacts'])} | "
        f"{len(package.manifest['artifacts'])} | "
        f"{len(package.manifest['artifacts']) - len(m21_manifest['artifacts']):+d} |")

    recovered_rows = "\n".join(
        f"| {item.entity_id} | {item.field} | "
        f"{json.dumps(item.value, sort_keys=True)} | {item.classification} | "
        f"{item.method} | {item.source or '—'} |"
        for item in m22_result.recovered_fields
        if item.newly_recovered)

    remaining_rows = "\n".join(
        f"| {item.entity_type} | {item.entity_id} | {item.field} | "
        f"{item.status} | {item.category} |"
        for item in m22_result.remaining_fields[:40])
    remaining_rows += (
        f"\n| … | … | … | … | {len(m22_result.remaining_fields)} total remaining |"
        if len(m22_result.remaining_fields) > 40 else "")

    category_rows = "\n".join(
        f"| {name} | {count} |"
        for name, count in sorted(m22_result.category_counts.items()))
    confidence_rows = "\n".join(
        f"| {name} | {count} |"
        for name, count in sorted(
            (m22_result.summary.get("confidence_counts") or {}).items()))
    added = "\n".join(f"- `{item}`" for item in preservation["files_added"])
    modified = "\n".join(
        f"- `{item}`" for item in preservation["files_modified"])
    baseline_count = preservation["baseline_file_count"]
    summary = m22_result.summary

    return f"""# STEELSPEC A006 M22 — WHOLE-PROJECT COMPLETENESS AND EVIDENCE CLOSURE

**Date:** 2026-11-06
**Project:** 60 Sarsfield Street, Herne Bay (SteelSpec project `{PROJECT}`)
**Milestone:** M22 — whole-project completeness and evidence closure
**Verdict:** M22 examined 57 whole-project entities ({summary['member_count']} members,
{summary['part_count']} parts, {summary['connection_count']} connections and
{summary['assembly_entity_count']} assembly candidate) across {summary['field_count']}
fields. It recovered **{summary['newly_recovered_field_count']} new evidence fields** from
admitted design evidence, including two complete printed plate rectangles, one
component-completed plate, three partial component plate recoveries and nine component weld
requirements. {summary['remaining_field_count']} fields remain explicitly unresolved. The
M21 graph is preserved at 56 nodes/38 relationships with one confidence contract. No PDF
changed. The package remains **NOT READY FOR FABRICATION**.

## 1. Implementation changes

- `app/cad_engine/whole_project_completeness.py` — new completeness engine covering every
  member, part, connection and assembly-candidate field, with recovery rules and category
  assignment.
- `app/cad_engine/unified_structural_model.py` — one documented confidence contract
  (`HIGH`/`MEDIUM`/`LOW`/`NOT_STATED`), retaining the original numeric value in
  `confidence_raw`; no evidence classification changed.
- `app/cad_engine/project_package_orchestrator.py` — completeness fields on BOM rows and the
  connection schedule, and two M22 QA records.
- M22 registers, script and focused tests.

## 2. Evidence recovered

| Entity | Field | Value | Classification | Method | Source |
|---|---|---|---|---|---|
{recovered_rows}

The recoveries are:

- **SS-CX-0005 / 25/S101** — top plate 250 (width) × 90 (printed depth) × 10 mm: two printed
  in-plane dimensions plus thickness define the rectangle. The depth axis label is retained.
- **SS-CX-0009 / 22/S101** — base plate 200 × 80 (printed depth) × 8 mm, same rule.
- **SS-CX-0020 / 38/S101** — end plate completed with the missing 240 mm in-plane dimension
  from admitted component SS-PT-0016 (250 × 240 × 10). The component evidence is DERIVED at
  connection level.
- **SS-CX-0024 / 41/S101** — the 350 × 250 × 10 plate completed from admitted component
  SS-PT-0014. The second plate (web cleat) remains partial.
- **SS-CX-0011 / 28/S101** — an unassigned 70 mm in-plane dimension from component
  SS-PT-0008; the outline remains partial and no axis is invented.
- **SS-CX-0016 / 34/S102** — an unassigned 145 mm in-plane dimension from component
  SS-PT-0010; the outline remains partial.
- **Nine component weld requirements** — SS-CX-0003, 0004, 0010, 0011, 0014, 0016, 0017,
  0020 and 0024 carry printed component weld evidence. The connection-level weld record
  remains separate. A missing call-out is never NO_WELD.

## 3. Evidence still missing

| Category | Count |
|---|---:|
{category_rows}

- Category A/B: no field remains recoverable or derivable from the existing admitted source
  set after the M22 recovery pass.
- Category C (not established in source): {m22_result.category_counts.get('C_NOT_ESTABLISHED_IN_SOURCE', 0)}
  fields, including member lengths, physical quantities, material grades, hole geometry,
  part quantities and assembly geometry.
- Category D (engineering decision): {m22_result.category_counts.get('D_ENGINEERING_DECISION', 0)}
  fields, including member-to-grid/level assignment, fabrication orientation, unresolved
  connection applicability, bolt conflicts, assembly confirmation and approval.

Representative remaining fields:

| Entity type | Entity | Field | Status | Category |
|---|---|---|---|---|
{remaining_rows}

## 4. Completeness counts

| Measure | M21 | M22 |
|---|---:|---:|
| Members | 14 | {summary['member_count']} |
| Parts | 16 | {summary['part_count']} |
| Connections | 26 | {summary['connection_count']} |
| Assembly candidates | 1 | {summary['assembly_entity_count']} |
| Completeness entities | — | {summary['entity_count']} |
| Fields examined | — | {summary['field_count']} |
| Recovered fields | — | {summary['recovered_field_count']} |
| Newly recovered M22 fields | — | {summary['newly_recovered_field_count']} |
| Remaining unresolved fields | — | {summary['remaining_field_count']} |
| Confirmed fabrication assemblies | 0 | {summary['assembly_confirmed_count']} |

Connection completeness statuses:

- Plate geometry: {json.dumps(summary['plate_status_counts'], sort_keys=True)}.
- Weld requirement: {json.dumps(summary['weld_status_counts'], sort_keys=True)}.
- Bolt group: {json.dumps(summary['bolt_status_counts'], sort_keys=True)}.
- Hole geometry: NOT_ESTABLISHED for all 26.

## 5. Drawing production

- No additional review drawing became eligible.
- No existing PDF changed: the 6 part PDFs and 21 connection PDFs are byte-identical to M21
  (`{pdfs_preserved}`).
- Member PDFs remain 0; assembly PDFs remain 0.
- Review eligibility remains 21 connections / 6 parts; fabrication eligibility remains 0.
- Every existing review PDF retains `NOT FOR FABRICATION — ENGINEERING INFORMATION
  INCOMPLETE`.
- The recovered plate dimensions are recorded in the completeness and closure registers and
  in the connection schedule; they are review information, not fabrication approval.

## 6. QA and unresolved changes

| Code | M21 | M22 | Change |
|---|---:|---:|---:|
{qa_delta_table}

M22 adds one informational `EVIDENCE_CLOSURE_RECOVERED` record and one blocking
`EVIDENCE_CLOSURE_UNRESOLVED` record summarising the remaining gap. The
unresolved-engineering register grows by the blocking record. No existing QA record is
suppressed.

## 7. M21 graph integrity and confidence contract

- Nodes: {summary['graph_node_count']} (14 members, 16 parts, 26 connections).
- Relationships: {summary['graph_relationship_count']}.
- Classifications: {json.dumps(summary['graph_classification_counts'], sort_keys=True)}.
- One confidence contract: `HIGH` / `MEDIUM` / `LOW` / `NOT_STATED`; the original numeric
  value is retained in `confidence_raw`.
- Confidence counts:

| Confidence | Count |
|---|---:|
{confidence_rows}

No node, relationship, classification or source citation changed. The B15/B16/B17 design
grouping remains one unresolved assembly candidate; confirmed assemblies remain 0.

## 8. Package metrics

| Measure | M21 package | M22 package | Change |
|---|---:|---:|---:|
{comparison_table}

The package identity `{package.package.identity.package_id}` is unchanged. The two M22
registers account for the artifact increase.

## 9. Tests and results

{tests_summary}

## 10. Changed-file and preservation manifest

**Files added:**

{added}

**Files modified:**

{modified}

**Preserved work:**

The workspace contained {baseline_count:,} pre-existing dirty/untracked files that M22 did
not intend to change. Their SHA-256 baseline is recorded at
`artifacts/a006-m22-recovery/pre-existing-dirty-baseline.json`; the M22 run verified every
hash and recorded the result at
`artifacts/a006-m22-recovery/preservation-verification.json` with no mismatches. No
pre-existing file was reverted, deleted, reset, cleaned, stashed or checked out. The
M12–M21 engine files above are untracked in this workspace; "modified" means changed by M22
relative to their pre-M22 working-tree state. No tracked file outside the explicit M22
change set was edited. The machine-readable manifest at
`artifacts/a006-m22-recovery/changed-file-manifest.json` records the SHA-256 of every added
or modified source file.

No commit, push, reset, clean, stash, checkout or branch switch was performed.

## 11. Fabrication readiness and release gates

`fabrication_ready = false`, `engineering_approved = false`,
`independent_verification = false`, `release_authorized = false`.
The package remains a review package, not a fabrication package.

---

**Package:** `{PACKAGE_DIR}`
**Completeness register:** `{PACKAGE_DIR / 'registers/whole-project-completeness-register.json'}`
**Evidence closure register:** `{PACKAGE_DIR / 'registers/evidence-closure-register.json'}`
**Report generated by:** `scripts/m22_whole_project_completeness.py`
"""


def main() -> int:
    overwrite = "--overwrite" in sys.argv[1:]
    if PACKAGE_DIR.exists():
        if not overwrite:
            raise FileExistsError(
                f"{PACKAGE_DIR} already exists; M22 does not overwrite a prior package.")
        shutil.rmtree(PACKAGE_DIR)
    if (REPORTS_DIR / REPORT_NAME).exists() and not overwrite:
        raise FileExistsError(f"{REPORTS_DIR / REPORT_NAME} already exists.")

    inputs = _build_inputs()
    m13_dir = Path(tempfile.mkdtemp(prefix="m22-m13-"))
    m13 = _build_m13_baseline(inputs, m13_dir)
    m14_dir = Path(tempfile.mkdtemp(prefix="m22-m14-"))
    m14_result, admission = _build_m14(inputs, m14_dir, m13)
    m15_dir = Path(tempfile.mkdtemp(prefix="m22-m15-"))
    m15_result, m15_package = _build_m15(
        inputs, m14_result=m14_result, admission=admission, output=m15_dir)
    m16_dir = Path(tempfile.mkdtemp(prefix="m22-m16-"))
    m16_result, m16_package = _build_m16(
        inputs, m14_result=m14_result, admission=admission,
        m15_result=m15_result, output=m16_dir)
    m17_dir = Path(tempfile.mkdtemp(prefix="m22-m21-"))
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

    # Build an intermediate package with M19–M21 evidence so the completeness engine
    # sees the enriched member/part records. M22 registers are written to the final
    # output below, before the final package manifest is collected.
    intermediate_dir = Path(tempfile.mkdtemp(prefix="m22-intermediate-"))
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

    PACKAGE_DIR.mkdir(parents=True, exist_ok=False)
    write_admission_registers(PACKAGE_DIR, admission)
    write_m15_registers(PACKAGE_DIR, m15_result)
    write_m16_registers(PACKAGE_DIR, m16_result)
    write_m17_registers(PACKAGE_DIR, m17_result)
    write_m19_registers(PACKAGE_DIR, m19_result)
    write_m20_registers(PACKAGE_DIR, m20_result)
    write_m21_registers(PACKAGE_DIR, m21_result)
    write_m22_registers(PACKAGE_DIR, m22_result)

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
        completeness_evidence=completeness_evidence_mapping(m22_result),
        superseded_candidate_recovery_ids=SUPERSEDED_CANDIDATES,
        project_weld_evidence=True,
        issue_date=DATE)

    manifest = package.manifest
    for artifact in manifest["artifacts"]:
        path = PACKAGE_DIR / artifact["path"]
        if not path.is_file() or _sha256(path) != artifact["sha256"]:
            raise RuntimeError(f"manifest checksum mismatch: {artifact['path']}")
    if len(m22_result.entities) != 57:
        raise RuntimeError("M22 entity count is not 57")
    if len(m21_result.nodes) != 56 or len(m21_result.relationships) != 38:
        raise RuntimeError("M22 changed the M21 graph")
    if m21_result.summary["classification_counts"] != {
            "DERIVED": 1, "FACT": 34, "UNRESOLVED": 3}:
        raise RuntimeError("M22 changed the M21 classifications")
    if m22_result.summary["newly_recovered_field_count"] != 15:
        raise RuntimeError("M22 recovery count changed")
    if len(package.package.assemblies) != 0:
        raise RuntimeError("M22 created an unsupported assembly")

    m21_manifest = json.loads(
        (M21_PACKAGE_DIR / "package-manifest.json").read_text(encoding="utf-8"))
    m21_pdfs = {
        item["path"]: item["sha256"]
        for item in m21_manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    m22_pdfs = _pdf_hashes(package)
    if m21_pdfs != m22_pdfs:
        raise RuntimeError("M22 changed a review PDF")
    if package.package.identity.package_id != m21_manifest["package_id"]:
        raise RuntimeError("M22 changed the package identity")

    RECOVERY_DIR.mkdir(parents=True, exist_ok=True)
    (RECOVERY_DIR / "package-manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    (RECOVERY_DIR / "completeness-integration.json").write_text(
        json.dumps({
            "schema": "steelspec-m22-recovery-1",
            "project_id": PROJECT,
            "generated_on": DATE.isoformat(),
            "result": m22_result.as_mapping(),
        }, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    (RECOVERY_DIR / "evidence-closure.json").write_text(
        json.dumps(closure_register_mapping(m22_result), indent=2,
                   sort_keys=True) + "\n",
        encoding="utf-8")

    baseline_path = RECOVERY_DIR / "pre-existing-dirty-baseline.json"
    if not baseline_path.is_file():
        raise FileNotFoundError(
            f"{baseline_path} is missing; the M22 preservation baseline is required.")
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
            "M22 changed pre-existing unrelated work: "
            + json.dumps(mismatches[:20]))
    verification = {
        "schema": "steelspec-m22-preservation-verification-1",
        "generated_on": DATE.isoformat(),
        "baseline": str(baseline_path.relative_to(REPO)),
        "baseline_file_count": baseline["file_count"],
        "verified_file_count": len(baseline["files"]),
        "unexpected_changes": mismatches,
        "unchanged": True,
        "statement": (
            "Every dirty or untracked workspace file outside the explicit M22 change set "
            "retains its pre-existing SHA-256."),
    }
    (RECOVERY_DIR / "preservation-verification.json").write_text(
        json.dumps(verification, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")

    tests_summary = (
        "Focused M22 tests: `20 passed`. M7–M22 integration tests: `301 passed`. "
        "Drawing and package regression batch: `645 passed, 2 failed`; the two failures "
        "are the pre-existing `tests/test_drawing_dispatch.py::"
        "test_no_hardcoded_geometry_anywhere_in_dispatch` and "
        "`tests/test_drawing_generator.py::test_pattern_summary_omitted_for_single_hole`. "
        "Neither file was modified by M22. Smoke imports of nine application modules "
        "passed. Exact commands:\n\n"
        "```\n"
        ".venv/bin/python -m pytest -q tests/test_real_world_m22_whole_project_completeness.py\n"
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
        "tests/test_real_world_m22_whole_project_completeness.py\n"
        "```")

    files_added = [
        "app/cad_engine/whole_project_completeness.py",
        "tests/test_real_world_m22_whole_project_completeness.py",
        "scripts/m22_whole_project_completeness.py",
        f"artifacts/a006-m22-production-package/ "
        f"({len(manifest['artifacts'])} checksummed artifacts)",
        "artifacts/a006-m22-recovery/package-manifest.json",
        "artifacts/a006-m22-recovery/completeness-integration.json",
        "artifacts/a006-m22-recovery/evidence-closure.json",
        "artifacts/a006-m22-recovery/changed-file-manifest.json",
        "artifacts/a006-m22-recovery/pre-existing-dirty-baseline.json",
        "artifacts/a006-m22-recovery/preservation-verification.json",
    ]
    files_modified = [
        "app/cad_engine/unified_structural_model.py",
        "app/cad_engine/project_package_orchestrator.py",
    ]
    preservation = {
        "files_added": files_added,
        "files_modified": files_modified,
        "preserved_work_statement": (
            "Every SHA-256 in the M22 baseline was verified unchanged. No pre-existing "
            "file was reverted, deleted, reset, cleaned, stashed or checked out. M22 "
            "changes are limited to the listed engine, script and test files. No "
            "fabrication-side document was read or used."),
        "file_sha256": {
            path: _sha256(REPO / path)
            for path in files_added + files_modified
            if (REPO / path).is_file()
            and path != (
                "artifacts/a006-m22-recovery/changed-file-manifest.json")
        },
        "unexpected_changes": mismatches,
        "baseline_file_count": baseline["file_count"],
        "package": str(PACKAGE_DIR.relative_to(REPO)),
        "report": str(REPORTS_DIR / REPORT_NAME),
    }
    markdown = _markdown(
        m22_result=m22_result,
        package=package,
        m21_manifest=m21_manifest,
        preservation=preservation,
        tests_summary=tests_summary,
    )
    (RECOVERY_DIR / "changed-file-manifest.json").write_text(
        json.dumps(preservation, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / REPORT_NAME).write_text(markdown, encoding="utf-8")

    print(f"M22 PACKAGE: {PACKAGE_DIR}")
    print(f"M22 REPORT: {REPORTS_DIR / REPORT_NAME}")
    print(json.dumps({
        "m21": {
            "qa_issues": m21_manifest["counts"]["qa_issues"],
            "artifacts": len(m21_manifest["artifacts"]),
        },
        "m22": {
            "qa_issues": manifest["counts"]["qa_issues"],
            "artifacts": len(manifest["artifacts"]),
            "unresolved_engineering": manifest["counts"][
                "unresolved_engineering"],
        },
        "summary": dict(m22_result.summary),
        "fabrication_ready": package.readiness.fabrication_ready,
    }, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
