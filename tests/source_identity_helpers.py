"""TEST-ONLY source-identity scaffolding.

Wraps an existing in-process project store with the `project_documents` rows and
drawing→document links that the Stage 51K3 source-byte contract requires. The documents
are built from REAL local source PDFs; their hashes and page counts are computed from the
files, never stated by the test as a constant.

Nothing here touches a live database, Storage, a model or a credential. A store produced
by this module is explicitly an isolated test store; it is not a production record.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from pypdf import PdfReader

from tests.source_paths import sarsfield_candidates, sarsfield_source_dir

#: The verified local source directory used by this workspace.  Resolution is
#: centralised in ``tests/source_paths.py`` (environment, sarsfield-source,
#: Documents/Blair docs).  Tests that need the documents skip (never pass) when
#: a file is absent.
SOURCE_DIR = sarsfield_source_dir() or sarsfield_candidates()[0]

#: (document id, drawing id, file name). The drawing ids match the in-process Sarsfield
#: fixture's one-drawing-per-document ordering.
SARSFIELD_SOURCES = (
    ("document-1", "drawing-1", "ASSY.pdf"),
    ("document-2", "drawing-2", "FABS.pdf"),
    ("document-3", "drawing-3", "GA.pdf"),
    ("document-4", "drawing-4", "38958_60 Sarsfield Structural drawings.pdf"),
    ("document-5", "drawing-5", "PFC Connection Detail 30:5:18.pdf"),
)


def available(base_dir: Path = SOURCE_DIR) -> bool:
    return all((base_dir / name).is_file() for _, _, name in SARSFIELD_SOURCES)


#: Synthetic source objects, keyed by the pseudo storage path the store records. This is
#: TEST-ONLY: a synthetic store's bytes do not exist on disk and are never presented as a
#: real document.
SYNTHETIC_SOURCES: dict[str, bytes] = {}


def synthetic_pdf(page_count: int, label: str = "synthetic source") -> bytes:
    import io

    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    sheet = canvas.Canvas(buffer, invariant=1)
    for index in range(page_count):
        sheet.drawString(72, 720, f"{label} page {index + 1}")
        sheet.showPage()
    sheet.save()
    return buffer.getvalue()


def register_synthetic_source(storage_path: str, payload: bytes) -> None:
    SYNTHETIC_SOURCES[storage_path] = payload


def read_registered_source(storage_path: str) -> bytes:
    """Read a recorded source: a real local file, or a registered synthetic object."""
    path = Path(storage_path)
    if path.is_file():
        return path.read_bytes()
    if storage_path in SYNTHETIC_SOURCES:
        return SYNTHETIC_SOURCES[storage_path]
    raise OSError(f"no test source object is registered at {storage_path!r}")


def pinned_source_reader(storage_path: str) -> bytes:
    """Read the recorded source object. The test store records local absolute paths."""
    return Path(storage_path).read_bytes()


def _document_row(document_id: str, drawing_id: str, path: Path,
                  project_id: str) -> dict:
    payload = path.read_bytes()
    return {
        "id": document_id,
        "project_id": project_id,
        "storage_path": str(path),
        "file_name": path.name,
        "source_format": "PDF",
        "byte_size": len(payload),
        "page_count": len(PdfReader(str(path)).pages),
        "content_sha256": hashlib.sha256(payload).hexdigest(),
        # A revision label is NOT invented: the local files are not a verified
        # revision source, so the document row states none.
        "revision_label": None,
        "role": "UNKNOWN",
    }


class IdentifiedProjectStore:
    """An existing test store plus document identity, without changing its other reads."""

    def __init__(self, inner, *, project_id: str, documents, drawing_documents):
        self._inner = inner
        self._project_id = project_id
        self._documents = [dict(row) for row in documents]
        self._drawing_documents = dict(drawing_documents)

    def project_documents_for_project(self, project_id: str):
        if project_id != self._project_id:
            return []
        return [dict(row) for row in self._documents]

    def drawings_for_drawing_set(self, drawing_set_id: str):
        rows = []
        for row in self._inner.drawings_for_drawing_set(drawing_set_id):
            row = dict(row)
            document_id = self._drawing_documents.get(row.get("id"))
            if document_id is not None:
                row["document_id"] = document_id
            rows.append(row)
        return rows

    def __getattr__(self, name):
        return getattr(self._inner, name)


def identified_sarsfield_store(inner, *, project_id: str, base_dir: Path = SOURCE_DIR):
    """Wrap the real-capture Sarsfield store with documents built from the local PDFs."""
    documents = []
    drawing_documents = {}
    for document_id, drawing_id, name in SARSFIELD_SOURCES:
        documents.append(_document_row(
            document_id, drawing_id, base_dir / name, project_id))
        drawing_documents[drawing_id] = document_id
    return IdentifiedProjectStore(
        inner, project_id=project_id,
        documents=documents, drawing_documents=drawing_documents,
    )


def identified_single_document_store(inner, *, project_id: str, drawing_id: str,
                                     payload: bytes, page_count: int,
                                     document_id: str = "document-synthetic",
                                     storage_path: str = "synthetic/source.pdf"):
    """Wrap a synthetic store with ONE document whose stated identity is the given bytes."""
    document = {
        "id": document_id,
        "project_id": project_id,
        "storage_path": storage_path,
        "file_name": Path(storage_path).name,
        "source_format": "PDF",
        "byte_size": len(payload),
        "page_count": page_count,
        "content_sha256": hashlib.sha256(payload).hexdigest(),
        "revision_label": None,
        "role": "UNKNOWN",
    }
    return IdentifiedProjectStore(
        inner, project_id=project_id,
        documents=[document], drawing_documents={drawing_id: document_id},
    )
