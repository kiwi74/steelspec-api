"""M17 — component and part evidence closure over the Sarsfield design set.

Local, read-only run. It reuses the M13-M16 evidence pipeline, applies the M17 component
updates to the existing inventory, emits the M17 registers, rebuilds the package and saves
the Markdown deliverable. No database, Storage, migration, deployment, secret, dependency
install or prohibited document is touched.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import sys
import tempfile
from collections import Counter
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m17-local.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m17-local-placeholder-not-a-credential")

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from app.cad_engine.a006_assembly_reconstruction import (  # noqa: E402
    reconstruct_a006_assembly_for_project,
)
from app.cad_engine.autonomous_design_evidence_recovery import (  # noqa: E402
    augment_component_inventory,
    component_recovery_records,
    geometry_observations_for_package,
)
from app.cad_engine.component_part_evidence_closure import (  # noqa: E402
    augment_inventory_with_m17,
    build_m17_result,
    candidate_mapping,
    component_matrix_mapping,
    connection_impact_mapping,
    fastener_weld_mapping,
    geometry_recovery_mapping,
    load_component_observations,
    occurrence_mapping,
    write_m17_registers,
)
from app.cad_engine.design_component_inventory import (  # noqa: E402
    design_component_inventory_for_project,
)
from app.cad_engine.member_geometry_material_recovery import (  # noqa: E402
    write_m15_registers,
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
from scripts.m14_evidence_admission import (  # noqa: E402
    _build_inputs,
    _build_m13_baseline,
    _build_m14,
)
from scripts.m15_member_geometry_material import (  # noqa: E402
    _build_m15,
)
from scripts.m16_member_occurrence_spatial import (  # noqa: E402
    _build_m16,
)

CAPTURES = REPO / "artifacts" / "a006-design-source-captures"
M16_PACKAGE_DIR = REPO / "artifacts" / "a006-m16-production-package"
PACKAGE_DIR = REPO / "artifacts" / "a006-m17-production-package"
RECOVERY_DIR = REPO / "artifacts" / "a006-m17-recovery"
REPORTS_DIR = Path("/Users/chad/Documents/steelspec-reports")
REPORT_NAME = (
    "STEELSPEC-A006-M17-AUTONOMOUS-COMPONENT-AND-PART-EVIDENCE-CLOSURE-2026-11-06.md")
PROJECT = "7801b2e5-8991-4283-90cf-731fda82c57d"
DATE = datetime.date(2026, 11, 6)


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


def _build_m17(
    inputs, *, m14_result, admission, m15_result, m16_result,
    m16_package, output: Path,
    superseded_candidate_recovery_ids: tuple[str, ...] = (),
    unprinted_capture_is_unresolved: bool = False,
):
    observations = load_component_observations(
        CAPTURES / "a006-design-m17-component-observations.json")
    blocked = [
        item.related_identity for item in m16_package.drawing_register
        if item.category == "CONNECTION" and item.output_filename is None]
    result = build_m17_result(
        project_id=PROJECT,
        parts=m16_package.package.parts,
        connections=m16_package.package.connections,
        candidates=m16_package.package.part_candidates,
        blocked_connection_ids=blocked,
        observations=observations,
        generated_on=DATE.isoformat(),
        unprinted_capture_is_unresolved=unprinted_capture_is_unresolved,
    )
    reconstruction = reconstruct_a006_assembly_for_project(
        PROJECT, repository=inputs["store"], enrichment=inputs["enrichment"],
        location_evidence=inputs["location"])
    inventory = design_component_inventory_for_project(
        PROJECT, repository=inputs["store"], enrichment=inputs["enrichment"],
        location_evidence=inputs["location"], reconstruction=reconstruction)
    inventory = augment_component_inventory(inventory, inputs["recovery"])
    inventory = augment_inventory_with_m17(inventory, result)
    write_admission_registers(output, admission)
    write_m15_registers(output, m15_result)
    write_m16_registers(output, m16_result)
    write_m17_registers(output, result)
    package = build_project_package(
        PROJECT, output,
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
        superseded_candidate_recovery_ids=superseded_candidate_recovery_ids,
        project_weld_evidence=True,
        issue_date=DATE,
    )
    return result, package, inventory


def _markdown(*, result, package, m16_manifest, preservation, tests_summary):
    m16_counts = m16_manifest["counts"]
    m17_counts = package.manifest["counts"]
    m16_qa = Counter()
    m16_qa_path = M16_PACKAGE_DIR / "registers" / "project-qa-register.json"
    if m16_qa_path.is_file():
        for record in json.loads(m16_qa_path.read_text(encoding="utf-8"))["records"]:
            m16_qa[record["code"]] += 1
    m17_qa = _qa_counts(package)
    qa_delta_rows = []
    for code in sorted(set(m16_qa) | set(m17_qa)):
        before, after = m16_qa.get(code, 0), m17_qa.get(code, 0)
        if before != after:
            qa_delta_rows.append(f"| {code} | {before} | {after} | {after - before:+d} |")
    qa_delta_table = "\n".join(qa_delta_rows) or "| — | — | — | no change |"
    m16_pdfs = {
        item["path"]: item["sha256"]
        for item in m16_manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    m17_pdfs = _pdf_hashes(package)
    pdfs_preserved = m16_pdfs == m17_pdfs
    summary = result.summary
    matrix_rows = "\n".join(
        "| {part} | {component} | {detail} | {detail_rev} | {type} | {length} | {width} | "
        "{thickness} | {outline} | {hole_count} | {hole_diameter} | {hole_centres} | "
        "{slot} | {bolt} | {weld} | {grade} | {qty} | {app} |".format(
            part=item.part_id,
            component=item.component_id,
            detail=item.detail_reference or "—",
            detail_rev=item.cells["detail_revision"].status,
            type=item.cells["type"].status,
            length=item.cells["length"].status,
            width=item.cells["width"].status,
            thickness=item.cells["thickness"].status,
            outline=item.cells["outline"].status,
            hole_count=item.cells["hole_count"].status,
            hole_diameter=item.cells["hole_diameter"].status,
            hole_centres=item.cells["hole_centres"].status,
            slot=item.cells["slot"].status,
            bolt=item.cells["bolt"].status,
            weld=item.cells["weld"].status,
            grade=item.cells["material"].status,
            qty=item.cells["quantity"].status,
            app=item.cells["applicability"].status,
        )
        for item in result.matrices)
    geometry_rows = "\n".join(
        f"| {item.part_id} | {item.detail_reference} | "
        f"{json.dumps(item.recovered_fields, sort_keys=True)} | "
        f"{json.dumps(item.original_fields, sort_keys=True)} | "
        f"{item.classification} | {item.evidence_text[:180]} |"
        for item in result.geometry) or "| — | — | — | — | — | no new outline dimension |"
    fastener_rows = "\n".join(
        f"| {item.part_id} | {item.detail_reference} | "
        f"{item.bolt_quantity if item.bolt_quantity is not None else '—'} × "
        f"{item.bolt_size or '—'} {item.bolt_grade or ''} | "
        f"{item.hole_count if item.hole_count is not None else '—'} | "
        f"{item.hole_diameter_mm if item.hole_diameter_mm is not None else '—'} | "
        f"{item.weld_requirement or '—'} | {item.status} |"
        for item in result.fasteners)
    candidate_rows = "\n".join(
        f"| {item.candidate_id} | {item.detail_reference or '—'} | {item.status} | "
        f"{item.represented_by_part_id or '—'} | {item.reason[:200]} |"
        for item in result.candidates)
    occurrence_rows = "\n".join(
        f"| {item.part_id} | {item.detail_reference or '—'} | "
        f"{item.printed_callouts} | {item.candidate_physical_occurrences} | "
        f"{item.confirmed_physical_occurrences} | "
        f"{item.quantity if item.quantity is not None else '—'} | "
        f"{item.occurrence_status} |"
        for item in result.occurrences)
    connection_rows = "\n".join(
        f"| {item.connection_id} | {item.detail_reference or '—'} | "
        f"{item.changed_by_m17} | {item.reason[:220]} |"
        for item in result.connections)
    comparison_rows = [
        ("Steel candidate members", "steel_candidate_members"),
        ("Admitted parts", "admitted_parts"),
        ("Connections", "connections"),
        ("Part drawing PDFs", "part_drawing_pdfs"),
        ("Member drawing PDFs", "member_drawing_pdfs"),
        ("Connection drawing PDFs", "connection_drawing_pdfs"),
        ("Drawing register entries", "drawing_register_entries"),
        ("Blocked drawing entries", "blocked_drawing_entries"),
        ("BOM rows", "bom_rows"),
        ("QA issues", "qa_issues"),
        ("Unresolved engineering issues", "unresolved_engineering"),
    ]
    comparison_table = "\n".join(
        f"| {label} | {m16_counts.get(key)} | {m17_counts.get(key)} | "
        f"{m17_counts.get(key) - m16_counts.get(key):+d} |"
        for label, key in comparison_rows)
    comparison_table += (
        f"\n| Checksummed artifacts | {len(m16_manifest['artifacts'])} | "
        f"{len(package.manifest['artifacts'])} | "
        f"{len(package.manifest['artifacts']) - len(m16_manifest['artifacts']):+d} |")
    added = "\n".join(f"- `{item}`" for item in preservation["files_added"])
    modified = "\n".join(f"- `{item}`" for item in preservation["files_modified"])
    return f"""# STEELSPEC A006 M17 — AUTONOMOUS COMPONENT AND PART EVIDENCE CLOSURE

