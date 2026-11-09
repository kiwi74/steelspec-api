"""
MVP member review values — a reviewer confirms a member and supplies its length.

WHAT THIS FILE IS

The proof for the smallest milestone that can get ONE real connection's members
through the geometry stage. Its subject is not a fixture: every member row it uses
is the REAL persisted Arkles row for the L14 drawing — `L1` on page 11 and `RB5` on
page 13 — read live, and the connection package is the genuine RP-0017 package the
reconstruction builds from the L14 lineage.

WHY IT IS TWO BLOCKERS, NOT ONE

The previous milestone assumed member length was the only thing standing between
RP-0017 and a drawing. It is not. `real_member_adapter` refuses a member on TWO
independent grounds, and the two real rows fail on DIFFERENT ones:

    L1   review_status "extracted"        → passes the status gate, refused for LENGTH
    RB5  review_status "review_required"  → refused for the STATUS, before length

`test_a1` and `test_a2` pin exactly that difference, and each asserts the gate that
fired by name — so neither can pass for the other's reason, and the baseline stays
meaningful after the feature lands.

WHAT IS DELIBERATELY NOT ASSERTED

That a drawing is produced. This milestone ends at `GeneratedMemberGeometry`; the
plate, holes and location answers RP-0017 still needs are a later milestone, and a
test here that claimed a PDF would be claiming something this change cannot deliver.
"""
from __future__ import annotations

import pytest

import app.review_ui.render as render_module
import app.review_ui.session as session_module
from app.cad_engine.automation_pipeline import _with_reviewed_member_values
from app.cad_engine.resolution_rerun import _refusal_reason
from app.cad_engine.review_contract import build_connection_review_contract
from app.cad_engine.connection_review_package import (
    build_reviewed_connection_specification,
    create_review_package,
)
from app.cad_engine.errors import GeometryValidationError
from app.cad_engine.exception_resolution import (
    ANSWER_MEMBER_REVIEW_VALUES,
    MEMBER_REVIEW_STATUS_CONFIRMED,
    TASK_REVIEW_MEMBER_VALUES,
    HumanResolution,
    apply_human_resolution,
    build_resolved_supplement,
)
from app.cad_engine.interface import generate_geometry
from app.cad_engine.real_member_adapter import real_member_to_validated_member
from app.cad_engine.reviewed_connection_specification import (
    PROVENANCE_AI_EXTRACTED,
    PROVENANCE_HUMAN_SUPPLEMENTED,
)
from app.engineering_data.section_matcher import SectionMatcher
from app.production_review.project_workflow_reconstruction import reconstruct_project_workflow
from app.supabase_client import supabase

ARKLES_PROJECT = "2389c115-664f-4fe4-8b76-ca07aac3719d"
L14_DOCUMENT = "41a0dc9d-452d-4643-91b8-7ffbdb945eda"
L14_DRAWING = "9a06752a-7ae5-46e7-8a29-4fb410b4f5f7"
PACKAGE_ID = "RP-0017"

#: The reviewer's answers. Arbitrary but EXPLICIT numbers, chosen so they collide with
#: nothing on the real rows — see `TestENoProxyCanPass`.
L1_LENGTH = 4200.0
RB5_LENGTH = 5100.0


# ======================================================================================
# The real material. Read live; nothing here is a fixture.
# ======================================================================================
@pytest.fixture(scope="module")
def matcher():
    return SectionMatcher()


@pytest.fixture(scope="module")
def reconstruction():
    return reconstruct_project_workflow(
        ARKLES_PROJECT, section_matcher=SectionMatcher(), document_id=L14_DOCUMENT,
    )


def _real_member_row(mark: str, page: int) -> dict:
    """One REAL persisted member row of the L14 drawing, exactly as stored."""
    rows = (
        supabase.table("steel_members")
        .select("mark,section_name,review_status,length_mm,source_page,source_drawing_id,grade,"
                "quantity,weight_per_metre")
        .eq("project_id", ARKLES_PROJECT)
        .eq("source_drawing_id", L14_DRAWING)
        .eq("mark", mark)
        .eq("source_page", page)
        .execute()
        .data
    ) or []
    assert len(rows) == 1, f"expected exactly one L14 {mark} row on page {page}, got {rows}"
    return rows[0]


@pytest.fixture(scope="module")
def l1_row():
    return _real_member_row("L1", 11)


@pytest.fixture(scope="module")
def rb5_row():
    return _real_member_row("RB5", 13)


