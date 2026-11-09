"""M66F — the member-scoped, explicitly superseded, catalogue-bound section decision.

The tests are isolated: no database, no migration application, no live catalogue. The tiny
PDF integration reuses the existing M66C source-backed fixture so the artifact check is
exercised against a real generated sheet rather than a fabricated text expectation.
"""
from __future__ import annotations

import copy
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.cad_engine.drawing_dispatch import (
    DrawingDispatchResult,
    SinglePartArtifactExpectation,
)
from app.cad_engine.drawing_output_verification import (
    CHECK_SECTION_DECISION_BINDING,
    CHECK_FAILED,
    CHECK_NOT_VERIFIABLE_FROM_ARTIFACT,
    CHECK_PASSED,
    verify_drawing_artifact,
)
from app.cad_engine.member_section_identities import (
    DECISION_CONTRACT_VERSION_SCOPED,
    SECTION_IDENTITY_REFUSED_AMBIGUOUS_DECISION,
    SECTION_IDENTITY_REFUSED_CATALOGUE_CHANGED,
    SECTION_IDENTITY_REFUSED_TOKEN_MISMATCH,
    MemberSectionDecision,
    SectionIdentityRefused,
    catalogue_binding,
    catalogue_geometry_missing,
    governing_decisions,
    project_section_identities,
    validate_supersession,
)
from app.cad_engine.section_decision_freshness import (
    SECTION_OUTPUT_FRESH,
    SECTION_OUTPUT_NOT_APPLICABLE,
    SECTION_OUTPUT_STALE,
    SECTION_OUTPUT_UNVERIFIABLE,
    assess_section_output,
)
from app.engineering_data.member_section_decision_repository import (
    MEMBER_DECISION_REFUSED_STORE_UNAVAILABLE,
    MemberDecisionRefused,
    record_member_section_decision,
)
from app.engineering_data.section_matcher import RESOLUTION_EXACT, SectionMatch
from app.production_member_identities import (
    REFUSED_CATALOGUE_GEOMETRY_MISSING,
    REFUSED_DRAWING_NOT_OWNED,
    REFUSED_DRAWING_REVISION_MISMATCH,
    REFUSED_MEMBER_NOT_SELECTED,
    REFUSED_SOURCE_CONTEXT_UNAVAILABLE,
    REFUSED_SOURCE_TOKEN_MISMATCH,
    REFUSED_SUPERSESSION_CROSS_MEMBER,
    REFUSED_SUPERSESSION_DUPLICATE,
    REFUSED_SUPERSESSION_NOT_GOVERNING,
    REFUSED_SUPERSESSION_REQUIRED,
    REFUSED_SUPERSESSION_UNKNOWN,
    INPUT_REFUSED_SERVER_OWNED_FIELD,
    MemberIdentityRefused,
    record_member_identity,
)
from tests.test_real_world_m66c_uc_supplier_evidence import (
    FIXED_DATE,
    FIXTURE_MARKING,
    _build_250uc73,
)
from app.drawing_generator.interface import generate_fabrication_drawing_pdf
from tests.data.uc_supplier_sections import fixture_catalogue

PROJECT = "M66F-PROJECT"
REVISION = 0

ROW_250 = {
    "name": "250UC72.9", "family": "UC", "depth": 254.0,
    "flange_width": 254.0, "flange_thickness": 14.2,
    "web_thickness": 8.6, "weight_per_metre": 72.9,
}
ROW_250_64 = {**ROW_250, "web_thickness": 8.64}
ROW_WEIGHT_ONLY = {
    "name": "200UC46.2", "family": "UC", "weight_per_metre": 46.2,
}
BINDING_86 = catalogue_binding(ROW_250)
BINDING_864 = catalogue_binding(ROW_250_64)


class _Catalogue:
    def __init__(self, rows=None):
        self.rows = {
            "250UC72.9": copy.deepcopy(ROW_250),
            "200UC46.2": copy.deepcopy(ROW_WEIGHT_ONLY),
        }
        if rows:
            self.rows.update(copy.deepcopy(rows))
        self.catalogue_version = None
        self.reference_identity = None

    def resolve(self, token):
        asked = str(token).strip()
        row = self.rows.get(asked)
        return SectionMatch(
            drawing_token=asked, drawing_token_raw=asked,
            catalogue_row=copy.deepcopy(row) if row is not None else None,
            resolution=RESOLUTION_EXACT if row is not None else "NONE",
        )


