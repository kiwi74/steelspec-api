# Stage 8B — Disposable PostgreSQL Concurrency Harness

**PREPARED, NOT EXECUTED.** Nothing here has been run. No container was created, no database
was contacted, and C1–C5 remain **unverified**.

This harness exists for one purpose: to answer a question no offline test in this repository
can answer — **does the advisory lock in `20261018000000_8b_review_instance_coexistence.sql`
actually serialise two competing decisions?** The Stage 8B suite asserts that the lock is
present and correctly placed *in the source*; it cannot assert that it *works*. C5 below is the
only test in this repository that can distinguish a working lock from an inert one.

## What this harness never touches

- **No shared database.** The only target is a container the operator creates and removes, on
  a dedicated port, with synthetic credentials. There is no Supabase URL, no Railway host, no
  token and no secret anywhere in these files.
- **No Sarsfield identifier.** The fixtures name a project, document and instance invented
  here. The real project id appears nowhere in this directory.
- **No repository migration is edited.** C5 needs a lock-free variant of the function; that
  variant is generated into a temporary file by `sed`, applied to a *separate* database, and
  discarded with the container. The migration under review is never modified.
- **No broad cleanup.** `99_cleanup.sh` removes one named container and refuses to do anything
  else.

## Files

| File | What it is |
|---|---|
| `00_preflight.sh` | Refuses to proceed unless the environment is disposable. Checks Docker, the container name, the port, and that the migration's digest matches the one this harness was written against |
| `01_schema.sql` | `service_role` / `anon` / `authenticated` with test-only attributes, the minimal schema the migration depends on, and synthetic fixtures |
| `02_apply.sh` | Applies **the exact migration file** to the disposable database |
| `03_verify.sql` | The installed function, its owner, `prosecdef`, pinned `search_path`, function ACL, table ACL, RLS, triggers and foreign keys |
| `10_concurrency.sh` | C1–C4 with two independent sessions and measured overlap |
| `20_c5_negative_control.sh` | C5 — the negative control, in its own database, with the lock removed |
| `99_cleanup.sh` | Removes the one container this harness created |

## Runbook

### 1. Start the environment

```
colima start                     # or start Docker Desktop; the daemon is NOT running
```

### 2. Confirm the name and port are free

```
docker ps -a --filter "name=^steelspec-8b$"     # must print nothing
lsof -nP -iTCP:55432 -sTCP:LISTEN               # must print nothing
```

If **either** prints a row, stop. Do not remove or reuse what is there.

### 3. Run

Every step refuses unless `STEELSPEC_8B_CONFIRM=yes-disposable` is set, so a stray invocation
cannot reach a database by accident.

```
cd tests/integration/stage8b_harness
export STEELSPEC_8B_CONFIRM=yes-disposable
./00_preflight.sh          # creates the container; stops on any check
docker exec -i steelspec-8b psql -U postgres -d postgres -v ON_ERROR_STOP=1 \
  -c "set steelspec_8b.disposable = 'yes'" -f - < 01_schema.sql
./02_apply.sh              # applies the migration under review
docker exec -i steelspec-8b psql -U postgres -d postgres \
  -c "set steelspec_8b.disposable = 'yes'" -f - < 03_verify.sql
./10_concurrency.sh        # C1-C4
./20_c5_negative_control.sh  # C5, in its own database
```

### 3a. If preflight fails part-way

`00_preflight.sh` creates the container before it checks the rest. If it exits non-zero **after**
creation — most likely at the provenance read-back, if a Docker daemon ignored `--label` — the
container is **left running**, and its message says so. It is deliberately not removed
automatically: a script that removes a container on a failure path is a script that can remove
the wrong one.

To inspect it safely before deciding:

```
docker ps -a --filter "label=steelspec-8b=disposable"   # the one this harness made
docker inspect --format '{{.Config.Image}} {{index .Config.Labels "steelspec-8b"}}' steelspec-8b
docker logs steelspec-8b | tail -20
```

The **label is the identifier** — match on `label=steelspec-8b=disposable`, not on the name
alone. If the container carries that label and the `postgres:16` image, it is this harness's and
`./99_cleanup.sh` will remove it (it re-checks the label itself). If it does **not** carry the
label, `99_cleanup.sh` will refuse — and that refusal is the correct answer: inspect it and
remove it by hand only if you are sure it is yours.

Never `docker system prune`, `docker rm $(docker ps -aq)`, or a wildcard: those remove
containers this harness did not create, and they do it at the end of a failed run when nobody
is watching.

### 4. Interpret

