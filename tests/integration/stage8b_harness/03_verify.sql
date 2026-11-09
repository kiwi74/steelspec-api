-- ======================================================================================
-- Stage 8B harness — VERIFY WHAT WAS INSTALLED.
--
-- These are STATIC and SCHEMA checks, not concurrency proof. They answer the questions the
-- audit raised and could not answer offline: is the installed function the one in the file,
-- does it run as a definer with the pinned path, who may execute it, and can `service_role`
-- reach the table directly.
--
-- Every row below carries an `expected` column so the operator can read PASS/FAIL off the
-- result without knowing what the values ought to be.
-- ======================================================================================

\set ON_ERROR_STOP on

-- --------------------------------------------------------------------------------------
-- 0. THE DISPOSABLE GUARD. This file is a READ, and it still refuses. Role creation is
--    CLUSTER-wide — it is not scoped to this database and is not undone by dropping it — so a
--    casual `psql < 01_schema.sql` against the wrong target is not a harmless mistake.
--
--    The guard refuses unless the session carries the variable the harness sets. It is set in
--    the SAME psql invocation as this file (`-c "set ..." -f -`), so it is one session and
--    cannot be inherited from a shell environment by accident.
--
--    ITS LIMITATION, STATED: a session variable is not authorisation. Anyone who knows the
--    name can set it. It converts CASUAL execution into DELIBERATE execution, which is what
--    it is for; it is not a security boundary, and the real one is the disposable container.
-- --------------------------------------------------------------------------------------
do $$
begin
    if coalesce(current_setting('steelspec_8b.disposable', true), '') <> 'yes' then
        raise exception
            'REFUSED_NOT_A_DISPOSABLE_TARGET: this file creates cluster-wide roles and a '
            'schema, and it reads only the Stage 8B disposable container. Set the '
            'guard in the same session:  psql -c "set steelspec_8b.disposable = ''yes''" -f -'
            using errcode = 'P0001';
    end if;
end;
$$;


\echo '=== 1. the installed function: definer, owner, pinned search_path ==='
select p.oid::regprocedure                              as signature,
       p.prosecdef                                      as is_security_definer,
       pg_get_userbyid(p.proowner)                      as owner,
       p.proconfig                                      as settings,
       (p.proconfig::text like '%search_path=pg_catalog, pg_temp%') as path_is_the_safe_pin
  from pg_proc p join pg_namespace n on n.oid = p.pronamespace
 where n.nspname = 'public'
   and p.proname = 'record_review_instance_coexistence_decision';
\echo 'expected: is_security_definer t | settings {search_path=pg_catalog, pg_temp} | path_is_the_safe_pin t'
\echo 'FAIL if path_is_the_safe_pin is f: that is the defect the audit required fixing.'

\echo ''
\echo '=== 2. the installed body is the file''s body (not a transcription) ==='
select pg_get_functiondef(p.oid) as installed_definition
  from pg_proc p join pg_namespace n on n.oid = p.pronamespace
 where n.nspname = 'public'
   and p.proname = 'record_review_instance_coexistence_decision';
\echo 'Compare by eye against the migration. The preflight asserted the file digest; this is'
\echo 'the database''s own answer about what it holds.'

\echo ''
\echo '=== 3. the advisory lock is the FIRST act of the body ==='
select (pg_get_functiondef(p.oid) like '%pg_advisory_xact_lock%')            as holds_a_lock,
       (length(pg_get_functiondef(p.oid))
        - length(replace(pg_get_functiondef(p.oid), 'pg_advisory_xact_lock', '')))
        / length('pg_advisory_xact_lock')                                   as lock_occurrences,
       (strpos(pg_get_functiondef(p.oid), 'pg_advisory_xact_lock')
        < strpos(pg_get_functiondef(p.oid), 'select d.id, d.decision_kind')) as lock_precedes_head_read
  from pg_proc p join pg_namespace n on n.oid = p.pronamespace
 where n.nspname = 'public'
   and p.proname = 'record_review_instance_coexistence_decision';
\echo 'expected: holds_a_lock t | lock_occurrences 1 | lock_precedes_head_read t'
\echo 'A lock taken AFTER the head read does not cover the read.'

\echo ''
\echo '=== 4. function ACL: service_role executes, the browser roles do not ==='
select p.oid::regprocedure as signature, p.proacl
  from pg_proc p join pg_namespace n on n.oid = p.pronamespace
 where n.nspname = 'public'
   and p.proname = 'record_review_instance_coexistence_decision';