class _Claims:
    def acquire_project_review_claim(self, project_id, holder, *, client=None):
        return SimpleNamespace(claim_token="claim")

    def release_project_review_claim(self, project_id, claim_token, *, client=None):
        return None


class _Decisions:
    """The real append-only shape, held in memory for the focused route tests."""

    def __init__(self):
        self.rows: list[dict] = []
        self._next = 1

    def member_section_decisions_for_project(self, project_id, **kwargs):
        return copy.deepcopy(self.rows)

    def __call__(self, project_id, **kwargs):
        row = {
            "id": f"decision-{self._next}",
            "project_id": project_id,
            **{key: value for key, value in kwargs.items() if key != "client"},
            "recorded_at": f"2026-10-20T00:00:{self._next:02d}+00:00",
        }
        self._next += 1
        self.rows.append(row)
        return copy.deepcopy(row)


class _Store:
    def __init__(self, *, duplicate=True, drawing_revision="2"):
        self.decisions = _Decisions()
        self.drawing_revision = drawing_revision
        self.members = [
            {
                "id": "member-1", "project_id": PROJECT, "mark": "001",
                "section_name": None, "section_name_raw": "250UC73",
                "section_family": "UC", "length_mm": 5402.0, "quantity": 1,
                "review_status": "extracted", "source_drawing_id": "drawing-1",
                "source_page": 1, "created_at": "2026-10-15T18:18:33+00:00",
            },
            {
                "id": "member-8", "project_id": PROJECT, "mark": "008",
                "section_name": None, "section_name_raw": "250UC73",
                "section_family": "UC", "length_mm": 5402.0, "quantity": 1,
                "review_status": "extracted", "source_drawing_id": "drawing-1",
                "source_page": 1, "created_at": "2026-10-15T18:18:34+00:00",
            },
            {
                "id": "member-other", "project_id": PROJECT, "mark": "009",
                "section_name": None, "section_name_raw": "250UC73",
                "section_family": "UC", "length_mm": 5402.0, "quantity": 1,
                "review_status": "extracted", "source_drawing_id": "drawing-other",
                "source_page": 1, "created_at": "2026-10-15T18:18:35+00:00",
            },
            {
                "id": "member-no-source", "project_id": PROJECT, "mark": "010",
                "section_name": None, "section_name_raw": "250UC73",
                "section_family": "UC", "length_mm": 5402.0, "quantity": 1,
                "review_status": "extracted", "source_drawing_id": None,
                "source_page": 1, "created_at": "2026-10-15T18:18:36+00:00",
            },
        ]
        if duplicate:
            self.members.insert(1, {
                "id": "member-2", "project_id": PROJECT, "mark": "001",
                "section_name": None, "section_name_raw": "250UC73",
                "section_family": "UC", "length_mm": 5402.0, "quantity": 1,
                "review_status": "extracted", "source_drawing_id": "drawing-2",
                "source_page": 1, "created_at": "2026-10-15T19:17:45+00:00",
            })

    def member_decision_context_rows_for_project(self, project_id):
        return copy.deepcopy(self.members)

    def member_rows_for_project(self, project_id):
        return copy.deepcopy(self.members)

    def drawing_by_id(self, drawing_id):
        rows = {
            "drawing-1": {
                "id": "drawing-1", "drawing_set_id": "set-1",
                "document_id": "doc-1", "drawing_number": "001",
                "revision": self.drawing_revision, "file_name": "FABS.pdf",
            },
            "drawing-2": {
                "id": "drawing-2", "drawing_set_id": "set-1",
                "document_id": "doc-1", "drawing_number": "001",
                "revision": self.drawing_revision, "file_name": "FABS.pdf",
            },
            "drawing-other": {
                "id": "drawing-other", "drawing_set_id": "set-other",
                "document_id": "doc-1", "drawing_number": "001",
                "revision": self.drawing_revision, "file_name": "OTHER.pdf",
            },
        }
        return rows.get(drawing_id)

    def drawing_sets_for_project(self, project_id):
        return [{"id": "set-1"}]

    def project_documents_for_project(self, project_id):
        return [{"id": "doc-1"}]

    def member_section_decisions_for_project(self, project_id, **kwargs):
        return self.decisions.member_section_decisions_for_project(project_id)


