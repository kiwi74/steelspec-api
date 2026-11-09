"""STEELSPEC LOCAL DEMO — an offline, laptop-only upload-to-drawing page.

WHAT THIS IS
============
A small, self-contained web page you run on your own machine to demonstrate SteelSpec end to
end on a REAL drawing PDF:

    upload a PDF  ->  the REAL vision pipeline reads it (no Supabase)
                  ->  you see exactly what it found, and what it could not
                  ->  generate a member fabrication drawing for a member that resolves
                  ->  download the PDF

It is NOT the product dashboard (that is a separate app), and it is NOT a new pipeline: every
step calls the SAME functions the production service calls —
`app.ai_analysis.pdf_vision_analyzer.analyze_pdf_pages`, the local `CatalogueMatcher`, the
existing `generate_geometry`, and the existing `generate_fabrication_drawing_pdf`.

OFFLINE BY CONSTRUCTION
=======================
No Supabase, no production, no database, no network storage. The analysis runs with
`store_page_image=False`, so the analyzer makes NO storage call and never opens a bucket; the
rendered pages are read locally (poppler) and sent to the vision model only. Everything the
demo writes goes to a working directory OUTSIDE the repository (default `~/steelspec-local-demo`,
override with `STEELSPEC_DEMO_DIR`).

WHAT IT HONESTLY DOES NOT DO — and never pretends to
====================================================
  * It does NOT decide engineering facts. It shows the raw extraction and flags what is missing
    or unresolved; it does not infer placements, attachments, weld locations or section
    identities.
  * It does NOT claim the uploaded PDF was "fully understood" because analysis returned. Pages
    that failed to parse, members with no length, and sections the catalogue cannot answer
    EXACTLY are shown as uncertainty, not smoothed over.
  * The drawing it generates is a MEMBER shop drawing (a cut member), NOT a fabrication drawing
    of a connection, and NOT approved. Welds and connections are not modelled.

RUN IT (see the module's `__main__` and the repo README for the exact command):
    env -u ANTHROPIC_BASE_URL .venv/bin/python -m app.local_demo.app
"""
from __future__ import annotations

import dataclasses
import datetime
import html
import json
import os
import re
import secrets
import sys
from pathlib import Path

# app.config reads its environment at IMPORT time, and supabase-py checks the key SHAPE when its
# client is built. The demo never uses Supabase (the analyzer runs with store_page_image=False);
# placeholders only satisfy those imports, exactly as scripts/capture_real_pdf_extraction.py does.
os.environ.setdefault("SUPABASE_URL", "https://local-demo.invalid")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY",
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
    "eyJyb2xlIjoic2VydmljZV9yb2xlIiwiaXNzIjoic3VwYWJhc2UifQ.fake-local-demo-signature",
)

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from fastapi import FastAPI, File, Form, UploadFile  # noqa: E402
from fastapi.responses import FileResponse, HTMLResponse  # noqa: E402

import cadquery as cq  # noqa: E402

from app.ai_analysis import pdf_vision_analyzer  # noqa: E402
from app.cad_engine.errors import GeometryValidationError  # noqa: E402
from app.cad_engine.interface import ValidatedSteelMember, generate_geometry  # noqa: E402
from app.cad_engine.connections import build_plate_with_hole_centres  # noqa: E402
from app.cad_engine.plate_hole_detail import PlateHoleDetail, resolve_hole_placement  # noqa: E402
from app.drawing_generator.errors import DrawingValidationError  # noqa: E402
from app.drawing_generator.interface import (  # noqa: E402
    generate_component_plate_detail_pdf,
    generate_fabrication_drawing_pdf,
)
from app.engineering_data.section_catalogue import CatalogueMatcher  # noqa: E402

#: Where the demo keeps each run's files. OUTSIDE the repository, always.
WORK_ROOT = Path(os.environ.get("STEELSPEC_DEMO_DIR", str(Path.home() / "steelspec-local-demo")))
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
DEFAULT_MAX_PAGES = 3
MAX_PAGES_LIMIT = 8

