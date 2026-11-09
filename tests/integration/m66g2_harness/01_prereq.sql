-- M66G3 — prerequisite schema faithful to the relevant LIVE SteelSpec relationships.
--
-- The live drawing ownership path is:
--     drawings.drawing_set_id -> drawing_sets.id -> drawing_sets.project_id
-- `public.drawings` has NO project_id. This schema deliberately reproduces that shape so
-- the M66F guard is tested against the real relationship, not an invented one.
--
-- Only the columns and constraints the guard reads are modelled; unrelated columns,
-- defaults and RLS on these upstream tables are omitted. `steel_members.mark` and
-- `section_name_raw` are nullable, as live.
\set ON_ERROR_STOP on
begin;

create role service_role nologin bypassrls;
create role anon nologin;
create role authenticated nologin;

create table public.projects (
    id uuid primary key,
    user_id uuid not null
);

create table public.project_documents (
    id uuid primary key,
    project_id uuid not null references public.projects(id),
    content_sha256 text
);

create table public.drawing_sets (
    id uuid primary key,
    project_id uuid not null references public.projects(id) on delete cascade,
    name text
);

-- Live `drawings` carries drawing_set_id and document_id, and NO project_id.
create table public.drawings (
    id uuid primary key,
    drawing_set_id uuid not null references public.drawing_sets(id) on delete cascade,
    document_id uuid references public.project_documents(id) on delete restrict,
    file_name text not null,
    storage_path text not null,
    page_count integer,
    drawing_number text,
    revision text
);

create table public.steel_sections (
    name text primary key,
    family text not null,
    depth numeric,
    flange_width numeric,
    flange_thickness numeric,
    web_thickness numeric,
    weight_per_metre numeric,
    catalogue_version text
);

-- The persisted member's mark column is `mark`; it is nullable live.
create table public.steel_members (
    id uuid primary key,
    project_id uuid not null references public.projects(id),
    mark text,
    section_name text,
    section_name_raw text,
    section_family text,
    source_drawing_id uuid references public.drawings(id),
    source_page integer,
    created_at timestamptz not null default now()
);

insert into public.projects (id, user_id) values
 ('11111111-1111-4111-8111-111111111111','aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'),
 ('11111111-1111-4111-8111-111111111112','aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaab');

insert into public.project_documents (id, project_id, content_sha256) values
 ('33333333-3333-4333-8333-333333333333','11111111-1111-4111-8111-111111111111',repeat('a',64)),
 ('33333333-3333-4333-8333-333333333334','11111111-1111-4111-8111-111111111112',repeat('b',64));

insert into public.drawing_sets (id, project_id, name) values
 ('55555555-5555-4555-8555-555555555551','11111111-1111-4111-8111-111111111111','P1 set'),
 ('55555555-5555-4555-8555-555555555552','11111111-1111-4111-8111-111111111112','P2 set');

insert into public.drawings
 (id, drawing_set_id, document_id, file_name, storage_path, drawing_number, revision) values
 ('22222222-2222-4222-8222-222222222222','55555555-5555-4555-8555-555555555551','33333333-3333-4333-8333-333333333333','001.pdf','p1/001.pdf','001','A'),
 ('22222222-2222-4222-8222-222222222223','55555555-5555-4555-8555-555555555551','33333333-3333-4333-8333-333333333333','002.pdf','p1/002.pdf','002','A'),
 ('22222222-2222-4222-8222-222222222224','55555555-5555-4555-8555-555555555552','33333333-3333-4333-8333-333333333334','001.pdf','p2/001.pdf','001','A');

insert into public.steel_sections
 (name, family, depth, flange_width, flange_thickness, web_thickness, weight_per_metre, catalogue_version)
values
 ('250UC72.9','UC',254.0,254.0,14.2,8.6,72.9,'fixture-v1'),
 ('310UB40.4','UB',304.0,165.0,10.2,6.1,40.4,'fixture-v1');

insert into public.steel_members
 (id, project_id, mark, section_name_raw, source_drawing_id, created_at) values
 ('44444444-4444-4444-8444-444444444444','11111111-1111-4111-8111-111111111111','005','310UB40','22222222-2222-4222-8222-222222222222','2026-10-20T00:00:01Z'),
 ('44444444-4444-4444-8444-444444444445','11111111-1111-4111-8111-111111111111','005','310UB40','22222222-2222-4222-8222-222222222223','2026-10-20T00:00:02Z'),
 ('44444444-4444-4444-8444-444444444446','11111111-1111-4111-8111-111111111112','007','310UB40','22222222-2222-4222-8222-222222222224','2026-10-20T00:00:03Z'),
 ('44444444-4444-4444-8444-444444444447','11111111-1111-4111-8111-111111111111','006','310UB40','22222222-2222-4222-8222-222222222222','2026-10-20T00:00:04Z'),
 ('44444444-4444-4444-8444-444444444448','11111111-1111-4111-8111-111111111111','LEG','310UB40','22222222-2222-4222-8222-222222222222','2026-10-20T00:00:05Z'),
 ('44444444-4444-4444-8444-444444444449','11111111-1111-4111-8111-111111111111','009','310UB40','22222222-2222-4222-8222-222222222222','2026-10-20T00:00:06Z');

commit;
