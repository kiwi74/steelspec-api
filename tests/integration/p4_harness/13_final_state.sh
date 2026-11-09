#!/usr/bin/env bash
# P4 harness — DEFERRED FINAL-STATE CHECKS (plan Phase 5).
#
# These scenarios need explicit transactions and a real COMMIT, which a DO block cannot
# provide. Each runs in its own psql session against a fresh database.
#
# The point of F1/F2 is that the deferred event must validate the FINAL row, not the
# intermediate NEW tuple. F3b/F6 prove the deferred backstop works with the per-row guard
# disabled. F4 proves a row inserted and deleted in one transaction queues no false failure.
set -euo pipefail

HARNESS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
source "${HARNESS_DIR}/lib.sh"

make_tmp
echo "=== P4 deferred final-state checks (Phase 5) ==="
require_confirmation
require_docker
require_disposable_container
require_digest

PASSES=0
FAILS=0

record() { # status label detail
    local status="$1" label="$2" detail="${3:-}"
    printf '%s: %s%s\n' "${label}" "${status}" "${detail:+ — ${detail}}"
    if [ "${status}" = "PASS" ]; then PASSES=$((PASSES + 1)); else FAILS=$((FAILS + 1)); fi
}

tx() { # db name sql -> rc, output in ${TMP_DIR}/<name>.out
    local db="$1" name="$2" sql="$3" rc=0
    { printf '\\set VERBOSITY verbose\n'; printf '%s\n' "${sql}"; } > "${TMP_DIR}/${name}.sql"
    docker exec -i "${CONTAINER}" psql -U postgres -d "${db}" -v ON_ERROR_STOP=1 \
        -f - < "${TMP_DIR}/${name}.sql" > "${TMP_DIR}/${name}.out" 2>&1 || rc=$?
    return "${rc}"
}

