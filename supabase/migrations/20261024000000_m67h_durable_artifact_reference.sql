-- ======================================================================================
-- Milestone M67H — DURABLE PER-INSTANCE ARTIFACT REFERENCES.
--
-- ####################################################################################
-- # AUTHORED, NOT APPLIED. No statement in this file has been executed.              #
-- #                                                                                  #
-- # Apply this file ALONE, after the live writer's body has been proven to be K2's.  #
-- # Never `db push`: that would also push K1B, K1C-1A, M65 and every other authored   #
-- # but unapplied file in this directory.                                            #
-- #                                                                                  #
-- # REQUIRED SECOND STEP: 20261024010000_m67h1_instance_scoped_review_keys.sql.      #
-- # True order is K1C-1 -> THIS FILE -> M67H1. The K1B draft sorts earlier but must   #
-- # never run; M67H1 supersedes its purpose.                                          #
-- ####################################################################################
--
-- WHAT THIS ADDS
--
-- Two NULLABLE text columns on public.connection_review_items:
--
--     durable_artifact_path    the Storage object identity the request stored
--     durable_artifact_sha256  the digest of the EXACT bytes handed to the upload
--
-- They are written by the base snapshot writer inside the SAME transaction as the
-- revision and its items. The table is append-only and service_role holds no UPDATE
-- privilege, so there is no later slot and no backfill. Existing rows keep NULL,
-- which means "no durable reference was recorded for this revision" — never "the
-- project pointer says otherwise".
--
-- WHY THE PAIR IS ENFORCED
--
-- A path without its digest, or a digest without its path, is a half-statement about
-- an artifact. The CHECK refuses it in the database as the model refuses it in Python.
-- A missing CHECK would let one writer record an address nobody can verify.
--
-- WHAT IS DELIBERATELY UNCHANGED
--
-- The 7-argument writer signature (so `create or replace` preserves the function's
-- OID, owner and ACL, and the welded writer's `to_regprocedure` dependency keeps
-- resolving), the project-scoped primary keys, the append-only trigger, RLS, every
-- grant and revoke, and the project row's single last-write pointer column. No row is
-- rewritten and no value is backfilled from that pointer.
--
-- THE WELDED WRITER NEEDS NO EDIT
--
-- It performs no item INSERT of its own: it validates its evidence payload and calls
-- the base writer with `p_items` unchanged. Once this body accepts the two keys, the
-- welded path carries them too. Re-issuing that function here would risk replacing a
-- live body with a different authored body, which is not this milestone's decision.
--
-- LIVE-SCHEMA LIMITATION (STATED, NOT WORKED AROUND)
--
-- The live item key is `(project_id, review_revision, review_package_id)`. Two review
-- instances of one project cannot both own a row at the same revision and package on
-- that key; the instance-qualified key is an authored-but-unapplied file that this
-- migration neither applies nor replaces. Consequently this change records a durable
-- reference attributable to the instance NAMED ON ITS ROW; it does not, and does not
-- claim to, make two same-revision instances coexistent. That remains a separate,
-- unauthorised key change.
-- ======================================================================================

begin;

-- --------------------------------------------------------------------------------------
-- 1. PREFLIGHT — refuse rather than guess which body/key/ACL is live.
-- --------------------------------------------------------------------------------------
do $$
declare
    v_writer    regprocedure;
    v_overload  integer;
    v_body      text;
    v_nullable  text;
    v_key       text;
    v_secdef    boolean;
    v_volatile  "char";
    v_config    text[];
    v_cost      real;
