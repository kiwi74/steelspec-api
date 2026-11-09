#!/usr/bin/env bash
# P4 harness — NEGATIVE CONTROLS (plan §5).
#
# A positive concurrency test can pass because the two sessions happened not to overlap, or
# because a different mechanism (the row-locking read) serialised them. A negative control
# removes a mechanism and asks whether the outcome changes. If it does not, the control is
# INCONCLUSIVE, never PASS.
set -euo pipefail

HARNESS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
source "${HARNESS_DIR}/lib.sh"

make_tmp
echo "=== P4 negative controls ==="
require_confirmation
require_docker
require_disposable_container
require_digest

PASSES=0
FAILS=0
INCONS=0

record() { # status label detail
    local status="$1" label="$2" detail="${3:-}"
    printf '%s: %s%s\n' "${label}" "${status}" "${detail:+ — ${detail}}"
    case "${status}" in
        PASS) PASSES=$((PASSES + 1)) ;;
        FAIL) FAILS=$((FAILS + 1)) ;;
        INCONCLUSIVE) INCONS=$((INCONS + 1)) ;;
    esac
}

assert_variant_diff() { # variant expected_removed [expected_added]
    local variant="$1" expected_removed="$2" expected_added="${3:-0}" removed added
    removed="$(diff "${MIGRATION}" "${variant}" | grep -c '^<' || true)"
    added="$(diff "${MIGRATION}" "${variant}" | grep -c '^>' || true)"
    if [ "${removed}" -ne "${expected_removed}" ] || [ "${added}" -ne "${expected_added}" ]; then
        return 1
    fi
    return 0
}

# --------------------------------------------------------------------------------------
# NC1 — the advisory lock removed, everything else kept.
#
# The row-locking read remains, so this control may still refuse the cycle (the loser's
# SELECT ... FOR UPDATE blocks on the winner's row lock). If it does, the control is
# INCONCLUSIVE: it has not shown the ADVISORY LOCK's contribution.
# --------------------------------------------------------------------------------------
VARIANT1="${TMP_DIR}/p4_nolock.sql"
sed '/pg_advisory_xact_lock(hashtextextended(new.project_id::text, 0));/d' \
    "${MIGRATION}" > "${VARIANT1}"
if ! assert_variant_diff "${VARIANT1}" 1; then
    record FAIL "NC1 variant" "the variant is not a one-statement subtraction"
else
    fresh_schema_db p4_nc1
    docker exec -i "${CONTAINER}" psql -U postgres -d p4_nc1 -q -v ON_ERROR_STOP=1 \
        -f - < "${VARIANT1}" >/dev/null

    { printf '\\set VERBOSITY verbose\n'; cat <<SQL
begin;
update public.project_documents set supersedes_document_id = '${A}' where id = '${B}';
select pg_sleep(${HOLD});
commit;
SQL
    } > "${TMP_DIR}/nc1.w.sql"
    { printf '\\set VERBOSITY verbose\n'; cat <<SQL
begin;
update public.project_documents set supersedes_document_id = '${B}' where id = '${A}';
commit;
SQL
    } > "${TMP_DIR}/nc1.l.sql"

    docker exec -i "${CONTAINER}" psql -U postgres -d p4_nc1 -v ON_ERROR_STOP=1 \
        -f - < "${TMP_DIR}/nc1.w.sql" > "${TMP_DIR}/nc1.w.out" 2>&1 &
    ncw=$!
    sleep 0.5
    ncrc=0
    docker exec -i "${CONTAINER}" psql -U postgres -d p4_nc1 -v ON_ERROR_STOP=1 \
        -f - < "${TMP_DIR}/nc1.l.sql" > "${TMP_DIR}/nc1.l.out" 2>&1 || ncrc=$?
    wait "${ncw}" || true

    if [ "${ncrc}" -eq 0 ] && [ "$(cycle_count p4_nc1)" != "0" ]; then
        record PASS "NC1 no advisory lock" "both edges committed; the lock is load-bearing"
    elif [ "${ncrc}" -ne 0 ]; then
        record INCONCLUSIVE "NC1 no advisory lock" \
            "the cycle was still refused (the row-locking read serialised it); the lock's contribution is unproven"
    else
        record FAIL "NC1 no advisory lock" "unexpected state: edges=$(edge_count p4_nc1) cycles=$(cycle_count p4_nc1)"
    fi
fi

# --------------------------------------------------------------------------------------
# NC1b — the advisory lock AND the row-locking read removed. This is the pure race the
#         design exists to prevent: both opposite edges should commit.
# --------------------------------------------------------------------------------------
VARIANT2="${TMP_DIR}/p4_nolock_noforupdate.sql"
# The SELECT's terminator lives on the same line as FOR UPDATE. Deleting that line would
# leave the SELECT unterminated and run it into `if not found then`. Replace the line with a
# lone semicolon instead: the statement still ends, the row lock is gone.
sed -e '/pg_advisory_xact_lock(hashtextextended(new.project_id::text, 0));/d' \
    -e 's/^[[:space:]]*for update;[[:space:]]*$/;/' \
    "${MIGRATION}" > "${VARIANT2}"

# Exact transformation: the guard's lock line removed, the FOR UPDATE line replaced by ';'.
# That is two removed lines and one added line. The added line MUST be exactly ';' — the
# check that the SELECT still terminates and cannot concatenate with the following IF.
if ! assert_variant_diff "${VARIANT2}" 2 1; then
    record FAIL "NC1b variant" "the variant is not two removed statements plus one semicolon"
