"""SOURCE-SCOPED A007 SCHEDULE PACKAGE — the smallest truthful extension.

WHAT THIS PROVES
================
The EXISTING shop-drawing package can produce an A007 schedule scoped to the verified
ASSY source page (drawing A007, revision 2, page 7) while the SAME project's project-wide
schedule remains CONFLICTED.  Source identity is resolved server-side from the project's
own document row (`project_documents.content_sha256`) and the page's own drawing number
and revision; a caller may name only a document and page.

The package carries both states separately, prints the wider conflicts, includes no
member sheets, and is verified by a separate schedule-artifact verifier that proves
artifact integrity and manifest-to-server-scope correspondence — NOT source-byte
authenticity and NOT 7AG verification.

WHAT THIS DOES NOT PROVE
========================
No engineering/dimensional verification, no 3D placement, no fabrication readiness.
`engineering_approved = False`, `fabrication_ready = False`.
"""
from __future__ import annotations

import copy
import dataclasses
import hashlib
import inspect
import io
import json
import os
import zipfile
from collections.abc import Mapping
from pathlib import Path

import pytest

os.environ.setdefault("SUPABASE_URL", "https://a007-scope.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "a007-scope-placeholder-not-a-credential")

from pypdf import PdfReader  # noqa: E402

from app.cad_engine.drawing_output_verification import (  # noqa: E402
    SCHEDULE_ARTIFACT_STATUS_FAILED,
    SCHEDULE_ARTIFACT_STATUS_INTEGRITY_VERIFIED,
    SCHEDULE_ARTIFACT_STATUS_NOT_VERIFIABLE,
    SCHEDULE_CONTENT_FINGERPRINT,
    SCHEDULE_CONTENT_ROWS,
    SCHEDULE_EXPECTED_SCOPE_COMPLETE,
    SCHEDULE_PROJECT_WIDE_DISCLOSURE,
    SCHEDULE_SCOPE_EVIDENCE_FINGERPRINT,
    SCHEDULE_SEVEN_AG_NOT_APPLIED,
    SCHEDULE_SOURCE_AUTHENTICITY_NOT_VERIFIED,
    verify_assembly_schedule_artifact,
)
from app.cad_engine.schedule_content_evidence import content_fingerprint  # noqa: E402
from app.cad_engine.source_byte_identity import (  # noqa: E402
    SOURCE_BYTE_MATCH,
)
from app.production_source_byte_identity import (  # noqa: E402
    SOURCE_DOCUMENT_BYTES_UNAVAILABLE,
)
from app.drawing_generator.assembly_schedule_sheet import (  # noqa: E402
    build_assembly_schedule_pdf,
)
from app.production_assembly_schedule import (  # noqa: E402
    NO_DECISIONS,
    SOURCE_SCOPE_CONTENT_MISMATCH,
    SOURCE_SCOPE_CONTENT_UNPROVEN,
    SOURCE_SCOPE_DOCUMENT_NOT_RECORDED,
    SOURCE_SCOPE_DRAWING_NUMBER_MISMATCH,
    SOURCE_SCOPE_LINEAGE_AMBIGUOUS,
    SOURCE_SCOPE_PAGE_NOT_RECORDED,
    SOURCE_SCOPE_REVISION_MISMATCH,
    SOURCE_SCOPE_STALE,
    ScheduleScopeRefused,
    SourceDocumentAddress,
    assembly_schedule_for_project,
    assembly_schedule_for_scope,
    assert_source_scope_current,
    resolve_source_document_scope,
)
from app.cad_engine.schedule_content_evidence import project_wide_projection  # noqa: E402
from app.production_shop_drawing_package import (  # noqa: E402
    MEMBER_SHEETS_NOT_INCLUDED_IN_SCOPE,
    PACKAGE_SCHEMA,
    PACKAGE_SCHEMA_SCOPED,
    PROJECT_WIDE_SCHEDULE_CONFLICTED,
    SHOP_DRAWING_PACKAGE_SCHEDULE_CONTENT_VERIFICATION_FAILED,
    SHOP_DRAWING_PACKAGE_SOURCE_BYTE_MALFORMED,
    SHOP_DRAWING_PACKAGE_SOURCE_BYTE_MISMATCH,
    SHOP_DRAWING_PACKAGE_SCOPE_FIELD_REFUSED,
    ShopDrawingPackageRefused,
    build_shop_drawing_package,
)
from tests.test_real_world_assembly_schedule_source import (  # noqa: E402
    ASSY,
    FABS,
    PROJECT,
    _pages,
)
from tests.test_real_world_j23_page_extraction_capture import (  # noqa: E402
    _CaptureTable,
    _record,
)
from tests.test_real_world_j24a_revision_zero_producer import (  # noqa: E402
    _Persisted,
    _drawing_set,
    _member_rows_for,
)

ASSEMBLY = "A007"
ASSY_DOCUMENT_ID = "document-assy"
FABS_DOCUMENT_ID = "document-fabs"
ASSY_PAGE = 7

ASSY_PDF = Path("/Users/chad/Downloads/Blair docs/60 Sarsfield/ASSY.pdf")
FABS_PDF = Path("/Users/chad/Downloads/Blair docs/60 Sarsfield/FABS.pdf")
ASSY_PDF_SHA256 = "ae5a9891062d1553b4157cc0c7f183886ff5ff386b838ad54de397a58ee93c14"
FABS_PDF_SHA256 = "cd301684f04c6f4b67d90c0571006e9759d4393f6eda65ec131bf3953b5beb7a"

#: The eight source rows, independently stated here (the byte-anchored class below also
#: checks them against the PDF itself).  This constant is TEST-ONLY and is never imported
#: by production code.
A007_ROWS = {
    "006x": ("200x75PFC", 7821, 1),
    "032x": ("200x75PFC", 2772, 1),
    "035x": ("200x75PFC", 2777, 1),
    "PL013": ("75x12FL", 200, 2),
    "PL022": ("68x10PL", 175, 2),
    "PL026": ("90x6FL", 247, 2),
    "PL027": ("180x6FL", 246, 1),
    "PL038": ("75x10FL", 200, 2),
}
TOTAL_OCCURRENCES = 12

needs_source_pdfs = pytest.mark.skipif(
    not (ASSY_PDF.is_file() and FABS_PDF.is_file()),
    reason=(
        f"the verified Sarsfield source PDFs are not present at {ASSY_PDF.parent}; the "
        "byte-anchored source checks are SKIPPED, not passed"
    ),
)


class _NoCatalogue:
    """No catalogue authority: the scoped package is schedule-only."""

    def match(self, raw_name):
        return None


class _ScopedStore(_Persisted):
    """The existing in-process store, plus the two document-identity reads."""

    def __init__(self, *, documents=(), selected=None, **kwargs):
        super().__init__(**kwargs)
        self._documents = [dict(row) for row in documents]
        self._selected = dict(selected or {})

    def project_documents_for_project(self, project_id):
        self.calls.append(("project_documents_for_project", project_id))
        return [dict(row) for row in self._documents
                if row.get("project_id") == project_id]

    def selected_drawing_id_for_document(self, document_id):
        self.calls.append(("selected_drawing_id_for_document", document_id))
        return self._selected.get(document_id)


def _drawing_row(drawing_id, document_id, *, page_count, file_name):
    return {
        "id": drawing_id,
        "drawing_set_id": "set-scope",
        "file_name": file_name,
        "storage_path": f"recorded/{file_name}",
        "page_count": page_count,
        "document_id": document_id,
    }


class _MutatingStore(_ScopedStore):
    """A scoped store whose ASSY capture read can be mutated on a chosen occurrence.

    Occurrence 1 is resolution, 2 is the project-wide schedule, 3 is the scoped
    composition, 4 is the pre-write consistency check. Mutating on 3 or 4 exercises the
    two gates without any live database.
    """

    def __init__(self, *, assy_mutate=None, assy_mutate_after=1,
                 selection_values=None, **kwargs):
        super().__init__(**kwargs)
        self._assy_mutate = assy_mutate
        self._assy_mutate_after = assy_mutate_after
        self._assy_reads = 0
        self._selection_values = tuple(selection_values or ())
        self._selection_reads = 0

    def page_extraction_captures_for_drawing(self, drawing_id):
        rows = super().page_extraction_captures_for_drawing(drawing_id)
        if drawing_id == "drawing-assy":
            self._assy_reads += 1
            if (self._assy_mutate is not None
                    and self._assy_reads == self._assy_mutate_after):
                self._assy_mutate(rows)
        return rows

    def selected_drawing_id_for_document(self, document_id):
        value = super().selected_drawing_id_for_document(document_id)
        if not self._selection_values:
            return value
        index = min(self._selection_reads, len(self._selection_values) - 1)
        self._selection_reads += 1
        return self._selection_values[index]


def _stored_page(store, *, drawing_id="drawing-assy", page_number=ASSY_PAGE):
    row = next(row for row in store._table.rows
               if row["drawing_id"] == drawing_id
               and row["page_number"] == page_number)
    return row["payload"]


def _stored_members(store, **kwargs):
    return _stored_page(store, **kwargs)["raw_members"]


def _change_page(rows, page_number=ASSY_PAGE, **changes):
    page = next(row for row in rows if row["page_number"] == page_number)
    page["payload"].update(changes)


def _change_member(rows, index, page_number=ASSY_PAGE, **changes):
    page = next(row for row in rows if row["page_number"] == page_number)
    page["payload"]["raw_members"][index].update(changes)


def _stored_drawing(store, drawing_id="drawing-assy"):
    return next(row for row in store._drawings if row["id"] == drawing_id)


def _stored_document(store, document_id=ASSY_DOCUMENT_ID):
    return next(row for row in store._documents if row["id"] == document_id)


def _store(*, assy_sha=ASSY_PDF_SHA256, assy_document_id=ASSY_DOCUMENT_ID,
           link_assy_document=True, two_assy_lineages=False, selected=None,
           assy_storage_path="recorded/ASSY.pdf", assy_byte_size=None,
           assy_source_format="PDF", fabs_sha=FABS_PDF_SHA256,
           fabs_byte_size=None, fabs_page_count=None,
           store_class=_ScopedStore, **store_kwargs):
    table = _CaptureTable()
    assy_pages = _pages(ASSY)
    fabs_pages = _pages(FABS)
    drawings = []
    _record(table, assy_pages, run="run-assy", drawing="drawing-assy",
            drawing_set="set-scope", project=PROJECT)
    drawings.append(_drawing_row(
        "drawing-assy", (assy_document_id if link_assy_document else None),
        page_count=len(assy_pages), file_name="ASSY.pdf"))
    if two_assy_lineages:
        _record(table, assy_pages, run="run-assy-b", drawing="drawing-assy-b",
                drawing_set="set-scope", project=PROJECT)
        drawings.append(_drawing_row(
            "drawing-assy-b", assy_document_id,
            page_count=len(assy_pages), file_name="ASSY.pdf"))
    _record(table, fabs_pages, run="run-fabs", drawing="drawing-fabs",
            drawing_set="set-scope", project=PROJECT)
    drawings.append(_drawing_row(
        "drawing-fabs", FABS_DOCUMENT_ID,
        page_count=len(fabs_pages), file_name="FABS.pdf"))
    documents = [
        {"id": ASSY_DOCUMENT_ID, "project_id": PROJECT, "content_sha256": assy_sha,
         "revision_label": None, "page_count": len(assy_pages),
         "storage_path": assy_storage_path, "byte_size": assy_byte_size,
         "source_format": assy_source_format},
        {"id": FABS_DOCUMENT_ID, "project_id": PROJECT,
         "content_sha256": fabs_sha, "revision_label": None,
         "page_count": (fabs_page_count if fabs_page_count is not None
                        else len(fabs_pages)),
         "storage_path": "recorded/FABS.pdf",
         "byte_size": fabs_byte_size, "source_format": "PDF"},
    ]
    store = store_class(
        drawing_sets=[_drawing_set(PROJECT, "set-scope",
                                   page_count=len(assy_pages) + len(fabs_pages))],
        drawings=drawings,
        table=table,
        members=_member_rows_for(assy_pages + fabs_pages),
        documents=documents,
        selected=selected,
        **store_kwargs,
    )
    store.known_projects = (PROJECT,)
    return store


def _address(**overrides):
    payload = {"document_id": ASSY_DOCUMENT_ID, "page_numbers": (ASSY_PAGE,)}
    payload.update(overrides)
    return payload


_UNSCOPED = object()


def _unavailable_reader(storage_path):
    raise OSError("the source object is not available in the offline fixture")


def _source_pdf(page_count=7):
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    sheet = canvas.Canvas(buffer, invariant=1)
    for index in range(page_count):
        sheet.drawString(72, 720, f"source page {index + 1}")
        sheet.showPage()
    sheet.save()
    return buffer.getvalue()


_SOURCE_PDF = _source_pdf()
_SOURCE_SHA = hashlib.sha256(_SOURCE_PDF).hexdigest()


def _source_store(**kwargs):
    return _store(
        assy_sha=_SOURCE_SHA, assy_byte_size=len(_SOURCE_PDF), **kwargs)


#: A synthetic 51-page second document, so the project-wide path can be exercised
#: offline: BOTH contributing documents are identified and both are read.
_FABS_SOURCE_PDF = _source_pdf(51)
_FABS_SOURCE_SHA = hashlib.sha256(_FABS_SOURCE_PDF).hexdigest()


def _unscoped_store():
    return _store(
        assy_sha=_SOURCE_SHA, assy_byte_size=len(_SOURCE_PDF),
        fabs_sha=_FABS_SOURCE_SHA, fabs_byte_size=len(_FABS_SOURCE_PDF),
    )


def _unscoped_reader(storage_path):
    if storage_path.endswith("ASSY.pdf"):
        return _SOURCE_PDF
    if storage_path.endswith("FABS.pdf"):
        return _FABS_SOURCE_PDF
    raise OSError(f"no synthetic source at {storage_path!r}")


def _reader_for_store(store):
    """The bytes this store's document rows actually record.

    STAGE 51K4 — a package is now produced only on a byte MATCH, so every scoped package
    test must supply the bytes its fixture store's hashes describe. The fixture's two
    kinds of store are distinguished by their recorded ASSY/FABS hashes.
    """
    documents = {
        row.get("id"): row for row in getattr(store, "_documents", ()) or ()
    }
    assy_hash = (documents.get(ASSY_DOCUMENT_ID) or {}).get("content_sha256")
    fabs_hash = (documents.get(FABS_DOCUMENT_ID) or {}).get("content_sha256")

    def reader(storage_path):
        if storage_path.endswith("ASSY.pdf"):
            if assy_hash == _SOURCE_SHA:
                return _SOURCE_PDF
            if not ASSY_PDF.is_file():
                pytest.skip(f"the pinned ASSY source is absent at {ASSY_PDF}")
            return ASSY_PDF.read_bytes()
        if storage_path.endswith("FABS.pdf"):
            if fabs_hash == _FABS_SOURCE_SHA:
                return _FABS_SOURCE_PDF
            if not FABS_PDF.is_file():
                pytest.skip(f"the pinned FABS source is absent at {FABS_PDF}")
            return FABS_PDF.read_bytes()
        raise OSError(f"no fixture source at {storage_path!r}")

    return reader


def _build(tmp_path, *, store=None, scope=_UNSCOPED, source_reader=None):
    resolved_store = store if store is not None else _store()
    return build_shop_drawing_package(
        PROJECT,
        ASSEMBLY,
        output_dir=tmp_path,
        repository=resolved_store,
        matcher=_NoCatalogue(),
        decisions=NO_DECISIONS,
        source_scope=_address() if scope is _UNSCOPED else scope,
        source_reader=(source_reader if source_reader is not None
                       else _reader_for_store(resolved_store)),
    )


def _archive(package):
    return zipfile.ZipFile(io.BytesIO(package.zip_bytes))


def _delivered(package):
    archive = _archive(package)
    return {name: archive.read(name) for name in archive.namelist()}


def _schedule_entry(package):
    return next(entry for entry in package.manifest["artifacts"]
                if entry["artifact_kind"] == "ASSEMBLY_SCHEDULE")


def _pdf_text(pdf_bytes):
    reader = PdfReader(io.BytesIO(pdf_bytes))
    return " ".join(" ".join((page.extract_text() or "").split())
                    for page in reader.pages)


def _expected_scope(store=None):
    """Re-derived from the store, exactly as the server resolves it — not a test constant."""
    store = _store() if store is None else store
    scope = resolve_source_document_scope(
        PROJECT,
        SourceDocumentAddress(ASSY_DOCUMENT_ID, (ASSY_PAGE,)),
        assembly_reference=ASSEMBLY,
        repository=store,
    )
    project_schedule = assembly_schedule_for_project(
        PROJECT, ASSEMBLY, repository=store, decisions=NO_DECISIONS)
    return {
        "project_id": PROJECT,
        "document_id": scope.document_id,
        "content_sha256": scope.content_sha256,
        "drawing_id": scope.drawing_id,
        "drawing_set_id": scope.drawing_set_id,
        "drawing_number": scope.drawing_number,
        "revision": scope.revision,
        "page_number": scope.page_number,
        "page_numbers": list(scope.page_numbers),
        "page_count": scope.page_count,
        "selected_drawing_id": scope.selected_drawing_id,
        "evidence_fingerprint": scope.evidence_fingerprint,
        "project_wide": project_wide_projection(project_schedule),
    }


def _expected_pages():
    return tuple(
        page for page in _pages(ASSY) if page.get("page_number") == ASSY_PAGE)


def _verify(package, *, expected_scope="default", pdf_bytes=None, manifest=None,
            source_document_bytes=None):
    delivered = _delivered(package)
    entry = _schedule_entry(package)
    manifest_obj = package.manifest if manifest is None else manifest
    manifest_bytes = (
        package.manifest_bytes if manifest is None
        else (json.dumps(manifest_obj, indent=2, sort_keys=True) + "\n").encode("utf-8")
    )
    resolved_scope = (
        _expected_scope() if expected_scope == "default" else expected_scope)
    # STAGE 51K4 — a MATCH claim is verifiable only against the actual bytes. The default
    # verifier input is the same fixture bytes the builder read, so an intact artifact can
    # reach INTEGRITY_VERIFIED without the test inventing a hash.
    if source_document_bytes is None and isinstance(resolved_scope, Mapping):
        recorded_sha = resolved_scope.get("content_sha256")
        if recorded_sha == _SOURCE_SHA:
            source_document_bytes = _SOURCE_PDF
        elif recorded_sha == ASSY_PDF_SHA256:
            source_document_bytes = ASSY_PDF.read_bytes()
    return verify_assembly_schedule_artifact(
        schedule_pdf_bytes=(delivered[entry["filename"]]
                            if pdf_bytes is None else pdf_bytes),
        manifest=manifest_obj,
        manifest_bytes=manifest_bytes,
        expected_assembly_reference=ASSEMBLY,
        expected_scope=resolved_scope,
        expected_pages=_expected_pages(),
        source_document_bytes=source_document_bytes,
        delivered_artifact_bytes=delivered,
    )


# ======================================================================================
# 1. THE SOURCE SCOPE IS SERVER-BOUND.
# ======================================================================================
class TestTheSourceScopeIsServerBound:
    def test_it_resolves_the_document_hash_and_the_pages_own_identity(self):
        scope = resolve_source_document_scope(
            PROJECT, SourceDocumentAddress(ASSY_DOCUMENT_ID, (ASSY_PAGE,)),
            assembly_reference=ASSEMBLY, repository=_store())
        assert scope.document_id == ASSY_DOCUMENT_ID
        assert scope.content_sha256 == ASSY_PDF_SHA256
        assert scope.page_numbers == (ASSY_PAGE,)
        assert scope.drawing_number == "A007"
        assert scope.revision == "2"
        assert scope.drawing_id == "drawing-assy"

    def test_an_unknown_document_is_refused(self):
        with pytest.raises(ScheduleScopeRefused) as caught:
            resolve_source_document_scope(
                PROJECT, SourceDocumentAddress("document-unknown", (7,)),
                repository=_store())
        assert caught.value.code == SOURCE_SCOPE_DOCUMENT_NOT_RECORDED

    def test_a_null_content_hash_is_refused_not_treated_as_a_wildcard(self):
        with pytest.raises(ScheduleScopeRefused) as caught:
            resolve_source_document_scope(
                PROJECT, SourceDocumentAddress(ASSY_DOCUMENT_ID, (7,)),
                repository=_store(assy_sha=None))
        assert caught.value.code == SOURCE_SCOPE_CONTENT_UNPROVEN

    def test_a_legacy_lineage_with_no_document_id_is_refused(self):
        with pytest.raises(ScheduleScopeRefused) as caught:
            resolve_source_document_scope(
                PROJECT, SourceDocumentAddress(ASSY_DOCUMENT_ID, (7,)),
                repository=_store(link_assy_document=False))
        assert caught.value.code == SOURCE_SCOPE_DOCUMENT_NOT_RECORDED

    def test_a_page_the_document_does_not_record_is_refused(self):
        with pytest.raises(ScheduleScopeRefused) as caught:
            resolve_source_document_scope(
                PROJECT, SourceDocumentAddress(ASSY_DOCUMENT_ID, (99,)),
                repository=_store())
        assert caught.value.code == SOURCE_SCOPE_PAGE_NOT_RECORDED

    def test_a_wrong_revision_assertion_is_refused(self):
        with pytest.raises(ScheduleScopeRefused) as caught:
            resolve_source_document_scope(
                PROJECT, SourceDocumentAddress(ASSY_DOCUMENT_ID, (7,), revision="1"),
                repository=_store())
        assert caught.value.code == SOURCE_SCOPE_REVISION_MISMATCH

    def test_a_foreign_page_cannot_be_labelled_a007(self):
        with pytest.raises(ScheduleScopeRefused) as caught:
            resolve_source_document_scope(
                PROJECT,
                SourceDocumentAddress(FABS_DOCUMENT_ID, (6,), drawing_number="A007"),
                repository=_store())
        assert caught.value.code == SOURCE_SCOPE_DRAWING_NUMBER_MISMATCH

    def test_a_caller_supplied_hash_cannot_change_the_identity(self):
        with pytest.raises(ScheduleScopeRefused) as caught:
            resolve_source_document_scope(
                PROJECT,
                SourceDocumentAddress(ASSY_DOCUMENT_ID, (7,),
                                      content_sha256="0" * 64),
                repository=_store())
        assert caught.value.code == SOURCE_SCOPE_CONTENT_MISMATCH

    def test_a_caller_cannot_supply_server_owned_scope_fields(self, tmp_path):
        with pytest.raises(ShopDrawingPackageRefused) as caught:
            _build(tmp_path, scope={**_address(), "drawing_id": "drawing-assy"})
        assert caught.value.code == SHOP_DRAWING_PACKAGE_SCOPE_FIELD_REFUSED

    def test_two_lineages_with_no_selection_are_ambiguous(self):
        with pytest.raises(ScheduleScopeRefused) as caught:
            resolve_source_document_scope(
                PROJECT, SourceDocumentAddress(ASSY_DOCUMENT_ID, (7,)),
                repository=_store(two_assy_lineages=True))
        assert caught.value.code == SOURCE_SCOPE_LINEAGE_AMBIGUOUS

    def test_an_explicit_lineage_selection_resolves_the_ambiguity(self):
        scope = resolve_source_document_scope(
            PROJECT, SourceDocumentAddress(ASSY_DOCUMENT_ID, (7,)),
            repository=_store(two_assy_lineages=True,
                              selected={ASSY_DOCUMENT_ID: "drawing-assy-b"}))
        assert scope.drawing_id == "drawing-assy-b"


# ======================================================================================
# 2. THE PACKAGE CARRIES BOTH STATES AND A SCOPE-ONLY ARTIFACT.
# ======================================================================================
class TestThePackageCarriesBothStates:
    def test_the_scoped_schedule_is_eight_rows_and_twelve_occurrences(self, tmp_path):
        package = _build(tmp_path)
        assert package.scoped_schedule_state == "COMPLETE"
        assert package.schedule_state == "COMPLETE"
        assert package.project_wide_schedule_state == "CONFLICTED"
        rows = package.manifest["schedule_rows"]
        assert {row["mark"]: (row["section"], row["length_mm"], row["quantity"])
                for row in rows} == A007_ROWS
        assert sum(row["quantity"] for row in rows) == TOTAL_OCCURRENCES

    def test_the_wider_conflicts_are_preserved(self, tmp_path):
        package = _build(tmp_path)
        scope = package.manifest["schedule_scope"]
        project = scope["project_wide"]
        assert project["schedule_state"] == "CONFLICTED"
        assert project["row_count"] == 11
        assert project["spelling_variants"] == [
            ["006x", "006X"], ["032x", "032X"], ["035x", "035X"]]
        pl038 = next(item for item in project["conflicts"] if item["mark"] == "PL038")
        assert pl038["quantity"] == 2
        assert pl038["statements"] and len(pl038["statements"]) == 3

    def test_the_manifest_carries_both_states_and_the_server_identity(self, tmp_path):
        package = _build(tmp_path)
        manifest = package.manifest
        assert manifest["schema"] == PACKAGE_SCHEMA_SCOPED
        assert manifest["scoped_schedule_state"] == "COMPLETE"
        assert manifest["project_wide_schedule_state"] == "CONFLICTED"
        assert manifest["project_wide_acceptance"] is False
        source = manifest["schedule_scope"]["source"]
        assert source["document_id"] == ASSY_DOCUMENT_ID
        assert source["content_sha256"] == ASSY_PDF_SHA256
        assert source["drawing_number"] == "A007"
        assert source["revision"] == "2"
        assert source["page_number"] == ASSY_PAGE
        assert manifest["schedule_scope"]["status_flags"] == {
            "scope_local_only": True,
            "project_wide_acceptance": False,
            "release_qualified": False,
            "seven_ag_verified": False,
            "engineering_verification_performed": False,
            "fabrication_ready": False,
            "limitation_completeness": "NOT_CLAIMED",
        }

    def test_the_pdf_prints_both_states_and_no_unqualified_complete(self, tmp_path):
        package = _build(tmp_path)
        pdf = _delivered(package)[_schedule_entry(package)["filename"]]
        text = _pdf_text(pdf)
        assert "SCOPE SCHEDULE: COMPLETE (SCOPE-LOCAL ONLY)" in text
        assert "PROJECT-WIDE EVIDENCE: CONFLICTED" in text
        assert "PROJECT-WIDE ACCEPTANCE: NOT GRANTED" in text
        assert "COMPLETE ONLY WITHIN THIS DECLARED SOURCE SCOPE" in text
        assert "SCHEDULE STATE COMPLETE" not in text
        assert "PACKAGE STATUS READY" not in text
        assert "VERIFIED" not in text
        # The wider PL038 disagreement is printed with all three source statements.
        assert "PL038" in text and "NOT SETTLED" in text
        assert "quantity 2" in text and "quantity 1" in text
        for mark in A007_ROWS:
            assert mark in text

    def test_no_member_sheet_is_released_by_the_scope(self, tmp_path):
        package = _build(tmp_path)
        assert [artifact.artifact_kind for artifact in package.artifacts] == [
            "ASSEMBLY_SCHEDULE"]
        codes = {item.code for item in package.blocked_items}
        assert MEMBER_SHEETS_NOT_INCLUDED_IN_SCOPE in codes
        assert PROJECT_WIDE_SCHEDULE_CONFLICTED in codes
        assert package.status == "INCOMPLETE"

    def test_the_zip_pdf_and_manifest_hashes_agree(self, tmp_path):
        package = _build(tmp_path)
        archive = _archive(package)
        entry = _schedule_entry(package)
        pdf = archive.read(entry["filename"])
        assert hashlib.sha256(pdf).hexdigest() == entry["sha256"]
        assert (Path(package.output_dir) / entry["filename"]).read_bytes() == pdf
        assert archive.read("pilot-manifest.json") == package.manifest_bytes
        assert (Path(package.output_dir) / "pilot-manifest.json").read_bytes() == \
            package.manifest_bytes

    def test_repeated_builds_are_byte_identical(self, tmp_path):
        one = _build(tmp_path / "one")
        two = _build(tmp_path / "two")
        assert one.schedule_state == two.schedule_state
        assert one.manifest_bytes == two.manifest_bytes
        assert one.zip_bytes == two.zip_bytes

    def test_no_synthetic_placement_frame_or_coordinate_enters(self, tmp_path):
        package = _build(tmp_path)
        serialized = json.dumps(package.manifest) + _pdf_text(
            _delivered(package)[_schedule_entry(package)["filename"]])
        for forbidden in (
                "FRAME", "x_mm", "y_mm", "z_mm", "rotation_x_deg",
                "HUMAN_SUPPLEMENTED", "HUMAN_REVIEWED", "TEST FIXTURE",
                "component_placement"):
            assert forbidden not in serialized
        signature = inspect.signature(build_shop_drawing_package)
        assert not any(
            name in signature.parameters
            for name in ("frame_id", "placement", "component_placements"))


# ======================================================================================
# 3. THE SCHEDULE VERIFIER: INTEGRITY, NOT AUTHENTICITY OR 7AG.
# ======================================================================================
class TestTheScheduleVerifier:
    def test_an_intact_artifact_verifies_as_integrity_only(self, tmp_path):
        package = _build(tmp_path)
        result = _verify(package)
        assert result.verification_status == SCHEDULE_ARTIFACT_STATUS_INTEGRITY_VERIFIED
        assert result.failures == ()
        assert result.source_authenticity == SCHEDULE_SOURCE_AUTHENTICITY_NOT_VERIFIED
        assert result.seven_ag_status == SCHEDULE_SEVEN_AG_NOT_APPLIED

    def test_altered_artifact_bytes_are_refused(self, tmp_path):
        package = _build(tmp_path)
        pdf = bytearray(_delivered(package)[_schedule_entry(package)["filename"]])
        pdf[10] ^= 0x01
        result = _verify(package, pdf_bytes=bytes(pdf))
        assert result.verification_status == SCHEDULE_ARTIFACT_STATUS_FAILED
        assert any(check.code == "SCHEDULE_ARTIFACT_HASH"
                   for check in result.failures)

    def test_a_non_canonical_manifest_is_refused(self, tmp_path):
        package = _build(tmp_path)
        result = verify_assembly_schedule_artifact(
            schedule_pdf_bytes=_delivered(package)[_schedule_entry(package)["filename"]],
            manifest=package.manifest,
            manifest_bytes=package.manifest_bytes.rstrip(b"\n"),
            expected_assembly_reference=ASSEMBLY,
            expected_scope=_expected_scope(),
        )
        assert result.verification_status == SCHEDULE_ARTIFACT_STATUS_FAILED
        assert any(check.code == "SCHEDULE_MANIFEST_SERIALIZATION"
                   for check in result.failures)

    def test_a_wrong_server_scope_is_refused(self, tmp_path):
        package = _build(tmp_path)
        wrong = {**_expected_scope(), "content_sha256": "0" * 64}
        result = _verify(package, expected_scope=wrong)
        assert result.verification_status == SCHEDULE_ARTIFACT_STATUS_FAILED
        assert any(check.code == "SCHEDULE_SOURCE_IDENTITY_AGREEMENT"
                   for check in result.failures)

    def test_without_a_server_scope_the_artifact_is_not_verifiable(self, tmp_path):
        package = _build(tmp_path)
        result = _verify(package, expected_scope=None)
        assert result.verification_status == SCHEDULE_ARTIFACT_STATUS_NOT_VERIFIABLE

    def test_a_project_wide_acceptance_claim_is_refused(self, tmp_path):
        package = _build(tmp_path)
        manifest = json.loads(json.dumps(package.manifest))
        manifest["project_wide_acceptance"] = True
        result = _verify(package, manifest=manifest)
        assert result.verification_status == SCHEDULE_ARTIFACT_STATUS_FAILED
        assert any(check.code == "SCHEDULE_MANIFEST_ARTIFACT_CONSISTENCY"
                   for check in result.failures)


# ======================================================================================
# 4. THE UNSCOPED PACKAGE IS UNCHANGED IN SHAPE.
# ======================================================================================
class TestUnscopedPackageUnchanged:
    def test_no_scope_contract_is_added_to_the_ordinary_package(self, tmp_path):
        package = _build(
            tmp_path, scope=None, store=_unscoped_store(),
            source_reader=_unscoped_reader)
        assert package.scoped_schedule_state is None
        assert package.project_wide_schedule_state is None
        assert package.source_scope is None
        assert package.manifest["schema"] == PACKAGE_SCHEMA
        assert "schedule_scope" not in package.manifest
        pdf = _delivered(package)[_schedule_entry(package)["filename"]]
        text = _pdf_text(pdf)
        assert "SCHEDULE STATE CONFLICTED" in text
        assert "(SCOPE-LOCAL ONLY)" not in text
        assert "SOURCE SCOPE — DECLARED" not in text

    def test_the_unscoped_package_records_every_verified_source(self, tmp_path):
        """Stage 51K3: a project-wide package is source-bound too — every contributing
        document's identity and computed hash is recorded, not only a primary one."""
        package = _build(
            tmp_path, scope=None, store=_unscoped_store(),
            source_reader=_unscoped_reader)
        block = package.manifest["source_documents"]
        assert block["status"] == SOURCE_BYTE_MATCH
        assert block["document_count"] == 2
        hashes = {
            document["document_id"]: document["computed"]["content_sha256"]
            for document in block["documents"]
        }
        assert hashes == {
            ASSY_DOCUMENT_ID: _SOURCE_SHA,
            FABS_DOCUMENT_ID: _FABS_SOURCE_SHA,
        }
        assert {document["recorded"]["page_count"]
                for document in block["documents"]} == {7, 51}


# ======================================================================================
# 5. BYTE-ANCHORED SOURCE EVIDENCE (external PDFs; explicit skip when absent).
# ======================================================================================
@needs_source_pdfs
class TestVerifiedSourceBytes:
    def test_the_source_documents_are_the_pinned_bytes(self):
        assert hashlib.sha256(ASSY_PDF.read_bytes()).hexdigest() == ASSY_PDF_SHA256
        assert hashlib.sha256(FABS_PDF.read_bytes()).hexdigest() == FABS_PDF_SHA256
        assert len(PdfReader(str(ASSY_PDF)).pages) == 7
        assert len(PdfReader(str(FABS_PDF)).pages) == 51

    def test_the_assembly_sheet_prints_a007_and_all_eight_rows(self):
        text = _pdf_text(ASSY_PDF.read_bytes())
        assert "MARKED A007" in text
        for fragment in (
            "006X 200X75PFC 300+ 7821 1",
            "032X 200X75PFC 300+ 2772 1",
            "035X 200X75PFC 300+ 2777 1",
            "PL013 75X12FL 300+ 200 2",
            "PL022 68X10PL 300+ 175 2",
            "PL026 90X6FL 300+ 247 2",
            "PL027 180X6FL 300+ 246 1",
            "PL038 75X10FL 300+ 200 2",
        ):
            assert fragment in text, fragment


# ======================================================================================
# 7. ONE CONSISTENT EVIDENCE SNAPSHOT.
# ======================================================================================
class TestScopeEvidenceConsistency:
    def _scope(self, store):
        return resolve_source_document_scope(
            PROJECT,
            SourceDocumentAddress(ASSY_DOCUMENT_ID, (ASSY_PAGE,)),
            assembly_reference=ASSEMBLY,
            repository=store,
        )

    def _assert_stale(self, store, scope):
        with pytest.raises(ScheduleScopeRefused) as caught:
            assert_source_scope_current(PROJECT, scope, repository=store)
        assert caught.value.code == SOURCE_SCOPE_STALE
        with pytest.raises(ScheduleScopeRefused) as composed:
            assembly_schedule_for_scope(
                PROJECT, ASSEMBLY, scope, repository=store)
        assert composed.value.code == SOURCE_SCOPE_STALE

    def test_an_unchanged_scope_passes_the_check(self):
        store = _store()
        scope = self._scope(store)
        assert_source_scope_current(PROJECT, scope, repository=store)

    def test_a_changed_drawing_number_is_refused(self):
        store = _store()
        scope = self._scope(store)
        _stored_page(store)["drawing_number"] = "A999"
        self._assert_stale(store, scope)

    def test_a_changed_revision_is_refused(self):
        store = _store()
        scope = self._scope(store)
        _stored_page(store)["revision"] = "3"
        self._assert_stale(store, scope)

    def test_a_changed_document_page_count_is_refused(self):
        """The SOURCE's count is the document row's. Changing it stales the scope."""
        store = _store()
        scope = self._scope(store)
        _stored_document(store)["page_count"] = 8
        self._assert_stale(store, scope)

    def test_the_drawing_rows_count_is_not_the_sources_count(self):
        """The drawing records an ATTEMPT; changing its count cannot rewrite the source.

        The scope's page count comes from the document row, so a drawing-row count that
        disagrees is a fact about the attempt, not a new source identity. This is the
        distinction Stage 51K3 requires and the previous substitution concealed.
        """
        store = _store()
        scope = self._scope(store)
        _stored_drawing(store)["page_count"] = 8
        assert scope.page_count == 7

    @pytest.mark.parametrize("field,value", [
        ("section", "999x999PL"),
        ("length_mm", 999),
        ("quantity", 3),
        ("assembly_reference", "A006"),
    ])
    def test_a_changed_contributing_row_is_refused(self, field, value):
        store = _store()
        scope = self._scope(store)
        _stored_members(store)[7][field] = value
        self._assert_stale(store, scope)

    def test_an_added_row_is_refused(self):
        store = _store()
        scope = self._scope(store)
        _stored_members(store).append({
            "mark": "PL099", "section": "75x10FL", "length_mm": 200,
            "quantity": 1, "assembly_reference": "A007",
        })
        self._assert_stale(store, scope)

    def test_a_removed_row_is_refused(self):
        store = _store()
        scope = self._scope(store)
        _stored_members(store).pop()
        self._assert_stale(store, scope)

    def test_a_reordered_row_is_refused(self):
        store = _store()
        scope = self._scope(store)
        members = _stored_members(store)
        members[0], members[1] = members[1], members[0]
        self._assert_stale(store, scope)

    def test_a_duplicated_row_is_refused(self):
        store = _store()
        scope = self._scope(store)
        members = _stored_members(store)
        members.append(dict(members[7]))
        self._assert_stale(store, scope)

    def test_a_changed_document_hash_is_refused(self):
        store = _store()
        scope = self._scope(store)
        store._documents[0]["content_sha256"] = "0" * 64
        self._assert_stale(store, scope)

    def test_a_changed_lineage_selection_is_refused(self):
        store = _store(two_assy_lineages=True,
                       selected={ASSY_DOCUMENT_ID: "drawing-assy-b"})
        scope = self._scope(store)
        assert scope.drawing_id == "drawing-assy-b"
        store._selected[ASSY_DOCUMENT_ID] = "drawing-assy"
        self._assert_stale(store, scope)

    def test_an_unrelated_fabs_change_does_not_stale_the_scope(self, tmp_path):
        store = _store()
        scope = self._scope(store)
        _stored_page(store, drawing_id="drawing-fabs", page_number=6)[
            "raw_members"].append({
                "mark": "099Z", "section": "200x75PFC", "length_mm": 1000,
                "quantity": 1, "assembly_reference": "A007",
            })
        assert_source_scope_current(PROJECT, scope, repository=store)
        package = _build(tmp_path, store=store)
        assert len(package.manifest["schedule_rows"]) == 8
        assert sum(row["quantity"] for row in package.manifest["schedule_rows"]) == 12

    def test_the_build_refuses_a_change_during_composition(self, tmp_path):
        store = _store(
            store_class=_MutatingStore,
            assy_mutate=lambda rows: _change_page(rows, revision="3"),
            assy_mutate_after=3,
        )
        out = tmp_path / "out"
        with pytest.raises(ShopDrawingPackageRefused) as caught:
            _build(out, store=store)
        assert caught.value.code == SOURCE_SCOPE_STALE
        assert not out.exists()

    def test_the_build_refuses_a_change_before_the_pre_write_check(self, tmp_path):
        store = _store(
            store_class=_MutatingStore,
            assy_mutate=lambda rows: _change_member(rows, 7, quantity=3),
            assy_mutate_after=4,
        )
        out = tmp_path / "out"
        with pytest.raises(ShopDrawingPackageRefused) as caught:
            _build(out, store=store)
        assert caught.value.code == SOURCE_SCOPE_STALE
        assert not out.exists()

    def test_the_fingerprint_is_sensitive_to_order_and_multiplicity(self):
        original = self._scope(_store()).evidence_fingerprint
        store = _store()
        members = _stored_members(store)
        members[0], members[1] = members[1], members[0]
        assert self._scope(store).evidence_fingerprint != original

        store = _store()
        members = _stored_members(store)
        members.append(dict(members[7]))
        assert self._scope(store).evidence_fingerprint != original


# ======================================================================================
# 8. PDF-TO-MANIFEST CONTENT VERIFICATION.
# ======================================================================================
class TestScheduleContentVerification:
    def _tampered(self, package, mutate):
        manifest = json.loads(json.dumps(package.manifest))
        mutate(manifest)
        return _verify(package, manifest=manifest)

    def test_a_changed_manifest_row_is_refused(self, tmp_path):
        package = _build(tmp_path)
        result = self._tampered(
            package,
            lambda manifest: manifest["schedule_rows"][0].update(
                section="999x999PL"))
        assert result.verification_status == SCHEDULE_ARTIFACT_STATUS_FAILED
        assert any(check.code == SCHEDULE_CONTENT_ROWS
                   for check in result.failures)

    def test_a_removed_manifest_row_is_refused(self, tmp_path):
        package = _build(tmp_path)
        result = self._tampered(
            package, lambda manifest: manifest["schedule_rows"].pop(0))
        assert result.verification_status == SCHEDULE_ARTIFACT_STATUS_FAILED
        assert any(check.code == SCHEDULE_CONTENT_ROWS
                   for check in result.failures)

    def test_a_reordered_manifest_row_is_refused(self, tmp_path):
        package = _build(tmp_path)
        result = self._tampered(
            package,
            lambda manifest: manifest["schedule_rows"].__setitem__(
                slice(0, 2),
                [manifest["schedule_rows"][1], manifest["schedule_rows"][0]]))
        assert result.verification_status == SCHEDULE_ARTIFACT_STATUS_FAILED
        assert any(check.code == SCHEDULE_CONTENT_ROWS
                   for check in result.failures)

    def test_a_changed_content_fingerprint_is_refused(self, tmp_path):
        package = _build(tmp_path)
        result = self._tampered(
            package,
            lambda manifest: manifest["schedule_evidence"].update(
                fingerprint="0" * 64))
        assert result.verification_status == SCHEDULE_ARTIFACT_STATUS_FAILED
        assert any(check.code == SCHEDULE_CONTENT_FINGERPRINT
                   for check in result.failures)

    def test_a_changed_scope_evidence_fingerprint_is_refused(self, tmp_path):
        package = _build(tmp_path)

        def mutate(manifest):
            manifest["schedule_evidence"]["source"]["evidence_fingerprint"] = "0" * 64
            manifest["schedule_evidence"]["fingerprint"] = content_fingerprint(
                manifest["schedule_evidence"])
            manifest["schedule_scope"]["source"]["evidence_fingerprint"] = "0" * 64

        result = self._tampered(package, mutate)
        assert result.verification_status == SCHEDULE_ARTIFACT_STATUS_FAILED
        assert any(check.code == SCHEDULE_SCOPE_EVIDENCE_FINGERPRINT
                   for check in result.failures)

    def test_a_changed_expected_source_identity_is_refused(self, tmp_path):
        package = _build(tmp_path)
        expected = {**_expected_scope(), "revision": "3"}
        result = _verify(package, expected_scope=expected)
        assert result.verification_status == SCHEDULE_ARTIFACT_STATUS_FAILED

    def test_a_removed_project_wide_conflict_is_refused(self, tmp_path):
        package = _build(tmp_path)

        def mutate(manifest):
            manifest["schedule_evidence"]["project_wide"]["conflicts"] = []
            manifest["schedule_evidence"]["fingerprint"] = content_fingerprint(
                manifest["schedule_evidence"])
            manifest["schedule_scope"]["project_wide"]["conflicts"] = []

        result = self._tampered(package, mutate)
        assert result.verification_status == SCHEDULE_ARTIFACT_STATUS_FAILED
        assert any(check.code == SCHEDULE_PROJECT_WIDE_DISCLOSURE
                   for check in result.failures)

    def test_a_scoped_artifact_cannot_be_downgraded(self, tmp_path):
        package = _build(tmp_path)

        def mutate(manifest):
            manifest["schema"] = PACKAGE_SCHEMA
            for key in ("schedule_scope", "schedule_evidence",
                        "scoped_schedule_state", "project_wide_schedule_state",
                        "project_wide_acceptance"):
                manifest.pop(key, None)
            manifest["assembly"].pop("schedule_state_qualifier", None)

        result = self._tampered(package, mutate)
        assert result.verification_status == SCHEDULE_ARTIFACT_STATUS_FAILED
        assert any(check.code == SCHEDULE_EXPECTED_SCOPE_COMPLETE
                   for check in result.failures)

    def test_a_self_consistent_forged_pdf_and_manifest_is_refused(self, tmp_path):
        package = _build(tmp_path)
        store = _store()
        scope = resolve_source_document_scope(
            PROJECT,
            SourceDocumentAddress(ASSY_DOCUMENT_ID, (ASSY_PAGE,)),
            assembly_reference=ASSEMBLY,
            repository=store,
        )
        scoped = assembly_schedule_for_scope(
            PROJECT, ASSEMBLY, scope, repository=store, decisions=NO_DECISIONS)
        forged_evidence = copy.deepcopy(package.manifest["schedule_evidence"])
        forged_evidence["rows"][0]["section"] = "999x999PL"
        forged_evidence["fingerprint"] = content_fingerprint(forged_evidence)
        rows = list(scoped.schedule.rows)
        rows[0] = dataclasses.replace(rows[0], section="999x999PL")
        forged_pdf = build_assembly_schedule_pdf(
            dataclasses.replace(scoped.schedule, rows=tuple(rows)),
            assembly_reference=ASSEMBLY,
            status="INCOMPLETE",
            source_scope=package.source_scope,
            project_wide_schedule_state="CONFLICTED",
            content_evidence=forged_evidence,
        )
        forged_manifest = copy.deepcopy(package.manifest)
        forged_manifest["schedule_evidence"] = forged_evidence
        forged_manifest["schedule_rows"][0]["section"] = "999x999PL"
        forged_manifest["artifacts"][0]["sha256"] = hashlib.sha256(
            forged_pdf).hexdigest()
        result = _verify(
            package, pdf_bytes=forged_pdf, manifest=forged_manifest)
        assert result.verification_status == SCHEDULE_ARTIFACT_STATUS_FAILED
        assert any(check.code == SCHEDULE_CONTENT_ROWS
                   for check in result.failures)

    def test_integrity_verified_still_denies_source_authenticity(self, tmp_path):
        result = _verify(_build(tmp_path))
        assert result.verification_status == SCHEDULE_ARTIFACT_STATUS_INTEGRITY_VERIFIED
        assert result.artifact_integrity == "PASSED"
        assert result.content_consistency == "PASSED"
        assert result.source_evidence_consistency == "PASSED"
        assert result.source_authenticity == SCHEDULE_SOURCE_AUTHENTICITY_NOT_VERIFIED
        assert result.fabrication_ready is False
        assert result.project_wide_acceptance is False
        assert result.engineering_approval == "NOT_GRANTED"
        assert result.expected_scope_provenance == "NOT_VERIFIED_BY_VERIFIER"

    def test_the_builder_refuses_when_content_verification_fails(
            self, tmp_path, monkeypatch):
        import app.cad_engine.drawing_output_verification as verification
        from types import SimpleNamespace

        monkeypatch.setattr(
            verification,
            "verify_assembly_schedule_artifact",
            lambda **kwargs: SimpleNamespace(
                verification_status=SCHEDULE_ARTIFACT_STATUS_FAILED,
                failures=(SimpleNamespace(code="SCHEDULE_CONTENT_ROWS"),),
            ),
        )
        out = tmp_path / "out"
        with pytest.raises(ShopDrawingPackageRefused) as caught:
            _build(out)
        assert caught.value.code == (
            SHOP_DRAWING_PACKAGE_SCHEDULE_CONTENT_VERIFICATION_FAILED)
        assert not (out / "A007-schedule.pdf").exists()


# ======================================================================================
# 9. SOURCE-BYTES VS THE RECORDED DOCUMENT HASH.
# ======================================================================================
class TestSourceByteIdentity:
    def test_matching_source_bytes_are_accepted(self, tmp_path):
        package = _build(
            tmp_path, store=_source_store(),
            source_reader=lambda path: _SOURCE_PDF)
        block = package.manifest["source_byte_identity"]
        assert block["status"] == SOURCE_BYTE_MATCH
        assert block["computed"]["content_sha256"] == _SOURCE_SHA
        assert block["recorded"]["content_sha256"] == _SOURCE_SHA
        assert block["computed"]["page_count"] == 7
        assert block["page_count_agreement"] is True
        assert block["claim"] == "SOURCE_BYTE_IDENTITY_MATCH"
        assert block["source_authenticity"] == "SOURCE_AUTHENTICITY_NOT_VERIFIED"
        result = _verify(
            package, expected_scope=_expected_scope(_source_store()),
            source_document_bytes=_SOURCE_PDF)
        assert result.verification_status == SCHEDULE_ARTIFACT_STATUS_INTEGRITY_VERIFIED
        assert result.source_byte_identity == "PASSED"
        assert result.source_byte_identity_status == SOURCE_BYTE_MATCH
        assert result.source_authenticity == SCHEDULE_SOURCE_AUTHENTICITY_NOT_VERIFIED

    def test_altered_source_bytes_are_refused(self, tmp_path):
        altered = bytearray(_SOURCE_PDF)
        altered[10] ^= 0x01
        out = tmp_path / "out"
        with pytest.raises(ShopDrawingPackageRefused) as caught:
            _build(
                out, store=_source_store(),
                source_reader=lambda path: bytes(altered))
        assert caught.value.code == SHOP_DRAWING_PACKAGE_SOURCE_BYTE_MISMATCH
        assert not out.exists()

    def test_a_non_pdf_with_a_matching_hash_is_refused(self, tmp_path):
        payload = b"not a pdf, but the row hash matches it"
        store = _store(
            assy_sha=hashlib.sha256(payload).hexdigest(),
            assy_byte_size=len(payload))
        out = tmp_path / "out"
        with pytest.raises(ShopDrawingPackageRefused) as caught:
            _build(out, store=store, source_reader=lambda path: payload)
        assert caught.value.code == SHOP_DRAWING_PACKAGE_SOURCE_BYTE_MALFORMED
        assert not out.exists()

    def test_a_page_count_disagreement_is_refused(self, tmp_path):
        payload = _source_pdf(3)
        store = _store(
            assy_sha=hashlib.sha256(payload).hexdigest(),
            assy_byte_size=len(payload))
        out = tmp_path / "out"
        with pytest.raises(ShopDrawingPackageRefused) as caught:
            _build(out, store=store, source_reader=lambda path: payload)
        assert caught.value.code == SHOP_DRAWING_PACKAGE_SOURCE_BYTE_MISMATCH
        assert not out.exists()

    def test_an_unavailable_reader_refuses_the_package(self, tmp_path):
        """STAGE 51K4 — scoped fabrication output is consistent with project-wide.

        An unreadable source object is a REFUSAL before output_dir exists; it is never a
        delivered package carrying a blocker that could be mistaken for verification.
        """
        out = tmp_path / "out"
        with pytest.raises(ShopDrawingPackageRefused) as caught:
            _build(out, source_reader=_unavailable_reader)
        assert caught.value.code == SOURCE_DOCUMENT_BYTES_UNAVAILABLE
        assert not out.exists()

    def test_a_caller_cannot_supply_a_storage_path(self, tmp_path):
        with pytest.raises(ShopDrawingPackageRefused) as caught:
            _build(
                tmp_path,
                scope={**_address(), "storage_path": "somewhere/else.pdf"})
        assert caught.value.code == SHOP_DRAWING_PACKAGE_SCOPE_FIELD_REFUSED

    def test_the_unscoped_package_reads_every_contributing_source(self, tmp_path):
        """Stage 51K3 replaces the old 'never reads' rule: BOTH documents are read."""
        calls = []

        def reader(path):
            calls.append(path)
            return _unscoped_reader(path)

        package = _build(
            tmp_path, scope=None, store=_unscoped_store(), source_reader=reader)
        assert sorted(calls) == ["recorded/ASSY.pdf", "recorded/FABS.pdf"]
        block = package.manifest["source_documents"]
        assert block["document_count"] == 2
        assert "source_byte_identity" not in package.manifest

    def test_a_verified_scope_records_the_computed_bytes(self, tmp_path):
        """The default fixture reader is the store's actual bytes, so the claim is a MATCH
        with computed fields — never a bare hash string copied from the row."""
        package = _build(tmp_path, store=_source_store())
        block = package.manifest["source_byte_identity"]
        assert block["status"] == SOURCE_BYTE_MATCH
        assert block["claim"] == "SOURCE_BYTE_IDENTITY_MATCH"
        assert block["computed"]["content_sha256"] == _SOURCE_SHA
        assert block["computed"]["page_count"] == 7
        assert block["source_authenticity"] == "SOURCE_AUTHENTICITY_NOT_VERIFIED"
        result = _verify(
            package, expected_scope=_expected_scope(_source_store()))
        assert result.source_byte_identity_status == SOURCE_BYTE_MATCH

    def test_the_dimension_reports_a_content_failure(self, tmp_path):
        package = _build(tmp_path)
        manifest = json.loads(json.dumps(package.manifest))
        manifest["schedule_rows"][0]["section"] = "999x999PL"
        result = _verify(package, manifest=manifest)
        assert result.verification_status == SCHEDULE_ARTIFACT_STATUS_FAILED
        assert result.content_consistency == "FAILED"

    @pytest.mark.skipif(
        not ASSY_PDF.is_file(),
        reason="the pinned genuine ASSY source PDF is not present")
    def test_the_genuine_pinned_source_bytes_match(self, tmp_path):
        payload = ASSY_PDF.read_bytes()
        store = _store(
            assy_sha=ASSY_PDF_SHA256, assy_byte_size=len(payload))
        package = _build(
            tmp_path, store=store, source_reader=lambda path: payload)
        block = package.manifest["source_byte_identity"]
        assert block["status"] == SOURCE_BYTE_MATCH
        assert block["computed"]["content_sha256"] == ASSY_PDF_SHA256
        assert block["computed"]["page_count"] == 7
