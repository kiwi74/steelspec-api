# M67H6Q3 — Direct-psql read-only verification kit

**Status: repaired and locally validated. NOT RUN against the live database.**

This kit makes no live connection by itself. Running `02_run_probe.sh` or
`03_channel_test.sh` is the first live action and requires separate owner authorisation.
The kit does not apply M67H or M67H1, does not write to the database, does not use the
Supabase Management API, and never invokes the Supabase CLI link mode.

## What it proves

- The explicit libpq target is reachable over TLS with the owner's service/password files.
- One session/transaction reaches the intended database and role; read-only enforcement is
  on both at the transaction level and as the session default.
- The identity assertions below pass *before* `CAPTURE OK`.
- The schema and row fingerprints are recorded in a canonical, digested evidence document.
- A later run can be compared against the **stable** projection; volatile observation
  fields are recorded but never compared.

It does **not** prove that a write/lock migration will succeed, that the Management API
behaves equivalently, or that recovery is possible. The recovery waiver remains UNVERIFIED.

## Files

| File | Purpose |
|---|---|
| `lib.sh` | Shared guards; manifest integrity; target/identity assertions; hardened `run_psql`. |
| `00_preflight.sh` | Static checks only; no connection. |
| `01_probe.sql` | One `BEGIN TRANSACTION READ ONLY` probe; ends in `ROLLBACK`. |
| `02_run_probe.sh` | `capture` a canonical baseline; `verify` a later run against it. |
| `03_channel_test.sql` / `.sh` | One-session/read-only/TLS channel test. |
| `evidence_tool.py` | Canonical evidence, identity, strict config parsing, redaction. Offline. |
| `manifest.sh` | Regenerate/verify `manifest.sha256`. |
| `selftest.sh` | Offline positive/negative tests; never connects. |
| `test_evidence_tool.py` | Offline unit tests for `evidence_tool.py`. |

## Trust anchor — read this before any live run

`manifest.sha256` lists every executed file. Every entry point verifies its own hash and
`lib.sh` before sourcing, and `preflight_all` verifies the complete manifest before any
connection. The manifest cannot prove its own authenticity: anyone who can rewrite the kit
can rewrite the manifest. The anchor must live outside this tree.

1. Run `./manifest.sh write` after any kit change. It prints the manifest's own SHA-256.
2. Record that digest in the change record.
3. Export it for every live run:

   ```bash
   export M67H6Q3_EXPECTED_MANIFEST_SHA=<64 lowercase hex from the change record>
   ```

Live modes refuse when the variable is unset or does not match. `00_preflight.sh` prints
the digest but does not require the anchor because it makes no connection.

The kit directory must contain exactly the manifest's required files plus
`manifest.sha256`. Any extra file (including `.DS_Store`) is refused; remove Finder
artifacts before running.

## Owner setup (never paste a secret into chat)

1. **Supabase CA certificate.** Download the project CA certificate from the Supabase
   dashboard (Database settings → SSL configuration) and save it outside this repository,
   for example `/Users/chad/.steelspec/m67h/prod-ca-2021.crt`. A certificate is not a secret.
   The kit requires an absolute path to a regular, non-symlink file, owned by you, not
   group/world writable, in a non-writable parent directory, with no ACL. The current
   contents are hashed into the evidence; optionally pin them with
   `M67H6Q3_EXPECTED_CA_SHA256`.

2. **Service file.** Create or edit `~/.pg_service.conf` (mode 0600) or another absolute
   path supplied as `M67H6Q3_SERVICEFILE`. Use the **direct** host (IPv6) or the **session
   pooler** (IPv4, port 5432). Never use the transaction pooler (port 6543).

   Direct form:

   ```
   [m67h_live]
   host=db.<the-project-ref>.supabase.co
   port=5432
   dbname=postgres
   user=postgres
   sslmode=verify-full
   sslrootcert=/Users/chad/.steelspec/m67h/prod-ca-2021.crt
   ```

   Session-pooler form:

   ```
   [m67h_live]
   host=aws-0-<region>.pooler.supabase.com
   port=5432
   dbname=postgres
   user=postgres.<the-project-ref>
   sslmode=verify-full
   sslrootcert=/Users/chad/.steelspec/m67h/prod-ca-2021.crt
   ```

   The parser accepts only `name=value` lines in named sections. It refuses `[DEFAULT]`,
   the `:` delimiter, uppercase keys, duplicates, interpolation, and any key outside
   `host`, `port`, `dbname`, `user`, `sslmode`, `sslrootcert`. Validation and the target
   assertion use the same parser, so what was checked is what libpq reads.

   Do not type the project ref from memory; copy it from the Supabase dashboard. The kit
   derives the expected ref from the repository `.env` and compares a 12-hex fingerprint;
   it also records full host/user/ref SHA-256 fingerprints in the evidence and compares
   them on verify.

