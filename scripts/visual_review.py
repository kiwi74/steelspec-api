#!/usr/bin/env python3
"""STEELSPEC VISUAL DRAWING REVIEW — a repeatable, local review package.

WHAT IT DOES
============
Regenerates the locally-supported drawing packages from the repository's own captured evidence
(no AI provider, no database), then writes a visual-review folder containing:

    generated-pdfs/   the actual generated PDFs, content preserved
    previews/         one PNG per PDF page at inspection resolution
    source/           the pinned source PDF and a source-page preview
    contact-sheet.png every generated page in one image
    index.html        links, identities, provenance and limitations
    README.md         how to open and inspect the folder
    manifest.json     the exact file list and render results

Each run creates ONE new dated/milestone folder. It never overwrites earlier review material:
an existing run folder is refused unless --allow-existing is passed explicitly.

USAGE
=====
    .venv/bin/python scripts/visual_review.py --label 2026-10-18-Milestone-9
    .venv/bin/python scripts/visual_review.py --label 2026-10-20-Milestone-10 --sets selby,sarsfield

Rendering uses the already-installed `pdftoppm` (Poppler) and Pillow. Nothing is installed.
This script is a review tool: it changes no geometry, reference fixture, gate or production code.
"""
from __future__ import annotations

import argparse
import dataclasses
import datetime
import hashlib
import html
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

# Test-time configuration only: these packages never contact Supabase. The placeholders exist
# because app.config reads the two keys at import time.
os.environ.setdefault("SUPABASE_URL", "https://visual-review.test.invalid")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "visual-review-placeholder-not-a-credential")

from PIL import Image, ImageDraw, ImageFont, ImageOps  # noqa: E402

DEFAULT_OUT_ROOT = Path.home() / "Downloads" / "SteelSpec-Visual-Review"
RENDER_DPI = "200"
SOURCE_PREVIEW_DPI = "150"

SET_ORDER = ("selby", "sarsfield")


@dataclasses.dataclass
class Drawing:
    drawing_number: str
    identity: str
    kind: str
    filename: str
    note: str = ""
    previews: tuple[str, ...] = ()


@dataclasses.dataclass
class Source:
    label: str
    pdf: Path | None
    sha256: str
    pages: int | None
    revision: str
    page: int | None
    note: str = ""


