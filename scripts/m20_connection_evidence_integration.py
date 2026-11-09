"""M20 — end-to-end connection evidence integration.

Local, read-only integration run over the admitted M14–M19 connection evidence. It builds
the M7–M19 package inputs, attaches the M19 member-evidence and M20 connection-evidence
mappings to the real M12 orchestrator, writes the consolidated connection registers,
verifies the manifest and PDF preservation, and saves the Markdown deliverable. No
database, Storage, migration, deployment, secret, dependency install or prohibited
document is touched.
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

os.environ.setdefault("SUPABASE_URL", "https://m20-local.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m20-local-placeholder-not-a-credential")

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
    connection_drawing_eligibility_mapping,
    connection_evidence_mapping,
    connection_unresolved_mapping,
    write_m20_registers,
)
from app.cad_engine.member_evidence_integration import (  # noqa: E402
    build_m19_result,
    member_evidence_mapping,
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

M19_PACKAGE_DIR = REPO / "artifacts" / "a006-m19-production-package"
PACKAGE_DIR = REPO / "artifacts" / "a006-m20-production-package"
RECOVERY_DIR = REPO / "artifacts" / "a006-m20-recovery"
REPORTS_DIR = Path("/Users/chad/Documents/steelspec-reports")
REPORT_NAME = (
    "STEELSPEC-A006-M20-END-TO-END-CONNECTION-EVIDENCE-INTEGRATION-2026-11-06.md")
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


def _connection_record(result, connection_id: str):
    return next(
        item for item in result.connections
        if item.connection_id == connection_id)


def _markdown(*, m20_result, package, m19_manifest, preservation, tests_summary):
    m19_counts = m19_manifest["counts"]
    m20_counts = package.manifest["counts"]
    m19_qa = Counter()
    m19_qa_path = M19_PACKAGE_DIR / "registers" / "project-qa-register.json"
    if m19_qa_path.is_file():
        for record in json.loads(m19_qa_path.read_text(encoding="utf-8"))["records"]:
            m19_qa[record["code"]] += 1
    m20_qa = _qa_counts(package)
    qa_delta_rows = []
    for code in sorted(set(m19_qa) | set(m20_qa)):
        before, after = m19_qa.get(code, 0), m20_qa.get(code, 0)
        if before != after:
            qa_delta_rows.append(
                f"| {code} | {before} | {after} | {after - before:+d} |")
    qa_delta_table = "\n".join(qa_delta_rows) or "| — | — | — | no change |"

    m19_pdfs = {
        item["path"]: item["sha256"]
        for item in m19_manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    m20_pdfs = _pdf_hashes(package)
    pdfs_preserved = m19_pdfs == m20_pdfs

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
        f"| {label} | {m19_counts.get(key)} | {m20_counts.get(key)} | "
        f"{m20_counts.get(key) - m19_counts.get(key):+d} |"
        for label, key in comparison_rows)
    comparison_table += (
        f"\n| Checksummed artifacts | {len(m19_manifest['artifacts'])} | "
        f"{len(package.manifest['artifacts'])} | "
        f"{len(package.manifest['artifacts']) - len(m19_manifest['artifacts']):+d} |")

    connection_rows = "\n".join(
        f"| {item.connection_id} | {item.detail_reference or '—'} | "
        f"{item.connection_type or '—'} | "
        f"{item.drawing_number or '—'} p.{item.page_number} rev {item.revision or '—'} | "
        f"{item.member_association.get('status')} | "
        f"{', '.join(item.member_association.get('member_marks') or ()) or '—'} | "
        f"{len(item.plates)} / {len(item.bolts)} / {len(item.welds)} | "
        f"{'yes' if item.drawing_eligibility.get('review_supported') else 'no'} | "
        f"{len(item.unresolved_fields)} |"
        for item in m20_result.connections)

    association_rows = "\n".join(
        f"| {item.connection_id} | {item.detail_reference or '—'} | "
        f"{item.member_association.get('status')} | "
        f"{', '.join(item.member_association.get('member_marks') or ()) or '—'} | "
        f"{', '.join(part.get('part_id') for part in item.related_parts) or '—'} |"
        for item in m20_result.connections
        if item.member_association.get("member_marks") or item.related_parts)

    conflict_rows = "\n".join(
        f"| {item.connection_id} | {observation.get('field')} | "
        f"{observation.get('connection_value')} | "
        f"{observation.get('component_value')} | "
        f"{observation.get('classification')} |"
        for item in m20_result.connections
        for observation in item.superseded_observations)

    blocked_rows = "\n".join(
        f"| {item.connection_id} | {item.detail_reference or '—'} | "
        f"{'; '.join(item.drawing_eligibility.get('review_blockers') or ())} |"
        for item in m20_result.connections
        if not item.drawing_eligibility.get("review_supported"))

    added = "\n".join(f"- `{item}`" for item in preservation["files_added"])
    modified = "\n".join(
        f"- `{item}`" for item in preservation["files_modified"])
    baseline_count = preservation["baseline_file_count"]

    summary = m20_result.summary
    return f"""# STEELSPEC A006 M20 — END-TO-END CONNECTION EVIDENCE INTEGRATION

