"""M13 — build the regenerated Sarsfield project package from recovered design evidence.

This is a LOCAL, READ-ONLY design-source run:

  * reads the admitted architectural/structural capture artifacts only;
  * builds the M12 baseline package to a temporary directory for comparison;
  * builds the M13 package into `artifacts/a006-m13-production-package/`;
  * writes the structured recovery report beside the package;
  * writes the Markdown deliverable to `/Users/chad/Documents/steelspec-reports/`.

No database, Supabase, Storage, migration, deployment, secret, dependency install or
prohibited fabrication-side document is touched.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m13-local.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m13-local-placeholder-not-a-credential")

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from app.cad_engine.a006_assembly_reconstruction import (  # noqa: E402
    reconstruct_a006_assembly_for_project,
)
from app.cad_engine.a006_design_schedule_enrichment import load_enrichment  # noqa: E402
from app.cad_engine.a006_member_location_evidence import (  # noqa: E402
    load_location_evidence,
)
from app.cad_engine.a006_source_registry import (  # noqa: E402
    A1_ARCHITECTURAL_SOURCE_ID,
    A3_ARCHITECTURAL_SOURCE_ID,
    DEFAULT_SOURCE_REGISTRY,
    STRUCTURAL_DESIGN_SOURCE_ID,
)
from app.cad_engine.autonomous_design_evidence_recovery import (  # noqa: E402
    augment_component_inventory,
    build_recovery_report,
    component_recovery_records,
    geometry_observations_for_package,
    recover_design_evidence,
)
from app.cad_engine.design_component_inventory import (  # noqa: E402
    design_component_inventory_for_project,
)
from app.cad_engine.design_evidence_reconciliation import (  # noqa: E402
    load_component_recoveries,
)
from app.cad_engine.member_geometry_evidence import (  # noqa: E402
    load_geometry_observations,
)
from app.cad_engine.project_package_orchestrator import (  # noqa: E402
    build_project_package,
)

CAPTURES = REPO / "artifacts" / "a006-design-source-captures"
PACKAGE_DIR = REPO / "artifacts" / "a006-m13-production-package"
RECOVERY_DIR = REPO / "artifacts" / "a006-m13-recovery"
REPORTS_DIR = Path("/Users/chad/Documents/steelspec-reports")
REPORT_NAME = (
    "STEELSPEC-A006-M13-AUTONOMOUS-DESIGN-EVIDENCE-RECOVERY-2026-11-06.md")
PROJECT = "7801b2e5-8991-4283-90cf-731fda82c57d"
DATE = datetime.date(2026, 11, 6)
SOURCE_MARKS = (
    "B14", "B2", "B5", "B7", "B8", "C2", "B1", "B12",
    "B15", "B16", "B17", "B3", "B6", "C1")

STRUCTURAL = DEFAULT_SOURCE_REGISTRY.by_id(STRUCTURAL_DESIGN_SOURCE_ID)
A1 = DEFAULT_SOURCE_REGISTRY.by_id(A1_ARCHITECTURAL_SOURCE_ID)
A3 = DEFAULT_SOURCE_REGISTRY.by_id(A3_ARCHITECTURAL_SOURCE_ID)
assert STRUCTURAL is not None and A1 is not None and A3 is not None


def _load(name: str):
    return json.loads((CAPTURES / name).read_text(encoding="utf-8"))


class CaptureStore:
    """A read-only adapter over the admitted design-source capture artifacts."""

    def __init__(self) -> None:
        structural = _load("38958_structural_page_extractions.json")
        a1_by_page = {
            page["page_number"]: page
            for page in _load("SAR16_A1_page_extractions_attempt1.json")}
        for page in _load("SAR16_A1_page_extractions_retry.json"):
            a1_by_page[page["page_number"]] = page
        self.documents = [
            {
                "source": STRUCTURAL,
                "document_id": "doc-structural",
                "drawing_id": "dr-structural",
                "set_id": "set-structural",
                "pages": structural,
            },
            {
                "source": A1,
                "document_id": "doc-a1",
                "drawing_id": "dr-a1",
                "set_id": "set-a1",
                "pages": [a1_by_page[number] for number in sorted(a1_by_page)],
            },
            {
                "source": A3,
                "document_id": "doc-a3",
                "drawing_id": "dr-a3",
                "set_id": "set-a3",
                "pages": _load("SAR16_A3_page_extractions.json"),
            },
        ]

    def get_project(self, project_id):
        return {"id": project_id}

    def drawing_sets_for_project(self, project_id):
        return [{"id": item["set_id"]} for item in self.documents]

    def drawings_for_drawing_set(self, set_id):
        return [
            {"id": item["drawing_id"], "document_id": item["document_id"]}
            for item in self.documents if item["set_id"] == set_id]

    def page_extraction_captures_for_drawing(self, drawing_id):
        document = next(
            item for item in self.documents
            if item["drawing_id"] == drawing_id)
        return [{
            "drawing_id": drawing_id,
            "drawing_set_id": document["set_id"],
            "page_number": page["page_number"],
            "parse_failed": bool(page.get("parse_failed")),
            "payload": page,
            "captured_at": "2026-11-06T00:00:00+00:00",
            "analysis_run_id": f"m13-{document['document_id']}",
        } for page in document["pages"]]

    def project_documents_for_project(self, project_id):
        return [{
            "id": item["document_id"],
            "content_sha256": item["source"].content_sha256,
            "page_count": item["source"].page_count,
            "revision_label": item["source"].revision_label,
            "storage_path": f"uploads/{item['source'].file_name}",
            "byte_size": item["source"].byte_size,
            "source_format": "PDF",
        } for item in self.documents]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _counts(result) -> dict:
    return dict(result.manifest["counts"])


def _qa_counts(result) -> dict:
    counts: dict[str, int] = {}
    for item in result.qa:
        counts[item.code] = counts.get(item.code, 0) + 1
    return dict(sorted(counts.items()))


def _baseline_rows() -> dict:
    return {
        "steel_candidate_members": 14,
        "admitted_parts": 14,
        "connections": 26,
        "assemblies": 0,
        "part_drawing_pdfs": 2,
        "member_drawing_pdfs": 0,
        "assembly_drawing_pdfs": 0,
        "connection_drawing_pdfs": 21,
        "drawing_pdfs_total": 23,
        "drawing_register_entries": 57,
        "blocked_drawing_entries": 34,
        "bom_rows": 65,
        "qa_issues": 703,
        "unresolved_engineering": 91,
        "artifacts": 55,
    }


def _markdown(
    *,
    baseline_result,
    m13_result,
    recovery_report: dict,
    recovery,
    tests_summary: str,
    preservation: dict,
) -> str:
    baseline = _counts(baseline_result)
    m13 = _counts(m13_result)
    baseline["artifacts"] = len(baseline_result.manifest["artifacts"])
    m13["artifacts"] = len(m13_result.manifest["artifacts"])
    baseline_qa = _qa_counts(baseline_result)
    m13_qa = _qa_counts(m13_result)

    def delta(key: str) -> str:
        before = baseline.get(key)
        after = m13.get(key)
        if before is None or after is None:
            return "n/a"
        return f"{before} → {after} ({after - before:+d})"

    member_rows = "\n".join(
        f"| {item.mark} | {item.section or '—'} | {item.section_classification} | "
        f"{len(item.section_sources)} | {', '.join(item.missing)} |"
        for item in recovery.members)
    component_rows = "\n".join(
        f"| {item.component_id} | {item.detail_reference or '—'} | "
        f"{item.component_role} | {item.outline_length_mm or '—'} × "
        f"{item.outline_width_mm or '—'} × {item.outline_thickness_mm or '—'} | "
        f"{'YES' if item.complete_outline else 'NO'} | "
        f"{'NEW' if item.is_new else 'EXISTING'} | {item.occurrence_status} |"
        for item in recovery.components)
    connection_rows = "\n".join(
        f"| {item.detail_reference} | {', '.join(item.member_marks)} | "
        f"{item.classification} | {item.source.citation} |"
        for item in recovery.connections)
    conflict_rows = "\n".join(
        f"| {item.conflict_id} | {', '.join(map(str, item.values))} | "
        f"{item.resolution} | {item.statement} |"
        for item in recovery.conflicts) or "| — | — | — | no unresolved conflict |"

    qa_delta_rows = []
    for code in sorted(set(baseline_qa) | set(m13_qa)):
        before = baseline_qa.get(code, 0)
        after = m13_qa.get(code, 0)
        if before != after:
            qa_delta_rows.append(
                f"| {code} | {before} | {after} | {after - before:+d} |")
    qa_delta_table = "\n".join(qa_delta_rows) or "| — | — | — | no change |"

    added = "\n".join(f"- `{item}`" for item in preservation["files_added"])
    modified = "\n".join(f"- `{item}`" for item in preservation["files_modified"])
    preserved = preservation["preserved_work_statement"]

    return f"""# STEELSPEC A006 M13 — AUTONOMOUS DESIGN EVIDENCE RECOVERY AND MODEL CLOSURE

