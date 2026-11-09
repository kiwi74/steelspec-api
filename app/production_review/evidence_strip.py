"""
M1.43 — ONE-PAGE EVIDENCE STRIP (READ-ONLY).

WHAT THIS IS
============
For ONE explicitly selected drawing and page, the persisted direct SOURCE_TEXT
J28 occurrences of the page's AUTHORITATIVE reading, each with its own bounded
crop rendered by the SAME helpers M1.42 uses (`_crop`, `_page_facts`,
`_media_box`, `plan_region_render` / `render_region_to_png`). The source PDF is
downloaded ONCE, its page facts are read ONCE, and one local temporary PDF is
written ONCE for the whole strip.

It reuses M1.42's exact rules:
  * the document is resolved from the drawing's own `document_id`;
  * the stored path must sit under `<authorized owner>/<project>/`;
  * document SHA / occurrence SHA / downloaded SHA must agree, or the affected
    item is refused;
  * a non-zero MediaBox origin or non-right-angle rotation is refused;
  * right-angle `/Rotate` is applied for display and the axes swap is stated;
  * the crop margin is fixed and clipped to the page; the point never moves.

WHAT IT ADDS
============
  * a LIGHTWEIGHT lineage resolution — `select_document_lineage` from M1.40,
    applied to the document/drawing rows and the recorded selection only. It does
    NOT build the full source inventory, read member rows or build 7Y/7X queues.
  * a page-level overview crop;
  * per-occurrence status: RENDERED or REFUSED, with a named refusal. A refused
    crop carries no pixels and is never presented as verified.

WHAT IT NEVER DOES
==================
No write, migration, bucket, AI call, OCR, extraction, interpretation, value or
engineering decision. The recorded mark and raw text run are shown because J28
recorded them; they are never re-read from the image. `engineering_approval` and
`fabrication_ready` are hard False.
"""
from __future__ import annotations

import dataclasses
import os
import tempfile
from collections.abc import Mapping, Sequence
from typing import Any

from app.drawing_reading.source_document import source_document_sha256_of_bytes
from app.production_review.evidence_viewer import (
    ASSOCIATION_UNVERIFIED,
    ASSOCIATION_VERIFIED,
    CROP_MARGIN_PT,
    MAX_CROP_MARGIN_PT,
    MAX_RENDERED_BYTES,
    MIN_CROP_MARGIN_PT,
    PROVENANCE_SOURCE_TEXT,
    EvidenceViewerRefused,
    _crop,
    _default_source_reader,
    _document_wire,
    _drawing_wire,
    _media_box,
    _number,
    _page_facts,
    _page_identity,
    _png_size,
    _project_drawings,
    _renderer,
    _repository,
    _capture_reader,
    _store_is_absent,
    _text,
)
from app.production_review.source_inventory import (
    SELECTION_ONLY,
    SELECTION_SELECTED,
    select_document_lineage,
)

__all__ = [
    "SCHEMA",
    "MAX_STRIP_ITEMS",
    "MAX_STRIP_RENDERED_BYTES",
    "ASSOCIATION_CONFLICTING",
    "STATUS_RENDERED",
    "STATUS_REFUSED",
    "EVIDENCE_STRIP_SCOPE_STATEMENT",
    "EvidenceStripItem",
    "EvidenceStrip",
    "resolve_evidence_strip",
]

SCHEMA = "steelspec-evidence-strip-1"

#: A page with more occurrences than this is not rendered as a strip. The single
#: occurrence viewer remains available; the limit keeps one request's rendering
#: work and response bounded.
MAX_STRIP_ITEMS = 64
#: A total budget for ITEM images (the overview has its own per-image cap). Items
#: are rendered in page order; once the budget is reached the remaining items are
#: REFUSED without being rendered, never silently dropped.
MAX_STRIP_RENDERED_BYTES = 32 * 1024 * 1024

ASSOCIATION_CONFLICTING = "CONFLICTING"
STATUS_RENDERED = "RENDERED"
STATUS_REFUSED = "REFUSED"

