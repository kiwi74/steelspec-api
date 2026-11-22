"""Cecil Road design-versus-shop reconciliation sheet and report (M2.6/M2.7).

    python3 -m scripts.cecil_reconciliation --out-dir <dir> [--pairing <json>] [--date YYYY-MM-DD]

Reads the recorded pairing file (default: tests/data/cecil/) and writes ``SS-REC-001.pdf`` and
``cecil-reconciliation.json`` (the rows, the counts and the sha256 of the file it read).  The shop PDFs are
not read.  Nothing is resolved and the sheet never says the job is ready for fabrication.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
from pathlib import Path

from app.cad_engine.design_vs_shop_reconciliation import build_reconciliation, load_pairing, render_reconciliation

DEFAULT = Path(__file__).resolve().parent.parent / "tests" / "data" / "cecil" / "cecil-road-register-and-pairing.json"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pairing", default=str(DEFAULT))
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--package-id", default="SS-REC-DRAFT")
    parser.add_argument("--date", default=datetime.date.today().isoformat())
    a = parser.parse_args()
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    pairing = load_pairing(a.pairing)
    rec = build_reconciliation(pairing)
    sheet = render_reconciliation(out / "SS-REC-001.pdf", rec, package_id=a.package_id,
                                  issue_date=datetime.date.fromisoformat(a.date))
    rec["source_sha256"] = hashlib.sha256(Path(a.pairing).read_bytes()).hexdigest()
    rec["sheet"] = sheet.name
    (out / "cecil-reconciliation.json").write_text(json.dumps(rec, indent=1, ensure_ascii=False))
    print(json.dumps({"sheet": str(sheet), **rec["counts"]}))


if __name__ == "__main__":
    main()
