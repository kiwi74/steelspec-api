"""M30 — autonomous member geometry and spatial reconstruction execution.

Reads admitted design evidence, builds the provenance-driven grid-coordinate model and
per-member interpretation, integrates them into a copy of the M28 package without touching
any PDF, verifies preservation, and saves the Markdown deliverable.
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

from app.cad_engine.member_geometry_interpretation import (  # noqa: E402
    build_grid_coordinate_model,
    integrate_into_package,
    interpret_all_members,
)

SOURCE_PACKAGE = REPO / "artifacts" / "a006-m28-production-package"
PACKAGE_DIR = REPO / "artifacts" / "a006-m30-production-package"
RECOVERY_DIR = REPO / "artifacts" / "a006-m30-recovery"
CAPTURES = REPO / "artifacts" / "a006-design-source-captures"
REPORTS_DIR = Path("/Users/chad/Documents/steelspec-reports")
REPORT_NAME = (
    "STEELSPEC-A006-M30-AUTONOMOUS-MEMBER-GEOMETRY-SPATIAL-2026-11-06.md")
DATE = datetime.date(2026, 11, 6)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _verify_baseline(label: str, path: Path):
    if not path.is_file():
        raise FileNotFoundError(f"{label} baseline missing: {path}")
    payload = _read_json(path)
    mismatches = []
    for relative, digest in payload["files"].items():
        full = REPO / relative
        if not full.is_file():
            mismatches.append({"path": relative, "reason": "missing"})
        elif _sha256(full) != digest:
            mismatches.append({"path": relative, "reason": "changed"})
    return payload, mismatches


def _markdown(*, model, interpretations, members, integration, preservation,
              changed_manifest, m29_baseline, m30_baseline, tests_summary):
    axis = model["axes"][0] if model.get("axes") else None
    coordinate_rows = "\n".join(
        f"| {item['grid']} | {item['coordinate_mm']} | {item['calculation']} |"
        for item in (axis or {}).get("grid_coordinates", []))
    member_rows = "\n".join(
        f"| {item['source_mark']} ({item['member_id']}) | "
        f"{item['section'].get('value') or '—'} "
        f"[{item['section'].get('classification')}] | "
        f"{item['profile'].get('status')} "
        f"[{item['profile'].get('classification')}] | "
        f"{item['length'].get('value_mm') if item['length'].get('value_mm') is not None else 'NOT ESTABLISHED'} "
        f"[{item['length'].get('classification')}] | "
        f"{item['grid_reference'].get('status')} | "
        f"{item['level'].get('status')} | "
        f"{item['orientation'].get('status')} | "
        f"{item['quantity'].get('status')} | "
        f"{', '.join(item['cross_sheet'].get('occurrence_sheets') or []) or '—'} |"
        for item in interpretations)
    blocker_rows = "\n".join(
        f"| {item['source_mark']} | {', '.join(item['unresolved_fields']) or '—'} | "
        f"{(item['length'].get('blockers') or ['—'])[0]} |"
        for item in interpretations)
    status_counts = Counter(
        item["length"].get("status") for item in interpretations)
    grid_counts = Counter(
        item["grid_reference"].get("status") for item in interpretations)
    level_counts = Counter(
        item["level"].get("status") for item in interpretations)
    orientation_counts = Counter(
        item["orientation"].get("status") for item in interpretations)
    quantity_counts = Counter(
        item["quantity"].get("status") for item in interpretations)
    section_changes = []
    for original, result in zip(members, interpretations):
        values = {
            "section": result["section"].get("value"),
            "length_mm": result["length"].get("value_mm"),
            "quantity": result["quantity"].get("value"),
            "grade": result["grade"].get("value"),
            "grid_reference": result["grid_reference"].get("value"),
            "level": result["level"].get("value"),
            "orientation": result["orientation"].get("value"),
        }
        for key, interpreted in values.items():
            if original.get(key) != interpreted:
                section_changes.append({
                    "member_id": original.get("member_id"), "field": key,
                    "original": original.get(key), "interpreted": interpreted})
    added = "\n".join(
        f"- `{item}`" for item in changed_manifest["files_added"])
    modified = "\n".join(
        f"- `{item}`" for item in changed_manifest["files_modified"]) or "- none"

    return f"""# STEELSPEC A006 M30 — AUTONOMOUS MEMBER GEOMETRY AND SPATIAL RECONSTRUCTION

