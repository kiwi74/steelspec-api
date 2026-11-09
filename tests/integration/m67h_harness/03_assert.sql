-- ======================================================================================
-- M67H disposable PostgreSQL — 03 ASSERTIONS.
--
-- Every check below RAISES on failure. There is no `\echo expected:` that an operator
-- must interpret. The whole file runs in ONE transaction ending in ROLLBACK, so the
-- review tables are empty again after it finishes and no fixture survives.
--
-- The behavioural half calls the REAL writer as `service_role` (SECURITY INVOKER), not
-- as the superuser, so privileges and RLS are exercised the way the application uses
-- them. Append-only trigger tests run as the owner because the privilege layer refuses
-- service_role first; both outcomes are asserted separately.
-- ======================================================================================
\set ON_ERROR_STOP on

begin;
set local search_path = public;

-- The writers and triggers read these upstream tables as the invoker.
grant select on public.projects, public.drawing_sets, public.drawings,
    public.analysis_runs, public.page_extraction_captures,
    public.pdf_annotation_occurrences, public.project_documents to service_role;

-- ======================================================================================
-- 1. CATALOG — the keys are the ones the migration claims.
-- ======================================================================================
do $$
declare
    v text;
begin
    select array_to_string(array_agg(a.attname order by k.ord), ',') into v
      from pg_index i
      cross join lateral unnest(i.indkey::smallint[]) with ordinality as k(attnum, ord)
      join pg_attribute a on a.attrelid = i.indrelid and a.attnum = k.attnum
     where i.indrelid = 'public.connection_review_snapshots'::regclass
       and i.indisprimary;
    if v is distinct from 'review_instance_id,review_revision' then
        raise exception 'ASSERT snapshot PK is %, expected (review_instance_id,review_revision)', v;
    end if;

    select array_to_string(array_agg(a.attname order by k.ord), ',') into v
      from pg_index i
      cross join lateral unnest(i.indkey::smallint[]) with ordinality as k(attnum, ord)
      join pg_attribute a on a.attrelid = i.indrelid and a.attnum = k.attnum
     where i.indrelid = 'public.connection_review_items'::regclass
       and i.indisprimary;
    if v is distinct from 'review_instance_id,review_revision,review_package_id' then
        raise exception 'ASSERT item PK is %, expected instance-qualified', v;
    end if;

    select array_to_string(array_agg(a.attname order by k.ord), ',') into v
      from pg_index i
      cross join lateral unnest(i.indkey::smallint[]) with ordinality as k(attnum, ord)
      join pg_attribute a on a.attrelid = i.indrelid and a.attnum = k.attnum
     where i.indrelid = 'public.connection_review_item_citations'::regclass
       and i.indisprimary;
    if v is distinct from
            'review_instance_id,review_revision,review_package_id,field_name,ordinal' then
        raise exception 'ASSERT citation PK is %, expected instance-qualified', v;
    end if;

    select array_to_string(array_agg(a.attname order by k.ord), ',') into v
      from pg_index i
      cross join lateral unnest(i.indkey::smallint[]) with ordinality as k(attnum, ord)
      join pg_attribute a on a.attrelid = i.indrelid and a.attnum = k.attnum
     where i.indrelid = 'public.welded_review_evidence'::regclass
       and i.indisprimary;
    if v is distinct from 'review_instance_id,review_revision,review_package_id' then
        raise exception 'ASSERT welded PK is %, expected instance-qualified', v;
    end if;
end;
$$;

do $$
declare
    v_count integer;
    v_def   text;
begin
    -- The three uniques child FKs reference.
    select count(*) into v_count from pg_constraint c
      join pg_namespace n on n.oid = c.connamespace
     where n.nspname = 'public' and c.contype = 'u'
       and c.conname in (
           'connection_review_snapshots_instance_project_revision_key',
           'connection_review_items_instance_project_revision_package_key',
           'connection_review_instances_id_project_key');
    if v_count <> 3 then
        raise exception 'ASSERT unique FK targets: % of 3 present', v_count;
    end if;

    -- Seven re-pointed/moved child FKs.
    select count(*) into v_count from pg_constraint c
      join pg_namespace n on n.oid = c.connamespace
     where n.nspname = 'public' and c.contype = 'f'
       and c.conname in (
           'connection_review_snapshots_instance_fkey',
           'connection_review_items_instance_fkey',
           'connection_review_items_snapshot_fkey',
           'connection_review_item_citations_item_fkey',
           'connection_review_item_citations_instance_fkey',
           'welded_review_evidence_item_fkey',
           'welded_review_evidence_snapshot_fkey');
    if v_count <> 7 then
        raise exception 'ASSERT re-pointed FKs: % of 7 present', v_count;
    end if;

    -- The welded table's instance FK survives (it was not re-created by M67H1).
    select count(*) into v_count from pg_constraint
     where conname = 'welded_review_evidence_instance_fkey';
    if v_count <> 1 then
        raise exception 'ASSERT welded instance FK missing';
    end if;

    -- Exact child/parent columns for the item->snapshot FK.
    select pg_get_constraintdef(c.oid) into v_def from pg_constraint c
     where c.conname = 'connection_review_items_snapshot_fkey';
    if v_def not like
        'FOREIGN KEY (review_instance_id, project_id, review_revision) REFERENCES %' then
        raise exception 'ASSERT item->snapshot FK definition is %', v_def;
    end if;

    -- NOT NULL on all four instance columns.
    select count(*) into v_count from information_schema.columns
     where table_schema = 'public' and column_name = 'review_instance_id'
       and table_name in ('connection_review_snapshots', 'connection_review_items',
                          'connection_review_item_citations', 'welded_review_evidence')
       and is_nullable = 'NO';
    if v_count <> 4 then
        raise exception 'ASSERT instance NOT NULL: % of 4', v_count;
    end if;

    -- Five append-only/ownership triggers, enabled, on the intended TABLE.
    select count(*) into v_count
      from (values
          ('connection_review_snapshots', 'connection_review_snapshots_append_only'),
          ('connection_review_items', 'connection_review_items_append_only'),
          ('connection_review_item_citations',
           'connection_review_item_citations_append_only'),
          ('connection_review_item_citations',
           'connection_review_item_citations_ownership'),
          ('welded_review_evidence', 'welded_review_evidence_append_only')
      ) as wanted(table_name, trigger_name)
     where exists (
         select 1
           from pg_trigger t
           join pg_class c on c.oid = t.tgrelid
           join pg_namespace n on n.oid = c.relnamespace
          where n.nspname = 'public'
            and c.relname = wanted.table_name
            and t.tgname = wanted.trigger_name
            and not t.tgisinternal
            and t.tgenabled = 'O'
     );
    if v_count <> 5 then
        raise exception 'ASSERT enabled append-only triggers on their tables: % of 5', v_count;
    end if;

    -- Trigger geometry: the BEFORE event mask and the function each one calls.
    select count(*) into v_count
      from (values
          ('connection_review_snapshots', 'connection_review_snapshots_append_only',
           27, 'public.connection_review_append_only()'),
          ('connection_review_items', 'connection_review_items_append_only',
           27, 'public.connection_review_append_only()'),
          ('connection_review_item_citations',
           'connection_review_item_citations_append_only',
           27, 'public.connection_review_citation_append_only()'),
          ('connection_review_item_citations',
           'connection_review_item_citations_ownership',
           7, 'public.connection_review_citation_ownership()'),
          ('welded_review_evidence', 'welded_review_evidence_append_only',
           27, 'public.connection_review_append_only()')
      ) as wanted(table_name, trigger_name, event_mask, function_name)
     where exists (
         select 1
           from pg_trigger t
           join pg_class c on c.oid = t.tgrelid
           join pg_namespace n on n.oid = c.relnamespace
          where n.nspname = 'public'
            and c.relname = wanted.table_name
            and t.tgname = wanted.trigger_name
            and t.tgtype = wanted.event_mask
            and t.tgfoid = wanted.function_name::regprocedure
     );
    if v_count <> 5 then
        raise exception 'ASSERT trigger geometry: % of 5 are correct', v_count;
    end if;

    -- RLS is enabled with ZERO policies.
    select count(*) into v_count from pg_policies where schemaname = 'public';
    if v_count <> 0 then
        raise exception 'ASSERT % RLS policy/policies exist', v_count;
    end if;

    -- The three durable CHECKs.
    select count(*) into v_count from pg_constraint c
      join pg_namespace n on n.oid = c.connamespace
     where n.nspname = 'public' and c.contype = 'c'
       and c.conname in (
           'connection_review_items_durable_artifact_pair_check',
           'connection_review_items_durable_artifact_sha256_check',
           'connection_review_items_durable_artifact_path_check');
    if v_count <> 3 then
        raise exception 'ASSERT durable CHECKs: % of 3', v_count;
    end if;

    -- Writer attributes are the ones M67H asserted.
    select count(*) into v_count from pg_proc p
     where p.oid = to_regprocedure(
               'public.record_connection_review_snapshot(uuid,integer,text,text,text,text,uuid)')
       and not p.prosecdef and p.provolatile = 'v' and p.proconfig is null
       and p.procost = 100;
    if v_count <> 1 then
        raise exception 'ASSERT base writer attributes changed';
    end if;
