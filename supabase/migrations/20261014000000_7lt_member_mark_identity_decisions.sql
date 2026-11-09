-- Milestone 7L-T — human-recorded FABRICATION MARK IDENTITY.
--
-- WHY: a mark matched EXACTLY is a different mark when it is spelled differently, so ONE member
-- captured twice under two spellings (`054X` on its assembly sheet, `054x` in a capture of the
-- same sheet) arrives as TWO members, and an assembly schedule built from that evidence reports a
-- spelling collision that refuses the drawing. No rule in this product may decide those are one
-- mark — folding case would be an identity inference — so the review had nowhere to put a human's
-- answer. This is the record that answer needs.
--
-- WHAT: exactly one new table and the one trigger that keeps it append-only. Nothing else. No row
-- of any existing table is read, written, altered or copied; no column is added to any existing
-- table; no project is backfilled. Immediately after this migration every project has exactly
-- ZERO mark identity decisions — a mark with no decision is NO decision, which is what every
-- reader already reports and never invents.
--
-- THE SAFETY PROPERTY IS THE CHECK, NOT A TRIGGER. `canonical_mark` must be one of
-- `candidate_marks`, so an identity is always ONE OF THE SPELLINGS THAT WERE CAPTURED. A decision
-- cannot invent a mark, and it cannot name a third spelling nobody recorded. Together with
-- `cardinality(candidate_marks) >= 2` it states that this table records a CHOICE AMONG what the
-- sources said.
--
-- WHAT THIS TABLE IS NOT. It is not a rewrite: `page_extraction_captures` is never touched, and
-- the captured spellings are preserved VERBATIM here in `candidate_marks`. It is not an
-- engineering verification: a RESOLVED_HUMAN row is the reviewer's own determination and says so.
-- It resolves no section (J63E1 owns that), no position, no hole datum and no plate joint. It sets
-- no gate, forces no decision and changes no status — the schedule composer applies it only when
-- a reviewer approved it, and every downstream gate re-decides exactly as before.
--
-- APPEND-ONLY: a decision is never edited and never deleted. A changed decision is a new row at a
-- later revision, so what was decided, by whom and why stays readable; a reader takes the LATEST
-- revision per spelling and the earlier ones remain the history.
--
-- EXECUTION STATE: AUTHORED, NOT APPLIED. No runner has executed this file and it has been
-- applied to no database, live or otherwise. Authoring it here is the milestone's design record;
-- applying it is a separate, credentialed operator decision.

begin;

-- --------------------------------------------------------------------------------------
-- 1. The decision record.
-- --------------------------------------------------------------------------------------
create table if not exists public.member_mark_identity_decisions (
    id                    uuid        primary key default gen_random_uuid(),

    -- The project the decision belongs to. Ownership is the project's own; there is no second
    -- ownership path and no membership table.
    project_id            uuid        not null,

    -- EVERY captured spelling this decision is about, VERBATIM and in recorded order
    -- ('{054X,054x}'). Never folded, never re-spelled, never reduced to one entry: it is the
    -- collision as the captures recorded it, which is what makes the decision reviewable later.
    candidate_marks       text[]      not null,

    -- The ONE identity the human approved. It must be one of `candidate_marks` — see the check
    -- below. NULL exactly when the decision resolved nothing.
    canonical_mark        text,

    -- RESOLVED_DOCUMENT is backed by a source document; RESOLVED_HUMAN is the reviewer's own
    -- determination with no document; UNRESOLVED and REJECTED record that no identity was
    -- established (or that one was refused) — a DIFFERENT persisted fact from having no row.
    decision_kind         text        not null,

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

    constraint member_mark_identity_decisions_kind_check
        check (decision_kind in ('RESOLVED_DOCUMENT', 'RESOLVED_HUMAN',
                                 'UNRESOLVED', 'REJECTED')),

    -- A collision needs at least two spellings, and each must be a real string. An identity
    -- decision about ONE spelling settles nothing.
    constraint member_mark_identity_decisions_candidates_check
        check (cardinality(candidate_marks) >= 2
               and array_position(candidate_marks, null) is null
               and array_position(candidate_marks, '') is null),

    -- A resolved decision names an identity, and it is ONE OF THE CANDIDATES. An unresolved one
    -- names none.
    constraint member_mark_identity_decisions_resolution_check
        check (
            (decision_kind in ('RESOLVED_DOCUMENT', 'RESOLVED_HUMAN')
                 and canonical_mark is not null
                 and canonical_mark = any (candidate_marks))
            or (decision_kind in ('UNRESOLVED', 'REJECTED')
                 and canonical_mark is null)
        ),

    -- Document-backed means a document is named; a human decision means none is. A document id
    -- without a page, or a page without a document, is a partial citation and is refused.
    constraint member_mark_identity_decisions_evidence_check
        check (
            (decision_kind = 'RESOLVED_DOCUMENT'
                 and evidence_document_id is not null and evidence_page is not null)
            or (decision_kind <> 'RESOLVED_DOCUMENT'
                 and evidence_document_id is null and evidence_page is null)
        ),

    constraint member_mark_identity_decisions_page_check
        check (evidence_page is null or evidence_page > 0),

    constraint member_mark_identity_decisions_rationale_check
        check (btrim(rationale) <> ''),

    constraint member_mark_identity_decisions_reviewer_check
        check (btrim(reviewer) <> ''),

    constraint member_mark_identity_decisions_revision_check
        check (review_revision >= 0),

    -- One decision per CANDIDATE SET per revision: the same pair decided twice at the same
    -- revision is a duplicate, refused by the database rather than merged. Changing a decision is
    -- a later revision, so the earlier one stays readable.
    constraint member_mark_identity_decisions_unique_per_revision
        unique (project_id, candidate_marks, review_revision)
);

