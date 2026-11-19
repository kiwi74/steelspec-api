"""Status namespace decision (20 Nov 2026): the five evidence words are layer-local.

``OBSERVED``, ``ASSUMED`` and ``CONFIRMED`` are the user-facing evidence statuses
(``evidence_vocabulary``).  The same bare words already mean other things in other
modules (a reviewer accepted a match, a library rule row is confirmed, something was
read from a drawing).  The decision pinned here:

1. The bare words keep their meaning inside the module that uses them.  A new module that
   starts using one must be classified in ``REGISTER`` first.
2. A foreign string or a foreign record can never produce ``CONFIRMED`` or ``ASSUMED`` in the
   evidence layer; ``CONFIRMED`` needs a real, sealed ``ConfirmationRecord``.
3. An evidence status that leaves its layer as text is written ``evidence.v1:<STATUS>``.
4. Only the evidence layer reads the ``user_facing_status`` key.
"""
from __future__ import annotations

import ast
import pathlib
import re

import pytest

from app.cad_engine import evidence_promotion as ep
from app.cad_engine import evidence_vocabulary as ev
from app.cad_engine.evidence_vocabulary import (
    ASSUMED, CONFIRMED, OBSERVED, UNRESOLVED,
    Assumption, ConfirmationRefused, EvidenceDisposition, EvidenceRuleViolation,
    legacy_to_user_facing, promotion_to_user_facing,
)
from app.cad_engine.field_evidence_status import FACT
from app.cad_engine.geometry_evidence import (
    GeometryField, GeometryRefused, GeometrySource, assumed_field, fact_field,
)
from tests.confirmation_test_support import synthetic_confirmation

APP = pathlib.Path(__file__).resolve().parent.parent / "app"
WORDS = ("OBSERVED", "ASSUMED", "CONFIRMED")

EVIDENCE_LAYER = "the M2 evidence status (evidence layer)"
REVIEW_ACTION = "a reviewer's CONFIRM action on a model item (no role or authority check)"
IDENTITY_MATCH = "a reviewer accepted an identity match (not independent verification)"
LIBRARY_RULE = "a shop-library rule row is confirmed"
DRAWING_OBSERVATION = "read from the drawing or plan (an observation record)"
TEXT_MARKER = "a text marker in a grade string"

