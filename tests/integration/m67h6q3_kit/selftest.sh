#!/bin/bash
# ======================================================================================
# M67H6Q3 local self-test. No database, no network, no credential file is read.
#
# Fixtures are created under a fresh mktemp directory and removed by a confined trap.
# The destructive env-controlled cleanup of the previous version is gone.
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

# --------------------------------------------------------------------------------------
# Confined temporary directory. No path is ever taken from the environment for deletion.
# --------------------------------------------------------------------------------------
if [[ -n "${M67H6Q3_SELFTEST_OUT:-}" ]]; then
  die "M67H6Q3_SELFTEST_OUT is not supported; the self-test uses a confined mktemp directory"
fi
TMP_BASE="${TMPDIR:-/tmp}"
TMP_BASE="${TMP_BASE%/}"
[[ -n "${TMP_BASE}" && -d "${TMP_BASE}" && -w "${TMP_BASE}" ]] || die "TMPDIR is unavailable"
WORK="$(/usr/bin/mktemp -d "${TMP_BASE}/m67h6q3-selftest.XXXXXXXX")" \
  || die "cannot create self-test directory"
/bin/chmod 700 "${WORK}"
cleanup() {
  local rc=$?
  case "${WORK}" in
    "${TMP_BASE}"/m67h6q3-selftest.*)
      if [[ -d "${WORK}" && ! -L "${WORK}" ]]; then
        /bin/rm -rf -- "${WORK}" || rc=2
      fi
      ;;
    *) printf 'REFUSED: SELFTEST_TMP_OUTSIDE_BASE\n' >&2; rc=2 ;;
  esac
  exit "${rc}"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP

TESTS=0
FAILED=0
ok() { TESTS=$((TESTS + 1)); printf 'ok %d - %s\n' "${TESTS}" "$1"; }
bad() { TESTS=$((TESTS + 1)); FAILED=$((FAILED + 1)); printf 'not ok %d - %s\n' "${TESTS}" "$1"; }
check_ok() {
  local name="$1"; shift
  if ( "$@" ) >/dev/null 2>&1; then ok "${name}"; else bad "${name}"; fi
}
check_fail() {
  local name="$1"; shift
  if ( "$@" ) >/dev/null 2>&1; then bad "${name}"; else ok "${name}"; fi
}
expect_fail_token() {
  local name="$1" token="$2"; shift 2
  local out rc=0
  out="$( ( "$@" ) 2>&1 )" || rc=$?
  if (( rc != 0 )) && [[ "${out}" == *"${token}"* ]]; then ok "${name}"; else bad "${name}"; fi
}
expect_ok_token() {
  local name="$1" token="$2"; shift 2
  local out rc=0
  out="$( ( "$@" ) 2>&1 )" || rc=$?
  if (( rc == 0 )) && [[ "${out}" == *"${token}"* ]]; then ok "${name}"; else bad "${name}"; fi
}
tool() { run_python "${KIT_DIR}/evidence_tool.py" "$@"; }

log "self-test workspace ${WORK}"

# --------------------------------------------------------------------------------------
# 1. Interpreter, syntax and the real kit's manifest.
# --------------------------------------------------------------------------------------
resolve_python
log "1. shell syntax"
for file in "${KIT_REQUIRED[@]}"; do
  case "${file}" in
    *.sh)
      if /bin/bash -n -- "${KIT_DIR}/${file}" >/dev/null 2>&1; then
        ok "syntax ${file}"
      else
        bad "syntax ${file}"
      fi
      ;;
  esac
done

log "2. manifest integrity (positive control)"
if verify_kit_integrity_in_dir "${KIT_DIR}" static >/dev/null 2>&1; then
  ok "real kit manifest verifies"
else
  bad "real kit manifest verifies"
fi
if [[ "${KIT_MANIFEST_SHA}" =~ ^[0-9a-f]{64}$ ]]; then
  ok "manifest SHA-256 is well formed"
else
  bad "manifest SHA-256 is well formed"
fi
if [[ "$(/usr/bin/shasum -a 256 -- "${KIT_MANIFEST}" | /usr/bin/awk '{print $1}')" == "${KIT_MANIFEST_SHA}" ]]; then
  ok "manifest SHA-256 matches shasum"
