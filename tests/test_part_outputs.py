"""Tests for the per-package part sheet and DXF writer."""
from __future__ import annotations

import datetime
import os

os.environ.setdefault("SUPABASE_URL", "https://practice.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "practice-placeholder-not-a-credential")

from app.cad_engine import detailer_practice as dp  # noqa: E402
from app.cad_engine import part_outputs  # noqa: E402
from tests.test_shop_part_sheet import package  # noqa: E402,F401


def test_every_part_is_written_or_listed_as_skipped(package, tmp_path):  # noqa: F811
    manifest = part_outputs.write_part_outputs(
        package, tmp_path, practice=dp.PILOT_PROFILE, package_id="P", project_id="J",
        issue_date=datetime.date(2026, 11, 10))
    ids = {r["part_id"] for r in manifest["written"]} | {r["part_id"] for r in manifest["skipped"]}
    assert ids == {str(p.part_id) for p in package.parts}
    for row in manifest["written"]:
        assert (tmp_path / row["pdf"]).read_bytes().startswith(b"%PDF")
        assert (tmp_path / row["dxf"]).stat().st_size > 0
    assert all(row["reason"] for row in manifest["skipped"])
