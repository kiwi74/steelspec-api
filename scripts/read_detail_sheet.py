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
    coverage,
    find_titles,
    reading_to_rows,
    windows_for_titles,
)
from scripts.eval_detail_reading import PROMPT, _ask, _parse_items  # noqa: E402

TARGET_PROMPT = """This crop is centred on ONE connection detail from a structural steel details sheet. Its title
(the word DETAIL or SECTION with the numbered bubble) is inside the RED rectangle. Parts of neighbouring details may
be visible at the edges: ignore them. A label belongs to the target detail only if its leader line points into the
target detail's linework.

First give the target's number and the sheet reference printed in its bubble, then its items.
Return JSON only: {"detail": "<number>", "reference": "<e.g. S102>", "items": [...]} with items as described below.

""" + PROMPT.split("Return JSON only, no prose:")[1]


def ocr_words(png: Path) -> list[dict]:
    out = subprocess.run(["tesseract", str(png), "stdout", "--psm", "11", "tsv"], capture_output=True, text=True,
                         check=True).stdout
    return [r for r in csv.DictReader(io.StringIO(out), delimiter="\t", quoting=csv.QUOTE_NONE)
            if (r.get("text") or "").strip()]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--page", type=int, required=True)
    ap.add_argument("--sheet", required=True)
    ap.add_argument("--dpi", type=int, default=150)
    ap.add_argument("--model")
    ap.add_argument("--reading", help="a recorded reading JSON {detail: {reference, items}} to use instead of a model")
    ap.add_argument("--reader-name", help="who made --reading (printed on every row)")
    ap.add_argument("--key")
    ap.add_argument("--max-tokens", type=int, default=2500)
    ap.add_argument("--out-dir", required=True)
    a = ap.parse_args()
    from PIL import Image, ImageDraw

    out = Path(a.out_dir)
    (out / "crops").mkdir(parents=True, exist_ok=True)
    page_png = out / f"page-{a.page}.png"
    subprocess.run(["pdftoppm", "-r", str(a.dpi), "-f", str(a.page), "-l", str(a.page), "-png", "-singlefile",
                    a.pdf, str(page_png.with_suffix(""))], check=True)
    Image.MAX_IMAGE_PIXELS = None
    page = Image.open(page_png).convert("RGB")
    titles = find_titles(ocr_words(page_png))
    windows = windows_for_titles(titles, page.width, page.height)
    report: dict = {"sheet": a.sheet, "page": a.page, "dpi": a.dpi, "titles_found": len(titles), "windows": []}
    crops = []
    for index, w in enumerate(windows, start=1):
        crop = page.crop(w.box)
        tx0, ty0, tx1, ty1 = w.target_box
        ImageDraw.Draw(crop).rectangle([tx0 - w.box[0], ty0 - w.box[1], tx1 - w.box[0], ty1 - w.box[1]],
                                       outline=(220, 0, 0), width=4)
        path = out / "crops" / f"window-{index:02d}.png"
        crop.save(path)
        crops.append(path)
        report["windows"].append({"index": index, "box": list(w.box), "row": w.row, "crop": path.name})
    key = load_key(a.key) if a.key else None
    if key:
        scale = a.dpi / key["dpi"]
        report["coverage"] = coverage(windows, {n: [v * scale for v in d["box_px"]] for n, d in key["details"].items()})
    reading, reader = None, None
    if a.reading:
        reading, reader = json.loads(Path(a.reading).read_text()), a.reader_name or Path(a.reading).stem
    elif a.model:
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if not api_key:
            raise SystemExit("ANTHROPIC_API_KEY is not set: nothing was called")
        import scripts.eval_detail_reading as harness
        harness.PROMPT = TARGET_PROMPT
        reading, reader, raw, failed = {}, a.model, {}, 0
        for path in crops:
            try:
                text, _ = _ask(api_key, a.model, path, a.max_tokens)
            except Exception as exc:
                failed += 1
                raw[path.name] = f"ERROR: {exc}"
                continue
            raw[path.name] = text
            import re
            m = re.search(r"\{.*\}", text, re.DOTALL)
            try:
                answer = json.loads(m.group(0)) if m else {}
            except json.JSONDecodeError:
                answer = {}
            number = str(answer.get("detail") or "").strip()
            if number:
                reading[number] = {"reference": answer.get("reference"), "items": _parse_items(text),
                                   "crop": path.name}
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