def _body(**overrides):
    body = {
        "expected_revision": REVISION,
        "member_id": "member-1",
        "member_mark": "001",
        "drawing_token": "250UC73",
        "decision_kind": "RESOLVED_HUMAN",
        "resolved_section_name": "250UC72.9",
        "rationale": "source-backed identity correspondence; not dimensional approval",
    }
    body.update(overrides)
    return body


def _record(body, *, store=None, catalogue=None):
    store = store or _Store()
    try:
        return record_member_identity(
            PROJECT, reviewer="reviewer-1", body=body, store=store,
            catalogue=catalogue or _Catalogue(), claims=_Claims(),
            decisions=store.decisions, head_revision=REVISION, client=object(),
        )
    finally:
        # The test returns the decision row, not the store; callers that need the store
        # read it through the object they supplied.
        pass


def _refusal(body, *, store=None, catalogue=None):
    with pytest.raises(MemberIdentityRefused) as caught:
        _record(body, store=store, catalogue=catalogue)
    return caught.value.code


def _member_rows(store, *ids):
    return {
        row["mark"]: copy.deepcopy(row)
        for row in store.members if row["id"] in ids
    }


# ======================================================================================
# 1. Unambiguous member scope.
# ======================================================================================
def test_two_members_sharing_one_mark_are_not_interchangeable():
    store = _Store(duplicate=True)
    first = _record(_body(), store=store)
    assert first["member_id"] == "member-1"

    assert _refusal(
        _body(member_id="member-2"), store=_Store(duplicate=True),
    ) == REFUSED_MEMBER_NOT_SELECTED


def test_a_decision_for_a_non_selected_duplicate_cannot_resolve_the_selected_row():
    store = _Store(duplicate=True)
    decision = MemberSectionDecision(
        member_mark="001", drawing_token="250UC73",
        decision_kind="RESOLVED_HUMAN", rationale="why",
        review_revision=0, reviewer="r", resolved_section_name="250UC72.9",
        member_id="member-2", decision_sequence=1,
        decision_contract_version=DECISION_CONTRACT_VERSION_SCOPED,
        catalogue_binding=BINDING_86, project_id=PROJECT,
    )
    rows = _member_rows(store, "member-1")
    projected, applied = project_section_identities(rows, (decision,))
    assert projected["001"]["section_name"] is None
    assert applied == ()


def test_wrong_raw_source_token_is_refused():
    # A whitespace-only difference is normalised away; a different token is not.
    assert _refusal(_body(drawing_token="250UC72.9"), store=_Store()) == \
        REFUSED_SOURCE_TOKEN_MISMATCH


def test_wrong_drawing_revision_is_refused():
    assert _refusal(_body(drawing_revision="1"), store=_Store()) == \
        REFUSED_DRAWING_REVISION_MISMATCH


def test_a_drawing_of_another_project_is_refused():
    assert _refusal(
        _body(member_id="member-other", member_mark="009"), store=_Store(),
    ) == REFUSED_DRAWING_NOT_OWNED


def test_missing_source_context_is_refused():
    assert _refusal(
        _body(member_id="member-no-source", member_mark="010"), store=_Store(),
    ) == REFUSED_SOURCE_CONTEXT_UNAVAILABLE


def test_missing_catalogue_geometry_is_refused():
    assert _refusal(
        _body(resolved_section_name="200UC46.2"), store=_Store(),
        catalogue=_Catalogue(),
    ) == REFUSED_CATALOGUE_GEOMETRY_MISSING


