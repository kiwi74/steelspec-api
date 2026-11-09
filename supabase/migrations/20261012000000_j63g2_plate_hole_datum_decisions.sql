-- Milestone J63G2 (Stage 1) — human-recorded PLATE HOLE DATUM.
--
-- WHY: Selby Square C1136 sheet 001, revision A, plate PL028 (250X12FL, cut length 155 mm, two
-- O18 holes) prints its hole chain `30 | 125` along the 155 mm dimension and a separate `35 mm`
-- dimension in VIEW A-A whose reference the drawing does not establish. The product has no place
-- to record a human's decision about WHICH END that chain is measured from and WHICH of those two
-- dimensions governs — so the plate's holes stay blocked, correctly, but permanently. This is the
-- record that decision needs.
--
-- WHAT: exactly one new table, the one immutable helper the CHECK constraints call, the one
-- trigger that keeps the table append-only, and the RLS/privileges section that confines the
-- table to the server's own role. Nothing else. No row of any existing table is read,
-- written, altered or copied; no column is added to any existing table; no historical project is
-- backfilled. Immediately after this migration every project has exactly ZERO plate hole datum
-- decisions — a plate with no decision is NO decision, which every reader already reports and
-- never invents.
--
-- THE SAFETY PROPERTY IS THE CONSTRAINTS, NOT THE APPLICATION. `evidence_document_id` is a
-- foreign key, so evidence from a document that does not exist cannot be stored. The CHECK
-- constraints refuse a resolved decision with no named datum end, no stated physical edge, no
-- statement of how the 30/35 mm dimensions are read, a SAME_DIMENSION reading with no governing
-- offset, a DISTINCT_DIMENSION reading that carries one, an offset that is negative or absurd, a
-- governing chain that is empty or carries a non-positive or absurd segment, a partial evidence
-- citation, an empty rationale and an empty plate mark. The application validates the same rules
-- BEFORE the insert; the database is the last word, and neither substitutes for the other.
--
-- THE RESOLVED RULE IS THE POINT. A resolved row CANNOT be stored merely because it names an end:
-- the constraints require the interpretation of the 30/35 mm conflict to be explicit too, and the
-- governing offset wherever that reading is SAME_DIMENSION. A reviewer who cannot state the
-- interpretation has only the honest option of UNRESOLVED, which stores no end, and lets no hole
-- be placed.
--
-- WHAT THIS TABLE IS NOT. It is NOT a placement, NOT a licence to draw and NOT a geometry. The
-- physical edge is the reviewer's OWN WORDS in a text column; nothing here interprets it
-- geometrically, and no coordinate, transform or surface reference exists. The source record
-- (`PlateHoleDetail`) is untouched: no reviewer identity and no review revision is ever written
-- into it. It sets no gate, forces no decision and changes no status.
--
-- APPEND-ONLY: a decision is never edited and never deleted. A changed decision is a new row at a
-- later revision (the unique key below refuses a second decision for the same plate, chain axis
-- and revision), so the history of what was decided, by whom and why is retained.
--
-- EXECUTION STATE: AUTHORED, NOT APPLIED. No runner has executed this file and it has been
-- applied to no database, live or otherwise. Authoring it here is the milestone's design record;
-- applying it is a separate, credentialed operator decision.

begin;

-- --------------------------------------------------------------------------------------
-- 0. The chain-shape helper. IMMUTABLE, so a CHECK constraint may call it.
--
--    A CHECK constraint may not contain a subquery, so the element-wise rule an array column
--    cannot otherwise express — every segment present, positive and inside the documented bound,
--    with the array one-dimensional and lower-bounded at 1 — lives in this function instead. NULL
--    (no chain stated) is allowed; an EMPTY array is NOT.
-- --------------------------------------------------------------------------------------
create or replace function public.plate_hole_datum_chain_valid(segments numeric[])
returns boolean
language sql
immutable
as $$
    select segments is null
        or (
            array_length(segments, 1) is not null
            and array_lower(segments, 1) = 1
            and not exists (
                select 1
                  from unnest(segments) as segment
                 where segment is null
                    or segment <= 0
                    or segment > 1000000000
            )
        );
$$;

