-- ======================================================================================
-- M67H6Q3 read-only target/identity/schema/row probe.
--
-- ONE read-only transaction, ending in ROLLBACK. Every statement is a SELECT or SET LOCAL;
-- no table is written, no function/RPC is invoked, no customer row content is returned
-- (only counts, OIDs, catalog definitions, one-way digests and the cluster identifier).
--
-- system_identifier is read in THIS transaction. If the role cannot execute
-- pg_control_system(), the probe fails; CAPTURE OK is never printed with a NULL identity.
-- ======================================================================================
begin transaction read only;

set local statement_timeout = '20000ms';
set local lock_timeout = '2000ms';
set local idle_in_transaction_session_timeout = '30000ms';
set local timezone = 'UTC';
set local datestyle = 'ISO, YMD';
set local intervalstyle = 'iso_8601';
set local bytea_output = 'hex';
set local extra_float_digits = 3;
set local client_encoding = 'UTF8';
set local search_path = pg_catalog, public;

with
rel as (
  select c.relname, c.oid, pg_get_userbyid(c.relowner) as owner,
         c.relrowsecurity, c.relforcerowsecurity,
         (select count(*) from pg_policy p where p.polrelid = c.oid) as policy_count,
         coalesce(c.relacl::text, '') as acl
    from pg_class c join pg_namespace n on n.oid = c.relnamespace
   where n.nspname = 'public'
     and c.relname in ('connection_review_instances','connection_review_snapshots',
                       'connection_review_items','connection_review_item_citations',
                       'welded_review_evidence')
),
cols as (
  select c.relname as table_name, a.attnum, a.attname,
         format_type(a.atttypid, a.atttypmod) as data_type,
         a.attnotnull,
         pg_get_expr(d.adbin, d.adrelid) as default_expr,
         a.attidentity::text as identity, a.attgenerated::text as generated
    from pg_attribute a
    join pg_class c on c.oid = a.attrelid
    join pg_namespace n on n.oid = c.relnamespace
    left join pg_attrdef d on d.adrelid = a.attrelid and d.adnum = a.attnum
   where n.nspname = 'public'
     and c.relname in ('connection_review_instances','connection_review_snapshots',
                       'connection_review_items','connection_review_item_citations',
                       'welded_review_evidence')
     and a.attnum > 0 and not a.attisdropped
),
tblsig as (
  -- Signature of the physical row shape row_to_json() serialises. It is NOT a content
  -- fingerprint: verify uses it to say row text is not comparable across schema versions.
  select table_name,
         md5(string_agg(attname || ':' || data_type, ',' order by attnum)) as schema_signature
    from cols
   group by table_name
),
cons as (
  select c.relname as table_name, con.conname, con.contype::text as type,
         con.convalidated, pg_get_constraintdef(con.oid) as definition
    from pg_constraint con
    join pg_class c on c.oid = con.conrelid
    join pg_namespace n on n.oid = c.relnamespace
   where n.nspname = 'public'
     and c.relname in ('connection_review_instances','connection_review_snapshots',
                       'connection_review_items','connection_review_item_citations',
                       'welded_review_evidence')
),
idx as (
  select c.relname as table_name, ic.relname as index_name,
         i.indisunique, i.indisprimary, i.indisvalid,
         pg_get_indexdef(i.indexrelid) as definition
    from pg_index i
    join pg_class c on c.oid = i.indrelid
    join pg_class ic on ic.oid = i.indexrelid
    join pg_namespace n on n.oid = c.relnamespace
   where n.nspname = 'public'
     and c.relname in ('connection_review_instances','connection_review_snapshots',
                       'connection_review_items','connection_review_item_citations',
                       'welded_review_evidence')
),
trg as (
  select c.relname as table_name, t.tgname, t.tgenabled::text as enabled,
         t.tgtype::int as type, t.tgfoid::regprocedure::text as function
    from pg_trigger t
    join pg_class c on c.oid = t.tgrelid
    join pg_namespace n on n.oid = c.relnamespace
   where n.nspname = 'public' and not t.tgisinternal
     and c.relname in ('connection_review_instances','connection_review_snapshots',
                       'connection_review_items','connection_review_item_citations',
                       'welded_review_evidence')
),
fn as (
  select p.proname, p.oid, p.oid::regprocedure::text as signature,
         pg_get_userbyid(p.proowner) as owner,
         p.prosecdef, p.provolatile::text as volatility, p.proconfig,
         p.procost::text as procost,
         coalesce(p.proacl::text, '') as acl,
         md5(p.prosrc) as body_md5, length(p.prosrc) as body_length,
         count(*) over (partition by p.proname) as overloads
    from pg_proc p
    join pg_namespace n on n.oid = p.pronamespace
   where n.nspname = 'public'
     and p.proname in ('record_connection_review_snapshot','record_connection_review_citations',
                       'record_connection_review_snapshot_with_welded_evidence',
                       'read_welded_review_evidence','connection_review_append_only',
                       'connection_review_citation_append_only',
                       'connection_review_citation_ownership')
),
tpriv as (
  select r.rolname as role, t.relname as table_name, p.priv,
         has_table_privilege(r.rolname, t.oid, p.priv) as allowed
    from (values ('service_role'::name), ('anon'), ('authenticated'), ('postgres')) r(rolname)
    cross join (select c.oid, c.relname from pg_class c join pg_namespace n on n.oid = c.relnamespace
                 where n.nspname = 'public'
                   and c.relname in ('connection_review_instances','connection_review_snapshots',
                                     'connection_review_items','connection_review_item_citations',
                                     'welded_review_evidence')) t
    cross join (values ('SELECT'), ('INSERT'), ('UPDATE'), ('DELETE'), ('TRUNCATE')) p(priv)
),
fpriv as (
  select r.rolname as role, p.oid::regprocedure::text as function,
         has_function_privilege(r.rolname, p.oid, 'EXECUTE') as allowed
    from (values ('service_role'::name), ('anon'), ('authenticated'), ('postgres')) r(rolname)
    cross join (select p.oid from pg_proc p join pg_namespace n on n.oid = p.pronamespace
                 where n.nspname = 'public'
                   and p.proname in ('record_connection_review_snapshot',
                                     'record_connection_review_citations',
                                     'record_connection_review_snapshot_with_welded_evidence',
                                     'read_welded_review_evidence')) p
),
rowfp as (
  -- The second sort key makes the aggregate total even after M67H1 replaces the
  -- project-scoped keys: ties cannot reorder the digest.
  select 'connection_review_instances'::text as table_name, count(*) as n,
         md5(coalesce(string_agg(md5(row_to_json(t)::text), ''
           order by (t.id::text) collate "C",
                    md5(row_to_json(t)::text) collate "C"), '')) as digest
    from public.connection_review_instances t
  union all
  select 'connection_review_snapshots', count(*),
         md5(coalesce(string_agg(md5(row_to_json(t)::text), ''
           order by (t.project_id::text || ':' || t.review_revision::text) collate "C",
                    md5(row_to_json(t)::text) collate "C"), ''))
    from public.connection_review_snapshots t
  union all
  select 'connection_review_items', count(*),
         md5(coalesce(string_agg(md5(row_to_json(t)::text), ''
           order by (t.project_id::text || ':' || t.review_revision::text || ':' ||
                     t.review_package_id) collate "C",
                    md5(row_to_json(t)::text) collate "C"), ''))
    from public.connection_review_items t
  union all
  select 'connection_review_item_citations', count(*),
         md5(coalesce(string_agg(md5(row_to_json(t)::text), ''
           order by (t.project_id::text || ':' || t.review_revision::text || ':' ||
                     t.review_package_id || ':' || t.field_name || ':' || t.ordinal::text) collate "C",
                    md5(row_to_json(t)::text) collate "C"), ''))
    from public.connection_review_item_citations t
  union all
  select 'welded_review_evidence', count(*),
         md5(coalesce(string_agg(md5(row_to_json(t)::text), ''
           order by (t.project_id::text || ':' || t.review_revision::text || ':' ||
                     t.review_package_id) collate "C",
                    md5(row_to_json(t)::text) collate "C"), ''))
    from public.welded_review_evidence t
),
sess as (
  select count(*) filter (where backend_type = 'client backend') as client_backends,
         count(*) filter (where state = 'idle in transaction') as idle_in_transaction,
         count(*) filter (where xact_start is not null) as open_transactions,
         count(*) filter (where query ilike '%connection_review%'
                              or query ilike '%welded_review_evidence%') as review_queries
    from pg_stat_activity
   where datname = current_database() and pid <> pg_backend_pid()
),
locks as (
  select count(*) as review_table_locks,
         count(*) filter (where not granted) as waiting_on_review_tables
    from pg_locks l
    join pg_class c on c.oid = l.relation
    join pg_namespace n on n.oid = c.relnamespace
   where n.nspname = 'public'
     and c.relname in ('connection_review_instances','connection_review_snapshots',
                       'connection_review_items','connection_review_item_citations',
                       'welded_review_evidence')
     and l.pid is distinct from pg_backend_pid()
)
select jsonb_pretty(jsonb_build_object(
  'kit', 'M67H6Q3',
  'captured_at_utc', now(),
  'database', jsonb_build_object(
      'name', current_database(),
      'user', current_user,
      'session_user', session_user,
      'server_version_num', current_setting('server_version_num'),
      'server_encoding', current_setting('server_encoding'),
      'datcollate', (select datcollate from pg_database where datname = current_database()),
      'datctype', (select datctype from pg_database where datname = current_database()),
      'in_recovery', pg_is_in_recovery(),
      'transaction_read_only', current_setting('transaction_read_only'),
      'default_transaction_read_only', current_setting('default_transaction_read_only'),
      'role', current_setting('role'),
      'application_name', current_setting('application_name')
  ),
  'database_oid', (select oid from pg_database where datname = current_database()),
  'serialization', jsonb_build_object(
      'timezone', current_setting('timezone'),
      'datestyle', current_setting('datestyle'),
      'intervalstyle', current_setting('intervalstyle'),
      'bytea_output', current_setting('bytea_output'),
      'extra_float_digits', current_setting('extra_float_digits'),
      'client_encoding', current_setting('client_encoding')
  ),
  'ssl', coalesce(
      (select jsonb_build_object('in_use', ssl, 'version', version,
                                 'cipher', cipher, 'bits', bits)
         from pg_stat_ssl where pid = pg_backend_pid()),
      '{"in_use":false,"version":null,"cipher":null,"bits":null}'::jsonb),
  'relations', (select jsonb_agg(to_jsonb(rel) order by relname) from rel),
  'columns', (select jsonb_agg(to_jsonb(cols) order by table_name, attnum) from cols),
  'constraints', (select jsonb_agg(to_jsonb(cons) order by table_name, conname) from cons),
  'indexes', (select jsonb_agg(to_jsonb(idx) order by table_name, index_name) from idx),
  'triggers', (select jsonb_agg(to_jsonb(trg) order by table_name, tgname) from trg),
  'functions', (select jsonb_agg(to_jsonb(fn) order by proname, signature) from fn),
  'table_privileges', (select jsonb_agg(to_jsonb(tpriv) order by role, table_name, priv) from tpriv),
  'function_privileges', (select jsonb_agg(to_jsonb(fpriv) order by role, function) from fpriv),
  'row_schema', (select jsonb_object_agg(table_name, schema_signature order by table_name) from tblsig),
  'rows', (select jsonb_agg(to_jsonb(rowfp) order by table_name) from rowfp),
  'sessions', (select to_jsonb(sess) from sess),
  'locks', (select to_jsonb(locks) from locks),
  'prepared_xacts', (select count(*) from pg_prepared_xacts),
  'replication_slots', (select count(*) from pg_replication_slots),
  'system_identifier', (select system_identifier::text from pg_catalog.pg_control_system()),
  'system_identifier_status', 'captured_in_probe'
));

rollback;