\echo 'expected: service_role=X present; no =X for anon, authenticated or PUBLIC.'
\echo 'A NULL proacl would mean the DEFAULT grant — PUBLIC execute — which is the hole the'
\echo 'migration''s revoke exists to close.'

\echo ''
\echo '=== 5. table ACL: service_role may SELECT and NOT INSERT ==='
select grantee, privilege_type
  from information_schema.role_table_grants
 where table_schema = 'public' and table_name = 'review_instance_coexistence_decisions'
 order by grantee, privilege_type;
\echo 'expected: service_role with SELECT only. INSERT present = FAIL: the function is then'
\echo 'not the only write path, and the advisory lock becomes avoidable.'

\echo ''
\echo '=== 6. RLS enabled, and no policy admits a browser role ==='
select c.relname, c.relrowsecurity as rls_enabled, c.relforcerowsecurity as rls_forced,
       (select count(*) from pg_policy pol where pol.polrelid = c.oid) as policies
  from pg_class c join pg_namespace n on n.oid = c.relnamespace
 where n.nspname = 'public' and c.relname = 'review_instance_coexistence_decisions';
\echo 'expected: rls_enabled t | policies 0 (RLS with zero policies, the house shape)'
\echo 'rls_forced is deliberately f: the OWNER must be able to insert, which is why the'
\echo 'definer function works — and why the owner can bypass the lock, as the file states.'

\echo ''
\echo '=== 7. triggers ==='
select t.tgname, pg_get_triggerdef(t.oid)
  from pg_trigger t join pg_class c on c.oid = t.tgrelid
  join pg_namespace n on n.oid = c.relnamespace
 where n.nspname = 'public' and c.relname = 'review_instance_coexistence_decisions'
   and not t.tgisinternal
 order by t.tgname;
\echo 'expected: review_instance_coexistence_append_only (before update or delete)'
\echo '          review_instance_coexistence_document_guard (before insert)'

\echo ''
\echo '=== 8. foreign keys — the instance side is composite, on (id, project_id) ==='
select con.conname, pg_get_constraintdef(con.oid) as definition
  from pg_constraint con join pg_class c on c.oid = con.conrelid
  join pg_namespace n on n.oid = c.relnamespace
 where n.nspname = 'public' and c.relname = 'review_instance_coexistence_decisions'
   and con.contype = 'f';
\echo 'expected: (legacy_instance_id, project_id) REFERENCES connection_review_instances(id, project_id)'
\echo 'A single-column FK would leave a cross-project link storable, which is the invariant'
\echo 'this constraint exists to make impossible rather than merely refused by code.'

\echo ''
\echo '=== 9. the table starts empty, as the real project''s does ==='
select count(*) as decisions_at_start from public.review_instance_coexistence_decisions;
\echo 'expected: 0'


-- ======================================================================================
-- 10. FAIL-CLOSED ASSERTIONS, AND BEHAVIOURAL PRIVILEGE TESTS.
--
-- Every check above PRINTS. Nothing above FAILS. A printed "expected" line is not an
-- assertion: an operator skimming output reads a broken install as a good one. Everything
-- below is a `do $$` block that RAISES on a violated invariant, so that with
-- `-v ON_ERROR_STOP=1` psql exits NON-ZERO and the calling shell sees it.
--
-- SYNTHETIC vs DEPLOYED, stated once here. These assert facts about the DISPOSABLE CONTAINER:
-- that the installed body is the file's, that the definer flag and the pinned path are as
-- written, that the ACLs are what the migration's grants produce. They establish NOTHING
-- about deployed Supabase — not its roles, not its default privileges, not whether its
-- `service_role` carries BYPASSRLS. Those remain live checks the operator owes.
-- ======================================================================================
\echo ''
\echo '=== 10. fail-closed assertions (a violation exits non-zero) ==='

do $$
declare
    v_oid       oid;
    v_def       text;
    v_acl       aclitem[];
    v_search    text[];
    v_owner     name;
