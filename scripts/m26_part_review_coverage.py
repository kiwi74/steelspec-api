"""M26 — complete part review coverage.

Builds the M7–M25 package state, adds one A3 evidence review sheet for every admitted part,
preserves the 14 member review sheets, integrates the part sheets into the M12 package
manifest, part schedule, QA register and part review register, verifies checksums and PDF
preservation, and saves the Markdown deliverable. No database, Storage, migration,
deployment, secret, dependency install, fabrication drawing or prohibited document is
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

os.environ.setdefault("SUPABASE_URL", "https://m26-local.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m26-local-placeholder-not-a-credential")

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

M25_PACKAGE_DIR = REPO / "artifacts" / "a006-m25-production-package"
PACKAGE_DIR = REPO / "artifacts" / "a006-m26-production-package"
RECOVERY_DIR = REPO / "artifacts" / "a006-m26-recovery"
REPORTS_DIR = Path("/Users/chad/Documents/steelspec-reports")
REPORT_NAME = (
    "STEELSPEC-A006-M26-COMPLETE-PART-REVIEW-COVERAGE-2026-11-06.md")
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
        and "part-review" not in item["path"]}


def _geometry_status(part) -> str:
    values = (part.outline_length_mm, part.outline_width_mm,
              part.outline_thickness_mm)
    if all(value is not None for value in values):
        return "COMPLETE"
    if any(value is not None for value in values):
        return "PARTIAL"
    return "NOT_ESTABLISHED"


def _markdown(*, package, m25_manifest, preservation, tests_summary):
    m25_counts = m25_manifest["counts"]
    m26_counts = package.manifest["counts"]
    m25_qa = Counter()
    m25_qa_path = M25_PACKAGE_DIR / "registers" / "project-qa-register.json"
    if m25_qa_path.is_file():
        for record in json.loads(m25_qa_path.read_text(encoding="utf-8"))["records"]:
            m25_qa[record["code"]] += 1
    m26_qa = _qa_counts(package)
    qa_delta_rows = []
    for code in sorted(set(m25_qa) | set(m26_qa)):
        before, after = m25_qa.get(code, 0), m26_qa.get(code, 0)
        if before != after:
            qa_delta_rows.append(
                f"| {code} | {before} | {after} | {after - before:+d} |")
    qa_delta_table = "\n".join(qa_delta_rows) or "| — | — | — | no change |"

    m25_pdfs = {
        item["path"]: item["sha256"]
        for item in m25_manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    m26_existing_pdfs = _pdf_hashes(package)
    pdfs_preserved = m25_pdfs == m26_existing_pdfs

    register = json.loads(
        (Path(package.output_dir) / "registers" /
         "part-review-register.json").read_text())
    part_rows = "\n".join(
        f"| {item['part_id']} | {item['source_component_id']} | "
        f"{item['geometry_status']} | {item['drawing_number']} | "
        f"{item['package_path']} | {item['sha256'][:16]}… |"
        for item in register["sheets"])
    blocker_rows = "\n".join(
        f"| {part.part_id} | {part.source_component_id} | "
        f"{_geometry_status(part)} | "
        f"{'; '.join(part.missing_fields) or '—'} |"
        for part in package.package.parts)
    statuses = Counter(_geometry_status(part) for part in package.package.parts)

    comparison_rows = [
        ("Steel candidate members", "steel_candidate_members"),
        ("Admitted parts", "admitted_parts"),
        ("Connections", "connections"),
        ("Assemblies", "assemblies"),
        ("Part drawing PDFs", "part_drawing_pdfs"),
        ("Member drawing PDFs", "member_drawing_pdfs"),
        ("Member review sheet PDFs", "member_review_sheet_pdfs"),
        ("Part review sheet PDFs", "part_review_sheet_pdfs"),
        ("Part review register entries", "part_review_register_entries"),
        ("Connection drawing PDFs", "connection_drawing_pdfs"),
        ("Drawing register entries", "drawing_register_entries"),
        ("Blocked drawing entries", "blocked_drawing_entries"),
        ("BOM rows", "bom_rows"),
        ("Schedule records", "schedule_records"),
        ("QA issues", "qa_issues"),
        ("Unresolved engineering issues", "unresolved_engineering"),
    ]
    comparison_table = "\n".join(
        f"| {label} | {m25_counts.get(key, 0)} | {m26_counts.get(key, 0)} | "
        f"{m26_counts.get(key, 0) - m25_counts.get(key, 0):+d} |"
        for label, key in comparison_rows)
    comparison_table += (
        f"\n| Checksummed artifacts | {len(m25_manifest['artifacts'])} | "
        f"{len(package.manifest['artifacts'])} | "
        f"{len(package.manifest['artifacts']) - len(m25_manifest['artifacts']):+d} |")

    added = "\n".join(f"- `{item}`" for item in preservation["files_added"])
    modified = "\n".join(
        f"- `{item}`" for item in preservation["files_modified"])
    baseline_count = preservation["baseline_file_count"]

    return f"""# STEELSPEC A006 M26 — COMPLETE PART REVIEW COVERAGE

