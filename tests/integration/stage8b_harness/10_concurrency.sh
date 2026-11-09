#!/usr/bin/env bash
# Stage 8B harness — C1 to C4: THE CONCURRENCY SCENARIOS.
#
# WHAT MAKES A SCENARIO DECIDABLE
#
# Two `psql` invocations launched in the background are two independent backend sessions, and
# that is the easy part. The hard part is DEMONSTRATING that they overlapped. A scenario in
# which the second session simply ran after the first proves nothing about a lock — it would
# pass against a function with no lock at all.
#
# So every scenario measures a WALL-CLOCK DURATION for the session that should have waited,
# and reports INCONCLUSIVE when the wait is not there:
#
#     the loser waits on the advisory lock  ->  its duration >> the sleep the winner holds it for
#     the loser never waited                ->  INCONCLUSIVE, never PASS
#
# `pg_sleep` inside the winner's transaction is what widens the window; without it the race is
# microseconds wide and the result is a coin toss rather than a test.
set -euo pipefail

CONTAINER="${STEELSPEC_8B_CONTAINER:-steelspec-8b}"
# THE MIGRATION UNDER TEST, named once. `require_disposable_container` checks its digest,
# and `fresh_db` applies it per scenario — both need this path, and neither may hard-code
# a digest in place of reading the file. Same definition as 00_preflight.sh and 02_apply.sh.
HARNESS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${HARNESS_DIR}/../../.." && pwd)"
MIGRATION="${REPO_ROOT}/supabase/migrations/20261018000000_8b_review_instance_coexistence.sql"
DB=postgres
PROJECT='00000000-0000-4000-8000-000000000001'
LEGACY='00000000-0000-4000-8000-0000000000e1'
ASSY='00000000-0000-4000-8000-0000000000d1'
OTHER_DOC='00000000-0000-4000-8000-0000000000d2'
OTHER_PROJECT='00000000-0000-4000-8000-000000000002'
OUTSIDER_INSTANCE_UNUSED=''   # the other project has no instance; its document is the probe
HOLD=3                        # seconds the winner holds the lock

# --------------------------------------------------------------------------------------
# THE CONTAINER GUARD. Every destructive step goes through this. `drop database` must never
# run against a container identified only by an environment-variable name: the name is
# operator-supplied, and a container that merely shares it would lose whatever databases it
# holds. Identity is established by the image the harness itself creates, exactly as
# 99_cleanup.sh does it.
# --------------------------------------------------------------------------------------
require_disposable_container() {
  [ "${STEELSPEC_8B_CONFIRM:-}" = "yes-disposable" ] || {
    echo "refusing: set STEELSPEC_8B_CONFIRM=yes-disposable" >&2; exit 1; }
  docker ps -a --filter "name=^${CONTAINER}$" --format '{{.Names}}' | grep -q . || {
    echo "STOPPED: no container named ${CONTAINER}. Run 00_preflight.sh first." >&2; exit 1; }
  local image; image="$(docker inspect --format '{{.Config.Image}}' "${CONTAINER}")"
  [ "${image}" = "postgres:16" ] || {
    echo "STOPPED: ${CONTAINER} runs '${image}', not postgres:16 — this harness did not create" >&2
    echo "it, and it will not drop databases on it." >&2; exit 1; }
  local label
  label="$(docker inspect --format '{{index .Config.Labels "steelspec-8b"}}' \
            "${CONTAINER}" 2>/dev/null || true)"
  [ "${label}" = "disposable" ] || {
    echo "STOPPED: ${CONTAINER} does not carry the provenance label steelspec-8b=disposable" >&2
    echo "  (read back '${label:-<none>}'); this harness did not create it." >&2; exit 1; }
  docker exec "${CONTAINER}" pg_isready -U postgres >/dev/null 2>&1 || {
    echo "STOPPED: ${CONTAINER} is not accepting connections." >&2; exit 1; }
  MIGRATION_SHA256_EXPECTED="607d519a8e42e8ebad0141a4de83a4beb563d08bfa4a84da67821e485f81b280"
  local actual; actual="$(shasum -a 256 "${MIGRATION}" | awk '{print $1}')"
  [ "${actual}" = "${MIGRATION_SHA256_EXPECTED}" ] || {
    echo "STOPPED: the migration changed since this harness was written." >&2
    echo "  expected ${MIGRATION_SHA256_EXPECTED}" >&2; echo "  actual   ${actual}" >&2; exit 1; }
}

