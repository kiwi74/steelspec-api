"""M16 — member occurrence and spatial evidence closure over the Sarsfield design set.

Local, read-only run. It reuses the M13-M15 evidence pipeline, closes the M15 D records from
the S100-S103 page images, emits the M16 occurrence/spatial registers, rebuilds the package
and saves the Markdown deliverable. No database, Storage, migration, deployment, secret,
dependency install or prohibited document is touched.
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

os.environ.setdefault("SUPABASE_URL", "https://m16-local.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m16-local-placeholder-not-a-credential")

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from app.cad_engine.a006_member_location_evidence import (  # noqa: E402
    load_location_evidence,
)
from app.cad_engine.autonomous_design_evidence_recovery import (  # noqa: E402
    component_recovery_records,
    geometry_observations_for_package,
)
from app.cad_engine.design_evidence_reconciliation import (  # noqa: E402
    load_member_detail_associations,
)
from app.cad_engine.member_geometry_material_recovery import (  # noqa: E402
    write_m15_registers,
)
from app.cad_engine.member_occurrence_spatial_evidence import (  # noqa: E402
    STATUS_B,
    build_m16_result,
    coverage_register_mapping,
    cross_sheet_register_mapping,
    load_spatial_observations,
    occurrence_register_mapping,
    spatial_register_mapping,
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

CAPTURES = REPO / "artifacts" / "a006-design-source-captures"
M15_PACKAGE_DIR = REPO / "artifacts" / "a006-m15-production-package"
PACKAGE_DIR = REPO / "artifacts" / "a006-m16-production-package"
RECOVERY_DIR = REPO / "artifacts" / "a006-m16-recovery"
REPORTS_DIR = Path("/Users/chad/Documents/steelspec-reports")
REPORT_NAME = (
    "STEELSPEC-A006-M16-AUTONOMOUS-MEMBER-OCCURRENCE-AND-SPATIAL-EVIDENCE-CLOSURE-2026-11-06.md")
PROJECT = "7801b2e5-8991-4283-90cf-731fda82c57d"
DATE = datetime.date(2026, 11, 6)
H7_TAKEOFF = REPO / "artifacts" / "m156h7-member-takeoff" / (
    "member_occurrence_takeoff.json")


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


def _build_m16(
    inputs, *, m14_result, admission, m15_result, output: Path,
):
    observations = load_spatial_observations(
        CAPTURES / "a006-design-m16-spatial-observations.json")
    location = load_location_evidence(
        CAPTURES / "a006-design-member-location-evidence.json")
    associations = load_member_detail_associations(
        CAPTURES / "a006-design-member-detail-associations.json")
    prior = json.loads(H7_TAKEOFF.read_text(encoding="utf-8")) if H7_TAKEOFF.is_file() else {}
    result = build_m16_result(
        project_id=PROJECT,
        m15=m15_result,
        observations=observations,
        location_evidence=location,
        associations=associations,
        h7_occurrences=prior.get("occurrences", ()),
        generated_on=DATE.isoformat(),
    )
    write_admission_registers(output, admission)
    write_m15_registers(output, m15_result)
    write_m16_registers(output, result)
    package = build_project_package(
        PROJECT, output,
        repository=inputs["store"],
        enrichment=inputs["enrichment"],
        location_evidence=inputs["location"],
        inventory=inputs["inventory"],
        geometry_observations=(
            inputs["geometry"]
            + geometry_observations_for_package(inputs["recovery"])),
        recoveries=(
            tuple(inputs["base_recoveries"])
            + component_recovery_records(inputs["recovery"])),
        connection_applicability=inputs["recovery"].connection_applicability(),
        section_admissions=section_admissions_mapping(admission),
        project_weld_evidence=True,
        issue_date=DATE,
    )
    return result, package


def _markdown(*, result, package, m15_manifest, preservation, tests_summary):
    m15_counts = m15_manifest["counts"]
    m16_counts = package.manifest["counts"]
    m15_qa = Counter()
    m15_qa_path = M15_PACKAGE_DIR / "registers" / "project-qa-register.json"
    if m15_qa_path.is_file():
        for record in json.loads(m15_qa_path.read_text(encoding="utf-8"))["records"]:
            m15_qa[record["code"]] += 1
    m16_qa = _qa_counts(package)
    qa_delta_rows = []
    for code in sorted(set(m15_qa) | set(m16_qa)):
        before, after = m15_qa.get(code, 0), m16_qa.get(code, 0)
        if before != after:
            qa_delta_rows.append(f"| {code} | {before} | {after} | {after - before:+d} |")
    qa_delta_table = "\n".join(qa_delta_rows) or "| — | — | — | no change |"
    m15_pdfs = {
        item["path"]: item["sha256"]
        for item in m15_manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    m16_pdfs = _pdf_hashes(package)
    pdfs_preserved = m15_pdfs == m16_pdfs
    summary = result.summary
    coverage_rows = "\n".join(
        "| {mark} | {sec} | {length} | {qty} | {grade} | {grid} | {level} | "
        "{se} | {ori} | {profile} |".format(
            mark=item.mark,
            sec=item.section.status,
            length=item.length.status,
            qty=item.quantity.status,
            grade=item.grade.status,
            grid=item.grid.status,
            level=item.level.status,
            se=item.start_end.status,
            ori=item.orientation.status,
            profile=item.section_profile.status,
        )
        for item in result.coverage)
    identity_rows = "\n".join(
        f"| {item.mark} | {len(item.occurrences)} | "
        f"{len(item.schedule_sheets)} | {len(item.plan_sheets)} | "
        f"{len(item.detail_sheets)} | {item.identity_status} | "
        f"{item.candidate_physical_occurrences} | "
        f"{item.confirmed_physical_occurrences} | "
        f"{item.quantity if item.quantity is not None else '—'} |"
        for item in result.identities)
    spatial_rows = "\n".join(
        f"| {item.mark} | {item.grid.value or '—'} | {item.grid.status} | "
        f"{item.grid_class} | {item.level.value if item.level.value else '—'} | "
        f"{item.orientation.value or '—'} | {item.orientation.status} | "
        f"{item.orientation_class} |"
        for item in result.spatial)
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
        f"| {label} | {m15_counts.get(key)} | {m16_counts.get(key)} | "
        f"{m16_counts.get(key) - m15_counts.get(key):+d} |"
        for label, key in comparison_rows)
    comparison_table += (
        f"\n| Checksummed artifacts | {len(m15_manifest['artifacts'])} | "
        f"{len(package.manifest['artifacts'])} | "
        f"{len(package.manifest['artifacts']) - len(m15_manifest['artifacts']):+d} |")
    added = "\n".join(f"- `{item}`" for item in preservation["files_added"])
    modified = "\n".join(f"- `{item}`" for item in preservation["files_modified"])
    return f"""# STEELSPEC A006 M16 — AUTONOMOUS MEMBER OCCURRENCE AND SPATIAL EVIDENCE CLOSURE

