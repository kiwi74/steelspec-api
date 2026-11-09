"""MILESTONE 16 (Stage 1) — PROJECT SOURCE-SET ACCOUNTING.

These tests pin the source-set model only:

    exact document identity
    page numbers scoped to their own document
    page-level drawing number/revision preserved verbatim
    missing/ambiguous identities visible
    discovery separate from applicability and approval
    explicit issue conflicts, never a chosen governing issue

No deliverable inventory, project coverage aggregation or acceptance integration is tested
or implemented here.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m16-source-set.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m16-source-set-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.project_source_set import (  # noqa: E402
    APPLICABILITY_CONFIRMED,
    APPLICABILITY_UNCONFIRMED,
    DISCOVERY_DISCOVERED,
    DISCOVERY_READ,
    DOCUMENT_ROLE_UNKNOWN,
    DRAWING_NUMBER_ABSENT,
    DRAWING_NUMBER_AMBIGUOUS,
    PAGE_AMBIGUITY_DRAWING_NUMBER_ABSENT,
    PAGE_AMBIGUITY_DRAWING_NUMBER_AMBIGUOUS,
    PAGE_AMBIGUITY_REVISION_ABSENT,
    DiscoveredSourceDocument,
    PageAmbiguity,
    ProjectSourceSet,
    SourcePageIdentity,
)
from app.accuracy.selby_sheet_005_inventory import (  # noqa: E402
    SELBY_SHEET_005_ISSUES,
    SELBY_SHEET_005_REV_A_ISSUE,
)
from app.cad_engine.source_issue import (  # noqa: E402
    ISSUE_FOR_CONSTRUCTION,
    SOURCE_ISSUE_CURRENT,
    SOURCE_ISSUE_SUPERSEDED,
    SOURCE_ISSUE_UNVERIFIED,
    SourceIssueIdentity,
    SourceIssueRef,
    SourceIssueRegister,
)

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "tests" / "data"

SELBY_CAPTURE_FILES = (
    "selby_square_page_extractions.json",
    "selby_square_pages_6_10_extractions.json",
    "selby_square_pages_11_15_extractions.json",
    "selby_square_pages_16_20_extractions.json",
    "selby_square_pages_21_25_extractions.json",
    "selby_square_pages_26_30_extractions.json",
    "selby_square_pages_31_32_extractions.json",
)

SARSFIELD_CAPTURE_FILES = (
    "sarsfield_fabs_page_extractions.json",
    "sarsfield_assy_page_extractions.json",
    "sarsfield_ga_page_extractions.json",
    "sarsfield_structural_page_extractions.json",
    "sarsfield_pfc_connection_page_extractions.json",
)


def _load(name: str) -> list[dict]:
    return json.loads((DATA / name).read_text())


def _selby_captures() -> list[dict]:
    pages: list[dict] = []
    for name in SELBY_CAPTURE_FILES:
        pages.extend(_load(name))
    return pages


def _fixture_document(name: str) -> DiscoveredSourceDocument:
    captures = _load(name)
    return DiscoveredSourceDocument.from_captures(
        document_id=f"fixture:{name}",
        content_sha256=None,
        source_format="PDF",
        file_name=name,
        page_count=len(captures),
        captures=captures,
        limitations=(
            "fixture identity is a case label, not a content-hash identity; "
            "the source PDF bytes are not supplied to this test",
        ),
    )


def _selby_set() -> ProjectSourceSet:
    document = DiscoveredSourceDocument.from_captures(
        document_id="fixture:selby_square_fabs",
        content_sha256=None,
        source_format="PDF",
        file_name="FABs.pdf",
        page_count=32,
        captures=_selby_captures(),
        limitations=(
            "the repository fixtures cover the 32-page FABs capture set only; "
            "FITs/ASMs/GAs/ISOs are not represented",
        ),
    )
    return ProjectSourceSet(
        project_id="fixture:selby",
        documents=(document,),
        limitations=(
            "discovery and applicability are unconfirmed; no source issue is chosen",
        ),
    )


def _sarsfield_set() -> ProjectSourceSet:
    documents = tuple(_fixture_document(name) for name in SARSFIELD_CAPTURE_FILES)
    return ProjectSourceSet(
        project_id="fixture:sarsfield",
        documents=documents,
        limitations=(
            "five captured documents are present; FITS/ISO/transmittal evidence is not "
            "represented in these fixtures, and no document is confirmed applicable",
        ),
    )


# ======================================================================================
# 1. Valid identity and SHA-256 validation.
# ======================================================================================
def test_identity_and_hash_validation_is_strict():
    document = DiscoveredSourceDocument(
        document_id="doc-1", content_sha256="a" * 64,
        discovery_state=DISCOVERY_DISCOVERED)
    assert document.has_exact_identity is True
    assert document.role == DOCUMENT_ROLE_UNKNOWN
    assert document.applicability_state == APPLICABILITY_UNCONFIRMED

    with pytest.raises(ValueError, match="document_id or a content_sha256"):
        DiscoveredSourceDocument(document_id=None, content_sha256=None)
    with pytest.raises(ValueError, match="SHA-256"):
        DiscoveredSourceDocument(document_id="doc-2", content_sha256="not-a-hash")
    with pytest.raises(ValueError, match="role"):
        DiscoveredSourceDocument(
            document_id="doc-3", role="AUTHORITATIVE")
    with pytest.raises(ValueError, match="applicability_evidence"):
        DiscoveredSourceDocument(
            document_id="doc-4", applicability_state=APPLICABILITY_CONFIRMED)
    with pytest.raises(ValueError, match="positive int"):
        SourcePageIdentity(document_id="doc-1", content_sha256=None, page_number=0)
    with pytest.raises(ValueError, match="source document"):
        SourcePageIdentity(document_id=None, content_sha256=None, page_number=1)
    with pytest.raises(ValueError, match="drawing_number"):
        SourcePageIdentity(
            document_id="doc-1", content_sha256=None, page_number=1,
            drawing_number="   ")

    # Page count is not inferred from the number of captures.
    doc = DiscoveredSourceDocument.from_captures(
        document_id="doc-5", content_sha256=None,
        captures=[{"page_number": 1, "drawing_number": "1", "revision": "A",
                   "parse_failed": False}])
    assert doc.page_count is None


def test_document_role_vocabulary_matches_the_repository():
    from app.engineering_data.repository import DOCUMENT_ROLES

    from app.cad_engine.project_source_set import DOCUMENT_ROLES as SOURCE_ROLES

    assert SOURCE_ROLES == DOCUMENT_ROLES


# ======================================================================================
# 2. The same page number in two documents remains distinct.
# ======================================================================================
def test_same_page_number_in_two_documents_is_not_merged():
    source_set = _sarsfield_set()
    page_six_documents = source_set.documents_with_page(6)
    assert len(page_six_documents) == 4
    assert len({document.document_id for document in page_six_documents}) == 4
    page_six = tuple(
        page for document in page_six_documents for page in document.pages
        if page.page_number == 6)
    assert len(page_six) == 4
    assert all(page.document_id is not None for page in page_six)
    assert len({page.document_id for page in page_six}) == 4


# ======================================================================================
# 3. Equal content hashes identify exact-byte duplicates.
# ======================================================================================
def test_equal_content_hashes_are_exact_duplicates():
    first = DiscoveredSourceDocument(
        document_id="doc-a", content_sha256="a" * 64,
        discovery_state=DISCOVERY_DISCOVERED)
    second = DiscoveredSourceDocument(
        document_id="doc-b", content_sha256="a" * 64,
        discovery_state=DISCOVERY_DISCOVERED)
    source_set = ProjectSourceSet(project_id="P", documents=(first, second))
    groups = source_set.exact_duplicate_groups
    assert len(groups) == 1
    assert {document.document_id for document in groups[0]} == {"doc-a", "doc-b"}
    assert len(source_set.documents) == 2


# ======================================================================================
# 4. Different hashes are not duplicates even with matching filename/revision.
# ======================================================================================
def test_different_hashes_are_not_duplicates_even_with_matching_attributes():
    first = DiscoveredSourceDocument(
        document_id="doc-a", content_sha256="a" * 64,
        file_name="FABs.pdf", revision_label="2",
        discovery_state=DISCOVERY_DISCOVERED)
    second = DiscoveredSourceDocument(
        document_id="doc-b", content_sha256="b" * 64,
        file_name="FABs.pdf", revision_label="2",
        discovery_state=DISCOVERY_DISCOVERED)
    source_set = ProjectSourceSet(project_id="P", documents=(first, second))
    assert source_set.exact_duplicate_groups == ()
    assert len(source_set.documents) == 2


# ======================================================================================
# 5. Page-level drawing numbers and revisions remain unchanged.
# ======================================================================================
def test_selby_page_labels_and_revisions_are_preserved():
    source_set = _selby_set()
    pages = source_set.page_identities
    assert len(pages) == 32
    assert len({page.page_number for page in pages}) == 32
    assert {page.revision for page in pages} == {"A"}
    by_page = {page.page_number: page for page in pages}
    assert by_page[6].drawing_number == "006x"
    assert by_page[7].drawing_number == "007X"
    assert by_page[22].drawing_number == "C1136 022X"
    assert by_page[22].drawing_number_state == DRAWING_NUMBER_AMBIGUOUS


def test_sarsfield_mixed_revisions_are_preserved_per_page():
    captures = _load("sarsfield_structural_page_extractions.json")
    document = _fixture_document("sarsfield_structural_page_extractions.json")
    for capture, page in zip(captures, document.pages):
        assert page.drawing_number == capture.get("drawing_number")
        assert page.revision == capture.get("revision")
    revisions = {page.revision for page in document.pages}
    assert {"05.16", "F", "E", "D", "B", None} <= revisions


# ======================================================================================
# 6. Ambiguous and missing page identities remain visible.
# ======================================================================================
def test_ambiguous_and_missing_page_identities_are_visible():
    selby = _selby_set()
    selby_ambiguities = selby.page_ambiguities
    assert any(
        isinstance(ambiguity, PageAmbiguity)
        and ambiguity.page_number == 22
        and ambiguity.reason == PAGE_AMBIGUITY_DRAWING_NUMBER_AMBIGUOUS
        for ambiguity in selby_ambiguities)

    structural = _fixture_document("sarsfield_structural_page_extractions.json")
    first = structural.pages[0]
    assert first.page_number == 1
    assert first.drawing_number is None
    assert first.drawing_number_state == DRAWING_NUMBER_ABSENT
    assert first.revision is None
    reasons = {ambiguity.reason for ambiguity in structural.page_ambiguities
               if ambiguity.page_number == 1}
    assert PAGE_AMBIGUITY_DRAWING_NUMBER_ABSENT in reasons
    assert PAGE_AMBIGUITY_REVISION_ABSENT in reasons

    pfc = _fixture_document("sarsfield_pfc_connection_page_extractions.json")
    pfc_reasons = {ambiguity.reason for ambiguity in pfc.page_ambiguities}
    assert PAGE_AMBIGUITY_DRAWING_NUMBER_ABSENT in pfc_reasons
    assert PAGE_AMBIGUITY_REVISION_ABSENT in pfc_reasons


# ======================================================================================
# 7. Unknown role and unconfirmed applicability never become authoritative.
# ======================================================================================
def test_fixture_documents_remain_unknown_and_unconfirmed():
    source_set = _sarsfield_set()
    assert len(source_set.documents) == 5
    assert all(document.role == DOCUMENT_ROLE_UNKNOWN for document in source_set.documents)
    assert all(
        document.applicability_state == APPLICABILITY_UNCONFIRMED
        for document in source_set.documents)
    assert source_set.confirmed_applicable_documents == ()
    assert len(source_set.unconfirmed_documents) == 5
    assert not any(document.is_confirmed_applicable for document in source_set.documents)


def test_confirmed_applicability_requires_explicit_evidence_not_discovery():
    with pytest.raises(ValueError, match="applicability_evidence"):
        DiscoveredSourceDocument(
            document_id="doc-1", content_sha256=None,
            discovery_state=DISCOVERY_READ,
            pages=(SourcePageIdentity(
                document_id="doc-1", content_sha256=None, page_number=1,
                drawing_number="1", revision="A"),),
            applicability_state=APPLICABILITY_CONFIRMED)
    confirmed = DiscoveredSourceDocument(
        document_id="doc-2", content_sha256=None,
        discovery_state=DISCOVERY_READ,
        pages=(SourcePageIdentity(
            document_id="doc-2", content_sha256=None, page_number=1,
            drawing_number="1", revision="A"),),
        applicability_state=APPLICABILITY_CONFIRMED,
        applicability_evidence="human decision DEC-1 confirmed this document")
    assert confirmed.is_confirmed_applicable is True


# ======================================================================================
# 8. Conflicting issues remain unresolved without an explicit relationship.
# ======================================================================================
def _issue(document_sha256: str, revision: str, *, supersedes=None) -> SourceIssueIdentity:
    return SourceIssueIdentity(
        document_sha256=document_sha256,
        drawing_number="005",
        revision=revision,
        issue_status=ISSUE_FOR_CONSTRUCTION,
        supersedes=supersedes,
        citation=f"issue {revision} evidence",
    )


def test_conflicting_issues_remain_unresolved():
    first = _issue("a" * 64, "A")
    second = _issue("b" * 64, "2")
    source_set = ProjectSourceSet(
        project_id="P",
        documents=(),
        source_issues=(first, second),
    )
    conflicts = source_set.issue_conflicts
    assert len(conflicts) == 1
    assert conflicts[0].drawing_number == "005"
    assert {issue.revision for issue in conflicts[0].issues} == {"A", "2"}
    register = source_set.issue_register
    assert register.resolve_for(first).status == SOURCE_ISSUE_UNVERIFIED
    assert register.resolve_for(second).status == SOURCE_ISSUE_UNVERIFIED


def test_the_real_selby_issues_remain_a_conflict():
    """The two recorded Selby issues are evidence, not a chosen governing issue."""
    source_set = ProjectSourceSet(
        project_id="SELBY-C1136",
        documents=_selby_set().documents,
        source_issues=SELBY_SHEET_005_ISSUES,
    )
    conflicts = source_set.issue_conflicts
    assert len(conflicts) == 1
    assert conflicts[0].drawing_number == "005"
    assert {issue.revision for issue in conflicts[0].issues} == {"A", "2"}
    assert all(issue.supersedes is None for issue in SELBY_SHEET_005_ISSUES)
    assert source_set.issue_register.resolve_for(
        SELBY_SHEET_005_REV_A_ISSUE).status == SOURCE_ISSUE_UNVERIFIED


# ======================================================================================
# 9. Explicit supersession is respected only when actually supplied.
# ======================================================================================
def test_explicit_supersession_is_respected_only_when_supplied():
    first = _issue("a" * 64, "A")
    second = _issue(
        "b" * 64, "2", supersedes=SourceIssueRef("a" * 64, "005", "A"))
    source_set = ProjectSourceSet(
        project_id="P",
        documents=(),
        source_issues=(first, second),
    )
    assert source_set.issue_conflicts == ()
    register = source_set.issue_register
    assert register.resolve_for(first).status == SOURCE_ISSUE_SUPERSEDED
    assert register.resolve_for(second).status == SOURCE_ISSUE_CURRENT


# ======================================================================================
# 10. Stable, deterministic source-set output.
# ======================================================================================
def test_source_set_output_is_deterministic():
    first = _sarsfield_set()
    second = _sarsfield_set()
    assert first.as_dict() == second.as_dict()
    assert [document.document_id for document in first.documents] == [
        document.document_id for document in second.documents]
    assert [page.as_dict() for page in first.page_identities] == [
        page.as_dict() for page in second.page_identities]

    selby_first = _selby_set()
    selby_second = _selby_set()
    assert selby_first.as_dict() == selby_second.as_dict()
    assert [page.page_number for page in selby_first.page_identities] == list(range(1, 33))