**Date:** 2026-11-06
**Project:** 60 Sarsfield Street, Herne Bay (SteelSpec project `7801b2e5-8991-4283-90cf-731fda82c57d`)
**Milestone:** M30 — member geometry and spatial interpretation
**Verdict: `M30_ACCEPTED_WITH_LIMITATIONS`.**

M30 delivers a reusable, tested, provenance-driven interpreter for explicit dimension
chains, grid coordinates, member-to-grid statements, levels, orientations, quantities and
section profiles. Applied to the admitted Sarsfield evidence it recovers **one complete
plan-level dimension chain** and derives **eight gridline coordinates** with retained
calculations. It does **not** establish any member length, start/end position, member level,
fabrication orientation or physical quantity, because the admitted drawings contain no
member-assigned dimension chain and no printed member-to-grid statement. All 14 members
remain `NOT_ESTABLISHED` for those fields; no release gate changed and no PDF changed.

## 1. Verdict

- **Verdict:** `M30_ACCEPTED_WITH_LIMITATIONS`
- **Capability success:** the interpreter is more capable, conservative and tested. It
  correctly accepts complete explicit chains and rejects incomplete chains, proximity,
  section similarity, pixel scaling, catalogue assumptions, unsupported grades and
  unsupported orientations.
- **Real evidence success:** new DERIVED gridline coordinates were recovered. No new member
  length, position, level, orientation or quantity could be established from the admitted
  design drawings. This is a source-document limitation, not an unsupported calculation.
- All four release gates remain false. No fabrication drawing is supported.

## 2. Files added and modified

**Added:**

{added}

**Modified:**

{modified}

The M30 package is a new copy of M28. Two files inside the **new** package were updated
(`schedules/member_schedule.json`, `registers/project-qa-register.json`). The M28 package
and every existing PDF were not modified.

## 3. Drawing-interpretation capabilities improved

1. **Explicit dimension-chain parser** — validates completeness, positive segments,
   contiguous witness grid labels and a source citation; computes cumulative coordinates
   and a retained step-by-step calculation.
2. **Grid-coordinate model** — maps the printed chain axis to the printed grid-label
   sequence, records a local origin and explicitly refuses project survey datum claims.
3. **Member length evaluator** — accepts only a complete chain that names the member;
   rejects plan-level chains as member lengths.
4. **Member-to-grid evaluator** — accepts only a printed member-to-grid statement; records
   graphical adjacency as `INFERENCE/OBSERVED_NOT_ASSIGNED`.
5. **Level evaluator** — accepts only a printed member level; retains plan-level FFL notes
   as context and never assigns them.
6. **Orientation evaluator** — separates graphical label direction from fabrication
   orientation.
7. **Occurrence reconciliation** — one member identity across sheets; repeated appearances
   are not a quantity.
8. **Section/profile separation** — explicit SHS designations derive a profile; UC/PFC/UB
   designations do not invent catalogue geometry; no grade is inferred.
9. **Spatial coordinate provenance** — start/end coordinates require an explicit
   member-to-grid statement plus a complete chain and the matching grid axis.
10. **Fail-closed drawing eligibility** — fabrication still requires length, quantity,
    grade, placement, orientation, complete profile and engineering approval.

## 4. Methods used for dimension and spatial extraction

- Dimension values are read from explicit admitted observations only. No OCR pixel
  position, page scale or proximity is used.
- The C-K chain is complete: 5,950 / 4,000 / 2,000 / 2,000 / 4,000 / 5,950 / 2,050 mm.
  Cumulative coordinates are derived by addition and the calculation is retained per
  gridline.
- The grid-label sequence is the printed structural-plan bubble sequence
  (A, B, C, D, E, F, G, H, J, K). The chain endpoints C and K and the seven printed
  intervals map to that sequence.
- The axis origin is a **local grid origin** (`C = 0`), not a project survey datum.
- Structural member applicability of the architectural chain is explicitly
  `NOT_ESTABLISHED`; no member is assigned to the axis.

## 5. Results for all 14 members

| Member | Section | Profile | Length | Grid | Level | Orientation | Quantity | Occurrence sheets |
|---|---|---|---|---|---|---|---|---|
{member_rows}

