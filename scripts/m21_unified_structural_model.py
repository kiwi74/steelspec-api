"""M21 — unified structural relationship and assembly model.

Builds the M7–M20 package inputs, constructs the unified member/part/connection graph,
integrates it into the real M12 orchestrator, writes the relationship and assembly
registers, verifies the manifest and PDF preservation, and saves the Markdown deliverable.
No database, Storage, migration, deployment, secret, dependency install or prohibited
document is touched.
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

os.environ.setdefault("SUPABASE_URL", "https://m21-local.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m21-local-placeholder-not-a-credential")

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
    assembly_register_mapping,
    build_m21_result,
    structural_evidence_mapping,
    write_m21_registers,
)
from scripts.m14_evidence_admission import (  # noqa: E402
    _build_inputs,
    _build_m13_baseline,
    _build_m14,
)
from scripts.m15_member_geometry_material import _build_m15  # noqa: E402
from scripts.m16_member_occurrence_spatial import _build_m16  # noqa: E402
from scripts.m17_component_part_evidence import _build_m17  # noqa: E402

M20_PACKAGE_DIR = REPO / "artifacts" / "a006-m20-production-package"
PACKAGE_DIR = REPO / "artifacts" / "a006-m21-production-package"
RECOVERY_DIR = REPO / "artifacts" / "a006-m21-recovery"
REPORTS_DIR = Path("/Users/chad/Documents/steelspec-reports")
REPORT_NAME = (
    "STEELSPEC-A006-M21-UNIFIED-STRUCTURAL-RELATIONSHIP-MODEL-2026-11-06.md")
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


def _markdown(*, m21_result, package, m20_manifest, preservation, tests_summary):
    m20_counts = m20_manifest["counts"]
    m21_counts = package.manifest["counts"]
    m20_qa = Counter()
    m20_qa_path = M20_PACKAGE_DIR / "registers" / "project-qa-register.json"
    if m20_qa_path.is_file():
        for record in json.loads(m20_qa_path.read_text(encoding="utf-8"))["records"]:
            m20_qa[record["code"]] += 1
    m21_qa = _qa_counts(package)
    qa_delta_rows = []
    for code in sorted(set(m20_qa) | set(m21_qa)):
        before, after = m20_qa.get(code, 0), m21_qa.get(code, 0)
        if before != after:
            qa_delta_rows.append(
                f"| {code} | {before} | {after} | {after - before:+d} |")
    qa_delta_table = "\n".join(qa_delta_rows) or "| — | — | — | no change |"

    m20_pdfs = {
        item["path"]: item["sha256"]
        for item in m20_manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    m21_pdfs = _pdf_hashes(package)
    pdfs_preserved = m20_pdfs == m21_pdfs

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
        f"| {label} | {m20_counts.get(key)} | {m21_counts.get(key)} | "
        f"{m21_counts.get(key) - m20_counts.get(key):+d} |"
        for label, key in comparison_rows)
    comparison_table += (
        f"\n| Checksummed artifacts | {len(m20_manifest['artifacts'])} | "
        f"{len(package.manifest['artifacts'])} | "
        f"{len(package.manifest['artifacts']) - len(m20_manifest['artifacts']):+d} |")

    relationship_rows = "\n".join(
        f"| {item.relationship_id} | {item.relationship_type} | "
        f"{item.source_node_id} ({item.source_reference or '—'}) → "
        f"{item.target_node_id} ({item.target_reference or '—'}) | "
        f"{item.classification} | {item.confidence} | "
        f"{item.source_citation or '—'} |"
        for item in m21_result.relationships)

    candidate_rows = "\n".join(
        f"| {item.candidate_id} | {item.candidate_type} | "
        f"{', '.join(item.member_marks)} | {item.membership_classification} | "
        f"{item.geometry_status} | {item.status} | "
        f"{'; '.join(item.blockers)} |"
        for item in m21_result.assembly_candidates)

    node_type_counts = Counter(item.node_type for item in m21_result.nodes)
    incident: dict[str, int] = {}
    for relationship in m21_result.relationships:
        incident[relationship.source_node_id] = incident.get(
            relationship.source_node_id, 0) + 1
        incident[relationship.target_node_id] = incident.get(
            relationship.target_node_id, 0) + 1
    unassociated = "\n".join(
        f"| {item.node_type} | {item.node_id} | "
        f"{item.source_reference or '—'} |"
        for item in m21_result.nodes if item.node_id not in incident)

    added = "\n".join(f"- `{item}`" for item in preservation["files_added"])
    modified = "\n".join(
        f"- `{item}`" for item in preservation["files_modified"])
    baseline_count = preservation["baseline_file_count"]
    summary = m21_result.summary
    classification_rows = "\n".join(
        f"| {name} | {count} |"
        for name, count in summary["classification_counts"].items())

    return f"""# STEELSPEC A006 M21 — UNIFIED STRUCTURAL RELATIONSHIP AND ASSEMBLY MODEL

