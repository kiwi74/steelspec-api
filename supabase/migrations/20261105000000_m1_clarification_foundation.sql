-- ======================================================================================
-- Milestone M1.0 — PRODUCTION CLARIFICATION PERSISTENCE FOUNDATION.
--
-- ####################################################################################
-- # AUTHORED, NOT APPLIED. No statement in this file has been executed against any    #
-- # database. Applying it is a separate, credentialed operator decision.              #
-- ####################################################################################
--
-- Six tables for the internal clarification foundation. The workflow exposes no route,
-- share-link response page or UI in M1.0; this migration only establishes the persistence,
-- append-only audit and privilege model.
--
-- AUTHORITY
--   An external bearer-link response is recorded as
--   `EXTERNAL_RESPONDENT_UNVERIFIED` with identity `UNVERIFIED_SHARE_LINK_HOLDER`. It is
--   never automatically `ENGINEER_CONFIRMATION` and never formal engineering approval.
--   There is no column or transition that grants a release state.
--
-- APPEND-ONLY
--   Decisions, events and reviews are append-only. Evidence is immutable after binding.
--   Clarifications and share links have tightly controlled updates (status/version/current
--   pointers and link revocation/use only).
--
-- RLS
--   RLS is enabled on every table and no policy is granted to anon/authenticated. The
--   backend service role is the only writer; the browser never reads these tables directly.
-- ======================================================================================

begin;

-- --------------------------------------------------------------------------------------
-- 1. CLARIFICATIONS — controlled lifecycle, versioned question
-- --------------------------------------------------------------------------------------
create table if not exists public.clarifications (
    id                      uuid        primary key default gen_random_uuid(),
    project_id              uuid        not null references public.projects(id) on delete restrict,
    subject_key             text        not null,
    category                text        not null,
    component               text        not null,
    title                   text        not null,
    question                text        not null,
    why                     text        not null,
    interpretation          text        not null default '',
    information_needed      text        not null default '',
    downstream_impact       text        not null default '',
    intended_role           text        not null,
    allowed_roles           text[]      not null,
    options                 jsonb       not null,
    status                  text        not null default 'DRAFT',
    version                 integer     not null default 1,
    source_id               text        not null default '',
    source_sha256           text,
    revision                text        not null default '',
    created_by              text        not null,
    created_at              timestamptz not null default now(),
    updated_at              timestamptz not null default now(),
    current_decision_id     uuid,
    current_review_id       uuid,
    closed_at               timestamptz,
    conflict_status         text        not null default 'NONE',
    fabrication_impact      text        not null default 'NOT_RELEASED',

    constraint clarifications_status_check check (
        status in (
            'DRAFT', 'READY_TO_SEND', 'SENT', 'VIEWED', 'RESPONSE_RECEIVED',
            'REVIEW_REQUIRED', 'ACCEPTED', 'REJECTED', 'SUPERSEDED', 'CLOSED',
            'ROUTED_TO_ENGINEER', 'FABRICATOR_REVIEWED'
        )
    ),
    constraint clarifications_category_check check (
        category in (
            'CATEGORY_1_STEELSPEC_CAN_RESOLVE',
            'CATEGORY_2_FABRICATOR_CAN_ASSIST',
            'CATEGORY_3_ENGINEER_OR_DESIGNER_CLARIFICATION',
            'CATEGORY_4_UNRESOLVED'
        )
    ),
    constraint clarifications_intended_role_check check (
        intended_role in ('FABRICATOR', 'ENGINEER', 'DESIGNER', 'PROJECT_OWNER')
    ),
    constraint clarifications_allowed_roles_check check (
        array_length(allowed_roles, 1) > 0
        and allowed_roles <@ ARRAY['FABRICATOR', 'ENGINEER', 'DESIGNER', 'PROJECT_OWNER']::text[]
    ),
    constraint clarifications_options_check check (
        jsonb_typeof(options) = 'array' and jsonb_array_length(options) > 0
    ),
    constraint clarifications_version_check check (version >= 1),
    constraint clarifications_fabrication_impact_check check (
        fabrication_impact = 'NOT_RELEASED'
    ),
    constraint clarifications_source_sha_check check (
        source_sha256 is null or source_sha256 ~ '^[0-9a-f]{64}$'
    ),
    constraint clarifications_required_text_check check (
        btrim(subject_key) <> '' and btrim(component) <> ''
        and btrim(title) <> '' and btrim(question) <> ''
        and btrim(why) <> '' and btrim(created_by) <> ''
    )
);