else
  bad "manifest SHA-256 matches shasum"
fi

log "3. manifest negative cases"
copy_kit() {
  local dest="$1"
  /bin/mkdir -p -- "${dest}"
  /bin/cp -a -- "${KIT_DIR}/." "${dest}/"
}
K1="${WORK}/kit-tamper"
copy_kit "${K1}"
printf '\n-- tampered\n' >> "${K1}/01_probe.sql"
check_fail "tampered kit file refused" verify_kit_integrity_in_dir "${K1}" static

K2="${WORK}/kit-missing"
copy_kit "${K2}"
"${GREP}" -v '  01_probe.sql$' "${K2}/manifest.sha256" > "${K2}/manifest.tmp"
/bin/mv -f -- "${K2}/manifest.tmp" "${K2}/manifest.sha256"
check_fail "manifest missing entry refused" verify_kit_integrity_in_dir "${K2}" static

K3="${WORK}/kit-extra-entry"
copy_kit "${K3}"
printf '%064d  extra.sh\n' 0 >> "${K3}/manifest.sha256"
check_fail "manifest extra entry refused" verify_kit_integrity_in_dir "${K3}" static

K4="${WORK}/kit-extra-file"
copy_kit "${K4}"
: > "${K4}/extra.txt"
check_fail "unexpected kit file refused" verify_kit_integrity_in_dir "${K4}" static

K5="${WORK}/kit-symlink"
copy_kit "${K5}"
/bin/mv -f -- "${K5}/01_probe.sql" "${WORK}/probe-real.sql"
/bin/ln -s "${WORK}/probe-real.sql" "${K5}/01_probe.sql"
check_fail "symlinked kit file refused" verify_kit_integrity_in_dir "${K5}" static

K6="${WORK}/kit-world-writable"
copy_kit "${K6}"
/bin/chmod 777 "${K6}"
check_fail "world-writable kit directory refused" verify_kit_integrity_in_dir "${K6}" static

log "4. entry symlink"
/bin/ln -s "${KIT_DIR}/00_preflight.sh" "${WORK}/entry.sh"
out="$(/bin/bash "${WORK}/entry.sh" 2>&1)" && rc=0 || rc=$?
if (( rc != 0 )) && [[ "${out}" == *"entry script is a symlink"* ]]; then
  ok "symlinked entry script refused"
else
  bad "symlinked entry script refused"
fi

# --------------------------------------------------------------------------------------
# 5. Ambient-link guard.
# --------------------------------------------------------------------------------------
log "5. ambient-link guard"
check_ok "real kit link guard clean" require_no_ambient_link
DASHDASH="$(printf '\055\055')"
printf 'supabase %slinked\n' "${DASHDASH}" > "${WORK}/link-dirty.sh"
printf 'ordinary text\n' > "${WORK}/link-clean.sh"
expect_ok_token "link guard accepts clean file" "LINK_GUARD_OK" \
  tool link-guard --file "${WORK}/link-clean.sh"
expect_fail_token "link guard refuses dirty file" "LINK_GUARD_MATCH" \
  tool link-guard --file "${WORK}/link-dirty.sh"
expect_fail_token "link guard fails closed on unreadable file" "LINK_GUARD_UNREADABLE" \
  tool link-guard --file "${WORK}/does-not-exist.sh"
printf '# supabase %slinked in a comment\n' "${DASHDASH}" > "${WORK}/link-comment.sh"
expect_ok_token "link guard ignores comment lines" "LINK_GUARD_OK" \
  tool link-guard --file "${WORK}/link-comment.sh"

# --------------------------------------------------------------------------------------
# 6. Ambient environment and tracing.
# --------------------------------------------------------------------------------------
log "6. ambient environment"
for name in PGPASSWORD PGHOST PGHOSTADDR PGPORT PGDATABASE PGUSER PGOPTIONS \
            PGSERVICEFILE PGPASSFILE PGSERVICE PGSSLMODE PGSSLROOTCERT \
            PGTARGETSESSIONATTRS PGAPPNAME PGCONNECT_TIMEOUT \
            PYTHONPATH PERL5LIB OPENSSL_CONF BASH_ENV ENV DATABASE_URL \
            SUPABASE_URL PSQLRC; do
  if ( export "${name}=dummy-not-a-real-value"; refuse_forbidden_env ) >/dev/null 2>&1; then
    bad "ambient ${name} is refused"
  else
    ok "ambient ${name} is refused"
  fi
