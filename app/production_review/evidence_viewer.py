"""
M1.42 — THE COORDINATE-ANCHORED EVIDENCE VIEWER (READ-ONLY).

WHAT THIS IS
============
One resolution of ONE recorded J28 annotation occurrence (or the J66 citation
that names the same address) to a bounded crop of the REAL source page, rendered
by the EXISTING region renderer in `app.ai_analysis.pdf_vision_analyzer`
(`plan_region_render` / `render_region_to_png`). It adds no second renderer and
no second coordinate system.

WHAT IT WILL NOT DO
===================
  * It never extracts, interprets, normalises or proposes an engineering value.
    The rendered pixels are the source drawing; the response says so.
  * It never guesses a coordinate. The request names the occurrence's OWN
    primary key — drawing, page, analysis run, x, y — and the server looks that
    exact row up in the project's recorded occurrences. A coordinate that is not
    recorded is not found, not approximated.
  * It never substitutes another document. The document is resolved from the
    drawing's own `document_id`; the request cannot name a document or a path.
  * It never silently transforms the coordinate system. J28 reports the mark's
    first-glyph origin in POINTS from the page's LEFT and TOP edges. The crop is
    built in exactly that convention and normalised by the page's OWN MediaBox
    width and height. A MediaBox whose origin is not (0, 0) is REFUSED, because
    the extractor's convention does not prove where those coordinates land on
    such a page. A right-angle `/Rotate` is applied by the EXISTING renderer for
    display only; the response states the rotation and the swapped display axes,
    and the recorded point is never moved. A non-right-angle rotation is refused.
  * It never reads an arbitrary path or bucket. Only the resolved document's own
    recorded `storage_path`, through the existing bounded uploads downloader.
  * It never writes to storage, the database or a migration. The downloaded
    bytes are written to a LOCAL temporary file only because the existing
    renderer takes a path; that file is deleted in a `finally`.

COORDINATE CONVENTION (the one place it is stated)
==================================================
J28 `annotation_x` / `annotation_y` are PDF points, measured from the page's
LEFT and TOP edges (the extractor's top-left convention). Normalisation is:

    x_norm = annotation_x / MediaBox.width
    y_norm = annotation_y / MediaBox.height

No origin offset is added and no rotation is applied. A page with a non-zero
MediaBox origin or a non-zero `/Rotate` is refused rather than adjusted.

THE CROP
========
A fixed `CROP_MARGIN_PT` around the point, clipped to the page's own edges. The
point itself is never moved. The response states the requested margin, the
actual point rectangle and the normalised region, so a reviewer can see exactly
what was rendered.
"""
from __future__ import annotations

import base64
import dataclasses
import math
import os
import tempfile
from collections.abc import Mapping, Sequence
from typing import Any

from app.drawing_reading.source_document import source_document_sha256_of_bytes
from app.production_review.source_inventory import build_source_inventory

__all__ = [
    "SCHEMA",
    "EVIDENCE_SOURCE_TEXT",
    "EVIDENCE_FIELD_CITATION",
    "EVIDENCE_KINDS",
    "PROVENANCE_SOURCE_TEXT",
    "PROVENANCE_HUMAN_RECORDED",
    "ASSOCIATION_VERIFIED",
    "ASSOCIATION_UNVERIFIED",
    "CROP_MARGIN_PT",
    "MIN_CROP_MARGIN_PT",
    "MAX_CROP_MARGIN_PT",
    "MAX_SOURCE_BYTES",
    "MAX_RENDERED_BYTES",
    "CROP_QUERY_FIELDS",
    "EVIDENCE_VIEWER_REFUSALS",
    "EVIDENCE_VIEWER_SCOPE_STATEMENT",
    "EvidenceViewerRefused",
    "EvidenceView",
    "resolve_evidence_view",
]

SCHEMA = "steelspec-evidence-viewer-1"

EVIDENCE_SOURCE_TEXT = "SOURCE_TEXT"
EVIDENCE_FIELD_CITATION = "FIELD_CITATION"
EVIDENCE_KINDS = (EVIDENCE_SOURCE_TEXT, EVIDENCE_FIELD_CITATION)

PROVENANCE_SOURCE_TEXT = "SOURCE_TEXT"
PROVENANCE_HUMAN_RECORDED = "HUMAN_RECORDED"

