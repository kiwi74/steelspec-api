-- ======================================================================================
-- Milestone M65 — WELDED REVIEW EVIDENCE FOR BOTH SUPPORTED TOPOLOGIES.
--
-- ####################################################################################
-- # PREPARED FOR REVIEW ONLY. Nothing in this file has been executed against any     #
-- # database. Applying it is a separate, credentialed operator decision. Do NOT     #
-- # apply it with `db push`.                                                        #
-- ####################################################################################
--
-- WHY THIS MIGRATION
-- ==================
-- The applied M51A table CHECK and writer RPC accept only topology = 'T_JOINT_90'.
-- M64 implemented a second welded topology, 'SHS_PFC_TEE'. The evidence record itself is
-- topology-agnostic JSON, so the smallest schema change is:
--
--   1. replace the table's closed topology CHECK with the two implemented values;
--   2. replace ONLY the writer's topology guard with the same closed set.
--
-- The writer's signature, delegated snapshot-write call, identity/reviewer/instance checks,
-- hash/byte/page checks, JSON key-presence check, atomic evidence insert, SECURITY INVOKER
-- behaviour, revoke/grant, append-only trigger, RLS and foreign keys are unchanged from the
-- live M52D body. M51A and M52D are never edited.
--
-- MEANING
-- =======
-- The row's `welded_specification`, `geometry` and `verification_checks` remain the
-- topology's own canonical JSON; the application's reconstruction dispatches on `topology`
-- and re-runs the matching geometry builder and PDF verifier. This migration only widens the
-- closed topology vocabulary; it does not add a second store or weaken any check.
--
-- M1.1.3 SAFETY GUARD
-- ===================
-- A preflight refuses to apply this file when the deployed writer is already owner-free
-- (M1.1.2 or M1.1.3), because this file's M52D-derived body would reintroduce the
-- project-owner restriction. It allows the expected M52D basis and an idempotent M65
-- reapply, and refuses an unrecognised pre-M52D body.
-- ======================================================================================

begin;

-- --------------------------------------------------------------------------------------
-- 0. M1.1.3 SAFETY GUARD — M65 must never overwrite an owner-free workspace writer.
--
--    M65 was authored before the workspace-reviewer rule. Its function body still carries
--    the M52D project-owner predicate. If an operator applies it after M1.1.2 or M1.1.3,
--    it would silently reintroduce `reviewer_id = projects.user_id`. This guard allows
--    the expected M52D owner-restricted basis (and an idempotent M65 reapply) and refuses
--    an owner-free writer or any unrecognised basis.
-- --------------------------------------------------------------------------------------
do $$
declare
    v_definition        text;
    v_has_jsonb         boolean;
    v_has_owner_marker  boolean;
    v_has_owner         boolean;
    v_has_shs           boolean;
    v_has_identity      boolean;
