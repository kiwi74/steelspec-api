#!/usr/bin/env bash
# Stage 8C.1 — ENVIRONMENT. Creates the two databases, starts the two PINNED REST servers, and
# mints the synthetic service token.
#
# Every destructive step re-establishes WHICH resource it is about to act on. The container is
# identified by image AND provenance label AND port binding immediately before each operation —
# never by a name alone, because the name is operator-supplied.
set -euo pipefail

CONTAINER="${STEELSPEC_8B_CONTAINER:-steelspec-8b}"
PG_PORT="${STEELSPEC_8C1_PG_PORT:-55432}"
REST_NAME="${STEELSPEC_8C1_REST_NAME:-steelspec-8c1-rest}"
BARE_NAME="${STEELSPEC_8C1_BARE_NAME:-steelspec-8c1-rest-bare}"
REST_PORT="${STEELSPEC_8C1_REST_PORT:-55433}"
BARE_PORT="${STEELSPEC_8C1_BARE_PORT:-55434}"
DB="c8c1db"
BARE_DB="c8c1bare"
POSTGREST_IMAGE="postgrest/postgrest:v12.2.12"
PG_SUPERUSER="postgres"
PG_PASSWORD="synthetic-not-a-credential"

HARNESS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${HARNESS_DIR}/../../.." && pwd)"
STAGE8B_DIR="${REPO_ROOT}/tests/integration/stage8b_harness"
MIGRATION_DIR="${REPO_ROOT}/supabase/migrations"
#: Applied IN ORDER, each pinned to the digest it was read against. Order is not cosmetic: the
#: second migration replaces the write function the first defines, and the return shape the
#: tests assert on is the second's.
MIGRATION_PINS=(
  "20261018000000_8b_review_instance_coexistence.sql:607d519a8e42e8ebad0141a4de83a4beb563d08bfa4a84da67821e485f81b280"
  "20261019000000_8c2_coexistence_rationale_in_return.sql:78c41b8775d0ed8c521af647c2b9e264b3bf46aa63a3bb157c181ccee06a8200"
)

RUN_DIR="${STEELSPEC_8C1_RUN_DIR:-}"
[ -n "${RUN_DIR}" ] && [ -d "${RUN_DIR}" ] || {
  echo "STOPPED: no run directory. Run ./00_preflight.sh first, or set STEELSPEC_8C1_RUN_DIR." >&2
  exit 1; }
SECRET_FILE="${RUN_DIR}/jwt_secret"
REST_ENV_FILE="${RUN_DIR}/postgrest.env"
BARE_ENV_FILE="${RUN_DIR}/postgrest-bare.env"
TOKEN_FILE="${RUN_DIR}/service.jwt"
ENV_SH="${RUN_DIR}/env.sh"

fail() { printf '\nSTOPPED: %s\n' "$*" >&2; exit 1; }
note() { printf '  %s\n' "$*"; }

# --------------------------------------------------------------------------------------
# THE GUARD. Called before EVERY destructive operation in this file.
# --------------------------------------------------------------------------------------
require_disposable_container() {
  [ "${STEELSPEC_8C1_CONFIRM:-}" = "yes-disposable" ] \
    || fail "refusing: set STEELSPEC_8C1_CONFIRM=yes-disposable"
  local image label port
  image="$(docker inspect --format '{{.Config.Image}}' "${CONTAINER}" 2>/dev/null || true)"
  [ "${image}" = "postgres:16" ] || fail "${CONTAINER} runs '${image:-<unreadable>}', not postgres:16."
  label="$(docker inspect --format '{{index .Config.Labels "steelspec-8b"}}' "${CONTAINER}" 2>/dev/null || true)"
  [ "${label}" = "disposable" ] || fail "${CONTAINER} lacks the provenance label (read '${label:-<none>}')."
  port="$(docker inspect \
    --format '{{range $p, $b := .HostConfig.PortBindings}}{{if eq $p "5432/tcp"}}{{range $b}}{{.HostPort}}{{end}}{{end}}{{end}}' \
    "${CONTAINER}" 2>/dev/null || true)"
  [ "${port}" = "${PG_PORT}" ] || fail "${CONTAINER} publishes '${port:-<none>}' for 5432, not ${PG_PORT}."
  docker exec "${CONTAINER}" pg_isready -U "${PG_SUPERUSER}" >/dev/null 2>&1 \
    || fail "${CONTAINER} is not accepting connections."
}

