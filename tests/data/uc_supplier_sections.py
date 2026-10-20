"""M66C — SOURCE-BACKED UC FIXTURE EVIDENCE. NOT THE PRODUCTION CATALOGUE.

SOURCE
======
Easysteel, *Structural Sections* (document `Structural-Steel_V13.02.0621_WEB.pdf`),
Universal Columns table, printed page 20:

    https://www.easysteel.co.nz/web/assets/Structural-Steel_V13.02.0621_WEB.pdf

Retrieved 2026-10-20. The published values are reproduced exactly; the numeric geometry
fields convert the printed millimetre values without adding precision, and the mass is
carried as the catalogue's own `weight_per_metre` in kg/m.

IDENTITY — EXACT TOKEN, NO ALIAS
================================
SteelSpec's captured drawing token and its local/live catalogue vocabulary use `250UC73`
and `200UC46.2`. The supplier prints `250 × 73 UC` and `200 × 46 UC`. SteelSpec has **no
existing alias or fuzzy rule** for the supplier spelling: `CatalogueMatcher` only removes
whitespace and uppercases, so `250 × 73 UC` would not resolve to `250UC73`.

This fixture therefore keys each row by the EXACT SteelSpec token and records the supplier
designation separately in `source.source_designation`. That is an explicit, reviewed
correspondence supplied by the M66C instruction, not a matcher rule. No alias, suffix or
fuzzy fallback is added, and the supplier spelling is deliberately NOT a catalogue key.

WHAT THIS IS NOT
================
This module is test evidence only. It is not imported by `app/`, it does not modify
`app.engineering_data.section_catalogue.CATALOGUE`, and a `CatalogueMatcher` built from it
declares `catalogue_version = None`. Any artifact produced from it is a source-backed FIXTURE
artifact, never a production-catalogue artifact.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

__all__ = [
    "SUPPLIER_CATALOGUE_TITLE",
    "SUPPLIER_DOCUMENT",
    "SUPPLIER_PAGE",
    "SUPPLIER_RETRIEVED_ON",
    "SUPPLIER_SOURCE_URL",
    "SUPPLIER_SOURCE_TABLE",
    "UC_SUPPLIER_EVIDENCE",
    "fixture_catalogue",
]

SUPPLIER_CATALOGUE_TITLE = "Easysteel Structural Sections"
SUPPLIER_DOCUMENT = "Structural-Steel_V13.02.0621_WEB.pdf"
SUPPLIER_SOURCE_URL = (
    "https://www.easysteel.co.nz/web/assets/Structural-Steel_V13.02.0621_WEB.pdf")
SUPPLIER_PAGE = 20
SUPPLIER_RETRIEVED_ON = "2026-10-20"
SUPPLIER_SOURCE_TABLE = "Universal Columns"


UC_SUPPLIER_EVIDENCE: Mapping[str, Mapping[str, Any]] = {
    # The exact SteelSpec token captured for Sarsfield FABS page 1 mark 001.
    "250UC73": {
        "row": {
            "name": "250UC73",
            "family": "UC",
            "depth": 254.0,
            "flange_width": 254.0,
            "flange_thickness": 14.2,
            "web_thickness": 8.64,
            "weight_per_metre": 72.9,
        },
        "source": {
            "source_kind": "SUPPLIER_CATALOGUE_EVIDENCE",
            "catalogue_title": SUPPLIER_CATALOGUE_TITLE,
            "document": SUPPLIER_DOCUMENT,
            "source_url": SUPPLIER_SOURCE_URL,
            "page": SUPPLIER_PAGE,
            "table": SUPPLIER_SOURCE_TABLE,
            "retrieved_on": SUPPLIER_RETRIEVED_ON,
            "source_designation": "250 × 73 UC",
            "exact_source_values": {
                "depth": "254 mm",
                "flange_width": "254 mm",
                "flange_thickness": "14.2 mm",
                "web_thickness": "8.64 mm",
                "mass": "72.9 kg/m",
            },
            "identity_note": (
                "SteelSpec token 250UC73 is the exact drawing/catalogue identity; the "
                "supplier designation 250 × 73 UC is recorded as source metadata. No alias "
                "or fuzzy matcher rule is introduced."
            ),
            "fixture_marking": "LOCAL SOURCE-BACKED FIXTURE — NOT THE PRODUCTION CATALOGUE",
        },
    },
    "200UC46.2": {
        "row": {
            "name": "200UC46.2",
            "family": "UC",
            "depth": 203.0,
            "flange_width": 203.0,
            "flange_thickness": 11.0,
            "web_thickness": 7.32,
            "weight_per_metre": 46.2,
        },
        "source": {
            "source_kind": "SUPPLIER_CATALOGUE_EVIDENCE",
            "catalogue_title": SUPPLIER_CATALOGUE_TITLE,
            "document": SUPPLIER_DOCUMENT,
            "source_url": SUPPLIER_SOURCE_URL,
            "page": SUPPLIER_PAGE,
            "table": SUPPLIER_SOURCE_TABLE,
            "retrieved_on": SUPPLIER_RETRIEVED_ON,
            "source_designation": "200 × 46 UC",
            "exact_source_values": {
                "depth": "203 mm",
                "flange_width": "203 mm",
                "flange_thickness": "11 mm",
                "web_thickness": "7.32 mm",
                "mass": "46.2 kg/m",
            },
            "identity_note": (
                "SteelSpec token 200UC46.2 is the exact catalogue identity; the supplier "
                "designation 200 × 46 UC is recorded as source metadata. No alias or fuzzy "
                "matcher rule is introduced. The production-local CATALOGUE row remains "
                "weight-only."
            ),
            "fixture_marking": "LOCAL SOURCE-BACKED FIXTURE — NOT THE PRODUCTION CATALOGUE",
        },
    },
}


def fixture_catalogue() -> dict[str, dict[str, Any]]:
    """The two UC rows for `CatalogueMatcher(catalogue=...)`; detached copies."""
    return {name: dict(entry["row"]) for name, entry in UC_SUPPLIER_EVIDENCE.items()}
