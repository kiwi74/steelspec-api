-- ======================================================================================
-- Milestone K2 — ATOMIC FIRST REVIEW-INSTANCE CREATION in the snapshot writer.
--
-- ####################################################################################
-- # NOT APPLIED. No statement in this file has been executed.                         #
-- #                                                                                   #
-- # K1C-1 IS APPLIED and stays applied. K1C-1A and K1B are NOT applied and this file  #
-- # does not depend on either: its body is K1C-1's LIVE body with one branch changed. #
-- # Apply THIS FILE ALONE (never `db push`, which would also push K1B and K1C-1A).    #
-- ####################################################################################
--
-- THE DEFECT THIS CORRECTS
--
-- K1C-1's snapshot writer resolves the instance of a call that names none, and refuses
-- unless the project has EXACTLY ONE. A NEW project has none, so its first review —
-- revision 0 — cannot be recorded at all: nothing else in the system creates an instance.
--
-- K1C-1A answered that by writing the revision with a NULL instance. That is NOT done here.
-- A NULL-instance row is a row whose evidence picture is unstated, and every one written
-- would have to be mapped later. Instead, a genuinely empty review chain gets its instance
-- created at the moment its first revision is recorded, in the same transaction.
--
-- THE RULE, IN FULL (a call that names NO instance)
--
--     instances   recorded revisions   what the writer does
--     ---------   ------------------   ---------------------------------------------------
--     0           0                    revision 0 only: create ONE instance carrying this
--                                      call's own evidence_run_ids, and record revision 0
--                                      against it. Any other revision: REVISION_GAP.
--     0           1 or more            REFUSED (SNAPSHOT_REFUSED_CHAIN_WITHOUT_INSTANCE).
--                                      No instance is created, nothing is backfilled, and
--                                      no recorded row is touched.
--     1           any                  that instance is used, as K1C-1 already does. No
--                                      second instance is created.
--     2 or more   any                  REFUSED as ambiguous, as K1C-1 already does.
--
-- A call that NAMES an instance is unchanged: the instance must belong to the project, and
-- it is never replaced by another.
--
-- WHY "ZERO RECORDED REVISIONS" IS CHECKED, AND NOT ONLY "ZERO INSTANCES"
--
-- The review keys are still project-scoped — `(project_id, review_revision)` on the header
-- and `(project_id, review_revision, review_package_id)` on the item — and this file does
-- not move them. A project with recorded revisions and no instance is a chain whose picture
-- was never stated; creating an instance for it now would assert one after the fact. So
-- creation is allowed only where there is NO chain at all. The check reads the header table
-- only: an item cannot exist without its header (J22's foreign key), so an empty header is
-- an empty chain.
--
-- WHAT THE NEW INSTANCE CARRIES
--
-- `project_id` and `evidence_run_ids` — the call's own, the same value the header row it is
-- created for records. The three selection columns are left NULL, exactly as K1A left them
-- for every historical instance: nothing in this call names a lineage, and the document's
-- mutable selection is never read here.
--
-- WHY THIS IS ATOMIC
--
-- The creation sits AFTER the existing project advisory lock and inside the same function
-- body as the header and item inserts, so it is one transaction: if any later statement
-- refuses, the instance is rolled back with everything else. Concurrent first writers of
-- one project serialise on that lock; the second sees the first's committed instance and
-- takes the one-instance path (or refuses on the revision rule). No second lock is added
-- and nothing is created from the application.
--
-- WHAT IS DELIBERATELY UNCHANGED
--
-- The signature (so `create or replace` replaces in place: same function, same ACL — this
-- file contains no GRANT and no REVOKE), the advisory lock, the explicit-instance check, the
-- multiple-instance refusal, the revision-gap rule against the instance's own chain, the
-- header and item inserts, and the citation writer, which is not redefined here. No table,
-- column, key, trigger, policy or privilege is touched.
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

        if v_candidates = 0 then
            -- A chain already recorded without an instance is not a new chain. Refused;
            -- nothing is created and nothing recorded is touched.
            if exists (
                select 1 from public.connection_review_snapshots as snapshot
                 where snapshot.project_id = p_project_id
            ) then
                raise exception
                    'SNAPSHOT_REFUSED_CHAIN_WITHOUT_INSTANCE: project % has recorded review '
                    'revision(s) and no connection-review instance. Which evidence picture '
                    'they belong to was never stated, and it is not stated after the fact '
                    'here; no instance was created',
                    p_project_id
                    using errcode = 'P0001';
            end if;

            -- Only revision 0 begins a chain.
            if p_review_revision <> 0 then
                raise exception
                    'SNAPSHOT_REFUSED_REVISION_GAP: project % records no revision; '
                    'revision % was offered, and a review chain begins at revision 0',
                    p_project_id, p_review_revision
                    using errcode = 'P0001';
            end if;

            -- The genuinely empty chain: its one instance is created here, inside this
            -- transaction and under the lock above. No lineage is named.
            insert into public.connection_review_instances (project_id, evidence_run_ids)
            values (p_project_id, p_evidence_run_ids::json)
            returning id into v_instance;
        elsif v_candidates > 1 then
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

    -- Unreachable by the branches above; stated so that a revision is never recorded with
    -- no instance, whatever a later edit to them does.
    if v_instance is null then
        raise exception
            'SNAPSHOT_REFUSED_INSTANCE_UNRESOLVED: project % resolved no connection-review '
            'instance, and a revision is never recorded without one',
            p_project_id
            using errcode = 'P0001';
    end if;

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

commit;

-- The body changed, so the cached description of it must be dropped.
notify pgrst, 'reload schema';
