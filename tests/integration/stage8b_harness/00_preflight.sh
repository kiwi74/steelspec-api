#!/usr/bin/env bash
# Stage 8B harness — PREFLIGHT. Refuses to proceed unless this environment is disposable.
#
# The refusal is the point. Everything downstream creates roles, a schema and rows, applies a
# migration and deletes a container; none of that may happen against anything that is not a
# container this script made.
set -euo pipefail

CONTAINER="steelspec-8b"
PORT="${STEELSPEC_8B_PORT:-55432}"
PASSWORD="synthetic-not-a-credential"

HARNESS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${HARNESS_DIR}/../../.." && pwd)"
MIGRATION="${REPO_ROOT}/supabase/migrations/20261018000000_8b_review_instance_coexistence.sql"

#: The digest this harness was written against. If the migration changes, the harness must be
#: re-read before it is trusted — a harness that silently tests a different file proves
#: nothing about the one under review.
EXPECTED_SHA256="607d519a8e42e8ebad0141a4de83a4beb563d08bfa4a84da67821e485f81b280"

fail() { printf '\nSTOPPED: %s\n' "$*" >&2; exit 1; }
note() { printf '  %s\n' "$*"; }

echo "=== Stage 8B preflight ==="

# ---- 1. explicit disposable confirmation -----------------------------------------------
if [ "${STEELSPEC_8B_CONFIRM:-}" != "yes-disposable" ]; then
  fail "refusing to run without STEELSPEC_8B_CONFIRM=yes-disposable.

This harness creates roles, a schema and rows, applies a migration and removes a container.
Set the variable only when the target really is a throwaway database:

    export STEELSPEC_8B_CONFIRM=yes-disposable"
fi
note "disposable confirmation present"

# ---- 2. Docker, and a daemon that answers ----------------------------------------------
command -v docker >/dev/null 2>&1 || fail "docker is not on PATH"
if ! docker info >/dev/null 2>&1; then
  fail "no Docker daemon is reachable. Start one first — 'colima start' or Docker Desktop.

This harness does not start it: a container runtime is a machine-level service, and starting
one is the operator's decision, not a test's."
fi
note "docker daemon reachable"

# ---- 3. the container name must be free -------------------------------------------------
if [ -n "$(docker ps -a --filter "name=^${CONTAINER}$" --format '{{.Names}}')" ]; then
  fail "a container named ${CONTAINER} already exists. This script will not remove or reuse
it — inspect it and choose a different name via STEELSPEC_8B_CONTAINER if it is yours."
fi
note "container name ${CONTAINER} is free"

# ---- 4. the port must be free ------------------------------------------------------------
if lsof -nP -iTCP:"${PORT}" -sTCP:LISTEN >/dev/null 2>&1; then
  fail "port ${PORT} is already listening. Set STEELSPEC_8B_PORT to a free port."
fi
note "port ${PORT} is free"

# ---- 5. the migration under review must be the one this harness was written for ----------
[ -f "${MIGRATION}" ] || fail "the Stage 8B migration is not at ${MIGRATION}"
ACTUAL_SHA256="$(shasum -a 256 "${MIGRATION}" | awk '{print $1}')"
if [ "${ACTUAL_SHA256}" != "${EXPECTED_SHA256}" ]; then
  fail "the migration on disk does not match the one this harness was written against.

  expected ${EXPECTED_SHA256}
  actual   ${ACTUAL_SHA256}

Re-read the migration, re-check every assertion in 03_verify.sql and 10_concurrency.sh
against it, update EXPECTED_SHA256 here, and only then run this harness. A harness that
tests a different file proves nothing about the file under review."
fi
note "migration digest matches: ${ACTUAL_SHA256}"

# ---- 6. create the container -------------------------------------------------------------
# THE PROVENANCE LABEL. Set here, at creation, and checked by EVERY script that targets or
# removes this container. It is what distinguishes a container this harness made from one that
# merely shares a name or an image — and `docker rm` is the operation that most needs it.
docker run --rm -d \
  --name "${CONTAINER}" \
  --label "steelspec-8b=disposable" \
  -e POSTGRES_PASSWORD="${PASSWORD}" \
  -p "127.0.0.1:${PORT}:5432" \
  postgres:16 >/dev/null
note "container ${CONTAINER} created on 127.0.0.1:${PORT}"

# ---- 7. wait for it to accept connections ------------------------------------------------
printf '  waiting for postgres'
for _ in $(seq 1 60); do
  if docker exec "${CONTAINER}" pg_isready -U postgres >/dev/null 2>&1; then
    printf '\n'; note "postgres is accepting connections"; break
  fi
  printf '.'; sleep 1
done
# PROVE THE LABEL LANDED. If a Docker daemon ignored `--label`, every later script would fail
# at its provenance check with a confusing message; failing here names the real cause.
CREATED_LABEL="$(docker inspect \
  --format '{{index .Config.Labels "steelspec-8b"}}' "${CONTAINER}" 2>/dev/null || true)"
[ "${CREATED_LABEL}" = "disposable" ] || fail "the container was created WITHOUT the
provenance label (read back '${CREATED_LABEL:-<none>}'). Every script that targets this
container checks that label, so none of them would run. Remove it and retry:
    docker rm -f ${CONTAINER}"
note "provenance label set: steelspec-8b=disposable"

docker exec "${CONTAINER}" pg_isready -U postgres >/dev/null 2>&1 \
  || fail "postgres did not become ready; the container '${CONTAINER}' is left running for
inspection. Remove it with: docker rm -f ${CONTAINER}"

echo
echo "preflight complete. Next:"
echo "  docker exec -i ${CONTAINER} psql -U postgres -d postgres -v ON_ERROR_STOP=1 \\"
echo "    -c \"set steelspec_8b.disposable = 'yes'\" -f - < 01_schema.sql"
echo "  ./02_apply.sh"
echo "  docker exec -i ${CONTAINER} psql -U postgres -d postgres \\"
echo "    -c \"set steelspec_8b.disposable = 'yes'\" -f - < 03_verify.sql"
