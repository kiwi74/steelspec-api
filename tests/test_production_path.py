"""M2.1 T1.1: one documented production route; the drawing-production renderers are evidence-only."""
from __future__ import annotations

import ast
from pathlib import Path

from app.cad_engine import drawing_production_engine as dpe
from scripts import run_package_pipeline as pipeline

ROOT = Path(__file__).resolve().parents[1]


def _names(path: Path) -> set[str]:
    tree = ast.parse(path.read_text())
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            found.add(node.id)
        elif isinstance(node, ast.Attribute):
            found.add(node.attr)
        elif isinstance(node, ast.ImportFrom):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.Import):
            found.update(alias.name.split(".")[-1] for alias in node.names)
    return found


def test_the_production_route_is_documented_and_marked_unconfirmed():
    assert pipeline.PRODUCTION_PATH["route"] == "scripts/run_package_pipeline.py"
    assert pipeline.PRODUCTION_PATH["decision_status"] == (
        "CONFIRMED_BY_CHAD_SUNDE_2026-11-23_IN_CHAT_AUTHORITY_NOT_VERIFIED")
    assert pipeline.PRODUCTION_PATH["evidence_only_renderers"] == dpe.EVIDENCE_ONLY_RENDERERS


def test_every_evidence_only_name_is_a_real_callable_and_nothing_is_missing():
    for name in dpe.EVIDENCE_ONLY_RENDERERS:
        assert callable(getattr(dpe, name)), name
    drawn = {n for n in dir(dpe) if n.startswith("render_") and callable(getattr(dpe, n))}
    drawn |= {"generate_drawing_package"}
    # a new render_* function in the engine must be classified here, not left unlabelled
    assert drawn <= set(dpe.EVIDENCE_ONLY_RENDERERS), drawn - set(dpe.EVIDENCE_ONLY_RENDERERS)


def test_the_production_pipeline_never_calls_an_evidence_only_renderer():
    used = _names(ROOT / "scripts" / "run_package_pipeline.py")
    assert not used & set(dpe.EVIDENCE_ONLY_RENDERERS)


def test_the_shop_renderers_and_assembler_do_not_call_them_either():
    app = ROOT / "app" / "cad_engine"
    for module in sorted(app.glob("shop_*.py")) + [app / "member_run_sheets.py",
                                                   app / "bolt_list.py"]:
        used = _names(module)
        assert not used & set(dpe.EVIDENCE_ONLY_RENDERERS), module.name
