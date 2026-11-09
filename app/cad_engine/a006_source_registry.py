"""A006 SOURCE-ROLE REGISTRY AND FAIL-CLOSED GATE.

THE QUESTION THIS MODULE ANSWERS
================================
A006's material facts have, until now, been derived from the very shop drawings they are
meant to be checked against: ASSY supplies the assembly sheet, FABS supplies the member and
plate rows. The original structural set and the architectural construction plans were loaded
but never consulted, and nothing in the codebase distinguished a DESIGN source from a
DRESSER/SUBSTANTIATION document. This module makes that distinction load-bearing:

    a document may CONTRIBUTE TO GENERATION only when it is
      (a) registered here by name,
      (b) matched by its server-recorded content SHA-256 (and its page count), and
      (c) carrying a DESIGN role.

Everything else fails closed. An unregistered document, a hash that does not match the
registered identity, a page count that does not match, or a comparison/reference role is
NEVER admitted to generation. There is no filename lookup, no extension rule, no page-count
guess and no "looks architectural" fallback: identity is the content hash, and the role is
the one a human registered.

THE ROLES (the engineer's own classification, recorded)
=======================================================
    DESIGN_STRUCTURAL       38958_60 Sarsfield Structural drawings.pdf
                            The original engineer's building-consent set. Permitted.
    DESIGN_ARCHITECTURAL    SAR16_construction_A1sheets_160318.pdf (25 pages)
                            SAR16_construction_A3sheets_160318.pdf (58 pages)
                            Both architectural construction-plan sets. Permitted.
                            They are SEPARATE identities with separate page provenance;
                            this module never merges them and never prefers one.
    ASSEMBLY_COMPARISON     ASSY.pdf — shop assembly drawings. Comparison only.
    FABRICATION_COMPARISON  FABS.pdf — shop fabrication drawings. Comparison only.
    GA_REFERENCE            GA.pdf — structural detailing/GA. Reference/comparison only;
                            explicitly NOT the architectural source.
    AMENDMENT_REFERENCE     PFC Connection Detail 30:5:18.pdf — later hand-marked amendment.
                            Reference only; never merged into original design evidence.

WHAT "COMPARISON ONLY" MEANS
============================
A comparison-only document is admitted to the COMPARISON purpose and refused for the
GENERATION purpose. `app.cad_engine.a006_comparison` is the only consumer of comparison
sources, and it cannot return anything to generation. `app.cad_engine.a006_design_generation`
is the only consumer of generation sources. The two purposes are distinct vocabulary here so
that a caller cannot quietly use one as the other.

WHAT THIS MODULE DOES NOT DO
============================
It reads no PDF page, extracts no fact, composes no schedule, resolves no A1/A3 conflict and
scores no confidence. Registration is a fact recorded here; verification against bytes is a
separate, explicit call (`verify_registered_source_bytes`). The gate reports refusals; it
never repairs an identity or substitutes another document.
"""
from __future__ import annotations

import dataclasses
import hashlib
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

