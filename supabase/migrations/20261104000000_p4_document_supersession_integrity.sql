-- ======================================================================================
-- P4 — DOCUMENT SUPERSESSION INTEGRITY.
--
-- WHAT THIS FILE IS
-- =================
-- `public.project_documents.supersedes_document_id` is a single nullable predecessor
-- reference. Before this file only ONE of its three integrity rules was enforced: a CHECK
-- refused a document superseding itself. Two gaps remained:
--
--   * a document could name a predecessor belonging to ANOTHER PROJECT, because the
--     foreign key referenced `id` alone;
--   * supersession chains could contain CYCLES, because nothing walked the chain.
--
-- This file closes both, and closes the concurrency hole that a per-row check leaves open.
--
-- WHAT IS ADDED
-- =============
--   1. A project-scoped unique key `(project_id, id)`, so a foreign key can be scoped to
--      the project as well as the document.
--   2. A composite same-project foreign key on `(project_id, supersedes_document_id)`,
--      added NOT VALID and then validated in the same transaction. The read-only preflight
--      found 26 documents and ZERO supersession edges, so validation has no row to repair.
--   3. A shared cycle walk, bounded at 200 links, that traverses only same-project edges.
--   4. An immediate BEFORE INSERT / UPDATE OF guard that takes a project-scoped advisory
--      transaction lock and then runs the walk.
--   5. A deferred constraint trigger that re-reads the FINAL persisted row at commit and
--      runs the same walk. It does not trust the queued NEW tuple, because a later update
--      in the same transaction leaves that tuple stale.
--
-- WHAT IS DELIBERATELY NOT CHANGED
-- =================================
--   * The original single-column foreign key `project_documents_supersedes_document_id_fkey`
--     is retained unchanged. The composite key subsumes it once validated, but dropping it
--     would add risk with no correctness benefit.
--   * The existing CHECK `project_documents_supersedes_self_check` is retained.
--   * The existing `selected_drawing_id` trigger is untouched. It fires on a different
--     column and has nothing to do with supersession.
--   * No role, grant on the table, application function, route or API is changed.
--
-- CONCURRENCY — WHY THE ADVISORY LOCK AND THE ROW LOCKS ARE BOTH HERE
-- ==================================================================
-- A per-row trigger alone cannot prevent two concurrent opposite edges: each transaction
-- sees no committed cycle in the other and both commit one. The advisory transaction lock
-- serialises every edge write in a project, and every cycle lies inside one project because
-- the composite foreign key refuses cross-project edges.
--
-- The lock serialises EXECUTION, not VISIBILITY. Under READ COMMITTED each statement takes a
-- fresh snapshot, so the walk after the lock sees the winner's committed edges. Under
-- REPEATABLE READ and SERIALIZABLE a transaction may keep an older snapshot even after
-- waiting. There, the walk's `SELECT ... FOR UPDATE` raises `40001` when a traversed row was
-- changed by a transaction that committed after that snapshot, and a predecessor that is not
-- visible at all is refused with `40001` rather than followed. That is fail-closed: the
-- transaction aborts, and no cycle commits. This file does not claim that every writer can
-- be forced to READ COMMITTED; it claims correctness at that level and fail-closed behaviour
-- above it.
--
-- OWNER BYPASS, ACKNOWLEDGED
-- ==========================
-- A table owner or superuser who disables triggers can bypass this guard, exactly as the
-- existing coexistence function documents for its own table. Application writes go through
-- the ordinary path; the owner credential is not an application credential.
-- ======================================================================================

begin;

-- Fail fast rather than queue behind a long transaction while taking ACCESS EXCLUSIVE.
set local lock_timeout = '5s';
set local statement_timeout = '60s';

-- ======================================================================================
-- 1. THE PROJECT-SCOPED KEY.
--
-- `(project_id, id)` cannot contain a duplicate: `id` is already the primary key. The key
-- exists so a foreign key can reference the PROJECT half of a document, not just its id.
-- The guard both makes reapplication safe and refuses to adopt an unrelated object that
-- happens to hold the name.
-- ======================================================================================
do $$
declare
    v_constraint oid;
    v_type       text;
    v_columns    text[];
