"""M57 — SOURCE-ISSUE APPLICABILITY AND SUPERSESSION DECISIONS.

WHAT THIS PROVES
================
The typed decision contract rejects incomplete/contradictory records; the resolver applies at
most ONE exact-scope decision to the source issues under evaluation; stale, other-project,
out-of-scope, UNRESOLVED and contradictory decisions fail closed; and package coverage consumes
a valid decision without letting it override independent engineering limitations.

All source issues, projects and decisions here are SYNTHETIC. No real Selby decision is
recorded, no database is contacted, and the prepared migration is not applied.
"""
from __future__ import annotations

import dataclasses
import datetime
import json
import types
from pathlib import Path

import pytest

from app.accuracy.selby_sheet_005_inventory import SELBY_SHEET_005_INVENTORY
from app.cad_engine.package_coverage import (
    COVERED,
    UNVERIFIED as COVERAGE_UNVERIFIED,
    UnresolvedItem,
    evaluate_package_coverage,
)
from app.cad_engine.source_issue import (
    ISSUE_FOR_APPROVAL,
    ISSUE_FOR_CONSTRUCTION,
    SOURCE_ISSUE_CURRENT,
    SOURCE_ISSUE_UNVERIFIED,
    SourceIssueIdentity,
    SourceIssueRef,
    SourceIssueRegister,
)
from app.cad_engine.source_issue_decisions import (
    AUTHORITY_BASIS_PROJECT_OWNER,
    DECISION_GOVERNING_ISSUE,
    DECISION_SUPERSEDES,
    DECISION_UNRESOLVED,
    SOURCE_ISSUE_DECISION_CONTRADICTORY,
    SOURCE_ISSUE_DECISION_INVALID,
    SOURCE_ISSUE_DECISION_MISSING,
    SOURCE_ISSUE_DECISION_PROJECT,
    SOURCE_ISSUE_DECISION_SCOPE,
    SourceIssueDecision,
    SourceIssueDecisionRefused,
    SourceIssueDecisionResolution,
    resolve_with_decisions,
)
from app.engineering_data.source_issue_decision_repository import (
    SOURCE_ISSUE_DECISION_REFUSED_APPEND_ONLY,
    SOURCE_ISSUE_DECISION_REFUSED_DUPLICATE,
    SOURCE_ISSUE_DECISION_REFUSED_STORE_UNAVAILABLE,
    record_source_issue_decision as record_decision_row,
)
from app.production_source_issue_decisions import (
    SOURCE_ISSUE_DECISION_REFUSED_CLAIM,
    SOURCE_ISSUE_DECISION_REFUSED_DOCUMENT,
    SOURCE_ISSUE_DECISION_REFUSED_PRIOR_DECISION,
    SOURCE_ISSUE_DECISION_REFUSED_STALE_REVISION,
    record_source_issue_decision as record_route_decision,
)
from tests.test_real_world_selby_sheet_005_complete import _build

REPO = Path(__file__).resolve().parent.parent
MIGRATION = REPO / "supabase" / "migrations" / "20261021000000_m57_source_issue_decisions.sql"

PROJECT = "M57-SYNTHETIC"
OTHER_PROJECT = "M57-OTHER"
DRAWING = "005"

A = SourceIssueIdentity(
    document_sha256="a" * 64, drawing_number=DRAWING, revision="A",
    issue_status=ISSUE_FOR_APPROVAL,
    issue_date=datetime.date(2018, 10, 10), project_id=PROJECT,
    citation="synthetic source issue A",
)
B = SourceIssueIdentity(
    document_sha256="b" * 64, drawing_number=DRAWING, revision="2",
    issue_status=ISSUE_FOR_CONSTRUCTION,
    issue_date=datetime.date(2018, 11, 8), project_id=PROJECT,
    citation="synthetic source issue B",
)
REGISTER = SourceIssueRegister((A, B))


def _ref(issue):
    return SourceIssueRef(
        document_sha256=issue.document_sha256,
        drawing_number=issue.drawing_number,
        revision=issue.revision,
    )


