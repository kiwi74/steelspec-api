#!/usr/bin/env bash
# Stage 8B harness — APPLY THE MIGRATION UNDER REVIEW, verbatim.
#
# It applies THE FILE, not a copy and not a transcription. `psql -f` on the repository path
# means the bytes that run are the bytes under review; the digest is asserted first so that a
# divergence between what this harness believes and what is on disk stops the run.
set -euo pipefail

CONTAINER="${STEELSPEC_8B_CONTAINER:-steelspec-8b}"
HARNESS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${HARNESS_DIR}/../../.." && pwd)"
MIGRATION="${REPO_ROOT}/supabase/migrations/20261018000000_8b_review_instance_coexistence.sql"
EXPECTED_SHA256="607d519a8e42e8ebad0141a4de83a4beb563d08bfa4a84da67821e485f81b280"

PORT="${STEELSPEC_8B_PORT:-55432}"

[ "${STEELSPEC_8B_CONFIRM:-}" = "yes-disposable" ] \
  || { echo "refusing: set STEELSPEC_8B_CONFIRM=yes-disposable" >&2; exit 1; }

# --------------------------------------------------------------------------------------
# THE CONTAINER IDENTITY CHECK, BEFORE ANY MIGRATION SQL.
#
# Closes the gap this file had: it applied a migration to whatever `STEELSPEC_8B_CONTAINER`
# named, guarded only by a variable the caller sets and a digest of the FILE. Neither says
# anything about the TARGET. An image check alone is not enough either — a bare
# `postgres:16` test would pass for any PostgreSQL container on this machine, including one
# holding data that has nothing to do with this harness.
#
# WHAT IT ESTABLISHES — the signature of the container `00_preflight.sh` creates:
#   1. the image is exactly `postgres:16`
#   2. the container publishes host port ${PORT} for the container's 5432, which is the
#      mapping this harness's own `docker run -p 127.0.0.1:${PORT}:5432` produces
#   3. it is running and accepting connections as `postgres`
#
# WHAT IT DOES NOT ESTABLISH, stated rather than implied:
#   * that THIS HARNESS created the container. A container started by hand with the same
#     image and the same port mapping would pass. The definitive identity is a label set at
#     creation (`--label steelspec-8b=disposable`), which `00_preflight.sh` does not yet set;
#     adding it is a change to that file and outside this correction's scope. Until then this
#     check is a strong filter, not proof of provenance.
#   * that the database is disposable in any legal or organisational sense. That is the
#     operator's judgement, and the confirmation variable is where they make it.
#   * anything about the migration applying cleanly, which only the apply itself shows.
#
# IT FAILS CLOSED: any check that cannot be completed — inspect error, absent container,
# unreadable port binding — stops the run before SQL.
# --------------------------------------------------------------------------------------
docker ps -a --filter "name=^${CONTAINER}$" --format '{{.Names}}' | grep -q . || {
  echo "STOPPED: no container named ${CONTAINER}. Run 00_preflight.sh first." >&2; exit 1; }

CONTAINER_IMAGE="$(docker inspect --format '{{.Config.Image}}' "${CONTAINER}" 2>/dev/null || true)"
[ "${CONTAINER_IMAGE}" = "postgres:16" ] || {
  echo "STOPPED: ${CONTAINER} runs '${CONTAINER_IMAGE:-<unreadable>}', not postgres:16." >&2
  echo "This harness applies a migration; it does so only to the container it creates." >&2
  echo "It has not been applied, and nothing was changed on that container." >&2; exit 1; }


# --------------------------------------------------------------------------------------
# PROVENANCE. The label 00_preflight.sh sets at creation, read back from the ACTUAL container.
# Together with the image check below it distinguishes the container this harness made from
# one that merely shares a name or an image.
#
# A LABEL IS METADATA, NOT PROOF. Any user who can run `docker` can set, change or copy one,
# and this check reads whatever was written — it establishes provenance against accident, not
# against a determined actor. An unpredictable per-run token would be stronger and would need
# a shared state file between invocations; that is a larger change than this correction, and
# it is named here rather than silently omitted. The real boundary remains the confirmation
# variable and a machine where running this is safe.
# --------------------------------------------------------------------------------------
PROVENANCE_LABEL="$(docker inspect \
  --format '{{index .Config.Labels "steelspec-8b"}}' "${CONTAINER}" 2>/dev/null || true)"
[ "${PROVENANCE_LABEL}" = "disposable" ] || {
  echo "STOPPED: ${CONTAINER} does not carry the provenance label steelspec-8b=disposable" >&2
  echo "  (read back '${PROVENANCE_LABEL:-<none>}'). This harness did not create it, or did" >&2
  echo "  not create it with this version of 00_preflight.sh, and it will not act on it." >&2
  exit 1; }

CONTAINER_PORT="$(docker inspect \
  --format '{{range $p, $b := .HostConfig.PortBindings}}{{if eq $p "5432/tcp"}}{{range $b}}{{.HostPort}}{{end}}{{end}}{{end}}' \
  "${CONTAINER}" 2>/dev/null || true)"
[ "${CONTAINER_PORT}" = "${PORT}" ] || {
  echo "STOPPED: ${CONTAINER} publishes '${CONTAINER_PORT:-<none>}' for 5432, not ${PORT}." >&2
  echo "The port mapping is the signature of the container 00_preflight.sh creates; a" >&2
  echo "container without it is not the one this harness may write to." >&2; exit 1; }

docker exec "${CONTAINER}" pg_isready -U postgres >/dev/null 2>&1 || {
  echo "STOPPED: ${CONTAINER} is not accepting connections as postgres." >&2; exit 1; }

echo "identity: ${CONTAINER} is postgres:16 on host port ${CONTAINER_PORT}, accepting connections"

ACTUAL="$(shasum -a 256 "${MIGRATION}" | awk '{print $1}')"
[ "${ACTUAL}" = "${EXPECTED_SHA256}" ] || {
  echo "refusing: the migration changed since this harness was written" >&2
  echo "  expected ${EXPECTED_SHA256}" >&2; echo "  actual   ${ACTUAL}" >&2; exit 1; }

echo "=== applying ${MIGRATION##*/} to ${CONTAINER} ==="

# The migration carries its own begin/commit. `-v ON_ERROR_STOP=1` makes any statement's
# failure abort the whole run so a partial application cannot be mistaken for success.
docker exec -i "${CONTAINER}" \
  psql -U postgres -d postgres -v ON_ERROR_STOP=1 -f - < "${MIGRATION}"

echo
echo "=== the migration's own objects are present? ==="
docker exec -i "${CONTAINER}" psql -U postgres -d postgres -v ON_ERROR_STOP=1 <<'SQL'
select
    (select count(*) from pg_class c join pg_namespace n on n.oid = c.relnamespace
      where n.nspname = 'public' and c.relname = 'review_instance_coexistence_decisions')
        as decision_table,
    (select count(*) from pg_proc p join pg_namespace n on n.oid = p.pronamespace
      where n.nspname = 'public'
        and p.proname = 'record_review_instance_coexistence_decision')
        as record_function,
    (select count(*) from pg_trigger t join pg_class c on c.oid = t.tgrelid
      where c.relname = 'review_instance_coexistence_decisions' and not t.tgisinternal)
        as triggers;
SQL
echo "expect: decision_table 1, record_function 1, triggers 2 (append-only + document guard)"
