#!/bin/bash
# M67H6Q3 static preflight — no database connection is made.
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

preflight_all static
log "PREFLIGHT OK; no database connection was made"
