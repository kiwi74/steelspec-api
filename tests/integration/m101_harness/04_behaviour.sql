-- M1.0.1 behaviour tests on the disposable database.
-- Extra DRAFT clarification and a mismatched drawing for negative evidence tests.
insert into public.clarifications (
    id, project_id, subject_key, category, component, title, question, why,
    interpretation, information_needed, downstream_impact, intended_role,
    allowed_roles, options, status, version, source_id, source_sha256, revision,
    created_by, created_at, updated_at, conflict_status, fabrication_impact
) values (
    '00000000-0000-4000-8000-000000000102',
    '00000000-0000-4000-8000-000000000001',
    'sarsfield:evidence-test', 'CATEGORY_2_FABRICATOR_CAN_ASSIST', '041',
    'Evidence test', 'Evidence test?', 'Synthetic fixture.',
    '', '', '', 'FABRICATOR', ARRAY['FABRICATOR'],
    '[{"option_id":"SEPARATE","label":"Separate","response_kind":"SELECT_ALTERNATIVE","description":"","authority_state":"FABRICATOR_INTERPRETATION"}]'::jsonb,
    'DRAFT', 1, 'synthetic-source', repeat('a', 64), '2', 'owner',
    now(), now(), 'NONE', 'NOT_RELEASED'
), (
    '00000000-0000-4000-8000-000000000103',
    '00000000-0000-4000-8000-000000000001',
    'sarsfield:rollback-test', 'CATEGORY_2_FABRICATOR_CAN_ASSIST', '041',
    'Rollback test', 'Rollback test?', 'Synthetic fixture.',
    '', '', '', 'FABRICATOR', ARRAY['FABRICATOR'],
    '[{"option_id":"SEPARATE","label":"Separate","response_kind":"SELECT_ALTERNATIVE","description":"","authority_state":"FABRICATOR_INTERPRETATION"}]'::jsonb,
    'DRAFT', 1, 'synthetic-source', repeat('a', 64), '2', 'owner',
    now(), now(), 'NONE', 'NOT_RELEASED'
);

insert into public.drawings
    (id, drawing_set_id, document_id, file_name, page_count)
values (
    '00000000-0000-4000-8000-0000000000e2',
    '00000000-0000-4000-8000-0000000000c1',
    '00000000-0000-4000-8000-0000000000b1', 'MISMATCH.pdf', 1
);

-- Negative evidence: wrong document project.
do $$
begin
    begin
        insert into public.clarification_evidence
            (id, clarification_id, caption, role, document_id, source_sha256,
             drawing_id, drawing_number, page_number, revision, view_reference,
             region, crop_sha256, provenance, scope_limitation)
        values
            ('00000000-0000-4000-8000-000000000502',
             '00000000-0000-4000-8000-000000000102', 'bad', 'SOURCE_DRAWING',
             '00000000-0000-4000-8000-0000000000b1', repeat('b', 64),
             '00000000-0000-4000-8000-0000000000e1', 'GA1000', 1, '2',
             null, '[0,0,1,1]'::jsonb, repeat('c', 64),
             'LIVE_SOURCE_DOCUMENT', null);
        raise exception 'FAIL: cross-project evidence accepted';
    exception when others then
        if sqlerrm not like 'EVIDENCE_DOCUMENT_PROJECT_MISMATCH%' then
            raise exception 'FAIL cross-project code: %', sqlerrm;
        end if;
    end;
end;
$$;

-- Negative evidence: wrong source SHA.
do $$
begin
    begin
        insert into public.clarification_evidence
            (id, clarification_id, caption, role, document_id, source_sha256,
             drawing_id, drawing_number, page_number, revision, view_reference,
             region, crop_sha256, provenance, scope_limitation)
        values
            ('00000000-0000-4000-8000-000000000503',
             '00000000-0000-4000-8000-000000000102', 'bad', 'SOURCE_DRAWING',
             '00000000-0000-4000-8000-0000000000a1', repeat('b', 64),
             '00000000-0000-4000-8000-0000000000e1', 'GA1000', 1, '2',
             null, '[0,0,1,1]'::jsonb, repeat('c', 64),
             'LIVE_SOURCE_DOCUMENT', null);
        raise exception 'FAIL: wrong SHA accepted';
    exception when others then
        if sqlerrm not like 'EVIDENCE_SOURCE_SHA_MISMATCH%' then
            raise exception 'FAIL wrong-SHA code: %', sqlerrm;
        end if;
    end;
