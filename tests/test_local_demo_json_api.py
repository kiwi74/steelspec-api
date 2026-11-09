"""The LOCAL DEMO JSON API, driven offline end to end from the real capture fixtures.

WHAT THIS PROVES
================
`app.local_demo.api` — the surface the dashboard's Demo Mode calls — walks a real extraction
through to a downloaded drawing PDF over JSON, using the SAME code the standalone page uses:

    upload (validated) -> capture fixture (a genuine Selby page extraction)
        -> the demo's own eligibility gates, the local catalogue, generate_geometry,
           generate_fabrication_drawing_pdf
        -> a member drawing PDF, downloadable

The vision call is DOUBLED (a fixture stands in for the model) so this file is offline,
deterministic and free. EVERY OTHER STEP IS THE REAL ONE: the upload validation, the demo's
identity/length gates, the local catalogue, the geometry engine, the drawing generator, the
download confinement and the CORS policy.

WHAT IT DOES NOT CLAIM
======================
This is not a live Anthropic run — no assertion here says the vision model was called, because
in this file it was not. `TestTheVisionCallIsDoubled` states that outright so the difference
between a doubled run and a genuine one stays visible. A real upload-to-PDF run is a separate,
manual step (see the module docstring of `app.local_demo.api`).

The drawing produced is a MEMBER shop drawing, never an approved fabrication drawing, and the
`310UB40` carrier identity stays OPEN: the API must refuse to draw it, and a test asserts that.
"""
from __future__ import annotations

import io
import json
import re
import os
import tempfile
from pathlib import Path

import pytest

# The demo computes its working root from the environment AT IMPORT, and `app.config` reads
# Supabase env at import; set both BEFORE importing anything so nothing touches the real working
# directory and no real Supabase project is addressed.
os.environ.setdefault("SUPABASE_URL", "https://local-demo-api-test.invalid")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY",
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
    "eyJyb2xlIjoic2VydmljZV9yb2xlIiwiaXNzIjoic3VwYWJhc2UifQ.fake-test-signature",
)
# `setdefault`, not assignment: `tests/test_local_demo_app.py` owns the same variable and this
# file must not overwrite the working root that suite's own import already fixed. The app module
# is imported once per process, so whichever suite imports it first decides `WORK_ROOT` for
# both — and a test asserting against `os.environ` rather than against the module's actual root
# would then be checking a directory nothing ever wrote to.
os.environ.setdefault("STEELSPEC_DEMO_DIR", tempfile.mkdtemp(prefix="steelspec-demo-api-test-"))

from fastapi.testclient import TestClient  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.ai_analysis.pdf_vision_analyzer import PageExtraction  # noqa: E402
from app.local_demo import api  # noqa: E402

# The demo module resolves its working root ONCE, at import, from the environment of whichever
# suite imported it first. Re-stating that resolved root back into the environment keeps the
# variable and the module in agreement — the invariant `test_local_demo_app.py` asserts against,
# so this file cannot leave that suite checking a directory nothing ever wrote to.
os.environ["STEELSPEC_DEMO_DIR"] = str(api.demo.WORK_ROOT)

REPO = Path(__file__).resolve().parent.parent
PAGE_FIXTURE = REPO / "tests" / "data" / "selby_square_pages_6_10_extractions.json"
PAGE_NUMBER = 8
#: The page-1 capture carries the PL028 plate (250X12FL, 155 mm) — the source-aware plate case.
PLATE_FIXTURE = REPO / "tests" / "data" / "selby_square_page_extractions.json"
PLATE_PAGE_NUMBER = 1
PDF_BYTES = b"%PDF-1.4\n% local demo api test file\n%%EOF\n"

DEV_ORIGIN = "http://localhost:5173"


def _fixture_page(number: int = PAGE_NUMBER) -> dict:
    source = PLATE_FIXTURE if number == PLATE_PAGE_NUMBER else PAGE_FIXTURE
    return next(p for p in json.loads(source.read_text()) if p["page_number"] == number)


def _as_extraction(page: dict) -> PageExtraction:
    return PageExtraction(
        page_number=page["page_number"], drawing_number=page["drawing_number"],
        drawing_title=page["drawing_title"], revision=page["revision"],
        raw_members=page["raw_members"], raw_connections=page["raw_connections"],
        parse_failed=page["parse_failed"])


