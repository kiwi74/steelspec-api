"""A006 SOURCE-ROLE REGISTRY AND DESIGN-SOURCE-ONLY GENERATION.

WHAT THIS PROVES
================
The engineer's source classification is recorded as an identity-checked registry, and the
first design-source-only A006 generation path admits ONLY registered, identity-verified
structural/architectural documents. Assembly, fabrication, GA and PFC-amendment documents are
excluded before any page reaches the schedule compositor; an unregistered document, a hash
mismatch, a page-count mismatch, a prohibited role and an inconsistent capture lineage all
fail closed. A1 and A3 keep separate identities and are never resolved against each other.

No production store, catalogue or service is touched. The synthetic design pages below exist
only to exercise the gate mechanics; they are labelled synthetic and are not A006 facts.
"""
from __future__ import annotations

import dataclasses
import hashlib
import inspect
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://a006-role-gate.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "a006-role-gate-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.a006_design_generation import (  # noqa: E402
    A006_REVIEW_DESIGN_CONFLICT,
    A006_REVIEW_DESIGN_EVIDENCE_ABSENT,
    A006_REVIEW_PAGE_IDENTITY_UNSTATED,
    A006_REVIEW_PAGE_PARSE_FAILED,
    A006_REVIEW_POSITIONS_NOT_DERIVED,
    A006_REVIEW_REVISION_CONFLICT,
    A006_SOURCE_REFUSED_BYTE_IDENTITY_MISMATCH,
    A006_SOURCE_REFUSED_BYTE_UNAVAILABLE,
    DESIGN_GENERATION_STATUS_EMPTY,
    DESIGN_GENERATION_STATUS_REVIEW_REQUIRED,
    FABRICATION_READINESS_NOT_READY,
    INDEPENDENT_VERIFICATION_NOT_VERIFIED,
    SOURCE_BYTE_IDENTITY_NO_ADMITTED_SOURCE,
    SOURCE_BYTE_IDENTITY_NOT_PERFORMED,
    SOURCE_BYTE_IDENTITY_VERIFIED,
    DesignSourceGeneration,
    design_source_schedule_for_project,
)
from app.cad_engine.a006_pilot import (  # noqa: E402
    PILOT_STATUS, SourceReference, build_a006_pilot_package,
)
from app.cad_engine.a006_source_registry import (  # noqa: E402
    A1_ARCHITECTURAL_SOURCE_ID,
    A3_ARCHITECTURAL_SOURCE_ID,
    AMENDMENT_REFERENCE_SOURCE_ID,
    ASSEMBLY_COMPARISON_SOURCE_ID,
    COMPARISON_ONLY_ROLES,
    DEFAULT_SOURCE_REGISTRY,
    DESIGN_SOURCE_ROLES,
    FABRICATION_COMPARISON_SOURCE_ID,
    GA_REFERENCE_SOURCE_ID,
    GENERATION_AUTHORITY_DESIGN_SOURCE,
    GENERATION_AUTHORITY_RECORDED_SOURCE_REPLAY,
    ObservedSource,
    PURPOSE_COMPARISON,
    PURPOSE_DESIGN_GENERATION,
    SOURCE_REFUSED_DUPLICATE_IDENTITY,
    SOURCE_REFUSED_GATE_BYPASS,
    SOURCE_REFUSED_IDENTITY_MISMATCH,
    SOURCE_REFUSED_IDENTITY_REQUIRED,
    SOURCE_REFUSED_PAGE_COUNT_MISMATCH,
    SOURCE_REFUSED_PAGE_COUNT_REQUIRED,
    SOURCE_REFUSED_REGISTRY_INVALID,
    SOURCE_REFUSED_ROLE_PROHIBITED,
    SOURCE_REFUSED_UNREGISTERED,
    STRUCTURAL_DESIGN_SOURCE_ID,
    RegisteredSource,
    SourceRegistry,
    SourceRoleRefused,
    assert_authority_permitted,
    assert_registry_does_not_reclassify_known_sources,
    classify_source,
    require_source,
    verify_registered_source_bytes,
    verify_registered_source_file,
)
from app.cad_engine.assembly_schedule import (  # noqa: E402
    ASSEMBLY_SCHEDULE_CONFLICTED,
    AssemblySchedule,
)
from app.production_assembly_schedule import (  # noqa: E402
    NO_DECISIONS,
    assembly_schedule_for_project,
    assembly_schedule_for_scope,
)
from tests.test_real_world_assembly_schedule_source import (  # noqa: E402
    PROJECT,
    SARSFIELD_FILES,
    _project_store,
)
from tests.test_real_world_j23_page_extraction_capture import (  # noqa: E402
    _CaptureTable,
    _record,
)
from tests.test_real_world_j24a_revision_zero_producer import (  # noqa: E402
    _Persisted,
    _drawing_set,
)
from tests.a006_source_root import source_path  # noqa: E402

DATA = Path(__file__).resolve().parents[1] / "tests" / "data"
ASSEMBLY = "A006"

REG = DEFAULT_SOURCE_REGISTRY
A1 = REG.by_id(A1_ARCHITECTURAL_SOURCE_ID)
A3 = REG.by_id(A3_ARCHITECTURAL_SOURCE_ID)
ASSY = REG.by_id(ASSEMBLY_COMPARISON_SOURCE_ID)
FABS = REG.by_id(FABRICATION_COMPARISON_SOURCE_ID)
GA = REG.by_id(GA_REFERENCE_SOURCE_ID)
PFC = REG.by_id(AMENDMENT_REFERENCE_SOURCE_ID)
STRUCTURAL = REG.by_id(STRUCTURAL_DESIGN_SOURCE_ID)


# ======================================================================================
# Test stores and pages. The synthetic pages are labelled SYNTHETIC in their drawing
# numbers so no one can mistake them for A006 source facts.
# ======================================================================================
class _DocumentStore(_Persisted):
    """The persisted-read double plus the J61 document rows identity verification needs."""

    def __init__(self, *, documents=(), **kwargs):
        super().__init__(**kwargs)
        self._documents = [dict(row) for row in documents]

    def project_documents_for_project(self, project_id):
        self.calls.append(("project_documents_for_project", project_id))
        return [dict(row) for row in self._documents]


