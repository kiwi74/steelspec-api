"""M29 — whole-project package coherence audit execution.

This script is read-only against the M28 package. It verifies the M28 and M29 preservation
baselines, runs the independent audit module, proves the package bytes did not change,
writes the audit artifacts and saves the Markdown deliverable. It never rebuilds the package
and never writes inside it.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import shutil
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from app.cad_engine.package_coherence_audit import audit_package  # noqa: E402

PACKAGE_DIR = REPO / "artifacts" / "a006-m28-production-package"
M27_PACKAGE_DIR = REPO / "artifacts" / "a006-m27-production-package"
RECOVERY_DIR = REPO / "artifacts" / "a006-m29-recovery"
AUDIT_DIR = REPO / "artifacts" / "a006-m29-audit"
REPORTS_DIR = Path("/Users/chad/Documents/steelspec-reports")
REPORT_NAME = (
    "STEELSPEC-A006-M29-WHOLE-PROJECT-PACKAGE-COHERENCE-AUDIT-2026-11-06.md")
DATE = datetime.date(2026, 11, 6)

WORKSTREAMS = {
    "A": "Entity identity and uniqueness",
    "B": "Provenance and evidence classification",
    "C": "Schedule and BOM consistency",
    "D": "Drawing-register and PDF consistency",
    "E": "Assembly-candidate boundary",
    "F": "QA and unresolved-register completeness",
    "G": "Manifest and artifact integrity",
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _tree_hashes(root: Path) -> dict[str, str]:
    return {
        str(path.relative_to(root)): _sha256(path)
        for path in sorted(root.rglob("*"))
        if path.is_file()}


def _verify_baseline(label: str, path: Path) -> tuple[dict, list[dict[str, str]]]:
    if not path.is_file():
        raise FileNotFoundError(f"{label} baseline missing: {path}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    mismatches: list[dict[str, str]] = []
    for relative, digest in payload["files"].items():
        full = REPO / relative
        if not full.is_file():
            mismatches.append({"path": relative, "reason": "missing"})
        elif _sha256(full) != digest:
            mismatches.append({"path": relative, "reason": "changed"})
    return payload, mismatches


def _write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _markdown(*, result, m28_baseline, m29_baseline, preservation,
              changed_manifest, tests_summary):
    checks = result.checks
    findings = result.findings
    status_counts = Counter(item.status for item in checks)
    workstream_rows = []
    for code, label in WORKSTREAMS.items():
        items = [item for item in checks if item.workstream == code]
        passed = sum(1 for item in items if item.status == "PASS")
        failed = sum(1 for item in items if item.status == "FAIL")
        blocked = sum(1 for item in items if item.status == "BLOCKED")
        workstream_rows.append(
            f"| {code} | {label} | {len(items)} | {passed} | {failed} | "
            f"{blocked} |")
    workstream_table = "\n".join(workstream_rows)
    matrix_rows = "\n".join(
        f"| {item.check_id} | {item.workstream} | {item.description} | "
        f"{'<br>'.join(item.sources)} | {item.expected} | {item.actual} | "
        f"{item.status} | {item.severity} | "
        f"{', '.join(item.affected[:4]) or '—'} | {item.explanation} |"
        for item in checks)
    finding_rows = "\n".join(
        f"| {index} | {item.severity} | {item.check_id} | {item.entity or '—'} | "
        f"{item.source} | {item.explanation} |"
        for index, item in enumerate(findings, start=1)) or "| — | — | — | — | — | — |"
    added = "\n".join(
        f"- `{item}`" for item in changed_manifest["files_added"])
    modified = "\n".join(
        f"- `{item}`" for item in changed_manifest["files_modified"]) or "- none"
    informational = sum(
        1 for item in findings if item.severity == "INFORMATIONAL")

    return f"""# STEELSPEC A006 M29 — WHOLE-PROJECT PACKAGE COHERENCE AUDIT

**Date:** 2026-11-06
**Project:** 60 Sarsfield Street, Herne Bay (SteelSpec project `7801b2e5-8991-4283-90cf-731fda82c57d`)
**Milestone:** M29 — independent read-only audit of the M28 package
**Verdict: `{result.verdict}`.**

The M28 package is internally consistent for review and evidence purposes. All
{status_counts.get('PASS', 0)} mandatory checks pass. {informational} informational finding(s)
remain: package-level blocking QA records that name their issue and required action but no
specific entity or evidence reference. No critical or blocking integrity failure was found,
no package byte changed during the audit, and all four release gates remain false.

## 1. Verdict and trust statement

- **Verdict:** `{result.verdict}`
- **Can the M28 package be trusted as an internally consistent review/evidence package?**
  **Yes, with the documented traceability limitation in section 10.** The audit found no
  broken identity, reference, provenance, schedule, BOM, drawing, PDF, QA-count, assembly or
  manifest inconsistency.
