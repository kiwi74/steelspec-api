"""STAGE 51K3 — SOURCE-BYTE-BOUND SCHEDULES AND PACKAGES.

WHAT THIS FILE PROVES
=====================
Source-document identity is a MANDATORY, end-to-end contract for both composition paths:

  * a SOURCE-SCOPED assembly schedule/package reads and hashes the addressed document's
    bytes before it produces output;
  * a PROJECT-WIDE assembly schedule/package reads and hashes EVERY contributing
    document — not only a primary one — before it produces output;
  * an extraction, continuation or retry verifies the bytes it actually read against the
    addressed document's server-recorded content hash and DOCUMENT page count;
  * the manifest records the document identities and hashes that were actually read and
    matched, with the drawing/set/page lineage each contributed;
  * a page that prints no drawing number is never given the document's first-page number.

The A006 evidence is the repository's real Sarsfield capture fixtures; the source bytes are
the real local PDFs, hashed at test time. Every store here is an EXPLICITLY ISOLATED,
LOCAL, IN-PROCESS test store. No production record, database, Storage, model or credential
is touched.

WHAT THIS DOES NOT PROVE
========================
No engineering or dimensional verification, no source AUTHENTICITY, no 7AG, no fabrication
readiness. A byte MATCH means only that the bytes read during this build hash to the
server-recorded document hash. A006 remains blocked by missing catalogue properties
(230X75PFC / 055X) and unresolved welded-connection evidence.
"""
from __future__ import annotations

import hashlib
import io
import json
import types
import zipfile

import pytest
from pypdf import PdfReader

from app.cad_engine.source_byte_identity import (
    SOURCE_BYTE_MATCH,
    SOURCE_BYTE_MISMATCH,
)
from app.production_assembly_schedule import (
    NO_DECISIONS,
    SOURCE_SCOPE_CONTENT_UNPROVEN,
    SOURCE_SCOPE_PAGE_COUNT_UNPROVEN,
    SOURCE_SCOPE_PAGE_OUT_OF_RANGE,
    SOURCE_SCOPE_REVISION_CONFLICT,
    ScheduleScopeRefused,
    SourceDocumentAddress,
    resolve_source_document_scope,
)
from app.production_extraction_source import (
    EXTRACTION_SOURCE_BYTE_MISMATCH,
    EXTRACTION_SOURCE_DOCUMENT_UNKNOWN,
    EXTRACTION_SOURCE_IDENTITY_UNPROVEN,
    EXTRACTION_SOURCE_PAGE_COUNT_MISMATCH,
    EXTRACTION_SOURCE_STORAGE_MISMATCH,
    SourceByteVerificationRefused,
    verify_source_bytes_for_document,
)
from app.production_shop_drawing_package import (
    CATALOGUE_SECTION_MISSING,
    CONNECTION_DRAWINGS_NOT_INCLUDED,
    FABRICATION_READY_NOT_CLAIMED,
    SHOP_DRAWING_PACKAGE_SOURCE_BYTE_MISMATCH,
    ShopDrawingPackageRefused,
    build_shop_drawing_package,
    _page_drawing_label,
)
from app.production_source_byte_identity import (
    SOURCE_DOCUMENT_BYTES_UNAVAILABLE,
    SOURCE_DOCUMENT_IDENTITY_UNPROVEN,
    SOURCE_DOCUMENT_LINEAGE_INCONSISTENT,
    SOURCE_DOCUMENT_PAGE_COUNT_UNPROVEN,
    SOURCE_DOCUMENT_PAGE_OUT_OF_RANGE,
    SourceDocumentIdentityRefused,
    check_project_source_identities,
    validate_project_source_identity_block,
)
from app.validation.page_windows import ContinuationRefused
from app.validation.parse_failures import RetryRefused
from tests import production_review_auth as auth
from tests.source_identity_helpers import (
    SOURCE_DIR,
    available,
    identified_sarsfield_store,
    read_registered_source,
)
from tests.test_real_world_production_shop_drawing_package import (
    OWNER,
    PROJECT_ROW,
    _client,
)
from tests.test_real_world_assembly_decision_wiring import _all_three, _readers
from tests.test_real_world_assembly_schedule_source import (
    PROJECT,
    SARSFIELD_FILES,
    _project_store,
)
from app.production_assembly_schedule import approved_decisions_for_project
from app.engineering_data.section_catalogue import CatalogueMatcher

