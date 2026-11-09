-- ======================================================================================
-- Stage 8B harness — THE MINIMAL SCHEMA AND SYNTHETIC FIXTURES.
--
-- Everything here exists because the migration under review names it, and nothing else does.
-- The migration's own dependencies were read out of the file rather than assumed:
--
--   * `public.project_documents(id, project_id)`  — the document-ownership trigger reads it
--   * `public.connection_review_instances(id, project_id, …)` with `unique (id, project_id)`
--     — the composite foreign key's target; K1A created that key and left it unused
--   * `public.projects(id)`                        — the instance's own project reference
--   * roles `service_role`, `anon`, `authenticated` — named by the migration's grants and
--     revokes, and ABSENT from a vanilla postgres image
--
-- NOT applied to any shared database. Every identifier below is invented for this harness;
-- the real Sarsfield project id appears nowhere in this directory.
-- ======================================================================================

\set ON_ERROR_STOP on

-- --------------------------------------------------------------------------------------
-- 0. THE DISPOSABLE GUARD. This file creates ROLES, TABLES and ROWS. Role creation is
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
            'schema, and it runs only against the Stage 8B disposable container. Set the '
            'guard in the same session:  psql -c "set steelspec_8b.disposable = ''yes''" -f -'
            using errcode = 'P0001';
    end if;
end;
$$;


-- --------------------------------------------------------------------------------------
-- 1. THE SUPABASE ROLES THE MIGRATION ASSUMES.
--
--    A vanilla `postgres:16` has none of them, so the migration's grants and revokes would
--    fail with "role does not exist" before any of its security properties could be checked.
--
--    `service_role` carries BYPASSRLS, modelling Supabase: without it, a SELECT against a
--    table with RLS enabled and ZERO policies returns nothing, and the read path this
--    repository relies on would appear broken. Whether the DEPLOYED `service_role` really
--    carries it is a live check, not something this harness can establish.
-- --------------------------------------------------------------------------------------
do $$
begin
    if not exists (select 1 from pg_roles where rolname = 'service_role') then
        create role service_role nologin bypassrls;
    end if;
    if not exists (select 1 from pg_roles where rolname = 'anon') then
        create role anon nologin;
    end if;
    if not exists (select 1 from pg_roles where rolname = 'authenticated') then
        create role authenticated nologin;
    end if;
end
$$;

-- --------------------------------------------------------------------------------------
-- 2. THE MINIMAL SCHEMA. Columns only where the migration or its constraints need them.
-- --------------------------------------------------------------------------------------
create table public.projects (
    id uuid primary key default gen_random_uuid()
);

create table public.project_documents (
    id         uuid primary key default gen_random_uuid(),
    project_id uuid not null references public.projects(id) on delete restrict,
    file_name  text not null
    -- Deliberately NO `unique (id, project_id)`: J61 does not have one, which is exactly why
    -- the migration enforces document ownership with a trigger rather than a composite key.
    -- If this harness added that key, it would be testing a schema the migration was not
    -- written against.
);

create table public.connection_review_instances (
    id                   uuid primary key default gen_random_uuid(),
    project_id           uuid not null references public.projects(id) on delete restrict,
    selected_document_id uuid references public.project_documents(id),
    selected_drawing_id  uuid,
    selected_drawing_set_id uuid,
    evidence_run_ids     json not null default '[]'::json,
    created_at           timestamptz not null default now(),
    -- K1A's key: created and left unused, so a composite foreign key could be added later.
    -- The Stage 8B migration's instance-side ownership constraint depends on it.
    constraint connection_review_instances_id_project_key unique (id, project_id)
);

-- --------------------------------------------------------------------------------------
-- 3. SYNTHETIC FIXTURES. One project, two documents, two instances — all invented.
--
--    The ids are fixed rather than generated so that a scenario can name them, and so a
--    reader can see at a glance that none of them is a real project's. There is no Sarsfield
--    identifier here, and none may be added.
--
--    The legacy instance carries NULL lineage ON PURPOSE: that is the state the coexistence
--    decision exists to resolve, and a fixture with a document already named would test a
--    scenario the migration was not written for.
-- --------------------------------------------------------------------------------------
insert into public.projects (id) values
    ('00000000-0000-4000-8000-000000000001');

insert into public.project_documents (id, project_id, file_name) values
    ('00000000-0000-4000-8000-0000000000d1',
     '00000000-0000-4000-8000-000000000001', 'SYNTHETIC-ASSY.pdf'),
    ('00000000-0000-4000-8000-0000000000d2',
     '00000000-0000-4000-8000-000000000001', 'SYNTHETIC-OTHER.pdf');

insert into public.connection_review_instances
    (id, project_id, selected_document_id, evidence_run_ids)
values
    -- the LEGACY instance: its picture is unstated, which is the whole point
    ('00000000-0000-4000-8000-0000000000e1',
     '00000000-0000-4000-8000-000000000001', null, '["synthetic-run-legacy"]'::json);

-- --------------------------------------------------------------------------------------
-- 4. A SECOND PROJECT, for the cross-project rejection scenario.
--
--    A decision must not be able to link this project's instance to the other project's
--    document. The composite foreign key is what refuses it, and this fixture is what gives
--    that refusal something to refuse.
-- --------------------------------------------------------------------------------------
insert into public.projects (id) values
    ('00000000-0000-4000-8000-000000000002');

insert into public.project_documents (id, project_id, file_name) values
    ('00000000-0000-4000-8000-0000000000d3',
     '00000000-0000-4000-8000-000000000002', 'SYNTHETIC-OTHER-PROJECT.pdf');

-- --------------------------------------------------------------------------------------
-- 5. WHAT THIS FILE DOES NOT DO
--
--    It creates no coexistence decision. The migration's table is empty after this file, and
--    every scenario starts from that state — which is the state the real project is in.
-- --------------------------------------------------------------------------------------
select 'fixtures' as section,
       (select count(*) from public.projects) as projects,
       (select count(*) from public.project_documents) as documents,
       (select count(*) from public.connection_review_instances) as instances;