begin
    select c.oid
      into v_constraint
      from pg_constraint c
     where c.conrelid = 'public.project_documents'::regclass
       and c.conname  = 'project_documents_project_id_id_key';

    if v_constraint is not null then
        -- An object with this name exists. It is accepted ONLY when it is a UNIQUE
        -- constraint on exactly (project_id, id), in that order. A different definition is
        -- a conflict to report, never an object to adopt.
        select c.contype::text
          into v_type
          from pg_constraint c
         where c.oid = v_constraint;

        select array_agg(a.attname::text order by k.ord)
          into v_columns
          from pg_constraint c
         cross join lateral unnest(c.conkey) with ordinality as k(attnum, ord)
          join pg_attribute a
            on a.attrelid = c.conrelid
           and a.attnum   = k.attnum
         where c.oid = v_constraint;

        if v_type <> 'u'
           or v_columns is distinct from array['project_id', 'id'] then
            raise exception
                'P4_CONSTRAINT_DEFINITION_CONFLICT: project_documents_project_id_id_key '
                'exists but is not a UNIQUE constraint on (project_id, id); '
                'found type % and columns %',
                v_type, v_columns
                using errcode = 'P0001';
        end if;
    else
        if to_regclass('public.project_documents_project_id_id_key') is not null then
            raise exception
                'P4_OBJECT_NAME_CONFLICT: an index named project_documents_project_id_id_key '
                'already exists without the constraint'
                using errcode = 'P0001';
        end if;

        alter table public.project_documents
            add constraint project_documents_project_id_id_key
            unique (project_id, id);
    end if;
end;
$$;

-- ======================================================================================
-- 2. THE SAME-PROJECT FOREIGN KEY.
--
-- MATCH SIMPLE: when `supersedes_document_id` is null the pair is not checked, so a
-- document with no predecessor remains valid. When it is present, both `project_id` and
-- `id` must match the referenced row, which is what refuses a cross-project edge.
--
-- NOT VALID means existing rows are not scanned when the constraint is created; new and
-- updated rows ARE enforced immediately by the referential triggers created with it. The
-- explicit VALIDATE below then checks the historical rows, which the preflight found clean.
-- ======================================================================================
do $$
declare
    v_constraint  oid;
    v_type        text;
    v_columns     text[];
    v_ref_columns text[];
    v_ref_table   oid;
    v_on_delete   text;
    v_on_update   text;
    v_match       text;
    v_validated   boolean;
begin
    select c.oid
      into v_constraint
      from pg_constraint c
     where c.conrelid = 'public.project_documents'::regclass
       and c.conname  = 'project_documents_supersedes_same_project_fkey';

    if v_constraint is null then
        alter table public.project_documents
            add constraint project_documents_supersedes_same_project_fkey
            foreign key (project_id, supersedes_document_id)
            references public.project_documents (project_id, id)
            on delete restrict
            not valid;
    else
        -- An object with this name exists. It is accepted ONLY when every part of its
        -- definition is the one this design relies on. In particular:
        --   * MATCH SIMPLE is required: MATCH FULL would reject every document whose
        --     predecessor is NULL, because project_id is NOT NULL;
        --   * ON UPDATE NO ACTION is required: a cascading update could move a referencing
        --     row into another project;
        --   * ON DELETE RESTRICT matches the existing single-column key.
        select c.contype::text,
               c.confrelid,
               c.confdeltype::text,
               c.confupdtype::text,
               c.confmatchtype::text,
               c.convalidated
          into v_type, v_ref_table, v_on_delete, v_on_update, v_match, v_validated
          from pg_constraint c
         where c.oid = v_constraint;

        select array_agg(a.attname::text order by k.ord)
          into v_columns
          from pg_constraint c
         cross join lateral unnest(c.conkey) with ordinality as k(attnum, ord)
          join pg_attribute a
            on a.attrelid = c.conrelid
           and a.attnum   = k.attnum
         where c.oid = v_constraint;

        select array_agg(a.attname::text order by k.ord)
          into v_ref_columns
          from pg_constraint c
         cross join lateral unnest(c.confkey) with ordinality as k(attnum, ord)
          join pg_attribute a
            on a.attrelid = c.confrelid
           and a.attnum   = k.attnum
         where c.oid = v_constraint;

        if v_type <> 'f'
           or v_ref_table <> 'public.project_documents'::regclass::oid
           or v_columns is distinct from array['project_id', 'supersedes_document_id']
           or v_ref_columns is distinct from array['project_id', 'id']
           or v_on_delete <> 'r'
           or v_on_update <> 'a'
           or v_match <> 's' then
            raise exception
                'P4_CONSTRAINT_DEFINITION_CONFLICT: '
                'project_documents_supersedes_same_project_fkey has an unexpected '
                'definition (type %, columns %, referenced columns %, on delete %, '
                'on update %, match %)',
                v_type, v_columns, v_ref_columns, v_on_delete, v_on_update, v_match
                using errcode = 'P0001';
        end if;

        -- The constraint is correct. If a previous application left it NOT VALID, the
        -- validation is completed here, in this transaction, so a partially enforced
        -- constraint is never silently accepted. Invalid rows make this fail and the
        -- migration roll back, which is the intended outcome.
        if not v_validated then
            alter table public.project_documents
                validate constraint project_documents_supersedes_same_project_fkey;
        end if;
    end if;