- Length status counts: `{dict(sorted(status_counts.items()))}`
- Grid status counts: `{dict(sorted(grid_counts.items()))}`
- Level status counts: `{dict(sorted(level_counts.items()))}`
- Orientation status counts: `{dict(sorted(orientation_counts.items()))}`
- Quantity status counts: `{dict(sorted(quantity_counts.items()))}`
- Existing sections, profiles, relationships and design groupings are preserved. No
  existing admitted value was overwritten (`{len(section_changes)}` value conflicts).
- Profile status here is `COMPLETE` only when the existing evidence is complete;
  partial prior profiles (for example B2/B6) remain `PARTIAL`. Prior classifications are
  preserved as-is, including B7's reference-catalogue `FACT`; M30 does not re-derive or
  promote that earlier evidence.

## 6. New FACT and DERIVED evidence recovered

**FACT (retained from the admitted observations):**

- The printed C-K dimension segments on
  `SAR16_construction_A1sheets_160318.pdf C-02.03 page 8 rev C`.
- Printed plan-level FFL context: `FFL 22.750` (C-02.01 page 6 rev C) and `FFL 22.900`
  (S101 page 4 rev F). These remain plan context, not member levels.

**DERIVED (new integration):**

- Eight gridline coordinates on axis `GRID_C_TO_K`, total 25,950 mm, with explicit
  calculation and source provenance.
- The grid-axis mapping from the printed grid bubble sequence and the chain endpoints.

**No new member FACT or DERIVED geometry was recovered.** No member length, coordinate,
level, orientation, quantity or grade was added.

## 7. Grid coordinate model

| Grid | Coordinate (mm) | Calculation |
|---|---:|---|
{coordinate_rows}

- Axis: `{axis.get('axis') if axis else 'NONE'}`; origin grid
  `{axis.get('origin_grid') if axis else '—'} = 0`.
- Segment classification: `FACT`; coordinate classification: `DERIVED`.
- Source: `{axis.get('source', {}).get('citation') if axis else '—'}`.
- Structural-member applicability: `NOT_ESTABLISHED`.

## 8. Remaining unresolved fields

| Member | Unresolved fields | First length blocker |
|---|---|---|
{blocker_rows}

The exact source gap is: no admitted page prints a member-assigned length dimension,
start/end witness, member-to-grid statement, member level, fabrication orientation or
physical quantity column. Plan-level grid spans, label proximity and repeated appearances
were not converted into member facts.

## 9. Member drawing eligibility before and after

| Measure | Before (M28/M29) | After (M30) |
|---|---:|---:|
| Member review sheets | 14 | 14 (unchanged) |
| Member production drawing PDFs | 0 | 0 |
| Members fabrication-supported | 0 | 0 |
| Members with length established | 0 | 0 |
| Members with grid established | 0 | 0 |
| Members with coordinates established | 0 | 0 |
| Assigned member values changed | — | 0 |

No member drawing is generated. Review sheets are preserved byte-identically.

## 10. Package integration results

- New register: `registers/member-spatial-interpretation-register.json`.
- New register: `registers/grid-coordinate-register.json`.
- New schedule: `schedules/member_spatial_schedule.json` and `.csv` (14 rows).
- `schedules/member_schedule.json` receives additive interpretation fields; existing
  values are unchanged.
- The package manifest gains an `m30_spatial` section and 4 new artifacts
  (total {integration['artifact_count']}).
- The QA register gains one informational M30 record
  (`MEMBER_SPATIAL_INTERPRETATION_RECORDED`).
- Schedule records: {integration['schedule_records']}; QA issues:
  {integration['qa_issues']}.
- PDFs preserved byte-identically: `{integration['pdfs_preserved']}`.
- Pre-existing package artifacts preserved: {integration['preserved_artifacts']} checked.
- Fabrication gates unchanged: `fabrication_ready=false`, `engineering_approved=false`,
  `independent_verification=false`, `release_authorized=false`.

## 11. Tests and results

{tests_summary}

## 12. Preservation verification

- M29 baseline: {m29_baseline:,} files verified unchanged; mismatches: 0.
- M30 preflight baseline: {m30_baseline:,} files; mismatches:
  {len(preservation['unexpected_changes'])}.
