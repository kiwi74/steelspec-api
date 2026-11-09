-- ======================================================================================
-- Milestone M51A — DEDICATED WELDED REVIEW EVIDENCE, ATOMIC WITH ITS REVIEW REVISION.
--
-- ####################################################################################
-- # AUTHORED, NOT APPLIED. No statement in this file has been executed against any    #
-- # database, local or remote. Applying it is a separate, credentialed operator       #
-- # decision.                                                                          #
-- ####################################################################################
--
-- WHAT THIS FILE ADDS
-- ===================
-- One append-only table — `public.welded_review_evidence` — and one writer RPC that
-- records a review snapshot revision and its welded evidence IN ONE TRANSACTION.
--
-- The evidence row binds the exact PDF bytes to the project, review instance, review
-- revision, review package, authenticated reviewer, reviewed welded specification, measured
-- geometry and every verification check. It is NOT a fabrication artifact: it has no pointer
-- on `projects`, it is never stored in the fabrication bucket, and recording it changes no
-- acceptance or engineering-approval status.
--
-- WHY A NEW TABLE, AND NOT A COLUMN ON THE EXISTING LEDGER
-- =========================================================
-- `connection_review_snapshots` and `connection_review_items` are append-only and their
-- payload columns have fixed, documented meanings (source evidence, AI readings, task
-- resolutions, generated paths). None can carry artifact bytes, a SHA, a geometry manifest
-- or a verifier manifest without changing the meaning of an existing contract. A side table
-- keyed to the exact `(project_id, review_revision, review_package_id)` adds the new
-- contract without touching the review ledger's rows, keys, triggers or readers.
--
-- WHY THE WRITER IS A NEW FUNCTION, NOT A CHANGED SIGNATURE
-- =========================================================
-- The deployed writer body is not stated consistently by the local migration files: K1C-1
-- says it is not applied; K2 says K1C-1 is applied; K1C-1A says K2 is applied while K2 says
-- it is not. Replacing that body would risk changing instance-resolution behaviour that is
-- not this milestone's subject. Instead, this file adds a NEW function that DELEGATES to the
-- existing instance-aware writer by its exact 7-argument signature and then inserts the
-- evidence row. Both statements run in the caller's single transaction, so either both
-- commit or neither does.
--
-- DEPENDENCY, STATED RATHER THAN GUESSED
-- ======================================
-- The delegated writer must exist as
--     public.record_connection_review_snapshot(uuid, integer, text, text, text, text, uuid)
-- and the review tables must carry `review_instance_id` with the project-scoped keys
-- `(project_id, review_revision)` and `(project_id, review_revision, review_package_id)`.
-- K2's body keeps those keys; K1B would replace them and is not applied. The new function
-- raises `WELDED_EVIDENCE_REFUSED_WRITER_SIGNATURE` at CALL time if the writer signature is
-- absent, rather than behaving differently or inventing an instance. The migration itself
-- creates only its own additive objects and does not drop, replace or alter any existing
-- function, table, column, trigger, policy or privilege.
--
-- REVIEWER IDENTITY
-- =================
-- The reviewer id is supplied explicitly by the authenticated production route and is
-- CHECKED against `projects.user_id` before anything is written. Only the project owner may
-- review under the current authorization rule, so the evidence row records the owner id the
-- route was authorized as. SQL cannot attest a bearer token; the application route remains
-- the authentication authority, and this function is EXECUTE-able only by service_role.
--
-- SHA-256
-- =======
-- `pgcrypto` is not used or assumed. The application computes the SHA-256 from the exact
-- bytes and the reader recomputes it; this table enforces the hash SHAPE and the exact byte
-- length/size agreement, which are the properties SQL can check without an extension.
-- ======================================================================================

begin;

