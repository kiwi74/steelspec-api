"""J63E1 — HUMAN-RECORDED MEMBER SECTION IDENTITY: the record, its rules, and its projection.

WHAT THIS IS
============
One immutable record of a human's decision about ONE member's section identity, and one pure
function that applies those decisions to the member rows a project reconstruction hands the
pipeline. Nothing here performs I/O, reads a database, calls a matcher, builds geometry or
decides anything: it is the vocabulary and the arithmetic.

THE FOUR KINDS, AND WHAT EACH HONESTLY IS
=========================================
    RESOLVED_DOCUMENT  a reviewer read the identity from an AUTHORITATIVE DOCUMENT, which is
                       named (document + page). Provenance label: HUMAN_REVIEWED.
    RESOLVED_HUMAN     a reviewer determined the identity themselves, with no document.
                       Provenance label: HUMAN_SUPPLEMENTED. This is a HUMAN DECISION and is
                       displayed as one — never as independent authoritative verification.
    UNRESOLVED         no valid identity could be established. Records the condition; names
                       no catalogue section.
    REJECTED           an identity was refused. Records the refusal; names no catalogue
                       section.

A RESOLVED row always names an existing catalogue section — the database's foreign key
enforces it — so an identity here is a real section or nothing. Nothing in this module
invents a section, invents a catalogue row, or resolves a suffix fallback.

THE PROJECTION PRESERVES THE DRAWING'S OWN TOKEN
================================================
`project_section_identities` returns NEW member-row mappings: for a mark with a RESOLVED
decision it replaces only `section_name` (the field the adapter consumes); every other field
is copied unchanged, and the ORIGINAL extracted token is never touched — it stays where the
pipeline put it (`section_name_raw` on the persisted row) and, verbatim, on the decision
record itself (`drawing_token`). Inputs are never mutated.

M66F — MEMBER SCOPE, EXPLICIT SUPERSESSION AND CATALOGUE BINDING
================================================================
A version-2 decision names one `steel_members.id`, not merely a mark. It carries the source
drawing/document/revision it was made against, a DECISION-LOCAL `decision_sequence`, an
explicit `supersedes_decision_id`, and a `catalogue_binding` (name, family, geometry, weight,
catalogue version and a sha256 digest). The decision-local sequence is what permits a
correction without inventing a J22 review revision. A version-1 row remains readable and is
never rewritten; it applies by mark exactly as J63E1 did. The pure helpers below also refuse an
ambiguous governing history, a cross-member/non-governing/cyclic supersession, and a catalogue
row whose binding no longer matches.
"""
from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

__all__ = [
    "DECISION_RESOLVED_DOCUMENT",
    "DECISION_RESOLVED_HUMAN",
    "DECISION_UNRESOLVED",
    "DECISION_REJECTED",
    "DECISION_KINDS",
    "RESOLVED_KINDS",
    "DECISION_PROVENANCE",
    "PROVENANCE_NONE",
    "DECISION_CONTRACT_VERSION_LEGACY",
    "DECISION_CONTRACT_VERSION_SCOPED",
    "CATALOGUE_GEOMETRY_FIELDS",
    "FAMILY_REQUIRED_GEOMETRY",
    "SECTION_IDENTITY_REFUSED_TOKEN_MISMATCH",
    "SECTION_IDENTITY_REFUSED_DRAWING_MISMATCH",
    "SECTION_IDENTITY_REFUSED_CATALOGUE_CHANGED",
    "SECTION_IDENTITY_REFUSED_CATALOGUE_UNAVAILABLE",
    "SECTION_IDENTITY_REFUSED_AMBIGUOUS_DECISION",
    "MemberSectionDecision",
    "SectionIdentityRefused",
    "validate_decision_values",
    "validate_scoped_decision",
    "validate_supersession",
    "governing_decisions",
    "governing_decision_for",
    "catalogue_geometry_missing",
    "catalogue_binding",
    "catalogue_binding_digest",
    "catalogue_binding_matches",
    "project_section_identities",
    "decisions_from_rows",
]

