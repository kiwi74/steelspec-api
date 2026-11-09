-- ======================================================================================
-- Milestone K1A — the connection-review INSTANCE registry, and the historical backfill.
--
-- WHAT THIS FILE IS, AND WHAT IT IS NOT
--
-- ONE new table, `public.connection_review_instances`, and one row in it for each review
-- chain that already exists. That is the whole of it.
--
-- It is NOT the review-instance architecture. No existing review table gains a column, no
-- primary key or foreign key of an existing table moves, no trigger is dropped or
-- recreated, no RPC is replaced, and no row of the recorded review chain below it is read
-- for its content, altered or written. The ONE existing table this file touches is
-- `connection_review_snapshots`, and it is READ — as the source of the backfill and as the
-- subject of a read-only count — and never modified in any way. (The review chain's two
-- child tables are not named here at all, deliberately: a table listed in passing in a
-- migration's prose is indistinguishable, to every fence this repository keeps over which
-- migration may name which table, from one this file uses.)
--
-- This file is deliberately the FIRST HALF of that work: a registry can be created and
-- backfilled while every existing reader and writer keeps operating on exactly the schema
-- it operated on before, which is what makes it safe to apply on its own. The half that
-- qualifies the existing tables by instance is a later milestone's.
--
-- WHY A REGISTRY IS NEEDED AT ALL
--
-- A review chain is keyed `(project_id, review_revision)`. Two DIFFERENT evidence pictures
-- of one project therefore both want `review_revision = 0`, and the key cannot tell them
-- apart — the collision L42 established against live data, where the project's recorded
-- revision 0 describes one lineage and its currently selected lineage is another. An
-- instance is the row that will say WHICH evidence picture a chain belongs to. It is
-- created here, before anything depends on it, so that the backfill happens against a
-- record whose shape is still exactly the one the historical rows were written under.
--
-- WHY ONE INSTANCE PER CHAIN, AND WHY THAT IS DERIVED RATHER THAN LISTED
--
-- A chain is a project's recorded revisions. Today every project in the live database has
-- exactly one recorded revision — four projects, four revision-0 rows — so "one instance
-- per chain" is one row per project, and the expected result of this file is exactly four
-- rows.
--
-- Nothing above is hard-coded. The backfill reads `connection_review_snapshots` and
-- derives its rows from what is recorded there, because a migration that named four
-- project ids would be a migration that is correct only for the database it was written
-- against, and every other environment would silently get zero rows or the wrong ones.
-- The count of four is stated here as the EXPECTED RESULT of today's record, not as an
-- input.
--
-- The one case the record cannot settle is a project that has recorded MORE THAN ONE
-- revision. Which revision's evidence a single historical instance carries is then not
-- stated by anything, and this file does not choose: it refuses, before a single row is
-- inserted, and the transaction rolls back. Aggregating the revisions' evidence into one
-- list would have been the other option and it is the worse one — the union of two
-- evidence pictures is an identity that no revision ever recorded, which is exactly the
-- kind of invented value the rest of this schema refuses. The refusal is reachable in
-- principle and unreachable in today's data, which is the right way round for a guard.
--
-- WHY `evidence_run_ids` IS `json` AND IS NOT MADE UNIQUE
--
-- The column is COPIED, in type and in content, from the snapshot header's own
-- `evidence_run_ids`: a JSON array of analysis-run id STRINGS. It is NOT `uuid[]` — the
-- J22 header records why the review tables store text-preserving `json` rather than a
-- normalising type, and this column holds the same value the same way so that the copy
-- cannot differ from the thing it copies.
--
-- It carries NO unique constraint, NO foreign key to `analysis_runs`, and no index.
-- Provenance is not identity: L42 established against live data that three different
-- projects carry the SAME evidence digest with three DIFFERENT run ids, and that a single
-- instance can legitimately name more than one run (the column is a deduplicated list of
-- the runs that read the pages a document actually used). Imposing uniqueness here would
-- be asserting a rule about the record that the record does not obey.
--
-- WHY THE SELECTION COLUMNS EXIST AND ARE ALL NULL
--
-- `selected_document_id`, `selected_drawing_id` and `selected_drawing_set_id` are the
-- lineage an instance's chain is about. They are NULL for every historical instance, and
-- that is a STATEMENT rather than a placeholder: a historical chain was recorded before
-- any lineage was ever selected, and no human named one for it.
--
-- They are NOT backfilled from `project_documents.selected_drawing_id`, and that refusal is
-- the single most important line in this file. That column is MUTABLE and, on the live
-- project, it currently names a drawing belonging to the OTHER evidence picture — the one
-- the selected lineage reconstructs, not the one the historical revision 0 recorded.
-- Copying it would stamp the new picture onto the historical chain and make the two
-- instances indistinguishable afterwards, which is precisely the confusion the registry
-- exists to prevent. A historical instance therefore states its chain and its evidence and
-- names no lineage, because none was ever named.
--
-- WHY THE FOREIGN KEYS, AND WHY `on delete restrict`
--
-- All four are RESTRICT, matching the review tables' own rule rather than the CASCADE the
-- older project-child tables use. A review decision is not derived extraction output that
-- can simply be re-extracted: an instance names the picture a human's review belongs to,
-- and a cascade would let a project deletion destroy that link silently. RESTRICT makes
-- the deletion fail loudly instead. Nothing deletes a project today, so the rule is inert
-- now and deliberate later.
--
-- `unique (id, project_id)` IS CREATED HERE AND IS NOT YET USED BY ANYTHING. It exists so
-- that the review tables' composite foreign key, when a later milestone adds it, can be
-- expressed against `(id, project_id)` and thereby make "this row belongs to this
-- project's instance" a database fact rather than a claim the caller makes. It is a
-- two-column key on a table whose `id` is already unique, so it constrains nothing that is
-- not already constrained; it is created now, with the table, so that adding it later
-- never has to touch a table that already holds rows.
--
-- RLS AND GRANTS
--
-- RLS is enabled with ZERO policies: no browser role reads or writes this table, and the
-- only path in is the server-side service-role client, which re-enforces the project's
-- owner on `projects.user_id` — the repository's single authorization path. The explicit
-- revokes are the load-bearing lines rather than the enable, because Supabase's default
-- privileges grant new public tables to anon and authenticated.
--
-- Unlike the three review tables, UPDATE, DELETE and TRUNCATE are NOT revoked from
-- service_role here. That is a stated difference and not an oversight: those tables are
-- append-only, with a trigger that fires for every role and a privilege layer that
-- restates it, and this table has no such property declared and no trigger. Revoking
-- UPDATE here would say "this row is never corrected" while nothing else in the schema
-- says it, which is a claim this milestone is not entitled to make on a later milestone's
-- behalf. What this file asserts is what it was asked to assert: the server may add an
-- instance and read one, and no browser role may do either.
--
-- THE SHAPE OF THIS FILE
--
-- One transaction. The refusal guard runs before the insert, so a chain the record cannot
-- settle leaves the table exactly as it was — empty — rather than partially backfilled.
-- No existing table is named in any DDL statement; `connection_review_snapshots` appears
-- only as the SOURCE of a select and as the subject of a read-only count.
-- ======================================================================================