def synthetic_page(
    number: int,
    rows,
    *,
    drawing_number: str = "SYNTHETIC-A1.01",
    revision: str | None = "160318",
    parse_failed: bool = False,
):
    return {
        "page_number": number,
        "drawing_number": drawing_number,
        "revision": revision,
        "parse_failed": parse_failed,
        "raw_members": list(rows),
        "raw_connections": [],
    }


def synthetic_member(mark: str, section: str, length_mm: int, quantity: int,
                     assembly_reference: str = ASSEMBLY):
    return {
        "mark": mark,
        "section": section,
        "length_mm": length_mm,
        "quantity": quantity,
        "assembly_reference": assembly_reference,
    }


def build_store(entries, *, project: str = PROJECT):
    """One drawing/document per entry, each with its registered identity on the document row."""
    table = _CaptureTable()
    drawings = []
    documents = []
    for index, entry in enumerate(entries, start=1):
        source = entry["source"]
        document_id = entry["document_id"]
        drawing_id = entry["drawing_id"]
        set_id = entry.get("set_id", "set-a")
        pages = entry["pages"]
        _record(
            table, pages, run=f"run-{index}", drawing=drawing_id,
            drawing_set=set_id, project=project,
        )
        drawings.append({
            "id": drawing_id,
            "drawing_set_id": set_id,
            "file_name": source.file_name,
            "storage_path": f"uploads/{source.file_name}",
            "page_count": len(pages),
            "document_id": document_id,
        })
        document = {
            "id": document_id,
            "content_sha256": source.content_sha256,
            "page_count": source.page_count,
            "revision_label": entry.get("revision_label", source.revision_label),
            "storage_path": f"uploads/{source.file_name}",
            "byte_size": source.byte_size,
            "source_format": "PDF",
        }
        document.update(entry.get("document_overrides", {}))
        documents.append(document)
    store = _DocumentStore(
        drawing_sets=[_drawing_set(project, "set-a", page_count=sum(
            len(entry["pages"]) for entry in entries))],
        drawings=drawings, table=table, members={}, documents=documents,
    )
    store.known_projects = (project,)
    return store


def real_pages(name: str):
    return json.loads((DATA / name).read_text())


def _design_store(*, conflict: bool = False, revision_conflict: bool = False):
    a1_rows = [synthetic_member("M1", "100x10FL", 100, 1)]
    a3_rows = [synthetic_member("M1", "120x10FL" if conflict else "100x10FL", 100, 1)]
    a1_pages = [synthetic_page(
        1, a1_rows, drawing_number="SYNTHETIC-A1.01")]
    a3_pages = [synthetic_page(
        1, a3_rows, drawing_number="SYNTHETIC-A3.01")]
    if revision_conflict:
        a1_pages.append(synthetic_page(
            2, [], drawing_number="SYNTHETIC-SHARED.02", revision="160318"))
        a3_pages.append(synthetic_page(
            2, [], drawing_number="SYNTHETIC-SHARED.02", revision="161018"))
    return build_store([
        {"source": A1, "document_id": "doc-a1", "drawing_id": "drawing-a1",
         "pages": a1_pages},
        {"source": A3, "document_id": "doc-a3", "drawing_id": "drawing-a3",
         "pages": a3_pages},
    ])


def _generate(store, **kwargs):
    return design_source_schedule_for_project(
        PROJECT, ASSEMBLY, repository=store, **kwargs)


# ======================================================================================
# 1. The registry records the engineer's classification with verified identities.
# ======================================================================================
def test_the_registry_roles_are_the_engineers_classification():
    assert STRUCTURAL.role == "DESIGN_STRUCTURAL"
    assert A1.role == A3.role == "DESIGN_ARCHITECTURAL"
    assert ASSY.role == "ASSEMBLY_COMPARISON"
    assert FABS.role == "FABRICATION_COMPARISON"
    assert GA.role == "GA_REFERENCE"
    assert PFC.role == "AMENDMENT_REFERENCE"
    assert DESIGN_SOURCE_ROLES == {"DESIGN_STRUCTURAL", "DESIGN_ARCHITECTURAL"}


def test_the_two_architectural_sets_keep_separate_identities_and_page_provenance():
    assert A1.source_id != A3.source_id
    assert A1.content_sha256 != A3.content_sha256
    assert (A1.page_count, A3.page_count) == (25, 58)
    assert A1.peer_set == A3.peer_set == "SAR16_ARCHITECTURAL"
    assert A1.generation_permitted and A3.generation_permitted
    assert A1.file_name != A3.file_name


def test_the_registry_does_not_consult_filenames_tos_select_a_source():
    # The A1 filename with FABS bytes and FABS page count resolves as FABS: identity is the
    # content hash, never the file's name.
    classification = classify_source(
        ObservedSource(
            file_name=A1.file_name,
            content_sha256=FABS.content_sha256,
            page_count=FABS.page_count,
        ),
        purpose=PURPOSE_DESIGN_GENERATION,
    )
    assert classification.source is FABS
    assert classification.refusal_code == SOURCE_REFUSED_ROLE_PROHIBITED


def test_duplicate_content_identity_cannot_carry_two_roles():
    with pytest.raises(SourceRoleRefused) as raised:
        SourceRegistry((
            A1,
            RegisteredSource(
                source_id="a-second-role-for-the-same-bytes",
                file_name="renamed.pdf",
                content_sha256=A1.content_sha256,
                byte_size=A1.byte_size,
                page_count=A1.page_count,
                role="DESIGN_STRUCTURAL",
                description="the same bytes registered under another role",
            ),
        ))
    assert raised.value.code == SOURCE_REFUSED_DUPLICATE_IDENTITY


def test_the_registered_hashes_match_the_source_files_when_present():
    """The recorded identity is verified against the real bytes, not merely self-consistent."""
    paths = {
        source.source_id: source_path(source)
        for source in REG.sources
    }
    missing = [str(path) for path in paths.values() if not path.exists()]
    if missing:
        pytest.skip(f"the source PDFs are not present: {missing[:1]}")
    for source_id, path in paths.items():
        assert verify_registered_source_file(source_id, path), source_id