begin
    v_writer := to_regprocedure(
        'public.record_connection_review_snapshot(uuid,integer,text,text,text,text,uuid)');
    if v_writer is null then
        raise exception
            'M67H_REFUSED_WRITER_SIGNATURE: the 7-argument instance-aware snapshot '
            'writer is absent; nothing was applied'
            using errcode = 'P0001';
    end if;

    select count(*)
      into v_overload
      from pg_proc p
      join pg_namespace n on n.oid = p.pronamespace
     where n.nspname = 'public'
       and p.proname = 'record_connection_review_snapshot';
    if v_overload <> 1 then
        raise exception
            'M67H_REFUSED_WRITER_OVERLOAD: % functions named '
            'record_connection_review_snapshot exist; PostgREST cannot choose one and '
            'this file will not replace an ambiguous set', v_overload
            using errcode = 'P0001';
    end if;

    -- `create or replace` that omits an attribute RESETS it. If the live writer
    -- carries hardening this file does not restate (SECURITY DEFINER, a fixed
    -- search_path, a non-default volatility or cost), replacing it would silently
    -- strip that protection. Refuse instead of guessing.
    select p.prosecdef, p.provolatile, p.proconfig, p.procost
      into v_secdef, v_volatile, v_config, v_cost
      from pg_proc p
     where p.oid = v_writer;
    if v_secdef
       or v_volatile <> 'v'
       or v_config is not null
       or v_cost is distinct from 100::real then
        raise exception
            'M67H_REFUSED_WRITER_ATTRIBUTES: the live writer carries non-default '
            'attributes (security_definer=%, volatility=%, config=%, cost=%); a same-'
            'signature replacement would reset them, so nothing was applied',
            v_secdef, v_volatile, v_config, v_cost
            using errcode = 'P0001';
    end if;

    select pg_get_functiondef(v_writer) into v_body;
    if position('SNAPSHOT_REFUSED_CHAIN_WITHOUT_INSTANCE' in v_body) = 0
       or position('pg_advisory_xact_lock' in v_body) = 0 then
        raise exception
            'M67H_REFUSED_WRITER_BODY: the live writer is not the K2 lineage this file '
            'reproduces. A different authored body is unapplied or the applied state is '
            'unknown; replace no writer and apply nothing'
            using errcode = 'P0001';
    end if;

    select is_nullable into v_nullable
      from information_schema.columns
     where table_schema = 'public'
       and table_name = 'connection_review_items'
       and column_name = 'review_instance_id';
    if v_nullable is distinct from 'YES' then
        raise exception
            'M67H_REFUSED_INSTANCE_COLUMN: connection_review_items has no nullable '
            'review_instance_id column; the K1C-1 expand step is not live'
            using errcode = 'P0001';
    end if;

    -- The writer references these objects; plpgsql does not validate them at CREATE.
    if not exists (
        select 1 from information_schema.columns
         where table_schema = 'public'
           and table_name = 'connection_review_snapshots'
           and column_name = 'review_instance_id'
    ) or to_regclass('public.connection_review_instances') is null then
        raise exception
            'M67H_REFUSED_INSTANCE_SCHEMA: the snapshot header instance column or the '
            'instance registry is absent; nothing was applied'
            using errcode = 'P0001';
    end if;

    if exists (
        select 1 from information_schema.columns
         where table_schema = 'public'
           and table_name = 'connection_review_items'
           and column_name in ('durable_artifact_path', 'durable_artifact_sha256')
    ) then
        raise exception
            'M67H_REFUSED_COLUMNS_PRESENT: at least one durable artifact column already '
            'exists; this file is not idempotent and will not guess whether it was applied'
            using errcode = 'P0001';
    end if;

    select array_to_string(array_agg(a.attname order by k.ord), ',')
      into v_key
      from pg_index i
      cross join lateral unnest(i.indkey::smallint[]) with ordinality as k(attnum, ord)
      join pg_attribute a
        on a.attrelid = i.indrelid and a.attnum = k.attnum
     where i.indrelid = 'public.connection_review_items'::regclass
       and i.indisprimary;
    if v_key is distinct from 'project_id,review_revision,review_package_id' then
        raise exception
            'M67H_REFUSED_KEY_MOVED: the item primary key is %, not the live '
            'project-scoped key this file was written against; nothing was applied. '
            'APPLY ORDER: K1C-1 -> M67H -> M67H1; the K1B draft must never run.', v_key
            using errcode = 'P0001';
    end if;
end $$;

-- Capture the ACL before `create or replace`; the postflight below asserts it is
-- byte-identical afterwards. No GRANT or REVOKE appears in this file.
create temporary table m67h_writer_acl on commit drop as
select coalesce(p.proacl::text, '') as acl
  from pg_proc p
 where p.oid = to_regprocedure(
     'public.record_connection_review_snapshot(uuid,integer,text,text,text,text,uuid)');