end;
$$;

-- Negative evidence: wrong drawing/document relationship.
do $$
begin
    begin
        insert into public.clarification_evidence
            (id, clarification_id, caption, role, document_id, source_sha256,
             drawing_id, drawing_number, page_number, revision, view_reference,
             region, crop_sha256, provenance, scope_limitation)
        values
            ('00000000-0000-4000-8000-000000000504',
             '00000000-0000-4000-8000-000000000102', 'bad', 'SOURCE_DRAWING',
             '00000000-0000-4000-8000-0000000000a1', repeat('a', 64),
             '00000000-0000-4000-8000-0000000000e2', 'GA1000', 1, '2',
             null, '[0,0,1,1]'::jsonb, repeat('c', 64),
             'LIVE_SOURCE_DOCUMENT', null);
        raise exception 'FAIL: wrong drawing accepted';
    exception when others then
        if sqlerrm not like 'EVIDENCE_DRAWING_DOCUMENT_MISMATCH%' then
            raise exception 'FAIL wrong-drawing code: %', sqlerrm;
        end if;
    end;
end;
$$;

-- Negative evidence: invalid page.
do $$
begin
    begin
        insert into public.clarification_evidence
            (id, clarification_id, caption, role, document_id, source_sha256,
             drawing_id, drawing_number, page_number, revision, view_reference,
             region, crop_sha256, provenance, scope_limitation)
        values
            ('00000000-0000-4000-8000-000000000505',
             '00000000-0000-4000-8000-000000000102', 'bad', 'SOURCE_DRAWING',
             '00000000-0000-4000-8000-0000000000a1', repeat('a', 64),
             '00000000-0000-4000-8000-0000000000e1', 'GA1000', 2, '2',
             null, '[0,0,1,1]'::jsonb, repeat('c', 64),
             'LIVE_SOURCE_DOCUMENT', null);
        raise exception 'FAIL: invalid page accepted';
    exception when others then
        if sqlerrm not like 'EVIDENCE_PAGE_INVALID%' then
            raise exception 'FAIL invalid-page code: %', sqlerrm;
        end if;
    end;
end;
$$;

-- Negative evidence: drawing identity not supported by the capture.
do $$
begin
    begin
        insert into public.clarification_evidence
            (id, clarification_id, caption, role, document_id, source_sha256,
             drawing_id, drawing_number, page_number, revision, view_reference,
             region, crop_sha256, provenance, scope_limitation)
        values
            ('00000000-0000-4000-8000-000000000506',
             '00000000-0000-4000-8000-000000000102', 'bad', 'SOURCE_DRAWING',
             '00000000-0000-4000-8000-0000000000a1', repeat('a', 64),
             '00000000-0000-4000-8000-0000000000e1', 'FABS-041', 1, '2',
             null, '[0,0,1,1]'::jsonb, repeat('c', 64),
             'LIVE_SOURCE_DOCUMENT', null);
        raise exception 'FAIL: unverified drawing identity accepted';
    exception when others then
        if sqlerrm not like 'EVIDENCE_DRAWING_IDENTITY_UNVERIFIED%' then
            raise exception 'FAIL identity code: %', sqlerrm;
        end if;
    end;
end;
$$;

-- Negative evidence: parent is no longer DRAFT.
do $$
begin
    begin
        insert into public.clarification_evidence
            (id, clarification_id, caption, role, document_id, source_sha256,
             drawing_id, drawing_number, page_number, revision, view_reference,
             region, crop_sha256, provenance, scope_limitation)
        values
            ('00000000-0000-4000-8000-000000000507',
             '00000000-0000-4000-8000-000000000101', 'bad', 'SOURCE_DRAWING',
             '00000000-0000-4000-8000-0000000000a1', repeat('a', 64),
             '00000000-0000-4000-8000-0000000000e1', 'GA1000', 1, '2',
             null, '[0,0,1,1]'::jsonb, repeat('c', 64),
             'LIVE_SOURCE_DOCUMENT', null);
        raise exception 'FAIL: sent-clarification evidence accepted';
    exception when others then
        if sqlerrm not like 'EVIDENCE_PARENT_NOT_DRAFT%' then
            raise exception 'FAIL parent-state code: %', sqlerrm;
        end if;
    end;
end;
$$;

-- Response: one external answer through the link.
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
reset role;

