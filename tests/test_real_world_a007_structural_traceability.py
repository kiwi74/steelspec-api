"""M1.22 — A007-to-structural-design evidence traceability tests.

Read-only.  Verifies the structural source identity/page/sheet manifest, the
traceability register, the absence of A007 marks/dimensions in the structural OCR
corpus, the section-family/annotation-only findings, and that no component-level
association is promoted.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from app.cad_engine import a007_structural_traceability as trace

SOURCE = Path("/Users/chad/sarsfield-source/38958_60 Sarsfield Structural drawings.pdf")
A007_SOURCE = Path("/Users/chad/sarsfield-source/ASSY.pdf")
M1_14 = Path("/tmp/m1_14/a007_full_page_inventory.json")
M1_18 = Path("/tmp/m1_18/a007_text_position_inventory.json")
M1_19 = Path("/tmp/m1_19/a007_reconstructed_m1_19.pdf")
M1_20 = Path("/tmp/m1_20/a007_interpretation.json")
M1_21 = Path("/tmp/m1_21/a007_component_model.json")
REGISTER = Path("/tmp/m1_22/structural_evidence_register.json")
MANIFEST = Path("/tmp/m1_22/structural_source_manifest.json")
OCR_DIR = Path("/tmp/m1_22/ocr_out")
PAGES = Path("/tmp/m1_22/pages")

pytestmark = pytest.mark.skipif(
    not all(path.exists() for path in (
        SOURCE, M1_14, M1_18, M1_20, M1_21, REGISTER, MANIFEST))
    or not OCR_DIR.exists(),
    reason="the M1.22 structural source/register artifacts are not present")


@pytest.fixture(scope="module")
def register():
    return json.loads(REGISTER.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def manifest():
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def m1_21():
    return json.loads(M1_21.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def m1_20():
    return json.loads(M1_20.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def text_inventory():
    return json.loads(M1_18.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def ocr_corpus():
    return trace.load_ocr_corpus(OCR_DIR)


# ======================================================================================
# 1. Structural source identity and manifest.
# ======================================================================================
def test_structural_source_identity(manifest):
    assert hashlib.sha256(SOURCE.read_bytes()).hexdigest() == (
        trace.SOURCE_SHA256)
    assert manifest["sha256"] == trace.SOURCE_SHA256
    assert manifest["page_count"] == 13
    assert manifest["text_layer"] is False
    assert manifest["raster_pages"] is True
    assert manifest["media_box_pt"] == [0, 0, 2384, 1684]


def test_sheet_identities_and_revisions(manifest):
    sheets = {page["sheet"]: page["revision"] for page in manifest["pages"]
              if page["sheet"]}
    assert sheets == trace.EXPECTED_SHEETS
    assert len(manifest["pages"]) == 13
    assert manifest["pages"][0]["sheet"] is None
    assert "Cover" in manifest["pages"][0]["title"]


def test_page_and_ocr_hashes(manifest):
    for page in manifest["pages"]:
        image = PAGES / page["page_image"]
        assert image.exists()
        assert hashlib.sha256(image.read_bytes()).hexdigest() == (
            page["page_image_sha256"])
        ocr_file = OCR_DIR / page["ocr_json"]
        assert ocr_file.exists()
        assert hashlib.sha256(ocr_file.read_bytes()).hexdigest() == (
            page["ocr_json_sha256"])
        assert page["ocr_observation_count"] > 0


# ======================================================================================
# 2. Register identity and A007 targets.
# ======================================================================================
def test_register_fingerprint_and_schema(register):
    assert register["schema"] == trace.SCHEMA
    assert register["version"] == trace.VERSION
    assert register["read_only"] is True
    assert register["engineering_approval"] is False
    assert register["fabrication_ready"] is False
    assert register["fingerprint"] == trace.register_fingerprint(register)


def test_a007_targets_resolve(register, m1_21):
    components = {item["component_id"] for item in m1_21["components"]}
    interfaces = {item["interface_id"]
                  for item in m1_21["connection_interfaces"]}
    plate_marks = {item["mark"] for item in m1_21["unassigned_schedule_rows"]}
    for target in ("CMP-0001", "CMP-0002", "CMP-0003", "CMP-0004"):
        assert target in components
    for target in ("INT-0001", "INT-0002"):
        assert target in interfaces
    for mark in plate_marks:
        assert mark in {"PL013", "PL022", "PL026", "PL027", "PL038"}
    component_targets = {target for association in register["associations"]
                         if association["target_type"] == "COMPONENT"
                         for target in association["target_ids"]}
    assert component_targets == components
    interface_targets = {target for association in register["associations"]
                         if association["target_type"] == "CONNECTION_INTERFACE"
                         for target in association["target_ids"]}
    assert interface_targets == interfaces
    plate_targets = {target for association in register["associations"]
                     if association["target_type"] == "PLATE_SCHEDULE_MARK"
                     for target in association["target_ids"]}
    assert plate_targets == plate_marks


def test_a007_evidence_references_resolve(register, m1_20, text_inventory):
    objects = {item["object_id"] for item in m1_20["objects"]}
    segments = {item["segment_id"]
                for item in text_inventory["byte_strings"]}
    paths = {path["path_id"] for path in
             json.loads(M1_14.read_text(encoding="utf-8"))["paths"]}
    for association in register["associations"]:
        evidence = association.get("a007_evidence", {})
        for object_id in evidence.get("m1_20_object_ids", []):
            assert object_id in objects
        for path_id in evidence.get("path_ids", []):
            assert path_id in paths
        for segment_id in evidence.get("source_text_segment_ids", []):
            assert segment_id in segments
        for segment_id in evidence.get("text_segment_ids", []):
            assert segment_id in segments


# ======================================================================================
# 3. Evidence discipline: no promoted associations.
# ======================================================================================
def test_no_component_association_promoted(register):
    for association in register["associations"]:
        assert association["status"] in trace.ASSOCIATION_STATUSES
        assert association["status"] != "ASSOCIATION_ESTABLISHED"
        assert association["category"] in trace.EVIDENCE_CATEGORIES
        assert association["evidence_for"]
        assert association["evidence_against"]
        assert association["unresolved_questions"]
        assert association["reviewer_decision"]["status"] == "PENDING"
    component_links = [association for association in register["associations"]
                       if association["target_type"] == "COMPONENT"]
    assert component_links
    assert all(link["status"] == "NO_ASSOCIATION_ESTABLISHED"
               for link in component_links)
    phrase = [association for association in register["associations"]
              if association["status"] == "ANNOTATION_TEXT_SIMILARITY_ONLY"]
    assert len(phrase) == 1
    assert phrase[0]["confidence"] == "LOW"
    assert phrase[0]["category"] == "CROSS_DOCUMENT_ASSOCIATION"


def test_section_family_is_comparison_only(register):
    for association in register["associations"]:
        if (association["target_type"] == "COMPONENT"
                and association["target_ids"] != ["CMP-0004"]):
            family = [evidence for evidence in association["evidence_for"]
                      if evidence["evidence_class"] ==
                      "SECTION_FAMILY_COMPARISON"]
            assert family
            assert any("200PFC" in evidence["basis"] for evidence in family)
            assert association["status"] == "NO_ASSOCIATION_ESTABLISHED"
            opposing = " ".join(evidence["basis"]
                                for evidence in association["evidence_against"])
            assert "no drawing mark" in opposing or "no A007" in opposing


# ======================================================================================
# 4. OCR evidence.
# ======================================================================================
def test_a007_marks_and_dimensions_absent_from_structural_ocr(ocr_corpus):
    results = trace.search_ocr(ocr_corpus, trace.A007_MARK_PATTERNS)
    hits = {name: len(values) for name, values in results.items() if values}
    assert hits == {}


def test_structural_section_family_and_phrase_present(ocr_corpus):
    results = trace.search_ocr(ocr_corpus, {
        "200PFC": r"200\s*PFC", "250PFC": r"250\s*PFC",
        "TO_FLGS": r"TO\s*FLGS|FLGS"})
    assert results["200PFC"]
    assert results["250PFC"]
    assert results["TO_FLGS"]


def test_fabrication_only_details_are_explicit(register):
    details = " ".join(item["detail"] for item in
                       register["fabrication_only_details"])
    for required in ("006X", "032X", "035X", "PL013", "PL022", "PL026",
                     "PL027", "PL038", "7821", "7645", "2772", "2777",
                     "title block", "plate outline"):
        assert required.lower() in details.lower()
    assert len(register["fabrication_only_details"]) >= 8


# ======================================================================================
# 5. Earlier artifacts and verification.
# ======================================================================================
def test_earlier_artifacts_unchanged(register):
    assert hashlib.sha256(A007_SOURCE.read_bytes()).hexdigest() == (
        "ae5a9891062d1553b4157cc0c7f183886ff5ff386b838ad54de397a58ee93c14")
    assert hashlib.sha256(M1_14.read_bytes()).hexdigest() == (
        "2ac00e25a3e4d739c6e7a9ec3821bb3237dce39faae060b0f5e29cd704431c51")
    assert hashlib.sha256(M1_18.read_bytes()).hexdigest() == (
        "b19260c4a05b27543bdc17ed47260c61a3aa39db736ea0f03b0f0b45fdcb2758")
    assert hashlib.sha256(M1_19.read_bytes()).hexdigest() == (
        "a179b2410e26f461163c4444a691ea83a3ceadb47218bea86f07c7ef87b25ef0")
    assert hashlib.sha256(M1_20.read_bytes()).hexdigest() == (
        register["target_model"]["m1_20_file_sha256"])
    assert hashlib.sha256(M1_21.read_bytes()).hexdigest() == (
        register["target_model"]["m1_21_file_sha256"])


def test_independent_verifier_passes(register, manifest, m1_21, ocr_corpus):
    report = trace.verify_traceability_register(
        register, manifest, m1_21, ocr_corpus,
        source_path=SOURCE, m1_20_path=M1_20, m1_21_path=M1_21,
        page_dir=PAGES)
    assert report["passed"] is True
    for name, check in report["checks"].items():
        assert check["passed"], (name, check["detail"])
    assert report["ocr"]["a007_hits"] == {}


def test_register_is_deterministic(register):
    assert register["fingerprint"] == trace.register_fingerprint(register)
    assert register["fingerprint"] == trace.register_fingerprint(
        json.loads(json.dumps(register)))
