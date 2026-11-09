#!/usr/bin/env bash
# P4 harness — CONCURRENCY UNDER READ COMMITTED, AND DEADLOCK CONTAINMENT (plan Phase 6).
#
# Overlap is ESTABLISHED, not assumed. Before a blocking scenario, the harness waits until the
# winning session actually holds an advisory lock in the target database (pg_locks). The
# losing session's elapsed time is then compared with a measured control; a loser that did not
# measurably wait is INCONCLUSIVE, never PASS.
set -euo pipefail

HARNESS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
source "${HARNESS_DIR}/lib.sh"

make_tmp
echo "=== P4 concurrency (Phase 6, READ COMMITTED) ==="
require_confirmation
require_docker
require_disposable_container
require_digest

PASSES=0
FAILS=0
INCONS=0
CONTROL_MS=0

record() { # status label detail
    local status="$1" label="$2" detail="${3:-}"
    printf '%s: %s%s\n' "${label}" "${status}" "${detail:+ — ${detail}}"
    case "${status}" in
        PASS) PASSES=$((PASSES + 1)) ;;
        FAIL) FAILS=$((FAILS + 1)) ;;
        INCONCLUSIVE) INCONS=$((INCONS + 1)) ;;
    esac
}

measure_control() { # db -> milliseconds
    local db="$1" t0 t1
    t0=$(now_ms)
    psql_c "${db}" "update public.project_documents set page_count = page_count where id = '${Y}'" >/dev/null
    t1=$(now_ms)
    echo $((t1 - t0))
}

# Runs a winner in the background and a loser after the winner's advisory lock is observed.
#   $1 db  $2 label  $3 winner sql  $4 loser sql
#   $5 expected SQLSTATE for the loser ("" means success)
#   $6 expected message prefix (optional)
#   $7 "yes" if the loser must measurably wait, "no" if it must not
run_pair() {
    local db="$1" label="$2" winner_sql="$3" loser_sql="$4"
    local expect_code="$5" expect_prefix="$6" expect_wait="$7"

    { printf '\\set VERBOSITY verbose\n'; printf '%s\n' "${winner_sql}"; } > "${TMP_DIR}/${label}.winner.sql"
    { printf '\\set VERBOSITY verbose\n'; printf '%s\n' "${loser_sql}"; } > "${TMP_DIR}/${label}.loser.sql"

    docker exec -i "${CONTAINER}" psql -U postgres -d "${db}" -v ON_ERROR_STOP=1 \
        -f - < "${TMP_DIR}/${label}.winner.sql" > "${TMP_DIR}/${label}.winner.out" 2>&1 &
    local wpid=$!

    if ! wait_for_advisory_lock "${db}"; then
        wait "${wpid}" || true
        record INCONCLUSIVE "${label}" "the winner never acquired the advisory lock"
        return 2
    fi

    local t0 t1 dur rc=0
    t0=$(now_ms)
    docker exec -i "${CONTAINER}" psql -U postgres -d "${db}" -v ON_ERROR_STOP=1 \
        -f - < "${TMP_DIR}/${label}.loser.sql" > "${TMP_DIR}/${label}.loser.out" 2>&1 || rc=$?
    t1=$(now_ms)
    dur=$((t1 - t0))

    local wrc=0
    wait "${wpid}" || wrc=$?

    local waited=0
    [ "${dur}" -gt $(( CONTROL_MS + (HOLD * 1000) / 2 )) ] && waited=1
    printf '  %s: loser rc=%s duration=%sms control=%sms waited=%s winner_rc=%s\n' \
        "${label}" "${rc}" "${dur}" "${CONTROL_MS}" "${waited}" "${wrc}"

    if [ "${expect_wait}" = "yes" ] && [ "${waited}" -ne 1 ]; then
        record INCONCLUSIVE "${label}" "the loser did not measurably wait"
        return 2
    fi
    if [ "${expect_wait}" = "no" ] && [ "${waited}" -eq 1 ]; then
        record FAIL "${label}" "the loser waited where no contention was expected"
        return 1
    fi

    if [ -n "${expect_code}" ]; then
        if [ "${rc}" -eq 0 ]; then
            record FAIL "${label}" "expected refusal ${expect_code}; the loser committed"
            return 1
        fi
        if ! assert_sqlstate "${TMP_DIR}/${label}.loser.out" "${expect_code}" "${expect_prefix}"; then
            record FAIL "${label}" "expected ${expect_code} ${expect_prefix}; got: $(tr '\n' ' ' < "${TMP_DIR}/${label}.loser.out" | cut -c1-300)"
            return 1
        fi
    else
        if [ "${rc}" -ne 0 ]; then
            record FAIL "${label}" "expected success; got: $(tr '\n' ' ' < "${TMP_DIR}/${label}.loser.out" | cut -c1-300)"
            return 1
        fi
    fi

    if [ "${wrc}" -ne 0 ]; then
        record FAIL "${label}" "the winner failed: $(tr '\n' ' ' < "${TMP_DIR}/${label}.winner.out" | cut -c1-300)"
        return 1
    fi
    return 0
}

