-- Milestone J63G2 (Stage 3C) — human-recorded PLATE-HOLE SOURCE EVIDENCE.
--
-- WHY: a plate-hole datum DECISION (20261012000000_j63g2) is meaningless unless the SOURCE it is
-- about is a specific, known thing: this project's own document, this drawing and page, this plate
-- mark, this chain on this axis. Stage 3B established that NOTHING persisted that — the only
-- `PlateHoleDetail` in the codebase is the local demo's hard-coded constant, and no table held a
-- plate's dimension chain, its competing dimensions or its (unstated) datum end. No existing table
-- can safely hold it: `project_documents` names a file, `page_extraction_captures` holds a model
-- READING (which does not capture a chain), and `steel_members` holds a member row (no chain). This
-- is the missing structure, so a new table is justified rather than merely tidy.
--
-- WHAT: exactly one new table, the three immutable helpers its CHECK constraints call, and the one
-- trigger that keeps the table append-only. Nothing else. No row of any existing table is read,
-- written, altered or copied; no column is added to any existing table; no historical project is
-- backfilled. Immediately after this migration every project has exactly ZERO source-evidence rows.
--
-- SOURCE EVIDENCE IS NOT A DECISION, AND NOT AN APPROVAL. A row here TRANSCRIBES what one drawing
-- states: the ordered chain, the plate's own dimension, EVERY competing dimension printed for the
-- same offset (recorded, never chosen between), and the datum end the source STATES or none. It
-- contains no decision field — the decision is J63G2's own table — and its `issue_status` is the
-- source's OWN title-block status, recorded as a fact. `FOR_APPROVAL` is NOT an approved
-- fabrication instruction and nothing here promotes it to one.
--
-- THE SAFETY PROPERTY IS THE CONSTRAINTS. `project_id` and `document_id` are foreign keys to the
-- project and its OWN documents, so evidence from a project or document that does not exist cannot
-- be stored. The CHECK constraints refuse a non-positive page or dimension, a chain that is empty or
-- carries a non-positive or absurd segment, a chain that does NOT close on the plate's own
-- dimension, a competing dimension that is negative or absurd, an unrecognised issue status, a
-- partial content hash, and an empty provenance. The application states the same rules BEFORE the
-- insert; the database is the last word, and neither substitutes for the other.
--
-- APPEND-ONLY, WITH REVISIONS: a source observation is never edited and never deleted. A CORRECTION
-- is a NEW row at a HIGHER `evidence_revision`, and the highest revision GOVERNS — so a corrected
-- transcription supersedes an earlier one while the earlier one stays readable, and there is never a
-- duplicate with ambiguous governing semantics (the unique key includes the revision). This mirrors
-- the J63 decision stores' own "latest revision governs" rule, which is why a revision is the
-- smallest sufficient addition rather than a free-standing supersession graph.
--
-- AMENDED BEFORE APPLICATION: this file had NEVER been applied when `evidence_revision` was added,
-- so nothing applied is being rewritten; the EXECUTION STATE below still holds.
--
-- EXECUTION STATE: AUTHORED, NOT APPLIED. No runner has executed this file and it has been applied
-- to no database, live or otherwise.

begin;

-- --------------------------------------------------------------------------------------
-- 0. The immutable helpers. Each is called by a CHECK constraint, so it must be IMMUTABLE and
--    read nothing but its arguments. A CHECK may not contain a subquery, which is why the
--    element-wise rules live here.
-- --------------------------------------------------------------------------------------

-- The CHAIN: non-null, one-dimensional from 1, every segment present, positive and bounded.
create or replace function public.plate_hole_source_chain_valid(segments numeric[])
returns boolean
language sql
immutable
as $$
    select segments is not null
        and array_length(segments, 1) is not null
        and array_lower(segments, 1) = 1
        and not exists (
            select 1 from unnest(segments) as segment
             where segment is null or segment <= 0 or segment > 1000000000
        );
$$;

-- The chain CLOSES on the plate's own dimension along the axis.
create or replace function public.plate_hole_source_chain_closes(segments numeric[], total numeric)
returns boolean
language sql
immutable
as $$
    select segments is not null
        and total is not null
        and abs(coalesce((select sum(segment) from unnest(segments) as segment), 0) - total) <= 0.000001;
$$;

-- The COMPETING dimensions: absent or empty is allowed; every value present is non-negative and
-- bounded.
create or replace function public.plate_hole_source_dimensions_valid(segments numeric[])
returns boolean
language sql
immutable
as $$
    select coalesce(
        segments is null
        or not exists (
            select 1 from unnest(segments) as segment
             where segment is null or segment < 0 or segment > 1000000000
        ),
        true);
$$;

