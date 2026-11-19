"""M2.0 — baseline metrics are computed from fixtures, not hard-coded prose."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.cad_engine.m2_baseline import (
    BASELINE_SCHEMA,
    collect_a006_metrics,
    collect_baseline,
    collect_sarsfield_metrics,
)
from tests.test_real_world_m8_package_model_integration import _build_real

REPORTS = Path.home() / "Documents" / "steelspec-reports"


@pytest.fixture(scope="module")
def package():
    return _build_real()


def _register():
    return {
        "entries": [
            {"instance": "B1-a", "mark": "B1", "schedule_section": "150PFC",
             "scaled_length_mm": 3000, "status": "SCALED_UNCONFIRMED"},
            {"instance": "B2-a", "mark": "B2", "schedule_section": None,
             "scaled_length_mm": None, "status": "NOT_ESTABLISHED"},
        ]
    }


def _classification():
    return {
        "ends": {
            "B1-a": {
                "start": {"type": "TIMBER_FRAMING", "basis": "PRINTED_DETAIL"},
                "end": {"type": None, "basis": None},
            },
        }
    }


def _manifest():
    return {
        "counts": {"sheets": 2, "with_cut_length": 1, "skipped": 0},
        "runs": [
            {"instance": "B1-a", "cut_length_mm": 2980,
             "waiting_on": []},
            {"instance": "B2-a", "cut_length_mm": None,
             "waiting_on": ["START CONNECTION NOT IDENTIFIED"]},
        ],
    }


def _issues():
    return {
        "issues": [
            {"issue_id": "I1", "status": "OPEN", "owner": "FABRICATOR",
             "blocking": True},
            {"issue_id": "I2", "status": "ANSWERED", "owner": "ENGINEER",
             "blocking": False},
        ]
    }


def _connection_rows():
    return {
        "bolt_rows": [{"connection_id": "C1"}],
        "weld_rows": [],
        "plate_rows": [{"part_id": "P1"}, {"part_id": "P2"}],
    }


def test_a006_metrics_are_computed_from_the_package(package):
    metrics = collect_a006_metrics(package)
    assert metrics["available"] is True
    assert metrics["members"]["count"] == len(package.members)
    assert metrics["parts"]["count"] == len(package.parts)
    assert metrics["connections"]["count"] == len(package.connections)
    assert metrics["assemblies"]["count"] == len(package.assemblies)

    for section in ("members", "parts", "connections"):
        count = metrics[section]["count"]
        for field, counts in metrics[section]["fields"].items():
            assert counts["established"] + counts["missing"] == count, (
                section, field)

    drawings = metrics["drawings"]
    assert drawings["part"]["total"] == len(package.parts)
    assert drawings["member"]["total"] == len(package.members)
    assert drawings["connection"]["total"] == len(package.connections)
    assert drawings["assembly"]["total"] == len(package.assemblies)
    qa = drawings["qa"]
    assert qa["total"] == sum(qa["by_severity"].values())
    assert qa["total"] == sum(qa["by_code"].values())

    cross = drawings["cross_references"]
    assert 0 <= cross["member_models_with_connection_drawings"] <= (
        drawings["member"]["total"])
    assert 0 <= cross["part_models_with_connection_drawings"] <= (
        drawings["part"]["total"])
    assert 0 <= cross["connection_models_with_member_drawings"] <= (
        drawings["connection"]["total"])
    assert 0 <= cross["connection_models_with_part_drawings"] <= (
        drawings["connection"]["total"])


def test_missing_information_is_not_treated_as_zero():
    missing = collect_sarsfield_metrics()
    assert missing["available"] is False
    assert "no Sarsfield inputs supplied" in missing["reason"]
    for key in ("register", "ends", "deductions", "run_sheets", "issues",
                "connection_rows", "package"):
        assert missing[key]["available"] is False
        assert "reason" in missing[key]
    assert "entries" not in missing["register"]
    assert collect_a006_metrics(None)["available"] is False


def test_partial_sarsfield_inputs_are_reported_as_available():
    metrics = collect_sarsfield_metrics(register={"entries": []})
    assert metrics["available"] is True
    assert metrics["register"]["available"] is True
    assert metrics["ends"]["available"] is False


def test_metrics_flag_missing_fields_without_filling_them(package):
    metrics = collect_a006_metrics(package, include_drawings=False)
    members = metrics["members"]
    for field, counts in members["fields"].items():
        assert counts["established"] + counts["missing"] == members["count"]
    # This is computed from the package, not a hard-coded planning-report count.
    assert members["fields"]["grade"]["missing"] > 0
    assert members["fields"]["grade"]["established"] == sum(
        1 for member in package.members if member.grade)


def test_sarsfield_metrics_are_computed_from_supplied_fixtures():
    metrics = collect_sarsfield_metrics(
        register=_register(),
        classification=_classification(),
        manifest=_manifest(),
        issues=_issues(),
        connection_rows=_connection_rows(),
        pipeline_report={
            "stages": {
                "run_sheets": {"deductions_given": []},
                "package": {"pages": 10, "drawings": 5,
                            "status": "NOT FOR FABRICATION"},
                "parts": {"sheets": 1, "skipped": [{"part_id": "P"}]},
                "assemblies": {"sheets": 2},
            }
        },
    )
    assert metrics["register"]["entries"] == 2
    assert metrics["register"]["scaled_lengths"] == 1
    assert metrics["register"]["sections"] == 1
    assert metrics["ends"]["pairs"] == 1
    assert metrics["ends"]["ends"] == 2
    assert metrics["ends"]["unknown_ends"] == 1
    assert metrics["deductions"]["count"] == 0
    assert metrics["run_sheets"]["runs"] == 2
    assert metrics["run_sheets"]["with_cut_length"] == 1
    assert metrics["run_sheets"]["waiting_on"][
        "START CONNECTION NOT IDENTIFIED"] == 1
    assert metrics["issues"]["total"] == 2
    assert metrics["issues"]["blocking"] == 1
    assert metrics["connection_rows"] == {
        "available": True, "bolt_rows": 1, "weld_rows": 0, "plate_rows": 2}
    assert metrics["package"]["pages"] == 10
    assert metrics["package"]["parts_skipped"] == 1
    assert metrics["package"]["assembly_sheets"] == 2


def test_baseline_is_json_serializable(package, tmp_path):
    baseline = collect_baseline(
        package,
        sarsfield=collect_sarsfield_metrics(register=_register()),
        source_provenance={"available": False, "reason": "test"},
    )
    text = json.dumps(baseline, indent=1, sort_keys=True)
    assert BASELINE_SCHEMA in text
    (tmp_path / "baseline.json").write_text(text, encoding="utf-8")
    assert json.loads((tmp_path / "baseline.json").read_text())[
        "schema"] == BASELINE_SCHEMA


def test_real_sarsfield_inputs_produce_metrics_when_present():
    register_path = (
        REPORTS / "sarsfield-member-position-register-2026-11-09" /
        "sarsfield-member-position-register-2026-11-09.json")
    manifest_path = (
        REPORTS / "sarsfield-package-pipeline-2026-11-12-from-reading-v3" /
        "run-sheets/member-run-sheets-manifest.json")
    if not (register_path.is_file() and manifest_path.is_file()):
        pytest.skip(f"Sarsfield report inputs are not present under {REPORTS}")
    register = json.loads(register_path.read_text(encoding="utf-8"))
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    metrics = collect_sarsfield_metrics(
        register=register, manifest=manifest)
    assert metrics["register"]["entries"] == len(register["entries"])
    assert metrics["run_sheets"]["runs"] == len(manifest["runs"])
    assert metrics["run_sheets"]["with_cut_length"] == sum(
        1 for run in manifest["runs"] if run.get("cut_length_mm"))


def test_baseline_cli_writes_only_the_requested_path(tmp_path):
    from scripts import m2_baseline_metrics

    out = tmp_path / "baseline.json"
    code = m2_baseline_metrics.main(
        ["--reports-dir", str(tmp_path), "--out", str(out)])
    assert code == 0
    assert out.is_file()
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["schema"] == BASELINE_SCHEMA
    assert data["sarsfield"]["register"]["available"] is False
