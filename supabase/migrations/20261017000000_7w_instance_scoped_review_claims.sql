-- ======================================================================================
-- STAGE 7W — THE REVIEW CLAIM BECOMES INSTANCE-SCOPED.
--
-- ####################################################################################
-- # AUTHORED, NOT APPLIED. No statement in this file has been executed against any   #
-- # database, live or otherwise. Applying it is a separate, credentialed operator     #
-- # decision. It SUPERSEDES the claim file that is live today; it does not edit it.   #
-- ####################################################################################
--
-- WHY A SEPARATE FILE RATHER THAN AN EDIT
--
-- The claim table and both claim functions are in a file that is APPLIED. Rewriting an
-- applied file would mean the database holds one body and the repository another, with
-- nothing recording which. This file is the superseding step: it changes the table by
-- ALTER, replaces both functions, and leaves the applied file exactly as it is as the record
-- of what that step did.
--
-- THE DEFECT
--
-- A claim is keyed `(project_id)` alone — a PRIMARY KEY over one column — so a project holds
-- AT MOST ONE claim. That was right while a project had exactly one review chain. It is
-- wrong now that a review is a review OF ONE DOCUMENT: two reviewers working on one
-- project's ISO and ASSY drawings hold the SAME claim, so the second is refused with
-- `CLAIM_REFUSED_ACTIVE` for no correctness reason at all. The claim is a work-saving device,
-- not a correctness barrier (its own file says so), and refusing work that does not conflict
-- is the opposite of what it is for.
--
-- The correctness barrier is unchanged and untouched: it is the advisory lock and the
-- sequential-revision rule inside the review-snapshot writer, which still serialise every
-- writer of one project.
--
-- THE RULE, IN FULL
--
--     instances for the project   what the claim is keyed by
--     --------------------------  --------------------------------------------------
--     0 instances, call names none  (project, SENTINEL) — the project-scoped claim
--     n instances, call names none  (project, SENTINEL) — the project-scoped claim
--     1 instance, call names it     (project, that instance)
--     2 or more, call names one     (project, that instance)
--
-- THE SENTINEL, AND WHY NOT A NULL
--
-- The project-scoped claim keeps its own key: the all-zero UUID, `00000000-0000-0000-0000-
-- 000000000000`. It is a SENTINEL and not `NULL` for one reason that decides it: a primary
-- key cannot contain NULL, and a plain unique constraint over `(project_id,
-- review_instance_id)` treats every NULL as DISTINCT — so `NULL` would permit a project to
-- hold any number of project-scoped claims at once, and "one project-scoped claim" is exactly
-- the rule this file must not lose. `coalesce(p_review_instance_id, sentinel)` states it
-- once, in the database, where the key is.
--
-- The sentinel is NOT an instance id. No row of the review-instance registry can carry it
-- (that registry's ids are `gen_random_uuid()`), so no instance claim and the project-scoped
-- claim can ever collide, and the value is never read as a picture by anything.
--
-- WHAT IS DELIBERATELY UNCHANGED
--
-- The advisory lock, and its being PROJECT-scoped: two instances of one project still
-- serialise against each other for the length of one transaction, which is a superset of the
-- instance-scoped lock the design eventually wants and can only be more conservative than
-- today, never less. The lease, its bounds, and `clock_timestamp()` rather than `now()`. Every
-- refusal code and every refusal message. The holder being provenance. The token being the
-- only thing that releases. RLS, and the grants — which ARE restated for the new signatures
-- because a freshly created function is EXECUTE-able by PUBLIC and the dropped originals had
-- that revoked from them.
--
-- The two old signatures are DROPPED rather than replaced in place: `create or replace` with
-- an added parameter would create a SECOND overload rather than replacing this one, and the
-- REST surface cannot choose between two candidates for one name. Both new functions give the
-- instance parameter a DEFAULT, so a caller that does not name one sends exactly the argument
-- list it sends today and still resolves to one function.
-- ======================================================================================

begin;

-- --------------------------------------------------------------------------------------
-- 0. THE BEFORE PICTURE, AND THE SENTINEL THE GUARD COMPARES AGAINST.
--
--    The only way to prove, inside this transaction, that the claim rows this file FOUND are
--    the claim rows it LEAVES is to record them before it touches anything: once the ALTER
--    below has run, every pre-existing row reads as the sentinel and the original state is
--    unrecoverable. This table holds that state.
--
--    The second column is a REFERENCE DEFAULT, not data. It carries the same constant on a
--    column of the same type, so `pg_get_expr` renders it through the same PostgreSQL code
--    path that renders the claim column's own default. The guard's comparison is therefore
--    between two expressions rendered by ONE version: immune to how any version chooses to
--    spell a uuid constant, and equal only when the two expressions are the same expression.
--    NOTHING IS EXECUTED to produce it.
--
--    WHY THE LOCK IS `ACCESS EXCLUSIVE`.
--
--    Not because the ALTERs need it — they take it themselves, so this file cannot deadlock
--    on a lock UPGRADE. It is taken first so that the SNAPSHOT below is transactionally
--    consistent with the ALTERs that follow: a plain SELECT would leave a window in which a
--    concurrent acquisition inserts a row between the snapshot and the first ALTER, and the
--    guard would then refuse a migration for a state that changed under it rather than
--    because of it. ACCESS EXCLUSIVE conflicts with every lock a claim caller takes — ROW
--    SHARE for `FOR UPDATE`, ROW EXCLUSIVE for INSERT and UPDATE, ACCESS SHARE for a plain
--    SELECT — so every caller queues at its first access to the table and proceeds against
--    the new schema once this file commits. It is a superset of what the ALTER would take
--    anyway, so it adds no new blocking beyond holding it marginally longer.
--
--    TEMPORARY and `on commit drop`: gone the instant this file finishes, invisible to every
--    other session. Deliberately NOT `if not exists` — a stale baseline from an earlier
--    attempt would make the guard compare against the wrong rows, so a name clash must fail
--    loudly rather than be reused.
-- --------------------------------------------------------------------------------------
lock table public.project_review_claims in access exclusive mode;

create temporary table _7w_claim_rows_before on commit drop as
select project_id, holder, claim_token, acquired_at, lease_expires_at
  from public.project_review_claims;

alter table _7w_claim_rows_before
    add column sentinel_reference uuid not null
        default '00000000-0000-0000-0000-000000000000';

-- --------------------------------------------------------------------------------------
-- 1. The column. NOT NULL with a sentinel default, so every existing row KEEPS EXACTLY THE
--    CLAIM IT HAD and every legacy call that names no instance still resolves to the claim
--    it made.
--
--    THE TABLE IS NOT EMPTY. The verified live state holds one row — a project-scoped claim
--    whose lease has expired — and this file must carry it across unchanged, under the
--    sentinel, not overwrite it and not discard it. Section 0 records that row before
--    anything is altered and section 5 proves it survived; the guard refuses to commit if it
--    did not. The live project id is deliberately not named here: this file must behave the
--    same on a database whose one row belongs to a different project.
-- --------------------------------------------------------------------------------------
alter table public.project_review_claims
    add column if not exists review_instance_id uuid not null
        default '00000000-0000-0000-0000-000000000000';

-- --------------------------------------------------------------------------------------
-- 2. The key moves from the project to the project AND its picture.
--
--    The old primary key is dropped and the new one added in the same transaction, so no
--    window exists in which the table has no key. The new key is a SUPERSET of the old one
--    for the sentinel case: a project can still hold at most one project-scoped claim,
--    because `(project_id, sentinel)` is one row.
-- --------------------------------------------------------------------------------------
alter table public.project_review_claims
    drop constraint project_review_claims_pkey;

alter table public.project_review_claims
    add constraint project_review_claims_pkey
        primary key (project_id, review_instance_id);

-- --------------------------------------------------------------------------------------
-- 3. The two writers, replaced. Both bodies are the live bodies with the instance added to
--    the key they address; the advisory lock, the lease arithmetic, the takeover rule, every
--    refusal and every message are unchanged.
-- --------------------------------------------------------------------------------------
drop function public.acquire_project_review_claim(uuid, text, integer);
drop function public.release_project_review_claim(uuid, uuid);

-- Each body below is the LIVE body, reproduced statement for statement, with the review
-- instance added to the key it addresses and to the row it writes. The refusal messages, the
-- branch order, the `for update` row lock, the `clock_timestamp()` arithmetic, the takeover
-- rule and the returned payload are unchanged — including `json_build_object` returning the
-- same four keys. A paraphrase here would be a different mechanism wearing this one's name.
create function public.acquire_project_review_claim(
    p_project_id         uuid,
    p_holder             text,
    p_lease_seconds      integer,
    p_review_instance_id uuid default null
)
returns json
language plpgsql
as $$
declare
    v_instance uuid := coalesce(
        p_review_instance_id, '00000000-0000-0000-0000-000000000000'::uuid
    );
    v_held     timestamptz;
    v_token    uuid;
    v_acquired timestamptz;
    v_expires  timestamptz;
    v_took     boolean := false;
begin
    if p_holder is null or btrim(p_holder) = '' then
        raise exception
            'CLAIM_REFUSED_NO_HOLDER: a claim must name the authenticated holder it was '
            'acquired for; an empty holder is not an unidentified one'
            using errcode = 'P0001';
    end if;

    if p_lease_seconds is null or p_lease_seconds < 1 or p_lease_seconds > 86400 then
        raise exception
            'CLAIM_REFUSED_LEASE: a lease must be between 1 second and 24 hours; % was '
            'offered', coalesce(p_lease_seconds::text, 'null')
            using errcode = 'P0001';
    end if;

    -- Serialise on the project, with J22's own key derivation, so this mechanism and the
    -- review writer agree about what "the same project" is and cannot deadlock. The lock is
    -- NOT moved to the instance: a project-scoped lock is a superset of the instance-scoped
    -- one, so two instances of one project still serialise here — conservative, never less.
    perform pg_advisory_xact_lock(hashtextextended(p_project_id::text, 0));

    -- The row lock is taken in addition, and it is usable here because UPDATE is granted on
    -- this table (see the header). It serialises this read-then-write against `release`,
    -- which deliberately takes no advisory lock of its own.
    select c.lease_expires_at
      into v_held
      from public.project_review_claims c
     where c.project_id = p_project_id
       and c.review_instance_id = v_instance
       for update;

    if not found then
        -- No claim has ever existed for this project AND picture. The FK refuses an unknown
        -- project here, which is the only place a project can be unknown to this table.
        insert into public.project_review_claims
            (project_id, review_instance_id, holder, acquired_at, lease_expires_at)
        values
            (p_project_id, v_instance, p_holder, clock_timestamp(),
             clock_timestamp() + make_interval(secs => p_lease_seconds))
        returning claim_token, acquired_at, lease_expires_at
             into v_token, v_acquired, v_expires;

    elsif v_held <= clock_timestamp() then
        -- Inactive: expired, or released (release writes an expiry in the past). One branch,
        -- because those are one state. A fresh token is the point of the takeover — the
        -- previous holder's token must never release this claim.
        update public.project_review_claims
           set holder           = p_holder,
               claim_token      = gen_random_uuid(),
               acquired_at      = clock_timestamp(),
               lease_expires_at = clock_timestamp() + make_interval(secs => p_lease_seconds)
         where project_id = p_project_id
           and review_instance_id = v_instance
        returning claim_token, acquired_at, lease_expires_at
             into v_token, v_acquired, v_expires;
        v_took := true;

    else
        -- Active. The refusal states that a review is in progress and when the lease ends.
        -- It does NOT name the holder: a refusal never restates another identity's details.
        raise exception
            'CLAIM_REFUSED_ACTIVE: project % is already being reviewed under an active '
            'claim, which expires at %', p_project_id, v_held
            using errcode = 'P0001',
                  hint = 'lease_expires_at=' || v_held::text;
    end if;

    return json_build_object(
        'claim_token',      v_token,
        'acquired_at',      v_acquired,
        'lease_expires_at', v_expires,
        'took_over',        v_took
    );
end;
$$;

create function public.release_project_review_claim(
    p_project_id         uuid,
    p_claim_token        uuid,
    p_review_instance_id uuid default null
)
returns void
language plpgsql
as $$
declare
    v_instance uuid := coalesce(
        p_review_instance_id, '00000000-0000-0000-0000-000000000000'::uuid
    );
    v_token    uuid;
    v_expires  timestamptz;
begin
    -- The guard is INSIDE the update, so a concurrent duplicate release behaves exactly like
    -- a sequential one: the second finds nothing to release and refuses. Doing the check in
    -- a separate statement first would make the two call orders behave differently.
    update public.project_review_claims
       set lease_expires_at = clock_timestamp()
     where project_id = p_project_id
       and review_instance_id = v_instance
       and claim_token = p_claim_token
       and lease_expires_at > clock_timestamp();

    if found then
        return;
    end if;

    -- Nothing was released. Say precisely why, and name no holder.
    select c.claim_token, c.lease_expires_at
      into v_token, v_expires
      from public.project_review_claims c
     where c.project_id = p_project_id
       and c.review_instance_id = v_instance;

    if v_token is null then
        raise exception
            'CLAIM_REFUSED_NOT_HOLDER: project % holds no claim that this token acquired',
            p_project_id
            using errcode = 'P0001';
    end if;

    if v_token <> p_claim_token then
        raise exception
            'CLAIM_REFUSED_NOT_HOLDER: project % is not held by this token; a superseded or '
            'unknown token never releases the current claim', p_project_id
            using errcode = 'P0001';
    end if;

    -- The token matches and yet nothing was released, which has exactly one cause: the claim
    -- is no longer active. Release reuses the expiry column to record that fact, so a second
    -- release with the same token lands here rather than releasing twice.
    raise exception
        'CLAIM_REFUSED_NOT_ACTIVE: project % is no longer under an active claim (it expired '
        'at %); an inactive claim is already free and is not released again',
        p_project_id, v_expires
        using errcode = 'P0001';
end;
$$;

-- --------------------------------------------------------------------------------------
-- 4. Privileges for the two NEW functions. A freshly created function is EXECUTE-able by
--    PUBLIC, and the dropped originals had that revoked from them. Recreating the claim
--    functions without restating the revoke would hand both to the browser roles — a
--    regression, not a detail.
-- --------------------------------------------------------------------------------------
revoke all on function public.acquire_project_review_claim(uuid, text, integer, uuid)
    from public, anon, authenticated;
revoke all on function public.release_project_review_claim(uuid, uuid, uuid)
    from public, anon, authenticated;

grant execute on function public.acquire_project_review_claim(uuid, text, integer, uuid)
    to service_role;
grant execute on function public.release_project_review_claim(uuid, uuid, uuid)
    to service_role;

-- --------------------------------------------------------------------------------------
-- 5. THE GUARD. The file does not commit unless the key moved, the column is stated, its
--    default IS the sentinel, and every claim row it found is still there — unchanged, and
--    under the sentinel. A migration that silently left the old one-column key in place
--    would leave two documents of one project contending for one claim while every test of
--    the new functions passed; one that dropped or rewrote the live row would destroy the
--    record of a claim in progress.
-- --------------------------------------------------------------------------------------
do $$
declare
    v_key_columns        text[];
    v_notnull            boolean;
    v_default_expr       text;
    v_reference_expr     text;
    v_rows_before        integer;
    v_rows_after         integer;
    v_missing_from_live  integer;
    v_unexpected_in_live integer;
begin
    -- (1) THE KEY IS EXACTLY (project_id, review_instance_id), IN THAT ORDER, ON THIS TABLE.
    --
    -- `indkey` is read in KEY ORDER via WITH ORDINALITY, and only the key attributes are
    -- taken (`k.ord <= i.indnkeyatts`), so an INCLUDE column cannot pad the array. `indrelid`
    -- binds the index to `public.project_review_claims` — an unbound lookup would accept an
    -- index of the same name on another table in another schema. The whole array is compared,
    -- which refuses every state a column COUNT cannot tell apart:
    --   * no primary key at all                 -> NULL
    --   * the old one-column key                -> {project_id}
    --   * the right columns in the WRONG ORDER  -> {review_instance_id,project_id}
    --   * a key with a third column             -> three entries
    select array_agg(a.attname order by k.ord)
      into v_key_columns
      from pg_index i
      join pg_class c on c.oid = i.indrelid
      join pg_namespace n on n.oid = c.relnamespace
      join unnest(i.indkey) with ordinality as k(attnum, ord) on true
      join pg_attribute a on a.attrelid = c.oid and a.attnum = k.attnum
     where n.nspname = 'public'
       and c.relname = 'project_review_claims'
       and i.indrelid = 'public.project_review_claims'::regclass
       and i.indisprimary
       and k.ord <= i.indnkeyatts;

    if v_key_columns is distinct from array['project_id', 'review_instance_id'] then
        raise exception
            'CLAIM_REFUSED_KEY_NOT_MOVED: the claim table''s primary key is % rather than '
            '(project_id, review_instance_id) in that order; a project whose review has two '
            'documents would contend for one claim, and the same two columns in the other '
            'order is not the key this file intends to leave',
            coalesce(v_key_columns::text, 'absent')
            using errcode = 'P0001';
    end if;

    -- (2) THE COLUMN IS NOT NULL. Bound to this table in this schema; a missing column
    --     leaves the variable NULL, which `is not true` refuses.
    select a.attnotnull
      into v_notnull
      from pg_attribute a
      join pg_class c on c.oid = a.attrelid
      join pg_namespace n on n.oid = c.relnamespace
     where n.nspname = 'public'
       and c.relname = 'project_review_claims'
       and a.attrelid = 'public.project_review_claims'::regclass
       and a.attname = 'review_instance_id'
       and a.attnum > 0
       and not a.attisdropped;

    if v_notnull is not true then
        raise exception
            'CLAIM_REFUSED_INSTANCE_COLUMN_UNSTATED: the claim table''s instance column is '
            'absent or nullable, so a legacy call that named no instance would not keep the '
            'claim it had'
            using errcode = 'P0001';
    end if;

    -- (3) THE DEFAULT IS THE SENTINEL, CHECKED AS AN EXPRESSION RATHER THAN EVALUATED.
    --
    -- Both sides are rendered by `pg_get_expr` in THIS session and THIS version: the claim
    -- column's own stored default, and the reference default carried by the snapshot table.
    -- Three consequences, and they are the reason this is a comparison and not an execution:
    --
    --   * a VOLATILE default renders as its own text (`gen_random_uuid()`), which is not the
    --     reference text, so it is refused — the exact defect the presence-only check had;
    --   * a default spelled differently but denoting the same constant parses to the same
    --     node and therefore renders identically, so the check does not depend on how the
    --     statement was written;
    --   * formatting differences between PostgreSQL VERSIONS cancel, because the same version
    --     renders both sides.
    select pg_get_expr(d.adbin, d.adrelid)
      into v_default_expr
      from pg_attrdef d
      join pg_class c on c.oid = d.adrelid
      join pg_namespace n on n.oid = c.relnamespace
      join pg_attribute a on a.attrelid = c.oid and a.attnum = d.adnum
     where n.nspname = 'public'
       and c.relname = 'project_review_claims'
       and d.adrelid = 'public.project_review_claims'::regclass
       and a.attname = 'review_instance_id';

    select pg_get_expr(d.adbin, d.adrelid)
      into v_reference_expr
      from pg_attrdef d
      join pg_attribute a on a.attrelid = d.adrelid and a.attnum = d.adnum
     where d.adrelid = 'pg_temp._7w_claim_rows_before'::regclass
       and a.attname = 'sentinel_reference';

    if v_default_expr is null then
        raise exception
            'CLAIM_REFUSED_DEFAULT_ABSENT: the claim table''s instance column carries no '
            'default, so an insert that names no instance would fail outright instead of '
            'taking the project-scoped claim'
            using errcode = 'P0001';
    end if;

    if v_default_expr is distinct from v_reference_expr then
        raise exception
            'CLAIM_REFUSED_DEFAULT_NOT_SENTINEL: the instance column''s default is % rather '
            'than the all-zero sentinel''s own expression (%); a legacy claim would then be '
            'filed under an identity that is not the project-scoped one, and no two legacy '
            'calls would agree on which',
            v_default_expr, coalesce(v_reference_expr, 'absent')
            using errcode = 'P0001';
    end if;

    -- (4) THE SNAPSHOT AND THE TABLE ARE THE SAME MULTISET OF ROWS.
    --
    -- Both directions are compared with EXCEPT ALL, and both must be EMPTY. That pair of
    -- conditions is exactly multiset equality: `A EXCEPT ALL B` and `B EXCEPT ALL A` are both
    -- empty if and only if A and B hold the same rows with the same multiplicities.
    --
    -- WHY EXCEPT ALL AND NOT EXCEPT. `EXCEPT` removes duplicates from its result, so a row
    -- present twice on one side and once on the other contributes NOTHING to the difference —
    -- the very discrepancy this check exists to find would be deduplicated away. `EXCEPT ALL`
    -- subtracts by multiplicity: two occurrences against one leaves one.
    --
    -- WHY IT IS NULL-SAFE. Set operations compare rows with `IS NOT DISTINCT FROM` semantics
    -- — NULL equals NULL and differs from every non-NULL value — which is the NULL-safety a
    -- join condition has to be written by hand to get, and the reason an `=`-based comparison
    -- can silently drop a row instead of reporting it. All five snapshot columns are NOT NULL
    -- today; this comparison does not depend on that remaining true.
    --
    -- THE PROJECTION. Both sides project the same six columns: the five that ARE the snapshot
    -- — `project_id`, `holder`, `claim_token`, `acquired_at`, `lease_expires_at`, which
    -- together are every column `project_review_claims` had before this file — plus the
    -- all-zero sentinel, the value every pre-existing row must carry afterwards.
    -- `sentinel_reference` is deliberately NOT in the comparison: it is the reference carrier
    -- column (3) reads an expression from, not snapshot data.
    select count(*) into v_rows_before from _7w_claim_rows_before;
    select count(*) into v_rows_after  from public.project_review_claims;

    -- DIRECTION 1: a snapshot row that is MISSING from the table, or is present with any of
    -- its five values CHANGED, or was not placed under the sentinel.
    select count(*) into v_missing_from_live
      from (
            select before_row.project_id,
                   before_row.holder,
                   before_row.claim_token,
                   before_row.acquired_at,
                   before_row.lease_expires_at,
                   '00000000-0000-0000-0000-000000000000'::uuid as review_instance_id
              from _7w_claim_rows_before as before_row
            except all
            select after_row.project_id,
                   after_row.holder,
                   after_row.claim_token,
                   after_row.acquired_at,
                   after_row.lease_expires_at,
                   after_row.review_instance_id
              from public.project_review_claims as after_row
           ) as missing_from_live;

    if v_missing_from_live <> 0 then
        raise exception
            'CLAIM_REFUSED_ROWS_NOT_PRESERVED: % of % pre-existing claim row(s) are not '
            'present afterwards, unchanged and under the all-zero sentinel. The claim table '
            'held % row(s) before this migration and holds % now. A claim records who is '
            'reviewing; the added column must carry every row it found into the '
            'project-scoped claim without altering its holder, its token, its acquisition '
            'instant or its expiry, and this file neither discards one nor rewrites one',
            v_missing_from_live, v_rows_before, v_rows_before, v_rows_after
            using errcode = 'P0001';
    end if;

    -- DIRECTION 2: a row in the table that the snapshot does NOT account for — a row that was
    -- ADDED, or a pre-existing row left carrying an identity other than the sentinel. The
    -- second is why this direction is not merely a count: a surviving row whose
    -- review_instance_id is anything but the sentinel projects to a row the snapshot side does
    -- not hold, and is reported here by value rather than by a count that would match.
    select count(*) into v_unexpected_in_live
      from (
            select after_row.project_id,
                   after_row.holder,
                   after_row.claim_token,
                   after_row.acquired_at,
                   after_row.lease_expires_at,
                   after_row.review_instance_id
              from public.project_review_claims as after_row
            except all
            select before_row.project_id,
                   before_row.holder,
                   before_row.claim_token,
                   before_row.acquired_at,
                   before_row.lease_expires_at,
                   '00000000-0000-0000-0000-000000000000'::uuid
              from _7w_claim_rows_before as before_row
           ) as unexpected_in_live;

    if v_unexpected_in_live <> 0 then
        raise exception
            'CLAIM_REFUSED_ROWS_NOT_PRESERVED: the claim table holds % row(s) this migration '
            'does not account for; it held % row(s) before and holds % now. A row that was '
            'added would be a claim nobody took, and a pre-existing row left under an identity '
            'other than the all-zero sentinel would be invisible to the legacy call that made '
            'it',
            v_unexpected_in_live, v_rows_before, v_rows_after
            using errcode = 'P0001';
    end if;
end;
$$;

commit;

-- The REST surface caches the schema and the function list; without this it keeps offering
-- the OLD signatures — the step the persistence, claims, document-identity, plate-hole,
-- review-instance and per-document-key files record for the same reason.
notify pgrst, 'reload schema';