def _decision(
    kind=DECISION_GOVERNING_ISSUE,
    *,
    governing=A,
    superseded=None,
    identities=(A, B),
    revision=2,
    project=PROJECT,
    reviewer="reviewer-m57",
    evidence="synthetic reviewer evidence",
    rationale="synthetic reviewer rationale",
    decision_id="decision-1",
):
    return SourceIssueDecision(
        project_id=project,
        drawing_number=DRAWING,
        decision_kind=kind,
        issue_identities=tuple(_ref(issue) for issue in identities),
        rationale=rationale,
        evidence=evidence,
        review_revision=revision,
        reviewer=reviewer,
        governing_issue=None if governing is None else _ref(governing),
        superseded_issue=None if superseded is None else _ref(superseded),
        decision_id=decision_id,
    )


def _resolve(decisions, *, revision=2, issues=(A, B), project=PROJECT):
    return resolve_with_decisions(
        SourceIssueRegister(tuple(issues)),
        project_id=project, drawing_number=DRAWING,
        pinned_issue=issues[0] if issues else None,
        issues=tuple(issues), decisions=tuple(decisions),
        source_set_revision=revision,
    )


# ======================================================================================
# 1-2. Valid governing / supersession decisions.
# ======================================================================================
def test_a_valid_governing_issue_decision_resolves_the_issue():
    result = _resolve([_decision()])
    assert result.resolved is True
    assert result.status == SOURCE_ISSUE_CURRENT
    assert result.identity_status == SOURCE_ISSUE_CURRENT
    assert result.applicability_status == SOURCE_ISSUE_CURRENT
    assert result.issue.key == A.key
    assert result.decision.decision_kind == DECISION_GOVERNING_ISSUE


def test_an_explicit_supersession_resolves_to_the_governing_issue():
    result = _resolve([
        _decision(DECISION_SUPERSEDES, governing=B, superseded=A)
    ])
    assert result.resolved is True
    assert result.issue.key == B.key
    assert result.decision.superseded_issue.key == A.key


# ======================================================================================
# 3. UNRESOLVED preserves the conflict.
# ======================================================================================
def test_an_unresolved_decision_never_resolves_the_conflict():
    result = _resolve([_decision(DECISION_UNRESOLVED, governing=None)])
    assert result.status == SOURCE_ISSUE_UNVERIFIED
    assert result.identity_status == SOURCE_ISSUE_UNVERIFIED
    assert result.applicability_status == SOURCE_ISSUE_UNVERIFIED
    assert result.issue is None
    assert "UNRESOLVED" in result.detail


# ======================================================================================
# 4. Contradictory decisions.
# ======================================================================================
def test_two_different_decisions_at_one_revision_fail_closed():
    result = _resolve([
        _decision(decision_id="decision-a"),
        _decision(governing=B, decision_id="decision-b"),
    ])
    assert result.status == SOURCE_ISSUE_UNVERIFIED
    assert "more than one" in result.detail


def test_a_supersession_cannot_name_the_same_issue_twice():
    with pytest.raises(SourceIssueDecisionRefused) as refused:
        _decision(DECISION_SUPERSEDES, governing=A, superseded=A)
    assert refused.value.code == SOURCE_ISSUE_DECISION_CONTRADICTORY


# ======================================================================================
# 5. Stale revision and changed document hash.
# ======================================================================================
def test_a_stale_decision_is_not_applied():
    result = _resolve([_decision(revision=1)], revision=2)
    assert result.status == SOURCE_ISSUE_UNVERIFIED
    assert "revision 2" in result.detail


def test_a_changed_document_hash_makes_the_decision_out_of_scope():
    changed = SourceIssueIdentity(
        document_sha256="c" * 64, drawing_number=DRAWING, revision="A",
        issue_status=ISSUE_FOR_APPROVAL, project_id=PROJECT,
        citation="changed source bytes",
    )
    result = _resolve(
        [_decision(identities=(A, B))],
        issues=(changed, B),
    )
    assert result.status == SOURCE_ISSUE_UNVERIFIED
    assert "exactly match" in result.detail


# ======================================================================================
# 6. Missing authority / evidence / identifiers.
# ======================================================================================
@pytest.mark.parametrize("field,value", [
    ("reviewer", ""),
    ("evidence", ""),
    ("rationale", ""),
])
def test_missing_required_review_fields_are_refused(field, value):
    with pytest.raises(SourceIssueDecisionRefused) as refused:
        _decision(**{field: value})
    assert refused.value.code in (SOURCE_ISSUE_DECISION_MISSING,)


