"""A006 DESIGN-SOURCE EXTRACTION — REAL CAPTURES FROM A1, A3 AND THE STRUCTURAL SET.

WHAT THIS FILE PROVES
=====================
Genuine vision captures exist for every page of the three admitted design sources, their
page counts and byte identities match the source registry, and the design-source-only A006
generation path reads those captures without obtaining a single A006 member row. The
structural set does contain the steel details the Phase A report described (250PFC, 230PFC,
75x5 SHS, 10 mm plates, 6 mm fillets), but no design-source page states `A006` as the
assembly those details belong to. ASSY and FABS remain comparison-only and cannot fill the
gap.

The captures were produced by the existing production vision path
(`app.ai_analysis.pdf_vision_analyzer.analyze_pdf_pages`) with page-image storage disabled.
No production database, storage, migration or write was touched; the original attempt was
not edited after extraction.

LATER ATTEMPTS are loaded for the structural set: S100-S103 were re-read directly from the
original page images at 300-400 dpi to check the B6/B16/C1 schedule cells; S401 detail 38 was
re-read at 400 dpi to check B16's missing section; S101-S103 were re-read again at 400 dpi to
check the B12/B15/B17 schedule cells; and S101-S103 were read a further time at 400 dpi to
check the B1/B3/B4/B9 cells. Each is a separate capture run, not an edit of the first, so every
earlier AI or corrected reading remains in the history and the J23 rule selects the later parsed
attempt per page. Their provenance is `a006-s100-s103-capture-corrections.json`,
`a006-s401-b16-detail-correction.json`, `a006-b12-b15-b17-capture-corrections.json` and
`a006-b1-b3-b4-b9-capture-corrections.json` beside the capture files.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://a006-design-extraction.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "a006-design-extraction-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.a006_comparison import (  # noqa: E402
    COMPARISON_STATUS_INCOMPLETE,
    comparison_evidence_for_project,
    compare_a006_generation,
)
from app.cad_engine.a006_design_generation import (  # noqa: E402
    A006_REVIEW_PAGE_IDENTITY_UNSTATED,
    A006_REVIEW_PAGE_PARSE_FAILED,
    DESIGN_GENERATION_STATUS_EMPTY,
    SOURCE_BYTE_IDENTITY_VERIFIED,
    design_source_schedule_for_project,
    generation_fingerprint,
)
from app.cad_engine.a006_source_registry import (  # noqa: E402
    A1_ARCHITECTURAL_SOURCE_ID,
    A3_ARCHITECTURAL_SOURCE_ID,
    ASSEMBLY_COMPARISON_SOURCE_ID,
    DEFAULT_SOURCE_REGISTRY,
    FABRICATION_COMPARISON_SOURCE_ID,
    STRUCTURAL_DESIGN_SOURCE_ID,
    verify_registered_source_file,
)
from app.engineering_data.page_extraction_capture import (
    accumulated_page_mappings,
    capture_rows,
)  # noqa: E402
from tests.a006_source_root import source_paths  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
CAPTURE_DIR = REPO / "artifacts" / "a006-design-source-captures"
TEST_DATA = REPO / "tests" / "data"
PROJECT = "proj-a006-design-m2"
REG = DEFAULT_SOURCE_REGISTRY

A1 = REG.by_id(A1_ARCHITECTURAL_SOURCE_ID)
A3 = REG.by_id(A3_ARCHITECTURAL_SOURCE_ID)
STRUCTURAL = REG.by_id(STRUCTURAL_DESIGN_SOURCE_ID)
ASSY = REG.by_id(ASSEMBLY_COMPARISON_SOURCE_ID)
FABS = REG.by_id(FABRICATION_COMPARISON_SOURCE_ID)

#: One or more capture RUNS per source. A1 has the first full attempt plus the J17
#: single-page retries; the store records them as separate runs, and the production
#: `accumulated_page_mappings` rule selects the authoritative reading per page.
DESIGN_CAPTURES = {
    A1_ARCHITECTURAL_SOURCE_ID: (
        "SAR16_A1_page_extractions_attempt1.json",
        "SAR16_A1_page_extractions_retry.json",
    ),
    A3_ARCHITECTURAL_SOURCE_ID: ("SAR16_A3_page_extractions.json",),
    STRUCTURAL_DESIGN_SOURCE_ID: (
        "38958_structural_page_extractions.json",
        "38958_structural_page_extractions_correction1.json",
        "38958_structural_page_extractions_correction2.json",
        "38958_structural_page_extractions_correction3.json",
        "38958_structural_page_extractions_correction4.json",
        "38958_structural_page_extractions_correction5.json",
        "38958_structural_page_extractions_correction6.json",
        "38958_structural_page_extractions_correction7.json",
    ),
}

#: The model label per (source, run). The structural correction run was not a model
#: attempt: it is a direct re-reading of the original page images, so it is labelled as
#: such rather than attributed to the vision model.
CORRECTION_RUN_MODEL = "source-page-image-verification"
CAPTURE_RUN_MODELS = {
    (STRUCTURAL_DESIGN_SOURCE_ID, 1): CORRECTION_RUN_MODEL,
    (STRUCTURAL_DESIGN_SOURCE_ID, 2): CORRECTION_RUN_MODEL,
    (STRUCTURAL_DESIGN_SOURCE_ID, 3): CORRECTION_RUN_MODEL,
    (STRUCTURAL_DESIGN_SOURCE_ID, 4): CORRECTION_RUN_MODEL,
    (STRUCTURAL_DESIGN_SOURCE_ID, 5): CORRECTION_RUN_MODEL,
    (STRUCTURAL_DESIGN_SOURCE_ID, 6): CORRECTION_RUN_MODEL,
    (STRUCTURAL_DESIGN_SOURCE_ID, 7): CORRECTION_RUN_MODEL,
}
COMPARISON_CAPTURES = {
    ASSEMBLY_COMPARISON_SOURCE_ID: TEST_DATA / "sarsfield_assy_page_extractions.json",
    FABRICATION_COMPARISON_SOURCE_ID: TEST_DATA / "sarsfield_fabs_page_extractions.json",
}
#: Resolved from STEELSPEC_A006_SOURCE_ROOT or the known local locations. The files are
#: the engineer's own originals and are never copied into the repository; when they are
#: absent the byte-verification tests skip rather than substituting another document.
SOURCE_PATHS = source_paths()

#: The sections A006's shop-drawing schedule states. The design captures are searched for
#: them to show that an empty A006 result is a fact about DESIGN evidence, not a lost reading.
A006_SECTIONS = (
    "250X90PFC", "250x90PFC", "230X75PFC", "230x75PFC", "75X5.0SHS", "75x5.0SHS",
    "82X10PL", "82x10pl", "82x10FL", "82x10fl", "180X10FL", "180x10fl",
)


def capture_available() -> bool:
    return all(
        (CAPTURE_DIR / name).exists()
        for names in DESIGN_CAPTURES.values() for name in names
    )


class OfflineDesignStore:
    """The production read shape over local capture files. Writes nothing."""

    def __init__(self, *, project_id, entries):
        self.project_id = project_id
        self._sets = []
        self._drawings = []
        self._documents = []
        self._captures = {}
        for index, entry in enumerate(entries, start=1):
            source = entry["source"]
            set_id = entry["set_id"]
            drawing_id = entry["drawing_id"]
            runs = entry["runs"]
            models = entry.get("models") or ["claude-sonnet-4-6"] * len(runs)
            self._sets.append({
                "id": set_id,
                "project_id": project_id,
                "name": f"{source.file_name} reading",
                "status": "complete",
                "total_pages": source.page_count,
                "pages_analysed": sum(len(run) for run in runs),
            })
            self._drawings.append({
                "id": drawing_id,
                "drawing_set_id": set_id,
                "file_name": source.file_name,
                "storage_path": str(entry["path"]),
                "page_count": source.page_count,
                "document_id": entry["document_id"],
            })
            self._documents.append({
                "id": entry["document_id"],
                "file_name": source.file_name,
                "content_sha256": source.content_sha256,
                "page_count": source.page_count,
                "revision_label": source.revision_label,
                "storage_path": str(entry["path"]),
                "byte_size": source.byte_size,
                "source_format": "PDF",
            })
            captured = []
            for run_index, pages in enumerate(runs):
                rows = capture_rows(
                    pages,
                    analysis_run_id=f"a006-design-m2-{index}-{run_index}",
                    drawing_id=drawing_id,
                    drawing_set_id=set_id,
                    project_id=project_id,
                    model=models[run_index],
                )
                for offset, row in enumerate(rows):
                    # Run 0 precedes run 1, so a retry is the later attempt.
                    row["captured_at"] = f"2026-10-29T{run_index:02d}:00:{offset:02d}+00:00"
                captured.extend(rows)
            self._captures[drawing_id] = captured

    def get_project(self, project_id):
        if project_id != self.project_id:
            return None
        return {"id": project_id, "name": "A006 design-source extraction", "status": "review"}

    def drawing_sets_for_project(self, project_id):
        return [dict(row) for row in self._sets if row["project_id"] == project_id]

    def drawings_for_drawing_set(self, drawing_set_id):
        return [dict(row) for row in self._drawings
                if row["drawing_set_id"] == drawing_set_id]

    def page_extraction_captures_for_drawing(self, drawing_id):
        return [dict(row) for row in self._captures.get(drawing_id, ())]

    def project_documents_for_project(self, project_id):
        if project_id != self.project_id:
            return []
        return [dict(row) for row in self._documents]

    def selected_drawing_id_for_document(self, document_id):
        return None


def _pages(path: Path):
    return json.loads(path.read_text())


def design_store() -> OfflineDesignStore:
    entries = []
    for index, (source_id, names) in enumerate(DESIGN_CAPTURES.items(), start=1):
        source = REG.by_id(source_id)
        entries.append({
            "source": source,
            "document_id": f"doc-design-{index}",
            "drawing_id": f"drawing-design-{index}",
            "set_id": f"set-design-{index}",
            "path": SOURCE_PATHS[source_id],
            "runs": [_pages(CAPTURE_DIR / name) for name in names],
            "models": [
                CAPTURE_RUN_MODELS.get((source_id, run_index), "claude-sonnet-4-6")
                for run_index in range(len(names))
            ],
        })
    return OfflineDesignStore(project_id=PROJECT, entries=entries)


def comparison_store() -> OfflineDesignStore:
    entries = []
    for index, (source_id, path) in enumerate(COMPARISON_CAPTURES.items(), start=1):
        source = REG.by_id(source_id)
        entries.append({
            "source": source,
            "document_id": f"doc-comparison-{index}",
            "drawing_id": f"drawing-comparison-{index}",
            "set_id": f"set-comparison-{index}",
            "path": SOURCE_PATHS[source_id],
            "runs": [_pages(path)],
        })
    return OfflineDesignStore(project_id=PROJECT, entries=entries)


def generate():
    return design_source_schedule_for_project(
        PROJECT, "A006",
        repository=design_store(),
        source_reader=lambda document: Path(document.storage_path).read_bytes(),
    )


requires_captures = pytest.mark.skipif(
    not capture_available(), reason="the real design captures are not present")


# ======================================================================================
# 1. The captures are real, complete, and match the registered identities.
# ======================================================================================
@requires_captures
def test_every_admitted_design_page_has_a_capture_and_the_counts_match():
    expected = {
        A1_ARCHITECTURAL_SOURCE_ID: 25,
        A3_ARCHITECTURAL_SOURCE_ID: 58,
        STRUCTURAL_DESIGN_SOURCE_ID: 13,
    }
    for source_id, names in DESIGN_CAPTURES.items():
        runs = [_pages(CAPTURE_DIR / name) for name in names]
        if source_id == A1_ARCHITECTURAL_SOURCE_ID:
            # The first run covers the whole set; the retry run covers only its failures.
            assert [page["page_number"] for page in runs[0]] == list(range(1, 26))
            assert [page["page_number"] for page in runs[1]] == [6, 7, 9]
        elif source_id == STRUCTURAL_DESIGN_SOURCE_ID:
            # The first run covers the whole set; correction 1 re-reads the four
            # schedule pages S100-S103, correction 2 re-reads S401 page 12,
            # correction 3 re-reads the S101-S103 schedule pages for B12/B15/B17,
            # correction 4 re-reads them for B1/B3/B4/B9, and correction 5 re-reads
            # S100/S101/S103 plus S303 for C3/F2/F5/F7.
            assert [page["page_number"] for page in runs[0]] == list(
                range(1, expected[source_id] + 1))
            assert [page["page_number"] for page in runs[1]] == [3, 4, 5, 6]
            assert [page["page_number"] for page in runs[2]] == [12]
            assert [page["page_number"] for page in runs[3]] == [4, 5, 6]
            assert [page["page_number"] for page in runs[4]] == [4, 5, 6]
            assert [page["page_number"] for page in runs[5]] == [3, 4, 6, 11]
            assert [page["page_number"] for page in runs[6]] == [3, 4, 5, 6, 10]
            assert [page["page_number"] for page in runs[7]] == [4]
        else:
            assert [page["page_number"] for page in runs[0]] == list(
                range(1, expected[source_id] + 1))
        for pages in runs:
            assert all(
                1 <= page["page_number"] <= expected[source_id] for page in pages)
            assert all(isinstance(page["parse_failed"], bool) for page in pages)


@requires_captures
def test_the_capture_sources_still_match_the_registry_bytes():
    missing = [str(path) for path in SOURCE_PATHS.values() if not path.exists()]
    if missing:
        pytest.skip(f"the source PDFs are not present: {missing[:1]}")
    for source_id in DESIGN_CAPTURES:
        assert verify_registered_source_file(source_id, SOURCE_PATHS[source_id])


@requires_captures
def test_the_s100_s103_correction_is_a_later_attempt_and_the_original_is_retained():
    """The correction re-reads four pages; it never rewrites the first reading."""
    original = _pages(CAPTURE_DIR / DESIGN_CAPTURES[STRUCTURAL_DESIGN_SOURCE_ID][0])
    corrected = _pages(CAPTURE_DIR / DESIGN_CAPTURES[STRUCTURAL_DESIGN_SOURCE_ID][1])
    original_by_page = {page["page_number"]: page for page in original}
    corrected_by_page = {page["page_number"]: page for page in corrected}

    def sections(page):
        return {member["mark"]: member["section"]
                for member in page["raw_members"]}

    # The FIRST attempt still carries what the model returned, including every misread.
    assert sections(original_by_page[3])["C1"] == "89x5 SHS"
    assert sections(original_by_page[4])["C1"] == "89x5 SHS"
    assert sections(original_by_page[5])["B6"] == "200PFC"
    assert sections(original_by_page[5])["B16"] == "75x6 SHS"
    assert sections(original_by_page[6])["B6"] == "200PFC"
    assert sections(original_by_page[6])["C1"] == "89x5 SHS"

    # The CORRECTION attempt carries the directly-read schedule cells.
    assert sections(corrected_by_page[3])["C1"] == "89x6 SHS"
    assert sections(corrected_by_page[4])["C1"] == "89x6 SHS"
    assert sections(corrected_by_page[5])["B6"] == "250PFC"
    assert sections(corrected_by_page[5])["B16"] == "75x5 SHS"
    assert sections(corrected_by_page[6])["B6"] == "250PFC"
    assert sections(corrected_by_page[6])["C1"] == "89x6 SHS"

    store = design_store()
    structural_drawing_id = next(
        drawing["id"] for drawing_set in store.drawing_sets_for_project(PROJECT)
        for drawing in store.drawings_for_drawing_set(drawing_set["id"])
        if drawing["file_name"] == STRUCTURAL.file_name)
    rows = store.page_extraction_captures_for_drawing(structural_drawing_id)
    attempts = [row for row in rows if row["page_number"] in (3, 4, 5, 6)]
    run_ids = {row["analysis_run_id"] for row in attempts}
    assert len(run_ids) == 7, (
        "the original plus each successive correction must be separate attempts")
    correction_rows = [row for row in attempts
                       if row["model"] == CORRECTION_RUN_MODEL]
    assert {row["page_number"] for row in correction_rows} == {3, 4, 5, 6}

    authoritative = {page["page_number"]: page
                     for page in accumulated_page_mappings(rows)}
    assert sections(authoritative[5])["B6"] == "250PFC"
    assert sections(authoritative[6])["C1"] == "89x6 SHS"
    # A page the correction did not re-read still comes from the first attempt.
    assert authoritative[7]["drawing_number"] == "S104"


@requires_captures
def test_the_b12_b15_b17_correction_is_a_later_attempt_and_preserves_everything_else():
    """S101-S103 all print B12 200x100x5 RHJ, B15 250UC73 and B17 250x250x8 SHS.

    The conflicting readings were capture errors. The correction is a separate later
    attempt: it adds one run, changes only the three section cells on each schedule page,
    and leaves the original and B6/B16/C1 corrections untouched.
    """
    original = _pages(CAPTURE_DIR / DESIGN_CAPTURES[STRUCTURAL_DESIGN_SOURCE_ID][0])
    prior = _pages(CAPTURE_DIR / DESIGN_CAPTURES[STRUCTURAL_DESIGN_SOURCE_ID][1])
    corrected = _pages(CAPTURE_DIR / DESIGN_CAPTURES[STRUCTURAL_DESIGN_SOURCE_ID][3])
    assert [page["page_number"] for page in corrected] == [4, 5, 6]

    original_by_page = {page["page_number"]: page for page in original}
    prior_by_page = {page["page_number"]: page for page in prior}
    corrected_by_page = {page["page_number"]: page for page in corrected}

    def sections(page):
        return {member["mark"]: member["section"]
                for member in page["raw_members"]}

    # The original AI attempt still carries every misread, unchanged.
    assert sections(original_by_page[4])["B17"] == "2500x250x45 SHS"
    assert sections(original_by_page[5])["B12"] == "200x100x5 RHU"
    assert sections(original_by_page[5])["B17"] == "250x250x5 SHS"
    assert sections(original_by_page[6])["B12"] == "200x100x6 RHU"
    assert sections(original_by_page[6])["B15"] == "290UC73"

    # Correction 1 (the B6/B16/C1 pass) still carries those same B12/B15/B17 values.
    assert sections(prior_by_page[4])["B17"] == "2500x250x45 SHS"
    assert sections(prior_by_page[5])["B12"] == "200x100x5 RHU"
    assert sections(prior_by_page[5])["B17"] == "250x250x5 SHS"
    assert sections(prior_by_page[6])["B12"] == "200x100x6 RHU"
    assert sections(prior_by_page[6])["B15"] == "290UC73"

    # Correction 3 records what all three source schedule cells actually print.
    for page_number in (4, 5, 6):
        assert sections(corrected_by_page[page_number])["B12"] == "200x100x5 RHJ"
        assert sections(corrected_by_page[page_number])["B15"] == "250UC73"
        assert sections(corrected_by_page[page_number])["B17"] == "250x250x8 SHS"

    # Every page-level field and every other member is carried forward unchanged.
    for page_number in (4, 5, 6):
        before = prior_by_page[page_number]
        after = corrected_by_page[page_number]
        for name in ("drawing_number", "drawing_title", "revision", "parse_failed",
                     "stop_reason", "raw_response_excerpt", "response_shape",
                     "source_region", "raw_connections"):
            assert after[name] == before[name], (page_number, name)
        before_others = [m for m in before["raw_members"]
                         if m["mark"] not in ("B12", "B15", "B17")]
        after_others = [m for m in after["raw_members"]
                        if m["mark"] not in ("B12", "B15", "B17")]
        assert after_others == before_others, page_number

    store = design_store()
    structural_drawing_id = next(
        drawing["id"] for drawing_set in store.drawing_sets_for_project(PROJECT)
        for drawing in store.drawings_for_drawing_set(drawing_set["id"])
        if drawing["file_name"] == STRUCTURAL.file_name)
    rows = store.page_extraction_captures_for_drawing(structural_drawing_id)
    schedule_attempts = [row for row in rows if row["page_number"] in (4, 5, 6)]
    assert len({row["analysis_run_id"] for row in schedule_attempts}) == 7
    correction_rows = [row for row in schedule_attempts
                       if row["model"] == CORRECTION_RUN_MODEL]
    assert {row["page_number"] for row in correction_rows} == {4, 5, 6}

    authoritative = {page["page_number"]: page
                     for page in accumulated_page_mappings(rows)}
    for page_number in (4, 5, 6):
        assert sections(authoritative[page_number])["B12"] == "200x100x5 RHJ"
        assert sections(authoritative[page_number])["B15"] == "250UC73"
        assert sections(authoritative[page_number])["B17"] == "250x250x8 SHS"
    # A later page-specific correction still wins where this run did not read the page.
    assert sections(authoritative[3])["C1"] == "89x6 SHS"
    assert sections(authoritative[12])["B16"] == "75x5 SHS"
    assert authoritative[7]["drawing_number"] == "S104"


@requires_captures
def test_the_b12_b15_b17_correction_manifest_pins_the_admitted_source():
    """The correction is tied to the registered source bytes and the pages it re-read."""
    manifest = json.loads(
        (CAPTURE_DIR / "a006-b12-b15-b17-capture-corrections.json").read_text())
    assert manifest["source"]["registered_source_id"] == STRUCTURAL.source_id
    assert manifest["source"]["content_sha256"] == STRUCTURAL.content_sha256
    assert manifest["source"]["page_count"] == STRUCTURAL.page_count
    assert {page["page_number"] for page in manifest["source"]["pages_read"]} == {
        4, 5, 6, 12}
    assert {page["drawing_number"] for page in manifest["source"]["pages_read"]} == {
        "S101", "S102", "S103", "S401"}
    assert len(manifest["corrections"]) == 5
    assert {correction["page_number"] for correction in manifest["corrections"]} == {
        4, 5, 6}
    assert {correction["mark"] for correction in manifest["corrections"]} == {
        "B12", "B15", "B17"}
    assert all(correction["classification"] == "CAPTURE_ERROR"
               for correction in manifest["corrections"])
    assert all(correction["corrected_reading_recorded_in"]
               == "38958_structural_page_extractions_correction3.json"
               for correction in manifest["corrections"])
    assert verify_registered_source_file(
        STRUCTURAL_DESIGN_SOURCE_ID, SOURCE_PATHS[STRUCTURAL_DESIGN_SOURCE_ID])


@requires_captures
def test_the_b1_b3_b4_b9_correction_is_a_later_attempt_and_preserves_everything_else():
    """S101-S103 all print the same B1/B3/B4/B9 values.

    B1: 2/190x45 + 180x6 PL, M12 BOLTS STAGGERED - 600 CRS
    B3: 2/190x45 SG8
    B4: 2/140x45 SG8
    B9: 2/290x45 SG8

    The conflicting readings were capture errors. The correction is a separate later
    attempt: it adds one run, changes only those section cells, and preserves correction3's
    B12/B15/B17 readings and every other member.
    """
    original = _pages(CAPTURE_DIR / DESIGN_CAPTURES[STRUCTURAL_DESIGN_SOURCE_ID][0])
    prior = _pages(CAPTURE_DIR / DESIGN_CAPTURES[STRUCTURAL_DESIGN_SOURCE_ID][3])
    corrected = _pages(CAPTURE_DIR / DESIGN_CAPTURES[STRUCTURAL_DESIGN_SOURCE_ID][4])
    assert [page["page_number"] for page in corrected] == [4, 5, 6]

    original_by_page = {page["page_number"]: page for page in original}
    prior_by_page = {page["page_number"]: page for page in prior}
    corrected_by_page = {page["page_number"]: page for page in corrected}

    def sections(page):
        return {member["mark"]: member["section"]
                for member in page["raw_members"]}

    B1 = "2/190x45 + 180x6 PL, M12 BOLTS STAGGERED - 600 CRS"
    B3 = "2/190x45 SG8"
    B4 = "2/140x45 SG8"
    B9 = "2/290x45 SG8"

    # The original AI attempt still carries every misread, unchanged.
    assert sections(original_by_page[4])["B1"] is None
    assert sections(original_by_page[4])["B3"] == "200UB30"
    assert sections(original_by_page[4])["B4"] == "310x45 SG8"
    assert sections(original_by_page[4])["B9"] == "2/190x45 SG8"
    assert sections(original_by_page[6])["B1"] == (
        "2/180x45 PL, M12 BOLTS STAGGERED - 600 CRS")
    assert sections(original_by_page[6])["B3"] == "2/180x45 SG8"
    assert sections(original_by_page[6])["B4"] == "2/90x45 SG8"

    # Correction 3 (the B12/B15/B17 pass) still carries those same B1/B3/B4/B9 values.
    assert sections(prior_by_page[4])["B1"] is None
    assert sections(prior_by_page[4])["B3"] == "200UB30"
    assert sections(prior_by_page[4])["B4"] == "310x45 SG8"
    assert sections(prior_by_page[4])["B9"] == "2/190x45 SG8"
    assert sections(prior_by_page[6])["B1"] == (
        "2/180x45 PL, M12 BOLTS STAGGERED - 600 CRS")
    assert sections(prior_by_page[6])["B3"] == "2/180x45 SG8"
    assert sections(prior_by_page[6])["B4"] == "2/90x45 SG8"

    # Correction 4 records what all three source schedule cells actually print.
    for page_number in (4, 5, 6):
        assert sections(corrected_by_page[page_number])["B1"] == B1
        assert sections(corrected_by_page[page_number])["B3"] == B3
        assert sections(corrected_by_page[page_number])["B4"] == B4
        assert sections(corrected_by_page[page_number])["B9"] == B9
        # Correction3's B12/B15/B17 readings are carried forward exactly.
        assert sections(corrected_by_page[page_number])["B12"] == "200x100x5 RHJ"
        assert sections(corrected_by_page[page_number])["B15"] == "250UC73"
        assert sections(corrected_by_page[page_number])["B17"] == "250x250x8 SHS"

    # Every page-level field and every other member is carried forward unchanged.
    for page_number in (4, 5, 6):
        before = prior_by_page[page_number]
        after = corrected_by_page[page_number]
        for name in ("drawing_number", "drawing_title", "revision", "parse_failed",
                     "stop_reason", "raw_response_excerpt", "response_shape",
                     "source_region", "raw_connections"):
            assert after[name] == before[name], (page_number, name)
        before_others = [m for m in before["raw_members"]
                         if m["mark"] not in ("B1", "B3", "B4", "B9")]
        after_others = [m for m in after["raw_members"]
                        if m["mark"] not in ("B1", "B3", "B4", "B9")]
        assert after_others == before_others, page_number

    store = design_store()
    structural_drawing_id = next(
        drawing["id"] for drawing_set in store.drawing_sets_for_project(PROJECT)
        for drawing in store.drawings_for_drawing_set(drawing_set["id"])
        if drawing["file_name"] == STRUCTURAL.file_name)
    rows = store.page_extraction_captures_for_drawing(structural_drawing_id)
    schedule_attempts = [row for row in rows if row["page_number"] in (4, 5, 6)]
    assert len({row["analysis_run_id"] for row in schedule_attempts}) == 7
    correction_rows = [row for row in schedule_attempts
                       if row["model"] == CORRECTION_RUN_MODEL]
    assert {row["page_number"] for row in correction_rows} == {4, 5, 6}

    authoritative = {page["page_number"]: page
                     for page in accumulated_page_mappings(rows)}
    for page_number in (4, 5, 6):
        assert sections(authoritative[page_number])["B1"] == B1
        assert sections(authoritative[page_number])["B3"] == B3
        assert sections(authoritative[page_number])["B4"] == B4
        assert sections(authoritative[page_number])["B9"] == B9
    # Later page-specific corrections still win where this run did not read the page.
    assert sections(authoritative[3])["C1"] == "89x6 SHS"
    assert sections(authoritative[12])["B16"] == "75x5 SHS"
    assert authoritative[7]["drawing_number"] == "S104"


@requires_captures
def test_the_b1_b3_b4_b9_correction_manifest_pins_the_admitted_source():
    """The correction is tied to the registered source bytes and the pages it re-read."""
    manifest = json.loads(
        (CAPTURE_DIR / "a006-b1-b3-b4-b9-capture-corrections.json").read_text())
    assert manifest["source"]["registered_source_id"] == STRUCTURAL.source_id
    assert manifest["source"]["content_sha256"] == STRUCTURAL.content_sha256
    assert manifest["source"]["page_count"] == STRUCTURAL.page_count
    assert {page["page_number"] for page in manifest["source"]["pages_read"]} == {4, 5, 6}
    assert {page["drawing_number"] for page in manifest["source"]["pages_read"]} == {
        "S101", "S102", "S103"}
    assert len(manifest["corrections"]) == 7
    assert {correction["page_number"] for correction in manifest["corrections"]} == {4, 6}
    assert {correction["mark"] for correction in manifest["corrections"]} == {
        "B1", "B3", "B4", "B9"}
    assert all(correction["classification"] == "CAPTURE_ERROR"
               for correction in manifest["corrections"])
    assert all(correction["corrected_reading_recorded_in"]
               == "38958_structural_page_extractions_correction4.json"
               for correction in manifest["corrections"])
    assert all("38958_structural_page_extractions_correction3.json"
               in correction["previous_reading_retained_in"]
               for correction in manifest["corrections"])
    assert verify_registered_source_file(
        STRUCTURAL_DESIGN_SOURCE_ID, SOURCE_PATHS[STRUCTURAL_DESIGN_SOURCE_ID])


@requires_captures
def test_the_c3_f2_f5_f7_correction_is_a_later_attempt_and_preserves_everything_else():
    """S100-S103 schedules agree on C3/F2/F5/F7; S303 detail 23 states no F7 section.

    C3: 3/90x45 SG8
    F2: 400Wx300D STRIP FOOTING, REFER 7/S301
    F5: 1000SQx300 PAD
    F7: 125 SENTON POST IN 300Øx600D FTG
    """
    original = _pages(CAPTURE_DIR / DESIGN_CAPTURES[STRUCTURAL_DESIGN_SOURCE_ID][0])
    corr1 = _pages(CAPTURE_DIR / DESIGN_CAPTURES[STRUCTURAL_DESIGN_SOURCE_ID][1])
    corr4 = _pages(CAPTURE_DIR / DESIGN_CAPTURES[STRUCTURAL_DESIGN_SOURCE_ID][4])
    corrected = _pages(CAPTURE_DIR / DESIGN_CAPTURES[STRUCTURAL_DESIGN_SOURCE_ID][5])
    assert [page["page_number"] for page in corrected] == [3, 4, 6, 11]

    original_by_page = {page["page_number"]: page for page in original}
    corr1_by_page = {page["page_number"]: page for page in corr1}
    corr4_by_page = {page["page_number"]: page for page in corr4}
    prior_by_page = {3: corr1_by_page[3], 4: corr4_by_page[4],
                     6: corr4_by_page[6], 11: original_by_page[11]}
    corrected_by_page = {page["page_number"]: page for page in corrected}

    def members(page):
        return {member["mark"]: member for member in page["raw_members"]}

    F7 = "125 SENTON POST IN 300Øx600D FTG"

    # The original attempt still carries every misread, unchanged.
    assert members(original_by_page[3])["F7"]["section"] == (
        "125 SENTON POST IN 300Wx600D FTG")
    assert members(original_by_page[3])["F2"]["detail_reference"] == "1/S301"
    assert members(original_by_page[4])["C3"]["section"] == "390x45 SG8"
    assert members(original_by_page[4])["F2"]["section"] == (
        "400W x 300D STRIP FOOTING")
    assert members(original_by_page[4])["F2"]["detail_reference"] == "TS301"
    assert members(original_by_page[4])["F2"]["grid_reference"] == "TS301"
    assert members(original_by_page[4])["F5"]["section"] == "1000Dx200 PAD"
    assert members(original_by_page[4])["F7"]["section"] == (
        "125 SENTON POST IN 300Wx600D FTG")
    assert members(original_by_page[6])["F7"]["section"] == (
        "125 SENTON POST IN 3000x600D FTG")
    assert members(original_by_page[11])["F7"]["section"] == "190x45 BNDRY JOIST"

    # The prior attempts retain those values too; correction1 also has C1 89x6 SHS.
    assert members(corr1_by_page[3])["C1"]["section"] == "89x6 SHS"
    assert members(corr1_by_page[3])["F7"]["section"] == (
        "125 SENTON POST IN 300Wx600D FTG")
    assert members(corr4_by_page[4])["C3"]["section"] == "390x45 SG8"
    assert members(corr4_by_page[6])["F7"]["section"] == (
        "125 SENTON POST IN 3000x600D FTG")

    # Correction 5 records what the source cells actually print.
    assert members(corrected_by_page[3])["F7"]["section"] == F7
    assert members(corrected_by_page[3])["F2"]["detail_reference"] == "7/S301"
    assert members(corrected_by_page[4])["C3"]["section"] == "3/90x45 SG8"
    assert members(corrected_by_page[4])["F2"]["section"] == (
        "400Wx300D STRIP FOOTING")
    assert members(corrected_by_page[4])["F2"]["detail_reference"] == "7/S301"
    assert members(corrected_by_page[4])["F2"]["grid_reference"] is None
    assert members(corrected_by_page[4])["F5"]["section"] == "1000SQx300 PAD"
    assert members(corrected_by_page[4])["F7"]["section"] == F7
    assert members(corrected_by_page[6])["F7"]["section"] == F7
    # Detail 23 labels the boundary joist separately and does not state F7's section.
    assert members(corrected_by_page[11])["F7"]["section"] is None
    assert members(corrected_by_page[11])["F7"]["detail_reference"] == "23/S101"

    # Every page-level field and every other member is carried forward unchanged.
    for page_number in (3, 4, 6, 11):
        before = prior_by_page[page_number]
        after = corrected_by_page[page_number]
        for name in ("drawing_number", "drawing_title", "revision", "parse_failed",
                     "stop_reason", "raw_response_excerpt", "response_shape",
                     "source_region", "raw_connections"):
            assert after[name] == before[name], (page_number, name)
        if page_number == 11:
            changed = {"F7"}
        elif page_number == 3:
            changed = {"F2", "F7"}
        else:
            changed = {"C3", "F2", "F5", "F7"}
        before_others = [m for m in before["raw_members"] if m["mark"] not in changed]
        after_others = [m for m in after["raw_members"] if m["mark"] not in changed]
        assert after_others == before_others, page_number

    # Correction4's B* corrections and correction1's C1 correction survive.
    for page_number in (4, 6):
        for mark, section in (
                ("B1", "2/190x45 + 180x6 PL, M12 BOLTS STAGGERED - 600 CRS"),
                ("B3", "2/190x45 SG8"), ("B4", "2/140x45 SG8"),
                ("B9", "2/290x45 SG8"), ("B12", "200x100x5 RHJ"),
                ("B15", "250UC73"), ("B17", "250x250x8 SHS")):
            assert members(corrected_by_page[page_number])[mark]["section"] == section
    assert members(corrected_by_page[3])["C1"]["section"] == "89x6 SHS"

    store = design_store()
    structural_drawing_id = next(
        drawing["id"] for drawing_set in store.drawing_sets_for_project(PROJECT)
        for drawing in store.drawings_for_drawing_set(drawing_set["id"])
        if drawing["file_name"] == STRUCTURAL.file_name)
    rows = store.page_extraction_captures_for_drawing(structural_drawing_id)
    attempts_3_6 = [row for row in rows if row["page_number"] in (3, 4, 5, 6)]
    assert len({row["analysis_run_id"] for row in attempts_3_6}) == 7

    authoritative = {page["page_number"]: page
                     for page in accumulated_page_mappings(rows)}
    for page_number in (3, 4, 6):
        assert members(authoritative[page_number])["F7"]["section"] == F7
    assert members(authoritative[11])["F7"]["section"] is None
    assert members(authoritative[4])["C3"]["section"] == "3/90x45 SG8"
    assert members(authoritative[4])["F5"]["section"] == "1000SQx300 PAD"
    assert members(authoritative[4])["F2"]["section"] == "400Wx300D STRIP FOOTING"
    assert members(authoritative[4])["F2"]["detail_reference"] == "7/S301"
    # Page 5 was not part of this run; its prior corrected reading stands.
    assert members(authoritative[5])["C3"]["section"] == "3/90x45 SG8"
    assert members(authoritative[12])["B16"]["section"] == "75x5 SHS"
    assert authoritative[7]["drawing_number"] == "S104"


@requires_captures
def test_the_c3_f2_f5_f7_correction_manifest_pins_the_admitted_source():
    manifest = json.loads(
        (CAPTURE_DIR / "a006-c3-f2-f5-f7-capture-corrections.json").read_text())
    assert manifest["source"]["registered_source_id"] == STRUCTURAL.source_id
    assert manifest["source"]["content_sha256"] == STRUCTURAL.content_sha256
    assert manifest["source"]["page_count"] == STRUCTURAL.page_count
    assert {page["page_number"] for page in manifest["source"]["pages_read"]} == {
        3, 4, 5, 6, 11}
    assert {page["drawing_number"] for page in manifest["source"]["pages_read"]} == {
        "S100", "S101", "S102", "S103", "S303"}
    assert len(manifest["corrections"]) == 10
    assert {correction["mark"] for correction in manifest["corrections"]} == {
        "C3", "F2", "F5", "F7"}
    assert {correction["field"] for correction in manifest["corrections"]} == {
        "section", "detail_reference", "grid_reference"}
    assert all(correction["classification"] == "CAPTURE_ERROR"
               for correction in manifest["corrections"])
    assert all(correction["corrected_reading_recorded_in"]
               == "38958_structural_page_extractions_correction5.json"
               for correction in manifest["corrections"])
    # The F7 S303 correction records an explicit absence, not a chosen section.
    s303 = [correction for correction in manifest["corrections"]
            if correction["page_number"] == 11]
    assert len(s303) == 1
    assert s303[0]["mark"] == "F7"
    assert s303[0]["corrected_reading"] is None
    assert s303[0]["previous_reading"] == "190x45 BNDRY JOIST"
    f2_grid = [correction for correction in manifest["corrections"]
               if correction["mark"] == "F2"
               and correction["field"] == "grid_reference"]
    assert len(f2_grid) == 1
    assert f2_grid[0]["previous_reading"] == "TS301"
    assert f2_grid[0]["corrected_reading"] is None
    assert verify_registered_source_file(
        STRUCTURAL_DESIGN_SOURCE_ID, SOURCE_PATHS[STRUCTURAL_DESIGN_SOURCE_ID])


@requires_captures
def test_the_fs1_j1_j2_p1_r1_r2_w2_correction_is_a_later_attempt_and_preserves_the_rest():
    """S100-S103 schedules agree on the final seven marks; S302 detail 18 states P1's section."""
    original = _pages(CAPTURE_DIR / DESIGN_CAPTURES[STRUCTURAL_DESIGN_SOURCE_ID][0])
    corr4 = _pages(CAPTURE_DIR / DESIGN_CAPTURES[STRUCTURAL_DESIGN_SOURCE_ID][4])
    corr5 = _pages(CAPTURE_DIR / DESIGN_CAPTURES[STRUCTURAL_DESIGN_SOURCE_ID][5])
    corrected = _pages(CAPTURE_DIR / DESIGN_CAPTURES[STRUCTURAL_DESIGN_SOURCE_ID][6])
    assert [page["page_number"] for page in corrected] == [3, 4, 5, 6, 10]

    original_by_page = {page["page_number"]: page for page in original}
    corr4_by_page = {page["page_number"]: page for page in corr4}
    corr5_by_page = {page["page_number"]: page for page in corr5}
    prior_by_page = {3: corr5_by_page[3], 4: corr5_by_page[4],
                     5: corr4_by_page[5], 6: corr5_by_page[6],
                     10: original_by_page[10]}
    corrected_by_page = {page["page_number"]: page for page in corrected}

    def members(page):
        return {member["mark"]: member for member in page["raw_members"]}

    FS1 = "125 RIBS - 900 CRS + 25 TIMBER + 100 TOPPING, 1 LAYER SE62 MESH - 30 TOP CVR"
    W2 = "200 BLOCK WALL , HD16 - 400 (V), HD12 - 400 (H)"

    # The original attempt still carries every misread, unchanged.
    assert members(original_by_page[3])["W2"]["section"] == (
        "200 BLOCK WALL, HD16 - 400 (V), HD12 - 400 (H)")
    assert members(original_by_page[3])["P1"]["section"] == "450Ø PILE"
    assert members(original_by_page[3])["P1"]["detail_reference"] == "16/S302"
    assert members(original_by_page[4])["FS1"]["section"] == (
        "135 R8B - 900 CRS + 25 TIMBER + 100 TOPPING, 2 LAYER SE62 MESH - 30 TOP CVR")
    assert members(original_by_page[4])["R2"]["section"] == "240x45 SG8 - 400 CRS"
    assert members(original_by_page[4])["W2"]["section"] == (
        "200 BLOCK WALL, HD15 - 400 (V), HD12 - 400 (H)")
    assert members(original_by_page[5])["J1"]["section"] == "240x45 SG8 - 600 CRS"
    assert members(original_by_page[5])["J2"]["section"] == "190x45 SG8 - 600 CRS"
    assert members(original_by_page[5])["P1"]["section"] == "400x8 PILE REFER 19/S302"
    assert members(original_by_page[5])["P1"]["detail_reference"] == "19/S302"
    assert members(original_by_page[6])["R1"]["section"] == "140x45 SG8 - 450 CRS"
    assert members(original_by_page[6])["FS1"]["section"] == (
        "125 RIB - 800 CRS + 25 TIMBER + 100 TOPPING, 1 LAYER SE62 MESH- 30 TOP CVR")
    assert members(original_by_page[6])["W2"]["section"] == (
        "200 BLOCK WALL - HD16 - 400 (V), HD12 - 400 (H)")
    assert members(original_by_page[6])["P1"]["section"] == "400D PILE"
    assert members(original_by_page[6])["P1"]["detail_reference"] == "19/S302"
    assert members(original_by_page[10])["P1"]["section"] is None
    assert members(original_by_page[10])["P1"]["length_mm"] == 4000

    # Correction 5 (p3/p4/p6) and correction 4 (p5) retain those values.
    assert members(corr5_by_page[3])["P1"]["section"] == "450Ø PILE"
    assert members(corr5_by_page[4])["R2"]["section"] == "240x45 SG8 - 400 CRS"
    assert members(corr4_by_page[5])["J1"]["section"] == "240x45 SG8 - 600 CRS"
    assert members(corr5_by_page[6])["R1"]["section"] == "140x45 SG8 - 450 CRS"

    # Correction 6 records what the source cells actually print.
    assert members(corrected_by_page[3])["W2"]["section"] == W2
    assert members(corrected_by_page[3])["P1"]["section"] == "400Ø PILE"
    assert members(corrected_by_page[3])["P1"]["detail_reference"] == "18/S302"
    assert members(corrected_by_page[4])["FS1"]["section"] == FS1
    assert members(corrected_by_page[4])["R2"]["section"] == "240x45 SG8 - 450 CRS"
    assert members(corrected_by_page[4])["W2"]["section"] == W2
    assert members(corrected_by_page[5])["J1"]["section"] == "240x45 SG8 - 400 CRS"
    assert members(corrected_by_page[5])["J2"]["section"] == "190x45 SG8 - 400 CRS"
    assert members(corrected_by_page[5])["W2"]["section"] == W2
    assert members(corrected_by_page[5])["P1"]["section"] == "400Ø PILE"
    assert members(corrected_by_page[5])["P1"]["detail_reference"] == "18/S302"
    assert members(corrected_by_page[6])["R1"]["section"] == "140x45 SG8 - 900 CRS"
    assert members(corrected_by_page[6])["FS1"]["section"] == FS1
    assert members(corrected_by_page[6])["W2"]["section"] == W2
    assert members(corrected_by_page[6])["P1"]["section"] == "400Ø PILE"
    assert members(corrected_by_page[6])["P1"]["detail_reference"] == "18/S302"
    assert members(corrected_by_page[10])["P1"]["section"] == "400Ø PILE"
    assert members(corrected_by_page[10])["P1"]["length_mm"] is None
    assert members(corrected_by_page[10])["P1"]["detail_reference"] == "18/S101"
    # S102 prints FS1 but the capture omitted the row; this run does not add rows.
    assert "FS1" not in members(corrected_by_page[5])

    # Every page-level field and every other member is carried forward unchanged.
    changed_by_page = {
        3: {"W2", "P1"},
        4: {"FS1", "R2", "W2"},
        5: {"J1", "J2", "W2", "P1"},
        6: {"R1", "FS1", "W2", "P1"},
        10: {"P1"},
    }
    for page_number in (3, 4, 5, 6, 10):
        before = prior_by_page[page_number]
        after = corrected_by_page[page_number]
        for name in ("drawing_number", "drawing_title", "revision", "parse_failed",
                     "stop_reason", "raw_response_excerpt", "response_shape",
                     "source_region", "raw_connections"):
            assert after[name] == before[name], (page_number, name)
        changed = changed_by_page[page_number]
        before_others = [m for m in before["raw_members"] if m["mark"] not in changed]
        after_others = [m for m in after["raw_members"] if m["mark"] not in changed]
        assert after_others == before_others, page_number

    # Earlier corrections survive.
    assert members(corrected_by_page[3])["C1"]["section"] == "89x6 SHS"
    assert members(corrected_by_page[3])["F2"]["detail_reference"] == "7/S301"
    assert members(corrected_by_page[3])["F7"]["section"] == (
        "125 SENTON POST IN 300Øx600D FTG")
    for page_number in (4, 5, 6):
        assert members(corrected_by_page[page_number])["C3"]["section"] == "3/90x45 SG8"
    for page_number in (4, 5, 6):
        for mark, section in (
                ("B1", "2/190x45 + 180x6 PL, M12 BOLTS STAGGERED - 600 CRS"),
                ("B3", "2/190x45 SG8"), ("B4", "2/140x45 SG8"),
                ("B9", "2/290x45 SG8"), ("B12", "200x100x5 RHJ"),
                ("B15", "250UC73"), ("B17", "250x250x8 SHS")):
            assert members(corrected_by_page[page_number])[mark]["section"] == section

    store = design_store()
    structural_drawing_id = next(
        drawing["id"] for drawing_set in store.drawing_sets_for_project(PROJECT)
        for drawing in store.drawings_for_drawing_set(drawing_set["id"])
        if drawing["file_name"] == STRUCTURAL.file_name)
    rows = store.page_extraction_captures_for_drawing(structural_drawing_id)
    attempts_3_6 = [row for row in rows if row["page_number"] in (3, 4, 5, 6)]
    assert len({row["analysis_run_id"] for row in attempts_3_6}) == 7

    authoritative = {page["page_number"]: page
                     for page in accumulated_page_mappings(rows)}
    for page_number in (3, 4, 5, 6):
        assert members(authoritative[page_number])["W2"]["section"] == W2
    for page_number in (3, 4, 5, 6, 10):
        assert members(authoritative[page_number])["P1"]["section"] == "400Ø PILE"
    assert members(authoritative[4])["FS1"]["section"] == FS1
    assert members(authoritative[6])["FS1"]["section"] == FS1
    assert members(authoritative[5])["J1"]["section"] == "240x45 SG8 - 400 CRS"
    assert members(authoritative[5])["J2"]["section"] == "190x45 SG8 - 400 CRS"
    assert members(authoritative[6])["R1"]["section"] == "140x45 SG8 - 900 CRS"
    assert members(authoritative[4])["R2"]["section"] == "240x45 SG8 - 450 CRS"
    assert members(authoritative[11])["F7"]["section"] is None
    assert members(authoritative[12])["B16"]["section"] == "75x5 SHS"
    assert authoritative[7]["drawing_number"] == "S104"


