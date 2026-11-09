-- ======================================================================================
-- P4 harness — VERIFY WHAT WAS INSTALLED.
--
-- Every check is a DO block that RAISES, so `psql -v ON_ERROR_STOP=1` exits non-zero on any
-- violation. A printed "expected" line would let an operator skim a broken install as good.
--
-- This verifies the DISPOSABLE database only. It establishes nothing about deployed Supabase.
-- ======================================================================================

\set ON_ERROR_STOP on

do $$
begin
    if coalesce(current_setting('steelspec_p4.disposable', true), '') <> 'yes' then
        raise exception
            'REFUSED_NOT_A_DISPOSABLE_TARGET: run this against the P4 disposable container '
            'with the session guard set'
            using errcode = 'P0001';
    end if;
end;
$$;

-- --------------------------------------------------------------------------------------
-- 1. The unique key: type u, exactly (project_id, id), validated.
-- --------------------------------------------------------------------------------------
do $$
declare
    v_oid     oid;
    v_type    text;
    v_columns text[];
begin
    select c.oid, c.contype::text
      into v_oid, v_type
      from pg_constraint c
     where c.conrelid = 'public.project_documents'::regclass
       and c.conname  = 'project_documents_project_id_id_key';

    if v_oid is null then
        raise exception 'VERIFY_FAILED_UNIQUE_KEY_ABSENT' using errcode = 'P0001';
    end if;
    if v_type <> 'u' then
        raise exception 'VERIFY_FAILED_UNIQUE_KEY_TYPE %', v_type using errcode = 'P0001';
    end if;

    select array_agg(a.attname::text order by k.ord)
      into v_columns
      from pg_constraint c
     cross join lateral unnest(c.conkey) with ordinality as k(attnum, ord)
      join pg_attribute a on a.attrelid = c.conrelid and a.attnum = k.attnum
     where c.oid = v_oid;

    if v_columns is distinct from array['project_id', 'id'] then
        raise exception 'VERIFY_FAILED_UNIQUE_KEY_COLUMNS %', v_columns using errcode = 'P0001';
    end if;
    if not (select convalidated from pg_constraint where oid = v_oid) then
        raise exception 'VERIFY_FAILED_UNIQUE_KEY_NOT_VALIDATED' using errcode = 'P0001';
    end if;
end;
$$;

-- --------------------------------------------------------------------------------------
-- 2. The composite FK: full definition, including MATCH SIMPLE and ON UPDATE NO ACTION.
-- --------------------------------------------------------------------------------------
do $$
declare
    v_oid         oid;
    v_type        text;
    v_columns     text[];
    v_ref_columns text[];
    v_ref_table   oid;
    v_on_delete   text;
    v_on_update   text;
    v_match       text;
    v_validated   boolean;
begin
    select c.oid, c.contype::text, c.confrelid, c.confdeltype::text,
           c.confupdtype::text, c.confmatchtype::text, c.convalidated
      into v_oid, v_type, v_ref_table, v_on_delete, v_on_update, v_match, v_validated
      from pg_constraint c
     where c.conrelid = 'public.project_documents'::regclass
       and c.conname  = 'project_documents_supersedes_same_project_fkey';

    if v_oid is null then
        raise exception 'VERIFY_FAILED_COMPOSITE_FK_ABSENT' using errcode = 'P0001';
    end if;
    if v_type <> 'f' then
        raise exception 'VERIFY_FAILED_COMPOSITE_FK_TYPE %', v_type using errcode = 'P0001';
    end if;
    if v_ref_table <> 'public.project_documents'::regclass::oid then
        raise exception 'VERIFY_FAILED_COMPOSITE_FK_REFERENCED_TABLE' using errcode = 'P0001';
    end if;

    select array_agg(a.attname::text order by k.ord)
      into v_columns
      from pg_constraint c
     cross join lateral unnest(c.conkey) with ordinality as k(attnum, ord)
      join pg_attribute a on a.attrelid = c.conrelid and a.attnum = k.attnum
     where c.oid = v_oid;

    select array_agg(a.attname::text order by k.ord)
      into v_ref_columns
      from pg_constraint c
     cross join lateral unnest(c.confkey) with ordinality as k(attnum, ord)
      join pg_attribute a on a.attrelid = c.confrelid and a.attnum = k.attnum
     where c.oid = v_oid;

    if v_columns is distinct from array['project_id', 'supersedes_document_id'] then
        raise exception 'VERIFY_FAILED_COMPOSITE_FK_COLUMNS %', v_columns using errcode = 'P0001';
    end if;
    if v_ref_columns is distinct from array['project_id', 'id'] then
        raise exception 'VERIFY_FAILED_COMPOSITE_FK_REFERENCED_COLUMNS %', v_ref_columns
            using errcode = 'P0001';
    end if;
    if v_on_delete <> 'r' then
        raise exception 'VERIFY_FAILED_COMPOSITE_FK_ON_DELETE %', v_on_delete using errcode = 'P0001';
    end if;
    if v_on_update <> 'a' then
        raise exception 'VERIFY_FAILED_COMPOSITE_FK_ON_UPDATE %', v_on_update using errcode = 'P0001';
    end if;
    if v_match <> 's' then
        raise exception 'VERIFY_FAILED_COMPOSITE_FK_MATCH %', v_match using errcode = 'P0001';
    end if;
    if not v_validated then
        raise exception 'VERIFY_FAILED_COMPOSITE_FK_NOT_VALIDATED' using errcode = 'P0001';
    end if;
