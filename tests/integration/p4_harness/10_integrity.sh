#!/usr/bin/env bash
# P4 harness — BEHAVIOURAL INTEGRITY DRIVER.
#
# Creates a fresh database, applies the schema and the reviewed migration, then runs
# 10_integrity.sql, which asserts the Phase 4 outcomes and their SQLSTATEs.
set -euo pipefail

HARNESS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
source "${HARNESS_DIR}/lib.sh"

echo "=== P4 integrity (Phase 4) ==="
require_confirmation
require_docker
require_disposable_container
require_digest

fresh_db p4_integrity
require_server_17 p4_integrity

docker exec -i "${CONTAINER}" psql -U postgres -d p4_integrity -q -v ON_ERROR_STOP=1 \
    -c "set steelspec_p4.disposable = 'yes'" -f - \
    < "${HARNESS_DIR}/10_integrity.sql"

echo "PASS: Phase 4 behavioural integrity."
