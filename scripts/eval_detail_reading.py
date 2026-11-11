"""Reading test: score stored reads, or vision models, against a detail-sheet answer key.

Score stored connection rows (no AI call, free):

    python -m scripts.eval_detail_reading rows --key app/accuracy/answer_keys/sarsfield_s401.json \\
        --rows "old automatic read=connection-rows.json" \\
        --rows "with corrections=connection-rows.json+connection-corrections.json" --out-dir out/

Compare vision models (calls the Anthropic API once per detail per model; needs ANTHROPIC_API_KEY and poppler):

    python -m scripts.eval_detail_reading models --key app/accuracy/answer_keys/sarsfield_s401.json \\
        --pdf "38958_60 Sarsfield Structural drawings.pdf" --out-dir out/ \\
        --model claude-sonnet-4-6 --model claude-sonnet-5-5 [--details 35,38] [--dry-run]

Each model is shown ONE detail at a time, cropped to that detail's box, and asked for the printed items as JSON.
Writes reading-test.md / reading-test.json, the crops, and each model's raw answers (so a wrong answer can be
inspected).  --dry-run renders the crops and prints the plan without calling anything.  Nothing here feeds the
drawing package: it only measures readers.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("SUPABASE_URL", "https://practice.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "practice-placeholder-not-a-credential")

from app.accuracy.reading_eval import load_key, render_markdown, rows_to_reading, score_reading  # noqa: E402

PROMPT = """This image is ONE connection detail cropped from a structural engineer's steel details sheet.
List what is PRINTED on this detail and, where the drawing establishes it, what each printed item belongs to.
Read only this detail; text cut off at the image edge belongs to a neighbouring detail and must be ignored.
Do not infer anything that is not printed or unambiguously drawn.

