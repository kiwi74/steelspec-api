-- ======================================================================================
-- Milestone K1B — qualifying the three review tables by review instance.
--
-- ####################################################################################
-- # DO NOT APPLY THIS FILE WITHOUT THE WRITER DECISION.                          #
-- #                                                                              #
-- # The target keys below put `review_instance_id` in every primary key, which   #
-- # makes it NOT NULL, which makes BOTH existing writer RPCs LITERALLY           #
-- # IMPOSSIBLE: neither takes an instance parameter and neither inserts the      #
-- # column. Applying this file alone leaves `record_connection_review_snapshot`  #
-- # and `record_connection_review_citations` raising 23502 on every call, and    #
-- # with them the opening route and the resolve route.                           #
-- #                                                                              #
-- # The writer adaptation is deliberately NOT in this file. See the header       #
-- # section "THE WRITER PROBLEM" below — it is stated, measured, and left for    #
-- # the reviewer to decide, not silently folded in.                              #
-- ####################################################################################
--
-- WHAT THIS FILE IS
--
-- The database half of the review-instance architecture: after it, a review chain is
-- keyed by the EVIDENCE PICTURE it belongs to as well as by its revision, so a historical
-- instance's rev 0 / RP-0001 and a future selected-lineage instance's rev 0 / RP-0001 are
-- two different rows rather than one collision.
--
-- K1A created `connection_review_instances` and filled it with one row per recorded chain.
-- K1B is what makes the three review tables point at it.
--
-- WHAT IT DOES NOT CHANGE
--
--  * No row's CONTENT. Not a revision number, not a package id, not a decision, not a
--    provenance label, not an evidence digest, not a task, not a citation. The one value
--    written to any existing row is the new identity column, and it is derived from the
--    row's own `project_id` and from nothing else.
--  * No J21 semantic. The revision gap rule, the package-continuity rule, the
--    `SNAPSHOT_REFUSED_*` vocabulary, the evidence digest, the evidence-run list and the
--    append-only rule are all exactly as they were; the two trigger FUNCTIONS are not even
--    touched — only their triggers are lifted and put back, inside one transaction.
--  * No RLS, no policy, no grant. These tables' privileges are unchanged.
--
-- THE APPEND-ONLY PROBLEM, AND WHY IT IS NOT A PROBLEM HERE
--
-- All three tables carry `before delete or update` triggers that fire for every role, and
-- `service_role` has UPDATE revoked. So the row that has to be written — the existing row
-- that must receive its instance — cannot be written while they are in place.
--
-- They are therefore dropped and recreated AROUND the mapping, and the safety of that is
-- not a hope: PostgreSQL DDL is transactional. The drop, the update and the create are one
-- transaction, and the drop takes an ACCESS EXCLUSIVE lock on each table, so no other
-- session can observe or write during the window — a concurrent writer waits, and either
-- the whole migration commits or the triggers were never gone. The FUNCTIONS are not
-- redefined; the triggers are put back with their original names, their original events
-- and their original functions, and the migration asserts at the end that all three exist
-- again. A refusal anywhere in the file rolls all of it back, triggers included.
--
-- THE WRITER PROBLEM
--
-- `record_connection_review_snapshot(p_project_id, p_review_revision, p_evidence_identity,
-- p_evidence_run_ids, p_project_status, p_items)` inserts
-- `(project_id, review_revision, evidence_identity, evidence_run_ids, project_status)`.
-- `record_connection_review_citations(p_project_id, p_review_revision,
-- p_review_package_id, p_citations)` inserts `(project_id, review_revision,
-- review_package_id, ...)`. Neither names an instance, and neither can be given one by
-- anything this file contains.
--
-- This file therefore does NOT touch either RPC. That is a deliberate stop, not an
-- omission: repairing them means changing a database function's SIGNATURE and the four
-- `params` dictionaries that call it in `app/engineering_data/connection_review_repository.py`,
-- and a migration that quietly rewrote a writer's interface would be deciding an
-- application contract from inside a schema change. The decision, and the exact change it
-- requires, are stated in the K1B report and belong to the reviewer.
--
-- WHAT IT ADDS, AND WHY EVERY KEY IS SHAPED THE WAY IT IS
--
-- `review_instance_id` is added to all three tables, mapped to the project's own historical
-- instance, and made NOT NULL. It is NOT NULL because it is in every primary key, and it
-- is in every primary key because that is the entire point: the old keys could not tell
-- two evidence pictures apart.
--
--   snapshots      primary key (review_instance_id, review_revision)
--   items          primary key (review_instance_id, review_revision, review_package_id)
--   citations      primary key (review_instance_id, review_revision, review_package_id,
--                              field_name, ordinal)
--
-- `project_id` STAYS on all three. It is not a leftover: it is what lets every child carry
-- a composite foreign key that pins it to the SAME project as its instance, which is the
-- difference between "the row says this is project X's" and "the database refuses the row
-- unless it is".
--
-- THE FOREIGN KEYS, AND THE TWO EXTRA UNIQUE KEYS THEY REQUIRE
--
--   instances      (id, project_id)                                — created by K1A
--   snapshots      (review_instance_id, project_id) -> instances
--   items          (review_instance_id, project_id) -> instances
--                  (review_instance_id, project_id, review_revision) -> snapshots
--   citations      (review_instance_id, project_id) -> instances
--                  (review_instance_id, project_id, review_revision, review_package_id)
--                      -> items
--
-- All five are `on delete restrict`, matching the rule the review tables already keep: a
-- review records a human decision, and a cascade would let a project deletion destroy the
-- only copy of it silently.
--
-- The last two foreign keys reference THREE and FOUR columns, and PostgreSQL will only
-- accept a reference to a key it can see — so each needs a unique key on exactly those
-- columns, and each gets one:
--
--   connection_review_snapshots_instance_project_key  unique (review_instance_id, project_id, review_revision)
--   connection_review_items_instance_project_key      unique (review_instance_id, project_id, review_revision, review_package_id)
--
-- Both are REDUNDANT: `project_id` is already functionally determined by
-- `review_instance_id` (through the instance foreign key), so neither excludes a row the
-- primary key does not already exclude. They are added anyway, and deliberately, because
-- the alternative is a weaker thing: without them the two child foreign keys would have to
-- drop `project_id` and rely on transitivity — items and snapshots each pinned to the same
-- instance, therefore to the same project — which is true, but is an argument rather than a
-- constraint. The reviewer may prefer the transitive form and the two indexes it saves;
-- that is a stated choice, not an oversight.
--
-- THE MAPPING RULE
--
-- `project_id -> connection_review_instances.project_id`, and nothing else. NOT the
-- document's selected lineage, not the latest reading, not the evidence, not the L14 run.
-- The registry already holds one historical instance per chain, so the mapping is a pure
-- projection of the row's own project.
--
-- The migration FAILS CLOSED, before it writes anything, if:
--   * a project has review rows and NO instance  -> nothing to map it to;
--   * a project has review rows and MORE THAN ONE instance -> the mapping would be a
--     choice, and the row does not state which picture it belongs to. (Unreachable today:
--     K1A created exactly one per chain. It becomes reachable the moment a second instance
--     exists, which is precisely why it is a refusal now and not a comment.)
--   * after the update, any row is still unmapped, or the mapped counts differ from the
--     recorded counts.
--
-- EXECUTION STATE
--
-- AUTHORED AND NOT APPLIED. This file was written as the K1B design for review, and no
-- statement in it has been executed against any database. See the block at the top of
-- this header for the condition on applying it.
-- ======================================================================================

