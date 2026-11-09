-- ======================================================================================
-- Milestone M67H1 — INSTANCE-QUALIFIED REVIEW KEYS FOR PER-INSTANCE ARTIFACTS.
--
-- ####################################################################################
-- # AUTHORED, NOT APPLIED. No statement in this file has been executed.              #
-- #                                                                                  #
-- # APPLY ORDER (NOT filename order): K1C-1 -> M67H -> THIS FILE.                    #
-- # The K1B draft sorts before M67H but must NEVER run: it drops the live keys while  #
-- # M51A's welded foreign keys still depend on them, and it omits welded evidence.    #
-- # Apply this file alone, after M67H; never `db push`.                               #
-- ####################################################################################
--
-- WHY THIS FILE EXISTS
--
-- M67H stores a durable artifact path and digest on `connection_review_items`. The LIVE
-- keys are still project-scoped:
--
--     connection_review_snapshots  PK (project_id, review_revision)
--     connection_review_items      PK (project_id, review_revision, review_package_id)
--     connection_review_item_citations PK (project_id, review_revision, review_package_id,
--                                            field_name, ordinal)
--     welded_review_evidence       PK (project_id, review_revision, review_package_id)
--
-- `review_instance_id` is a nullable column in all four tables and participates in NO
-- key. A second review instance at the same project/revision/package therefore collides
-- at the SNAPSHOT header first, and at the item second. A separate artifact-reference
-- table cannot fix that: its parent rows cannot exist, so the reference insert is never
-- reached. This file moves the row identity itself.
--
-- WHAT IT DOES
--
--   1. Refuses unless every row already names a review instance and every child row's
--      instance agrees with its parent. It does NOT map, backfill or choose an instance.
--   2. Drops the child foreign keys and the four project-scoped primary keys.
--   3. Sets `review_instance_id NOT NULL` on all four tables.
--   4. Adds instance-qualified primary keys and the unique keys child foreign keys need.
--   5. Re-points every child foreign key, including `welded_review_evidence`, which K1B
--      omitted. Nothing is dropped or rewritten.
--   6. Re-emits the welded-evidence reader so an unnamed three-argument read returns NO
--      rows when two instances share a revision/package, instead of returning both.
--
-- WHAT IT DOES NOT DO
--
--   * No row content change, no backfill, no UPDATE or DELETE.
--   * No GRANT, REVOKE, RLS policy or append-only trigger change. The triggers do not
--     depend on the primary keys; they are asserted present afterwards.
--   * No writer replacement. The 7-argument snapshot writer already inserts
--     `review_instance_id` and already computes revisions per instance; its signature,
--     OID and ACL are untouched.
--   * It does not make a project-scoped NAMED read legitimate. Reads that name no
--     instance still fail closed when more than one instance exists.
--
-- ROLLBACK
--
-- This is a ONE-WAY change once a second-instance row exists: restoring the project-scoped
-- primary keys would require deleting or choosing rows, and the append-only trigger and
-- revoked UPDATE/DELETE privileges forbid that. Before any second-instance row exists it
-- is mechanically reversible by restoring J22's/K1B's predecessor keys in a new file.
-- ======================================================================================

begin;

-- --------------------------------------------------------------------------------------
-- 1. PREFLIGHT — refuse rather than map, guess or partially apply.
-- --------------------------------------------------------------------------------------
do $$
declare
    v_nulls    bigint;
    v_mismatch bigint;
    v_orphan   bigint;
    v_key      text;
