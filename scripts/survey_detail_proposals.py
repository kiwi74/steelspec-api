"""Survey what the printed MDS plan details give the hole and weld proposals (reads only).

    python3 -m scripts.survey_detail_proposals --pdf "<MDS plans>.pdf" --pages 1,2 --out <dir>

Writes ``survey.json`` and ``survey.md``.  Nothing is proposed, supplied or confirmed here, and no
shop drawing is used: the input is the MDS plan PDF only.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from app.cad_engine import plan_detail_reader as R
from app.cad_engine.detail_survey import NOT_PRINTED, summarise, survey_details
from app.cad_engine.plan_weld_symbols import read_pdf_weld_symbols


def _md(rows: list[dict], summary: dict, symbols: dict[str, list[str]]) -> str:
    out = ["# What the printed Victoria details give the hole and weld proposals", "",
           "Source: the MDS plan details only (never a shop drawing). Nothing here is a proposal, a "
           "supplied record or a confirmation; it lists what is printed and what is not. Weld sizes are read from "
           "the notes AND from the weld symbols drawn on the detail (30 Nov correction: the 23 Nov survey read "
           "notes only and so missed the 6 mm symbols on E-07, E-09 and E-21).", "",
           "## Totals", ""]
    out += [f"- {k.replace('_', ' ')}: {v}" for k, v in summary.items()]
    out += ["", "## Per detail", "",
            "| Detail | Sheet | Hole count and diameter | Fillet weld size (note) | Weld symbols (drawn) | Welding words | Bolt notes | Gauge words |",
            "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        weld_words = "; ".join(f"“{m['text']}” (size {'printed' if m['size_printed'] else NOT_PRINTED})"
                               for m in r["weld_mentions"]) or "none"
        bolts = "; ".join(b["text"] for b in r["bolt_notes"]) or "none"
        gauge = "; ".join(g["text"] for g in r["gauge_words"]) or "none"
        holes = r["hole_note_with_count_and_diameter"]
        out.append(f"| {r['detail_id']} {r['title'] or ''} | {r['sheet']} | "
                   f"{'; '.join(h['text'] for h in holes) if holes else NOT_PRINTED} | "
                   f"{NOT_PRINTED if not isinstance(r['weld_size'], list) else r['weld_size']} | "
                   f"{'; '.join(symbols.get(r['detail_id'], [])) or 'none recognised'} | "
                   f"{weld_words} | {bolts} | {gauge} |")
    return "\n".join(out) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--pages", help="zero-based page indexes, comma separated (default all)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    pages = [int(p) for p in a.pages.split(",")] if a.pages else None
    readings = R.read_pdf(a.pdf, pages)
    R.resolve_bubbles(readings)
    rows = survey_details([d for r in readings for d in r.details])
    summary = summarise(rows)
    by_page = {i: {d.detail_id: d.window for d in r.details} for i, r in zip(
        pages if pages is not None else range(len(readings)), readings)}
    found = read_pdf_weld_symbols(a.pdf, pages, by_page)
    symbols: dict[str, list[str]] = {}
    for syms in found.values():
        for w in syms:
            symbols.setdefault(w.detail_id or "?", []).append(w.text())
    summary["with_weld_symbol"] = len([k for k in symbols if k != "?"])
    summary["weld_symbols_read"] = sum(len(v) for v in symbols.values())
    summary["weld_symbols_outside_any_detail"] = len(symbols.get("?", []))
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "survey.json").write_text(json.dumps({"summary": summary, "weld_symbols": symbols, "details": rows}, indent=1,
                                                default=str))
    (out / "survey.md").write_text(_md(rows, summary, symbols))
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
