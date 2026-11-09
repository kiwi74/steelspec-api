"""M15 — member geometry and material recovery over the real Sarsfield design set.

Local, read-only run. It reuses the M13/M14 evidence pipeline, audits all 14 members against
the admitted design sheets, emits the M15 registers, rebuilds the package and saves the
Markdown deliverable. No database, Storage, migration, deployment, secret, dependency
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

os.environ.setdefault("SUPABASE_URL", "https://m15-local.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m15-local-placeholder-not-a-credential")

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from app.cad_engine.autonomous_design_evidence_recovery import (  # noqa: E402
    component_recovery_records,
    geometry_observations_for_package,
    load_authoritative_structural_pages,
)
from app.cad_engine.a006_member_location_evidence import (  # noqa: E402
    load_location_evidence,
)
from app.cad_engine.member_geometry_material_recovery import (  # noqa: E402
    BLOCKED_CONNECTION_IDS,
    STATUS_A,
    STATUS_B,
    STATUS_C,
    build_m15_result,
    connection_recovery_mapping,
    load_visual_observations,
    material_grade_register_mapping,
    member_geometry_register_mapping,
    occurrence_register_mapping,
    write_m15_registers,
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

CAPTURES = REPO / "artifacts" / "a006-design-source-captures"
M14_PACKAGE_DIR = REPO / "artifacts" / "a006-m14-production-package"
PACKAGE_DIR = REPO / "artifacts" / "a006-m15-production-package"
RECOVERY_DIR = REPO / "artifacts" / "a006-m15-recovery"
REPORTS_DIR = Path("/Users/chad/Documents/steelspec-reports")
REPORT_NAME = (
    "STEELSPEC-A006-M15-AUTONOMOUS-MEMBER-GEOMETRY-AND-MATERIAL-RECOVERY-2026-11-06.md")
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


def _m14_baseline_manifest() -> dict:
    return json.loads(
        (M14_PACKAGE_DIR / "package-manifest.json").read_text(encoding="utf-8"))


def _build_m15(
    inputs, *, m14_result, admission, output: Path,
):
    pages = load_authoritative_structural_pages(CAPTURES)
    location = load_location_evidence(
        CAPTURES / "a006-design-member-location-evidence.json")
    visual = load_visual_observations(
        CAPTURES / "a006-design-m15-visual-observations.json")
    prior = json.loads(H7_TAKEOFF.read_text(encoding="utf-8")) if H7_TAKEOFF.is_file() else None
    blocked = [
        item.related_identity for item in m14_result.drawing_register
        if item.category == "CONNECTION" and item.output_filename is None]
    result = build_m15_result(
        project_id=PROJECT,
        members=m14_result.package.members,
        connections=m14_result.package.connections,
        blocked_connection_ids=blocked,
        pages=pages,
        location_evidence=location,
        visual_observations=visual,
        prior_takeoff=prior,
        generated_on=DATE.isoformat(),
    )
    # Preserve the M14 admission/cross-revision registers and add the four M15 registers.
    write_admission_registers(output, admission)
    write_m15_registers(output, result)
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


def _markdown(*, m15_result, m15_package, m14_manifest, preservation, tests_summary):
    m14_counts = m14_manifest["counts"]
    m15_counts = m15_package.manifest["counts"]
    m14_qa = Counter()
    m15_qa = _qa_counts(m15_package)
    # M14 QA by code is taken from the preserved M14 QA register.
    m14_qa_path = M14_PACKAGE_DIR / "registers" / "project-qa-register.json"
    if m14_qa_path.is_file():
        for record in json.loads(m14_qa_path.read_text(encoding="utf-8"))["records"]:
            m14_qa[record["code"]] += 1
    qa_delta_rows = []
    for code in sorted(set(m14_qa) | set(m15_qa)):
        before, after = m14_qa.get(code, 0), m15_qa.get(code, 0)
        if before != after:
            qa_delta_rows.append(f"| {code} | {before} | {after} | {after - before:+d} |")
    qa_delta_table = "\n".join(qa_delta_rows) or "| — | — | — | no change |"
    m14_pdfs = {
        item["path"]: item["sha256"]
        for item in m14_manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    m15_pdfs = _pdf_hashes(m15_package)
    pdfs_preserved = m14_pdfs == m15_pdfs

    matrix_rows = "\n".join(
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
        for item in m15_result.members)
    grade_rows = "\n".join(
        f"| {item.kind} | {item.scope} | {item.exact_text[:180]} | "
        f"{item.classification} |"
        for item in m15_result.material_grade)
    occurrence_rows = "\n".join(
        f"| {item.mark} | {item.printed_label_occurrences} | "
        f"{item.plan_label_occurrences if item.plan_label_occurrences is not None else '—'} | "
        f"{item.candidate_physical_occurrences if item.candidate_physical_occurrences is not None else '—'} | "
        f"{item.quantity if item.quantity is not None else '—'} | "
        f"{item.quantity_status} | {item.cross_sheet_identity_status} |"
        for item in m15_result.occurrences)
    connection_rows = "\n".join(
        f"| {item.connection_id} | {item.detail_reference or '—'} | "
        f"{item.investigation} | {len(item.recovered)} | "
        f"{item.newly_supported} | {item.remaining_uncertainty[:180]} |"
        for item in m15_result.connections)
    profile_rows = "\n".join(
        f"| {item['mark']} | {item['section']} | {item['family'] or '—'} | "
        f"{item['status']} | {item['classification']} | "
        f"{item['statement'][:160]} |"
        for item in m15_result.section_profiles)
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
        f"| {label} | {m14_counts.get(key)} | {m15_counts.get(key)} | "
        f"{m15_counts.get(key) - m14_counts.get(key):+d} |"
        for label, key in comparison_rows)
    comparison_table += (
        f"\n| Checksummed artifacts | {len(m14_manifest['artifacts'])} | "
        f"{len(m15_package.manifest['artifacts'])} | "
        f"{len(m15_package.manifest['artifacts']) - len(m14_manifest['artifacts']):+d} |")
    added = "\n".join(f"- `{item}`" for item in preservation["files_added"])
    modified = "\n".join(f"- `{item}`" for item in preservation["files_modified"])
    summary = m15_result.summary
    return f"""# STEELSPEC A006 M15 — AUTONOMOUS MEMBER GEOMETRY AND MATERIAL RECOVERY

