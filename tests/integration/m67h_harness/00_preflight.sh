#!/usr/bin/env bash
# ======================================================================================
# M67H disposable PostgreSQL — 00 PREFLIGHT.
#
# Creates ONE local, disposable postgres container. It does NOT apply SQL and does NOT
# start any production, staging, Supabase or shared database.
#
# Evidence is preserved: the container is created WITHOUT `--rm`. Cleanup is a separate
# step that refuses until every assertion has passed.
# ======================================================================================
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
source "${SCRIPT_DIR}/lib.sh"

require_disposable_confirmation
refuse_production_environment
require_local_docker
require_image
verify_migration_digests

PORT="${M67H_PORT:-${M67H_DEFAULT_PORT}}"
[[ "${PORT}" =~ ^[0-9]+$ ]] || die "M67H_PORT must be numeric, got '${PORT}'"
(( PORT >= 1 && PORT <= 65535 )) || die "M67H_PORT must be 1-65535, got ${PORT}"
command -v lsof >/dev/null || die "lsof is required"
if lsof -nP -iTCP:"${PORT}" -sTCP:LISTEN >/dev/null 2>&1; then
  die "port ${PORT} is already in use; set M67H_PORT to a free port"
fi

NONCE="$(openssl rand -hex 16)"
SHORT="${NONCE:0:8}"
CONTAINER="steelspec-m67h-${SHORT}"
RUN_DIR="/tmp/steelspec-m67h-run.${NONCE}"
DB_NAME="m67h_main_${SHORT}"
GUARD_NULL_DB="m67h_guard_null_${SHORT}"
GUARD_MISMATCH_DB="m67h_guard_mismatch_${SHORT}"
GUARD_MAPPING_DB="m67h_guard_mapping_${SHORT}"

M67H_CONTEXT="run dir ${RUN_DIR}; container ${CONTAINER} (no cleanup)"

if docker inspect "${CONTAINER}" >/dev/null 2>&1; then
  die "container ${CONTAINER} already exists"
fi

on_preflight_error() {
  local code=$?
  printf '\n[m67h] PREFLIGHT FAILED (exit %s)\n' "${code}" >&2
  printf '[m67h] run dir: %s\n' "${RUN_DIR}" >&2
  if docker inspect "${CONTAINER}" >/dev/null 2>&1; then
    printf '[m67h] PRESERVED container: %s (no cleanup)\n' "${CONTAINER}" >&2
  fi
  exit "${code}"
}
trap on_preflight_error ERR

umask 077
if ! mkdir -m 700 "${RUN_DIR}"; then
  die "run directory ${RUN_DIR} already exists; refusing to reuse evidence"
fi
cat >"${RUN_DIR}/identity" <<EOF
M67H_NONCE=${NONCE}
M67H_CONTAINER=${CONTAINER}
M67H_PORT=${PORT}
M67H_DB=${DB_NAME}
M67H_GUARD_NULL_DB=${GUARD_NULL_DB}
M67H_GUARD_MISMATCH_DB=${GUARD_MISMATCH_DB}
M67H_GUARD_MAPPING_DB=${GUARD_MAPPING_DB}
EOF

log "creating ${CONTAINER} on 127.0.0.1:${PORT} (run dir ${RUN_DIR})"
docker run -d \
  --name "${CONTAINER}" \
  --label m67h=disposable \
  --label "m67h-run=${NONCE}" \
  --pull=never \
  -e POSTGRES_HOST_AUTH_METHOD=trust \
  -p 127.0.0.1:"${PORT}":5432 \
  "${M67H_IMAGE}" >/dev/null

export M67H_RUN_DIR="${RUN_DIR}"
verify_container_identity "${CONTAINER}"

for _ in $(seq 1 30); do
  if docker exec -i "${CONTAINER}" pg_isready -U postgres -d postgres >/dev/null 2>&1; then
    break
  fi
  sleep 1
done
docker exec -i "${CONTAINER}" pg_isready -U postgres -d postgres >/dev/null 2>&1 \
  || die "PostgreSQL in ${CONTAINER} did not become ready"

VERSION="$(docker exec -i "${CONTAINER}" psql -U postgres -d postgres -X -Atc \
  "select current_setting('server_version_num') || '|' || current_database()")"
[[ "${VERSION}" == 16*"|postgres" ]] || die "unexpected database identity: ${VERSION}"

printf 'M67H_RUN_DIR=%s\n' "${RUN_DIR}" | tee "${RUN_DIR}/READY"
log "ready: ${RUN_DIR}"
