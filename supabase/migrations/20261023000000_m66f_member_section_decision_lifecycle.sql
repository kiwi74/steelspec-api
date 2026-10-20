-- Milestone M66F — safe, reversible MEMBER SECTION-IDENTITY decisions.
--
-- WHY: J63E1 records a decision by (project_id, member_mark, review_revision). A mark is
-- not a member identity: two persisted steel_members rows can share one mark, a raw source
-- token can change between drawing revisions, and the only way to correct a decision was to
-- wait for a later J22 review revision that the decision route cannot create. The decision
-- also recorded no catalogue data, so a later steel_sections change silently changed what
-- an old decision meant.
--
-- WHAT THIS MIGRATION ADDS (all forward-only; no existing applied file is edited):
--   1. member_id, source_drawing_id, source_document_id, source_drawing_revision — the
--      exact persisted member and its source lineage.
--   2. decision_sequence — a DECISION-LOCAL order. A correction is a new row at
--      prior.decision_sequence + 1 at the SAME truthful review_revision; no workflow
--      revision is invented, advanced or bypassed.
--   3. supersedes_decision_id — an explicit, self-referencing, one-to-one lineage. A prior
--      decision is never edited; it remains readable as history.
--   4. catalogue_binding — the exact catalogue row values (name, family, geometry, weight,
--      catalogue version) and a sha256 digest. A changed row refuses to apply silently.
--   5. decision_contract_version — 1 for every pre-M66F row, 2 for a new member-scoped row.
--      The new NOT NULL scope is required only for version 2, so existing rows remain
--      readable and are never rewritten.
--
-- M66G2 CORRECTION (this file is still unapplied; no applied history is edited):
--   * The supersession guard's governing-prior rule now reproduces
--     validate_supersession()/governing_decisions() EXACTLY. A member's own scoped rows
--     govern whenever that member has any scoped row; only when it has none does the legacy
--     row for the mark govern. Within a partition the order is decision_sequence, then
--     review_revision, then recorded_at. The earlier max(decision_sequence) rule could not
--     tell two legacy rows for one mark at different revisions apart, because every legacy
--     row carries decision_sequence = 1.
--   * A version-2 insert is checked against the member row it names: the member must exist
--     in the same project, carry the stated member_mark, and record the stated drawing
--     token; the source drawing and source document must belong to the same project.
--   * catalogue_binding->>'name' must equal resolved_section_name for a version-2 row.
--     Family, geometry, weight and the digest remain application-enforced: the database
--     cannot read a catalogue row through a CHECK, and this migration deliberately does not
--     turn catalogue provenance into a second, divergent authority.
--
-- M66G3 CORRECTION (still unapplied): the live `public.drawings` table carries no
-- project_id. Drawing ownership is derived through the real relationship,
-- drawings.drawing_set_id -> drawing_sets.id -> drawing_sets.project_id. A missing drawing,
-- a drawing with no set, a missing drawing set, a set with no project, and a set belonging
-- to another project all refuse the version-2 insert; none is filled in.
--
-- WHAT THIS MIGRATION DOES NOT DO: it resolves no Sarsfield/Selby/A006 identity, writes no
-- decision, changes no steel_sections row, and makes no engineering approval. It is authored
-- and NOT APPLIED. No runner has executed it against any database.
--
-- ROLLBACK LIMITATION: dropping this migration's columns/constraints would destroy the
-- member scope, correction lineage and catalogue binding of any version-2 decision recorded
-- after it is applied. Recreating the old UNIQUE (project_id, member_mark, review_revision)
-- is also impossible if more than one decision for a member at one revision exists (the
-- correction this migration exists to permit). Rollback is therefore a data decision, not a
-- mechanical reverse migration. The append-only trigger remains; this file does not weaken
-- it and does not grant UPDATE or DELETE.
--
-- EXECUTION STATE: AUTHORED, NOT APPLIED.

begin;