def test_the_three_authoritative_design_sources_verify_against_their_real_bytes():
    """The three documents named as A006's authoritative sources are the registered ones.

    This is the acceptance check for the source foundation: the structural set and both
    architectural sets hash, size and paginate exactly as the registry records. The test
    skips when the originals are not available; it never substitutes another document.
    """
    design = (STRUCTURAL, A1, A3)
    paths = {source.source_id: source_path(source) for source in design}
    missing = [str(path) for path in paths.values() if not path.exists()]
    if missing:
        pytest.skip(f"the authoritative design PDFs are not present: {missing[:1]}")
    for source in design:
        path = paths[source.source_id]
        assert path.stat().st_size == source.byte_size, source.source_id
        assert verify_registered_source_file(source.source_id, path), source.source_id
        assert source.role in DESIGN_SOURCE_ROLES


def test_a_single_altered_byte_does_not_verify():
    data = b"not the registered source"
    assert verify_registered_source_bytes(A1_ARCHITECTURAL_SOURCE_ID, data) is False


# ======================================================================================
# 2. Refusals: prohibited roles, unknown documents, identity and page-count mismatches.
# ======================================================================================
@pytest.mark.parametrize("source", [ASSY, FABS, GA, PFC])
def test_comparison_and_reference_roles_are_prohibited_from_generation(source):
    classification = classify_source(
        ObservedSource(
            content_sha256=source.content_sha256, page_count=source.page_count),
        purpose=PURPOSE_DESIGN_GENERATION,
    )
    assert classification.generation_permitted is False
    assert classification.refusal_code == SOURCE_REFUSED_ROLE_PROHIBITED
    assert source.role in classification.statement


@pytest.mark.parametrize("source", [STRUCTURAL, A1, A3])
def test_design_sources_are_not_comparison_evidence(source):
    classification = classify_source(
        ObservedSource(
            content_sha256=source.content_sha256, page_count=source.page_count),
        purpose=PURPOSE_COMPARISON,
    )
    assert classification.comparison_permitted is False
    assert classification.refusal_code == SOURCE_REFUSED_ROLE_PROHIBITED


def test_an_unknown_document_never_contributes():
    classification = classify_source(
        ObservedSource(content_sha256="0" * 64, page_count=3),
        purpose=PURPOSE_DESIGN_GENERATION,
    )
    assert classification.refusal_code == SOURCE_REFUSED_UNREGISTERED


def test_identity_is_required_not_guessed_from_a_filename():
    classification = classify_source(
        ObservedSource(file_name=A1.file_name, page_count=A1.page_count),
        purpose=PURPOSE_DESIGN_GENERATION,
    )
    assert classification.refusal_code == SOURCE_REFUSED_IDENTITY_REQUIRED


def test_a_named_source_carrying_another_sources_hash_is_an_identity_mismatch():
    classification = classify_source(
        ObservedSource(
            source_id=A1.source_id,
            content_sha256=FABS.content_sha256,
            page_count=FABS.page_count,
        ),
        purpose=PURPOSE_DESIGN_GENERATION,
    )
    assert classification.refusal_code == SOURCE_REFUSED_IDENTITY_MISMATCH


def test_a_page_count_that_disagrees_with_the_registry_is_refused():
    classification = classify_source(
        ObservedSource(content_sha256=A1.content_sha256, page_count=51),
        purpose=PURPOSE_DESIGN_GENERATION,
    )
    assert classification.refusal_code == SOURCE_REFUSED_PAGE_COUNT_MISMATCH


def test_a_page_count_is_required_and_never_defaulted():
    classification = classify_source(
        ObservedSource(content_sha256=A1.content_sha256, page_count=None),
        purpose=PURPOSE_DESIGN_GENERATION,
    )
    assert classification.refusal_code == SOURCE_REFUSED_PAGE_COUNT_REQUIRED


def test_an_empty_registry_admits_nothing():
    empty = SourceRegistry(())
    classification = classify_source(
        ObservedSource(
            content_sha256=A1.content_sha256, page_count=A1.page_count),
        registry=empty,
        purpose=PURPOSE_DESIGN_GENERATION,
    )
    assert classification.refusal_code == SOURCE_REFUSED_UNREGISTERED


def test_a_custom_registry_cannot_reclassify_a_registered_comparison_source():
    """The registry argument is a test seam, not a way to relabel FABS as design.

    The same bytes cannot carry a second role: the guard compares every custom entry whose
    content hash is already registered against the registered source's identity and role.
    """
    reclassified = SourceRegistry((
        dataclasses.replace(FABS, role="DESIGN_STRUCTURAL"),
    ))
    with pytest.raises(SourceRoleRefused) as raised:
        assert_registry_does_not_reclassify_known_sources(reclassified)
    assert raised.value.code == SOURCE_REFUSED_ROLE_PROHIBITED
    assert "comparison/reference" in raised.value.statement

    with pytest.raises(SourceRoleRefused) as raised_at_gate:
        _generate(_project_store(*SARSFIELD_FILES), registry=reclassified)
    assert raised_at_gate.value.code == SOURCE_REFUSED_ROLE_PROHIBITED


def test_a_custom_registry_cannot_change_a_registered_sources_page_count():
    altered = SourceRegistry((dataclasses.replace(A1, page_count=1),))
    with pytest.raises(SourceRoleRefused) as raised:
        assert_registry_does_not_reclassify_known_sources(altered)
    assert raised.value.code == SOURCE_REFUSED_ROLE_PROHIBITED


def test_a_custom_registry_may_add_synthetic_sources_or_change_descriptive_labels():
    """The guard refuses identity/role mutation, not the legitimate test seams."""
    assert_registry_does_not_reclassify_known_sources(SYNTHETIC_REGISTRY)
    relabelled = SourceRegistry(tuple(
        dataclasses.replace(source, revision_label="161018")
        if source.source_id == A3.source_id else source
        for source in REG.sources
    ))
    assert_registry_does_not_reclassify_known_sources(relabelled)


def test_require_source_raises_the_same_refusal():
    with pytest.raises(SourceRoleRefused) as raised:
        require_source(
            ObservedSource(content_sha256=FABS.content_sha256,
                           page_count=FABS.page_count),
            purpose=PURPOSE_DESIGN_GENERATION,
        )
    assert raised.value.code == SOURCE_REFUSED_ROLE_PROHIBITED


# ======================================================================================
# 2b. The excluded document classes that are not registered at all.
# ======================================================================================
def test_an_isometric_drawing_cannot_be_admitted_to_generation():
    """ISO drawings are not registered design sources. Its content hash is unknown, so the
    document is refused before any role could be considered. A filename cannot change it."""
    classification = classify_source(
        ObservedSource(
            file_name="ISO-001.pdf",
            content_sha256="a" * 64,
            page_count=1,
        ),
        purpose=PURPOSE_DESIGN_GENERATION,
    )
    assert classification.admitted is False
    assert classification.generation_permitted is False
    assert classification.refusal_code == SOURCE_REFUSED_UNREGISTERED