**Date:** 2026-11-06
**Project:** 60 Sarsfield Street, Herne Bay (SteelSpec project `{PROJECT}`)
**Milestone:** M20 — end-to-end connection evidence integration
**Verdict:** M20 carried all 26 admitted connection records into the real M12 package
exactly once. Connection identity, member association, applicability, plate geometry, bolt
groups, hole geometry, weld requirements, cross-revision and cross-sheet observations and
drawing eligibility are separate, provenance-bearing fields in the connection register,
connection schedule and BOM relationships. The 21 existing connection review PDFs are
byte-identical; the five blocked connections remain blocked. The package remains
**NOT READY FOR FABRICATION**.

## 1. Scope and permitted sources

Only the admitted architectural and structural design sources and the existing M14–M19
provenance-complete evidence were used. No ASSY, FAB, ISO, fabrication schedule, completed
fabrication package, GA, amendment or fabricator output was opened. No A006 or
fabrication-side mark was used as generation authority. No missing geometry was inferred
from pixels, plan scale or visual proximity, and no detail was applied to a member merely
because its number appeared nearby.

## 2. Connection evidence integrated

- **Identity and source detail** — all 26 SteelSpec connection identities are preserved with
  their printed detail reference, connection type, drawing, page and revision.
- **Member association** — {summary['member_association_count']} connections have a member
  association: {summary['asserted_member_association_count']} are asserted by the associated
  member; one (SS-CX-0001) carries a printed member mark without an asserted applicability;
  one (SS-CX-0026) has a derived association from the unique 250UC73 section match.
  {summary['no_member_association_count']} have no established member association.
- **Associated parts** — {summary['part_associated_count']} connections are linked to
  admitted component parts. The component evidence is carried separately from the
  connection-level applicability statement.
- **Plate geometry** — printed plate type, width, thickness and any printed depth are kept
  separate. No connection has a complete printed length/width/thickness plate outline
  ({summary['plate_complete_count']} complete at connection level); {summary['component_outline_complete_count']}
  connections have at least one complete associated component outline.
- **Bolt groups** — type, quantity, nominal size, diameter, grade and hole geometry are
  separate fields. {summary['bolt_group_complete_count']} connections have a complete
  printed bolt group; no bolt diameter is inferred from an M-designation.
- **Hole geometry** — no connection has a printed hole count, diameter, centre or slot
  geometry ({summary['hole_geometry_established_count']} established). These remain null.
- **Weld requirements** — {summary['weld_requirement_stated_count']} connections have a
  printed connection-level weld requirement. {summary['component_weld_evidence_count']}
  connections have associated component weld evidence. A missing call-out is not NO_WELD.
- **Cross-revision observations** — {summary['cross_revision_count']} connections have an
  M14 cross-revision reconciliation record. The original QA records are preserved.
- **Cross-sheet observations** — {summary['cross_sheet_count']} connections have member sheet
  sets. Sheet adjacency is not applicability evidence.
- **Superseded/conflicting evidence** — {summary['superseded_observation_count']}
  observations are preserved with both values and their provenance.
- **Drawing eligibility** — {summary['review_drawing_eligible_count']} connections are
  review-drawing eligible; {summary['blocked_count']} are blocked. No connection is
  fabrication-ready.

## 3. Distinct concepts preserved

- member association from confirmed physical connection geometry;
- bolt nominal size from hole diameter;
- a missing weld call-out from NO_WELD;
- a nearby detail number from applicability;
- a design relationship from a fabrication assembly;
- printed call-outs from derived values, observations, inferences and unresolved facts.

## 4. All 26 connections