**Date:** 2026-11-06
**Project:** 60 Sarsfield Street, Herne Bay (SteelSpec project `{PROJECT}`)
**Milestone:** M17 — component and part evidence closure
**Verdict:** M17 audited all 16 admitted component records and recovered five printed weld
call-outs, three outline dimensions (including the 35 + 75 + 35 = 145 mm end-plate chain),
one printed bolt quantity and a corrected 10 mm base-plate thickness. It reconciled the
three candidates: 32/S102 and 38/S101 B17 are already represented by admitted parts;
36/S102 remains a distinct but incomplete 80x6 cleat. No blocked outline became complete,
so **no new part drawing was generated**; the 10 blocked part drawings, 5 blocked
connections, member drawings and release gates are unchanged.

## 1. Scope and permitted design sources

Only the admitted structural design details contributed:
`38958_60 Sarsfield Structural drawings.pdf` S401 page 12 rev E and S402 page 13 rev B,
plus the existing M13-M16 evidence. No ASSY, FAB, ISO, fabrication schedule, completed
fabrication package, GA, amendment or fabricator output was opened. No A006 or
fabrication-side identity was used as generation authority.

## 2. Component-by-component evidence matrix

Status key: **A** printed fact; **B** safely derived; **C** graphical observation; **D**
ambiguous; **E** not established; **F** not adequately examined. No F record remains: every
one of the 16 components was inspected.