-- --------------------------------------------------------------------------------------
-- 2. CLARIFICATION_DECISIONS — append-only response history
-- --------------------------------------------------------------------------------------
create table if not exists public.clarification_decisions (
    id                      uuid        primary key default gen_random_uuid(),
    clarification_id        uuid        not null references public.clarifications(id) on delete restrict,
    project_id              uuid        not null references public.projects(id) on delete restrict,
    subject_key             text        not null default '',
    component               text        not null default '',
    chosen_option_id        text        not null,
    chosen_option_label     text        not null,
    response_kind           text        not null,
    free_text               text        not null default '',
    link_role               text        not null,
    respondent_supplied_name text       not null,
    identity_status         text        not null default 'UNVERIFIED_SHARE_LINK_HOLDER',
    authority_state         text        not null,
    review_status           text        not null default 'RESPONSE_RECEIVED',
    approval_status         text        not null default 'NOT_AN_APPROVAL',
    fabrication_authority   text        not null default 'NONE',
    decision_time           timestamptz not null default now(),
    question_snapshot       text        not null,
    options_offered         jsonb       not null default '[]'::jsonb,
    evidence_snapshot       jsonb       not null default '[]'::jsonb,
    source_id               text        not null default '',
    source_document         text        not null default '',
    source_sha256           text,
    revision                text        not null default '',
    conflict_status         text        not null default 'NONE',
    notes                   jsonb       not null default '[]'::jsonb,

    constraint clarification_decisions_response_kind_check check (
        response_kind in (
            'CONFIRM', 'SELECT_ALTERNATIVE', 'PROVIDE_DIMENSION', 'PROVIDE_DESIGN',
            'ADD_COMMENT', 'ANNOTATE_DRAWING', 'UPLOAD_REVISED_DETAIL',
            'NEED_FURTHER_INFORMATION', 'REFER_TO_ENGINEER',
            'REJECT_PROPOSED_INTERPRETATION', 'NOT_SURE'
        )
    ),
    constraint clarification_decisions_role_check check (
        link_role in ('FABRICATOR', 'ENGINEER', 'DESIGNER', 'PROJECT_OWNER')
    ),
    constraint clarification_decisions_identity_check check (
        identity_status in ('UNVERIFIED_SHARE_LINK_HOLDER', 'LOCAL_PROJECT_OWNER')
    ),
    constraint clarification_decisions_authority_check check (
        authority_state in (
            'EXTERNAL_RESPONDENT_UNVERIFIED', 'FABRICATOR_INTERPRETATION',
            'FABRICATOR_MANUFACTURING_PREFERENCE', 'DESIGNER_CLARIFICATION',
            'ENGINEER_CONFIRMATION', 'REFERRAL_ONLY', 'CONFLICTED', 'MISSING'
        )
    ),
    constraint clarification_decisions_review_status_check check (
        review_status in (
            'DRAFT', 'READY_TO_SEND', 'SENT', 'VIEWED', 'RESPONSE_RECEIVED',
            'REVIEW_REQUIRED', 'ACCEPTED', 'REJECTED', 'SUPERSEDED', 'CLOSED',
            'ROUTED_TO_ENGINEER', 'FABRICATOR_REVIEWED'
        )
    ),
    constraint clarification_decisions_approval_check check (
        approval_status = 'NOT_AN_APPROVAL'
    ),
    constraint clarification_decisions_fabrication_authority_check check (
        fabrication_authority = 'NONE'
    ),
    constraint clarification_decisions_name_check check (
        btrim(respondent_supplied_name) <> ''
    ),
    constraint clarification_decisions_question_check check (
        btrim(question_snapshot) <> ''
    ),
    constraint clarification_decisions_options_check check (
        jsonb_typeof(options_offered) = 'array'
    ),
    constraint clarification_decisions_evidence_check check (
        jsonb_typeof(evidence_snapshot) = 'array'
    ),
    constraint clarification_decisions_notes_check check (
        jsonb_typeof(notes) = 'array'
    ),
    constraint clarification_decisions_source_sha_check check (
        source_sha256 is null or source_sha256 ~ '^[0-9a-f]{64}$'
    ),
    constraint clarification_decisions_conflict_check check (
        conflict_status in ('NONE', 'PRINTED_EVIDENCE_DISAGREES')
    ),
    -- An unverified bearer-link response can never be stored as engineer confirmation
    -- or formal approval; the owner/fabricator path is a fabricator interpretation only.
    constraint clarification_decisions_identity_authority_check check (
        (identity_status = 'UNVERIFIED_SHARE_LINK_HOLDER'
         and authority_state = 'EXTERNAL_RESPONDENT_UNVERIFIED')
        or (identity_status = 'LOCAL_PROJECT_OWNER'
            and authority_state = 'FABRICATOR_INTERPRETATION'
            and link_role = 'FABRICATOR')
    )
);

-- --------------------------------------------------------------------------------------
-- 3. CLARIFICATION_EVIDENCE — immutable source binding
-- --------------------------------------------------------------------------------------
create table if not exists public.clarification_evidence (
    id                      uuid        primary key default gen_random_uuid(),
    clarification_id        uuid        not null references public.clarifications(id) on delete restrict,
    caption                 text        not null,
    role                    text        not null,
    document_id             uuid        not null references public.project_documents(id) on delete restrict,
    source_sha256           text        not null,
    drawing_id              uuid        references public.drawings(id) on delete restrict,
    drawing_number          text        not null,
    page_number             integer     not null,
    revision                text        not null,
    view_reference          text,
    region                  jsonb,
    crop_sha256             text        not null,
    provenance              text        not null,
    scope_limitation        text,
    created_at              timestamptz not null default now(),

    constraint clarification_evidence_source_sha_check check (
        source_sha256 ~ '^[0-9a-f]{64}$'
    ),
    constraint clarification_evidence_crop_sha_check check (
        crop_sha256 ~ '^[0-9a-f]{64}$'
    ),
    constraint clarification_evidence_page_check check (page_number >= 1),
    constraint clarification_evidence_region_check check (
        region is null
        or (jsonb_typeof(region) = 'array' and jsonb_array_length(region) = 4)
    ),
    constraint clarification_evidence_required_text_check check (
        btrim(caption) <> '' and btrim(role) <> ''
        and btrim(drawing_number) <> '' and btrim(revision) <> ''
        and btrim(provenance) <> ''
    ),
    constraint clarification_evidence_drawing_required check (drawing_id is not null),
    constraint clarification_evidence_unique_identity
        unique (clarification_id, id)
);

-- --------------------------------------------------------------------------------------
-- 4. CLARIFICATION_EVENTS — append-only lifecycle history
-- --------------------------------------------------------------------------------------
create table if not exists public.clarification_events (
    id                      uuid        primary key default gen_random_uuid(),
    clarification_id        uuid        not null references public.clarifications(id) on delete restrict,
    at                      timestamptz not null default now(),
    status                  text        not null,
    actor_role              text        not null,
    actor_identity          text        not null,
    note                    text        not null default '',

    constraint clarification_events_status_check check (
        status in (
            'DRAFT', 'READY_TO_SEND', 'SENT', 'VIEWED', 'RESPONSE_RECEIVED',
            'REVIEW_REQUIRED', 'ACCEPTED', 'REJECTED', 'SUPERSEDED', 'CLOSED',
            'ROUTED_TO_ENGINEER', 'FABRICATOR_REVIEWED'
        )
    ),
    constraint clarification_events_role_check check (
        actor_role in ('FABRICATOR', 'ENGINEER', 'DESIGNER', 'PROJECT_OWNER')
    ),
    constraint clarification_events_actor_check check (btrim(actor_identity) <> '')
);

