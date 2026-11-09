"""Maintain the stored shop-practice library (see app/cad_engine/shop_library_store.py).

    python -m scripts.update_shop_library ingest  --store lib.json --library connection-library.json
    python -m scripts.update_shop_library show    --store lib.json [--shop "Urban Fabrication"]
    python -m scripts.update_shop_library confirm --store lib.json --shop "Urban Fabrication" \\
        --kind hole_diameter_mm --value 18 --by "Blair Ashton" --fabricator "Blair Ashton" [--topic ALL]

Observations never become confirmations by themselves; ``confirm`` needs a person named with
``--fabricator`` and records who and when.
"""
from __future__ import annotations

import argparse
import datetime
import json
from pathlib import Path

from app.cad_engine import shop_library_store as lib


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=("ingest", "show", "confirm"))
    ap.add_argument("--store", required=True)
    ap.add_argument("--library")
    ap.add_argument("--shop", default="")
    ap.add_argument("--kind")
    ap.add_argument("--topic", default="ALL")
    ap.add_argument("--value")
    ap.add_argument("--by")
    ap.add_argument("--fabricator", action="append", default=[])
    ap.add_argument("--note")
    args = ap.parse_args()
    store = lib.load_store(args.store)

    if args.command == "ingest":
        if not args.library:
            raise SystemExit("ingest needs --library")
        counts = lib.ingest_library(store, json.loads(Path(args.library).read_text()))
        lib.save_store(store, args.store)
        print(json.dumps(counts))
    elif args.command == "confirm":
        if not (args.shop and args.kind and args.value and args.by):
            raise SystemExit("confirm needs --shop --kind --value --by")
        lib.confirm(store, args.shop, args.kind, args.topic, args.value, by=args.by,
                    on=datetime.date.today(), fabricators=args.fabricator, note=args.note)
        lib.save_store(store, args.store)
        print("recorded")
    else:
        seen = sorted({(e["kind"], e["topic"]) for e in store["observed"].values()}
                      | {(r["kind"], r["topic"]) for s in store["shops"].values()
                         for r in s["confirmed"].values()})
        for kind, topic in seen:
            got = lib.lookup(store, args.shop, kind, topic)
            detail = got["value"] if got["value"] is not None else [
                f'{a["value"]} ({len(a["jobs"])} jobs)' for a in got["alternatives"]]
            print(f"{kind:22} {topic:8} {got['status']:27} {detail}")


if __name__ == "__main__":
    main()