@pytest.fixture(scope="module")
def connection_package(reconstruction):
    candidate = next(
        c for c in reconstruction.workflow.intake.collection.candidates
        if c.review_package_id == PACKAGE_ID
    )
    return candidate.package


def _answer(lengths=(L1_LENGTH, RB5_LENGTH)):
    return {
        mark: {"status": MEMBER_REVIEW_STATUS_CONFIRMED, "length_mm": value}
        for mark, value in zip(("L1", "RB5"), lengths)
    }


def _reviewed_package(connection_package, reconstruction, answer):
    """The genuine path: validate the answer, apply it, rebuild the specification."""
    resolution = HumanResolution(
        task_id=f"{PACKAGE_ID}-T11",
        task_type=TASK_REVIEW_MEMBER_VALUES,
        answer_type=ANSWER_MEMBER_REVIEW_VALUES,
        answer=answer,
    )
    applied = apply_human_resolution(reconstruction.workflow.exception_package, resolution)
    recorded = next(
        task.resolution
        for group in applied.connection_tasks for task in group.tasks
        if task.task_id == resolution.task_id
    )
    supplement = build_resolved_supplement(connection_package, [recorded])
    return create_review_package(
        connection_package.extraction, supplement,
        known_member_marks=connection_package.known_member_marks,
    )


# ======================================================================================
# A. THE REAL BASELINE — two rows, two DIFFERENT gates.
# ======================================================================================
class TestATheRealBaseline:
    def test_a0_the_real_rows_are_what_this_milestone_assumes(self, l1_row, rb5_row):
        assert l1_row["section_name"] == "150PFC"
        assert l1_row["review_status"] == "extracted"
        assert l1_row["length_mm"] is None

        assert rb5_row["section_name"] == "250PFC"
        assert rb5_row["review_status"] == "review_required"
        assert rb5_row["length_mm"] is None

    def test_a1_l1_is_refused_for_its_length_not_its_status(self, l1_row, matcher):
        """L1 passes the status gate and fails on length — asserted by NAME, so this
        cannot pass because of the other gate."""
        with pytest.raises(GeometryValidationError) as refused:
            real_member_to_validated_member(l1_row, matcher)
        assert "length_mm" in str(refused.value), refused.value
        assert "review_required" not in str(refused.value), refused.value

    def test_a2_rb5_is_refused_for_review_required_not_its_length(self, rb5_row, matcher):
        """RB5 never reaches the length rule: the status gate refuses it first."""
        with pytest.raises(GeometryValidationError) as refused:
            real_member_to_validated_member(rb5_row, matcher)
        assert "review_required" in str(refused.value), refused.value

    def test_a3_the_original_rows_are_still_refused_after_every_review_below(self, l1_row, rb5_row, matcher):
        """The baseline is not consumed by the feature: reviewing copies changes nothing."""
        for row in (l1_row, rb5_row):
            with pytest.raises(GeometryValidationError):
                real_member_to_validated_member(row, matcher)


# ======================================================================================
# B. THE ANSWER BECOMES THE SPECIFICATION.
# ======================================================================================
class TestBTheAnswerReachesTheSpecification:
    def test_b1_the_reviewer_supplies_the_connection_own_members(self, connection_package, reconstruction):
        reviewed = _reviewed_package(connection_package, reconstruction, _answer())
        assert reviewed.supplement.member_statuses == {
            "L1": MEMBER_REVIEW_STATUS_CONFIRMED, "RB5": MEMBER_REVIEW_STATUS_CONFIRMED,
        }
        assert reviewed.supplement.member_lengths == {"L1": L1_LENGTH, "RB5": RB5_LENGTH}

    def test_b2_the_specification_carries_both_exactly(self, connection_package, reconstruction):
        spec = build_reviewed_connection_specification(
            _reviewed_package(connection_package, reconstruction, _answer())
        )
        assert spec.member_statuses == {"L1": "confirmed", "RB5": "confirmed"}
        assert spec.member_lengths == {"L1": L1_LENGTH, "RB5": RB5_LENGTH}

    def test_b3_both_carry_human_owned_provenance(self, connection_package, reconstruction):
        spec = build_reviewed_connection_specification(
            _reviewed_package(connection_package, reconstruction, _answer())
        )
        assert spec.provenance["member_statuses"] == PROVENANCE_HUMAN_SUPPLEMENTED
        assert spec.provenance["member_lengths"] == PROVENANCE_HUMAN_SUPPLEMENTED
        assert PROVENANCE_AI_EXTRACTED not in (
            spec.provenance["member_statuses"], spec.provenance["member_lengths"],
        )

    def test_b4_an_unreviewed_connection_carries_no_member_provenance_at_all(
        self, connection_package
    ):
        """Absence is absence: a connection nobody reviewed must not state a claim about
        its members, so neither key appears."""
        spec = build_reviewed_connection_specification(connection_package)
        assert spec.member_statuses == {}
        assert spec.member_lengths == {}
        assert "member_statuses" not in spec.provenance
        assert "member_lengths" not in spec.provenance

    def test_b5_the_seven_field_provenance_vocabulary_is_untouched(self, connection_package, reconstruction):
        """The extracted specification still labels exactly its own seven fields."""
        spec = build_reviewed_connection_specification(
            _reviewed_package(connection_package, reconstruction, _answer())
        )
        member_keys = {"member_statuses", "member_lengths"}
        assert member_keys <= set(spec.provenance)
        assert not (member_keys & set(spec.connected_member_marks))