# Each digest is re-read from the FILE, immediately before its apply — not trusted from preflight.
# A file that changed between the two, or between two applies, stops the run here.
apply_pinned_migrations() {
  local pin name expected path actual
  for pin in "${MIGRATION_PINS[@]}"; do
    name="${pin%%:*}"; expected="${pin##*:}"
    path="${MIGRATION_DIR}/${name}"
    require_disposable_container
    [ -f "${path}" ] || fail "the migration is not at ${path}"
    actual="$(shasum -a 256 "${path}" | awk '{print $1}')"
    [ "${actual}" = "${expected}" ] || fail "the migration changed (${actual}); refusing to apply ${name}."
    docker exec -i "${CONTAINER}" psql -U "${PG_SUPERUSER}" -d "${DB}" -q -v ON_ERROR_STOP=1 \
      -f - < "${path}" >/dev/null
    note "applied ${name} (${actual:0:12}…)"
  done
}

psql_as() { docker exec -i "${CONTAINER}" psql -U "${PG_SUPERUSER}" -d "$1" -q -v ON_ERROR_STOP=1 "${@:2}"; }

echo "=== Stage 8C.1 environment ==="
require_disposable_container
note "container identity re-verified"

for db in "${DB}" "${BARE_DB}"; do
  EXISTS="$(docker exec "${CONTAINER}" psql -U "${PG_SUPERUSER}" -d postgres -tAc \
    "select count(*) from pg_database where datname = '${db}';")"
  [ "${EXISTS}" = "0" ] || fail "database ${db} already exists; this harness will not drop it."
done

# ---- 1. the migrated database ------------------------------------------------------------
# 01_schema.sql is the Stage 8B harness's own file, READ here and never copied or edited. It
# carries a session guard, so the variable is set in the SAME psql invocation that runs it.
require_disposable_container
docker exec "${CONTAINER}" psql -U "${PG_SUPERUSER}" -d postgres -tAc "create database ${DB};" >/dev/null
docker exec -i "${CONTAINER}" psql -U "${PG_SUPERUSER}" -d "${DB}" -q -v ON_ERROR_STOP=1 \
  -c "set steelspec_8b.disposable = 'yes'" -f - < "${STAGE8B_DIR}/01_schema.sql" >/dev/null
note "created ${DB} and applied 01_schema.sql (synthetic fixtures; roles already exist)"

apply_pinned_migrations

# ---- 2. the UNMIGRATED database, for the absent-store assertion ---------------------------
# 01_schema.sql only. No table, no function: this is what a deployment without the migration
# looks like on the REST surface.
require_disposable_container
docker exec "${CONTAINER}" psql -U "${PG_SUPERUSER}" -d postgres -tAc "create database ${BARE_DB};" >/dev/null
docker exec -i "${CONTAINER}" psql -U "${PG_SUPERUSER}" -d "${BARE_DB}" -q -v ON_ERROR_STOP=1 \
  -c "set steelspec_8b.disposable = 'yes'" -f - < "${STAGE8B_DIR}/01_schema.sql" >/dev/null
note "created ${BARE_DB} with 01_schema.sql only (no migration)"

# ---- 3. the REST server image, pinned -----------------------------------------------------
if ! docker image inspect "${POSTGREST_IMAGE}" >/dev/null 2>&1; then
  echo "  pulling ${POSTGREST_IMAGE} (pinned; never 'latest')"
  docker pull "${POSTGREST_IMAGE}" >/dev/null || fail "could not pull ${POSTGREST_IMAGE}"
fi
IMAGE_DIGEST="$(docker image inspect --format '{{index .RepoDigests 0}}' "${POSTGREST_IMAGE}" 2>/dev/null || echo '<no repo digest>')"
note "REST image ${POSTGREST_IMAGE} → ${IMAGE_DIGEST}"