__all__ = [
    "AMENDMENT_REFERENCE_SOURCE_ID",
    "A1_ARCHITECTURAL_SOURCE_ID",
    "A3_ARCHITECTURAL_SOURCE_ID",
    "ASSEMBLY_COMPARISON_SOURCE_ID",
    "FABRICATION_COMPARISON_SOURCE_ID",
    "GA_REFERENCE_SOURCE_ID",
    "STRUCTURAL_DESIGN_SOURCE_ID",
    "SOURCE_REGISTRY_SCHEMA",
    "SOURCE_ROLES",
    "SOURCE_ROLE_DESIGN_STRUCTURAL",
    "SOURCE_ROLE_DESIGN_ARCHITECTURAL",
    "SOURCE_ROLE_ASSEMBLY_COMPARISON",
    "SOURCE_ROLE_FABRICATION_COMPARISON",
    "SOURCE_ROLE_GA_REFERENCE",
    "SOURCE_ROLE_AMENDMENT_REFERENCE",
    "DESIGN_SOURCE_ROLES",
    "COMPARISON_ONLY_ROLES",
    "PURPOSE_DESIGN_GENERATION",
    "PURPOSE_COMPARISON",
    "GENERATION_AUTHORITY_DESIGN_SOURCE",
    "GENERATION_AUTHORITY_RECORDED_SOURCE_REPLAY",
    "GENERATION_AUTHORITIES",
    "SOURCE_REFUSED_UNREGISTERED",
    "SOURCE_REFUSED_IDENTITY_REQUIRED",
    "SOURCE_REFUSED_IDENTITY_MISMATCH",
    "SOURCE_REFUSED_PAGE_COUNT_REQUIRED",
    "SOURCE_REFUSED_PAGE_COUNT_MISMATCH",
    "SOURCE_REFUSED_ROLE_PROHIBITED",
    "SOURCE_REFUSED_DUPLICATE_IDENTITY",
    "SOURCE_REFUSED_REGISTRY_INVALID",
    "SOURCE_REFUSED_GATE_BYPASS",
    "SOURCE_REFUSAL_CODES",
    "SourceRoleRefused",
    "RegisteredSource",
    "SourceRegistry",
    "ObservedSource",
    "SourceClassification",
    "DEFAULT_SOURCE_REGISTRY",
    "classify_source",
    "require_source",
    "classify_documents",
    "assert_authority_permitted",
    "assert_registry_does_not_reclassify_known_sources",
    "verify_registered_source_bytes",
    "verify_registered_source_file",
]

SOURCE_REGISTRY_SCHEMA = "steelspec-a006-source-registry-1"

#: The roles a registered source may carry. This is a CLOSED vocabulary: a value outside it
#: is a registry error, never a new category invented by a caller.
SOURCE_ROLE_DESIGN_STRUCTURAL = "DESIGN_STRUCTURAL"
SOURCE_ROLE_DESIGN_ARCHITECTURAL = "DESIGN_ARCHITECTURAL"
SOURCE_ROLE_ASSEMBLY_COMPARISON = "ASSEMBLY_COMPARISON"
SOURCE_ROLE_FABRICATION_COMPARISON = "FABRICATION_COMPARISON"
SOURCE_ROLE_GA_REFERENCE = "GA_REFERENCE"
SOURCE_ROLE_AMENDMENT_REFERENCE = "AMENDMENT_REFERENCE"
SOURCE_ROLES = (
    SOURCE_ROLE_DESIGN_STRUCTURAL,
    SOURCE_ROLE_DESIGN_ARCHITECTURAL,
    SOURCE_ROLE_ASSEMBLY_COMPARISON,
    SOURCE_ROLE_FABRICATION_COMPARISON,
    SOURCE_ROLE_GA_REFERENCE,
    SOURCE_ROLE_AMENDMENT_REFERENCE,
)

#: The ONLY roles that may contribute to a generated schedule.
DESIGN_SOURCE_ROLES = frozenset({
    SOURCE_ROLE_DESIGN_STRUCTURAL,
    SOURCE_ROLE_DESIGN_ARCHITECTURAL,
})

#: The ONLY roles that may be used as comparison evidence. GA and the PFC detail are in this
#: set deliberately: they may corroborate/contradict, never generate.
COMPARISON_ONLY_ROLES = frozenset({
    SOURCE_ROLE_ASSEMBLY_COMPARISON,
    SOURCE_ROLE_FABRICATION_COMPARISON,
    SOURCE_ROLE_GA_REFERENCE,
    SOURCE_ROLE_AMENDMENT_REFERENCE,
})

#: The two purposes ownership is separated by. A source admitted for one is not admitted for
#: the other merely because it is registered.
PURPOSE_DESIGN_GENERATION = "DESIGN_GENERATION"
PURPOSE_COMPARISON = "COMPARISON"
PURPOSES = (PURPOSE_DESIGN_GENERATION, PURPOSE_COMPARISON)

#: The authority a result carries. `DESIGN_SOURCE_GENERATION` is obtainable ONLY from a gate
#: result; the recorded-source replay is the legacy/diagnostic authority and is NOT a design
#: derivation.
GENERATION_AUTHORITY_DESIGN_SOURCE = "DESIGN_SOURCE_GENERATION"
GENERATION_AUTHORITY_RECORDED_SOURCE_REPLAY = "RECORDED_SOURCE_REPLAY"
GENERATION_AUTHORITIES = (
    GENERATION_AUTHORITY_DESIGN_SOURCE,
    GENERATION_AUTHORITY_RECORDED_SOURCE_REPLAY,
)

