-- M66G3 — negative and positive probes for the M66F insert guard.
--
-- PREREQUISITE, in this order, on a FRESH and ISOLATED database:
--   1. 01_prereq.sql (roles, LIVE-FAITHFUL prerequisite tables: drawings has drawing_set_id
--      and NO project_id; drawing_sets carries project_id)
--   2. supabase/migrations/20261009000000_j63e1_member_section_decisions.sql (unmodified)
--   3. supabase/migrations/20261023000000_m66f_member_section_decision_lifecycle.sql
--      (the corrected migration; SHA-256 08782eac6786cebdfdf8782cc0969866d138dc256b29155fe81f3f3f87cc3017)
--
-- NEVER run this against a shared, staging or production database. The whole matrix is one
-- transaction and ends in ROLLBACK: no decision row created here survives. The script fails
-- (ON_ERROR_STOP) if any probe's outcome differs from the expected allow/refuse set.
\pset pager off
\set ON_ERROR_STOP on
begin;

-- The three pre-M66F legacy rows the matrix corrects. They are version-1, member_id NULL,
-- so the migration treats them as untouched history.
insert into public.member_section_decisions
 (id, project_id, member_mark, drawing_token, decision_kind, rationale, review_revision, reviewer)
values
 ('aaaa0000-0000-4000-8000-000000000000','11111111-1111-4111-8111-111111111111','LEG','310UB40','UNRESOLVED','legacy revision 0',0,'legacy-reviewer'),
 ('aaaa0000-0000-4000-8000-000000000001','11111111-1111-4111-8111-111111111111','LEG','310UB40','UNRESOLVED','legacy revision 1',1,'legacy-reviewer'),
 ('aaaa0000-0000-4000-8000-000000000002','11111111-1111-4111-8111-111111111111','009','310UB40','UNRESOLVED','legacy revision 5',5,'legacy-reviewer');

create temp table results(test text, outcome text, sqlstate text, message text);
create function pg_temp.try_sql(name text, stmt text) returns void language plpgsql as $$
begin
  begin
    execute stmt;
    insert into results values(name,'ALLOWED',null,null);
  exception when others then
    insert into results values(name,'REFUSED',SQLSTATE,SQLERRM);
  end;
end $$;

-- 1. THE M66G1 REPRO: older legacy revision (0) must not be superseded while revision 1 governs.
select pg_temp.try_sql('legacy_older_revision_supersession_refused', $q$
  insert into public.member_section_decisions
   (project_id,member_mark,drawing_token,decision_kind,resolved_section_name,rationale,
    review_revision,reviewer,member_id,source_drawing_id,source_document_id,
    decision_sequence,supersedes_decision_id,catalogue_binding,decision_contract_version)
  values ('11111111-1111-4111-8111-111111111111','LEG','310UB40','RESOLVED_HUMAN',
          '250UC72.9','supersede older legacy revision',0,'reviewer-1',
          '44444444-4444-4444-8444-444444444448',
          '22222222-2222-4222-8222-222222222222',
          '33333333-3333-4333-8333-333333333333',2,
          'aaaa0000-0000-4000-8000-000000000000',
          '{"name":"250UC72.9"}'::jsonb,2) $q$);

-- 2. The governing legacy revision (1) may be superseded.
select pg_temp.try_sql('legacy_governing_revision_supersession_allowed', $q$
  insert into public.member_section_decisions
   (project_id,member_mark,drawing_token,decision_kind,resolved_section_name,rationale,
    review_revision,reviewer,member_id,source_drawing_id,source_document_id,
    decision_sequence,supersedes_decision_id,catalogue_binding,decision_contract_version)
  values ('11111111-1111-4111-8111-111111111111','LEG','310UB40','RESOLVED_HUMAN',
          '250UC72.9','supersede governing legacy revision',0,'reviewer-1',
          '44444444-4444-4444-8444-444444444448',
          '22222222-2222-4222-8222-222222222222',
          '33333333-3333-4333-8333-333333333333',2,
          'aaaa0000-0000-4000-8000-000000000001',
          '{"name":"250UC72.9"}'::jsonb,2) $q$);