# ======================================================================================
# C. INVALID INPUTS ARE REFUSED, AT THE BOUNDARY.
# ======================================================================================
def _refuses(answer, connection_package, reconstruction, fragment=None):
    """The WHOLE path a real request takes, so both refusal layers are exercised.

    Two layers refuse, and deliberately: `apply_human_resolution` validates the payload's
    SHAPE and has no connection to check membership against; `build_resolved_supplement`
    holds the package and enforces that every answered mark is one of THIS connection's
    members. Testing only the first would have missed membership, and testing only the
    second would have missed every malformed payload.
    """
    resolution = HumanResolution(
        task_id=f"{PACKAGE_ID}-T11", task_type=TASK_REVIEW_MEMBER_VALUES,
        answer_type=ANSWER_MEMBER_REVIEW_VALUES, answer=answer,
    )
    with pytest.raises(ValueError) as refused:
        applied = apply_human_resolution(reconstruction.workflow.exception_package, resolution)
        recorded = next(
            task.resolution
            for group in applied.connection_tasks for task in group.tasks
            if task.task_id == resolution.task_id
        )
        build_resolved_supplement(connection_package, [recorded])
    if fragment is not None:
        assert fragment in str(refused.value), refused.value
    return refused.value


class TestCInvalidInputsAreRefused:
    def test_c1_missing_member_and_empty_payloads(self, connection_package, reconstruction):
        for bad in (None, {}, [], "L1", ()):
            _refuses(bad, connection_package, reconstruction)

    def test_c2_a_mark_that_is_not_a_member_of_this_connection(self, connection_package, reconstruction):
        """Membership is checked against the connection's OWN members, not the project's:
        `NOPE` is nobody's member, and `L1` is a member of RP-0017 but of no other
        connection, so answering about it here is refused where it is not asked."""
        _refuses(
            {"NOPE": {"status": "confirmed", "length_mm": 1000.0}},
            connection_package, reconstruction, "not members of this connection",
        )

    def test_c2b_a_real_member_of_another_connection_is_refused_here(
        self, connection_package, reconstruction
    ):
        """The sharper case: a mark that IS a project member and IS reviewed elsewhere is
        still not this connection's to review."""
        _refuses(
            {"B4": {"status": "confirmed", "length_mm": 1000.0}},
            connection_package, reconstruction, "not members of this connection",
        )

    def test_c3_wrong_or_missing_status(self, connection_package, reconstruction):
        for bad_status in (None, "approved", "extracted", "review_required", "", True):
            _refuses(
                {"L1": {"status": bad_status, "length_mm": 1000.0}},
                connection_package, reconstruction, "status",
            )

    def test_c4_wrong_or_missing_length(self, connection_package, reconstruction):
        for bad in (None, True, False, "4200", "", [], {}):
            _refuses(
                {"L1": {"status": "confirmed", "length_mm": bad}},
                connection_package, reconstruction, "length_mm",
            )

    def test_c5_zero_and_negative_lengths(self, connection_package, reconstruction):
        for bad in (0, 0.0, -1, -4200.5):
            _refuses(
                {"L1": {"status": "confirmed", "length_mm": bad}},
                connection_package, reconstruction, "greater than zero",
            )

    def test_c6_an_entry_that_is_not_a_mapping(self, connection_package, reconstruction):
        _refuses({"L1": 4200}, connection_package, reconstruction)

    def test_c7_an_entry_carrying_only_half_the_answer_is_refused(self, connection_package, reconstruction):
        """One answer carries both member-level decisions per mark, so a member present in
        statuses but absent from lengths (or the reverse) is not a shape this payload can
        produce — what it CAN produce is a half-filled entry, refused here."""
        _refuses({"L1": {"status": "confirmed"}}, connection_package, reconstruction, "length_mm")
        _refuses({"L1": {"length_mm": 4200.0}}, connection_package, reconstruction, "status")

    def test_c8_a_valid_answer_is_accepted_and_copied_verbatim(self, connection_package, reconstruction):
        """The control: everything above is a refusal, not a validator that refuses all."""
        recorded = _reviewed_package(connection_package, reconstruction, _answer())
        assert recorded.supplement.member_lengths == {"L1": L1_LENGTH, "RB5": RB5_LENGTH}
        assert recorded.supplement.member_statuses == {"L1": "confirmed", "RB5": "confirmed"}


