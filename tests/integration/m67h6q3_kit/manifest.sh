#!/bin/bash
# M67H6Q3 manifest generator/checker.
#
#   ./manifest.sh write   -> regenerate manifest.sha256 (excludes itself)
#   ./manifest.sh check   -> verify every required file against manifest.sha256
#
# A manifest cannot prove its own authenticity. Record the SHA-256 that `write` prints
# (or `check` logs) in the change record, and export it as
# M67H6Q3_EXPECTED_MANIFEST_SHA for every live run.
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
KIT_DIR="$( cd -P -- "${_self%/*}" && pwd -P)" || { printf 'REFUSED: cannot resolve kit directory\n' >&2; exit 2; }
readonly MANIFEST="${KIT_DIR}/manifest.sha256"
SHASUM=/usr/bin/shasum
AWK=/usr/bin/awk
MKTEMP=/usr/bin/mktemp
readonly -a FILES=(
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

refuse() { printf 'REFUSED: %s\n' "$*" >&2; exit 2; }

case "${1:-}" in
  write)
    [[ $# -eq 1 ]] || refuse "usage: $0 write"
    umask 022
    tmp="$( "${MKTEMP}" "${KIT_DIR}/.manifest.XXXXXX")" || refuse "cannot create temporary manifest"
    trap '/bin/rm -f -- "${tmp}"' EXIT
    : > "${tmp}"
    for file in "${FILES[@]}"; do
      path="${KIT_DIR}/${file}"
      [[ -f "${path}" && ! -L "${path}" ]] || refuse "missing or symlinked kit file: ${file}"
      digest="$( "${SHASUM}" -a 256 -- "${path}" | "${AWK}" '{print $1}')" \
        || refuse "cannot hash ${file}"
      printf '%s  %s\n' "${digest}" "${file}" >> "${tmp}"
    done
    /bin/mv -f -- "${tmp}" "${MANIFEST}" || refuse "cannot install manifest"
    trap - EXIT
    /bin/chmod 0644 "${MANIFEST}" || refuse "cannot set manifest mode"
    "${SHASUM}" -a 256 -- "${MANIFEST}"
    ;;
  check)
    [[ $# -eq 1 ]] || refuse "usage: $0 check"
    [[ -f "${MANIFEST}" && ! -L "${MANIFEST}" ]] || refuse "manifest missing or symlink"
    expected=""
    while IFS= read -r line || [[ -n "${line}" ]]; do
      case "${line}" in
        *"  lib.sh") expected="${line%%  *}" ;;
      esac
    done < "${MANIFEST}"
    [[ "${expected}" =~ ^[0-9a-f]{64}$ ]] || refuse "manifest has no valid lib.sh entry"
    actual="$( "${SHASUM}" -a 256 -- "${KIT_DIR}/lib.sh" | "${AWK}" '{print $1}')"
    [[ "${actual}" == "${expected}" ]] || refuse "lib.sh hash mismatch"
    _KIT_DIR_VERIFIED="${KIT_DIR}"
    export _KIT_DIR_VERIFIED
    # shellcheck source=lib.sh
    source "${KIT_DIR}/lib.sh"
    resolve_shasum
    verify_kit_integrity_in_dir "${KIT_DIR}" static
    ;;
  *)
    refuse "usage: $0 write | check"
    ;;
esac