@dataclasses.dataclass
class SetResult:
    key: str
    project: str
    scope: str
    folder_name: str
    drawings: list[Drawing]
    source: Source
    missing: list[str]
    limitations: list[str]
    render_errors: list[str]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _run(command: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(command, capture_output=True, text=True)


def _require_tools() -> None:
    if shutil.which("pdftoppm") is None:
        raise SystemExit(
            "pdftoppm (Poppler) is not on PATH; page previews cannot be produced. "
            "Nothing was installed.")


def _render_pdf(pdf: Path, preview_dir: Path) -> tuple[list[str], list[str]]:
    """Render every page of one PDF. Returns (preview filenames, errors)."""
    prefix = preview_dir / pdf.stem
    result = _run(["pdftoppm", "-png", "-r", RENDER_DPI, str(pdf), str(prefix)])
    if result.returncode != 0:
        return [], [f"{pdf.name}: pdftoppm failed ({result.stderr.strip()})"]
    previews = sorted(preview_dir.glob(f"{pdf.stem}-*.png"),
                      key=lambda path: int(path.stem.rsplit("-", 1)[-1])
                      if path.stem.rsplit("-", 1)[-1].isdigit() else 0)
    return [path.name for path in previews], []


def _render_source_page(source_pdf: Path, page: int, out_path: Path) -> list[str]:
    result = _run(["pdftoppm", "-png", "-r", SOURCE_PREVIEW_DPI, "-f", str(page),
                   "-l", str(page), "-singlefile", str(source_pdf), str(out_path.with_suffix(""))])
    if result.returncode != 0:
        return [f"source page {page}: pdftoppm failed ({result.stderr.strip()})"]
    return []


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in (
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
    ):
        if Path(candidate).exists():
            try:
                return ImageFont.truetype(candidate, size)
            except OSError:
                pass
    return ImageFont.load_default()


def _contact_sheet(previews: list[tuple[str, Path]], out_path: Path, title: str) -> list[str]:
    """Every generated page in one labelled grid image."""
    if not previews:
        return ["no previews existed; the contact sheet was not produced"]
    columns = 4
    cell_w, cell_h = 560, 470
    image_w, image_h = cell_w - 40, cell_h - 80
    rows = (len(previews) + columns - 1) // columns
    sheet = Image.new("RGB", (columns * cell_w + 40, rows * cell_h + 110), "white")
    draw = ImageDraw.Draw(sheet)
    title_font = _font(30)
    label_font = _font(17)
    draw.text((30, 28), title, fill="black", font=title_font)
    errors: list[str] = []
    for index, (label, path) in enumerate(previews):
        row, column = divmod(index, columns)
        cell_x = 20 + column * cell_w
        cell_y = 90 + row * cell_h
        try:
            with Image.open(path) as page:
                page = page.convert("RGB")
                thumb = ImageOps.contain(page, (image_w, image_h))
        except Exception as error:  # noqa: BLE001 — a failed thumbnail is reported, not hidden
            errors.append(f"{path.name}: thumbnail failed ({type(error).__name__}: {error})")
            draw.text((cell_x + 10, cell_y + 10), f"[render failed: {path.name}]",
                      fill="darkred", font=label_font)
            continue
        x = cell_x + (image_w - thumb.width) // 2 + 20
        y = cell_y + (image_h - thumb.height) // 2
        sheet.paste(thumb, (x, y))
        draw.rectangle([x, y, x + thumb.width, y + thumb.height], outline="#999999")
        draw.text((cell_x + 20, cell_y + image_h + 8), label, fill="black", font=label_font)
    sheet.save(out_path, "PNG")
    return errors


def _write_set_index(set_result: SetResult, set_dir: Path) -> None:
    esc = html.escape
    rows = []
    for drawing in set_result.drawings:
        preview_links = "<br>".join(
            f'<a href="previews/{esc(name)}">{esc(name)}</a>'
            for name in drawing.previews) or "<em>no preview</em>"
        first_preview = (f'<a href="previews/{esc(drawing.previews[0])}">'
                         f'<img class="thumb" src="previews/{esc(drawing.previews[0])}" '
                         f'alt="{esc(drawing.filename)} preview"></a>'
                         if drawing.previews else "<em>no preview</em>")
        rows.append(
            "<tr>"
            f"<td><strong>{esc(drawing.drawing_number)}</strong><br>{esc(drawing.kind)}</td>"
            f"<td>{esc(drawing.identity)}<br><span class=\"file\">{esc(drawing.filename)}</span>"
            f"{('<br><span class=\"note\">' + esc(drawing.note) + '</span>') if drawing.note else ''}</td>"
            f"<td>{first_preview}</td>"
            f'<td><a href="generated-pdfs/{esc(drawing.filename)}">Open PDF</a><br>{preview_links}</td>'
            "</tr>")

    source = set_result.source
    source_rows = []
    if source.pdf is not None:
        source_rows.append(
            f'<li><a href="source/{esc(source.pdf.name)}">{esc(source.pdf.name)}</a> — '
            f'{esc(source.label)}; SHA-256 <code>{esc(source.sha256)}</code>; '
            f'{source.pages if source.pages is not None else "page count not read"} page(s).</li>')
        source_page = Path("source") / f"{source.pdf.stem}-page-{source.page}.png"
        if source.page is not None and (set_dir / source_page).exists():
            source_rows.append(
                f'<li>Source page {source.page} preview: '
                f'<a href="{esc(source_page.as_posix())}">{esc(source_page.name)}</a></li>')
    else:
        source_rows.append(f"<li><strong>Source PDF MISSING</strong> — {esc(source.note)}</li>")

    missing = "".join(f"<li>{esc(item)}</li>" for item in set_result.missing) \
        or "<li>None for this review set.</li>"
    limitations = "".join(f"<li>{esc(item)}</li>" for item in set_result.limitations)
    render_errors = "".join(f"<li>{esc(item)}</li>" for item in set_result.render_errors) \
        or "<li>None.</li>"

    document = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(set_result.project)} — visual review</title>