_RUN_ID = re.compile(r"^[0-9a-f]{16}$")
_SAFE_NAME = re.compile(r"^[A-Za-z0-9._-]{1,120}$")

#: Section tokens whose catalogue identity is NOT authorised — a standing project decision, not a
#: demo choice. The LOCAL catalogue happens to carry a row for `310UB40`, but the live catalogue
#: does not (it resolves only by substitution to `310UB40.4`, which is refused as identity), so
#: the identity stays OPEN until a human decides it. The demo must not draw it as if resolved.
UNRESOLVED_IDENTITY_TOKENS = ("310UB40",)

#: The PL028 plate's hole call-out, READ FROM THE DRAWING (Selby Square C1136 sheet 001) — not
#: from any test fixture (the repo's only modelled plate-hole pattern near PL028 is test data,
#: `4 x O22`, which the source does not support). The sheet's detail prints `2 x 18`; the chains
#: locate them along the 250 mm flat width (`55 | 140 | 55`) and the 155 mm length (`30 | 125`).
#: Two questions the sheet leaves OPEN are RECORDED, never answered: WHICH END the chains are
#: measured from (`datum_origin` unstated), and the two dimensions the detail prints for one
#: offset (`30` and `35`). Either alone makes the holes unplaceable without a guess.
PL028_HOLE_DETAIL = PlateHoleDetail(
    quantity=2, diameter_mm=18.0,
    chain_along_length_mm=(30.0, 125.0),      # along the 155 mm length
    chain_along_width_mm=(55.0, 140.0, 55.0),  # along the 250 mm flat width
    source_drawing="Selby Square C1136",
    source_page=1,
    source_note="Selby Square C1136 sheet 001, PL028 plate detail",
    datum_origin=None,
    competing_dimensions_mm=(30.0, 35.0),
)
_PLATE_HOLE_EVIDENCE = {"PL028": PL028_HOLE_DETAIL}

app = FastAPI(title="SteelSpec local demo")


# ======================================================================================
# helpers
# ======================================================================================
def _norm(text: object) -> str:
    return re.sub(r"\s+", "", str(text or "").strip().upper())


def _esc(value: object) -> str:
    return html.escape("" if value is None else str(value))


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _run_dir(run_id: str) -> Path:
    if not isinstance(run_id, str) or not _RUN_ID.match(run_id):
        raise ValueError("unknown run id")
    directory = WORK_ROOT / run_id
    if not directory.is_dir() or WORK_ROOT.resolve() not in directory.resolve().parents:
        raise ValueError("unknown run")
    return directory


def _catalogue_resolution(matcher: CatalogueMatcher, token: object) -> tuple[str, str | None]:
    """(EXACT|FALLBACK|NONE, the catalogue name when it is not the token) for one section token."""
    if not isinstance(token, str) or not token.strip():
        return "NONE", None
    row = matcher.match(token)
    if not row:
        return "NONE", None
    if _norm(row.get("name")) == _norm(token):
        return "EXACT", None
    return "FALLBACK", row.get("name")


def _page_material_and_revision(page: dict) -> tuple[str | None, str]:
    materials = {c.get("material") for c in (page.get("raw_connections") or []) if c.get("material")}
    material = sorted(materials)[0] if len(materials) == 1 else None
    revision = page.get("revision") if isinstance(page.get("revision"), str) else "A"
    return material, revision


def _member_rows(capture: list[dict]) -> list[dict]:
    """Every member row from the capture, each tagged with its source page."""
    rows = []
    for page in capture:
        for member in page.get("raw_members") or []:
            rows.append({**member, "_page": page.get("page_number")})
    return rows


def _find_member(capture: list[dict], mark: str) -> tuple[dict, dict] | None:
    for page in capture:
        for member in page.get("raw_members") or []:
            if member.get("mark") == mark:
                return member, page
    return None