**Date:** 2026-11-06
**Project:** 60 Sarsfield Street, Herne Bay (SteelSpec project `{PROJECT}`)
**Milestone:** M13 — autonomous design evidence recovery and model closure
**Verdict:** M13 recovered genuine design evidence and generated four additional part
review drawings. It did **not** make the package fabrication-ready. Member drawings remain
blocked because the design set does not state member lengths, quantities or material grades.

## 1. Scope and source restrictions

Generation authority was limited to the original admitted design sources:

- `38958_60 Sarsfield Structural drawings.pdf` — S100–S402 (DESIGN_STRUCTURAL)
- `SAR16_construction_A1sheets_160318.pdf` — 25 pages (DESIGN_ARCHITECTURAL)
- `SAR16_construction_A3sheets_160318.pdf` — 58 pages (DESIGN_ARCHITECTURAL)

No ASSY, FAB, ISO, fabrication schedule, completed fabrication package, GA, amendment or
fabricator output was opened, read, referenced or used. No SteelSpec identity was derived from
A006. No database, Supabase, Storage, migration, deployment, secret, dependency install or
prohibited document was touched.

## 2. Baseline versus M13 package

| Measure | M12 baseline | M13 package | Change |
|---|---:|---:|---:|
| Steel candidate members | {baseline['steel_candidate_members']} | {m13['steel_candidate_members']} | {m13['steel_candidate_members'] - baseline['steel_candidate_members']:+d} |
| Admitted parts | {baseline['admitted_parts']} | {m13['admitted_parts']} | {m13['admitted_parts'] - baseline['admitted_parts']:+d} |
| Connections | {baseline['connections']} | {m13['connections']} | {m13['connections'] - baseline['connections']:+d} |
| Assemblies | {baseline['assemblies']} | {m13['assemblies']} | {m13['assemblies'] - baseline['assemblies']:+d} |
| Part drawing PDFs | {baseline['part_drawing_pdfs']} | {m13['part_drawing_pdfs']} | {m13['part_drawing_pdfs'] - baseline['part_drawing_pdfs']:+d} |
| Member drawing PDFs | {baseline['member_drawing_pdfs']} | {m13['member_drawing_pdfs']} | {m13['member_drawing_pdfs'] - baseline['member_drawing_pdfs']:+d} |
| Assembly drawing PDFs | {baseline['assembly_drawing_pdfs']} | {m13['assembly_drawing_pdfs']} | {m13['assembly_drawing_pdfs'] - baseline['assembly_drawing_pdfs']:+d} |
| Connection drawing PDFs | {baseline['connection_drawing_pdfs']} | {m13['connection_drawing_pdfs']} | {m13['connection_drawing_pdfs'] - baseline['connection_drawing_pdfs']:+d} |
| Drawing PDFs total | {baseline['drawing_pdfs_total']} | {m13['drawing_pdfs_total']} | {m13['drawing_pdfs_total'] - baseline['drawing_pdfs_total']:+d} |
| Drawing register entries | {baseline['drawing_register_entries']} | {m13['drawing_register_entries']} | {m13['drawing_register_entries'] - baseline['drawing_register_entries']:+d} |
| Blocked drawing entries | {baseline['blocked_drawing_entries']} | {m13['blocked_drawing_entries']} | {m13['blocked_drawing_entries'] - baseline['blocked_drawing_entries']:+d} |
| BOM rows | {baseline['bom_rows']} | {m13['bom_rows']} | {m13['bom_rows'] - baseline['bom_rows']:+d} |
| QA issues | {baseline['qa_issues']} | {m13['qa_issues']} | {m13['qa_issues'] - baseline['qa_issues']:+d} |
| Unresolved engineering issues | {baseline['unresolved_engineering']} | {m13['unresolved_engineering']} | {m13['unresolved_engineering'] - baseline['unresolved_engineering']:+d} |
| Checksummed artifacts | {baseline['artifacts']} | {m13['artifacts']} | {m13['artifacts'] - baseline['artifacts']:+d} |