-- --------------------------------------------------------------------------------------
-- 2. THE COLUMNS — nullable, no default, no backfill.
-- --------------------------------------------------------------------------------------
alter table public.connection_review_items
    add column durable_artifact_path text,
    add column durable_artifact_sha256 text,
    add constraint connection_review_items_durable_artifact_pair_check
        check ((durable_artifact_path is null) = (durable_artifact_sha256 is null)),
    add constraint connection_review_items_durable_artifact_sha256_check
        check (durable_artifact_sha256 is null
               or durable_artifact_sha256 ~ '^[0-9a-f]{64}$'),
    add constraint connection_review_items_durable_artifact_path_check
        check (durable_artifact_path is null
               or (btrim(durable_artifact_path) <> ''
                   and durable_artifact_path = btrim(durable_artifact_path)
                   and length(durable_artifact_path) <= 1024
                   and durable_artifact_path !~ '^/'
                   and position(chr(92) in durable_artifact_path) = 0
                   and position('//' in durable_artifact_path) = 0
                   and durable_artifact_path !~ '(^|/)\.\.?(/|$)'
                   and durable_artifact_path !~ '(^|/)[[:space:]]+(/|$)'
                   and durable_artifact_path ~ '/fabrication\.pdf$'));

-- --------------------------------------------------------------------------------------
-- 3. THE WRITER — K2's body verbatim, with only the two item columns added.
-- --------------------------------------------------------------------------------------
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

            if p_review_revision <> 0 then
                raise exception
                    'SNAPSHOT_REFUSED_REVISION_GAP: project % records no revision; '
                    'revision % was offered, and a review chain begins at revision 0',
                    p_project_id, p_review_revision
                    using errcode = 'P0001';
            end if;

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
             evidence, provenance, tasks, generated_files,
             durable_artifact_path, durable_artifact_sha256)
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
             v_item->'generated_files',
             v_item->>'durable_artifact_path',
             v_item->>'durable_artifact_sha256');
    end loop;
end;
$$;

-- --------------------------------------------------------------------------------------
-- 4. POSTFLIGHT — the signature, ACL and constraints are what this file says they are.
-- --------------------------------------------------------------------------------------
do $$
declare
    v_acl_before text;
    v_acl_after  text;
    v_missing    integer;
    v_secdef     boolean;
    v_volatile   "char";
    v_config     text[];
    v_cost       real;
begin
    select acl into v_acl_before from m67h_writer_acl;
    select coalesce(p.proacl::text, '') into v_acl_after
      from pg_proc p
     where p.oid = to_regprocedure(
         'public.record_connection_review_snapshot(uuid,integer,text,text,text,text,uuid)');
    if v_acl_before is distinct from v_acl_after then
        raise exception
            'M67H_REFUSED_ACL_CHANGED: replacing the writer changed its privileges; '
            'the transaction is rolled back'
            using errcode = 'P0001';
    end if;

    -- The replacement must not have introduced hardening it did not declare either.
    select p.prosecdef, p.provolatile, p.proconfig, p.procost
      into v_secdef, v_volatile, v_config, v_cost
      from pg_proc p
     where p.oid = to_regprocedure(
         'public.record_connection_review_snapshot(uuid,integer,text,text,text,text,uuid)');
    if v_secdef
       or v_volatile <> 'v'
       or v_config is not null
       or v_cost is distinct from 100::real then
        raise exception
            'M67H_REFUSED_WRITER_ATTRIBUTES_CHANGED: the replacement writer has '
            'non-default attributes; the transaction is rolled back'
            using errcode = 'P0001';
    end if;

    select count(*) into v_missing
      from (values ('durable_artifact_path'), ('durable_artifact_sha256')) as wanted(name)
     where not exists (
         select 1 from information_schema.columns c
          where c.table_schema = 'public'
            and c.table_name = 'connection_review_items'
            and c.column_name = wanted.name
            and c.data_type = 'text'
            and c.is_nullable = 'YES'
     );
    if v_missing <> 0 then
        raise exception
            'M67H_REFUSED_COLUMN_SHAPE: % durable artifact column(s) are missing or not '
            'nullable text; the transaction is rolled back', v_missing
            using errcode = 'P0001';
    end if;
end $$;

commit;

-- The writer body and the table's column set changed; drop the cached description.
notify pgrst, 'reload schema';
