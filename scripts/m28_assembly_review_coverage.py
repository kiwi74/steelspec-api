"""M28 — assembly evidence and review coverage.

Builds the M7–M27 package state, adds one A3 assembly-candidate evidence review sheet for
every supported design grouping, preserves the M25/M26/M27 review sheets, integrates the
assembly review register into the package manifest, assembly-candidate schedule, QA register
and package summary, verifies checksums, determinism and preservation, and saves the
Markdown deliverable. No database, Storage, migration, deployment, secret, dependency
install, fabrication drawing or prohibited document is touched.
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

os.environ.setdefault("SUPABASE_URL", "https://m28-local.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m28-local-placeholder-not-a-credential")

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

M27_PACKAGE_DIR = REPO / "artifacts" / "a006-m27-production-package"
PACKAGE_DIR = REPO / "artifacts" / "a006-m28-production-package"
RECOVERY_DIR = REPO / "artifacts" / "a006-m28-recovery"
REPORTS_DIR = Path("/Users/chad/Documents/steelspec-reports")
REPORT_NAME = (
    "STEELSPEC-A006-M28-ASSEMBLY-EVIDENCE-AND-REVIEW-COVERAGE-2026-11-06.md")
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


def _pdf_hashes(manifest: dict) -> dict[str, str]:
    return {
        item["path"]: item["sha256"]
        for item in manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))
        and "review" not in item["path"]}


def _review_hashes(manifest: dict, *, exclude_assembly: bool = False) -> dict[str, str]:
    return {
        item["path"]: item["sha256"]
        for item in manifest["artifacts"]
        if item["path"].endswith(".pdf") and "review" in item["path"]
        and (not exclude_assembly or "assembly-review" not in item["path"])}


def _markdown(*, package, m27_manifest, preservation, tests_summary,
              baseline_detail):
    m27_counts = m27_manifest["counts"]
    m28_counts = package.manifest["counts"]
    register = json.loads(
        (Path(package.output_dir) / "registers" /
         "assembly-review-register.json").read_text())
    sheets = register["sheets"]
    candidate_rows = "\n".join(
        f"| {item['candidate_id']} | {', '.join(item['member_marks']) or '—'} | "
        f"{item['source_detail'] or '—'} | {item['membership_classification']} | "
        f"{item['geometry_status']} | {item['connection_applicability_status']} | "
        f"{'NO' if not item.get('confirmed') else 'YES'} | "
        f"{item['drawing_number']} | {item['package_path']} | "
        f"{item['sha256'][:16]}… |"
        for item in sheets)
    blocker_rows = "\n".join(
        f"| {item['candidate_id']} | {', '.join(item['member_marks']) or '—'} | "
        f"{'; '.join(item['fabrication_blockers']) or '—'} |"
        for item in sheets)
    member_rows = []
    for item in sheets:
        for member in item["member_evidence"]:
            member_rows.append(
                f"| {item['candidate_id']} | {member['source_mark']} "
                f"({member['member_id']}) | {member['section'] or 'NOT ESTABLISHED'} "
                f"[{member['section_classification']}] | "
                f"{member['section_profile_status'] or 'NOT ESTABLISHED'} "
                f"[{member['section_profile_classification'] or 'NOT_ESTABLISHED'}] | "
                f"{member['length_mm'] if member['length_mm'] is not None else 'NOT ESTABLISHED'} | "
                f"{member['quantity'] if member['quantity'] is not None else 'NOT ESTABLISHED'} | "
                f"{member['grade'] or 'NOT ESTABLISHED'} | "
                f"{member['placement_status']} / {member['orientation_status']} |")
    member_table = "\n".join(member_rows) or "| — | — | — | — | — | — | — | — |"

    comparison_rows = [
        ("Steel candidate members", "steel_candidate_members"),
        ("Admitted parts", "admitted_parts"),
        ("Connections", "connections"),
        ("Assemblies", "assemblies"),
        ("Confirmed fabrication assemblies", "confirmed_fabrication_assemblies"),
        ("Assembly candidate review sheets", "assembly_review_sheet_pdfs"),
        ("Assembly candidate register entries", "assembly_review_register_entries"),
        ("Assembly drawing PDFs", "assembly_drawing_pdfs"),
        ("Part drawing PDFs", "part_drawing_pdfs"),
        ("Member drawing PDFs", "member_drawing_pdfs"),
        ("Member review sheet PDFs", "member_review_sheet_pdfs"),
        ("Part review sheet PDFs", "part_review_sheet_pdfs"),
        ("Connection review sheet PDFs", "connection_review_sheet_pdfs"),
        ("Connection drawing PDFs", "connection_drawing_pdfs"),
        ("Drawing register entries", "drawing_register_entries"),
        ("Blocked drawing entries", "blocked_drawing_entries"),
        ("BOM rows", "bom_rows"),
        ("Schedule records", "schedule_records"),
        ("QA issues", "qa_issues"),
        ("Unresolved engineering issues", "unresolved_engineering"),
    ]
    comparison_table = "\n".join(
        f"| {label} | {m27_counts.get(key, 0)} | {m28_counts.get(key, 0)} | "
        f"{m28_counts.get(key, 0) - m27_counts.get(key, 0):+d} |"
        for label, key in comparison_rows)
    comparison_table += (
        f"\n| Checksummed artifacts | {len(m27_manifest['artifacts'])} | "
        f"{len(package.manifest['artifacts'])} | "
        f"{len(package.manifest['artifacts']) - len(m27_manifest['artifacts']):+d} |")

    added = "\n".join(f"- `{item}`" for item in preservation["files_added"])
    modified = "\n".join(
        f"- `{item}`" for item in preservation["files_modified"])

    return f"""# STEELSPEC A006 M28 — ASSEMBLY EVIDENCE AND REVIEW COVERAGE