begin
    if to_regprocedure(
        'public.record_connection_review_snapshot_with_welded_evidence(uuid,integer,text,text,text,text,text,uuid)'
    ) is null then
        raise exception
            'M65_REFUSED_WRITER_SIGNATURE: the exact eight-argument welded-evidence '
            'writer is absent. Nothing in this file was applied.'
            using errcode = 'P0001';
    end if;

    if to_regprocedure(
        'public.record_connection_review_snapshot(uuid,integer,text,text,text,text,uuid)'
    ) is null then
        raise exception
            'M65_REFUSED_DELEGATED_WRITER: the instance-aware snapshot writer is absent. '
            'Nothing in this file was applied.'
            using errcode = 'P0001';
    end if;

    select pg_get_functiondef(
        'public.record_connection_review_snapshot_with_welded_evidence(uuid,integer,text,text,text,text,text,uuid)'::regprocedure)
      into v_definition;

    v_has_jsonb := position(
        'v_evidence::jsonb ? v_key' in coalesce(v_definition, '')) > 0;

    -- OWNER-RESTRICTED STATE: the body must carry the owner marker AND the exact
    -- reviewer/owner comparison. A body with only a partial owner marker is not accepted.
    v_has_owner_marker := position('v_owner' in coalesce(v_definition, '')) > 0
                          or position('select project.user_id' in coalesce(
                                 v_definition, '')) > 0
                          or position(
                                 'WELDED_EVIDENCE_REFUSED_REVIEWER_NOT_PROJECT_OWNER' in coalesce(
                                     v_definition, '')) > 0;
    v_has_owner := v_has_owner_marker
                   and position(
                           '(v_evidence->>''reviewer_id'')::uuid <> v_owner' in coalesce(
                               v_definition, '')) > 0;

    -- TOPOLOGY STATE: the exact two-value guard, not merely a mention of SHS_PFC_TEE.
    v_has_shs := position(
        '(v_evidence->>''topology'') not in (''T_JOINT_90'', ''SHS_PFC_TEE'')'
        in coalesce(v_definition, '')) > 0;

    -- OWNER-FREE STATE: the new identity refusal is present and no owner marker is.
    v_has_identity := position(
        'WELDED_EVIDENCE_REFUSED_REVIEWER_IDENTITY' in coalesce(
            v_definition, '')) > 0
        and not v_has_owner_marker;

    if not v_has_jsonb then
        raise exception
            'M65_REFUSED_UNRECOGNISED_BASIS: the deployed writer lacks the M52D JSON key '
            'check; this is the M51A-only body or another unrecognised pre-M52D writer. '
            'Nothing in this file was applied.'
            using errcode = 'P0001';
    end if;

    if v_has_owner and not v_has_identity then
        -- M52D or M65 owner-restricted basis; the states M65 is meant to widen or
        -- idempotently reapply.
        null;
    elsif not v_has_owner and v_has_identity then
        raise exception
            'M65_REFUSED_OWNER_FREE_WRITER_PRESENT: the deployed writer already records '
            'the authenticated reviewer without an ownership predicate (M1.1.2 or '
            'M1.1.3). Applying M65 would reintroduce the project-owner restriction. '
            'Nothing in this file was applied.'
            using errcode = 'P0001';
    else
        raise exception
            'M65_REFUSED_UNRECOGNISED_BASIS: the deployed writer does not match the M52D '
            'or M65 owner-restricted basis, nor an idempotent M65 reapply. Nothing in '
            'this file was applied.'
            using errcode = 'P0001';
    end if;
end;
$$;

-- --------------------------------------------------------------------------------------
-- 1. The table's closed topology vocabulary.
-- --------------------------------------------------------------------------------------
alter table public.welded_review_evidence
    drop constraint if exists welded_review_evidence_topology_check;

alter table public.welded_review_evidence
    add constraint welded_review_evidence_topology_check
    check (topology in ('T_JOINT_90', 'SHS_PFC_TEE'));

-- --------------------------------------------------------------------------------------
-- 2. The writer RPC: the SAME signature and body as the applied M52D function, with only
--    the topology guard widened to the same closed set.
-- --------------------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.record_connection_review_snapshot_with_welded_evidence(p_project_id uuid, p_review_revision integer, p_evidence_identity text, p_evidence_run_ids text, p_project_status text, p_items text, p_welded_evidence text, p_review_instance_id uuid DEFAULT NULL::uuid)
 RETURNS void
 LANGUAGE plpgsql
AS $function$
declare
    v_evidence    json;
    v_key         text;
    v_size        bigint;
    v_pages       integer;
    v_bytes       bytea;
    v_owner       uuid;
    v_package_id  text;