def test_isometric_is_not_a_source_role_the_registry_can_hold():
    """The source-role vocabulary is closed. ISO/ASSY/FAB are not design roles, and a
    registry entry cannot declare one."""
    with pytest.raises(SourceRoleRefused) as raised:
        RegisteredSource(
            source_id="a006-not-a-source-role",
            file_name="ISO-001.pdf",
            content_sha256="b" * 64,
            byte_size=1,
            page_count=1,
            role="ISOMETRIC",
            description="not a registered source role",
        )
    assert raised.value.code == SOURCE_REFUSED_REGISTRY_INVALID


@pytest.mark.parametrize("file_name", [
    "A006 fabrication schedule.pdf",
    "A006 completed fabrication package.pdf",
    "A006 assembly drawing.pdf",
    "ISO-001.pdf",
])
def test_unregistered_fabrication_derived_outputs_are_refused(file_name):
    """A fabrication schedule, a completed fabrication package, an assembly drawing and an
    isometric are all unregistered documents. No one of them contributes to generation,
    whatever its filename says."""
    classification = classify_source(
        ObservedSource(
            file_name=file_name,
            content_sha256="c" * 64,
            page_count=2,
        ),
        purpose=PURPOSE_DESIGN_GENERATION,
    )
    assert classification.generation_permitted is False
    assert classification.refusal_code == SOURCE_REFUSED_UNREGISTERED
    assert classification.statement.startswith("content SHA-256")


# ======================================================================================
# 3. The old generation boundaries cannot be given design-source authority.
# ======================================================================================
def test_the_project_wide_boundary_refuses_design_source_authority():
    store = _project_store(*SARSFIELD_FILES)
    with pytest.raises(SourceRoleRefused) as raised:
        assembly_schedule_for_project(
            PROJECT, ASSEMBLY, repository=store,
            generation_authority=GENERATION_AUTHORITY_DESIGN_SOURCE,
        )
    assert raised.value.code == SOURCE_REFUSED_GATE_BYPASS


def test_the_scoped_boundary_refuses_design_source_authority_before_resolving():
    with pytest.raises(SourceRoleRefused) as raised:
        assembly_schedule_for_scope(
            PROJECT, ASSEMBLY, scope=None,
            generation_authority=GENERATION_AUTHORITY_DESIGN_SOURCE,
        )
    assert raised.value.code == SOURCE_REFUSED_GATE_BYPASS


def test_an_unknown_authority_is_refused():
    with pytest.raises(SourceRoleRefused) as raised:
        assert_authority_permitted("SOMETHING_ELSE", boundary="a test")
    assert raised.value.code == SOURCE_REFUSED_GATE_BYPASS


def test_the_replay_authority_is_still_accepted_by_the_old_boundary():
    store = _project_store(*SARSFIELD_FILES)
    schedule = assembly_schedule_for_project(
        PROJECT, ASSEMBLY, repository=store,
        generation_authority=GENERATION_AUTHORITY_RECORDED_SOURCE_REPLAY,
        decisions=NO_DECISIONS,
    )
    assert isinstance(schedule, AssemblySchedule)


# ======================================================================================
# 4. The design-source path: only admitted design pages reach the compositor.
# ======================================================================================
def test_the_real_fixture_has_no_identity_verified_design_source_and_generates_nothing():
    store = _project_store(*SARSFIELD_FILES)
    result = _generate(store)

    assert result.generation_status == DESIGN_GENERATION_STATUS_EMPTY
    assert result.captured_completeness == "EMPTY"
    assert result.schedule.rows == ()
    assert result.admitted_sources == ()
    assert all(source.document_id != "drawing-1" for source in result.admitted_sources)
    # Every recorded document is reported as excluded for an identity reason, not folded in.
    assert len(result.excluded_sources) == len(SARSFIELD_FILES)
    codes = {source.code for source in result.excluded_sources}
    assert codes <= {
        SOURCE_REFUSED_IDENTITY_REQUIRED, SOURCE_REFUSED_UNREGISTERED,
        SOURCE_REFUSED_PAGE_COUNT_REQUIRED,
    }
    assert any(
        flag.code == A006_REVIEW_DESIGN_EVIDENCE_ABSENT
        for flag in result.review_flags
    )
    assert result.independent_verification == INDEPENDENT_VERIFICATION_NOT_VERIFIED
    assert result.fabrication_readiness == FABRICATION_READINESS_NOT_READY
    assert result.source_byte_identity == SOURCE_BYTE_IDENTITY_NOT_PERFORMED


def test_the_structural_design_set_is_admitted_but_states_no_a006_rows():
    """The original engineer's set is a permitted design source; it still states no A006
    material rows, and none are borrowed from the shop drawings to fill the gap."""
    store = build_store([
        {"source": STRUCTURAL, "document_id": "doc-structural",
         "drawing_id": "drawing-structural",
         "pages": real_pages("sarsfield_structural_page_extractions.json")},
    ])
    result = _generate(store)

    assert result.admitted_source_ids == (STRUCTURAL_DESIGN_SOURCE_ID,)
    assert result.schedule.rows == ()
    assert result.schedule.state == "EMPTY"
    assert result.generation_status == DESIGN_GENERATION_STATUS_EMPTY
    # A1/A3 were not read in this project; that is reported, not silently omitted.
    not_read = {
        flag.sources[0] for flag in result.review_flags
        if flag.code == "A006_REVIEW_DESIGN_SOURCE_NOT_READ"
    }
    assert not_read == {A1.source_id, A3.source_id}


def test_the_real_structural_set_passes_byte_identity_verification_when_present():
    path = source_path(STRUCTURAL)
    if not path.exists():
        pytest.skip(f"the structural source is not present at {path}")
    store = build_store([
        {"source": STRUCTURAL, "document_id": "doc-structural",
         "drawing_id": "drawing-structural",
         "pages": real_pages("sarsfield_structural_page_extractions.json")},
    ])
    result = design_source_schedule_for_project(
        PROJECT, ASSEMBLY, repository=store,
        source_reader=lambda document: path.read_bytes(),
    )
    assert result.admitted_source_ids == (STRUCTURAL_DESIGN_SOURCE_ID,)
    assert result.source_byte_identity == SOURCE_BYTE_IDENTITY_VERIFIED
    assert result.schedule.rows == ()


