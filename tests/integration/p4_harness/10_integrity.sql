-- ======================================================================================
-- P4 harness — BEHAVIOURAL INTEGRITY (plan Phase 4).
--
-- Every scenario runs inside a DO block. Expected refusals are caught in a nested block and
-- their SQLSTATE and message are asserted; an unexpected success or an unexpected SQLSTATE
-- raises, so `psql -v ON_ERROR_STOP=1` exits non-zero.
--
-- This file is applied to a FRESH database by 10_integrity.sh. It assumes the P4 migration
-- has been applied and the fixtures from 01_schema.sql are present.
-- ======================================================================================

\set ON_ERROR_STOP on

do $$
begin
    if coalesce(current_setting('steelspec_p4.disposable', true), '') <> 'yes' then
        raise exception 'REFUSED_NOT_A_DISPOSABLE_TARGET' using errcode = 'P0001';
    end if;
end;
$$;

-- Reset helper: every block starts from no edges in P1/P2.
-- --------------------------------------------------------------------------------------
-- P4.1 — a same-project edge is accepted.
-- --------------------------------------------------------------------------------------
do $$
begin
    update public.project_documents set supersedes_document_id = null
     where project_id in ('00000000-0000-4000-8000-000000000001',
                          '00000000-0000-4000-8000-000000000002');
    update public.project_documents
       set supersedes_document_id = '00000000-0000-4000-8000-0000000000a1'
     where id = '00000000-0000-4000-8000-0000000000b1';
    if not exists (
        select 1 from public.project_documents
         where id = '00000000-0000-4000-8000-0000000000b1'
           and supersedes_document_id = '00000000-0000-4000-8000-0000000000a1'
    ) then
        raise exception 'P4.1_FAIL: the valid edge was not stored' using errcode = 'P0001';
    end if;
end;
$$;

-- --------------------------------------------------------------------------------------
-- P4.2 — a two-document cycle is refused.
-- --------------------------------------------------------------------------------------
do $$
declare
    v_failed boolean := false; v_state text; v_msg text;
begin
    update public.project_documents set supersedes_document_id = null
     where project_id = '00000000-0000-4000-8000-000000000001';
    update public.project_documents
       set supersedes_document_id = '00000000-0000-4000-8000-0000000000a1'
     where id = '00000000-0000-4000-8000-0000000000b1';

    begin
        update public.project_documents
           set supersedes_document_id = '00000000-0000-4000-8000-0000000000b1'
         where id = '00000000-0000-4000-8000-0000000000a1';
    exception when others then
        v_failed := true;
        get stacked diagnostics v_state = returned_sqlstate, v_msg = message_text;
    end;

    if not v_failed then
        raise exception 'P4.2_FAIL: the cycle edge was accepted' using errcode = 'P0001';
    end if;
    if v_state <> '23514' then
        raise exception 'P4.2_FAIL: expected 23514, got %: %', v_state, v_msg using errcode = 'P0001';
    end if;
    if v_msg not like 'DOCUMENT_SUPERSESSION_CYCLE_REFUSED%' then
        raise exception 'P4.2_FAIL: wrong message %', v_msg using errcode = 'P0001';
    end if;
end;
$$;

-- --------------------------------------------------------------------------------------
-- P4.3 — a three-document cycle is refused.
-- --------------------------------------------------------------------------------------
do $$
declare
    v_failed boolean := false; v_state text; v_msg text;
begin
    update public.project_documents set supersedes_document_id = null
     where project_id = '00000000-0000-4000-8000-000000000001';
    update public.project_documents
       set supersedes_document_id = '00000000-0000-4000-8000-0000000000a1'
     where id = '00000000-0000-4000-8000-0000000000b1';
    update public.project_documents
       set supersedes_document_id = '00000000-0000-4000-8000-0000000000b1'
     where id = '00000000-0000-4000-8000-0000000000c1';

    begin
        update public.project_documents
           set supersedes_document_id = '00000000-0000-4000-8000-0000000000c1'
         where id = '00000000-0000-4000-8000-0000000000a1';
    exception when others then
        v_failed := true;
        get stacked diagnostics v_state = returned_sqlstate, v_msg = message_text;
    end;

    if not v_failed or v_state <> '23514' then
        raise exception 'P4.3_FAIL: expected 23514, got failed=% state=% msg=%',
            v_failed, v_state, v_msg using errcode = 'P0001';
    end if;