ASSOCIATION_VERIFIED = "VERIFIED"
ASSOCIATION_UNVERIFIED = "UNVERIFIED"

#: A presentation margin only. It is not read from the drawing, never scaled by a
#: font size and never claimed to be the extent of the text run. The crop is
#: clipped to the page; the point itself is unchanged.
CROP_MARGIN_PT = 140.0
MIN_CROP_MARGIN_PT = 24.0
MAX_CROP_MARGIN_PT = 240.0

#: Bounds on the two resources this read can consume. The source PDF is capped
#: before it is held in memory; the rendered PNG is capped after rendering.
MAX_SOURCE_BYTES = 50 * 1024 * 1024
MAX_RENDERED_BYTES = 8 * 1024 * 1024

CROP_QUERY_FIELDS = frozenset({
    "evidence_kind", "drawing_id", "page_number", "analysis_run_id",
    "annotation_x", "annotation_y",
    # FIELD_CITATION only.
    "review_revision", "review_package_id", "field_name", "ordinal",
})

EVIDENCE_VIEWER_REFUSALS = (
    "EVIDENCE_VIEWER_INPUT_REFUSED",
    "EVIDENCE_VIEWER_EVIDENCE_NOT_FOUND",
    "EVIDENCE_VIEWER_EVIDENCE_AMBIGUOUS",
    "EVIDENCE_VIEWER_DOCUMENT_UNRESOLVED",
    "EVIDENCE_VIEWER_DOCUMENT_MISMATCH",
    "EVIDENCE_VIEWER_LINEAGE_AMBIGUOUS",
    "EVIDENCE_VIEWER_LINEAGE_NOT_SELECTED",
    "EVIDENCE_VIEWER_SOURCE_BYTES_MISMATCH",
    "EVIDENCE_VIEWER_PAGE_MISMATCH",
    "EVIDENCE_VIEWER_COORDINATE_OUT_OF_PAGE",
    "EVIDENCE_VIEWER_COORDINATE_FRAME_UNSUPPORTED",
    "EVIDENCE_VIEWER_PAGE_ROTATED_UNSUPPORTED",
    "EVIDENCE_VIEWER_SOURCE_UNAVAILABLE",
    "EVIDENCE_VIEWER_RENDER_FAILED",
    "EVIDENCE_VIEWER_RENDER_TOO_LARGE",
    "EVIDENCE_VIEWER_STRIP_LIMIT",
    "EVIDENCE_VIEWER_STORE_UNAVAILABLE",
)

EVIDENCE_VIEWER_SCOPE_STATEMENT = (
    "A crop is a view of the source drawing, not an engineering interpretation, "
    "approval or fabrication instruction. The recorded occurrence address and the "
    "exact pixel rectangle are reported; no value is extracted from the image."
)


class EvidenceViewerRefused(ValueError):
    """A named refusal. Carries the code and a caller-safe statement."""

    def __init__(self, code: str, statement: str) -> None:
        if code not in EVIDENCE_VIEWER_REFUSALS:
            raise ValueError(f"unknown evidence-viewer refusal code {code!r}")
        super().__init__(f"{code}: {statement}")
        self.code = code
        self.statement = statement


@dataclasses.dataclass(frozen=True)
class EvidenceView:
    project_id: str
    evidence_kind: str
    provenance: str
    evidence: Mapping[str, Any]
    document: Mapping[str, Any]
    drawing: Mapping[str, Any]
    page: Mapping[str, Any]
    crop: Mapping[str, Any]
    association: Mapping[str, Any]
    png: bytes
    statements: tuple[str, ...] = (EVIDENCE_VIEWER_SCOPE_STATEMENT,)

    def to_response(self) -> dict[str, Any]:
        return {
            "schema": SCHEMA,
            "project_id": self.project_id,
            "evidence": dict(self.evidence),
            "document": dict(self.document),
            "drawing": dict(self.drawing),
            "page": dict(self.page),
            "crop": dict(self.crop),
            "association": dict(self.association),
            "render": {
                "rendered": True,
                "media_type": "image/png",
                "byte_count": len(self.png),
                "base64": base64.b64encode(self.png).decode("ascii"),
            },
            "statements": list(self.statements),
            "engineering_approval": False,
            "fabrication_ready": False,
        }