def _identity_is_open(token: object) -> bool:
    return _norm(token) in {_norm(t) for t in UNRESOLVED_IDENTITY_TOKENS}


def _eligible(matcher: CatalogueMatcher, member: dict) -> bool:
    if _identity_is_open(member.get("section")):
        return False                       # identity not authorised — never offered as resolved
    resolution, _ = _catalogue_resolution(matcher, member.get("section"))
    return resolution == "EXACT" and _is_number(member.get("length_mm")) and member["length_mm"] > 0


# ======================================================================================
# HTML
# ======================================================================================
_CSS = """
:root{--bg:#f5f6f4;--surface:#fff;--fg:#14181c;--muted:#5b646c;--rule:#d5d9d4;
--ok:#1c6342;--ok-bg:#e2efe7;--warn:#8a5200;--warn-bg:#f6ecdb;--err:#8f2d2d;--err-bg:#f6e2e2;
--accent:#27567f}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);
font:15px/1.55 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
.wrap{max-width:980px;margin:0 auto;padding:28px 20px 60px}
h1{font-size:22px;margin:0 0 4px}h2{font-size:16px;margin:26px 0 8px}
.sub{color:var(--muted);margin:0 0 18px}
.card{background:var(--surface);border:1px solid var(--rule);border-radius:6px;padding:16px;margin:12px 0}
label{display:block;font-size:13px;color:var(--muted);margin:10px 0 3px}
input[type=text],input[type=number],input[type=file],select{width:100%;padding:8px;border:1px solid var(--rule);
border-radius:4px;font:inherit;background:var(--surface);color:var(--fg)}
button{margin-top:14px;padding:9px 16px;border:0;border-radius:4px;background:var(--accent);color:#fff;
font:inherit;font-weight:600;cursor:pointer}
button.ghost{background:transparent;color:var(--accent);border:1px solid var(--accent)}
table{border-collapse:collapse;width:100%;font-size:13px;margin-top:6px}
th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--rule);vertical-align:top}
th{color:var(--muted);font-weight:600;font-size:12px;text-transform:uppercase;letter-spacing:.04em}
.pill{display:inline-block;padding:1px 7px;border-radius:10px;font-size:11px;font-weight:600}
.ok{background:var(--ok-bg);color:var(--ok)}.warn{background:var(--warn-bg);color:var(--warn)}
.err{background:var(--err-bg);color:var(--err)}.muted{color:var(--muted)}
.note{background:var(--warn-bg);border-left:4px solid var(--warn);padding:10px 14px;border-radius:4px;margin:12px 0}
.bad{background:var(--err-bg);border-left:4px solid var(--err);padding:10px 14px;border-radius:4px}
code{background:#eceee9;padding:1px 5px;border-radius:3px;font-size:12px}
a{color:var(--accent)}
"""


def _page(title: str, body: str) -> HTMLResponse:
    return HTMLResponse(
        "<!doctype html><html lang=en><head><meta charset=utf-8>"
        "<meta name=viewport content='width=device-width,initial-scale=1'>"
        f"<title>{_esc(title)}</title><style>{_CSS}</style></head>"
        f"<body><div class=wrap><h1>SteelSpec local demo</h1>"
        f"<p class=sub>offline · no Supabase · laptop only</p>{body}</div></body></html>"
    )


def _error(message: str, status: int = 200) -> HTMLResponse:
    body = (f"<div class=bad><b>Could not continue.</b><br>{_esc(message)}</div>"
            "<p style='margin-top:16px'><a href='/'>&larr; Start again</a></p>")
    return _page("SteelSpec demo — problem", body)


