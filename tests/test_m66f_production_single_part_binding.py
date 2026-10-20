"""M66H4 — the real production single-part dispatch carries the M66F binding.

Unlike the M66F lifecycle suite (which constructs a SinglePartArtifactExpectation by hand),
this test starts from the genuine AUTO pipeline/assembly used by the drawing-dispatch tests,
attaches the governing decision's binding to a real PlacedMember, requests its part sheet,
and verifies the generated artifacts.
"""
from __future__ import annotations

import copy
import dataclasses
import os

os.environ.setdefault("SUPABASE_URL", "https://m66f-single-part.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "placeholder-not-a-credential")
os.environ.setdefault("ANTHROPIC_API_KEY", "placeholder-not-a-credential")
os.environ.setdefault("ARTIFACT_WORKING_DIR", "/tmp/steelspec-artifacts")

from app.cad_engine.drawing_dispatch import (  # noqa: E402
    OUTPUT_STATUS_GENERATED,
    dispatch_fabrication_drawing,
)
from app.cad_engine.drawing_output_verification import (  # noqa: E402
    ARTIFACT_KIND_SINGLE_PART,
    CHECK_FAILED,
    CHECK_NOT_VERIFIABLE_FROM_ARTIFACT,
    CHECK_PASSED,
    CHECK_SECTION_DECISION_BINDING,
    VERIFICATION_STATUS_FAILED,
    VERIFICATION_STATUS_NOT_VERIFIABLE,
    verify_drawing_artifact,
)
from app.cad_engine.fabrication_output_gate import (  # noqa: E402
    evaluate_fabrication_output_gate,
)
from app.cad_engine.member_section_identities import catalogue_binding  # noqa: E402
from app.cad_engine.real_member_adapter import real_member_to_validated_member  # noqa: E402
from app.engineering_data.section_matcher import (  # noqa: E402
    RESOLUTION_EXACT,
    SectionMatch,
)
from app.production_review.project_workflow_reconstruction import (  # noqa: E402
    _apply_section_identities,
)
from tests.data.uc_supplier_sections import fixture_catalogue  # noqa: E402
from tests.test_fabrication_output_gate import _auto_pipeline  # noqa: E402
from tests.test_real_world_m66c_uc_supplier_evidence import (  # noqa: E402
    _build_250uc73,
    _matcher,
)

MEMBER_ID = "member-1"


def _bound_pipeline(binding, *, member_id=MEMBER_ID):
    """The genuine AUTO pipeline with one real member carrying the decision binding."""
    pipeline = _auto_pipeline()
    assembly = pipeline.reviewed_assembly
    _row, validated, _geometry = _build_250uc73()
    member = assembly.member_a
    validated = dataclasses.replace(
        validated,
        mark=member.mark,
        member_id=member_id,
        section_decision_binding=dict(binding) if binding is not None else None,
    )
    member = dataclasses.replace(member, validated_member=validated, quantity=1)
    assembly = dataclasses.replace(assembly, member_a=member)
    pipeline = dataclasses.replace(pipeline, reviewed_assembly=assembly)
    return pipeline, evaluate_fabrication_output_gate(pipeline), member.mark


def _dispatch(tmp_path, binding):
    pipeline, gate, mark = _bound_pipeline(binding)
    result = dispatch_fabrication_drawing(
        gate, pipeline, tmp_path,
        single_part_member_mark=mark,
        pdf_kwargs={"material": "S355"},
    )
    return result, mark


def _part_binding_check(verification):
    part = next(
        artifact for artifact in verification.artifacts
        if artifact.artifact_kind == ARTIFACT_KIND_SINGLE_PART)
    return next(
        check for check in part.checks
        if check.code == CHECK_SECTION_DECISION_BINDING)


def _binding():
    return catalogue_binding(fixture_catalogue()["250UC73"])


def test_production_dispatch_carries_the_binding_into_a_real_part(tmp_path):
    binding = _binding()
    result, mark = _dispatch(tmp_path, binding)

    assert result.output_status == OUTPUT_STATUS_GENERATED
    assert result.generation_error is None
    assert len(result.generated_files) == 2
    assert len(result.single_part_expectations) == 1
    expectation = result.single_part_expectations[0]
    assert expectation.path == result.generated_files[1]
    assert expectation.piece_mark == mark
    assert expectation.member_id == MEMBER_ID
    assert expectation.section_decision_binding == binding

    verification = verify_drawing_artifact(
        result,
        single_part_expectations=result.single_part_expectations,
        current_section_bindings={MEMBER_ID: binding},
    )
    check = _part_binding_check(verification)
    assert check.status == CHECK_PASSED


def test_current_binding_change_is_failed(tmp_path):
    binding = _binding()
    result, _mark = _dispatch(tmp_path, binding)
    row = dict(fixture_catalogue()["250UC73"])
    row["web_thickness"] = row["web_thickness"] + 0.1
    changed = catalogue_binding(row)

    verification = verify_drawing_artifact(
        result,
        single_part_expectations=result.single_part_expectations,
        current_section_bindings={MEMBER_ID: changed},
    )
    assert _part_binding_check(verification).status == CHECK_FAILED
    assert verification.verification_status == VERIFICATION_STATUS_FAILED


def test_absent_current_binding_is_not_verifiable_never_passed(tmp_path):
    binding = _binding()
    result, _mark = _dispatch(tmp_path, binding)

    verification = verify_drawing_artifact(
        result,
        single_part_expectations=result.single_part_expectations,
        current_section_bindings=None,
    )
    assert _part_binding_check(verification).status == CHECK_NOT_VERIFIABLE_FROM_ARTIFACT
    assert verification.verification_status == VERIFICATION_STATUS_NOT_VERIFIABLE


def test_a_member_without_a_decision_keeps_legacy_dispatch(tmp_path):
    """No scoped decision is the pre-M66F member: no binding is invented and no
    SECTION_DECISION_BINDING check is produced."""
    pipeline, gate, mark = _bound_pipeline(None, member_id=None)
    result = dispatch_fabrication_drawing(
        gate, pipeline, tmp_path,
        single_part_member_mark=mark,
        pdf_kwargs={"material": "S355"},
    )
    assert result.output_status == OUTPUT_STATUS_GENERATED
    expectation = result.single_part_expectations[0]
    assert expectation.member_id is None
    assert expectation.section_decision_binding is None

    verification = verify_drawing_artifact(
        result,
        single_part_expectations=result.single_part_expectations,
        current_section_bindings=None,
    )
    part = next(
        artifact for artifact in verification.artifacts
        if artifact.artifact_kind == ARTIFACT_KIND_SINGLE_PART)
    assert all(
        check.code != CHECK_SECTION_DECISION_BINDING for check in part.checks)


class _ResolvingMatcher:
    """The fixture CatalogueMatcher exposes `match`; reconstruction verifies via `resolve`."""

    def __init__(self, base):
        self.base = base
        self.catalogue_version = getattr(base, "catalogue_version", None)

    def match(self, token):
        return self.base.match(token)

    def resolve(self, token):
        asked = str(token).strip()
        row = self.base.match(asked)
        return SectionMatch(
            drawing_token=asked,
            drawing_token_raw=asked,
            catalogue_row=copy.deepcopy(row) if row is not None else None,
            resolution=RESOLUTION_EXACT if row is not None else "NONE",
        )


class _Store:
    """The reconstruction reads a decision row and the member's source drawing."""

    def __init__(self, decision_row, drawing):
        self.decision_row = decision_row
        self.drawing = drawing

    def member_section_decisions_for_project(self, project_id, **kwargs):
        return [self.decision_row]

    def drawing_by_id(self, drawing_id):
        return self.drawing

    def drawing_sets_for_project(self, project_id):
        return [{"id": "set-1"}]

    def project_documents_for_project(self, project_id):
        return [{"id": "doc-1"}]


def test_reconstruction_to_production_dispatch_preserves_the_binding(tmp_path):
    binding = _binding()
    row = {
        "id": "member-1", "mark": "001", "section_name": "250UC73",
        "section_name_raw": "250UC73", "source_drawing_id": "drawing-1",
        "length_mm": 5402.0, "grade": "S355", "quantity": 1, "source_page": 1,
        "project_id": "P",
    }
    decision_row = {
        "id": "decision-1", "project_id": "P", "member_mark": "001",
        "drawing_token": "250UC73", "decision_kind": "RESOLVED_HUMAN",
        "rationale": "why", "review_revision": 0, "reviewer": "reviewer-1",
        "resolved_section_name": "250UC73", "member_id": "member-1",
        "source_drawing_id": "drawing-1", "source_document_id": "doc-1",
        "source_drawing_revision": "A", "decision_sequence": 1,
        "supersedes_decision_id": None, "catalogue_binding": binding,
        "decision_contract_version": 2,
        "recorded_at": "2026-10-20T00:00:00+00:00",
    }
    store = _Store(decision_row, {"id": "drawing-1", "revision": "A"})
    matcher = _ResolvingMatcher(_matcher())

    projected = _apply_section_identities(
        store, "P", {"001": row}, section_matcher=matcher)
    assert projected["001"]["section_decision_binding"] == binding
    assert projected["001"]["member_id"] == "member-1"

    validated = real_member_to_validated_member(projected["001"], matcher)
    assert validated.member_id == "member-1"
    assert validated.section_decision_binding == binding

    pipeline = _auto_pipeline()
    assembly = pipeline.reviewed_assembly
    member = assembly.member_a
    validated = dataclasses.replace(validated, mark=member.mark)
    member = dataclasses.replace(member, validated_member=validated, quantity=1)
    assembly = dataclasses.replace(assembly, member_a=member)
    pipeline = dataclasses.replace(pipeline, reviewed_assembly=assembly)
    gate = evaluate_fabrication_output_gate(pipeline)

    result = dispatch_fabrication_drawing(
        gate, pipeline, tmp_path,
        single_part_member_mark=member.mark,
        pdf_kwargs={"material": "S355"},
    )
    assert result.output_status == OUTPUT_STATUS_GENERATED
    expectation = result.single_part_expectations[0]
    assert expectation.member_id == "member-1"
    assert expectation.section_decision_binding == binding

    verification = verify_drawing_artifact(
        result,
        single_part_expectations=result.single_part_expectations,
        current_section_bindings={"member-1": binding},
    )
    assert _part_binding_check(verification).status == CHECK_PASSED
