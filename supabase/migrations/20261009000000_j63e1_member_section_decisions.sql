-- Milestone J63E1 — human-recorded MEMBER SECTION IDENTITY.
--
-- WHY: the section-reference audit established that a drawing's token can be answered by no
-- catalogue row at all, or only by a substitution the identity rule refuses (the drawing
-- prints 310UB40; the catalogue holds 310UB40.4). The product has no way to record a human's
-- decision about that — so the member stays blocked, correctly, but permanently. This is the
-- record that decision needs.
--
-- WHAT: exactly one new table and the one trigger that keeps it append-only. Nothing else.
-- No row of any existing table is read, written, altered or copied; no column is added to any
-- existing table; no historical project is backfilled. Immediately after this migration every
-- project has exactly ZERO member section decisions — a member with no decision is NO decision,
-- which is a state every reader already reports and never invents.
--
-- THE SAFETY PROPERTY IS THE FOREIGN KEY. `resolved_section_name` references
-- `steel_sections(name)`, so a name the catalogue does not hold CANNOT be stored: an identity
-- is either an existing catalogue section or it is not recorded at all. Nothing here invents a
-- catalogue row, and nothing here resolves a suffix fallback — `310UB40.4` may be recorded
-- only because a human decided it and stated why.
--
-- WHAT THIS TABLE IS NOT. It is not a rewrite of the extraction: `steel_members` is never
-- touched, and the drawing's own token is preserved VERBATIM here in `drawing_token` and,
-- where the pipeline wrote it, in `section_name_raw`. It is not an engineering verification:
-- a `RESOLVED_HUMAN` row is a HUMAN DECISION and says so; only a `RESOLVED_DOCUMENT` row names
-- a source document. It sets no gate, forces no decision and changes no status — the existing
-- identity rule and every downstream gate re-decide exactly as before.
--
-- APPEND-ONLY: a decision is never edited and never deleted. A changed decision is a new row
-- at a later revision (the unique key below refuses a second one for the same member at the
-- same revision), so the history of what was decided, by whom and why is retained.
--
-- EXECUTION STATE: AUTHORED, NOT APPLIED. No runner has executed this file and it has been
-- applied to no database, live or otherwise. Authoring it here is the milestone's design
-- record; applying it is a separate, credentialed operator decision.

begin;

-- --------------------------------------------------------------------------------------
-- 1. The decision record.
-- --------------------------------------------------------------------------------------
create table if not exists public.member_section_decisions (
    id                    uuid        primary key default gen_random_uuid(),

    -- The project the decision belongs to. Ownership is the project's own; there is no
    -- second ownership path and no membership table.
    project_id            uuid        not null,

    -- The member's identity WITHIN the project — the drawing's mark (e.g. '005'), the same
    -- identity the review queue and the member rows already consolidate on.
    member_mark           text        not null,

    -- The drawing's OWN token, VERBATIM ('310UB40'). It is what the drawing stated and it is
    -- never replaced, re-spelled or uppercased here.
    drawing_token         text        not null,

    -- The kind of decision. RESOLVED_DOCUMENT is backed by a source document; RESOLVED_HUMAN
    -- is the reviewer's own determination with no document; UNRESOLVED and REJECTED record
    -- that no valid identity could be established (or that one was refused) — which is a
    -- DIFFERENT persisted fact from having no row at all.
    decision_kind         text        not null,

    -- The catalogue identity a RESOLVED decision names. NULL for UNRESOLVED / REJECTED.
    resolved_section_name text        references public.steel_sections(name),

    -- The reviewer's own account of the decision. Required in EVERY kind: an unexplained
    -- decision is not recordable.
    rationale             text        not null,

    -- The source document, when the decision is document-backed. NULL for a human decision.
    evidence_document_id  uuid        references public.project_documents(id),
    evidence_page         integer,

    -- The review revision the decision was made against.
    review_revision       integer     not null,

    -- Who decided and when. Both are SERVER-CONTROLLED: the reviewer is the authenticated
    -- identity the request was authorized as, and the timestamp is this table's own clock.
    reviewer              text        not null,
    recorded_at           timestamptz not null default now(),

    constraint member_section_decisions_kind_check
        check (decision_kind in ('RESOLVED_DOCUMENT', 'RESOLVED_HUMAN',
                                 'UNRESOLVED', 'REJECTED')),

    -- A resolved decision names a catalogue section; an unresolved one names none. Combined
    -- with the foreign key, this is what makes "resolved" mean "an existing catalogue row".
    constraint member_section_decisions_resolution_check
        check (
            (decision_kind in ('RESOLVED_DOCUMENT', 'RESOLVED_HUMAN')
                 and resolved_section_name is not null)
            or (decision_kind in ('UNRESOLVED', 'REJECTED')
                 and resolved_section_name is null)
        ),

    -- Document-backed means a document is named; a human decision means none is. A document
    -- id without a page, or a page without a document, is a partial citation and is refused.
    constraint member_section_decisions_evidence_check
        check (
            (decision_kind = 'RESOLVED_DOCUMENT'
                 and evidence_document_id is not null and evidence_page is not null)
            or (decision_kind <> 'RESOLVED_DOCUMENT'
                 and evidence_document_id is null and evidence_page is null)
        ),

    constraint member_section_decisions_page_check
        check (evidence_page is null or evidence_page > 0),

    constraint member_section_decisions_token_check
        check (btrim(drawing_token) <> ''),

    constraint member_section_decisions_mark_check
        check (btrim(member_mark) <> ''),

    constraint member_section_decisions_rationale_check
        check (btrim(rationale) <> ''),

    constraint member_section_decisions_reviewer_check
        check (btrim(reviewer) <> ''),

    constraint member_section_decisions_revision_check
        check (review_revision >= 0),

    -- One decision per member per revision. A duplicate is REFUSED by the database rather
    -- than merged: changing a decision is a new revision, so the earlier one stays readable.
    constraint member_section_decisions_unique_per_revision
        unique (project_id, member_mark, review_revision)
);