# ---------------------------------------------------------------- refusal vocabulary
SOURCE_REFUSED_UNREGISTERED = "A006_SOURCE_REFUSED_UNREGISTERED"
SOURCE_REFUSED_IDENTITY_REQUIRED = "A006_SOURCE_REFUSED_IDENTITY_REQUIRED"
SOURCE_REFUSED_IDENTITY_MISMATCH = "A006_SOURCE_REFUSED_IDENTITY_MISMATCH"
SOURCE_REFUSED_PAGE_COUNT_REQUIRED = "A006_SOURCE_REFUSED_PAGE_COUNT_REQUIRED"
SOURCE_REFUSED_PAGE_COUNT_MISMATCH = "A006_SOURCE_REFUSED_PAGE_COUNT_MISMATCH"
SOURCE_REFUSED_ROLE_PROHIBITED = "A006_SOURCE_REFUSED_ROLE_PROHIBITED"
SOURCE_REFUSED_DUPLICATE_IDENTITY = "A006_SOURCE_REFUSED_DUPLICATE_IDENTITY"
SOURCE_REFUSED_REGISTRY_INVALID = "A006_SOURCE_REFUSED_REGISTRY_INVALID"
SOURCE_REFUSED_GATE_BYPASS = "A006_SOURCE_REFUSED_GATE_BYPASS"
SOURCE_REFUSAL_CODES = (
    SOURCE_REFUSED_UNREGISTERED,
    SOURCE_REFUSED_IDENTITY_REQUIRED,
    SOURCE_REFUSED_IDENTITY_MISMATCH,
    SOURCE_REFUSED_PAGE_COUNT_REQUIRED,
    SOURCE_REFUSED_PAGE_COUNT_MISMATCH,
    SOURCE_REFUSED_ROLE_PROHIBITED,
    SOURCE_REFUSED_DUPLICATE_IDENTITY,
    SOURCE_REFUSED_REGISTRY_INVALID,
    SOURCE_REFUSED_GATE_BYPASS,
)

_SHA256 = re.compile(r"[0-9a-f]{64}")


class SourceRoleRefused(ValueError):
    """A document was offered for a purpose its registered role/identity does not permit.

    `code` names the kind of refusal and `statement` states the facts. Nothing is admitted
    when this is raised; the caller may record it as an exclusion and continue with the
    sources that DID pass, but it may never reinterpret the refused source.
    """

    def __init__(self, code: str, statement: str) -> None:
        super().__init__(f"{code}: {statement}")
        self.code = code
        self.statement = statement


def _valid_sha256(value: Any) -> bool:
    return isinstance(value, str) and bool(_SHA256.fullmatch(value))