@requires_captures
def test_the_fs1_j1_j2_p1_r1_r2_w2_correction_manifest_pins_the_admitted_source():
    manifest = json.loads(
        (CAPTURE_DIR / "a006-fs1-j1-j2-p1-r1-r2-w2-capture-corrections.json").read_text())
    assert manifest["source"]["registered_source_id"] == STRUCTURAL.source_id
    assert manifest["source"]["content_sha256"] == STRUCTURAL.content_sha256
    assert manifest["source"]["page_count"] == STRUCTURAL.page_count
    assert {page["page_number"] for page in manifest["source"]["pages_read"]} == {
        3, 4, 5, 6, 10}
    assert {page["drawing_number"] for page in manifest["source"]["pages_read"]} == {
        "S100", "S101", "S102", "S103", "S302"}
    assert len(manifest["corrections"]) == 18
    assert {correction["mark"] for correction in manifest["corrections"]} == {
        "FS1", "J1", "J2", "P1", "R1", "R2", "W2"}
    assert {correction["field"] for correction in manifest["corrections"]} == {
        "section", "detail_reference", "length_mm"}
    assert all(correction["classification"] == "CAPTURE_ERROR"
               for correction in manifest["corrections"])
    assert all(correction["corrected_reading_recorded_in"]
               == "38958_structural_page_extractions_correction6.json"
               for correction in manifest["corrections"])
    p1_detail = [correction for correction in manifest["corrections"]
                 if correction["mark"] == "P1"
                 and correction["field"] == "detail_reference"]
    assert len(p1_detail) == 3
    p1_s302 = [correction for correction in manifest["corrections"]
               if correction["mark"] == "P1"
               and correction["page_number"] == 10
               and correction["field"] == "section"]
    assert len(p1_s302) == 1
    assert p1_s302[0]["previous_reading"] is None
    assert p1_s302[0]["corrected_reading"] == "400Ø PILE"
    p1_length = [correction for correction in manifest["corrections"]
                 if correction["mark"] == "P1"
                 and correction["field"] == "length_mm"]
    assert len(p1_length) == 1
    assert p1_length[0]["previous_reading"] == 4000
    assert p1_length[0]["corrected_reading"] is None
    omission = manifest["observed_omission"]
    assert omission["mark"] == "FS1"
    assert omission["page_number"] == 5
    assert "does not add a new capture row" in omission["statement"]
    assert verify_registered_source_file(
        STRUCTURAL_DESIGN_SOURCE_ID, SOURCE_PATHS[STRUCTURAL_DESIGN_SOURCE_ID])


