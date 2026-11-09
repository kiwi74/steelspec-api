# Stage 8C.1 — Real PostgREST Integration Harness

**Proves** that `app/engineering_data/review_instance_coexistence_repository.py` works against a
REAL `supabase`/`postgrest` client talking to a REAL PostgREST server — the parameter names, the
returned JSON, the refusal code carried back from a plpgsql `RAISE`, the absence of the store, and
the fact that a broken connection is not reported as a domain refusal.

**Stage 8B proved the SQL.** It could not prove this: a `postgres:16` container speaks the wire
protocol, not HTTP, and every existing Stage 8B test substitutes a hand-written fake for the
client. A fake repeats the assumption back; only a real server can establish it.

## What this harness never touches

- **No production, shared Supabase, staging or Sarsfield.** Both REST servers bind loopback only,
  both databases live inside the throwaway container Stage 8B created, and the pytest fixture
  refuses any non-loopback URL.
- **No production credential.** The PostgreSQL credential is the synthetic one Stage 8B's
  preflight used. The repository's `.env` is never read, and `app.supabase_client` is never
  imported by the test.
- **No Stage 8B evidence.** It creates two NEW databases and leaves `c1db`–`c5db` alone.
- **No change to `steelspec-8b`.** The REST servers reach it over its already-published port via
  `host.docker.internal`; no network is attached to it and nothing about it is reconfigured.
- **No `latest` tag.** `latest` is refused; the image is pinned, because the absent-table code
  the test asserts on (`PGRST205`) is release-dependent.

## Files

| File | What it is |
|---|---|
| `00_preflight.sh` | Refuses unless the target is disposable, the REST image is pinned, the two databases do not exist, and a container can reach PostgreSQL. Generates the synthetic JWT secret |
| `01_environment.sh` | Creates `c8c1db` (schema + pinned migration) and `c8c1bare` (schema only), starts both REST servers, mints the service token |
| `02_mint_service_jwt.py` | Mints an HS256 token with `role: service_role`. Standard library only; never prints the secret or the token |
| `99_cleanup.sh` | Removes only the two REST containers and the two 8C.1 databases, each after re-reading its label and image |

The test itself is `tests/test_real_world_stage8c1_coexistence_rpc_integration.py`.

## Runbook

```
cd tests/integration/stage8c1_rest_harness
export STEELSPEC_8C1_CONFIRM=yes-disposable
export DOCKER_HOST=unix:///Users/chad/.colima/default/docker.sock   # Colima, not the stale default socket
export DOCKER_CONFIG=/tmp/steelspec-8b-run.TdwxzO

./00_preflight.sh          # passes if the environment gate holds; prints the run directory
./01_environment.sh        # creates databases, starts REST servers, mints the token
source "$STEELSPEC_8C1_RUN_DIR/env.sh"   # exports the two URLs and the token (never printed)

cd ../../..
.venv/bin/python -m pytest tests/test_real_world_stage8c1_coexistence_rpc_integration.py -v
```

## The databases

| Database | Contents | Why |
|---|---|---|
| `c8c1db` | `01_schema.sql` **and both pinned migrations, applied in order** | The migrated surface: one function, one table, one write route. The 8C.2 migration replaces that function so its returned JSON carries `rationale` |
| `c8c1bare` | `01_schema.sql` only — **never any migration** | What a deployment without the migration looks like on the REST surface |

`01_schema.sql` is Stage 8B's own file, read in place and never copied or edited.

**One initial decision per environment.** The pair may receive exactly one INITIAL decision, so
the suite writes it once and shares it; `00_preflight.sh` therefore REFUSES a database that
already exists rather than dropping it. Re-running means cleaning up deliberately and starting
again — the refusal is the correct answer, not an obstacle.

## Clean up

```
./99_cleanup.sh
```

Removes the two REST containers and the two 8C.1 databases, and nothing else. On any failure,
do not run it: the diagnostic state is worth more than the tidiness.

## Why the test builds the client at `/` and not through `create_client`

`supabase.create_client(url, key)` constructs `SyncPostgrestClient(f"{url}/rest/v1", …)`. That
`/rest/v1` prefix is Supabase's Kong gateway prefix and is stripped before PostgREST sees the
request — a bare PostgREST server is served at the root, so the wrapper would send
`POST /rest/v1/rpc/…` and get a 404 that says nothing about the function. The test therefore
builds the SAME client class at the root, which is what makes the first run of this harness fail
loudly rather than silently measure the wrong thing. No proxy is used, because a proxy between
the client and PostgREST could distort exactly the error mapping the test measures.

## What an absent relation actually looks like

This PostgREST release answers a missing relation with HTTP 404 and PostgreSQL's **own** code,
naming the relation — it does not answer from a schema cache, so its `PGRST205` code is not what
comes back here:

```
HTTP 404
{"code":"42P01","details":null,"hint":null,"message":"relation \"public.review_instance_coexistence_decisions\" does not exist"}
```

`PGRST205` and the `schema cache` text are still recognised, and are still covered by the offline
unit test. `42P01` is recognised **only when the error names the coexistence decision table**,
because the code on its own means "no such table" for any table anywhere; the negative is proved
with a real error about a different missing relation. Both facts were measured against the running
server, not assumed.

## Honest limits

- The token is synthetic and confers nothing outside this loopback server. It reaches the REST
  container through an env FILE rather than `-e`, so it is not in any process argument — but a
  `docker inspect` can still read it from the running container. That exposure is accepted for a
  local disposable run and is stated rather than glossed.
- These tests establish nothing about a real deployment: whether the migration is applied there,
  whether the roles and grants match Supabase's, or anything at a request layer — which does not
  exist yet (Stage 8C found no production caller).
- `PGRST205` is the absent-table code for the pinned PostgREST release. A different major version
  could report the absence differently; that is why the image is pinned and why the repository's
  own `schema cache` fallback matters.