-- A second answer through the owner path must not create a second decision.
set role service_role;
do $$
declare accepted boolean := false;
begin
    begin
        perform public.record_clarification_response(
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
                'note', 'second response'
            )
        );
        accepted := true;
    exception when others then
        if sqlerrm not like 'CLARIFICATION_NOT_OPEN%' then
            raise exception 'FAIL second-answer code: %', sqlerrm;
        end if;
    end;
    if accepted then raise exception 'FAIL second answer accepted'; end if;
end;
$$;
reset role;

-- Review, close and revoke.
set role service_role;
select public.record_clarification_review(
    jsonb_build_object(
        'id', '00000000-0000-4000-8000-000000000601',
        'clarification_id', '00000000-0000-4000-8000-000000000101',
        'decision_id', '00000000-0000-4000-8000-000000000401',
        'outcome', 'SUFFICIENT_FOR_FABRICATOR_PURPOSES',
        'note', 'sufficient', 'actor_role', 'PROJECT_OWNER',
        'actor_identity', 'owner', 'reviewed_at', now()
    ),
    jsonb_build_object(
        'id', '00000000-0000-4000-8000-000000000304',
        'clarification_id', '00000000-0000-4000-8000-000000000101',
        'at', now(), 'status', 'FABRICATOR_REVIEWED',
        'actor_role', 'PROJECT_OWNER', 'actor_identity', 'owner',
        'note', 'reviewed'
    ), now()
) is not null as review_returned;

select public.close_clarification(
    '00000000-0000-4000-8000-000000000101',
    jsonb_build_object(
        'id', '00000000-0000-4000-8000-000000000305',
        'clarification_id', '00000000-0000-4000-8000-000000000101',
        'at', now(), 'status', 'CLOSED', 'actor_role', 'PROJECT_OWNER',
        'actor_identity', 'owner', 'note', 'closed'
    ), now()
) is not null as close_returned;

select public.revoke_clarification_link(
    '00000000-0000-4000-8000-000000000201',
    jsonb_build_object(
        'id', '00000000-0000-4000-8000-000000000306',
        'clarification_id', '00000000-0000-4000-8000-000000000101',
        'at', now(), 'status', 'CLOSED', 'actor_role', 'PROJECT_OWNER',
        'actor_identity', 'owner', 'note', 'revoked'
    ), now()
) is not null as revoke_returned;
reset role;

-- Rollback: a response that violates the authority check must leave no partial state.
insert into public.clarifications (
    id, project_id, subject_key, category, component, title, question, why,
    interpretation, information_needed, downstream_impact, intended_role,
    allowed_roles, options, status, version, source_id, source_sha256, revision,
    created_by, created_at, updated_at, conflict_status, fabrication_impact
) values (
    '00000000-0000-4000-8000-000000000104',
    '00000000-0000-4000-8000-000000000001',
    'sarsfield:rollback-rpc', 'CATEGORY_2_FABRICATOR_CAN_ASSIST', '041',
    'Rollback RPC', 'Rollback RPC?', 'Synthetic fixture.',
    '', '', '', 'FABRICATOR', ARRAY['FABRICATOR'],
    '[{"option_id":"SEPARATE","label":"Separate","response_kind":"SELECT_ALTERNATIVE","description":"","authority_state":"FABRICATOR_INTERPRETATION"}]'::jsonb,
    'DRAFT', 1, 'synthetic-source', repeat('a', 64), '2', 'owner',
    now(), now(), 'NONE', 'NOT_RELEASED'
);

select public.send_clarification(
    jsonb_build_object(
        'id', '00000000-0000-4000-8000-000000000202',
        'clarification_id', '00000000-0000-4000-8000-000000000104',
        'project_id', '00000000-0000-4000-8000-000000000001',
        'role', 'FABRICATOR', 'token_hash', repeat('d', 64),
        'recipient_name', 'Rollback Fabricator',
        'recipient_email', 'rollback@example.com',
        'identity_status', 'UNVERIFIED_SHARE_LINK_HOLDER',
        'created_by', 'owner', 'created_at', now(),
        'expires_at', now() + interval '7 days',
        'revoked_at', null, 'used_at', null, 'last_used_at', null,
        'response_decision_id', null
    ),
    jsonb_build_object(
        'id', '00000000-0000-4000-8000-000000000307',
        'clarification_id', '00000000-0000-4000-8000-000000000104',
        'at', now(), 'status', 'SENT', 'actor_role', 'PROJECT_OWNER',
        'actor_identity', 'owner', 'note', 'sent'
    ), now()
);