-- --------------------------------------------------------------------------------------
-- 5. CLARIFICATION_REVIEWS — append-only fabricator sufficiency review
-- --------------------------------------------------------------------------------------
create table if not exists public.clarification_reviews (
    id                      uuid        primary key default gen_random_uuid(),
    clarification_id        uuid        not null references public.clarifications(id) on delete restrict,
    decision_id             uuid        not null references public.clarification_decisions(id) on delete restrict,
    outcome                 text        not null,
    note                    text        not null default '',
    actor_role              text        not null,
    actor_identity          text        not null,
    reviewed_at             timestamptz not null default now(),

    constraint clarification_reviews_outcome_check check (
        outcome in (
            'SUFFICIENT_FOR_FABRICATOR_PURPOSES', 'INSUFFICIENT',
            'NEED_FURTHER_INFORMATION'
        )
    ),
    constraint clarification_reviews_role_check check (
        actor_role in ('FABRICATOR', 'PROJECT_OWNER')
    ),
    constraint clarification_reviews_actor_check check (btrim(actor_identity) <> '')
);

-- --------------------------------------------------------------------------------------
-- 6. CLARIFICATION_SHARE_LINKS — scoped token, one role, one submission
-- --------------------------------------------------------------------------------------
create table if not exists public.clarification_share_links (
    id                      uuid        primary key default gen_random_uuid(),
    clarification_id        uuid        not null references public.clarifications(id) on delete restrict,
    project_id              uuid        not null references public.projects(id) on delete restrict,
    role                    text        not null,
    token_hash              char(64)    not null unique,
    recipient_name          text        not null,
    recipient_email         text        not null,
    identity_status         text        not null default 'UNVERIFIED_SHARE_LINK_HOLDER',
    created_by              text        not null,
    created_at              timestamptz not null default now(),
    expires_at              timestamptz not null,
    revoked_at              timestamptz,
    used_at                 timestamptz,
    last_used_at            timestamptz,
    response_decision_id    uuid        references public.clarification_decisions(id) on delete restrict,

    constraint clarification_share_links_role_check check (
        role in ('FABRICATOR', 'ENGINEER', 'DESIGNER')
    ),
    constraint clarification_share_links_hash_check check (token_hash ~ '^[0-9a-f]{64}$'),
    constraint clarification_share_links_identity_check check (
        identity_status = 'UNVERIFIED_SHARE_LINK_HOLDER'
    ),
    constraint clarification_share_links_recipient_check check (
        btrim(recipient_name) <> '' and btrim(recipient_email) <> ''
    ),
    constraint clarification_share_links_expiry_check check (expires_at > created_at),
    constraint clarification_share_links_used_check check (
        used_at is null or used_at >= created_at
    ),
    constraint clarification_share_links_revoked_check check (
        revoked_at is null or revoked_at >= created_at
    )
);

-- The current pointers are added after both referenced tables exist.
alter table public.clarifications
    add constraint clarifications_current_decision_fk
    foreign key (current_decision_id) references public.clarification_decisions(id)
    on delete restrict;

alter table public.clarifications
    add constraint clarifications_current_review_fk
    foreign key (current_review_id) references public.clarification_reviews(id)
    on delete restrict;

create index if not exists clarifications_project_status_idx
    on public.clarifications (project_id, status);
create index if not exists clarification_decisions_clarification_idx
    on public.clarification_decisions (clarification_id, decision_time);
create index if not exists clarification_evidence_clarification_idx
    on public.clarification_evidence (clarification_id);
create index if not exists clarification_events_clarification_idx
    on public.clarification_events (clarification_id, at);
create index if not exists clarification_reviews_clarification_idx
    on public.clarification_reviews (clarification_id, reviewed_at);
create index if not exists clarification_share_links_clarification_idx
    on public.clarification_share_links (clarification_id, role);

-- One active (unrevoked) link per clarification and role.
create unique index if not exists clarification_share_links_one_active_per_role
    on public.clarification_share_links (clarification_id, role)
    where revoked_at is null;

-- A clarification may have one ACCEPTED answer. Referral decisions (ROUTED_TO_ENGINEER)
-- may coexist with the eventual answer; a second accepted answer is refused by the database.
create unique index if not exists clarification_decisions_one_answer_per_clarification
    on public.clarification_decisions (clarification_id)
    where review_status in ('RESPONSE_RECEIVED', 'REVIEW_REQUIRED');

-- --------------------------------------------------------------------------------------
-- Append-only / immutable triggers
-- --------------------------------------------------------------------------------------
create or replace function public.clarification_append_only()
returns trigger
language plpgsql
as $$
begin
    raise exception
        'M1_CLARIFICATION_APPEND_ONLY: % on %.% is refused; this record is never '
        'rewritten or removed', tg_op, tg_table_schema, tg_table_name
        using errcode = 'P0001';
end;
$$;

create trigger clarification_decisions_append_only
    before update or delete on public.clarification_decisions
    for each row execute function public.clarification_append_only();

create trigger clarification_events_append_only
    before update or delete on public.clarification_events
    for each row execute function public.clarification_append_only();

create trigger clarification_reviews_append_only
    before update or delete on public.clarification_reviews
    for each row execute function public.clarification_append_only();