else
    added_line="$(diff "${MIGRATION}" "${VARIANT2}" | sed -n 's/^> //p')"
    removed_lock="$(diff "${MIGRATION}" "${VARIANT2}" | sed -n 's/^< //p' | grep -c 'pg_advisory_xact_lock(hashtextextended(new.project_id::text, 0));' || true)"
    removed_forupdate="$(diff "${MIGRATION}" "${VARIANT2}" | sed -n 's/^< //p' | grep -c 'for update;' || true)"

    if [ "${added_line}" != ";" ] || [ "${removed_lock}" -ne 1 ] || [ "${removed_forupdate}" -ne 1 ]; then
        record FAIL "NC1b variant" "the transformation is not exactly: remove the guard lock, replace FOR UPDATE with ;"
    else
        fresh_schema_db p4_nc1b
        docker exec -i "${CONTAINER}" psql -U postgres -d p4_nc1b -q -v ON_ERROR_STOP=1 \
            -f - < "${VARIANT2}" >/dev/null

        docker exec -i "${CONTAINER}" psql -U postgres -d p4_nc1b -v ON_ERROR_STOP=1 \
            -f - < "${TMP_DIR}/nc1.w.sql" > "${TMP_DIR}/nc1b.w.out" 2>&1 &
        ncw2=$!
        sleep 0.5
        ncrc2=0
        docker exec -i "${CONTAINER}" psql -U postgres -d p4_nc1b -v ON_ERROR_STOP=1 \
            -f - < "${TMP_DIR}/nc1.l.sql" > "${TMP_DIR}/nc1b.l.out" 2>&1 || ncrc2=$?
        ncw2rc=0
        wait "${ncw2}" || ncw2rc=$?

        # The control's claim is exact: B→A and A→B both stored, and a cycle therefore
        # present. A row count alone would accept edges pointing anywhere; `exact` names the
        # two rows.
        edges="$(edge_count p4_nc1b)"
        exact="$(psql_c p4_nc1b "select count(*) from public.project_documents where (id = '${A}' and supersedes_document_id = '${B}') or (id = '${B}' and supersedes_document_id = '${A}')")"
        cycles="$(cycle_count p4_nc1b)"

        if [ "${ncw2rc}" -ne 0 ] || [ "${ncrc2}" -ne 0 ]; then
            record INCONCLUSIVE "NC1b no lock and no row lock" \
                "a session did not commit (winner_rc=${ncw2rc} loser_rc=${ncrc2}); the race was not demonstrated"
        elif [ "${edges}" = "2" ] && [ "${exact}" = "2" ] && [ "${cycles}" != "0" ]; then
            record PASS "NC1b no lock and no row lock" \
                "both A↔B edges committed; the row-lock/advisory-lock pair is load-bearing"
        else
            record FAIL "NC1b no lock and no row lock" \
                "unexpected final relationships: edges=${edges} exact=${exact} cycles=${cycles}"
        fi
    fi
fi

# --------------------------------------------------------------------------------------
# NC2 — the deferred trigger disabled, the per-row guard kept. The immediate guard must
#         still refuse the cycle.
# --------------------------------------------------------------------------------------
fresh_db p4_nc2
psql_c p4_nc2 "alter table public.project_documents disable trigger project_documents_supersession_deferred_check" >/dev/null
{ printf '\\set VERBOSITY verbose\n'; cat <<SQL
begin;
update public.project_documents set supersedes_document_id = '${A}' where id = '${B}';
update public.project_documents set supersedes_document_id = '${B}' where id = '${A}';
commit;
SQL
} > "${TMP_DIR}/nc2.sql"
nc2rc=0
docker exec -i "${CONTAINER}" psql -U postgres -d p4_nc2 -v ON_ERROR_STOP=1 \
    -f - < "${TMP_DIR}/nc2.sql" > "${TMP_DIR}/nc2.out" 2>&1 || nc2rc=$?
psql_c p4_nc2 "alter table public.project_documents enable trigger project_documents_supersession_deferred_check" >/dev/null
if [ "${nc2rc}" -ne 0 ] && assert_sqlstate "${TMP_DIR}/nc2.out" 23514 "DOCUMENT_SUPERSESSION_CYCLE_REFUSED" \
   && [ "$(cycle_count p4_nc2)" = "0" ]; then
    record PASS "NC2 deferred disabled, guard primary"
else
    record FAIL "NC2 deferred disabled, guard primary" "got: $(tr '\n' ' ' < "${TMP_DIR}/nc2.out" | cut -c1-300)"
fi

# --------------------------------------------------------------------------------------
# NC3 — BOTH triggers disabled. The cycle must commit, proving the pair is necessary.
# --------------------------------------------------------------------------------------
fresh_db p4_nc3
psql_c p4_nc3 "alter table public.project_documents disable trigger project_documents_supersession_guard" >/dev/null
psql_c p4_nc3 "alter table public.project_documents disable trigger project_documents_supersession_deferred_check" >/dev/null
nc3rc=0
docker exec -i "${CONTAINER}" psql -U postgres -d p4_nc3 -v ON_ERROR_STOP=1 \
    -f - < "${TMP_DIR}/nc2.sql" > "${TMP_DIR}/nc3.out" 2>&1 || nc3rc=$?
if [ "${nc3rc}" -eq 0 ] && [ "$(cycle_count p4_nc3)" != "0" ]; then
    record PASS "NC3 both disabled" "the cycle committed; both guards are load-bearing"
else
    record INCONCLUSIVE "NC3 both disabled" \
        "expected a committed cycle; got rc=${nc3rc} cycles=$(cycle_count p4_nc3)"
fi

echo
echo "negative controls: ${PASSES} passed, ${FAILS} failed, ${INCONS} inconclusive"
[ "${FAILS}" -eq 0 ] || exit 1
[ "${INCONS}" -eq 0 ] || exit 2