begin
    select p.oid, pg_get_functiondef(p.oid), p.proacl, p.proconfig, pg_get_userbyid(p.proowner)
      into v_oid, v_def, v_acl, v_search, v_owner
      from pg_proc p join pg_namespace n on n.oid = p.pronamespace
     where n.nspname = 'public'
       and p.proname = 'record_review_instance_coexistence_decision';

    if v_oid is null then
        raise exception 'VERIFY_FAILED_FUNCTION_ABSENT' using errcode = 'P0001';
    end if;

    -- DEFINER
    if not (select prosecdef from pg_proc where oid = v_oid) then
        raise exception 'VERIFY_FAILED_NOT_SECURITY_DEFINER' using errcode = 'P0001';
    end if;

    -- SEARCH PATH: exactly the safe pin. `public` in it, or an absent pin, is a failure.
    if v_search is null
       or not ('search_path=pg_catalog, pg_temp' = any (v_search)) then
        raise exception 'VERIFY_FAILED_SEARCH_PATH_IS_%_EXPECTED_pg_catalog_pg_temp',
            coalesce(v_search::text, 'ABSENT') using errcode = 'P0001';
    end if;
    if v_search::text like '%public%' then
        raise exception 'VERIFY_FAILED_SEARCH_PATH_NAMES_public' using errcode = 'P0001';
    end if;

    -- THE LOCK: present once, and BEFORE the head read it must cover.
    if (length(v_def) - length(replace(v_def, 'pg_advisory_xact_lock', '')))
       / length('pg_advisory_xact_lock') <> 1 then
        raise exception 'VERIFY_FAILED_LOCK_COUNT_NOT_ONE' using errcode = 'P0001';
    end if;
    if strpos(v_def, 'pg_advisory_xact_lock') >= strpos(v_def, 'select d.id, d.decision_kind') then
        raise exception 'VERIFY_FAILED_LOCK_AFTER_HEAD_READ' using errcode = 'P0001';
    end if;

    -- ACL: service_role executes; no browser role and no PUBLIC does.
    if v_acl is null then
        raise exception 'VERIFY_FAILED_FUNCTION_ACL_IS_DEFAULT' using errcode = 'P0001';
    end if;
    if not exists (select 1 from unnest(v_acl) a
                    where a::text like 'service_role=%' and a::text like '%X%') then
        raise exception 'VERIFY_FAILED_SERVICE_ROLE_CANNOT_EXECUTE' using errcode = 'P0001';
    end if;
    if exists (select 1 from unnest(v_acl) a
                where (a::text like 'anon=%' or a::text like 'authenticated=%'
                       or a::text like '=%') and a::text like '%X%') then
        raise exception 'VERIFY_FAILED_BROWSER_ROLE_OR_PUBLIC_CAN_EXECUTE' using errcode = 'P0001';
    end if;

    raise notice 'VERIFY OK: definer, pinned path, one lock before the read, ACLs (owner %)', v_owner;
end;
$$;

do $$
declare
    v_role text;
