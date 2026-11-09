#!/usr/bin/env bash
# P4 harness — PREFLIGHT.
#
# Refuses unless the environment is disposable, then creates exactly one labelled container.
# It never reuses or removes an existing container, and it never starts a container runtime.
set -euo pipefail

HARNESS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
source "${HARNESS_DIR}/lib.sh"

echo "=== P4 preflight ==="

require_confirmation
note "disposable confirmation present"
require_docker
note "docker daemon reachable"

if [ -n "$(docker ps -a --filter "name=^${CONTAINER}$" --format '{{.Names}}')" ]; then
    fail "a container named ${CONTAINER} already exists. This script will not remove or reuse
it — inspect it and choose a different name via STEELSPEC_P4_CONTAINER if it is yours."
fi
note "container name ${CONTAINER} is free"

if lsof -nP -iTCP:"${PORT}" -sTCP:LISTEN >/dev/null 2>&1; then
    fail "port ${PORT} is already listening. Set STEELSPEC_P4_PORT to a free port."
fi
note "port ${PORT} is free"

require_digest
note "migration digest matches: ${EXPECTED_SHA256}"

echo "creating ${CONTAINER} (${IMAGE}) on 127.0.0.1:${PORT} ..."
docker run --rm -d \
    --name "${CONTAINER}" \
    --label "${LABEL_KEY}=${LABEL_VALUE}" \
    -e POSTGRES_PASSWORD=synthetic-not-a-credential \
    -p "127.0.0.1:${PORT}:5432" \
    "${IMAGE}" >/dev/null

# Wait for the server, but do not hang forever.
deadline=$(( $(now_ms) + 60000 ))
while [ "$(now_ms)" -lt "${deadline}" ]; do
    if docker exec "${CONTAINER}" pg_isready -U postgres >/dev/null 2>&1; then
        echo "ready: ${CONTAINER}"
        echo
        echo "next:"
        echo "  ./02_apply.sh"
        echo "  ./03_verify.sql   (via 02_apply.sh or psql)"
        echo "  ./10_integrity.sh"
        echo "  ./11_conflicts.sh"
        echo "  ./12_idempotency.sh"
        echo "  ./13_final_state.sh"
        echo "  ./20_concurrency.sh"
        echo "  ./21_isolation.sh"
        echo "  ./30_negative_control.sh"
        echo "  ./99_cleanup.sh"
        exit 0
    fi
    sleep 0.5
done

# The container was created. Do not remove it on a failure path: report its label and stop.
echo "STOPPED: ${CONTAINER} was created but did not become ready within 60s." >&2
echo "Inspect it by label before deciding:" >&2
echo "  docker ps -a --filter 'label=${LABEL_KEY}=${LABEL_VALUE}'" >&2
echo "  ./99_cleanup.sh   # refuses unless the label and image match" >&2
exit 1
