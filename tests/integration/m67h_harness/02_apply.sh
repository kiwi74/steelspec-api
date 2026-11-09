#!/usr/bin/env bash
# ======================================================================================
# M67H disposable PostgreSQL — 02 APPLY.
#
# Applies the exact prerequisite chain to a FRESH temporary database inside the
# preflight-verified container. It never applies to `postgres`, never uses `db push`,
# never follows filename order, and never applies K1B or K1C-1A.
#
# On any failure it exits non-zero and leaves the container and database intact.
# ======================================================================================
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
source "${SCRIPT_DIR}/lib.sh"

require_disposable_confirmation
refuse_production_environment
load_identity
verify_container_identity "${M67H_CONTAINER}"
verify_migration_digests

DB="${M67H_DB}"
create_database "${DB}"
LOG="${M67H_RUN_DIR}/apply.log"
: >"${LOG}"

apply_one() {
  local path="$1"
  local label="$2"
  log "apply ${label}"
  printf 'APPLY %s\n' "${label}" >>"${LOG}"
  psql_db "${DB}" -f - <"${M67H_REPO}/${path}" >>"${LOG}" 2>&1 \
    || { printf 'FAILED %s\n' "${label}" >>"${LOG}"; return 1; }
}

apply_one "${M67H_INIT_FILE}" "01_init.sql"
for entry in "${M67H_MIGRATIONS[@]}"; do
  path="${entry%%|*}"
  apply_one "${path}" "$(basename "${path}")"
done

# --------------------------------------------------------------------------------------
# A small, immediate post-apply catalog gate. The full assertion suite is 03_assert.sql;
# this catches a chain that did not reach the expected shape before it can be called
# "applied".
# --------------------------------------------------------------------------------------
psql_db "${DB}" -Atc "
  select string_agg(a.attname, ',' order by k.ord)
    from pg_index i
    cross join lateral unnest(i.indkey::smallint[]) with ordinality as k(attnum, ord)
    join pg_attribute a on a.attrelid = i.indrelid and a.attnum = k.attnum
   where i.indrelid = 'public.connection_review_snapshots'::regclass and i.indisprimary
" | grep -qx 'review_instance_id,review_revision' \
  || die "post-apply: snapshot primary key is not (review_instance_id,review_revision) in order"

psql_db "${DB}" -Atc "
  select string_agg(a.attname, ',' order by k.ord)
    from pg_index i
    cross join lateral unnest(i.indkey::smallint[]) with ordinality as k(attnum, ord)
    join pg_attribute a on a.attrelid = i.indrelid and a.attnum = k.attnum
   where i.indrelid = 'public.connection_review_items'::regclass and i.indisprimary
" | grep -qx 'review_instance_id,review_revision,review_package_id' \
  || die "post-apply: item primary key is not instance-qualified in order"

psql_db "${DB}" -Atc "
  select count(*) from pg_constraint c
   join pg_namespace n on n.oid = c.connamespace
  where n.nspname = 'public' and c.contype = 'f'
    and c.conname in ('connection_review_snapshots_instance_fkey',
                      'connection_review_items_instance_fkey',
                      'connection_review_items_snapshot_fkey',
                      'connection_review_item_citations_item_fkey',
                      'connection_review_item_citations_instance_fkey',
                      'welded_review_evidence_item_fkey',
                      'welded_review_evidence_snapshot_fkey')
" | grep -qx '7' || die "post-apply: the seven re-pointed foreign keys are not all present"

psql_db "${DB}" -Atc "
  select count(*) from information_schema.columns
   where table_schema='public' and column_name='review_instance_id'
     and table_name in ('connection_review_snapshots','connection_review_items',
                        'connection_review_item_citations','welded_review_evidence')
     and is_nullable='NO'
" | grep -qx '4' || die "post-apply: instance columns are not all NOT NULL"

printf 'APPLIED %s\n' "${DB}" >>"${LOG}"
log "applied ${DB}; log ${LOG}"
