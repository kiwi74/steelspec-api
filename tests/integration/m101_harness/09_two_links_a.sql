set role service_role;
select public.record_clarification_response(
    jsonb_build_object(
        'id', '00000000-0000-4000-8000-000000000409',
        'clarification_id', '00000000-0000-4000-8000-000000000109',
        'project_id', '00000000-0000-4000-8000-000000000001',
        'subject_key', 'sarsfield:two-links', 'component', '041',
        'chosen_option_id', 'SEPARATE', 'chosen_option_label', 'Separate',
        'response_kind', 'SELECT_ALTERNATIVE', 'free_text', '',
        'link_role', 'FABRICATOR', 'respondent_supplied_name', 'Fabricator',
        'identity_status', 'UNVERIFIED_SHARE_LINK_HOLDER',
        'authority_state', 'EXTERNAL_RESPONDENT_UNVERIFIED',
        'review_status', 'RESPONSE_RECEIVED',
        'approval_status', 'NOT_AN_APPROVAL', 'fabrication_authority', 'NONE',
        'decision_time', now(), 'question_snapshot', 'Two links?',
        'options_offered', '[]'::jsonb, 'evidence_snapshot', '[]'::jsonb,
        'source_id', 'synthetic-source', 'source_document', 'GA1000',
        'source_sha256', repeat('a', 64), 'revision', '2',
        'conflict_status', 'NONE', 'notes', '[]'::jsonb
    ),
    '00000000-0000-4000-8000-000000000209', now(),
    'RESPONSE_RECEIVED', 'NONE',
    jsonb_build_object(
        'id', '00000000-0000-4000-8000-000000000309',
        'clarification_id', '00000000-0000-4000-8000-000000000109',
        'at', now(), 'status', 'RESPONSE_RECEIVED', 'actor_role', 'FABRICATOR',
        'actor_identity', 'Fabricator', 'note', 'fabricator response'
    )
) is not null as response_returned;