-- --------------------------------------------------------------------------------------
-- 1. The source-evidence record.
-- --------------------------------------------------------------------------------------
create table if not exists public.plate_hole_source_evidence (
    id                   uuid        primary key default gen_random_uuid(),

    -- The project, and the project's OWN source document. Both are foreign keys, so evidence that
    -- names a project or a document that does not exist is refused. Ownership beyond that (that
    -- this document is THIS project's) is the authorization's, one hop away through `project_id`.
    project_id           uuid        not null references public.projects(id) on delete restrict,
    document_id          uuid        not null references public.project_documents(id)
                                         on delete restrict,

    -- The plate mark the evidence was transcribed FOR (e.g. 'PL028'), and the page it was read from.
    plate_mark           text        not null,
    page_number          integer     not null,

    -- The revision of THIS transcription at this source location. A correction is a NEW row at a
    -- HIGHER revision — never an update — and the highest revision GOVERNS, so a corrected reading
    -- supersedes an earlier one while the earlier one stays readable. 1 is the first observation.
    evidence_revision    integer     not null default 1,

    -- WHICH of the plate's own two chains this evidence is about, and the plate's own dimension
    -- along that axis — which the chain below must close on.
    chain_axis           text        not null,
    plate_dimension_mm   numeric     not null,

    -- The ORDERED dimension chain the source prints, and EVERY competing dimension it prints for
    -- the same offset. Competing values are recorded, never chosen between.
    chain_mm             numeric[]   not null,
    competing_dimensions_mm numeric[] not null default '{}',

    -- The datum end the source STATES, or NULL when it states none. A NULL here is the honest
    -- statement that the drawing does not fix the end.
    datum_end            text,

    -- The source's OWN title-block status. FOR_APPROVAL is a fact, not an approval.
    issue_status         text        not null default 'UNKNOWN',

    -- Optional identity of the drawing and its issue, and the document's content hash where the
    -- bytes were hashed. Attributes, recorded verbatim, never the identity of anything.
    drawing_number       text,
    revision_label       text,
    content_sha256       text,

    -- How the values were captured or reviewed: the provenance of a transcription.
    provenance           text        not null,

    recorded_by          text        not null,
    recorded_at          timestamptz not null default now(),

    constraint plate_hole_source_evidence_axis_check
        check (chain_axis in ('LENGTH', 'WIDTH')),

    constraint plate_hole_source_evidence_page_check
        check (page_number > 0),

    constraint plate_hole_source_evidence_dimension_check
        check (plate_dimension_mm > 0 and plate_dimension_mm <= 1000000000),

    constraint plate_hole_source_evidence_chain_check
        check (public.plate_hole_source_chain_valid(chain_mm)),

    constraint plate_hole_source_evidence_closure_check
        check (public.plate_hole_source_chain_closes(chain_mm, plate_dimension_mm)),

    constraint plate_hole_source_evidence_competing_check
        check (public.plate_hole_source_dimensions_valid(competing_dimensions_mm)),

    constraint plate_hole_source_evidence_end_check
        check (datum_end is null or datum_end in ('START', 'END')),

    constraint plate_hole_source_evidence_status_check
        check (issue_status in ('FOR_APPROVAL', 'FOR_CONSTRUCTION', 'APPROVED', 'UNKNOWN')),

    constraint plate_hole_source_evidence_sha_check
        check (content_sha256 is null or content_sha256 ~ '^[0-9a-f]{64}$'),

    constraint plate_hole_source_evidence_mark_check
        check (btrim(plate_mark) <> ''),

    constraint plate_hole_source_evidence_provenance_check
        check (btrim(provenance) <> ''),

    constraint plate_hole_source_evidence_recorder_check
        check (btrim(recorded_by) <> ''),

    constraint plate_hole_source_evidence_revision_check
        check (evidence_revision >= 1),

    -- ONE OBSERVATION PER SOURCE LOCATION AND REVISION. A correction is a NEW row at a higher
    -- revision — never an update — and the highest revision GOVERNS, so a corrected transcription
    -- supersedes an earlier one without erasing it, and a duplicate at the SAME revision is refused
    -- rather than left as a silent, ambiguous second row.
    constraint plate_hole_source_evidence_unique_revision
        unique (project_id, plate_mark, chain_axis, document_id, page_number, evidence_revision)
);

-- --------------------------------------------------------------------------------------
-- 2. Append-only, for every role. A source observation is never rewritten and never removed.
-- --------------------------------------------------------------------------------------
create or replace function public.plate_hole_source_evidence_append_only()
returns trigger
language plpgsql
as $$
begin
    raise exception
        'PLATE_HOLE_SOURCE_REFUSED_APPEND_ONLY: % on %.% is refused; a recorded plate '
        'hole source observation is never rewritten and never removed', tg_op, tg_table_schema,
        tg_table_name
        using errcode = 'P0001';
end;
$$;

create trigger plate_hole_source_evidence_append_only
    before update or delete on public.plate_hole_source_evidence
    for each row execute function public.plate_hole_source_evidence_append_only();

-- --------------------------------------------------------------------------------------
-- 3. RLS, privileges. No browser role reaches the table; the server's own role may add a source
--    observation and read one, and nothing else. TRUNCATE is revoked because a ROW-level trigger
--    cannot see it. The helpers are called by CHECK constraints at INSERT time, under the inserting
--    role, so `service_role` must be able to execute them.
-- --------------------------------------------------------------------------------------
alter table public.plate_hole_source_evidence enable row level security;

revoke all on table public.plate_hole_source_evidence from public, anon, authenticated;

grant insert, select on table public.plate_hole_source_evidence to service_role;

revoke update, delete, truncate on table public.plate_hole_source_evidence from service_role;

revoke all on function public.plate_hole_source_chain_valid(numeric[])
    from public, anon, authenticated;
revoke all on function public.plate_hole_source_chain_closes(numeric[], numeric)
    from public, anon, authenticated;
revoke all on function public.plate_hole_source_dimensions_valid(numeric[])
    from public, anon, authenticated;
revoke all on function public.plate_hole_source_evidence_append_only()
    from public, anon, authenticated;

grant execute on function public.plate_hole_source_chain_valid(numeric[])
    to service_role;
grant execute on function public.plate_hole_source_chain_closes(numeric[], numeric)
    to service_role;
grant execute on function public.plate_hole_source_dimensions_valid(numeric[])
    to service_role;

commit;

-- The REST surface caches the schema; without this it keeps describing the database as it was —
-- the same step the J8B, J22, J28, J61 and J63G2 migrations record for the same reason.
notify pgrst, 'reload schema';