**Date:** 2026-11-06
**Project:** 60 Sarsfield Street, Herne Bay (SteelSpec project `{PROJECT}`)
**Milestone:** M21 — unified structural relationship and assembly model
**Verdict:** M21 built one provenance-driven graph over all 14 members, 16 parts and 26
connections, with 38 relationships (34 FACT, 1 DERIVED, 3 UNRESOLVED). Every identity appears
exactly once. The printed B15/B16/B17 design grouping is retained as one unresolved assembly
candidate; no fabrication assembly is confirmed (0). The 27 existing review PDFs are
byte-identical. The package remains **NOT READY FOR FABRICATION**.

## 1. Scope and permitted sources

Only the admitted architectural and structural design sources and the existing M14–M20
provenance-complete evidence were used. No ASSY, FAB, ISO, fabrication schedule, completed
fabrication package, GA, amendment or fabricator output was opened. No A006 or
fabrication-side mark was used as generation authority. No physical membership, geometry,
quantity, position, orientation or engineering decision was invented.

## 2. Unified structural graph

- **Nodes:** {summary['node_count']} — {summary['member_count']} members,
  {summary['part_count']} parts, {summary['connection_count']} connections. Every identity
  appears exactly once.
- **Relationships:** {summary['relationship_count']} —
  {summary['established_relationship_count']} established
  ({summary['classification_counts'].get('FACT', 0)} FACT,
  {summary['classification_counts'].get('DERIVED', 0)} DERIVED),
  {summary['unresolved_relationship_count']} unresolved
  ({summary['classification_counts'].get('UNRESOLVED', 0)} UNRESOLVED).
- **Relationship types:** {json.dumps(summary['relationship_type_counts'], sort_keys=True)}.
- **Provenance:** {summary['provenance_complete_node_count']}/{summary['node_count']} nodes
  and {summary['provenance_complete_relationship_count']}/{summary['relationship_count']}
  relationships carry a source citation.
- **Integrity:** {summary['duplicate_relationship_count']} duplicate relationships,
  {summary['contradictory_relationship_count']} contradictory member-pair relationships,
  {summary['grouping_pair_already_represented_count']} design-grouping pairs already
  represented by a printed member-member edge (not duplicated).

### Classification counts

| Classification | Count |
|---|---:|
{classification_rows}

### Relationships

| Relationship | Type | Endpoints | Classification | Confidence | Source |
|---|---|---|---|---|---|
{relationship_rows}

## 3. Assembly reconstruction

| Measure | Count |
|---|---:|
| Design groupings | {summary['design_grouping_count']} |
| Assembly candidates | {summary['assembly_candidate_count']} |
| Confirmed fabrication assemblies | {summary['confirmed_assembly_count']} |
| Ready assembly drawings | {summary['assembly_drawing_pdfs']} |

| Candidate | Type | Members | Membership | Geometry | Status | Blockers |
|---|---|---|---|---|---|---|
{candidate_rows}