#: The closed vocabulary of decisions. It is closed on purpose: a fifth kind has to be
#: declared in the migration's CHECK constraint as well as here, so the two cannot disagree.
DECISION_RESOLVED_DOCUMENT = "RESOLVED_DOCUMENT"
DECISION_RESOLVED_HUMAN = "RESOLVED_HUMAN"
DECISION_UNRESOLVED = "UNRESOLVED"
DECISION_REJECTED = "REJECTED"
DECISION_KINDS = (
    DECISION_RESOLVED_DOCUMENT, DECISION_RESOLVED_HUMAN, DECISION_UNRESOLVED, DECISION_REJECTED,
)
RESOLVED_KINDS = (DECISION_RESOLVED_DOCUMENT, DECISION_RESOLVED_HUMAN)

#: M66F — the decision contract a row was written under. Version 1 is the original
#: mark-scoped J63E1 record; version 2 is the member-scoped, catalogue-bound record. A
#: legacy row stays readable and is never rewritten; NEW rows are version 2. The database
#: CHECK in the M66F migration uses the same number to require the new scope fields only
#: for the new contract, so an already-recorded legacy row cannot block the migration.
DECISION_CONTRACT_VERSION_LEGACY = 1
DECISION_CONTRACT_VERSION_SCOPED = 2

#: The catalogue row fields a binding records. `None` is included when the row holds it:
#: "the field is absent" and "the field is empty" are different catalogue facts.
CATALOGUE_GEOMETRY_FIELDS = (
    "depth", "flange_width", "flange_thickness", "web_thickness",
    "width", "thickness", "outside_diameter", "leg_size",
)

#: The fields each family's builder requires. This mirrors
#: `app.cad_engine.sections` (PROFILE_REQUIRED_FIELDS / HOLLOW_RECT_REQUIRED_FIELDS /
#: PLATE_REQUIRED_FIELDS / EA_REQUIRED_FIELDS) and is pinned to it by a test, so the
#: decision layer cannot drift from the CAD admission layer. A family absent here has no
#: geometry builder and may not receive a resolved, catalogue-bound decision.
FAMILY_REQUIRED_GEOMETRY: Mapping[str, tuple[str, ...]] = {
    "UB": ("depth", "flange_width", "flange_thickness", "web_thickness"),
    "UC": ("depth", "flange_width", "flange_thickness", "web_thickness"),
    "PFC": ("depth", "flange_width", "flange_thickness", "web_thickness"),
    "SHS": ("width", "thickness"),
    "RHS": ("width", "depth", "thickness"),
    "PL": ("width", "thickness"),
    "FL": ("width", "thickness"),
    "FLAT": ("width", "thickness"),
    "EA": ("width", "thickness"),
}

SECTION_IDENTITY_REFUSED_TOKEN_MISMATCH = "SECTION_IDENTITY_REFUSED_TOKEN_MISMATCH"
SECTION_IDENTITY_REFUSED_DRAWING_MISMATCH = "SECTION_IDENTITY_REFUSED_DRAWING_MISMATCH"
SECTION_IDENTITY_REFUSED_CATALOGUE_CHANGED = "SECTION_IDENTITY_REFUSED_CATALOGUE_CHANGED"
SECTION_IDENTITY_REFUSED_CATALOGUE_UNAVAILABLE = \
    "SECTION_IDENTITY_REFUSED_CATALOGUE_UNAVAILABLE"
SECTION_IDENTITY_REFUSED_AMBIGUOUS_DECISION = \
    "SECTION_IDENTITY_REFUSED_AMBIGUOUS_DECISION"


class SectionIdentityRefused(ValueError):
    """A scoped decision that cannot be applied to the member it names.

    The code is one of the SECTION_IDENTITY_REFUSED_* constants. The message states the
    fact; the caller maps it to its own refusal vocabulary. A decision is never silently
    skipped when its scope or catalogue binding no longer holds.
    """

    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code
        self.detail = detail