Return JSON only, no prose: {"items": [...]} where each item is one of
  {"kind": "section", "designation": "<as printed, e.g. 250UC73, 200PFC, 89x6SHS, 100x10EA>"}
  {"kind": "plate", "dims_mm": [<the plate's own printed size only>], "spacing_mm": <number or null>, "text": "<the printed label>"}
  {"kind": "fastener", "size": "<M20, M12, 8G ...>", "qty": <number or null>, "grade": "<8.8/S, 4.6/S ... or null>", "spacing_mm": <number or null>, "text": "<the printed label>"}
  {"kind": "weld", "size_mm": <number or null>, "type": "<fillet, fillet all round, plug ...>", "text": "<label or symbol>"}
  {"kind": "timber", "text": "<any timber member or timber plate, e.g. 190x45 SG8, 90x45 top plate>"}
Rules:
- "plate" covers steel plates, cleats, flat bars, caps and stiffeners. dims_mm holds ONLY that part's own size as
  printed (for "180x70x8 CLEAT - 600 CRS" it is [180, 70, 8]; for "10 STIFFENER" it is [10]). Centres, spacings,
  gauges, edge distances and lengths of other things are NOT plate dimensions: put a "CRS" spacing in spacing_mm
  and leave every other number out.
- Timber sizes are never steel plates. Washers are not plates: leave them out.
- A bolt, anchor, chemset or screw is a fastener. "size" is the diameter only ("M12-800 BOLTS" is size "M12",
  spacing_mm 800). If a quantity or grade is not printed, use null.
- A weld symbol with a number is a weld of that size. Drypack, mortar, cover and packing thicknesses are not welds.
- Every item may carry an "association" saying what it belongs to. Omit it only when the item is a general note
  with no member, plate or component:
  "association": {
    "member": "<member mark or section as printed, e.g. B15, 150UB18; null if not established>",
    "member_end": "<position on that member in the drawing's own words, e.g. END, TOP, BOTTOM, LEFT, RIGHT, AT GRID J, AT THE SLAB EDGE; null if not established>",
    "component": "<the plate, cleat, stiffener or other part the item passes through or attaches to, using its printed label; null if not established>",
    "connects": ["<printed name of one connected component>", "<printed name of the other>"],
    "evidence": "<the leader, label, callout, dimension, section reference or view that ties the item to it, and where it points>",
    "status": "EXPLICIT | DERIVED | INFERRED | UNRESOLVED",
    "conflicts": ["<a competing association and the evidence for it>"]
  }
Association rules:
- EXPLICIT: a leader, label, callout, section reference or unambiguous drawn connection geometry ties the item to
  the member or component.
- DERIVED: the tie follows from printed dimensions or geometry without a leader; say how in evidence.
- INFERRED: the drawing suggests but does not establish the tie. It is not a design fact.
- UNRESOLVED: the drawing does not establish it. Leave the unknown fields null and say what is missing in evidence.
- Use the drawing's own terms. Do not force START/END/TOP/BOTTOM/LEFT/RIGHT on a detail whose orientation the
  drawing does not establish.
- Physical location is not a connection: "component" is what the item passes through or attaches to; "member" is
  what it sits on or joins.
- Nearness is not evidence. A bolt symbol beside a plate is not thereby bolted to it; a label's proximity is not
  proof. Follow the leader or the drawn hole and connection geometry.
- Put a component in "connects" only when BOTH connected components are identified on this detail; otherwise leave
  it empty and explain in evidence.
- If two associations are possible, record both in conflicts, use UNRESOLVED and do not choose one without evidence.
- Do not invent a member mark, plate identity, bolt quantity, hole size, grade, weld or connection arrangement.
- A fabricator's or shop drawing's interpretation is not design evidence.
- Give ONE JSON object and nothing after it. If you change your mind, fix the object before you answer."""


def _crop(pdf: Path, page: int, dpi: int, box: list[int], out: Path) -> Path:
    x0, y0, x1, y1 = box
    subprocess.run(["pdftoppm", "-r", str(dpi), "-f", str(page), "-l", str(page), "-x", str(x0), "-y", str(y0),
                    "-W", str(x1 - x0), "-H", str(y1 - y0), "-png", "-singlefile", str(pdf), str(out.with_suffix(""))],
                   check=True)
    return out


def _parse_answer(text: str) -> dict:
    """The LAST JSON object in ``text`` that has an "items" list ({} if none).

    Models sometimes wrap the answer in a code fence, add a note, or give a corrected second object; the last
    complete object is the one they stand by.  Line breaks inside strings are tolerated.
    """
    decoder = json.JSONDecoder(strict=False)
    found: dict = {}
    position = text.find("{")
    while position != -1:
        try:
            value, end = decoder.raw_decode(text, position)
        except json.JSONDecodeError:
            position = text.find("{", position + 1)
            continue
        if isinstance(value, dict) and isinstance(value.get("items"), list):
            found = value
        position = text.find("{", end)
    return found


def _parse_items(text: str) -> list:
    return _parse_answer(text).get("items", [])


def _ask(api_key: str, model: str, png: Path, max_tokens: int, *, retries: int = 1) -> tuple[str, dict]:
    """One Messages API call over plain HTTPS (no SDK needed, so the test runs anywhere Python does).

    A higher max_tokens means a longer-running call, which is more likely to hit a transient network drop
    (read timeout, connection reset) with nothing wrong on the API side.  Those are retried once after a short
    pause; an HTTP error from the API itself (4xx/5xx) is not retried and raises straight away.
    """
    body = json.dumps({
        "model": model, "max_tokens": max_tokens,
        "messages": [{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                         "data": base64.standard_b64encode(png.read_bytes()).decode()}},
            {"type": "text", "text": PROMPT}]}]}).encode()
    request = urllib.request.Request(
        "https://api.anthropic.com/v1/messages", data=body, method="POST",
        headers={"x-api-key": api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    attempt = 0
    while True:
        try:
            with urllib.request.urlopen(request, timeout=240) as response:
                message = json.loads(response.read())
            break
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"HTTP {exc.code}: {exc.read().decode(errors='replace')[:300]}") from None
        except (urllib.error.URLError, OSError, TimeoutError):
            if attempt >= retries:
                raise
            attempt += 1
            time.sleep(2 * attempt)
    text = "".join(block.get("text", "") for block in message.get("content", []) if block.get("type") == "text")
    usage = message.get("usage", {})
    return text, {"input_tokens": usage.get("input_tokens", 0), "output_tokens": usage.get("output_tokens", 0)}


def _key_from_env_file() -> str | None:
    """ANTHROPIC_API_KEY from the repo's .env, when it is not already in the environment.  Never printed."""
    env = Path(__file__).resolve().parents[1] / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            name, _, value = line.partition("=")
            if name.strip() == "ANTHROPIC_API_KEY" and value.strip():
                return value.strip().strip('"').strip("'")
    return None


def _write(results: dict, out_dir: Path, title: str) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "reading-test.json").write_text(json.dumps(results, indent=1))
    (out_dir / "reading-test.md").write_text(render_markdown(results, title=title))
    print(render_markdown(results, title=title).split("\n## ")[0])


def cmd_rows(args) -> None:
    key = load_key(args.key)
    results = {}
    for spec in args.rows:
        name, _, files = spec.partition("=")
        rows_file, _, corrections_file = files.partition("+")
        rows = json.loads(Path(rows_file).read_text())
        if corrections_file:
            from app.cad_engine.connection_corrections import apply_corrections
            rows, _ = apply_corrections(rows, json.loads(Path(corrections_file).read_text())["corrections"])
        results[name.strip()] = score_reading(rows_to_reading(rows), key)
    _write(results, Path(args.out_dir), f"Reading test: stored reads against {key.get('sheet', 'the key')}")


def cmd_models(args) -> None:
    key = load_key(args.key)
    wanted = set(args.details.split(",")) if args.details else None
    details = {n: d for n, d in key["details"].items() if not wanted or n in wanted}
    out_dir = Path(args.out_dir)
    crops = out_dir / "crops"
    crops.mkdir(parents=True, exist_ok=True)
    if args.crops_dir:   # crops made earlier: no PDF and no poppler needed
        pngs = {n: Path(args.crops_dir) / f"detail-{n}.png" for n in details}
        missing = [str(p) for p in pngs.values() if not p.exists()]
        if missing:
            raise SystemExit(f"missing crops: {missing[:3]}")
    elif args.pdf:
        pngs = {n: _crop(Path(args.pdf), key["page"], key["dpi"], d["box_px"], crops / f"detail-{n}.png")
                for n, d in details.items()}
    else:
        raise SystemExit("give --pdf or --crops-dir")
    print(f"{len(pngs)} crops; {len(args.model)} model(s) x {args.runs} run(s); "
          f"{len(pngs) * len(args.model) * args.runs} API calls")
    if args.dry_run:
        return
    client = os.environ.get("ANTHROPIC_API_KEY") or _key_from_env_file()
    if not client:
        raise SystemExit("ANTHROPIC_API_KEY is not set: nothing was called")
    sub_key = {**key, "details": details}
    results = {}
    names = [(m, f"{m} run {i}" if args.runs > 1 else m) for m in args.model for i in range(1, args.runs + 1)]
    for model, name in names:
        reading, raw = {}, {}
        usage = {"input_tokens": 0, "output_tokens": 0, "seconds": 0.0, "failed": 0}
        started = time.time()
        for n, png in pngs.items():
            try:
                text, used = _ask(client, model, png, args.max_tokens)
            except Exception as exc:  # one failed call must not lose the rest of the run
                usage["failed"] += 1
                raw[n] = f"ERROR: {type(exc).__name__}: {exc}"
                continue
            raw[n] = text
            reading[n] = _parse_items(text)
            for k in ("input_tokens", "output_tokens"):
                usage[k] += used[k]
        usage["seconds"] = round(time.time() - started, 1)
        (out_dir / f"raw-{re.sub(r'[^A-Za-z0-9.-]+', '_', name)}.json").write_text(
            json.dumps({"raw": raw, "reading": reading}, indent=1))
        results[name] = {**score_reading(reading, sub_key), "usage": usage}
    _write(results, out_dir, f"Reading test: vision models on {key.get('sheet', 'the key')} (one detail per call)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    rows = sub.add_parser("rows", help="score stored connection rows (no AI call)")
    rows.add_argument("--key", required=True)
    rows.add_argument("--rows", action="append", required=True, help='NAME=rows.json or NAME=rows.json+corrections.json')
    rows.add_argument("--out-dir", required=True)
    rows.set_defaults(func=cmd_rows)
    models = sub.add_parser("models", help="ask each model to read each detail crop, then score")
    models.add_argument("--key", required=True)
    models.add_argument("--pdf")
    models.add_argument("--crops-dir", help="use detail-<n>.png crops made earlier instead of rendering the PDF")
    models.add_argument("--model", action="append", required=True)
    models.add_argument("--details", help="comma-separated detail numbers (default: all)")
    models.add_argument("--max-tokens", type=int, default=4000)
    models.add_argument("--runs", type=int, default=1, help="repeat each model this many times (answers vary run to run)")
    models.add_argument("--dry-run", action="store_true")
    models.add_argument("--out-dir", required=True)
    models.set_defaults(func=cmd_models)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
