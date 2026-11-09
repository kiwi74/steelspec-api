-- Milestone J63E2 — human-recorded MEMBER PLACEMENT, with the J63E6 PROJECT COORDINATE FRAME.
--
-- WHY THIS FILE CARRIES BOTH. J63E2 recorded a per-member free-text frame, which let two
-- members be placed in different frames and projected together — the defect J63E3 confirmed and
-- J63E4 reported. J63E6 answers it with ONE declared frame per project that every placement
-- references. The placement table must reference that frame, so the frame contract is defined
-- here, ahead of it. This file had NEVER been applied when it was amended (it is untracked and
-- no runner has executed it), so nothing recorded is being rewritten.
--
-- WHAT: three tables and their triggers. Nothing else. No row of any existing table is read,
-- written, altered or copied; no column is added to any existing table; no historical project
-- is backfilled. Immediately after this migration every project has ZERO coordinate frames and
-- ZERO placement decisions.
--
-- PLACEMENT IS NOT GEOMETRY. A row records what a human stated: a position in the project's
-- declared frame, and an orientation. Nothing is inferred from pixels, page scale, drawing
-- layout, member length, connection topology or visual proximity. It sets no gate, marks no
-- member ready and implies no fabrication readiness: 7Q, 7AA and every downstream gate
-- re-decide exactly as before.
--
-- ONE CURRENT FRAME, GUARANTEED BY THE DATABASE. `project_coordinate_frames` carries a PARTIAL
-- UNIQUE INDEX on `(project_id) WHERE current`, so two concurrent declarations for one project
-- cannot both be current: the database refuses the second whatever the caller does. A frame is
-- retired — never rewritten — by recording an invalidation, whose trigger flips the flag in the
-- same transaction and refuses if the frame is not current.
--
-- HUMAN DECLARATION, NOT ENGINEERING APPROVAL. Neither the frame nor a placement is verified;
-- the reviewer screen states that a declaration is not engineer verification, and that citing a
-- source document does not make it authoritative.
--
-- EXECUTION STATE: AUTHORED, NOT APPLIED. No runner has executed this file and it has been
-- applied to no database, live or otherwise. Applying it is a separate, credentialed operator
-- decision.

-- --------------------------------------------------------------------------------------
-- 1. THE PROJECT COORDINATE FRAME — one in force per project.
-- --------------------------------------------------------------------------------------
create table if not exists public.project_coordinate_frames (
    id                   uuid        primary key default gen_random_uuid(),
    project_id           uuid        not null,

    -- The frame's own monotonic revision within the project (1, 2, 3…). It is NOT the review
    -- revision: a project's frame outlives any one review pass, and this is the history that
    -- names which frame a placement was made against.
    frame_revision       integer     not null,

    name                 text        not null,

    -- What the frame IS. Every element is mandatory: a frame declared without its origin, or
    -- with an axis left blank, is not a frame, and a placement in it could not be read.
    origin_description   text        not null,
    x_axis_description   text        not null,
    y_axis_description   text        not null,
    z_axis_description   text        not null,

    -- The fixed conventions, stored so the declaration is self-describing and pinned here so
    -- the code and the schema cannot disagree. This is not a place for a second unit system.
    units                text        not null,
    rotation_units       text        not null,
    handedness           text        not null,

    rationale            text        not null,

    -- Optional source evidence, always the project's OWN document.
    evidence_document_id uuid        references public.project_documents(id),
    evidence_page        integer,

    declared_by          text        not null,
    declared_at          timestamptz not null default now(),

    -- The ONE frame in force for the project. Set by insertion and cleared only by the
    -- invalidation trigger below; the partial unique index makes two current frames impossible.
    current              boolean     not null default true,

    constraint project_coordinate_frames_units_check
        check (units = 'mm' and rotation_units = 'degrees' and handedness = 'RIGHT_HANDED'),

    constraint project_coordinate_frames_text_check
        check (btrim(name) <> '' and btrim(origin_description) <> ''
               and btrim(x_axis_description) <> '' and btrim(y_axis_description) <> ''
               and btrim(z_axis_description) <> '' and btrim(rationale) <> ''
               and btrim(declared_by) <> ''),

    constraint project_coordinate_frames_evidence_check
        check ((evidence_document_id is null and evidence_page is null)
               or (evidence_document_id is not null and evidence_page is not null
                   and evidence_page > 0)),

    constraint project_coordinate_frames_revision_check
        check (frame_revision >= 1),

    constraint project_coordinate_frames_revision_unique
        unique (project_id, frame_revision)
);

-- THE ATOMIC GUARANTEE: at most ONE current frame per project. Two concurrent declarations
-- cannot both be current, because the second fails this index.
create unique index if not exists project_coordinate_frames_one_current
    on public.project_coordinate_frames (project_id) where current;

