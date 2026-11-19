"""Link each beam end on an MDS plan to the E-xx detail drawn at it (plans only; never a shop set).

    python3 -m scripts.read_beam_end_links --pdf "<MDS plans>.pdf" --pages 1,2 --out <dir>

Writes ``beam_end_links.json`` (every footprint with its two ends) and ``beam_end_links.md`` (one
table per sheet).  Nothing here is wired into the package builder.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
from pathlib import Path

from app.cad_engine import plan_beam_end_links as L


def _md(pages: list[L.PageBeamEnds]) -> str:
    out = ["# Beam ends and the E-xx details drawn at them (MDS plans only)", "",
           "A bubble's red leader line runs to a marker on a beam end; the beam name is the nearest plan "
           f"label ({L.NAME_BY_PROXIMITY}). Nothing is scaled, nothing comes from a shop drawing. A `?` marks "
           "an end where more than one beam meets (the detail title says whose end it is, review page Q5). "
           "A is the left or top end on the plan, B the right or bottom end.", ""]
    for p in pages:
        out += [f"## Sheet {p.sheet} (page {p.page_index + 1})", "",
                f"- bubbles found {p.bubbles_found}, leaders followed {p.bubbles_linked}, "
                f"unlinked {len(p.unlinked_bubbles)}, markers not on a drawn beam end {len(p.unattached_markers)}"
                + (": " + "; ".join(p.unattached_markers) if p.unattached_markers else ""), "",
                "| Plan name | Beam (box on sheet, pt) | End A | End B | Notes |", "|---|---|---|---|---|"]
        for b in p.footprints:
            a, z = b.ends
            box = ", ".join(f"{v:.0f}" for v in b.bbox)
            cells = [" + ".join(l.text() for l in e.links) or "no bubble drawn" for e in (a, z)]
            out.append(f"| {b.plan_name or 'not named'} | {box} | {cells[0]} | {cells[1]} | {'; '.join(b.name_notes)} |")
        out.append("")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--pages", default="", help="zero-based page indexes, comma separated (default: all)")
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    pages = [int(x) for x in args.pages.split(",") if x.strip()] or None
    result = L.read_pdf_beam_ends(args.pdf, pages)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "beam_end_links.json").write_text(json.dumps([dataclasses.asdict(p) for p in result], indent=1))
    (out / "beam_end_links.md").write_text(_md(result))
    print(f"wrote {out / 'beam_end_links.json'} and {out / 'beam_end_links.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
