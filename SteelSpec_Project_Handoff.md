# SteelSpec — Project Handoff

**Purpose:** Compact context for fresh DeepSeek/Claude Code sessions. Read this instead of carrying the entire historical chat into each session. Treat the repository and current tests as source of truth; this file is a handoff, not a substitute for inspecting current code.

## Current point

- Latest completed work package: **M66F production application release — RELEASED AND VERIFIED (2026-10-21).** The corrected database migration `20261023000000_m66f_member_section_decision_lifecycle.sql` (SHA-256 `08782eac6786cebdfdf8782cc0969866d138dc256b29155fe81f3f3f87cc3017`) remains applied and schema-verified live: 8 columns, 4 foreign keys, 8 CHECK constraints, 4 indexes, the drawing-set ownership guard, the SECURITY DEFINER supersession guard, append-only protection, RLS with 0 policies, and service-role INSERT/SELECT only; `member_section_decisions` still has 0 rows. The isolated application release commit **`45fa2887011d77cf759d7bfd998db5bdb6503e90`** (parent `21db5f3`) was pushed to `main`; Railway deployment **`1d5f4b88-847d-438c-964e-81d0686dd6c4`** reached **SUCCESS** on that exact commit, built with the repository **Dockerfile** (Railway image `sha256:50eca51982b424152dac1917c520f8f6006cf620ac96988079e759a787c868d8`; local validation image `sha256:fae88d3103d60b0ff13f864ca88eea89adba74d4945d943970c6404278815872`; release manifest `e7c397474d8186761fffaf5081d7d0f8fd48f30c648d78962542bf16a91bbd0b`). Committed-snapshot validation: **406 passed, 0 failed**, with three explicitly documented exclusions (two J63E1 migration-source tests and the reviewer-evidence UI test). Live `/health` is 200; live OpenAPI has the typed section-identities POST route with required `member_id` and documented 200/403/404/409/422/503 responses, preserves shop-drawings, and introduces no M57/M65 routes. Migration tracking was intentionally **not changed**: the latest tracked version remains `20260917023812`, and M57, M65 and M66F remain absent from `supabase_migrations.schema_migrations`. The excluded scope remains reviewer-evidence UI, J63E2 member positions and full multi-artifact package features. Sarsfield mark `001` still has two persisted member rows; neither was selected or modified. No real section-identity decision, catalogue mutation or engineering approval was created, and no live POST decision was made. Engineering approval and fabrication readiness remain **FALSE**. Historical PDFs/packages are not proactively invalidated; duplicate-member selection remains human-governed. See **M66F — production application release** and **M66F — live application and verification** below; the M66G1/M66G3 blocker history is preserved in the M66G/M66G3 sections.** M66F (decision lifecycle), M66C (UC source fixture), M66B (UC builder + EA/FLAT wiring) and the prior M66 (revision-bound SHS/PFC evidence) remain complete.
- M65 evidence: `WeldedReviewEvidence` now dispatches by the recorded `topology`. T_JOINT_90 keeps the M48 specification/geometry/verifier and its existing behaviour; SHS_PFC_TEE uses its own pure specification, actual section/weld builder and SHS/PFC drawing verifier. The record stores the exact PDF bytes/hash/size/page count, topology-specific canonical specification and measured geometry, detailed geometry/dispatch/drawing checks, and the recorded generator/verifier versions.
- M65 reconstruction: the stored topology selects the correct specification builder and verifier. It rechecks project/revision/package/instance/reviewer, the persisted `WELDED_JOINT_VALUE` answer, byte hash/size/page count, the topology schema, the rebuilt geometry manifest and the topology's PDF verifier/checks/version. Unknown/mismatched topologies, spec drift, altered bytes, stale revisions, failed drawing checks and a missing SHS/PFC member context all fail closed.
- M65 SHS/PFC reconstruction prerequisite: rebuilding the actual SHS/PFC section solids needs the project member rows/placements/section matcher. The contract accepts them and refuses with `WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT` when absent. **M66 now supplies them through the production read composition**, bound to the evidence's own revision by the snapshot's `evidence_identity`; T_JOINT_90 is unchanged. Live SHS/PFC evidence is still impossible until the M65 migration is applied, because no SHS row can be written yet.
- M65 persistence: a corrective migration is prepared at `supabase/migrations/20261022000000_m65_welded_evidence_topology.sql` — it widens ONLY the table topology CHECK and the writer RPC guard to the two implemented values. **NOT APPLIED**; M51A/M52D are not edited, and append-only/RLS/FKs/grants/atomicity are preserved.
- M65 review route: the M56-era skip of SHS/PFC evidence construction was removed; the route now builds topology-aware evidence for either verified welded dispatch. Until the M65 migration is applied, the database write refuses, so nothing is silently recorded.
- M64 source evidence: the real Sarsfield GA capture contains two connections whose captured descriptor is **"SHS to PFC"** (marks 023/041 and 043). The capture supplies no member sections, weld size/side/run or placement; those are explicit reviewed inputs. This is NOT A006's unresolved welded joint and NOT a Selby/Sarsfield decision.
- M64 topology comparison: END_PLATE (bolted) and the M48 plate T-joint (welded) are supported; bolted-and-welded enters END_PLATE; holding-down bolts (11 GA records) need concrete/foundation/anchor data not in the model; cleat/flitch/strap/joist-hanger records lack the required member/plate dimensions. The SHS-to-PFC tee is the high-value steel-to-steel topology with actual source evidence and a complete explicit input contract.
- M64 contract: `WeldedShsPfcSpecification` — two member marks, explicit project-frame weld root line, two unit leg directions along the SHS/PFC mating faces (⊥ run and each other), FILLET/45°, LEG or THROAT size, human provenance for every field, approved review status. Member sections/placements come from the existing member context. Missing/invalid/contradictory inputs are refused; no defaults.
- M64 geometry/drawing: actual placed SHS and PFC section solids + one triangular fillet-weld prism, validated for expected volume/bbox, root/leg endpoints on the named members, zero distance to both, and no overlap. A dedicated A4 drawing projects the true HLR outlines and weld triangle/band; its verifier checks the reviewed/measured text AND the mapped projected weld/member vertices in the PDF content stream.
- M64 workflow: the existing `WELDED_JOINT_VALUE` answer accepts `joint_type=SHS_PFC_TEE`; the M50 production welded dispatcher branches to the new dedicated dispatch using the project member rows/placements/section matcher. The generic 7AA WELDED gate still blocks END_PLATE; the result is a geometry/drawing proof, not an automation/approval decision.
- M63 gap fixed: the connection drawing printed the aggregate `CONNECTION LOCATION` and each member's ATTACH surface, but NOT the per-member reviewed offset, plate-face reference, rotation or coordinate frame; those facts existed only in internal metadata. The PDF verifier checked connection/member/hole fields but not the placement annotation.
- M63 drawing: each explicit reviewed placement adds one title-block row `ATTACH PLACEMENT — <mark>` printing `FROM <SURFACE> FACE CENTROID TO CONNECTION ORIGIN`, `OFFSET X/Y/Z mm`, `ROT rx/ry/rz°` and `FRAME <id>`. The values are the assembly's own reviewed placement records / M61-derived transform, never re-derived from pixels. Assemblies with no explicit placement add no row and keep their previous drawing.
- M63 verification: new check `ATTACHMENT_PLACEMENT_VERIFIABLE` requires the exact annotation text AND re-derives the same transform from the ACTUAL placed member faces and compares it to the assembly's own transform. Missing/altered/contradictory annotations fail; matching text alone is not accepted. Single-part artifacts exclude the connection-only check; no-placement assemblies report it as not required and still verify.
- M62 root cause fixed: the review report marked `location` MISSING, the gate added `AUTOMATION_BLOCKER_LOCATION`, and the 7V completeness check called the location adapter — so the M61 pipeline could derive the transform but the workflow never let it reach that stage.
- M62 derivation contract: a location may be derived only when attachment placement is explicitly required, every connected member has a complete human-reviewed placement, identities/surfaces/plate faces/frames/rotations are valid, all members derive ONE translation/orientation within the existing tolerances, and the actual member geometry is available. It is represented as `location_derived_from_attachment_placements=True` with `location=None` and provenance **`DERIVED_FROM_ATTACHMENT_PLACEMENTS`** — never `HUMAN_SUPPLEMENTED`, never an independently reviewed `ConnectionLocation`.
- M62 integration: the review report emits a derived-location entry (not MISSING); the authority rule allows the derived label only for `location` and only with the requirement + placements + no independent location; the completeness gate accepts the contract without fabricating x/y/z; `PROVIDE_LOCATION` is suppressed when placement is required and the placement task carries the location blocker code; the pipeline derives the transform and records `derived_connection_transform` (transform, frame, source placements, derived provenance).
- M62 preservation: an independently supplied `ConnectionLocation` remains corroboration only and a contradiction blocks; the derived value/provenance survives the snapshot, rerun and paired re-obtain; missing/incomplete/stale/inconsistent placements do not derive anything; optional/no-placement and independently located workflows are unchanged.
- M61 finding and fix: before M61 the placement was only a consistency check against a separately supplied `ConnectionLocation`; it did not set the plate transform. The pipeline now derives ONE connection transform from every reviewed placement applied to the ACTUAL resolved member-face centroid (`centroid + offset_mm`, `rotation_deg`), requires all placements to agree, uses that derived transform to position the plate, and requires a supplied reviewed `ConnectionLocation` to agree with it. The separate location is corroboration, never an override. A missing/contradictory/stale placement still blocks before drawing generation.
- M61 drawing proof: a valid reviewed placement resolves to AUTO, generates the connection PDF and verifies (`GENERATED`/`VERIFIED`). The drawing is rendered from the same assembly whose plate transform is the placement-derived one. The existing verifier checks the artifact against that assembly/manifest but does NOT independently re-measure the member-face-to-plate offset; the offset relationship is established by the pipeline derivation and the existing 7P/7Q checks, not by the PDF verifier. This is a stated limitation, not a “verified offset” claim.
- M61 remaining gate gap: a placement-only review (no separate `ConnectionLocation` answer) is still not reachable through the review gate, because `location` remains a required engineering provenance field and the gate reports it missing. The pipeline can derive the transform when placements are present, but the review contract still asks for the corroborating location. No default or assumed location was introduced.
- M60 root cause fixed: the requirement was only the in-memory `ConnectionReviewPackage.attachment_placement_required` flag, and the `SELECT_ATTACHMENT_PLACEMENT` task disappeared once a valid placement cleared the blocker — so a restart or a fresh reconstruction could silently make a mandatory placement optional.
- M60 persistence: the EXISTING append-only J22 task list is the durable source. A required connection now always carries a `SELECT_ATTACHMENT_PLACEMENT` task — OPEN with `AUTOMATION_BLOCKER_ATTACHMENT_PLACEMENT` while the placement is missing, RESOLVED (with the placement answer) once it is recorded. The task is appended for REVIEW, CONFIRM and AUTO connections when the requirement is set, so it does not vanish on resolution.
- M60 recovery: `attachment_placement_required_package_ids(snapshots)` reads the recorded history (union across revisions), refuses contradictory/malformed placement task records, and `resume_project_workflow` reconstructs again with those package ids. A caller omitting the original flag cannot downgrade the requirement. No schema migration is required: the tasks JSON already carries it.
- M60 enforcement: fresh reconstruction regenerates the task, the replay applies the recorded answer (or leaves it OPEN), and the rerun/paired re-obtain revalidate the placement against the CURRENT members, declared frame, `ConnectionLocation` and built geometry. An attachment record existing is never treated as proof of valid geometry.
- M59 contract: one `AttachmentPlacement` per connected member — `member_mark`, `surface_reference` (START/END), `plate_face_reference` (LO/HI), project `frame_id`, `offset_mm [x,y,z]` from the resolved member attachment-face AREA CENTROID to the connection plate's LOCAL ORIGIN, `rotation_deg [rx,ry,rz]` in the existing `cq.Location` mm/degree right-handed convention (must equal the reviewed `ConnectionLocation` rotation), `source_citation`, and `provenance` assigned by the workflow (`HUMAN_SUPPLEMENTED`). No AI path exists to this record; no offset/orientation is inferred.
- M59 integration: `ConnectionReviewSupplement.attachment_placements`, `ReviewedConnectionSpecification.attachment_placements`, task `SELECT_ATTACHMENT_PLACEMENT` / answer `ATTACHMENT_PLACEMENT_VALUE`, blocker `AUTOMATION_BLOCKER_ATTACHMENT_PLACEMENT`, and pipeline gate `ATTACHMENT_PLACEMENT_INVALID`. The package-level `attachment_placement_required` flag is an explicit caller-scope statement; when set, the gate blocks before geometry until a complete placement covers every connected member. The rerun preserves the flag and the paired re-obtain uses the same rebuilt package.
- M59 geometry check: the stated `face_centroid + offset == ConnectionLocation translation` is verified against the ACTUAL placed face and plate (existing 1.0 mm alignment tolerance), and the explicit `plate_face_reference` must oppose the member face normal (existing 7Q normal tolerance). Missing/ambiguous/contradictory placement blocks; nothing is defaulted to zero, member-centre or an assumed orientation.
- M59 authority/privacy: an attachment placement is a human geometry statement, NOT source-issue approval, engineering approval or fabrication readiness. The original extraction is untouched; the answer remains separately on the `HumanResolution`.
- Typed contract (M57): `GOVERNING_ISSUE`, `SUPERSEDES`, `UNRESOLVED`; exact project/drawing/issue identities (SHA-256 + revision), rationale, evidence, reviewer, `authority_basis=PROJECT_OWNER`, and the review/source-set revision. No issue is chosen by revision number, date or filename.
- Persistence (prepared, NOT applied): `supabase/migrations/20261021000000_m57_source_issue_decisions.sql` — append-only `source_issue_decisions`, unique per `(project, drawing, revision)`, document FKs, RLS/service-role grants, append-only trigger. No historical migration edited. **Do not apply it without separate approval.**
- M58 project-level integration: `evaluate_project_coverage(..., source_issue_decisions=..., source_set_revision=...)` now consumes the SAME exact-scope resolver as package coverage (`resolve_inventory_source_issue` / `resolve_with_decisions`). A valid decision clears only the source-issue condition; package and project levels agree. Stale/contradictory/UNRESOLVED/changed-hash/out-of-scope/other-project decisions stay UNVERIFIED. Independent limitations, unresolved items and missing package requirements still block. No-decision behaviour is unchanged.
- Authority limitation (M58): the application proves only that the authenticated reviewer is `projects.user_id` — project ownership. It does NOT establish qualified engineering or document-control authority, and there is no separate source/document-authority role or credential. **The authenticated write route now refuses every real decision** with `SOURCE_ISSUE_DECISION_REFUSED_AUTHORITY` (HTTP 403) while `SOURCE_ISSUE_AUTHORITY_ESTABLISHED` is False. No role, credential or reviewer identity was invented; decisions used by the integration tests are in-memory synthetic only.
- Tests: **M65 14 passed**; **M64 31 passed**; **M63 9 passed**; **M62 10 passed**; **M61 11 passed**; **M60 11 passed**; **M59 36 passed**; **M58 18 passed**; focused M47–M65 welded/evidence/routing/drawing/attachment/location/reconstruction batch **306 passed**; broader focused welded/evidence/routing/drawing/attachment/location/reconstruction/member-hole/membership/Selby batch **984 passed**, with **11 known unrelated pins** failing (`test_drawing_dispatch.py` source-scan/import pins and `test_real_world_reviewer_evidence.py` Selby capture/drawing-number pins; no M65 module is imported by either). Earlier focused batches **594 + 616 + 256 + 40 + 221 + 826 + 211 + 325 + 200 + 189 + 686 + 274 + 555 + 143 passed** (overlapping). No full-suite run.
- Live status: the M57 migration is AUTHORED, NOT APPLIED. The live database still has no `source_issue_decisions` table; no live write, decision or privilege change was made. No real Selby decision or attachment offset was recorded.
- Remaining governance prerequisite: an approved model that explicitly defines and authorises qualified source/document authority (and how the application can prove it) must exist before `SOURCE_ISSUE_AUTHORITY_ESTABLISHED` can become True and real decisions can be recorded. PL018/CL004 engineering decisions remain unresolved; the CL004-to-PL008 attachment offset/orientation remains **UNRESOLVED** (M59 provides the recording/checking mechanism, not a value); Rev A/Rev 2 remain unresolved; A006/Sarsfield decisions untouched.
- Known pre-existing failures (not caused by M59/M60; each assertion names fields or fakes M59/M60 did not change): `test_review_contract.py`'s Arkles task/provenance pins (missing `SELECT_CONNECTION_TYPE` / `REVIEW_MEMBER_VALUES` / `connection_type` provenance), `test_review_contract_consumption.py`'s `connection_type`/import pins, `test_real_world_reviewer_workload_reduction.py`'s `PROVIDE_MEMBER_HOLES` classification gap and stale 001/005 + AUTO pins, `test_review_ui_integration.py` failures only when run after other tests in one batch (it passes alone), J46's `CONNECTION_TYPE_VALUE` ledger-answer gap, J22's `production_source_issue_decisions.py` consumer pin, K0/J77 fakes not accepting `review_instance_id`, J77's `record_project_review` signature pin, J47's route-list pin, and E2E-001A's `MEMBER_HOLE_GROUP_VALUE` payload gap.
- Exact next approval required: (1) the governance decision above, then (2) authorise applying the M57 migration alone (never `db push`), read back the table/constraints/trigger/RLS/grants, then run an isolated authenticated writer/readback test before any real decision is recorded.
- Engineering approval and fabrication readiness remain **FALSE**.
- User wants larger related work packages (typically 3–5 steps), checkpoints inside the package, and one consolidated end report. Do not break work into tiny milestones unless a human decision or safety gate requires it.

## Component and connection coverage map — read-only PICO audit (2026-10-20)

**Scope and method.** This audit is read-only: no code, migration, database write or full
test-suite run was performed for it. It reads the current working-tree code, pinned tests, the
real capture corpora in `tests/data`, the Sarsfield material-list inventory artifact, the A006
pilot manifest and the recorded M55/M65 results. Pass counts quoted below are the recorded/pinned
suite results, not a re-run.

**Status legend.**
- **VERIFIED** — implementation exists and is exercised end-to-end on real source material (or
  on a real capture with a source-traced fixture catalogue), including fail-closed verification.
  Never engineering approval or fabrication readiness.
- **PARTIAL** — a subset is implemented, or the capability is synthetic-only or not
  production-wired.
- **UNSUPPORTED** — no implementation; inputs are rejected or absent.
- **BLOCKED_BY_HUMAN_EVIDENCE** — implementation may exist, but the real source lacks explicit
  reviewed values, authority or an exact catalogue identity; inference is prohibited.
- **UNKNOWN** — repository evidence cannot establish the claim.

**Separate causes, never merged:** software defect · missing catalogue data · unsupported
geometry · poor source evidence · human-authority decision. A generated PDF is not engineering
correctness; a metadata field is not geometry; a synthetic test is not real-set coverage.

### Evidence base actually observed

| Source | Pages | Member rows | Captured connections | Notes |
|---|---:|---:|---:|---|
| Selby Square C1136 captures (`tests/data/selby_square_*.json`) | 32 | 87 | 52 | 51 contain a weld in the captured type, 1 bolted. Scorecard: 49 AGREE / 2 DISAGREE (stray sheet suffix, pages 13/15) / 6 UNRESOLVED / 4 NOT_IN_CAPTURE. |
| Sarsfield captures (`tests/data/sarsfield_*.json`) | 83 | 514 | 96 | 59 weld-family, 11 holding-down, remainder bolted/mixed. Four pinned capture defects (Detail 30 association, PL032 assembly reference, 041 bolt group missing, SHS 89x5/89x6 misread). |
| Sarsfield material-list inventory (`artifacts/fabrication-material-list-coverage/coverage-plan.json`) | 58 sheets | 192 rows | — | 51 FABS + 7 ASSY; all text-layer-derived and **unreviewed** except 3 image-reviewed PL032 rows. FL/PL = 125/192 rows (65%); SHS 19, UB 18, PFC 17, UC 3, EA 2, studs/anchors 5. |
| Arkles captures (`tests/data/arkles_strand_page_extractions.json`) | 30 | 105 | 3 | Bolted only. |
| Section-coverage audit (`tests/test_real_world_production_section_coverage_audit.py`) | — | — | — | 219 occurrences / 86 raw tokens / 74 distinct: **10 EXACT, 7 SUFFIX_FALLBACK, 69 NONE**. NONE reasons: 25 missing row, 15 absent family (PL/UA), 19 non-steel, 8 no designation, 2 malformed. |

A metadata-only read is not coverage. In the captures: 86% of connections carry no plate data,
60% no bolts, 27% no welds and 23% no connected members; member lengths are absent for 60% and
section tokens for 32%. Capture records contain **no** slot/notch/cope/hole fields at all.

### 1. Section families and member geometry

