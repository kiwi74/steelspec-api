#!/usr/bin/env bash
# ======================================================================================
# M67H disposable-harness shared guards. Sourced by every script in this directory.
#
# A run is identified by BOTH a per-run label nonce AND a per-run container name. The
# nonce is written outside the repository (under /tmp) so creation and cleanup cannot
# disagree about which container they are acting on.
#
# The image digest is pinned. `postgres:16` alone is worthless here: several unrelated
# disposable containers on this host share that tag.
# ======================================================================================
set -euo pipefail

readonly M67H_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly M67H_REPO="$(cd "${M67H_DIR}/../../.." && pwd)"
readonly M67H_IMAGE="postgres@sha256:ca0bd484cb98bf4b24eb1010e73fb3fcbd6714d240fbc1a10eea5b7dbecb641d"
readonly M67H_IMAGE_ID="sha256:ca0bd484cb98bf4b24eb1010e73fb3fcbd6714d240fbc1a10eea5b7dbecb641d"
readonly M67H_CONFIRM_VAR="STEELSPEC_M67H_CONFIRM"
readonly M67H_CONFIRM_VALUE="yes-disposable"
readonly M67H_DEFAULT_PORT="55435"

#: The exact, ordered prerequisite chain. K1B and K1C-1A are deliberately absent.
#: Format: relative path|sha256
readonly M67H_INIT_FILE="tests/integration/m67h_harness/01_init.sql"
readonly M67H_INIT_SHA="43bc6571ec6e6de17a3b4b6c8f60b9bd1fee54d6d62dbc1801066d598de2a05f"
readonly M67H_MIGRATIONS=(
  "supabase/migrations/20260925000000_j22_connection_review_persistence.sql|a25458ef27309b76ac054f33088bee3e16bc6c0d91261c639a59407ef8825b56"
  "supabase/migrations/20260925010000_j23_page_extraction_captures.sql|abcb40d82cb674e7243e65eed4e4c793e95af5d82b718e75585e482940c07289"
  "supabase/migrations/20260927000000_j28_pdf_annotation_occurrences.sql|8f55a771437de3951eb78d7cde6ff8f5941fa594590e291be03b4841b6d6bc33"
  "supabase/migrations/20260929000000_j61_project_documents.sql|57fa311a8574597e77bd2be4089761f8951389219f5645d7038a15769cfe1e40"
  "supabase/migrations/20260929010000_j66_field_evidence_citations.sql|27851ae3d85eca9c7bc745c83a6431122040eabb5f4bb303bd88672e8d847101"
  "supabase/migrations/20261007000000_k1a_review_instances.sql|c64dec5291bc709049ab7454db6d9cd78d592c92b436c4ac7bc20bb2bae7df47"
  "supabase/migrations/20261007020000_k1c1_review_instance_expand.sql|14e5cefd753a02d0459e77ec484b10907f68c16b8bfc9c75a40258fc8215878f"
  "supabase/migrations/20261008000000_k2_atomic_first_review_instance.sql|152b6615ba29873bd02e4f290f74d2ae7d3fd5cec70f273803ab41b92f0eca21"
  "supabase/migrations/20261020000000_m51a_welded_review_evidence.sql|5f212f81703846ede6184d81949bc9df9b3cc1434133296c09d43280f40fa517"
  "supabase/migrations/20261020010000_m52d_fix_welded_evidence_json_key.sql|55d95ff7508227408271443f16a87555e487ed7c9213ded3d803f70a33978c19"
  "supabase/migrations/20261024000000_m67h_durable_artifact_reference.sql|a07fd89bdd4899f43ad3446ae3ffea3041b92c2a2634f66ef818acf7850ba482"
  "supabase/migrations/20261024010000_m67h1_instance_scoped_review_keys.sql|1d8d1b8f99d945db2a6a669221c592553ee44dc07dfbff973221abe981bdc9c9"
)

die() {
  printf 'REFUSED: %s\n' "$*" >&2
  if [[ -n "${M67H_CONTEXT:-}" ]]; then
    printf '[m67h] PRESERVED: %s\n' "${M67H_CONTEXT}" >&2
  fi
  exit 2
}
log() { printf '[m67h] %s\n' "$*"; }

require_disposable_confirmation() {
  local supplied="${!M67H_CONFIRM_VAR:-}"
  [[ "${supplied}" == "${M67H_CONFIRM_VALUE}" ]] || die \
    "set ${M67H_CONFIRM_VAR}=${M67H_CONFIRM_VALUE}; this harness creates roles and databases"
}