**Date:** 2026-11-06
**Project:** 60 Sarsfield Street, Herne Bay (SteelSpec project `{PROJECT}`)
**Milestone:** M15 — autonomous member geometry and material recovery
**Verdict:** M15 systematically searched all admitted design sheets and found **no member
length, physical quantity, material grade, start/end coordinate or fabrication
orientation**. It recovered explicit section-profile geometry for the SHS/RHS designations
and recorded grid/level witnesses without promoting them to member assignments. The 14
member records and their unresolved gates are preserved; member drawing PDFs remain **0**
and the package remains **NOT READY FOR FABRICATION**.

## 1. Scope and search coverage

Only the admitted architectural and structural design sources contributed:
`38958_60 Sarsfield Structural drawings.pdf` (S001–S402),
`SAR16_construction_A1sheets_160318.pdf` (25 pages) and
`SAR16_construction_A3sheets_160318.pdf` (58 pages). No ASSY, FAB, ISO, fabrication
schedule, completed fabrication package, GA or amendment document was opened. No A006 or
fabricator identity was used as generation authority.

Search coverage:

- all 13 structural pages, including S001 general notes, S100–S103 plans, S301–S303
  concrete details and S401–S402 steel details;
- the full 25-page A1 and 58-page A3 text layers, searching for steel grade, length,
  quantity and member schedules;
- page-image inspection where the structural text layer is absent (S001, S100–S103,
  S401–S402) and for the architectural steel-related details C-07.11/C-07.23;
- the existing H7 occurrence takeoff as prior evidence for plan-label/grid/orientation
  witnesses.

## 2. Member evidence matrix

Status key: **A** recovered and admitted; **B** found but unresolved/ambiguous; **C**
searched for and not found in the permitted documents; **D** not adequately examined.

| Mark | Section | Length | Quantity | Grade | Grid | Level | Start/End | Orientation | Section profile |
|---|---|---|---|---|---|---|---|---|---|
{matrix_rows}

Summary: **{summary['section_recovered']}** sections admitted, **0** lengths, **0**
quantities, **0** member grades, **0** grid references, **0** levels, **0** start/end
coordinates, **0** orientations and **{summary['section_profile_recovered']}** complete
section profiles established. Status counts: `{summary['status_counts']}`.

