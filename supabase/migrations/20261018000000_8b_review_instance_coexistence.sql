-- ======================================================================================
-- STAGE 8B — COEXISTENCE DECISIONS BETWEEN A LEGACY REVIEW CHAIN AND A DOCUMENT'S OWN.
--
-- ####################################################################################
-- # AUTHORED, NOT APPLIED. No statement in this file has been executed against any   #
-- # database. Applying it is a separate, credentialed operator decision.              #
-- ####################################################################################
--
-- WHY THIS FILE EXISTS
--
-- A review instance is `(project_id, selected_document_id)`. Every chain recorded before a
-- document was part of that identity carries NULL there — K1A left them so deliberately, and
-- the resolver refuses to give a named document to such a chain, because whether that chain
-- IS the document's picture is exactly what its row does not say.
--
-- So the model can state "this chain's picture is document X" (the column) and "unstated"
-- (NULL). It cannot state "this chain's picture is NOT document X" — and without that third
-- statement, a document can never gain its own chain beside a legacy one, and the refusal is
-- permanent by construction rather than by judgement.
--
-- This file is that third statement. It is a DECISION about coexistence, made by a human,
-- recorded once and never rewritten.
--
-- WHAT IT DOES NOT DO, AND THE POINT OF THE DESIGN
--
-- It does not relabel anything. `connection_review_instances` is not named in an UPDATE, no
-- lineage column is written, and the legacy chain, its revisions and its evidence are
-- untouched. A decision here says what a document's review MAY be; it never says what a
-- legacy chain WAS.
--
-- THE HEAD OF A DECISION GROUP
--
-- Every row is a decision. A correction is a NEW row naming the row it supersedes in
-- `supersedes_id`; the superseded row is not touched — no `superseded_by`, no status column.
-- The EFFECTIVE decision is the row in the group that no other row names in `supersedes_id`.
-- It is computed by reading, never stored.
--
-- NO CONSTRAINT CAN ENFORCE THAT, AND THIS FILE DOES NOT PRETEND OTHERWISE
--
-- A partial unique index can only test columns of the row itself. "Nothing supersedes me" is
-- a predicate over OTHER rows, which an index cannot express, and the append-only trigger
-- forbids the UPDATE that a `superseded_by` model would need. So the single-head invariant is
-- held by the ADVISORY LOCK below, taken inside the one transaction the recording function
-- is. The triggers refuse every malformed history they can see; they are not, and do not
-- claim to be, the serialisation mechanism.
--
-- WHY THE WRITE IS A FUNCTION AND NOT AN INSERT
--
-- The application speaks PostgREST over HTTP, and PostgREST executes each request in its own
-- transaction. A transaction-scoped advisory lock issued as a standalone request is released
-- at that request's own commit — it would serialise nothing while looking correct in the
-- source. Every advisory lock in this repository lives inside a plpgsql body for that reason,
-- and this one does too: lock, head read, validation and insert share one transaction because
-- they are one function call.
--
-- THE TABLE IS CLOSED TO DIRECT INSERT
--
-- `service_role` is granted SELECT and NOT INSERT. The function is the only route in, which
-- is what makes the lock unavoidable rather than merely recommended.
--
-- SECURITY DEFINER IS USED DELIBERATELY, AND PINNED TO `pg_catalog, pg_temp`
--
-- The function must insert where `service_role` cannot, so it runs as its owner. A definer
-- function with an inherited search path is the classic escalation hole.
--
-- The pin is `pg_catalog, pg_temp` and NOT `pg_catalog, public`, and the difference is the
-- whole point. PostgreSQL searches the TEMPORARY schema first for relation names EVEN WHEN
-- `pg_temp` is not listed in `search_path` — so a pin that omits it does not remove that
-- first position, it only leaves it implicit. Listing `pg_temp` explicitly and LAST puts it
-- out of the way, and `public` is absent precisely because nothing in the body is
-- unqualified: every application object is reached by its full name.
--
-- THE OWNER CAN BYPASS THIS FUNCTION, AND IT IS NOT CLAIMED OTHERWISE
--
-- The INSERT revoke below binds `service_role`; nothing binds the table's OWNER, and no
-- definer function can defend its table against its own owner. An operator holding the owner
-- credential can insert a decision row without the lock, and could thereby record a history
-- the reader then refuses (a fork, a cycle, two heads). APPLICATION WRITES MUST GO THROUGH
-- THIS FUNCTION ONLY, and the owner credential is not an application credential.
--
-- This is the first definer function on the review path; its owner and its effective
-- `search_path` are to be VERIFIED after apply, not assumed.
-- ======================================================================================