end;
$$;

-- ======================================================================================
-- 3. THE SHARED CYCLE WALK.
--
-- Walks UPWARD from the proposed predecessor, one same-project row at a time. A revisit of
-- any node already seen — including the document being written — is a cycle.
--
-- VOLATILE is required, not incidental: under READ COMMITTED each SQL statement inside a
-- volatile function takes a fresh snapshot, which is what lets the walk see the edges
-- committed by the transaction that held the advisory lock before us. Marking this function
-- STABLE or IMMUTABLE would share the calling statement's snapshot and could miss that
-- commit.
--
-- `SELECT ... FOR UPDATE` is also required: it makes a traversed row that changed after a
-- REPEATABLE READ or SERIALIZABLE snapshot raise 40001 instead of being read stale.
--
-- A predecessor that is NOT VISIBLE is handled by isolation:
--   * READ COMMITTED — the snapshot is fresh, so the row genuinely does not exist in this
--     project. The composite foreign key refuses the write; the walk stops.
--   * REPEATABLE READ / SERIALIZABLE — the row may have been committed after our snapshot
--     and be invisible. Acyclicity cannot be proved, so the walk raises 40001. The write is
--     refused and the transaction is retryable.
--
-- The bound is 200 links, the same bound the clarification lineage walk uses.
-- ======================================================================================
create or replace function public.project_documents_supersession_assert_acyclic(
    p_document_id  uuid,
    p_project_id   uuid,
    p_predecessor  uuid
) returns void
language plpgsql
volatile
set search_path = pg_catalog, pg_temp
as $$
declare
    v_cursor   uuid := p_predecessor;
    v_current  uuid;
    v_seen     uuid[] := array[p_document_id];
    v_depth    integer := 0;
begin
    if p_predecessor is null then
        return;
    end if;

    loop
        -- A revisit of any node in this walk is a cycle, as is an encounter with a
        -- pre-existing broken chain.
        if v_cursor = any (v_seen) then
            raise exception
                'DOCUMENT_SUPERSESSION_CYCLE_REFUSED: document % would enter a supersession cycle (%)',
                p_document_id, v_seen || v_cursor
                using errcode = '23514';
        end if;

        v_seen  := v_seen || v_cursor;
        v_depth := v_depth + 1;

        if v_depth > 200 then
            raise exception
                'DOCUMENT_SUPERSESSION_DEPTH_REFUSED: supersession chain from document % exceeds 200 links',
                p_document_id
                using errcode = '23514';
        end if;

        v_current := v_cursor;

        -- Row-locking read. Under READ COMMITTED this waits for a concurrent updater and
        -- then reads the committed version; under higher isolation it raises 40001 if the
        -- row changed after our snapshot.
        select d.supersedes_document_id
          into v_cursor
          from public.project_documents d
         where d.id = v_current
           and d.project_id = p_project_id
           for update;

        if not found then
            if current_setting('transaction_isolation') = 'read committed' then
                -- Fresh snapshot: the predecessor does not exist in this project. The
                -- composite foreign key refuses the write; stop rather than guess.
                exit;
            else
                -- Higher isolation: visibility cannot be established. Fail closed.
                raise exception
                    'DOCUMENT_SUPERSESSION_UNVERIFIABLE: predecessor % is not visible in this snapshot',
                    v_current
                    using errcode = '40001';
            end if;
        end if;

        exit when v_cursor is null;
    end loop;
end;
$$;