# ======================================================================================
# 2. First decision, supersession, history.
# ======================================================================================
def test_first_decision_then_valid_correction_preserves_history():
    store = _Store()
    first = _record(_body(), store=store)
    assert first["decision_sequence"] == 1
    assert first["supersedes_decision_id"] is None

    second = _record(
        _body(
            resolved_section_name="250UC72.9",
            supersedes_decision_id=first["id"],
        ),
        store=store,
    )
    assert second["decision_sequence"] == 2
    assert second["supersedes_decision_id"] == first["id"]
    assert len(store.decisions.rows) == 2
    assert store.decisions.rows[0]["resolved_section_name"] == "250UC72.9"
    assert store.decisions.rows[1]["id"] != store.decisions.rows[0]["id"]

    by_member, _ = governing_decisions(
        tuple(
            MemberSectionDecision(
                **{
                    "member_mark": row["member_mark"],
                    "drawing_token": row["drawing_token"],
                    "decision_kind": row["decision_kind"],
                    "rationale": row["rationale"],
                    "review_revision": row["review_revision"],
                    "reviewer": row["reviewer"],
                    "resolved_section_name": row.get("resolved_section_name"),
                    "member_id": row.get("member_id"),
                    "decision_sequence": row.get("decision_sequence") or 1,
                    "supersedes_decision_id": row.get("supersedes_decision_id"),
                    "catalogue_binding": row.get("catalogue_binding"),
                    "decision_contract_version": row.get("decision_contract_version") or 1,
                    "project_id": row.get("project_id"),
                    "decision_id": row.get("id"),
                }
            )
            for row in store.decisions.rows
        )
    )
    assert by_member["member-1"].decision_sequence == 2


def test_a_second_decision_without_supersession_is_refused():
    store = _Store()
    _record(_body(), store=store)
    assert _refusal(_body(), store=store) == REFUSED_SUPERSESSION_REQUIRED


def test_cross_member_supersession_is_refused():
    store = _Store()
    first = _record(_body(), store=store)
    assert _refusal(
        _body(member_id="member-8", member_mark="008",
              supersedes_decision_id=first["id"]),
        store=store,
    ) == REFUSED_SUPERSESSION_CROSS_MEMBER


def test_unknown_supersession_is_refused():
    assert _refusal(
        _body(supersedes_decision_id="not-recorded"), store=_Store(),
    ) == REFUSED_SUPERSESSION_UNKNOWN


def test_superseding_a_non_governing_decision_is_refused():
    store = _Store()
    first = _record(_body(), store=store)
    # A malformed history: a second decision at sequence 2 that does NOT supersede the
    # first. The route did not create this; the store is used to prove the guard.
    store.decisions.rows.append({
        **store.decisions.rows[0],
        "id": "decision-malformed", "decision_sequence": 2,
        "supersedes_decision_id": None,
        "recorded_at": "2026-10-20T00:00:59+00:00",
    })
    assert _refusal(
        _body(supersedes_decision_id=first["id"]), store=store,
    ) == REFUSED_SUPERSESSION_NOT_GOVERNING


def test_a_second_correction_of_the_same_prior_is_refused():
    store = _Store()
    first = _record(_body(), store=store)
    _record(_body(supersedes_decision_id=first["id"]), store=store)
    assert _refusal(
        _body(supersedes_decision_id=first["id"]), store=store,
    ) == REFUSED_SUPERSESSION_DUPLICATE


def test_a_stored_cycle_is_refused_by_the_pure_guard():
    rows = [
        {
            "member_mark": "001", "drawing_token": "250UC73",
            "decision_kind": "RESOLVED_HUMAN", "rationale": "why",
            "review_revision": 0, "reviewer": "r", "member_id": "member-1",
            "decision_id": "a", "decision_sequence": 2, "project_id": PROJECT,
            "supersedes_decision_id": "b", "resolved_section_name": "250UC72.9",
            "catalogue_binding": BINDING_86,
        },
        {
            "member_mark": "001", "drawing_token": "250UC73",
            "decision_kind": "RESOLVED_HUMAN", "rationale": "why",
            "review_revision": 0, "reviewer": "r", "member_id": "member-1",
            "decision_id": "b", "decision_sequence": 1, "project_id": PROJECT,
            "supersedes_decision_id": "a", "resolved_section_name": "250UC72.9",
            "catalogue_binding": BINDING_86,
        },
    ]
    existing = tuple(MemberSectionDecision(**row) for row in rows)
    new = MemberSectionDecision(
        member_mark="001", drawing_token="250UC73",
        decision_kind="RESOLVED_HUMAN", rationale="why",
        review_revision=0, reviewer="r", resolved_section_name="250UC72.9",
        member_id="member-1", decision_sequence=3, project_id=PROJECT,
        supersedes_decision_id="a", catalogue_binding=BINDING_86,
    )
    with pytest.raises(ValueError, match="cycle"):
        validate_supersession(new_decision=new, existing=existing)


