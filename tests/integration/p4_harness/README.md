# P4 — Disposable PostgreSQL 17 Validation Harness

**AUTHORED, NOT EXECUTED.** Nothing in this directory has been run. No container was created,
no database was contacted, no SQL was executed, and no test was run.

This harness validates one file:

```
supabase/migrations/20261104000000_p4_document_supersession_integrity.sql
SHA-256 b6693f7e27d15333c8f780160f49f1407ee8f87472169778df2f19cb18c66a0e
```

It answers questions no offline test can: does the migration apply on PostgreSQL 17, is it
idempotent, does it refuse a wrongly defined pre-existing object, does it prevent cycles under
concurrency, and does its isolation behaviour fail closed where the design says it does.

## What this harness never touches

- **No shared database.** The only target is a `postgres:17` container this harness creates,
  labelled `steelspec-p4=disposable`, on host port 55433.
- **No production credential.** Every entry point refuses, fail-closed, if `SUPABASE_URL` or
  `SUPABASE_SERVICE_ROLE_KEY` is set and non-empty in the invoking shell. The variable name is
  reported; the value is never printed. The runbook still says to unset them, because the
  guard is a refusal, not a sanitiser.
- **No repository migration is edited.** The migration is applied from its repository path and
  its digest is re-checked before every apply. The negative controls generate temporary
  variants with `sed` and assert exactly which statements differ.
- **No wildcard cleanup.** `99_cleanup.sh` removes one named container after checking its
  image and provenance label; it refuses anything else.
- **Stage 8B is untouched.** This is a sibling directory; nothing under `stage8b_harness/` is
  read or modified by these scripts.

## Files

| File | What it is |
|---|---|
| `lib.sh` | Shared constants, guards, psql helpers, fresh-database helpers, timing, SQLSTATE helpers |
| `00_preflight.sh` | Confirms disposable identity, checks Docker/name/port/digest, creates the labelled container |
| `01_schema.sql` | Roles, the J61-shaped `project_documents`, the marker selected-drawing trigger, synthetic fixtures; session-variable guard |
| `02_apply.sh` | Re-checks container identity and digest, applies the exact migration, runs `03_verify.sql` |
| `03_verify.sql` | Fail-closed assertions: constraints, original FK, self-CHECK, marker trigger, functions, ACLs, triggers |
| `10_integrity.sh` / `10_integrity.sql` | Phase 4 behavioural tests with asserted SQLSTATEs |
| `11_conflicts.sh` | Phase 3 constraint-definition conflicts and rollback |
| `12_idempotency.sh` | Phase 2: apply twice, compare inventory |
| `13_final_state.sh` | Phase 5: deferred final-state tests F1–F6 |
| `20_concurrency.sh` | Phase 6: READ COMMITTED opposite edges, rollback, and a deadlock scenario |
| `21_isolation.sh` | Phase 7: READ COMMITTED / REPEATABLE READ / SERIALIZABLE |
| `30_negative_control.sh` | NC1/NC1b lock controls, NC2/NC3 deferred-trigger controls |
| `99_cleanup.sh` | Removes the one labelled container |

## Runbook

### 0. Prerequisites

- Docker daemon running (`colima start` or Docker Desktop). This harness does not start it.
- `postgres:17` image available or pullable.
- Container name `steelspec-p4` and host port 55433 free.
- `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` unset in the run shell.
- Explicit authorisation to execute P10.

### 1. Create the environment

```
cd tests/integration/p4_harness
export STEELSPEC_P4_CONFIRM=yes-disposable
./00_preflight.sh
```

### 2. Apply and verify

```
./02_apply.sh
```

### 3. Run the matrix

```
./12_idempotency.sh     # Phase 2
./10_integrity.sh       # Phase 4
./11_conflicts.sh       # Phase 3
./13_final_state.sh     # Phase 5
./20_concurrency.sh     # Phase 6
./21_isolation.sh       # Phase 7
./30_negative_control.sh
```

Each script prints `PASS`, `FAIL` or `INCONCLUSIVE`. Exit codes: `0` all passed, `1` at least
one FAIL, `2` at least one INCONCLUSIVE.

### 4. Clean up

```
./99_cleanup.sh
```

If a preflight fails after creating the container, inspect it by label
(`docker ps -a --filter 'label=steelspec-p4=disposable'`) and remove it with
`./99_cleanup.sh`; never remove by name alone.

## What the scenarios assert