EVIDENCE_STRIP_SCOPE_STATEMENT = (
    "Each item is the source drawing's own pixels at the recorded J28 address. The "
    "mark and text run are shown because the occurrence recorded them; nothing is "
    "extracted from the image and no engineering value, decision or approval is "
    "created. A refused item carries no crop."
)


@dataclasses.dataclass(frozen=True)
class EvidenceStripItem:
    occurrence: Mapping[str, Any]
    status: str
    association: Mapping[str, Any]
    crop: Mapping[str, Any] | None
    png: bytes | None
    refusal: Mapping[str, Any] | None

    def to_response(self) -> dict[str, Any]:
        return {
            "evidence": {
                "kind": "SOURCE_TEXT",
                "provenance": PROVENANCE_SOURCE_TEXT,
                "drawing_id": self.occurrence.get("drawing_id"),
                "page_number": self.occurrence.get("page_number"),
                "analysis_run_id": self.occurrence.get("analysis_run_id"),
                "annotation_x": _number(self.occurrence.get("annotation_x")),
                "annotation_y": _number(self.occurrence.get("annotation_y")),
                "extractor_version": self.occurrence.get("extractor_version"),
                "source_pdf_sha256": self.occurrence.get("source_pdf_sha256"),
                "mark_candidate": self.occurrence.get("mark_candidate"),
                "mark_readable": self.occurrence.get("mark_readable"),
                "raw_text_run": (
                    self.occurrence.get("evidence", {}).get("raw_text_run")
                    if isinstance(self.occurrence.get("evidence"), Mapping) else None
                ),
            },
            "association": dict(self.association),
            "status": self.status,
            "crop": None if self.crop is None else dict(self.crop),
            "render": None if self.png is None else {
                "rendered": True,
                "media_type": "image/png",
                "byte_count": len(self.png),
                "base64": _base64(self.png),
            },
            "refusal": None if self.refusal is None else dict(self.refusal),
        }


@dataclasses.dataclass(frozen=True)
class EvidenceStrip:
    project_id: str
    document: Mapping[str, Any]
    drawing: Mapping[str, Any]
    lineage: Mapping[str, Any]
    page: Mapping[str, Any]
    overview: Mapping[str, Any]
    items: tuple[EvidenceStripItem, ...]
    counts: Mapping[str, Any]
    statements: tuple[str, ...]

    def to_response(self) -> dict[str, Any]:
        return {
            "schema": SCHEMA,
            "project_id": self.project_id,
            "document": dict(self.document),
            "drawing": dict(self.drawing),
            "lineage": dict(self.lineage),
            "page": dict(self.page),
            "reading_selection": "AUTHORITATIVE",
            "overview": dict(self.overview),
            "items": [item.to_response() for item in self.items],
            "counts": dict(self.counts),
            "statements": list(self.statements),
            "engineering_approval": False,
            "fabrication_ready": False,
        }


def _base64(png: bytes) -> str:
    import base64

    return base64.b64encode(png).decode("ascii")


@dataclasses.dataclass(frozen=True)
class _PageContext:
    project_id: str
    owner_id: str
    drawing_id: str
    page_number: int
    document: Mapping[str, Any]
    drawing: Mapping[str, Any]
    selection: Any
    occurrences: tuple[Mapping[str, Any], ...]
    payload: bytes
    document_sha: str | None
    downloaded_sha: str
    facts: Mapping[str, Any]
    page_identity: Mapping[str, Any]


def _refusal_wire(refused: EvidenceViewerRefused) -> dict[str, Any]:
    return {"code": refused.code, "statement": refused.statement}