# --------------------------------------------------------------------------------------
# M66G2 — the governing-prior rule for legacy and mixed histories. These are the
# application semantics the SQL guard must reproduce; the disposable PostgreSQL run in
# M66G2 proves the database refuses the same rows.
# --------------------------------------------------------------------------------------
def _legacy(revision, *, decision_id):
    return MemberSectionDecision(
        member_mark="005", drawing_token="310UB40", decision_kind="UNRESOLVED",
        rationale=f"legacy revision {revision}", review_revision=revision,
        reviewer="legacy-reviewer", member_id=None, decision_id=decision_id,
        decision_sequence=1, project_id=PROJECT,
    )


def _scoped(sequence, *, decision_id, supersedes=None, revision=0):
    return MemberSectionDecision(
        member_mark="005", drawing_token="310UB40",
        decision_kind="RESOLVED_HUMAN", rationale="scoped decision",
        resolved_section_name="250UC72.9", review_revision=revision,
        reviewer="reviewer-1", member_id="member-1",
        source_drawing_id="drawing-1", decision_id=decision_id,
        decision_sequence=sequence, supersedes_decision_id=supersedes,
        catalogue_binding=BINDING_86, decision_contract_version=2,
        project_id=PROJECT,
    )


def test_an_older_legacy_revision_cannot_be_superseded_when_a_newer_one_governs():
    older = _legacy(0, decision_id="legacy-0")
    newer = _legacy(1, decision_id="legacy-1")
    correction = _scoped(2, decision_id="new", supersedes="legacy-0")

    with pytest.raises(ValueError, match="not the governing decision"):
        validate_supersession(
            new_decision=correction, existing=(older, newer))


def test_the_governing_legacy_revision_can_be_superseded():
    older = _legacy(0, decision_id="legacy-0")
    newer = _legacy(1, decision_id="legacy-1")
    correction = _scoped(2, decision_id="new", supersedes="legacy-1")

    # No exception: the newer revision is the governing legacy row and sequence 2 is next.
    validate_supersession(
        new_decision=correction, existing=(older, newer))


def test_a_scoped_decision_for_the_member_governs_over_a_legacy_row_for_the_mark():
    scoped = _scoped(1, decision_id="scoped-1")
    legacy_newer_revision = _legacy(5, decision_id="legacy-5")
    correction = _scoped(2, decision_id="new", supersedes="legacy-5")

    with pytest.raises(ValueError, match="not the governing decision"):
        validate_supersession(
            new_decision=correction,
            existing=(scoped, legacy_newer_revision))


def test_the_scoped_decision_still_governs_over_a_legacy_row_for_the_mark():
    scoped = _scoped(1, decision_id="scoped-1")
    legacy_newer_revision = _legacy(5, decision_id="legacy-5")
    correction = _scoped(2, decision_id="new", supersedes="scoped-1")

    # The member has its own scoped row; that row governs and a correction of it is legal.
    validate_supersession(
        new_decision=correction,
        existing=(scoped, legacy_newer_revision))


def test_two_decisions_with_the_same_ordering_key_are_ambiguous():
    first = _scoped(1, decision_id="a")
    second = _scoped(1, decision_id="b")
    # The database's member-scoped unique key makes this history unreachable; the pure
    # guard still refuses it rather than choosing one.
    with pytest.raises(SectionIdentityRefused) as caught:
        governing_decisions((first, second))
    assert caught.value.code == SECTION_IDENTITY_REFUSED_AMBIGUOUS_DECISION


# ======================================================================================
# 3. Catalogue binding and changed catalogue data.
# ======================================================================================
def test_catalogue_change_after_the_decision_refuses_application():
    store = _Store()
    _record(_body(), store=store)
    changed = _Catalogue(rows={"250UC72.9": ROW_250_64})
    rows = _member_rows(store, "member-1")
    from app.production_review.project_workflow_reconstruction import (
        _apply_section_identities,
    )

    with pytest.raises(SectionIdentityRefused) as caught:
        _apply_section_identities(
            store, PROJECT, rows, section_matcher=changed)
    assert caught.value.code == SECTION_IDENTITY_REFUSED_CATALOGUE_CHANGED