| Family | Status | What is actually proven | Blocking limit |
|---|---|---|---|
| UB | **PARTIAL** | True I-shape builder; Selby member `005` part sheet and VIEW B-B are packaged; live `310UB46.2` is EXACT. | No exact live row for Selby `310UB40` (suffix-only) and no exact row for `200UB30`; 6 fallback + 6 NONE in the audit. Selby 005 uses a source-traced fixture matcher, not the live catalogue. |
| UC | **PARTIAL** (source-backed fixture proof) | **M66B** added a genuine parallel-flange I/H builder from the four authoritative dimensions. **M66C** added the Easysteel *Structural Sections* (printed p20) values for `250 × 73 UC` and `200 × 46 UC` as a LOCAL SOURCE-BACKED FIXTURE and proved captured Sarsfield mark `001` (`250UC73`, 5402 mm) through geometry, a single-part PDF and 7AG artifact/identity checks. | The fixture is **not** the production catalogue: no `250UC73` row exists in `CATALOGUE`, `200UC46.2` remains weight-only, and the fixture matcher declares `catalogue_version = None`. Production catalogue proof requires a separately authorised write. Supplier designation `250 × 73 UC` is not a matcher alias. |
| PFC | **PARTIAL** | C-shape builder; Selby page 1 (`250X90PFC`) and A006 `054X` offline journeys. | Live `250X90PFC` is NONE; `230X75PFC` missing; 6 PFC tokens NONE. Live Selby use remains fixture-backed. |
| SHS | **PARTIAL** | True hollow builder; A006 `CL006` (`75X5.0SHS`) offline member sheet; M64 uses actual SHS solids in a synthetic tee. | Live `75x5.0SHS` is absent; Sarsfield `89x6.0SHS` identity is paused; 3 SHS tokens NONE. |
| RHS | **UNKNOWN** | Genuine hollow builder, synthetic geometry/drawing tests only. | No catalogue row and no real-project use; no corpus RHS/CHS token. |
| EA / angle | **PARTIAL** | Genuine two-leg L builder; Selby `CL004` part sheet is packaged. **M66B** wired `map_live_section_to_local` into the real CAD admission boundary, so a live EA row's `leg_size` reaches the builder as `width`; an EA row with neither is refused. | Real CL004 face/leg/datum remains unresolved, and no real CL004 member-hole geometry is produced. |
| FL / FLAT | **VERIFIED** (real capture) | `FLAT → FL` projection; Selby `PL008`, `PL018`, `PL025`, `PL032` member/component sheets are packaged and verified. **M66B** applies the same explicit adapter at the CAD boundary (FLAT becomes FL; a `PL` row is never renamed). | Live FLAT row state is contradictory in the repo (J1 says four rows absent; J2/J4/handoff say written). Source tokens `PL` are not `FLAT`. |
| PL (source family) | **BLOCKED_BY_HUMAN_EVIDENCE** | A plate body builder exists (PL/FL share it). | 14 PL tokens are NONE; the live enum has no `PL` family; 38 Sarsfield material rows use `...PL`. Exact identity or a reviewed mapping is required. |
| CHS | **UNSUPPORTED** | — | No builder; zero corpus tokens. |
| UA | **UNSUPPORTED** | — | No builder and the family is absent from the catalogue. |

**Overall identity:** resolution states are only `EXACT` / `SUFFIX_FALLBACK` / `NONE` (no
AMBIGUOUS state). Production CAD admits **EXACT only**; fallbacks are persisted as unresolved
and refused. Only 12% of raw tokens are EXACT, so identity/catalogue data — not profile
arithmetic — is the primary section blocker.

**Member-level features:** explicit length is mandatory; rotations and placements are generic;
assembly membership is evidence-only and explicit. Member-face hole groups and member-face
projections are **EA-only** and synthetic-only; a member with a resolved single-member
connection cannot be placed. Live member holes cannot coexist with attached connection geometry
(“two independent geometry owners”).

### 2. Fabricated plates, components and features

| Component / feature | Status | What is actually proven | Blocking limit |
|---|---|---|---|
| END_PLATE connection plate (flat rectangle) | **VERIFIED** | Only supported connection type. Width × height × thickness box, real through-hole voids, positioned at member START/END or by explicit `ConnectionLocation`. Real Selby A-A/B-B and Sarsfield 002 packages. | One connection plate per connection; no bent plate, no lateral-face attachment. |
| Flat plate member (PL/FL) | **VERIFIED** | Solid rectangular member body; Selby plate part sheets and PL028 demonstrator. | PL028 holes are withheld because the source datum is ambiguous. |
| Reviewed circular plate holes | **VERIFIED** | 1/2/4-hole patterns or explicit centres; holes are boolean cuts measured from the generated solid; Selby `PL008` 4×Ø22 and `PL018` 2×Ø18 are verified in the complete package. | Quantity must be 1/2/4 even with explicit centres; plate-hole 7AG evidence is text-presence only, not dimensional re-measurement. |
| Explicit `NO_HOLES` | **VERIFIED** | Reviewed state only; never a default; drawing and 7AG verify. | — |
| Plate-hole datum / source-evidence resolution | **PARTIAL / BLOCKED_BY_HUMAN_EVIDENCE** | Decision records, source evidence, readiness and projection exist. | The stores are **authored, not applied**; availability is not wired into production geometry; PL028 has no recorded decision. |
| PL002 4-hole / PL008 sheet-008 4-hole | **PARTIAL** | Component-level measured geometry and PDFs. | No carrier, connection assembly or 7AG verification. Real end-to-end plate cases are PL008 sheet 005 and PL018. |
| Cleat (as a connection component) | **PARTIAL** | `CL004` exists as an EA **member** in the multi-member assembly and is packaged. | No shear-tab/cleat connection builder; real cleat holes/face/datum/attachment offset are unresolved; the relationship panel is a 2D source-reference schematic. |
| Baseplate, anchor plate, stiffener, gusset, bracket, fin/ribbon/flitch/strap/top plate | **UNSUPPORTED** | Recognised in source vocabulary/classification and accuracy expectations only; `gusset`/`base_plate` plate types are rejected. | No type-specific geometry, placement, drawing or verification. A generic flat plate can be built only if all dimensions are reviewed as an ordinary plate; that is not support for the component's semantics. |
| Bent / folded / rolled plate | **UNSUPPORTED** | — | No bend/fold/roll code. |

**Fabrication features:** circular through-holes are verified; slots/obrounds, notches, step cuts,
copes, chamfers/cuts, countersinks/counterbores and non-circular voids are **UNSUPPORTED**
(the plate drawing refuses any non-circular void). PL018's step/notch and PL025's 45° cut are
source-reference evidence only, not solid geometry. EA member-face holes are a separate
PARTIAL/synthetic path; real CL004 remains blocked. Hole occlusion in assembly views is
PARTIAL (sampled ray approximation, synthetic tests).

### 3. Bolts, anchors and connection hardware

| Hardware | Status | What actually exists | Limit |
|---|---|---|---|
| Plate hole voids | **VERIFIED** | Real boolean cylinders, measured. | Plate only. |
| Bolt group metadata (quantity/size/grade) | **PARTIAL** | Read, persisted and reported. | Nominal size is never converted to a hole diameter or hardware dimensions. |
| Physical bolts (hex head + shaft) | **PARTIAL / synthetic-only** | `build_bolt` / `build_connection_hardware` exist. | The real adapter always sets `physical_bolts=None`; two/multi-member assemblies always return empty hardware; drawings show holes only unless synthetic hardware is injected. |
| Member drilling / bolt-to-hole clearance | **UNSUPPORTED** | No member holes from a connection, no clearance table. | Bolt shaft overlap with member material is assumed, not modelled. |
| Nuts, washers | **UNSUPPORTED** | Source call-outs only. | No solid, symbol or check. |
| Anchor rods, chemical anchors, holding-down bolts, concrete embedment | **UNSUPPORTED** | 11 GA holding-down records and Sarsfield `CHEMSET`/`H.D. BOLTS` text exist. | No plate, anchor, concrete or foundation geometry; baseplate type rejected. |

### 4. Welds and welded geometry

| Weld capability | Status | What is actually proven | Limit |
|---|---|---|---|
| Reviewed weld requirement / source note | **VERIFIED (metadata only)** | `WeldRequirement` carries type/size/all-round/scope and a source; printed as a source-attributed note (Selby real). | No location, length, side, run or joint; cannot drive geometry. |
| Plate T-joint `T_JOINT_90` | **PARTIAL** | Two rectangular plates + one continuous equal-leg 45° fillet; geometry/PDF verified; M51A–M52D evidence contract. | Synthetic-only; axis-aligned; one side/run; max two marks; no generic 7AF/7AR acceptance. |
| SHS-to-PFC tee `SHS_PFC_TEE` | **PARTIAL** | Actual SHS/PFC solids + one fillet along an explicit root line; M64 drawing/verifier; M65 topology-aware evidence; M66 revision-bound read context. | Synthetic-only; exactly two marks; M65 migration **NOT APPLIED**, so no live SHS evidence row exists to reconstruct. |
| General welded steel-to-steel joint (UB/PFC/SHS pairs, corner/tee) | **UNSUPPORTED / BLOCKED** | — | No builder. Real A006 welded sub-connections are explicitly unsupported; Sarsfield “SHS to PFC” records name the topology but supply no size/side/run/placement. |
| Butt, intermittent, multiple runs, unequal-leg, non-45° fillet | **UNSUPPORTED** | Inputs refused. | — |
| Located weld on END_PLATE / BOLTED_AND_WELDED | **UNSUPPORTED** | The weld on a bolted-and-welded connection stays a note. | No weld solid, symbol or location. |

Frequency: 110/151 captured connections contain “weld” in their type (73%). Of these, 95% carry
members and a weld size/type, but only 6% carry plate data; the captures almost never state the
weld side, root line, run extent or face. The geometry is implementable; the remaining inputs
require explicit reviewer decisions.

### 5. Connection topologies, attachments and assemblies

| Topology / capability | Status | What is actually proven | Limit |
|---|---|---|---|
| Two-member END_PLATE (bolted) | **VERIFIED** | Plate + holes positioned by explicit `ConnectionLocation`; both members must genuinely contact it; real Sarsfield 002 and Selby 005. | No bolt hardware, no member drilling; axial END/START faces only. |
| Multi-member END_PLATE (3+) | **VERIFIED** | N-member generalisation with one plate, per-member contact/normal checks; real Selby VIEW B-B four-member connection. | One plate for all members; axial END/START only; no rotations rx/ry. |
| BOLTED_AND_WELDED | **PARTIAL** | Enters the END_PLATE path; the weld is a separate reviewed note. | No weld geometry or located symbol. |
| Welded T-joint / SHS-PFC | **PARTIAL** | Synthetic geometry + verified drawings (see §4). | Two marks only; no package acceptance; no real reviewed values. |
| Attachment to member side/flange/web | **UNSUPPORTED** | — | Attachment vocabulary is END/START only; side/web plate joints are free-text decisions with no face, coordinate, placement or weld. |
| Explicit per-member attachment placement (offset + rotation) | **PARTIAL** | Record, durable task, transform derivation, drawing annotation and re-derivation checks. | Synthetic-only; real CL004 offset/orientation is UNRESOLVED; PDF does not independently re-measure the offset. |
| Assembly membership / schedule | **PARTIAL** | Explicit source-only membership; conflicts reported, never inferred; schedule rows. | Real A006/041/043 membership conflicts unresolved; no inference allowed. |
| Holding-down / baseplate / cleat / fin plate / gusset / splice cover plates / joist hanger / strap | **UNSUPPORTED** | Recognised in source text/classification. | No connection geometry; splice is only the single END_PLATE between axial members. |
| Greater than two members on a welded topology | **UNSUPPORTED** | — | Welded dispatchers require exactly two marks. |

### 6. Drawings, schedules and package-level requirements

| Output / gate | Status | What is actually proven | Limit |
|---|---|---|---|
| Single-part PDF | **VERIFIED** | Member elevation, cross-section, title block, optional shop material list; Selby six part sheets, Sarsfield 002/PL001. | 7AG single-part evidence is presence/identity, not independent dimensional correctness. |
| Component plate detail PDF | **VERIFIED** | Measured plate outline/holes, NO_HOLES/incomplete state, source mass/area/SHA. | Plate-hole evidence is text-presence only. |
| Two-member connection PDF | **VERIFIED** | True HLR elevation, plate detail, member rows, location/attachments, material list; 7AG text + vector checks; Selby A-A/B-B. | END_PLATE geometry only. |
| Multi-member connection PDF (3–26) | **VERIFIED** | Per-member rows, schedule material list, relationship panel; true elevation; Selby B-B. | One plate; END/START only. |
| Member-face projection + cross-artifact agreement | **VERIFIED** | Re-projected from placed solids; actual PDF vector circles checked; part sheet cross-checked. | EA-only; synthetic member-hole data. |
| Shop material list parity | **VERIFIED (presence/parity)** | Source rows/totals vs catalogue kept separate; Selby 120 MATCH / 0 MISMATCH / 0 MISSING. | Visual/engineering items remain UNVERIFIED; Sarsfield full set is text-layer-unreviewed except 3 regions. |
| Single-part DXF | **PARTIAL** | 1:1 elevation/cross-section/end-plate DXF builder. | No 7AG/7AR integration; no connection DXF (explicit refusal). |
| Overall elevation / Section C-C | **PARTIAL** | Source-reference views packaged for Selby/Sarsfield. | Not a projection of the reviewed 3D model; PL018 section representation UNVERIFIED. |
| Standalone assembly schedule | **PARTIAL (pilot)** | A3 pilot schedule with decisions/provenance/weld note/blocked items. | “NOT FOR CONSTRUCTION”; never READY. |
| Welded topology drawings | **PARTIAL** | Dedicated T-joint and SHS-PFC PDFs with geometry/vector verification. | Standalone proofs; not in the 7AQ/7AR package chain; synthetic values. |
| Package READY + 7AQ ACCEPTED (scoped real job) | **VERIFIED** | Selby sheet 005: 2 connections, 8 artifacts (2 connection + 6 part), all VERIFIED, acceptance ACCEPTED, package READY, completeness COMPLETE, 7AS ACCEPTED; Sarsfield 002: 1 connection, 3 artifacts, ACCEPTED/READY. | Software/deliverable status only; `engineering_approved=False`, `fabrication_ready=False`. |
| Selby sheet-005 inventory coverage | **VERIFIED** | 18/18 inventory requirements COVERED; parity 120 MATCH / 0 MISMATCH / 0 MISSING; overall coverage UNVERIFIED solely from the Rev A/Rev 2 source issue. | Source authority unresolved. |
| Project-wide coverage / REVIEW_REQUIRED | **BLOCKED_BY_HUMAN_EVIDENCE** | Project coverage rules exist and fail closed. | Selby and Sarsfield source-issue status is UNVERIFIED; M57 decision authority is hard-false and the migration is NOT APPLIED; no real project passes. |
| A006 connection drawings / package | **UNSUPPORTED / PILOT** | 5-row schedule + four member sheets, 055X blocked; weld note verbatim but not located. | No connection drawings; 230X75PFC missing; never READY; needs human decisions. |
| Whole-project elevation, true assembly section, assembly DXF/STEP, standalone material-list PDF | **UNSUPPORTED** | — | No builder/dispatch entry. |

### Strongest demonstrated end-to-end capability

**Selby C1136 Sheet 005 Rev A — the two-connection, eight-artifact package.** It is the only
case with two concurrent connections (including the four-member VIEW B-B), true-elevation
drawings, six single-part/component sheets, 7AG geometry/vector verification, 7AQ ACCEPTED,
7AR READY, 7AS ACCEPTED, text parity against the real source PDF (120 MATCH / 0 MISMATCH /
0 MISSING), a complete package gate, deterministic rebuilds and fail-closed negatives.
Supporting suites: `test_real_world_selby_sheet_005_complete.py`,
`_parity.py`, `_package_completeness.py`, `_relationships.py`, plus
`test_real_world_multi_member_connection.py`. It uses recorded captures and source-traced
reviewer/fixture data, not the live production catalogue; it is not engineering approval or
fabrication readiness.

Sarsfield 002 is the second real scoped package: one connection + two part sheets, ACCEPTED/
READY, with six source conflicts carried as engineering limitations; A-A/PL062 is not modelled.

### Highest-priority missing capabilities (ranked)

1. **Exact section identity and CAD-family admission.** Only 10/86 tokens are EXACT; 69 are
   NONE; CHS/UA still have no builder; UC gained one in M66B but has no authoritative
   dimensioned row; live EA's builder field is now supplied by the wired adapter;
   Selby/Sarsfield/A006 real tokens are frequently absent or suffix-only. Every geometry
   feature inherits this blocker, and a fallback silently used as exact would be a correctness
   defect.
2. **General welded steel-to-steel topology for actual sections.** 73% of captured connections
   contain a weld; current support is two synthetic topologies and cannot attach to a member
   side/flange/web (END/START only). This is the largest frequency gap.
3. **Plate component types and fabrication features.** 65% of Sarsfield material rows are FL/PL;
   cleats/baseplates/stiffeners/gussets/brackets are unsupported, slots/notches/cuts are
   unsupported, and plate-hole datum/source stores are not applied. This limits real cleat,
   baseplate and stiffened connections.
4. **Bolted hardware realism.** Physical bolts exist but are not production-wired; members are
   not drilled; nuts/washers/anchors/holding-down/concrete are absent. This limits bolted and
   baseplate packages.
5. **Source authority and project-level coverage.** The source-issue decision contract is
   authored but unauthorised (403) and its migration is not applied; Selby Rev A/Rev 2,
   PL018, CL004, A006 membership and Sarsfield SHS identity remain human decisions. Even a
   perfect geometry implementation cannot make a real project COVERED/REVIEW_REQUIRED.
6. **Set-level throughput and drawing breadth.** No captured set is processed end-to-end as a
   set: the scoped benchmarks cover Selby sheet 005 (2 connections) and Sarsfield 002 (1
   connection), plus selected offline Selby page journeys. Page-set ingestion/continuation
   exists, but there is no whole-set connection/package processor, connection DXF, computed
   section or whole-project elevation.

### Dependency chains

- **Identity → geometry:** CAD admits EXACT catalogue rows only. Missing/ambiguous rows cannot
  be repaired by geometry; human identity decisions or catalogue data are required.
- **Section family → connection geometry:** every topology consumes member solids; CHS/UA
  members cannot enter any connection path, and UC can once an authoritative dimensioned row
  exists (the builder now does).
- **Attachment face → topology:** END/START resolution is the only attachment primitive; a
  general welded or cleat topology needs lateral face selection first.
- **Reviewed inputs → geometry:** weld side/root/run/size and plate-hole centres/datum are
  human facts; captures do not contain them (no slot/notch/hole fields; 86% of connections
  have no plates; 60% of member lengths absent).
- **Geometry → drawing → verification → package:** 7AG verifies against the assembly/manifest;
  7AR/7AQ require verified artifacts; coverage requires acceptance + exact source issue;
  project REVIEW_REQUIRED requires every requirement COVERED and no source blocker.
- **Persistence:** M57 (source issue), M65 (welded evidence) and the J63G2/J63J1 plate
  decision/evidence migrations are authored but NOT applied; live paths fail closed.

### Staged roadmap

| Stage | Work | Why it comes here | Exit criterion |
|---|---|---|---|
| 0 (human/governance, parallel) | Define/authorise source-document authority; decide Selby Rev A/2, PL018 representation, CL004 face/datum/attachment, A006 membership, Sarsfield SHS identity; authorise applying M57/M65 and plate-decision migrations. | These are prerequisites for real coverage, not code defects. No inference is permitted. | An authorised decision route and applied migrations; real decisions recorded and read back. |
| 1 | **Exact section admission foundation:** UC profile builder; wire live EA `leg_size → width` and `FLAT → FL`; exact-only identity reporting; close source-backed catalogue gaps where evidence exists. | Every later geometry feature depends on it; fixes the largest correctness risk (fallback/substitution). | UC geometry + verified single-part sheet from a real captured UC row; live EA/FLAT paths proven; exact-count does not regress. |
| 2 | **General welded section-to-section topology** (tee/corner between supported sections): lateral face/surface resolution, explicit root line/leg directions/size, reuse the M64 weld prism, M37 HLR and M65 evidence dispatch. | Highest observed frequency (73%); reuses existing weld/verification/evidence machinery. | Real captured welded pair with explicitly reviewed values: actual solids, one verified drawing, evidence record/reconstruction, no END_PLATE fallback. |
| 3 | **Plate component and feature coverage:** reviewed plate-type spec (cleat/base/stiffener/gusset), slots/notches/stepped outlines, >4-hole layouts, production wiring of plate-hole datum/source evidence. | 65% of material rows are plate/flat; unblocks cleats, baseplates and stiffened connections. | Plate with a reviewed slot/notch and >4 holes builds/verifies; a cleat/baseplate component reaches a verified part sheet without inventing dimensions. |
| 4 | **Bolted hardware and member holes:** wire physical bolts, member drilling, nut/washer/anchor vocabulary, member-hole + connection coexistence. | Makes bolted packages fabrication-realistic; depends on plate/hole stage. | A bolted connection draws measured bolts and member holes; hardware matches every hole; fail-closed on missing dimensions. |
| 5 | **Set-level package workflow and drawing breadth:** whole-set connection processing on top of the existing page-set continuation, assembly/connection DXF, computed sections/schedules, project coverage. | Converts component capability into complete drawing sets; depends on stages 1–4. | A multi-sheet real set is ingested, every supported connection processed, and project coverage reported with explicit blockers. |

### Recommended next implementation work package — M66

**Title:** Exact section admission foundation (UC geometry + live EA/FLAT adaptation).

**Why this one:** it is the smallest package that attacks the highest-leverage blocker. Stage 2
(general welded) has higher raw frequency but cannot be used on real sets until exact identities
and the missing column family exist; implementing it first would repeat the current pattern of
synthetic proofs. M66 is bounded, reusable by every topology, and does not require resolving any
paused engineering decision.

**Scope (code/tests only; no live DB, no migration, no catalogue write):**
- Add a genuine UC profile builder beside the existing UB/PFC builders; admit `UC` through the
  one `PROFILE_BUILDERS` / `cad_family_for` boundary.
- Wire the existing `map_live_section_to_local` adapter into the production member path for live
  EA (`leg_size → width`) and FLAT (`FLAT → FL`); refuse a live EA row without `leg_size`.
- Keep CAD EXACT-only; do not change fallback/NONE semantics or any human identity decision.
- Add a repeatable coverage assertion over the existing audit corpus: UC moves from
  “no builder” to “builder”, exact/fallback/NONE counts are reported, and no fallback is ever
  admitted to CAD.

**Measurable acceptance criteria:**
1. `build_uc_profile` produces the correct I/H section for at least the dimensioned pinned UC
   rows (`200UC46.2`, and `250UC73` if its row is verified), with bounding box and volume
   measured from the solid; missing dimension fields refuse loudly; no hard-coded sizes.