create trigger clarification_evidence_immutable
    before update or delete on public.clarification_evidence
    for each row execute function public.clarification_append_only();

-- --------------------------------------------------------------------------------------
-- Clarification insert/update controls
-- --------------------------------------------------------------------------------------
create or replace function public.clarifications_insert_draft()
returns trigger
language plpgsql
as $$
begin
    if new.status <> 'DRAFT' or new.version <> 1 then
        raise exception
            'M1_CLARIFICATION_INSERT_REFUSED: a clarification must be inserted as '
            'DRAFT version 1' using errcode = 'P0001';
    end if;
    return new;
end;
$$;

create trigger clarifications_insert_draft
    before insert on public.clarifications
    for each row execute function public.clarifications_insert_draft();

create or replace function public.clarifications_controlled_update()
returns trigger
language plpgsql
as $$
begin
    if old.status in ('CLOSED', 'SUPERSEDED') then
        raise exception
            'M1_CLARIFICATION_TERMINAL: status % is terminal', old.status
            using errcode = 'P0001';
    end if;
    if new.version <> old.version + 1 then
        raise exception
            'M1_CLARIFICATION_VERSION: version must increase by exactly one'
            using errcode = 'P0001';
    end if;
    if new.updated_at < old.updated_at then
        raise exception
            'M1_CLARIFICATION_UPDATED_AT: updated_at cannot move backwards'
            using errcode = 'P0001';
    end if;
    if new.status <> old.status and (old.status, new.status) not in (
        ('DRAFT', 'READY_TO_SEND'), ('DRAFT', 'SENT'), ('DRAFT', 'SUPERSEDED'),
        ('READY_TO_SEND', 'SENT'), ('READY_TO_SEND', 'SUPERSEDED'),
        ('SENT', 'VIEWED'), ('SENT', 'RESPONSE_RECEIVED'),
        ('SENT', 'ROUTED_TO_ENGINEER'), ('SENT', 'REVIEW_REQUIRED'),
        ('SENT', 'CLOSED'), ('SENT', 'SUPERSEDED'),
        ('VIEWED', 'RESPONSE_RECEIVED'), ('VIEWED', 'ROUTED_TO_ENGINEER'),
        ('VIEWED', 'REVIEW_REQUIRED'), ('VIEWED', 'CLOSED'), ('VIEWED', 'SUPERSEDED'),
        ('RESPONSE_RECEIVED', 'FABRICATOR_REVIEWED'),
        ('RESPONSE_RECEIVED', 'REVIEW_REQUIRED'),
        ('RESPONSE_RECEIVED', 'CLOSED'), ('RESPONSE_RECEIVED', 'SUPERSEDED'),
        ('ROUTED_TO_ENGINEER', 'SENT'), ('ROUTED_TO_ENGINEER', 'RESPONSE_RECEIVED'),
        ('ROUTED_TO_ENGINEER', 'REVIEW_REQUIRED'),
        ('ROUTED_TO_ENGINEER', 'CLOSED'), ('ROUTED_TO_ENGINEER', 'SUPERSEDED'),
        ('REVIEW_REQUIRED', 'FABRICATOR_REVIEWED'),
        ('REVIEW_REQUIRED', 'RESPONSE_RECEIVED'),
        ('REVIEW_REQUIRED', 'CLOSED'), ('REVIEW_REQUIRED', 'SUPERSEDED'),
        ('FABRICATOR_REVIEWED', 'CLOSED'), ('FABRICATOR_REVIEWED', 'SUPERSEDED'),
        ('ACCEPTED', 'CLOSED'), ('ACCEPTED', 'SUPERSEDED'),
        ('REJECTED', 'CLOSED'), ('REJECTED', 'SUPERSEDED')
    ) then
        raise exception
            'M1_CLARIFICATION_TRANSITION: % cannot become %', old.status, new.status
            using errcode = 'P0001';
    end if;
    if old.status <> 'DRAFT' and (
        new.project_id is distinct from old.project_id
        or new.subject_key is distinct from old.subject_key
        or new.category is distinct from old.category
        or new.component is distinct from old.component
        or new.title is distinct from old.title
        or new.question is distinct from old.question
        or new.why is distinct from old.why
        or new.interpretation is distinct from old.interpretation
        or new.information_needed is distinct from old.information_needed
        or new.downstream_impact is distinct from old.downstream_impact
        or new.intended_role is distinct from old.intended_role
        or new.allowed_roles is distinct from old.allowed_roles
        or new.options is distinct from old.options
        or new.source_id is distinct from old.source_id
        or new.source_sha256 is distinct from old.source_sha256
        or new.revision is distinct from old.revision
        or new.created_by is distinct from old.created_by
        or new.created_at is distinct from old.created_at
    ) then
        raise exception
            'M1_CLARIFICATION_IMMUTABLE: question/evidence/roles are immutable after DRAFT'
            using errcode = 'P0001';
    end if;
    return new;
end;
$$;

create trigger clarifications_controlled_update
    before update on public.clarifications
    for each row execute function public.clarifications_controlled_update();

-- --------------------------------------------------------------------------------------
-- Share-link controlled update
-- --------------------------------------------------------------------------------------
create or replace function public.clarification_share_links_controlled_update()
returns trigger
language plpgsql
as $$
begin
    if new.token_hash is distinct from old.token_hash
       or new.clarification_id is distinct from old.clarification_id
       or new.project_id is distinct from old.project_id
       or new.role is distinct from old.role
       or new.recipient_name is distinct from old.recipient_name
       or new.recipient_email is distinct from old.recipient_email
       or new.identity_status is distinct from old.identity_status
       or new.created_by is distinct from old.created_by
       or new.created_at is distinct from old.created_at
       or new.expires_at is distinct from old.expires_at then
        raise exception
            'M1_SHARE_LINK_IMMUTABLE: only revocation and use may change a share link'
            using errcode = 'P0001';
    end if;
    if old.revoked_at is not null and new.revoked_at is distinct from old.revoked_at then
        raise exception 'M1_SHARE_LINK_REVOKED: revocation is one-way'
            using errcode = 'P0001';
    end if;
    if old.used_at is not null and new.used_at is distinct from old.used_at then
        raise exception 'M1_SHARE_LINK_USED: the one submission is already recorded'
            using errcode = 'P0001';
    end if;
    if old.response_decision_id is not null
       and new.response_decision_id is distinct from old.response_decision_id then
        raise exception 'M1_SHARE_LINK_DECISION: the response decision is immutable'
            using errcode = 'P0001';
    end if;
    return new;