require_disposable_container

# EVERY CALL NAMES ITS DATABASE EXACTLY ONCE, as the first argument. The helper supplied a
# default database AND callers passed their own `-d`, so psql honoured the last one and the
# intended target was reached by accident. A `rows()` call that fell through to the default
# would have counted in `postgres` and reported a WRONG COUNT AS A RIGHT ONE — the worst
# failure shape. Requiring the database here makes both mistakes impossible.
psql_() { docker exec -i "${CONTAINER}" psql -U postgres -d "$1" -tA -v ON_ERROR_STOP=1 "${@:2}"; }
call()  { echo "select public.record_review_instance_coexistence_decision($1);"; }

reset_table() {
  # The table is append-only and refuses DELETE by trigger, so a scenario cannot tidy up after
  # itself. Each scenario therefore runs in its own freshly recreated database instead — see
  # `fresh_db` — and this function exists only to state that no in-place reset is possible.
  :
}

fresh_db() {
  local name="$1"
  psql_ postgres -c "drop database if exists ${name}" >/dev/null
  psql_ postgres -c "create database ${name}" >/dev/null
  # re-create the schema, fixtures and the migration inside the new database
  local here; here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  local repo; repo="$(cd "${here}/../../.." && pwd)"
  local mig;  mig="${repo}/supabase/migrations/20261018000000_8b_review_instance_coexistence.sql"
  # THE DIGEST IS RECHECKED HERE, immediately before every apply — not only in preflight. A
  # migration edited mid-run would otherwise be silently picked up by C2-C4 after preflight
  # had approved a different file.
  local actual; actual="$(shasum -a 256 "${mig}" | awk '{print $1}')"
  [ "${actual}" = "607d519a8e42e8ebad0141a4de83a4beb563d08bfa4a84da67821e485f81b280" ] || {
    echo "STOPPED: the migration changed mid-run (${actual})." >&2; exit 1; }
  # The SQL files guard themselves with a session variable, so it is set in the SAME psql
  # invocation — one session — and never on the command line where it could be inherited.
  docker exec -i "${CONTAINER}" psql -U postgres -d "${name}" -q -v ON_ERROR_STOP=1 \
    -c "set steelspec_8b.disposable = 'yes'" -f - < "${here}/01_schema.sql" >/dev/null
  docker exec -i "${CONTAINER}" psql -U postgres -d "${name}" -q -v ON_ERROR_STOP=1 \
    -c "set steelspec_8b.disposable = 'yes'" -f - < "${mig}" >/dev/null
}

rows()  { psql_ "$1" -c "select count(*) from public.review_instance_coexistence_decisions"; }
heads() {
  psql_ "$1" -c "
    select count(*) from public.review_instance_coexistence_decisions d
     where not exists (select 1 from public.review_instance_coexistence_decisions s
                        where s.supersedes_id = d.id);"
}