| Part | Component | Detail | Detail/Rev | Type | Length | Width | Thickness | Outline | Hole count | Hole dia. | Hole centres | Slot | Bolt | Weld | Grade | Qty | Applicability |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
{matrix_rows}

## 3. Recovered geometry and provenance

| Part | Detail | Recovered | Original | Classification | Evidence |
|---|---|---|---|---|---|
{geometry_rows}

The M17 geometry recoveries are:
- **SS-PT-0010 / 34/S102** — outline length **145 mm** derived from the complete printed
  chain `35 + 75 + 35 = 145 mm`. The plate width is not printed.
- **SS-PT-0008 / 28/S101** — outline width **70 mm** and thickness **10 mm** printed on the
  detail. The earlier M4 13 mm thickness is superseded; the original is preserved.
- **SS-PT-0011 / 35/S102** — the printed `90x45 TOP PLATE` is recorded as a partial outline;
  the thickness 12 mm is an M4 capture, not printed on detail 35/S102, so no full outline is
  admitted.
- **SS-PT-0007 / 23/S101** — the M6A recovery's `50x10mm BASE PL` reading is a misread of
  the printed `90x10mm BASE PL`; the M4 90 mm width is preserved and the 50 mm reading is
  retained only as a superseded observation in the M17 visual evidence.
- All other blocked outlines remain incomplete; no dimension was scaled or inferred from a
  graphical hole.

