-- ======================================================================================
-- M67H6Q3 harmless connection-channel test. READ ONLY; no M67H, no table writes.
-- One session, one read-only transaction. Proves backend continuity, read-only defaults,
-- target database/role, recovery state and TLS on the backend.
-- ======================================================================================
begin transaction read only;

set local statement_timeout = '10000ms';
set local lock_timeout = '2000ms';
set local idle_in_transaction_session_timeout = '15000ms';
set local client_encoding = 'UTF8';
set local search_path = pg_catalog, public;

select 'pid1=' || pg_backend_pid() as line;
select 'pid2=' || pg_backend_pid() as line;
select 'txid=' || coalesce(txid_current_if_assigned()::text, 'none') as line;
select 'ro=' || current_setting('transaction_read_only') as line;
select 'defro=' || current_setting('default_transaction_read_only') as line;
select 'role=' || current_setting('role') as line;
select 'db=' || current_database() as line;
select 'usr=' || current_user as line;
select 'susr=' || session_user as line;
select 'app=' || current_setting('application_name') as line;
select 'recovery=' || pg_is_in_recovery()::text as line;
select 'ssl=' || coalesce(
         (select ssl::text from pg_stat_ssl where pid = pg_backend_pid()),
         'unknown') as line;
select 'sslversion=' || coalesce(
         (select version from pg_stat_ssl where pid = pg_backend_pid()),
         'unknown') as line;
select 'sslcipher=' || coalesce(
         (select cipher from pg_stat_ssl where pid = pg_backend_pid()),
         'unknown') as line;

rollback;