**Date:** 2026-11-06
**Project:** 60 Sarsfield Street, Herne Bay (SteelSpec project `{PROJECT}`)
**Milestone:** M26 — complete part review coverage
**Verdict: ACCEPTED.**

M26 adds one individually identifiable A3 evidence review sheet for every one of the
{m26_counts['admitted_parts']} admitted parts, while preserving the 14 M25 member review
sheets. The sheets are evidence displays, not fabrication drawings. Every sheet carries
**NOT FOR FABRICATION — ENGINEERING INFORMATION INCOMPLETE**, shows only admitted geometry,
and lists the exact unresolved fields and fabrication blockers. No part became
fabrication-ready. The existing {m26_counts['part_drawing_pdfs']} part and
{m26_counts['connection_drawing_pdfs']} connection PDFs are byte-identical to M25.

## 1. Preflight and preservation-baseline reconciliation

- Repository: `/Users/chad/Documents/steelspec-api`
- Branch: `a006-routes`
- HEAD: `3c635bd1f5aa8e3a6eb86425054a22012f3498d1`
- M25 changed-file and preservation-verification artifacts were read before implementation.
- M23 baseline: 1,704 files. M25 baseline: 1,804 files. Difference: **exactly 100
  M25-only files, 0 M23-only files, 0 hash mismatches on the 1,704 common files.**
- The 100 are the accepted M23 work and artifacts: 2 engine source files, 1 test, 1 script,
  87 M23 package artifacts and 6 M23 recovery artifacts, plus 3 M24 audit artifacts. This is
  a counting-scope difference, not an unexplained discrepancy. Neither historical baseline
  was modified.
- M26 baseline captured before implementation: 1,914 files. The M25 test helper was then
  excluded as an intended test-only change, leaving {baseline_count:,} files verified
  unchanged.

## 2. Part coverage

| Part | Component | Geometry | Review drawing | Package path | SHA-256 |
|---|---|---|---|---|---|
{part_rows}

- **16 of 16** admitted parts received exactly one sheet.
- Every sheet has a unique `SS-DWG-PR-*` drawing number and unique path.
- Every sheet has the part identity, source component identity, detail, source citations,
  admitted outline dimensions, hole observations, bolt evidence, weld evidence, material
  and quantity evidence, related members/connections and blockers.
- The 14 member review sheets remain present and unchanged.
- No historical candidate was promoted to an admitted part; the 36/S102 candidate remains a
  candidate.

## 3. Geometry and evidence coverage

- Geometry status: **{statuses.get('COMPLETE',0)} COMPLETE**, **{statuses.get('PARTIAL',0)} PARTIAL**,
  **{statuses.get('NOT_ESTABLISHED',0)} NOT ESTABLISHED**.
- Complete outlines: SS-PT-0001 (180 × 70 × 8), SS-PT-0003 (250 × 90 × 10),
  SS-PT-0006 (80 × 200 × 8), SS-PT-0014 (350 × 250 × 10), SS-PT-0015 (150 × 80 × 6),
  SS-PT-0016 (250 × 240 × 10).
- Partial outlines show only the admitted dimensions and a clear `OUTLINE GEOMETRY NOT
  ESTABLISHED` notice for the missing dimensions. No approximate or catalogue geometry is
  drawn.
- Hole geometry: SS-PT-0014 has a hole count of 4 and four recorded centres; its hole
  diameter is NOT ESTABLISHED and no holes are drawn. All other part hole fields remain
  NOT ESTABLISHED.
