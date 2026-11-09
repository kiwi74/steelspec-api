-- Milestone J63J1 — human-recorded PLATE JOINT (how a plate is joined to its carrier).
--
-- WHY: an evidence audit of sheet 008 established that the plate PL008's OWN geometry is fully
-- supported, but that nothing in the drawing set states the JOINT — which face it is welded to,
-- a datum, or a locating dimension — and that the carrier's length is stated two different ways
-- on the same sheet (4540 mm in the material list, 4541 mm in the elevation call-out). The
-- product has no place to record a human's decision about any of that, so the plate stays
-- blocked, correctly, but permanently. This is the record that decision needs.
--
-- WHAT: exactly one new table and the one trigger that keeps it append-only. Nothing else. No
-- row of any existing table is read, written, altered or copied; no column is added to any
-- existing table; no historical project is backfilled. Immediately after this migration every
-- project has exactly ZERO plate joint decisions — a plate with no decision is NO decision.
--
-- THE SAFETY PROPERTY IS THE CONSTRAINTS, NOT THE APPLICATION. `evidence_document_id` is a
-- foreign key, so evidence from a document that does not exist cannot be stored. The CHECK
-- constraints refuse a resolved decision with no stated joint, an unresolved one that carries
-- one, a document without a page, a negative or absurd offset, an empty rationale, and a plate
-- that names itself as its own carrier. The application validates the same rules BEFORE the
-- insert; the database is the last word, and neither substitutes for the other.
--
-- WHAT THIS TABLE IS NOT. It is NOT a placement, NOT a licence to draw and NOT a face taxonomy.
-- The joint and the datum are the reviewer's OWN WORDS in text columns; nothing here interprets
-- them geometrically, no enumeration of faces is created, and no coordinate, transform or
-- surface reference exists. It does NOT resolve the carrier's length: no length is stored, and
-- no default, preference or rank is expressed anywhere. It sets no gate, forces no decision and
-- changes no status.
--
-- APPEND-ONLY: a decision is never edited and never deleted. A changed decision is a new row at
-- a later revision (the unique key below refuses a second one for the same plate at the same
-- revision), so the history of what was decided, by whom and why is retained.
--
-- EXECUTION STATE: AUTHORED, NOT APPLIED. No runner has executed this file and it has been
-- applied to no database, live or otherwise. Authoring it here is the milestone's design
-- record; applying it is a separate, credentialed operator decision.