-- --------------------------------------------------------------------------------------
-- 1. The member-scoped, correction-aware columns. All additive and nullable/defaulted so
--    every existing row is representable without a backfill.
-- --------------------------------------------------------------------------------------
alter table public.member_section_decisions
    add column if not exists member_id uuid
        references public.steel_members(id),
    add column if not exists source_drawing_id uuid
        references public.drawings(id),
    add column if not exists source_document_id uuid
        references public.project_documents(id),
    add column if not exists source_drawing_revision text,
    add column if not exists decision_sequence integer not null default 1,
    add column if not exists supersedes_decision_id uuid
        references public.member_section_decisions(id),
    add column if not exists catalogue_binding jsonb,
    add column if not exists decision_contract_version integer not null default 1;

-- The original mark/revision uniqueness is REPLACED, not merely supplemented: a legitimate
-- correction is a second row at the same truthful review revision. The member-scoped
-- sequence below is the new uniqueness. Existing legacy rows (member_id NULL) are outside
-- the partial index and remain readable exactly as they were.
alter table public.member_section_decisions
    drop constraint if exists member_section_decisions_unique_per_revision;

create unique index if not exists member_section_decisions_member_sequence_unique
    on public.member_section_decisions (project_id, member_id, decision_sequence)
    where member_id is not null;

-- Legacy rows keep their original one-decision-per-mark-per-revision uniqueness. Dropping
-- the old constraint must not make the LEGACY shape less safe; this partial index holds
-- exactly the old rule for exactly the rows that still use it.
create unique index if not exists member_section_decisions_legacy_mark_revision_unique
    on public.member_section_decisions (project_id, member_mark, review_revision)
    where member_id is null;

-- One correction per prior decision. Two competing successors are refused by the database,
-- not resolved by whichever row happens to be read last.
create unique index if not exists member_section_decisions_one_successor
    on public.member_section_decisions (supersedes_decision_id)
    where supersedes_decision_id is not null;

create index if not exists member_section_decisions_project_member
    on public.member_section_decisions (project_id, member_id, decision_sequence desc)
    where member_id is not null;

-- --------------------------------------------------------------------------------------
-- 2. Shape guards. Version 2 is the member-scoped contract; version 1 is untouched history.
-- --------------------------------------------------------------------------------------
alter table public.member_section_decisions
    add constraint member_section_decisions_contract_version_check
        check (decision_contract_version in (1, 2)),
    add constraint member_section_decisions_sequence_check
        check (decision_sequence >= 1),
    add constraint member_section_decisions_source_revision_check
        check (source_drawing_revision is null or btrim(source_drawing_revision) <> ''),
    add constraint member_section_decisions_binding_object_check
        check (catalogue_binding is null or jsonb_typeof(catalogue_binding) = 'object'),
    -- A version-2 binding names the SAME catalogue section the decision resolves to. The
    -- rest of the binding (family, geometry, weight, digest) stays application-enforced:
    -- comparing it with the live catalogue row is not expressible in a CHECK, and the
    -- decision must not silently re-read the catalogue here.
    add constraint member_section_decisions_binding_name_check
        check (
            catalogue_binding is null
            or catalogue_binding->>'name' is not distinct from resolved_section_name
        ),
    add constraint member_section_decisions_no_self_supersession_check
        check (supersedes_decision_id is null or supersedes_decision_id <> id),
    add constraint member_section_decisions_first_sequence_check
        check (
            decision_contract_version = 1
            or supersedes_decision_id is not null
            or decision_sequence = 1
        ),
    add constraint member_section_decisions_scoped_contract_check
        check (
            decision_contract_version = 1
            or (
                member_id is not null
                and source_drawing_id is not null
                and (
                    (decision_kind in ('RESOLVED_DOCUMENT', 'RESOLVED_HUMAN')
                         and catalogue_binding is not null)
                    or (decision_kind in ('UNRESOLVED', 'REJECTED')
                         and catalogue_binding is null)
                )
            )
        );