#: The provenance label each kind carries, in the EXISTING 7V vocabulary (`HUMAN_REVIEWED` /
#: `HUMAN_SUPPLEMENTED`). No new label is invented, and an unresolved or rejected decision
#: carries none — there is no value to own.
PROVENANCE_NONE = None
DECISION_PROVENANCE: Mapping[str, str | None] = {
    DECISION_RESOLVED_DOCUMENT: "HUMAN_REVIEWED",
    DECISION_RESOLVED_HUMAN: "HUMAN_SUPPLEMENTED",
    DECISION_UNRESOLVED: PROVENANCE_NONE,
    DECISION_REJECTED: PROVENANCE_NONE,
}


@dataclasses.dataclass(frozen=True)
class MemberSectionDecision:
    """One recorded decision, exactly as the database holds it.

    `drawing_token` is the drawing's own string, VERBATIM. `resolved_section_name` is set only
    for a resolved kind and is a real catalogue section name. `reviewer` and `recorded_at` are
    server-controlled; this type neither reads nor invents them."""
    member_mark: str
    drawing_token: str
    decision_kind: str
    rationale: str
    review_revision: int
    reviewer: str
    resolved_section_name: str | None = None
    evidence_document_id: str | None = None
    evidence_page: int | None = None
    decision_id: str | None = None
    recorded_at: str | None = None
    #: M66F — the exact persisted `steel_members.id` this decision addresses. None is the
    #: legacy, mark-scoped J63E1 record; it is readable history and is never written again.
    member_id: str | None = None
    #: The source lineage inspected when the decision was recorded. `source_document_id` is
    #: the drawing's document when the drawing states one; `source_drawing_revision` is the
    #: drawing row's own revision label (for example "2"), never the workflow revision.
    source_drawing_id: str | None = None
    source_document_id: str | None = None
    source_drawing_revision: str | None = None
    #: M66F — decision-local ordering. This is what makes a correction possible without
    #: inventing or advancing a J22 workflow revision. It is not a workflow revision.
    decision_sequence: int = 1
    supersedes_decision_id: str | None = None
    catalogue_binding: Mapping[str, Any] | None = None
    decision_contract_version: int = DECISION_CONTRACT_VERSION_LEGACY
    project_id: str | None = None

    @property
    def resolved(self) -> bool:
        """True exactly when this decision names a catalogue identity."""
        return self.decision_kind in RESOLVED_KINDS

    @property
    def provenance(self) -> str | None:
        """The 7V provenance label this decision's identity carries, or None."""
        return DECISION_PROVENANCE.get(self.decision_kind)

    @property
    def scoped(self) -> bool:
        """True when this decision addresses one persisted member, not only a mark."""
        return self.member_id is not None

    @property
    def binding_digest(self) -> str | None:
        """The catalogue digest the decision recorded, or None for a legacy/unresolved row."""
        if not isinstance(self.catalogue_binding, Mapping):
            return None
        digest = self.catalogue_binding.get("digest")
        return digest if isinstance(digest, str) and digest else None

    @property
    def active_key(self) -> tuple[str, int]:
        """The identity a reader uses to mark a decision IN FORCE.

        A scoped decision is ordered by `(member_id, decision_sequence)`. A legacy decision
        falls back to `(member_mark, review_revision)`, which is exactly the old rule.
        """
        if self.member_id is not None:
            return self.member_id, self.decision_sequence
        return self.member_mark, self.review_revision


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def validate_decision_values(
    *,
    decision_kind: Any,
    rationale: Any,
    resolved_section_name: Any,
    evidence_document_id: Any,
    evidence_page: Any,
    member_mark: Any,
    drawing_token: Any,
    member_id: Any = None,
    source_drawing_id: Any = None,
    source_document_id: Any = None,
    source_drawing_revision: Any = None,
    decision_sequence: Any = None,
    supersedes_decision_id: Any = None,
    catalogue_binding: Any = None,
    decision_contract_version: Any = DECISION_CONTRACT_VERSION_LEGACY,
) -> None:
    """Refuse a decision that does not hold together. Raises ValueError, stating why.

    These are the SHAPE rules only — the same ones the table's CHECK constraints state — so a
    caller that skips the database still cannot plant a contradictory record. Whether the named
    section exists, and whether the document belongs to the project, are separate questions
    answered by different authorities (the catalogue, and authorization).
    """
    if decision_kind not in DECISION_KINDS:
        raise ValueError(
            f"decision_kind must be one of {list(DECISION_KINDS)} (got {decision_kind!r})."
        )
    if _text(member_mark) is None:
        raise ValueError("member_mark must be a non-empty string.")
    if _text(drawing_token) is None:
        raise ValueError("drawing_token must be a non-empty string.")
    if _text(rationale) is None:
        raise ValueError(
            "rationale must be a non-empty string; an unexplained decision is not recordable."
        )
    name = _text(resolved_section_name)
    document = _text(evidence_document_id)
    if decision_kind in RESOLVED_KINDS:
        if name is None:
            raise ValueError(
                f"a {decision_kind} decision must name a catalogue section "
                "(resolved_section_name)."
            )
    elif name is not None:
        raise ValueError(
            f"a {decision_kind} decision names no catalogue section; resolved_section_name "
            "must be absent."
        )
    if decision_kind == DECISION_RESOLVED_DOCUMENT:
        if document is None:
            raise ValueError(
                "a RESOLVED_DOCUMENT decision must name the source document it was read from."
            )
        if isinstance(evidence_page, bool) or not isinstance(evidence_page, int) \
                or evidence_page < 1:
            raise ValueError(
                f"a RESOLVED_DOCUMENT decision must name a positive page "
                f"(got evidence_page={evidence_page!r})."
            )
    else:
        if document is not None or evidence_page is not None:
            raise ValueError(
                f"a {decision_kind} decision carries no document reference; "
                "evidence_document_id and evidence_page must be absent."
            )

    # ---- M66F scoped-contract shape rules. Legacy version-1 calls are unchanged: the new
    # fields are optional there, because an already-recorded J63E1 row is never rewritten.
    if decision_contract_version not in (
            DECISION_CONTRACT_VERSION_LEGACY, DECISION_CONTRACT_VERSION_SCOPED):
        raise ValueError(
            f"decision_contract_version must be {DECISION_CONTRACT_VERSION_LEGACY} or "
            f"{DECISION_CONTRACT_VERSION_SCOPED} (got {decision_contract_version!r}).")
    if decision_sequence is not None:
        if isinstance(decision_sequence, bool) or not isinstance(decision_sequence, int) \
                or decision_sequence < 1:
            raise ValueError(
                f"decision_sequence must be a whole number of at least 1 "
                f"(got {decision_sequence!r}).")
    if member_id is not None and _text(member_id) is None:
        raise ValueError("member_id must be a non-empty string when supplied.")
    if source_drawing_id is not None and _text(source_drawing_id) is None:
        raise ValueError("source_drawing_id must be a non-empty string when supplied.")
    if source_document_id is not None and _text(source_document_id) is None:
        raise ValueError("source_document_id must be a non-empty string when supplied.")
    if source_drawing_revision is not None and _text(source_drawing_revision) is None:
        raise ValueError(
            "source_drawing_revision must be a non-empty string when supplied.")
    if supersedes_decision_id is not None and _text(supersedes_decision_id) is None:
        raise ValueError(
            "supersedes_decision_id must be a non-empty string when supplied.")
    if catalogue_binding is not None:
        if not isinstance(catalogue_binding, Mapping):
            raise ValueError("catalogue_binding must be a mapping when supplied.")
        if _text(catalogue_binding.get("name")) is None:
            raise ValueError("catalogue_binding must name the catalogue section.")
        if _text(catalogue_binding.get("family")) is None:
            raise ValueError("catalogue_binding must name the catalogue family.")
        digest = catalogue_binding.get("digest")
        if not isinstance(digest, str) or len(digest) != 64 \
                or any(c not in "0123456789abcdef" for c in digest.lower()):
            raise ValueError(
                "catalogue_binding.digest must be a 64-character hexadecimal digest.")
    if decision_kind in RESOLVED_KINDS:
        if decision_contract_version == DECISION_CONTRACT_VERSION_SCOPED:
            if _text(member_id) is None:
                raise ValueError(
                    "a version-2 resolved decision must name the persisted member_id.")
            if _text(source_drawing_id) is None:
                raise ValueError(
                    "a version-2 resolved decision must name its source_drawing_id.")
            if catalogue_binding is None:
                raise ValueError(
                    "a version-2 resolved decision must record its catalogue_binding.")
    elif catalogue_binding is not None:
        raise ValueError(
            f"a {decision_kind} decision names no catalogue section; catalogue_binding "
            "must be absent.")


