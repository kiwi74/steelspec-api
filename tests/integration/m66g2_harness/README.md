# M66G3 — Disposable PostgreSQL guard checks for M66F

**Disposable only.** Nothing here may run against a shared, staging or production database.
The scripts create roles, tables and synthetic decision rows; the guard matrix ends in
`ROLLBACK`, so no decision row it creates survives.

This harness answers the question the offline tests cannot: **does the corrected M66F insert
guard actually refuse the rows the migration claims to refuse, when a direct writer bypasses the
application?** It reproduces the M66G1 legacy-governing defect, proves the correction, proves
the project/member/token/catalogue-binding checks, and proves the unique-key backstops.

## Files

| File | What it is |
|---|---|
| `01_prereq.sql` | Synthetic `service_role`/`anon`/`authenticated`, the **live-faithful** prerequisite tables (`drawings` has `drawing_set_id` and **no** `project_id`; `drawing_sets` carries `project_id`), and two projects / two sets / three drawings / two documents / six members. Committed. |
| `02_guard_checks.sql` | One transaction containing 32 probes (7 allowed, 25 refused), an assertion that every outcome matches the allowed set, then `ROLLBACK`. |

## Runbook

Use a throwaway container. The commands below use a synthetic password and a loopback-only
port; substitute your own values if needed.

```sh
docker run -d --name steelspec-m66g2-check \
  -e POSTGRES_PASSWORD=synthetic-not-a-credential \
  -e POSTGRES_DB=m66g2_check \
  -p 127.0.0.1:55444:5432 postgres:16

# 1. prerequisite schema and synthetic fixtures
docker cp tests/integration/m66g2_harness/01_prereq.sql \
  steelspec-m66g2-check:/tmp/01_prereq.sql
docker exec steelspec-m66g2-check \
  psql -U postgres -d m66g2_check -v ON_ERROR_STOP=1 -f /tmp/01_prereq.sql

# 2. J63E1 (unmodified), then the corrected M66F
docker cp supabase/migrations/20261009000000_j63e1_member_section_decisions.sql \
  steelspec-m66g2-check:/tmp/j63e1.sql
docker exec steelspec-m66g2-check \
  psql -U postgres -d m66g2_check -v ON_ERROR_STOP=1 -f /tmp/j63e1.sql

docker cp supabase/migrations/20261023000000_m66f_member_section_decision_lifecycle.sql \
  steelspec-m66g2-check:/tmp/m66f.sql
docker exec steelspec-m66g2-check sh -c 'sha256sum /tmp/m66f.sql'
docker exec steelspec-m66g2-check \
  psql -U postgres -d m66g2_check -v ON_ERROR_STOP=1 -f /tmp/m66f.sql

# 3. the guard matrix (fails if any probe's outcome is wrong; rolls back)
docker cp tests/integration/m66g2_harness/02_guard_checks.sql \
  steelspec-m66g2-check:/tmp/02_guard_checks.sql
docker exec steelspec-m66g2-check \
  psql -U postgres -d m66g2_check -f /tmp/02_guard_checks.sql

# 4. remove only the container this runbook created
docker rm -f steelspec-m66g2-check
```

## Checksum pin

The corrected migration this harness was written against:

```
08782eac6786cebdfdf8782cc0969866d138dc256b29155fe81f3f3f87cc3017
```

If the migration changes, re-read `02_guard_checks.sql` before trusting it — the probes are
written against this exact guard.

## Expected result

`02_guard_checks.sql` prints 32 result rows (7 `ALLOWED`, 25 `REFUSED`) and then rolls back.
The two defensive probes (`missing_drawing_set_refused`, `missing_drawing_project_refused`)
drop the live FKs inside the transaction to reach branches the live schema prevents; the
`ROLLBACK` restores them.
If any expected refusal is allowed — in particular
`legacy_older_revision_supersession_refused` or `v1_with_member_scope_bypass_refused` — the
`DO` block raises and `psql` exits non-zero.

## What it never does

- No Supabase URL, Railway host, token or secret.
- No real Selby, Sarsfield or A006 identifier or decision. All ids are synthetic.
- No mutation of an applied migration. J63E1 and M66F are applied from the repository
  unmodified; the guard matrix only inserts and rolls back.
- No commit, push, deployment or live privilege change.
