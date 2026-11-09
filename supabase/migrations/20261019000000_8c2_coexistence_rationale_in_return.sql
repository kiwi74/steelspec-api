-- ======================================================================================
-- STAGE 8C.2 — THE COEXISTENCE WRITE PATH RETURNS THE RATIONALE IT STORED.
--
-- ####################################################################################
-- # AUTHORED, NOT APPLIED BY THIS FILE. No statement here has been executed against #
-- # any shared database. Applying it is a separate, credentialed operator decision.  #
-- ####################################################################################
--
-- WHAT WAS WRONG
--
-- The write path's returned JSON carried eight of the row's fields — id, project_id,
-- legacy_instance_id, document_id, decision_kind, reviewer, recorded_at and supersedes_id —
-- and omitted `rationale`. The column is NOT NULL, the insert writes it, and a read of the
-- table returns it; only the function's own RETURN projection left it out.
--
-- That made the write path's answer undecodable by the very module that reads this table.
-- `app/cad_engine/review_instance_coexistence.py` describes a recorded decision as the row
-- exactly as the table holds it, and refuses a row it cannot describe rather than filling one
-- in, so `decision_from_row(record_decision(...))` — the obvious composition, and the one a
-- caller reaches for first — raised `ValueError: rationale must be a non-empty string (got
-- None)` against a decision that had in fact been recorded correctly.
--
-- This was found by the Stage 8C.1 integration run, driving the real REST client against the
-- real function; no offline test could see it, because the offline tests supply the response
-- rather than receiving it.
--
-- WHAT THIS FILE CHANGES, AND WHAT IT DOES NOT
--
-- It replaces the function with the SAME signature, the same parameter names, the same
-- validation order, the same advisory lock, the same head read, the same supersession rules,
-- the same refusal codes and the same single insert. The only difference is one more key in
-- the RETURN object: `rationale`, read from the row that was just persisted.
--
-- It adds no table, changes no column, weakens no constraint, and grants and revokes nothing:
-- `create or replace function` keeps the existing ACL, so the privileges the earlier migration
-- set — execute for the backend role, no direct write to the table — are exactly as they were.
-- ======================================================================================

begin;

create or replace function public.record_review_instance_coexistence_decision(
    p_project_id         uuid,
    p_legacy_instance_id uuid,
    p_document_id        uuid,
    p_decision_kind      text,
    p_rationale          text,
    p_reviewer           text,
    p_supersedes_id      uuid default null
)
returns json
language plpgsql
security definer
set search_path = pg_catalog, pg_temp
as $$
declare
    v_head_id   uuid;
    v_head_kind text;
    v_row       public.review_instance_coexistence_decisions%rowtype;
begin
    -- (1) SHAPE, before the lock and before any read.
    if p_project_id is null or p_legacy_instance_id is null or p_document_id is null then
        raise exception
            'COEXISTENCE_REFUSED_MISSING_ADDRESS: a decision names the project, the legacy '
            'instance and the document it is about, and one of the three is absent'
            using errcode = 'P0001';
    end if;
    if p_decision_kind is null
       or p_decision_kind not in ('RESOLVED_SEPARATE', 'RESOLVED_SAME') then
        raise exception
            'COEXISTENCE_REFUSED_KIND: decision_kind is % rather than one of '
            '(RESOLVED_SEPARATE, RESOLVED_SAME)', coalesce(p_decision_kind, 'absent')
            using errcode = 'P0001';
    end if;
    if p_rationale is null or btrim(p_rationale) = '' then
        raise exception
            'COEXISTENCE_REFUSED_RATIONALE: a decision states why it was taken; an '
            'unexplained decision is not recordable'
            using errcode = 'P0001';
    end if;
    if p_reviewer is null or btrim(p_reviewer) = '' then
        raise exception
            'COEXISTENCE_REFUSED_REVIEWER: a decision names the authenticated reviewer it '
            'was taken by; an empty reviewer is not an unidentified one'
            using errcode = 'P0001';
    end if;

    -- (2) THE LOCK. Transaction-scoped, keyed on the PAIR, taken before any read of the
    -- group. Two simultaneous decisions for one pair serialise here; decisions for two
    -- different documents are independent invariants and deliberately do not.
    -- `hashtextextended` is a hash: a collision would serialise two unrelated pairs, which
    -- is the safe direction and never a correctness failure.
    perform pg_advisory_xact_lock(
        hashtextextended(p_legacy_instance_id::text || ':' || p_document_id::text, 0));

    -- (3) THE EFFECTIVE HEAD. The row in this group that no other row supersedes. The
    -- function's own transaction holds the lock, so this read cannot race a competitor.
    select d.id, d.decision_kind
      into v_head_id, v_head_kind
      from public.review_instance_coexistence_decisions as d
     where d.project_id         = p_project_id
       and d.legacy_instance_id = p_legacy_instance_id
       and d.document_id        = p_document_id
       and not exists (
             select 1 from public.review_instance_coexistence_decisions as s
              where s.supersedes_id = d.id);

    -- (4) THE SUPERSESSION RULES, stated once against the head.
    if v_head_id is null then
        -- No decision has ever been made for this pair. Only an INITIAL decision is legal:
        -- naming a superseded row when there is no head is a correction of nothing.
        if p_supersedes_id is not null then
            raise exception
                'COEXISTENCE_REFUSED_NO_HEAD_TO_SUPERSEDE: no decision is recorded for this '
                'instance and document, so % supersedes nothing',
                p_supersedes_id
                using errcode = 'P0001';
        end if;
    else
        if p_supersedes_id is null then
            raise exception
                'COEXISTENCE_REFUSED_DUPLICATE_INITIAL: a decision for this instance and '
                'document is already recorded (% , %); changing it is a CORRECTION, which '
                'names the decision it supersedes', v_head_id, v_head_kind
                using errcode = 'P0001';
        end if;
        -- One rule covers three refusals: a superseded row, a row from another pair, and a
        -- row that does not exist at all. Only the CURRENT HEAD may be superseded.
        if p_supersedes_id <> v_head_id then
            raise exception
                'COEXISTENCE_REFUSED_NOT_CURRENT_HEAD: % is not the current decision for this '
                'instance and document (that is %); a correction supersedes the head and '
                'nothing else, and a decision already superseded is never corrected',
                p_supersedes_id, v_head_id
                using errcode = 'P0001';
        end if;
    end if;

    -- (5) ONE INSERT. The row is immutable from here.
    insert into public.review_instance_coexistence_decisions
        (project_id, legacy_instance_id, document_id, decision_kind,
         rationale, reviewer, supersedes_id)
    values
        (p_project_id, p_legacy_instance_id, p_document_id, p_decision_kind,
         p_rationale, p_reviewer, p_supersedes_id)
    returning * into v_row;

    -- (6) THE ROW, as recorded — now including the rationale it was recorded with. The value
    -- is read from the persisted row rather than from the parameter, so what the caller gets
    -- back is what the table holds, not what the caller sent.
    return json_build_object(
        'id',                 v_row.id,
        'project_id',         v_row.project_id,
        'legacy_instance_id', v_row.legacy_instance_id,
        'document_id',        v_row.document_id,
        'decision_kind',      v_row.decision_kind,
        'rationale',          v_row.rationale,
        'reviewer',           v_row.reviewer,
        'recorded_at',        v_row.recorded_at,
        'supersedes_id',      v_row.supersedes_id
    );
end;
$$;

commit;

-- The REST surface caches the schema and the function list; without this it keeps describing
-- the database as it was, and would answer with the previous shape of this function.
notify pgrst, 'reload schema';