end;
$$;

-- --------------------------------------------------------------------------------------
-- 3. The original single-column FK and the self-CHECK are untouched.
-- --------------------------------------------------------------------------------------
do $$
declare
    v_def text;
begin
    select pg_get_constraintdef(c.oid)
      into v_def
      from pg_constraint c
     where c.conrelid = 'public.project_documents'::regclass
       and c.conname  = 'project_documents_supersedes_document_id_fkey';

    if v_def is null then
        raise exception 'VERIFY_FAILED_ORIGINAL_FK_ABSENT' using errcode = 'P0001';
    end if;
    if v_def not like 'FOREIGN KEY (supersedes_document_id) REFERENCES project_documents(id) ON DELETE RESTRICT%' then
        raise exception 'VERIFY_FAILED_ORIGINAL_FK_CHANGED: %', v_def using errcode = 'P0001';
    end if;

    select pg_get_constraintdef(c.oid)
      into v_def
      from pg_constraint c
     where c.conrelid = 'public.project_documents'::regclass
       and c.conname  = 'project_documents_supersedes_self_check';

    if v_def is null then
        raise exception 'VERIFY_FAILED_SELF_CHECK_ABSENT' using errcode = 'P0001';
    end if;
end;
$$;

-- --------------------------------------------------------------------------------------
-- 4. The marker selected-drawing trigger is untouched.
-- --------------------------------------------------------------------------------------
do $$
declare
    v_def text;
begin
    select pg_get_triggerdef(t.oid)
      into v_def
      from pg_trigger t
     where t.tgrelid = 'public.project_documents'::regclass
       and t.tgname  = 'project_document_selected_lineage_guard';

    if v_def is null then
        raise exception 'VERIFY_FAILED_SELECTED_DRAWING_TRIGGER_ABSENT' using errcode = 'P0001';
    end if;
    if v_def not like '%BEFORE INSERT OR UPDATE OF selected_drawing_id%' then
        raise exception 'VERIFY_FAILED_SELECTED_DRAWING_TRIGGER_CHANGED: %', v_def
            using errcode = 'P0001';
    end if;
end;
$$;

-- --------------------------------------------------------------------------------------
-- 5. The three functions: volatile, pinned search_path, not SECURITY DEFINER, and no
--    EXECUTE for PUBLIC, anon or authenticated.
-- --------------------------------------------------------------------------------------
do $$
declare
    v_name   text;
    v_oid    oid;
    v_def    text;
    v_config text[];
    v_vol    text;
    v_secdef boolean;
    v_acl    aclitem[];
