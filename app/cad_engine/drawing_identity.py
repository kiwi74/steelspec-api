"""Canonical drawing identities, legacy aliases and cross-reference checks (M2.1, tasks T1.2 and T1.3).

Why this exists
---------------
The same physical drawing can carry several identifiers today: hash numbers from the drawing
production engine (``SS-DWG-P-<hex>``), run sheets named after the steel run (``SS-MBR-<run>``),
assemblies named after a detail (``SS-ASM-D<n>``), and the package front sheets (``SS-COV-001``).
This module gives each drawing ONE canonical number and keeps every number it has had as an alias,
so a reader can move from one sheet to another and a reference can be checked.

Status of the scheme
--------------------
The M2 plan (task M2-T1.2) makes the numbering scheme Chad's decision: "no canonical identity
change without Chad's approval".  On 23 Nov 2026 Chad asked for M2.1 to be finished ("do these
now ... finish M2.1", having been told it needed his approval of the scheme first), and that is
read as his approval of the scheme AS PROPOSED (``SS-<CLASS>-<NNN>``, the class codes below).  On
30 Nov 2026 Chad confirmed it in chat in so many words ("let's confirm the scheme approval").  His
name and both dates are recorded in ``SCHEME_STATUS``; his authority is still not verified (a named
person's statement in chat, never a ``CONFIRMED`` record).  If that changes, change that one constant
and the scheme's users see it in every mapping this module writes.  Nothing here renames an existing drawing: callers keep emitting their own numbers, and a
canonical number is only shown where a caller asks for it (``--identity-register`` or
``--canonical-ids`` on the pipeline).

Rules (all fail closed)
-----------------------
* a canonical number is ``SS-<CLASS>-<NNN>``: the class code and a sequence within the class;
* the revision is never part of the number (a new revision of a drawing keeps its number);
* a number is never invented from nothing: it is assigned only to a named subject, and the same
  subject always gets the same number back;
* a sequence number is never reused, even if a drawing is later dropped;
* an alias belongs to exactly one drawing; a canonical number may not equal an alias of another
  drawing; an unknown number resolves to nothing (``UnknownDrawing``), never to a guess;
* a cross-reference whose target does not resolve is reported, never dropped.

No evidence status is produced or changed here: an identity says which drawing a number means,
not whether anything on it is established.
"""
from __future__ import annotations

import dataclasses
import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

__all__ = [
    "SCHEME_VERSION",
    "SCHEME_STATUS",
    "CLASS_CODES",
    "LEGACY_PREFIX_CLASSES",
    "class_for_legacy_number",
    "RELATIONS",
    "IdentityError",
    "UnknownDrawing",
    "DrawingIdentity",
    "IdentityRegister",
    "CrossReference",
    "CrossReferenceReport",
    "check_cross_references",
]

SCHEME_VERSION = "ss-id-1"
SCHEME_STATUS = "APPROVED_BY_CHAD_SUNDE_2026-11-23_CONFIRMED_IN_CHAT_2026-11-30_AUTHORITY_NOT_VERIFIED"

#: Class codes from the M2 plan (task M2-T1.2).  GA = arrangement plan (general arrangement).
#: SCH-A (assembly schedule, M2-T4.3) and GEN (design general notes, M2-T5.3) were added after the scheme
#: was approved; Chad has not seen them.
CLASS_CODES = (
    "GA", "ASM", "MBR", "PLT", "CON", "SCH-C", "SCH-M", "SCH-A", "BLT", "COV", "REG", "SUM", "STD", "GEN",
)

#: What a cross-reference may say about its target.
RELATIONS = ("MEMBER", "PART", "ASSEMBLY", "CONNECTION")

_SEQUENCE_DIGITS = 3
_CANONICAL = re.compile(r"^SS-(?P<cls>[A-Z]+(?:-[A-Z]+)?)-(?P<seq>\d{3,})$")


class IdentityError(ValueError):
    """An identity cannot be assigned, or the register is inconsistent."""


class UnknownDrawing(KeyError):
    """A drawing number matches neither a canonical number nor a registered alias."""


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


@dataclasses.dataclass(frozen=True)
class DrawingIdentity:
    canonical_id: str
    class_code: str
    sequence: int
    subject_key: str
    legacy_aliases: tuple[str, ...] = ()

    def as_mapping(self) -> dict[str, Any]:
        return {
            "canonical_id": self.canonical_id,
            "class_code": self.class_code,
            "sequence": self.sequence,
            "subject_key": self.subject_key,
            "legacy_aliases": list(self.legacy_aliases),
            "scheme_version": SCHEME_VERSION,
            "scheme_status": SCHEME_STATUS,
        }


def canonical_number(class_code: str, sequence: int) -> str:
    return f"SS-{class_code}-{sequence:0{_SEQUENCE_DIGITS}d}"