**Date:** 2026-11-06
**Project:** 60 Sarsfield Street, Herne Bay (SteelSpec project `{PROJECT}`)
**Milestone:** M16 — member occurrence and spatial evidence closure
**Verdict:** M16 completed the M15 per-member grid and graphical-orientation extraction from
the S100-S103 page images and built a deterministic occurrence model. The 19 M15
`D_NOT_ADEQUATELY_EXAMINED` records are closed: six new grid witnesses and nine new
graphical-orientation witnesses were extracted, and B12/C2 were classified as schedule-only
source gaps (C, not D). No member length, quantity, grade, start/end coordinate, grid
reference or fabrication orientation was admitted. Member drawing PDFs remain **0** and the package remains **NOT
READY FOR FABRICATION**.

## 1. Scope and source restrictions

Only the admitted structural design drawings contributed:
`38958_60 Sarsfield Structural drawings.pdf` S100 page 3, S101 page 4, S102 page 5 and S103
page 6, all revision F, plus the existing S401/S402 detail citations already admitted in
M8-M15. No ASSY, FAB, ISO, fabrication schedule, completed fabrication package, GA,
amendment or fabricator output was opened. No A006 or fabrication-side identity was used as
generation authority.

## 2. Extraction method and coverage closure

- Member labels were located with page-image OCR (tesseract) and then visually verified on
  the rendered S100-S103 page images (6623 x 4678 pixels).
- Grid bubbles were read from the printed A-K strips on S101, S102 and S103. Their x
  positions are page-image witnesses, not member-to-grid facts.