Each scenario prints `PASS`, `FAIL` or `INCONCLUSIVE` with the evidence that decides it.
**`INCONCLUSIVE` is the correct answer whenever the harness cannot demonstrate that the two
sessions overlapped** — a scenario where the second session never waited proves nothing about
a lock, and is reported as inconclusive rather than passed. `10_concurrency.sh` therefore
times both sessions and requires the loser to have waited.

### 5. Clean up

```
./99_cleanup.sh
```

Removes `steelspec-8b` and nothing else.

## What the scenarios assert

**Contention is established by a MEASURED CONTROL, never by a fixed threshold.** Before C1 and
C2, the harness times one call of the same shape against a pair that **cannot** contend (a
different document of the same instance) — that is the cost of `docker exec`, connecting, and
one RPC on this machine under its current load. A contender is only held to have **waited** if
it exceeds that control by more than half the hold. Anything less is `INCONCLUSIVE`.

This is what stops a slow machine from reporting `PASS` for a function with no lock at all.

| # | Scenario | Permitted outcomes | Decided by |
|---|---|---|---|
| **C1** | competing **initial** decisions, same pair | one row, one head; loser `COEXISTENCE_REFUSED_DUPLICATE_INITIAL` | rows=1 ∧ heads=1 ∧ **loser exceeded the control** |
| **C2** | competing **corrections** of the same head | rows=2, one head; loser `COEXISTENCE_REFUSED_NOT_CURRENT_HEAD` | rows=2 ∧ heads=1 ∧ **loser exceeded the control** |
| **C3a** | a correction racing an initial decision, **same pair** | **ordering A** — correction first: late writer refused `COEXISTENCE_REFUSED_DUPLICATE_INITIAL`, rows 2, head 1. **ordering B** — initial first: the correction is admitted against the head it found, rows 2, head 1. **Two heads is FAIL.** | heads=1 ∧ the observed row count and code match exactly one ordering |
| **C3b** | **different documents** of one instance | both recorded, **2 independent heads**, the second writer **not** blocked | rows=3 ∧ heads=2 ∧ second writer `< hold/2` |
| **C4** | rollback releases the transaction-scoped lock | A rolls back, **B records**, rows=1 | B recorded ∧ rows=1 |
| **C5** | **negative control** — C1 with the lock removed | **two rows, two heads** | rows>1 under the same interleaving that gives C1 one row |

**Every scenario distinguishes four outcomes**, and no scenario converts one into another:

- **expected domain refusal** — the RPC's own `COEXISTENCE_REFUSED_*` code
- **unexpected SQL or connection failure** — a session that produced neither a decision nor a
  refusal is `INCONCLUSIVE`/`FAIL`, never read as a correct refusal
- **a recorded decision** — asserted from persisted rows, not from the response
- **an inconclusive interleaving** — reported as `INCONCLUSIVE` and **carried forward as
  unproven**

**C3a is the stated requirement; C3b is a different property.** C3b proves the lock is keyed on
the **pair** rather than the instance. It is not a substitute for C3a, and the two are separate
tests because they would fail for different reasons.

**C5 is the only scenario that can distinguish a working lock from a merely present one.** C1
passes whenever the sessions happen not to interleave; C5 removes the lock and asserts the race
reappears.

### Expected refusal codes

| Code | Raised when |
|---|---|
| `COEXISTENCE_REFUSED_DUPLICATE_INITIAL` | an initial decision arrives for a pair that already has a head |
| `COEXISTENCE_REFUSED_NOT_CURRENT_HEAD` | a supersession names anything but the current head — already superseded, another pair, or absent |
| `COEXISTENCE_REFUSED_NO_HEAD_TO_SUPERSEDE` | a supersession names a row when the pair has no decision at all |
| `COEXISTENCE_REFUSED_APPEND_ONLY` | an UPDATE or DELETE against the decision table |
| `VERIFY_FAILED_*` | `03_verify.sql` — a required invariant is violated; **psql exits non-zero** |

### Cleanup

`./99_cleanup.sh` removes `steelspec-8b` and nothing else: it verifies the container's image is
`postgres:16` and **refuses** if the name exists but the image differs. The per-scenario
databases (`c1db`, `c2db`, `c3adb`, `c3bdb`, `c4db`, `c5db`, and the control database) are
cluster-local and disappear with the container.

## Honest limits, stated here rather than discovered later

- 01–03 are **static and schema checks**, not concurrency proof. They verify that the SQL the
  harness runs is the SQL under review, and that the security properties the audit asked about
  hold in a real PostgreSQL. They do not test C1–C5.
- C5's variant differs from the migration **by exactly one statement**. The harness asserts
  that difference is one statement and no more, so the negative control cannot be an
  accidental rewrite.
- The harness cannot prove anything about the deployed Supabase instance: a local PostgreSQL 16
  with hand-created roles models it, and Supabase's own role attributes are the operator's
  live check.