end;
$$;

do $$
declare
    v_count integer;
begin
    -- The durable columns are nullable text with no default.
    select count(*) into v_count
      from information_schema.columns
     where table_schema = 'public' and table_name = 'connection_review_items'
       and column_name in ('durable_artifact_path', 'durable_artifact_sha256')
       and data_type = 'text' and is_nullable = 'YES' and column_default is null;
    if v_count <> 2 then
        raise exception 'ASSERT durable column shape: % of 2 are nullable text with no default', v_count;
    end if;

    -- RLS is enabled on all four review tables.
    select count(*) into v_count
      from pg_class c
      join pg_namespace n on n.oid = c.relnamespace
     where n.nspname = 'public'
       and c.relname in ('connection_review_snapshots', 'connection_review_items',
                         'connection_review_item_citations', 'welded_review_evidence')
       and c.relrowsecurity;
    if v_count <> 4 then
        raise exception 'ASSERT RLS enabled on % of 4 review tables', v_count;
    end if;

    -- The 6-argument pre-instance writer must be absent (no PostgREST overload).
    if to_regprocedure(
        'public.record_connection_review_snapshot(uuid,integer,text,text,text,text)'
    ) is not null then
        raise exception 'ASSERT the 6-argument snapshot writer still exists';
    end if;

    -- The 4-argument pre-instance citation writer must be absent too: K1C-1 replaces it
    -- with the 5-argument body, and two candidate names would be ambiguous to PostgREST.
    if to_regprocedure(
        'public.record_connection_review_citations(uuid,integer,text,text)'
    ) is not null then
        raise exception 'ASSERT the 4-argument citation writer still exists';
    end if;

    -- EXECUTE is service_role only, for both writers and the reader.
    if not has_function_privilege(
        'service_role',
        'public.record_connection_review_snapshot(uuid,integer,text,text,text,text,uuid)',
        'EXECUTE') then
        raise exception 'ASSERT service_role lacks EXECUTE on the base writer';
    end if;
    if has_function_privilege(
        'anon',
        'public.record_connection_review_snapshot(uuid,integer,text,text,text,text,uuid)',
        'EXECUTE')
       or has_function_privilege(
        'authenticated',
        'public.record_connection_review_snapshot(uuid,integer,text,text,text,text,uuid)',
        'EXECUTE') then
        raise exception 'ASSERT anon/authenticated can execute the base writer';
    end if;
    if not has_function_privilege(
        'service_role',
        'public.record_connection_review_citations(uuid,integer,text,text,uuid)',
        'EXECUTE') then
        raise exception 'ASSERT service_role lacks EXECUTE on the citation writer';
    end if;
    if has_function_privilege(
        'anon', 'public.record_connection_review_citations(uuid,integer,text,text,uuid)',
        'EXECUTE')
       or has_function_privilege(
        'authenticated',
        'public.record_connection_review_citations(uuid,integer,text,text,uuid)',
        'EXECUTE') then
        raise exception 'ASSERT anon/authenticated can execute the citation writer';
    end if;
    if not has_function_privilege(
        'service_role',
        'public.record_connection_review_snapshot_with_welded_evidence('
        'uuid,integer,text,text,text,text,text,uuid)',
        'EXECUTE') then
        raise exception 'ASSERT service_role lacks EXECUTE on the welded writer';
    end if;
    if has_function_privilege(
        'anon',
        'public.record_connection_review_snapshot_with_welded_evidence('
        'uuid,integer,text,text,text,text,text,uuid)',
        'EXECUTE')
       or has_function_privilege(
        'authenticated',
        'public.record_connection_review_snapshot_with_welded_evidence('
        'uuid,integer,text,text,text,text,text,uuid)',
        'EXECUTE') then
        raise exception 'ASSERT anon/authenticated can execute the welded writer';
    end if;
    if not has_function_privilege(
        'service_role', 'public.read_welded_review_evidence(uuid,integer,text)',
        'EXECUTE') then
        raise exception 'ASSERT service_role lacks EXECUTE on the welded reader';
    end if;
    if has_function_privilege(
        'anon', 'public.read_welded_review_evidence(uuid,integer,text)', 'EXECUTE')
       or has_function_privilege(
        'authenticated',
        'public.read_welded_review_evidence(uuid,integer,text)', 'EXECUTE') then
        raise exception 'ASSERT anon/authenticated can execute the welded reader';
    end if;

    -- The re-emitted reader stayed SECURITY INVOKER and STABLE.
    select count(*) into v_count from pg_proc p
     where p.oid = to_regprocedure(
               'public.read_welded_review_evidence(uuid,integer,text)')
       and not p.prosecdef and p.provolatile = 's';
    if v_count <> 1 then
        raise exception 'ASSERT welded reader attributes changed';
    end if;
end;
$$;

do $$
declare
    v_def text;
    v_count integer;
begin
    -- Exact unique-key definitions (not just names).
    select pg_get_constraintdef(c.oid) into v_def from pg_constraint c
     where c.conname = 'connection_review_snapshots_instance_project_revision_key';
    if v_def is distinct from
        'UNIQUE (review_instance_id, project_id, review_revision)' then
        raise exception 'ASSERT snapshot unique definition is %', v_def;
    end if;
    select pg_get_constraintdef(c.oid) into v_def from pg_constraint c
     where c.conname = 'connection_review_items_instance_project_revision_package_key';
    if v_def is distinct from
        'UNIQUE (review_instance_id, project_id, review_revision, review_package_id)' then
        raise exception 'ASSERT item unique definition is %', v_def;
    end if;
    select pg_get_constraintdef(c.oid) into v_def from pg_constraint c
     where c.conname = 'connection_review_instances_id_project_key';
    if v_def is distinct from 'UNIQUE (id, project_id)' then
        raise exception 'ASSERT instance unique definition is %', v_def;
    end if;

    -- The decisive child FK definitions, including the delete rule.
    select pg_get_constraintdef(c.oid) into v_def from pg_constraint c
     where c.conname = 'connection_review_items_snapshot_fkey';
    if v_def not like
        'FOREIGN KEY (review_instance_id, project_id, review_revision) '
        'REFERENCES %connection_review_snapshots(review_instance_id, project_id, '
        'review_revision) ON DELETE RESTRICT' then
        raise exception 'ASSERT item->snapshot FK definition is %', v_def;
    end if;
    select pg_get_constraintdef(c.oid) into v_def from pg_constraint c
     where c.conname = 'connection_review_item_citations_item_fkey';
    if v_def not like
        'FOREIGN KEY (review_instance_id, project_id, review_revision, review_package_id) '
        'REFERENCES %connection_review_items(review_instance_id, project_id, '
        'review_revision, review_package_id) ON DELETE RESTRICT' then
        raise exception 'ASSERT citation->item FK definition is %', v_def;
    end if;
    select pg_get_constraintdef(c.oid) into v_def from pg_constraint c
     where c.conname = 'welded_review_evidence_item_fkey';
    if v_def not like
        'FOREIGN KEY (review_instance_id, project_id, review_revision, review_package_id) '
        'REFERENCES %connection_review_items(review_instance_id, project_id, '
        'review_revision, review_package_id) ON DELETE RESTRICT' then
        raise exception 'ASSERT welded->item FK definition is %', v_def;
    end if;
    select pg_get_constraintdef(c.oid) into v_def from pg_constraint c
     where c.conname = 'welded_review_evidence_snapshot_fkey';
    if v_def not like
        'FOREIGN KEY (review_instance_id, project_id, review_revision) '
        'REFERENCES %connection_review_snapshots(review_instance_id, project_id, '
        'review_revision) ON DELETE RESTRICT' then
        raise exception 'ASSERT welded->snapshot FK definition is %', v_def;
    end if;
    select pg_get_constraintdef(c.oid) into v_def from pg_constraint c
     where c.conname = 'welded_review_evidence_instance_fkey'
       and c.conrelid = 'public.welded_review_evidence'::regclass;
    if v_def not like
        'FOREIGN KEY (review_instance_id, project_id) '
        'REFERENCES %connection_review_instances(id, project_id) ON DELETE RESTRICT' then
        raise exception 'ASSERT welded->instance FK definition is %', v_def;
    end if;
    select pg_get_constraintdef(c.oid) into v_def from pg_constraint c
     where c.conname = 'connection_review_items_instance_fkey';
    if v_def not like
        'FOREIGN KEY (review_instance_id, project_id) '
        'REFERENCES %connection_review_instances(id, project_id) ON DELETE RESTRICT' then
        raise exception 'ASSERT item->instance FK definition is %', v_def;
    end if;
    select pg_get_constraintdef(c.oid) into v_def from pg_constraint c
     where c.conname = 'connection_review_snapshots_instance_fkey';
    if v_def not like
        'FOREIGN KEY (review_instance_id, project_id) '
        'REFERENCES %connection_review_instances(id, project_id) ON DELETE RESTRICT' then
        raise exception 'ASSERT snapshot->instance FK definition is %', v_def;
    end if;
    select pg_get_constraintdef(c.oid) into v_def from pg_constraint c
     where c.conname = 'connection_review_item_citations_instance_fkey';
    if v_def not like
        'FOREIGN KEY (review_instance_id, project_id) '
        'REFERENCES %connection_review_instances(id, project_id) ON DELETE RESTRICT' then
        raise exception 'ASSERT citation->instance FK definition is %', v_def;
    end if;

    -- No residual unique index on a project-scoped key remains.
    select count(*) into v_count from (
        select i.indexrelid, array_agg(a.attname::text order by k.ord) as cols
          from pg_index i
          cross join lateral unnest(i.indkey::smallint[]) with ordinality as k(attnum, ord)
          join pg_attribute a on a.attrelid = i.indrelid and a.attnum = k.attnum
         where i.indrelid = 'public.connection_review_items'::regclass and i.indisunique
         group by i.indexrelid
    ) as idx
     where idx.cols = array['project_id', 'review_revision', 'review_package_id']::text[];
    if v_count <> 0 then
        raise exception 'ASSERT residual project-scoped item unique index';
    end if;
    select count(*) into v_count from (
        select i.indexrelid, array_agg(a.attname::text order by k.ord) as cols
          from pg_index i
          cross join lateral unnest(i.indkey::smallint[]) with ordinality as k(attnum, ord)
          join pg_attribute a on a.attrelid = i.indrelid and a.attnum = k.attnum
         where i.indrelid = 'public.connection_review_snapshots'::regclass and i.indisunique
         group by i.indexrelid
    ) as idx
     where idx.cols = array['project_id', 'review_revision']::text[];
    if v_count <> 0 then
        raise exception 'ASSERT residual project-scoped snapshot unique index';
    end if;

    -- The durable CHECK expressions carry their clauses.
    select pg_get_constraintdef(c.oid) into v_def from pg_constraint c
     where c.conname = 'connection_review_items_durable_artifact_pair_check';
    if v_def not like '%durable_artifact_path IS NULL%durable_artifact_sha256 IS NULL%' then
        raise exception 'ASSERT durable pair CHECK is %', v_def;
    end if;
    select pg_get_constraintdef(c.oid) into v_def from pg_constraint c
     where c.conname = 'connection_review_items_durable_artifact_sha256_check';
    if v_def not like '%[0-9a-f]{64}%' then
        raise exception 'ASSERT durable sha CHECK is %', v_def;
    end if;
    select pg_get_constraintdef(c.oid) into v_def from pg_constraint c
     where c.conname = 'connection_review_items_durable_artifact_path_check';
    if v_def not like '%fabrication%.pdf%' or v_def not like '%btrim%' then
        raise exception 'ASSERT durable path CHECK is %', v_def;
    end if;