set role service_role;
do $$
declare accepted boolean := false;
begin
    begin
        perform public.record_clarification_response(
            jsonb_build_object(
                'id', '00000000-0000-4000-8000-000000000403',
                'clarification_id', '00000000-0000-4000-8000-000000000104',
                'project_id', '00000000-0000-4000-8000-000000000001',
                'subject_key', 'sarsfield:rollback-rpc', 'component', '041',
                'chosen_option_id', 'SEPARATE', 'chosen_option_label', 'Separate',
                'response_kind', 'SELECT_ALTERNATIVE', 'free_text', '',
                'link_role', 'FABRICATOR', 'respondent_supplied_name', 'bad',
                'identity_status', 'UNVERIFIED_SHARE_LINK_HOLDER',
                'authority_state', 'FABRICATOR_INTERPRETATION',
                'review_status', 'RESPONSE_RECEIVED',
                'approval_status', 'NOT_AN_APPROVAL',
                'fabrication_authority', 'NONE',
                'decision_time', now(), 'question_snapshot', 'Rollback RPC?',
                'options_offered', '[]'::jsonb, 'evidence_snapshot', '[]'::jsonb,
                'source_id', 'synthetic-source', 'source_document', 'GA1000',
                'source_sha256', repeat('a', 64), 'revision', '2',
                'conflict_status', 'NONE', 'notes', '[]'::jsonb
            ),
            '00000000-0000-4000-8000-000000000202', now(),
            'RESPONSE_RECEIVED', 'NONE',
            jsonb_build_object(
                'id', '00000000-0000-4000-8000-000000000308',
                'clarification_id', '00000000-0000-4000-8000-000000000104',
                'at', now(), 'status', 'RESPONSE_RECEIVED',
                'actor_role', 'FABRICATOR', 'actor_identity', 'bad',
                'note', 'should fail'
            )
        );
        accepted := true;
    exception when others then
        if sqlerrm not like '%clarification_decisions_identity_authority_check%'
           and sqlerrm not like 'ROLE_NOT_PERMITTED%' then
            raise exception 'FAIL rollback code: %', sqlerrm;
        end if;
    end;
    if accepted then raise exception 'FAIL invalid response accepted'; end if;
end;
$$;
reset role;

-- Assertions.
do $$
declare
    v_status text;
    v_version integer;
    n integer;
begin
    select status into v_status from public.clarifications
     where id='00000000-0000-4000-8000-000000000101';
    if v_status <> 'CLOSED' then raise exception 'FAIL final status %', v_status; end if;
    select count(*) into n from public.clarification_decisions
     where clarification_id='00000000-0000-4000-8000-000000000101';
    if n <> 1 then raise exception 'FAIL decision count %', n; end if;
    select count(*) into n from public.clarification_reviews
     where clarification_id='00000000-0000-4000-8000-000000000101';
    if n <> 1 then raise exception 'FAIL review count %', n; end if;
    select count(*) into n from public.clarification_share_links
     where id='00000000-0000-4000-8000-000000000201' and revoked_at is not null;
    if n <> 1 then raise exception 'FAIL link revocation'; end if;
    select count(*) into n from public.clarification_decisions
     where clarification_id='00000000-0000-4000-8000-000000000104';
    if n <> 0 then raise exception 'FAIL rollback decision count %', n; end if;
    select status, version into v_status, v_version from public.clarifications
     where id='00000000-0000-4000-8000-000000000104';
    if v_status <> 'SENT' or v_version <> 2 then
        raise exception 'FAIL rollback state % / %', v_status, v_version;
    end if;
    select count(*) into n from public.clarification_share_links
     where id='00000000-0000-4000-8000-000000000202'
       and used_at is null and response_decision_id is null;
    if n <> 1 then raise exception 'FAIL rollback link state'; end if;
    raise notice 'M101 BEHAVIOUR PASS';
end;
$$;

-- Append-only trigger refuses update/delete.
do $$
begin
    begin
        update public.clarification_decisions
           set free_text = 'tampered'
         where id='00000000-0000-4000-8000-000000000401';
        raise exception 'FAIL: decision update accepted';
    exception when others then
        if sqlerrm not like '%M1_CLARIFICATION_APPEND_ONLY%' then
            raise exception 'FAIL append-only code: %', sqlerrm;
        end if;
    end;
end;
$$;