A006 = "A006"
ASSY_PAGE = 6
ASSY_SHA256 = "ae5a9891062d1553b4157cc0c7f183886ff5ff386b838ad54de397a58ee93c14"
FABS_SHA256 = "cd301684f04c6f4b67d90c0571006e9759d4393f6eda65ec131bf3953b5beb7a"
ASSY_PDF = SOURCE_DIR / "ASSY.pdf"

needs_sources = pytest.mark.skipif(
    not available(),
    reason=(
        f"the verified Sarsfield source PDFs are not present in {SOURCE_DIR}; the "
        "byte-anchored checks are SKIPPED, not passed"
    ),
)


def _identified_store(**kwargs):
    return identified_sarsfield_store(
        _project_store(*SARSFIELD_FILES), project_id=PROJECT, **kwargs)


def _document(store, document_id):
    return next(row for row in store._documents if row["id"] == document_id)


def _decisions():
    return approved_decisions_for_project(PROJECT, readers=_readers(_all_three()))


def _build(tmp_path, *, store=None, scope=None, reader=read_registered_source,
           assembly=A006, output_dir=None, decisions=None):
    return build_shop_drawing_package(
        PROJECT,
        assembly,
        output_dir=output_dir if output_dir is not None else tmp_path,
        repository=store if store is not None else _identified_store(),
        matcher=CatalogueMatcher(),
        decisions=_decisions() if decisions is None else decisions,
        source_scope=scope,
        source_reader=reader,
    )


def _names(package):
    return zipfile.ZipFile(io.BytesIO(package.zip_bytes)).namelist()


class _MislabeledLineageStore:
    """The identified store, with one drawing's captures filed under another lineage."""

    def __init__(self, inner, drawing_id="drawing-1", wrong_drawing_id="drawing-2"):
        self._inner = inner
        self._drawing_id = drawing_id
        self._wrong_drawing_id = wrong_drawing_id

    def page_extraction_captures_for_drawing(self, drawing_id):
        rows = self._inner.page_extraction_captures_for_drawing(drawing_id)
        if drawing_id == self._drawing_id:
            return [{**dict(row), "drawing_id": self._wrong_drawing_id} for row in rows]
        return rows

    def __getattr__(self, name):
        return getattr(self._inner, name)


