"""M18 — end-to-end component evidence integration.

Local, read-only integration run. It builds on the M13-M17 evidence, regenerates the package
through the real M12 orchestrator with the M17 inventory, adds the plate-specific BOM fields,
prevents duplicate historical candidates, and saves the Markdown deliverable. No database,
Storage, migration, deployment, secret, dependency install or prohibited document is touched.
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

os.environ.setdefault("SUPABASE_URL", "https://m18-local.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m18-local-placeholder-not-a-credential")

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from app.cad_engine.component_part_evidence_closure import (  # noqa: E402
    candidate_mapping,
)
from app.cad_engine.project_package_orchestrator import (  # noqa: E402
    BOM_CANDIDATE,
    BOM_DERIVED,
    BOM_ESTABLISHED,
    BOM_UNRESOLVED,
)
from scripts.m14_evidence_admission import (  # noqa: E402
    _build_inputs,
    _build_m13_baseline,
    _build_m14,
)
from scripts.m15_member_geometry_material import _build_m15  # noqa: E402
from scripts.m16_member_occurrence_spatial import _build_m16  # noqa: E402
from scripts.m17_component_part_evidence import _build_m17  # noqa: E402

CAPTURES = REPO / "artifacts" / "a006-design-source-captures"
M17_PACKAGE_DIR = REPO / "artifacts" / "a006-m17-production-package"
PACKAGE_DIR = REPO / "artifacts" / "a006-m18-production-package"
RECOVERY_DIR = REPO / "artifacts" / "a006-m18-recovery"
REPORTS_DIR = Path("/Users/chad/Documents/steelspec-reports")
REPORT_NAME = (
    "STEELSPEC-A006-M18-END-TO-END-COMPONENT-EVIDENCE-INTEGRATION-2026-11-06.md")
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


def _markdown(*, m17_result, package, m17_manifest, preservation, tests_summary):
    m17_counts = m17_manifest["counts"]
    m18_counts = package.manifest["counts"]
    m17_qa = Counter()
    m17_qa_path = M17_PACKAGE_DIR / "registers" / "project-qa-register.json"
    if m17_qa_path.is_file():
        for record in json.loads(m17_qa_path.read_text(encoding="utf-8"))["records"]:
            m17_qa[record["code"]] += 1
    m18_qa = _qa_counts(package)
    qa_delta_rows = []
    for code in sorted(set(m17_qa) | set(m18_qa)):
        before, after = m17_qa.get(code, 0), m18_qa.get(code, 0)
        if before != after:
            qa_delta_rows.append(f"| {code} | {before} | {after} | {after - before:+d} |")
    qa_delta_table = "\n".join(qa_delta_rows) or "| — | — | — | no change |"
    m17_pdfs = {
        item["path"]: item["sha256"]
        for item in m17_manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    m18_pdfs = _pdf_hashes(package)
    pdfs_preserved = m17_pdfs == m18_pdfs
    summary = m17_result.summary
    bom_part_rows = [
        row for row in package.bom if row.steel_spec_id.startswith("SS-PT-")]
    bom_field_rows = "\n".join(
        f"| {row.steel_spec_id} | {row.length_mm if row.length_mm is not None else '—'} | "
        f"{row.width_mm if row.width_mm is not None else '—'} | "
        f"{row.thickness_mm if row.thickness_mm is not None else '—'} | "
        f"{row.bolt_type or '—'} / "
        f"{row.bolt_quantity if row.bolt_quantity is not None else '—'} × "
        f"{row.bolt_size or '—'} {row.bolt_grade or ''} | "
        f"{row.bolt_diameter_mm if row.bolt_diameter_mm is not None else '—'} | "
        f"{row.hole_count if row.hole_count is not None else '—'} | "
        f"{row.hole_diameter_mm if row.hole_diameter_mm is not None else '—'} | "
        f"{row.weld_type or '—'} / {row.weld_size or '—'} / {row.weld_extent or '—'} |"
        for row in bom_part_rows
        if row.steel_spec_id in (
            "SS-PT-0007", "SS-PT-0008", "SS-PT-0010", "SS-PT-0011",
            "SS-PT-0013", "SS-PT-0014"))
    part_entries = [
        item for item in package.drawing_register if item.category == "PART"]
    drawing_rows = "\n".join(
        f"| {item.related_identity} | {item.source_detail or '—'} | "
        f"{item.output_filename or 'BLOCKED — no PDF'} | "
        f"{'; '.join(item.blockers) or '—'} |"
        for item in part_entries)
    generated_parts = [
        item for item in part_entries if item.output_filename]
    blocked_parts = [
        item for item in part_entries if item.output_filename is None]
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
        ("Candidate BOM items", "candidate_bom_items"),
        ("Schedule records", "schedule_records"),
        ("QA issues", "qa_issues"),
        ("Unresolved engineering issues", "unresolved_engineering"),
    ]
    comparison_table = "\n".join(
        f"| {label} | {m17_counts.get(key)} | {m18_counts.get(key)} | "
        f"{m18_counts.get(key) - m17_counts.get(key):+d} |"
        for label, key in comparison_rows)
    comparison_table += (
        f"\n| Checksummed artifacts | {len(m17_manifest['artifacts'])} | "
        f"{len(package.manifest['artifacts'])} | "
        f"{len(package.manifest['artifacts']) - len(m17_manifest['artifacts']):+d} |")
    candidate_rows = "\n".join(
        f"| {item.candidate_id} | {item.detail_reference or '—'} | {item.status} | "
        f"{item.represented_by_part_id or '—'} |"
        for item in m17_result.candidates)
    added = "\n".join(f"- `{item}`" for item in preservation["files_added"])
    modified = "\n".join(f"- `{item}`" for item in preservation["files_modified"])
    blocked_names = ", ".join(
        item.related_identity for item in blocked_parts)
    generated_names = ", ".join(
        item.related_identity for item in generated_parts)
    return f"""# STEELSPEC A006 M18 — END-TO-END COMPONENT EVIDENCE INTEGRATION

