# M1.0.1 disposable PostgreSQL harness

These SQL files validate the corrected M1.0 clarification migration against a labelled,
throwaway PostgreSQL 17 container. They are **not** run by the normal test suite and never
touch Supabase or a shared database.

## Safety

- Use only a container carrying `label=steelspec-m101=disposable`.
- Unset `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` before running.
- The fixtures are synthetic UUIDs; no user data.

## Runbook (one-off container)

```bash
docker run -d --name steelspec-m101-pg --label steelspec-m101=disposable \
  -e POSTGRES_HOST_AUTH_METHOD=trust -p 127.0.0.1:55434:5432 postgres:17
CID=steelspec-m101-pg
MIG=supabase/migrations/20261105000000_m1_clarification_foundation.sql
H=tests/integration/m101_harness

# 1. Catalog / RLS / privilege verification
docker exec -i "$CID" psql -U postgres -d postgres -c "drop database if exists m101_apply" -c "create database m101_apply"
docker exec -i "$CID" psql -U postgres -d m101_apply -v ON_ERROR_STOP=1 -f - < "$H/01_schema.sql"
docker exec -i "$CID" psql -U postgres -d m101_apply -v ON_ERROR_STOP=1 -f - < "$MIG"
docker exec -i "$CID" psql -U postgres -d m101_apply -v ON_ERROR_STOP=1 -f - < "$H/03_verify.sql"

# 2. Evidence / single-answer / rollback / review / close / revoke / append-only
docker exec -i "$CID" psql -U postgres -d postgres -c "drop database if exists m101_behaviour" -c "create database m101_behaviour"
docker exec -i "$CID" psql -U postgres -d m101_behaviour -v ON_ERROR_STOP=1 -f - < "$H/01_schema.sql"
docker exec -i "$CID" psql -U postgres -d m101_behaviour -v ON_ERROR_STOP=1 -f - < "$MIG"
docker exec -i "$CID" psql -U postgres -d m101_behaviour -v ON_ERROR_STOP=1 -f - < "$H/02_fixtures.sql"
docker exec -i "$CID" psql -U postgres -d m101_behaviour -v ON_ERROR_STOP=1 -f - < "$H/04_behaviour.sql"
docker exec -i "$CID" psql -U postgres -d m101_behaviour -v ON_ERROR_STOP=1 -f - < "$H/05_relationships.sql"

# 3. Concurrent owner vs external response (exactly one accepted decision)
docker exec -i "$CID" psql -U postgres -d postgres -c "drop database if exists m101_concurrency" -c "create database m101_concurrency"
docker exec -i "$CID" psql -U postgres -d m101_concurrency -v ON_ERROR_STOP=1 -f - < "$H/01_schema.sql"
docker exec -i "$CID" psql -U postgres -d m101_concurrency -v ON_ERROR_STOP=1 -f - < "$MIG"
docker exec -i "$CID" psql -U postgres -d m101_concurrency -v ON_ERROR_STOP=1 -f - < "$H/02_fixtures.sql"
docker exec -i "$CID" psql -U postgres -d m101_concurrency -v ON_ERROR_STOP=1 -f - < "$H/06_concurrency_owner_link.sql" > /tmp/a.out 2>&1 & PA=$!
docker exec -i "$CID" psql -U postgres -d m101_concurrency -v ON_ERROR_STOP=1 -f - < "$H/07_concurrency_owner_path.sql" > /tmp/b.out 2>&1 & PB=$!
wait $PA; RA=$?; wait $PB; RB=$?
# exactly one of RA/RB is zero; count decisions = 1

# 4. Concurrent two different links (exactly one accepted decision)
docker exec -i "$CID" psql -U postgres -d postgres -c "drop database if exists m101_two_links" -c "create database m101_two_links"
docker exec -i "$CID" psql -U postgres -d m101_two_links -v ON_ERROR_STOP=1 -f - < "$H/01_schema.sql"
docker exec -i "$CID" psql -U postgres -d m101_two_links -v ON_ERROR_STOP=1 -f - < "$MIG"
docker exec -i "$CID" psql -U postgres -d m101_two_links -v ON_ERROR_STOP=1 -f - < "$H/02_fixtures.sql"
docker exec -i "$CID" psql -U postgres -d m101_two_links -v ON_ERROR_STOP=1 -f - < "$H/08_two_links_setup.sql"
docker exec -i "$CID" psql -U postgres -d m101_two_links -v ON_ERROR_STOP=1 -f - < "$H/09_two_links_a.sql" > /tmp/c.out 2>&1 & PC=$!
docker exec -i "$CID" psql -U postgres -d m101_two_links -v ON_ERROR_STOP=1 -f - < "$H/10_two_links_b.sql" > /tmp/d.out 2>&1 & PD=$!
wait $PC; RC=$?; wait $PD; RD=$?
# exactly one of RC/RD is zero; count decisions = 1
```

## Cleanup

```bash
docker rm -f steelspec-m101-pg
```
