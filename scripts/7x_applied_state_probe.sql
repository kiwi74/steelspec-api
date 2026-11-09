-- ======================================================================================
-- STAGE 7X — THE APPLIED-STATE PROBE. READ ONLY. SIX STATEMENTS, ALL `select`.
--
-- WHY THIS FILE EXISTS
--
-- Whether the instance-EXPAND step and the atomic-first-instance writer are applied to the
-- live database cannot be settled from this repository. Its own files contradict each other:
--
--   * `20261007020000_k1c1_review_instance_expand.sql` says "NOT APPLIED";
--   * `20261007030000_k1c1a_legacy_instance_compatibility.sql` says "K1C-1 IS APPLIED";
--   * `20261008000000_k2_atomic_first_review_instance.sql` says "NOT APPLIED";
--   * that same retirement notice says K2 "is APPLIED and verified live".
--
-- No filename, header, migration list or test in the repository is evidence about a database,
-- so none of them may be read as one. These six statements are the evidence. They were
-- written by Stage 7W, are reproduced here unchanged for an operator to run, and ARE NOT RUN
-- by any test, any import or any start-up path in this repository.
--
-- HOW TO RUN IT
--
--   supabase db query --linked -f /abs/path/to/scripts/7x_applied_state_probe.sql
--
-- An ABSOLUTE path is required: the CLI resolves its workdir by walking up from the current
-- directory, so a relative path silently resolves somewhere else.
--
-- `supabase link` must have been performed for `--linked` to mean anything; this repository
-- is NOT linked (`supabase/.temp` is absent), and linking is an access change rather than
-- something a verification step may do for itself.
--
-- EVERY STATEMENT IS `select`. There is no insert, update, delete, DDL, function call that
-- writes, or migration command anywhere in this file. Nothing here changes a row, a schema,
-- a privilege or a policy, and running it twice returns the same answers.
-- ======================================================================================

-- --------------------------------------------------------------------------------------
-- 1. THE EXPAND STEP — does the three review tables carry the instance column, and is it
--    still NULLABLE?
--
--    EXPECTED IF APPLIED (Stage K1C-1):
--        connection_review_item_citations | YES | uuid
--        connection_review_items          | YES | uuid
--        connection_review_snapshots      | YES | uuid
--      Three rows, `is_nullable = YES` for all three — the expand step adds the column
--      WITHOUT making it NOT NULL; the NOT NULL belongs to the contract step, which is not
--      applied and must not be while old callers exist.
--
--    EXPECTED IF NOT APPLIED: zero rows.
--
--    ANY OTHER SHAPE IS A DIFFERENT STATE and not one either milestone describes — for
--    example `is_nullable = NO`, which would be the CONTRACT step, or two rows rather than
--    three, which would be a partial apply.
-- --------------------------------------------------------------------------------------
select table_name, is_nullable, data_type
  from information_schema.columns
 where table_schema = 'public'
   and column_name = 'review_instance_id'
 order by table_name;

-- --------------------------------------------------------------------------------------
-- 2 & 3. THE SNAPSHOT WRITER — its signature, and whether its BODY is the atomic-first-
--        instance one.
--
--    EXPECTED IF K1C-1 IS APPLIED (and K2 is not), signature:
--        record_connection_review_snapshot | p_project_id uuid, p_review_revision integer,
--        p_evidence_identity text, p_evidence_run_ids text, p_project_status text,
--        p_items text, p_review_instance_id uuid DEFAULT NULL
--      ONE row. Seven arguments, the last of them defaulted — which is what keeps a caller
--      that names no instance resolving to this function rather than to an overload.
--
--    EXPECTED IF IN ADDITION K2 IS APPLIED: the same signature, and the third statement
--    returns `creator = true`. K2's body is K1C-1's with one branch changed: it CREATES the
--    project's first review instance inside the writer, and refuses a chain that has
--    revisions and no instance with `SNAPSHOT_REFUSED_CHAIN_WITHOUT_INSTANCE`.
--
--    EXPECTED IF NEITHER IS APPLIED: six arguments and no `p_review_instance_id`, and
--    `creator = false`. On that deployment a call that NAMES an instance does not resolve at
--    all, so the instance-aware write paths must not be used.
--
--    EXPECTED IF OVERLOADED — TWO OR MORE ROWS for statement 2 — the REST surface cannot
--    choose between candidates for one name, and every write is broken regardless of which
--    body is live. This is the one shape that is unambiguously wrong.
-- --------------------------------------------------------------------------------------
select p.proname, pg_get_function_arguments(p.oid) as arguments
  from pg_proc p
  join pg_namespace n on n.oid = p.pronamespace
 where n.nspname = 'public'
   and p.proname = 'record_connection_review_snapshot';