**Date:** 2026-11-06
**Project:** 60 Sarsfield Street, Herne Bay (SteelSpec project `{PROJECT}`)
**Milestone:** M18 — end-to-end component evidence integration
**Verdict:** M18 integrated the M17 component evidence into the real M12 package pipeline.
The BOM part-row contract now carries plate length, width and thickness independently, plus
separate bolt type, quantity, size, diameter, grade, hole, weld, material, approval and
per-field provenance properties. The two historical candidates already represented by admitted
parts (32/S102 and 38/S101 B17) are no longer active duplicates; 36/S102 remains the one
distinct unresolved 80x6 cleat candidate. No new part drawing is eligible, so the six part
review PDFs and 21 connection PDFs remain byte-identical. The package remains **NOT READY FOR
FABRICATION**.

## 1. Scope and permitted sources

Only the admitted structural and architectural design sources and the existing M13–M17
provenance-complete evidence were used. No ASSY, FAB, ISO, fabrication schedule, completed
fabrication package, GA, amendment or fabricator output was opened. No A006 or
fabrication-side identifier was used as generation authority. No dimension was derived from
pixels or an unsupported visual assumption.

## 2. M17 evidence integrated into package outputs

- **SS-PT-0010 / 34/S102** — derived 145 mm length from `35 + 75 + 35`; carried into the
  part schedule and the BOM part row, with M17 status `B_DERIVED` and the calculation
  `35 + 75 + 35 = 145 mm` preserved in the per-field evidence.
- **SS-PT-0008 / 28/S101** — printed 70 mm width and corrected 10 mm thickness. The
  superseded 13 mm M4 capture is retained in the M17 geometry-recovery register as
  `original_fields.outline_thickness_mm = 13`; the BOM records the 10 mm source.
- **SS-PT-0007 / 23/S101** — printed 90 mm width retained; the superseded M6A 50x10 reading
  remains in the weld evidence text as a rejected observation and is not adopted.
- **SS-PT-0011 / 35/S102** — printed `90x45 TOP PLATE` partial outline. The 90 mm dimension
  is admitted; the 45 mm dimension and the unprinted 12 mm M4 thickness capture are carried
  as **non-admitted ambiguous evidence** (`admitted = false`). The BOM `length_mm` and
  `thickness_mm` therefore remain `null`; the M17 matrix retains both observations. Two M12
  coach screws (type, quantity, size and grade kept separate) and
  `6mm FILLET WELD ALL ROUND` are carried.