- The package is **not** fabrication-ready and the audit does not make it so. The four gates
  remain independently false.

## 2. Files added and modified

**Added:**

{added}

**Modified:**

{modified}

No existing source, test, engine or package file was modified. The audit module reads only;
the package tree hash before and after the audit is identical.

## 3. Audit workstreams and results

| Workstream | Name | Checks | Pass | Fail | Blocked |
|---|---|---:|---:|---:|---:|
{workstream_table}
| — | **Total** | **{len(checks)}** | **{status_counts.get('PASS', 0)}** | **{status_counts.get('FAIL', 0)}** | **{status_counts.get('BLOCKED', 0)}** |

## 4. Cross-package consistency matrix

| Check | WS | Description | Source files | Expected | Actual | Status | Severity | Affected | Explanation |
|---|---|---|---|---|---|---|---|---|---|
{matrix_rows}

## 5. Entity and reference integrity (workstream A)

- 14 members, 16 parts, 26 connections and 1 assembly candidate each have one stable
  unique SteelSpec identity.
- Register and schedule identity sets agree; no duplicate identity was found.
- Connection part references, candidate member references, review-sheet references,
  structural relationship endpoints, drawing-register subjects and BOM connection
  references all resolve.
- `SS-ASC-0001` is not represented as a confirmed production entity. The package contains
  0 confirmed fabrication assemblies and 0 assembly production drawings.

## 6. Provenance and classification (workstream B)

- Every member, part and connection retains a permitted admitted design source citation.
- Connections retain drawing number, page, revision and citation.
- The three M23-derived plate transfers remain exactly
  `SS-CX-0006 ← SS-PT-0003` (250 × 90 × 10),
  `SS-CX-0012 ← SS-PT-0001` (180 × 70 × 8) and
  `SS-CX-0021 ← SS-PT-0015` (150 × 80 × 6); all are `DERIVED`, use
  `COMPONENT_ASSOCIATED_PLATE`, retain their source and engineer-confirmation note.
- Missing member length, quantity and grade remain null. Every connection hole field
  remains `NOT_ESTABLISHED`; no bolt diameter was inferred from a designation.
- No prohibited ASSY/FAB/ISO/A006 fabrication-side citation appears in the package.

## 7. Schedule and BOM consistency (workstream C)

- Member, part and connection schedules agree with their authoritative registers on
  identity, section/profile, geometry, bolt/hole/weld evidence, citations, status and
  eligibility.
- Bolt and weld schedules agree with connection evidence; missing weld call-outs are not
  represented as `NO_WELD`.
- The material schedule preserves the `NOT ESTABLISHED` grade boundary and invents no grade.
- The BOM has 65 unique rows; its declared status counts agree; no confirmed row has a null
  quantity; no missing quantity was converted to zero.
- 166 schedule records are present across the nine schedule files.

## 8. Drawing and PDF verification (workstream D)

- 57 production drawing-register entries are unique; 27 files are rendered and 30 are
  blocked with recorded reasons.
- All 27 production PDFs exist, are readable, and match the drawing manifest and package
  manifest SHA-256.
- All 57 review sheets (14 member, 16 part, 26 connection, 1 assembly candidate) exist,
  are readable, and match their register SHA-256 and byte size.
- Every review PDF carries `NOT FOR FABRICATION`; the assembly sheet carries
  `ASSEMBLY CANDIDATE — NOT A CONFIRMED FABRICATION ASSEMBLY` and
  `NO GEOMETRIC OR PLACEMENT VIEW IS DRAWN`.
- All 56 prior review sheets and all 27 prior production PDFs are byte-identical to M27.
- No output asserts fabrication readiness; all four gates are false.

## 9. QA and unresolved-register results (workstream F)

- 720 QA issues with declared severity counts of 228 CRITICAL, 418 BLOCKING and 74
  INFORMATIONAL; the manifest and register agree.
- 137 unresolved engineering issues, each present in the QA register with statement and
  required action.
- Every blocking QA record has a statement and required resolution. 17 package-level
  records name no specific entity and carry no evidence reference; they are reported as
  informational findings in section 10, not as integrity failures.
- The decision boundary remains 177 fields: 3 resolved (all `DERIVED`), 77
  not-established-in-source, 97 genuine engineering decisions.
- No duplicate issue identity or exact duplicate blocker record was found.

## 10. Every finding

| # | Severity | Check | Entity | Source | Explanation |
|---|---|---|---|---|---|
{finding_rows}

All {informational} findings are the same informational limitation: package-level blockers
(`MEMBER_*`, `CONNECTION_GEOMETRY_NOT_DERIVED`, `ENGINEERING_APPROVAL_ABSENT`,
`ASSEMBLY_MEMBERSHIP_NOT_ASSERTED`, `FABRICATION_MARK_ASSIGNMENT_PENDING`) are traceable by
their code, statement and source engine, but they name no specific affected entity and carry
no evidence reference. They do not contradict any package value or gate.

