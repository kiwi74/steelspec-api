-- ======================================================================================
-- Milestone K1C-1 — EXPAND. The instance column, its backfill, and writers that accept an
-- instance without requiring one.
--
-- ####################################################################################
-- # EXPAND STEP. NOT APPLIED. Applying this file is safe on its own and changes no    #
-- # behaviour the deployed application can observe — that is the property the whole   #
-- # rollout rests on, and it is proved by the compatibility gate in the deployment    #
-- # plan, not asserted here.                                                          #
-- #                                                                                   #
-- # The CONTRACT step (NOT NULL, instance-qualified primary keys, and the removal of  #
-- # the transition default below) is a LATER migration, and it must not be applied    #
-- # until every caller names its instance. K1B's file is that contract step; it is    #
-- # superseded by this one and must not be applied first.                             #
-- ####################################################################################
--
-- WHY THIS FILE EXISTS INSTEAD OF K1B
--
-- K1B authored the whole qualification as one step: add the column, map it, make it NOT
-- NULL, and replace the primary keys. Its own audit found that this is not a rollout but
-- an outage — both writer RPCs insert into those tables without naming an instance, so the
-- moment the keys move, every write fails with 23502 and the opening and resolve routes go
-- down. Option C (coordinated) replaces it with the standard three steps, of which this is
-- the first.
--
-- WHAT THIS STEP DOES
--
--   1. Adds `review_instance_id` to the three review tables — NULLABLE, with no key change.
--   2. Maps every existing row to its own project's instance, using the same
--      `project_id -> connection_review_instances.project_id` rule K1B used and no other.
--   3. Replaces both writer RPCs with versions that take an OPTIONAL instance. A call
--      that names one uses it; a call that does not is resolved to the project's own
--      single instance, and REFUSED if the project has none or more than one.
--
-- WHAT IT DOES NOT DO, AND WHY THAT IS THE POINT
--
-- No primary key moves. No foreign key moves. No column becomes NOT NULL. No reader
-- changes. The deployed application calls both RPCs with exactly the arguments it calls
-- them with today, and those calls keep working because the new instance parameter
-- defaults. That is the compatibility claim, and it is checkable in one line: the old call
-- shape is still a valid call.
--
-- WHY THE TRANSITION DEFAULT IS NOT "SILENT INFERENCE"
--
-- It resolves from `project_id` — the row's OWN project — and never from
-- `project_documents.selected_drawing_id`, from a lineage, from recency, or from evidence.
-- It is refused outright when the project has more than one instance, so it can never
-- choose between two evidence pictures; today exactly one project has any instance at all,
-- and every project has at most one. It exists only for the window between this step and
-- the application step, and the contract step removes it.
--
-- WHY THE TRIGGERS MOVE AND WHY THAT IS SAFE
--
-- The mapping is an UPDATE against three tables whose append-only triggers fire for every
-- role and refuse every UPDATE. The triggers are lifted, the rows are mapped, and the
-- triggers are put back — all inside this transaction. PostgreSQL DDL is transactional and
-- the drops take ACCESS EXCLUSIVE on each table, so no other session can observe or use
-- the gap: a concurrent writer waits, and either the whole file commits or the triggers
-- were never gone. The trigger FUNCTIONS are not redefined, and the migration refuses to
-- commit unless all three triggers are present again.
--
-- A NOTE ON `lock table` BELOW
--
-- The mapping is only correct while a project has at most one instance. The guard checks
-- that, but a check is not a lock: a concurrent INSERT into the registry between the guard
-- and the mapping would let a row be mapped to either of two instances, and the result
-- would be arbitrary rather than wrong-looking. The registry is therefore locked for the
-- duration, which costs nothing (nothing writes to it in production yet) and closes the
-- window rather than narrowing it. K1B had the check without the lock; this file has both.
-- ======================================================================================

begin;

-- --------------------------------------------------------------------------------------
-- 1. The column. Nullable, no default, no key change.
-- --------------------------------------------------------------------------------------
alter table public.connection_review_snapshots
    add column if not exists review_instance_id uuid;
alter table public.connection_review_items
    add column if not exists review_instance_id uuid;
alter table public.connection_review_item_citations
    add column if not exists review_instance_id uuid;

-- --------------------------------------------------------------------------------------
-- 2. Hold the registry still while the mapping runs. See the header.
-- --------------------------------------------------------------------------------------
lock table public.connection_review_instances in share row exclusive mode;

-- --------------------------------------------------------------------------------------
-- 3. The guard: every project with review rows must have exactly one instance to map to.
--    Runs before the triggers are lifted and before any row is written.
-- --------------------------------------------------------------------------------------
do $$
declare
    v_unmappable uuid;
    v_instances  integer;
