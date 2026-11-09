#!/usr/bin/env bash
# P4 harness — APPLY THE MIGRATION UNDER REVIEW, then verify what was installed.
#
# The file applied is the repository path itself, not a copy. The digest is checked before
# the apply, and the container identity is checked before any SQL reaches it.
set -euo pipefail

HARNESS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
source "${HARNESS_DIR}/lib.sh"

echo "=== P4 apply ==="
require_confirmation
require_docker
require_disposable_container
note "container identity verified (${IMAGE}, label ${LABEL_KEY}=${LABEL_VALUE}, port ${PORT})"
require_digest
note "migration digest verified: ${EXPECTED_SHA256}"

fresh_schema_db p4_apply
require_server_17 p4_apply
note "server is PostgreSQL 17"

echo "applying ${MIGRATION##*/} to p4_apply ..."
apply_migration p4_apply

echo "=== installed objects ==="
psql_c p4_apply "
select 'constraint' as kind, conname as name, contype::text as detail
  from pg_constraint
 where conrelid = 'public.project_documents'::regclass
   and conname like 'project_documents_%'
union all
select 'function', p.proname, p.provolatile::text
  from pg_proc p join pg_namespace n on n.oid = p.pronamespace
 where n.nspname = 'public' and p.proname like 'project_documents_supersession_%'
union all
select 'trigger', t.tgname, ''
  from pg_trigger t
 where t.tgrelid = 'public.project_documents'::regclass and not t.tgisinternal
 order by 1, 2;"

echo
echo "=== verifying installed definitions (fail-closed) ==="
docker exec -i "${CONTAINER}" psql -U postgres -d p4_apply -q -v ON_ERROR_STOP=1 \
    -c "set steelspec_p4.disposable = 'yes'" -f - \
    < "${HARNESS_DIR}/03_verify.sql"

echo
echo "PASS: migration applied and verified on PostgreSQL 17."