def test_assy_and_fabs_are_excluded_and_cannot_supply_a_single_mark():
    store = build_store([
        {"source": ASSY, "document_id": "doc-assy", "drawing_id": "drawing-assy",
         "pages": real_pages("sarsfield_assy_page_extractions.json")},
        {"source": FABS, "document_id": "doc-fabs", "drawing_id": "drawing-fabs",
         "pages": real_pages("sarsfield_fabs_page_extractions.json")},
    ])
    result = _generate(store)

    assert result.admitted_sources == ()
    assert result.schedule.rows == ()
    assert result.schedule.state == "EMPTY"
    assert {source.role for source in result.excluded_sources} == {
        "ASSEMBLY_COMPARISON", "FABRICATION_COMPARISON"}
    assert {source.code for source in result.excluded_sources} == {
        SOURCE_REFUSED_ROLE_PROHIBITED}
    for mark in ("054X", "055X", "CL006", "PL032", "PL052"):
        assert mark not in result.schedule.marks


def test_a_design_source_contributes_beside_excluded_shop_drawings():
    store = build_store([
        {"source": A1, "document_id": "doc-a1", "drawing_id": "drawing-a1",
         "pages": [synthetic_page(
             1, [synthetic_member("D1", "100x10FL", 100, 1)],
             drawing_number="SYNTHETIC-A1.01")]},
        {"source": FABS, "document_id": "doc-fabs", "drawing_id": "drawing-fabs",
         "pages": real_pages("sarsfield_fabs_page_extractions.json")},
    ])
    result = _generate(store)

    assert result.schedule.marks == ("D1",)
    assert result.admitted_source_ids == (A1.source_id,)
    assert [source.role for source in result.excluded_sources] == [
        "FABRICATION_COMPARISON"]
    assert result.generation_status == "CAPTURED_ONLY"


SYNTHETIC_SOURCE_BYTES = b"synthetic design source bytes - test only"
SYNTHETIC_DESIGN_SOURCE = RegisteredSource(
    source_id="test-design-synthetic",
    file_name="synthetic-design.pdf",
    content_sha256=hashlib.sha256(SYNTHETIC_SOURCE_BYTES).hexdigest(),
    byte_size=len(SYNTHETIC_SOURCE_BYTES),
    page_count=1,
    role="DESIGN_ARCHITECTURAL",
    description="SYNTHETIC TEST SOURCE — not an A006 document",
)
SYNTHETIC_REGISTRY = SourceRegistry((SYNTHETIC_DESIGN_SOURCE,))


def _synthetic_design_store():
    return build_store([
        {"source": SYNTHETIC_DESIGN_SOURCE,
         "document_id": "doc-synthetic", "drawing_id": "drawing-synthetic",
         "pages": [synthetic_page(
             1, [synthetic_member("D1", "100x10FL", 100, 1)],
             drawing_number="SYNTHETIC-DESIGN.01")]},
    ])


def test_byte_identity_is_verified_when_a_reader_is_supplied():
    result = design_source_schedule_for_project(
        PROJECT, ASSEMBLY,
        repository=_synthetic_design_store(),
        registry=SYNTHETIC_REGISTRY,
        source_reader=lambda document: SYNTHETIC_SOURCE_BYTES,
    )
    assert result.admitted_source_ids == (SYNTHETIC_DESIGN_SOURCE.source_id,)
    assert result.source_byte_identity == SOURCE_BYTE_IDENTITY_VERIFIED


def test_a_byte_mismatch_excludes_the_document_even_with_a_matching_recorded_hash():
    result = design_source_schedule_for_project(
        PROJECT, ASSEMBLY,
        repository=_synthetic_design_store(),
        registry=SYNTHETIC_REGISTRY,
        source_reader=lambda document: b"tampered bytes",
    )
    assert result.admitted_sources == ()
    assert result.excluded_sources[0].code == (
        A006_SOURCE_REFUSED_BYTE_IDENTITY_MISMATCH)
    assert result.source_byte_identity == SOURCE_BYTE_IDENTITY_NO_ADMITTED_SOURCE


def test_an_unreadable_source_is_excluded_not_verified_from_its_row():
    def _unreadable(document):
        raise OSError("storage object unavailable")

    result = design_source_schedule_for_project(
        PROJECT, ASSEMBLY,
        repository=_synthetic_design_store(),
        registry=SYNTHETIC_REGISTRY,
        source_reader=_unreadable,
    )
    assert result.admitted_sources == ()
    assert result.excluded_sources[0].code == A006_SOURCE_REFUSED_BYTE_UNAVAILABLE
    assert result.source_byte_identity == SOURCE_BYTE_IDENTITY_NO_ADMITTED_SOURCE


def test_without_a_reader_the_result_says_no_byte_read_was_performed():
    result = design_source_schedule_for_project(
        PROJECT, ASSEMBLY,
        repository=_synthetic_design_store(), registry=SYNTHETIC_REGISTRY,
    )
    assert result.admitted_sources
    assert result.source_byte_identity == SOURCE_BYTE_IDENTITY_NOT_PERFORMED


def test_the_real_architectural_set_passes_byte_identity_verification_when_present():
    path = source_path(A1)
    if not path.exists():
        pytest.skip(f"the architectural source is not present at {path}")
    store = build_store([
        {"source": A1, "document_id": "doc-a1", "drawing_id": "drawing-a1",
         "pages": [synthetic_page(
             1, [synthetic_member("D1", "100x10FL", 100, 1)],
             drawing_number="SYNTHETIC-A1.01")]},
    ])
    result = design_source_schedule_for_project(
        PROJECT, ASSEMBLY, repository=store,
        source_reader=lambda document: path.read_bytes(),
    )
    assert result.admitted_source_ids == (A1.source_id,)
    assert result.source_byte_identity == SOURCE_BYTE_IDENTITY_VERIFIED


