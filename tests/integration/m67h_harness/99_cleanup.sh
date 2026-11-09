#!/usr/bin/env bash
# ======================================================================================
# M67H disposable PostgreSQL — 99 CLEANUP.
#
# Destroys evidence ONLY after the run has written a PASS marker. It refuses any
# container that is not this run's labelled, digest-pinned container and any database
# whose name is not one of this run's three temporary databases.
# ======================================================================================
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
source "${SCRIPT_DIR}/lib.sh"

require_disposable_confirmation
# This is the only destructive script, so it carries the same guards as creation:
# a production-pointing environment or a non-local Docker context is refused first.
refuse_production_environment
require_local_docker
load_identity
verify_container_identity "${M67H_CONTAINER}" false

if [[ ! -f "${M67H_RUN_DIR}/PASS" && "${1:-}" != "--force-evidence-loss" ]]; then
  die "no PASS marker in ${M67H_RUN_DIR}; refusing to destroy evidence (use --force-evidence-loss deliberately)"
fi
if [[ -f "${M67H_RUN_DIR}/PASS" ]] && ! grep -q "M67H PASS" "${M67H_RUN_DIR}/PASS"; then
  die "${M67H_RUN_DIR}/PASS does not name a passing run"
fi
if [[ -f "${M67H_RUN_DIR}/PASS" ]] && ! grep -q "nonce=${M67H_NONCE}" "${M67H_RUN_DIR}/PASS"; then
  die "${M67H_RUN_DIR}/PASS belongs to another run"
fi

# Re-verify immediately before destruction: the name must still be this run's labelled,
# pinned, loopback-bound container, not one recreated under the same name after line 20.
verify_container_identity "${M67H_CONTAINER}" false

docker logs "${M67H_CONTAINER}" >"${M67H_RUN_DIR}/container.log" 2>&1 || true

if [[ "$(docker inspect -f '{{.State.Running}}' "${M67H_CONTAINER}")" == "true" ]]; then
  drop_database_if_ours "${M67H_DB}"
  drop_database_if_ours "${M67H_GUARD_NULL_DB}"
  drop_database_if_ours "${M67H_GUARD_MISMATCH_DB}"
  drop_database_if_ours "${M67H_GUARD_MAPPING_DB}"
else
  log "container is stopped; databases disappear with it"
fi

docker rm -f "${M67H_CONTAINER}" >/dev/null
log "removed ${M67H_CONTAINER}; evidence retained in ${M67H_RUN_DIR}"
