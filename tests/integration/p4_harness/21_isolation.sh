#!/usr/bin/env bash
# P4 harness — ISOLATION LEVELS (plan Phase 7).
#
# READ COMMITTED is the level the application uses. REPEATABLE READ and SERIALIZABLE are
# tested because the advisory lock does NOT refresh a snapshot: the design relies on the
# row-locking read raising 40001 when a traversed row changed after the snapshot, and on the
# walk failing closed when a predecessor is invisible.
#
# A 40001 here is the EXPECTED fail-closed outcome, not a defect. A committed cycle is FAIL.
set -euo pipefail

HARNESS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
source "${HARNESS_DIR}/lib.sh"

make_tmp
echo "=== P4 isolation levels (Phase 7) ==="
require_confirmation
require_docker
require_disposable_container
require_digest

PASSES=0
FAILS=0
INCONS=0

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

# Winner-first case. The loser's SQL is expected to block on the advisory lock and then
# resolve according to its isolation level.
run_case() { # db label winner_sql loser_sql expected_code expected_prefix
    local db="$1" label="$2" winner_sql="$3" loser_sql="$4"
    local expect_code="$5" expect_prefix="$6"

    { printf '\\set VERBOSITY verbose\n'; printf '%s\n' "${winner_sql}"; } > "${TMP_DIR}/${label}.w.sql"
    { printf '\\set VERBOSITY verbose\n'; printf '%s\n' "${loser_sql}"; } > "${TMP_DIR}/${label}.l.sql"

    docker exec -i "${CONTAINER}" psql -U postgres -d "${db}" -v ON_ERROR_STOP=1 \
        -f - < "${TMP_DIR}/${label}.w.sql" > "${TMP_DIR}/${label}.w.out" 2>&1 &
    local wpid=$!

    if ! wait_for_advisory_lock "${db}"; then
        wait "${wpid}" || true
        record INCONCLUSIVE "${label}" "the winner never acquired the advisory lock"
        return 2
    fi

    local t0 t1 dur rc=0 control
    control="$(measure_control "${db}")"
    t0=$(now_ms)
    docker exec -i "${CONTAINER}" psql -U postgres -d "${db}" -v ON_ERROR_STOP=1 \
        -f - < "${TMP_DIR}/${label}.l.sql" > "${TMP_DIR}/${label}.l.out" 2>&1 || rc=$?
    t1=$(now_ms); dur=$((t1 - t0))

    local wrc=0
    wait "${wpid}" || wrc=$?

    printf '  %s: loser rc=%s duration=%sms control=%sms winner_rc=%s\n' \
        "${label}" "${rc}" "${dur}" "${control}" "${wrc}"

    if [ "${dur}" -le $(( control + (HOLD * 1000) / 2 )) ]; then
        record INCONCLUSIVE "${label}" "the loser did not measurably wait"
        return 2
    fi

    if [ "${rc}" -eq 0 ]; then
        record FAIL "${label}" "the loser committed; expected ${expect_code}"
        return 1
    fi
    if ! assert_sqlstate "${TMP_DIR}/${label}.l.out" "${expect_code}" "${expect_prefix}"; then
        record FAIL "${label}" "expected ${expect_code} ${expect_prefix}; got: $(tr '\n' ' ' < "${TMP_DIR}/${label}.l.out" | cut -c1-300)"
        return 1
    fi
    if [ "$(cycle_count "${db}")" != "0" ]; then
        record FAIL "${label}" "a cycle persists"
        return 1
    fi
    return 0
}

# --------------------------------------------------------------------------------------
# I1 — READ COMMITTED, opposite edges. Fresh SPI snapshot sees the committed edge.
# --------------------------------------------------------------------------------------
fresh_db p4_i1
if run_case p4_i1 "I1 RC opposite" \
    "begin; update public.project_documents set supersedes_document_id = '${A}' where id = '${B}'; select pg_sleep(${HOLD}); commit;" \
    "begin; update public.project_documents set supersedes_document_id = '${B}' where id = '${A}'; commit;" \
    23514 DOCUMENT_SUPERSESSION_CYCLE_REFUSED; then
    record PASS "I1 RC opposite"
fi

# --------------------------------------------------------------------------------------
# I2 — READ COMMITTED, loser's transaction opens before the winner commits.
# --------------------------------------------------------------------------------------
fresh_db p4_i2
if run_case p4_i2 "I2 RC starts first" \
    "begin; update public.project_documents set supersedes_document_id = '${A}' where id = '${B}'; select pg_sleep(${HOLD}); commit;" \
    "begin; select 1; select pg_sleep(1); update public.project_documents set supersedes_document_id = '${B}' where id = '${A}'; commit;" \
    23514 DOCUMENT_SUPERSESSION_CYCLE_REFUSED; then
    record PASS "I2 RC starts first"