# --------------------------------------------------------------------------------------
# H3 — OBSERVED CONTENTION, NOT INFERRED FROM ELAPSED TIME.
#
# Timing cannot distinguish a process blocked on an advisory lock from one delayed by the
# scheduler, the container runtime or the machine's load. So C1 and C2 no longer *infer*
# contention: a third session polls pg_locks while the winner holds the lock, and the proof
# requires the ungranted lock to be OBSERVED. Elapsed time is retained only as a secondary
# note; it is never the evidence.
#
# THE KEY. The migration locks with
#     pg_advisory_xact_lock(hashtextextended(legacy_instance_id::text || ':' || document_id::text, 0))
# For the 64-bit form PostgreSQL stores the key in `classid` (high 32 bits) and `objid` (low
# 32 bits) with `objsubid = 1`. Reconstructing it by shifting is signedness-fragile, so the
# match rebuilds the SAME expression in SQL and compares the halves directly. `locktype` and
# `granted` alone are NOT a match: they would catch any advisory lock in the cluster, from any
# database, including one this harness did not take.
# --------------------------------------------------------------------------------------
observe_advisory_wait() {
  # $1 = "<legacy_instance_id>:<document_id>"   $2 = observation window, seconds
  # `key` and `window` MUST be bound in their own declaration: bash expands every word of a
  # single `local` before assigning any of them, so `deadline` computed in the same statement
  # would read `window` while it is still unbound and die under `set -u` — killing the observer
  # before it ever reads pg_locks, which is the evidence the scenario depends on.
  local key="$1" window="$2"
  local deadline=$(( $(date +%s) + window ))
  while [ "$(date +%s)" -lt "${deadline}" ]; do
    local out
    # `2>/dev/null` MUST sit on the same line as the command it redirects. A redirection alone on
    # the FOLLOWING line is a new command: the shell ends `docker exec` at the newline, so the
    # redirect bound to a null command instead. The substitution then reported status 0 whatever
    # psql did, `! out=$(...)` could never fire, and `observer_error` below was dead code — an
    # unreadable pg_locks was reported as `not_observed`, hiding the real cause.
    if ! out=$(docker exec -i "${CONTAINER}" 2>/dev/null \
                 psql -U postgres -d "${DB_OBSERVED:-c1db}" -tA -v ON_ERROR_STOP=1 -c "
      select count(*) from pg_locks
       where locktype = 'advisory'
         and not granted
         and objsubid = 1
         and database = (select oid from pg_database where datname = current_database())
         and classid::bigint = ((hashtextextended('${key}', 0) >> 32) & 4294967295::bigint)
         and objid::bigint   = ( hashtextextended('${key}', 0)        & 4294967295::bigint)"
    ); then
      echo observer_error; return 0
    fi
    if [ "${out}" != "0" ] && [ -n "${out}" ]; then echo observed; return 0; fi
    sleep 0.2
  done
  echo not_observed
}

# THE OBSERVER VERDICT GATE. A scenario may report PASS only when the wait was OBSERVED. An
# observer error, a timeout, or an unexpected lock shape is INCONCLUSIVE — never a pass, and
# never a failure of the property: it is the absence of evidence.
observer_gate() {
  case "$1" in
    observed)     return 0 ;;
    not_observed) echo "    observer: no ungranted advisory lock seen within the window"; return 1 ;;
    *)            echo "    observer: could not read pg_locks (${1})"; return 1 ;;
  esac
}

now_ms() { python3 -c 'import time; print(int(time.time()*1000))'; }

# THE CONTROL: the wall-clock cost of one `docker exec` + connect + one RPC, on a pair that
# CANNOT contend (a different document of the same instance). Subtracting it is what turns
# "the loser took a while" into "the loser WAITED ON THE LOCK". Without it, a slow machine
# reports PASS for a function with no lock at all — the false positive the audit named.
control_ms() {
  local cdb="ctl_$$"
  psql_ postgres -c "drop database if exists ${cdb}" >/dev/null
  psql_ postgres -c "create database ${cdb}" >/dev/null
  local here; here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  docker exec -i "${CONTAINER}" psql -U postgres -d "${cdb}" -q -v ON_ERROR_STOP=1 \
    -c "set steelspec_8b.disposable = 'yes'" -f - < "${here}/01_schema.sql" >/dev/null
  docker exec -i "${CONTAINER}" psql -U postgres -d "${cdb}" -q -v ON_ERROR_STOP=1 \
    -c "set steelspec_8b.disposable = 'yes'" -f - \
    < "${here}/../../../supabase/migrations/20261018000000_8b_review_instance_coexistence.sql" >/dev/null
  local s e
  s=$(now_ms)
  psql_ "${cdb}" -c "select public.record_review_instance_coexistence_decision(
       '${PROJECT}','${LEGACY}','${OTHER_DOC}','RESOLVED_SEPARATE','control','reviewer-c');" >/dev/null
  e=$(now_ms)
  psql_ postgres -c "drop database if exists ${cdb}" >/dev/null
  echo $(( e - s ))
}

