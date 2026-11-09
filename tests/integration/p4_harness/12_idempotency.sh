#!/usr/bin/env bash
# P4 harness — IDEMPOTENCY (plan Phase 2).
#
# Applies the migration twice and compares the installed object inventory and the fixture
# row count. Trigger OIDs may change because the migration drops and recreates its triggers;
# definitions and counts may not.
set -euo pipefail

HARNESS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
source "${HARNESS_DIR}/lib.sh"

make_tmp
echo "=== P4 idempotency (Phase 2) ==="
require_confirmation
require_docker
require_disposable_container
require_digest

inventory() {
    local db="$1"
    psql_c "${db}" "
      select 'constraint|' || conname || '|' || pg_get_constraintdef(oid)
        from pg_constraint
       where conrelid = 'public.project_documents'::regclass
      union all
      select 'function|' || p.proname || '|' || pg_get_functiondef(p.oid)
        from pg_proc p join pg_namespace n on n.oid = p.pronamespace
       where n.nspname = 'public'
         and p.proname like 'project_documents_supersession_%'
      union all
      select 'trigger|' || t.tgname || '|' || pg_get_triggerdef(t.oid)
        from pg_trigger t
       where t.tgrelid = 'public.project_documents'::regclass
         and not t.tgisinternal
      union all
      select 'rows|project_documents|' || count(*)::text
        from public.project_documents
      order by 1;"
}

fresh_db p4_idem
require_server_17 p4_idem

inventory p4_idem > "${TMP_DIR}/before.txt"
first_count="$(psql_c p4_idem "select count(*) from pg_proc p join pg_namespace n on n.oid = p.pronamespace where n.nspname = 'public' and p.proname like 'project_documents_supersession_%'")"

echo "applying the migration a second time ..."
apply_migration p4_idem

inventory p4_idem > "${TMP_DIR}/after.txt"
second_count="$(psql_c p4_idem "select count(*) from pg_proc p join pg_namespace n on n.oid = p.pronamespace where n.nspname = 'public' and p.proname like 'project_documents_supersession_%'")"

status=0
if ! diff -u "${TMP_DIR}/before.txt" "${TMP_DIR}/after.txt" > "${TMP_DIR}/diff.txt"; then
    echo "FAIL: the inventory changed on reapplication:" >&2
    sed -n '1,80p' "${TMP_DIR}/diff.txt" >&2
    status=1
fi
if [ "${first_count}" != "3" ] || [ "${second_count}" != "3" ]; then
    echo "FAIL: expected exactly 3 P4 functions before and after (before=${first_count}, after=${second_count})" >&2
    status=1
fi

if [ "${status}" -eq 0 ]; then
    echo "PASS: reapplying the migration changed no definition and no row."
fi
exit "${status}"