fi

# --------------------------------------------------------------------------------------
# I3 — REPEATABLE READ: SELECT ... FOR UPDATE detects the concurrently updated row.
# --------------------------------------------------------------------------------------
fresh_db p4_i3
if run_case p4_i3 "I3 RR opposite" \
    "begin; update public.project_documents set supersedes_document_id = '${A}' where id = '${B}'; select pg_sleep(${HOLD}); commit;" \
    "begin isolation level repeatable read; select 1; update public.project_documents set supersedes_document_id = '${B}' where id = '${A}'; commit;" \
    40001 ""; then
    record PASS "I3 RR opposite"
fi

# --------------------------------------------------------------------------------------
# I4 — REPEATABLE READ, an inserted predecessor invisible to the snapshot.
#
# TWO-PHASE GATE. The gate session closes the gate (4242,2) BEFORE the loser starts. The
# loser fixes its snapshot, takes the readiness marker (4242,1), then blocks on the gate. The
# gate session waits for the marker, inserts and COMMITS X→B in its own transaction, verifies
# the committed row, and only then releases the gate. No fixed sleep decides the ordering: the
# INSERT statement has returned (and is therefore committed) before the unlock runs.
# --------------------------------------------------------------------------------------
fresh_db p4_i4
XID="00000000-0000-4000-8000-00000000dd01"

# The gate session: close the gate, wait for readiness, insert+commit, verify, release.
{ printf '\\set VERBOSITY verbose\n'; cat <<SQL
set statement_timeout = '30s';
select pg_advisory_lock(4242, 2);
do \$\$
declare n integer;
begin
    for i in 1..100 loop
        select count(*) into n
          from pg_locks
         where locktype = 'advisory' and classid = 4242 and objid = 1 and objsubid = 2
           and database = (select oid from pg_database where datname = 'p4_i4');
        exit when n > 0;
        perform pg_sleep(0.1);
    end loop;
    if n = 0 then
        raise exception 'P4_GATE_READINESS_TIMEOUT';
    end if;
end \$\$;
begin;
insert into public.project_documents (id, project_id, file_name, page_count, supersedes_document_id)
values ('${XID}', '${P1}', 'INVISIBLE-X.pdf', 1, '${B}');
commit;
do \$\$
begin
    if not exists (
        select 1 from public.project_documents
         where id = '${XID}' and supersedes_document_id = '${B}'
    ) then
        raise exception 'P4_GATE_INSERT_NOT_COMMITTED';
    end if;
end \$\$;
do \$\$
begin
    if not pg_advisory_unlock(4242, 2) then
        raise exception 'P4_GATE_RELEASE_FAILED';
    end if;
end \$\$;
SQL
} > "${TMP_DIR}/i4.gate.sql"

# The loser: snapshot, readiness marker, then block on the closed gate.
{ printf '\\set VERBOSITY verbose\n'; cat <<SQL
begin isolation level repeatable read;
set local lock_timeout = '20s';
select 1;
select pg_advisory_lock(4242, 1);
select pg_advisory_lock(4242, 2);
update public.project_documents set supersedes_document_id = '${XID}' where id = '${B}';
commit;
SQL
} > "${TMP_DIR}/i4.l.sql"

docker exec -i "${CONTAINER}" psql -U postgres -d p4_i4 -v ON_ERROR_STOP=1 \
    -f - < "${TMP_DIR}/i4.gate.sql" > "${TMP_DIR}/i4.gate.out" 2>&1 &
i4gate=$!

if ! wait_for_advisory_key p4_i4 4242 2 10000; then
    wait "${i4gate}" || true
    record INCONCLUSIVE "I4 RR invisible insert" "the gate was never closed"
else
    docker exec -i "${CONTAINER}" psql -U postgres -d p4_i4 -v ON_ERROR_STOP=1 \
        -f - < "${TMP_DIR}/i4.l.sql" > "${TMP_DIR}/i4.l.out" 2>&1 &
    i4pid=$!

    gate_rc=0
    wait "${i4gate}" || gate_rc=$?
    i4rc=0
    wait "${i4pid}" || i4rc=$?

    committed="$(psql_c p4_i4 "select count(*) from public.project_documents where id = '${XID}' and supersedes_document_id = '${B}'")"

    if [ "${gate_rc}" -ne 0 ]; then
        if grep -q 'P4_GATE_READINESS_TIMEOUT\|57014' "${TMP_DIR}/i4.gate.out"; then
            record INCONCLUSIVE "I4 RR invisible insert" "the gate timed out before the ordering was established"
        else
            record FAIL "I4 RR invisible insert" "the gate failed: $(tr '\n' ' ' < "${TMP_DIR}/i4.gate.out" | cut -c1-300)"
        fi
    elif [ "${committed}" != "1" ]; then
        record FAIL "I4 RR invisible insert" "the competing insert is not committed"
    elif [ "${i4rc}" -eq 0 ]; then
        record FAIL "I4 RR invisible insert" "the loser committed"
    elif grep -q '55P03' "${TMP_DIR}/i4.l.out"; then
        record INCONCLUSIVE "I4 RR invisible insert" "the loser timed out waiting for the gate"
    elif assert_sqlstate "${TMP_DIR}/i4.l.out" 40001 "DOCUMENT_SUPERSESSION_UNVERIFIABLE"; then
        if [ "$(cycle_count p4_i4)" = "0" ]; then
            record PASS "I4 RR invisible insert"
        else
            record FAIL "I4 RR invisible insert" "a cycle persists"
        fi
    else
        record FAIL "I4 RR invisible insert" "expected 40001 UNVERIFIABLE; got: $(tr '\n' ' ' < "${TMP_DIR}/i4.l.out" | cut -c1-300)"
    fi