@dataclasses.dataclass(frozen=True)
class RegisteredSource:
    """ONE source document, registered by the engineer's classification.

    `content_sha256` is the identity. `file_name`, `description` and `peer_set` are
    descriptive and are NEVER used to select or admit a source — a filename can be changed
    on upload, and a description is prose. `peer_set` groups the two architectural sets so a
    conflict between them can be named without merging them.
    """
    source_id: str
    file_name: str
    content_sha256: str
    byte_size: int
    page_count: int
    role: str
    description: str
    peer_set: str | None = None
    revision_label: str | None = None

    def __post_init__(self) -> None:
        if not (isinstance(self.source_id, str) and self.source_id.strip()):
            raise SourceRoleRefused(
                SOURCE_REFUSED_REGISTRY_INVALID,
                "a registered source needs a non-empty source_id.",
            )
        if not (isinstance(self.file_name, str) and self.file_name.strip()):
            raise SourceRoleRefused(
                SOURCE_REFUSED_REGISTRY_INVALID,
                f"{self.source_id}: a registered source needs a non-empty file_name.",
            )
        if not _valid_sha256(self.content_sha256):
            raise SourceRoleRefused(
                SOURCE_REFUSED_REGISTRY_INVALID,
                f"{self.source_id}: content_sha256 must be a lowercase 64-character SHA-256.",
            )
        if (not isinstance(self.byte_size, int) or isinstance(self.byte_size, bool)
                or self.byte_size < 1):
            raise SourceRoleRefused(
                SOURCE_REFUSED_REGISTRY_INVALID,
                f"{self.source_id}: byte_size must be a positive integer.",
            )
        if (not isinstance(self.page_count, int) or isinstance(self.page_count, bool)
                or self.page_count < 1):
            raise SourceRoleRefused(
                SOURCE_REFUSED_REGISTRY_INVALID,
                f"{self.source_id}: page_count must be a positive integer.",
            )
        if self.role not in SOURCE_ROLES:
            raise SourceRoleRefused(
                SOURCE_REFUSED_REGISTRY_INVALID,
                f"{self.source_id}: {self.role!r} is not one of {list(SOURCE_ROLES)}.",
            )

    @property
    def generation_permitted(self) -> bool:
        return self.role in DESIGN_SOURCE_ROLES

    @property
    def comparison_permitted(self) -> bool:
        return self.role in COMPARISON_ONLY_ROLES


@dataclasses.dataclass(frozen=True)
class ObservedSource:
    """What a caller actually holds about a document, before the registry speaks.

    Identity is `content_sha256` (and, when supplied, `source_id`). `file_name` is carried
    for diagnostics only and is not part of the decision. `page_count` is the DOCUMENT ROW's
    count, never a drawing row's attempt count.
    """
    content_sha256: str | None = None
    page_count: int | None = None
    source_id: str | None = None
    document_id: str | None = None
    file_name: str | None = None
    byte_size: int | None = None


@dataclasses.dataclass(frozen=True)
class SourceClassification:
    """The registry's verdict on one observed document, including its refusal when refused."""
    observed: ObservedSource
    source: RegisteredSource | None
    role: str | None
    generation_permitted: bool
    comparison_permitted: bool
    refusal_code: str | None
    statement: str

    @property
    def admitted(self) -> bool:
        return self.refusal_code is None


class SourceRegistry:
    """An immutable registry. Construction refuses duplicate identities.

    A duplicate content hash under two roles would make "which role is this file?" depend on
    lookup order, so it is refused rather than ordered. Two distinct files that happen to
    share bytes are the same file and cannot carry two roles.
    """

    def __init__(self, sources: Sequence[RegisteredSource]) -> None:
        entries = tuple(sources)
        if not entries:
            # An empty registry is not refused: it is simply a registry that admits nothing.
            # Every observation then fails closed as unregistered.
            self.sources = ()
            self._by_id: dict[str, RegisteredSource] = {}
            self._by_hash: dict[str, RegisteredSource] = {}
            return
        by_id: dict[str, RegisteredSource] = {}
        by_hash: dict[str, RegisteredSource] = {}
        for source in entries:
            if not isinstance(source, RegisteredSource):
                raise SourceRoleRefused(
                    SOURCE_REFUSED_REGISTRY_INVALID,
                    "every registry entry must be a RegisteredSource.",
                )
            if source.source_id in by_id:
                raise SourceRoleRefused(
                    SOURCE_REFUSED_REGISTRY_INVALID,
                    f"source_id {source.source_id!r} is registered more than once.",
                )
            if source.content_sha256 in by_hash:
                other = by_hash[source.content_sha256]
                raise SourceRoleRefused(
                    SOURCE_REFUSED_DUPLICATE_IDENTITY,
                    f"{source.file_name!r} and {other.file_name!r} carry the same content "
                    "SHA-256; one file cannot be registered under two roles.",
                )
            by_id[source.source_id] = source
            by_hash[source.content_sha256] = source
        self.sources = entries
        self._by_id = by_id
        self._by_hash = by_hash

    def by_id(self, source_id: str) -> RegisteredSource | None:
        return self._by_id.get(source_id)

    def by_hash(self, content_sha256: str) -> RegisteredSource | None:
        return self._by_hash.get(content_sha256)

    @property
    def design_sources(self) -> tuple[RegisteredSource, ...]:
        return tuple(source for source in self.sources if source.generation_permitted)

    @property
    def comparison_sources(self) -> tuple[RegisteredSource, ...]:
        return tuple(source for source in self.sources if source.comparison_permitted)


