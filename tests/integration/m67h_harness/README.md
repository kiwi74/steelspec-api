# M67H disposable PostgreSQL validation harness

**Status: PREPARED, NOT RUN.** No container has been started and no migration has been
executed by this preparation task. Execution requires explicit authorisation after the
harness report is reviewed.

## What this validates

M67H adds the durable artifact columns; M67H1 moves the review identity to
instance-qualified keys so two review instances can own the same
project/revision/package. Application-side tests pass, but PostgreSQL behaviour is
unverified. This harness reproduces the real prerequisite schema and the real migration
chain in a disposable `postgres:16` container, then asserts the keys, constraints,
writer RPCs, transaction rollback, append-only rules, RLS, grants and read behaviour.

## Verified apply order

The order reported in the M67H1 hand-off was incomplete. A fresh database requires:

```
roles + upstream fixtures (01_init.sql)
  -> J22 20260925000000_j22_connection_review_persistence.sql
  -> J23 20260925010000_j23_page_extraction_captures.sql
  -> J28 20260927000000_j28_pdf_annotation_occurrences.sql
  -> J61 20260929000000_j61_project_documents.sql
  -> J66 20260929010000_j66_field_evidence_citations.sql
  -> K1A 20261007000000_k1a_review_instances.sql
  -> K1C-1 20261007020000_k1c1_review_instance_expand.sql
  -> K2 20261008000000_k2_atomic_first_review_instance.sql
  -> M51A 20261020000000_m51a_welded_review_evidence.sql
  -> M52D 20261020010000_m52d_fix_welded_evidence_json_key.sql
  -> M67H 20261024000000_m67h_durable_artifact_reference.sql
  -> M67H1 20261024010000_m67h1_instance_scoped_review_keys.sql
```

**K2 is mandatory between K1C-1 and M67H**: M67H's preflight requires the writer body
marker `SNAPSHOT_REFUSED_CHAIN_WITHOUT_INSTANCE`, which only K2 creates. **M51A is
mandatory before M67H1**: M67H1 keys and reads `welded_review_evidence` and its reader.
**M52D is mandatory before the welded-writer assertions** (not before M67H1 itself):
M51A's welded writer body uses `json ? text`, which M52D fixes, and section 7b calls that
writer. M67H1 never names it.

**Never apply:** K1B (`20261007010000`) or K1C-1A (`20261007030000`). K1B and M51A are
mutually exclusive in **either** order: after M51A, dropping the project-scoped keys fails
2BP01 because the welded FKs depend on them; before M51A, M51A's project-scoped welded FK
has no matching unique key (42830). K1B also fails M67H's nullable/key preflights and omits
welded evidence. K1C-1A is retired and writes NULL-instance rows. `db push` and filename
order are invalid.

## Isolation and identity checks

`00_preflight.sh` refuses unless all of these hold:

- `STEELSPEC_M67H_CONFIRM=yes-disposable`.
- None of the variables enumerated in `lib.sh` is set — the guard is an explicit list
  (`SUPABASE_*`, `DATABASE_URL`, `PG*`, Docker targeting), not a wildcard. The harness
  never reads the unlisted names because every SQL call is `docker exec`.
- The active Docker context endpoint is one of the recognised **local** Docker socket
  paths (an exact allow-list, not a `unix://` prefix), and that path exists as a socket on
  this host. This refuses a forwarded or remote daemon reached through a context.
- The image is exactly
  `postgres@sha256:ca0bd484cb98bf4b24eb1010e73fb3fcbd6714d240fbc1a10eea5b7dbecb641d`
  and `docker image inspect` returns that same ID.
- The chosen port (default 55435) is free, and the container publishes it on
  `127.0.0.1` only.
- The container is named `steelspec-m67h-<nonce8>` and carries `m67h=disposable` and
  `m67h-run=<32-hex nonce>`.
- The run directory is `/tmp/steelspec-m67h-run.<nonce>` (mode 0700), outside the repo.
- Every migration and `01_init.sql` matches its pinned SHA-256 in `lib.sh`.
- `pg_isready` succeeds in the container, and the server reports PostgreSQL 16,
  database `postgres`.

Every later script re-verifies the container name, labels, image ID, loopback binding and
port before touching a database. All four databases are named `m67h_*_<nonce8>`; no
shared database name is used.

## Evidence preservation