# --------------------------------------------------------------------------------------
# C1 — opposite edges; the winner sets B→A, the loser sets A→B.
# --------------------------------------------------------------------------------------
fresh_db p4_c1
CONTROL_MS="$(measure_control p4_c1)"
if run_pair p4_c1 "C1" \
    "begin; update public.project_documents set supersedes_document_id = '${A}' where id = '${B}'; select pg_sleep(${HOLD}); commit;" \
    "begin; update public.project_documents set supersedes_document_id = '${B}' where id = '${A}'; commit;" \
    23514 DOCUMENT_SUPERSESSION_CYCLE_REFUSED yes; then
    if [ "$(edge_count p4_c1)" = "1" ] && [ "$(cycle_count p4_c1)" = "0" ]; then
        record PASS "C1 opposite edges"
    else
        record FAIL "C1 opposite edges" "post-state edges=$(edge_count p4_c1) cycles=$(cycle_count p4_c1)"
    fi
fi

# --------------------------------------------------------------------------------------
# C1b — the mirror order.
# --------------------------------------------------------------------------------------
fresh_db p4_c1b
CONTROL_MS="$(measure_control p4_c1b)"
if run_pair p4_c1b "C1b" \
    "begin; update public.project_documents set supersedes_document_id = '${B}' where id = '${A}'; select pg_sleep(${HOLD}); commit;" \
    "begin; update public.project_documents set supersedes_document_id = '${A}' where id = '${B}'; commit;" \
    23514 DOCUMENT_SUPERSESSION_CYCLE_REFUSED yes; then
    if [ "$(edge_count p4_c1b)" = "1" ] && [ "$(cycle_count p4_c1b)" = "0" ]; then
        record PASS "C1b mirror order"
    else
        record FAIL "C1b mirror order" "post-state edges=$(edge_count p4_c1b) cycles=$(cycle_count p4_c1b)"
    fi
fi

# --------------------------------------------------------------------------------------
# C2 — different projects do not contend (the lock is project-scoped).
# --------------------------------------------------------------------------------------
fresh_db p4_c2
CONTROL_MS="$(measure_control p4_c2)"
if run_pair p4_c2 "C2" \
    "begin; update public.project_documents set supersedes_document_id = '${A}' where id = '${B}'; select pg_sleep(${HOLD}); commit;" \
    "begin; update public.project_documents set supersedes_document_id = '${X}' where id = '${Y}'; commit;" \
    "" "" no; then
    if [ "$(edge_count p4_c2)" = "2" ] && [ "$(cycle_count p4_c2)" = "0" ]; then
        record PASS "C2 different projects"
    else
        record FAIL "C2 different projects" "post-state edges=$(edge_count p4_c2)"
    fi
fi

# --------------------------------------------------------------------------------------
# C3 — a rollback releases the transaction-scoped lock.
# --------------------------------------------------------------------------------------
fresh_db p4_c3
CONTROL_MS="$(measure_control p4_c3)"
if run_pair p4_c3 "C3" \
    "begin; update public.project_documents set supersedes_document_id = '${A}' where id = '${B}'; select pg_sleep(${HOLD}); rollback;" \
    "begin; update public.project_documents set supersedes_document_id = '${B}' where id = '${C}'; commit;" \
    "" "" yes; then
    if [ "$(edge_count p4_c3)" = "1" ] && [ "$(cycle_count p4_c3)" = "0" ]; then
        record PASS "C3 rollback releases lock"
    else
        record FAIL "C3 rollback releases lock" "post-state edges=$(edge_count p4_c3)"
    fi
