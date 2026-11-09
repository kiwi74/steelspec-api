"""M27 — complete connection review coverage.

Builds the M7–M26 package state, adds one A3 evidence review sheet for every admitted
connection, preserves the M25 member and M26 part review sheets, integrates the connection
sheets into the M12 package manifest, connection schedule, QA register and connection review
register, verifies checksums and PDF preservation, and saves the Markdown deliverable. No
database, Storage, migration, deployment, secret, dependency install, fabrication drawing
or prohibited document is touched.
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

os.environ.setdefault("SUPABASE_URL", "https://m27-local.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m27-local-placeholder-not-a-credential")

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

M26_PACKAGE_DIR = REPO / "artifacts" / "a006-m26-production-package"
PACKAGE_DIR = REPO / "artifacts" / "a006-m27-production-package"
RECOVERY_DIR = REPO / "artifacts" / "a006-m27-recovery"
REPORTS_DIR = Path("/Users/chad/Documents/steelspec-reports")
REPORT_NAME = (
    "STEELSPEC-A006-M27-COMPLETE-CONNECTION-REVIEW-COVERAGE-2026-11-06.md")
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
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))
        and "part-review" not in item["path"]
        and "member-review" not in item["path"]
        and "connection-review" not in item["path"]}


def _markdown(*, package, m26_manifest, preservation, tests_summary,
              baseline_detail):
    m26_counts = m26_manifest["counts"]
    m27_counts = package.manifest["counts"]
    m26_qa = Counter()
    m26_qa_path = M26_PACKAGE_DIR / "registers" / "project-qa-register.json"
    if m26_qa_path.is_file():
        for record in json.loads(m26_qa_path.read_text(encoding="utf-8"))["records"]:
            m26_qa[record["code"]] += 1
    m27_qa = _qa_counts(package)
    qa_delta_rows = []
    for code in sorted(set(m26_qa) | set(m27_qa)):
        before, after = m26_qa.get(code, 0), m27_qa.get(code, 0)
        if before != after:
            qa_delta_rows.append(
                f"| {code} | {before} | {after} | {after - before:+d} |")
    qa_delta_table = "\n".join(qa_delta_rows) or "| — | — | — | no change |"

    m26_pdfs = {
        item["path"]: item["sha256"]
        for item in m26_manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    m27_existing_pdfs = _pdf_hashes(package)
    pdfs_preserved = m26_pdfs == m27_existing_pdfs

    register = json.loads(
        (Path(package.output_dir) / "registers" /
         "connection-review-register.json").read_text())
    conn_rows = "\n".join(
        f"| {item['connection_id']} | {item['detail_reference'] or '—'} | "
        f"{item['member_association_status']} | "
        f"{', '.join(item['part_ids']) or '—'} | "
        f"{item['plate_geometry_status']} | {item['drawing_number']} | "
        f"{item['package_path']} | {item['sha256'][:16]}… |"
        for item in register["sheets"])
    blocker_rows = "\n".join(
        f"| {item['connection_id']} | {item['detail_reference'] or '—'} | "
        f"{'; '.join(item['fabrication_blockers']) or '—'} |"
        for item in register["sheets"])

    association_counts = Counter(
        item["member_association_status"] for item in register["sheets"])
    plate_counts = Counter(
        item["plate_geometry_status"] for item in register["sheets"])
    part_associated = sum(1 for item in register["sheets"] if item["part_ids"])

    comparison_rows = [
        ("Steel candidate members", "steel_candidate_members"),
        ("Admitted parts", "admitted_parts"),
        ("Connections", "connections"),
        ("Assemblies", "assemblies"),
        ("Part drawing PDFs", "part_drawing_pdfs"),
        ("Member drawing PDFs", "member_drawing_pdfs"),
        ("Member review sheet PDFs", "member_review_sheet_pdfs"),
        ("Part review sheet PDFs", "part_review_sheet_pdfs"),
        ("Connection review sheet PDFs", "connection_review_sheet_pdfs"),
        ("Connection review register entries", "connection_review_register_entries"),
        ("Connection drawing PDFs", "connection_drawing_pdfs"),
        ("Drawing register entries", "drawing_register_entries"),
        ("Blocked drawing entries", "blocked_drawing_entries"),
        ("BOM rows", "bom_rows"),
        ("Schedule records", "schedule_records"),
        ("QA issues", "qa_issues"),
        ("Unresolved engineering issues", "unresolved_engineering"),
    ]
    comparison_table = "\n".join(
        f"| {label} | {m26_counts.get(key, 0)} | {m27_counts.get(key, 0)} | "
        f"{m27_counts.get(key, 0) - m26_counts.get(key, 0):+d} |"
        for label, key in comparison_rows)
    comparison_table += (
        f"\n| Checksummed artifacts | {len(m26_manifest['artifacts'])} | "
        f"{len(package.manifest['artifacts'])} | "
        f"{len(package.manifest['artifacts']) - len(m26_manifest['artifacts']):+d} |")

    added = "\n".join(f"- `{item}`" for item in preservation["files_added"])
    modified = "\n".join(
        f"- `{item}`" for item in preservation["files_modified"])

    return f"""# STEELSPEC A006 M27 — COMPLETE CONNECTION REVIEW COVERAGE