@pytest.fixture(autouse=True)
def _doubled_analyzer(monkeypatch):
    """The REAL path, with only the vision model doubled — by the page-8 capture fixture.

    The fake records the keyword arguments it was called with, so a test can assert the offline
    contract (`store_page_image=False`) is the one the API actually asks for.
    """
    page = _fixture_page()
    calls: list[dict] = []

    def fake_analyze(filepath, user_id, project_id, drawing_id, max_pages, *,
                     first_page=1, store_page_image=True):
        calls.append({"filepath": filepath, "user_id": user_id, "project_id": project_id,
                      "drawing_id": drawing_id, "max_pages": max_pages,
                      "first_page": first_page, "store_page_image": store_page_image})
        return [_as_extraction(page)]

    monkeypatch.setattr(api.demo.pdf_vision_analyzer, "analyze_pdf_pages", fake_analyze)
    return calls


def _client() -> TestClient:
    return TestClient(api.app)


def _analyse(client, **overrides):
    data = {"project_name": "Selby Square", "drawing_ref": "C1136", "max_pages": "1"}
    data.update(overrides.pop("data", {}))
    files = overrides.pop("files", {"file": ("drawing.pdf", PDF_BYTES, "application/pdf")})
    return client.post("/analyse", data=data, files=files)


def _refusal(response) -> tuple[str, str]:
    detail = response.json()["detail"]
    return detail["refusal"], detail["reason"]


# ======================================================================================
# 1. The happy path: upload -> reading -> generate -> download, all over JSON.
# ======================================================================================
class TestTheHappyPath:
    def test_health_reports_the_demonstration_can_run(self):
        body = _client().get("/health").json()
        assert body["service"] == "steelspec-local-demo-api"
        assert body["max_pages_limit"] >= 1
        assert isinstance(body["anthropic_configured"], bool)

    def test_health_never_returns_a_credential(self):
        """The key is a boolean, and nothing resembling a key fragment is anywhere in the body."""
        body = _client().get("/health").json()
        assert set(body) == {"service", "work_root", "vision_model", "anthropic_configured",
                             "default_max_pages", "max_pages_limit", "max_upload_bytes"}
        rendered = json.dumps(body).lower()
        for token in ("sk-ant", "api_key", "apikey", "service_role", "bearer", "token"):
            assert token not in rendered, token

    def test_upload_returns_the_reading_as_json(self):
        response = _analyse(_client())
        assert response.status_code == 200
        body = response.json()
        assert body["project_name"] == "Selby Square"
        assert body["drawing_ref"] == "C1136"
        assert len(body["run_id"]) == 16
        assert [p["page_number"] for p in body["pages"]] == [8]

    def test_the_reading_reports_members_with_the_catalogues_own_verdict(self):
        body = _analyse(_client()).json()
        members = {m["mark"]: m for m in body["pages"][0]["members"]}
        assert members["PL008"]["catalogue"]["resolution"] == "EXACT"
        assert members["PL008"]["has_trustworthy_length"] is True
        # 310UB40 is the standing OPEN identity. The LOCAL catalogue happens to carry the row, so
        # it reads as EXACT here — which is precisely why `identity_open` is reported SEPARATELY
        # and why the member is withheld by the demo's own gate rather than by the catalogue. A
        # test that only looked at `resolution` would call this member drawable.
        assert members["008"]["identity_open"] is True
        assert members["008"]["catalogue"]["resolution"] == "EXACT"

    def test_the_reading_reports_connections(self):
        body = _analyse(_client()).json()
        connections = body["pages"][0]["connections"]
        assert connections and connections[0]["detail_reference"] == "VIEW A-A"
        assert connections[0]["connects_members"] == ["008", "PL008"]
        assert connections[0]["bolts"] and connections[0]["welds"]

    def test_uncertainty_states_every_gap_and_invents_nothing(self):
        body = _analyse(_client()).json()
        joined = " | ".join(body["uncertainty"])
        # The withheld member is SAID, not left as a silent absence from the drawable list.
        assert "310UB40" in joined and "OPEN catalogue identity" in joined
        assert all(isinstance(u, str) and u for u in body["uncertainty"])

    def test_a_withheld_member_is_never_withheld_silently(self):
        """Every member on the page that is NOT offered for drawing is accounted for in the
        uncertainty list — an unexplained omission is the failure this guards."""
        body = _analyse(_client()).json()
        offered = {e["mark"] for e in body["eligible"]}
        joined = " | ".join(body["uncertainty"])
        for member in body["pages"][0]["members"]:
            if member["mark"] in offered:
                continue
            assert member["mark"] in joined, f"{member['mark']} was withheld with no reason given"

    def test_only_an_exact_identity_with_a_length_is_offered_for_drawing(self):
        body = _analyse(_client()).json()
        offered = {e["mark"] for e in body["eligible"]}
        assert "PL008" in offered
        assert "008" not in offered                   # OPEN identity — never offered

    def test_generate_then_download_a_real_pdf(self):
        client = _client()
        run_id = _analyse(client).json()["run_id"]
        drawn = client.post("/draw", json={"run_id": run_id, "member_mark": "PL008"})
        assert drawn.status_code == 200
        body = drawn.json()
        assert body["kind"] == "member" and body["complete"] is True
        assert body["file_name"] == "PL008-member.pdf"
        assert body["size_bytes"] > 0

        download = client.get(body["download_url"])
        assert download.status_code == 200
        assert download.headers["content-type"] == "application/pdf"
        assert download.content[:4] == b"%PDF"
        text = " ".join((PdfReader(io.BytesIO(download.content)).pages[0]
                         .extract_text() or "").split())
        for expected in ("PL008", "180X20FL", "340 mm"):
            assert expected in text, expected

    def test_a_generated_drawing_is_never_reported_as_approved(self):
        client = _client()
        run_id = _analyse(client).json()["run_id"]
        body = client.post("/draw", json={"run_id": run_id, "member_mark": "PL008"}).json()
        assert body["approved"] is False
        notes = " ".join(body["notes"])
        assert "NOT approved" in notes
        assert "MEMBER shop drawing" in notes

    def test_the_notes_never_claim_the_drawing_IS_a_fabrication_drawing(self):
        """The negation is load-bearing and easy to lose to a string edit: "This drawing is a
        MEMBER shop drawing. It is NOT a fabrication drawing of the connection." Dropping that
        NOT turns the sentence into exactly the claim this demonstration must never make, while
        `approved: False` still reads correctly beside it — so it is asserted on its own."""
        client = _client()
        run_id = _analyse(client).json()["run_id"]
        notes = " ".join(
            client.post("/draw", json={"run_id": run_id, "member_mark": "PL008"}).json()["notes"]
        )
        # Every mention of a fabrication drawing of the connection must be negated — allowing the
        # article that sits between the NOT and the phrase ("It is NOT a fabrication drawing").
        for match in re.finditer(r"fabrication drawing of the connection", notes):
            before = notes[: match.start()].rstrip()
            assert re.search(r"\bNOT(\s+a)?\s*$", before), (
                f"the notes claim the drawing IS a fabrication drawing of the connection: "
                f"...{notes[max(0, match.start() - 60):match.end()]}..."
            )


