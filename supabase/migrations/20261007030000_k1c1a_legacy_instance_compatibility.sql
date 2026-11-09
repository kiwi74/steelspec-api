-- ######################################################################################
-- # RETIRED — SUPERSEDED BY K2. NEVER APPLY THIS FILE.                                  #
-- #                                                                                     #
-- # K2 (20261008000000_k2_atomic_first_review_instance.sql) is APPLIED and verified    #
-- # live. It answers the same zero-instance defect differently: it creates the first   #
-- # instance atomically with revision 0, and it never writes a NULL-instance row.      #
-- #                                                                                     #
-- # This file was never applied. Applying it now — by `db query --file`, by `db push`, #
-- # or by pasting it — would `create or replace` record_connection_review_snapshot     #
-- # with the older K1C-1A body and silently REPLACE the live K2 snapshot writer: the   #
-- # atomic first-instance creation and SNAPSHOT_REFUSED_CHAIN_WITHOUT_INSTANCE would   #
-- # be gone, and NULL-instance revisions would start being recorded. Its timestamp     #
-- # sorts before K2's, so nothing about the filename says it is obsolete.              #
-- #                                                                                     #
-- # It is retained, unmodified below this notice, as part of the record: the K1C-1A    #
-- # design and its tests are still read as history, and the migration registry pins   #
-- # name this file. Retention is NOT a pending application.                            #
-- ######################################################################################
--
-- ======================================================================================
-- Milestone K1C-1A — LEGACY COMPATIBILITY AMENDMENT to the two expanded writer RPCs.
--
-- ####################################################################################
-- # DESIGN ONLY. NOT APPLIED. No statement in this file has been executed.           #
-- #                                                                                   #
-- # K1C-1 IS APPLIED and stays applied. This file replaces two function BODIES and   #
-- # touches nothing else: no table, no column, no row, no privilege, no trigger, no   #
-- # index, no RPC signature.                                                          #
-- ####################################################################################
--
-- THE DEFECT THIS CORRECTS
--
-- K1C-1 taught both writers to resolve a review instance, and made the resolution refuse
-- whenever the project did not have EXACTLY ONE instance:
--
--     if v_candidates <> 1 then raise exception 'SNAPSHOT_REFUSED_INSTANCE_UNRESOLVED' ...
--
-- That is too strict, and the K1C-1 compatibility probe proved it against live data: FOUR
-- projects have persisted readings and NO instance, so a call that named no instance — the
-- exact call shape the deployed application sends — began refusing where it previously
-- recorded revision 0. Twenty-seven projects have no chain at all; four of them can
-- actually reconstruct, and for those four `POST /open` now fails.
--
-- Zero instances is not ambiguity. There is no picture to get wrong: the project has no
-- instance, so the revision is recorded with NO instance, which is precisely what the
-- column's NULL means — "recorded before an instance existed for this project". Ambiguity
-- is the case where there are two or more and nothing states which one is meant.
--
-- THE RULE, IN FULL
--
--     instances for the project   what the writer does
--     --------------------------  --------------------------------------------------
--     0                           v_instance stays NULL; the row is written with a NULL
--                                 identity, exactly as before instances existed. No
--                                 instance is created, no lineage is inferred, and no
--                                 candidate is chosen — there are none.
--     1                           that instance is used, as K1C-1 already did.
--     2 or more                   REFUSED. No ordering, no first, no latest, no recency,
--                                 no evidence, no selected_drawing_id. The call did not
--                                 say which picture it meant and this file will not guess.
--
-- NULL-SAFE REVISION SEMANTICS, AND THE PROJECT FILTER THAT COMES WITH IT
--
-- The revision chain is read with
--
--     where snapshot.project_id = p_project_id
--       and snapshot.review_instance_id is not distinct from v_instance
--
-- Two changes, and both are load-bearing:
--
--   * `is not distinct from` rather than `=`. Under `=` a NULL instance matches NOTHING,
--     so a legacy chain would compute an expected revision of 0 forever and could never
--     advance past revision 0 — its second revision would be refused as a gap. Under
--     `is not distinct from` NULL matches NULL, and a legacy chain advances exactly as it
--     did before instances existed.
--
--   * `project_id = p_project_id`, which K1C-1's check did not carry. For a NAMED instance
--     it is redundant (an instance belongs to one project). For a NULL instance it is the
--     only thing that keeps the chain scoped: without it, `is not distinct from NULL` would
--     take the maximum revision across EVERY project's legacy chain, and two projects
--     recording their first revision would collide.
--
-- WHAT IS DELIBERATELY UNCHANGED
--
-- The refusal codes, the revision-gap rule and its message, the advisory lock, the
-- package-continuity silence, the citation loop, the item-existence check (NULL-safed, see
-- below), the signatures, and the privileges. `create or replace function` with an
-- identical signature replaces in place — same function, same OID, same ACL — so no
-- overload is introduced and no grant has to be restated. This file contains no GRANT and
-- no REVOKE, so it cannot change a privilege.
--
-- ONE MORE NULL-SAFE COMPARISON THE CITATION WRITER NEEDS
--
-- K1C-1's citation writer checks that the item a citation hangs from belongs to the
-- resolved instance, with `item.review_instance_id = v_instance`. Under the legacy path
-- v_instance is NULL, and `= NULL` matches nothing — so every legacy citation would be
-- refused as "not of this instance". That check therefore uses `is not distinct from` too.
-- Without it, the zero-instance case would be restored for snapshots and still broken for
-- citations.
-- ======================================================================================

begin;

create or replace function public.record_connection_review_snapshot(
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
    perform pg_advisory_xact_lock(hashtextextended(p_project_id::text, 0));

    if p_review_instance_id is null then
        select count(*), (array_agg(instance.id))[1]
          into v_candidates, v_instance
          from public.connection_review_instances as instance
         where instance.project_id = p_project_id;

        -- TWO OR MORE is the ambiguity: the call named none and the project has more than
        -- one evidence picture, so which one the revision belongs to is unstated.
        if v_candidates > 1 then
            raise exception
                'SNAPSHOT_REFUSED_INSTANCE_UNRESOLVED: project % has % connection-review '
                'instances and this call named none. Which evidence picture the revision '
                'belongs to is not stated by the call, and it is not chosen here',
                p_project_id, v_candidates
                using errcode = 'P0001';
        end if;

        -- ZERO instances leaves v_instance NULL — the legacy write. Nothing is created,
        -- nothing is inferred, and no candidate is chosen because there are none.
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

    select coalesce(max(snapshot.review_revision) + 1, 0)
      into v_expected
      from public.connection_review_snapshots as snapshot
     where snapshot.project_id = p_project_id
       and snapshot.review_instance_id is not distinct from v_instance;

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

create or replace function public.record_connection_review_citations(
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

        if v_candidates > 1 then
            raise exception
                'CITATION_REFUSED_INSTANCE_UNRESOLVED: project % has % connection-review '
                'instances and this call named none',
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

    -- NULL-safe, for the same reason the revision chain is: under the legacy path
    -- v_instance is NULL, and `= NULL` would refuse every legacy citation.
    if not exists (
        select 1 from public.connection_review_items as item
         where item.review_instance_id is not distinct from v_instance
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

commit;

-- The body changed, so the cached description of it must be dropped.
notify pgrst, 'reload schema';