def _home(*, message: str | None = None) -> HTMLResponse:
    banner = f"<div class=note>{_esc(message)}</div>" if message else ""
    body = f"""
    <h2>1 · Upload a drawing PDF</h2>
    {banner}
    <form class=card method=post action=/analyse enctype=multipart/form-data>
      <label>Project name (a label for this run)</label>
      <input type=text name=project_name required placeholder="e.g. Selby Square">
      <label>Drawing reference (optional)</label>
      <input type=text name=drawing_ref placeholder="e.g. C1136">
      <label>Pages to read (1–{MAX_PAGES_LIMIT}; the vision model is called once per page)</label>
      <input type=number name=max_pages value={DEFAULT_MAX_PAGES} min=1 max={MAX_PAGES_LIMIT}>
      <label>Drawing PDF</label>
      <input type=file name=file accept="application/pdf,.pdf" required>
      <button type=submit>Analyse</button>
    </form>
    <div class=note>This reads a real PDF with the real vision model. It writes nothing to
    production: the upload and every generated file stay in
    <code>{_esc(WORK_ROOT)}</code> on this machine.</div>
    """
    return _page("SteelSpec local demo", body)


# ======================================================================================
# routes
# ======================================================================================
@app.get("/", response_class=HTMLResponse)
def home() -> HTMLResponse:
    return _home()


@app.post("/analyse", response_class=HTMLResponse)
def analyse(project_name: str = Form(...), drawing_ref: str = Form(""),
            max_pages: int = Form(DEFAULT_MAX_PAGES),
            file: UploadFile = File(...)) -> HTMLResponse:
    # --- validate the upload before doing anything ---
    if not isinstance(project_name, str) or not project_name.strip():
        return _error("Please give the run a project name.")
    name = file.filename or ""
    if not name.lower().endswith(".pdf"):
        return _error(f"{name!r} is not a PDF. This demo accepts a drawing PDF only.")
    if not (1 <= max_pages <= MAX_PAGES_LIMIT):
        return _error(f"Pages to read must be between 1 and {MAX_PAGES_LIMIT}.")
    data = file.file.read()
    if not data:
        return _error("The uploaded file is empty.")
    if len(data) > MAX_UPLOAD_BYTES:
        return _error(f"That file is {len(data)/1e6:.1f} MB; the demo accepts up to "
                      f"{MAX_UPLOAD_BYTES/1e6:.0f} MB.")

    # --- keep the original, in a run directory OUTSIDE the repo ---
    run_id = secrets.token_hex(8)
    run_dir = WORK_ROOT / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = run_dir / "source.pdf"
    pdf_path.write_bytes(data)

    # --- the REAL analysis. store_page_image=False => no Supabase, no storage call. ---
    try:
        pages = pdf_vision_analyzer.analyze_pdf_pages(
            str(pdf_path), user_id="local-demo", project_id=project_name.strip(),
            drawing_id=(drawing_ref.strip() or "LOCAL"), max_pages=max_pages,
            first_page=1, store_page_image=False,
        )
    except Exception as error:                      # noqa: BLE001 - surfaced, never swallowed
        return _error(
            f"The analysis did not run: {type(error).__name__}: {error}. "
            "If this mentions ANTHROPIC_API_KEY, export it first; if it mentions a base URL, "
            "launch with `env -u ANTHROPIC_BASE_URL`."
        )

    capture = [dataclasses.asdict(page) for page in pages]
    (run_dir / "capture.json").write_text(json.dumps(capture, indent=2) + "\n")
    return _results(run_id, project_name.strip(), drawing_ref.strip(), capture)


def _pdf_actions(run_id: str, filename: str, size_bytes: int) -> str:
    """The TWO separate actions for a generated PDF: VIEW (inline, in a new tab) and DOWNLOAD
    (attachment). Different endpoints on purpose — see the `/preview` route."""
    return (
        f"<p><a href='/preview/{run_id}/{filename}' target='_blank' rel='noopener'>View PDF</a>"
        f" &nbsp;|&nbsp; <a href='/download/{run_id}/{filename}'>Download PDF</a>"
        f" <span class=muted>({size_bytes:,} bytes)</span></p>"
    )


