#!/usr/bin/env bash
# P4 harness — CONSTRAINT-DEFINITION CONFLICTS (plan Phase 3).
#
# Each scenario builds a fresh schema-only database, plants a wrong or partially validated
# object under the expected name, then applies the migration and asserts that it FAILS, names
# the right reason, and rolls back every object it would otherwise have created.
set -euo pipefail

HARNESS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
source "${HARNESS_DIR}/lib.sh"

make_tmp
echo "=== P4 constraint-definition conflicts (Phase 3) ==="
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

p4_object_count() {
    # Counts the objects the MIGRATION would create: its three functions and its two
    # triggers. The composite FK is excluded because one scenario (P3.8) pre-creates a
    # correct-but-unvalidated one on purpose, and its survival after rollback is expected.
    local db="$1"
    psql_c "${db}" "
      select
        (select count(*) from pg_proc p join pg_namespace n on n.oid = p.pronamespace
          where n.nspname = 'public'
            and p.proname like 'project_documents_supersession_%')
      + (select count(*) from pg_trigger t
          where t.tgrelid = 'public.project_documents'::regclass
            and not t.tgisinternal
            and t.tgname like 'project_documents_supersession_%')"
}

apply_expect_failure() { # db out -> rc
    local db="$1" out="$2" rc=0
    docker exec -i "${CONTAINER}" psql -U postgres -d "${db}" -v ON_ERROR_STOP=1 \
        -f - < "${MIGRATION}" >"${out}" 2>&1 || rc=$?
    return "${rc}"
}

assert_failure() { # label db out pattern
    local label="$1" db="$2" out="$3" pattern="$4"
    if grep -q "${pattern}" "${out}"; then
        :
    else
        record FAIL "${label}" "expected ${pattern}; output: $(tr '\n' ' ' < "${out}" | cut -c1-300)"
        return 1
    fi
    local n
    n="$(p4_object_count "${db}")"
    if [ "${n}" != "0" ]; then
        record FAIL "${label}" "rollback left ${n} P4 object(s)"
        return 1
    fi
    record PASS "${label}"
}

# --------------------------------------------------------------------------------------
# P3.1 — a CHECK holding the unique-key name.
# --------------------------------------------------------------------------------------
db=p4_conf1
fresh_schema_db "${db}"
psql_c "${db}" "alter table public.project_documents add constraint project_documents_project_id_id_key check (true)" >/dev/null
if apply_expect_failure "${db}" "${TMP_DIR}/p31.out"; then
    record FAIL "P3.1 wrong unique type" "migration succeeded"
else
    ok=1
    if ! grep -q "P4_CONSTRAINT_DEFINITION_CONFLICT" "${TMP_DIR}/p31.out"; then
        echo "  detail: expected P4_CONSTRAINT_DEFINITION_CONFLICT; got: $(tr '\n' ' ' < "${TMP_DIR}/p31.out" | cut -c1-300)"
        ok=0
    fi
    if [ "$(p4_object_count "${db}")" != "0" ]; then
        echo "  detail: rollback left P4 functions or triggers"
        ok=0
    fi
    if [ "$(psql_c "${db}" "select count(*) from pg_constraint where conrelid = 'public.project_documents'::regclass and conname = 'project_documents_project_id_id_key' and contype = 'c' and pg_get_constraintdef(oid) like 'CHECK (true)%'")" != "1" ]; then
        echo "  detail: the pre-existing CHECK is missing or has been altered"
        ok=0
    fi
    if [ "${ok}" -eq 1 ]; then
        record PASS "P3.1 wrong unique type"
    else
        record FAIL "P3.1 wrong unique type" "see detail above"
    fi
fi

# --------------------------------------------------------------------------------------
# P3.2 — the right type, the wrong column order.
# --------------------------------------------------------------------------------------
db=p4_conf2
fresh_schema_db "${db}"
psql_c "${db}" "alter table public.project_documents add constraint project_documents_project_id_id_key unique (id, project_id)" >/dev/null
if apply_expect_failure "${db}" "${TMP_DIR}/p32.out"; then
    record FAIL "P3.2 wrong unique columns" "migration succeeded"
