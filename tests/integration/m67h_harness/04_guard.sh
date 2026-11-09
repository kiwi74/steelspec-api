#!/usr/bin/env bash
# ======================================================================================
# M67H disposable PostgreSQL — 04 NEGATIVE MIGRATION GUARDS.
#
# Builds three ADDITIONAL fresh temporary databases and proves that the guarded
# migrations refuse the states they claim to refuse:
#   * M67H1: an unstated instance, and an item/header instance mismatch;
#   * K1C-1: a project with review rows and two instances (its mapping guard).
# On any failure the databases are left intact for inspection. Nothing is dropped here;
# cleanup is a separate, PASS-gated step.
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

P1='11111111-1111-4111-8111-111111111111'
IA='aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1'
IB='aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa2'

apply_through_j66() {
  local database="$1"
  create_database "${database}"
  psql_db "${database}" -f - <"${M67H_REPO}/${M67H_INIT_FILE}" >>"${M67H_RUN_DIR}/guard.log" 2>&1
  local entry path
  for entry in "${M67H_MIGRATIONS[@]}"; do
    path="${entry%%|*}"
    case "$(basename "${path}")" in
      20260925000000_j22_connection_review_persistence.sql|\
      20260925010000_j23_page_extraction_captures.sql|\
      20260927000000_j28_pdf_annotation_occurrences.sql|\
      20260929000000_j61_project_documents.sql|\
      20260929010000_j66_field_evidence_citations.sql)
        psql_db "${database}" -f - <"${M67H_REPO}/${path}" >>"${M67H_RUN_DIR}/guard.log" 2>&1
        ;;
      *) continue ;;
    esac
  done
}

apply_file() {
  local database="$1" file="$2"
  psql_db "${database}" -f - <"${M67H_REPO}/${file}" >>"${M67H_RUN_DIR}/guard.log" 2>&1
}

expect_file_refusal() {
  local database="$1" file="$2" expected="$3" output="$4"
  if psql_db "${database}" -v VERBOSITY=verbose -f - <"${M67H_REPO}/${file}" \
       >"${output}" 2>&1; then
    die "${database}: ${file} unexpectedly succeeded; expected ${expected}"
  fi
  grep -q "${expected}" "${output}" || {
    printf '--- %s output (%s) ---\n' "${file}" "${database}" >&2
    cat "${output}" >&2
    die "${database}: ${file} failed without ${expected}"
  }
  # The refusal must be the migration's own P0001, not an incidental error whose text
  # happens to contain the marker.
  grep -q 'P0001' "${output}" || {
    printf '--- %s output (%s) ---\n' "${file}" "${database}" >&2
    cat "${output}" >&2
    die "${database}: ${file} failed without SQLSTATE P0001"
  }
}

apply_through_m67h() {
  local database="$1"
  create_database "${database}"
  psql_db "${database}" -f - <"${M67H_REPO}/${M67H_INIT_FILE}" >>"${M67H_RUN_DIR}/guard.log" 2>&1
  local entry path
  for entry in "${M67H_MIGRATIONS[@]}"; do
    path="${entry%%|*}"
    case "$(basename "${path}")" in
      20261024010000_m67h1_instance_scoped_review_keys.sql) continue ;;
    esac
    psql_db "${database}" -f - <"${M67H_REPO}/${path}" >>"${M67H_RUN_DIR}/guard.log" 2>&1
  done
}

expect_m67h1_refusal() {
  local database="$1" expected="$2" output="$3"
  if psql_db "${database}" -v VERBOSITY=verbose \
       -f - <"${M67H_REPO}/supabase/migrations/20261024010000_m67h1_instance_scoped_review_keys.sql" \
       >"${output}" 2>&1; then
    die "${database}: M67H1 unexpectedly succeeded; expected ${expected}"
  fi
  grep -q "${expected}" "${output}" || {
    printf '--- M67H1 output (%s) ---\n' "${database}" >&2
    cat "${output}" >&2
    die "${database}: M67H1 failed without ${expected}"
  }
  grep -q 'P0001' "${output}" || {
    printf '--- M67H1 output (%s) ---\n' "${database}" >&2
    cat "${output}" >&2
    die "${database}: M67H1 failed without SQLSTATE P0001"
  }
}

# --------------------------------------------------------------------------------------
# Case 1 — an unstated instance. Pre-M67H1 the header and item columns are nullable and
# the keys are project-scoped, so this row is representable; M67H1 must refuse to map it.
# --------------------------------------------------------------------------------------
apply_through_m67h "${M67H_GUARD_NULL_DB}"
psql_db "${M67H_GUARD_NULL_DB}" -v ON_ERROR_STOP=1 <<SQL >>"${M67H_RUN_DIR}/guard.log" 2>&1
insert into public.connection_review_snapshots
    (project_id, review_revision, evidence_identity, evidence_run_ids, project_status)
values ('${P1}', 0, '{}'::json, '[]'::json, 'REVIEW');

insert into public.connection_review_items
    (project_id, review_revision, review_package_id, connection_id, decision,
     output_status, verification_status, last_processed_revision, blocker_codes,
     warning_codes, ai_readings, evidence, provenance, tasks, generated_files,
     review_instance_id)