@requires_captures
def test_the_b13_correction_is_a_later_attempt_and_preserves_the_rest_of_page_4():
    """S101 page 4 prints B13's block-lintel section; the capture recorded none."""
    original = _pages(CAPTURE_DIR / DESIGN_CAPTURES[STRUCTURAL_DESIGN_SOURCE_ID][0])
    corr6 = _pages(CAPTURE_DIR / DESIGN_CAPTURES[STRUCTURAL_DESIGN_SOURCE_ID][6])
    corrected = _pages(CAPTURE_DIR / DESIGN_CAPTURES[STRUCTURAL_DESIGN_SOURCE_ID][7])
    assert [page["page_number"] for page in corrected] == [4]

    original_page = next(page for page in original if page["page_number"] == 4)
    prior_page = next(page for page in corr6 if page["page_number"] == 4)
    corrected_page = corrected[0]
    B13 = "400x190 BLOCK LINTEL, 4 - D12 + R6 STPS - 200 CRS"

    def members(page):
        return {member["mark"]: member for member in page["raw_members"]}

    assert members(original_page)["B13"]["section"] is None
    assert members(prior_page)["B13"]["section"] is None
    assert members(corrected_page)["B13"]["section"] == B13

    # Every page-level field and every other member is carried forward unchanged.
    for name in ("drawing_number", "drawing_title", "revision", "parse_failed",
                 "stop_reason", "raw_response_excerpt", "response_shape",
                 "source_region", "raw_connections"):
        assert corrected_page[name] == prior_page[name], name
    before_others = [m for m in prior_page["raw_members"] if m["mark"] != "B13"]
    after_others = [m for m in corrected_page["raw_members"] if m["mark"] != "B13"]
    assert after_others == before_others

    # Correction6's other page-4 readings survive.
    for mark, section in (
            ("B1", "2/190x45 + 180x6 PL, M12 BOLTS STAGGERED - 600 CRS"),
            ("B3", "2/190x45 SG8"), ("B4", "2/140x45 SG8"),
            ("B9", "2/290x45 SG8"), ("B12", "200x100x5 RHJ"),
            ("B15", "250UC73"), ("B16", "75x5 SHS"), ("B17", "250x250x8 SHS"),
            ("C3", "3/90x45 SG8"), ("F2", "400Wx300D STRIP FOOTING"),
            ("F5", "1000SQx300 PAD"),
            ("F7", "125 SENTON POST IN 300Øx600D FTG"),
            ("FS1", "125 RIBS - 900 CRS + 25 TIMBER + 100 TOPPING, 1 LAYER SE62 MESH - 30 TOP CVR"),
            ("R2", "240x45 SG8 - 450 CRS"),
            ("W2", "200 BLOCK WALL , HD16 - 400 (V), HD12 - 400 (H)")):
        assert members(corrected_page)[mark]["section"] == section, mark
    assert members(corrected_page)["P1"]["section"] == "400Ø PILE"

    store = design_store()
    structural_drawing_id = next(
        drawing["id"] for drawing_set in store.drawing_sets_for_project(PROJECT)
        for drawing in store.drawings_for_drawing_set(drawing_set["id"])
        if drawing["file_name"] == STRUCTURAL.file_name)
    rows = store.page_extraction_captures_for_drawing(structural_drawing_id)
    schedule_attempts = [row for row in rows if row["page_number"] in (4, 5, 6)]
    assert len({row["analysis_run_id"] for row in schedule_attempts}) == 7
    authoritative = {page["page_number"]: page
                     for page in accumulated_page_mappings(rows)}
    for page_number in (4, 5, 6):
        assert members(authoritative[page_number])["B13"]["section"] == B13
    assert members(authoritative[11])["F7"]["section"] is None
    assert members(authoritative[12])["B16"]["section"] == "75x5 SHS"


