"""Proposals for plate holes and welds, read from ONE printed plan detail (M2.3, item 6).

Nothing here is a fact and nothing here is supplied to a drawing by itself.

* A proposal is built only from the printed text of the items of a ``PlanDetail`` (the MDS plan,
  never a shop drawing) that a person points at.  Every number in it is parsed out of that text.
* A hole count and a hole diameter must both be PRINTED (for example "4/Ø22" or "4 HOLES" with
  "Ø22").  A bolt designation or count (2/M16) is never read as a hole count, and the standard
  hole table (R1) is never used here.
* Which printed chain runs along the plate's length and which along its width is the person's
  statement; the chains are used exactly as printed, and ``build_hole_rows`` later refuses them
  unless they sum to the plate's own dimensions.
* A weld proposal needs a printed type and a printed size.  A side is read only from the words
  ARROW SIDE, OTHER SIDE or BOTH SIDES.  A location or a length the person supplies is accepted
  only if it appears word for word (a number: as a number) in the detail's printed text.
* A proposal becomes a ``SuppliedHoleDetail`` or a weld record only through ``supply`` or
  ``record`` with a NAMED confirmer and an ISO date.  The name is recorded as stated; authority
  is not verified, so the result is never called a fact.
* Anything that cannot be read is a ``Refusal`` that lists every reason.  Nothing is guessed.
"""
from __future__ import annotations

import dataclasses
import datetime
import re
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.hole_schedule import SuppliedHoleDetail
from app.cad_engine.plate_hole_detail import PlateHoleDetail

__all__ = [
    "HoleProposal",
    "Refusal",
    "STATUS_PROPOSED",
    "WeldProposal",
    "propose_hole_detail",
    "propose_weld_record",
    "supplied_details",
]

STATUS_PROPOSED = "PROPOSED FROM THE PRINTED DETAIL; NOT CONFIRMED"

_DIA = r"[ØøΦ⌀]\s*(\d+(?:\.\d+)?)"
_COMBINED = re.compile(rf"(\d+)\s*(?:[/xX×]|\bno\.?)\s*{_DIA}")
_COUNT = re.compile(r"(\d+)\s*(?:no\.?\s*)?holes?\b", re.I)
_DIAMETER = re.compile(rf"{_DIA}|(\d+(?:\.\d+)?)\s*(?:mm\s*)?(?:dia\b|diameter\b)", re.I)
_WELD_SIZE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(?:mm\s*)?(?:continuous\s+)?(?:fillet\b|CFW\b|FW\b)", re.I)
_SIDES = (("BOTH SIDES", "BOTH"), ("ARROW SIDE", "ARROW"), ("OTHER SIDE", "OTHER"))


@dataclasses.dataclass(frozen=True)
class Refusal:
    """Why a proposal could not be made.  Every reason is listed."""

    what: str
    reasons: tuple[str, ...]