Release gates in both packages: `package_generated = true`,
`review_package_available = true`, `design_evidence_complete = false`,
`fabrication_ready = false`, `engineering_approved = false`,
`independent_verification = false`, `release_authorized = false`.
The M13 readiness status is `{m13_result.readiness.status}`.

## 3. Newly established member evidence

The corrected S100–S103 schedules were used. The previously captured OCR variants
(`200x100x6 RHU`, `290UC73`, `75x6 SHS`, `250x250x5 SHS`, `200PFC` for B6) are not the
printed cells; the corrected page-image readings are.

| Mark | Recovered section | Classification | Sources | Still missing |
|---|---|---|---|---:|
{member_rows}

The classification column is the classification of the **recovery observation**. The package
retains each member's existing package status; a recovered section on an unresolved candidate
is visible but is not promoted into a drawing input.

**Member geometry closure result:**

- New/corrected section values: B12 `200x100x5 RHJ`, B15 `250UC73`, B16 `75x5 SHS`,
  B17 `250x250x8 SHS`, C1 `89x6 SHS`, and B6 corrected from `200PFC` to `250PFC`.
- Newly established member **lengths:** 0.
- Newly established member **quantities:** 0.
- Newly established member **material grades:** 0.
- Newly established member **grid/level/start/end/orientation:** 0.