begin
    foreach v_name in array array[
        'project_documents_supersession_assert_acyclic',
        'project_documents_supersession_guard',
        'project_documents_supersession_deferred_check'
    ] loop
        select p.oid, pg_get_functiondef(p.oid), p.proconfig,
               p.provolatile::text, p.prosecdef, p.proacl
          into v_oid, v_def, v_config, v_vol, v_secdef, v_acl
          from pg_proc p join pg_namespace n on n.oid = p.pronamespace
         where n.nspname = 'public' and p.proname = v_name;

        if v_oid is null then
            raise exception 'VERIFY_FAILED_FUNCTION_ABSENT %', v_name using errcode = 'P0001';
        end if;
        if v_vol <> 'v' then
            raise exception 'VERIFY_FAILED_FUNCTION_NOT_VOLATILE % = %', v_name, v_vol
                using errcode = 'P0001';
        end if;
        if v_config is null or not ('search_path=pg_catalog, pg_temp' = any (v_config)) then
            raise exception 'VERIFY_FAILED_FUNCTION_SEARCH_PATH % = %', v_name, v_config
                using errcode = 'P0001';
        end if;
        if v_secdef then
            raise exception 'VERIFY_FAILED_FUNCTION_IS_DEFINER %', v_name using errcode = 'P0001';
        end if;
        if v_acl is null then
            raise exception 'VERIFY_FAILED_FUNCTION_DEFAULT_ACL %', v_name using errcode = 'P0001';
        end if;
        if exists (
            select 1 from aclexplode(v_acl) a
             where a.grantee = 0 and a.privilege_type = 'EXECUTE'
        ) then
            raise exception 'VERIFY_FAILED_FUNCTION_PUBLIC_EXECUTE %', v_name using errcode = 'P0001';
        end if;
        if has_function_privilege('anon', v_oid, 'EXECUTE')
           or has_function_privilege('authenticated', v_oid, 'EXECUTE') then
            raise exception 'VERIFY_FAILED_FUNCTION_BROWSER_EXECUTE %', v_name using errcode = 'P0001';
        end if;
    end loop;
end;
$$;

-- --------------------------------------------------------------------------------------
-- 6. The two triggers, including the constraint trigger's deferral flags.
-- --------------------------------------------------------------------------------------
do $$
declare
    v_def        text;
    v_deferrable boolean;
    v_deferred   boolean;
begin
    select pg_get_triggerdef(t.oid)
      into v_def
      from pg_trigger t
     where t.tgrelid = 'public.project_documents'::regclass
       and t.tgname  = 'project_documents_supersession_guard';

    if v_def is null then
        raise exception 'VERIFY_FAILED_GUARD_TRIGGER_ABSENT' using errcode = 'P0001';
    end if;
    if v_def not like '%BEFORE INSERT OR UPDATE OF supersedes_document_id%' then
        raise exception 'VERIFY_FAILED_GUARD_TRIGGER_SHAPE: %', v_def using errcode = 'P0001';
    end if;

    select pg_get_triggerdef(t.oid), t.tgdeferrable, t.tginitdeferred
      into v_def, v_deferrable, v_deferred
      from pg_trigger t
     where t.tgrelid = 'public.project_documents'::regclass
       and t.tgname  = 'project_documents_supersession_deferred_check';

    if v_def is null then
        raise exception 'VERIFY_FAILED_DEFERRED_TRIGGER_ABSENT' using errcode = 'P0001';
    end if;
    if v_def not like '%CONSTRAINT TRIGGER%' then
        raise exception 'VERIFY_FAILED_DEFERRED_TRIGGER_NOT_CONSTRAINT: %', v_def
            using errcode = 'P0001';
    end if;
    if v_def not like '%AFTER INSERT OR UPDATE OF supersedes_document_id%' then
        raise exception 'VERIFY_FAILED_DEFERRED_TRIGGER_SHAPE: %', v_def using errcode = 'P0001';
    end if;
    if not v_deferrable or not v_deferred then
        raise exception 'VERIFY_FAILED_DEFERRED_TRIGGER_FLAGS deferrable=% deferred=%',
            v_deferrable, v_deferred using errcode = 'P0001';
    end if;
end;
$$;

-- --------------------------------------------------------------------------------------
-- 7. Exactly the expected number of P4 functions and triggers; no duplicates from a
--    partial or repeated application.
-- --------------------------------------------------------------------------------------
do $$
declare
    v_functions integer;
    v_triggers  integer;
begin
    select count(*) into v_functions
      from pg_proc p join pg_namespace n on n.oid = p.pronamespace
     where n.nspname = 'public'
       and p.proname like 'project_documents_supersession_%';

    select count(*) into v_triggers
      from pg_trigger t
     where t.tgrelid = 'public.project_documents'::regclass
       and not t.tgisinternal
       and t.tgname like 'project_documents_supersession_%';

    if v_functions <> 3 then
        raise exception 'VERIFY_FAILED_FUNCTION_COUNT %', v_functions using errcode = 'P0001';
    end if;
    if v_triggers <> 2 then
        raise exception 'VERIFY_FAILED_TRIGGER_COUNT %', v_triggers using errcode = 'P0001';
    end if;
end;
$$;

\echo 'verify: PASS'