def _resolve_context(
    project_id: str,
    *,
    owner_id: str,
    drawing_id: str,
    page_number: int,
    repository: Any,
    captures: Any,
    source_reader: Any,
) -> _PageContext:
    """Resolve the page ONCE: project → drawing → document → lineage → bytes → page."""
    try:
        drawings = _project_drawings(repository, project_id)
        occurrences = tuple(repository.pdf_annotation_occurrences_for_project(project_id))
    except Exception as error:  # noqa: BLE001
        if _store_is_absent(error):
            raise EvidenceViewerRefused(
                "EVIDENCE_VIEWER_STORE_UNAVAILABLE",
                "a table this strip reads is not present in this deployment.",
            ) from error
        raise
    drawing = next((row for row in drawings if row.get("id") == drawing_id), None)
    if drawing is None:
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_EVIDENCE_NOT_FOUND",
            "the named drawing is not one of this project's drawings.",
        )

    try:
        document = repository.document_for_drawing(drawing_id)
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
            "this drawing names no source document, so its evidence source cannot "
            "be proved and no strip is produced.",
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

    try:
        selected_drawing_id = repository.selected_drawing_id_for_document(document["id"])
    except Exception as error:  # noqa: BLE001
        if _store_is_absent(error):
            raise EvidenceViewerRefused(
                "EVIDENCE_VIEWER_STORE_UNAVAILABLE",
                "the recorded review lineage is not present in this deployment.",
            ) from error
        raise
    selection = select_document_lineage(document, drawings, selected_drawing_id)
    if selection.state == "LINEAGE_AMBIGUOUS":
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_LINEAGE_AMBIGUOUS",
            "the document has more than one drawing and no recorded selection; which "
            "reading is its review lineage is a human decision.",
        )
    if selection.state == "LINEAGE_INCONSISTENT":
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_LINEAGE_NOT_SELECTED",
            "the document records a selected drawing that is not one of its own; no "
            "lineage is proved.",
        )
    if selection.state == "LINEAGE_NO_LINEAGE":
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_DOCUMENT_UNRESOLVED",
            "this source document has no drawing recording a reading of it.",
        )
    if selection.state not in (SELECTION_SELECTED, SELECTION_ONLY):
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_LINEAGE_NOT_SELECTED",
            "this drawing is not the document's recorded review lineage.",
        )
    if selection.drawing.get("id") != drawing_id:
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_LINEAGE_NOT_SELECTED",
            "this drawing is not the document's recorded review lineage.",
        )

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
        payload = source_reader(storage_path)
    except Exception as error:  # noqa: BLE001
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_SOURCE_UNAVAILABLE",
            f"the source document could not be read ({type(error).__name__}).",
        ) from error
    if not payload:
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_SOURCE_UNAVAILABLE",
            "the source document's stored object is empty.",
        )

    document_sha = _text(document.get("content_sha256"))
    downloaded_sha = source_document_sha256_of_bytes(payload)
    if document_sha and downloaded_sha != document_sha:
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_SOURCE_BYTES_MISMATCH",
            "the stored source bytes do not hash to the document's recorded content "
            "SHA-256; no strip is produced.",
        )

    expected_page_count = document.get("page_count")
    if isinstance(expected_page_count, bool) or not isinstance(expected_page_count, int):
        expected_page_count = None
    facts = _page_facts(payload, page_number, expected_page_count)
    page_identity, _payload_page = _page_identity(
        repository, captures, drawing_id, page_number,
    )
    page_identity = {
        **page_identity,
        "width_pt": facts["width_pt"],
        "height_pt": facts["height_pt"],
        "rotation": facts["rotation"],
        "page_count": facts["page_count"],
    }
    return _PageContext(
        project_id=project_id,
        owner_id=owner_id,
        drawing_id=drawing_id,
        page_number=page_number,
        document=document,
        drawing=drawing,
        selection=selection,
        occurrences=occurrences,
        payload=payload,
        document_sha=document_sha,
        downloaded_sha=downloaded_sha,
        facts=facts,
        page_identity=page_identity,
    )


def _annotation_reader():
    from app.engineering_data import pdf_annotation_evidence

    return pdf_annotation_evidence


