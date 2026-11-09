-- M1.0.1 disposable baseline schema. Minimal tables the migration references.
create extension if not exists pgcrypto;

do $$
begin
    if not exists (select 1 from pg_roles where rolname = 'anon') then
        create role anon nologin;
    end if;
    if not exists (select 1 from pg_roles where rolname = 'authenticated') then
        create role authenticated nologin;
    end if;
    if not exists (select 1 from pg_roles where rolname = 'service_role') then
        create role service_role nologin bypassrls;
    end if;
end;
$$;

grant usage on schema public to anon, authenticated, service_role;

create table public.projects (
    id uuid primary key,
    user_id text,
    status text,
    uploaded_file_path text
);

create table public.project_documents (
    id uuid primary key,
    project_id uuid not null references public.projects(id),
    storage_path text,
    file_name text,
    page_count integer,
    content_sha256 text,
    revision_label text
);

create table public.drawing_sets (
    id uuid primary key,
    project_id uuid not null references public.projects(id),
    name text
);

create table public.drawings (
    id uuid primary key,
    drawing_set_id uuid not null references public.drawing_sets(id),
    document_id uuid references public.project_documents(id),
    file_name text,
    page_count integer
);

create table public.page_extraction_captures (
    drawing_id uuid not null references public.drawings(id),
    page_number integer not null,
    payload json not null,
    captured_at timestamptz not null default now(),
    primary key (drawing_id, page_number, captured_at)
);