def _refused(observed: ObservedSource, code: str, statement: str) -> SourceClassification:
    return SourceClassification(
        observed=observed, source=None, role=None,
        generation_permitted=False, comparison_permitted=False,
        refusal_code=code, statement=statement,
    )


def classify_source(
    observed: ObservedSource,
    *,
    registry: SourceRegistry | None = None,
    purpose: str,
) -> SourceClassification:
    """Classify ONE observed document for ONE purpose, or refuse it. Never raises for identity.

    The identity rules, in order:

      1. At least one of `source_id`/`content_sha256` must be supplied. A filename is not an
         identity and never selects a source.
      2. A named `source_id` must exist in the registry, and its content hash must match the
         observed hash when one was supplied.
      3. An unnamed source is looked up by content hash only.
      4. The observed page count must be supplied and equal the registered count.

    Only then is the role checked against the purpose. A design source is refused for the
    comparison purpose and a comparison/reference source is refused for generation: the
    two purposes cannot be swapped by a caller.
    """
    if not isinstance(observed, ObservedSource):
        raise TypeError("observed must be an ObservedSource.")
    if purpose not in PURPOSES:
        raise ValueError(f"purpose must be one of {list(PURPOSES)} (got {purpose!r}).")
    reg = registry if registry is not None else DEFAULT_SOURCE_REGISTRY

    if not (observed.source_id or observed.content_sha256):
        return _refused(
            observed, SOURCE_REFUSED_IDENTITY_REQUIRED,
            "the document carries neither a registered source_id nor a content SHA-256; a "
            "source is admitted by identity, and a filename, extension or page count is not "
            "one.",
        )

    named: RegisteredSource | None = None
    if observed.source_id is not None:
        named = reg.by_id(observed.source_id)
        if named is None:
            return _refused(
                observed, SOURCE_REFUSED_UNREGISTERED,
                f"source_id {observed.source_id!r} is not registered; only explicitly "
                "registered, identity-verified sources may be classified.",
            )

    by_hash: RegisteredSource | None = None
    if observed.content_sha256 is not None:
        if not _valid_sha256(observed.content_sha256):
            return _refused(
                observed, SOURCE_REFUSED_IDENTITY_MISMATCH,
                "the observed content hash is not a lowercase 64-character SHA-256, so it "
                "cannot identify a registered source.",
            )
        by_hash = reg.by_hash(observed.content_sha256)
        if by_hash is None:
            return _refused(
                observed, SOURCE_REFUSED_UNREGISTERED,
                f"content SHA-256 {observed.content_sha256} is not a registered source; an "
                "unknown document never contributes to generation or comparison.",
            )

    if named is not None and by_hash is not None and named is not by_hash:
        return _refused(
            observed, SOURCE_REFUSED_IDENTITY_MISMATCH,
            f"source_id {named.source_id!r} names {named.file_name!r} but the observed "
            f"content SHA-256 names {by_hash.file_name!r}; the two identities disagree and "
            "neither is chosen here.",
        )

    source = named if named is not None else by_hash
    assert source is not None  # one of the two branches above populated it

    if observed.page_count is None:
        return _refused(
            observed, SOURCE_REFUSED_PAGE_COUNT_REQUIRED,
            f"{source.file_name!r}: the document's own page count is required; page "
            "provenance cannot be verified against a count the source never recorded.",
        )
    if (isinstance(observed.page_count, bool) or not isinstance(observed.page_count, int)
            or observed.page_count != source.page_count):
        return _refused(
            observed, SOURCE_REFUSED_PAGE_COUNT_MISMATCH,
            f"{source.file_name!r} is registered with {source.page_count} page(s); the "
            f"document row states {observed.page_count!r}. A page count is part of the "
            "source identity and is never repaired here.",
        )
    if observed.byte_size is not None and observed.byte_size != source.byte_size:
        return _refused(
            observed, SOURCE_REFUSED_IDENTITY_MISMATCH,
            f"{source.file_name!r} is registered with {source.byte_size} byte(s); the "
            f"document states {observed.byte_size!r}.",
        )

    generation_permitted = (purpose == PURPOSE_DESIGN_GENERATION
                            and source.generation_permitted)
    comparison_permitted = (purpose == PURPOSE_COMPARISON
                            and source.comparison_permitted)
    if purpose == PURPOSE_DESIGN_GENERATION and not source.generation_permitted:
        return SourceClassification(
            observed=observed, source=source, role=source.role,
            generation_permitted=False, comparison_permitted=False,
            refusal_code=SOURCE_REFUSED_ROLE_PROHIBITED,
            statement=(
                f"{source.file_name!r} is registered {source.role}; that document is "
                "comparison/reference material and may never contribute to generation. "
                "Only DESIGN_STRUCTURAL and DESIGN_ARCHITECTURAL sources may."
            ),
        )
    if purpose == PURPOSE_COMPARISON and not source.comparison_permitted:
        return SourceClassification(
            observed=observed, source=source, role=source.role,
            generation_permitted=False, comparison_permitted=False,
            refusal_code=SOURCE_REFUSED_ROLE_PROHIBITED,
            statement=(
                f"{source.file_name!r} is registered {source.role}; a design source is "
                "generation evidence, not comparison evidence, and is not admitted here."
            ),
        )

    return SourceClassification(
        observed=observed, source=source, role=source.role,
        generation_permitted=generation_permitted,
        comparison_permitted=comparison_permitted,
        refusal_code=None,
        statement=(
            f"{source.file_name!r} is registered {source.role} and its identity matches "
            f"(SHA-256 {source.content_sha256}, {source.page_count} pages)."
        ),
    )