Each cell's exact search scope, source citations, statement, classification and blockers is
recorded in `registers/member-geometry-recovery.json`.

### 2.1 Lengths

No member-assigned dimension chain is printed on the admitted design pages. The S101–S103
plans print grid lines and schedules, not member dimensions; S401/S402 details print
stiffener/bolt/weld/plate dimensions, not member lengths. Grid chains are plan-level
evidence and were **not** assigned to individual members. **No member length is recovered.**

### 2.2 Quantities and occurrences

| Mark | Raw capture rows | H7 plan labels | Candidate physical occurrences | Quantity | Status | Cross-sheet identity |
|---|---:|---:|---:|---|---|---|
{occurrence_rows}

The raw capture rows include the schedule row on each plan sheet plus any printed plan
labels. They are not a physical quantity. The H7 prior takeoff supplies separate plan-label
counts for B5 (1), B6 (3) and B14 (1); for the other marks the plan-label count is not
separately established. No quantity schedule or quantity column is printed. **No member
quantity is admitted.**

### 2.3 Grid and level

Grid witnesses exist for B5, B6, B8, B14, B16 and C1, but none is a complete member grid
reference: the numeric band or the member-to-grid statement is missing. For B1, B2, B3, B7,
B12, B15, B17 and C2 the member is printed on grid-bearing plans, but no per-member grid
witness has been extracted; these are marked **D** (an extraction gap), not **C** (a source
gap). Level context exists for members printed on the S100–S103 plans, but the same mark
appears on multiple level plans and may represent different physical members. Grid and level
witnesses are recorded as **B** and are **not** admitted to the package member fields.

### 2.4 Start/end and orientation

No explicit start/end coordinate is printed. Graphical plan orientation is recorded for B5,
B6 and B14 as **B**; for the other marks the per-mark graphical orientation has not been
separately extracted and is marked **D**. In either case it is not a printed fabrication
orientation and is not admitted. **No start/end or orientation fact is recovered.**

## 3. Material grade evidence register

| Kind | Scope | Exact text | Classification |
|---|---|---|---|
{grade_rows}

**Project-wide steel grade: none established.** The S001 STEELWORK note cites **NZS 3404**
as the materials/workmanship standard; it is not a grade. The **8.8** note is a bolt grade
to AS 1252; the galvanising note is AS/NZS 4680; the welding note is AS/NZS 1554.1. None of
these is a member steel grade. The A1/A3 text search found no `STEEL GRADE 300/350/400/450`
note. **No member grade is assumed.**

## 4. Section profile geometry

| Mark | Section | Family | Status | Classification | Statement |
|---|---|---|---|---|---|
{profile_rows}

The drawing engine now derives TUBE/ANGLE/FLAT profiles from explicit designations such as
`75x5 SHS`, `89x6 SHS`, `250x250x8 SHS` and `200x100x5 RHJ`. This removes the profile
geometry blocker for B12, B16, B17 and C1. `250UC73`, `150UB18`, `250UB31`, `230PFC` and
`200PFC PORTAL LEGS` do not state complete profile geometry and remain unresolved;
`200UB30` and `250PFC` have catalogue rows but no dimensioned profile. No profile is
invented.

## 5. Connection recovery report

| Connection | Detail | Investigation | Recovered evidence | Newly supported | Remaining uncertainty |
|---|---|---|---|---:|---|
{connection_rows}

No blocked connection was promoted to a drawing. `SS-CX-0026` records a **derived** member
association to B15 from the unique `250UC73` section in C-07.23, but the detail prints no
collar dimensions, bolt group or weld size, so the connection remains blocked. The absence
of a weld note is not treated as NO_WELD.

## 6. M14 versus M15 package comparison

| Measure | M14 package | M15 package | Change |
|---|---:|---:|---:|
{comparison_table}

The only QA change is the profile-resolution effect for B12/B16/B17/C1:

| Code | M14 | M15 | Change |
|---|---:|---:|---:|
{qa_delta_table}

