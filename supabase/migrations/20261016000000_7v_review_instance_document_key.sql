-- ======================================================================================
-- STAGE 7V — ONE REVIEW INSTANCE PER (PROJECT, DOCUMENT). THE EXPAND STEP.
--
-- ####################################################################################
-- # AUTHORED, NOT APPLIED. No statement in this file has been executed against any   #
-- # database, live or otherwise. Applying it is a separate, credentialed operator     #
-- # decision, and it is safe on its own.                                              #
-- ####################################################################################
--
-- WHAT THIS FILE IS
--
-- ONE partial unique index on the review-instance registry, and nothing else. No table, no
-- column, no row, no primary key, no foreign key, no trigger, no function, no privilege and
-- no policy is touched. It is the EXPAND half of the identity
-- `(project_id, selected_document_id)`; the CONTRACT half — the instance column made NOT
-- NULL and the review keys qualified by instance — is a LATER step and is not in this file.
--
-- WHY AN INDEX IS THE WHOLE OF IT
--
-- The registry already exists, the review tables already carry a nullable instance column,
-- and both writer functions already accept an instance. What is missing is the one fact the
-- DATABASE must state rather than the application infer: that a project holds AT MOST ONE
-- instance for any one of its documents.
--
-- Without it, "reopening a document is idempotent" is a read-then-write race that two
-- concurrent opens of one document win together, and the project ends up with two chains for
-- one document — two revision-0 baselines, two evidence pictures, and nothing recorded that
-- says which of them a later revision belongs to. WITH it, the second insert is refused by
-- the database, the loser reads the winner's row back, and both callers are answered with the
-- same instance. That is the difference the index makes, and it is the only difference.
--
-- WHY IT IS PARTIAL, AND WHY THAT IS NOT A LOOPHOLE
--
-- `where selected_document_id is not null` states the key only where a document is named.
-- Every historical instance names NO document — the registry's first file left that column
-- NULL for all of them deliberately, because those chains were recorded before a document was
-- part of the identity — and a plain unique key over `(project_id, selected_document_id)`
-- would permit exactly one such row per project. It would therefore REFUSE the second
-- historical chain of a project, and, worse, it would make "a project may hold one instance
-- whose picture is unstated" true by accident rather than by design.
--
-- Rows whose picture is unstated are neither keyed nor constrained here. The application
-- refuses to resolve them (it will not assign a document to such a chain and will not start a
-- second chain beside one), and a later step states what becomes of them. This file makes no
-- claim about them either way.
--
-- WHAT IT DOES NOT DO
--
-- It creates no instance, backfills no row, assigns no document to any existing chain, and
-- alters no default privilege: the registry's first file already enabled row level security
-- on it and granted the server role SELECT and INSERT, which is everything the application
-- path needs. Nothing here changes what the deployed application can observe, because no
-- deployed code writes to this table yet — the index is a guard for the step that will.
-- ======================================================================================

begin;

-- --------------------------------------------------------------------------------------
-- 1. The key. `create unique index if not exists` rather than a table constraint: the
--    constraint would have to be added by `alter table`, and this file deliberately does not
--    alter the table at all. The index states the same fact.
--
--    A plain `create index`, not `create index concurrently`: this file is one transaction,
--    and concurrently would neither be allowed inside it nor needed — the registry holds a
--    handful of rows and nothing writes to it in production.
--
--    The name is the one the store's own refusal text cites, so a 23505 from this index is
--    recognisable as this index from the message alone.
-- --------------------------------------------------------------------------------------
create unique index if not exists connection_review_instances_project_document_key
    on public.connection_review_instances (project_id, selected_document_id)
    where selected_document_id is not null;

-- --------------------------------------------------------------------------------------
-- 2. The guard the whole file is for: the index really is present and really is unique and
--    partial. A migration that silently created nothing — because a same-named object
--    already existed with different properties — would leave the idempotency claim resting on
--    an object that does not state it, so this refuses to commit unless the properties hold.
-- --------------------------------------------------------------------------------------
do $$
declare
    v_indisunique boolean;
    v_indpred     text;
    v_columns     integer;
begin
    select i.indisunique,
           pg_get_expr(i.indpred, i.indrelid),
           i.indnkeyatts
      into v_indisunique, v_indpred, v_columns
      from pg_index i
      join pg_class c on c.oid = i.indexrelid
      join pg_namespace n on n.oid = c.relnamespace
     where n.nspname = 'public'
       and c.relname = 'connection_review_instances_project_document_key';

    if v_indisunique is null then
        raise exception
            'REVIEW_INSTANCE_REFUSED_DOCUMENT_KEY_ABSENT: the per-document key on the '
            'review-instance registry is not present after this migration created it, so a '
            'project could hold two review instances for one document and nothing was '
            'constrained; this file does not commit in that state'
            using errcode = 'P0001';
    end if;
    if not v_indisunique then
        raise exception
            'REVIEW_INSTANCE_REFUSED_DOCUMENT_KEY_NOT_UNIQUE: the per-document key exists but '
            'is not unique, so it constrains nothing'
            using errcode = 'P0001';
    end if;
    if v_indpred is null or v_indpred not like '%selected_document_id IS NOT NULL%' then
        raise exception
            'REVIEW_INSTANCE_REFUSED_DOCUMENT_KEY_NOT_PARTIAL: the per-document key is not '
            'restricted to rows that name a document (its predicate is %), which would also '
            'constrain the historical instances whose picture is unstated; this file does not '
            'commit in that state', coalesce(v_indpred, 'absent')
            using errcode = 'P0001';
    end if;
    if v_columns <> 2 then
        raise exception
            'REVIEW_INSTANCE_REFUSED_DOCUMENT_KEY_SHAPE: the per-document key covers % '
            'column(s) rather than the two the identity is stated by', v_columns
            using errcode = 'P0001';
    end if;
end;
$$;

commit;

-- The REST surface caches the schema; without this it keeps describing the database as it
-- was. The step the persistence, claims, document-identity and plate-hole files record for
-- the same reason.
notify pgrst, 'reload schema';
