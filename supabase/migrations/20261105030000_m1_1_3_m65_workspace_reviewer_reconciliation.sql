-- ======================================================================================
-- Milestone M1.1.3 — M65 / WORKSPACE REVIEWER RECONCILIATION.
--
-- ####################################################################################
-- # AUTHORED, NOT APPLIED. No statement in this file has been executed against any    #
-- # database, local or remote. Applying it is a separate, credentialed operator       #
-- # decision.                                                                          #
-- ####################################################################################
--
-- WHY THIS MIGRATION
-- ==================
-- M65 (authored, not applied) adds the second supported welded topology, `SHS_PFC_TEE`,
-- but still carries the project-owner predicate. M1.1.2 (authored, not applied) removes
-- that predicate but keeps only the `T_JOINT_90` topology. Applying either alone leaves
-- the product rule half-implemented:
--
--     any authenticated SteelSpec workspace member may review any project,
--     and the welded-evidence contract supports T_JOINT_90 and SHS_PFC_TEE.
--
-- This file is the single reconciled writer. Its function body is the M65 body with the
-- M1.1.2 owner-predicate removal and the M1.1.2 reviewer-identity refusal name. It widens
-- the evidence table's topology CHECK to exactly the two supported values. It records the
-- actual authenticated reviewer id verbatim and never writes `projects.user_id`.
--
-- RECOGNISED STARTING STATES
-- ==========================
-- The preflight recognises exactly these four deployed writer states:
--
--   M52D    : JSONB key check, owner restriction, no SHS_PFC_TEE, old reviewer code.
--   M65     : JSONB key check, owner restriction, SHS_PFC_TEE, old reviewer code.
--   M1.1.2  : JSONB key check, owner-free, no SHS_PFC_TEE, REVIEWER_IDENTITY code.
--   M1.1.3  : JSONB key check, owner-free, SHS_PFC_TEE, REVIEWER_IDENTITY code.
--
-- Any other combination — including M51A-only — is refused rather than replaced. The
-- already-installed M1.1.3 state is recognised for safe reapplication.
--
-- WHAT IS PRESERVED
-- =================
-- The eight-argument signature and default, the delegated snapshot writer, the project/
-- instance/revision/package identity checks, the SHA-256/size/page/bytes checks, the
-- verification-check and structure checks, the atomic insert, SECURITY INVOKER, and the
-- service_role-only ACL are all preserved from M65. The project creator is never read as
-- an authorization predicate and is never written.
--
-- APPLY ORDER
-- ===========
-- Preferred: apply this file directly after the deployed M52D state. If M65 or M1.1.2 has
-- already been applied, this preflight recognises it and reconciles it. Do not apply M65
-- after this file; M65's own guard refuses that order. Do not apply M1.1.2 after this file;
-- its preflight refuses a writer that carries SHS_PFC_TEE.
-- ======================================================================================

begin;

-- --------------------------------------------------------------------------------------
-- 1. PREFLIGHT — establish one of the four recognised writer states, fail closed.
-- --------------------------------------------------------------------------------------
do $$
declare
    v_definition    text;
    v_has_jsonb        boolean;
    v_has_owner_marker boolean;
    v_has_owner        boolean;
    v_has_shs          boolean;
    v_has_identity     boolean;
