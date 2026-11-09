#!/usr/bin/env bash
# P4 harness — SHARED LIBRARY.
#
# Every P4 script sources this file. It holds the disposable identity constants, the guards,
# and the fresh-database helpers, so the container name, image, label, port and migration
# digest are defined exactly once.
#
# NOTHING HERE RUNS AT SOURCE TIME beyond defining functions and constants. No Docker command,
# no SQL and no database connection is issued by `source lib.sh`.
set -euo pipefail

CONTAINER="${STEELSPEC_P4_CONTAINER:-steelspec-p4}"
PORT="${STEELSPEC_P4_PORT:-55433}"
IMAGE="postgres:17"
LABEL_KEY="steelspec-p4"
LABEL_VALUE="disposable"
CONFIRM_VAR="STEELSPEC_P4_CONFIRM"
CONFIRM_VALUE="yes-disposable"

HARNESS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${HARNESS_DIR}/../../.." && pwd)"
MIGRATION="${REPO_ROOT}/supabase/migrations/20261104000000_p4_document_supersession_integrity.sql"
EXPECTED_SHA256="b6693f7e27d15333c8f780160f49f1407ee8f87472169778df2f19cb18c66a0e"

# Fixture identities. Every id is invented for this harness; no real project id appears.
P1="00000000-0000-4000-8000-000000000001"
P2="00000000-0000-4000-8000-000000000002"
P3="00000000-0000-4000-8000-000000000003"
A="00000000-0000-4000-8000-0000000000a1"
B="00000000-0000-4000-8000-0000000000b1"
C="00000000-0000-4000-8000-0000000000c1"
X="00000000-0000-4000-8000-0000000000a2"
Y="00000000-0000-4000-8000-0000000000b2"

HOLD=3          # seconds the winning session holds the advisory lock
SLEEP_UNIT="0.1"

fail() { printf '\nSTOPPED: %s\n' "$*" >&2; exit 1; }
note() { printf '  %s\n' "$*"; }

# Fail closed if the shell that invokes an entry point carries production credentials.
# The VALUES are never printed; only the variable name is named.
require_no_production_credentials() {
    local name value
    for name in SUPABASE_URL SUPABASE_SERVICE_ROLE_KEY; do
        value="${!name:-}"
        if [ -n "${value}" ]; then
            fail "refusing to run: ${name} is set and non-empty.

This harness must only run against the labelled throwaway container. Unset the variable in
this shell first. Its value has not been printed."
        fi
    done
}

require_confirmation() {
    [ "${!CONFIRM_VAR:-}" = "${CONFIRM_VALUE}" ] || fail "refusing to run without ${CONFIRM_VAR}=${CONFIRM_VALUE}.

This harness creates roles, schemas, databases and a container. Set the variable only when
the target really is the labelled throwaway container:

    export ${CONFIRM_VAR}=${CONFIRM_VALUE}"
    require_no_production_credentials
}

require_docker() {
    command -v docker >/dev/null 2>&1 || fail "docker is not on PATH"
    docker info >/dev/null 2>&1 || fail "no Docker daemon is reachable. Start one first —
'colima start' or Docker Desktop. This harness does not start a container runtime."
}

require_disposable_container() {
    require_confirmation
    [ -n "$(docker ps -a --filter "name=^${CONTAINER}$" --format '{{.Names}}')" ] \
        || fail "no container named ${CONTAINER}. Run 00_preflight.sh first."

    local image
    image="$(docker inspect --format '{{.Config.Image}}' "${CONTAINER}" 2>/dev/null || true)"
    [ "${image}" = "${IMAGE}" ] || fail "${CONTAINER} runs '${image:-<unreadable>}', not ${IMAGE}.
This harness did not create it and will not act on it."

    local label
    label="$(docker inspect \
        --format '{{index .Config.Labels "steelspec-p4"}}' "${CONTAINER}" 2>/dev/null || true)"
    [ "${label}" = "${LABEL_VALUE}" ] || fail "${CONTAINER} does not carry the provenance label
${LABEL_KEY}=${LABEL_VALUE} (read back '${label:-<none>}'); this harness did not create it."

    local port
    port="$(docker inspect \
        --format '{{range $p, $b := .HostConfig.PortBindings}}{{if eq $p "5432/tcp"}}{{range $b}}{{.HostPort}}{{end}}{{end}}{{end}}' \
        "${CONTAINER}" 2>/dev/null || true)"
    [ "${port}" = "${PORT}" ] || fail "${CONTAINER} publishes '${port:-<none>}' for 5432, not ${PORT}."

    docker exec "${CONTAINER}" pg_isready -U postgres >/dev/null 2>&1 \
        || fail "${CONTAINER} is not accepting connections as postgres."
}

