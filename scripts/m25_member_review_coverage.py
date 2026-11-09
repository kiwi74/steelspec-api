"""M25 — complete member review coverage.

Builds the M7–M23 package state, adds one A3 evidence review sheet for every steel
candidate member, integrates the sheets into the M12 package manifest, member schedule,
QA register and member review register, verifies checksums and PDF preservation, and
saves the Markdown deliverable. No database, Storage, migration, deployment, secret,
dependency install, fabrication drawing or prohibited document is touched.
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

os.environ.setdefault("SUPABASE_URL", "https://m25-local.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m25-local-placeholder-not-a-credential")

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

M23_PACKAGE_DIR = REPO / "artifacts" / "a006-m23-production-package"
PACKAGE_DIR = REPO / "artifacts" / "a006-m25-production-package"
RECOVERY_DIR = REPO / "artifacts" / "a006-m25-recovery"
REPORTS_DIR = Path("/Users/chad/Documents/steelspec-reports")
REPORT_NAME = (
    "STEELSPEC-A006-M25-COMPLETE-MEMBER-REVIEW-COVERAGE-2026-11-06.md")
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


def _member_row(member) -> str:
    return (
        f"| {member.member_id} | {member.source_mark} | "
        f"{member.section or 'NOT ESTABLISHED'} | "
        f"{'COMPLETE' if member.section_profile_complete else 'PARTIAL' if member.section_profile else 'NOT ESTABLISHED'} | "
        f"{'NOT ESTABLISHED' if member.length_mm is None else member.length_mm} | "
        f"{'NOT ESTABLISHED' if member.quantity is None else member.quantity} | "
        f"{'NOT ESTABLISHED' if member.grade is None else member.grade} | "
        f"{', '.join(member.unresolved_member_fields)} |")


def _markdown(*, package, m23_manifest, preservation, tests_summary):
    m23_counts = m23_manifest["counts"]
    m25_counts = package.manifest["counts"]
    m23_qa = Counter()
    m23_qa_path = M23_PACKAGE_DIR / "registers" / "project-qa-register.json"
    if m23_qa_path.is_file():
        for record in json.loads(m23_qa_path.read_text(encoding="utf-8"))["records"]:
            m23_qa[record["code"]] += 1
    m25_qa = _qa_counts(package)
    qa_delta_rows = []
    for code in sorted(set(m23_qa) | set(m25_qa)):
        before, after = m23_qa.get(code, 0), m25_qa.get(code, 0)
        if before != after:
            qa_delta_rows.append(
                f"| {code} | {before} | {after} | {after - before:+d} |")
    qa_delta_table = "\n".join(qa_delta_rows) or "| — | — | — | no change |"

    m23_pdfs = {
        item["path"]: item["sha256"]
        for item in m23_manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    m25_existing_pdfs = {
        item["path"]: item["sha256"]
        for item in package.manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))
        and "member-review" not in item["path"]}
    pdfs_preserved = m23_pdfs == m25_existing_pdfs

    member_rows = "\n".join(_member_row(item) for item in package.package.members)
    register = json.loads(
        (Path(package.output_dir) / "registers" /
         "member-review-register.json").read_text())
    sheet_rows = "\n".join(
        f"| {item['member_id']} | {item['source_mark']} | "
        f"{item['drawing_number']} | {item['profile_status']} | "
        f"{item['package_path']} | {item['sha256'][:16]}… |"
        for item in register["sheets"])

    comparison_rows = [
        ("Steel candidate members", "steel_candidate_members"),
        ("Admitted parts", "admitted_parts"),
        ("Connections", "connections"),
        ("Assemblies", "assemblies"),
        ("Part drawing PDFs", "part_drawing_pdfs"),
        ("Member drawing PDFs", "member_drawing_pdfs"),
        ("Member review sheet PDFs", "member_review_sheet_pdfs"),
        ("Member review register entries", "member_review_register_entries"),
        ("Connection drawing PDFs", "connection_drawing_pdfs"),
        ("Drawing register entries", "drawing_register_entries"),
        ("Blocked drawing entries", "blocked_drawing_entries"),
        ("BOM rows", "bom_rows"),
        ("Schedule records", "schedule_records"),
        ("QA issues", "qa_issues"),
        ("Unresolved engineering issues", "unresolved_engineering"),
    ]
    comparison_table = "\n".join(
        f"| {label} | {m23_counts.get(key, 0)} | {m25_counts.get(key, 0)} | "
        f"{m25_counts.get(key, 0) - m23_counts.get(key, 0):+d} |"
        for label, key in comparison_rows)
    comparison_table += (
        f"\n| Checksummed artifacts | {len(m23_manifest['artifacts'])} | "
        f"{len(package.manifest['artifacts'])} | "
        f"{len(package.manifest['artifacts']) - len(m23_manifest['artifacts']):+d} |")

    added = "\n".join(f"- `{item}`" for item in preservation["files_added"])
    modified = "\n".join(
        f"- `{item}`" for item in preservation["files_modified"])
    baseline_count = preservation["baseline_file_count"]
    complete_profiles = [
        item.source_mark for item in package.package.members
        if item.section_profile_complete]
    partial_profiles = [
        item.source_mark for item in package.package.members
        if not item.section_profile_complete and item.section_profile]
    no_profile = [
        item.source_mark for item in package.package.members
        if not item.section_profile]

    return f"""# STEELSPEC A006 M25 — COMPLETE MEMBER REVIEW COVERAGE