end;
$$;

-- --------------------------------------------------------------------------------------
-- P4.4 — a cross-project edge is refused by the composite FK.
-- --------------------------------------------------------------------------------------
do $$
declare
    v_failed boolean := false; v_state text; v_msg text;
begin
    update public.project_documents set supersedes_document_id = null
     where project_id in ('00000000-0000-4000-8000-000000000001',
                          '00000000-0000-4000-8000-000000000002');
    begin
        update public.project_documents
           set supersedes_document_id = '00000000-0000-4000-8000-0000000000a2'
         where id = '00000000-0000-4000-8000-0000000000a1';
    exception when others then
        v_failed := true;
        get stacked diagnostics v_state = returned_sqlstate, v_msg = message_text;
    end;
    if not v_failed or v_state <> '23503' then
        raise exception 'P4.4_FAIL: expected 23503, got failed=% state=% msg=%',
            v_failed, v_state, v_msg using errcode = 'P0001';
    end if;
    if v_msg not like '%project_documents_supersedes_same_project_fkey%' then
        raise exception 'P4.4_FAIL: wrong constraint in %', v_msg using errcode = 'P0001';
    end if;
end;
$$;

-- --------------------------------------------------------------------------------------
-- P4.5 — self-supersession is refused.
-- --------------------------------------------------------------------------------------
do $$
declare
    v_failed boolean := false; v_state text; v_msg text;
begin
    update public.project_documents set supersedes_document_id = null
     where project_id = '00000000-0000-4000-8000-000000000001';
    begin
        update public.project_documents
           set supersedes_document_id = '00000000-0000-4000-8000-0000000000a1'
         where id = '00000000-0000-4000-8000-0000000000a1';
    exception when others then
        v_failed := true;
        get stacked diagnostics v_state = returned_sqlstate, v_msg = message_text;
    end;
    if not v_failed or v_state <> '23514' then
        raise exception 'P4.5_FAIL: expected 23514, got failed=% state=% msg=%',
            v_failed, v_state, v_msg using errcode = 'P0001';
    end if;
    if v_msg not like '%DOCUMENT_SUPERSESSION_SELF_REFUSED%'
       and v_msg not like '%project_documents_supersedes_self_check%' then
        raise exception 'P4.5_FAIL: wrong message %', v_msg using errcode = 'P0001';
    end if;
end;
$$;

-- --------------------------------------------------------------------------------------
-- P4.6 — branching (two successors on one predecessor) is accepted.
-- --------------------------------------------------------------------------------------
do $$
begin
    update public.project_documents set supersedes_document_id = null
     where project_id = '00000000-0000-4000-8000-000000000001';
    update public.project_documents
       set supersedes_document_id = '00000000-0000-4000-8000-0000000000a1'
     where id = '00000000-0000-4000-8000-0000000000b1';
    update public.project_documents
       set supersedes_document_id = '00000000-0000-4000-8000-0000000000a1'
     where id = '00000000-0000-4000-8000-0000000000c1';
    if (select count(*) from public.project_documents
         where supersedes_document_id = '00000000-0000-4000-8000-0000000000a1') <> 2 then
        raise exception 'P4.6_FAIL: branching was not stored' using errcode = 'P0001';
    end if;
    update public.project_documents set supersedes_document_id = null
     where project_id = '00000000-0000-4000-8000-000000000001';
end;
$$;

