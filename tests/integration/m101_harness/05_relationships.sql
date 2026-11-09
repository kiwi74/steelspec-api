-- Missing source SHA is refused by the evidence trigger.
update public.project_documents
   set content_sha256 = null
 where id = '00000000-0000-4000-8000-0000000000a1';

do $$
begin
    begin
        insert into public.clarification_evidence
            (id, clarification_id, caption, role, document_id, source_sha256,
             drawing_id, drawing_number, page_number, revision, view_reference,
             region, crop_sha256, provenance, scope_limitation)
        values
            ('00000000-0000-4000-8000-000000000508',
             '00000000-0000-4000-8000-000000000102', 'bad', 'SOURCE_DRAWING',
             '00000000-0000-4000-8000-0000000000a1', repeat('a', 64),
             '00000000-0000-4000-8000-0000000000e1', 'GA1000', 1, '2',
             null, '[0,0,1,1]'::jsonb, repeat('c', 64),
             'LIVE_SOURCE_DOCUMENT', null);
        raise exception 'FAIL: missing source SHA accepted';
    exception when others then
        if sqlerrm not like 'EVIDENCE_SOURCE_SHA_MISSING%' then
            raise exception 'FAIL missing-SHA code: %', sqlerrm;
        end if;
    end;
end;
$$;

update public.project_documents
   set content_sha256 = repeat('a', 64)
 where id = '00000000-0000-4000-8000-0000000000a1';

-- Current pointer must belong to the same clarification.
do $$
begin
    begin
        update public.clarifications
           set current_decision_id = '00000000-0000-4000-8000-000000000401',
               version = version + 1
         where id = '00000000-0000-4000-8000-000000000102';
        raise exception 'FAIL: cross-clarification current pointer accepted';
    exception when others then
        if sqlerrm not like 'CURRENT_DECISION_MISMATCH%' then
            raise exception 'FAIL current-pointer code: %', sqlerrm;
        end if;
    end;
end;
$$;

-- A link response decision must belong to the link's clarification.
insert into public.clarification_share_links (
    id, clarification_id, project_id, role, token_hash, recipient_name,
    recipient_email, identity_status, created_by, created_at, expires_at
) values (
    '00000000-0000-4000-8000-000000000211',
    '00000000-0000-4000-8000-000000000102',
    '00000000-0000-4000-8000-000000000001', 'FABRICATOR', repeat('9', 64),
    'Relationship Fabricator', 'relationship@example.com',
    'UNVERIFIED_SHARE_LINK_HOLDER', 'owner', now(), now() + interval '7 days'
);

do $$
begin
    begin
        update public.clarification_share_links
           set used_at = now(),
               response_decision_id = '00000000-0000-4000-8000-000000000401'
         where id = '00000000-0000-4000-8000-000000000211';
        raise exception 'FAIL: cross-clarification link decision accepted';
    exception when others then
        if sqlerrm not like 'SHARE_LINK_DECISION_MISMATCH%' then
            raise exception 'FAIL link-decision code: %', sqlerrm;
        end if;
    end;
end;
$$;

do $$ begin raise notice 'M101 RELATIONSHIP PASS'; end $$;