@requires_captures
def test_the_b13_correction_manifest_pins_the_admitted_source():
    manifest = json.loads(
        (CAPTURE_DIR / "a006-b13-capture-correction.json").read_text())
    assert manifest["source"]["registered_source_id"] == STRUCTURAL.source_id
    assert manifest["source"]["content_sha256"] == STRUCTURAL.content_sha256
    assert manifest["source"]["page_count"] == STRUCTURAL.page_count
    assert len(manifest["corrections"]) == 1
    correction = manifest["corrections"][0]
    assert correction["mark"] == "B13"
    assert correction["page_number"] == 4
    assert correction["drawing_number"] == "S101"
    assert correction["field"] == "section"
    assert correction["previous_reading"] is None
    assert correction["corrected_reading"] == (
        "400x190 BLOCK LINTEL, 4 - D12 + R6 STPS - 200 CRS")
    assert correction["corrected_reading_recorded_in"] == (
        "38958_structural_page_extractions_correction7.json")
    assert verify_registered_source_file(
        STRUCTURAL_DESIGN_SOURCE_ID, SOURCE_PATHS[STRUCTURAL_DESIGN_SOURCE_ID])


@requires_captures
def test_the_b17_and_f7_incomplete_evidence_is_recorded_without_a_correction():
    evidence = json.loads(
        (CAPTURE_DIR / "a006-b17-f7-incomplete-evidence.json").read_text())
    by_mark = {item["mark"]: item for item in evidence["members"]}
    assert set(by_mark) == {"B17", "F7"}
    b17 = by_mark["B17"]
    assert b17["status"] == "INCOMPLETE"
    assert b17["disposition"] == "INSUFFICIENT_EVIDENCE"
    assert b17["sections"] == ["250x250x8 SHS"]
    assert any(observation["drawing_number"] == "S401"
               and observation["section"] is None
               and "250 SHS" in observation["printed_note"]
               for observation in b17["observations"])
    f7 = by_mark["F7"]
    assert f7["status"] == "INCOMPLETE"
    assert f7["disposition"] == "INSUFFICIENT_EVIDENCE"
    assert f7["sections"] == ["125 SENTON POST IN 300Øx600D FTG"]
    assert any(observation["drawing_number"] == "S303"
               and observation["section"] is None
               and "190x45 BNDRY JOIST" in observation["printed_note"]
               for observation in f7["observations"])
    assert any("No new capture correction is made" in note
               for note in evidence["notes"])


