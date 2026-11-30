"""Draw the Victoria pilot plates (E-07 base plate with post outline, and the 306 end plate) from the MDS plans only.

    python3 -m scripts.pilot_plate_victoria --pdf "<MDS plans>.pdf" --out <dir> [--date YYYY-MM-DD] [--blair-30nov]

``--blair-30nov`` applies Blair's 30 Nov answers (Q13 scaled anchor holes, Q14 the second plate for E-09, Q15 the 39
border standard for the end plate), all orange and unconfirmed, and writes a third sheet (victoria-pilot-base-plate-e09.pdf).
Without it the output is the 20 Nov output.
"""
import argparse
import datetime
import json
from pathlib import Path

from app.cad_engine.pilot_plate_victoria import (
    read_pilot_plate, render_pilot_e09_base_plate, render_pilot_end_plate, render_pilot_plate)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--date", default=None, help="issue date YYYY-MM-DD (default: today)")
    ap.add_argument("--blair-30nov", action="store_true", help="apply Blair's 30 Nov answers Q13, Q14, Q15 (orange)")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    day = datetime.date.fromisoformat(a.date) if a.date else datetime.date.today()
    facts = read_pilot_plate(a.pdf)
    render_pilot_plate(a.pdf, out / "victoria-pilot-base-plate.pdf", day, blair_30nov=a.blair_30nov)
    render_pilot_end_plate(a.pdf, out / "victoria-pilot-end-plate.pdf", day, facts=facts, blair_30nov=a.blair_30nov)
    if a.blair_30nov:
        render_pilot_e09_base_plate(a.pdf, out / "victoria-pilot-base-plate-e09.pdf", day, facts=facts)
    (out / "pilot_plate_facts.json").write_text(json.dumps(facts, indent=1))
    ep = facts["end_plate"]
    depth = "306 assumed, orange" if a.blair_30nov else "depth not printed"
    print(f"base plate {facts['length_mm']} x {facts['width_mm']} x {facts['thickness_mm']}; "
          f"end plate {ep['width_mm']} x ({depth}) x {ep['thickness_mm']} -> {out}")
    if facts["variant_e09"]:
        print(f"NOTE: E-09 draws a variant base plate: {facts['variant_e09']}")


if __name__ == "__main__":
    main()