def _authoritative_page_occurrences(
    context: _PageContext, annotations: Any,
) -> tuple[Mapping[str, Any], ...]:
    """The page's AUTHORITATIVE J28 reading, at this exact drawing and page."""
    try:
        standing = annotations.authoritative_occurrences(context.occurrences)
    except Exception as error:  # noqa: BLE001
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_EVIDENCE_NOT_FOUND",
            f"the recorded occurrences could not be selected ({type(error).__name__}).",
        ) from error
    rows = [
        row for row in standing
        if row.get("drawing_id") == context.drawing_id
        and row.get("page_number") == context.page_number
    ]
    rows.sort(key=lambda row: (
        _number(row.get("annotation_y")) or 0.0,
        _number(row.get("annotation_x")) or 0.0,
        str(row.get("analysis_run_id") or ""),
    ))
    return tuple(rows)


def _association(
    context: _PageContext, occurrence: Mapping[str, Any],
) -> tuple[Mapping[str, Any], EvidenceViewerRefused | None]:
    occurrence_sha = _text(occurrence.get("source_pdf_sha256"))
    if occurrence_sha and context.document_sha \
            and occurrence_sha != context.document_sha:
        refusal = EvidenceViewerRefused(
            "EVIDENCE_VIEWER_SOURCE_BYTES_MISMATCH",
            "the occurrence's recorded source bytes are not the document's recorded "
            "bytes; no crop is rendered for this item.",
        )
        return {
            "state": ASSOCIATION_CONFLICTING,
            "occurrence_source_pdf_sha256": occurrence_sha,
            "document_content_sha256": context.document_sha,
            "downloaded_sha256": context.downloaded_sha,
        }, refusal
    if occurrence_sha and occurrence_sha != context.downloaded_sha:
        refusal = EvidenceViewerRefused(
            "EVIDENCE_VIEWER_SOURCE_BYTES_MISMATCH",
            "the stored source bytes do not hash to the occurrence's recorded source "
            "SHA-256; no crop is rendered for this item.",
        )
        return {
            "state": ASSOCIATION_CONFLICTING,
            "occurrence_source_pdf_sha256": occurrence_sha,
            "document_content_sha256": context.document_sha,
            "downloaded_sha256": context.downloaded_sha,
        }, refusal
    state = (
        ASSOCIATION_VERIFIED
        if occurrence_sha and context.document_sha
        else ASSOCIATION_UNVERIFIED
    )
    return {
        "state": state,
        "occurrence_source_pdf_sha256": occurrence_sha,
        "document_content_sha256": context.document_sha,
        "downloaded_sha256": context.downloaded_sha,
    }, None


def _render_region(
    context: _PageContext, region: Sequence[float], path: str,
) -> dict[str, Any]:
    try:
        plan = _renderer().plan_region_render(
            _media_box(context.facts), tuple(region),
            page_number=context.page_number,
        )
    except Exception as error:  # noqa: BLE001
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_RENDER_FAILED",
            f"the source region could not be sized ({type(error).__name__}).",
        ) from error
    swapped = context.facts["rotation"] in (90, 270)
    planned_width = plan.height_px if swapped else plan.width_px
    planned_height = plan.width_px if swapped else plan.height_px
    try:
        png = _renderer().render_region_to_png(
            path, context.page_number, tuple(region)
        )
    except Exception as error:  # noqa: BLE001
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_RENDER_FAILED",
            f"the source region could not be rendered ({type(error).__name__}).",
        ) from error
    if len(png) > MAX_RENDERED_BYTES:
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_RENDER_TOO_LARGE",
            f"the rendered image is {len(png)} bytes, above the {MAX_RENDERED_BYTES} "
            "byte limit.",
        )
    width_px, height_px = _png_size(png)
    rect = [
        region[0] * context.facts["width_pt"],
        region[1] * context.facts["height_pt"],
        region[2] * context.facts["width_pt"],
        region[3] * context.facts["height_pt"],
    ]
    return {
        "png": png,
        "crop": {
            "margin_pt": None,
            "rect_pt": rect,
            "region_normalised": list(region),
            "dpi": plan.dpi,
            "planned_width_px": planned_width,
            "planned_height_px": planned_height,
            "width_px": width_px,
            "height_px": height_px,
            "page_rotation": context.facts["rotation"],
            "display_axes_swapped": swapped,
            "coordinate_convention": (
                "PDF points from page LEFT/TOP in the page's OWN unrotated MediaBox; "
                "normalised by MediaBox width/height. /Rotate is applied only for "
                "display by the existing renderer."
            ),
        },
    }