| Phase | ID | Scenario | Expected |
|---|---|---|---|
| Apply | P1 | Exact migration on PostgreSQL 17 | Applies; all definitions verified |
| Idempotency | P2 | Apply twice | Same definitions; same row count; exactly 3 functions |
| Conflicts | P3.1 | CHECK under the unique-key name | `P4_CONSTRAINT_DEFINITION_CONFLICT`; rollback |
| Conflicts | P3.2 | UNIQUE `(id, project_id)` | Wrong column order refused; rollback |
| Conflicts | P3.3 | Index under the name, no constraint | `P4_OBJECT_NAME_CONFLICT` |
| Conflicts | P3.4 | FK `ON DELETE CASCADE` | Definition conflict; rollback |
| Conflicts | P3.5 | FK `ON UPDATE CASCADE` | Definition conflict; rollback |
| Conflicts | P3.6 | FK `MATCH FULL` | Definition conflict; rollback |
| Conflicts | P3.7 | Correct FK, `NOT VALID`, clean | Adopted and validated |
| Conflicts | P3.8 | Correct FK, `NOT VALID`, invalid row | Validation fails; rollback; still unvalidated |
| Integrity | P4.1 | Same-project edge | Accepted |
| Integrity | P4.2 | Two-document cycle | `23514` cycle |
| Integrity | P4.3 | Three-document cycle | `23514` cycle |
| Integrity | P4.4 | Cross-project edge | `23503` composite FK |
| Integrity | P4.5 | Self-supersession | `23514` |
| Integrity | P4.6 | Branching | Accepted |
| Integrity | P4.7 | Remove edge | Accepted |
| Integrity | P4.8 | Re-supersede | Accepted |
| Integrity | P4.9 | Delete referenced predecessor | `23503` |
| Integrity | P4.10 | Delete unreferenced successor | Accepted |
| Integrity | P4.11 | 201st link | `23514` depth |
| Integrity | P4.12 | Move referencing doc to another project | `23503` |
| Integrity | P4.13 | Move referenced doc to another project | `23503` |
| Integrity | P4.14 | Update unrelated `page_count` | Accepted |
| Final state | F1 | Add then remove in one transaction | Commits |
| Final state | F2 | Change B→C in one transaction | Commits against C |
| Final state | F3a | Genuine final cycle, guard on | `23514` |
| Final state | F3b | Same, guard disabled | Deferred refuses at commit |
| Final state | F4 | Insert then delete in one transaction | Commits |
| Final state | F5 | Multi-row statement cycle | Refused |
| Final state | F6 | Multi-row cycle, guard disabled | Deferred refuses at commit |
| Concurrency | C1/C1b | Opposite edges, READ COMMITTED | Exactly one edge; loser `23514` |
| Concurrency | C2 | Different projects | Both commit; no waiting |
| Concurrency | C3 | Rollback releases the lock | Loser proceeds and commits |
| Concurrency | C4 | Loser starts before the winner commits | `23514` after waiting |
| Concurrency | D1 | Two projects, opposite lock order | One aborts `40P01`; no cycle |
| Isolation | I1 | RC opposite edges | `23514` |
| Isolation | I2 | RC starts first, then waits | `23514` |
| Isolation | I3 | RR opposite edges | `40001` (fail-closed) |
| Isolation | I4 | RR invisible inserted predecessor | `40001` `DOCUMENT_SUPERSESSION_UNVERIFIABLE` |
| Isolation | I5 | SERIALIZABLE opposite edges | `40001` |
| Isolation | I6 | SERIALIZABLE invisible insert | `40001` |
| Isolation | I7 | RR valid race | No cycle (40001 or both commit) |
| Isolation | I8 | RC invisible-insert shape | `23514` |
| Control | NC1 | Advisory lock removed | Different outcome expected; same refusal = INCONCLUSIVE |
| Control | NC1b | Lock and row-lock read removed | Both edges commit; cycle appears |
| Control | NC2 | Deferred trigger disabled | Immediate guard still refuses |
| Control | NC3 | Both triggers disabled | Cycle commits (guards are load-bearing) |

## Honest limits

- **No PostgreSQL parser or server has seen these files.** They were statically inspected
  (`bash -n`, text checks) but not executed. The first real parse happens on the first run.
- **`INCONCLUSIVE` is a valid result.** A concurrency scenario in which the loser did not
  measurably wait proves nothing; it is reported as inconclusive and must not be converted to
  PASS. Script exit code `2` signals this.
- **RR/SERIALIZABLE `40001` is expected.** It is the design's fail-closed behaviour, not a
  defect. A committed cycle is the only correctness failure.
- **The deadlock test documents behaviour.** The application writes one project at a time;
  cross-project writes are outside the supported path, and the test records the consequence.
- **The container models Supabase, it is not Supabase.** Roles are synthetic; deployed role
  attributes and privileges remain a live check.
- **No test here establishes anything about the deployed database.** Applying the migration to
  the project remains a separately authorised step.