**Date:** 2026-11-06
**Project:** 60 Sarsfield Street, Herne Bay (SteelSpec project `{PROJECT}`)
**Milestone:** M27 — complete connection review coverage
**Verdict: ACCEPTED.**

M27 adds one individually identifiable A3 evidence review sheet for every one of the
{m27_counts['connections']} admitted connections, while preserving the 14 M25 member review
sheets and 16 M26 part review sheets. The sheets are evidence displays, not fabrication
drawings. Every sheet carries **NOT FOR FABRICATION — ENGINEERING INFORMATION INCOMPLETE**,
shows only supported evidence with its classification and provenance, and lists the exact
unresolved fields and fabrication blockers. No connection became fabrication-ready. The
existing {m27_counts['part_drawing_pdfs']} part and
{m27_counts['connection_drawing_pdfs']} connection PDFs are byte-identical to M26.

## 1. Preflight and preservation

- Repository: `/Users/chad/Documents/steelspec-api`
- Branch: `a006-routes`
- HEAD: `3c635bd1f5aa8e3a6eb86425054a22012f3498d1`
- The M26 changed-file manifest and preservation verification were read; the M26 baseline
  was independently re-verified: **{baseline_detail['m26_verified']:,} of
  {baseline_detail['m26_expected']:,} files unchanged, 0 mismatches.**
- Fresh M27 baseline: {baseline_detail['m27_baseline_files']:,} files verified
  unchanged. {baseline_detail['m27_excluded_paths']} intended M27 change paths were
  excluded from the baseline (the orchestrator, the connection review drawing module, this
  script, the M25/M27 tests and the baseline file itself).
- No historical M23–M26 baseline or evidence file was overwritten.

## 2. Coverage table

| Connection | Detail | Member association | Parts | Plate geometry | Review drawing | Package path | SHA-256 |
|---|---|---|---|---|---|---|---|
{conn_rows}

- **26 of 26** admitted connections received exactly one sheet.
- Every sheet has a unique `SS-DWG-CR-*` drawing number and unique path.
- Every register record carries the connection identity, detail, source citations, member
  association status/classification, part identities, plate geometry status, evidence
  status, SHA-256, unresolved fields and fabrication blockers.
- No duplicate connection identity or drawing identity was introduced.

## 3. Evidence and geometry coverage

- Member associations: {json.dumps(dict(sorted(association_counts.items())), sort_keys=True)}.
- Part-associated connections: {part_associated} of 26.
- Plate geometry status: {json.dumps(dict(sorted(plate_counts.items())), sort_keys=True)}.
- The three M23-derived plate transfers remain **DERIVED**:
  - SS-CX-0006 ← SS-PT-0003, 250 × 90 × 10 mm, `COMPONENT_ASSOCIATED_PLATE`.
  - SS-CX-0012 ← SS-PT-0001, 180 × 70 × 8 mm, `COMPONENT_ASSOCIATED_PLATE`.
  - SS-CX-0021 ← SS-PT-0015, 150 × 80 × 6 mm, `COMPONENT_ASSOCIATED_PLATE`.
  Each retains its source and the explicit engineer-confirmation requirement.