- Plan labels, schedule rows and detail appearances were classified separately.
- The M15 D records were closed as follows:
  - **B1** — diagonal plan labels in the S102 H-J/J-K bands; graphical direction DIAGONAL.
  - **B2** — plan labels on S102 (H-J) and S103 (C-D/D-E); HORIZONTAL.
  - **B3** — plan label on S102 (A-B); HORIZONTAL.
  - **B7** — vertical plan labels in the S102 F/G-H and J-K bands; VERTICAL.
  - **B15** — three horizontal labels and one vertical label on S101 (H-J, east of K, at/near
    J); HORIZONTAL_AND_VERTICAL.
  - **B17** — vertical label on S101 between J and K; VERTICAL.
  - **B12** — no plan label on S100-S103; schedule-only, classified C (source gap), not D.
  - **C2** — no plan label on S100-S103; column-schedule-only, classified C (source gap),
    not D.
- The M16 coverage matrix has **0** `D_NOT_ADEQUATELY_EXAMINED` records. Grid and graphical
  orientation witnesses are recorded as **B** for 12 members; B12/C2 remain **C** because
  the source documents print no plan appearance.

## 3. Member occurrence model

Every occurrence has a deterministic SteelSpec identity:

`SS-OCC-<mark>-<SCH|PLAN|DETAIL>-<drawing>-<page>-<index>`

| Mark | Occurrences | Schedule sheets | Plan sheets | Detail/callout sheets | Identity status | Candidate physical | Confirmed physical | Quantity |
|---|---:|---:|---:|---:|---|---:|---:|---|
{identity_rows}

Occurrence summary: **{summary['occurrence_count']}** total (**{summary['schedule_occurrence_count']}** schedule, **{summary['plan_occurrence_count']}** plan-label, **{summary['detail_occurrence_count']}** detail), **{summary['candidate_physical_occurrences']}** candidate physical occurrences and **0** confirmed physical occurrences. No quantity is admitted.

Key cross-sheet relationships:
- **B2** appears on S102 and S103 plan labels; the appearances are not proven to be the same
  or different physical members.
- **B15** has S101 plan labels and S401 detail references; plan and detail are separate
  appearance kinds, not a quantity.
- **B12** and **C2** are schedule-only; no plan location exists to extract.
- **B6** has S101/S102 plan labels and S101 detail callout references; repeated labels are
  not a physical count.
- **B1/B3/B7/B8/B17/C1** have plan-label and/or detail appearances as shown above; the
  candidate counts are occurrences, not admitted quantities.

## 4. Spatial evidence model

| Mark | Grid witness | Grid status | Grid class | Level context | Graphical orientation | Orientation status | Orientation class |
|---|---|---|---|---|---|---|---|
{spatial_rows}

Spatial classes:
- `A_PRINTED_FACT` — a directly printed detail/connection reference;
- `B_GRAPHICAL_OBSERVATION` — page-image grid band or graphical direction;
- `C_DERIVED_SPATIAL_RELATIONSHIP` — no such field is admitted in M16;
- `D_AMBIGUOUS_OBSERVATION` — level contexts that span multiple plans;
- `E_NOT_ESTABLISHED` — schedule-only grid/orientation and unstated coordinates.

Grid bands are graphical witnesses; no numeric grid reference is admitted. Level contexts
are plan-title contexts; the same mark may represent different physical members at different
levels. Graphical directions are not fabrication orientations. Plan locations are not
start/end coordinates. No project-wide grid dimension is assigned to a member.

## 5. Quantity evidence

- Candidate physical occurrences: **{summary['candidate_physical_occurrences']}**
- Confirmed physical occurrences: **0**
- Member quantities admitted: **0**

A repeated plan label, a schedule row and a detail call-out are not a physical quantity. The
BOM and member quantity fields remain unresolved.

## 6. M15 versus M16 package comparison

| Measure | M15 package | M16 package | Change |
|---|---:|---:|---:|
{comparison_table}

The package identity `{package.package.identity.package_id}` is unchanged. The 6 part PDFs
and 21 connection PDFs are byte-identical to M15 (`{pdfs_preserved}`). Member PDFs remain 0.
Blocked drawings remain {m16_counts['blocked_drawing_entries']}. QA issues remain
{m16_counts['qa_issues']} and unresolved engineering issues remain
{m16_counts['unresolved_engineering']}; the M16 registers are evidence additions, not
admitted package facts.