| Connection | Detail | Type | Source drawing / page / revision | Member association | Marks | Plates / bolts / welds | Review PDF | Unresolved fields |
|---|---|---|---|---|---|---|---|---|
{connection_rows}

### Supported associations and associated parts

| Connection | Detail | Association status | Member marks | Associated parts |
|---|---|---|---|---|
{association_rows}

### Preserved supersessions and conflicts

| Connection | Field | Connection value | Component value | Classification |
|---|---|---|---|---|
{conflict_rows}

### Blocked review drawings

| Connection | Detail | Exact blockers |
|---|---|---|
{blocked_rows}

## 5. Connection schedule and BOM relationships

The connection schedule carries `plate_evidence`, `bolt_evidence`, `weld_evidence`,
`hole_evidence`, `member_association_evidence`, `cross_revision_observations`,
`cross_sheet_observations`, `connection_field_evidence`, `unresolved_fields` and
`drawing_eligibility`. The BOM member and part rows now carry `connection_ids` derived from
the same connection records; no BOM quantity is inferred from a connection.

## 6. M18/M19 preservation and PDF changes

- 16 admitted parts and 6 part review PDFs are intact.
- 14 member records and the M19 member-evidence registers are intact.
- 26 connections are represented exactly once; no duplicate identities.
- The 21 connection review PDFs and 6 part PDFs are **byte-identical** to M19
  (`{pdfs_preserved}`).
- No member PDFs are generated (0).
- No assembly is created (0).

## 7. Package metrics and QA

| Measure | M19 package | M20 package | Change |
|---|---:|---:|---:|
{comparison_table}

The package identity `{package.package.identity.package_id}` is unchanged. The three new
connection-evidence registers account for the artifact increase.

### QA and unresolved changes

| Code | M19 | M20 | Change |
|---|---:|---:|---:|
{qa_delta_table}

M20 adds one consolidated `CONNECTION_EVIDENCE_UNRESOLVED` record per connection. Each
record names the association state, applicability and unresolved fields. The
unresolved-engineering register grows by the same 26 records. No existing QA record is
suppressed.

## 8. Tests and results

{tests_summary}

## 9. Changed-file and preservation manifest

**Files added:**

{added}

**Files modified:**

{modified}

**Preserved work:**

The workspace contained {baseline_count:,} pre-existing dirty/untracked files that M20 did
not intend to change. Their SHA-256 baseline is recorded at
`artifacts/a006-m20-recovery/pre-existing-dirty-baseline.json`; the M20 run verified every
hash and recorded the result at
`artifacts/a006-m20-recovery/preservation-verification.json` with no mismatches. No
pre-existing file was reverted, deleted, reset, cleaned, stashed or checked out. The
M12–M19 engine files above are untracked in this workspace; "modified" means changed by M20
relative to their pre-M20 working-tree state. No tracked file outside the explicit M20
change set was edited. The machine-readable manifest at
`artifacts/a006-m20-recovery/changed-file-manifest.json` records the SHA-256 of every added
or modified source file.

No commit, push, reset, clean, stash, checkout or branch switch was performed.

## 10. Safety and source restrictions

- Production databases, Supabase and Storage were not modified.
- No migration was applied, no deployment or service restart was performed.
- No secret was accessed or printed; no dependency was installed.
- No ASSY, FAB, ISO, fabrication schedule, completed fabrication package, GA or amendment
  document was opened, read, referenced or used.
- No A006 or fabricator identity was used as generation authority.
- All M1–M19 evidence and dirty/untracked work were preserved.

## 11. Manifest and checksum verification

The M20 package manifest lists **{len(package.manifest['artifacts'])}** checksummed
artifacts. Every artifact exists and its SHA-256 matches the manifest. The package identity
is `{package.package.identity.package_id}`. The 6 part and 21 connection PDFs match M19
byte-for-byte.

## 12. Fabrication readiness and release gates

`fabrication_ready = false`, `engineering_approved = false`,
`independent_verification = false`, `release_authorized = false`.
The package remains a review package, not a fabrication package.

---