def test_a_capture_filed_under_another_lineage_is_excluded():
    store = build_store([
        {"source": A1, "document_id": "doc-a1", "drawing_id": "drawing-a1",
         "set_id": "foreign-set",
         "pages": [synthetic_page(
             1, [synthetic_member("D1", "100x10FL", 100, 1)])]},
    ])
    # The drawing is registered under set-a; the capture names foreign-set. The lineage is
    # therefore inconsistent and the document is not evidence for itself.
    store._drawing_sets[0]["id"] = "set-a"
    store._drawings[0]["drawing_set_id"] = "set-a"
    result = _generate(store)
    assert result.admitted_sources == ()
    assert result.excluded_sources[0].code == "A006_SOURCE_REFUSED_LINEAGE_INCONSISTENT"


def test_a_page_beyond_the_documents_own_count_is_excluded():
    store = build_store([
        {"source": A1, "document_id": "doc-a1", "drawing_id": "drawing-a1",
         "pages": [synthetic_page(
             A1.page_count + 1,
             [synthetic_member("D1", "100x10FL", 100, 1)])]},
    ])
    result = _generate(store)
    assert result.admitted_sources == ()
    assert result.excluded_sources[0].code == "A006_SOURCE_REFUSED_PAGE_OUT_OF_RANGE"


def test_a_document_claiming_a_design_hash_with_the_wrong_page_count_is_excluded():
    store = build_store([
        {"source": A1, "document_id": "doc-a1", "drawing_id": "drawing-a1",
         "document_overrides": {"page_count": FABS.page_count},
         "pages": [synthetic_page(
             1, [synthetic_member("D1", "100x10FL", 100, 1)])]},
    ])
    result = _generate(store)
    assert result.admitted_sources == ()
    assert result.excluded_sources[0].code == SOURCE_REFUSED_PAGE_COUNT_MISMATCH


def test_generation_reads_no_human_decision_record():
    """Design generation derives from source content, not from a review decision."""
    parameters = inspect.signature(design_source_schedule_for_project).parameters
    assert "decisions" not in parameters
    assert "decision_readers" not in parameters
    # A caller-supplied grade could have come from a shop drawing; this path has no channel
    # for one.
    assert "grade" not in parameters
    source = Path(inspect.getfile(design_source_schedule_for_project)).read_text()
    assert "member_section_decision_repository" not in source
    assert "member_assembly_membership_decision_repository" not in source


# ======================================================================================
# 5. A1 versus A3: separate identities, and conflicts that are never resolved.
# ======================================================================================
def test_conflicting_architectural_facts_are_reported_and_never_resolved():
    result = _generate(_design_store(conflict=True))

    assert result.schedule.state == ASSEMBLY_SCHEDULE_CONFLICTED
    assert result.generation_status == DESIGN_GENERATION_STATUS_REVIEW_REQUIRED
    row = result.schedule.rows[0]
    assert row.mark == "M1"
    assert row.approved_section is None
    assert row.section_provenance is None
    assert {row.section, "120x10FL"} == {"100x10FL", "120x10FL"}

    conflict = next(
        conflict for conflict in result.conflicts if conflict.field == "section")
    assert conflict.code == A006_REVIEW_DESIGN_CONFLICT
    assert conflict.values == ("100x10FL", "120x10FL")
    assert conflict.sources == (A1.source_id, A3.source_id)
    assert any(flag.code == A006_REVIEW_DESIGN_CONFLICT
               for flag in result.review_flags)

    # Each source's own schedule still carries its own value: A1 and A3 were not merged.
    by_source = {
        entry.source.source_id: entry.schedule
        for entry in result.per_source_schedules
    }
    assert {row.section for row in by_source[A1.source_id].rows} == {"100x10FL"}
    assert {row.section for row in by_source[A3.source_id].rows} == {"120x10FL"}


def test_conflicting_architectural_revisions_are_flagged():
    result = _generate(_design_store(revision_conflict=True))
    revision_conflicts = [
        conflict for conflict in result.conflicts
        if conflict.code == A006_REVIEW_REVISION_CONFLICT
    ]
    assert revision_conflicts
    conflict = revision_conflicts[0]
    assert conflict.values == ("160318", "161018")
    assert conflict.sources == (A1.source_id, A3.source_id)
    assert any(flag.code == A006_REVIEW_REVISION_CONFLICT
               for flag in result.review_flags)


def test_differing_architectural_issue_applicability_is_flagged():
    custom = SourceRegistry(tuple(
        dataclasses.replace(source, revision_label="161018")
        if source.source_id == A3.source_id else source
        for source in REG.sources
    ))
    result = design_source_schedule_for_project(
        PROJECT, ASSEMBLY,
        repository=_design_store(conflict=False), registry=custom,
    )
    applicability = [
        conflict for conflict in result.conflicts
        if conflict.code == "A006_REVIEW_APPLICABILITY_CONFLICT"
    ]
    assert applicability
    assert set(applicability[0].values) == {"160318", "161018"}
    assert applicability[0].sources == (A1.source_id, A3.source_id)
    assert any(flag.code == "A006_REVIEW_APPLICABILITY_CONFLICT"
               for flag in result.review_flags)
    assert result.generation_status == DESIGN_GENERATION_STATUS_REVIEW_REQUIRED


def test_identical_architectural_facts_are_not_flagged_as_a_conflict():
    result = _generate(_design_store(conflict=False))
    assert result.conflicts == ()
    assert result.schedule.marks == ("M1",)
    assert result.generation_status == "CAPTURED_ONLY"
    assert result.fabrication_readiness == FABRICATION_READINESS_NOT_READY


def test_a_page_without_its_own_drawing_identity_is_flagged():
    store = build_store([
        {"source": A1, "document_id": "doc-a1", "drawing_id": "drawing-a1",
         "pages": [synthetic_page(
             1, [synthetic_member("D1", "100x10FL", 100, 1)],
             drawing_number="SYNTHETIC-A1.01", revision=None)]},
    ])
    result = _generate(store)
    assert result.schedule.marks == ("D1",)  # the content is still read
    flags = [
        flag for flag in result.review_flags
        if flag.code == A006_REVIEW_PAGE_IDENTITY_UNSTATED
    ]
    assert flags
    assert flags[0].sources == (A1.source_id,)


def test_a_parse_failed_admitted_page_is_flagged_not_treated_as_empty_success():
    store = build_store([
        {"source": A1, "document_id": "doc-a1", "drawing_id": "drawing-a1",
         "pages": [synthetic_page(
             1, [], drawing_number="SYNTHETIC-A1.01", parse_failed=True)]},
    ])
    result = _generate(store)
    assert result.admitted_source_ids == (A1.source_id,)
    assert result.schedule.rows == ()
    flags = [
        flag for flag in result.review_flags
        if flag.code == A006_REVIEW_PAGE_PARSE_FAILED
    ]
    assert flags
    assert flags[0].sources == (A1.source_id,)
    assert "not treated as empty successes" in flags[0].statement


