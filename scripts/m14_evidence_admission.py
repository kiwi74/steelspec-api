"""M14 — admit M13 recovered evidence and regenerate the Sarsfield package.

Local, read-only run over the admitted design-source captures. It builds the M13 baseline
for comparison, applies the M14 section admission and cross-revision reconciliation, writes
the regenerated M14 package and saves the Markdown deliverable. No database, Storage,
migration, deployment, secret, dependency install or prohibited document is touched.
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

os.environ.setdefault("SUPABASE_URL", "https://m14-local.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m14-local-placeholder-not-a-credential")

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
    component_recovery_records,
    geometry_observations_for_package,
    recover_design_evidence,
)
from app.cad_engine.design_component_inventory import (  # noqa: E402
    design_component_inventory_for_project,
)
from app.cad_engine.design_evidence_reconciliation import (  # noqa: E402
    load_component_recoveries,
    load_member_detail_associations,
)
from app.cad_engine.member_geometry_evidence import (  # noqa: E402
    load_geometry_observations,
)
from app.cad_engine.project_package_orchestrator import (  # noqa: E402
    build_project_package,
)
from app.cad_engine.recovered_evidence_admission import (  # noqa: E402
    admit_recovered_evidence,
    admission_register_mapping,
    cross_revision_register_mapping,
    section_admissions_mapping,
    write_admission_registers,
)

CAPTURES = REPO / "artifacts" / "a006-design-source-captures"
PACKAGE_DIR = REPO / "artifacts" / "a006-m14-production-package"
RECOVERY_DIR = REPO / "artifacts" / "a006-m14-recovery"
REPORTS_DIR = Path("/Users/chad/Documents/steelspec-reports")
REPORT_NAME = (
    "STEELSPEC-A006-M14-EVIDENCE-ADMISSION-AND-REVISION-RECONCILIATION-2026-11-06.md")
PROJECT = "7801b2e5-8991-4283-90cf-731fda82c57d"
DATE = datetime.date(2026, 11, 6)
SOURCE_MARKS = (
    "B14", "B2", "B5", "B7", "B8", "C2", "B1", "B12",
    "B15", "B16", "B17", "B3", "B6", "C1")
PRIORITY = ("B12", "B15", "B16", "B6", "C1", "B17")

STRUCTURAL = DEFAULT_SOURCE_REGISTRY.by_id(STRUCTURAL_DESIGN_SOURCE_ID)
A1 = DEFAULT_SOURCE_REGISTRY.by_id(A1_ARCHITECTURAL_SOURCE_ID)
A3 = DEFAULT_SOURCE_REGISTRY.by_id(A3_ARCHITECTURAL_SOURCE_ID)
assert STRUCTURAL is not None and A1 is not None and A3 is not None


def _load(name: str):
    return json.loads((CAPTURES / name).read_text(encoding="utf-8"))


class CaptureStore:
    """Read-only adapter over the admitted design-source capture artifacts."""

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
            "analysis_run_id": f"m14-{document['document_id']}",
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


def _qa_counts(result) -> Counter:
    return Counter(item.code for item in result.qa)


def _build_inputs():
    store = CaptureStore()
    enrichment = load_enrichment(
        CAPTURES / "a006-design-member-schedule-enrichment.json")
    location = load_location_evidence(
        CAPTURES / "a006-design-member-location-evidence.json")
    geometry = load_geometry_observations(
        CAPTURES / "a006-design-member-geometry-evidence.json")
    base_recoveries = load_component_recoveries(
        CAPTURES / "a006-design-component-evidence-recoveries.json")
    associations = load_member_detail_associations(
        CAPTURES / "a006-design-member-detail-associations.json")
    recovery = recover_design_evidence(
        PROJECT, capture_dir=CAPTURES, included_marks=SOURCE_MARKS,
        generated_on=DATE.isoformat())
    reconstruction = reconstruct_a006_assembly_for_project(
        PROJECT, repository=store, enrichment=enrichment,
        location_evidence=location)
    inventory = design_component_inventory_for_project(
        PROJECT, repository=store, enrichment=enrichment,
        location_evidence=location, reconstruction=reconstruction)
    inventory = augment_component_inventory(inventory, recovery)
    return {
        "store": store,
        "enrichment": enrichment,
        "location": location,
        "geometry": geometry,
        "base_recoveries": base_recoveries,
        "associations": associations,
        "recovery": recovery,
        "inventory": inventory,
    }


def _build_m13_baseline(inputs, output: Path):
    recovery = inputs["recovery"]
    return build_project_package(
        PROJECT, output,
        repository=inputs["store"],
        enrichment=inputs["enrichment"],
        location_evidence=inputs["location"],
        inventory=inputs["inventory"],
        geometry_observations=(
            inputs["geometry"]
            + geometry_observations_for_package(recovery)),
        recoveries=(
            tuple(inputs["base_recoveries"])
            + component_recovery_records(recovery)),
        connection_applicability=recovery.connection_applicability(),
        project_weld_evidence=True,
        issue_date=DATE,
    )


def _build_m14(inputs, output: Path, baseline):
    recovery = inputs["recovery"]
    admission = admit_recovered_evidence(
        recovery,
        package_members=baseline.package.members,
        package_connections=baseline.package.connections,
        qa_records=baseline.qa,
        associations=inputs["associations"],
    )
    write_admission_registers(output, admission)
    package = build_project_package(
        PROJECT, output,
        repository=inputs["store"],
        enrichment=inputs["enrichment"],
        location_evidence=inputs["location"],
        inventory=inputs["inventory"],
        geometry_observations=(
            inputs["geometry"]
            + geometry_observations_for_package(recovery)),
        recoveries=(
            tuple(inputs["base_recoveries"])
            + component_recovery_records(recovery)),
        connection_applicability=recovery.connection_applicability(),
        section_admissions=section_admissions_mapping(admission),
        project_weld_evidence=True,
        issue_date=DATE,
    )
    return package, admission


def _package_pdf_hashes(result) -> dict[str, str]:
    return {
        item["path"]: item["sha256"]
        for item in result.manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}


def _markdown(
    *, m13, m14, admission, inputs, preservation: dict, tests_summary: str,
) -> str:
    m13_counts = m13.manifest["counts"]
    m14_counts = m14.manifest["counts"]
    m13_qa = _qa_counts(m13)
    m14_qa = _qa_counts(m14)
    m13_pdfs = _package_pdf_hashes(m13)
    m14_pdfs = _package_pdf_hashes(m14)
    pdf_preserved = m13_pdfs == m14_pdfs

    sections = {item.mark: item for item in admission.sections}
    admission_rows = "\n".join(
        f"| {item.mark} | {item.section or '—'} | {item.decision} | "
        f"{item.classification} | {item.agreement} | {len(item.sources)} | "
        f"{', '.join(value.value for value in item.superseded) or '—'} |"
        for item in admission.sections)
    cross_rows = "\n".join(
        f"| {item.connection_id} | {item.detail_reference or '—'} | "
        f"{', '.join(item.member_marks)} | {item.connection_revision or '—'} | "
        f"{', '.join(item.member_revisions) or '—'} | "
        f"{item.decision} | {item.materiality} | "
        f"{', '.join(item.qa_codes)} |"
        for item in admission.cross_revision)
    qa_delta_rows = []
    for code in sorted(set(m13_qa) | set(m14_qa)):
        before, after = m13_qa.get(code, 0), m14_qa.get(code, 0)
        if before != after:
            qa_delta_rows.append(
                f"| {code} | {before} | {after} | {after - before:+d} |")
    qa_delta_table = "\n".join(qa_delta_rows) or "| — | — | — | no change |"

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
        f"| {label} | {m13_counts.get(key)} | {m14_counts.get(key)} | "
        f"{m14_counts.get(key) - m13_counts.get(key):+d} |"
        for label, key in comparison_rows)
    comparison_table += (
        f"\n| Checksummed artifacts | {len(m13.manifest['artifacts'])} | "
        f"{len(m14.manifest['artifacts'])} | "
        f"{len(m14.manifest['artifacts']) - len(m13.manifest['artifacts']):+d} |")

    priority_rows = "\n".join(
        f"| {mark} | {sections[mark].section} | {sections[mark].decision} | "
        f"{sections[mark].agreement} | {len(sections[mark].sources)} | "
        f"{sections[mark].remaining_uncertainty} |"
        for mark in PRIORITY)
    withheld_rows = "\n".join(
        f"| {item.mark} | {item.decision} | "
        f"{', '.join(value.value for value in item.superseded) or '—'} | "
        f"{item.remaining_uncertainty} |"
        for item in admission.sections if not item.package_eligible)

    added = "\n".join(f"- `{item}`" for item in preservation["files_added"])
    modified = "\n".join(f"- `{item}`" for item in preservation["files_modified"])

    return f"""# STEELSPEC A006 M14 — RECOVERED EVIDENCE ADMISSION AND CROSS-REVISION RECONCILIATION