- The container is created **without `--rm`**.
- `run.sh` traps failure, prints the preserved container and run directory, and never
  cleans up.
- `99_cleanup.sh` refuses unless `${M67H_RUN_DIR}/PASS` exists (or
  `--force-evidence-loss` is explicitly supplied).
- Cleanup drops only this run's four databases (the main database and the three guard
  databases) and removes only the labelled container. It never runs
  `docker system prune`, wildcard removal, or touches the existing `steelspec-m66g*`
  containers. It carries the same environment and local-Docker guards as creation.
- Logs (`apply.log`, `assert.log`, `guard*.log`, `container.log`) stay in the run
  directory.

## Assertions (`03_assert.sql`)

All checks raise on failure; there are no operator-interpreted `\echo expected:` lines.
The file runs in one transaction ending in `ROLLBACK`, so no assertion fixture survives.
The upstream fixtures from `01_init.sql` are committed into the disposable main database
by `02_apply.sh` and disappear with the container.

Catalog:
- four instance-qualified PKs with exact column order;
- three unique keys used as FK targets;
- seven re-pointed child FKs plus the surviving welded instance FK;
- item→snapshot FK exact column mapping;
- four `review_instance_id NOT NULL` columns;
- five append-only/ownership triggers **enabled**;
- three durable-artifact CHECKs;
- writer attributes unchanged.

Behaviour (writer calls run as `service_role`, the deployment model):
- two instances of one project, same revision and package, persist two rows with distinct
  paths and digests;
- named readback returns only that instance's path;
- unnamed writer with two instances refuses `SNAPSHOT_REFUSED_INSTANCE_UNRESOLVED`;
- duplicate instance/revision refuses `SNAPSHOT_REFUSED_REVISION_GAP`;
- half pair (either direction), upper-case digest, 63/65-character digest, a path that
  only contains the artifact name, and the 1025-character path refuse `23514`, while a
  path of exactly 1024 characters ending in `/fabrication.pdf` is accepted;
- NULL instance refuses `23502`; cross-instance/project item refuses `23503`; the
  instance-qualified item→snapshot FK is discriminated from a project-scoped key at an
  address where the project has a header and the named instance does not;
