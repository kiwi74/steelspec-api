do $$
declare
    n integer;
begin
    select count(*) into n from pg_tables
     where schemaname = 'public'
       and tablename in (
         'clarifications', 'clarification_decisions',
         'clarification_evidence', 'clarification_events',
         'clarification_reviews', 'clarification_share_links');
    if n <> 6 then raise exception 'FAIL tables: %', n; end if;

    if not exists (select 1 from pg_constraint
                   where conname = 'clarification_decisions_identity_authority_check') then
        raise exception 'FAIL identity/authority constraint missing';
    end if;
    if not exists (select 1 from pg_constraint
                   where conname = 'clarification_evidence_drawing_required') then
        raise exception 'FAIL evidence drawing requirement missing';
    end if;
    if not exists (select 1 from pg_indexes
                   where schemaname = 'public'
                     and indexname = 'clarification_decisions_one_answer_per_clarification') then
        raise exception 'FAIL single-answer index missing';
    end if;

    for n in select count(*) from pg_proc p join pg_namespace s on s.oid = p.pronamespace
             where s.nspname = 'public'
               and p.proname in (
                 'send_clarification', 'record_clarification_response',
                 'record_clarification_review', 'close_clarification',
                 'revoke_clarification_link', 'clarification_decisions_validate',
                 'clarification_reviews_validate', 'clarification_share_links_validate',
                 'clarification_evidence_validate',
                 'clarifications_current_pointers_validate')
    loop
        if n <> 10 then raise exception 'FAIL function inventory: %', n; end if;
    end loop;

    if (select count(*) from pg_trigger t join pg_class c on c.oid = t.tgrelid
        where not t.tgisinternal and c.relname in (
          'clarification_decisions', 'clarification_evidence',
          'clarification_events', 'clarification_reviews',
          'clarification_share_links', 'clarifications')) < 10 then
        raise exception 'FAIL trigger inventory';
    end if;

    select count(*) into n from pg_class
     where relname in (
       'clarifications', 'clarification_decisions',
       'clarification_evidence', 'clarification_events',
       'clarification_reviews', 'clarification_share_links')
       and relrowsecurity;
    if n <> 6 then raise exception 'FAIL RLS enablement: %', n; end if;

    if not has_table_privilege('service_role', 'public.clarifications', 'SELECT')
       or not has_table_privilege('service_role', 'public.clarifications', 'INSERT')
       or not has_table_privilege('service_role', 'public.clarifications', 'UPDATE') then
        raise exception 'FAIL service_role clarifications privileges';
    end if;
    if not has_table_privilege('service_role', 'public.clarification_decisions', 'SELECT')
       or not has_table_privilege('service_role', 'public.clarification_decisions', 'INSERT')
       or has_table_privilege('service_role', 'public.clarification_decisions', 'UPDATE')
       or has_table_privilege('service_role', 'public.clarification_decisions', 'DELETE') then
        raise exception 'FAIL service_role decision privileges';
    end if;
    if has_table_privilege('anon', 'public.clarifications', 'SELECT')
       or has_table_privilege('authenticated', 'public.clarifications', 'SELECT') then
        raise exception 'FAIL anon/authenticated table privilege';
    end if;

    if not has_function_privilege(
        'service_role',
        'public.record_clarification_response(jsonb,uuid,timestamptz,text,text,jsonb)',
        'EXECUTE') then
        raise exception 'FAIL service_role cannot execute the response RPC';
    end if;
    if has_function_privilege(
        'anon',
        'public.record_clarification_response(jsonb,uuid,timestamptz,text,text,jsonb)',
        'EXECUTE') then
        raise exception 'FAIL anon can execute the response RPC';
    end if;

    if not exists (select 1 from information_schema.columns
                   where table_schema='public' and table_name='clarification_evidence'
                     and column_name='id') then
        raise exception 'FAIL evidence id column missing';
    end if;
    if exists (select 1 from information_schema.columns
               where table_schema='public' and table_name='clarification_evidence'
                 and column_name='evidence_id') then
        raise exception 'FAIL unexpected evidence_id column';
    end if;

    raise notice 'M101 CATALOG VERIFY PASS';
end;
$$;