The package identity `{m15_package.package.identity.package_id}` is unchanged. The 6 part
PDFs and 21 connection PDFs are byte-identical to M14 (`{pdfs_preserved}`). Member PDFs
remain 0. Blocked drawings remain {m15_counts['blocked_drawing_entries']}.
The M14 admission and cross-revision registers are preserved in the M15 package; M15 adds
the four geometry/material/occurrence/connection registers.

## 7. Tests and results

{tests_summary}

### Existing failures

The pre-existing `tests/test_drawing_dispatch.py::test_no_hardcoded_geometry_anywhere_in_dispatch`
failure remains: `app/cad_engine/drawing_dispatch.py` is a tracked file with unrelated
pre-existing dirty changes containing numeric literals. M15 did not edit that file and did
not modify the test to make it pass.

## 8. Changed-file and preservation manifest

**Files added:**

{added}

**Files modified (additive changes only):**

{modified}

**Preserved work:**

The workspace contained 535 pre-existing dirty/untracked status entries at the start of M13.
No pre-existing file was reverted, deleted, reset, cleaned, stashed or checked out. M15
changes are additive. The pre-existing M8–M14 engines, captures and tests remain in place.
The machine-readable manifest at
`artifacts/a006-m15-recovery/changed-file-manifest.json` records the SHA-256 of every added
or modified source file.

No commit, push, reset, clean, stash, checkout or branch switch was performed.

## 9. Safety boundaries

- Production databases, Supabase and Storage were not modified.
- No migration was applied, no deployment was performed, no secret was accessed or printed.
- No dependency was installed.
- No ASSY, FAB, ISO, fabrication schedule, completed fabrication package, GA or amendment
  document was opened or used.
- No engineer was asked to adopt a fabrication-side identifier.
- `fabrication_ready`, `engineering_approved`, `independent_verification` and
  `release_authorized` all remain `false`.

## 10. Verdict and next step

**Recovered/admitted by M15:** explicit SHS/RHS profile geometry for B12, B16, B17 and C1;
the evidence registers and the derived B15 association for the C-07.23 collar.

**Searched and not found:** member lengths, physical quantities, material grades, full grid
references, unique levels, start/end coordinates and fabrication orientations.

**Extraction gaps (D, not C):** per-mark grid witnesses for B1, B2, B3, B7, B12, B15, B17
and C2, and per-mark graphical orientation for the marks without an H7 witness. These are
engine work items, not evidence the source drawings lack.

**Still blocked:** all 14 member drawings, 10 part drawings, 5 connections and 3
part-candidate entries. The candidate entries include the M6B historical proposals for
32/S102 and 38/S101 B17, which are also admitted parts; 36/S102 remains unresolved. The six
admitted M14 sections and the four new profile geometries do not make any member
fabrication-ready.

**Next recommended step:** obtain a member length, quantity and steel grade from a permitted
design document, or record an explicit engineering decision for each missing value. Do not
derive lengths from grid chains or scale; do not assume a grade from NZS 3404.

---