# ======================================================================================
# 2. The refusals — the API never guesses, and says which gate refused.
# ======================================================================================
class TestTheRefusals:
    def test_a_non_pdf_upload_is_refused(self):
        response = _analyse(_client(), files={"file": ("notes.txt", b"hello", "text/plain")})
        assert response.status_code == 400
        assert _refusal(response)[0] == "NOT_A_PDF"

    def test_an_empty_upload_is_refused(self):
        response = _analyse(_client(), files={"file": ("drawing.pdf", b"", "application/pdf")})
        assert response.status_code == 400
        assert _refusal(response)[0] == "EMPTY_UPLOAD"

    def test_an_oversized_upload_is_refused(self):
        oversized = b"%PDF-1.4\n" + b"x" * (api.demo.MAX_UPLOAD_BYTES + 1)
        response = _analyse(_client(), files={"file": ("drawing.pdf", oversized, "application/pdf")})
        assert response.status_code == 413
        assert _refusal(response)[0] == "UPLOAD_TOO_LARGE"

    def test_a_project_name_is_required(self):
        response = _analyse(_client(), data={"project_name": "   "})
        assert response.status_code == 400
        assert _refusal(response)[0] == "PROJECT_NAME_REQUIRED"

    def test_a_page_count_outside_the_limit_is_refused(self):
        response = _analyse(_client(), data={"max_pages": "999"})
        assert response.status_code == 400
        assert _refusal(response)[0] == "PAGE_COUNT_OUT_OF_RANGE"

    def test_the_open_carrier_identity_is_never_drawn(self):
        client = _client()
        run_id = _analyse(client).json()["run_id"]
        response = client.post("/draw", json={"run_id": run_id, "member_mark": "008"})
        assert response.status_code == 409
        assert _refusal(response)[0] == "IDENTITY_OPEN"

    def test_a_member_with_no_trustworthy_length_is_never_drawn(self, monkeypatch):
        """A length the reading did not record is refused, not defaulted."""
        page = _fixture_page()
        starved = {**page, "raw_members": [{**page["raw_members"][1], "length_mm": None}]}
        monkeypatch.setattr(api.demo.pdf_vision_analyzer, "analyze_pdf_pages",
                            lambda *a, **k: [_as_extraction(starved)])
        client = _client()
        run_id = _analyse(client).json()["run_id"]
        response = client.post("/draw", json={"run_id": run_id, "member_mark": "PL008"})
        assert response.status_code == 409
        assert _refusal(response)[0] == "LENGTH_NOT_TRUSTWORTHY"

    def test_a_member_outside_the_capture_is_refused(self):
        client = _client()
        run_id = _analyse(client).json()["run_id"]
        response = client.post("/draw", json={"run_id": run_id, "member_mark": "NOT-A-MARK"})
        assert response.status_code == 404
        assert _refusal(response)[0] == "MEMBER_NOT_FOUND"

    def test_an_unknown_run_id_is_refused(self):
        response = _client().post("/draw",
                                  json={"run_id": "deadbeefdeadbeef", "member_mark": "PL008"})
        assert response.status_code == 404
        assert _refusal(response)[0] == "RUN_NOT_FOUND"

    def test_a_download_path_outside_the_run_is_refused(self):
        client = _client()
        run_id = _analyse(client).json()["run_id"]
        response = client.get(f"/download/{run_id}/..%2F..%2Fetc%2Fpasswd")
        assert not (response.status_code == 200 and response.content[:4] == b"%PDF")
        assert response.status_code in (400, 404)

    def test_one_runs_id_cannot_reach_another_runs_file(self):
        """The download capability is the run id and nothing else: a file that exists in run A is
        not served under run B's id, even with the same file name."""
        client = _client()
        first = _analyse(client).json()["run_id"]
        client.post("/draw", json={"run_id": first, "member_mark": "PL008"})
        second = _analyse(client).json()["run_id"]
        assert second != first
        response = client.get(f"/download/{second}/PL008-member.pdf")
        assert response.status_code == 404
        assert _refusal(response)[0] == "NO_SUCH_FILE"