def _draw_plate_detail(run_dir: Path, run_id: str, member: dict, matched: dict, detail,
                       material: str | None, revision: str, quantity: int) -> HTMLResponse:
    """A plate's COMPONENT DETAIL, from its own measured outline — holes only if the source places
    them without a guess. When it does not, the plate is drawn WITHOUT holes and marked INCOMPLETE,
    with one line per reason. No hole position is ever invented."""
    along_length = float(member["length_mm"])      # the member length, e.g. 155
    along_width = float(matched["width"])          # the flat bar's own width, e.g. 250
    thickness = float(matched["thickness"])        # the flat bar's own thickness, e.g. 12

    placement = resolve_hole_placement(
        detail, plate_along_length_mm=along_length, plate_along_width_mm=along_width)
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", str(member["mark"]))
    out = run_dir / f"{safe}-plate.pdf"

    if placement.resolved:
        # THE DECISION IS RESOLVED: the plate is drawn WITH the holes it places. The centres come
        # from `resolve_hole_placement` — the reviewer's stated datum applied to the source's own
        # chains — so this module chooses no coordinate. The builder's own frame is
        # [0, width] x [0, height]; the resolver's centres are (along-length, along-width), so the
        # two are mapped explicitly rather than assumed to coincide.
        solid = build_plate_with_hole_centres(
            {"width": along_width, "height": along_length, "thickness": thickness},
            [{"x": width_rel, "y": length_rel, "diameter": detail.diameter_mm}
             for (length_rel, width_rel) in placement.centres],
            member["mark"])
        try:
            generate_component_plate_detail_pdf(
                solid, out, mark=member["mark"], section=matched["name"], length_mm=along_length,
                quantity=quantity, material=material, revision=revision, date=datetime.date.today(),
                general_notes=(
                    "HOLE POSITIONS PLACED FROM THE RECORDED DECISION — datum measured from the "
                    f"{str(detail.datum_origin).lower()} end.",),
                general_notes_source=detail.source_note or detail.source_drawing)
        except (DrawingValidationError, ValueError) as error:
            return _error(f"The plate detail was refused rather than guessed: "
                          f"{type(error).__name__}: {error}")

        body = (
            "<h2>4 · Plate detail generated</h2>"
            "<div class=card>"
            f"<p><span class='pill ok'>generated</span> &nbsp;<b>{_esc(member['mark'])}</b> — "
            f"{_esc(matched['name'])} — plate {along_width:g} × {along_length:g} × {thickness:g} mm</p>"
            f"<p>{len(placement.centres)} × Ø{detail.diameter_mm:g} holes placed from the recorded "
            "decision.</p>"
            + _pdf_actions(run_id, out.name, out.stat().st_size)
            + "<p><a href='/'>&larr; Start another run</a></p></div>"
            "<div class=note><b>What this is.</b> A COMPONENT-LEVEL GEOMETRY DEMONSTRATOR: the "
            "plate's own outline and the holes the recorded decision places. It is NOT an approved "
            "fabrication drawing; no carrier, connection or weld is modelled or located.</div>"
        )
        return _page("SteelSpec demo — plate detail", body)

    reasons = placement.reasons
    solid = cq.Solid.makeBox(along_width, along_length, thickness)
    try:
        generate_component_plate_detail_pdf(
            solid, out, mark=member["mark"], section=matched["name"], length_mm=along_length,
            quantity=quantity, material=material, revision=revision, date=datetime.date.today(),
            incomplete_notes=reasons,
            incomplete_source=detail.source_note or detail.source_drawing)
    except (DrawingValidationError, ValueError) as error:
        return _error(f"The plate detail was refused rather than guessed: "
                      f"{type(error).__name__}: {error}")

    items = "".join(f"<li>{_esc(reason)}</li>" for reason in reasons)
    body = (
        "<h2>4 · Plate detail generated — INCOMPLETE</h2>"
        "<div class=card>"
        f"<p><span class='pill err'>incomplete</span> &nbsp;<b>{_esc(member['mark'])}</b> — "
        f"{_esc(matched['name'])} — plate {along_width:g} × {along_length:g} × {thickness:g} mm</p>"
        + _pdf_actions(run_id, out.name, out.stat().st_size)
        + "<p><a href='/'>&larr; Start another run</a></p></div>"
        "<div class=bad><b>Why this plate is INCOMPLETE — holes not drawn, and no guess made.</b>"
        f"<ul>{items}</ul>"
        f"The plate's own outline and dimensions ARE drawn. The {detail.quantity} "
        f"Ø{detail.diameter_mm:g} holes the source detail shows are NOT drawn: placing them needs a "
        "human decision recorded against the drawing. No weld is located or modelled, and nothing "
        "here is a fabrication-ready drawing.</div>"
    )
    return _page("SteelSpec demo — plate detail", body)


