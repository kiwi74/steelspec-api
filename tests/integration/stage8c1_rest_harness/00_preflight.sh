#!/usr/bin/env bash
# Stage 8C.1 — PREFLIGHT. Refuses to proceed unless the target is disposable, the REST server is
# a PINNED image, the two databases do not already exist, and the REST surface can reach the
# database over the network.
#
# The refusal is the point. This harness creates two databases in a PostgreSQL instance and
# starts two containers; none of that may happen against an instance this harness did not create.
#
# WHAT IT DOES NOT DO: it writes no SQL, starts no container, and creates no database. The only
# thing it creates is a SYNTHETIC JWT secret, in a run directory OUTSIDE the repository.
set -euo pipefail

CONTAINER="${STEELSPEC_8B_CONTAINER:-steelspec-8b}"
PG_PORT="${STEELSPEC_8C1_PG_PORT:-55432}"
REST_NAME="${STEELSPEC_8C1_REST_NAME:-steelspec-8c1-rest}"
BARE_NAME="${STEELSPEC_8C1_BARE_NAME:-steelspec-8c1-rest-bare}"
REST_PORT="${STEELSPEC_8C1_REST_PORT:-55433}"
BARE_PORT="${STEELSPEC_8C1_BARE_PORT:-55434}"
DB="c8c1db"
BARE_DB="c8c1bare"

#: PINNED, deliberately. The absent-table code these tests assert on (PGRST205) is
#: PostgREST-version-dependent, so an unpinned image would silently change what the test means.
#: `latest` is refused explicitly below.
POSTGREST_IMAGE="postgrest/postgrest:v12.2.12"

#: The PostgreSQL superuser and the SYNTHETIC credential the Stage 8B preflight created the
#: container with. Never a real credential, and never read from the repository's `.env`.
PG_SUPERUSER="postgres"
PG_PASSWORD="synthetic-not-a-credential"

HARNESS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${HARNESS_DIR}/../../.." && pwd)"
STAGE8B_DIR="${REPO_ROOT}/tests/integration/stage8b_harness"
MIGRATION_DIR="${REPO_ROOT}/supabase/migrations"
#: Applied IN ORDER, each pinned to the digest it was read against. The order is not cosmetic:
#: the second replaces the write function the first defines, and the return shape these tests
#: assert on is the second's.
MIGRATION_PINS=(
  "20261018000000_8b_review_instance_coexistence.sql:607d519a8e42e8ebad0141a4de83a4beb563d08bfa4a84da67821e485f81b280"
  "20261019000000_8c2_coexistence_rationale_in_return.sql:78c41b8775d0ed8c521af647c2b9e264b3bf46aa63a3bb157c181ccee06a8200"
)

#: Everything this run owns lives here, outside the repository. `STEELSPEC_8C1_RUN_DIR` lets a
#: caller pin it; otherwise it is per-process so two runs cannot share a secret by accident.
RUN_DIR="${STEELSPEC_8C1_RUN_DIR:-/tmp/steelspec-8c1-run.$$}"
SECRET_FILE="${RUN_DIR}/jwt_secret"
REST_ENV_FILE="${RUN_DIR}/postgrest.env"
BARE_ENV_FILE="${RUN_DIR}/postgrest-bare.env"
ENV_SH="${RUN_DIR}/env.sh"

fail() { printf '\nSTOPPED: %s\n' "$*" >&2; exit 1; }
note() { printf '  %s\n' "$*"; }

echo "=== Stage 8C.1 preflight ==="

# ---- 1. explicit disposable confirmation -------------------------------------------------
if [ "${STEELSPEC_8C1_CONFIRM:-}" != "yes-disposable" ]; then
  fail "refusing to run without STEELSPEC_8C1_CONFIRM=yes-disposable.

This harness creates two databases and starts two containers. Set the variable only when the
PostgreSQL target really is the throwaway container Stage 8B created:

    export STEELSPEC_8C1_CONFIRM=yes-disposable"
