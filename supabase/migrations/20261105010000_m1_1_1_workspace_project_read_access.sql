-- ======================================================================================
-- Milestone M1.1.1 — WORKSPACE-WIDE PROJECT READ ACCESS.
--
-- ####################################################################################
-- # AUTHORED, NOT APPLIED. No statement in this file has been executed against any    #
-- # database. Applying it is a separate, credentialed operator decision.              #
-- ####################################################################################
--
-- APPROVED MODEL
--   Any authenticated SteelSpec workspace user may READ every project and every
--   project-scoped table. Users do not need project assignments, invitations or
--   individual ownership permissions to see project data.
--
-- WHAT THIS MIGRATION CHANGES, AND ONLY THIS
--   * The twelve owner-restricted SELECT policies on the project-scoped tables are
--     replaced by workspace-wide SELECT policies for the explicit `authenticated` role.
--   * The four owner-prefix SELECT policies on `storage.objects` (buckets `drawings`,
--     `drawing-pages`, `reports`, `uploads`) are replaced by workspace-wide SELECT
--     policies for the explicit `authenticated` role.
--
-- WHAT IT DELIBERATELY DOES NOT CHANGE
--   * Every INSERT / UPDATE / DELETE policy remains exactly as it was. Normal project
--     writes continue through backend-controlled service-role routes; direct browser
--     writes stay owner-scoped.
--   * `public.profiles` and `public.invoices` remain private to their own user.
--   * `public.steel_sections` is already `authenticated USING (true)` and is untouched.
--   * Service-role-only tables (including the M1.0.1 clarification tables, when applied)
--     stay policy-free for `anon` / `authenticated`: the backend is their only path.
--   * `fabrication-drawings` remains policy-free, private and backend-signed.
--   * Every bucket remains private (`storage.buckets.public` is not modified).
--   * No policy is granted to `anon`. The replacement policies are `TO authenticated`,
--     so anonymous access remains denied.
--   * No table, column, function, trigger or privilege is created or dropped.
--
-- POLICY NAMES
--   The drop names are the EXACT live names recorded in
--   `SteelSpec-M1.1.0-Supabase-Access-Policy-Inventory-2026-11-05.md` (section 3).
--   The replacement names are the ones proposed in that inventory (section 6) and do
--   not collide with any live policy.
--
-- RERUNNABILITY
--   The migration is wrapped in one transaction. Each replacement policy is dropped
--   with `if exists` immediately before it is created, so re-running the file after a
--   successful apply replaces the same policies rather than failing. A failure anywhere
--   rolls the whole file back; no partial policy state is left behind.
-- ======================================================================================

begin;

-- --------------------------------------------------------------------------------------
-- 1. PROJECT-SCOPED TABLE READS — any authenticated workspace user.
-- --------------------------------------------------------------------------------------

drop policy if exists "Users can view own projects" on public.projects;
drop policy if exists "Workspace members can view all projects" on public.projects;
create policy "Workspace members can view all projects"
    on public.projects for select to authenticated using (true);

drop policy if exists "Users can view own drawing sets" on public.drawing_sets;
drop policy if exists "Workspace members can view all drawing sets" on public.drawing_sets;
create policy "Workspace members can view all drawing sets"
    on public.drawing_sets for select to authenticated using (true);

drop policy if exists "Users can view own drawings" on public.drawings;
drop policy if exists "Workspace members can view all drawings" on public.drawings;
create policy "Workspace members can view all drawings"
    on public.drawings for select to authenticated using (true);

drop policy if exists "Users can view own drawing pages" on public.drawing_pages;
drop policy if exists "Workspace members can view all drawing pages" on public.drawing_pages;
create policy "Workspace members can view all drawing pages"
    on public.drawing_pages for select to authenticated using (true);

drop policy if exists "Users can view own analysis runs" on public.analysis_runs;
drop policy if exists "Workspace members can view all analysis runs" on public.analysis_runs;
create policy "Workspace members can view all analysis runs"
    on public.analysis_runs for select to authenticated using (true);

drop policy if exists "Users can view own steel members" on public.steel_members;
drop policy if exists "Workspace members can view all steel members" on public.steel_members;
create policy "Workspace members can view all steel members"
    on public.steel_members for select to authenticated using (true);

drop policy if exists "Users can view own connections" on public.connections;
drop policy if exists "Workspace members can view all connections" on public.connections;
create policy "Workspace members can view all connections"
    on public.connections for select to authenticated using (true);

drop policy if exists "Users can view own bolt groups" on public.bolt_groups;
drop policy if exists "Workspace members can view all bolt groups" on public.bolt_groups;
create policy "Workspace members can view all bolt groups"
    on public.bolt_groups for select to authenticated using (true);

drop policy if exists "Users can view own connection members" on public.connection_members;
drop policy if exists "Workspace members can view all connection members" on public.connection_members;
create policy "Workspace members can view all connection members"
    on public.connection_members for select to authenticated using (true);

drop policy if exists "Users can view own connection plates" on public.connection_plates;
drop policy if exists "Workspace members can view all connection plates" on public.connection_plates;
create policy "Workspace members can view all connection plates"
    on public.connection_plates for select to authenticated using (true);

drop policy if exists "Users can view own weld details" on public.weld_details;
drop policy if exists "Workspace members can view all weld details" on public.weld_details;
create policy "Workspace members can view all weld details"
    on public.weld_details for select to authenticated using (true);

drop policy if exists "Users can view own review items" on public.review_items;
drop policy if exists "Workspace members can view all review items" on public.review_items;
create policy "Workspace members can view all review items"
    on public.review_items for select to authenticated using (true);

-- --------------------------------------------------------------------------------------
-- 2. PROJECT STORAGE READS — any authenticated workspace user.
--
-- The four buckets stay PRIVATE. These policies grant SELECT on objects in those buckets
-- only; they do not make a bucket public, do not change its `public` flag and do not grant
-- INSERT / UPDATE / DELETE. The owner-prefix INSERT/DELETE policies are untouched.
-- `fabrication-drawings` is deliberately absent: it remains policy-free and backend-signed.
-- --------------------------------------------------------------------------------------

drop policy if exists "Users can view own drawing files" on storage.objects;
drop policy if exists "Workspace members can view all drawing files" on storage.objects;
create policy "Workspace members can view all drawing files"
    on storage.objects for select to authenticated
    using (bucket_id = 'drawings'::text);

drop policy if exists "Users can view own drawing page images" on storage.objects;
drop policy if exists "Workspace members can view all drawing page images" on storage.objects;
create policy "Workspace members can view all drawing page images"
    on storage.objects for select to authenticated
    using (bucket_id = 'drawing-pages'::text);

drop policy if exists "Users can view own reports" on storage.objects;
drop policy if exists "Workspace members can view all reports" on storage.objects;
create policy "Workspace members can view all reports"
    on storage.objects for select to authenticated
    using (bucket_id = 'reports'::text);

drop policy if exists "Users can view own uploaded files" on storage.objects;
drop policy if exists "Workspace members can view all uploaded files" on storage.objects;
create policy "Workspace members can view all uploaded files"
    on storage.objects for select to authenticated
    using (bucket_id = 'uploads'::text);

commit;