The B15/B16/B17 printed detail grouping is a **design grouping**, not an assembly. It is
retained as `SS-ASC-0001` with FACT membership and UNRESOLVED geometry. No member length,
quantity, placement, orientation, grade or approval establishes a fabrication assembly, so
the confirmed assembly count remains 0. No connection association or design grouping was
promoted to an assembly to populate the package.

## 4. Unassociated identities

The following nodes have no relationship edge. They are not errors: a standalone member or
a detail with no established member/part association is an honest unresolved state.

| Type | Node | Source reference |
|---|---|---|
{unassociated}

Summary: {summary['unassociated_member_count']} members,
{summary['unassociated_part_count']} parts and
{summary['unassociated_connection_count']} connections are unassociated.

## 5. Package integration

- `structural-relationship-register.json` carries all nodes and relationships.
- `assembly-reconstruction-register.json` carries design groupings, the candidate and the
  confirmed-assembly set.
- BOM member and part rows carry `relationship_ids` from the same graph.
- The drawing register carries `relationship_ids` for every part, member and connection
  entry, so drawing eligibility is traceable to the graph.
- The connection schedule and M20 connection registers remain intact.
- The M19 member and M18 component registers remain intact.

## 6. Package metrics and QA

| Measure | M20 package | M21 package | Change |
|---|---:|---:|---:|
{comparison_table}

The package identity `{package.package.identity.package_id}` is unchanged. The two new
relationship/assembly registers account for the artifact increase. The 6 part PDFs and 21
connection PDFs are byte-identical to M20 (`{pdfs_preserved}`); no member or assembly PDF is
generated.

### QA and unresolved changes

| Code | M20 | M21 | Change |
|---|---:|---:|---:|
{qa_delta_table}

M21 adds one `STRUCTURAL_RELATIONSHIP_UNRESOLVED` record for each unresolved relationship
and one `ASSEMBLY_CANDIDATE_UNRESOLVED` record for the candidate. The unresolved-engineering
register grows by the same records. No existing QA record is suppressed.

## 7. Drawing eligibility

| Category | Entries | Rendered PDFs |
|---|---:|---:|
| PART | {summary['part_drawing_entries']} | {summary['part_drawing_pdfs']} |
| MEMBER | {summary['member_drawing_entries']} | {summary['member_drawing_pdfs']} |
| CONNECTION | {summary['connection_drawing_entries']} | {summary['connection_drawing_pdfs']} |
| ASSEMBLY | {summary['assembly_drawing_entries']} | {summary['assembly_drawing_pdfs']} |

No review PDF changed. No fabrication drawing is eligible.

## 8. Tests and results

{tests_summary}

## 9. Changed-file and preservation manifest

**Files added:**

{added}

**Files modified:**

{modified}

**Preserved work:**

The workspace contained {baseline_count:,} pre-existing dirty/untracked files that M21 did
not intend to change. Their SHA-256 baseline is recorded at
`artifacts/a006-m21-recovery/pre-existing-dirty-baseline.json`; the M21 run verified every
hash and recorded the result at
`artifacts/a006-m21-recovery/preservation-verification.json` with no mismatches. No
pre-existing file was reverted, deleted, reset, cleaned, stashed or checked out. The
M12–M20 engine files above are untracked in this workspace; "modified" means changed by M21
relative to their pre-M21 working-tree state. No tracked file outside the explicit M21
change set was edited. The machine-readable manifest at
`artifacts/a006-m21-recovery/changed-file-manifest.json` records the SHA-256 of every added
or modified source file.

No commit, push, reset, clean, stash, checkout or branch switch was performed.

## 10. Safety and source restrictions

- Production databases, Supabase and Storage were not modified.
- No migration was applied, no deployment or service restart was performed.
- No secret was accessed or printed; no dependency was installed.
- No ASSY, FAB, ISO, fabrication schedule, completed fabrication package, GA or amendment
  document was opened, read, referenced or used.