# --------------------------------------------------------------------------------------
# Seams.
# --------------------------------------------------------------------------------------
def _repository():
    from app.engineering_data import repository

    return repository


def _citation_store():
    from app.engineering_data import connection_review_repository

    return connection_review_repository


def _citation_store_for(repository: Any) -> Any:
    """The citation reader: the injected repository when it implements one, else J66's.

    The citation reads live in the review store, not in the general repository, so the
    production path must use `connection_review_repository`. A test double that serves
    both reads is reused as-is.
    """
    if callable(getattr(repository, "load_review_citations", None)):
        return repository
    return _citation_store()


def _capture_reader():
    from app.engineering_data import page_extraction_capture

    return page_extraction_capture


def _renderer():
    from app.ai_analysis import pdf_vision_analyzer

    return pdf_vision_analyzer


def _default_source_reader(path: str) -> bytes:
    from app.storage_download import download_from_uploads

    return download_from_uploads(path, max_bytes=MAX_SOURCE_BYTES)


def _store_is_absent(error: BaseException) -> bool:
    code = getattr(error, "code", None)
    if code == "PGRST205":
        return True
    text = str(error)
    return "PGRST205" in text or "Could not find the table" in text


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _same(left: Any, right: float) -> bool:
    number = _number(left)
    return number is not None and number == right


def _document_wire(row: Mapping[str, Any]) -> dict[str, Any]:
    """The document's recorded identity, without its storage path."""
    return {
        "document_id": row.get("id"),
        "file_name": row.get("file_name"),
        "source_format": row.get("source_format"),
        "byte_size": row.get("byte_size"),
        "page_count": row.get("page_count"),
        "content_sha256": row.get("content_sha256"),
        "role": row.get("role"),
        "revision_label": row.get("revision_label"),
        "supersedes_document_id": row.get("supersedes_document_id"),
    }


def _drawing_wire(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "drawing_id": row.get("id"),
        "drawing_set_id": row.get("drawing_set_id"),
        "document_id": row.get("document_id"),
        "file_name": row.get("file_name"),
        "page_count": row.get("page_count"),
    }


def _evidence_wire(row: Mapping[str, Any], *, kind: str, provenance: str,
                   citation: Any | None) -> dict[str, Any]:
    evidence_json = row.get("evidence")
    raw_text = (
        evidence_json.get("raw_text_run")
        if isinstance(evidence_json, Mapping) else None
    )
    return {
        "kind": kind,
        "provenance": provenance,
        "drawing_id": row.get("drawing_id"),
        "page_number": row.get("page_number"),
        "analysis_run_id": row.get("analysis_run_id"),
        "annotation_x": _number(row.get("annotation_x")),
        "annotation_y": _number(row.get("annotation_y")),
        "extractor_version": row.get("extractor_version"),
        "source_pdf_sha256": row.get("source_pdf_sha256"),
        "mark_candidate": row.get("mark_candidate"),
        "mark_readable": row.get("mark_readable"),
        "raw_text_run": raw_text,
        "citation": None if citation is None else {
            "review_revision": getattr(citation, "review_revision", None),
            "review_package_id": getattr(citation, "review_package_id", None),
            "field_name": getattr(citation, "field_name", None),
            "ordinal": getattr(citation, "ordinal", None),
            "citation_kind": getattr(citation, "citation_kind", None),
            "document_id": getattr(citation, "document_id", None),
            "drawing_id": getattr(citation, "drawing_id", None),
            "page_number": getattr(citation, "page_number", None),
            "analysis_run_id": getattr(citation, "analysis_run_id", None),
        },
    }