end;
$$;

create trigger clarification_share_links_controlled_update
    before update on public.clarification_share_links
    for each row execute function public.clarification_share_links_controlled_update();

-- --------------------------------------------------------------------------------------
-- Same-clarification and parent-state validation triggers
-- --------------------------------------------------------------------------------------
create or replace function public.clarification_decisions_validate()
returns trigger
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    parent public.clarifications%rowtype;
begin
    select * into parent from public.clarifications where id = new.clarification_id;
    if not found then
        raise exception 'DECISION_CLARIFICATION_UNKNOWN: no parent clarification'
            using errcode = 'P0001';
    end if;
    if parent.status not in ('SENT', 'VIEWED', 'ROUTED_TO_ENGINEER') then
        raise exception 'DECISION_PARENT_NOT_OPEN: parent is %', parent.status
            using errcode = 'P0001';
    end if;
    if new.project_id <> parent.project_id then
        raise exception 'DECISION_PROJECT_MISMATCH: decision project is not the parent project'
            using errcode = 'P0001';
    end if;
    return new;
end;
$$;

create trigger clarification_decisions_validate
    before insert on public.clarification_decisions
    for each row execute function public.clarification_decisions_validate();

create or replace function public.clarification_reviews_validate()
returns trigger
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    parent public.clarifications%rowtype;
    decision public.clarification_decisions%rowtype;
begin
    select * into parent from public.clarifications where id = new.clarification_id;
    if not found then
        raise exception 'REVIEW_CLARIFICATION_UNKNOWN: no parent clarification'
            using errcode = 'P0001';
    end if;
    if parent.status not in ('RESPONSE_RECEIVED', 'REVIEW_REQUIRED') then
        raise exception 'REVIEW_PARENT_NOT_READY: parent is %', parent.status
            using errcode = 'P0001';
    end if;
    select * into decision from public.clarification_decisions where id = new.decision_id;
    if not found or decision.clarification_id <> new.clarification_id then
        raise exception 'REVIEW_DECISION_MISMATCH: decision is not from this clarification'
            using errcode = 'P0001';
    end if;
    if decision.authority_state <> 'EXTERNAL_RESPONDENT_UNVERIFIED' then
        raise exception 'REVIEW_DECISION_NOT_EXTERNAL: sufficiency review applies to an unverified external response'
            using errcode = 'P0001';
    end if;
    if parent.current_decision_id is distinct from new.decision_id then
        raise exception 'REVIEW_DECISION_NOT_CURRENT: decision is not the current response'
            using errcode = 'P0001';
    end if;
    return new;
end;
$$;

create trigger clarification_reviews_validate
    before insert on public.clarification_reviews
    for each row execute function public.clarification_reviews_validate();

create or replace function public.clarification_share_links_validate()
returns trigger
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    parent public.clarifications%rowtype;
    decision public.clarification_decisions%rowtype;
begin
    select * into parent from public.clarifications where id = new.clarification_id;
    if not found then
        raise exception 'SHARE_LINK_CLARIFICATION_UNKNOWN: no parent clarification'
            using errcode = 'P0001';
    end if;
    if new.project_id <> parent.project_id then
        raise exception 'SHARE_LINK_PROJECT_MISMATCH: link project is not the parent project'
            using errcode = 'P0001';
    end if;
    if not (new.role = any(parent.allowed_roles)) then
        raise exception 'SHARE_LINK_ROLE_MISMATCH: role is not allowed for this clarification'
            using errcode = 'P0001';
    end if;
    if tg_op = 'INSERT' then
        if parent.status not in ('DRAFT', 'READY_TO_SEND', 'ROUTED_TO_ENGINEER') then
            raise exception 'SHARE_LINK_PARENT_NOT_SENDABLE: parent is %', parent.status
                using errcode = 'P0001';
        end if;
        if new.used_at is not null or new.response_decision_id is not null then
            raise exception 'SHARE_LINK_INSERT_MUST_BE_UNUSED: a new link starts unused'
                using errcode = 'P0001';
        end if;
    else
        if new.response_decision_id is not null then
            select * into decision from public.clarification_decisions
                where id = new.response_decision_id;
            if not found
               or decision.clarification_id <> new.clarification_id then
                raise exception 'SHARE_LINK_DECISION_MISMATCH: decision is not from this clarification'
                    using errcode = 'P0001';
            end if;
            if new.used_at is null then
                raise exception 'SHARE_LINK_DECISION_REQUIRES_USE: a response decision requires used_at'
                    using errcode = 'P0001';
            end if;
        end if;
    end if;
    return new;
end;
$$;

create trigger clarification_share_links_validate
    before insert or update on public.clarification_share_links
    for each row execute function public.clarification_share_links_validate();

create or replace function public.clarification_evidence_validate()
returns trigger
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    parent public.clarifications%rowtype;
    document public.project_documents%rowtype;
    drawing public.drawings%rowtype;
    drawing_set public.drawing_sets%rowtype;