-- --------------------------------------------------------------------------------------
-- 1. The decision record.
-- --------------------------------------------------------------------------------------
create table if not exists public.plate_hole_datum_decisions (
    id                       uuid        primary key default gen_random_uuid(),

    -- The project the decision belongs to. Ownership is the project's own; there is no second
    -- ownership path and no membership table.
    project_id               uuid        not null,

    -- The plate's identity WITHIN the project -- the drawing's mark (e.g. 'PL028'), the same
    -- identity the review queue and the member rows already consolidate on.
    plate_mark               text        not null,

    -- WHICH of the plate's own two chains this datum addresses. The 30/35 mm question lives on
    -- the LENGTH chain; scoping the row to one axis means a datum on one chain can never be read
    -- as authorising the other.
    chain_axis               text        not null,

    -- The kind of decision, in the existing member-decision vocabulary. RESOLVED_DOCUMENT is
    -- backed by a source document; RESOLVED_HUMAN is the reviewer's own determination with no
    -- document; UNRESOLVED and REJECTED record that no valid datum could be established (or that
    -- one was refused) -- which is a DIFFERENT persisted fact from having no row at all.
    decision_kind            text        not null,

    -- The end of the chain's OWN axis the datum is measured from, and the reviewer's own words
    -- for WHICH physical edge that is. Both are NULL for UNRESOLVED and REJECTED, which name no
    -- datum. The end token is NOT a member END/START surface reference, and the statement is what
    -- identifies the edge -- nothing infers it from the token.
    datum_end                text,
    datum_end_statement      text,

    -- How the reviewer reads the competing dimensions the source prints for one offset
    -- (SAME_DIMENSION / DISTINCT_DIMENSION). NULL for UNRESOLVED and REJECTED. This is what stops
    -- a datum decision concealing the 30/35 mm conflict.
    dimension_interpretation text,

    -- The offset the chain uses when the reading is SAME_DIMENSION; NULL when it is
    -- DISTINCT_DIMENSION (the drawing's own chain value stands). Its only bound here is its own
    -- sanity range; whether it fits the plate is bounded by the caller against the plate's own
    -- dimension, never chosen here.
    governing_offset_mm      numeric,

    -- The reconciled chain, when the reviewer states one (the drawing's own chain when the offset
    -- does not change, or a reconciled chain when it does). Optional. NULL for UNRESOLVED and
    -- REJECTED. Its SHAPE is checked here; its CLOSURE is checked by the caller against the
    -- plate's own dimension, which is not a column of this record.
    governing_chain_mm       numeric[],

    -- The reviewer's own account of the decision. Required in EVERY kind: an unexplained decision
    -- is not recordable.
    rationale                text        not null,

    -- The source document, when the decision is document-backed. NULL for a human decision.
    evidence_document_id     uuid        references public.project_documents(id),
    evidence_page            integer,

    -- The review revision the decision was made against.
    review_revision          integer     not null,

    -- Who decided and when. Both are SERVER-CONTROLLED: the reviewer is the authenticated
    -- identity the request was authorized as, and the timestamp is this table's own clock.
    reviewer                 text        not null,
    recorded_at              timestamptz not null default now(),

    constraint plate_hole_datum_decisions_kind_check
        check (decision_kind in ('RESOLVED_DOCUMENT', 'RESOLVED_HUMAN',
                                 'UNRESOLVED', 'REJECTED')),

    constraint plate_hole_datum_decisions_axis_check
        check (chain_axis in ('LENGTH', 'WIDTH')),

    constraint plate_hole_datum_decisions_end_check
        check (datum_end is null or datum_end in ('START', 'END')),

    constraint plate_hole_datum_decisions_interpretation_check
        check (dimension_interpretation is null
               or dimension_interpretation in ('SAME_DIMENSION', 'DISTINCT_DIMENSION')),

    -- A RESOLVED decision names the end, states the physical edge, states how the competing
    -- dimensions are read, and -- for SAME_DIMENSION -- the offset the chain uses. An UNRESOLVED
    -- or REJECTED decision names none of them. This is what makes "resolved" mean "a human stated
    -- the datum AND resolved the conflict", never merely "a human named an end".
    constraint plate_hole_datum_decisions_resolution_check
        check (
            (decision_kind in ('RESOLVED_DOCUMENT', 'RESOLVED_HUMAN')
                 and datum_end is not null
                 and datum_end_statement is not null and btrim(datum_end_statement) <> ''
                 and dimension_interpretation is not null
                 and (
                     (dimension_interpretation = 'SAME_DIMENSION'
                          and governing_offset_mm is not null)
                     or (dimension_interpretation = 'DISTINCT_DIMENSION'
                          and governing_offset_mm is null)
                 )
            )
            or (decision_kind in ('UNRESOLVED', 'REJECTED')
                 and datum_end is null and datum_end_statement is null
                 and dimension_interpretation is null and governing_offset_mm is null
                 and governing_chain_mm is null)
        ),

    -- A documented sanity range only. A negative offset, or one outside it, is nonsense and is
    -- refused; it is NOT an engineering tolerance and it says nothing about the plate.
    constraint plate_hole_datum_decisions_offset_check
        check (governing_offset_mm is null
               or (governing_offset_mm >= 0 and governing_offset_mm <= 1000000000)),

    -- The reconciled chain's own shape: absent, or a non-empty one-dimensional array of positive,
    -- bounded segments. See the helper above for why this is not stated inline.
    constraint plate_hole_datum_decisions_chain_check
        check (public.plate_hole_datum_chain_valid(governing_chain_mm)),

    -- Document-backed means a document is named; a human decision means none is. A document id
    -- without a page, or a page without a document, is a partial citation and is refused.
    constraint plate_hole_datum_decisions_evidence_check
        check (
            (decision_kind = 'RESOLVED_DOCUMENT'
                 and evidence_document_id is not null and evidence_page is not null)
            or (decision_kind <> 'RESOLVED_DOCUMENT'
                 and evidence_document_id is null and evidence_page is null)
        ),

    constraint plate_hole_datum_decisions_page_check
        check (evidence_page is null or evidence_page > 0),

    constraint plate_hole_datum_decisions_mark_check
        check (btrim(plate_mark) <> ''),

    constraint plate_hole_datum_decisions_rationale_check
        check (btrim(rationale) <> ''),

    constraint plate_hole_datum_decisions_reviewer_check
        check (btrim(reviewer) <> ''),

    constraint plate_hole_datum_decisions_revision_check
        check (review_revision >= 0),

    -- One decision per plate, chain axis and revision. A duplicate is REFUSED by the database
    -- rather than merged: changing a decision is a new revision, so the earlier one stays
    -- readable.
    constraint plate_hole_datum_decisions_unique_per_revision
        unique (project_id, plate_mark, chain_axis, review_revision)
);

-- --------------------------------------------------------------------------------------
-- 2. Append-only, for every role. A decision is never rewritten and never removed.
-- --------------------------------------------------------------------------------------
create or replace function public.plate_hole_datum_decisions_append_only()
returns trigger
language plpgsql
as $$
begin
    raise exception
        'PLATE_HOLE_DATUM_REFUSED_APPEND_ONLY: % on %.% is refused; a recorded plate hole datum '
        'decision is never rewritten and never removed', tg_op, tg_table_schema, tg_table_name
        using errcode = 'P0001';
end;
$$;

create trigger plate_hole_datum_decisions_append_only
    before update or delete on public.plate_hole_datum_decisions
    for each row execute function public.plate_hole_datum_decisions_append_only();

-- --------------------------------------------------------------------------------------
-- 3. RLS, privileges.
--
-- None of these lines is load-bearing for a client that is ALREADY blocked: RLS is enabled
-- with ZERO policies, so no browser role is admitted, and this table is never written from a
-- client. They are load-bearing for the SERVER: `service_role` may add a decision and read
-- one, and NOTHING ELSE. TRUNCATE is revoked because a ROW-level trigger cannot see it — the
-- append-only trigger above covers UPDATE and DELETE, and this line closes the hole it cannot.
-- The write path is not implemented yet (Stage 2); when it is, it uses this same `service_role`
-- and needs no more than the two privileges granted here.
-- --------------------------------------------------------------------------------------
alter table public.plate_hole_datum_decisions enable row level security;

revoke all on table public.plate_hole_datum_decisions from public, anon, authenticated;

grant insert, select on table public.plate_hole_datum_decisions to service_role;

revoke update, delete, truncate on table public.plate_hole_datum_decisions from service_role;

-- The table's CHECK constraint CALLS `plate_hole_datum_chain_valid` at INSERT time, under the
-- INSERTING role — so `service_role` MUST be able to execute it. That is why, unlike the
-- trigger function below (whose EXECUTE privilege is checked when the trigger is CREATED, not
-- when it fires), the helper is granted to the server's role and not merely revoked from the
-- browser roles. Both are revoked from the browser roles.
revoke all on function public.plate_hole_datum_chain_valid(numeric[])
    from public, anon, authenticated;
grant execute on function public.plate_hole_datum_chain_valid(numeric[])
    to service_role;

revoke all on function public.plate_hole_datum_decisions_append_only()
    from public, anon, authenticated;

commit;

-- The REST surface caches the schema; without this it keeps describing the database as it was
-- — the same step the J8B, J22, J28 and J61 migrations record for the same reason.
notify pgrst, 'reload schema';