-- --------------------------------------------------------------------------------------
-- 1. The decision record.
-- --------------------------------------------------------------------------------------
create table if not exists public.plate_joint_decisions (
    id                   uuid        primary key default gen_random_uuid(),

    -- The project the decision belongs to. Ownership is the project's own; there is no second
    -- ownership path and no membership table.
    project_id           uuid        not null,

    -- The plate's identity WITHIN the project -- the drawing's mark (e.g. 'PL008'), the same
    -- identity the review queue and the member rows already consolidate on.
    plate_mark           text        not null,

    -- The carrier's identity WITHIN the project (e.g. '008'). Which member the plate is joined
    -- to is a human's statement, recorded here, never inferred from a page.
    carrier_mark         text        not null,

    -- The kind of decision, in the existing member-decision vocabulary. RESOLVED_DOCUMENT is
    -- backed by a source document; RESOLVED_HUMAN is the reviewer's own determination with no
    -- document; UNRESOLVED and REJECTED record that no valid joint could be established (or that
    -- one was refused) -- which is a DIFFERENT persisted fact from having no row at all.
    decision_kind        text        not null,

    -- The reviewer's OWN WORDS for the joint/face and for the datum. Free text on purpose: the
    -- project has never established a per-section local-frame convention, so there is no face
    -- enumeration to choose from, and none is invented here. Both are NULL for UNRESOLVED and
    -- REJECTED, which name no joint.
    joint_face_statement text,
    datum_statement      text,

    -- An optional offset, in millimetres, from the stated datum. NULL when the reviewer stated
    -- none. Its only bound here is its own sanity range; whether it fits the carrier is bounded
    -- by the caller against a length the caller states as resolved -- never chosen here.
    datum_offset_mm      numeric,

    -- The reviewer's own account of the decision. Required in EVERY kind: an unexplained
    -- decision is not recordable.
    rationale            text        not null,

    -- The source document, when the decision is document-backed. NULL for a human decision.
    evidence_document_id uuid        references public.project_documents(id),
    evidence_page        integer,

    -- The review revision the decision was made against.
    review_revision      integer     not null,

    -- Who decided and when. Both are SERVER-CONTROLLED: the reviewer is the authenticated
    -- identity the request was authorized as, and the timestamp is this table's own clock.
    reviewer             text        not null,
    recorded_at          timestamptz not null default now(),

    constraint plate_joint_decisions_kind_check
        check (decision_kind in ('RESOLVED_DOCUMENT', 'RESOLVED_HUMAN',
                                 'UNRESOLVED', 'REJECTED')),

    -- A resolved decision states the joint and the datum; an unresolved one states neither and
    -- carries no offset either. This is what makes "resolved" mean "a human stated it".
    constraint plate_joint_decisions_resolution_check
        check (
            (decision_kind in ('RESOLVED_DOCUMENT', 'RESOLVED_HUMAN')
                 and joint_face_statement is not null and btrim(joint_face_statement) <> ''
                 and datum_statement is not null and btrim(datum_statement) <> '')
            or (decision_kind in ('UNRESOLVED', 'REJECTED')
                 and joint_face_statement is null and datum_statement is null
                 and datum_offset_mm is null)
        ),

    -- Document-backed means a document is named; a human decision means none is. A document id
    -- without a page, or a page without a document, is a partial citation and is refused.
    constraint plate_joint_decisions_evidence_check
        check (
            (decision_kind = 'RESOLVED_DOCUMENT'
                 and evidence_document_id is not null and evidence_page is not null)
            or (decision_kind <> 'RESOLVED_DOCUMENT'
                 and evidence_document_id is null and evidence_page is null)
        ),

    constraint plate_joint_decisions_page_check
        check (evidence_page is null or evidence_page > 0),

    -- A documented sanity range only. A negative offset, or one outside it, is nonsense and is
    -- refused; it is NOT an engineering tolerance and it says nothing about the carrier.
    constraint plate_joint_decisions_offset_check
        check (datum_offset_mm is null
               or (datum_offset_mm >= 0 and datum_offset_mm <= 1000000000)),

    constraint plate_joint_decisions_marks_check
        check (btrim(plate_mark) <> '' and btrim(carrier_mark) <> ''
               and plate_mark <> carrier_mark),

    constraint plate_joint_decisions_rationale_check
        check (btrim(rationale) <> ''),

    constraint plate_joint_decisions_reviewer_check
        check (btrim(reviewer) <> ''),

    constraint plate_joint_decisions_revision_check
        check (review_revision >= 0),

    -- One decision per plate per revision. A duplicate is REFUSED by the database rather than
    -- merged: changing a decision is a new revision, so the earlier one stays readable.
    constraint plate_joint_decisions_unique_per_revision
        unique (project_id, plate_mark, review_revision)
);

-- --------------------------------------------------------------------------------------
-- 2. Append-only, for every role. A decision is never rewritten and never removed.
-- --------------------------------------------------------------------------------------
create or replace function public.plate_joint_decisions_append_only()
returns trigger
language plpgsql
as $$
begin
    raise exception
        'PLATE_JOINT_REFUSED_APPEND_ONLY: % on %.% is refused; a recorded plate joint decision '
        'is never rewritten and never removed', tg_op, tg_table_schema, tg_table_name
        using errcode = 'P0001';
end;
$$;

create trigger plate_joint_decisions_append_only
    before update or delete on public.plate_joint_decisions
    for each row execute function public.plate_joint_decisions_append_only();