begin
    select t.project_id, count(instance.id)
      into v_unmappable, v_instances
      from (
            select project_id from public.connection_review_snapshots
            union
            select project_id from public.connection_review_items
            union
            select project_id from public.connection_review_item_citations
           ) as t
      left join public.connection_review_instances as instance
             on instance.project_id = t.project_id
     group by t.project_id
    having count(instance.id) <> 1
     limit 1;

    if v_unmappable is not null then
        raise exception
            'K1C_REFUSED_UNMAPPABLE_CHAIN: project % has review rows and % matching '
            'connection-review instance(s). A review row is mapped to the instance of its '
            'own project and to nothing else; zero means there is nothing to map it to and '
            'more than one means which picture it belongs to is not stated by the row. '
            'Neither is chosen here, and nothing was written',
            v_unmappable, v_instances
            using errcode = 'P0001';
    end if;
end;
$$;

-- --------------------------------------------------------------------------------------
-- 4. Lift the three append-only triggers — only these three, and only their triggers.
-- --------------------------------------------------------------------------------------
drop trigger connection_review_snapshots_append_only on public.connection_review_snapshots;
drop trigger connection_review_items_append_only on public.connection_review_items;
drop trigger connection_review_item_citations_append_only on public.connection_review_item_citations;

-- --------------------------------------------------------------------------------------
-- 5. The mapping. The only column written is the new one.
-- --------------------------------------------------------------------------------------
update public.connection_review_snapshots as recorded
   set review_instance_id = instance.id
  from public.connection_review_instances as instance
 where instance.project_id = recorded.project_id;

update public.connection_review_items as recorded
   set review_instance_id = instance.id
  from public.connection_review_instances as instance
 where instance.project_id = recorded.project_id;

update public.connection_review_item_citations as recorded
   set review_instance_id = instance.id
  from public.connection_review_instances as instance
 where instance.project_id = recorded.project_id;

-- --------------------------------------------------------------------------------------
-- 6. Every row mapped, and no citation disagreeing with the item it hangs from.
-- --------------------------------------------------------------------------------------
do $$
declare
    v_unmapped integer;
begin
    select count(*) into v_unmapped
      from public.connection_review_snapshots where review_instance_id is null;
    if v_unmapped <> 0 then
        raise exception 'K1C_REFUSED_PARTIAL_MAPPING: % snapshot row(s) unmapped', v_unmapped
            using errcode = 'P0001';
    end if;

    select count(*) into v_unmapped
      from public.connection_review_items where review_instance_id is null;
    if v_unmapped <> 0 then
        raise exception 'K1C_REFUSED_PARTIAL_MAPPING: % item row(s) unmapped', v_unmapped
            using errcode = 'P0001';
    end if;

    select count(*) into v_unmapped
      from public.connection_review_item_citations where review_instance_id is null;
    if v_unmapped <> 0 then
        raise exception 'K1C_REFUSED_PARTIAL_MAPPING: % citation row(s) unmapped', v_unmapped
            using errcode = 'P0001';
    end if;

    select count(*) into v_unmapped
      from public.connection_review_item_citations as citation
      join public.connection_review_items as item
        on item.project_id = citation.project_id
       and item.review_revision = citation.review_revision
       and item.review_package_id = citation.review_package_id
     where item.review_instance_id is distinct from citation.review_instance_id;
    if v_unmapped <> 0 then
        raise exception
            'K1C_REFUSED_MIXED_INSTANCE: % citation(s) name an instance their item does not',
            v_unmapped
            using errcode = 'P0001';
    end if;
end;
$$;

-- --------------------------------------------------------------------------------------
-- 7. Put the append-only triggers back, exactly, and refuse to commit without them.
-- --------------------------------------------------------------------------------------
create trigger connection_review_snapshots_append_only
    before update or delete on public.connection_review_snapshots
    for each row execute function public.connection_review_append_only();

create trigger connection_review_items_append_only
    before update or delete on public.connection_review_items
    for each row execute function public.connection_review_append_only();

create trigger connection_review_item_citations_append_only
    before update or delete on public.connection_review_item_citations
    for each row execute function public.connection_review_citation_append_only();

do $$
declare
    v_restored integer;