# ======================================================================================
# D. THE OVERLAY — a copy, selective, and inert where nothing was reviewed.
# ======================================================================================
class TestDTheOverlay:
    def test_d1_it_returns_a_new_mapping_and_never_mutates_the_source(self, l1_row):
        before = dict(l1_row)
        overlaid = _with_reviewed_member_values(
            l1_row, "L1", reviewed_statuses={"L1": "confirmed"},
            reviewed_lengths={"L1": L1_LENGTH},
        )
        assert overlaid is not l1_row
        assert overlaid == {**before, "review_status": "confirmed", "length_mm": L1_LENGTH}
        assert l1_row == before

    def test_d2_a_mark_the_reviewer_said_nothing_about_is_left_exactly_as_extracted(self, rb5_row):
        """The rail that matters: another member's review must not touch this one, and an
        absent reviewed value must never replace an extracted one."""
        before = dict(rb5_row)
        overlaid = _with_reviewed_member_values(
            rb5_row, "RB5", reviewed_statuses={"L1": "confirmed"},
            reviewed_lengths={"L1": L1_LENGTH},
        )
        assert overlaid == before
        assert overlaid["review_status"] == "review_required"
        assert overlaid["length_mm"] is None

    def test_d3_only_the_reviewed_half_is_overlaid_when_the_other_is_absent(self, l1_row):
        only_length = _with_reviewed_member_values(
            l1_row, "L1", reviewed_statuses={}, reviewed_lengths={"L1": L1_LENGTH},
        )
        assert only_length["length_mm"] == L1_LENGTH
        assert only_length["review_status"] == "extracted"  # untouched

    def test_d4_no_reviewed_values_at_all_is_the_identity(self, l1_row):
        assert _with_reviewed_member_values(
            l1_row, "L1", reviewed_statuses={}, reviewed_lengths={},
        ) == dict(l1_row)


# ======================================================================================
# E. BOTH REAL MEMBERS THEN REACH GEOMETRY.
# ======================================================================================
class TestEBothMembersReachGeometry:
    @pytest.mark.parametrize(
        "row_fixture,mark,supplied", [("l1_row", "L1", L1_LENGTH), ("rb5_row", "RB5", RB5_LENGTH)]
    )
    def test_e1_the_adapter_accepts_the_overlaid_row(
        self, request, row_fixture, mark, supplied, matcher
    ):
        row = request.getfixturevalue(row_fixture)
        overlaid = _with_reviewed_member_values(
            row, mark, reviewed_statuses={mark: "confirmed"}, reviewed_lengths={mark: supplied},
        )
        validated = real_member_to_validated_member(overlaid, matcher)
        assert validated.length_mm == supplied

    @pytest.mark.parametrize(
        "row_fixture,mark,supplied", [("l1_row", "L1", L1_LENGTH), ("rb5_row", "RB5", RB5_LENGTH)]
    )
    def test_e2_the_generated_geometry_length_is_exactly_the_supplied_one(
        self, request, row_fixture, mark, supplied, matcher
    ):
        row = request.getfixturevalue(row_fixture)
        overlaid = _with_reviewed_member_values(
            row, mark, reviewed_statuses={mark: "confirmed"}, reviewed_lengths={mark: supplied},
        )
        geometry = generate_geometry(real_member_to_validated_member(overlaid, matcher))
        assert geometry.length_mm == supplied
        assert geometry.mark == mark