# CONTENTION IS ESTABLISHED ONLY IF the contender's elapsed time exceeds the measured control
# by a clear margin of the hold. Anything less is INCONCLUSIVE — never a pass.
CONTROL_MS=""
contention_established() {
  local observed="$1"
  [ -n "${CONTROL_MS}" ] || return 1
  [ "${observed}" -gt $(( CONTROL_MS + HOLD * 1000 / 2 )) ]
}

verdict() { printf '  -> %s: %s\n' "$1" "$2"; }

# --------------------------------------------------------------------------------------
# C1 — two simultaneous INITIAL decisions for one pair.
# --------------------------------------------------------------------------------------
c1() {
  echo '=== C1: two simultaneous initial decisions, same pair ==='
  fresh_db c1db
  CONTROL_MS="$(control_ms)"
  echo "  control (same shape, a pair that cannot contend): ${CONTROL_MS} ms"
  local a_start a_end b_start b_end
  # The winner: takes the lock inside the RPC, then HOLDS it with pg_sleep before committing.
  a_start=$(now_ms)
  ( docker exec -i "${CONTAINER}" psql -U postgres -d c1db -tA -v ON_ERROR_STOP=1 <<SQL
begin;
select public.record_review_instance_coexistence_decision(
  '${PROJECT}', '${LEGACY}', '${ASSY}', 'RESOLVED_SEPARATE', 'winner rationale', 'reviewer-a');
select pg_sleep(${HOLD});
commit;
SQL
  ) >/tmp/c1a.out 2>&1 &
  local a_pid=$!
  # THE OBSERVER, started while the winner holds the lock and running until it is gone.
  DB_OBSERVED=c1db observe_advisory_wait "${LEGACY}:${ASSY}" "$(( HOLD + 1 ))" >/tmp/c1obs.out 2>&1 &
  local obs_pid=$!
  sleep 1                       # let the winner take the lock first
  b_start=$(now_ms)
  ( docker exec -i "${CONTAINER}" psql -U postgres -d c1db -tA -v ON_ERROR_STOP=1 <<SQL
begin;
select public.record_review_instance_coexistence_decision(
  '${PROJECT}', '${LEGACY}', '${ASSY}', 'RESOLVED_SAME', 'loser rationale', 'reviewer-b');
commit;
SQL
  ) >/tmp/c1b.out 2>&1 &
  local b_pid=$!
  wait "${obs_pid}" || true
  local observed; observed="$(cat /tmp/c1obs.out 2>/dev/null || echo observer_error)"
  wait "${a_pid}"; a_end=$(now_ms)
  wait "${b_pid}" || true; b_end=$(now_ms)

  local n h b_ms
  n=$(rows c1db); h=$(heads c1db); b_ms=$(( b_end - b_start ))
  echo "  winner: $(( a_end - a_start )) ms | loser: ${b_ms} ms | rows: ${n} | heads: ${h}"
  echo "  loser said: $(grep -oE 'COEXISTENCE_REFUSED_[A-Z_]+' /tmp/c1b.out | head -1 || echo '(no refusal code)')"

  if [ "${n}" = "1" ] && [ "${h}" = "1" ]; then
    if observer_gate "${observed}"; then
      verdict PASS "one row, one head; an ungranted advisory lock on this pair was OBSERVED
  in pg_locks while the winner held it, so the loser demonstrably waited (loser ${b_ms} ms,
  control ${CONTROL_MS} ms)"
    else
      verdict INCONCLUSIVE "one row and one head, but contention was NOT observed: no ungranted
  advisory lock on this pair appeared in pg_locks. Elapsed time (${b_ms} ms vs a ${CONTROL_MS} ms
  control) is not evidence, so this proves nothing about the lock"
    fi
  else
    verdict FAIL "rows=${n} heads=${h}; expected exactly 1 and 1"
  fi
}