end;
$$;

-- ======================================================================================
-- 2. PRIVILEGES — the deployment model, not the superuser.
-- ======================================================================================
do $$
declare
    v text;
begin
    foreach v in array array[
        'connection_review_snapshots', 'connection_review_items',
        'connection_review_item_citations', 'welded_review_evidence'
    ] loop
        if not has_table_privilege('service_role', 'public.' || v, 'INSERT')
           or not has_table_privilege('service_role', 'public.' || v, 'SELECT') then
            raise exception 'ASSERT service_role lacks INSERT/SELECT on %', v;
        end if;
        if has_table_privilege('service_role', 'public.' || v, 'UPDATE')
           or has_table_privilege('service_role', 'public.' || v, 'DELETE')
           or has_table_privilege('service_role', 'public.' || v, 'TRUNCATE') then
            raise exception 'ASSERT service_role has a mutating privilege on %', v;
        end if;
        if has_table_privilege('anon', 'public.' || v, 'SELECT')
           or has_table_privilege('authenticated', 'public.' || v, 'SELECT') then
            raise exception 'ASSERT anon/authenticated can read %', v;
        end if;
        if has_table_privilege('anon', 'public.' || v, 'INSERT')
           or has_table_privilege('anon', 'public.' || v, 'UPDATE')
           or has_table_privilege('anon', 'public.' || v, 'DELETE')
           or has_table_privilege('anon', 'public.' || v, 'TRUNCATE')
           or has_table_privilege('authenticated', 'public.' || v, 'INSERT')
           or has_table_privilege('authenticated', 'public.' || v, 'UPDATE')
           or has_table_privilege('authenticated', 'public.' || v, 'DELETE')
           or has_table_privilege('authenticated', 'public.' || v, 'TRUNCATE') then
            raise exception 'ASSERT anon/authenticated has a mutating privilege on %', v;
        end if;
    end loop;
end;
$$;

-- ======================================================================================
-- 3. FIXTURES — two instances of ONE project, plus a third of another project.
-- ======================================================================================
insert into public.connection_review_instances
    (id, project_id, selected_document_id, evidence_run_ids)
values
    ('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1',
     '11111111-1111-4111-8111-111111111111',
     (select id from public.project_documents
       where project_id = '11111111-1111-4111-8111-111111111111' order by id limit 1),
     '[]'::json),
    ('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa2',
     '11111111-1111-4111-8111-111111111111', null, '[]'::json),
    ('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa3',
     '11111111-1111-4111-8111-111111111112',
     (select id from public.project_documents
       where project_id = '11111111-1111-4111-8111-111111111112' order by id limit 1),
     '[]'::json);

create table public.m67h_payloads as
select 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1'::uuid as instance_id,
       json_build_array(json_build_object(
           'review_package_id', 'PKG-SYNTH-A',
           'connection_id', 'CONN-SYNTH-001',
           'decision', 'CONFIRM',
           'output_status', null,
           'verification_status', null,
           'last_processed_revision', 0,
           'blocker_codes', '[]'::json,
           'warning_codes', '[]'::json,
           'ai_readings', '{}'::json,
           'evidence', '{}'::json,
           'provenance', '{}'::json,
           'tasks', '[]'::json,
           'generated_files', '[]'::json,
           'durable_artifact_path',
           'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1/11111111-1111-4111-8111-111111111111/package-r0-iaaaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1-PKG-SYNTH-A/fabrication.pdf',
           'durable_artifact_sha256', repeat('0', 64)
       ))::text as payload
union all
select 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa2'::uuid,
       json_build_array(json_build_object(
           'review_package_id', 'PKG-SYNTH-A',
           'connection_id', 'CONN-SYNTH-002',
           'decision', 'CONFIRM',
           'output_status', null,
           'verification_status', null,
           'last_processed_revision', 0,
           'blocker_codes', '[]'::json,
           'warning_codes', '[]'::json,
           'ai_readings', '{}'::json,
           'evidence', '{}'::json,
           'provenance', '{}'::json,
           'tasks', '[]'::json,
           'generated_files', '[]'::json,
           'durable_artifact_path',
           'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa2/11111111-1111-4111-8111-111111111111/package-r0-iaaaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa2-PKG-SYNTH-A/fabrication.pdf',
           'durable_artifact_sha256', repeat('1', 64)
       ))::text;

-- The writer calls below run as service_role and read this fixture.
grant select on m67h_payloads to service_role;

-- ======================================================================================
-- 4. THE DECISIVE COEXISTENCE TEST — two instances, same project/revision/package.
-- ======================================================================================
set local role service_role;