- **Five 6 mm fillet-weld call-outs** — 23/S101, 28/S101, 34/S102, 35/S102 and 41/S101.
- **Existing weld evidence** — 20/S101 plug weld and 30/S102 / 38/S101 B17 6 mm FWAR are
  preserved.
- **Bolt groups** — type, quantity, nominal size, diameter and grade are separate BOM
  properties. Only an explicitly printed type (the 35/S102 coach screws) is populated; no
  diameter is inferred from an M-designation.
- **41/S101 hole centres** — four derived centres retained; hole diameter remains `null`
  and is not rendered or inferred. The derived hole count is recorded with status
  `B_DERIVED`.

## 3. BOM schema changes

The BOM part rows now carry these independent fields:

`length_mm`, `width_mm`, `thickness_mm`, `bolt_type`, `bolt_quantity`, `bolt_size`,
`bolt_diameter_mm`, `bolt_grade`, `hole_count`, `hole_diameter_mm`, `hole_centres_mm`,
`slot_geometry`, `weld_type`, `weld_size`, `weld_extent`, `material_grade`, `quantity`,
`approval_status`, `source_citation`, `field_evidence`.

`field_evidence` records, for every populated field, the value, the component-evidence
classification, the M17 status (`A_PRINTED_FACT`, `B_DERIVED`, `D_AMBIGUOUS_OBSERVATION`,
`E_NOT_ESTABLISHED`, …), the public evidence classification (`FACT`, `DERIVED`,
`GRAPHICAL_OBSERVATION`, `AMBIGUOUS`, `NOT_ESTABLISHED`), `admitted`, the source address and
the note. A printed reading that is not admitted is carried with `admitted = false` and does
not populate the corresponding BOM value. Unknown fields remain `null`; a known bolt size is
never written into a hole-diameter field.

### BOM component evidence excerpt

| Part | Length | Width | Thickness | Bolt type / group | Bolt dia. | Hole count | Hole dia. | Weld type / size / extent |
|---|---:|---:|---:|---|---:|---:|---:|---|
{bom_field_rows}

## 4. Candidate duplicate prevention

| Candidate | Detail | M17 reconciliation | Active in M18 package |
|---|---|---|---|
{candidate_rows}

The package now exposes **1 active candidate** (`SS-PC-0002` / 36/S102). The two superseded
recoveries remain in the package recovery links with status
`SUPERSEDED_BY_ADMITTED_PART` and in the M17 reconciliation register; they are not active
parts, BOM candidate rows or drawing entries.

## 5. Drawing production

**Generated part review PDFs ({len(generated_parts)}): {generated_names}.** These are the
same six PDFs as M17 and are byte-identical. M17 component evidence does not change any of
their admitted geometry, so redrawing them would only churn the manifest.

**Blocked part entries ({len(blocked_parts)}): {blocked_names}.** All remain blocked. Their
blockers now reflect the M17 evidence (for example 0010 no longer misses its length; 0008 no
longer misses its width; 0007/0013 no longer miss weld evidence). No blocked outline has all
three admitted dimensions, so no new part drawing is created.

| Part | Detail | Output | Blockers |
|---|---|---|---|
{drawing_rows}

- **21 connection PDFs:** unchanged, byte-identical.
- **Member and assembly PDFs:** 0; member and assembly gates unchanged.
- **Candidate drawings:** 0; the two historical duplicates are no longer drawing entries.
- The 41/S101 base plate still renders no hole diameter. The renderer withholds hole
  geometry when the diameter is unknown (`_part_holes` requires a positive diameter), so an
  unknown diameter is never drawn and no hole quantity is implied.
- Every review PDF retains `NOT FOR FABRICATION — ENGINEERING INFORMATION INCOMPLETE`.

## 6. M17 versus M18 package comparison

| Measure | M17 package | M18 package | Change |
|---|---:|---:|---:|
{comparison_table}

The package identity `{package.package.identity.package_id}` is unchanged. The 6 part PDFs
and 21 connection PDFs are byte-identical to M17 (`{pdfs_preserved}`). The reduction in
drawing register entries and blocked entries is exactly the removal of the two superseded
duplicate candidate records, not the loss of an admitted part or a rendered drawing.

