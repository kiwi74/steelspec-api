#!/bin/bash
# ======================================================================================
# M67H6Q3 direct-psql verification kit — shared guards.
#
# READ-ONLY. The kit never applies M67H, never writes to the target database, and never
# invokes the Supabase CLI link mode. It never prints a credential, token, connection
# string, target host or project ref.
#
# Live runs require an externally recorded manifest digest:
#   M67H6Q3_EXPECTED_MANIFEST_SHA=<sha256 of manifest.sha256 from the change record>
# A manifest cannot prove its own authenticity; that anchor must live outside this tree.
# ======================================================================================
set -euo pipefail

refuse_xtrace() {
  if [[ -o xtrace || "${SHELLOPTS:-}" == *xtrace* || -n "${BASH_XTRACEFD:-}" ]]; then
    printf 'REFUSED: shell tracing is enabled\n' >&2
    exit 2
  fi
}
refuse_xtrace

unset CDPATH 2>/dev/null || true
IFS=$' \t\n'
ulimit -c 0 2>/dev/null || true

die() { printf 'REFUSED: %s\n' "$*" >&2; exit 2; }
log() { printf '[m67h6q3] %s\n' "$*"; }

_kit_self="${BASH_SOURCE[0]}"
case "${_kit_self}" in
  */*) ;;
  *) die "lib.sh must be sourced by an explicit path" ;;
esac
[[ ! -L "${_kit_self}" ]] || die "lib.sh must not be a symlink"
_kit_self_dir="$( cd -P -- "${_kit_self%/*}" && pwd -P)" || die "cannot resolve lib.sh directory"
if [[ -n "${_KIT_DIR_VERIFIED:-}" && "${_KIT_DIR_VERIFIED}" != "${_kit_self_dir}" ]]; then
  die "lib.sh resolved to a different kit directory"
fi
readonly KIT_DIR="${_kit_self_dir}"
readonly REPO="$( cd -P -- "${KIT_DIR}/../../.." && pwd -P)"

readonly SHASUM=/usr/bin/shasum
readonly AWK=/usr/bin/awk
readonly GREP=/usr/bin/grep
readonly STAT=/usr/bin/stat
readonly ID=/usr/bin/id
readonly DATE=/bin/date
readonly MKDIR=/bin/mkdir
readonly M67H_FILE="${REPO}/supabase/migrations/20261024000000_m67h_durable_artifact_reference.sql"
readonly M67H_SHA="a07fd89bdd4899f43ad3446ae3ffea3041b92c2a2634f66ef818acf7850ba482"
readonly EXPECTED_REF_FP="5b582f23faee"
readonly KIT_MANIFEST="${KIT_DIR}/manifest.sha256"
readonly EVIDENCE_ROOT="${M67H6Q3_EVIDENCE_ROOT:-/tmp/m67h6q3-evidence}"
readonly -a KIT_REQUIRED=(
  00_preflight.sh
  01_probe.sql
  02_run_probe.sh
  03_channel_test.sh
  03_channel_test.sql
  README.md
  evidence_tool.py
  lib.sh
  manifest.sh
  selftest.sh
  test_evidence_tool.py
)

PYTHON=""
PSQL=""
PSQL_SHA256=""
KIT_MANIFEST_SHA=""
EVIDENCE_DIR=""

resolve_shasum() {
  [[ -x "${SHASUM}" && ! -d "${SHASUM}" ]] || die "/usr/bin/shasum is unavailable"
}

resolve_python() {
  if [[ -n "${PYTHON}" ]]; then
    return 0
  fi
  local cand
  for cand in /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
    [[ -x "${cand}" && ! -d "${cand}" ]] || continue
    if "${cand}" -I -S -P -B -c \
      'import sys; raise SystemExit(0 if (sys.version_info >= (3, 11) and sys.flags.isolated and sys.flags.no_site and sys.flags.safe_path and sys.flags.no_user_site) else 1)' \
      >/dev/null 2>&1; then
      PYTHON="${cand}"
      break
    fi
  done
  [[ -n "${PYTHON}" ]] || die "no isolated Python >= 3.11 at an approved absolute path"
  readonly PYTHON
  log "python ${PYTHON} (isolated)"
}

run_python() {
  # All kit Python runs isolated: no cwd, no site-packages, no user site, no bytecode,
  # UTF-8 mode, and no core dumps.
  (
    ulimit -c 0 2>/dev/null || true
    exec "${PYTHON}" -I -S -P -B -X utf8=1 "$@"
  )
}

sha256_file() {
  "${SHASUM}" -a 256 -- "$1" | "${AWK}" '{print $1}'
}

refuse_forbidden_env() {
  local name
  while IFS= read -r name; do
    [[ -n "${name}" ]] || continue
    case "${name}" in
      M67H6Q3_*) continue ;;
      PG*) die "AMBIENT_ENV_VARIABLE ${name}" ;;
      PYTHONPATH|PYTHONHOME|PYTHONSTARTUP|PERL5LIB|OPENSSL_CONF|BASH_ENV|ENV|LD_PRELOAD|DYLD_*)
        die "AMBIENT_ENV_VARIABLE ${name}" ;;
      SUPABASE_*|DATABASE_URL|PSQLRC|PSQL_HISTORY|DOCKER_*)
        die "AMBIENT_ENV_VARIABLE ${name}" ;;
    esac
  done < <(compgen -e)
}

verify_kit_integrity_in_dir() {
  local dir="$1"
  local mode="${2:-static}"
  local manifest name actual entry base req found i line lineno dmode mmode fmode pmode
  [[ "${dir}" == /* ]] || die "kit directory must be absolute"
  [[ -d "${dir}" && ! -L "${dir}" ]] || die "kit directory is not a regular directory"
  [[ "$( "${STAT}" -f '%u' "${dir}")" == "$( "${ID}" -u)" ]] || die "kit directory owner mismatch"
  dmode="$( "${STAT}" -f '%Lp' "${dir}")"
  (( (8#${dmode} & 8#022) == 0 )) || die "kit directory is group/world writable"

  manifest="${dir}/manifest.sha256"
  [[ -f "${manifest}" && ! -L "${manifest}" ]] || die "manifest missing or symlink"
  [[ "$( "${STAT}" -f '%u' "${manifest}")" == "$( "${ID}" -u)" ]] || die "manifest owner mismatch"
  [[ "$( "${STAT}" -f '%l' "${manifest}")" == "1" ]] || die "manifest hardlink count"
  mmode="$( "${STAT}" -f '%Lp' "${manifest}")"
  (( (8#${mmode} & 8#022) == 0 )) || die "manifest group/world writable"

  local -a names=()
  local -a digests=()
  local manifest_line_re='^([0-9a-f]{64})  ([A-Za-z0-9._-]+)$'
  lineno=0
  while IFS= read -r line || [[ -n "${line}" ]]; do
    lineno=$((lineno + 1))
    [[ -n "${line}" ]] || die "manifest blank line ${lineno}"
    [[ "${line}" != \#* ]] || die "manifest comment line ${lineno}"
    if [[ ! "${line}" =~ ${manifest_line_re} ]]; then
      die "manifest malformed line ${lineno}"
    fi
    digests+=("${BASH_REMATCH[1]}")
    names+=("${BASH_REMATCH[2]}")
    [[ "${BASH_REMATCH[2]}" != "manifest.sha256" ]] || die "manifest must not list itself"
  done < "${manifest}"

  for req in "${KIT_REQUIRED[@]}"; do
    found=0
    for i in "${!names[@]}"; do
      if [[ "${names[${i}]}" == "${req}" ]]; then found=1; break; fi
    done
    (( found == 1 )) || die "manifest missing entry ${req}"
  done
  for i in "${!names[@]}"; do
    found=0
    for req in "${KIT_REQUIRED[@]}"; do
      if [[ "${names[${i}]}" == "${req}" ]]; then found=1; break; fi
    done
    (( found == 1 )) || die "manifest extra entry ${names[${i}]}"
  done

  shopt -s nullglob dotglob
  for entry in "${dir}"/*; do
    base="${entry##*/}"
    if [[ "${base}" == "manifest.sha256" ]]; then continue; fi
    found=0
    for req in "${KIT_REQUIRED[@]}"; do
      if [[ "${base}" == "${req}" ]]; then found=1; break; fi
    done
    (( found == 1 )) || die "unexpected file in kit directory: ${base}"
  done
  shopt -u nullglob dotglob

  for i in "${!names[@]}"; do
    name="${names[${i}]}"
    local file="${dir}/${name}"
    [[ -f "${file}" && ! -L "${file}" ]] || die "kit file missing or symlink: ${name}"
    [[ "$( "${STAT}" -f '%u' "${file}")" == "$( "${ID}" -u)" ]] || die "kit file owner: ${name}"
    [[ "$( "${STAT}" -f '%l' "${file}")" == "1" ]] || die "kit file hardlinks: ${name}"
    fmode="$( "${STAT}" -f '%Lp' "${file}")"
    (( (8#${fmode} & 8#022) == 0 )) || die "kit file group/world writable: ${name}"
    actual="$( sha256_file "${file}")"
    [[ "${actual}" == "${digests[${i}]}" ]] || die "kit file hash mismatch: ${name}"
  done

  KIT_MANIFEST_SHA="$( sha256_file "${manifest}")"
  log "kit manifest sha256 ${KIT_MANIFEST_SHA}"
  if [[ "${mode}" == "static" ]]; then
    log "manifest is unanchored; record this digest in the change record before a live run"
  fi
}

require_manifest_anchor() {
  local expected="${M67H6Q3_EXPECTED_MANIFEST_SHA:-}"
  [[ -n "${expected}" ]] || die "set M67H6Q3_EXPECTED_MANIFEST_SHA to the manifest SHA-256 recorded in the change record"
  [[ "${expected}" =~ ^[0-9a-f]{64}$ ]] || die "M67H6Q3_EXPECTED_MANIFEST_SHA must be 64 lowercase hex"
  [[ "${KIT_MANIFEST_SHA}" == "${expected}" ]] \
    || die "kit manifest SHA does not match the recorded anchor"
  log "manifest anchored to the change record"
}

require_kit_env() {
  : "${M67H6Q3_PGSERVICE:?set M67H6Q3_PGSERVICE to the pg_service.conf entry name}"
  [[ "${M67H6Q3_PGSERVICE}" =~ ^[A-Za-z0-9_][A-Za-z0-9_.-]*$ ]] || die "service name invalid"
  : "${HOME:?HOME is not set}"
  [[ "${HOME}" == /* ]] || die "HOME is not absolute"
  KIT_SERVICEFILE="${M67H6Q3_SERVICEFILE:-${HOME}/.pg_service.conf}"
  KIT_PASSFILE="${M67H6Q3_PASSFILE:-${HOME}/.pgpass}"
  [[ "${KIT_SERVICEFILE}" == /* && "${KIT_PASSFILE}" == /* ]] \
    || die "credential paths must be absolute"
  export KIT_SERVICEFILE KIT_PASSFILE
}

validate_passfile_shape() {
  local token rc=0
  token="$( run_python "${KIT_DIR}/evidence_tool.py" check-config validate \
    --service-file "${KIT_SERVICEFILE}" \
    --service "${M67H6Q3_PGSERVICE}" \
    --passfile "${KIT_PASSFILE}" 2>/dev/null)" || rc=$?
  (( rc == 0 )) || die "credential validation failed: ${token:-GUARD_INTERNAL}"
  [[ "${token}" == "PASSFILE_OK" ]] || die "credential validation protocol error"
  log "credential files and passfile shape verified"
}

require_psql() {
  if [[ -n "${PSQL}" ]]; then
    return 0
  fi
  local cand
  for cand in /opt/homebrew/opt/libpq/bin/psql /usr/local/opt/libpq/bin/psql \
              /opt/homebrew/bin/psql /usr/local/bin/psql /usr/bin/psql; do
    [[ -x "${cand}" && ! -d "${cand}" ]] || continue
    PSQL="${cand}"
    break
  done
  [[ -n "${PSQL}" ]] || die "psql not found at an approved absolute path"
  local version major
  version="$( "${PSQL}" --version 2>/dev/null)" || die "cannot execute psql --version"
  [[ "${version}" =~ ([0-9]+)\.[0-9]+ ]] || die "cannot parse psql version"
  major="${BASH_REMATCH[1]}"
  (( major >= 17 )) || die "psql ${version} is too old; PostgreSQL 17 or newer is required"
  PSQL_SHA256="$( sha256_file "${PSQL}")" || die "cannot hash psql"
  readonly PSQL PSQL_SHA256
  log "psql ${version} ${PSQL} sha256 ${PSQL_SHA256}"
}

assert_expected_ref() {
  local fp rc=0
  fp="$( run_python "${KIT_DIR}/evidence_tool.py" ref-fp --env "${REPO}/.env" 2>/dev/null)" || rc=$?
  (( rc == 0 )) || die "cannot derive the project ref from .env"
  [[ "${fp}" =~ ^[0-9a-f]{12}$ ]] || die "ref fingerprint invalid"
  [[ "${fp}" == "${EXPECTED_REF_FP}" ]] || die "project ref fingerprint mismatch"
  REF_FP="${fp}"
  export REF_FP
  log "ref fingerprint ${REF_FP}"
}

assert_service_target() {
  local out="${1:-}"
  local -a args=(check-config target
    --service-file "${KIT_SERVICEFILE}"
    --service "${M67H6Q3_PGSERVICE}"
    --expected-ref-fp "${REF_FP}")
  if [[ -n "${M67H6Q3_EXPECTED_CA_SHA256:-}" ]]; then
    args+=(--expected-ca-sha256 "${M67H6Q3_EXPECTED_CA_SHA256}")
  fi
  if [[ -n "${out}" ]]; then
    args+=(--out "${out}")
  fi
  local token rc=0
  token="$( run_python "${KIT_DIR}/evidence_tool.py" "${args[@]}" 2>/dev/null)" || rc=$?
  (( rc == 0 )) || die "target validation failed: ${token:-GUARD_INTERNAL}"
  case "${token}" in
    TARGET_OK\ kind=direct\ host_fp=*|TARGET_OK\ kind=pooler\ host_fp=*) ;;
    *) die "target validation protocol error" ;;
  esac
  log "${token}"
}

require_no_ambient_link() {
  local -a args=(link-guard)
  local f token rc=0
  for f in "${KIT_REQUIRED[@]}"; do
    args+=(--file "${KIT_DIR}/${f}")
  done
  token="$( run_python "${KIT_DIR}/evidence_tool.py" "${args[@]}" 2>/dev/null)" || rc=$?
  (( rc == 0 )) || die "ambient-link guard failed: ${token:-GUARD_INTERNAL}"
  [[ "${token}" == "LINK_GUARD_OK" ]] || die "ambient-link guard protocol error"
  log "ambient-link guard clean"
}

require_m67h_digest() {
  local actual
  actual="$( sha256_file "${M67H_FILE}")"
  [[ "${actual}" == "${M67H_SHA}" ]] || die "M67H digest mismatch"
  log "M67H digest ${actual}"
}

new_evidence_dir() {
  local stamp nonce dir parent pmode
  [[ "${EVIDENCE_ROOT}" == /* ]] || die "evidence root must be absolute"
  case "${EVIDENCE_ROOT}" in
    /|"${HOME}"|"${REPO}"|"${REPO}"/*) die "evidence root must be outside the repository and home root" ;;
    *..*) die "evidence root must not contain .." ;;
  esac
  parent="${EVIDENCE_ROOT%/*}"
  [[ -n "${parent}" && -d "${parent}" ]] || die "evidence root parent missing"
  [[ ! -L "${parent}" ]] || die "evidence root parent must not be a symlink"
  pmode="$( "${STAT}" -f '%Lp' "${parent}")"
  if (( (8#${pmode} & 8#022) != 0 && (8#${pmode} & 8#1000) == 0 )); then
    die "evidence root parent is group/world writable"
  fi
  stamp="$( "${DATE}" -u '+%Y%m%dT%H%M%SZ' )"
  nonce="$( run_python -c 'import secrets; print(secrets.token_hex(8))')"
  dir="${EVIDENCE_ROOT}.${stamp}.${nonce}"
  umask 077
  "${MKDIR}" -m 700 -- "${dir}" || die "cannot create evidence directory"
  EVIDENCE_DIR="${dir}"
  export EVIDENCE_DIR
  /bin/cp -p -- "${KIT_MANIFEST}" "${EVIDENCE_DIR}/kit.manifest.sha256" \
    || die "cannot record kit manifest in evidence"
  /bin/chmod 600 "${EVIDENCE_DIR}/kit.manifest.sha256"
  log "evidence ${EVIDENCE_DIR}"
}

run_psql() {
  # Every session defaults to read-only via PGOPTIONS, independently of the SQL file.
  # The child environment is rebuilt from an allow-list; no password is in argv or env.
  (
    ulimit -c 0 2>/dev/null || true
    exec /usr/bin/env -i \
      PATH=/usr/bin:/bin:/usr/sbin:/sbin \
      HOME="${HOME}" LANG=C LC_ALL=C TZ=UTC \
      TMPDIR="${EVIDENCE_DIR:-/tmp}" \
      PGSERVICE="${M67H6Q3_PGSERVICE}" \
      PGSERVICEFILE="${KIT_SERVICEFILE}" \
      PGPASSFILE="${KIT_PASSFILE}" \
      PGSSLMODE=verify-full \
      PGAPPNAME=m67h6q3_probe \
      PGCONNECT_TIMEOUT=15 \
      PGTARGETSESSIONATTRS=read-write \
      PGOPTIONS="-c default_transaction_read_only=on" \
      PSQLRC=/dev/null PSQL_HISTORY=/dev/null PAGER=cat PSQL_PAGER=cat \
      "${PSQL}" -X -w -A -t -v ON_ERROR_STOP=1 "$@"
  )
}

preflight_all() {
  local mode="${1:-static}"
  refuse_xtrace
  resolve_shasum
  resolve_python
  verify_kit_integrity_in_dir "${KIT_DIR}" "${mode}"
  if [[ "${mode}" == "live" ]]; then
    require_manifest_anchor
  fi
  refuse_forbidden_env
  require_kit_env
  validate_passfile_shape
  require_psql
  assert_expected_ref
  assert_service_target
  require_no_ambient_link
  require_m67h_digest
}
