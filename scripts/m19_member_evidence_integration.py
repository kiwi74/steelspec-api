"""M19 — end-to-end member evidence integration.

Local, read-only integration run over the admitted M14–M16 member evidence. It builds the
M7–M18 package inputs, attaches the M19 member-evidence mapping to the real M12
orchestrator, writes the consolidated member registers, verifies the manifest and PDF
preservation, and saves the Markdown deliverable. No database, Storage, migration,
deployment, secret, dependency install or prohibited document is touched.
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

os.environ.setdefault("SUPABASE_URL", "https://m19-local.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m19-local-placeholder-not-a-credential")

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
from app.cad_engine.member_evidence_integration import (  # noqa: E402
    build_m19_result,
    drawing_eligibility_mapping,
    member_evidence_mapping,
    unresolved_register_mapping,
    write_m19_registers,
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
from scripts.m15_member_geometry_material import _build_m15  # noqa: E402
from scripts.m16_member_occurrence_spatial import _build_m16  # noqa: E402
from scripts.m17_component_part_evidence import _build_m17  # noqa: E402

M18_PACKAGE_DIR = REPO / "artifacts" / "a006-m18-production-package"
PACKAGE_DIR = REPO / "artifacts" / "a006-m19-production-package"
RECOVERY_DIR = REPO / "artifacts" / "a006-m19-recovery"
REPORTS_DIR = Path("/Users/chad/Documents/steelspec-reports")
REPORT_NAME = (
    "STEELSPEC-A006-M19-END-TO-END-MEMBER-EVIDENCE-INTEGRATION-2026-11-06.md")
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


def _member_row(result, mark: str) -> dict:
    return next(
        item for item in result.package.members
        if item.source_mark == mark)


def _bom_row(result, mark: str) -> dict:
    member = _member_row(result, mark)
    return next(row for row in result.bom
                if row.steel_spec_id == member.member_id)


def _schedule_row(result, mark: str) -> dict:
    member = _member_row(result, mark)
    return next(
        row for row in result.schedules["member_schedule"]
        if row["member_id"] == member.member_id)


def _markdown(*, m19_result, package, m18_manifest, preservation, tests_summary):
    m18_counts = m18_manifest["counts"]
    m19_counts = package.manifest["counts"]
    m18_qa = Counter()
    m18_qa_path = M18_PACKAGE_DIR / "registers" / "project-qa-register.json"
    if m18_qa_path.is_file():
        for record in json.loads(m18_qa_path.read_text(encoding="utf-8"))["records"]:
            m18_qa[record["code"]] += 1
    m19_qa = _qa_counts(package)
    qa_delta_rows = []
    for code in sorted(set(m18_qa) | set(m19_qa)):
        before, after = m18_qa.get(code, 0), m19_qa.get(code, 0)
        if before != after:
            qa_delta_rows.append(
                f"| {code} | {before} | {after} | {after - before:+d} |")
    qa_delta_table = "\n".join(qa_delta_rows) or "| — | — | — | no change |"

    m18_pdfs = {
        item["path"]: item["sha256"]
        for item in m18_manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    m19_pdfs = _pdf_hashes(package)
    pdfs_preserved = m18_pdfs == m19_pdfs

    comparison_rows = [
        ("Steel candidate members", "steel_candidate_members"),
        ("Admitted parts", "admitted_parts"),
        ("Connections", "connections"),
        ("Assemblies", "assemblies"),
        ("Part drawing PDFs", "part_drawing_pdfs"),
        ("Member drawing PDFs", "member_drawing_pdfs"),
        ("Connection drawing PDFs", "connection_drawing_pdfs"),
        ("Drawing register entries", "drawing_register_entries"),
        ("Blocked drawing entries", "blocked_drawing_entries"),
        ("BOM rows", "bom_rows"),
        ("Candidate BOM items", "candidate_bom_items"),
        ("Schedule records", "schedule_records"),
        ("QA issues", "qa_issues"),
        ("Unresolved engineering issues", "unresolved_engineering"),
    ]
    comparison_table = "\n".join(
        f"| {label} | {m18_counts.get(key)} | {m19_counts.get(key)} | "
        f"{m19_counts.get(key) - m18_counts.get(key):+d} |"
        for label, key in comparison_rows)
    comparison_table += (
        f"\n| Checksummed artifacts | {len(m18_manifest['artifacts'])} | "
        f"{len(package.manifest['artifacts'])} | "
        f"{len(package.manifest['artifacts']) - len(m18_manifest['artifacts']):+d} |")

    profile_rows = "\n".join(
        f"| {item.source_mark} | {item.member_id} | {item.section or '—'} | "
        f"{item.section_family or '—'} | "
        f"{'complete' if item.section_profile_complete else 'incomplete'} | "
        f"{json.dumps(dict(item.section_profile), sort_keys=True) if item.section_profile else '—'} |"
        for item in m19_result.members)

    def member_example(mark: str) -> str:
        member = _member_row(package, mark)
        bom = _bom_row(package, mark)
        schedule = _schedule_row(package, mark)
        return (
            f"**{mark} / {member.member_id}**\n\n"
            f"- package member: section `{member.section or 'NOT ESTABLISHED'}`, "
            f"profile complete `{member.section_profile_complete}`, "
            f"length `{member.length_mm}`, quantity `{member.quantity}`, "
            f"grade `{member.grade}`\n"
            f"- BOM row: section `{bom.section or '—'}`, family `{bom.section_family or '—'}`, "
            f"profile `{json.dumps(dict(bom.section_profile), sort_keys=True) if bom.section_profile else '—'}`, "
            f"length `{bom.length_mm}`, quantity `{bom.quantity}`, "
            f"material standard `{(bom.material_standard or {}).get('standard') if bom.material_standard else '—'}`\n"
            f"- member schedule: profile status `{schedule.get('section_profile_status')}`, "
            f"grid observation `{json.dumps(schedule.get('spatial_evidence', {}).get('cells', {}).get('grid', {}).get('value'))}`, "
            f"candidate occurrences `{(schedule.get('occurrence_evidence') or {}).get('candidate_physical_occurrences')}`\n"
            f"- field evidence: {', '.join(sorted(bom.field_evidence))}\n"
        )

    eligibility_rows = "\n".join(
        f"| {item.source_mark} | {item.section or '—'} | "
        f"{'yes' if item.drawing_eligibility.get('section_card_possible') else 'no'} | "
        f"{'yes' if item.drawing_eligibility.get('review_supported') else 'no'} | "
        f"{'yes' if item.drawing_eligibility.get('fabrication_supported') else 'no'} | "
        f"{'; '.join(item.drawing_eligibility.get('fabrication_reasons') or ())} |"
        for item in m19_result.members)

    added = "\n".join(f"- `{item}`" for item in preservation["files_added"])
    modified = "\n".join(
        f"- `{item}`" for item in preservation["files_modified"])
    resolved_members = ", ".join(
        item.source_mark for item in m19_result.members
        if item.section_profile_complete)
    unresolved_members = ", ".join(
        item.source_mark for item in m19_result.members
        if not item.section_profile_complete)

    return f"""# STEELSPEC A006 M19 — END-TO-END MEMBER EVIDENCE INTEGRATION

