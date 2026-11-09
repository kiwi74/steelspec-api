#!/usr/bin/env bash
# ======================================================================================
# M67H disposable PostgreSQL — RUN.
#
# Order: preflight -> apply -> assertions -> negative migration guards -> PASS -> cleanup.
# On ANY failure it prints the preserved container and run directory and exits non-zero.
# It does NOT clean up, so the failing database and its logs remain inspectable.
#
# This script is PREPARED, NOT YET AUTHORISED TO RUN. The lead must present the harness
# report and receive explicit authorisation before executing it.
# ======================================================================================
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
source "${SCRIPT_DIR}/lib.sh"

require_disposable_confirmation
refuse_production_environment

RUN_DIR=""
PRESERVED=""

on_exit() {
  local code=$?
  if [[ "${code}" -eq 0 ]]; then
    return 0
  fi
  printf '\n[m67h] RUN FAILED (exit %s)\n' "${code}" >&2
  if [[ -n "${RUN_DIR}" ]]; then
    printf '[m67h] PRESERVED run dir: %s\n' "${RUN_DIR}" >&2
  fi
  if [[ -n "${PRESERVED}" ]]; then
    printf '[m67h] PRESERVED container: %s\n' "${PRESERVED}" >&2
    printf '[m67h] inspect with: docker logs %s\n' "${PRESERVED}" >&2
  fi
  printf '[m67h] cleanup is NOT run automatically; use 99_cleanup.sh only after evidence is archived\n' >&2
}
trap on_exit EXIT

RUN_DIR="$(bash "${SCRIPT_DIR}/00_preflight.sh" | tee /dev/stderr \
  | awk -F= '/^M67H_RUN_DIR=/{print $2}' | tail -1)"
[[ -n "${RUN_DIR}" && -d "${RUN_DIR}" ]] || die "preflight did not report a run directory"
export M67H_RUN_DIR="${RUN_DIR}"
load_identity
# The assertion suite below talks to the database; re-verify the container immediately
# before that, rather than trusting the earlier check.
verify_container_identity "${M67H_CONTAINER}"
PRESERVED="${M67H_CONTAINER}"
M67H_CONTEXT="run dir ${RUN_DIR}; container ${M67H_CONTAINER} (no cleanup)"

bash "${SCRIPT_DIR}/02_apply.sh"

log "running catalog/behaviour assertions"
psql_db "${M67H_DB}" -f - <"${SCRIPT_DIR}/03_assert.sql" \
  >"${RUN_DIR}/assert.log" 2>&1
grep -q 'M67H ASSERTIONS PASSED' "${RUN_DIR}/assert.log" \
  || die "assertion suite did not report PASS; see ${RUN_DIR}/assert.log"

bash "${SCRIPT_DIR}/04_guard.sh"

printf 'M67H PASS\nnonce=%s\ncontainer=%s\ndb=%s\n' \
  "${M67H_NONCE}" "${M67H_CONTAINER}" "${M67H_DB}" >"${RUN_DIR}/PASS"
log "PASS; evidence in ${RUN_DIR}"

bash "${SCRIPT_DIR}/99_cleanup.sh"