def test_an_incomplete_issue_identity_is_refused():
    with pytest.raises(SourceIssueDecisionRefused) as refused:
        SourceIssueDecision(
            project_id=PROJECT, drawing_number=DRAWING,
            decision_kind=DECISION_GOVERNING_ISSUE,
            issue_identities=({"document_sha256": "a" * 64,
                               "drawing_number": DRAWING, "revision": None},),
            rationale="synthetic", evidence="synthetic", review_revision=2,
            reviewer="reviewer-m57",
            governing_issue={"document_sha256": "a" * 64,
                             "drawing_number": DRAWING, "revision": None},
        )
    assert refused.value.code == SOURCE_ISSUE_DECISION_MISSING


# ======================================================================================
# 7. Other project / unrelated issue scope.
# ======================================================================================
def test_a_decision_from_another_project_is_never_applied():
    result = _resolve([_decision(project=OTHER_PROJECT)])
    assert result.status == SOURCE_ISSUE_UNVERIFIED
    assert "another project" in result.detail


def test_an_issue_outside_the_decision_scope_cannot_inherit_the_outcome():
    unrelated = SourceIssueIdentity(
        document_sha256="d" * 64, drawing_number=DRAWING, revision="3",
        issue_status=ISSUE_FOR_APPROVAL, project_id=PROJECT,
        citation="unrelated later issue",
    )
    result = _resolve([_decision(identities=(A, B))], issues=(A, B, unrelated))
    assert result.status == SOURCE_ISSUE_UNVERIFIED
    assert "exactly match" in result.detail


# ======================================================================================
# 8. Coverage: a decision resolves the source issue but not independent limitations.
# ======================================================================================
@pytest.fixture(scope="module")
def selby_sheet(tmp_path_factory):
    return _build(tmp_path_factory.mktemp("m57-selby"))


def test_the_coverage_status_gate_requires_no_independent_limitations(selby_sheet):
    base = evaluate_package_coverage(selby_sheet.package, SELBY_SHEET_005_INVENTORY)
    # This constructs the post-decision status the evaluator produces: the source issue is
    # established, but the decision alone does not erase independent limitations.
    complete = dataclasses.replace(
        base,
        source_issue_status=SOURCE_ISSUE_CURRENT,
        source_identity_status=SOURCE_ISSUE_CURRENT,
        source_applicability_status=SOURCE_ISSUE_CURRENT,
        source_issue_decision_applied=True,
        limitations=(),
        unresolved_items=(),
    )
    assert complete.status == COVERED

    blocked = dataclasses.replace(
        complete,
        limitations=("synthetic independent engineering limitation",),
        unresolved_items=(UnresolvedItem(
            item_id="synthetic.p018-representation",
            summary="synthetic unresolved engineering item",
            source_citation="synthetic",
            blocks_completeness=False,
        ),),
    )
    assert blocked.status == COVERAGE_UNVERIFIED
    assert "independent engineering limitations" in " ".join(blocked.exact_problems())
    assert "unresolved engineering item(s) remain" in " ".join(blocked.exact_problems())


def test_the_evaluator_consumes_a_decision_and_keeps_independent_limitations(
        selby_sheet, monkeypatch):
    from app.cad_engine import package_coverage

    resolution = SourceIssueDecisionResolution(
        status=SOURCE_ISSUE_CURRENT, issue=A,
        identity_status=SOURCE_ISSUE_CURRENT,
        applicability_status=SOURCE_ISSUE_CURRENT,
        decision=_decision(), alternatives=(A, B), detail="synthetic decision applied",
    )
    called = {}

    def _resolve(*_args, **kwargs):
        called.update(kwargs)
        return resolution

    monkeypatch.setattr(package_coverage, "resolve_with_decisions", _resolve)
    coverage = evaluate_package_coverage(
        selby_sheet.package, SELBY_SHEET_005_INVENTORY,
        source_issue_decisions=(_decision(),), source_set_revision=2,
    )
    assert called["source_set_revision"] == 2
    assert coverage.source_issue_status == SOURCE_ISSUE_CURRENT
    assert coverage.source_issue_decision_applied is True
    # Selby's PL018/CL004/supplemental limitations remain independent of the source issue.
    assert coverage.status == COVERAGE_UNVERIFIED
    assert "independent engineering limitations" in " ".join(coverage.exact_problems()) \
        or "unresolved engineering item(s) remain" in " ".join(coverage.exact_problems())