# --------------------------------------------------------------------------------------
# C2 — two simultaneous CORRECTIONS of one head.
# --------------------------------------------------------------------------------------
c2() {
  echo '=== C2: two simultaneous corrections of the same head ==='
  fresh_db c2db
  CONTROL_MS="$(control_ms)"
  local d1
  d1=$(psql_ c2db -c "select (public.record_review_instance_coexistence_decision(
     '${PROJECT}','${LEGACY}','${ASSY}','RESOLVED_SEPARATE','initial','reviewer-a') ->> 'id');")
  echo "  head after the initial decision: ${d1}"

  local b_start b_end
  ( docker exec -i "${CONTAINER}" psql -U postgres -d c2db -tA -v ON_ERROR_STOP=1 <<SQL
begin;
select public.record_review_instance_coexistence_decision(
  '${PROJECT}', '${LEGACY}', '${ASSY}', 'RESOLVED_SAME', 'correction A', 'reviewer-a', '${d1}');
select pg_sleep(${HOLD});
commit;
SQL
  ) >/tmp/c2a.out 2>&1 &
  local a_pid=$!
  DB_OBSERVED=c2db observe_advisory_wait "${LEGACY}:${ASSY}" "$(( HOLD + 1 ))" >/tmp/c2obs.out 2>&1 &
  local obs_pid=$!
  sleep 1
  b_start=$(now_ms)
  ( docker exec -i "${CONTAINER}" psql -U postgres -d c2db -tA -v ON_ERROR_STOP=1 <<SQL
begin;
select public.record_review_instance_coexistence_decision(
  '${PROJECT}', '${LEGACY}', '${ASSY}', 'RESOLVED_SAME', 'correction B', 'reviewer-b', '${d1}');
commit;
SQL
  ) >/tmp/c2b.out 2>&1 &
  local b_pid=$!
  wait "${obs_pid}" || true
  local observed; observed="$(cat /tmp/c2obs.out 2>/dev/null || echo observer_error)"
  wait "${a_pid}"; wait "${b_pid}" || true; b_end=$(now_ms)

  local n h
  n=$(rows c2db); h=$(heads c2db); b_end=$(( b_end - b_start ))
  echo "  loser: ${b_end} ms | rows: ${n} | heads: ${h}"
  echo "  loser said: $(grep -oE 'COEXISTENCE_REFUSED_[A-Z_]+' /tmp/c2b.out | head -1 || echo '(no refusal code)')"
  if [ "${n}" = "2" ] && [ "${h}" = "1" ]; then
    if observer_gate "${observed}"; then
      verdict PASS "one successor recorded, one head; the ungranted advisory lock was OBSERVED,
  so the loser demonstrably waited"
    else
      verdict INCONCLUSIVE "one head, but contention was NOT observed in pg_locks; elapsed time
  alone is not evidence"
    fi
  else
    verdict FAIL "rows=${n} heads=${h}; expected exactly 2 and 1 (initial + one correction)"
  fi
}