# ======================================================================================
# 1. PROJECT-WIDE COMPOSITION IS BOUND TO EVERY CONTRIBUTING DOCUMENT.
# ======================================================================================
@needs_sources
class TestProjectWideCompositionIsBound:
    def test_all_contributing_documents_are_read_and_matched(self, tmp_path):
        seen = []

        def reader(path):
            seen.append(path)
            return read_registered_source(path)

        package = _build(tmp_path, reader=reader)
        assert len(seen) == 5
        block = package.manifest["source_documents"]
        assert block["status"] == SOURCE_BYTE_MATCH
        assert block["document_count"] == 5
        documents = {row["document_id"]: row for row in block["documents"]}
        assert set(documents) == {
            "document-1", "document-2", "document-3", "document-4", "document-5"}
        assert documents["document-1"]["computed"]["content_sha256"] == ASSY_SHA256
        assert documents["document-2"]["computed"]["content_sha256"] == FABS_SHA256
        assert documents["document-1"]["computed"]["page_count"] == 7
        assert documents["document-2"]["computed"]["page_count"] == 51
        # Every recorded document hash is the hash of its REAL bytes.
        for name, row in zip(
                ("ASSY.pdf", "FABS.pdf", "GA.pdf",
                 "38958_60 Sarsfield Structural drawings.pdf",
                 "PFC Connection Detail 30:5:18.pdf"),
                [documents[f"document-{index}"] for index in range(1, 6)]):
            expected = hashlib.sha256((SOURCE_DIR / name).read_bytes()).hexdigest()
            assert row["computed"]["content_sha256"] == expected
            assert row["recorded"]["content_sha256"] == expected

    def test_the_manifest_records_each_documents_lineage_and_pages(self, tmp_path):
        package = _build(tmp_path)
        documents = package.manifest["source_documents"]["documents"]
        for row in documents:
            assert row["lineages"]
            for lineage in row["lineages"]:
                assert lineage["drawing_id"]
                assert lineage["drawing_set_id"]
                assert lineage["page_numbers"]

    def test_a_missing_document_hash_refuses_the_build(self, tmp_path):
        store = _identified_store()
        _document(store, "document-1")["content_sha256"] = None
        out = tmp_path / "out"
        with pytest.raises(ShopDrawingPackageRefused) as caught:
            _build(out, store=store, output_dir=out)
        assert caught.value.code == SOURCE_DOCUMENT_IDENTITY_UNPROVEN
        assert not out.exists()

    def test_an_incorrect_document_hash_refuses_the_build(self, tmp_path):
        store = _identified_store()
        _document(store, "document-1")["content_sha256"] = "0" * 64
        out = tmp_path / "out"
        with pytest.raises(ShopDrawingPackageRefused) as caught:
            _build(out, store=store, output_dir=out)
        assert caught.value.code == SHOP_DRAWING_PACKAGE_SOURCE_BYTE_MISMATCH
        assert not out.exists()

    def test_bytes_that_differ_from_the_recorded_hash_are_refused(self, tmp_path):
        altered = bytearray(ASSY_PDF.read_bytes())
        altered[100] ^= 0x01

        def reader(path):
            if path.endswith("ASSY.pdf"):
                return bytes(altered)
            return read_registered_source(path)

        out = tmp_path / "out"
        with pytest.raises(ShopDrawingPackageRefused) as caught:
            _build(out, reader=reader, output_dir=out)
        assert caught.value.code == SHOP_DRAWING_PACKAGE_SOURCE_BYTE_MISMATCH
        assert not out.exists()

    def test_a_document_page_count_that_disagrees_refuses_the_build(self, tmp_path):
        store = _identified_store()
        # 8 is internally plausible (all recorded pages are within it) but the real PDF
        # states 7; only reading the bytes can tell the two apart.
        _document(store, "document-1")["page_count"] = 8
        out = tmp_path / "out"
        with pytest.raises(ShopDrawingPackageRefused) as caught:
            _build(out, store=store, output_dir=out)
        assert caught.value.code == SHOP_DRAWING_PACKAGE_SOURCE_BYTE_MISMATCH
        assert not out.exists()

    def test_a_recorded_page_outside_the_verified_count_refuses_the_build(self, tmp_path):
        store = _identified_store()
        _document(store, "document-1")["page_count"] = 1
        out = tmp_path / "out"
        with pytest.raises(ShopDrawingPackageRefused) as caught:
            _build(out, store=store, output_dir=out)
        assert caught.value.code == SOURCE_DOCUMENT_PAGE_OUT_OF_RANGE
        assert not out.exists()

    def test_an_unreadable_source_object_refuses_the_build(self, tmp_path):
        def reader(path):
            raise OSError("the object could not be read")

        out = tmp_path / "out"
        with pytest.raises(ShopDrawingPackageRefused) as caught:
            _build(out, reader=reader, output_dir=out)
        assert caught.value.code == SOURCE_DOCUMENT_BYTES_UNAVAILABLE
        assert not out.exists()

    def test_a_capture_filed_under_another_lineage_refuses_the_build(self, tmp_path):
        store = _MislabeledLineageStore(_identified_store())
        out = tmp_path / "out"
        with pytest.raises(ShopDrawingPackageRefused) as caught:
            _build(out, store=store, output_dir=out)
        assert caught.value.code == SOURCE_DOCUMENT_LINEAGE_INCONSISTENT
        assert not out.exists()

    def test_every_document_is_checked_even_after_an_earlier_one_matches(self, tmp_path):
        store = _identified_store()
        _document(store, "document-5")["content_sha256"] = "0" * 64
        out = tmp_path / "out"
        with pytest.raises(ShopDrawingPackageRefused) as caught:
            _build(out, store=store, output_dir=out)
        assert caught.value.code == SHOP_DRAWING_PACKAGE_SOURCE_BYTE_MISMATCH
        assert not out.exists()