begin
    -- M67H's columns must already be live; this file does not add them.
    if not exists (
        select 1 from information_schema.columns
         where table_schema = 'public'
           and table_name = 'connection_review_items'
           and column_name = 'durable_artifact_path'
    ) or not exists (
        select 1 from information_schema.columns
         where table_schema = 'public'
           and table_name = 'connection_review_items'
           and column_name = 'durable_artifact_sha256'
    ) then
        raise exception
            'M67H1_REFUSED_M67H_ABSENT: the durable artifact columns are not present. '
            'Apply M67H first; nothing was applied'
            using errcode = 'P0001';
    end if;

    -- Every table this file keys must exist and carry the instance column.
    if to_regclass('public.connection_review_snapshots') is null
       or to_regclass('public.connection_review_items') is null
       or to_regclass('public.connection_review_item_citations') is null
       or to_regclass('public.welded_review_evidence') is null
       or to_regclass('public.connection_review_instances') is null
       or to_regprocedure(
              'public.read_welded_review_evidence(uuid,integer,text)') is null then
        raise exception
            'M67H1_REFUSED_TABLE_ABSENT: one of the review, citation, welded or instance '
            'tables is absent; this file will not key a partial schema'
            using errcode = 'P0001';
    end if;
    if not exists (
        select 1 from information_schema.columns
         where table_schema = 'public' and table_name = 'connection_review_snapshots'
           and column_name = 'review_instance_id'
    ) or not exists (
        select 1 from information_schema.columns
         where table_schema = 'public' and table_name = 'connection_review_item_citations'
           and column_name = 'review_instance_id'
    ) or not exists (
        select 1 from information_schema.columns
         where table_schema = 'public' and table_name = 'welded_review_evidence'
           and column_name = 'review_instance_id'
    ) then
        raise exception
            'M67H1_REFUSED_INSTANCE_COLUMN_ABSENT: the K1C-1 expand columns are not live '
            'on every keyed table; nothing was applied'
            using errcode = 'P0001';
    end if;

    -- NO NULL INSTANCE IS MAPPED HERE. Mapping is K1C-1's job and needs its own
    -- one-instance guard; this file refuses a row whose picture is unstated.
    select count(*) into v_nulls
      from (
        select review_instance_id from public.connection_review_snapshots
        union all
        select review_instance_id from public.connection_review_items
        union all
        select review_instance_id from public.connection_review_item_citations
        union all
        select review_instance_id from public.welded_review_evidence
      ) as r
     where r.review_instance_id is null;
    if v_nulls <> 0 then
        raise exception
            'M67H1_REFUSED_UNMAPPED_INSTANCE: % row(s) name no review instance. This '
            'file maps nothing; run K1C-1''s guarded mapping to completion first, then '
            're-run this file', v_nulls
            using errcode = 'P0001';
    end if;

    -- An item's instance must be its header's instance.
    select count(*) into v_mismatch
      from public.connection_review_items as item
      join public.connection_review_snapshots as header
        on header.project_id = item.project_id
       and header.review_revision = item.review_revision
     where item.review_instance_id is distinct from header.review_instance_id;
    if v_mismatch <> 0 then
        raise exception
            'M67H1_REFUSED_ITEM_HEADER_INSTANCE: % item row(s) disagree with their '
            'snapshot header about the review instance; nothing was applied', v_mismatch
            using errcode = 'P0001';
    end if;

    -- A citation's instance must be its item's instance.
    select count(*) into v_mismatch
      from public.connection_review_item_citations as citation
      join public.connection_review_items as item
        on item.project_id = citation.project_id
       and item.review_revision = citation.review_revision
       and item.review_package_id = citation.review_package_id
     where citation.review_instance_id is distinct from item.review_instance_id;
    if v_mismatch <> 0 then
        raise exception
            'M67H1_REFUSED_CITATION_ITEM_INSTANCE: % citation row(s) disagree with their '
            'review item about the review instance; nothing was applied', v_mismatch
            using errcode = 'P0001';
    end if;

    -- Welded evidence's instance must be its item's instance.
    select count(*) into v_mismatch
      from public.welded_review_evidence as welded
      join public.connection_review_items as item
        on item.project_id = welded.project_id
       and item.review_revision = welded.review_revision
       and item.review_package_id = welded.review_package_id
     where welded.review_instance_id is distinct from item.review_instance_id;
    if v_mismatch <> 0 then
        raise exception
            'M67H1_REFUSED_WELDED_ITEM_INSTANCE: % welded row(s) disagree with their '
            'review item about the review instance; nothing was applied', v_mismatch
            using errcode = 'P0001';
    end if;

    -- All four instances must belong to the row's project (the new FKs enforce this).
    select count(*) into v_orphan
      from (
        select review_instance_id, project_id from public.connection_review_snapshots
        union all
        select review_instance_id, project_id from public.connection_review_items
        union all
        select review_instance_id, project_id from public.connection_review_item_citations
        union all
        select review_instance_id, project_id from public.welded_review_evidence
      ) as r
     where not exists (
         select 1 from public.connection_review_instances as instance
          where instance.id = r.review_instance_id
            and instance.project_id = r.project_id
     );
    if v_orphan <> 0 then
        raise exception
            'M67H1_REFUSED_UNKNOWN_INSTANCE: % row(s) name an instance that is not of '
            'their project; nothing was applied', v_orphan
            using errcode = 'P0001';
    end if;

    -- Fail closed if the keys are already instance-qualified or unexpectedly different.
    select array_to_string(array_agg(a.attname order by k.ord), ',')
      into v_key
      from pg_index i
      cross join lateral unnest(i.indkey::smallint[]) with ordinality as k(attnum, ord)
      join pg_attribute a on a.attrelid = i.indrelid and a.attnum = k.attnum
     where i.indrelid = 'public.connection_review_snapshots'::regclass and i.indisprimary;
    if v_key is distinct from 'project_id,review_revision' then
        raise exception 'M67H1_REFUSED_SNAPSHOT_KEY: snapshot primary key is %; this file '
            'expects the live project-scoped key and will not guess', v_key
            using errcode = 'P0001';
    end if;
    select array_to_string(array_agg(a.attname order by k.ord), ',')
      into v_key
      from pg_index i
      cross join lateral unnest(i.indkey::smallint[]) with ordinality as k(attnum, ord)
      join pg_attribute a on a.attrelid = i.indrelid and a.attnum = k.attnum
     where i.indrelid = 'public.connection_review_items'::regclass and i.indisprimary;
    if v_key is distinct from 'project_id,review_revision,review_package_id' then
        raise exception 'M67H1_REFUSED_ITEM_KEY: item primary key is %; this file expects '
            'the live project-scoped key and will not guess', v_key
            using errcode = 'P0001';
    end if;
    select array_to_string(array_agg(a.attname order by k.ord), ',')
      into v_key
      from pg_index i
      cross join lateral unnest(i.indkey::smallint[]) with ordinality as k(attnum, ord)
      join pg_attribute a on a.attrelid = i.indrelid and a.attnum = k.attnum
     where i.indrelid = 'public.connection_review_item_citations'::regclass
       and i.indisprimary;
    if v_key is distinct from
            'project_id,review_revision,review_package_id,field_name,ordinal' then
        raise exception 'M67H1_REFUSED_CITATION_KEY: citation primary key is %; this file '
            'expects the live project-scoped key and will not guess', v_key
            using errcode = 'P0001';
    end if;
    select array_to_string(array_agg(a.attname order by k.ord), ',')
      into v_key
      from pg_index i
      cross join lateral unnest(i.indkey::smallint[]) with ordinality as k(attnum, ord)
      join pg_attribute a on a.attrelid = i.indrelid and a.attnum = k.attnum
     where i.indrelid = 'public.welded_review_evidence'::regclass and i.indisprimary;
    if v_key is distinct from 'project_id,review_revision,review_package_id' then
        raise exception 'M67H1_REFUSED_WELDED_KEY: welded primary key is %; this file '
            'expects the live project-scoped key and will not guess', v_key
            using errcode = 'P0001';
    end if;