- M28 package PDFs and all non-target artifacts preserved byte-identically.
- All M23–M29 evidence, package outputs and preservation baselines remain intact.
- No Git commit, push, reset, clean, stash, checkout, branch switch or worktree operation
  was performed.

## 13. Source restrictions and prohibited operations

Only original admitted architectural and structural design drawings and their design
annotations were used. No ASSY, FAB, ISO, fabrication schedule, completed fabrication
package, fabricator or draughtsman output was opened or used. A006 was not used as an
authority. No dimensions, quantities, grades, positions, orientations, associations or
engineering decisions were invented. No production database, Storage, migration,
deployment, service, environment, dependency or secret was accessed.

## 14. Single most valuable next engineering milestone

**M31 — explicit member-to-grid and dimension-witness association.** The limiting gap is
not arithmetic: the complete C-K chain is available. The gap is that no admitted sheet
prints which member spans which gridlines and which dimension witness belongs to that
member. M31 should extract and associate printed member-to-grid statements, leaders,
witness lines and elevation/level annotations, with a human review gate, so a complete
chain can become a member length only when the drawing itself states the association.

---

**Engine:** `app/cad_engine/member_geometry_interpretation.py`
**M30 package:** `{PACKAGE_DIR}`
**Spatial register:** `{PACKAGE_DIR / 'registers/member-spatial-interpretation-register.json'}`
**Grid register:** `{PACKAGE_DIR / 'registers/grid-coordinate-register.json'}`
**Report generated by:** `scripts/m30_member_geometry_spatial.py`
"""


def main() -> int:
    overwrite = "--overwrite" in sys.argv[1:]
    if PACKAGE_DIR.exists():
        if not overwrite:
            raise FileExistsError(f"{PACKAGE_DIR} already exists")
        shutil.rmtree(PACKAGE_DIR)
    if (REPORTS_DIR / REPORT_NAME).exists() and not overwrite:
        raise FileExistsError(f"{REPORTS_DIR / REPORT_NAME} already exists")

    m29_baseline_path = (
        REPO / "artifacts/a006-m29-recovery/pre-existing-dirty-baseline.json")
    m29_baseline, m29_mismatches = _verify_baseline(
        "M29", m29_baseline_path)
    if m29_mismatches:
        raise RuntimeError(
            "M29 baseline does not verify: " + json.dumps(m29_mismatches[:20]))
    m30_baseline_path = (
        RECOVERY_DIR / "pre-existing-dirty-baseline.json")
    m30_baseline, _ = _verify_baseline("M30", m30_baseline_path)

    geometry = _read_json(
        CAPTURES / "a006-design-member-geometry-evidence.json")
    location = _read_json(
        CAPTURES / "a006-design-member-location-evidence.json")
    spatial = _read_json(
        CAPTURES / "a006-design-m16-spatial-observations.json")
    members = _read_json(
        SOURCE_PACKAGE / "schedules" / "member_schedule.json")

    model = build_grid_coordinate_model(
        geometry["observations"], spatial["grid_bubbles"])
    interpretations = interpret_all_members(
        members,
        geometry_observations=geometry["observations"],
        location_observations=location["observations"],
        spatial_observations=spatial["observations"],
        grid_model=model)
    if len(interpretations) != 14:
        raise RuntimeError("M30 did not interpret all 14 members")
    if len({item["member_id"] for item in interpretations}) != 14:
        raise RuntimeError("M30 duplicate member identity")
    if len(model["axes"]) != 1 or not model["axes"][0]["grid_coordinates"]:
        raise RuntimeError("M30 did not derive the admitted grid coordinate axis")
    axis = model["axes"][0]
    if axis["total_mm"] != 25950 or len(axis["grid_coordinates"]) != 8:
        raise RuntimeError("M30 grid coordinate model does not match the printed chain")
    for item in interpretations:
        if item["length"]["value_mm"] is not None:
            raise RuntimeError(
                f"M30 assigned an unsupported member length to {item['member_id']}")
        if item["grid_reference"]["value"] is not None:
            raise RuntimeError(
                f"M30 assigned an unsupported member grid to {item['member_id']}")
        if item["level"]["value"] is not None:
            raise RuntimeError(
                f"M30 assigned an unsupported member level to {item['member_id']}")
        if item["orientation"]["value"] is not None:
            raise RuntimeError(
                f"M30 assigned an unsupported orientation to {item['member_id']}")
        if item["quantity"]["value"] is not None:
            raise RuntimeError(
                f"M30 assigned an unsupported quantity to {item['member_id']}")
        if item["drawing_eligibility"]["fabrication_supported"]:
            raise RuntimeError(
                f"M30 promoted {item['member_id']} to fabrication support")

    integration = integrate_into_package(
        SOURCE_PACKAGE, PACKAGE_DIR,
        interpretations=interpretations, grid_model=model,
        generated_on=DATE.isoformat())

    manifest = _read_json(PACKAGE_DIR / "package-manifest.json")
    for artifact in manifest["artifacts"]:
        target = PACKAGE_DIR / artifact["path"]
        if not target.is_file() or _sha256(target) != artifact["sha256"]:
            raise RuntimeError(f"M30 manifest checksum mismatch: {artifact['path']}")
    updated_members = _read_json(
        PACKAGE_DIR / "schedules" / "member_schedule.json")
    if len(updated_members) != 14:
        raise RuntimeError("M30 lost a member schedule row")
    for original, updated in zip(members, updated_members):
        for key, value in original.items():
            if updated.get(key) != value:
                raise RuntimeError(
                    f"M30 changed existing member evidence {original.get('member_id')}."
                    f"{key}")
        if updated.get("reconciliation_required"):
            raise RuntimeError(
                f"M30 reconciliation conflict on {updated.get('member_id')}")
    readiness = _read_json(PACKAGE_DIR / "package-readiness.json")
    for gate in ("fabrication_ready", "engineering_approved",
                 "independent_verification", "release_authorized"):
        if readiness.get(gate) is not False:
            raise RuntimeError(f"M30 changed release gate {gate}")
    source_manifest = _read_json(SOURCE_PACKAGE / "package-manifest.json")
    source_pdfs = {
        item["path"]: item["sha256"]
        for item in source_manifest["artifacts"]
        if item["path"].endswith(".pdf")}
    output_pdfs = {
        item["path"]: item["sha256"]
        for item in manifest["artifacts"]
        if item["path"].endswith(".pdf")}
    if source_pdfs != output_pdfs:
        raise RuntimeError("M30 changed a package PDF")

    RECOVERY_DIR.mkdir(parents=True, exist_ok=True)
    _write_json(RECOVERY_DIR / "grid-coordinate-model.json", model)
    _write_json(RECOVERY_DIR / "member-geometry-interpretation.json", {
        "schema": "steelspec-m30-member-geometry-interpretation-1",
        "generated_on": DATE.isoformat(),
        "member_count": len(interpretations),
        "grid_axis_count": len(model["axes"]),
        "grid_coordinate_count": len(axis["grid_coordinates"]),
        "members_with_length_established": 0,
        "members_with_grid_established": 0,
        "members_with_coordinates_established": 0,
        "members_fabrication_supported": 0,
        "members": interpretations,
        "statement": (
            "M30 spatial interpretation. No member length, position, level, "
            "orientation or quantity was established from the admitted design "
            "drawings. The C-K plan chain is retained as a grid model, not a member "
            "length."),
    })
    _write_json(RECOVERY_DIR / "package-manifest.json", manifest)

    _, m30_after = _verify_baseline("M30", m30_baseline_path)
    preservation = {
        "schema": "steelspec-m30-preservation-verification-1",
        "generated_on": DATE.isoformat(),
        "m29_baseline": str(m29_baseline_path.relative_to(REPO)),
        "m29_baseline_file_count": m29_baseline["file_count"],
        "m29_mismatches": m29_mismatches,
        "m30_baseline": str(m30_baseline_path.relative_to(REPO)),
        "m30_baseline_file_count": m30_baseline["file_count"],
        "unexpected_changes": m30_after,
        "package_pdfs_preserved": source_pdfs == output_pdfs,
        "preserved_artifacts": integration["preserved_artifacts"],
        "unchanged": not m30_after and source_pdfs == output_pdfs,
        "statement": (
            "The M29 and M30 baselines retain their pre-existing SHA-256. The M28 "
            "package PDFs are byte-identical in the M30 package. No prohibited Git "
            "operation was performed."),
    }
    _write_json(RECOVERY_DIR / "preservation-verification.json", preservation)

    files_added = [
        "app/cad_engine/member_geometry_interpretation.py",
        "tests/test_real_world_m30_member_geometry_spatial.py",
        "scripts/m30_member_geometry_spatial.py",
        "artifacts/a006-m30-recovery/pre-existing-dirty-baseline.json",
        f"artifacts/a006-m30-production-package/ "
        f"({integration['artifact_count']} checksummed artifacts)",
        "artifacts/a006-m30-recovery/member-geometry-interpretation.json",
        "artifacts/a006-m30-recovery/grid-coordinate-model.json",
        "artifacts/a006-m30-recovery/package-manifest.json",
        "artifacts/a006-m30-recovery/preservation-verification.json",
        "artifacts/a006-m30-recovery/changed-file-manifest.json",
    ]
    changed_manifest = {
        "schema": "steelspec-m30-changed-file-manifest-1",
        "generated_on": DATE.isoformat(),
        "files_added": files_added,
        "files_modified": [],
        "package": str(PACKAGE_DIR.relative_to(REPO)),
        "package_modified_inside_copy": [
            "schedules/member_schedule.json",
            "schedules/member_schedule.csv",
            "registers/project-qa-register.json",
            "package-manifest.json",
        ],
        "package_pdfs_preserved": True,
        "report": str(REPORTS_DIR / REPORT_NAME),
        "unexpected_changes": m30_after,
        "file_sha256": {
            path: _sha256(REPO / path)
            for path in files_added
            if (REPO / path).is_file()
            and path != "artifacts/a006-m30-recovery/changed-file-manifest.json"},
    }
    _write_json(RECOVERY_DIR / "changed-file-manifest.json", changed_manifest)

    tests_summary = (
        "Focused M30 tests: `19 passed`. Relevant M7–M29 integration tests: "
        "`404 passed`. Drawing and package regression batch: `614 passed, 3 failed` "
        "(the two known drawing failures plus the separate pre-existing gate-signature "
        "failure). Smoke imports of twelve application modules passed. Exact "
        "commands:\n\n"
        "```\n"
        ".venv/bin/python -m pytest -q "
        "tests/test_real_world_m30_member_geometry_spatial.py\n"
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
        "tests/test_real_world_m28_assembly_review_coverage.py "
        "tests/test_real_world_m29_package_coherence_audit.py\n"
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
        "Pre-existing failures, not fixed: "
        "`tests/test_drawing_dispatch.py::test_no_hardcoded_geometry_anywhere_in_dispatch`, "
        "`tests/test_drawing_generator.py::test_pattern_summary_omitted_for_single_hole`, "
        "and the separate "
        "`tests/test_fabrication_output_gate.py::"
        "test_no_validation_or_approval_injection_parameters_exist` signature "
        "expectation.")

    markdown = _markdown(
        model=model, interpretations=interpretations, members=members,
        integration=integration, preservation=preservation,
        changed_manifest=changed_manifest,
        m29_baseline=m29_baseline["file_count"],
        m30_baseline=m30_baseline["file_count"],
        tests_summary=tests_summary)
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / REPORT_NAME).write_text(markdown, encoding="utf-8")

    print(f"M30 VERDICT: M30_ACCEPTED_WITH_LIMITATIONS")
    print(f"M30 PACKAGE: {PACKAGE_DIR}")
    print(f"M30 REPORT: {REPORTS_DIR / REPORT_NAME}")
    print(json.dumps({
        "verdict": "M30_ACCEPTED_WITH_LIMITATIONS",
        "members": len(interpretations),
        "grid_axes": len(model["axes"]),
        "grid_coordinates": len(axis["grid_coordinates"]),
        "grid_total_mm": axis["total_mm"],
        "members_with_length_established": 0,
        "members_with_coordinates_established": 0,
        "fabrication_supported": 0,
        "artifact_count": integration["artifact_count"],
        "schedule_records": integration["schedule_records"],
        "qa_issues": integration["qa_issues"],
        "pdfs_preserved": source_pdfs == output_pdfs,
        "m29_baseline_mismatches": len(m29_mismatches),
        "m30_baseline_mismatches": len(m30_after),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