@pytest.fixture()
def project_wide_route(monkeypatch):
    """The real production route, with an isolated identified store and pinned reader."""
    with auth.synthetic_production() as namespace:
        import app.production_shop_drawing_package as package_module

        tokens = auth.install(monkeypatch, namespace)
        store = _identified_store()
        monkeypatch.setattr(package_module, "default_repository", lambda: store)
        monkeypatch.setattr(
            package_module, "default_section_matcher", lambda: CatalogueMatcher())
        monkeypatch.setattr(
            package_module, "default_decisions_for_project",
            lambda project_id: _decisions())
        monkeypatch.setattr(
            package_module, "default_source_reader", read_registered_source)
        yield types.SimpleNamespace(
            store=store,
            client=lambda: _client(namespace.main, tokens, PROJECT_ROW, OWNER),
        )


@needs_sources
class TestProjectWideRoute:
    def _get(self, route):
        return route.client().get(
            f"/production/review/{PROJECT}/shop-drawings",
            params={"assembly": A006})

    def test_the_route_returns_a_source_bound_package(self, project_wide_route):
        response = self._get(project_wide_route)
        assert response.status_code == 200
        manifest = json.loads(
            zipfile.ZipFile(io.BytesIO(response.content)).read("pilot-manifest.json"))
        assert manifest["source_documents"]["document_count"] == 5

    def test_the_route_refuses_a_document_without_a_proven_identity(
            self, project_wide_route):
        _document(project_wide_route.store, "document-1")["content_sha256"] = None
        response = self._get(project_wide_route)
        assert response.status_code == 409
        assert response.json()["detail"]["refusal"] == (
            SOURCE_DOCUMENT_IDENTITY_UNPROVEN)


# ======================================================================================
# 2. THE SCOPED COMPOSITION ENFORCES THE SAME CONTRACT.
# ======================================================================================
@needs_sources
class TestScopedCompositionIsBound:
    def _address(self, store):
        return SourceDocumentAddress("document-1", (ASSY_PAGE,))

    def _scope(self, store):
        return resolve_source_document_scope(
            PROJECT, self._address(store), assembly_reference=A006,
            repository=store)

    def test_a_verified_scope_is_accepted_and_recorded(self, tmp_path):
        """The scoped path records the ONE document it verified.

        The byte-anchored scoped acceptance is the existing verified A007 scope fixture,
        whose project-wide conflict set the artifact verifier was built to check.
        """
        from tests.test_real_world_schedule_scope_package import (
            _SOURCE_PDF,
            _build as build_scoped_a007,
            _source_store,
        )

        package = build_scoped_a007(
            tmp_path, store=_source_store(),
            source_reader=lambda path: _SOURCE_PDF)
        block = package.manifest["source_documents"]
        assert block["status"] == SOURCE_BYTE_MATCH
        assert block["document_count"] == 1
        assert block["documents"][0]["document_id"] == "document-assy"
        assert block["documents"][0]["computed"]["content_sha256"] == hashlib.sha256(
            _SOURCE_PDF).hexdigest()
        assert block["documents"][0]["lineages"][0]["page_numbers"] == [7]

    def test_a_missing_document_hash_refuses_the_scope(self):
        store = _identified_store()
        _document(store, "document-1")["content_sha256"] = None
        with pytest.raises(ScheduleScopeRefused) as caught:
            self._scope(store)
        assert caught.value.code == SOURCE_SCOPE_CONTENT_UNPROVEN

    def test_a_missing_document_page_count_refuses_the_scope(self):
        store = _identified_store()
        _document(store, "document-1")["page_count"] = None
        with pytest.raises(ScheduleScopeRefused) as caught:
            self._scope(store)
        assert caught.value.code == SOURCE_SCOPE_PAGE_COUNT_UNPROVEN

    def test_a_page_outside_the_document_count_refuses_the_scope(self):
        store = _identified_store()
        _document(store, "document-1")["page_count"] = 1
        with pytest.raises(ScheduleScopeRefused) as caught:
            self._scope(store)
        assert caught.value.code == SOURCE_SCOPE_PAGE_OUT_OF_RANGE

    def test_altered_scoped_bytes_refuse_the_package(self, tmp_path):
        altered = bytearray(ASSY_PDF.read_bytes())
        altered[101] ^= 0x01

        def reader(path):
            if path.endswith("ASSY.pdf"):
                return bytes(altered)
            return read_registered_source(path)

        store = _identified_store()
        out = tmp_path / "out"
        with pytest.raises(ShopDrawingPackageRefused) as caught:
            _build(out, store=store, scope=self._address(store),
                   reader=reader, output_dir=out, decisions=NO_DECISIONS)
        assert caught.value.code == SHOP_DRAWING_PACKAGE_SOURCE_BYTE_MISMATCH
        assert not out.exists()

    def test_the_routes_treat_the_identity_codes_as_evidence_refusals(self):
        from app.main import _SHOP_DRAWING_EVIDENCE_REFUSALS

        for code in (
            SOURCE_DOCUMENT_IDENTITY_UNPROVEN,
            SOURCE_DOCUMENT_PAGE_COUNT_UNPROVEN,
            SOURCE_DOCUMENT_PAGE_OUT_OF_RANGE,
            SOURCE_DOCUMENT_LINEAGE_INCONSISTENT,
            SOURCE_DOCUMENT_BYTES_UNAVAILABLE,
        ):
            assert code in _SHOP_DRAWING_EVIDENCE_REFUSALS, code


