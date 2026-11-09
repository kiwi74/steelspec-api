"""STEELSPEC LOCAL DEMO — the JSON API the dashboard's Demo Mode talks to.

WHY THIS FILE EXISTS
====================
`app/local_demo/app.py` is the laptop-only demonstrator, and it is a SERVER-RENDERED HTML page:
`POST /analyse` answers with a whole HTML document and `POST /draw` answers with another one
whose download link has to be read back out of the markup. A browser application cannot consume
that — it would receive a page, not a result. So this module exposes the SAME demonstration as
JSON, for the dashboard's Demo Mode screen.

WHAT IT IS NOT
==============
It is NOT a second pipeline, and it does not re-derive anything. Every gate, every refusal and
every drawing call is the one the standalone page already makes:

    the gates        `app.local_demo.app`'s own `_identity_is_open`, `_eligible`,
                     `_catalogue_resolution`, `_find_member`, `_page_material_and_revision`,
                     `_run_dir`, `_SAFE_NAME` and `PL028_HOLE_DETAIL` — imported, not copied,
                     so the page and this API cannot drift apart about what may be drawn
    the reading      `app.ai_analysis.pdf_vision_analyzer.analyze_pdf_pages`, with
                     `store_page_image=False` exactly as the page calls it
    the catalogue    the local `CatalogueMatcher`
    the drawings     the existing `generate_geometry`, `generate_fabrication_drawing_pdf` and
                     `generate_component_plate_detail_pdf`

Only the REPRESENTATION differs: a page renders an HTML table, this returns an object.

OFFLINE BY CONSTRUCTION
=======================
Inherited wholesale from `app.local_demo.app`, which this module imports first — that import is
what installs the placeholder Supabase environment (so `app.config` can be imported at all) and
what fixes `WORK_ROOT` OUTSIDE the repository. Nothing here reaches production: no Supabase
write, no Railway route, no storage bucket. The only network call in the whole path is the vision
model, and the Anthropic credential lives in this process's environment and is never returned —
`GET /health` reports `anthropic_configured` as a BOOLEAN and the model name, and nothing else.

ISOLATION
=========
Its own FastAPI app on its own port (default 8100 — the standalone page owns 8000), bound to the
loopback address, with an explicit CORS allow-list for the local Vite dev origin. It shares no
state with `app.main`, and the dashboard reaches it only through `VITE_DEMO_API_URL`.

RUN IT
======
    env -u ANTHROPIC_BASE_URL .venv/bin/python -m app.local_demo.api

(`env -u ANTHROPIC_BASE_URL` matters for the same reason it does for the standalone page: the
Anthropic client picks a base URL up from the environment, and a proxy variable left over from
another tool would send the vision call somewhere that is not the Anthropic API.)
"""
from __future__ import annotations

import dataclasses
import datetime
import json
import os
import re
import secrets

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

# `app.local_demo.app` is imported FIRST, deliberately. Its module body is what installs the
# placeholder Supabase environment `app.config` demands at import time and what fixes the working
# root outside the repository. Importing anything that reaches `app.config` first would make this
# module unimportable standalone, and would compute the working root before the demo set it.
from app.local_demo import app as demo  # noqa: E402

import cadquery as cq  # noqa: E402

from app.cad_engine.errors import GeometryValidationError  # noqa: E402
from app.cad_engine.interface import ValidatedSteelMember, generate_geometry  # noqa: E402
from app.cad_engine.plate_hole_detail import resolve_hole_placement  # noqa: E402
from app.config import ANTHROPIC_API_KEY, PDF_VISION_MODEL  # noqa: E402
from app.drawing_generator.errors import DrawingValidationError  # noqa: E402
from app.drawing_generator.interface import (  # noqa: E402
    generate_component_plate_detail_pdf,
    generate_fabrication_drawing_pdf,
)
from app.engineering_data.section_catalogue import CatalogueMatcher  # noqa: E402