- a project with no instance is given one by an unnamed writer call at revision 0, and the
  next unnamed call resolves that single instance at revision 1 (K2's first-instance path);
- two citations coexist at the same field/ordinal under different instances; duplicate
  same-instance citation refuses `23505`; cross-instance citation refuses `23503`;
- two welded-evidence rows coexist; the three-argument reader returns **0 rows** for the
  ambiguous address and **1 row** for a single-instance address;
- the **welded writer (M52D)** is called, not only direct INSERTs: two instances persist
  at the same revision/package; a wrong reviewer is refused; a forced failure in the final
  evidence insert rolls back the delegated snapshot header and items; and M67H's durable
  artifact pair carried in `p_items` is read back off the item row it delegates to;
- the **citation writer (K1C-1)** is called: a valid write succeeds, a duplicate refuses
  `23505`, and a cross-instance item refuses `CITATION_REFUSED_ITEM_NOT_OF_THIS_INSTANCE`;
- a later-item failure in one `p_items` payload rolls back the header and first item;
- both-NULL durable columns are accepted; every bad path clause refuses `23514`;
- append-only UPDATE **and DELETE** are refused on all four tables as owner (`P0001`) and
  as service_role (`42501`);
- trigger geometry (event mask and function) is asserted, not just names;
- RLS with zero policies returns 0 rows to anon;
- EXECUTE is service_role-only for the base writer, citation writer, welded writer and
  reader, with both `anon` and `authenticated` checked for each; the 6-argument snapshot
  writer and the 4-argument citation writer are both absent.

Privileges:
- `service_role` has INSERT/SELECT and lacks UPDATE/DELETE/TRUNCATE on the four tables;
- anon/authenticated have no table privilege.

## Negative migration guards (`04_guard.sh`)

Three extra temporary databases are built for the negative/guard cases:

1. A header/item with `review_instance_id = NULL` — M67H1 must fail with
   `M67H1_REFUSED_UNMAPPED_INSTANCE` and must not change the keys.
2. An item whose instance disagrees with its header — M67H1 must fail with
   `M67H1_REFUSED_ITEM_HEADER_INSTANCE` and must not change the keys.
3. A project with review rows and two instances — **K1C-1's mapping guard** must fail with
   `K1C_REFUSED_UNMAPPABLE_CHAIN`, before adding its instance columns.

The failing M67H1 transaction rolls back; the guard databases are preserved on failure.

## How to run (only after authorisation)

The host has no `psql`; every SQL command runs through `docker exec` inside the
container.

```bash
cd /Users/chad/Downloads/steelspec-api
STEELSPEC_M67H_CONFIRM=yes-disposable \
  bash tests/integration/m67h_harness/run.sh
```

Optional port override — pass it in the same command prefix so preflight sees it:

```bash
STEELSPEC_M67H_CONFIRM=yes-disposable M67H_PORT=55436 \
  bash tests/integration/m67h_harness/run.sh
```

On success the server is cleaned up automatically. On failure:

```bash
docker logs <printed-container>
# inspect the run directory printed by the failure trap
# cleanup only after archiving evidence — a failed run has no PASS marker, so cleanup
# refuses without this flag, which deliberately destroys the preserved evidence:
STEELSPEC_M67H_CONFIRM=yes-disposable \
M67H_RUN_DIR=/tmp/steelspec-m67h-run.<nonce> \
  bash tests/integration/m67h_harness/99_cleanup.sh --force-evidence-loss
```

## Stop conditions

Stop and do not "fix forward" on any of:

- an unexpected SQLSTATE (`2BP01`, `42704`, `42830`, `42P01`, `42883`), or a negative
  control that does not refuse with its named code;
- any element of the container/database identity check failing;
- a migration digest different from the pin;
- a partial apply (a file fails but a later file runs);
- a PASS marker written before every assertion and guard succeeded;
- any observed project with review rows and an instance count other than one (this blocks
  a real migration, not just the harness).

## Known limitations and open risks

- **No `#`-comment defect exists** in `stage8b_harness/01_schema.sql` or
  `03_verify.sql`. A repository-wide scan of every `.sql` file found zero lines beginning
  with `#`. The earlier harness's real defects are different (`--rm` evidence loss, a
  container-name/env-var mismatch, unpinned tags, occupied ports, no PASS-gated cleanup).
  This harness does not reuse it.
- The live applied state of K1C-1/K2/M51A/M52D is contradictory across migration headers.
  This harness constructs the intended chain; it does not prove which body is live.
- **Live data may be unmappable.** K1C-1 refuses a project with review rows and zero
  instances; a read-only production probe of instance counts per project is still
  required before a real migration.
- M67H1's welded reader counts distinct instances *among welded rows*, so a
  two-instance address with only one welded row returns that row. This is narrower than
  "unnamed welded reads always fail closed"; the harness asserts the two-row case only.
- `latest_recorded_revision` has no ambiguity guard; unnamed callers can bind to the
  wrong instance after coexistence. Recorded as an application limitation, not fixed
  here.
- M67H's ACL postflight proves "unchanged", not "safe": a live NULL `proacl` (default
  PUBLIC EXECUTE) would compare equal before and after. The harness asserts the actual
  privileges separately.
- **The positive data migration is not exercised on populated tables.** The main database
  is empty when K1C-1's row mapping (including its trigger lift/restore) and M67H1's
  `SET NOT NULL`/key swap run. A mapping that mis-assigned existing rows, or a trigger that
  was not restored, would not be caught here. Only populated live data can prove that.
- **The harness itself is untracked.** Only `01_init.sql` and the migrations are digest-
  pinned; `03_assert.sql` and the driver scripts are not, so their integrity depends on the
  reviewed working tree. Nothing is committed by the preparation task.
- **M67H1's item/header mismatch preflight is an INNER JOIN.** An item with no snapshot
  header at all is invisible to it; the harness proves the mismatch case, not the orphan
  case. Safe only because J22's validated FK is present until M67H1 drops it in the same
  transaction.
- **Rollback assertions are absence-based**, and the advisory lock/concurrency behaviour is
  not exercised by a single-session harness. Both are recorded, not proven here.
- DDL/FK/CHECK/trigger/RLS behaviour is only proven when this harness actually runs.
- PostgREST schema-cache reload is not exercised (no PostgREST in this container).
- M52D is applied for a faithful welded writer; M65 is deliberately excluded (it changes
  the welded body/topology CHECK and is not a prerequisite for M67H/M67H1).
