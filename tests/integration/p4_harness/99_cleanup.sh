#!/usr/bin/env bash
# P4 harness — CLEANUP. One named container, and nothing else.
#
# No `docker system prune`, no `docker rm $(docker ps -aq)`, no wildcard. The name, image and
# provenance label must all match before the irreversible operation.
set -euo pipefail

HARNESS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
source "${HARNESS_DIR}/lib.sh"

[ "${!CONFIRM_VAR:-}" = "${CONFIRM_VALUE}" ] \
    || { echo "refusing to run without ${CONFIRM_VAR}=${CONFIRM_VALUE}" >&2; exit 1; }

# Cleanup is an entry point too: refuse to act while production credentials are in the shell.
require_no_production_credentials

if [ -z "$(docker ps -a --filter "name=^${CONTAINER}$" --format '{{.Names}}')" ]; then
    echo "nothing to do: no container named ${CONTAINER} exists."
    exit 0
fi

IMAGE_ACTUAL="$(docker inspect --format '{{.Config.Image}}' "${CONTAINER}")"
if [ "${IMAGE_ACTUAL}" != "${IMAGE}" ]; then
    echo "REFUSING: ${CONTAINER} runs '${IMAGE_ACTUAL}', not ${IMAGE}." >&2
    echo "This harness did not create it. Remove it yourself once you have inspected it." >&2
    exit 1
fi

LABEL_ACTUAL="$(docker inspect \
    --format '{{index .Config.Labels "steelspec-p4"}}' "${CONTAINER}" 2>/dev/null || true)"
if [ "${LABEL_ACTUAL}" != "${LABEL_VALUE}" ]; then
    echo "REFUSING TO REMOVE ${CONTAINER}: it does not carry the provenance label" >&2
    echo "${LABEL_KEY}=${LABEL_VALUE} (read back '${LABEL_ACTUAL:-<none>}')." >&2
    echo "This harness did not create it. Inspect it and remove it yourself if it is yours." >&2
    exit 1
fi

echo "provenance confirmed: ${LABEL_KEY}=${LABEL_VALUE}"
echo "removing ${CONTAINER} (image ${IMAGE_ACTUAL})"
docker rm -f "${CONTAINER}" >/dev/null

if [ -n "$(docker ps -a --filter "name=^${CONTAINER}$" --format '{{.Names}}')" ]; then
    echo "FAILED: ${CONTAINER} is still present" >&2
    exit 1
fi
echo "confirmed: ${CONTAINER} is gone. Nothing else was touched."
