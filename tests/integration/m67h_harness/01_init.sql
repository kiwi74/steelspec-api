-- ======================================================================================
-- M67H disposable PostgreSQL — 01 INIT (prerequisite schema and synthetic fixtures).
--
-- This file is applied BEFORE the migration chain. It creates only the objects the
-- migrations name but no repository migration creates from a bare cluster:
--   * the Supabase roles the migrations grant/revoke,
--   * projects (with user_id, read by the welded writer),
--   * drawing_sets / drawings (the ownership path; drawings has NO project_id and J61
--     adds document_id),
--   * analysis_runs (the FK target shared by J23 and J28).
--
-- It creates NO review table. Those are created by J22/J66/M51A, so the harness tests
-- the real DDL rather than a fabricated schema.
--
-- Runs only under psql with PGOPTIONS carrying the disposable guard. The guard is a
-- session variable, not an authorization boundary; the container identity is.
-- ======================================================================================
\set ON_ERROR_STOP on

do $$
begin
    if coalesce(current_setting('steelspec_m67h.disposable', true), '') <> 'yes' then
        raise exception
            'REFUSED_NOT_A_DISPOSABLE_TARGET: this file creates cluster-wide roles and '
            'tables; run it only through the M67H harness, which sets the guard in '
            'PGOPTIONS' using errcode = 'P0001';
    end if;
end;
$$;

-- --------------------------------------------------------------------------------------
-- 1. ROLES (cluster-wide; this is a fresh disposable container).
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
end;
$$;

grant usage on schema public to service_role, anon, authenticated;

-- --------------------------------------------------------------------------------------
-- 2. UPSTREAM SCHEMA — the shapes the migrations statically read or reference.
-- --------------------------------------------------------------------------------------
create table public.projects (
    id      uuid primary key,
    user_id uuid not null
);

create table public.drawing_sets (
    id         uuid primary key,
    project_id uuid not null references public.projects(id) on delete restrict,
    name       text
);

-- Live `drawings` carries drawing_set_id and (after J61) document_id; it has NO project_id.
-- J61's backfill statically reads storage_path, file_name, page_count and uploaded_at, so
-- those columns must exist even though there are no review rows yet.
create table public.drawings (
    id             uuid primary key,
    drawing_set_id uuid not null references public.drawing_sets(id) on delete restrict,
    file_name      text not null,
    storage_path   text not null,
    page_count     integer,
    uploaded_at    timestamptz
);

create table public.analysis_runs (
    id uuid primary key
);

-- The review/citation writers read these as SECURITY INVOKER.
grant select on public.projects, public.drawing_sets, public.drawings,
    public.analysis_runs to service_role;

-- --------------------------------------------------------------------------------------
-- 3. SYNTHETIC FIXTURES (invented; no real project identifier).
-- --------------------------------------------------------------------------------------
insert into public.projects (id, user_id) values
    ('11111111-1111-4111-8111-111111111111', 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1'),
    ('11111111-1111-4111-8111-111111111112', 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa2');

insert into public.drawing_sets (id, project_id, name) values
    ('22222222-2222-4222-8222-222222222221',
     '11111111-1111-4111-8111-111111111111', 'SYNTHETIC P1 SET'),
    ('22222222-2222-4222-8222-222222222222',
     '11111111-1111-4111-8111-111111111112', 'SYNTHETIC P2 SET');

insert into public.drawings
    (id, drawing_set_id, file_name, storage_path, page_count, uploaded_at) values
    ('33333333-3333-4333-8333-333333333331',
     '22222222-2222-4222-8222-222222222221',
     'synthetic-001.pdf', 'synthetic/p1/001.pdf', 1, '2026-10-21T00:00:01Z'),
    ('33333333-3333-4333-8333-333333333332',
     '22222222-2222-4222-8222-222222222221',
     'synthetic-002.pdf', 'synthetic/p1/002.pdf', 1, '2026-10-21T00:00:02Z'),
    ('33333333-3333-4333-8333-333333333333',
     '22222222-2222-4222-8222-222222222222',
     'synthetic-003.pdf', 'synthetic/p2/001.pdf', 1, '2026-10-21T00:00:03Z');

insert into public.analysis_runs (id) values
    ('44444444-4444-4444-8444-444444444441'),
    ('44444444-4444-4444-8444-444444444442');

select 'init' as section,
       (select count(*) from public.projects) as projects,
       (select count(*) from public.drawings) as drawings,
       (select count(*) from public.analysis_runs) as runs;
