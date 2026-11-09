#!/usr/bin/env bash
# Stage 8B harness — C5: THE NEGATIVE CONTROL. The only test that proves the lock works.
#
# C1 shows that one row survives two competing decisions. It does NOT show that the advisory
# lock is what saved it — a function with no lock at all would pass C1 whenever the two
# sessions happened not to interleave. C5 removes the lock and asserts the race reappears:
#
#     C1 passes, C5 FAILS (two rows)   ->  the lock is doing the work
#     C1 passes, C5 also passes (1 row) ->  something ELSE is serialising, and the lock's
#                                          contribution is unproven
#
# HOW THE VARIANT IS MADE. The repository migration is NEVER edited. The lock line is removed
# into a TEMPORARY file, applied to a SEPARATE database, and the harness asserts that exactly
# one statement differs — so the control cannot silently become a rewrite.
set -euo pipefail

CONTAINER="${STEELSPEC_8B_CONTAINER:-steelspec-8b}"
HARNESS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${HARNESS_DIR}/../../.." && pwd)"
MIGRATION="${REPO_ROOT}/supabase/migrations/20261018000000_8b_review_instance_coexistence.sql"
VARIANT="$(mktemp -t stage8b_nolock.XXXXXX.sql)"
trap 'rm -f "${VARIANT}"' EXIT

PROJECT='00000000-0000-4000-8000-000000000001'
LEGACY='00000000-0000-4000-8000-0000000000e1'
ASSY='00000000-0000-4000-8000-0000000000d1'
HOLD=3
DB=c5db

[ "${STEELSPEC_8B_CONFIRM:-}" = "yes-disposable" ] \
  || { echo "refusing: set STEELSPEC_8B_CONFIRM=yes-disposable" >&2; exit 1; }
# The same guard as 10_concurrency.sh: never drop a database on a container identified only
# by a name this script was handed.
CONTAINER_IMAGE="$(docker inspect --format '{{.Config.Image}}' "${CONTAINER}" 2>/dev/null || true)"
[ "${CONTAINER_IMAGE}" = "postgres:16" ] || {
  echo "STOPPED: ${CONTAINER} is '${CONTAINER_IMAGE:-absent}', not the postgres:16 container" >&2
  echo "this harness creates. Run 00_preflight.sh first." >&2; exit 1; }
CONTAINER_LABEL="$(docker inspect \
  --format '{{index .Config.Labels "steelspec-8b"}}' "${CONTAINER}" 2>/dev/null || true)"
[ "${CONTAINER_LABEL}" = "disposable" ] || {
  echo "STOPPED: ${CONTAINER} does not carry the provenance label steelspec-8b=disposable" >&2
  echo "  (read back '${CONTAINER_LABEL:-<none>}'); this harness did not create it." >&2; exit 1; }

psql_() { docker exec -i "${CONTAINER}" psql -U postgres -d "${1}" -tA -v ON_ERROR_STOP=1 "${@:2}"; }

# ---- 1. build the variant: the WHOLE statement, then prove it. ---------------------------
#
# THE DEFECT THIS REPLACES. The lock is written across TWO lines. A line-oriented
# `grep -v 'perform pg_advisory_xact_lock('` removed the first and left the second —
# `hashtextextended(...) 0));` — an orphaned expression with an unmatched paren. The old
# guard counted removed LINES and checked that one of them named the lock, so it passed while
# the variant could not be parsed. The negative control then died at apply time and reported
# nothing, which is the worst outcome: a test that looks like it ran.
#
# So: remove the statement, assert the copy is COMPLETE, assert nothing is orphaned, and
# assert the variant's structure is balanced.
perl -0pe 's/^[ \t]*perform[ \t]+pg_advisory_xact_lock\(.*?\);[ \t]*\n//ms' \
     "${MIGRATION}" > "${VARIANT}"

# `diff` EXITS 1 WHEN THE FILES DIFFER — the expected outcome for a variant that MUST differ by
# the lock statement. Under `set -o pipefail` a pipeline ending in `grep -q` therefore reported
# NON-ZERO exactly when the removal worked, so the guards below fired on success: C5 stopped with
# "the statements removed do not name the advisory lock" precisely when they did. (`grep -q` also
# ends the pipe early, which can signal the writers.)
#
# So: run `diff` ONCE, with no pipeline, and classify its status explicitly — 0 identical,
# 1 different, anything else a real error. The captured text is then tested with bash pattern
# matching, which uses no pipe and cannot be influenced by pipefail. `pipefail` stays ON.
DIFF_RC=0
DIFF_OUT="$(diff "${MIGRATION}" "${VARIANT}")" || DIFF_RC=$?
case "${DIFF_RC}" in
  0) echo "STOPPED: nothing was removed — the variant is identical to the migration." >&2
     exit 1 ;;
  1) : ;;                       # differences found: the expected case
  *) echo "STOPPED: diff exited ${DIFF_RC} — the comparison could not be made." >&2
     exit 1 ;;
