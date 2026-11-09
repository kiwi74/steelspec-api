"""STAGE 5B — BINDING AN EXPECTATION SET TO THE SOURCE DOCUMENT'S OWN BYTES.

WHAT THIS PROVES
================
An expectation set may now name the SOURCE PDF it was recorded against, using the existing J61
identity — `project_documents.content_sha256`, the SHA-256 of the file's own bytes. The scope is
additive and fail-closed:

  * a set that names a document matches ONLY a caller stating that exact hash;
  * a caller stating a different hash, or NO hash, is not given it;
  * an UNSCOPED set is unaffected — every expectation recorded before this scope existed keeps its
    exact behaviour — and the Stage 0 project scope still holds independently;
  * more than one matching set is REFUSED rather than silently chosen between;
  * the five statuses, the Stage 4F reasons and the qualification wording are untouched.

WHAT IT DOES NOT CLAIM
======================
A matching hash is a statement about the FILE and nothing else. It does not establish human-review
provenance, does not identify which drawing inside a multi-drawing PDF a set belongs to, and does
not replace the reading, drawing, page, revision or reference scopes. Nothing was re-recorded and
no existing set was scoped: the registry is untouched, and production expectations remain unscoped.

READ-ONLY: no capture, source PDF, external fixture, production data or migration is touched. The
byte-hash tests use temporary files created by the test itself.
"""
from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("SUPABASE_URL", "https://source-document-binding.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "source-document-binding-placeholder")

import pytest  # noqa: E402

from app.accuracy.sarsfield_set import sarsfield_documents  # noqa: E402
from app.drawing_reading.source_document import source_document_sha256_of_bytes  # noqa: E402
from app.production_review.project_workflow_reconstruction import (  # noqa: E402
    _source_document_sha256,
)
from app.validation import evidence_quality as eq  # noqa: E402
from app.validation.evidence_quality_context import quality_for_reconstruction  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
PROJECT = "P-1"
HASH_A = "a" * 64
HASH_B = "b" * 64


def _reading():
    """The S401 reading — a REAL content identity, from the authorized fixtures."""
    return sarsfield_documents()["structure"]


def _set(*, project_id=None, document_sha256=None, expectations=()):
    return eq.SourceExpectationSet(
        identity=eq.reading_identity(_reading()), expectations=tuple(expectations),
        project_id=project_id, source_document_sha256=document_sha256)


# ======================================================================================
# 1 — one hashing rule, never a second implementation.
# ======================================================================================
class TestOneHashingRule:
    def test_the_document_bytes_rule_is_defined_in_exactly_one_module(self):
        """Other modules hash OTHER things (a snapshot digest, an artifact's bytes); the rule for
        a SOURCE DOCUMENT's bytes has exactly one definition."""
        owners = sorted(
            str(path.relative_to(REPO)) for path in (REPO / "app").rglob("*.py")
            if "def source_document_sha256_of_bytes(" in path.read_text(encoding="utf-8"))
        assert owners == ["app/drawing_reading/source_document.py"], owners

    def test_the_path_variant_delegates_rather_than_reimplementing(self):
        source = (REPO / "app" / "drawing_reading" / "pdf_annotation_extractor.py").read_text()
        body = source[source.index("def source_document_sha256("):]
        body = body[:body.index("\ndef ", 10)]
        assert "source_document_sha256_of_bytes(" in body
        assert "hashlib" not in body

    def test_identical_bytes_agree_and_changed_bytes_do_not(self, tmp_path):
        one = tmp_path / "one.pdf"
        two = tmp_path / "two.pdf"
        changed = tmp_path / "changed.pdf"
        one.write_bytes(b"%PDF-1.7 same bytes")
        two.write_bytes(b"%PDF-1.7 same bytes")
        changed.write_bytes(b"%PDF-1.7 same byteS")
        assert source_document_sha256_of_bytes(one.read_bytes()) == \
            source_document_sha256_of_bytes(two.read_bytes())
        assert source_document_sha256_of_bytes(one.read_bytes()) != \
            source_document_sha256_of_bytes(changed.read_bytes())
        # the digest is a property of the bytes, never of the path
        assert source_document_sha256_of_bytes(one.read_bytes()) == \
            source_document_sha256_of_bytes(b"%PDF-1.7 same bytes")


# ======================================================================================
# 2-4 — the document scope, matching and failing closed.
# ======================================================================================
class TestTheDocumentScope:
    def test_a_document_scoped_set_matches_its_exact_hash(self):
        sets = (_set(document_sha256=HASH_A),)
        assert eq.resolve_set(_reading(), sets, project_id=PROJECT, document_sha256=HASH_A) \
            is sets[0]

    def test_a_different_hash_does_not_match(self):
        sets = (_set(document_sha256=HASH_A),)
        assert eq.resolve_set(_reading(), sets, project_id=PROJECT, document_sha256=HASH_B) is None

    def test_no_caller_hash_does_not_match_a_document_scoped_set(self):
        sets = (_set(document_sha256=HASH_A),)
        assert eq.resolve_set(_reading(), sets, project_id=PROJECT) is None
        assert eq.resolve_set(_reading(), sets, project_id=PROJECT, document_sha256=None) is None

    def test_a_null_or_empty_caller_hash_does_not_match(self):
        sets = (_set(document_sha256=HASH_A),)
        assert eq.resolve_set(_reading(), sets, project_id=PROJECT, document_sha256="") is None

    def test_the_comparison_is_exactly_one_string_equal(self):
        """Not a prefix, not case-folded, not trimmed."""
        sets = (_set(document_sha256=HASH_A),)
        for other in (HASH_A.upper(), HASH_A[:63], HASH_A + "a", " " + HASH_A):
            assert eq.resolve_set(_reading(), sets, project_id=PROJECT,
                                  document_sha256=other) is None, other


# ======================================================================================
# 5-7 — unscoped sets, the project scope, and ambiguity.
# ======================================================================================
class TestUnscopedProjectAndAmbiguity:
    def test_an_unscoped_set_matches_whatever_the_caller_states(self):
        sets = (_set(),)                                    # no project, no document
        for kwargs in ({}, {"project_id": PROJECT}, {"document_sha256": HASH_A},
                       {"project_id": PROJECT, "document_sha256": HASH_B}):
            assert eq.resolve_set(_reading(), sets, **kwargs) is sets[0], kwargs

    def test_the_project_scope_still_holds_independently_of_the_document(self):
        sets = (_set(project_id="P-1", document_sha256=HASH_A),)
        assert eq.resolve_set(_reading(), sets, project_id="P-1",
                              document_sha256=HASH_A) is sets[0]
        assert eq.resolve_set(_reading(), sets, project_id="P-2",
                              document_sha256=HASH_A) is None      # right file, wrong project
        assert eq.resolve_set(_reading(), sets, project_id="P-1",
                              document_sha256=HASH_B) is None      # right project, wrong file
        assert eq.resolve_set(_reading(), sets, document_sha256=HASH_A) is None  # no project

    def test_two_matching_sets_are_refused_rather_than_chosen_between(self):
        """One unscoped set and one scoped to the caller's hash both claim this reading: a choice
        made here would be a silent pick, so it fails closed."""
        sets = (_set(), _set(document_sha256=HASH_A))
        assert eq.resolve_set(_reading(), sets, project_id=PROJECT,
                              document_sha256=HASH_A) is None
        # …and with a hash that only the unscoped set admits, there is exactly one match again.
        assert eq.resolve_set(_reading(), sets, project_id=PROJECT,
                              document_sha256=HASH_B) is sets[0]

    def test_the_registry_is_untouched_and_every_recorded_set_is_unscoped(self):
        from app.validation.source_expectation_registry import registered_sets

        for recorded in registered_sets():
            assert recorded.source_document_sha256 is None, recorded.name


# ======================================================================================
# 8 — the contract is unchanged.
# ======================================================================================
class TestTheContractIsUnchanged:
    def test_the_five_statuses_and_their_wording(self):
        assert eq.EVIDENCE_STATUSES == (eq.AGREES, eq.DISAGREES, eq.UNRESOLVED,
                                        eq.NOT_IN_CAPTURE, eq.NOT_EVALUATED)
        assert "not a guarantee of engineering correctness" in eq.qualification_text(eq.AGREES)

    def test_the_reason_vocabulary(self):
        assert eq.REASONS == (eq.REASON_NONE, eq.REASON_NO_EXPECTATION_SET,
                              eq.REASON_ADDRESS_NOT_RECORDED, eq.REASON_IDENTITY_MISSING,
                              eq.REASON_WRONG_FIELD_KIND, eq.REASON_EVIDENCE_UNAVAILABLE)

    def test_a_missing_document_hash_is_no_expectation_set_not_a_new_status(self):
        quality = eq.assess(_reading(), (_set(document_sha256=HASH_A),),
                            project_id=PROJECT, document_sha256=HASH_B)
        assert quality.evaluated is False
        assert quality.status_for(eq.ADDRESS_CONNECTION_DETAIL, 12, "29/S102",
                                  eq.FIELD_BOLT_SIZES) == eq.NOT_EVALUATED
        assert quality.status_for(eq.ADDRESS_CONNECTION_DETAIL, 12, "29/S102",
                                  eq.FIELD_BOLT_SIZES) != eq.AGREES
        assert quality.reason_for(eq.ADDRESS_CONNECTION_DETAIL, 12, "29/S102",
                                  eq.FIELD_BOLT_SIZES) == eq.REASON_NO_EXPECTATION_SET

    def test_the_quality_context_forwards_the_hash(self):
        anchor = SimpleNamespace(drawing_id="D-S401", project_id=PROJECT,
                                 accumulated=SimpleNamespace(pages=_reading()))
        admits = quality_for_reconstruction(anchor, project_id=PROJECT,
                                            expectation_sets=(_set(document_sha256=HASH_A),),
                                            document_sha256=HASH_A)
        refuses = quality_for_reconstruction(anchor, project_id=PROJECT,
                                             expectation_sets=(_set(document_sha256=HASH_A),),
                                             document_sha256=HASH_B)
        assert admits["D-S401"].evaluated is True
        assert refuses["D-S401"].evaluated is False


# ======================================================================================
# 9-10 — the caller's read, and the flows that have no document at all.
# ======================================================================================
class _Store:
    def __init__(self, document):
        self._document = document

    def document_for_drawing(self, drawing_id):
        return self._document


class _RaisingStore:
    def document_for_drawing(self, drawing_id):
        raise RuntimeError("the store is unavailable")


class TestTheCallersRead:
    def test_the_document_hash_is_read_from_the_drawing_link(self):
        assert _source_document_sha256(_Store({"content_sha256": HASH_A}), "D-1") == HASH_A

    def test_every_case_that_cannot_establish_the_identity_supplies_no_hash(self):
        for store, label in (
                (_Store({"content_sha256": None}), "a NULL hash — identity not proven"),
                (_Store({}), "a row with no hash column"),
                (_Store(None), "a drawing that names no document (DXF / pre-J61)"),
                (_RaisingStore(), "a read that fails"),
                (SimpleNamespace(), "a store with no document read at all"),
                (None, "no store at all")):
            assert _source_document_sha256(store, "D-1") is None, label

    def test_a_caller_with_no_hash_still_matches_every_unscoped_expectation(self):
        """The compatibility guarantee: a DXF or pre-J61 flow states no hash, and the existing
        unscoped sets behave exactly as they did."""
        sets = (_set(),)
        assert eq.resolve_set(_reading(), sets, project_id=PROJECT,
                              document_sha256=_source_document_sha256(None, "D-1")) is sets[0]

    def test_a_document_scoped_set_never_matches_a_caller_with_no_hash(self):
        sets = (_set(document_sha256=HASH_A),)
        assert eq.resolve_set(_reading(), sets, project_id=PROJECT,
                              document_sha256=_source_document_sha256(_Store(None), "D-1")) is None


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-q"]))