-- --------------------------------------------------------------------------------------
-- 2. Append-only, for every role. A decision is never rewritten and never removed.
-- --------------------------------------------------------------------------------------
create or replace function public.member_section_decisions_append_only()
returns trigger
language plpgsql
as $$
begin
    raise exception
        'MEMBER_DECISION_REFUSED_APPEND_ONLY: % on %.% is refused; a recorded member section '
        'decision is never rewritten and never removed', tg_op, tg_table_schema, tg_table_name
        using errcode = 'P0001';
end;
$$;

create trigger member_section_decisions_append_only
    before update or delete on public.member_section_decisions
    for each row execute function public.member_section_decisions_append_only();

-- --------------------------------------------------------------------------------------
-- 3. WHO MAY REACH IT, AND WHO MAY NOT.
--
-- This block was MISSING from the file's first authoring, and its absence was a hole rather
-- than an omission of taste: a table created in `public` without RLS enabled carries the
-- schema's DEFAULT privileges, so `anon` and `authenticated` — the browser roles, whose key
-- ships in the client — could INSERT and SELECT every reviewer's decision. The sibling
-- decision tables written after this one (the plate-hole datum and source-evidence files)
-- carry this block; this file and the two that follow it are brought up to the same shape
-- here, before any of them is applied anywhere.
--
-- RLS is enabled with ZERO policies, so no browser role is admitted by any policy and none
-- needs to be excluded by one. The grants then say the only thing that is left to say:
-- `service_role` may add a decision and read one, and NOTHING ELSE. TRUNCATE is revoked
-- explicitly because a ROW-level trigger cannot see it — the append-only trigger above covers
-- UPDATE and DELETE, and this line closes the hole it structurally cannot.
--
-- The write path already exists and uses this same `service_role`; it needs no more than the
-- two privileges granted here, which is why no third appears.
-- --------------------------------------------------------------------------------------
alter table public.member_section_decisions enable row level security;

revoke all on table public.member_section_decisions from public, anon, authenticated;

grant insert, select on table public.member_section_decisions to service_role;

revoke update, delete, truncate on table public.member_section_decisions from service_role;

-- A freshly created function is EXECUTE-able by PUBLIC, and this one exists only to be fired
-- by the trigger above. Its privilege is checked when the TRIGGER is created rather than when
-- it fires, so revoking it from the browser roles cannot disable the trigger.
revoke all on function public.member_section_decisions_append_only()
    from public, anon, authenticated;

commit;

-- The REST surface caches the schema and the function list; without this it keeps describing
-- the database as it was — the step the J8B, J22, J28, J61 and the plate-hole decision files
-- record for the same reason.
notify pgrst, 'reload schema';