def _item_for_occurrence(
    context: _PageContext, occurrence: Mapping[str, Any], *,
    path: str, margin_pt: float,
) -> EvidenceStripItem:
    association, refusal = _association(context, occurrence)
    if refusal is not None:
        return EvidenceStripItem(
            occurrence=occurrence, status=STATUS_REFUSED,
            association=association, crop=None, png=None,
            refusal=_refusal_wire(refusal),
        )
    x = _number(occurrence.get("annotation_x"))
    y = _number(occurrence.get("annotation_y"))
    if x is None or y is None:
        return EvidenceStripItem(
            occurrence=occurrence, status=STATUS_REFUSED, association=association,
            crop=None, png=None,
            refusal={
                "code": "EVIDENCE_VIEWER_EVIDENCE_NOT_FOUND",
                "statement": "the occurrence records no numeric coordinate.",
            },
        )
    try:
        rect, region = _crop(
            context.facts["width_pt"], context.facts["height_pt"], x, y, margin_pt,
        )
        rendered = _render_region(context, region, path)
    except EvidenceViewerRefused as refused:
        return EvidenceStripItem(
            occurrence=occurrence, status=STATUS_REFUSED, association=association,
            crop=None, png=None, refusal=_refusal_wire(refused),
        )
    crop = {
        **rendered["crop"],
        "margin_pt": float(margin_pt),
        "rect_pt": [rect[0], rect[1], rect[2], rect[3]],
        "region_normalised": [region[0], region[1], region[2], region[3]],
    }
    return EvidenceStripItem(
        occurrence=occurrence, status=STATUS_RENDERED, association=association,
        crop=crop, png=rendered["png"], refusal=None,
    )