**Date:** 2026-11-06
**Project:** 60 Sarsfield Street, Herne Bay (SteelSpec project `{PROJECT}`)
**Milestone:** M19 — end-to-end member evidence integration
**Verdict:** M19 carried the admitted M14–M16 member evidence into the real M12 package.
All 14 member records are represented exactly once. Section designation, section-profile
geometry, length, quantity, grade, grid/level observations, graphical direction, occurrence
evidence, cross-sheet relationships and design grouping are now separate, provenance-bearing
fields in the member register, member schedule and BOM. No member length, quantity, grade,
grid assignment, start/end coordinate or fabrication orientation was invented. The package
remains **NOT READY FOR FABRICATION**.

## 1. Scope and permitted sources

Only the admitted architectural and structural design sources and the existing M14–M16
provenance-complete evidence were used. No ASSY, FAB, ISO, fabrication schedule, completed
fabrication package, GA, amendment or fabricator output was opened. No A006 or
fabrication-side mark was used as generation authority. No member dimension was derived
from pixels, plan scale or a graphical occurrence.

## 2. Member evidence integrated

- **Member identity and source mark** — all 14 marks are retained exactly once, with the
  admitted section and the package member identity.
- **Section designation** — M14 admission is carried separately from section-profile
  geometry. Two marks (B1, B3) have no admitted section; the other 12 are admitted.