-- 3-4. Scoped first decision and its legal correction.
select pg_temp.try_sql('scoped_member1_sequence1_allowed', $q$
  insert into public.member_section_decisions
   (project_id,member_mark,drawing_token,decision_kind,resolved_section_name,rationale,
    review_revision,reviewer,member_id,source_drawing_id,source_document_id,
    decision_sequence,catalogue_binding,decision_contract_version)
  values ('11111111-1111-4111-8111-111111111111','005','310UB40','RESOLVED_HUMAN',
          '250UC72.9','member 1 first decision',0,'reviewer-1',
          '44444444-4444-4444-8444-444444444444',
          '22222222-2222-4222-8222-222222222222',
          '33333333-3333-4333-8333-333333333333',1,
          '{"name":"250UC72.9"}'::jsonb,2) $q$);
select pg_temp.try_sql('scoped_member1_sequence2_allowed', $q$
  insert into public.member_section_decisions
   (project_id,member_mark,drawing_token,decision_kind,resolved_section_name,rationale,
    review_revision,reviewer,member_id,source_drawing_id,decision_sequence,
    supersedes_decision_id,catalogue_binding,decision_contract_version)
  select '11111111-1111-4111-8111-111111111111','005','310UB40','RESOLVED_HUMAN',
         '250UC72.9','member 1 correction',0,'reviewer-1',
         '44444444-4444-4444-8444-444444444444',
         '22222222-2222-4222-8222-222222222222',2,id,
         '{"name":"250UC72.9"}'::jsonb,2
  from public.member_section_decisions
  where member_id='44444444-4444-4444-8444-444444444444' and decision_sequence=1 $q$);

-- 5-6. Sibling mark is a different member; it cannot supersede member 1's prior.
select pg_temp.try_sql('sibling_member_sequence1_allowed', $q$
  insert into public.member_section_decisions
   (project_id,member_mark,drawing_token,decision_kind,resolved_section_name,rationale,
    review_revision,reviewer,member_id,source_drawing_id,source_document_id,
    decision_sequence,catalogue_binding,decision_contract_version)
  values ('11111111-1111-4111-8111-111111111111','005','310UB40','RESOLVED_HUMAN',
          '250UC72.9','sibling member first decision',0,'reviewer-1',
          '44444444-4444-4444-8444-444444444445',
          '22222222-2222-4222-8222-222222222223',
          '33333333-3333-4333-8333-333333333333',1,
          '{"name":"250UC72.9"}'::jsonb,2) $q$);
select pg_temp.try_sql('cross_member_supersession_refused', $q$
  insert into public.member_section_decisions
   (project_id,member_mark,drawing_token,decision_kind,resolved_section_name,rationale,
    review_revision,reviewer,member_id,source_drawing_id,decision_sequence,
    supersedes_decision_id,catalogue_binding,decision_contract_version)
  select '11111111-1111-4111-8111-111111111111','005','310UB40','RESOLVED_HUMAN',
         '250UC72.9','sibling supersedes member 1',0,'reviewer-1',
         '44444444-4444-4444-8444-444444444445',
         '22222222-2222-4222-8222-222222222223',2,id,
         '{"name":"250UC72.9"}'::jsonb,2
  from public.member_section_decisions
  where member_id='44444444-4444-4444-8444-444444444444' and decision_sequence=2 $q$);

-- 7-9. Missing, cross-project and unrelated-mark priors.
select pg_temp.try_sql('missing_prior_refused', $q$
  insert into public.member_section_decisions
   (project_id,member_mark,drawing_token,decision_kind,resolved_section_name,rationale,
    review_revision,reviewer,member_id,source_drawing_id,decision_sequence,
    supersedes_decision_id,catalogue_binding,decision_contract_version)
  values ('11111111-1111-4111-8111-111111111111','006','310UB40','RESOLVED_HUMAN',
          '250UC72.9','missing prior',0,'reviewer-1',
          '44444444-4444-4444-8444-444444444447',
          '22222222-2222-4222-8222-222222222222',2,
          'deadbeef-0000-4000-8000-000000000000',
          '{"name":"250UC72.9"}'::jsonb,2) $q$);