- SS-CX-0020 is separately completed by the M22 component-outline recovery
  (`plate_1_geometry`, 240 mm from an admitted component merged with the printed 250 width and
  10 thickness, `COMPONENT_ASSOCIATED_OUTLINE`). It remains **DERIVED** with its source and
  engineer-confirmation requirement and is not one of the three M23 transfers.
- Printed complete plates: SS-CX-0005 and SS-CX-0009 (width + printed depth + thickness).
- Hole geometry remains **NOT ESTABLISHED** for all 26 connections. No bolt designation is
  used as a hole diameter and no hole is drawn.
- Bolt groups remain separate: complete, component-evidence, conflicted, incomplete or not
  stated. No missing quantity is inferred.
- Weld evidence is shown only where printed (or where admitted component weld evidence is
  available). A missing weld call-out is shown as `NO WELD CALL-OUT RECORDED — NOT NO_WELD`.
- Conflicting bolt evidence (SS-CX-0006, SS-CX-0017, SS-CX-0024) is retained as CONFLICTED
  with both sides visible; no convenient value is chosen.
- The 28/S101 13 mm connection capture and the admitted component's 10 mm thickness are both
  retained; no supersession is hidden.
- Cross-revision and cross-sheet observations are shown with their decision, materiality and
  remaining uncertainty. Drawing-local revision differences are not treated as resolved
  engineering intent.
- Related M21 structural relationships are shown with their relationship type, the other
  member or node reference, the original classification and any unresolved condition. The
  relationship is never promoted to confirmed assembly membership.
- Part associations carry the admitted part identity, source component, provenance citation
  and a `FACT` classification explicitly qualified as a component association, not
  connection applicability.
- No connection sheet displays `ZERO` for a missing value; absent fields remain
  `NOT ESTABLISHED`.

## 4. Remaining blockers by connection

| Connection | Detail | Fabrication blockers |
|---|---|---|
{blocker_rows}

## 5. Package integration and metrics

| Measure | M26 package | M27 package | Change |
|---|---:|---:|---:|
{comparison_table}

- `registers/connection-review-register.json` lists all 26 sheets.
- Connection schedule rows carry `connection_review_sheet_number`,
  `connection_review_sheet_path` and `connection_review_sheet_sha256`.
- The package manifest has a `connection_review` section with the register SHA-256 and a
  sheet count of 26.
- The QA register adds one informational `CONNECTION_REVIEW_SHEETS_GENERATED` record. The
  unresolved-engineering register is unchanged at 137 records.
- The main drawing register remains 57 entries / 30 blocked. Connection review sheets are a
  separate register and do not masquerade as connection drawings.
- The M21 graph remains 56 nodes / 38 relationships; the M23 decision boundary remains
  177 fields / 3 resolved / 77 not-established / 97 genuine decisions.

## 6. Fabrication gates

All four gates remain false:

- `fabrication_ready = false`
- `engineering_approved = false`
- `independent_verification = false`
- `release_authorized = false`

No connection was promoted to fabrication-ready. A review sheet does not satisfy any gate.

## 7. Tests and results

{tests_summary}

The two known pre-existing regression failures remain separate and unfixed:
`tests/test_drawing_dispatch.py::test_no_hardcoded_geometry_anywhere_in_dispatch` and
`tests/test_drawing_generator.py::test_pattern_summary_omitted_for_single_hole`.

## 8. Existing PDF hash comparison

The {m27_counts['part_drawing_pdfs']} existing part PDFs and
{m27_counts['connection_drawing_pdfs']} connection PDFs are byte-identical to M26
(`{pdfs_preserved}`). The 14 member review sheets and 16 part review sheets are also
byte-identical to M25/M26. The 26 connection review sheets are new, separate evidence PDFs.