done
out="$( ( export PGPASSWORD=TOPSECRET-CANARY; refuse_forbidden_env ) 2>&1 )" || true
case "${out}" in
  *TOPSECRET-CANARY*) bad "forbidden-env refusal does not echo the value" ;;
  *) ok "forbidden-env refusal does not echo the value" ;;
esac

log "7. shell tracing"
out="$(PGPASSWORD=TOPSECRET-CANARY /bin/bash -x "${KIT_DIR}/00_preflight.sh" 2>&1)" && rc=0 || rc=$?
if (( rc != 0 )) && [[ "${out}" == *"shell tracing is enabled"* ]] \
   && [[ "${out}" != *"TOPSECRET-CANARY"* ]]; then
  ok "xtrace is refused before any secret is expanded"
else
  bad "xtrace is refused before any secret is expanded"
fi
out="$(BASH_XTRACEFD=9 /bin/bash "${KIT_DIR}/00_preflight.sh" 9>/dev/null 2>&1)" && rc=0 || rc=$?
if (( rc != 0 )) && [[ "${out}" == *"shell tracing is enabled"* ]]; then
  ok "BASH_XTRACEFD is refused"
else
  bad "BASH_XTRACEFD is refused"
fi

# --------------------------------------------------------------------------------------
# 8. Python isolation.
# --------------------------------------------------------------------------------------
log "8. Python isolation"
/bin/mkdir -p "${WORK}/evil"
printf 'raise SystemExit(99)\n' > "${WORK}/evil/json.py"
if ( cd "${WORK}/evil" && "${PYTHON}" -s -c 'import json' ) >/dev/null 2>&1; then
  bad "shadow fixture is effective"
else
  ok "shadow fixture is effective"
fi
if ( cd "${WORK}/evil" && PYTHONPATH="${WORK}/evil" "${PYTHON}" -I -S -P -B \
     -c 'import json; print("ISOLATED_OK")' ) >/dev/null 2>&1; then
  ok "isolated Python ignores cwd and PYTHONPATH"
else
  bad "isolated Python ignores cwd and PYTHONPATH"
fi

# --------------------------------------------------------------------------------------
# 9. Configuration parser, passfile, CA and target.
# --------------------------------------------------------------------------------------
log "9. configuration parsing"
REF="aaaaaaaaaaaaaaaaaaaa"
REF_FP="$(run_python -c 'import hashlib,sys; print(hashlib.sha256(sys.argv[1].encode()).hexdigest()[:12])' "${REF}")"
CA="${WORK}/ca.pem"
printf -- '-----BEGIN CERTIFICATE-----\ndummy\n-----END CERTIFICATE-----\n' > "${CA}"
/bin/chmod 644 "${CA}"
SVC="${WORK}/service.conf"
PASS="${WORK}/pgpass"
write_service() {
  local path="$1" host="$2" user="$3" ca="${4:-${CA}}"
  printf '[m67h_test]\nhost=%s\nport=5432\ndbname=postgres\nuser=%s\nsslmode=verify-full\nsslrootcert=%s\n' \
    "${host}" "${user}" "${ca}" > "${path}"
  /bin/chmod 600 "${path}"
}
write_service "${SVC}" "db.${REF}.supabase.co" "postgres"
printf 'db.%s.supabase.co:5432:postgres:postgres:dummy-not-a-real-secret\n' "${REF}" > "${PASS}"
/bin/chmod 600 "${PASS}"

expect_ok_token "valid direct service and passfile" "PASSFILE_OK" \
  tool check-config validate --service-file "${SVC}" --service m67h_test --passfile "${PASS}"
expect_ok_token "valid target" "TARGET_OK kind=direct" \
  tool check-config target --service-file "${SVC}" --service m67h_test \
  --expected-ref-fp "${REF_FP}" --out "${WORK}/target.json"

BAD="${WORK}/svc-default.conf"
printf '[DEFAULT]\nhost=db.%s.supabase.co\nport=5432\ndbname=postgres\nuser=postgres\nsslmode=verify-full\nsslrootcert=%s\n[m67h_test]\nsslrootcert=%s\n' \
  "${REF}" "${CA}" "${CA}" > "${BAD}"; /bin/chmod 600 "${BAD}"