fi
note "disposable confirmation present"

# ---- 2. the REST image is pinned ---------------------------------------------------------
case "${POSTGREST_IMAGE}" in
  *:latest) fail "POSTGREST_IMAGE is '${POSTGREST_IMAGE}'. An unpinned REST server makes the
absent-table assertion (PGRST205) mean whatever the newest release happens to mean." ;;
  *:*) : ;;
  *) fail "POSTGREST_IMAGE '${POSTGREST_IMAGE}' carries no explicit tag." ;;
esac
note "REST image pinned: ${POSTGREST_IMAGE}"

# ---- 3. Docker, and a daemon that answers ------------------------------------------------
command -v docker >/dev/null 2>&1 || fail "docker is not on PATH"
docker info >/dev/null 2>&1 || fail "no Docker daemon is reachable"
note "docker daemon reachable"

# ---- 4. the container, and its provenance -------------------------------------------------
docker ps -a --filter "name=^${CONTAINER}$" --format '{{.Names}}' | grep -q . \
  || fail "no container named ${CONTAINER}."
CONTAINER_IMAGE="$(docker inspect --format '{{.Config.Image}}' "${CONTAINER}" 2>/dev/null || true)"
[ "${CONTAINER_IMAGE}" = "postgres:16" ] || fail "${CONTAINER} runs '${CONTAINER_IMAGE:-<unreadable>}', not postgres:16."
CONTAINER_LABEL="$(docker inspect \
  --format '{{index .Config.Labels "steelspec-8b"}}' "${CONTAINER}" 2>/dev/null || true)"
[ "${CONTAINER_LABEL}" = "disposable" ] || fail "${CONTAINER} does not carry the provenance label
steelspec-8b=disposable (read back '${CONTAINER_LABEL:-<none>}'); this harness did not create it."
CONTAINER_PORT="$(docker inspect \
  --format '{{range $p, $b := .HostConfig.PortBindings}}{{if eq $p "5432/tcp"}}{{range $b}}{{.HostPort}}{{end}}{{end}}{{end}}' \
  "${CONTAINER}" 2>/dev/null || true)"
[ "${CONTAINER_PORT}" = "${PG_PORT}" ] || fail "${CONTAINER} publishes '${CONTAINER_PORT:-<none>}' for 5432, not ${PG_PORT}."
docker exec "${CONTAINER}" pg_isready -U "${PG_SUPERUSER}" >/dev/null 2>&1 \
  || fail "${CONTAINER} is not accepting connections."
note "container ${CONTAINER} is postgres:16, labelled disposable, on host port ${CONTAINER_PORT}"

# ---- 5. the migrations under test ---------------------------------------------------------
for pin in "${MIGRATION_PINS[@]}"; do
  name="${pin%%:*}"; expected="${pin##*:}"
  path="${MIGRATION_DIR}/${name}"
  [ -f "${path}" ] || fail "the migration is not at ${path}"
  actual="$(shasum -a 256 "${path}" | awk '{print $1}')"
  [ "${actual}" = "${expected}" ] || fail "the migration on disk does not match the pinned digest.
  file     ${name}
  expected ${expected}
  actual   ${actual}"
  note "migration digest matches: ${name}"
done

# ---- 6. THE NETWORK GATE ------------------------------------------------------------------
# A REST server in its own container must be able to reach this PostgreSQL. If it cannot, the
# whole approach is wrong and this harness stops rather than working around it — attaching a
# network to a container this harness did not create is not an option.
command -v lsof >/dev/null 2>&1 && lsof -nP -iTCP:"${PG_PORT}" -sTCP:LISTEN >/dev/null 2>&1 \
  || note "note: no host listener seen on ${PG_PORT} (the container's own binding may be enough)"