-- --------------------------------------------------------------------------------------
-- P4.7 — removing an edge is accepted.
-- --------------------------------------------------------------------------------------
do $$
begin
    update public.project_documents
       set supersedes_document_id = '00000000-0000-4000-8000-0000000000a1'
     where id = '00000000-0000-4000-8000-0000000000b1';
    update public.project_documents
       set supersedes_document_id = null
     where id = '00000000-0000-4000-8000-0000000000b1';
    if exists (select 1 from public.project_documents
                where id = '00000000-0000-4000-8000-0000000000b1'
                  and supersedes_document_id is not null) then
        raise exception 'P4.7_FAIL: the edge was not removed' using errcode = 'P0001';
    end if;
end;
$$;

-- --------------------------------------------------------------------------------------
-- P4.8 — a valid re-supersession is accepted.
-- --------------------------------------------------------------------------------------
do $$
begin
    update public.project_documents set supersedes_document_id = null
     where project_id = '00000000-0000-4000-8000-000000000001';
    update public.project_documents
       set supersedes_document_id = '00000000-0000-4000-8000-0000000000a1'
     where id = '00000000-0000-4000-8000-0000000000b1';
    update public.project_documents
       set supersedes_document_id = '00000000-0000-4000-8000-0000000000c1'
     where id = '00000000-0000-4000-8000-0000000000b1';
    if (select supersedes_document_id from public.project_documents
         where id = '00000000-0000-4000-8000-0000000000b1')
       <> '00000000-0000-4000-8000-0000000000c1' then
        raise exception 'P4.8_FAIL: the predecessor was not replaced' using errcode = 'P0001';
    end if;
    update public.project_documents set supersedes_document_id = null
     where project_id = '00000000-0000-4000-8000-000000000001';
end;
$$;

-- --------------------------------------------------------------------------------------
-- P4.9 / P4.10 — a referenced predecessor cannot be deleted; an unreferenced successor can.
-- --------------------------------------------------------------------------------------
do $$
declare
    p uuid := '00000000-0000-4000-8000-00000000ee01';
    q uuid := '00000000-0000-4000-8000-00000000ee02';
    v_failed boolean := false; v_state text; v_msg text;
begin
    insert into public.project_documents (id, project_id, file_name, page_count)
    values (p, '00000000-0000-4000-8000-000000000002', 'DELETE-PARENT.pdf', 1),
           (q, '00000000-0000-4000-8000-000000000002', 'DELETE-CHILD.pdf', 1);
    update public.project_documents set supersedes_document_id = p where id = q;

    begin
        delete from public.project_documents where id = p;
    exception when others then
        v_failed := true;
        get stacked diagnostics v_state = returned_sqlstate, v_msg = message_text;
    end;
    if not v_failed or v_state <> '23503' then
        raise exception 'P4.9_FAIL: expected 23503 on the referenced delete, got failed=% state=%',
            v_failed, v_state using errcode = 'P0001';
    end if;

    delete from public.project_documents where id = q;   -- unreferenced: allowed
    delete from public.project_documents where id = p;   -- now unreferenced: allowed
    if exists (select 1 from public.project_documents where id in (p, q)) then
        raise exception 'P4.10_FAIL: the delete sequence did not complete' using errcode = 'P0001';
    end if;
end;
$$;

-- --------------------------------------------------------------------------------------
-- P4.11 — the 200-link bound.
--
-- A chain of 200 links is built successfully; the 201st is refused with the depth code.
-- The failed insert is caught in a subtransaction, leaving the successful prefix.
-- --------------------------------------------------------------------------------------
do $$
declare
    v_parent uuid;
    v_child  uuid;
    i        integer;
    v_failed boolean := false;
    v_state  text;
    v_msg    text;