# --------------------------------------------------------------------------------------
# M66F — catalogue binding, governing selection and supersession. Pure functions over
# plain records; no I/O, no database, no matcher construction.
# --------------------------------------------------------------------------------------
def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def catalogue_geometry_missing(row: Mapping[str, Any]) -> tuple[str, ...]:
    """The geometry fields this catalogue row's family still lacks, or ().

    A family with no builder is refused with `("family",)`: a resolved identity whose
    section cannot be built is not a geometry-bearing identity. The CAD layer remains the
    authority on how the fields are used; this only refuses to bind a decision to a row
    that cannot reach it.
    """
    family = row.get("family")
    if not isinstance(family, str) or family not in FAMILY_REQUIRED_GEOMETRY:
        return ("family",)
    return tuple(
        field for field in FAMILY_REQUIRED_GEOMETRY[family]
        if row.get(field) is None
    )


def catalogue_binding(
    row: Mapping[str, Any],
    *,
    reference_identity: Any = None,
    catalogue_version: Any = None,
) -> dict[str, Any]:
    """The exact catalogue data a decision used, with a deterministic digest.

    The digest covers the section name, family, every geometry field (present as None when
    the row holds None), the weight and the declared catalogue version. It deliberately does
    NOT cover the whole reference table: an unrelated section changing does not invalidate
    this decision. The matcher's reference identity is carried as context but is not part of
    the row digest; the row values themselves are what the decision was made against.
    """
    geometry = {field: row.get(field) for field in CATALOGUE_GEOMETRY_FIELDS}
    payload = {
        "name": row.get("name"),
        "family": row.get("family"),
        "geometry": geometry,
        "weight_per_metre": row.get("weight_per_metre"),
        "catalogue_version": catalogue_version,
    }
    digest = hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()
    binding = dict(payload)
    binding["digest"] = digest
    if reference_identity is not None:
        if dataclasses.is_dataclass(reference_identity):
            reference_identity = dataclasses.asdict(reference_identity)
        elif hasattr(reference_identity, "__dict__"):
            reference_identity = dict(vars(reference_identity))
        if isinstance(reference_identity, Mapping):
            binding["reference_identity"] = dict(reference_identity)
    return binding