#: Every exact string literal ``"OBSERVED"``/``"ASSUMED"``/``"CONFIRMED"`` under app/ (docstrings
#: excluded), with the meaning that module gives it.  Adding a use means classifying it here.
REGISTER: dict[tuple[str, str], str] = {
    ("accuracy/reading_eval.py", "ASSUMED"): TEXT_MARKER,
    ("cad_engine/a006_identity_matching.py", "CONFIRMED"): IDENTITY_MATCH,
    ("cad_engine/a006_member_location_evidence.py", "OBSERVED"): DRAWING_OBSERVATION,
    ("cad_engine/controlled_fabrication_drawing.py", "CONFIRMED"): REVIEW_ACTION,
    ("cad_engine/controlled_fabrication_drawing.py", "OBSERVED"): DRAWING_OBSERVATION,
    ("cad_engine/design_annotation_extraction.py", "OBSERVED"): DRAWING_OBSERVATION,
    ("cad_engine/design_evidence_reconciliation.py", "OBSERVED"): DRAWING_OBSERVATION,
    ("cad_engine/detail38_evidence_closure.py", "CONFIRMED"): REVIEW_ACTION,
    ("cad_engine/engineer_review_package.py", "CONFIRMED"): REVIEW_ACTION,
    ("cad_engine/evidence_promotion.py", "OBSERVED"): EVIDENCE_LAYER,
    ("cad_engine/evidence_vocabulary.py", "ASSUMED"): EVIDENCE_LAYER,
    ("cad_engine/evidence_vocabulary.py", "CONFIRMED"): EVIDENCE_LAYER,
    ("cad_engine/evidence_vocabulary.py", "OBSERVED"): EVIDENCE_LAYER,
    ("cad_engine/field_evidence_status.py", "ASSUMED"): EVIDENCE_LAYER,
    ("cad_engine/field_evidence_status.py", "CONFIRMED"): EVIDENCE_LAYER,
    ("cad_engine/field_evidence_status.py", "OBSERVED"): EVIDENCE_LAYER,
    ("cad_engine/member_evidence_integration.py", "OBSERVED"): DRAWING_OBSERVATION,
    ("cad_engine/member_geometry_reconstruction.py", "OBSERVED"): DRAWING_OBSERVATION,
    ("cad_engine/member_occurrence_spatial_evidence.py", "OBSERVED"): DRAWING_OBSERVATION,
    ("cad_engine/member_spatial_association.py", "OBSERVED"): DRAWING_OBSERVATION,
    ("cad_engine/recovered_evidence_admission.py", "OBSERVED"): DRAWING_OBSERVATION,
    ("cad_engine/review_answers_ingest.py", "CONFIRMED"): REVIEW_ACTION,
    ("cad_engine/shop_library_store.py", "CONFIRMED"): LIBRARY_RULE,
    ("cad_engine/structural_assembly_model.py", "CONFIRMED"): REVIEW_ACTION,
    ("cad_engine/structural_assembly_model.py", "OBSERVED"): DRAWING_OBSERVATION,
    ("cad_engine/structural_connection_interpretation.py", "CONFIRMED"): REVIEW_ACTION,
    ("cad_engine/structural_connection_interpretation.py", "OBSERVED"): DRAWING_OBSERVATION,
    ("cad_engine/structural_connection_interpretation_verifier.py", "OBSERVED"): DRAWING_OBSERVATION,
    ("cad_engine/structural_member_schedule.py", "OBSERVED"): DRAWING_OBSERVATION,
    ("cad_engine/structural_member_schedule_verifier.py", "OBSERVED"): DRAWING_OBSERVATION,
    ("cad_engine/structural_reviewed_model.py", "CONFIRMED"): REVIEW_ACTION,
    ("cad_engine/structural_reviewed_model_verifier.py", "CONFIRMED"): REVIEW_ACTION,
    ("cad_engine/structural_spatial_model.py", "OBSERVED"): DRAWING_OBSERVATION,
    ("cad_engine/whole_project_completeness.py", "OBSERVED"): DRAWING_OBSERVATION,
    ("drawing_generator/member_review_sheet.py", "OBSERVED"): DRAWING_OBSERVATION,
}

#: Modules that may read the ``user_facing_status`` key or import the evidence words.
EVIDENCE_LAYER_MODULES = {
    "cad_engine/evidence_promotion.py", "cad_engine/evidence_vocabulary.py",
    "cad_engine/field_evidence_status.py", "cad_engine/geometry_evidence.py",
}


def _docstring_ids(tree: ast.AST) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if (body and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)):
                ids.add(id(body[0].value))
    return ids