def resolve_evidence_strip(
    project_id: str,
    *,
    owner_id: str,
    drawing_id: str,
    page_number: int,
    margin_pt: float = CROP_MARGIN_PT,
    repository: Any | None = None,
    capture_reader: Any | None = None,
    annotation_reader: Any | None = None,
    source_reader: Any | None = None,
) -> EvidenceStrip:
    """One page's authoritative source occurrences, each independently rendered."""
    if not isinstance(page_number, int) or isinstance(page_number, bool) or page_number < 1:
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_INPUT_REFUSED",
            "page_number must be a positive integer.",
        )
    if not isinstance(drawing_id, str) or not drawing_id.strip():
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_INPUT_REFUSED",
            "drawing_id must be a non-empty string.",
        )
    if not isinstance(margin_pt, (int, float)) or isinstance(margin_pt, bool):
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_INPUT_REFUSED",
            "margin_pt must be a number.",
        )
    margin_pt = float(margin_pt)
    if not (MIN_CROP_MARGIN_PT <= margin_pt <= MAX_CROP_MARGIN_PT):
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_INPUT_REFUSED",
            f"margin_pt must be between {MIN_CROP_MARGIN_PT} and "
            f"{MAX_CROP_MARGIN_PT} points.",
        )

    repo = repository if repository is not None else _repository()
    captures = capture_reader if capture_reader is not None else _capture_reader()
    annotations = (
        annotation_reader if annotation_reader is not None else _annotation_reader()
    )
    reader = source_reader if source_reader is not None else _default_source_reader

    context = _resolve_context(
        project_id, owner_id=owner_id, drawing_id=drawing_id,
        page_number=page_number, repository=repo, captures=captures,
        source_reader=reader,
    )
    occurrences = _authoritative_page_occurrences(context, annotations)
    if len(occurrences) > MAX_STRIP_ITEMS:
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_STRIP_LIMIT",
            f"page {page_number} carries {len(occurrences)} authoritative occurrences, "
            f"above the {MAX_STRIP_ITEMS}-item strip limit; no strip is rendered. The "
            "single-occurrence viewer remains available.",
        )

    fd, path = tempfile.mkstemp(prefix="steelspec-strip-", suffix=".pdf")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(context.payload)
        overview = _render_region(context, (0.0, 0.0, 1.0, 1.0), path)
        overview_wire = {
            "rendered": True,
            "media_type": "image/png",
            "byte_count": len(overview["png"]),
            "base64": _base64(overview["png"]),
            "crop": overview["crop"],
            "refusal": None,
        }
    except EvidenceViewerRefused as refused:
        overview_wire = {
            "rendered": False,
            "media_type": None,
            "byte_count": 0,
            "base64": None,
            "crop": None,
            "refusal": _refusal_wire(refused),
        }
    try:
        items_list: list[EvidenceStripItem] = []
        rendered_item_bytes = 0
        for occurrence in occurrences:
            if rendered_item_bytes >= MAX_STRIP_RENDERED_BYTES:
                items_list.append(EvidenceStripItem(
                    occurrence=occurrence, status=STATUS_REFUSED,
                    association=_association(context, occurrence)[0],
                    crop=None, png=None,
                    refusal={
                        "code": "EVIDENCE_VIEWER_RENDER_TOO_LARGE",
                        "statement": (
                            "the strip's item-image budget was reached before this item "
                            "was rendered; no crop is presented for it."
                        ),
                    },
                ))
                continue
            item = _item_for_occurrence(
                context, occurrence, path=path, margin_pt=margin_pt,
            )
            items_list.append(item)
            if item.png is not None:
                rendered_item_bytes += len(item.png)
        items = tuple(items_list)
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass

    refused = [item for item in items if item.status == STATUS_REFUSED]
    refusal_counts: dict[str, int] = {}
    for item in refused:
        code = (item.refusal or {}).get("code") or "UNKNOWN"
        refusal_counts[code] = refusal_counts.get(code, 0) + 1

    selection = context.selection
    return EvidenceStrip(
        project_id=project_id,
        document=_document_wire(context.document),
        drawing=_drawing_wire(context.drawing),
        lineage={
            "state": selection.state,
            "document_id": context.document.get("id"),
            "drawing_id": context.drawing_id,
            "selected_drawing_id": (
                selection.drawing.get("id")
                if selection.state == SELECTION_SELECTED else None
            ),
            "owned_drawing_ids": list(selection.owned_drawing_ids),
            "ambiguous_drawing_ids": list(selection.ambiguous_drawing_ids),
        },
        page=context.page_identity,
        overview=overview_wire,
        items=items,
        counts={
            "occurrences": len(items),
            "rendered": len(items) - len(refused),
            "refused": len(refused),
            # Association counts are about the ADDRESS, not the crop.
            "association_verified": sum(
                1 for item in items
                if item.association.get("state") == ASSOCIATION_VERIFIED
            ),
            "association_unverified": sum(
                1 for item in items
                if item.association.get("state") == ASSOCIATION_UNVERIFIED
            ),
            "association_conflicting": sum(
                1 for item in items
                if item.association.get("state") == ASSOCIATION_CONFLICTING
            ),
            # The strictest count: a crop exists AND its source address is verified.
            "rendered_and_verified": sum(
                1 for item in items
                if item.status == STATUS_RENDERED
                and item.association.get("state") == ASSOCIATION_VERIFIED
            ),
            "refused_by_code": refusal_counts,
        },
        statements=(
            EVIDENCE_STRIP_SCOPE_STATEMENT,
            "Only the page's AUTHORITATIVE J28 reading is listed. Superseded attempts "
            "remain recorded and are available through the single-occurrence viewer.",
            "A refused item carries no pixels and is never presented as verified.",
        ),
    )