def require_source(
    observed: ObservedSource,
    *,
    registry: SourceRegistry | None = None,
    purpose: str,
) -> RegisteredSource:
    """The registered source, or a `SourceRoleRefused` naming the refusal."""
    classification = classify_source(observed, registry=registry, purpose=purpose)
    if classification.refusal_code is not None or classification.source is None:
        raise SourceRoleRefused(
            classification.refusal_code or SOURCE_REFUSED_UNREGISTERED,
            classification.statement,
        )
    return classification.source


def classify_documents(
    documents: Sequence[Any],
    *,
    registry: SourceRegistry | None = None,
    purpose: str,
    observed_of: Any,
) -> tuple[tuple[Any, SourceClassification], tuple[tuple[Any, SourceClassification], ...]]:
    """Split documents into ADMITTED and EXCLUDED for one purpose.

    `observed_of(document)` must return an `ObservedSource`. The split is total: every
    document is in exactly one result, so an exclusion is always visible and never silently
    dropped. Nothing is admitted for a purpose other than the one asked for.
    """
    admitted: list[tuple[Any, SourceClassification]] = []
    excluded: list[tuple[Any, SourceClassification]] = []
    for document in documents:
        observed = observed_of(document)
        classification = classify_source(observed, registry=registry, purpose=purpose)
        if classification.admitted and (
            classification.generation_permitted or classification.comparison_permitted
        ):
            admitted.append((document, classification))
        else:
            excluded.append((document, classification))
    return tuple(admitted), tuple(excluded)


def assert_registry_does_not_reclassify_known_sources(
    registry: SourceRegistry,
    *,
    known: SourceRegistry | None = None,
) -> None:
    """Refuse a caller-supplied registry that reclassifies a REGISTERED source.

    The default registry is the allowlist. The `registry` argument exists so tests can
    supply synthetic design sources; it must not become a way to relabel a known
    comparison/reference document (ASSY, FABS, GA, the PFC amendment) as a design source.
    A custom entry whose content hash is already registered must keep the known source's
    id, role, byte size and page count — its descriptive fields may differ.

    A hash that is not known at all is a new source, and whether it is a genuine design
    document is the human registration decision this module records. Nothing here guesses
    from a filename or inspects bytes.
    """
    if not isinstance(registry, SourceRegistry):
        raise TypeError("registry must be a SourceRegistry.")
    known_registry = known if known is not None else DEFAULT_SOURCE_REGISTRY
    for source in registry.sources:
        original = known_registry.by_hash(source.content_sha256)
        if original is None:
            continue
        if (
            source.source_id != original.source_id
            or source.role != original.role
            or source.byte_size != original.byte_size
            or source.page_count != original.page_count
        ):
            raise SourceRoleRefused(
                SOURCE_REFUSED_ROLE_PROHIBITED,
                f"{source.file_name!r} carries the registered bytes of "
                f"{original.source_id!r} ({original.role}, {original.byte_size} bytes, "
                f"{original.page_count} pages), but a custom registry offers it as "
                f"{source.role!r} ({source.source_id!r}, {source.byte_size} bytes, "
                f"{source.page_count} pages). A registered source's identity and role are "
                "not a caller's to change; comparison/reference material cannot be "
                "reclassified into a design source.",
            )