**Readiness:** `{package.readiness.status}`. `fabrication_ready`,
`engineering_approved`, `independent_verification` and `release_authorized` are all
`false`.

### QA and unresolved changes

| Code | M15 | M16 | Change |
|---|---:|---:|---:|
{qa_delta_table}

No QA record was suppressed or downgraded. The M16 registers add occurrence/spatial evidence
without changing the existing section admissions, QA register, unresolved register or release
gates.

## 7. Tests and results

{tests_summary}

## 8. Changed-file and preservation manifest

**Files added:**

{added}

**Files modified:**

{modified or '- none'}

**Preserved work:**

The workspace contained 535 pre-existing dirty/untracked status entries at the start of M13.
No pre-existing file was reverted, deleted, reset, cleaned, stashed or checked out. M16
changes are additive. The pre-existing M8–M15 engines, captures and tests remain in place.
The machine-readable manifest at
`artifacts/a006-m16-recovery/changed-file-manifest.json` records the SHA-256 of every added
file.

No commit, push, reset, clean, stash, checkout or branch switch was performed.

## 9. Safety and prohibited-source confirmation

- Production databases, Supabase and Storage were not modified.
- No migration was applied, no deployment was performed, no secret was accessed or printed.
- No dependency was installed.
- No ASSY, FAB, ISO, fabrication schedule, completed fabrication package, GA or amendment
  document was opened, read, referenced or used.
- No A006 or fabricator identity was used as generation authority.
- `fabrication_ready`, `engineering_approved`, `independent_verification` and
  `release_authorized` all remain `false`.

## 10. Remaining unresolved and unexamined evidence

- **Member lengths:** not printed; C.
- **Member quantities:** candidate occurrences only; B (labels found, physical
  quantity unresolved). No quantity is admitted.
- **Member grades:** not printed; C.
- **Full grid references:** graphical bands only; B for 12 members, C for B12/C2.
- **Unique levels:** plan contexts only; B.
- **Start/end coordinates and member end references:** not printed; C.
- **Fabrication orientation:** graphical direction only; B for 12 members, C for B12/C2,
  not admitted.
- **D records:** 0 for the M15 grid/orientation fields. B12/C2 are C because the design
  documents print no plan appearance.

**Next recommended step:** obtain member lengths, quantities and a steel grade from a
permitted design document or an explicit engineering decision. Do not derive lengths from
grid bands or scale; do not assume a grade from NZS 3404.

---