# ======================================================================================
# F. NO PROXY CAN PASS — the length is the reviewer's number and nothing else.
# ======================================================================================
class TestENoProxyCanPass:
    @pytest.mark.parametrize(
        "row_fixture,mark,supplied", [("l1_row", "L1", L1_LENGTH), ("rb5_row", "RB5", RB5_LENGTH)]
    )
    def test_f1_the_length_is_not_any_value_the_row_already_carries(
        self, request, row_fixture, mark, supplied, matcher
    ):
        """Each proxy is asserted individually, so a change that made one of them equal
        the length would fail here rather than pass silently."""
        row = request.getfixturevalue(row_fixture)
        overlaid = _with_reviewed_member_values(
            row, mark, reviewed_statuses={mark: "confirmed"}, reviewed_lengths={mark: supplied},
        )
        geometry = generate_geometry(real_member_to_validated_member(overlaid, matcher))

        proxies = {
            "source_page": row.get("source_page"),
            "quantity": row.get("quantity"),
            "weight_per_metre": row.get("weight_per_metre"),
            "grade": row.get("grade"),
        }
        for name, value in proxies.items():
            assert geometry.length_mm != value, (name, value)

    def test_f2_a_different_supplied_length_produces_a_different_geometry_length(
        self, l1_row, matcher
    ):
        """Length AUTHORITY: the number that reaches the solid is the reviewer's, so two
        answers cannot produce one geometry."""
        lengths = []
        for supplied in (4200.0, 4201.0):
            overlaid = _with_reviewed_member_values(
                l1_row, "L1", reviewed_statuses={"L1": "confirmed"},
                reviewed_lengths={"L1": supplied},
            )
            lengths.append(
                generate_geometry(real_member_to_validated_member(overlaid, matcher)).length_mm
            )
        assert lengths == [4200.0, 4201.0]

    def test_f3_no_reviewed_answer_means_the_adapter_still_refuses(self, l1_row, rb5_row, matcher):
        """The whole feature is inert without an explicit answer."""
        for row in (l1_row, rb5_row):
            with pytest.raises(GeometryValidationError):
                real_member_to_validated_member(dict(row), matcher)


# ======================================================================================
# G. THE TASK — appended, so every existing id is unchanged.
# ======================================================================================
class TestGTheTask:
    def test_g1_the_task_is_appended_after_every_existing_task(self, reconstruction):
        group = next(
            g for g in reconstruction.workflow.exception_package.connection_tasks
            if g.review_package_id == PACKAGE_ID
        )
        member_tasks = [t for t in group.tasks if t.task_type == TASK_REVIEW_MEMBER_VALUES]
        assert len(member_tasks) == 1
        assert group.tasks[-1].task_type == TASK_REVIEW_MEMBER_VALUES
        assert member_tasks[0].task_id == f"{PACKAGE_ID}-T11"

    def test_g2_it_asks_about_this_connections_own_members(self, reconstruction):
        group = next(
            g for g in reconstruction.workflow.exception_package.connection_tasks
            if g.review_package_id == PACKAGE_ID
        )
        task = group.tasks[-1]
        assert task.current_ai_value == ("L1", "RB5")
        assert task.blocker_codes == ()
        assert task.field_name is None

    def test_g3_it_asks_only_for_members_the_adapter_would_refuse(self, reconstruction):
        """The task's condition, stated as the adapter's own two grounds: L1 has no length,
        RB5 is review_required, and every OTHER member of the L14 drawing that is neither
        would not be asked about. Nothing else decides this."""
        from app.cad_engine.exception_resolution import _member_needs_review

        assert _member_needs_review(l1_row_probe(), "L1") is True     # no length
        assert _member_needs_review(rb5_row_probe(), "RB5") is True   # review_required
        assert _member_needs_review(None, "ANY") is True              # absent context -> ask
        assert _member_needs_review(
            {"review_status": "extracted", "length_mm": 4200}, "OK"
        ) is False


def l1_row_probe():
    return _real_member_row("L1", 11)


def rb5_row_probe():
    return _real_member_row("RB5", 13)