def _page_identity(
    repository: Any, captures: Any, drawing_id: str, page_number: int,
) -> tuple[Mapping[str, Any], Mapping[str, Any] | None]:
    """The page's OWN captured sheet identity, when a capture records one.

    A page that states none leaves every field None. Nothing is carried over from
    page 1 or from the drawing row.
    """
    try:
        rows = repository.page_extraction_captures_for_drawing(drawing_id)
        pages = captures.accumulated_page_mappings(rows)
    except Exception:  # noqa: BLE001 - page identity is supplementary, never a reason to fail
        return {
            "page_number": page_number, "drawing_number": None,
            "drawing_title": None, "revision": None, "captured": False,
        }, None
    for page in pages:
        get = page.get if isinstance(page, Mapping) else lambda name, p=page: getattr(p, name, None)
        number = get("page_number")
        if number == page_number:
            return {
                "page_number": page_number,
                "drawing_number": get("drawing_number"),
                "drawing_title": get("drawing_title"),
                "revision": get("revision"),
                "captured": True,
            }, page
    return {
        "page_number": page_number, "drawing_number": None,
        "drawing_title": None, "revision": None, "captured": False,
    }, None


def _find_occurrence(rows: Sequence[Mapping[str, Any]], *,
                     drawing_id: str, page_number: int, analysis_run_id: str,
                     x: float, y: float) -> Mapping[str, Any]:
    matches = [
        row for row in rows
        if row.get("drawing_id") == drawing_id
        and row.get("page_number") == page_number
        and row.get("analysis_run_id") == analysis_run_id
        and _same(row.get("annotation_x"), x)
        and _same(row.get("annotation_y"), y)
    ]
    if not matches:
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_EVIDENCE_NOT_FOUND",
            "no annotation occurrence of this project has exactly this drawing, "
            "page, analysis run and coordinate. A coordinate that is not recorded "
            "is never approximated.",
        )
    if len(matches) > 1:
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_EVIDENCE_AMBIGUOUS",
            f"{len(matches)} recorded occurrences share this exact address; the "
            "viewer will not choose one.",
        )
    return matches[0]


def _find_citation(citations: Sequence[Any], *, project_id: str,
                   review_revision: int, review_package_id: str,
                   field_name: str, ordinal: int,
                   occurrence: Mapping[str, Any]) -> Any:
    occurrence_x = _number(occurrence.get("annotation_x"))
    occurrence_y = _number(occurrence.get("annotation_y"))
    if occurrence_x is None or occurrence_y is None:
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_EVIDENCE_NOT_FOUND",
            "the occurrence records no numeric coordinate, so no citation can name it.",
        )
    matches = [
        citation for citation in citations
        if getattr(citation, "project_id", None) == project_id
        and getattr(citation, "review_revision", None) == review_revision
        and getattr(citation, "review_package_id", None) == review_package_id
        and getattr(citation, "field_name", None) == field_name
        and getattr(citation, "ordinal", None) == ordinal
        and getattr(citation, "drawing_id", None) == occurrence.get("drawing_id")
        and getattr(citation, "page_number", None) == occurrence.get("page_number")
        and getattr(citation, "analysis_run_id", None) == occurrence.get("analysis_run_id")
        and _same(getattr(citation, "annotation_x", None), occurrence_x)
        and _same(getattr(citation, "annotation_y", None), occurrence_y)
    ]
    if not matches:
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_EVIDENCE_NOT_FOUND",
            "no recorded citation at this revision/package/field/ordinal names "
            "exactly this occurrence address.",
        )
    if len(matches) > 1:
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_EVIDENCE_AMBIGUOUS",
            f"{len(matches)} recorded citations share this exact identity; the "
            "viewer will not choose one.",
        )
    return matches[0]


def _project_drawings(repository: Any, project_id: str) -> list[Mapping[str, Any]]:
    drawings: list[Mapping[str, Any]] = []
    for drawing_set in repository.drawing_sets_for_project(project_id):
        drawings.extend(repository.drawings_for_drawing_set(drawing_set.get("id")))
    return drawings


def _lineage_state(inventory: Any, drawing_id: str) -> str:
    """What the M1.40 inventory says about this drawing's review lineage."""
    for lineage in inventory.documents:
        if lineage.drawing_id == drawing_id:
            return lineage.state
        if drawing_id in lineage.ambiguous_drawing_ids:
            return "LINEAGE_AMBIGUOUS"
    for lineage in inventory.unattributed:
        if lineage.drawing_id == drawing_id:
            return "UNATTRIBUTED"
    return "LINEAGE_NOT_SELECTED"