select pg_temp.try_sql('cross_project_prior_refused', $q$
  insert into public.member_section_decisions
   (project_id,member_mark,drawing_token,decision_kind,resolved_section_name,rationale,
    review_revision,reviewer,member_id,source_drawing_id,source_document_id,
    decision_sequence,supersedes_decision_id,catalogue_binding,decision_contract_version)
  select '11111111-1111-4111-8111-111111111112','007','310UB40','RESOLVED_HUMAN',
         '250UC72.9','other project supersedes member 1',0,'reviewer-3',
         '44444444-4444-4444-8444-444444444446',
         '22222222-2222-4222-8222-222222222224',
         '33333333-3333-4333-8333-333333333334',2,id,
         '{"name":"250UC72.9"}'::jsonb,2
  from public.member_section_decisions
  where member_id='44444444-4444-4444-8444-444444444444' and decision_sequence=2 $q$);
select pg_temp.try_sql('unrelated_mark_prior_refused', $q$
  insert into public.member_section_decisions
   (project_id,member_mark,drawing_token,decision_kind,resolved_section_name,rationale,
    review_revision,reviewer,member_id,source_drawing_id,decision_sequence,
    supersedes_decision_id,catalogue_binding,decision_contract_version)
  select '11111111-1111-4111-8111-111111111111','006','310UB40','RESOLVED_HUMAN',
         '250UC72.9','unrelated member supersedes member 1',0,'reviewer-1',
         '44444444-4444-4444-8444-444444444447',
         '22222222-2222-4222-8222-222222222222',2,id,
         '{"name":"250UC72.9"}'::jsonb,2
  from public.member_section_decisions
  where member_id='44444444-4444-4444-8444-444444444444' and decision_sequence=2 $q$);

-- 10-12. Invalid sequences and self-supersession.
select pg_temp.try_sql('invalid_sequence_zero_refused', $q$
  insert into public.member_section_decisions
   (project_id,member_mark,drawing_token,decision_kind,resolved_section_name,rationale,
    review_revision,reviewer,member_id,source_drawing_id,source_document_id,
    decision_sequence,catalogue_binding,decision_contract_version)
  values ('11111111-1111-4111-8111-111111111111','006','310UB40','RESOLVED_HUMAN',
          '250UC72.9','zero sequence',0,'reviewer-1',
          '44444444-4444-4444-8444-444444444447',
          '22222222-2222-4222-8222-222222222222',
          '33333333-3333-4333-8333-333333333333',0,
          '{"name":"250UC72.9"}'::jsonb,2) $q$);
select pg_temp.try_sql('first_sequence_three_refused', $q$
  insert into public.member_section_decisions
   (project_id,member_mark,drawing_token,decision_kind,resolved_section_name,rationale,
    review_revision,reviewer,member_id,source_drawing_id,source_document_id,
    decision_sequence,catalogue_binding,decision_contract_version)
  values ('11111111-1111-4111-8111-111111111111','006','310UB40','RESOLVED_HUMAN',
          '250UC72.9','starts at three',0,'reviewer-1',
          '44444444-4444-4444-8444-444444444447',
          '22222222-2222-4222-8222-222222222222',
          '33333333-3333-4333-8333-333333333333',3,
          '{"name":"250UC72.9"}'::jsonb,2) $q$);
select pg_temp.try_sql('self_supersession_refused', $q$
  insert into public.member_section_decisions
   (id,project_id,member_mark,drawing_token,decision_kind,resolved_section_name,rationale,
    review_revision,reviewer,member_id,source_drawing_id,decision_sequence,
    supersedes_decision_id,catalogue_binding,decision_contract_version)
  values ('bbbb0000-0000-4000-8000-000000000000','11111111-1111-4111-8111-111111111111',
          '006','310UB40','RESOLVED_HUMAN','250UC72.9','self',0,'reviewer-1',
          '44444444-4444-4444-8444-444444444447',
          '22222222-2222-4222-8222-222222222222',1,
          'bbbb0000-0000-4000-8000-000000000000',
          '{"name":"250UC72.9"}'::jsonb,2) $q$);