-- ======================================================================================
-- 4. THE IMMEDIATE GUARD.
--
-- Runs BEFORE the row is written. It refuses self-supersession with its own message, takes
-- the project-scoped advisory transaction lock, and only THEN runs the graph walk. The lock
-- is taken before the first graph query; that ordering is the serialisation guarantee.
--
-- A null predecessor returns immediately without taking the lock: it creates no edge. If a
-- later statement in the same transaction sets a non-null edge, that statement takes the
-- lock itself.
-- ======================================================================================
create or replace function public.project_documents_supersession_guard()
returns trigger
language plpgsql
volatile
set search_path = pg_catalog, pg_temp
as $$
begin
    if new.supersedes_document_id is null then
        return new;
    end if;

    if new.supersedes_document_id = new.id then
        raise exception
            'DOCUMENT_SUPERSESSION_SELF_REFUSED: document % cannot supersede itself',
            new.id
            using errcode = '23514';
    end if;

    perform pg_advisory_xact_lock(hashtextextended(new.project_id::text, 0));

    perform public.project_documents_supersession_assert_acyclic(
        new.id, new.project_id, new.supersedes_document_id);

    return new;
end;
$$;

drop trigger if exists project_documents_supersession_guard
    on public.project_documents;

create trigger project_documents_supersession_guard
    before insert or update of supersedes_document_id
    on public.project_documents
    for each row
    execute function public.project_documents_supersession_guard();

-- ======================================================================================
-- 5. THE DEFERRED FINAL-STATE CHECK.
--
-- A deferred constraint trigger is queued with the NEW tuple of the statement that fired it.
-- If the same row is updated again in the same transaction, that queued tuple is STALE: it
-- describes an intermediate value, not the value that will commit. This function therefore
-- ignores the queued predecessor and re-reads the row by primary key — the id cannot change —
-- so it validates the FINAL project_id and supersedes_document_id.
--
-- The row may have been deleted later in the transaction: it is then absent, its edge is
-- gone, and there is nothing to check.
--
-- The advisory lock was taken by the BEFORE guard of the statement that set the final
-- non-null edge, and transaction-level advisory locks are held until commit. The defensive
-- re-acquisition below is re-entrant and a no-op in the normal path; it guarantees the walk
-- can never run without the lock if a future write path changes.
-- ======================================================================================
create or replace function public.project_documents_supersession_deferred_check()
returns trigger
language plpgsql
volatile
set search_path = pg_catalog, pg_temp
as $$
declare
    v_project_id uuid;
    v_supersedes uuid;
begin
    select d.project_id, d.supersedes_document_id
      into v_project_id, v_supersedes
      from public.project_documents d
     where d.id = new.id;

    if not found then
        -- Deleted later in this transaction. Deleting an edge cannot create a cycle.
        return null;
    end if;

    if v_supersedes is null then
        -- The final state has no predecessor.
        return null;
    end if;

    perform pg_advisory_xact_lock(hashtextextended(v_project_id::text, 0));

    perform public.project_documents_supersession_assert_acyclic(
        new.id, v_project_id, v_supersedes);

    return null;
end;
$$;

drop trigger if exists project_documents_supersession_deferred_check
    on public.project_documents;

create constraint trigger project_documents_supersession_deferred_check
    after insert or update of supersedes_document_id
    on public.project_documents
    deferrable initially deferred
    for each row
    execute function public.project_documents_supersession_deferred_check();

-- ======================================================================================
-- 6. VALIDATE THE COMPOSITE FOREIGN KEY.
--
-- The read-only preflight found ZERO supersession edges across 26 documents, so this scan
-- has no invalid row to find. It is still performed here: a NOT VALID constraint is only
-- fully enforced once validated, and leaving it unvalidated would be a silent half-measure.
-- If a later environment does contain invalid rows, this statement fails and the migration
-- rolls back — which is the correct outcome, not a reason to omit it.
-- ======================================================================================
do $$
begin
    if exists (
        select 1
          from pg_constraint
         where conrelid = 'public.project_documents'::regclass
           and conname  = 'project_documents_supersedes_same_project_fkey'
           and not convalidated
    ) then
        alter table public.project_documents
            validate constraint project_documents_supersedes_same_project_fkey;
    end if;
end;
$$;

-- ======================================================================================
-- 7. FUNCTION PRIVILEGES.
--
-- A freshly created function is executable by PUBLIC. These three are trigger functions;
-- the revokes are defence in depth, matching the repository's existing convention. The
-- triggers themselves fire on the ordinary write path regardless of EXECUTE grants.
-- ======================================================================================
revoke all on function public.project_documents_supersession_assert_acyclic(uuid, uuid, uuid)
    from public, anon, authenticated;
revoke all on function public.project_documents_supersession_guard()
    from public, anon, authenticated;
revoke all on function public.project_documents_supersession_deferred_check()
    from public, anon, authenticated;

commit;