-- --------------------------------------------------------------------------------------
-- 0. The dependency this file cannot establish from the repository alone.
--
--    The local migration files disagree about which writer body is applied (K1C-1 says it
--    is not; K2 says K1C-1 is; K1C-1A says K2 is while K2 says it is not). This migration
--    does not replace that body. It DELEGATES to the instance-aware signature, so it must
--    exist. If it does not, the whole file rolls back here with a precise message rather
--    than creating a writer that would fail at its first call.
-- --------------------------------------------------------------------------------------
do $$
begin
    if to_regprocedure(
        'public.record_connection_review_snapshot(uuid,integer,text,text,text,text,uuid)'
    ) is null then
        raise exception
            'M51A_REFUSED_WRITER_SIGNATURE: the instance-aware '
            'record_connection_review_snapshot(uuid,integer,text,text,text,text,uuid) is not '
            'present. The welded evidence cannot be committed atomically with a review '
            'revision until that writer exists. Nothing in this file was applied.'
            using errcode = 'P0001';
    end if;

    -- The writer signature implies the instance columns; state the dependency so a
    -- half-applied base is refused here rather than at the first reconstruction read.
    if not exists (
        select 1 from information_schema.columns
         where table_schema = 'public'
           and table_name = 'connection_review_snapshots'
           and column_name = 'review_instance_id'
    ) or not exists (
        select 1 from information_schema.columns
         where table_schema = 'public'
           and table_name = 'connection_review_items'
           and column_name = 'review_instance_id'
    ) then
        raise exception
            'M51A_REFUSED_INSTANCE_COLUMNS: the review snapshot and item tables do not both '
            'carry review_instance_id. A review revision cannot be bound to its evidence '
            'without that column. Nothing in this file was applied.'
            using errcode = 'P0001';
    end if;
end;
$$;

-- --------------------------------------------------------------------------------------
-- 1. The evidence table.
-- --------------------------------------------------------------------------------------
create table if not exists public.welded_review_evidence (
    project_id              uuid        not null,
    review_revision         integer     not null,
    review_package_id       text        not null,

    -- The evidence picture this revision belongs to. Required: the welded path always
    -- resolves its instance before it writes, and evidence is never recorded against an
    -- unnamed picture.
    review_instance_id      uuid        not null,

    -- The authenticated reviewer the production route recorded. Checked against the
    -- project's owner before insert.
    reviewer_id             uuid        not null,

    -- The exact artifact identity.
    artifact_sha256         text        not null,
    artifact_size_bytes     bigint      not null,
    artifact_page_count     integer     not null,
    artifact_bytes          bytea       not null,

    -- The reviewed input and what the generator/verifier actually produced.
    welded_specification    json        not null,
    geometry                json        not null,
    verification_checks     json        not null,
    topology                text        not null,
    generator_version       text        not null,
    verifier_version        text        not null,

    recorded_at             timestamptz not null default now(),

    constraint welded_review_evidence_pkey
        primary key (project_id, review_revision, review_package_id),

    -- A hash that is present but not a lowercase SHA-256 is worse than an absent one: it
    -- looks checkable and is not.
    constraint welded_review_evidence_sha_check
        check (artifact_sha256 ~ '^[0-9a-f]{64}$'),

    -- The bytes and their stated size must agree, and neither may be empty. A row whose
    -- size column disagrees with its bytes is refused at the table, not only in a reader.
    constraint welded_review_evidence_size_check
        check (artifact_size_bytes > 0
               and artifact_size_bytes = octet_length(artifact_bytes)),
    constraint welded_review_evidence_bytes_check
        check (octet_length(artifact_bytes) > 0),
    constraint welded_review_evidence_page_check
        check (artifact_page_count > 0),

    -- The supported topology, stated closed. A future topology needs a deliberate
    -- migration, exactly as the geometry path itself does.
    constraint welded_review_evidence_topology_check
        check (topology = 'T_JOINT_90'),

    constraint welded_review_evidence_versions_check
        check (length(generator_version) > 0 and length(verifier_version) > 0),

    constraint welded_review_evidence_checks_check
        check (json_typeof(verification_checks) = 'object'
               and json_typeof(verification_checks->'geometry') = 'array'
               and json_typeof(verification_checks->'dispatch') = 'array'
               and json_typeof(verification_checks->'drawing') = 'array'
               and json_array_length(verification_checks->'drawing') > 0),
    constraint welded_review_evidence_spec_check
        check (json_typeof(welded_specification) = 'object'),
    constraint welded_review_evidence_geometry_check
        check (json_typeof(geometry) = 'object'),

    -- The evidence belongs to an item that exists in THIS revision of THIS project. This is
    -- the cross-connection / cross-revision barrier: the package id alone is not an identity.
    constraint welded_review_evidence_item_fkey
        foreign key (project_id, review_revision, review_package_id)
        references public.connection_review_items
            (project_id, review_revision, review_package_id)
        on delete restrict,

    -- The header binding is stated separately so a future key change cannot leave the
    -- evidence attached only to an item.
    constraint welded_review_evidence_snapshot_fkey
        foreign key (project_id, review_revision)
        references public.connection_review_snapshots (project_id, review_revision)
        on delete restrict,

    -- The instance must belong to the SAME project. `(id, project_id)` is the unique key
    -- K1A created for exactly this kind of project-scoped reference.
    constraint welded_review_evidence_instance_fkey
        foreign key (review_instance_id, project_id)
        references public.connection_review_instances (id, project_id)
        on delete restrict
);

