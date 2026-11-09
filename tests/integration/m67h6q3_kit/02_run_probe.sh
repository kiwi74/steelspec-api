#!/bin/bash
# ======================================================================================
# M67H6Q3 read-only probe runner.
#
#   M67H6Q3_PGSERVICE=m67h_live M67H6Q3_EXPECTED_MANIFEST_SHA=<recorded> \
#     ./02_run_probe.sh capture
#       -> writes baseline.json + baseline.json.sha256 into a new 0700 evidence directory
#   M67H6Q3_PGSERVICE=m67h_live M67H6Q3_EXPECTED_MANIFEST_SHA=<recorded> \
#     ./02_run_probe.sh verify /abs/path/baseline.json
#       -> runs the same probe and compares the STABLE projection
#
# The probe is one READ ONLY transaction ending in ROLLBACK. No M67H is embedded or run.
# CAPTURE OK is printed only after identity, TLS and system_identifier assertions pass.
# ======================================================================================
set -euo pipefail

if [[ -o xtrace || "${SHELLOPTS:-}" == *xtrace* || -n "${BASH_XTRACEFD:-}" ]]; then
  printf 'REFUSED: shell tracing is enabled\n' >&2
  exit 2
fi
unset CDPATH 2>/dev/null || true
IFS=$' \t\n'
if [[ -n "${BASH_ENV:-}" ]]; then printf 'REFUSED: BASH_ENV is set\n' >&2; exit 2; fi
if [[ -n "${ENV:-}" ]]; then printf 'REFUSED: ENV is set\n' >&2; exit 2; fi

_self="${BASH_SOURCE[0]}"
case "${_self}" in
  */*) ;;
  *) printf 'REFUSED: invoke this script by an explicit path\n' >&2; exit 2 ;;
esac
[[ ! -L "${_self}" ]] || { printf 'REFUSED: entry script is a symlink\n' >&2; exit 2; }
_dir="$(cd -P -- "${_self%/*}" && pwd -P)" || { printf 'REFUSED: cannot resolve kit directory\n' >&2; exit 2; }
_manifest="${_dir}/manifest.sha256"
[[ -f "${_manifest}" && ! -L "${_manifest}" ]] || { printf 'REFUSED: manifest absent or symlink\n' >&2; exit 2; }
_entry_name="${_self##*/}"
_entry_expected=""
_lib_expected=""
while IFS= read -r _line || [[ -n "${_line}" ]]; do
  case "${_line}" in
    *"  ${_entry_name}") _entry_expected="${_line%%  *}" ;;
    *"  lib.sh") _lib_expected="${_line%%  *}" ;;
  esac
done < "${_manifest}"
[[ "${_entry_expected}" =~ ^[0-9a-f]{64}$ ]] || { printf 'REFUSED: no manifest entry for entry script\n' >&2; exit 2; }
[[ "${_lib_expected}" =~ ^[0-9a-f]{64}$ ]] || { printf 'REFUSED: no manifest entry for lib.sh\n' >&2; exit 2; }
[[ ! -L "${_dir}/lib.sh" ]] || { printf 'REFUSED: lib.sh is a symlink\n' >&2; exit 2; }
_entry_actual="$(/usr/bin/shasum -a 256 -- "${_self}" | /usr/bin/awk '{print $1}')"
_lib_actual="$(/usr/bin/shasum -a 256 -- "${_dir}/lib.sh" | /usr/bin/awk '{print $1}')"
[[ "${_entry_actual}" == "${_entry_expected}" ]] || { printf 'REFUSED: entry script hash mismatch\n' >&2; exit 2; }
[[ "${_lib_actual}" == "${_lib_expected}" ]] || { printf 'REFUSED: lib.sh hash mismatch\n' >&2; exit 2; }
_KIT_DIR_VERIFIED="${_dir}"
export _KIT_DIR_VERIFIED
# shellcheck source=lib.sh
source "${_dir}/lib.sh"