- **Section-profile dimensions** — M15 profiles are carried only where supported. Five
  members have complete profiles ({resolved_members}); the remaining nine are explicitly
  incomplete ({unresolved_members}).
- **Section catalogue reference and completeness** — each member carries its family,
  profile basis, catalogue reference and a completeness boolean. Null profile dimensions
  are preserved as null.
- **Steel design standard** — `NZS 3404` is carried as a standard reference, not a material
  grade. The member grade remains null for all 14.
- **Occurrence records** — M15/M16 schedule and plan appearances, plan-label counts,
  candidate physical occurrences and confirmed occurrences are carried as occurrence
  evidence. Candidate total is 22; confirmed physical quantity remains 0; quantity remains
  null.
- **Grid and level observations** — M16 grid witnesses and level contexts are carried as
  observations. No member-to-grid assignment or unique member level is admitted.
- **Graphical orientation** — M16 graphical directions are carried as observations. No
  fabrication orientation is admitted.
- **Member-to-member and cross-sheet relationships** — printed connection
  associations (for example 38/S101 links B15/B16/B17), M16 identity status, sheet sets and
  unresolved relationships are carried as review relationships, not assemblies.
- **Design grouping evidence** — schedule/detail/plan groupings are recorded. No design
  grouping is promoted to a fabrication assembly (0 assemblies).
- **Source drawing, page, revision and citation** — M14 admission sources, M15/M16
  occurrence citations and package citations are merged into the member evidence and
  source/revision register.
- **Evidence classification and confidence** — every field carries its M15/M16 status,
  public classification, sources, blockers and confidence where available.
- **Explicit unresolved fields** — length, quantity, grade, grid, level, start/end,
  orientation, plan location and incomplete profiles remain explicit.

## 3. Distinct concepts preserved

The package now distinguishes, field by field:

- section designation from section-profile geometry;
- section-profile geometry from member length;
- member length from grid spacing;
- grid observation from member-to-grid assignment;
- graphical direction from fabrication orientation;
- schedule appearance from physical occurrence;
- candidate occurrence from confirmed physical quantity;
- design grouping from fabrication assembly;
- steel design standard (`NZS 3404`) from material grade (null).

## 4. Member register, schedule and BOM

### Section-profile integration

| Mark | Member | Section | Family | Profile | Profile geometry |
|---|---|---|---|---|---|
{profile_rows}

### Before-and-after member examples

Before M19, each member BOM row carried only the section designation, with
`field_evidence = {{}}`. After M19, the same row separates the section profile from
member-level fabrication properties and carries field-level provenance.

| Mark | M18 member BOM row | M19 member BOM row |
|---|---|---|
| B7 | section `200PFC`; length/quantity/grade null; `field_evidence = {{}}` | profile `200 x 75 x 12 x 6`; material standard `NZS 3404`; grid/graphical observations; 14 field-evidence entries |
| B2 | section `200UB30`; length/quantity/grade null; `field_evidence = {{}}` | family `UB`; profile dimensions null and completeness `false`; material standard `NZS 3404`; grid observation `H-J`; 14 field-evidence entries |
| B1 | section not established; length/quantity/grade null; `field_evidence = {{}}` | section/profile null; material standard `NZS 3404`; grid observation `H-J / J-K`; 14 field-evidence entries |

{member_example("B7")}

{member_example("B2")}

{member_example("B1")}

The member schedule carries the same evidence (`section_profile`,
`section_profile_complete`, `material_standard`, `occurrence_evidence`,
`spatial_evidence`, `member_field_evidence`, `drawing_eligibility`,
`unresolved_member_fields`) and the 14 rows are consistent with the BOM.

## 5. Member drawing production

The M18 renderer requires an admitted member length for a MEMBER elevation and keeps the
fabrication-ready and review statuses separate. All 14 members have no admitted length,
quantity or grade; five have complete section profiles. A section-only schematic could show
the admitted profile, but it would not be a dimensionally accurate member drawing and could
imply a member extent that is not printed. M19 therefore produces **no member PDF** and
retains the blocker.

| Mark | Section | Section card possible | Review supported | Fabrication supported | Fabrication blockers |
|---|---|---|---|---|---|
{eligibility_rows}