REACH="$(docker run --rm postgres:16 \
  bash -c "pg_isready -h host.docker.internal -p ${PG_PORT} -t 5 >/dev/null 2>&1 && echo yes || echo no" \
  2>/dev/null || echo no)"
[ "${REACH}" = "yes" ] || fail "a container CANNOT reach PostgreSQL at host.docker.internal:${PG_PORT}.

The REST server runs in its own container and would have no route to the database. This harness
will not attach a network to, or otherwise modify, ${CONTAINER}. Stage 8C.1 needs its own
dedicated PostgreSQL container and network instead — which requires separate approval."
note "network gate: a container reaches host.docker.internal:${PG_PORT}"

# ---- 7. the REST image is present, and the names/ports are free ---------------------------
if ! docker image inspect "${POSTGREST_IMAGE}" >/dev/null 2>&1; then
  note "note: ${POSTGREST_IMAGE} is not present locally; 01_environment.sh will pull it"
fi
for name in "${REST_NAME}" "${BARE_NAME}"; do
  [ -z "$(docker ps -a --filter "name=^${name}$" --format '{{.Names}}')" ] \
    || fail "a container named ${name} already exists. Inspect it; this harness will not remove
or reuse it."
done
note "container names ${REST_NAME} and ${BARE_NAME} are free"
for port in "${REST_PORT}" "${BARE_PORT}"; do
  if lsof -nP -iTCP:"${port}" -sTCP:LISTEN >/dev/null 2>&1; then
    fail "port ${port} is already listening. Set STEELSPEC_8C1_REST_PORT / _BARE_PORT."
  fi
done
note "ports ${REST_PORT} and ${BARE_PORT} are free"

# ---- 8. the two databases must NOT already exist ------------------------------------------
# Named individually rather than a wildcard: `drop database` is irreversible and this check is
# what keeps a re-run from silently destroying the previous run's evidence.
for db in "${DB}" "${BARE_DB}"; do
  EXISTS="$(docker exec "${CONTAINER}" psql -U "${PG_SUPERUSER}" -d postgres -tAc \
    "select count(*) from pg_database where datname = '${db}';")"
  [ "${EXISTS}" = "0" ] || fail "database ${db} already exists in ${CONTAINER}.

This harness will not drop it automatically. Inspect it first — if it is a previous Stage 8C.1
run you no longer need, remove it deliberately and re-run:

    docker exec ${CONTAINER} psql -U ${PG_SUPERUSER} -d postgres -c 'drop database ${db}'"
done
note "databases ${DB} and ${BARE_DB} do not exist yet"

# ---- 9. Stage 8B evidence must still be there (this harness must not disturb it) ----------
for db in c1db c2db c3adb c3bdb c4db c5db; do
  PRESENT="$(docker exec "${CONTAINER}" psql -U "${PG_SUPERUSER}" -d postgres -tAc \
    "select count(*) from pg_database where datname = '${db}';")"
  [ "${PRESENT}" = "1" ] || note "note: Stage 8B database ${db} is not present (not required)"
done
note "Stage 8B databases left untouched"

# ---- 10. a FRESH synthetic JWT secret, outside the repository -----------------------------
mkdir -p "${RUN_DIR}"
chmod 700 "${RUN_DIR}"
if [ -e "${SECRET_FILE}" ]; then
  note "reusing the synthetic secret already at ${SECRET_FILE}"
else
  # `umask 077` before the file is created, so it is never briefly world-readable. The secret is
  # written to the file and NEVER echoed: it appears in no command output and in no log.
  ( umask 077; head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n' > "${SECRET_FILE}" )
  note "generated a fresh synthetic JWT secret at ${SECRET_FILE} (0600, value never printed)"
fi
[ "$(wc -c < "${SECRET_FILE}" | tr -d ' ')" -ge 32 ] || fail "the secret file is unexpectedly short."

echo
echo "preflight complete. Run directory: ${RUN_DIR}"
echo "Next: ./01_environment.sh"
