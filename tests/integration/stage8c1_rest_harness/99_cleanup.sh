#!/usr/bin/env bash
# Stage 8C.1 — CLEANUP. Removes the two REST containers and the two 8C.1 databases, and nothing
# else.
#
# IT REFUSES ON ANY MISMATCH. Every removal is preceded by a read-back of the resource's
# provenance label and image: an object that merely shares a NAME with what this harness created
# is left alone, and the refusal is the correct answer rather than an obstacle.
#
# IT NEVER TOUCHES: the `steelspec-8b` container, the Stage 8B databases c1db/c2db/c3adb/c3bdb/
# c4db/c5db, or any other container or database. There is no wildcard, no `system prune`, and no
# `docker rm $(docker ps -aq)` anywhere in this file.
set -euo pipefail

CONTAINER="${STEELSPEC_8B_CONTAINER:-steelspec-8b}"
PG_PORT="${STEELSPEC_8C1_PG_PORT:-55432}"
REST_NAME="${STEELSPEC_8C1_REST_NAME:-steelspec-8c1-rest}"
BARE_NAME="${STEELSPEC_8C1_BARE_NAME:-steelspec-8c1-rest-bare}"
DB="c8c1db"
BARE_DB="c8c1bare"
POSTGREST_IMAGE="postgrest/postgrest:v12.2.12"
PG_SUPERUSER="postgres"

RUN_DIR="${STEELSPEC_8C1_RUN_DIR:-}"

fail() { printf '\nSTOPPED: %s\n' "$*" >&2; exit 1; }
note() { printf '  %s\n' "$*"; }

echo "=== Stage 8C.1 cleanup ==="

[ "${STEELSPEC_8C1_CONFIRM:-}" = "yes-disposable" ] \
  || fail "refusing: set STEELSPEC_8C1_CONFIRM=yes-disposable"

# ---- 1. the two REST containers, each identified before it is removed ---------------------
for name in "${REST_NAME}" "${BARE_NAME}"; do
  if [ -z "$(docker ps -a --filter "name=^${name}$" --format '{{.Names}}')" ]; then
    note "${name} is already gone"
    continue
  fi
  label="$(docker inspect --format '{{index .Config.Labels "steelspec-8c1"}}' "${name}" 2>/dev/null || true)"
  image="$(docker inspect --format '{{.Config.Image}}' "${name}" 2>/dev/null || true)"
  [ "${label}" = "disposable" ] || fail "${name} does not carry the label steelspec-8c1=disposable
(read back '${label:-<none>}'). This harness did not create it, and it will not remove it."
  [ "${image}" = "${POSTGREST_IMAGE}" ] || fail "${name} runs '${image:-<unreadable>}', not
${POSTGREST_IMAGE}. This harness will not remove it."
  docker rm -f "${name}" >/dev/null
  note "removed ${name} (label and image verified)"
done

# ---- 2. the two 8C.1 databases, inside the verified disposable container ------------------
image="$(docker inspect --format '{{.Config.Image}}' "${CONTAINER}" 2>/dev/null || true)"
label="$(docker inspect --format '{{index .Config.Labels "steelspec-8b"}}' "${CONTAINER}" 2>/dev/null || true)"
[ "${image}" = "postgres:16" ] && [ "${label}" = "disposable" ] || fail "${CONTAINER} is not the
disposable postgres:16 container this harness used (image '${image:-<none>}', label '${label:-<none>}')."

for db in "${DB}" "${BARE_DB}"; do
  EXISTS="$(docker exec "${CONTAINER}" psql -U "${PG_SUPERUSER}" -d postgres -tAc \
    "select count(*) from pg_database where datname = '${db}';")"
  if [ "${EXISTS}" = "1" ]; then
    # `drop database` cannot run while a session is connected; the REST containers are already
    # gone above, so nothing should hold one.
    docker exec "${CONTAINER}" psql -U "${PG_SUPERUSER}" -d postgres -tAc "drop database ${db};" >/dev/null
    note "dropped database ${db}"
  else
    note "database ${db} is already gone"
  fi
done

# ---- 3. the run directory, which holds the synthetic secret ------------------------------
if [ -n "${RUN_DIR}" ] && [ -d "${RUN_DIR}" ]; then
  case "${RUN_DIR}" in
    /tmp/steelspec-8c1-run.*) rm -rf "${RUN_DIR}"; note "removed run directory ${RUN_DIR}" ;;
    *) note "left ${RUN_DIR} in place (not a recognised 8C.1 run directory)" ;;
  esac
else
  note "no run directory given (STEELSPEC_8C1_RUN_DIR unset); secrets left in /tmp"
fi

# ---- 4. what this file did NOT touch, stated so it can be checked ------------------------
echo
note "left untouched: container ${CONTAINER} and its Stage 8B databases"
docker exec "${CONTAINER}" psql -U "${PG_SUPERUSER}" -d postgres -tAc \
  "select string_agg(datname, ', ' order by datname) from pg_database
    where datname not like 'template%';" | sed 's/^/  remaining databases: /'