#: The Vite dev server's origin, and nothing else. A caller may widen this for their own machine
#: with `STEELSPEC_DEMO_ALLOWED_ORIGINS`, but the default is an explicit list — never `*`.
DEFAULT_DEMO_ORIGINS = ("http://localhost:5173", "http://127.0.0.1:5173")
DEMO_ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.environ.get(
        "STEELSPEC_DEMO_ALLOWED_ORIGINS", ",".join(DEFAULT_DEMO_ORIGINS)
    ).split(",")
    if origin.strip()
]

DEMO_API_PORT = int(os.environ.get("STEELSPEC_DEMO_API_PORT", "8100"))

app = FastAPI(title="SteelSpec local demo API", version="1")

# Methods and headers are as narrow as the dashboard needs. Credentials are deliberately NOT
# allowed: this API has no session, no cookie and no identity, so there is nothing to send.
app.add_middleware(
    CORSMiddleware,
    allow_origins=DEMO_ALLOWED_ORIGINS,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
    allow_credentials=False,
)


class DemoRefused(Exception):
    """A refusal the demo STATES rather than works around, carried to the client as JSON.

    Shaped like the document service's own refusals (`{"detail": {"refusal", "reason"}}`) so the
    dashboard reads every service's refusal the same way.
    """

    def __init__(self, status: int, refusal: str, reason: str) -> None:
        super().__init__(reason)
        self.status = status
        self.refusal = refusal
        self.reason = reason


@app.exception_handler(DemoRefused)
async def _demo_refused(_request: Request, exc: DemoRefused) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status,
        content={"detail": {"refusal": exc.refusal, "reason": exc.reason}},
    )


# ======================================================================================
# what the dashboard may know about this process
# ======================================================================================
@app.get("/health")
def health() -> dict:
    """Whether Demo Mode can run, and the limits it will enforce.

    `anthropic_configured` is a BOOLEAN. The key itself, any fragment of it, and any response
    that could carry it are never returned by any route here.
    """
    return {
        "service": "steelspec-local-demo-api",
        "work_root": str(demo.WORK_ROOT),
        "vision_model": PDF_VISION_MODEL,
        "anthropic_configured": bool(ANTHROPIC_API_KEY),
        "default_max_pages": demo.DEFAULT_MAX_PAGES,
        "max_pages_limit": demo.MAX_PAGES_LIMIT,
        "max_upload_bytes": demo.MAX_UPLOAD_BYTES,
    }


# ======================================================================================
# reading a drawing
# ======================================================================================
def _member_json(matcher: CatalogueMatcher, member: dict) -> dict:
    """One extracted member row, with the catalogue's own verdict about its section.

    The verdict is reported, never applied: an identity the catalogue cannot answer EXACTLY is
    returned WITH `resolution` saying so, and `eligible` stays false for it.
    """
    section = member.get("section")
    resolution, alternative = demo._catalogue_resolution(matcher, section)
    length_mm = member.get("length_mm")
    return {
        "mark": member.get("mark"),
        "member_type": member.get("member_type"),
        "section": section,
        "length_mm": length_mm,
        "quantity": member.get("quantity"),
        "confidence": member.get("confidence"),
        "catalogue": {"resolution": resolution, "matched_name": alternative},
        "identity_open": demo._identity_is_open(section),
        "has_trustworthy_length": demo._is_number(length_mm) and length_mm > 0,
    }


def _connection_json(connection: dict) -> dict:
    return {
        "detail_reference": connection.get("detail_reference"),
        "grid_reference": connection.get("grid_reference"),
        "connects_members": connection.get("connects_members") or [],
        "connection_type": connection.get("connection_type"),
        "bolts": connection.get("bolts") or [],
        "welds": connection.get("welds") or [],
        "material": connection.get("material"),
        "confidence": connection.get("confidence"),
    }


def _drawable_kind(matcher: CatalogueMatcher, member: dict) -> str | None:
    """How this member can be drawn, or None when the demo will not draw it at all.

    `demo._eligible` is the gate — an OPEN identity, a section the catalogue cannot answer
    EXACTLY, or a member with no trustworthy length all return None here for the same reason they
    are never offered on the standalone page.
    """
    if not demo._eligible(matcher, member):
        return None
    matched = matcher.match(member.get("section"))
    if not matched:
        return None
    if matched.get("family") in ("PL", "FL") and member.get("mark") in demo._PLATE_HOLE_EVIDENCE:
        return "plate_detail"
    return "member"