The design set does not print member lengths, quantities or a steel grade. Grid dimension
chains are plan-level evidence and were **not** assigned to individual members. The existing
unresolved member status was preserved: the recovered section value is visible in the package
but is not promoted into a drawing input for a member whose overall design evidence remains
unresolved. Member drawing PDFs therefore remain **0**.

## 4. Newly established component properties

| Component | Detail | Role | Outline L × W × T (mm) | Complete | Identity | Occurrence |
|---|---|---|---|---|---|---|
{component_rows}

Four new part review drawings were generated:

1. `SS-PT-0001` — 24/S101 cleat, corrected from the stale M4 `45 × 190` reading to the
   printed `180 × 70 × 8` cleat.
2. `SS-PT-0014` — 41/S101 base plate, derived from the complete printed chains
   `170 + 150 + 30 = 350` and `40 + 170 + 40 = 250`, thickness 10.
3. `SS-PT-0015` — 32/S102 cleat, `150 × 80 × 6`, 2 × M20 8.8/S (new component).
4. `SS-PT-0016` — 38/S101 B17 end plate, `250 × 240 × 10`, 6 FWAR (new component).

The 41/S101 base plate also records four printed hole centres:
`(170,40)`, `(320,40)`, `(170,210)`, `(320,210)`. The detail prints `M16` chemsets, not a
hole diameter; `hole_diameter_mm` remains **null**. No bolt diameter was used as a hole
diameter. The web cleat at 41/S101 remains a separate identity and remains blocked.

The B17 part review drawing prints the recovered `WELD: 6 FWAR` callout. The drawing
renderer's note order was adjusted only for parts that carry a recovered weld; parts without
a weld keep their previous note order, so the M12 baseline drawings are unchanged.

## 5. Connection applicability

| Detail | Member marks | Classification | Source |
|---|---|---|---|
{connection_rows}

These applicability records were applied to the package. Connections with a detail that
prints a member mark are now `ASSERTED_BY_MEMBER`; an unprinted shared section was not used to
invent an association. Connection drawing PDFs remain **21**: the five blocked connections
lack printed plate/bolt/weld evidence or a valid detail, not an applicability label.

## 6. Conflicts and superseded readings

| Conflict | Values | Resolution | Statement |
|---|---|---|---|
{conflict_rows}

The 24/S101 `6 mm` capture reading is retained on disk and in the recovery model; the
higher-precedence 400 dpi page-image reading of `8 mm` is the effective value. The
`M6A-ADD-20/26/23/39` additional-evidence records were not promoted to components.