<style>
 body {{ font: 15px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
        margin: 32px; color: #111; background: #fff; }}
 h1 {{ margin-bottom: 4px; }} h2 {{ margin-top: 32px; }}
 .meta {{ color: #555; }}
 table {{ border-collapse: collapse; width: 100%; margin-top: 12px; }}
 th, td {{ border: 1px solid #ddd; padding: 10px; vertical-align: top; text-align: left; }}
 th {{ background: #f4f4f4; }}
 .thumb {{ width: 260px; border: 1px solid #bbb; display: block; }}
 .file {{ color: #666; font-family: ui-monospace, Menlo, monospace; font-size: 12px; }}
 .note {{ color: #7a4a00; font-size: 13px; }}
 code {{ font-family: ui-monospace, Menlo, monospace; font-size: 12px; overflow-wrap: anywhere; }}
 .box {{ background: #fafafa; border: 1px solid #ddd; padding: 12px 18px; }}
</style></head><body>
<h1>{esc(set_result.project)} — {esc(set_result.scope)}</h1>
<p class="meta">Visual-review set generated {esc(datetime.date.today().isoformat())} from the
repository's local captured evidence. Source revision: {esc(set_result.source.revision)}.</p>
<p><a href="contact-sheet.png">Open the contact sheet</a> ·
   <a href="../index.html">All review sets</a> · <a href="../README.md">How to use this folder</a></p>

<h2>Generated drawings</h2>
<table><thead><tr><th>Drawing</th><th>Identity and note</th><th>Preview</th><th>Files</th></tr></thead>
<tbody>{''.join(rows) or '<tr><td colspan="4"><strong>No drawings were generated.</strong></td></tr>'}</tbody></table>

<h2>Source drawing (kept separate from generated output)</h2>
<ul>{''.join(source_rows)}</ul>

<h2>Missing or deliberately out-of-scope views</h2>
<ul>{missing}</ul>

<h2>Known limitations — read before judging the drawings</h2>
<div class="box"><ul>{limitations}</ul></div>

<h2>Rendering errors</h2>
<ul>{render_errors}</ul>

<p class="meta">These are software-generated drawing sheets, not an engineering approval,
code-compliance statement or fabrication-readiness claim.</p>
</body></html>
"""
    (set_dir / "index.html").write_text(document, encoding="utf-8")


def _write_set_readme(set_result: SetResult, set_dir: Path) -> None:
    lines = [
        f"# {set_result.project} — {set_result.scope}",
        "",
        f"Generated {datetime.date.today().isoformat()} from local captured evidence. "
        f"Source revision: {set_result.source.revision}.",
        "",
        "Open `index.html` for links and previews. Open `contact-sheet.png` for the overview.",
        "",
        "## Folder contents",
        "- `generated-pdfs/` — the actual generated sheets (content preserved).",
        "- `previews/` — one PNG per PDF page, 200 dpi.",
        "- `source/` — the pinned source PDF and source-page preview, kept separate.",
        "- `contact-sheet.png` — every generated page at once.",
        "- `manifest.json` — the exact file list, identities and render results.",
        "",
        "## Missing / out of scope",
        *[f"- {item}" for item in set_result.missing],
        "",
        "## Known limitations",
        *[f"- {item}" for item in set_result.limitations],
        "",
        "## Rendering errors",
        *([f"- {item}" for item in set_result.render_errors] or ["- None."]),
        "",
        "These sheets are not engineering approval, code compliance or fabrication readiness.",
        "",
    ]
    (set_dir / "README.md").write_text("\n".join(lines), encoding="utf-8")


def _write_root(root: Path, results: list[SetResult]) -> None:
    cards = []
    for result in results:
        relative = Path(result.folder_name) / "index.html"
        card = [
            f"<h2><a href=\"{html.escape(relative.as_posix())}\">{html.escape(result.project)}"
            f" — {html.escape(result.scope)}</a></h2>",
            f"<p>{len(result.drawings)} generated drawing(s). "
            f"<a href=\"{(Path(result.folder_name) / 'contact-sheet.png').as_posix()}\">"
            "Contact sheet</a> · "
            f"<a href=\"{(Path(result.folder_name) / 'generated-pdfs').as_posix()}\">PDFs</a></p>",
        ]
        contact = Path(result.folder_name) / "contact-sheet.png"
        if (root / contact).exists():
            card.append(f"<a href=\"{html.escape(contact.as_posix())}\">"
                        f"<img class=\"thumb\" src=\"{html.escape(contact.as_posix())}\" alt=\"contact sheet\"></a>")
        cards.append("".join(card))
    document = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SteelSpec visual review</title>
<style>
 body {{ font: 15px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
        margin: 32px; color: #111; background: #fff; max-width: 1200px; }}
 h1 {{ margin-bottom: 4px; }} h2 {{ margin-top: 34px; }}
 .meta {{ color: #555; }} .thumb {{ width: 460px; max-width: 100%; border: 1px solid #bbb; }}
</style></head><body>
<h1>SteelSpec — visual drawing review</h1>
<p class="meta">Generated {html.escape(datetime.date.today().isoformat())}. Each project and
scope has its own folder; earlier review sets are never overwritten.</p>
{''.join(cards)}
<p class="meta">See <a href="README.md">README.md</a> for how to open and inspect the drawings.</p>
</body></html>
"""
    (root / "index.html").write_text(document, encoding="utf-8")

    readme = [
        "# SteelSpec visual drawing review",
        "",
        f"Generated {datetime.date.today().isoformat()} from the repository's local captured "
        "evidence. No AI provider, database, migration or deployment was used.",
        "",
        "## Open it",
        "In Finder: **Go → Home → Downloads → SteelSpec-Visual-Review** (or run "
        "`open ~/Downloads/SteelSpec-Visual-Review`). Double-click `index.html`.",
        "",
        "Each subfolder is one project/scope. Inside it:",
        "- `index.html` — links, identities, provenance and limitations.",
        "- `generated-pdfs/` — the actual generated PDFs.",
        "- `previews/` — one PNG per PDF page (200 dpi) for close inspection.",
        "- `source/` — the pinned source PDF and its source-page preview, kept separate.",
        "- `contact-sheet.png` — all generated pages at once.",
        "- `manifest.json` — exact files and render results.",
        "",
        "## Reuse after a future milestone",
        "```",
        "cd ~/Downloads/steelspec-api",
        ".venv/bin/python scripts/visual_review.py --label 2026-10-20-Milestone-10",
        "```",
        "A new dated folder is created; existing review folders are refused unless "
        "`--allow-existing` is passed explicitly. Nothing is installed by the script.",
        "",
        "## Truth conventions",
        "- Generated and source PDFs are kept in separate folders.",
        "- A view that was not produced is listed as missing/out of scope; it is never substituted.",
        "- These sheets are software output, not engineering approval or fabrication readiness.",
        "",
    ]
    (root / "README.md").write_text("\n".join(readme), encoding="utf-8")


def _selby(temp_root: Path) -> SetResult:
    from tests.test_real_world_selby_sheet_005_complete import _build

    built = _build(temp_root)
    package = built.package
    if package.status != "READY" or not package.manifest_path:
        raise SystemExit(f"Selby package is {package.status}, not READY; review aborted.")
    drawings_dir = Path(package.manifest_path).parent / "drawings"
    drawings: list[Drawing] = []
    for item in package.items:
        if item.artifact_kind is None:
            marker = "VIEW-AA" if "VIEW-AA" in (item.source_filename or "").upper() else "VIEW-BB"
            identity = f"{marker} connection drawing ({item.connection_id})"
            kind = "Connection drawing"
            note = ""
        else:
            identity = f"Single-part sheet — {item.piece_mark}"
            kind = "Single-part sheet"
            note = "Component part sheet"
        drawings.append(Drawing(
            drawing_number=item.drawing_number, identity=identity, kind=kind,
            filename=item.filename, note=note))
    for view in package.views:
        drawings.append(Drawing(
            drawing_number=view.drawing_number,
            identity=f"{view.source_view} — source-reference view",
            kind="Supplemental source-reference view",
            filename=view.filename,
            note="Reproduces the source's stated layout; reviewed 3D placement is UNVERIFIED."))
    source_pdf = Path.home() / "Downloads" / "SteelSpec" / "FABs.pdf"
    result = SetResult(
        key="selby", project="Selby Square — C1136", scope="Sheet 005",
        folder_name="Selby-Square-Sheet-005", drawings=drawings,
        source=Source(
            label="Selby Square C1136 FABs.pdf — sheet 005 rev A, source page 5",
            pdf=source_pdf if source_pdf.is_file() else None,
            sha256=("ecc3481e6ee61a4809cef8266b362e76a42e15d252b9dfb601191154c55b145b"
                    if source_pdf.is_file() else ""),
            pages=32 if source_pdf.is_file() else None, revision="A", page=5,
            note="Source PDF not found at ~/Downloads/SteelSpec/FABs.pdf."),
        missing=[],
        limitations=[
            "OVERALL ELEVATION and SECTION C-C are SOURCE-REFERENCE views: they reproduce the "
            "source's stated dimensions/labels, but the reviewed 3D connection placements are "
            "not reconciled with the source section plane (UNVERIFIED).",
            "PL018 in SECTION C-C is explicitly UNVERIFIED: the source draws it edge-on with "
            "undimensioned bolts; the 2 x 18 layout is dimensioned only in VIEW B-B. The sheet "
            "keeps its single circle and states the boundary.",
            "These sheets are software output; they are not engineering approval or "
            "fabrication readiness.",
        ],
        render_errors=[])
    return result, drawings_dir


def _sarsfield(temp_root: Path) -> SetResult:
    from tests.test_real_world_sarsfield_002_package import _build

    built = _build(temp_root)
    package = built.package
    if package.status != "READY" or not package.manifest_path:
        raise SystemExit(f"Sarsfield package is {package.status}, not READY; review aborted.")
    drawings_dir = Path(package.manifest_path).parent / "drawings"
    drawings: list[Drawing] = []
    for item in package.items:
        if item.artifact_kind is None:
            identity = f"VIEW B-B connection drawing ({item.connection_id})"
            kind = "Connection drawing"
            note = "Plate 250 x 210 x 10 mm; 4 x 22 holes at the source 70/70 pattern."
        elif (item.piece_mark or "").upper() == "PL001":
            identity = "PL001 — 250 x 210 x 10 face plate"
            kind = "Single-part / component plate detail"
            note = ("Milestone 9 FACE plate. Holes measured from the generated plate solid; "
                    "component detail sheet, not an approved fabrication drawing.")
        else:
            identity = f"Single-part sheet — {item.piece_mark}"
            kind = "Single-part sheet"
            note = "SHS 89x6.0 x 2286, grade 450"
        drawings.append(Drawing(
            drawing_number=item.drawing_number, identity=identity, kind=kind,
            filename=item.filename, note=note))
    source_pdf = Path.home() / "Downloads" / "Blair docs" / "60 Sarsfield" / "FABS.pdf"
    result = SetResult(
        key="sarsfield", project="60 Sarsfield Street", scope="Drawing 002 (Milestone 9)",
        folder_name="Sarsfield-Drawing-002", drawings=drawings,
        source=Source(
            label="Sarsfield FABS.pdf — drawing 002 rev 2, source page 2",
            pdf=source_pdf if source_pdf.is_file() else None,
            sha256=("cd301684f04c6f4b67d90c0571006e9759d4393f6eda65ec131bf3953b5beb7a"
                    if source_pdf.is_file() else ""),
            pages=51 if source_pdf.is_file() else None, revision="2", page=2,
            note="Source PDF not found at ~/Downloads/Blair docs/60 Sarsfield/FABS.pdf."),
        missing=[
            "VIEW A-A / PL062 — NOT GENERATED. Explicitly out of scope for this review set "
            "(Milestone 9 scope); no substitute was made.",
            "No supplemental overall-elevation/section view exists for Sarsfield; none was "
            "manufactured.",
        ],
        limitations=[
            "PL001's material-list length (210) is its FACE depth, not the connection-axis "
            "length; the plate's 10 mm thickness is on the axis. This is the reviewed FACE "
            "orientation, not an inference.",
            "The general note says ALL HOLES 20 mm DIAM UNO while the detail states 4 x 22; the "
            "detail was used. The conflict remains unresolved engineering evidence.",
            "The plate row states grade 300+ while the general note says STEEL GRADE 450; the "
            "connection material is NOT SPECIFIED. The conflict is preserved, not resolved.",
            "Catalogue rows 89x6.0SHS and 250X10FL are absent locally; this package used a "
            "project-specific section matcher. Authoritative catalogue admin is still required.",
            "The PL001 component sheet is labelled a demonstrator, not an approved fabrication "
            "drawing; source provenance is carried in the package item audit, not printed on "
            "that sheet.",
        ],
        render_errors=[])
    return result, drawings_dir


BUILDERS = {"selby": _selby, "sarsfield": _sarsfield}


def _assemble(set_result: SetResult, set_dir: Path, package_drawings: Path) -> None:
    generated = set_dir / "generated-pdfs"
    previews = set_dir / "previews"
    source_dir = set_dir / "source"
    for directory in (generated, previews, source_dir):
        directory.mkdir(parents=True, exist_ok=False)

    contact_pages: list[tuple[str, Path]] = []
    for drawing in set_result.drawings:
        source_pdf = package_drawings / drawing.filename
        if not source_pdf.is_file():
            set_result.render_errors.append(f"{drawing.filename}: not present in the package")
            continue
        shutil.copy2(source_pdf, generated / drawing.filename)
        names, errors = _render_pdf(generated / drawing.filename, previews)
        set_result.render_errors.extend(errors)
        drawing.previews = tuple(names)
        for name in names:
            contact_pages.append((f"{drawing.drawing_number} — p{name.rsplit('-', 1)[-1].replace('.png','')}",
                                  previews / name))

    if set_result.source.pdf is not None:
        copied = source_dir / set_result.source.pdf.name
        shutil.copy2(set_result.source.pdf, copied)
        set_result.source.pdf = copied
        if set_result.source.page is not None:
            errors = _render_source_page(
                copied, set_result.source.page,
                source_dir / f"{copied.stem}-page-{set_result.source.page}")
            set_result.render_errors.extend(errors)

    errors = _contact_sheet(contact_pages, set_dir / "contact-sheet.png",
                            f"{set_result.project} — {set_result.scope}")
    set_result.render_errors.extend(errors)

    _write_set_index(set_result, set_dir)
    _write_set_readme(set_result, set_dir)
    manifest = {
        "project": set_result.project,
        "scope": set_result.scope,
        "folder": set_result.folder_name,
        "generated_on": datetime.date.today().isoformat(),
        "source": {
            "label": set_result.source.label,
            "file": set_result.source.pdf.name if set_result.source.pdf else None,
            "sha256": set_result.source.sha256,
            "pages": set_result.source.pages,
            "revision": set_result.source.revision,
            "source_page": set_result.source.page,
        },
        "drawings": [
            {"drawing_number": d.drawing_number, "identity": d.identity, "kind": d.kind,
             "filename": d.filename, "note": d.note, "previews": list(d.previews)}
            for d in set_result.drawings
        ],
        "missing_or_out_of_scope": set_result.missing,
        "limitations": set_result.limitations,
        "render_errors": set_result.render_errors,
        "engineering_approval": False,
        "fabrication_ready": False,
    }
    (set_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n",
                                           encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--label", default=datetime.date.today().isoformat(),
                        help="run folder name, e.g. 2026-10-18-Milestone-9")
    parser.add_argument("--out-root", type=Path, default=DEFAULT_OUT_ROOT)
    parser.add_argument("--sets", default=",".join(SET_ORDER),
                        help="comma-separated: selby,sarsfield")
    parser.add_argument("--allow-existing", action="store_true",
                        help="write into an existing run folder (explicit approval)")
    args = parser.parse_args(argv)

    _require_tools()
    keys = tuple(key.strip() for key in args.sets.split(",") if key.strip())
    unknown = [key for key in keys if key not in BUILDERS]
    if unknown:
        parser.error(f"unknown set(s): {', '.join(unknown)}")

    run_dir = args.out_root / args.label
    if run_dir.exists() and not args.allow_existing:
        print(f"REFUSED: {run_dir} already exists. Previous review material is never "
              "overwritten without explicit approval; pass --allow-existing or choose a new "
              "--label.", file=sys.stderr)
        return 2
    run_dir.mkdir(parents=True, exist_ok=True)

    results: list[SetResult] = []
    for key in keys:
        print(f"Building {key} from local captured evidence…")
        with tempfile.TemporaryDirectory(prefix=f"visual-review-{key}-") as temporary:
            temp_root = Path(temporary)
            set_result, package_drawings = BUILDERS[key](temp_root)
            set_dir = run_dir / set_result.folder_name
            if set_dir.exists():
                if not args.allow_existing:
                    print(f"REFUSED: {set_dir} already exists. Pass --allow-existing to "
                          "replace this run's project folder explicitly.", file=sys.stderr)
                    return 2
                # Explicit approval: replace ONLY this run's own project folder; other
                # projects and every earlier review run are left untouched.
                shutil.rmtree(set_dir)
            set_dir.mkdir(parents=True, exist_ok=False)
            _assemble(set_result, set_dir, package_drawings)
            results.append(set_result)
            print(f"  → {set_dir}  ({len(set_result.drawings)} drawing(s), "
                  f"{len(set_result.render_errors)} render error(s))")

    _write_root(run_dir, results)
    total_errors = sum(len(result.render_errors) for result in results)
    print(f"\nDONE: {run_dir}")
    print(f"Open in Finder: open {run_dir}")
    print(f"Drawing(s): {sum(len(r.drawings) for r in results)}; render errors: {total_errors}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