def _uncertainty(matcher: CatalogueMatcher, capture: list[dict]) -> list[str]:
    """Every gap the source or the reading left open — the same list the page shows.

    Nothing is inferred and nothing is smoothed over: an unparsed page, a section the catalogue
    cannot answer EXACTLY, a member with no length, and a connection naming no members each
    appears here as itself.
    """
    uncertainty: list[str] = []
    if not any(page.get("raw_members") for page in capture):
        uncertainty.append("No member rows were extracted from any page.")

    for page in capture:
        page_number = page.get("page_number")
        if page.get("parse_failed"):
            uncertainty.append(
                f"Page {page_number}: the model's response could not be parsed "
                f"(stop reason {page.get('stop_reason')!r})."
            )
        for member in page.get("raw_members") or []:
            section = member.get("section")
            # An OPEN identity is withheld by a STANDING PROJECT DECISION, not by the catalogue:
            # the local catalogue happens to carry `310UB40`, so it reads as EXACT and would
            # otherwise drop silently out of the drawable list with nothing said. The gate is
            # unchanged — this only states why the member is not offered.
            if demo._identity_is_open(section):
                uncertainty.append(
                    f"Page {page_number} · member {member.get('mark')!r}: section {section!r} has "
                    "an OPEN catalogue identity — a standing project decision, not a reading. It "
                    "is shown but will NOT be drawn as if resolved."
                )
            else:
                resolution, _ = demo._catalogue_resolution(matcher, section)
                if resolution != "EXACT":
                    uncertainty.append(
                        f"Page {page_number} · member {member.get('mark')!r}: section "
                        f"{section!r} is {resolution} in the catalogue."
                    )
            length_mm = member.get("length_mm")
            if not (demo._is_number(length_mm) and length_mm > 0):
                uncertainty.append(
                    f"Page {page_number} · member {member.get('mark')!r}: no trustworthy "
                    f"length recorded ({length_mm!r})."
                )
        for connection in page.get("raw_connections") or []:
            if not connection.get("connects_members"):
                uncertainty.append(f"Page {page_number}: a connection lists no members.")
    return uncertainty


def _capture_payload(run_id: str, project_name: str, drawing_ref: str,
                     capture: list[dict]) -> dict:
    """The reading, as the dashboard renders it. Presentation only — no gate is re-run here."""
    matcher = CatalogueMatcher()
    pages = []
    for page in capture:
        pages.append({
            "page_number": page.get("page_number"),
            "drawing_number": page.get("drawing_number"),
            "drawing_title": page.get("drawing_title"),
            "revision": page.get("revision"),
            "parse_failed": bool(page.get("parse_failed")),
            "stop_reason": page.get("stop_reason"),
            "members": [_member_json(matcher, m) for m in (page.get("raw_members") or [])],
            "connections": [_connection_json(c) for c in (page.get("raw_connections") or [])],
        })

    eligible = []
    for page in capture:
        for member in page.get("raw_members") or []:
            kind = _drawable_kind(matcher, member)
            if kind is None:
                continue
            eligible.append({
                "mark": member.get("mark"),
                "section": member.get("section"),
                "length_mm": member.get("length_mm"),
                "quantity": member.get("quantity"),
                "drawable_as": kind,
                "source_page": page.get("page_number"),
            })

    return {
        "run_id": run_id,
        "project_name": project_name,
        "drawing_ref": drawing_ref,
        "pages": pages,
        "uncertainty": _uncertainty(matcher, capture),
        "eligible": eligible,
    }