def _crop(
    width: float, height: float, x: float, y: float, margin: float,
) -> tuple[tuple[float, float, float, float], tuple[float, float, float, float]]:
    """The exact top-left point rectangle and its normalised MediaBox form.

    The point itself is unchanged. The margin is clipped at the page's edges so
    the crop always lies on the page; the response states both forms.
    """
    if not (math.isfinite(width) and math.isfinite(height) and width > 0 and height > 0):
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_PAGE_MISMATCH",
            "the source page's MediaBox has no positive finite extent.",
        )
    if not (0.0 <= x <= width and 0.0 <= y <= height):
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_COORDINATE_OUT_OF_PAGE",
            f"the recorded coordinate ({x}, {y}) lies outside the source page's "
            f"{width} x {height} pt area.",
        )
    x0 = max(0.0, x - margin)
    y0 = max(0.0, y - margin)
    x1 = min(width, x + margin)
    y1 = min(height, y + margin)
    if not (x0 < x1 and y0 < y1):
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_COORDINATE_OUT_OF_PAGE",
            "the bounded crop around this coordinate has no extent on the page.",
        )
    return (x0, y0, x1, y1), (x0 / width, y0 / height, x1 / width, y1 / height)


def _page_facts(payload: bytes, page_number: int, expected_page_count: int | None) -> dict[str, Any]:
    """The source page's own MediaBox and rotation, and the refusals they earn."""
    import io

    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(payload))
    except Exception as error:  # noqa: BLE001 - bytes that are not a readable PDF
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_RENDER_FAILED",
            f"the downloaded source is not a readable PDF ({type(error).__name__}).",
        ) from error
    count = len(reader.pages)
    if expected_page_count is not None and count != expected_page_count:
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_PAGE_MISMATCH",
            f"the downloaded source has {count} page(s), but the document records "
            f"{expected_page_count}; the bytes are not the recorded document.",
        )
    if not (1 <= page_number <= count):
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_PAGE_MISMATCH",
            f"page {page_number} is not a page of the downloaded source "
            f"({count} page(s)).",
        )
    page = reader.pages[page_number - 1]
    rotation = int(getattr(page, "rotation", 0) or 0) % 360
    if rotation % 90 != 0:
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_PAGE_ROTATED_UNSUPPORTED",
            f"page {page_number} declares /Rotate {rotation}, which is not a multiple "
            "of 90; the recorded coordinates cannot be displayed without a rotation "
            "this viewer will not guess.",
        )
    box = page.mediabox
    left, bottom = float(box.left), float(box.bottom)
    width, height = float(box.width), float(box.height)
    if abs(left) > 1e-6 or abs(bottom) > 1e-6:
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_COORDINATE_FRAME_UNSUPPORTED",
            f"the page's MediaBox origin is ({left}, {bottom}), not (0, 0); the "
            "recorded top-left coordinates cannot be mapped to it without a "
            "translation this viewer will not guess.",
        )
    return {
        "page_number": page_number,
        "page_count": count,
        "rotation": rotation,
        "width_pt": width,
        "height_pt": height,
        "mediabox": [left, bottom, float(box.right), float(box.top)],
    }


