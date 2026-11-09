-- ======================================================================================
-- P4 harness — MINIMAL SCHEMA AND SYNTHETIC FIXTURES.
--
-- This is the J61 shape of `public.project_documents`, reduced to what the P4 migration and
-- its tests need:
--
--   * the original single-column supersession FK, so "it is retained untouched" has
--     something to retain and inspect;
--   * the existing self-reference CHECK, likewise;
--   * a `selected_drawing_id` column and a marker trigger named exactly as the production
--     trigger, so P4's "do not disturb it" claim is testable;
--   * `page_count`, so the unrelated-column update test (P4.14) uses an existing column
--     rather than inventing one.
--
-- EVERY IDENTIFIER IS INVENTED. No real project, document or user id appears here.
-- ======================================================================================

\set ON_ERROR_STOP on

-- The disposable guard. Role creation is CLUSTER-wide and is not undone by dropping a
-- database, so a casual `psql -f` against the wrong target is not harmless. The variable is
-- set in the SAME psql invocation as this file; it is not a security boundary (anyone who
-- knows the name can set it), only a way to make casual execution deliberate.
do $$
begin
    if coalesce(current_setting('steelspec_p4.disposable', true), '') <> 'yes' then
        raise exception
            'REFUSED_NOT_A_DISPOSABLE_TARGET: this file creates cluster-wide roles and a '
            'schema, and runs only against the P4 disposable container. Set the guard in the '
            'same session: psql -c "set steelspec_p4.disposable = ''yes''" -f -'
            using errcode = 'P0001';
    end if;
end;
$$;

-- The roles the migration's revokes name. A vanilla postgres image has none of them.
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

create table public.projects (
    id uuid primary key default gen_random_uuid()
);

create table public.project_documents (
    id                     uuid primary key default gen_random_uuid(),
    project_id             uuid not null references public.projects(id) on delete restrict,
    file_name              text not null,
    page_count             integer,
    -- The original single-column supersession FK, exactly as J61 created it.
    supersedes_document_id uuid references public.project_documents(id) on delete restrict,
    selected_drawing_id    uuid,
    -- The existing self-reference CHECK, exactly as J61 created it.
    constraint project_documents_supersedes_self_check
        check (supersedes_document_id is null or supersedes_document_id <> id)
);

-- The marker trigger: P4 must install its own triggers without dropping or replacing this.
create or replace function public.project_document_selected_lineage_guard()
returns trigger
language plpgsql
as $$
begin
    return new;
end;
$$;

create trigger project_document_selected_lineage_guard
    before insert or update of selected_drawing_id
    on public.project_documents
    for each row
    execute function public.project_document_selected_lineage_guard();

-- Fixtures. Two projects for the cross-project tests, a third empty project for the
-- depth-chain test so it cannot interfere with the others.
insert into public.projects (id) values
    ('00000000-0000-4000-8000-000000000001'),
    ('00000000-0000-4000-8000-000000000002'),
    ('00000000-0000-4000-8000-000000000003');

insert into public.project_documents (id, project_id, file_name, page_count) values
    ('00000000-0000-4000-8000-0000000000a1',
     '00000000-0000-4000-8000-000000000001', 'SYNTHETIC-A.pdf', 1),
    ('00000000-0000-4000-8000-0000000000b1',
     '00000000-0000-4000-8000-000000000001', 'SYNTHETIC-B.pdf', 1),
    ('00000000-0000-4000-8000-0000000000c1',
     '00000000-0000-4000-8000-000000000001', 'SYNTHETIC-C.pdf', 1),
    ('00000000-0000-4000-8000-0000000000a2',
     '00000000-0000-4000-8000-000000000002', 'SYNTHETIC-X.pdf', 1),
    ('00000000-0000-4000-8000-0000000000b2',
     '00000000-0000-4000-8000-000000000002', 'SYNTHETIC-Y.pdf', 1);

select 'fixtures' as section,
       (select count(*) from public.projects)         as projects,
       (select count(*) from public.project_documents) as documents,
       (select count(*) from public.project_documents
         where supersedes_document_id is not null)    as edges;