@requires_captures
def test_the_s401_b16_detail_correction_is_a_later_attempt_and_original_is_retained():
    """Detail 38 states 75x5 SHS; only B16's missing section is corrected."""
    original = _pages(CAPTURE_DIR / DESIGN_CAPTURES[STRUCTURAL_DESIGN_SOURCE_ID][0])
    corrected = _pages(CAPTURE_DIR / DESIGN_CAPTURES[STRUCTURAL_DESIGN_SOURCE_ID][2])
    original_page = next(page for page in original if page["page_number"] == 12)
    corrected_page = next(page for page in corrected if page["page_number"] == 12)

    original_b16 = next(m for m in original_page["raw_members"] if m["mark"] == "B16")
    corrected_b16 = next(m for m in corrected_page["raw_members"] if m["mark"] == "B16")
    assert original_b16["section"] is None
    assert original_b16["detail_reference"] == "38/S101"
    assert corrected_b16["section"] == "75x5 SHS"
    assert corrected_b16["detail_reference"] == "38/S101"

    # Every OTHER member and every page-level identity field is unchanged.
    for name in ("drawing_number", "drawing_title", "revision", "parse_failed",
                 "raw_connections"):
        assert corrected_page[name] == original_page[name]
    original_others = [m for m in original_page["raw_members"] if m["mark"] != "B16"]
    corrected_others = [m for m in corrected_page["raw_members"] if m["mark"] != "B16"]
    assert corrected_others == original_others

    store = design_store()
    structural_drawing_id = next(
        drawing["id"] for drawing_set in store.drawing_sets_for_project(PROJECT)
        for drawing in store.drawings_for_drawing_set(drawing_set["id"])
        if drawing["file_name"] == STRUCTURAL.file_name)
    rows = store.page_extraction_captures_for_drawing(structural_drawing_id)
    attempts = [row for row in rows if row["page_number"] == 12]
    assert len({row["analysis_run_id"] for row in attempts}) == 2
    correction_rows = [row for row in attempts
                       if row["model"] == CORRECTION_RUN_MODEL]
    assert len(correction_rows) == 1
    first_run_b16 = [
        member["section"]
        for row in attempts
        if row["model"] != CORRECTION_RUN_MODEL
        for member in row["payload"]["raw_members"] if member["mark"] == "B16"
    ]
    assert first_run_b16 == [None]

    authoritative = {page["page_number"]: page
                     for page in accumulated_page_mappings(rows)}
    authoritative_b16 = next(
        member for member in authoritative[12]["raw_members"] if member["mark"] == "B16")
    assert authoritative_b16["section"] == "75x5 SHS"