fi

# --------------------------------------------------------------------------------------
# I5 — SERIALIZABLE, same shape as I3.
# --------------------------------------------------------------------------------------
fresh_db p4_i5
if run_case p4_i5 "I5 SER opposite" \
    "begin; update public.project_documents set supersedes_document_id = '${A}' where id = '${B}'; select pg_sleep(${HOLD}); commit;" \
    "begin isolation level serializable; select 1; update public.project_documents set supersedes_document_id = '${B}' where id = '${A}'; commit;" \
    40001 ""; then
    record PASS "I5 SER opposite"
fi

# --------------------------------------------------------------------------------------
# I6 — SERIALIZABLE, invisible insert. Same two-phase gate as I4.
# --------------------------------------------------------------------------------------
fresh_db p4_i6
XID="00000000-0000-4000-8000-00000000dd02"

{ printf '\\set VERBOSITY verbose\n'; cat <<SQL
set statement_timeout = '30s';
select pg_advisory_lock(4242, 2);
do \$\$
declare n integer;
begin
    for i in 1..100 loop
        select count(*) into n
          from pg_locks
         where locktype = 'advisory' and classid = 4242 and objid = 1 and objsubid = 2
           and database = (select oid from pg_database where datname = 'p4_i6');
        exit when n > 0;
        perform pg_sleep(0.1);
    end loop;
    if n = 0 then
        raise exception 'P4_GATE_READINESS_TIMEOUT';
    end if;
end \$\$;
begin;
insert into public.project_documents (id, project_id, file_name, page_count, supersedes_document_id)
values ('${XID}', '${P1}', 'INVISIBLE-X-SER.pdf', 1, '${B}');
commit;
do \$\$
begin
    if not exists (
        select 1 from public.project_documents
         where id = '${XID}' and supersedes_document_id = '${B}'
    ) then
        raise exception 'P4_GATE_INSERT_NOT_COMMITTED';
    end if;
end \$\$;
do \$\$
begin
    if not pg_advisory_unlock(4242, 2) then
        raise exception 'P4_GATE_RELEASE_FAILED';
    end if;
end \$\$;
SQL
} > "${TMP_DIR}/i6.gate.sql"

{ printf '\\set VERBOSITY verbose\n'; cat <<SQL
begin isolation level serializable;
set local lock_timeout = '20s';
select 1;
select pg_advisory_lock(4242, 1);
select pg_advisory_lock(4242, 2);
update public.project_documents set supersedes_document_id = '${XID}' where id = '${B}';
commit;
SQL
} > "${TMP_DIR}/i6.l.sql"

docker exec -i "${CONTAINER}" psql -U postgres -d p4_i6 -v ON_ERROR_STOP=1 \
    -f - < "${TMP_DIR}/i6.gate.sql" > "${TMP_DIR}/i6.gate.out" 2>&1 &
i6gate=$!

if ! wait_for_advisory_key p4_i6 4242 2 10000; then
    wait "${i6gate}" || true
    record INCONCLUSIVE "I6 SER invisible insert" "the gate was never closed"