begin;

-- --------------------------------------------------------------------------------------
-- 1. The registry.
-- --------------------------------------------------------------------------------------
create table if not exists public.connection_review_instances (
    id                      uuid        not null default gen_random_uuid(),
    project_id              uuid        not null,

    -- The lineage this instance's chain is about. NULL for every historical instance, and
    -- never copied from the document's mutable selection; see the header.
    selected_document_id    uuid,
    selected_drawing_id     uuid,
    selected_drawing_set_id uuid,

    -- The evidence picture, verbatim in type and content from the snapshot header this
    -- instance was derived from. A JSON array of run-id strings; NOT uuid[]; not unique.
    evidence_run_ids        json        not null,

    -- When this instance was created. The database's own default, never sent by a caller.
    created_at              timestamptz not null default now(),

    constraint connection_review_instances_pkey
        primary key (id),

    constraint connection_review_instances_project_fkey
        foreign key (project_id) references public.projects (id) on delete restrict,

    constraint connection_review_instances_document_fkey
        foreign key (selected_document_id) references public.project_documents (id)
        on delete restrict,

    constraint connection_review_instances_drawing_fkey
        foreign key (selected_drawing_id) references public.drawings (id)
        on delete restrict,

    constraint connection_review_instances_drawing_set_fkey
        foreign key (selected_drawing_set_id) references public.drawing_sets (id)
        on delete restrict,

    -- The key a later milestone's composite foreign key will reference. See the header for
    -- why it is created now rather than then.
    constraint connection_review_instances_id_project_key
        unique (id, project_id)
);

-- --------------------------------------------------------------------------------------
-- 2. The historical backfill: exactly one instance per recorded review chain.
--
--    The guard first, so that a record this file cannot read unambiguously rolls the whole
--    transaction back with nothing written. Then the insert, which is a pure projection:
--    one row per recorded project, carrying that project's own recorded evidence. The
--    selection columns are simply absent from the column list, so they are NULL.
-- --------------------------------------------------------------------------------------
do $$
declare
    v_ambiguous_project uuid;
begin
    select snapshot.project_id into v_ambiguous_project
      from public.connection_review_snapshots as snapshot
     group by snapshot.project_id
    having count(*) > 1
     limit 1;

    if v_ambiguous_project is not null then
        raise exception
            'K1A_REFUSED_AMBIGUOUS_CHAIN: project % records more than one review revision, '
            'and which revision''s evidence a single historical instance carries is not '
            'stated by the record. It is not chosen here, and no instance was written',
            v_ambiguous_project
            using errcode = 'P0001';
    end if;
end;
$$;

insert into public.connection_review_instances (project_id, evidence_run_ids)
select snapshot.project_id, snapshot.evidence_run_ids
  from public.connection_review_snapshots as snapshot;

-- --------------------------------------------------------------------------------------
-- 3. RLS, privileges.
-- --------------------------------------------------------------------------------------
alter table public.connection_review_instances enable row level security;

revoke all on table public.connection_review_instances from public, anon, authenticated;

grant insert, select on table public.connection_review_instances to service_role;

commit;

-- The REST surface caches the schema; without this it keeps describing the database as it
-- was (the J8B, J22, J61, J66 and L19 migration headers record the same step for the same
-- reason).
notify pgrst, 'reload schema';