usage() { die "usage: $0 capture | verify <absolute-baseline.json>"; }
[[ $# -ge 1 ]] || usage
mode="$1"
baseline=""
case "${mode}" in
  capture)
    [[ $# -eq 1 ]] || usage
    ;;
  verify)
    [[ $# -eq 2 ]] || usage
    baseline="$2"
    [[ "${baseline}" == /* ]] || die "baseline path must be absolute"
    [[ -f "${baseline}" && ! -L "${baseline}" ]] || die "baseline missing or symlink"
    [[ -f "${baseline}.sha256" && ! -L "${baseline}.sha256" ]] \
      || die "baseline sidecar missing or symlink"
    ;;
  *)
    usage
    ;;
esac

preflight_all live

if [[ "${mode}" == "verify" ]]; then
  doc_args=(check-document --document "${baseline}")
  if [[ -n "${M67H6Q3_EXPECTED_BASELINE_SHA256:-}" ]]; then
    doc_args+=(--expected-file-sha256 "${M67H6Q3_EXPECTED_BASELINE_SHA256}")
  fi
  token="$(run_python "${KIT_DIR}/evidence_tool.py" "${doc_args[@]}" 2>/dev/null)" || \
    die "recorded baseline refused: ${token:-GUARD_INTERNAL}"
  case "${token}" in
    DOCUMENT_OK\ file_sha256=*\ stable_sha256=*) log "${token}" ;;
    *) die "recorded baseline protocol error" ;;
  esac
fi

new_evidence_dir
assert_service_target "${EVIDENCE_DIR}/target.json"

probe_sql_sha="$(sha256_file "${KIT_DIR}/01_probe.sql")"

run_psql -f "${KIT_DIR}/01_probe.sql" \
  > "${EVIDENCE_DIR}/probe.raw" 2> "${EVIDENCE_DIR}/probe.err"
[[ -s "${EVIDENCE_DIR}/probe.raw" ]] || die "probe produced no output"
if [[ -s "${EVIDENCE_DIR}/probe.err" ]]; then
  run_python "${KIT_DIR}/evidence_tool.py" redact \
    --file "${EVIDENCE_DIR}/probe.err" \
    --service-file "${KIT_SERVICEFILE}" \
    --service "${M67H6Q3_PGSERVICE}" >/dev/null \
    || die "could not redact probe stderr"
fi

role="${M67H6Q3_EXPECTED_ROLE:-postgres}"
[[ "${role}" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || die "expected role invalid"
build_args=(build
  --probe "${EVIDENCE_DIR}/probe.raw"
  --target "${EVIDENCE_DIR}/target.json"
  --manifest-sha "${KIT_MANIFEST_SHA}"
  --probe-sql-sha "${probe_sql_sha}"
  --expected-db postgres
  --expected-role "${role}")
if [[ -n "${M67H6Q3_EXPECTED_SYSTEM_IDENTIFIER:-}" ]]; then
  [[ "${M67H6Q3_EXPECTED_SYSTEM_IDENTIFIER}" =~ ^[0-9]+$ ]] \
    || die "expected system identifier must be digits"
  build_args+=(--expected-system-id "${M67H6Q3_EXPECTED_SYSTEM_IDENTIFIER}")
fi

if [[ "${mode}" == "capture" ]]; then
  out="${EVIDENCE_DIR}/baseline.json"
  build_args+=(--out "${out}")
  token="$(run_python "${KIT_DIR}/evidence_tool.py" "${build_args[@]}" 2>/dev/null)" \
    || die "identity/evidence assertion failed: ${token:-GUARD_INTERNAL}"
  case "${token}" in
    DOCUMENT=*SHA256=*STABLE_SHA256=*) ;;
    *) die "evidence build protocol error" ;;
  esac
  log "CAPTURE OK"
  printf '%s\n' "${token}"
  exit 0
fi

out="${EVIDENCE_DIR}/current.json"
build_args+=(--out "${out}")
token="$(run_python "${KIT_DIR}/evidence_tool.py" "${build_args[@]}" 2>/dev/null)" \
  || die "identity/evidence assertion failed: ${token:-GUARD_INTERNAL}"
case "${token}" in
  DOCUMENT=*SHA256=*STABLE_SHA256=*) ;;
  *) die "evidence build protocol error" ;;
esac

verify_args=(verify "${baseline}" "${out}")
if [[ -n "${M67H6Q3_EXPECTED_STABLE_SHA256:-}" ]]; then
  verify_args+=(--expected-stable-sha256 "${M67H6Q3_EXPECTED_STABLE_SHA256}")
fi
rc=0
output="$(run_python "${KIT_DIR}/evidence_tool.py" "${verify_args[@]}" 2>/dev/null)" || rc=$?
if (( rc == 1 )); then
  printf '%s\n' "${output}"
  die "read-only probe result does not match the recorded baseline"
fi
(( rc == 0 )) || die "verification error: ${output:-GUARD_INTERNAL}"
printf '%s\n' "${output}"
log "VERIFY OK"