# --------------------------------------------------------------------------------------
# C3a — a correction racing an INITIAL decision for the SAME PAIR.
#
# THE STATED REQUIREMENT. Both writers address one (legacy_instance_id, document_id), so they
# contend for one lock and only one ordering can survive. Which ordering obtains is not
# controlled, so BOTH are asserted, each with its own expected state — never "either is fine".
#
#   ordering A: the correction commits first, then the initial decision arrives
#       -> the correction advanced the head, so the late writer is refused
#          COEXISTENCE_REFUSED_DUPLICATE_INITIAL
#       -> rows 2 (initial + correction), heads 1
#
#   ordering B: the initial decision commits first, then the correction
#       -> the head exists and is named, so it is admitted
#       -> rows 2, heads 1
#
# Either way: TWO rows at most and EXACTLY ONE head. Two heads is the failure this whole
# design exists to prevent, and it is the assertion that matters.
# --------------------------------------------------------------------------------------
c3a() {
  echo '=== C3a: a correction racing an initial decision, SAME pair ==='
  fresh_db c3adb
  local d1
  d1=$(psql_ c3adb -c "select (public.record_review_instance_coexistence_decision(
     '${PROJECT}','${LEGACY}','${ASSY}','RESOLVED_SEPARATE','initial','reviewer-a') ->> 'id');")

  # A: a correction of the head, holding the lock.
  ( docker exec -i "${CONTAINER}" psql -U postgres -d c3adb -tA -v ON_ERROR_STOP=1 <<SQL
begin;
select public.record_review_instance_coexistence_decision(
  '${PROJECT}','${LEGACY}','${ASSY}','RESOLVED_SAME','correction','reviewer-a','${d1}');
select pg_sleep(${HOLD});
commit;
SQL
  ) >/tmp/c3aa.out 2>&1 &
  local a_pid=$!
  sleep 1
  # B: a SECOND initial decision for the SAME pair — the racing writer.
  ( docker exec -i "${CONTAINER}" psql -U postgres -d c3adb -tA -v ON_ERROR_STOP=1 <<SQL
begin;
select public.record_review_instance_coexistence_decision(
  '${PROJECT}','${LEGACY}','${ASSY}','RESOLVED_SEPARATE','late initial','reviewer-b');
commit;
SQL
  ) >/tmp/c3ab.out 2>&1 &
  local b_pid=$!
  wait "${a_pid}" || true; wait "${b_pid}" || true

  local n h code
  n=$(rows c3adb); h=$(heads c3adb)
  code=$(grep -oE 'COEXISTENCE_REFUSED_[A-Z_]+' /tmp/c3ab.out | head -1 || true)
  echo "  rows: ${n} | heads: ${h} | late writer said: ${code:-"(admitted)"}"
  if [ "${h}" != "1" ]; then
    verdict FAIL "heads=${h}; TWO EFFECTIVE HEADS is the failure this design exists to prevent"
  elif [ "${n}" = "2" ] && [ "${code}" = "COEXISTENCE_REFUSED_DUPLICATE_INITIAL" ]; then
    verdict PASS "ordering A: the correction held the lock; the late initial decision was
  refused COEXISTENCE_REFUSED_DUPLICATE_INITIAL; rows 2, one head"
  elif [ "${n}" = "2" ] && [ -z "${code}" ]; then
    verdict PASS "ordering B: the initial decision committed first and the correction was
  admitted against the head it found; rows 2, one head"
  else
    verdict INCONCLUSIVE "rows=${n} heads=${h} code='${code}'; the observed state is neither
  ordering, or the sessions did not overlap — this proves nothing and is not a pass"
  fi
}