begin;

-- --------------------------------------------------------------------------------------
-- 1. The decision record. Append-only: a decision is never edited and never deleted.
-- --------------------------------------------------------------------------------------
create table if not exists public.review_instance_coexistence_decisions (
    id                  uuid        primary key default gen_random_uuid(),

    -- The project both the instance and the document must belong to. See the composite
    -- foreign key below: this column is not decoration, it is half of the instance's key.
    project_id          uuid        not null,

    -- The legacy review instance this decision is about, and the document whose review it
    -- concerns.
    legacy_instance_id  uuid        not null,
    document_id         uuid        not null,

    -- RESOLVED_SEPARATE: an authorised human determines the document needs a review chain
    --   OF ITS OWN, beside the legacy chain. It asserts NOTHING about what the legacy chain
    --   historically represented.
    -- RESOLVED_SAME: an authorised human determines the document belongs to the same review
    --   identity as the legacy chain. The system then REFUSES to create a separate chain and
    --   does NOT assign the document to the legacy instance — stating a document on a legacy
    --   chain is a separate, explicitly authorised identity operation that does not exist
    --   here and must not be smuggled in through this record.
    decision_kind       text        not null,

    -- Required in every row, including every superseding one. A correction carries its own
    -- reviewer and its own reason; it inherits neither.
    rationale           text        not null,
    reviewer            text        not null,
    recorded_at         timestamptz not null default now(),

    -- The row this decision supersedes, or NULL for an initial decision. The superseded row
    -- is never modified: this pointer is the whole of the correction.
    supersedes_id       uuid        references public.review_instance_coexistence_decisions(id),

    constraint review_instance_coexistence_decisions_kind_check
        check (decision_kind in ('RESOLVED_SEPARATE', 'RESOLVED_SAME')),

    constraint review_instance_coexistence_decisions_rationale_check
        check (btrim(rationale) <> ''),

    constraint review_instance_coexistence_decisions_reviewer_check
        check (btrim(reviewer) <> ''),

    constraint review_instance_coexistence_decisions_no_self_supersede
        check (supersedes_id is distinct from id),

    -- SAME-PROJECT OWNERSHIP, INSTANCE SIDE, ENFORCED BY THE DATABASE. `(id, project_id)` is
    -- the unique key the registry's own file created and left unused precisely so a composite
    -- foreign key could be added without touching that table. With it, a decision naming an
    -- instance from another project is not merely refused by code — it cannot be stored.
    constraint review_instance_coexistence_decisions_instance_fkey
        foreign key (legacy_instance_id, project_id)
        references public.connection_review_instances (id, project_id) on delete restrict
);

-- The lookups are always by the pair.
create index if not exists review_instance_coexistence_decisions_pair_idx
    on public.review_instance_coexistence_decisions
       (project_id, legacy_instance_id, document_id);

-- --------------------------------------------------------------------------------------
-- 2. SAME-PROJECT OWNERSHIP, DOCUMENT SIDE — a trigger, because the key does not exist.
--
--    `project_documents` carries `id uuid primary key` and NO `(id, project_id)` unique key,
--    so a composite foreign key is not available without adding one to an applied table.
--    This is the shape the mark-identity and membership decision files already use for their
--    own cited document: a BEFORE INSERT guard reading ownership with `for share`, so the
--    ownership cannot move between the check and the insert.
-- --------------------------------------------------------------------------------------
create or replace function public.review_instance_coexistence_document_guard()
returns trigger
language plpgsql
as $$
declare
    v_owner uuid;
begin
    select d.project_id into v_owner
      from public.project_documents d
     where d.id = new.document_id
       for share;

    if not found then
        raise exception
            'COEXISTENCE_REFUSED_DOCUMENT_UNKNOWN: document % does not exist, so no decision '
            'is recorded about it', new.document_id
            using errcode = 'P0001';
    end if;
    if v_owner is distinct from new.project_id then
        raise exception
            'COEXISTENCE_REFUSED_DOCUMENT_NOT_OF_PROJECT: document % belongs to project %, '
            'not to %; a decision never crosses a project boundary',
            new.document_id, v_owner, new.project_id
            using errcode = 'P0001';
    end if;
    return new;