begin
    if to_regprocedure(
        'public.record_connection_review_snapshot_with_welded_evidence(uuid,integer,text,text,text,text,text,uuid)'
    ) is null then
        raise exception
            'M1_1_3_REFUSED_WRITER_SIGNATURE: the exact eight-argument welded-evidence '
            'writer is absent. Nothing in this file was applied.'
            using errcode = 'P0001';
    end if;

    if to_regprocedure(
        'public.record_connection_review_snapshot(uuid,integer,text,text,text,text,uuid)'
    ) is null then
        raise exception
            'M1_1_3_REFUSED_DELEGATED_WRITER: the instance-aware snapshot writer is '
            'absent. Nothing in this file was applied.'
            using errcode = 'P0001';
    end if;

    if to_regclass('public.welded_review_evidence') is null
       or to_regclass('public.projects') is null
       or to_regclass('public.connection_review_instances') is null
       or not exists (
           select 1
             from information_schema.columns
            where table_schema = 'public'
              and table_name = 'welded_review_evidence'
              and column_name = 'topology'
       ) then
        raise exception
            'M1_1_3_REFUSED_EVIDENCE_TABLE: the welded evidence table, the projects table, '
            'the review-instance table or the topology column is absent. Nothing in this '
            'file was applied.'
            using errcode = 'P0001';
    end if;

    if to_regrole('anon') is null
       or to_regrole('authenticated') is null
       or to_regrole('service_role') is null then
        raise exception
            'M1_1_3_REFUSED_ROLES: the anon, authenticated or service_role role is absent. '
            'Nothing in this file was applied.'
            using errcode = 'P0001';
    end if;

    select pg_get_functiondef(
        'public.record_connection_review_snapshot_with_welded_evidence(uuid,integer,text,text,text,text,text,uuid)'::regprocedure)
      into v_definition;

    v_has_jsonb := position(
        'v_evidence::jsonb ? v_key' in coalesce(v_definition, '')) > 0;

    -- OWNER-RESTRICTED STATE: the body must carry the owner variable, the project-owner
    -- lookup, the old reviewer refusal code AND the exact reviewer/owner comparison. A
    -- body that carries only some of those markers is not classified as owner-restricted.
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
        if v_has_identity then
            raise exception
                'M1_1_3_REFUSED_UNRECOGNISED_WRITER: the deployed writer carries the '
                'reviewer-identity marker but lacks the M52D JSON key check; it is not a '
                'recognised state. Nothing in this file was applied.'
                using errcode = 'P0001';
        end if;
        raise exception
            'M1_1_3_REFUSED_M51A_ONLY: the deployed writer lacks the M52D JSON key check; '
            'this is the M51A-only body or another unrecognised pre-M52D writer. Nothing '
            'in this file was applied.'
            using errcode = 'P0001';
    end if;

    if v_has_owner and not v_has_shs and not v_has_identity then
        -- M52D
        null;
    elsif v_has_owner and v_has_shs and not v_has_identity then
        -- M65
        null;
    elsif not v_has_owner and not v_has_shs and v_has_identity then
        -- M1.1.2
        null;
    elsif not v_has_owner and v_has_shs and v_has_identity then
        -- M1.1.3: already installed, safe reapplication
        null;
    else
        raise exception
            'M1_1_3_REFUSED_UNRECOGNISED_WRITER: state flags jsonb=%, owner=%, shs=%, '
            'identity=% do not match the M52D, M65, M1.1.2 or M1.1.3 writer. Nothing in '
            'this file was applied.',
            v_has_jsonb, v_has_owner, v_has_shs, v_has_identity
            using errcode = 'P0001';
    end if;
end;
$$;

-- --------------------------------------------------------------------------------------
-- 2. TABLE CHECK — refuse unexpected values, then widen to exactly the two topologies.
-- --------------------------------------------------------------------------------------
do $$
declare
    v_unexpected bigint;
begin
    select count(*)
      into v_unexpected
      from public.welded_review_evidence
     where topology is null
        or topology not in ('T_JOINT_90', 'SHS_PFC_TEE');

    if v_unexpected > 0 then
        raise exception
            'M1_1_3_REFUSED_UNEXPECTED_TOPOLOGY: % evidence row(s) carry a topology other '
            'than T_JOINT_90 or SHS_PFC_TEE. The table CHECK is not widened and nothing '
            'in this file was applied.', v_unexpected
            using errcode = 'P0001';
    end if;
end;
$$;

alter table public.welded_review_evidence
    drop constraint if exists welded_review_evidence_topology_check;

alter table public.welded_review_evidence
    add constraint welded_review_evidence_topology_check
    check (topology in ('T_JOINT_90', 'SHS_PFC_TEE'));

-- --------------------------------------------------------------------------------------
-- 3. THE RECONCILED WRITER — M65 body minus the owner predicate.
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

    -- M1.1.3 — REVIEWER IDENTITY IS RECORDED, NOT AUTHORIZED BY PROJECT OWNERSHIP.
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

-- --------------------------------------------------------------------------------------
-- 4. POSTFLIGHT — prove the installed body, constraint and ACL before commit.
-- --------------------------------------------------------------------------------------
do $$
declare
    v_definition     text;
    v_constraint_oid oid;
    v_validated      boolean;
    v_values         text[];