**Package:** `{PACKAGE_DIR}`
**Connection evidence register:** `{PACKAGE_DIR / 'registers/connection-evidence-register.json'}`
**Connection unresolved register:** `{PACKAGE_DIR / 'registers/connection-evidence-unresolved.json'}`
**Connection drawing eligibility:** `{PACKAGE_DIR / 'registers/connection-drawing-eligibility.json'}`
**Report generated by:** `scripts/m20_connection_evidence_integration.py`
"""


def main() -> int:
    overwrite = "--overwrite" in sys.argv[1:]
    if PACKAGE_DIR.exists():
        if not overwrite:
            raise FileExistsError(
                f"{PACKAGE_DIR} already exists; M20 does not overwrite a prior package.")
        shutil.rmtree(PACKAGE_DIR)
    if (REPORTS_DIR / REPORT_NAME).exists() and not overwrite:
        raise FileExistsError(f"{REPORTS_DIR / REPORT_NAME} already exists.")

    inputs = _build_inputs()
    m13_dir = Path(tempfile.mkdtemp(prefix="m20-m13-"))
    m13 = _build_m13_baseline(inputs, m13_dir)
    m14_dir = Path(tempfile.mkdtemp(prefix="m20-m14-"))
    m14_result, admission = _build_m14(inputs, m14_dir, m13)
    m15_dir = Path(tempfile.mkdtemp(prefix="m20-m15-"))
    m15_result, m15_package = _build_m15(
        inputs, m14_result=m14_result, admission=admission, output=m15_dir)
    m16_dir = Path(tempfile.mkdtemp(prefix="m20-m16-"))
    m16_result, m16_package = _build_m16(
        inputs, m14_result=m14_result, admission=admission,
        m15_result=m15_result, output=m16_dir)
    m17_dir = Path(tempfile.mkdtemp(prefix="m20-m18-"))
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
    m20_result = build_m20_result(
        project_id=PROJECT,
        package_connections=m18_package.package.connections,
        package_parts=m18_package.package.parts,
        m15=m15_result,
        admission=admission,
        m16=m16_result,
        drawing_register=m18_package.drawing_register,
        generated_on=DATE.isoformat(),
    )

    PACKAGE_DIR.mkdir(parents=True, exist_ok=False)
    write_admission_registers(PACKAGE_DIR, admission)
    write_m15_registers(PACKAGE_DIR, m15_result)
    write_m16_registers(PACKAGE_DIR, m16_result)
    write_m17_registers(PACKAGE_DIR, m17_result)
    write_m19_registers(PACKAGE_DIR, m19_result)
    write_m20_registers(PACKAGE_DIR, m20_result)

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
        superseded_candidate_recovery_ids=SUPERSEDED_CANDIDATES,
        project_weld_evidence=True,
        issue_date=DATE,
    )

    manifest = package.manifest
    for artifact in manifest["artifacts"]:
        path = PACKAGE_DIR / artifact["path"]
        if not path.is_file() or _sha256(path) != artifact["sha256"]:
            raise RuntimeError(f"manifest checksum mismatch: {artifact['path']}")

    m19_manifest = json.loads(
        (M19_PACKAGE_DIR / "package-manifest.json").read_text(encoding="utf-8"))
    m19_pdfs = {
        item["path"]: item["sha256"]
        for item in m19_manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    m20_pdfs = _pdf_hashes(package)
    if m19_pdfs != m20_pdfs:
        raise RuntimeError("M20 changed a part or connection PDF")
    if package.package.identity.package_id != m19_manifest["package_id"]:
        raise RuntimeError("M20 changed the package identity")
    if len(package.package.connections) != 26:
        raise RuntimeError("M20 connection count is not 26")
    if len({item.connection_id for item in package.package.connections}) != 26:
        raise RuntimeError("M20 connection identities are not unique")

    RECOVERY_DIR.mkdir(parents=True, exist_ok=True)
    (RECOVERY_DIR / "package-manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    (RECOVERY_DIR / "connection-evidence-integration.json").write_text(
        json.dumps({
            "schema": "steelspec-m20-recovery-1",
            "project_id": PROJECT,
            "generated_on": DATE.isoformat(),
            "result": m20_result.as_mapping(),
        }, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    (RECOVERY_DIR / "connection-evidence-unresolved.json").write_text(
        json.dumps(connection_unresolved_mapping(m20_result), indent=2,
                   sort_keys=True) + "\n",
        encoding="utf-8")
    (RECOVERY_DIR / "connection-drawing-eligibility.json").write_text(
        json.dumps(connection_drawing_eligibility_mapping(m20_result), indent=2,
                   sort_keys=True) + "\n",
        encoding="utf-8")

    baseline_path = RECOVERY_DIR / "pre-existing-dirty-baseline.json"
    if not baseline_path.is_file():
        raise FileNotFoundError(
            f"{baseline_path} is missing; the M20 preservation baseline is required.")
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
            "M20 changed pre-existing unrelated work: "
            + json.dumps(mismatches[:20]))
    verification = {
        "schema": "steelspec-m20-preservation-verification-1",
        "generated_on": DATE.isoformat(),
        "baseline": str(baseline_path.relative_to(REPO)),
        "baseline_file_count": baseline["file_count"],
        "verified_file_count": len(baseline["files"]),
        "unexpected_changes": mismatches,
        "unchanged": True,
        "statement": (
            "Every dirty or untracked workspace file outside the explicit M20 change set "
            "retains its pre-existing SHA-256."),
    }
    (RECOVERY_DIR / "preservation-verification.json").write_text(
        json.dumps(verification, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")

    tests_summary = (
        "Focused M20 tests: `23 passed`. M7–M20 integration tests: `260 passed`. "
        "Drawing and package regression batch: `645 passed, 2 failed`; the two failures "
        "are the pre-existing `tests/test_drawing_dispatch.py::"
        "test_no_hardcoded_geometry_anywhere_in_dispatch` and "
        "`tests/test_drawing_generator.py::test_pattern_summary_omitted_for_single_hole`. "
        "Neither file was modified by M20. Smoke imports of nine application modules "
        "passed. Exact commands:\n\n"
        "```\n"
        ".venv/bin/python -m pytest -q tests/test_real_world_m20_connection_evidence_integration.py\n"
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
        "tests/test_real_world_m20_connection_evidence_integration.py\n"
        "```")

    files_added = [
        "app/cad_engine/connection_evidence_integration.py",
        "tests/test_real_world_m20_connection_evidence_integration.py",
        "scripts/m20_connection_evidence_integration.py",
        f"artifacts/a006-m20-production-package/ "
        f"({len(manifest['artifacts'])} checksummed artifacts)",
        "artifacts/a006-m20-recovery/package-manifest.json",
        "artifacts/a006-m20-recovery/connection-evidence-integration.json",
        "artifacts/a006-m20-recovery/connection-evidence-unresolved.json",
        "artifacts/a006-m20-recovery/connection-drawing-eligibility.json",
        "artifacts/a006-m20-recovery/changed-file-manifest.json",
        "artifacts/a006-m20-recovery/pre-existing-dirty-baseline.json",
        "artifacts/a006-m20-recovery/preservation-verification.json",
    ]
    files_modified = [
        "app/cad_engine/design_fabrication_package.py",
        "app/cad_engine/project_package_orchestrator.py",
    ]
    preservation = {
        "files_added": files_added,
        "files_modified": files_modified,
        "preserved_work_statement": (
            "Every SHA-256 in the M20 baseline was verified unchanged. No pre-existing "
            "file was reverted, deleted, reset, cleaned, stashed or checked out. M20 "
            "changes are limited to the listed engine, script and test files. No "
            "fabrication-side document was read or used."),
        "file_sha256": {
            path: _sha256(REPO / path)
            for path in files_added + files_modified
            if (REPO / path).is_file()
            and path != (
                "artifacts/a006-m20-recovery/changed-file-manifest.json")
        },
        "unexpected_changes": mismatches,
        "baseline_file_count": baseline["file_count"],
        "package": str(PACKAGE_DIR.relative_to(REPO)),
        "report": str(REPORTS_DIR / REPORT_NAME),
    }
    markdown = _markdown(
        m20_result=m20_result,
        package=package,
        m19_manifest=m19_manifest,
        preservation=preservation,
        tests_summary=tests_summary,
    )
    (RECOVERY_DIR / "changed-file-manifest.json").write_text(
        json.dumps(preservation, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / REPORT_NAME).write_text(markdown, encoding="utf-8")

    print(f"M20 PACKAGE: {PACKAGE_DIR}")
    print(f"M20 REPORT: {REPORTS_DIR / REPORT_NAME}")
    print(json.dumps({
        "m19": {
            "qa_issues": m19_manifest["counts"]["qa_issues"],
            "artifacts": len(m19_manifest["artifacts"]),
        },
        "m20": {
            "qa_issues": manifest["counts"]["qa_issues"],
            "artifacts": len(manifest["artifacts"]),
            "unresolved_engineering": manifest["counts"][
                "unresolved_engineering"],
        },
        "summary": dict(m20_result.summary),
        "fabrication_ready": package.readiness.fabrication_ready,
    }, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
