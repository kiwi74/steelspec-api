#!/bin/bash
# M67H6Q3 harmless direct-psql channel test. READ ONLY; no M67H.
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

preflight_all live
new_evidence_dir

run_psql -f "${KIT_DIR}/03_channel_test.sql" \
  > "${EVIDENCE_DIR}/channel_test.out" 2> "${EVIDENCE_DIR}/channel_test.err"
if [[ -s "${EVIDENCE_DIR}/channel_test.err" ]]; then
  run_python "${KIT_DIR}/evidence_tool.py" redact \
    --file "${EVIDENCE_DIR}/channel_test.err" \
    --service-file "${KIT_SERVICEFILE}" \
    --service "${M67H6Q3_PGSERVICE}" >/dev/null \
    || die "could not redact channel stderr"
fi

get() {
  "${AWK}" -F= -v k="$1" '$1 == k { sub(/^[^=]*=/, ""); print; exit }' \
    "${EVIDENCE_DIR}/channel_test.out"
}

pid1="$(get pid1)"
pid2="$(get pid2)"
ro="$(get ro)"
defro="$(get defro)"
role="$(get role)"
db="$(get db)"
usr="$(get usr)"
susr="$(get susr)"
app="$(get app)"
recovery="$(get recovery)"
ssl="$(get ssl)"
sslversion="$(get sslversion)"
sslcipher="$(get sslcipher)"

[[ -n "${pid1}" && "${pid1}" == "${pid2}" ]] || die "backend PID changed within the file"
[[ "${ro}" == "on" ]] || die "transaction_read_only is not on"
[[ "${defro}" == "on" ]] || die "default_transaction_read_only is not on"
[[ "${role}" == "none" ]] || die "session role is set"
[[ "${db}" == "postgres" ]] || die "current_database is not postgres"
[[ "${usr}" == "postgres" ]] || die "current_user is not postgres"
[[ "${susr}" == "postgres" ]] || die "session_user is not postgres"
[[ "${app}" == "m67h6q3_probe" ]] || die "application_name is not the kit probe"
[[ "${recovery}" == "false" ]] || die "target is in recovery"
[[ "${ssl}" == "true" ]] || die "backend TLS is not established"
case "${sslversion}" in
  TLSv1.2|TLSv1.3) ;;
  *) die "backend TLS version is not TLSv1.2 or TLSv1.3" ;;
esac

printf 'CHANNEL TEST OK pid=%s db=%s user=%s session_user=%s read_only=%s default_read_only=%s recovery=%s ssl=%s tls=%s cipher=%s\n' \
  "${pid1}" "${db}" "${usr}" "${susr}" "${ro}" "${defro}" "${recovery}" "${ssl}" \
  "${sslversion}" "${sslcipher}"