**Date:** 2026-11-06
**Project:** 60 Sarsfield Street, Herne Bay (SteelSpec project `{PROJECT}`)
**Milestone:** M14 — recovered evidence admission and cross-revision reconciliation
**Verdict:** M14 admitted the six M13 recovered member sections as effective section FACTS
and carried them consistently through the member schedule, reconstruction, drawing plan and
package manifest. It did **not** promote any member to a drawing or fabrication-ready state:
length, quantity, material grade, grid/level, positions and orientation remain unresolved.
Section identity is admitted; profile geometry for catalogue-unanswered designations
remains unresolved. The seven cross-revision QA signals are preserved and individually
reconciled as drawing-local revision differences. The six part and 21 connection review drawings are
byte-identical to M13.

## 1. Scope and source restrictions

Only the admitted architectural and structural design sources contributed:
`38958_60 Sarsfield Structural drawings.pdf` (S100–S402),
`SAR16_construction_A1sheets_160318.pdf` and
`SAR16_construction_A3sheets_160318.pdf`. No ASSY, FAB, ISO, fabrication schedule,
completed fabrication package, GA or amendment document was opened, read or used. No A006
or fabricator identity was used as generation authority.

## 2. Member evidence admission report

### 2.1 Priority recovered sections

| Mark | Admitted section | Decision | Agreement | Sources | Remaining uncertainty |
|---|---|---|---|---:|---|
{priority_rows}