@app.post("/draw", response_class=HTMLResponse)
def draw(run_id: str = Form(...), member_mark: str = Form(...)) -> HTMLResponse:
    try:
        run_dir = _run_dir(run_id)
    except ValueError as error:
        return _error(str(error))
    capture_path = run_dir / "capture.json"
    if not capture_path.is_file():
        return _error("This run has no capture on disk; start again from the home page.")
    capture = json.loads(capture_path.read_text())

    found = _find_member(capture, member_mark)
    if found is None:
        return _error(f"No member {member_mark!r} in this capture.")
    member, page = found

    matcher = CatalogueMatcher()
    if _identity_is_open(member.get("section")):
        return _error(f"Member {member_mark!r} section {member.get('section')!r} has an OPEN "
                      "catalogue identity (a standing project decision); the demo will not draw "
                      "it as if resolved.")
    resolution, alternative = _catalogue_resolution(matcher, member.get("section"))
    if resolution != "EXACT":
        return _error(f"Member {member_mark!r} section {member.get('section')!r} is not an EXACT "
                      f"catalogue identity ({resolution}); the demo will not draw a substituted "
                      "or unknown section.")
    length_mm = member.get("length_mm")
    if not (_is_number(length_mm) and length_mm > 0):
        return _error(f"Member {member_mark!r} has no trustworthy length ({length_mm!r}); "
                      "a length is never invented.")
    matched = matcher.match(member["section"])
    material, revision = _page_material_and_revision(page)
    quantity = member.get("quantity") if isinstance(member.get("quantity"), int) else 1

    # A PLATE with a source hole detail is drawn as a COMPONENT DETAIL, from its own outline —
    # and, when the source does not locate the holes without a guess, drawn INCOMPLETE.
    if matched.get("family") in ("PL", "FL") and member_mark in _PLATE_HOLE_EVIDENCE:
        return _draw_plate_detail(run_dir, run_id, member, matched,
                                  _PLATE_HOLE_EVIDENCE[member_mark], material, revision, quantity)

    try:
        validated = ValidatedSteelMember(
            mark=member_mark, section=matched["name"], length_mm=float(length_mm),
            material=material or "NOT SPECIFIED", orientation=None, connection_refs=[],
            source_refs=[], validation_status="approved", section_properties=matched,
        )
        geometry = generate_geometry(validated)
        out = run_dir / f"{re.sub(r'[^A-Za-z0-9._-]', '_', str(member_mark))}-member.pdf"
        generate_fabrication_drawing_pdf(
            geometry, out, quantity=quantity, material=material, revision=revision,
            date=datetime.date.today(),
        )
    except (GeometryValidationError, DrawingValidationError, ValueError) as error:
        return _error(f"The drawing was refused rather than guessed: {type(error).__name__}: {error}")

    body = f"""
    <h2>4 · Drawing generated</h2>
    <div class=card>
      <p><span class="pill ok">generated</span> &nbsp;<b>{_esc(member_mark)}</b> —
         {_esc(member['section'])} — {_esc(length_mm)} mm</p>
      {_pdf_actions(run_id, out.name, out.stat().st_size)}
      <p><a href="/">Start another run</a></p>
    </div>
    <div class=note><b>What this drawing is, and is not.</b> It is a MEMBER shop drawing: one
    member, cut to length, with its section and title block. It is NOT a fabrication drawing of
    the connection and NOT approved. The member's welds and connections are NOT modelled, and no
    placement, hole, or attachment is claimed. Section identity is EXACT
    (<code>{_esc(matched['name'])}</code>); the length is the one the extraction recorded.</p></div>
    """
    return _page("SteelSpec demo — drawing", body)