class IdentityRegister:
    """Assigns and remembers canonical numbers for one package.

    Assignment is idempotent: ``assign`` with the same class and subject returns the number it gave
    the first time, and never renumbers anything already assigned.  The register can be written out
    with :meth:`to_mapping` and read back with :meth:`from_mapping`, so numbers stay stable between
    runs (a new drawing takes the next free number in its class).
    """

    def __init__(self) -> None:
        self._by_subject: dict[tuple[str, str], DrawingIdentity] = {}
        self._by_number: dict[str, DrawingIdentity] = {}
        self._next: dict[str, int] = {}

    # ------------------------------------------------------------------ assignment
    def assign(
        self, class_code: str, subject_key: str,
        legacy_aliases: Iterable[str] = (),
    ) -> DrawingIdentity:
        class_code = _text(class_code)
        subject = _text(subject_key)
        if class_code not in CLASS_CODES:
            raise IdentityError(
                f"class code {class_code!r} is not one of {list(CLASS_CODES)}.")
        if not subject:
            raise IdentityError(
                "a subject key is required: a number is never assigned to nothing.")
        aliases = self._clean_aliases(legacy_aliases)

        for (other_class, other_subject), found in self._by_subject.items():
            if other_subject == subject and other_class != class_code:
                raise IdentityError(
                    f"subject {subject!r} already has number {found.canonical_id} in class "
                    f"{other_class}; it cannot also be in class {class_code}.")

        existing = self._by_subject.get((class_code, subject))
        if existing is not None:
            return self._add_aliases(existing, aliases)

        for alias in aliases:
            if alias in self._by_number:
                raise IdentityError(
                    f"alias {alias!r} already belongs to "
                    f"{self._by_number[alias].canonical_id}.")
        # A drawing that already carries a number in canonical form for its own class keeps it
        # (the front sheets, for example), provided nobody else holds it.
        sequence = None
        for alias in aliases:
            match = _CANONICAL.match(alias)
            if match is not None and match.group("cls") == class_code:
                sequence = int(match.group("seq"))
                break
        if sequence is None:
            sequence = self._next.get(class_code, 1)
            # Never take a number another drawing holds, as canonical number or as an alias.
            while canonical_number(class_code, sequence) in self._by_number:
                sequence += 1
        number = canonical_number(class_code, sequence)
        if number in self._by_number:
            raise IdentityError(f"canonical number {number} is already taken.")
        identity = DrawingIdentity(
            number, class_code, sequence, subject, tuple(a for a in aliases if a != number))
        self._by_subject[(class_code, subject)] = identity
        self._by_number[number] = identity
        for alias in identity.legacy_aliases:
            self._by_number[alias] = identity
        self._next[class_code] = max(self._next.get(class_code, 1), sequence + 1)
        return identity

    def _clean_aliases(self, aliases: Iterable[str]) -> tuple[str, ...]:
        out: list[str] = []
        for alias in aliases:
            text = _text(alias)
            if not text:
                raise IdentityError("an alias may not be blank.")
            if text not in out:
                out.append(text)
        return tuple(out)

    def _add_aliases(
        self, identity: DrawingIdentity, aliases: tuple[str, ...],
    ) -> DrawingIdentity:
        new = [a for a in aliases
               if a != identity.canonical_id and a not in identity.legacy_aliases]
        for alias in new:
            owner = self._by_number.get(alias)
            if owner is not None and owner is not identity:
                raise IdentityError(
                    f"alias {alias!r} already belongs to {owner.canonical_id}.")
        if not new:
            return identity
        updated = dataclasses.replace(
            identity, legacy_aliases=identity.legacy_aliases + tuple(new))
        self._by_subject[(identity.class_code, identity.subject_key)] = updated
        self._by_number[updated.canonical_id] = updated
        for alias in updated.legacy_aliases:
            self._by_number[alias] = updated
        return updated

    # ------------------------------------------------------------------ lookup
    def resolve(self, number: str) -> DrawingIdentity:
        """The identity for a canonical number or a legacy alias; unknown numbers raise."""
        found = self._by_number.get(_text(number))
        if found is None:
            raise UnknownDrawing(number)
        return found

    def __contains__(self, number: object) -> bool:
        return _text(number) in self._by_number

    def identities(self) -> list[DrawingIdentity]:
        return sorted(self._by_subject.values(),
                      key=lambda i: (CLASS_CODES.index(i.class_code), i.sequence))

    def __len__(self) -> int:
        return len(self._by_subject)

    # ------------------------------------------------------------------ persistence
    def to_mapping(self) -> dict[str, Any]:
        return {
            "scheme_version": SCHEME_VERSION,
            "scheme_status": SCHEME_STATUS,
            "next_sequence": dict(sorted(self._next.items())),
            "drawings": [i.as_mapping() for i in self.identities()],
        }

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> "IdentityRegister":
        if data.get("scheme_version") != SCHEME_VERSION:
            raise IdentityError(
                f"identity register is scheme {data.get('scheme_version')!r}, "
                f"expected {SCHEME_VERSION!r}.")
        register = cls()
        for row in data.get("drawings") or ():
            class_code = _text(row.get("class_code"))
            if class_code not in CLASS_CODES:
                raise IdentityError(f"class code {class_code!r} is not known.")
            number = _text(row.get("canonical_id"))
            match = _CANONICAL.match(number)
            sequence = row.get("sequence")
            if (match is None or match.group("cls") != class_code
                    or not isinstance(sequence, int) or isinstance(sequence, bool)
                    or int(match.group("seq")) != sequence):
                raise IdentityError(
                    f"canonical number {number!r} does not match its class and sequence.")
            subject = _text(row.get("subject_key"))
            if not subject:
                raise IdentityError(f"{number}: the subject key is missing.")
            if number in register._by_number or (class_code, subject) in register._by_subject:
                raise IdentityError(f"{number}: duplicate entry in the register.")
            aliases = register._clean_aliases(row.get("legacy_aliases") or ())
            for alias in aliases:
                if alias in register._by_number:
                    raise IdentityError(
                        f"alias {alias!r} already belongs to "
                        f"{register._by_number[alias].canonical_id}.")
            identity = DrawingIdentity(number, class_code, sequence, subject, aliases)
            register._by_subject[(class_code, subject)] = identity
            register._by_number[number] = identity
            for alias in aliases:
                register._by_number[alias] = identity
        # A number is never reused: the next sequence is at least one past the highest used and
        # at least what the file says (a dropped drawing leaves its number retired).
        stated = data.get("next_sequence") or {}
        for class_code in CLASS_CODES:
            used = [i.sequence for i in register._by_subject.values()
                    if i.class_code == class_code]
            floor = max(used, default=0) + 1
            if not used and class_code not in stated:
                continue
            declared = stated.get(class_code, floor)
            if not isinstance(declared, int) or isinstance(declared, bool):
                raise IdentityError(f"next_sequence for {class_code} is not a number.")
            register._next[class_code] = max(floor, declared)
        return register


