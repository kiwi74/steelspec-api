-- ======================================================================================
-- Milestone M1.1.2 — WORKSPACE REVIEWERS MAY RECORD WELDED EVIDENCE.
--
-- ####################################################################################
-- # AUTHORED, NOT APPLIED. No statement in this file has been executed against any    #
-- # database, local or remote. Applying it is a separate, credentialed operator       #
-- # decision.                                                                          #
-- ####################################################################################
--
-- WHY THIS MIGRATION
-- ==================
-- M1.1 removed project ownership as an access barrier in the backend, and M1.1.1 removed
-- it from browser project reads. The welded-evidence writer was the remaining database
-- function that still required the recorded reviewer to BE the project's `user_id`. That
-- predicate is wrong for the approved product rule:
--
--     any authenticated SteelSpec workspace member may review any project.
--
-- This file replaces ONLY that predicate. It does not re-label the reviewer: the actual
-- authenticated reviewer id supplied by the production resolution route is still inserted
-- into `welded_review_evidence.reviewer_id` verbatim, and `projects.user_id` is never
-- written, inferred or substituted.
--
-- EXACT DEPLOYED BASIS
-- ====================
-- `public.record_connection_review_snapshot_with_welded_evidence(...)` was created by
-- M51A and last replaced by M52D. The project's own records state that M52D was applied
-- and live round-trip verified (SHA-256
-- 55d95ff7508227408271443f16a87555e487ed7c9213ded3d803f70a33978c19), while M65 is
-- authored and NOT applied. This migration therefore starts from the M52D body — the
-- recorded deployed definition — with only these deliberate changes:
--
--   1. the `v_owner` lookup is replaced by a project-existence check;
--   2. the `reviewer_id = projects.user_id` refusal is removed;
--   3. the malformed-reviewer UUID refusal is named REVIEWER_IDENTITY instead of the old
--      (and now misleading) REVIEWER_NOT_PROJECT_OWNER code.
--
-- Every other statement — signature, default argument, writer/instance/package identity
-- checks, the project/instance/revision/package payload agreement, SHA-256 shape, byte
-- size, page count, bytes/hex decode and size agreement, topology guard, generator and
-- verifier versions, verification-check shape, delegated snapshot write, atomic evidence
-- insert, SECURITY INVOKER behaviour and revoke/grant — is preserved from the M52D body.
--
-- M65 SEQUENCING BLOCKER, STATED RATHER THAN GUESSED
-- ==================================================
-- M65 (`20261022000000_m65_welded_evidence_topology.sql`) is NOT applied. It is a later
-- authored replacement of the same function that widens the topology vocabulary to
-- `SHS_PFC_TEE`. If it were applied after this file, it would REINTRODUCE the owner
-- predicate; if it were applied before, this M52D-based file would NARROW the topology
-- vocabulary. To avoid either silent regression, the preflight below refuses to apply
-- when the deployed function already mentions `SHS_PFC_TEE`. An operator applying M65
-- must reconcile it with this milestone (rebuild M65 without the owner predicate, or
-- apply this change after M65 with the topology vocabulary preserved) before applying
-- either later function replacement.
--
-- WHAT IS NOT CHANGED
-- ===================
--   * No table, column, constraint, trigger, policy, privilege or other function is
--     created, dropped or altered.
--   * `welded_review_evidence.reviewer_id` remains the actual reviewer id.
--   * `projects.user_id` remains the recorded creator/owner and is never written here.
--   * The function remains EXECUTE-able only by `service_role`; `public`, `anon` and
--     `authenticated` are revoked.
--   * The application route remains the authentication authority. SQL cannot attest a
--     bearer token; the route supplies the verified reviewer id and this function records
--     it.
-- ======================================================================================

begin;

-- --------------------------------------------------------------------------------------
-- 0. Establish the exact deployed basis before replacing anything.
--
--    The migration is deliberately conservative: it will not replace a function it does
--    not recognise. It refuses when the writer is absent, when M65's topology vocabulary
--    is already deployed, or when the body is not the M52D definition this file was
--    authored against. A refusal rolls the whole file back; nothing is partially applied.
-- --------------------------------------------------------------------------------------
do $$
declare
    v_definition text;