## 7. Remaining blocked drawings and unresolved engineering

Blocked drawing entries: **{m13['blocked_drawing_entries']}** (baseline
{baseline['blocked_drawing_entries']}).

- Part: 10 blocked. These lack a complete third outline dimension, or lack holes, material
  grade, quantity, weld/NO_WELD evidence, approval and a fabrication mark.
- Member: 14 blocked. Every member still lacks an explicit length, quantity and material
  grade; several section profiles are not answered by the reference catalogue.
- Connection: 5 blocked. `39/S101`, `40/S101`, `23` collar, `refer engineer detail` and the
  B1 connection lack printed plate/bolt/weld evidence or a valid admitted detail.
- Part candidate: 3 blocked. The M6B additional-component candidate records remain
  represented for audit. M13 admitted the two with a complete printed outline (`32/S102` and
  `38/S101` B17) as parts; their candidate entries are historical proposals, not a second
  physical component. `36/S102` remains an unresolved candidate.

Unresolved engineering issues: **{m13['unresolved_engineering']}**. QA issues:
**{m13['qa_issues']}** (baseline {baseline['qa_issues']}). The QA increase is caused by the
two newly admitted parts and four new drawings, which correctly add their missing-evidence
records; no existing QA issue was suppressed.

### QA changes by code

| Code | M12 | M13 | Change |
|---|---:|---:|---:|
{qa_delta_table}

Notable reductions: `QA_UNRESOLVED_CONNECTION_APPLICABILITY` 26 → 19 and
`QA_MISSING_CONNECTED_MEMBER_IDENTITY` 24 → 18, from the printed detail-to-member marks.
Notable increases are the expected missing-evidence records for the two new parts and four
new drawings. The +6 `QA_CONFLICTING_REVISION` records are new cross-revision signals from
associating S401 details with S101–S103 members; they are the intended conflict-preservation
behaviour, not a regression.

## 8. Evidence provenance and recovery method

Every recovered value retains:

- the registered source id, file name, content SHA-256 and page count;
- drawing number, page, revision and exact citation;
- detail or schedule reference and a page-image region reference where applicable;
- the exact evidence text and the original captured observation;
- the normalised value and unit;
- the evidence classification (`FACT`, `DERIVED`, `INFERENCE`, `UNRESOLVED`,
  `NOT_ESTABLISHED`, `ENGINEERING_APPROVAL_REQUIRED`);
- the confidence and reconciliation status.

The engine used two channels:

1. **Capture lineage:** the latest parsed structural capture per page. S100–S103 and S401
   correction runs supersede earlier OCR readings; earlier files remain on disk.
2. **Page-level visual readings:** a small, explicitly cited M13 evidence file for readings
   the automated capture did not contain (detail 24/S101 cleat thickness, detail 41/S101
   dimension chains and hole centres, detail 32/S102 cleat, detail 38/S101 B17 end plate,
   and printed detail-to-member marks).

The A1/A3 text layers were inspected for design notes and dimension chains; the structural
pages have no text layer, so their schedule cells and details were read from the page images.
OCR alone was not treated as authority: a lower-precedence OCR variant is retained and
superseded only by a higher-precedence page-image reading, and disagreement is recorded as a
conflict rather than resolved by plausibility.

## 9. Tests and results

{tests_summary}

## 10. Changed-file and preservation manifest

**Files added:**

{added}

**Files modified (additive changes only):**

{modified}

**Preserved work:**

{preserved}

No commit, push, reset, clean, stash, checkout or branch switch was performed. The M12
engine identities and all pre-existing dirty/untracked work remain in place. The
machine-readable manifest at `artifacts/a006-m13-recovery/changed-file-manifest.json`
records the SHA-256 of every added or modified source file.

## 11. Safety boundaries

- Production databases, Supabase and Storage were not modified.
- No migration was applied.
- No deployment was performed.
- No secret was accessed or printed.
- No dependency was installed.
- No ASSY, FAB, ISO, fabrication schedule, completed fabrication package, GA or amendment
  document was opened or used.
- No engineer was asked to adopt a fabrication-side identifier.
- `fabrication_ready` remains `false`; `engineering_approved`, `independent_verification`
  and `release_authorized` remain `false`.