-- A declared frame is NEVER rewritten. The ONE permitted change is being retired (current
-- true -> false) by the invalidation trigger, in the same transaction as its record.
create or replace function public.project_coordinate_frames_guard()
returns trigger
language plpgsql
as $$
begin
    if tg_op = 'UPDATE'
       and old.current
       and not new.current
       and (to_jsonb(new) - 'current') = (to_jsonb(old) - 'current')
    then
        return new;
    end if;
    raise exception
        'FRAME_REFUSED_APPEND_ONLY: % on %.% is refused; a declared coordinate frame is never '
        'rewritten, and the only permitted change is retiring it through a recorded '
        'invalidation',
        tg_op, tg_table_schema, tg_table_name
        using errcode = 'P0001';
end;
$$;

create trigger project_coordinate_frames_guard
    before update or delete on public.project_coordinate_frames
    for each row execute function public.project_coordinate_frames_guard();

-- --------------------------------------------------------------------------------------
-- 2. FRAME INVALIDATION — append-only, and the only way a frame is retired.
-- --------------------------------------------------------------------------------------
create table if not exists public.project_coordinate_frame_invalidations (
    id             uuid        primary key default gen_random_uuid(),
    project_id     uuid        not null,
    frame_id       uuid        not null references public.project_coordinate_frames(id),
    rationale      text        not null,
    invalidated_by text        not null,
    invalidated_at timestamptz not null default now(),

    constraint project_coordinate_frame_invalidations_text_check
        check (btrim(rationale) <> '' and btrim(invalidated_by) <> ''),

    -- A frame is invalidated AT MOST ONCE. Two concurrent invalidations cannot both be
    -- recorded, whatever the caller does.
    constraint project_coordinate_frame_invalidations_frame_unique unique (frame_id)
);

-- Applying the invalidation is the trigger's job, in the inserting transaction: the frame is
-- retired exactly when, and only when, a record of its invalidation exists.
create or replace function public.project_coordinate_frame_invalidation_apply()
returns trigger
language plpgsql
as $$
begin
    update public.project_coordinate_frames
       set current = false
     where id = new.frame_id and current;
    if not found then
        raise exception
            'FRAME_INVALIDATION_REFUSED_NOT_CURRENT: frame % is not the current frame of its '
            'project, so it cannot be invalidated; only the frame in force is retired',
            new.frame_id
            using errcode = 'P0001';
    end if;
    return new;
end;
$$;

create trigger project_coordinate_frame_invalidations_apply
    after insert on public.project_coordinate_frame_invalidations
    for each row execute function public.project_coordinate_frame_invalidation_apply();

create or replace function public.project_coordinate_frame_invalidations_append_only()
returns trigger
language plpgsql
as $$
begin
    raise exception
        'FRAME_INVALIDATION_REFUSED_APPEND_ONLY: % on %.% is refused; a recorded invalidation '
        'is never rewritten and never removed', tg_op, tg_table_schema, tg_table_name
        using errcode = 'P0001';
end;
$$;

create trigger project_coordinate_frame_invalidations_append_only
    before update or delete on public.project_coordinate_frame_invalidations
    for each row execute function public.project_coordinate_frame_invalidations_append_only();

-- --------------------------------------------------------------------------------------
-- 3. THE PLACEMENT DECISION — its values are in the frame it REFERENCES.
-- --------------------------------------------------------------------------------------
create table if not exists public.member_position_decisions (
    id                   uuid        primary key default gen_random_uuid(),

    project_id           uuid        not null,
    member_mark          text        not null,

    -- SUPPLIED: a human stated a position. UNRESOLVED: a human examined it and could not.
    decision_state       text        not null,

    -- Millimetres, in the referenced project frame. NULL exactly when UNRESOLVED.
    x_mm                 numeric,
    y_mm                 numeric,
    z_mm                 numeric,

    -- Degrees. NULL exactly when UNRESOLVED. 7Q's own rule (rotation_x/rotation_y must be
    -- zero for the connection's plane/normal validation) is deliberately NOT restated here:
    -- it is a gate's rule, and the gate remains the authority that enforces it.
    rotation_x_deg       numeric,
    rotation_y_deg       numeric,
    rotation_z_deg       numeric,

    -- THE FRAME these numbers are measured in — a reference to the project's declared frame,
    -- never a free-text string. NULL exactly when UNRESOLVED.
    frame_id             uuid        references public.project_coordinate_frames(id),

    rationale            text        not null,

    -- Optional corroboration. A page requires a document and a document requires a page.
    evidence_document_id uuid        references public.project_documents(id),
    evidence_page        integer,

    review_revision      integer     not null,
    reviewer             text        not null,
    recorded_at          timestamptz not null default now(),

    constraint member_position_decisions_state_check
        check (decision_state in ('SUPPLIED', 'UNRESOLVED')),

    -- A supplied placement states all six values AND the frame it is in; an unresolved one
    -- states none of them. A supplied placement with no frame is impossible by construction.
    constraint member_position_decisions_values_check
        check (
            (decision_state = 'SUPPLIED'
                 and x_mm is not null and y_mm is not null and z_mm is not null
                 and rotation_x_deg is not null and rotation_y_deg is not null
                 and rotation_z_deg is not null
                 and frame_id is not null)
            or (decision_state = 'UNRESOLVED'
                 and x_mm is null and y_mm is null and z_mm is null
                 and rotation_x_deg is null and rotation_y_deg is null
                 and rotation_z_deg is null
                 and frame_id is null)
        ),

    constraint member_position_decisions_evidence_check
        check ((evidence_document_id is null and evidence_page is null)
               or (evidence_document_id is not null and evidence_page is not null
                   and evidence_page > 0)),

    constraint member_position_decisions_mark_check
        check (btrim(member_mark) <> ''),

    constraint member_position_decisions_rationale_check
        check (btrim(rationale) <> ''),

    constraint member_position_decisions_reviewer_check
        check (btrim(reviewer) <> ''),

    constraint member_position_decisions_revision_check
        check (review_revision >= 0),

    -- One decision per member per revision. A duplicate is REFUSED rather than merged:
    -- changing a placement is a new revision, so the earlier one stays readable.
    constraint member_position_decisions_unique_per_revision
        unique (project_id, member_mark, review_revision)
);