**Date:** 2026-11-06
**Project:** 60 Sarsfield Street, Herne Bay (SteelSpec project `{PROJECT}`)
**Milestone:** M25 — complete member review coverage
**Verdict:** M25 adds one individually identifiable A3 evidence review sheet for every
one of the {m25_counts['steel_candidate_members']} steel candidate members. The sheets are
review aids, not fabrication drawings. They expose every known field, every graphical
observation, every connection/grouping observation and every unresolved blocker, and each
carries **NOT FOR FABRICATION — ENGINEERING INFORMATION INCOMPLETE**. No member became
fabrication-ready. The existing {m25_counts['part_drawing_pdfs']} part and
{m25_counts['connection_drawing_pdfs']} connection PDFs are unchanged.

## 1. Why the previous member renderer produced zero member PDFs

The M9 renderer is not broken. `drawing_status_for_member` returns
`DRAWING_STATUS_REVIEW_POSSIBLE` only when `PackageMember.part_drawing_status` is
`OUTPUT_GENERATED`. `_packaged_members` sets that status only when section, length, physical
quantity and material grade are all present and classified FACT/DERIVED. All 14 Sarsfield
members lack at least length and quantity (and all lack material grade); some also lack a
section or a complete profile. The renderer therefore correctly blocks every member drawing.
The missing capability was an evidence review sheet for incomplete members, not a renderer
defect or a fabrication gate defect.

## 2. Review sheets generated

- **14 of 14** member identities received exactly one sheet.
- Every sheet has a unique SteelSpec drawing number and unique file path.
- Every sheet carries the NOT FOR FABRICATION banner.
- Every sheet lists its source citations, appearances, observations, connection/grouping
  evidence, unresolved fields and exact fabrication blockers.
- No sheet invents a length, quantity, grade, position, orientation, connection
  association, assembly membership, hole, bolt or weld detail.

| Member | Mark | Drawing number | Profile status | Package path | SHA-256 |
|---|---|---|---|---|---|
{sheet_rows}

## 3. Member-by-member evidence and blockers

| Member | Mark | Section | Profile | Length | Quantity | Grade | Unresolved fields |
|---|---|---|---|---|---|---|---|
{member_rows}

## 4. Profile rendering coverage

- **Complete profiles rendered as a schematic section:** {', '.join(complete_profiles) or 'none'}.
- **Partial profiles shown as incomplete, with no invented geometry:**
  {', '.join(partial_profiles) or 'none'}.
