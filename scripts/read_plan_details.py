"""Read the printed E-xx details of an MDS plan PDF (plans only; never a shop set).

    python3 -m scripts.read_plan_details --pdf "<MDS plans>.pdf" --pages 1,2 --out <dir>

Writes ``plan_details.json`` (everything, with positions) and ``plan_details.md`` (one section per
detail: what the plan prints, and what is NOT_ESTABLISHED and why).  Nothing here is wired into the
member schedule or the package builder.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from app.cad_engine import plan_detail_reader as R


def _md(readings: list[R.PageReading]) -> str:
    out = ["# MDS plan details as printed", "", R.RULE_SOURCE, "",
           "The reader lists what the plan prints. It does not interpret dimension lines, apply any rule "
           "or use any shop drawing. NOT_ESTABLISHED means a person has to read it from the drawing.", ""]
    for r in readings:
        out += [f"## Page {r.page_index + 1}, sheet {r.page_sheet}: {len(r.details)} details, "
                f"{len(r.bubbles)} bubbles, {len(r.unresolved_bubbles)} unresolved", ""]
        for d in r.details:
            out += [f"### {d.detail_id}  {d.title or '(title not found)'}  [{d.sheet}, {d.scale or 'no scale'}]", ""]
            ep = d.end_position
            out.append(f"- End position: **{ep.get('status')}**"
                       + (f", seat {ep['mm']} mm" if ep.get("mm") else "") + f" ({ep.get('basis')})")
            for kind in ("bolt", "section_label", "seat", "level_note", "note"):
                for i in (x for x in d.items if x.kind == kind):
                    out.append(f"- {kind}: {i.text}")
            dims = [i.text for i in d.items if i.kind == "dimension"]
            if dims:
                out.append("- printed numbers: " + ", ".join(dims))
            for f in d.flags:
                out.append(f"- FLAG {f['code']}: {f['reason']}")
            out.append(f"- bubbles pointing here: {len(d.bubbles)}")
            out.append("")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--pages", help="zero-based page indexes, comma separated (default all)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    pages = [int(p) for p in a.pages.split(",")] if a.pages else None
    readings = R.read_pdf(a.pdf, pages)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "plan_details.json").write_text(json.dumps([r.to_dict() for r in readings], indent=1))
    (out / "plan_details.md").write_text(_md(readings))
    n = sum(len(r.details) for r in readings)
    print(f"{n} details, {sum(len(r.bubbles) for r in readings)} bubbles, "
          f"{sum(len(r.unresolved_bubbles) for r in readings)} unresolved -> {out}")


if __name__ == "__main__":
    main()