-- 13-20. Scope integrity on direct inserts.
select pg_temp.try_sql('scope_member_project_mismatch_refused', $q$
  insert into public.member_section_decisions
   (project_id,member_mark,drawing_token,decision_kind,resolved_section_name,rationale,
    review_revision,reviewer,member_id,source_drawing_id,source_document_id,
    decision_sequence,catalogue_binding,decision_contract_version)
  values ('11111111-1111-4111-8111-111111111111','007','310UB40','RESOLVED_HUMAN',
          '250UC72.9','member belongs to P2',0,'reviewer-1',
          '44444444-4444-4444-8444-444444444446',
          '22222222-2222-4222-8222-222222222224',
          '33333333-3333-4333-8333-333333333334',1,
          '{"name":"250UC72.9"}'::jsonb,2) $q$);
select pg_temp.try_sql('scope_drawing_project_mismatch_refused', $q$
  insert into public.member_section_decisions
   (project_id,member_mark,drawing_token,decision_kind,resolved_section_name,rationale,
    review_revision,reviewer,member_id,source_drawing_id,source_document_id,
    decision_sequence,catalogue_binding,decision_contract_version)
  values ('11111111-1111-4111-8111-111111111111','006','310UB40','RESOLVED_HUMAN',
          '250UC72.9','drawing belongs to P2',0,'reviewer-1',
          '44444444-4444-4444-8444-444444444447',
          '22222222-2222-4222-8222-222222222224',
          '33333333-3333-4333-8333-333333333333',1,
          '{"name":"250UC72.9"}'::jsonb,2) $q$);
select pg_temp.try_sql('scope_document_project_mismatch_refused', $q$
  insert into public.member_section_decisions
   (project_id,member_mark,drawing_token,decision_kind,resolved_section_name,rationale,
    review_revision,reviewer,member_id,source_drawing_id,source_document_id,
    decision_sequence,catalogue_binding,decision_contract_version)
  values ('11111111-1111-4111-8111-111111111111','006','310UB40','RESOLVED_HUMAN',
          '250UC72.9','document belongs to P2',0,'reviewer-1',
          '44444444-4444-4444-8444-444444444447',
          '22222222-2222-4222-8222-222222222222',
          '33333333-3333-4333-8333-333333333334',1,
          '{"name":"250UC72.9"}'::jsonb,2) $q$);
select pg_temp.try_sql('scope_mark_mismatch_refused', $q$
  insert into public.member_section_decisions
   (project_id,member_mark,drawing_token,decision_kind,resolved_section_name,rationale,
    review_revision,reviewer,member_id,source_drawing_id,source_document_id,
    decision_sequence,catalogue_binding,decision_contract_version)
  values ('11111111-1111-4111-8111-111111111111','WRONG-MARK','310UB40','RESOLVED_HUMAN',
          '250UC72.9','mark disagrees with member',0,'reviewer-1',
          '44444444-4444-4444-8444-444444444447',
          '22222222-2222-4222-8222-222222222222',
          '33333333-3333-4333-8333-333333333333',1,
          '{"name":"250UC72.9"}'::jsonb,2) $q$);
select pg_temp.try_sql('scope_token_mismatch_refused', $q$
  insert into public.member_section_decisions
   (project_id,member_mark,drawing_token,decision_kind,resolved_section_name,rationale,
    review_revision,reviewer,member_id,source_drawing_id,source_document_id,
    decision_sequence,catalogue_binding,decision_contract_version)
  values ('11111111-1111-4111-8111-111111111111','006','WRONG-TOKEN','RESOLVED_HUMAN',
          '250UC72.9','token disagrees with member',0,'reviewer-1',
          '44444444-4444-4444-8444-444444444447',
          '22222222-2222-4222-8222-222222222222',
          '33333333-3333-4333-8333-333333333333',1,
          '{"name":"250UC72.9"}'::jsonb,2) $q$);