#: The class a legacy drawing number belongs to, by its prefix.  A number with no listed prefix has
#: no class here: it is left without a canonical number rather than guessed.
LEGACY_PREFIX_CLASSES = (
    ("SS-GA-", "GA"), ("SS-ASM-", "ASM"), ("SS-MBR-", "MBR"), ("SS-DWG-P-", "PLT"),
    ("SS-DWG-X-", "CON"), ("SS-SCH-C-", "SCH-C"), ("SS-SCH-M-", "SCH-M"), ("SS-SCH-A-", "SCH-A"), ("SS-BLT-", "BLT"),
    ("SS-COV-", "COV"), ("SS-REG-", "REG"), ("SS-SUM-", "SUM"), ("SS-STD-", "STD"), ("SS-GEN-", "GEN"),
)


def class_for_legacy_number(number: str) -> str | None:
    text = _text(number)
    for prefix, class_code in LEGACY_PREFIX_CLASSES:
        if text.startswith(prefix):
            return class_code
    return None


# ====================================================================== cross-references
@dataclasses.dataclass(frozen=True)
class CrossReference:
    """``source`` refers to ``target`` (both are drawing numbers, canonical or alias)."""

    source: str
    target: str
    relation: str


@dataclasses.dataclass(frozen=True)
class CrossReferenceReport:
    resolved: tuple[tuple[str, str, str], ...]   # (source canonical, target canonical, relation)
    broken: tuple[dict[str, str], ...]

    @property
    def ok(self) -> bool:
        return not self.broken


def check_cross_references(
    register: IdentityRegister, references: Sequence[CrossReference],
    *, members: Iterable[str] | None = None,
) -> CrossReferenceReport:
    """Resolve every reference; report each one that does not.  Nothing is dropped or guessed.

    ``members`` optionally limits the targets to the drawings really in the package: a reference
    to a registered drawing that is not part of this package is broken too.
    """
    in_package: set[str] | None = None
    if members is not None:
        in_package = set()
        for number in members:
            try:
                in_package.add(register.resolve(number).canonical_id)
            except UnknownDrawing:
                continue
    resolved: list[tuple[str, str, str]] = []
    broken: list[dict[str, str]] = []
    for ref in references:
        entry = {"source": _text(ref.source), "target": _text(ref.target),
                 "relation": _text(ref.relation)}
        if entry["relation"] not in RELATIONS:
            broken.append({**entry, "reason": "UNKNOWN_RELATION"})
            continue
        try:
            source = register.resolve(entry["source"])
        except UnknownDrawing:
            broken.append({**entry, "reason": "SOURCE_UNKNOWN"})
            continue
        try:
            target = register.resolve(entry["target"])
        except UnknownDrawing:
            broken.append({**entry, "reason": "TARGET_UNKNOWN"})
            continue
        if source.canonical_id == target.canonical_id:
            broken.append({**entry, "reason": "SELF_REFERENCE"})
            continue
        if in_package is not None and (
                source.canonical_id not in in_package
                or target.canonical_id not in in_package):
            reason = ("SOURCE_NOT_IN_PACKAGE" if source.canonical_id not in in_package
                      else "TARGET_NOT_IN_PACKAGE")
            broken.append({**entry, "reason": reason})
            continue
        resolved.append((source.canonical_id, target.canonical_id, entry["relation"]))
    return CrossReferenceReport(tuple(resolved), tuple(broken))
