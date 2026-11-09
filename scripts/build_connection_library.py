"""Build the observed-practice connection library from real shop PDFs.

Usage:
  python scripts/build_connection_library.py --out-dir OUT --job NAME=FILE.pdf [--job NAME=OTHER.pdf ...]
A job named twice has its files joined (for example NAME=FAB.pdf and NAME=FABS_ROOF.pdf).
Writes connection-library.json and connection-library.md.  Needs poppler.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://practice.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "practice-placeholder-not-a-credential")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.cad_engine.connection_library import build_library, render_markdown  # noqa: E402
from app.cad_engine.shop_list_parser import parse_pdf  # noqa: E402


def run(jobs: dict[str, list[str]], out_dir):
    parsed = {name: [s for f in files for s in parse_pdf(f)] for name, files in jobs.items()}
    lib = build_library(parsed)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "connection-library.json").write_text(json.dumps(lib, indent=1))
    (out / "connection-library.md").write_text(render_markdown(lib))
    return lib


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--job", action="append", required=True, help="NAME=path/to/shop.pdf")
    a = ap.parse_args(argv)
    jobs: dict[str, list[str]] = {}
    for spec in a.job:
        name, _, path = spec.partition("=")
        jobs.setdefault(name, []).append(path)
    lib = run(jobs, a.out_dir)
    print(json.dumps({"jobs": lib["jobs"], "signatures": len(lib["sheet_signatures"]), "fixings": len(lib["fixings"])}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