-- --------------------------------------------------------------------------------------
-- 3. Insert guard. One BEFORE INSERT trigger now enforces two families of rule:
--    (a) version-2 scope integrity — the member, source drawing and source document exist
--        in the decision's own project, the member carries the stated mark, and the
--        drawing token is the member's own raw token;
--    (b) supersession — same project, same member (a legacy prior is matched by its mark),
--        strictly later sequence, and the prior must be the CURRENT governing decision by
--        the application's own partition and ordering. Cycles are refused at the only
--        place a new row can enter; history is append-only, so a chain cannot be rotated
--        later.
-- --------------------------------------------------------------------------------------
create or replace function public.member_section_decisions_supersession_guard()
returns trigger
language plpgsql
security definer
set search_path = pg_catalog, public
as $$
declare
    prior public.member_section_decisions%rowtype;
    member_project uuid;
    member_row_mark text;
    member_raw_token text;
    drawing_set_id uuid;
    drawing_project uuid;
    document_project uuid;
    governing_id uuid;
    governing_count integer;
begin
    -- ----------------------------------------------------------------------------------
    -- A. SCOPE INTEGRITY, version 2 only. Version 1 is untouched legacy history and is
    --    deliberately outside every check in this block.
    --
    --    The foreign keys prove the referenced rows EXIST; they cannot prove that those
    --    rows belong to the decision's project, that the member carries the stated mark,
    --    or that the drawing token is the member's own raw token. Those are the facts the
    --    application validates before writing; this block makes the database refuse a
    --    direct insert that skips that validation. The drawing's project is reached
    --    through `drawing_sets`, because `public.drawings` has no project_id.
    -- ----------------------------------------------------------------------------------
    -- Version 2 requires the scope, but a version-1 row that CARRIES a member_id is a hybrid
    -- the application would still treat as scoped (governing_decisions partitions by
    -- member_id, not by contract version). Check it too. A true legacy row has member_id
    -- NULL and stays outside every check here.
    if new.decision_contract_version >= 2 or new.member_id is not null then
        select m.project_id, m.mark, m.section_name_raw
          into member_project, member_row_mark, member_raw_token
          from public.steel_members m
         where m.id = new.member_id;

        if not found then
            raise exception
                'MEMBER_DECISION_REFUSED_SCOPE_MEMBER_UNKNOWN: member % is not recorded',
                new.member_id
                using errcode = 'P0001';
        end if;

        if member_project is distinct from new.project_id then
            raise exception
                'MEMBER_DECISION_REFUSED_SCOPE_PROJECT_MISMATCH: member % belongs to '
                'project %, not %', new.member_id, member_project, new.project_id
                using errcode = 'P0001';
        end if;

        if member_row_mark is distinct from new.member_mark then
            raise exception
                'MEMBER_DECISION_REFUSED_SCOPE_MARK_MISMATCH: member % carries mark %, '
                'not %', new.member_id, member_row_mark, new.member_mark
                using errcode = 'P0001';
        end if;

        -- The drawing's own token is preserved verbatim. Only surrounding whitespace is
        -- normalised, exactly as validate_scoped_decision() does.
        if member_raw_token is null or btrim(member_raw_token) = ''
           or btrim(new.drawing_token) is distinct from btrim(member_raw_token) then
            raise exception
                'MEMBER_DECISION_REFUSED_SCOPE_TOKEN_MISMATCH: member % records raw token '
                '%, not %', new.member_id, member_raw_token, new.drawing_token
                using errcode = 'P0001';
        end if;

        -- A drawing's project is reached through its drawing SET: the live
        -- `public.drawings` table carries no project_id. The relationship is
        --   member_section_decisions.source_drawing_id -> drawings.id
        --     -> drawings.drawing_set_id -> drawing_sets.id
        --     -> drawing_sets.project_id.
        -- A missing drawing, a drawing with no set, a missing set, a set with no project,
        -- and a set belonging to another project are all refused separately.
        select d.drawing_set_id
          into drawing_set_id
          from public.drawings d
         where d.id = new.source_drawing_id;

        if not found then
            raise exception
                'MEMBER_DECISION_REFUSED_SCOPE_DRAWING_UNKNOWN: source drawing % is not '
                'recorded', new.source_drawing_id
                using errcode = 'P0001';
        end if;

        if drawing_set_id is null then
            raise exception
                'MEMBER_DECISION_REFUSED_SCOPE_DRAWING_SET_UNKNOWN: source drawing % records '
                'no drawing set', new.source_drawing_id
                using errcode = 'P0001';
        end if;

        select ds.project_id
          into drawing_project
          from public.drawing_sets ds
         where ds.id = drawing_set_id;

        if not found then
            raise exception
                'MEMBER_DECISION_REFUSED_SCOPE_DRAWING_SET_UNKNOWN: source drawing % names '
                'drawing set %, which is not recorded', new.source_drawing_id, drawing_set_id
                using errcode = 'P0001';
        end if;

        if drawing_project is null then
            raise exception
                'MEMBER_DECISION_REFUSED_SCOPE_PROJECT_UNKNOWN: drawing set % records no '
                'project', drawing_set_id
                using errcode = 'P0001';
        end if;

        if drawing_project is distinct from new.project_id then
            raise exception
                'MEMBER_DECISION_REFUSED_SCOPE_PROJECT_MISMATCH: source drawing % belongs '
                'to project %, not %', new.source_drawing_id, drawing_project, new.project_id
                using errcode = 'P0001';
        end if;

        if new.source_document_id is not null then
            select pd.project_id into document_project
              from public.project_documents pd
             where pd.id = new.source_document_id;

            if not found then
                raise exception
                    'MEMBER_DECISION_REFUSED_SCOPE_DOCUMENT_UNKNOWN: source document % is '
                    'not recorded', new.source_document_id
                    using errcode = 'P0001';
            end if;

            if document_project is distinct from new.project_id then
                raise exception
                    'MEMBER_DECISION_REFUSED_SCOPE_PROJECT_MISMATCH: source document % '
                    'belongs to project %, not %', new.source_document_id,
                    document_project, new.project_id
                    using errcode = 'P0001';
            end if;
        end if;
    end if;

    if new.decision_contract_version < 2 or new.supersedes_decision_id is null then
        return new;
    end if;

    if new.supersedes_decision_id = new.id then
        raise exception
            'MEMBER_DECISION_REFUSED_SUPERSESSION_CYCLE: a decision cannot supersede itself'
            using errcode = 'P0001';
    end if;

    select * into prior
    from public.member_section_decisions
    where id = new.supersedes_decision_id;

    if not found then
        raise exception
            'MEMBER_DECISION_REFUSED_SUPERSESSION_UNKNOWN: prior decision % is not recorded',
            new.supersedes_decision_id
            using errcode = 'P0001';
    end if;

    if prior.project_id <> new.project_id then
        raise exception
            'MEMBER_DECISION_REFUSED_SUPERSESSION_CROSS_MEMBER: prior decision % belongs '
            'to another project', prior.id
            using errcode = 'P0001';
    end if;

    if prior.member_id is not null then
        if new.member_id is distinct from prior.member_id then
            raise exception
                'MEMBER_DECISION_REFUSED_SUPERSESSION_CROSS_MEMBER: prior decision % '
                'addresses member %, not %', prior.id, prior.member_id, new.member_id
                using errcode = 'P0001';
        end if;
    else
        -- Legacy prior: only the same mark may be corrected. The new row still carries
        -- its member_id; the prior stays untouched as version-1 history.
        if new.member_id is null or prior.member_mark <> new.member_mark then
            raise exception
                'MEMBER_DECISION_REFUSED_SUPERSESSION_CROSS_MEMBER: legacy prior decision % '
                'addresses mark %, not %', prior.id, prior.member_mark, new.member_mark
                using errcode = 'P0001';
        end if;
    end if;

    if new.decision_sequence <> prior.decision_sequence + 1 then
        raise exception
            'MEMBER_DECISION_REFUSED_SUPERSESSION_NOT_GOVERNING: correction sequence % must '
            'be exactly prior sequence + 1 (%)', new.decision_sequence,
            prior.decision_sequence + 1
            using errcode = 'P0001';
    end if;

    -- The prior must be the CURRENT governing decision. This is the SAME partition and
    -- ordering as validate_supersession()/governing_decisions():
    --
    --   * Scoped rows (member_id not null) are partitioned by member_id. A member's own
    --     scoped decision governs whenever it has ANY scoped decision; legacy rows for the
    --     same mark are then IGNORED, not merged into the ordering.
    --   * Otherwise the legacy rows (member_id null) for this mark govern, partitioned by
    --     member_mark.
    --   * Within a partition the order is decision_sequence, then review_revision, then
    --     recorded_at, all descending. The earlier max(decision_sequence) rule was wrong
    --     for legacy rows: every legacy row carries sequence 1, so it could not tell a
    --     revision-1 governing row from a revision-0 older one.
    --   * A tie on the full ordering key is ambiguous and is refused rather than resolved.
    governing_id := null;
    governing_count := 0;

    if new.member_id is not null then
        with scoped as (
            select d.id, d.decision_sequence, d.review_revision, d.recorded_at
              from public.member_section_decisions d
             where d.project_id = new.project_id
               and d.member_id = new.member_id
        ), top as (
            select s.*
              from scoped s
             order by s.decision_sequence desc, s.review_revision desc, s.recorded_at desc
             limit 1
        )
        select (select count(*)
                  from scoped s
                  join top t
                    on s.decision_sequence = t.decision_sequence
                   and s.review_revision = t.review_revision
                   and s.recorded_at = t.recorded_at),
               (select t.id from top t)
          into governing_count, governing_id;
    end if;

    if governing_id is null then
        with legacy as (
            select d.id, d.decision_sequence, d.review_revision, d.recorded_at
              from public.member_section_decisions d
             where d.project_id = new.project_id
               and d.member_id is null
               and d.member_mark = new.member_mark
        ), top as (
            select l.*
              from legacy l
             order by l.decision_sequence desc, l.review_revision desc, l.recorded_at desc
             limit 1
        )
        select (select count(*)
                  from legacy l
                  join top t
                    on l.decision_sequence = t.decision_sequence
                   and l.review_revision = t.review_revision
                   and l.recorded_at = t.recorded_at),
               (select t.id from top t)
          into governing_count, governing_id;
    end if;

    if governing_id is null then
        raise exception
            'MEMBER_DECISION_REFUSED_SUPERSESSION_NOT_GOVERNING: no governing decision is '
            'recorded for member % (mark %)', new.member_id, new.member_mark
            using errcode = 'P0001';
    end if;

    if governing_count > 1 then
        raise exception
            'MEMBER_DECISION_REFUSED_SUPERSESSION_NOT_GOVERNING: the governing decision for '
            'member % (mark %) is ambiguous (% rows share the ordering key); refusing rather '
            'than choosing one', new.member_id, new.member_mark, governing_count
            using errcode = 'P0001';
    end if;

    if governing_id is distinct from prior.id then
        raise exception
            'MEMBER_DECISION_REFUSED_SUPERSESSION_NOT_GOVERNING: prior decision % is not the '
            'current governing decision for member % (mark %); the governing decision is %',
            prior.id, new.member_id, new.member_mark, governing_id
            using errcode = 'P0001';
    end if;

    return new;
end;
$$;

drop trigger if exists member_section_decisions_supersession_guard
    on public.member_section_decisions;
create trigger member_section_decisions_supersession_guard
    before insert on public.member_section_decisions
    for each row execute function public.member_section_decisions_supersession_guard();

-- The function exists only to be fired by the trigger above. It is SECURITY DEFINER because
-- its scope checks read steel_members, drawings and project_documents: without that, the
-- CALLER's own SELECT grants would decide whether an INSERT succeeds or fails, and a role
-- that may insert a decision could be refused for lacking a read privilege it was never
-- meant to need. The search_path is pinned and every referenced object is schema-qualified.
-- EXECUTE is revoked from every browser role; trigger privilege is checked at creation, not
-- at fire time, so this cannot disable the trigger.
revoke all on function public.member_section_decisions_supersession_guard()
    from public, anon, authenticated;

-- The append-only trigger, RLS, and the INSERT/SELECT-only grants from J63E1 are deliberately
-- left exactly as they are. New columns inherit the table's existing privileges, and an
-- UPDATE or DELETE remains refused for every role.

commit;

notify pgrst, 'reload schema';