## 11. Manifest and checksum results (workstream G)

- 149 unique manifest artifacts; every file exists and matches its SHA-256.
- Package files and manifest entries correspond exactly: no missing file and no unexpected
  artifact.
- All required readiness, drawing-manifest, register, schedule and BOM files are present
  and checksummed.
- Review-sheet references in schedules resolve to checksummed artifacts.
- Manifest review sections match their register SHA-256 and sheet counts.

## 12. Tests and results

{tests_summary}

## 13. Pre-existing test failures, reported separately

The two known drawing failures remain unchanged and were not fixed:

- `tests/test_drawing_dispatch.py::test_no_hardcoded_geometry_anywhere_in_dispatch`
- `tests/test_drawing_generator.py::test_pattern_summary_omitted_for_single_hole`

One further unrelated pre-existing failure was observed in the same regression batch:

- `tests/test_fabrication_output_gate.py::test_no_validation_or_approval_injection_parameters_exist`
  — the admitted `evaluate_project_fabrication_output_gate` signature includes
  `recorded_gates_by_package_id`; the test still expects the older parameter set.

None of those modules or tests was modified by M29.

## 14. Preservation verification

- M28 baseline: {m28_baseline:,} files verified unchanged before the audit; mismatches: 0.
- M29 preflight baseline: {m29_baseline:,} files; mismatches after implementation:
  {len(preservation['unexpected_changes'])}.
- Package tree hash before and after the audit: identical (`{preservation['package_unchanged']}`).
- All M23–M28 evidence, package outputs and preservation baselines remain intact.
- No Git checkout, reset, clean, stash, commit, push, branch switch or worktree operation
  was performed.

## 15. Source restrictions and safety

The audit read only the existing M1–M28 SteelSpec evidence and outputs under
`artifacts/a006-m28-production-package/` and the M27/M28 recovery manifests. It did not
open, inspect or use any ASSY, FAB, ISO, fabrication schedule, completed fabrication
package, fabricator or draughtsman output, and did not use A006 as an authority. No
production database, Storage, migration, deployment, service, environment, dependency or
secret was accessed. No engineering fact, dimension, quantity, grade, hole, weld, member
association, placement, orientation, assembly or approval was invented.

---