refuse_production_environment() {
  local name value
  for name in SUPABASE_URL SUPABASE_ANON_KEY SUPABASE_SERVICE_ROLE_KEY \
              SUPABASE_SECRET_KEY SUPABASE_ACCESS_TOKEN SUPABASE_PROJECT_REF \
              SUPABASE_DB_URL SUPABASE_DB_PASSWORD SUPABASE_JWT_SECRET DATABASE_URL \
              PGHOST PGPORT PGDATABASE PGUSER PGPASSWORD PGSERVICE PGPASSFILE \
              PGSSLMODE PGOPTIONS PGTARGETSESSIONATTRS \
              DOCKER_HOST DOCKER_CONTEXT DOCKER_CONFIG; do
    value="${!name:-}"
    [[ -z "${value}" ]] || die "${name} is set; this harness never uses a shared database"
  done
}

require_local_docker() {
  command -v docker >/dev/null || die "docker is not installed"
  command -v openssl >/dev/null || die "openssl is not installed"
  command -v shasum >/dev/null || die "shasum is not installed"
  command -v lsof >/dev/null || die "lsof is not installed"
  local context endpoint
  context="$(docker context show 2>/dev/null)" || die "no active docker context"
  endpoint="$(docker context inspect "${context}" --format '{{.Endpoints.docker.Host}}' 2>/dev/null)" \
    || die "cannot inspect docker context ${context}"
  # A `unix://` prefix alone proves nothing: a socket path may be an SSH/socat forward to a
  # remote daemon. Only the well-known LOCAL socket paths are accepted, and the socket
  # itself must exist as a socket on this host. Anything else fails closed.
  local socket_path="${endpoint#unix://}"
  case "${endpoint}" in
    unix:///var/run/docker.sock|unix:///run/docker.sock|\
    "unix://${HOME}/.docker/run/docker.sock"|\
    "unix://${HOME}/.colima/default/docker.sock"|\
    "unix://${HOME}/.colima/docker.sock"|\
    "unix://${HOME}/.orbstack/run/docker.sock"|\
    "unix://${HOME}/.rd/docker.sock")
      ;;
    *)
      die "docker endpoint ${endpoint} is not a recognised LOCAL docker socket; never run this against a remote or forwarded daemon"
      ;;
  esac
  [[ -S "${socket_path}" ]] || die \
    "docker endpoint ${endpoint} does not name a socket on this host"
  docker info >/dev/null 2>&1 || die "docker daemon is not reachable"
  log "docker context=${context} endpoint=${endpoint}"
}

require_image() {
  local actual digests
  actual="$(docker image inspect "${M67H_IMAGE}" --format '{{.Id}}' 2>/dev/null || true)"
  digests="$(docker image inspect "${M67H_IMAGE}" --format '{{json .RepoDigests}}' 2>/dev/null || true)"
  if [[ "${actual}" != "${M67H_IMAGE_ID}" && "${digests}" != *"${M67H_IMAGE}"* ]]; then
    die "pinned postgres image ${M67H_IMAGE_ID} is absent (id '${actual}', digests '${digests}')"
  fi
}

load_identity() {
  local run_dir="${M67H_RUN_DIR:-}"
  run_dir="${run_dir%/}"
  [[ -n "${run_dir}" ]] || die "M67H_RUN_DIR is not set"
  [[ -f "${run_dir}/identity" ]] || die "${run_dir}/identity is absent"
  # The identity file is sourced, so it must belong to this user and must be internally
  # consistent. Without these invariants a crafted or copied identity could name another
  # run's container/database while passing the label checks (which read the same file).
  [[ -O "${run_dir}/identity" ]] || die "${run_dir}/identity is not owned by the current user"
  # shellcheck disable=SC1090
  source "${run_dir}/identity"
  [[ "${M67H_NONCE:-}" =~ ^[0-9a-f]{32}$ ]] || die \
    "${run_dir}/identity does not carry a 32-hex nonce"
  local short="${M67H_NONCE:0:8}"
  [[ "${run_dir}" == "/tmp/steelspec-m67h-run.${M67H_NONCE}" ]] || die \
    "run directory ${run_dir} is not the one its nonce names"
  [[ "${M67H_CONTAINER:-}" == "steelspec-m67h-${short}" ]] || die \
    "identity container '${M67H_CONTAINER:-}' is not derived from the run nonce"
  [[ "${M67H_PORT:-}" =~ ^[0-9]+$ ]] || die "identity port is not numeric"
  (( M67H_PORT >= 1 && M67H_PORT <= 65535 )) || die \
    "identity port ${M67H_PORT} is out of range"
  [[ "${M67H_DB:-}" == "m67h_main_${short}" ]] || die \
    "identity main database is not this run's"
  [[ "${M67H_GUARD_NULL_DB:-}" == "m67h_guard_null_${short}" ]] || die \
    "identity guard-null database is not this run's"
  [[ "${M67H_GUARD_MISMATCH_DB:-}" == "m67h_guard_mismatch_${short}" ]] || die \
    "identity guard-mismatch database is not this run's"
  [[ "${M67H_GUARD_MAPPING_DB:-}" == "m67h_guard_mapping_${short}" ]] || die \
    "identity guard-mapping database is not this run's"
}