begin
    -- service_role may SELECT and may NOT INSERT: the function must be the only write path.
    if not has_table_privilege('service_role',
           'public.review_instance_coexistence_decisions', 'SELECT') then
        raise exception 'VERIFY_FAILED_SERVICE_ROLE_CANNOT_SELECT' using errcode = 'P0001';
    end if;
    if has_table_privilege('service_role',
           'public.review_instance_coexistence_decisions', 'INSERT') then
        raise exception 'VERIFY_FAILED_SERVICE_ROLE_HAS_DIRECT_INSERT' using errcode = 'P0001';
    end if;
    for v_role in select unnest(array['anon','authenticated']) loop
        if has_table_privilege(v_role,
               'public.review_instance_coexistence_decisions', 'SELECT') then
            raise exception 'VERIFY_FAILED_%_CAN_SELECT', v_role using errcode = 'P0001';
        end if;
    end loop;

    -- RLS on, zero policies, NOT forced: the owner must insert, and that is exactly why the
    -- owner can bypass the lock — a limitation the migration documents.
    if not (select relrowsecurity from pg_class
             where oid = 'public.review_instance_coexistence_decisions'::regclass) then
        raise exception 'VERIFY_FAILED_RLS_DISABLED' using errcode = 'P0001';
    end if;
    if (select count(*) from pg_policy
         where polrelid = 'public.review_instance_coexistence_decisions'::regclass) <> 0 then
        raise exception 'VERIFY_FAILED_POLICIES_PRESENT' using errcode = 'P0001';
    end if;
    if (select relforcerowsecurity from pg_class
         where oid = 'public.review_instance_coexistence_decisions'::regclass) then
        raise exception 'VERIFY_FAILED_RLS_IS_FORCED' using errcode = 'P0001';
    end if;

    -- the two triggers, by name and timing
    if not exists (select 1 from pg_trigger where tgrelid =
            'public.review_instance_coexistence_decisions'::regclass
        and tgname = 'review_instance_coexistence_append_only' and not tgisinternal) then
        raise exception 'VERIFY_FAILED_APPEND_ONLY_TRIGGER_ABSENT' using errcode = 'P0001';
    end if;
    if not exists (select 1 from pg_trigger where tgrelid =
            'public.review_instance_coexistence_decisions'::regclass
        and tgname = 'review_instance_coexistence_document_guard' and not tgisinternal) then
        raise exception 'VERIFY_FAILED_DOCUMENT_GUARD_ABSENT' using errcode = 'P0001';
    end if;

    -- the composite foreign key, on the pair and not on the instance alone
    if not exists (
        select 1 from pg_constraint
         where conrelid = 'public.review_instance_coexistence_decisions'::regclass
           and contype = 'f'
           and pg_get_constraintdef(oid) like '%(legacy_instance_id, project_id)%'
           and pg_get_constraintdef(oid) like '%connection_review_instances(id, project_id)%') then
        raise exception 'VERIFY_FAILED_COMPOSITE_FK_ABSENT_OR_NOT_COMPOSITE'
            using errcode = 'P0001';
    end if;

    -- THE SYNTHETIC ENVIRONMENT'S OWN ATTRIBUTE: the harness creates service_role with
    -- BYPASSRLS because Supabase's carries it. Asserting it here proves the FIXTURE, not the
    -- deployment.
    if not (select rolbypassrls from pg_roles where rolname = 'service_role') then
        raise exception 'VERIFY_FAILED_SYNTHETIC_SERVICE_ROLE_LACKS_BYPASSRLS'
            using errcode = 'P0001';
    end if;

    raise notice 'VERIFY OK: ACLs, RLS with zero policies, both triggers, composite FK, BYPASSRLS';
end;
$$;

-- --------------------------------------------------------------------------------------
-- 11. BEHAVIOURAL PRIVILEGE TESTS. These EXERCISE the refusals instead of reading the
--     catalogue: a privilege asserted only by reading an ACL is a claim about a table, not
--     about what happens when someone tries.
--
--     Each runs inside a subtransaction that is ROLLED BACK, so nothing is recorded. Each
--     distinguishes the EXPECTED refusal from every other failure: a connection error, a
--     fixture error or a syntax error must NOT be read as the refusal being tested, which is
--     why the handler names the SQLSTATE it expects and re-raises anything else.
--
--     THESE HAVE NOT BEEN RUN. They are unexecuted until the disposable environment is
--     authorised.
-- --------------------------------------------------------------------------------------
\echo ''
\echo '=== 11. behavioural privilege tests (each rolled back; unexecuted until authorised) ==='


do $$
declare
    v_id      uuid;
    v_outcome text;      -- 'REFUSED' | 'ADMITTED' | 'ERROR'  — the OPERATION's outcome
    v_detail  text;
