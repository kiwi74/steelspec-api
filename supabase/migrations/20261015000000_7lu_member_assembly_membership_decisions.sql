-- Stage 7L-U — human-recorded ASSEMBLY MEMBERSHIP.
--
-- WHY: membership is established ONLY from a member row's own `assembly_reference` — a source
-- statement, and nothing else. A capture can state a reference the cited drawing does not print
-- (PL032 is captured against assembly "1" on FABS page 38, a sheet with no allocation table), and
-- then the resolver reports CONFLICTING_ASSEMBLY and the assembly can never be drawn — correctly,
-- but permanently, because the product has nowhere to record what a human settled. This is it.
--
-- WHAT: exactly one new table and the one trigger that keeps it append-only. Nothing else. No row
-- of any existing table is read, written, altered or copied; no column is added to any existing
-- table; no project is backfilled. Immediately after this migration every project has exactly
-- ZERO membership decisions — a mark with no decision is NO decision, which is what the resolver
-- already reports and never invents.
--
-- THE SAFETY PROPERTY IS THE CHECK, NOT A TRIGGER. `approved_assembly_reference` must be one of
-- `captured_references` — the references the captures already state for that mark — so a decision
-- SETTLES a contested membership and never CREATES an unstated one. A resolved decision approving
-- an assembly no source ever mentioned for that mark cannot be stored. (The one exception is a
-- mark whose captures state no reference at all: there the array is empty, and the check is
-- vacuous by construction rather than by permission — see the constraint below.)
--
-- WHAT THIS TABLE IS NOT. It is not a rewrite: `page_extraction_captures` is never touched, and
-- the captured references are preserved VERBATIM here in `captured_references`. It is not an
-- engineering verification: a RESOLVED_HUMAN row is the reviewer's own determination and says so.
-- It resolves no section (J63E1), no mark identity (7L-T), no position, hole datum or plate
-- joint. It sets no gate, forces no decision and changes no status — the composer applies it only
-- when a reviewer approved it, and every downstream gate re-decides exactly as before.
--
-- APPEND-ONLY: a decision is never edited and never deleted. A changed decision is a new row at a
-- later revision, so what was decided, by whom and why stays readable.
--
-- EXECUTION STATE: AUTHORED, NOT APPLIED. No runner has executed this file and it has been
-- applied to no database, live or otherwise. Applying it is a separate, credentialed operator
-- decision.

begin;

-- --------------------------------------------------------------------------------------
-- 1. The decision record.
-- --------------------------------------------------------------------------------------
create table if not exists public.member_assembly_membership_decisions (
    id                           uuid        primary key default gen_random_uuid(),

    -- The project the decision belongs to. Ownership is the project's own; there is no second
    -- ownership path and no membership table.
    project_id                   uuid        not null,

    -- The member whose membership was decided, by the drawing's own mark.
    member_mark                  text        not null,

    -- EVERY assembly reference the captures state for this mark, VERBATIM and in recorded order
    -- ('{A006,1}'). Never reduced to the approved value: it is the disagreement as the captures
    -- recorded it, which is what makes the decision reviewable afterwards.
    captured_references          text[]      not null,

    -- The assembly a human approved, or NULL when they approved none. See the check below.
    approved_assembly_reference  text,

    -- RESOLVED_DOCUMENT is backed by a source document; RESOLVED_HUMAN is the reviewer's own
    -- determination with no document; UNRESOLVED and REJECTED record that membership was not
    -- established (or that a claim was refused) — a DIFFERENT persisted fact from having no row.
    decision_kind                text        not null,

    -- The reviewer's own account. Required in EVERY kind: an unexplained decision is not
    -- recordable.
    rationale                    text        not null,

    -- The source document and page the claim was read from, for a document-backed decision.
    evidence_document_id         uuid        references public.project_documents(id),
    evidence_page                integer,

    -- The review revision the decision was made against.
    review_revision              integer     not null,

    -- Who decided and when. Both are SERVER-CONTROLLED.
    reviewer                     text        not null,
    recorded_at                  timestamptz not null default now(),

    constraint member_assembly_membership_decisions_kind_check
        check (decision_kind in ('RESOLVED_DOCUMENT', 'RESOLVED_HUMAN',
                                 'UNRESOLVED', 'REJECTED')),

    constraint member_assembly_membership_decisions_mark_check
        check (btrim(member_mark) <> ''),

    constraint member_assembly_membership_decisions_captured_check
        check (array_position(captured_references, null) is null
               and array_position(captured_references, '') is null),

    -- A resolved decision names an assembly, and it is one the CAPTURES ALREADY STATE for this
    -- mark. An unresolved one names none.
    constraint member_assembly_membership_decisions_resolution_check
        check (
            (decision_kind in ('RESOLVED_DOCUMENT', 'RESOLVED_HUMAN')
                 and approved_assembly_reference is not null
                 and (cardinality(captured_references) = 0
                      or approved_assembly_reference = any (captured_references)))
            or (decision_kind in ('UNRESOLVED', 'REJECTED')
                 and approved_assembly_reference is null)
        ),

    -- Document-backed means a document is named; a human decision means none is. A document id
    -- without a page, or a page without a document, is a partial citation and is refused.
    constraint member_assembly_membership_decisions_evidence_check
        check (
            (decision_kind = 'RESOLVED_DOCUMENT'
                 and evidence_document_id is not null and evidence_page is not null)
            or (decision_kind <> 'RESOLVED_DOCUMENT'
                 and evidence_document_id is null and evidence_page is null)
        ),

    constraint member_assembly_membership_decisions_page_check
        check (evidence_page is null or evidence_page > 0),

    constraint member_assembly_membership_decisions_rationale_check
        check (btrim(rationale) <> ''),

    constraint member_assembly_membership_decisions_reviewer_check
        check (btrim(reviewer) <> ''),

    constraint member_assembly_membership_decisions_revision_check
        check (review_revision >= 0),

    -- One decision per MEMBER per revision. A duplicate is refused by the database rather than
    -- merged: changing a decision is a later revision, so the earlier one stays readable.
    constraint member_assembly_membership_decisions_unique_per_revision
        unique (project_id, member_mark, review_revision)
);