-- --------------------------------------------------------------------------------------
-- 4. Append-only, for every role. A placement is never rewritten and never removed.
-- --------------------------------------------------------------------------------------
create or replace function public.member_position_decisions_append_only()
returns trigger
language plpgsql
as $$
begin
    raise exception
        'MEMBER_POSITION_REFUSED_APPEND_ONLY: % on %.% is refused; a recorded member placement '
        'is never rewritten and never removed', tg_op, tg_table_schema, tg_table_name
        using errcode = 'P0001';
end;
$$;

create trigger member_position_decisions_append_only
    before update or delete on public.member_position_decisions
    for each row execute function public.member_position_decisions_append_only();

-- --------------------------------------------------------------------------------------
-- 5. THE INSERT GUARD — a supplied placement's frame must be this project's CURRENT frame.
--
-- WHY A TRIGGER AND NOT ONLY THE ROUTE. The route reads the frame in force and then inserts;
-- between those two statements a concurrent invalidation can commit, so the route's check alone
-- cannot decide. This trigger decides INSIDE the inserting transaction, and it SERIALISES with
-- the invalidation:
--
--   * `select ... for share` takes a row-level SHARE lock on the frame row;
--   * the invalidation's `update ... set current = false` takes a row-level EXCLUSIVE lock on
--     the same row (the AFTER INSERT trigger of `project_coordinate_frame_invalidations`);
--   * the two modes CONFLICT, so whichever arrives second waits for the first to finish.
--
-- The two orders both come out safe:
--   * if the placement locks first, the invalidation waits; the placement is admitted while the
--     frame really is current, and the invalidation then retires it — the placement is EXCLUDED
--     from reconstruction, never applied;
--   * if the invalidation commits first, the waiting shared read RE-EVALUATES the row against
--     the committed version (READ COMMITTED, EvalPlanQual) and sees `current = false` — the
--     insert is REFUSED.
--
-- So a supplied placement is never COMMITTED while its frame is already non-current, and the
-- rule holds whatever the caller does. This claims ROW-LOCK SERIALISATION on one frame row, not
-- SERIALIZABLE isolation, and not anything about statements that touch other rows.
-- --------------------------------------------------------------------------------------
create or replace function public.member_position_decisions_frame_guard()
returns trigger
language plpgsql
as $$
declare
    v_current boolean;
begin
    -- An unresolved decision references no frame, so there is nothing to check.
    if new.decision_state <> 'SUPPLIED' then
        return new;
    end if;

    select f.current into v_current
      from public.project_coordinate_frames f
     where f.id = new.frame_id and f.project_id = new.project_id
       for share;

    if not found then
        raise exception
            'MEMBER_POSITION_REFUSED_FRAME_NOT_IN_PROJECT: frame % is not a frame of project %',
            new.frame_id, new.project_id
            using errcode = 'P0001';
    end if;
    if not v_current then
        raise exception
            'MEMBER_POSITION_REFUSED_FRAME_NOT_CURRENT: frame % is not the current frame of '
            'project %', new.frame_id, new.project_id
            using errcode = 'P0001';
    end if;
    return new;
end;
$$;

create trigger member_position_decisions_frame_guard
    before insert on public.member_position_decisions
    for each row execute function public.member_position_decisions_frame_guard();