-- --------------------------------------------------------------------------------------
-- 2. Append-only, by the existing ledger's own trigger and privileges.
-- --------------------------------------------------------------------------------------
create trigger welded_review_evidence_append_only
    before update or delete on public.welded_review_evidence
    for each row execute function public.connection_review_append_only();

alter table public.welded_review_evidence enable row level security;

revoke all on table public.welded_review_evidence from public, anon, authenticated;

-- The server's own role may add and read evidence, and nothing else. A review-evidence row
-- is never rewritten or removed through the application's credentials.
grant insert, select on table public.welded_review_evidence to service_role;
revoke update, delete, truncate on table public.welded_review_evidence from service_role;

-- --------------------------------------------------------------------------------------
-- 3. The atomic writer.
--
--    Validation happens BEFORE the delegated writer runs, so a malformed payload writes
--    nothing. The delegated writer then inserts the snapshot header and every item; this
--    function inserts the evidence row last. All three are one transaction: an evidence
--    refusal rolls the header and items back, and a writer refusal means the insert is never
--    reached.
--
--    The function is SECURITY INVOKER (the default) and EXECUTE is granted only to
--    service_role, matching the review ledger's own writer. It takes no owner, role or
--    user column it could use to authorize; `reviewer_id` is checked against the project
--    owner and the application route remains the authentication boundary.
-- --------------------------------------------------------------------------------------
create function public.record_connection_review_snapshot_with_welded_evidence(
    p_project_id         uuid,
    p_review_revision    integer,
    p_evidence_identity  text,
    p_evidence_run_ids   text,
    p_project_status     text,
    p_items              text,
    p_welded_evidence    text,
    p_review_instance_id uuid default null
)
returns void
language plpgsql
as $$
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
        if not (v_evidence ? v_key) or (v_evidence->>v_key) is null then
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
$$;

revoke all on function public.record_connection_review_snapshot_with_welded_evidence(
    uuid, integer, text, text, text, text, text, uuid) from public, anon, authenticated;

grant execute on function public.record_connection_review_snapshot_with_welded_evidence(
    uuid, integer, text, text, text, text, text, uuid) to service_role;

-- --------------------------------------------------------------------------------------
-- 4. The reader, returning the bytes as lowercase hex.
--
--    PostgREST's JSON representation of `bytea` is not used here: the reader states the
--    bytes' exact hex encoding itself, so the client never has to guess a driver's bytea
--    rendering. The project owner id is returned beside the row so reconstruction can
--    corroborate the recorded reviewer against the project it belongs to.
--
--    Returns ZERO rows when the evidence is absent. A caller that treats absence as success
--    is the caller's bug; this function never manufactures a row.
-- --------------------------------------------------------------------------------------
create function public.read_welded_review_evidence(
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
       and evidence.review_package_id = p_review_package_id;
$$;

revoke all on function public.read_welded_review_evidence(uuid, integer, text)
    from public, anon, authenticated;
grant execute on function public.read_welded_review_evidence(uuid, integer, text)
    to service_role;

commit;

-- The REST surface caches the function list; without this it keeps offering the old set.
notify pgrst, 'reload schema';