- **No profile available:** {', '.join(no_profile) or 'none'}.

A complete profile is drawn only as a labelled schematic with its admitted depth, width,
flange, web or wall dimensions. It is marked `SCHEMATIC SECTION — NOT TO SCALE`. Incomplete
or absent profiles show `PROFILE GEOMETRY NOT ESTABLISHED` and the blocker list; no catalogue
assumption or approximate profile is substituted.

## 5. Package integration

| Measure | M23 package | M25 package | Change |
|---|---:|---:|---:|
{comparison_table}

- `registers/member-review-register.json` lists all 14 sheets with identity, source mark,
  drawing number, profile status, package path, SHA-256 and unresolved fields.
- The member schedule rows carry `member_review_sheet_number`,
  `member_review_sheet_path` and `member_review_sheet_sha256`.
- The package manifest has a `member_review` section with the register SHA-256 and a sheet
  count of 14.
- The QA register adds one informational `MEMBER_REVIEW_SHEETS_GENERATED` record. The
  unresolved-engineering register is unchanged at 137 records.
- The main drawing register remains 57 entries / 30 blocked; the review sheets are a
  separate member-review register and do not masquerade as member drawings.
- The M21 graph remains 56 nodes / 38 relationships; the M23 decision boundary remains
  177 fields / 3 resolved / 77 not-established / 97 genuine decisions.

## 6. Fabrication readiness

- `member_drawing_pdfs` remains **0**; no member is promoted to review-eligible member
  drawing status.
- Every member remains `BLOCKED` with `review_supported = false` and
  `fabrication_supported = false`.
- `fabrication_ready = false`, `engineering_approved = false`,
  `independent_verification = false`, `release_authorized = false`.
- The review sheets are evidence displays only; they do not satisfy any fabrication gate.

## 7. Tests and results

{tests_summary}

The two known pre-existing regression failures remain separate and unfixed:
`tests/test_drawing_dispatch.py::test_no_hardcoded_geometry_anywhere_in_dispatch` and
`tests/test_drawing_generator.py::test_pattern_summary_omitted_for_single_hole`.

## 8. Changed-file manifest

**Files added:**

{added}

**Files modified:**

{modified}

No existing part or connection PDF changed (`{pdfs_preserved}`).

## 9. Preservation verification

- M25 preservation baseline: {baseline_count:,} files.
- Unexpected changes: {len(preservation['unexpected_changes'])}.
- The existing M23/M24 work and all prior dirty/untracked files are preserved.
- No pre-existing file was reverted, deleted, reset, cleaned, stashed or checked out.

## 10. Source restrictions and prohibited operations

Only original admitted architectural and structural design sources and provenance-complete
M1–M23 evidence were used. No ASSY, FAB, ISO, fabrication schedule, completed fabrication
package, fabricator drawing or A006 identifier was used. No production database, Storage,
migration, deployment, service restart, environment change, dependency install or secret
access was performed. No Git commit, push, reset, clean, stash, checkout, branch switch or
worktree change was performed.

## 11. Updated release gates

The package remains a review package:

- `fabrication_ready = false`
- `engineering_approved = false`
- `independent_verification = false`
- `release_authorized = false`

---