expect_fail_token "[DEFAULT] section refused" "SERVICE_DEFAULT_SECTION" \
  tool check-config validate --service-file "${BAD}" --service m67h_test --passfile "${PASS}"

BAD="${WORK}/svc-colon.conf"
printf '[m67h_test]\nhost:db.%s.supabase.co\nport=5432\ndbname=postgres\nuser=postgres\nsslmode=verify-full\nsslrootcert=%s\n' \
  "${REF}" "${CA}" > "${BAD}"; /bin/chmod 600 "${BAD}"
expect_fail_token "colon delimiter refused" "SERVICE_SYNTAX" \
  tool check-config validate --service-file "${BAD}" --service m67h_test --passfile "${PASS}"

BAD="${WORK}/svc-password.conf"
printf '[m67h_test]\nhost=db.%s.supabase.co\nport=5432\ndbname=postgres\nuser=postgres\nsslmode=verify-full\nsslrootcert=%s\npassword=TOPSECRET-CANARY\n' \
  "${REF}" "${CA}" > "${BAD}"; /bin/chmod 600 "${BAD}"
out="$(tool check-config validate --service-file "${BAD}" --service m67h_test --passfile "${PASS}" 2>&1)" || true
case "${out}" in
  *SERVICE_FORBIDDEN_KEY*) ok "forbidden service key refused" ;;
  *) bad "forbidden service key refused" ;;
esac
case "${out}" in
  *TOPSECRET-CANARY*) bad "forbidden service key value is not echoed" ;;
  *) ok "forbidden service key value is not echoed" ;;
esac

BAD="${WORK}/svc-unknown.conf"
printf '[m67h_test]\nhost=db.%s.supabase.co\nport=5432\ndbname=postgres\nuser=postgres\nsslmode=verify-full\nsslrootcert=%s\nfoo=bar\n' \
  "${REF}" "${CA}" > "${BAD}"; /bin/chmod 600 "${BAD}"
expect_fail_token "unknown service key refused" "SERVICE_UNKNOWN_KEY" \
  tool check-config validate --service-file "${BAD}" --service m67h_test --passfile "${PASS}"

BAD="${WORK}/svc-duplicate.conf"
printf '[m67h_test]\nhost=db.%s.supabase.co\nhost=db.%s.supabase.co\nport=5432\ndbname=postgres\nuser=postgres\nsslmode=verify-full\nsslrootcert=%s\n' \
  "${REF}" "${REF}" "${CA}" > "${BAD}"; /bin/chmod 600 "${BAD}"
expect_fail_token "duplicate service key refused" "SERVICE_DUPLICATE_KEY" \
  tool check-config validate --service-file "${BAD}" --service m67h_test --passfile "${PASS}"

BADPASS="${WORK}/pgpass-mismatch"
printf 'db.%s.supabase.co:5432:postgres:other:dummy-not-a-real-secret\n' "${REF}" > "${BADPASS}"
/bin/chmod 600 "${BADPASS}"
expect_fail_token "passfile/service mismatch refused" "PASSFILE_SERVICE_MISMATCH" \
  tool check-config validate --service-file "${SVC}" --service m67h_test --passfile "${BADPASS}"

WILDPASS="${WORK}/pgpass-wildcard"
printf '*:5432:postgres:postgres:dummy-not-a-real-secret\n' > "${WILDPASS}"
/bin/chmod 600 "${WILDPASS}"
expect_fail_token "wildcard passfile refused" "PASSFILE_WILDCARD" \
  tool check-config validate --service-file "${SVC}" --service m67h_test --passfile "${WILDPASS}"

OTHER="bbbbbbbbbbbbbbbbbbbb"
OTHER_FP="$(run_python -c 'import hashlib,sys; print(hashlib.sha256(sys.argv[1].encode()).hexdigest()[:12])' "${OTHER}")"
BADSVC="${WORK}/svc-other.conf"
write_service "${BADSVC}" "db.${OTHER}.supabase.co" "postgres"
expect_fail_token "wrong project ref refused" "WRONG_PROJECT_REF" \
  tool check-config target --service-file "${BADSVC}" --service m67h_test \
  --expected-ref-fp "${REF_FP}"