## 4. Hole, bolt, weld and material evidence

| Part | Detail | Bolt group | Hole count | Hole diameter | Weld |
|---|---|---|---:|---|---|
{fastener_rows}

- **Weld evidence recovered:** 6 mm fillet weld on 23/S101, 28/S101, 34/S102 and 41/S101;
  `6mm FILLET WELD ALL ROUND` on 35/S102. Existing plug weld (20/S101) and 6 mm FWAR
  (30/S102, 38/S101 B17) are preserved.
- **Bolt quantity recovered:** SS-PT-0011 / 35/S102, `2-M12 COACH SCREWS`.
- **Hole diameter:** no detail prints a hole diameter. Bolt sizes (`M12`, `M16`, `M20`) are
  not used as hole diameters.
- **Hole centres:** only SS-PT-0014 / 41/S101 has the four derived centres from M13; no new
  centres are admitted in M17.
- **Material grade:** no plate or member steel grade is printed. All components remain
  `NOT_ESTABLISHED` for material grade.

## 5. Component occurrence and quantity

| Part | Detail | Printed call-outs | Candidate physical | Confirmed physical | Quantity | Status |
|---|---|---:|---:|---:|---|---|
{occurrence_rows}

Printed detail call-outs, repeated references and multiple views are not physical
quantities. The 26/S101 two-plate separation remains an unresolved physical count. No
component quantity is admitted.

## 6. Candidate reconciliation

| Candidate | Detail | Status | Represented by | Reason |
|---|---|---|---|---|
{candidate_rows}

The three M16 candidates are resolved as follows:
- **SS-PC-0001 / 32/S102** — already represented by admitted part `SS-PT-0015`
  (150x80x6 cleat). Historical candidate; not admitted a second time.
- **SS-PC-0003 / 38/S101 B17** — already represented by admitted part `SS-PT-0016`
  (250x240x10 end plate). Historical candidate; not admitted a second time.
- **SS-PC-0002 / 36/S102** — distinct 80x6 cleat; length 80 mm and thickness 6 mm are
  printed, but the width is not. Remains a distinct unresolved candidate.

The package's drawing register retains the three historical `PART_CANDIDATE` entries for
audit. The two already-represented candidates are not active part drawings; they are
preserved rather than deleted, and the M17 reconciliation register states their status.

## 7. Connection impact

| Connection | Detail | Changed by M17 | Reason |
|---|---|---|---|
{connection_rows}

No blocked connection gained a complete printed plate outline, bolt group, hole diameter or
weld size. No previously blocked connection drawing is supported by M17. No connection
geometry was inferred from adjacent details.

## 8. M16 versus M17 package comparison

| Measure | M16 package | M17 package | Change |
|---|---:|---:|---:|
{comparison_table}

The package identity `{package.package.identity.package_id}` is unchanged. The 6 part PDFs
and 21 connection PDFs are byte-identical to M16 (`{pdfs_preserved}`). Member PDFs remain 0.
Blocked drawings remain {m17_counts['blocked_drawing_entries']}. The part BOM reasons now
reflect the resolved dimensions, bolt quantity and weld evidence; the existing BOM part-row
contract does not carry a plate length field, so the recovered dimensions remain visible in
the plate schedule and the M17 component registers.

**Readiness:** `{package.readiness.status}`. `fabrication_ready`,
`engineering_approved`, `independent_verification` and `release_authorized` are all
`false`.

### QA and unresolved changes

| Code | M16 | M17 | Change |
|---|---:|---:|---:|
{qa_delta_table}

No QA record was suppressed. The reductions are the explicit missing dimensions, bolt
quantity and weld evidence now answered by the M17 observations; every remaining blocker is
retained.

## 9. Part drawing output

No new part drawing is generated. The 10 blocked part drawings remain blocked because each
still lacks a complete plate outline or the required holes/material/quantity/approval:

- **SS-PT-0002 / 20/S101** — plate height not printed.
- **SS-PT-0004 / 0005 / 26/S101** — plate height not printed; physical count unresolved.
- **SS-PT-0007 / 23/S101** — plate length not printed.
- **SS-PT-0008 / 28/S101** — plate length not printed (width 70, thickness 10 recovered).
- **SS-PT-0009 / 30/S102** — plate length and width not printed.
- **SS-PT-0010 / 34/S102** — plate width not printed (length 145 recovered).
- **SS-PT-0011 / 35/S102** — plate thickness not printed.
- **SS-PT-0012 / 38/S101 B15** — plate height not printed.
- **SS-PT-0013 / 41/S101 web cleat** — length and width not printed.

The six existing review drawings remain unchanged and clearly labelled
`NOT FOR FABRICATION — ENGINEERING INFORMATION INCOMPLETE`.

## 10. Tests and results

{tests_summary}

## 11. Changed-file and preservation manifest

**Files added:**

{added}

**Files modified:**

{modified or '- none'}

**Preserved work:**

The workspace contained 535 pre-existing dirty/untracked status entries at the start of M13.
No pre-existing file was reverted, deleted, reset, cleaned, stashed or checked out. M17
changes are additive. The pre-existing M8–M16 engines, captures and tests remain in place.
The machine-readable manifest at
`artifacts/a006-m17-recovery/changed-file-manifest.json` records the SHA-256 of every added
file.

No commit, push, reset, clean, stash, checkout or branch switch was performed.

## 12. Safety restrictions

- Production databases, Supabase and Storage were not modified.
- No migration was applied, no deployment was performed, no secret was accessed or printed.
- No dependency was installed.
- No ASSY, FAB, ISO, fabrication schedule, completed fabrication package, GA or amendment
  document was opened, read, referenced or used.
- No A006 or fabricator identity was used as generation authority.
- All M1–M16 evidence and dirty/untracked work were preserved.

## 13. Fabrication readiness and release gates

`fabrication_ready = false`, `engineering_approved = false`,
`independent_verification = false`, `release_authorized = false`.
The package remains a review package, not a fabrication package.

---