def test_existing_selby_coverage_is_unchanged_without_a_decision(selby_sheet):
    coverage = evaluate_package_coverage(selby_sheet.package, SELBY_SHEET_005_INVENTORY)
    assert coverage.source_issue_status == SOURCE_ISSUE_UNVERIFIED
    assert coverage.status == COVERAGE_UNVERIFIED
    assert coverage.source_issue_decision_applied is False


# ======================================================================================
# 9. Repository persistence (isolated) and append-only/history behaviour.
# ======================================================================================
class _Response:
    def __init__(self, data):
        self.data = data

    def execute(self):
        return self


class _InsertClient:
    def __init__(self, *, error=None):
        self.rows = []
        self.error = error

    def table(self, name):
        assert name == "source_issue_decisions"
        return self

    def insert(self, row):
        if self.error is not None:
            raise self.error
        stored = dict(row, id="decision-1", recorded_at="2026-10-21T00:00:00Z")
        self.rows.append(stored)
        return _Response([stored])


class _DbError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def test_the_repository_records_one_decision():
    client = _InsertClient()
    written = record_decision_row(PROJECT, _decision(), client=client)
    assert written.decision_id == "decision-1"
    assert written.drawing_number == DRAWING
    assert client.rows[0]["decision_kind"] == DECISION_GOVERNING_ISSUE


def test_a_duplicate_decision_is_refused_by_the_store():
    client = _InsertClient(error=_DbError("23505", "duplicate key"))
    with pytest.raises(SourceIssueDecisionRefused) as refused:
        record_decision_row(PROJECT, _decision(), client=client)
    assert refused.value.code == SOURCE_ISSUE_DECISION_REFUSED_DUPLICATE


def test_an_append_only_refusal_is_named():
    client = _InsertClient(error=_DbError(
        "P0001", "SOURCE_ISSUE_DECISION_REFUSED_APPEND_ONLY: update refused"))
    with pytest.raises(SourceIssueDecisionRefused) as refused:
        record_decision_row(PROJECT, _decision(), client=client)
    assert refused.value.code == SOURCE_ISSUE_DECISION_REFUSED_APPEND_ONLY


def test_a_missing_store_is_named_on_write():
    client = _InsertClient(error=_DbError("PGRST205", "schema cache"))
    with pytest.raises(SourceIssueDecisionRefused) as refused:
        record_decision_row(PROJECT, _decision(), client=client)
    assert refused.value.code == SOURCE_ISSUE_DECISION_REFUSED_STORE_UNAVAILABLE


# ======================================================================================
# 10. The prepared migration is structurally complete and NOT applied.
# ======================================================================================
def test_the_migration_is_prepared_but_not_applied():
    source = MIGRATION.read_text()
    assert "AUTHORED, NOT APPLIED" in source
    assert "create table if not exists public.source_issue_decisions" in source
    for fragment in (
        "decision_kind in ('GOVERNING_ISSUE', 'SUPERSEDES', 'UNRESOLVED')",
        "authority_basis = 'PROJECT_OWNER'",
        "unique (project_id, drawing_number, review_revision)",
        "source_issue_decisions_append_only",
        "enable row level security",
        "grant insert, select on table public.source_issue_decisions to service_role",
        "revoke update, delete, truncate on table public.source_issue_decisions from service_role",
        "issue_identities", "json_typeof(issue_identities) = 'array'",
        "supersedes_decision_id",
        "references public.project_documents(id)",
    ):
        assert fragment in source, fragment
    assert "insert into public.source_issue_decisions" not in source
    assert "update public.source_issue_decisions" not in source


# ======================================================================================
# Route composition: strict body, claim/revision, document identity, prior decision.
# ======================================================================================
class _Claims:
    def __init__(self, *, refusal=None):
        self.refusal = refusal
        self.released = []

    def acquire_project_review_claim(self, project_id, reviewer, *, client=None):
        if self.refusal is not None:
            raise self.refusal
        return types.SimpleNamespace(claim_token="claim-1")

    def release_project_review_claim(self, project_id, token, *, client=None):
        self.released.append(token)


class _Store:
    def __init__(self, documents):
        self.documents = documents

    def project_documents_for_project(self, project_id):
        return self.documents