select pg_temp.try_sql('scope_unknown_member_refused', $q$
  insert into public.member_section_decisions
   (project_id,member_mark,drawing_token,decision_kind,resolved_section_name,rationale,
    review_revision,reviewer,member_id,source_drawing_id,source_document_id,
    decision_sequence,catalogue_binding,decision_contract_version)
  values ('11111111-1111-4111-8111-111111111111','006','310UB40','RESOLVED_HUMAN',
          '250UC72.9','unknown member',0,'reviewer-1',
          'deadbeef-0000-4000-8000-000000000001',
          '22222222-2222-4222-8222-222222222222',
          '33333333-3333-4333-8333-333333333333',1,
          '{"name":"250UC72.9"}'::jsonb,2) $q$);
select pg_temp.try_sql('scope_unknown_drawing_refused', $q$
  insert into public.member_section_decisions
   (project_id,member_mark,drawing_token,decision_kind,resolved_section_name,rationale,
    review_revision,reviewer,member_id,source_drawing_id,source_document_id,
    decision_sequence,catalogue_binding,decision_contract_version)
  values ('11111111-1111-4111-8111-111111111111','006','310UB40','RESOLVED_HUMAN',
          '250UC72.9','unknown drawing',0,'reviewer-1',
          '44444444-4444-4444-8444-444444444447',
          'deadbeef-0000-4000-8000-000000000002',
          '33333333-3333-4333-8333-333333333333',1,
          '{"name":"250UC72.9"}'::jsonb,2) $q$);
select pg_temp.try_sql('scope_unknown_document_refused', $q$
  insert into public.member_section_decisions
   (project_id,member_mark,drawing_token,decision_kind,resolved_section_name,rationale,
    review_revision,reviewer,member_id,source_drawing_id,source_document_id,
    decision_sequence,catalogue_binding,decision_contract_version)
  values ('11111111-1111-4111-8111-111111111111','006','310UB40','RESOLVED_HUMAN',
          '250UC72.9','unknown document',0,'reviewer-1',
          '44444444-4444-4444-8444-444444444447',
          '22222222-2222-4222-8222-222222222222',
          'deadbeef-0000-4000-8000-000000000003',1,
          '{"name":"250UC72.9"}'::jsonb,2) $q$);

-- 21. Binding name must equal the resolved section name.
select pg_temp.try_sql('binding_name_mismatch_refused', $q$
  insert into public.member_section_decisions
   (project_id,member_mark,drawing_token,decision_kind,resolved_section_name,rationale,
    review_revision,reviewer,member_id,source_drawing_id,source_document_id,
    decision_sequence,catalogue_binding,decision_contract_version)
  values ('11111111-1111-4111-8111-111111111111','006','310UB40','RESOLVED_HUMAN',
          '250UC72.9','binding names another section',0,'reviewer-1',
          '44444444-4444-4444-8444-444444444447',
          '22222222-2222-4222-8222-222222222222',
          '33333333-3333-4333-8333-333333333333',1,
          '{"name":"310UB40.4"}'::jsonb,2) $q$);

-- 22-24. Mixed legacy/scoped history: the member's scoped row governs over a newer legacy row.
select pg_temp.try_sql('mixed_scoped_first_decision_allowed', $q$
  insert into public.member_section_decisions
   (project_id,member_mark,drawing_token,decision_kind,resolved_section_name,rationale,
    review_revision,reviewer,member_id,source_drawing_id,source_document_id,
    decision_sequence,catalogue_binding,decision_contract_version)
  values ('11111111-1111-4111-8111-111111111111','009','310UB40','RESOLVED_HUMAN',
          '250UC72.9','scoped row for a mark with legacy history',0,'reviewer-1',
          '44444444-4444-4444-8444-444444444449',
          '22222222-2222-4222-8222-222222222222',
          '33333333-3333-4333-8333-333333333333',1,
          '{"name":"250UC72.9"}'::jsonb,2) $q$);
select pg_temp.try_sql('mixed_supersede_legacy_refused_scoped_governs', $q$
  insert into public.member_section_decisions
   (project_id,member_mark,drawing_token,decision_kind,resolved_section_name,rationale,
    review_revision,reviewer,member_id,source_drawing_id,decision_sequence,
    supersedes_decision_id,catalogue_binding,decision_contract_version)
  values ('11111111-1111-4111-8111-111111111111','009','310UB40','RESOLVED_HUMAN',
          '250UC72.9','legacy row is not governing',0,'reviewer-1',
          '44444444-4444-4444-8444-444444444449',
          '22222222-2222-4222-8222-222222222222',2,
          'aaaa0000-0000-4000-8000-000000000002',
          '{"name":"250UC72.9"}'::jsonb,2) $q$);