/bin/ln -s "${CA}" "${WORK}/ca-link.pem"
LINKSVC="${WORK}/svc-ca-link.conf"
write_service "${LINKSVC}" "db.${REF}.supabase.co" "postgres" "${WORK}/ca-link.pem"
expect_fail_token "symlinked CA refused" "SSLROOTCERT_SYMLINK" \
  tool check-config target --service-file "${LINKSVC}" --service m67h_test \
  --expected-ref-fp "${REF_FP}"

/bin/mkdir -p "${WORK}/bad-parent"
/bin/chmod 777 "${WORK}/bad-parent"
/bin/cp -p -- "${CA}" "${WORK}/bad-parent/ca.pem"
PARENTSVC="${WORK}/svc-ca-parent.conf"
write_service "${PARENTSVC}" "db.${REF}.supabase.co" "postgres" "${WORK}/bad-parent/ca.pem"
expect_fail_token "CA in a world-writable parent refused" "SSLROOTCERT_PARENT_WRITABLE" \
  tool check-config target --service-file "${PARENTSVC}" --service m67h_test \
  --expected-ref-fp "${REF_FP}"

expect_fail_token "CA digest mismatch refused" "SSLROOTCERT_DIGEST_MISMATCH" \
  tool check-config target --service-file "${SVC}" --service m67h_test \
  --expected-ref-fp "${REF_FP}" --expected-ca-sha256 "$(printf '%064d' 0)"

# --------------------------------------------------------------------------------------
# 10. Identity assertions and evidence integrity.
# --------------------------------------------------------------------------------------
log "10. identity and evidence"
PROBE="${WORK}/probe.json"
run_python - "${PROBE}" <<'PY'
import json, sys
probe = {
    "kit": "M67H6Q3",
    "captured_at_utc": "2026-10-22T00:00:00.000000+00:00",
    "database": {
        "name": "postgres", "user": "postgres", "session_user": "postgres",
        "server_version_num": "170006", "server_encoding": "UTF8",
        "datcollate": "C.UTF-8", "datctype": "C.UTF-8",
        "in_recovery": False, "transaction_read_only": "on",
        "default_transaction_read_only": "on", "role": "none",
        "application_name": "m67h6q3_probe",
    },
    "database_oid": 5,
    "serialization": {
        "timezone": "UTC", "datestyle": "ISO, YMD", "intervalstyle": "iso_8601",
        "bytea_output": "hex", "extra_float_digits": "3", "client_encoding": "UTF8",
    },
    "ssl": {"in_use": True, "version": "TLSv1.3",
            "cipher": "TLS_AES_256_GCM_SHA384", "bits": 256},
    "relations": [{"relname": "connection_review_items", "oid": 16384,
                   "owner": "postgres", "relrowsecurity": True,
                   "relforcerowsecurity": False, "policy_count": 0, "acl": ""}],
    "columns": [], "constraints": [], "indexes": [], "triggers": [],
    "functions": [{"proname": "f", "oid": 100, "signature": "f()",
                   "owner": "postgres", "prosecdef": False, "volatility": "v",
                   "proconfig": None, "procost": "100", "acl": "",
                   "body_md5": "aa", "body_length": 10, "overloads": 1}],
    "table_privileges": [], "function_privileges": [],
    "row_schema": {"connection_review_items": "shape1"},
    "rows": [{"table_name": "connection_review_items", "n": 0,
              "digest": "d41d8cd98f00b204e9800998ecf8427e"}],
    "sessions": {"client_backends": 1, "idle_in_transaction": 0,
                 "open_transactions": 0, "review_queries": 0},
    "locks": {"review_table_locks": 0, "waiting_on_review_tables": 0},
    "prepared_xacts": 0, "replication_slots": 0,
    "system_identifier": "1234567890123456789",
    "system_identifier_status": "captured_in_probe",
}
with open(sys.argv[1], "w", encoding="utf-8") as handle:
    json.dump(probe, handle)
PY
expect_ok_token "valid identity" "IDENTITY_OK" tool identity --probe "${PROBE}"