begin
    insert into public.project_documents (project_id, file_name, page_count)
    values ('00000000-0000-4000-8000-000000000003', 'DEPTH-0', 1)
    returning id into v_parent;

    for i in 1..201 loop
        begin
            insert into public.project_documents
                (project_id, file_name, page_count, supersedes_document_id)
            values ('00000000-0000-4000-8000-000000000003', 'DEPTH-' || i, 1, v_parent)
            returning id into v_child;
            v_parent := v_child;
        exception when others then
            v_failed := true;
            get stacked diagnostics v_state = returned_sqlstate, v_msg = message_text;
            exit;
        end;
    end loop;

    if not v_failed then
        raise exception 'P4.11_FAIL: the 201st link was accepted' using errcode = 'P0001';
    end if;
    if v_state <> '23514' then
        raise exception 'P4.11_FAIL: expected 23514, got %: %', v_state, v_msg using errcode = 'P0001';
    end if;
    if v_msg not like 'DOCUMENT_SUPERSESSION_DEPTH_REFUSED%' then
        raise exception 'P4.11_FAIL: wrong message %', v_msg using errcode = 'P0001';
    end if;
end;
$$;

-- --------------------------------------------------------------------------------------
-- P4.12 — moving a REFERENCING document to another project is refused.
-- --------------------------------------------------------------------------------------
do $$
declare
    v_failed boolean := false; v_state text; v_msg text;
begin
    update public.project_documents set supersedes_document_id = null
     where project_id = '00000000-0000-4000-8000-000000000001';
    update public.project_documents
       set supersedes_document_id = '00000000-0000-4000-8000-0000000000a1'
     where id = '00000000-0000-4000-8000-0000000000b1';

    begin
        update public.project_documents
           set project_id = '00000000-0000-4000-8000-000000000002'
         where id = '00000000-0000-4000-8000-0000000000b1';
    exception when others then
        v_failed := true;
        get stacked diagnostics v_state = returned_sqlstate, v_msg = message_text;
    end;

    if not v_failed or v_state <> '23503' then
        raise exception 'P4.12_FAIL: expected 23503, got failed=% state=% msg=%',
            v_failed, v_state, v_msg using errcode = 'P0001';
    end if;
    if (select project_id from public.project_documents
         where id = '00000000-0000-4000-8000-0000000000b1')
       <> '00000000-0000-4000-8000-000000000001' then
        raise exception 'P4.12_FAIL: the project_id changed anyway' using errcode = 'P0001';
    end if;
end;
$$;

-- --------------------------------------------------------------------------------------
-- P4.13 — moving a REFERENCED document to another project is refused.
-- --------------------------------------------------------------------------------------
do $$
declare
    v_failed boolean := false; v_state text; v_msg text;
begin
    update public.project_documents set supersedes_document_id = null
     where project_id = '00000000-0000-4000-8000-000000000001';
    update public.project_documents
       set supersedes_document_id = '00000000-0000-4000-8000-0000000000a1'
     where id = '00000000-0000-4000-8000-0000000000b1';

    begin
        update public.project_documents
           set project_id = '00000000-0000-4000-8000-000000000002'
         where id = '00000000-0000-4000-8000-0000000000a1';
    exception when others then
        v_failed := true;
        get stacked diagnostics v_state = returned_sqlstate, v_msg = message_text;
    end;

    if not v_failed or v_state <> '23503' then
        raise exception 'P4.13_FAIL: expected 23503, got failed=% state=% msg=%',
            v_failed, v_state, v_msg using errcode = 'P0001';
    end if;
    if (select project_id from public.project_documents
         where id = '00000000-0000-4000-8000-0000000000a1')
       <> '00000000-0000-4000-8000-000000000001' then
        raise exception 'P4.13_FAIL: the project_id changed anyway' using errcode = 'P0001';
    end if;
end;
$$;

-- --------------------------------------------------------------------------------------
-- P4.14 — an unrelated column update is accepted (the fixture has `page_count`).
-- --------------------------------------------------------------------------------------
do $$
begin
    update public.project_documents
       set page_count = 2
     where id = '00000000-0000-4000-8000-0000000000b1';
    if (select page_count from public.project_documents
         where id = '00000000-0000-4000-8000-0000000000b1') <> 2 then
        raise exception 'P4.14_FAIL: the page_count update did not apply' using errcode = 'P0001';
    end if;
end;
$$;

\echo 'integrity: PASS'