end $$;

-- Capture table privileges; the postflight asserts they are byte-identical. This file
-- contains no GRANT or REVOKE.
create temporary table m67h1_table_acl on commit drop as
select c.relname::text as table_name, coalesce(c.relacl::text, '') as acl
  from pg_class c
  join pg_namespace n on n.oid = c.relnamespace
 where n.nspname = 'public'
   and c.relname in (
       'connection_review_snapshots', 'connection_review_items',
       'connection_review_item_citations', 'welded_review_evidence');

-- --------------------------------------------------------------------------------------
-- 2. DROP THE CHILD FOREIGN KEYS, THEN THE PROJECT-SCOPED PRIMARY KEYS.
--    Children first: a PK cannot be dropped while a foreign key depends on it.
-- --------------------------------------------------------------------------------------
alter table public.connection_review_item_citations
    drop constraint connection_review_item_citations_item_fkey;

alter table public.welded_review_evidence
    drop constraint welded_review_evidence_item_fkey,
    drop constraint welded_review_evidence_snapshot_fkey;

alter table public.connection_review_items
    drop constraint connection_review_items_snapshot_fkey,
    drop constraint connection_review_items_pkey;

alter table public.connection_review_snapshots
    drop constraint connection_review_snapshots_pkey;

alter table public.connection_review_item_citations
    drop constraint connection_review_item_citations_pkey;

alter table public.welded_review_evidence
    drop constraint welded_review_evidence_pkey;

-- --------------------------------------------------------------------------------------
-- 3. THE INSTANCE BECOMES PART OF EVERY ROW'S IDENTITY.
-- --------------------------------------------------------------------------------------
alter table public.connection_review_snapshots
    alter column review_instance_id set not null;