def catalogue_binding_digest(binding: Any) -> str | None:
    """The digest a stored binding carries, or None when it is not a valid binding."""
    if not isinstance(binding, Mapping):
        return None
    digest = binding.get("digest")
    if not isinstance(digest, str) or len(digest) != 64:
        return None
    if any(c not in "0123456789abcdef" for c in digest.lower()):
        return None
    return digest


def catalogue_binding_matches(
    binding: Any,
    row: Mapping[str, Any],
    *,
    catalogue_version: Any = None,
) -> bool:
    """Whether `binding` is the binding this exact catalogue row produces now."""
    recorded = catalogue_binding_digest(binding)
    if recorded is None:
        return False
    current = catalogue_binding(row, catalogue_version=catalogue_version)
    return recorded == current["digest"]


def _decision_order(decision: MemberSectionDecision) -> tuple[int, int, str]:
    return (
        decision.decision_sequence,
        decision.review_revision,
        decision.recorded_at or "",
    )


def governing_decisions(
    decisions: Iterable[MemberSectionDecision],
) -> tuple[dict[str, MemberSectionDecision], dict[str, MemberSectionDecision]]:
    """The governing decision per scoped member and per legacy mark.

    Returns `(by_member_id, by_mark)`. A scoped decision is ordered by decision_sequence
    first, then by review_revision and recorded_at; a legacy decision (member_id None) is
    ordered by the old rule, review_revision then recorded_at. Two decisions with the same
    full ordering key are AMBIGUOUS and are refused rather than silently picking one.
    """
    by_member: dict[str, MemberSectionDecision] = {}
    by_mark: dict[str, MemberSectionDecision] = {}
    for decision in decisions:
        target = by_member if decision.member_id is not None else by_mark
        key = decision.member_id if decision.member_id is not None else decision.member_mark
        prior = target.get(key)
        if prior is None:
            target[key] = decision
            continue
        if _decision_order(decision) == _decision_order(prior):
            raise SectionIdentityRefused(
                SECTION_IDENTITY_REFUSED_AMBIGUOUS_DECISION,
                f"two decisions for {key!r} have the same ordering key "
                f"({_decision_order(decision)}); which one governs is not recorded.")
        if _decision_order(decision) > _decision_order(prior):
            target[key] = decision
    return by_member, by_mark