@requires_captures
def test_no_design_source_page_states_a006_membership_or_an_a006_section():
    """The empty A006 result is a source fact, not a lost extraction."""
    for names in DESIGN_CAPTURES.values():
        for name in names:
            pages = _pages(CAPTURE_DIR / name)
            text = json.dumps(pages).upper()
            assert "A006" not in text, name
            for page in pages:
                for member in page["raw_members"]:
                    assert str(member.get("assembly_reference") or "").upper() != "A006"
                    blob = json.dumps(member).upper()
                    assert not any(section in blob for section in A006_SECTIONS), (
                        name, page["page_number"], member)
                for connection in page["raw_connections"]:
                    assert "A006" not in json.dumps(connection).upper()


@requires_captures
def test_the_structural_set_still_carries_the_relevant_steel_detail_context():
    """S401/S402 contain 250PFC/230PFC/75x5 SHS details, but state no A006 assembly."""
    pages = _pages(
        CAPTURE_DIR / DESIGN_CAPTURES[STRUCTURAL_DESIGN_SOURCE_ID][0])
    steel_pages = [page for page in pages
                   if page["drawing_number"] in ("S401", "S402")]
    assert [page["drawing_number"] for page in steel_pages] == ["S401", "S402"]
    s401 = steel_pages[0]
    sections = {
        (member.get("section") or "").upper().replace(" ", "")
        for member in s401["raw_members"]
    }
    assert "250PFC" in sections
    assert "230PFC" in sections
    assert "75X5SHS" in sections
    assert all(member.get("assembly_reference") is None
               for member in s401["raw_members"])
    assert s401["raw_connections"]