2. A real captured UC member (Sarsfield `250UC73` material row) reaches `generate_geometry` and
   a verified single-part PDF in an isolated workflow with an EXACT pinned row; no substitution.
3. `map_live_section_to_local` is called by the production adapter path; pinned live EA and
   FLAT rows adapt correctly; a live EA row without `leg_size` is refused.
4. The audit report shows UC admitted by the CAD boundary, exact/fallback/NONE unchanged for
   every other family, and `SUFFIX_FALLBACK` still never reaches CAD.
5. Focused tests only: UC builder/admission, EA/FLAT adapter, section audit, and the M47–M65
   regressions. No full suite. No live write, migration, deployment or commit.
6. Explicit non-goals: no CHS/UA, no catalogue writes, no general welded topology, no
   engineering decision.

### Audit safety statement

No code, migration, database, deployment, commit, push, reset or discard was performed for this
audit; only this handoff was updated. All paused engineering decisions remain untouched: Selby
Rev A vs Rev 2, PL018 representation, CL004 face/datum/attachment, A006 membership and
Sarsfield SHS identity. The M57 and M65 migrations remain unapplied. Engineering approval and
fabrication readiness remain **FALSE**.

## M66 — revision-bound SHS/PFC evidence reconstruction (2026-10-20)

**Gap closed.** The M53/M54 welded-evidence read routes supplied no member context, so an
`SHS_PFC_TEE` record could never reconstruct. M66 supplies it through the SAME M51A
repository, M65 topology dispatch and verification path — no second reader, repository or
geometry dispatcher.

**Revision binding (the authoritative mechanism).** The recorded `connection_review_snapshots`
row carries J21's `evidence_identity`: a SHA-256 over the project's persisted `steel_members`
and `connections` rows at that revision. The M66 resolver recomputes that digest from the rows
read now:

- equal digest → the persisted member rows are exactly those the review was computed against;
- different digest → `WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT_STALE`; current rows are never
  combined with a historical record;
- the CAD fields (`length_mm`, `section_name_raw`, …) are read from the SAME `steel_members`
  row, matched to the fingerprinted row by `id`, with mark and section name required to agree;
- section-identity and placement decisions are applied only when their `review_revision` is at
  or before the evidence's revision; later decisions never rewrite an earlier revision;
- placements still require the project's CURRENT coordinate frame (the existing rule); a
  replaced frame makes the old placement absent, so reconstruction fails closed;
- a missing row/placement/section is `WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT`; an unreadable
  store or matcher is `WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT_UNAVAILABLE` (HTTP 503).

`T_JOINT_90` never invokes the resolver; its existing path and tests are unchanged.

**Files changed:**
- `app/production_review/welded_member_context.py` — new: the ONE revision-bound context
  composition and its stale/unavailable refusals.
- `app/production_review/project_workflow_reconstruction.py` — the existing section-identity
  and placement helpers accept an optional `max_review_revision`; default behaviour unchanged.
- `app/engineering_data/repository.py` — `member_geometry_rows_for_project`, a CAD-field read
  beside the unchanged J21 evidence-identity read. The fingerprinted select is NOT altered.
- `app/engineering_data/welded_review_evidence_repository.py` — invokes the resolver only for
  `SHS_PFC_TEE` when context is absent; early revision mismatch check.
- `app/production_welded_evidence.py` — the production resolver (same seam for both metadata
  and artifact readers) and pass-through; stale→409, unavailable→503.
- `app/cad_engine/welded_review_evidence.py` — the two named refusal codes.
- `tests/test_real_world_m66_revision_bound_shs_pfc_evidence.py` — 22 isolated tests.

**Tests:** **M66 22 passed**; focused M45–M66 evidence/routing/topology/drawing-verification/
acceptance/workflow/J63E1–J63E2 batch **639 passed**. A wider run produced 21 failures in files
outside the M66 change: J24A's pre-existing public-surface/member-column pins (M60 constant,
J63E1 deep-copy), J46's known `CONNECTION_TYPE_VALUE` gap, J47's route-inventory pin, and
J50/J61 network `ConnectError` in this environment (no DNS). None imports an M66 module. No
full suite.

**Remaining inability to recover immutable member context:** the evidence digest covers the
five J21 member columns, not `length_mm` or the live catalogue dimensions. A changed length or
catalogue row is not caught by the digest itself; it is caught when the rebuilt geometry no
longer matches the recorded geometry manifest or the topology's PDF verifier. Also, once a
later extraction adds or changes `steel_members`/`connections` rows, the digest no longer
matches and an OLDER revision refuses rather than reconstructing: there is no persisted
per-revision member-context snapshot. Reconstructing across evidence evolution would need a
new persistence contract; none was invented.

**Next step before live SHS/PFC persistence can be enabled:** the M65 migration remains
**NOT APPLIED**, so no SHS evidence row can exist. The next authorised step is to apply M65
alone (never `db push`), read back the CHECK/constraint/writer/grant state, then run an
isolated authenticated SHS write → metadata read → artifact read test. The M57 source-issue
migration and the governance decision remain separate prerequisites for real project
coverage. Engineering approval and fabrication readiness remain **FALSE**.

## M66B — exact section admission: UC geometry and EA/FLAT adaptation (2026-10-20)

**What was implemented.**
- **UC geometry.** `app/cad_engine/sections.py` now has a genuine parallel-flange I/H builder
  for UC, sharing the existing UB profile algorithm through `_build_i_profile`. It consumes
  exactly the four authoritative fields (`depth`, `flange_width`, `flange_thickness`,
  `web_thickness`), centres the web, and refuses missing/inconsistent dimensions. No
  dimension is inferred from the "UC73" name. `"UC"` is now in `PROFILE_BUILDERS`
  (eight families: EA, FL, PFC, PL, RHS, SHS, UB, UC).
- **EA/FLAT production mapping.** `map_live_section_to_local` is now called at the ONE CAD
  admission boundary (`real_member_adapter._authorised_catalogue_row`), after the section
  identity is confirmed. Live EA `leg_size` becomes the builder's `width`; live FLAT becomes
  the local FL; a `PL` row is never renamed to FL; a canonical EA row with `width` and no
  `leg_size` passes through; an EA row with neither is refused. The source row is never
  mutated, and the resolved catalogue name is carried verbatim.
- **Exact identity is unchanged.** A suffix fallback is still refused before the mapped row
  can reach geometry; UC admission does not weaken the authority rule.

**Real captured 250UC73 — attempted and BLOCKED.** The captured Sarsfield FABS page 1 row is
`mark 001`, section token `250UC73`, length `5402 mm`, confidence 90. It resolves and is now
admitted by family. The authoritative dimensioned `steel_sections` row does not exist in
local evidence: the local catalogue carries `200UC46.2` as weight-only (name, family,
weight), there is no `250UC73` row, and the pinned live snapshot
`/tmp/steelspec_live_steel_sections_218.json` is absent. Geometry therefore stops with
`missing required UC geometry field(s) ['depth', 'flange_width', 'flange_thickness',
'web_thickness']`, and **no PDF is produced**. No catalogue row, dimension or weight was
invented. This is not a 250UC73 support claim. **M66C (below) subsequently supplies the
published Easysteel values as a local source-backed fixture and proves the captured member
through that fixture; the production catalogue remains unchanged.**

**Before/after section-admission audit (same corpus, same matching rules).** Corpus:
`tests/test_real_world_production_section_coverage_audit.py` — 219 occurrences, 86 raw
tokens, 74 distinct. The live snapshot this audit requires
(`/tmp/steelspec_live_steel_sections_218.json`) is absent here, so the EXACT/FALLBACK/NONE
counts below are the audit's own PINNED counts, not a fresh live recomputation; the matching
code was not changed, and the only admission change is the builder-family set.

| Measure | Before | After |
|---|---|---|
| EXACT / SUFFIX_FALLBACK / NONE | 10 / 7 / 69 | **10 / 7 / 69** (unchanged; identity rules untouched) |
| Geometry-builder families | 7 | **8** (UC added) |
| UC-family corpus tokens | 3 (0 EXACT / 1 SUFFIX / 2 NONE) | same 3 tokens; **0 become buildable** without an exact dimensioned row |
| Pinned live EA/FLAT rows through the CAD boundary | EA `leg_size` not mapped → refused; FLAT not adapted at the boundary | **EA and FLAT build through the one adapter** (example rows, not a corpus count) |
| Real captured 250UC73 member | UNSUPPORTED family | **M66B: BLOCKED — missing authoritative dimensions; 0 PDF. M66C: source-backed fixture proof only (production catalogue unchanged).** |

The builder-support change is one family, but the real exact-support count does not move:
the audit's UC tokens remain 0 EXACT and the one suffix fallback stays refused. This is a
profile-capability change, not evidence of broader drawing-set coverage.

**Files changed.**
- `app/cad_engine/sections.py` — shared I-profile, `build_uc_profile`, UC in `PROFILE_BUILDERS`.
- `app/cad_engine/real_member_adapter.py` — apply `map_live_section_to_local` at the CAD
  admission boundary; adapter failures become `GeometryValidationError`.
- `app/engineering_data/source_of_truth.py` — EA canonical (`width`, no `leg_size`) passes
  through; a row with neither is still refused; FLAT→FL and PL-unchanged semantics stated.
- `tests/test_real_world_m66_exact_section_admission.py` — 22 focused tests (new).
- Directly conflicting UC-unsupported pins updated in `tests/test_cad_engine.py`,
  `tests/test_section_catalogue.py`, `tests/test_real_world_fl_ea_section_support.py`,
  `tests/test_real_member_adapter.py`, `tests/test_real_multi_member_cad.py`,
  `tests/test_real_reviewed_connection_drawing.py`, `tests/test_real_world_e1_source_of_truth.py`
  and `tests/test_real_world_cad_authority_boundary.py` (CHS/UA remain the unsupported-family
  examples; UC weight-only rows now document the missing-dimension refusal).

**Tests.** **M66B 22 passed.** Focused section/builder/identity/adapter/single-part/Selby/
welded batch **959 passed, 13 skipped**, with 5 failures confined to
`tests/test_real_world_fl_ea_section_support.py`'s real VIEW A-A journey: they stop earlier at
`7AA_PLATE_JOINT` because no plate-joint decision reader/store is available (the J63J1
migration is unapplied). That is independent of section admission and was already the journey's
fail-closed behaviour. `test_real_world_production_flat_cad_admission.py` (the pin that
enumerates the builder map and the shared `cad_family_for` callers) is **57 passed, 46
skipped**; its skips require the absent live snapshot. Two `test_real_world_material_extraction`
tests fail only because `/Users/chad/Downloads/FABs.pdf` is absent in this environment (no
source PDF), not because of a section change. No full suite run.

**Next families still unsupported / data-blocked (ranked).**
1. **UC real data** — builder exists; the immediate blocker is authoritative dimensioned rows
   (especially `250UC73`) with provenance and unit weight. No code change is needed once the
   data exists.
2. **PL source-family identity** — the plate builder exists, but 14 PL tokens are NONE, the live
   enum has no `PL` family, and 38 Sarsfield material rows use `...PL`; exact identity or a
   reviewed mapping is required.
3. **CHS** — no builder; the live enum and catalogue vocabulary include it.
4. **UA** — no builder and the family is absent from the catalogue.
5. **RHS** — builder exists; no catalogue row or real-project use, so real coverage is UNKNOWN.

**Next step for the 250UC73 proof.** M66C supplies the authoritative values from Easysteel
*Structural Sections* p20 in a LOCAL FIXTURE and proves the captured mark 001 through the
unchanged path (see below). Promoting those values into the production catalogue remains a
separately authorised write. Engineering approval and fabrication readiness remain FALSE.

## M66C — authoritative UC source evidence and captured-member proof (2026-10-20)

**Source.** Easysteel, *Structural Sections*, document
`Structural-Steel_V13.02.0621_WEB.pdf`, Universal Columns table, printed page 20, retrieved
2026-10-20:
`https://www.easysteel.co.nz/web/assets/Structural-Steel_V13.02.0621_WEB.pdf`.
The values below are the published values supplied in the M66C instruction and transcribed
verbatim into the fixture; no network retrieval was performed in this environment, so the
source URL/page/date are recorded provenance rather than a fresh fetch.

| Supplier designation | SteelSpec token | depth | flange width | flange thk | web thk | mass |
|---|---|---:|---:|---:|---:|---:|
| 250 × 73 UC | `250UC73` | 254 mm | 254 mm | 14.2 mm | 8.64 mm | 72.9 kg/m |
| 200 × 46 UC | `200UC46.2` | 203 mm | 203 mm | 11 mm | 7.32 mm | 46.2 kg/m |

**Identity decision — explicit, no alias.** SteelSpec's matcher normalises only whitespace
and case; it has **no** alias/fuzzy rule mapping the supplier spelling `250 × 73 UC` to the
SteelSpec token. M66C therefore keys the fixture by the EXACT captured/catalogue tokens
(`250UC73`, `200UC46.2`) and records the supplier designation separately in the source
metadata. `CatalogueMatcher(fixture).match("250 × 73 UC")` is `None`; the supplier spelling is
never silently accepted. This is an explicit reviewed correspondence, not a new matching rule.

**Fixture vs production.** The rows live in `tests/data/uc_supplier_sections.py`, are imported
only by tests, and are **not** in `app.engineering_data.section_catalogue.CATALOGUE`. The
production-local `200UC46.2` row remains weight-only; there is no production `250UC73` row. A
matcher built from the fixture declares `catalogue_version = None`. Any output is a
**source-backed fixture artifact**, never a production-catalogue artifact.

**Captured-member proof.** The real Sarsfield FABS page 1 capture is mark `001`, section
`250UC73`, length `5402 mm`, quantity 1, confidence 90. The FABS material list states grade
`300+` and a 393.8 kg line total; `72.9 × 5.402 = 393.8`, corroborating the published unit
mass. Through the unchanged `real_member_to_validated_member` → `generate_geometry` path the
member builds a 254 × 254 × 5402 mm parallel-flange I-section (all four published dimensions
used; volume checked against the I-section area), and the existing single-part PDF generator
produces a sheet carrying `MARK 001`, `SECTION 250UC73`, `LENGTH 5402 mm`, `QTY 1`,
`FLANGE THK: 14.2 mm`, `WEB THK: 8.64 mm` and `72.9` kg/m.

**Artifact.** `artifacts/m66c-uc-source-evidence/001-250UC73-fixture.pdf`
- SHA-256 `b9e3e70f05aa6524eacf31d8122a6cd4d0a8f20541a4ac30df6348cd514ec89d`, 3316 bytes.
- Banner: `M66C SOURCE-BACKED FIXTURE — NOT PRODUCTION CATALOGUE`.
- Generic 7AG artifact checks PASSED; the existing single-part identity check PASSED for
  `MARK 001 / SECTION 250UC73 / LENGTH 5402 mm / QTY 1`. The overall connection-oriented
  verification is `NOT_VERIFIABLE` solely because a standalone part has no reviewed connection
  assembly; that correspondence is not asserted.
- `artifacts/m66c-uc-source-evidence/README.md` states the source, values, identity distinction
  and the fixture/production boundary.

**Negative cases proven.** A missing published dimension still refuses with
`missing required UC geometry field(s)`; the supplier designation is not a matcher alias and
refuses as an unrecognised section; `200UC46` still resolves to `200UC46.2` only through the
suffix fallback and is refused by the CAD authority rule; a `PL` row stays `PL` and is never
reclassified as UC; `app/` does not import the fixture module.

**Files changed.** `tests/data/uc_supplier_sections.py` (new fixture evidence),
`tests/test_real_world_m66c_uc_supplier_evidence.py` (new, 14 tests), the artifact + README,
and this handoff. No production code, catalogue, migration or database change.

**Tests.** **M66C 14 passed.** Focused section/builder/identity/adapter/single-part/Selby/
welded batch **1064 passed, 59 skipped**. The only section-adjacent failures seen in this
working tree remain the pre-existing `test_real_world_fl_ea_section_support.py` VIEW A-A
journey's `7AA_PLATE_JOINT` gate (no plate-joint decision reader/store; J63J1 unapplied), which
is independent of UC evidence. No full suite.

**Remaining limitations.** The fixture is local evidence, not the live catalogue; the
production catalogue still has no dimensioned `250UC73` row and its `200UC46.2` row is
weight-only. Promotion requires a separate, explicitly authorised catalogue write and a live
readback. The supplier's printed designation is not a matcher alias; a future alias would need
its own explicit identity decision, not a fuzzy match. Only the two published UC rows are
covered; no claim is made about other supplier sections or broader drawing-set coverage.

## M66F — live application and verification (2026-10-21)

**Status: APPLIED AND VERIFIED (database schema only).** The corrected migration was applied
exactly once to the live SteelSpec project after the M66G4 preflight; all required read-only
checks passed. The subsequent application release is recorded in the next section.

### Applied artifact and target
- File: `supabase/migrations/20261023000000_m66f_member_section_decision_lifecycle.sql`
- Applied SHA-256: `08782eac6786cebdfdf8782cc0969866d138dc256b29155fe81f3f3f87cc3017`
- Command: `supabase db query --linked -f /Users/chad/Downloads/steelspec-api/supabase/migrations/20261023000000_m66f_member_section_decision_lifecycle.sql` — exit 0, no error output. No `db push`, `migration up`, or other migration was used.
- Live target: project ref `yzwqhekpardekbczqtce`; database `postgres`; user `postgres`; server PostgreSQL **17.6**.

### Live schema — verified after application
- **8 M66F columns**: `member_id`, `source_drawing_id`, `source_document_id`,
  `source_drawing_revision`, `decision_sequence` (integer NOT NULL default 1),
  `supersedes_decision_id`, `catalogue_binding` (jsonb), `decision_contract_version`
  (integer NOT NULL default 1). The table now has **20 columns** total (12 J63E1 + 8).
- **4 M66F foreign keys**, all ON DELETE NO ACTION: `member_id → steel_members(id)`,
  `source_drawing_id → drawings(id)`, `source_document_id → project_documents(id)`,
  `supersedes_decision_id → member_section_decisions(id)`.
- **8 M66F CHECK constraints** — not seven. The eighth is
  `member_section_decisions_binding_name_check`, added by the M66G2 correction and present in
  the applied file. The full set is: contract-version, sequence, source-revision,
  binding-object, binding-name, no-self-supersession, first-sequence, and scoped-contract.
- **4 M66F indexes**: member/sequence unique, legacy mark/revision partial unique,
  one-successor unique, and project/member lookup. Totals now: **24 constraints, 5 indexes,
  2 triggers**.
- **Guard:** `member_section_decisions_supersession_guard` is a BEFORE INSERT trigger;
  its function is SECURITY DEFINER with `search_path = pg_catalog, public`, contains the
  M66G2 governing-order rule, and derives drawing ownership through
  `drawings.drawing_set_id -> drawing_sets.id -> drawing_sets.project_id` (it does **not**
  read `drawings.project_id`).
- **J63E1 protection intact:** `member_section_decisions_append_only` remains a
  BEFORE DELETE OR UPDATE trigger and is enabled.
- **RLS/grants:** RLS enabled, **0 policies**; `service_role` has **INSERT/SELECT only**;
  `anon`/`authenticated` have no table grants.
- **Data:** `member_section_decisions` still contains **0 rows**; no member decision was
  created.

### Live schema versus migration-history tracking
- **Live schema:** M66F is applied — the columns, FKs, CHECKs, indexes, trigger and function
  above exist.
- **Migration tracking:** intentionally **unchanged**. The latest tracked version remains
  `20260917023812` in `supabase_migrations.schema_migrations`; there is **no** row for
  `20261023000000`. M57 and M65 also remain untracked and unapplied.
- Live object state is authoritative for these manually applied migrations. Do **not** use
  `supabase db push` or `supabase migration up`: the CLI's local migration discovery is broken
  for this repo (`Using workdir /Users/chad/Downloads`; no local entries in
  `supabase migration list --linked`), and the incomplete history could cause unrelated
  migrations to be attempted.

### Not acquired and not changed
- The M57 source-issue schema is **not** present (`public.source_issue_decisions` is absent).
- The M65 SHS/PFC topology widening is **not** applied
  (`welded_review_evidence_topology_check` still allows only `T_JOINT_90`).
- At the time of this database application: no catalogue modification, member section-identity
  decision, RPC write, privilege change beyond the migration's exact DDL, application
  deployment, commit, push, reset or discard. The subsequent application release is recorded
  in the next section.
- Neither Sarsfield `001` member row was selected, merged or modified.
- Engineering approval and fabrication readiness remain **FALSE**.

### Limitations retained
- Historical PDFs, acceptance records and packages are **not** proactively invalidated. The
  7AG binding check applies only to a verification run that receives the current binding; there
  is no persisted artifact registry that re-scans every historical output.
- Duplicate-member selection remains fail-closed and **human-governed**; duplicate
  `steel_members` reconciliation is a separate data-governance task.
- This database report did not establish application deployment. The subsequent application
  release is recorded in the next section; the live schema accepts the M66F columns. No
  section-identity POST decision was made in either milestone.
- The live server is PostgreSQL **17.6**; the disposable validation used **17.11**. The live
  post-application checks passed on 17.6.

### History preserved
The M66F, M66G, M66G2 and M66G3 sections below record the pre-application contract and the
blockers that shaped it: the M66G1 legacy-governing defect, the M66G2 supersession/integrity
correction, and the M66G3 live drawing-schema correction. Their statements that the migration
was unapplied describe those milestones and are historical; the final corrected file was
subsequently applied and verified as above.

## M66F — production application release (2026-10-21)

**Status: RELEASED AND VERIFIED.** The isolated M66F application scope is live on the Railway
production service. This section records the application deployment; the database migration is
recorded above. No live section-identity POST decision was made.