# ---- 4. the two REST servers --------------------------------------------------------------
# THE SECRET REACHES THE CONTAINER THROUGH AN ENV FILE, not `-e`: an `-e` value is visible in
# the process arguments. The file is 0600 and lives outside the repository. Stated plainly: a
# `docker inspect` CAN still read the variable inside the running container — it is a synthetic
# secret for a local disposable run, and that is the residual exposure.
( umask 077
  {
    echo "PGRST_DB_URI=postgres://${PG_SUPERUSER}:${PG_PASSWORD}@host.docker.internal:${PG_PORT}/${DB}"
    echo "PGRST_DB_SCHEMAS=public"
    echo "PGRST_DB_ANON_ROLE=anon"
    echo "PGRST_JWT_SECRET=$(cat "${SECRET_FILE}")"
    echo "PGRST_SERVER_PORT=3000"
  } > "${REST_ENV_FILE}"
  {
    echo "PGRST_DB_URI=postgres://${PG_SUPERUSER}:${PG_PASSWORD}@host.docker.internal:${PG_PORT}/${BARE_DB}"
    echo "PGRST_DB_SCHEMAS=public"
    echo "PGRST_DB_ANON_ROLE=anon"
    echo "PGRST_JWT_SECRET=$(cat "${SECRET_FILE}")"
    echo "PGRST_SERVER_PORT=3000"
  } > "${BARE_ENV_FILE}"
)

start_rest() {
  local name="$1" port="$2" envfile="$3" label="$4"
  docker run --rm -d \
    --name "${name}" \
    --label "steelspec-8c1=disposable" \
    --label "steelspec-8c1-role=${label}" \
    --env-file "${envfile}" \
    -p "127.0.0.1:${port}:3000" \
    "${POSTGREST_IMAGE}" >/dev/null
}

start_rest "${REST_NAME}" "${REST_PORT}" "${REST_ENV_FILE}" migrated
note "started ${REST_NAME} on 127.0.0.1:${REST_PORT} → ${DB}"
start_rest "${BARE_NAME}" "${BARE_PORT}" "${BARE_ENV_FILE}" unmigrated
note "started ${BARE_NAME} on 127.0.0.1:${BARE_PORT} → ${BARE_DB}"

wait_for_rest() {
  local port="$1" name="$2"
  printf '  waiting for %s' "${name}"
  for _ in $(seq 1 40); do
    if curl -fsS --max-time 2 "http://127.0.0.1:${port}/" >/dev/null 2>&1; then
      printf '\n'; return 0
    fi
    # A container that has already exited will never answer: say so rather than waiting.
    if [ -z "$(docker ps --filter "name=^${name}$" --format '{{.Names}}')" ]; then
      printf '\n'; docker logs "${name}" 2>&1 | tail -20 >&2
      fail "${name} is not running (see its logs above)."
    fi
    printf '.'; sleep 0.5
  done
  printf '\n'; docker logs "${name}" 2>&1 | tail -20 >&2
  fail "${name} never answered on 127.0.0.1:${port}."
}
wait_for_rest "${REST_PORT}" "${REST_NAME}"
wait_for_rest "${BARE_PORT}" "${BARE_NAME}"

# ---- 5. the synthetic service token -------------------------------------------------------
chmod +x "${HARNESS_DIR}/02_mint_service_jwt.py"
"${HARNESS_DIR}/02_mint_service_jwt.py" \
  --secret-file "${SECRET_FILE}" \
  --role service_role \
  --ttl 3600 \
  --out "${TOKEN_FILE}"

# The token is read from the FILE by the shell, never echoed and never passed as an argument.
( umask 077
  {
    echo "# Source this to point the pytest suite at the local disposable REST surface."
    echo "# Generated by Stage 8C.1; contains a SYNTHETIC token for a loopback-only server."
    echo "export STEELSPEC_8C1_REST_URL='http://127.0.0.1:${REST_PORT}'"
    echo "export STEELSPEC_8C1_BARE_REST_URL='http://127.0.0.1:${BARE_PORT}'"
    echo "export STEELSPEC_8C1_SERVICE_JWT=\"\$(cat '${TOKEN_FILE}')\""
  } > "${ENV_SH}"
)

echo
echo "environment ready. Run directory: ${RUN_DIR}"
echo "  migrated REST  : http://127.0.0.1:${REST_PORT}  → ${DB}"
echo "  unmigrated REST: http://127.0.0.1:${BARE_PORT}  → ${BARE_DB}"
echo
echo "Next:"
echo "  source ${ENV_SH}"
echo "  .venv/bin/python -m pytest tests/test_real_world_stage8c1_coexistence_rpc_integration.py -v"