3. **Password file.** Create or edit `~/.pgpass` (mode 0600), or another absolute path
   supplied as `M67H6Q3_PASSFILE`, one line:

   ```
   <host>:5432:postgres:<user>:<password>
   ```

   For the session pooler, `<user>` is `postgres.<the-project-ref>`. The password is never
   printed by this kit and must never be pasted into chat, an issue, or a commit.
   The passfile must contain exactly one data line, with no wildcard host/user and no
   placeholder.

4. **Environment.** Use only `M67H6Q3_*` variables for configuration. Ambient `PG*`,
   `PGSERVICEFILE`, `PGPASSFILE`, `PGSERVICE`, `DATABASE_URL`, `SUPABASE_*`, `PYTHONPATH`,
   `PERL5LIB`, `OPENSSL_CONF`, `BASH_ENV`, `ENV`, `LD_PRELOAD` and `DYLD_*` are refused.
   The kit builds the psql child environment itself: `PGSERVICE`, the two file paths,
   `PGSSLMODE=verify-full`, `PGTARGETSESSIONATTRS=read-write`, `PGOPTIONS=-c
   default_transaction_read_only=on`, `PGAPPNAME=m67h6q3_probe`, `PGCONNECT_TIMEOUT=15`.

5. **Interpreter.** Python 3.11 or newer at an approved absolute path
   (`/opt/homebrew/bin/python3`, `/usr/local/bin/python3`, or `/usr/bin/python3`). It is
   run with `-I -S -P -B -X utf8=1`; the kit refuses a runtime that does not confirm
   isolated/no-site/safe-path/no-user-site. psql is resolved from approved absolute paths
   only (Homebrew libpq preferred) and must be PostgreSQL 17 or newer.

6. **Static preflight** (no connection):

   ```bash
   M67H6Q3_PGSERVICE=m67h_live \
     /bin/bash /Users/chad/Downloads/steelspec-api/tests/integration/m67h6q3_kit/00_preflight.sh
   ```

   It must print `PREFLIGHT OK`. Record the printed `kit manifest sha256`.

## Live read-only run (requires separate authorisation)

Capture the baseline once, in a maintenance/quiet window:

```bash
M67H6Q3_PGSERVICE=m67h_live \
M67H6Q3_EXPECTED_MANIFEST_SHA=<recorded manifest digest> \
  /bin/bash /Users/chad/Downloads/steelspec-api/tests/integration/m67h6q3_kit/02_run_probe.sh capture
```

Before `CAPTURE OK`, the kit asserts:

- `current_database()` is `postgres`;
- `current_user` and `session_user` are the configured expected role (`postgres` by
  default; override only with `M67H6Q3_EXPECTED_ROLE`);
- `current_setting('role')` is `none`;
- `pg_is_in_recovery()` is `false`;
- `transaction_read_only` and `default_transaction_read_only` are `on`;
- `system_identifier` is present, numeric and read **in the same transaction** via
  `pg_catalog.pg_control_system()`; if the role cannot execute it, the probe fails and
  nothing is reported as captured;
- the backend TLS version is `TLSv1.2` or `TLSv1.3`;
- the target kind/host/user/ref fingerprints match the service file and expected ref.

Optionally pin `M67H6Q3_EXPECTED_SYSTEM_IDENTIFIER` (digits) to require an exact cluster
identifier.

The kit prints the evidence directory, the baseline path, its file SHA-256 and its
`STABLE_SHA256`. Record both digests (and the manifest digest) in the change record. It
does not print the ref, host, user, database password, or baseline contents.

Later, verify a fresh read-only run against the recorded baseline:

```bash
M67H6Q3_PGSERVICE=m67h_live \
M67H6Q3_EXPECTED_MANIFEST_SHA=<recorded manifest digest> \
M67H6Q3_EXPECTED_BASELINE_SHA256=<recorded baseline file digest> \
  /bin/bash /Users/chad/Downloads/steelspec-api/tests/integration/m67h6q3_kit/02_run_probe.sh verify \
  /abs/path/to/baseline.json
```

`M67H6Q3_EXPECTED_BASELINE_SHA256` is optional but strongly recommended: without it,
verify proves that the baseline file matches its own sidecar, not that it is the file you
recorded. `M67H6Q3_EXPECTED_STABLE_SHA256` is also accepted.