### Release artifact and target
- **Release commit:** `45fa2887011d77cf759d7bfd998db5bdb6503e90`, parent
  `21db5f362ab1eef69dab14575c5c90c51ecb0864`; pushed to `origin/main` as a normal
  fast-forward (`eef8375..45fa288`).
- **Railway target:** project Steel Spec `fdb1b10b-30cb-42f0-bfba-384a383a77eb`, environment
  production `6deb1c37-0885-43df-9a6e-f1bc1242344e`, service steelspec-api
  `455c1386-d081-42cf-a1ee-55a51992f3d1`, public URL
  `https://steelspec-api-production.up.railway.app`.
- **Deployment:** `1d5f4b88-847d-438c-964e-81d0686dd6c4`, status **SUCCESS**, source commit
  `45fa288…`, repository `kiwi74/steelspec-api`, branch `main`, builder **DOCKERFILE**,
  Railway image `sha256:50eca51982b424152dac1917c520f8f6006cf620ac96988079e759a787c868d8`,
  1 running replica. The deployment supports rollback/redeploy.
- **Local validation:** image `sha256:fae88d3103d60b0ff13f864ca88eea89adba74d4945d943970c6404278815872`;
  final release manifest SHA-256
  `e7c397474d8186761fffaf5081d7d0f8fd48f30c648d78962542bf16a91bbd0b`.

### Included scope and validation
- 12 application files, the M66F migration source, focused lifecycle/typed/production-binding/
  acceptance tests, the J63E1 API/reconstruction test, the M66C UC evidence test, and the
  portable `tests/data/m66c_fabs_page1_material_row_001.json` fixture.
- Committed-snapshot validation: **406 passed, 0 failed**.
- Explicit exclusions, not passing and not relabeled:
  - `test_the_migration_is_additive_and_appends_nothing_to_existing_tables`
  - `test_the_migration_is_authored_and_not_applied`
  - `test_the_page_shows_the_decision_and_adds_no_control` (reviewer-evidence UI)
- Excluded features/scope: reviewer-evidence UI, J63E2 member positions, full multi-artifact
  package functionality, M57 and M65.

### Live verification (read-only)
- `GET /health` → **200**.
- `GET /openapi.json`: **17 paths**; typed
  `POST /production/review/{project_id}/section-identities` present with required `member_id`
  and documented `200/403/404/409/422/503` responses; `GET /production/review/{project_id}/shop-drawings`
  present; no `/source-issues` or `/welded-evidence`.
- No write-capable section-identity route was called.

### Database schema versus tracking
- The M66F database schema remains applied and verified (checksum
  `08782eac6786cebdfdf8782cc0969866d138dc256b29155fe81f3f3f87cc3017`; 8 columns, 4 FKs,
  8 CHECKs, 4 indexes; `member_section_decisions` has 0 rows).
- Migration tracking was intentionally **not changed**: latest tracked version
  `20260917023812`; M57, M65 and M66F remain absent from
  `supabase_migrations.schema_migrations`. The historical tracking gap remains.
- No migration was applied during this release; no database write or catalogue change occurred.

### Release-preparation history (M66H)
M66H1 showed that a candidate based only on remote `main` regressed shop-drawings and could not
collect the complete M66F suite. M66H2/M66H3 moved to the `21db5f3` shop-drawings baseline,
added the typed contract, reconstruction and artifact-binding verification, and produced the
complete M66F lifecycle candidate. M66H4 completed the production single-part dispatch binding,
the stale/absent-binding outcomes and the acceptance refusal. M66H5/M66H6B verified Railway
access, the automatic `main` trigger and the manual `21db5f3` deployment. Under the Option B
decision, the J63E1 migration source was excluded and its two source-inspection tests plus the
reviewer-evidence UI test were explicitly excluded from the release gates.

### Limitations preserved
- Sarsfield mark `001` still has two persisted member rows; neither was selected or modified.
- No real section-identity decision, catalogue mutation or engineering approval was created.
- Historical PDFs/packages are not proactively invalidated; duplicate-member selection remains
  human-governed. Engineering approval and fabrication readiness remain **FALSE**.

## M66F — safe, reversible member section-identity decisions (2026-10-20)

> **STATUS UPDATE (2026-10-21):** the corrected migration has since been **applied live and
> verified**. The pre-application record in this section is preserved; see
> **M66F — live application and verification** above for the applied state.

**Problem closed.** J63E1 recorded a decision by `(project_id, member_mark, review_revision)`
only. Two persisted `steel_members` rows can share a mark; the raw section token was stored but
not validated or used for scope; a correction required a later J22 review revision the decision
route cannot create; and the decision recorded no catalogue data, so a later `steel_sections`
change silently changed what it meant.

**Contract now implemented locally.**
- **Member scope:** a new decision must name `member_id` (a real `steel_members.id`). The route
  derives and stores the member's `source_drawing_id`, `source_document_id` and drawing
  `revision`, validates project ownership, and refuses a token that differs from the member's
  own `section_name_raw`. A decision for a duplicate mark row that is not the reconstruction's
  selected row is refused (`MEMBER_IDENTITY_REFUSED_MEMBER_NOT_SELECTED`) rather than recorded
  and silently ineffective.
- **Correction without a new review revision:** `decision_sequence` is DECISION-LOCAL. A first
  decision is 1; a correction names the current governing decision in `supersedes_decision_id`
  and carries sequence prior+1. `review_revision` stays the truthful J22 revision and is never
  advanced or rewritten.
- **Explicit lineage:** `supersedes_decision_id` is a self-FK with a one-successor unique index;
  the database trigger and the pure guard refuse self/cross-member/non-governing/unknown/cyclic
  supersession. History remains append-only and readable.
- **Catalogue binding:** `catalogue_binding` stores name, family, every geometry field, weight,
  catalogue version and a sha256 digest. The route refuses a resolved decision whose family has
  no builder or whose required geometry is missing; the read path re-reads the row and refuses
  a changed digest (`SECTION_IDENTITY_REFUSED_CATALOGUE_CHANGED`).
- **Artifact freshness:** `app/cad_engine/section_decision_freshness.py` provides
  FRESH/STALE/UNVERIFIABLE/NOT_APPLICABLE. Single-part expectations carry the binding used;
  7AG's new `SECTION_DECISION_BINDING` check passes only when the current governing binding is
  supplied and equal, fails on mismatch, and is NOT_VERIFIABLE when no current binding is
  supplied. Verification never edits historical bytes.
- **No engineering implication:** this is a reviewer-recorded identity decision. It is not a
  dimensional approval, engineering approval or fabrication readiness.

**Migration.** `supabase/migrations/20261023000000_m66f_member_section_decision_lifecycle.sql`
— forward-only, adds the scope/lineage/binding columns, replaces the old mark/revision unique
constraint with the member/sequence unique index, adds the supersession/scope-integrity trigger
and checks, and documents its rollback limitations. **AUTHORED and locally validated here;
APPLIED AND VERIFIED LIVE on 2026-10-21** (see the live-application section). SHA-256
`08782eac6786cebdfdf8782cc0969866d138dc256b29155fe81f3f3f87cc3017` (M66G2 corrected the
governing-prior rule and added the scope/binding-name guards; M66G3 corrected drawing
ownership to traverse `drawing_sets`, because live `drawings` has no `project_id`. The
pre-M66G2 digest was `79b57901f94164c973674dc49ce29876dafb144677d6b38281846e3406f94590`;
the M66G2 digest was `7c057592f70ddd04e0f81c9d56e27cba417e2d2114d08197bd45bb3dc84d7373`).

**Files changed.** `app/cad_engine/member_section_identities.py`,
`app/cad_engine/section_decision_freshness.py` (new),
`app/engineering_data/member_section_decision_repository.py`,
`app/engineering_data/repository.py`, `app/production_member_identities.py`, `app/main.py`,
`app/production_review/project_workflow_reconstruction.py`,
`app/production_review/welded_member_context.py`, `app/production_reviewer_evidence.py`,
`app/review_ui/render.py`, `app/cad_engine/interface.py`,
`app/cad_engine/real_member_adapter.py`, `app/cad_engine/drawing_dispatch.py`,
`app/cad_engine/drawing_output_verification.py`, `app/cad_engine/project_workflow.py`, the new
migration, `tests/test_real_world_m66f_section_decision_lifecycle.py` (new; 33 tests after
M66G2), the
existing J63E1/J63E2/drawing-verification test fixtures/pins, and this handoff. At this
milestone no live database write, catalogue change, commit, push, reset or discard occurred.
No real Sarsfield/Selby/A006 decision.

**Tests run (focused, no full suite).** M66F **26 passed**; J63E1/J63E2 **116 passed**; M66C
**14 passed**; M66 revision-bound **22 passed**; assembly decision wiring **25 passed**; the
wider focused batch of J63E1/J63E2/M66F/M66/M66C/exact-section/assembly/
drawing-verification/production-acceptance/project-workflow/M51A/M65 **421 passed, 2
deselected**. New M66F tests cover duplicate marks, token/drawing/revision mismatches, first
decision, valid correction, duplicate/stale/cyclic/unrelated/cross-member refusals, catalogue
change, missing geometry/source, artifact stale/refusal, server-owned fields, append-only insert
and the then-unapplied migration.

**Known limitations.**
- The production 7AG path supplies the bindings read when the workflow started; a decision
  recorded after that workflow (outside its claim) requires a new workflow/revalidation. There
  is still no persisted artifact registry that enumerates every historical PDF/acceptance and
  revalidates it after a decision change. The new check refuses to call a binding-bearing part
  current without a current binding, but old packages are not proactively re-scanned.
- At this milestone the migration was unapplied, so live decision rows could not yet carry the
  new columns. It was subsequently applied live on 2026-10-21; live rows can now carry them.
- A decision for a non-selected duplicate mark row is refused, not reconciled; duplicate
  `steel_members` cleanup remains a separate data-governance task.
- No real section identity (including Sarsfield `250UC73`), dimensional approval, engineering
  approval or fabrication readiness was decided.

## M66G — disposable PostgreSQL validation and migration-inventory repair (2026-10-20)

**Result: ACCEPTED WITH LIMITATIONS at this milestone.** M66F's migration was locally verified
but **was NOT APPLIED live at that time**. The final corrected migration was subsequently
applied live on 2026-10-21 — see **M66F — live application and verification** above. No real
decision, catalogue change, deployment, commit or push was made here.

### Checksum and isolation
- Migration: `supabase/migrations/20261023000000_m66f_member_section_decision_lifecycle.sql`
- Expected and actual SHA-256 at M66G time: `79b57901f94164c973674dc49ce29876dafb144677d6b38281846e3406f94590` (historical; superseded by M66G2's `7c057592f70ddd04e0f81c9d56e27cba417e2d2114d08197bd45bb3dc84d7373`, then by M66G3's `08782eac6786cebdfdf8782cc0969866d138dc256b29155fe81f3f3f87cc3017`)
- Target: local Docker container `steelspec-m66f-pg`, image `postgres:16`, label
  `steelspec-m66f=disposable`, host binding `127.0.0.1:55433`; server PostgreSQL **16.15**.
- A session-variable guard plus the container label and image were checked before SQL. The
  container was removed and Colima stopped after the run. No linked/shared database was used.

### Phase 1 — inventory repair
The five reported migrations were confirmed missing from every exact list:
`20261020000000_m51a_welded_review_evidence.sql`,
`20261020010000_m52d_fix_welded_evidence_json_key.sql`,
`20261021000000_m57_source_issue_decisions.sql`,
`20261022000000_m65_welded_evidence_topology.sql`,
`20261023000000_m66f_member_section_decision_lifecycle.sql`.
They were appended, with comments, to the exact lists in J16, J17, J18, J19, J20, J21, J29 and
J66, and to the canonical `j13.MIGRATIONS` list used by J16/J17/J18. J21's `written_in` map also
gained M51A for both `connection_review_snapshots` and `connection_review_items`, because M51A
names both structurally through its composite FKs. No migration file was edited. All **8/8**
corrected exact-list tests passed, and J13's canonical inventory test (2 tests) also passed.

### Phase 2 — disposable schema assertions
Applied J63E1, inserted one legacy J63E1 decision, then applied M66F once in a transaction with
`ON_ERROR_STOP`. All assertions passed:
- 8 new columns; 4 new FKs (member, source drawing, source document, superseded decision).
- 4 indexes: member/sequence unique, legacy mark/revision partial unique, one-successor unique,
  project/member lookup.
- 7 new CHECK constraints at this milestone; the final applied migration has **8** after the
  M66G2 correction added `member_section_decisions_binding_name_check`. Both triggers
  (`append_only`, `supersession_guard`) and the supersession function were present.
- RLS enabled with zero policies; `service_role` has INSERT/SELECT and no UPDATE/DELETE/TRUNCATE.
- Legacy row unchanged: `member_id NULL`, sequence 1, contract version 1, binding NULL.
- Legacy mark/revision duplicate refused; member/sequence duplicate refused; one-successor
  duplicate refused.
- Valid legacy-row correction (seq 2) and a second correction (seq 3) succeeded.
- Invalid scope (missing member/drawing/binding, zero sequence), all four FK refusals, unknown
  prior, wrong sequence, cross-member, cross-project, non-governing legacy prior and
  self-supersession all refused with the expected SQLSTATE/message.
- UPDATE and DELETE refused by the append-only trigger; `service_role` lacks table write
  privileges.
- **Rerun:** second apply exits 3 at the first `ADD CONSTRAINT`
  (`member_section_decisions_contract_version_check` already exists). The transaction aborts;
  the applied schema remains 8 columns / 4 indexes / 2 triggers and the 6 test rows are intact.
  The migration is **not idempotent**; this is a one-time application, not a rerunnable script.

### Discrepancies recorded, not silently reconciled
- The database permits a version-2 first scoped decision (`supersedes_decision_id NULL`,
  sequence 1) even when a legacy mark-scoped decision exists. The application route refuses that
  as `MEMBER_IDENTITY_REFUSED_SUPERSESSION_REQUIRED`; the DB guard is weaker than the app policy.
- The DB trigger refuses self-supersession; longer cycles are refused by the application's
  chain walk. A direct privileged insert with a pre-chosen id could theoretically create a
  longer cycle; the route never supplies an id.
- The DB CHECK validates only that `catalogue_binding` is a JSON object. The application records
  and verifies the digest; the digest/geometry mismatch refusal is application-level.

### Phase 3 — focused tests
**243 passed** (no full suite):
- corrected inventory tests **8**;
- M66F + J63E1 + J63E2 **142**;
- drawing verification + multi-artifact + M66 revision-bound evidence **47**;
- production acceptance + multi-artifact acceptance **46**.

The old-schema 503 path, legacy readability, scoped-vs-sibling non-resolution, catalogue-change
refusal and artifact binding pass/fail/not-verifiable behavior remain covered.

### Remaining limitations
- Duplicate-mark selection is fail-closed but not a general reconciliation policy: the earliest
  `created_at` row is selected and a decision for its sibling is refused. Neither Sarsfield
  `001` row was selected, merged or deleted. Human-approved duplicate reconciliation is still
  required before broad production use.
- Historical PDFs, acceptance records and packages are not proactively invalidated. The 7AG
  binding check only affects a verification run that receives the current binding; there is no
  persisted artifact registry, and the durable path remains revisionless/upsert.
- At this milestone the migration was unapplied and the live table still rejected `member_id`
  with SQLSTATE 42703. It was subsequently applied live on 2026-10-21.
- Engineering approval and fabrication readiness remain **FALSE**.

**Files changed in M66G:** the eight exact-list test files
`tests/test_real_world_j16_pdf_continuation.py`,
`tests/test_real_world_j17_parse_failure_retry.py`,
`tests/test_real_world_j18_page_exception_surface.py`,
`tests/test_real_world_j19_production_review_binding.py`,
`tests/test_real_world_j20_connection_review_persistence_gap.py`,
`tests/test_real_world_j21_connection_review_data_model_design.py`,
`tests/test_real_world_j29_annotation_evidence_surface.py`,
`tests/test_real_world_j66_field_evidence_citations.py`, the canonical
`tests/test_real_world_j13_project_status_truth.py`, and this handoff. M66F migration and
application code were not changed.

## M66G2 — correct M66F supersession and database integrity guards (2026-10-20)

**Result: ACCEPTED WITH LIMITATIONS at this milestone.** M66F's migration was corrected and
locally revalidated; it **was NOT APPLIED live at that time**. The final corrected migration was
subsequently applied live on 2026-10-21 — see **M66F — live application and verification**
above. No real decision, catalogue change, deployment, commit or push was made here.
Engineering approval and fabrication readiness remain **FALSE**.