require_digest() {
    [ -f "${MIGRATION}" ] || fail "the P4 migration is not at ${MIGRATION}"
    local actual
    actual="$(shasum -a 256 "${MIGRATION}" | awk '{print $1}')"
    [ "${actual}" = "${EXPECTED_SHA256}" ] || fail "the migration on disk does not match the one
this harness was written against.

  expected ${EXPECTED_SHA256}
  actual   ${actual}

Re-read the migration, re-check every assertion, update EXPECTED_SHA256, and only then run."
}

require_server_17() {
    local db="$1" version num
    version="$(psql_ "${db}" -c 'show server_version')"
    num="$(psql_ "${db}" -c "select current_setting('server_version_num')")"
    case "${version}" in
        17.*) : ;;
        *) fail "server version is '${version}', not PostgreSQL 17" ;;
    esac
    [ "${num}" -ge 170000 ] && [ "${num}" -lt 180000 ] \
        || fail "server_version_num is ${num}, outside the PostgreSQL 17 range"
}

# --------------------------------------------------------------------------------------
# psql helpers. The database is ALWAYS the first argument, named exactly once, so a call
# cannot fall through to a default database and report a count from the wrong place.
# --------------------------------------------------------------------------------------
psql_() {
    local db="$1"; shift
    docker exec -i "${CONTAINER}" psql -U postgres -d "${db}" -tA -v ON_ERROR_STOP=1 "$@"
}

psql_c() {
    local db="$1"; local sql="$2"
    docker exec -i "${CONTAINER}" psql -U postgres -d "${db}" -tA -v ON_ERROR_STOP=1 -c "${sql}"
}

psql_file() {
    local db="$1"; local file="$2"
    docker exec -i "${CONTAINER}" psql -U postgres -d "${db}" -v ON_ERROR_STOP=1 -f - < "${file}"
}

# Runs a SQL file and returns its exit code without tripping `set -e` at the call site.
run_sql_expect() {
    local db="$1" file="$2" out="$3" rc=0
    docker exec -i "${CONTAINER}" psql -U postgres -d "${db}" -v ON_ERROR_STOP=1 \
        -f - < "${file}" >"${out}" 2>&1 || rc=$?
    return "${rc}"
}

# --------------------------------------------------------------------------------------
# Database helpers. A scenario NEVER resets in place: it gets a fresh database. The
# append-only/deferred behaviour makes in-place resets indistinguishable from test setup.
# --------------------------------------------------------------------------------------
fresh_schema_db() {
    local name="$1"
    psql_c postgres "drop database if exists \"${name}\"" >/dev/null
    psql_c postgres "create database \"${name}\"" >/dev/null
    docker exec -i "${CONTAINER}" psql -U postgres -d "${name}" -q -v ON_ERROR_STOP=1 \
        -c "set steelspec_p4.disposable = 'yes'" -f - \
        < "${HARNESS_DIR}/01_schema.sql" >/dev/null
}

apply_migration() {
    local db="$1"
    require_digest
    docker exec -i "${CONTAINER}" psql -U postgres -d "${db}" -q -v ON_ERROR_STOP=1 \
        -f - < "${MIGRATION}"
}

fresh_db() {
    local name="$1"
    fresh_schema_db "${name}"
    apply_migration "${name}"
}

# --------------------------------------------------------------------------------------
# Timing. Millisecond resolution is needed to distinguish a blocked session from a fast one.
# --------------------------------------------------------------------------------------
now_ms() {
    if command -v perl >/dev/null 2>&1; then
        perl -MTime::HiRes=time -e 'printf "%.0f\n", time*1000'
    else
        python3 -c 'import time; print(int(time.time()*1000))'
    fi
}

