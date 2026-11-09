"""
STAGE 7L-T — RECORDING A HUMAN FABRICATION MARK IDENTITY, AND WHAT IT CHANGES.

WHAT THIS FILE IS
=================
The proof of the mark-identity decision mechanism: the typed record
(`app.cad_engine.member_mark_identities`), the write path that refuses what it may not hold
(`app.production_mark_identities` + its repository), and the ONE thing an approved decision is
allowed to change — the derived assembly schedule. Every fixture here is local; no decision is
recorded against a real project.

WHAT IT PROVES
==============
  * a collision is merged ONLY by an approved decision, and an unresolved or rejected one changes
    nothing, so `054X`/`054x` keep refusing the sheet until a human settles them;
  * an identity must BE one of the captured spellings — a decision may not invent a mark;
  * the captured spelling survives on every row, so the record of what the captures said outlives
    the decision;
  * a decision about one collision cannot touch an unrelated mark;
  * the captures are byte-for-byte untouched by any of it;
  * and an approved SECTION decision is exposed BESIDE the captured section rather than replacing
    it.
"""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("SUPABASE_URL", "https://stage7lt-identity.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "stage7lt-placeholder-not-a-credential")

import app.drawing_generator.pdf_builder as pdf_builder  # noqa: E402
from app.cad_engine.assembly_schedule import (  # noqa: E402
    ASSEMBLY_SCHEDULE_COMPLETE,
    ASSEMBLY_SCHEDULE_CONFLICTED,
    assembly_schedule,
)
from app.cad_engine.member_mark_identities import (  # noqa: E402
    DECISION_REJECTED,
    DECISION_RESOLVED_DOCUMENT,
    DECISION_RESOLVED_HUMAN,
    DECISION_UNRESOLVED,
    MemberMarkIdentityDecision,
    collapse_marks,
    decisions_from_rows,
    project_mark_identities,
    validate_identity_decision,
)
from app.cad_engine.member_section_identities import MemberSectionDecision  # noqa: E402
from app.drawing_generator.errors import DrawingValidationError  # noqa: E402
import app.production_mark_identities as mark_identities  # noqa: E402
from app.production_mark_identities import (  # noqa: E402
    INPUT_REFUSED_INVALID_FIELD,
    INPUT_REFUSED_SERVER_OWNED_FIELD,
    INPUT_REFUSED_UNKNOWN_FIELD,
    REFUSED_DOCUMENT_NOT_OWNED,
    REFUSED_MARKS_UNKNOWN,
    REFUSED_STALE_REVISION,
    MarkIdentityRefused,
    record_mark_identity,
)

DATA = Path(__file__).resolve().parents[1] / "tests" / "data"
ASSEMBLY = "A006"
SARSFIELD_FILES = (
    "sarsfield_assy_page_extractions.json",
    "sarsfield_fabs_page_extractions.json",
    "sarsfield_ga_page_extractions.json",
    "sarsfield_structural_page_extractions.json",
    "sarsfield_pfc_connection_page_extractions.json",
)


def _captures() -> tuple[dict, ...]:
    return tuple(page for name in SARSFIELD_FILES
                 for page in json.loads((DATA / name).read_text()))


def _approved(*, candidates=("054X", "054x"), canonical="054X", kind=DECISION_RESOLVED_DOCUMENT,
              page=44, document="doc-fabs", revision=0) -> MemberMarkIdentityDecision:
    return MemberMarkIdentityDecision(
        candidate_marks=tuple(candidates), decision_kind=kind,
        rationale="the sheet prints this spelling", review_revision=revision, reviewer="r",
        canonical_mark=canonical, evidence_document_id=document if kind ==
        DECISION_RESOLVED_DOCUMENT else None,
        evidence_page=page if kind == DECISION_RESOLVED_DOCUMENT else None,
    )


def _stub(marks):
    return SimpleNamespace(members=tuple(SimpleNamespace(mark=mark) for mark in marks))


# ======================================================================================
# A. THE TYPED DECISION AND ITS SHAPE RULES.
# ======================================================================================
class TestTheDecisionShape:
    def test_an_identity_must_be_one_of_the_captured_spellings(self):
        """THE SAFETY PROPERTY. A canonical spelling nobody captured would be a mark this
        mechanism invented."""
        with pytest.raises(ValueError, match="never a new one"):
            validate_identity_decision(
                decision_kind=DECISION_RESOLVED_DOCUMENT, rationale="r",
                candidate_marks=["054X", "054x"], canonical_mark="054Y",
                evidence_document_id="d", evidence_page=44)

    def test_a_collision_needs_two_distinct_spellings(self):
        with pytest.raises(ValueError, match="at least two DISTINCT"):
            validate_identity_decision(
                decision_kind=DECISION_RESOLVED_HUMAN, rationale="r",
                candidate_marks=["054X"], canonical_mark="054X",
                evidence_document_id=None, evidence_page=None)

    def test_a_document_backed_decision_must_cite_its_page(self):
        with pytest.raises(ValueError, match="must name the source document"):
            validate_identity_decision(
                decision_kind=DECISION_RESOLVED_DOCUMENT, rationale="r",
                candidate_marks=["054X", "054x"], canonical_mark="054X",
                evidence_document_id=None, evidence_page=None)

    def test_an_unresolved_decision_resolves_no_identity(self):
        with pytest.raises(ValueError, match="must be absent"):
            validate_identity_decision(
                decision_kind=DECISION_UNRESOLVED, rationale="r",
                candidate_marks=["054X", "054x"], canonical_mark="054X",
                evidence_document_id=None, evidence_page=None)

    def test_the_provenance_vocabulary_is_the_existing_one(self):
        """No new labels: a document-backed answer is HUMAN_REVIEWED, a reviewer's own
        determination is HUMAN_SUPPLEMENTED, and an unresolved one owns nothing."""
        assert _approved(kind=DECISION_RESOLVED_DOCUMENT).provenance == "HUMAN_REVIEWED"
        assert _approved(kind=DECISION_RESOLVED_HUMAN).provenance == "HUMAN_SUPPLEMENTED"
        for kind in (DECISION_UNRESOLVED, DECISION_REJECTED):
            assert _approved(kind=kind).provenance is None

    def test_a_rejected_or_unresolved_row_is_not_resolved(self):
        for kind in (DECISION_UNRESOLVED, DECISION_REJECTED):
            assert _approved(kind=kind).resolved is False


# ======================================================================================
# B. UNTIL IT IS APPROVED, THE COLLISION STANDS AND THE SHEET IS REFUSED.
# ======================================================================================
class TestNothingChangesUntilApproved:
    def test_the_collision_is_reported_with_no_decisions_at_all(self):
        schedule = assembly_schedule(ASSEMBLY, _captures())
        assert schedule.state == ASSEMBLY_SCHEDULE_CONFLICTED
        assert schedule.spelling_variants == (("054X", "054x"),)

    @pytest.mark.parametrize("kind", [DECISION_UNRESOLVED, DECISION_REJECTED])
    def test_an_unapproved_decision_merges_nothing(self, kind):
        """Recording "I could not settle this" is a record, not a resolution — the two spellings
        stay two rows and the sheet stays refused."""
        schedule = assembly_schedule(ASSEMBLY, _captures(),
                                     identities=(_approved(kind=kind),))
        assert schedule.spelling_variants == (("054X", "054x"),)
        assert "054X" in schedule.marks and "054x" in schedule.marks
        with pytest.raises(DrawingValidationError, match="differ only by letter case"):
            pdf_builder._schedule_material_rows(_stub(schedule.marks), schedule)

    def test_an_approved_decision_merges_the_pair_into_one_row(self):
        schedule = assembly_schedule(ASSEMBLY, _captures(),
                                     identities=(_approved(),))
        assert schedule.spelling_variants == ()
        assert schedule.marks.count("054X") == 1
        assert "054x" not in schedule.marks
        # …and the captured spellings BOTH survive on the row.
        row = next(r for r in schedule.rows if r.mark == "054X")
        assert set(row.drawing_tokens) == {"054X", "054x"}
        assert row.identity_decision_kind == DECISION_RESOLVED_DOCUMENT
        assert row.identity_provenance == "HUMAN_REVIEWED"

    def test_the_a006_evidence_is_all_still_there_after_the_merge(self):
        schedule = assembly_schedule(ASSEMBLY, _captures(), identities=(_approved(),))
        row = next(r for r in schedule.rows if r.mark == "054X")
        assert row.section == "250x90PFC" and row.length_mm == 8178 and row.quantity == 1
        assert row.membership_reason == "EXPLICIT_SOURCE_STATEMENT"
        assert row.trustworthy is True


# ======================================================================================
# C. AN APPROVED DECISION CHANGES THE DERIVED SCHEDULE ONLY — NEVER THE CAPTURES.
# ======================================================================================
class TestItChangesTheScheduleOnly:
    def test_the_captures_are_byte_for_byte_untouched(self):
        """Read fresh and compared, so this fails the moment anything starts editing them."""
        on_disk = {name: (DATA / name).read_text() for name in SARSFIELD_FILES}
        assembly_schedule(ASSEMBLY, _captures(), identities=(_approved(),),
                          sections=(MemberSectionDecision(
                              member_mark="PL032", drawing_token="82X10FL",
                              decision_kind=DECISION_RESOLVED_DOCUMENT, rationale="r",
                              review_revision=0, reviewer="r", resolved_section_name="82X10PL",
                              evidence_document_id="doc-fabs", evidence_page=44),))
        for name in SARSFIELD_FILES:
            assert (DATA / name).read_text() == on_disk[name], name

    def test_an_identity_decision_leaves_every_other_mark_alone(self):
        plain = {row.mark: row for row in assembly_schedule(ASSEMBLY, _captures()).rows}
        merged = {row.mark: row for row in assembly_schedule(
            ASSEMBLY, _captures(), identities=(_approved(),)).rows}
        for mark in ("055X", "CL006", "PL032", "PL052"):
            assert merged[mark] == plain[mark], mark

    def test_a_decision_about_a_collision_the_schedule_does_not_have_changes_nothing(self):
        """A decision that covers no captured mark resolves no row: the projection never invents
        an identity for a mark nobody decided about."""
        decision = _approved(candidates=("ZZ1", "zz1"), canonical="ZZ1")
        schedule = assembly_schedule(ASSEMBLY, _captures(), identities=(decision,))
        assert schedule.spelling_variants == (("054X", "054x"),)
        assert set(schedule.marks) == {"054X", "055X", "CL006", "PL032", "PL052", "054x"}

    def test_a_later_revision_is_the_answer_and_the_earlier_one_still_exists(self):
        """A changed decision is a NEW record, never an edit: the earlier row is untouched and the
        later revision decides."""
        first = _approved(canonical="054X", revision=0)
        second = _approved(canonical="054x", revision=1)
        projection = project_mark_identities((first, second))
        identity, decision = projection.identity_of("054X")
        assert identity == "054x" and decision is second
        assert first.canonical_mark == "054X"       # the earlier record is as it was

    def test_the_collapse_helper_preserves_the_captured_spelling(self):
        rows = ({"mark": "054X", "section": "250x90PFC"},)
        collapsed = collapse_marks(rows, project_mark_identities((_approved(),)))
        assert collapsed[0]["mark"] == "054X"
        assert collapsed[0]["captured_mark"] == "054X"


# ======================================================================================
# D. A STORED ROW THAT DOES NOT HOLD TOGETHER IS REFUSED, NOT FILLED IN.
# ======================================================================================
class TestStoredRows:
    def test_a_row_whose_identity_is_not_a_candidate_is_refused(self):
        with pytest.raises(ValueError, match="never a new one"):
            decisions_from_rows([{
                "candidate_marks": ["054X", "054x"], "canonical_mark": "054Y",
                "decision_kind": DECISION_RESOLVED_DOCUMENT, "rationale": "r",
                "review_revision": 0, "reviewer": "r",
                "evidence_document_id": "d", "evidence_page": 44}])

    def test_a_row_without_its_candidates_is_refused(self):
        with pytest.raises(ValueError, match="candidate_marks"):
            decisions_from_rows([{"candidate_marks": "054X,054x",
                                  "decision_kind": DECISION_UNRESOLVED, "rationale": "r",
                                  "review_revision": 0, "reviewer": "r"}])

    def test_a_well_formed_row_round_trips(self):
        (decision,) = decisions_from_rows([{
            "id": "d1", "candidate_marks": ["054X", "054x"], "canonical_mark": "054X",
            "decision_kind": DECISION_RESOLVED_DOCUMENT, "rationale": "r",
            "review_revision": 2, "reviewer": "r",
            "evidence_document_id": "doc", "evidence_page": 44}])
        assert decision.resolved and decision.canonical_mark == "054X"
        assert decision.review_revision == 2


# ======================================================================================
# E. THE WRITE PATH REFUSES WHAT IT MAY NOT RECORD.
# ======================================================================================
class _Store:
    """The project's own rows, as the recorder reads them."""

    def __init__(self, marks=("054X", "054x", "PL032"), documents=("doc-fabs",)):
        self._marks = marks
        self._documents = documents

    def member_rows_for_project(self, project_id):
        return [{"mark": mark} for mark in self._marks]

    def project_documents_for_project(self, project_id):
        return [{"id": document} for document in self._documents]


class _Claims:
    def __init__(self):
        self.released = []

    def acquire_project_review_claim(self, project_id, reviewer, client=None):
        return SimpleNamespace(claim_token="tok")

    def release_project_review_claim(self, project_id, token, client=None):
        self.released.append(token)


def _record(body, *, store=None, decision=None):
    written = {}

    def writer(project_id, **kwargs):
        written.update(kwargs)
        return {"id": "d1", **kwargs}

    out = record_mark_identity(
        "proj-1", reviewer="reviewer-1",
        body={"expected_revision": 0, **body} if "expected_revision" not in body else body,
        store=store if store is not None else _Store(),
        claims=_Claims(),
        decisions=decision if decision is not None else writer,
        head_revision=0,
    )
    return out, written


def _valid_body(**overrides):
    body = {"candidate_marks": ["054X", "054x"], "canonical_mark": "054X",
            "decision_kind": DECISION_RESOLVED_DOCUMENT,
            "rationale": "the sheet prints 054X",
            "evidence_document_id": "doc-fabs", "evidence_page": 44}
    body.update(overrides)
    return body


class TestTheWritePath:
    def test_a_well_formed_decision_is_written_with_the_servers_own_revision(self):
        out, written = _record(_valid_body())
        assert written["candidate_marks"] == ["054X", "054x"]
        assert written["canonical_mark"] == "054X"
        assert written["review_revision"] == 0        # the server's, not the body's
        assert written["reviewer"] == "reviewer-1"

    @pytest.mark.parametrize("field", ["project_id", "reviewer", "review_revision",
                                       "recorded_at", "id"])
    def test_a_server_owned_field_is_refused_by_name(self, field):
        with pytest.raises(MarkIdentityRefused) as raised:
            _record(_valid_body(**{field: "anything"}))
        assert raised.value.code == INPUT_REFUSED_SERVER_OWNED_FIELD

    def test_an_unknown_field_is_refused(self):
        with pytest.raises(MarkIdentityRefused) as raised:
            _record(_valid_body(nonsense=1))
        assert raised.value.code == INPUT_REFUSED_UNKNOWN_FIELD

    def test_an_identity_no_spelling_matches_is_refused_before_any_write(self):
        with pytest.raises(MarkIdentityRefused) as raised:
            _record(_valid_body(canonical_mark="054Y"))
        assert raised.value.code == INPUT_REFUSED_INVALID_FIELD
        assert "never a new one" in raised.value.detail

    def test_a_spelling_the_project_does_not_have_is_refused(self):
        """Unsupported evidence of the other kind: a decision about a mark nobody captured."""
        with pytest.raises(MarkIdentityRefused) as raised:
            _record(_valid_body(candidate_marks=["054X", "054z"], canonical_mark="054X"))
        assert raised.value.code == REFUSED_MARKS_UNKNOWN
        assert "054z" in raised.value.detail

    def test_evidence_from_another_project_is_refused(self):
        with pytest.raises(MarkIdentityRefused) as raised:
            _record(_valid_body(evidence_document_id="someone-elses-doc"))
        assert raised.value.code == REFUSED_DOCUMENT_NOT_OWNED

    def test_a_stale_revision_is_refused(self):
        with pytest.raises(MarkIdentityRefused) as raised:
            _record({"expected_revision": 7, **_valid_body()})
        assert raised.value.code == REFUSED_STALE_REVISION

    def test_an_unresolved_decision_is_recordable_and_writes_no_identity(self):
        out, written = _record(_valid_body(decision_kind=DECISION_UNRESOLVED,
                                           canonical_mark=None,
                                           evidence_document_id=None, evidence_page=None))
        assert written["canonical_mark"] is None
        assert written["decision_kind"] == DECISION_UNRESOLVED


# ======================================================================================
# F. THE SECTION DECISION IS EXPOSED BESIDE THE CAPTURED SECTION, NEVER IN PLACE OF IT.
# ======================================================================================
class TestTheSectionDecisionIsExposedBesideIt:
    def _section(self):
        return MemberSectionDecision(
            member_mark="PL032", drawing_token="82X10PL",
            decision_kind=DECISION_RESOLVED_DOCUMENT, rationale="read from the sheet",
            review_revision=0, reviewer="r", resolved_section_name="82X10PL",
            evidence_document_id="doc-fabs", evidence_page=44)

    def test_the_captured_section_survives_and_the_approved_one_is_exposed(self):
        schedule = assembly_schedule(ASSEMBLY, _captures(), sections=(self._section(),))
        row = next(r for r in schedule.rows if r.mark == "PL032")
        assert row.section == "82x10FL"            # the capture's own value, unchanged
        assert row.approved_section == "82X10PL"   # the human's, beside it
        assert row.section_decision_kind == DECISION_RESOLVED_DOCUMENT
        assert row.section_provenance == "HUMAN_REVIEWED"
        assert any("82x10PL" in statement for statement in row.statements)

    def test_an_approved_section_settles_only_the_section_disagreement(self):
        """A decision about a section does not reach a length or a quantity the sources disagree
        about — those stay unsettled, and the row says so."""
        plain = next(r for r in assembly_schedule(ASSEMBLY, _captures()).rows
                     if r.mark == "PL032")
        approved = next(r for r in assembly_schedule(
            ASSEMBLY, _captures(), sections=(self._section(),)).rows if r.mark == "PL032")
        assert plain.unresolved_conflicts == plain.conflicts
        assert approved.conflicts == plain.conflicts          # the record of it survives
        assert "section" in plain.conflicts[0]
        assert approved.unresolved_conflicts == ()            # …but it no longer blocks

    def test_an_unapproved_section_decision_settles_nothing(self):
        unresolved = MemberSectionDecision(
            member_mark="PL032", drawing_token="82X10FL", decision_kind=DECISION_UNRESOLVED,
            rationale="cannot settle", review_revision=0, reviewer="r")
        schedule = assembly_schedule(ASSEMBLY, _captures(), sections=(unresolved,))
        row = next(r for r in schedule.rows if r.mark == "PL032")
        assert row.approved_section is None
        assert row.unresolved_conflicts == row.conflicts

    def test_the_capture_still_holds_the_source_value_after_both_decisions(self):
        """The evidence is never replaced: the section the capture recorded is still what the row
        carries, which is what makes the decision reviewable afterwards."""
        schedule = assembly_schedule(
            ASSEMBLY, _captures(),
            identities=(_approved(),), sections=(self._section(),))
        row = next(r for r in schedule.rows if r.mark == "PL032")
        assert row.section == "82x10FL"
        assert row.approved_section == "82X10PL"


# ======================================================================================
# G. A006 IS STILL BLOCKED — THE DECISIONS DO NOT MAKE IT FABRICATION-READY.
# ======================================================================================
class TestA006IsStillBlocked:
    def test_both_decisions_leave_a006_conflicted(self):
        """An approved identity and an approved section settle BOTH reported conflicts, and the
        schedule is STILL conflicted: PL032's membership is contradicted by a capture whose sheet
        prints no allocation table, and no mechanism here settles membership."""
        schedule = assembly_schedule(
            ASSEMBLY, _captures(),
            identities=(_approved(),),
            sections=(MemberSectionDecision(
                member_mark="PL032", drawing_token="82X10PL",
                decision_kind=DECISION_RESOLVED_DOCUMENT, rationale="r",
                review_revision=0, reviewer="r", resolved_section_name="82X10PL",
                evidence_document_id="doc-fabs", evidence_page=44),))
        assert schedule.spelling_variants == ()
        pl032 = next(r for r in schedule.rows if r.mark == "PL032")
        assert pl032.unresolved_conflicts == ()
        assert pl032.membership_reason == "CONFLICTING_ASSEMBLY"   # …the third issue
        assert schedule.state == ASSEMBLY_SCHEDULE_CONFLICTED

    def test_the_unresolved_membership_is_what_still_refuses_the_sheet(self):
        schedule = assembly_schedule(
            ASSEMBLY, _captures(), identities=(_approved(),))
        assert [row.mark for row in schedule.untrustworthy] == ["PL032"]
        with pytest.raises(DrawingValidationError, match="cannot be printed as settled"):
            pdf_builder._schedule_material_rows(_stub(schedule.marks), schedule)


# ======================================================================================
# H. 7M — `expected_revision` IS MANDATORY.
#
# The section-identity route has always required it; these two did not, and
# `check_expected_revision(None, …)` ACCEPTS — so a request that omitted it skipped the
# staleness check entirely and a stale click could be applied as if it were current.
# ======================================================================================
class TestExpectedRevisionIsMandatory:
    def _raw(self, body):
        from app.production_mark_identities import record_mark_identity

        return record_mark_identity(
            "proj-1", reviewer="reviewer-1", body=body, store=_Store(), claims=_Claims(),
            decisions=lambda *a, **k: {"id": "d1"}, head_revision=0)

    def test_a_body_omitting_expected_revision_is_refused(self):
        body = _valid_body()
        assert "expected_revision" not in body
        with pytest.raises(MarkIdentityRefused) as raised:
            self._raw(body)
        assert raised.value.code == mark_identities.INPUT_REFUSED_MISSING_FIELD
        assert "expected_revision" in raised.value.detail

    def test_the_refusal_is_registered_and_answered_as_a_malformed_request(self):
        """An input refusal is a 422 about the REQUEST; the route's status function maps every
        code it does not know to 422, which is right for this one."""
        import app.main as main

        assert "INPUT_REFUSED_MISSING_FIELD" in mark_identities.__all__
        assert main._status_for_mark_identity_refusal(
            mark_identities.INPUT_REFUSED_MISSING_FIELD) == 422

    def test_a_current_revision_is_accepted(self):
        """The validation layer's own rule: the revision the caller holds IS the head."""
        from app.production_review.project_workflow_resumption import check_expected_revision

        check_expected_revision(0, head_revision=0)          # accepted
        out, written = _record(_valid_body())
        assert written["review_revision"] == 0               # the head, server-supplied

    def test_a_stale_revision_is_still_refused(self):
        with pytest.raises(MarkIdentityRefused) as raised:
            _record({"expected_revision": 9, **_valid_body()})
        assert raised.value.code == mark_identities.REFUSED_STALE_REVISION

    def test_a_non_numeric_revision_is_refused(self):
        for bad in ("x", True, []):
            with pytest.raises(MarkIdentityRefused) as raised:
                _record({"expected_revision": bad, **_valid_body()})
            assert raised.value.code == mark_identities.REFUSED_STALE_REVISION, bad