### Checksum and isolation
- Migration: `supabase/migrations/20261023000000_m66f_member_section_decision_lifecycle.sql`
- SHA-256 at M66G2 time: `7c057592f70ddd04e0f81c9d56e27cba417e2d2114d08197bd45bb3dc84d7373` (superseded by M66G3's `08782eac6786cebdfdf8782cc0969866d138dc256b29155fe81f3f3f87cc3017`)
- Target: local Docker container `steelspec-m66g2d`, image `postgres:16`, host binding
  `127.0.0.1:55443`; server PostgreSQL **16.15**. Synthetic roles and data only. No linked or
  shared database, no Supabase URL or token. Earlier M66G2 containers (`steelspec-m66g2`,
  `steelspec-m66g2b`, `steelspec-m66g2c`) were retained as evidence of the intermediate
  failures.
- At this milestone M66F was confirmed unapplied from the file's
  `EXECUTION STATE: AUTHORED, NOT APPLIED`, the handoff's live-state record, and the absence of
  any application record. No applied migration history was edited; the subsequent live
  application also left tracking unchanged.

### Defect and correction
M66G1's defect: the guard used `max(decision_sequence)`, and every legacy row carries sequence
1, so it could not tell a revision-1 governing legacy row from a revision-0 older one. The
correction reproduces `governing_decisions()`/`validate_supersession()`:
- scoped rows (`member_id` not null) partition by `member_id` and govern whenever the member has
  any scoped row;
- legacy rows partition by `member_mark` and govern only as the fallback;
- ordering is `decision_sequence`, `review_revision`, `recorded_at`, all descending;
- a tie on the full ordering key is refused rather than resolved.

The same BEFORE INSERT trigger now also refuses a version-2 (or hybrid version-1-with-member)
insert whose member is not in the decision's project, whose mark differs, whose drawing token
differs, or whose source drawing/document belongs to another project.
`catalogue_binding->>'name'` must equal `resolved_section_name` whenever a binding is present.
The guard is `SECURITY DEFINER` with `search_path = pg_catalog, public`: its reads of
`steel_members`, `drawings` and `project_documents` must not depend on the caller's own SELECT
grants (a role with INSERT but no SELECT previously failed with "permission denied" instead of
the intended guard).

### Database evidence
- Applied J63E1, three legacy rows (mark `LEG` at revisions 0 and 1; mark `009` at revision 5),
  then the corrected M66F once with `ON_ERROR_STOP`.
- 24 constraints (8 M66F CHECKs, including `binding_name_check`), 5 indexes, 6 foreign keys
  (4 M66F, all ON DELETE NO ACTION), 2 triggers, 2 functions. RLS enabled with 0 policies;
  `service_role` has INSERT/SELECT only; `anon`/`authenticated` have no table privileges.
- **30 probes: 7 allowed, 23 refused.** The old repro (supersede revision 0 while revision 1
  governs) is now `MEMBER_DECISION_REFUSED_SUPERSESSION_NOT_GOVERNING`; the revision-1
  correction succeeds. A legacy row is refused when the member has a scoped row; the scoped
  correction succeeds. Missing/cross-member/cross-project/unrelated-mark priors, invalid
  sequences, self-supersession, every scope mismatch, unknown member/drawing/document,
  binding-name mismatch, and both v1-bypass probes are refused.
- Unique-key backstops (triggers disabled for one disposable transaction): duplicate member
  sequence `23505 member_sequence_unique`; second successor `23505 one_successor`; duplicate
  legacy revision `23505 legacy_mark_revision_unique`.
- Append-only: UPDATE/DELETE refused by the trigger as owner; `service_role` lacks UPDATE/
  DELETE/TRUNCATE; `anon`/`authenticated` have no table privileges. The trigger still fires for
  `service_role` (cross-member refusal) despite its lack of an EXECUTE grant.
- No partial or malformed rows: 10 rows after the guarded matrix (4 legacy / 6 scoped), 0 v2
  rows without member/drawing, 0 binding-name mismatches; one additional valid `service_role`
  insert brought the total to 11.
- Rerun: second apply exits 3 at `member_section_decisions_contract_version_check` already
  existing (`42710`), rolls back exactly; 24 constraints / 5 indexes / 2 triggers / 11 rows
  remain intact. **Not idempotent**, by design.

### Focused tests
- M66F **33 passed** (5 new legacy/mixed/ambiguity tests and 2 new SQL-text guard tests).
- J63E1/J63E2/M66 exact/M66 revision-bound **158 passed**, 2 deselected.
- Corrected inventory files **576 passed, 8 failed, 2 skipped**; the 8 failures are the same
  pre-existing, unrelated J17/J21/J29/J66 vocabulary/design drift recorded in M66G1.
- Artifact tests **45 passed, 3 failed**; the failures are the same pre-existing
  `test_drawing_dispatch.py` purity/drift failures, unrelated to M66F.

### Remaining application-only safeguards and limitations
- `catalogue_binding` family, geometry, weight and digest are not compared with the live
  catalogue by SQL; the application records and verifies the digest. The database enforces only
  object shape and name equality.
- The database does not require `source_document_id` to equal the source drawing's
  `document_id`, nor `source_drawing_revision` to equal the drawing's revision; the application
  validates both. `evidence_document_id` project ownership also remains application-enforced.
- True version-1 legacy rows (`member_id` NULL) remain outside the new scope checks by design;
  a version-1 row that carries a `member_id` is now checked.
- Historical PDFs, acceptance records and packages are not proactively invalidated. The 7AG
  binding check applies only to a verification run that receives the current binding; there is
  still no persisted artifact registry that re-scans every historical output.
- Duplicate-mark selection remains fail-closed and human-governed; neither Sarsfield `001` row
  was selected, merged or deleted.
- At this milestone the migration was unapplied; the live table has since acquired the M66F
  columns and checks in the 2026-10-21 application.

**Files changed in M66G2:** the M66F migration,
`app/production_member_identities.py` (maps the new database scope refusals into the existing
request-refusal codomain), `tests/test_real_world_m66f_section_decision_lifecycle.py`, and this
handoff. No other migration, application, catalogue or deployed resource was changed.

## M66G3 — correct live drawing-schema compatibility (2026-10-21)

**Result: ACCEPTED WITH LIMITATIONS at this milestone.** The M66F migration was corrected for
the live drawing schema and locally revalidated. It **was NOT APPLIED live at that time**; no
live database was contacted and no linked execution was performed here. The final corrected
migration was subsequently applied live on 2026-10-21 — see **M66F — live application and
verification** above.

### Checksum and isolation
- Migration: `supabase/migrations/20261023000000_m66f_member_section_decision_lifecycle.sql`
- SHA-256: `08782eac6786cebdfdf8782cc0969866d138dc256b29155fe81f3f3f87cc3017`
- Target: local Docker container `steelspec-m66g3`, image `postgres:17`, host binding
  `127.0.0.1:55445`; server **PostgreSQL 17.11**. The live server reports **17.6**, so this is
  a minor-version difference, not a version-matched validation.
- The disposable schema reproduces the relevant live relationships: `drawings.drawing_set_id
  NOT NULL -> drawing_sets.id`, `drawing_sets.project_id NOT NULL -> projects.id`,
  `drawings.document_id -> project_documents.id`, `project_documents.project_id NOT NULL`,
  `steel_members.project_id NOT NULL`, and **`drawings` has no `project_id`**.
  `steel_members.mark` and `section_name_raw` are nullable, as live. Only the columns and
  constraints the guard reads are modelled; unrelated upstream columns, defaults and RLS are
  omitted.

### Correction
- The old guard read `select d.project_id ... from public.drawings d`; that column does not
  exist live.
- The corrected guard reads `drawings.drawing_set_id`, then `drawing_sets.project_id`, and
  compares that to the decision's `project_id`. A missing drawing, a drawing with no set, a
  missing set, a set with no project, and a set in another project refuse with distinct codes:
  `SCOPE_DRAWING_UNKNOWN`, `SCOPE_DRAWING_SET_UNKNOWN`, `SCOPE_PROJECT_UNKNOWN`,
  `SCOPE_PROJECT_MISMATCH`.
- Member project/mark, raw drawing token, source document project, and binding-name agreement
  are unchanged. The two new database refusal codes are mapped to
  `INPUT_REFUSED_INVALID_FIELD` in the route.

### Test results
- **32 probes: 7 allowed, 25 refused**; the harness assertion passed and `ROLLBACK` left
  **0** decision rows.
- Valid same-project drawing accepted; a drawing in another project's set refused; missing
  drawing, drawing set and project refused (the missing-set/project branches are reached by
  dropping the live FKs inside the rolled-back transaction); a source document in another
  project refused; member project/mark, token, and binding-name agreement enforced.
- Legacy rows remain readable and append-only. The M66G2 legacy-versus-scoped rule still
  refuses superseding a non-governing legacy decision; valid scoped supersession works;
  invalid scope/sequence, duplicate successor, unrelated prior, and cross-member/cross-project
  supersession are refused.
- **24 constraints, 5 indexes, 2 triggers**; the guard is `SECURITY DEFINER` with
  `search_path = pg_catalog, public`, reads `drawing_sets`, and does **not** read
  `drawings.project_id`. RLS enabled with 0 policies; `service_role` INSERT/SELECT only.
- Rerun: second apply exits 3 at `member_section_decisions_contract_version_check` already
  existing (`42710`), rolls back; 24 constraints / 5 indexes / 2 triggers / 0 rows remain.
  **Not idempotent.**
- Focused tests: M66F **34 passed**; J63E1/J63E2/M66 exact/M66 revision-bound **158 passed**,
  2 deselected.

### Remaining limitations and discrepancies
- PostgreSQL **17.11** validated vs live **17.6**; not version-matched.
- The disposable schema models only the relevant columns/constraints; unrelated upstream
  columns, defaults and RLS are not reproduced.
- The null `drawings.drawing_set_id` and null `drawing_sets.project_id` branches are
  defensive; live declares both NOT NULL. They are exercised by dropping constraints inside a
  transaction that rolls back.
- At this milestone the migration was unapplied. It was subsequently applied live on
  2026-10-21 after a fresh preflight and separate explicit authorization; see the
  live-application section.
- Historical PDFs, acceptance records and packages are not automatically invalidated;
  duplicate-mark selection remains human-governed. Engineering approval and fabrication
  readiness remain **FALSE**.

**Files changed in M66G3:** the M66F migration, `app/production_member_identities.py`,
`tests/test_real_world_m66f_section_decision_lifecycle.py`,
`tests/integration/m66g2_harness/01_prereq.sql`,
`tests/integration/m66g2_harness/02_guard_checks.sql`,
`tests/integration/m66g2_harness/README.md`, and this handoff. No other migration,
application, catalogue or deployed resource was changed.

## M48 — completed capability

Files added:
- `app/cad_engine/welded_connection.py`
- `app/drawing_generator/welded_connection_drawing.py`
- `tests/test_real_world_m48_welded_connection_geometry.py`

Test pins updated:
- `tests/test_production_acceptance.py`
- `tests/test_fabricator_acceptance.py`
- `tests/test_fabrication_package.py`

M48 provides a **synthetic, narrowly scoped** welded joint:
- Two axis-aligned rectangular plates forming a 90-degree T-joint.
- One continuous equal-leg 45-degree fillet weld.
- Explicit plate dimensions/placements, mating faces, web side, weld size and LEG/THROAT basis, run start/end, and reviewed provenance.
- CadQuery plate and weld solids with measured geometric validation.
- Generated drawing with weld callout and PDF content/geometry verification.
- 34 new M48 tests passed; M47+M48: 46 passed; reported M31–M48 geometry/drawing/regression batch: 458 passed. No full suite run.

**Not yet integrated:** there is no production review task/route that builds `WeldedJointSpecification` from actual review answers, and production automation still blocks WELDED at `7AA_CONNECTION_TYPE`. M48 does not establish general welded-connection support.

## M49 — completed capability

**Data path implemented (all synthetic; no A006 decision):**

```
review task PROVIDE_WELDED_JOINT / answer WELDED_JOINT_VALUE
  -> HumanResolution (task, answer, evidence)
  -> apply_human_resolution (shape/closed-vocabulary/server-owned/AI-provenance checks)
  -> build_resolved_supplement -> ConnectionReviewSupplement.welded_joint
  -> create_review_package (rebuilt package; report shows welded_joint HUMAN_SUPPLEMENTED;
     WELDED_JOINT_REQUIRED when absent, WELDED_JOINT_SEPARATE_PATH always)
  -> build_reviewed_connection_specification
  -> dispatch_reviewed_welded_connection(spec, supplement.welded_joint, reviewer,
     review_revision, evidence)
       - refuses non-WELDED, missing mapping, or member/plate mismatch
       - welded_joint_specification_from_mapping -> M48 validate_welded_joint_specification
       - build_welded_t_joint -> validated CadQuery plate/weld solids
       - generate_welded_connection_drawing_pdf + verify_welded_connection_drawing
  -> ReviewedWeldedDispatchOutcome (decision, geometry, drawing, verification,
     reviewer, revision, evidence, checks, statement)
```

Files added/changed for M49:
- `app/cad_engine/welded_connection.py` — dedicated dispatch, mapping -> typed spec, refusals, M49 outcome.
- `app/cad_engine/exception_resolution.py` — `TASK_PROVIDE_WELDED_JOINT`, `ANSWER_WELDED_JOINT_VALUE`, shape validation, supplement round-trip, captured-weld advisory.
- `app/cad_engine/connection_review_package.py` — `ConnectionReviewSupplement.welded_joint`, report entry/provenance, `WELDED_JOINT_REQUIRED` / `WELDED_JOINT_SEPARATE_PATH`.
- `app/cad_engine/review_contract.py`, `app/cad_engine/reconciliation_state.py`, `app/cad_engine/reviewer_workload_reduction.py`, `app/cad_engine/production_acceptance.py`, `app/production_review_wire.py`, `app/review_ui/session.py`, `app/review_ui/render.py` — task title/category, answer tracing, wire payload shape/notes, UI JSON mapping collection.
- `tests/test_real_world_m49_reviewed_welded_integration.py` — new 15-test end-to-end proof.
- `tests/test_production_acceptance.py`, `tests/test_real_world_reviewer_workload_reduction.py` — pins.
- Reused unchanged: `app/drawing_generator/welded_connection_drawing.py` (M48 PDF generation/verification), M48 geometry builder, M47 WELDED gate in `app/cad_engine/automation_pipeline.py`.

M49 test result: **15 passed**. M47+M48+M49+weld requirement batch: **147 passed**. Focused member-hole/assembly-membership/bolted batch: **431 passed**. Dispatch/drawing/acceptance batch: **252 passed, 3 pre-existing failures** (stale source-scan pins in `test_drawing_dispatch.py`, whose files predate M49). Review-workflow batch: **621 passed, 22 pre-existing failures** (stale task-list pins from the M47 `SELECT_CONNECTION_TYPE` insertion; the documented `PROVIDE_MEMBER_HOLES` classification gap; fixture drawing-ID drift). No full suite run. All 25 failures are outside the welded path and were present before M49; they must not be read as M49 regressions.

**Boundary:** the verified synthetic PDF is not engineering approval or fabrication readiness. Supported topology is exactly two axis-aligned rectangular plates, 90-degree T-joint, one continuous equal-leg 45-degree fillet on one web side, explicit run and LEG/THROAT basis. WELDED remains blocked from END_PLATE at `7AA_CONNECTION_TYPE`; the dedicated dispatch is a separate decision path. BOLTED and BOLTED_AND_WELDED are unchanged, and no welded geometry is inferred for the latter.

**Not yet wired:** no production automation route calls `dispatch_reviewed_welded_connection` yet; it is a callable, tested dispatch path. A real reviewed welded connection would still need that route wired, plus the unresolved human A006 decisions (membership, section identity, connection identity, location, attachments, weld side/extent).

## M50 — completed capability: production routing

`POST /production/review/{project_id}/connections/{package_id}/resolve`
-> `resolve_production_connection` / `_resolve` -> `resolve_project_connection`
-> M50 dedicated WELDED branch -> M49 `dispatch_reviewed_welded_connection`
-> M48 solids + PDF + verifier.

Files added/changed:
- `app/cad_engine/production_welded_dispatch.py` (new) — M50 preconditions, refusals, manifest re-expression.
- `app/cad_engine/project_workflow.py` — `reviewer=`; `ProjectConnectionRecord.welded_dispatch`; dedicated branch after the generic 7AE/7AF/7AG path; contradictory reviewed-type guard.
- `app/cad_engine/automation_pipeline.py` — public `assembly_membership_failure()` wrapper over the existing M45 validator.
- `app/production_review_resolution.py` — passes the authenticated `binding.identity.user_id`; exposes the welded result; does not upload it as a fabrication artifact.
- `app/cad_engine/production_acceptance.py` — names a welded refusal; a verified welded proof remains NOT_ACCEPTED because the 7Z decision is REVIEW.
- `tests/test_real_world_m50_production_welded_routing.py` (new, 18 tests); pins in `test_project_workflow.py` and the J47 route double.

M50 result: 18 focused tests; M47–M50 + workflow + route + acceptance batch: 384 passed. The generic `7AA_CONNECTION_TYPE` gate remains the recorded blocker, and no fabrication pointer is written.

## M51A/M52B — APPLIED and schema-verified: durable welded review evidence

**Status: migration APPLIED and schema-verified (M52B). Application-level persistence is NOT yet verified** — no evidence row has been written and no writer/reader RPC has been invoked. No application deployment was made.

Files added:
- `supabase/migrations/20261020000000_m51a_welded_review_evidence.sql` — append-only `public.welded_review_evidence`; atomic writer `record_connection_review_snapshot_with_welded_evidence(...)`; reader `read_welded_review_evidence(...)`; RLS/privileges; `notify pgrst`.
- `app/cad_engine/welded_review_evidence.py` — typed record, canonical spec mapping, build/validate/reconstruct.
- `app/engineering_data/welded_review_evidence_repository.py` — JSON transport for the writer/reader, with named-refusal translation.
- `tests/test_real_world_m51a_welded_review_evidence.py` — 18 focused tests (mock/static only).

Files changed:
- `app/cad_engine/welded_connection.py` — `WELDED_GEOMETRY_GENERATOR_VERSION`; outcome carries generator/verifier versions recorded at generation.
- `app/drawing_generator/welded_connection_drawing.py` — `WELDED_DRAWING_VERIFIER_VERSION`.
- `app/engineering_data/connection_review_repository.py` — optional `welded_evidence`; non-welded calls unchanged.
- `app/production_review_resolution.py` — builds the evidence from the verified M50 dispatch and passes it to the revision writer; refuses `RESOLUTION_REFUSED_WELDED_EVIDENCE` if it cannot be built.
- Directly conflicting pins updated in `test_real_world_j22_connection_review_persistence.py`, `test_real_world_j24a_revision_zero_producer.py`, `test_real_world_k2_atomic_first_review_instance.py`, `test_real_world_stage7w_instance_scoped_workflow.py`, the J47 route double and the M50 route test.

M51A result: **18 focused tests passed**; M47–M50 + workflow + route + acceptance batch: **345 passed**; J22 persistence: **85 passed, 3 skipped**. No live DB was contacted.

**Atomicity and access:** the writer calls the existing instance-aware snapshot writer, then inserts the evidence row inside the same function/transaction. The migration refuses to apply without that writer signature (`M51A_REFUSED_WRITER_SIGNATURE`), and the runtime function raises `WELDED_EVIDENCE_REFUSED_WRITER_SIGNATURE` if it is absent. Reviewer authority is checked against `projects.user_id`; EXECUTE is service_role-only; UPDATE/DELETE/TRUNCATE are revoked; the existing append-only trigger is reused. SQL cannot attest a bearer token — the authenticated route remains that boundary.

**M52A — live catalogue and security probe (2026-10-20).** Linked only after explicit user authorization, to the project ref that matches `.env.example` and the logged-in CLI account. Ran the documented read-only probe plus `pg_catalog` / `information_schema` SELECTs. **No data rows, review decisions, artifact bytes or credentials were read or printed; no writes were made.**

VERIFIED live:
- `record_connection_review_snapshot(uuid,integer,text,text,text,text,uuid)` exists: exactly 7 identity arguments, 1 default (`p_review_instance_id`), SECURITY INVOKER, owner `postgres`; its body validates a named instance, contains the K2 first-instance branch and takes the project advisory lock. **K2 is live**, despite its file header.
- `review_instance_id` is present on `connection_review_snapshots` and `connection_review_items`.
- Snapshot PK `(project_id, review_revision)`; item PK `(project_id, review_revision, review_package_id)`; item→snapshot FK present; `projects(id)` PK and `projects.user_id uuid NOT NULL`.
- Instance PK `id`; the required composite key is present as `connection_review_instances_id_project_key UNIQUE (id, project_id)`.
- `connection_review_append_only()` exists (plpgsql, SECURITY INVOKER, owner `postgres`); BEFORE UPDATE/DELETE triggers use it on snapshots and items.
- RLS is enabled on snapshots, items, instances and claims; there are **zero policies**. `service_role` has BYPASSRLS; `anon`/`authenticated` have no table grants on the review tables. `service_role` has INSERT/REFERENCES/SELECT/TRIGGER (no UPDATE/DELETE/TRUNCATE) on snapshots/items, and EXECUTE on the writer, citation writer and append-only function.
- The probe role is `postgres`, with CREATE on schema `public`.
- M51A is NOT applied: `welded_review_evidence`, the welded writer and the welded reader are all absent.

Migration history: `supabase_migrations.schema_migrations` is readable, but its latest entry is `20260917023812` and it does not record the later manual migrations (it says nothing about K2). It is **not a reliable applied-state record** for these files; live object state is authoritative. This does not conflict with M51A.

**Result: every M51A prerequisite is VERIFIED — none is NOT SATISFIED or UNCONFIRMED.** M51A is compatible as written; no local migration change is required. The new RPC always passes a non-null instance, so K2 takes its explicit-instance branch; non-welded callers are untouched.

**M52B — applied and schema-verified (2026-10-20).** Applied exactly `supabase/migrations/20261020000000_m51a_welded_review_evidence.sql` (local SHA-256 `5f212f81703846ede6184d81949bc9df9b3cc1434133296c09d43280f40fa517`) once via `supabase db query --linked -f`; no `db push`, no other migration and no migration-history edit.

Read-back confirmed:
- `public.welded_review_evidence` exists with all 16 intended columns and types.
- PK `(project_id, review_revision, review_package_id)`; all three FKs target the correct keys (`connection_review_items` full key, `connection_review_snapshots` composite key, `connection_review_instances (id, project_id)`).
- All SHA/size/page/topology/versions/JSON checks exist.
- `welded_review_evidence_append_only` is attached and invokes `connection_review_append_only()`.
- RLS is enabled, zero policies; `service_role` has INSERT/REFERENCES/SELECT/TRIGGER and **no UPDATE/DELETE/TRUNCATE**; `anon`/`authenticated` have no grants.
- Both RPCs exist with the intended signatures/returns, SECURITY INVOKER, owner `postgres`; EXECUTE is restricted to `postgres` and `service_role`.
- The existing snapshot writer is unchanged: same 7-arg signature, one default, K2 branch and advisory lock.
- `welded_review_evidence` contains **0 rows**; no writer or reader RPC was invoked.
- The REST OpenAPI exposes the new table and both RPCs.

Minor observation: `service_role` also holds `REFERENCES` and `TRIGGER` from Supabase default privileges, beyond the explicit INSERT/SELECT grant. It holds no row-modification privilege, and the append-only trigger remains in force; no repair was applied. If strict least privilege is wanted, a future migration can revoke those two.

**Not verified here:** atomic write/readback and reconstruction. The next step requires separate authorization for an isolated synthetic evidence write through the new RPC and a reconstruction read, followed by a separately authorised production read surface.

**M52C — synthetic live write/readback attempted; BLOCKED (2026-10-20).** A single explicit transaction created synthetic `auth.users`/profile/project/instance fixtures and called the real writer RPC. The transaction was never committed and aborted on the first writer call.

Exact live failure:
```
ERROR 42883: operator does not exist: json ? text
CONTEXT: PL/pgSQL function record_connection_review_snapshot_with_welded_evidence(...)
         line 66 at IF
QUERY: not (v_evidence ? v_key) or (v_evidence->>v_key) is null
```
`v_evidence` is `json`; PostgreSQL's `?` key-existence operator exists for `jsonb`, not `json`. The function therefore fails at its required-field loop **before delegating to the existing snapshot writer**. The migration compiled and its guards passed because PL/pgSQL does not resolve that operator until execution; M52B did not invoke the function, so this escaped.

Independent read-only post-checks using the exact synthetic IDs confirmed:
- synthetic auth user, profile, project, instance, snapshot, items and evidence row: **absent**;
- temporary failure function/trigger: **never created**;
- permanent evidence table, writer, reader, append-only trigger and security configuration: **present**;
- no fabrication pointer or acceptance row was touched.

What this establishes: the outer transaction abort left **no synthetic or permanent data**, and the CLI request terminated with the transaction rolled back. It does **not** establish the writer's internal atomicity: the observed failure was a pre-delegation refusal, not a failure after the delegated snapshot writer had written revision/items. The successful byte/hash readback, detailed reconstruction and injected evidence-insert failure were not reached.

Local focused regressions: **222 passed, 3 skipped**. They mock or statically inspect the RPC and therefore did not catch this SQL operator defect.

Proposed correction (NOT implemented or applied): a new migration that `create or replace`s `record_connection_review_snapshot_with_welded_evidence` using a valid `json` key check — `(v_evidence::jsonb ? v_key)` or `v_evidence->v_key is null` — leaving the signature, body logic and ACL otherwise unchanged. Add a regression check that the applied SQL does not use `json ? text`. Do not edit the already-applied M51A file. After a separately authorised corrective migration and readback, re-run the M52C synthetic transaction.

This is live database persistence testing only; it does not prove an authenticated human reviewer invoked the path. The application route remains the authentication boundary.

**M52D — correction applied and live synthetic round trip PASSED (2026-10-20).** New migration `supabase/migrations/20261020010000_m52d_fix_welded_evidence_json_key.sql` (SHA-256 `55d95ff7508227408271443f16a87555e487ed7c9213ded3d803f70a33978c19`) replaces only the writer body, changing `v_evidence ? v_key` to `v_evidence::jsonb ? v_key`. The applied M51A file was not edited. A static test `tests/test_real_world_m52d_welded_evidence_json_fix.py` pins the correction, the writer signature/essential logic and the M51A SHA.

Application note: the first attempt failed on a local missing semicolon after `$function$` (syntax error at `revoke`). The live function was verified unchanged; the new file was corrected locally, the static test passed, and the corrected file applied successfully. No other migration ran.

Live function after correction: 8 args, one default, SECURITY INVOKER, owner `postgres`, no `proconfig`, ACL `{postgres,service_role}`, EXECUTE only those two; corrected operator present and invalid operator absent; delegation and evidence insert present. Evidence table, 13 constraints, append-only trigger, RLS and the existing 7-arg snapshot writer are unchanged.

Live synthetic round trip, one transaction, fresh synthetic IDs:
- revision 0 baseline via the existing snapshot writer, then revision 1 via the real M51A writer;
- the real reader returned exact bytes (SHA `2229d605f88c79f9a65d3b86a21cc504e1a4c324e9ca5987438021c60e55b601`, 5,222 bytes, 1 page), project/instance/package/revision/reviewer, canonical spec, geometry, verification checks, topology `T_JOINT_90`, and both version identifiers — all compared and equal;
- the local M48 verifier passed, and the existing Python reconstruction accepted the same deterministic evidence/bytes/persisted answer before the transaction;
- a transactionally scoped evidence-insert trigger failed revision 2 after the delegated writer had written revision 2's snapshot/item. The rollback-safe subtransaction left **no** revision-2 snapshot, item or evidence; revision 1 remained present;
- explicit outer `ROLLBACK` executed. Independent post-checks: synthetic auth user/profile/project/instance/snapshot/items/evidence all absent; temporary failure function/trigger absent; permanent table/writer/reader/append-only trigger/RLS present; `welded_review_evidence` total rows **0**.

Limitations: this was a direct service-role database test, not an authenticated human-review route. No production evidence row was committed, so the Python reconstruction was not run against a committed live row; the live reader's exact field/byte comparison plus the local reconstruction is the evidence. The migration-history table remains stale for these manual migrations.

Next recommended milestone: **M53 — authenticated application-route integration and a production reconstruction read surface**, including a decision on durable evidence retention.

**M53 — authenticated, read-only welded-evidence route (2026-10-20).**

Files added:
- `app/production_welded_evidence.py` — the read composition: calls the M51A repository/reconstruction and maps its named refusals to HTTP statuses. It performs no authorization and writes nothing.
- `tests/test_real_world_m53_authenticated_welded_evidence.py` — 22 focused tests.

Files changed:
- `app/main.py` — `GET /production/review/{project_id}/connections/{package_id}/welded-evidence?review_revision=N`; calls `require_reviewer` + `_authorized_project` first, then the read composition. It imports no CAD vocabulary, preserving the J25/E2E boundary.
- `app/cad_engine/welded_review_evidence.py` — the `STORE_UNAVAILABLE` refusal code moved into the contract's vocabulary (the repository imports it).
- `app/engineering_data/welded_review_evidence_repository.py` — imports that code rather than defining a second copy.
- Directly conflicting route-inventory pins updated: `tests/test_real_world_j20_connection_review_persistence_gap.py`, `tests/test_real_world_j25_connection_review_surface.py` (new GET path + third vocabulary exception).

Authorization/integrity verified with isolated clients:
- 401 without a token; 401 with a foreign-signed token; 403 for a non-owner; 404 for an unknown project.
- The read is scoped to the authorized project + exact `review_revision` + `package_id`; wrong revision, wrong package and missing evidence are 404.
- Even the same owner requesting a different project gets no evidence (404); another owner's project is refused before any read (403).
- Tampered bytes → 409 `HASH_MISMATCH`; altered specification/joint type → 409 `SPEC_MISMATCH`.
- Refusal codes map precisely: missing/revision/connection → 404; consistency/verification/unsupported → 409; invalid identity → 422; store unavailable → 503. Unexpected failures return 503 without internal detail.
- The response preserves reviewer, instance, revision and package; it returns artifact SHA/size/pages, canonical specification, geometry, all verification checks, topology and both versions. It does not return bytes, hex, a local path or fabrication state.
- The route performs no claim/writer/pointer/upload: the doubles record no write and the source scan names none of those calls.

Tests: **M53 22 passed**; focused M47–M53 **248 passed, 3 skipped**. All M53 checks are mocked/isolated (test JWKS/auth helper + in-memory database doubles); no live DB was contacted and no evidence row was inserted. The M52D live service-role round trip remains the live SQL evidence, not the authenticated route.

Pre-existing, unrelated failures (not caused by M53): J20's exact migration-list pins (it predates M51A/M52D) and the E2E/J25 CAD-boundary/route-list pins that still omit the pre-existing `review_instance_coexistence` import and later routes. Only the directly conflicting new-route entries were updated.

Least privilege (review only, no live change): `service_role` holds `REFERENCES` and `TRIGGER` on `welded_review_evidence` from Supabase default privileges. The writer/reader path uses only INSERT/SELECT; `REFERENCES` is for creating FKs that reference the table and `TRIGGER` for creating triggers on it, neither of which the application does. A separately authorised migration could `revoke references, trigger on table public.welded_review_evidence from service_role`. No grant was altered.

Remaining limitations: the authenticated route's tests use the test token/JWKS helper and isolated store; they do not prove a live deployment. No production evidence row exists. The PDF bytes were verified but not served in M53; M54 adds that download surface. The migration-history table remains stale for these manual migrations.

**M54 — authenticated PDF download (2026-10-20).**

Files added/changed:
- `app/production_welded_evidence.py` — a shared `_reconstruct(...)` used by BOTH readers; `WeldedEvidenceArtifactOutcome`, `read_welded_review_evidence_artifact` and `welded_evidence_filename`. There is still ONE repository and ONE verification path.
- `app/main.py` — `GET /production/review/{project_id}/connections/{package_id}/welded-evidence/artifact?review_revision=N`, after the same `require_reviewer` + `_authorized_project` checks and the same reconstruction.
- `tests/test_real_world_m54_welded_evidence_pdf.py` — 17 focused tests.
- Directly conflicting route-inventory pins updated in `tests/test_real_world_j20_connection_review_persistence_gap.py` and `tests/test_real_world_j25_connection_review_surface.py` (fourth vocabulary exception).

Download guarantees verified with isolated clients:
- The response body is byte-for-byte the synthetic artifact's `artifact_bytes`; SHA/size are the reconstruction's verified values.
- `Content-Type: application/pdf`; `Content-Length`; `Content-Disposition: attachment; filename="welded-review-evidence-<safe-package>-rev<N>.pdf"`; `Cache-Control: private, no-store`; `X-Content-Type-Options: nosniff`.
- The filename sanitizer replaces every character outside `[A-Za-z0-9._-]`, strips edge dots/underscores and bounds the token, so a package id cannot inject a path, quote, newline or second filename.
- No token/foreign token → 401; non-owner → 403; unknown project → 404; another project's evidence → 403/404; wrong revision/package/missing → 404.
- Tampered bytes → 409 `HASH_MISMATCH` and no PDF bytes are returned; altered spec → 409 `SPEC_MISMATCH`.
- Neither route writes: the doubles record no claim/writer/pointer/upload, and the source scan names none of those calls. The metadata route still returns the same SHA/identity.
- No internal hex, storage path or service-role access appears in the response.

Tests: **M54 17 passed**; focused M47–M54 **265 passed, 3 skipped**. All M54 checks are mocked/isolated; no live DB, authenticated deployment or permanent evidence row was used. Pre-existing unrelated failures remain in J20's migration pins and the E2E/J25 CAD-boundary/route-list pins (the coexistence import and stale lists predate M53/M54).

Remaining prerequisites: an authenticated **live** route verification with a real synthetic project/token and a defined retention/cleanup policy; a separate least-privilege migration (`revoke references, trigger` from `service_role`); and a decision on whether served evidence bytes need durable retention beyond the review record. No permanent synthetic evidence exists.

**M55 — real drawing-set end-to-end benchmark, Selby C1136 Sheet 005 Rev A (2026-10-20).**

Selected set (not A006/Sarsfield): `SELBY-C1136` sheet `005` Rev `A`, page 5 of the 32-page `FABs.pdf`, source SHA-256 `ecc3481e6ee61a4809cef8266b362e76a42e15d252b9dfb601191154c55b145b`, FOR APPROVAL 10/10/18. Six members: `005`, `CL004`, `PL008`, `PL018`, `PL025`, `PL032`.

Expected deliverables (from the pinned source/inventory): two connection sheets (VIEW A-A `005/PL008/CL004`, VIEW B-B `005/PL018/PL032/PL025`), six single-part sheets, six source material-list rows, source notes, and the pinned source issue; OVERALL ELEVATION and SECTION C-C are source-reference views, not fabrication artifacts.

Actual software result:
- Both connections **AUTO / GENERATED / VERIFIED**; no blockers.
- `accept_production_job`: **ACCEPTED** (software acceptance on recorded stage evidence) with the three engineering limitations below.
- Package: **READY**, **8 artifacts** — 2 connection drawings (`STEELSPEC-001`, `STEELSPEC-002`) and 6 single-part sheets (`PL008`, `CL004`, `005`, `PL018`, `PL032`, `PL025`). Every packaged artifact’s recorded and recomputed SHA-256 match; all are VERIFIED.
- Completeness: **COMPLETE**, all requirements satisfied. `engineering_approved=False`, `fabrication_ready=False`.
- Inventory coverage: **18/18 requirements COVERED**, inventory state COMPLETE; overall coverage **UNVERIFIED** solely because of the source-issue conflict.
- Parity: 120 MATCH, **0 MISMATCH, 0 MISSING**, 10 UNVERIFIED, 1 NOT_APPLICABLE; automated text verdict PASS; visual and engineering review still required (by design).
- 7AS fabricator acceptance: **ACCEPTED** on the package’s 8 drawings (software/deliverable acceptance, not engineering approval).

Most consequential remaining blocker — a human source-issuance decision, not a software defect:
- Sheet 005 Rev A (FOR APPROVAL, PL008 `180X20FL` grade 300) and a separate Rev 2 (FOR CONSTRUCTION 08/11/18, PL041 `180X20FL` grade 350) both exist. There is no explicit supersession and no authorised decision. The engine correctly refuses to choose by revision/date and never substitutes PL041 for PL008.
- PL018 SECTION C-C representation remains UNVERIFIED (edge-on single circle; the 2×18 layout is dimensioned only in VIEW B-B).
- CL004 hole-face mapping, asymmetric 38|37 datum/end orientation, and CL004-to-PL008 attachment offset/orientation are not established (attachment NOT DIMENSIONED IN SOURCE).

No code change or workaround was made: the benchmark exposed **no demonstrated software defect**. Artifacts were generated only in temporary benchmark directories; no fabrication package was released.

Tests: **186 passed** across the four Selby Sheet 005 suites and the M14A/M15/M16/M17/M19/M21 coverage, source-issue, inventory, limitation and blocker regressions.

Next required decision: an authorised source-issuance decision for sheet 005 (which issue governs, or an explicit supersession), plus the PL018/CL004 engineering decisions. Re-run the benchmark against the governed issue; do not choose it by revision/date or manufacture a workaround.

After that, the outstanding production items remain: authenticated live-route verification, least-privilege cleanup, and a durable evidence-retention policy.

**M56 — Selby source-governance decision pack (2026-10-20).** No decision was made; no code was changed.

| Decision | Competing evidence / known facts | Consequence | Recording route |
|---|---|---|---|
| Which sheet 005 issue governs (or explicit supersession) | Rev A: `FABs.pdf` p5, SHA `ecc3481e…b145b`, FOR APPROVAL 10/10/18, `PL008 180X20FL` grade 300. Rev 2: `FABs 20181108.pdf` p5, SHA `c7527b50…b96f4`, FOR CONSTRUCTION 08/11/18, `PL041 180X20FL` grade 350. Both identities complete; neither supersedes the other. | Coverage stays UNVERIFIED; PL008/PL041 is never substituted; the package cannot be declared source-current. | **No authorised route.** `SourceIssueRegister` is read-only; `project_documents.supersedes_document_id` has no writer/route; L19 selected-drawing chooses a reading, not source-issue applicability. |
| PL018 SECTION C-C representation | SECTION C-C draws PL018 edge-on with a single circle and undimensioned bolt heads; VIEW B-B dimensions 2×18 (96|140|62 along 298; 31|129 across 160). The section representation is not a reviewed decision. | Section view remains a source-reference illustration, not a verified fabrication drawing; package completeness is unaffected (non-blocking). | **No structured route.** Plate-hole tasks record values, not section presentation; an acknowledgement note is not a decision. |
| CL004 hole-face mapping + datum/end | CL004 is `90X10EA`, 165 mm. Detail shows 2×Ø18 on a 165×90 leg face, chains 38|90|37 and 45|45, hole line on leg centreline. It does not state which outer leg/face, or which end is the datum for the asymmetric 38|37 chain. | No separate hole-bearing CL004 part detail; A-A carries the source evidence and marks the attachment UNVERIFIED. | **Available** via the opt-in `PROVIDE_MEMBER_HOLES` / `ANSWER_MEMBER_HOLE_GROUP_VALUE` task and `MemberHoleGroup` (face `OUTER_HORIZONTAL`/`OUTER_VERTICAL`, datum `START`/`END`, explicit centres, source citation, human provenance), if the workflow requests it for CL004. |
| CL004-to-PL008 attachment offset/orientation | Source explicitly states the attachment is NOT DIMENSIONED. The A-A sheet carries the 2×18 and 38|90|37 evidence and marks the attachment UNVERIFIED. | Cannot model or verify the attachment; any offset would require engineering authority/source dimensions, not inference. | **No structured route.** `SELECT_ATTACHMENT`/`ATTACHMENTS_VALUE` records member/surface, not offset/orientation. |

**Genuine software gap identified:** source-issue applicability/supersession cannot be recorded. The precise missing capability is an append-only source-issue decision record (project, document, drawing, revision, decision kind, reviewer, evidence, timestamp) bound to the existing source set, plus an authorised route and reader consumed by `ProjectSourceSet`/`evaluate_package_coverage`. This requires a schema/migration and a live write route; it was **not** implemented in M56 and needs separate authorisation. Do not invent a substitute value or pick Rev A/Rev 2 by revision/date.

No code/test files changed in M56; the focused Selby/coverage regression batch remains **186 passed**. Human prerequisites: a qualified source/document authority for the governing issue; a structural engineer/detailer for the PL018 representation and CL004 face/datum and attachment decisions. Engineering approval and fabrication readiness remain **FALSE**.

**M57 — auditable source-issue applicability/supersession (local implementation; migration NOT applied).**

Contract (`app/cad_engine/source_issue_decisions.py`):
- `GOVERNING_ISSUE`, `SUPERSEDES`, `UNRESOLVED`.
- `issue_identities`: the exact source issues under evaluation (lowercase SHA-256 + drawing + revision). Governing/superseded refs must be among them; a supersession must be directionally distinct; UNRESOLVED names neither.
- `rationale`, `evidence`, reviewer, `authority_basis=PROJECT_OWNER`, and `review_revision` are required. The server controls project/reviewer/revision/basis; the body cannot name them.
- `resolve_with_decisions` applies at most one exact-scope decision. No decision → existing register behaviour; stale revision, changed hash, other project, out-of-scope issue, multiple/contradictory decisions, and UNRESOLVED all fail closed. `ProjectSourceSet.resolve_issue_with_decisions` exposes the same resolver at the source-set level.

Persistence (prepared, NOT applied):
- `supabase/migrations/20261021000000_m57_source_issue_decisions.sql`.
- Append-only `source_issue_decisions`; unique `(project_id, drawing_number, review_revision)`; document FKs; SHA/revision/issue-identities/outcome checks; RLS with zero policies; service_role INSERT/SELECT only; append-only trigger.
- `app/engineering_data/source_issue_decision_repository.py` inserts/reads one decision at a time and names duplicate/append-only/document/store-unavailable refusals.

Authenticated route:
- `POST /production/review/{project_id}/source-issues` in `app/main.py`.
- Uses `require_reviewer` + `_authorized_project`; claim + expected-revision checks; verifies the named documents belong to the project and their SHA/revision match; rejects an unowned/ambiguous prior decision. It records no engineering choice itself.
- The current authorization model admits only the project owner; there is no separate source/document-authority role. A future role capability would need explicit design; none was invented.

Coverage:
- `evaluate_package_coverage(..., source_issue_decisions=..., source_set_revision=...)` consumes a valid decision. The decision sets source-issue/identity/applicability CURRENT only when exact-scope; it never overrides independent limitations/unresolved items, so coverage cannot become VERIFIED merely because a record exists. With no decisions, Selby M55 remains UNVERIFIED as before.
- `evaluate_project_coverage` (project-level) is not yet decision-aware; package coverage and the source-set method are.

Tests: **M57 26 passed**; combined source-issue/coverage/Selby/M53–M54 batch **251 passed**.

Live status: the new migration is **AUTHORED, NOT APPLIED**. The live database still has no `source_issue_decisions` table; no live write, decision or privilege change was made. No real Selby decision was recorded, and Rev A/Rev 2 remain unresolved.

Exact next approval: authorise applying the M57 migration alone (never `db push`), read back the table/constraints/trigger/RLS/grants, then run an isolated authenticated writer/readback test before any real source-issue decision is recorded. Engineering approval and fabrication readiness remain **FALSE**.

**M58 — complete source-issue-decision integration (local; migration still NOT applied).**

Project-level coverage:
- `evaluate_project_coverage(source_set, inventory, evidence=None, *, source_issue_decisions=(), source_set_revision=None)`.
- Per scope it calls the SAME `resolve_inventory_source_issue` helper that `evaluate_package_coverage` uses (one resolver, no second implementation). The project-level source-set conflict check uses `ProjectSourceSet.resolve_issue_with_decisions`.
- A valid decision sets the scope's source-issue/identity/applicability status CURRENT and clears only the source-issue conflict limitation. It does not clear other limitations, unresolved items, missing package requirements, unconfirmed documents, page ambiguities or identity mismatches.
- `ScopeCoverageSummary.source_issue_decision_applied` and `ProjectCoverageResult.source_issue_decision_applied_scopes` record where a valid decision was applied.
- No decisions supplied → result is identical to the previous behaviour (pinned by a test comparing the serialized result with and without the empty keyword arguments).
- Fail-closed cases pinned: UNRESOLVED, stale revision, contradictory decisions, changed source hash, out-of-scope issue identity, other project. All remain UNVERIFIED.
- Selby's real independent limitations still block even with a valid decision; a clean synthetic inventory with only the source-issue limitation can reach COVERED, proving the decision is what changed the source condition.

Authority:
- `app/production_source_issue_decisions.py::record_source_issue_decision` now checks the governance prerequisite immediately after strict body parsing and before any store/claim read or write. Default `SOURCE_ISSUE_AUTHORITY_ESTABLISHED=False` → `SOURCE_ISSUE_DECISION_REFUSED_AUTHORITY` (HTTP 403 in `app/main.py`).
- `authority_established` is an explicit test seam only; no request field can reach it. No role, credential or reviewer identity was invented.
- Supported basis remains `PROJECT_OWNER`: it proves the authenticated reviewer owns the project, not that they are a qualified source/document authority. The application cannot distinguish the two because no such role exists. This is the precise governance gap; real decisions stay blocked until it is closed.

Tests: **M58 18 passed** (`tests/test_real_world_m58_source_issue_integration.py`); combined focused batch **248 passed** (M57, M58, M14A package coverage, M15 source issue, M16 project coverage/inventory/source-set/blockers/fabricator acceptance, M17A/17B limitation propagation, M19 coverage gate, M21 blocker propagation, Selby 005 complete/completeness/parity/relationships). No full suite; no live DB; no migration applied.

Not changed: M57 migration, PL018/CL004 decisions, Rev A/Rev 2 applicability, A006/Sarsfield evidence, engineering approval and fabrication readiness (**FALSE**).

**M59 — explicit reviewed attachment placement and orientation (local; synthetic tests only).**

The exact gap (before M59): the reviewed connection could name a member and a START/END surface, and could place the connection plate in project space, but nothing recorded the per-member OFFSET from that member's attachment surface to the connection plate's origin, or the connection reference frame's orientation as a reviewed statement. The Selby CL004-to-PL008 attachment is explicitly NOT DIMENSIONED in source; no value was or is inferred.

Files added:
- `app/cad_engine/attachment_placement.py` — the PURE record: `AttachmentPlacement`, `ATTACHMENT_PLACEMENT_VALUE` shape/unit/frame/member validation, the pre-geometry problems, and the answer-to-current-frame binder. No CAD import, so the gate, exception contract and re-run can consume it.
- `app/cad_engine/attachment_placement_geometry.py` — the CAD-side check against the actual placed member face and built plate.
- `tests/test_real_world_m59_attachment_placement.py` — 36 synthetic tests.

Record and conventions (one per connected member):
- `member_mark`; `surface_reference` START|END (existing 7M vocabulary); `plate_face_reference` LO|HI (the connection plate's own `<Z`/`>Z` interface face).
- `frame_id` — the project's ONE declared coordinate frame (J63E6), never free text.
- `offset_mm [x,y,z]` — millimetres, in project-frame axes, measured FROM the resolved member attachment face's **area centroid** (`Face.Center()`) TO the connection plate's **local origin** (the point `ConnectionLocation` translates).
- `rotation_deg [rx,ry,rz]` — degrees, the existing `cq.Location(x,y,z,rx,ry,rz)` right-handed convention (rotation about the reference origin before translation), and it must equal the reviewed `ConnectionLocation` rotation.
- `source_citation` (and optional source page/document SHA-256). `provenance` is `HUMAN_SUPPLEMENTED`, assigned by the workflow; the client cannot choose it and there is no AI path.
- A `HumanResolution`'s own `evidence` text is required. The original extraction is untouched; the answer stays separately on the task resolution.

Integration:
- `ConnectionReviewSupplement.attachment_placements`; `ReviewedConnectionSpecification.attachment_placements` with a human-provenance rule; `build_resolved_supplement` writes the answer to the existing supplement.
- Task `SELECT_ATTACHMENT_PLACEMENT` / answer `ATTACHMENT_PLACEMENT_VALUE`; offered when the package's `attachment_placement_required` state is set. M60 makes that state durable in the task list and keeps the task present after resolution (see below).
- New blocker `AUTOMATION_BLOCKER_ATTACHMENT_PLACEMENT` (separate from the member/surface `AUTOMATION_BLOCKER_ATTACHMENT`). The gate blocks a required-but-missing/incomplete/malformed placement before any geometry.
- Pipeline: `ATTACHMENT_PLACEMENT_INVALID` at the existing `7N_ATTACHMENT` stage. Presence/member/frame/rotation are checked BEFORE member geometry; the face-centroid/offset and explicit plate-face/normal checks run after assembly and before the pipeline reports success, so no drawing is generated from a contradictory placement.
- Rerun preserves `attachment_placement_required` in the rebuilt package; the paired re-obtain uses that same package, so sites C and D decide identically.

Precise limitations (reported, not worked around):
- The anchor is the kernel's face area centroid and the target is the plate local origin. This is a documented anchor definition, not a new transform convention; the rotation convention is the existing `cq.Location` one.
- The explicit `plate_face_reference` normal check inherits the existing 7Q scope: nonzero `rotation_x`/`rotation_y` is not validated by that layer, so such a placement is recorded but the geometry gate blocks rather than mis-measuring it.
- M60 closes the persistence gap: the requirement is recovered from the recorded `SELECT_ATTACHMENT_PLACEMENT` task in the J22 history, not from the caller's transient flag. A task that is resolved (valid placement) remains in the task list, so the requirement cannot become optional merely because no blocker remains.
- No real CL004-to-PL008 offset/orientation, A006/Sarsfield decision, source-issue decision or engineering approval was made.

Tests: **M59 36 passed**; focused attachment/connection-review/geometry/membership/Selby batches **686 + 274 + 555 + 143 passed** (overlapping). Pre-existing unrelated pins still fail (Arkles task/provenance pins, `PROVIDE_MEMBER_HOLES` workload gap, stale 001/005/AUTO pins, and the review-UI batch-order issue); none names a field M59 changed. No full suite; no live DB; no migration; no commit/push.

**M60 — durable attachment-placement requirement (local; synthetic tests only).**

Root cause:
- `attachment_placement_required` existed only on the in-memory `ConnectionReviewPackage`. The `SELECT_ATTACHMENT_PLACEMENT` task was generated only while the gate reported `AUTOMATION_BLOCKER_ATTACHMENT_PLACEMENT`, so a valid placement cleared the blocker and the task disappeared. A fresh reconstruction had no record that placement was ever mandatory and the caller's original flag was gone. The M59 handoff recorded this exact gap.

Persistence approach — the EXISTING append-only J22 task list, no schema migration:
- `_attachment_placement_task(candidate)` builds ONE placement task for a required connection. It is OPEN with `AUTOMATION_BLOCKER_ATTACHMENT_PLACEMENT` when the placement is missing/incomplete, and RESOLVED (its `HumanResolution.answer` is the reviewed placements, its evidence the placements' source citations) when a valid placement is already recorded.
- `_review_tasks` appends it for REVIEW; `build_exception_resolution_package` appends it for CONFIRM/AUTO if not already present. The task therefore survives the blocker clearing, stays in every subsequent snapshot (the exception package carries the resolved task), and is serialized by the existing `tasks` JSON column.
- `attachment_placement_required_package_ids(snapshots)` reads the recorded history (a UNION across revisions) and returns every package with a placement task. It REFUSES (`RESUMPTION_ATTACHMENT_PLACEMENT_CONTRADICTORY`) a task with the wrong answer type, a malformed resolution, an empty resolved answer or no usable package id. It accepts both the in-memory `TUPLE_TAG` encoding and the decoded row form.
- `resume_project_workflow` derives those ids and reconstructs a SECOND time with them, so a caller who omits the original flag cannot downgrade the requirement. `reconstruct_project_workflow` / `intake_for_accumulated` / `intake_page_extractions` / `create_project_connection_collection` carry the ids to the package flag. An id the reconstruction does not have is refused as `RECONSTRUCTION_ATTACHMENT_PLACEMENT_REQUIREMENT_UNKNOWN`.
- Fresh reconstruction therefore regenerates the OPEN placement task when no placement is recorded, and the replay applies the recorded RESOLVED answer when one is. The rerun and paired re-obtain use the same rebuilt package and revalidate the placement against the CURRENT members, declared frame, `ConnectionLocation` and built geometry. A stale offset or wrong member/frame/plate-face still blocks; an attachment record's mere existence proves nothing.
- `open_task_count`/summary now count OPEN tasks, so a synthetic resolved placement task is a record, not "work needing attention".

Files changed:
- `app/cad_engine/exception_resolution.py` — placement task always present for required connections, resolved answer, OPEN-task counts.
- `app/cad_engine/project_extraction_intake.py`, `app/cad_engine/incremental_continuation.py`, `app/cad_engine/project_connection_review.py` — carry the recovered ids into the collection.
- `app/production_review/project_workflow_reconstruction.py` — accept the ids; named refusal for an unknown package.
- `app/production_review/project_workflow_resumption.py` — derive the requirement from snapshots; second reconstruction; contradictory-state refusal.
- `tests/test_real_world_m60_durable_attachment_requirement.py` — 11 synthetic tests.
- `tests/test_real_world_j46_project_workflow_resumption.py` — import pin updated for the two new exception constants and `TUPLE_TAG`.

Tests: **M60 11 passed**; M59 36 passed; focused M59/M60/core batch 200 passed; J46/J22 batch 189 passed with one pre-existing consumer-pin failure. Pre-existing unrelated failures remain: J46's `CONNECTION_TYPE_VALUE` ledger answer gap, J22's `production_source_issue_decisions.py` consumer pin, K0/J77 fakes not accepting `review_instance_id`, J77's `record_project_review` signature pin, J47's route-list pin, the E2E `MEMBER_HOLE_GROUP_VALUE` payload gap, the workload `PROVIDE_MEMBER_HOLES` gap and stale 001/005/AUTO pins, and the review-UI batch-order issue. None names a field M60 changed.

Remaining limitations / migration prerequisite:
- NO migration is required or authored for M60; the requirement is carried by the existing `connection_review_items.tasks` JSON. The M57 migration remains unapplied.
- The durable guarantee covers placements recorded through the review task (the production path). A caller that pre-supplies a valid placement in the initial supplement of an AUTO/CONFIRM connection gets a synthetic resolved task so the requirement is still recorded; replay depends on the existing positional task-id contract, and a reconstruction that cannot match it refuses rather than downgrading.
- The derivation is deliberately conservative: a placement task present in ANY recorded revision makes the package required. There is no "clear requirement" path, and none was invented.
- No real CL004-to-PL008 offset/orientation, PL018, Rev A/Rev 2, A006 or Sarsfield decision was made. Engineering approval and fabrication readiness remain **FALSE**. No live DB write, migration, privilege change, deployment, commit, push, reset or discard.

**M61 — reviewed attachment placement governs the generated CAD geometry (local; synthetic tests only).**

Actual data path (trace):
- `ATTACHMENT_PLACEMENT_VALUE` -> `ConnectionReviewSupplement.attachment_placements` -> `ReviewedConnectionSpecification.attachment_placements`.
- `evaluate_reviewed_connection_for_automation`: the placement shape/coverage/frame/rotation are checked before member geometry; the member rows are placed; the pipeline then derives the ONE connection transform from every placement and the ACTUAL resolved face centroid; that transform positions the plate in the assembly used by dispatch and verification.
- Persisted J22 task -> fresh reconstruction -> replay -> rerun/paired re-obtain carries the same requirement and placement (M60).

The gap M61 fixed:
- Before M61 the placement was only compared with a separately supplied `ConnectionLocation`; the plate was positioned by that location, so the placement did not govern the transform. The pipeline now computes `translation = face_centroid + offset_mm` and `rotation = placement.rotation_deg` for every placement, requires every member to derive the SAME translation/rotation (existing 1.0 mm / 1e-6° tolerances), and builds the plate at that derived `ConnectionLocation`.
- A supplied reviewed `ConnectionLocation` is a corroborating answer: it must agree with the derived transform within tolerance; it is never used to overrule the placement, and a disagreement blocks. A missing placement blocks. A missing reviewed location with placements present defers the location adapter and uses the derived transform; the review gate still requires a location value (see the remaining gap).
- New `DerivedConnectionTransform` / `derive_connection_transform_from_placements()` in `app/cad_engine/attachment_placement_geometry.py`; the pipeline uses it in `app/cad_engine/automation_pipeline.py`.

Measured results (synthetic fixture):
- The built plate's bounding box starts at the placement-derived transform (fixture: x=0, y=0, z=3994).
- Moving both reviewed offsets by a small delta AND the corroborating location by the same delta moves the built plate by that delta and still reaches AUTO.
- Moving an offset without the other member agreeing blocks with “ONE connection transform”; moving it without the corroborating location agreeing blocks with “disagrees with the reviewed ConnectionLocation”; a mismatched member rotation blocks.
- A valid placement resolves through the workflow to AUTO, dispatches `GENERATED`, verifies `VERIFIED`, and the generated file exists. Rerun and paired re-obtain agree.
- No AI-extracted provenance is accepted as a reviewed placement; the fixture contains no real CL004 value.

Files changed:
- `app/cad_engine/attachment_placement_geometry.py` — `DerivedConnectionTransform` and the cross-member derivation.
- `app/cad_engine/automation_pipeline.py` — defer the location adapter when placements can derive the transform; use the derived transform for the plate; require the reviewed location to agree.
- `tests/test_real_world_m61_end_to_end_attachment_geometry.py` — 10 synthetic tests.

Tests: **M61 11 passed**; M59+M60 47 passed; M59/M60/M61 core batch 211 passed; drawing/geometry/membership/Selby batch 325 passed. No full suite.

Remaining limitations / blockers:
- **Placement-only review is now reachable (M62).** The review report emits a derived-location entry with `DERIVED_FROM_ATTACHMENT_PLACEMENTS` provenance, the location is not treated as missing, and the gate accepts the derivation contract. `ConnectionLocation` remains a required provenance field, satisfied by the derived label; an independently supplied location is optional corroboration.
- **The PDF verifier does not independently re-measure the member-face-to-plate offset.** It verifies the artifact against the genuine assembly/manifest (identity, plate dimensions, holes, members, geometry fields). The offset relationship is established by the pipeline derivation and 7P/7Q checks, not by an independent measurement in the PDF. The drawing is not claimed to prove the offset.
- The derivation uses the existing 1.0 mm alignment tolerance; a corroborating location within that tolerance is accepted while the derived placement governs the actual plate origin.
- No real CL004-to-PL008 offset/orientation, PL018, Rev A/Rev 2, A006 or Sarsfield decision was made. Engineering approval and fabrication readiness remain **FALSE**. No live DB write, migration, privilege change, deployment, commit, push, reset or discard.

**M62 — placement-derived connection location (local; synthetic tests only).**

Exact blocker (trace):
- `_resolve` saw no supplied `location`, marked the field MISSING, and the gate added `AUTOMATION_BLOCKER_LOCATION`. `check_reviewed_connection_specification_completeness` called the location adapter with an empty record and failed; `build_exception_resolution_package` offered `PROVIDE_LOCATION`. The M61 pipeline could derive the transform but the gate never reached it.

Derivation and provenance contract:
- New provenance label `DERIVED_FROM_ATTACHMENT_PLACEMENTS` (in `attachment_placement.py`, re-exported by the specification vocabulary). It is human-owned but deliberately distinct from `HUMAN_SUPPLEMENTED`: the reviewer supplied the placements, not an independent location answer.
- `ConnectionReviewPackage._resolve` computes `location_derived` only when `attachment_placement_required` is True, `supplement.location is None`, and placements are present. It replaces the report's MISSING location entry with a derived entry (`current_value` names `ATTACHMENT_PLACEMENTS` and the frame; provenance is the derived label; category is human-supplied; `needs_supplementation=False`) and keeps `values["location"]` absent. The specification carries `location=None`, `location_derived_from_attachment_placements=True`, `attachment_placement_required=True`, and the exact placement mappings.
- `_review_authority_error` accepts the derived label ONLY for `location`, only when the derivation flag, the explicit requirement, the placements and the absence of an independent location all agree. It refuses the derived label on a placement or any other field, and refuses a location that is both supplied and labelled derived.
- `check_reviewed_connection_specification_completeness` skips the location adapter for a derived location and returns complete with `connection_location=None`; it never fabricates x/y/z. The pipeline derives the numeric transform from the actual placed faces (M61) and records `AutomationPipelineResult.derived_connection_transform` (translation, rotation, common frame, source placements, derived provenance).
- Task generation: when placement is required, `PROVIDE_LOCATION` is suppressed and the placement task carries `AUTOMATION_BLOCKER_LOCATION` as well as the placement blocker, so the blocker remains mapped to a task and the `remaining` guard is satisfied. A stale OPEN location task is not left behind.
- `connection_views`/review UI display the derived label as “Derived from reviewed attachment placements,” never “Human supplied.” Human-provenance sets in `reconciliation_state` and `production_acceptance` include the derived label as human-owned.

Measured/verified (synthetic):
- Complete placements with `location=None` produce a complete specification, no location blocker, and AUTO through the pipeline; the plate transform is the M61 derivation.
- Multiple placements must agree; a missing placement, unknown member, mixed frame, incomplete citation or contradictory supplied location blocks.
- The derived provenance survives the snapshot, rerun and paired re-obtain; `attachment_placement_required_package_ids` still recovers the requirement.
- An independently located connection is unchanged (HUMAN_SUPPLEMENTED, M61 corroboration).
- The synthetic CL004-style fixture contains no real CL004 values; a missing real dimension remains blocked.

Files changed:
- `app/cad_engine/attachment_placement.py` — derived provenance constant; cross-placement rotation check.
- `app/cad_engine/attachment_placement_geometry.py` — `DerivedConnectionTransform` carries frame/source placements/provenance.
- `app/cad_engine/reviewed_connection_specification.py` — derived label, flags, authority contract, completeness deferral.
- `app/cad_engine/connection_review_package.py` — derived location report entry and spec flags.
- `app/cad_engine/automation_pipeline.py` — records the derived transform.
- `app/cad_engine/exception_resolution.py` — suppress `PROVIDE_LOCATION` when placement is required; placement task carries the location blocker.
- `app/cad_engine/review_contract.py`, `review_view_model.py`, `reconciliation_state.py`, `production_acceptance.py` — derived label display/human-owned sets.
- Tests: `tests/test_real_world_m62_placement_derived_connection_location.py` (10); provenance pins updated in `test_review_contract.py`, `test_reviewed_connection_specification.py`, `test_real_world_j68_reconciliation_state_model.py`.

Tests: **M62 10 passed**; M59–M62 core batch **221 passed**; focused location/reconstruction/drawing/member-hole/membership/Selby batch **826 passed** (excluding only the known pre-existing files; see below). No full suite.

Remaining limitations:
- The derived location is recomputed from the CURRENT member geometry on every pipeline run; a changed member placement can make a previously consistent placement block (correct fail-closed behavior), and the recorded derived transform is not persisted as a numeric value — it is recomputed and its provenance/source placements are recorded.
- The PDF verifier still does not independently measure the member-face-to-plate offset from PDF coordinates. M63 adds an annotation check that also re-derives the transform from the assembly's placed faces; the drawing is not claimed to prove the offset by pixel measurement.
- `DERIVED_FROM_ATTACHMENT_PLACEMENTS` is a new provenance label in the review vocabulary; it is human-owned but is not `HUMAN_SUPPLEMENTED`, and no consumer may flatten it into that label.
- Pre-existing unrelated pins remain (3 Arkles review-contract task/provenance pins, J22 consumer pin, J46 `CONNECTION_TYPE_VALUE` ledger gap, J68 field-vocabulary drift for `connection_type`/`material`, K0/J77 fake `review_instance_id`, J77 signature pin, J47 route pin, E2E payload gap, workload gaps, review-UI batch-order). None is a M62 regression.
- No real CL004-to-PL008 offset/orientation, PL018, Rev A/Rev 2, A006 or Sarsfield decision was made. Engineering approval and fabrication readiness remain **FALSE**. No live DB write, migration, privilege change, deployment, commit, push, reset or discard.

**M63 — attachment-placement drawing representation and verification (local; synthetic tests only).**

Demonstrated gap:
- The connection sheet printed the aggregate `CONNECTION LOCATION` and each member's ATTACH START/END surface, but not the per-member reviewed offset, plate-face reference (LO/HI), rotation or coordinate frame. Those facts were only in the assembly/pipeline metadata. The verifier's `GEOMETRY_FIELDS_VERIFIABLE` covered connection/member/hole fields, not the placement annotation.

Drawing fix:
- The pipeline now carries `attachment_placements` and `derived_connection_transform` on `ReviewedTwoMemberConnectionAssembly` / `ReviewedMultiMemberConnectionAssembly` (both default empty/None, so pre-M63 assemblies and drawings are unchanged).
- Each explicit placement adds one title-block row:
  `ATTACH PLACEMENT — <mark>`
  `FROM <SURFACE> FACE CENTROID TO CONNECTION ORIGIN  OFFSET X … Y … Z … mm  ROT rx/ry/rz°  FRAME <id>`.
  The values are the reviewed placement records / M61-derived transform, printed verbatim. The datum and frame are part of the value, so the offset cannot be mistaken for a plate dimension, a member length or a different frame.
- Row counts were extended in both title blocks and in the material-list/title-block layout calculations. An assembly with no explicit placement adds zero rows and remains byte-equivalent in layout to the previous sheet.

Verification fix:
- New `CHECK_ATTACHMENT_PLACEMENT_VERIFIABLE`: requires the exact label/value fragments for every explicit placement, then re-derives the transform from the ACTUAL placed member faces and compares it to the assembly's own `derived_connection_transform` / `location` within the existing tolerances.
- Missing or altered text fails; text that matches but whose placement records do not re-derive the assembly transform fails (“matching text is not accepted as proof of the feature”). A no-placement assembly reports the check as not required and still verifies; single-part/unknown artifacts exclude the connection-only check.
- The check is added to `VERIFICATION_CHECK_CODES`; the existing verifier’s import-purity pin was extended with the placement modules.

Files changed:
- `app/cad_engine/reviewed_connection_assembly.py`, `app/cad_engine/multi_member_connection.py` — carry the placement records/derived transform.
- `app/cad_engine/automation_pipeline.py` — attaches them to the assembly used for dispatch/drawing.
- `app/drawing_generator/pdf_builder.py` — title-block placement rows and layout row counts.
- `app/cad_engine/drawing_output_verification.py` — new annotation/geometry-tie check; additional artifacts exclude it.
- `tests/test_drawing_output_verification.py` — import pin updated.
- `tests/test_real_world_m63_attachment_placement_drawing.py` — 9 synthetic tests.

Tests: **M63 9 passed**; M59–M63 core batch **616 passed**; drawing/geometry/membership/Selby batch **256 passed**; verifier/M35/EA batch **40 passed** (overlapping). No full suite.

Remaining limitations:
- The placement is represented as an explicit title-block annotation, not as a dimension chain in the elevation. The offset is a 3D vector from the member face centroid to the plate origin; its X component is out of the elevation plane, so a single 2D chain would be misleading. The text states the full vector, datum and frame.
- The verifier checks the annotation text and re-derives the transform from the placed solids; it does NOT measure the annotation’s pixel coordinates or independently recover the offset from PDF geometry. The check proves correspondence to the assembly, not engineering approval.
- Pre-existing unrelated pins remain as listed for M62; none is a M63 regression.
- No real CL004-to-PL008 offset/orientation, PL018, Rev A/Rev 2, A006 or Sarsfield decision was made. Engineering approval and fabrication readiness remain **FALSE**. No live DB write, migration, privilege change, deployment, commit, push, reset or discard.

**M64 — welded SHS-to-PFC tee topology (local; synthetic tests only).**

Selection and source evidence:
- The real Sarsfield GA capture has two connections with captured descriptor **"SHS to PFC"**: `connects_members` 023/041 (grid E-F) and 043 (grid F-G), confidence 60. The capture supplies no member sections, weld size/side/run or placement. It names the topology only.
- Existing support: END_PLATE (bolted) and the M48 two-plate welded T-joint; bolted-and-welded enters END_PLATE. Holding-down bolts (11 GA records) require concrete/foundation/anchor data that does not exist; cleat/flitch/strap/joist-hanger records lack the required member/plate dimensions. SHS-to-PFC is the high-value steel-to-steel topology with direct source evidence and a complete explicit input contract.
- This is not A006's unresolved welded joint and no A006/Sarsfield/Selby decision is made.

Typed contract (`app/cad_engine/welded_shs_pfc_spec.py`, PURE):
- `shs_member_mark`, `pfc_member_mark` (distinct); one must be SHS, one PFC (validated from the placed member geometry, never inferred).
- `weld_root_start_mm` / `weld_root_end_mm`: explicit project-frame root line; positive run.
- `shs_leg_direction` / `pfc_leg_direction`: explicit unit vectors from the root along each mating face; both ⊥ the run and ⊥ each other (90° corner).
- `weld_type=FILLET`, `fillet_angle_deg=45`, `weld_size_mm`, `size_basis=LEG|THROAT`.
- `provenance`: every required field HUMAN_REVIEWED or HUMAN_SUPPLEMENTED; AI_EXTRACTED/unknown/unattributed refused. Approved review status required.
- The actual member sections/placements come from the existing member context (`member_rows`, `member_placements`, `section_matcher`). Missing members/placements/sections are refused.

Geometry (`app/cad_engine/welded_shs_pfc.py`):
- Builds the ACTUAL placed SHS/PFC section solids and a triangular fillet-weld prism (`leg = size` for LEG, `size·√2` for THROAT).
- Validates: one valid solid, expected volume and bbox, both root endpoints on BOTH members, each reviewed leg endpoint on the member it names, zero distance to both members, zero overlap with either.
- Dedicated `dispatch_reviewed_welded_shs_pfc` and outcome; no END_PLATE or M48 plate-T-joint fallback.

Drawing (`app/drawing_generator/welded_shs_pfc_drawing.py`):
- One A4 landscape sheet: ELEVATION along the run and PLAN across the weld, both from the ACTUAL placed solids via HLR (`solid_projection`); weld edges in a distinct colour; callout with member marks/sections, FILLET size/basis/45°, run, leg/throat, root line, project frame, measured bbox/volume/distances, and the explicit “reviewed geometry — not engineering approval / not fabrication ready” boundary.
- `verify_welded_shs_pfc_drawing` checks the reviewed/measured text AND that the mapped projected weld triangle/band vertices and sampled member outline vertices are present in the PDF content stream. It verifies text + vector correspondence to the actual geometry, not a code check.

Workflow integration:
- The existing `ANSWER_WELDED_JOINT_VALUE` / `TASK_PROVIDE_WELDED_JOINT` now accepts `joint_type=SHS_PFC_TEE` with the fields above; the plate T-joint fields are not accepted for it and vice versa.
- `production_welded_dispatch.dispatch_supported_welded_connection` branches on `joint_type` and calls the dedicated SHS/PFC dispatch with the project member rows/placements/matcher. `resolve_project_connection` passes that context. The generic 7AA WELDED gate still blocks END_PLATE; the result stays a geometry/drawing proof (7Z decision unchanged).
- The M51A welded-evidence row is NOT fabricated for this topology: it is the M48 plate contract. The SHS/PFC dispatch/verification manifests still carry the result; this is a stated persistence limitation.

Files added:
- `app/cad_engine/welded_shs_pfc_spec.py` — pure specification/validation/answer adapter.
- `app/cad_engine/welded_shs_pfc.py` — actual section/weld geometry and dedicated dispatch.
- `app/drawing_generator/welded_shs_pfc_drawing.py` — drawing and PDF verification.
- `tests/test_real_world_m64_welded_shs_pfc.py` — 31 synthetic tests.

Files changed:
- `app/cad_engine/exception_resolution.py` — SHS/PFC branch in the existing welded answer validation; task evidence mentions the topology.
- `app/cad_engine/production_welded_dispatch.py` — topology branch and manifests.
- `app/cad_engine/project_workflow.py` — pass member context to the welded dispatcher.
- `app/production_review_resolution.py` — no M51A evidence row for the SHS/PFC topology.
- `app/production_review_wire.py` — describe the alternative answer shape.
- `tests/test_exception_resolution.py` — import pin for the pure spec module.

Tests: **M64 31 passed**; focused M47–M64 attachment/location/weld/geometry/drawing/member-hole/membership/Selby batch **594 passed**. No full suite.

Remaining limitations:
- Only the welded SHS-to-PFC tee topology; no bolted cleat, baseplate, stiffener, flitch or other source-evidenced topologies.
- The source records do not state the weld size/side/run/placement; the reviewer must supply them. An answer lacking any required field is refused; the captured "SHS to PFC" descriptor never supplies a value.
- The 7Z decision remains REVIEW on this dedicated path; a verified drawing is a geometry proof, not automation readiness, engineering approval or fabrication readiness.
- No M51A welded-evidence row was written for this topology at M64 (the M48 evidence contract was plate-specific). **M65 closes this in code**: the evidence contract/reconstruction and the prepared M65 migration support SHS_PFC_TEE. **M66 closes the read-route context gap** with a revision-bound resolver. The migration is still not applied, so live SHS/PFC persistence/reconstruction remains unavailable.
- Pre-existing unrelated pins remain as listed for M62/M63; none is an M64 regression.
- No real A006/Sarsfield/Selby/CL004/PL018/Rev A-vs-Rev 2 decision was made. Engineering approval and fabrication readiness remain **FALSE**. No live DB write, migration, privilege change, deployment, commit, push, reset or discard.

**M65 — topology-aware welded evidence and reconstruction (local; migration prepared, NOT applied).**

What changed:
- `WeldedReviewEvidence.topology` is now the dispatch key. `build_welded_review_evidence` accepts both `ProductionWeldedDispatch` topologies:
  - `T_JOINT_90` → `welded_specification_mapping`, M48 `_geometry_manifest`, `WELDED_GEOMETRY_GENERATOR_VERSION`;
  - `SHS_PFC_TEE` → `welded_shs_pfc_specification_mapping`, `_geometry_manifest_shs_pfc`, `WELDED_SHS_PFC_GEOMETRY_VERSION`.
  It records the exact bytes/hash/size/page count, topology-specific canonical specification and measured geometry, geometry/dispatch/drawing checks, and the recorded generator/verifier versions. It refuses at build time when the dispatch topology disagrees with its typed outcome, when the topology is unknown, or when either version is not that topology's own (`WELDED_EVIDENCE_REFUSED_UNSUPPORTED_TOPOLOGY` / `WELDED_EVIDENCE_REFUSED_VERSION_MISSING`), so a record that could never re-verify is never written.
- `canonical_reviewed_fields(mapping, topology=...)` normalizes the selected topology's schema; the `joint_type` is part of the comparison, so one topology is never normalized as the other.
- `reconstruct_welded_review_evidence` (and the repository / production read seam) dispatches on the recorded topology:
  - T_JOINT_90: the existing M48 specification builder, geometry builder, drawing verifier and version checks, unchanged;
  - SHS_PFC_TEE: the pure SHS/PFC specification builder, the actual section/weld builder and the SHS/PFC drawing verifier/version; it requires the project member rows/placements/section matcher and refuses with `WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT` when absent.
  Unknown topologies, mismatched spec schemas, spec drift, altered bytes, size/page mismatch, stale revision/identity and failed drawing checks all fail closed.
- The production resolution route now builds evidence for either verified welded topology (the M64 skip is removed). Until the M65 migration is applied, the DB write refuses; nothing is silently recorded.

Migration (prepared locally, NOT applied):
- `supabase/migrations/20261022000000_m65_welded_evidence_topology.sql`.
- Drops/re-adds ONLY `welded_review_evidence_topology_check` with `topology in ('T_JOINT_90','SHS_PFC_TEE')`.
- Replaces ONLY the writer RPC's topology guard with the same closed set; the function signature, delegated snapshot write, identity/reviewer/instance/hash/byte/page checks, JSON key-presence check, atomic insert, SECURITY INVOKER behaviour, revoke/grant, append-only trigger, RLS and foreign keys are preserved from the live M52D body.
- M51A and M52D are not edited. No statement in the M65 file has been executed; do not apply it with `db push`.

Files changed:
- `app/cad_engine/welded_review_evidence.py` — topology dispatch, SHS/PFC mapping/manifest, canonical fields, reconstruction branch, member-context refusal.
- `app/engineering_data/welded_review_evidence_repository.py` — optional member context pass-through.
- `app/production_welded_evidence.py` — optional member context pass-through for both read surfaces.
- `app/production_review_resolution.py` — build evidence for both topologies.
- `supabase/migrations/20261022000000_m65_welded_evidence_topology.sql` — prepared, not applied.
- `tests/test_real_world_m65_topology_aware_welded_evidence.py` — 14 synthetic tests.

Tests: **M65 14 passed**; focused M47–M65 welded/evidence/routing/attachment/reconstruction batch **306 passed**; broader focused welded/evidence/routing/drawing/attachment/location/reconstruction/member-hole/membership/Selby batch **984 passed**, with the 11 known unrelated pins noted above. No full suite.

Remaining limitations:
- The M65 migration is NOT applied; live SHS/PFC evidence writes and live reconstruction are unavailable until it is.
- ~~The production evidence read route still passes no member context.~~ **M66 supplies it** through `revision_bound_member_context` for SHS_PFC_TEE; T_JOINT_90 is unchanged. The binding refuses when the project's persisted member rows no longer match the revision's recorded evidence identity.
- The evidence contract stores the member marks but not the member sections/placements; reconstruction deliberately requires the project member context rather than guessing or storing a second copy.
- No real A006/Sarsfield/Selby/CL004/PL018/Rev A-vs-Rev 2 decision was made. Engineering approval and fabrication readiness remain **FALSE**. No live DB write, migration, privilege change, deployment, commit, push, reset or discard. The M57 source-issue migration remains unapplied.

## Paused real-project decisions — do not infer

### A006 / Sarsfield project
Project ID: `7801b2e5-8991-4283-90cf-731fda82c57d` (“Sarsfield — 60 Sarsfield Street, Herne Bay”).

A006 review is associated with the ASSY document and connection review RP-0006. Its captured candidate marks are `054X`, `055X`, `CL006`, `PL032`, `PL052`.

Unresolved items include:
- PL032 membership: source evidence says A006 on ASSY p6 and FABS p44, but FABS p38 (drawing 046) lists assembly `1`; no membership decision recorded.
- PL032 section conflict: `82x10PL` versus `81x10PL`; neither exact section exists in live catalogue. `82x10FL` is not equivalent.
- Other missing live catalogue identities include `250x90PFC`, `230x75PFC`, and source `75x5.0SHS` (catalogue has conventional `75x75x5.0SHS`, but no reviewed mapping is recorded).
- A006 plate, holes, location, attachments, connection identity and member set need actual human review.
- Source says welded, 6 mm fillet on ASSY page 6, but this is not a complete reviewed weld definition. M47 correctly blocks WELDED until an integrated compatible path exists and all fields are reviewed.
- Reviewer must explicitly select members using the M46 `SELECT_MEMBER` task; selection never overrides the independent assembly-membership gate.

No real A006 connection decision has been recorded and no A006 package was generated or released.

### Sarsfield catalogue/lineage work paused
- `250x10FL` was successfully inserted in the live catalogue as `family=FLAT`, width 250, thickness 10, `weight_per_metre=NULL`, then read back and resolved EXACT. This registration is not engineering approval.
- SHS source token `89x6.0SHS` does not resolve. Existing catalogue row `89x89x6.0SHS` has width 89, thickness 6.0, weight 15.2. A reviewed J63E1 identity decision is required; no duplicate row or decision was created.
- FABS extraction lineage is ambiguous: two drawings have persisted readings and `selected_drawing_id` is NULL. Human selection is required.
- User explicitly put the Sarsfield SHS identity and extraction-lineage decisions on hold. Do not revisit or write these unless the user explicitly resumes them.
- Selby `310UB40` must not silently use `310UB40.4`; identity/geometry conflict remains unresolved.

### Sarsfield 002 source limitations (M41)
Keep all six in the readiness limitations: hole diameter 20 vs 22; PL001 grade 300+ vs general 450; overall 2306 vs B-B 2296 / A-A-PL062 scope; Rev 2 applicability; PL001 is a demonstrator, not approved fabrication output; welded A-A path unresolved.

## Recent completed capability milestones

- M31–M36: reviewed member-face holes through member geometry, assembly projection, PDF evidence verification and rotations.
- M37: actual HLR elevation projection and sampled hole occlusion/visibility conventions.
- M38–M40: package-level cross-artifact member-face evidence and geometry verification, including face-outline association and Bézier-circle interior checks.
- M41: propagate six Sarsfield source conflicts through acceptance/package/readiness.
- M42–M44: identify catalogue blockers, confirm schema facts read-only, and document registration request.
- FLAT row registration above was performed under explicit user authorization; no SHS row was added.
- M45: assembly-membership gate blocks connection progress when membership is unresolved.
- M46: explicit `SELECT_MEMBER` human task/answer; independent membership gate retained.
- M47: reviewed connection-type contract (`BOLTED`, `WELDED`, `BOLTED_AND_WELDED`); WELDED blocks before END_PLATE geometry absent compatible implementation.
- M48: first explicit synthetic welded T-joint geometry and drawing verification.
- M49: reviewed welded T-joint task/answer -> supplement -> dedicated dispatch -> verified solids/PDF; still a separate path from END_PLATE.
- M50: existing production resolve route reaches the dedicated welded dispatch; proposal stays REVIEW, no fabrication pointer.
- M51A: **prepared only** — append-only welded review-evidence table, atomic writer/reader RPC, typed contract and reconstruction, 18 focused tests. Migration NOT APPLIED.
- M52/M52A: read-only live schema/security confirmation. Writer signature (K2 body), instance columns, keys, append-only function/triggers, RLS and grants all VERIFIED; M51A not applied at that point. No writes.
- M52B: M51A migration applied once and schema-verified live. Table, constraints, FKs, append-only trigger, RPCs, RLS/grants and existing writer confirmed. No evidence rows or RPC writes; atomic persistence still untested.
- M52C: synthetic live transaction attempted; writer RPC failed at runtime (`json ? text`, SQLSTATE 42883) before delegation. Outer transaction rolled back; no synthetic or permanent data survived. Corrective migration required; live persistence still unverified.
- M52D: corrective `CREATE OR REPLACE` applied. Live synthetic transaction passed: successful writer/readback, exact byte/hash/spec/geometry/checks, injected evidence-insert failure rolled back revision 2, explicit outer rollback, zero synthetic rows. Service-role direct DB test; authenticated route still untested.
- M53: authenticated, read-only welded-evidence GET route with real repository/reconstruction against isolated doubles. Authorization, scoping, tamper refusals, response detail and no-write behavior tested (22 passed). No live DB or permanent evidence row.
- M54: authenticated PDF download route returning the exact verified bytes with safe headers/filename; shared reconstruction path, cross-project/tamper refusals, no-write behavior tested (17 passed). No live DB or permanent evidence row.
- M55: real Selby Sheet 005 Rev A benchmark. Software pipeline complete: 2 AUTO/GENERATED/VERIFIED connections, ACCEPTED, package READY with 8 artifacts, completeness COMPLETE, 18/18 requirements covered, parity 0 mismatch/missing, 7AS ACCEPTED. Coverage UNVERIFIED because the Rev A/Rev 2 source-issuance decision (PL008 vs PL041) and PL018/CL004 engineering details remain unresolved. No code defect found; no workaround.
- M56: Selby source-governance decision pack. Source-issue applicability/supersession has no authorised recording route (genuine software gap; needs a schema/route, not implemented). CL004 face/datum can be recorded via the opt-in member-hole task; PL018 section representation and CL004 attachment offset/orientation lack a structured route. No code changes; 186 tests passed.
- M57: local implementation of the append-only source-issue decision contract, resolver, authenticated route and package-coverage integration; migration prepared but NOT applied. Exact-scope/stale/contradictory/UNRESOLVED fail closed; a decision alone never overrides independent limitations. 26 M57 tests; 251 combined. No live writes or real Selby decision.
- M58: project-level coverage now consumes the same exact-scope resolver as package coverage; package/project rules pinned equivalent, no-decision behaviour unchanged, all non-applicable decisions fail closed, independent limitations/unresolved items/missing requirements still block. Authority limitation made explicit: project ownership is not source/document authority, so the write route refuses real decisions (`SOURCE_ISSUE_DECISION_REFUSED_AUTHORITY`, 403) pending a governance decision. 18 M58 tests; 248 focused tests. No migration applied, no live writes, no real decision.
- M59: explicit reviewed per-member attachment placement/orientation (member + START/END surface + LO/HI plate face + project frame + offset from the resolved face centroid to the plate local origin + the existing cq.Location rotation convention + source citation). New review task/answer, supplement/spec fields, new blocker and pipeline gate; missing/partial/contradictory placement blocks before geometry; the stated transform and plate-face normal are checked against the actual built geometry. Rerun preserves the requirement; paired re-obtain uses the same inputs. 36 M59 tests; 686 + 274 + 555 + 143 focused tests (overlapping). No real CL004-to-PL008 value, no migration, no live writes, no engineering approval. Known gap (closed by M60): the requirement flag was not persisted in the J22 snapshot.
- M60: durable attachment-placement requirement using the existing append-only J22 task list — a required connection always carries a SELECT_ATTACHMENT_PLACEMENT task (OPEN while missing, RESOLVED once answered); `attachment_placement_required_package_ids(snapshots)` recovers it across revisions and `resume_project_workflow` reconstructs with those ids; contradictory/unknown recorded state fails closed; fresh reconstruction/replay/rerun/re-obtain revalidate the placement against current members/frame/location/geometry. 11 M60 tests; 200 + 189 focused tests. No schema migration required or authored; no real decision, live write or engineering approval.
- M61: the reviewed attachment placement now GOVERNS the plate transform end-to-end — the pipeline derives one `centroid + offset_mm` / `rotation_deg` transform from all placed member faces, uses it for the plate, and requires a separately supplied `ConnectionLocation` to agree rather than overrule it. A valid placement resolves to AUTO and generates/verifies the PDF; a stale/contradictory/missing placement blocks. Remaining gaps: placement-only review still hits the required-location gate; the PDF verifier does not independently re-measure the member-face-to-plate offset. 11 M61 tests; 211 + 325 focused tests. No real CL004 value, migration, live write or engineering approval.
- M62: a complete required attachment placement now DERIVES the connection location, so no independent `ConnectionLocation` is needed. The report/spec carry `location_derived_from_attachment_placements=True` with the distinct `DERIVED_FROM_ATTACHMENT_PLACEMENTS` provenance (never `HUMAN_SUPPLEMENTED`); the authority rule accepts it only for `location` with the requirement+placements+no independent location; the completeness gate defers the numeric transform to the pipeline; `PROVIDE_LOCATION` is suppressed and the placement task carries the location blocker; a supplied location is corroboration only and a contradiction blocks. The derived value/provenance survives snapshot/rerun/re-obtain; no-placement and independently located paths are unchanged. 10 M62 tests; 221 + 826 focused tests. No real CL004 value, migration, live write or engineering approval.
- M63: the connection drawing now prints one `ATTACH PLACEMENT — <mark>` title-block row per explicit reviewed placement (surface, LO/HI plate face, offset from face centroid to connection origin, rotation, frame), carried on the assembly from the pipeline. A new `ATTACHMENT_PLACEMENT_VERIFIABLE` check requires the exact annotation text AND re-derives the same transform from the actual placed faces, failing missing/altered/contradictory annotations; matching text alone is rejected. No-placement assemblies add no row and still verify; single-part artifacts exclude the connection-only check. 9 M63 tests; 616 + 256 + 40 focused tests. No real CL004 value, migration, live write or engineering approval.
- M64: new welded SHS-to-PFC tee topology, selected from two real Sarsfield GA "SHS to PFC" records. Pure reviewed spec (`welded_shs_pfc_spec.py`): member marks, explicit project-frame root line, two unit leg directions, FILLET/45°, LEG/THROAT size, human provenance. Actual placed SHS/PFC solids + triangular fillet weld, validated for volume/bbox/root/leg contact/zero overlap; dedicated A4 HLR drawing with text + projected vector verification. Integrated through the existing `WELDED_JOINT_VALUE` answer (`joint_type=SHS_PFC_TEE`) and the M50 production welded branch with member context; no END_PLATE/M48 fallback. 31 M64 tests; focused M47–M64 batch 594 passed. No real A006/Sarsfield decision, migration, live write or engineering approval. Remaining gap (closed in code by M65): no M51A welded-evidence row for this topology.
- M65: topology-aware welded evidence. The evidence contract/reconstruction dispatch on `topology`: T_JOINT_90 keeps the M48 schema/geometry/verifier; SHS_PFC_TEE uses its own pure spec, actual section/weld builder and drawing verifier. Both record exact PDF bytes/hash/size/page count, topology-specific spec/geometry, checks and versions; unknown/mismatched topology, spec drift, altered bytes, stale revision, failed drawing checks and missing SHS/PFC member context fail closed. The M51A/M52D-derived corrective migration `20261022000000_m65_welded_evidence_topology.sql` widens ONLY the table CHECK and writer topology guard to the two values; prepared, NOT applied; M51A/M52D untouched. The production resolution route now builds evidence for both; construction refuses unknown/mismatched topology and non-topology generator/verifier versions before a row can be written. 14 M65 tests; focused M47–M65 batch 306 passed; broader focused batch 984 passed (11 known unrelated pins). Remaining: migration not applied. **M66 (below) closes the SHS/PFC read-context gap.**

## Operating rules

- Preserve all existing working-tree changes. Inspect `git status` and relevant diffs before editing.
- Do not reset, discard, stash or rewrite unrelated work. No commit/push unless explicitly authorized.
- No production/staging/remote database writes, migrations or deployments unless separately explicitly authorized. For any authorized write, reconfirm schema/state, check duplicates, stop on ambiguity, and verify readback.
- Never print, copy or log credentials/secrets.
- Do not run the full test suite; use focused tests and relevant regressions.
- Engineering approval and fabrication readiness remain **FALSE** unless separately supported by qualified engineering review.
- Do not infer section identities, assembly membership, source revision applicability, connection members, attachment faces/locations, weld side/extent or engineering dimensions.
- Package READY / acceptance / 7AS are software-readiness outcomes, not engineering approval or fabrication readiness.
- Work packages should target one real capability gap, combine closely related steps, checkpoint after each phase, and end with one consolidated report. If a required human decision is missing, stop that branch rather than inventing it.

## Fresh-session startup prompt

Paste this into a new DeepSeek/Claude Code session after opening the `~/Downloads/steelspec-api` repository:

> Read `SteelSpec_Project_Handoff.md` first. Then inspect the repository instructions, current `git status`, and relevant diffs before doing anything. Treat the handoff as context, not as proof that the working tree or code still matches it. Resume at M51A/M52 only after verifying the current implementation. M51A is PREPARED, NOT APPLIED: do not apply its migration unless the user separately authorises it, and first confirm the live writer signature and instance columns read-only. Prepare and execute one bounded multi-step work package with checkpoints, preserving every existing change. Do not revisit the paused Sarsfield SHS identity or extraction-lineage decisions. Do not create real A006 decisions or generate/release an A006 package. Use synthetic reviewed data for the M49 welded-connection integration. Run focused tests only, no full suite. No database writes, migrations, deployments, commits, pushes, resets, discards or unrelated changes. Keep engineering approval and fabrication readiness FALSE. Stop when human authority or missing evidence is required. End with one consolidated report: root cause, files changed, tests/results, artifacts, remaining blockers and next action.

## Context-limit settings reminder

The previous suggested Claude Code settings were:
- `CLAUDE_CODE_AUTO_COMPACT_WINDOW=786432`
- `CLAUDE_CODE_MAX_OUTPUT_TOKENS=16000`

Merge them into the existing `env` object in `~/.claude/settings.json`; do not replace the file or remove the existing DeepSeek endpoint/auth configuration. Start fresh sessions and use this handoff rather than carrying the entire prior chat.