def assert_authority_permitted(authority: str, *, boundary: str) -> None:
    """Refuse a design-source authority claim made outside this package's gate.

    `assembly_schedule_for_project` and `assembly_schedule_for_scope` compose from EVERY
    recorded document. They are diagnostic/replay boundaries. A caller that asks them for
    design-source authority is refused here, before any composition, so the gate cannot be
    bypassed by entering through the older entry point.
    """
    if authority == GENERATION_AUTHORITY_DESIGN_SOURCE:
        raise SourceRoleRefused(
            SOURCE_REFUSED_GATE_BYPASS,
            f"{boundary} composes from every recorded document and cannot carry "
            "DESIGN_SOURCE_GENERATION authority. Design-source generation is available only "
            "through app.cad_engine.a006_design_generation, which admits only registered, "
            "identity-verified design sources.",
        )
    if authority not in GENERATION_AUTHORITIES:
        raise SourceRoleRefused(
            SOURCE_REFUSED_GATE_BYPASS,
            f"{boundary} was asked for unknown authority {authority!r}; the known "
            f"authorities are {list(GENERATION_AUTHORITIES)}.",
        )


def verify_registered_source_bytes(source_id: str, data: bytes) -> bool:
    """Whether `data` is exactly the registered bytes of `source_id`.

    Size and SHA-256 are both checked. A registry entry with no matching source_id returns
    False rather than raising: this is a verification query, and "not registered" cannot
    verify anything.
    """
    source = DEFAULT_SOURCE_REGISTRY.by_id(source_id)
    if source is None or not isinstance(data, (bytes, bytearray)):
        return False
    if len(data) != source.byte_size:
        return False
    return hashlib.sha256(bytes(data)).hexdigest() == source.content_sha256


def verify_registered_source_file(source_id: str, path: str | Path) -> bool:
    """Whether the file at `path` is exactly the registered bytes of `source_id`."""
    try:
        data = Path(path).read_bytes()
    except OSError:
        return False
    return verify_registered_source_bytes(source_id, data)


# ======================================================================================
# THE REGISTRY — the engineer's classifications, recorded with verified file identities.
#
# Hashes, byte sizes and page counts were read from the source files themselves. They are
# recorded here so that a document row claiming one of these identities can be matched
# without trusting its filename, storage path or upload order.
# ======================================================================================
STRUCTURAL_DESIGN_SOURCE_ID = "a006-design-structural-38958"
A1_ARCHITECTURAL_SOURCE_ID = "a006-design-architectural-a1-160318"
A3_ARCHITECTURAL_SOURCE_ID = "a006-design-architectural-a3-160318"
ASSEMBLY_COMPARISON_SOURCE_ID = "a006-comparison-assy"
FABRICATION_COMPARISON_SOURCE_ID = "a006-comparison-fabs"
GA_REFERENCE_SOURCE_ID = "a006-reference-ga"
AMENDMENT_REFERENCE_SOURCE_ID = "a006-reference-pfc-connection-detail"