# ======================================================================================
# 2. The design-only generation path over the real captures.
# ======================================================================================
@requires_captures
def test_design_generation_admits_the_three_design_sources_and_stays_empty():
    result = generate()
    assert set(result.admitted_source_ids) == {
        A1_ARCHITECTURAL_SOURCE_ID,
        A3_ARCHITECTURAL_SOURCE_ID,
        STRUCTURAL_DESIGN_SOURCE_ID,
    }
    assert result.excluded_sources == ()
    assert result.source_byte_identity == SOURCE_BYTE_IDENTITY_VERIFIED
    assert result.schedule.rows == ()
    assert result.schedule.state == "EMPTY"
    assert result.generation_status == DESIGN_GENERATION_STATUS_EMPTY
    assert result.fabrication_readiness == "NOT_READY"
    assert result.independent_verification == "NOT_VERIFIED"


@requires_captures
def test_the_retried_pages_and_unstated_page_identities_are_reported():
    result = generate()
    parse_flags = [flag for flag in result.review_flags
                   if flag.code == A006_REVIEW_PAGE_PARSE_FAILED]
    assert parse_flags
    # Page 6's retry parsed. Pages 7 and 9 failed both attempts and remain represented
    # as pages that could not be read.
    assert "2 admitted design page(s)" in parse_flags[0].statement
    assert A1_ARCHITECTURAL_SOURCE_ID in parse_flags[0].sources
    identity_flags = [flag for flag in result.review_flags
                      if flag.code == A006_REVIEW_PAGE_IDENTITY_UNSTATED]
    assert identity_flags
    assert "page provenance cannot be verified" in identity_flags[0].statement