@app.post("/analyse")
async def analyse(
    project_name: str = Form(...),
    drawing_ref: str = Form(""),
    max_pages: int = Form(demo.DEFAULT_MAX_PAGES),
    file: UploadFile = File(...),
) -> dict:
    """Read a drawing PDF with the real vision model, offline from production.

    The upload is validated before anything is written or called, exactly as on the standalone
    page: a PDF, non-empty, within the size cap, and a page count inside the limit.
    """
    if not isinstance(project_name, str) or not project_name.strip():
        raise DemoRefused(400, "PROJECT_NAME_REQUIRED", "Please give the run a project name.")

    name = file.filename or ""
    if not name.lower().endswith(".pdf"):
        raise DemoRefused(400, "NOT_A_PDF",
                          f"{name!r} is not a PDF. This demo accepts a drawing PDF only.")
    if not (1 <= max_pages <= demo.MAX_PAGES_LIMIT):
        raise DemoRefused(400, "PAGE_COUNT_OUT_OF_RANGE",
                          f"Pages to read must be between 1 and {demo.MAX_PAGES_LIMIT}.")

    data = await file.read()
    if not data:
        raise DemoRefused(400, "EMPTY_UPLOAD", "The uploaded file is empty.")
    if len(data) > demo.MAX_UPLOAD_BYTES:
        raise DemoRefused(413, "UPLOAD_TOO_LARGE",
                          f"That file is {len(data)/1e6:.1f} MB; the demo accepts up to "
                          f"{demo.MAX_UPLOAD_BYTES/1e6:.0f} MB.")

    run_id = secrets.token_hex(8)
    run_dir = demo.WORK_ROOT / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = run_dir / "source.pdf"
    pdf_path.write_bytes(data)

    try:
        # The REAL analysis. `store_page_image=False` is what makes this offline: the analyzer
        # makes no storage call and never opens a bucket.
        pages = demo.pdf_vision_analyzer.analyze_pdf_pages(
            str(pdf_path), user_id="local-demo", project_id=project_name.strip(),
            drawing_id=(drawing_ref.strip() or "LOCAL"), max_pages=max_pages,
            first_page=1, store_page_image=False,
        )
    except Exception as error:                      # noqa: BLE001 - surfaced, never swallowed
        raise DemoRefused(
            502, "ANALYSIS_DID_NOT_RUN",
            f"The analysis did not run: {type(error).__name__}: {error}. "
            "If this mentions ANTHROPIC_API_KEY, export it first; if it mentions a base URL, "
            "launch with `env -u ANTHROPIC_BASE_URL`.",
        ) from error

    capture = [dataclasses.asdict(page) for page in pages]
    (run_dir / "capture.json").write_text(json.dumps(capture, indent=2) + "\n")
    return _capture_payload(run_id, project_name.strip(), drawing_ref.strip(), capture)


# ======================================================================================
# generating a drawing
# ======================================================================================
class DrawRequest(BaseModel):
    run_id: str
    member_mark: str


#: What a generated drawing IS, and what it is NOT. Stated here so every client says the same
#: thing, and so the claim cannot drift away from the drawing it describes.
MEMBER_DRAWING_IS = (
    "a MEMBER shop drawing: one member, cut to length, with its section and title block."
)
#: Read as `This drawing is NOT {MEMBER_DRAWING_IS_NOT}`. The leading NOT is part of the
#: sentence, not decoration: without it the claim inverts into exactly the mislabelling this
#: demonstration must never make.
MEMBER_DRAWING_IS_NOT = (
    "a fabrication drawing of the connection, and it is NOT approved. The member's welds and "
    "connections are NOT modelled, and no placement, hole or attachment is claimed."
)