# ======================================================================================
# 3. THE DOCUMENT-LEVEL / PAGE-LEVEL IDENTITY DISTINCTION.
# ======================================================================================
@needs_sources
class TestRevisionAndPageIdentity:
    def test_a_document_revision_label_is_carried_separately(self):
        store = _identified_store()
        _document(store, "document-1")["revision_label"] = "2"
        scope = resolve_source_document_scope(
            PROJECT, SourceDocumentAddress("document-1", (ASSY_PAGE,)),
            assembly_reference=A006, repository=store)
        assert scope.document_revision_label == "2"
        # The page's own reading is still the recorded reading, not promoted.
        assert scope.revision == "2"

    def test_a_document_revision_label_that_disagrees_refuses(self):
        store = _identified_store()
        _document(store, "document-1")["revision_label"] = "3"
        with pytest.raises(ScheduleScopeRefused) as caught:
            resolve_source_document_scope(
                PROJECT, SourceDocumentAddress("document-1", (ASSY_PAGE,)),
                assembly_reference=A006, repository=store)
        assert caught.value.code == SOURCE_SCOPE_REVISION_CONFLICT

    def test_an_absent_document_revision_label_stays_absent(self):
        store = _identified_store()
        scope = resolve_source_document_scope(
            PROJECT, SourceDocumentAddress("document-1", (ASSY_PAGE,)),
            assembly_reference=A006, repository=store)
        assert scope.document_revision_label is None

    def test_a_page_without_a_drawing_number_never_borrows_the_documents(self):
        document = types.SimpleNamespace(drawing_id="drawing-1", document_id="doc-1",
                                         drawing_number="A999")
        label = _page_drawing_label(
            document, {"page_number": 4, "drawing_number": None})
        assert "PAGE DRAWING NUMBER NOT STATED" in label
        assert "A999" not in label
        assert "page 4" in label

    def test_the_project_wide_citations_show_unstated_page_numbers(self, tmp_path):
        package = _build(tmp_path)
        references = package.manifest["source_references"]
        assert any("PAGE DRAWING NUMBER NOT STATED" in line for line in references)


# ======================================================================================
# 4. EXTRACTION / CONTINUATION / RETRY BYTE IDENTITY.
# ======================================================================================
class _SourceRepo:
    """The two reads the execution-seam verifier makes, and nothing else."""

    def __init__(self, documents, *, project_exists=True):
        self.documents = [dict(row) for row in documents]
        self.project_exists = project_exists

    def get_project(self, project_id):
        return {"id": project_id} if self.project_exists else None

    def project_documents_for_project(self, project_id):
        return [dict(row) for row in self.documents]


def _document_row(payload, *, page_count=None, content_sha256=None,
                  storage_path="uploads/ASSY.pdf"):
    return {
        "id": "doc-assy",
        "project_id": PROJECT,
        "storage_path": storage_path,
        "content_sha256": (hashlib.sha256(payload).hexdigest()
                           if content_sha256 is None else content_sha256),
        "page_count": (len(PdfReader(io.BytesIO(payload)).pages)
                       if page_count is None else page_count),
        "byte_size": len(payload),
        "source_format": "PDF",
    }


