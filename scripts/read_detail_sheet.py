"""Read a details sheet one detail at a time: find the details, crop each, have a reader read it, write rows.

    python -m scripts.read_detail_sheet --pdf drawings.pdf --page 12 --sheet S401 --out-dir out/ \\
        [--model claude-sonnet-5-5 | --reading recorded-reading.json] [--key answer_key.json] [--dpi 150]

Steps: render the page (poppler) -> find detail titles (tesseract OCR, word boxes only) -> one generous window per
title -> a crop per window with the target title boxed in red -> the reader reads each crop -> connection rows marked
MODEL_READING_UNCONFIRMED.  With --key it also reports how well the windows cover the key's detail boxes and scores
the reading with the reading test.

With neither --model nor --reading it stops after the crops (no AI call), which is how to check the windows.
--model calls the Anthropic API once per detail and needs ANTHROPIC_API_KEY.  Nothing here feeds the drawing package
by itself: the rows file is an input a person chooses to use, and every row says CONFIRM.
"""
from __future__ import annotations

import argparse
import csv
import dataclasses
import datetime
import io
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("SUPABASE_URL", "https://practice.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "practice-placeholder-not-a-credential")

from app.accuracy.reading_eval import load_key, score_reading  # noqa: E402
from app.drawing_reading.detail_sheet_reader import (  # noqa: E402
    Title,
    Window,
    _rows,
    coverage,
    find_titles,
    reading_to_rows,
    windows_for_titles,
)
from scripts.eval_detail_reading import PROMPT, _ask, _key_from_env_file, _parse_answer  # noqa: E402

TARGET_PROMPT = """This crop is centred on ONE connection detail from a structural steel details sheet. Its title
(a short caption -- a DETAIL or SECTION bubble with a number, or an underlined line with no such word, whatever
this sheet's own convention is) is inside the RED rectangle. On this sheet a title sits BELOW its own detail: the
target is the linework directly ABOVE the red rectangle, even if another title is visible elsewhere in the crop.
Parts of neighbouring details may be visible at the sides: ignore them. A label belongs to the target only if its
leader line points into the target's linework; a label that is cut by the image edge, or whose leader runs off the
image or into a neighbouring drawing, is not the target's.
If there is NO red rectangle, the title may be hidden by linework: the target is the detail nearest the centre of
the crop, and its number is in the bubble below it. If there is no detail there, answer
{"detail": null, "reference": null, "items": []}.

First give the target's number and the sheet reference printed in its bubble, then its items.
Return JSON only, no prose: {"detail": "<number>", "reference": "<e.g. S102>", "items": [...]}
where each item is one of""" + PROMPT.split("where each item is one of")[1]


def ocr_words(png: Path) -> list[dict]:
    """Pipe the image bytes in on stdin rather than passing a path: on some tesseract/Leptonica builds a path
    read intermittently fails (fopenReadStream errors) for reasons that don't reproduce on a manual re-run; stdin
    sidesteps whatever filesystem-path handling that is."""
    data = png.read_bytes()
    result = subprocess.run(["tesseract", "-", "stdout", "--psm", "11", "tsv"], input=data, capture_output=True)
    if result.returncode != 0:
        raise RuntimeError(
            f"tesseract failed ({result.returncode}): "
            f"{result.stderr.decode('utf-8', errors='replace')[:500]}")
    out = result.stdout.decode("utf-8", errors="replace")
    return [r for r in csv.DictReader(io.StringIO(out), delimiter="\t", quoting=csv.QUOTE_NONE)
            if (r.get("text") or "").strip()]


def _ink_image(page):
    """The page as an ink mask: 255 where there is ink, 0 on white.  PIL only."""
    return page.convert("L").point(lambda value: 255 if value < 200 else 0)


def _empty_runs(ink, x0: float, x1: float, y0: float, y1: float, min_width: int) -> list[tuple[int, int]]:
    """Empty column runs in ``[x0, x1)`` over the vertical range ``[y0, y1)``, page coordinates."""
    x0, x1 = max(0, int(x0)), min(ink.width, int(x1))
    y0, y1 = max(0, int(y0)), min(ink.height, int(y1))
    if x1 - x0 < min_width or y1 <= y0:
        return []
    strip = ink.crop((x0, y0, x1, y1))
    if strip.getbbox() is None:                     # the whole range is white
        return [(x0, x1)]
    runs: list[tuple[int, int]] = []
    start = None
    for offset in range(strip.width):
        empty = strip.crop((offset, 0, offset + 1, strip.height)).getbbox() is None
        if empty and start is None:
            start = offset
        elif not empty and start is not None:
            if offset - start >= min_width:
                runs.append((x0 + start, x0 + offset))
            start = None
    if start is not None and strip.width - start >= min_width:
        runs.append((x0 + start, x0 + strip.width))
    return runs


def trim_windows_to_gutters(page, windows: list[Window], titles: list[Title]) -> list[Window]:
    """Pull each window edge back to a wide, genuinely empty ink gutter between it and the neighbouring title.

    The gutter is chosen as the widest empty run (ties go to the run nearer the neighbour) in the window's
    vertical range, between the target title and the nearest title on that side.  The margin stays on the target's
    side of the gutter: a right edge becomes ``gutter_start + margin`` and a left edge ``gutter_end - margin``.
    The trim never crosses the target title word, never grows a window, and leaves a window unchanged when no
    sufficiently wide empty run exists or when the window is synthetic (a hidden-title window has no real title).
    """
    if not windows or not titles:
        return list(windows)
    ink = _ink_image(page)
    unit = sorted(t.height for t in titles)[len(titles) // 2]
    min_gutter = max(20, int(2 * unit))
    margin = max(1, int(unit))
    rows = _rows(titles)
    row_of = {id(t): row for row in rows for t in row}
    by_cx_desc = sorted(titles, key=lambda t: t.cx, reverse=True)
    by_cx = sorted(titles, key=lambda t: t.cx)
    out: list[Window] = []
    for window in windows:
        if window.synthetic:
            out.append(window)
            continue
        title = window.title
        bx0, by0, bx1, by1 = window.box
        x0, x1 = bx0, bx1
        # the visual neighbour is in the target's own title row; only a lone title looks to another row
        same_ids = {id(t) for t in row_of.get(id(title), []) if t is not title}
        left = next((t for t in by_cx_desc if id(t) in same_ids and t.cx < title.cx), None)
        if left is None:
            left = next((t for t in by_cx_desc if t.cx < title.cx and t is not title), None)
        right = next((t for t in by_cx if id(t) in same_ids and t.cx > title.cx), None)
        if right is None:
            right = next((t for t in by_cx if t.cx > title.cx and t is not title), None)
        if left is not None:
            runs = _empty_runs(ink, left.cx, title.cx + 1, by0, by1, min_gutter)
            candidates = [r for r in runs if left.cx <= r[1] <= title.cx]
            if candidates:
                _start, end = min(candidates, key=lambda r: (-(r[1] - r[0]), r[0]))
                edge = end - margin
                if x0 < edge < title.left:
                    x0 = edge
        if right is not None:
            runs = _empty_runs(ink, title.cx, right.cx + 1, by0, by1, min_gutter)
            candidates = [r for r in runs if title.cx <= r[0] <= right.cx]
            if candidates:
                start, _end = min(candidates, key=lambda r: (-(r[1] - r[0]), -r[1]))
                edge = start + margin
                if title.left + title.width < edge < x1:
                    x1 = edge
        if x1 > x0 and (x0, x1) != (bx0, bx1):
            out.append(dataclasses.replace(window, box=(x0, by0, x1, by1)))
        else:
            out.append(window)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pdf")
    ap.add_argument("--page", type=int)
    ap.add_argument("--crops-dir", help="use window-NN.png crops made by an earlier run (then only Python 3 is needed: "
                    "no poppler, tesseract or Pillow)")
    ap.add_argument("--sheet", required=True)
    ap.add_argument("--dpi", type=int, default=150)
    ap.add_argument("--model")
    ap.add_argument("--reading", help="a recorded reading JSON {detail: {reference, items}} to use instead of a model")
    ap.add_argument("--reader-name", help="who made --reading (printed on every row)")
    ap.add_argument("--key")
    ap.add_argument("--max-tokens", type=int, default=6000)
    ap.add_argument("--out-dir", required=True)
    a = ap.parse_args()
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    report: dict = {"sheet": a.sheet, "page": a.page, "dpi": a.dpi, "windows": []}
    windows: list = []
    if a.crops_dir:
        crops = sorted(Path(a.crops_dir).glob("window-*.png"))
        if not crops:
            raise SystemExit(f"no window-*.png crops in {a.crops_dir}")
        report["crops_from"] = str(a.crops_dir)
    else:
        if not (a.pdf and a.page):
            raise SystemExit("give --pdf and --page, or --crops-dir")
        from PIL import Image, ImageDraw

        (out / "crops").mkdir(parents=True, exist_ok=True)
        page_png = out / f"page-{a.page}.png"
        subprocess.run(["pdftoppm", "-r", str(a.dpi), "-f", str(a.page), "-l", str(a.page), "-png", "-singlefile",
                        a.pdf, str(page_png.with_suffix(""))], check=True)
        Image.MAX_IMAGE_PIXELS = None
        page = Image.open(page_png).convert("RGB")
        titles = find_titles(ocr_words(page_png), ink=_ink_image(page))
        windows = windows_for_titles(titles, page.width, page.height)
        untrimmed = windows
        windows = trim_windows_to_gutters(page, windows, titles)
        report["windows_trimmed"] = sum(1 for before, after in zip(untrimmed, windows)
                                        if before.box != after.box)
        report["titles_found"] = len(titles)
        crops = []
        for index, w in enumerate(windows, start=1):
            crop = page.crop(w.box)
            tx0, ty0, tx1, ty1 = w.target_box
            if not w.synthetic:
                ImageDraw.Draw(crop).rectangle([tx0 - w.box[0], ty0 - w.box[1], tx1 - w.box[0], ty1 - w.box[1]],
                                               outline=(220, 0, 0), width=4)
            path = out / "crops" / f"window-{index:02d}.png"
            crop.save(path)
            crops.append(path)
            report["windows"].append({"index": index, "box": list(w.box), "row": w.row, "crop": path.name,
                                      "synthetic": w.synthetic})
    key = load_key(a.key) if a.key else None
    if key and windows:
        scale = a.dpi / key["dpi"]
        report["coverage"] = coverage(windows, {n: [v * scale for v in d["box_px"]] for n, d in key["details"].items()})
    reading, reader = None, None
    if a.reading:
        reading, reader = json.loads(Path(a.reading).read_text()), a.reader_name or Path(a.reading).stem
    elif a.model:
        api_key = os.environ.get("ANTHROPIC_API_KEY") or _key_from_env_file()
        if not api_key:
            raise SystemExit("ANTHROPIC_API_KEY is not set: nothing was called")
        import scripts.eval_detail_reading as harness
        harness.PROMPT = TARGET_PROMPT
        reading, reader, raw, failed, tokens = {}, a.model, {}, 0, {"input_tokens": 0, "output_tokens": 0}
        for path in crops:
            try:
                text, used = _ask(api_key, a.model, path, a.max_tokens)
            except Exception as exc:
                failed += 1
                raw[path.name] = f"ERROR: {exc}"
                continue
            raw[path.name] = text
            tokens = {k: tokens[k] + used[k] for k in tokens}
            answer = _parse_answer(text)
            number = str(answer.get("detail") or "").strip()
            if not number:
                # no complete {"items": [...]} object was found; most often the response hit --max-tokens
                # mid-object, which looks just like "nothing on this detail" unless we say otherwise
                cut_off = not text.rstrip().endswith("}")
                report.setdefault("unparsed_crops", []).append(
                    {"crop": path.name, "likely_truncated": cut_off, "response_chars": len(text)})
                continue
            if number in reading:     # two windows claimed the same detail: keep both visible, do not merge silently
                report.setdefault("duplicate_details", []).append({"detail": number, "crop": path.name})
                continue
            reading[number] = {"reference": answer.get("reference"), "items": answer.get("items", []), "crop": path.name}
        report["tokens"] = tokens
        (out / "raw-answers.json").write_text(json.dumps(raw, indent=1))
        report["failed_calls"] = failed
    if reading is not None:
        (out / "reading.json").write_text(json.dumps(reading, indent=1))
        rows = reading_to_rows(reading, sheet=a.sheet, reader=reader, read_on=datetime.date.today().isoformat())
        (out / "connection-rows-from-reading.json").write_text(json.dumps(rows, indent=1))
        report["rows"] = {k: len(v) for k, v in rows.items()}
        if key:
            flat = {n: (e.get("items", []) if isinstance(e, dict) else e) for n, e in reading.items()}
            report["reading_test"] = score_reading(flat, key)["summary"]
    (out / "sheet-read-report.json").write_text(json.dumps(report, indent=1))
    print(json.dumps({k: v for k, v in report.items() if k != "windows"}, indent=1)[:2500])


if __name__ == "__main__":
    main()