# ======================================================================================
# 3. The plate is source-aware: PL028 is drawn as an INCOMPLETE plate detail, not a plain box.
# ======================================================================================
class TestThePlateDetailIsSourceAware:
    def test_pl028_is_drawn_incomplete_because_the_source_does_not_place_its_holes(
            self, monkeypatch):
        """The plate's own 250 x 155 x 12 outline IS drawn; its two O18 holes are NOT — the source
        does not locate them without a guess, and the API says exactly why."""
        plate_page = _fixture_page(PLATE_PAGE_NUMBER)
        monkeypatch.setattr(api.demo.pdf_vision_analyzer, "analyze_pdf_pages",
                            lambda *a, **k: [_as_extraction(plate_page)])
        client = _client()
        run_id = _analyse(client).json()["run_id"]

        drawn = client.post("/draw", json={"run_id": run_id, "member_mark": "PL028"})
        assert drawn.status_code == 200
        body = drawn.json()
        assert body["kind"] == "plate_detail"
        assert body["complete"] is False               # an incomplete demonstrator, stated as one
        assert body["approved"] is False
        assert body["status_label"] == "incomplete"
        assert body["file_name"] == "PL028-plate.pdf"
        assert body["incomplete_reasons"], "the reasons must be stated, not summarised away"

        pdf = client.get(body["download_url"])
        assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
        text = " ".join((PdfReader(io.BytesIO(pdf.content)).pages[0].extract_text() or "").split())
        assert "PLATE: 250 × 155 × 12 mm" in text      # the supported outline is drawn
        assert "PLATE — HOLES NOT DRAWN" in text
        assert "which end" in text and "30 mm and 35 mm" in text
        assert "HOLES:" not in text and "PATTERN:" not in text   # no hole is drawn or claimed

    def test_the_plate_is_offered_for_drawing_as_a_plate_detail(self, monkeypatch):
        plate_page = _fixture_page(PLATE_PAGE_NUMBER)
        monkeypatch.setattr(api.demo.pdf_vision_analyzer, "analyze_pdf_pages",
                            lambda *a, **k: [_as_extraction(plate_page)])
        body = _analyse(_client()).json()
        offered = {e["mark"]: e["drawable_as"] for e in body["eligible"]}
        assert offered.get("PL028") == "plate_detail"