def governing_decision_for(
    decisions: Iterable[MemberSectionDecision],
    *,
    member_id: str | None,
    member_mark: str,
) -> MemberSectionDecision | None:
    by_member, by_mark = governing_decisions(decisions)
    if member_id is not None and member_id in by_member:
        return by_member[member_id]
    return by_mark.get(member_mark)


def validate_scoped_decision(
    *,
    project_id: str,
    member_row: Mapping[str, Any],
    member_id: str,
    member_mark: str,
    drawing_token: str,
    source_drawing_id: str | None,
    source_document_id: str | None,
    source_drawing_revision: str | None,
    requested_drawing_revision: str | None,
) -> None:
    """Refuse a decision that does not address the exact persisted member it names.

    The route calls this BEFORE any write. It checks the row's own identity, its raw source
    token and its drawing lineage; the route separately checks that the drawing belongs to
    the project and that the decision's evidence document is project-owned.
    """
    if member_row.get("id") != member_id:
        raise ValueError(
            f"member_id {member_id!r} does not name the supplied steel_members row "
            f"({member_row.get('id')!r}).")
    if member_row.get("project_id") not in (None, project_id):
        raise ValueError(
            f"member {member_id!r} belongs to project {member_row.get('project_id')!r}, not "
            f"{project_id!r}.")
    if member_row.get("mark") != member_mark:
        raise ValueError(
            f"member {member_id!r} carries mark {member_row.get('mark')!r}, not "
            f"{member_mark!r}.")
    raw_token = member_row.get("section_name_raw")
    if not isinstance(raw_token, str) or not raw_token.strip():
        raise ValueError(
            f"member {member_id!r} records no raw source section token; a decision cannot "
            "be scoped to a token that was never captured.")
    if raw_token.strip() != drawing_token.strip():
        raise ValueError(
            f"member {member_id!r} records raw source token {raw_token!r}, not "
            f"{drawing_token!r}; a decision never re-spells the drawing's token.")
    row_drawing = member_row.get("source_drawing_id")
    if not isinstance(row_drawing, str) or not row_drawing.strip():
        raise ValueError(
            f"member {member_id!r} records no source drawing lineage; a decision cannot be "
            "scoped to a drawing it cannot name.")
    if source_drawing_id is None or source_drawing_id.strip() != row_drawing.strip():
        raise ValueError(
            f"source drawing {source_drawing_id!r} does not match this member's recorded "
            f"source drawing {row_drawing!r}.")
    if requested_drawing_revision is not None:
        if source_drawing_revision is None:
            raise ValueError(
                "the source drawing states no revision, so a requested drawing revision "
                "cannot be validated.")
        if requested_drawing_revision.strip() != source_drawing_revision.strip():
            raise ValueError(
                f"the source drawing is revision {source_drawing_revision!r}, not "
                f"{requested_drawing_revision!r}.")