alter table public.connection_review_items
    alter column review_instance_id set not null;
alter table public.connection_review_item_citations
    alter column review_instance_id set not null;
alter table public.welded_review_evidence
    alter column review_instance_id set not null;

-- --------------------------------------------------------------------------------------
-- 4. INSTANCE-QUALIFIED PRIMARY KEYS AND THE UNIQUES CHILD FKs REFERENCE.
-- --------------------------------------------------------------------------------------
alter table public.connection_review_snapshots
    add constraint connection_review_snapshots_pkey
        primary key (review_instance_id, review_revision),
    add constraint connection_review_snapshots_instance_project_revision_key
        unique (review_instance_id, project_id, review_revision),
    add constraint connection_review_snapshots_instance_fkey
        foreign key (review_instance_id, project_id)
        references public.connection_review_instances (id, project_id) on delete restrict;

alter table public.connection_review_items
    add constraint connection_review_items_pkey
        primary key (review_instance_id, review_revision, review_package_id),
    add constraint connection_review_items_instance_project_revision_package_key
        unique (review_instance_id, project_id, review_revision, review_package_id),
    add constraint connection_review_items_instance_fkey
        foreign key (review_instance_id, project_id)
        references public.connection_review_instances (id, project_id) on delete restrict,
    add constraint connection_review_items_snapshot_fkey
        foreign key (review_instance_id, project_id, review_revision)
        references public.connection_review_snapshots
            (review_instance_id, project_id, review_revision) on delete restrict;

alter table public.connection_review_item_citations
    add constraint connection_review_item_citations_pkey
        primary key (review_instance_id, review_revision, review_package_id,
                     field_name, ordinal),
    add constraint connection_review_item_citations_item_fkey
        foreign key (review_instance_id, project_id, review_revision, review_package_id)
        references public.connection_review_items
            (review_instance_id, project_id, review_revision, review_package_id)
        on delete restrict,
    add constraint connection_review_item_citations_instance_fkey
        foreign key (review_instance_id, project_id)
        references public.connection_review_instances (id, project_id) on delete restrict;

alter table public.welded_review_evidence
    add constraint welded_review_evidence_pkey
        primary key (review_instance_id, review_revision, review_package_id),
    add constraint welded_review_evidence_item_fkey
        foreign key (review_instance_id, project_id, review_revision, review_package_id)
        references public.connection_review_items
            (review_instance_id, project_id, review_revision, review_package_id)
        on delete restrict,
    add constraint welded_review_evidence_snapshot_fkey
        foreign key (review_instance_id, project_id, review_revision)
        references public.connection_review_snapshots
            (review_instance_id, project_id, review_revision) on delete restrict;

-- --------------------------------------------------------------------------------------
-- 5. THE WELDED READER FAILS CLOSED WHEN THE OLD THREE-ARGUMENT ADDRESS IS AMBIGUOUS.
--    The signature, return shape and ACL are unchanged. When two instances share a
--    revision/package, the unnamed address matches two rows; returning both would merge
--    two pictures. It returns NONE instead.
-- --------------------------------------------------------------------------------------
create or replace function public.read_welded_review_evidence(
    p_project_id        uuid,
    p_review_revision   integer,
    p_review_package_id text
)
returns table (
    project_id           uuid,
    review_revision      integer,
    review_package_id    text,
    review_instance_id   uuid,
    reviewer_id          uuid,
    artifact_sha256      text,
    artifact_size_bytes  bigint,
    artifact_page_count  integer,
    artifact_bytes_hex   text,
    welded_specification json,
    geometry             json,
    verification_checks  json,
    topology             text,
    generator_version    text,
    verifier_version     text,
    recorded_at          timestamptz,
    project_owner_id     uuid
)
language sql
stable
security invoker
as $$
    select
        evidence.project_id,
        evidence.review_revision,
        evidence.review_package_id,
        evidence.review_instance_id,
        evidence.reviewer_id,
        evidence.artifact_sha256,
        evidence.artifact_size_bytes,
        evidence.artifact_page_count,
        encode(evidence.artifact_bytes, 'hex'),
        evidence.welded_specification,
        evidence.geometry,
        evidence.verification_checks,
        evidence.topology,
        evidence.generator_version,
        evidence.verifier_version,
        evidence.recorded_at,
        project.user_id
      from public.welded_review_evidence as evidence
      join public.projects as project on project.id = evidence.project_id
     where evidence.project_id = p_project_id
       and evidence.review_revision = p_review_revision
       and evidence.review_package_id = p_review_package_id
       -- M67H1 — the unnamed address is answerable only when exactly one instance
       -- owns it. Two instances means the caller did not state which picture it
       -- wants, and this reader returns no rows rather than both.
       and (select count(distinct other.review_instance_id)
              from public.welded_review_evidence as other
             where other.project_id = p_project_id
               and other.review_revision = p_review_revision
               and other.review_package_id = p_review_package_id) <= 1;
