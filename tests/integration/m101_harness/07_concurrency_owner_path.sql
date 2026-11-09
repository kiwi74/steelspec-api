set role service_role;
select public.record_clarification_response(
    jsonb_build_object(
        'id', '00000000-0000-4000-8000-000000000402',
        'clarification_id', '00000000-0000-4000-8000-000000000101',
        'project_id', '00000000-0000-4000-8000-000000000001',
        'subject_key', 'sarsfield:test', 'component', '041',
        'chosen_option_id', 'SEPARATE', 'chosen_option_label', 'Separate',
        'response_kind', 'SELECT_ALTERNATIVE', 'free_text', '',
        'link_role', 'FABRICATOR', 'respondent_supplied_name', 'owner',
        'identity_status', 'LOCAL_PROJECT_OWNER',
        'authority_state', 'FABRICATOR_INTERPRETATION',
        'review_status', 'RESPONSE_RECEIVED',
        'approval_status', 'NOT_AN_APPROVAL',
        'fabrication_authority', 'NONE',
        'decision_time', now(), 'question_snapshot', 'Which arrangement?',
        'options_offered', '[]'::jsonb, 'evidence_snapshot', '[]'::jsonb,
        'source_id', 'synthetic-source', 'source_document', 'GA1000',
        'source_sha256', repeat('a', 64), 'revision', '2',
        'conflict_status', 'NONE', 'notes', '[]'::jsonb
    ),
    null, now(), 'RESPONSE_RECEIVED', 'NONE',
    jsonb_build_object(
        'id', '00000000-0000-4000-8000-000000000303',
        'clarification_id', '00000000-0000-4000-8000-000000000101',
        'at', now(), 'status', 'RESPONSE_RECEIVED',
        'actor_role', 'PROJECT_OWNER', 'actor_identity', 'owner',
        'note', 'owner response'
    )
) is not null as response_returned;