def validate_supersession(
    *,
    new_decision: MemberSectionDecision,
    existing: Sequence[MemberSectionDecision],
) -> None:
    """Refuse a supersession that is not the one legitimate next correction.

    Rules: the named prior decision must exist in this project; it must address the same
    member (a legacy prior must carry the same mark); it must be the CURRENT governing
    decision; the new sequence must be exactly prior + 1; and no decision may already
    supersede the prior. A cycle in the stored chain is refused rather than followed.
    """
    if not new_decision.supersedes_decision_id:
        return
    by_id = {
        decision.decision_id: decision for decision in existing
        if decision.decision_id is not None
    }
    prior = by_id.get(new_decision.supersedes_decision_id)
    if prior is None:
        raise ValueError(
            f"superseded decision {new_decision.supersedes_decision_id!r} is not recorded "
            "for this project.")
    if prior.project_id not in (None, new_decision.project_id):
        raise ValueError(
            f"superseded decision {prior.decision_id!r} belongs to another project.")
    if prior.member_id is not None:
        if new_decision.member_id != prior.member_id:
            raise ValueError(
                f"a decision for member {new_decision.member_id!r} cannot supersede a "
                f"decision for member {prior.member_id!r}.")
    elif prior.member_mark != new_decision.member_mark:
        raise ValueError(
            f"a decision for mark {new_decision.member_mark!r} cannot supersede a legacy "
            f"decision for mark {prior.member_mark!r}.")
    by_member, by_mark = governing_decisions(existing)
    governing = by_member.get(new_decision.member_id) if new_decision.member_id else None
    if governing is None:
        governing = by_mark.get(new_decision.member_mark)
    if governing is None or governing.decision_id != prior.decision_id:
        raise ValueError(
            f"decision {prior.decision_id!r} is not the governing decision for "
            f"{new_decision.member_id or new_decision.member_mark!r}; a correction "
            "supersedes the current decision, never an older unrelated one.")
    if new_decision.decision_sequence != prior.decision_sequence + 1:
        raise ValueError(
            f"a correction of decision {prior.decision_id!r} must carry sequence "
            f"{prior.decision_sequence + 1}, not {new_decision.decision_sequence}.")
    # Walk the stored chain. A cycle is a malformed history; it is refused, never followed.
    seen: set[str] = set()
    cursor = prior
    while cursor is not None and cursor.supersedes_decision_id:
        if cursor.decision_id in seen:
            raise ValueError("the stored supersession chain contains a cycle.")
        seen.add(cursor.decision_id)
        next_id = cursor.supersedes_decision_id
        cursor = by_id.get(next_id)
        if cursor is None:
            raise ValueError(
                f"the stored supersession chain names unknown prior {next_id!r}.")
    if cursor is not None and cursor.decision_id in seen:
        raise ValueError("the stored supersession chain contains a cycle.")
    if any(
        decision.supersedes_decision_id == prior.decision_id for decision in existing
    ):
        raise ValueError(
            f"decision {prior.decision_id!r} has already been superseded.")