begin
    -- ==================================================================================
    -- EVERY WRITE IS INSIDE THIS SUBTRANSACTION, AND THE SENTINEL AT ITS END ROLLS IT ALL
    -- BACK — the probe row included.
    --
    -- THE DEFECT THIS REPLACES. The probe row used to be recorded in the OUTER block, before
    -- the nested block opened, so the subtransaction's rollback could not reach it: the row
    -- committed while the comment claimed the table was untouched. A subtransaction undoes
    -- what happened INSIDE it, and nothing else.
    -- ==================================================================================
    begin
        v_id := (public.record_review_instance_coexistence_decision(
            '00000000-0000-4000-8000-000000000001',
            '00000000-0000-4000-8000-0000000000e1',
            '00000000-0000-4000-8000-0000000000d1',
            'RESOLVED_SEPARATE', 'append-only probe', 'reviewer-probe') ->> 'id')::uuid;

        -- The probe row must exist, or every probe below is vacuous.
        if v_id is null then
            raise exception 'VERIFY_FAILED_PROBE_ROW_NOT_RECORDED' using errcode = 'P0001';
        end if;

        -- ==============================================================================
        -- (a) A DIRECT INSERT as service_role must be REJECTED for lack of privilege.
        --
        -- OUTCOME IS A FLAG, NOT AN EXCEPTION. The forbidden operation's result is recorded
        -- in `v_outcome` and classified AFTER the handler has closed. Raising the "it was
        -- admitted" failure inside the guarded block would put it inside the very handler
        -- that classifies unexpected errors, and it would be reported as an unexpected
        -- refusal reason — the opposite of what happened.
        -- ==============================================================================
        v_outcome := 'ERROR'; v_detail := '';
        begin
            execute 'set local role service_role';
            insert into public.review_instance_coexistence_decisions
                (project_id, legacy_instance_id, document_id, decision_kind, rationale, reviewer)
            values ('00000000-0000-4000-8000-000000000001',
                    '00000000-0000-4000-8000-0000000000e1',
                    '00000000-0000-4000-8000-0000000000d1',
                    'RESOLVED_SEPARATE', 'behavioural probe', 'reviewer-probe');
            execute 'reset role';
            v_outcome := 'ADMITTED';
        exception
            when insufficient_privilege then
                execute 'reset role';
                v_outcome := 'REFUSED'; v_detail := sqlerrm;
            when others then
                execute 'reset role';
                v_outcome := 'ERROR';   v_detail := sqlerrm;
        end;

        if v_outcome = 'ADMITTED' then
            raise exception
                'VERIFY_FAILED_SERVICE_ROLE_INSERTED_DIRECTLY: service_role inserted into the '
                'decision table without the function, so the function is not the only write '
                'path and the advisory lock is avoidable'
                using errcode = 'P0001';
        elsif v_outcome = 'ERROR' then
            raise exception
                'VERIFY_FAILED_INSERT_RAISED_AN_UNEXPECTED_ERROR: the direct INSERT failed for '
                'a reason that is not a privilege refusal (%), so this probe established '
                'nothing', v_detail
                using errcode = 'P0001';
        end if;
        raise notice 'VERIFY OK: direct INSERT as service_role refused (insufficient_privilege)';

        -- ==============================================================================
        -- (b) UPDATE against the append-only history must be REFUSED BY THE TRIGGER's own
        --     code — not by a privilege error, which would mean the trigger was never
        --     exercised.
        -- ==============================================================================
        v_outcome := 'ERROR'; v_detail := '';
        begin
            update public.review_instance_coexistence_decisions
               set rationale = 'rewritten' where id = v_id;
            v_outcome := 'ADMITTED';
        exception
            when others then
                v_outcome := 'REFUSED'; v_detail := sqlerrm;
        end;

        if v_outcome = 'ADMITTED' then
            raise exception
                'VERIFY_FAILED_UPDATE_WAS_ADMITTED: the append-only history accepted an UPDATE, '
                'so a recorded decision can be rewritten'
                using errcode = 'P0001';
        end if;
        if v_detail not like 'COEXISTENCE_REFUSED_APPEND_ONLY%' then
            raise exception
                'VERIFY_FAILED_UPDATE_REFUSED_FOR_AN_UNEXPECTED_REASON: the UPDATE was refused, '
                'but by % rather than by the append-only trigger', v_detail
                using errcode = 'P0001';
        end if;
        raise notice 'VERIFY OK: UPDATE refused by COEXISTENCE_REFUSED_APPEND_ONLY';

        -- ==============================================================================
        -- (c) DELETE, likewise.
        -- ==============================================================================
        v_outcome := 'ERROR'; v_detail := '';
        begin
            delete from public.review_instance_coexistence_decisions where id = v_id;
            v_outcome := 'ADMITTED';
        exception
            when others then
                v_outcome := 'REFUSED'; v_detail := sqlerrm;
        end;

        if v_outcome = 'ADMITTED' then
            raise exception
                'VERIFY_FAILED_DELETE_WAS_ADMITTED: the append-only history accepted a DELETE, '
                'so a recorded decision can be removed'
                using errcode = 'P0001';
        end if;
        if v_detail not like 'COEXISTENCE_REFUSED_APPEND_ONLY%' then
            raise exception
                'VERIFY_FAILED_DELETE_REFUSED_FOR_AN_UNEXPECTED_REASON: the DELETE was refused, '
                'but by % rather than by the append-only trigger', v_detail
                using errcode = 'P0001';
        end if;
        raise notice 'VERIFY OK: DELETE refused by COEXISTENCE_REFUSED_APPEND_ONLY';

        -- ==============================================================================
        -- (d) A SECOND INITIAL decision for the same pair, refused by the RPC's own code.
        -- ==============================================================================
        v_outcome := 'ERROR'; v_detail := '';
        begin
            perform public.record_review_instance_coexistence_decision(
                '00000000-0000-4000-8000-000000000001',
                '00000000-0000-4000-8000-0000000000e1',
                '00000000-0000-4000-8000-0000000000d1',
                'RESOLVED_SAME', 'duplicate probe', 'reviewer-probe');
            v_outcome := 'ADMITTED';
        exception
            when others then
                v_outcome := 'REFUSED'; v_detail := sqlerrm;
        end;

        if v_outcome = 'ADMITTED' then
            raise exception
                'VERIFY_FAILED_DUPLICATE_INITIAL_WAS_ADMITTED: a second initial decision for one '
                'pair was recorded, so a pair can hold two heads'
                using errcode = 'P0001';
        end if;
        if v_detail not like 'COEXISTENCE_REFUSED_DUPLICATE_INITIAL%' then
            raise exception
                'VERIFY_FAILED_DUPLICATE_REFUSED_FOR_AN_UNEXPECTED_REASON: refused by % rather '
                'than by COEXISTENCE_REFUSED_DUPLICATE_INITIAL', v_detail
                using errcode = 'P0001';
        end if;
        raise notice 'VERIFY OK: a second initial decision for one pair was refused';

        -- ==============================================================================
        -- (e) A supersession naming a row of ANOTHER pair must be refused.
        -- ==============================================================================
        v_outcome := 'ERROR'; v_detail := '';
        begin
            perform public.record_review_instance_coexistence_decision(
                '00000000-0000-4000-8000-000000000001',
                '00000000-0000-4000-8000-0000000000e1',
                '00000000-0000-4000-8000-0000000000d2',
                'RESOLVED_SAME', 'cross-pair probe', 'reviewer-probe', v_id);
            v_outcome := 'ADMITTED';
        exception
            when others then
                v_outcome := 'REFUSED'; v_detail := sqlerrm;
        end;

        if v_outcome = 'ADMITTED' then
            raise exception
                'VERIFY_FAILED_CROSS_PAIR_SUPERSESSION_WAS_ADMITTED: a decision for one document '
                'superseded a decision about another, so the supersession chain can cross pairs'
                using errcode = 'P0001';
        end if;
        if v_detail not like 'COEXISTENCE_REFUSED_NOT_CURRENT_HEAD%'
           and v_detail not like 'COEXISTENCE_REFUSED_NO_HEAD_TO_SUPERSEDE%' then
            raise exception
                'VERIFY_FAILED_CROSS_PAIR_REFUSED_FOR_AN_UNEXPECTED_REASON: refused by %', v_detail
                using errcode = 'P0001';
        end if;
        raise notice 'VERIFY OK: a supersession from another pair was refused';

        -- The sentinel: swallowed by this block's own handler, which rolls the WHOLE
        -- subtransaction back — every probe write above, and the probe row itself.
        raise exception 'STAGE8B_PROBES_COMPLETE' using errcode = 'P0001';
    exception
        when others then
            if sqlerrm <> 'STAGE8B_PROBES_COMPLETE' then
                raise;   -- a genuine verification failure: surface it, never swallow it
            end if;
    end;

    -- ==================================================================================
    -- THE RESIDUE ASSERTION. The audit asked for evidence rather than a comment claiming
    -- rollback happened: this counts the rows AFTER the subtransaction closed.
    -- ==================================================================================
    if (select count(*) from public.review_instance_coexistence_decisions) <> 0 then
        raise exception
            'VERIFY_FAILED_PROBE_RESIDUE: % decision row(s) survive the behavioural probes, so '
            'the subtransaction did not enclose every write and this file mutates the table it '
            'is only supposed to read',
            (select count(*) from public.review_instance_coexistence_decisions)
            using errcode = 'P0001';
    end if;
    raise notice 'VERIFY OK: the probes wrote inside one subtransaction and left no residue';
end;
$$;


\echo ''
\echo 'ALL ASSERTIONS PASSED — every invariant above was checked, not printed.'
\echo 'NOTE: these are DISPOSABLE-CONTAINER facts. Deployed Supabase remains unverified.'