begin;

-- --------------------------------------------------------------------------------------
-- 1. The identity column, nullable to begin with — it cannot be NOT NULL before it has a
--    value, and the value comes from a mapping that has not run yet.
-- --------------------------------------------------------------------------------------
alter table public.connection_review_snapshots
    add column if not exists review_instance_id uuid;
alter table public.connection_review_items
    add column if not exists review_instance_id uuid;
alter table public.connection_review_item_citations
    add column if not exists review_instance_id uuid;

-- --------------------------------------------------------------------------------------
-- 2. THE GUARD, before a single row or trigger is touched: every project that has review
--    rows must have exactly one instance to map to. A refusal here leaves the tables, the
--    triggers and the row contents exactly as they were.
-- --------------------------------------------------------------------------------------
do $$
declare
    v_unmappable uuid;
    v_instances  integer;
begin
    select t.project_id, count(i.id)
      into v_unmappable, v_instances
      from (
            select project_id from public.connection_review_snapshots
            union
            select project_id from public.connection_review_items
            union
            select project_id from public.connection_review_item_citations
           ) as t
      left join public.connection_review_instances as i on i.project_id = t.project_id
     group by t.project_id
    having count(i.id) <> 1
     limit 1;

    if v_unmappable is not null then
        raise exception
            'K1B_REFUSED_UNMAPPABLE_CHAIN: project % has review rows and % matching '
            'connection-review instance(s). A review row is mapped to the instance of its '
            'own project and to nothing else, so zero instances means there is nothing to '
            'map it to and more than one means which picture it belongs to is not stated '
            'by the row. Neither is chosen here, and nothing was written',
            v_unmappable, v_instances
            using errcode = 'P0001';
    end if;