mutate_probe() {
  # $1 source, $2 destination, $3 python statement
  run_python - "$1" "$2" "$3" <<'PY'
import json, sys
source, destination, statement = sys.argv[1:4]
data = json.load(open(source))
exec(statement)
json.dump(data, open(destination, "w"))
PY
}
mutate_probe "${PROBE}" "${WORK}/probe-baddb.json" 'data["database"]["name"]="other"'
expect_fail_token "wrong database refused" "IDENTITY_DB_MISMATCH" \
  tool identity --probe "${WORK}/probe-baddb.json"
mutate_probe "${PROBE}" "${WORK}/probe-badrole.json" 'data["database"]["user"]="service_role"'
expect_fail_token "wrong role refused" "IDENTITY_ROLE_MISMATCH" \
  tool identity --probe "${WORK}/probe-badrole.json"
mutate_probe "${PROBE}" "${WORK}/probe-replica.json" 'data["database"]["in_recovery"]=True'
expect_fail_token "replica refused" "IDENTITY_IN_RECOVERY" \
  tool identity --probe "${WORK}/probe-replica.json"
mutate_probe "${PROBE}" "${WORK}/probe-nosi.json" 'data["system_identifier"]=""'
expect_fail_token "missing system identifier refused" "IDENTITY_SYSTEM_IDENTIFIER_UNAVAILABLE" \
  tool identity --probe "${WORK}/probe-nosi.json"
mutate_probe "${PROBE}" "${WORK}/probe-oldtls.json" 'data["ssl"]["version"]="TLSv1.1"'
expect_fail_token "old TLS refused" "IDENTITY_TLS_VERSION" \
  tool identity --probe "${WORK}/probe-oldtls.json"

TARGET="${WORK}/target.json"
PROBE_SHA="$(sha256_file "${KIT_DIR}/01_probe.sql")"
hex64() { run_python -c 'import sys; print(sys.argv[1] * 64)' "$1"; }
printf '{"kind":"direct","host_sha256":"%s","user_sha256":"%s","ref_sha256":"%s","ca_sha256":"%s"}\n' \
  "$(hex64 1)" "$(hex64 2)" "$(hex64 3)" "$(hex64 4)" > "${TARGET}"

build_evidence() {
  tool build --probe "$1" --target "${TARGET}" \
    --manifest-sha "${KIT_MANIFEST_SHA}" --probe-sql-sha "${PROBE_SHA}" --out "$2"
}
if build_evidence "${PROBE}" "${WORK}/baseline.json" >/dev/null 2>&1; then
  ok "evidence build succeeds"
else
  bad "evidence build succeeds"
fi
mutate_probe "${PROBE}" "${WORK}/probe-volatile.json" \
  'data["captured_at_utc"]="2030-01-01T00:00:00.000000+00:00"; data["sessions"]["client_backends"]=9'
if build_evidence "${WORK}/probe-volatile.json" "${WORK}/current-volatile.json" >/dev/null 2>&1; then
  ok "volatile-only document builds"
else
  bad "volatile-only document builds"
fi
expect_ok_token "volatile-only changes verify" "VERIFY OK" \
  tool verify "${WORK}/baseline.json" "${WORK}/current-volatile.json"

mutate_probe "${PROBE}" "${WORK}/probe-stable.json" 'data["relations"][0]["owner"]="attacker"'
build_evidence "${WORK}/probe-stable.json" "${WORK}/current-stable.json" >/dev/null 2>&1 || true
expect_fail_token "stable change fails verification" "STABLE_SECTION_CHANGED" \
  tool verify "${WORK}/baseline.json" "${WORK}/current-stable.json"

/bin/cp -p -- "${WORK}/baseline.json" "${WORK}/baseline-tampered.json"
/bin/cp -p -- "${WORK}/baseline.json.sha256" "${WORK}/baseline-tampered.json.sha256"
printf 'x' >> "${WORK}/baseline-tampered.json"
expect_fail_token "altered baseline byte refused" "SIDECAR_MISMATCH" \
  tool verify "${WORK}/baseline-tampered.json" "${WORK}/current-volatile.json"

/bin/cp -p -- "${WORK}/baseline.json" "${WORK}/baseline-nosidecar.json"
expect_fail_token "missing sidecar refused" "SIDECAR_MISSING" \
  tool verify "${WORK}/baseline-nosidecar.json" "${WORK}/current-volatile.json"