begin
    select * into parent from public.clarifications where id = new.clarification_id;
    if not found then
        raise exception 'EVIDENCE_CLARIFICATION_UNKNOWN: no parent clarification'
            using errcode = 'P0001';
    end if;
    if parent.status <> 'DRAFT' then
        raise exception 'EVIDENCE_PARENT_NOT_DRAFT: evidence is bound only to a draft'
            using errcode = 'P0001';
    end if;

    select * into document from public.project_documents where id = new.document_id;
    if not found then
        raise exception 'EVIDENCE_DOCUMENT_NOT_FOUND: no such document'
            using errcode = 'P0001';
    end if;
    if document.project_id <> parent.project_id then
        raise exception 'EVIDENCE_DOCUMENT_PROJECT_MISMATCH: document is from another project'
            using errcode = 'P0001';
    end if;
    if document.content_sha256 is null then
        raise exception 'EVIDENCE_SOURCE_SHA_MISSING: document has no recorded content SHA'
            using errcode = 'P0001';
    end if;
    if document.content_sha256 <> new.source_sha256 then
        raise exception 'EVIDENCE_SOURCE_SHA_MISMATCH: supplied source SHA does not match the document'
            using errcode = 'P0001';
    end if;

    select * into drawing from public.drawings where id = new.drawing_id;
    if not found then
        raise exception 'EVIDENCE_DRAWING_NOT_FOUND: no such drawing'
            using errcode = 'P0001';
    end if;
    select * into drawing_set from public.drawing_sets where id = drawing.drawing_set_id;
    if not found or drawing_set.project_id <> parent.project_id then
        raise exception 'EVIDENCE_DRAWING_PROJECT_MISMATCH: drawing is from another project'
            using errcode = 'P0001';
    end if;
    if drawing.document_id is distinct from new.document_id then
        raise exception 'EVIDENCE_DRAWING_DOCUMENT_MISMATCH: drawing does not belong to the document'
            using errcode = 'P0001';
    end if;

    if document.page_count is null then
        raise exception 'EVIDENCE_PAGE_UNVERIFIED: document has no page count'
            using errcode = 'P0001';
    end if;
    if new.page_number < 1 or new.page_number > document.page_count then
        raise exception 'EVIDENCE_PAGE_INVALID: page is outside the document'
            using errcode = 'P0001';
    end if;
    if drawing.page_count is not null and new.page_number > drawing.page_count then
        raise exception 'EVIDENCE_PAGE_INVALID: page is outside the drawing'
            using errcode = 'P0001';
    end if;

    if not exists (
        select 1 from public.page_extraction_captures capture
        where capture.drawing_id = new.drawing_id
          and capture.page_number = new.page_number
          and capture.payload->>'drawing_number' = new.drawing_number
          and capture.payload->>'revision' = new.revision
    ) then
        raise exception 'EVIDENCE_DRAWING_IDENTITY_UNVERIFIED: no capture supports the drawing number and revision'
            using errcode = 'P0001';
    end if;
    return new;
end;
$$;

create trigger clarification_evidence_validate
    before insert on public.clarification_evidence
    for each row execute function public.clarification_evidence_validate();

create or replace function public.clarifications_current_pointers_validate()
returns trigger
language plpgsql
security definer
set search_path = public, pg_temp
as $$
begin
    if new.current_decision_id is not null then
        if not exists (
            select 1 from public.clarification_decisions
            where id = new.current_decision_id
              and clarification_id = new.id
        ) then
            raise exception 'CURRENT_DECISION_MISMATCH: current decision is not from this clarification'
                using errcode = 'P0001';
        end if;
    end if;
    if new.current_review_id is not null then
        if not exists (
            select 1 from public.clarification_reviews
            where id = new.current_review_id
              and clarification_id = new.id
        ) then
            raise exception 'CURRENT_REVIEW_MISMATCH: current review is not from this clarification'
                using errcode = 'P0001';
        end if;
    end if;
    return new;
end;
$$;

create trigger clarifications_current_pointers_validate
    before insert or update on public.clarifications
    for each row execute function public.clarifications_current_pointers_validate();

-- --------------------------------------------------------------------------------------
-- Atomic RPCs — the response and lifecycle transaction boundaries
-- --------------------------------------------------------------------------------------
create or replace function public.send_clarification(
    p_link jsonb,
    p_event jsonb,
    p_updated_at timestamptz
)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    parent public.clarifications%rowtype;
    link public.clarification_share_links%rowtype;
begin
    select * into parent from public.clarifications
        where id = (p_link->>'clarification_id')::uuid
        for update;
    if not found then
        raise exception 'CLARIFICATION_NOT_FOUND: no such clarification'
            using errcode = 'P0001';
    end if;
    if parent.status not in ('DRAFT', 'READY_TO_SEND', 'ROUTED_TO_ENGINEER') then
        raise exception 'CLARIFICATION_NOT_OPEN: parent is %', parent.status
            using errcode = 'P0001';
    end if;
    if (p_link->>'project_id')::uuid <> parent.project_id then
        raise exception 'SHARE_LINK_PROJECT_MISMATCH: link project is not the parent project'
            using errcode = 'P0001';
    end if;
    insert into public.clarification_share_links
        select * from jsonb_populate_record(
            null::public.clarification_share_links, p_link);
    update public.clarifications
        set status = 'SENT',
            version = parent.version + 1,
            updated_at = coalesce(p_updated_at, now())
        where id = parent.id;
    insert into public.clarification_events
        select * from jsonb_populate_record(
            null::public.clarification_events, p_event);
    select * into link from public.clarification_share_links
        where id = (p_link->>'id')::uuid;
    return to_jsonb(link);
end;
$$;

create or replace function public.record_clarification_response(
    p_decision jsonb,
    p_link_id uuid,
    p_used_at timestamptz,
    p_new_status text,
    p_conflict_status text,
    p_event jsonb
)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    parent public.clarifications%rowtype;
    link public.clarification_share_links%rowtype;
    decision public.clarification_decisions%rowtype;
    v_used_at timestamptz := coalesce(p_used_at, now());