def _iso(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        datetime.date.fromisoformat(value.strip())
    except ValueError:
        return None
    return value.strip()


def _name(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _item(detail: Any, index: Any, kind: str, label: str, reasons: list[str]) -> Any:
    items = list(getattr(detail, "items", None) or ())
    if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(items):
        reasons.append(f"{label}: NO SUCH ITEM IN THE DETAIL")
        return None
    item = items[index]
    if getattr(item, "kind", None) != kind:
        reasons.append(f"{label}: ITEM {index} IS NOT A {kind.upper()} ITEM")
        return None
    return item


def _chain(item: Any, label: str, reasons: list[str]) -> tuple[float, ...] | None:
    value = getattr(item, "value", None) if item is not None else None
    if item is None:
        return None
    if (not isinstance(value, (list, tuple)) or not value
            or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not v > 0
                   for v in value)):
        reasons.append(f"{label}: NOT A CHAIN OF POSITIVE PRINTED DIMENSIONS")
        return None
    return tuple(float(v) for v in value)


def _source(detail: Any, reasons: list[str]) -> str | None:
    sheet = _name(getattr(detail, "sheet", None))
    if sheet is None:
        reasons.append("THE DETAIL NAMES NO SHEET, SO THERE IS NO SOURCE DRAWING")
    return sheet


def _where(detail: Any) -> str:
    title = _name(getattr(detail, "title", None))
    page = getattr(detail, "page_index", None)
    pdf = f" (PDF PAGE {page + 1})" if isinstance(page, int) and not isinstance(page, bool) else ""
    return f"DETAIL {getattr(detail, 'detail_id', '?')}" + (f" {title}" if title else "") + pdf


@dataclasses.dataclass(frozen=True)
class HoleProposal:
    part_id: str
    detail: PlateHoleDetail
    printed: tuple[str, ...]
    status: str = STATUS_PROPOSED

    def supply(self, confirmed_by: Any, confirmed_on: Any) -> SuppliedHoleDetail:
        """The only way to a ``SuppliedHoleDetail``: a named person and an ISO date."""
        name, when = _name(confirmed_by), _iso(confirmed_on)
        if name is None or when is None:
            raise ValueError("A HOLE PROPOSAL IS SUPPLIED ONLY WITH A NAMED CONFIRMER AND AN "
                             "ISO DATE (YYYY-MM-DD)")
        return SuppliedHoleDetail(self.detail, name, when)


@dataclasses.dataclass(frozen=True)
class WeldProposal:
    source: str
    weld_type: str
    size_mm: float
    side: str | None
    location: str | None
    length_mm: float | None
    printed: tuple[str, ...]
    status: str = STATUS_PROPOSED

    def record(self, confirmed_by: Any, confirmed_on: Any) -> dict[str, Any]:
        """The only way to a weld record: a named person and an ISO date."""
        name, when = _name(confirmed_by), _iso(confirmed_on)
        if name is None or when is None:
            raise ValueError("A WELD PROPOSAL BECOMES A RECORD ONLY WITH A NAMED CONFIRMER AND "
                             "AN ISO DATE (YYYY-MM-DD)")
        record: dict[str, Any] = {
            "type": self.weld_type, "size_mm": self.size_mm,
            "verbatim": self.printed[0], "source": self.source,
            "confirmed_by": name, "confirmed_on": when,
        }
        if self.side:
            record["side"] = self.side
        if self.location:
            record["location"] = self.location
        if self.length_mm:
            record["length_mm"] = self.length_mm
        return record


def propose_hole_detail(
    detail: Any, part_id: str, *, hole_note_item: int, length_chain_item: int,
    width_chain_item: int,
) -> HoleProposal | Refusal:
    """Propose a ``PlateHoleDetail`` from one printed detail.

    ``hole_note_item`` is a note whose printed text gives the hole count and diameter;
    the two chain items are dimension items, the first run along the plate's length.
    """
    reasons: list[str] = []
    if not _name(part_id):
        reasons.append("NO PART NAMED")
    sheet = _source(detail, reasons)
    note = _item(detail, hole_note_item, "note", "HOLE NOTE", reasons)
    along_length = _chain(_item(detail, length_chain_item, "dimension", "LENGTH CHAIN", reasons),
                          "LENGTH CHAIN", reasons)
    along_width = _chain(_item(detail, width_chain_item, "dimension", "WIDTH CHAIN", reasons),
                         "WIDTH CHAIN", reasons)
    if (length_chain_item == width_chain_item and isinstance(length_chain_item, int)
            and not isinstance(length_chain_item, bool)):
        reasons.append("THE LENGTH CHAIN AND THE WIDTH CHAIN ARE THE SAME ITEM")
    count = diameter = None
    text = ""
    if note is not None:
        text = str(getattr(note, "text", ""))
        counts, diameters = set(), set()
        for m in _COMBINED.finditer(text):
            counts.add(int(m.group(1)))
            diameters.add(float(m.group(2)))
        for m in _DIAMETER.finditer(text):
            diameters.add(float(m.group(1) or m.group(2)))
        # a diameter's digits are not a count ("Ø22 HOLES" is not 22 holes)
        for m in _COUNT.finditer(_DIAMETER.sub(" ", text)):
            counts.add(int(m.group(1)))
        if len(counts) > 1:
            reasons.append("THE NOTE PRINTS MORE THAN ONE HOLE COUNT")
        elif not counts or 0 in counts:
            reasons.append("HOLE COUNT NOT PRINTED (A BOLT COUNT IS NOT A HOLE COUNT)")
        else:
            count = next(iter(counts))
        if len(diameters) > 1:
            reasons.append("THE NOTE PRINTS MORE THAN ONE HOLE DIAMETER")
        elif not diameters or 0.0 in diameters:
            reasons.append("HOLE DIAMETER NOT PRINTED (THE STANDARD HOLE TABLE IS NOT USED HERE)")
        else:
            diameter = next(iter(diameters))
    if reasons or sheet is None or count is None or diameter is None:
        return Refusal("HOLE DETAIL", tuple(reasons))
    detail_out = PlateHoleDetail(
        quantity=count, diameter_mm=diameter, chain_along_length_mm=along_length,
        chain_along_width_mm=along_width, source_drawing=sheet, source_page=None,
        source_note=f"{_where(detail)}; PRINTED NOTE \"{text}\"; "
                    "CHAIN AXES ASSIGNED BY THE PERSON WHO PICKED THEM",
        datum_origin=None, competing_dimensions_mm=())
    printed = (text, " ".join(str(getattr(detail.items[length_chain_item], "text", ""))
                              .split()), " ".join(str(getattr(detail.items[width_chain_item],
                                                              "text", "")).split()))
    return HoleProposal(part_id.strip(), detail_out, printed)


def _numbers(text: str) -> set[float]:
    return {float(v) for v in re.findall(r"(?<![\d.])\d+(?:\.\d+)?", text)}


def propose_weld_record(
    detail: Any, *, weld_note_item: int, location: str | None = None,
    length_mm: float | None = None,
) -> WeldProposal | Refusal:
    """Propose a weld record from one printed weld note of one detail.

    A printed type and size are required.  ``location`` and ``length_mm`` are the person's
    reading and are kept only when they appear word for word in the detail's printed text.
    """
    reasons: list[str] = []
    source = _source(detail, reasons)
    note = _item(detail, weld_note_item, "note", "WELD NOTE", reasons)
    text = " ".join(str(getattr(note, "text", "")).split()) if note is not None else ""
    size = None
    if note is not None:
        found = {float(m.group(1)) for m in _WELD_SIZE.finditer(text)}
        if len(found) > 1:
            reasons.append("THE NOTE PRINTS MORE THAN ONE WELD SIZE")
        elif not found or 0.0 in found:
            reasons.append("WELD TYPE AND SIZE NOT PRINTED (ONLY A FILLET WITH A SIZE IS READ)")
        else:
            size = next(iter(found))
    upper = text.upper()
    sides = {value for words, value in _SIDES if words in upper}
    side = next(iter(sides)) if len(sides) == 1 else None
    every = " ".join(" ".join(str(getattr(i, "text", "")).split())
                     for i in getattr(detail, "items", None) or ()).upper()
    place = None
    if location is not None:
        wanted = " ".join(str(location).split()).upper()
        if not wanted or wanted not in every:
            reasons.append("THE LOCATION IS NOT PRINTED IN THIS DETAIL, WORD FOR WORD")
        else:
            place = " ".join(str(location).split())
    length = None
    if length_mm is not None:
        if (isinstance(length_mm, bool) or not isinstance(length_mm, (int, float))
                or not length_mm > 0 or float(length_mm) not in _numbers(every)):
            reasons.append("THE LENGTH IS NOT A POSITIVE NUMBER PRINTED IN THIS DETAIL")
        else:
            length = float(length_mm)
    if reasons or source is None or size is None:
        return Refusal("WELD RECORD", tuple(reasons))
    return WeldProposal(f"{source} {_where(detail)}", "fillet", size, side, place, length,
                        (text,))


def supplied_details(
    proposals: Sequence[HoleProposal],
    confirmations: Mapping[str, tuple[Any, Any]],
) -> tuple[dict[str, SuppliedHoleDetail], tuple[str, ...]]:
    """Supply the proposals that have a confirmation; list the rest as unconfirmed."""
    supplied: dict[str, SuppliedHoleDetail] = {}
    unconfirmed: list[str] = []
    for proposal in proposals:
        pair = confirmations.get(proposal.part_id)
        try:
            supplied[proposal.part_id] = proposal.supply(*pair)  # type: ignore[misc]
        except (TypeError, ValueError):
            unconfirmed.append(proposal.part_id)
    return supplied, tuple(unconfirmed)