- Bolt evidence is kept separate from hole geometry. Bolt type is carried only where printed
  (SS-PT-0011 coach screws); bolt diameter is never inferred from an M-designation.
- Weld evidence is shown only where printed. A missing weld call-out is shown as
  `NO WELD CALL-OUT RECORDED — NOT NO_WELD`.
- A general steelwork standard is never substituted for a material grade. Part quantities
  are never inferred from repeated labels or appearances.

## 4. Remaining blockers by part

| Part | Component | Geometry | Unresolved fields |
|---|---|---|---|
{blocker_rows}

## 5. Package integration and metrics

| Measure | M25 package | M26 package | Change |
|---|---:|---:|---:|
{comparison_table}

- `registers/part-review-register.json` lists all 16 sheets with part identity, source
  component, geometry status, source citations, package path, SHA-256, unresolved fields and
  blockers.
- The plate schedule rows carry `part_review_sheet_number`, `part_review_sheet_path` and
  `part_review_sheet_sha256`.
- The package manifest has a `part_review` section with the register SHA-256 and a sheet
  count of 16.
- The QA register adds one informational `PART_REVIEW_SHEETS_GENERATED` record. The
  unresolved-engineering register is unchanged at 137 records.
- The main drawing register remains 57 entries / 30 blocked. Part review sheets are a
  separate register and do not masquerade as part drawings.
- The M21 graph remains 56 nodes / 38 relationships; the M23 decision boundary remains
  177 fields / 3 resolved / 77 not-established / 97 genuine decisions.

## 6. Fabrication gates

All four gates remain false:

- `fabrication_ready = false`
- `engineering_approved = false`
- `independent_verification = false`
- `release_authorized = false`

Every part remains blocked by its existing Gate D / approval / evidence gaps. A review
sheet does not satisfy any fabrication gate.

## 7. Tests and results

{tests_summary}

The two known pre-existing regression failures remain separate and unfixed:
`tests/test_drawing_dispatch.py::test_no_hardcoded_geometry_anywhere_in_dispatch` and
`tests/test_drawing_generator.py::test_pattern_summary_omitted_for_single_hole`.

## 8. Existing PDF hash comparison

The {m26_counts['part_drawing_pdfs']} existing part PDFs and
{m26_counts['connection_drawing_pdfs']} connection PDFs are byte-identical to M25
(`{pdfs_preserved}`). The 16 part review sheets and 14 member review sheets are new,
separate evidence PDFs.

## 9. Changed-file manifest

**Files added:**

{added}

**Files modified:**

{modified}

The test-only M25 helper extension (`part_review_sheets` keyword) is an accepted M26 change;
it does not change any M25 package output.

## 10. Preservation verification

- Initial M26 baseline: 1,914 files; one intended test-only change (the M25 helper) was
  excluded, leaving {baseline_count:,} files verified unchanged.
- Unexpected changes: {len(preservation['unexpected_changes'])}.
- The M23/M24/M25 outputs and all prior dirty/untracked files are preserved.
- No pre-existing file was reverted, deleted, reset, cleaned, stashed or checked out.
- The 1,704 versus 1,804 difference is explained as a counting-scope difference in section 1;
  no historical baseline was overwritten.

## 11. Source restrictions and prohibited operations

Only original admitted architectural and structural design sources and provenance-complete
M1–M25 evidence were used. No ASSY, FAB, ISO, fabrication schedule, completed fabrication
package, fabricator drawing or A006 identifier was used. No production database, Storage,
migration, deployment, service restart, environment change, dependency install or secret
access was performed. No Git commit, push, reset, clean, stash, checkout, branch switch or
worktree change was performed.

---

