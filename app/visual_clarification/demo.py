"""M1.56H10 — run the local visual-clarification workspace.

    .venv/bin/python -m app.visual_clarification.demo

It binds to 127.0.0.1 only (default port 8120). Data lives outside the
repository at `~/.steelspec-h10/sarsfield-60/state.json` (override with
`STEELSPEC_H10_STORE`). There is no Supabase, no production write, no email
and no deployment.
"""
from __future__ import annotations

import os
from pathlib import Path

from app.visual_clarification.domain import PROJECT_SARSFIELD
from app.visual_clarification.evidence import DEFAULT_MANIFEST, EvidencePack
from app.visual_clarification.service import ClarificationService
from app.visual_clarification.store import DEFAULT_STORE_ROOT, Store
from app.visual_clarification.web import create_app

__all__ = ["build_app", "build_service"]


def build_service(store_root: str | Path | None = None,
                  manifest: str | Path | None = None) -> ClarificationService:
    pack = EvidencePack.load(manifest or DEFAULT_MANIFEST)
    store = Store(PROJECT_SARSFIELD,
                  store_root if store_root is not None else DEFAULT_STORE_ROOT)
    return ClarificationService(store, pack)


def build_app(store_root: str | Path | None = None):
    service = build_service(store_root)
    return create_app(service), service


def main() -> None:
    import uvicorn

    host = os.environ.get("STEELSPEC_H10_HOST", "127.0.0.1")
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise SystemExit(
            "the H10 demo is a local workspace; bind it to loopback only")
    port = int(os.environ.get("STEELSPEC_H10_PORT", "8120"))
    app, service = build_app()
    print("SteelSpec M1.56H10 — visual clarifications")
    print(f"  evidence pack: {len(service.pack.ids())} verified real crops")
    print(f"  local store:   {service.store.path}")
    print(f"  review queue:  http://{host}:{port}/")
    print("  no production writes, no email, no fabrication release")
    uvicorn.run(app, host=host, port=port, log_level="warning")


if __name__ == "__main__":
    main()