@needs_sources
class TestExtractionSourceBytes:
    def _payload(self):
        return ASSY_PDF.read_bytes()

    def test_matching_bytes_are_accepted(self):
        payload = self._payload()
        verified = verify_source_bytes_for_document(
            PROJECT, document_id="doc-assy", payload=payload,
            storage_path="uploads/ASSY.pdf",
            repository=_SourceRepo([_document_row(payload)]))
        assert verified.document_id == "doc-assy"
        assert verified.content_sha256 == ASSY_SHA256
        assert verified.page_count == 7

    def test_an_unaddressed_extraction_returns_none(self):
        assert verify_source_bytes_for_document(
            PROJECT, document_id=None, payload=b"x", storage_path="x",
            repository=_SourceRepo([])) is None

    def test_a_missing_hash_is_refused(self):
        payload = self._payload()
        row = _document_row(payload, content_sha256="x")
        row["content_sha256"] = None
        with pytest.raises(SourceByteVerificationRefused) as caught:
            verify_source_bytes_for_document(
                PROJECT, document_id="doc-assy", payload=payload,
                storage_path="uploads/ASSY.pdf", repository=_SourceRepo([row]))
        assert caught.value.code == EXTRACTION_SOURCE_IDENTITY_UNPROVEN

    def test_an_incorrect_hash_is_refused(self):
        payload = self._payload()
        with pytest.raises(SourceByteVerificationRefused) as caught:
            verify_source_bytes_for_document(
                PROJECT, document_id="doc-assy", payload=payload,
                storage_path="uploads/ASSY.pdf",
                repository=_SourceRepo([_document_row(
                    payload, content_sha256="0" * 64)]))
        assert caught.value.code == EXTRACTION_SOURCE_BYTE_MISMATCH

    def test_altered_bytes_are_refused(self):
        payload = self._payload()
        altered = bytearray(payload)
        altered[10] ^= 0x01
        with pytest.raises(SourceByteVerificationRefused) as caught:
            verify_source_bytes_for_document(
                PROJECT, document_id="doc-assy", payload=bytes(altered),
                storage_path="uploads/ASSY.pdf",
                repository=_SourceRepo([_document_row(payload)]))
        assert caught.value.code == EXTRACTION_SOURCE_BYTE_MISMATCH

    def test_an_incorrect_document_page_count_is_refused(self):
        payload = self._payload()
        with pytest.raises(SourceByteVerificationRefused) as caught:
            verify_source_bytes_for_document(
                PROJECT, document_id="doc-assy", payload=payload,
                storage_path="uploads/ASSY.pdf",
                repository=_SourceRepo([_document_row(payload, page_count=8)]))
        assert caught.value.code == EXTRACTION_SOURCE_PAGE_COUNT_MISMATCH

    def test_a_different_storage_address_is_refused(self):
        payload = self._payload()
        with pytest.raises(SourceByteVerificationRefused) as caught:
            verify_source_bytes_for_document(
                PROJECT, document_id="doc-assy", payload=payload,
                storage_path="uploads/OTHER.pdf",
                repository=_SourceRepo([_document_row(payload)]))
        assert caught.value.code == EXTRACTION_SOURCE_STORAGE_MISMATCH

    def test_an_unknown_document_is_refused(self):
        payload = self._payload()
        with pytest.raises(SourceByteVerificationRefused) as caught:
            verify_source_bytes_for_document(
                PROJECT, document_id="doc-missing", payload=payload,
                storage_path="uploads/ASSY.pdf",
                repository=_SourceRepo([_document_row(payload)]))
        assert caught.value.code == EXTRACTION_SOURCE_DOCUMENT_UNKNOWN