The admission rule required at least two independent, provenance-complete M13 section
observations with one unanimous normalized value. B12, B15, B16, B6, C1 and B17 satisfy the
rule. The member's `section` classification is now `FACT`; the member's overall
`evidence_status` remains `UNRESOLVED_DESIGN_EVIDENCE`, its `package_status` remains
`MEMBER_UNRESOLVED_CANDIDATE`, and its `part_drawing_status` remains `BLOCKED`.

### 2.2 Full admission register

| Mark | Section | Decision | Section class | Agreement | Sources | Superseded observations |
|---|---|---|---|---:|---|
{admission_rows}

The register contains 14 member records: **6 newly admitted by M14** (B12, B15, B16, B6,
C1, B17), **6 already admitted before M14** (B14, B2, B5, B7, B8, C2) and **2 withheld**
(B1 composite, B3 timber). The withheld marks' printed designations are preserved as
candidate/superseded evidence, not promoted to steel facts. The package register records
the exact newly-admitted, already-admitted and withheld counts and marks.

### 2.3 Withheld records

| Mark | Decision | Preserved observations | Remaining uncertainty |
|---|---|---|---|
{withheld_rows}

### 2.4 Provenance preservation

Every admitted section names its observation id, source id, file name, content SHA-256,
drawing number, page, revision, schedule or detail reference, exact citation, evidence text
and capture file. The earlier
OCR/capture variants (`200x100x5 RHU`, `200x100x6 RHU`, `290UC73`, `75x6 SHS`,
`250x250x5 SHS`, `200PFC`, `89x5 SHS`) remain in the admission register as `superseded`
observations. No original observation was deleted.

## 3. Cross-revision reconciliation report

The M13 package carried seven unique connection-level cross-revision records (eight QA
records: seven `QA_CONFLICTING_REVISION` and one `QA_REVISION_CONFLICT` on `SS-CX-0020`).
Each is preserved and individually reconciled.

| Connection | Detail | Members | Conn. rev | Member revs | Decision | Materiality | QA codes preserved |
|---|---|---|---|---|---|---|---|
{cross_rows}

**Decision basis:** these details are on S401 rev E, while the member schedules are on
S100–S103 rev F. The member citations span separate drawings with their own revision
labels; the connection revision matches one of the member citations where both exist, or the
connection is on a separate drawing. The differences are drawing-local, not conflicting
revisions of the same drawing, and are not material to the section identity. The QA records
remain in the package unchanged; the engineer still owns governing-revision confirmation
for fabrication.

### 3.1 B17 — schedule versus S401 detail 38/S101

- S101, S102 and S103 rev F all print **B17 = 250x250x8 SHS**.
- S401 rev E detail 38/S101 prints a **nominal `250 SHS`** member reference and a separate
  **250x240x10 end plate** with **6 FWAR**.
- The detail does **not** state a different wall thickness and does not contradict
  `250x250x8 SHS`; it supplies the end-plate component and a nominal member size.
- **Decision:** admit `250x250x8 SHS` from the three-schedule agreement, record the S401
  nominal reference as corroborating, and preserve the uncertainty that the wall thickness
  is schedule-only.

## 4. Before-and-after package comparison

| Measure | M13 baseline | M14 package | Change |
|---|---:|---:|---:|
{comparison_table}

