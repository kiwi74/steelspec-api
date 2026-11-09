insert into public.clarifications (
    id, project_id, subject_key, category, component, title, question, why,
    interpretation, information_needed, downstream_impact, intended_role,
    allowed_roles, options, status, version, source_id, source_sha256, revision,
    created_by, created_at, updated_at, conflict_status, fabrication_impact
) values (
    '00000000-0000-4000-8000-000000000109',
    '00000000-0000-4000-8000-000000000001',
    'sarsfield:two-links', 'CATEGORY_2_FABRICATOR_CAN_ASSIST', '041',
    'Two links', 'Two links?', 'Synthetic fixture.',
    '', '', '', 'FABRICATOR', ARRAY['FABRICATOR', 'ENGINEER'],
    '[{"option_id":"SEPARATE","label":"Separate","response_kind":"SELECT_ALTERNATIVE","description":"","authority_state":"FABRICATOR_INTERPRETATION"}]'::jsonb,
    'DRAFT', 1, 'synthetic-source', repeat('a', 64), '2', 'owner',
    now(), now(), 'NONE', 'NOT_RELEASED'
);

insert into public.clarification_share_links (
    id, clarification_id, project_id, role, token_hash, recipient_name,
    recipient_email, identity_status, created_by, created_at, expires_at
) values
    ('00000000-0000-4000-8000-000000000209',
     '00000000-0000-4000-8000-000000000109',
     '00000000-0000-4000-8000-000000000001', 'FABRICATOR', repeat('e', 64),
     'Fabricator', 'fabricator@example.com', 'UNVERIFIED_SHARE_LINK_HOLDER',
     'owner', now(), now() + interval '7 days'),
    ('00000000-0000-4000-8000-000000000210',
     '00000000-0000-4000-8000-000000000109',
     '00000000-0000-4000-8000-000000000001', 'ENGINEER', repeat('f', 64),
     'Engineer', 'engineer@example.com', 'UNVERIFIED_SHARE_LINK_HOLDER',
     'owner', now(), now() + interval '7 days');

update public.clarifications
   set status = 'SENT', version = 2, updated_at = now()
 where id = '00000000-0000-4000-8000-000000000109';
