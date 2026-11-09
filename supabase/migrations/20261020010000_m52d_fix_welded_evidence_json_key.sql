-- ======================================================================================
-- M52D — CORRECT THE WELDED-EVIDENCE WRITER'S JSON KEY-PRESENCE CHECK.
--
-- ####################################################################################
-- # PREPARED FOR ONE AUTHORISED APPLICATION. Apply alone with                    #
-- # `supabase db query --linked -f <this file>`; never `db push`.                  #
-- ####################################################################################
--
-- M52C proved the live function fails at runtime with SQLSTATE 42883:
--     operator does not exist: json ? text
-- because `v_evidence` is `json` and `?` is a jsonb operator.
--
-- This file replaces ONLY that expression, using the live function's own definition:
--     if not (v_evidence::jsonb ? v_key) or (v_evidence->>v_key) is null then
--
-- Everything else is byte-identical to the live body captured in M52D: signature, default
-- argument, identity checks, reviewer/owner check, hash/byte/page/topology checks, delegated
-- snapshot write, atomic evidence insert. It does not alter the M51A migration, the
-- evidence table, its constraints/trigger, or any other function.
--
-- `CREATE OR REPLACE` preserves the function's owner (postgres), ACL and configuration; the
-- function remains SECURITY INVOKER (the default; the live function has no SECURITY DEFINER
-- and no proconfig). The same revoke/grant is restated for clarity and to keep EXECUTE
-- restricted to service_role.
-- ======================================================================================

begin;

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
