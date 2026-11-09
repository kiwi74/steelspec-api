set role service_role;
select public.record_clarification_response(
    jsonb_build_object(
        'id', '00000000-0000-4000-8000-000000000401',
        'clarification_id', '00000000-0000-4000-8000-000000000101',
        'project_id', '00000000-0000-4000-8000-000000000001',
        'subject_key', 'sarsfield:test', 'component', '041',
        'chosen_option_id', 'SEPARATE', 'chosen_option_label', 'Separate',
        'response_kind', 'SELECT_ALTERNATIVE', 'free_text', '',
        'link_role', 'FABRICATOR',
        'respondent_supplied_name', 'External Fabricator',
        'identity_status', 'UNVERIFIED_SHARE_LINK_HOLDER',
        'authority_state', 'EXTERNAL_RESPONDENT_UNVERIFIED',
        'review_status', 'RESPONSE_RECEIVED',
        'approval_status', 'NOT_AN_APPROVAL',
        'fabrication_authority', 'NONE',
        'decision_time', now(), 'question_snapshot', 'Which arrangement?',
        'options_offered', '[]'::jsonb, 'evidence_snapshot', '[]'::jsonb,
        'source_id', 'synthetic-source', 'source_document', 'GA1000',
        'source_sha256', repeat('a', 64), 'revision', '2',
        'conflict_status', 'NONE', 'notes', '[]'::jsonb
    ),
    '00000000-0000-4000-8000-000000000201', now(),
    'RESPONSE_RECEIVED', 'NONE',
    jsonb_build_object(
        'id', '00000000-0000-4000-8000-000000000302',
        'clarification_id', '00000000-0000-4000-8000-000000000101',
        'at', now(), 'status', 'RESPONSE_RECEIVED', 'actor_role', 'FABRICATOR',
        'actor_identity', 'External Fabricator', 'note', 'external response'
    )
) is not null as response_returned;