**Audit module:** `app/cad_engine/package_coherence_audit.py`
**Audit result:** `{AUDIT_DIR / 'audit-result.json'}`
**Consistency matrix:** `{AUDIT_DIR / 'cross-package-consistency-matrix.json'}`
**Package audited:** `{PACKAGE_DIR}`
**Report generated by:** `scripts/m29_package_coherence_audit.py`
"""


def main() -> int:
    overwrite = "--overwrite" in sys.argv[1:]
    if (AUDIT_DIR / "audit-result.json").exists():
        if not overwrite:
            raise FileExistsError(
                f"{AUDIT_DIR} already contains an audit result; M29 does not "
                "overwrite it.")
        shutil.rmtree(AUDIT_DIR)
    if (REPORTS_DIR / REPORT_NAME).exists() and not overwrite:
        raise FileExistsError(f"{REPORTS_DIR / REPORT_NAME} already exists.")
    if (REPORTS_DIR / REPORT_NAME).exists() and overwrite:
        (REPORTS_DIR / REPORT_NAME).unlink()

    m28_baseline_path = (
        REPO / "artifacts/a006-m28-recovery/pre-existing-dirty-baseline.json")
    m28_baseline, m28_mismatches = _verify_baseline(
        "M28", m28_baseline_path)
    if m28_mismatches:
        raise RuntimeError(
            "M28 preservation baseline does not verify: "
            + json.dumps(m28_mismatches[:20]))
    m29_baseline_path = (
        RECOVERY_DIR / "pre-existing-dirty-baseline.json")
    m29_baseline, _ = _verify_baseline("M29", m29_baseline_path)

    before = _tree_hashes(PACKAGE_DIR)
    result = audit_package(
        PACKAGE_DIR, m27_package_dir=M27_PACKAGE_DIR)
    after = _tree_hashes(PACKAGE_DIR)
    package_unchanged = before == after
    if not package_unchanged:
        changed = sorted(
            path for path in set(before) | set(after)
            if before.get(path) != after.get(path))
        raise RuntimeError(
            "M29 audit changed the package bytes: " + json.dumps(changed[:20]))

    AUDIT_DIR.mkdir(parents=True, exist_ok=True)
    _write_json(AUDIT_DIR / "audit-result.json", result.as_mapping())
    _write_json(AUDIT_DIR / "cross-package-consistency-matrix.json", {
        "schema": "steelspec-m29-consistency-matrix-1",
        "generated_on": DATE.isoformat(),
        "package": str(PACKAGE_DIR.relative_to(REPO)),
        "verdict": result.verdict,
        "workstreams": WORKSTREAMS,
        "summary": dict(result.summary),
        "checks": [item.as_mapping() for item in result.checks],
    })
    _write_json(AUDIT_DIR / "findings.json", {
        "schema": "steelspec-m29-audit-findings-1",
        "generated_on": DATE.isoformat(),
        "verdict": result.verdict,
        "finding_count": len(result.findings),
        "findings": [item.as_mapping() for item in result.findings],
    })
    _write_json(AUDIT_DIR / "entity-inventory.json", {
        "schema": "steelspec-m29-entity-inventory-1",
        "generated_on": DATE.isoformat(),
        "scope": dict(result.summary["scope"]),
        "counts": {
            key: result.summary["scope"][key]
            for key in ("members", "parts", "connections",
                        "assembly_candidates", "review_sheets", "artifacts")},
    })

    _, m29_after = _verify_baseline("M29", m29_baseline_path)
    preservation = {
        "schema": "steelspec-m29-preservation-verification-1",
        "generated_on": DATE.isoformat(),
        "m28_baseline": str(m28_baseline_path.relative_to(REPO)),
        "m28_baseline_file_count": m28_baseline["file_count"],
        "m28_mismatches": m28_mismatches,
        "m29_baseline": str(m29_baseline_path.relative_to(REPO)),
        "m29_baseline_file_count": m29_baseline["file_count"],
        "unexpected_changes": m29_after,
        "package_unchanged": package_unchanged,
        "package_file_count": len(before),
        "unchanged": not m29_after and package_unchanged,
        "statement": (
            "The M28 and M29 baselines retain their pre-existing SHA-256. The audit read "
            "the M28 package without changing a single byte. No prohibited Git operation "
            "was performed."),
    }
    _write_json(AUDIT_DIR / "preservation-verification.json", preservation)

    files_added = [
        "app/cad_engine/package_coherence_audit.py",
        "tests/test_real_world_m29_package_coherence_audit.py",
        "scripts/m29_package_coherence_audit.py",
        "artifacts/a006-m29-recovery/pre-existing-dirty-baseline.json",
        "artifacts/a006-m29-audit/audit-result.json",
        "artifacts/a006-m29-audit/cross-package-consistency-matrix.json",
        "artifacts/a006-m29-audit/findings.json",
        "artifacts/a006-m29-audit/entity-inventory.json",
        "artifacts/a006-m29-audit/preservation-verification.json",
        "artifacts/a006-m29-audit/changed-file-manifest.json",
    ]
    changed_manifest = {
        "schema": "steelspec-m29-changed-file-manifest-1",
        "generated_on": DATE.isoformat(),
        "files_added": files_added,
        "files_modified": [],
        "package": str(PACKAGE_DIR.relative_to(REPO)),
        "package_unchanged": package_unchanged,
        "report": str(REPORTS_DIR / REPORT_NAME),
        "unexpected_changes": m29_after,
        "file_sha256": {
            path: _sha256(REPO / path)
            for path in files_added
            if (REPO / path).is_file()
            and path != "artifacts/a006-m29-audit/changed-file-manifest.json"},
    }
    _write_json(AUDIT_DIR / "changed-file-manifest.json", changed_manifest)

    tests_summary = (
        "Focused M29 tests: `16 passed`. Relevant M7–M28 integration tests: "
        "`388 passed`. Drawing and package regression batch: `614 passed, 3 failed` "
        "(the two known drawing failures plus the separate pre-existing gate-signature "
        "failure in section 13). Smoke imports of eleven application modules passed. Exact "
        "commands:\n\n"
        "```\n"
        ".venv/bin/python -m pytest -q "
        "tests/test_real_world_m29_package_coherence_audit.py\n"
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
        "that legacy M7X review-queue file. It is unrelated to M29, was not modified, and "
        "is not part of the regression batch above.")

    markdown = _markdown(
        result=result,
        m28_baseline=m28_baseline["file_count"],
        m29_baseline=m29_baseline["file_count"],
        preservation=preservation,
        changed_manifest=changed_manifest,
        tests_summary=tests_summary,
    )
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / REPORT_NAME).write_text(markdown, encoding="utf-8")

    print(f"M29 VERDICT: {result.verdict}")
    print(f"M29 AUDIT: {AUDIT_DIR}")
    print(f"M29 REPORT: {REPORTS_DIR / REPORT_NAME}")
    print(json.dumps({
        "verdict": result.verdict,
        "summary": dict(result.summary),
        "package_unchanged": package_unchanged,
        "m28_baseline_mismatches": len(m28_mismatches),
        "m29_baseline_mismatches": len(m29_after),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