else
    ok=1
    if ! grep -q "P4_CONSTRAINT_DEFINITION_CONFLICT" "${TMP_DIR}/p32.out"; then
        echo "  detail: expected P4_CONSTRAINT_DEFINITION_CONFLICT; got: $(tr '\n' ' ' < "${TMP_DIR}/p32.out" | cut -c1-300)"
        ok=0
    fi
    if [ "$(p4_object_count "${db}")" != "0" ]; then
        echo "  detail: rollback left P4 functions or triggers"
        ok=0
    fi
    if [ "$(psql_c "${db}" "select count(*) from pg_constraint where conrelid = 'public.project_documents'::regclass and conname = 'project_documents_project_id_id_key' and contype = 'u' and pg_get_constraintdef(oid) = 'UNIQUE (id, project_id)'")" != "1" ]; then
        echo "  detail: the pre-existing UNIQUE (id, project_id) is missing or has been altered"
        ok=0
    fi
    if [ "${ok}" -eq 1 ]; then
        record PASS "P3.2 wrong unique columns"
    else
        record FAIL "P3.2 wrong unique columns" "see detail above"
    fi
fi

# --------------------------------------------------------------------------------------
# P3.3 — an index, not a constraint, holding the name.
# --------------------------------------------------------------------------------------
db=p4_conf3
fresh_schema_db "${db}"
psql_c "${db}" "create index project_documents_project_id_id_key on public.project_documents (id)" >/dev/null
if apply_expect_failure "${db}" "${TMP_DIR}/p33.out"; then
    record FAIL "P3.3 index name conflict" "migration succeeded"
else
    assert_failure "P3.3 index name conflict" "${db}" "${TMP_DIR}/p33.out" "P4_OBJECT_NAME_CONFLICT"
fi

# Wrong-FK scenarios need a unique target so the WRONG constraint can itself be created.
prepare_wrong_fk_db() { # db
    fresh_schema_db "$1"
    psql_c "$1" "alter table public.project_documents add constraint p4_temp_key unique (project_id, id)" >/dev/null
}

# --------------------------------------------------------------------------------------
# P3.4 — ON DELETE CASCADE instead of RESTRICT.
# --------------------------------------------------------------------------------------
db=p4_conf4
prepare_wrong_fk_db "${db}"
psql_c "${db}" "alter table public.project_documents add constraint project_documents_supersedes_same_project_fkey foreign key (project_id, supersedes_document_id) references public.project_documents (project_id, id) on delete cascade" >/dev/null
if apply_expect_failure "${db}" "${TMP_DIR}/p34.out"; then
    record FAIL "P3.4 wrong ON DELETE" "migration succeeded"
else
    assert_failure "P3.4 wrong ON DELETE" "${db}" "${TMP_DIR}/p34.out" "P4_CONSTRAINT_DEFINITION_CONFLICT"
fi

# --------------------------------------------------------------------------------------
# P3.5 — ON UPDATE CASCADE instead of NO ACTION.
# --------------------------------------------------------------------------------------
db=p4_conf5
prepare_wrong_fk_db "${db}"
psql_c "${db}" "alter table public.project_documents add constraint project_documents_supersedes_same_project_fkey foreign key (project_id, supersedes_document_id) references public.project_documents (project_id, id) on delete restrict on update cascade" >/dev/null
if apply_expect_failure "${db}" "${TMP_DIR}/p35.out"; then
    record FAIL "P3.5 wrong ON UPDATE" "migration succeeded"
else
    assert_failure "P3.5 wrong ON UPDATE" "${db}" "${TMP_DIR}/p35.out" "P4_CONSTRAINT_DEFINITION_CONFLICT"
fi

# --------------------------------------------------------------------------------------
# P3.6 — MATCH FULL instead of MATCH SIMPLE.
# --------------------------------------------------------------------------------------
db=p4_conf6
prepare_wrong_fk_db "${db}"
# MATCH FULL cannot coexist with rows whose predecessor is NULL; clear the fixtures first.
psql_c "${db}" "delete from public.project_documents" >/dev/null
psql_c "${db}" "alter table public.project_documents add constraint project_documents_supersedes_same_project_fkey foreign key (project_id, supersedes_document_id) references public.project_documents (project_id, id) match full on delete restrict" >/dev/null
if apply_expect_failure "${db}" "${TMP_DIR}/p36.out"; then
    record FAIL "P3.6 wrong MATCH" "migration succeeded"
