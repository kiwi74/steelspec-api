-- M1.0.1 disposable fixtures: synthetic ids only; no user data.
insert into public.projects (id, status) values
    ('00000000-0000-4000-8000-000000000001', 'review'),
    ('00000000-0000-4000-8000-000000000002', 'review');

insert into public.project_documents
    (id, project_id, storage_path, file_name, page_count, content_sha256, revision_label)
values
    ('00000000-0000-4000-8000-0000000000a1',
     '00000000-0000-4000-8000-000000000001', 'uploads/ga1000.pdf',
     'GA1000.pdf', 1, repeat('a', 64), '2'),
    ('00000000-0000-4000-8000-0000000000b1',
     '00000000-0000-4000-8000-000000000002', 'uploads/other.pdf',
     'OTHER.pdf', 1, repeat('b', 64), '1');

insert into public.drawing_sets (id, project_id, name) values
    ('00000000-0000-4000-8000-0000000000c1',
     '00000000-0000-4000-8000-000000000001', 'SET-1'),
    ('00000000-0000-4000-8000-0000000000d1',
     '00000000-0000-4000-8000-000000000002', 'SET-2');

insert into public.drawings
    (id, drawing_set_id, document_id, file_name, page_count)
values
    ('00000000-0000-4000-8000-0000000000e1',
     '00000000-0000-4000-8000-0000000000c1',
     '00000000-0000-4000-8000-0000000000a1', 'GA1000.pdf', 1),
    ('00000000-0000-4000-8000-0000000000f1',
     '00000000-0000-4000-8000-0000000000d1',
     '00000000-0000-4000-8000-0000000000b1', 'OTHER.pdf', 1);

insert into public.page_extraction_captures (drawing_id, page_number, payload)
values ('00000000-0000-4000-8000-0000000000e1', 1,
        '{"drawing_number":"GA1000","revision":"2"}'::json);

insert into public.clarifications (
    id, project_id, subject_key, category, component, title, question, why,
    interpretation, information_needed, downstream_impact, intended_role,
    allowed_roles, options, status, version, source_id, source_sha256, revision,
    created_by, created_at, updated_at, conflict_status, fabrication_impact
) values (
    '00000000-0000-4000-8000-000000000101',
    '00000000-0000-4000-8000-000000000001',
    'sarsfield:test', 'CATEGORY_2_FABRICATOR_CAN_ASSIST', '041',
    'Test clarification', 'Which arrangement?', 'Synthetic fixture.',
    '', '', '', 'FABRICATOR',
    ARRAY['FABRICATOR', 'ENGINEER', 'DESIGNER'],
    '[{"option_id":"SEPARATE","label":"Separate","response_kind":"SELECT_ALTERNATIVE","description":"","authority_state":"FABRICATOR_INTERPRETATION"}]'::jsonb,
    'DRAFT', 1, 'synthetic-source', repeat('a', 64), '2', 'owner',
    now(), now(), 'NONE', 'NOT_RELEASED'
);

insert into public.clarification_evidence (
    id, clarification_id, caption, role, document_id, source_sha256,
    drawing_id, drawing_number, page_number, revision, view_reference, region,
    crop_sha256, provenance, scope_limitation
) values (
    '00000000-0000-4000-8000-000000000501',
    '00000000-0000-4000-8000-000000000101',
    'GA1000 evidence', 'SOURCE_DRAWING',
    '00000000-0000-4000-8000-0000000000a1', repeat('a', 64),
    '00000000-0000-4000-8000-0000000000e1', 'GA1000', 1, '2',
    '3-D VIEW', '[0,0,1,1]'::jsonb, repeat('c', 64),
    'LIVE_SOURCE_DOCUMENT', 'No C1 or Detail 30 reference is printed.'
);

select public.send_clarification(
    jsonb_build_object(
        'id', '00000000-0000-4000-8000-000000000201',
        'clarification_id', '00000000-0000-4000-8000-000000000101',
        'project_id', '00000000-0000-4000-8000-000000000001',
        'role', 'FABRICATOR',
        'token_hash', repeat('a', 64),
        'recipient_name', 'External Fabricator',
        'recipient_email', 'fabricator@example.com',
        'identity_status', 'UNVERIFIED_SHARE_LINK_HOLDER',
        'created_by', 'owner', 'created_at', now(),
        'expires_at', now() + interval '7 days',
        'revoked_at', null, 'used_at', null, 'last_used_at', null,
        'response_decision_id', null
    ),
    jsonb_build_object(
        'id', '00000000-0000-4000-8000-000000000301',
        'clarification_id', '00000000-0000-4000-8000-000000000101',
        'at', now(), 'status', 'SENT', 'actor_role', 'PROJECT_OWNER',
        'actor_identity', 'owner', 'note', 'sent'
    ),
    now()
);