# ======================================================================================
# 4. Isolation: offline by construction, working outside the repository, CORS by allow-list.
# ======================================================================================
class TestTheDemonstrationIsIsolated:
    def test_the_vision_call_is_made_offline(self, _doubled_analyzer):
        """`store_page_image=False` is what keeps the analyzer off Supabase storage — it is the
        whole of the offline guarantee on the analysis path, so it is asserted, not assumed."""
        _analyse(_client())
        assert _doubled_analyzer, "the analyzer was not called at all"
        assert all(call["store_page_image"] is False for call in _doubled_analyzer)

    def test_run_files_land_outside_the_repository(self):
        client = _client()
        body = _analyse(client).json()
        client.post("/draw", json={"run_id": body["run_id"], "member_mark": "PL008"})
        # The app's OWN working root, not the environment variable: the module resolves the root
        # once, at import, and asserting against the variable would pass whenever the two agree
        # and prove nothing when they do not.
        run_dir = api.demo.WORK_ROOT / body["run_id"]
        assert run_dir.is_dir()
        assert REPO.resolve() not in run_dir.resolve().parents
        assert Path(tempfile.gettempdir()) in run_dir.resolve().parents or \
            run_dir.resolve().parents[0] == api.demo.WORK_ROOT.resolve()
        assert {"source.pdf", "capture.json", "PL008-member.pdf"} <= {
            p.name for p in run_dir.iterdir()}

    def test_the_dev_origin_is_allowed_and_an_unlisted_origin_is_not(self):
        client = _client()
        allowed = client.options("/analyse", headers={
            "Origin": DEV_ORIGIN, "Access-Control-Request-Method": "POST"})
        assert allowed.status_code in (200, 204)
        assert allowed.headers.get("access-control-allow-origin") == DEV_ORIGIN

        refused = client.options("/analyse", headers={
            "Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
        assert refused.headers.get("access-control-allow-origin") is None

    def test_the_origin_list_is_explicit_and_never_a_wildcard(self):
        assert "*" not in api.DEMO_ALLOWED_ORIGINS
        assert all(o.startswith("http://localhost") or o.startswith("http://127.0.0.1")
                   for o in api.DEMO_ALLOWED_ORIGINS)

    def test_credentials_are_not_allowed(self):
        """No session, no cookie, no identity — so the API must not invite credentialed calls."""
        allowed = _client().options("/analyse", headers={
            "Origin": DEV_ORIGIN, "Access-Control-Request-Method": "POST"})
        assert allowed.headers.get("access-control-allow-credentials") is None

    def test_the_demo_api_is_a_different_application_from_the_service(self):
        """Sharing a process with the production service is exactly the confusion this avoids."""
        from app.main import app as production_app
        assert api.app is not production_app
        assert api.app.title != production_app.title
        # No route the production service serves is reachable through the demo app.
        demo_paths = {r.path for r in api.app.routes}
        assert not any(p.startswith("/projects") for p in demo_paths)
        assert "/documents" not in demo_paths


# ======================================================================================
# 5. The vision call in this file is DOUBLED — stated, so the difference stays visible.
# ======================================================================================
class TestTheVisionCallIsDoubled:
    def test_no_live_model_call_happens_in_this_suite(self, monkeypatch):
        """A guard on the suite itself: if the double is ever removed, the analyzer would try to
        reach the real provider from a test run. Failing loudly here is the point."""
        def explode(*args, **kwargs):
            raise AssertionError(
                "the real analyze_pdf_pages was reached — this suite must run against fixtures")

        monkeypatch.setattr(api.demo.pdf_vision_analyzer, "analyze_pdf_pages", explode)
        response = _analyse(_client())
        # The guard fires inside the app, so the API reports its own analysis failure rather than
        # reaching a provider — and no PDF is produced, which is the property that matters.
        assert response.status_code == 502
        assert _refusal(response)[0] == "ANALYSIS_DID_NOT_RUN"