end;
$$;

create trigger review_instance_coexistence_document_guard
    before insert on public.review_instance_coexistence_decisions
    for each row execute function public.review_instance_coexistence_document_guard();

-- --------------------------------------------------------------------------------------
-- 3. APPEND-ONLY, for every role. A decision is never rewritten and never removed.
-- --------------------------------------------------------------------------------------
create or replace function public.review_instance_coexistence_append_only()
returns trigger
language plpgsql
as $$
begin
    raise exception
        'COEXISTENCE_REFUSED_APPEND_ONLY: % on %.% is refused; a recorded coexistence '
        'decision is never rewritten and never removed, and a correction is a new row',
        tg_op, tg_table_schema, tg_table_name
        using errcode = 'P0001';
end;
$$;

create trigger review_instance_coexistence_append_only
    before update or delete on public.review_instance_coexistence_decisions
    for each row execute function public.review_instance_coexistence_append_only();

-- --------------------------------------------------------------------------------------
-- 4. THE ONE WRITE PATH. Lock, head read, validation and insert inside one transaction.
--
--    Order, and every step of it is load-bearing:
--      1. shape refusals, before anything is read or locked;
--      2. the ADVISORY LOCK, before any read of the group — a lock taken after the read
--         would not cover the read;
--      3. the effective head: the row in this group nothing supersedes;
--      4. the supersession rules, stated once, against that head;
--      5. one insert;
--      6. the row, returned.
-- --------------------------------------------------------------------------------------
create function public.record_review_instance_coexistence_decision(
    p_project_id         uuid,
    p_legacy_instance_id uuid,
    p_document_id        uuid,
    p_decision_kind      text,
    p_rationale          text,
    p_reviewer           text,
    p_supersedes_id      uuid default null
)
returns json
language plpgsql
security definer
set search_path = pg_catalog, pg_temp
as $$
declare
    v_head_id   uuid;
    v_head_kind text;
    v_row       public.review_instance_coexistence_decisions%rowtype;