verify_container_identity() {
  load_identity
  local name="$1"
  local require_running="${2:-true}"
  [[ "${name}" == "${M67H_CONTAINER}" ]] || die "container name mismatch: ${name}"
  local label nonce image image_ref hostip hostport status
  label="$(docker inspect -f '{{index .Config.Labels "m67h"}}' "${name}" 2>/dev/null || true)"
  nonce="$(docker inspect -f '{{index .Config.Labels "m67h-run"}}' "${name}" 2>/dev/null || true)"
  image="$(docker inspect -f '{{.Image}}' "${name}" 2>/dev/null || true)"
  image_ref="$(docker inspect -f '{{.Config.Image}}' "${name}" 2>/dev/null || true)"
  hostip="$(docker inspect -f '{{(index .HostConfig.PortBindings "5432/tcp" 0).HostIp}}' "${name}" 2>/dev/null || true)"
  hostport="$(docker inspect -f '{{(index .HostConfig.PortBindings "5432/tcp" 0).HostPort}}' "${name}" 2>/dev/null || true)"
  status="$(docker inspect -f '{{.State.Running}}' "${name}" 2>/dev/null || true)"
  [[ "${label}" == "disposable" ]] || die "container ${name} is not labelled m67h=disposable"
  [[ "${nonce}" == "${M67H_NONCE}" ]] || die "container ${name} label nonce does not match this run"
  [[ "${image}" == "${M67H_IMAGE_ID}" || "${image_ref}" == "${M67H_IMAGE}" ]] || die \
    "container ${name} image ${image}/${image_ref} is not the pinned digest"
  [[ "${hostip}" == "127.0.0.1" ]] || die "container ${name} is not bound to loopback (${hostip})"
  [[ "${hostport}" == "${M67H_PORT}" ]] || die "container ${name} port ${hostport} is not ${M67H_PORT}"
  if [[ "${require_running}" == "true" && "${status}" != "true" ]]; then
    die "container ${name} is not running"
  fi
}

psql_db() {
  local database="$1"; shift
  docker exec -i \
    -e PGOPTIONS="-c steelspec_m67h.disposable=yes" \
    "${M67H_CONTAINER}" \
    psql -U postgres -d "${database}" -X -v ON_ERROR_STOP=1 "$@"
}

database_exists() {
  local database="$1"
  [[ "$(docker exec -i "${M67H_CONTAINER}" psql -U postgres -d postgres -X -Atc \
      "select 1 from pg_database where datname = '${database}'")" == "1" ]]
}

create_database() {
  local database="$1"
  [[ "${database}" =~ ^m67h_[a-z0-9_]+$ ]] || die "unsafe database name ${database}"
  database_exists "${database}" && die "database ${database} already exists; this run will not overwrite evidence"
  docker exec -i "${M67H_CONTAINER}" psql -U postgres -d postgres -X -v ON_ERROR_STOP=1 \
    -c "create database ${database}"
}

drop_database_if_ours() {
  local database="$1"
  [[ "${database}" =~ ^m67h_[a-z0-9_]+$ ]] || die "refusing to drop ${database}"
  database_exists "${database}" && docker exec -i "${M67H_CONTAINER}" \
    psql -U postgres -d postgres -X -v ON_ERROR_STOP=1 -c "drop database ${database}"
  return 0
}

verify_migration_digests() {
  local entry path expected actual
  [[ "${#M67H_MIGRATIONS[@]}" -eq 12 ]] || die \
    "the migration allow-list has ${#M67H_MIGRATIONS[@]} entries, expected 12"
  actual="$(shasum -a 256 "${M67H_REPO}/${M67H_INIT_FILE}" | awk '{print $1}')"
  [[ "${actual}" == "${M67H_INIT_SHA}" ]] || die \
    "digest mismatch for ${M67H_INIT_FILE}: expected ${M67H_INIT_SHA}, got ${actual}"
  for entry in "${M67H_MIGRATIONS[@]}"; do
    path="${entry%%|*}"
    expected="${entry##*|}"
    actual="$(shasum -a 256 "${M67H_REPO}/${path}" | awk '{print $1}')"
    [[ "${actual}" == "${expected}" ]] || die \
      "digest mismatch for ${path}: expected ${expected}, got ${actual}"
  done
}