else
    assert_failure "P3.6 wrong MATCH" "${db}" "${TMP_DIR}/p36.out" "P4_CONSTRAINT_DEFINITION_CONFLICT"
fi

# --------------------------------------------------------------------------------------
# P3.7 — the correct FK, present but NOT VALID, with clean data. The migration must adopt
#        it and validate it; this is the one conflict scenario that ends in success.
# --------------------------------------------------------------------------------------
db=p4_conf7
prepare_wrong_fk_db "${db}"
psql_c "${db}" "alter table public.project_documents add constraint project_documents_supersedes_same_project_fkey foreign key (project_id, supersedes_document_id) references public.project_documents (project_id, id) on delete restrict not valid" >/dev/null
rc=0
docker exec -i "${CONTAINER}" psql -U postgres -d "${db}" -v ON_ERROR_STOP=1 \
    -f - < "${MIGRATION}" >"${TMP_DIR}/p37.out" 2>&1 || rc=$?
if [ "${rc}" -ne 0 ]; then
    record FAIL "P3.7 correct NOT VALID clean" "migration failed: $(tr '\n' ' ' < "${TMP_DIR}/p37.out" | cut -c1-300)"
else
    validated="$(psql_c "${db}" "select convalidated from pg_constraint where conrelid = 'public.project_documents'::regclass and conname = 'project_documents_supersedes_same_project_fkey'")"
    if [ "${validated}" = "t" ]; then
        record PASS "P3.7 correct NOT VALID clean"
    else
        record FAIL "P3.7 correct NOT VALID clean" "constraint was not validated"
    fi
fi

# --------------------------------------------------------------------------------------
# P3.8 — the correct FK, NOT VALID, with one invalid cross-project row. Validation must
#        fail and the whole migration must roll back.
# --------------------------------------------------------------------------------------
db=p4_conf8
prepare_wrong_fk_db "${db}"
psql_c "${db}" "alter table public.project_documents add constraint project_documents_supersedes_same_project_fkey foreign key (project_id, supersedes_document_id) references public.project_documents (project_id, id) on delete restrict not valid" >/dev/null
# Insert a cross-project edge with referential triggers disabled, then restore them.
psql_c "${db}" "set session_replication_role = replica; insert into public.project_documents (id, project_id, file_name, page_count, supersedes_document_id) values ('00000000-0000-4000-8000-00000000ff01', '00000000-0000-4000-8000-000000000001', 'INVALID-CROSS.pdf', 1, '00000000-0000-4000-8000-0000000000a2'); set session_replication_role = origin;" >/dev/null
if apply_expect_failure "${db}" "${TMP_DIR}/p38.out"; then
    record FAIL "P3.8 correct NOT VALID dirty" "migration succeeded despite an invalid row"
else
    # The failure is the FK validation, not the definition guard.
    if ! grep -qi "foreign key\|23503\|validate" "${TMP_DIR}/p38.out"; then
        record FAIL "P3.8 correct NOT VALID dirty" "unexpected failure output: $(tr '\n' ' ' < "${TMP_DIR}/p38.out" | cut -c1-300)"
    else
        n="$(p4_object_count "${db}")"
        state="$(psql_c "${db}" "select convalidated from pg_constraint where conrelid = 'public.project_documents'::regclass and conname = 'project_documents_supersedes_same_project_fkey'")"
        if [ "${n}" = "0" ] && [ "${state}" = "f" ]; then
            record PASS "P3.8 correct NOT VALID dirty"
        else
            record FAIL "P3.8 correct NOT VALID dirty" "rollback/validation state wrong (objects=${n}, validated=${state})"
        fi
    fi
fi

echo
echo "constraint conflicts: ${PASSES} passed, ${FAILS} failed"
[ "${FAILS}" -eq 0 ] || exit 1