begin
    -- THE DELEGATED WRITER'S SIGNATURE IS A DEPENDENCY, NOT AN ASSUMPTION.
    if to_regprocedure(
        'public.record_connection_review_snapshot(uuid,integer,text,text,text,text,uuid)'
    ) is null then
        raise exception
            'WELDED_EVIDENCE_REFUSED_WRITER_SIGNATURE: the instance-aware '
            'record_connection_review_snapshot(uuid,integer,text,text,text,text,uuid) is not '
            'present in this database. The welded evidence cannot be committed atomically '
            'with a review revision until that writer exists; no migration was applied by '
            'this call and nothing was written.'
            using errcode = 'P0001';
    end if;

    if p_review_instance_id is null then
        raise exception
            'WELDED_EVIDENCE_REFUSED_NO_REVIEW_INSTANCE: welded evidence must name the '
            'review instance it belongs to; this call names none and nothing was written.'
            using errcode = 'P0001';
    end if;

    if not exists (
        select 1
          from public.connection_review_instances as instance
         where instance.id = p_review_instance_id
           and instance.project_id = p_project_id
    ) then
        raise exception
            'WELDED_EVIDENCE_REFUSED_INSTANCE_NOT_OF_PROJECT: instance % is not an '
            'instance of project %; nothing was written.',
            p_review_instance_id, p_project_id
            using errcode = 'P0001';
    end if;

    if p_welded_evidence is null or btrim(p_welded_evidence) = '' then
        raise exception
            'WELDED_EVIDENCE_REFUSED_MISSING_PAYLOAD: this writer is the welded-evidence '
            'path and its evidence payload is empty; nothing was written.'
            using errcode = 'P0001';
    end if;

    v_evidence := p_welded_evidence::json;

    if v_evidence is null or json_typeof(v_evidence) <> 'object' then
        raise exception
            'WELDED_EVIDENCE_REFUSED_MALFORMED_PAYLOAD: the welded evidence must be a JSON '
            'object; nothing was written.'
            using errcode = 'P0001';
    end if;

    foreach v_key in array array[
        'project_id', 'review_revision', 'review_package_id', 'review_instance_id',
        'reviewer_id', 'artifact_sha256', 'artifact_size_bytes', 'artifact_page_count',
        'artifact_bytes_hex', 'welded_specification', 'geometry', 'verification_checks',
        'topology', 'generator_version', 'verifier_version'
    ] loop
        if not (v_evidence::jsonb ? v_key) or (v_evidence->>v_key) is null then
            raise exception
                'WELDED_EVIDENCE_REFUSED_MISSING_FIELD: the welded evidence is missing '
                'required field %; nothing was written.', v_key
                using errcode = 'P0001';
        end if;
    end loop;

    -- The payload's own identifiers must agree with the call. A payload from another
    -- project, instance, revision or package is refused before any write. Each id is
    -- shape-checked before it is cast, so a malformed value is this function's named
    -- refusal rather than an anonymous cast error.
    if v_evidence->>'project_id'
       !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' then
        raise exception
            'WELDED_EVIDENCE_REFUSED_PROJECT_MISMATCH: the evidence project id is not a '
            'lowercase UUID; nothing was written.'
            using errcode = 'P0001';
    end if;
    if (v_evidence->>'project_id')::uuid <> p_project_id then
        raise exception
            'WELDED_EVIDENCE_REFUSED_PROJECT_MISMATCH: the evidence names project % but '
            'this call records project %; nothing was written.',
            v_evidence->>'project_id', p_project_id
            using errcode = 'P0001';
    end if;
    if v_evidence->>'review_instance_id'
       !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' then
        raise exception
            'WELDED_EVIDENCE_REFUSED_INSTANCE_MISMATCH: the evidence review-instance id is '
            'not a lowercase UUID; nothing was written.'
            using errcode = 'P0001';
    end if;
    if (v_evidence->>'review_instance_id')::uuid <> p_review_instance_id then
        raise exception
            'WELDED_EVIDENCE_REFUSED_INSTANCE_MISMATCH: the evidence names review instance '
            '% but this call records instance %; nothing was written.',
            v_evidence->>'review_instance_id', p_review_instance_id
            using errcode = 'P0001';
    end if;
    if v_evidence->>'review_revision' !~ '^[0-9]+$' then
        raise exception
            'WELDED_EVIDENCE_REFUSED_REVISION_MISMATCH: the evidence revision is not a '
            'non-negative integer; nothing was written.'
            using errcode = 'P0001';
    end if;
    if (v_evidence->>'review_revision')::integer <> p_review_revision then
        raise exception
            'WELDED_EVIDENCE_REFUSED_REVISION_MISMATCH: the evidence names revision % but '
            'this call records revision %; nothing was written.',
            v_evidence->>'review_revision', p_review_revision
            using errcode = 'P0001';
    end if;
    if v_evidence->>'reviewer_id'
       !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' then
        raise exception
            'WELDED_EVIDENCE_REFUSED_REVIEWER_NOT_PROJECT_OWNER: the reviewer id is not a '
            'lowercase UUID; nothing was written.'
            using errcode = 'P0001';
    end if;

    v_package_id := v_evidence->>'review_package_id';
    if not exists (
        select 1
          from json_array_elements(p_items::json) as item
         where item->>'review_package_id' = v_package_id
    ) then
        raise exception
            'WELDED_EVIDENCE_REFUSED_PACKAGE_NOT_IN_REVISION: package % is not an item of '
            'the revision this call records; nothing was written.', v_package_id
            using errcode = 'P0001';
    end if;

    -- REVIEWER AUTHORITY AT THE DATABASE LAYER. The current authorization rule admits only
    -- the project owner to review; the evidence must therefore name that owner. SQL cannot
    -- attest a bearer token — the authenticated route supplies this value and holds the
    -- claim — but it can refuse a service-role caller recording an arbitrary reviewer.
    select project.user_id
      into v_owner
      from public.projects as project
     where project.id = p_project_id;

    if v_owner is null then
        raise exception
            'WELDED_EVIDENCE_REFUSED_PROJECT_UNKNOWN: project % has no row, so no reviewer '
            'can be authorized for its evidence; nothing was written.', p_project_id
            using errcode = 'P0001';
    end if;
    if (v_evidence->>'reviewer_id')::uuid <> v_owner then
        raise exception
            'WELDED_EVIDENCE_REFUSED_REVIEWER_NOT_PROJECT_OWNER: reviewer % is not the '
            'owner of project %; the reviewer is recorded explicitly and is never inferred '
            'from a claim or a request.', v_evidence->>'reviewer_id', p_project_id
            using errcode = 'P0001';
    end if;

    if v_evidence->>'artifact_sha256' !~ '^[0-9a-f]{64}$' then
        raise exception
            'WELDED_EVIDENCE_REFUSED_HASH: artifact_sha256 must be 64 lowercase hex '
            'characters; nothing was written.'
            using errcode = 'P0001';
    end if;

    if v_evidence->>'artifact_size_bytes' !~ '^[0-9]+$' then
        raise exception
            'WELDED_EVIDENCE_REFUSED_SIZE: artifact_size_bytes must be a positive integer; '
            'nothing was written.'
            using errcode = 'P0001';
    end if;
    v_size := (v_evidence->>'artifact_size_bytes')::bigint;
    if v_size <= 0 then
        raise exception
            'WELDED_EVIDENCE_REFUSED_SIZE: artifact_size_bytes must be positive; nothing '
            'was written.'
            using errcode = 'P0001';
    end if;

    if v_evidence->>'artifact_page_count' !~ '^[0-9]+$' then
        raise exception
            'WELDED_EVIDENCE_REFUSED_PAGE_COUNT: artifact_page_count must be a positive '
            'integer; nothing was written.'
            using errcode = 'P0001';
    end if;
    v_pages := (v_evidence->>'artifact_page_count')::integer;
    if v_pages <= 0 then
        raise exception
            'WELDED_EVIDENCE_REFUSED_PAGE_COUNT: artifact_page_count must be positive; '
            'nothing was written.'
            using errcode = 'P0001';
    end if;

    if v_evidence->>'artifact_bytes_hex' !~ '^([0-9a-f]{2})+$' then
        raise exception
            'WELDED_EVIDENCE_REFUSED_BYTES: artifact_bytes_hex must be non-empty lowercase '
            'hex; nothing was written.'
            using errcode = 'P0001';
    end if;
    v_bytes := decode(v_evidence->>'artifact_bytes_hex', 'hex');
    if octet_length(v_bytes) = 0 or octet_length(v_bytes) <> v_size then
        raise exception
            'WELDED_EVIDENCE_REFUSED_BYTE_SIZE_MISMATCH: the decoded artifact is % bytes '
            'but the payload states %; nothing was written.',
            octet_length(v_bytes), v_size
            using errcode = 'P0001';
    end if;

    -- M65 — the evidence contract supports exactly two implemented welded topologies.
    -- The closed set is stated here and in the table CHECK; unknown values are refused
    -- before anything is written.
    if (v_evidence->>'topology') not in ('T_JOINT_90', 'SHS_PFC_TEE') then
        raise exception
            'WELDED_EVIDENCE_REFUSED_TOPOLOGY: % is not one of the two supported welded '
            'topologies (T_JOINT_90, SHS_PFC_TEE); nothing was written.',
            v_evidence->>'topology'
            using errcode = 'P0001';
    end if;

    if btrim(v_evidence->>'generator_version') = ''
       or btrim(v_evidence->>'verifier_version') = '' then
        raise exception
            'WELDED_EVIDENCE_REFUSED_VERSION: generator_version and verifier_version are '
            'required and must be non-empty; nothing was written.'
            using errcode = 'P0001';
    end if;

    if json_typeof(v_evidence->'verification_checks') <> 'object'
       or json_typeof(v_evidence->'verification_checks'->'geometry') <> 'array'
       or json_typeof(v_evidence->'verification_checks'->'dispatch') <> 'array'
       or json_typeof(v_evidence->'verification_checks'->'drawing') <> 'array'
       or json_array_length(v_evidence->'verification_checks'->'drawing') = 0 then
        raise exception
            'WELDED_EVIDENCE_REFUSED_CHECKS: verification_checks must be an object carrying '
            'geometry, dispatch and a non-empty drawing check array; nothing was written.'
            using errcode = 'P0001';
    end if;
    if json_typeof(v_evidence->'welded_specification') <> 'object'
       or json_typeof(v_evidence->'geometry') <> 'object' then
        raise exception
            'WELDED_EVIDENCE_REFUSED_STRUCTURE: welded_specification and geometry must be '
            'JSON objects; nothing was written.'
            using errcode = 'P0001';
    end if;

    -- THE REVIEW REVISION ITSELF. This is the existing writer, unchanged, in this same
    -- transaction. It owns the revision-gap rule, the instance resolution, the advisory
    -- lock and every item insert.
    perform public.record_connection_review_snapshot(
        p_project_id,
        p_review_revision,
        p_evidence_identity,
        p_evidence_run_ids,
        p_project_status,
        p_items,
        p_review_instance_id
    );

    -- THE EVIDENCE, LAST. If this insert refuses, the header and items above roll back with
    -- it; there is no partial commit.
    insert into public.welded_review_evidence
        (project_id, review_revision, review_package_id, review_instance_id, reviewer_id,
         artifact_sha256, artifact_size_bytes, artifact_page_count, artifact_bytes,
         welded_specification, geometry, verification_checks, topology,
         generator_version, verifier_version)
    values
        (p_project_id, p_review_revision, v_package_id, p_review_instance_id,
         (v_evidence->>'reviewer_id')::uuid,
         v_evidence->>'artifact_sha256', v_size, v_pages, v_bytes,
         v_evidence->'welded_specification', v_evidence->'geometry',
         v_evidence->'verification_checks', v_evidence->>'topology',
         v_evidence->>'generator_version', v_evidence->>'verifier_version');
end;
$function$;
revoke all on function public.record_connection_review_snapshot_with_welded_evidence(
    uuid, integer, text, text, text, text, text, uuid) from public, anon, authenticated;

grant execute on function public.record_connection_review_snapshot_with_welded_evidence(
    uuid, integer, text, text, text, text, text, uuid) to service_role;

commit;

notify pgrst, 'reload schema';