def test_positions_connections_and_readiness_remain_explicitly_flagged():
    result = _generate(_design_store(conflict=False))
    codes = {flag.code for flag in result.review_flags}
    assert A006_REVIEW_POSITIONS_NOT_DERIVED in codes
    assert "A006_REVIEW_GRADE_NOT_STATED" in codes
    assert result.schedule.rows[0].grade == "NOT SPECIFIED"
    assert "A006_REVIEW_CONNECTION_TOPOLOGY_UNSUPPORTED" in codes
    assert "A006_REVIEW_INDEPENDENT_VERIFICATION_NOT_PERFORMED" in codes
    assert "A006_REVIEW_FABRICATION_READINESS_NOT_CLAIMED" in codes


# ======================================================================================
# 6. The output builder cannot claim design-source authority on its own.
# ======================================================================================
def _pilot_kwargs(**overrides):
    values = dict(
        assembly_reference=ASSEMBLY,
        project_id=PROJECT,
        project_id_label=f"{PROJECT} (OFFLINE FIXTURE PROJECT ID)",
        source_references=(SourceReference("SYNTHETIC-A1.01", 1, "160318", "design"),),
        weld_note="ALL WELDS 6 mm CONT. F.W (SP E48XX)UNO",
        weld_sources=("SYNTHETIC-A1.01 page 1 revision 160318",),
        limitations=("SYNTHETIC TEST INPUT",),
    )
    values.update(overrides)
    return values


def test_the_pilot_refuses_to_assert_design_authority_without_the_gate_result(tmp_path):
    schedule = _generate(_design_store(conflict=False)).schedule
    with pytest.raises(ValueError, match="DesignSourceGeneration"):
        build_a006_pilot_package(
            schedule, tmp_path,
            source_authority=GENERATION_AUTHORITY_DESIGN_SOURCE,
            **_pilot_kwargs(),
        )


def test_the_pilot_refuses_a_schedule_that_is_not_the_gated_schedule(tmp_path):
    generation = _generate(_design_store(conflict=False))
    other = AssemblySchedule(assembly_reference=ASSEMBLY, rows=(), state="EMPTY")
    with pytest.raises(ValueError, match="not the gated design-source schedule"):
        build_a006_pilot_package(
            other, tmp_path,
            source_authority=GENERATION_AUTHORITY_DESIGN_SOURCE,
            design_generation=generation,
            **_pilot_kwargs(),
        )


def test_the_pilot_refuses_comparison_citations_in_a_design_source_package(tmp_path):
    generation = _generate(_design_store(conflict=False))
    with pytest.raises(ValueError, match="not pages of any admitted design source"):
        build_a006_pilot_package(
            generation.schedule, tmp_path,
            source_authority=GENERATION_AUTHORITY_DESIGN_SOURCE,
            design_generation=generation,
            **_pilot_kwargs(
                source_references=(SourceReference("A006", 6, "2", "ASSY"),)),
        )


def test_the_pilot_refuses_a_design_result_under_replay_authority(tmp_path):
    generation = _generate(_design_store(conflict=False))
    with pytest.raises(ValueError, match="never half-design and half-replay"):
        build_a006_pilot_package(
            generation.schedule, tmp_path,
            design_generation=generation,
            **_pilot_kwargs(),
        )


# ======================================================================================
# 6b. M3 — the legacy replay path is an explicit diagnostic opt-in.
# ======================================================================================
def test_a_default_replay_package_is_refused(tmp_path):
    """A caller that does not ask for diagnostic replay cannot emit an A006-labelled
    artifact from the replayed (all-document) schedule."""
    generation = _generate(_design_store(conflict=False))
    with pytest.raises(ValueError, match="diagnostic_replay=True"):
        build_a006_pilot_package(
            generation.schedule, tmp_path, **_pilot_kwargs(),
        )
    assert not list(tmp_path.iterdir())


def test_an_explicit_diagnostic_replay_package_is_labelled_and_not_authorised(tmp_path):
    generation = _generate(_design_store(conflict=False))
    package = build_a006_pilot_package(
        generation.schedule, tmp_path,
        diagnostic_replay=True,
        **_pilot_kwargs(),
    )
    assert package.source_authority == GENERATION_AUTHORITY_RECORDED_SOURCE_REPLAY
    manifest = json.loads(package.manifest_path.read_text())
    authority = manifest["generation_authority"]
    assert authority["authority"] == GENERATION_AUTHORITY_RECORDED_SOURCE_REPLAY
    assert authority["diagnostic_replay"] is True
    assert authority["authorised_for_generation"] is False
    assert authority["production_package"] is False
    assert authority["design_source_gate"]["status"] == "NOT_APPLIED"
    assert manifest["source_identity"]["production_package"] is False


def test_a_design_source_package_is_not_marked_as_diagnostic(tmp_path):
    generation = _generate(_design_store(conflict=False))
    package = build_a006_pilot_package(
        generation.schedule, tmp_path,
        source_authority=GENERATION_AUTHORITY_DESIGN_SOURCE,
        design_generation=generation,
        **_pilot_kwargs(),
    )
    manifest = json.loads(package.manifest_path.read_text())
    assert manifest["generation_authority"]["diagnostic_replay"] is False


def test_the_pilot_accepts_the_gated_schedule_and_records_the_authority(tmp_path):
    generation = _generate(_design_store(conflict=False))
    package = build_a006_pilot_package(
        generation.schedule, tmp_path,
        source_authority=GENERATION_AUTHORITY_DESIGN_SOURCE,
        design_generation=generation,
        **_pilot_kwargs(),
    )
    assert package.source_authority == GENERATION_AUTHORITY_DESIGN_SOURCE
    assert package.status == PILOT_STATUS
    manifest = json.loads(package.manifest_path.read_text())
    authority = manifest["generation_authority"]
    assert authority["authority"] == GENERATION_AUTHORITY_DESIGN_SOURCE
    assert authority["design_source_gate"]["fabrication_readiness"] == "NOT_READY"
    assert authority["independent_verification"] == "NOT_VERIFIED"
    assert manifest["source_identity"]["production_package"] is False