end;
$$;

-- --------------------------------------------------------------------------------------
-- 3. Lift the three append-only triggers. Only these three; the two trigger FUNCTIONS are
--    not redefined. Transactional DDL plus the ACCESS EXCLUSIVE lock these take means no
--    other session can see or use the gap.
-- --------------------------------------------------------------------------------------
drop trigger connection_review_snapshots_append_only on public.connection_review_snapshots;
drop trigger connection_review_items_append_only on public.connection_review_items;
drop trigger connection_review_item_citations_append_only on public.connection_review_item_citations;

-- --------------------------------------------------------------------------------------
-- 4. The mapping. A pure projection of each row's own project_id; no content column is
--    named on either side, so no other value can change.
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
-- 5. Every row mapped, and mapped to the same picture as its parent. The first check is
--    "no row was missed"; the second is "no citation disagrees with the item it hangs
--    from", which cannot be true today and is asserted rather than assumed.
-- --------------------------------------------------------------------------------------
do $$
declare
    v_unmapped integer;
begin
    select count(*) into v_unmapped
      from public.connection_review_snapshots where review_instance_id is null;
    if v_unmapped <> 0 then
        raise exception 'K1B_REFUSED_PARTIAL_MAPPING: % snapshot row(s) unmapped', v_unmapped
            using errcode = 'P0001';
    end if;

    select count(*) into v_unmapped
      from public.connection_review_items where review_instance_id is null;
    if v_unmapped <> 0 then
        raise exception 'K1B_REFUSED_PARTIAL_MAPPING: % item row(s) unmapped', v_unmapped
            using errcode = 'P0001';
    end if;

    select count(*) into v_unmapped
      from public.connection_review_item_citations where review_instance_id is null;
    if v_unmapped <> 0 then
        raise exception 'K1B_REFUSED_PARTIAL_MAPPING: % citation row(s) unmapped', v_unmapped
            using errcode = 'P0001';
    end if;

    -- A citation and the item it hangs from must name the same instance. They are mapped
    -- from the same project column, so this holds by construction; it is checked because
    -- "by construction" is a property of this file and not of the database.
    select count(*) into v_unmapped
      from public.connection_review_item_citations as citation
      join public.connection_review_items as item
        on item.project_id = citation.project_id
       and item.review_revision = citation.review_revision
       and item.review_package_id = citation.review_package_id
     where item.review_instance_id <> citation.review_instance_id;
    if v_unmapped <> 0 then
        raise exception
            'K1B_REFUSED_MIXED_INSTANCE: % citation(s) name an instance their item does not',
            v_unmapped
            using errcode = 'P0001';
    end if;
end;
$$;

-- --------------------------------------------------------------------------------------
-- 6. NOT NULL. Forced by the primary keys below, and stated here rather than left to the
--    key to imply.
-- --------------------------------------------------------------------------------------
alter table public.connection_review_snapshots
    alter column review_instance_id set not null;