DEFAULT_SOURCE_REGISTRY = SourceRegistry((
    RegisteredSource(
        source_id=STRUCTURAL_DESIGN_SOURCE_ID,
        file_name="38958_60 Sarsfield Structural drawings.pdf",
        content_sha256="2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7",
        byte_size=11715155,
        page_count=13,
        role=SOURCE_ROLE_DESIGN_STRUCTURAL,
        description=(
            "Original engineer's building-consent structural set (MSC Consulting Group), "
            "S100-S105, S301, S302, S303, S401, S402. Design source for A006."
        ),
        revision_label="BUILDING CONSENT SET (MIXED S-REVISIONS)",
    ),
    RegisteredSource(
        source_id=A1_ARCHITECTURAL_SOURCE_ID,
        file_name="SAR16_construction_A1sheets_160318.pdf",
        content_sha256="f932c9681af5247aab9ce710bbb7e5b5717c871662f808fb7ede4a19d14ef1e0",
        byte_size=5531300,
        page_count=25,
        role=SOURCE_ROLE_DESIGN_ARCHITECTURAL,
        description=(
            "Architectural construction-plan set A1 (ArchiCAD, Studio John Irving "
            "Architects). Permitted design source; separate identity and page provenance."
        ),
        peer_set="SAR16_ARCHITECTURAL",
        revision_label="160318",
    ),
    RegisteredSource(
        source_id=A3_ARCHITECTURAL_SOURCE_ID,
        file_name="SAR16_construction_A3sheets_160318.pdf",
        content_sha256="ddc5619860165dbff77e6738f08813fe05b834a6eb498cb93ccb99a29e01d1e1",
        byte_size=9257647,
        page_count=58,
        role=SOURCE_ROLE_DESIGN_ARCHITECTURAL,
        description=(
            "Architectural construction-plan set A3 (ArchiCAD, Studio John Irving "
            "Architects). Permitted design source; separate identity and page provenance. "
            "Never merged with A1 or preferred over it."
        ),
        peer_set="SAR16_ARCHITECTURAL",
        revision_label="160318",
    ),
    RegisteredSource(
        source_id=ASSEMBLY_COMPARISON_SOURCE_ID,
        file_name="ASSY.pdf",
        content_sha256="ae5a9891062d1553b4157cc0c7f183886ff5ff386b838ad54de397a58ee93c14",
        byte_size=112785,
        page_count=7,
        role=SOURCE_ROLE_ASSEMBLY_COMPARISON,
        description=(
            "Shop assembly drawings, rev 2. Draughtsman output; comparison only. No member "
            "mark, section, length, quantity or membership may enter generation from it."
        ),
        revision_label="2",
    ),
    RegisteredSource(
        source_id=FABRICATION_COMPARISON_SOURCE_ID,
        file_name="FABS.pdf",
        content_sha256="cd301684f04c6f4b67d90c0571006e9759d4393f6eda65ec131bf3953b5beb7a",
        byte_size=543854,
        page_count=51,
        role=SOURCE_ROLE_FABRICATION_COMPARISON,
        description=(
            "Shop fabrication drawings/material lists, rev 2. Draughtsman output; "
            "comparison only. No fabrication fact may enter generation from it."
        ),
        revision_label="2",
    ),
    RegisteredSource(
        source_id=GA_REFERENCE_SOURCE_ID,
        file_name="GA.pdf",
        content_sha256="d3d11114b05e9cb741cd2c80022cfa4d22201256022c62448943abf4739ed11f",
        byte_size=376686,
        page_count=11,
        role=SOURCE_ROLE_GA_REFERENCE,
        description=(
            "Structural detailing/GA set (Structural Detailing Services), rev 2. Reference "
            "and comparison only; explicitly NOT the architectural source."
        ),
        revision_label="2",
    ),
    RegisteredSource(
        source_id=AMENDMENT_REFERENCE_SOURCE_ID,
        file_name="PFC Connection Detail 30:5:18.pdf",
        content_sha256="1a0b49620e20e46641d348333f00e021a6d96027d69ee7209d78160beca58d1a",
        byte_size=178595,
        page_count=1,
        role=SOURCE_ROLE_AMENDMENT_REFERENCE,
        description=(
            "Hand-marked PFC connection detail, '#38958 MSC markup 30/5/18'. A later "
            "amendment/reference, never merged into original design evidence."
        ),
        revision_label="30/5/18 MARKUP",
    ),
))