begin
    select pg_get_functiondef(
        'public.record_connection_review_snapshot_with_welded_evidence(uuid,integer,text,text,text,text,text,uuid)'::regprocedure)
      into v_definition;

    if position('T_JOINT_90' in coalesce(v_definition, '')) = 0
       or position('SHS_PFC_TEE' in coalesce(v_definition, '')) = 0
       or position(
              'WELDED_EVIDENCE_REFUSED_REVIEWER_IDENTITY' in coalesce(
                  v_definition, '')) = 0
       or position('v_owner' in coalesce(v_definition, '')) > 0
       or position('select project.user_id' in coalesce(v_definition, '')) > 0
       or position(
              'WELDED_EVIDENCE_REFUSED_REVIEWER_NOT_PROJECT_OWNER' in coalesce(
                  v_definition, '')) > 0 then
        raise exception
            'M1_1_3_POSTFLIGHT_FAILED: the installed writer does not carry both topologies '
            'with the owner-free reviewer identity. Nothing was applied.'
            using errcode = 'P0001';
    end if;

    select constraint_definition.oid, constraint_definition.convalidated
      into v_constraint_oid, v_validated
      from pg_constraint as constraint_definition
     where constraint_definition.conrelid = 'public.welded_review_evidence'::regclass
       and constraint_definition.conname = 'welded_review_evidence_topology_check'
       and constraint_definition.contype = 'c';

    if v_constraint_oid is null then
        raise exception
            'M1_1_3_POSTFLIGHT_FAILED: the topology CHECK constraint is absent from '
            'public.welded_review_evidence. Nothing was applied.'
            using errcode = 'P0001';
    end if;

    if not v_validated then
        raise exception
            'M1_1_3_POSTFLIGHT_FAILED: the topology CHECK constraint is not validated. '
            'Nothing was applied.'
            using errcode = 'P0001';
    end if;

    select array_agg(match[1])
      into v_values
      from regexp_matches(
               pg_get_constraintdef(v_constraint_oid), '''([^'']+)''', 'g') as match;

    if v_values is null
       or array_length(v_values, 1) <> 2
       or not (v_values @> array['T_JOINT_90', 'SHS_PFC_TEE']) then
        raise exception
            'M1_1_3_POSTFLIGHT_FAILED: the topology CHECK constraint does not accept '
            'exactly T_JOINT_90 and SHS_PFC_TEE. Nothing was applied.'
            using errcode = 'P0001';
    end if;

    if (select proacl from pg_proc
         where oid = 'public.record_connection_review_snapshot_with_welded_evidence(uuid,integer,text,text,text,text,text,uuid)'::regprocedure) is null then
        raise exception
            'M1_1_3_POSTFLIGHT_FAILED: the writer has no explicit ACL; default PUBLIC '
            'EXECUTE would be in force. Nothing was applied.'
            using errcode = 'P0001';
    end if;

    if exists (
        select 1
          from pg_proc as proc,
               aclexplode(proc.proacl) as acl
         where proc.oid =
               'public.record_connection_review_snapshot_with_welded_evidence(uuid,integer,text,text,text,text,text,uuid)'::regprocedure
           and acl.grantee = 0
           and acl.privilege_type = 'EXECUTE'
    ) then
        raise exception
            'M1_1_3_POSTFLIGHT_FAILED: PUBLIC still has EXECUTE on the writer. Nothing '
            'was applied.'
            using errcode = 'P0001';
    end if;

    if not has_function_privilege(
        'service_role',
        'public.record_connection_review_snapshot_with_welded_evidence(uuid,integer,text,text,text,text,text,uuid)',
        'EXECUTE') then
        raise exception
            'M1_1_3_POSTFLIGHT_FAILED: service_role lacks EXECUTE on the writer. Nothing '
            'was applied.'
            using errcode = 'P0001';
    end if;

    if has_function_privilege(
        'anon',
        'public.record_connection_review_snapshot_with_welded_evidence(uuid,integer,text,text,text,text,text,uuid)',
        'EXECUTE')
       or has_function_privilege(
        'authenticated',
        'public.record_connection_review_snapshot_with_welded_evidence(uuid,integer,text,text,text,text,text,uuid)',
        'EXECUTE') then
        raise exception
            'M1_1_3_POSTFLIGHT_FAILED: anon or authenticated retains EXECUTE on the writer. '
            'Nothing was applied.'
            using errcode = 'P0001';
    end if;
end;
$$;

commit;

notify pgrst, 'reload schema';