expect_fail_token "recorded baseline anchor enforced" "BASELINE_ANCHOR_MISMATCH" \
  tool check-document --document "${WORK}/baseline.json" --expected-file-sha256 "$(printf '%064d' 0)"

# --------------------------------------------------------------------------------------
# 11. run_psql child environment (local stub; no connection).
# --------------------------------------------------------------------------------------
log "11. run_psql environment"
STUB="${WORK}/stub_psql"
cat > "${STUB}" <<'SH'
#!/bin/bash
printf 'ARGS=%s\n' "$*"
printf 'PGPASSWORD=%s\n' "${PGPASSWORD-<unset>}"
printf 'PGTARGETSESSIONATTRS=%s\n' "${PGTARGETSESSIONATTRS-<unset>}"
printf 'PGOPTIONS=%s\n' "${PGOPTIONS-<unset>}"
printf 'PGSSLMODE=%s\n' "${PGSSLMODE-<unset>}"
printf 'PGSERVICE=%s\n' "${PGSERVICE-<unset>}"
printf 'PGSERVICEFILE=%s\n' "${PGSERVICEFILE-<unset>}"
printf 'PGPASSFILE=%s\n' "${PGPASSFILE-<unset>}"
SH
/bin/chmod 700 "${STUB}"
PSQL="${STUB}"
KIT_SERVICEFILE="${SVC}"
KIT_PASSFILE="${PASS}"
M67H6Q3_PGSERVICE="m67h_test"
out="$(run_psql -c 'select 1')"
case "${out}" in
  *"PGPASSWORD=<unset>"*) ok "psql child has no PGPASSWORD" ;;
  *) bad "psql child has no PGPASSWORD" ;;
esac
case "${out}" in
  *"PGTARGETSESSIONATTRS=read-write"*) ok "psql child forces read-write target attrs" ;;
  *) bad "psql child forces read-write target attrs" ;;
esac
case "${out}" in
  *"PGOPTIONS=-c default_transaction_read_only=on"*) ok "psql child forces a read-only default" ;;
  *) bad "psql child forces a read-only default" ;;
esac
case "${out}" in
  *"PGSSLMODE=verify-full"*) ok "psql child forces verify-full" ;;
  *) bad "psql child forces verify-full" ;;
esac

# --------------------------------------------------------------------------------------
# 12. Cleanup behaviour, migration pins and the offline evidence unit tests.
# --------------------------------------------------------------------------------------
log "12. structural checks"
if "${GREP}" -q 'WORK="\$(/usr/bin/mktemp' "${KIT_DIR}/selftest.sh"; then
  ok "self-test temp directory comes from mktemp"
else
  bad "self-test temp directory comes from mktemp"
fi
if "${GREP}" -q 'M67H6Q3_SELFTEST_OUT' "${KIT_DIR}/selftest.sh"; then
  ok "env-controlled self-test output is explicitly refused"
else
  bad "env-controlled self-test output is explicitly refused"
fi

M67H1_FILE="${REPO}/supabase/migrations/20261024010000_m67h1_instance_scoped_review_keys.sql"
M67H1_SHA="1d8d1b8f99d945db2a6a669221c592553ee44dc07dfbff973221abe981bdc9c9"
if [[ "$(sha256_file "${M67H_FILE}")" == "${M67H_SHA}" ]]; then
  ok "M67H migration byte-identical"
else
  bad "M67H migration byte-identical"
fi
if [[ "$(sha256_file "${M67H1_FILE}")" == "${M67H1_SHA}" ]]; then
  ok "M67H1 migration byte-identical"
else
  bad "M67H1 migration byte-identical"
fi

log "13. offline evidence unit tests"
if run_python "${KIT_DIR}/test_evidence_tool.py" >/dev/null 2>&1; then
  ok "evidence_tool unit tests"
else
  bad "evidence_tool unit tests"
fi

if (( FAILED == 0 )); then
  printf 'SELFTEST PASS tests=%d\n' "${TESTS}"
  exit 0
fi
printf 'SELFTEST FAIL tests=%d failed=%d\n' "${TESTS}" "${FAILED}"
exit 1
