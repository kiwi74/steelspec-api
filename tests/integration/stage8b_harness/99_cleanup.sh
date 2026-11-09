#!/usr/bin/env bash
# Stage 8B harness — CLEANUP. One named container, and nothing else.
#
# No `docker system prune`, no `docker rm $(docker ps -aq)`, no wildcard. A cleanup script with
# a broad command is a liability: it removes things it did not create, and it does so at the
# end of a run when nobody is watching. This one names the container it expects, checks that
# it looks like the one this harness made, and refuses if it does not.
set -euo pipefail

CONTAINER="${STEELSPEC_8B_CONTAINER:-steelspec-8b}"

if [ "${STEELSPEC_8B_CONFIRM:-}" != "yes-disposable" ]; then
  echo "refusing to run without STEELSPEC_8B_CONFIRM=yes-disposable" >&2
  exit 1
fi

if [ -z "$(docker ps -a --filter "name=^${CONTAINER}$" --format '{{.Names}}')" ]; then
  echo "nothing to do: no container named ${CONTAINER} exists."
  exit 0
fi

# Confirm it is the image this harness creates, so a container that merely shares the name is
# not destroyed.
IMAGE="$(docker inspect --format '{{.Config.Image}}' "${CONTAINER}")"
if [ "${IMAGE}" != "postgres:16" ]; then
  echo "REFUSING: ${CONTAINER} runs '${IMAGE}', not postgres:16." >&2
  echo "This harness did not create it. Remove it yourself once you have inspected it." >&2
  exit 1
fi

# THE PROVENANCE LABEL, CHECKED BEFORE THE ONE IRREVERSIBLE OPERATION IN THIS HARNESS.
# A name and an image are not provenance: a container somebody else started with the same
# name and the same image would satisfy both, and `docker rm -f` would destroy it. The label
# is set by 00_preflight.sh at creation, and this is the check that stops cleanup removing
# something this harness did not make.
LABEL="$(docker inspect \
  --format '{{index .Config.Labels "steelspec-8b"}}' "${CONTAINER}" 2>/dev/null || true)"
if [ "${LABEL}" != "disposable" ]; then
  echo "REFUSING TO REMOVE ${CONTAINER}: it does not carry the provenance label" >&2
  echo "steelspec-8b=disposable (read back '${LABEL:-<none>}')." >&2
  echo "This harness did not create it. Inspect it and remove it yourself if it is yours." >&2
  exit 1
fi
echo "provenance confirmed: steelspec-8b=disposable"

echo "removing ${CONTAINER} (image ${IMAGE})"
docker rm -f "${CONTAINER}" >/dev/null

if [ -n "$(docker ps -a --filter "name=^${CONTAINER}$" --format '{{.Names}}')" ]; then
  echo "FAILED: ${CONTAINER} is still present" >&2
  exit 1
fi
echo "confirmed: ${CONTAINER} is gone. Nothing else was touched."