fi

# --------------------------------------------------------------------------------------
# C4 — the loser opens its transaction before the winner commits, then waits.
# --------------------------------------------------------------------------------------
fresh_db p4_c4
CONTROL_MS="$(measure_control p4_c4)"
if run_pair p4_c4 "C4" \
    "begin; update public.project_documents set supersedes_document_id = '${A}' where id = '${B}'; select pg_sleep(${HOLD}); commit;" \
    "begin; select 1; select pg_sleep(1); update public.project_documents set supersedes_document_id = '${B}' where id = '${A}'; commit;" \
    23514 DOCUMENT_SUPERSESSION_CYCLE_REFUSED yes; then
    if [ "$(cycle_count p4_c4)" = "0" ]; then
        record PASS "C4 starts before commit, then waits"
    else
        record FAIL "C4 starts before commit, then waits" "a cycle persists"
    fi
fi

# --------------------------------------------------------------------------------------
# D1 — two transactions writing edges in two projects in opposite lock order deadlock.
#      One aborts with 40P01; no cycle may survive.
# --------------------------------------------------------------------------------------
fresh_db p4_dl
{ printf '\\set VERBOSITY verbose\n'; cat <<SQL
begin;
update public.project_documents set supersedes_document_id = '${A}' where id = '${B}';
select pg_sleep(1);
update public.project_documents set supersedes_document_id = '${X}' where id = '${Y}';
commit;
SQL
} > "${TMP_DIR}/dl_a.sql"
{ printf '\\set VERBOSITY verbose\n'; cat <<SQL
begin;
update public.project_documents set supersedes_document_id = '${X}' where id = '${Y}';
select pg_sleep(1);
update public.project_documents set supersedes_document_id = '${A}' where id = '${B}';
commit;
SQL
} > "${TMP_DIR}/dl_b.sql"

docker exec -i "${CONTAINER}" psql -U postgres -d p4_dl -v ON_ERROR_STOP=1 \
    -f - < "${TMP_DIR}/dl_a.sql" > "${TMP_DIR}/dl_a.out" 2>&1 &
dla=$!
if ! wait_for_advisory_lock p4_dl; then
    wait "${dla}" || true
    record INCONCLUSIVE "D1 deadlock" "the first session never took its lock"
else
    sleep 0.3
    docker exec -i "${CONTAINER}" psql -U postgres -d p4_dl -v ON_ERROR_STOP=1 \
        -f - < "${TMP_DIR}/dl_b.sql" > "${TMP_DIR}/dl_b.out" 2>&1 &
    dlb=$!
    ra=0; rb=0
    wait "${dla}" || ra=$?
    wait "${dlb}" || rb=$?
    if grep -q "40P01" "${TMP_DIR}/dl_a.out" || grep -q "40P01" "${TMP_DIR}/dl_b.out"; then
        if [ "$(cycle_count p4_dl)" = "0" ]; then
            record PASS "D1 deadlock contained" "one session aborted with 40P01; no cycle"
        else
            record FAIL "D1 deadlock contained" "a cycle persists"
        fi
    elif [ "${ra}" -eq 0 ] && [ "${rb}" -eq 0 ]; then
        record INCONCLUSIVE "D1 deadlock contained" "both sessions committed; deadlock not demonstrated"
    else
        record FAIL "D1 deadlock contained" "a session failed without 40P01: $(tr '\n' ' ' < "${TMP_DIR}/dl_a.out" | cut -c1-200) / $(tr '\n' ' ' < "${TMP_DIR}/dl_b.out" | cut -c1-200)"
    fi
fi

echo
echo "concurrency: ${PASSES} passed, ${FAILS} failed, ${INCONS} inconclusive"
[ "${FAILS}" -eq 0 ] || exit 1
[ "${INCONS}" -eq 0 ] || exit 2