-- --------------------------------------------------------------------------------------
-- 2. Append-only, for every role. A decision is never rewritten and never removed.
-- --------------------------------------------------------------------------------------
create or replace function public.member_assembly_membership_decisions_append_only()
returns trigger
language plpgsql
as $$
begin
    raise exception
        'MEMBER_ASSEMBLY_MEMBERSHIP_REFUSED_APPEND_ONLY: % on %.% is refused; a recorded '
        'assembly membership decision is never rewritten and never removed',
        tg_op, tg_table_schema, tg_table_name
        using errcode = 'P0001';
end;
$$;

create trigger member_assembly_membership_decisions_append_only
    before update or delete on public.member_assembly_membership_decisions
    for each row execute function public.member_assembly_membership_decisions_append_only();

-- --------------------------------------------------------------------------------------
-- 3. THE CITED DOCUMENT MUST BE THE PROJECT'S OWN.
--
-- The foreign key on `evidence_document_id` states that the document EXISTS. It does not
-- state that the document belongs to `project_id`, and a membership decision that cited
-- another project's document would be a provenance record pointing outside the review it
-- belongs to. The application checks ownership before it writes; this is the same check
-- where it cannot be bypassed. `for share` keeps the ownership from moving between the check
-- and the insert. A CHECK cannot read another table, so this is a BEFORE INSERT trigger.
-- --------------------------------------------------------------------------------------
create or replace function public.member_assembly_membership_decisions_document_guard()
returns trigger
language plpgsql
as $$
declare
    v_owner uuid;
begin
    if new.evidence_document_id is null then
        return new;
    end if;

    select d.project_id into v_owner
      from public.project_documents d
     where d.id = new.evidence_document_id
       for share;

    if not found then
        raise exception
            'MEMBER_ASSEMBLY_MEMBERSHIP_REFUSED_DOCUMENT_UNKNOWN: document % does not exist',
            new.evidence_document_id
            using errcode = 'P0001';
    end if;
    if v_owner is distinct from new.project_id then
        raise exception
            'MEMBER_ASSEMBLY_MEMBERSHIP_REFUSED_DOCUMENT_NOT_OF_PROJECT: document % belongs '
            'to project %, not to %; a decision never cites another project''s document',
            new.evidence_document_id, v_owner, new.project_id
            using errcode = 'P0001';
    end if;
    return new;
end;
$$;

create trigger member_assembly_membership_decisions_document_guard
    before insert on public.member_assembly_membership_decisions
    for each row execute function public.member_assembly_membership_decisions_document_guard();

-- --------------------------------------------------------------------------------------
-- 4. WHO MAY REACH IT, AND WHO MAY NOT. See the section-decision file for why this block is
--    load-bearing rather than cosmetic: without it, the table carries the schema's DEFAULT
--    privileges and the browser roles — whose key ships in the client — could read and write
--    every reviewer's decision.
-- --------------------------------------------------------------------------------------
alter table public.member_assembly_membership_decisions enable row level security;

revoke all on table public.member_assembly_membership_decisions
    from public, anon, authenticated;

grant insert, select on table public.member_assembly_membership_decisions to service_role;

revoke update, delete, truncate on table public.member_assembly_membership_decisions
    from service_role;

revoke all on function public.member_assembly_membership_decisions_append_only()
    from public, anon, authenticated;

revoke all on function public.member_assembly_membership_decisions_document_guard()
    from public, anon, authenticated;

commit;

-- The REST surface caches the schema and the function list; without this it keeps describing
-- the database as it was.
notify pgrst, 'reload schema';