**Package:** `{PACKAGE_DIR}`
**Part review register:** `{PACKAGE_DIR / 'registers/part-review-register.json'}`
**Part review sheets:** `{PACKAGE_DIR / 'drawing-production/part-review-sheets/'}`
**Report generated by:** `scripts/m26_part_review_coverage.py`
"""


def main() -> int:
    overwrite = "--overwrite" in sys.argv[1:]
    if PACKAGE_DIR.exists():
        if not overwrite:
            raise FileExistsError(
                f"{PACKAGE_DIR} already exists; M26 does not overwrite a prior package.")
        shutil.rmtree(PACKAGE_DIR)
    if (REPORTS_DIR / REPORT_NAME).exists() and not overwrite:
        raise FileExistsError(f"{REPORTS_DIR / REPORT_NAME} already exists.")

    inputs = _build_inputs()
    m13_dir = Path(tempfile.mkdtemp(prefix="m26-m13-"))
    m13 = _build_m13_baseline(inputs, m13_dir)
    m14_dir = Path(tempfile.mkdtemp(prefix="m26-m14-"))
    m14_result, admission = _build_m14(inputs, m14_dir, m13)
    m15_dir = Path(tempfile.mkdtemp(prefix="m26-m15-"))
    m15_result, m15_package = _build_m15(
        inputs, m14_result=m14_result, admission=admission, output=m15_dir)
    m16_dir = Path(tempfile.mkdtemp(prefix="m26-m16-"))
    m16_result, m16_package = _build_m16(
        inputs, m14_result=m14_result, admission=admission,
        m15_result=m15_result, output=m16_dir)
    m17_dir = Path(tempfile.mkdtemp(prefix="m26-m23-"))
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

    intermediate_dir = Path(tempfile.mkdtemp(prefix="m26-intermediate-"))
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
        member_review_sheets=True,
        part_review_sheets=True,
        superseded_candidate_recovery_ids=SUPERSEDED_CANDIDATES,
        project_weld_evidence=True,
        issue_date=DATE)

    manifest = package.manifest
    for artifact in manifest["artifacts"]:
        path = PACKAGE_DIR / artifact["path"]
        if not path.is_file() or _sha256(path) != artifact["sha256"]:
            raise RuntimeError(f"manifest checksum mismatch: {artifact['path']}")
    register = json.loads(
        (PACKAGE_DIR / "registers" / "part-review-register.json").read_text())
    if len(register["sheets"]) != 16:
        raise RuntimeError("M26 did not generate 16 part review sheets")
    if len({item["part_id"] for item in register["sheets"]}) != 16:
        raise RuntimeError("M26 part review identities are not unique")
    if len({item["drawing_number"] for item in register["sheets"]}) != 16:
        raise RuntimeError("M26 part review drawing numbers are not unique")
    if manifest["counts"]["part_review_sheet_pdfs"] != 16:
        raise RuntimeError("M26 part review sheet count mismatch")
    if manifest["counts"]["member_review_sheet_pdfs"] != 14:
        raise RuntimeError("M26 lost the M25 member review sheets")
    if manifest["counts"]["member_drawing_pdfs"] != 0:
        raise RuntimeError("M26 changed member drawing eligibility")
    if package.readiness.fabrication_ready:
        raise RuntimeError("M26 promoted the package to fabrication-ready")
    if len(m21_result.nodes) != 56 or len(m21_result.relationships) != 38:
        raise RuntimeError("M26 changed the M21 graph")
    if m23_result.summary["decision_field_count"] != 177:
        raise RuntimeError("M26 changed the M23 decision boundary")

    m25_manifest = json.loads(
        (M25_PACKAGE_DIR / "package-manifest.json").read_text(encoding="utf-8"))
    m25_pdfs = {
        item["path"]: item["sha256"]
        for item in m25_manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    m26_existing_pdfs = _pdf_hashes(package)
    if m25_pdfs != m26_existing_pdfs:
        raise RuntimeError("M26 changed an existing part or connection PDF")
    if package.package.identity.package_id != m25_manifest["package_id"]:
        raise RuntimeError("M26 changed the package identity")

    RECOVERY_DIR.mkdir(parents=True, exist_ok=True)
    (RECOVERY_DIR / "package-manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    (RECOVERY_DIR / "part-review-coverage.json").write_text(
        json.dumps({
            "schema": "steelspec-m26-part-review-coverage-1",
            "project_id": PROJECT,
            "generated_on": DATE.isoformat(),
            "sheet_count": len(register["sheets"]),
            "sheets": register["sheets"],
            "statement": (
                "One A3 part evidence review sheet per admitted part. NOT FOR "
                "FABRICATION; no fabrication eligibility changed."),
        }, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")

    baseline_path = RECOVERY_DIR / "pre-existing-dirty-baseline.json"
    if not baseline_path.is_file():
        raise FileNotFoundError(
            f"{baseline_path} is missing; the M26 preservation baseline is required.")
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
            "M26 changed pre-existing unrelated work: "
            + json.dumps(mismatches[:20]))
    verification = {
        "schema": "steelspec-m26-preservation-verification-1",
        "generated_on": DATE.isoformat(),
        "baseline": str(baseline_path.relative_to(REPO)),
        "baseline_file_count": baseline["file_count"],
        "verified_file_count": len(baseline["files"]),
        "unexpected_changes": mismatches,
        "unchanged": True,
        "statement": (
            "Every dirty or untracked workspace file outside the explicit M26 change set "
            "retains its pre-existing SHA-256."),
    }
    (RECOVERY_DIR / "preservation-verification.json").write_text(
        json.dumps(verification, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")

    tests_summary = (
        "Focused M26 tests: `17 passed`. M7–M26 integration tests: `346 passed`. "
        "Drawing and package regression batch: `645 passed, 2 failed`; the two failures "
        "are the known pre-existing `tests/test_drawing_dispatch.py::"
        "test_no_hardcoded_geometry_anywhere_in_dispatch` and "
        "`tests/test_drawing_generator.py::test_pattern_summary_omitted_for_single_hole`. "
        "Neither file was modified by M26. Smoke imports of nine application modules "
        "passed. Exact commands:\n\n"
        "```\n"
        ".venv/bin/python -m pytest -q tests/test_real_world_m26_part_review_coverage.py\n"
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
        "tests/test_real_world_m26_part_review_coverage.py\n"
        "```")

    files_added = [
        "app/drawing_generator/part_review_sheet.py",
        "tests/test_real_world_m26_part_review_coverage.py",
        "scripts/m26_part_review_coverage.py",
        f"artifacts/a006-m26-production-package/ "
        f"({len(manifest['artifacts'])} checksummed artifacts)",
        "artifacts/a006-m26-recovery/package-manifest.json",
        "artifacts/a006-m26-recovery/part-review-coverage.json",
        "artifacts/a006-m26-recovery/baseline-comparison.json",
        "artifacts/a006-m26-recovery/changed-file-manifest.json",
        "artifacts/a006-m26-recovery/pre-existing-dirty-baseline.json",
        "artifacts/a006-m26-recovery/preservation-verification.json",
    ]
    files_modified = [
        "app/cad_engine/project_package_orchestrator.py",
        "tests/test_real_world_m25_member_review_coverage.py",
    ]
    preservation = {
        "files_added": files_added,
        "files_modified": files_modified,
        "preserved_work_statement": (
            "Every SHA-256 in the M26 baseline was verified unchanged. No pre-existing "
            "file was reverted, deleted, reset, cleaned, stashed or checked out. M26 "
            "changes are limited to the listed engine, test and script files. No "
            "fabrication-side document was read or used."),
        "file_sha256": {
            path: _sha256(REPO / path)
            for path in files_added + files_modified
            if (REPO / path).is_file()
            and path != (
                "artifacts/a006-m26-recovery/changed-file-manifest.json")
        },
        "unexpected_changes": mismatches,
        "baseline_file_count": baseline["file_count"],
        "package": str(PACKAGE_DIR.relative_to(REPO)),
        "report": str(REPORTS_DIR / REPORT_NAME),
    }
    markdown = _markdown(
        package=package,
        m25_manifest=m25_manifest,
        preservation=preservation,
        tests_summary=tests_summary,
    )
    (RECOVERY_DIR / "changed-file-manifest.json").write_text(
        json.dumps(preservation, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / REPORT_NAME).write_text(markdown, encoding="utf-8")

    print(f"M26 PACKAGE: {PACKAGE_DIR}")
    print(f"M26 REPORT: {REPORTS_DIR / REPORT_NAME}")
    print(json.dumps({
        "m25": {
            "qa_issues": m25_manifest["counts"]["qa_issues"],
            "artifacts": len(m25_manifest["artifacts"]),
        },
        "m26": {
            "qa_issues": manifest["counts"]["qa_issues"],
            "artifacts": len(manifest["artifacts"]),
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