def test_changed_member_token_refuses_application():
    store = _Store()
    _record(_body(), store=store)
    rows = _member_rows(store, "member-1")
    rows["001"]["section_name_raw"] = "250UC89.5"
    from app.production_review.project_workflow_reconstruction import (
        _apply_section_identities,
    )

    with pytest.raises(SectionIdentityRefused) as caught:
        _apply_section_identities(
            store, PROJECT, rows, section_matcher=_Catalogue())
    assert caught.value.code == SECTION_IDENTITY_REFUSED_TOKEN_MISMATCH


def test_changed_drawing_revision_refuses_application():
    store = _Store()
    _record(_body(), store=store)
    changed = _Store(drawing_revision="3")
    changed.decisions = store.decisions
    rows = _member_rows(changed, "member-1")
    from app.production_review.project_workflow_reconstruction import (
        _apply_section_identities,
    )

    with pytest.raises(SectionIdentityRefused) as caught:
        _apply_section_identities(
            changed, PROJECT, rows, section_matcher=_Catalogue())
    assert caught.value.code == "SECTION_IDENTITY_REFUSED_DRAWING_MISMATCH"


def test_catalogue_binding_records_every_relevant_field_and_a_digest():
    binding = catalogue_binding(ROW_250)
    assert binding["name"] == "250UC72.9"
    assert binding["family"] == "UC"
    assert binding["geometry"]["web_thickness"] == 8.6
    assert binding["weight_per_metre"] == 72.9
    assert len(binding["digest"]) == 64
    assert binding["digest"] != catalogue_binding(ROW_250_64)["digest"]


def test_missing_catalogue_geometry_is_reported_by_family():
    assert catalogue_geometry_missing(ROW_WEIGHT_ONLY) == (
        "depth", "flange_width", "flange_thickness", "web_thickness")


# ======================================================================================
# 4. Artifact freshness and verification.
# ======================================================================================
def _decision(binding):
    return MemberSectionDecision(
        member_mark="001", drawing_token="250UC73",
        decision_kind="RESOLVED_HUMAN", rationale="why",
        review_revision=0, reviewer="r", resolved_section_name="250UC72.9",
        member_id="member-1", decision_sequence=1,
        catalogue_binding=binding, project_id=PROJECT,
    )


def test_freshness_contract_is_explicit():
    decision = _decision(BINDING_86)
    assert assess_section_output(
        recorded_binding=BINDING_86, decision=decision).status == SECTION_OUTPUT_FRESH
    assert assess_section_output(
        recorded_binding=BINDING_864, decision=decision).status == SECTION_OUTPUT_STALE
    assert assess_section_output(
        recorded_binding=None, decision=decision).status == SECTION_OUTPUT_UNVERIFIABLE
    assert assess_section_output(
        recorded_binding=None, decision=None).status == SECTION_OUTPUT_NOT_APPLICABLE


def test_a_stale_part_binding_fails_verification_until_revalidated(tmp_path):
    row, _validated, geometry = _build_250uc73()
    part = tmp_path / "part.pdf"
    primary = tmp_path / "primary.pdf"
    generate_fabrication_drawing_pdf(
        geometry, part, quantity=1, material=row["grade"], date=FIXED_DATE,
        section_properties=dict(fixture_catalogue()["250UC73"]),
        source_references=("FABS 001 page 1",), pilot_marking=FIXTURE_MARKING,
    )
    shutil.copy(part, primary)
    expectation = SinglePartArtifactExpectation(
        path=part, piece_mark="001", section="250UC73", length_mm=5402, quantity=1,
        member_id="member-1", section_decision_binding=dict(BINDING_86),
    )
    dispatch = DrawingDispatchResult(
        connection_id=None, decision="AUTO", output_status="GENERATED",
        requested_formats=("pdf",), generated_files=(primary, part), generation_error=None,
    )

    def binding_status(current):
        result = verify_drawing_artifact(
            dispatch, single_part_expectations=(expectation,),
            current_section_bindings=current,
        )
        checks = {check.code: check.status for check in result.artifacts[1].checks}
        return checks[CHECK_SECTION_DECISION_BINDING]

    assert binding_status({"member-1": BINDING_86}) == CHECK_PASSED
    assert binding_status({"member-1": BINDING_864}) == CHECK_FAILED
    assert binding_status(None) == CHECK_NOT_VERIFIABLE_FROM_ARTIFACT