select pg_temp.try_sql('mixed_supersede_scoped_allowed', $q$
  insert into public.member_section_decisions
   (project_id,member_mark,drawing_token,decision_kind,resolved_section_name,rationale,
    review_revision,reviewer,member_id,source_drawing_id,decision_sequence,
    supersedes_decision_id,catalogue_binding,decision_contract_version)
  select '11111111-1111-4111-8111-111111111111','009','310UB40','RESOLVED_HUMAN',
         '250UC72.9','correcting the scoped row',0,'reviewer-1',
         '44444444-4444-4444-8444-444444444449',
         '22222222-2222-4222-8222-222222222222',2,id,
         '{"name":"250UC72.9"}'::jsonb,2
  from public.member_section_decisions
  where member_id='44444444-4444-4444-8444-444444444449' and decision_sequence=1 $q$);

-- 24b. A version-1 row carrying a member_id must not bypass the scope checks.
select pg_temp.try_sql('v1_with_member_scope_bypass_refused', $q$
  insert into public.member_section_decisions
   (project_id,member_mark,drawing_token,decision_kind,resolved_section_name,rationale,
    review_revision,reviewer,member_id,source_drawing_id,source_document_id,
    decision_sequence,catalogue_binding,decision_contract_version)
  values ('11111111-1111-4111-8111-111111111111','007','310UB40','RESOLVED_HUMAN',
          '250UC72.9','v1 hybrid names a P2 member',0,'reviewer-1',
          '44444444-4444-4444-8444-444444444446',
          '22222222-2222-4222-8222-222222222224',
          '33333333-3333-4333-8333-333333333334',1,
          '{"name":"250UC72.9"}'::jsonb,1) $q$);
select pg_temp.try_sql('v1_binding_name_mismatch_refused', $q$
  insert into public.member_section_decisions
   (project_id,member_mark,drawing_token,decision_kind,resolved_section_name,rationale,
    review_revision,reviewer,decision_sequence,catalogue_binding,decision_contract_version)
  values ('11111111-1111-4111-8111-111111111111','V1B','310UB40','RESOLVED_HUMAN',
          '250UC72.9','v1 binding names another section',0,'reviewer-1',1,
          '{"name":"310UB40.4"}'::jsonb,1) $q$);

-- 25. Version-1 legacy compatibility and its old uniqueness.
select pg_temp.try_sql('v1_legacy_shape_insert_allowed', $q$
  insert into public.member_section_decisions
   (project_id,member_mark,drawing_token,decision_kind,rationale,review_revision,reviewer)
  values ('11111111-1111-4111-8111-111111111111','V1','310UB40','UNRESOLVED',
          'legacy shape after M66F',0,'legacy-reviewer') $q$);
select pg_temp.try_sql('v1_legacy_duplicate_mark_revision_refused', $q$
  insert into public.member_section_decisions
   (project_id,member_mark,drawing_token,decision_kind,rationale,review_revision,reviewer)
  values ('11111111-1111-4111-8111-111111111111','V1','310UB40','UNRESOLVED',
          'second legacy row',0,'legacy-reviewer') $q$);

-- 26. Ordering ties are structurally prevented by the unique keys; proved separately.

-- 26b. Defensive branches the live FKs make unreachable, tested with the constraints
-- dropped for THIS transaction only (the script rolls back and restores them):
--   * a drawing whose drawing_set_id names no set  -> DRAWING_SET_UNKNOWN
--   * a set whose project_id is NULL                -> PROJECT_UNKNOWN
alter table public.drawings drop constraint drawings_drawing_set_id_fkey;
insert into public.drawings
 (id, drawing_set_id, document_id, file_name, storage_path)
values
 ('deadbeef-0000-4000-8000-000000000004','deadbeef-0000-4000-8000-000000000006',
  '33333333-3333-4333-8333-333333333333','orphan.pdf','x/orphan.pdf');