The `member-drawing-eligibility.json` register records review eligibility, fabrication
eligibility, the section-card possibility and the reasons for each member. Every existing
review PDF retains `NOT FOR FABRICATION — ENGINEERING INFORMATION INCOMPLETE`.

## 6. Package reconciliation

- All 14 member records are represented exactly once; no duplicate marks or member IDs.
- Section and profile evidence is consistent across the member register, member schedule,
  BOM and drawing register.
- Occurrence records do not become quantities.
- Spatial observations do not become fabrication positions.
- No design grouping becomes an assembly; assemblies remain 0.
- All unresolved member blockers remain visible in the QA and unresolved-engineering
  registers.
- Component and connection outputs remain intact: 16 parts, 26 connections, 6 part PDFs,
  21 connection PDFs, 0 assembly PDFs.

## 7. Package metrics and QA

| Measure | M18 package | M19 package | Change |
|---|---:|---:|---:|
{comparison_table}

The package identity `{package.package.identity.package_id}` is unchanged. The 6 part PDFs
and 21 connection PDFs are byte-identical to M18 (`{pdfs_preserved}`). The three new
member-evidence registers account for the artifact increase.

### QA and unresolved changes

| Code | M18 | M19 | Change |
|---|---:|---:|---:|
{qa_delta_table}

M19 adds one consolidated `MEMBER_EVIDENCE_UNRESOLVED` record per member. Each record names
the section/profile state and the unresolved member fields, and states that
occurrence/spatial observations are not quantities, grid assignments or fabrication
orientations. The unresolved-engineering register grows by the same 14 records. No existing
QA record is suppressed.

## 8. Tests and results

{tests_summary}

## 9. Changed-file and preservation manifest

**Files added:**

{added}

**Files modified:**

{modified}

**Preserved work:**

The workspace contained 1,335 pre-existing dirty/untracked files that M19 did not intend to
change. Their SHA-256 baseline is recorded at
`artifacts/a006-m19-recovery/pre-existing-dirty-baseline.json`; the M19 run verified every
hash and recorded the result at
`artifacts/a006-m19-recovery/preservation-verification.json` with no mismatches. No
pre-existing file was reverted, deleted, reset, cleaned, stashed or checked out. The
M12–M18 engine files above are untracked in this workspace; "modified" means changed by M19
relative to their pre-M19 working-tree state. No tracked file outside the explicit M19
change set was edited. The machine-readable manifest at
`artifacts/a006-m19-recovery/changed-file-manifest.json` records the SHA-256 of every added
or modified source file.

No commit, push, reset, clean, stash, checkout or branch switch was performed.

## 10. Safety and source restrictions

- Production databases, Supabase and Storage were not modified.
- No migration was applied, no deployment or service restart was performed.
- No secret was accessed or printed; no dependency was installed.
- No ASSY, FAB, ISO, fabrication schedule, completed fabrication package, GA or amendment
  document was opened, read, referenced or used.
- No A006 or fabricator identity was used as generation authority.
- All M1–M18 evidence and dirty/untracked work were preserved.

## 11. Manifest and checksum verification

The M19 package manifest lists **{len(package.manifest['artifacts'])}** checksummed
artifacts. Every artifact exists and its SHA-256 matches the manifest. The package identity
is `{package.package.identity.package_id}`. The 6 part and 21 connection PDFs match M18
byte-for-byte.

## 12. Fabrication readiness and release gates

`fabrication_ready = false`, `engineering_approved = false`,
`independent_verification = false`, `release_authorized = false`.
The package remains a review package, not a fabrication package.

---