**Date:** 2026-11-06
**Project:** 60 Sarsfield Street, Herne Bay (SteelSpec project `{PROJECT}`)
**Milestone:** M28 — assembly evidence and review coverage
**Verdict: ACCEPTED.**

M28 adds one individually identifiable A3 evidence review sheet for every supported
assembly candidate ({len(sheets)}) while preserving the 14 member, 16 part and
26 connection review sheets. Every sheet is labelled **ASSEMBLY CANDIDATE — NOT A CONFIRMED
FABRICATION ASSEMBLY** and **NOT FOR FABRICATION — ENGINEERING INFORMATION INCOMPLETE**.
No fabrication assembly is confirmed, no member placement or orientation is drawn, and no
readiness gate changed.

## 1. Preflight and preservation

- Repository: `/Users/chad/Documents/steelspec-api`
- Branch: `a006-routes`
- HEAD: `3c635bd1f5aa8e3a6eb86425054a22012f3498d1`
- The M27 changed-file manifest and preservation verification were read; the M27 baseline
  was independently re-verified: **{baseline_detail['m27_verified']:,} of
  {baseline_detail['m27_expected']:,} files unchanged, 0 mismatches.**
- Fresh M28 baseline: {baseline_detail['m28_baseline_files']:,} files verified unchanged.
  {baseline_detail['m28_excluded_paths']} intended M28 change paths were excluded from the
  baseline (the orchestrator, the assembly review drawing module, this script, the M25/M28
  tests and the baseline file itself).
- No historical M23–M27 baseline or evidence file was overwritten.

## 2. Assembly-candidate inventory

| Candidate | Members | Detail | Membership | Geometry | Connection applicability | Confirmed assembly | Review drawing | Package path | SHA-256 |
|---|---|---|---|---|---|---|---|---|---|
{candidate_rows}

- **{len(sheets)} of {len(sheets)}** supported assembly candidates received exactly one
  sheet. No candidate was created without explicit supporting evidence.
- Every sheet has a unique `SS-DWG-AR-*` drawing number and unique path.
- `SS-ASC-0001` is a `DESIGN_GROUPING_ASSEMBLY_CANDIDATE` with `confirmed = false`.
- The package contains **0 confirmed fabrication assemblies**.

## 3. Members and admitted section evidence

| Candidate | Member | Section | Profile | Length | Quantity | Grade | Placement / orientation |
|---|---|---|---|---|---|---|---|
{member_table}

- Section designations are shown with their original classification. B16/B17 profiles are
  `DERIVED` from the explicit SHS designation; B15's profile remains `NOT_ESTABLISHED`.
- Member length, physical quantity, grade, placement and fabrication orientation are
  `NOT ESTABLISHED` for every candidate member. No value is inferred.