@needs_sources
class TestContinuationAndRetryCannotBypass:
    def _plan(self):
        return types.SimpleNamespace(
            page_number=2,
            window=types.SimpleNamespace(first_page=2, last_page=6, size=5),
            previous_coverage=types.SimpleNamespace(total_pages=7),
            coverage=types.SimpleNamespace(total_pages=7),
            drawing_set={"id": "set-1"},
            drawing={"id": "drawing-1", "document_id": "doc-assy"},
        )

    def _repo_with_wrong_hash(self):
        payload = ASSY_PDF.read_bytes()
        return _SourceRepo([_document_row(payload, content_sha256="0" * 64)])

    def test_a_continuation_verifies_the_bytes_before_reading(
            self, tmp_path, monkeypatch):
        import app.pipeline as pipeline

        path = tmp_path / "source.pdf"
        path.write_bytes(ASSY_PDF.read_bytes())
        calls = []
        monkeypatch.setattr(pipeline, "repo", self._repo_with_wrong_hash())
        monkeypatch.setattr(pipeline, "plan_continuation",
                            lambda *a, **k: self._plan())
        monkeypatch.setattr(pipeline, "analyze_pdf_pages",
                            lambda *a, **k: calls.append("read") or [])
        with pytest.raises(ContinuationRefused) as caught:
            pipeline.continue_pdf_extraction(
                str(path), PROJECT, "user", "uploads/ASSY.pdf")
        assert caught.value.code == EXTRACTION_SOURCE_BYTE_MISMATCH
        assert calls == []

    def test_a_retry_verifies_the_bytes_before_reading(self, tmp_path, monkeypatch):
        import app.pipeline as pipeline

        path = tmp_path / "source.pdf"
        path.write_bytes(ASSY_PDF.read_bytes())
        calls = []
        monkeypatch.setattr(pipeline, "repo", self._repo_with_wrong_hash())
        monkeypatch.setattr(pipeline, "plan_retry", lambda *a, **k: self._plan())
        monkeypatch.setattr(pipeline, "analyze_pdf_pages",
                            lambda *a, **k: calls.append("read") or [])
        with pytest.raises(RetryRefused) as caught:
            pipeline.retry_pdf_page(
                str(path), PROJECT, "user", "uploads/ASSY.pdf", page_number=2)
        assert caught.value.code == EXTRACTION_SOURCE_BYTE_MISMATCH
        assert calls == []


# ======================================================================================
# 5. REAL A006 VALIDATION — ATTRIBUTION, CITATION AND REMAINING BLOCKERS.
# ======================================================================================
@needs_sources
class TestA006RealSourceValidation:
    def _package(self, tmp_path):
        return _build(tmp_path)

    def test_the_package_is_bound_to_the_verified_assy_and_fabs_bytes(self, tmp_path):
        package = self._package(tmp_path)
        documents = {
            row["document_id"]: row
            for row in package.manifest["source_documents"]["documents"]
        }
        assert documents["document-1"]["computed"]["content_sha256"] == ASSY_SHA256
        assert documents["document-2"]["computed"]["content_sha256"] == FABS_SHA256
        assert documents["document-1"]["computed"]["page_count"] == 7
        assert documents["document-2"]["computed"]["page_count"] == 51

    def test_pl032_is_cited_from_assy_page_6(self, tmp_path):
        package = self._package(tmp_path)
        row = next(item for item in package.manifest["schedule_rows"]
                   if item["mark"] == "PL032")
        assert row["source_page"] == 6
        assert row["source_reference"] == "A006 page 6"
        assert any("A006" in statement and "page 6" in statement
                   for statement in row["statements"])

    def test_fabs_pages_44_and_45_are_not_page_38s_assembly_046(
            self, tmp_path):
        package = self._package(tmp_path)
        row = next(item for item in package.manifest["schedule_rows"]
                   if item["mark"] == "PL032")
        statements = row["statements"]
        # Page 44's statement is preserved as 054x page 44.
        assert any("054x" in statement and "page 44" in statement
                   for statement in statements)
        # Page 38's assembly "1" statement is a CONTRADICTION, not page 44/45 evidence.
        assert any("046" in statement and "page 38" in statement
                   and "assembly_reference '1'" in statement
                   for statement in row["contradicting_statements"])
        assert not any("page 45" in statement for statement in statements)

    def test_a006_remains_blocked_by_missing_properties_and_connections(self, tmp_path):
        package = self._package(tmp_path)
        by_mark = {(item.get("mark"), item["code"]): item
                   for item in package.manifest["blocked_items"]}
        assert ("055X", CATALOGUE_SECTION_MISSING) in by_mark
        assert "230x75PFC" in by_mark[("055X", CATALOGUE_SECTION_MISSING)]["detail"]
        assert any(item["code"] == CONNECTION_DRAWINGS_NOT_INCLUDED
                   for item in package.manifest["blocked_items"])
        assert any(item["code"] == FABRICATION_READY_NOT_CLAIMED
                   for item in package.manifest["blocked_items"])
        assert package.status == "PILOT"
        assert package.manifest["status"] != "READY"
        assert "055X-member.pdf" not in _names(package)