alter table public.connection_review_items
    alter column review_instance_id set not null;
alter table public.connection_review_item_citations
    alter column review_instance_id set not null;

-- --------------------------------------------------------------------------------------
-- 7. The keys. Dependent child foreign keys first, then the primary keys they reference,
--    then everything back in its instance-qualified form.
-- --------------------------------------------------------------------------------------
alter table public.connection_review_item_citations
    drop constraint connection_review_item_citations_item_fkey;
alter table public.connection_review_items
    drop constraint connection_review_items_snapshot_fkey;

alter table public.connection_review_snapshots
    drop constraint connection_review_snapshots_pkey;
alter table public.connection_review_items
    drop constraint connection_review_items_pkey;
alter table public.connection_review_item_citations
    drop constraint connection_review_item_citations_pkey;

alter table public.connection_review_snapshots
    add constraint connection_review_snapshots_pkey
        primary key (review_instance_id, review_revision),
    add constraint connection_review_snapshots_instance_project_key
        unique (review_instance_id, project_id, review_revision),
    add constraint connection_review_snapshots_instance_fkey
        foreign key (review_instance_id, project_id)
        references public.connection_review_instances (id, project_id)
        on delete restrict;

alter table public.connection_review_items
    add constraint connection_review_items_pkey
        primary key (review_instance_id, review_revision, review_package_id),
    add constraint connection_review_items_instance_project_key
        unique (review_instance_id, project_id, review_revision, review_package_id),
    add constraint connection_review_items_instance_fkey
        foreign key (review_instance_id, project_id)
        references public.connection_review_instances (id, project_id)
        on delete restrict,
    add constraint connection_review_items_snapshot_fkey
        foreign key (review_instance_id, project_id, review_revision)
        references public.connection_review_snapshots
            (review_instance_id, project_id, review_revision)
        on delete restrict;

alter table public.connection_review_item_citations
    add constraint connection_review_item_citations_pkey
        primary key (review_instance_id, review_revision, review_package_id, field_name,
                     ordinal),
    add constraint connection_review_item_citations_instance_fkey
        foreign key (review_instance_id, project_id)
        references public.connection_review_instances (id, project_id)
        on delete restrict,
    add constraint connection_review_item_citations_item_fkey
        foreign key (review_instance_id, project_id, review_revision, review_package_id)
        references public.connection_review_items
            (review_instance_id, project_id, review_revision, review_package_id)
        on delete restrict;

-- --------------------------------------------------------------------------------------
-- 8. Put the append-only triggers back, exactly. Same names, same events, same functions —
--    the functions themselves were never replaced.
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

-- --------------------------------------------------------------------------------------
-- 9. The triggers are back, and the append-only property is a database fact again rather
--    than something this file remembered to do. Asserted, because the whole safety of the
--    lift-and-replace above rests on it.
-- --------------------------------------------------------------------------------------
do $$
declare
    v_restored integer;
begin
    select count(*) into v_restored
      from pg_trigger as firing_trigger
      join pg_class as owning_table on owning_table.oid = firing_trigger.tgrelid
      join pg_namespace as owning_schema on owning_schema.oid = owning_table.relnamespace
     where owning_schema.nspname = 'public'
       and not firing_trigger.tgisinternal
       and firing_trigger.tgname in (
            'connection_review_snapshots_append_only',
            'connection_review_items_append_only',
            'connection_review_item_citations_append_only'
       );

    if v_restored <> 3 then
        raise exception
            'K1B_REFUSED_TRIGGER_NOT_RESTORED: % of 3 append-only trigger(s) are present; '
            'a recorded review revision must never be rewritable, and this migration does '
            'not commit without them', v_restored
            using errcode = 'P0001';
    end if;
end;
$$;

commit;

-- The REST surface caches the schema; without this it keeps describing the three tables as
-- they were (the J8B, J22, J61, J66, L19 and K1A headers record the same step).
notify pgrst, 'reload schema';