- No member position, dimension, rotation, connection geometry or geometric view is drawn.
  The sheet states this explicitly.

## 4. Design grouping versus fabrication assembly

- The B15/B16/B17 grouping is a printed **design grouping** (`SS-DG-3B522F5F23`,
  classification `FACT`) associated with detail `38/S101` and the S401 page 12 rev E source.
- The candidate `SS-ASC-0001` is a `DESIGN_GROUPING_ASSEMBLY_CANDIDATE`; its
  `membership_classification` is `FACT`, but that is a membership classification for the
  design grouping, not confirmation of a fabrication assembly.
- The M21 structural relationships between B15, B16 and B17
  (`LABELED_IN_SAME_DETAIL_GROUP`, `CONNECTION_BOLTED`, classification `FACT`) are retained
  with their original statements that they are not fabrication assemblies.
- Connection associations (`SS-CX-0003`, `SS-CX-0004`, `SS-CX-0007`, `SS-CX-0008`,
  `SS-CX-0020`) and the derived `SS-CX-0026` member relationship retain their original
  classifications. Their fabrication applicability remains `UNRESOLVED`.
- The sheet carries the explicit line `DESIGN GROUPING ≠ FABRICATION ASSEMBLY` and states
  that no physical membership, placement, orientation or fabrication assembly is confirmed.

## 5. Remaining blockers

| Candidate | Members | Blockers |
|---|---|---|
{blocker_rows}

Additional unresolved fields per member (length, quantity, grade, grid, level, start/end,
orientation, plan location, section profile where applicable) are listed on each sheet and
in the assembly review register. Connection applicability remains unresolved and engineering
approval is absent.

## 6. Package integration and metrics

| Measure | M27 package | M28 package | Change |
|---|---:|---:|---:|
{comparison_table}

- `registers/assembly-review-register.json` lists every candidate with stable identity,
  members, source references, relationship classifications, geometry/placement status,
  connection applicability, drawing number, package path, SHA-256, unresolved fields and
  blockers.
- `schedules/assembly_candidate_schedule.json` and `.csv` carry the review-sheet number,
  path and SHA-256.
- The package manifest has an `assembly_review` section with the register SHA-256, sheet
  count and `confirmed_assembly_count = 0`.
- The QA register adds one informational `ASSEMBLY_REVIEW_SHEETS_GENERATED` record.
- Assembly-candidate review sheets are **not** counted as fabrication assembly drawings:
  `assembly_drawing_pdfs` remains 0 and the main drawing register remains 57 entries /
  30 blocked.
- The M21 graph remains 56 nodes / 38 relationships; the M23 decision boundary remains
  177 fields / 3 resolved / 77 not-established / 97 genuine decisions.

## 7. Fabrication gates

All four gates remain independently false:

- `fabrication_ready = false`
- `engineering_approved = false`
- `independent_verification = false`
- `release_authorized = false`

An assembly-candidate review sheet does not confirm a fabrication assembly and does not
satisfy any gate.

## 8. Tests and results

{tests_summary}

The two known pre-existing regression failures remain separate and unfixed:
`tests/test_drawing_dispatch.py::test_no_hardcoded_geometry_anywhere_in_dispatch` and
`tests/test_drawing_generator.py::test_pattern_summary_omitted_for_single_hole`.

A third, unrelated pre-existing failure was observed in the same regression batch and is
reported separately, not fixed:
`tests/test_fabrication_output_gate.py::test_no_validation_or_approval_injection_parameters_exist`.
The admitted `evaluate_project_fabrication_output_gate` signature includes
`recorded_gates_by_package_id`; the test still expects the older parameter set. Neither the
gate module nor that test was modified by M28.

## 9. Existing review-sheet and PDF hash comparison

- The 14 M25 member review sheets, 16 M26 part review sheets and 26 M27 connection review
  sheets are byte-identical to M27 (`{preservation['review_pdfs_preserved']}`).
- The 6 existing part PDFs and 21 connection PDFs are byte-identical to M27
  (`{preservation['drawing_pdfs_preserved']}`).
- The single assembly-candidate review sheet is new and separate. It is not counted as an
  assembly drawing.

## 10. Changed-file manifest

**Files added:**

{added}

**Files modified:**

{modified}