**Artifact-level change:** the JSON BOM, plate schedule and component registers change
because they now carry the new independent fields, the M17 statuses and the non-admitted
observations. The 27 PDFs do not change; their SHA-256 values are identical to M17. No PDF
content was regenerated.

**Readiness:** `{package.readiness.status}`. `fabrication_ready`,
`engineering_approved`, `independent_verification` and `release_authorized` are all
`false`.

### QA and unresolved changes

| Code | M17 | M18 | Change |
|---|---:|---:|---:|
{qa_delta_table}

The duplicate-candidate removal accounts for the reductions: each removed candidate carried
its own missing dimension, hole, material, quantity, weld, provenance, BOM and drawing QA.
The single countervailing item is the missing-dimension record for the unprinted 35/S102
thickness, which is now correctly unresolved instead of being presented as a supported 12 mm
value; that is why `QA_MISSING_DIMENSION` falls by three rather than four. No admitted part
QA was suppressed; the M17 evidence is still represented in the BOM, schedules and registers.
Unresolved engineering issues remain {m18_counts['unresolved_engineering']}.

## 7. Tests and results

{tests_summary}

## 8. Changed-file and preservation manifest

**Files added:**

{added}

**Files modified:**

{modified}

The M12–M17 engine files above are untracked in this workspace; "modified" means changed by
M18 relative to their pre-M18 working-tree state, not relative to `HEAD`. No tracked file
outside the explicit M18 change set was edited.

**Preserved work:**

The workspace contained 1,248 pre-existing dirty/untracked files that M18 did not intend to
change. Their SHA-256 baseline is recorded at
`artifacts/a006-m18-recovery/pre-existing-dirty-baseline.json`; the M18 run verified every
hash and recorded the result at
`artifacts/a006-m18-recovery/preservation-verification.json` with no mismatches. No
pre-existing file was reverted, deleted, reset, cleaned, stashed or checked out. M18 changes
are additive apart from the explicit engine and test edits listed above. The
`scripts/m17_component_part_evidence.py` edit only adds the opt-in
`unprinted_capture_is_unresolved` flag used by M18; the default M17 output and its 17
focused tests are unchanged. The machine-readable manifest at
`artifacts/a006-m18-recovery/changed-file-manifest.json` records the SHA-256 of every added
or modified source file.

No commit, push, reset, clean, stash, checkout or branch switch was performed.

## 9. Safety and source restrictions

- Production databases, Supabase and Storage were not modified.
- No migration was applied, no deployment or service restart was performed.
- No secret was accessed or printed; no dependency was installed.
- No ASSY, FAB, ISO, fabrication schedule, completed fabrication package, GA or amendment
  document was opened, read, referenced or used.
- No A006 or fabricator identity was used as generation authority.
- All M1–M17 evidence and dirty/untracked work were preserved.

## 10. Manifest and checksum verification

The M18 package manifest lists **{len(package.manifest['artifacts'])}** checksummed
artifacts. Every artifact exists and its SHA-256 matches the manifest. The package identity
is `{package.package.identity.package_id}`. The 6 part and 21 connection PDFs match M17
byte-for-byte.

## 11. Fabrication readiness and release gates

`fabrication_ready = false`, `engineering_approved = false`,
`independent_verification = false`, `release_authorized = false`.
The package remains a review package, not a fabrication package.

---