esac
REMOVED="$(grep '^<' <<< "${DIFF_OUT}" || true)"
REMOVED_LINES="$(grep -c '^<' <<< "${DIFF_OUT}" || true)"
[ "${REMOVED_LINES}" -ge 1 ] || {
  echo "STOPPED: nothing was removed — diff reported differences but no removed lines." >&2
  exit 1; }
case "${REMOVED}" in
  *pg_advisory_xact_lock*) : ;;
  *) echo "STOPPED: the statements removed do not name the advisory lock." >&2; exit 1 ;;
esac
case "${REMOVED}" in
  *hashtextextended*) : ;;
  *) echo "STOPPED: the lock's key expression was not removed with it." >&2; exit 1 ;;
esac

# NOTHING ORPHANED: the lock's argument expression must not survive anywhere.
if grep -q 'hashtextextended(p_legacy_instance_id' "${VARIANT}"; then
  echo "STOPPED: the variant still carries the lock's key expression, so the statement was" \
       "only partly removed and the variant would not parse." >&2
  exit 1
fi
# The ONLY other difference must be the lock: the variant must keep one function, one table.
grep -q 'create function public.record_review_instance_coexistence_decision(' "${VARIANT}" || {
  echo "STOPPED: the variant lost the function." >&2; exit 1; }
grep -q 'create table if not exists public.review_instance_coexistence_decisions' "${VARIANT}" || {
  echo "STOPPED: the variant lost the table." >&2; exit 1; }
# BALANCE: an orphaned `));` is exactly what a paren count catches. Comments are stripped
# first so prose cannot skew the count.
python3 - "${VARIANT}" <<'BALANCE' || { echo "STOPPED: the variant is not parenthesis-balanced." >&2; exit 1; }
import sys, pathlib
text = pathlib.Path(sys.argv[1]).read_text()
code = "\n".join(l for l in text.splitlines() if not l.strip().startswith("--"))
depth = 0
for ch in code:
    depth += (ch == "(") - (ch == ")")
sys.exit(0 if depth == 0 else 1)
BALANCE

echo '=== C5: the negative control (lock removed, separate database, temporary file) ==='
echo "  removed exactly: $(diff "${MIGRATION}" "${VARIANT}" | grep '^<' | sed 's/^< *//')"

# ---- 2a. PARSE THE VARIANT FIRST, IN ITS OWN THROWAWAY DATABASE ---------------------------
#
# Structural checks are a pre-filter: parenthesis balance does not prove a file COMPILES.
# Before c5db is touched, the variant is applied to a database created for that purpose. A
# variant that does not parse stops the run HERE, with a named code — rather than failing at
# the race and being read as an inconclusive result.
PARSE_DB="stage8b_variant_parse"
psql_ postgres -c "drop database if exists ${PARSE_DB}" >/dev/null \
  || { echo "STOPPED: PARSE_DB_NOT_DROPPABLE — cannot prepare the throwaway database" >&2; exit 1; }
psql_ postgres -c "create database ${PARSE_DB}" >/dev/null \
  || { echo "STOPPED: PARSE_DB_NOT_CREATABLE — cannot prepare the throwaway database" >&2; exit 1; }
docker exec -i "${CONTAINER}" psql -U postgres -d "${PARSE_DB}" -q -v ON_ERROR_STOP=1 \
  -c "set steelspec_8b.disposable = 'yes'" -f - \
  < "${HARNESS_DIR}/01_schema.sql" >/dev/null \
  || { echo "STOPPED: PARSE_SCHEMA_FAILED — the throwaway schema did not apply" >&2; exit 1; }