def _artifact_file(run_id: str, filename: str):
    """The file a run owns, or (None, an error page). The ONE place both file routes validate a
    path: a known run directory, a safe basename, and a resolved target INSIDE that directory."""
    try:
        run_dir = _run_dir(run_id)
    except ValueError as error:
        return None, _error(str(error))
    if not _SAFE_NAME.match(filename):
        return None, _error("Bad file name.")
    target = (run_dir / filename).resolve()
    if run_dir.resolve() not in target.parents or not target.is_file():
        return None, _error("No such file in this run.")
    return target, None


@app.get("/download/{run_id}/{filename}")
def download(run_id: str, filename: str):          # a FileResponse, or an HTML error page
    """DOWNLOAD the generated PDF: `Content-Type: application/pdf`, `Content-Disposition:
    attachment`, so the browser saves it under the file's own name."""
    target, error = _artifact_file(run_id, filename)
    if error is not None:
        return error
    return FileResponse(str(target), media_type="application/pdf", filename=filename,
                        content_disposition_type="attachment")


@app.get("/preview/{run_id}/{filename}")
def preview(run_id: str, filename: str):           # a FileResponse, or an HTML error page
    """PREVIEW the generated PDF INLINE: `Content-Type: application/pdf`, `Content-Disposition:
    inline`. A browser opening this URL renders the PDF in a tab and downloads nothing. This is a
    SEPARATE endpoint from `/download` on purpose — the browser is never asked to reinterpret an
    attachment response as a preview."""
    target, error = _artifact_file(run_id, filename)
    if error is not None:
        return error
    return FileResponse(str(target), media_type="application/pdf", filename=filename,
                        content_disposition_type="inline")