begin
    -- Counted per TABLE as well as by name, because a trigger name is unique per table and
    -- not per database: a stray trigger of the same name elsewhere would satisfy a
    -- name-only count while leaving one of these three tables unprotected.
    select count(*) into v_restored
      from pg_trigger as firing_trigger
      join pg_class as owning_table on owning_table.oid = firing_trigger.tgrelid
      join pg_namespace as owning_schema on owning_schema.oid = owning_table.relnamespace
     where owning_schema.nspname = 'public'
       and not firing_trigger.tgisinternal
       and (owning_table.relname, firing_trigger.tgname) in (
            ('connection_review_snapshots', 'connection_review_snapshots_append_only'),
            ('connection_review_items', 'connection_review_items_append_only'),
            ('connection_review_item_citations',
             'connection_review_item_citations_append_only')
       )
       and firing_trigger.tgenabled = 'O';

    if v_restored <> 3 then
        raise exception
            'K1C_REFUSED_TRIGGER_NOT_RESTORED: % of 3 append-only trigger(s) are present '
            'and enabled; a recorded review revision must never be rewritable, and this '
            'migration does not commit without them', v_restored
            using errcode = 'P0001';
    end if;
end;
$$;

-- --------------------------------------------------------------------------------------
-- 8. The writers. The old signature is DROPPED first, deliberately: `create or replace`
--    with an added parameter would create a SECOND overload rather than replacing this
--    one, and PostgREST cannot choose between two candidates for the same name.
--
--    Everything else in both bodies is the body that is live today, with the instance
--    added to the key it checks and to the rows it writes. The revision rule, the package
--    continuity rule, the advisory lock and the citation loop are unchanged.
-- --------------------------------------------------------------------------------------
drop function public.record_connection_review_snapshot(uuid, integer, text, text, text, text);
drop function public.record_connection_review_citations(uuid, integer, text, text);

create function public.record_connection_review_snapshot(
    p_project_id         uuid,
    p_review_revision    integer,
    p_evidence_identity  text,
    p_evidence_run_ids   text,
    p_project_status     text,
    p_items              text,
    p_review_instance_id uuid default null
)
returns void
language plpgsql
as $$
declare
    v_instance   uuid;
    v_candidates integer;
    v_expected   integer;
    v_item       json;
begin
    -- Serialise writers on one project, exactly as before. The lock stays PROJECT-scoped
    -- through the transition: it is a superset of the instance-scoped lock the design
    -- eventually wants, so it can only be more conservative than today, never less.
    perform pg_advisory_xact_lock(hashtextextended(p_project_id::text, 0));

    if p_review_instance_id is null then
        select count(*), (array_agg(instance.id))[1]
          into v_candidates, v_instance
          from public.connection_review_instances as instance
         where instance.project_id = p_project_id;

        if v_candidates <> 1 then
            raise exception
                'SNAPSHOT_REFUSED_INSTANCE_UNRESOLVED: project % has % connection-review '
                'instance(s) and this call named none. Which evidence picture the revision '
                'belongs to is not stated by the call, and it is not chosen here',
                p_project_id, v_candidates
                using errcode = 'P0001';
        end if;
    else
        select instance.id into v_instance
          from public.connection_review_instances as instance
         where instance.id = p_review_instance_id
           and instance.project_id = p_project_id;

        if v_instance is null then
            raise exception
                'SNAPSHOT_REFUSED_INSTANCE_NOT_OF_THIS_PROJECT: instance % is not an '
                'instance of project %, so this revision is not recorded against it',
                p_review_instance_id, p_project_id
                using errcode = 'P0001';
        end if;
    end if;

    -- The revision rule, against THIS INSTANCE's own chain. It is per-instance now, not
    -- per-project: two instances of one project each begin at revision 0, and a
    -- project-scoped maximum would refuse the second one's first revision.
    select coalesce(max(snapshot.review_revision) + 1, 0)
      into v_expected
      from public.connection_review_snapshots as snapshot
     where snapshot.review_instance_id = v_instance;

    if p_review_revision <> v_expected then
        raise exception
            'SNAPSHOT_REFUSED_REVISION_GAP: instance % records revision(s) up to %; '
            'revision % was offered, and a recorded revision is never overwritten',
            v_instance, v_expected - 1, p_review_revision
            using errcode = 'P0001';
    end if;

    insert into public.connection_review_snapshots
        (review_instance_id, project_id, review_revision, evidence_identity,
         evidence_run_ids, project_status)
    values
        (v_instance, p_project_id, p_review_revision, p_evidence_identity::json,
         p_evidence_run_ids::json, p_project_status);

    for v_item in select * from json_array_elements(p_items::json) loop
        insert into public.connection_review_items
            (review_instance_id, project_id, review_revision, review_package_id,
             connection_id, decision, output_status, verification_status,
             last_processed_revision, blocker_codes, warning_codes, ai_readings,
             evidence, provenance, tasks, generated_files)
        values
            (v_instance,
             p_project_id,
             p_review_revision,
             v_item->>'review_package_id',
             v_item->>'connection_id',
             v_item->>'decision',
             v_item->>'output_status',
             v_item->>'verification_status',
             (v_item->>'last_processed_revision')::integer,
             v_item->'blocker_codes',
             v_item->'warning_codes',
             v_item->'ai_readings',
             v_item->'evidence',
             v_item->'provenance',
             v_item->'tasks',
             v_item->'generated_files');
    end loop;