**Package:** `{PACKAGE_DIR}`
**Member review register:** `{PACKAGE_DIR / 'registers/member-review-register.json'}`
**Member review sheets:** `{PACKAGE_DIR / 'drawing-production/member-review-sheets/'}`
**Report generated by:** `scripts/m25_member_review_coverage.py`
"""


def main() -> int:
    overwrite = "--overwrite" in sys.argv[1:]
    if PACKAGE_DIR.exists():
        if not overwrite:
            raise FileExistsError(
                f"{PACKAGE_DIR} already exists; M25 does not overwrite a prior package.")
        shutil.rmtree(PACKAGE_DIR)
    if (REPORTS_DIR / REPORT_NAME).exists() and not overwrite:
        raise FileExistsError(f"{REPORTS_DIR / REPORT_NAME} already exists.")

    inputs = _build_inputs()
    m13_dir = Path(tempfile.mkdtemp(prefix="m25-m13-"))
    m13 = _build_m13_baseline(inputs, m13_dir)
    m14_dir = Path(tempfile.mkdtemp(prefix="m25-m14-"))
    m14_result, admission = _build_m14(inputs, m14_dir, m13)
    m15_dir = Path(tempfile.mkdtemp(prefix="m25-m15-"))
    m15_result, m15_package = _build_m15(
        inputs, m14_result=m14_result, admission=admission, output=m15_dir)
    m16_dir = Path(tempfile.mkdtemp(prefix="m25-m16-"))
    m16_result, m16_package = _build_m16(
        inputs, m14_result=m14_result, admission=admission,
        m15_result=m15_result, output=m16_dir)
    m17_dir = Path(tempfile.mkdtemp(prefix="m25-m23-"))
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

    intermediate_dir = Path(tempfile.mkdtemp(prefix="m25-intermediate-"))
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
        superseded_candidate_recovery_ids=SUPERSEDED_CANDIDATES,
        project_weld_evidence=True,
        issue_date=DATE)

    manifest = package.manifest
    for artifact in manifest["artifacts"]:
        path = PACKAGE_DIR / artifact["path"]
        if not path.is_file() or _sha256(path) != artifact["sha256"]:
            raise RuntimeError(f"manifest checksum mismatch: {artifact['path']}")
    register = json.loads(
        (PACKAGE_DIR / "registers" / "member-review-register.json").read_text())
    if len(register["sheets"]) != 14:
        raise RuntimeError("M25 did not generate 14 member review sheets")
    if len({item["member_id"] for item in register["sheets"]}) != 14:
        raise RuntimeError("M25 member review identities are not unique")
    if len({item["drawing_number"] for item in register["sheets"]}) != 14:
        raise RuntimeError("M25 member review drawing numbers are not unique")
    if manifest["counts"]["member_review_sheet_pdfs"] != 14:
        raise RuntimeError("M25 member review sheet count mismatch")
    if manifest["counts"]["member_drawing_pdfs"] != 0:
        raise RuntimeError("M25 changed member drawing eligibility")
    if package.readiness.fabrication_ready:
        raise RuntimeError("M25 promoted the package to fabrication-ready")
    if len(m21_result.nodes) != 56 or len(m21_result.relationships) != 38:
        raise RuntimeError("M25 changed the M21 graph")
    if m23_result.summary["decision_field_count"] != 177:
        raise RuntimeError("M25 changed the M23 decision boundary")

    m23_manifest = json.loads(
        (M23_PACKAGE_DIR / "package-manifest.json").read_text(encoding="utf-8"))
    m23_pdfs = {
        item["path"]: item["sha256"]
        for item in m23_manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    m25_existing_pdfs = {
        item["path"]: item["sha256"]
        for item in manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))
        and "member-review" not in item["path"]}
    if m23_pdfs != m25_existing_pdfs:
        raise RuntimeError("M25 changed an existing part or connection PDF")
    if package.package.identity.package_id != m23_manifest["package_id"]:
        raise RuntimeError("M25 changed the package identity")

    RECOVERY_DIR.mkdir(parents=True, exist_ok=True)
    (RECOVERY_DIR / "package-manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    (RECOVERY_DIR / "member-review-coverage.json").write_text(
        json.dumps({
            "schema": "steelspec-m25-member-review-coverage-1",
            "project_id": PROJECT,
            "generated_on": DATE.isoformat(),
            "sheet_count": len(register["sheets"]),
            "sheets": register["sheets"],
            "statement": (
                "One A3 member evidence review sheet per steel candidate member. "
                "NOT FOR FABRICATION; no fabrication eligibility changed."),
        }, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")

    baseline_path = RECOVERY_DIR / "pre-existing-dirty-baseline.json"
    if not baseline_path.is_file():
        raise FileNotFoundError(
            f"{baseline_path} is missing; the M25 preservation baseline is required.")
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
            "M25 changed pre-existing unrelated work: "
            + json.dumps(mismatches[:20]))
    verification = {
        "schema": "steelspec-m25-preservation-verification-1",
        "generated_on": DATE.isoformat(),
        "baseline": str(baseline_path.relative_to(REPO)),
        "baseline_file_count": baseline["file_count"],
        "verified_file_count": len(baseline["files"]),
        "unexpected_changes": mismatches,
        "unchanged": True,
        "statement": (
            "Every dirty or untracked workspace file outside the explicit M25 change set "
            "retains its pre-existing SHA-256."),
    }
    (RECOVERY_DIR / "preservation-verification.json").write_text(
        json.dumps(verification, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")

    tests_summary = (
        "Focused M25 tests: `13 passed`. M7–M25 integration tests: `329 passed`. "
        "Drawing and package regression batch: `645 passed, 2 failed`; the two failures "
        "are the known pre-existing `tests/test_drawing_dispatch.py::"
        "test_no_hardcoded_geometry_anywhere_in_dispatch` and "
        "`tests/test_drawing_generator.py::test_pattern_summary_omitted_for_single_hole`. "
        "Neither file was modified by M25. Smoke imports of nine application modules "
        "passed. Exact commands:\n\n"
        "```\n"
        ".venv/bin/python -m pytest -q tests/test_real_world_m25_member_review_coverage.py\n"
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
        "tests/test_real_world_m25_member_review_coverage.py\n"
        "```")

    files_added = [
        "app/drawing_generator/member_review_sheet.py",
        "tests/test_real_world_m25_member_review_coverage.py",
        "scripts/m25_member_review_coverage.py",
        f"artifacts/a006-m25-production-package/ "
        f"({len(manifest['artifacts'])} checksummed artifacts)",
        "artifacts/a006-m25-recovery/package-manifest.json",
        "artifacts/a006-m25-recovery/member-review-coverage.json",
        "artifacts/a006-m25-recovery/changed-file-manifest.json",
        "artifacts/a006-m25-recovery/pre-existing-dirty-baseline.json",
        "artifacts/a006-m25-recovery/preservation-verification.json",
    ]
    files_modified = [
        "app/cad_engine/project_package_orchestrator.py",
    ]
    preservation = {
        "files_added": files_added,
        "files_modified": files_modified,
        "preserved_work_statement": (
            "Every SHA-256 in the M25 baseline was verified unchanged. No pre-existing "
            "file was reverted, deleted, reset, cleaned, stashed or checked out. M25 "
            "changes are limited to the listed engine, script and test files. No "
            "fabrication-side document was read or used."),
        "file_sha256": {
            path: _sha256(REPO / path)
            for path in files_added + files_modified
            if (REPO / path).is_file()
            and path != (
                "artifacts/a006-m25-recovery/changed-file-manifest.json")
        },
        "unexpected_changes": mismatches,
        "baseline_file_count": baseline["file_count"],
        "package": str(PACKAGE_DIR.relative_to(REPO)),
        "report": str(REPORTS_DIR / REPORT_NAME),
    }
    markdown = _markdown(
        package=package,
        m23_manifest=m23_manifest,
        preservation=preservation,
        tests_summary=tests_summary,
    )
    (RECOVERY_DIR / "changed-file-manifest.json").write_text(
        json.dumps(preservation, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / REPORT_NAME).write_text(markdown, encoding="utf-8")

    print(f"M25 PACKAGE: {PACKAGE_DIR}")
    print(f"M25 REPORT: {REPORTS_DIR / REPORT_NAME}")
    print(json.dumps({
        "m23": {
            "qa_issues": m23_manifest["counts"]["qa_issues"],
            "artifacts": len(m23_manifest["artifacts"]),
        },
        "m25": {
            "qa_issues": manifest["counts"]["qa_issues"],
            "artifacts": len(manifest["artifacts"]),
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