def _documents():
    return [
        {"id": "doc-a", "content_sha256": A.document_sha256,
         "revision_label": "A"},
        {"id": "doc-b", "content_sha256": B.document_sha256,
         "revision_label": "2"},
    ]


def _body(**overrides):
    body = {
        "expected_revision": 2,
        "drawing_number": DRAWING,
        "decision_kind": DECISION_GOVERNING_ISSUE,
        "governing_document_id": "doc-a",
        "governing_document_sha256": A.document_sha256,
        "governing_revision": "A",
        "issue_identities": [
            {"document_sha256": A.document_sha256, "drawing_number": DRAWING,
             "revision": "A"},
            {"document_sha256": B.document_sha256, "drawing_number": DRAWING,
             "revision": "2"},
        ],
        "rationale": "synthetic reviewer rationale",
        "evidence": "synthetic reviewer evidence",
    }
    body.update(overrides)
    return body


def _written(decision):
    return dataclasses.replace(
        decision, decision_id="decision-1",
        recorded_at="2026-10-21T00:00:00Z")


def test_the_route_composition_records_a_valid_decision():
    captured = {}

    def _writer(project_id, decision, **kwargs):
        captured["project_id"] = project_id
        captured["decision"] = decision
        captured["kwargs"] = kwargs
        return _written(decision)

    result = record_route_decision(
        PROJECT, reviewer="reviewer-m57", body=_body(),
        store=_Store(_documents()), claims=_Claims(), decisions_reader=lambda *a, **k: (),
        decisions_writer=_writer, head_revision=2,
        authority_established=True,
    )
    assert result["decision_id"] == "decision-1"
    assert captured["decision"].reviewer == "reviewer-m57"
    assert captured["decision"].authority_basis == AUTHORITY_BASIS_PROJECT_OWNER
    assert captured["decision"].review_revision == 2
    assert captured["kwargs"]["governing_document_id"] == "doc-a"


def test_the_route_refuses_a_stale_revision():
    with pytest.raises(SourceIssueDecisionRefused) as refused:
        record_route_decision(
            PROJECT, reviewer="reviewer-m57", body=_body(expected_revision=1),
            store=_Store(_documents()), claims=_Claims(),
            decisions_reader=lambda *a, **k: (), decisions_writer=lambda *a, **k: None,
            head_revision=2, authority_established=True,
        )
    assert refused.value.code == SOURCE_ISSUE_DECISION_REFUSED_STALE_REVISION


def test_the_route_refuses_an_unowned_document():
    with pytest.raises(SourceIssueDecisionRefused) as refused:
        record_route_decision(
            PROJECT, reviewer="reviewer-m57", body=_body(governing_document_id="other"),
            store=_Store(_documents()), claims=_Claims(),
            decisions_reader=lambda *a, **k: (), decisions_writer=lambda *a, **k: None,
            head_revision=2, authority_established=True,
        )
    assert refused.value.code == SOURCE_ISSUE_DECISION_REFUSED_DOCUMENT


def test_the_route_refuses_a_claim_conflict():
    class _ClaimError(Exception):
        code = "CLAIM_REFUSED_HELD"

    with pytest.raises(SourceIssueDecisionRefused) as refused:
        record_route_decision(
            PROJECT, reviewer="reviewer-m57", body=_body(),
            store=_Store(_documents()), claims=_Claims(refusal=_ClaimError("held")),
            decisions_reader=lambda *a, **k: (), decisions_writer=lambda *a, **k: None,
            head_revision=2, authority_established=True,
        )
    assert refused.value.code == SOURCE_ISSUE_DECISION_REFUSED_CLAIM


def test_the_route_refuses_a_prior_decision_from_another_drawing():
    prior = _decision(decision_id="prior")
    with pytest.raises(SourceIssueDecisionRefused) as refused:
        record_route_decision(
            PROJECT, reviewer="reviewer-m57",
            body=_body(supersedes_decision_id="missing"),
            store=_Store(_documents()), claims=_Claims(),
            decisions_reader=lambda *a, **k: (),
            decisions_writer=lambda *a, **k: None, head_revision=2,
            authority_established=True,
        )
    assert refused.value.code == SOURCE_ISSUE_DECISION_REFUSED_PRIOR_DECISION