def _string_uses(words: tuple[str, ...]) -> dict[str, set[str]]:
    """{relative module path: {words used as exact string literals}} under app/."""
    found: dict[str, set[str]] = {}
    for path in sorted(APP.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        rel = path.relative_to(APP).as_posix()
        try:
            tree = ast.parse(text)
        except SyntaxError:
            # A file this interpreter cannot parse (newer syntax): fall back to its text.
            hits = {w for w in words if re.search(rf"""["']{w}["']""", text)}
            if hits:
                found[rel] = hits
            continue
        skip = _docstring_ids(tree)
        hits = {
            node.value for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
            and node.value in words and id(node) not in skip}
        if hits:
            found[rel] = hits
    return found


# 1. The collision register ------------------------------------------------------------

def test_every_use_of_a_bare_evidence_word_is_classified():
    found = {(rel, word) for rel, hits in _string_uses(WORDS).items() for word in hits}
    unclassified = sorted(found - set(REGISTER))
    assert not unclassified, (
        "a module uses OBSERVED/ASSUMED/CONFIRMED as a bare status string without being "
        f"classified in REGISTER (decide what it means there first): {unclassified}")


def test_the_register_has_no_stale_entries():
    found = {(rel, word) for rel, hits in _string_uses(WORDS).items() for word in hits}
    stale = sorted(set(REGISTER) - found)
    assert not stale, f"REGISTER names uses that no longer exist: {stale}"


def test_only_the_evidence_layer_means_the_evidence_status():
    for (rel, _word), meaning in REGISTER.items():
        assert (meaning == EVIDENCE_LAYER) == (rel in EVIDENCE_LAYER_MODULES), rel


def test_only_the_evidence_layer_imports_the_evidence_words():
    importers: dict[str, set[str]] = {}
    for path in sorted(APP.rglob("*.py")):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module in (
                    "app.cad_engine.field_evidence_status", "app.cad_engine.evidence_vocabulary"):
                names = {a.name for a in node.names} & set(WORDS)
                if names:
                    importers.setdefault(path.relative_to(APP).as_posix(), set()).update(names)
    assert set(importers) <= EVIDENCE_LAYER_MODULES, sorted(set(importers) - EVIDENCE_LAYER_MODULES)


def test_only_the_evidence_layer_reads_the_user_facing_status_key():
    readers = set(_string_uses(("user_facing_status",)))
    assert readers <= EVIDENCE_LAYER_MODULES, sorted(readers - EVIDENCE_LAYER_MODULES)


# 2. Foreign strings and foreign records never produce CONFIRMED or ASSUMED -------------

FOREIGN_CONFIRMED_STRINGS = [
    "CONFIRMED", "confirmed", "Confirmed", " CONFIRMED ", "CORRECTED", "CONFIRM",
    "ASSUMED_STANDARD_PRACTICE", "evidence.v1:CONFIRMED", "", None, True, 1,
]


@pytest.mark.parametrize("foreign", FOREIGN_CONFIRMED_STRINGS)
def test_a_foreign_status_string_never_becomes_confirmed(foreign):
    for kwargs in ({}, dict(source_present=True, value_present=True, calculation_present=True)):
        disposition = legacy_to_user_facing(foreign, **kwargs)
        assert disposition.status != CONFIRMED
        assert disposition.status != ASSUMED


class _DuckValid:
    valid = True


def _foreign_records():
    return [
        ep.AuthoritySupport(signed=True, document_verified=True),
        _DuckValid(),
        {"status": "CONFIRMED", "decision": "CONFIRMED", "valid": True},
        "CONFIRMED",
        object(),
    ]


@pytest.mark.parametrize("record", _foreign_records(), ids=lambda r: type(r).__name__)
@pytest.mark.parametrize("legacy", [FACT, "CONFIRMED"])
def test_a_foreign_record_in_the_confirmation_slot_is_not_a_confirmation(record, legacy):
    disposition = legacy_to_user_facing(
        legacy, source_present=True, value_present=True, confirmation=record)
    assert disposition.status == UNRESOLVED
    assert disposition.blocked is True
    assert disposition.confirmation is None


@pytest.mark.parametrize("record", _foreign_records(), ids=lambda r: type(r).__name__)
def test_a_foreign_record_in_the_assumption_slot_is_not_an_assumption(record):
    for legacy in ("ASSUMED", "INFERENCE"):
        disposition = legacy_to_user_facing(legacy, assumption=record)
        assert disposition.status == UNRESOLVED
        assert disposition.assumption is None


@pytest.mark.parametrize("record", _foreign_records(), ids=lambda r: type(r).__name__)
def test_a_disposition_cannot_be_built_on_a_foreign_record(record):
    with pytest.raises(ConfirmationRefused):
        EvidenceDisposition(status=CONFIRMED, legacy_status=FACT, confirmation=record)
    with pytest.raises(EvidenceRuleViolation):
        EvidenceDisposition(status=ASSUMED, legacy_status="ASSUMED", assumption=record)


def _source() -> GeometrySource:
    return GeometrySource(
        source_id="synthetic-source", file_name="source.pdf", role="DESIGN_STRUCTURAL",
        drawing_number="S401", revision="E", page_number=12, detail_reference="24/S101")


@pytest.mark.parametrize("record", _foreign_records()[:2], ids=lambda r: type(r).__name__)
def test_a_geometry_field_refuses_a_foreign_confirmation_or_assumption(record):
    with pytest.raises(ConfirmationRefused):
        fact_field("PART", "P1", "thickness_mm", 8, source=_source(),
                   project_id="P-SYNTHETIC", confirmation=record)
    with pytest.raises(GeometryRefused):
        assumed_field("PART", "P1", "thickness_mm", 8, assumption=record)


def test_a_real_confirmation_and_assumption_still_work():
    record = synthetic_confirmation(field="thickness_mm", value=8, entity_id="P1")
    field = fact_field("PART", "P1", "thickness_mm", 8, source=_source(),
                       project_id=record.project_id, confirmation=record)
    assert field.user_facing_status == CONFIRMED
    assumption = Assumption(rule_id="R4", source_citation="S001 note 4",
                            drawing_flag="A1: ASSUMED R4 - CONFIRM AT ENGINEER APPROVAL")
    assert legacy_to_user_facing("ASSUMED", assumption=assumption).status == ASSUMED


def _claim(source_status: str, confirmation=None) -> ep.EvidenceClaim:
    source = ep.SourceAddress(
        source_id="synthetic-source", file_name="source.pdf", role="DESIGN_STRUCTURAL",
        sha256="2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7",
        page_number=12, drawing_number="S401", revision="E", detail_reference="24/S101",
        bbox=(10.0, 20.0, 30.0, 40.0))
    return ep.EvidenceClaim(
        entity_type="PART", entity_id="SS-PT-T1", field="outline_thickness_mm", value=8,
        source_status=source_status, authority=ep.AUTHORITY_SOURCE_SUPPORTED, source=source,
        supporting_text="180x70x8 CLEAT", method="OCR_CALLOUT", detail_scope="24/S101",
        origin="TEST", confirmation=confirmation)


@pytest.mark.parametrize("record", _foreign_records(), ids=lambda r: type(r).__name__)
def test_a_foreign_record_on_a_promoted_claim_is_not_a_confirmation(record):
    decision = ep.PromotionDecision(
        claim=_claim("A_PRINTED_FACT", confirmation=record),
        status=ep.PROMOTED_FACT, reasons=())
    disposition = promotion_to_user_facing(decision, project_id="P-SYNTHETIC")
    assert disposition.status == UNRESOLVED
    assert disposition.status != CONFIRMED


@pytest.mark.parametrize("promotion_status", [ep.PROMOTED_FACT, ep.CANDIDATE])
def test_a_source_status_of_confirmed_is_never_carried_through(promotion_status):
    decision = ep.PromotionDecision(
        claim=_claim("CONFIRMED"), status=promotion_status, reasons=())
    disposition = promotion_to_user_facing(decision, project_id="P-SYNTHETIC")
    assert disposition.status != CONFIRMED
    assert disposition.confirmation is None
    if promotion_status == ep.CANDIDATE:
        assert disposition.reason == "CONFIRMED_SOURCE_NOT_PROMOTED"


# 3. The namespaced text form ----------------------------------------------------------

@pytest.mark.parametrize("status", ev.USER_FACING_STATUSES)
def test_a_qualified_status_round_trips(status):
    text = ev.qualified_evidence_status(status)
    assert text == f"evidence.v1:{status}"
    assert ev.parse_qualified_evidence_status(text) == status


@pytest.mark.parametrize("bare", [
    "CONFIRMED", "OBSERVED", "evidence.v1:", "evidence.v1:confirmed", "evidence.v1: CONFIRMED",
    "evidence.v2:CONFIRMED", "review.v1:CONFIRMED", "evidence.v1:FACT",
    "evidence.v1:CONFIRMED ", None, 1, ["evidence.v1:CONFIRMED"],
])
def test_a_bare_or_foreign_text_is_refused_by_the_parser(bare):
    with pytest.raises(ValueError):
        ev.parse_qualified_evidence_status(bare)


@pytest.mark.parametrize("not_a_status", ["FACT", "CONFIRM", "confirmed", None, 1, ""])
def test_only_the_five_statuses_can_be_qualified(not_a_status):
    with pytest.raises(ValueError):
        ev.qualified_evidence_status(not_a_status)


def test_a_qualified_confirmed_is_a_label_not_a_credential():
    text = ev.qualified_evidence_status(CONFIRMED)
    assert legacy_to_user_facing(text, source_present=True, value_present=True).status == UNRESOLVED
    assert ev.parse_qualified_evidence_status(text) == CONFIRMED
    assert legacy_to_user_facing(
        ev.parse_qualified_evidence_status(text), source_present=True,
        value_present=True).status == UNRESOLVED