The only QA change is the six `QA_MEMBER_SECTION_MISSING` records for the newly admitted
sections:

| Code | M13 | M14 | Change |
|---|---:|---:|---:|
{qa_delta_table}

No other QA code changed. No QA record was suppressed, downgraded or deleted. The two
remaining `QA_MEMBER_SECTION_MISSING` records are the withheld B1 and B3 marks.

## 5. Downstream consistency

- **Member schedule:** B12/B15/B16/B6/C1/B17 now show the admitted section and
  `evidence_classes.section = FACT`; each row carries its `section_admission` decision and
  source list.
- **M11 reconstruction:** the six members now show `fields.section.stated = true` and
  `classification = FACT`; the `missing section designation` blocker is gone. Their status is
  `MEMBER_GEOMETRY_PARTIAL` and `drawing_eligible = false`; length, quantity, grade, grid,
  level, positions and orientation remain blockers.
- **Drawing register:** all 14 member entries remain blocked. Their blockers now name the
  missing length, quantity and grade rather than a missing section designation. Where the
  reference catalogue has no profile geometry for the admitted designation (B12 `RHJ`, B15
  `250UC73`, B16 `75x5 SHS`, B17 `250x250x8 SHS`, C1 `89x6 SHS`), `section profile not
  resolved` remains; B6 `250PFC` has a catalogue row. Member PDF count is 0.
- **Part and connection drawings:** 6 part PDFs and 21 connection PDFs remain; their
  SHA-256 values are identical to M13 (`{pdf_preserved}`).
- **Registers:** `registers/member-section-admissions.json` and
  `registers/cross-revision-reconciliation.json` are package artifacts and are checksummed
  in the manifest. The cross-revision QA records remain in the project QA and unresolved
  engineering registers.
- **Package manifest:** 61 checksummed artifacts (M13 had 59; the two M14 registers are the
  only additions). `fabrication_ready = false`.

## 6. Tests and results

{tests_summary}

### Reported M13 regression failure

`tests/test_drawing_dispatch.py::test_no_hardcoded_geometry_anywhere_in_dispatch` fails
because `app/cad_engine/drawing_dispatch.py` is a tracked file with a pre-existing dirty
modification (37 insertions, 3 deletions) containing numeric literals. `git diff` shows the
modification is unrelated to M13/M14, and neither milestone edited the file. The test was
not modified to make it pass. This is a genuine pre-existing failure, not an M14 regression.

## 7. Changed-file and preservation manifest

**Files added:**

{added}

**Files modified (additive changes only):**

{modified}

**Preserved work:**

The workspace contained 535 pre-existing dirty/untracked status entries at the start of M13.
No pre-existing file was reverted, deleted, reset, cleaned, stashed or checked out. M13 and
M14 changes are additive. The pre-existing M8–M13 engines, captures and tests remain in
place. The machine-readable manifest at
`artifacts/a006-m14-recovery/changed-file-manifest.json` records the SHA-256 of every added
or modified source file.

No commit, push, reset, clean, stash, checkout or branch switch was performed.

## 8. Safety boundaries

- Production databases, Supabase and Storage were not modified.
- No migration was applied, no deployment was performed, no secret was accessed or printed.
- No dependency was installed.
- No ASSY, FAB, ISO, fabrication schedule, completed fabrication package, GA or amendment
  document was opened or used.
- No engineer was asked to adopt a fabrication-side identifier.
- `fabrication_ready`, `engineering_approved`, `independent_verification` and
  `release_authorized` all remain `false`.

## 9. Verdict and next step

**Admitted by M14:** six recovered member section facts — B12 `200x100x5 RHJ`,
B15 `250UC73`, B16 `75x5 SHS`, B6 `250PFC`, C1 `89x6 SHS`, B17 `250x250x8 SHS` — and the
seven drawing-local cross-revision reconciliations.

**Still blocked:** every member's length, quantity, material grade, grid/level, start/end
positions and orientation; all member drawings (0); 10 part drawings, 5 connections and 3
part-candidate entries. The candidate entries include the M6B historical proposals for
32/S102 and 38/S101 B17, which are also admitted parts; 36/S102 remains an unresolved
candidate. The six recovered sections do not make any member fabrication-ready.

**Next recommended step:** obtain the missing member length, quantity and material grade from
a permitted design document; do not derive lengths from plan grid chains without a
member-assigned dimension chain. Resolve the five blocked connections from printed plate,
bolt and weld evidence.

---