# ======================================================================================
# 5. Authorization, append-only, migration, compatibility.
# ======================================================================================
def test_body_cannot_name_a_server_owned_scope_field():
    assert _refusal(_body(decision_sequence=2), store=_Store()) == \
        INPUT_REFUSED_SERVER_OWNED_FIELD
    assert _refusal(_body(member_id="member-1", source_drawing_id="drawing-1"),
                    store=_Store()) == INPUT_REFUSED_SERVER_OWNED_FIELD


class _OneRowClient:
    def __init__(self):
        self.calls = []

    def table(self, name):
        self.calls.append(("table", name))
        return self

    def insert(self, row):
        self.calls.append(("insert", row))
        return self

    def execute(self):
        row = dict(self.calls[-1][1])
        row["id"] = "decision-1"
        return SimpleNamespace(data=[row])


def test_the_repository_writes_one_insert_and_never_an_update():
    client = _OneRowClient()
    result = record_member_section_decision(
        PROJECT, member_mark="001", drawing_token="250UC73",
        decision_kind="RESOLVED_HUMAN", rationale="why", review_revision=0,
        reviewer="r", resolved_section_name="250UC72.9",
        member_id="member-1", source_drawing_id="drawing-1",
        decision_sequence=1, catalogue_binding=BINDING_86, client=client,
    )
    assert result["id"] == "decision-1"
    assert [call[0] for call in client.calls] == ["table", "insert"]
    assert client.calls[1][1]["member_id"] == "member-1"
    assert client.calls[1][1]["decision_contract_version"] == 2


def test_a_deployment_without_the_m66f_columns_refuses_with_503_not_500():
    class _Outdated(Exception):
        code = "42703"
        message = 'column "member_id" does not exist'

    class _Client:
        def table(self, name):
            return self

        def insert(self, row):
            return self

        def execute(self):
            raise _Outdated()

    with pytest.raises(MemberDecisionRefused) as caught:
        record_member_section_decision(
            PROJECT, member_mark="001", drawing_token="250UC73",
            decision_kind="RESOLVED_HUMAN", rationale="why", review_revision=0,
            reviewer="r", resolved_section_name="250UC72.9",
            member_id="member-1", source_drawing_id="drawing-1",
            decision_sequence=1, catalogue_binding=BINDING_86, client=_Client(),
        )
    assert caught.value.code == MEMBER_DECISION_REFUSED_STORE_UNAVAILABLE


def test_the_new_migration_is_forward_only_and_unapplied():
    sql = (
        Path(__file__).resolve().parent.parent / "supabase" / "migrations"
        / "20261023000000_m66f_member_section_decision_lifecycle.sql"
    ).read_text()
    assert "EXECUTION STATE: AUTHORED, NOT APPLIED" in sql
    assert "member_id uuid" in sql
    assert "supersedes_decision_id uuid" in sql
    assert "catalogue_binding jsonb" in sql
    assert "decision_sequence integer" in sql
    assert "before insert" in sql.lower()
    assert "create trigger member_section_decisions_supersession_guard" in sql
    # Its scope checks read other tables, so its reads must not depend on the caller's own
    # SELECT grants; the search_path is pinned because it is SECURITY DEFINER.
    assert "security definer" in sql.lower()
    assert "set search_path = pg_catalog, public" in sql
    # The append-only trigger/grant is not weakened by this file. Match STATEMENTS, not the
    # prose that explains they are absent.
    statements = [
        line.strip().lower() for line in sql.splitlines()
        if line.strip() and not line.strip().startswith("--")
    ]
    assert not [line for line in statements if line.startswith("grant update")]
    assert not [line for line in statements if line.startswith("grant delete")]