@requires_captures
def test_a1_and_a3_remain_separate_per_source_readings():
    result = generate()
    by_source = {
        entry.source.source_id: entry for entry in result.per_source_schedules
    }
    assert set(by_source) == {
        A1_ARCHITECTURAL_SOURCE_ID,
        A3_ARCHITECTURAL_SOURCE_ID,
        STRUCTURAL_DESIGN_SOURCE_ID,
    }
    assert by_source[A1_ARCHITECTURAL_SOURCE_ID].source.document_id != (
        by_source[A3_ARCHITECTURAL_SOURCE_ID].source.document_id)
    assert by_source[A1_ARCHITECTURAL_SOURCE_ID].schedule.rows == ()
    assert by_source[A3_ARCHITECTURAL_SOURCE_ID].schedule.rows == ()
    assert by_source[STRUCTURAL_DESIGN_SOURCE_ID].schedule.rows == ()


# ======================================================================================
# 3. Comparison is after generation, one-way, and cannot fill the design gap.
# ======================================================================================
@requires_captures
def test_comparison_reports_every_a006_shop_fact_as_missing_design_evidence():
    generation = generate()
    before = generation_fingerprint(generation)
    evidence = comparison_evidence_for_project(
        PROJECT, "A006", repository=comparison_store())
    assert {source.source_id for source in evidence.sources} == {
        ASSEMBLY_COMPARISON_SOURCE_ID, FABRICATION_COMPARISON_SOURCE_ID}
    report = compare_a006_generation(generation, evidence)

    assert report.status == COMPARISON_STATUS_INCOMPLETE
    assert report.generation_unchanged is True
    assert generation_fingerprint(generation) == before
    assert generation.schedule.rows == ()
    missing_marks = {outcome.mark for outcome in report.missing_evidence}
    assert {"054X", "055X", "CL006", "PL032", "PL052"} <= missing_marks
    assert report.comparison_is_verification is False
    assert report.fabrication_readiness == "NOT_READY"