$$;

-- --------------------------------------------------------------------------------------
-- 6. POSTFLIGHT — the keys, nullability, FKs, triggers and privileges are as stated.
-- --------------------------------------------------------------------------------------
do $$
declare
    v_count      integer;
    v_bad        integer;
    v_before     text;
    v_after      text;
begin
    -- NOT NULL on all four.
    select count(*) into v_bad
      from information_schema.columns
     where table_schema = 'public'
       and ((table_name = 'connection_review_snapshots'
             and column_name = 'review_instance_id')
         or (table_name = 'connection_review_items'
             and column_name = 'review_instance_id')
         or (table_name = 'connection_review_item_citations'
             and column_name = 'review_instance_id')
         or (table_name = 'welded_review_evidence'
             and column_name = 'review_instance_id'))
       and is_nullable <> 'NO';
    if v_bad <> 0 then
        raise exception 'M67H1_REFUSED_NOT_NULL: % instance column(s) are still nullable',
            v_bad using errcode = 'P0001';
    end if;

    -- Exactly the four intended instance-qualified primary keys.
    select count(*) into v_count
      from pg_constraint c
      join pg_namespace n on n.oid = c.connamespace
     where n.nspname = 'public'
       and c.contype = 'p'
       and c.conname in (
           'connection_review_snapshots_pkey',
           'connection_review_items_pkey',
           'connection_review_item_citations_pkey',
           'welded_review_evidence_pkey');
    if v_count <> 4 then
        raise exception 'M67H1_REFUSED_PRIMARY_KEYS: % of 4 instance-qualified primary '
            'keys exist', v_count using errcode = 'P0001';
    end if;

    -- Every re-pointed child FK exists.
    select count(*) into v_count
      from pg_constraint c
      join pg_namespace n on n.oid = c.connamespace
     where n.nspname = 'public'
       and c.contype = 'f'
       and c.conname in (
           'connection_review_snapshots_instance_fkey',
           'connection_review_items_instance_fkey',
           'connection_review_items_snapshot_fkey',
           'connection_review_item_citations_item_fkey',
           'connection_review_item_citations_instance_fkey',
           'welded_review_evidence_item_fkey',
           'welded_review_evidence_snapshot_fkey');
    if v_count <> 7 then
        raise exception 'M67H1_REFUSED_FOREIGN_KEYS: % of 7 re-pointed foreign keys exist',
            v_count using errcode = 'P0001';
    end if;

    -- Append-only and ownership triggers survive the key move untouched.
    select count(*) into v_count
      from pg_trigger t
      join pg_class c on c.oid = t.tgrelid
      join pg_namespace n on n.oid = c.relnamespace
     where n.nspname = 'public'
       and not t.tgisinternal
       and t.tgname in (
           'connection_review_snapshots_append_only',
           'connection_review_items_append_only',
           'connection_review_item_citations_append_only',
           'connection_review_item_citations_ownership',
           'welded_review_evidence_append_only');
    if v_count <> 5 then
        raise exception 'M67H1_REFUSED_TRIGGERS: % of 5 append-only/ownership triggers exist',
            v_count using errcode = 'P0001';
    end if;

    -- Table privileges are byte-identical.
    for v_before, v_after in
        select captured.acl, coalesce(c.relacl::text, '')
          from m67h1_table_acl as captured
          join pg_class c on c.relname = captured.table_name
          join pg_namespace n on n.oid = c.relnamespace
         where n.nspname = 'public'
           and c.relkind = 'r'
    loop
        if v_before is distinct from v_after then
            raise exception 'M67H1_REFUSED_ACL_CHANGED: a table privilege changed; the '
                'transaction is rolled back' using errcode = 'P0001';
        end if;
    end loop;
end $$;

commit;

notify pgrst, 'reload schema';