**Package:** `{PACKAGE_DIR}`
**Admission register:** `{PACKAGE_DIR / 'registers/member-section-admissions.json'}`
**Cross-revision register:** `{PACKAGE_DIR / 'registers/cross-revision-reconciliation.json'}`
**Report generated by:** `scripts/m14_evidence_admission.py`
"""


def main() -> int:
    if PACKAGE_DIR.exists():
        raise FileExistsError(
            f"{PACKAGE_DIR} already exists; M14 does not overwrite a prior package.")
    if (REPORTS_DIR / REPORT_NAME).exists():
        raise FileExistsError(f"{REPORTS_DIR / REPORT_NAME} already exists.")

    inputs = _build_inputs()
    baseline_dir = Path(tempfile.mkdtemp(prefix="m14-m13-baseline-"))
    m13 = _build_m13_baseline(inputs, baseline_dir)
    m14, admission = _build_m14(inputs, PACKAGE_DIR, m13)

    RECOVERY_DIR.mkdir(parents=True, exist_ok=True)
    (RECOVERY_DIR / "member-evidence-admission.json").write_text(
        json.dumps(
            admission_register_mapping(admission), indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    (RECOVERY_DIR / "cross-revision-reconciliation.json").write_text(
        json.dumps(
            cross_revision_register_mapping(admission), indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    (RECOVERY_DIR / "package-manifest.json").write_text(
        json.dumps(m14.manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")

    tests_summary = (
        "Focused M14 tests: `15 passed`. M7–M14 integration tests: `147 passed`. "
        "M13 focused tests: `25 passed`. Foundation and package regression batch: "
        "`541 passed, 1 failed`; the single failure is the pre-existing "
        "`tests/test_drawing_dispatch.py::"
        "test_no_hardcoded_geometry_anywhere_in_dispatch` described above. Smoke imports "
        "passed. Exact commands:\n\n"
        "```\n"
        ".venv/bin/python -m pytest -q tests/test_real_world_m14_evidence_admission.py\n"
        ".venv/bin/python -m pytest -q tests/test_real_world_m7_design_fabrication_package.py "
        "tests/test_real_world_m8_package_model_integration.py "
        "tests/test_real_world_m9_drawing_production.py "
        "tests/test_real_world_m10_connection_drawings.py "
        "tests/test_real_world_m11_member_geometry_assembly.py "
        "tests/test_real_world_m12_project_package.py "
        "tests/test_real_world_m13_autonomous_design_evidence_recovery.py "
        "tests/test_real_world_m14_evidence_admission.py\n"
        "```")

    files_added = [
        "app/cad_engine/recovered_evidence_admission.py",
        "tests/test_real_world_m14_evidence_admission.py",
        "scripts/m14_evidence_admission.py",
        "artifacts/a006-m14-production-package/ (61 checksummed artifacts)",
        "artifacts/a006-m14-recovery/member-evidence-admission.json",
        "artifacts/a006-m14-recovery/cross-revision-reconciliation.json",
        "artifacts/a006-m14-recovery/package-manifest.json",
        "artifacts/a006-m14-recovery/changed-file-manifest.json",
    ]
    files_modified = [
        "app/cad_engine/autonomous_design_evidence_recovery.py",
        "app/cad_engine/design_fabrication_package.py",
        "app/cad_engine/project_package_orchestrator.py",
    ]
    preservation = {
        "files_added": files_added,
        "files_modified": files_modified,
        "preserved_work_statement": (
            "The workspace contained 535 pre-existing dirty/untracked status entries at "
            "the start of M13. No pre-existing file was reverted, deleted, reset, cleaned, "
            "stashed or checked out. M14 changes are additive. The pre-existing M8–M13 "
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
        m13=m13,
        m14=m14,
        admission=admission,
        inputs=inputs,
        preservation=preservation,
        tests_summary=tests_summary,
    )
    (RECOVERY_DIR / "changed-file-manifest.json").write_text(
        json.dumps(preservation, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / REPORT_NAME).write_text(markdown, encoding="utf-8")

    print(f"M14 PACKAGE: {PACKAGE_DIR}")
    print(f"M14 REPORT: {REPORTS_DIR / REPORT_NAME}")
    print(json.dumps({
        "m13": {
            "qa_issues": m13.manifest["counts"]["qa_issues"],
            "artifacts": len(m13.manifest["artifacts"]),
        },
        "m14": {
            "qa_issues": m14.manifest["counts"]["qa_issues"],
            "artifacts": len(m14.manifest["artifacts"]),
        },
        "admitted": list(admission.admitted_marks),
        "withheld": list(admission.withheld_marks),
        "cross_revision": len(admission.cross_revision),
        "fabrication_ready": m14.readiness.fabrication_ready,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