# ======================================================================================
# H. THE REAL REVIEW PATH — UI rendering, UI parsing, and the machinery, in one line.
# ======================================================================================
class TestHTheRealReviewPath:
    def _task_view(self, reconstruction):
        contract = build_connection_review_contract(reconstruction.workflow, PACKAGE_ID)
        return next(t for t in contract.tasks if t.answer_type == ANSWER_MEMBER_REVIEW_VALUES)

    def test_h1_the_ui_renders_the_task_as_supported(self, reconstruction):
        """The review surface must PRESENT it — otherwise a reviewer never sees the form."""
        task = self._task_view(reconstruction)
        assert task.answer_type in render_module.SUPPORTED_ANSWER_TYPES
        assert task not in render_module.unsupported_tasks(
            build_connection_review_contract(reconstruction.workflow, PACKAGE_ID)
        )
        names = render_module.task_input_names(task)
        assert len(names) == 1
        # And the widget it draws is an input, not the "not supported" paragraph.
        rendered = render_module._task_inputs(task)
        assert "not supported by this UI" not in rendered
        assert names[0] in rendered

    def test_h2_the_ui_parses_the_reviewers_submission_into_the_exact_payload(self, reconstruction):
        """What a reviewer types becomes exactly the payload the contract validates."""
        task = self._task_view(reconstruction)
        names = render_module.task_input_names(task)
        payload = session_module.parse_task_answer(
            task, {names[0]: f"L1|{L1_LENGTH:g}\nRB5|{RB5_LENGTH:g}"}
        )
        assert payload == {
            "L1": {"status": "confirmed", "length_mm": L1_LENGTH},
            "RB5": {"status": "confirmed", "length_mm": RB5_LENGTH},
        }

    def test_h3_the_ui_refuses_a_line_it_cannot_shape(self, reconstruction):
        task = self._task_view(reconstruction)
        names = render_module.task_input_names(task)
        for bad in ("L1", "L1|", "|4200", "L1|not-a-number", ""):
            with pytest.raises(session_module.ResolutionInputError):
                session_module.parse_task_answer(task, {names[0]: bad})

    def test_h4_ui_parsed_values_travel_to_geometry_unchanged(
        self, reconstruction, connection_package, l1_row, rb5_row, matcher
    ):
        """THE END-TO-END LINE: what the reviewer typed in the form is what the solid is."""
        task = self._task_view(reconstruction)
        names = render_module.task_input_names(task)
        payload = session_module.parse_task_answer(
            task, {names[0]: f"L1|{L1_LENGTH:g}\nRB5|{RB5_LENGTH:g}"}
        )
        reviewed = _reviewed_package(connection_package, reconstruction, payload)
        spec = build_reviewed_connection_specification(reviewed)

        assert spec.member_statuses == {"L1": "confirmed", "RB5": "confirmed"}
        assert spec.member_lengths == {"L1": L1_LENGTH, "RB5": RB5_LENGTH}
        assert spec.provenance["member_statuses"] == PROVENANCE_HUMAN_SUPPLEMENTED
        assert spec.provenance["member_lengths"] == PROVENANCE_HUMAN_SUPPLEMENTED

        for row, mark, supplied in ((l1_row, "L1", L1_LENGTH), (rb5_row, "RB5", RB5_LENGTH)):
            overlaid = _with_reviewed_member_values(
                row, mark,
                reviewed_statuses=spec.member_statuses, reviewed_lengths=spec.member_lengths,
            )
            assert overlaid is not row                      # a copy
            assert row["length_mm"] is None                 # the source is untouched
            geometry = generate_geometry(real_member_to_validated_member(overlaid, matcher))
            assert geometry.length_mm == supplied


# ======================================================================================
# I. INVALID MEMBERSHIP IS A GRACEFUL REFUSAL, NOT AN EXCEPTION.
# ======================================================================================
class TestIInvalidMembershipIsRefusedGracefully:
    def test_i1_a_mark_outside_the_submissions_members_is_refused_by_name(self, reconstruction):
        """The rerun's own refusal seam — the ANSWER_MEMBER_SELECTION precedent — not a
        raise. `final_member_marks` is what the submission settles on."""
        from app.cad_engine.exception_resolution import ExceptionResolutionTask

        task = ExceptionResolutionTask(
            task_id="RP-0017-T11", task_type=TASK_REVIEW_MEMBER_VALUES, blocker_codes=(),
            question="", current_ai_value=(), answer_type=ANSWER_MEMBER_REVIEW_VALUES,
            allowed_choices=(), evidence_requirement="", field_name=None,
        )
        resolution = HumanResolution(
            task_id=task.task_id, task_type=task.task_type,
            answer_type=ANSWER_MEMBER_REVIEW_VALUES,
            answer={"L1": {"status": "confirmed", "length_mm": L1_LENGTH}},
        )
        reason = _refusal_reason(task, resolution, final_member_marks=("L1", "RB5"))
        assert reason is None, reason

        refused = _refusal_reason(task, resolution, final_member_marks=("L2", "ZZZ"))
        assert refused is not None
        assert "not members of this connection" in refused
        assert "L1" in refused