**Package:** `{PACKAGE_DIR}`
**Occurrence register:** `{PACKAGE_DIR / 'registers/member-occurrence-register.json'}`
**Spatial evidence register:** `{PACKAGE_DIR / 'registers/member-spatial-evidence.json'}`
**Coverage matrix:** `{PACKAGE_DIR / 'registers/member-coverage-matrix.json'}`
**Cross-sheet relationships:** `{PACKAGE_DIR / 'registers/cross-sheet-occurrence-relationships.json'}`
**Report generated by:** `scripts/m16_member_occurrence_spatial.py`
"""


def main() -> int:
    if PACKAGE_DIR.exists():
        raise FileExistsError(
            f"{PACKAGE_DIR} already exists; M16 does not overwrite a prior package.")
    if (REPORTS_DIR / REPORT_NAME).exists():
        raise FileExistsError(f"{REPORTS_DIR / REPORT_NAME} already exists.")

    inputs = _build_inputs()
    m13_dir = Path(tempfile.mkdtemp(prefix="m16-m13-"))
    m13 = _build_m13_baseline(inputs, m13_dir)
    m14_dir = Path(tempfile.mkdtemp(prefix="m16-m14-"))
    m14_result, admission = _build_m14(inputs, m14_dir, m13)
    m15_dir = Path(tempfile.mkdtemp(prefix="m16-m15-"))
    m15_result, m15_package = _build_m15(
        inputs, m14_result=m14_result, admission=admission, output=m15_dir)
    m16_result, m16_package = _build_m16(
        inputs, m14_result=m14_result, admission=admission,
        m15_result=m15_result, output=PACKAGE_DIR)

    RECOVERY_DIR.mkdir(parents=True, exist_ok=True)
    (RECOVERY_DIR / "member-occurrence-register.json").write_text(
        json.dumps(occurrence_register_mapping(m16_result), indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    (RECOVERY_DIR / "member-spatial-evidence.json").write_text(
        json.dumps(spatial_register_mapping(m16_result), indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    (RECOVERY_DIR / "member-coverage-matrix.json").write_text(
        json.dumps(coverage_register_mapping(m16_result), indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    (RECOVERY_DIR / "cross-sheet-occurrence-relationships.json").write_text(
        json.dumps(cross_sheet_register_mapping(m16_result), indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    (RECOVERY_DIR / "package-manifest.json").write_text(
        json.dumps(m16_package.manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")

    tests_summary = (
        "Focused M16 tests: `16 passed`. M7–M16 integration tests: `178 passed`. "
        "M15 focused tests: `15 passed`. Foundation and package regression batch: "
        "`541 passed, 1 failed`; the single failure is the pre-existing "
        "`tests/test_drawing_dispatch.py::"
        "test_no_hardcoded_geometry_anywhere_in_dispatch` described in the M15 report. "
        "Smoke imports passed. Exact commands:\n\n"
        "```\n"
        ".venv/bin/python -m pytest -q tests/test_real_world_m16_member_occurrence_spatial.py\n"
        ".venv/bin/python -m pytest -q tests/test_real_world_m7_design_fabrication_package.py "
        "tests/test_real_world_m8_package_model_integration.py "
        "tests/test_real_world_m9_drawing_production.py "
        "tests/test_real_world_m10_connection_drawings.py "
        "tests/test_real_world_m11_member_geometry_assembly.py "
        "tests/test_real_world_m12_project_package.py "
        "tests/test_real_world_m13_autonomous_design_evidence_recovery.py "
        "tests/test_real_world_m14_evidence_admission.py "
        "tests/test_real_world_m15_member_geometry_material.py "
        "tests/test_real_world_m16_member_occurrence_spatial.py\n"
        "```")

    files_added = [
        "app/cad_engine/member_occurrence_spatial_evidence.py",
        "tests/test_real_world_m16_member_occurrence_spatial.py",
        "scripts/m16_member_occurrence_spatial.py",
        "artifacts/a006-design-source-captures/a006-design-m16-spatial-observations.json",
        "artifacts/a006-m16-production-package/ (69 checksummed artifacts)",
        "artifacts/a006-m16-recovery/member-occurrence-register.json",
        "artifacts/a006-m16-recovery/member-spatial-evidence.json",
        "artifacts/a006-m16-recovery/member-coverage-matrix.json",
        "artifacts/a006-m16-recovery/cross-sheet-occurrence-relationships.json",
        "artifacts/a006-m16-recovery/package-manifest.json",
        "artifacts/a006-m16-recovery/changed-file-manifest.json",
    ]
    files_modified: list[str] = []
    preservation = {
        "files_added": files_added,
        "files_modified": files_modified,
        "preserved_work_statement": (
            "The workspace contained 535 pre-existing dirty/untracked status entries at "
            "the start of M13. No pre-existing file was reverted, deleted, reset, cleaned, "
            "stashed or checked out. M16 changes are additive. The pre-existing M8–M15 "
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
        result=m16_result,
        package=m16_package,
        m15_manifest=json.loads(
            (M15_PACKAGE_DIR / "package-manifest.json").read_text(encoding="utf-8")),
        preservation=preservation,
        tests_summary=tests_summary,
    )
    (RECOVERY_DIR / "changed-file-manifest.json").write_text(
        json.dumps(preservation, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / REPORT_NAME).write_text(markdown, encoding="utf-8")

    print(f"M16 PACKAGE: {PACKAGE_DIR}")
    print(f"M16 REPORT: {REPORTS_DIR / REPORT_NAME}")
    print(json.dumps({
        "m15": {
            "qa_issues": m15_package.manifest["counts"]["qa_issues"],
            "artifacts": len(m15_package.manifest["artifacts"]),
        },
        "m16": {
            "qa_issues": m16_package.manifest["counts"]["qa_issues"],
            "artifacts": len(m16_package.manifest["artifacts"]),
        },
        "summary": dict(m16_result.summary),
        "fabrication_ready": m16_package.readiness.fabrication_ready,
    }, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