Channel-only test (no M67H, no table writes):

```bash
M67H6Q3_PGSERVICE=m67h_live \
M67H6Q3_EXPECTED_MANIFEST_SHA=<recorded manifest digest> \
  /bin/bash /Users/chad/Downloads/steelspec-api/tests/integration/m67h6q3_kit/03_channel_test.sh
```

Expected: `CHANNEL TEST OK` with a stable PID, `read_only=on`, `default_read_only=on`,
`recovery=false`, `ssl=true`, and `tls=TLSv1.2` or `TLSv1.3`.

## Canonical evidence format (`m67h6q3-baseline/1`)

The document is canonical JSON (sorted keys, no optional whitespace, ASCII escapes, no
floats, no duplicate keys) followed by exactly one LF. `baseline.json.sha256` contains the
SHA-256 of those exact bytes. `stable_sha256` is the SHA-256 of the canonical `stable`
subtree.

- **Stable** (compared): serialization settings; database recovery/read-only state;
  database OID; TLS facts; target kind and full host/user/ref/CA fingerprints; relations,
  columns, constraints, indexes, triggers, functions and privileges; per-table row counts,
  digests and row-shape signatures.
- **Observation** (recorded, never compared): capture timestamp, session/lock counts,
  prepared transactions, replication slots, application name, system-identifier status,
  the kit manifest digest, and the probe SQL digest.

Verify performs three independent checks: (a) the sidecar digest matches the exact file
bytes; (b) the embedded `stable_sha256` matches the recomputed stable subtree; (c) the
current stable digest matches the baseline's. Identity is a separate precondition and must
match exactly.

**The digest is unkeyed.** It detects accidental change; it is not a signature. Only the
digest recorded outside this kit makes forgery detectable.

Row digests use `row_to_json` textual serialization and MD5 as a change detector. The
document itself is SHA-256. A schema change (for example M67H adding columns to
`connection_review_items`) changes the row text and is reported as
`ROW_DIGEST_SCHEMA_CHANGED`, not as a content change; capture a new baseline after any
migration or PostgreSQL major upgrade.

## Evidence and privacy

- Evidence is written under `/tmp/m67h6q3-evidence.<UTC-stamp>.<nonce>/` (mode 0700, files
  0600). `M67H6Q3_EVIDENCE_ROOT` may move it, but it must be absolute, outside the
  repository and home root, and free of `..`.
- The probe returns only counts, OIDs, catalog definitions, one-way digests, TLS facts and
  the cluster identifier. It does not return row content, customer text, drawing data,
  credentials or connection strings.
- psql stderr is captured into 0600 files and then redacted for the service host, user and
  project ref. Connection failures can still leave other diagnostic text; review before
  sharing evidence.
- `system_identifier` is an exact cluster identity and correlates evidence across runs. It
  is not secret, but treat the evidence directory as sensitive.

## Stop conditions

Stop and do not retry on:

- any preflight refusal (tracing, ambient `PG*`, manifest/entry hash, manifest anchor,
  service target, ref fingerprint, TLS, file permissions, ACL, unexpected kit file);
- any connection failure or unexpected SQLSTATE;
- any identity assertion failure (database, role, session role, `role`, recovery,
  read-only defaults, system identifier, TLS version);
- a PID change within the channel test, or `ssl` not true;
- a baseline sidecar/anchor mismatch or a stable-projection mismatch in `verify` (do not
  "refresh" a recorded baseline inside this run);
- any evidence of a write, DDL, credential exposure, or ambient link use.

## What remains unverified

- The live explicit channel has never been exercised by this repaired kit.
- `system_identifier` may be unavailable to the `postgres` role; the kit then refuses and
  produces no baseline. This is intentional.
- `system_identifier` is not a replica discriminator; `pg_is_in_recovery()` is the
  replica check. A physical clone can share the identifier.
- Under the session pooler, backend `pg_stat_ssl` proves the pooler→backend leg; the
  client→pooler leg is covered by `verify-full` and the CA pin, not by `pg_stat_ssl`.
- Credential and CA files are opened `O_NOFOLLOW` and checked on the same descriptor by
  the validator; libpq reopens them for the connection. The external manifest anchor, the
  file permissions and the 0700 evidence directory are the durable controls.
- The row digest is a change detector, not a cryptographic commitment.
- The kit uses macOS absolute tool paths and BSD `stat`; it fails closed on other systems.
- This kit is not engineering approval or fabrication readiness.