select pg_temp.try_sql('missing_drawing_set_refused', $q$
  insert into public.member_section_decisions
   (project_id,member_mark,drawing_token,decision_kind,resolved_section_name,rationale,
    review_revision,reviewer,member_id,source_drawing_id,source_document_id,
    decision_sequence,catalogue_binding,decision_contract_version)
  values ('11111111-1111-4111-8111-111111111111','006','310UB40','RESOLVED_HUMAN',
          '250UC72.9','drawing names no set',0,'reviewer-1',
          '44444444-4444-4444-8444-444444444447',
          'deadbeef-0000-4000-8000-000000000004',
          '33333333-3333-4333-8333-333333333333',1,
          '{"name":"250UC72.9"}'::jsonb,2) $q$);

alter table public.drawing_sets drop constraint drawing_sets_project_id_fkey;
alter table public.drawing_sets alter column project_id drop not null;
insert into public.drawing_sets (id, project_id, name)
values ('deadbeef-0000-4000-8000-000000000007', null, 'no project');
insert into public.drawings
 (id, drawing_set_id, document_id, file_name, storage_path)
values
 ('deadbeef-0000-4000-8000-000000000008','deadbeef-0000-4000-8000-000000000007',
  '33333333-3333-4333-8333-333333333333','noproj.pdf','x/noproj.pdf');
select pg_temp.try_sql('missing_drawing_project_refused', $q$
  insert into public.member_section_decisions
   (project_id,member_mark,drawing_token,decision_kind,resolved_section_name,rationale,
    review_revision,reviewer,member_id,source_drawing_id,source_document_id,
    decision_sequence,catalogue_binding,decision_contract_version)
  values ('11111111-1111-4111-8111-111111111111','006','310UB40','RESOLVED_HUMAN',
          '250UC72.9','set names no project',0,'reviewer-1',
          '44444444-4444-4444-8444-444444444447',
          'deadbeef-0000-4000-8000-000000000008',
          '33333333-3333-4333-8333-333333333333',1,
          '{"name":"250UC72.9"}'::jsonb,2) $q$);

-- 27. Append-only.
select pg_temp.try_sql('update_decision_refused', $q$
  update public.member_section_decisions set rationale='rewritten'
  where id='aaaa0000-0000-4000-8000-000000000000' $q$);
select pg_temp.try_sql('delete_decision_refused', $q$
  delete from public.member_section_decisions
  where id='aaaa0000-0000-4000-8000-000000000000' $q$);

select test, outcome, sqlstate, left(message, 105) as message from results order by test;
select count(*) as total_rows,
       count(*) filter (where member_id is null) as legacy_rows,
       count(*) filter (where member_id is not null) as scoped_rows
from public.member_section_decisions;

-- FAIL CLOSED on the test harness itself: every probe's observed outcome must match the
-- allowed set. Anything that should have been refused but was ALLOWED aborts the script.
do $$
declare
    total integer;
    wrong integer;
begin
    select count(*) into total from results;
    if total <> 32 then
        raise exception 'M66G3 guard matrix ran % probes, expected 32', total;
    end if;

    select count(*) into wrong
      from results
     where (test in (
                'legacy_governing_revision_supersession_allowed',
                'scoped_member1_sequence1_allowed',
                'scoped_member1_sequence2_allowed',
                'sibling_member_sequence1_allowed',
                'mixed_scoped_first_decision_allowed',
                'mixed_supersede_scoped_allowed',
                'v1_legacy_shape_insert_allowed')
            and outcome <> 'ALLOWED')
        or (test not in (
                'legacy_governing_revision_supersession_allowed',
                'scoped_member1_sequence1_allowed',
                'scoped_member1_sequence2_allowed',
                'sibling_member_sequence1_allowed',
                'mixed_scoped_first_decision_allowed',
                'mixed_supersede_scoped_allowed',
                'v1_legacy_shape_insert_allowed')
            and outcome <> 'REFUSED');
    if wrong <> 0 then
        raise exception '% probe(s) had an unexpected outcome', wrong;
    end if;
end $$;

rollback;