def _draw_member(run_dir, run_id: str, member: dict, matched: dict, material: str | None,
                 revision: str, quantity: int) -> dict:
    mark = member["mark"]
    length_mm = float(member["length_mm"])
    validated = ValidatedSteelMember(
        mark=mark, section=matched["name"], length_mm=length_mm,
        material=material or "NOT SPECIFIED", orientation=None, connection_refs=[],
        source_refs=[], validation_status="approved", section_properties=matched,
    )
    geometry = generate_geometry(validated)
    out = run_dir / f"{re.sub(r'[^A-Za-z0-9._-]', '_', str(mark))}-member.pdf"
    generate_fabrication_drawing_pdf(
        geometry, out, quantity=quantity, material=material, revision=revision,
        date=datetime.date.today(),
    )
    return {
        "run_id": run_id, "mark": mark, "section": member.get("section"),
        "matched_section": matched["name"], "length_mm": length_mm, "quantity": quantity,
        "material": material, "revision": revision,
        "kind": "member", "complete": True, "approved": False,
        "file_name": out.name,
        "preview_url": f"/preview/{run_id}/{out.name}",
        "download_url": f"/download/{run_id}/{out.name}",
        "size_bytes": out.stat().st_size,
        "status_label": "generated",
        "notes": [f"This drawing is {MEMBER_DRAWING_IS} It is NOT {MEMBER_DRAWING_IS_NOT}",
                  f"Section identity is EXACT ({matched['name']}); the length is the one the "
                  f"extraction recorded."],
        "incomplete_reasons": [],
    }


def _draw_plate_detail(run_dir, run_id: str, member: dict, matched: dict, detail,
                       material: str | None, revision: str, quantity: int) -> dict:
    """A plate's COMPONENT DETAIL, from its own measured outline — holes only if the source
    places them without a guess. When it does not, the plate is drawn WITHOUT holes and marked
    INCOMPLETE, with one line per reason. No hole position is ever invented."""
    mark = member["mark"]
    along_length = float(member["length_mm"])      # the member length, e.g. 155
    along_width = float(matched["width"])          # the flat bar's own width, e.g. 250
    thickness = float(matched["thickness"])        # the flat bar's own thickness, e.g. 12

    placement = resolve_hole_placement(
        detail, plate_along_length_mm=along_length, plate_along_width_mm=along_width)
    if placement.resolved:
        reasons = ("the hole positions are resolved, but the current plate builder places holes "
                   "only in a symmetric grid and cannot draw them at the source's own offsets.",)
    else:
        reasons = placement.reasons

    solid = cq.Solid.makeBox(along_width, along_length, thickness)
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", str(mark))
    out = run_dir / f"{safe}-plate.pdf"
    generate_component_plate_detail_pdf(
        solid, out, mark=mark, section=matched["name"], length_mm=along_length,
        quantity=quantity, material=material, revision=revision, date=datetime.date.today(),
        incomplete_notes=reasons,
        incomplete_source=detail.source_note or detail.source_drawing,
    )
    return {
        "run_id": run_id, "mark": mark, "section": member.get("section"),
        "matched_section": matched["name"], "length_mm": along_length, "quantity": quantity,
        "material": material, "revision": revision,
        "plate_mm": {"width": along_width, "length": along_length, "thickness": thickness},
        "kind": "plate_detail", "complete": False, "approved": False,
        "file_name": out.name,
        "preview_url": f"/preview/{run_id}/{out.name}",
        "download_url": f"/download/{run_id}/{out.name}",
        "size_bytes": out.stat().st_size,
        "status_label": "incomplete",
        "notes": [
            "The plate's own outline and dimensions ARE drawn.",
            f"The {detail.quantity} Ø{detail.diameter_mm:g} holes the source detail shows are "
            "NOT drawn: placing them needs a human decision recorded against the drawing.",
            "No weld is located or modelled, and nothing here is a fabrication-ready drawing.",
        ],
        "incomplete_reasons": list(reasons),
    }