select record_connection_review_snapshot(
    '11111111-1111-4111-8111-111111111111', 0, '{}', '[]', 'REVIEW',
    (select payload from m67h_payloads
      where instance_id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1'),
    'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1');

select record_connection_review_snapshot(
    '11111111-1111-4111-8111-111111111111', 0, '{}', '[]', 'REVIEW',
    (select payload from m67h_payloads
      where instance_id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa2'),
    'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa2');

reset role;

do $$
declare
    v_count integer;
    v_paths text[];
begin
    select count(*) into v_count from public.connection_review_snapshots
     where project_id = '11111111-1111-4111-8111-111111111111'
       and review_revision = 0;
    if v_count <> 2 then
        raise exception 'ASSERT coexistence: expected 2 snapshot headers, got %', v_count;
    end if;

    select count(*) into v_count from public.connection_review_items
     where project_id = '11111111-1111-4111-8111-111111111111'
       and review_revision = 0 and review_package_id = 'PKG-SYNTH-A';
    if v_count <> 2 then
        raise exception 'ASSERT coexistence: expected 2 items, got %', v_count;
    end if;

    select array_agg(durable_artifact_path order by review_instance_id)
      into v_paths
      from public.connection_review_items
     where project_id = '11111111-1111-4111-8111-111111111111'
       and review_revision = 0 and review_package_id = 'PKG-SYNTH-A';
    if v_paths[1] = v_paths[2] then
        raise exception 'ASSERT coexistence: both instances stored the same path';
    end if;
    if (select count(distinct durable_artifact_sha256) from public.connection_review_items
         where project_id = '11111111-1111-4111-8111-111111111111'
           and review_revision = 0 and review_package_id = 'PKG-SYNTH-A') <> 2 then
        raise exception 'ASSERT coexistence: the two digests are not distinct';
    end if;
end;
$$;

-- Named readback: each instance sees only its own row.
do $$
declare
    v_path text;
begin
    select durable_artifact_path into v_path from public.connection_review_items
     where review_instance_id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1'
       and project_id = '11111111-1111-4111-8111-111111111111'
       and review_revision = 0;
    if v_path is null or v_path not like '%iaaaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1%' then
        raise exception 'ASSERT named readback returned %, expected instance A path', v_path;
    end if;
    select durable_artifact_path into v_path from public.connection_review_items
     where review_instance_id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa2'
       and project_id = '11111111-1111-4111-8111-111111111111'
       and review_revision = 0;
    if v_path is null or v_path not like '%iaaaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa2%' then
        raise exception 'ASSERT named readback returned %, expected instance B path', v_path;
    end if;
end;
$$;

-- ======================================================================================
-- 5. NEGATIVE CONTROLS — each must refuse with the named code/SQLSTATE.
-- ======================================================================================
set local role service_role;

do $$
declare
    v_state text; v_msg text; v_ok boolean := false;
begin
    begin
        perform record_connection_review_snapshot(
            '11111111-1111-4111-8111-111111111111', 0, '{}', '[]', 'REVIEW',
            (select payload from m67h_payloads
              where instance_id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1'), null);
    exception when others then
        get stacked diagnostics v_state = returned_sqlstate, v_msg = message_text;
        v_ok := (v_state = 'P0001' and v_msg like 'SNAPSHOT_REFUSED_INSTANCE_UNRESOLVED%');
    end;
    if not v_ok then
        raise exception 'ASSERT unnamed writer did not refuse as unresolved instance (% / %)',
            v_state, v_msg;
    end if;
end;
$$;

do $$
declare
    v_state text; v_msg text; v_ok boolean := false;
begin
    begin
        perform record_connection_review_snapshot(
            '11111111-1111-4111-8111-111111111111', 0, '{}', '[]', 'REVIEW',
            (select payload from m67h_payloads
              where instance_id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1'),
            'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1');
    exception when others then
        get stacked diagnostics v_state = returned_sqlstate, v_msg = message_text;
        v_ok := (v_state = 'P0001' and v_msg like 'SNAPSHOT_REFUSED_REVISION_GAP%');
    end;
    if not v_ok then
        raise exception 'ASSERT duplicate instance/revision did not refuse as a gap (% / %)',
            v_state, v_msg;
    end if;
end;
$$;

reset role;

-- Durable CHECKs (direct INSERT as owner; the writer path is already covered above).
do $$
declare
    v_state text; v_ok boolean := false;
begin
    begin
        insert into public.connection_review_items (
            review_instance_id, project_id, review_revision, review_package_id,
            connection_id, decision, output_status, verification_status,
            last_processed_revision, blocker_codes, warning_codes, ai_readings,
            evidence, provenance, tasks, generated_files,
            durable_artifact_path, durable_artifact_sha256)
        values (
            'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1',
            '11111111-1111-4111-8111-111111111111', 0, 'PKG-HALF',
            null, 'CONFIRM', null, null, null, '[]', '[]', '{}', '{}', '{}', '[]', '[]',
            'a/b/c/fabrication.pdf', null);
    exception when others then
        get stacked diagnostics v_state = returned_sqlstate;
        v_ok := (v_state = '23514');
    end;
    if not v_ok then
        raise exception 'ASSERT half durable pair was not refused with 23514 (got %)', v_state;
    end if;
end;
$$;

-- A historical row has BOTH durable columns NULL and must be accepted.
insert into public.connection_review_items
    (review_instance_id, project_id, review_revision, review_package_id, connection_id,
     decision, output_status, verification_status, last_processed_revision,
     blocker_codes, warning_codes, ai_readings, evidence, provenance, tasks,
     generated_files)
values
    ('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1',
     '11111111-1111-4111-8111-111111111111', 0, 'PKG-LEGACY-NULL', null, 'CONFIRM',
     null, null, null, '[]', '[]', '{}', '{}', '{}', '[]', '[]');

do $$
declare
    v_count integer;
begin
    select count(*) into v_count from public.connection_review_items
     where review_instance_id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1'
       and review_package_id = 'PKG-LEGACY-NULL'
       and durable_artifact_path is null and durable_artifact_sha256 is null;
    if v_count <> 1 then
        raise exception 'ASSERT both-NULL durable reference was not accepted';
    end if;
end;
$$;

-- Every durable path clause is exercised with a row that must be refused.
do $$
declare
    v_paths text[] := array[
        '/absolute/fabrication.pdf',
        'a\\b/fabrication.pdf',
        'a//b/fabrication.pdf',
        'a/../fabrication.pdf',
        'a/./fabrication.pdf',
        'a/ /fabrication.pdf',
        ' a/b/fabrication.pdf',
        'a/b/other.pdf',
        repeat('a', 1025) || '/fabrication.pdf'
    ];
    v_path text;
    v_state text;
    v_ok boolean;
    v_index integer := 0;
begin
    foreach v_path in array v_paths loop
        v_index := v_index + 1;
        v_ok := false;
        begin
            insert into public.connection_review_items
                (review_instance_id, project_id, review_revision, review_package_id,
                 connection_id, decision, output_status, verification_status,
                 last_processed_revision, blocker_codes, warning_codes, ai_readings,
                 evidence, provenance, tasks, generated_files,
                 durable_artifact_path, durable_artifact_sha256)
            values
                ('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1',
                 '11111111-1111-4111-8111-111111111111', 0,
                 'PKG-PATH-' || v_index, null, 'CONFIRM', null, null, null,
                 '[]', '[]', '{}', '{}', '{}', '[]', '[]',
                 v_path, repeat('0', 64));
        exception when others then
            get stacked diagnostics v_state = returned_sqlstate;
            v_ok := (v_state = '23514');
        end;
        if not v_ok then
            raise exception 'ASSERT bad durable path % was not refused with 23514 (got %)',
                v_path, v_state;
        end if;
    end loop;
end;
$$;

do $$
declare
    v_state text; v_ok boolean := false;
begin
    begin
        insert into public.connection_review_items (
            review_instance_id, project_id, review_revision, review_package_id,
            connection_id, decision, output_status, verification_status,
            last_processed_revision, blocker_codes, warning_codes, ai_readings,
            evidence, provenance, tasks, generated_files,
            durable_artifact_path, durable_artifact_sha256)
        values (
            'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1',
            '11111111-1111-4111-8111-111111111111', 0, 'PKG-UPPER',
            null, 'CONFIRM', null, null, null, '[]', '[]', '{}', '{}', '{}', '[]', '[]',
            'a/b/c/fabrication.pdf', repeat('A', 64));
    exception when others then
        get stacked diagnostics v_state = returned_sqlstate;
        v_ok := (v_state = '23514');
    end;
    if not v_ok then
        raise exception 'ASSERT upper-case digest was not refused with 23514 (got %)', v_state;
    end if;
end;
$$;

-- The durable rule is enforced by BEHAVIOUR, not by the deparsed text: accepting the
-- 1024-character boundary, rejecting a suffix that is not the exact artifact name,
-- rejecting either wrong digest length, and rejecting the reverse half-pair.
do $$
declare
    v_state text;
    v_ok    boolean;
    v_digest text;
    v_digests text[] := array[repeat('0', 63), repeat('0', 65)];
begin
    -- Exactly 1024 characters, ending in /fabrication.pdf, must be accepted.
    insert into public.connection_review_items
        (review_instance_id, project_id, review_revision, review_package_id,
         connection_id, decision, output_status, verification_status,
         last_processed_revision, blocker_codes, warning_codes, ai_readings,
         evidence, provenance, tasks, generated_files,
         durable_artifact_path, durable_artifact_sha256)
    values
        ('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1',
         '11111111-1111-4111-8111-111111111111', 0, 'PKG-PATH-1024',
         null, 'CONFIRM', null, null, null, '[]', '[]', '{}', '{}', '{}', '[]', '[]',
         repeat('a', 1008) || '/fabrication.pdf', repeat('0', 64));

    -- A path that merely CONTAINS the artifact name is not the artifact address.
    v_ok := false;
    begin
        insert into public.connection_review_items
            (review_instance_id, project_id, review_revision, review_package_id,
             connection_id, decision, output_status, verification_status,
             last_processed_revision, blocker_codes, warning_codes, ai_readings,
             evidence, provenance, tasks, generated_files,
             durable_artifact_path, durable_artifact_sha256)
        values
            ('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1',
             '11111111-1111-4111-8111-111111111111', 0, 'PKG-PATH-SUFFIX',
             null, 'CONFIRM', null, null, null, '[]', '[]', '{}', '{}', '{}', '[]', '[]',
             'a/b/xfabrication.pdfy', repeat('0', 64));
    exception when others then
        get stacked diagnostics v_state = returned_sqlstate;
        v_ok := (v_state = '23514');
    end;
    if not v_ok then
        raise exception 'ASSERT artifact-name suffix was not refused with 23514 (got %)', v_state;
    end if;

    -- A digest is 64 hex characters, not 63 or 65.
    foreach v_digest in array v_digests loop
        v_ok := false;
        begin
            insert into public.connection_review_items
                (review_instance_id, project_id, review_revision, review_package_id,
                 connection_id, decision, output_status, verification_status,
                 last_processed_revision, blocker_codes, warning_codes, ai_readings,
                 evidence, provenance, tasks, generated_files,
                 durable_artifact_path, durable_artifact_sha256)
            values
                ('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1',
                 '11111111-1111-4111-8111-111111111111', 0,
                 'PKG-DIGEST-' || length(v_digest),
                 null, 'CONFIRM', null, null, null, '[]', '[]', '{}', '{}', '{}', '[]', '[]',
                 'a/b/c/fabrication.pdf', v_digest);
        exception when others then
            get stacked diagnostics v_state = returned_sqlstate;
            v_ok := (v_state = '23514');
        end;
        if not v_ok then
            raise exception 'ASSERT %-character digest was not refused with 23514 (got %)',
                length(v_digest), v_state;
        end if;
    end loop;

    -- The pair rule is symmetric: a digest without a path is also a half-statement.
    v_ok := false;
    begin
        insert into public.connection_review_items
            (review_instance_id, project_id, review_revision, review_package_id,
             connection_id, decision, output_status, verification_status,
             last_processed_revision, blocker_codes, warning_codes, ai_readings,
             evidence, provenance, tasks, generated_files,
             durable_artifact_path, durable_artifact_sha256)
        values
            ('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1',
             '11111111-1111-4111-8111-111111111111', 0, 'PKG-DIGEST-ONLY',
             null, 'CONFIRM', null, null, null, '[]', '[]', '{}', '{}', '{}', '[]', '[]',
             null, repeat('0', 64));
    exception when others then
        get stacked diagnostics v_state = returned_sqlstate;
        v_ok := (v_state = '23514');
    end;
    if not v_ok then
        raise exception 'ASSERT digest-only half pair was not refused with 23514 (got %)', v_state;
    end if;
end;
$$;

do $$
declare
    v_state text; v_ok boolean := false;
begin
    begin
        insert into public.connection_review_items (
            project_id, review_revision, review_package_id,
            connection_id, decision, output_status, verification_status,
            last_processed_revision, blocker_codes, warning_codes, ai_readings,
            evidence, provenance, tasks, generated_files)
        values (
            '11111111-1111-4111-8111-111111111111', 0, 'PKG-NULL-INSTANCE',
            null, 'CONFIRM', null, null, null, '[]', '[]', '{}', '{}', '{}', '[]', '[]');
    exception when others then
        get stacked diagnostics v_state = returned_sqlstate;
        v_ok := (v_state = '23502');
    end;
    if not v_ok then
        raise exception 'ASSERT NULL instance was not refused with 23502 (got %)', v_state;
    end if;
end;
$$;

do $$
declare
    v_state text; v_ok boolean := false;
begin
    begin
        insert into public.connection_review_items (
            review_instance_id, project_id, review_revision, review_package_id,
            connection_id, decision, output_status, verification_status,
            last_processed_revision, blocker_codes, warning_codes, ai_readings,
            evidence, provenance, tasks, generated_files)
        values (
            'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa3',
            '11111111-1111-4111-8111-111111111111', 0, 'PKG-CROSS',
            null, 'CONFIRM', null, null, null, '[]', '[]', '{}', '{}', '{}', '[]', '[]');
    exception when others then
        get stacked diagnostics v_state = returned_sqlstate;
        v_ok := (v_state = '23503');
    end;
    if not v_ok then
        raise exception 'ASSERT cross-instance item was not refused with 23503 (got %)', v_state;
    end if;
end;
$$;

-- ======================================================================================
-- 5b. THE FIRST-INSTANCE PATH — K2/M67H create and then resolve an instance UNNAMED.
--     A project with no review rows and no instance is the one case where an unnamed
--     writer call is allowed to create the instance; the next call must resolve that
--     single instance rather than create a second.
-- ======================================================================================
insert into public.projects (id, user_id)
values ('11111111-1111-4111-8111-111111111113',
        'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa3');

set local role service_role;
select record_connection_review_snapshot(
    '11111111-1111-4111-8111-111111111113', 0, '{}', '[]', 'REVIEW',
    (select payload from public.m67h_payloads
      where instance_id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1'), null);

select record_connection_review_snapshot(
    '11111111-1111-4111-8111-111111111113', 1, '{}', '[]', 'REVIEW',
    (select payload from public.m67h_payloads
      where instance_id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1'), null);
reset role;

do $$
declare
    v_instances integer;
    v_instance  uuid;
    v_headers   integer;
    v_items     integer;
begin
    select count(*) into v_instances from public.connection_review_instances
     where project_id = '11111111-1111-4111-8111-111111111113';
    if v_instances <> 1 then
        raise exception 'ASSERT first-instance creation left % instance(s), expected 1',
            v_instances;
    end if;

    select id into v_instance from public.connection_review_instances
     where project_id = '11111111-1111-4111-8111-111111111113';

    select count(*) into v_headers from public.connection_review_snapshots
     where review_instance_id = v_instance
       and project_id = '11111111-1111-4111-8111-111111111113';
    if v_headers <> 2 then
        raise exception 'ASSERT unnamed writer recorded % header(s), expected 2', v_headers;
    end if;

    select count(*) into v_items from public.connection_review_items
     where review_instance_id = v_instance
       and project_id = '11111111-1111-4111-8111-111111111113';
    if v_items <> 2 then
        raise exception 'ASSERT unnamed writer recorded % item(s), expected 2', v_items;
    end if;
end;
$$;

-- ======================================================================================
-- 6. CITATIONS — same address, two instances; duplicate and cross-instance refusal.
-- ======================================================================================
insert into public.page_extraction_captures
    (drawing_id, drawing_set_id, project_id, page_number, analysis_run_id,
     model, parse_failed, payload)
values
    ('33333333-3333-4333-8333-333333333331',
     '22222222-2222-4222-8222-222222222221',
     '11111111-1111-4111-8111-111111111111', 1,
     '44444444-4444-4444-8444-444444444441', 'synthetic', false, '{}'::json);

insert into public.connection_review_item_citations
    (review_instance_id, project_id, review_revision, review_package_id, field_name,
     ordinal, citation_kind, document_id, drawing_id, page_number, analysis_run_id,
     annotation_x, annotation_y, extractor_version, anchor)
values
    ('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1',
     '11111111-1111-4111-8111-111111111111', 0, 'PKG-SYNTH-A', 'location', 1, 'SOURCE',
     null, '33333333-3333-4333-8333-333333333331', 1,
     '44444444-4444-4444-8444-444444444441', null, null, null, '{}'::json),
    ('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa2',
     '11111111-1111-4111-8111-111111111111', 0, 'PKG-SYNTH-A', 'location', 1, 'SOURCE',
     null, '33333333-3333-4333-8333-333333333331', 1,
     '44444444-4444-4444-8444-444444444441', null, null, null, '{}'::json);

do $$
declare
    v_state text; v_ok boolean := false;
begin
    begin
        insert into public.connection_review_item_citations
            (review_instance_id, project_id, review_revision, review_package_id, field_name,
             ordinal, citation_kind, document_id, drawing_id, page_number, analysis_run_id,
             annotation_x, annotation_y, extractor_version, anchor)
        values
            ('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1',
             '11111111-1111-4111-8111-111111111111', 0, 'PKG-SYNTH-A', 'location', 1,
             'SOURCE', null, '33333333-3333-4333-8333-333333333331', 1,
             '44444444-4444-4444-8444-444444444441', null, null, null, '{}'::json);
    exception when others then
        get stacked diagnostics v_state = returned_sqlstate;
        v_ok := (v_state = '23505');
    end;
    if not v_ok then
        raise exception 'ASSERT duplicate citation was not refused with 23505 (got %)', v_state;
    end if;
end;
$$;

-- A package that exists ONLY under instance A. A still-project-scoped item FK would
-- accept the citation below; the instance-qualified FK must reject it.
insert into public.connection_review_items
    (review_instance_id, project_id, review_revision, review_package_id, connection_id,
     decision, output_status, verification_status, last_processed_revision,
     blocker_codes, warning_codes, ai_readings, evidence, provenance, tasks,
     generated_files)
values
    ('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1',
     '11111111-1111-4111-8111-111111111111', 0, 'PKG-A1-ONLY', null, 'CONFIRM',
     null, null, null, '[]', '[]', '{}', '{}', '{}', '[]', '[]');

-- The item above exists only under instance A. A project-scoped snapshot FK would accept
-- an item for another instance at the same project/revision; the instance-qualified FK
-- must reject it.
--
-- The address must be one where the PROJECT has a header and THIS INSTANCE does not.
-- Project P1 cannot serve: both of its instances already own a revision-0 header
-- (section 4), so an instance-B item at P1/0 would satisfy the re-pointed FK. Project P2
-- gets a second instance that owns no header, while its first instance owns P2/0.
insert into public.connection_review_instances
    (id, project_id, selected_document_id, evidence_run_ids)
values
    ('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa4',
     '11111111-1111-4111-8111-111111111112', null, '[]'::json);

insert into public.connection_review_snapshots
    (review_instance_id, project_id, review_revision, evidence_identity,
     evidence_run_ids, project_status)
values
    ('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa3',
     '11111111-1111-4111-8111-111111111112', 0, '{}'::json, '[]'::json, 'REVIEW');

do $$
declare
    v_state text; v_ok boolean := false;
begin
    begin
        insert into public.connection_review_items
            (review_instance_id, project_id, review_revision, review_package_id,
             connection_id, decision, output_status, verification_status,
             last_processed_revision, blocker_codes, warning_codes, ai_readings,
             evidence, provenance, tasks, generated_files)
        values
            ('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa4',
             '11111111-1111-4111-8111-111111111112', 0, 'PKG-P2-A3-ONLY',
             null, 'CONFIRM', null, null, null, '[]', '[]', '{}', '{}', '{}', '[]', '[]');
    exception when others then
        get stacked diagnostics v_state = returned_sqlstate;
        v_ok := (v_state = '23503');
    end;
    if not v_ok then
        raise exception 'ASSERT cross-instance snapshot FK was not enforced (got %)', v_state;
    end if;
end;
$$;

do $$
declare
    v_state text; v_ok boolean := false;
begin
    begin
        insert into public.connection_review_item_citations
            (review_instance_id, project_id, review_revision, review_package_id, field_name,
             ordinal, citation_kind, document_id, drawing_id, page_number, analysis_run_id,
             annotation_x, annotation_y, extractor_version, anchor)
        values
            ('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa2',
             '11111111-1111-4111-8111-111111111111', 0, 'PKG-A1-ONLY', 'plate', 1,
             'SOURCE', null, '33333333-3333-4333-8333-333333333331', 1,
             '44444444-4444-4444-8444-444444444441', null, null, null, '{}'::json);
    exception when others then
        get stacked diagnostics v_state = returned_sqlstate;
        v_ok := (v_state = '23503');
    end;
    if not v_ok then
        raise exception 'ASSERT cross-instance citation was not refused with 23503 (got %)', v_state;
    end if;
end;
$$;

-- ======================================================================================
-- 6b. THE CITATION WRITER (5-argument K1C-1 body), not only direct INSERTs.
-- ======================================================================================
insert into public.connection_review_items
    (review_instance_id, project_id, review_revision, review_package_id, connection_id,
     decision, output_status, verification_status, last_processed_revision,
     blocker_codes, warning_codes, ai_readings, evidence, provenance, tasks,
     generated_files)
values
    ('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1',
     '11111111-1111-4111-8111-111111111111', 0, 'PKG-CITE-W', null, 'CONFIRM',
     null, null, null, '[]', '[]', '{}', '{}', '{}', '[]', '[]');

set local role service_role;
select record_connection_review_citations(
    '11111111-1111-4111-8111-111111111111', 0, 'PKG-CITE-W',
    json_build_array(json_build_object(
        'field_name', 'material', 'ordinal', 1, 'citation_kind', 'SOURCE',
        'document_id', null,
        'drawing_id', '33333333-3333-4333-8333-333333333331',
        'page_number', 1,
        'analysis_run_id', '44444444-4444-4444-8444-444444444441',
        'annotation_x', null, 'annotation_y', null, 'extractor_version', null,
        'anchor', '{}'::json
    ))::text,
    'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1');

do $$
declare
    v_state text; v_ok boolean := false;
begin
    begin
        perform record_connection_review_citations(
            '11111111-1111-4111-8111-111111111111', 0, 'PKG-CITE-W',
            json_build_array(json_build_object(
                'field_name', 'material', 'ordinal', 1, 'citation_kind', 'SOURCE',
                'document_id', null,
                'drawing_id', '33333333-3333-4333-8333-333333333331',
                'page_number', 1,
                'analysis_run_id', '44444444-4444-4444-8444-444444444441',
                'annotation_x', null, 'annotation_y', null, 'extractor_version', null,
                'anchor', '{}'::json
            ))::text,
            'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1');
    exception when others then
        get stacked diagnostics v_state = returned_sqlstate;
        v_ok := (v_state = '23505');
    end;
    if not v_ok then
        raise exception 'ASSERT citation writer duplicate did not raise 23505 (got %)', v_state;
    end if;
end;
$$;

-- The writer's own item-instance guard (not just the FK): the package exists only
-- under instance A, and the call names instance B.
do $$
declare
    v_state text; v_msg text; v_ok boolean := false;
begin
    begin
        perform record_connection_review_citations(
            '11111111-1111-4111-8111-111111111111', 0, 'PKG-A1-ONLY',
            json_build_array(json_build_object(
                'field_name', 'location', 'ordinal', 2, 'citation_kind', 'SOURCE',
                'document_id', null,
                'drawing_id', '33333333-3333-4333-8333-333333333331',
                'page_number', 1,
                'analysis_run_id', '44444444-4444-4444-8444-444444444441',
                'annotation_x', null, 'annotation_y', null, 'extractor_version', null,
                'anchor', '{}'::json
            ))::text,
            'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa2');
    exception when others then
        get stacked diagnostics v_state = returned_sqlstate, v_msg = message_text;
        v_ok := (v_state = 'P0001'
                 and v_msg like 'CITATION_REFUSED_ITEM_NOT_OF_THIS_INSTANCE%');
    end;
    if not v_ok then
        raise exception 'ASSERT citation writer cross-instance guard failed (% / %)',
            v_state, v_msg;
    end if;
end;
$$;
reset role;

-- ======================================================================================
-- 7. WELDED EVIDENCE — coexistence and the fail-closed three-argument read.
-- ======================================================================================
insert into public.welded_review_evidence
    (project_id, review_revision, review_package_id, review_instance_id, reviewer_id,
     artifact_sha256, artifact_size_bytes, artifact_page_count, artifact_bytes,
     welded_specification, geometry, verification_checks, topology,
     generator_version, verifier_version)
values
    ('11111111-1111-4111-8111-111111111111', 0, 'PKG-SYNTH-A',
     'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1',
     'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1', repeat('0', 64), 1, 1,
     decode('00', 'hex'), '{}'::json, '{}'::json,
     '{"geometry":[],"dispatch":[],"drawing":["synthetic"]}'::json,
     'T_JOINT_90', 'synthetic-1', 'synthetic-1'),
    ('11111111-1111-4111-8111-111111111111', 0, 'PKG-SYNTH-A',
     'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa2',
     'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1', repeat('1', 64), 1, 1,
     decode('00', 'hex'), '{}'::json, '{}'::json,
     '{"geometry":[],"dispatch":[],"drawing":["synthetic"]}'::json,
     'T_JOINT_90', 'synthetic-1', 'synthetic-1');

do $$
declare
    v_count integer;
begin
    select count(*) into v_count from public.welded_review_evidence
     where project_id = '11111111-1111-4111-8111-111111111111'
       and review_revision = 0 and review_package_id = 'PKG-SYNTH-A';
    if v_count <> 2 then
        raise exception 'ASSERT welded coexistence: expected 2 rows, got %', v_count;
    end if;

    select count(*) into v_count from public.read_welded_review_evidence(
        '11111111-1111-4111-8111-111111111111', 0, 'PKG-SYNTH-A');
    if v_count <> 0 then
        raise exception 'ASSERT ambiguous welded read returned % row(s), expected 0', v_count;
    end if;

    select count(*) into v_count from public.read_welded_review_evidence(
        '11111111-1111-4111-8111-111111111111', 0, 'PKG-ABSENT');
    if v_count <> 0 then
        raise exception 'ASSERT absent welded address returned % row(s)', v_count;
    end if;
end;
$$;

-- A single-instance welded address must return exactly one row, read as service_role.
insert into public.connection_review_items
    (review_instance_id, project_id, review_revision, review_package_id, connection_id,
     decision, output_status, verification_status, last_processed_revision,
     blocker_codes, warning_codes, ai_readings, evidence, provenance, tasks,
     generated_files)
values
    ('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1',
     '11111111-1111-4111-8111-111111111111', 0, 'PKG-WELD-SINGLE', null, 'CONFIRM',
     null, null, null, '[]', '[]', '{}', '{}', '{}', '[]', '[]');

insert into public.welded_review_evidence
    (project_id, review_revision, review_package_id, review_instance_id, reviewer_id,
     artifact_sha256, artifact_size_bytes, artifact_page_count, artifact_bytes,
     welded_specification, geometry, verification_checks, topology,
     generator_version, verifier_version)
values
    ('11111111-1111-4111-8111-111111111111', 0, 'PKG-WELD-SINGLE',
     'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1',
     'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1', repeat('6', 64), 1, 1,
     decode('00', 'hex'), '{}'::json, '{}'::json,
     '{"geometry":[],"dispatch":[],"drawing":["synthetic"]}'::json,
     'T_JOINT_90', 'synthetic-1', 'synthetic-1');

set local role service_role;
do $$
declare
    v_count integer;
begin
    select count(*) into v_count from public.read_welded_review_evidence(
        '11111111-1111-4111-8111-111111111111', 0, 'PKG-WELD-SINGLE');
    if v_count <> 1 then
        raise exception 'ASSERT single-instance welded read returned % row(s), expected 1',
            v_count;
    end if;
end;
$$;
reset role;

-- ======================================================================================
-- 7b. THE WELDED WRITER (M52D) — the same coexistence through the REAL RPC, not a
--     direct INSERT. This is what makes M52D a tested pin rather than bytes on disk.
-- ======================================================================================
create table public.m67h_welded_payloads as
select 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1'::uuid as instance_id,
       json_build_array(json_build_object(
           'review_package_id', 'PKG-WELD-A',
           'connection_id', 'CONN-WELD-001',
           'decision', 'CONFIRM',
           'output_status', null,
           'verification_status', null,
           'last_processed_revision', 1,
           'blocker_codes', '[]'::json,
           'warning_codes', '[]'::json,
           'ai_readings', '{}'::json,
           'evidence', '{}'::json,
           'provenance', '{}'::json,
           'tasks', '[]'::json,
           'generated_files', '[]'::json,
           -- M67H's durable keys must survive the welded writer's delegation to the base
           -- writer unchanged; the assertion below reads them back off the item row.
           'durable_artifact_path', 'a/weld-1/fabrication.pdf',
           'durable_artifact_sha256', repeat('4', 64)
       ))::text as items,
       json_build_object(
           'project_id', '11111111-1111-4111-8111-111111111111',
           'review_revision', 1,
           'review_package_id', 'PKG-WELD-A',
           'review_instance_id', 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1',
           'reviewer_id', 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1',
           'artifact_sha256', repeat('2', 64),
           'artifact_size_bytes', 1,
           'artifact_page_count', 1,
           'artifact_bytes_hex', '00',
           'welded_specification', '{}'::json,
           'geometry', '{}'::json,
           'verification_checks',
               '{"geometry":[],"dispatch":[],"drawing":["synthetic"]}'::json,
           'topology', 'T_JOINT_90',
           'generator_version', 'synthetic-1',
           'verifier_version', 'synthetic-1'
       )::text as evidence
union all
select 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa2'::uuid,
       json_build_array(json_build_object(
           'review_package_id', 'PKG-WELD-A',
           'connection_id', 'CONN-WELD-002',
           'decision', 'CONFIRM',
           'output_status', null,
           'verification_status', null,
           'last_processed_revision', 1,
           'blocker_codes', '[]'::json,
           'warning_codes', '[]'::json,
           'ai_readings', '{}'::json,
           'evidence', '{}'::json,
           'provenance', '{}'::json,
           'tasks', '[]'::json,
           'generated_files', '[]'::json
       ))::text,
       json_build_object(
           'project_id', '11111111-1111-4111-8111-111111111111',
           'review_revision', 1,
           'review_package_id', 'PKG-WELD-A',
           'review_instance_id', 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa2',
           'reviewer_id', 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1',
           'artifact_sha256', repeat('3', 64),
           'artifact_size_bytes', 1,
           'artifact_page_count', 1,
           'artifact_bytes_hex', '00',
           'welded_specification', '{}'::json,
           'geometry', '{}'::json,
           'verification_checks',
               '{"geometry":[],"dispatch":[],"drawing":["synthetic"]}'::json,
           'topology', 'T_JOINT_90',
           'generator_version', 'synthetic-1',
           'verifier_version', 'synthetic-1'
       )::text;

grant select on public.m67h_welded_payloads to service_role;

set local role service_role;
select record_connection_review_snapshot_with_welded_evidence(
    '11111111-1111-4111-8111-111111111111', 1, '{}', '[]', 'REVIEW',
    (select items from public.m67h_welded_payloads
      where instance_id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1'),
    (select evidence from public.m67h_welded_payloads
      where instance_id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1'),
    'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1');
select record_connection_review_snapshot_with_welded_evidence(
    '11111111-1111-4111-8111-111111111111', 1, '{}', '[]', 'REVIEW',
    (select items from public.m67h_welded_payloads
      where instance_id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa2'),
    (select evidence from public.m67h_welded_payloads
      where instance_id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa2'),
    'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa2');
reset role;

do $$
declare
    v_count integer;
begin
    select count(*) into v_count from public.welded_review_evidence
     where project_id = '11111111-1111-4111-8111-111111111111'
       and review_revision = 1 and review_package_id = 'PKG-WELD-A';
    if v_count <> 2 then
        raise exception 'ASSERT welded writer coexistence: expected 2 rows, got %', v_count;
    end if;

    select count(distinct artifact_sha256) into v_count
      from public.welded_review_evidence
     where project_id = '11111111-1111-4111-8111-111111111111'
       and review_revision = 1 and review_package_id = 'PKG-WELD-A';
    if v_count <> 2 then
        raise exception 'ASSERT welded writer kept two distinct digests, got %', v_count;
    end if;

    -- The welded writer passes p_items to the base writer unchanged; M67H's two durable
    -- keys must therefore land on the item row it delegates to.
    select count(*) into v_count from public.connection_review_items
     where review_instance_id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1'
       and project_id = '11111111-1111-4111-8111-111111111111'
       and review_revision = 1 and review_package_id = 'PKG-WELD-A'
       and durable_artifact_path = 'a/weld-1/fabrication.pdf'
       and durable_artifact_sha256 = repeat('4', 64);
    if v_count <> 1 then
        raise exception 'ASSERT welded writer dropped the durable artifact reference (got %)',
            v_count;
    end if;

    select count(*) into v_count from public.read_welded_review_evidence(
        '11111111-1111-4111-8111-111111111111', 1, 'PKG-WELD-A');
    if v_count <> 0 then
        raise exception 'ASSERT ambiguous welded writer address returned % row(s), expected 0', v_count;
    end if;
end;
$$;

-- ======================================================================================
-- 7b.2 THE WELDED WRITER — refusal and atomic rollback, not only the happy path.
-- ======================================================================================
set local role service_role;
do $$
declare
    v_state text; v_msg text; v_ok boolean := false;
    v_items text;
    v_evidence text;
begin
    v_items := json_build_array(json_build_object(
        'review_package_id', 'PKG-WELD-BADREV',
        'connection_id', null, 'decision', 'CONFIRM',
        'output_status', null, 'verification_status', null,
        'last_processed_revision', 2,
        'blocker_codes', '[]'::json, 'warning_codes', '[]'::json,
        'ai_readings', '{}'::json, 'evidence', '{}'::json,
        'provenance', '{}'::json, 'tasks', '[]'::json,
        'generated_files', '[]'::json))::text;
    v_evidence := json_build_object(
        'project_id', '11111111-1111-4111-8111-111111111111',
        'review_revision', 2,
        'review_package_id', 'PKG-WELD-BADREV',
        'review_instance_id', 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1',
        -- project P1's owner is ...aaa1; ...aaa2 owns P2.
        'reviewer_id', 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa2',
        'artifact_sha256', repeat('4', 64),
        'artifact_size_bytes', 1,
        'artifact_page_count', 1,
        'artifact_bytes_hex', '00',
        'welded_specification', '{}'::json,
        'geometry', '{}'::json,
        'verification_checks',
            '{"geometry":[],"dispatch":[],"drawing":["synthetic"]}'::json,
        'topology', 'T_JOINT_90',
        'generator_version', 'synthetic-1',
        'verifier_version', 'synthetic-1')::text;
    begin
        perform record_connection_review_snapshot_with_welded_evidence(
            '11111111-1111-4111-8111-111111111111', 2, '{}', '[]', 'REVIEW',
            v_items, v_evidence, 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1');
    exception when others then
        get stacked diagnostics v_state = returned_sqlstate, v_msg = message_text;
        v_ok := (v_state = 'P0001'
                 and v_msg like 'WELDED_EVIDENCE_REFUSED_REVIEWER_NOT_PROJECT_OWNER%');
    end;
    if not v_ok then
        raise exception 'ASSERT wrong reviewer was not refused by the welded writer (% / %)',
            v_state, v_msg;
    end if;
end;
$$;
reset role;

-- Inject a failure in the FINAL evidence insert; the delegated snapshot write must roll
-- back with it.
alter table public.welded_review_evidence
    add constraint m67h_fault_injection check (false) not valid;

set local role service_role;
do $$
declare
    v_state text; v_ok boolean := false;
    v_items text;
    v_evidence text;
begin
    v_items := json_build_array(json_build_object(
        'review_package_id', 'PKG-WELD-FAULT',
        'connection_id', null, 'decision', 'CONFIRM',
        'output_status', null, 'verification_status', null,
        'last_processed_revision', 2,
        'blocker_codes', '[]'::json, 'warning_codes', '[]'::json,
        'ai_readings', '{}'::json, 'evidence', '{}'::json,
        'provenance', '{}'::json, 'tasks', '[]'::json,
        'generated_files', '[]'::json))::text;
    v_evidence := json_build_object(
        'project_id', '11111111-1111-4111-8111-111111111111',
        'review_revision', 2,
        'review_package_id', 'PKG-WELD-FAULT',
        'review_instance_id', 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1',
        'reviewer_id', 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1',
        'artifact_sha256', repeat('5', 64),
        'artifact_size_bytes', 1,
        'artifact_page_count', 1,
        'artifact_bytes_hex', '00',
        'welded_specification', '{}'::json,
        'geometry', '{}'::json,
        'verification_checks',
            '{"geometry":[],"dispatch":[],"drawing":["synthetic"]}'::json,
        'topology', 'T_JOINT_90',
        'generator_version', 'synthetic-1',
        'verifier_version', 'synthetic-1')::text;
    begin
        perform record_connection_review_snapshot_with_welded_evidence(
            '11111111-1111-4111-8111-111111111111', 2, '{}', '[]', 'REVIEW',
            v_items, v_evidence, 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1');
    exception when others then
        get stacked diagnostics v_state = returned_sqlstate;
        v_ok := (v_state = '23514');
    end;
    if not v_ok then
        raise exception 'ASSERT welded evidence failure did not raise 23514 (got %)', v_state;
    end if;
end;
$$;
reset role;

alter table public.welded_review_evidence
    drop constraint m67h_fault_injection;

do $$
declare
    v_headers integer;
    v_items integer;
begin
    select count(*) into v_headers from public.connection_review_snapshots
     where review_instance_id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1'
       and project_id = '11111111-1111-4111-8111-111111111111'
       and review_revision = 2;
    select count(*) into v_items from public.connection_review_items
     where review_instance_id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1'
       and project_id = '11111111-1111-4111-8111-111111111111'
       and review_revision = 2;
    if v_headers <> 0 or v_items <> 0 then
        raise exception 'ASSERT welded atomic rollback left % header(s) and % item(s)',
            v_headers, v_items;
    end if;
end;
$$;

-- ======================================================================================
-- 7c. ATOMICITY — a later item failure rolls back the header and the first item.
-- ======================================================================================
set local role service_role;

do $$
declare
    v_state text; v_ok boolean := false;
    v_payload text;
begin
    v_payload := json_build_array(
        json_build_object(
            'review_package_id', 'PKG-ATOMIC-OK',
            'connection_id', null, 'decision', 'CONFIRM',
            'output_status', null, 'verification_status', null,
            'last_processed_revision', 2,
            'blocker_codes', '[]'::json, 'warning_codes', '[]'::json,
            'ai_readings', '{}'::json, 'evidence', '{}'::json,
            'provenance', '{}'::json, 'tasks', '[]'::json,
            'generated_files', '[]'::json),
        json_build_object(
            'review_package_id', 'PKG-ATOMIC-BAD',
            'connection_id', null, 'decision', 'BOGUS',
            'output_status', null, 'verification_status', null,
            'last_processed_revision', 2,
            'blocker_codes', '[]'::json, 'warning_codes', '[]'::json,
            'ai_readings', '{}'::json, 'evidence', '{}'::json,
            'provenance', '{}'::json, 'tasks', '[]'::json,
            'generated_files', '[]'::json)
    )::text;

    begin
        perform record_connection_review_snapshot(
            '11111111-1111-4111-8111-111111111111', 2, '{}', '[]', 'REVIEW',
            v_payload, 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1');
    exception when others then
        get stacked diagnostics v_state = returned_sqlstate;
        v_ok := (v_state = '23514');
    end;
    if not v_ok then
        raise exception 'ASSERT atomic failure did not raise 23514 (got %)', v_state;
    end if;
end;
$$;

reset role;

do $$
declare
    v_headers integer;
    v_items integer;
begin
    select count(*) into v_headers from public.connection_review_snapshots
     where review_instance_id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1'
       and project_id = '11111111-1111-4111-8111-111111111111'
       and review_revision = 2;
    select count(*) into v_items from public.connection_review_items
     where review_instance_id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1'
       and project_id = '11111111-1111-4111-8111-111111111111'
       and review_revision = 2;
    if v_headers <> 0 or v_items <> 0 then
        raise exception 'ASSERT atomic rollback left % header(s) and % item(s)', v_headers, v_items;
    end if;
end;
$$;

-- A named instance from another project is refused before any write.
set local role service_role;
do $$
declare
    v_state text; v_msg text; v_ok boolean := false;
begin
    begin
        perform record_connection_review_snapshot(
            '11111111-1111-4111-8111-111111111111', 2, '{}', '[]', 'REVIEW',
            (select payload from public.m67h_payloads
              where instance_id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1'),
            'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa3');
    exception when others then
        get stacked diagnostics v_state = returned_sqlstate, v_msg = message_text;
        -- P0001 alone is not enough: a writer that skipped the instance/project check and
        -- hit the revision rule would also raise P0001. The named refusal is the contract.
        v_ok := (v_state = 'P0001'
                 and v_msg like 'SNAPSHOT_REFUSED_INSTANCE_NOT_OF_THIS_PROJECT%');
    end;
    if not v_ok then
        raise exception 'ASSERT foreign-project instance was not refused as not-of-project (% / %)',
            v_state, v_msg;
    end if;
end;
$$;
reset role;

-- ======================================================================================
-- 8. APPEND-ONLY AND RLS.
-- ======================================================================================
do $$
declare
    v_state text; v_ok boolean := false;
begin
    begin
        update public.connection_review_items
           set connection_id = 'CHANGED'
         where review_instance_id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1'
           and project_id = '11111111-1111-4111-8111-111111111111'
           and review_revision = 0 and review_package_id = 'PKG-SYNTH-A';
    exception when others then
        get stacked diagnostics v_state = returned_sqlstate;
        v_ok := (v_state = 'P0001');
    end;
    if not v_ok then
        raise exception 'ASSERT append-only UPDATE as owner did not raise P0001 (got %)', v_state;
    end if;
end;
$$;

set local role service_role;
do $$
declare
    v_state text; v_ok boolean := false;
begin
    begin
        update public.connection_review_items set connection_id = 'CHANGED';
    exception when others then
        get stacked diagnostics v_state = returned_sqlstate;
        v_ok := (v_state = '42501');
    end;
    if not v_ok then
        raise exception 'ASSERT service_role UPDATE did not raise 42501 (got %)', v_state;
    end if;
end;
$$;
reset role;

-- Every review table refuses UPDATE and DELETE at the trigger layer for the owner.
do $$
declare
    v_table text;
    v_state text;
    v_ok boolean;
begin
    foreach v_table in array array[
        'connection_review_snapshots', 'connection_review_items',
        'connection_review_item_citations', 'welded_review_evidence'
    ] loop
        v_ok := false;
        begin
            execute format('update public.%I set project_id = project_id', v_table);
        exception when others then
            get stacked diagnostics v_state = returned_sqlstate;
            v_ok := (v_state = 'P0001');
        end;
        if not v_ok then
            raise exception 'ASSERT append-only UPDATE on % did not raise P0001 (got %)',
                v_table, v_state;
        end if;

        v_ok := false;
        begin
            execute format('delete from public.%I', v_table);
        exception when others then
            get stacked diagnostics v_state = returned_sqlstate;
            v_ok := (v_state = 'P0001');
        end;
        if not v_ok then
            raise exception 'ASSERT append-only DELETE on % did not raise P0001 (got %)',
                v_table, v_state;
        end if;
    end loop;
end;
$$;

-- The privilege layer refuses the same operations before the trigger for service_role.
set local role service_role;
do $$
declare
    v_table text;
    v_state text;
    v_ok boolean;
begin
    foreach v_table in array array[
        'connection_review_snapshots', 'connection_review_items',
        'connection_review_item_citations', 'welded_review_evidence'
    ] loop
        v_ok := false;
        begin
            execute format('update public.%I set project_id = project_id', v_table);
        exception when others then
            get stacked diagnostics v_state = returned_sqlstate;
            v_ok := (v_state = '42501');
        end;
        if not v_ok then
            raise exception 'ASSERT service_role UPDATE on % did not raise 42501 (got %)',
                v_table, v_state;
        end if;

        v_ok := false;
        begin
            execute format('delete from public.%I', v_table);
        exception when others then
            get stacked diagnostics v_state = returned_sqlstate;
            v_ok := (v_state = '42501');
        end;
        if not v_ok then
            raise exception 'ASSERT service_role DELETE on % did not raise 42501 (got %)',
                v_table, v_state;
        end if;
    end loop;
end;
$$;
reset role;
create table public.m67h_rls_probe (n integer);
grant insert, select on m67h_rls_probe to anon;
grant select on public.connection_review_snapshots to anon;

set local role anon;
insert into m67h_rls_probe
select count(*) from public.connection_review_snapshots;
reset role;

do $$
declare
    v_count integer;
begin
    select n into v_count from m67h_rls_probe;
    if v_count <> 0 then
        raise exception 'ASSERT RLS policy-less SELECT as anon returned % row(s)', v_count;
    end if;
end;
$$;

-- Everything above is fixture-only. Roll it back so the database returns to its
-- post-migration, empty state.
rollback;

\echo 'M67H ASSERTIONS PASSED'