end;
$$;

create function public.record_connection_review_citations(
    p_project_id         uuid,
    p_review_revision    integer,
    p_review_package_id  text,
    p_citations          text,
    p_review_instance_id uuid default null
)
returns void
language plpgsql
as $$
declare
    v_instance   uuid;
    v_candidates integer;
    v_citation   json;
begin
    if p_review_instance_id is null then
        select count(*), (array_agg(instance.id))[1]
          into v_candidates, v_instance
          from public.connection_review_instances as instance
         where instance.project_id = p_project_id;

        if v_candidates <> 1 then
            raise exception
                'CITATION_REFUSED_INSTANCE_UNRESOLVED: project % has % connection-review '
                'instance(s) and this call named none',
                p_project_id, v_candidates
                using errcode = 'P0001';
        end if;
    else
        select instance.id into v_instance
          from public.connection_review_instances as instance
         where instance.id = p_review_instance_id
           and instance.project_id = p_project_id;

        if v_instance is null then
            raise exception
                'CITATION_REFUSED_INSTANCE_NOT_OF_THIS_PROJECT: instance % is not an '
                'instance of project %', p_review_instance_id, p_project_id
                using errcode = 'P0001';
        end if;
    end if;

    -- The item must belong to THIS instance. The composite item foreign key enforces this
    -- once the keys are instance-qualified; until then this is the only thing that does,
    -- and a citation filed against another picture's item is exactly the confusion the
    -- instance column exists to make impossible.
    if not exists (
        select 1 from public.connection_review_items as item
         where item.review_instance_id = v_instance
           and item.project_id = p_project_id
           and item.review_revision = p_review_revision
           and item.review_package_id = p_review_package_id
    ) then
        raise exception
            'CITATION_REFUSED_ITEM_NOT_OF_THIS_INSTANCE: instance % records no item % at '
            'revision %, so a citation is not filed against one',
            v_instance, p_review_package_id, p_review_revision
            using errcode = 'P0001';
    end if;

    for v_citation in select * from json_array_elements(p_citations::json) loop
        insert into public.connection_review_item_citations
            (review_instance_id, project_id, review_revision, review_package_id, field_name,
             ordinal, citation_kind, document_id, drawing_id, page_number, analysis_run_id,
             annotation_x, annotation_y, extractor_version, anchor)
        values
            (v_instance,
             p_project_id,
             p_review_revision,
             p_review_package_id,
             v_citation->>'field_name',
             (v_citation->>'ordinal')::integer,
             v_citation->>'citation_kind',
             (v_citation->>'document_id')::uuid,
             (v_citation->>'drawing_id')::uuid,
             (v_citation->>'page_number')::integer,
             (v_citation->>'analysis_run_id')::uuid,
             (v_citation->>'annotation_x')::numeric,
             (v_citation->>'annotation_y')::numeric,
             v_citation->>'extractor_version',
             v_citation->'anchor');
    end loop;
end;
$$;

-- --------------------------------------------------------------------------------------
-- 9. Privileges for the two NEW functions.
--
--    A freshly created function is EXECUTE-able by PUBLIC, and the dropped originals had
--    that revoked from them. Recreating the writers without restating the revoke would
--    hand both to anon and authenticated — a regression, not a detail.
-- --------------------------------------------------------------------------------------
revoke all on function public.record_connection_review_snapshot(
    uuid, integer, text, text, text, text, uuid) from public, anon, authenticated;
revoke all on function public.record_connection_review_citations(
    uuid, integer, text, text, uuid) from public, anon, authenticated;

grant execute on function public.record_connection_review_snapshot(
    uuid, integer, text, text, text, text, uuid) to service_role;
grant execute on function public.record_connection_review_citations(
    uuid, integer, text, text, uuid) to service_role;

commit;

-- The REST surface caches both the schema and the function list; without this it keeps
-- offering the old signatures (the J8B, J22, J61, J66, L19 and K1A headers record the same
-- step for the same reason).
notify pgrst, 'reload schema';