begin
    select * into parent from public.clarifications
        where id = (p_decision->>'clarification_id')::uuid
        for update;
    if not found then
        raise exception 'CLARIFICATION_NOT_FOUND: no such clarification'
            using errcode = 'P0001';
    end if;
    if parent.status not in ('SENT', 'VIEWED', 'ROUTED_TO_ENGINEER') then
        raise exception 'CLARIFICATION_NOT_OPEN: parent is %', parent.status
            using errcode = 'P0001';
    end if;
    if p_new_status not in (
        'RESPONSE_RECEIVED', 'ROUTED_TO_ENGINEER', 'REVIEW_REQUIRED'
    ) then
        raise exception 'CLARIFICATION_RESPONSE_STATUS_INVALID: %', p_new_status
            using errcode = 'P0001';
    end if;
    if (p_decision->>'review_status') <> p_new_status then
        raise exception 'CLARIFICATION_RESPONSE_STATUS_MISMATCH: decision and request disagree'
            using errcode = 'P0001';
    end if;
    if (p_event->>'status') <> p_new_status then
        raise exception 'CLARIFICATION_RESPONSE_EVENT_MISMATCH: event and request disagree'
            using errcode = 'P0001';
    end if;

    if p_link_id is not null then
        select * into link from public.clarification_share_links
            where id = p_link_id for update;
        if not found then
            raise exception 'SHARE_LINK_UNKNOWN: no such share link'
                using errcode = 'P0001';
        end if;
        if link.clarification_id <> parent.id then
            raise exception 'SHARE_LINK_ROLE_MISMATCH: link is from another clarification'
                using errcode = 'P0001';
        end if;
        if link.revoked_at is not null then
            raise exception 'SHARE_LINK_REVOKED: the link was revoked'
                using errcode = 'P0001';
        end if;
        if link.used_at is not null then
            raise exception 'SHARE_LINK_USED: the link already has its one submission'
                using errcode = 'P0001';
        end if;
        if link.expires_at <= v_used_at then
            raise exception 'SHARE_LINK_EXPIRED: the link has expired'
                using errcode = 'P0001';
        end if;
        if not (link.role = any(parent.allowed_roles)) then
            raise exception 'SHARE_LINK_ROLE_MISMATCH: role is not allowed here'
                using errcode = 'P0001';
        end if;
        if link.role <> (p_decision->>'link_role') then
            raise exception 'SHARE_LINK_ROLE_MISMATCH: decision role is not the link role'
                using errcode = 'P0001';
        end if;
        if (p_decision->>'identity_status') <> 'UNVERIFIED_SHARE_LINK_HOLDER' then
            raise exception 'ROLE_NOT_PERMITTED: a bearer-link response is unverified external'
                using errcode = 'P0001';
        end if;
    else
        if (p_decision->>'identity_status') <> 'LOCAL_PROJECT_OWNER' then
            raise exception 'ROLE_NOT_PERMITTED: no-link response must be the local owner'
                using errcode = 'P0001';
        end if;
        if (p_decision->>'link_role') <> 'FABRICATOR' then
            raise exception 'ROLE_NOT_PERMITTED: owner response must be a fabricator response'
                using errcode = 'P0001';
        end if;
    end if;

    insert into public.clarification_decisions
        select * from jsonb_populate_record(
            null::public.clarification_decisions, p_decision);

    if p_link_id is not null then
        update public.clarification_share_links
            set used_at = v_used_at,
                last_used_at = v_used_at,
                response_decision_id = (p_decision->>'id')::uuid
            where id = p_link_id;
    end if;

    update public.clarifications
        set status = p_new_status,
            version = parent.version + 1,
            updated_at = v_used_at,
            current_decision_id = (p_decision->>'id')::uuid,
            conflict_status = p_conflict_status
        where id = parent.id;

    insert into public.clarification_events
        select * from jsonb_populate_record(
            null::public.clarification_events, p_event);

    select * into decision from public.clarification_decisions
        where id = (p_decision->>'id')::uuid;
    return to_jsonb(decision);
end;
$$;

create or replace function public.record_clarification_review(
    p_review jsonb,
    p_event jsonb,
    p_updated_at timestamptz
)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    parent public.clarifications%rowtype;
    review public.clarification_reviews%rowtype;
begin
    select * into parent from public.clarifications
        where id = (p_review->>'clarification_id')::uuid
        for update;
    if not found then
        raise exception 'CLARIFICATION_NOT_FOUND: no such clarification'
            using errcode = 'P0001';
    end if;
    if parent.status not in ('RESPONSE_RECEIVED', 'REVIEW_REQUIRED') then
        raise exception 'REVIEW_NOT_AVAILABLE: parent is %', parent.status
            using errcode = 'P0001';
    end if;
    if parent.current_decision_id is distinct from (p_review->>'decision_id')::uuid then
        raise exception 'REVIEW_NOT_AVAILABLE: decision is not the current response'
            using errcode = 'P0001';
    end if;
    insert into public.clarification_reviews
        select * from jsonb_populate_record(
            null::public.clarification_reviews, p_review);
    update public.clarifications
        set status = 'FABRICATOR_REVIEWED',
            version = parent.version + 1,
            updated_at = coalesce(p_updated_at, now()),
            current_review_id = (p_review->>'id')::uuid
        where id = parent.id;
    insert into public.clarification_events
        select * from jsonb_populate_record(
            null::public.clarification_events, p_event);
    select * into review from public.clarification_reviews
        where id = (p_review->>'id')::uuid;
    return to_jsonb(review);
end;
$$;

create or replace function public.close_clarification(
    p_clarification_id uuid,
    p_event jsonb,
    p_updated_at timestamptz
)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    parent public.clarifications%rowtype;
    at timestamptz := coalesce(p_updated_at, now());