def test_the_default_pilot_manifest_says_no_design_gate_was_applied(tmp_path):
    """The old replay path stays available but is never presented as design-source work."""
    from tests.test_real_world_a006_pilot_review_package import _build

    package = _build(tmp_path)
    manifest = json.loads(package.manifest_path.read_text())
    authority = manifest["generation_authority"]
    assert authority["authority"] == GENERATION_AUTHORITY_RECORDED_SOURCE_REPLAY
    assert authority["design_source_gate"]["status"] == "NOT_APPLIED"
    assert "NOT a design-source derivation" in authority["design_source_gate"]["statement"]


def test_the_production_shop_package_states_that_no_design_gate_was_applied(tmp_path):
    """A source-byte-verified package is still not a design-source derivation."""
    from tests.test_real_world_production_shop_drawing_package import (
        _archive,
        _build,
        source_pdfs_available,
    )

    if not source_pdfs_available():
        pytest.skip("the verified Sarsfield source PDFs are required")
    package = _build(tmp_path)
    manifest = json.loads(_archive(package).read("pilot-manifest.json"))
    authority = manifest["generation_authority"]
    assert authority["authority"] == GENERATION_AUTHORITY_RECORDED_SOURCE_REPLAY
    assert authority["design_source_gate"]["status"] == "NOT_APPLIED"
    assert authority["independent_verification"] == "NOT_VERIFIED"
    assert authority["fabrication_readiness"] == "NOT_READY"


def test_only_the_gate_module_constructs_a_design_source_generation():
    import app.cad_engine.a006_design_generation as generation_module

    root = Path(inspect.getfile(generation_module)).resolve().parents[1]
    offenders = []
    for path in root.rglob("*.py"):
        if path.resolve() == Path(inspect.getfile(generation_module)).resolve():
            continue
        if "DesignSourceGeneration(" in path.read_text():
            offenders.append(str(path.relative_to(root)))
    assert offenders == []


def test_review_and_reconstruction_paths_cannot_claim_design_authority():
    import re

    root = Path(inspect.getfile(design_source_schedule_for_project)).resolve().parents[1]
    import_line = re.compile(
        r"^\s*(?:from|import)\s+app\.cad_engine\.a006_design_generation\b", re.MULTILINE)
    for name in (
        "production_review_resolution.py",
        "production_reviewer_evidence.py",
        "production_shop_drawing_package.py",
        "production_assembly_schedule.py",
    ):
        text = (root / name).read_text()
        assert import_line.search(text) is None, name
        assert "GENERATION_AUTHORITY_DESIGN_SOURCE" not in text, name
        if name != "production_assembly_schedule.py":
            # None of these callers passes an authority to the old boundary, so all of them
            # get the default recorded-source replay authority.
            assert "generation_authority=" not in text, name


def test_a_caller_cannot_construct_the_generation_result_directly():
    with pytest.raises(TypeError, match="never constructed by a caller"):
        DesignSourceGeneration(
            assembly_reference=ASSEMBLY,
            admitted_sources=(),
            excluded_sources=(),
            per_source_schedules=(),
            schedule=AssemblySchedule(assembly_reference=ASSEMBLY, rows=(), state="EMPTY"),
            conflicts=(),
            review_flags=(),
            generation_status="EMPTY",
            captured_completeness="EMPTY",
            independent_verification="NOT_VERIFIED",
            fabrication_readiness="NOT_READY",
            source_byte_identity="NOT_PERFORMED",
        )


# ======================================================================================
# 7. The previously recorded design-only A006 result stays empty and design-only.
# ======================================================================================
RECORDED_REPORT = (
    Path(__file__).resolve().parents[1]
    / "artifacts" / "a006-design-source-captures"
    / "a006-design-generation-report.json"
)


def test_the_recorded_design_only_a006_schedule_is_empty_and_design_sources_only():
    """The recorded evidence from the first design-source-only A006 run is preserved.

    It admitted the three authoritative design documents after byte verification, and it
    produced an EMPTY schedule: no design page states A006 as the assembly, and no shop
    drawing was borrowed to fill the gap. This is the fail-closed behaviour the milestone
    must not regress.
    """
    if not RECORDED_REPORT.is_file():
        pytest.skip(f"the recorded A006 design report is not present at {RECORDED_REPORT}")
    report = json.loads(RECORDED_REPORT.read_text())
    generation = report["generation"]

    assert generation["authority"] == GENERATION_AUTHORITY_DESIGN_SOURCE
    assert generation["generation_status"] == "EMPTY"
    assert generation["captured_completeness"] == "EMPTY"
    assert generation["independent_verification"] == "NOT_VERIFIED"
    assert generation["fabrication_readiness"] == "NOT_READY"
    assert generation["schedule"]["state"] == "EMPTY"
    assert generation["schedule"]["rows"] == []

    admitted = generation["admitted_sources"]
    assert {source["source_id"] for source in admitted} == {
        STRUCTURAL_DESIGN_SOURCE_ID,
        A1_ARCHITECTURAL_SOURCE_ID,
        A3_ARCHITECTURAL_SOURCE_ID,
    }
    assert all(source["role"] in DESIGN_SOURCE_ROLES for source in admitted)
    assert not {
        source["source_id"] for source in admitted
    } & {source.source_id for source in REG.comparison_sources}

    # The recorded identity of every admitted source is the registry's identity.
    for source in report["source_verification"]:
        registered = REG.by_id(source["source_id"])
        assert registered is not None, source["source_id"]
        assert registered.role in DESIGN_SOURCE_ROLES
        assert source["content_sha256"] == registered.content_sha256
        assert source["byte_size"] == registered.byte_size
        assert source["page_count"] == registered.page_count
        assert source["actual_bytes_verified_against_registry"] is True


def test_the_design_foundation_does_not_hard_code_a006_shop_marks():
    """The foundation resolves A006's assembly from evidence; it does not encode 041/043."""
    root = Path(__file__).resolve().parents[1] / "app" / "cad_engine"
    for name in (
        "a006_source_registry.py",
        "a006_design_generation.py",
        "a006_design_member_register.py",
        "a006_design_schedule_candidate.py",
        "a006_pilot.py",
    ):
        text = (root / name).read_text()
        assert "041" not in text, name
        assert "043" not in text, name