cycle_count() { # db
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

reset_edges() { # db
    psql_c "$1" "update public.project_documents set supersedes_document_id = null where project_id = '${P1}'" >/dev/null
}

fresh_db p4_final
require_server_17 p4_final

A_ID="${A}"; B_ID="${B}"; C_ID="${C}"

# --------------------------------------------------------------------------------------
# F1 — an edge added then removed in one transaction must commit.
# --------------------------------------------------------------------------------------
reset_edges p4_final
if tx p4_final f1 "begin;
update public.project_documents set supersedes_document_id = '${A_ID}' where id = '${B_ID}';
update public.project_documents set supersedes_document_id = null where id = '${B_ID}';
commit;"; then
    final="$(psql_c p4_final "select coalesce(supersedes_document_id::text, 'null') from public.project_documents where id = '${B_ID}'")"
    [ "${final}" = "null" ] && record PASS "F1 add-then-remove" || record FAIL "F1 add-then-remove" "final edge ${final}"
else
    record FAIL "F1 add-then-remove" "$(tr '\n' ' ' < "${TMP_DIR}/f1.out" | cut -c1-300)"
fi

# --------------------------------------------------------------------------------------
# F2 — an edge changed from B to C in one transaction must commit against the final edge.
# --------------------------------------------------------------------------------------
reset_edges p4_final
if tx p4_final f2 "begin;
update public.project_documents set supersedes_document_id = '${A_ID}' where id = '${B_ID}';
update public.project_documents set supersedes_document_id = '${C_ID}' where id = '${B_ID}';
commit;"; then
    final="$(psql_c p4_final "select supersedes_document_id from public.project_documents where id = '${B_ID}'")"
    [ "${final}" = "${C_ID}" ] && record PASS "F2 change B to C" || record FAIL "F2 change B to C" "final edge ${final}"
else
    record FAIL "F2 change B to C" "$(tr '\n' ' ' < "${TMP_DIR}/f2.out" | cut -c1-300)"
fi

# --------------------------------------------------------------------------------------
# F3a — a genuine final cycle, per-row guard enabled: refused before commit.
# --------------------------------------------------------------------------------------
reset_edges p4_final
if tx p4_final f3a "begin;
update public.project_documents set supersedes_document_id = '${A_ID}' where id = '${B_ID}';
update public.project_documents set supersedes_document_id = '${B_ID}' where id = '${A_ID}';
commit;"; then
    record FAIL "F3a final cycle (guard on)" "the cycle committed"
else
    if assert_sqlstate "${TMP_DIR}/f3a.out" 23514 "DOCUMENT_SUPERSESSION_CYCLE_REFUSED" \
       && [ "$(cycle_count p4_final)" = "0" ]; then
        record PASS "F3a final cycle (guard on)"
    else
        record FAIL "F3a final cycle (guard on)" "$(tr '\n' ' ' < "${TMP_DIR}/f3a.out" | cut -c1-300)"
    fi
fi

# --------------------------------------------------------------------------------------
# F3b — the same cycle with the per-row guard disabled: the deferred check must refuse it
#        at COMMIT. The guard is re-enabled unconditionally afterwards.
# --------------------------------------------------------------------------------------
reset_edges p4_final
psql_c p4_final "alter table public.project_documents disable trigger project_documents_supersession_guard" >/dev/null
if tx p4_final f3b "begin;
update public.project_documents set supersedes_document_id = '${A_ID}' where id = '${B_ID}';
update public.project_documents set supersedes_document_id = '${B_ID}' where id = '${A_ID}';
commit;"; then
    record FAIL "F3b deferred backstop" "the cycle committed with the guard disabled"
else
    if assert_sqlstate "${TMP_DIR}/f3b.out" 23514 "DOCUMENT_SUPERSESSION_CYCLE_REFUSED" \
       && [ "$(cycle_count p4_final)" = "0" ]; then
        record PASS "F3b deferred backstop"
    else
        record FAIL "F3b deferred backstop" "$(tr '\n' ' ' < "${TMP_DIR}/f3b.out" | cut -c1-300)"
    fi
fi
psql_c p4_final "alter table public.project_documents enable trigger project_documents_supersession_guard" >/dev/null

# --------------------------------------------------------------------------------------
# F4 — a row inserted and deleted in one transaction must commit without a false failure.
# --------------------------------------------------------------------------------------
reset_edges p4_final
if tx p4_final f4 "begin;
insert into public.project_documents (id, project_id, file_name, page_count)
values ('00000000-0000-4000-8000-00000000cc01', '${P1}', 'TEMP-INSERT-DELETE.pdf', 1);
delete from public.project_documents where id = '00000000-0000-4000-8000-00000000cc01';
commit;"; then
    [ "$(psql_c p4_final "select count(*) from public.project_documents where id = '00000000-0000-4000-8000-00000000cc01'")" = "0" ] \
        && record PASS "F4 insert-then-delete" \
        || record FAIL "F4 insert-then-delete" "the row persisted"
else
    record FAIL "F4 insert-then-delete" "$(tr '\n' ' ' < "${TMP_DIR}/f4.out" | cut -c1-300)"
fi

# --------------------------------------------------------------------------------------
# F5 — a multi-row single statement that creates a cycle, guard enabled.
# --------------------------------------------------------------------------------------
reset_edges p4_final
if tx p4_final f5 "begin;
update public.project_documents
   set supersedes_document_id = (case id
         when '${A_ID}' then '${B_ID}'
         when '${B_ID}' then '${A_ID}'
       end)::uuid
 where id in ('${A_ID}', '${B_ID}');
commit;"; then
    record FAIL "F5 multi-row statement" "the cycle committed"
else
    if assert_sqlstate "${TMP_DIR}/f5.out" 23514 "DOCUMENT_SUPERSESSION_CYCLE_REFUSED" \
       && [ "$(cycle_count p4_final)" = "0" ]; then
        record PASS "F5 multi-row statement"
    else
        record FAIL "F5 multi-row statement" "$(tr '\n' ' ' < "${TMP_DIR}/f5.out" | cut -c1-300)"
    fi
fi

# --------------------------------------------------------------------------------------
# F6 — the same multi-row statement with the per-row guard disabled: the deferred check
#        must catch what the per-row guard could not see.
# --------------------------------------------------------------------------------------
reset_edges p4_final
psql_c p4_final "alter table public.project_documents disable trigger project_documents_supersession_guard" >/dev/null
if tx p4_final f6 "begin;
update public.project_documents
   set supersedes_document_id = (case id
         when '${A_ID}' then '${B_ID}'
         when '${B_ID}' then '${A_ID}'
       end)::uuid
 where id in ('${A_ID}', '${B_ID}');
commit;"; then
    record FAIL "F6 deferred catches multi-row" "the cycle committed with the guard disabled"
else
    if assert_sqlstate "${TMP_DIR}/f6.out" 23514 "DOCUMENT_SUPERSESSION_CYCLE_REFUSED" \
       && [ "$(cycle_count p4_final)" = "0" ]; then
        record PASS "F6 deferred catches multi-row"
    else
        record FAIL "F6 deferred catches multi-row" "$(tr '\n' ' ' < "${TMP_DIR}/f6.out" | cut -c1-300)"
    fi
fi
psql_c p4_final "alter table public.project_documents enable trigger project_documents_supersession_guard" >/dev/null

echo
echo "final-state checks: ${PASSES} passed, ${FAILS} failed"
[ "${FAILS}" -eq 0 ] || exit 1