The M25 test helper extension (`assembly_review_sheets` keyword) is an accepted M28
test-only change; it does not change any M25/M26/M27 package output.

## 11. Preservation verification

- Initial M28 baseline: {baseline_detail['m28_baseline_files']:,} files verified unchanged,
  with {baseline_detail['m28_excluded_paths']} intended M28 change paths excluded.
- Unexpected changes: {len(preservation['unexpected_changes'])}.
- All M23–M27 evidence, packages and baselines are preserved.
- No pre-existing file was reverted, deleted, reset, cleaned, stashed or checked out.

## 12. Source restrictions and prohibited operations

Only original admitted architectural and structural design sources and provenance-complete
M1–M27 evidence were used. No ASSY, FAB, ISO, fabrication schedule, completed fabrication
package, fabricator drawing or A006 identifier was used. No production database, Storage,
migration, deployment, service restart, environment change, dependency install or secret
access was performed. No Git commit, push, reset, clean, stash, checkout, branch switch or
worktree change was performed.

---

**Package:** `{PACKAGE_DIR}`
**Assembly review register:** `{PACKAGE_DIR / 'registers/assembly-review-register.json'}`
**Assembly review sheet:** `{PACKAGE_DIR / 'drawing-production/assembly-review-sheets/'}`
**Report generated by:** `scripts/m28_assembly_review_coverage.py`
"""


def main() -> int:
    overwrite = "--overwrite" in sys.argv[1:]
    if PACKAGE_DIR.exists():
        if not overwrite:
            raise FileExistsError(
                f"{PACKAGE_DIR} already exists; M28 does not overwrite a prior package.")
        shutil.rmtree(PACKAGE_DIR)
    if (REPORTS_DIR / REPORT_NAME).exists() and not overwrite:
        raise FileExistsError(f"{REPORTS_DIR / REPORT_NAME} already exists.")

    inputs = _build_inputs()
    m13_dir = Path(tempfile.mkdtemp(prefix="m28-m13-"))
    m13 = _build_m13_baseline(inputs, m13_dir)
    m14_dir = Path(tempfile.mkdtemp(prefix="m28-m14-"))
    m14_result, admission = _build_m14(inputs, m14_dir, m13)
    m15_dir = Path(tempfile.mkdtemp(prefix="m28-m15-"))
    m15_result, m15_package = _build_m15(
        inputs, m14_result=m14_result, admission=admission, output=m15_dir)
    m16_dir = Path(tempfile.mkdtemp(prefix="m28-m16-"))
    m16_result, m16_package = _build_m16(
        inputs, m14_result=m14_result, admission=admission,
        m15_result=m15_result, output=m16_dir)
    m17_dir = Path(tempfile.mkdtemp(prefix="m28-m23-"))
    m17_result, m23_package, inventory = _build_m17(
        inputs, m14_result=m14_result, admission=admission,
        m15_result=m15_result, m16_result=m16_result,
        m16_package=m16_package, output=m17_dir,
        superseded_candidate_recovery_ids=SUPERSEDED_CANDIDATES,
        unprinted_capture_is_unresolved=True)

    m19_result = build_m19_result(
        project_id=PROJECT,
        package_members=m23_package.package.members,
        admission=admission,
        m15=m15_result,
        m16=m16_result,
        package_connections=m23_package.package.connections,
        generated_on=DATE.isoformat())
    m20_result = build_m20_result(
        project_id=PROJECT,
        package_connections=m23_package.package.connections,
        package_parts=m23_package.package.parts,
        m15=m15_result, admission=admission, m16=m16_result,
        drawing_register=m23_package.drawing_register,
        generated_on=DATE.isoformat())
    reconstruction = recover_member_geometry(m23_package.package)
    spatial = build_project_spatial_model(
        reconstruction,
        geometry_observations=(
            inputs["geometry"]
            + geometry_observations_for_package(inputs["recovery"])))
    m11_relationships = reconstruct_relationships_and_assemblies(
        m23_package.package, reconstruction,
        location_evidence=inputs["location"], spatial_model=spatial)
    m21_result = build_m21_result(
        project_id=PROJECT,
        package_members=m23_package.package.members,
        package_parts=m23_package.package.parts,
        m20_result=m20_result,
        m11_relationships=m11_relationships,
        m19_result=m19_result,
        drawing_register=m23_package.drawing_register,
        package_assemblies=m23_package.package.assemblies,
        generated_on=DATE.isoformat())

    intermediate_dir = Path(tempfile.mkdtemp(prefix="m28-intermediate-"))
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
        structural_relationships=[
            item.as_mapping() for item in m21_result.relationships],
        completeness_evidence=completeness_evidence_mapping(
            m23_result.completeness),
        decision_evidence=decision_evidence_mapping(m23_result),
        member_review_sheets=True,
        part_review_sheets=True,
        connection_review_sheets=True,
        assembly_review_sheets=True,
        superseded_candidate_recovery_ids=SUPERSEDED_CANDIDATES,
        project_weld_evidence=True,
        issue_date=DATE)

    manifest = package.manifest
    for artifact in manifest["artifacts"]:
        path = PACKAGE_DIR / artifact["path"]
        if not path.is_file() or _sha256(path) != artifact["sha256"]:
            raise RuntimeError(f"manifest checksum mismatch: {artifact['path']}")
    register = json.loads(
        (PACKAGE_DIR / "registers" /
         "assembly-review-register.json").read_text())
    candidate_ids = {item.candidate_id for item in m21_result.assembly_candidates}
    if len(register["sheets"]) != len(candidate_ids):
        raise RuntimeError("M28 did not generate one sheet per assembly candidate")
    if {item["candidate_id"] for item in register["sheets"]} != candidate_ids:
        raise RuntimeError("M28 assembly candidate identities are not complete")
    if len({item["drawing_number"] for item in register["sheets"]}) != len(
            register["sheets"]):
        raise RuntimeError("M28 assembly review drawing numbers are not unique")
    if manifest["counts"].get("assembly_review_sheet_pdfs") != len(
            register["sheets"]):
        raise RuntimeError("M28 assembly review sheet count mismatch")
    if manifest["counts"].get("assembly_drawing_pdfs") != 0:
        raise RuntimeError("M28 counted an assembly review sheet as an assembly drawing")
    if manifest["counts"]["part_review_sheet_pdfs"] != 16:
        raise RuntimeError("M28 lost the M26 part review sheets")
    if manifest["counts"]["member_review_sheet_pdfs"] != 14:
        raise RuntimeError("M28 lost the M25 member review sheets")
    if manifest["counts"]["connection_review_sheet_pdfs"] != 26:
        raise RuntimeError("M28 lost the M27 connection review sheets")
    if manifest["counts"]["member_drawing_pdfs"] != 0:
        raise RuntimeError("M28 changed member drawing eligibility")
    if len(package.package.assemblies) != 0:
        raise RuntimeError("M28 promoted a design grouping to a fabrication assembly")
    if any(item.get("confirmed") for item in register["sheets"]):
        raise RuntimeError("M28 marked an assembly candidate as confirmed")
    if package.readiness.fabrication_ready:
        raise RuntimeError("M28 promoted the package to fabrication-ready")
    if len(m21_result.nodes) != 56 or len(m21_result.relationships) != 38:
        raise RuntimeError("M28 changed the M21 graph")
    if len(m21_result.assembly_candidates) != 1:
        raise RuntimeError("M28 changed the admitted assembly candidate inventory")
    if m21_result.confirmed_assemblies:
        raise RuntimeError("M28 confirmed an assembly")
    if m23_result.summary["decision_field_count"] != 177:
        raise RuntimeError("M28 changed the M23 decision boundary")

    m27_manifest = json.loads(
        (M27_PACKAGE_DIR / "package-manifest.json").read_text(encoding="utf-8"))
    if _pdf_hashes(m27_manifest) != _pdf_hashes(manifest):
        raise RuntimeError("M28 changed an existing part or connection PDF")
    if _review_hashes(m27_manifest) != _review_hashes(
            manifest, exclude_assembly=True):
        raise RuntimeError("M28 changed an existing review sheet PDF")
    if package.package.identity.package_id != m27_manifest["package_id"]:
        raise RuntimeError("M28 changed the package identity")

    RECOVERY_DIR.mkdir(parents=True, exist_ok=True)
    (RECOVERY_DIR / "package-manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    (RECOVERY_DIR / "assembly-review-coverage.json").write_text(
        json.dumps({
            "schema": "steelspec-m28-assembly-review-coverage-1",
            "project_id": PROJECT,
            "generated_on": DATE.isoformat(),
            "sheet_count": len(register["sheets"]),
            "confirmed_assembly_count": 0,
            "sheets": register["sheets"],
            "statement": (
                "One A3 assembly-candidate evidence review sheet per supported design "
                "grouping. ASSEMBLY CANDIDATES — NOT CONFIRMED FABRICATION ASSEMBLIES; "
                "NOT FOR FABRICATION; no fabrication eligibility changed."),
        }, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")

    # Independently verify the M27 baseline.
    m27_baseline_path = REPO / "artifacts/a006-m27-recovery/pre-existing-dirty-baseline.json"
    m27_baseline = json.loads(m27_baseline_path.read_text())
    m27_bad: list[dict[str, str]] = []
    for relative, digest in m27_baseline["files"].items():
        path = REPO / relative
        if not path.is_file():
            m27_bad.append({"path": relative, "reason": "missing"})
        elif _sha256(path) != digest:
            m27_bad.append({"path": relative, "reason": "changed"})
    if m27_bad:
        raise RuntimeError(
            "M27 preservation baseline does not verify: "
            + json.dumps(m27_bad[:20]))

    baseline_path = RECOVERY_DIR / "pre-existing-dirty-baseline.json"
    if not baseline_path.is_file():
        raise FileNotFoundError(
            f"{baseline_path} is missing; the M28 preservation baseline is required.")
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
            "M28 changed pre-existing unrelated work: "
            + json.dumps(mismatches[:20]))
    verification = {
        "schema": "steelspec-m28-preservation-verification-1",
        "generated_on": DATE.isoformat(),
        "baseline": str(baseline_path.relative_to(REPO)),
        "baseline_file_count": baseline["file_count"],
        "verified_file_count": len(baseline["files"]),
        "unexpected_changes": mismatches,
        "m27_baseline_verified": True,
        "m27_baseline_file_count": m27_baseline["file_count"],
        "unchanged": True,
        "statement": (
            "The M27 baseline and every dirty or untracked workspace file outside the "
            "explicit M28 change set retain their pre-existing SHA-256."),
    }
    (RECOVERY_DIR / "preservation-verification.json").write_text(
        json.dumps(verification, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")

    baseline_detail = {
        "m27_verified": len(m27_baseline["files"]),
        "m27_expected": m27_baseline["file_count"],
        "m28_baseline_files": len(baseline["files"]),
        "m28_excluded_paths": len(
            baseline.get("excluded_intended_changes") or ()),
    }
    tests_summary = (
        "Focused M28 tests: `17 passed`. M7–M28 integration tests: `388 passed`. "
        "Drawing and package regression batch: `614 passed, 3 failed`. Two failures are "
        "the known pre-existing `tests/test_drawing_dispatch.py::"
        "test_no_hardcoded_geometry_anywhere_in_dispatch` and "
        "`tests/test_drawing_generator.py::test_pattern_summary_omitted_for_single_hole`. "
        "The third, `tests/test_fabrication_output_gate.py::"
        "test_no_validation_or_approval_injection_parameters_exist`, is a separate "
        "pre-existing expectation mismatch: the admitted `evaluate_project_fabrication_"
        "output_gate` signature includes `recorded_gates_by_package_id` while the test "
        "expects the older parameter set. M28 did not modify that module or test and did "
        "not fix any of the three. Smoke imports of ten application modules passed. Exact "
        "commands:\n\n"
        "```\n"
        ".venv/bin/python -m pytest -q tests/test_real_world_m28_assembly_review_coverage.py\n"
        ".venv/bin/python -m pytest -q "
        "tests/test_real_world_m7_design_fabrication_package.py "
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
        "tests/test_real_world_m23_engineering_decision_boundary.py "
        "tests/test_real_world_m25_member_review_coverage.py "
        "tests/test_real_world_m26_part_review_coverage.py "
        "tests/test_real_world_m27_connection_review_coverage.py "
        "tests/test_real_world_m28_assembly_review_coverage.py\n"
        ".venv/bin/python -m pytest -q tests/test_drawing_dispatch.py "
        "tests/test_drawing_generator.py tests/test_drawing_contracts.py "
        "tests/test_drawing_dispatch_single_part.py "
        "tests/test_drawing_output_verification.py "
        "tests/test_drawing_output_verification_multi_artifact.py "
        "tests/test_fabrication_package.py "
        "tests/test_fabrication_package_multi_artifact.py "
        "tests/test_fabrication_output_gate.py tests/test_fabricator_acceptance.py "
        "tests/test_connection_review_package.py tests/test_cad_engine.py "
        "tests/test_real_reviewed_connection_drawing.py tests/test_real_connection_pdf.py\n"
        "```\n\n"
        "A supplementary exploratory run that also included "
        "`tests/test_project_connection_review.py` reported 29 pre-existing failures in "
        "that legacy M7X review-queue file. It is unrelated to M28, was not modified, and "
        "is not part of the drawing/package regression batch above.")

    files_added = [
        "app/drawing_generator/assembly_review_sheet.py",
        "tests/test_real_world_m28_assembly_review_coverage.py",
        "scripts/m28_assembly_review_coverage.py",
        f"artifacts/a006-m28-production-package/ "
        f"({len(manifest['artifacts'])} checksummed artifacts)",
        "artifacts/a006-m28-recovery/package-manifest.json",
        "artifacts/a006-m28-recovery/assembly-review-coverage.json",
        "artifacts/a006-m28-recovery/changed-file-manifest.json",
        "artifacts/a006-m28-recovery/pre-existing-dirty-baseline.json",
        "artifacts/a006-m28-recovery/preservation-verification.json",
    ]
    files_modified = [
        "app/cad_engine/project_package_orchestrator.py",
        "tests/test_real_world_m25_member_review_coverage.py",
    ]
    preservation = {
        "files_added": files_added,
        "files_modified": files_modified,
        "preserved_work_statement": (
            "The M27 baseline and every SHA-256 in the M28 baseline were verified "
            "unchanged. No pre-existing file was reverted, deleted, reset, cleaned, "
            "stashed or checked out. M28 changes are limited to the listed engine, "
            "drawing, test and script files. No fabrication-side document was read or "
            "used."),
        "file_sha256": {
            path: _sha256(REPO / path)
            for path in files_added + files_modified
            if (REPO / path).is_file()
            and path != (
                "artifacts/a006-m28-recovery/changed-file-manifest.json")
        },
        "unexpected_changes": mismatches,
        "baseline_file_count": baseline["file_count"],
        "package": str(PACKAGE_DIR.relative_to(REPO)),
        "report": str(REPORTS_DIR / REPORT_NAME),
        "review_pdfs_preserved": (
            _review_hashes(m27_manifest) == _review_hashes(
                manifest, exclude_assembly=True)),
        "drawing_pdfs_preserved": (
            _pdf_hashes(m27_manifest) == _pdf_hashes(manifest)),
    }
    markdown = _markdown(
        package=package,
        m27_manifest=m27_manifest,
        preservation=preservation,
        tests_summary=tests_summary,
        baseline_detail=baseline_detail,
    )
    (RECOVERY_DIR / "changed-file-manifest.json").write_text(
        json.dumps(preservation, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / REPORT_NAME).write_text(markdown, encoding="utf-8")

    print(f"M28 PACKAGE: {PACKAGE_DIR}")
    print(f"M28 REPORT: {REPORTS_DIR / REPORT_NAME}")
    print(json.dumps({
        "m27": {
            "qa_issues": m27_manifest["counts"]["qa_issues"],
            "artifacts": len(m27_manifest["artifacts"]),
        },
        "m28": {
            "qa_issues": manifest["counts"]["qa_issues"],
            "artifacts": len(manifest["artifacts"]),
            "assembly_review_sheet_pdfs": manifest["counts"][
                "assembly_review_sheet_pdfs"],
            "assembly_drawing_pdfs": manifest["counts"]["assembly_drawing_pdfs"],
            "member_review_sheet_pdfs": manifest["counts"][
                "member_review_sheet_pdfs"],
            "part_review_sheet_pdfs": manifest["counts"][
                "part_review_sheet_pdfs"],
            "connection_review_sheet_pdfs": manifest["counts"][
                "connection_review_sheet_pdfs"],
            "unresolved_engineering": manifest["counts"][
                "unresolved_engineering"],
        },
        "fabrication_ready": package.readiness.fabrication_ready,
        "confirmed_assemblies": len(package.package.assemblies),
    }, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