-- --------------------------------------------------------------------------------------
-- 2. Append-only, for every role. A decision is never rewritten and never removed.
-- --------------------------------------------------------------------------------------
create or replace function public.member_mark_identity_decisions_append_only()
returns trigger
language plpgsql
as $$
begin
    raise exception
        'MEMBER_MARK_IDENTITY_REFUSED_APPEND_ONLY: % on %.% is refused; a recorded mark '
        'identity decision is never rewritten and never removed', tg_op, tg_table_schema, tg_table_name
        using errcode = 'P0001';
end;
$$;

create trigger member_mark_identity_decisions_append_only
    before update or delete on public.member_mark_identity_decisions
    for each row execute function public.member_mark_identity_decisions_append_only();

-- --------------------------------------------------------------------------------------
-- 3. THE CITED DOCUMENT MUST BE THE PROJECT'S OWN.
--
-- The foreign key on `evidence_document_id` states that the document EXISTS. It does not
-- state that the document belongs to `project_id`, and a decision that cited another
-- project's document would be a provenance record pointing outside the review it belongs to
-- — the one thing a decision's evidence must never do. The application checks ownership
-- before it writes; this is the same check where it cannot be bypassed.
--
-- The sibling placement-decision file guards its own project-owned reference with a trigger
-- for the same reason; this is that shape. `for share` on the document row keeps the
-- ownership from moving between the check and the insert.
--
-- It is a BEFORE INSERT trigger and not a CHECK because a CHECK cannot read another table.
-- --------------------------------------------------------------------------------------
create or replace function public.member_mark_identity_decisions_document_guard()
returns trigger
language plpgsql
as $$
declare
    v_owner uuid;
begin
    -- A decision that cites no document — a human's own determination, or a refusal — has
    -- nothing to check, and its absence of a document is stated by the CHECK above.
    if new.evidence_document_id is null then
        return new;
    end if;

    select d.project_id into v_owner
      from public.project_documents d
     where d.id = new.evidence_document_id
       for share;

    if not found then
        raise exception
            'MEMBER_MARK_IDENTITY_REFUSED_DOCUMENT_UNKNOWN: document % does not exist',
            new.evidence_document_id
            using errcode = 'P0001';
    end if;
    if v_owner is distinct from new.project_id then
        raise exception
            'MEMBER_MARK_IDENTITY_REFUSED_DOCUMENT_NOT_OF_PROJECT: document % belongs to '
            'project %, not to %; a decision never cites another project''s document',
            new.evidence_document_id, v_owner, new.project_id
            using errcode = 'P0001';
    end if;
    return new;
end;
$$;

create trigger member_mark_identity_decisions_document_guard
    before insert on public.member_mark_identity_decisions
    for each row execute function public.member_mark_identity_decisions_document_guard();

-- --------------------------------------------------------------------------------------
-- 4. WHO MAY REACH IT, AND WHO MAY NOT. See the section-decision file for why this block is
--    load-bearing rather than cosmetic: without it, the table carries the schema's DEFAULT
--    privileges and the browser roles — whose key ships in the client — could read and write
--    every reviewer's decision.
-- --------------------------------------------------------------------------------------
alter table public.member_mark_identity_decisions enable row level security;

revoke all on table public.member_mark_identity_decisions from public, anon, authenticated;

grant insert, select on table public.member_mark_identity_decisions to service_role;

revoke update, delete, truncate on table public.member_mark_identity_decisions
    from service_role;

-- Both functions are revoked from the browser roles. The guard's privilege is checked when
-- the trigger is created, not when it fires, so the revoke cannot disable it.
revoke all on function public.member_mark_identity_decisions_append_only()
    from public, anon, authenticated;

revoke all on function public.member_mark_identity_decisions_document_guard()
    from public, anon, authenticated;

commit;

-- The REST surface caches the schema and the function list; without this it keeps describing
-- the database as it was.
notify pgrst, 'reload schema';