def _png_size(png: bytes) -> tuple[int, int]:
    if len(png) < 24 or not png.startswith(b"\x89PNG\r\n\x1a\n"):
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_RENDER_FAILED",
            "the renderer did not return a PNG.",
        )
    return (int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big"))


def resolve_evidence_view(
    project_id: str,
    *,
    owner_id: str,
    evidence_kind: str = EVIDENCE_SOURCE_TEXT,
    drawing_id: str,
    page_number: int,
    analysis_run_id: str,
    annotation_x: float,
    annotation_y: float,
    margin_pt: float = CROP_MARGIN_PT,
    review_revision: int | None = None,
    review_package_id: str | None = None,
    field_name: str | None = None,
    ordinal: int | None = None,
    repository: Any | None = None,
    citation_store: Any | None = None,
    capture_reader: Any | None = None,
    source_reader: Any | None = None,
    inventory: Any | None = None,
) -> EvidenceView:
    """One recorded evidence address → one bounded crop of the real source page.

    Every argument that is not a seam is a FILTER over recorded data. Nothing here
    accepts a value, a path, a bucket, a page image or an engineering field.
    """
    if evidence_kind not in EVIDENCE_KINDS:
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_INPUT_REFUSED",
            f"evidence_kind must be one of {list(EVIDENCE_KINDS)} (got {evidence_kind!r}).",
        )
    if not isinstance(margin_pt, (int, float)) or isinstance(margin_pt, bool) \
            or not math.isfinite(float(margin_pt)) \
            or not (MIN_CROP_MARGIN_PT <= float(margin_pt) <= MAX_CROP_MARGIN_PT):
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_INPUT_REFUSED",
            f"margin_pt must be between {MIN_CROP_MARGIN_PT} and {MAX_CROP_MARGIN_PT}.",
        )
    if evidence_kind == EVIDENCE_FIELD_CITATION and (
        review_revision is None or not review_package_id
        or not field_name or ordinal is None
    ):
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_INPUT_REFUSED",
            "a FIELD_CITATION view requires review_revision, review_package_id, "
            "field_name and ordinal.",
        )
    if evidence_kind == EVIDENCE_SOURCE_TEXT and any(
        value is not None for value in
        (review_revision, review_package_id, field_name, ordinal)
    ):
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_INPUT_REFUSED",
            "a SOURCE_TEXT view takes no citation selector.",
        )

    repo = repository if repository is not None else _repository()
    cites = (
        citation_store if citation_store is not None
        else _citation_store_for(repo)
    )
    captures = capture_reader if capture_reader is not None else _capture_reader()
    reader = source_reader if source_reader is not None else _default_source_reader

    # ---- 1. THE DRAWING IS ONE OF THIS PROJECT'S OWN, by a read that already exists.
    try:
        drawings = _project_drawings(repo, project_id)
        occurrences = repo.pdf_annotation_occurrences_for_project(project_id)
    except Exception as error:  # noqa: BLE001
        if _store_is_absent(error):
            raise EvidenceViewerRefused(
                "EVIDENCE_VIEWER_STORE_UNAVAILABLE",
                "a table this viewer reads is not present in this deployment.",
            ) from error
        raise
    drawing = next((row for row in drawings if row.get("id") == drawing_id), None)
    if drawing is None:
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_EVIDENCE_NOT_FOUND",
            "the named drawing is not one of this project's drawings.",
        )

    # ---- 2. THE SOURCE DOCUMENT, from the drawing's own `document_id`.
    try:
        document = repo.document_for_drawing(drawing_id)
    except Exception as error:  # noqa: BLE001
        if _store_is_absent(error):
            raise EvidenceViewerRefused(
                "EVIDENCE_VIEWER_STORE_UNAVAILABLE",
                "the source-document store is not present in this deployment.",
            ) from error
        raise
    if document is None:
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_DOCUMENT_UNRESOLVED",
            "this drawing names no source document, so the evidence's source "
            "cannot be proved and nothing is rendered.",
        )
    if document.get("project_id") != project_id:
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_DOCUMENT_MISMATCH",
            "the drawing's source document belongs to another project.",
        )
    if drawing.get("document_id") != document.get("id"):
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_DOCUMENT_MISMATCH",
            "the drawing and its resolved document disagree about the document id.",
        )

    # ---- 3. THE REVIEW LINEAGE: the same M1.40 rule, reused.
    try:
        inv = inventory if inventory is not None else build_source_inventory(
            project_id, repository=repo, captures=captures,
        )
    except Exception as error:  # noqa: BLE001
        if _store_is_absent(error):
            raise EvidenceViewerRefused(
                "EVIDENCE_VIEWER_STORE_UNAVAILABLE",
                "a table this viewer reads is not present in this deployment.",
            ) from error
        raise
    lineage = _lineage_state(inv, drawing_id)
    if lineage == "LINEAGE_AMBIGUOUS":
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_LINEAGE_AMBIGUOUS",
            "the document has more than one drawing and no recorded selection; "
            "which reading is its review lineage is a human decision.",
        )
    if lineage == "UNATTRIBUTED":
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_DOCUMENT_UNRESOLVED",
            "this drawing is not attributed to a source document of the project.",
        )
    if lineage == "LINEAGE_NOT_SELECTED":
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_LINEAGE_NOT_SELECTED",
            "this drawing is not the document's recorded review lineage.",
        )

    # ---- 4. THE EXACT RECORDED OCCURRENCE, by its own primary key.
    occurrence = _find_occurrence(
        occurrences, drawing_id=drawing_id, page_number=page_number,
        analysis_run_id=analysis_run_id, x=annotation_x, y=annotation_y,
    )

    citation = None
    if evidence_kind == EVIDENCE_FIELD_CITATION:
        try:
            citations = cites.load_review_citations(project_id, review_revision)
        except Exception as error:  # noqa: BLE001
            if _store_is_absent(error):
                raise EvidenceViewerRefused(
                    "EVIDENCE_VIEWER_STORE_UNAVAILABLE",
                    "the recorded-citation store is not present in this deployment.",
                ) from error
            if getattr(error, "code", None) == "SNAPSHOT_REFUSED_INSTANCE_AMBIGUOUS" \
                    or "review instance" in str(error).lower():
                raise EvidenceViewerRefused(
                    "EVIDENCE_VIEWER_EVIDENCE_AMBIGUOUS",
                    "the project records citations under more than one review "
                    "instance at this revision; the viewer will not merge them.",
                ) from error
            raise EvidenceViewerRefused(
                "EVIDENCE_VIEWER_EVIDENCE_NOT_FOUND",
                f"the recorded citations at revision {review_revision} could not be "
                f"read ({type(error).__name__}).",
            ) from error
        citation = _find_citation(
            citations, project_id=project_id, review_revision=review_revision,
            review_package_id=review_package_id, field_name=field_name,
            ordinal=ordinal, occurrence=occurrence,
        )
        if getattr(citation, "document_id", None) != document.get("id"):
            raise EvidenceViewerRefused(
                "EVIDENCE_VIEWER_DOCUMENT_MISMATCH",
                "the citation names a different source document from the drawing's.",
            )

    # ---- 5. SOURCE-BYTES ASSOCIATION, before anything is rendered.
    occurrence_sha = _text(occurrence.get("source_pdf_sha256"))
    document_sha = _text(document.get("content_sha256"))
    if occurrence_sha and document_sha and occurrence_sha != document_sha:
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_SOURCE_BYTES_MISMATCH",
            "the occurrence's recorded source bytes are not the document's recorded "
            "bytes; no crop is rendered from either.",
        )
    association = ASSOCIATION_VERIFIED if occurrence_sha and document_sha \
        else ASSOCIATION_UNVERIFIED

    # ---- 6. THE RECORDED SOURCE BYTES, through the bounded uploads reader.
    #
    # The path is the document's own recorded one, AND it must sit under the
    # authorized owner/project prefix the ingestion route writes. A row that names
    # another owner's or another project's object is refused before storage is
    # touched: the caller never names a path, and a stored row cannot redirect this
    # read outside the project either.
    storage_path = _text(document.get("storage_path"))
    if storage_path is None:
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_SOURCE_UNAVAILABLE",
            "the source document records no stored object.",
        )
    segments = storage_path.split("/")
    if (
        "\\" in storage_path
        or len(segments) < 3
        or segments[0] != owner_id
        or segments[1] != project_id
        or any(segment in ("", ".", "..") for segment in segments)
    ):
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_DOCUMENT_MISMATCH",
            "the document's recorded storage path is not under this project owner's "
            "own prefix; no object is read.",
        )
    try:
        payload = reader(storage_path)
    except Exception as error:  # noqa: BLE001 - transport and storage failures
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_SOURCE_UNAVAILABLE",
            f"the source document could not be read ({type(error).__name__}).",
        ) from error
    if not payload:
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_SOURCE_UNAVAILABLE",
            "the source document's stored object is empty.",
        )
    downloaded_sha = source_document_sha256_of_bytes(payload)
    if document_sha and downloaded_sha != document_sha:
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_SOURCE_BYTES_MISMATCH",
            "the stored source bytes do not hash to the document's recorded "
            "content SHA-256; no crop is rendered.",
        )
    if occurrence_sha and downloaded_sha != occurrence_sha:
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_SOURCE_BYTES_MISMATCH",
            "the stored source bytes do not hash to the occurrence's recorded "
            "source SHA-256; no crop is rendered.",
        )

    # ---- 7. PAGE FACTS and the exact top-left point rectangle.
    expected_page_count = document.get("page_count")
    if isinstance(expected_page_count, bool) or not isinstance(expected_page_count, int):
        expected_page_count = None
    facts = _page_facts(payload, page_number, expected_page_count)
    rect, region = _crop(
        facts["width_pt"], facts["height_pt"], annotation_x, annotation_y,
        float(margin_pt),
    )

    plan = _renderer().plan_region_render(
        _media_box(facts), region, page_number=page_number,
    )
    # The EXISTING renderer applies the page's own /Rotate for display (pdftoppm
    # honours it), so a right-angle rotation swaps the rendered image's axes. The
    # crop RECTANGLE stays in the page's own unrotated coordinates — the point is
    # never moved — and the response states the rotation and the displayed size.
    swapped = facts["rotation"] in (90, 270)
    planned_width_px = plan.height_px if swapped else plan.width_px
    planned_height_px = plan.width_px if swapped else plan.height_px

    fd, path = tempfile.mkstemp(prefix="steelspec-evidence-", suffix=".pdf")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
        try:
            png = _renderer().render_region_to_png(path, page_number, region)
        except Exception as error:  # noqa: BLE001
            raise EvidenceViewerRefused(
                "EVIDENCE_VIEWER_RENDER_FAILED",
                f"the source region could not be rendered ({type(error).__name__}).",
            ) from error
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass

    if len(png) > MAX_RENDERED_BYTES:
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_RENDER_TOO_LARGE",
            f"the rendered crop is {len(png)} bytes, above the {MAX_RENDERED_BYTES} "
            "byte limit.",
        )
    width_px, height_px = _png_size(png)

    page_identity, _payload_page = _page_identity(
        repo, captures, drawing_id, page_number,
    )
    page_identity = {
        **page_identity,
        "width_pt": facts["width_pt"],
        "height_pt": facts["height_pt"],
        "rotation": facts["rotation"],
        "page_count": facts["page_count"],
    }

    return EvidenceView(
        project_id=project_id,
        evidence_kind=evidence_kind,
        provenance=(
            PROVENANCE_SOURCE_TEXT if evidence_kind == EVIDENCE_SOURCE_TEXT
            else PROVENANCE_HUMAN_RECORDED
        ),
        evidence=_evidence_wire(
            occurrence, kind=evidence_kind,
            provenance=(
                PROVENANCE_SOURCE_TEXT if evidence_kind == EVIDENCE_SOURCE_TEXT
                else PROVENANCE_HUMAN_RECORDED
            ),
            citation=citation,
        ),
        document=_document_wire(document),
        drawing=_drawing_wire(drawing),
        page=page_identity,
        crop={
            "margin_pt": float(margin_pt),
            "rect_pt": [rect[0], rect[1], rect[2], rect[3]],
            "region_normalised": [region[0], region[1], region[2], region[3]],
            "dpi": plan.dpi,
            "planned_width_px": planned_width_px,
            "planned_height_px": planned_height_px,
            "width_px": width_px,
            "height_px": height_px,
            "page_rotation": facts["rotation"],
            "display_axes_swapped": swapped,
            "coordinate_convention": (
                "PDF points from page LEFT/TOP in the page's OWN unrotated MediaBox; "
                "normalised by MediaBox width/height. The page's /Rotate is applied "
                "only for display by the existing renderer, which swaps the rendered "
                "image axes for 90/270 without moving the recorded point."
            ),
        },
        association={
            "state": association,
            "occurrence_source_pdf_sha256": occurrence_sha,
            "document_content_sha256": document_sha,
            "downloaded_sha256": downloaded_sha,
        },
        png=png,
        statements=(
            EVIDENCE_VIEWER_SCOPE_STATEMENT,
            "The crop is the source drawing's own pixels. The text run and mark are "
            "shown because the occurrence recorded them; neither is re-read from the "
            "image.",
            "The crop margin is a presentation choice and is not the measured extent "
            "of the text run.",
        ),
    )


def _media_box(facts: Mapping[str, Any]) -> Any:
    """A MediaBox-shaped object for `plan_region_render`, from the facts already read."""
    from types import SimpleNamespace

    left, bottom, right, top = facts["mediabox"]
    return SimpleNamespace(
        left=left, bottom=bottom, right=right, top=top,
        width=right - left, height=top - bottom,
    )