values ('${P1}', 0, 'PKG-GUARD-NULL', null, 'CONFIRM', null, null, null,
        '[]'::json, '[]'::json, '{}'::json, '{}'::json, '{}'::json, '[]'::json,
        '[]'::json, null);
SQL

expect_m67h1_refusal "${M67H_GUARD_NULL_DB}" "M67H1_REFUSED_UNMAPPED_INSTANCE" \
  "${M67H_RUN_DIR}/guard-null.log"

DEF="$(psql_db "${M67H_GUARD_NULL_DB}" -Atc \
  "select pg_get_constraintdef(oid) from pg_constraint where conname='connection_review_snapshots_pkey'")"
[[ "${DEF}" == *"(project_id, review_revision)"* ]] || die \
  "guard-null: M67H1 changed the snapshot key despite refusing (${DEF})"

# --------------------------------------------------------------------------------------
# Case 2 — an item whose instance disagrees with its header. Pre-M67H1 there is no
# composite FK and the item key is project-scoped, so this row is representable; M67H1
# must refuse rather than choose an instance.
# --------------------------------------------------------------------------------------
apply_through_m67h "${M67H_GUARD_MISMATCH_DB}"
psql_db "${M67H_GUARD_MISMATCH_DB}" -v ON_ERROR_STOP=1 <<SQL >>"${M67H_RUN_DIR}/guard.log" 2>&1
insert into public.connection_review_instances
    (id, project_id, selected_document_id, evidence_run_ids)
values
    ('${IA}', '${P1}', null, '[]'::json),
    ('${IB}', '${P1}', null, '[]'::json);

insert into public.connection_review_snapshots
    (project_id, review_revision, review_instance_id, evidence_identity,
     evidence_run_ids, project_status)
values ('${P1}', 0, '${IA}', '{}'::json, '[]'::json, 'REVIEW');

insert into public.connection_review_items
    (project_id, review_revision, review_package_id, connection_id, decision,
     output_status, verification_status, last_processed_revision, blocker_codes,
     warning_codes, ai_readings, evidence, provenance, tasks, generated_files,
     review_instance_id)
values ('${P1}', 0, 'PKG-GUARD-MISMATCH', null, 'CONFIRM', null, null, null,
        '[]'::json, '[]'::json, '{}'::json, '{}'::json, '{}'::json, '[]'::json,
        '[]'::json, '${IB}');
SQL

expect_m67h1_refusal "${M67H_GUARD_MISMATCH_DB}" "M67H1_REFUSED_ITEM_HEADER_INSTANCE" \
  "${M67H_RUN_DIR}/guard-mismatch.log"

DEF="$(psql_db "${M67H_GUARD_MISMATCH_DB}" -Atc \
  "select pg_get_constraintdef(oid) from pg_constraint where conname='connection_review_items_pkey'")"
[[ "${DEF}" == *"(project_id, review_revision, review_package_id)"* ]] || die \
  "guard-mismatch: M67H1 changed the item key despite refusing (${DEF})"

log "instance-refusal guards passed"

# --------------------------------------------------------------------------------------
# Case 3 — K1C-1's guarded mapping must refuse when a project with review rows has two
# instances. This exercises the mapping guard, not just M67H1's preflight.
# --------------------------------------------------------------------------------------
apply_through_j66 "${M67H_GUARD_MAPPING_DB}"
psql_db "${M67H_GUARD_MAPPING_DB}" -v ON_ERROR_STOP=1 <<SQL >>"${M67H_RUN_DIR}/guard.log" 2>&1
insert into public.connection_review_snapshots
    (project_id, review_revision, evidence_identity, evidence_run_ids, project_status)
values ('${P1}', 0, '{}'::json, '[]'::json, 'REVIEW');

insert into public.connection_review_items
    (project_id, review_revision, review_package_id, connection_id, decision,
     output_status, verification_status, last_processed_revision, blocker_codes,
     warning_codes, ai_readings, evidence, provenance, tasks, generated_files)
values ('${P1}', 0, 'PKG-GUARD-MAP', null, 'CONFIRM', null, null, null,
        '[]'::json, '[]'::json, '{}'::json, '{}'::json, '{}'::json, '[]'::json,
        '[]'::json);
SQL

apply_file "${M67H_GUARD_MAPPING_DB}" "supabase/migrations/20261007000000_k1a_review_instances.sql"
psql_db "${M67H_GUARD_MAPPING_DB}" -v ON_ERROR_STOP=1 <<SQL >>"${M67H_RUN_DIR}/guard.log" 2>&1
insert into public.connection_review_instances
    (id, project_id, evidence_run_ids)
values ('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa9', '${P1}', '[]'::json);
SQL

expect_file_refusal "${M67H_GUARD_MAPPING_DB}" \
  "supabase/migrations/20261007020000_k1c1_review_instance_expand.sql" \
  "K1C_REFUSED_UNMAPPABLE_CHAIN" "${M67H_RUN_DIR}/guard-mapping.log"

COLUMN_STATE="$(psql_db "${M67H_GUARD_MAPPING_DB}" -Atc \
  "select count(*) from information_schema.columns
    where table_schema='public' and table_name='connection_review_items'
      and column_name='review_instance_id'")"
[[ "${COLUMN_STATE}" == "0" ]] || die \
  "guard-mapping: K1C-1 left its instance column despite refusing"

log "mapping guard passed"
