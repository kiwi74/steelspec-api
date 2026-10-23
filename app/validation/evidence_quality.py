"""EVIDENCE QUALITY AT THE TRUST BOUNDARY — is a captured value one the DRAWING supports?

WHAT THIS IS
============
The one pure, read-only seam that answers, for a value the vision model recorded:

    "has anyone compared this recording against the drawing it came from, and what did
     the comparison find?"

using the repository's EXISTING accuracy vocabulary — `AGREES` / `DISAGREES` /
`UNRESOLVED` / `NOT_IN_CAPTURE` (`app/accuracy/scorecard.py`) — plus ONE state that
vocabulary does not have: `NOT_EVALUATED`, meaning nobody has compared this value at all.
It reads a recorded page reading and a set of RECORDED SOURCE EXPECTATIONS and reports the
match; it writes nothing, calls no model, reads no database and touches no network.

NOT_EVALUATED IS THE WHOLE POINT
================================
A missing value is NOT agreement. A value nobody has checked is NOT agreement either.
`NOT_EVALUATED` is the fail-closed answer for any (document, page, detail reference, field)
with no recorded expectation — the value is a raw extraction observation, never a fact the
source is known to support. Only `AGREES` means the drawing and the reading were compared
and matched.

WHAT IT IS NOT
==============
  * NOT a second status vocabulary. The four comparison outcomes are `scorecard.py`'s own,
    imported, never restated. `NOT_EVALUATED` is declared here because the scorecard has no
    such state and inventing one in its module would change a contract others pin.
  * NOT a source of expectations. Expectations are RECORDED per document by a human who read
    the drawing; this module only compares. A drawing whose values nobody recorded is
    `NOT_EVALUATED` — which is the honest answer, not a defect to be papered over.
  * NOT a "verified" flag. A field this module reports `AGREES` is one recorded comparison
    that matched; it is not a claim that the whole connection is correct.

WHY THE IDENTITY IS CONTENT, AND WHY THAT IS SAFE
=================================================
A source expectation is a statement about ONE drawing. Binding it by project name, file name
or drawing number would let it leak onto another project's sheet. So a set of expectations is
bound to `reading_identity(pages)` — a digest of the RECORDED READING's own content
(page numbers, drawing numbers, revisions, and the raw members/connections). Two projects
whose readings differ cannot match; a Sarsfield expectation can therefore never apply to
another project's drawing. The J61 identity a production registry entry would additionally
carry is `(project_id, content_sha256)`; `SourceExpectationSet.project_id` is that scope,
optional, and a set scoped to a project matches only inside it.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from app.accuracy.scorecard import (
    AGREES,
    DISAGREES,
    NOT_IN_CAPTURE,
    UNRESOLVED,
    ExpectationOutcome,
    SourceExpectation,
    evaluate,
)

__all__ = [
    "AGREES", "DISAGREES", "UNRESOLVED", "NOT_IN_CAPTURE", "NOT_EVALUATED",
    "EVIDENCE_STATUSES", "UNVERIFIED_STATUSES", "COMPARED_STATUSES",
    "FIELD_BOLT_SIZES", "FIELD_BOLT_GRADE", "FIELD_PLATE_THICKNESS", "FIELD_CONNECTION_CONTENT",
    "FIELD_WELD_REQUIREMENT",
    "FIELD_BOLT_GROUP", "FIELD_ASSEMBLY_REFERENCE", "EVIDENCE_FIELDS",
    "ADDRESS_CONNECTION_DETAIL", "ADDRESS_MEMBER_MARK", "ADDRESS_KINDS", "field_address_kind",
    "fields_at",
    "REASON_NONE", "REASON_NO_EXPECTATION_SET", "REASON_ADDRESS_NOT_RECORDED",
    "REASON_IDENTITY_MISSING", "REASON_WRONG_FIELD_KIND", "REASON_EVIDENCE_UNAVAILABLE", "REASONS",
    "UNAVAILABLE_EVIDENCE",
    "REQUIRED_EVIDENCE_FIELDS", "SourceExpectationSet", "EvidenceQuality", "NO_EVIDENCE",
    "reading_identity", "resolve_set", "assess", "qualification", "qualification_text",
    "unverified", "blocks_automation",
    "blocking_findings", "blocking_findings_for",
]

#: The one state the scorecard's vocabulary does not have: nobody has compared this value.
NOT_EVALUATED = "NOT_EVALUATED"

#: The closed set of outcomes this layer reports. AGREES is the ONLY one that means the
#: drawing and the reading were compared and matched.
EVIDENCE_STATUSES = (AGREES, DISAGREES, UNRESOLVED, NOT_IN_CAPTURE, NOT_EVALUATED)
#: The outcomes that were actually produced by a comparison (i.e. not NOT_EVALUATED).
COMPARED_STATUSES = (AGREES, DISAGREES, UNRESOLVED, NOT_IN_CAPTURE)
#: Every outcome except AGREES. A value in one of these must never be presented as a fact
#: the source is known to support.
UNVERIFIED_STATUSES = (DISAGREES, NOT_IN_CAPTURE, UNRESOLVED, NOT_EVALUATED)

#: The reading fields a comparison can address. These are CONNECTION-scoped values, addressed
#: by a connection's detail reference, EXCEPT `FIELD_ASSEMBLY_REFERENCE`, which is a member
#: row's own field addressed by its mark (the same shapes `app/accuracy/sarsfield_set.py`
#: compares and the report renders).
FIELD_BOLT_SIZES = "bolt_sizes"
FIELD_BOLT_GRADE = "bolt_grade"
FIELD_PLATE_THICKNESS = "plate_thickness"
FIELD_CONNECTION_CONTENT = "connection_content"
FIELD_BOLT_GROUP = "bolt_group"
FIELD_ASSEMBLY_REFERENCE = "assembly_reference"
#: STAGE 6B — the weld a source states at a CONNECTION, compared against the weld the reading
#: recorded for it. It is a CONNECTION field: a weld entry lives INSIDE a connection's own
#: `welds[]`, so its association with that connection is explicit in the capture and is not
#: inferred from proximity. Drawing-wide defaults ("ALL WELDS 6 mm FWAR UNO") are NOT expressed
#: here — they are requirements about a DRAWING, not about a connection, and promoting one into a
#: per-connection row would invent an association.
FIELD_WELD_REQUIREMENT = "weld_requirement"
EVIDENCE_FIELDS = (
    FIELD_BOLT_SIZES, FIELD_BOLT_GRADE, FIELD_PLATE_THICKNESS, FIELD_CONNECTION_CONTENT,
    FIELD_WELD_REQUIREMENT, FIELD_BOLT_GROUP, FIELD_ASSEMBLY_REFERENCE,
)

#: The two KINDS of address an expectation can be stated at. A connection's value is addressed
#: by its `(page, detail_reference)`; a member's value is addressed by its `(page, mark)`. The
#: two are both plain strings and are stored in the SAME `SourceExpectation.mark`, so without
#: this declaration a lookup cannot tell them apart — a member's expectation would answer a
#: connection's question whenever the two happened to spell the same string.
ADDRESS_CONNECTION_DETAIL = "CONNECTION_DETAIL"
ADDRESS_MEMBER_MARK = "MEMBER_MARK"
ADDRESS_KINDS = (ADDRESS_CONNECTION_DETAIL, ADDRESS_MEMBER_MARK)

#: Which kind of address each assessed field is stated at. DECLARED here — never inferred from
#: the shape of a reference, a page's contents or a resemblance to a member mark. Deciding by
#: resemblance is precisely the guess this map removes, so an unlisted field has NO kind and
#: every lookup for it fails closed.
_FIELD_ADDRESS_KIND = {
    FIELD_BOLT_SIZES: ADDRESS_CONNECTION_DETAIL,
    FIELD_BOLT_GRADE: ADDRESS_CONNECTION_DETAIL,
    FIELD_PLATE_THICKNESS: ADDRESS_CONNECTION_DETAIL,
    FIELD_CONNECTION_CONTENT: ADDRESS_CONNECTION_DETAIL,
    FIELD_WELD_REQUIREMENT: ADDRESS_CONNECTION_DETAIL,
    FIELD_BOLT_GROUP: ADDRESS_MEMBER_MARK,
    FIELD_ASSEMBLY_REFERENCE: ADDRESS_MEMBER_MARK,
}


def field_address_kind(field: str) -> str | None:
    """The declared kind of address `field` is stated at, or None when it is not assessed."""
    return _FIELD_ADDRESS_KIND.get(field)


#: STAGE 4F — WHY a lookup produced NOT_EVALUATED. A DIAGNOSTIC alongside the status, never a
#: status of its own and never a claim about the engineering value: the five outcomes are
#: unchanged, and a reason is attached ONLY to a failed lookup. Each reason is derived from a fact
#: the object carries — never from the shape of a string and never from a guessed cause.
REASON_NONE = ""                        # a compared outcome: there is no failure to explain
REASON_NO_EXPECTATION_SET = "NO_EXPECTATION_SET"      # no set resolved for this READING
REASON_ADDRESS_NOT_RECORDED = "ADDRESS_NOT_RECORDED"  # a set resolved; nothing matches this address
REASON_IDENTITY_MISSING = "IDENTITY_MISSING"          # the page or reference needed is absent
REASON_WRONG_FIELD_KIND = "WRONG_FIELD_KIND"          # the field is declared for another address kind
#: The reading could not be READ at all — a store or lookup failure. Distinct from
#: NO_EXPECTATION_SET, which requires that the reading WAS read and no set matched it: an
#: unavailable store establishes nothing about expectations, so it must never be reported as one.
REASON_EVIDENCE_UNAVAILABLE = "EVIDENCE_UNAVAILABLE"
REASONS = (
    REASON_NONE, REASON_NO_EXPECTATION_SET, REASON_ADDRESS_NOT_RECORDED, REASON_IDENTITY_MISSING,
    REASON_WRONG_FIELD_KIND, REASON_EVIDENCE_UNAVAILABLE,
)


def fields_at(address_kind: str) -> tuple[str, ...]:
    """Every assessed field DECLARED at `address_kind`, in `EVIDENCE_FIELDS` order.

    A caller that holds one kind of address uses this to state exactly the fields that address can
    carry, rather than asking about fields it has no business resolving — a CONNECTION card names
    the connection fields, a MEMBER row names the member fields, and neither reports the other's
    as a gap in its own evidence.
    """
    return tuple(field for field in EVIDENCE_FIELDS if _FIELD_ADDRESS_KIND.get(field) == address_kind)

#: The evidence fields the EXISTING safety contract already requires a human to own (7V's
#: `plate`, matched by this layer's `FIELD_PLATE_THICKNESS`). A KNOWN disagreement blocks
#: automation for ANY field; a mere gap (`NOT_IN_CAPTURE`) blocks only inside this set, so
#: this layer tightens the existing gate and never loosens it.
REQUIRED_EVIDENCE_FIELDS = (FIELD_PLATE_THICKNESS,)

#: The display qualification for each outcome that is NOT an agreement. AGREES — and an
#: unevaluated field — carries no label (an unevaluated field is simply unqualified).
_QUALIFICATION = {
    AGREES: "SOURCE AGREES",
    DISAGREES: "SOURCE DISAGREES",
    NOT_IN_CAPTURE: "NOT IN CAPTURE",
    UNRESOLVED: "SOURCE DOES NOT FIX",
    NOT_EVALUATED: "NOT COMPARED",
}

#: What each outcome MEANS, in one sentence, for a reviewer. Composed here — one copy — so the
#: HTML and the JSON cannot describe the same status two different ways, and so a surface never
#: has to interpret a status it was handed. Each sentence states what was ESTABLISHED and, just
#: as importantly, what was NOT: an agreement is not correctness, a gap is not an absent feature,
#: and an unevaluated value is not verified.
_QUALIFICATION_TEXT = {
    AGREES: "The recorded comparison of this value against the source matched. This is one "
            "comparison that agreed — it is not a guarantee of engineering correctness.",
    DISAGREES: "The recorded comparison CONTRADICTS the value the extraction recorded. The "
               "drawing and the reading do not agree, and neither has been preferred.",
    NOT_IN_CAPTURE: "The source expectation for this value is not represented in the capture. "
                    "The feature itself is NOT claimed to be absent — only that the capture does "
                    "not carry it.",
    UNRESOLVED: "The available evidence does not establish this value — the source does not fix "
                "it, or the recordings cannot be reconciled.",
    NOT_EVALUATED: "There is no applicable recorded comparison for this value. It is unverified: "
                   "nobody has compared it against the source.",
}


def reading_identity(pages: Sequence[Mapping[str, Any]] | None) -> str:
    """The content identity of ONE recorded reading — what the pages SAY, and nothing else.

    Only the reading's own content is digested: each page's number, drawing number, revision,
    parse flag and its raw members/connections. Diagnostic fields (stop reason, response
    excerpt, response shape, source region) are deliberately EXCLUDED, so a re-run that
    records the same reading keeps the same identity.
    """
    canonical = [
        {
            "page_number": page.get("page_number"),
            "drawing_number": page.get("drawing_number"),
            "revision": page.get("revision"),
            "parse_failed": bool(page.get("parse_failed", False)),
            "raw_members": page.get("raw_members") or [],
            "raw_connections": page.get("raw_connections") or [],
        }
        for page in (pages or ())
        if isinstance(page, Mapping)
    ]
    blob = json.dumps(canonical, sort_keys=True, separators=(",", ":"), default=str)
    return "sha256:" + hashlib.sha256(blob.encode("utf-8")).hexdigest()


@dataclasses.dataclass(frozen=True)
class SourceExpectationSet:
    """The values a human recorded for ONE drawing, bound to that drawing's reading.

    `identity` is `reading_identity` of the captured reading the expectations were recorded
    against. `project_id`, when set, narrows the binding to one project; when None the set is
    content-addressed only. `resolver_factory` builds the scorecard resolver for a page list
    (the seam connection-scoped fields are answered through); `matcher` is the scorecard's
    optional catalogue matcher.
    """
    identity: str
    expectations: tuple[SourceExpectation, ...]
    resolver_factory: Callable[[Sequence[Mapping[str, Any]]], Callable] | None = None
    matcher: Any = None
    #: STAGE 5B — the SOURCE DOCUMENT's byte identity (J61 `project_documents.content_sha256`),
    #: when this set was recorded against one particular PDF. `None` — every set recorded so far
    #: — means **no document scope**: the binding is the reading's content identity, plus the
    #: project when one is named.
    #:
    #: It is a scope on the FILE, and it is deliberately NOT a claim about anything else. A
    #: matching hash does not establish human-review provenance, does not say which drawing of a
    #: multi-drawing PDF a set belongs to, and does not replace any of the reading, drawing, page,
    #: revision or reference scopes — it is one more thing the caller must state exactly.
    source_document_sha256: str | None = None
    project_id: str | None = None
    name: str = ""


@dataclasses.dataclass(frozen=True)
class EvidenceQuality:
    """One reading's comparison against the expectations recorded for it.

    `evaluated` is False exactly when no recorded expectation set matched this reading — every
    field then reports NOT_EVALUATED. Nothing here is derived beyond the scorecard's own
    outcomes; this is a lookup over them.
    """
    identity: str | None = None
    evaluated: bool = False
    source_set_identity: str | None = None
    outcomes: tuple[ExpectationOutcome, ...] = ()
    #: STAGE 4F — the reading could not be READ AT ALL (a store or lookup failure). Distinct from
    #: `evaluated is False`, which means the reading WAS read and no expectation set matched it.
    #: Defaulted, so every existing construction — including `NO_EVIDENCE` — keeps its meaning.
    unavailable: bool = False

    def outcome_of(self, page: int | None, reference: str | None, field: str
                   ) -> ExpectationOutcome | None:
        for outcome in self.outcomes:
            expectation = outcome.expectation
            if (expectation.page, expectation.mark, expectation.field) == (page, reference, field):
                return outcome
        return None

    def status_of(self, page: int | None, reference: str | None, field: str) -> str:
        """The recorded outcome for one (page, reference, field), or NOT_EVALUATED.

        It matches on the ADDRESS ALONE, so it cannot tell a connection's detail reference from a
        member's mark — both are plain strings in the same field. A caller that knows which KIND
        of address it holds must use `status_for` instead; this method is the raw lookup the typed
        one is built on, and the surfaces no longer call it directly.
        """
        outcome = self.outcome_of(page, reference, field)
        return outcome.status if outcome is not None else NOT_EVALUATED

    def status_for(self, address_kind: str, page: int | None, reference: str | None, field: str
                   ) -> str:
        """The status of `field` ONLY when the address the caller holds is OF THE KIND that field
        is stated at — otherwise `NOT_EVALUATED`.

        This is the lookup every surface should use. `status_of` below matches an address by
        `(page, reference, field)` alone, and a connection's `detail_reference` and a member's
        `mark` are both plain strings stored in the same field: without the kind check, a MEMBER's
        expectation answers a CONNECTION's question whenever the two spell the same string. A
        caller that does not state its kind — or states one the field is not declared at — gets
        `NOT_EVALUATED`, which is the fail-closed direction.
        """
        if address_kind not in ADDRESS_KINDS:
            return NOT_EVALUATED
        if field_address_kind(field) != address_kind:
            return NOT_EVALUATED
        return self.status_of(page, reference, field)

    def reason_for(self, address_kind: str, page: int | None, reference: str | None, field: str
                   ) -> str:
        """WHY `status_for` returned `NOT_EVALUATED` — the diagnostic, or `REASON_NONE` when it did not.

        Derived only from facts this object carries, in a FIXED precedence:

          1. `WRONG_FIELD_KIND` — the field is declared for a different kind of address than the
             caller holds. Independent of the data, so it is settled first.
          2. `IDENTITY_MISSING` — the page or the reference the lookup needs is absent. Checked
             BEFORE any address lookup: a lookup that has no address to match is not evidence that
             the address was absent from the set.
          3. `EVIDENCE_UNAVAILABLE` — the reading could not be read. It is never reported as
             "no expectation set": an unread store establishes nothing.
          4. `NO_EXPECTATION_SET` — the reading was read and NO set matched it.
          5. `ADDRESS_NOT_RECORDED` — a set matched, the identity is present, and no expectation
             is recorded at that address and field.

        A compared outcome returns `REASON_NONE`: a failure reason is never attached to a value
        that WAS compared, and no reason can turn a failed lookup into an agreement.
        """
        if self.status_for(address_kind, page, reference, field) != NOT_EVALUATED:
            return REASON_NONE
        if address_kind not in ADDRESS_KINDS or field_address_kind(field) != address_kind:
            return REASON_WRONG_FIELD_KIND
        if page is None or reference is None:
            return REASON_IDENTITY_MISSING
        if self.unavailable:
            return REASON_EVIDENCE_UNAVAILABLE
        if not self.evaluated:
            return REASON_NO_EXPECTATION_SET
        return REASON_ADDRESS_NOT_RECORDED

    def compared(self, page: int | None, reference: str | None, field: str) -> bool:
        return self.status_of(page, reference, field) in COMPARED_STATUSES


#: The fail-closed result: nothing was compared, so every field is NOT_EVALUATED.
NO_EVIDENCE = EvidenceQuality()

#: STAGE 4F — the reading could not be READ. Every field is NOT_EVALUATED with the
#: `EVIDENCE_UNAVAILABLE` reason, so a store failure stays visibly unverified and is never
#: reported as "no expectation set exists".
UNAVAILABLE_EVIDENCE = EvidenceQuality(unavailable=True)


def resolve_set(pages: Sequence[Mapping[str, Any]] | None,
                sets: Sequence[SourceExpectationSet] | None, *,
                project_id: str | None = None,
                document_sha256: str | None = None) -> SourceExpectationSet | None:
    """The ONE recorded expectation set that belongs to this reading, or None.

    A set matches only when its `identity` equals the reading's own content identity AND its
    project scope ADMITS the caller:

      * an UNSCOPED set (`project_id is None`) matches whatever the caller states — content alone
        is the binding;
      * a SCOPED set matches ONLY when the caller states that exact `project_id`. An unscoped
        caller (`project_id=None`) does NOT match it, and a different project never does.

    The asymmetry is the fail-closed direction: a caller that does not NAME a project cannot be
    given a project's expectations. Nothing is matched by name, drawing number or position, so one
    drawing's expectations can never be applied to another's.

    `document_sha256` (STAGE 5B) is the caller's J61 `content_sha256` for the source PDF this
    reading came from, or None when it has none. A set that NAMES a source document matches only
    when the caller states that exact hash — the SAME asymmetry again: a caller that states no
    hash, or a different one, is not given it. An unscoped set is unaffected, so every set recorded
    before this scope existed keeps its exact behaviour.

    MORE THAN ONE MATCH IS REFUSED. Two sets claiming the same reading and scope would have to be
    chosen between, and a choice made here would be a silent pick; zero matches is the ordinary
    "nobody recorded this reading". Both return None.
    """
    identity = reading_identity(pages)
    matches: list[SourceExpectationSet] = []
    for candidate in sets or ():
        if candidate.identity != identity:
            continue
        if candidate.project_id is not None and candidate.project_id != project_id:
            continue
        if candidate.source_document_sha256 is not None \
                and candidate.source_document_sha256 != document_sha256:
            continue
        matches.append(candidate)
    return matches[0] if len(matches) == 1 else None


def assess(pages: Sequence[Mapping[str, Any]] | None,
           sets: Sequence[SourceExpectationSet] | None, *,
           project_id: str | None = None,
           document_sha256: str | None = None) -> EvidenceQuality:
    """Compare one reading against the recorded expectations that belong to it.

    No matching set is NOT an error and NOT an agreement: it is `NOT_EVALUATED` for every
    field. The comparison itself is the scorecard's own `evaluate`, unchanged.

    `document_sha256` is the caller's source-document identity, forwarded to `resolve_set`; it
    narrows WHICH sets may answer, and it can never make an unmatched reading match by itself.
    """
    identity = reading_identity(pages)
    expectation_set = resolve_set(pages, sets, project_id=project_id,
                                  document_sha256=document_sha256)
    if expectation_set is None:
        return EvidenceQuality(identity=identity, evaluated=False)
    resolver = (expectation_set.resolver_factory(pages)
                if expectation_set.resolver_factory is not None else None)
    card = evaluate(expectation_set.expectations, pages, expectation_set.matcher, resolver)
    return EvidenceQuality(identity=identity, evaluated=True,
                           source_set_identity=expectation_set.identity, outcomes=card.outcomes)


def qualification(status: str) -> str:
    """The short display label for an outcome — one label per outcome, with no exception.

    EVERY status is labelled, `AGREES` and `NOT_EVALUATED` included. A surface that prints a
    caught value beside an uncompared one must let a reader tell them apart; an unlabelled
    `NOT_EVALUATED` value would read as an ordinary, verified specification, which is exactly the
    impression this vocabulary exists to prevent. The label is a TOKEN; what it means is
    `qualification_text`.
    """
    if status not in EVIDENCE_STATUSES:
        raise ValueError(f"unknown evidence status {status!r}; expected one of {list(EVIDENCE_STATUSES)}")
    return _QUALIFICATION[status]


def qualification_text(status: str) -> str:
    """What one outcome MEANS, in the one sentence every surface prints."""
    if status not in EVIDENCE_STATUSES:
        raise ValueError(f"unknown evidence status {status!r}; expected one of {list(EVIDENCE_STATUSES)}")
    return _QUALIFICATION_TEXT[status]


def unverified(status: str) -> bool:
    """True for every outcome except AGREES — nothing here is known to be source-supported."""
    return status in UNVERIFIED_STATUSES


def blocks_automation(status: str, *, required: bool = False) -> bool:
    """Whether a recorded outcome must stop an automated fabrication output.

    A KNOWN disagreement (`DISAGREES`) always blocks — the source contradicts the value. A
    gap (`NOT_IN_CAPTURE`) blocks only for a field the existing contract already requires.
    An unevaluated field does not block: it is unqualified, not refuted.
    """
    if status == DISAGREES:
        return True
    if status == NOT_IN_CAPTURE and required:
        return True
    return False


def blocking_findings(quality: EvidenceQuality, page: int | None, reference: str | None
                      ) -> tuple[tuple[str, str], ...]:
    """The `(field, status)` pairs on one connection that must block an automated output.

    Plain data, so a module that must not import this layer (7Z, whose import set is fenced)
    can be handed the result and emit its own blocker without knowing the vocabulary.
    """
    findings: list[tuple[str, str]] = []
    for field in EVIDENCE_FIELDS:
        # The address here is a CONNECTION's, so only a field declared at that kind can match;
        # a member-keyed field fails closed rather than being answered by a same-spelled mark.
        status = quality.status_for(ADDRESS_CONNECTION_DETAIL, page, reference, field)
        if blocks_automation(status, required=field in REQUIRED_EVIDENCE_FIELDS):
            findings.append((field, status))
    return tuple(findings)


def blocking_findings_for(quality: EvidenceQuality, extraction: Any) -> tuple[tuple[str, str], ...]:
    """`blocking_findings` addressed from an extraction record's own source page and reference."""
    reference = getattr(extraction, "detail_reference", None)
    return blocking_findings(quality, getattr(extraction, "source_page", None),
                             reference if isinstance(reference, str) else None)