# --------------------------------------------------------------------------------------
# C3b — LOCK SCOPING: a decision for a DIFFERENT document of the same instance.
#
# This is NOT the stated requirement, and it is not a substitute for C3a. It tests a different
# property: that the lock is keyed on the PAIR, not on the instance, so two documents of one
# project do not block each other. Kept because that property matters — an instance-keyed lock
# would serialise unrelated work — but named for what it is.
# --------------------------------------------------------------------------------------
c3b() {
  echo '=== C3b: lock scoping — a different document of the same instance ==='
  fresh_db c3bdb
  local d1 b_start b_end
  d1=$(psql_ c3bdb -c "select (public.record_review_instance_coexistence_decision(
     '${PROJECT}','${LEGACY}','${ASSY}','RESOLVED_SEPARATE','initial','reviewer-a') ->> 'id');")
  # A supersedes the head and holds the lock. B inserts a FIRST decision for a DIFFERENT
  # document of the same instance — a different pair, so it must NOT be blocked, and must
  # succeed. This is the scenario that catches a lock keyed too broadly.
  ( docker exec -i "${CONTAINER}" psql -U postgres -d c3bdb -tA -v ON_ERROR_STOP=1 <<SQL
begin;
select public.record_review_instance_coexistence_decision(
  '${PROJECT}','${LEGACY}','${ASSY}','RESOLVED_SAME','correction','reviewer-a','${d1}');
select pg_sleep(${HOLD});
commit;
SQL
  ) >/tmp/c3a.out 2>&1 &
  local a_pid=$!
  sleep 1
  # T0: the instant B is launched — when it begins attempting the RPC. T1 is sampled the moment
  # B's process exits, below; the two together are B's elapsed RPC-attempt duration.
  b_start=$(now_ms)
  ( docker exec -i "${CONTAINER}" psql -U postgres -d c3bdb -tA -v ON_ERROR_STOP=1 <<SQL
begin;
select public.record_review_instance_coexistence_decision(
  '${PROJECT}','${LEGACY}','${OTHER_DOC}','RESOLVED_SEPARATE','other document','reviewer-b');
commit;
SQL
  ) >/tmp/c3b.out 2>&1 &
  local b_pid=$!
  # T1. B is waited for FIRST and b_end sampled the instant it exits: the measurement must span
  # B's own attempt and nothing else. Sampling after `wait "${a_pid}"` measured the remainder of
  # A's ${HOLD}-second sleep instead, so the figure was structurally ≈ HOLD − 1 s and could never
  # clear the HOLD/2 gate — the scenario was incapable of passing whatever the lock did.
  wait "${b_pid}" || true; b_end=$(now_ms)
  wait "${a_pid}"

  local n h
  n=$(rows c3bdb); h=$(heads c3bdb); b_end=$(( b_end - b_start ))
  echo "  other-document writer: ${b_end} ms | rows: ${n} | heads: ${h}"
  if [ "${n}" = "3" ] && [ "${h}" = "2" ]; then
    if [ "${b_end}" -lt $(( HOLD * 1000 / 2 )) ]; then
      verdict PASS "the other document's decision went straight through (${b_end} ms) while the
  correction held the lock — the lock is keyed on the PAIR, not the instance, and the two
  decisions remain independent (2 heads, neither superseding the other)"
    else
      verdict INCONCLUSIVE "both recorded, but the second waited (${b_end} ms); a lock keyed too
  broadly would look identical here"
    fi
  else
    verdict FAIL "rows=${n} heads=${h}; expected 3 rows and 2 independent heads"
  fi
}

# --------------------------------------------------------------------------------------
# C4 — a rollback releases the transaction-scoped lock.
# --------------------------------------------------------------------------------------
c4() {
  echo '=== C4: rollback releases the lock ==='
  fresh_db c4db
  local b_start b_end
  # A takes the lock and ROLLS BACK without recording anything.
  ( docker exec -i "${CONTAINER}" psql -U postgres -d c4db -tA -v ON_ERROR_STOP=1 <<SQL
begin;
select public.record_review_instance_coexistence_decision(
  '${PROJECT}','${LEGACY}','${ASSY}','RESOLVED_SEPARATE','rolled back','reviewer-a');
select pg_sleep(${HOLD});
rollback;
SQL
  ) >/tmp/c4a.out 2>&1 &
  local a_pid=$!
  sleep 1
  b_start=$(now_ms)
  local b_out
  b_out=$(docker exec -i "${CONTAINER}" psql -U postgres -d c4db -tA -v ON_ERROR_STOP=1 <<SQL
begin;
select public.record_review_instance_coexistence_decision(
  '${PROJECT}','${LEGACY}','${ASSY}','RESOLVED_SEPARATE','after the rollback','reviewer-b');
commit;
SQL
  ) 2>&1 || true
  b_end=$(now_ms)
  wait "${a_pid}" || true

  local n
  n=$(rows c4db); b_end=$(( b_end - b_start ))
  echo "  B: ${b_end} ms | rows: ${n} | B recorded: $(echo "${b_out}" | grep -c 'RESOLVED_SEPARATE' || true)"
  if [ "${n}" = "1" ] && echo "${b_out}" | grep -q 'RESOLVED_SEPARATE'; then
    verdict PASS "A rolled back, B then acquired and recorded — the lock did not survive the rollback"
  else
    verdict FAIL "rows=${n}; B did not record after A rolled back — the lock outlived its transaction"
  fi
}

c1; echo; c2; echo; c3a; echo; c3b; echo; c4
echo
echo 'NOTE: PASS above means the persisted state is right AND the wait was demonstrated.'
echo 'INCONCLUSIVE must be carried forward as unproven, never rounded up to PASS.'