select pg_get_functiondef(p.oid) like '%connection_review_instances%'
   and pg_get_functiondef(p.oid) like '%SNAPSHOT_REFUSED_CHAIN_WITHOUT_INSTANCE%'
       as creates_the_first_instance,
       pg_get_functiondef(p.oid) like '%is not distinct from v_instance%'
       as null_safe_legacy_chain,
       p.proname
  from pg_proc p
  join pg_namespace n on n.oid = p.pronamespace
 where n.nspname = 'public'
   and p.proname = 'record_connection_review_snapshot';

--    HOW TO READ THE TWO FLAGS TOGETHER:
--      creates_the_first_instance = true            K2's body is live.
--      creates_the_first_instance = false AND
--        null_safe_legacy_chain   = true            K1C-1A's body is live, which K1C-1A's own
--                                                   notice says must never happen; it would
--                                                   mean NULL-instance revisions can be
--                                                   recorded again.
--      both false                                   K1C-1's body is live: instance-scoped,
--                                                   but a brand-new project cannot open its
--                                                   review at all, because nothing creates
--                                                   a first instance.

-- --------------------------------------------------------------------------------------
-- 4. THE CITATION WRITER — the other function the expand step replaced.
--
--    EXPECTED IF K1C-1 IS APPLIED:
--        record_connection_review_citations | p_project_id uuid, p_review_revision integer,
--        p_review_package_id text, p_citations text, p_review_instance_id uuid DEFAULT NULL
--      ONE row. This function has NO production caller (J66 built it and left it
--      unreachable), so its shape matters only for the compatibility claim, not for a route.
-- --------------------------------------------------------------------------------------
select p.proname, pg_get_function_arguments(p.oid) as arguments
  from pg_proc p
  join pg_namespace n on n.oid = p.pronamespace
 where n.nspname = 'public'
   and p.proname = 'record_connection_review_citations';

-- --------------------------------------------------------------------------------------
-- 5. THE CLAIM FUNCTIONS — whether Stage 7W's instance-scoped versions are in force.
--
--    EXPECTED BEFORE 7W IS APPLIED:
--        acquire_project_review_claim | p_project_id uuid, p_holder text,
--                                        p_lease_seconds integer
--        release_project_review_claim | p_project_id uuid, p_claim_token uuid
--      TWO rows, neither naming an instance.
--
--    EXPECTED AFTER 7W IS APPLIED: the same two names, each with one further argument,
--      `p_review_instance_id uuid DEFAULT NULL`.
--
--    EXPECTED IF OVERLOADED — FOUR rows — both generations are present and the REST surface
--    cannot choose. The 7W file drops the old signatures before creating the new ones
--    precisely so this cannot happen.
-- --------------------------------------------------------------------------------------
select p.proname, pg_get_function_arguments(p.oid) as arguments
  from pg_proc p
  join pg_namespace n on n.oid = p.pronamespace
 where n.nspname = 'public'
   and p.proname like '%project_review_claim%'
 order by p.proname;

-- --------------------------------------------------------------------------------------
-- 6. THE CLAIM TABLE'S KEY — one claim per project, or one per project AND picture.
--
--    EXPECTED BEFORE 7W: project_id, holder, claim_token, acquired_at, lease_expires_at —
--      five rows, none named `review_instance_id`.
--
--    EXPECTED AFTER 7W: those five plus `review_instance_id` (`attnotnull = true`), and the
--      primary key covering project_id AND review_instance_id. Confirm the key itself with:
--
--        select a.attname
--          from pg_index i
--          join pg_class c on c.oid = i.indrelid
--          join unnest(i.indkey) with ordinality as k(attnum, ord) on true
--          join pg_attribute a on a.attrelid = c.oid and a.attnum = k.attnum
--         where c.relname = 'project_review_claims' and i.indisprimary
--         order by k.ord;
--
--      Two rows: `project_id`, `review_instance_id`. One row means the key did not move and
--      two documents of one project still contend for one claim.
-- --------------------------------------------------------------------------------------
select a.attname, a.attnotnull, format_type(a.atttypid, a.atttypmod) as type
  from pg_attribute a
  join pg_class c on c.oid = a.attrelid
  join pg_namespace n on n.oid = c.relnamespace
 where n.nspname = 'public'
   and c.relname = 'project_review_claims'
   and a.attnum > 0
   and not a.attisdropped
 order by a.attnum;

-- --------------------------------------------------------------------------------------
-- WHAT THIS PROBE DOES NOT SETTLE
--
--    * Whether the seven-per-document key of Stage 7V (`20261016000000_...`) is present. Add
--      `select indexname from pg_indexes where tablename = 'connection_review_instances';`
--      — a partial unique index on `(project_id, selected_document_id)`.
--    * Whether the six decision tables exist at all. Add
--      `select tablename from pg_tables where schemaname = 'public' and tablename like '%_decisions';`
--      Their absence reads as NO DECISIONS through the repositories (empty), and as a named
--      503 refusal through the routes — never as an error.
--    * ANY row content. This probe reads catalog metadata only: no project, no decision, no
--      review row, and no evidence is read, printed or transmitted.
-- ======================================================================================