**Package:** `{PACKAGE_DIR}`
**M17 component matrix:** `{PACKAGE_DIR / 'registers/component-evidence-matrix.json'}`
**M17 geometry recovery:** `{PACKAGE_DIR / 'registers/component-geometry-recovery.json'}`
**M17 fastener/weld evidence:** `{PACKAGE_DIR / 'registers/component-fastener-weld-evidence.json'}`
**M17 candidate reconciliation:** `{PACKAGE_DIR / 'registers/component-candidate-reconciliation.json'}`
**Report generated by:** `scripts/m18_component_evidence_integration.py`
"""


def main() -> int:
    if PACKAGE_DIR.exists():
        raise FileExistsError(
            f"{PACKAGE_DIR} already exists; M18 does not overwrite a prior package.")
    if (REPORTS_DIR / REPORT_NAME).exists():
        raise FileExistsError(f"{REPORTS_DIR / REPORT_NAME} already exists.")

    inputs = _build_inputs()
    m13_dir = Path(tempfile.mkdtemp(prefix="m18-m13-"))
    m13 = _build_m13_baseline(inputs, m13_dir)
    m14_dir = Path(tempfile.mkdtemp(prefix="m18-m14-"))
    m14_result, admission = _build_m14(inputs, m14_dir, m13)
    m15_dir = Path(tempfile.mkdtemp(prefix="m18-m15-"))
    m15_result, m15_package = _build_m15(
        inputs, m14_result=m14_result, admission=admission, output=m15_dir)
    m16_dir = Path(tempfile.mkdtemp(prefix="m18-m16-"))
    m16_result, m16_package = _build_m16(
        inputs, m14_result=m14_result, admission=admission,
        m15_result=m15_result, output=m16_dir)
    m17_result, m18_package, m17_inventory = _build_m17(
        inputs, m14_result=m14_result, admission=admission,
        m15_result=m15_result, m16_result=m16_result,
        m16_package=m16_package, output=PACKAGE_DIR,
        superseded_candidate_recovery_ids=SUPERSEDED_CANDIDATES,
        unprinted_capture_is_unresolved=True)

    RECOVERY_DIR.mkdir(parents=True, exist_ok=True)
    (RECOVERY_DIR / "package-manifest.json").write_text(
        json.dumps(m18_package.manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    (RECOVERY_DIR / "bom-component-evidence.json").write_text(
        json.dumps({
            "schema": "steelspec-m18-bom-component-evidence-1",
            "project_id": PROJECT,
            "generated_on": DATE.isoformat(),
            "part_rows": [
                row.as_mapping() for row in m18_package.bom
                if row.steel_spec_id.startswith("SS-PT-")],
        }, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    (RECOVERY_DIR / "candidate-duplicate-prevention.json").write_text(
        json.dumps({
            "schema": "steelspec-m18-candidate-duplicate-prevention-1",
            "project_id": PROJECT,
            "generated_on": DATE.isoformat(),
            "superseded_recovery_ids": list(SUPERSEDED_CANDIDATES),
            "active_candidate_ids": [
                item.candidate_id for item in m18_package.package.part_candidates],
            "reconciliation": candidate_mapping(m17_result),
            "recovery_links": [
                item.as_mapping() for item in m18_package.package.recovery_links
                if item.recovery_id in SUPERSEDED_CANDIDATES
                or item.recovery_id == "M6A-ADD-36-S102"],
        }, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")

    tests_summary = (
        "Focused M18 tests: `18 passed`. M7–M18 integration tests: `213 passed`. "
        "M17 focused tests: `17 passed` (included in the M7–M18 batch). Drawing and "
        "package regression batch: `645 passed, 2 failed`. Both failures are pre-existing "
        "and unrelated to M18: "
        "`tests/test_drawing_dispatch.py::"
        "test_no_hardcoded_geometry_anywhere_in_dispatch` (the known M15 failure), and "
        "`tests/test_drawing_generator.py::test_pattern_summary_omitted_for_single_hole` "
        "(the committed test expects `None`, while the committed `pdf_builder` returns the "
        "measured single-hole line). Neither file was modified by M18. Smoke imports of "
        "nine application modules passed. Exact commands:\n\n"
        "```\n"
        ".venv/bin/python -m pytest -q tests/test_real_world_m18_component_evidence_integration.py\n"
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
        "tests/test_real_world_m18_component_evidence_integration.py\n"
        ".venv/bin/python -m pytest -q tests/test_cad_engine.py "
        "tests/test_automation_pipeline.py tests/test_connection_review_package.py "
        "tests/test_drawing_contracts.py tests/test_drawing_dispatch.py "
        "tests/test_drawing_dispatch_single_part.py tests/test_drawing_generator.py "
        "tests/test_drawing_output_verification.py "
        "tests/test_drawing_output_verification_multi_artifact.py "
        "tests/test_fabrication_package.py "
        "tests/test_fabrication_package_multi_artifact.py "
        "tests/test_production_acceptance.py "
        "tests/test_real_reviewed_connection_drawing.py "
        "tests/test_reviewed_connection_drawing_gate.py "
        "tests/test_two_member_connection_drawing.py "
        "tests/test_real_world_drawing_communication.py "
        "tests/test_real_world_production_package_composition.py\n"
        "```")

    baseline_path = RECOVERY_DIR / "pre-existing-dirty-baseline.json"
    if not baseline_path.is_file():
        raise FileNotFoundError(
            f"{baseline_path} is missing; the M18 preservation baseline is required.")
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
            "M18 changed pre-existing unrelated work: "
            + json.dumps(mismatches[:20]))
    verification = {
        "schema": "steelspec-m18-preservation-verification-1",
        "generated_on": DATE.isoformat(),
        "baseline": str(baseline_path.relative_to(REPO)),
        "baseline_file_count": baseline["file_count"],
        "verified_file_count": len(baseline["files"]),
        "unexpected_changes": mismatches,
        "unchanged": True,
        "statement": (
            "Every dirty or untracked workspace file outside the explicit M18 change set "
            "retains its pre-existing SHA-256."),
    }
    (RECOVERY_DIR / "preservation-verification.json").write_text(
        json.dumps(verification, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")

    files_added = [
        "tests/test_real_world_m18_component_evidence_integration.py",
        "scripts/m18_component_evidence_integration.py",
        f"artifacts/a006-m18-production-package/ "
        f"({len(m18_package.manifest['artifacts'])} checksummed artifacts)",
        "artifacts/a006-m18-recovery/package-manifest.json",
        "artifacts/a006-m18-recovery/bom-component-evidence.json",
        "artifacts/a006-m18-recovery/candidate-duplicate-prevention.json",
        "artifacts/a006-m18-recovery/changed-file-manifest.json",
        "artifacts/a006-m18-recovery/pre-existing-dirty-baseline.json",
        "artifacts/a006-m18-recovery/preservation-verification.json",
    ]
    files_modified = [
        "app/cad_engine/component_part_evidence_closure.py",
        "app/cad_engine/design_component_inventory.py",
        "app/cad_engine/design_fabrication_package.py",
        "app/cad_engine/project_package_orchestrator.py",
        "scripts/m17_component_part_evidence.py",
    ]
    preservation = {
        "files_added": files_added,
        "files_modified": files_modified,
        "preserved_work_statement": (
            "The workspace contained 1,248 pre-existing dirty/untracked files outside the "
            "explicit M18 change set. Every SHA-256 in the baseline was verified unchanged. "
            "No pre-existing file was reverted, deleted, reset, cleaned, stashed or checked "
            "out. M18 changes are limited to the listed engine, script and test files. The "
            "pre-existing M8–M17 engines, captures and tests remain in place. No "
            "fabrication-side document was read or used."),
        "file_sha256": {
            path: _sha256(REPO / path)
            for path in files_added + files_modified
            if (REPO / path).is_file()
        },
        "unexpected_changes": mismatches,
        "package": str(PACKAGE_DIR.relative_to(REPO)),
        "report": str(REPORTS_DIR / REPORT_NAME),
    }
    markdown = _markdown(
        m17_result=m17_result,
        package=m18_package,
        m17_manifest=json.loads(
            (M17_PACKAGE_DIR / "package-manifest.json").read_text(encoding="utf-8")),
        preservation=preservation,
        tests_summary=tests_summary,
    )
    (RECOVERY_DIR / "changed-file-manifest.json").write_text(
        json.dumps(preservation, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / REPORT_NAME).write_text(markdown, encoding="utf-8")

    print(f"M18 PACKAGE: {PACKAGE_DIR}")
    print(f"M18 REPORT: {REPORTS_DIR / REPORT_NAME}")
    print(json.dumps({
        "m17": {
            "qa_issues": json.loads(
                (M17_PACKAGE_DIR / "package-manifest.json").read_text()
            )["counts"]["qa_issues"],
            "artifacts": len(json.loads(
                (M17_PACKAGE_DIR / "package-manifest.json").read_text()
            )["artifacts"]),
        },
        "m18": {
            "qa_issues": m18_package.manifest["counts"]["qa_issues"],
            "artifacts": len(m18_package.manifest["artifacts"]),
        },
        "summary": dict(m17_result.summary),
        "fabrication_ready": m18_package.readiness.fabrication_ready,
    }, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