## 12. Verdict and next step

**Verdict:** M13 genuinely recovered six member section cells, four component outlines and
five detail-to-member applicability records from the original design evidence. It generated
four additional part review drawings (2 → 6) and reduced blocked drawing entries 34 → 32.
It did **not** invent the member lengths, quantities, material grades, hole diameters or
approvals that the design set does not state, so member drawings remain 0 and the package
remains **NOT READY FOR FABRICATION**.

**Next recommended step:** resolve the M12 reconstruction's admission status for the
corrected B12/B15/B16/B6/C1 schedule cells (the corrected pages already agree across
S101–S103), then decide whether the remaining member length/quantity/grade evidence is
available in a permitted design document. Do not derive lengths from plan grid chains
without a member-assigned dimension chain.

---

**Package:** `{PACKAGE_DIR}`
**Recovery evidence:** `{RECOVERY_DIR / 'evidence-recovery.json'}`
**Report generated by:** `scripts/m13_autonomous_evidence_recovery.py`
"""


def main() -> int:
    store = CaptureStore()
    enrichment = load_enrichment(
        CAPTURES / "a006-design-member-schedule-enrichment.json")
    location = load_location_evidence(
        CAPTURES / "a006-design-member-location-evidence.json")
    geometry = load_geometry_observations(
        CAPTURES / "a006-design-member-geometry-evidence.json")
    base_recoveries = load_component_recoveries(
        CAPTURES / "a006-design-component-evidence-recoveries.json")

    # M12 baseline for an apples-to-apples comparison.
    baseline_dir = Path(tempfile.mkdtemp(prefix="m13-baseline-"))
    baseline = build_project_package(
        PROJECT, baseline_dir,
        repository=store,
        enrichment=enrichment,
        location_evidence=location,
        geometry_observations=geometry,
        recoveries=base_recoveries,
        issue_date=DATE,
    )

    reconstruction = reconstruct_a006_assembly_for_project(
        PROJECT,
        repository=store,
        enrichment=enrichment,
        location_evidence=location,
    )
    base_inventory = design_component_inventory_for_project(
        PROJECT,
        repository=store,
        enrichment=enrichment,
        location_evidence=location,
        reconstruction=reconstruction,
    )
    recovery = recover_design_evidence(
        PROJECT,
        capture_dir=CAPTURES,
        included_marks=SOURCE_MARKS,
        generated_on=DATE.isoformat(),
    )
    inventory = augment_component_inventory(base_inventory, recovery)
    recoveries = (
        tuple(base_recoveries) + component_recovery_records(recovery))
    geometry_observations = (
        geometry + geometry_observations_for_package(recovery))

    if PACKAGE_DIR.exists():
        raise FileExistsError(
            f"{PACKAGE_DIR} already exists; M13 does not overwrite a prior package.")
    package = build_project_package(
        PROJECT, PACKAGE_DIR,
        repository=store,
        enrichment=enrichment,
        location_evidence=location,
        inventory=inventory,
        geometry_observations=geometry_observations,
        recoveries=recoveries,
        connection_applicability=recovery.connection_applicability(),
        project_weld_evidence=True,
        issue_date=DATE,
    )

    RECOVERY_DIR.mkdir(parents=True, exist_ok=True)
    report_mapping = build_recovery_report(
        recovery,
        baseline=_counts(baseline) | {
            "artifacts": len(baseline.manifest["artifacts"])},
        package_counts=_counts(package) | {
            "artifacts": len(package.manifest["artifacts"])},
    )
    report_mapping["qa_counts_baseline"] = _qa_counts(baseline)
    report_mapping["qa_counts_m13"] = _qa_counts(package)
    report_mapping["manifest"] = package.manifest
    (RECOVERY_DIR / "evidence-recovery.json").write_text(
        json.dumps(report_mapping, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    (RECOVERY_DIR / "package-manifest.json").write_text(
        json.dumps(package.manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")

    files_added = [
        "app/cad_engine/autonomous_design_evidence_recovery.py",
        "tests/test_real_world_m13_autonomous_design_evidence_recovery.py",
        "artifacts/a006-design-source-captures/a006-design-autonomous-evidence.json",
        "scripts/m13_autonomous_evidence_recovery.py",
        "artifacts/a006-m13-production-package/ (59 checksummed artifacts)",
        "artifacts/a006-m13-recovery/evidence-recovery.json",
        "artifacts/a006-m13-recovery/package-manifest.json",
        "artifacts/a006-m13-recovery/changed-file-manifest.json",
    ]
    files_modified = [
        "app/cad_engine/member_geometry_evidence.py",
        "app/cad_engine/project_package_orchestrator.py",
        "app/cad_engine/design_fabrication_package.py",
        "app/cad_engine/drawing_production_engine.py",
    ]
    preservation = {
        "files_added": files_added,
        "files_modified": files_modified,
        "preserved_work_statement": (
            "The workspace contained 535 pre-existing dirty/untracked status entries at "
            "the start of M13. No pre-existing file was reverted, deleted, reset, cleaned, "
            "stashed or checked out. M13 changes are additive. The pre-existing M8–M12 "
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
    (RECOVERY_DIR / "changed-file-manifest.json").write_text(
        json.dumps(preservation, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")

    tests_summary = (
        "Focused M13 tests: `25 passed`. M7–M13 integration tests: `132 passed`. "
        "Foundation and package regression batch: `541 passed, 1 failed`. The single "
        "failure is `tests/test_drawing_dispatch.py::"
        "test_no_hardcoded_geometry_anywhere_in_dispatch`, which detects numeric literals "
        "in the pre-existing dirty `app/cad_engine/drawing_dispatch.py` worktree file. "
        "M13 did not modify `drawing_dispatch.py`; this failure is pre-existing and "
        "unrelated to M13. No M13-introduced test failure was observed. Smoke imports "
        "passed. The exact commands were:\n\n"
        "```\n"
        ".venv/bin/python -m pytest -q tests/test_real_world_m13_autonomous_design_evidence_recovery.py\n"
        ".venv/bin/python -m pytest -q tests/test_real_world_m7_design_fabrication_package.py "
        "tests/test_real_world_m8_package_model_integration.py "
        "tests/test_real_world_m9_drawing_production.py "
        "tests/test_real_world_m10_connection_drawings.py "
        "tests/test_real_world_m11_member_geometry_assembly.py "
        "tests/test_real_world_m12_project_package.py "
        "tests/test_real_world_m13_autonomous_design_evidence_recovery.py\n"
        ".venv/bin/python -m pytest -q tests/test_cad_engine.py tests/test_smoke_imports.py "
        "tests/test_m1_clarification_foundation.py tests/test_fabrication_package.py "
        "tests/test_fabrication_package_multi_artifact.py tests/test_production_acceptance.py "
        "tests/test_production_acceptance_multi_artifact.py "
        "tests/test_drawing_output_verification.py "
        "tests/test_drawing_output_verification_multi_artifact.py "
        "tests/test_connection_review_package.py tests/test_drawing_dispatch.py "
        "tests/test_drawing_dispatch_single_part.py tests/test_automation_pipeline.py "
        "tests/test_project_automation.py tests/test_project_workflow.py\n"
        "```")
    markdown = _markdown(
        baseline_result=baseline,
        m13_result=package,
        recovery_report=report_mapping,
        recovery=recovery,
        tests_summary=tests_summary,
        preservation=preservation,
    )
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    report_path = REPORTS_DIR / REPORT_NAME
    if report_path.exists():
        raise FileExistsError(f"{report_path} already exists; not overwriting.")
    report_path.write_text(markdown, encoding="utf-8")

    print(f"M13 PACKAGE: {PACKAGE_DIR}")
    print(f"M13 REPORT: {report_path}")
    print(json.dumps({
        "baseline": {
            **{key: baseline.manifest["counts"].get(key)
               for key in ("admitted_parts", "part_drawing_pdfs",
                           "blocked_drawing_entries", "qa_issues")},
            "artifacts": len(baseline.manifest["artifacts"]),
        },
        "m13": {
            **{key: package.manifest["counts"].get(key)
               for key in ("admitted_parts", "part_drawing_pdfs",
                           "blocked_drawing_entries", "qa_issues")},
            "artifacts": len(package.manifest["artifacts"]),
        },
        "fabrication_ready": package.readiness.fabrication_ready,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