begin
    select * into parent from public.clarifications
        where id = p_clarification_id for update;
    if not found then
        raise exception 'CLARIFICATION_NOT_FOUND: no such clarification'
            using errcode = 'P0001';
    end if;
    if parent.status not in (
        'SENT', 'VIEWED', 'RESPONSE_RECEIVED', 'REVIEW_REQUIRED',
        'ROUTED_TO_ENGINEER', 'FABRICATOR_REVIEWED'
    ) then
        raise exception 'CLARIFICATION_CLOSED: parent is %', parent.status
            using errcode = 'P0001';
    end if;
    update public.clarifications
        set status = 'CLOSED',
            version = parent.version + 1,
            updated_at = at,
            closed_at = at
        where id = parent.id;
    insert into public.clarification_events
        select * from jsonb_populate_record(
            null::public.clarification_events, p_event);
    select * into parent from public.clarifications where id = p_clarification_id;
    return to_jsonb(parent);
end;
$$;

create or replace function public.revoke_clarification_link(
    p_link_id uuid,
    p_event jsonb,
    p_revoked_at timestamptz
)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    parent public.clarifications%rowtype;
    link public.clarification_share_links%rowtype;
    at timestamptz := coalesce(p_revoked_at, now());
    clarification_id uuid;
begin
    select l.clarification_id into clarification_id
        from public.clarification_share_links l where l.id = p_link_id;
    if clarification_id is null then
        raise exception 'SHARE_LINK_UNKNOWN: no such share link'
            using errcode = 'P0001';
    end if;
    select * into parent from public.clarifications
        where id = clarification_id for update;
    select * into link from public.clarification_share_links
        where id = p_link_id for update;
    if link.revoked_at is not null then
        return to_jsonb(link);
    end if;
    update public.clarification_share_links
        set revoked_at = at where id = p_link_id;
    insert into public.clarification_events
        select * from jsonb_populate_record(
            null::public.clarification_events, p_event);
    select * into link from public.clarification_share_links where id = p_link_id;
    return to_jsonb(link);
end;
$$;

-- --------------------------------------------------------------------------------------
-- RLS and privileges
-- --------------------------------------------------------------------------------------
alter table public.clarifications enable row level security;
alter table public.clarification_decisions enable row level security;
alter table public.clarification_evidence enable row level security;
alter table public.clarification_events enable row level security;
alter table public.clarification_reviews enable row level security;
alter table public.clarification_share_links enable row level security;

revoke all on table public.clarifications from public, anon, authenticated;
revoke all on table public.clarification_decisions from public, anon, authenticated;
revoke all on table public.clarification_evidence from public, anon, authenticated;
revoke all on table public.clarification_events from public, anon, authenticated;
revoke all on table public.clarification_reviews from public, anon, authenticated;
revoke all on table public.clarification_share_links from public, anon, authenticated;

grant select, insert, update on table public.clarifications to service_role;
revoke delete, truncate on table public.clarifications from service_role;

grant select, insert on table public.clarification_decisions to service_role;
revoke update, delete, truncate on table public.clarification_decisions from service_role;

grant select, insert on table public.clarification_evidence to service_role;
revoke update, delete, truncate on table public.clarification_evidence from service_role;

grant select, insert on table public.clarification_events to service_role;
revoke update, delete, truncate on table public.clarification_events from service_role;

grant select, insert on table public.clarification_reviews to service_role;
revoke update, delete, truncate on table public.clarification_reviews from service_role;

grant select, insert, update on table public.clarification_share_links to service_role;
revoke delete, truncate on table public.clarification_share_links from service_role;

revoke all on function public.clarification_append_only()
    from public, anon, authenticated;
revoke all on function public.clarifications_insert_draft()
    from public, anon, authenticated;
revoke all on function public.clarifications_controlled_update()
    from public, anon, authenticated;
revoke all on function public.clarification_share_links_controlled_update()
    from public, anon, authenticated;

revoke all on function public.clarification_decisions_validate()
    from public, anon, authenticated;
grant execute on function public.clarification_decisions_validate() to service_role;

revoke all on function public.clarification_reviews_validate()
    from public, anon, authenticated;
grant execute on function public.clarification_reviews_validate() to service_role;

revoke all on function public.clarification_share_links_validate()
    from public, anon, authenticated;
grant execute on function public.clarification_share_links_validate() to service_role;

revoke all on function public.clarification_evidence_validate()
    from public, anon, authenticated;
grant execute on function public.clarification_evidence_validate() to service_role;

revoke all on function public.clarifications_current_pointers_validate()
    from public, anon, authenticated;
grant execute on function public.clarifications_current_pointers_validate() to service_role;

revoke all on function public.send_clarification(jsonb, jsonb, timestamptz)
    from public, anon, authenticated;
grant execute on function public.send_clarification(jsonb, jsonb, timestamptz)
    to service_role;

revoke all on function public.record_clarification_response(
    jsonb, uuid, timestamptz, text, text, jsonb)
    from public, anon, authenticated;
grant execute on function public.record_clarification_response(
    jsonb, uuid, timestamptz, text, text, jsonb) to service_role;

revoke all on function public.record_clarification_review(
    jsonb, jsonb, timestamptz)
    from public, anon, authenticated;
grant execute on function public.record_clarification_review(
    jsonb, jsonb, timestamptz) to service_role;

revoke all on function public.close_clarification(
    uuid, jsonb, timestamptz)
    from public, anon, authenticated;
grant execute on function public.close_clarification(
    uuid, jsonb, timestamptz) to service_role;

revoke all on function public.revoke_clarification_link(
    uuid, jsonb, timestamptz)
    from public, anon, authenticated;
grant execute on function public.revoke_clarification_link(
    uuid, jsonb, timestamptz) to service_role;

commit;

notify pgrst, 'reload schema';