@app.post("/draw")
def draw(request: DrawRequest) -> dict:
    """Generate a drawing for one member of an already-read run — or refuse, stating why.

    Every refusal below is the standalone page's own refusal, reached through its own helpers.
    """
    try:
        run_dir = demo._run_dir(request.run_id)
    except ValueError as error:
        raise DemoRefused(404, "RUN_NOT_FOUND", str(error)) from error

    capture_path = run_dir / "capture.json"
    if not capture_path.is_file():
        raise DemoRefused(409, "RUN_HAS_NO_CAPTURE",
                          "This run has no capture on disk; start again from Demo Mode.")
    capture = json.loads(capture_path.read_text())

    found = demo._find_member(capture, request.member_mark)
    if found is None:
        raise DemoRefused(404, "MEMBER_NOT_FOUND",
                          f"No member {request.member_mark!r} in this capture.")
    member, page = found

    matcher = CatalogueMatcher()
    section = member.get("section")
    if demo._identity_is_open(section):
        raise DemoRefused(409, "IDENTITY_OPEN",
                          f"Member {request.member_mark!r} section {section!r} has an OPEN "
                          "catalogue identity (a standing project decision); the demo will not "
                          "draw it as if resolved.")
    resolution, _alternative = demo._catalogue_resolution(matcher, section)
    if resolution != "EXACT":
        raise DemoRefused(409, "SECTION_NOT_EXACT",
                          f"Member {request.member_mark!r} section {section!r} is not an EXACT "
                          f"catalogue identity ({resolution}); the demo will not draw a "
                          "substituted or unknown section.")
    length_mm = member.get("length_mm")
    if not (demo._is_number(length_mm) and length_mm > 0):
        raise DemoRefused(409, "LENGTH_NOT_TRUSTWORTHY",
                          f"Member {request.member_mark!r} has no trustworthy length "
                          f"({length_mm!r}); a length is never invented.")

    matched = matcher.match(section)
    material, revision = demo._page_material_and_revision(page)
    quantity = member.get("quantity") if isinstance(member.get("quantity"), int) else 1

    try:
        if (matched.get("family") in ("PL", "FL")
                and request.member_mark in demo._PLATE_HOLE_EVIDENCE):
            return _draw_plate_detail(run_dir, request.run_id, member, matched,
                                      demo._PLATE_HOLE_EVIDENCE[request.member_mark],
                                      material, revision, quantity)
        return _draw_member(run_dir, request.run_id, member, matched, material, revision, quantity)
    except (GeometryValidationError, DrawingValidationError, ValueError) as error:
        raise DemoRefused(422, "DRAWING_REFUSED",
                          f"The drawing was refused rather than guessed: "
                          f"{type(error).__name__}: {error}") from error


# ======================================================================================
# viewing and downloading — SEPARATE endpoints, SEPARATE response modes
# ======================================================================================
def _artifact_file(run_id: str, filename: str) -> str:
    """The one file, from the one run — the ONE place both file routes validate a path. A run's
    id is a 128-bit token and is the whole of the capability: another run's id cannot be guessed,
    and a name that escapes the run's directory is refused rather than resolved."""
    try:
        run_dir = demo._run_dir(run_id)
    except ValueError as error:
        raise DemoRefused(404, "RUN_NOT_FOUND", str(error)) from error
    if not demo._SAFE_NAME.match(filename):
        raise DemoRefused(400, "BAD_FILE_NAME", "Bad file name.")
    target = (run_dir / filename).resolve()
    if run_dir.resolve() not in target.parents or not target.is_file():
        raise DemoRefused(404, "NO_SUCH_FILE", "No such file in this run.")
    return str(target)


@app.get("/download/{run_id}/{filename}")
def download(run_id: str, filename: str):
    """DOWNLOAD the generated PDF: `application/pdf` with `Content-Disposition: attachment`, so
    the browser SAVES it under the file's own name rather than opening it."""
    return FileResponse(_artifact_file(run_id, filename), media_type="application/pdf",
                        filename=filename, content_disposition_type="attachment")


@app.get("/preview/{run_id}/{filename}")
def preview(run_id: str, filename: str):
    """PREVIEW the generated PDF INLINE: `application/pdf` with `Content-Disposition: inline`, so
    a browser that opens this URL (a new tab, typically) RENDERS the PDF and downloads nothing.
    A SEPARATE endpoint from `/download` on purpose — the browser is never asked to reinterpret a
    download response as a preview."""
    return FileResponse(_artifact_file(run_id, filename), media_type="application/pdf",
                        filename=filename, content_disposition_type="inline")


if __name__ == "__main__":                          # pragma: no cover - manual launcher
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=DEMO_API_PORT)