begin
    -- (1) SHAPE, before the lock and before any read.
    if p_project_id is null or p_legacy_instance_id is null or p_document_id is null then
        raise exception
            'COEXISTENCE_REFUSED_MISSING_ADDRESS: a decision names the project, the legacy '
            'instance and the document it is about, and one of the three is absent'
            using errcode = 'P0001';
    end if;
    if p_decision_kind is null
       or p_decision_kind not in ('RESOLVED_SEPARATE', 'RESOLVED_SAME') then
        raise exception
            'COEXISTENCE_REFUSED_KIND: decision_kind is % rather than one of '
            '(RESOLVED_SEPARATE, RESOLVED_SAME)', coalesce(p_decision_kind, 'absent')
            using errcode = 'P0001';
    end if;
    if p_rationale is null or btrim(p_rationale) = '' then
        raise exception
            'COEXISTENCE_REFUSED_RATIONALE: a decision states why it was taken; an '
            'unexplained decision is not recordable'
            using errcode = 'P0001';
    end if;
    if p_reviewer is null or btrim(p_reviewer) = '' then
        raise exception
            'COEXISTENCE_REFUSED_REVIEWER: a decision names the authenticated reviewer it '
            'was taken by; an empty reviewer is not an unidentified one'
            using errcode = 'P0001';
    end if;

    -- (2) THE LOCK. Transaction-scoped, keyed on the PAIR, taken before any read of the
    -- group. Two simultaneous decisions for one pair serialise here; decisions for two
    -- different documents are independent invariants and deliberately do not.
    -- `hashtextextended` is a hash: a collision would serialise two unrelated pairs, which
    -- is the safe direction and never a correctness failure.
    perform pg_advisory_xact_lock(
        hashtextextended(p_legacy_instance_id::text || ':' || p_document_id::text, 0));

    -- (3) THE EFFECTIVE HEAD. The row in this group that no other row supersedes. The
    -- function's own transaction holds the lock, so this read cannot race a competitor.
    select d.id, d.decision_kind
      into v_head_id, v_head_kind
      from public.review_instance_coexistence_decisions as d
     where d.project_id         = p_project_id
       and d.legacy_instance_id = p_legacy_instance_id
       and d.document_id        = p_document_id
       and not exists (
             select 1 from public.review_instance_coexistence_decisions as s
              where s.supersedes_id = d.id);

    -- (4) THE SUPERSESSION RULES, stated once against the head.
    if v_head_id is null then
        -- No decision has ever been made for this pair. Only an INITIAL decision is legal:
        -- naming a superseded row when there is no head is a correction of nothing.
        if p_supersedes_id is not null then
            raise exception
                'COEXISTENCE_REFUSED_NO_HEAD_TO_SUPERSEDE: no decision is recorded for this '
                'instance and document, so % supersedes nothing',
                p_supersedes_id
                using errcode = 'P0001';
        end if;
    else
        if p_supersedes_id is null then
            raise exception
                'COEXISTENCE_REFUSED_DUPLICATE_INITIAL: a decision for this instance and '
                'document is already recorded (% , %); changing it is a CORRECTION, which '
                'names the decision it supersedes', v_head_id, v_head_kind
                using errcode = 'P0001';
        end if;
        -- One rule covers three refusals: a superseded row, a row from another pair, and a
        -- row that does not exist at all. Only the CURRENT HEAD may be superseded.
        if p_supersedes_id <> v_head_id then
            raise exception
                'COEXISTENCE_REFUSED_NOT_CURRENT_HEAD: % is not the current decision for this '
                'instance and document (that is %); a correction supersedes the head and '
                'nothing else, and a decision already superseded is never corrected',
                p_supersedes_id, v_head_id
                using errcode = 'P0001';
        end if;
    end if;

    -- (5) ONE INSERT. The row is immutable from here.
    insert into public.review_instance_coexistence_decisions
        (project_id, legacy_instance_id, document_id, decision_kind,
         rationale, reviewer, supersedes_id)
    values
        (p_project_id, p_legacy_instance_id, p_document_id, p_decision_kind,
         p_rationale, p_reviewer, p_supersedes_id)
    returning * into v_row;

    -- (6) THE ROW, as recorded.
    return json_build_object(
        'id',                 v_row.id,
        'project_id',         v_row.project_id,
        'legacy_instance_id', v_row.legacy_instance_id,
        'document_id',        v_row.document_id,
        'decision_kind',      v_row.decision_kind,
        'reviewer',           v_row.reviewer,
        'recorded_at',        v_row.recorded_at,
        'supersedes_id',      v_row.supersedes_id
    );
end;
$$;

-- --------------------------------------------------------------------------------------
-- 5. RLS AND PRIVILEGES.
--
--    RLS is enabled with ZERO policies, so no browser role is admitted by any policy. The
--    grants then say the only thing left to say:
--
--      * the browser roles reach neither the table nor either function;
--      * `service_role` may READ decisions and EXECUTE the one write path;
--      * `service_role` may NOT insert, update, delete or truncate the table — the function
--        is the only route in, which is what makes the advisory lock unavoidable;
--      * the two trigger functions are revoked from the browser roles. Their privilege is
--        checked when the TRIGGER is created, not when it fires.
-- --------------------------------------------------------------------------------------
alter table public.review_instance_coexistence_decisions enable row level security;

revoke all on table public.review_instance_coexistence_decisions
    from public, anon, authenticated;
revoke all on table public.review_instance_coexistence_decisions from service_role;
grant select on table public.review_instance_coexistence_decisions to service_role;

revoke all on function public.review_instance_coexistence_document_guard()
    from public, anon, authenticated;
revoke all on function public.review_instance_coexistence_append_only()
    from public, anon, authenticated;

-- A freshly created function is EXECUTE-able by PUBLIC. The revoke is load-bearing, not
-- cosmetic — and the grant to `service_role` is the authorisation; `SECURITY DEFINER` above
-- only supplies the privilege the body needs in order to insert.
revoke all on function public.record_review_instance_coexistence_decision(
    uuid, uuid, uuid, text, text, text, uuid) from public, anon, authenticated;
grant execute on function public.record_review_instance_coexistence_decision(
    uuid, uuid, uuid, text, text, text, uuid) to service_role;

commit;

-- The REST surface caches the schema and the function list; without this it keeps describing
-- the database as it was.
notify pgrst, 'reload schema';