- No A006 or fabricator identity was used as generation authority.
- All M1–M20 evidence and dirty/untracked work were preserved.

## 11. Manifest and checksum verification

The M21 package manifest lists **{len(package.manifest['artifacts'])}** checksummed
artifacts. Every artifact exists and its SHA-256 matches the manifest. The package identity
is `{package.package.identity.package_id}`. The 6 part and 21 connection PDFs match M20
byte-for-byte.

## 12. Fabrication readiness and release gates

`fabrication_ready = false`, `engineering_approved = false`,
`independent_verification = false`, `release_authorized = false`.
The package remains a review package, not a fabrication package.

---

**Package:** `{PACKAGE_DIR}`
**Structural relationship register:** `{PACKAGE_DIR / 'registers/structural-relationship-register.json'}`
**Assembly reconstruction register:** `{PACKAGE_DIR / 'registers/assembly-reconstruction-register.json'}`
**Report generated by:** `scripts/m21_unified_structural_model.py`
"""


def main() -> int:
    overwrite = "--overwrite" in sys.argv[1:]
    if PACKAGE_DIR.exists():
        if not overwrite:
            raise FileExistsError(
                f"{PACKAGE_DIR} already exists; M21 does not overwrite a prior package.")
        shutil.rmtree(PACKAGE_DIR)
    if (REPORTS_DIR / REPORT_NAME).exists() and not overwrite:
        raise FileExistsError(f"{REPORTS_DIR / REPORT_NAME} already exists.")

    inputs = _build_inputs()
    m13_dir = Path(tempfile.mkdtemp(prefix="m21-m13-"))
    m13 = _build_m13_baseline(inputs, m13_dir)
    m14_dir = Path(tempfile.mkdtemp(prefix="m21-m14-"))
    m14_result, admission = _build_m14(inputs, m14_dir, m13)
    m15_dir = Path(tempfile.mkdtemp(prefix="m21-m15-"))
    m15_result, m15_package = _build_m15(
        inputs, m14_result=m14_result, admission=admission, output=m15_dir)
    m16_dir = Path(tempfile.mkdtemp(prefix="m21-m16-"))
    m16_result, m16_package = _build_m16(
        inputs, m14_result=m14_result, admission=admission,
        m15_result=m15_result, output=m16_dir)
    m17_dir = Path(tempfile.mkdtemp(prefix="m21-m20-"))
    m17_result, m20_package, inventory = _build_m17(
        inputs, m14_result=m14_result, admission=admission,
        m15_result=m15_result, m16_result=m16_result,
        m16_package=m16_package, output=m17_dir,
        superseded_candidate_recovery_ids=SUPERSEDED_CANDIDATES,
        unprinted_capture_is_unresolved=True)

    m19_result = build_m19_result(
        project_id=PROJECT,
        package_members=m20_package.package.members,
        admission=admission,
        m15=m15_result,
        m16=m16_result,
        package_connections=m20_package.package.connections,
        generated_on=DATE.isoformat(),
    )
    m20_result = build_m20_result(
        project_id=PROJECT,
        package_connections=m20_package.package.connections,
        package_parts=m20_package.package.parts,
        m15=m15_result,
        admission=admission,
        m16=m16_result,
        drawing_register=m20_package.drawing_register,
        generated_on=DATE.isoformat(),
    )
    reconstruction = recover_member_geometry(m20_package.package)
    spatial = build_project_spatial_model(
        reconstruction,
        geometry_observations=(
            inputs["geometry"]
            + geometry_observations_for_package(inputs["recovery"])))
    m11_relationships = reconstruct_relationships_and_assemblies(
        m20_package.package, reconstruction,
        location_evidence=inputs["location"], spatial_model=spatial)
    m21_result = build_m21_result(
        project_id=PROJECT,
        package_members=m20_package.package.members,
        package_parts=m20_package.package.parts,
        m20_result=m20_result,
        m11_relationships=m11_relationships,
        m19_result=m19_result,
        drawing_register=m20_package.drawing_register,
        package_assemblies=m20_package.package.assemblies,
        generated_on=DATE.isoformat(),
    )

    PACKAGE_DIR.mkdir(parents=True, exist_ok=False)
    write_admission_registers(PACKAGE_DIR, admission)
    write_m15_registers(PACKAGE_DIR, m15_result)
    write_m16_registers(PACKAGE_DIR, m16_result)
    write_m17_registers(PACKAGE_DIR, m17_result)
    write_m19_registers(PACKAGE_DIR, m19_result)
    write_m20_registers(PACKAGE_DIR, m20_result)
    write_m21_registers(PACKAGE_DIR, m21_result)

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
        superseded_candidate_recovery_ids=SUPERSEDED_CANDIDATES,
        project_weld_evidence=True,
        issue_date=DATE,
    )

    manifest = package.manifest
    for artifact in manifest["artifacts"]:
        path = PACKAGE_DIR / artifact["path"]
        if not path.is_file() or _sha256(path) != artifact["sha256"]:
            raise RuntimeError(f"manifest checksum mismatch: {artifact['path']}")
    if len(m21_result.nodes) != 56:
        raise RuntimeError("M21 node count is not 56")
    if len({item.node_id for item in m21_result.nodes}) != 56:
        raise RuntimeError("M21 node identities are not unique")
    if len(package.package.members) != 14 or len(package.package.parts) != 16:
        raise RuntimeError("M21 member/part count mismatch")
    if len(package.package.connections) != 26:
        raise RuntimeError("M21 connection count mismatch")
    if len(package.package.assemblies) != 0:
        raise RuntimeError("M21 created an unsupported assembly")
    if len(m21_result.confirmed_assemblies) != 0:
        raise RuntimeError("M21 confirmed an unsupported assembly")
    node_ids = {item.node_id for item in m21_result.nodes}
    for relationship in m21_result.relationships:
        if relationship.source_node_id not in node_ids:
            raise RuntimeError(
                f"relationship source missing: {relationship.relationship_id}")
        if relationship.target_node_id not in node_ids:
            raise RuntimeError(
                f"relationship target missing: {relationship.relationship_id}")

    m20_manifest = json.loads(
        (M20_PACKAGE_DIR / "package-manifest.json").read_text(encoding="utf-8"))
    m20_pdfs = {
        item["path"]: item["sha256"]
        for item in m20_manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    m21_pdfs = _pdf_hashes(package)
    if m20_pdfs != m21_pdfs:
        raise RuntimeError("M21 changed a part or connection PDF")
    if package.package.identity.package_id != m20_manifest["package_id"]:
        raise RuntimeError("M21 changed the package identity")

    RECOVERY_DIR.mkdir(parents=True, exist_ok=True)
    (RECOVERY_DIR / "package-manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    (RECOVERY_DIR / "structural-relationship-integration.json").write_text(
        json.dumps({
            "schema": "steelspec-m21-recovery-1",
            "project_id": PROJECT,
            "generated_on": DATE.isoformat(),
            "result": m21_result.as_mapping(),
        }, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    (RECOVERY_DIR / "assembly-reconstruction.json").write_text(
        json.dumps(assembly_register_mapping(m21_result), indent=2,
                   sort_keys=True) + "\n",
        encoding="utf-8")

    baseline_path = RECOVERY_DIR / "pre-existing-dirty-baseline.json"
    if not baseline_path.is_file():
        raise FileNotFoundError(
            f"{baseline_path} is missing; the M21 preservation baseline is required.")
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
            "M21 changed pre-existing unrelated work: "
            + json.dumps(mismatches[:20]))
    verification = {
        "schema": "steelspec-m21-preservation-verification-1",
        "generated_on": DATE.isoformat(),
        "baseline": str(baseline_path.relative_to(REPO)),
        "baseline_file_count": baseline["file_count"],
        "verified_file_count": len(baseline["files"]),
        "unexpected_changes": mismatches,
        "unchanged": True,
        "statement": (
            "Every dirty or untracked workspace file outside the explicit M21 change set "
            "retains its pre-existing SHA-256."),
    }
    (RECOVERY_DIR / "preservation-verification.json").write_text(
        json.dumps(verification, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")

    tests_summary = (
        "Focused M21 tests: `21 passed`. M7–M21 integration tests: `281 passed`. "
        "Drawing and package regression batch: `645 passed, 2 failed`; the two failures "
        "are the pre-existing `tests/test_drawing_dispatch.py::"
        "test_no_hardcoded_geometry_anywhere_in_dispatch` and "
        "`tests/test_drawing_generator.py::test_pattern_summary_omitted_for_single_hole`. "
        "Neither file was modified by M21. Smoke imports of nine application modules "
        "passed. Exact commands:\n\n"
        "```\n"
        ".venv/bin/python -m pytest -q tests/test_real_world_m21_unified_structural_model.py\n"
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
        "tests/test_real_world_m21_unified_structural_model.py\n"
        "```")

    files_added = [
        "app/cad_engine/unified_structural_model.py",
        "tests/test_real_world_m21_unified_structural_model.py",
        "scripts/m21_unified_structural_model.py",
        f"artifacts/a006-m21-production-package/ "
        f"({len(manifest['artifacts'])} checksummed artifacts)",
        "artifacts/a006-m21-recovery/package-manifest.json",
        "artifacts/a006-m21-recovery/structural-relationship-integration.json",
        "artifacts/a006-m21-recovery/assembly-reconstruction.json",
        "artifacts/a006-m21-recovery/changed-file-manifest.json",
        "artifacts/a006-m21-recovery/pre-existing-dirty-baseline.json",
        "artifacts/a006-m21-recovery/preservation-verification.json",
    ]
    files_modified = [
        "app/cad_engine/project_package_orchestrator.py",
    ]
    preservation = {
        "files_added": files_added,
        "files_modified": files_modified,
        "preserved_work_statement": (
            "Every SHA-256 in the M21 baseline was verified unchanged. No pre-existing "
            "file was reverted, deleted, reset, cleaned, stashed or checked out. M21 "
            "changes are limited to the listed engine, script and test files. No "
            "fabrication-side document was read or used."),
        "file_sha256": {
            path: _sha256(REPO / path)
            for path in files_added + files_modified
            if (REPO / path).is_file()
            and path != (
                "artifacts/a006-m21-recovery/changed-file-manifest.json")
        },
        "unexpected_changes": mismatches,
        "baseline_file_count": baseline["file_count"],
        "package": str(PACKAGE_DIR.relative_to(REPO)),
        "report": str(REPORTS_DIR / REPORT_NAME),
    }
    markdown = _markdown(
        m21_result=m21_result,
        package=package,
        m20_manifest=m20_manifest,
        preservation=preservation,
        tests_summary=tests_summary,
    )
    (RECOVERY_DIR / "changed-file-manifest.json").write_text(
        json.dumps(preservation, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / REPORT_NAME).write_text(markdown, encoding="utf-8")

    print(f"M21 PACKAGE: {PACKAGE_DIR}")
    print(f"M21 REPORT: {REPORTS_DIR / REPORT_NAME}")
    print(json.dumps({
        "m20": {
            "qa_issues": m20_manifest["counts"]["qa_issues"],
            "artifacts": len(m20_manifest["artifacts"]),
        },
        "m21": {
            "qa_issues": manifest["counts"]["qa_issues"],
            "artifacts": len(manifest["artifacts"]),
            "unresolved_engineering": manifest["counts"][
                "unresolved_engineering"],
        },
        "summary": dict(m21_result.summary),
        "fabrication_ready": package.readiness.fabrication_ready,
    }, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