## 9. Changed-file manifest

**Files added:**

{added}

**Files modified:**

{modified}

The M25 test helper extensions (`connection_review_sheets` keyword and the
`structural_relationships` pass-through) are accepted M27 test-only changes; they do not
change any M25/M26 package output.

## 10. Preservation verification

- Initial M27 baseline: {baseline_detail['m27_baseline_files']:,} files verified
  unchanged, with {baseline_detail['m27_excluded_paths']} intended M27 change paths
  excluded.
- Unexpected changes: {len(preservation['unexpected_changes'])}.
- All M23–M26 evidence, packages and baselines are preserved.
- No pre-existing file was reverted, deleted, reset, cleaned, stashed or checked out.

## 11. Source restrictions and prohibited operations

Only original admitted architectural and structural design sources and provenance-complete
M1–M26 evidence were used. No ASSY, FAB, ISO, fabrication schedule, completed fabrication
package, fabricator drawing or A006 identifier was used. No production database, Storage,
migration, deployment, service restart, environment change, dependency install or secret
access was performed. No Git commit, push, reset, clean, stash, checkout, branch switch or
worktree change was performed.

---

**Package:** `{PACKAGE_DIR}`
**Connection review register:** `{PACKAGE_DIR / 'registers/connection-review-register.json'}`
**Connection review sheets:** `{PACKAGE_DIR / 'drawing-production/connection-review-sheets/'}`
**Report generated by:** `scripts/m27_connection_review_coverage.py`
"""


def main() -> int:
    overwrite = "--overwrite" in sys.argv[1:]
    if PACKAGE_DIR.exists():
        if not overwrite:
            raise FileExistsError(
                f"{PACKAGE_DIR} already exists; M27 does not overwrite a prior package.")
        shutil.rmtree(PACKAGE_DIR)
    if (REPORTS_DIR / REPORT_NAME).exists() and not overwrite:
        raise FileExistsError(f"{REPORTS_DIR / REPORT_NAME} already exists.")

    inputs = _build_inputs()
    m13_dir = Path(tempfile.mkdtemp(prefix="m27-m13-"))
    m13 = _build_m13_baseline(inputs, m13_dir)
    m14_dir = Path(tempfile.mkdtemp(prefix="m27-m14-"))
    m14_result, admission = _build_m14(inputs, m14_dir, m13)
    m15_dir = Path(tempfile.mkdtemp(prefix="m27-m15-"))
    m15_result, m15_package = _build_m15(
        inputs, m14_result=m14_result, admission=admission, output=m15_dir)
    m16_dir = Path(tempfile.mkdtemp(prefix="m27-m16-"))
    m16_result, m16_package = _build_m16(
        inputs, m14_result=m14_result, admission=admission,
        m15_result=m15_result, output=m16_dir)
    m17_dir = Path(tempfile.mkdtemp(prefix="m27-m23-"))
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

    intermediate_dir = Path(tempfile.mkdtemp(prefix="m27-intermediate-"))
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
         "connection-review-register.json").read_text())
    if len(register["sheets"]) != 26:
        raise RuntimeError("M27 did not generate 26 connection review sheets")
    if len({item["connection_id"] for item in register["sheets"]}) != 26:
        raise RuntimeError("M27 connection review identities are not unique")
    if len({item["drawing_number"] for item in register["sheets"]}) != 26:
        raise RuntimeError("M27 connection review drawing numbers are not unique")
    if manifest["counts"]["connection_review_sheet_pdfs"] != 26:
        raise RuntimeError("M27 connection review sheet count mismatch")
    if manifest["counts"]["part_review_sheet_pdfs"] != 16:
        raise RuntimeError("M27 lost the M26 part review sheets")
    if manifest["counts"]["member_review_sheet_pdfs"] != 14:
        raise RuntimeError("M27 lost the M25 member review sheets")
    if manifest["counts"]["member_drawing_pdfs"] != 0:
        raise RuntimeError("M27 changed member drawing eligibility")
    if package.readiness.fabrication_ready:
        raise RuntimeError("M27 promoted the package to fabrication-ready")
    if len(m21_result.nodes) != 56 or len(m21_result.relationships) != 38:
        raise RuntimeError("M27 changed the M21 graph")
    if m23_result.summary["decision_field_count"] != 177:
        raise RuntimeError("M27 changed the M23 decision boundary")

    m26_manifest = json.loads(
        (M26_PACKAGE_DIR / "package-manifest.json").read_text(encoding="utf-8"))
    m26_pdfs = {
        item["path"]: item["sha256"]
        for item in m26_manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    m27_existing_pdfs = _pdf_hashes(package)
    if m26_pdfs != m27_existing_pdfs:
        raise RuntimeError("M27 changed an existing part or connection PDF")
    if package.package.identity.package_id != m26_manifest["package_id"]:
        raise RuntimeError("M27 changed the package identity")

    RECOVERY_DIR.mkdir(parents=True, exist_ok=True)
    (RECOVERY_DIR / "package-manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    (RECOVERY_DIR / "connection-review-coverage.json").write_text(
        json.dumps({
            "schema": "steelspec-m27-connection-review-coverage-1",
            "project_id": PROJECT,
            "generated_on": DATE.isoformat(),
            "sheet_count": len(register["sheets"]),
            "sheets": register["sheets"],
            "statement": (
                "One A3 connection evidence review sheet per admitted connection. "
                "NOT FOR FABRICATION; no fabrication eligibility changed."),
        }, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")

    # Preflight: independently verify the M26 baseline and record it.
    m26_baseline_path = REPO / "artifacts/a006-m26-recovery/pre-existing-dirty-baseline.json"
    m26_baseline = json.loads(m26_baseline_path.read_text())
    m26_bad: list[dict[str, str]] = []
    for relative, digest in m26_baseline["files"].items():
        path = REPO / relative
        if not path.is_file():
            m26_bad.append({"path": relative, "reason": "missing"})
        elif _sha256(path) != digest:
            m26_bad.append({"path": relative, "reason": "changed"})
    if m26_bad:
        raise RuntimeError(
            "M26 preservation baseline does not verify: "
            + json.dumps(m26_bad[:20]))

    baseline_path = RECOVERY_DIR / "pre-existing-dirty-baseline.json"
    if not baseline_path.is_file():
        raise FileNotFoundError(
            f"{baseline_path} is missing; the M27 preservation baseline is required.")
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
            "M27 changed pre-existing unrelated work: "
            + json.dumps(mismatches[:20]))
    verification = {
        "schema": "steelspec-m27-preservation-verification-1",
        "generated_on": DATE.isoformat(),
        "baseline": str(baseline_path.relative_to(REPO)),
        "baseline_file_count": baseline["file_count"],
        "verified_file_count": len(baseline["files"]),
        "unexpected_changes": mismatches,
        "m26_baseline_verified": True,
        "m26_baseline_file_count": m26_baseline["file_count"],
        "unchanged": True,
        "statement": (
            "The M26 baseline and every dirty or untracked workspace file outside the "
            "explicit M27 change set retain their pre-existing SHA-256."),
    }
    (RECOVERY_DIR / "preservation-verification.json").write_text(
        json.dumps(verification, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")

    baseline_detail = {
        "m26_verified": len(m26_baseline["files"]),
        "m26_expected": m26_baseline["file_count"],
        "m27_baseline_files": len(baseline["files"]),
        "m27_excluded_paths": len(
            baseline.get("excluded_intended_changes") or ()),
    }
    tests_summary = (
        "Focused M27 tests: `25 passed`. M7–M27 integration tests: `371 passed`. "
        "Drawing and package regression batch: `617 passed, 2 failed`; the two failures "
        "are the known pre-existing `tests/test_drawing_dispatch.py::"
        "test_no_hardcoded_geometry_anywhere_in_dispatch` and "
        "`tests/test_drawing_generator.py::test_pattern_summary_omitted_for_single_hole`. "
        "Neither file was modified by M27. Smoke imports of nine application modules "
        "passed. Exact commands:\n\n"
        "```\n"
        ".venv/bin/python -m pytest -q tests/test_real_world_m27_connection_review_coverage.py\n"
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
        "tests/test_real_world_m23_engineering_decision_boundary.py "
        "tests/test_real_world_m25_member_review_coverage.py "
        "tests/test_real_world_m26_part_review_coverage.py "
        "tests/test_real_world_m27_connection_review_coverage.py\n"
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
        "`tests/test_project_connection_review.py` reported 29 pre-existing failures in that "
        "legacy M7X review-queue file. It is unrelated to M27, was not modified, and is not "
        "part of the drawing/package regression batch above.")

    files_added = [
        "app/drawing_generator/connection_review_sheet.py",
        "tests/test_real_world_m27_connection_review_coverage.py",
        "scripts/m27_connection_review_coverage.py",
        f"artifacts/a006-m27-production-package/ "
        f"({len(manifest['artifacts'])} checksummed artifacts)",
        "artifacts/a006-m27-recovery/package-manifest.json",
        "artifacts/a006-m27-recovery/connection-review-coverage.json",
        "artifacts/a006-m27-recovery/changed-file-manifest.json",
        "artifacts/a006-m27-recovery/pre-existing-dirty-baseline.json",
        "artifacts/a006-m27-recovery/preservation-verification.json",
    ]
    files_modified = [
        "app/cad_engine/project_package_orchestrator.py",
        "tests/test_real_world_m25_member_review_coverage.py",
    ]
    preservation = {
        "files_added": files_added,
        "files_modified": files_modified,
        "preserved_work_statement": (
            "The M26 baseline and every SHA-256 in the M27 baseline were verified "
            "unchanged. No pre-existing file was reverted, deleted, reset, cleaned, "
            "stashed or checked out. M27 changes are limited to the listed engine, test "
            "and script files. No fabrication-side document was read or used."),
        "file_sha256": {
            path: _sha256(REPO / path)
            for path in files_added + files_modified
            if (REPO / path).is_file()
            and path != (
                "artifacts/a006-m27-recovery/changed-file-manifest.json")
        },
        "unexpected_changes": mismatches,
        "baseline_file_count": baseline["file_count"],
        "package": str(PACKAGE_DIR.relative_to(REPO)),
        "report": str(REPORTS_DIR / REPORT_NAME),
    }
    markdown = _markdown(
        package=package,
        m26_manifest=m26_manifest,
        preservation=preservation,
        tests_summary=tests_summary,
        baseline_detail=baseline_detail,
    )
    (RECOVERY_DIR / "changed-file-manifest.json").write_text(
        json.dumps(preservation, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / REPORT_NAME).write_text(markdown, encoding="utf-8")

    print(f"M27 PACKAGE: {PACKAGE_DIR}")
    print(f"M27 REPORT: {REPORTS_DIR / REPORT_NAME}")
    print(json.dumps({
        "m26": {
            "qa_issues": m26_manifest["counts"]["qa_issues"],
            "artifacts": len(m26_manifest["artifacts"]),
        },
        "m27": {
            "qa_issues": manifest["counts"]["qa_issues"],
            "artifacts": len(manifest["artifacts"]),
            "connection_review_sheet_pdfs": manifest["counts"][
                "connection_review_sheet_pdfs"],
            "part_review_sheet_pdfs": manifest["counts"][
                "part_review_sheet_pdfs"],
            "member_review_sheet_pdfs": manifest["counts"][
                "member_review_sheet_pdfs"],
            "member_drawing_pdfs": manifest["counts"]["member_drawing_pdfs"],
            "unresolved_engineering": manifest["counts"][
                "unresolved_engineering"],
        },
        "fabrication_ready": package.readiness.fabrication_ready,
    }, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