def test_the_guard_orders_every_partition_the_way_the_application_does():
    sql = (
        Path(__file__).resolve().parent.parent / "supabase" / "migrations"
        / "20261023000000_m66f_member_section_decision_lifecycle.sql"
    ).read_text()
    # The legacy partition must be ordered by review_revision as well as sequence; the old
    # max(decision_sequence) rule could not distinguish two legacy revisions. Comments may
    # still NAME the old rule while explaining the correction, so inspect executable lines.
    code = "\n".join(
        line for line in sql.splitlines() if not line.strip().startswith("--"))
    assert "max(decision_sequence)" not in code.lower()
    assert "s.decision_sequence desc, s.review_revision desc, s.recorded_at desc" in sql
    assert "l.decision_sequence desc, l.review_revision desc, l.recorded_at desc" in sql
    # Scoped rows are partitioned by member_id; legacy rows by mark, and only when the member
    # has no scoped row of its own.
    assert "member_id = new.member_id" in sql
    assert "member_id is null" in sql
    assert "member_mark = new.member_mark" in sql
    # Ties fail closed.
    assert "governing_count > 1" in sql


def test_the_migration_enforces_scope_and_binding_name_consistency():
    sql = (
        Path(__file__).resolve().parent.parent / "supabase" / "migrations"
        / "20261023000000_m66f_member_section_decision_lifecycle.sql"
    ).read_text()
    for code in (
        "MEMBER_DECISION_REFUSED_SCOPE_MEMBER_UNKNOWN",
        "MEMBER_DECISION_REFUSED_SCOPE_PROJECT_MISMATCH",
        "MEMBER_DECISION_REFUSED_SCOPE_MARK_MISMATCH",
        "MEMBER_DECISION_REFUSED_SCOPE_TOKEN_MISMATCH",
        "MEMBER_DECISION_REFUSED_SCOPE_DRAWING_UNKNOWN",
        "MEMBER_DECISION_REFUSED_SCOPE_DRAWING_SET_UNKNOWN",
        "MEMBER_DECISION_REFUSED_SCOPE_PROJECT_UNKNOWN",
        "MEMBER_DECISION_REFUSED_SCOPE_DOCUMENT_UNKNOWN",
    ):
        assert code in sql, code
    assert "member_section_decisions_binding_name_check" in sql
    assert "catalogue_binding->>'name' is not distinct from resolved_section_name" in sql
    # A version-1 row that CARRIES a member_id must not skip the scope checks.
    assert "new.decision_contract_version >= 2 or new.member_id is not null" in sql


def test_the_guard_derives_drawing_ownership_through_drawing_sets():
    """The live `public.drawings` table has no project_id. Ownership is one hop up through
    `drawing_sets`; a guard that reads drawings.project_id would fail at the first scoped
    insert even though the DDL applied."""
    sql = (
        Path(__file__).resolve().parent.parent / "supabase" / "migrations"
        / "20261023000000_m66f_member_section_decision_lifecycle.sql"
    ).read_text()
    assert "select d.project_id into drawing_project" not in sql
    assert "select d.drawing_set_id" in sql
    assert "from public.drawing_sets ds" in sql
    assert "where ds.id = drawing_set_id" in sql
    # The drawings read itself must not name project_id.
    drawings_block = sql.split("from public.drawings d", 1)[1].split("if not found", 1)[0]
    assert "project_id" not in drawings_block


def test_the_family_geometry_map_matches_the_cad_layer():
    from app.cad_engine import sections

    from app.cad_engine.member_section_identities import FAMILY_REQUIRED_GEOMETRY

    assert FAMILY_REQUIRED_GEOMETRY["UB"] == sections.PROFILE_REQUIRED_FIELDS
    assert FAMILY_REQUIRED_GEOMETRY["UC"] == sections.PROFILE_REQUIRED_FIELDS
    assert FAMILY_REQUIRED_GEOMETRY["PFC"] == sections.PROFILE_REQUIRED_FIELDS
    assert FAMILY_REQUIRED_GEOMETRY["SHS"] == sections.HOLLOW_RECT_REQUIRED_FIELDS
    assert FAMILY_REQUIRED_GEOMETRY["RHS"] == sections.RHS_REQUIRED_FIELDS
    assert FAMILY_REQUIRED_GEOMETRY["PL"] == sections.PLATE_REQUIRED_FIELDS
    assert FAMILY_REQUIRED_GEOMETRY["FL"] == sections.PLATE_REQUIRED_FIELDS
    assert FAMILY_REQUIRED_GEOMETRY["EA"] == sections.EA_REQUIRED_FIELDS