# Waits until at least one advisory lock is held in the named database. This is how the
# harness proves the winning session actually took the lock BEFORE the loser starts.
wait_for_advisory_lock() {
    local db="$1" timeout_ms="${2:-10000}"
    local deadline=$(( $(now_ms) + timeout_ms ))
    while [ "$(now_ms)" -lt "${deadline}" ]; do
        local n
        n="$(psql_c "${db}" "select count(*) from pg_locks l join pg_database d on d.oid = l.database where l.locktype = 'advisory' and d.datname = '${db}'")"
        [ "${n:-0}" -gt 0 ] && return 0
        sleep "${SLEEP_UNIT}"
    done
    return 1
}

# Waits for a SPECIFIC two-int session advisory lock to be held IN THE NAMED DATABASE. The
# isolation tests use this as proof that the losing transaction has run its
# snapshot-establishing statement before the competing insert commits. Advisory locks carry a
# database OID in `pg_locks`; without that restriction a lock on the same key in another
# database would satisfy the wait.
#
# The database name is interpolated into SQL, so it is validated against a strict identifier
# pattern first. The key components are digits. An unsafe value stops the run rather than
# reaching the query.
wait_for_advisory_key() { # db classid objid timeout_ms
    local db="$1" classid="$2" objid="$3" timeout_ms="${4:-10000}"

    case "${db}" in
        ''|*[!a-zA-Z0-9_]*)
            fail "wait_for_advisory_key: refusing an unsafe database name '${db}'"
            ;;
    esac
    case "${classid}" in
        ''|*[!0-9]*) fail "wait_for_advisory_key: refusing a non-numeric classid '${classid}'" ;;
    esac
    case "${objid}" in
        ''|*[!0-9]*) fail "wait_for_advisory_key: refusing a non-numeric objid '${objid}'" ;;
    esac

    local deadline=$(( $(now_ms) + timeout_ms ))
    while [ "$(now_ms)" -lt "${deadline}" ]; do
        local n
        n="$(psql_c "${db}" "select count(*) from pg_locks where locktype = 'advisory' and classid = ${classid} and objid = ${objid} and objsubid = 2 and database = (select oid from pg_database where datname = '${db}')")"
        [ "${n:-0}" -gt 0 ] && return 0
        sleep "${SLEEP_UNIT}"
    done
    return 1
}

# A verbose psql setting makes errors carry their SQLSTATE, e.g. `ERROR:  23514: ...`.
write_verbose_preamble() {
    local file="$1"
    printf '\\set VERBOSITY verbose\n' > "${file}"
}

assert_sqlstate() {
    local file="$1" code="$2" prefix="${3:-}"
    grep -q "ERROR:  ${code}:" "${file}" || grep -q "ERROR:  ${code}" "${file}" || return 1
    [ -z "${prefix}" ] || grep -q "${prefix}" "${file}" || return 1
    return 0
}

# Counts distinct cycle paths in the project-document graph. Zero means acyclic.
cycle_count() {
    psql_c "$1" "
      with recursive edges as (
          select id, supersedes_document_id as predecessor
            from public.project_documents
           where supersedes_document_id is not null
      ),
      walk as (
          select e.id as start_id, e.predecessor as node_id,
                 array[e.id, e.predecessor] as path,
                 (e.predecessor = any (array[e.id])) as is_cycle
            from edges e
          union all
          select w.start_id, e.predecessor, w.path || e.predecessor,
                 (e.predecessor = any (w.path))
            from walk w
            join edges e on e.id = w.node_id
           where not w.is_cycle
      )
      select count(*) from walk where is_cycle;"
}

edge_count() {
    psql_c "${1}" "select count(*) from public.project_documents where supersedes_document_id is not null"
}

# Prints PASS/FAIL/INCONCLUSIVE and returns 0/1/2 so callers can aggregate without turning
# an unproven interleaving into a pass.
verdict() {
    local label="$1" status="$2" detail="${3:-}"
    printf '%s: %s%s\n' "${label}" "${status}" "${detail:+ — ${detail}}"
    case "${status}" in
        PASS) return 0 ;;
        FAIL) return 1 ;;
        INCONCLUSIVE) return 2 ;;
        *) return 3 ;;
    esac
}

cleanup_tmp() {
    [ -n "${TMP_DIR:-}" ] && [ -d "${TMP_DIR:-}" ] && rm -rf "${TMP_DIR}"
}

make_tmp() {
    TMP_DIR="$(mktemp -d -t p4_harness.XXXXXX)"
    trap cleanup_tmp EXIT
}