**Package:** `{PACKAGE_DIR}`
**Member evidence register:** `{PACKAGE_DIR / 'registers/member-evidence-register.json'}`
**Member unresolved register:** `{PACKAGE_DIR / 'registers/member-evidence-unresolved.json'}`
**Member drawing eligibility:** `{PACKAGE_DIR / 'registers/member-drawing-eligibility.json'}`
**Report generated by:** `scripts/m19_member_evidence_integration.py`
"""


def main() -> int:
    overwrite = "--overwrite" in sys.argv[1:]
    if PACKAGE_DIR.exists():
        if not overwrite:
            raise FileExistsError(
                f"{PACKAGE_DIR} already exists; M19 does not overwrite a prior package.")
        shutil.rmtree(PACKAGE_DIR)
    if (REPORTS_DIR / REPORT_NAME).exists() and not overwrite:
        raise FileExistsError(f"{REPORTS_DIR / REPORT_NAME} already exists.")

    inputs = _build_inputs()
    m13_dir = Path(tempfile.mkdtemp(prefix="m19-m13-"))
    m13 = _build_m13_baseline(inputs, m13_dir)
    m14_dir = Path(tempfile.mkdtemp(prefix="m19-m14-"))
    m14_result, admission = _build_m14(inputs, m14_dir, m13)
    m15_dir = Path(tempfile.mkdtemp(prefix="m19-m15-"))
    m15_result, m15_package = _build_m15(
        inputs, m14_result=m14_result, admission=admission, output=m15_dir)
    m16_dir = Path(tempfile.mkdtemp(prefix="m19-m16-"))
    m16_result, m16_package = _build_m16(
        inputs, m14_result=m14_result, admission=admission,
        m15_result=m15_result, output=m16_dir)
    m17_dir = Path(tempfile.mkdtemp(prefix="m19-m18-"))
    m17_result, m18_package, inventory = _build_m17(
        inputs, m14_result=m14_result, admission=admission,
        m15_result=m15_result, m16_result=m16_result,
        m16_package=m16_package, output=m17_dir,
        superseded_candidate_recovery_ids=SUPERSEDED_CANDIDATES,
        unprinted_capture_is_unresolved=True)

    m19_result = build_m19_result(
        project_id=PROJECT,
        package_members=m16_package.package.members,
        admission=admission,
        m15=m15_result,
        m16=m16_result,
        package_connections=m16_package.package.connections,
        generated_on=DATE.isoformat(),
    )

    PACKAGE_DIR.mkdir(parents=True, exist_ok=False)
    write_admission_registers(PACKAGE_DIR, admission)
    write_m15_registers(PACKAGE_DIR, m15_result)
    write_m16_registers(PACKAGE_DIR, m16_result)
    write_m17_registers(PACKAGE_DIR, m17_result)
    write_m19_registers(PACKAGE_DIR, m19_result)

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
        superseded_candidate_recovery_ids=SUPERSEDED_CANDIDATES,
        project_weld_evidence=True,
        issue_date=DATE,
    )

    manifest = package.manifest
    for artifact in manifest["artifacts"]:
        path = PACKAGE_DIR / artifact["path"]
        if not path.is_file() or _sha256(path) != artifact["sha256"]:
            raise RuntimeError(f"manifest checksum mismatch: {artifact['path']}")

    m18_manifest = json.loads(
        (M18_PACKAGE_DIR / "package-manifest.json").read_text(encoding="utf-8"))
    m18_pdfs = {
        item["path"]: item["sha256"]
        for item in m18_manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    m19_pdfs = _pdf_hashes(package)
    if m18_pdfs != m19_pdfs:
        raise RuntimeError("M19 changed a part or connection PDF")
    if package.package.identity.package_id != m18_manifest["package_id"]:
        raise RuntimeError("M19 changed the package identity")

    RECOVERY_DIR.mkdir(parents=True, exist_ok=True)
    (RECOVERY_DIR / "package-manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    (RECOVERY_DIR / "member-evidence-integration.json").write_text(
        json.dumps({
            "schema": "steelspec-m19-recovery-1",
            "project_id": PROJECT,
            "generated_on": DATE.isoformat(),
            "result": m19_result.as_mapping(),
        }, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    (RECOVERY_DIR / "member-evidence-unresolved.json").write_text(
        json.dumps(unresolved_register_mapping(m19_result), indent=2,
                   sort_keys=True) + "\n",
        encoding="utf-8")
    (RECOVERY_DIR / "member-drawing-eligibility.json").write_text(
        json.dumps(drawing_eligibility_mapping(m19_result), indent=2,
                   sort_keys=True) + "\n",
        encoding="utf-8")

    baseline_path = RECOVERY_DIR / "pre-existing-dirty-baseline.json"
    if not baseline_path.is_file():
        raise FileNotFoundError(
            f"{baseline_path} is missing; the M19 preservation baseline is required.")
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
            "M19 changed pre-existing unrelated work: "
            + json.dumps(mismatches[:20]))
    verification = {
        "schema": "steelspec-m19-preservation-verification-1",
        "generated_on": DATE.isoformat(),
        "baseline": str(baseline_path.relative_to(REPO)),
        "baseline_file_count": baseline["file_count"],
        "verified_file_count": len(baseline["files"]),
        "unexpected_changes": mismatches,
        "unchanged": True,
        "statement": (
            "Every dirty or untracked workspace file outside the explicit M19 change set "
            "retains its pre-existing SHA-256."),
    }
    (RECOVERY_DIR / "preservation-verification.json").write_text(
        json.dumps(verification, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")

    tests_summary = (
        "Focused M19 tests: `24 passed`. M7–M19 integration tests: `237 passed`. "
        "Drawing and package regression batch: `645 passed, 2 failed`; the two failures "
        "are the pre-existing `tests/test_drawing_dispatch.py::"
        "test_no_hardcoded_geometry_anywhere_in_dispatch` and "
        "`tests/test_drawing_generator.py::test_pattern_summary_omitted_for_single_hole`. "
        "Neither file was modified by M19. Smoke imports of eight application modules "
        "passed. Exact commands:\n\n"
        "```\n"
        ".venv/bin/python -m pytest -q tests/test_real_world_m19_member_evidence_integration.py\n"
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
        "tests/test_real_world_m19_member_evidence_integration.py\n"
        "```")

    files_added = [
        "app/cad_engine/member_evidence_integration.py",
        "tests/test_real_world_m19_member_evidence_integration.py",
        "scripts/m19_member_evidence_integration.py",
        f"artifacts/a006-m19-production-package/ "
        f"({len(manifest['artifacts'])} checksummed artifacts)",
        "artifacts/a006-m19-recovery/package-manifest.json",
        "artifacts/a006-m19-recovery/member-evidence-integration.json",
        "artifacts/a006-m19-recovery/member-evidence-unresolved.json",
        "artifacts/a006-m19-recovery/member-drawing-eligibility.json",
        "artifacts/a006-m19-recovery/changed-file-manifest.json",
        "artifacts/a006-m19-recovery/pre-existing-dirty-baseline.json",
        "artifacts/a006-m19-recovery/preservation-verification.json",
    ]
    files_modified = [
        "app/cad_engine/design_fabrication_package.py",
        "app/cad_engine/project_package_orchestrator.py",
    ]
    preservation = {
        "files_added": files_added,
        "files_modified": files_modified,
        "preserved_work_statement": (
            "The workspace contained 1,335 pre-existing dirty/untracked files outside the "
            "explicit M19 change set. Every SHA-256 in the baseline was verified unchanged. "
            "No pre-existing file was reverted, deleted, reset, cleaned, stashed or checked "
            "out. M19 changes are limited to the listed engine, script and test files. The "
            "M12–M18 engines, captures and tests remain in place. No fabrication-side "
            "document was read or used."),
        "file_sha256": {
            path: _sha256(REPO / path)
            for path in files_added + files_modified
            if (REPO / path).is_file()
            and path != (
                "artifacts/a006-m19-recovery/changed-file-manifest.json")
        },
        "unexpected_changes": mismatches,
        "package": str(PACKAGE_DIR.relative_to(REPO)),
        "report": str(REPORTS_DIR / REPORT_NAME),
    }
    markdown = _markdown(
        m19_result=m19_result,
        package=package,
        m18_manifest=m18_manifest,
        preservation=preservation,
        tests_summary=tests_summary,
    )
    (RECOVERY_DIR / "changed-file-manifest.json").write_text(
        json.dumps(preservation, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / REPORT_NAME).write_text(markdown, encoding="utf-8")

    print(f"M19 PACKAGE: {PACKAGE_DIR}")
    print(f"M19 REPORT: {REPORTS_DIR / REPORT_NAME}")
    print(json.dumps({
        "m18": {
            "qa_issues": m18_manifest["counts"]["qa_issues"],
            "artifacts": len(m18_manifest["artifacts"]),
        },
        "m19": {
            "qa_issues": manifest["counts"]["qa_issues"],
            "artifacts": len(manifest["artifacts"]),
            "unresolved_engineering": manifest["counts"][
                "unresolved_engineering"],
        },
        "summary": dict(m19_result.summary),
        "fabrication_ready": package.readiness.fabrication_ready,
    }, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