if ! docker exec -i "${CONTAINER}" psql -U postgres -d "${PARSE_DB}" -q -v ON_ERROR_STOP=1 \
       -f - < "${VARIANT}" >/tmp/c5_parse.out 2>&1; then
  echo "STOPPED: VARIANT_DOES_NOT_APPLY — the lock-free variant was refused by PostgreSQL:" >&2
  sed 's/^/    /' /tmp/c5_parse.out >&2
  echo "The negative control cannot run against a variant that does not compile; c5db was" >&2
  echo "not created and nothing was applied to it. The repository migration is untouched." >&2
  exit 1
fi
echo "  variant parses and applies cleanly in ${PARSE_DB}"
psql_ postgres -c "drop database if exists ${PARSE_DB}" >/dev/null \
  || { echo "STOPPED: PARSE_DB_NOT_REMOVABLE — remove it manually: drop database ${PARSE_DB}" >&2; exit 1; }
echo "  throwaway database ${PARSE_DB} removed"

# ---- 2b. a fresh database with the variant applied ----------------------------------------
psql_ postgres -c "drop database if exists ${DB}" >/dev/null
psql_ postgres -c "create database ${DB}" >/dev/null
# THE GUARDED APPLY, IN ONE SESSION. `set steelspec_8b.disposable = 'yes'` is SESSION-scoped, so
# running it through a separate `psql_` invocation put it in a session that had already exited:
# the apply below then ran WITHOUT it and 01_schema.sql's REFUSED_NOT_A_DISPOSABLE_TARGET guard
# refused the whole file. The setting and the guarded file must reach the SAME psql, exactly as
# the parse database above does it.
docker exec -i "${CONTAINER}" psql -U postgres -d "${DB}" -q -v ON_ERROR_STOP=1 \
  -c "set steelspec_8b.disposable = 'yes'" -f - \
  < "${HARNESS_DIR}/01_schema.sql" >/dev/null
docker exec -i "${CONTAINER}" psql -U postgres -d "${DB}" -q -v ON_ERROR_STOP=1 \
  -f - < "${VARIANT}" >/dev/null
echo '  variant applied to the disposable database c5db'

# ---- 3. the same race as C1 ---------------------------------------------------------------
now_ms() { python3 -c 'import time; print(int(time.time()*1000))'; }
a_start=$(now_ms)
( docker exec -i "${CONTAINER}" psql -U postgres -d "${DB}" -tA -v ON_ERROR_STOP=1 <<SQL
begin;
select public.record_review_instance_coexistence_decision(
  '${PROJECT}','${LEGACY}','${ASSY}','RESOLVED_SEPARATE','winner, no lock','reviewer-a');
select pg_sleep(${HOLD});
commit;
SQL
) >/tmp/c5a.out 2>&1 &
a_pid=$!
sleep 1
b_start=$(now_ms)
( docker exec -i "${CONTAINER}" psql -U postgres -d "${DB}" -tA -v ON_ERROR_STOP=1 <<SQL
begin;
select public.record_review_instance_coexistence_decision(
  '${PROJECT}','${LEGACY}','${ASSY}','RESOLVED_SAME','loser, no lock','reviewer-b');
commit;
SQL
) >/tmp/c5b.out 2>&1 &
b_pid=$!
wait "${a_pid}" || true; wait "${b_pid}" || true
b_end=$(now_ms)

n=$(psql_ "${DB}" -c 'select count(*) from public.review_instance_coexistence_decisions')
h=$(psql_ "${DB}" -c "select count(*) from public.review_instance_coexistence_decisions d
        where not exists (select 1 from public.review_instance_coexistence_decisions s
                           where s.supersedes_id = d.id)")
echo "  rows: ${n} | heads: ${h} | loser: $(( b_end - b_start )) ms"
echo "  loser said: $(grep -oE 'COEXISTENCE_REFUSED_[A-Z_]+' /tmp/c5b.out | head -1 || echo '(no refusal — it was admitted)')"

if [ "${n}" -gt "1" ]; then
  echo '  -> PASS: with the lock removed, the race REAPPEARS (two rows, two heads).'
  echo '     Therefore the lock in the migration under review is what serialises C1.'
  echo '     Cross-check: run 10_concurrency.sh C1 and confirm it reports 1 row, 1 head.'
else
  echo '  -> FAIL: with the lock removed the outcome was still a single head.'
  echo '     Something OTHER than the advisory lock is serialising these calls, so C1 does'
  echo '     not demonstrate that the lock works. Investigate before trusting C1.'
fi
echo
echo 'The variant lived in a temporary file and the database c5db is removed by 99_cleanup.sh.'
echo 'No repository file was modified.'
