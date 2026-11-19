"""Draw the Victoria pilot plate (E-07 / E-09 base plate) from the MDS plans only.

    python3 -m scripts.pilot_plate_victoria --pdf "<MDS plans>.pdf" --out <dir>
"""
import argparse
import datetime
import json
from pathlib import Path

from app.cad_engine.pilot_plate_victoria import render_pilot_plate


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--date", default=None, help="issue date YYYY-MM-DD (default: today)")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    facts = render_pilot_plate(a.pdf, out / "victoria-pilot-base-plate.pdf", datetime.date.fromisoformat(a.date) if a.date else datetime.date.today())
    (out / "pilot_plate_facts.json").write_text(json.dumps(facts, indent=1))
    print(f"plate {facts['length_mm']} x {facts['width_mm']} x {facts['thickness_mm']} -> {out}")


if __name__ == "__main__":
    main()