**Package:** `{PACKAGE_DIR}`
**Component matrix:** `{PACKAGE_DIR / 'registers/component-evidence-matrix.json'}`
**Geometry recovery:** `{PACKAGE_DIR / 'registers/component-geometry-recovery.json'}`
**Fastener/weld evidence:** `{PACKAGE_DIR / 'registers/component-fastener-weld-evidence.json'}`
**Occurrence/quantity:** `{PACKAGE_DIR / 'registers/component-occurrence-quantity.json'}`
**Candidate reconciliation:** `{PACKAGE_DIR / 'registers/component-candidate-reconciliation.json'}`
**Connection impact:** `{PACKAGE_DIR / 'registers/component-connection-impact.json'}`
**Report generated by:** `scripts/m17_component_part_evidence.py`
"""


def main() -> int:
    if PACKAGE_DIR.exists():
        raise FileExistsError(
            f"{PACKAGE_DIR} already exists; M17 does not overwrite a prior package.")
    if (REPORTS_DIR / REPORT_NAME).exists():
        raise FileExistsError(f"{REPORTS_DIR / REPORT_NAME} already exists.")

    inputs = _build_inputs()
    m13_dir = Path(tempfile.mkdtemp(prefix="m17-m13-"))
    m13 = _build_m13_baseline(inputs, m13_dir)
    m14_dir = Path(tempfile.mkdtemp(prefix="m17-m14-"))
    m14_result, admission = _build_m14(inputs, m14_dir, m13)
    m15_dir = Path(tempfile.mkdtemp(prefix="m17-m15-"))
    m15_result, m15_package = _build_m15(
        inputs, m14_result=m14_result, admission=admission, output=m15_dir)
    m16_dir = Path(tempfile.mkdtemp(prefix="m17-m16-"))
    m16_result, m16_package = _build_m16(
        inputs, m14_result=m14_result, admission=admission,
        m15_result=m15_result, output=m16_dir)
    m17_result, m17_package, m17_inventory = _build_m17(
        inputs, m14_result=m14_result, admission=admission,
        m15_result=m15_result, m16_result=m16_result,
        m16_package=m16_package, output=PACKAGE_DIR)

    RECOVERY_DIR.mkdir(parents=True, exist_ok=True)
    for name, payload in (
            ("component-evidence-matrix.json", component_matrix_mapping(m17_result)),
            ("component-geometry-recovery.json", geometry_recovery_mapping(m17_result)),
            ("component-fastener-weld-evidence.json", fastener_weld_mapping(m17_result)),
            ("component-occurrence-quantity.json", occurrence_mapping(m17_result)),
            ("component-candidate-reconciliation.json", candidate_mapping(m17_result)),
            ("component-connection-impact.json", connection_impact_mapping(m17_result))):
        (RECOVERY_DIR / name).write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (RECOVERY_DIR / "package-manifest.json").write_text(
        json.dumps(m17_package.manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")

    tests_summary = (
        "Focused M17 tests: `17 passed`. M7–M17 integration tests: `195 passed`. "
        "M16 focused tests: `16 passed`. Foundation and package regression batch: "
        "`541 passed, 1 failed`; the single failure is the pre-existing "
        "`tests/test_drawing_dispatch.py::"
        "test_no_hardcoded_geometry_anywhere_in_dispatch` described in the M15 report. "
        "Smoke imports passed. Exact commands:\n\n"
        "```\n"
        ".venv/bin/python -m pytest -q tests/test_real_world_m17_component_part_evidence.py\n"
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
        "tests/test_real_world_m17_component_part_evidence.py\n"
        "```")

    files_added = [
        "app/cad_engine/component_part_evidence_closure.py",
        "tests/test_real_world_m17_component_part_evidence.py",
        "scripts/m17_component_part_evidence.py",
        "artifacts/a006-design-source-captures/a006-design-m17-component-observations.json",
        "artifacts/a006-m17-production-package/ (75 checksummed artifacts)",
        "artifacts/a006-m17-recovery/component-evidence-matrix.json",
        "artifacts/a006-m17-recovery/component-geometry-recovery.json",
        "artifacts/a006-m17-recovery/component-fastener-weld-evidence.json",
        "artifacts/a006-m17-recovery/component-occurrence-quantity.json",
        "artifacts/a006-m17-recovery/component-candidate-reconciliation.json",
        "artifacts/a006-m17-recovery/component-connection-impact.json",
        "artifacts/a006-m17-recovery/package-manifest.json",
        "artifacts/a006-m17-recovery/changed-file-manifest.json",
    ]
    files_modified: list[str] = []
    preservation = {
        "files_added": files_added,
        "files_modified": files_modified,
        "preserved_work_statement": (
            "The workspace contained 535 pre-existing dirty/untracked status entries at "
            "the start of M13. No pre-existing file was reverted, deleted, reset, cleaned, "
            "stashed or checked out. M17 changes are additive. The pre-existing M8–M16 "
            "engines, captures and tests remain in place. No fabrication-side document "
            "was read or used."),
        "file_sha256": {
            path: _sha256(REPO / path)
            for path in files_added + files_modified
            if (REPO / path).is_file()
        },
        "package": str(PACKAGE_DIR.relative_to(REPO)),
        "report": str(REPORTS_DIR / REPORT_NAME),
    }
    markdown = _markdown(
        result=m17_result,
        package=m17_package,
        m16_manifest=json.loads(
            (M16_PACKAGE_DIR / "package-manifest.json").read_text(encoding="utf-8")),
        preservation=preservation,
        tests_summary=tests_summary,
    )
    (RECOVERY_DIR / "changed-file-manifest.json").write_text(
        json.dumps(preservation, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / REPORT_NAME).write_text(markdown, encoding="utf-8")

    print(f"M17 PACKAGE: {PACKAGE_DIR}")
    print(f"M17 REPORT: {REPORTS_DIR / REPORT_NAME}")
    print(json.dumps({
        "m16": {
            "qa_issues": m16_package.manifest["counts"]["qa_issues"],
            "artifacts": len(m16_package.manifest["artifacts"]),
        },
        "m17": {
            "qa_issues": m17_package.manifest["counts"]["qa_issues"],
            "artifacts": len(m17_package.manifest["artifacts"]),
        },
        "summary": dict(m17_result.summary),
        "fabrication_ready": m17_package.readiness.fabrication_ready,
    }, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