else
    docker exec -i "${CONTAINER}" psql -U postgres -d p4_i6 -v ON_ERROR_STOP=1 \
        -f - < "${TMP_DIR}/i6.l.sql" > "${TMP_DIR}/i6.l.out" 2>&1 &
    i6pid=$!

    gate_rc=0
    wait "${i6gate}" || gate_rc=$?
    i6rc=0
    wait "${i6pid}" || i6rc=$?

    committed="$(psql_c p4_i6 "select count(*) from public.project_documents where id = '${XID}' and supersedes_document_id = '${B}'")"

    if [ "${gate_rc}" -ne 0 ]; then
        if grep -q 'P4_GATE_READINESS_TIMEOUT\|57014' "${TMP_DIR}/i6.gate.out"; then
            record INCONCLUSIVE "I6 SER invisible insert" "the gate timed out before the ordering was established"
        else
            record FAIL "I6 SER invisible insert" "the gate failed: $(tr '\n' ' ' < "${TMP_DIR}/i6.gate.out" | cut -c1-300)"
        fi
    elif [ "${committed}" != "1" ]; then
        record FAIL "I6 SER invisible insert" "the competing insert is not committed"
    elif [ "${i6rc}" -eq 0 ]; then
        record FAIL "I6 SER invisible insert" "the loser committed"
    elif grep -q '55P03' "${TMP_DIR}/i6.l.out"; then
        record INCONCLUSIVE "I6 SER invisible insert" "the loser timed out waiting for the gate"
    elif assert_sqlstate "${TMP_DIR}/i6.l.out" 40001 "DOCUMENT_SUPERSESSION_UNVERIFIABLE"; then
        if [ "$(cycle_count p4_i6)" = "0" ]; then
            record PASS "I6 SER invisible insert"
        else
            record FAIL "I6 SER invisible insert" "a cycle persists"
        fi
    else
        record FAIL "I6 SER invisible insert" "expected 40001 UNVERIFIABLE; got: $(tr '\n' ' ' < "${TMP_DIR}/i6.l.out" | cut -c1-300)"
    fi
fi

# --------------------------------------------------------------------------------------
# I7 — REPEATABLE READ, a VALID race. Either both commit or one gets 40001; a cycle is FAIL.
#      This is deliberately not run through run_case: neither outcome is a failure, so the
#      only assertion is the absence of a cycle.
# --------------------------------------------------------------------------------------
fresh_db p4_i7
{ printf '\\set VERBOSITY verbose\n'; cat <<SQL
begin;
update public.project_documents set supersedes_document_id = '${A}' where id = '${B}';
select pg_sleep(${HOLD});
commit;
SQL
} > "${TMP_DIR}/i7.w.sql"
{ printf '\\set VERBOSITY verbose\n'; cat <<SQL
begin isolation level repeatable read;
select 1;
update public.project_documents set supersedes_document_id = '${B}' where id = '${C}';
commit;
SQL
} > "${TMP_DIR}/i7.l.sql"
docker exec -i "${CONTAINER}" psql -U postgres -d p4_i7 -v ON_ERROR_STOP=1 \
    -f - < "${TMP_DIR}/i7.w.sql" > "${TMP_DIR}/i7.w.out" 2>&1 &
i7w=$!
if wait_for_advisory_lock p4_i7; then
    docker exec -i "${CONTAINER}" psql -U postgres -d p4_i7 -v ON_ERROR_STOP=1 \
        -f - < "${TMP_DIR}/i7.l.sql" > "${TMP_DIR}/i7.l.out" 2>&1 || true
    wait "${i7w}" || true
    if [ "$(cycle_count p4_i7)" = "0" ]; then
        record PASS "I7 RR valid race (no cycle; 40001 or both committed)"
    else
        record FAIL "I7 RR valid race" "a cycle persists"
    fi
else
    wait "${i7w}" || true
    record INCONCLUSIVE "I7 RR valid race" "the winner never acquired the advisory lock"
fi

# --------------------------------------------------------------------------------------
# I8 — READ COMMITTED, invisible-insert shape: the row IS visible, so the cycle is caught.
# --------------------------------------------------------------------------------------
fresh_db p4_i8
XID="00000000-0000-4000-8000-00000000dd03"
psql_c p4_i8 "insert into public.project_documents (id, project_id, file_name, page_count, supersedes_document_id) values ('${XID}', '${P1}', 'VISIBLE-X.pdf', 1, '${B}')" >/dev/null
{ printf '\\set VERBOSITY verbose\n'; cat <<SQL
begin;
update public.project_documents set supersedes_document_id = '${XID}' where id = '${B}';
commit;
SQL
} > "${TMP_DIR}/i8.sql"
i8rc=0
docker exec -i "${CONTAINER}" psql -U postgres -d p4_i8 -v ON_ERROR_STOP=1 \
    -f - < "${TMP_DIR}/i8.sql" > "${TMP_DIR}/i8.out" 2>&1 || i8rc=$?
if [ "${i8rc}" -ne 0 ] && assert_sqlstate "${TMP_DIR}/i8.out" 23514 "DOCUMENT_SUPERSESSION_CYCLE_REFUSED"; then
    record PASS "I8 RC invisible-insert shape"
else
    record FAIL "I8 RC invisible-insert shape" "expected 23514; got: $(tr '\n' ' ' < "${TMP_DIR}/i8.out" | cut -c1-300)"
fi

echo
echo "isolation: ${PASSES} passed, ${FAILS} failed, ${INCONS} inconclusive"
[ "${FAILS}" -eq 0 ] || exit 1
[ "${INCONS}" -eq 0 ] || exit 2