def project_section_identities(
    member_rows: Mapping[str, Mapping[str, Any]],
    decisions: Iterable[MemberSectionDecision],
    *,
    catalogue_binding_verifier: Any = None,
    require_scope: bool = False,
) -> tuple[dict[str, dict[str, Any]], tuple[MemberSectionDecision, ...]]:
    """Apply RESOLVED decisions to a member-row mapping, returning NEW rows and the applied set.

    `member_rows` is the mapping a reconstruction reads (mark -> the member row the pipeline
    persisted). A SCOPED decision (member_id present) applies ONLY to the row whose own `id`
    equals it; a legacy decision (member_id None) applies by mark, exactly as J63E1 did. This
    is what makes a decision for one of two same-mark rows unable to resolve the other.

    For a resolved decision, ONLY `section_name` is replaced — with the catalogue identity
    the human recorded — and every other field is copied verbatim. The decision's own id,
    sequence and catalogue binding are added to the row so downstream verification can say
    which decision produced the section. A mark with no decision, or with an UNRESOLVED /
    REJECTED decision, is copied UNCHANGED: an unresolved decision does not resolve anything.

    `catalogue_binding_verifier`, when supplied, is called with each applied decision BEFORE
    the row is changed; it raises `SectionIdentityRefused` when the catalogue data no longer
    matches. `require_scope` refuses to apply a legacy (unscoped) decision, which a caller
    that requires the M66F contract uses for its own surfaces.

    Inputs are never mutated: every returned row is a fresh dict.
    """
    governing_by_member, governing_by_mark = governing_decisions(decisions)
    applied: list[MemberSectionDecision] = []

    projected: dict[str, dict[str, Any]] = {}
    for mark, row in member_rows.items():
        new_row = copy.deepcopy(dict(row))
        decision = None
        if isinstance(row.get("id"), str) and row["id"] in governing_by_member:
            decision = governing_by_member[row["id"]]
        elif mark in governing_by_mark:
            decision = governing_by_mark[mark]
            if require_scope:
                raise SectionIdentityRefused(
                    SECTION_IDENTITY_REFUSED_AMBIGUOUS_DECISION,
                    f"the governing decision for mark {mark!r} is legacy and names no "
                    "persisted member_id; a scoped surface cannot apply it.")
        if decision is not None and decision.scoped:
            if row.get("id") != decision.member_id:
                # A scoped decision for another row of the same mark is never applied here.
                decision = None
        if decision is not None and decision.resolved:
            if catalogue_binding_verifier is not None:
                catalogue_binding_verifier(decision)
            new_row["section_name"] = decision.resolved_section_name
            new_row["section_decision_id"] = decision.decision_id
            new_row["section_decision_sequence"] = decision.decision_sequence
            new_row["section_decision_binding"] = (
                copy.deepcopy(dict(decision.catalogue_binding))
                if isinstance(decision.catalogue_binding, Mapping) else None
            )
            new_row["member_id"] = decision.member_id
            applied.append(decision)
        projected[mark] = new_row
    return projected, tuple(applied)


def decisions_from_rows(rows: Sequence[Mapping[str, Any]]) -> tuple[MemberSectionDecision, ...]:
    """The recorded rows as decision records, in the order given.

    A row missing a field the record requires is REFUSED rather than filled in — a stored row
    this module cannot describe is a fault to surface, not to paper over."""
    decisions: list[MemberSectionDecision] = []
    for row in rows:
        binding = row.get("catalogue_binding")
        if isinstance(binding, str) and binding.strip():
            try:
                binding = json.loads(binding)
            except (TypeError, ValueError):
                # A stored binding this reader cannot decode is a fault to surface, not to
                # paper over with None (which would read as the legacy contract).
                raise ValueError(
                    f"decision {row.get('id')!r} carries a catalogue_binding that is not "
                    "valid JSON.")
        decisions.append(
            MemberSectionDecision(
                member_mark=row["member_mark"],
                drawing_token=row["drawing_token"],
                decision_kind=row["decision_kind"],
                rationale=row["rationale"],
                review_revision=row["review_revision"],
                reviewer=row["reviewer"],
                resolved_section_name=row.get("resolved_section_name"),
                evidence_document_id=row.get("evidence_document_id"),
                evidence_page=row.get("evidence_page"),
                decision_id=row.get("id"),
                recorded_at=row.get("recorded_at"),
                member_id=row.get("member_id"),
                source_drawing_id=row.get("source_drawing_id"),
                source_document_id=row.get("source_document_id"),
                source_drawing_revision=row.get("source_drawing_revision"),
                decision_sequence=row.get("decision_sequence") or 1,
                supersedes_decision_id=row.get("supersedes_decision_id"),
                catalogue_binding=binding if isinstance(binding, Mapping) else None,
                decision_contract_version=(
                    row.get("decision_contract_version")
                    or DECISION_CONTRACT_VERSION_LEGACY),
                project_id=row.get("project_id"),
            )
        )
    return tuple(decisions)
