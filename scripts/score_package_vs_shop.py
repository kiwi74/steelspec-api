"""Score SteelSpec's draft member sheets against a real shop set (the benchmark).

Usage:
  python scripts/score_package_vs_shop.py --manifest member-run-sheets-manifest.json \
      --sheets-dir sheets --shop-pdf FABS.pdf [--shop-pdf OTHER.pdf] --out-dir out [--title "..."]

Writes scorecard.json and scorecard.md.  Needs poppler (pdftotext) for the real PDFs and our sheets.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://practice.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "practice-placeholder-not-a-credential")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.cad_engine.shop_list_parser import parse_pdf  # noqa: E402
from app.cad_engine.shop_scorecard import render_markdown, score  # noqa: E402


def _text(pdf: Path) -> str:
    return subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True, check=True).stdout


def run(manifest_path, sheets_dir, shop_pdfs, out_dir, *, title="SteelSpec scorecard"):
    manifest = json.loads(Path(manifest_path).read_text())
    shop = []
    for p in shop_pdfs:
        shop.extend(parse_pdf(p))
    ours = {p.name: _text(p) for p in sorted(Path(sheets_dir).glob("*.pdf"))}
    result = score(manifest, shop, ours)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "scorecard.json").write_text(json.dumps(result, indent=1, default=str))
    (out / "scorecard.md").write_text(render_markdown(result, title=title))
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--sheets-dir", required=True)
    ap.add_argument("--shop-pdf", action="append", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--title", default="SteelSpec scorecard")
    a = ap.parse_args(argv)
    r = run(a.manifest, a.sheets_dir, a.shop_pdf, a.out_dir, title=a.title)
    print(json.dumps(r["summary"], indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