begin
    if to_regprocedure(
        'public.record_connection_review_snapshot_with_welded_evidence(uuid,integer,text,text,text,text,text,uuid)'
    ) is null then
        raise exception
            'M1_1_2_REFUSED_WRITER_SIGNATURE: the deployed welded-evidence writer '
            'record_connection_review_snapshot_with_welded_evidence('
            'uuid,integer,text,text,text,text,text,uuid) is not present. Nothing in this '
            'file was applied.'
            using errcode = 'P0001';
    end if;

    select pg_get_functiondef(
        'public.record_connection_review_snapshot_with_welded_evidence(uuid,integer,text,text,text,text,text,uuid)'::regprocedure)
      into v_definition;

    if position('SHS_PFC_TEE' in coalesce(v_definition, '')) > 0 then
        raise exception
            'M1_1_2_REFUSED_M65_PRESENT: the deployed writer already carries the M65 '
            'SHS_PFC_TEE topology vocabulary. This M1.1.2 file is based on the applied '
            'M52D body and would narrow that vocabulary. Reconcile M65 with the '
            'workspace-reviewer rule before applying either replacement. Nothing in this '
            'file was applied.'
            using errcode = 'P0001';
    end if;

    -- RERUNNABILITY: the M1.1.2 body has already removed the owner lookup and uses the
    -- REVIEWER_IDENTITY refusal name, so a second application of this file is allowed and
    -- simply replaces it with itself. The M52D basis is recognised by its JSON key check
    -- plus its `select project.user_id` lookup; anything else is refused rather than
    -- guessed at.
    if not (
        position('WELDED_EVIDENCE_REFUSED_REVIEWER_IDENTITY' in coalesce(
            v_definition, '')) > 0
        and position('select project.user_id' in coalesce(v_definition, '')) = 0
    ) then
        if position('v_evidence::jsonb ? v_key' in coalesce(v_definition, '')) = 0
           or position('select project.user_id' in coalesce(v_definition, '')) = 0 then
            raise exception
                'M1_1_2_REFUSED_UNRECOGNISED_WRITER: the deployed writer does not match '
                'the applied M52D definition this milestone was authored against, nor the '
                'M1.1.2 body this file installs. The exact deployed body could not be '
                'established, so it is not replaced. Nothing in this file was applied.'
                using errcode = 'P0001';
        end if;
    end if;
end;
$$;

-- --------------------------------------------------------------------------------------
-- 1. The writer: the M52D body with the ownership predicate removed.
--
--    The reviewer id is still required, still shape-checked and still inserted verbatim.
--    The project must still exist, so evidence is never attached to an absent project.
--    Every other validation and the delegated snapshot write are unchanged.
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
            'WELDED_EVIDENCE_REFUSED_REVIEWER_IDENTITY: the reviewer id is not a '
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

    -- M1.1.2 — REVIEWER IDENTITY IS RECORDED, NOT AUTHORIZED BY PROJECT OWNERSHIP.
    --
    -- Any authenticated SteelSpec workspace member may record welded evidence against any
    -- existing project. The reviewer is supplied by the authenticated production route and
    -- is inserted verbatim in the evidence row below; it is never inferred, replaced with,
    -- or relabelled as the project's creator. SQL cannot attest the bearer token, so the
    -- application route remains the authentication boundary; this function refuses only an
    -- id that is not a UUID (checked above).
    --
    -- The project must still EXIST. Evidence is never attached to a project row that is
    -- absent, and this existence check is deliberately separate from `projects.user_id`
    -- (which may legitimately be null on an older row and is no longer an access
    -- predicate).
    if not exists (
        select 1
          from public.projects as project
         where project.id = p_project_id
    ) then
        raise exception
            'WELDED_EVIDENCE_REFUSED_PROJECT_UNKNOWN: project % has no row; nothing was '
            'written.', p_project_id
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

    if v_evidence->>'topology' <> 'T_JOINT_90' then
        raise exception
            'WELDED_EVIDENCE_REFUSED_TOPOLOGY: % is not the supported M48 topology; nothing '
            'was written.', v_evidence->>'topology'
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
    -- it; there is no partial commit. `reviewer_id` is the caller-supplied authenticated
    -- reviewer, recorded verbatim and never replaced by `projects.user_id`.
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

-- The REST surface caches the function list; without this it keeps offering the old set.
notify pgrst, 'reload schema';