# ======================================================================================
# results rendering
# ======================================================================================
def _results(run_id: str, project_name: str, drawing_ref: str, capture: list[dict]) -> HTMLResponse:
    matcher = CatalogueMatcher()
    parts = [f"<h2>2 · What the drawing says — and what it does not</h2>",
             f"<p class=sub>project <b>{_esc(project_name)}</b>"
             + (f" · drawing <b>{_esc(drawing_ref)}</b>" if drawing_ref else "")
             + f" · run <code>{run_id}</code></p>"]

    uncertainty: list[str] = []
    if not any(p.get("raw_members") for p in capture):
        uncertainty.append("No member rows were extracted from any page.")

    for page in capture:
        pn = page.get("page_number")
        if page.get("parse_failed"):
            uncertainty.append(f"Page {pn}: the model's response could not be parsed "
                               f"(stop reason {page.get('stop_reason')!r}).")
        ident = " · ".join(_esc(x) for x in
                           [page.get("drawing_number"), page.get("drawing_title"),
                            page.get("revision")] if x)
        badge = ("<span class='pill err'>parse failed</span>" if page.get("parse_failed")
                 else "<span class='pill ok'>read</span>")
        parts.append(f"<div class=card><b>Page {_esc(pn)}</b> {badge} "
                     f"<span class=muted>{ident}</span>")

        members = page.get("raw_members") or []
        if members:
            rows = []
            for m in members:
                res, alt = _catalogue_resolution(matcher, m.get("section"))
                cls = {"EXACT": "ok", "FALLBACK": "warn", "NONE": "err"}[res]
                note = "" if res == "EXACT" else (f" &rarr; {_esc(alt)}" if alt else "")
                rows.append(
                    "<tr><td>{mark}</td><td>{typ}</td><td>{sec} <span class='pill {cls}'>{res}</span>"
                    "{note}</td><td>{length}</td><td>{qty}</td></tr>".format(
                        mark=_esc(m.get("mark")), typ=_esc(m.get("member_type")),
                        sec=_esc(m.get("section")), cls=cls, res=res, note=note,
                        length=_esc(m.get("length_mm")), qty=_esc(m.get("quantity"))))
                if res != "EXACT":
                    uncertainty.append(f"Page {pn} · member {m.get('mark')!r}: section "
                                       f"{m.get('section')!r} is {res} in the catalogue.")
                if not (_is_number(m.get("length_mm")) and m["length_mm"] > 0):
                    uncertainty.append(f"Page {pn} · member {m.get('mark')!r}: no trustworthy "
                                       f"length recorded ({m.get('length_mm')!r}).")
            parts.append("<table><tr><th>Mark</th><th>Type</th><th>Section</th><th>Length (mm)</th>"
                         "<th>Qty</th></tr>" + "".join(rows) + "</table>")
        else:
            parts.append("<p class=muted>No members recorded on this page.</p>")

        for c in page.get("raw_connections") or []:
            joins = ", ".join(str(x) for x in (c.get("connects_members") or [])) or "(no members listed)"
            bolts = ", ".join(f"{b.get('quantity')}×{b.get('size')}"
                              for b in (c.get("bolts") or [])) or "—"
            welds = ", ".join(f"{w.get('type')} {w.get('size_mm')} mm"
                             for w in (c.get("welds") or [])) or "—"
            parts.append(
                f"<p class=muted style='margin:6px 0 0'>connection {_esc(c.get('detail_reference')) or '—'} · "
                f"joins {_esc(joins)} · type {_esc(c.get('connection_type')) or '—'} · "
                f"bolts {_esc(bolts)} · welds {_esc(welds)} · material {_esc(c.get('material')) or '—'} · "
                f"confidence {_esc(c.get('confidence'))}</p>")
            if not (c.get("connects_members")):
                uncertainty.append(f"Page {pn}: a connection lists no members.")
        parts.append("</div>")

    if uncertainty:
        items = "".join(f"<li>{_esc(u)}</li>" for u in uncertainty)
        parts.append(f"<div class=note><b>3 · Uncertainty — read this before trusting the sheet</b>"
                     f"<ul>{items}</ul>Nothing above is guessed; each item is a gap the source or "
                     "the reading left open.</div>")
    else:
        parts.append("<div class='note' style='background:var(--ok-bg);border-color:var(--ok)'>"
                     "<b>3 · Uncertainty</b><p>No gaps flagged for the pages read.</p></div>")

    eligible = [(m, page) for page in capture for m in (page.get("raw_members") or [])
                if _eligible(matcher, m)]
    parts.append("<h2>4 · Generate a member drawing</h2>")
    if eligible:
        parts.append("<p class=sub>These members resolve to an EXACT catalogue identity and carry "
                     "a length, so the existing generator can draw them.</p>")
        for m, _page_ in eligible:
            parts.append(
                f"<form class=card method=post action=/draw style='display:flex;"
                f"justify-content:space-between;align-items:center;gap:12px'>"
                f"<input type=hidden name=run_id value='{run_id}'>"
                f"<input type=hidden name=member_mark value='{_esc(m.get('mark'))}'>"
                f"<span><b>{_esc(m.get('mark'))}</b> · {_esc(m.get('section'))} · "
                f"{_esc(m.get('length_mm'))} mm</span>"
                f"<button type=submit style='margin:0'>Generate drawing</button></form>")
    else:
        parts.append("<div class=note>No member on the pages read resolves to an EXACT catalogue "
                     "identity with a length, so no drawing can be generated without guessing — and "
                     "this demo will not guess.</div>")
    parts.append("<p><a href='/'>&larr; Start another run</a></p>")
    return _page("SteelSpec demo — results", "".join(parts))


if __name__ == "__main__":                          # pragma: no cover - manual launcher
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
