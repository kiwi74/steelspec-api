"""M1.0.1 — verified live-source evidence authority.

`bind_evidence` must not trust caller-supplied document, drawing, revision or crop identity.
This module provides the verification seam and the production implementation:

* document belongs to the clarification's project;
* supplied source SHA-256 matches the stored document content SHA;
* drawing belongs to that project and that document;
* page is within the source document/drawing page count;
* drawing number and revision are supported by the authoritative page capture;
* the crop SHA-256 is derived from the real source bytes through the approved renderer.

The readers, source reader and renderer are injectable so the verification logic is testable
without a database or storage.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import tempfile
from collections.abc import Mapping
from typing import Any, Protocol

from app.production_clarification_workflow.domain import (
    EVIDENCE_CROP_SHA_MISMATCH,
    EVIDENCE_DOCUMENT_NOT_FOUND,
    EVIDENCE_DOCUMENT_PROJECT_MISMATCH,
    EVIDENCE_DRAWING_DOCUMENT_MISMATCH,
    EVIDENCE_DRAWING_IDENTITY_UNVERIFIED,
    EVIDENCE_DRAWING_NOT_FOUND,
    EVIDENCE_DRAWING_PROJECT_MISMATCH,
    EVIDENCE_PAGE_INVALID,
    EVIDENCE_PAGE_UNVERIFIED,
    EVIDENCE_RENDER_FAILED,
    EVIDENCE_REVISION_MISMATCH,
    EVIDENCE_SOURCE_SHA_MISMATCH,
    EVIDENCE_SOURCE_SHA_MISSING,
    EVIDENCE_SOURCE_UNREADABLE,
    EVIDENCE_AUTHORITY_REQUIRED,
    ClarificationWorkflowRefused,
    validate_region,
)

MAX_SOURCE_BYTES = 50 * 1024 * 1024


class EvidenceAuthority(Protocol):
    def verify(
        self,
        *,
        project_id: str,
        document_id: str,
        source_sha256: str,
        drawing_id: str,
        drawing_number: str,
        page_number: int,
        revision: str,
        region: tuple[float, float, float, float] | None,
        crop_sha256: str,
    ) -> None: ...


class LiveEvidenceAuthority:
    """Production verifier using the live document/drawing/capture records and renderer."""

    def __init__(
        self,
        *,
        document_reader=None,
        drawing_reader=None,
        page_identity_reader=None,
        source_reader=None,
        renderer=None,
    ) -> None:
        self._document_reader = document_reader or self._default_document_reader
        self._drawing_reader = drawing_reader or self._default_drawing_reader
        self._page_identity_reader = (
            page_identity_reader or self._default_page_identity_reader)
        self._source_reader = source_reader or self._default_source_reader
        self._renderer = renderer if renderer is not None else self._default_renderer()

    # ------------------------------------------------------------------
    # Production readers (lazy imports; never called by offline tests)
    # ------------------------------------------------------------------
    @staticmethod
    def _client():
        from app.supabase_client import supabase

        return supabase

    def _default_document_reader(self, project_id: str, document_id: str):
        rows = self._client().table("project_documents").select(
            "id,project_id,storage_path,file_name,page_count,content_sha256,revision_label"
        ).eq("id", document_id).eq("project_id", project_id).limit(1).execute().data or []
        return dict(rows[0]) if rows else None

    def _default_drawing_reader(self, drawing_id: str):
        rows = self._client().table("drawings").select(
            "id,drawing_set_id,document_id,page_count"
        ).eq("id", drawing_id).limit(1).execute().data or []
        if not rows:
            return None
        drawing = dict(rows[0])
        sets = self._client().table("drawing_sets").select(
            "project_id").eq("id", drawing.get("drawing_set_id")).limit(1).execute().data or []
        drawing["project_id"] = sets[0].get("project_id") if sets else None
        return drawing

    def _default_page_identity_reader(self, drawing_id: str, page_number: int):
        rows = self._client().table("page_extraction_captures").select(
            "payload,captured_at,parse_failed"
        ).eq("drawing_id", drawing_id).eq(
            "page_number", page_number).order("captured_at", desc=True).execute().data or []
        for row in rows:
            payload = row.get("payload") or {}
            if isinstance(payload, str):
                try:
                    payload = json.loads(payload)
                except ValueError:
                    continue
            if not isinstance(payload, Mapping):
                continue
            drawing_number = payload.get("drawing_number")
            revision = payload.get("revision")
            if drawing_number and revision:
                return {
                    "drawing_number": str(drawing_number),
                    "revision": str(revision),
                }
        return None

    @staticmethod
    def _default_source_reader(storage_path: str) -> bytes:
        from app.storage_download import download_from_uploads

        return download_from_uploads(storage_path, max_bytes=MAX_SOURCE_BYTES)

    @staticmethod
    def _default_renderer():
        from app.ai_analysis.pdf_vision_analyzer import render_region_to_png

        return render_region_to_png

    # ------------------------------------------------------------------
    # Verification
    # ------------------------------------------------------------------
    def verify(
        self,
        *,
        project_id: str,
        document_id: str,
        source_sha256: str,
        drawing_id: str,
        drawing_number: str,
        page_number: int,
        revision: str,
        region: tuple[float, float, float, float] | None,
        crop_sha256: str,
    ) -> None:
        document = self._document_reader(project_id, document_id)
        if document is None:
            raise ClarificationWorkflowRefused(
                EVIDENCE_DOCUMENT_NOT_FOUND,
                "the named source document does not exist in this project.")
        if str(document.get("project_id")) != str(project_id):
            raise ClarificationWorkflowRefused(
                EVIDENCE_DOCUMENT_PROJECT_MISMATCH,
                "the source document belongs to another project.")
        stored_sha = document.get("content_sha256")
        if not stored_sha:
            raise ClarificationWorkflowRefused(
                EVIDENCE_SOURCE_SHA_MISSING,
                "the source document has no recorded content SHA-256.")
        if str(stored_sha) != str(source_sha256):
            raise ClarificationWorkflowRefused(
                EVIDENCE_SOURCE_SHA_MISMATCH,
                "the supplied source SHA-256 does not match the document's stored bytes.")

        if not drawing_id:
            raise ClarificationWorkflowRefused(
                EVIDENCE_DRAWING_NOT_FOUND,
                "verified evidence requires the source drawing.")
        drawing = self._drawing_reader(drawing_id)
        if drawing is None:
            raise ClarificationWorkflowRefused(
                EVIDENCE_DRAWING_NOT_FOUND,
                "the named drawing does not exist.")
        if str(drawing.get("project_id")) != str(project_id):
            raise ClarificationWorkflowRefused(
                EVIDENCE_DRAWING_PROJECT_MISMATCH,
                "the drawing belongs to another project.")
        if str(drawing.get("document_id")) != str(document_id):
            raise ClarificationWorkflowRefused(
                EVIDENCE_DRAWING_DOCUMENT_MISMATCH,
                "the drawing does not belong to the named source document.")

        document_pages = document.get("page_count")
        if not isinstance(document_pages, int) or isinstance(document_pages, bool):
            raise ClarificationWorkflowRefused(
                EVIDENCE_PAGE_UNVERIFIED,
                "the source document has no recorded page count; the page cannot be verified.")
        if not isinstance(page_number, int) or isinstance(page_number, bool) \
                or page_number < 1 or page_number > document_pages:
            raise ClarificationWorkflowRefused(
                EVIDENCE_PAGE_INVALID,
                f"page {page_number!r} is outside the source document's 1..{document_pages}.")
        drawing_pages = drawing.get("page_count")
        if isinstance(drawing_pages, int) and not isinstance(drawing_pages, bool) \
                and page_number > drawing_pages:
            raise ClarificationWorkflowRefused(
                EVIDENCE_PAGE_INVALID,
                f"page {page_number!r} is outside the drawing's 1..{drawing_pages}.")

        identity = self._page_identity_reader(drawing_id, page_number)
        if identity is None:
            raise ClarificationWorkflowRefused(
                EVIDENCE_DRAWING_IDENTITY_UNVERIFIED,
                "no source capture supports the drawing number and revision for this page.")
        if str(identity.get("drawing_number")) != str(drawing_number):
            raise ClarificationWorkflowRefused(
                EVIDENCE_DRAWING_IDENTITY_UNVERIFIED,
                "the supplied drawing number is not the source capture's drawing number.")
        if str(identity.get("revision")) != str(revision):
            raise ClarificationWorkflowRefused(
                EVIDENCE_REVISION_MISMATCH,
                "the supplied revision is not the source capture's revision.")

        normalised_region = validate_region(region) or (0.0, 0.0, 1.0, 1.0)
        storage_path = document.get("storage_path")
        if not storage_path:
            raise ClarificationWorkflowRefused(
                EVIDENCE_SOURCE_UNREADABLE,
                "the source document has no storage path.")
        try:
            payload = self._source_reader(str(storage_path))
        except Exception as error:  # noqa: BLE001 - a read failure is a stated refusal
            raise ClarificationWorkflowRefused(
                EVIDENCE_SOURCE_UNREADABLE,
                f"the source document could not be read ({type(error).__name__}).") from error
        if not payload:
            raise ClarificationWorkflowRefused(
                EVIDENCE_SOURCE_UNREADABLE, "the source document returned no bytes.")
        try:
            actual_crop_sha = self._crop_sha(
                payload, page_number, normalised_region)
        except Exception as error:  # noqa: BLE001
            raise ClarificationWorkflowRefused(
                EVIDENCE_RENDER_FAILED,
                f"the source crop could not be rendered ({type(error).__name__}).") from error
        if not hmac.compare_digest(actual_crop_sha, str(crop_sha256)):
            raise ClarificationWorkflowRefused(
                EVIDENCE_CROP_SHA_MISMATCH,
                "the supplied crop SHA-256 does not match the rendered source crop.")

    def _crop_sha(
        self, payload: bytes, page_number: int,
        region: tuple[float, float, float, float],
    ) -> str:
        handle = tempfile.NamedTemporaryFile(
            prefix="steelspec-m101-evidence-", suffix=".pdf", delete=False)
        try:
            handle.write(payload)
            handle.flush()
            handle.close()
            png = self._renderer(handle.name, page_number, region)
            return hashlib.sha256(png).hexdigest()
        finally:
            try:
                os.unlink(handle.name)
            except OSError:
                pass


def require_evidence_authority(authority: EvidenceAuthority | None) -> EvidenceAuthority:
    if authority is None:
        raise ClarificationWorkflowRefused(
            EVIDENCE_AUTHORITY_REQUIRED,
            "evidence binding requires a configured live evidence authority.")
    return authority
