-- Who signed off, in what roles, on which step (written by the engine BEFORE the step runs, only
-- when STEELSPEC_PROJECT_ACCESS=workspace). The person is the verified signed-in identity; the roles
-- are the workspace roles the database reported at that moment. Append-only. NOT applied live.
create table if not exists public.production_signoff_log (
  id bigint generated always as identity primary key,
  project_id uuid not null references public.projects(id) on delete cascade,
  user_id uuid not null,
  workspace_id uuid,
  roles public.workspace_role[] not null default '{}',
  is_creator boolean not null default false,
  route text not null,
  recorded_at timestamptz not null default now()
);
create index if not exists production_signoff_log_project_idx on public.production_signoff_log (project_id, recorded_at desc);

alter table public.production_signoff_log enable row level security;
-- No policy for anon or authenticated: only the engine's service role writes, and nothing here is
-- readable from the browser. (Service role bypasses RLS.)
revoke all on public.production_signoff_log from anon, authenticated;

create or replace function public.production_signoff_log_append_only() returns trigger
language plpgsql as $$ begin raise exception 'production_signoff_log is append-only'; end $$;
drop trigger if exists production_signoff_log_no_change on public.production_signoff_log;
create trigger production_signoff_log_no_change before update or delete on public.production_signoff_log
  for each row execute function public.production_signoff_log_append_only();
