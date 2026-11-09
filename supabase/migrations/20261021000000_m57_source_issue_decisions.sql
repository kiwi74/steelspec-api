-- ======================================================================================
-- Milestone M57 — EXPLICIT SOURCE-ISSUE APPLICABILITY AND SUPERSESSION DECISIONS.
--
-- ####################################################################################
-- # AUTHORED, NOT APPLIED. No statement in this file has been executed against any    #
-- # database. Applying it is a separate, credentialed operator decision.              #
-- ####################################################################################
--
-- WHY THIS TABLE
-- ==============
-- The source-issue register can state that two issues are in conflict, but the product had
-- no way to record an authorised human's choice of the governing issue (or an explicit
-- supersession). This is the append-only record for that decision. It does not read or
-- rewrite a source document, an extraction, an inventory or a package; it records the
-- reviewer's decision and the exact issue identities it was made about.
--
-- THE DECISION IS NOT THE COVERAGE. A recorded GOVERNING_ISSUE / SUPERSEDES decision can
-- establish the governing issue, but package coverage still requires every source-derived
-- completeness requirement and every independent engineering limitation to be satisfied.
-- An UNRESOLVED decision preserves the conflict and cannot make coverage VERIFIED.
--
-- AUTHORITY
-- =========
-- The current application authorization admits the project owner to the project's review
-- routes. `authority_basis` records that supported basis explicitly. That proves ownership,
-- NOT qualified engineering or document-control authority. There is no separate
-- source/document-authority role in this workload, and this table does not invent one.
-- M58 therefore BLOCKS real decision writes at the authenticated route until a governance
-- model explicitly establishes that authority. Applying this table alone does not unlock
-- real decisions.
--
-- APPEND-ONLY
-- ===========
-- A decision is never changed and never deleted. A changed decision is a NEW row against a
-- later review revision (the unique key refuses a second decision for the same drawing at the
-- same revision); the earlier row remains readable. `supersedes_decision_id` is an optional
-- explicit link to the decision this row replaces.
-- ======================================================================================

begin;

create table if not exists public.source_issue_decisions (
    id                         uuid        primary key default gen_random_uuid(),
    project_id                 uuid        not null,
    drawing_number             text        not null,

    -- GOVERNING_ISSUE | SUPERSEDES | UNRESOLVED
    decision_kind              text        not null,

    -- The governing issue's exact source document, when the kind names one. The SHA-256 and
    -- revision are the identity; the document id is an additional recorded address.
    governing_document_id      uuid        references public.project_documents(id),
    governing_document_sha256  text,
    governing_revision         text,

    -- The issue explicitly superseded by a SUPERSEDES decision.
    superseded_document_id     uuid        references public.project_documents(id),
    superseded_document_sha256 text,
    superseded_revision        text,

    -- Every exact source issue under evaluation, as
    -- [{"document_sha256": "...", "drawing_number": "...", "revision": "..."}].
    -- The application requires this set to equal the issues under evaluation exactly; an
    -- issue outside this scope cannot inherit the decision.
    issue_identities           json        not null,

    rationale                  text        not null,
    evidence                   text        not null,

    -- The review/source-set revision the decision was made against. A decision is never
    -- applied to a different revision.
    review_revision            integer     not null,

    -- Server-controlled: the authenticated reviewer and the application's supported basis.
    reviewer                   text        not null,
    authority_basis            text        not null default 'PROJECT_OWNER',

    -- Optional explicit link to the prior decision this row replaces. The self-reference does
    -- not rewrite the prior row; it records the direction of the replacement.
    supersedes_decision_id     uuid        references public.source_issue_decisions(id),

    recorded_at                timestamptz not null default now(),

    constraint source_issue_decisions_kind_check
        check (decision_kind in ('GOVERNING_ISSUE', 'SUPERSEDES', 'UNRESOLVED')),

    constraint source_issue_decisions_authority_check
        check (authority_basis = 'PROJECT_OWNER'),

    constraint source_issue_decisions_revision_check
        check (review_revision >= 0),

    constraint source_issue_decisions_drawing_check
        check (btrim(drawing_number) <> ''),

    constraint source_issue_decisions_rationale_check
        check (btrim(rationale) <> ''),

    constraint source_issue_decisions_evidence_check
        check (btrim(evidence) <> ''),

    constraint source_issue_decisions_reviewer_check
        check (btrim(reviewer) <> ''),

    constraint source_issue_decisions_sha_check
        check (
            (governing_document_sha256 is null
             or governing_document_sha256 ~ '^[0-9a-f]{64}$')
            and (superseded_document_sha256 is null
                 or superseded_document_sha256 ~ '^[0-9a-f]{64}$')
        ),

    constraint source_issue_decisions_identities_check
        check (json_typeof(issue_identities) = 'array'
               and json_array_length(issue_identities) > 0),

    -- GOVERNING_ISSUE: exactly one governing issue, no superseded issue.
    -- SUPERSEDES: both a governing and a distinct superseded issue.
    -- UNRESOLVED: no governing/superseded issue is chosen.
    constraint source_issue_decisions_outcome_check
        check (
            (decision_kind = 'GOVERNING_ISSUE'
                and governing_document_sha256 is not null
                and governing_revision is not null
                and superseded_document_sha256 is null
                and superseded_revision is null)
            or (decision_kind = 'SUPERSEDES'
                and governing_document_sha256 is not null
                and governing_revision is not null
                and superseded_document_sha256 is not null
                and superseded_revision is not null
                and (governing_document_sha256, governing_revision)
                    is distinct from (superseded_document_sha256, superseded_revision))
            or (decision_kind = 'UNRESOLVED'
                and governing_document_sha256 is null
                and governing_revision is null
                and superseded_document_sha256 is null
                and superseded_revision is null)
        ),

    -- Optional document ids are paired with their exact SHA/revision; a document id alone is
    -- not a decision identity.
    constraint source_issue_decisions_governing_document_check
        check (governing_document_id is null or governing_document_sha256 is not null),
    constraint source_issue_decisions_superseded_document_check
        check (superseded_document_id is null or superseded_document_sha256 is not null),

    -- One decision per drawing per revision. A changed decision is a NEW revision, never an
    -- overwrite of the recorded one.
    constraint source_issue_decisions_unique_per_revision
        unique (project_id, drawing_number, review_revision)
);

-- --------------------------------------------------------------------------------------
-- Append-only, for every role.
-- --------------------------------------------------------------------------------------
create or replace function public.source_issue_decisions_append_only()
returns trigger
language plpgsql
as $$
begin
    raise exception
        'SOURCE_ISSUE_DECISION_REFUSED_APPEND_ONLY: % on %.% is refused; a recorded '
        'source-issue decision is never rewritten and never removed',
        tg_op, tg_table_schema, tg_table_name
        using errcode = 'P0001';
end;
$$;

create trigger source_issue_decisions_append_only
    before update or delete on public.source_issue_decisions
    for each row execute function public.source_issue_decisions_append_only();

-- --------------------------------------------------------------------------------------
-- RLS and privileges, following the existing decision tables.
-- --------------------------------------------------------------------------------------
alter table public.source_issue_decisions enable row level security;

revoke all on table public.source_issue_decisions from public, anon, authenticated;

grant insert, select on table public.source_issue_decisions to service_role;

revoke update, delete, truncate on table public.source_issue_decisions from service_role;

revoke all on function public.source_issue_decisions_append_only()
    from public, anon, authenticated;

commit;

notify pgrst, 'reload schema';