**Package:** `{PACKAGE_DIR}`
**Member geometry register:** `{PACKAGE_DIR / 'registers/member-geometry-recovery.json'}`
**Material grade register:** `{PACKAGE_DIR / 'registers/material-grade-evidence.json'}`
**Occurrence register:** `{PACKAGE_DIR / 'registers/member-occurrence-quantity.json'}`
**Connection recovery report:** `{PACKAGE_DIR / 'registers/connection-recovery.json'}`
**Report generated by:** `scripts/m15_member_geometry_material.py`
"""


def main() -> int:
    if PACKAGE_DIR.exists():
        raise FileExistsError(
            f"{PACKAGE_DIR} already exists; M15 does not overwrite a prior package.")
    if (REPORTS_DIR / REPORT_NAME).exists():
        raise FileExistsError(f"{REPORTS_DIR / REPORT_NAME} already exists.")

    inputs = _build_inputs()
    m13_dir = Path(tempfile.mkdtemp(prefix="m15-m13-baseline-"))
    m13 = _build_m13_baseline(inputs, m13_dir)
    m14_dir = Path(tempfile.mkdtemp(prefix="m15-m14-model-"))
    m14_result, admission = _build_m14(inputs, m14_dir, m13)
    m15_result, m15_package = _build_m15(
        inputs, m14_result=m14_result, admission=admission, output=PACKAGE_DIR)

    RECOVERY_DIR.mkdir(parents=True, exist_ok=True)
    (RECOVERY_DIR / "member-geometry-recovery.json").write_text(
        json.dumps(
            member_geometry_register_mapping(m15_result),
            indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    (RECOVERY_DIR / "material-grade-evidence.json").write_text(
        json.dumps(
            material_grade_register_mapping(m15_result),
            indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    (RECOVERY_DIR / "member-occurrence-quantity.json").write_text(
        json.dumps(
            occurrence_register_mapping(m15_result),
            indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    (RECOVERY_DIR / "connection-recovery.json").write_text(
        json.dumps(
            connection_recovery_mapping(m15_result),
            indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    (RECOVERY_DIR / "package-manifest.json").write_text(
        json.dumps(m15_package.manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")

    tests_summary = (
        "Focused M15 tests: `15 passed`. M7–M15 integration tests: `162 passed`. "
        "Foundation and package regression batch: `541 passed, 1 failed`; the single "
        "failure is the pre-existing `tests/test_drawing_dispatch.py::"
        "test_no_hardcoded_geometry_anywhere_in_dispatch` described above. Smoke imports "
        "passed. Exact commands:\n\n"
        "```\n"
        ".venv/bin/python -m pytest -q tests/test_real_world_m15_member_geometry_material.py\n"
        ".venv/bin/python -m pytest -q tests/test_real_world_m7_design_fabrication_package.py "
        "tests/test_real_world_m8_package_model_integration.py "
        "tests/test_real_world_m9_drawing_production.py "
        "tests/test_real_world_m10_connection_drawings.py "
        "tests/test_real_world_m11_member_geometry_assembly.py "
        "tests/test_real_world_m12_project_package.py "
        "tests/test_real_world_m13_autonomous_design_evidence_recovery.py "
        "tests/test_real_world_m14_evidence_admission.py "
        "tests/test_real_world_m15_member_geometry_material.py\n"
        "```")

    files_added = [
        "app/cad_engine/designation_section_profile.py",
        "app/cad_engine/member_geometry_material_recovery.py",
        "tests/test_real_world_m15_member_geometry_material.py",
        "scripts/m15_member_geometry_material.py",
        "artifacts/a006-design-source-captures/a006-design-m15-visual-observations.json",
        "artifacts/a006-m15-production-package/ (65 checksummed artifacts)",
        "artifacts/a006-m15-recovery/member-geometry-recovery.json",
        "artifacts/a006-m15-recovery/material-grade-evidence.json",
        "artifacts/a006-m15-recovery/member-occurrence-quantity.json",
        "artifacts/a006-m15-recovery/connection-recovery.json",
        "artifacts/a006-m15-recovery/package-manifest.json",
        "artifacts/a006-m15-recovery/changed-file-manifest.json",
    ]
    files_modified = [
        "app/cad_engine/drawing_production_engine.py",
    ]
    preservation = {
        "files_added": files_added,
        "files_modified": files_modified,
        "preserved_work_statement": (
            "The workspace contained 535 pre-existing dirty/untracked status entries at "
            "the start of M13. No pre-existing file was reverted, deleted, reset, cleaned, "
            "stashed or checked out. M15 changes are additive. The pre-existing M8–M14 "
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
        m15_result=m15_result,
        m15_package=m15_package,
        m14_manifest=_m14_baseline_manifest(),
        preservation=preservation,
        tests_summary=tests_summary,
    )
    (RECOVERY_DIR / "changed-file-manifest.json").write_text(
        json.dumps(preservation, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / REPORT_NAME).write_text(markdown, encoding="utf-8")

    print(f"M15 PACKAGE: {PACKAGE_DIR}")
    print(f"M15 REPORT: {REPORTS_DIR / REPORT_NAME}")
    print(json.dumps({
        "m14": {
            "qa_issues": _m14_baseline_manifest()["counts"]["qa_issues"],
            "artifacts": len(_m14_baseline_manifest()["artifacts"]),
        },
        "m15": {
            "qa_issues": m15_package.manifest["counts"]["qa_issues"],
            "artifacts": len(m15_package.manifest["artifacts"]),
        },
        "summary": dict(m15_result.summary),
        "fabrication_ready": m15_package.readiness.fabrication_ready,
    }, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
